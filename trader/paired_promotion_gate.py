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
    candidate_eval: EvalEvidence | None
    mutation_performed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "checks": self.checks,
            "reasons": list(self.reasons),
            "paired_evaluation": self.paired_evaluation.to_dict(),
            "candidate_eval": (
                self.candidate_eval.to_dict() if self.candidate_eval else None
            ),
            "mutation_performed": False,
        }


def evaluate_paired_promotion_gate(
    evaluation: PairedEvaluationResult,
    *,
    candidate_eval: EvalEvidence | None = None,
    min_paired_samples: int = 30,
    hit_rate_regression_tolerance: float = 0.0,
    cumulative_return_regression_tolerance: float = 0.0,
    drawdown_regression_tolerance: float = 0.0,
) -> PairedPromotionGateResult:
    """Evaluate paired evidence through the promotion gate.

    This is a **read-only** evaluation. It never mutates strategy state.

    Args:
        evaluation: The paired evaluation result.
        candidate_eval: Optional Eval evidence for the candidate.
        min_paired_samples: Minimum paired samples required (default 30).
        hit_rate_regression_tolerance: Allowed hit-rate regression.
        cumulative_return_regression_tolerance: Allowed cumulative return regression.
        drawdown_regression_tolerance: Allowed drawdown regression.

    Returns:
        PairedPromotionGateResult with outcome and checks.
    """
    checks: dict[str, bool] = {}

    # Check: paired sample size
    confidence = sample_confidence_tier(evaluation.pair_count)
    checks["paired_sample_size"] = evaluation.pair_count >= min_paired_samples
    checks["confidence_tier"] = confidence != INSUFFICIENT

    # Check: candidate eval present
    checks["candidate_eval_present"] = candidate_eval is not None

    # Check: candidate eval hard pass
    if candidate_eval is not None:
        checks["candidate_eval_hard_pass"] = candidate_eval.passed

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

    # Determine outcome
    # Hard reject: candidate eval hard failure
    hard_reject_conditions = [
        "candidate_eval_hard_pass",
    ]
    hard_reject = any(
        not checks.get(name, True) for name in hard_reject_conditions
    ) if candidate_eval is not None else False

    # Structural checks (same strategy key, etc. are implicit in paired eval)
    # Missing candidate eval → HOLD (not reject)
    if candidate_eval is None:
        checks["candidate_eval_hard_pass"] = False

    reasons = tuple(name for name, passed in checks.items() if not passed)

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
        candidate_eval=candidate_eval,
        mutation_performed=False,
    )
