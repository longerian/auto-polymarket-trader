#!/usr/bin/env python3
"""Phase 5 (issue #77): cross-model judge case adjudication CLI.

Executable deterministic seam between OpenClaw isolated judge spawns
and the canonical dual_judge authority (R1 P1-2):

    1. read a case JSON + two judge output JSONs + two provenance JSONs
       (requested/effective model captured EXTERNALLY by the orchestrator
       from the actual spawn runtime results — never model self-report);
    2. run ``trader.cross_judge.adjudicate_cross_model`` which delegates
       to ``run_dual_judge_offline`` (canonical validation/structural
       gate/adjudication) and applies the effective-model independence
       gate;
    3. persist the outcome + provenance rows (secret-free) to
       data/cross-judge/ (case result + delegations.jsonl ledger).

Usage:
    python scripts/adjudicate_cross_case.py \
        --case case.json \
        --judge-a-output a.json --judge-b-output b.json \
        --judge-a-provenance pa.json --judge-b-provenance pb.json \
        [--data-dir data] [--pretty]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.cross_judge import (  # noqa: E402
    CrossJudgeError,
    JudgeProvenance,
    adjudicate_cross_model,
)


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--judge-a-output", required=True)
    parser.add_argument("--judge-b-output", required=True)
    parser.add_argument("--judge-a-provenance", required=True)
    parser.add_argument("--judge-b-provenance", required=True)
    parser.add_argument("--data-dir", default=str(PROJECT_ROOT / "data"))
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    case = _load(args.case)
    out_a = _load(args.judge_a_output)
    out_b = _load(args.judge_b_output)

    try:
        prov_a = JudgeProvenance(**_load(args.judge_a_provenance))
        prov_b = JudgeProvenance(**_load(args.judge_b_provenance))
        outcome = adjudicate_cross_model(case, out_a, out_b, prov_a, prov_b)
    except (CrossJudgeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2

    data_dir = Path(args.data_dir)
    results_dir = data_dir / "cross-judge" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    case_id = outcome.case_id
    result_path = results_dir / f"{case_id}.json"
    result_path.write_text(
        json.dumps(
            {
                "case_id": case_id,
                "silver": outcome.silver,
                "review": outcome.review,
                "errors": list(outcome.errors),
                "cross_model_independent": outcome.cross_model_independent,
                "effective_models": list(outcome.effective_models),
            },
            indent=2 if args.pretty else None,
            ensure_ascii=False,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    ledger = data_dir / "cross-judge" / "delegations.jsonl"
    with ledger.open("a", encoding="utf-8") as fh:
        for provenance in (prov_a, prov_b):
            fh.write(
                json.dumps(
                    provenance.__dict__, ensure_ascii=False, default=str
                )
                + "\n"
            )

    print(result_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
