"""V3-02C3c: deadline/due read scan and cross-row atomic selection
(trader/persistence/).

Hermetic tmp_path coverage for the C3c selection authority over the
unchanged B2 kernel and C2/C3a/C3b persistence: the exact schema-v6
``job_due_selections`` ledger shape (columns, integer primary key, the
globally unique selection key, the unique nullable event reference, the
jobs foreign-key edge, and the fail-closed CHECK write guards), the
additive transactional v5 -> v6 migration (preserving candidate, job,
and event rows byte-for-byte, rolling back DDL and ledger together,
refusing partial shapes — including a lower ledger already carrying the
v6-owned table, rejected before any lower migration commits — and the
concurrent exact-v5 open race), fresh cumulative v1..v6 initialization
and exact no-op reopen, older-binary and newer-ledger fencing, the
read-only ``due_jobs`` snapshot scan (exact eligibility across all six
statuses, the deterministic ``(deadline_at, scheduled_at, job_id)``
total order, UTC/type guards, scheduled/deadline equality plus
microsecond neighbors, dense cohorts inserted in reversed order,
adversarial canonical spellings whose lexicographic text order inverts
the datetime order on both ordering columns, and
chain validation of every returned row), atomic ``select_due``
(deadline expiry and due claiming through the unchanged event/projection
commit, durable empty outcomes, exact replay of claimed/expired/none
outcomes before and after later advancement, per-field selection
conflicts, cross-job command-key reuse, competing two-connection
selections — sequential, and genuinely concurrent threads on
separate connections whose writer overlap is proven by a bounded
handshake (the follower's BEGIN IMMEDIATE submitted while the leader
provably still holds the write transaction), committing distinct
winners — earliest-winner lease mismatch failing closed without
substitution, injected event/projection/selection failures and CAS
mutation races, and strict corruption fences), and the exact C3b
interaction boundaries (pre-deadline expired leases ignored by C3c,
exhausted scheduled jobs untouched until deadline, no retry/reclaim
selection).

The live V2 ``data/trader.db`` is never opened, moved, or written.
"""

import ast
import json
import sqlite3
import threading
import traceback
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    IllegalEdgeRejection,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    JobTransitionResult,
    TransitionInvariantRejection,
    apply_job_transition,
)
from trader.persistence import (
    V3_SCHEMA_VERSION,
    CandidateStore,
    JobDueSelectionConflict,
    JobDueSelectionCorruption,
    JobEventCorruption,
    JobProjectionConflict,
    JobSnapshotCorruption,
)
from trader.persistence import schema as schema_module
from trader.persistence.errors import V3StoreIdentityError
from trader.persistence.job_due_selection import (
    JobDueSelectionOutcome,
    JobDueSelectionRecord,
    JobDueSelectionRequest,
    decode_job_due_selection,
    due_selection_order_key,
    encode_selection_request,
    is_due_selection_eligible,
    job_due_selection_semantic_fingerprint,
)
from trader.persistence.serialization import format_utc

NOW = datetime(2026, 9, 10, 0, 0, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)

# A dense cohort timeline: every scheduled_at is in the past at SCAN_AT
# and every deadline is in the future, so the scan sees claimable work.
SCAN_AT = NOW + timedelta(minutes=30)
SCHEDULED_AT = NOW + timedelta(minutes=10)
DEADLINE_A = NOW + timedelta(hours=1)
DEADLINE_B = NOW + timedelta(hours=2)
DEADLINE_C = NOW + timedelta(hours=3)
LEASE_UNTIL = NOW + timedelta(minutes=45)

SHA_A = "a" * 64
INPUT_REF = "runs/run-1/research/candidate-1.json"

LEASE_OWNER = "worker-scan-1"
CLAIM_TOKEN = "claim-scan-4f2a"
SECOND_TOKEN = "claim-scan-9e31"
DEADLINE_OCCURRENCE = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)
DEADLINE_TASK = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.TASK
)
TRANSIENT_TASK = ErrorClassification(
    error_class=ErrorClass.TRANSIENT, error_scope=ErrorScope.TASK
)

SELECTION_COLUMNS = frozenset(
    {
        "id",
        "idempotency_key",
        "fingerprint",
        "request_json",
        "outcome",
        "event_id",
        "recorded_at",
    }
)

SECRETS = (
    "sel-secret-9f",
    "key-secret-4a2b",
    "tok-secret-77",
    "worker-secret-31",
)


def _identity(
    job_id: str = "job-a",
    idempotency_key: str | None = None,
) -> JobIdentity:
    return JobIdentity(
        job_id=job_id,
        job_type="t2.research",
        subject_type=JobSubjectType.CANDIDATE,
        subject_id=f"candidate-{job_id}",
        idempotency_key=idempotency_key or f"idem-{job_id}",
    )


def _scheduled_job(
    job_id: str = "job-a",
    *,
    scheduled_at: datetime = SCHEDULED_AT,
    deadline_at: datetime = DEADLINE_A,
    max_attempts: int = 3,
    **overrides,
) -> DomainJob:
    fields = {
        "identity": _identity(job_id),
        "status": JobStatus.SCHEDULED,
        "scheduled_at": scheduled_at,
        "deadline_at": deadline_at,
        "attempt_count": 0,
        "max_attempts": max_attempts,
        "input_ref": INPUT_REF,
        "input_hash": SHA_A,
        "created_at": NOW - timedelta(minutes=5),
    }
    fields.update(overrides)
    return DomainJob(**fields)


def _claim_command(
    key: str,
    *,
    attempt: int = 0,
    occurred_at: datetime = SCAN_AT,
    lease_until: datetime = LEASE_UNTIL,
    token: str = CLAIM_TOKEN,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        lease_owner=LEASE_OWNER,
        claim_token=token,
        lease_until=lease_until,
    )


def _selection_request(
    key: str = "sel-1",
    *,
    occurred_at: datetime = SCAN_AT,
    lease_until: datetime = LEASE_UNTIL,
    lease_owner: str = LEASE_OWNER,
    claim_token: str = CLAIM_TOKEN,
    classification: ErrorClassification = DEADLINE_OCCURRENCE,
) -> JobDueSelectionRequest:
    return JobDueSelectionRequest(
        idempotency_key=key,
        occurred_at=occurred_at,
        lease_owner=lease_owner,
        claim_token=claim_token,
        lease_until=lease_until,
        error_classification=classification,
    )


def _dense_cohort(repo) -> None:
    """Four due scheduled jobs, inserted in reverse selection order.

    The deterministic total order at ``SCAN_AT`` is ``job-a`` then
    ``job-c`` (deadline tie, scheduled tie, job-id tie break), then
    ``job-d`` (deadline tie, later scheduled), then ``job-b`` (later
    deadline). Insertion order is exactly reversed.
    """
    for job in (
        _scheduled_job(
            "job-b", scheduled_at=NOW + timedelta(minutes=5), deadline_at=DEADLINE_B
        ),
        _scheduled_job(
            "job-d", scheduled_at=NOW + timedelta(minutes=20), deadline_at=DEADLINE_A
        ),
        _scheduled_job("job-c", scheduled_at=SCHEDULED_AT, deadline_at=DEADLINE_A),
        _scheduled_job("job-a", scheduled_at=SCHEDULED_AT, deadline_at=DEADLINE_A),
    ):
        repo.create(job)


def _open(tmp_path: Path, name: str = "v3-selection.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _downgrade_to_v5(path: Path) -> Path:
    """Leave an exact v5 store: no selection ledger table."""
    _mutate(
        path,
        "DELETE FROM v3_schema_migrations WHERE version >= 6",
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
    )
    return path


def _ledger(path: Path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            (row[0], row[1])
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


def _dump_jobs(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row) for row in conn.execute("SELECT * FROM jobs ORDER BY job_id")
        ]
    finally:
        conn.close()


def _dump_events(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT * FROM job_transition_events ORDER BY job_id, sequence"
            )
        ]
    finally:
        conn.close()


def _selection_rows(store: CandidateStore) -> list[tuple]:
    return [
        tuple(row)
        for row in store.conn.execute(
            "SELECT idempotency_key, fingerprint, outcome, event_id "
            "FROM job_due_selections ORDER BY id"
        )
    ]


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


# -- fresh v6 ledger shape -----------------------------------------------------


def test_fresh_store_initializes_the_selection_ledger_shape(tmp_path):
    with _open(tmp_path) as store:
        assert V3_SCHEMA_VERSION == 15
        repo = store.job_repository()
        repo.create(_scheduled_job())

        columns = {
            str(row[1])
            for row in store.conn.execute("PRAGMA table_info(job_due_selections)")
        }
        assert columns == SELECTION_COLUMNS

        pk = [
            str(row[1])
            for row in store.conn.execute("PRAGMA table_info(job_due_selections)")
            if int(row[5]) > 0
        ]
        assert pk == ["id"]

        unique = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute("PRAGMA index_list(job_due_selections)")
            if row[2]
        }
        # The globally unique selection key and the unique nullable event
        # reference: one transition event can back at most one selection.
        assert ("idempotency_key",) in unique
        assert ("event_id",) in unique

        fk = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in store.conn.execute(
                "PRAGMA foreign_key_list(job_due_selections)"
            )
        }
        assert ("event_id", "job_transition_events", "id") in fk

        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM job_due_selections"
            ).fetchone()[0]
            == 0
        )
        assert _ledger(store.path) == FULL_LEDGER


