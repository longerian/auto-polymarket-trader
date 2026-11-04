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
)  # noqa: E402
from trader.paired_promotion_gate import evaluate_paired_promotion_gate  # noqa: E402
from trader.experiment_tracker import CANDIDATE_ACTIVE_LIFECYCLES  # noqa: E402
from trader.promotion_gate import load_eval_evidence  # noqa: E402
from trader.experiment_tracker import candidate_lifecycle  # noqa: E402

# P0-1: Provenance verification — candidate eval must pass full DB lineage check
sys.path.insert(0, str(ROOT / "scripts"))
from generate_eval_artifacts import verify_eval_provenance  # noqa: E402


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
    parser.add_argument(
        "--produce-evidence",
        action="store_true",
        help="Issue #513: auto-produce missing candidate/baseline conformance "
        "evals + researchbench metrics before gating (fail-soft).",
    )
    parser.add_argument(
        "--eval-reports-dir", default="data/eval-reports", type=Path
    )
    parser.add_argument(
        "--researchbench-metrics", type=Path,
        help="Optional researchbench metrics JSON to bind into the bundle.",
    )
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

    # Issue #513: auto-produce missing conformance evals (fail-soft).
    # Explicit --candidate-eval/--baseline-eval paths always win; the
    # producer only fills in what was not provided. Production failure
    # degrades to a warning + evidence-less gate (cron must not crash).
    researchbench_metrics = None
    if args.produce_evidence:
        from produce_promotion_evidence import (  # noqa: E402
            aggregate_researchbench_metrics,
            produce_promotion_evidence,
        )

        bench_root = ROOT / "data" / "research-bench"
        if not args.baseline_eval or not args.candidate_eval:
            try:
                evidence = produce_promotion_evidence(
                    args.db,
                    args.strategy_key,
                    args.baseline_version,
                    args.candidate_version,
                    eval_reports_dir=args.eval_reports_dir,
                    bench_root=bench_root,
                )
                if not args.baseline_eval:
                    args.baseline_eval = Path(evidence["baseline_eval_path"])
                    baseline_eval = load_eval_evidence(args.baseline_eval)
                if not args.candidate_eval:
                    args.candidate_eval = Path(evidence["candidate_eval_path"])
                researchbench_metrics = evidence["researchbench_metrics"]
            except Exception as exc:  # noqa: BLE001 — fail-soft by contract
                print(
                    f"WARN: promotion-evidence production failed "
                    f"(continuing without): {exc}",
                    file=sys.stderr,
                )
        else:
            researchbench_metrics = aggregate_researchbench_metrics(
                bench_root, args.strategy_key, args.candidate_version
            )
    if args.researchbench_metrics:
        researchbench_metrics = json.loads(
            args.researchbench_metrics.read_text(encoding="utf-8")
        )

    # P0-1: Candidate eval MUST pass provenance verification against DB.
    # A self-authored JSON with correct metrics but wrong lineage cannot proceed.
    if args.candidate_eval:
        candidate_raw = json.loads(args.candidate_eval.read_text(encoding="utf-8"))
        if not verify_eval_provenance(
            candidate_raw, args.db, args.strategy_key, args.candidate_version
        ):
            print(
                f"error: candidate eval provenance verification failed for "
                f"{args.strategy_key} v{args.candidate_version}. ",
                file=sys.stderr,
            )
            return 2  # fail-closed: no eval reaches #40 gate
    candidate_eval = (
        load_eval_evidence(args.candidate_eval) if args.candidate_eval else None
    )

    # Issue #359: pre-check candidate lifecycle BEFORE evaluation. A retired
    # (or otherwise terminal) candidate must SKIP gracefully with an explicit
    # reason instead of crashing the cron with a ValueError deep in
    # evaluate_paired. Exit code 3 = skipped (distinct from failure).
    observed_lifecycle = candidate_lifecycle(
        args.db, args.strategy_key, args.candidate_version
    )
    if observed_lifecycle not in CANDIDATE_ACTIVE_LIFECYCLES:
        detail = (
            f"lifecycle='{observed_lifecycle}'"
            if observed_lifecycle is not None
            else "definition not found in DB"
        )
        print(
            f"SKIP: candidate {args.strategy_key}/v{args.candidate_version} "
            f"is not evaluable ({detail}); close the experiment tracker "
            f"via scripts/close_retired_experiments.py",
            file=sys.stderr,
        )
        return 3

    # Run paired evaluation — all DB reads happen inside one read-only
    # transaction in evaluate_paired(), ensuring snapshot consistency.
    evaluation = evaluate_paired(
        args.db,
        args.strategy_key,
        args.baseline_version,
        args.candidate_version,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
    )

    # Build evidence bundle using pair_keys from the same evaluation result
    # (no separate DB read needed — single-read-snapshot design)
    bundle = build_evidence_bundle(
        evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        researchbench_metrics=researchbench_metrics,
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
