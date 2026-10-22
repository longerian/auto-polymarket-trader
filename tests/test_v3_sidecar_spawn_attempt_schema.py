"""Schema generation 11 evidence for the V3-04V3c4b1 spawn-attempt
request foundation.

The pre-v11 store fixtures are frozen test-owned SQL: the existing
``tests/fixtures/v3_schema_v9.sql`` and the new
``tests/fixtures/v3_schema_v10.sql`` rendered from
``trader/persistence/schema.py`` at the baseline plan commit
``e434b38cdec34586994b7df4b33386423167f404`` (``V3_SCHEMA_VERSION =
10``, the last v10 binary). The fixtures are copied, never derived:
the builders below never consult the current cumulative initializer,
``_ddl_statements``, the per-generation DDL helpers, or any v11
statement set, and never initialize v11 and drop/delete v11 state.

Migration acceptance follows the frozen contract: fresh v11 initialize
and exact-current no-op reopen with the exact table shape (columns,
primary key, unique keys, foreign keys); the genuine frozen v10 -> v11
upgrade preserving representative rows; a genuine v9 store walking the
registered v10 and v11 generations sequentially; the full genuine c4b1
request scene running end-to-end over a genuinely migrated store;
injected migration failure rolling back the table and the ledger row
together; concurrent exact-v10 opens producing one exact v11
generation; v10 ledger plus a v11-owned table, malformed/gapped/
duplicated/unknown history, a future v12 ledger, partial v11 shapes
(wrong column set, wrong primary key, missing unique keys, missing
foreign keys), and a mixed V2/V3 marker all failing closed unchanged;
and an older-binary v10 view rejecting a v11 store. Everything runs
under ``tmp_path`` only; no test reads or writes the live data
directory.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.persistence.schema as schema_module
from trader.domain.candidate import CandidateState
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.persistence import CandidateStore, V3StoreIdentityError
from trader.persistence.schema import V3_SCHEMA_VERSION
from trader.persistence.serialization import format_utc

NOW = datetime(2026, 10, 6, 9, 0, tzinfo=UTC)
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
V10_LEDGER = FULL_LEDGER[:10]
V9_LEDGER = FULL_LEDGER[:9]

#: The frozen v10 schema fixture: test-owned immutable SQL rendered
#: from ``trader/persistence/schema.py`` at the baseline plan commit
#: e434b38cdec34586994b7df4b33386423167f404 (``V3_SCHEMA_VERSION =
#: 10``, the last v10 binary). Copied, never derived.
_V10_SCHEMA_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "v3_schema_v10.sql"
)
_V9_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v9.sql"
_V3_APPLICATION_ID = 0x56334331


def _frozen_ddl_statements(fixture: Path) -> tuple[str, ...]:
    text = fixture.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _build_frozen_store(path: Path, fixture: Path, ledger) -> Path:
    """Create a genuine synthetic older store directly.

    The file is built the way the older binary left it: the frozen
    baseline schema statements and the exact ledger rows applied over
    one raw connection — never through the current cumulative
    initializer or DDL helpers, and never by deleting or dropping v11
    state — with one representative committed candidate and job row.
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
                "job-a",
                "t2.research",
                "candidate",
                "candidate-job-a",
                "idem-job-a",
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
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return path


def _build_v10_store(path: Path) -> Path:
    return _build_frozen_store(path, _V10_SCHEMA_FIXTURE, V10_LEDGER)


def _build_v9_store(path: Path) -> Path:
    return _build_frozen_store(path, _V9_SCHEMA_FIXTURE, V9_LEDGER)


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
            table: [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {table}")
            ]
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


REPRESENTATIVE_TABLES = ["candidates", "jobs"]


# -- fresh v11 shape ---------------------------------------------------------


