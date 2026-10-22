"""Schema generation 12 evidence for the V3-04V3c4b2 provider-neutral
spawn outcome pair.

The pre-v12 store fixtures are frozen test-owned SQL: the existing
``tests/fixtures/v3_schema_v10.sql``, the existing
``tests/fixtures/v3_schema_v11.sql``, and the baseline rendering of
``trader/persistence/schema.py`` at the frozen plan commit
``bca6e903f21d0c4bce0b6d28472306eb394fb0ba`` (``V3_SCHEMA_VERSION =
11``, the last v11 binary). The fixtures are copied, never derived: the
builders below never consult the current cumulative initializer,
``_ddl_statements``, the per-generation DDL helpers, or any v12
statement set, and never initialize v12 and drop/delete v12 state.

Migration acceptance follows the frozen contract: fresh v12 initialize
and exact-current no-op reopen with the exact table shapes (columns,
primary keys, unique keys, the partial unique external-handle index,
foreign keys, and CHECK fences); the genuine frozen v11 -> v12 upgrade
preserving representative rows; a genuine v10 store walking the
registered v11 and v12 generations sequentially; the full genuine c4b2
dispatch scene running end-to-end over a genuinely migrated store;
injected migration failure rolling back the tables and the ledger row
together; concurrent exact-v11 opens producing one exact v12
generation; a v11 ledger plus a v12-owned table, malformed/gapped/
duplicated/unknown history, a future v13 ledger, partial v12 shapes
(wrong column set, wrong primary key, missing unique keys, missing
partial index, missing foreign keys), and a mixed V2/V3 marker all
failing closed unchanged; and an older-binary v11 view rejecting a v12
store. Everything runs under ``tmp_path`` only; no test reads or
writes the live data directory.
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
V11_LEDGER = FULL_LEDGER[:11]
V10_LEDGER = FULL_LEDGER[:10]

#: The frozen v11 schema fixture: test-owned immutable SQL rendered
#: from ``trader/persistence/schema.py`` at the baseline plan commit
#: bca6e90 (``V3_SCHEMA_VERSION = 11``, the last v11 binary). Copied,
#: never derived.
_V11_SCHEMA_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "v3_schema_v11.sql"
)
_V10_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v10.sql"
_V3_APPLICATION_ID = 0x56334331

ATTEMPT_COLUMNS = frozenset(
    {
        "authorization_id",
        "provider_idempotency_key",
        "spawn_attempt_id",
        "attempt_schema_version",
        "provider_binding_fingerprint",
        "provider_id",
        "adapter_id",
        "occurrence_id",
        "intent_checkpoint_id",
        "parent_job_id",
        "parent_job_fingerprint",
        "intent_fingerprint",
        "descriptor_id",
        "descriptor_fingerprint",
        "unit_id",
        "unit_fingerprint",
        "unit_ordinal",
        "work_item_ordinal",
        "task_ordinal",
        "work_item_id",
        "task_id",
        "route_id",
        "blind_packet_id",
        "provider_request_id",
        "dispatch_at",
        "requested_at",
        "recorded_at",
        "payload_json",
    }
)
OUTCOME_COLUMNS = frozenset(
    {
        "outcome_id",
        "authorization_id",
        "outcome_schema_version",
        "state",
        "unknown_reason",
        "external_handle",
        "spawn_attempt_id",
        "spawn_attempt_fingerprint",
        "spawn_attempt_idempotency_key",
        "provider_idempotency_key",
        "provider_binding_fingerprint",
        "occurrence_id",
        "parent_job_id",
        "parent_job_fingerprint",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "descriptor_id",
        "descriptor_fingerprint",
        "unit_id",
        "unit_fingerprint",
        "provider_request_id",
        "provider_request_fingerprint",
        "observed_at",
        "recorded_at",
        "payload_json",
    }
)


def _frozen_ddl_statements(fixture: Path) -> tuple[str, ...]:
    text = fixture.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _build_frozen_store(path: Path, fixture: Path, ledger) -> Path:
    """Create a genuine synthetic older store directly.

    The file is built the way the older binary left it: the frozen
    baseline schema statements and the exact ledger rows applied over
    one raw connection — never through the current cumulative
    initializer or DDL helpers, and never by deleting or dropping v12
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


