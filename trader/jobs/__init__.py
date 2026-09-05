"""Isolated V3 durable-job contracts.

``trader.jobs`` currently exposes exactly the V3-02A pure error
taxonomy: the typed ``ErrorClass``/``ErrorScope`` vocabularies and the
minimal frozen/slots ``ErrorClassification`` evidence pair. The package
is pure contracts only — no DomainJob lifecycle, persistence, schema,
adapter, or classifier yet — imports no V2 production module
(operations, storage, automation, CLI, execution), and is imported by no
V2 production module. Production authority remains V2 until the V3-10
cutover; the pure DomainJob aggregate/lifecycle follows in V3-02B.
"""

from trader.jobs.errors import (
    ErrorClass,
    ErrorClassification,
    ErrorScope,
)

__all__ = [
    "ErrorClass",
    "ErrorClassification",
    "ErrorScope",
]
