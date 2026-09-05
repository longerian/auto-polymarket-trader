"""Isolated V2 compatibility read boundary for the V3 migration.

``trader.compat`` currently exposes exactly two public capabilities: the
pure ``parse_v2_candidate_export`` bytes-in/DTO-out parser for
content-addressed legacy V2 candidate exports (V3-01E1) and the frozen
comparison result contracts of V3-01E2b1 — the typed
``V2ComparisonStatus``/``V2ComparisonReason`` enums and the
``V2ComparisonEntry``/``V2ComparisonStatusCount``/``V2ComparisonResult``
records that the pending deterministic comparison engine (V3-01E2b2)
will emit. The package performs no path, file, database, environment,
config, artifact, or service access, imports no V2 production module
(operations, storage, automation, CLI), and is imported by no V2
production module; beyond its own modules and the candidate domain
types, its only trader imports are the exact pure
``trader.persistence.legacy_import`` and
``trader.persistence.serialization`` modules — never repository, store,
or database siblings. Production authority remains
V2 until the V3-10 cutover; the comparison engine and repository import
wiring for any classification stay pending.
"""

from trader.compat.v2_comparison import (
    V2ComparisonEntry,
    V2ComparisonReason,
    V2ComparisonResult,
    V2ComparisonStatus,
    V2ComparisonStatusCount,
)
from trader.compat.v2_export import (
    V2_CANDIDATE_EXPORT_SCHEMA,
    V2CandidateExport,
    V2CandidateObservation,
    parse_v2_candidate_export,
)

__all__ = [
    "V2_CANDIDATE_EXPORT_SCHEMA",
    "V2CandidateExport",
    "V2CandidateObservation",
    "V2ComparisonEntry",
    "V2ComparisonReason",
    "V2ComparisonResult",
    "V2ComparisonStatus",
    "V2ComparisonStatusCount",
    "parse_v2_candidate_export",
]
