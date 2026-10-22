"""Hermetic V3-04V3d3c4a unified parent, binding, and child structural
read proof tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the two new read-only seams
of this slice: the repository's one bounded durable unified scene read
— one plain SQLite ``BEGIN`` read transaction through ``COMMIT`` over
the occurrence registration, the current parent ``jobs`` projection,
the complete bounded parent ``job_transition_events`` ledger, the
complete bounded sidecar checkpoint ledger, the complete
occurrence-scoped child-binding batch (after the bounded scalar
preflight of each row's ordinal and four payload-BLOB lengths — at
most 65 rows, each BLOB at most 1 MiB, all lengths together at most
16 MiB aggregate), every referenced current child ``jobs`` projection,
and every referenced child's complete bounded transition-event ledger
within the frozen total budget, every value strictly decoded and
validated through the existing predecessor decoders and pure chain
validators — and the small application composition that validates the
genuine c4c2 source first through the unchanged c4d1/c4c2 handoff,
performs exactly one repository read by the derived occurrence id,
and proves the immutable parent identity and registration fingerprint,
the complete carried sequence-1/2/3 lineage with recorded predecessor
metadata, the persisted sequence-4 row down to recorded metadata, the
complete binding batch through the unchanged d3b structural validator,
and each child ledger's anchor at its binding-encoded exact initial
SCHEDULED snapshot with head-equals-projection agreement, reusing the
existing c2/c3 pure checks rather than duplicating a weaker codec. The
genuine predecessor scenes (original and reconciled accepted proofs)
are minted by the unchanged predecessor chain, loaded file-direct from
the focused d3b suite (which itself loads the c4c2/c4c1/c4b3b/c4b2/
c4b1 suites); adversarial child rows and events are hypothetical
test-only raw SQL fixtures seeded directly in the isolated store —
never a production writer, never a dispatched child.

The mandatory acceptance matrix is covered end to end: the genuine
multi-unit, single-unit, original, and reconciled sources at head
exactly four and under complete valid advanced heads 5–8, the latter
reported distinctly as the historical mode; the exact initial
SCHEDULED zero-event state; valid later claim/start/complete child
transition states and reclaimed/terminal/completed parent states
reported as bounded observations only — never child success,
schedulability, output validity, policy authorization, a parent finish
or a run GREEN decision; a concurrent WAL writer committing between
the reader's occurrence read and its later scoped reads inside one
invocation, with the completed view proven coherent and the next read
seeing the advanced truth; source drift (proving one scene's bindings
with another scene's genuine completion), recorded-metadata and
carried-predecessor drift, a forged sequence-4 row, a short checkpoint
prefix beside zero bindings, missing/duplicate/gapped/reordered
checkpoint rows, missing/duplicate/gapped/conflicting parent events,
projection drift, registration drift, a foreign or non-sidecar parent,
initial-snapshot drift (a ledger anchored at a different
initially-reachable snapshot, an empty ledger beside a drifted
projection, a reforged event fingerprint, a kernel-false or
noncanonical payload, a gapped, duplicated, foreign, or over-budget
event ledger, head drift, cross-wired child identities, a partial
batch, an oversized batch, per-BLOB payload, or aggregate length
budget, a damaged precheck length, missing child-job or checkpoint
foreign-key targets, and occurrence identity drift) all failing closed
as typed fixed-text corruption — every over-budget history as the
typed no-proof unsupported-history outcome, never a truncated proof;
malformed arguments and unregistered occurrences as the typed
rejection; zero present binding rows over a successfully read
registered occurrence as the one ``None`` absence; read/begin/commit/
rollback uncertainty as the one dedicated typed read-unavailable
error — raised outside every except handler so no hostile SQLite text
survives a cause, context, or traceback, and a rollback failure after
an already-classified corruption never leaking the prior category —
with classification by SQL-call-site origin, never by exception text:
every failure the connection raises at begin, any scoped execute or
fetch, or commit — hostile typed persistence errors and known-text
spoofs of the repository's own fixed corruption texts raised from the
first SELECT or from COMMIT included — every hostile fetched row
object whose post-fetch field access raises typed hostile text inside
the binding materialization or the scalar length preflight, every
hostile scalar whose comparison dunders raise inside a drift
comparison, and every hostile non-SQLite rollback failure normalize
to the one fresh fixed-text unavailable outcome, while a finite
over-limit cursor iterable — binding-length or checkpoint-scoped — is
consumed exactly up to the documented row budget, the final row
itself being the overflow probe, and rejects as the repository-owned
oversized corruption, and the repository's own validation categories
surface only as fresh error objects of their own categories;
hostile ports and hostile scenes normalizing to fresh fixed value-free
errors of the exact categories — including constructed persistence
errors of the three read categories, an unexpected persistence
subclass, a callable raising hostile text, a scene whose attribute
access raises typed or generic hostile errors, an equal-content scalar
impostor — nested parent or child identity, input-ref, command-key,
record-column, and UTC-instant scalars alike — inside a parent
projection, a child projection, an event's prior or result snapshot,
an event command, an event record column, or a recorded result, a
reforged record digest, an empty parent ledger under a running
projection, and scrambled children — with distinct messages kept only
through the exact closed fixed-text whitelist; the genuine source
validated before the port is touched at all; and the existing
d3c1/d3c2/d3c3 read transactions never joined or claimed atomic by
this API — the composition imports none of the sibling read seams,
performs exactly one port read, and a duck port whose sibling methods
raise is never touched. Closed guards prove the repository's public
surface is exactly one read method, the new modules import only their
allowed dependencies, no production module imports either new module,
the store factory and private capability fail closed, and no writer,
registration, replay, or authority surface is added. No provider,
network, process, credential, V2, or ``data/`` surface is ever
touched.
"""

import ast
import copy
import dataclasses
import hashlib
import importlib.util
import sqlite3
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.application.sidecar_unified_structural_proof as composition_module
import trader.persistence.sidecar_unified_scene_read as read_module
from trader.application import (
    SidecarChildChainObservation,
    SidecarUnifiedStructuralSourceProof,
    prove_sidecar_unified_structural_view,
)
from trader.application.sidecar_child_binding_evidence import (
    _decode_canonical_object,
    _decode_snapshot_object,
)
from trader.application.sidecar_parent_sequence4_proof import (
    SidecarParentSequence4SourceMode,
)
from trader.jobs import (
    DomainJob,
    JobStatus,
    JobTransition,
    JobTransitionKind,
    apply_job_transition,
)
from trader.persistence import (
    SIDECAR_UNIFIED_EVENT_PROOF_BUDGET,
    SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET,
    CandidateStore,
    PersistenceError,
    SidecarUnifiedDurableChildScene,
    SidecarUnifiedDurableScene,
    SidecarUnifiedReadCorruption,
    SidecarUnifiedReadRejection,
    SidecarUnifiedReadUnavailable,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    encode_event_payloads,
    job_transition_semantic_fingerprint,
)
from trader.persistence.job_repository import decode_job_snapshot
from trader.persistence.serialization import format_utc, parse_exact_utc
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
)
from trader.persistence.sidecar_unified_scene_read import (
    _UNIFIED_SCENE_READ_REPOSITORY_CAPABILITY,
    SidecarUnifiedSceneReadRepository,
)

