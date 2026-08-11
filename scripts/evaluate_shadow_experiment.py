#!/usr/bin/env python3
"""CLI for paired live-vs-shadow evaluation (issue #40).

Usage:
    python scripts/evaluate_shadow_experiment.py \
      --db data/trader.db \
      --strategy-key football_1x2_bounded_loss \
      --baseline-version 1.1.1 \
      --candidate-version 1.2.0 \
      --output data/evolution/experiments/<id>/paired-eval.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.paired_evaluator import (
    evaluate_paired,
    build_evidence_bundle,
    load_paired_rows,
)  # noqa: E402
from trader.paired_promotion_gate import evaluate_paired_promotion_gate  # noqa: E402
from trader.promotion_gate import load_eval_evidence  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate a shadow strategy against the live baseline "
        "on paired historical decision opportunities."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--strategy-key", required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument("--baseline-eval", type=Path)
    parser.add_argument("--candidate-eval", type=Path)
    parser.add_argument("--min-paired-samples", type=int, default=30)
    parser.add_argument(
        "--hit-rate-regression-tolerance", type=float, default=0.0
    )
    parser.add_argument(
        "--cumulative-return-regression-tolerance", type=float, default=0.0
    )
    parser.add_argument(
        "--drawdown-regression-tolerance", type=float, default=0.0
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    # Load optional Eval evidence
    baseline_eval = (
        load_eval_evidence(args.baseline_eval) if args.baseline_eval else None
    )
    candidate_eval = (
        load_eval_evidence(args.candidate_eval) if args.candidate_eval else None
    )

    # Run paired evaluation
    # We need to open the DB to get paired_rows for the evidence bundle
    import sqlite3
    from pathlib import Path
    db_path_str = str(Path(args.db).resolve())
    if not Path(db_path_str).exists():
        raise FileNotFoundError(f"Database not found: {db_path_str}")
    conn = sqlite3.connect(f"file:{db_path_str}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        paired_rows, _, _ = load_paired_rows(
            conn, args.strategy_key, args.baseline_version, args.candidate_version
        )
    finally:
        conn.close()

    evaluation = evaluate_paired(
        args.db,
        args.strategy_key,
        args.baseline_version,
        args.candidate_version,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
    )

    # Build evidence bundle with paired_rows for pair_keys
    bundle = build_evidence_bundle(
        evaluation,
        paired_rows,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
    )

    # Run paired promotion gate with baseline_eval
    gate_result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        min_paired_samples=args.min_paired_samples,
        hit_rate_regression_tolerance=args.hit_rate_regression_tolerance,
        cumulative_return_regression_tolerance=(
            args.cumulative_return_regression_tolerance
        ),
        drawdown_regression_tolerance=args.drawdown_regression_tolerance,
    )

    # Combine into report
    report = {
        "evidence_bundle": bundle.to_dict(),
        "promotion_gate": gate_result.to_dict(),
    }

    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")

    return 0 if gate_result.outcome == "READY_FOR_HUMAN_REVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
