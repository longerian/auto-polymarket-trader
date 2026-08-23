#!/usr/bin/env python3
"""OpenClaw delegation ledger helper (Issue #77 Phase 1, minimal).

Appends one ``DelegationRecord`` (see ``trader/delegation.py``) to the
run-local JSONL ledger ``runs/<RUN_ID>/delegations.jsonl``. The main
orchestrator uses this to persist non-sensitive delegation metadata
(requested vs effective model, fallback layer/reason, validation
result). Phase 1 writes this local artifact only — never a production
DB table — and the record validator rejects secret-like content.

Usage:

    python scripts/openclaw_delegation.py \
        --run <RUN_ID> \
        --record-json '{"task_id": "...", "phase": "t24_research", ...}'

    # or read the payload from a file:
    python scripts/openclaw_delegation.py --run <RUN_ID> --record-file rec.json

    # Phase 2 hindsight mode (issue #77): daily-review delegation ledger,
    # deterministic path data/hindsight-gaps/delegations-<YYYY-MM-DD>.jsonl
    # (append-only attempt ledger; task_id disambiguates retries):
    python scripts/openclaw_delegation.py \
        --hindsight-date 2026-08-23 \
        --record-json '{"task_id": "2026-08-23-hindsight-<market_id>", ...}'
"""

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.delegation import (  # noqa: E402
    append_delegation_record,
    default_ledger_path,
    evolution_ledger_path,
    hindsight_ledger_path,
    record_from_mapping,
    t2_escalation_ledger_path,
    validate_evolution_task_identity,
    validate_hindsight_task_identity,
    validate_t2_task_identity,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="openclaw_delegation",
        description=(
            "Append one delegation metadata record to the run-local "
            "delegations.jsonl ledger (Issue #77 Phase 1)."
        ),
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", help="daily run ID (Phase 1 run ledger)")
    mode.add_argument(
        "--hindsight-date",
        help=(
            "Phase 2 hindsight ledger date (YYYY-MM-DD); writes to "
            "data/hindsight-gaps/delegations-<date>.jsonl"
        ),
    )
    mode.add_argument(
        "--t2-escalation",
        action="store_const",
        const=True,
        default=None,
        help=(
            "Phase 4 T-2 escalation ledger; requires --t2-market and "
            "--t2-ambiguity-id. task_id = <ambiguity_id>-a<attempt>, "
            "phase=t2_escalation, subject_id=market_id"
        ),
    )
    mode.add_argument(
        "--evolution-snapshot",
        help=(
            "Phase 3 evolution ledger snapshot id (evo-<16 hex>); writes "
            "to data/evolution/delegations.jsonl (append-only attempt "
            "ledger; task_id = <snapshot_id>-a<attempt>)"
        ),
    )
    parser.add_argument(
        "--runs-dir",
        default=str(PROJECT_ROOT / "runs"),
        help="runs directory (default: repo runs/, --run mode only)",
    )
    parser.add_argument(
        "--data-dir",
        default=str(PROJECT_ROOT / "data"),
        help="data directory (default: repo data/, hindsight/evolution/t2 modes)",
    )
    parser.add_argument(
        "--t2-market",
        help="escalated market id (--t2-escalation mode)",
    )
    parser.add_argument(
        "--t2-ambiguity-id",
        help="escalated ambiguity id (--t2-escalation mode)",
    )
    parser.add_argument(
        "--t2-workflow",
        help="owning T-2 workflow id (--t2-escalation mode, required)",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--record-json",
        help="DelegationRecord payload as a JSON string",
    )
    source.add_argument(
        "--record-file",
        help="DelegationRecord payload as a JSON file path",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.record_file:
        raw = Path(args.record_file).read_text(encoding="utf-8")
    else:
        raw = args.record_json
    try:
        payload = json.loads(raw)
        record = record_from_mapping(payload)
    except ValidationError:
        # Pydantic's error text echoes the raw input payload; never print
        # it (the payload may contain a secret we must not log).
        print(
            "error: invalid delegation record: schema validation failed "
            "(input redacted)",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:
        # Controlled messages only (e.g. secret-like rejection reports the
        # field name and category, never the matched value). Fail closed;
        # never persist a bad record.
        print(
            f"error: invalid delegation record: {exc} (input redacted)",
            file=sys.stderr,
        )
        return 2

    if args.hindsight_date is not None:
        try:
            ledger = hindsight_ledger_path(args.data_dir, args.hindsight_date)
            validate_hindsight_task_identity(
                task_id=record.task_id,
                phase=record.phase,
                subject_id=record.subject_id,
                review_date=args.hindsight_date,
            )
        except ValueError as exc:
            print(f"error: {exc} (input redacted)", file=sys.stderr)
            return 2
    elif args.t2_escalation is not None:
        if not args.t2_market or not args.t2_ambiguity_id or not args.t2_workflow:
            print(
                "error: --t2-escalation requires --t2-market, "
                "--t2-ambiguity-id and --t2-workflow (input redacted)",
                file=sys.stderr,
            )
            return 2
        try:
            error = validate_t2_task_identity(
                task_id=record.task_id,
                phase=record.phase,
                subject_id=record.subject_id,
                ambiguity_id=args.t2_ambiguity_id,
                market_id=args.t2_market,
                expected_workflow_id=args.t2_workflow,
                workflow_id=record.workflow_id,
            )
            if error is not None:
                print(f"error: {error} (input redacted)", file=sys.stderr)
                return 2
            ledger = t2_escalation_ledger_path(args.data_dir)
        except ValueError as exc:
            print(f"error: {exc} (input redacted)", file=sys.stderr)
            return 2
    elif args.evolution_snapshot is not None:
        try:
            ledger, identity_error = validate_evolution_task_identity(
                task_id=record.task_id,
                phase=record.phase,
                subject_id=record.subject_id,
                snapshot_id=args.evolution_snapshot,
                data_dir=args.data_dir,
            )
            if identity_error is not None:
                print(f"error: {identity_error} (input redacted)", file=sys.stderr)
                return 2
        except ValueError as exc:
            print(f"error: {exc} (input redacted)", file=sys.stderr)
            return 2
    else:
        ledger = default_ledger_path(args.runs_dir, args.run)
    append_delegation_record(record, ledger)
    print(f"appended {record.task_id} -> {ledger}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
