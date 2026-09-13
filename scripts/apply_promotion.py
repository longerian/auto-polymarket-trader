#!/usr/bin/env python3
"""CLI for applying human-approved promotion actions (issue #42).

This is a narrow, deterministic command that accepts structured input —
not natural language.  It validates stale-review protection independently
and never places orders or alters risk/trading mode.

Usage:
    python scripts/apply_promotion.py promote \
        --db trader.db --config config.toml \
        --experiment-id exp-abc123 \
        --evidence-hash sha256:... \
        --actor alice@example.com \
        [--rationale "Better hit rate in paired eval"]

    python scripts/apply_promotion.py keep_shadow ...
    python scripts/apply_promotion.py retire ...

Exit codes:
    0 — success
    1 — validation failure (stale review, identity mismatch, etc.)
    2 — file/DB errors
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.experiment_tracker import load_experiment  # noqa: E402
from trader.lessons.lineage_runtime import (  # noqa: E402
    record_outcome_from_promotion_action,
)
from trader.promotion_decision import HumanAction  # noqa: E402
from trader.promotion_executor import (  # noqa: E402
    PromotionError,
    execute_promotion_action,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Apply a human-approved promotion action. "
            "Requires explicit structured input — not natural language."
        )
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    # Common arguments
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--db", required=True, type=Path, help="Path to SQLite database"
    )
    common.add_argument(
        "--config", required=True, type=Path, help="Path to config.toml"
    )
    common.add_argument(
        "--experiment-id", required=True, help="Experiment tracker ID"
    )
    common.add_argument(
        "--evidence-hash",
        required=True,
        help="Promotion evidence bundle hash the human reviewed",
    )
    common.add_argument(
        "--actor", required=True, help="Identity of the decision-maker"
    )
    common.add_argument(
        "--rationale", default=None, help="Optional rationale/comment"
    )
    common.add_argument(
        "--audit-dir",
        type=Path,
        default=None,
        help="Override audit directory (default: data/evolution/audit)",
    )
    common.add_argument(
        "--tracker-dir",
        type=Path,
        default=None,
        help="Override experiment tracker directory",
    )
    common.add_argument(
        "--parameters-hash",
        default=None,
        help="Parameters hash the human reviewed (candidate definition identity)",
    )
    common.add_argument(
        "--paired-eval-path",
        type=Path,
        default=None,
        help="Path to canonical paired-eval-latest.json for authoritative evidence verification",
    )

    promote_parser = subparsers.add_parser(
        "promote", parents=[common], help="Promote candidate → live (retire old live)"
    )
    # P0-4: --parameters-hash is mandatory for promote
    promote_parser.set_defaults(require_parameters_hash=True)

    subparsers.add_parser(
        "keep_shadow", parents=[common], help="Keep shadow; zero lifecycle mutation"
    )
    subparsers.add_parser(
        "retire", parents=[common], help="Retire candidate; never touch live baseline"
    )

    args = parser.parse_args()

    # P0-4: --parameters-hash is mandatory for promote subcommand
    if args.action == "promote" and not getattr(args, "parameters_hash", None):
        parser.error("--parameters-hash is required for the promote subcommand")

    # P0-1: --paired-eval-path is mandatory for promote subcommand
    if args.action == "promote" and not getattr(args, "paired_eval_path", None):
        parser.error("--paired-eval-path is required for the promote subcommand")

    action_map = {
        "promote": HumanAction.PROMOTE,
        "keep_shadow": HumanAction.KEEP_SHADOW,
        "retire": HumanAction.RETIRE,
    }
    action = action_map[args.action]

    # P0-4: Recovery is handled inside execute_promotion_action() under
    # the lifecycle lock — no separate recovery call here.

    try:
        result = execute_promotion_action(
            action=action,
            db_path=args.db,
            config_path=args.config,
            experiment_id=args.experiment_id,
            expected_evidence_hash=args.evidence_hash,
            actor=args.actor,
            rationale=args.rationale,
            audit_dir=args.audit_dir,
            tracker_dir=args.tracker_dir,
            expected_parameters_hash=args.parameters_hash,
            paired_eval_path=args.paired_eval_path,
        )
    except PromotionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite_error_proxy()) as exc:
        print(f"FILE/DB ERROR: {exc}", file=sys.stderr)
        return 2

    # Report
    # ── P1-2 (final review): terminal promotion outcome into the
    # intervention lineage — evidence from the actual decision record
    # + paired evaluation payload (never hand-injected). Idempotent;
    # failure is a warning, not a pipeline break.
    lineage_warning = None
    try:
        record = load_experiment(args.experiment_id, tracker_dir=args.tracker_dir)
        paired_eval = None
        if getattr(args, "paired_eval_path", None) and Path(
            args.paired_eval_path
        ).exists():
            try:
                paired_eval = json.loads(
                    Path(args.paired_eval_path).read_text(encoding="utf-8")
                )
            except (json.JSONDecodeError, OSError):
                paired_eval = None
        if record is not None:
            lineage_warning = record_outcome_from_promotion_action(
                experiment_id=args.experiment_id,
                proposal_id=record.proposal_id,
                human_action=action.value,
                paired_eval=paired_eval,
                decision={
                    "decision_id": result.decision_record.decision_id,
                    "rationale": getattr(args, "rationale", None),
                },
            )
    except Exception as exc:  # noqa: BLE001
        lineage_warning = f"lineage-outcome: {type(exc).__name__}: {exc}"
    print(
        json.dumps(
            {
                "decision_id": result.decision_record.decision_id,
                "human_action": result.decision_record.human_action.value,
                "strategy_key": result.decision_record.strategy_key,
                "candidate_version": result.decision_record.candidate_version,
                "lifecycle_changed": result.lifecycle_changed,
                "audit_path": result.audit_path,
                "before_after_lifecycle_snapshot": (
                    result.decision_record.before_after_lifecycle_snapshot
                ),
                **({"lineage_warning": lineage_warning} if lineage_warning else {}),
            },
            indent=2,
        )
    )
    return 0


def sqlite_error_proxy():
    """Return sqlite3.Error for use in except clauses (lazy import)."""
    import sqlite3

    return sqlite3.Error


if __name__ == "__main__":
    sys.exit(main())
