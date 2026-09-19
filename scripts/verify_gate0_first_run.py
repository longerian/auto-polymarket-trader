#!/usr/bin/env python3
"""Issue #281 PR-C (G5): first post-wiring production run Gate-0 readiness verifier.

READ-ONLY acceptance check for the canary→production transition (issue
#281, G5): after the producer→provenance wiring epoch (PR #275 merge
f43074e, 2026-09-18 — SSOT constant ``trader.four_gates.WIRING_EPOCH``),
the FIRST production run that walks the full T-24 → V2 decision →
settlement cycle must show bundle readiness ≥ ``assembled_partial``
for every settled market AND a conflict-free capture-failure journal.

What this script does (and never does):

- scans settled V2 forecast samples (``forecast_ledger``, sqlite opened
  ``mode=ro``), replay-bundle manifests and capture-failure journals —
  strictly read-only, it NEVER writes to any ledger, database, journal
  or bundle directory (its only output is stdout, plus an optional
  ``--out`` report file at an explicitly user-supplied location);
- picks the earliest post-wiring settled PRODUCTION run (canary
  lineages are counted separately and never selected — canary evidence
  is synthetic by construction and cannot accept a production run);
- classifies every settled market of that run into the Gate-0
  readiness distribution: ``assembled_full`` (capture_level=exact +
  feature build ok) / ``assembled_partial`` (bundle present, not exact)
  / ``journal_gap`` (journal-only, no bundle) / ``no_bundle_evidence``,
  plus the bundle∩journal conflict count;
- exit codes are FAIL-CLOSED about real gaps:
    0  — verdict PASS (every market ≥ assembled_partial, zero
         conflicts), or the honest ``waiting`` state (no post-wiring
         settled production run exists yet — nothing to accept);
    1  — verdict FAIL: a true readiness gap (journal-only / missing
         bundle / partial below threshold) or a journal conflict;
    2  — operational error (unreadable DB, bad args);
    3  — corrupt capture-failure journal (strict fail-closed read
         refused the journal — distinct from a TRUE readiness gap
         (#281 review P2-2) so CI can tell data damage apart from
         a real Gate-0 gap).

Usage::

    python scripts/verify_gate0_first_run.py \
        [--repo-root DIR] [--ledgers-db FILE] [--runs-dir DIR] \
        [--data-dir DIR] [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from trader.dbpaths import repo_root
from trader.four_gates import (
    GATE0_REASON_BUILD_FAILED,
    GATE0_REASON_CAPTURE_NOT_EXACT,
    GATE0_REASON_OK,
    WIRING_EPOCH,
    is_pre_wiring,
    load_v2_forecast_samples,
    parse_decision_ts,
    scan_gate0_evidence,
)
from trader.replay.pipeline_hooks import (
    CaptureJournalError,
    read_capture_failures,
)

EXIT_OK = 0
EXIT_GAP = 1
EXIT_ERROR = 2
#: corrupt capture-failure journal — data damage, not a true gap (#281
#: review P2-2): the strict fail-closed journal read refused to
#: interpret the journal, so CI must NOT report a readiness verdict.
EXIT_CORRUPT = 3

READINESS_ASSEMBLED_FULL = "assembled_full"
READINESS_ASSEMBLED_PARTIAL = "assembled_partial"
READINESS_JOURNAL_GAP = "journal_gap"
READINESS_NO_BUNDLE = "no_bundle_evidence"

#: readiness at or above this level satisfies G5
G5_MIN_READINESS = READINESS_ASSEMBLED_PARTIAL
_LEVEL_ORDER = {
    READINESS_NO_BUNDLE: 0,
    READINESS_JOURNAL_GAP: 0,
    READINESS_ASSEMBLED_PARTIAL: 1,
    READINESS_ASSEMBLED_FULL: 2,
}


def _classify(record) -> str:  # Gate0Record from scan_gate0_evidence
    status = record.status
    if status == GATE0_REASON_OK:
        return READINESS_ASSEMBLED_FULL
    if status in (GATE0_REASON_BUILD_FAILED, GATE0_REASON_CAPTURE_NOT_EXACT):
        return READINESS_ASSEMBLED_PARTIAL
    if status.startswith("journal:"):
        return READINESS_JOURNAL_GAP
    return READINESS_NO_BUNDLE


def _run_of(lineage_key: str) -> str:
    return str(lineage_key).split(":", 1)[0]


def _is_canary(run_id: str) -> bool:
    return "canary" in run_id.lower()


def _decision_sort_key(sample) -> tuple:
    """Tz-aware first-run selection key (#281 review P3-2).

    Naive string comparison of ``decision_ts`` mis-orders mixed
    timezone suffixes ("...T03:30:00Z" < "...T11:00:00+08:00" as
    strings even though the +08 instant is EARLIER). Parse with the
    same tz-aware semantics as ``trader.four_gates.is_pre_wiring``
    (naive/unparseable → ``None``); aware samples sort by true
    instant, naive/unparseable ones sort AFTER all aware ones
    (string fallback, deterministic) — they are already counted as
    post-wiring by the same SSOT semantics.
    """
    parsed = parse_decision_ts(sample.decision_ts)
    if parsed is None:
        return (1, WIRING_EPOCH, str(sample.decision_ts))
    return (0, parsed, str(sample.decision_ts))


def verify(
    *,
    ledgers_db: Path,
    runs_dir: Path,
    data_dir: Path,
) -> dict:
    """Build the verification report (pure read; raises on operational errors)."""
    samples = load_v2_forecast_samples(ledgers_db)
    # settled post-wiring production samples only (the loader already
    # filters settled_at IS NOT NULL; is_pre_wiring is the SSOT epoch
    # boundary — naive/unparseable timestamps count as post-wiring,
    # the stricter true-gap default, never an escape hatch).
    post = [s for s in samples if not is_pre_wiring(s.decision_ts)]
    canary = [s for s in post if _is_canary(_run_of(s.lineage_key))]
    production = [s for s in post if not _is_canary(_run_of(s.lineage_key))]

    report: dict = {
        "tool": "verify_gate0_first_run",
        "wiring_epoch": WIRING_EPOCH.isoformat(),
        "settled_samples_total": len(samples),
        "settled_post_wiring": len(post),
        "settled_post_wiring_canary_excluded": len(canary),
    }
    if not production:
        report["status"] = "waiting"
        report["detail"] = (
            "no post-wiring settled PRODUCTION run exists yet — "
            "the T-24 → V2 decision → settlement cycle has not "
            "completed for any production run since the wiring epoch; "
            "nothing to accept or reject (honest waiting state)"
        )
        report["verdict"] = "WAITING"
        return report

    first_run = min(production, key=_decision_sort_key)
    run_id = _run_of(first_run.lineage_key)
    run_samples = [s for s in production if _run_of(s.lineage_key) == run_id]
    markets = sorted({s.market_id for s in run_samples})

    # P2-1: journal evidence must be scoped to the SELECTED run —
    # scan_gate0_evidence's per-market index aggregates journals
    # across every run by default, so another run's (or a canary
    # run's) capture failure for the same market would fake a
    # journal_gap / fake a bundle∩journal conflict for THIS run's
    # verdict. Bundle evidence stays aggregated (best capture wins).
    gate0 = scan_gate0_evidence(data_dir, runs_dir, journal_run_ids={run_id})
    distribution: Counter[str] = Counter()
    per_market: dict[str, dict] = {}
    for market_id in markets:
        record = gate0.get(market_id)
        level = _classify(record) if record is not None else READINESS_NO_BUNDLE
        distribution[level] += 1
        per_market[market_id] = {
            "readiness": level,
            "capture_level": record.capture_level if record else None,
            "bundle_id": record.bundle_id if record else None,
            "journal_reason_codes": list(record.journal_reason_codes)
            if record
            else [],
        }

    # strict (fail-closed) journal read for the selected run: a
    # corrupt journal raises CaptureJournalError → exit 3 (corrupt
    # journal, distinct from operational error, #281 review P2-2)
    failures = read_capture_failures(runs_dir, run_id)
    journal_codes: Counter[str] = Counter(f["reason_code"] for f in failures)

    # conflict = bundle evidence AND journal failures for one market
    conflicts = {
        m: info["journal_reason_codes"]
        for m, info in per_market.items()
        if info["journal_reason_codes"]
    }

    gap_markets = [
        m
        for m, info in per_market.items()
        if _LEVEL_ORDER[info["readiness"]] < _LEVEL_ORDER[G5_MIN_READINESS]
    ]
    passed = not gap_markets and not conflicts

    report.update(
        {
            "status": "verified",
            "selected_run": {
                "run_id": run_id,
                "first_decision_ts": first_run.decision_ts,
                "settled_markets": len(markets),
            },
            "readiness_distribution": dict(distribution),
            "g5_min_readiness": G5_MIN_READINESS,
            "journal_failure_codes": dict(journal_codes),
            "journal_failure_count": len(failures),
            "bundle_journal_conflicts": conflicts,
            "conflict_market_count": len(conflicts),
            "gap_markets": gap_markets,
            "verdict": "PASS" if passed else "FAIL",
        }
    )
    return report


def _emit(report: dict, out_path: Path | None) -> None:
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    print(text)
    if out_path is not None:
        out_path.write_text(text + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only Gate-0 readiness acceptance for the first "
            "post-wiring settled production run (issue #281 G5)"
        )
    )
    root = repo_root()
    parser.add_argument("--repo-root", type=Path, default=root)
    parser.add_argument(
        "--ledgers-db",
        type=Path,
        default=None,
        help="V2 ledgers DB (default <repo>/data/strategy-v2/ledgers.db)",
    )
    parser.add_argument(
        "--runs-dir", type=Path, default=None, help="default <repo>/runs"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="data dir containing replay-bundles/ (default <repo>/data)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="optional report file (explicit user-supplied path only; "
        "the script never writes into production data directories)",
    )
    args = parser.parse_args(argv)
    root = args.repo_root
    ledgers_db = args.ledgers_db or (root / "data" / "strategy-v2" / "ledgers.db")
    runs_dir = args.runs_dir or (root / "runs")
    data_dir = args.data_dir or (root / "data")

    if not ledgers_db.is_file():
        print(f"error: ledgers DB not found: {ledgers_db}", file=sys.stderr)
        return EXIT_ERROR
    try:
        report = verify(
            ledgers_db=ledgers_db, runs_dir=runs_dir, data_dir=data_dir
        )
    except CaptureJournalError as exc:
        print(f"error: corrupt capture-failure journal: {exc}", file=sys.stderr)
        return EXIT_CORRUPT
    except Exception as exc:  # noqa: BLE001 — operational failure, fail closed
        print(f"error: verification failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return EXIT_ERROR
    _emit(report, args.out)
    if report["verdict"] == "FAIL":
        return EXIT_GAP
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
