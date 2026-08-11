"""Tests for proposal budget validator (issue #41)."""

from __future__ import annotations

from trader.proposal import StrategyProposal
from trader.proposal_budget import (
    BudgetResult,
    BudgetViolation,
    MAX_PARAMETER_CHANGES,
    MAX_RELATIVE_DELTA,
    MIN_RESOLVED_SAMPLES,
    has_sufficient_evidence,
    is_short_streak,
    validate_proposal_budget,
)
from datetime import datetime, timezone


def _make_proposal(
    *,
    changes: dict[str, str] | None = None,
    resolved_sample_count: int = 50,
    hypothesis: str = "improving trend in strong-top markets",
) -> StrategyProposal:
    return StrategyProposal(
        proposal_schema_version=1,
        proposal_id="evo-test-001",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        hypothesis=hypothesis,
        falsification="30 paired samples with no hit-rate improvement",
        changes=changes or {"minimum_top_probability": "0.40"},
        evidence={"resolved_sample_count": resolved_sample_count, "references": ()},
        created_at="2026-08-11T12:00:00Z",
        source="test",
    )


def test_within_budget():
    """A simple single-parameter proposal with enough evidence is valid."""
    proposal = _make_proposal()
    result = validate_proposal_budget(
        proposal,
        live_parameters={
            "minimum_top_probability": "0.42",
        },
        resolved_sample_count=50,
    )
    assert result.valid
    assert result.violations == ()


def test_too_many_changes():
    """Three parameter changes exceed the budget."""
    proposal = _make_proposal(
        changes={
            "minimum_top_probability": "0.40",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.52",
        }
    )
    result = validate_proposal_budget(proposal)
    assert not result.valid
    assert BudgetViolation.TOO_MANY_CHANGES in result.violations


def test_two_tightly_coupled_changes_ok():
    """Two tightly coupled parameter changes are within budget."""
    proposal = _make_proposal(
        changes={
            "minimum_top_probability": "0.40",
            "strong_top_probability": "0.52",
        }
    )
    result = validate_proposal_budget(
        proposal,
        resolved_sample_count=50,
        live_parameters={
            "minimum_top_probability": "0.42",
            "strong_top_probability": "0.55",
        },
    )
    assert result.valid


def test_parameter_delta_too_large():
    """A >50% relative change violates the delta bound."""
    proposal = _make_proposal(
        changes={"standard_risk_multiplier": "0.80"},
    )
    result = validate_proposal_budget(
        proposal,
        live_parameters={"standard_risk_multiplier": "0.50"},
        resolved_sample_count=50,
    )
    assert not result.valid
    assert BudgetViolation.PARAMETER_DELTA_TOO_LARGE in result.violations


def test_parameter_delta_within_bound():
    """A ≤50% relative change is within the delta bound."""
    proposal = _make_proposal(
        changes={"minimum_top_probability": "0.35"},
    )
    result = validate_proposal_budget(
        proposal,
        live_parameters={"minimum_top_probability": "0.42"},
        resolved_sample_count=50,
    )
    assert result.valid


def test_insufficient_samples():
    """Fewer than 30 resolved samples violates the budget."""
    proposal = _make_proposal(resolved_sample_count=10)
    result = validate_proposal_budget(proposal, resolved_sample_count=10)
    assert not result.valid
    assert BudgetViolation.INSUFFICIENT_SAMPLES in result.violations


def test_no_league_specific_from_tiny_sample():
    """League-specific rules from tiny samples are rejected."""
    proposal = _make_proposal(
        hypothesis="brasileirao-specific pattern shows improvement",
    )
    result = validate_proposal_budget(
        proposal,
        resolved_sample_count=50,
        league_sample_counts={"brasileirao": 20},
    )
    assert not result.valid
    assert BudgetViolation.LEAGUE_SPECIFIC_FROM_TINY_SAMPLE in result.violations


def test_league_specific_with_sufficient_samples_ok():
    """League-specific rules with ≥100 samples are acceptable."""
    proposal = _make_proposal(
        hypothesis="brasileirao-specific pattern shows improvement",
    )
    result = validate_proposal_budget(
        proposal,
        resolved_sample_count=150,
        league_sample_counts={"brasileirao": 120},
    )
    assert result.valid


def test_has_sufficient_evidence():
    assert has_sufficient_evidence(30)
    assert has_sufficient_evidence(100)
    assert not has_sufficient_evidence(29)


def test_is_short_streak():
    assert is_short_streak(3)
    assert is_short_streak(4)
    assert not is_short_streak(5)
    assert not is_short_streak(10)


def test_budget_result_to_dict():
    """BudgetResult serialises to dict correctly."""
    result = BudgetResult(
        valid=False,
        violations=(BudgetViolation.INSUFFICIENT_SAMPLES,),
        message="insufficient_samples",
    )
    d = result.to_dict()
    assert d["valid"] is False
    assert "insufficient_samples" in d["violations"]
