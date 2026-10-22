"""Schema generation 14 evidence for the V3-04V3d3a child-job binding.

The pre-v14 store fixtures are frozen test-owned SQL:
``tests/fixtures/v3_schema_v13.sql`` is assembled from the existing
frozen ``tests/fixtures/v3_schema_v12.sql`` bytes (rendered from
``trader/persistence/schema.py`` at the v12 plan commit ``3a9b288``)
followed by the four v13 reconciliation statements copied verbatim
from the base ``schema.py`` at ``c69efc3``; a git diff over
``3a9b288..c69efc3`` proves those four statements are the only DDL
change since the v12 render, so the assembled bytes equal the last
v13 binary's render under that verified invariant; Codex independently
verified at implementation review R2 that the exact 30 DDL statements
of ``_ddl_statements()`` at ``c69efc3`` equal the static fixture
statement-for-statement. The fixtures are
copied, never derived: the builders below never consult the current
cumulative initializer, ``_ddl_statements``, the per-generation DDL
helpers, or any v14 statement set, and never initialize v14 and
drop/delete v14 state.

Migration acceptance follows the frozen plan: fresh v14 initialize and
exact-current no-op reopen with the exact 42-column table shape
(binding-id primary key; the four unique keys — per-occurrence unit,
child job, per-occurrence unit ordinal, and the globally derived spec
identity; the one occurrence lookup index; the three foreign keys to
the occurrence registration, the exact sequence-4 checkpoint row, and
the child ``jobs`` projection; and every CHECK fence); the genuine
frozen v13 -> v14 upgrade preserving representative candidate, job,
sidecar occurrence, and checkpoint rows byte-for-byte; a genuine v12
store walking the registered v13 and v14 generations sequentially;
injected migration failure rolling back the table and the ledger row
together; concurrent exact-v13 opens producing one exact v14
generation; a v13 ledger plus a v14-owned table, malformed/gapped/
duplicated/unknown history, a future v15 ledger, partial v14 shapes
(wrong column set, wrong primary key, missing unique keys, missing
lookup index, missing foreign keys), and a mixed V2/V3 marker all
failing closed unchanged; an older-binary v13 view rejecting a v14
store; and the direct write-path constraint matrix — every unique-key
collision, every foreign-key orphan, and every CHECK fence (exact
schema/contract versions, sequence 4 with 'spawn'/'completed', bounded
1..64 ordinals and batch counts, a nonnull nonempty exact-text binding
id — SQLite otherwise permits NULL in a TEXT primary key — nonempty
identity/reference/handle text, strict lowercase SHA-256 digests,
nonempty BLOB payload bytes,
positive max attempts) rejected, with the boundary values accepted.

The SQL-inserted binding rows are shape-test fixtures only: no writer,
reader, or repository seam exists in this generation, the referenced
``jobs`` rows are generic scheduled test jobs — never a projected
child identity or a registered child job — and nothing here claims a
digest, canonical encoding, genuine source, or batch semantics SQL
cannot prove. Everything runs under ``tmp_path`` only; no test reads
or writes the live data directory.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.persistence.schema as schema_module
from trader.domain.candidate import CandidateState
from trader.jobs import JobStatus
from trader.persistence import CandidateStore, V3StoreIdentityError
from trader.persistence.schema import V3_SCHEMA_VERSION
from trader.persistence.serialization import format_utc

NOW = datetime(2026, 10, 13, 9, 0, tzinfo=UTC)
JOB_SHA = "a" * 64

FULL_LEDGER = [
    (1, "candidate-store-v1"),
    (2, "job-store-v1"),
    (3, "job-transition-events-v1"),
    (4, "job-lease-renewal-v1"),
    (5, "job-expired-lease-reclaim-v1"),
    (6, "job-deadline-due-selection-v1"),
    (7, "agent-acceptance-receipts-v1"),
    (8, "agent-artifact-publications-v1"),
    (9, "daily-review-sidecar-checkpoints-v1"),
    (10, "daily-review-sidecar-prepare-manifests-v1"),
    (11, "daily-review-sidecar-spawn-attempt-requests-v1"),
    (12, "daily-review-sidecar-spawn-provider-outcomes-v1"),
    (13, "daily-review-sidecar-spawn-provider-reconciliations-v1"),
    (14, "daily-review-sidecar-child-job-bindings-v1"),
    (15, "daily-review-sidecar-prepare-task-binding-evidence-v1"),
]
V13_LEDGER = FULL_LEDGER[:13]
V12_LEDGER = FULL_LEDGER[:12]

#: The frozen v13 schema fixture: test-owned immutable SQL assembled
#: from the frozen v12 render (commit 3a9b288) plus the four v13
#: statements copied verbatim from the base ``schema.py`` at c69efc3
#: (``V3_SCHEMA_VERSION = 13``, the last v13 binary); the
#: ``3a9b288..c69efc3`` git diff proves no other DDL changed in
#: between. Copied, never derived.
_V13_SCHEMA_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "v3_schema_v13.sql"
)
_V12_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v12.sql"
_V3_APPLICATION_ID = 0x56334331

BINDING_TABLE = "daily_review_sidecar_child_job_bindings"

BINDING_COLUMNS = frozenset(
    {
        "binding_id",
        "binding_schema_version",
        "occurrence_id",
        "source_checkpoint_id",
        "source_checkpoint_sequence",
        "source_checkpoint_phase",
        "source_checkpoint_kind",
        "source_checkpoint_fingerprint",
        "child_job_id",
        "parent_job_id",
        "parent_job_fingerprint",
        "descriptor_contract_version",
        "descriptor_id",
        "descriptor_fingerprint",
        "inventory_contract_version",
        "inventory_id",
        "inventory_fingerprint",
        "spec_contract_version",
        "spec_id",
        "spec_fingerprint",
        "unit_id",
        "unit_ordinal",
        "unit_fingerprint",
        "proof_id",
        "proof_fingerprint",
        "accepted_external_handle",
        "batch_unit_count",
        "source_payload",
        "source_payload_sha256",
        "envelope_payload",
        "envelope_fingerprint",
        "child_job_snapshot",
        "child_job_fingerprint",
        "child_created_at",
        "child_scheduled_at",
        "child_deadline_at",
        "child_max_attempts",
        "child_input_ref",
        "child_input_hash",
        "child_input_payload",
        "child_input_payload_sha256",
        "registered_at",
    }
)


def _frozen_ddl_statements(fixture: Path) -> tuple[str, ...]:
    text = fixture.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _insert_representative_rows(conn: sqlite3.Connection) -> None:
    """One representative candidate, parent and bound generic jobs,
    sidecar occurrence, and sequence-4 SPAWN COMPLETED checkpoint row.

    The ``jobs`` rows are generic scheduled test jobs (a T-2 research
    subject), never a projected child identity; the checkpoint is a
    shape-valid sequence-4 row, never claimed to be a genuine minted
    completion. They exist so preservation and constraint evidence has
    real rows to protect and real foreign-key parents to reference.
    """

    conn.execute(
        """
        INSERT INTO candidates (
          candidate_id, workflow_id, candidate_key, market_id, event_id,
          state, terminal_reason_code, terminal_reason_detail, version,
          strategy_id, approval_fingerprint, origin_kind, created_at,
          updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "cand-m001",
            "workflow-1",
            "m001",
            "market-m001",
            "event-1",
            CandidateState.T24_RESEARCH_PENDING.value,
            None,
            None,
            1,
            None,
            None,
            "native",
            format_utc(NOW),
            format_utc(NOW + timedelta(minutes=1)),
        ),
    )
    for suffix in ("parent-1", "bound-1", "bound-2", "bound-3", "bound-4"):
        conn.execute(
            """
            INSERT INTO jobs (
              job_id, job_type, subject_type, subject_id, idempotency_key,
              status, scheduled_at, deadline_at, attempt_count, max_attempts,
              lease_owner, claim_token, lease_until, input_ref, input_hash,
              output_ref, output_hash, error_class, error_scope, runtime_ref,
              created_at, started_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?, ?)
            """,
            (
                f"job-{suffix}",
                "t2.research",
                "candidate",
                f"candidate-job-{suffix}",
                f"idem-job-{suffix}",
                JobStatus.SCHEDULED.value,
                format_utc(NOW + timedelta(minutes=10)),
                format_utc(NOW + timedelta(hours=3)),
                0,
                3,
                None,
                None,
                None,
                "runs/run-1/inputs.json",
                JOB_SHA,
                None,
                None,
                None,
                None,
                None,
                format_utc(NOW),
                None,
                None,
            ),
        )
    conn.execute(
        """
        INSERT INTO daily_review_sidecar_occurrences (
          occurrence_id, occurrence_schema_version, parent_job_id,
          parent_job_fingerprint, registered_at
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            "occ-dr-1",
            1,
            "job-parent-1",
            JOB_SHA,
            format_utc(NOW),
        ),
    )
    conn.execute(
        """
        INSERT INTO daily_review_sidecar_checkpoints (
          checkpoint_id, occurrence_id, checkpoint_schema_version, sequence,
          phase, kind, idempotency_key, operation_key, semantic_fingerprint,
          authorized_attempt_count, occurred_at, recorded_at,
          predecessor_checkpoint_id, predecessor_fingerprint, evidence_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "ckpt-4",
            "occ-dr-1",
            1,
            4,
            "spawn",
            "completed",
            "idem-ckpt-4",
            "op-spawn-completed",
            "b" * 64,
            1,
            format_utc(NOW + timedelta(minutes=2)),
            format_utc(NOW + timedelta(minutes=2)),
            "ckpt-3",
            "c" * 64,
            "{}",
        ),
    )


