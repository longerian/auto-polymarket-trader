"""V3-09A5: frozen-context research readiness assessment tests.

Synthetic ``tmp_path`` coverage: the candidate-action profile (sealed by
V3-09A3 capture) is assessed in FROZEN_CONTEXT_RESEARCH mode and reported
NON_REPLAYABLE with the profile-lacks-prompt fact added; a record that
carries a PROMPT role upgrades the grade without changing the derived
verdict; verification failures are one typed unverifiable outcome with
fixed text; the dataclass invariants reject contradictory shapes.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.agents.contracts import ArtifactRef
from trader.application.candidate_action_frozen_context import (
    CANDIDATE_ACTION_PROFILE_ROLES,
    REASON_PROFILE_LACKS_PROMPT,
    REASON_VERIFICATION_FAILED,
    FrozenContextAssessment,
    FrozenContextAssessmentStatus,
    assess_candidate_action_frozen_context,
)
from trader.application.candidate_action_replay import (
    CANDIDATE_ACTION_INPUT_ARTIFACT_REF,
    CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF,
    CANDIDATE_ACTION_INPUT_SCHEMA_BYTES,
    CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
    SUPPORTED_CODE_REVISIONS,
    CandidateActionCaptureRequest,
    decide_candidate_required_action,
    render_pre_match_candidate_input,
)
from trader.decision_evidence import (
    DecisionEvidenceItem,
    DecisionEvidenceRole,
    DecisionIdentity,
    seal_decision_evidence,
)
from trader.decision_evidence_store import (
    DecisionEvidenceReference,
    DecisionEvidenceStore,
    ReplayMode,
    ReplayReadiness,
    ReplayReadinessGrade,
)
from trader.domain.candidate import Candidate, CandidateIdentity, CandidateState

SUPPORTED_REVISION = next(iter(SUPPORTED_CODE_REVISIONS))
CREATED_AT = datetime(2026, 12, 12, 2, 0, tzinfo=UTC)
UPDATED_AT = datetime(2026, 12, 12, 2, 30, 0, 250000, tzinfo=UTC)
OBSERVED_AT = datetime(2026, 12, 12, 5, 50, tzinfo=UTC)
CONSUMED_AT = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path


def _identity() -> CandidateIdentity:
    return CandidateIdentity(
        candidate_id="cand-09a5",
        workflow_id="wf-09a5",
        candidate_key="key-09a5",
        market_id="mkt-09a5",
        event_id=None,
    )


def _candidate() -> Candidate:
    return Candidate(
        identity=_identity(),
        state=CandidateState.DISCOVERED,
        version=0,
        created_at=CREATED_AT,
        updated_at=UPDATED_AT,
    )


def _capture_reference(root: Path) -> DecisionEvidenceReference:
    decision = decide_candidate_required_action(
        render_pre_match_candidate_input(_candidate()),
        capture=CandidateActionCaptureRequest(
            root=root,
            code_revision=SUPPORTED_REVISION,
            consumed_at=CONSUMED_AT,
            observed_at=OBSERVED_AT,
        ),
    )
    assert decision.capture_reference is not None
    return decision.capture_reference


def _item(
    role: DecisionEvidenceRole,
    ref: str,
    content: bytes,
    observed_at: datetime = OBSERVED_AT,
) -> DecisionEvidenceItem:
    return DecisionEvidenceItem(
        role=role,
        observed_at=observed_at,
        artifact=ArtifactRef(ref=ref, sha256=hashlib.sha256(content).hexdigest()),
        content=content,
    )


def test_candidate_action_profile_is_non_replayable_in_frozen_context(
    root: Path,
) -> None:
    reference = _capture_reference(root)
    assessment = assess_candidate_action_frozen_context(reference, root)
    assert assessment.status is FrozenContextAssessmentStatus.ASSESSED
    assert assessment.readiness is not None
    assert assessment.readiness.mode is ReplayMode.FROZEN_CONTEXT_RESEARCH
    assert assessment.readiness.grade is ReplayReadinessGrade.NON_REPLAYABLE
    assert assessment.profile_is_candidate_action is True
    assert REASON_PROFILE_LACKS_PROMPT in assessment.reasons


def test_reasons_carry_the_store_derived_missing_requirements(root: Path) -> None:
    reference = _capture_reference(root)
    assessment = assess_candidate_action_frozen_context(reference, root)
    assert assessment.readiness is not None
    for requirement in assessment.readiness.missing_requirements:
        assert requirement in assessment.reasons


def test_a_prompt_role_record_upgrades_without_profile_flag(root: Path) -> None:
    prompt_bytes = b'{"prompt":"synthetic"}'
    items = (
        _item(
            DecisionEvidenceRole.CONFIGURATION,
            CANDIDATE_ACTION_INPUT_ARTIFACT_REF,
            render_pre_match_candidate_input(_candidate()),
        ),
        _item(
            DecisionEvidenceRole.SCHEMA,
            CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF,
            CANDIDATE_ACTION_INPUT_SCHEMA_BYTES,
        ),
        _item(
            DecisionEvidenceRole.PRODUCER_OUTPUT,
            CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
            b'{"contract_version":1,"required_action":"research_t24"}',
            observed_at=CONSUMED_AT,
        ),
        _item(
            DecisionEvidenceRole.PROMPT,
            "candidate-action-prompt-v1",
            prompt_bytes,
        ),
    )
    identity = DecisionIdentity(
        decision_id="synthetic-09a5-prompt",
        code_revision=SUPPORTED_REVISION,
        consumed_at=CONSUMED_AT,
    )
    envelope = seal_decision_evidence(identity, items)
    reference = DecisionEvidenceReference(identity=identity, digest=envelope.digest)
    DecisionEvidenceStore(root).submit(reference, envelope)
    assessment = assess_candidate_action_frozen_context(reference, root)
    assert assessment.status is FrozenContextAssessmentStatus.ASSESSED
    assert assessment.readiness is not None
    assert assessment.readiness.grade is ReplayReadinessGrade.PARTIAL
    assert assessment.profile_is_candidate_action is False


def test_unverifiable_reference_is_one_typed_outcome(root: Path) -> None:
    identity = DecisionIdentity(
        decision_id="missing-09a5",
        code_revision=SUPPORTED_REVISION,
        consumed_at=CONSUMED_AT,
    )
    reference = DecisionEvidenceReference(identity=identity, digest="0" * 64)
    assessment = assess_candidate_action_frozen_context(reference, root)
    assert assessment.status is FrozenContextAssessmentStatus.UNVERIFIABLE
    assert assessment.readiness is None
    assert assessment.profile_is_candidate_action is False
    assert assessment.reasons == (REASON_VERIFICATION_FAILED,)


def test_non_reference_input_is_rejected(root: Path) -> None:
    with pytest.raises(ValueError):
        assess_candidate_action_frozen_context("not-a-reference", root)  # type: ignore[arg-type]


def test_profile_constant_is_the_09a3_sealed_roles() -> None:
    assert CANDIDATE_ACTION_PROFILE_ROLES == frozenset(
        {
            DecisionEvidenceRole.CONFIGURATION,
            DecisionEvidenceRole.SCHEMA,
            DecisionEvidenceRole.PRODUCER_OUTPUT,
        }
    )


def test_assessment_dataclass_rejects_contradictions() -> None:
    readiness = ReplayReadiness(
        mode=ReplayMode.FROZEN_CONTEXT_RESEARCH,
        grade=ReplayReadinessGrade.NON_REPLAYABLE,
        bound_facts=(),
        missing_requirements=("missing",),
    )
    with pytest.raises(ValueError):
        FrozenContextAssessment(
            status=FrozenContextAssessmentStatus.ASSESSED,
            readiness=None,
            profile_is_candidate_action=True,
            reasons=("r",),
        )
    with pytest.raises(ValueError):
        FrozenContextAssessment(
            status=FrozenContextAssessmentStatus.ASSESSED,
            readiness=readiness,
            profile_is_candidate_action=True,
            reasons=(),
        )
    with pytest.raises(ValueError):
        FrozenContextAssessment(
            status=FrozenContextAssessmentStatus.UNVERIFIABLE,
            readiness=readiness,
            profile_is_candidate_action=False,
            reasons=("r",),
        )