def _build_v11_store(path: Path) -> Path:
    return _build_frozen_store(path, _V11_SCHEMA_FIXTURE, V11_LEDGER)


def _build_v10_store(path: Path) -> Path:
    return _build_frozen_store(path, _V10_SCHEMA_FIXTURE, V10_LEDGER)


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


REPRESENTATIVE_TABLES = ["candidates", "jobs"]


# -- fresh v12 shape -----------------------------------------------------------


def test_fresh_v12_initialization_and_exact_reopen(tmp_path):
    path = tmp_path / "fresh-v12.db"
    with CandidateStore.open(path) as store:
        assert V3_SCHEMA_VERSION == 15
        conn = store.conn
        assert {
            str(row[1])
            for row in conn.execute(
                "PRAGMA table_info(daily_review_sidecar_spawn_provider_attempts)"
            )
        } == ATTEMPT_COLUMNS
        assert {
            str(row[1])
            for row in conn.execute(
                "PRAGMA table_info(daily_review_sidecar_spawn_provider_outcomes)"
            )
        } == OUTCOME_COLUMNS
        assert [
            str(row[1])
            for row in conn.execute(
                "PRAGMA table_info(daily_review_sidecar_spawn_provider_attempts)"
            )
            if int(row[5]) > 0
        ] == ["authorization_id"]
        assert [
            str(row[1])
            for row in conn.execute(
                "PRAGMA table_info(daily_review_sidecar_spawn_provider_outcomes)"
            )
            if int(row[5]) > 0
        ] == ["outcome_id"]
        attempts_unique = {
            tuple(
                str(item[2])
                for item in conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in conn.execute(
                "PRAGMA index_list(daily_review_sidecar_spawn_provider_attempts)"
            )
            if row[2] and not (len(row) > 4 and row[4])
        }
        assert ("provider_idempotency_key",) in attempts_unique
        assert ("spawn_attempt_id",) in attempts_unique
        outcomes_unique = {
            tuple(
                str(item[2])
                for item in conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in conn.execute(
                "PRAGMA index_list(daily_review_sidecar_spawn_provider_outcomes)"
            )
            if row[2] and not (len(row) > 4 and row[4])
        }
        assert ("authorization_id",) in outcomes_unique
        # The global external-handle uniqueness is exactly one partial
        # unique index over the non-null handle column.
        partial = {
            tuple(
                str(item[2])
                for item in conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in conn.execute(
                "PRAGMA index_list(daily_review_sidecar_spawn_provider_outcomes)"
            )
            if row[2] and len(row) > 4 and row[4]
        }
        assert ("external_handle",) in partial
        attempt_fks = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in conn.execute(
                "PRAGMA foreign_key_list("
                "daily_review_sidecar_spawn_provider_attempts)"
            )
        }
        assert (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ) in attempt_fks
        assert (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ) in attempt_fks
        assert (
            "spawn_attempt_id",
            "daily_review_sidecar_spawn_attempt_requests",
            "attempt_id",
        ) in attempt_fks
        outcome_fks = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in conn.execute(
                "PRAGMA foreign_key_list("
                "daily_review_sidecar_spawn_provider_outcomes)"
            )
        }
        assert (
            "authorization_id",
            "daily_review_sidecar_spawn_provider_attempts",
            "authorization_id",
        ) in outcome_fks
        assert (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ) in outcome_fks
        # The closed CHECK vocabularies fence the write path.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO daily_review_sidecar_spawn_provider_attempts ("
                "authorization_id, provider_idempotency_key, spawn_attempt_id,"
                " attempt_schema_version) VALUES ('a', 'b', 'c', 2)"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO daily_review_sidecar_spawn_provider_outcomes ("
                "outcome_id, authorization_id, outcome_schema_version, state) "
                "VALUES ('a', 'b', 1, 'finished')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO daily_review_sidecar_spawn_provider_outcomes ("
                "outcome_id, authorization_id, outcome_schema_version, state,"
                " unknown_reason) VALUES ('a', 'b', 1, 'unknown', NULL)"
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


# -- the genuine v11 -> v12 migration ---------------------------------------------


def test_exact_v11_store_upgrades_to_v12_preserving_every_row(tmp_path):
    path = _build_v11_store(tmp_path / "migrate-v11.db")
    assert (
        "daily_review_sidecar_spawn_provider_attempts" not in _table_names(path)
    )
    assert (
        "daily_review_sidecar_spawn_provider_outcomes" not in _table_names(path)
    )
    assert _ledger(path) == V11_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert (
            "daily_review_sidecar_spawn_provider_attempts"
            in _table_names(path)
        )
        assert (
            "daily_review_sidecar_spawn_provider_outcomes"
            in _table_names(path)
        )
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        assert store.job_repository().get("job-a") is not None

    # An exact v12 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_exact_v10_store_walks_v11_and_v12_sequentially(tmp_path):
    path = _build_v10_store(tmp_path / "migrate-v10.db")
    assert _ledger(path) == V10_LEDGER
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert (
            "daily_review_sidecar_spawn_attempt_requests"
            in _table_names(path)
        )
        assert (
            "daily_review_sidecar_spawn_provider_attempts"
            in _table_names(path)
        )
        assert (
            "daily_review_sidecar_spawn_provider_outcomes"
            in _table_names(path)
        )
        assert store.job_repository().get("job-a") is not None


def test_genuine_dispatch_scene_over_the_migrated_v11_store(tmp_path):
    # End-to-end over a genuinely migrated v11 store: the full genuine
    # c4b2 dispatch boundary is usable after the v12 upgrade. The scene
    # harness is the focused suite's own module, loaded file-direct.
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "focused_c4b2",
        Path(__file__).resolve().parent
        / "test_v3_sidecar_spawn_provider_outcome.py",
    )
    focused = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(focused)

    path = _build_v11_store(tmp_path / "scene-v11.db")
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
            scheduled_at=focused.c4b1.SCHEDULED_AT,
            deadline_at=focused.c4b1.DEADLINE,
            attempt_count=0,
            max_attempts=3,
            input_ref="runs/run-1/inputs.json",
            input_hash=focused.SHA_A,
            created_at=focused.NOW,
        )
        store.job_repository().create(job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)
        focused.c4b1._running_owner(store)
        sidecar.append_checkpoint(
            focused.SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=focused.SidecarPhase.PREPARE,
                kind=focused.SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-1",
                operation_key="fx-op-prepare",
                expected_attempt_count=1,
                occurred_at=focused.c4b1.CLAIMED_AT,
                claim_token=focused.OWNER_A[1],
                predecessor_checkpoint_id=None,
                evidence=focused.c4b1.INTENT_EVIDENCE,
            )
        )
        spawn_result, _ = focused.c4b1._issue_genuine_spawn_intent(
            store, sidecar
        )
        record = focused.c4b1.SidecarSpawnAttemptRequestService(
            sidecar
        ).request_spawn_attempt(
            focused.c4b1._request(spawn_result, unit_ordinal=1)
        )
        result = focused.SidecarSpawnProviderExecutor(
            sidecar, focused._FakeProvider(focused._accepted)
        ).execute_one(
            focused.ExecuteSidecarSpawnAttempt(
                spawn_attempt_record=record,
                expected_attempt_count=1,
                dispatch_at=focused.DISPATCH_AT,
                claim_token=focused.OWNER_A[1],
            )
        )
        assert result.outcome.state == "accepted"
        assert result.outcome.external_handle == "spawn-run-1"
        replay = focused.SidecarSpawnProviderExecutor(
            sidecar, focused._FakeProvider(focused._accepted)
        ).execute_one(
            focused.ExecuteSidecarSpawnAttempt(
                spawn_attempt_record=record,
                expected_attempt_count=1,
                dispatch_at=focused.DISPATCH_AT,
                claim_token=focused.OWNER_A[1],
            )
        )
        assert replay == result


