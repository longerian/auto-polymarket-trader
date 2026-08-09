#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.promotion_gate import (  # noqa: E402
    evaluate_promotion_gate,
    load_eval_evidence,
    load_strategy_performance,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build read-only shadow promotion evidence."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--strategy-key", required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument("--baseline-eval", type=Path)
    parser.add_argument("--candidate-eval", type=Path)
    parser.add_argument("--min-samples", type=int, default=30)
    parser.add_argument("--roi-regression-tolerance", type=float, default=0.0)
    parser.add_argument("--hit-rate-regression-tolerance", type=float, default=0.0)
    parser.add_argument("--drawdown-rate-regression-tolerance", type=float, default=0.0)
    parser.add_argument(
        "--eval-pass-rate-regression-tolerance", type=float, default=0.0
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    baseline = load_strategy_performance(
        args.db, args.strategy_key, args.baseline_version
    )
    candidate = load_strategy_performance(
        args.db, args.strategy_key, args.candidate_version
    )
    result = evaluate_promotion_gate(
        baseline,
        candidate,
        baseline_eval=(
            load_eval_evidence(args.baseline_eval) if args.baseline_eval else None
        ),
        candidate_eval=(
            load_eval_evidence(args.candidate_eval) if args.candidate_eval else None
        ),
        min_candidate_samples=args.min_samples,
        roi_regression_tolerance=args.roi_regression_tolerance,
        hit_rate_regression_tolerance=args.hit_rate_regression_tolerance,
        drawdown_rate_regression_tolerance=args.drawdown_rate_regression_tolerance,
        eval_pass_rate_regression_tolerance=args.eval_pass_rate_regression_tolerance,
    )
    rendered = json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result.outcome == "READY_FOR_HUMAN_REVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