# The focused d3b suite is the single source of the genuine completion
# scene harness (which itself loads the c4c2/c4c1/c4b3b/c4b2/c4b1
# suites); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying its scaffolding.
_SPEC = importlib.util.spec_from_file_location(
    "focused_d3b_unified_structural_scene",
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
OWNER_B = c4b1.OWNER_B
LEASE_UNTIL = c4c2.LEASE_UNTIL
DEADLINE = c4c2.DEADLINE
HOSTILE_TEXT = "HOSTILE-sentinel-VALUE-qqq"
HOSTILE_SQL_TEXT = "HOSTILE-sqlite-SENTINEL-text"
SCENE_REPR = "<durable unified structural read scene>"
CHILD_SCENE_REPR = "<durable unified structural child read scene>"
PROOF_REPR = "<sidecar unified structural source proof>"
OBSERVATION_REPR = "<sidecar child-chain observation>"
CURRENT = SidecarParentSequence4SourceMode.CURRENT_HEAD_SEQUENCE_4
HISTORICAL = SidecarParentSequence4SourceMode.HISTORICAL_SEQUENCE_4
NOW = datetime(2026, 10, 15, 9, 0, tzinfo=UTC)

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

_VALUE_FREE_GUARD_TOKENS = ("job-dr-1", "occ-dr-1", "worker-a", "drscp_")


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


def _reader(store: CandidateStore) -> SidecarUnifiedSceneReadRepository:
    return store.unified_scene_read_repository()


def _prove(reader, completion) -> SidecarUnifiedStructuralSourceProof | None:
    return prove_sidecar_unified_structural_view(reader, completion)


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


def _extend_chain(repository, through: int):
    """Append foreign fixture rows from sequence 5 through ``through``."""

    for sequence in range(5, through + 1):
        c4c2._foreign_row(repository, sequence)


class _CountingPort:
    """Test-only counting port over the real read repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls: list[str] = []

    def read_durable_unified_scene(self, occurrence_id: str):
        self.calls.append(occurrence_id)
        return self._repository.read_durable_unified_scene(occurrence_id)


class _ZeroCallPort:
    """A port whose read must never be reached."""

    def __init__(self) -> None:
        self.calls = 0

    def read_durable_unified_scene(self, occurrence_id: str):
        self.calls += 1
        raise AssertionError("the read must never be reached")


class _ServingPort:
    """A port whose read serves one fixed scene value."""

    def __init__(self, value) -> None:
        self._value = value
        self.calls = 0

    def read_durable_unified_scene(self, occurrence_id: str):
        self.calls += 1
        return self._value


class _SiblingRefusingPort:
    """A duck port whose d3c1/d3c2/d3c3 methods must never be reached."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.sibling_calls = 0
        self.calls: list[str] = []

    def read_structural_child_job_binding_rows(self, occurrence_id: str):
        self.sibling_calls += 1
        raise AssertionError("the d3c1 seam must never be joined here")

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.sibling_calls += 1
        raise AssertionError("the d3c2 seam must never be joined here")

    def read_durable_child_chain_scene(self, occurrence_id: str):
        self.sibling_calls += 1
        raise AssertionError("the d3c3 seam must never be joined here")

    def read_durable_unified_scene(self, occurrence_id: str):
        self.calls.append(occurrence_id)
        return self._repository.read_durable_unified_scene(occurrence_id)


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
    """A cursor yielding doctored bounded-precheck rows."""

    def __init__(self, rows) -> None:
        self._rows = rows

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _DoctoredLengthConn:
    """Test-only connection doctoring the bounded length precheck."""

    def __init__(self, conn, rows) -> None:
        self._conn = conn
        self._rows = rows

    def execute(self, sql, *args):
        if "length(source_payload)" in sql:
            return _DoctoredLengthCursor(self._rows)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _HostileGetAttrPort:
    """A port whose attribute access raises hostile text."""

    def __getattribute__(self, name):
        raise RuntimeError(HOSTILE_TEXT)


def _hostile_typed_scene(text: str):
    """A scene value whose attribute access raises typed hostile text."""

    class _Scene:
        def __getattribute__(self, name):
            raise SidecarUnifiedReadCorruption(text)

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

#: A relaxed rebuild of the checkpoint ledger for out-of-contract row
#: counts: identical 15 columns, but none of the CHECK/unique/foreign-
#: key fences the genuine generation enforces.
_RELAXED_CHECKPOINT_DDL = f"""
CREATE TABLE {CHECKPOINT_TABLE} (
  checkpoint_id TEXT NOT NULL PRIMARY KEY,
  occurrence_id TEXT NOT NULL,
  checkpoint_schema_version INTEGER NOT NULL,
  sequence INTEGER NOT NULL,
  phase TEXT NOT NULL,
  kind TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  semantic_fingerprint TEXT NOT NULL,
  authorized_attempt_count INTEGER NOT NULL,
  occurred_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  predecessor_checkpoint_id TEXT,
  predecessor_fingerprint TEXT,
  evidence_json TEXT NOT NULL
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


def _relax_checkpoint_table(store: CandidateStore) -> None:
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(f"DROP TABLE {CHECKPOINT_TABLE}")
    store.conn.execute(_RELAXED_CHECKPOINT_DDL)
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


def _reload_genuine_event_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                f"SELECT id, schema_version, job_id, sequence, "
                "idempotency_key, fingerprint, prior_job_json, "
                "command_json, result_json, prior_status, result_status, "
                f"prior_attempt_count, result_attempt_count, recorded_at "
                f"FROM {EVENTS_TABLE} WHERE job_id = 'job-dr-1' "
                "ORDER BY sequence"
            )
        ]
    finally:
        conn.close()


def _reload_genuine_checkpoint_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                f"SELECT checkpoint_id, occurrence_id, "
                "checkpoint_schema_version, sequence, phase, kind, "
                "idempotency_key, operation_key, semantic_fingerprint, "
                "authorized_attempt_count, occurred_at, recorded_at, "
                "predecessor_checkpoint_id, predecessor_fingerprint, "
                f"evidence_json FROM {CHECKPOINT_TABLE} "
                "WHERE occurrence_id = 'occ-dr-1' ORDER BY sequence"
            )
        ]
    finally:
        conn.close()


def _reinsert_checkpoint_rows(store: CandidateStore, rows) -> None:
    for values in rows:
        store.conn.execute(
            f"INSERT INTO {CHECKPOINT_TABLE} (checkpoint_id, occurrence_id, "
            "checkpoint_schema_version, sequence, phase, kind, "
            "idempotency_key, operation_key, semantic_fingerprint, "
            "authorized_attempt_count, occurred_at, recorded_at, "
            "predecessor_checkpoint_id, predecessor_fingerprint, "
            "evidence_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?)",
            values,
        )


def _drift_recorded_at(store: CandidateStore, sequence: int) -> None:
    """Move one persisted row's recorded time to another canonical value."""

    row = store.conn.execute(
        f"SELECT recorded_at FROM {CHECKPOINT_TABLE} "
        "WHERE occurrence_id = 'occ-dr-1' AND sequence = ?",
        (sequence,),
    ).fetchone()
    assert row is not None
    drifted = format_utc(
        parse_exact_utc("recorded_at", row["recorded_at"]) + timedelta(seconds=1)
    )
    assert drifted != row["recorded_at"]
    store.conn.execute(
        f"UPDATE {CHECKPOINT_TABLE} SET recorded_at = ? "
        "WHERE occurrence_id = 'occ-dr-1' AND sequence = ?",
        (drifted, sequence),
    )


# -- 1. exact proofs ---------------------------------------------------------------


def test_the_durable_unified_scene_decodes_every_truth(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scene.db") as scene:
        completion, _ = _committed(scene)
        specs, seeded = _seed_genuine_batch(scene, completion)
        durable = _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        assert type(durable) is SidecarUnifiedDurableScene
        assert durable.occurrence_id == "occ-dr-1"
        assert durable.parent_job.identity == specs[0].parent_job_identity
        assert durable.parent_job.status is JobStatus.RUNNING
        assert durable.parent_job_fingerprint == specs[0].parent_job_fingerprint
        assert [record.sequence for record in durable.checkpoints] == [1, 2, 3, 4]
        assert durable.checkpoints[3] == specs[0].checkpoint
        assert [record.sequence for record in durable.parent_transition_events] == [
            1,
            2,
        ]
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
def test_head_four_proves_with_parent_and_child_observations(tmp_path):
    path = tmp_path / "head4.db"
    with c4b1._attempt_scene(tmp_path, "head4.db") as scene:
        completion, _ = _committed(scene)
        specs, _ = _seed_genuine_batch(scene, completion)
        before = _counts(path)
        port = _CountingPort(_reader(scene.store))
        proof = prove_sidecar_unified_structural_view(port, completion)
        assert port.calls == ["occ-dr-1"]
        assert type(proof) is SidecarUnifiedStructuralSourceProof
        assert proof.occurrence_id == "occ-dr-1"
        assert proof.mode is CURRENT
        assert proof.checkpoint_head_sequence == 4
        assert proof.batch_unit_count == len(specs) == 4
        assert proof.parent_status is JobStatus.RUNNING
        assert proof.parent_attempt_count == 1
        assert proof.parent_lease_owner == OWNER_A[0]
        assert proof.parent_lease_until == LEASE_UNTIL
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


@pytest.mark.parametrize("head", [5, 6, 8])
def test_a_complete_valid_advanced_head_classifies_the_slot_historical(tmp_path, head):
    with c4b1._attempt_scene(tmp_path, f"head{head}.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        _extend_chain(scene.repository, head)
        proof = _prove(_reader(scene.store), completion)
        assert proof is not None
        assert proof.mode is HISTORICAL
        assert proof.checkpoint_head_sequence == head
        assert proof.batch_unit_count == 4
        # The children stay proven under the advanced parent head.
        assert [observation.unit_ordinal for observation in proof.children] == [
            1,
            2,
            3,
            4,
        ]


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
        assert proof.mode is CURRENT
        assert proof.batch_unit_count == 4


def test_valid_later_child_states_stay_observations_only(tmp_path):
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
        assert observed[1].transition_event_count == 0
        assert observed[2].current_status is JobStatus.CLAIMED
        assert observed[2].attempt_count == 1
        assert observed[2].lease_owner == OWNER_A[0]
        assert observed[2].lease_until is not None
        assert observed[2].transition_event_count == 1
        assert observed[3].current_status is JobStatus.RUNNING
        assert observed[3].transition_event_count == 2
        assert observed[4].current_status is JobStatus.COMPLETED
        assert observed[4].lease_owner is None
        assert observed[4].lease_until is None
        assert observed[4].transition_event_count == 3
        # Pure read: no durable table changed, and the observed states
        # are plain observations — the proof type carries no success,
        # schedulability, output-validity, or authorization surface.
        assert _counts(path) == before
        assert not hasattr(proof, "green")
        assert not hasattr(proof, "schedulable")
        assert not hasattr(proof, "authorized")


def test_an_absent_binding_set_over_a_registered_occurrence_is_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent.db") as scene:
        completion, _ = _committed(scene)
        port = _CountingPort(_reader(scene.store))
        assert _prove(port, completion) is None
        assert port.calls == ["occ-dr-1"]
        # The repository itself distinguishes absence only after the
        # successful registered read and the complete valid parent
        # scene.
        assert _reader(scene.store).read_durable_unified_scene("occ-dr-1") is None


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
            observed = reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        # The rival really committed between the occurrence read and
        # the later scoped reads, and the reader's one transaction
        # still observed the earlier coherent zero-event snapshot —
        # parent, checkpoints, batch, and children together.
        assert fired == [True]
        assert observed.children[0].transition_events == ()
        assert observed.children[0].current_projection == rival_initial
        in_view = prove_sidecar_unified_structural_view(
            _ServingPort(observed), completion
        )
        assert in_view is not None
        assert in_view.mode is CURRENT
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
    [None, "", "   ", 123, object(), _StrSub("occ-dr-1")],
)
def test_malformed_occurrence_arguments_reject_before_any_sql(tmp_path, argument):
    with c4b1._attempt_scene(tmp_path, "malformed.db") as scene:
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("BEGIN",))
        try:
            with pytest.raises(SidecarUnifiedReadRejection) as excinfo:
                reader.read_durable_unified_scene(argument)
        finally:
            reader._conn = real_conn
        _clean(excinfo)


@pytest.mark.parametrize(
    "forged",
    [None, object(), "completion", 123, {}],
)
def test_non_genuine_completions_reject_with_zero_port_calls(tmp_path, forged):
    with c4b1._attempt_scene(tmp_path, "forged.db") as scene:
        _committed(scene)
        port = _ZeroCallPort()
        with pytest.raises(SidecarUnifiedReadRejection) as excinfo:
            prove_sidecar_unified_structural_view(port, forged)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)
        assert port.calls == 0