def _build_frozen_store(path: Path, fixture: Path, ledger) -> Path:
    """Create a genuine synthetic older store directly.

    The file is built the way the older binary left it: the frozen
    baseline schema statements and the exact ledger rows applied over
    one raw connection — never through the current cumulative
    initializer or DDL helpers, and never by deleting or dropping v14
    state — with representative rows across the candidate, job, and
    sidecar families.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"PRAGMA application_id = {_V3_APPLICATION_ID}")
        for statement in _frozen_ddl_statements(fixture):
            conn.execute(statement)
        for version, name in ledger:
            conn.execute(
                "INSERT INTO v3_schema_migrations(version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (version, name, format_utc(NOW)),
            )
        _insert_representative_rows(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return path


def _build_v13_store(path: Path) -> Path:
    return _build_frozen_store(path, _V13_SCHEMA_FIXTURE, V13_LEDGER)


def _build_v12_store(path: Path) -> Path:
    return _build_frozen_store(path, _V12_SCHEMA_FIXTURE, V12_LEDGER)


def _ledger(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT version, name FROM v3_schema_migrations ORDER BY version"
            )
        ]
    finally:
        conn.close()


def _ledger_with_timestamps(path: Path):
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT version, name, applied_at FROM "
                "v3_schema_migrations ORDER BY version"
            )
        ]
    finally:
        conn.close()


def _table_names(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()


def _dump_tables(path: Path, tables: list[str]) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        return {
            table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
            for table in tables
        }
    finally:
        conn.close()


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


REPRESENTATIVE_TABLES = [
    "candidates",
    "jobs",
    "daily_review_sidecar_occurrences",
    "daily_review_sidecar_checkpoints",
]


# -- fresh v14 shape ------------------------------------------------------------


def test_fresh_v14_initialization_and_exact_reopen(tmp_path):
    path = tmp_path / "fresh-v14.db"
    with CandidateStore.open(path) as store:
        assert V3_SCHEMA_VERSION == 15
        conn = store.conn
        assert {
            str(row[1])
            for row in conn.execute(f"PRAGMA table_info({BINDING_TABLE})")
        } == BINDING_COLUMNS
        assert [
            str(row[1])
            for row in conn.execute(f"PRAGMA table_info({BINDING_TABLE})")
            if int(row[5]) > 0
        ] == ["binding_id"]
        unique = {
            tuple(
                str(item[2])
                for item in conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in conn.execute(f"PRAGMA index_list({BINDING_TABLE})")
            if row[2] and not (len(row) > 4 and row[4])
        }
        # The binding-id primary key's implicit index plus exactly the
        # four declared unique edges: per-occurrence unit and ordinal,
        # the one-child-job edge, and the global spec identity.
        assert unique == {
            ("binding_id",),
            ("occurrence_id", "unit_id"),
            ("child_job_id",),
            ("occurrence_id", "unit_ordinal"),
            ("spec_id",),
        }
        lookup = {
            tuple(
                str(item[2])
                for item in conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in conn.execute(f"PRAGMA index_list({BINDING_TABLE})")
            if not row[2]
        }
        assert ("occurrence_id",) in lookup
        foreign_keys = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in conn.execute(f"PRAGMA foreign_key_list({BINDING_TABLE})")
        }
        assert (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ) in foreign_keys
        assert (
            "source_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ) in foreign_keys
        assert ("child_job_id", "jobs", "job_id") in foreign_keys
        # Exactly the three declared reference edges, never a second
        # edge for the redundant parent lineage columns.
        assert len(foreign_keys) == 3
        assert _ledger(path) == FULL_LEDGER

    first = _ledger_with_timestamps(path)
    with CandidateStore.open(path):
        assert _ledger_with_timestamps(path) == first
    # Idempotent reopen changed nothing.


# -- the genuine v13 -> v14 migration -------------------------------------------


def test_exact_v13_store_upgrades_to_v14_preserving_every_row(tmp_path):
    path = _build_v13_store(tmp_path / "migrate-v13.db")
    assert BINDING_TABLE not in _table_names(path)
    assert _ledger(path) == V13_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert BINDING_TABLE in _table_names(path)
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        assert store.job_repository().get("job-parent-1") is not None
        # The new table starts empty: no pre-migration row was given a
        # fabricated binding.
        assert (
            store.conn.execute(f"SELECT COUNT(*) FROM {BINDING_TABLE}").fetchone()[0]
            == 0
        )

    # An exact v14 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_exact_v12_store_walks_v13_and_v14_sequentially(tmp_path):
    path = _build_v12_store(tmp_path / "migrate-v12.db")
    assert _ledger(path) == V12_LEDGER
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert (
            "daily_review_sidecar_spawn_provider_reconciliations"
            in _table_names(path)
        )
        assert BINDING_TABLE in _table_names(path)
        assert store.job_repository().get("job-parent-1") is not None


def test_v13_to_v14_migration_rolls_back_table_and_ledger_together(tmp_path):
    path = _build_v13_store(tmp_path / "rollback-v13.db")

    original = schema_module.format_utc

    def injected(moment):
        raise RuntimeError("injected migration failure")

    schema_module.format_utc = injected
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        with pytest.raises(RuntimeError, match="injected"):
            schema_module.upgrade_store(conn)
    finally:
        schema_module.format_utc = original
        conn.close()

    assert BINDING_TABLE not in _table_names(path)
    assert _ledger(path) == V13_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_concurrent_exact_v13_opens_leave_one_exact_v14_generation(
    tmp_path, monkeypatch
):
    path = _build_v13_store(tmp_path / "race-v13.db")

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-parent-1") is not None
        finally:
            state["injecting"] = False
        return list(schema_module.V3_LEDGER_HISTORY[:13])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-parent-1") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 14"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0]
            == 15
        )
    finally:
        conn.close()

    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


# -- ambiguous and future shapes fail closed -------------------------------------


def test_partial_v14_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v13 ledger already carrying the v14-owned table is an ambiguous
    # partial future generation: rejected before any write.
    path = _build_v13_store(tmp_path / "partial-v14.db")
    _mutate(path, f"CREATE TABLE {BINDING_TABLE} (x TEXT PRIMARY KEY)")
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == V13_LEDGER


def test_v14_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 14",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'daily-review-sidecar-child-job-bindings-v1' "
            "WHERE version = 13",
            "malformed_schema",
        ),
        "newer": (
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (16, 'future', '2027-01-01T00:00:00Z')",
            "newer_schema",
        ),
    }
    for label, (statement, reason) in cases.items():
        path = tmp_path / f"ledger-{label}.db"
        with CandidateStore.open(path):
            pass
        _mutate(path, statement)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == reason, label
        assert _ledger(path) != FULL_LEDGER, label


def test_wrong_v14_table_shapes_fail_closed(tmp_path):
    shapes = {
        "wrong-column": (
            f"CREATE TABLE {BINDING_TABLE} ("
            "binding_id TEXT PRIMARY KEY, extra TEXT)",
        ),
        "wrong-pk": (
            f"CREATE TABLE {BINDING_TABLE} ("
            "binding_id TEXT, occurrence_id TEXT)",
        ),
        "missing-unique": (
            f"CREATE TABLE {BINDING_TABLE} ("
            + ", ".join(f"{column} TEXT" for column in sorted(BINDING_COLUMNS))
            + ", PRIMARY KEY (binding_id))",
        ),
    }
    for label, (create,) in shapes.items():
        path = tmp_path / f"shape-{label}.db"
        with CandidateStore.open(path):
            pass
        _mutate(
            path,
            f"DROP TABLE {BINDING_TABLE}",
            "DELETE FROM v3_schema_migrations WHERE version = 14",
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (14, 'daily-review-sidecar-child-job-bindings-v1', "
            "'2026-10-13T00:00:00Z')",
            create,
        )
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema", label

    # A rebuilt table with every column and the four unique keys but
    # without the required foreign-key edges fails.
    path = tmp_path / "shape-fk.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        f"DROP TABLE {BINDING_TABLE}",
        f"CREATE TABLE {BINDING_TABLE} ("
        + ", ".join(f"{column} TEXT" for column in sorted(BINDING_COLUMNS))
        + ", PRIMARY KEY (binding_id), UNIQUE (occurrence_id, unit_id), "
        "UNIQUE (child_job_id), UNIQUE (occurrence_id, unit_ordinal), "
        "UNIQUE (spec_id))",
        f"CREATE INDEX idx_bindings_occurrence ON {BINDING_TABLE}"
        "(occurrence_id)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # A rebuilt table with the foreign keys and unique keys but without
    # the required occurrence lookup index fails.
    path = tmp_path / "shape-lookup.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        f"DROP TABLE {BINDING_TABLE}",
        f"CREATE TABLE {BINDING_TABLE} ("
        "binding_id TEXT PRIMARY KEY, "
        "binding_schema_version INTEGER, "
        "occurrence_id TEXT NOT NULL REFERENCES "
        "daily_review_sidecar_occurrences(occurrence_id), "
        "source_checkpoint_id TEXT NOT NULL REFERENCES "
        "daily_review_sidecar_checkpoints(checkpoint_id), "
        "source_checkpoint_sequence INTEGER, "
        "source_checkpoint_phase TEXT, source_checkpoint_kind TEXT, "
        "source_checkpoint_fingerprint TEXT, "
        "child_job_id TEXT NOT NULL REFERENCES jobs(job_id), "
        "parent_job_id TEXT, parent_job_fingerprint TEXT, "
        "descriptor_contract_version INTEGER, descriptor_id TEXT, "
        "descriptor_fingerprint TEXT, inventory_contract_version INTEGER, "
        "inventory_id TEXT, inventory_fingerprint TEXT, "
        "spec_contract_version INTEGER, spec_id TEXT, "
        "spec_fingerprint TEXT, unit_id TEXT, unit_ordinal INTEGER, "
        "unit_fingerprint TEXT, proof_id TEXT, proof_fingerprint TEXT, "
        "accepted_external_handle TEXT, batch_unit_count INTEGER, "
        "source_payload BLOB, source_payload_sha256 TEXT, "
        "envelope_payload BLOB, envelope_fingerprint TEXT, "
        "child_job_snapshot BLOB, child_job_fingerprint TEXT, "
        "child_created_at TEXT, child_scheduled_at TEXT, "
        "child_deadline_at TEXT, child_max_attempts INTEGER, "
        "child_input_ref TEXT, child_input_hash TEXT, "
        "child_input_payload BLOB, child_input_payload_sha256 TEXT, "
        "registered_at TEXT, "
        "UNIQUE (occurrence_id, unit_id), UNIQUE (child_job_id), "
        "UNIQUE (occurrence_id, unit_ordinal), UNIQUE (spec_id))",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_mixed_v2_v3_marker_fails_closed(tmp_path):
    mixed = tmp_path / "mixed.db"
    with CandidateStore.open(mixed):
        pass
    _mutate(
        mixed,
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(mixed)
    assert excinfo.value.reason == "mixed_marker"


def test_older_binary_v13_view_fences_a_v14_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v14.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 13)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:13]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER


# -- direct write-path constraints ------------------------------------------------


def _binding_row(**overrides) -> dict:
    """One shape-valid binding fixture row and its single-field
    variants; pure SQL test data, never a registration."""

    row = {
        "binding_id": "binding-1",
        "binding_schema_version": 1,
        "occurrence_id": "occ-dr-1",
        "source_checkpoint_id": "ckpt-4",
        "source_checkpoint_sequence": 4,
        "source_checkpoint_phase": "spawn",
        "source_checkpoint_kind": "completed",
        "source_checkpoint_fingerprint": "c" * 64,
        "child_job_id": "job-bound-1",
        "parent_job_id": "job-parent-1",
        "parent_job_fingerprint": "d" * 64,
        "descriptor_contract_version": 1,
        "descriptor_id": "descriptor-1",
        "descriptor_fingerprint": "e" * 64,
        "inventory_contract_version": 1,
        "inventory_id": "inventory-1",
        "inventory_fingerprint": "f" * 64,
        "spec_contract_version": 1,
        "spec_id": "spec-1",
        "spec_fingerprint": "0" * 64,
        "unit_id": "unit-1",
        "unit_ordinal": 1,
        "unit_fingerprint": "1" * 64,
        "proof_id": "proof-1",
        "proof_fingerprint": "2" * 64,
        "accepted_external_handle": "handle-1",
        "batch_unit_count": 4,
        "source_payload": b'{"domain":"source"}',
        "source_payload_sha256": "3" * 64,
        "envelope_payload": b'{"domain":"envelope"}',
        "envelope_fingerprint": "4" * 64,
        "child_job_snapshot": b'{"domain":"snapshot"}',
        "child_job_fingerprint": "5" * 64,
        "child_created_at": format_utc(NOW),
        "child_scheduled_at": format_utc(NOW + timedelta(minutes=10)),
        "child_deadline_at": format_utc(NOW + timedelta(hours=3)),
        "child_max_attempts": 3,
        "child_input_ref": "runs/run-1/inputs/child-1.json",
        "child_input_hash": "6" * 64,
        "child_input_payload": b'{"domain":"input"}',
        "child_input_payload_sha256": "7" * 64,
        "registered_at": format_utc(NOW),
    }
    row.update(overrides)
    return row


def _insert_binding(conn: sqlite3.Connection, row: dict) -> None:
    columns = ", ".join(row)
    placeholders = ", ".join("?" for _ in row)
    conn.execute(
        f"INSERT INTO {BINDING_TABLE} ({columns}) VALUES ({placeholders})",
        tuple(row.values()),
    )


def test_binding_write_path_unique_foreign_key_and_check_constraints(
    tmp_path,
):
    with CandidateStore.open(tmp_path / "constraints.db") as store:
        conn = store.conn
        # The probes need real foreign-key parents: seed the same
        # shape-valid generic parent rows the frozen builder uses and
        # commit them before the baseline, so every failure below is
        # the probed constraint alone and the committed baseline
        # survives every rolled-back probe.
        _insert_representative_rows(conn)
        conn.commit()
        baseline = _binding_row()
        _insert_binding(conn, baseline)
        conn.commit()
        stored = conn.execute(
            f"SELECT source_payload, child_input_payload, envelope_payload, "
            f"child_job_snapshot FROM {BINDING_TABLE} "
            "WHERE binding_id = 'binding-1'"
        ).fetchone()
        # The exact payload bytes round-trip as BLOBs.
        assert tuple(stored) == (
            baseline["source_payload"],
            baseline["child_input_payload"],
            baseline["envelope_payload"],
            baseline["child_job_snapshot"],
        )

        # -- the four unique edges -----------------------------------------
        unique_collisions = {
            "occurrence-unit": _binding_row(
                binding_id="binding-2",
                unit_ordinal=2,
                child_job_id="job-bound-2",
                spec_id="spec-2",
            ),
            "child-job": _binding_row(
                binding_id="binding-3",
                unit_id="unit-3",
                unit_ordinal=3,
                spec_id="spec-3",
            ),
            "occurrence-ordinal": _binding_row(
                binding_id="binding-4",
                unit_id="unit-4",
                child_job_id="job-bound-3",
                spec_id="spec-4",
            ),
            "spec": _binding_row(
                binding_id="binding-5",
                unit_id="unit-5",
                unit_ordinal=5,
                child_job_id="job-bound-4",
            ),
        }
        for label, row in unique_collisions.items():
            with pytest.raises(sqlite3.IntegrityError):
                _insert_binding(conn, row)
            conn.rollback()

        # -- the three foreign-key edges ----------------------------------
        for column, absent in (
            ("occurrence_id", "occ-absent"),
            ("source_checkpoint_id", "ckpt-absent"),
            ("child_job_id", "job-absent"),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                _insert_binding(
                    conn,
                    _binding_row(
                        binding_id=f"binding-fk-{column}",
                        unit_id=f"unit-fk-{column}",
                        unit_ordinal=6,
                        spec_id=f"spec-fk-{column}",
                        **{column: absent},
                    ),
                )
            conn.rollback()

        # -- the CHECK fences ----------------------------------------------
        check_violations = {
            "binding-version": {"binding_schema_version": 2},
            "sequence": {"source_checkpoint_sequence": 5},
            "phase": {"source_checkpoint_phase": "prepare"},
            "kind": {"source_checkpoint_kind": "intent"},
            "descriptor-version": {"descriptor_contract_version": 2},
            "inventory-version": {"inventory_contract_version": 2},
            "spec-version": {"spec_contract_version": 2},
            "ordinal-low": {"unit_ordinal": 0},
            "ordinal-high": {"unit_ordinal": 65},
            "batch-count-low": {"batch_unit_count": 0},
            "batch-count-high": {"batch_unit_count": 65},
            "binding-id-null": {"binding_id": None},
            "binding-id-empty": {"binding_id": ""},
            "binding-id-blob": {"binding_id": b"\x00binding"},
            "empty-occurrence": {"occurrence_id": ""},
            "empty-checkpoint": {"source_checkpoint_id": ""},
            "empty-child-job": {"child_job_id": ""},
            "empty-parent": {"parent_job_id": ""},
            "empty-descriptor": {"descriptor_id": ""},
            "empty-inventory": {"inventory_id": ""},
            "empty-spec": {"spec_id": ""},
            "empty-unit": {"unit_id": ""},
            "empty-proof": {"proof_id": ""},
            "empty-handle": {"accepted_external_handle": ""},
            "empty-input-ref": {"child_input_ref": ""},
            "digest-uppercase": {"source_payload_sha256": "A" * 64},
            "digest-short": {"spec_fingerprint": "abc"},
            "digest-non-hex": {"child_job_fingerprint": "g" * 64},
            "payload-text": {"source_payload": '{"domain":"source"}'},
            "payload-empty": {"envelope_payload": b""},
            "snapshot-empty": {"child_job_snapshot": b""},
            "input-empty": {"child_input_payload": b""},
            "max-attempts": {"child_max_attempts": 0},
        }
        for label, overrides in check_violations.items():
            # One dict of unique baseline keys per probe, then the
            # probe's own override wins, so a probe may legitimately
            # retarget any column (including the ordinal keys) without
            # colliding keyword arguments.
            values = {
                "binding_id": f"binding-check-{label}",
                "unit_id": f"unit-check-{label}",
                "unit_ordinal": 7,
                "spec_id": f"spec-check-{label}",
            }
            values.update(overrides)
            with pytest.raises(sqlite3.IntegrityError):
                _insert_binding(conn, _binding_row(**values))
            conn.rollback()

        # The bounded boundary values stay writable: the batch-count
        # lower bound 1 and the ordinal/batch-count upper bound 64 are
        # inside the fence (the ordinal lower bound 1 is the baseline
        # row itself).
        for ordinal, count, child in (
            (8, 1, "job-bound-2"),
            (64, 64, "job-bound-3"),
        ):
            _insert_binding(
                conn,
                _binding_row(
                    binding_id=f"binding-bound-{ordinal}",
                    unit_id=f"unit-bound-{ordinal}",
                    unit_ordinal=ordinal,
                    child_job_id=child,
                    spec_id=f"spec-bound-{ordinal}",
                    batch_unit_count=count,
                ),
            )
        conn.commit()
        assert (
            conn.execute(f"SELECT COUNT(*) FROM {BINDING_TABLE}").fetchone()[0]
            == 3
        )


def test_binding_rows_are_never_written_by_any_current_surface(tmp_path):
    # The store opens, migrates, and reads without a single binding row
    # appearing: no repository, command, or scheduler surface in this
    # generation writes the table. The frozen fixture's sidecar rows
    # are schema-preservation fixtures (an arbitrary parent fingerprint
    # and a non-genuine checkpoint chain), so the sidecar repository's
    # strict domain read is deliberately not exercised here; the
    # generic job read is.
    path = _build_v13_store(tmp_path / "no-writer.db")
    with CandidateStore.open(path) as store:
        assert (
            store.conn.execute(
                f"SELECT COUNT(*) FROM {BINDING_TABLE}"
            ).fetchone()[0]
            == 0
        )
        assert store.job_repository().get("job-parent-1") is not None
        assert (
            store.conn.execute(
                f"SELECT COUNT(*) FROM {BINDING_TABLE}"
            ).fetchone()[0]
            == 0
        )
