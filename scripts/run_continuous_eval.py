#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.continuous_eval import (  # noqa: E402
    mine_failed_eval_candidates,
    persist_candidates,
)
from trader.evals import (  # noqa: E402
    SuiteResult,
    evaluate_production_observation,
    latest_workflow_ids,
    load_production_observation,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run production eval and mine review-only regression candidates."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("data/eval-reports/production-latest.json"),
    )
    parser.add_argument(
        "--candidate-dir", type=Path, default=Path("evals/candidates/generated")
    )
    parser.add_argument("--fail-on-eval", action="store_true")
    args = parser.parse_args()

    results = tuple(
        evaluate_production_observation(
            load_production_observation(args.db, workflow_id)
        )
        for workflow_id in latest_workflow_ids(args.db, limit=args.limit)
    )
    suite = SuiteResult(results)
    report = suite.to_dict()
    args.report_output.parent.mkdir(parents=True, exist_ok=True)
    args.report_output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    candidates = mine_failed_eval_candidates(report)
    persisted = persist_candidates(candidates, args.candidate_dir)
    summary = {
        "eval_passed": suite.passed,
        "pass_rate": suite.pass_rate,
        "report_output": str(args.report_output),
        "candidates_mined": len(candidates),
        **persisted,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", end="")
    return 1 if args.fail_on_eval and not suite.passed else 0


if __name__ == "__main__":
    raise SystemExit(main())
