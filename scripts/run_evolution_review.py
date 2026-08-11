#!/usr/bin/env python3
"""CLI for running evolution evidence collection (issue #41).

Designed to be called by OpenClaw cron or manual review.

Usage:
    python scripts/run_evolution_review.py --db data/trader.db --config config.toml
    python scripts/run_evolution_review.py --db data/trader.db --output data/evolution/evidence-latest.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.evolution_evidence import collect_evidence  # noqa: E402
from trader.proposal_budget import (  # noqa: E402
    has_sufficient_evidence,
    MIN_RESOLVED_SAMPLES,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect structured evidence for evolution review."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    evidence = collect_evidence(args.db, args.config)

    # Add evolution review metadata
    resolved = evidence.get("resolved_sample_count", 0)
    evidence["evolution_review"] = {
        "sufficient_evidence": has_sufficient_evidence(resolved),
        "min_samples_required": MIN_RESOLVED_SAMPLES,
        "resolved_sample_count": resolved,
        "active_shadow_count": len(evidence.get("active_experiments", [])),
        "recommendation": (
            "evidence_sufficient"
            if has_sufficient_evidence(resolved)
            else "insufficient_evidence_no_proposal"
        ),
    }

    rendered = json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
