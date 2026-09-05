"""Candidate aggregate contracts for the isolated V3 domain model."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class CandidateState(StrEnum):
    DISCOVERED = "discovered"
    T24_RESEARCH_PENDING = "t24_research_pending"
    T24_RESEARCH_VALID = "t24_research_valid"
    T24_FINALIZED = "t24_finalized"
    T2_SCHEDULED = "t2_scheduled"
    T2_RESEARCH_PENDING = "t2_research_pending"
    T2_FINALIZED = "t2_finalized"
    NO_TRADE = "no_trade"
    TRADE_ELIGIBLE = "trade_eligible"
    EXECUTION_PENDING = "execution_pending"
    EXECUTED = "executed"
    REJECTED = "rejected"
    REMOTE_UNKNOWN = "remote_unknown"
    SETTLED = "settled"
    REVIEWED = "reviewed"


CAPITAL_TERMINAL_STATES = frozenset(
    {
        CandidateState.NO_TRADE,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
    }
)


@dataclass(frozen=True, slots=True)
class TerminalReason:
    """Typed, safe reason attached to a fail-closed capital outcome."""

    code: str
    detail: str | None = None

    def __post_init__(self) -> None:
        _require_text("terminal reason code", self.code)
        if self.detail is not None:
            _require_text("terminal reason detail", self.detail)


@dataclass(frozen=True, slots=True)
class CandidateIdentity:
    """Immutable aggregate identity and V2 lineage coordinates."""

    candidate_id: str
    workflow_id: str
    candidate_key: str
    market_id: str
    event_id: str | None = None

    def __post_init__(self) -> None:
        _require_text("candidate_id", self.candidate_id)
        _require_text("workflow_id", self.workflow_id)
        _require_text("candidate_key", self.candidate_key)
        _require_text("market_id", self.market_id)
        if self.event_id is not None:
            _require_text("event_id", self.event_id)

    @property
    def legacy_key(self) -> tuple[str, str]:
        return (self.workflow_id, self.candidate_key)


@dataclass(frozen=True, slots=True)
class Candidate:
    """Current snapshot of one candidate-scoped aggregate."""

    identity: CandidateIdentity
    state: CandidateState
    version: int
    created_at: datetime
    updated_at: datetime
    terminal_reason: TerminalReason | None = None
    strategy_id: str | None = None
    approval_fingerprint: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.identity, CandidateIdentity):
            raise ValueError("identity must be a CandidateIdentity")
        validate_candidate_snapshot(
            state=self.state,
            version=self.version,
            created_at=self.created_at,
            updated_at=self.updated_at,
            terminal_reason=self.terminal_reason,
            strategy_id=self.strategy_id,
            approval_fingerprint=self.approval_fingerprint,
        )

    @classmethod
    def discovered(
        cls, identity: CandidateIdentity, *, occurred_at: datetime
    ) -> "Candidate":
        _require_utc("occurred_at", occurred_at)
        return cls(
            identity=identity,
            state=CandidateState.DISCOVERED,
            version=0,
            created_at=occurred_at,
            updated_at=occurred_at,
        )


def validate_candidate_snapshot(
    *,
    state: CandidateState,
    version: int,
    created_at: datetime,
    updated_at: datetime,
    terminal_reason: TerminalReason | None,
    strategy_id: str | None,
    approval_fingerprint: str | None,
) -> None:
    """Validate the snapshot fields one :class:`Candidate` may carry.

    The single source of truth for the snapshot's field and cross-field
    invariants: ``Candidate.__post_init__`` delegates here, and the pure
    legacy state proof (``legacy_state_problem`` in
    ``trader.persistence.legacy_import``) reuses the exact same rules to
    decide whether a legacy export proves a state snapshot — without
    constructing a ``Candidate`` or any other aggregate, so the proof
    and the constructor can never diverge. Raises ``ValueError`` on the
    first violated invariant; constructs nothing and mutates nothing.
    """

    if not isinstance(state, CandidateState):
        raise ValueError("state must be a CandidateState")
    if version < 0:
        raise ValueError("candidate version must be non-negative")
    _require_utc("created_at", created_at)
    _require_utc("updated_at", updated_at)
    if updated_at < created_at:
        raise ValueError("updated_at cannot precede created_at")
    if strategy_id is not None:
        _require_text("strategy_id", strategy_id)
    if terminal_reason is not None and not isinstance(
        terminal_reason, TerminalReason
    ):
        raise ValueError("terminal_reason must be a TerminalReason")
    if approval_fingerprint is not None:
        _require_fingerprint("approval_fingerprint", approval_fingerprint)
        if state not in {
            CandidateState.EXECUTION_PENDING,
            CandidateState.EXECUTED,
            CandidateState.REJECTED,
            CandidateState.REMOTE_UNKNOWN,
            CandidateState.SETTLED,
            CandidateState.REVIEWED,
        }:
            raise ValueError(f"{state.value} cannot carry approval_fingerprint")
        if strategy_id is None:
            raise ValueError("approval_fingerprint requires strategy_id")
    if state in CAPITAL_TERMINAL_STATES:
        if terminal_reason is None:
            raise ValueError(f"{state.value} requires a terminal reason")
    elif state is not CandidateState.REVIEWED:
        if terminal_reason is not None:
            raise ValueError(f"{state.value} cannot carry a terminal reason")
    if state in {
        CandidateState.TRADE_ELIGIBLE,
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
        CandidateState.SETTLED,
    } and strategy_id is None:
        raise ValueError(f"{state.value} requires strategy_id")
    if state in {
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
        CandidateState.SETTLED,
    } and approval_fingerprint is None:
        raise ValueError(f"{state.value} requires approval_fingerprint")


def _require_text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def _require_utc(name: str, value: datetime) -> None:
    offset = value.utcoffset() if value.tzinfo is not None else None
    if offset != timedelta(0):
        raise ValueError(f"{name} must be a UTC-aware datetime")


def _require_fingerprint(name: str, value: str) -> None:
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
