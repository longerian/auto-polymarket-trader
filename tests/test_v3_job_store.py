"""V3-02C1: isolated scheduled-job snapshot store (trader/persistence/).

Hermetic tmp_path coverage for the C1 job-store substrate: fresh
current (v3) identity/schema/ledger/table/index shape, additive
v1 -> v3 migration preserving existing candidate/event/import rows,
transactional migration rollback, partial/newer/gapped/duplicated/
unknown ledger and partial-schema rejection, exact no-op reopen,
exact ``DomainJob`` round-trip for the initially scheduled shape,
exact create replay, both collision directions with rollback and fixed
secret-safe failures, fail-closed reconstruction of malformed
persisted rows, fail-closed repository construction around
unvalidated/V2/mixed/malformed/unmigrated/foreign-key-disabled
connections, candidate persistence staying unchanged, and no V2
production module importing the new job repository.

The live V2 ``data/trader.db`` is never opened, moved, or written.
"""

import ast
import sqlite3
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.persistence
from trader.domain import (
    CandidateIdentity,
    CandidateState,
    CandidateTransition,
    EvidenceRef,
)
from trader.jobs import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.persistence import (
    V3_APPLICATION_ID,
    V3_SCHEMA_VERSION,
    CandidateStore,
    JobCreateConflict,
    JobCreateRejection,
    JobSnapshotCorruption,
)
from trader.persistence import job_repository as job_repository_module
from trader.persistence import schema as schema_module
from trader.persistence.errors import V3StoreIdentityError
from trader.persistence.job_repository import (
    _JOB_REPOSITORY_CAPABILITY,
    JobRepository,
)
from trader.persistence.legacy_import import LegacyCandidateExport

NOW = datetime(2026, 9, 6, 1, 0, tzinfo=UTC)
SHA_A = "a" * 64
SHA_B = "b" * 64
INPUT_REF = "runs/run-1/research/candidate-1.json"

SECRETS = (
    "job-secret-9f",
    "idem-secret-4a2b",
    "tok-secret-77",
    "hash-secret" + "c" * 53,
    "ref-secret-31",
)

JOB_COLUMNS = frozenset(
    {
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
        "status",
        "scheduled_at",
        "deadline_at",
        "attempt_count",
        "max_attempts",
        "lease_owner",
        "claim_token",
        "lease_until",
        "input_ref",
        "input_hash",
        "output_ref",
        "output_hash",
        "error_class",
        "error_scope",
        "runtime_ref",
        "created_at",
        "started_at",
        "completed_at",
    }
)


def _identity(
    job_id: str = "job-1",
    idempotency_key: str = "idem-1",
    *,
    subject_id: str = "candidate-9a",
    subject_type: JobSubjectType = JobSubjectType.CANDIDATE,
    job_type: str = "t2.research",
) -> JobIdentity:
    return JobIdentity(
        job_id=job_id,
        job_type=job_type,
        subject_type=subject_type,
        subject_id=subject_id,
        idempotency_key=idempotency_key,
    )


def _scheduled_job(
    job_id: str = "job-1",
    idempotency_key: str = "idem-1",
    *,
    subject_id: str = "candidate-9a",
    **overrides,
) -> DomainJob:
    """One valid initially-reachable scheduled snapshot."""
    fields = {
        "identity": _identity(
            job_id, idempotency_key, subject_id=subject_id
        ),
        "status": JobStatus.SCHEDULED,
        "scheduled_at": NOW + timedelta(minutes=10),
        "deadline_at": NOW + timedelta(hours=2),
        "attempt_count": 0,
        "max_attempts": 3,
        "input_ref": INPUT_REF,
        "input_hash": SHA_A,
        "created_at": NOW - timedelta(minutes=5),
    }
    fields.update(overrides)
    return DomainJob(**fields)


