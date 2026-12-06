#!/usr/bin/env python3
"""Issue #650: one-shot deterministic backfill for T-24 research runs
stranded by the v2-read-side persistence break (2026-11-30 .. fix date).

Root cause (#650): after the v2 challenger retirement (#415) the daily
finalize lost its v2-shaped reader, so v2 (market-blind) delegation
artifacts were written to disk but never ingested into research_runs.
The fix restores the reader; this script replays the SAME production
finalize over the stranded runs to ingest the missing rows.

Contract (mirrors t24_staging_backfill.py, issue #581):
- dry-run by default; --apply writes.
- The production run dirs are NEVER mutated: each run is copied to a
  scratch dir, the stale strategy-plan artifacts are removed in the COPY
  (they were written by the broken finalize and would short-circuit the
  replay), and finalize recomputes from the authoritative research
  artifacts + persisted market snapshots.
- Writes go to the DB via the production save_research (idempotent,
  fail-closed on content conflict — the #80 R1 contract).
- created_at is the run's own decision time (run id encodes UTC), never
  wall-clock now.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_PLAN_ARTIFACTS = (
    "strategy-plan.json",
    "strategy-plan.md",
    "strategy-plan.inputs.sha256",
)


def _run_ids(runs_dir: Path, since: str) -> list[str]:
    return sorted(
        p.name
        for p in runs_dir.iterdir()
        if p.name.isdigit() is False
        and p.name[0].isdigit()
        and p.name >= since
        and (p / "research").is_dir()
        and (p / "candidates.json").is_file()
    )


def replay_run(storage, config, runs_dir: Path, run_id: str):
    """Replay one run in a scratch copy; returns status Counter."""
    from trader.daily import finalize_daily_run

    scratch = Path(tempfile.mkdtemp(prefix=f"i650-{run_id}-"))
    try:
        dst = scratch / run_id
        shutil.copytree(runs_dir / run_id, dst)
        for name in _PLAN_ARTIFACTS:
            (dst / name).unlink(missing_ok=True)
        now = datetime.strptime(run_id, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )
        result = finalize_daily_run(
            storage=storage,
            config=config,
            runs_dir=scratch,
            run_id=run_id,
            now=now,
            preflight_strategy=lambda strategy_id, at: None,
        )
        import json

        plan = json.loads(result.plan_json.read_text(encoding="utf-8"))
        return Counter(c.get("research_status") for c in plan["candidates"])
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="t24_v2_research_backfill.py",
        description=(
            "issue #650: replay the (fixed) daily finalize over stranded "
            "runs to ingest missing T-24 research rows; dry-run by default"
        ),
    )
    parser.add_argument("--runs-dir", default=str(REPO_ROOT / "runs"))
    parser.add_argument("--db", default=str(REPO_ROOT / "data" / "trader.db"))
    parser.add_argument("--since", default="20261130")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)

    runs_dir = Path(args.runs_dir)
    if not runs_dir.is_dir():
        print(f"BACKFILL-FAILED: runs dir not found: {runs_dir}", file=sys.stderr)
        return 2

    from trader.config import load_config
    from trader.storage import Storage

    config = load_config()
    run_ids = _run_ids(runs_dir, args.since)
    print(f"runs to replay ({args.since}..): {len(run_ids)}")

    if not args.apply:
        # dry-run: replay against a throwaway COPY of the DB
        tmp = Path(tempfile.mkdtemp(prefix="i650-dry-"))
        db = tmp / "trader.db"
        shutil.copy(args.db, db)
        storage = Storage.open(db)
    else:
        storage = Storage.open(Path(args.db))

    before = storage.conn.execute(
        "SELECT COUNT(*) FROM research_runs WHERE phase='T24'"
    ).fetchone()[0]
    try:
        for run_id in run_ids:
            status = replay_run(storage, config, runs_dir, run_id)
            print(f"{run_id} {dict(status)}")
    finally:
        after = storage.conn.execute(
            "SELECT COUNT(*) FROM research_runs WHERE phase='T24'"
        ).fetchone()[0]
        if not args.apply:
            storage.close()
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            storage.close()
    print(f"T24 rows {before} -> {after} (+{after - before})")
    print("dry-run: nothing persisted (pass --apply)" if not args.apply else "applied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