def test_a_genuine_zero_write_disposition_rejects_before_any_port_call(tmp_path):
    with c4b1._attempt_scene(tmp_path, "zero-write.db") as scene:
        inventory = c4c2._mixed_inventory(scene)
        blocked = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert blocked.disposition is c4c2.REJECTED_BLOCKED
        port = _ZeroCallPort()
        with pytest.raises(SidecarUnifiedReadRejection):
            prove_sidecar_unified_structural_view(port, blocked)
        assert port.calls == 0


def test_an_unregistered_occurrence_is_the_typed_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unregistered.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        with pytest.raises(SidecarUnifiedReadRejection) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-fx-absent")
        _clean(excinfo)


# -- 3. present corruption: parent scene --------------------------------------------


def test_a_recorded_metadata_drift_is_a_source_mismatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rec-drift.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        _drift_recorded_at(scene.store, 4)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        assert str(excinfo.value) == composition_module._SOURCE_MISMATCH_TEXT
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_carried_predecessor_recorded_time_drift_is_a_lineage_mismatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "lineage.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        _drift_recorded_at(scene.store, 2)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        assert str(excinfo.value) == composition_module._LINEAGE_MISMATCH_TEXT
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_carried_predecessor_drift_under_an_advanced_head_is_still_a_mismatch(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "lineage-head.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        _extend_chain(scene.repository, 6)
        _drift_recorded_at(scene.store, 3)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        assert str(excinfo.value) == composition_module._LINEAGE_MISMATCH_TEXT
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_forged_sequence4_fingerprint_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forged-cp.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET source_checkpoint_fingerprint = ? "
            "WHERE unit_ordinal = 1",
            ("a" * 64,),
        )
        scene.store.conn.execute(
            f"UPDATE {CHECKPOINT_TABLE} SET semantic_fingerprint = ? "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 4",
            ("a" * 64,),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_valid_prefix_shorter_than_four_is_never_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "short.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_checkpoint_rows(tmp_path / "short.db")
        _relax_checkpoint_table(scene.store)
        # A valid three-cell prefix beside zero binding rows: the
        # unified read view structurally presupposes the sequence-4
        # spawn-completed boundary, so the shorter prefix is present
        # corruption, never the zero-row absence.
        _reinsert_checkpoint_rows(scene.store, rows[:3])
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_the_ninth_checkpoint_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cp-nine.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_checkpoint_rows(tmp_path / "cp-nine.db")
        _relax_checkpoint_table(scene.store)
        _reinsert_checkpoint_rows(scene.store, rows)
        scene.store.conn.execute(
            f"INSERT INTO {CHECKPOINT_TABLE} (checkpoint_id, occurrence_id, "
            "checkpoint_schema_version, sequence, phase, kind, "
            "idempotency_key, operation_key, semantic_fingerprint, "
            "authorized_attempt_count, occurred_at, recorded_at, "
            "predecessor_checkpoint_id, predecessor_fingerprint, "
            "evidence_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?)",
            (
                "fx-cp-9",
                "occ-dr-1",
                1,
                9,
                "spawn",
                "completed",
                "fx-key-9",
                "fx-op",
                "c" * 64,
                1,
                "2026-10-05T10:30:00.000000+00:00",
                "2026-10-05T10:30:01.000000+00:00",
                None,
                None,
                '[{"ref":"evidence://fx","sha256":"' + "a" * 64 + '"}]',
            ),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_skipped_checkpoint_sequence_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cp-gap.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_checkpoint_rows(tmp_path / "cp-gap.db")
        _relax_checkpoint_table(scene.store)
        # Drop sequence 3: the remaining set is not the fixed-order
        # complete chain.
        _reinsert_checkpoint_rows(scene.store, rows[:2] + rows[3:])
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_duplicate_checkpoint_sequence_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cp-dup.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_checkpoint_rows(tmp_path / "cp-dup.db")
        _relax_checkpoint_table(scene.store)
        _reinsert_checkpoint_rows(scene.store, rows)
        doctored = list(rows[1])
        doctored[0] = "fx-cp-dup"
        scene.store.conn.execute(
            f"INSERT INTO {CHECKPOINT_TABLE} (checkpoint_id, occurrence_id, "
            "checkpoint_schema_version, sequence, phase, kind, "
            "idempotency_key, operation_key, semantic_fingerprint, "
            "authorized_attempt_count, occurred_at, recorded_at, "
            "predecessor_checkpoint_id, predecessor_fingerprint, "
            "evidence_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?)",
            tuple(doctored),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_missing_parent_projection_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-parent.db") as scene:
        _committed(scene)
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(f"DELETE FROM {JOBS_TABLE} WHERE job_id = 'job-dr-1'")
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_changed_parent_projection_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "parent-drift.db") as scene:
        _committed(scene)
        # A lease-only change beside the persisted events: the chain
        # head no longer equals the current projection.
        scene.store.conn.execute(
            f"UPDATE {JOBS_TABLE} SET lease_until = ? WHERE job_id = 'job-dr-1'",
            (format_utc(DEADLINE - timedelta(minutes=5)),),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_mutated_immutable_parent_field_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "parent-immutable.db") as scene:
        _committed(scene)
        scene.store.conn.execute(
            f"UPDATE {JOBS_TABLE} SET created_at = ? WHERE job_id = 'job-dr-1'",
            ("2026-10-05T09:00:00.000000+00:00",),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_an_immutable_registration_drift_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reg-drift.db") as scene:
        _committed(scene)
        scene.store.conn.execute(
            f"UPDATE {OCCURRENCE_TABLE} SET parent_job_fingerprint = ? "
            "WHERE occurrence_id = 'occ-dr-1'",
            ("e" * 64,),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_foreign_parent_registration_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign-parent.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        # Point the registration at one of the children: the fingerprint
        # stored for the real parent no longer binds that projection.
        scene.store.conn.execute(
            f"UPDATE {OCCURRENCE_TABLE} SET parent_job_id = ? "
            "WHERE occurrence_id = 'occ-dr-1'",
            (seeded[0]["child_job_id"],),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_non_sidecar_parent_scene_is_present_corruption_not_unavailable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "non-sidecar.db") as scene:
        _committed(scene)
        # Swap the parent projection to an internally valid non-sidecar
        # scheduled job under a matching recomputed registration
        # fingerprint, with the event ledger emptied to match: the
        # scene contract's parent-contract failure is present
        # corruption, never an uncertain read outcome.
        _relax_events_table(scene.store)
        scene.store.conn.execute(
            f"UPDATE {JOBS_TABLE} SET job_type = 't2.research', "
            "subject_type = 'system', subject_id = 'sys-fx', status = "
            "'scheduled', attempt_count = 0, lease_owner = NULL, "
            "claim_token = NULL, lease_until = NULL, started_at = NULL, "
            "completed_at = NULL, output_ref = NULL, error_class = NULL "
            "WHERE job_id = 'job-dr-1'"
        )
        swapped = scene.store.conn.execute(
            f"SELECT * FROM {JOBS_TABLE} WHERE job_id = 'job-dr-1'"
        ).fetchone()
        swapped_fingerprint = daily_review_sidecar_parent_fingerprint(
            decode_job_snapshot(swapped)
        )
        scene.store.conn.execute(
            f"UPDATE {OCCURRENCE_TABLE} SET parent_job_fingerprint = ? "
            "WHERE occurrence_id = 'occ-dr-1'",
            (swapped_fingerprint,),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)
        assert str(excinfo.value) != read_module._READ_UNAVAILABLE_TEXT


def test_a_missing_parent_event_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "ev-missing.db") as scene:
        _committed(scene)
        scene.store.conn.execute(
            f"DELETE FROM {EVENTS_TABLE} WHERE job_id = 'job-dr-1' AND sequence = 2"
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_gapped_parent_event_chain_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "ev-gap.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_event_rows(tmp_path / "ev-gap.db")
        _relax_events_table(scene.store)
        # Drop the anchored first event, keeping the second: the
        # remaining chain is not the exact per-job sequence 1..n.
        for values in rows[1:]:
            scene.store.conn.execute(_EVENT_INSERT_SQL, values[1:])
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_a_conflicting_parent_event_column_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "ev-conflict.db") as scene:
        _committed(scene)
        scene.store.conn.execute(
            f"UPDATE {EVENTS_TABLE} SET result_status = 'completed' "
            "WHERE job_id = 'job-dr-1' AND sequence = 1"
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


def test_an_oversized_parent_event_ledger_is_the_no_proof_outcome(tmp_path):
    with c4b1._attempt_scene(tmp_path, "ev-budget.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        # Replace the parent's genuine events with an over-budget
        # dummy ledger: the bounded read rejects before decoding.
        scene.store.conn.execute(
            f"DELETE FROM {EVENTS_TABLE} WHERE job_id = 'job-dr-1'"
        )
        _insert_dummy_events(
            scene.store, SIDECAR_UNIFIED_EVENT_PROOF_BUDGET + 1, "job-dr-1"
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo)


def test_a_reclaimed_parent_is_proven_state_not_ownership(tmp_path):
    path = tmp_path / "reclaim.db"
    with c4b1._attempt_scene(tmp_path, "reclaim.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        c4c2._reclaim_to(
            scene.store,
            OWNER_B,
            suffix="1",
            at=LEASE_UNTIL,
            lease_until=DEADLINE - timedelta(minutes=30),
        )
        before = _counts(path)
        proof = _prove(_reader(scene.store), completion)
        assert proof is not None
        assert proof.mode is CURRENT
        assert proof.parent_status is JobStatus.RUNNING
        assert proof.parent_attempt_count == 2
        assert proof.parent_lease_owner == OWNER_B[0]
        assert proof.parent_lease_until == DEADLINE - timedelta(minutes=30)
        assert _counts(path) == before


def test_a_terminal_parent_keeps_the_genuine_immutable_source(tmp_path):
    path = tmp_path / "terminal.db"
    with c4b1._attempt_scene(tmp_path, "terminal.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        c4c2._fail(scene.store)
        before = _counts(path)
        proof = _prove(_reader(scene.store), completion)
        assert proof is not None
        assert proof.mode is CURRENT
        assert proof.parent_status is JobStatus.FAILED
        assert proof.parent_lease_owner is None
        assert proof.parent_lease_until is None
        assert _counts(path) == before


def test_a_completed_parent_keeps_the_genuine_immutable_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "parent-complete.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        c4c2._complete(scene.store)
        proof = _prove(_reader(scene.store), completion)
        assert proof is not None
        assert proof.mode is CURRENT
        assert proof.parent_status is JobStatus.COMPLETED


# -- 4. present corruption: binding batch shape and resource ceilings ----------------


def test_a_partial_batch_is_corruption_never_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "partial.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(f"DELETE FROM {BINDING_TABLE} WHERE unit_ordinal = 3")
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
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
            with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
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
        reader._conn = _DoctoredLengthConn(real_conn, [doctored_row])
        try:
            with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_an_over_aggregate_payload_length_budget_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "aggregate.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        # Seventeen rows whose four payload lengths are each exactly
        # the per-BLOB bound: every single length passes, only the
        # 16 MiB aggregate ceiling rejects, before any payload byte is
        # materialized.
        per_blob = read_module._MAX_PAYLOAD_BYTES
        doctored = [
            (ordinal, per_blob, per_blob, per_blob, per_blob)
            for ordinal in range(1, 18)
        ]
        real_conn = reader._conn
        reader._conn = _DoctoredLengthConn(real_conn, doctored)
        try:
            with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert read_module._MAX_AGGREGATE_PAYLOAD_BYTES == 16 * per_blob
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            reader.read_durable_unified_scene("occ-dr-1")
        _clean(excinfo)


# -- 5. present corruption: child ledgers -------------------------------------------


def test_a_gapped_child_sequence_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_duplicated_child_sequence_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_reforged_child_event_fingerprint_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fingerprint.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene.store.conn.execute(
            f"UPDATE {EVENTS_TABLE} SET fingerprint = ? "
            "WHERE job_id = ? AND sequence = 1",
            ("a" * 64, seeded[0]["child_job_id"]),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_noncanonical_child_event_payload_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_child_typed_column_kernel_mismatch_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "column.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _advance_child(scene.store.conn, seeded[0], "claimed")
        scene.store.conn.execute(
            f"UPDATE {EVENTS_TABLE} SET result_status = 'scheduled' "
            "WHERE job_id = ? AND sequence = 1",
            (seeded[0]["child_job_id"],),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_foreign_child_event_identity_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_child_projection_head_drift_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        _advance_child(scene.store.conn, seeded[0], "claimed")
        # Rewind the projection to the initial snapshot beside the
        # persisted claim: the head no longer equals the projection.
        _update_projection(scene.store.conn, initial)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_an_empty_child_ledger_beside_a_drifted_projection_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "empty-drift.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        drifted = dataclasses.replace(
            initial, created_at=initial.created_at + timedelta(seconds=1)
        )
        _update_projection(scene.store.conn, drifted)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_child_ledger_anchored_at_a_different_snapshot_is_corruption(tmp_path):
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
        durable = _reader(scene.store).read_durable_unified_scene("occ-dr-1")
        assert len(durable.children[0].transition_events) == 1
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


@pytest.mark.parametrize("extra", [1, 5])
def test_an_over_budget_child_ledger_is_the_no_proof_outcome(tmp_path, extra):
    with c4b1._attempt_scene(tmp_path, f"budget-{extra}.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        _insert_dummy_events(
            scene.store,
            SIDECAR_UNIFIED_EVENT_PROOF_BUDGET + extra,
            seeded[0]["child_job_id"],
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


# -- 6. hostile ports and scenes -----------------------------------------------------


def test_a_port_without_the_read_method_is_the_typed_argument_error(tmp_path):
    with c4b1._attempt_scene(tmp_path, "port-shape.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(TypeError) as excinfo:
            prove_sidecar_unified_structural_view(object(), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)
        hostile = _HostileGetAttrPort()
        with pytest.raises(TypeError) as excinfo:
            prove_sidecar_unified_structural_view(hostile, completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


@pytest.mark.parametrize(
    "raised",
    [
        RuntimeError(HOSTILE_TEXT),
        PersistenceError(HOSTILE_TEXT),
        SidecarUnifiedReadUnavailable(HOSTILE_TEXT),
        SidecarUnifiedReadCorruption(HOSTILE_TEXT),
        SidecarUnifiedReadRejection(HOSTILE_TEXT),
        ValueError(HOSTILE_TEXT),
    ],
)
def test_port_read_failures_normalize_to_fresh_fixed_categories(tmp_path, raised):
    class _RaisingPort:
        def read_durable_unified_scene(self, occurrence_id: str):
            raise raised

    with c4b1._attempt_scene(tmp_path, "port-raise.db") as scene:
        completion, _ = _committed(scene)
        port = _RaisingPort()
        if isinstance(raised, SidecarUnifiedReadRejection):
            with pytest.raises(SidecarUnifiedReadRejection) as excinfo:
                prove_sidecar_unified_structural_view(port, completion)
        elif isinstance(raised, SidecarUnifiedReadCorruption):
            with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
                prove_sidecar_unified_structural_view(port, completion)
        else:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                prove_sidecar_unified_structural_view(port, completion)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        assert HOSTILE_TEXT not in str(excinfo.value)
        assert excinfo.value is not raised


def _valid_scene(scene, completion) -> SidecarUnifiedDurableScene:
    durable = _reader(scene.store).read_durable_unified_scene("occ-dr-1")
    assert durable is not None
    return durable


def _unfenced_scene(**fields) -> SidecarUnifiedDurableScene:
    """One scene value assembled without its constructor fence.

    Hostile-port probes need shape-invalid scene values the frozen
    constructor would refuse; the composition's own fence rerun is the
    boundary under test, so the fixture bypasses construction only.
    """

    scene = object.__new__(SidecarUnifiedDurableScene)
    for name in (
        "occurrence_id",
        "parent_job",
        "parent_job_fingerprint",
        "registered_at",
        "parent_transition_events",
        "checkpoints",
        "binding_rows",
        "children",
    ):
        object.__setattr__(scene, name, fields[name])
    return scene


def test_a_scrambled_children_tuple_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scramble.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        # The frozen constructor fence refuses the scrambled tuple, so
        # the hostile value is assembled unfenced: the composition's
        # own fence rerun is the boundary under test.
        scrambled = _unfenced_scene(
            occurrence_id=scene_value.occurrence_id,
            parent_job=scene_value.parent_job,
            parent_job_fingerprint=scene_value.parent_job_fingerprint,
            registered_at=scene_value.registered_at,
            parent_transition_events=scene_value.parent_transition_events,
            checkpoints=scene_value.checkpoints,
            binding_rows=scene_value.binding_rows,
            children=(
                scene_value.children[1],
                scene_value.children[0],
                scene_value.children[2],
                scene_value.children[3],
            ),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(scrambled), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_reforged_served_child_event_fingerprint_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_an_empty_served_parent_ledger_under_a_running_parent_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "served-parent-empty.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        served = dataclasses.replace(scene_value, parent_transition_events=())
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_served_short_prefix_scene_keeps_its_distinct_text(tmp_path):
    with c4b1._attempt_scene(tmp_path, "served-short.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        served = dataclasses.replace(
            scene_value, checkpoints=scene_value.checkpoints[:3]
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        assert str(excinfo.value) == composition_module._SHORT_PREFIX_TEXT
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_projection_scalar_impostor_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_prior_snapshot_scalar_impostor_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_command_key_impostor_is_corruption(tmp_path):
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
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_parent_subject_impostor_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "impostor-parent.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        parent = scene_value.parent_job
        impostor_parent = dataclasses.replace(
            parent,
            identity=dataclasses.replace(
                parent.identity, subject_id=_StrSub(parent.identity.subject_id)
            ),
        )
        served = dataclasses.replace(scene_value, parent_job=impostor_parent)
        assert impostor_parent == parent
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_served_batch_that_fails_d3b_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "served-d3b.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        rows = [dict(row) for row in scene_value.binding_rows]
        rows[0]["spec_fingerprint"] = "a" * 64
        served = dataclasses.replace(scene_value, binding_rows=tuple(rows))
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        assert str(excinfo.value) == composition_module._BATCH_MISMATCH_TEXT
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_hostile_scene_attribute_never_leaks_its_text(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-scene.db") as scene:
        completion, _ = _committed(scene)
        hostile = _hostile_typed_scene(HOSTILE_TEXT)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(hostile), completion)
        _clean(excinfo)

        class _GenericHostileScene:
            def __getattribute__(self, name):
                raise RuntimeError(HOSTILE_TEXT)

        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(
                _ServingPort(_GenericHostileScene()), completion
            )
        _clean(excinfo)


def test_a_hostile_scene_attribute_raising_whitelisted_text_keeps_it(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-known.db") as scene:
        completion, _ = _committed(scene)
        hostile = _hostile_typed_scene(composition_module._SOURCE_MISMATCH_TEXT)
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(hostile), completion)
        assert str(excinfo.value) == composition_module._SOURCE_MISMATCH_TEXT
        _clean(excinfo)


def test_a_malformed_scene_shape_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "shape.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        served = _unfenced_scene(
            occurrence_id=scene_value.occurrence_id,
            parent_job=scene_value.parent_job,
            parent_job_fingerprint=scene_value.parent_job_fingerprint,
            registered_at=scene_value.registered_at,
            parent_transition_events=scene_value.parent_transition_events,
            checkpoints=scene_value.checkpoints,
            binding_rows=scene_value.binding_rows,
            children=(),
        )
        with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
            prove_sidecar_unified_structural_view(_ServingPort(served), completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


# -- 7. read-unavailable and rollback uncertainty ------------------------------------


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
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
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
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


class _TypedSqlErrorConn:
    """A connection raising one hostile typed error from scoped SQL."""

    def __init__(self, conn, error, marker: str) -> None:
        self._conn = conn
        self._error = error
        self._marker = marker
        self.raised = 0

    def execute(self, sql, *args):
        if self._marker in sql:
            self.raised += 1
            raise self._error
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _HostileRollbackConn:
    """A connection whose ROLLBACK raises hostile non-SQLite text."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql, *args):
        if sql.strip().upper().startswith("ROLLBACK"):
            raise RuntimeError(HOSTILE_TEXT)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _NoRowCursor:
    """A cursor over zero rows for absence-injecting connections."""

    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _EvilRow:
    """A fetched row whose field access raises typed hostile text."""

    def __getitem__(self, key):
        raise SidecarUnifiedReadCorruption(HOSTILE_TEXT)


class _EvilScalar:
    """A fetched scalar whose comparison dunders raise typed text."""

    def __ne__(self, other):
        raise SidecarUnifiedReadCorruption(HOSTILE_TEXT)

    def __eq__(self, other):
        raise SidecarUnifiedReadCorruption(HOSTILE_TEXT)


class _EvilScalarRow:
    """A fetched row whose every cell is a hostile scalar object."""

    def __getitem__(self, key):
        return _EvilScalar()


class _EvilRowsCursor:
    """A cursor whose fetched rows are hostile row objects."""

    def __init__(self, row_factory=None) -> None:
        self._row_factory = row_factory

    def fetchone(self):
        return self._row_factory() if self._row_factory else _EvilRow()

    def fetchall(self):
        return [self.fetchone()]


class _EvilRowsConn:
    """A connection serving hostile row objects for one scoped query."""

    def __init__(self, conn, marker: str, row_factory=None) -> None:
        self._conn = conn
        self._marker = marker
        self._row_factory = row_factory
        self.served = False

    def execute(self, sql, *args):
        if self._marker in sql:
            self.served = True
            return _EvilRowsCursor(self._row_factory)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _FiniteOverLimitRows:
    """A finite hostile iterable far beyond the documented row budget."""

    TOTAL = 10_000

    def __init__(self) -> None:
        self.yielded = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self.yielded >= self.TOTAL:
            raise StopIteration
        self.yielded += 1
        return (self.yielded, 16, 16, 16, 16)


class _FiniteOverLimitCursor:
    """A cursor whose fetchall returns the over-limit hostile iterable."""

    def __init__(self) -> None:
        self.rows = _FiniteOverLimitRows()

    def fetchone(self):
        return next(self.rows)

    def fetchall(self):
        return self.rows


class _FiniteOverLimitConn:
    """A connection serving the over-limit iterable for one query."""

    def __init__(self, conn, marker: str) -> None:
        self._conn = conn
        self._marker = marker
        self.cursor: _FiniteOverLimitCursor | None = None

    def execute(self, sql, *args):
        if self._marker in sql:
            self.cursor = _FiniteOverLimitCursor()
            return self.cursor
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


@pytest.mark.parametrize(
    "hostile_error",
    [
        SidecarUnifiedReadCorruption(HOSTILE_SQL_TEXT),
        SidecarUnifiedReadRejection(HOSTILE_SQL_TEXT),
        PersistenceError(HOSTILE_SQL_TEXT),
        RuntimeError(HOSTILE_SQL_TEXT),
        sqlite3.OperationalError(HOSTILE_SQL_TEXT),
    ],
)
def test_hostile_typed_sql_errors_are_the_fixed_unavailable(tmp_path, hostile_error):
    # The reproduced Codex R1 probe (1): after a genuine complete
    # scene, a connection that raises a typed persistence error over
    # hostile value-bearing text from the first scoped SELECT must
    # never leak its text or category through the repository's typed
    # branches — a SQL/read failure is always the one fresh fixed-text
    # unavailable outcome, and the caught object never propagates.
    with c4b1._attempt_scene(tmp_path, "hostile-sql.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _TypedSqlErrorConn(
            real_conn,
            hostile_error,
            "FROM daily_review_sidecar_occurrences",
        )
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value is not hostile_error
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_known_text_spoof_from_the_first_sql_read_is_the_fixed_unavailable(tmp_path):
    # The reproduced Codex R2 probe: a connection raising
    # SidecarUnifiedReadCorruption over the repository's own
    # _OVERSIZED_BATCH_TEXT from the FIRST scoped SELECT — before any
    # binding query ran — must never classify as corruption. Origin,
    # never text, decides the category, so the SQL-origin fence maps
    # the spoof to the one fresh fixed-text unavailable outcome and
    # the caught object never propagates.
    with c4b1._attempt_scene(tmp_path, "spoof-known-sql.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        injected = SidecarUnifiedReadCorruption(read_module._OVERSIZED_BATCH_TEXT)
        reader._conn = _TypedSqlErrorConn(
            real_conn,
            injected,
            "FROM daily_review_sidecar_occurrences",
        )
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value is not injected
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo, read_module._OVERSIZED_BATCH_TEXT)


def test_a_known_text_spoof_from_the_commit_path_is_the_fixed_unavailable(tmp_path):
    # The commit-path counterpart: after a fully successful read of a
    # genuine complete scene, a COMMIT raising the repository's own
    # typed corruption over another of its own fixed texts is still a
    # SQL-origin failure — the fresh fixed-text unavailable outcome,
    # never corruption and never the caught object.
    with c4b1._attempt_scene(tmp_path, "spoof-commit.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        injected = SidecarUnifiedReadCorruption(read_module._SCENE_CONTRACT_TEXT)
        reader._conn = _TypedSqlErrorConn(real_conn, injected, "COMMIT")
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value is not injected
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo, read_module._SCENE_CONTRACT_TEXT)


def test_a_hostile_fetched_binding_row_is_the_fixed_unavailable(tmp_path):
    # The reproduced Codex R3 probe: for the binding materialize query
    # the connection's fetchall returns one row object whose field
    # access raises SidecarUnifiedReadCorruption over hostile text.
    # The execute and fetch themselves succeed, so only the private
    # post-fetch access fence turns the raise into a SQL-origin
    # failure: the one fresh fixed-text unavailable outcome, never the
    # hostile text or a corruption category.
    with c4b1._attempt_scene(tmp_path, "evil-row.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        evil = _EvilRowsConn(
            real_conn, "SELECT * FROM daily_review_sidecar_child_job_bindings"
        )
        reader._conn = evil
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert evil.served
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_hostile_preflight_length_row_is_the_fixed_unavailable(tmp_path):
    # The scalar length-preflight counterpart of the same probe: the
    # doctored connection serves one hostile row object for the
    # bounded length query, and its slice access inside the preflight
    # loop raises typed hostile text. The access fence maps it to the
    # one fresh fixed-text unavailable outcome, never a leak.
    with c4b1._attempt_scene(tmp_path, "evil-length.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        evil = _EvilRowsConn(real_conn, "length(source_payload)")
        reader._conn = evil
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert evil.served
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_hostile_comparison_scalar_is_the_fixed_unavailable(tmp_path):
    # The reproduced Codex R4 probe: the fetched binding row's cells
    # read fine but return hostile scalar objects, and the first
    # drift comparison invokes a __ne__ that raises
    # SidecarUnifiedReadCorruption over hostile text. The comparison
    # fence maps the raise to the one fresh fixed-text unavailable
    # outcome, never the hostile text or a corruption category.
    with c4b1._attempt_scene(tmp_path, "evil-scalar.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        evil = _EvilRowsConn(
            real_conn,
            "SELECT * FROM daily_review_sidecar_child_job_bindings",
            row_factory=_EvilScalarRow,
        )
        reader._conn = evil
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert evil.served
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_finite_over_limit_cursor_iterable_is_bounded_to_the_budget(tmp_path):
    # The bounded-materialization regression: the connection serves a
    # finite hostile iterable of ten thousand rows for the scalar
    # length preflight — far beyond the frozen 65-row batch budget —
    # and the read consumes exactly the documented 65 rows, the 65th
    # itself being the overflow probe, before rejecting as the
    # repository-owned oversized-batch corruption; the remaining
    # thousands of items are never pulled.
    with c4b1._attempt_scene(tmp_path, "over-limit.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        over_limit = _FiniteOverLimitConn(real_conn, "length(source_payload)")
        reader._conn = over_limit
        try:
            with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert over_limit.cursor is not None
        assert over_limit.cursor.rows.yielded == read_module._READ_ROW_LIMIT
        assert over_limit.cursor.rows.TOTAL == 10_000
        assert str(excinfo.value) == read_module._OVERSIZED_BATCH_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_finite_over_limit_checkpoint_iterable_is_bounded_to_nine(tmp_path):
    # The checkpoint-bound counterpart: the connection serves the same
    # ten-thousand-row hostile iterable for the checkpoint ledger
    # read, and the read consumes exactly the frozen nine checkpoint
    # rows — the ninth itself being the overflow probe — before
    # rejecting as the repository-owned oversized-ledger corruption.
    with c4b1._attempt_scene(tmp_path, "over-limit-cp.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        over_limit = _FiniteOverLimitConn(
            real_conn, "FROM daily_review_sidecar_checkpoints"
        )
        reader._conn = over_limit
        try:
            with pytest.raises(SidecarUnifiedReadCorruption) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert over_limit.cursor is not None
        assert over_limit.cursor.rows.yielded == read_module._CHECKPOINT_READ_LIMIT
        assert over_limit.cursor.rows.TOTAL == 10_000
        assert str(excinfo.value) == read_module._CHECKPOINT_LEDGER_OVERSIZED_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_hostile_rollback_failure_supersedes_a_classified_corruption(tmp_path):
    # The reproduced Codex R1 probe (2): after one present binding row
    # is corrupted, a ROLLBACK raising hostile non-SQLite text must
    # never escape the best-effort cleanup. The failed cleanup
    # supersedes the prior corruption category as the one fresh
    # fixed-text unavailable outcome, and neither the hostile text nor
    # the prior corruption survives a cause, context, or traceback.
    with c4b1._attempt_scene(tmp_path, "hostile-rollback.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET parent_job_fingerprint = ? "
            "WHERE unit_ordinal = 1",
            ("e" * 64,),
        )
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _HostileRollbackConn(real_conn)
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_a_hostile_rollback_failure_supersedes_a_classified_rejection(tmp_path):
    # The rejection-side counterpart of the same probe: the classified
    # absent-occurrence rejection under a connection whose ROLLBACK
    # raises hostile text still yields only the fixed unavailable
    # outcome with no hostile or prior-category text anywhere.
    with c4b1._attempt_scene(tmp_path, "hostile-rollback-rej.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn

        class _AbsentOccurrenceHostileRollbackConn(_HostileRollbackConn):
            def execute(self, sql, *args):
                if "FROM daily_review_sidecar_occurrences" in sql:
                    return _NoRowCursor()
                return super().execute(sql, *args)

        reader._conn = _AbsentOccurrenceHostileRollbackConn(real_conn)
        try:
            with pytest.raises(SidecarUnifiedReadUnavailable) as excinfo:
                reader.read_durable_unified_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert str(excinfo.value) == read_module._READ_UNAVAILABLE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        _clean(excinfo)


def test_own_classified_failures_keep_their_fixed_category_and_text(tmp_path):
    # The repository's own internal classifications still surface with
    # their distinct fixed texts through fresh error objects after the
    # hardened boundary: the absent occurrence, one corruption, and
    # the structural sequence-4 floor.
    with c4b1._attempt_scene(tmp_path, "own-text.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        with pytest.raises(SidecarUnifiedReadRejection) as rejected:
            reader.read_durable_unified_scene("occ-fx-absent")
        assert str(rejected.value) == read_module._ABSENT_OCCURRENCE_TEXT
        _clean(rejected)
        rows = _reload_genuine_checkpoint_rows(tmp_path / "own-text.db")
        _relax_checkpoint_table(scene.store)
        _reinsert_checkpoint_rows(scene.store, rows[:3])
        with pytest.raises(SidecarUnifiedReadCorruption) as corrupted:
            reader.read_durable_unified_scene("occ-dr-1")
        assert str(corrupted.value) == read_module._CHECKPOINT_PREFIX_SHORT_TEXT
        _clean(corrupted)


# -- 8. the sibling read transactions are never joined --------------------------------


def test_the_sibling_read_transactions_are_never_joined_or_claimed_atomic(tmp_path):
    with c4b1._attempt_scene(tmp_path, "siblings.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        port = _SiblingRefusingPort(_reader(scene.store))
        proof = prove_sidecar_unified_structural_view(port, completion)
        assert proof is not None
        assert proof.batch_unit_count == 4
        assert port.sibling_calls == 0
        assert port.calls == ["occ-dr-1"]
        # The composition module references none of the sibling read
        # seams: it composes exactly one unified repository read.
        source = Path(composition_module.__file__).read_text(encoding="utf-8")
        assert "read_structural_child_job_binding_rows" not in source
        assert "read_durable_parent_sequence4_scene" not in source
        assert "read_durable_child_chain_scene" not in source
        assert "sidecar_child_binding_read" not in source
        assert "sidecar_parent_sequence4_read" not in source
        assert "sidecar_child_chain_read" not in source


# -- 9. closed surface guards ---------------------------------------------------------


def test_the_seam_name_tokens_stay_absent_from_every_surface(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tokens.db") as scene:
        store = scene.store
        surfaces = (
            store.job_repository(),
            store.sidecar_repository(),
            store.child_job_binding_read_repository(),
            store.parent_sequence4_read_repository(),
            store.child_job_chain_read_repository(),
            store.unified_scene_read_repository(),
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
        reader = store.unified_scene_read_repository()
        assert type(reader) is SidecarUnifiedSceneReadRepository
        assert store.unified_scene_read_repository() is reader
    with CandidateStore.open(tmp_path / "factory-2.db"):
        pass
    conn = sqlite3.connect(str(tmp_path / "factory-2.db"), isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        with pytest.raises(V3StoreIdentityError) as excinfo:
            SidecarUnifiedSceneReadRepository(
                conn,
                _UNIFIED_SCENE_READ_REPOSITORY_CAPABILITY,
            )
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
    memory_conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError):
            SidecarUnifiedSceneReadRepository(memory_conn)
    finally:
        memory_conn.close()


def test_the_repository_public_surface_is_exactly_one_read_method():
    public = [
        name
        for name in dir(SidecarUnifiedSceneReadRepository)
        if not name.startswith("_")
    ]
    assert public == ["read_durable_unified_scene"]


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
    composition_path = application_dir / "sidecar_unified_structural_proof.py"
    assert _imported_modules(composition_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "typing",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_chain_proof",
        "trader.application.sidecar_child_job_spec",
        "trader.application.sidecar_parent_sequence4_proof",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_unified_scene_read",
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
    read_path = REPO_ROOT / "trader" / "persistence" / "sidecar_unified_scene_read.py"
    assert _imported_modules(read_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "sqlite3",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.job_repository",
        "trader.persistence.schema",
        "trader.persistence.sidecar_checkpoint",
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
            "sidecar_unified_scene_read.py",
        ):
            continue
        assert "sidecar_unified_structural_proof" not in source, path
        if path.name != "sidecar_unified_scene_read.py":
            assert "sidecar_unified_scene_read" not in source, path


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SidecarUnifiedStructuralProofPort",
        "SidecarUnifiedStructuralSourceProof",
        "prove_sidecar_unified_structural_view",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SIDECAR_UNIFIED_EVENT_PROOF_BUDGET",
        "SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET",
        "SidecarUnifiedDurableChildScene",
        "SidecarUnifiedDurableScene",
        "SidecarUnifiedReadCorruption",
        "SidecarUnifiedReadRejection",
        "SidecarUnifiedReadUnavailable",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    assert application.prove_sidecar_unified_structural_view is (
        composition_module.prove_sidecar_unified_structural_view
    )
    assert persistence.SidecarUnifiedDurableScene is (
        read_module.SidecarUnifiedDurableScene
    )
    assert SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET == 64 * 65
    # No writer, registration, replay, or authority surface is added.
    for later_surface in (
        "RegisterSidecarChildBinding",
        "WriteSidecarUnifiedScene",
        "ResolveSidecarUnifiedScene",
        "ReplaySidecarUnifiedScene",
        "MintSidecarUnifiedScene",
        "AdmitSidecarChildJob",
        "ExecuteSidecarChildJob",
    ):
        assert not hasattr(application, later_surface), later_surface


def test_the_d3b_codec_module_stays_outside_persistence():
    read_source = Path(read_module.__file__).read_text(encoding="utf-8")
    assert "sidecar_child_binding_evidence" not in read_source
    assert "validate_sidecar_child_binding_evidence_rows" not in read_source


def test_modules_declare_no_loop_retry_or_clock():
    for module in (read_module, composition_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            assert not isinstance(node, (ast.While, ast.AsyncFor)), node
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "sleep", node.func.id
        assert "datetime.now" not in source
        assert "utcnow" not in source


def test_the_protocol_type_is_exported_and_narrow():
    # The composition protocol is one pure typing surface carrying
    # exactly the one read method and no write, occurrence-override, or
    # row-input attribute.
    assert [
        name
        for name in vars(composition_module.SidecarUnifiedStructuralProofPort)
        if not name.startswith("_")
    ] == ["read_durable_unified_scene"]


def test_proof_and_scene_shape_fences_reject_hostile_values():
    observation = SidecarChildChainObservation(
        unit_ordinal=1,
        current_status=JobStatus.SCHEDULED,
        attempt_count=0,
        lease_owner=None,
        lease_until=None,
        transition_event_count=0,
        event_head_fingerprint="a" * 64,
    )
    with pytest.raises(ValueError):
        SidecarUnifiedStructuralSourceProof(
            occurrence_id="",
            mode=CURRENT,
            checkpoint_head_sequence=4,
            batch_unit_count=1,
            parent_status=JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            children=(observation,),
        )
    with pytest.raises(ValueError):
        SidecarUnifiedStructuralSourceProof(
            occurrence_id="occ-fx",
            mode=CURRENT,
            checkpoint_head_sequence=5,
            batch_unit_count=1,
            parent_status=JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            children=(observation,),
        )
    with pytest.raises(ValueError):
        SidecarUnifiedStructuralSourceProof(
            occurrence_id="occ-fx",
            mode=CURRENT,
            checkpoint_head_sequence=4,
            batch_unit_count=1,
            parent_status="running",
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            children=(observation,),
        )
    with pytest.raises(ValueError):
        SidecarUnifiedStructuralSourceProof(
            occurrence_id="occ-fx",
            mode=CURRENT,
            checkpoint_head_sequence=4,
            batch_unit_count=2,
            parent_status=JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            children=(observation,),
        )


def test_the_child_scene_fence_rejects_foreign_identities(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fence.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        initial = _decoded_initial(seeded[0])
        with pytest.raises(ValueError):
            SidecarUnifiedDurableChildScene(
                child_job_id="job-fx-other",
                current_projection=initial,
                transition_events=(),
            )
        with pytest.raises(ValueError):
            SidecarUnifiedDurableChildScene(
                child_job_id=seeded[0]["child_job_id"],
                current_projection="not-a-job",
                transition_events=(),
            )


def test_the_scene_fence_rejects_foreign_parent_contracts(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fence-scene.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene_value = _valid_scene(scene, completion)
        with pytest.raises(ValueError):
            dataclasses.replace(scene_value, parent_job_fingerprint="not-hex" * 8)
        with pytest.raises(ValueError):
            dataclasses.replace(scene_value, occurrence_id="")
        with pytest.raises(ValueError):
            dataclasses.replace(
                scene_value,
                registered_at=scene_value.registered_at.replace(tzinfo=None),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(scene_value, binding_rows=())
        with pytest.raises(ValueError):
            dataclasses.replace(
                scene_value,
                children=(
                    scene_value.children[1],
                    scene_value.children[0],
                    scene_value.children[2],
                    scene_value.children[3],
                ),
            )