def test_v11_to_v12_migration_rolls_back_tables_and_ledger_together(tmp_path):
    path = _build_v11_store(tmp_path / "rollback-v11.db")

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
        "daily_review_sidecar_spawn_provider_attempts"
        not in _table_names(path)
    )
    assert (
        "daily_review_sidecar_spawn_provider_outcomes"
        not in _table_names(path)
    )
    assert _ledger(path) == V11_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_concurrent_exact_v11_opens_leave_one_exact_v12_generation(
    tmp_path, monkeypatch
):
    path = _build_v11_store(tmp_path / "race-v11.db")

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
        return list(schema_module.V3_LEDGER_HISTORY[:11])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 12"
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


# -- ambiguous and future shapes fail closed ---------------------------------------


def test_partial_v12_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v11 ledger already carrying a v12-owned table is an ambiguous
    # partial future generation: rejected before any write.
    for table in (
        "daily_review_sidecar_spawn_provider_attempts",
        "daily_review_sidecar_spawn_provider_outcomes",
    ):
        path = _build_v11_store(tmp_path / f"partial-{table[-10:]}.db")
        _mutate(path, f"CREATE TABLE {table} (x TEXT PRIMARY KEY)")
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema"
        assert _ledger(path) == V11_LEDGER


def test_v12_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 12",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'daily-review-sidecar-spawn-provider-outcomes-v1' "
            "WHERE version = 11",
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


