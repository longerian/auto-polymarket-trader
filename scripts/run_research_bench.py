#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.research_bench import (  # noqa: E402
    adjudicate_silver,
    aggregate_veto_metrics,
    grade_research_case,
    load_json,
    make_blind_packet,
    parse_judges,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run ResearchBench / VetoBench workflows."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    grade = sub.add_parser("grade")
    grade.add_argument("--cases", required=True, type=Path)
    grade.add_argument("--attempts", required=True, type=Path)
    grade.add_argument("--labels", type=Path)
    grade.add_argument("--output", type=Path)

    adjudicate = sub.add_parser("adjudicate")
    adjudicate.add_argument("--judges", required=True, type=Path)
    adjudicate.add_argument("--silver-output", required=True, type=Path)
    adjudicate.add_argument("--review-output", required=True, type=Path)
    adjudicate.add_argument("--min-confidence", type=float, default=0.75)

    blind = sub.add_parser("blind-packet")
    blind.add_argument("case", type=Path)
    blind.add_argument("--output", required=True, type=Path)

    args = parser.parse_args()
    if args.command == "adjudicate":
        silver, review = adjudicate_silver(
            parse_judges(load_json(args.judges)), min_confidence=args.min_confidence
        )
        _write(args.silver_output, silver)
        _write(args.review_output, review)
        print(
            json.dumps(
                {"silver": len(silver), "needs_review": len(review)}, indent=2
            )
        )
        return 0
    if args.command == "blind-packet":
        payload = make_blind_packet(load_json(args.case))
        _write(args.output, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    cases = {str(item["id"]): item for item in load_json(args.cases)}
    attempts = {
        str(item["case_id"]): item["research"]
        for item in load_json(args.attempts)
    }
    labels = (
        {str(item["case_id"]): item for item in load_json(args.labels)}
        if args.labels
        else {}
    )
    grades = [
        grade_research_case(case, attempts[case_id], labels.get(case_id))
        for case_id, case in cases.items()
        if case_id in attempts
    ]
    payload = {
        "cases": [grade.to_dict() for grade in grades],
        "veto_metrics": aggregate_veto_metrics(grades),
    }
    if args.output:
        _write(args.output, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if all(grade.passed for grade in grades) else 1


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    raise SystemExit(main())
