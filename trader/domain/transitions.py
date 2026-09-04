"""Pure transition rules for the isolated V3 Candidate aggregate."""

from dataclasses import dataclass, replace

from trader.domain.candidate import (
    CAPITAL_TERMINAL_STATES,
    Candidate,
    CandidateState,
    TerminalReason,
)
from trader.domain.candidate_events import (
    CANDIDATE_EVENT_SCHEMA_VERSION,
    CandidateTransition,
    CandidateTransitionEvent,
)


class CandidateDomainError(ValueError):
    """Base class for rejected candidate commands."""


class CandidateVersionConflict(CandidateDomainError):
    """The caller acted on a stale aggregate version."""


class InvalidCandidateTransition(CandidateDomainError):
    """The requested state edge is not part of the lifecycle."""


class CandidateInvariantViolation(CandidateDomainError):
    """Required evidence or state-bound data is absent or inconsistent."""


ALLOWED_TRANSITIONS: dict[CandidateState, frozenset[CandidateState]] = {
    CandidateState.DISCOVERED: frozenset(
        {CandidateState.T24_RESEARCH_PENDING, CandidateState.NO_TRADE}
    ),
    CandidateState.T24_RESEARCH_PENDING: frozenset(
        {CandidateState.T24_RESEARCH_VALID, CandidateState.NO_TRADE}
    ),
    CandidateState.T24_RESEARCH_VALID: frozenset(
        {CandidateState.T24_FINALIZED, CandidateState.NO_TRADE}
    ),
    CandidateState.T24_FINALIZED: frozenset(
        {CandidateState.T2_SCHEDULED, CandidateState.NO_TRADE}
    ),
    CandidateState.T2_SCHEDULED: frozenset(
        {CandidateState.T2_RESEARCH_PENDING, CandidateState.NO_TRADE}
    ),
    CandidateState.T2_RESEARCH_PENDING: frozenset(
        {CandidateState.T2_FINALIZED, CandidateState.NO_TRADE}
    ),
    CandidateState.T2_FINALIZED: frozenset(
        {CandidateState.NO_TRADE, CandidateState.TRADE_ELIGIBLE}
    ),
    CandidateState.TRADE_ELIGIBLE: frozenset(
        {CandidateState.EXECUTION_PENDING, CandidateState.NO_TRADE}
    ),
    CandidateState.EXECUTION_PENDING: frozenset(
        {
            CandidateState.EXECUTED,
            CandidateState.REJECTED,
            CandidateState.REMOTE_UNKNOWN,
        }
    ),
    CandidateState.EXECUTED: frozenset({CandidateState.SETTLED}),
    CandidateState.REMOTE_UNKNOWN: frozenset(
        {CandidateState.EXECUTED, CandidateState.REJECTED}
    ),
    CandidateState.SETTLED: frozenset({CandidateState.REVIEWED}),
    CandidateState.NO_TRADE: frozenset({CandidateState.REVIEWED}),
    CandidateState.REJECTED: frozenset({CandidateState.REVIEWED}),
    CandidateState.REVIEWED: frozenset(),
}


@dataclass(frozen=True, slots=True)
class TransitionResult:
    candidate: Candidate
    event: CandidateTransitionEvent