def _open(tmp_path: Path, name: str = "v3-jobs.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _downgrade_to_v1(path: Path) -> Path:
    """Leave an exact v1 store: v1 ledger row only, no jobs tables."""
    _mutate(
        path,
        "DELETE FROM v3_schema_migrations WHERE version >= 2",
        "DROP TABLE daily_review_sidecar_prepare_task_binding_evidence",
        "DROP TABLE daily_review_sidecar_child_job_bindings",
        "DROP TABLE daily_review_sidecar_spawn_provider_reconciliations",
        "DROP TABLE daily_review_sidecar_spawn_provider_outcomes",
        "DROP TABLE daily_review_sidecar_spawn_provider_attempts",
        "DROP TABLE daily_review_sidecar_spawn_attempt_requests",
        "DROP TABLE daily_review_sidecar_prepare_manifests",
        "DROP TABLE daily_review_sidecar_checkpoints",
        "DROP TABLE daily_review_sidecar_occurrences",
        "DROP TABLE agent_publication_commits",
        "DROP TABLE agent_publication_intents",
        "DROP TABLE agent_acceptance_receipts",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
        "DROP TABLE jobs",
    )
    return path


def _downgrade_to_v2(path: Path) -> Path:
    """Leave an exact v2 store: no event ledger table, no marker."""
    _mutate(
        path,
        "DELETE FROM v3_schema_migrations WHERE version >= 3",
        "DROP TABLE daily_review_sidecar_prepare_task_binding_evidence",
        "DROP TABLE daily_review_sidecar_child_job_bindings",
        "DROP TABLE daily_review_sidecar_spawn_provider_reconciliations",
        "DROP TABLE daily_review_sidecar_spawn_provider_outcomes",
        "DROP TABLE daily_review_sidecar_spawn_provider_attempts",
        "DROP TABLE daily_review_sidecar_spawn_attempt_requests",
        "DROP TABLE daily_review_sidecar_prepare_manifests",
        "DROP TABLE daily_review_sidecar_checkpoints",
        "DROP TABLE daily_review_sidecar_occurrences",
        "DROP TABLE agent_publication_commits",
        "DROP TABLE agent_publication_intents",
        "DROP TABLE agent_acceptance_receipts",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
    )
    return path


def _ledger(path: Path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            (row[0], row[1])
            for row in conn.execute(
                "SELECT version, name FROM v3_schema_migrations "
                "ORDER BY version"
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


def _candidate_identity() -> CandidateIdentity:
    return CandidateIdentity(
        candidate_id="cand-m001",
        workflow_id="workflow-1",
        candidate_key="m001",
        market_id="market-m001",
        event_id="event-1",
    )


def _candidate_command(step: int = 1) -> CandidateTransition:
    return CandidateTransition(
        target_state=CandidateState.T24_RESEARCH_PENDING,
        expected_version=0,
        idempotency_key=f"k{step}",
        input_fingerprint=SHA_A,
        evidence=(EvidenceRef(ref=f"artifact://step-{step}", sha256=SHA_B),),
        occurred_at=NOW + timedelta(minutes=step),
        actor="test-kernel",
        originating_job_id="job-1",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )


def _dump_candidate_tables(path: Path) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            table: [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {table}")
            ]
            for table in (
                "candidates",
                "candidate_events",
                "legacy_imports",
                "legacy_import_quarantine",
            )
        }
    finally:
        conn.close()


# -- fresh v2 shape --------------------------------------------------------


def test_fresh_store_initializes_v3_job_schema_and_ledger(tmp_path):
    with _open(tmp_path, "v3.db") as store:
        assert V3_SCHEMA_VERSION == 15
        app_id = store.conn.execute("PRAGMA application_id").fetchone()[0]
        assert app_id == V3_APPLICATION_ID

        ledger = store.conn.execute(
            "SELECT version, name FROM v3_schema_migrations ORDER BY version"
        ).fetchall()
        assert [(row[0], row[1]) for row in ledger] == [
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

        columns = {
            str(row[1]) for row in store.conn.execute(
                "PRAGMA table_info(jobs)"
            )
        }
        assert columns == JOB_COLUMNS
        assert not columns - JOB_COLUMNS and not JOB_COLUMNS - columns

        pk = [
            str(row[1])
            for row in store.conn.execute("PRAGMA table_info(jobs)")
            if int(row[5]) > 0
        ]
        assert pk == ["job_id"]

        unique = {
            tuple(str(item[2]) for item in store.conn.execute(
                f"PRAGMA index_info({row[1]})"
            ))
            for row in store.conn.execute("PRAGMA index_list(jobs)")
            if row[2]
        }
        assert ("idempotency_key",) in unique

        index_names = {
            str(row[0])
            for row in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' "
                "AND tbl_name = 'jobs'"
            )
        }
        assert "idx_jobs_subject" in index_names
        assert "idx_jobs_status_deadline" in index_names
        assert store.conn.execute(
            "SELECT COUNT(*) FROM jobs"
        ).fetchone()[0] == 0


# -- v1 -> v2 migration ----------------------------------------------------


def test_exact_v1_store_upgrades_to_current_preserving_candidate_data(
    tmp_path,
):
    path = tmp_path / "migrate.db"
    with _open(tmp_path, "migrate.db") as store:
        repo = store.repository()
        candidate = repo.create(_candidate_identity(), occurred_at=NOW)
        repo.apply_transition(
            candidate.identity.candidate_id, _candidate_command()
        )
        # A legacy unresolved import adds a durable audit row too.
        repo.import_legacy(
            LegacyCandidateExport(
                source_ref="export://20260906/m001",
                source_hash=SHA_B,
                workflow_id="workflow-1",
                candidate_key="m001x",
                market_id="market-m001x",
                event_id="event-1",
                state=CandidateState.NO_TRADE,
                version=7,
                terminal_reason=None,
                strategy_id=None,
                approval_fingerprint=None,
                created_at=NOW,
                updated_at=NOW,
                snapshot_hash=SHA_A,
            )
        )

    before = _dump_candidate_tables(path)
    assert len(before["candidates"]) == 1
    assert len(before["candidate_events"]) == 1
    assert len(before["legacy_imports"]) == 1

    _downgrade_to_v1(path)
    assert "jobs" not in _table_names(path)
    assert "job_transition_events" not in _table_names(path)
    assert _ledger(path) == [(1, "candidate-store-v1")]

    with CandidateStore.open(path) as store:
        assert _ledger(path) == [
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
        assert "jobs" in _table_names(path)
        assert "job_transition_events" in _table_names(path)
        # Candidate/event/import rows are preserved field-for-field.
        assert _dump_candidate_tables(path) == before
        candidate = store.repository().get("cand-m001")
        assert candidate is not None
        assert candidate.state is CandidateState.T24_RESEARCH_PENDING
        assert candidate.version == 1
        # The migrated store accepts job creation.
        stored = store.job_repository().create(_scheduled_job())
        assert stored == _scheduled_job()


def test_migration_rolls_back_ddl_and_ledger_together(tmp_path):
    path = tmp_path / "rollback.db"
    with _open(tmp_path, "rollback.db"):
        pass
    _downgrade_to_v1(path)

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

    # The failed migration left no partial v2 generation behind.
    assert "jobs" not in _table_names(path)
    assert _ledger(path) == [(1, "candidate-store-v1")]

    # The untouched v1 file still migrates cleanly afterwards.
    with CandidateStore.open(path):
        assert _ledger(path) == [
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


def test_exact_v2_reopen_is_a_noop(tmp_path):
    path = tmp_path / "reopen.db"
    with _open(tmp_path, "reopen.db") as store:
        store.job_repository().create(_scheduled_job())
    first = _ledger_with_timestamps(path)

    with CandidateStore.open(path) as store:
        assert _ledger_with_timestamps(path) == first
        assert store.job_repository().get("job-1") == _scheduled_job()
    assert _ledger_with_timestamps(path) == first


def _ledger_with_timestamps(path: Path) -> list[tuple[int, str, str]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            (row[0], row[1], row[2])
            for row in conn.execute(
                "SELECT version, name, applied_at FROM "
                "v3_schema_migrations ORDER BY version"
            )
        ]
    finally:
        conn.close()


# -- fail-closed ledger and shape rejection --------------------------------


def test_partial_v2_shape_with_v1_ledger_rejected(tmp_path):
    path = tmp_path / "partial.db"
    with _open(tmp_path, "partial.db"):
        pass
    _downgrade_to_v1(path)
    _mutate(path, "CREATE TABLE jobs (job_id TEXT)")
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_malformed_v1_ledger_shape_is_rejected_without_mutation(tmp_path):
    # A v1 file whose ledger table no longer has the required column
    # and primary-key shape must fail closed before any DDL or ledger
    # write — never mutate first and reject after.
    rebuilds = {
        "extra-column": """
        CREATE TABLE v3_schema_migrations (
          version INTEGER, name TEXT NOT NULL, applied_at TEXT NOT NULL,
          extra TEXT
        )
        """,
        "no-primary-key": """
        CREATE TABLE v3_schema_migrations (
          version INTEGER, name TEXT NOT NULL, applied_at TEXT NOT NULL
        )
        """,
    }
    for name, rebuild in rebuilds.items():
        path = tmp_path / f"bad-v1-ledger-{name}.db"
        with _open(tmp_path, f"bad-v1-ledger-{name}.db"):
            pass
        _downgrade_to_v1(path)
        _mutate(
            path,
            "DROP TABLE v3_schema_migrations",
            rebuild,
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (1, 'candidate-store-v1', '2026-09-06T00:00:00Z')",
        )
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema"
        # Rejected with the file exactly as it was: no jobs DDL and no
        # v2 ledger row were written.
        assert "jobs" not in _table_names(path)
        assert _ledger(path) == [(1, "candidate-store-v1")]


def test_concurrent_exact_v1_upgrades_both_opens_succeed(
    tmp_path, monkeypatch
):
    # Deterministic race: a rival opener completes the whole v1 -> v2
    # upgrade between this opener's pre-lock ledger observation and its
    # BEGIN IMMEDIATE. The stale observer must re-read under the write
    # lock, treat the completed exact v2 generation as a no-op, and
    # leave exactly one v2 generation behind.
    path = tmp_path / "race.db"
    with _open(tmp_path, "race.db"):
        pass
    _downgrade_to_v1(path)

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            # The rival completes the entire upgrade (and closes
            # cleanly) while the observed ledger read is in flight.
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-1") is None
        finally:
            state["injecting"] = False
        # The stale observation this opener actually made.
        return [schema_module.V3_MIGRATION_V1]

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-1") is None
        assert store.job_repository().get_by_idempotency_key("idem-1") is None

    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type = 'table' AND name = 'jobs'"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM v3_schema_migrations"
        ).fetchone()[0] == 15
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type = 'index' AND tbl_name = 'jobs' "
            "AND name LIKE 'idx_jobs%'"
        ).fetchone()[0] == 2
    finally:
        conn.close()

    # A third open of the single exact current generation is a no-op.
    with CandidateStore.open(path):
        pass


def test_v2_ledger_with_missing_jobs_table_rejected(tmp_path):
    path = tmp_path / "no-jobs.db"
    with _open(tmp_path, "no-jobs.db"):
        pass
    _mutate(path, "DROP TABLE jobs")
    with pytest.raises(
        V3StoreIdentityError, match="jobs"
    ) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_newer_gapped_duplicated_and_unknown_ledger_rejected(tmp_path):
    cases = {
        "newer": ("INSERT INTO v3_schema_migrations(version, name, "
                  "applied_at) VALUES (16, 'future', '2027-01-01T00:00:00Z')"),
        "gapped": "DELETE FROM v3_schema_migrations WHERE version = 1",
        "unknown-name": ("UPDATE v3_schema_migrations SET name = 'other' "
                         "WHERE version = 2"),
        "duplicated-name": ("UPDATE v3_schema_migrations "
                            "SET name = 'job-store-v1' WHERE version = 1"),
    }
    for name, statement in cases.items():
        path = tmp_path / f"{name}.db"
        with _open(tmp_path, f"{name}.db"):
            pass
        _mutate(path, statement)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        if name == "newer":
            assert excinfo.value.reason == "newer_schema"
        else:
            assert excinfo.value.reason == "malformed_schema"


def test_malformed_jobs_column_shape_rejected(tmp_path):
    path = tmp_path / "bad-columns.db"
    with _open(tmp_path, "bad-columns.db"):
        pass
    _mutate(path, "DROP TABLE jobs")
    _mutate(
        path,
        """
        CREATE TABLE jobs (
          job_id TEXT PRIMARY KEY,
          job_type TEXT NOT NULL,
          idempotency_key TEXT NOT NULL UNIQUE,
          status TEXT NOT NULL
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_jobs_without_primary_key_rejected(tmp_path):
    path = tmp_path / "no-pk.db"
    with _open(tmp_path, "no-pk.db"):
        pass
    _mutate(path, "DROP TABLE jobs")
    columns = ",\n          ".join(sorted(JOB_COLUMNS))
    _mutate(
        path,
        f"""
        CREATE TABLE jobs (
          {columns}
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_required_jobs_lookup_indexes_are_validated(tmp_path):
    # Each declared lookup index is required on reopen...
    for index in ("idx_jobs_subject", "idx_jobs_status_deadline"):
        path = tmp_path / f"drop-{index}.db"
        with _open(tmp_path, f"drop-{index}.db"):
            pass
        _mutate(path, f"DROP INDEX {index}")
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema"

    # ...by exact column sequence, never by the (spoofable) name: a
    # same-named index over the wrong columns does not satisfy it.
    path = tmp_path / "spoofed.db"
    with _open(tmp_path, "spoofed.db"):
        pass
    _mutate(
        path,
        "DROP INDEX idx_jobs_subject",
        "CREATE INDEX idx_jobs_subject ON jobs(subject_id)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # An identically-shaped index under a different name does.
    path = tmp_path / "renamed.db"
    with _open(tmp_path, "renamed.db"):
        pass
    _mutate(
        path,
        "DROP INDEX idx_jobs_status_deadline",
        "CREATE INDEX idx_jobs_status_deadline_v2 "
        "ON jobs(status, deadline_at)",
    )
    with CandidateStore.open(path):
        pass

    # A unique index over the same columns is a different edge shape
    # and does not satisfy the non-unique lookup requirement.
    _mutate(
        path,
        "DROP INDEX idx_jobs_status_deadline_v2",
        "CREATE UNIQUE INDEX idx_jobs_status_deadline "
        "ON jobs(status, deadline_at)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_partial_lookup_index_does_not_satisfy_the_requirement(tmp_path):
    # A partial index covers only rows matching its WHERE clause, so it
    # does not provide the declared full status/deadline lookup edge —
    # not even under the exact declared index name.
    partials = {
        "same-name": (
            "DROP INDEX idx_jobs_status_deadline",
            "CREATE INDEX idx_jobs_status_deadline "
            "ON jobs(status, deadline_at) WHERE status = 'scheduled'",
        ),
        "renamed": (
            "DROP INDEX idx_jobs_subject",
            "CREATE INDEX renamed_subject "
            "ON jobs(subject_type, subject_id) "
            "WHERE subject_id IS NOT NULL",
        ),
    }
    for name, statements in partials.items():
        path = tmp_path / f"partial-{name}.db"
        with _open(tmp_path, f"partial-{name}.db"):
            pass
        _mutate(path, *statements)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema"


# -- repository construction is private ------------------------------------


def test_job_repository_direct_construction_refused_and_not_public():
    conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError, match="constructed only through"):
            JobRepository(conn)
        with pytest.raises(TypeError):
            JobRepository(conn, None)
    finally:
        conn.close()
    assert "JobRepository" not in trader.persistence.__all__
    assert not hasattr(trader.persistence, "JobRepository")


def test_job_repository_token_rejects_unvalidated_and_foreign_connections(
    tmp_path,
):
    v2_path = tmp_path / "v2.db"
    _mutate(
        v2_path,
        """
        CREATE TABLE schema_migrations (
          version INTEGER PRIMARY KEY, name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY)",
    )
    foreign_path = tmp_path / "foreign.db"
    _mutate(
        foreign_path,
        "PRAGMA application_id = 987654321",
        "CREATE TABLE t (x)",
    )
    mixed_path = tmp_path / "mixed.db"
    with _open(tmp_path, "mixed.db"):
        pass
    _mutate(
        mixed_path,
        """
        CREATE TABLE schema_migrations (
          version INTEGER PRIMARY KEY, name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
    )
    malformed_path = tmp_path / "malformed.db"
    with _open(tmp_path, "malformed.db"):
        pass
    _mutate(malformed_path, "DROP TABLE candidate_events")
    older_path = tmp_path / "older.db"
    with _open(tmp_path, "older.db"):
        pass
    _downgrade_to_v1(older_path)

    cases = [
        (v2_path, "v2_store"),
        (foreign_path, "foreign_application_id"),
        (mixed_path, "mixed_marker"),
        (malformed_path, "malformed_schema"),
        # An exact unmigrated v1 store cannot host the repository.
        (older_path, "older_schema"),
    ]
    for path, reason in cases:
        conn = sqlite3.connect(str(path), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            with pytest.raises(V3StoreIdentityError) as excinfo:
                JobRepository(conn, _JOB_REPOSITORY_CAPABILITY)
            assert excinfo.value.reason == reason
        finally:
            conn.close()


def test_job_repository_token_rejects_connection_with_fk_off(tmp_path):
    path = tmp_path / "fk-off.db"
    with _open(tmp_path, "fk-off.db"):
        pass
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 0
        with pytest.raises(
            V3StoreIdentityError, match="foreign_keys"
        ) as excinfo:
            JobRepository(conn, _JOB_REPOSITORY_CAPABILITY)
        assert excinfo.value.reason == "foreign_keys_disabled"
        conn.execute("PRAGMA foreign_keys = ON")
        repo = JobRepository(conn, _JOB_REPOSITORY_CAPABILITY)
        assert repo.get("no-such-job") is None
    finally:
        conn.close()


# -- create: round-trip, replay, collisions ---------------------------------


def test_create_round_trips_the_initial_scheduled_snapshot(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        job = _scheduled_job()
        stored = repo.create(job)
        assert stored == job

        assert repo.get("job-1") == job
        assert repo.get_by_idempotency_key("idem-1") == job
        assert repo.get("no-such-job") is None
        assert repo.get_by_idempotency_key("no-such-key") is None

        row = store.conn.execute(
            "SELECT status, attempt_count, max_attempts, subject_type, "
            "lease_owner, claim_token, lease_until, output_ref, "
            "output_hash, error_class, error_scope, runtime_ref, "
            "started_at, completed_at FROM jobs"
        ).fetchone()
        assert tuple(row) == (
            "scheduled",
            0,
            3,
            "candidate",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        )
        assert (
            store.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            == 1
        )


def test_exact_replay_returns_stored_snapshot_without_second_row(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        job = _scheduled_job()
        first = repo.create(job)
        second = repo.create(job)
        assert second == first == job
        assert (
            store.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            == 1
        )

    with CandidateStore.open(store.path) as reopened:
        replay = reopened.job_repository().create(job)
        assert replay == job
        assert reopened.job_repository().get("job-1") == job
        assert (
            reopened.conn.execute(
                "SELECT COUNT(*) FROM jobs"
            ).fetchone()[0]
            == 1
        )


def test_job_id_collision_with_different_fields_conflicts(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        original = repo.create(_scheduled_job())

        different = _scheduled_job(subject_id="candidate-other")
        with pytest.raises(JobCreateConflict, match="job_id"):
            repo.create(different)

        # Nothing changed and the original still replays exactly.
        assert repo.get("job-1") == original
        assert repo.create(original) == original
        assert (
            store.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            == 1
        )


def test_idempotency_key_collision_with_different_job_conflicts(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())

        other = _scheduled_job(job_id="job-2")
        with pytest.raises(JobCreateConflict, match="idempotency key"):
            repo.create(other)

        assert repo.get("job-2") is None
        assert (
            store.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            == 1
        )


def test_failed_create_rolls_back_and_leaves_store_usable(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        with pytest.raises(JobCreateConflict):
            repo.create(_scheduled_job(job_id="job-2"))
        # The rolled-back transaction left no open transaction behind.
        assert not store.conn.in_transaction
        assert repo.create(_scheduled_job("job-3", "idem-3"))
        assert repo.get("job-3") is not None
        assert (
            store.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            == 2
        )


def test_create_rejects_non_initial_snapshots(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        message = "initially reachable scheduled job"
        # A valid DomainJob after one requeue: scheduled, attempt 1.
        with pytest.raises(JobCreateRejection, match=message):
            repo.create(_scheduled_job(attempt_count=1))
        # Operational provenance is not create-path evidence either.
        with pytest.raises(JobCreateRejection, match=message):
            repo.create(_scheduled_job(runtime_ref="prefect-run-1"))
        # Claimed work arrives only through the later claim authority.
        with pytest.raises(JobCreateRejection, match=message):
            repo.create(
                _scheduled_job(
                    status=JobStatus.CLAIMED,
                    attempt_count=1,
                    lease_owner="worker-1",
                    claim_token="claim-1",
                    lease_until=NOW + timedelta(minutes=30),
                )
            )
        # A completed snapshot is equally unreachable through create.
        with pytest.raises(JobCreateRejection, match=message):
            repo.create(
                _scheduled_job(
                    status=JobStatus.COMPLETED,
                    attempt_count=1,
                    started_at=NOW + timedelta(minutes=10),
                    completed_at=NOW + timedelta(minutes=20),
                    lease_owner=None,
                    output_ref="runs/run-1/out.json",
                    output_hash=SHA_B,
                )
            )
        with pytest.raises(TypeError):
            repo.create("not a job")
        assert (
            store.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            == 0
        )


def test_create_failures_are_secret_safe(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(
            _scheduled_job(
                "job-secret-9f",
                "idem-secret-4a2b",
                input_hash="c" * 64,
            )
        )
        failures: list[str] = []
        with pytest.raises(JobCreateConflict) as excinfo:
            repo.create(
                _scheduled_job(
                    "job-secret-9f", "idem-secret-4a2b", subject_id="other"
                )
            )
        failures.append(str(excinfo.value))
        with pytest.raises(JobCreateConflict) as excinfo:
            repo.create(
                _scheduled_job(
                    "job-other-2", "idem-secret-4a2b", subject_id="other"
                )
            )
        failures.append(str(excinfo.value))
        with pytest.raises(JobCreateRejection) as excinfo:
            repo.create(
                _scheduled_job(
                    "job-other-3",
                    "idem-other-3",
                    runtime_ref="tok-secret-77",
                )
            )
        failures.append(str(excinfo.value))
        for message in failures:
            for secret in SECRETS[:2]:
                assert secret not in message
            assert "tok-secret" not in message
            assert "c" * 64 not in message


# -- fail-closed reconstruction of malformed persisted rows ------------------


def _corrupt_row(
    path: Path, *, rebuild_without_checks: bool = False, **columns
) -> None:
    """Rewrite the single jobs row through a second connection.

    The first connection (the open store's) already passed validation,
    so its repository reads reach the decoding boundary directly. When
    ``rebuild_without_checks`` is set, the table is rebuilt with the
    exact columns but no CHECK constraints — the only way past the
    write-path guards — preserving every stored value and type.
    """
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        if rebuild_without_checks:
            row = dict(conn.execute("SELECT * FROM jobs").fetchone())
            definitions = ",\n".join(
                f"  {name} TEXT" if name not in ("attempt_count", "max_attempts")
                else f"  {name} INTEGER"
                for name in sorted(JOB_COLUMNS)
            )
            conn.execute("DROP TABLE jobs")
            conn.execute(f"CREATE TABLE jobs (\n{definitions}\n)")
            names = ", ".join(sorted(JOB_COLUMNS))
            placeholders = ", ".join("?" for _ in sorted(JOB_COLUMNS))
            conn.execute(
                f"INSERT INTO jobs ({names}) VALUES ({placeholders})",
                [row[name] for name in sorted(JOB_COLUMNS)],
            )
        for name, value in columns.items():
            conn.execute(f"UPDATE jobs SET {name} = ?", (value,))
        conn.commit()
    finally:
        conn.close()


def test_corrupt_timestamps_and_hashes_fail_closed_on_read(tmp_path):
    # These columns carry no CHECK constraint, so corruption can be
    # written through plain SQL and must fail during decoding.
    cases = {
        "scheduled_at": "not-a-timestamp",
        "deadline_at": "",
        "created_at": "2026-09-06 00:55:00",  # no timezone designator
        "input_hash": "Z" * 64,
        "input_ref": "   ",
        "job_type": "",
    }
    for name, value in cases.items():
        with _open(tmp_path, f"ts-{name}.db") as store:
            repo = store.job_repository()
            repo.create(_scheduled_job())
            _corrupt_row(store.path, **{name: value})
            with pytest.raises(JobSnapshotCorruption):
                repo.get("job-1")
            with pytest.raises(JobSnapshotCorruption):
                repo.get_by_idempotency_key("idem-1")


def test_corrupt_enums_counters_and_shapes_fail_closed_on_read(tmp_path):
    # The schema CHECKs refuse these writes, so the jobs table is
    # rebuilt without constraints to reach the decoding boundary.
    cases = {
        "status": "bogus",
        "subject_type": "market",
        "attempt_count": "x",
        "max_attempts": "0",
        "lease_owner": "worker-1",  # scheduled cannot carry a lease
        "lease_until": "2026-09-06T02:00:00Z",  # half-present lease pair
        "output_ref": "runs/out.json",  # scheduled cannot carry output
        "error_class": "transient",  # scheduled cannot carry error
        "error_scope": "task",  # half-present error pair
        "subject_id": "",
    }
    for name, value in cases.items():
        with _open(tmp_path, f"shape-{name}.db") as store:
            repo = store.job_repository()
            repo.create(_scheduled_job())
            _corrupt_row(
                store.path, rebuild_without_checks=True, **{name: value}
            )
            with pytest.raises(JobSnapshotCorruption):
                repo.get("job-1")


def test_corruption_error_message_is_secret_safe(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        _corrupt_row(store.path, scheduled_at="s3cret")
        with pytest.raises(JobSnapshotCorruption) as excinfo:
            repo.get("job-1")
        assert "s3cret" not in str(excinfo.value)


def test_corruption_failures_are_secret_safe_in_tracebacks(tmp_path):
    # Secret safety must hold under normal traceback/log rendering, not
    # only str(exc): the decoder's value-bearing rejection is never
    # chained into the surfaced failure, so no enum/isoformat message
    # and no raw decoder text can echo the corrupt stored value.
    cases = [
        # enum parser messages include the rejected value
        ("status", "sk-live-CORRUPT-SECRET", True),
        # isoformat parser messages include the rejected value
        ("scheduled_at", "ts-SECRET-2026-13-45T99:99", False),
        # hash-like shape with secret-bearing content
        ("input_hash", "sk-live-" + "Z" * 56, False),
    ]
    restore = {
        "status": "scheduled",
        "scheduled_at": "2026-09-06T01:10:00Z",
        "input_hash": SHA_A,
    }
    for name, value, rebuild in cases:
        with _open(tmp_path, f"leak-{name}.db") as store:
            repo = store.job_repository()
            repo.create(_scheduled_job())
            _corrupt_row(
                store.path, rebuild_without_checks=rebuild, **{name: value}
            )
            with pytest.raises(JobSnapshotCorruption) as excinfo:
                repo.get("job-1")
            rendered = "".join(traceback.format_exception(excinfo.value))
            assert value not in rendered
            assert value not in str(excinfo.value)
            # Nothing is chained at all: no raw decoder or SQLite text
            # can reach any renderer through __cause__/__context__.
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__context__ is None
            # The row restores and decodes again afterwards.
            _corrupt_row(store.path, **{name: restore[name]})
            assert repo.get("job-1") == _scheduled_job()


def test_stored_non_utc_offsets_are_never_normalized(tmp_path):
    # A persisted job timestamp carrying a non-zero offset (or none at
    # all) is corruption, not an equivalent UTC representation to fold
    # into the domain value.
    offset_values = ("2026-09-06T02:00:00+01:00", "2026-09-06T01:00:00")
    for name in ("scheduled_at", "deadline_at", "created_at"):
        for index, value in enumerate(offset_values):
            with _open(tmp_path, f"offset-{name}-{index}.db") as store:
                repo = store.job_repository()
                repo.create(_scheduled_job())
                _corrupt_row(store.path, **{name: value})
                with pytest.raises(JobSnapshotCorruption):
                    repo.get("job-1")
                with pytest.raises(JobSnapshotCorruption):
                    repo.get_by_idempotency_key("idem-1")

    # Optional timestamps reach the same strict decoder through the
    # no-CHECK rebuild path.
    for name in ("lease_until", "started_at", "completed_at"):
        with _open(tmp_path, f"offset-opt-{name}.db") as store:
            repo = store.job_repository()
            repo.create(_scheduled_job())
            _corrupt_row(
                store.path,
                rebuild_without_checks=True,
                **{name: "2026-09-06T02:00:00+01:00"},
            )
            with pytest.raises(JobSnapshotCorruption):
                repo.get("job-1")


# -- read argument guards ---------------------------------------------------


def test_read_guards_require_non_empty_text(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        for bad in ("", "   ", 7, None):
            with pytest.raises(ValueError):
                repo.get(bad)
            with pytest.raises(ValueError):
                repo.get_by_idempotency_key(bad)


# -- boundaries --------------------------------------------------------------


def test_candidate_persistence_unchanged_alongside_job_store(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_candidate_identity(), occurred_at=NOW)
        result = repo.apply_transition(
            candidate.identity.candidate_id, _candidate_command()
        )
        store.job_repository().create(_scheduled_job())

        assert store.repository().get(
            candidate.identity.candidate_id
        ) == result.candidate
        assert len(store.repository().events(candidate.identity.candidate_id)) == 1
        assert store.job_repository().get("job-1") == _scheduled_job()


def test_no_v2_production_module_imports_the_job_repository():
    v3_packages = {"application", "compat", "domain", "jobs", "persistence"}
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    violations: list[str] = []

    def imported_modules(tree: ast.AST) -> set[str]:
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
                names.update(
                    f"{node.module}.{alias.name}"
                    for alias in node.names
                    if alias.name != "*"
                )
        return names

    scanned: set[str] = set()
    for path in sorted(trader_root.rglob("*.py")):
        relative = path.relative_to(trader_root).parts
        if relative[0] in v3_packages:
            continue
        scanned.add("/".join(relative))
        tree = ast.parse(
            path.read_text(encoding="utf-8"), filename=str(path)
        )
        for name in sorted(imported_modules(tree)):
            if "job_repository" in name or "JobRepository" in name:
                violations.append(f"{path}: imports {name}")

    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(
        root_entry.read_text(encoding="utf-8"), filename="trader.py"
    )
    for name in sorted(imported_modules(tree)):
        if "job_repository" in name or "JobRepository" in name:
            violations.append(f"{root_entry}: imports {name}")

    # The V2 composition roots were actually scanned, not skipped.
    assert {
        "cli.py",
        "operations.py",
        "automation.py",
        "storage.py",
        "execution.py",
        "approvals.py",
    } <= scanned
    assert violations == []


def test_schema_check_constraints_reject_invalid_writes(tmp_path):
    # The write-path half of the fail-closed guarantee: the projection
    # refuses vocabulary, bound, pairing, and evidence-shape violations
    # even from raw SQL.
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        statements = [
            "UPDATE jobs SET status = 'bogus'",
            "UPDATE jobs SET subject_type = 'market'",
            "UPDATE jobs SET attempt_count = -1",
            "UPDATE jobs SET max_attempts = 0",
            "UPDATE jobs SET attempt_count = 4",
            "UPDATE jobs SET lease_owner = 'worker-1'",
            "UPDATE jobs SET lease_owner = 'worker-1', "
            "claim_token = 'claim-1'",
            "UPDATE jobs SET output_ref = 'runs/out.json'",
            "UPDATE jobs SET output_hash = '" + SHA_B + "'",
            "UPDATE jobs SET error_class = 'transient'",
            "UPDATE jobs SET error_class = 'transient', "
            "error_scope = 'task'",
            "UPDATE jobs SET error_class = 'nope', "
            "error_scope = 'task'",
        ]
        for statement in statements:
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(statement)
        # The refused writes left the row untouched.
        assert repo.get("job-1") == _scheduled_job()


def test_counter_storage_must_be_integer(tmp_path):
    # INTEGER column affinity alone is not an integer constraint: a
    # lossy real or a non-numeric text would otherwise persist with a
    # non-integer storage type.
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        for column in ("attempt_count", "max_attempts"):
            for value in (0.5, 1.5, "x"):
                with pytest.raises(sqlite3.IntegrityError):
                    store.conn.execute(
                        f"UPDATE jobs SET {column} = ?", (value,)
                    )
        assert repo.get("job-1") == _scheduled_job()

        # Reads stay fail-closed when the CHECKs are bypassed.
        _corrupt_row(
            store.path, rebuild_without_checks=True, attempt_count=0.5
        )
        with pytest.raises(JobSnapshotCorruption):
            repo.get("job-1")


def test_open_closes_the_connection_when_repository_construction_fails(
    tmp_path, monkeypatch
):
    path = tmp_path / "repo-fail.db"
    with _open(tmp_path, "repo-fail.db"):
        pass

    created: list[sqlite3.Connection] = []
    original_connect = sqlite3.connect

    def tracking_connect(*args, **kwargs):
        conn = original_connect(*args, **kwargs)
        created.append(conn)
        return conn

    def injected(conn):
        raise RuntimeError("injected repository rejection")

    monkeypatch.setattr(sqlite3, "connect", tracking_connect)
    monkeypatch.setattr(
        job_repository_module, "validate_existing_store", injected
    )
    with pytest.raises(RuntimeError, match="injected"):
        CandidateStore.open(path)

    assert len(created) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        created[0].execute("SELECT 1")


def test_terminal_evidence_shapes_are_schema_constrained(tmp_path):
    # Terminal rows obeying every CHECK still decode through the domain
    # constructor: completed with paired output and failed/expired with
    # terminal error evidence.
    with _open(tmp_path) as store:
        store.job_repository().create(_scheduled_job())
        conn = sqlite3.connect(str(store.path))
        try:
            conn.execute(
                """
                INSERT INTO jobs (
                  job_id, job_type, subject_type, subject_id,
                  idempotency_key, status, scheduled_at, deadline_at,
                  attempt_count, max_attempts, input_ref, input_hash,
                  output_ref, output_hash, error_class, error_scope,
                  created_at, started_at, completed_at
                ) VALUES (
                  'job-done', 't2.research', 'candidate', 'candidate-9a',
                  'idem-done', 'completed', '2026-09-06T01:10:00Z',
                  '2026-09-06T03:00:00Z', 1, 3, ?, ?,
                  'runs/out.json', ?, NULL, NULL,
                  '2026-09-06T00:55:00Z', '2026-09-06T01:15:00Z',
                  '2026-09-06T01:20:00Z'
                )
                """,
                (INPUT_REF, SHA_A, SHA_B),
            )
            conn.commit()
        finally:
            conn.close()
        completed = store.job_repository().get("job-done")
        assert completed is not None
        assert completed.status is JobStatus.COMPLETED
        assert completed.output_hash == SHA_B
        assert completed.error_classification is None
