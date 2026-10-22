"""Hermetic V3-04V3d3c3 persisted child-job chain read-only proof
tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the two new read-only
seams of this slice: the repository's one bounded durable child-chain
scene read — one plain SQLite ``BEGIN`` read transaction through
``COMMIT`` over the occurrence registration, the complete
occurrence-scoped child-binding batch (after the bounded scalar
preflight of each row's ordinal and four payload-BLOB lengths, at most
65 rows), every referenced current child ``jobs`` projection, and
every referenced child's complete bounded ``job_transition_events``
ledger, every value strictly decoded and validated through the
existing predecessor decoders and pure chain validators — and the
small application composition that validates the genuine c4c2 source
first through the unchanged c4d1/c4c2 handoff, performs exactly one
repository read by the derived occurrence id, proves the complete
binding batch through the unchanged d3b structural validator, and
proves per child that the ledger is anchored at the exact initial
SCHEDULED ``DomainJob`` snapshot encoded in its binding with exact
1..n sequences, gapless snapshot continuity, and a head equal to the
current strictly decoded projection. The genuine predecessor scenes
(original and reconciled accepted proofs) are minted by the unchanged
predecessor chain, loaded file-direct from the focused d3b suite
(which itself loads the c4c2/c4c1/c4b3b/c4b2/c4b1 suites); adversarial
child rows and events are hypothetical test-only raw SQL fixtures
seeded directly in the isolated store — never a production writer,
never a dispatched child.

The mandatory acceptance matrix is covered end to end: the genuine
multi-unit, single-unit, original, and reconciled sources; the exact
initial SCHEDULED zero-event state; valid later claim/start/complete
transition states reported as bounded observations only — never child
success, schedulability, output validity, or policy authorization,
and never a parent finish or run GREEN decision; a concurrent WAL
writer committing between the reader's occurrence read and its later
scoped reads inside one invocation, with the completed view proven
coherent and the next read seeing the advanced truth; source drift
(proving one scene's bindings with another scene's genuine
completion) and initial-snapshot drift (a ledger anchored at a
different initially-reachable snapshot, an empty ledger beside a
drifted projection, a reforged event fingerprint, a kernel-false or
noncanonical payload, a gapped, duplicated, foreign, or over-budget
event ledger, head drift, cross-wired child identities, a partial
batch, an oversized batch or payload BLOB, a damaged precheck length,
missing child-job or checkpoint foreign-key targets, and occurrence
identity drift) all failing closed as typed fixed-text corruption —
the over-budget ledger as the typed no-proof unsupported-history
outcome, never a truncated proof; malformed arguments and unregistered
occurrences as the typed rejection; zero present binding rows over a
successfully read registered occurrence as the one ``None`` absence;
read/begin/commit/rollback uncertainty as the one dedicated typed
read-unavailable error — raised outside every except handler so no
hostile SQLite text survives a cause, context, or traceback, and a
rollback failure after an already-classified corruption never leaking
the prior category; hostile ports and hostile scenes normalizing to
fresh fixed value-free errors of the exact categories — including
constructed persistence errors of the three read categories, an
unexpected persistence subclass, a callable raising hostile text, a
scene whose attribute access raises typed or generic hostile errors,
an equal-content scalar impostor — nested identity, input-ref,
command-key, record-column, and UTC-instant scalars alike — inside a
child projection, an event's prior or result snapshot, an event
command, an event record column, or a recorded result, a reforged
record digest, and scrambled children — with distinct
messages kept only through the exact closed fixed-text whitelist; the
genuine source validated before the port is touched at all; and the
existing d3c1/d3c2 read transactions never joined or claimed atomic
by this API — the composition imports neither sibling, performs
exactly one port read, and a duck port whose sibling methods raise is
never touched. Closed guards prove the repository's public surface is
exactly one read method, the new modules import only their allowed
dependencies, no production module imports either new module, the
store factory and private capability fail closed, and no writer,
registration, replay, or authority surface is added. No provider,
network, process, credential, V2, or ``data/`` surface is ever
touched.
"""

import ast
import copy
import dataclasses
import hashlib
import importlib.util
import json
import sqlite3
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.application.sidecar_child_chain_proof as composition_module
import trader.persistence.sidecar_child_chain_read as read_module
from trader.application import (
    SidecarChildChainObservation,
    SidecarChildChainSourceProof,
    prove_sidecar_child_job_chains,
)
from trader.application.sidecar_child_binding_evidence import (
    _decode_canonical_object,
    _decode_snapshot_object,
    encode_sidecar_child_job_snapshot,
)
from trader.jobs import (
    DomainJob,
    JobStatus,
    JobTransition,
    JobTransitionKind,
    apply_job_transition,
)
from trader.persistence import (
    SIDECAR_CHILD_EVENT_PROOF_BUDGET,
    CandidateStore,
    PersistenceError,
    SidecarChildChainDurableChildScene,
    SidecarChildChainDurableScene,
    SidecarChildChainReadCorruption,
    SidecarChildChainReadRejection,
    SidecarChildChainReadUnavailable,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    encode_event_payloads,
    job_transition_semantic_fingerprint,
)
from trader.persistence.serialization import format_utc
from trader.persistence.sidecar_child_chain_read import (
    _CHILD_CHAIN_READ_REPOSITORY_CAPABILITY,
    SidecarChildChainReadRepository,
)

# The focused d3b suite is the single source of the genuine completion
# scene harness (which itself loads the c4c2/c4c1/c4b3b/c4b2/c4b1
# suites); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying its scaffolding.
_SPEC = importlib.util.spec_from_file_location(
    "focused_d3b_child_chain_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_binding_evidence.py",
)
d3b = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(d3b)
c4c2 = d3b.c4c2
c4c1 = c4c2.c4c1
c4b1 = c4c1.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
OCCURRENCE_TABLE = "daily_review_sidecar_occurrences"
CHECKPOINT_TABLE = "daily_review_sidecar_checkpoints"
BINDING_TABLE = "daily_review_sidecar_child_job_bindings"
EVENTS_TABLE = "job_transition_events"
JOBS_TABLE = "jobs"
OWNER_A = c4b1.OWNER_A
HOSTILE_TEXT = "HOSTILE-sentinel-VALUE-qqq"
HOSTILE_SQL_TEXT = "HOSTILE-sqlite-SENTINEL-text"
SCENE_REPR = "<durable child-chain read scene>"
CHILD_SCENE_REPR = "<durable child-chain child read scene>"
PROOF_REPR = "<sidecar child-chain source proof>"
OBSERVATION_REPR = "<sidecar child-chain observation>"
NOW = datetime(2026, 10, 14, 9, 0, tzinfo=UTC)

_DURABLE_TABLES = d3b._DURABLE_TABLES


class _StrSub(str):
    """An equal-content exact-type impostor nested scalar."""


#: The d2 child-registration/batch write-seam tokens; the new surfaces
#: must stay free of every one so the unchanged d2 no-writer guard
#: keeps passing and stays meaningful.
_SEAM_NAME_TOKENS = (
    "child_registration",
    "child_binding",
    "register_child",
    "register_children",
    "create_children",
    "batch_create",
)

_VALUE_FREE_GUARD_TOKENS = ("job-dr-1", "occ-dr-1", "worker-a", "drscjj_")


def _clean(excinfo, *extra_sentinels) -> None:
    """Assert neither a cause nor a context carries any value."""

    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    rendered = "".join(
        traceback.format_exception(
            type(excinfo.value), excinfo.value, excinfo.value.__traceback__
        )
    )
    sentinels = (HOSTILE_TEXT, HOSTILE_SQL_TEXT, *extra_sentinels)
    for sentinel in sentinels:
        assert sentinel not in rendered
        assert sentinel not in str(excinfo.value)


# -- scene, seeding, and port plumbing ----------------------------------------------


def _committed(scene):
    """One genuine committed completion and its accepted inventory."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _committed_reconciled(scene):
    """One genuine committed completion over reconciled proofs."""

    inventory = c4c2._reconciled_accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _reader(store: CandidateStore) -> SidecarChildChainReadRepository:
    return store.child_job_chain_read_repository()


def _prove(reader, completion) -> SidecarChildChainSourceProof | None:
    return prove_sidecar_child_job_chains(reader, completion)


def _counts(path: Path) -> dict:
    return {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}


def _decoded_initial(row: dict) -> DomainJob:
    """Decode one binding row's exact initial snapshot value."""

    decoded = _decode_canonical_object(row["child_job_snapshot"])
    assert decoded is not None
    job = _decode_snapshot_object(decoded)
    assert job is not None
    return job


def _insert_job(conn, job: DomainJob) -> None:
    """Insert one hypothetical child ``jobs`` row as a raw SQL fixture.

    The row carries exactly the supplied immutable snapshot — for the
    genuine batch, the exact initial SCHEDULED value encoded in the
    binding — and is never created through a job repository.
    """

    error = job.error_classification
    conn.execute(
        f"""
        INSERT INTO {JOBS_TABLE} (
          job_id, job_type, subject_type, subject_id, idempotency_key,
          status, scheduled_at, deadline_at, attempt_count, max_attempts,
          lease_owner, claim_token, lease_until, input_ref, input_hash,
          output_ref, output_hash, error_class, error_scope, runtime_ref,
          created_at, started_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                  ?, ?, ?, ?, ?)
        """,
        (
            job.identity.job_id,
            job.identity.job_type,
            job.identity.subject_type.value,
            job.identity.subject_id,
            job.identity.idempotency_key,
            job.status.value,
            format_utc(job.scheduled_at),
            format_utc(job.deadline_at),
            job.attempt_count,
            job.max_attempts,
            job.lease_owner,
            job.claim_token,
            None if job.lease_until is None else format_utc(job.lease_until),
            job.input_ref,
            job.input_hash,
            job.output_ref,
            job.output_hash,
            None if error is None else error.error_class.value,
            None if error is None else error.error_scope.value,
            job.runtime_ref,
            format_utc(job.created_at),
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
        ),
    )


def _update_projection(conn, job: DomainJob) -> None:
    """Swap one child's projection row to the supplied snapshot."""

    error = job.error_classification
    conn.execute(
        f"""
        UPDATE {JOBS_TABLE} SET status = ?, scheduled_at = ?, deadline_at = ?,
          attempt_count = ?, max_attempts = ?, lease_owner = ?,
          claim_token = ?, lease_until = ?, input_ref = ?, input_hash = ?,
          output_ref = ?, output_hash = ?, error_class = ?, error_scope = ?,
          runtime_ref = ?, started_at = ?, completed_at = ?, created_at = ?
          WHERE job_id = ?
        """,
        (
            job.status.value,
            format_utc(job.scheduled_at),
            format_utc(job.deadline_at),
            job.attempt_count,
            job.max_attempts,
            job.lease_owner,
            job.claim_token,
            None if job.lease_until is None else format_utc(job.lease_until),
            job.input_ref,
            job.input_hash,
            job.output_ref,
            job.output_hash,
            None if error is None else error.error_class.value,
            None if error is None else error.error_scope.value,
            job.runtime_ref,
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
            format_utc(job.created_at),
            job.identity.job_id,
        ),
    )


def _event_values(job: DomainJob, command: JobTransition, sequence: int) -> tuple:
    """One complete hypothetical event row over the pure V3-02 codec."""

    result = apply_job_transition(job, command)
    prior_json, command_json, result_json = encode_event_payloads(job, command, result)
    return (
        1,
        job.identity.job_id,
        sequence,
        command.idempotency_key,
        job_transition_semantic_fingerprint(command),
        prior_json,
        command_json,
        result_json,
        result.prior_status.value,
        result.result_status.value,
        result.prior_attempt_count,
        result.result_attempt_count,
        format_utc(command.occurred_at),
    )


_EVENT_INSERT_SQL = f"""
    INSERT INTO {EVENTS_TABLE} (
      schema_version, job_id, sequence, idempotency_key, fingerprint,
      prior_job_json, command_json, result_json, prior_status,
      result_status, prior_attempt_count, result_attempt_count, recorded_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """


def _record_event(conn, job: DomainJob, command: JobTransition, sequence: int):
    """Insert one genuine-shaped event and advance the projection row."""

    values = _event_values(job, command, sequence)
    conn.execute(_EVENT_INSERT_SQL, values)
    head = apply_job_transition(job, command).job
    _update_projection(conn, head)
    return head


def _claim_command(job: DomainJob, key: str, occurred_at: datetime) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        lease_owner=OWNER_A[0],
        claim_token=f"token-{key}",
        lease_until=occurred_at + timedelta(minutes=30),
    )


def _start_command(job: DomainJob, key: str, occurred_at: datetime) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.START,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        claim_token=job.claim_token,
        runtime_ref=f"runtime-{key}",
    )


def _complete_command(job: DomainJob, key: str, occurred_at: datetime) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.COMPLETE,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        claim_token=job.claim_token,
        output_ref=f"runs/run-fx/outputs/{key}.json",
        output_hash=hashlib.sha256(b"fx-output").hexdigest(),
    )


def _renew_command(job: DomainJob, key: str, occurred_at: datetime) -> JobTransition:
    """One kernel-valid RUNNING lease renewal (test fixture only).

    Keeps the child exactly RUNNING and changes only the lease, so a
    newly added scene can demonstrate a changed RUNNING head without
    any terminal transition — no newly added test may complete or
    fail a child (V3-04V3d4c6b).
    """

    return JobTransition(
        kind=JobTransitionKind.RENEW,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        lease_owner=job.lease_owner,
        claim_token=job.claim_token,
        lease_until=job.lease_until + (job.deadline_at - job.lease_until) / 2,
    )


def _advance_child(conn, row: dict, through: str) -> DomainJob:
    """Advance one child's hypothetical chain through a named state.

    ``zero`` leaves the exact initial SCHEDULED snapshot; ``claimed``,
    ``running``, and ``completed`` append the matching genuine-shaped
    events over the pure kernel and advance the projection row.
    """

    job = _decoded_initial(row)
    occurred = job.scheduled_at + timedelta(minutes=20)
    if through == "zero":
        return job
    if through in ("claimed", "running", "completed"):
        job = _record_event(conn, job, _claim_command(job, "fx-claim", occurred), 1)
    if through in ("running", "completed"):
        job = _record_event(
            conn,
            job,
            _start_command(job, "fx-start", occurred + timedelta(minutes=1)),
            2,
        )
    if through == "completed":
        job = _record_event(
            conn,
            job,
            _complete_command(job, "fx-complete", occurred + timedelta(minutes=2)),
            3,
        )
        return job
    return job


def _insert_binding_rows(conn, rows) -> None:
    """Insert complete detached row values as pure SQL test fixtures."""

    for row in rows:
        columns = ", ".join(row)
        placeholders = ", ".join("?" for _ in row)
        conn.execute(
            f"INSERT INTO {BINDING_TABLE} ({columns}) VALUES ({placeholders})",
            tuple(row.values()),
        )


def _seed_genuine_batch(scene, completion, **job_overrides):
    """Seed one complete hypothetical persisted batch for a completion.

    Builds the genuine d3b row values, inserts hypothetical child
    ``jobs`` rows carrying exactly each binding's decoded initial
    SCHEDULED snapshot, inserts the binding rows, and returns
    ``(specs, rows)``.
    """

    specs, rows = d3b._sample_rows(completion, **job_overrides)
    for row in rows:
        _insert_job(scene.store.conn, _decoded_initial(row))
    _insert_binding_rows(scene.store.conn, rows)
    return specs, rows


class _CountingPort:
    """Test-only counting port over the real read repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls: list[str] = []

    def read_durable_child_chain_scene(self, occurrence_id: str):
        self.calls.append(occurrence_id)
        return self._repository.read_durable_child_chain_scene(occurrence_id)


class _ZeroCallPort:
    """A port whose read must never be reached."""

    def __init__(self) -> None:
        self.calls = 0

    def read_durable_child_chain_scene(self, occurrence_id: str):
        self.calls += 1
        raise AssertionError("the read must never be reached")


class _ServingPort:
    """A port whose read serves one fixed scene value."""

    def __init__(self, value) -> None:
        self._value = value
        self.calls = 0

    def read_durable_child_chain_scene(self, occurrence_id: str):
        self.calls += 1
        return self._value


class _SiblingRefusingPort:
    """A duck port whose d3c1/d3c2 methods must never be reached."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.sibling_calls = 0

    def read_structural_child_job_binding_rows(self, occurrence_id: str):
        self.sibling_calls += 1
        raise AssertionError("the d3c1 seam must never be joined here")

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.sibling_calls += 1
        raise AssertionError("the d3c2 seam must never be joined here")

    def read_durable_child_chain_scene(self, occurrence_id: str):
        return self._repository.read_durable_child_chain_scene(occurrence_id)


