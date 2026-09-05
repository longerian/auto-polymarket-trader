"""Isolated V2 compatibility read boundary for the V3 migration (V3-01E1).

``trader.compat`` currently exposes exactly one public capability: the
pure ``parse_v2_candidate_export`` bytes-in/DTO-out parser for
content-addressed legacy V2 candidate exports. The package performs no
path, file, database, environment, config, artifact, or service access,
imports no V2 production module (operations, storage, automation, CLI),
and is imported by no V2 production module; beyond its own module and
the candidate domain types, its only trader imports are the exact pure
``trader.persistence.legacy_import`` and
``trader.persistence.serialization`` modules — never repository, store,
or database siblings. Production authority remains
V2 until the V3-10 cutover; the deterministic comparison that consumes
the parsed observations (V3-01E2) stays pending.
"""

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
    "parse_v2_candidate_export",
]