def test_selection_ledger_check_constraints_reject_invalid_writes(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-a", _claim_command("k-claim"))
        event_id = store.conn.execute(
            "SELECT id FROM job_transition_events WHERE job_id = 'job-a'"
        ).fetchone()[0]
        request_json = json.dumps({"$schema": "placeholder"})
        base = {
            "idempotency_key": "sel-1",
            "fingerprint": "f" * 64,
            "request_json": request_json,
            "outcome": "none",
            "event_id": None,
            "recorded_at": format_utc(NOW),
        }

        def insert(**overrides):
            row = dict(base)
            row.update(overrides)
            store.conn.execute(
                "INSERT INTO job_due_selections (idempotency_key, "
                "fingerprint, request_json, outcome, event_id, recorded_at) "
                "VALUES (:idempotency_key, :fingerprint, :request_json, "
                ":outcome, :event_id, :recorded_at)",
                row,
            )

        statements = [
            {"outcome": "bogus"},
            # The exact outcome/reference pairing: a none outcome
            # references no event and a non-empty outcome references one.
            {"outcome": "none", "event_id": event_id},
            {"outcome": "claimed"},
            {"outcome": "expired"},
            {"fingerprint": "NOTHEX"},
            {"fingerprint": "F" * 64},
            # The event reference is a real foreign key.
            {"idempotency_key": "sel-2", "outcome": "claimed", "event_id": 9999},
        ]
        for overrides in statements:
            with pytest.raises(sqlite3.IntegrityError):
                insert(**overrides)
        # One valid empty row lands; the globally unique selection key
        # and the unique event reference then each reject a reuse.
        insert()
        with pytest.raises(sqlite3.IntegrityError):
            # The selection key is globally unique on this surface.
            insert(outcome="claimed", event_id=event_id)
        insert(idempotency_key="sel-3", outcome="claimed", event_id=event_id)
        with pytest.raises(sqlite3.IntegrityError):
            # One transition event backs at most one recorded selection.
            insert(idempotency_key="sel-4", outcome="expired", event_id=event_id)
        assert len(_selection_rows(store)) == 2


def test_required_selection_shapes_are_validated_on_reopen(tmp_path):
    cases = {
        "missing-table": ("DROP TABLE job_due_selections",),
        "reshaped-columns": (
            "DROP TABLE job_due_selections",
            "CREATE TABLE job_due_selections (id INTEGER PRIMARY KEY, "
            "idempotency_key TEXT NOT NULL UNIQUE)",
        ),
        "dropped-event-unique": (
            "DROP TABLE job_due_selections",
            """
            CREATE TABLE job_due_selections (
              id INTEGER PRIMARY KEY,
              idempotency_key TEXT NOT NULL UNIQUE,
              fingerprint TEXT NOT NULL,
              request_json TEXT NOT NULL,
              outcome TEXT NOT NULL,
              event_id INTEGER REFERENCES job_transition_events(id),
              recorded_at TEXT NOT NULL
            )
            """,
        ),
        "dropped-fk": (
            "DROP TABLE job_due_selections",
            """
            CREATE TABLE job_due_selections (
              id INTEGER PRIMARY KEY,
              idempotency_key TEXT NOT NULL UNIQUE,
              fingerprint TEXT NOT NULL,
              request_json TEXT NOT NULL,
              outcome TEXT NOT NULL,
              event_id INTEGER UNIQUE,
              recorded_at TEXT NOT NULL
            )
            """,
        ),
        "partial-unique-key": (
            "DROP TABLE job_due_selections",
            """
            CREATE TABLE job_due_selections (
              id INTEGER PRIMARY KEY,
              idempotency_key TEXT NOT NULL,
              fingerprint TEXT NOT NULL,
              request_json TEXT NOT NULL,
              outcome TEXT NOT NULL,
              event_id INTEGER UNIQUE REFERENCES job_transition_events(id),
              recorded_at TEXT NOT NULL
            )
            """,
            "CREATE UNIQUE INDEX idx_partial_key ON job_due_selections("
            "idempotency_key) WHERE outcome = 'none'",
        ),
    }
    for name, statements in cases.items():
        path = tmp_path / f"{name}.db"
        with _open(tmp_path, f"{name}.db"):
            pass
        _mutate(path, *statements)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema"


# -- v5 -> v6 migration ---------------------------------------------------------


def test_exact_v5_store_upgrades_to_v6_preserving_rows(tmp_path):
    path = tmp_path / "migrate.db"
    with _open(tmp_path, "migrate.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job("job-a"))
        repo.create(_scheduled_job("job-b", deadline_at=DEADLINE_B))
        repo.apply_transition("job-b", _claim_command("k-claim"))

    _downgrade_to_v5(path)
    assert "job_due_selections" not in _table_names(path)
    assert _ledger(path) == FULL_LEDGER[:5]

    jobs_before = _dump_jobs(path)
    events_before = _dump_events(path)
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "job_due_selections" in _table_names(path)
        assert _dump_jobs(path) == jobs_before
        assert _dump_events(path) == events_before

    # An exact v6 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_v5_to_v6_migration_rolls_back_ddl_and_ledger_together(tmp_path):
    path = tmp_path / "rollback.db"
    with _open(tmp_path, "rollback.db"):
        pass
    _downgrade_to_v5(path)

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

    # The failed migration wrote neither the table nor the ledger row.
    assert "job_due_selections" not in _table_names(path)
    assert _ledger(path) == FULL_LEDGER[:5]
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER
        assert "job_due_selections" in _table_names(path)


def test_partial_v6_shape_with_lower_ledgers_rejected(tmp_path):
    # A v5 ledger already carrying the v6-owned table is an ambiguous
    # partial future generation: rejected before any write.
    path = tmp_path / "partial-v5.db"
    with _open(tmp_path, "partial-v5.db"):
        pass
    _downgrade_to_v5(path)
    _mutate(
        path,
        "CREATE TABLE job_due_selections (id INTEGER PRIMARY KEY, "
        "idempotency_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL, "
        "request_json TEXT NOT NULL, outcome TEXT NOT NULL, event_id INTEGER, "
        "recorded_at TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == FULL_LEDGER[:5]

    # A far-lower ledger carrying the v6 table is equally rejected before
    # any lower migration commits.
    path = tmp_path / "partial-v1.db"
    with _open(tmp_path, "partial-v1.db"):
        pass
    _mutate(
        path,
        "DELETE FROM v3_schema_migrations WHERE version >= 2",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
        "DROP TABLE jobs",
        "CREATE TABLE job_due_selections (id INTEGER PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == [(1, "candidate-store-v1")]


def test_concurrent_exact_v5_upgrades_both_opens_succeed(tmp_path, monkeypatch):
    path = tmp_path / "race.db"
    with _open(tmp_path, "race.db"):
        pass
    _downgrade_to_v5(path)

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-a") is None
        finally:
            state["injecting"] = False
        # The stale observation this opener actually made.
        return [
            schema_module.V3_MIGRATION_V1,
            schema_module.V3_MIGRATION_V2,
            schema_module.V3_MIGRATION_V3,
            schema_module.V3_MIGRATION_V4,
            schema_module.V3_MIGRATION_V5,
        ]

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 6"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0] == 15
        )
    finally:
        conn.close()

    # A third open of the single exact current generation is a no-op.
    with CandidateStore.open(path):
        pass


def test_v6_store_fences_older_binaries_and_a_newer_ledger_fences_this_one(
    tmp_path, monkeypatch
):
    path = tmp_path / "fence.db"
    with _open(tmp_path, "fence.db"):
        pass

    # A v6 store opened by an older binary — a pre-C2a binary that
    # only knows v6, a pre-C3c binary that only knows v5, or older —
    # is rejected as a newer schema and never mutated.
    for known_version in (3, 4, 5, 6):
        monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", known_version)
        monkeypatch.setattr(
            schema_module,
            "V3_LEDGER_HISTORY",
            schema_module.V3_LEDGER_HISTORY[:known_version],
        )
        try:
            with pytest.raises(V3StoreIdentityError) as excinfo:
                CandidateStore.open(path)
            assert excinfo.value.reason == "newer_schema"
        finally:
            monkeypatch.undo()
        assert _ledger(path)[-1] == (
            (
                15,
                "daily-review-sidecar-prepare-task-binding-evidence-v1",
            )
        )

    # A future v9 ledger equally fences this binary.
    _mutate(
        path,
        "INSERT INTO v3_schema_migrations(version, name, applied_at) "
        "VALUES (16, 'future', '2027-01-01T00:00:00Z')",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "newer_schema"


def test_exact_v6_reopen_is_a_noop(tmp_path):
    path = tmp_path / "reopen.db"
    with _open(tmp_path, "reopen.db") as store:
        store.job_repository().create(_scheduled_job())

    def ledger_with_timestamps():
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

    first = ledger_with_timestamps()
    with CandidateStore.open(path) as store:
        assert ledger_with_timestamps() == first
        assert store.job_repository().get("job-a") is not None
    assert ledger_with_timestamps() == first


# -- the frozen selection request -----------------------------------------------


def test_selection_request_construction_is_strict():
    request = _selection_request()
    assert request.idempotency_key == "sel-1"
    assert request.occurred_at == SCAN_AT
    assert request.lease_until == LEASE_UNTIL
    assert request.error_classification == DEADLINE_OCCURRENCE

    # Non-empty text, real UTC datetimes, and the exact classification
    # class are required; the scope stays caller evidence.
    non_utc = SCAN_AT.replace(tzinfo=timezone(timedelta(hours=2)))
    for bad in (
        {"idempotency_key": ""},
        {"idempotency_key": "  "},
        {"lease_owner": ""},
        {"claim_token": ""},
        {"occurred_at": datetime(2026, 9, 10, tzinfo=None)},
        {"occurred_at": non_utc},
        {"lease_until": datetime(2026, 9, 10, tzinfo=None)},
        {"lease_until": non_utc},
        {"error_classification": "deadline_expired"},
        {
            "error_classification": ErrorClassification(
                error_class=ErrorClass.TRANSIENT, error_scope=ErrorScope.TASK
            )
        },
        # The request's lease must be strictly after the occurrence.
        {"lease_until": SCAN_AT},
        {"lease_until": SCAN_AT - MICROSECOND},
    ):
        with pytest.raises(ValueError):
            JobDueSelectionRequest(**{**_selection_request_fields(), **bad})

    # One microsecond after the occurrence is the earliest lease the
    # request accepts, and any scope is caller evidence.
    JobDueSelectionRequest(
        **{**_selection_request_fields(), "lease_until": SCAN_AT + MICROSECOND}
    )
    JobDueSelectionRequest(
        **{**_selection_request_fields(), "error_classification": DEADLINE_TASK}
    )


def _selection_request_fields() -> dict:
    request = _selection_request()
    return {
        "idempotency_key": request.idempotency_key,
        "occurred_at": request.occurred_at,
        "lease_owner": request.lease_owner,
        "claim_token": request.claim_token,
        "lease_until": request.lease_until,
        "error_classification": request.error_classification,
    }


def test_selection_request_failures_are_secret_safe():
    # A request whose carried values are secrets fails on a different
    # field: the fixed rejection text and every traceback rendering of
    # it must not echo any of the carried secrets.
    fields = _selection_request_fields()
    fields.update(
        idempotency_key="sel-secret-9f",
        claim_token="tok-secret-77",
        lease_owner="worker-secret-31",
    )
    fields["error_classification"] = ErrorClassification(
        error_class=ErrorClass.TRANSIENT, error_scope=ErrorScope.TASK
    )
    with pytest.raises(ValueError) as excinfo:
        JobDueSelectionRequest(**fields)
    rendered = "".join(traceback.format_exception(excinfo.value))
    for secret in SECRETS:
        assert secret not in str(excinfo.value)
        assert secret not in rendered


# -- the pure eligibility predicate --------------------------------------------


def test_eligibility_predicate_covers_every_status_and_boundary():
    eligible_at_deadline = _scheduled_job()  # scheduled, attempt 0
    assert is_due_selection_eligible(eligible_at_deadline, SCAN_AT)

    # Not yet scheduled: equality is due, one microsecond before is not.
    assert not is_due_selection_eligible(
        eligible_at_deadline, SCHEDULED_AT - MICROSECOND
    )
    assert is_due_selection_eligible(eligible_at_deadline, SCHEDULED_AT)

    # Deadline: equality expires, one microsecond before may claim.
    assert is_due_selection_eligible(eligible_at_deadline, DEADLINE_A - MICROSECOND)
    assert is_due_selection_eligible(eligible_at_deadline, DEADLINE_A)

    # Claimed/running before the deadline are never eligible, even with
    # an expired lease; at the deadline they become expiration-eligible.
    for status in (JobStatus.CLAIMED, JobStatus.RUNNING):
        leased = _leased_job(status=status)
        assert not is_due_selection_eligible(leased, SCAN_AT)
        assert not is_due_selection_eligible(leased, DEADLINE_A - MICROSECOND)
        assert is_due_selection_eligible(leased, DEADLINE_A)

    # Terminal statuses are never eligible.
    for terminal in _terminal_jobs():
        assert not is_due_selection_eligible(terminal, terminal.deadline_at)
        assert not is_due_selection_eligible(
            terminal, terminal.deadline_at + timedelta(hours=1)
        )

    # A scheduled row with an exhausted attempt budget is not claimable
    # and waits untouched until its deadline, when it expires.
    exhausted = _scheduled_job(max_attempts=1, attempt_count=1)
    assert not is_due_selection_eligible(exhausted, SCAN_AT)
    assert is_due_selection_eligible(exhausted, DEADLINE_A)

    # The total-order key is exactly (deadline, scheduled, job id).
    job = _scheduled_job("job-z")
    assert due_selection_order_key(job) == (DEADLINE_A, SCHEDULED_AT, "job-z")


def _leased_job(
    *,
    status: JobStatus,
    job_id: str = "job-x",
    deadline_at: datetime = DEADLINE_A,
) -> DomainJob:
    return _scheduled_job(
        job_id,
        deadline_at=deadline_at,
        status=status,
        attempt_count=1,
        lease_owner=LEASE_OWNER,
        claim_token=CLAIM_TOKEN,
        lease_until=NOW + timedelta(minutes=35),
        started_at=NOW + timedelta(minutes=29) if status is JobStatus.RUNNING else None,
    )


def _terminal_jobs() -> list[DomainJob]:
    completed = _scheduled_job(
        "job-done",
        status=JobStatus.COMPLETED,
        attempt_count=1,
        output_ref="runs/run-1/out.json",
        output_hash="b" * 64,
        completed_at=NOW + timedelta(minutes=29),
    )
    failed = _scheduled_job(
        "job-failed",
        status=JobStatus.FAILED,
        attempt_count=1,
        error_classification=DEADLINE_OCCURRENCE,
        completed_at=NOW + timedelta(minutes=29),
    )
    expired = _scheduled_job(
        "job-expired",
        status=JobStatus.EXPIRED,
        attempt_count=1,
        error_classification=DEADLINE_OCCURRENCE,
        completed_at=NOW + timedelta(minutes=29),
    )
    return [completed, failed, expired]


def _build_terminal_rows(repo) -> None:
    """Drive three jobs to each terminal status through the lifecycle.

    ``create`` accepts only initially reachable scheduled snapshots,
    so terminal neighbours in a store are built by real transitions.
    """
    repo.create(_scheduled_job("job-done"))
    repo.apply_transition("job-done", _claim_command("k-c1", token=CLAIM_TOKEN))
    repo.apply_transition(
        "job-done",
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="k-s1",
            expected_attempt_count=1,
            occurred_at=SCAN_AT + timedelta(minutes=1),
            claim_token=CLAIM_TOKEN,
        ),
    )
    repo.apply_transition(
        "job-done",
        JobTransition(
            kind=JobTransitionKind.COMPLETE,
            idempotency_key="k-done",
            expected_attempt_count=1,
            occurred_at=SCAN_AT + timedelta(minutes=2),
            claim_token=CLAIM_TOKEN,
            output_ref="runs/run-1/out.json",
            output_hash="b" * 64,
        ),
    )

    repo.create(_scheduled_job("job-failed"))
    repo.apply_transition("job-failed", _claim_command("k-c2", token=CLAIM_TOKEN))
    repo.apply_transition(
        "job-failed",
        JobTransition(
            kind=JobTransitionKind.FAIL,
            idempotency_key="k-fail",
            expected_attempt_count=1,
            occurred_at=SCAN_AT + timedelta(minutes=2),
            claim_token=CLAIM_TOKEN,
            error_classification=TRANSIENT_TASK,
        ),
    )

    repo.create(_scheduled_job("job-expired"))
    repo.apply_transition("job-expired", _claim_command("k-c3", token=CLAIM_TOKEN))
    repo.apply_transition(
        "job-expired",
        JobTransition(
            kind=JobTransitionKind.EXPIRE,
            idempotency_key="k-exp",
            expected_attempt_count=1,
            occurred_at=DEADLINE_A,
            error_classification=DEADLINE_OCCURRENCE,
        ),
    )


# -- due_jobs: the read-only snapshot scan ---------------------------------------


def test_due_jobs_returns_eligible_jobs_in_total_order(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)
        # Non-eligible neighbours: not yet scheduled, terminal (built
        # through the lifecycle, since create accepts only fresh
        # scheduled snapshots), claimed pre-deadline with an expired
        # lease, and a future-scheduled row.
        repo.create(
            _scheduled_job(
                "job-future",
                scheduled_at=NOW + timedelta(hours=4),
                deadline_at=NOW + timedelta(hours=6),
            )
        )
        _build_terminal_rows(repo)
        repo.create(_scheduled_job("job-leased"))
        repo.apply_transition(
            "job-leased",
            _claim_command(
                "k-lease", lease_until=NOW + timedelta(minutes=35)
            ),
        )

        due = repo.due_jobs(SCAN_AT)
        assert [job.identity.job_id for job in due] == [
            "job-a",
            "job-c",
            "job-d",
            "job-b",
        ]
        # The scan mutates nothing and grants no ownership.
        assert not store.conn.in_transaction
        assert repo.get("job-a").status is JobStatus.SCHEDULED


def test_due_jobs_time_boundaries_and_status_coverage(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)
        job_b_scheduled = NOW + timedelta(minutes=5)

        assert [job.identity.job_id for job in repo.due_jobs(NOW)] == []
        # One microsecond before the earliest schedule nothing is due;
        # at it exactly, the earliest-scheduled row is.
        assert [
            job.identity.job_id for job in repo.due_jobs(job_b_scheduled - MICROSECOND)
        ] == []
        assert [job.identity.job_id for job in repo.due_jobs(job_b_scheduled)] == [
            "job-b"
        ]
        assert [job.identity.job_id for job in repo.due_jobs(SCHEDULED_AT)] == [
            "job-a",
            "job-c",
            "job-b",
        ]
        # At the first deadline the expired rows outrank every claim:
        # job-b is still claimable but ranks after the deadline tie.
        assert [job.identity.job_id for job in repo.due_jobs(DEADLINE_A)] == [
            "job-a",
            "job-c",
            "job-d",
            "job-b",
        ]
        assert [job.identity.job_id for job in repo.due_jobs(DEADLINE_C)] == [
            "job-a",
            "job-c",
            "job-d",
            "job-b",
        ]


def test_due_jobs_orders_by_decoded_datetimes_not_canonical_text(tmp_path):
    # Canonical UTC spellings drop the fractional part at an exact
    # second, so ".000001Z" sorts before "Z" lexicographically while its
    # datetime is one microsecond later: a SQLite text ordering of these
    # columns would invert the rows. The selection authority must decode
    # and order datetimes.
    assert format_utc(DEADLINE_A) == "2026-09-10T01:00:00Z"
    assert format_utc(DEADLINE_A + MICROSECOND) == "2026-09-10T01:00:00.000001Z"
    assert format_utc(DEADLINE_A) > format_utc(DEADLINE_A + MICROSECOND)

    with _open(tmp_path, "adversarial-text.db") as store:
        repo = store.job_repository()
        for job in (
            _scheduled_job(
                "job-sched-micro",
                scheduled_at=SCHEDULED_AT + MICROSECOND,
                deadline_at=DEADLINE_B,
            ),
            _scheduled_job(
                "job-sched-second", scheduled_at=SCHEDULED_AT, deadline_at=DEADLINE_B
            ),
            _scheduled_job(
                "job-dead-micro",
                scheduled_at=NOW + timedelta(minutes=5),
                deadline_at=DEADLINE_A + MICROSECOND,
            ),
            _scheduled_job(
                "job-dead-second",
                scheduled_at=NOW + timedelta(minutes=5),
                deadline_at=DEADLINE_A,
            ),
        ):
            repo.create(job)

        # The persisted canonical texts genuinely sort inversely to the
        # datetime order on both ordering columns, so only decoded
        # datetimes can produce the contract's total order below.
        deadline_text = {
            row[0]: row[1]
            for row in store.conn.execute("SELECT job_id, deadline_at FROM jobs")
        }
        assert deadline_text["job-dead-second"] > deadline_text["job-dead-micro"]
        scheduled_text = {
            row[0]: row[1]
            for row in store.conn.execute("SELECT job_id, scheduled_at FROM jobs")
        }
        assert scheduled_text["job-sched-second"] > scheduled_text["job-sched-micro"]

        expected = [
            "job-dead-second",
            "job-dead-micro",
            "job-sched-second",
            "job-sched-micro",
        ]
        assert [job.identity.job_id for job in repo.due_jobs(SCAN_AT)] == expected
        drained = [
            repo.select_due(_selection_request(f"sel-{index}")).job.identity.job_id
            for index in range(1, 5)
        ]
        assert drained == expected


def test_due_jobs_argument_guards(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        with pytest.raises(ValueError):
            repo.due_jobs(datetime(2026, 9, 10, tzinfo=None))
        with pytest.raises(ValueError):
            repo.due_jobs(SCAN_AT.replace(tzinfo=timezone(timedelta(hours=2))))
        with pytest.raises(ValueError):
            repo.due_jobs("2026-09-10T00:30:00Z")
        assert not store.conn.in_transaction


def test_due_jobs_scan_fails_closed_on_any_corrupt_row(tmp_path):
    # A corrupt status/timestamp cannot disappear from the authority
    # scan through a SQL predicate: every persisted row is strictly
    # reconstructed before eligibility is decided — even a row that
    # would never be eligible.
    path = tmp_path / "corrupt-scan.db"
    with _open(tmp_path, "corrupt-scan.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.create(
            _scheduled_job(
                "job-future",
                scheduled_at=NOW + timedelta(hours=4),
                deadline_at=NOW + timedelta(hours=6),
            )
        )
    _mutate(
        path,
        "UPDATE jobs SET scheduled_at = '2026-09-10T04:00:00+02:00' "
        "WHERE job_id = 'job-future'",
    )
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        with pytest.raises(JobSnapshotCorruption):
            repo.due_jobs(SCAN_AT)

    path = tmp_path / "corrupt-time.db"
    with _open(tmp_path, "corrupt-time.db") as store:
        store.job_repository().create(_scheduled_job())
    _mutate(
        path,
        "UPDATE jobs SET deadline_at = '2026-09-10T01:00:00+02:00' "
        "WHERE job_id = 'job-a'",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises(JobSnapshotCorruption):
            store.job_repository().due_jobs(SCAN_AT)


def test_due_jobs_validates_the_chain_of_every_returned_row(tmp_path):
    path = tmp_path / "corrupt-chain.db"
    with _open(tmp_path, "corrupt-chain.db") as store:
        repo = store.job_repository()
        _dense_cohort(repo)
    # An eligible row whose event chain drifted fails the read-only scan.
    _mutate(
        path,
        "INSERT INTO job_transition_events (schema_version, job_id, sequence, "
        "idempotency_key, fingerprint, prior_job_json, command_json, result_json, "
        "prior_status, result_status, prior_attempt_count, result_attempt_count, "
        "recorded_at) VALUES (1, 'job-a', 1, 'k', '" + "f" * 64 + "', '{}', "
        "'{}', '{}', 'scheduled', 'claimed', 0, 1, '2026-09-10T00:00:00Z')",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().due_jobs(SCAN_AT)

    # A chain drift on an ineligible row does not fail the scan: only
    # returned rows are authority-bearing for the read.
    path = tmp_path / "corrupt-chain-ineligible.db"
    with _open(tmp_path, "corrupt-chain-ineligible.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.create(
            _scheduled_job(
                "job-future",
                scheduled_at=NOW + timedelta(hours=4),
                deadline_at=NOW + timedelta(hours=6),
            )
        )
        repo.apply_transition(
            "job-future",
            _claim_command(
                "k-future",
                occurred_at=NOW + timedelta(hours=4, minutes=1),
                lease_until=NOW + timedelta(hours=4, minutes=30),
            ),
        )
    _mutate(
        path,
        "DELETE FROM job_transition_events WHERE job_id = 'job-future'",
    )
    with CandidateStore.open(path) as store:
        due = store.job_repository().due_jobs(SCAN_AT)
        assert [job.identity.job_id for job in due] == ["job-a"]


# -- select_due: atomic cross-row selection --------------------------------------


def test_select_due_claims_the_earliest_due_scheduled_job(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)
        prior = repo.get("job-a")

        request = _selection_request("sel-1")
        result = repo.select_due(request)

        assert isinstance(result, JobTransitionResult)
        # The recorded result is exactly the kernel's over the selected
        # snapshot's current attempt count, with the request key as the
        # per-job command key.
        assert result == apply_job_transition(prior, _claim_command("sel-1"))
        assert result.prior_status is JobStatus.SCHEDULED
        assert result.result_status is JobStatus.CLAIMED
        assert result.result_attempt_count == 1
        assert result.job.claim_token == CLAIM_TOKEN
        assert result.job.lease_until == LEASE_UNTIL
        assert result.kind is JobTransitionKind.CLAIM
        assert repo.get("job-a") == result.job
        # Immutable fields pass through untouched.
        assert result.job.identity == prior.identity
        assert result.job.scheduled_at == prior.scheduled_at
        assert result.job.deadline_at == prior.deadline_at
        assert result.job.input_ref == prior.input_ref

        events = repo.events("job-a")
        assert len(events) == 1
        assert events[0].command.idempotency_key == "sel-1"
        assert events[0].result == result

        rows = _selection_rows(store)
        assert len(rows) == 1
        assert rows[0][:3] == (
            "sel-1",
            job_due_selection_semantic_fingerprint(request),
            "claimed",
        )
        assert rows[0][3] == 1  # the one transition event of this store
        # Every other cohort row is untouched.
        assert repo.get("job-b").status is JobStatus.SCHEDULED


def test_select_due_expires_an_overdue_winner(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)

        request = _selection_request(
            "sel-e", occurred_at=DEADLINE_A, lease_until=DEADLINE_C
        )
        result = repo.select_due(request)

        assert result.kind is JobTransitionKind.EXPIRE
        assert result.prior_status is JobStatus.SCHEDULED
        assert result.result_status is JobStatus.EXPIRED
        assert result.job.identity.job_id == "job-a"
        assert result.job.claim_token is None
        assert result.job.error_classification == DEADLINE_OCCURRENCE
        events = repo.events("job-a")
        assert len(events) == 1
        assert events[0].command.error_classification == DEADLINE_OCCURRENCE
        assert _selection_rows(store) == [
            ("sel-e", job_due_selection_semantic_fingerprint(request), "expired", 1)
        ]

        # The next selection reloads committed truth and expires the next
        # overdue row, never re-touching the terminal one.
        second = repo.select_due(_selection_request(
            "sel-e2", occurred_at=DEADLINE_A, lease_until=DEADLINE_C
        ))
        assert second.job.identity.job_id == "job-c"
        assert second.kind is JobTransitionKind.EXPIRE


def test_select_due_empty_scan_records_a_durable_none_outcome(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(
            _scheduled_job(
                "job-future",
                scheduled_at=NOW + timedelta(hours=4),
                deadline_at=NOW + timedelta(hours=6),
            )
        )

        request = _selection_request("sel-n")
        assert repo.select_due(request) is None

        rows = _selection_rows(store)
        assert rows == [
            ("sel-n", job_due_selection_semantic_fingerprint(request), "none", None)
        ]
        assert repo.get("job-future").status is JobStatus.SCHEDULED
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM job_transition_events"
            ).fetchone()[0]
            == 0
        )

        # The empty outcome is replayable and never rescans: a job that
        # becomes due later does not turn the same key into a selection.
        repo.create(_scheduled_job("job-late"))
        assert repo.select_due(request) is None
        assert len(_selection_rows(store)) == 1
        assert repo.get("job-late").status is JobStatus.SCHEDULED
        # A fresh key selects the newly due row.
        selected = repo.select_due(_selection_request("sel-2"))
        assert selected.job.identity.job_id == "job-late"


def test_select_due_equality_and_microsecond_boundaries(tmp_path):
    # One microsecond before the schedule: an exact empty outcome.
    with _open(tmp_path, "boundary-sched.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        request = _selection_request("sel-b", occurred_at=SCHEDULED_AT - MICROSECOND)
        assert repo.select_due(request) is None
        assert _selection_rows(store) == [
            ("sel-b", job_due_selection_semantic_fingerprint(request), "none", None)
        ]

    # At the schedule: due and claimed.
    with _open(tmp_path, "boundary-due.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        result = repo.select_due(_selection_request("sel-b", occurred_at=SCHEDULED_AT))
        assert result.kind is JobTransitionKind.CLAIM
        assert result.job.lease_until == LEASE_UNTIL

    # One microsecond before the deadline: still a claim.
    with _open(tmp_path, "boundary-claim.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        result = repo.select_due(
            _selection_request(
                "sel-b", occurred_at=DEADLINE_A - MICROSECOND, lease_until=DEADLINE_A
            )
        )
        assert result.kind is JobTransitionKind.CLAIM
        assert result.job.lease_until == DEADLINE_A

    # At the deadline: expire, never claim — even though the request
    # carries a complete claim lease triple.
    with _open(tmp_path, "boundary-expire.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        result = repo.select_due(_selection_request(
                "sel-b", occurred_at=DEADLINE_A, lease_until=DEADLINE_C
            ))
        assert result.kind is JobTransitionKind.EXPIRE
        assert result.job.status is JobStatus.EXPIRED


def test_select_due_drains_a_reversed_dense_cohort_deterministically(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)
        expected = ["job-a", "job-c", "job-d", "job-b"]
        drained = [
            repo.select_due(_selection_request(f"sel-{index}")).job.identity.job_id
            for index in range(1, 5)
        ]
        assert drained == expected
        # One further selection finds nothing left: every cohort row is
        # claimed before its deadline.
        assert repo.select_due(_selection_request("sel-5")) is None
        assert len(_selection_rows(store)) == 5


def test_select_due_earliest_winner_lease_mismatch_fails_closed(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)

        # The lease exceeds the earliest winner job-a's immutable
        # deadline but would fit job-b's later one: the entire operation
        # fails closed and a later row is never substituted.
        request = _selection_request(
            "sel-x", lease_until=DEADLINE_A + timedelta(minutes=5)
        )
        assert request.lease_until <= DEADLINE_B
        with pytest.raises(TransitionInvariantRejection):
            repo.select_due(request)

        # Nothing was written on any side.
        assert len(_selection_rows(store)) == 0
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM job_transition_events"
            ).fetchone()[0]
            == 0
        )
        for job_id in ("job-a", "job-b", "job-c", "job-d"):
            assert repo.get(job_id).status is JobStatus.SCHEDULED
        assert not store.conn.in_transaction
        # The store stays usable and still selects the same head.
        assert (
            repo.select_due(_selection_request("sel-ok")).job.identity.job_id
            == "job-a"
        )


def test_select_due_argument_guard(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        with pytest.raises(TypeError):
            repo.select_due("sel-1")
        with pytest.raises(TypeError):
            repo.select_due(None)
        assert not store.conn.in_transaction


# -- select_due: replay and conflict ---------------------------------------------


def test_select_due_exact_replay_of_claimed_expired_and_none(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())

        claim_request = _selection_request("sel-1")
        claim = repo.select_due(claim_request)
        assert claim.result_status is JobStatus.CLAIMED

        # Exact replay returns the original result with no write, before
        # and after later advancement of the same job.
        assert repo.select_due(claim_request) == claim
        repo.apply_transition(
            "job-a",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="k-start",
                expected_attempt_count=1,
                occurred_at=SCAN_AT + timedelta(minutes=1),
                claim_token=CLAIM_TOKEN,
            ),
        )
        assert repo.select_due(claim_request) == claim
        assert len(repo.events("job-a")) == 2
        assert len(_selection_rows(store)) == 1

        # The expired outcome replays exactly the same way.
        repo.create(_scheduled_job("job-e", deadline_at=DEADLINE_B))
        expire_request = _selection_request(
            "sel-e", occurred_at=DEADLINE_B, lease_until=DEADLINE_C
        )
        expired = repo.select_due(expire_request)
        assert expired.kind is JobTransitionKind.EXPIRE
        assert repo.select_due(expire_request) == expired
        assert len(_selection_rows(store)) == 2

        # The none outcome replays as the original None even after later
        # job creation made work due.
        repo.create(
            _scheduled_job(
                "job-future",
                scheduled_at=NOW + timedelta(hours=4),
                deadline_at=NOW + timedelta(hours=6),
            )
        )
        none_request = _selection_request("sel-n", occurred_at=NOW)
        assert repo.select_due(none_request) is None
        repo.create(_scheduled_job("job-late"))
        assert repo.select_due(none_request) is None
        assert len(_selection_rows(store)) == 3


def test_select_due_conflicts_on_every_semantic_request_field(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        request = _selection_request("sel-1")
        original = repo.select_due(request)
        rows_before = _selection_rows(store)

        variations = (
            {"occurred_at": SCAN_AT + MICROSECOND},
            {"lease_owner": "worker-rival"},
            {"claim_token": SECOND_TOKEN},
            {"lease_until": LEASE_UNTIL + MICROSECOND},
            {"classification": DEADLINE_TASK},
        )
        for variation in variations:
            with pytest.raises(JobDueSelectionConflict):
                repo.select_due(_selection_request("sel-1", **variation))
            # Nothing was written and the original outcome stands.
            assert _selection_rows(store) == rows_before
            assert repo.select_due(request) == original
        assert not store.conn.in_transaction


def test_cross_job_command_key_reuse_stays_valid(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job("job-a"))
        repo.create(
            _scheduled_job(
                "job-b",
                scheduled_at=NOW + timedelta(minutes=5),
                deadline_at=DEADLINE_B,
            )
        )

        assert (
            repo.select_due(_selection_request("shared")).job.identity.job_id
            == "job-a"
        )
        # The same key remains a valid job-scoped command key on another
        # job, outside the global selection surface.
        reused = repo.apply_transition("job-b", _claim_command("shared"))
        assert reused.result_status is JobStatus.CLAIMED
        # And the selection replay still returns its own original result.
        assert (
            repo.select_due(_selection_request("shared")).job.identity.job_id
            == "job-a"
        )


def test_select_due_selection_key_colliding_with_a_taken_job_command_key(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-a", _claim_command("sel-1"))
        repo.apply_transition(
            "job-a",
            JobTransition(
                kind=JobTransitionKind.REQUEUE,
                idempotency_key="k-rq",
                expected_attempt_count=1,
                occurred_at=SCAN_AT + timedelta(minutes=1),
                claim_token=CLAIM_TOKEN,
            ),
        )
        assert repo.get("job-a").status is JobStatus.SCHEDULED

        # job-a is the winner again, but its event chain already holds a
        # command under this key: the selection surface cannot attest a
        # second transition under it, so the operation fails closed.
        with pytest.raises(JobDueSelectionConflict):
            repo.select_due(_selection_request("sel-1"))
        assert len(_selection_rows(store)) == 0
        assert len(repo.events("job-a")) == 2
        assert repo.get("job-a").status is JobStatus.SCHEDULED


# -- select_due: concurrency and failure isolation --------------------------------


def test_two_connections_compete_for_distinct_winners(tmp_path):
    path = tmp_path / "compete.db"
    store1 = CandidateStore.open(path)
    store2 = CandidateStore.open(path)
    try:
        repo1 = store1.job_repository()
        repo2 = store2.job_repository()
        repo1.create(_scheduled_job("job-a"))
        repo1.create(
            _scheduled_job(
                "job-b",
                scheduled_at=NOW + timedelta(minutes=5),
                deadline_at=DEADLINE_B,
            )
        )
        first = repo1.select_due(_selection_request("sel-1"))
        assert first.job.identity.job_id == "job-a"

        # The second connection serialized behind the committed claim,
        # reloaded committed truth, and can choose only the next
        # currently eligible row.
        second = repo2.select_due(_selection_request("sel-2"))
        assert second.job.identity.job_id == "job-b"
        assert repo2.get("job-a") == first.job
        assert [job.identity.job_id for job in repo2.due_jobs(SCAN_AT)] == []
        assert len(_selection_rows(store2)) == 2
    finally:
        store1.close()
        store2.close()


def test_concurrent_threads_on_separate_connections_commit_distinct_winners(
    tmp_path,
):
    path = tmp_path / "concurrent-selection.db"
    with _open(tmp_path, "concurrent-selection.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job("job-a"))
        repo.create(
            _scheduled_job(
                "job-b",
                scheduled_at=NOW + timedelta(minutes=5),
                deadline_at=DEADLINE_B,
            )
        )

    tokens = {"sel-1": CLAIM_TOKEN, "sel-2": SECOND_TOKEN}
    requests = {
        key: _selection_request(key, claim_token=token) for key, token in tokens.items()
    }
    # A deterministic two-writer overlap, not a scheduler race. The
    # leader signals from inside _scan_due — reached only after its
    # select_due has already acquired BEGIN IMMEDIATE — and holds its
    # write transaction until the follower's BEGIN IMMEDIATE has
    # actually been submitted to SQLite. The follower first waits for
    # the leader to hold the write lock, then a connection-local trace
    # callback signals the moment its BEGIN IMMEDIATE is submitted.
    # The callback fires at submission, before the statement can wait
    # on the lock the leader still holds, so the leader's bounded wait
    # succeeding proves SQLite serialized two genuinely competing
    # writers — one thread finishing before the other was ever
    # scheduled cannot fake it. Every wait and join is bounded: a
    # timeout fails the test rather than hanging it, and no sleep
    # participates.
    leader_holds_write_tx = threading.Event()
    follower_begin_attempted = threading.Event()
    overlap_proven = threading.Event()
    outcomes: dict[str, JobTransitionResult | BaseException] = {}
    guard = threading.Lock()

    def record(key: str, outcome: JobTransitionResult | BaseException) -> None:
        with guard:
            outcomes[key] = outcome

    def leader() -> None:
        store = CandidateStore.open(path)
        try:
            repo = store.job_repository()
            original_scan = repo._scan_due

            def holding_scan(occurred_at: datetime) -> list[DomainJob]:
                # The leader provably holds the write transaction here.
                leader_holds_write_tx.set()
                if not follower_begin_attempted.wait(timeout=30):
                    raise AssertionError(
                        "the follower's BEGIN IMMEDIATE was never "
                        "submitted while the leader held the write "
                        "transaction"
                    )
                overlap_proven.set()
                return original_scan(occurred_at)

            repo._scan_due = holding_scan
            record("sel-1", repo.select_due(requests["sel-1"]))
        except BaseException as error:
            record("sel-1", error)
        finally:
            store.close()

    def follower() -> None:
        store = CandidateStore.open(path)
        try:
            repo = store.job_repository()
            if not leader_holds_write_tx.wait(timeout=30):
                raise AssertionError("the leader never acquired the write transaction")

            def on_statement(statement: str) -> None:
                # Called synchronously as the statement is handed to
                # SQLite: at submission, before BEGIN IMMEDIATE can
                # acquire the lock the leader still holds.
                if statement.strip().upper() == "BEGIN IMMEDIATE":
                    follower_begin_attempted.set()

            store.conn.set_trace_callback(on_statement)
            try:
                record("sel-2", repo.select_due(requests["sel-2"]))
            finally:
                store.conn.set_trace_callback(None)
        except BaseException as error:
            record("sel-2", error)
        finally:
            store.close()

    threads = [
        threading.Thread(target=leader, name="sel-1", daemon=True),
        threading.Thread(target=follower, name="sel-2", daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads)
    assert set(outcomes) == {"sel-1", "sel-2"}
    for key, outcome in sorted(outcomes.items()):
        assert isinstance(outcome, JobTransitionResult), repr(outcome)
    # The overlap itself, not just its outcome: the follower's BEGIN
    # IMMEDIATE was submitted while the leader provably still held the
    # write transaction.
    assert overlap_proven.is_set()

    # Both selections committed and the winners are exactly the two
    # deterministic heads in lock order: the leader — provably holding
    # BEGIN IMMEDIATE while the follower submitted its own — chose
    # job-a; the follower serialized behind that commit, reloaded
    # committed truth, and chose job-b. The same row is never selected
    # twice and neither outcome is lost.
    winners = {key: outcomes[key].job.identity.job_id for key in outcomes}
    assert winners == {"sel-1": "job-a", "sel-2": "job-b"}

    # Committed truth from a fresh third connection: both projections
    # carry exactly their own selection's claim, both chains and the
    # selection ledger validate, nothing is left due, and each key
    # replays its originally recorded result.
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        for key, job_id in winners.items():
            committed = repo.get(job_id)
            assert committed.status is JobStatus.CLAIMED
            assert committed.claim_token == tokens[key]
            assert committed == outcomes[key].job
            assert len(repo.events(job_id)) == 1
            assert repo.select_due(requests[key]) == outcomes[key]
        assert [job.identity.job_id for job in repo.due_jobs(SCAN_AT)] == []
        rows = _selection_rows(store)
        assert len(rows) == 2
        assert {row[2] for row in rows} == {"claimed"}
        assert len({row[3] for row in rows}) == 2
        assert _ledger(store.path) == FULL_LEDGER


def test_injected_selection_failures_roll_back_all_three_sides(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())

        def failing_event_insert(*args, **kwargs):
            raise RuntimeError("injected event insert failure")

        repo._insert_transition_event = failing_event_insert
        with pytest.raises(RuntimeError, match="injected event insert"):
            repo.select_due(_selection_request("sel-1"))
        del repo._insert_transition_event

        def failing_cas(*args, **kwargs):
            raise RuntimeError("injected projection failure")

        repo._cas_update_projection = failing_cas
        with pytest.raises(RuntimeError, match="injected projection"):
            repo.select_due(_selection_request("sel-2"))
        del repo._cas_update_projection

        def failing_selection_insert(*args, **kwargs):
            raise RuntimeError("injected selection insert failure")

        repo._insert_due_selection = failing_selection_insert
        with pytest.raises(RuntimeError, match="injected selection insert"):
            repo.select_due(_selection_request("sel-3"))
        del repo._insert_due_selection

        # Event, projection, and selection ledger are all unchanged, and
        # an injected failure of the empty outcome rolls back too.
        assert len(_selection_rows(store)) == 0
        assert len(repo.events("job-a")) == 0
        assert repo.get("job-a").status is JobStatus.SCHEDULED
        assert not store.conn.in_transaction

        repo._insert_due_selection = failing_selection_insert
        with pytest.raises(RuntimeError, match="injected selection insert"):
            repo.select_due(_selection_request("sel-none", occurred_at=NOW))
        del repo._insert_due_selection
        assert len(_selection_rows(store)) == 0

        # The store stays usable.
        selected = repo.select_due(_selection_request("sel-ok"))
        assert selected.job.status is JobStatus.CLAIMED


def test_select_due_cas_mutation_race_rolls_back_everything(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)
        before = repo.get("job-a")
        original = repo._cas_update_projection

        def racing_cas(current, result):
            # An unexpected projection mutation between the validated
            # read and the swap: the exact prior attempt binding leaves
            # the compare-and-swap at rowcount zero.
            repo._conn.execute(
                "UPDATE jobs SET attempt_count = 3 WHERE job_id = 'job-a'"
            )
            return original(current, result)

        repo._cas_update_projection = racing_cas
        with pytest.raises(JobProjectionConflict, match="projection changed"):
            repo.select_due(_selection_request("sel-1"))
        del repo._cas_update_projection

        assert repo.get("job-a") == before
        assert len(repo.events("job-a")) == 0
        assert len(_selection_rows(store)) == 0
        assert not store.conn.in_transaction
        # The store stays usable and selects the same head.
        selected = repo.select_due(_selection_request("sel-ok"))
        assert selected.job.identity.job_id == "job-a"


# -- C3b interaction --------------------------------------------------------------


def test_c3b_predeadline_expired_leases_are_ignored_by_the_scan(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job("job-a"))
        repo.apply_transition(
            "job-a",
            _claim_command("k-claim", lease_until=NOW + timedelta(minutes=35)),
        )
        # The lease expired at NOW+35m but the deadline is DEADLINE_A:
        # C3c never selects it; exact-job reclaim stays the sole
        # recovery authority.
        scan_at = NOW + timedelta(minutes=40)
        assert repo.due_jobs(scan_at) == ()
        request = _selection_request("sel-r", occurred_at=scan_at)
        assert repo.select_due(request) is None
        assert _selection_rows(store) == [
            ("sel-r", job_due_selection_semantic_fingerprint(request), "none", None)
        ]
        assert repo.get("job-a").status is JobStatus.CLAIMED


def test_c3c_deadline_expiry_fences_the_stale_owner(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-a", _claim_command("k-claim"))
        repo.apply_transition(
            "job-a",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="k-start",
                expected_attempt_count=1,
                occurred_at=SCAN_AT + timedelta(minutes=1),
                claim_token=CLAIM_TOKEN,
            ),
        )

        result = repo.select_due(_selection_request(
            "sel-e", occurred_at=DEADLINE_A, lease_until=DEADLINE_C
        ))
        assert result.kind is JobTransitionKind.EXPIRE
        assert result.job.status is JobStatus.EXPIRED

        # The old owner cannot renew, reclaim, requeue, complete, or
        # fail after the committed tokenless expiry. The terminal kinds
        # carry the complete pre-expiry owner evidence — the exact
        # attempt count, the still-live lease window, the matching claim
        # token, and the paired output / error evidence each kind
        # requires — so each rejection proves the terminal-state fence
        # rather than malformed command construction.
        for command in (
            JobTransition(
                kind=JobTransitionKind.RENEW,
                idempotency_key="k-renew",
                expected_attempt_count=1,
                occurred_at=DEADLINE_A + timedelta(minutes=1),
                lease_owner=LEASE_OWNER,
                claim_token=CLAIM_TOKEN,
                lease_until=DEADLINE_A + timedelta(minutes=5),
            ),
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="k-reclaim",
                expected_attempt_count=1,
                occurred_at=DEADLINE_A + timedelta(minutes=1),
                lease_owner=LEASE_OWNER,
                claim_token=SECOND_TOKEN,
                lease_until=DEADLINE_C,
            ),
            JobTransition(
                kind=JobTransitionKind.REQUEUE,
                idempotency_key="k-rq2",
                expected_attempt_count=1,
                occurred_at=DEADLINE_A + timedelta(minutes=1),
                claim_token=CLAIM_TOKEN,
            ),
            JobTransition(
                kind=JobTransitionKind.COMPLETE,
                idempotency_key="k-done",
                expected_attempt_count=1,
                occurred_at=SCAN_AT + timedelta(minutes=2),
                claim_token=CLAIM_TOKEN,
                output_ref="runs/run-1/out.json",
                output_hash="b" * 64,
            ),
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="k-fail",
                expected_attempt_count=1,
                occurred_at=SCAN_AT + timedelta(minutes=2),
                claim_token=CLAIM_TOKEN,
                error_classification=TRANSIENT_TASK,
            ),
        ):
            with pytest.raises(IllegalEdgeRejection):
                repo.apply_transition("job-a", command)


def test_c3c_selection_never_issues_retry_or_recovery_kinds(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _dense_cohort(repo)
        kinds = set()
        for index in range(1, 5):
            result = repo.select_due(_selection_request(f"sel-{index}"))
            kinds.add(result.kind)
        # A claimed cohort with an expiring lease and recoverable rows
        # still never makes the selection surface issue requeue/reclaim.
        expired = repo.select_due(
            _selection_request(
            "sel-e", occurred_at=DEADLINE_B, lease_until=DEADLINE_C
        )
        )
        kinds.add(expired.kind)
        assert kinds == {JobTransitionKind.CLAIM, JobTransitionKind.EXPIRE}


# -- V3-06Y: dense t2.research cohort deadline evidence ---------------------------


def test_dense_t2_cohort_last_opportunity_never_started_expires_at_deadline(
    tmp_path,
):
    """V3-06Y: a dense t2.research cohort whose last opportunity is
    never started before its deadline (the public #131 shape only).

    One deterministic end-to-end characterization over the frozen C3c
    seams in an isolated tmp_path store: three real ``t2.research``
    snapshots inserted in reverse selection order, two explicit
    pre-deadline selection opportunities claiming the shared-timestamp
    siblings under the ``(deadline_at, scheduled_at, job_id)`` total
    order, the read-only scan excluding those claimed siblings despite
    their stale leases once the later-scheduled but tighter-deadline
    third row becomes due, one real atomic deadline expiry for that
    third row, and an exact replay of the same expiry request after
    reopening the same store. The two fixture-supplied opportunities are
    a scenario choice, not a runtime limit or capacity policy: this seam
    has no scheduler, worker, lane, fairness, or recovery authority.
    """
    # The synthetic timeline (every value fictional):
    #   cohort_scheduled    01/02 scheduled_at, NOW+10m
    #   opportunity_1/_2    the two explicit selection instants
    #   claim_lease_until   both claims' lease expiry, NOW+20m
    #   last_scheduled      03 scheduled_at, NOW+30m (later than 01/02)
    #   last_deadline       03 deadline_at, NOW+40m (tighter than 01/02)
    #   sibling_deadline    01/02 deadline_at, NOW+90m
    cohort_scheduled = NOW + timedelta(minutes=10)
    opportunity_1 = NOW + timedelta(minutes=12)
    opportunity_2 = NOW + timedelta(minutes=15)
    claim_lease_until = NOW + timedelta(minutes=20)
    last_scheduled = NOW + timedelta(minutes=30)
    last_deadline = NOW + timedelta(minutes=40)
    sibling_deadline = NOW + timedelta(minutes=90)

    # The scenario's own timeline invariants, asserted so the fixture
    # cannot silently drift: 03 is not yet scheduled at either
    # opportunity, its schedule is later but its deadline tighter than
    # the siblings', and both claim leases are stale before 03's
    # deadline while the siblings' own deadlines stay later still.
    assert cohort_scheduled < opportunity_1 < opportunity_2 < claim_lease_until
    assert claim_lease_until < last_scheduled < last_deadline < sibling_deadline

    path = tmp_path / "v3-06y-dense-t2.db"
    with _open(tmp_path, "v3-06y-dense-t2.db") as store:
        repo = store.job_repository()
        # Three real snapshots inserted in reverse selection order. 01
        # and 02 share the exact scheduled_at and deadline_at, so the
        # frozen total order resolves their tie by job_id alone.
        for job in (
            _scheduled_job(
                "synthetic-t2-03",
                scheduled_at=last_scheduled,
                deadline_at=last_deadline,
            ),
            _scheduled_job(
                "synthetic-t2-02",
                scheduled_at=cohort_scheduled,
                deadline_at=sibling_deadline,
            ),
            _scheduled_job(
                "synthetic-t2-01",
                scheduled_at=cohort_scheduled,
                deadline_at=sibling_deadline,
            ),
        ):
            repo.create(job)

        # Opportunity one: the scan sees exactly the two cohort rows in
        # total order (03 is not yet scheduled), and the one atomic
        # selection claims the job-id tie-break head.
        assert [job.identity.job_id for job in repo.due_jobs(opportunity_1)] == [
            "synthetic-t2-01",
            "synthetic-t2-02",
        ]
        first_request = _selection_request(
            "sel-06y-o1", occurred_at=opportunity_1, lease_until=claim_lease_until
        )
        first = repo.select_due(first_request)
        assert first.kind is JobTransitionKind.CLAIM
        assert first.prior_status is JobStatus.SCHEDULED
        assert first.result_status is JobStatus.CLAIMED
        assert first.job.identity.job_id == "synthetic-t2-01"
        assert first.job.lease_owner == LEASE_OWNER
        assert first.job.claim_token == CLAIM_TOKEN
        assert first.job.lease_until == claim_lease_until
        assert first.job.started_at is None

        # Opportunity two — exactly these two pre-deadline opportunities
        # exist in this fixture. The still-scheduled sibling 02 is now
        # the deterministic head; the claimed 01 is excluded.
        assert [job.identity.job_id for job in repo.due_jobs(opportunity_2)] == [
            "synthetic-t2-02"
        ]
        second_request = _selection_request(
            "sel-06y-o2",
            occurred_at=opportunity_2,
            lease_until=claim_lease_until,
            claim_token=SECOND_TOKEN,
        )
        second = repo.select_due(second_request)
        assert second.kind is JobTransitionKind.CLAIM
        assert second.result_status is JobStatus.CLAIMED
        assert second.job.identity.job_id == "synthetic-t2-02"
        assert second.job.claim_token == SECOND_TOKEN
        assert second.job.lease_until == claim_lease_until
        assert second.job.started_at is None
        # The first claim survived the second selection untouched.
        assert repo.get("synthetic-t2-01") == first.job

        # 03 becomes scheduled while both sibling leases are stale. The
        # read-only scan returns only 03: the pre-deadline claimed
        # siblings stay excluded despite their expired leases — exact-job
        # reclaim remains the sole recovery authority — and their later
        # deadlines do not yet make them expiration-eligible.
        assert [job.identity.job_id for job in repo.due_jobs(last_scheduled)] == [
            "synthetic-t2-03"
        ]
        siblings = ("synthetic-t2-01", "synthetic-t2-02")
        for sibling in siblings:
            claimed = repo.get(sibling)
            assert claimed.status is JobStatus.CLAIMED
            assert claimed.lease_until == claim_lease_until
            assert claimed.started_at is None

        # The complete sibling evidence in place before 03's expiry.
        siblings_before = {sibling: repo.get(sibling) for sibling in siblings}
        chains_before = {sibling: repo.events(sibling) for sibling in siblings}

        # At 03's exact UTC deadline the last opportunity — never
        # started, never claimed — is terminalized by one real atomic
        # expiry selection carrying the existing DEADLINE_EXPIRED
        # classification.
        expiry_request = _selection_request(
            "sel-06y-exp", occurred_at=last_deadline, lease_until=sibling_deadline
        )
        expired = repo.select_due(expiry_request)
        assert expired.kind is JobTransitionKind.EXPIRE
        assert expired.prior_status is JobStatus.SCHEDULED
        assert expired.result_status is JobStatus.EXPIRED
        assert expired.job.identity.job_id == "synthetic-t2-03"
        assert expired.job.error_classification == DEADLINE_OCCURRENCE
        assert (
            expired.job.error_classification.error_class
            is ErrorClass.DEADLINE_EXPIRED
        )
        # Never served and never claimed: no owner, token, lease, or
        # start survives the tokenless expiry.
        assert expired.job.claim_token is None
        assert expired.job.lease_owner is None
        assert expired.job.lease_until is None
        assert expired.job.started_at is None
        assert repo.get("synthetic-t2-03") == expired.job

        # Exactly one real EXPIRE event backs the outcome.
        chain = repo.events("synthetic-t2-03")
        assert len(chain) == 1
        assert chain[0].command.kind is JobTransitionKind.EXPIRE
        assert chain[0].command.error_classification == DEADLINE_OCCURRENCE
        assert chain[0].command.idempotency_key == "sel-06y-exp"
        assert chain[0].result == expired

        # The ledger holds exactly the three fixture selections — two
        # claims and one expiry — every key unique, and each non-empty
        # outcome linked to exactly its own job's single event.
        event_id_by_job = {
            job_id: event_id
            for event_id, job_id in store.conn.execute(
                "SELECT id, job_id FROM job_transition_events"
            )
        }
        selection_rows = [
            (
                "sel-06y-o1",
                job_due_selection_semantic_fingerprint(first_request),
                "claimed",
                event_id_by_job["synthetic-t2-01"],
            ),
            (
                "sel-06y-o2",
                job_due_selection_semantic_fingerprint(second_request),
                "claimed",
                event_id_by_job["synthetic-t2-02"],
            ),
            (
                "sel-06y-exp",
                job_due_selection_semantic_fingerprint(expiry_request),
                "expired",
                event_id_by_job["synthetic-t2-03"],
            ),
        ]
        assert _selection_rows(store) == selection_rows
        assert len({row[0] for row in selection_rows}) == 3
        assert len({row[3] for row in selection_rows}) == 3

        # The complete ledger rows as raw persisted bytes — every column
        # of the table, not just the reduced projection above —
        # snapshotted after the expiry and before the reopen.
        selections_raw = [
            tuple(row)
            for row in store.conn.execute(
                "SELECT * FROM job_due_selections ORDER BY id"
            )
        ]

        # The claimed siblings' complete snapshots and event chains are
        # unchanged by the expiry, and neither was ever STARTed.
        for sibling in siblings:
            assert repo.get(sibling) == siblings_before[sibling]
            assert repo.events(sibling) == chains_before[sibling]
            assert [record.command.kind for record in repo.events(sibling)] == [
                JobTransitionKind.CLAIM
            ]
        assert not store.conn.in_transaction

    # The committed rows before the reopen, as raw persisted bytes.
    jobs_raw = _dump_jobs(path)
    events_raw = _dump_events(path)

    # Reopen the same tmp_path-backed store and exact-replay the
    # identical expiry request.
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        assert repo.select_due(expiry_request) == expired

        # The persisted expiry result, ledger, job rows, and event rows
        # stay unique and unchanged: the replay writes nothing.
        rows_after = _selection_rows(store)
        assert rows_after == selection_rows
        assert len({row[0] for row in rows_after}) == len(rows_after) == 3
        assert _dump_jobs(path) == jobs_raw
        assert _dump_events(path) == events_raw
        # The full raw ledger rows — every column, including the id,
        # request_json, and recorded_at outside the projection — are
        # exactly equal: the replay leaves the whole table untouched.
        assert [
            tuple(row)
            for row in store.conn.execute(
                "SELECT * FROM job_due_selections ORDER BY id"
            )
        ] == selections_raw

        # 03 remains expired and was never served or claimed.
        final = repo.get("synthetic-t2-03")
        assert final.status is JobStatus.EXPIRED
        assert final == expired.job
        assert [record.command.kind for record in repo.events("synthetic-t2-03")] == [
            JobTransitionKind.EXPIRE
        ]

        # The siblings remain exactly their claimed selves, never
        # STARTed, with their single CLAIM chains intact.
        assert repo.get("synthetic-t2-01") == first.job
        assert repo.get("synthetic-t2-02") == second.job
        for sibling in siblings:
            persisted = repo.get(sibling)
            assert persisted.status is JobStatus.CLAIMED
            assert persisted.started_at is None
            assert [record.command.kind for record in repo.events(sibling)] == [
                JobTransitionKind.CLAIM
            ]
        assert not store.conn.in_transaction


# -- V3-06Z: dense fixture.t24 cohort deadline evidence ----------------------------


def test_dense_t24_cohort_backlog_claimed_before_deadline_or_expired_at_missed_cutoff(
    tmp_path,
):
    """V3-06Z: a dense synthetic T-24-shaped cohort whose finite early
    opportunities leave an explicit backlog (the closed #158 V2 T-24
    incident shape only; #131/06Y T-2 stays a separate fixture).

    Two independent ``tmp_path`` stores replay one identical prologue
    over the exact same six synthetic ``fixture.t24.research`` rows (a
    fictional opaque type; no production T-24 job type or mapping
    exists): all six due at the first observation, two finite early
    opportunities claiming exactly the first two rows — the ``job_id``
    tie-break pair — and a read-only pre-cutoff backlog snapshot. The
    siblings then diverge over the same backlog target: the positive
    store supplies one more pre-cutoff opportunity and the never-served
    target takes an actual persisted CLAIM strictly before its own
    deadline; the missed-cutoff store supplies none, and at the
    target's deadline the frozen ``(deadline_at, scheduled_at,
    job_id)`` order first requires the real expiries of the two
    earlier-claimed rows before the still-SCHEDULED, never-served
    target itself receives a real DEADLINE_EXPIRED expiry, while a
    later-deadline scheduled sibling stays serviceable and takes an
    actual CLAIM under a fresh key. CLAIMED means claimed only —
    nothing is started or completed — and every instant and
    opportunity count is a fictional fixture choice, not a capacity,
    cadence, budget, or SLA statement.
    """
    # The synthetic timeline (every value fictional; NOW is the suite's
    # existing 2026-09-10 anchor), staggered out to a T-24-shaped
    # NOW+24h outer deadline edge.
    earliest_scheduled = NOW + timedelta(hours=2)  # fixture-t24-04
    cohort_scheduled = NOW + timedelta(hours=3)  # fixture-t24-01/-02
    target_scheduled = NOW + timedelta(hours=4)  # fixture-t24-03
    latest_scheduled = NOW + timedelta(hours=5)  # fixture-t24-05/-06
    first_observation = NOW + timedelta(hours=6)
    opportunity_2 = NOW + timedelta(hours=6, minutes=30)
    claim_lease_until = NOW + timedelta(hours=9)
    catch_up_opportunity = NOW + timedelta(hours=10)
    catch_up_lease_until = NOW + timedelta(hours=15)
    pre_cutoff_snapshot = NOW + timedelta(hours=20)
    cohort_deadline = NOW + timedelta(hours=21)  # fixture-t24-01/-02
    cutoff_deadline = NOW + timedelta(hours=22)  # fixture-t24-03
    post_cutoff_opportunity = NOW + timedelta(hours=22, minutes=30)
    post_cutoff_lease_until = NOW + timedelta(hours=22, minutes=45)
    sibling_deadline = NOW + timedelta(hours=23)  # fixture-t24-04/-05
    outer_deadline = NOW + timedelta(hours=24)  # fixture-t24-06

    # Timeline invariants, asserted so the fixture cannot silently
    # drift: every row is scheduled before the first observation, both
    # claim leases go stale long before the first deadline, and the
    # cutoff candidate's deadline falls after the claimed tier's and
    # before every sibling's.
    assert earliest_scheduled < cohort_scheduled < target_scheduled < latest_scheduled
    assert latest_scheduled < first_observation < opportunity_2 < claim_lease_until
    assert claim_lease_until < catch_up_opportunity < catch_up_lease_until
    assert catch_up_lease_until < pre_cutoff_snapshot < cohort_deadline
    assert cohort_deadline < cutoff_deadline < post_cutoff_opportunity
    assert post_cutoff_opportunity < post_cutoff_lease_until < sibling_deadline
    assert post_cutoff_lease_until < sibling_deadline < outer_deadline

    tie_pair_ids = ("fixture-t24-01", "fixture-t24-02")
    backlog_ids = (
        "fixture-t24-03",
        "fixture-t24-04",
        "fixture-t24-05",
        "fixture-t24-06",
    )

    def fixture_job(
        job_id: str, *, scheduled_at: datetime, deadline_at: datetime
    ) -> DomainJob:
        return _scheduled_job(
            job_id,
            scheduled_at=scheduled_at,
            deadline_at=deadline_at,
            identity=JobIdentity(
                job_id=job_id,
                job_type="fixture.t24.research",
                subject_type=JobSubjectType.CANDIDATE,
                subject_id=f"candidate-{job_id}",
                idempotency_key=f"idem-{job_id}",
            ),
        )

    def build_dense_t24_cohort(repo) -> None:
        """Six due scheduled fixture rows, inserted in reverse order.

        The total order at ``first_observation`` is -01 then -02 (the
        identical deadline/scheduled tie pair: the ``job_id`` tie
        break), then -03, then -04 before -05 (same deadline tier,
        earlier ``scheduled_at``), then -06 (the later outer tier).
        """
        for job_id, scheduled_at, deadline_at in (
            ("fixture-t24-06", latest_scheduled, outer_deadline),
            ("fixture-t24-05", latest_scheduled, sibling_deadline),
            ("fixture-t24-04", earliest_scheduled, sibling_deadline),
            ("fixture-t24-03", target_scheduled, cutoff_deadline),
            ("fixture-t24-02", cohort_scheduled, cohort_deadline),
            ("fixture-t24-01", cohort_scheduled, cohort_deadline),
        ):
            repo.create(
                fixture_job(job_id, scheduled_at=scheduled_at, deadline_at=deadline_at)
            )

    def select_at(repo, key, occurred_at, lease_until, token=CLAIM_TOKEN):
        return repo.select_due(
            _selection_request(
                key,
                occurred_at=occurred_at,
                lease_until=lease_until,
                claim_token=token,
            )
        )

    def replay_shared_prologue(repo):
        """The identical original-cohort history both stores replay:
        two finite early opportunities claim exactly the tie pair, and
        the other four rows stay an explicit, entirely-SCHEDULED
        backlog at the read-only pre-cutoff snapshot."""
        build_dense_t24_cohort(repo)
        assert [job.identity.job_id for job in repo.due_jobs(first_observation)] == [
            "fixture-t24-01",
            "fixture-t24-02",
            "fixture-t24-03",
            "fixture-t24-04",
            "fixture-t24-05",
            "fixture-t24-06",
        ]
        for key, occurred_at, token, job_id in (
            ("sel-06z-o1", first_observation, CLAIM_TOKEN, "fixture-t24-01"),
            ("sel-06z-o2", opportunity_2, SECOND_TOKEN, "fixture-t24-02"),
        ):
            claim = select_at(repo, key, occurred_at, claim_lease_until, token)
            assert claim.kind is JobTransitionKind.CLAIM
            assert claim.prior_status is JobStatus.SCHEDULED
            assert claim.result_status is JobStatus.CLAIMED
            assert claim.job.identity.job_id == job_id
            assert claim.job.claim_token == token
            assert claim.job.started_at is None

        # The read-only pre-cutoff snapshot: the claimed tie pair stays
        # excluded — its leases are long stale here, and pre-deadline
        # claimed rows are never this authority's work — while the
        # backlog is still entirely due, entirely SCHEDULED, and
        # carries no events.
        assert [
            job.identity.job_id for job in repo.due_jobs(pre_cutoff_snapshot)
        ] == list(backlog_ids)
        for job_id in tie_pair_ids:
            persisted = repo.get(job_id)
            assert persisted.status is JobStatus.CLAIMED
            assert persisted.started_at is None
            assert [record.command.kind for record in repo.events(job_id)] == [
                JobTransitionKind.CLAIM
            ]
        for job_id in backlog_ids:
            assert repo.get(job_id).status is JobStatus.SCHEDULED
            assert repo.events(job_id) == ()

    # -- the positive sibling path: the backlog is served before the cutoff

    with _open(tmp_path, "v3-06z-t24-positive.db") as store:
        repo = store.job_repository()
        replay_shared_prologue(repo)

        # One further finite pre-cutoff opportunity exists in this
        # store: the backlog head — the very cutoff candidate — takes
        # an actual persisted CLAIM strictly before its own deadline.
        assert catch_up_opportunity < cutoff_deadline
        catch_up = select_at(
            repo, "sel-06z-a3", catch_up_opportunity, catch_up_lease_until
        )
        assert catch_up.kind is JobTransitionKind.CLAIM
        assert catch_up.prior_status is JobStatus.SCHEDULED
        assert catch_up.result_status is JobStatus.CLAIMED
        assert catch_up.job.identity.job_id == "fixture-t24-03"
        persisted = repo.get("fixture-t24-03")
        assert persisted == catch_up.job
        # A claim is a claim: no start or completion is inferred.
        assert persisted.lease_until == catch_up_lease_until
        assert persisted.started_at is None
        assert [record.command.kind for record in repo.events("fixture-t24-03")] == [
            JobTransitionKind.CLAIM
        ]
        assert [
            job.identity.job_id for job in repo.due_jobs(catch_up_opportunity)
        ] == ["fixture-t24-04", "fixture-t24-05", "fixture-t24-06"]
        rows = _selection_rows(store)
        assert [(row[0], row[2]) for row in rows] == [
            ("sel-06z-o1", "claimed"),
            ("sel-06z-o2", "claimed"),
            ("sel-06z-a3", "claimed"),
        ]
        assert len({row[3] for row in rows}) == 3
        assert not store.conn.in_transaction

    # -- the missed-cutoff sibling path: the same cohort crosses a deadline

    with _open(tmp_path, "v3-06z-t24-missed.db") as store:
        repo = store.job_repository()
        replay_shared_prologue(repo)

        # No further pre-cutoff opportunity exists in this store. At
        # the cutoff candidate's own deadline the frozen global order
        # makes the predecessor expiries necessary: the two
        # earlier-claimed rows' own tier deadline has already passed,
        # so both are deadline-expired and sort ahead of the
        # still-SCHEDULED candidate — two distinct fresh keys expire
        # them first (claimed, never started, leases long stale)
        # before the candidate is reachable at all.
        for key, job_id in (
            ("sel-06z-e1", "fixture-t24-01"),
            ("sel-06z-e2", "fixture-t24-02"),
        ):
            expired = select_at(repo, key, cutoff_deadline, sibling_deadline)
            assert expired.kind is JobTransitionKind.EXPIRE
            assert expired.prior_status is JobStatus.CLAIMED
            assert expired.result_status is JobStatus.EXPIRED
            assert expired.job.identity.job_id == job_id
            assert expired.job.started_at is None
            assert [record.command.kind for record in repo.events(job_id)] == [
                JobTransitionKind.CLAIM,
                JobTransitionKind.EXPIRE,
            ]

        # The still-SCHEDULED, never-served candidate is now the
        # deterministic head and takes its own real hard-deadline
        # expiry under a third fresh key: never claimed in this store,
        # its whole chain is one EXPIRE.
        target = select_at(repo, "sel-06z-e3", cutoff_deadline, sibling_deadline)
        assert target.kind is JobTransitionKind.EXPIRE
        assert target.prior_status is JobStatus.SCHEDULED
        assert target.result_status is JobStatus.EXPIRED
        assert target.job.identity.job_id == "fixture-t24-03"
        assert target.job.error_classification == DEADLINE_OCCURRENCE
        assert repo.get("fixture-t24-03") == target.job
        assert [record.command.kind for record in repo.events("fixture-t24-03")] == [
            JobTransitionKind.EXPIRE
        ]

        # A later-deadline scheduled sibling stays serviceable after
        # the cutoff and takes an actual CLAIM under another fresh key.
        assert cutoff_deadline <= post_cutoff_opportunity < sibling_deadline
        sibling = select_at(
            repo, "sel-06z-c1", post_cutoff_opportunity, post_cutoff_lease_until
        )
        assert sibling.kind is JobTransitionKind.CLAIM
        assert sibling.prior_status is JobStatus.SCHEDULED
        assert sibling.result_status is JobStatus.CLAIMED
        assert sibling.job.identity.job_id == "fixture-t24-04"
        assert repo.get("fixture-t24-04") == sibling.job

        # Terminal versus serviceable, by persisted status: exactly the
        # two claimed-then-expired rows and the never-served candidate
        # are terminal; the outer rows are still due; no row anywhere
        # is started or completed.
        assert [
            job.identity.job_id for job in repo.due_jobs(post_cutoff_opportunity)
        ] == ["fixture-t24-05", "fixture-t24-06"]
        for job_id in (*tie_pair_ids, "fixture-t24-03"):
            assert repo.get(job_id).status is JobStatus.EXPIRED
        assert repo.get("fixture-t24-04").status is JobStatus.CLAIMED
        for job_id in ("fixture-t24-05", "fixture-t24-06"):
            assert repo.get(job_id).status is JobStatus.SCHEDULED
        for job_id in tie_pair_ids + backlog_ids:
            assert repo.get(job_id).started_at is None
            kinds = [record.command.kind for record in repo.events(job_id)]
            assert set(kinds) <= {JobTransitionKind.CLAIM, JobTransitionKind.EXPIRE}

        # The complete selection ledger: two claims, the two necessary
        # predecessor expiries, the candidate's expiry, and one further
        # claim — distinct keys, distinct events.
        rows = _selection_rows(store)
        assert [(row[0], row[2]) for row in rows] == [
            ("sel-06z-o1", "claimed"),
            ("sel-06z-o2", "claimed"),
            ("sel-06z-e1", "expired"),
            ("sel-06z-e2", "expired"),
            ("sel-06z-e3", "expired"),
            ("sel-06z-c1", "claimed"),
        ]
        assert len({row[3] for row in rows}) == 6
        assert not store.conn.in_transaction


# -- selection ledger corruption fences -------------------------------------------


def test_selection_replay_corruption_fences(tmp_path):
    def prepared(name: str) -> Path:
        path = tmp_path / f"{name}.db"
        with _open(tmp_path, f"{name}.db") as store:
            repo = store.job_repository()
            repo.create(_scheduled_job())
            repo.select_due(_selection_request("sel-1"))
        return path

    def assert_corrupt(path: Path) -> None:
        with CandidateStore.open(path) as store:
            with pytest.raises(JobDueSelectionCorruption):
                store.job_repository().select_due(_selection_request("sel-1"))

    # A noncanonical request payload (extra field) fails closed.
    path = prepared("extra-field")
    _mutate(
        path,
        "UPDATE job_due_selections SET request_json = "
        "'{\"$schema\":\"v3.job-due-selection.request.v1\","
        "\"extra\":1}' WHERE idempotency_key = 'sel-1'",
    )
    assert_corrupt(path)

    # A fingerprint that diverges from the canonical payload.
    path = prepared("bad-fingerprint")
    _mutate(
        path,
        "UPDATE job_due_selections SET fingerprint = '" + "0" * 64 + "' "
        "WHERE idempotency_key = 'sel-1'",
    )
    assert_corrupt(path)

    # The payload's key must match the row's selection key column.
    path = prepared("key-mismatch")
    _mutate(
        path,
        "UPDATE job_due_selections SET request_json = replace("
        "request_json, '\"sel-1\"', '\"sel-other\"') "
        "WHERE idempotency_key = 'sel-1'",
    )
    assert_corrupt(path)

    # A forged outcome: the recorded event is a claim, the row says
    # expired (the CHECK admits both non-empty outcomes).
    path = prepared("forged-outcome")
    _mutate(
        path,
        "UPDATE job_due_selections SET outcome = 'expired' "
        "WHERE idempotency_key = 'sel-1'",
    )
    assert_corrupt(path)

    # A broken event reference.
    path = prepared("broken-reference")
    _mutate(
        path,
        "UPDATE job_due_selections SET event_id = 999 "
        "WHERE idempotency_key = 'sel-1'",
    )
    assert_corrupt(path)

    # A reference bound to another job's event: the chain of that job
    # holds no transition under this selection key.
    path = prepared("cross-bound-reference")
    with CandidateStore.open(path) as store:
        store.job_repository().create(
            _scheduled_job(
                "job-b", scheduled_at=NOW + timedelta(minutes=5),
                deadline_at=DEADLINE_B,
            )
        )
        store.job_repository().apply_transition("job-b", _claim_command("k-b"))
    _mutate(
        path,
        "UPDATE job_due_selections SET event_id = "
        "(SELECT id FROM job_transition_events WHERE job_id = 'job-b') "
        "WHERE idempotency_key = 'sel-1'",
    )
    assert_corrupt(path)

    # Projection drift after the selection: the replayed chain/head
    # proof fails closed rather than returning stale evidence.
    path = prepared("projection-drift")
    _mutate(
        path,
        "UPDATE jobs SET deadline_at = '2026-09-10T05:00:00Z' "
        "WHERE job_id = 'job-a'",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises((JobEventCorruption, JobSnapshotCorruption)):
            store.job_repository().select_due(_selection_request("sel-1"))


def test_selection_record_direct_construction_is_strict():
    request = _selection_request()
    # The valid anchors: a UTC recording time and a record key that is
    # the frozen request's own key, for either outcome spelling.
    for valid in (
        {
            "outcome": JobDueSelectionOutcome.CLAIMED,
            "event_id": 1,
        },
        {
            "outcome": JobDueSelectionOutcome.NONE,
            "event_id": None,
        },
    ):
        record = JobDueSelectionRecord(
            id=1,
            idempotency_key="sel-1",
            fingerprint=job_due_selection_semantic_fingerprint(request),
            request=request,
            recorded_at=NOW,
            **valid,
        )
        assert record.request is request
        assert record.idempotency_key == record.request.idempotency_key

    # A naive or non-zero-offset recording time and a record key that
    # diverges from the frozen request key are direct-construction
    # rejections, exactly as the strict decoder would treat the row.
    def fields(**overrides):
        base = {
            "id": 1,
            "idempotency_key": "sel-1",
            "fingerprint": job_due_selection_semantic_fingerprint(request),
            "request": request,
            "outcome": JobDueSelectionOutcome.NONE,
            "event_id": None,
            "recorded_at": NOW,
        }
        base.update(overrides)
        return base

    for bad in (
        {"recorded_at": datetime(2026, 9, 10, tzinfo=None)},
        {"recorded_at": NOW.replace(tzinfo=timezone(timedelta(hours=2)))},
        {"idempotency_key": "sel-other"},
    ):
        with pytest.raises(ValueError):
            JobDueSelectionRecord(**fields(**bad))


def test_selection_codec_round_trip_and_noncanonical_spellings():
    request = _selection_request()
    fingerprint = job_due_selection_semantic_fingerprint(request)
    payload = encode_selection_request(request)
    assert json.loads(payload)["idempotency_key"] == "sel-1"

    row = {
        "id": 1,
        "idempotency_key": "sel-1",
        "fingerprint": fingerprint,
        "request_json": payload,
        "outcome": "claimed",
        "event_id": 1,
        "recorded_at": format_utc(NOW),
    }
    record = decode_job_due_selection(row)
    assert record.request == request
    assert record.outcome is JobDueSelectionOutcome.CLAIMED
    assert record.event_id == 1

    # The fingerprint covers every semantic field except the key: the
    # same key under any semantic difference is a different fingerprint.
    varied = _selection_request(occurred_at=SCAN_AT + MICROSECOND)
    assert job_due_selection_semantic_fingerprint(varied) != fingerprint
    assert _selection_request().error_classification != DEADLINE_TASK
    assert (
        job_due_selection_semantic_fingerprint(
            _selection_request(classification=DEADLINE_TASK)
        )
        != fingerprint
    )

    # Noncanonical spellings fail closed: whitespace, default JSON
    # separators, escaped unicode, a bool-as-int id, a wrong outcome
    # enum, and the none/event-reference pairing.
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection({**row, "request_json": f" {payload} "})
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection(
            {**row, "request_json": json.dumps(json.loads(payload))}
        )
    unicode_request = _selection_request(lease_owner="wörker-1")
    assert "wörker-1" in encode_selection_request(unicode_request)
    escaped = json.dumps(
        json.loads(encode_selection_request(unicode_request)),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection(
            {
                **row,
                "request_json": escaped,
                "fingerprint": job_due_selection_semantic_fingerprint(
                    unicode_request
                ),
            }
        )
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection({**row, "id": True})
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection({**row, "outcome": "bogus"})
    # A none outcome references no event; a non-empty one references one.
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection({**row, "outcome": "none"})
    with pytest.raises(JobDueSelectionCorruption):
        decode_job_due_selection({**row, "event_id": None})


def test_selection_corruption_failures_are_secret_safe(tmp_path):
    path = tmp_path / "secret.db"
    with _open(tmp_path, "secret.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.select_due(
            _selection_request(
                "sel-secret-9f",
                lease_owner="worker-secret-31",
                claim_token="tok-secret-77",
            )
        )
    _mutate(
        path,
        "UPDATE job_due_selections SET request_json = 'not-json' "
        "WHERE idempotency_key = 'sel-secret-9f'",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises(JobDueSelectionCorruption) as excinfo:
            store.job_repository().select_due(
                _selection_request(
                    "sel-secret-9f",
                    lease_owner="worker-secret-31",
                    claim_token="tok-secret-77",
                )
            )
        rendered = "".join(traceback.format_exception(excinfo.value))
        for secret in SECRETS:
            assert secret not in str(excinfo.value)
            assert secret not in rendered


def test_no_v2_production_module_imports_the_selection_authority():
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
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for name in sorted(imported_modules(tree)):
            if (
                "job_due_selection" in name
                or "JobDueSelectionRequest" in name
                or "due_jobs" in name
                or "select_due" in name
            ):
                violations.append(f"{path}: imports {name}")

    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(root_entry.read_text(encoding="utf-8"), filename="trader.py")
    for name in sorted(imported_modules(tree)):
        if (
            "job_due_selection" in name
            or "JobDueSelectionRequest" in name
            or "due_jobs" in name
            or "select_due" in name
        ):
            violations.append(f"{root_entry}: imports {name}")

    assert {
        "cli.py",
        "operations.py",
        "automation.py",
        "storage.py",
        "execution.py",
        "approvals.py",
    } <= scanned
    assert violations == []