class _FailingConn:
    """Test-only connection wrapper injecting hostile SQL failures."""

    def __init__(self, conn, fail_prefixes: tuple[str, ...]) -> None:
        self._conn = conn
        self._fail_prefixes = fail_prefixes

    def execute(self, sql, *args):
        for prefix in self._fail_prefixes:
            if sql.strip().upper().startswith(prefix):
                raise sqlite3.OperationalError(HOSTILE_SQL_TEXT)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _MidReadRivalConn:
    """Runs one rival action just before one later scoped read."""

    def __init__(self, conn, action, marker: str) -> None:
        self._conn = conn
        self._action = action
        self._marker = marker
        self._fired = False

    def execute(self, sql, *args):
        if not self._fired and self._marker in sql:
            self._fired = True
            self._action()
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _DoctoredLengthCursor:
    """A cursor yielding one doctored bounded-precheck row."""

    def __init__(self, row) -> None:
        self._row = row

    def fetchall(self):
        return [self._row]

    def fetchone(self):
        return self._row


class _DoctoredLengthConn:
    """Test-only connection doctoring the bounded length precheck."""

    def __init__(self, conn, row) -> None:
        self._conn = conn
        self._row = row

    def execute(self, sql, *args):
        if "length(source_payload)" in sql:
            return _DoctoredLengthCursor(self._row)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _HostileGetAttrPort:
    """A port whose attribute access raises hostile text."""

    def __getattr__(self, name):
        raise RuntimeError(HOSTILE_TEXT)


def _hostile_typed_scene(text: str):
    """A scene value whose attribute access raises typed hostile text."""

    class _Scene:
        def __getattribute__(self, name):
            raise SidecarChildChainReadCorruption(text)

    return _Scene()


#: A relaxed rebuild of the binding relation for out-of-contract row
#: counts and missing foreign-key targets: identical columns and
#: primary key, but none of the CHECK/unique/foreign-key fences the
#: genuine generation enforces. Only the already-constructed
#: repository of the store opened before the rebuild reads it.
_RELAXED_BINDING_DDL = f"""
CREATE TABLE {BINDING_TABLE} (
  binding_id TEXT NOT NULL PRIMARY KEY,
  binding_schema_version INTEGER NOT NULL,
  occurrence_id TEXT NOT NULL,
  source_checkpoint_id TEXT NOT NULL,
  source_checkpoint_sequence INTEGER NOT NULL,
  source_checkpoint_phase TEXT NOT NULL,
  source_checkpoint_kind TEXT NOT NULL,
  source_checkpoint_fingerprint TEXT NOT NULL,
  child_job_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  descriptor_contract_version INTEGER NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  inventory_contract_version INTEGER NOT NULL,
  inventory_id TEXT NOT NULL,
  inventory_fingerprint TEXT NOT NULL,
  spec_contract_version INTEGER NOT NULL,
  spec_id TEXT NOT NULL,
  spec_fingerprint TEXT NOT NULL,
  unit_id TEXT NOT NULL,
  unit_ordinal INTEGER NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  proof_id TEXT NOT NULL,
  proof_fingerprint TEXT NOT NULL,
  accepted_external_handle TEXT NOT NULL,
  batch_unit_count INTEGER NOT NULL,
  source_payload BLOB NOT NULL,
  source_payload_sha256 TEXT NOT NULL,
  envelope_payload BLOB NOT NULL,
  envelope_fingerprint TEXT NOT NULL,
  child_job_snapshot BLOB NOT NULL,
  child_job_fingerprint TEXT NOT NULL,
  child_created_at TEXT NOT NULL,
  child_scheduled_at TEXT NOT NULL,
  child_deadline_at TEXT NOT NULL,
  child_max_attempts INTEGER NOT NULL,
  child_input_ref TEXT NOT NULL,
  child_input_hash TEXT NOT NULL,
  child_input_payload BLOB NOT NULL,
  child_input_payload_sha256 TEXT NOT NULL,
  registered_at TEXT NOT NULL
)
"""

#: A relaxed rebuild of the transition-event ledger for duplicate
#: sequence fixtures: identical columns, but none of the CHECK/unique/
#: foreign-key fences the genuine generation enforces.
_RELAXED_EVENTS_DDL = f"""
CREATE TABLE {EVENTS_TABLE} (
  id INTEGER PRIMARY KEY,
  schema_version INTEGER NOT NULL,
  job_id TEXT NOT NULL,
  sequence INTEGER NOT NULL,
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
"""


def _relax_binding_table(store: CandidateStore) -> None:
    store.conn.execute(f"DROP TABLE {BINDING_TABLE}")
    store.conn.execute(_RELAXED_BINDING_DDL)


def _relax_events_table(store: CandidateStore) -> None:
    # Foreign keys are disabled only for the two DDL statements: the
    # genuine generation's ledger table is a parent of later sidecar
    # relations, and the relaxed rebuild must not be blocked by rows
    # the read under test never touches.
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(f"DROP TABLE {EVENTS_TABLE}")
    store.conn.execute(_RELAXED_EVENTS_DDL)
    store.conn.execute("PRAGMA foreign_keys = ON")


def _fixture_row(**overrides) -> dict:
    """One shape-complete relaxed binding row for bound and FK probes;
    pure SQL test data over the genuine scene's real parents."""

    row = {
        "binding_id": "binding-fx-1",
        "binding_schema_version": 1,
        "occurrence_id": "occ-dr-1",
        "source_checkpoint_id": "",
        "source_checkpoint_sequence": 4,
        "source_checkpoint_phase": "spawn",
        "source_checkpoint_kind": "completed",
        "source_checkpoint_fingerprint": "c" * 64,
        "child_job_id": "job-fx-child-1",
        "parent_job_id": "job-dr-1",
        "parent_job_fingerprint": "d" * 64,
        "descriptor_contract_version": 1,
        "descriptor_id": "descriptor-fx",
        "descriptor_fingerprint": "e" * 64,
        "inventory_contract_version": 1,
        "inventory_id": "inventory-fx",
        "inventory_fingerprint": "f" * 64,
        "spec_contract_version": 1,
        "spec_id": "spec-fx-1",
        "spec_fingerprint": "0" * 64,
        "unit_id": "unit-fx-1",
        "unit_ordinal": 1,
        "unit_fingerprint": "1" * 64,
        "proof_id": "proof-fx-1",
        "proof_fingerprint": "2" * 64,
        "accepted_external_handle": "handle-fx-1",
        "batch_unit_count": 4,
        "source_payload": b'{"$schema":"fx.source"}',
        "source_payload_sha256": "3" * 64,
        "envelope_payload": b'{"$schema":"fx.envelope"}',
        "envelope_fingerprint": "4" * 64,
        "child_job_snapshot": b'{"$schema":"fx.snapshot"}',
        "child_job_fingerprint": "5" * 64,
        "child_created_at": NOW.isoformat(),
        "child_scheduled_at": (NOW + timedelta(minutes=10)).isoformat(),
        "child_deadline_at": (NOW + timedelta(hours=3)).isoformat(),
        "child_max_attempts": 3,
        "child_input_ref": "runs/run-fx/inputs/child-1.json",
        "child_input_hash": "6" * 64,
        "child_input_payload": b'{"$schema":"fx.input"}',
        "child_input_payload_sha256": "7" * 64,
        "registered_at": NOW.isoformat(),
    }
    row.update(overrides)
    return row


def _real_checkpoint_id(store: CandidateStore) -> str:
    row = store.conn.execute(
        f"SELECT checkpoint_id FROM {CHECKPOINT_TABLE} "
        "WHERE occurrence_id = 'occ-dr-1' AND sequence = 4"
    ).fetchone()
    assert row is not None
    return row["checkpoint_id"]


def _occurrence_fingerprint(store: CandidateStore) -> str:
    row = store.conn.execute(
        f"SELECT parent_job_fingerprint FROM {OCCURRENCE_TABLE} "
        "WHERE occurrence_id = 'occ-dr-1'"
    ).fetchone()
    return row["parent_job_fingerprint"]