def test_fresh_v11_initialization_and_exact_reopen(tmp_path):
    path = tmp_path / "fresh-v11.db"
    with CandidateStore.open(path) as store:
        assert V3_SCHEMA_VERSION == 15
        columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_spawn_attempt_requests)"
            )
        }
        assert columns == frozenset(
            {
                "attempt_id",
                "idempotency_key",
                "receipt_schema_version",
                "state",
                "occurrence_id",
                "intent_checkpoint_id",
                "parent_job_id",
                "parent_job_fingerprint",
                "intent_fingerprint",
                "intent_operation_key",
                "intent_idempotency_key",
                "descriptor_contract_version",
                "descriptor_id",
                "descriptor_fingerprint",
                "descriptor_unit_count",
                "unit_ordinal",
                "work_item_ordinal",
                "task_ordinal",
                "unit_id",
                "unit_fingerprint",
                "work_item_id",
                "work_item_semantic_sha256",
                "task_id",
                "task_spec_sha256",
                "route_id",
                "route_fingerprint",
                "blind_packet_id",
                "blind_packet_sha256",
                "output_count",
                "authorized_attempt_count",
                "attempt_ordinal",
                "requested_at",
                "recorded_at",
                "payload_json",
            }
        )
        assert [
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_spawn_attempt_requests)"
            )
            if int(row[5]) > 0
        ] == ["attempt_id"]
        unique = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute(
                "PRAGMA index_list(daily_review_sidecar_spawn_attempt_requests)"
            )
            if row[2]
        }
        assert ("idempotency_key",) in unique
        assert ("intent_checkpoint_id", "unit_id") in unique
        assert ("intent_checkpoint_id", "unit_ordinal") in unique
        foreign_keys = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in store.conn.execute(
                "PRAGMA foreign_key_list("
                "daily_review_sidecar_spawn_attempt_requests)"
            )
        }
        assert (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ) in foreign_keys
        assert (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ) in foreign_keys
        # The closed CHECK vocabulary fences the write path.
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "INSERT INTO daily_review_sidecar_spawn_attempt_requests ("
                "attempt_id, idempotency_key, receipt_schema_version, state) "
                "VALUES ('a', 'b', 2, 'requested')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "INSERT INTO daily_review_sidecar_spawn_attempt_requests ("
                "attempt_id, idempotency_key, receipt_schema_version, state) "
                "VALUES ('a', 'b', 1, 'accepted')"
            )
        assert _ledger(path) == FULL_LEDGER

    first = _ledger_with_timestamps(path)
    with CandidateStore.open(path):
        assert _ledger_with_timestamps(path) == first
    # Idempotent reopen changed nothing.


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


# -- the genuine v10 -> v11 migration ------------------------------------------


def test_exact_v10_store_upgrades_to_v11_preserving_every_row(tmp_path):
    path = _build_v10_store(tmp_path / "migrate-v10.db")
    assert "daily_review_sidecar_spawn_attempt_requests" not in _table_names(path)
    assert _ledger(path) == V10_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert (
            "daily_review_sidecar_spawn_attempt_requests"
            in _table_names(path)
        )
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        assert store.job_repository().get("job-a") is not None

    # An exact v11 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_exact_v9_store_walks_v10_and_v11_sequentially(tmp_path):
    path = _build_v9_store(tmp_path / "migrate-v9.db")
    assert _ledger(path) == V9_LEDGER
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert (
            "daily_review_sidecar_prepare_manifests" in _table_names(path)
        )
        assert (
            "daily_review_sidecar_spawn_attempt_requests"
            in _table_names(path)
        )
        assert store.job_repository().get("job-a") is not None


