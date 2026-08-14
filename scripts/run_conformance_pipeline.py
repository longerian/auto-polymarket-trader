#!/usr/bin/env python3
"""Canonical conformance Eval wrapper (R7 P0-1 fix).

Uses the shared canonical report producer to generate the full #40 report
with ResearchBench/VetoBench evidence bound to the candidate version.

OpenClaw supplies only strategy_key + versions + experiment_id.
It never supplies Eval scores or candidate-eval JSON.

Usage:
    python scripts/run_conformance_pipeline.py \
        --db data/trader.db \
        --strategy-key football_1x2_bounded_loss \
        --baseline-version 1.1.1 \
        --candidate-version 1.2.0 \
        --experiment-id <id> \
        --output-dir data/evolution/experiments/<id>/
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.paired_evaluator import produce_canonical_paired_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run conformance pipeline → #40 paired eval with RB evidence (R7 P0-1)."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--strategy-key", required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    # Use the shared canonical report producer (R7 P0-1)
    print(f"Running canonical report producer...")
    report = produce_canonical_paired_report(
        args.db,
        args.config,
        args.strategy_key,
        args.baseline_version,
        args.candidate_version,
    )

    # Write the full #40 report
    paired_output = output_dir / "paired-eval-latest.json"
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    paired_output.write_text(rendered, encoding="utf-8")
    print(f"  → {paired_output}")

    gate_outcome = report.get("promotion_gate", {}).get("outcome", "UNKNOWN")
    print(f"\nPipeline complete. Experiment: {args.experiment_id}")
    print(f"Gate outcome: {gate_outcome}")
    return 0 if gate_outcome == "READY_FOR_HUMAN_REVIEW" else 1


if __name__ == "__main__":
    sys.exit(main())
