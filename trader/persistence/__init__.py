"""Isolated V3 Candidate truth persistence (V3-01B).

This package is pre-cutover rehearsal infrastructure, not production
routing. It owns a completely isolated V3-only SQLite store:

- opened only through an explicit caller-supplied path — no default
  production path and no ``AUTO_POLYMARKET_DB_PATH`` fallback;
- marked by a dedicated ``PRAGMA application_id`` and its own
  ``v3_schema_migrations`` ledger, fully separate from
  ``trader/schema.sql``, ``trader/migrations.py``,
  ``CURRENT_SCHEMA_VERSION``, and the existing V2 ``Storage``;
- fail-closed in every mode against the live V2 ``data/trader.db``
  (including symlink aliases) and against V2-shaped, foreign,
  mixed-marker, malformed, or newer-schema files;
- reachable as a repository only through ``CandidateStore.repository()``:
  ``CandidateRepository`` is not part of the package public API, and its
  constructor itself fails closed — an arbitrary, unvalidated, V2,
  mixed, malformed, or foreign-key-disabled connection is rejected even
  if the private construction token is imported;
- permanently disconnected from the V2 CLI, automation, Storage, risk,
  approval, and execution composition roots. Production authority
  remains V2 until the V3-10 cutover.
"""

from trader.persistence.errors import (
    CandidateIdempotencyConflict,
    CandidateIdentityConflict,
    CandidateNotFound,
    ImportedCandidateTradeForbidden,
    LegacyExportConflict,
    PersistenceError,
    V3StoreIdentityError,
    V3StorePathError,
)
from trader.persistence.identity import derive_candidate_id
from trader.persistence.legacy_import import (
    LegacyCandidateExport,
    LegacyImportOutcome,
    legacy_record_json,
    legacy_semantic_fingerprint,
)
from trader.persistence.repository import (
    IMPORT_FORBIDDEN_TARGET_STATES,
    ORIGIN_LEGACY_IMPORT,
    ORIGIN_NATIVE,
)
from trader.persistence.schema import (
    V3_APPLICATION_ID,
    V3_LEDGER_TABLE,
    V3_SCHEMA_VERSION,
)
from trader.persistence.serialization import (
    transition_semantic_fingerprint,
)
from trader.persistence.store import CandidateStore

__all__ = [
    "IMPORT_FORBIDDEN_TARGET_STATES",
    "ORIGIN_LEGACY_IMPORT",
    "ORIGIN_NATIVE",
    "V3_APPLICATION_ID",
    "V3_LEDGER_TABLE",
    "V3_SCHEMA_VERSION",
    "CandidateIdempotencyConflict",
    "CandidateIdentityConflict",
    "CandidateNotFound",
    "CandidateStore",
    "ImportedCandidateTradeForbidden",
    "LegacyCandidateExport",
    "LegacyExportConflict",
    "LegacyImportOutcome",
    "PersistenceError",
    "V3StoreIdentityError",
    "V3StorePathError",
    "derive_candidate_id",
    "legacy_record_json",
    "legacy_semantic_fingerprint",
    "transition_semantic_fingerprint",
]
