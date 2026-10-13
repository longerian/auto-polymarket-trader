"""Paired promotion gate — extends the read-only promotion gate to consume
paired evidence from the live-vs-shadow evaluator (issue #40).

Rules:
- missing/incomplete candidate evidence → HOLD
- hard Eval failure → REJECT
- enough paired samples + no configured regressions + required Eval pass
  → READY_FOR_HUMAN_REVIEW
- mutation_performed is always False
- No auto-promote
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from trader.paired_evaluator import (
    PairedEvaluationResult,
    sample_confidence_tier,
    INSUFFICIENT,
)
from trader.promotion_gate import EvalEvidence


@dataclass(frozen=True)
class PairedPromotionGateResult:
    """Result of evaluating paired evidence through the promotion gate."""

    outcome: str  # HOLD | REJECT | READY_FOR_HUMAN_REVIEW
    checks: dict[str, bool]
    reasons: tuple[str, ...]
    paired_evaluation: PairedEvaluationResult
    baseline_eval: EvalEvidence | None
    candidate_eval: EvalEvidence | None
    mutation_performed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "checks": self.checks,
            "reasons": list(self.reasons),
            "paired_evaluation": self.paired_evaluation.to_dict(),
            "baseline_eval": (
                self.baseline_eval.to_dict() if self.baseline_eval else None
            ),
            "candidate_eval": (
                self.candidate_eval.to_dict() if self.candidate_eval else None
            ),
            "mutation_performed": False,
        }


def evaluate_paired_promotion_gate(
    evaluation: PairedEvaluationResult,
    *,
    baseline_eval: EvalEvidence | None = None,
    candidate_eval: EvalEvidence | None = None,
    min_paired_samples: int = 30,
    hit_rate_regression_tolerance: float = 0.0,
    cumulative_return_regression_tolerance: float = 0.0,
    drawdown_regression_tolerance: float = 0.0,
    eval_pass_rate_regression_tolerance: float = 0.0,
) -> PairedPromotionGateResult:
    """Evaluate paired evidence through the promotion gate.

    This is a **read-only** evaluation. It never mutates strategy state.

    Args:
        evaluation: The paired evaluation result.
        baseline_eval: Optional Eval evidence for the baseline.
        candidate_eval: Optional Eval evidence for the candidate.
        min_paired_samples: Minimum paired samples required (default 30).
        hit_rate_regression_tolerance: Allowed hit-rate regression.
        cumulative_return_regression_tolerance: Allowed cumulative return regression.
        drawdown_regression_tolerance: Allowed drawdown regression.
        eval_pass_rate_regression_tolerance: Allowed Eval pass-rate regression.

    Returns:
        PairedPromotionGateResult with outcome and checks.
    """
    checks: dict[str, bool] = {}

    # Check: paired sample size
    confidence = sample_confidence_tier(evaluation.pair_count)
    checks["paired_sample_size"] = evaluation.pair_count >= min_paired_samples
    checks["confidence_tier"] = confidence != INSUFFICIENT

    # Check: lineage integrity (no research_run mismatch or missing)
    # If any pair has corrupted or missing research lineage → hard HOLD
    checks["lineage_integrity"] = evaluation.lineage_integrity_ok

    # Check: return-caliber completeness (issue #389, fail-closed).
    # Net-return statistics are computed only over pairs whose both sides
    # have a valid normalized net return (known writer provenance and, for
    # payout-writer rows, a usable limit_price). Any invalid pair means the
    # caliber is incomplete → HOLD; a caliber fix alone must never flip an
    # outcome to READY_FOR_HUMAN_REVIEW on partial data.
    checks["return_caliber_complete"] = (
        evaluation.overall.caliber_total > 0
        and evaluation.overall.caliber_invalid == 0
    )

    # Check: candidate eval present
    checks["candidate_eval_present"] = candidate_eval is not None

    # Check: baseline eval present (for regression checks)
    checks["baseline_eval_present"] = baseline_eval is not None

    # Check: candidate eval provenance (version binding)
    # Unbound or mismatched eval → HOLD (not READY)
    from trader.paired_evaluator import _eval_version_matches
    if candidate_eval is not None:
        checks["candidate_eval_provenance"] = _eval_version_matches(
            candidate_eval,
            evaluation.strategy_key,
            evaluation.candidate_version,
        )
    else:
        checks["candidate_eval_provenance"] = False

    # Check: baseline eval provenance (version binding)
    if baseline_eval is not None:
        checks["baseline_eval_provenance"] = _eval_version_matches(
            baseline_eval,
            evaluation.strategy_key,
            evaluation.baseline_version,
        )
    else:
        checks["baseline_eval_provenance"] = False

    # Check: candidate eval hard pass
    if candidate_eval is not None:
        checks["candidate_eval_hard_pass"] = candidate_eval.passed

    # Check: Eval pass-rate non-regression (if both present)
    if baseline_eval is not None and candidate_eval is not None:
        checks["eval_pass_rate_non_regression"] = (
            candidate_eval.pass_rate + eval_pass_rate_regression_tolerance
            >= baseline_eval.pass_rate
        )

    # Check: veto precision non-regression (if both have veto metrics)
    if (
        baseline_eval is not None and candidate_eval is not None
        and baseline_eval.veto_precision is not None
        and candidate_eval.veto_precision is not None
    ):
        checks["veto_precision_non_regression"] = (
            candidate_eval.veto_precision >= baseline_eval.veto_precision
        )

    # Check: veto recall non-regression (if both have veto metrics)
    if (
        baseline_eval is not None and candidate_eval is not None
        and baseline_eval.veto_recall is not None
        and candidate_eval.veto_recall is not None
    ):
        checks["veto_recall_non_regression"] = (
            candidate_eval.veto_recall >= baseline_eval.veto_recall
        )

    # Check: false veto rate non-regression (if both have veto metrics)
    if (
        baseline_eval is not None and candidate_eval is not None
        and baseline_eval.false_veto_rate is not None
        and candidate_eval.false_veto_rate is not None
    ):
        checks["false_veto_rate_non_regression"] = (
            candidate_eval.false_veto_rate <= baseline_eval.false_veto_rate
        )

    # Check: paired hit-rate non-regression
    # Shadow should not regress significantly vs baseline
    checks["paired_hit_rate_non_regression"] = (
        evaluation.overall.shadow_hit_rate + hit_rate_regression_tolerance
        >= evaluation.overall.baseline_hit_rate
    )

    # Check: paired cumulative return non-regression
    checks["paired_cumulative_return_non_regression"] = (
        evaluation.overall.shadow_cumulative_return
        + cumulative_return_regression_tolerance
        >= evaluation.overall.baseline_cumulative_return
    )

    # Check: drawdown non-regression (shadow drawdown should not be much worse)
    checks["paired_drawdown_non_regression"] = (
        evaluation.overall.shadow_max_drawdown
        <= evaluation.overall.baseline_max_drawdown
        + drawdown_regression_tolerance
    )

    # Coverage evidence: informational, NOT a hard gate blocker.
    #
    # Coverage/no-trade metrics are currently unavailable because no authoritative
    # recommendation/decision source is persisted.  Per issue #40, missing coverage
    # must not permanently block READY_FOR_HUMAN_REVIEW — the authoritative
    # coverage/no-trade persistence is deferred to #41, at which point this check
    # can be tightened.
    #
    # We still record the gap so reviewers know coverage is absent, but it does
    # not participate in the outcome decision.
    checks["coverage_evidence_available"] = (
        evaluation.overall.coverage_rate is not None
        and evaluation.overall.no_trade_rate is not None
    )

    # Determine outcome
    # Hard reject: candidate eval hard failure — ONLY when provenance is correct.
    # If the eval evidence has wrong/unbound version, we cannot trust its
    # ``passed`` field, so we HOLD rather than REJECT (issue #40, R5 re-review).
    hard_reject = (
        candidate_eval is not None
        and checks.get("candidate_eval_provenance", False)
        and not checks.get("candidate_eval_hard_pass", True)
    )

    # Structural checks (same strategy key, etc. are implicit in paired eval)
    # Missing candidate eval → HOLD (not reject)
    if candidate_eval is None:
        checks["candidate_eval_hard_pass"] = False

    # coverage_evidence_available is informational only — it must NOT block
    # READY_FOR_HUMAN_REVIEW.  Exclude it from the blocking-reasons tuple.
    _non_blocking_checks = {"coverage_evidence_available"}
    reasons = tuple(
        name for name, passed in checks.items()
        if not passed and name not in _non_blocking_checks
    )

    if hard_reject:
        outcome = "REJECT"
    elif reasons:
        outcome = "HOLD"
    else:
        outcome = "READY_FOR_HUMAN_REVIEW"

    return PairedPromotionGateResult(
        outcome=outcome,
        checks=checks,
        reasons=reasons,
        paired_evaluation=evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        mutation_performed=False,
    )