def test_genuine_request_scene_over_the_migrated_v10_store(tmp_path):
    # End-to-end over a genuinely migrated v10 store: the full genuine
    # c4b1 request boundary is usable after the v11 upgrade. The scene
    # harness is the focused suite's own module, loaded file-direct.
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "focused_c4b1",
        Path(__file__).resolve().parent
        / "test_v3_sidecar_spawn_attempt_request.py",
    )
    focused = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(focused)

    path = _build_v10_store(tmp_path / "scene-v10.db")
    with CandidateStore.open(path) as store:
        job = DomainJob(
            identity=JobIdentity(
                job_id="job-dr-1",
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-dr-1",
                idempotency_key="idem-job-dr-1",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=focused.SCHEDULED_AT,
            deadline_at=focused.DEADLINE,
            attempt_count=0,
            max_attempts=3,
            input_ref="runs/run-1/inputs.json",
            input_hash=focused.SHA_A,
            created_at=focused.NOW,
        )
        store.job_repository().create(job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)
        focused._running_owner(store)
        sidecar.append_checkpoint(
            focused.SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=focused.SidecarPhase.PREPARE,
                kind=focused.SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-1",
                operation_key="fx-op-prepare",
                expected_attempt_count=1,
                occurred_at=focused.CLAIMED_AT,
                claim_token=focused.OWNER_A[1],
                predecessor_checkpoint_id=None,
                evidence=focused.INTENT_EVIDENCE,
            )
        )
        spawn_result, _ = focused._issue_genuine_spawn_intent(store, sidecar)
        record = focused.SidecarSpawnAttemptRequestService(
            sidecar
        ).request_spawn_attempt(
            focused._request(spawn_result, unit_ordinal=1)
        )
        assert record.request.state == "requested"
        assert sidecar.get_spawn_attempt(
            "occ-dr-1", record.request.unit_id
        ) == record


def test_v10_to_v11_migration_rolls_back_table_and_ledger_together(tmp_path):
    path = _build_v10_store(tmp_path / "rollback-v10.db")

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

    assert (
        "daily_review_sidecar_spawn_attempt_requests"
        not in _table_names(path)
    )
    assert _ledger(path) == V10_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_concurrent_exact_v10_opens_leave_one_exact_v11_generation(
    tmp_path, monkeypatch
):
    path = _build_v10_store(tmp_path / "race-v10.db")

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-a") is not None
        finally:
            state["injecting"] = False
        return list(schema_module.V3_LEDGER_HISTORY[:10])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 11"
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


# -- ambiguous and future shapes fail closed -----------------------------------


