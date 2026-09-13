"""Structured proposal model and deterministic validator for shadow experiments.

This module implements the proposal schema defined in issue #39 / PR #38 RFC.
An Agent emits a falsifiable tuning proposal; deterministic Python validates
it and may append a new shadow-only strategy definition.

Safety invariants enforced here:
- base_version must be the current live version of strategy_key
- only allowlisted parameters may be changed
- no lifecycle / execution / risk mutation allowed
- proposal fingerprint is deterministic for idempotent retry
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from trader.config import StrategyDefinitionConfig

# ── Allowlisted tunable parameters per strategy key ──────────────────────

TUNABLE_PARAMETERS: dict[str, frozenset[str]] = {
    "football_1x2_bounded_loss": frozenset(
        {
            "max_loss_fraction",
            "minimum_top_probability",
            "minimum_top_gap",
            "strong_top_probability",
            "strong_top_gap",
            "standard_risk_multiplier",
            "strong_risk_multiplier",
            "minimum_evidence_sources",
        }
    ),
}

# ── Validation result ────────────────────────────────────────────────────


class ProposalValidationStatus(StrEnum):
    VALID = "valid"
    INVALID_SCHEMA = "invalid_schema"
    STALE_BASELINE = "stale_baseline"
    DUPLICATE = "duplicate"
    ACTIVE_EXPERIMENT_EXISTS = "active_experiment_exists"
    UNSUPPORTED_PARAMETER = "unsupported_parameter"
    SEMANTIC_INVARIANT_FAILED = "semantic_invariant_failed"


class ProposalValidationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: ProposalValidationStatus
    proposal_id: str
    fingerprint: str
    message: str = ""

    @property
    def is_valid(self) -> bool:
        return self.status is ProposalValidationStatus.VALID


# ── Proposal model ───────────────────────────────────────────────────────


class LessonRef(BaseModel):
    """Typed lesson reference (issue #215 §9).

    The AI cannot self-claim that a lesson is validated: the budget
    validator dereferences each ref against the lesson registry
    deterministically and fails closed on any mismatch
    (``stale_lesson_reference`` et al).
    """

    model_config = ConfigDict(extra="forbid")

    lesson_id: str = Field(min_length=1)
    validation_id: str = Field(min_length=1)
    validation_hash: str = Field(min_length=1)
    expected_status: str = "supported"


class ProposalEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved_sample_count: int = Field(ge=0)
    references: tuple[str, ...] = ()
    # Issue #215 §9: typed lesson refs (proposal schema v2 surface).
    # String ``references`` remain free-form context and are NEVER
    # sufficient to cite a lesson as evidence.
    lesson_refs: tuple[LessonRef, ...] = ()


class StrategyProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Issue #215 §9: v2 = typed lesson_refs on the evidence block.
    proposal_schema_version: int = Field(ge=1, le=2)
    proposal_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    strategy_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    base_version: Annotated[
        str,
        StringConstraints(strip_whitespace=True, pattern=r"^\d+\.\d+\.\d+$"),
    ]
    hypothesis: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    falsification: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    changes: dict[str, str] = Field(min_length=1)
    evidence: ProposalEvidence = Field(default_factory=lambda: ProposalEvidence(resolved_sample_count=0))
    created_at: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

    @model_validator(mode="after")
    def require_non_empty_changes_values(self) -> StrategyProposal:
        for key, value in self.changes.items():
            if not value.strip():
                raise ValueError(f"change value for '{key}' must not be empty")
        return self


# ── Fingerprint ──────────────────────────────────────────────────────────


def proposal_fingerprint(proposal: StrategyProposal) -> str:
    """Deterministic SHA-256 fingerprint for idempotent dedup.

    Only identity-bearing fields participate: strategy_key, base_version,
    and the sorted change set. Metadata (timestamps, evidence, source) is
    intentionally excluded so that the same tuning hypothesis retried
    with different evidence or timestamps still deduplicates.
    """
    canonical = json.dumps(
        {
            "strategy_key": proposal.strategy_key,
            "base_version": proposal.base_version,
            "changes": dict(sorted(proposal.changes.items())),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ── Validator ────────────────────────────────────────────────────────────


def validate_proposal(
    proposal: StrategyProposal,
    live_definitions: Mapping[str, StrategyDefinitionConfig],
    existing_fingerprints: frozenset[str] = frozenset(),
    has_active_shadow: bool = False,
) -> ProposalValidationResult:
    """Validate a proposal against current strategy state.

    Args:
        proposal: The strategy tuning proposal.
        live_definitions: Mapping of strategy_key → current live definition.
        existing_fingerprints: Set of proposal fingerprints already seen.
        has_active_shadow: Whether an active shadow exists for this strategy key.

    Returns:
        ProposalValidationResult with status and diagnostic message.
    """
    fingerprint = proposal_fingerprint(proposal)

    # Check idempotent dedup
    if fingerprint in existing_fingerprints:
        return ProposalValidationResult(
            status=ProposalValidationStatus.DUPLICATE,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message="duplicate proposal (same fingerprint already processed)",
        )

    # Check active shadow
    if has_active_shadow:
        return ProposalValidationResult(
            status=ProposalValidationStatus.ACTIVE_EXPERIMENT_EXISTS,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message="an active shadow experiment already exists for this strategy key",
        )

    # Check base version is the current live version
    live_def = live_definitions.get(proposal.strategy_key)
    if live_def is None:
        return ProposalValidationResult(
            status=ProposalValidationStatus.STALE_BASELINE,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message=f"strategy key '{proposal.strategy_key}' has no live definition",
        )
    if live_def.version != proposal.base_version:
        return ProposalValidationResult(
            status=ProposalValidationStatus.STALE_BASELINE,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message=(
                f"base_version '{proposal.base_version}' does not match "
                f"current live version '{live_def.version}'"
            ),
        )

    # Check parameter allowlist
    allowlist = TUNABLE_PARAMETERS.get(proposal.strategy_key)
    if allowlist is None:
        return ProposalValidationResult(
            status=ProposalValidationStatus.UNSUPPORTED_PARAMETER,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message=f"strategy key '{proposal.strategy_key}' has no tunable parameter surface",
        )
    unknown_params = set(proposal.changes) - allowlist
    if unknown_params:
        return ProposalValidationResult(
            status=ProposalValidationStatus.UNSUPPORTED_PARAMETER,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message=(
                f"unsupported parameters for '{proposal.strategy_key}': "
                f"{', '.join(sorted(unknown_params))}"
            ),
        )

    # Check that changes actually differ from live values
    unchanged = {
        k for k, v in proposal.changes.items() if live_def.parameters.get(k) == v
    }
    if unchanged == set(proposal.changes):
        return ProposalValidationResult(
            status=ProposalValidationStatus.SEMANTIC_INVARIANT_FAILED,
            proposal_id=proposal.proposal_id,
            fingerprint=fingerprint,
            message="all proposed changes are identical to current live values",
        )

    return ProposalValidationResult(
        status=ProposalValidationStatus.VALID,
        proposal_id=proposal.proposal_id,
        fingerprint=fingerprint,
        message="proposal is valid",
    )
