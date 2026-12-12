"""V3-09A6 typed session-delegation contract for synthetic chains.

A narrow additive, in-memory-only contract module: one typed delegation
record (``SessionDelegationContract``) binding a non-empty session id, a
canonical UTC delegation instant, a non-empty model descriptor, and a
fallback chain of non-empty model names, plus one verifier
(``verify_session_delegation_chain``) that decides whether a chain of such
records is well-formed (no duplicate session ids, fallback names non-empty,
instants canonical) and returns one typed accept/reject verdict whose
reasons are fixed texts only. Disposition FOUNDATION: it introduces the
record shape and verifier only; it performs no capture, no storage, no
scheduling, no delegation handoff, and never consumes bytes, so there is no
decode surface — every input is typed and validated with ``ValueError``/
``TypeError`` before any operation. It imports no V2 production path and
mutates no store.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

#: Pinned contract version for the synthetic V3-09A6 record shape.
SESSION_DELEGATION_CONTRACT_VERSION = 1

#: Fixed-text reason for a chain with no records at all.
REASON_EMPTY_CHAIN = "delegation chain must contain at least one record"

#: Fixed-text reason for a repeated session id within one chain.
REASON_DUPLICATE_SESSION_ID = "session ids within a chain must be unique"

#: Fixed-text reason for an empty fallback name surviving into a chain.
REASON_EMPTY_FALLBACK_NAME = "fallback model names must be non-empty"

#: Fixed-text reason for an instant that is not canonical UTC seconds.
REASON_NON_CANONICAL_INSTANT = "delegation instants must be canonical UTC seconds"

#: Fixed-text reason for a malformed chain input; echoes no inputs.
REASON_CHAIN_MALFORMED = "delegation chain must be a tuple of typed records"
REASON_RECORD_FIELDS_MALFORMED = (
    "delegation record fields must satisfy the typed record contract"
)

#: Fixed-text reason carried by an accepted verdict.
REASON_WELL_FORMED = "delegation chain is well-formed"


def _is_canonical_instant(value: datetime) -> bool:
    """True for a tz-aware UTC datetime at whole-second resolution."""

    return (
        type(value) is datetime
        and value.tzinfo is not None
        and value.utcoffset().total_seconds() == 0
        and value.microsecond == 0
    )


@dataclass(frozen=True, slots=True)
class SessionDelegationContract:
    """One typed delegation record; in-memory only.

    ``session_id`` and ``model`` are non-empty strings, ``delegated_at``
    is a canonical UTC instant (tz-aware, zero offset, whole seconds),
    and ``fallback_chain`` is a tuple of non-empty model names.
    Contradictory shapes raise ``ValueError``/``TypeError`` in
    ``__post_init__`` before any use.
    """

    session_id: str
    delegated_at: datetime
    model: str
    fallback_chain: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.session_id) is not str or not self.session_id:
            raise ValueError("session_id must be a non-empty string")
        if type(self.model) is not str or not self.model:
            raise ValueError("model must be a non-empty string")
        if type(self.delegated_at) is not datetime or not _is_canonical_instant(
            self.delegated_at
        ):
            raise ValueError("delegated_at must be a canonical UTC instant")
        if type(self.fallback_chain) is not tuple:
            raise ValueError("fallback_chain must be a tuple of strings")
        for name in self.fallback_chain:
            if type(name) is not str or not name:
                raise ValueError("fallback names must be non-empty strings")


class SessionDelegationVerdict(StrEnum):
    """One typed outcome for the chain verifier."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class SessionDelegationChainAssessment:
    """The outcome of verifying one delegation chain.

    ``accepted`` carries exactly one fixed-text reason; ``rejected``
    carries at least one fixed-text failure reason. No reason ever
    echoes a session id, model name, or instant.
    """

    verdict: SessionDelegationVerdict
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.verdict) is not SessionDelegationVerdict:
            raise ValueError("verdict must be a SessionDelegationVerdict member")
        if type(self.reasons) is not tuple or any(
            type(item) is not str or not item for item in self.reasons
        ):
            raise ValueError("reasons must be a tuple of non-empty fixed texts")
        if self.verdict is SessionDelegationVerdict.ACCEPTED and len(self.reasons) != 1:
            raise ValueError("an accepted verdict carries exactly one reason")
        if self.verdict is SessionDelegationVerdict.REJECTED and not self.reasons:
            raise ValueError("a rejected verdict carries at least one reason")


def verify_session_delegation_chain(
    chain: tuple[SessionDelegationContract, ...],
) -> SessionDelegationChainAssessment:
    """Verify one in-memory delegation chain; fail-closed, typed reasons.

    Malformed chain inputs (non-tuple, non-record members) and rule
    failures (empty chain, duplicate session ids, empty fallback names,
    non-canonical instants) each become one typed ``rejected`` verdict
    with fixed-text reasons that never echo ids, models, or instants.
    Record shapes were already rejected by each record's own
    ``__post_init__``; the verifier re-derives the same rules — plus
    field type strictness — over the chain so a bypass of the
    constructor cannot pass.
    """

    if type(chain) is not tuple or any(
        type(item) is not SessionDelegationContract for item in chain
    ):
        return SessionDelegationChainAssessment(
            verdict=SessionDelegationVerdict.REJECTED,
            reasons=(REASON_CHAIN_MALFORMED,),
        )
    if not chain:
        return SessionDelegationChainAssessment(
            verdict=SessionDelegationVerdict.REJECTED,
            reasons=(REASON_EMPTY_CHAIN,),
        )
    failures: list[str] = []
    seen_session_ids: set[str] = set()
    for record in chain:
        if record.session_id in seen_session_ids:
            failures.append(REASON_DUPLICATE_SESSION_ID)
        seen_session_ids.add(record.session_id)
        if (
            not isinstance(record.session_id, str)
            or not record.session_id
            or not isinstance(record.model, str)
            or not record.model
            or type(record.fallback_chain) is not tuple
        ):
            failures.append(REASON_RECORD_FIELDS_MALFORMED)
        if any(not name for name in record.fallback_chain):
            failures.append(REASON_EMPTY_FALLBACK_NAME)
        if not _is_canonical_instant(record.delegated_at):
            failures.append(REASON_NON_CANONICAL_INSTANT)
    if failures:
        return SessionDelegationChainAssessment(
            verdict=SessionDelegationVerdict.REJECTED,
            reasons=tuple(dict.fromkeys(failures)),
        )
    return SessionDelegationChainAssessment(
        verdict=SessionDelegationVerdict.ACCEPTED,
        reasons=(REASON_WELL_FORMED,),
    )
