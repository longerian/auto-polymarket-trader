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

    # R2 P1-2: the AUTHORITATIVE eval result goes through the EXISTING
    # ResearchBench persistence helpers (judges/ + silver/ + review/),
    # never a parallel result namespace.
    from trader.dual_judge import (
        persist_adjudication,
        persist_judge_results,
    )

    if outcome.canonical is None:
        print(json.dumps({"error": "missing canonical DualJudgeResult"}))
        return 2

    provenance_map = {
        prov_a.judge_id: {
            "session_key": prov_a.session_id,
            "run_id": prov_a.session_id,
            "model": prov_a.effective_model,  # externally-bound identity
        },
        prov_b.judge_id: {
            "session_key": prov_b.session_id,
            "run_id": prov_b.session_id,
            "model": prov_b.effective_model,
        },
    }
    # Judge artifacts: canonical path data/research-bench/judges/...
    judge_paths = persist_judge_results(
        outcome.case_id,
        outcome.canonical,
        output_dir=Path(args.data_dir) / "research-bench" / "judges",
        provenance=provenance_map,
        require_provenance=False,  # error outcomes may lack full decisions
    )
    # Silver/review artifacts: canonical path data/research-bench/{silver,review}/
    silver_path, review_path = persist_adjudication(
        outcome.case_id,
        outcome.canonical,
        output_dir=Path(args.data_dir) / "research-bench",
    )

    # Supplemental Phase 5 provenance ONLY (R2): delegations.jsonl stays
    # non-authoritative metadata; the cross-model gate outcome summary is
    # appended alongside so audit can reconstruct the effective-model
    # decision without touching the canonical namespaces.
    ledger = Path(args.data_dir) / "cross-judge" / "delegations.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as fh:
        for provenance in (prov_a, prov_b):
            fh.write(
                json.dumps(provenance.__dict__, ensure_ascii=False, default=str)
                + "\n"
            )
        fh.write(
            json.dumps(
                {
                    "case_id": outcome.case_id,
                    "cross_model_independent": outcome.cross_model_independent,
                    "effective_models": list(outcome.effective_models),
                    "silver_count": len(outcome.silver),
                    "review_count": len(outcome.review),
                },
                ensure_ascii=False,
                default=str,
            )
            + "\n"
        )

    print(
        json.dumps(
            {
                "judges": [str(p) for p in judge_paths],
                "silver": str(silver_path),
                "review": str(review_path),
                "cross_model_independent": outcome.cross_model_independent,
                "effective_models": list(outcome.effective_models),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