def test_wrong_v12_table_shapes_fail_closed(tmp_path):
    shapes = {
        "wrong-attempt-column": (
            "CREATE TABLE daily_review_sidecar_spawn_provider_attempts ("
            "authorization_id TEXT PRIMARY KEY, extra TEXT)",
        ),
        "wrong-outcome-column": (
            "CREATE TABLE daily_review_sidecar_spawn_provider_outcomes ("
            "outcome_id TEXT PRIMARY KEY, extra TEXT)",
        ),
        "wrong-pk": (
            "CREATE TABLE daily_review_sidecar_spawn_provider_outcomes ("
            "outcome_id TEXT, authorization_id TEXT)",
        ),
    }
    for label, (create,) in shapes.items():
        path = tmp_path / f"shape-{label}.db"
        with CandidateStore.open(path):
            pass
        table = (
            "daily_review_sidecar_spawn_provider_attempts"
            if "attempt" in label
            else "daily_review_sidecar_spawn_provider_outcomes"
        )
        _mutate(
            path,
            f"DROP TABLE {table}",
            "DELETE FROM v3_schema_migrations WHERE version = 12",
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (12, 'daily-review-sidecar-spawn-provider-outcomes-v1', "
            "'2026-10-06T00:00:00Z')",
            create,
        )
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema", label

    # A rebuilt attempts table missing the required unique keys fails.
    path = tmp_path / "shape-attempt-unique.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        "DROP TABLE daily_review_sidecar_spawn_provider_attempts",
        "CREATE TABLE daily_review_sidecar_spawn_provider_attempts ("
        "authorization_id TEXT PRIMARY KEY, "
        "provider_idempotency_key TEXT NOT NULL, "
        "spawn_attempt_id TEXT NOT NULL, "
        "attempt_schema_version INTEGER NOT NULL, "
        "provider_binding_fingerprint TEXT NOT NULL, "
        "provider_id TEXT NOT NULL, adapter_id TEXT NOT NULL, "
        "occurrence_id TEXT NOT NULL, intent_checkpoint_id TEXT NOT NULL, "
        "parent_job_id TEXT NOT NULL, parent_job_fingerprint TEXT NOT NULL, "
        "intent_fingerprint TEXT NOT NULL, descriptor_id TEXT NOT NULL, "
        "descriptor_fingerprint TEXT NOT NULL, unit_id TEXT NOT NULL, "
        "unit_fingerprint TEXT NOT NULL, unit_ordinal INTEGER NOT NULL, "
        "work_item_ordinal INTEGER NOT NULL, task_ordinal INTEGER NOT NULL, "
        "work_item_id TEXT NOT NULL, task_id TEXT NOT NULL, "
        "route_id TEXT NOT NULL, blind_packet_id TEXT NOT NULL, "
        "provider_request_id TEXT NOT NULL, dispatch_at TEXT NOT NULL, "
        "requested_at TEXT NOT NULL, recorded_at TEXT NOT NULL, "
        "payload_json TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # A rebuilt attempts table missing the required foreign keys fails.
    path = tmp_path / "shape-attempt-fk.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        "DROP TABLE daily_review_sidecar_spawn_provider_attempts",
        "CREATE TABLE daily_review_sidecar_spawn_provider_attempts ("
        "authorization_id TEXT PRIMARY KEY, "
        "provider_idempotency_key TEXT NOT NULL UNIQUE, "
        "spawn_attempt_id TEXT NOT NULL UNIQUE, "
        "attempt_schema_version INTEGER NOT NULL, "
        "provider_binding_fingerprint TEXT NOT NULL, "
        "provider_id TEXT NOT NULL, adapter_id TEXT NOT NULL, "
        "occurrence_id TEXT NOT NULL, intent_checkpoint_id TEXT NOT NULL, "
        "parent_job_id TEXT NOT NULL, parent_job_fingerprint TEXT NOT NULL, "
        "intent_fingerprint TEXT NOT NULL, descriptor_id TEXT NOT NULL, "
        "descriptor_fingerprint TEXT NOT NULL, unit_id TEXT NOT NULL, "
        "unit_fingerprint TEXT NOT NULL, unit_ordinal INTEGER NOT NULL, "
        "work_item_ordinal INTEGER NOT NULL, task_ordinal INTEGER NOT NULL, "
        "work_item_id TEXT NOT NULL, task_id TEXT NOT NULL, "
        "route_id TEXT NOT NULL, blind_packet_id TEXT NOT NULL, "
        "provider_request_id TEXT NOT NULL, dispatch_at TEXT NOT NULL, "
        "requested_at TEXT NOT NULL, recorded_at TEXT NOT NULL, "
        "payload_json TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_missing_partial_unique_index_fails_closed(tmp_path):
    # The global external-handle uniqueness edge is a required partial
    # unique index: a rebuilt table without it fails closed, while a
    # full unique index never substitutes for it.
    path = tmp_path / "shape-partial.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        "DROP TABLE daily_review_sidecar_spawn_provider_outcomes",
        "CREATE TABLE daily_review_sidecar_spawn_provider_outcomes ("
        "outcome_id TEXT PRIMARY KEY, "
        "authorization_id TEXT NOT NULL UNIQUE, "
        "outcome_schema_version INTEGER NOT NULL, state TEXT NOT NULL, "
        "unknown_reason TEXT, external_handle TEXT, "
        "spawn_attempt_id TEXT NOT NULL, "
        "spawn_attempt_fingerprint TEXT NOT NULL, "
        "spawn_attempt_idempotency_key TEXT NOT NULL, "
        "provider_idempotency_key TEXT NOT NULL, "
        "provider_binding_fingerprint TEXT NOT NULL, "
        "occurrence_id TEXT NOT NULL REFERENCES "
        "daily_review_sidecar_occurrences(occurrence_id), "
        "parent_job_id TEXT NOT NULL, parent_job_fingerprint TEXT NOT NULL, "
        "intent_checkpoint_id TEXT NOT NULL, intent_fingerprint TEXT NOT "
        "NULL, descriptor_id TEXT NOT NULL, descriptor_fingerprint TEXT NOT "
        "NULL, unit_id TEXT NOT NULL, unit_fingerprint TEXT NOT NULL, "
        "provider_request_id TEXT NOT NULL, "
        "provider_request_fingerprint TEXT NOT NULL, "
        "observed_at TEXT NOT NULL, recorded_at TEXT NOT NULL, "
        "payload_json TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # A non-unique lookup index over the handle never substitutes.
    path = tmp_path / "shape-partial-nonunique.db"
    with CandidateStore.open(path):
        pass
    _mutate(
        path,
        "DROP INDEX idx_spawn_provider_outcomes_external_handle",
        "CREATE INDEX idx_handle_lookup "
        "ON daily_review_sidecar_spawn_provider_outcomes(external_handle) "
        "WHERE external_handle IS NOT NULL",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_wrong_partial_index_predicates_fail_closed(tmp_path):
    # A partial unique index is only as strong as its WHERE clause: a
    # column-shaped replacement whose predicate covers fewer rows than
    # ``external_handle IS NOT NULL`` never enforces the required
    # global non-null handle uniqueness and fails closed on reopen.
    predicates = {
        "constant": "external_handle = 'one-handle'",
        "filtered": (
            "external_handle IS NOT NULL AND state = 'accepted'"
        ),
        "inverted": "external_handle IS NULL",
        "missing-where": None,
    }
    # Lexical bypass shapes: the weakened real predicate hides behind a
    # forged expected spelling carried in SQL comments, string
    # literals, or quoted identifiers — every one of those is a form
    # the supported DDL never produces and rejects outright instead of
    # trusting any text scan of the stored statement.
    bypasses = {
        "line-comment": (
            "external_handle = 'only' "
            "-- where external_handle is not null"
        ),
        "block-comment": (
            "external_handle = 'only' "
            "/* where external_handle is not null */"
        ),
        "comment-only-predicate": (
            "external_handle = 'only' -- external_handle is not null"
        ),
    }
    for label, predicate in {**predicates, **bypasses}.items():
        path = tmp_path / f"predicate-{label}.db"
        with CandidateStore.open(path):
            pass
        conn = sqlite3.connect(str(path))
        try:
            conn.execute("BEGIN")
            conn.execute(
                "DROP INDEX idx_spawn_provider_outcomes_external_handle"
            )
            if predicate is None:
                conn.execute(
                    "CREATE UNIQUE INDEX replacement ON "
                    "daily_review_sidecar_spawn_provider_outcomes("
                    "external_handle)"
                )
            else:
                conn.execute(
                    "CREATE UNIQUE INDEX replacement ON "
                    "daily_review_sidecar_spawn_provider_outcomes("
                    f"external_handle) WHERE {predicate}"
                )
            conn.execute("COMMIT")
        finally:
            conn.close()
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema", label

    # Any quoting character in the stored statement is itself a form
    # the supported DDL never produces: a quoted identifier spelling of
    # an otherwise plain index name fails closed through the same
    # lexical fence even before its predicate is examined.
    path = tmp_path / "predicate-quoted-name.db"
    with CandidateStore.open(path):
        pass
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("BEGIN")
        conn.execute(
            "DROP INDEX idx_spawn_provider_outcomes_external_handle"
        )
        conn.execute(
            'CREATE UNIQUE INDEX "replacement" '
            "ON daily_review_sidecar_spawn_provider_outcomes("
            "external_handle) WHERE external_handle = 'only'"
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # The canonical predicate still reopens, including a rebuilt index
    # under another name with different casing and spacing.
    path = tmp_path / "predicate-canonical.db"
    with CandidateStore.open(path):
        pass
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("BEGIN")
        conn.execute(
            "DROP INDEX idx_spawn_provider_outcomes_external_handle"
        )
        conn.execute(
            "CREATE UNIQUE INDEX replacement ON "
            "daily_review_sidecar_spawn_provider_outcomes(external_handle) "
            "where  external_handle  is  not  null"
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    with CandidateStore.open(path):
        pass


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


def test_older_binary_v11_view_fences_a_v12_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v12.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 11)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:11]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER
