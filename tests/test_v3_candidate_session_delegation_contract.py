"""V3-09A6: session-delegation contract and chain verifier tests.

Synthetic in-memory coverage: a well-formed chain of typed records is
accepted with the single fixed-text reason; each failure kind (empty
chain, duplicate session ids, empty fallback names, non-canonical
instants, malformed chain input) is one typed rejected verdict with
fixed texts; the record dataclass invariants reject contradictory
shapes; the assessment dataclass rejects contradictions; and the pinned
contract version constant is decoupled from unrelated vocabularies.
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from trader.application.candidate_session_delegation_contract import (
    REASON_CHAIN_MALFORMED,
    REASON_DUPLICATE_SESSION_ID,
    REASON_EMPTY_CHAIN,
    REASON_EMPTY_FALLBACK_NAME,
    REASON_NON_CANONICAL_INSTANT,
    REASON_RECORD_FIELDS_MALFORMED,
    REASON_WELL_FORMED,
    SESSION_DELEGATION_CONTRACT_VERSION,
    SessionDelegationChainAssessment,
    SessionDelegationContract,
    SessionDelegationVerdict,
    verify_session_delegation_chain,
)

DELEGATED_AT = datetime(2026, 12, 12, 2, 0, tzinfo=UTC)


def _record(
    session_id: str = "sess-09a6-a",
    delegated_at: datetime = DELEGATED_AT,
    model: str = "model-09a6-primary",
    fallback_chain: tuple[str, ...] = ("model-09a6-fallback",),
) -> SessionDelegationContract:
    return SessionDelegationContract(
        session_id=session_id,
        delegated_at=delegated_at,
        model=model,
        fallback_chain=fallback_chain,
    )


def test_well_formed_chain_is_accepted() -> None:
    chain = (
        _record(),
        _record(
            session_id="sess-09a6-b",
            delegated_at=datetime(2026, 12, 12, 3, 0, tzinfo=UTC),
            fallback_chain=("model-09a6-fallback-1", "model-09a6-fallback-2"),
        ),
    )
    assessment = verify_session_delegation_chain(chain)
    assert assessment.verdict is SessionDelegationVerdict.ACCEPTED
    assert assessment.reasons == (REASON_WELL_FORMED,)


def test_empty_chain_is_rejected() -> None:
    assessment = verify_session_delegation_chain(())
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_EMPTY_CHAIN,)


def test_duplicate_session_ids_are_rejected() -> None:
    chain = (_record(), _record(session_id="sess-09a6-a"))
    assessment = verify_session_delegation_chain(chain)
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_DUPLICATE_SESSION_ID,)


def test_empty_fallback_name_is_rejected() -> None:
    # The constructor already rejects an empty fallback name; bypass it to
    # prove the verifier re-derives the same rule over the chain.
    record = _record()
    object.__setattr__(record, "fallback_chain", ("model-09a6-fallback", ""))
    assessment = verify_session_delegation_chain((record,))
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_EMPTY_FALLBACK_NAME,)


def test_non_canonical_instant_is_rejected() -> None:
    # The constructor already rejects non-canonical instants; bypass it to
    # prove the verifier re-derives the same rule over the chain.
    non_canonical = DELEGATED_AT + timedelta(microseconds=250000)
    record = _record()
    object.__setattr__(record, "delegated_at", non_canonical)
    assessment = verify_session_delegation_chain((record,))
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_NON_CANONICAL_INSTANT,)


def test_malformed_chain_input_is_one_typed_rejection() -> None:
    for malformed in (
        [_record()],
        ("not-a-record",),
        None,
    ):
        assessment = verify_session_delegation_chain(malformed)  # type: ignore[arg-type]
        assert assessment.verdict is SessionDelegationVerdict.REJECTED
        assert assessment.reasons == (REASON_CHAIN_MALFORMED,)


def test_record_invariants_reject_contradictory_shapes() -> None:
    with pytest.raises(ValueError):
        _record(session_id="")
    with pytest.raises(ValueError):
        _record(model="")
    with pytest.raises(ValueError):
        _record(
            delegated_at=datetime(
                2026, 12, 12, 2, 0, tzinfo=timezone(timedelta(hours=8))
            )
        )
    with pytest.raises(ValueError):
        _record(delegated_at=datetime(2026, 12, 12, 2, 0))
    with pytest.raises(ValueError):
        _record(fallback_chain=["model-09a6-fallback"])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        _record(fallback_chain=("model-09a6-fallback", ""))


def test_assessment_dataclass_rejects_contradictions() -> None:
    with pytest.raises(ValueError):
        SessionDelegationChainAssessment(
            verdict=SessionDelegationVerdict.ACCEPTED,
            reasons=(),
        )
    with pytest.raises(ValueError):
        SessionDelegationChainAssessment(
            verdict=SessionDelegationVerdict.ACCEPTED,
            reasons=(REASON_WELL_FORMED, REASON_WELL_FORMED),
        )
    with pytest.raises(ValueError):
        SessionDelegationChainAssessment(
            verdict=SessionDelegationVerdict.REJECTED,
            reasons=(),
        )


def test_contract_version_is_decoupled_from_verdict_vocabulary() -> None:
    assert SESSION_DELEGATION_CONTRACT_VERSION == 1
    assert {member.value for member in SessionDelegationVerdict} == {
        "accepted",
        "rejected",
    }
    assert REASON_WELL_FORMED not in {
        REASON_EMPTY_CHAIN,
        REASON_DUPLICATE_SESSION_ID,
        REASON_EMPTY_FALLBACK_NAME,
        REASON_NON_CANONICAL_INSTANT,
        REASON_CHAIN_MALFORMED,
    }


def test_tampered_empty_session_id_is_rejected() -> None:
    # The constructor rejects an empty session id; bypass it to prove the
    # verifier re-derives field rules over the chain.
    record = _record()
    object.__setattr__(record, "session_id", "")
    assessment = verify_session_delegation_chain((record,))
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_RECORD_FIELDS_MALFORMED,)


def test_tampered_empty_model_is_rejected() -> None:
    record = _record()
    object.__setattr__(record, "model", "")
    assessment = verify_session_delegation_chain((record,))
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_RECORD_FIELDS_MALFORMED,)


def test_tampered_non_tuple_fallback_chain_is_rejected() -> None:
    record = _record()
    object.__setattr__(record, "fallback_chain", ["model-09a6-fallback"])
    assessment = verify_session_delegation_chain((record,))
    assert assessment.verdict is SessionDelegationVerdict.REJECTED
    assert assessment.reasons == (REASON_RECORD_FIELDS_MALFORMED,)
