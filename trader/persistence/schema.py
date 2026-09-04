"""Schema identity, DDL, and fail-closed validation for the V3 store.

The V3 candidate store is a dedicated SQLite file, physically and
semantically separate from the V2 ``trader.db``:

- it carries its own ``PRAGMA application_id`` (``0x56334331``, the
  big-endian ASCII marker ``"V3C1"``) so a V2 or foreign database can
  never be mistaken for a V3 store;
- it owns its own ``v3_schema_migrations`` ledger, fully separate from
  the V2 ``schema_migrations`` table, ``trader/schema.sql``,
  ``trader/migrations.py``, and ``CURRENT_SCHEMA_VERSION``.

Validation is fail-closed on open. A valid V3 ``application_id`` never
classifies a file by a generic table name alone: future V3 migrations
may add financial tables with familiar names, so unknown extra tables
are permitted and only the required candidate table shapes (table,
column, primary-key, unique-index, and foreign-key sets) plus the
ledger version are validated. Primary keys and foreign keys are checked
through PRAGMA introspection, never by matching DDL text. The one
table-name check that remains is the V2-specific ``schema_migrations``
ledger, which marks a mixed V2/V3 file.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from trader.domain.candidate import CandidateState
from trader.persistence.errors import V3StoreIdentityError
from trader.persistence.serialization import format_utc

#: Dedicated application id: big-endian ASCII "V3C1".
V3_APPLICATION_ID = 0x56334331

#: Current V3 candidate-store schema version. Bump only together with a
#: new ledger entry; a store whose ledger is newer than this is rejected.
V3_SCHEMA_VERSION = 1

V3_MIGRATION_V1 = (1, "candidate-store-v1")

#: The V3 store's own migration ledger table.
V3_LEDGER_TABLE = "v3_schema_migrations"

#: V2's migration ledger table — its presence inside a V3-marked file is
#: a mixed V2/V3 marker, not a generic table-name rule.
V2_LEDGER_TABLE = "schema_migrations"

#: Distinctively V2 tables used to describe a rejected V2-shaped file.
_V2_MARKER_TABLES = frozenset(
    {
        "schema_migrations",
        "markets",
        "strategies",
        "orders",
        "workflow_runs",
        "automation_runs",
    }
)

REQUIRED_TABLE_COLUMNS: dict[str, frozenset[str]] = {
    V3_LEDGER_TABLE: frozenset({"version", "name", "applied_at"}),
    "candidates": frozenset(
        {
            "candidate_id",
            "workflow_id",
            "candidate_key",
            "market_id",
            "event_id",
            "state",
            "terminal_reason_code",
            "terminal_reason_detail",
            "version",
            "strategy_id",
            "approval_fingerprint",
            "origin_kind",
            "created_at",
            "updated_at",
        }
    ),
    "candidate_events": frozenset(
        {
            "id",
            "schema_version",
            "candidate_id",
            "prior_state",
            "result_state",
            "prior_version",
            "result_version",
            "idempotency_key",
            "semantic_fingerprint",
            "input_fingerprint",
            "evidence_json",
            "occurred_at",
            "actor",
            "terminal_reason_code",
            "terminal_reason_detail",
            "strategy_id",
            "approval_fingerprint",
            "originating_job_id",
            "originating_attempt",
            "occurrence_id",
            "recorded_at",
        }
    ),
    "legacy_imports": frozenset(
        {
            "id",
            "source_ref",
            "source_hash",
            "status",
            "candidate_id",
            "snapshot_hash",
            "semantic_fingerprint",
            "record_json",
            "reason",
            "imported_at",
        }
    ),
    "legacy_import_quarantine": frozenset(
        {
            "id",
            "source_ref",
            "source_hash",
            "reason",
            "semantic_fingerprint",
            "record_json",
            "quarantined_at",
        }
    ),
}

#: Unique key shapes that the repository's concurrency and idempotency
#: guarantees rely on; validated on open so a mis-created store fails
#: closed instead of silently losing a uniqueness edge.
REQUIRED_UNIQUE_INDEXES: dict[str, tuple[tuple[str, ...], ...]] = {
    "candidates": (("workflow_id", "candidate_key"),),
    "candidate_events": (
        ("candidate_id", "idempotency_key"),
        ("candidate_id", "result_version"),
    ),
    "legacy_imports": (("source_ref",),),
}

#: Primary-key shapes that anchor row identity. A table rebuilt with the
#: exact columns and unique keys but without ``candidates.candidate_id``
#: identity (or log row ids) would silently permit duplicate truth, so
#: the exact single-column primary keys are validated on open.
REQUIRED_PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    V3_LEDGER_TABLE: ("version",),
    "candidates": ("candidate_id",),
    "candidate_events": ("id",),
    "legacy_imports": ("id",),
    "legacy_import_quarantine": ("id",),
}

#: Foreign-key edges the repository's integrity guarantees rely on:
#: appended events and import audit rows must reference an existing
#: candidate row. A table rebuilt with the exact columns and unique keys
#: but without these references could orphan authoritative lineage.
REQUIRED_FOREIGN_KEYS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "candidate_events": (("candidate_id", "candidates", "candidate_id"),),
    "legacy_imports": (("candidate_id", "candidates", "candidate_id"),),
}


def _state_values() -> str:
    return ", ".join(f"'{state.value}'" for state in CandidateState)


def _ddl_statements() -> tuple[str, ...]:
    states = _state_values()
    return (
        f"""
        CREATE TABLE {V3_LEDGER_TABLE} (
          version INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE candidates (
          candidate_id TEXT PRIMARY KEY,
          workflow_id TEXT NOT NULL,
          candidate_key TEXT NOT NULL,
          market_id TEXT NOT NULL,
          event_id TEXT,
          state TEXT NOT NULL CHECK (state IN ({states})),
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          version INTEGER NOT NULL CHECK (version >= 0),
          strategy_id TEXT,
          approval_fingerprint TEXT,
          origin_kind TEXT NOT NULL CHECK (
            origin_kind IN ('native', 'legacy_import')
          ),
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE (workflow_id, candidate_key)
        )
        """,
        "CREATE INDEX idx_candidates_market ON candidates(market_id)",
        f"""
        CREATE TABLE candidate_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (schema_version > 0),
          candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id),
          prior_state TEXT NOT NULL CHECK (prior_state IN ({states})),
          result_state TEXT NOT NULL CHECK (result_state IN ({states})),
          prior_version INTEGER NOT NULL CHECK (prior_version >= 0),
          result_version INTEGER NOT NULL,
          idempotency_key TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          input_fingerprint TEXT NOT NULL,
          evidence_json TEXT NOT NULL,
          occurred_at TEXT NOT NULL,
          actor TEXT NOT NULL,
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          strategy_id TEXT,
          approval_fingerprint TEXT,
          originating_job_id TEXT,
          originating_attempt INTEGER,
          occurrence_id TEXT,
          recorded_at TEXT NOT NULL,
          UNIQUE (candidate_id, idempotency_key),
          UNIQUE (candidate_id, result_version),
          CHECK (result_version = prior_version + 1)
        )
        """,
        """
        CREATE INDEX idx_candidate_events_candidate
        ON candidate_events(candidate_id, result_version)
        """,
        """
        CREATE TABLE legacy_imports (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL UNIQUE,
          source_hash TEXT NOT NULL,
          status TEXT NOT NULL CHECK (
            status IN ('linked', 'legacy_unresolved')
          ),
          candidate_id TEXT REFERENCES candidates(candidate_id),
          snapshot_hash TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          record_json TEXT NOT NULL,
          reason TEXT,
          imported_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX idx_legacy_imports_candidate
        ON legacy_imports(candidate_id)
        """,
        """
        CREATE TABLE legacy_import_quarantine (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL,
          source_hash TEXT NOT NULL,
          reason TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          record_json TEXT NOT NULL,
          quarantined_at TEXT NOT NULL
        )
        """,
    )


_DDL = _ddl_statements()


def initialize_store(conn: sqlite3.Connection) -> None:
    """Create the V3 store schema, ledger, and application marker."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _existing_tables(conn):
            # Another initializer won the race; validate what exists
            # instead of writing a second schema generation.
            conn.execute("ROLLBACK")
            validate_existing_store(conn)
            return
        conn.execute(f"PRAGMA application_id = {V3_APPLICATION_ID}")
        for statement in _DDL:
            conn.execute(statement)
        conn.execute(
            f"INSERT INTO {V3_LEDGER_TABLE}(version, name, applied_at) "
            "VALUES (?, ?, ?)",
            (*V3_MIGRATION_V1, format_utc(datetime.now(UTC))),
        )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def validate_existing_store(conn: sqlite3.Connection) -> None:
    """Fail closed unless the connection is a supported V3 store."""
    tables = _existing_tables(conn)
    app_id = _application_id(conn)
    if app_id != V3_APPLICATION_ID:
        if app_id == 0 and _V2_MARKER_TABLES & tables:
            raise V3StoreIdentityError(
                "refusing to open a V2-shaped trader.db as the isolated "
                "V3 candidate store; V3 persistence requires its own "
                "dedicated file",
                reason="v2_store",
            )
        raise V3StoreIdentityError(
            f"file has application_id {app_id} (expected "
            f"{V3_APPLICATION_ID:#x}); it is not the isolated V3 "
            "candidate store",
            reason="foreign_application_id",
        )
    if V2_LEDGER_TABLE in tables:
        raise V3StoreIdentityError(
            "V3-marked file also contains the V2 schema_migrations "
            "ledger; mixed V2/V3 stores are rejected",
            reason="mixed_marker",
        )
    _validate_table_shapes(conn, tables)
    _validate_primary_keys(conn)
    _validate_unique_indexes(conn)
    _validate_foreign_keys(conn)
    _validate_ledger(conn)


def _existing_tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def _application_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA application_id").fetchone()
    return int(row[0])


def _validate_table_shapes(
    conn: sqlite3.Connection, tables: set[str]
) -> None:
    for table, required_columns in REQUIRED_TABLE_COLUMNS.items():
        if table not in tables:
            raise V3StoreIdentityError(
                f"V3 store is missing required table {table!r}",
                reason="malformed_schema",
            )
        columns = {
            str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")
        }
        if columns != set(required_columns):
            raise V3StoreIdentityError(
                f"V3 table {table!r} does not have the required column "
                "shape for this schema version",
                reason="malformed_schema",
            )


def _validate_unique_indexes(conn: sqlite3.Connection) -> None:
    for table, required_indexes in REQUIRED_UNIQUE_INDEXES.items():
        present = _unique_index_columns(conn, table)
        for required in required_indexes:
            if required not in present:
                raise V3StoreIdentityError(
                    f"V3 table {table!r} lacks the required unique key "
                    f"{required}",
                    reason="malformed_schema",
                )


def _unique_index_columns(
    conn: sqlite3.Connection, table: str
) -> set[tuple[str, ...]]:
    indexes: set[tuple[str, ...]] = set()
    for row in conn.execute(f"PRAGMA index_list({table})").fetchall():
        if not row[2]:
            continue
        columns = tuple(
            str(item[2]) for item in conn.execute(f"PRAGMA index_info({row[1]})")
        )
        indexes.add(columns)
    return indexes


def _validate_primary_keys(conn: sqlite3.Connection) -> None:
    for table, required in REQUIRED_PRIMARY_KEYS.items():
        if _primary_key_columns(conn, table) != required:
            raise V3StoreIdentityError(
                f"V3 table {table!r} does not declare the required "
                f"PRIMARY KEY {required}",
                reason="malformed_schema",
            )


def _primary_key_columns(
    conn: sqlite3.Connection, table: str
) -> tuple[str, ...]:
    parts = sorted(
        (int(row[5]), str(row[1]))
        for row in conn.execute(f"PRAGMA table_info({table})")
        if int(row[5]) > 0
    )
    return tuple(name for _, name in parts)


def _validate_foreign_keys(conn: sqlite3.Connection) -> None:
    for table, required in REQUIRED_FOREIGN_KEYS.items():
        present = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in conn.execute(f"PRAGMA foreign_key_list({table})")
        }
        for edge in required:
            if edge not in present:
                raise V3StoreIdentityError(
                    f"V3 table {table!r} lacks the required foreign key "
                    f"{edge[0]!r} -> {edge[1]!r}.{edge[2]!r}",
                    reason="malformed_schema",
                )


def _validate_ledger(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        f"SELECT MIN(version), MAX(version), COUNT(*) FROM {V3_LEDGER_TABLE}"
    ).fetchone()
    if row is None or not row[2]:
        raise V3StoreIdentityError(
            "V3 store has no recorded schema migrations",
            reason="malformed_schema",
        )
    latest = int(row[1])
    if latest > V3_SCHEMA_VERSION:
        raise V3StoreIdentityError(
            f"newer V3 store schema {latest} is not supported by schema "
            f"version {V3_SCHEMA_VERSION}",
            reason="newer_schema",
        )
    if latest < V3_SCHEMA_VERSION:
        # With only migration v1 there is no older on-disk generation;
        # a partial ledger means the file was never initialized by this
        # code and is treated as malformed. Future migrations upgrade
        # older ledgers here, never by rejecting them as foreign.
        raise V3StoreIdentityError(
            f"V3 store ledger is at older schema {latest} with no "
            "registered migration path",
            reason="malformed_schema",
        )
