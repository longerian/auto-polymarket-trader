"""Tests for the proposal model, validator, and fingerprint (issue #39)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from trader.config import StrategyDefinitionConfig
from trader.models import StrategyLifecycle
from trader.proposal import (
    ProposalEvidence,
    ProposalValidationStatus,
    StrategyProposal,
    proposal_fingerprint,
    validate_proposal,
)


# ── Fixtures ─────────────────────────────────────────────────────────────


def _live_definition() -> StrategyDefinitionConfig:
    return StrategyDefinitionConfig(
        key="football_1x2_bounded_loss",
        version="1.1.1",
        lifecycle=StrategyLifecycle.LIVE,
        payload_schema_version=2,
        parameters={
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        },
    )


def _valid_proposal_data() -> dict:
    return {
        "proposal_schema_version": 1,
        "proposal_id": "evo-20260811-001",
        "strategy_key": "football_1x2_bounded_loss",
        "base_version": "1.1.1",
        "hypothesis": "A slightly larger minimum top gap may reduce ambiguous-market false positives.",
        "falsification": "Reject if paired decision return regresses after the required sample window.",
        "changes": {"minimum_top_gap": "0.12"},
        "evidence": {
            "resolved_sample_count": 30,
            "references": ["strategy_results:report-1"],
        },
        "created_at": "2026-08-11T00:00:00Z",
        "source": "openclaw-daily-review",
    }


# ── Proposal model tests ─────────────────────────────────────────────────


def test_proposal_validates_correctly() -> None:
    proposal = StrategyProposal.model_validate(_valid_proposal_data())
    assert proposal.proposal_id == "evo-20260811-001"
    assert proposal.changes == {"minimum_top_gap": "0.12"}


def test_proposal_rejects_empty_hypothesis() -> None:
    data = _valid_proposal_data()
    data["hypothesis"] = "  "
    with pytest.raises(ValidationError, match="string_too_short"):
        StrategyProposal.model_validate(data)


def test_proposal_rejects_empty_falsification() -> None:
    data = _valid_proposal_data()
    data["falsification"] = ""
    with pytest.raises(ValidationError, match="string_too_short"):
        StrategyProposal.model_validate(data)


def test_proposal_rejects_empty_changes() -> None:
    data = _valid_proposal_data()
    data["changes"] = {}
    with pytest.raises(ValidationError, match="too_short"):
        StrategyProposal.model_validate(data)


def test_proposal_rejects_empty_change_value() -> None:
    data = _valid_proposal_data()
    data["changes"] = {"minimum_top_gap": "  "}
    with pytest.raises(ValidationError, match="must not be empty"):
        StrategyProposal.model_validate(data)


def test_proposal_rejects_unknown_top_level_keys() -> None:
    data = _valid_proposal_data()
    data["lifecycle"] = "live"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        StrategyProposal.model_validate(data)


def test_proposal_rejects_invalid_base_version_format() -> None:
    data = _valid_proposal_data()
    data["base_version"] = "v1.1"
    with pytest.raises(ValidationError):
        StrategyProposal.model_validate(data)


def test_proposal_evidence_defaults() -> None:
    data = _valid_proposal_data()
    del data["evidence"]
    proposal = StrategyProposal.model_validate(data)
    assert proposal.evidence.resolved_sample_count == 0
    assert proposal.evidence.references == ()


# ── Fingerprint tests ────────────────────────────────────────────────────


def test_fingerprint_is_deterministic() -> None:
    proposal = StrategyProposal.model_validate(_valid_proposal_data())
    fp1 = proposal_fingerprint(proposal)
    fp2 = proposal_fingerprint(proposal)
    assert fp1 == fp2
    assert len(fp1) == 64  # SHA-256 hex


def test_fingerprint_ignores_metadata() -> None:
    """Same tuning hypothesis with different timestamps/evidence → same fingerprint."""
    data1 = _valid_proposal_data()
    data2 = _valid_proposal_data()
    data2["created_at"] = "2026-09-01T00:00:00Z"
    data2["evidence"] = {
        "resolved_sample_count": 100,
        "references": ["different-report"],
    }
    data2["proposal_id"] = "evo-20260812-002"

    fp1 = proposal_fingerprint(StrategyProposal.model_validate(data1))
    fp2 = proposal_fingerprint(StrategyProposal.model_validate(data2))
    assert fp1 == fp2


def test_fingerprint_differs_for_different_changes() -> None:
    data1 = _valid_proposal_data()
    data2 = _valid_proposal_data()
    data2["changes"] = {"minimum_top_gap": "0.14"}

    fp1 = proposal_fingerprint(StrategyProposal.model_validate(data1))
    fp2 = proposal_fingerprint(StrategyProposal.model_validate(data2))
    assert fp1 != fp2


def test_fingerprint_differs_for_different_base_version() -> None:
    data1 = _valid_proposal_data()
    data2 = _valid_proposal_data()
    data2["base_version"] = "1.1.0"

    fp1 = proposal_fingerprint(StrategyProposal.model_validate(data1))
    fp2 = proposal_fingerprint(StrategyProposal.model_validate(data2))
    assert fp1 != fp2


def test_fingerprint_invariant_to_change_key_order() -> None:
    data1 = _valid_proposal_data()
    data1["changes"] = {"minimum_top_gap": "0.12", "minimum_top_probability": "0.44"}
    data2 = _valid_proposal_data()
    data2["changes"] = {"minimum_top_probability": "0.44", "minimum_top_gap": "0.12"}

    fp1 = proposal_fingerprint(StrategyProposal.model_validate(data1))
    fp2 = proposal_fingerprint(StrategyProposal.model_validate(data2))
    assert fp1 == fp2


# ── Validator tests ──────────────────────────────────────────────────────


def test_validator_accepts_valid_proposal() -> None:
    proposal = StrategyProposal.model_validate(_valid_proposal_data())
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": _live_definition()},
    )
    assert result.status is ProposalValidationStatus.VALID
    assert result.is_valid


def test_validator_rejects_stale_baseline() -> None:
    data = _valid_proposal_data()
    data["base_version"] = "1.1.0"
    proposal = StrategyProposal.model_validate(data)
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": _live_definition()},
    )
    assert result.status is ProposalValidationStatus.STALE_BASELINE
    assert "1.1.0" in result.message
    assert "1.1.1" in result.message


def test_validator_rejects_unknown_strategy_key() -> None:
    data = _valid_proposal_data()
    data["strategy_key"] = "unknown_strategy"
    proposal = StrategyProposal.model_validate(data)
    result = validate_proposal(proposal, live_definitions={})
    assert result.status is ProposalValidationStatus.STALE_BASELINE


def test_validator_rejects_unsupported_parameter() -> None:
    data = _valid_proposal_data()
    data["changes"] = {"unknown_param": "0.99"}
    proposal = StrategyProposal.model_validate(data)
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": _live_definition()},
    )
    assert result.status is ProposalValidationStatus.UNSUPPORTED_PARAMETER
    assert "unknown_param" in result.message


def test_validator_rejects_duplicate() -> None:
    proposal = StrategyProposal.model_validate(_valid_proposal_data())
    fp = proposal_fingerprint(proposal)
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": _live_definition()},
        existing_fingerprints=frozenset({fp}),
    )
    assert result.status is ProposalValidationStatus.DUPLICATE


def test_validator_rejects_active_shadow_exists() -> None:
    proposal = StrategyProposal.model_validate(_valid_proposal_data())
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": _live_definition()},
        has_active_shadow=True,
    )
    assert result.status is ProposalValidationStatus.ACTIVE_EXPERIMENT_EXISTS


def test_validator_rejects_all_changes_identical_to_live() -> None:
    live_def = _live_definition()
    data = _valid_proposal_data()
    data["changes"] = {"minimum_top_gap": live_def.parameters["minimum_top_gap"]}
    proposal = StrategyProposal.model_validate(data)
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": live_def},
    )
    assert result.status is ProposalValidationStatus.SEMANTIC_INVARIANT_FAILED


def test_validator_accepts_partial_change_that_includes_unchanged() -> None:
    """If at least one change is actually different, it's valid."""
    live_def = _live_definition()
    data = _valid_proposal_data()
    data["changes"] = {
        "minimum_top_gap": live_def.parameters["minimum_top_gap"],  # unchanged
        "minimum_top_probability": "0.44",  # changed
    }
    proposal = StrategyProposal.model_validate(data)
    result = validate_proposal(
        proposal,
        live_definitions={"football_1x2_bounded_loss": live_def},
    )
    assert result.status is ProposalValidationStatus.VALID
