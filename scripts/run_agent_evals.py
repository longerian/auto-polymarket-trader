#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.evals import (  # noqa: E402
    SuiteResult,
    evaluate_production_observation,
    evaluate_suite,
    format_markdown,
    latest_workflow_ids,
    load_cases,
    load_production_observation,
    load_traces,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run deterministic Agent evals and production DB replays."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    trace = subparsers.add_parser(
        "trace", help="grade recorded Agent traces against a JSON eval dataset"
    )
    trace.add_argument("--cases", required=True, type=Path)
    trace.add_argument("--traces", required=True, type=Path)
    trace.add_argument("--json", action="store_true")
    trace.add_argument("--output", type=Path)

    production = subparsers.add_parser(
        "production", help="replay safety invariants from the trading SQLite DB"
    )
    production.add_argument("--db", default="data/trader.db", type=Path)
    production.add_argument("--workflow")
    production.add_argument("--limit", type=int, default=10)
    production.add_argument("--json", action="store_true")
    production.add_argument("--output", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "trace":
        result = evaluate_suite(load_cases(args.cases), load_traces(args.traces))
    else:
        workflow_ids = (
            (args.workflow,)
            if args.workflow
            else latest_workflow_ids(args.db, limit=args.limit)
        )
        results = tuple(
            evaluate_production_observation(
                load_production_observation(args.db, workflow_id)
            )
            for workflow_id in workflow_ids
        )
        result = SuiteResult(results)

    rendered = (
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n"
        if args.json
        else format_markdown(result)
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
