"""Isolated V3 durable-job contracts.

``trader.jobs`` currently exposes exactly the V3-02A pure error
taxonomy (the typed ``ErrorClass``/``ErrorScope`` vocabularies and the
minimal frozen/slots ``ErrorClassification`` evidence pair), the V3-02B1
immutable job snapshots (the exact ``JobStatus``/``JobSubjectType``
vocabularies, the frozen/slots ``JobIdentity``, and the frozen/slots
``DomainJob`` with its strict non-coercing construction and per-status
evidence-shape invariants), and the V3-02B2 pure lifecycle transition
kernel: the exact ``JobTransitionKind`` vocabulary, the frozen/slots
``JobTransition`` command and ``JobTransitionResult`` evidence record,
the one pure ``apply_job_transition(job, command)`` function over the
closed transition table, and the typed secret-safe
``StaleAttemptRejection``/``IllegalEdgeRejection``/
``TransitionInvariantRejection`` domain rejections. The kernel is
deterministic, side-effect-free, and clock-free; it performs no
persistence, replay/deduplication, transaction, compare-and-swap,
claim/reclaim, or fencing (V3-02C+). The package imports no V2
production module (operations, storage, automation, CLI, execution)
and is imported by no V2 production module. ``DomainJob`` is a data
snapshot, not an order-submission abstraction. Production authority
remains V2 until the V3-10 cutover.
"""

from trader.jobs.errors import (
    ErrorClass,
    ErrorClassification,
    ErrorScope,
)
from trader.jobs.job import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.jobs.job_transitions import (
    IllegalEdgeRejection,
    JobTransition,
    JobTransitionKind,
    JobTransitionRejection,
    JobTransitionResult,
    StaleAttemptRejection,
    TransitionInvariantRejection,
    apply_job_transition,
)

__all__ = [
    "DomainJob",
    "ErrorClass",
    "ErrorClassification",
    "ErrorScope",
    "IllegalEdgeRejection",
    "JobIdentity",
    "JobStatus",
    "JobSubjectType",
    "JobTransition",
    "JobTransitionKind",
    "JobTransitionRejection",
    "JobTransitionResult",
    "StaleAttemptRejection",
    "TransitionInvariantRejection",
    "apply_job_transition",
]
