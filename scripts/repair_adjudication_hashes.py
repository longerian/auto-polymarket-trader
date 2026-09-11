#!/usr/bin/env python3
"""Repair null case_hash entries in adjudication-state.json (issue #142).

Background: the 2026-09-10 manual adjudication drain called
``mark_case_completed`` with ``case_hash=None`` for 20 cases. Discovery's
idempotency check skips a completed case only when the stored case_hash
matches the recomputed hash, so entries with ``case_hash: null`` are
re-discovered as READY on every run and re-appended to
``pending-judge-cases.json`` even though adjudication already finished.

This script deterministically recomputes the case_hash from the
``research_runs`` DB table (same algorithm as discovery) and patches the
completed entries in place. A timestamped backup of the state file is
written before any mutation. Default mode is dry-run; pass ``--apply``
to write.

Ref: https://github.com/longerian/auto-polymarket-trader/issues/142
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from discover_judge_cases import _compute_case_hash, _parse_cutoff  # noqa: E402
from trader.dbpaths import guard_live_db  # noqa: E402


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def repair_state(
    db_path: Path,
    state_path: Path,
    apply: bool,
) -> int:
    guard_live_db(db_path)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        print(f"ERROR: {state_path} has unexpected top-level shape")
        return 2

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, market_id, phase, assessment_json FROM research_runs"
        ).fetchall()
    finally:
        conn.close()
    by_case_id = {str(r["id"]): r for r in rows}

    repaired = 0
    skipped = 0
    for key, entry in sorted(state.items()):
        if not isinstance(entry, dict):
            continue
        if not (entry.get("completed") is True and entry.get("all_succeeded") is True):
            continue
        if entry.get("case_hash"):
            continue  # already carries a usable hash
        case_id = key.rsplit("_v", 1)[0]
        row = by_case_id.get(case_id)
        if row is None:
            print(f"SKIP {key}: no research_runs row for case {case_id}")
            skipped += 1
            continue
        assessment_raw = str(row["assessment_json"])
        try:
            assessment = json.loads(assessment_raw)
        except json.JSONDecodeError:
            assessment = {}
        cutoff_at = None
        try:
            cutoff_at = _parse_cutoff(assessment) if assessment else None
        except ValueError as exc:
            # Malformed timestamp in a completed entry (DB drift): skip
            # rather than abort the whole repair (subagent review P2).
            print(f"SKIP {key}: invalid cutoff ({exc})")
            skipped += 1
            continue
        new_hash = _compute_case_hash(
            case_id,
            str(row["market_id"]),
            str(row["phase"]),
            cutoff_at,
            assessment_raw,
        )
        print(f"REPAIR {key}: case_hash null -> {new_hash}")
        entry["case_hash"] = new_hash
        repaired += 1

    if not apply:
        print(f"\nDry-run complete: {repaired} repairable, {skipped} skipped. "
              "Re-run with --apply to write.")
        return 0

    if repaired == 0:
        print("Nothing to repair.")
        return 0

    backup = state_path.with_name(state_path.name + f".bak-{_now_stamp()}")
    shutil.copy2(state_path, backup)
    # Atomic write (subagent review P2): never truncate the live state file
    # in place — a crash mid-write would corrupt it and discovery then
    # fails closed until manual recovery from the backup.
    tmp_path = state_path.with_name(state_path.name + f".tmp-{_now_stamp()}")
    tmp_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, state_path)
    print(f"\nApplied {repaired} repair(s); {skipped} skipped. "
          f"Backup written to {backup}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--db", type=Path, default=None,
        help="Path to trader.db (default: resolved data/trader.db)",
    )
    parser.add_argument(
        "--state", type=Path,
        default=PROJECT_ROOT / "data/research-bench/adjudication-state.json",
        help="Path to adjudication-state.json",
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Write the repaired state (default: dry-run)",
    )
    args = parser.parse_args()

    db_path = args.db
    if db_path is None:
        from trader.dbpaths import resolve_db_path
        db_path = resolve_db_path()
    return repair_state(Path(db_path), args.state, args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