def test_partial_v11_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v10 ledger already carrying the v11-owned table is an
    # ambiguous partial future generation: rejected before any write.
    path = _build_v10_store(tmp_path / "partial-v10.db")
    _mutate(
        path,
        "CREATE TABLE daily_review_sidecar_spawn_attempt_requests ("
        "attempt_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == V10_LEDGER


def test_v11_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 11",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'daily-review-sidecar-spawn-attempt-requests-v1' "
            "WHERE version = 10",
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


def test_wrong_v11_table_shapes_fail_closed(tmp_path):
    shapes = {
        "wrong-column": (
            "CREATE TABLE daily_review_sidecar_spawn_attempt_requests ("
            "attempt_id TEXT PRIMARY KEY, extra TEXT)",
        ),
        "wrong-pk": (
            "CREATE TABLE daily_review_sidecar_spawn_attempt_requests ("
            "attempt_id TEXT, idempotency_key TEXT)",
        ),
    }
    for label, (create,) in shapes.items():
        path = tmp_path / f"shape-{label}.db"
        with CandidateStore.open(path):
            pass
        _mutate(
            path,
            "DROP TABLE daily_review_sidecar_spawn_attempt_requests",
            "DELETE FROM v3_schema_migrations WHERE version = 11",
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (11, 'daily-review-sidecar-spawn-attempt-requests-v1', "
            "'2026-10-06T00:00:00Z')",
            create,
        )
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema", label

    # A rebuilt table missing the required unique keys fails closed.
    path = tmp_path / "shape-unique.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        "DROP TABLE daily_review_sidecar_spawn_attempt_requests",
        "CREATE TABLE daily_review_sidecar_spawn_attempt_requests ("
        "attempt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL, "
        "receipt_schema_version INTEGER NOT NULL, state TEXT NOT NULL, "
        "occurrence_id TEXT NOT NULL REFERENCES "
        "daily_review_sidecar_occurrences(occurrence_id), "
        "intent_checkpoint_id TEXT NOT NULL REFERENCES "
        "daily_review_sidecar_checkpoints(checkpoint_id), "
        "parent_job_id TEXT NOT NULL, parent_job_fingerprint TEXT NOT NULL, "
        "intent_fingerprint TEXT NOT NULL, intent_operation_key TEXT NOT NULL, "
        "intent_idempotency_key TEXT NOT NULL, "
        "descriptor_contract_version INTEGER NOT NULL, "
        "descriptor_id TEXT NOT NULL, descriptor_fingerprint TEXT NOT NULL, "
        "descriptor_unit_count INTEGER NOT NULL, unit_ordinal INTEGER NOT NULL, "
        "work_item_ordinal INTEGER NOT NULL, task_ordinal INTEGER NOT NULL, "
        "unit_id TEXT NOT NULL, unit_fingerprint TEXT NOT NULL, "
        "work_item_id TEXT NOT NULL, work_item_semantic_sha256 TEXT NOT NULL, "
        "task_id TEXT NOT NULL, task_spec_sha256 TEXT NOT NULL, "
        "route_id TEXT NOT NULL, route_fingerprint TEXT NOT NULL, "
        "blind_packet_id TEXT NOT NULL, blind_packet_sha256 TEXT NOT NULL, "
        "output_count INTEGER NOT NULL, authorized_attempt_count INTEGER NOT "
        "NULL, attempt_ordinal INTEGER NOT NULL, requested_at TEXT NOT NULL, "
        "recorded_at TEXT NOT NULL, payload_json TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # A rebuilt table missing the required foreign keys fails closed.
    path = tmp_path / "shape-fk.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        "DROP TABLE daily_review_sidecar_spawn_attempt_requests",
        "CREATE TABLE daily_review_sidecar_spawn_attempt_requests ("
        "attempt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, "
        "receipt_schema_version INTEGER NOT NULL, state TEXT NOT NULL, "
        "occurrence_id TEXT NOT NULL, intent_checkpoint_id TEXT NOT NULL, "
        "parent_job_id TEXT NOT NULL, parent_job_fingerprint TEXT NOT NULL, "
        "intent_fingerprint TEXT NOT NULL, intent_operation_key TEXT NOT NULL, "
        "intent_idempotency_key TEXT NOT NULL, "
        "descriptor_contract_version INTEGER NOT NULL, "
        "descriptor_id TEXT NOT NULL, descriptor_fingerprint TEXT NOT NULL, "
        "descriptor_unit_count INTEGER NOT NULL, unit_ordinal INTEGER NOT NULL, "
        "work_item_ordinal INTEGER NOT NULL, task_ordinal INTEGER NOT NULL, "
        "unit_id TEXT NOT NULL, unit_fingerprint TEXT NOT NULL, "
        "work_item_id TEXT NOT NULL, work_item_semantic_sha256 TEXT NOT NULL, "
        "task_id TEXT NOT NULL, task_spec_sha256 TEXT NOT NULL, "
        "route_id TEXT NOT NULL, route_fingerprint TEXT NOT NULL, "
        "blind_packet_id TEXT NOT NULL, blind_packet_sha256 TEXT NOT NULL, "
        "output_count INTEGER NOT NULL, authorized_attempt_count INTEGER NOT "
        "NULL, attempt_ordinal INTEGER NOT NULL, requested_at TEXT NOT NULL, "
        "recorded_at TEXT NOT NULL, payload_json TEXT NOT NULL, "
        "UNIQUE (intent_checkpoint_id, unit_id), "
        "UNIQUE (intent_checkpoint_id, unit_ordinal))",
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


def test_older_binary_v10_view_fences_a_v11_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v11.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 10)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:10]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER
