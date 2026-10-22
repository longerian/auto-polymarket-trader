"""V3-02C2 (+ the V3-02C3a renew edge/v4 marker and the V3-02C3b
reclaim edge/v5 marker): atomic
transition/event persistence (trader/persistence/).

Hermetic tmp_path coverage for the C2 authority over the accepted B2
kernel: the exact schema-v3 ``job_transition_events`` ledger shape
(columns, integer primary key, both per-job unique keys, the jobs
foreign key, and the fail-closed CHECK write guards), the additive
transactional v2 -> v3 migration (preserving candidate and job rows,
rolling back DDL and ledger together, refusing partial shapes —
including a v1 ledger already carrying a v3-owned table, rejected
before any lower migration commits — and the concurrent exact-v2 open
race), fresh cumulative v1/v2/v3 initialization and exact no-op
reopen, the rejection of partial unique indexes that cannot enforce
all-row sequence/command-key uniqueness, every declared lifecycle edge
applied atomically (claim, start, renew from claimed and from running,
reclaim from claimed and from running,
requeue from claimed and from
running, complete, fail, expire from scheduled/claimed/running) with
the projection row equal to the pure kernel's result snapshot,
same-key replay returning the originally recorded result even after
later advancement with no write — decided only after the current
projection, the full ordered chain, and the head agreement are proven,
so a mutated head or an undecodable current row fails closed on replay
too — a typed secret-safe conflict for
every semantic field family the fingerprint covers, cross-job
command-key reuse, stale/wrong/old-token fencing through the kernel,
two connections sharing one committed truth, the SQL compare-and-swap
and both unique keys, injected rollback on both the event and the
projection side of the atomic commit, fail-closed strict decoding and
chain/anchor/head validation of corrupted ledgers with suppressed
value-bearing exception chaining, read/argument guards, and the
boundary that no V2 production module imports the job-event codec.

V3-02C3a adds the owned-lease renewal coverage on the same authority:
``renew`` from claimed and from running persists one full
prior/command/result event and the projection swap atomically with
exact replay and semantic conflicts, the owner/token/attempt fencing
boundaries, and the strengthened compare-and-swap binding the exact
prior owner, token, and lease expiry: ``BEGIN IMMEDIATE`` keeps a
later distinct-key renewal reloading the committed head and strictly
extending the current lease, and the strengthened binding is
defense-in-depth — an unexpected lease-only projection mutation
between the validated read and the swap leaves the writer at rowcount
zero and rolls the whole commit back. The schema-v4
``job-lease-renewal-v1`` capability marker is proven ledger-only: a
fresh store initializes the cumulative v1..v4 ledger, an exact v3
store upgrades with every job and event row preserved byte-for-byte
and the ledger row committing atomically alone, an exact v4 reopen is
a no-op, concurrent exact-v3 opens leave one marker row, and a newer
ledger fences this binary (and a v4 store fences an older binary)
fail-closed.

V3-02C3b adds the expired-lease reclaim coverage on the same
authority: ``reclaim`` from claimed and from running persists one
full prior/command/result event and the projection swap atomically
with exact replay (before and after later advancement) and per-field
semantic conflicts, the attempt-budget/lease-expiry/deadline/rotation
boundaries, the prior-attempt evidence clearing, the double fencing of
old-owner commands, and the prior-token reuse rejection. Competing
same-time distinct-key reclaims through two connections prove one
atomic winner: the loser reloads the fresh active lease and new
attempt and fails closed, and a genuinely later command reclaims only
after that newer lease also expires and another attempt remains. The
CAS binding, injected failures on both sides, and kernel-replay
corruption rejection (a forged reclaim occurrence before the frozen
prior lease expiry, a forged non-rotated token) prove the reclaim
evidence is never normalized or repaired. The schema-v5
``job-expired-lease-reclaim-v1`` capability marker is proven
ledger-only exactly like v4: fresh cumulative v1..v5 initialization,
an exact v4 store upgrades with every row preserved byte-for-byte and
the ledger row committing atomically alone, an exact v5 reopen is a
no-op, concurrent exact-v4 opens leave one marker row, and a v5 store
fences an older binary (and a newer ledger fences this one)
fail-closed.

The live V2 ``data/trader.db`` is never opened, moved, or written.
"""

import ast
import dataclasses
import json
import sqlite3
import traceback
from datetime import UTC, datetime, timedelta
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
    StaleAttemptRejection,
    TransitionInvariantRejection,
    apply_job_transition,
)
from trader.persistence import (
    V3_SCHEMA_VERSION,
    CandidateStore,
    JobCreateRejection,
    JobEventCorruption,
    JobNotFound,
    JobProjectionConflict,
    JobSnapshotCorruption,
    JobTransitionConflict,
    job_transition_semantic_fingerprint,
)
from trader.persistence import schema as schema_module
from trader.persistence.errors import V3StoreIdentityError
from trader.persistence.job_events import (
    JOB_TRANSITION_EVENT_SCHEMA_VERSION,
    JobTransitionEventRecord,
)
from trader.persistence.serialization import canonical_json, format_utc

NOW = datetime(2026, 9, 6, 1, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=10)
CLAIM_AT = NOW + timedelta(minutes=10)
START_AT = NOW + timedelta(minutes=12)
RENEW_AT = NOW + timedelta(minutes=15)
REQUEUE_AT = NOW + timedelta(minutes=20)
CLAIM2_AT = NOW + timedelta(minutes=25)
COMPLETE_AT = NOW + timedelta(minutes=30)
FAIL_AT = NOW + timedelta(minutes=30)
DEADLINE = NOW + timedelta(hours=2)
EXPIRE_AT = NOW + timedelta(hours=2, minutes=5)
LEASE_UNTIL = NOW + timedelta(minutes=40)
RENEWED_UNTIL = NOW + timedelta(minutes=50)
LEASE2_UNTIL = NOW + timedelta(minutes=55)
RECLAIM_AT = NOW + timedelta(minutes=42)
RECLAIMED_UNTIL = NOW + timedelta(minutes=65)
RECLAIM2_AT = NOW + timedelta(minutes=70)
RECLAIM2_UNTIL = NOW + timedelta(minutes=80)
MICROSECOND = timedelta(microseconds=1)

SHA_A = "a" * 64
SHA_B = "b" * 64
INPUT_REF = "runs/run-1/research/candidate-1.json"
OUTPUT_REF = "runs/run-1/staging/candidate-1.out.json"

LEASE_OWNER = "worker-t2-3"
CLAIM_TOKEN = "claim-4f2a1b"
SECOND_TOKEN = "claim-9e31d0"
RECLAIM_TOKEN = "claim-7c4e9a"
RECLAIM2_TOKEN = "claim-b1f603"
STALE_TOKEN = "claim-forged-e0f1"
RUNTIME_REF = "prefect-run-9d7f"

INVALID_OUTPUT_TASK = ErrorClassification(
    error_class=ErrorClass.INVALID_OUTPUT, error_scope=ErrorScope.TASK
)
TRANSIENT_TASK = ErrorClassification(
    error_class=ErrorClass.TRANSIENT, error_scope=ErrorScope.TASK
)
INVALID_OUTPUT_CANDIDATE = ErrorClassification(
    error_class=ErrorClass.INVALID_OUTPUT, error_scope=ErrorScope.CANDIDATE
)
DEADLINE_OCCURRENCE = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)

EVENT_COLUMNS = frozenset(
    {
        "id",
        "schema_version",
        "job_id",
        "sequence",
        "idempotency_key",
        "fingerprint",
        "prior_job_json",
        "command_json",
        "result_json",
        "prior_status",
        "result_status",
        "prior_attempt_count",
        "result_attempt_count",
        "recorded_at",
    }
)

SECRETS = (
    "job-secret-9f",
    "key-secret-4a2b",
    "tok-secret-77",
    "hash-secret" + "c" * 53,
    "ref-secret-31",
)


def _identity(
    job_id: str = "job-1",
    idempotency_key: str = "idem-1",
    *,
    subject_id: str = "candidate-9a",
) -> JobIdentity:
    return JobIdentity(
        job_id=job_id,
        job_type="t2.research",
        subject_type=JobSubjectType.CANDIDATE,
        subject_id=subject_id,
        idempotency_key=idempotency_key,
    )


def _scheduled_job(
    job_id: str = "job-1",
    idempotency_key: str | None = None,
    *,
    subject_id: str = "candidate-9a",
    max_attempts: int = 3,
    **overrides,
) -> DomainJob:
    fields = {
        "identity": _identity(
            job_id,
            idempotency_key or f"idem-{job_id}",
            subject_id=subject_id,
        ),
        "status": JobStatus.SCHEDULED,
        "scheduled_at": SCHEDULED_AT,
        "deadline_at": DEADLINE,
        "attempt_count": 0,
        "max_attempts": max_attempts,
        "input_ref": INPUT_REF,
        "input_hash": SHA_A,
        "created_at": NOW - timedelta(minutes=5),
    }
    fields.update(overrides)
    return DomainJob(**fields)


def _claim_command(
    key: str = "k-claim",
    *,
    attempt: int = 0,
    occurred_at: datetime = CLAIM_AT,
    lease_owner: str = LEASE_OWNER,
    claim_token: str = CLAIM_TOKEN,
    lease_until: datetime = LEASE_UNTIL,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        lease_owner=lease_owner,
        claim_token=claim_token,
        lease_until=lease_until,
    )


def _start_command(
    token: str = CLAIM_TOKEN,
    key: str = "k-start",
    *,
    attempt: int = 1,
    occurred_at: datetime = START_AT,
    runtime_ref: str | None = RUNTIME_REF,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.START,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=token,
        runtime_ref=runtime_ref,
    )


def _renew_command(
    key: str = "k-renew",
    *,
    attempt: int = 1,
    occurred_at: datetime = RENEW_AT,
    lease_owner: str = LEASE_OWNER,
    claim_token: str = CLAIM_TOKEN,
    lease_until: datetime = RENEWED_UNTIL,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.RENEW,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        lease_owner=lease_owner,
        claim_token=claim_token,
        lease_until=lease_until,
    )


def _reclaim_command(
    key: str = "k-reclaim",
    *,
    attempt: int = 1,
    occurred_at: datetime = RECLAIM_AT,
    lease_owner: str = LEASE_OWNER,
    claim_token: str = RECLAIM_TOKEN,
    lease_until: datetime = RECLAIMED_UNTIL,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.RECLAIM,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        lease_owner=lease_owner,
        claim_token=claim_token,
        lease_until=lease_until,
    )


def _complete_command(
    token: str = CLAIM_TOKEN,
    key: str = "k-complete",
    *,
    attempt: int = 1,
    occurred_at: datetime = COMPLETE_AT,
    output_ref: str = OUTPUT_REF,
    output_hash: str = SHA_B,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.COMPLETE,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=token,
        output_ref=output_ref,
        output_hash=output_hash,
    )


def _fail_command(
    token: str = CLAIM_TOKEN,
    key: str = "k-fail",
    *,
    attempt: int = 1,
    occurred_at: datetime = FAIL_AT,
    classification: ErrorClassification = INVALID_OUTPUT_TASK,
    output_ref: str | None = None,
    output_hash: str | None = None,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.FAIL,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=token,
        output_ref=output_ref,
        output_hash=output_hash,
        error_classification=classification,
    )


def _requeue_command(
    token: str = CLAIM_TOKEN,
    key: str = "k-requeue",
    *,
    attempt: int = 1,
    occurred_at: datetime = REQUEUE_AT,
    classification: ErrorClassification | None = None,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.REQUEUE,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=token,
        error_classification=classification,
    )


