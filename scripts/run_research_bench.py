#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.dual_judge import (  # noqa: E402
    run_dual_judge_offline,
)
from trader.research_bench import (  # noqa: E402
    adjudicate_silver,
    aggregate_veto_metrics,
    grade_research_case,
    load_json,
    make_blind_packet,
    parse_judges,
)
from trader.provenance import (  # noqa: E402
    eval_trace_provenance_complete,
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

    dual = sub.add_parser("dual-judge", help="Adjudicate pre-collected judge outputs (offline-only)")
    dual.add_argument("--case", required=True, type=Path, help="Case JSON file")
    dual.add_argument("--judge-a-output", required=True, type=Path, help="Pre-collected judge A output JSON")
    dual.add_argument("--judge-b-output", required=True, type=Path, help="Pre-collected judge B output JSON")
    dual.add_argument("--silver-output", type=Path, default=Path("data/research-bench/silver/"))
    dual.add_argument("--review-output", type=Path, default=Path("data/research-bench/review/"))

    # Issue #104 R1 (Kimi review): production entry point for the
    # bench-pool eligibility gate. Given the normalized-traces dir
    # (data/eval-traces/normalized/*.json), split run ids into
    # eligible / incomplete — incomplete runs are excluded from the
    # research-bench usable sample pool (non-blocking, report only).
    pool = sub.add_parser(
        "bench-pool",
        help="Split runs into bench-eligible / incomplete by eval-trace provenance.",
    )
    pool.add_argument(
        "--traces-dir",
        required=True,
        type=Path,
        help="Directory of normalized trace JSON files (one per run).",
    )
    pool.add_argument(
        "--output", type=Path, help="Optional JSON report destination."
    )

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

    if args.command == "bench-pool":
        from trader.provenance import select_bench_eligible_runs

        traces_by_run: dict[str, list[dict]] = {}
        for trace_path in sorted(args.traces_dir.glob("*.json")):
            payload = load_json(trace_path)
            if isinstance(payload, dict):
                traces_by_run.setdefault(trace_path.stem, []).append(payload)
        eligible, incomplete = select_bench_eligible_runs(
            list(traces_by_run), traces_by_run
        )
        report = {
            "eligible": eligible,
            "incomplete": incomplete,
            "counts": {
                "eligible": len(eligible),
                "incomplete": len(incomplete),
            },
            "gate": eval_trace_provenance_complete.__name__,
            "contract": (
                "issue #104 acceptance 2: incomplete runs are excluded "
                "from the research-bench usable sample pool; the gate "
                "never blocks the producing run"
            ),
        }
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0

    if args.command == "dual-judge":
        case = load_json(args.case)
        judge_a = load_json(args.judge_a_output)
        judge_b = load_json(args.judge_b_output)
        result = run_dual_judge_offline(case, judge_a, judge_b)
        print(json.dumps({
            "case_id": result.case_id,
            "all_succeeded": result.all_succeeded,
            "decisions": [
                {
                    "judge_id": d.judge_id,
                    "label": d.label,
                    "confidence": d.confidence,
                }
                for d in result.decisions
            ],
            "silver": result.silver,
            "review": result.review,
            "errors": list(result.errors),
        }, ensure_ascii=False, indent=2))
        return 0 if result.all_succeeded else 1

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
