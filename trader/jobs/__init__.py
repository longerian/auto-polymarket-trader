"""Isolated V3 durable-job contracts.

``trader.jobs`` currently exposes exactly the V3-02A pure error
taxonomy (the typed ``ErrorClass``/``ErrorScope`` vocabularies and the
minimal frozen/slots ``ErrorClassification`` evidence pair) plus the
V3-02B1 immutable job snapshots: the exact ``JobStatus``/
``JobSubjectType`` vocabularies, the frozen/slots ``JobIdentity``, and
the frozen/slots ``DomainJob`` with its strict non-coercing
construction and per-status evidence-shape invariants. The package is
pure contracts only — no lifecycle transitions, claim/reclaim/fencing,
persistence, schema, adapter, runtime integration, or classifier yet
(V3-02B2/V3-02C+) — imports no V2 production module (operations,
storage, automation, CLI, execution), and is imported by no V2
production module. ``DomainJob`` is a data snapshot, not an
order-submission abstraction. Production authority remains V2 until
the V3-10 cutover.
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

__all__ = [
    "DomainJob",
    "ErrorClass",
    "ErrorClassification",
    "ErrorScope",
    "JobIdentity",
    "JobStatus",
    "JobSubjectType",
]
