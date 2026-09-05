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
from trader.domain.occurrence_projection import (
    CandidateActionCount,
    CandidateStateCount,
    OccurrenceCandidateView,
    WorkflowOccurrenceProjection,
    project_workflow_occurrence,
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
    "CandidateActionCount",
    "CandidateIdentity",
    "CandidateInvariantViolation",
    "CandidateRequiredAction",
    "CandidateState",
    "CandidateStateCount",
    "CandidateTransition",
    "CandidateTransitionEvent",
    "CandidateVersionConflict",
    "EvidenceRef",
    "InvalidCandidateTransition",
    "OccurrenceCandidateView",
    "TerminalReason",
    "TransitionResult",
    "WorkflowOccurrenceProjection",
    "apply_candidate_transition",
    "project_candidate_required_action",
    "project_workflow_occurrence",
]
