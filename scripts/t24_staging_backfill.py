#!/usr/bin/env python3
"""Issue #581 P3: one-shot deterministic backfill for stranded T-24
research artifacts (2026-10-16 .. now).

Production evidence (issue #581): the T-24 delegation channel was
degraded by (a) spawn_identity_untrusted / reconciled_identity_untrusted
rejections and (b) ~90% misjudged timeouts — the specialist DID write
staging research artifacts, but they were never promoted / never
ingested, so ``research_runs`` has zero new T-24 rows since 2026-10-15
and the dashboard research-quality page shows a large red "T-24 研究缺失"
band.

This script repairs the LEDGER SIDE only, deterministically and
idempotently. It never touches production data unless run with
``--apply`` (default is a dry-run plan only). It never rewrites an
existing row (INSERT ... ON CONFLICT(id) DO NOTHING + content verify,
the same #80 R1 contract save_research/record_v2_paper_commitment
enforce).

Two repair stages, both gated on the validator rules:

Stage 1 — promote stranded staging payloads (validator path):
    For each run's ``research/.staging/<key>.json`` that (i) validates
    via ``trader.research_v2.load_research_v2`` against the manifest
    candidate's market_id and (ii) has NO authoritative
    ``research/<key>.json`` yet, promote via the SAME
    ``promote_valid_research_v2`` authority the dispatcher uses
    (validate → stamp researched_at → atomic replace). A staging file
    whose authoritative file already exists is a leftover copy — kept
    in place as evidence, never overwritten.

Stage 2 — ingest authoritative research into research_runs:
    For each manifest candidate whose authoritative research file
    validates under the v2 contract and whose market has NO T24 row
    in ``research_runs`` for that artifact, insert one row in the SAME
    canonical v2 shape the (now retired) v2 paper pipeline used
    (``record_v2_paper_commitment``): id =
    ``edge-sized-v2:<run_id>:<market_id>``, phase='T24',
    created_at = the artifact's own researched_at (deterministic, never
    wall-clock now), assessment_json = the validated model dump. No
    strategies / orders / risk rows are fabricated (this is research
    ingestion only — paper commitments stay the live pipeline's
    authority).

Idempotency: re-running reports every row as already-present and
writes nothing. A row id that exists with DIFFERENT content fails
closed (StorageConflictError semantics) — never silently overwritten.

Read-only red line: with no --apply, the script only reads files and
the DB (read-only URI) and prints the plan.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trader.research_v2 import (  # noqa: E402
    ResearchV2Error,
    load_research_v2,
)

RUN_ID_RE = re.compile(r"^\d{8}T\d{6}Z$")

#: v2-era canonical T24 row id prefix (trader.strategy_versions
#: EDGE_SIZED_V2_ID_PREFIX — inlined to avoid importing the full
#: strategy registry at script-import time).
EDGE_SIZED_V2_ID_PREFIX = "edge-sized-v2:"


def _normalize_utc(value: str) -> str:
    """ISO timestamp -> canonical ``...Z`` form (storage.py
    _normalize_timestamp semantics: space separator and +00:00 offset
    are folded to Z so created_at matches the existing rows' shape)."""
    normalized = value.strip().replace(" ", "T")
    if normalized.endswith("+00:00"):
        normalized = normalized[:-6] + "Z"
    return normalized


def _manifest_candidates(run_dir: Path) -> dict[str, dict]:
    manifest_path = run_dir / "candidates.json"
    if not manifest_path.is_file():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        return {}
    return {
        str(c.get("candidate_key")): c
        for c in candidates
        if isinstance(c, dict) and c.get("candidate_key")
    }


def plan_run(run_dir: Path) -> dict:
    """One run's deterministic repair plan (no writes anywhere)."""
    run_id = run_dir.name
    by_key = _manifest_candidates(run_dir)
    research_dir = run_dir / "research"
    staging_dir = research_dir / ".staging"
    plan: dict = {
        "run_id": run_id,
        "candidates": len(by_key),
        "staging_promotions": [],
        "staging_conflicts": [],
        "staging_invalid": [],
        "ingest": [],
    }
    for key, candidate in sorted(by_key.items()):
        market_id = str(candidate.get("market_id") or "")
        if not market_id:
            continue
        staging = (
            staging_dir / f"{key}.json"
            if staging_dir.is_dir()
            else None
        )
        authoritative = research_dir / f"{key}.json"
        if staging is not None and staging.is_file():
            if authoritative.is_file():
                plan["staging_conflicts"].append(
                    {
                        "candidate_key": key,
                        "market_id": market_id,
                        "staging": str(staging),
                        "authoritative": str(authoritative),
                        "note": (
                            "authoritative file already exists — staging "
                            "kept as evidence, not promoted"
                        ),
                    }
                )
            else:
                try:
                    load_research_v2(staging, market_id)
                    plan["staging_promotions"].append(
                        {
                            "candidate_key": key,
                            "market_id": market_id,
                            "staging": str(staging),
                            "authoritative": str(authoritative),
                        }
                    )
                except (OSError, ValueError, ResearchV2Error) as exc:
                    plan["staging_invalid"].append(
                        {
                            "candidate_key": key,
                            "market_id": market_id,
                            "staging": str(staging),
                            "error": f"{type(exc).__name__}: {exc}"[:300],
                        }
                    )
        if not authoritative.is_file():
            continue
        try:
            assessment = load_research_v2(authoritative, market_id)
        except (OSError, ValueError, ResearchV2Error) as exc:
            plan["staging_invalid"].append(
                {
                    "candidate_key": key,
                    "market_id": market_id,
                    "authoritative": str(authoritative),
                    "error": (
                        "authoritative invalid: "
                        f"{type(exc).__name__}: {exc}"
                    )[:300],
                }
            )
            continue
        # NOTE: a run scheduled for a staging promotion (stage 1, applied)
        # gains its authoritative file during THIS execution, so the
        # ingest entry is emitted from the validated STAGING payload in
        # that case — handled by the caller after applying promotions.
        if staging is not None and staging.is_file() and not (
            authoritative.is_file()
        ):
            continue  # promotion candidates: caller re-plans after apply
        plan["ingest"].append(
            {
                "candidate_key": key,
                "market_id": market_id,
                "research_id": (
                    f"{EDGE_SIZED_V2_ID_PREFIX}{run_id}:{market_id}"
                ),
                "created_at": _normalize_utc(
                    str(assessment.researched_at)
                ),
                "assessment_json": assessment.model_dump_json(),
                "authoritative": str(authoritative),
            }
        )
    return plan


def collect_plans(runs_dir: Path, since: str) -> list[dict]:
    runs = sorted(
        p.name
        for p in runs_dir.iterdir()
        if RUN_ID_RE.fullmatch(p.name) and p.name >= since
    )
    return [plan_run(runs_dir / name) for name in runs]


def db_row_state(db_path: Path, plans: list[dict]) -> dict[str, str]:
    """Map research_id -> persisted assessment_json (read-only)."""
    state: dict[str, str] = {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        for plan in plans:
            for entry in plan["ingest"]:
                row = conn.execute(
                    "SELECT assessment_json FROM research_runs WHERE id = ?",
                    (entry["research_id"],),
                ).fetchone()
                if row is not None:
                    state[entry["research_id"]] = str(row[0])
    finally:
        conn.close()
    return state


def summarize(plans: list[dict], row_state: dict[str, str]) -> dict:
    promotions = sum(len(p["staging_promotions"]) for p in plans)
    conflicts = sum(len(p["staging_conflicts"]) for p in plans)
    invalid = sum(len(p["staging_invalid"]) for p in plans)
    ingest_total = sum(len(p["ingest"]) for p in plans)
    already = 0
    mismatch: list[str] = []
    fresh: list[dict] = []
    for plan in plans:
        for entry in plan["ingest"]:
            existing = row_state.get(entry["research_id"])
            if existing is None:
                fresh.append(entry)
            elif existing == entry["assessment_json"]:
                already += 1
            else:
                mismatch.append(entry["research_id"])
    return {
        "runs_scanned": len(plans),
        "staging_promotions": promotions,
        "staging_conflicts_kept": conflicts,
        "invalid_artifacts": invalid,
        "ingest_total": ingest_total,
        "ingest_already_present": already,
        "ingest_missing": len(fresh),
        "ingest_content_mismatch": mismatch,
        "missing_entries": fresh,
    }


def apply_promotions(plans: list[dict]) -> int:
    """Stage 1: promote valid stranded staging artifacts (validator path)."""
    from trader.delegation import promote_valid_research_v2

    applied = 0
    for plan in plans:
        for entry in plan["staging_promotions"]:
            promote_valid_research_v2(
                entry["staging"], entry["authoritative"], entry["market_id"]
            )
            applied += 1
    return applied


def apply_ingest(db_path: Path, missing_entries: list[dict]) -> int:
    """Stage 2: insert the deterministic research_runs rows (idempotent)."""
    inserted = 0
    conn = sqlite3.connect(str(db_path))
    try:
        for entry in missing_entries:
            cur = conn.execute(
                """
                INSERT INTO research_runs(
                    id, market_id, phase, created_at, assessment_json
                ) VALUES (?, ?, 'T24', ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    entry["research_id"],
                    entry["market_id"],
                    entry["created_at"],
                    entry["assessment_json"],
                ),
            )
            if cur.rowcount == 0:
                existing = conn.execute(
                    "SELECT market_id, phase, assessment_json"
                    " FROM research_runs WHERE id = ?",
                    (entry["research_id"],),
                ).fetchone()
                if existing is None or (
                    existing[0] != entry["market_id"]
                    or existing[1] != "T24"
                    or existing[2] != entry["assessment_json"]
                ):
                    conn.rollback()
                    raise RuntimeError(
                        "research_runs.id="
                        f"{entry['research_id']!r} exists with different "
                        "content — fail closed (never overwrite)"
                    )
            else:
                inserted += 1
        conn.commit()
    finally:
        conn.close()
    return inserted


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="t24_staging_backfill.py",
        description=(
            "issue #581 P3: deterministic backfill of stranded T-24 "
            "staging research (promote via validator + ingest research_runs); "
            "dry-run plan by default, --apply to write"
        ),
    )
    parser.add_argument(
        "--runs-dir",
        default=str(REPO_ROOT / "runs"),
        help="runs/ root (default: <repo>/runs)",
    )
    parser.add_argument(
        "--db",
        default=str(REPO_ROOT / "data" / "trader.db"),
        help="trader.db path (default: <repo>/data/trader.db)",
    )
    parser.add_argument(
        "--since",
        default="20261016",
        help="first run id to consider (default: 20261016 = issue #581 window)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="actually promote + ingest (default: dry-run plan only)",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="emit the full plan as one JSON document",
    )
    args = parser.parse_args(argv)

    runs_dir = Path(args.runs_dir)
    db_path = Path(args.db)
    if not runs_dir.is_dir():
        print(f"BACKFILL-FAILED: runs dir not found: {runs_dir}", file=sys.stderr)
        return 2

    plans = collect_plans(runs_dir, args.since)
    row_state = db_row_state(db_path, plans) if db_path.is_file() else {}
    summary = summarize(plans, row_state)

    if args.as_json:
        print(
            json.dumps(
                {"summary": {k: v for k, v in summary.items()
                             if k != "missing_entries"},
                 "plans": plans},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"runs scanned: {summary['runs_scanned']}")
        print(f"staging promotions (validator-pass, no authoritative): "
              f"{summary['staging_promotions']}")
        print(f"staging conflicts (authoritative exists, kept as evidence): "
              f"{summary['staging_conflicts_kept']}")
        print(f"invalid artifacts (fail-closed, skipped): "
              f"{summary['invalid_artifacts']}")
        print(f"research_runs ingest total: {summary['ingest_total']}")
        print(f"  already present (idempotent no-op): "
              f"{summary['ingest_already_present']}")
        print(f"  missing (would insert): {summary['ingest_missing']}")
        if summary["ingest_content_mismatch"]:
            print(f"  CONTENT MISMATCH (fail closed, never overwritten): "
                  f"{summary['ingest_content_mismatch']}")

    if not args.apply:
        print("dry-run: nothing written (pass --apply to promote + ingest)")
        return 0

    if summary["ingest_content_mismatch"]:
        print(
            "BACKFILL-FAILED: content mismatch on existing rows — "
            "refusing to continue (fail closed)",
            file=sys.stderr,
        )
        return 2

    promoted = apply_promotions(plans)
    print(f"applied staging promotions: {promoted}")
    # Re-plan AFTER promotions: freshly promoted authoritative files now
    # join the ingest set (the plan is a pure function of disk state).
    plans = collect_plans(runs_dir, args.since)
    row_state = db_row_state(db_path, plans)
    summary = summarize(plans, row_state)
    inserted = apply_ingest(db_path, summary["missing_entries"])
    print(f"applied research_runs inserts: {inserted}")
    # Idempotency proof: re-run the dry-run — everything must be no-op.
    plans2 = collect_plans(runs_dir, args.since)
    state2 = db_row_state(db_path, plans2)
    check = summarize(plans2, state2)
    print(
        "post-apply idempotency check: missing now "
        f"{check['ingest_missing']}, promotions now "
        f"{check['staging_promotions']}"
    )
    if check["ingest_missing"] or check["staging_promotions"]:
        print(
            "BACKFILL-FAILED: post-apply state is not idempotent-clean",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
