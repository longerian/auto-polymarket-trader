"""Immutable commands and events for V3 candidate transitions."""

from dataclasses import dataclass
from datetime import datetime

from trader.domain.candidate import (
    CAPITAL_TERMINAL_STATES,
    CandidateState,
    TerminalReason,
    _require_fingerprint,
    _require_text,
    _require_utc,
)

CANDIDATE_EVENT_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """Content-addressed evidence consumed by a transition."""

    ref: str
    sha256: str

    def __post_init__(self) -> None:
        _require_text("evidence ref", self.ref)
        _require_fingerprint("evidence sha256", self.sha256)


@dataclass(frozen=True, slots=True)
class CandidateTransition:
    """Requested state change before aggregate validation."""

    target_state: CandidateState
    expected_version: int
    idempotency_key: str
    input_fingerprint: str
    evidence: tuple[EvidenceRef, ...]
    occurred_at: datetime
    actor: str
    terminal_reason: TerminalReason | None = None
    strategy_id: str | None = None
    approval_fingerprint: str | None = None
    originating_job_id: str | None = None
    originating_attempt: int | None = None
    occurrence_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.target_state, CandidateState):
            raise ValueError("target_state must be a CandidateState")
        if self.expected_version < 0:
            raise ValueError("expected_version must be non-negative")
        _require_text("idempotency_key", self.idempotency_key)
        _require_fingerprint("input_fingerprint", self.input_fingerprint)
        if not isinstance(self.evidence, tuple) or not self.evidence:
            raise ValueError("candidate transition requires immutable evidence")
        if not all(isinstance(item, EvidenceRef) for item in self.evidence):
            raise ValueError("candidate transition evidence must contain EvidenceRef")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("actor", self.actor)
        if self.strategy_id is not None:
            _require_text("strategy_id", self.strategy_id)
        if self.approval_fingerprint is not None:
            _require_fingerprint(
                "approval_fingerprint", self.approval_fingerprint
            )
        if self.originating_job_id is not None:
            _require_text("originating_job_id", self.originating_job_id)
        if self.originating_attempt is not None and self.originating_attempt < 1:
            raise ValueError("originating_attempt must be positive")
        if self.occurrence_id is not None:
            _require_text("occurrence_id", self.occurrence_id)
        if self.terminal_reason is not None and not isinstance(
            self.terminal_reason, TerminalReason
        ):
            raise ValueError("terminal_reason must be a TerminalReason")


@dataclass(frozen=True, slots=True)
class CandidateTransitionEvent:
    """Authoritative event produced after a valid transition."""

    schema_version: int
    candidate_id: str
    prior_state: CandidateState
    result_state: CandidateState
    prior_version: int
    result_version: int
    idempotency_key: str
    input_fingerprint: str
    evidence: tuple[EvidenceRef, ...]
    occurred_at: datetime
    actor: str
    terminal_reason: TerminalReason | None
    strategy_id: str | None
    approval_fingerprint: str | None
    originating_job_id: str | None
    originating_attempt: int | None
    occurrence_id: str | None

    def __post_init__(self) -> None:
        if self.schema_version != CANDIDATE_EVENT_SCHEMA_VERSION:
            raise ValueError("unsupported candidate event schema version")
        _require_text("candidate_id", self.candidate_id)
        if not isinstance(self.prior_state, CandidateState) or not isinstance(
            self.result_state, CandidateState
        ):
            raise ValueError("event states must be CandidateState values")
        if self.prior_state is self.result_state:
            raise ValueError("candidate event must change state")
        if self.prior_version < 0 or self.result_version != self.prior_version + 1:
            raise ValueError("candidate event versions must advance by one")
        _require_text("idempotency_key", self.idempotency_key)
        _require_fingerprint("input_fingerprint", self.input_fingerprint)
        if not isinstance(self.evidence, tuple) or not self.evidence:
            raise ValueError("candidate event requires immutable evidence")
        if not all(isinstance(item, EvidenceRef) for item in self.evidence):
            raise ValueError("candidate event evidence must contain EvidenceRef")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("actor", self.actor)
        if self.strategy_id is not None:
            _require_text("strategy_id", self.strategy_id)
        if self.approval_fingerprint is not None:
            _require_fingerprint(
                "approval_fingerprint", self.approval_fingerprint
            )
        if self.originating_job_id is not None:
            _require_text("originating_job_id", self.originating_job_id)
        if self.originating_attempt is not None and self.originating_attempt < 1:
            raise ValueError("originating_attempt must be positive")
        if self.occurrence_id is not None:
            _require_text("occurrence_id", self.occurrence_id)
        if self.terminal_reason is not None and not isinstance(
            self.terminal_reason, TerminalReason
        ):
            raise ValueError("terminal_reason must be a TerminalReason")
        if self.result_state in CAPITAL_TERMINAL_STATES:
            if self.terminal_reason is None:
                raise ValueError(
                    f"{self.result_state.value} event requires a terminal reason"
                )
        elif self.result_state is not CandidateState.REVIEWED:
            if self.terminal_reason is not None:
                raise ValueError(
                    f"{self.result_state.value} event cannot carry a terminal reason"
                )
