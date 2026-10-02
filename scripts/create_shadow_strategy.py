#!/usr/bin/env python
"""CLI entry point for creating a shadow strategy from a proposal.

⚠️ BYPASSES GATES (PR #355 review, P2-4): this script skips the #353
pre-shadow lineage gate, the #41 budget firewall and the #40 evidence
watermark. It must NOT be used for new submissions — the runbook
already forbids direct invocation. Use scripts/submit_proposal.py
(the deterministic firewall) instead. This script is scheduled to be
absorbed into the firewall; until then it is kept only for historical
reference and requires an explicit override flag.

Usage:
    python scripts/submit_proposal.py --proposal <p> --config config.toml

    # (discouraged) direct materializer, explicit gate bypass:
    python scripts/create_shadow_strategy.py \
        --proposal data/evolution/proposals/evo-20260811-001.json \
        --config config.toml \
        --i-know-this-bypasses-gates --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trader.proposal import StrategyProposal
from trader.shadow_materializer import MaterializationStatus, materialize_shadow


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a shadow strategy from a validated proposal "
                    "(⚠️ bypasses gates — see module docstring)"
    )
    parser.add_argument(
        "--i-know-this-bypasses-gates",
        action="store_true",
        help="EXPLICIT OVERRIDE: acknowledge this script bypasses the #353 "
             "lineage gate, the #41 budget firewall and the #40 evidence "
             "watermark. Use scripts/submit_proposal.py instead.",
    )
    parser.add_argument(
        "--proposal",
        required=True,
        help="Path to proposal JSON file",
    )
    parser.add_argument(
        "--config",
        default="config.toml",
        help="Path to config TOML file (default: config.toml)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and compute but do not write changes",
    )
    parser.add_argument(
        "--receipts-dir",
        default=None,
        help="Override audit receipt directory (default: data/evolution/receipts)",
    )
    parser.add_argument(
        "--lock-dir",
        default=None,
        help="Override lock file directory (default: data/evolution)",
    )
    args = parser.parse_args()

    # P2-4 (PR #355 review): default-deny. This entry point bypasses
    # the submission firewall — refuse to run unless the caller
    # explicitly acknowledges the bypass. Scheduled for absorption
    # into submit_proposal.py; not refactored further in this PR.
    if not args.i_know_this_bypasses_gates:
        print(
            "REFUSED: create_shadow_strategy.py bypasses the #353 lineage "
            "gate, #41 budget firewall and #40 evidence watermark. Use "
            "scripts/submit_proposal.py (the deterministic firewall). To "
            "override anyway, pass --i-know-this-bypasses-gates.",
            file=sys.stderr,
        )
        return 2

    # Load proposal
    proposal_path = Path(args.proposal)
    if not proposal_path.exists():
        print(f"error: proposal file not found: {proposal_path}", file=sys.stderr)
        return 1

    try:
        proposal_data = json.loads(proposal_path.read_text())
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON in proposal: {exc}", file=sys.stderr)
        return 1

    try:
        proposal = StrategyProposal.model_validate(proposal_data)
    except Exception as exc:
        print(f"error: invalid proposal schema: {exc}", file=sys.stderr)
        return 1

    # Materialize
    receipts_dir = Path(args.receipts_dir) if args.receipts_dir else None
    lock_dir = Path(args.lock_dir) if args.lock_dir else None
    result = materialize_shadow(
        proposal,
        config_path=args.config,
        dry_run=args.dry_run,
        receipts_dir=receipts_dir,
        lock_dir=lock_dir,
    )

    # Report
    print(f"Status: {result.status.value}")
    print(f"Proposal: {result.proposal_id}")
    print(f"Fingerprint: {result.fingerprint[:16]}…")
    print(f"Message: {result.message}")
    if result.shadow_version:
        print(f"Shadow version: {result.shadow_version}")
    if result.receipt_path:
        print(f"Receipt: {result.receipt_path}")

    if result.status is MaterializationStatus.CREATED:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
