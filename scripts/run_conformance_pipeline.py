#!/usr/bin/env python3
"""Canonical conformance Eval wrapper (R12 fix).

Runs the deterministic conformance producer for both baseline and candidate,
persists artifacts, then invokes the existing #40 paired evaluator.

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
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_candidate_eval import produce_candidate_eval_run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run conformance pipeline: baseline + candidate eval → #40 paired eval."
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

    # Step 1: Generate baseline conformance Eval
    print(f"Generating baseline conformance Eval for {args.baseline_version}...")
    baseline_artifact = produce_candidate_eval_run(
        args.db, args.strategy_key, args.baseline_version,
        config_path=args.config,
    )
    if baseline_artifact is None:
        print("ERROR: baseline definition not found", file=sys.stderr)
        return 1
    baseline_path = output_dir / f"baseline-{args.baseline_version}.json"
    baseline_path.write_text(
        json.dumps(baseline_artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"  → {baseline_path}")

    # Step 2: Generate candidate conformance Eval
    print(f"Generating candidate conformance Eval for {args.candidate_version}...")
    candidate_artifact = produce_candidate_eval_run(
        args.db, args.strategy_key, args.candidate_version,
        config_path=args.config,
    )
    if candidate_artifact is None:
        print("ERROR: candidate definition not found or missing required params",
              file=sys.stderr)
        return 1
    candidate_path = output_dir / f"candidate-{args.candidate_version}.json"
    candidate_path.write_text(
        json.dumps(candidate_artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"  → {candidate_path}")

    # Step 3: Invoke #40 paired evaluator
    paired_output = output_dir / "paired-eval-latest.json"
    print(f"Running #40 paired evaluation → {paired_output}...")
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "evaluate_shadow_experiment.py"),
            "--db", str(args.db),
            "--strategy-key", args.strategy_key,
            "--baseline-version", args.baseline_version,
            "--candidate-version", args.candidate_version,
            "--baseline-eval", str(baseline_path),
            "--candidate-eval", str(candidate_path),
            "--output", str(paired_output),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if result.returncode not in (0, 1):
        print(f"ERROR: paired evaluator failed (exit {result.returncode})",
              file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        return result.returncode

    print(f"  → {paired_output}")
    print(f"\nPipeline complete. Experiment: {args.experiment_id}")
    print(f"Paired eval exit code: {result.returncode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
