#!/usr/bin/env python3
"""Close experiment trackers whose candidate strategy left shadow/paper (issue #359).

Background: ``football_1x2_bounded_loss@1.2.0`` was retired (falsified) via a
lifecycle path that bypassed ``apply_promotion.py``, leaving tracker
``exp-15f3006fc38d8a6b`` in ``hold``. Evolution review then kept evaluating
the retired candidate and crashed in ``paired_evaluator``.

This script cross-checks every active-status tracker experiment against the
``strategy_definitions`` lifecycle in the DB and closes (status → ``retired``,
the tracker's existing terminal vocabulary for "ended without promotion")
experiments whose candidate is no longer ``shadow``/``paper``.

Idempotent: already-terminal experiments are never touched. Experiments whose
candidate definition is missing from the DB are reported as ``unverifiable``
and never auto-closed (fail-closed).

Usage:
    python scripts/close_retired_experiments.py --db data/trader.db          # dry-run
    python scripts/close_retired_experiments.py --db data/trader.db --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.dbpaths import resolve_db_path  # noqa: E402
from trader.experiment_tracker import (  # noqa: E402
    TRACKER_DIR,
    close_stale_active_experiments,
    find_stale_active_experiments,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Close tracker experiments whose candidate strategy "
        "left shadow/paper lifecycle (issue #359)."
    )
    parser.add_argument("--db", default=None, type=Path)
    parser.add_argument(
        "--tracker-dir",
        type=Path,
        default=None,
        help="Override experiment tracker directory "
        f"(default: {TRACKER_DIR})",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually close experiments (default: dry-run, no writes).",
    )
    args = parser.parse_args()

    db_path = resolve_db_path(args.db)

    if args.apply:
        report = close_stale_active_experiments(db_path, args.tracker_dir)
    else:
        stale, unverifiable = find_stale_active_experiments(
            db_path, args.tracker_dir
        )
        report = {
            "closed": [],
            "would_close": [r.experiment_id for r in stale],
            "unverifiable": [r.experiment_id for r in unverifiable],
        }

    print(json.dumps(report, indent=2, sort_keys=True))
    mode = "applied" if args.apply else "dry-run (no writes; pass --apply)"
    print(f"[close_retired_experiments] {mode}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