def apply_candidate_transition(
    candidate: Candidate, command: CandidateTransition
) -> TransitionResult:
    """Validate and apply one candidate-local state transition.

    Idempotent replay lookup and the atomic compare-and-swap are repository
    responsibilities. This pure function validates the same expected version
    before producing the snapshot and immutable event that a repository stores.
    """

    if command.expected_version != candidate.version:
        raise CandidateVersionConflict(
            "candidate version conflict: "
            f"expected {command.expected_version}, current {candidate.version}"
        )
    if command.target_state not in ALLOWED_TRANSITIONS[candidate.state]:
        raise InvalidCandidateTransition(
            f"cannot transition candidate from {candidate.state.value} "
            f"to {command.target_state.value}"
        )
    if command.occurred_at < candidate.updated_at:
        raise CandidateInvariantViolation(
            "transition timestamp cannot precede aggregate updated_at"
        )
    if (
        command.approval_fingerprint is not None
        and candidate.approval_fingerprint is None
        and command.target_state is not CandidateState.EXECUTION_PENDING
    ):
        raise CandidateInvariantViolation(
            "approval_fingerprint can only be attached when execution becomes pending"
        )

    strategy_id = _result_strategy_id(candidate, command)
    approval_fingerprint = _result_approval_fingerprint(candidate, command)
    terminal_reason = _result_terminal_reason(candidate, command)
    _validate_target_prerequisites(
        command.target_state,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        terminal_reason=terminal_reason,
    )

    result_candidate = replace(
        candidate,
        state=command.target_state,
        version=candidate.version + 1,
        updated_at=command.occurred_at,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
    )
    event = CandidateTransitionEvent(
        schema_version=CANDIDATE_EVENT_SCHEMA_VERSION,
        candidate_id=candidate.identity.candidate_id,
        prior_state=candidate.state,
        result_state=result_candidate.state,
        prior_version=candidate.version,
        result_version=result_candidate.version,
        idempotency_key=command.idempotency_key,
        input_fingerprint=command.input_fingerprint,
        evidence=command.evidence,
        occurred_at=command.occurred_at,
        actor=command.actor,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        originating_job_id=command.originating_job_id,
        originating_attempt=command.originating_attempt,
        occurrence_id=command.occurrence_id,
    )
    return TransitionResult(candidate=result_candidate, event=event)


def _result_strategy_id(
    candidate: Candidate, command: CandidateTransition
) -> str | None:
    if candidate.strategy_id is not None and command.strategy_id not in {
        None,
        candidate.strategy_id,
    }:
        raise CandidateInvariantViolation(
            "strategy_id is immutable once attached to a candidate"
        )
    return command.strategy_id or candidate.strategy_id


def _result_approval_fingerprint(
    candidate: Candidate, command: CandidateTransition
) -> str | None:
    if (
        candidate.approval_fingerprint is not None
        and command.approval_fingerprint
        not in {None, candidate.approval_fingerprint}
    ):
        raise CandidateInvariantViolation(
            "approval_fingerprint is immutable once attached to a candidate"
        )
    return command.approval_fingerprint or candidate.approval_fingerprint


def _result_terminal_reason(
    candidate: Candidate, command: CandidateTransition
):
    if command.target_state in CAPITAL_TERMINAL_STATES:
        if command.terminal_reason is None:
            raise CandidateInvariantViolation(
                f"{command.target_state.value} requires a terminal reason"
            )
        return command.terminal_reason
    if command.terminal_reason is not None:
        raise CandidateInvariantViolation(
            f"{command.target_state.value} cannot set a terminal reason"
        )
    if command.target_state is CandidateState.REVIEWED:
        return candidate.terminal_reason
    return None


def _validate_target_prerequisites(
    target: CandidateState,
    *,
    strategy_id: str | None,
    approval_fingerprint: str | None,
    terminal_reason: TerminalReason | None,
) -> None:
    if target is CandidateState.TRADE_ELIGIBLE and strategy_id is None:
        raise CandidateInvariantViolation(
            "trade_eligible requires an immutable strategy_id"
        )
    if target in {
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.SETTLED,
    }:
        if strategy_id is None:
            raise CandidateInvariantViolation(
                f"{target.value} requires an immutable strategy_id"
            )
        if approval_fingerprint is None:
            raise CandidateInvariantViolation(
                f"{target.value} requires an exact approval fingerprint"
            )
    if target in CAPITAL_TERMINAL_STATES and terminal_reason is None:
        raise CandidateInvariantViolation(
            f"{target.value} requires a terminal reason"
        )


assert set(ALLOWED_TRANSITIONS) == set(CandidateState)
