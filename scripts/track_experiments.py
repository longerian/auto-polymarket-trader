#!/usr/bin/env python3
"""CLI for querying experiment tracker state (issue #41).

Usage:
    python scripts/track_experiments.py --list
    python scripts/track_experiments.py --list --status collecting
    python scripts/track_experiments.py --show <experiment_id>
    python scripts/track_experiments.py --update <id> --paired-samples 45 --status collecting
    python scripts/track_experiments.py --register --proposal <path> --shadow-version 1.2.0
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.experiment_tracker import (  # noqa: E402
    TRACKER_DIR,
    ExperimentRecord,
    list_experiments,
    load_experiment,
    register_experiment,
    retire_experiment,
    save_experiment,
    update_experiment_status,
)
from trader.proposal import StrategyProposal  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Track shadow experiment lifecycle state."
    )
    parser.add_argument(
        "--tracker-dir",
        type=Path,
        default=TRACKER_DIR,
        help="Override tracker directory",
    )
    sub = parser.add_subparsers(dest="command")

    # list
    list_parser = sub.add_parser("list", help="List all experiments")
    list_parser.add_argument(
        "--status",
        default=None,
        help="Filter by status",
    )

    # show
    show_parser = sub.add_parser("show", help="Show a single experiment")
    show_parser.add_argument("experiment_id")

    # register
    reg_parser = sub.add_parser("register", help="Register a new experiment")
    reg_parser.add_argument("--proposal", required=True, type=Path)
    reg_parser.add_argument("--shadow-version", required=True)

    # update
    upd_parser = sub.add_parser("update", help="Update experiment state")
    upd_parser.add_argument("experiment_id")
    upd_parser.add_argument("--paired-samples", type=int)
    upd_parser.add_argument(
        "--status",
        choices=["collecting", "retired", "promoted"],
        help="Only non-gate statuses (collecting/retired/promoted). "
        "Gate-derived statuses (hold/rejected/ready_for_human_review) "
        "can only be set via sync_experiment_report.",
    )
    upd_parser.add_argument("--last-evaluation-file", type=Path)
    upd_parser.add_argument("--last-notification")
    upd_parser.add_argument("--last-evidence-hash")
    upd_parser.add_argument("--last-notified-hash")

    # retire
    ret_parser = sub.add_parser("retire", help="Retire an experiment")
    ret_parser.add_argument("experiment_id")

    args = parser.parse_args()

    if args.command == "list" or (args.command is None and not args.tracker_dir):
        records = list_experiments(args.tracker_dir, status=args.status)
        if not records:
            print("No experiments found.")
            return 0
        for r in records:
            print(
                f"  {r.experiment_id}  {r.strategy_key} "
                f"v{r.base_version}→v{r.shadow_version}  "
                f"status={r.status}  samples={r.paired_samples} ({r.sample_tier})"
            )
        return 0

    if args.command == "show":
        record = load_experiment(args.experiment_id, args.tracker_dir)
        if record is None:
            print(f"Experiment not found: {args.experiment_id}", file=sys.stderr)
            return 1
        print(json.dumps(record.to_dict(), indent=2, sort_keys=True))
        return 0

    if args.command == "register":
        proposal_data = json.loads(args.proposal.read_text(encoding="utf-8"))
        proposal = StrategyProposal.model_validate(proposal_data)
        record = register_experiment(
            proposal,
            args.shadow_version,
            tracker_dir=args.tracker_dir,
        )
        print(f"Registered: {record.experiment_id}")
        print(json.dumps(record.to_dict(), indent=2, sort_keys=True))
        return 0

    if args.command == "update":
        last_eval = None
        if args.last_evaluation_file:
            last_eval = json.loads(
                args.last_evaluation_file.read_text(encoding="utf-8")
            )
        record = update_experiment_status(
            args.experiment_id,
            paired_samples=args.paired_samples,
            last_evaluation=last_eval,
            status=args.status,
            last_notification=args.last_notification,
            last_evaluation_hash=args.last_evidence_hash,
            last_notified_hash=args.last_notified_hash,
            tracker_dir=args.tracker_dir,
        )
        if record is None:
            print(f"Experiment not found: {args.experiment_id}", file=sys.stderr)
            return 1
        print(f"Updated: {record.experiment_id} status={record.status}")
        return 0

    if args.command == "retire":
        record = retire_experiment(args.experiment_id, args.tracker_dir)
        if record is None:
            print(f"Experiment not found: {args.experiment_id}", file=sys.stderr)
            return 1
        print(f"Retired: {record.experiment_id}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