def _dummy_event_rows(count: int, job_id: str) -> list[tuple]:
    return [
        (
            None,
            1,
            job_id,
            index + 1,
            f"fx-key-{index}",
            "f" * 64,
            "{}",
            "{}",
            "{}",
            "running",
            "running",
            0,
            0,
            "2026-01-01T00:00:00.000000+00:00",
        )
        for index in range(count)
    ]


def _insert_dummy_events(store: CandidateStore, count: int, job_id: str) -> None:
    store.conn.executemany(
        f"INSERT INTO {EVENTS_TABLE} (id, schema_version, job_id, sequence, "
        "idempotency_key, fingerprint, prior_job_json, command_json, "
        "result_json, prior_status, result_status, prior_attempt_count, "
        "result_attempt_count, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        _dummy_event_rows(count, job_id),
    )


# -- 1. exact proofs ---------------------------------------------------------------


def test_the_durable_scene_decodes_every_child_truth(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scene.db") as scene:
        completion, _ = _committed(scene)
        specs, seeded = _seed_genuine_batch(scene, completion)
        durable = _reader(scene.store).read_durable_child_chain_scene("occ-dr-1")
        assert type(durable) is SidecarChildChainDurableScene
        assert durable.occurrence_id == "occ-dr-1"
        assert len(durable.binding_rows) == len(specs) == 4
        assert len(durable.children) == 4
        for row, child, spec in zip(durable.binding_rows, durable.children, specs):
            # The exact structural row bytes are preserved uncoerced.
            assert row["child_job_snapshot"] == (
                next(
                    seeded_row["child_job_snapshot"]
                    for seeded_row in seeded
                    if seeded_row["unit_ordinal"] == row["unit_ordinal"]
                )
            )
            assert child.child_job_id == spec.job_identity.job_id
            assert type(child.current_projection) is DomainJob
            # The exact initial SCHEDULED zero-event state: the current
            # projection is the bound initial snapshot and the ledger
            # is empty.
            assert child.current_projection == _decoded_initial(row)
            assert child.transition_events == ()
            assert repr(child) == CHILD_SCENE_REPR
        assert repr(durable) == SCENE_REPR
        assert copy.deepcopy(durable) == durable


@pytest.mark.v3_characterization
def test_zero_event_children_prove_their_bound_initial_snapshots(tmp_path):
    path = tmp_path / "zero.db"
    with c4b1._attempt_scene(tmp_path, "zero.db") as scene:
        completion, _ = _committed(scene)
        specs, _ = _seed_genuine_batch(scene, completion)
        before = _counts(path)
        port = _CountingPort(_reader(scene.store))
        proof = prove_sidecar_child_job_chains(port, completion)
        assert port.calls == ["occ-dr-1"]
        assert type(proof) is SidecarChildChainSourceProof
        assert proof.occurrence_id == "occ-dr-1"
        assert proof.batch_unit_count == len(specs) == 4
        assert [observation.unit_ordinal for observation in proof.children] == [
            1,
            2,
            3,
            4,
        ]
        for observation in proof.children:
            assert type(observation) is SidecarChildChainObservation
            assert observation.current_status is JobStatus.SCHEDULED
            assert observation.attempt_count == 0
            assert observation.lease_owner is None
            assert observation.lease_until is None
            assert observation.transition_event_count == 0
            assert repr(observation) == OBSERVATION_REPR
        assert repr(proof) == PROOF_REPR
        assert copy.deepcopy(proof) == proof
        # Pure read: no durable table changed.
        assert _counts(path) == before


def test_the_single_unit_source_proves_the_same_shape(tmp_path):
    with c4b1._attempt_scene(tmp_path, "single.db", two_work_items=False) as scene:
        inventory = c4c1._verify(
            scene.repository,
            scene.spawn_result,
            c4c1._accepted_inventory_proofs(scene, count=2),
        )
        completion = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert completion.disposition is c4c2.COMMITTED
        specs, _ = _seed_genuine_batch(scene, completion)
        proof = _prove(_CountingPort(_reader(scene.store)), completion)
        assert proof is not None
        assert proof.batch_unit_count == len(specs) == 2
        assert [observation.unit_ordinal for observation in proof.children] == [1, 2]


def test_the_reconciled_accepted_source_proves_the_same_shape(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion, _ = _committed_reconciled(scene)
        _seed_genuine_batch(scene, completion)
        proof = _prove(_CountingPort(_reader(scene.store)), completion)
        assert proof is not None
        assert proof.batch_unit_count == 4


def test_valid_later_transition_states_stay_observations_only(tmp_path):
    path = tmp_path / "states.db"
    with c4b1._attempt_scene(tmp_path, "states.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        states = ("zero", "claimed", "running", "completed")
        for row, state in zip(seeded, states):
            _advance_child(scene.store.conn, row, state)
        before = _counts(path)
        proof = _prove(_CountingPort(_reader(scene.store)), completion)
        assert proof is not None
        observed = {
            observation.unit_ordinal: observation for observation in proof.children
        }
        assert observed[1].current_status is JobStatus.SCHEDULED
        assert observed[1].attempt_count == 0
        assert observed[1].lease_owner is None
        assert observed[1].transition_event_count == 0
        assert observed[2].current_status is JobStatus.CLAIMED
        assert observed[2].attempt_count == 1
        assert observed[2].lease_owner == OWNER_A[0]
        assert observed[2].lease_until is not None
        assert observed[2].transition_event_count == 1
        assert observed[3].current_status is JobStatus.RUNNING
        assert observed[3].attempt_count == 1
        assert observed[3].lease_owner == OWNER_A[0]
        assert observed[3].transition_event_count == 2
        assert observed[4].current_status is JobStatus.COMPLETED
        assert observed[4].attempt_count == 1
        assert observed[4].lease_owner is None
        assert observed[4].lease_until is None
        assert observed[4].transition_event_count == 3
        # Pure read: no durable table changed, and the observed states
        # are plain observations — the proof type carries no success,
        # schedulability, output-validity, or authorization surface.
        assert _counts(path) == before
        assert not hasattr(proof, "parent_status")
        assert not hasattr(proof, "green")
        assert not hasattr(proof, "schedulable")


# -- the additive event-head fingerprint observation (V3-04V3d4c6b) ---------------


def _expected_event_head_fingerprint(events, head) -> str:
    """Independently recompute the frozen event-head fingerprint.

    The oracle mirrors the frozen ADR rule exactly: the domain-separated
    canonical JSON of the verified last event record's complete identity
    — schema version, job id, sequence, per-event idempotency key,
    semantic fingerprint, and recording time — plus the canonical
    digest of the resulting head snapshot — or, for the valid empty
    ledger, the distinct domain-separated initial-snapshot head form
    over the bound initial SCHEDULED snapshot.
    """

    head_digest = encode_sidecar_child_job_snapshot(head).sha256
    if events:
        last = events[-1]
        payload = {
            "$schema": "v3.daily-review-sidecar.child-chain.event-head.v1",
            "event_schema_version": last.schema_version,
            "job_id": last.job_id,
            "sequence": last.sequence,
            "idempotency_key": last.idempotency_key,
            "semantic_fingerprint": last.fingerprint,
            "recorded_at": last.recorded_at.isoformat(),
            "head_snapshot_sha256": head_digest,
        }
    else:
        payload = {
            "$schema": (
                "v3.daily-review-sidecar.child-chain.initial-snapshot-head.v1"
            ),
            "head_snapshot_sha256": head_digest,
        }
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def test_zero_event_children_observe_the_initial_snapshot_head_form(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head-zero.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        proof = _prove(_reader(scene.store), completion)
        assert proof is not None
        observed = {item.unit_ordinal: item for item in proof.children}
        for row in seeded:
            observation = observed[row["unit_ordinal"]]
            assert observation.transition_event_count == 0
            # The empty-chain head is the explicit domain-separated
            # initial-snapshot form over the bound initial snapshot.
            assert observation.event_head_fingerprint == (
                _expected_event_head_fingerprint((), _decoded_initial(row))
            )
        # Distinct children carry distinct initial snapshots, so the
        # observed heads are distinct — and none collides with any
        # non-empty-chain head form.
        values = {item.event_head_fingerprint for item in proof.children}
        assert len(values) == 4


def test_transitioned_children_observe_their_verified_event_heads(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head-states.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        states = ("zero", "claimed", "running", "running")
        heads = {}
        for row, state in zip(seeded, states):
            heads[row["unit_ordinal"]] = _advance_child(
                scene.store.conn, row, state
            )
        # The fourth child stays exactly RUNNING — no newly added
        # scene completes or fails a child — but its head changes
        # through one kernel-valid lease renewal.
        renewed = heads[seeded[3]["unit_ordinal"]]
        _record_event(
            scene.store.conn,
            renewed,
            _renew_command(
                renewed,
                "fx-head-renew",
                renewed.started_at
                + (renewed.lease_until - renewed.started_at) / 2,
            ),
            3,
        )
        proof = _prove(_reader(scene.store), completion)
        assert proof is not None
        observed = {item.unit_ordinal: item for item in proof.children}
        assert observed[4].current_status is JobStatus.RUNNING
        assert observed[4].transition_event_count == 3
        durable = _reader(scene.store).read_durable_child_chain_scene("occ-dr-1")
        assert durable is not None
        for row, child in zip(seeded, durable.children):
            observation = observed[row["unit_ordinal"]]
            # Every non-empty ledger's head fingerprint is exactly the
            # frozen rule over that child's own verified last event and
            # canonical resulting head snapshot.
            if child.transition_events:
                assert observation.event_head_fingerprint == (
                    _expected_event_head_fingerprint(
                        child.transition_events, child.current_projection
                    )
                )
        # The four different heads (initial, claimed, started, and the
        # renewed still-RUNNING one) observe four distinct
        # fingerprints.
        values = {item.event_head_fingerprint for item in proof.children}
        assert len(values) == 4


def test_a_later_valid_event_changes_the_observed_event_head(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head-change.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        row = seeded[0]
        running = _advance_child(scene.store.conn, row, "running")
        first = _prove(_reader(scene.store), completion)
        assert first is not None
        first_fingerprint = first.children[0].event_head_fingerprint
        # One more kernel-valid lease renewal over the same anchored
        # chain — the child stays exactly RUNNING, and the head
        # observation must change after the full re-proof.
        _record_event(
            scene.store.conn,
            running,
            _renew_command(
                running,
                "fx-head-renew",
                running.started_at
                + (running.lease_until - running.started_at) / 2,
            ),
            3,
        )
        second = _prove(_reader(scene.store), completion)
        assert second is not None
        assert second.children[0].current_status is JobStatus.RUNNING
        assert second.children[0].transition_event_count == 3
        assert (
            second.children[0].event_head_fingerprint != first_fingerprint
        )
        durable = _reader(scene.store).read_durable_child_chain_scene("occ-dr-1")
        assert durable is not None
        child = durable.children[0]
        assert second.children[0].event_head_fingerprint == (
            _expected_event_head_fingerprint(
                child.transition_events, child.current_projection
            )
        )


def test_an_absent_binding_set_over_a_registered_occurrence_is_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent.db") as scene:
        completion, _ = _committed(scene)
        port = _CountingPort(_reader(scene.store))
        assert _prove(port, completion) is None
        assert port.calls == ["occ-dr-1"]
        # The repository itself distinguishes absence only after the
        # successful registered read.
        assert _reader(scene.store).read_durable_child_chain_scene("occ-dr-1") is None


def test_one_read_view_survives_a_mid_read_rival_commit(tmp_path):
    path = tmp_path / "wal.db"
    with c4b1._attempt_scene(tmp_path, "wal.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        rival_row = seeded[0]
        rival_initial = _decoded_initial(rival_row)
        reader = _reader(scene.store)
        # WAL mode: a rival writer may commit while this reader's
        # transaction is open, which is the only way to interleave a
        # durable change between the reader's occurrence read and its
        # later scoped reads inside one invocation.
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
        )
        fired: list[bool] = []

        def rival_commit() -> None:
            rival = CandidateStore.open(path)
            try:
                _record_event(
                    rival.conn,
                    rival_initial,
                    _claim_command(
                        rival_initial,
                        "fx-rival-claim",
                        rival_initial.scheduled_at + timedelta(minutes=25),
                    ),
                    1,
                )
            finally:
                rival.close()
            fired.append(True)

        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(real_conn, rival_commit, "FROM jobs")
        try:
            observed = reader.read_durable_child_chain_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        # The rival really committed between the occurrence read and
        # the child projection reads, and the reader's one transaction
        # still observed the earlier coherent zero-event snapshot.
        assert fired == [True]
        assert observed.children[0].transition_events == ()
        assert observed.children[0].current_projection == rival_initial
        in_view = prove_sidecar_child_job_chains(_ServingPort(observed), completion)
        assert in_view is not None
        assert in_view.children[0].current_status is JobStatus.SCHEDULED
        assert in_view.children[0].transition_event_count == 0
        # The next read — a new transaction and snapshot — sees the
        # rival's committed truth as the advanced observation.
        after = _prove(_reader(scene.store), completion)
        assert after is not None
        assert after.children[0].current_status is JobStatus.CLAIMED
        assert after.children[0].transition_event_count == 1


# -- 2. scope and genuine-source rejection ------------------------------------------


@pytest.mark.parametrize(
    "argument",
    [None, "", "   ", 123, object()],
)
def test_malformed_occurrence_arguments_reject_before_any_sql(tmp_path, argument):
    with c4b1._attempt_scene(tmp_path, "malformed.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarChildChainReadRejection) as excinfo:
            reader.read_durable_child_chain_scene(argument)
        _clean(excinfo)


@pytest.mark.parametrize(
    "forged",
    [None, object(), "completion", 123, {}],
)
def test_non_genuine_completions_reject_with_zero_port_calls(tmp_path, forged):
    with c4b1._attempt_scene(tmp_path, "forged.db") as scene:
        _committed(scene)
        port = _ZeroCallPort()
        with pytest.raises(SidecarChildChainReadRejection) as excinfo:
            prove_sidecar_child_job_chains(port, forged)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)
        assert port.calls == 0


def test_an_unregistered_occurrence_is_the_typed_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unregistered.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        with pytest.raises(SidecarChildChainReadRejection) as excinfo:
            _reader(scene.store).read_durable_child_chain_scene("occ-fx-absent")
        _clean(excinfo)


# -- 3. present corruption: batch shape ---------------------------------------------


def test_a_partial_batch_is_corruption_never_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "partial.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(f"DELETE FROM {BINDING_TABLE} WHERE unit_ordinal = 3")
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_cross_wired_child_identities_are_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crosswire.db") as scene:
        completion, _ = _committed(scene)
        specs, seeded = _seed_genuine_batch(scene, completion)
        # The unique/foreign-key fences of the genuine relation refuse
        # the swap itself, so the cross-wire is seeded over the relaxed
        # rebuild: every foreign-key target still exists, only the
        # redundant child identity copies are exchanged.
        _relax_binding_table(scene.store)
        _insert_binding_rows(scene.store.conn, seeded)
        first = specs[0].job_identity.job_id
        second = specs[1].job_identity.job_id
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET child_job_id = ? WHERE unit_ordinal = 1",
            (second,),
        )
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET child_job_id = ? WHERE unit_ordinal = 2",
            (first,),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_drifted_binding_digest_column_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "digest.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET spec_fingerprint = ? WHERE unit_ordinal = 2",
            ("a" * 64,),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_source_drift_against_another_genuine_completion_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "source-a.db") as scene_a:
        completion_a, _ = _committed(scene_a)
        _seed_genuine_batch(scene_a, completion_a)
        with c4b1._attempt_scene(tmp_path, "source-b.db") as scene_b:
            completion_b, _ = _committed(scene_b)
            # A genuine completion of a different durable scene never
            # proves this store's bindings.
            with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
                _prove(_reader(scene_a.store), completion_b)
            _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_the_sixty_fifth_binding_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversized-batch.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        for ordinal in range(1, 66):
            _insert_binding_rows(
                scene.store.conn,
                [
                    _fixture_row(
                        binding_id=f"binding-fx-{ordinal}",
                        source_checkpoint_id=_real_checkpoint_id(scene.store),
                        unit_id=f"unit-fx-{ordinal}",
                        unit_ordinal=ordinal,
                        spec_id=f"spec-fx-{ordinal}",
                        child_job_id=f"job-fx-child-{ordinal}",
                    )
                ],
            )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            reader.read_durable_child_chain_scene("occ-dr-1")
        _clean(excinfo)


def test_an_oversized_payload_blob_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversized-blob.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        blob = b"x" * (read_module._MAX_PAYLOAD_BYTES + 1)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET source_payload = ?, "
            "source_payload_sha256 = ? WHERE unit_ordinal = 1",
            (blob, hashlib.sha256(blob).hexdigest()),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


@pytest.mark.parametrize(
    "doctored_row",
    [
        (1, None, 16, 16, 16),
        (1, 0, 16, 16, 16),
        (1, 16, "16", 16, 16),
        (1, 16, 16, True, 16),
        (1, read_module._MAX_PAYLOAD_BYTES + 1, 16, 16, 16),
    ],
)
def test_damaged_precheck_lengths_are_typed_corruption(tmp_path, doctored_row):
    with c4b1._attempt_scene(tmp_path, "lengths.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _DoctoredLengthConn(real_conn, doctored_row)
        try:
            with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
                reader.read_durable_child_chain_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_a_missing_child_jobs_target_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "missing-job.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        _insert_binding_rows(
            scene.store.conn,
            [
                _fixture_row(
                    source_checkpoint_id=_real_checkpoint_id(scene.store),
                    child_job_id="job-fx-absent-child",
                )
            ],
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            reader.read_durable_child_chain_scene("occ-dr-1")
        _clean(excinfo)


def test_a_missing_checkpoint_target_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "missing-cp.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        _insert_binding_rows(
            scene.store.conn,
            [_fixture_row(source_checkpoint_id="cp-fx-absent")],
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            reader.read_durable_child_chain_scene("occ-dr-1")
        _clean(excinfo)


def test_occurrence_identity_drift_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "occ-drift.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        _insert_binding_rows(
            scene.store.conn,
            [
                _fixture_row(
                    source_checkpoint_id=_real_checkpoint_id(scene.store),
                    parent_job_fingerprint="e" * 64,
                )
            ],
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            reader.read_durable_child_chain_scene("occ-dr-1")
        _clean(excinfo)


# -- 4. present corruption: child ledgers -------------------------------------------


def test_a_gapped_sequence_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "gap.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        occurred = initial.scheduled_at + timedelta(minutes=20)
        # The first event starts at sequence 2: a skipped sequence
        # never silently relinks.
        scene.store.conn.execute(
            _EVENT_INSERT_SQL,
            _event_values(
                initial, _claim_command(initial, "fx-gap-claim", occurred), 2
            ),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_duplicated_sequence_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "dup.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        occurred = initial.scheduled_at + timedelta(minutes=20)
        values = _event_values(
            initial, _claim_command(initial, "fx-dup-claim", occurred), 1
        )
        _relax_events_table(scene.store)
        scene.store.conn.execute(_EVENT_INSERT_SQL, values)
        scene.store.conn.execute(_EVENT_INSERT_SQL, values)
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_reforged_event_fingerprint_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fingerprint.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene.store.conn.execute(
            f"UPDATE {EVENTS_TABLE} SET fingerprint = ? "
            "WHERE job_id = ? AND sequence = 1",
            ("a" * 64, seeded[0]["child_job_id"]),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_noncanonical_event_payload_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "payload.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        stored = scene.store.conn.execute(
            f"SELECT prior_job_json FROM {EVENTS_TABLE} "
            "WHERE job_id = ? AND sequence = 1",
            (seeded[0]["child_job_id"],),
        ).fetchone()[0]
        scene.store.conn.execute(
            f"UPDATE {EVENTS_TABLE} SET prior_job_json = ? "
            "WHERE job_id = ? AND sequence = 1",
            (" " + stored, seeded[0]["child_job_id"]),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_typed_column_kernel_mismatch_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "column.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene.store.conn.execute(
            f"UPDATE {EVENTS_TABLE} SET result_status = 'scheduled' "
            "WHERE job_id = ? AND sequence = 1",
            (seeded[0]["child_job_id"],),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_foreign_event_identity_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        foreign_initial = _decoded_initial(seeded[1])
        occurred = foreign_initial.scheduled_at + timedelta(minutes=20)
        values = _event_values(
            foreign_initial,
            _claim_command(foreign_initial, "fx-foreign-claim", occurred),
            1,
        )
        # The event row is stored under the first child's job id while
        # its frozen payloads belong to the second child.
        doctored = (values[0], seeded[0]["child_job_id"], *values[2:])
        scene.store.conn.execute(_EVENT_INSERT_SQL, doctored)
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_projection_head_drift_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        _advance_child(scene.store.conn, seeded[0], "claimed")
        # Rewind the projection to the initial snapshot beside the
        # persisted claim: the head no longer equals the projection.
        _update_projection(scene.store.conn, initial)
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_an_empty_ledger_beside_a_drifted_projection_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "empty-drift.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        drifted = dataclasses.replace(
            initial, created_at=initial.created_at + timedelta(seconds=1)
        )
        _update_projection(scene.store.conn, drifted)
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_ledger_anchored_at_a_different_snapshot_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "anchor.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        # A different but still initially-reachable anchor: the pure
        # chain validator alone accepts it, only the binding-encoded
        # snapshot comparison rejects it.
        other_anchor = dataclasses.replace(
            initial, created_at=initial.created_at + timedelta(seconds=1)
        )
        occurred = initial.scheduled_at + timedelta(minutes=20)
        scene.store.conn.execute(
            _EVENT_INSERT_SQL,
            _event_values(
                other_anchor,
                _claim_command(other_anchor, "fx-anchor-claim", occurred),
                1,
            ),
        )
        head = apply_job_transition(
            other_anchor, _claim_command(other_anchor, "fx-anchor-claim", occurred)
        ).job
        _update_projection(scene.store.conn, head)
        # The repository itself returns the internally valid scene.
        durable = _reader(scene.store).read_durable_child_chain_scene("occ-dr-1")
        assert len(durable.children[0].transition_events) == 1
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


@pytest.mark.parametrize("extra", [1, 5])
def test_an_over_budget_ledger_is_the_no_proof_outcome(tmp_path, extra):
    with c4b1._attempt_scene(tmp_path, f"budget-{extra}.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _insert_dummy_events(
            scene.store,
            SIDECAR_CHILD_EVENT_PROOF_BUDGET + extra,
            seeded[0]["child_job_id"],
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


# -- 5. hostile ports and scenes -----------------------------------------------------


def test_a_port_without_the_read_method_is_the_typed_argument_error(tmp_path):
    with c4b1._attempt_scene(tmp_path, "port-shape.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(TypeError) as excinfo:
            prove_sidecar_child_job_chains(object(), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)
        hostile = _HostileGetAttrPort()
        with pytest.raises(TypeError) as excinfo:
            prove_sidecar_child_job_chains(hostile, completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


@pytest.mark.parametrize(
    "raised",
    [
        RuntimeError(HOSTILE_TEXT),
        PersistenceError(HOSTILE_TEXT),
        SidecarChildChainReadUnavailable(HOSTILE_TEXT),
        SidecarChildChainReadCorruption(HOSTILE_TEXT),
        SidecarChildChainReadRejection(HOSTILE_TEXT),
        ValueError(HOSTILE_TEXT),
    ],
)
def test_port_read_failures_normalize_to_fresh_fixed_categories(tmp_path, raised):
    class _RaisingPort:
        def read_durable_child_chain_scene(self, occurrence_id: str):
            raise raised

    with c4b1._attempt_scene(tmp_path, "port-raise.db") as scene:
        completion, _ = _committed(scene)
        port = _RaisingPort()
        if isinstance(raised, SidecarChildChainReadRejection):
            with pytest.raises(SidecarChildChainReadRejection) as excinfo:
                prove_sidecar_child_job_chains(port, completion)
        elif isinstance(raised, SidecarChildChainReadCorruption):
            with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
                prove_sidecar_child_job_chains(port, completion)
        else:
            with pytest.raises(SidecarChildChainReadUnavailable) as excinfo:
                prove_sidecar_child_job_chains(port, completion)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        assert HOSTILE_TEXT not in str(excinfo.value)
        assert excinfo.value is not raised


def _valid_scene(scene, completion) -> SidecarChildChainDurableScene:
    durable = _reader(scene.store).read_durable_child_chain_scene("occ-dr-1")
    assert durable is not None
    return durable


def _unfenced_scene(
    occurrence_id, binding_rows, children
) -> SidecarChildChainDurableScene:
    """One scene value assembled without its constructor fence.

    Hostile-port probes need shape-invalid scene values the frozen
    constructor would refuse; the composition's own fence rerun is the
    boundary under test, so the fixture bypasses construction only.
    """

    scene = object.__new__(SidecarChildChainDurableScene)
    object.__setattr__(scene, "occurrence_id", occurrence_id)
    object.__setattr__(scene, "binding_rows", binding_rows)
    object.__setattr__(scene, "children", children)
    return scene


def test_a_scrambled_children_tuple_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scramble.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        scrambled = _unfenced_scene(
            scene_value.occurrence_id,
            scene_value.binding_rows,
            (
                scene_value.children[1],
                scene_value.children[0],
                scene_value.children[2],
                scene_value.children[3],
            ),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(scrambled), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_reforged_served_event_fingerprint_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "served-fx.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        reforged = dataclasses.replace(child.transition_events[0], fingerprint="a" * 64)
        served_child = dataclasses.replace(
            child, transition_events=(reforged, *child.transition_events[1:])
        )
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_an_equal_content_scalar_impostor_projection_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "impostor.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        identity = child.current_projection.identity
        impostor_identity = dataclasses.replace(
            identity, subject_id=_StrSub(identity.subject_id)
        )
        impostor = dataclasses.replace(
            child.current_projection, identity=impostor_identity
        )
        served_child = dataclasses.replace(child, current_projection=impostor)
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        # Content equality alone would let the impostor through; only
        # the exact nested scalar contract rejects it.
        assert impostor == child.current_projection
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_prior_snapshot_scalar_impostor_is_corruption(tmp_path):
    # The reproduced Codex R1 probe: after a valid child claim, only
    # the first event's prior snapshot carries an equal-content str
    # subclass subject_id. Every content comparison, the kernel
    # replay, and the pure chain validator stay satisfied, so only the
    # exact nested identity contract over the event's embedded
    # snapshots rejects it.
    with c4b1._attempt_scene(tmp_path, "impostor-prior.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        prior = record.prior_job
        impostor_prior = dataclasses.replace(
            prior,
            identity=dataclasses.replace(
                prior.identity, subject_id=_StrSub(prior.identity.subject_id)
            ),
        )
        served_record = dataclasses.replace(record, prior_job=impostor_prior)
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor_prior == prior
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_result_snapshot_scalar_impostor_is_corruption(tmp_path):
    # The result-side counterpart of the reproduced R1 probe: the
    # equal-content impostor sits inside the first event's recorded
    # result snapshot.
    with c4b1._attempt_scene(tmp_path, "impostor-result.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        result_job = record.result.job
        impostor_result_job = dataclasses.replace(
            result_job,
            identity=dataclasses.replace(
                result_job.identity,
                subject_id=_StrSub(result_job.identity.subject_id),
            ),
        )
        served_result = dataclasses.replace(record.result, job=impostor_result_job)
        served_record = dataclasses.replace(record, result=served_result)
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor_result_job == result_job
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_projection_input_ref_impostor_is_corruption(tmp_path):
    # The reproduced Codex R2 probe (1): one zero-event child's current
    # projection carries an equal-content str subclass input_ref. The
    # DomainJob constructor accepts it and content equality with the
    # binding's decoded initial snapshot holds, so only the complete
    # exact snapshot contract rejects it.
    with c4b1._attempt_scene(tmp_path, "impostor-ref.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        projection = child.current_projection
        impostor = dataclasses.replace(
            projection, input_ref=_StrSub(projection.input_ref)
        )
        served_child = dataclasses.replace(child, current_projection=impostor)
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor == projection
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_prior_snapshot_input_ref_impostor_is_corruption(tmp_path):
    # The reproduced Codex R2 probe (2): after a valid claim event,
    # only the prior snapshot's input_ref is the equal-content str
    # subclass; the kernel replay and every content comparison stay
    # satisfied.
    with c4b1._attempt_scene(tmp_path, "impostor-prior-ref.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        prior = record.prior_job
        impostor_prior = dataclasses.replace(prior, input_ref=_StrSub(prior.input_ref))
        served_record = dataclasses.replace(record, prior_job=impostor_prior)
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor_prior == prior
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_result_snapshot_input_ref_impostor_is_corruption(tmp_path):
    # The result-side counterpart of the reproduced R2 probe: the
    # equal-content input_ref impostor sits inside the first event's
    # recorded result snapshot.
    with c4b1._attempt_scene(tmp_path, "impostor-result-ref.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        result_job = record.result.job
        impostor_result_job = dataclasses.replace(
            result_job, input_ref=_StrSub(result_job.input_ref)
        )
        served_result = dataclasses.replace(record.result, job=impostor_result_job)
        served_record = dataclasses.replace(record, result=served_result)
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor_result_job == result_job
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_command_key_impostor_is_corruption(tmp_path):
    # The reproduced Codex R3 probe: after a valid claim event, only
    # the event command's idempotency_key carries an equal-content str
    # subclass. The command constructor, the kernel, dataclass equality,
    # and the semantic fingerprint — which deliberately excludes the
    # command key — all accept it; the strict persisted decoder would
    # never return that event, so only the exact scalar shape fence
    # rejects it.
    with c4b1._attempt_scene(tmp_path, "impostor-cmd-key.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        command = record.command
        impostor_command = dataclasses.replace(
            command, idempotency_key=_StrSub(command.idempotency_key)
        )
        served_record = dataclasses.replace(record, command=impostor_command)
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor_command == command
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_record_scalar_impostor_is_corruption(tmp_path):
    # A representative record-level scalar impostor: the event's own
    # job_id column carries an equal-content str subclass. The record
    # constructor's identity anchors and the chain validator's job-id
    # check are content comparisons, so only the exact scalar shape
    # fence rejects it.
    with c4b1._attempt_scene(tmp_path, "impostor-rec.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        served_record = dataclasses.replace(record, job_id=_StrSub(record.job_id))
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_result_instant_impostor_is_corruption(tmp_path):
    # A representative result-side scalar impostor: the recorded
    # result's occurrence instant is an equal-content datetime
    # subclass. The result constructor, the kernel replay, and every
    # content comparison accept it; only the exact UTC-instant class
    # fence rejects it.
    class _DtSub(datetime):
        pass

    with c4b1._attempt_scene(tmp_path, "impostor-res-at.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        record = child.transition_events[0]
        occurred = record.result.occurred_at
        impostor_result = dataclasses.replace(
            record.result,
            occurred_at=_DtSub(
                occurred.year,
                occurred.month,
                occurred.day,
                occurred.hour,
                occurred.minute,
                occurred.second,
                occurred.microsecond,
                tzinfo=occurred.tzinfo,
            ),
        )
        served_record = dataclasses.replace(record, result=impostor_result)
        served_child = dataclasses.replace(child, transition_events=(served_record,))
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        assert impostor_result == record.result
        assert served_child == child
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_an_empty_served_ledger_under_a_running_projection_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "served-empty.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        occurred = initial.scheduled_at + timedelta(minutes=20)
        claimed = apply_job_transition(
            initial, _claim_command(initial, "fx-served-claim", occurred)
        ).job
        running = apply_job_transition(
            claimed,
            _start_command(claimed, "fx-served-start", occurred + timedelta(minutes=1)),
        ).job
        scene_value = _valid_scene(scene, completion)
        child = scene_value.children[0]
        served_child = dataclasses.replace(
            child, current_projection=running, transition_events=()
        )
        served = dataclasses.replace(
            scene_value,
            children=(served_child, *scene_value.children[1:]),
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_served_batch_that_fails_d3b_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "served-d3b.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        rows = [dict(row) for row in scene_value.binding_rows]
        rows[0]["spec_fingerprint"] = "a" * 64
        served = dataclasses.replace(scene_value, binding_rows=tuple(rows))
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_hostile_scene_attribute_never_leaks_its_text(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-scene.db") as scene:
        completion, _ = _committed(scene)
        hostile = _hostile_typed_scene(HOSTILE_TEXT)
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(hostile), completion)
        _clean(excinfo)

        class _GenericHostileScene:
            def __getattribute__(self, name):
                raise RuntimeError(HOSTILE_TEXT)

        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(
                _ServingPort(_GenericHostileScene()), completion
            )
        _clean(excinfo)


def test_a_malformed_scene_shape_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "shape.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        served = _unfenced_scene(
            scene_value.occurrence_id, scene_value.binding_rows, ()
        )
        with pytest.raises(SidecarChildChainReadCorruption) as excinfo:
            prove_sidecar_child_job_chains(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


# -- 6. read-unavailable and rollback uncertainty ------------------------------------


@pytest.mark.parametrize(
    "fail_prefixes",
    [
        ("BEGIN",),
        ("SELECT",),
        ("COMMIT",),
    ],
)
def test_sql_failures_are_the_typed_read_unavailable(tmp_path, fail_prefixes):
    with c4b1._attempt_scene(tmp_path, "sql.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, fail_prefixes)
        try:
            with pytest.raises(SidecarChildChainReadUnavailable) as excinfo:
                reader.read_durable_child_chain_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_a_failed_rollback_supersedes_a_classified_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rollback.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        # A repository-classified corruption first: the binding row no
        # longer carries its occurrence registration's parent
        # fingerprint, so the read fails inside the transaction before
        # the commit.
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET parent_job_fingerprint = ? "
            "WHERE unit_ordinal = 1",
            ("e" * 64,),
        )
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("ROLLBACK",))
        try:
            with pytest.raises(SidecarChildChainReadUnavailable) as excinfo:
                reader.read_durable_child_chain_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


# -- 7. the d3c1/d3c2 transactions are never joined ----------------------------------


def test_the_sibling_read_transactions_are_never_joined_or_claimed_atomic(tmp_path):
    with c4b1._attempt_scene(tmp_path, "siblings.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        port = _SiblingRefusingPort(_reader(scene.store))
        proof = prove_sidecar_child_job_chains(port, completion)
        assert proof is not None
        assert proof.batch_unit_count == 4
        assert port.sibling_calls == 0
        # The composition module references neither sibling seam.
        source = Path(composition_module.__file__).read_text(encoding="utf-8")
        assert "sidecar_child_binding_structural_read" not in source
        assert "sidecar_parent_sequence4_proof" not in source
        assert "read_structural_child_job_binding_rows" not in source
        assert "read_durable_parent_sequence4_scene" not in source


# -- 8. closed surface guards ---------------------------------------------------------


def test_the_seam_name_tokens_stay_absent_from_every_surface(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tokens.db") as scene:
        store = scene.store
        surfaces = (
            store.job_repository(),
            store.sidecar_repository(),
            store.child_job_binding_read_repository(),
            store.parent_sequence4_read_repository(),
            store.child_job_chain_read_repository(),
            store,
            type(store),
        )
        for surface in surfaces:
            for name in dir(surface):
                if name.startswith("_"):
                    continue
                for token in _SEAM_NAME_TOKENS:
                    assert token not in name, (name, token)


def test_the_store_factory_and_constructor_fail_closed(tmp_path):
    with CandidateStore.open(tmp_path / "factory.db") as store:
        reader = store.child_job_chain_read_repository()
        assert type(reader) is SidecarChildChainReadRepository
        assert store.child_job_chain_read_repository() is reader
    with CandidateStore.open(tmp_path / "factory-2.db"):
        pass
    conn = sqlite3.connect(str(tmp_path / "factory-2.db"), isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        with pytest.raises(V3StoreIdentityError) as excinfo:
            SidecarChildChainReadRepository(
                conn,
                _CHILD_CHAIN_READ_REPOSITORY_CAPABILITY,
            )
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
    memory_conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError):
            SidecarChildChainReadRepository(memory_conn)
    finally:
        memory_conn.close()


def test_the_repository_public_surface_is_exactly_one_read_method():
    public = [
        name
        for name in dir(SidecarChildChainReadRepository)
        if not name.startswith("_")
    ]
    assert public == ["read_durable_child_chain_scene"]


def _imported_modules(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_the_new_modules_import_only_allowed_dependencies():
    application_dir = REPO_ROOT / "trader" / "application"
    composition_path = application_dir / "sidecar_child_chain_proof.py"
    assert _imported_modules(composition_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "hashlib",
        "json",
        "typing",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_job_spec",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.sidecar_child_chain_read",
    }
    composition_source = composition_path.read_text(encoding="utf-8")
    for banned in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "import os",
        "open(",
        "datetime.now",
    ):
        assert banned not in composition_source, banned
    read_path = REPO_ROOT / "trader" / "persistence" / "sidecar_child_chain_read.py"
    assert _imported_modules(read_path) == {
        "__future__",
        "dataclasses",
        "sqlite3",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.job_repository",
        "trader.persistence.schema",
    }


def test_no_production_module_imports_the_new_modules():
    application_dir = REPO_ROOT / "trader" / "application"
    persistence_dir = REPO_ROOT / "trader" / "persistence"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if path.parent == application_dir:
            continue
        if path.parent == persistence_dir and path.name in (
            # The two sanctioned persistence import sites: the store
            # factory and the package read-handoff re-export.
            "store.py",
            "__init__.py",
            "sidecar_child_chain_read.py",
        ):
            continue
        assert "sidecar_child_chain_proof" not in source, path
        if path.name != "sidecar_child_chain_read.py":
            assert "sidecar_child_chain_read" not in source, path


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SidecarChildChainObservation",
        "SidecarChildChainProofPort",
        "SidecarChildChainSourceProof",
        "prove_sidecar_child_job_chains",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SIDECAR_CHILD_EVENT_PROOF_BUDGET",
        "SidecarChildChainDurableChildScene",
        "SidecarChildChainDurableScene",
        "SidecarChildChainReadCorruption",
        "SidecarChildChainReadRejection",
        "SidecarChildChainReadUnavailable",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name


def test_the_d3b_codec_module_stays_outside_persistence():
    read_source = Path(read_module.__file__).read_text(encoding="utf-8")
    assert "sidecar_child_binding_evidence" not in read_source
    assert "validate_sidecar_child_binding_evidence_rows" not in read_source


def test_proof_and_observation_shape_fences_reject_hostile_values():
    with pytest.raises(ValueError):
        SidecarChildChainObservation(
            unit_ordinal=0,
            current_status=JobStatus.SCHEDULED,
            attempt_count=0,
            lease_owner=None,
            lease_until=None,
            transition_event_count=0,
            event_head_fingerprint="a" * 64,
        )
    with pytest.raises(ValueError):
        SidecarChildChainObservation(
            unit_ordinal=1,
            current_status="scheduled",
            attempt_count=0,
            lease_owner=None,
            lease_until=None,
            transition_event_count=0,
            event_head_fingerprint="a" * 64,
        )
    with pytest.raises(ValueError):
        SidecarChildChainObservation(
            unit_ordinal=1,
            current_status=JobStatus.SCHEDULED,
            attempt_count=0,
            lease_owner="owner-fx",
            lease_until=None,
            transition_event_count=0,
            event_head_fingerprint="a" * 64,
        )
    # The event-head observation is exactly one lowercase SHA-256 hex
    # digest, never free text, an uppercase spelling, or a wrong length.
    for drift in ("not-a-digest", "A" * 64, "a" * 63):
        with pytest.raises(ValueError):
            SidecarChildChainObservation(
                unit_ordinal=1,
                current_status=JobStatus.SCHEDULED,
                attempt_count=0,
                lease_owner=None,
                lease_until=None,
                transition_event_count=0,
                event_head_fingerprint=drift,
            )
    with pytest.raises(ValueError):
        SidecarChildChainSourceProof(
            occurrence_id="",
            batch_unit_count=1,
            children=(
                SidecarChildChainObservation(
                    unit_ordinal=2,
                    current_status=JobStatus.SCHEDULED,
                    attempt_count=0,
                    lease_owner=None,
                    lease_until=None,
                    transition_event_count=0,
                    event_head_fingerprint="a" * 64,
                ),
            ),
        )


def test_the_child_scene_fence_rejects_foreign_identities(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fence.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        with pytest.raises(ValueError):
            SidecarChildChainDurableChildScene(
                child_job_id="job-fx-other",
                current_projection=initial,
                transition_events=(),
            )
        with pytest.raises(ValueError):
            SidecarChildChainDurableChildScene(
                child_job_id=seeded[0]["child_job_id"],
                current_projection="not-a-job",
                transition_events=(),
            )
