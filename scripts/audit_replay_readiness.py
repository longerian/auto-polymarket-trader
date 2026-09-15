#!/usr/bin/env python3
"""Issue #236 PR-A §四: historical read-only replay-readiness audit.

Walks every decision lineage recorded in the strategy-v2 forecast
ledger and classifies each one (FULL_STRATEGY_REPLAY /
FULL_RESEARCH_REPLAY / PARTIAL / NON_REPLAYABLE + reason codes)
using the SSOT classifier in :mod:`trader.replay.readiness`.

Strictly read-only:

- SQLite stores are opened with ``mode=ro`` URIs (trader.db,
  ledgers.db, football.db are never written);
- the only output is stdout or ``--out`` (report must go to an
  isolated/non-authoritative path, never into ``data/``);
- no fetching, no backfill, no "probably-was" reconstruction.

Evidence sources consulted (existence checks only):

- ``market_snapshots`` row for the frozen ``snapshot_id`` (trader.db);
- ``counterfactual_ledger`` rows for the market (ledgers.db);
- delegation attempt records + producer envelopes under ``runs/``
  matched by ``dispatch_id`` (exact prompt bytes);
- recorded ``message_sha256`` vs the on-disk envelope bytes
  (hash_mismatch detection).

Retrieval content (frozen webpage/search bytes) and per-decision
football feature snapshots are not persisted anywhere today; the
audit reports them missing rather than guessing (issue #236 §四).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from trader.replay.inventory import scan_data_assets  # noqa: E402
from trader.replay.readiness import (  # noqa: E402
    LineageFacts,
    ReadinessLevel,
    classify_lineage,
)

UNAVAILABLE_PREFIX = "unavailable:"


def _connect_ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _scan_run_evidence(runs_dir: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """Index dispatch_id → (envelope file, attempt record) read-only.

    Filenames embed the dispatch id:
    ``<market>.v2.envelope.<dispatch_id>.attempt-N.json`` and
    ``...-mNN.<dispatch_id>.attemptN.json``.
    """
    envelopes: dict[str, Path] = {}
    attempts: dict[str, Path] = {}
    if not runs_dir.is_dir():
        return envelopes, attempts
    for run_dir in sorted(runs_dir.iterdir()):
        if not run_dir.is_dir():
            continue
        staging = run_dir / "research" / ".staging"
        if staging.is_dir():
            for f in staging.glob("*.envelope.*.json"):
                parts = f.name.split(".")
                for part in parts:
                    if len(part) == 32 and all(c in "0123456789abcdef" for c in part):
                        envelopes.setdefault(part, f)
                        break
        att_dir = run_dir / "delegation-attempts"
        if att_dir.is_dir():
            for f in att_dir.glob("*.json"):
                parts = f.name.split(".")
                for part in parts:
                    if len(part) == 32 and all(c in "0123456789abcdef" for c in part):
                        attempts.setdefault(part, f)
                        break
    return envelopes, attempts


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit(
    repo_root: Path,
    *,
    quick_check: bool = False,
) -> dict:
    data_dir = repo_root / "data"
    ledgers_db = data_dir / "strategy-v2" / "ledgers.db"
    trader_db = data_dir / "trader.db"
    runs_dir = repo_root / "runs"

    envelopes, attempts = _scan_run_evidence(runs_dir)

    ledgers = _connect_ro(ledgers_db)
    trader = _connect_ro(trader_db)
    try:
        snapshot_ids = {
            row[0] for row in trader.execute("SELECT id FROM market_snapshots")
        }
        rows = ledgers.execute(
            "SELECT lineage_key, market_id, decision_ts, snapshot_id, provenance "
            "FROM forecast_ledger ORDER BY id"
        ).fetchall()
        cf_counts = dict(
            ledgers.execute(
                "SELECT market_id, count(*) FROM counterfactual_ledger "
                "GROUP BY market_id"
            ).fetchall()
        )
    finally:
        ledgers.close()
        trader.close()

    records: list[dict] = []
    level_counts: Counter = Counter()
    reason_counts: Counter = Counter()

    for lineage_key, market_id, decision_ts, snapshot_id, prov_json in rows:
        prov: dict = {}
        prov_error = None
        try:
            prov = json.loads(prov_json) if prov_json else {}
        except json.JSONDecodeError as exc:
            prov_error = str(exc)

        has_model_provenance = prov_error is None and bool(
            prov.get("code_revision")
            and prov.get("model")
            and prov.get("dispatch_id")
            and prov.get("prompt_hash")
        )
        pre_gap = (
            prov_error is not None
            or not prov
            or any(
                isinstance(v, str) and v.startswith(UNAVAILABLE_PREFIX)
                for v in prov.values()
            )
        )

        raw_dispatch = prov.get("dispatch_id")
        dispatch_id = raw_dispatch if isinstance(raw_dispatch, str) else None
        envelope_path = envelopes.get(dispatch_id) if dispatch_id else None
        attempt_path = attempts.get(dispatch_id) if dispatch_id else None

        hash_mismatch = False
        recorded_msg_sha: str | None = None
        if attempt_path is not None and envelope_path is not None:
            try:
                attempt = json.loads(attempt_path.read_text(encoding="utf-8"))
                recorded_msg_sha = attempt.get("message_sha256")
                if isinstance(recorded_msg_sha, str):
                    if _sha256_file(envelope_path) != recorded_msg_sha:
                        hash_mismatch = True
            except (OSError, json.JSONDecodeError):
                hash_mismatch = True

        facts = LineageFacts(
            has_forecast_row=True,
            has_counterfactual_rows=cf_counts.get(market_id, 0) > 0,
            has_market_snapshot=snapshot_id in snapshot_ids,
            has_prompt_bytes=envelope_path is not None,
            has_envelope=attempt_path is not None,
            has_feature_snapshot=False,  # not persisted per-decision today
            has_retrieval_content=False,  # frozen web bytes not persisted today
            has_model_provenance=has_model_provenance,
            pre_issue104_lineage_gap=pre_gap,
            hash_mismatch=hash_mismatch,
        )
        result = classify_lineage(facts)
        level_counts[result.level.value] += 1
        for r in result.reasons:
            reason_counts[r] += 1

        records.append(
            {
                "lineage_key": lineage_key,
                "market_id": market_id,
                "decision_ts": decision_ts,
                "snapshot_id": snapshot_id,
                "readiness": result.level.value,
                "reasons": list(result.reasons),
                "evidence": {
                    "dispatch_id": dispatch_id,
                    "envelope_path": str(envelope_path) if envelope_path else None,
                    "attempt_path": str(attempt_path) if attempt_path else None,
                    "message_sha256": recorded_msg_sha,
                    "counterfactual_rows": cf_counts.get(market_id, 0),
                },
            }
        )

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "command": "scripts/audit_replay_readiness.py",
        "repo_root": str(repo_root),
        "read_only": True,
        "schema": "replay-readiness-audit/1",
        "totals": {
            "lineages": len(records),
            "by_level": {
                level.value: level_counts.get(level.value, 0)
                for level in ReadinessLevel
            },
            "by_reason": dict(sorted(reason_counts.items())),
        },
        "records": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="repository root holding data/ and runs/ (read-only)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit the report as JSON"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write the JSON report to this isolated path instead of stdout",
    )
    parser.add_argument(
        "--include-inventory",
        action="store_true",
        help="append the read-only data-asset inventory report",
    )
    parser.add_argument(
        "--no-quick-check",
        action="store_true",
        help="skip SQLite quick_check in the inventory scan",
    )
    args = parser.parse_args(argv)

    report = audit(args.repo_root)
    if args.include_inventory:
        report["inventory"] = scan_data_assets(
            args.repo_root / "data", quick_check=not args.no_quick_check
        )

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out is not None:
        out = args.out
        if out.resolve().is_relative_to((args.repo_root / "data").resolve()):
            parser.error(
                "refusing to write the audit report inside the "
                "authoritative data/ tree (issue #236 §四)"
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"report written to {out}", file=sys.stderr)
    elif args.json:
        print(payload)
    else:
        t = report["totals"]
        print(f"lineages audited : {t['lineages']}")
        for level, count in t["by_level"].items():
            print(f"  {level:<24} {count}")
        print("reason codes:")
        for reason, count in t["by_reason"].items():
            print(f"  {reason:<32} {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
