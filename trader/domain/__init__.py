"""Deterministic V3 domain contracts.

The package is intentionally disconnected from the V2 CLI, storage, automation,
and execution paths until the corresponding V3 authority-switch phase.
"""

from trader.domain.candidate import (
    Candidate,
    CandidateIdentity,
    CandidateState,
    TerminalReason,
)
from trader.domain.candidate_actions import (
    CandidateRequiredAction,
    project_candidate_required_action,
)
from trader.domain.candidate_events import (
    CandidateTransition,
    CandidateTransitionEvent,
    EvidenceRef,
)
from trader.domain.transitions import (
    CandidateInvariantViolation,
    CandidateVersionConflict,
    InvalidCandidateTransition,
    TransitionResult,
    apply_candidate_transition,
)

__all__ = [
    "Candidate",
    "CandidateIdentity",
    "CandidateInvariantViolation",
    "CandidateRequiredAction",
    "CandidateState",
    "CandidateTransition",
    "CandidateTransitionEvent",
    "CandidateVersionConflict",
    "EvidenceRef",
    "InvalidCandidateTransition",
    "TerminalReason",
    "TransitionResult",
    "apply_candidate_transition",
    "project_candidate_required_action",
]
