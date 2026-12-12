"""V3-09A6: pinned PROMPT evidence-contract vocabulary tests.

Synthetic in-memory coverage: a canonical prompt descriptor binds to a
DecisionEvidenceReference-compatible identity; non-canonical bytes (non-UTF-8,
surrogates, duplicate JSON keys, reordered keys) and digest mismatches are
rejected at construction; a prompt recorded after consumption is one typed
rejected outcome with fixed text; the dataclass invariants reject
contradictory shapes; the pinned constants stay decoupled from the 09A3
capture profile.
"""

import hashlib
from datetime import UTC, datetime, timedelta, timezone

import pytest

from trader.agents.contracts import ArtifactRef
from trader.application.candidate_action_prompt_contract import (
    CANDIDATE_ACTION_PROMPT_ARTIFACT_REF,
    CANDIDATE_ACTION_PROMPT_ROLES,
    PROMPT_CONTRACT_VERSION,
    REASON_RECORDED_AFTER_CONSUMPTION,
    PromptArtifact,
    PromptBinding,
    PromptBindingStatus,
    bind_prompt_to_decision_identity,
    make_candidate_action_prompt_artifact,
)
from trader.decision_evidence import DecisionEvidenceRole, DecisionIdentity

PROMPT_BYTES = b'{"instruction":"research the pre-match candidate","v1":1}'
RECORDED_AT = datetime(2026, 12, 12, 5, 50, tzinfo=UTC)
CONSUMED_AT = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)


def _identity(consumed_at: datetime = CONSUMED_AT) -> DecisionIdentity:
    return DecisionIdentity(
        decision_id="synthetic-09a6",
        code_revision="a" * 40,
        consumed_at=consumed_at,
    )


def test_canonical_prompt_binds_to_identity_shape() -> None:
    prompt = make_candidate_action_prompt_artifact(PROMPT_BYTES, RECORDED_AT)
    binding = bind_prompt_to_decision_identity(prompt, _identity())
    assert binding.status is PromptBindingStatus.BOUND
    assert binding.reasons == ()
    assert prompt.role is DecisionEvidenceRole.PROMPT
    assert prompt.artifact.ref == CANDIDATE_ACTION_PROMPT_ARTIFACT_REF
    assert prompt.artifact.sha256 == hashlib.sha256(PROMPT_BYTES).hexdigest()


def test_prompt_recorded_after_consumption_is_rejected_with_fixed_text() -> None:
    prompt = make_candidate_action_prompt_artifact(
        PROMPT_BYTES, CONSUMED_AT + timedelta(minutes=1)
    )
    binding = bind_prompt_to_decision_identity(prompt, _identity())
    assert binding.status is PromptBindingStatus.REJECTED
    assert binding.reasons == (REASON_RECORDED_AFTER_CONSUMPTION,)


@pytest.mark.parametrize(
    "bad_bytes",
    [
        b'{"a":1,"a":2}',
        rb'{"a":"\ud800"}',
        b"\xff\xfe not utf8",
        b'{"b":1,"a":2}',
        b"not json",
        b"{}",
    ],
)
def test_non_canonical_bytes_are_rejected_at_construction(bad_bytes: bytes) -> None:
    with pytest.raises(ValueError):
        PromptArtifact(
            role=DecisionEvidenceRole.PROMPT,
            artifact=ArtifactRef(
                ref=CANDIDATE_ACTION_PROMPT_ARTIFACT_REF,
                sha256=hashlib.sha256(bad_bytes).hexdigest(),
            ),
            content=bad_bytes,
            recorded_at=RECORDED_AT,
        )


def test_digest_mismatch_and_unpinned_ref_are_rejected() -> None:
    with pytest.raises(ValueError):
        PromptArtifact(
            role=DecisionEvidenceRole.PROMPT,
            artifact=ArtifactRef(
                ref=CANDIDATE_ACTION_PROMPT_ARTIFACT_REF,
                sha256="0" * 64,
            ),
            content=PROMPT_BYTES,
            recorded_at=RECORDED_AT,
        )
    with pytest.raises(ValueError):
        PromptArtifact(
            role=DecisionEvidenceRole.PROMPT,
            artifact=ArtifactRef(
                ref="some-other-artifact-ref",
                sha256=hashlib.sha256(PROMPT_BYTES).hexdigest(),
            ),
            content=PROMPT_BYTES,
            recorded_at=RECORDED_AT,
        )
    with pytest.raises(ValueError):
        PromptArtifact(
            role=DecisionEvidenceRole.SCHEMA,
            artifact=ArtifactRef(
                ref=CANDIDATE_ACTION_PROMPT_ARTIFACT_REF,
                sha256=hashlib.sha256(PROMPT_BYTES).hexdigest(),
            ),
            content=PROMPT_BYTES,
            recorded_at=RECORDED_AT,
        )


def test_bad_types_raise_before_any_binding() -> None:
    with pytest.raises(ValueError):
        bind_prompt_to_decision_identity("not-a-prompt", _identity())  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        bind_prompt_to_decision_identity(
            make_candidate_action_prompt_artifact(PROMPT_BYTES, RECORDED_AT),
            "not-an-identity",  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        make_candidate_action_prompt_artifact(PROMPT_BYTES, datetime(2026, 12, 12))
    with pytest.raises(ValueError):
        make_candidate_action_prompt_artifact(
            PROMPT_BYTES, datetime(2026, 12, 12, tzinfo=timezone(timedelta(hours=1)))
        )


def test_binding_dataclass_rejects_contradictions() -> None:
    with pytest.raises(ValueError):
        PromptBinding(status=PromptBindingStatus.BOUND, reasons=("r",))
    with pytest.raises(ValueError):
        PromptBinding(status=PromptBindingStatus.REJECTED, reasons=())
    with pytest.raises(ValueError):
        PromptBinding(status="bound", reasons=())  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        PromptBinding(status=PromptBindingStatus.REJECTED, reasons=["r"])  # type: ignore[arg-type]


def test_pinned_constants_are_decoupled_from_capture_profile() -> None:
    assert CANDIDATE_ACTION_PROMPT_ROLES == frozenset({DecisionEvidenceRole.PROMPT})
    assert CANDIDATE_ACTION_PROMPT_ROLES.isdisjoint(
        {
            DecisionEvidenceRole.CONFIGURATION,
            DecisionEvidenceRole.SCHEMA,
            DecisionEvidenceRole.PRODUCER_OUTPUT,
        }
    )
    assert CANDIDATE_ACTION_PROMPT_ARTIFACT_REF != "candidate-action-input-v1"
    assert PROMPT_CONTRACT_VERSION == 1


def test_prompt_recorded_exactly_at_consumption_binds() -> None:
    # The boundary case: recorded_at == consumed_at is explicitly at-or-before.
    prompt = make_candidate_action_prompt_artifact(PROMPT_BYTES, CONSUMED_AT)
    binding = bind_prompt_to_decision_identity(prompt, _identity())
    assert binding.status is PromptBindingStatus.BOUND
    assert binding.reasons == ()