def _expire_command(
    key: str = "k-expire",
    *,
    attempt: int = 0,
    occurred_at: datetime = EXPIRE_AT,
    classification: ErrorClassification = DEADLINE_OCCURRENCE,
) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.EXPIRE,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        error_classification=classification,
    )


def _open(tmp_path: Path, name: str = "v3-events.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _downgrade_to_v3(path: Path) -> Path:
    """Leave an exact v3 store: full v3 DDL, no capability markers."""
    _mutate(
        path,
        "DELETE FROM v3_schema_migrations WHERE version >= 4",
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


def _downgrade_to_v4(path: Path) -> Path:
    """Leave an exact v4 store: no v5 reclaim capability marker."""
    _mutate(
        path,
        "DELETE FROM v3_schema_migrations WHERE version >= 5",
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


def _downgrade_to_v2(path: Path) -> Path:
    """Leave an exact v2 store: no event ledger table."""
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


def _downgrade_to_v1(path: Path) -> Path:
    """Leave an exact v1 store: no job tables at all."""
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


def _event_count(store: CandidateStore, job_id: str = "job-1") -> int:
    return int(
        store.conn.execute(
            "SELECT COUNT(*) FROM job_transition_events WHERE job_id = ?",
            (job_id,),
        ).fetchone()[0]
    )


def _claimed(
    repo,
    *,
    job_id: str = "job-1",
    key: str = "k-claim",
    token: str = CLAIM_TOKEN,
):
    """Create the job and claim it once."""
    repo.create(_scheduled_job(job_id))
    return repo.apply_transition(job_id, _claim_command(key, claim_token=token))


def _running(
    repo,
    *,
    job_id: str = "job-1",
    claim_key: str = "k-claim",
    start_key: str = "k-start",
    token: str = CLAIM_TOKEN,
):
    _claimed(repo, job_id=job_id, key=claim_key, token=token)
    return repo.apply_transition(job_id, _start_command(token, start_key))


# -- fresh v3 ledger shape ----------------------------------------------------


def test_fresh_store_initializes_the_event_ledger_shape(tmp_path):
    with _open(tmp_path) as store:
        assert V3_SCHEMA_VERSION == 15
        repo = store.job_repository()
        repo.create(_scheduled_job())

        columns = {
            str(row[1])
            for row in store.conn.execute("PRAGMA table_info(job_transition_events)")
        }
        assert columns == EVENT_COLUMNS

        pk = [
            str(row[1])
            for row in store.conn.execute("PRAGMA table_info(job_transition_events)")
            if int(row[5]) > 0
        ]
        assert pk == ["id"]

        unique = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute("PRAGMA index_list(job_transition_events)")
            if row[2]
        }
        assert ("job_id", "sequence") in unique
        assert ("job_id", "idempotency_key") in unique

        fk = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in store.conn.execute(
                "PRAGMA foreign_key_list(job_transition_events)"
            )
        }
        assert ("job_id", "jobs", "job_id") in fk
        assert (
            store.conn.execute("SELECT COUNT(*) FROM job_transition_events").fetchone()[
                0
            ]
            == 0
        )
        # The fresh store carries the cumulative ledger, the v4 and v5
        # capability markers included.
        assert _ledger(store.path) == [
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


_EVENT_INSERT = (
    "INSERT INTO job_transition_events (schema_version, job_id, "
    "sequence, idempotency_key, fingerprint, prior_job_json, "
    "command_json, result_json, prior_status, result_status, "
    "prior_attempt_count, result_attempt_count, recorded_at) "
    "VALUES ({version}, {job!r}, {sequence}, {key!r}, {fingerprint!r}, "
    "'{{}}', '{{}}', '{{}}', {prior_status!r}, {result_status!r}, "
    "{prior_attempt}, {result_attempt}, '2026-09-06T01:00:00Z')"
)


def _ledger_row(**overrides):
    row = {
        "version": 1,
        "job": "job-1",
        "sequence": 1,
        "key": "k",
        "fingerprint": "f" * 64,
        "prior_status": "scheduled",
        "result_status": "claimed",
        "prior_attempt": 0,
        "result_attempt": 1,
    }
    row.update(overrides)
    return _EVENT_INSERT.format(**row)


def test_event_ledger_check_constraints_reject_invalid_writes(tmp_path):
    # The write-path half of the ledger's fail-closed guarantee.
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        statements = [
            _ledger_row(version=0),
            _ledger_row(sequence=0),
            _ledger_row(fingerprint="NOTHEX"),
            _ledger_row(fingerprint="F" * 64),
            _ledger_row(prior_status="bogus"),
            _ledger_row(result_status="nope"),
            _ledger_row(prior_attempt=-1),
            _ledger_row(result_attempt=0.5),
            # The foreign key binds every event to its job projection.
            _ledger_row(job="no-such-job"),
        ]
        for statement in statements:
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(statement)
        assert _event_count(store) == 0


def test_required_ledger_shapes_are_validated_on_reopen(tmp_path):
    cases = {
        "missing-table": ("DROP TABLE job_transition_events",),
        "reshaped-columns": (
            "DROP TABLE job_transition_events",
            "CREATE TABLE job_transition_events (id INTEGER PRIMARY KEY, "
            "job_id TEXT NOT NULL REFERENCES jobs(job_id))",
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

    # A rebuilt table without the (job_id, idempotency_key) unique edge
    # fails closed on reopen even though every column is present.
    path = tmp_path / "dropped-key.db"
    with _open(tmp_path, "dropped-key.db"):
        pass
    _mutate(
        path,
        "DROP TABLE job_transition_events",
        """
        CREATE TABLE job_transition_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (schema_version > 0),
          job_id TEXT NOT NULL REFERENCES jobs(job_id),
          sequence INTEGER NOT NULL CHECK (sequence >= 1),
          idempotency_key TEXT NOT NULL,
          fingerprint TEXT NOT NULL,
          prior_job_json TEXT NOT NULL,
          command_json TEXT NOT NULL,
          result_json TEXT NOT NULL,
          prior_status TEXT NOT NULL,
          result_status TEXT NOT NULL,
          prior_attempt_count INTEGER NOT NULL,
          result_attempt_count INTEGER NOT NULL,
          recorded_at TEXT NOT NULL,
          UNIQUE (job_id, sequence)
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"

    # Dropping the jobs foreign key edge equally fails closed.
    path = tmp_path / "dropped-fk.db"
    with _open(tmp_path, "dropped-fk.db"):
        pass
    _mutate(
        path,
        "DROP TABLE job_transition_events",
        """
        CREATE TABLE job_transition_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (schema_version > 0),
          job_id TEXT NOT NULL,
          sequence INTEGER NOT NULL CHECK (sequence >= 1),
          idempotency_key TEXT NOT NULL,
          fingerprint TEXT NOT NULL,
          prior_job_json TEXT NOT NULL,
          command_json TEXT NOT NULL,
          result_json TEXT NOT NULL,
          prior_status TEXT NOT NULL,
          result_status TEXT NOT NULL,
          prior_attempt_count INTEGER NOT NULL,
          result_attempt_count INTEGER NOT NULL,
          recorded_at TEXT NOT NULL,
          UNIQUE (job_id, sequence),
          UNIQUE (job_id, idempotency_key)
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_partial_unique_indexes_do_not_satisfy_the_required_keys(tmp_path):
    # A partial unique index covers only rows matching its WHERE clause,
    # so it does not enforce all-row sequence or command-key uniqueness:
    # each required event edge fails closed when only a partial index
    # provides it, exactly like the lookup-index rule.
    rebuild = (
        "DROP TABLE job_transition_events",
        """
        CREATE TABLE job_transition_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (schema_version > 0),
          job_id TEXT NOT NULL REFERENCES jobs(job_id),
          sequence INTEGER NOT NULL CHECK (sequence >= 1),
          idempotency_key TEXT NOT NULL,
          fingerprint TEXT NOT NULL,
          prior_job_json TEXT NOT NULL,
          command_json TEXT NOT NULL,
          result_json TEXT NOT NULL,
          prior_status TEXT NOT NULL,
          result_status TEXT NOT NULL,
          prior_attempt_count INTEGER NOT NULL,
          result_attempt_count INTEGER NOT NULL,
          recorded_at TEXT NOT NULL
        )
        """,
    )
    cases = {
        "sequence-edge": (
            "CREATE UNIQUE INDEX idx_evt_sequence "
            "ON job_transition_events(job_id, sequence) WHERE sequence > 1",
            "CREATE UNIQUE INDEX idx_evt_key "
            "ON job_transition_events(job_id, idempotency_key)",
        ),
        "key-edge": (
            "CREATE UNIQUE INDEX idx_evt_sequence "
            "ON job_transition_events(job_id, sequence)",
            "CREATE UNIQUE INDEX idx_evt_key "
            "ON job_transition_events(job_id, idempotency_key) "
            "WHERE sequence > 1",
        ),
        "both-edges": (
            "CREATE UNIQUE INDEX idx_evt_sequence "
            "ON job_transition_events(job_id, sequence) WHERE sequence > 1",
            "CREATE UNIQUE INDEX idx_evt_key "
            "ON job_transition_events(job_id, idempotency_key) "
            "WHERE sequence > 1",
        ),
    }
    for name, index_statements in cases.items():
        path = tmp_path / f"partial-unique-{name}.db"
        with _open(tmp_path, f"partial-unique-{name}.db"):
            pass
        _mutate(path, *rebuild, *index_statements)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "malformed_schema"


# -- v2 -> v3 migration -------------------------------------------------------


def test_exact_v2_store_upgrades_to_v3_preserving_rows(tmp_path):
    path = tmp_path / "migrate.db"
    with _open(tmp_path, "migrate.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.create(_scheduled_job("job-2", subject_id="candidate-2"))

    _downgrade_to_v2(path)
    assert "job_transition_events" not in _table_names(path)
    assert _ledger(path) == [
        (1, "candidate-store-v1"),
        (2, "job-store-v1"),
    ]

    before = _dump_jobs(path)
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
        assert "job_transition_events" in _table_names(path)
        assert _dump_jobs(path) == before
        # The migrated store accepts transitions immediately.
        repo = store.job_repository()
        result = repo.apply_transition("job-1", _claim_command())
        assert result.result_status is JobStatus.CLAIMED
        assert len(repo.events("job-1")) == 1


def test_v2_to_v3_migration_rolls_back_ddl_and_ledger_together(tmp_path):
    path = tmp_path / "rollback.db"
    with _open(tmp_path, "rollback.db"):
        pass
    _downgrade_to_v2(path)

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

    assert "job_transition_events" not in _table_names(path)
    assert _ledger(path) == [
        (1, "candidate-store-v1"),
        (2, "job-store-v1"),
    ]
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


def test_partial_v3_shape_with_v2_ledger_rejected(tmp_path):
    path = tmp_path / "partial.db"
    with _open(tmp_path, "partial.db"):
        pass
    _downgrade_to_v2(path)
    _mutate(
        path,
        "CREATE TABLE job_transition_events (id INTEGER PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_partial_v3_shape_with_v1_ledger_rejects_before_any_migration(tmp_path):
    # A v1 ledger carrying a v3-owned table is an ambiguous partial
    # future generation: the v1 -> v2 migration must not commit first.
    path = tmp_path / "v1-partial-v3.db"
    with _open(tmp_path, "v1-partial-v3.db"):
        pass
    _downgrade_to_v1(path)
    _mutate(
        path,
        "CREATE TABLE job_transition_events (id INTEGER PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    # Fail-before-mutation: no lower migration was applied.
    assert _ledger(path) == [(1, "candidate-store-v1")]
    assert "jobs" not in _table_names(path)


def test_concurrent_exact_v2_upgrades_both_opens_succeed(tmp_path, monkeypatch):
    path = tmp_path / "race.db"
    with _open(tmp_path, "race.db"):
        pass
    _downgrade_to_v2(path)

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-1") is None
        finally:
            state["injecting"] = False
        # The stale observation this opener actually made.
        return [
            schema_module.V3_MIGRATION_V1,
            schema_module.V3_MIGRATION_V2,
        ]

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-1") is None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                "AND name = 'job_transition_events'"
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


def test_exact_v5_reopen_is_a_noop(tmp_path):
    path = tmp_path / "reopen.db"
    with _open(tmp_path, "reopen.db") as store:
        _claimed(store.job_repository())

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
        repo = store.job_repository()
        assert ledger_with_timestamps() == first
        assert len(repo.events("job-1")) == 1
        assert repo.get("job-1").status is JobStatus.CLAIMED
    assert ledger_with_timestamps() == first


# -- v3 -> v4 capability-marker migration -------------------------------------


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


def test_exact_v3_store_upgrades_to_v4_marker_preserving_rows(tmp_path):
    path = tmp_path / "marker.db"
    with _open(tmp_path, "marker.db") as store:
        repo = store.job_repository()
        _running(repo)

    _downgrade_to_v3(path)
    assert _ledger(path) == [
        (1, "candidate-store-v1"),
        (2, "job-store-v1"),
        (3, "job-transition-events-v1"),
    ]

    jobs_before = _dump_jobs(path)
    events_before = _dump_events(path)
    with CandidateStore.open(path) as store:
        # The marker commits alone: no table is created or reshaped and
        # every job and event row survives byte-for-byte. The walk now
        # continues through the ledger-only v5 reclaim marker too.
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
        assert _dump_jobs(path) == jobs_before
        assert _dump_events(path) == events_before
        # The marked store accepts renewal immediately.
        repo = store.job_repository()
        result = repo.apply_transition("job-1", _renew_command())
        assert result.kind is JobTransitionKind.RENEW
        assert result.result_status is JobStatus.RUNNING
        assert repo.get("job-1").lease_until == RENEWED_UNTIL
        assert len(repo.events("job-1")) == 3


def test_v4_marker_rolls_back_its_ledger_row_alone(tmp_path):
    path = tmp_path / "marker-rollback.db"
    with _open(tmp_path, "marker-rollback.db"):
        pass
    _downgrade_to_v3(path)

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

    # The failed marker upgrade wrote nothing.
    assert _ledger(path) == [
        (1, "candidate-store-v1"),
        (2, "job-store-v1"),
        (3, "job-transition-events-v1"),
    ]
    with CandidateStore.open(path):
        assert _ledger(path)[3] == (4, "job-lease-renewal-v1")
        assert _ledger(path)[4] == (5, "job-expired-lease-reclaim-v1")


def test_concurrent_exact_v3_upgrades_both_opens_succeed(tmp_path, monkeypatch):
    path = tmp_path / "marker-race.db"
    with _open(tmp_path, "marker-race.db"):
        pass
    _downgrade_to_v3(path)

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-1") is None
        finally:
            state["injecting"] = False
        # The stale observation this opener actually made.
        return [
            schema_module.V3_MIGRATION_V1,
            schema_module.V3_MIGRATION_V2,
            schema_module.V3_MIGRATION_V3,
        ]

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-1") is None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 4"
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


def test_v5_store_fences_older_binaries_and_a_newer_ledger_fences_this_one(
    tmp_path, monkeypatch
):
    path = tmp_path / "fence.db"
    with _open(tmp_path, "fence.db"):
        pass

    # A v5 store opened by an older binary — a pre-C2a binary that
    # only knows v6, a pre-C3b binary that only knows v4, or a pre-C3a
    # binary that only knows v3 — is rejected as a newer schema and
    # never mutated.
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


# -- v4 -> v5 capability-marker migration -------------------------------------


def test_exact_v4_store_upgrades_to_v5_marker_preserving_rows(tmp_path):
    path = tmp_path / "reclaim-marker.db"
    with _open(tmp_path, "reclaim-marker.db") as store:
        repo = store.job_repository()
        _running(repo)

    _downgrade_to_v4(path)
    assert _ledger(path) == [
        (1, "candidate-store-v1"),
        (2, "job-store-v1"),
        (3, "job-transition-events-v1"),
        (4, "job-lease-renewal-v1"),
    ]

    jobs_before = _dump_jobs(path)
    events_before = _dump_events(path)
    with CandidateStore.open(path) as store:
        # The marker commits alone: no table is created or reshaped and
        # every job and event row survives byte-for-byte.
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
        assert _dump_jobs(path) == jobs_before
        assert _dump_events(path) == events_before
        # The marked store accepts reclaim immediately: the running
        # lease has expired by the reclaim occurrence time.
        repo = store.job_repository()
        result = repo.apply_transition("job-1", _reclaim_command())
        assert result.kind is JobTransitionKind.RECLAIM
        assert result.result_status is JobStatus.CLAIMED
        assert repo.get("job-1").claim_token == RECLAIM_TOKEN
        assert len(repo.events("job-1")) == 3

    # An exact v5 reopen walks only the v6 ledger row and stays a no-op
    # from there.
    with CandidateStore.open(path):
        assert _ledger(path)[4] == (5, "job-expired-lease-reclaim-v1")
        assert _ledger(path)[5] == (6, "job-deadline-due-selection-v1")


def test_v5_marker_rolls_back_its_ledger_row_alone(tmp_path):
    path = tmp_path / "reclaim-marker-rollback.db"
    with _open(tmp_path, "reclaim-marker-rollback.db"):
        pass
    _downgrade_to_v4(path)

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

    # The failed marker upgrade wrote nothing.
    assert _ledger(path) == [
        (1, "candidate-store-v1"),
        (2, "job-store-v1"),
        (3, "job-transition-events-v1"),
        (4, "job-lease-renewal-v1"),
    ]
    with CandidateStore.open(path):
        assert _ledger(path)[4] == (5, "job-expired-lease-reclaim-v1")


def test_concurrent_exact_v4_upgrades_both_opens_succeed(tmp_path, monkeypatch):
    path = tmp_path / "reclaim-marker-race.db"
    with _open(tmp_path, "reclaim-marker-race.db"):
        pass
    _downgrade_to_v4(path)

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-1") is None
        finally:
            state["injecting"] = False
        # The stale observation this opener actually made.
        return [
            schema_module.V3_MIGRATION_V1,
            schema_module.V3_MIGRATION_V2,
            schema_module.V3_MIGRATION_V3,
            schema_module.V3_MIGRATION_V4,
        ]

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-1") is None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 5"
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


# -- the declared lifecycle kinds, atomically ----------------------------------


def test_full_lifecycle_records_each_edge_with_kernel_identical_results(
    tmp_path,
):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        job = repo.create(_scheduled_job())

        claim = _claim_command()
        result = repo.apply_transition("job-1", claim)
        assert result == apply_job_transition(job, claim)
        assert repo.get("job-1") == result.job

        start = _start_command(CLAIM_TOKEN, "k-start")
        result = repo.apply_transition("job-1", start)
        assert result == apply_job_transition(repo.events("job-1")[0].result.job, start)
        assert repo.get("job-1") == result.job

        requeue = _requeue_command(CLAIM_TOKEN, "k-requeue")
        result = repo.apply_transition("job-1", requeue)
        assert result.prior_status is JobStatus.RUNNING
        assert result.result_status is JobStatus.SCHEDULED
        assert result.result_attempt_count == 1
        assert repo.get("job-1") == result.job

        claim2 = _claim_command(
            "k-claim-2",
            attempt=1,
            occurred_at=CLAIM2_AT,
            claim_token=SECOND_TOKEN,
            lease_until=LEASE2_UNTIL,
        )
        result = repo.apply_transition("job-1", claim2)
        assert result.result_attempt_count == 2

        start2 = _start_command(SECOND_TOKEN, "k-start-2", attempt=2)
        result = repo.apply_transition("job-1", start2)
        assert result.job.runtime_ref == RUNTIME_REF

        complete = _complete_command(SECOND_TOKEN, "k-complete", attempt=2)
        result = repo.apply_transition("job-1", complete)
        assert result.result_status is JobStatus.COMPLETED

        events = repo.events("job-1")
        assert [event.sequence for event in events] == [1, 2, 3, 4, 5, 6]
        assert [event.command.kind for event in events] == [
            JobTransitionKind.CLAIM,
            JobTransitionKind.START,
            JobTransitionKind.REQUEUE,
            JobTransitionKind.CLAIM,
            JobTransitionKind.START,
            JobTransitionKind.COMPLETE,
        ]
        assert [event.result.result_status for event in events] == [
            JobStatus.CLAIMED,
            JobStatus.RUNNING,
            JobStatus.SCHEDULED,
            JobStatus.CLAIMED,
            JobStatus.RUNNING,
            JobStatus.COMPLETED,
        ]
        assert repo.get("job-1") == events[-1].result.job
        assert _event_count(store) == 6


def test_events_bind_the_complete_frozen_evidence(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        job = repo.create(_scheduled_job())
        claim = _claim_command()
        result = repo.apply_transition("job-1", claim)

        (event,) = repo.events("job-1")
        assert isinstance(event, JobTransitionEventRecord)
        assert event.schema_version == JOB_TRANSITION_EVENT_SCHEMA_VERSION
        assert event.job_id == "job-1"
        assert event.sequence == 1
        assert event.idempotency_key == claim.idempotency_key
        assert event.fingerprint == job_transition_semantic_fingerprint(claim)
        assert event.prior_job == job
        assert event.command == claim
        assert event.result == result
        assert event.recorded_at.utcoffset() == timedelta(0)

        row = store.conn.execute(
            "SELECT schema_version, job_id, sequence, idempotency_key, "
            "fingerprint, prior_status, result_status, "
            "prior_attempt_count, result_attempt_count, recorded_at "
            "FROM job_transition_events"
        ).fetchone()
        assert row["schema_version"] == JOB_TRANSITION_EVENT_SCHEMA_VERSION
        assert row["job_id"] == "job-1"
        assert row["sequence"] == 1
        assert row["idempotency_key"] == claim.idempotency_key
        assert row["fingerprint"] == event.fingerprint
        assert row["prior_status"] == "scheduled"
        assert row["result_status"] == "claimed"
        assert row["prior_attempt_count"] == 0
        assert row["result_attempt_count"] == 1
        assert row["recorded_at"].endswith("Z")


def test_requeue_from_claimed_fail_and_expire_edges_apply(tmp_path):
    with _open(tmp_path, "claimed-requeue.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        result = repo.apply_transition("job-1", _requeue_command(CLAIM_TOKEN, "k-rq"))
        assert result.prior_status is JobStatus.CLAIMED
        assert result.result_status is JobStatus.SCHEDULED
        assert repo.events("job-1")[-1].command.kind is JobTransitionKind.REQUEUE

    with _open(tmp_path, "fail-claimed.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        result = repo.apply_transition("job-1", _fail_command(CLAIM_TOKEN, "k-fail"))
        assert result.prior_status is JobStatus.CLAIMED
        assert result.result_status is JobStatus.FAILED
        assert result.job.error_classification == INVALID_OUTPUT_TASK

    with _open(tmp_path, "fail-running.db") as store:
        repo = store.job_repository()
        _running(repo)
        result = repo.apply_transition(
            "job-1",
            _fail_command(CLAIM_TOKEN, "k-fail", classification=TRANSIENT_TASK),
        )
        assert result.prior_status is JobStatus.RUNNING
        assert result.result_status is JobStatus.FAILED

    with _open(tmp_path, "fail-partial-output.db") as store:
        repo = store.job_repository()
        _running(repo)
        result = repo.apply_transition(
            "job-1",
            _fail_command(
                CLAIM_TOKEN,
                "k-fail",
                output_ref="runs/run-1/partial.json",
                output_hash="c" * 64,
            ),
        )
        assert result.job.output_ref == "runs/run-1/partial.json"


def test_expire_from_scheduled_claimed_and_running(tmp_path):
    with _open(tmp_path, "expire-scheduled.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        result = repo.apply_transition("job-1", _expire_command())
        assert result.prior_status is JobStatus.SCHEDULED
        assert result.result_status is JobStatus.EXPIRED
        assert result.job.completed_at == EXPIRE_AT

    with _open(tmp_path, "expire-claimed.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        result = repo.apply_transition(
            "job-1", _expire_command(attempt=1, key="k-expire-1")
        )
        assert result.prior_status is JobStatus.CLAIMED
        assert result.result_status is JobStatus.EXPIRED
        assert repo.get("job-1").claim_token is None

    with _open(tmp_path, "expire-running.db") as store:
        repo = store.job_repository()
        _running(repo)
        result = repo.apply_transition(
            "job-1", _expire_command(attempt=1, key="k-expire-1")
        )
        assert result.prior_status is JobStatus.RUNNING
        assert result.result_status is JobStatus.EXPIRED


def test_transition_out_of_terminal_state_fails_closed(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _running(repo)
        repo.apply_transition("job-1", _complete_command())
        with pytest.raises(IllegalEdgeRejection):
            repo.apply_transition(
                "job-1",
                _requeue_command(CLAIM_TOKEN, "k-late", attempt=1),
            )
        assert _event_count(store) == 3


# -- same-key replay ----------------------------------------------------------


def test_exact_replay_returns_original_result_with_no_write(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        claim = _claim_command()
        first = repo.apply_transition("job-1", claim)
        recorded_at = store.conn.execute(
            "SELECT recorded_at FROM job_transition_events"
        ).fetchone()[0]

        again = repo.apply_transition("job-1", claim)
        assert again == first
        assert _event_count(store) == 1
        assert (
            store.conn.execute(
                "SELECT recorded_at FROM job_transition_events"
            ).fetchone()[0]
            == recorded_at
        )
        assert repo.get("job-1") == first.job


def test_replay_after_later_advancement_returns_the_original_result(
    tmp_path,
):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        claim = _claim_command()
        first = repo.apply_transition("job-1", claim)
        repo.apply_transition("job-1", _start_command())
        repo.apply_transition("job-1", _complete_command())

        replayed = repo.apply_transition("job-1", claim)
        assert replayed == first
        assert replayed.result_status is JobStatus.CLAIMED
        # No write happened: still exactly three events and the head is
        # the completed snapshot.
        assert _event_count(store) == 3
        assert repo.get("job-1").status is JobStatus.COMPLETED


def test_replay_survives_store_reopen(tmp_path):
    path = tmp_path / "replay-reopen.db"
    claim = _claim_command()
    with _open(tmp_path, "replay-reopen.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        first = repo.apply_transition("job-1", claim)
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        assert repo.apply_transition("job-1", claim) == first
        assert _event_count(store) == 1


def test_replay_proves_current_chain_and_head_before_returning(tmp_path):
    # A CHECK-valid projection row mutated away from the chain head must
    # never replay the originally recorded result.
    path = tmp_path / "replay-head.db"
    claim = _claim_command()
    with _open(tmp_path, "replay-head.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-1", claim)
        repo.apply_transition("job-1", _start_command())
    _mutate(path, "UPDATE jobs SET attempt_count = 2")

    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        with pytest.raises(JobEventCorruption) as excinfo:
            repo.apply_transition("job-1", claim)
        message = str(excinfo.value)
        for secret in ("job-1", "k-claim", CLAIM_TOKEN, LEASE_OWNER):
            assert secret not in message
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        # The failed replay wrote nothing and left no transaction open.
        assert _event_count(store) == 2
        assert (
            store.conn.execute(
                "SELECT attempt_count FROM jobs WHERE job_id = 'job-1'"
            ).fetchone()[0]
            == 2
        )
        assert not store.conn.in_transaction


def test_replay_proves_the_chain_before_reporting_a_semantic_conflict(tmp_path):
    # The same head corruption, but the replayed command differs
    # semantically under the recorded key: the corruption surfaces,
    # never the conflict.
    path = tmp_path / "replay-conflict.db"
    with _open(tmp_path, "replay-conflict.db") as store:
        repo = store.job_repository()
        _claimed(repo)
    _mutate(path, "UPDATE jobs SET attempt_count = 2")
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().apply_transition(
                "job-1", _claim_command("k-claim", claim_token=STALE_TOKEN)
            )
        assert _event_count(store) == 1


def test_replay_with_undecodable_current_row_fails_closed(tmp_path):
    # A current row that no longer reconstructs as a DomainJob fails
    # closed before any replay decision.
    path = tmp_path / "replay-current.db"
    claim = _claim_command()
    with _open(tmp_path, "replay-current.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-1", claim)
    _mutate(path, "UPDATE jobs SET scheduled_at = 'ts-SECRET-not-a-time'")

    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        with pytest.raises(JobSnapshotCorruption) as excinfo:
            repo.apply_transition("job-1", claim)
        assert "SECRET" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        assert _event_count(store) == 1
        assert not store.conn.in_transaction


# -- semantic fingerprint coverage --------------------------------------------


def test_fingerprint_covers_all_semantic_fields_except_the_key():
    base = _claim_command()
    same_other_key = _claim_command(key="different-key")
    assert job_transition_semantic_fingerprint(
        same_other_key
    ) == job_transition_semantic_fingerprint(base)

    variations = {
        "kind": _start_command(),
        "expected_attempt_count": _claim_command(attempt=1),
        "occurred_at": _claim_command(occurred_at=CLAIM_AT + MICROSECOND),
        "lease_owner": _claim_command(lease_owner="other-worker"),
        "claim_token": _claim_command(claim_token=STALE_TOKEN),
        "lease_until": _claim_command(lease_until=LEASE_UNTIL + MICROSECOND),
    }
    base_fingerprint = job_transition_semantic_fingerprint(base)
    for name, command in variations.items():
        assert job_transition_semantic_fingerprint(command) != base_fingerprint, name

    # Runtime, output, and error evidence families participate through
    # the kinds that may carry them.
    start = _start_command()
    assert job_transition_semantic_fingerprint(
        _start_command(runtime_ref="prefect-run-other")
    ) != job_transition_semantic_fingerprint(start)
    complete = _complete_command()
    assert job_transition_semantic_fingerprint(
        _complete_command(output_ref="runs/other.json")
    ) != job_transition_semantic_fingerprint(complete)
    assert job_transition_semantic_fingerprint(
        _complete_command(output_hash="c" * 64)
    ) != job_transition_semantic_fingerprint(complete)
    fail = _fail_command()
    assert job_transition_semantic_fingerprint(
        _fail_command(classification=TRANSIENT_TASK)
    ) != job_transition_semantic_fingerprint(fail)
    assert job_transition_semantic_fingerprint(
        _fail_command(classification=INVALID_OUTPUT_CANDIDATE)
    ) != job_transition_semantic_fingerprint(fail)
    requeue = _requeue_command()
    assert job_transition_semantic_fingerprint(
        _requeue_command(classification=TRANSIENT_TASK)
    ) != job_transition_semantic_fingerprint(requeue)

    # Renew: the lease triple families all participate.
    renew = _renew_command()
    assert job_transition_semantic_fingerprint(
        _renew_command(lease_until=LEASE2_UNTIL)
    ) != job_transition_semantic_fingerprint(renew)
    assert job_transition_semantic_fingerprint(
        _renew_command(lease_owner="other-worker")
    ) != job_transition_semantic_fingerprint(renew)
    assert job_transition_semantic_fingerprint(
        _renew_command(claim_token=STALE_TOKEN)
    ) != job_transition_semantic_fingerprint(renew)


def test_same_key_different_semantics_conflicts_for_every_family(tmp_path):
    # The claim families conflict against a recorded claim key.
    claim_variations = {
        "kind": _start_command(CLAIM_TOKEN, "k-claim"),
        "expected_attempt_count": _claim_command(attempt=1),
        "occurred_at": _claim_command(occurred_at=CLAIM_AT + MICROSECOND),
        "lease_owner": _claim_command(lease_owner="other-worker"),
        "claim_token": _claim_command(claim_token=STALE_TOKEN),
        "lease_until": _claim_command(lease_until=LEASE_UNTIL + MICROSECOND),
    }
    with _open(tmp_path, "claim-families.db") as store:
        repo = store.job_repository()
        original = _claimed(repo)
        for name, command in claim_variations.items():
            with pytest.raises(JobTransitionConflict, match="semantic"):
                repo.apply_transition("job-1", command)
            assert repo.get("job-1") == original.job
            assert _event_count(store) == 1

    # start: the runtime ref family.
    with _open(tmp_path, "start-family.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        repo.apply_transition("job-1", _start_command())
        with pytest.raises(JobTransitionConflict):
            repo.apply_transition(
                "job-1", _start_command(runtime_ref="prefect-run-other")
            )
        assert _event_count(store) == 2

    # complete: the output ref and output hash families.
    with _open(tmp_path, "complete-families.db") as store:
        repo = store.job_repository()
        _running(repo)
        repo.apply_transition("job-1", _complete_command())
        with pytest.raises(JobTransitionConflict):
            repo.apply_transition(
                "job-1", _complete_command(output_ref="runs/other.json")
            )
        with pytest.raises(JobTransitionConflict):
            repo.apply_transition("job-1", _complete_command(output_hash="c" * 64))
        assert _event_count(store) == 3

    # fail: the error class and error scope families.
    with _open(tmp_path, "fail-families.db") as store:
        repo = store.job_repository()
        _running(repo)
        repo.apply_transition("job-1", _fail_command(CLAIM_TOKEN, "k-fail"))
        with pytest.raises(JobTransitionConflict):
            repo.apply_transition(
                "job-1",
                _fail_command(CLAIM_TOKEN, "k-fail", classification=TRANSIENT_TASK),
            )
        with pytest.raises(JobTransitionConflict):
            repo.apply_transition(
                "job-1",
                _fail_command(
                    CLAIM_TOKEN,
                    "k-fail",
                    classification=INVALID_OUTPUT_CANDIDATE,
                ),
            )
        assert _event_count(store) == 3

    # requeue: the audit classification family participates too.
    with _open(tmp_path, "requeue-family.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        repo.apply_transition("job-1", _requeue_command(CLAIM_TOKEN, "k-rq"))
        with pytest.raises(JobTransitionConflict):
            repo.apply_transition(
                "job-1",
                _requeue_command(CLAIM_TOKEN, "k-rq", classification=TRANSIENT_TASK),
            )
        assert _event_count(store) == 2


def test_conflict_failures_are_secret_safe_and_leave_no_residue(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        original = _claimed(
            repo,
            job_id="job-secret-9f",
            key="key-secret-4a2b",
            token="tok-secret-77",
        )
        with pytest.raises(JobTransitionConflict) as excinfo:
            repo.apply_transition(
                "job-secret-9f",
                _claim_command(
                    "key-secret-4a2b",
                    claim_token="tok-forged-88",
                    lease_owner="owner-secret-aa",
                ),
            )
        message = str(excinfo.value)
        for secret in SECRETS[:3]:
            assert secret not in message
        assert "tok-forged" not in message
        assert "owner-secret" not in message
        assert repo.get("job-secret-9f") == original.job
        # The store stays usable after the conflict.
        started = repo.apply_transition(
            "job-secret-9f", _start_command("tok-secret-77")
        )
        assert started.result_status is JobStatus.RUNNING


def test_cross_job_command_key_reuse_is_allowed(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.create(_scheduled_job("job-2", subject_id="candidate-2"))
        claim = _claim_command("shared-key")
        first = repo.apply_transition("job-1", claim)
        second = repo.apply_transition("job-2", claim)
        assert first.result_status is JobStatus.CLAIMED
        assert second.result_status is JobStatus.CLAIMED
        assert _event_count(store, "job-1") == 1
        assert _event_count(store, "job-2") == 1
        # Each job replays its own record independently.
        assert repo.apply_transition("job-1", claim) == first
        assert repo.apply_transition("job-2", claim) == second


# -- fencing: stale, wrong, and old tokens ------------------------------------


def test_stale_attempt_count_is_rejected(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        with pytest.raises(StaleAttemptRejection):
            repo.apply_transition("job-1", _start_command(attempt=0))
        with pytest.raises(StaleAttemptRejection):
            repo.apply_transition("job-1", _claim_command(key="k-claim-stale"))
        assert _event_count(store) == 1


def test_wrong_claim_token_is_rejected(tmp_path):
    # Each attempt-owned kind is tried from its own proper prior state
    # so the token precondition is what rejects the command.
    cases = [
        ("start-claimed", _claimed, _start_command(STALE_TOKEN, "k-wrong")),
        (
            "complete-running",
            _running,
            _complete_command(STALE_TOKEN, "k-wrong"),
        ),
        ("fail-running", _running, _fail_command(STALE_TOKEN, "k-wrong")),
        (
            "requeue-claimed",
            _claimed,
            _requeue_command(STALE_TOKEN, "k-wrong"),
        ),
    ]
    for name, arrange, command in cases:
        with _open(tmp_path, f"wrong-token-{name}.db") as store:
            repo = store.job_repository()
            arrange(repo)
            events_before = _event_count(store)
            with pytest.raises(TransitionInvariantRejection, match="claim token"):
                repo.apply_transition("job-1", command)
            assert _event_count(store) == events_before
            assert repo.get("job-1").status is not None


def test_old_token_after_reclaim_is_fenced_out(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-1", _claim_command())
        repo.apply_transition("job-1", _start_command(CLAIM_TOKEN))
        repo.apply_transition("job-1", _requeue_command(CLAIM_TOKEN, "k-requeue"))
        repo.apply_transition(
            "job-1",
            _claim_command(
                "k-claim-2",
                attempt=1,
                occurred_at=CLAIM2_AT,
                claim_token=SECOND_TOKEN,
                lease_until=LEASE2_UNTIL,
            ),
        )
        repo.apply_transition(
            "job-1", _start_command(SECOND_TOKEN, "k-start-2", attempt=2)
        )
        # The superseded attempt's token can no longer act.
        with pytest.raises(TransitionInvariantRejection, match="claim token"):
            repo.apply_transition("job-1", _complete_command(CLAIM_TOKEN, attempt=2))
        result = repo.apply_transition(
            "job-1", _complete_command(SECOND_TOKEN, attempt=2)
        )
        assert result.result_status is JobStatus.COMPLETED
        assert _event_count(store) == 6


# -- owned-lease renewal (V3-02C3a) --------------------------------------------


def test_renew_from_claimed_and_running_applies_atomically(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        claimed = _claimed(repo)
        command = _renew_command()
        result = repo.apply_transition("job-1", command)

        assert result == apply_job_transition(claimed.job, command)
        assert result.prior_status is JobStatus.CLAIMED
        assert result.result_status is JobStatus.CLAIMED
        assert result.job.lease_until == RENEWED_UNTIL
        assert result.job.claim_token == CLAIM_TOKEN
        assert repo.get("job-1") == result.job
        assert _event_count(store) == 2

        event = repo.events("job-1")[1]
        assert event.sequence == 2
        assert event.idempotency_key == command.idempotency_key
        assert event.fingerprint == job_transition_semantic_fingerprint(command)
        assert event.prior_job == claimed.job
        assert event.command == command
        assert event.result == result

        # The renewed lease is the whole change: the same token still
        # starts, and a further renewal from running preserves started_at.
        started = repo.apply_transition("job-1", _start_command())
        assert started.result_status is JobStatus.RUNNING
        renewed_again = repo.apply_transition(
            "job-1",
            _renew_command(
                "k-renew-2",
                occurred_at=RENEW_AT + timedelta(minutes=1),
                lease_until=LEASE2_UNTIL,
            ),
        )
        assert renewed_again.prior_status is JobStatus.RUNNING
        assert renewed_again.result_status is JobStatus.RUNNING
        assert renewed_again.job.started_at == started.job.started_at
        assert renewed_again.job.lease_until == LEASE2_UNTIL
        assert _event_count(store) == 4


def test_renew_replay_returns_the_original_result(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        command = _renew_command()
        first = repo.apply_transition("job-1", command)
        # Later advancement does not change the replay decision.
        repo.apply_transition("job-1", _start_command())
        repo.apply_transition("job-1", _complete_command())

        assert repo.apply_transition("job-1", command) == first
        assert _event_count(store) == 4
        assert repo.get("job-1").status is JobStatus.COMPLETED


def test_renew_same_key_different_semantics_conflicts(tmp_path):
    variations = {
        "occurred_at": _renew_command(occurred_at=RENEW_AT + MICROSECOND),
        "lease_owner": _renew_command(lease_owner="other-worker"),
        "claim_token": _renew_command(claim_token=STALE_TOKEN),
        "lease_until": _renew_command(lease_until=LEASE_UNTIL),
        "expected_attempt_count": _renew_command(attempt=0),
    }
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        original = repo.apply_transition("job-1", _renew_command())
        for name, command in variations.items():
            with pytest.raises(JobTransitionConflict):
                repo.apply_transition("job-1", command)
            assert repo.get("job-1") == original.job
            assert _event_count(store) == 2


def test_renew_with_a_different_key_extends_further(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        first = repo.apply_transition("job-1", _renew_command())
        second = repo.apply_transition(
            "job-1",
            _renew_command(
                "k-renew-2",
                occurred_at=RENEW_AT + timedelta(minutes=1),
                lease_until=LEASE2_UNTIL,
            ),
        )
        assert second.job.lease_until == LEASE2_UNTIL
        assert _event_count(store) == 3
        # The first command still replays its own original result.
        assert repo.apply_transition("job-1", _renew_command()) == first


def test_renew_fencing_owner_token_attempt_and_boundaries(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)

        wrong_owner = _renew_command("k-owner", lease_owner="other-worker")
        with pytest.raises(TransitionInvariantRejection, match="lease owner"):
            repo.apply_transition("job-1", wrong_owner)

        wrong_token = _renew_command("k-token", claim_token=STALE_TOKEN)
        with pytest.raises(TransitionInvariantRejection, match="claim token"):
            repo.apply_transition("job-1", wrong_token)

        stale = _renew_command("k-stale", attempt=0)
        with pytest.raises(StaleAttemptRejection):
            repo.apply_transition("job-1", stale)

        not_greater = _renew_command("k-flat", lease_until=LEASE_UNTIL)
        with pytest.raises(TransitionInvariantRejection, match="exceed the current"):
            repo.apply_transition("job-1", not_greater)

        at_old_expiry = _renew_command(
            "k-late", occurred_at=LEASE_UNTIL, lease_until=LEASE2_UNTIL
        )
        with pytest.raises(TransitionInvariantRejection, match="precede lease_until"):
            repo.apply_transition("job-1", at_old_expiry)

        at_deadline = _renew_command(
            "k-deadline", occurred_at=DEADLINE, lease_until=DEADLINE
        )
        with pytest.raises(TransitionInvariantRejection, match="before deadline_at"):
            repo.apply_transition("job-1", at_deadline)

        beyond = _renew_command("k-beyond", lease_until=DEADLINE + MICROSECOND)
        with pytest.raises(TransitionInvariantRejection, match="exceed deadline_at"):
            repo.apply_transition("job-1", beyond)

        assert _event_count(store) == 1
        # The exact deadline lease is allowed.
        result = repo.apply_transition(
            "job-1", _renew_command("k-edge", lease_until=DEADLINE)
        )
        assert result.job.lease_until == DEADLINE

        # An explicit requeue followed by a fresh claim — not a C3b
        # reclaim, which stays out of scope — rotates the lease to a
        # new owner and token, and the superseded owner is fenced out
        # of renewal too.
        repo.apply_transition("job-1", _requeue_command(CLAIM_TOKEN, "k-requeue"))
        repo.apply_transition(
            "job-1",
            _claim_command(
                "k-claim-2",
                attempt=1,
                occurred_at=CLAIM2_AT,
                lease_owner="worker-base-7",
                claim_token=SECOND_TOKEN,
                lease_until=LEASE2_UNTIL,
            ),
        )
        # Carrying the new token but the superseded owner still fences
        # on the owner check; the old token alone fences on the token
        # check, which the kernel evaluates first.
        with pytest.raises(TransitionInvariantRejection, match="lease owner"):
            repo.apply_transition(
                "job-1",
                _renew_command("k-old-owner", attempt=2, claim_token=SECOND_TOKEN),
            )
        with pytest.raises(TransitionInvariantRejection, match="claim token"):
            repo.apply_transition("job-1", _renew_command("k-old-token", attempt=2))
        assert _event_count(store) == 4


def test_renew_cas_binds_the_exact_prior_owner_and_lease(tmp_path):
    # An ordinary rival renewal cannot land here: BEGIN IMMEDIATE
    # serializes writers, so a later distinct-key renewal reloads the
    # committed head and strictly extends the current lease. This
    # injects the unexpected case the strengthened binding guards as
    # defense-in-depth — a projection mutation that moves ONLY the
    # lease expiry (or only the owner) between the validated read and
    # the swap. The renewal changes neither status, attempt count, nor
    # token, so the owner and exact lease expiry are the edges that
    # catch it, leaving the compare-and-swap at rowcount zero and
    # rolling the whole commit back instead of overwriting the newer
    # lease.
    original = None

    def racing_update(target_column, bind):
        def cas(current, result):
            repo._conn.execute(
                f"UPDATE jobs SET {target_column} = ? WHERE job_id = 'job-1'",
                bind,
            )
            return original(current, result)

        return cas

    for name, column, bind in (
        ("lease-until", "lease_until", (format_utc(NOW + timedelta(hours=1)),)),
        ("owner", "lease_owner", ("rival-worker",)),
    ):
        with _open(tmp_path, f"renew-cas-{name}.db") as store:
            repo = store.job_repository()
            _claimed(repo)
            before = repo.get("job-1")
            original = repo._cas_update_projection

            repo._cas_update_projection = racing_update(column, bind)
            with pytest.raises(JobProjectionConflict, match="projection changed"):
                repo.apply_transition("job-1", _renew_command())
            del repo._cas_update_projection
            original = None

            # Neither the event nor the projection change survived.
            assert _event_count(store) == 1
            assert repo.get("job-1") == before
            assert not store.conn.in_transaction
            # The store stays usable.
            assert (
                repo.apply_transition("job-1", _renew_command()).job.lease_until
                == RENEWED_UNTIL
            )
            assert _event_count(store) == 2


def test_two_connections_share_one_committed_renewal(tmp_path):
    path = tmp_path / "renew-two.db"
    store1 = CandidateStore.open(path)
    store2 = CandidateStore.open(path)
    try:
        repo1 = store1.job_repository()
        repo2 = store2.job_repository()
        repo1.create(_scheduled_job())
        repo1.apply_transition("job-1", _claim_command())
        command = _renew_command()
        first = repo1.apply_transition("job-1", command)

        assert repo2.get("job-1").lease_until == RENEWED_UNTIL
        assert repo2.events("job-1")[1].command.kind is JobTransitionKind.RENEW
        # Replay across connections returns the original result with no
        # second write, and the second connection continues from the
        # renewed head.
        assert repo2.apply_transition("job-1", command) == first
        assert _event_count(store1) == 2
        started = repo2.apply_transition("job-1", _start_command())
        assert started.result_status is JobStatus.RUNNING
        assert repo1.get("job-1") == started.job
    finally:
        store1.close()
        store2.close()


def test_injected_renew_failures_roll_back_both_sides(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)

        def failing_insert(*args, **kwargs):
            raise RuntimeError("injected event insert failure")

        repo._insert_transition_event = failing_insert
        with pytest.raises(RuntimeError, match="injected"):
            repo.apply_transition("job-1", _renew_command())
        del repo._insert_transition_event

        def failing_cas(*args, **kwargs):
            raise RuntimeError("injected projection failure")

        repo._cas_update_projection = failing_cas
        with pytest.raises(RuntimeError, match="injected"):
            repo.apply_transition("job-1", _renew_command())
        del repo._cas_update_projection

        assert _event_count(store) == 1
        assert repo.get("job-1").lease_until == LEASE_UNTIL
        assert not store.conn.in_transaction
        assert (
            repo.apply_transition("job-1", _renew_command()).job.lease_until
            == RENEWED_UNTIL
        )
        assert _event_count(store) == 2


def test_renewed_chain_corruption_fails_closed(tmp_path):
    # A tampered renew payload in the middle of a chain is corruption:
    # neither events() nor a further transition may normalize it.
    path = tmp_path / "renew-corrupt.db"
    with _open(tmp_path, "renew-corrupt.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        repo.apply_transition("job-1", _renew_command())
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT command_json FROM job_transition_events "
            "WHERE job_id = 'job-1' AND sequence = 2"
        ).fetchone()
        payload = json.loads(row[0])
        payload.pop("lease_until")
        conn.execute(
            "UPDATE job_transition_events SET command_json = ? "
            "WHERE job_id = 'job-1' AND sequence = 2",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")),),
        )
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        with pytest.raises(JobEventCorruption):
            repo.events("job-1")
        with pytest.raises(JobEventCorruption):
            repo.apply_transition("job-1", _start_command())
        # Reads of the projection itself still work.
        assert repo.get("job-1").lease_until == RENEWED_UNTIL


# -- expired-lease reclaim (V3-02C3b) ------------------------------------------


def test_reclaim_from_claimed_and_running_applies_atomically(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        claimed = _claimed(repo)
        command = _reclaim_command()
        result = repo.apply_transition("job-1", command)

        assert result == apply_job_transition(claimed.job, command)
        assert result.prior_status is JobStatus.CLAIMED
        assert result.result_status is JobStatus.CLAIMED
        assert result.prior_attempt_count == 1
        assert result.result_attempt_count == 2
        assert result.job.attempt_count == 2
        assert result.job.status is JobStatus.CLAIMED
        assert result.job.lease_owner == LEASE_OWNER
        assert result.job.claim_token == RECLAIM_TOKEN
        assert result.job.lease_until == RECLAIMED_UNTIL
        # The prior attempt's evidence is cleared and nothing new is
        # created: no start, runtime, output, error, or completion.
        assert result.job.started_at is None
        assert result.job.runtime_ref is None
        assert result.job.completed_at is None
        assert result.job.output_ref is None
        assert result.job.error_classification is None
        assert result.runtime_ref is None
        assert result.output_ref is None
        assert result.error_classification is None
        # Identity and immutable evidence pass through exactly.
        assert result.job.identity == claimed.job.identity
        assert result.job.scheduled_at == claimed.job.scheduled_at
        assert result.job.deadline_at == claimed.job.deadline_at
        assert result.job.created_at == claimed.job.created_at
        assert result.job.max_attempts == claimed.job.max_attempts
        assert (result.job.input_ref, result.job.input_hash) == (
            claimed.job.input_ref,
            claimed.job.input_hash,
        )
        assert repo.get("job-1") == result.job
        assert _event_count(store) == 2

        event = repo.events("job-1")[1]
        assert event.sequence == 2
        assert event.idempotency_key == command.idempotency_key
        assert event.fingerprint == job_transition_semantic_fingerprint(command)
        assert event.prior_job == claimed.job
        assert event.command == command
        assert event.result == result

        # A replacement worker reaches running only through the
        # existing start command under the new token.
        started = repo.apply_transition(
            "job-1", _start_command(RECLAIM_TOKEN, "k-start-2", attempt=2)
        )
        assert started.prior_status is JobStatus.CLAIMED
        assert started.result_status is JobStatus.RUNNING
        assert started.job.started_at == started.occurred_at

    with _open(tmp_path, "reclaim-running.db") as store:
        repo = store.job_repository()
        running = _running(repo)
        command = _reclaim_command()
        result = repo.apply_transition("job-1", command)

        assert result == apply_job_transition(running.job, command)
        assert result.prior_status is JobStatus.RUNNING
        assert result.result_status is JobStatus.CLAIMED
        assert result.result_attempt_count == 2
        # The expired running attempt's start provenance cleared too.
        assert result.job.started_at is None
        assert result.job.runtime_ref is None
        assert repo.get("job-1") == result.job
        assert _event_count(store) == 3
        assert repo.events("job-1")[2].command.kind is JobTransitionKind.RECLAIM


def test_reclaim_replay_returns_the_original_result(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        command = _reclaim_command()
        first = repo.apply_transition("job-1", command)
        # Later advancement does not change the replay decision.
        repo.apply_transition(
            "job-1", _start_command(RECLAIM_TOKEN, "k-start-2", attempt=2)
        )
        repo.apply_transition(
            "job-1", _complete_command(RECLAIM_TOKEN, "k-complete", attempt=2)
        )

        assert repo.apply_transition("job-1", command) == first
        assert _event_count(store) == 4
        assert repo.get("job-1").status is JobStatus.COMPLETED


def test_reclaim_same_key_different_semantics_conflicts(tmp_path):
    variations = {
        "occurred_at": _reclaim_command(occurred_at=RECLAIM_AT + MICROSECOND),
        "lease_owner": _reclaim_command(lease_owner="worker-base-7"),
        "claim_token": _reclaim_command(claim_token=RECLAIM2_TOKEN),
        "lease_until": _reclaim_command(lease_until=RECLAIM2_UNTIL),
        "expected_attempt_count": _reclaim_command(attempt=0),
    }
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        original = repo.apply_transition("job-1", _reclaim_command())
        for name, command in variations.items():
            with pytest.raises(JobTransitionConflict, match="semantic"):
                repo.apply_transition("job-1", command)
            assert repo.get("job-1") == original.job
            assert _event_count(store) == 2


def test_reclaim_boundaries_expiry_deadline_lease_and_budget(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)

        too_early = _reclaim_command(
            "k-early", occurred_at=LEASE_UNTIL - MICROSECOND
        )
        with pytest.raises(
            TransitionInvariantRejection, match="at or after lease_until"
        ):
            repo.apply_transition("job-1", too_early)

        at_deadline = _reclaim_command(
            "k-deadline", occurred_at=DEADLINE, lease_until=DEADLINE
        )
        with pytest.raises(
            TransitionInvariantRejection, match="before deadline_at"
        ):
            repo.apply_transition("job-1", at_deadline)

        flat_lease = _reclaim_command("k-flat", lease_until=RECLAIM_AT)
        with pytest.raises(
            TransitionInvariantRejection, match="after occurred_at"
        ):
            repo.apply_transition("job-1", flat_lease)

        beyond = _reclaim_command("k-beyond", lease_until=DEADLINE + MICROSECOND)
        with pytest.raises(
            TransitionInvariantRejection, match="exceed deadline_at"
        ):
            repo.apply_transition("job-1", beyond)

        prior_token = _reclaim_command("k-reuse", claim_token=CLAIM_TOKEN)
        with pytest.raises(
            TransitionInvariantRejection, match="different from the expired lease"
        ):
            repo.apply_transition("job-1", prior_token)

        stale = _reclaim_command("k-stale", attempt=0)
        with pytest.raises(StaleAttemptRejection):
            repo.apply_transition("job-1", stale)

        assert _event_count(store) == 1

        # Occurrence exactly at the expired lease is reclaimable; the
        # new lease exactly at the deadline is allowed; the same
        # logical owner may recover; a distinct owner may too.
        result = repo.apply_transition(
            "job-1", _reclaim_command(occurred_at=LEASE_UNTIL)
        )
        assert result.result_status is JobStatus.CLAIMED
        assert result.job.lease_until == RECLAIMED_UNTIL
        assert _event_count(store) == 2

    with _open(tmp_path, "reclaim-edges-2.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        # A new lease exactly at the deadline is allowed.
        result = repo.apply_transition(
            "job-1", _reclaim_command("k-edge", lease_until=DEADLINE)
        )
        assert result.job.lease_until == DEADLINE

    # A distinct replacement owner may reclaim too, once that lease
    # has expired.
    with _open(tmp_path, "reclaim-edges-3.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        repo.apply_transition("job-1", _reclaim_command())
        result = repo.apply_transition(
            "job-1",
            _reclaim_command(
                "k-owner",
                attempt=2,
                occurred_at=RECLAIM2_AT,
                lease_owner="worker-base-7",
                claim_token=RECLAIM2_TOKEN,
                lease_until=RECLAIM2_UNTIL,
            ),
        )
        assert result.job.lease_owner == "worker-base-7"

    # An exhausted attempt budget rejects reclaim.
    with _open(tmp_path, "reclaim-budget.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job(max_attempts=1))
        repo.apply_transition("job-1", _claim_command())
        with pytest.raises(
            TransitionInvariantRejection, match="below max_attempts"
        ):
            repo.apply_transition("job-1", _reclaim_command())
        assert _event_count(store) == 1

    # Every illegal reclaim source fails closed through the repository
    # exactly as in the kernel: scheduled stays claimable only through
    # claim, and no terminal state may be reclaimed.
    with _open(tmp_path, "reclaim-source.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        with pytest.raises(IllegalEdgeRejection):
            repo.apply_transition("job-1", _reclaim_command(attempt=0))
        repo.apply_transition("job-1", _claim_command())
        repo.apply_transition("job-1", _start_command())
        repo.apply_transition("job-1", _complete_command())
        with pytest.raises(IllegalEdgeRejection):
            repo.apply_transition("job-1", _reclaim_command(attempt=1))
        assert _event_count(store) == 3


def test_old_owner_commands_are_fenced_after_reclaim(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _running(repo)
        reclaimed = repo.apply_transition("job-1", _reclaim_command())
        assert reclaimed.result_attempt_count == 2

        # The old owner's stale attempt count fences first...
        with pytest.raises(StaleAttemptRejection):
            repo.apply_transition("job-1", _start_command(CLAIM_TOKEN, "k-s1"))
        # ...and even with the fresh count, the expired token fences
        # every attempt-owned kind legal from the claimed result.
        for command in (
            _start_command(CLAIM_TOKEN, "k-s2", attempt=2),
            _renew_command("k-r1", attempt=2),
            _requeue_command(CLAIM_TOKEN, "k-q1", attempt=2),
        ):
            with pytest.raises(TransitionInvariantRejection, match="claim token"):
                repo.apply_transition("job-1", command)
        assert _event_count(store) == 3

        # The replacement worker reaches running under the rotated
        # token; from there the old token is fenced for the terminal
        # kinds too.
        started = repo.apply_transition(
            "job-1", _start_command(RECLAIM_TOKEN, "k-start-2", attempt=2)
        )
        for command in (
            _complete_command(CLAIM_TOKEN, "k-c1", attempt=2),
            _fail_command(CLAIM_TOKEN, "k-f1", attempt=2),
        ):
            with pytest.raises(TransitionInvariantRejection, match="claim token"):
                repo.apply_transition("job-1", command)
        assert _event_count(store) == 4

        completed = repo.apply_transition(
            "job-1", _complete_command(RECLAIM_TOKEN, "k-complete", attempt=2)
        )
        assert completed.result_status is JobStatus.COMPLETED
        assert started.job.claim_token == RECLAIM_TOKEN


def test_competing_reclaims_leave_one_atomic_winner(tmp_path):
    path = tmp_path / "reclaim-race.db"
    store1 = CandidateStore.open(path)
    store2 = CandidateStore.open(path)
    try:
        repo1 = store1.job_repository()
        repo2 = store2.job_repository()
        repo1.create(_scheduled_job())
        repo1.apply_transition("job-1", _claim_command())

        # Two same-time distinct-key reclaims: the first commits; the
        # loser's write transaction serializes after it, reloads the
        # fresh active lease and new attempt, and fails closed.
        winner = repo1.apply_transition(
            "job-1", _reclaim_command("k-reclaim-a", claim_token=RECLAIM_TOKEN)
        )
        assert winner.result_attempt_count == 2
        with pytest.raises(StaleAttemptRejection):
            repo2.apply_transition(
                "job-1", _reclaim_command("k-reclaim-b", claim_token=RECLAIM2_TOKEN)
            )
        # Even with the fresh attempt count, the newer lease is still
        # live at that occurrence time.
        with pytest.raises(
            TransitionInvariantRejection, match="at or after lease_until"
        ):
            repo2.apply_transition(
                "job-1",
                _reclaim_command("k-reclaim-b", attempt=2, claim_token=RECLAIM2_TOKEN),
            )
        assert _event_count(store1) == 2
        assert repo2.get("job-1") == winner.job

        # A genuinely later command reclaims only after that newer
        # lease also expires and another attempt remains.
        later = repo2.apply_transition(
            "job-1",
            _reclaim_command(
                "k-reclaim-b",
                attempt=2,
                occurred_at=RECLAIM2_AT,
                claim_token=RECLAIM2_TOKEN,
                lease_until=RECLAIM2_UNTIL,
            ),
        )
        assert later.result_attempt_count == 3
        assert later.job.claim_token == RECLAIM2_TOKEN
        assert _event_count(store1) == 3
        assert repo1.get("job-1") == later.job
    finally:
        store1.close()
        store2.close()


def test_reclaim_cas_binds_the_exact_expired_lease(tmp_path):
    # BEGIN IMMEDIATE serializes writers, so an ordinary rival reclaim
    # cannot land here. This injects the unexpected case the CAS guards
    # as defense-in-depth — a projection mutation that moves exactly
    # one of the bound prior edges (attempt, owner, token, or lease
    # expiry) between the validated read and the swap, leaving the
    # compare-and-swap at rowcount zero and rolling the whole commit
    # back instead of overwriting the newer truth. (The prior-status
    # edge cannot move alone: the per-status CHECK constraints bind it
    # to the evidence columns, so any single-column status mutation
    # itself fails closed.)
    original = None

    def racing_update(target_column, bind):
        def cas(current, result):
            repo._conn.execute(
                f"UPDATE jobs SET {target_column} = ? WHERE job_id = 'job-1'",
                bind,
            )
            return original(current, result)

        return cas

    for name, column, bind in (
        ("lease-until", "lease_until", (format_utc(NOW + timedelta(hours=1)),)),
        ("owner", "lease_owner", ("rival-worker",)),
        ("token", "claim_token", ("claim-rival-51",)),
        ("attempt", "attempt_count", (2,)),
    ):
        with _open(tmp_path, f"reclaim-cas-{name}.db") as store:
            repo = store.job_repository()
            _running(repo)
            before = repo.get("job-1")
            original = repo._cas_update_projection

            repo._cas_update_projection = racing_update(column, bind)
            with pytest.raises(JobProjectionConflict, match="projection changed"):
                repo.apply_transition("job-1", _reclaim_command())
            del repo._cas_update_projection
            original = None

            # Neither the event nor the projection change survived.
            assert _event_count(store) == 2
            assert repo.get("job-1") == before
            assert not store.conn.in_transaction
            # The store stays usable.
            reclaimed = repo.apply_transition("job-1", _reclaim_command())
            assert reclaimed.job.claim_token == RECLAIM_TOKEN
            assert _event_count(store) == 3


def test_injected_reclaim_failures_roll_back_both_sides(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        _running(repo)
        before = repo.get("job-1")

        def failing_insert(*args, **kwargs):
            raise RuntimeError("injected event insert failure")

        repo._insert_transition_event = failing_insert
        with pytest.raises(RuntimeError, match="injected"):
            repo.apply_transition("job-1", _reclaim_command())
        del repo._insert_transition_event

        def failing_cas(*args, **kwargs):
            raise RuntimeError("injected projection failure")

        repo._cas_update_projection = failing_cas
        with pytest.raises(RuntimeError, match="injected"):
            repo.apply_transition("job-1", _reclaim_command())
        del repo._cas_update_projection

        assert _event_count(store) == 2
        assert repo.get("job-1") == before
        assert not store.conn.in_transaction
        assert (
            repo.apply_transition("job-1", _reclaim_command()).job.claim_token
            == RECLAIM_TOKEN
        )
        assert _event_count(store) == 3


def test_reclaimed_chain_corruption_fails_closed(tmp_path):
    # A forged reclaim occurrence before the frozen prior lease expiry
    # is corruption: the prior-lease expiry proof is the pure kernel
    # replayed over the frozen prior snapshot + command.
    path = tmp_path / "reclaim-corrupt-early.db"
    with _open(tmp_path, "reclaim-corrupt-early.db") as store:
        repo = store.job_repository()
        _running(repo)
        repo.apply_transition("job-1", _reclaim_command())
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT command_json FROM job_transition_events "
            "WHERE job_id = 'job-1' AND sequence = 3"
        ).fetchone()
        payload = json.loads(row[0])
        payload["occurred_at"] = format_utc(LEASE_UNTIL - MICROSECOND)
        conn.execute(
            "UPDATE job_transition_events SET command_json = ? "
            "WHERE job_id = 'job-1' AND sequence = 3",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")),),
        )
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        with pytest.raises(JobEventCorruption):
            repo.events("job-1")
        with pytest.raises(JobEventCorruption):
            repo.apply_transition(
                "job-1", _start_command(RECLAIM_TOKEN, "k-start-2", attempt=2)
            )
        # Reads of the projection itself still work.
        assert repo.get("job-1").claim_token == RECLAIM_TOKEN

    # A forged non-rotated result token equally fails the kernel
    # replay of the frozen evidence.
    path = tmp_path / "reclaim-corrupt-token.db"
    with _open(tmp_path, "reclaim-corrupt-token.db") as store:
        repo = store.job_repository()
        _running(repo)
        repo.apply_transition("job-1", _reclaim_command())
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT result_json FROM job_transition_events "
            "WHERE job_id = 'job-1' AND sequence = 3"
        ).fetchone()
        payload = json.loads(row[0])
        payload["job"]["claim_token"] = CLAIM_TOKEN
        conn.execute(
            "UPDATE job_transition_events SET result_json = ? "
            "WHERE job_id = 'job-1' AND sequence = 3",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")),),
        )
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")


# -- two connections share one committed truth -------------------------------


def test_two_connections_see_committed_advancement_and_replay(tmp_path):
    path = tmp_path / "two.db"
    store1 = CandidateStore.open(path)
    store2 = CandidateStore.open(path)
    try:
        repo1 = store1.job_repository()
        repo2 = store2.job_repository()
        repo1.create(_scheduled_job())
        claim = _claim_command()
        first = repo1.apply_transition("job-1", claim)

        assert repo2.get("job-1").status is JobStatus.CLAIMED
        started = repo2.apply_transition("job-1", _start_command())
        assert repo1.get("job-1") == started.job

        assert len(repo1.events("job-1")) == 2
        assert len(repo2.events("job-1")) == 2

        # Replay across connections returns the original result.
        assert repo2.apply_transition("job-1", claim) == first
        assert _event_count(store1) == 2

        # The first connection continues from the committed head.
        completed = repo1.apply_transition("job-1", _complete_command())
        assert completed.result_status is JobStatus.COMPLETED
        assert repo2.get("job-1").status is JobStatus.COMPLETED
    finally:
        store1.close()
        store2.close()


# -- compare-and-swap and uniqueness ------------------------------------------


def test_cas_conflict_rolls_back_event_and_projection(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        original = repo._cas_update_projection

        def racing_cas(current, result):
            # A racing writer advances the attempt counter inside this
            # transaction before the CAS runs, so the CAS matches
            # nothing and the whole commit must roll back.
            repo._conn.execute(
                "UPDATE jobs SET attempt_count = 1 WHERE job_id = 'job-1'"
            )
            return original(current, result)

        repo._cas_update_projection = racing_cas
        with pytest.raises(JobProjectionConflict, match="projection changed"):
            repo.apply_transition("job-1", _claim_command())
        del repo._cas_update_projection

        # Neither the event nor the projection change survived.
        assert _event_count(store) == 0
        assert repo.get("job-1") == _scheduled_job()
        assert not store.conn.in_transaction

        # The store stays usable.
        result = repo.apply_transition("job-1", _claim_command())
        assert result.result_status is JobStatus.CLAIMED
        assert _event_count(store) == 1


def test_unique_sequence_and_key_edges_reject_duplicates(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-1", _claim_command())
        for statement in (
            # Same per-job sequence under a different command key.
            "INSERT INTO job_transition_events (schema_version, job_id, "
            "sequence, idempotency_key, fingerprint, prior_job_json, "
            "command_json, result_json, prior_status, result_status, "
            "prior_attempt_count, result_attempt_count, recorded_at) "
            "SELECT schema_version, job_id, sequence, 'other-key', "
            "fingerprint, prior_job_json, command_json, result_json, "
            "prior_status, result_status, prior_attempt_count, "
            "result_attempt_count, recorded_at "
            "FROM job_transition_events",
            # Same per-job command key under a different sequence.
            "INSERT INTO job_transition_events (schema_version, job_id, "
            "sequence, idempotency_key, fingerprint, prior_job_json, "
            "command_json, result_json, prior_status, result_status, "
            "prior_attempt_count, result_attempt_count, recorded_at) "
            "SELECT schema_version, job_id, 2, idempotency_key, "
            "fingerprint, prior_job_json, command_json, result_json, "
            "prior_status, result_status, prior_attempt_count, "
            "result_attempt_count, recorded_at "
            "FROM job_transition_events",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(statement)
        assert _event_count(store) == 1


# -- injected rollback on both sides of the atomic commit ---------------------


def test_injected_event_insert_failure_rolls_back_projection(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())

        def injected(*args, **kwargs):
            raise RuntimeError("injected event insert failure")

        repo._insert_transition_event = injected
        with pytest.raises(RuntimeError, match="injected"):
            repo.apply_transition("job-1", _claim_command())
        del repo._insert_transition_event

        assert _event_count(store) == 0
        assert repo.get("job-1") == _scheduled_job()
        assert not store.conn.in_transaction
        assert (
            repo.apply_transition("job-1", _claim_command()).result_status
            is JobStatus.CLAIMED
        )


def test_injected_projection_failure_rolls_back_event(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())

        def injected(*args, **kwargs):
            raise RuntimeError("injected projection failure")

        repo._cas_update_projection = injected
        with pytest.raises(RuntimeError, match="injected"):
            repo.apply_transition("job-1", _claim_command())
        del repo._cas_update_projection

        assert _event_count(store) == 0
        assert repo.get("job-1") == _scheduled_job()
        assert not store.conn.in_transaction
        assert (
            repo.apply_transition("job-1", _claim_command()).result_status
            is JobStatus.CLAIMED
        )


# -- corruption: strict decode, chain, anchors, head --------------------------


def _corrupt_event(path: Path, column: str, value, *, job_id: str = "job-1") -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            f"UPDATE job_transition_events SET {column} = ? WHERE job_id = ?",
            (value, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def _tamper_first_payload(
    path: Path, column: str, mutate, *, job_id: str = "job-1"
) -> None:
    """Rewrite the first event's canonical payload through a JSON edit."""
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            f"SELECT {column} FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT 1",
            (job_id,),
        ).fetchone()
        payload = json.loads(row[0])
        mutate(payload)
        conn.execute(
            f"UPDATE job_transition_events SET {column} = ? "
            "WHERE job_id = ? AND sequence = 1",
            (
                json.dumps(
                    payload,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ),
                job_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_noncanonical_payload_spellings_fail_closed(tmp_path):
    cases = {
        "unknown-schema-tag": lambda payload: payload.update(
            {"$schema": "v3.evil.command.v1"}
        ),
        "missing-field": lambda payload: payload.pop("lease_until"),
        "unknown-field": lambda payload: payload.update({"extra": 1}),
        "bool-int": lambda payload: payload.update({"expected_attempt_count": True}),
        "float-int": lambda payload: payload.update({"expected_attempt_count": 0.5}),
        "non-utc": lambda payload: payload.update(
            {"occurred_at": "2026-09-06T01:10:00+01:00"}
        ),
        "naive-utc": lambda payload: payload.update(
            {"occurred_at": "2026-09-06T01:10:00"}
        ),
        "malformed-timestamp": lambda payload: payload.update(
            {"occurred_at": "ts-SECRET-not-a-timestamp"}
        ),
    }
    for name, mutate in cases.items():
        path = tmp_path / f"noncanonical-{name}.db"
        with _open(tmp_path, f"noncanonical-{name}.db") as store:
            _claimed(store.job_repository())
        _tamper_first_payload(path, "command_json", mutate)
        with CandidateStore.open(path) as store:
            repo = store.job_repository()
            with pytest.raises(JobEventCorruption):
                repo.events("job-1")
            with pytest.raises(JobEventCorruption):
                repo.apply_transition("job-1", _start_command(key="k-start"))
            # Reads of the projection itself still work.
            assert repo.get("job-1").status is JobStatus.CLAIMED

    # Default JSON spacing is not the canonical spelling either.
    path = tmp_path / "noncanonical-whitespace.db"
    with _open(tmp_path, "noncanonical-whitespace.db") as store:
        _claimed(store.job_repository())
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute("SELECT command_json FROM job_transition_events").fetchone()
        conn.execute(
            "UPDATE job_transition_events SET command_json = ?",
            (json.dumps(json.loads(row[0]), sort_keys=True),),
        )
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")


def test_unicode_escaped_payload_is_noncanonical(tmp_path):
    path = tmp_path / "escaped.db"
    with _open(tmp_path, "escaped.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job(subject_id="candidat-é"))
        repo.apply_transition("job-1", _claim_command())
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT prior_job_json FROM job_transition_events"
        ).fetchone()
        payload = json.loads(row[0])
        # Semantically identical, but escaped rather than canonical.
        conn.execute(
            "UPDATE job_transition_events SET prior_job_json = ?",
            (
                json.dumps(
                    payload,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")


def test_corrupt_columns_fail_closed(tmp_path):
    cases = {
        "schema-version": ("schema_version", 2),
        "fingerprint": ("fingerprint", "d" * 64),
        "prior-status-column": ("prior_status", "expired"),
        "result-attempt-column": ("result_attempt_count", 5),
        "recorded-at": ("recorded_at", "2026-09-06T01:00:00+01:00"),
        "sequence": ("sequence", 4),
        "result-json": ("result_json", "not json at all"),
        "command-json": ("command_json", "not json at all"),
        "prior-job-json": ("prior_job_json", "not json at all"),
    }
    for name, (column, value) in cases.items():
        path = tmp_path / f"column-{name}.db"
        with _open(tmp_path, f"column-{name}.db") as store:
            _claimed(store.job_repository())
        _corrupt_event(path, column, value)
        with CandidateStore.open(path) as store:
            with pytest.raises(JobEventCorruption):
                store.job_repository().events("job-1")


def test_kernel_disproven_result_fails_closed(tmp_path):
    # A result payload the pure kernel would not reproduce — here the
    # recorded result attempt count is edited — is corruption even
    # though the JSON itself stays canonical.
    def mutate(payload):
        payload["result_attempt_count"] = 2

    path = tmp_path / "kernel.db"
    with _open(tmp_path, "kernel.db") as store:
        _claimed(store.job_repository())
    _tamper_first_payload(path, "result_json", mutate)
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")


def test_chain_gap_and_head_mismatch_fail_closed(tmp_path):
    # A deleted middle event breaks per-job adjacency.
    path = tmp_path / "gap.db"
    with _open(tmp_path, "gap.db") as store:
        repo = store.job_repository()
        _claimed(repo)
        repo.apply_transition("job-1", _start_command())
        repo.apply_transition("job-1", _complete_command())
    _mutate(path, "DELETE FROM job_transition_events WHERE sequence = 2")
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")

    # A projection row that no longer matches the chain head.
    path = tmp_path / "head.db"
    with _open(tmp_path, "head.db") as store:
        _claimed(store.job_repository())
    _mutate(path, "UPDATE jobs SET attempt_count = 2")
    with CandidateStore.open(path) as store:
        repo = store.job_repository()
        with pytest.raises(JobEventCorruption):
            repo.events("job-1")
        with pytest.raises(JobEventCorruption):
            repo.apply_transition("job-1", _start_command())

    # A first event that is not sequence 1 breaks the anchor/adjacency.
    path = tmp_path / "anchor.db"
    with _open(tmp_path, "anchor.db") as store:
        _claimed(store.job_repository())
    _mutate(
        path,
        "UPDATE job_transition_events SET sequence = 2 WHERE sequence = 1",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")


def test_advanced_projection_without_events_fails_closed(tmp_path):
    path = tmp_path / "no-events.db"
    with _open(tmp_path, "no-events.db") as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
    # A full CHECK-valid claimed shape with no event history at all.
    _mutate(
        path,
        "UPDATE jobs SET status = 'claimed', attempt_count = 1, "
        "lease_owner = 'worker-1', claim_token = 'tok-1', "
        f"lease_until = '{(NOW + timedelta(minutes=30)).isoformat()}'",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption):
            store.job_repository().events("job-1")


def test_orphaned_event_rows_fail_closed(tmp_path):
    path = tmp_path / "orphan.db"
    with _open(tmp_path, "orphan.db") as store:
        _claimed(store.job_repository())
    # Drop the projection row with foreign keys off on a rival
    # connection, leaving orphaned events behind.
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM jobs")
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        with pytest.raises(JobNotFound):
            store.job_repository().events("job-1")


def test_corruption_failures_are_secret_safe_in_tracebacks(tmp_path):
    # The corrupt payload itself carries a secret-bearing value; it
    # must never reach str(exc) or any traceback rendering, and no
    # value-bearing rejection may be chained underneath.
    corrupt_secret = "tok-CORRUPT-SECRET-31f9"
    path = tmp_path / "leak.db"
    with _open(tmp_path, "leak.db") as store:
        repo = store.job_repository()
        repo.create(
            _scheduled_job(
                "job-secret-9f",
                input_hash="c" * 64,
            )
        )
        repo.apply_transition(
            "job-secret-9f", _claim_command(claim_token="tok-live-77aa")
        )
    _corrupt_event(
        path,
        "command_json",
        json.dumps(
            {
                "$schema": "v3.job-transition.command.v1",
                "claim_token": corrupt_secret,
            }
        ),
        job_id="job-secret-9f",
    )
    with CandidateStore.open(path) as store:
        with pytest.raises(JobEventCorruption) as excinfo:
            store.job_repository().events("job-secret-9f")
        rendered = "".join(traceback.format_exception(excinfo.value))
        for secret in (corrupt_secret, "tok-live-77aa", "c" * 64):
            assert secret not in rendered
            assert secret not in str(excinfo.value)
        # Nothing is chained at all: no raw decoder or SQLite text can
        # reach any renderer through __cause__/__context__.
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None


def test_record_construction_validates_anchors(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        repo.apply_transition("job-1", _claim_command())
        (event,) = repo.events("job-1")

        with pytest.raises(ValueError, match="job_id"):
            dataclasses.replace(event, job_id="other-job")
        with pytest.raises(ValueError, match="idempotency_key"):
            dataclasses.replace(event, idempotency_key="other-key")


# -- guards -------------------------------------------------------------------


def test_apply_transition_and_events_argument_guards(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        for bad in ("", "   ", 7, None):
            with pytest.raises(ValueError):
                repo.apply_transition(bad, _claim_command())
            with pytest.raises(ValueError):
                repo.events(bad)
        with pytest.raises(TypeError):
            repo.apply_transition("job-1", "not a command")
        with pytest.raises(JobNotFound, match="no job projection"):
            repo.apply_transition("no-such-job", _claim_command())
        with pytest.raises(JobNotFound):
            repo.events("no-such-job")


def test_new_job_reads_as_empty_chain_and_still_advances(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        repo.create(_scheduled_job())
        assert repo.events("job-1") == ()
        result = repo.apply_transition("job-1", _claim_command())
        assert result.result_status is JobStatus.CLAIMED
        assert len(repo.events("job-1")) == 1


def test_candidate_and_c1_create_paths_unchanged(tmp_path):
    with _open(tmp_path) as store:
        jobs = store.job_repository()
        job = jobs.create(_scheduled_job())
        assert jobs.get("job-1") == job
        assert jobs.get_by_idempotency_key("idem-job-1") == job
        # create still refuses non-initial snapshots.
        with pytest.raises(JobCreateRejection):
            jobs.create(_scheduled_job(attempt_count=1))
        # Events stay untouched by the create path.
        assert _event_count(store) == 0


def test_no_v2_production_module_imports_the_job_event_codec():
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
            if "job_events" in name or "JobTransitionEventRecord" in name:
                violations.append(f"{path}: imports {name}")

    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(root_entry.read_text(encoding="utf-8"), filename="trader.py")
    for name in sorted(imported_modules(tree)):
        if "job_events" in name or "JobTransitionEventRecord" in name:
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


def test_canonical_json_round_trip_of_the_frozen_payloads(tmp_path):
    # The stored payload texts are exactly the canonical JSON of the
    # frozen domain values, reproducible from the read side.
    from trader.persistence.job_events import (
        _command_payload,
        _result_payload,
        _snapshot_payload,
    )

    with _open(tmp_path) as store:
        repo = store.job_repository()
        _claimed(repo)
        (event,) = repo.events("job-1")
        row = store.conn.execute(
            "SELECT prior_job_json, command_json, result_json, fingerprint "
            "FROM job_transition_events"
        ).fetchone()
        assert row["prior_job_json"] == canonical_json(
            _snapshot_payload(event.prior_job)
        )
        assert row["command_json"] == canonical_json(_command_payload(event.command))
        assert row["result_json"] == canonical_json(_result_payload(event.result))
        assert row["fingerprint"] == job_transition_semantic_fingerprint(event.command)
