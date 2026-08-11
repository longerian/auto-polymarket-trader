#!/usr/bin/env python3
"""CLI for running evolution evidence collection (issue #41).

Designed to be called by OpenClaw cron or manual review.

Usage:
    python scripts/run_evolution_review.py --db data/trader.db --config config.toml
    python scripts/run_evolution_review.py --db data/trader.db --output data/evolution/evidence-latest.json

The recommendation logic uses the evidence watermark to determine whether
≥30 **new** resolved observations have accumulated since the last similar
proposal — not just the cumulative total.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.evidence_watermark import (  # noqa: E402
    check_new_evidence_trigger,
    DEFAULT_WATERMARK_PATH,
)
from trader.evolution_evidence import collect_evidence  # noqa: E402
from trader.proposal_budget import MIN_RESOLVED_SAMPLES  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect structured evidence for evolution review."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--watermark",
        type=Path,
        default=None,
        help="Override evidence watermark file path",
    )
    args = parser.parse_args()

    evidence = collect_evidence(args.db, args.config)

    # Add evolution review metadata with watermark-based trigger check
    resolved = evidence.get("resolved_sample_count", 0)
    strategy_key = (
        evidence.get("config_summary", {}).get("active_strategy_key", "")
    )
    active_shadow_count = len(evidence.get("active_experiments", []))

    # Check watermark for new-evidence trigger
    trigger_check = check_new_evidence_trigger(
        strategy_key,
        resolved,
        path=args.watermark,
    )

    # Determine recommendation
    has_repeating_patterns = _check_repeating_patterns(evidence)
    has_eval_failures = _check_eval_failures(evidence)

    if active_shadow_count > 0:
        recommendation = "active_shadow_exists_no_new_proposal"
        trigger = False
    elif trigger_check["trigger"] or has_repeating_patterns or has_eval_failures:
        recommendation = "evidence_sufficient"
        trigger = True
    else:
        recommendation = "insufficient_new_evidence_no_proposal"
        trigger = False

    evidence["evolution_review"] = {
        "sufficient_evidence": trigger,
        "recommendation": recommendation,
        "trigger_reason": trigger_check["reason"],
        "new_samples_since_last": trigger_check["new_samples"],
        "last_proposal_timestamp": trigger_check.get("last_proposal_timestamp"),
        "min_new_samples_required": MIN_RESOLVED_SAMPLES,
        "resolved_sample_count": resolved,
        "active_shadow_count": active_shadow_count,
        "repeating_patterns_detected": has_repeating_patterns,
        "eval_failures_detected": has_eval_failures,
    }

    rendered = json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")

    return 0


def _check_repeating_patterns(evidence: dict) -> bool:
    """Check eval results for repeating patterns."""
    eval_results = evidence.get("eval_results", [])
    for er in eval_results:
        if isinstance(er, dict) and not er.get("passed", True):
            return True
    return False


def _check_eval_failures(evidence: dict) -> bool:
    """Check for eval failures that could justify a proposal."""
    eval_results = evidence.get("eval_results", [])
    for er in eval_results:
        if isinstance(er, dict) and er.get("passed") is False:
            return True
    return False


if __name__ == "__main__":
    raise SystemExit(main())