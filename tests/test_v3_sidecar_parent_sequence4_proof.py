"""Hermetic V3-04V3d3c2 durable parent and sequence-4 chain proof
tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the two new read-only
seams of this slice: the repository's one bounded durable parent
sequence-4 scene read — one plain SQLite ``BEGIN`` read transaction
through ``COMMIT`` over the occurrence registration, the current
parent ``jobs`` projection, the complete bounded parent
``job_transition_events`` ledger, and the complete bounded checkpoint
ledger, every value strictly decoded and validated through the
existing predecessor decoders and pure chain validators — and the
small application composition that validates the genuine c4c2 source
first through the unchanged c4d1/c4c2 handoff, performs exactly one
repository read by the derived occurrence id, and independently
compares the persisted sequence-4 row down to recorded metadata plus
the immutable parent lineage to the genuine checkpoint. The genuine
predecessor scenes (original and reconciled accepted proofs) are
minted by the unchanged predecessor chain, loaded file-direct from
the focused d3b suite (which itself loads the c4c2/c4c1/c4b3b/c4b2/
c4b1 suites); adversarial rows are hypothetical test-only SQL
fixtures seeded directly in the isolated store — never a writer,
never a child ``DomainJob``, never a dispatched job.

The mandatory acceptance matrix is covered end to end: the current
head-4 proof and the valid historical sequence-4 slot under complete
valid heads 5, 6, and 8; source equality down to recorded metadata
(recorded-time drift, a self-consistently rekeyed or retimed forged
row, and every mismatch failing closed); the complete carried
sequence-1/2/3 lineage compared with its recorded predecessor
metadata, so a canonically drifted predecessor recorded time is a
lineage mismatch under both head 4 and an advanced head; the pure
parent-constructor, exact nested parent identity/error contract,
per-event canonical fingerprint and kernel semantics, per-checkpoint
canonical fingerprint and derived id, transition-chain,
checkpoint-chain and immutable
parent fingerprint revalidations over port-returned scene values, so
duck scenes with empty or truncated event ledgers under a RUNNING
parent, reforged event or checkpoint digests, kernel-false recorded
results, equal-content scalar impostors, or a drifted parent
recompute are typed corruption; a callable port read raising hostile
value-bearing text — including constructed persistence errors of the
three read categories or an unexpected persistence subclass —
normalizes to fresh fixed value-free errors preserving the exact
category, with unexpected subclasses typed unavailable and no
port-supplied exception object or text ever propagating, and a
hostile scene whose attribute access raises typed or generic hostile
errors is likewise refixed, its distinct message kept only through
the exact closed fixed-text whitelist;
short, missing, duplicate,
skipped, reordered, cross-occurrence and oversized checkpoint ledgers;
missing, duplicate, gapped, conflicting and oversized parent event
ledgers; projection drift, foreign parents, non-sidecar parent scene
contracts (present corruption, never an uncertain read outcome) and
immutable-registration
drift; reclaim, terminal and lease-only parent changes represented as
plain observations with no write authority and no durable change;
read/commit/rollback uncertainty as the one dedicated typed
read-unavailable error — raised outside every except handler so no
hostile SQLite text survives a cause, context, or traceback, and a
rollback failure after an already-classified corruption never leaks
the prior category; one consistent bounded read view under competing
connections, including a WAL-mode rival committing between the
reader's occurrence read and its later scoped reads inside one
invocation; and fixed value-free errors and reprs throughout. The
genuine source is validated before the port is touched at all, so a
hostile port attribute can never run or leak for a forged completion,
while hostile or malformed port scene data normalizes to the fixed
typed categories. Closed guards prove the repository's public surface
is exactly one read method, the new modules import only their allowed
dependencies, no production module imports either new module, the
store factory and private capability fail closed, the protocol stays
one narrow read method, and no writer, registration, replay, or
authority surface is added. No provider, network, process,
credential, V2, or ``data/`` surface is ever touched.
"""

import ast
import copy
import dataclasses
import importlib.util
import sqlite3
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import trader.application.sidecar_parent_sequence4_proof as composition_module
import trader.persistence.sidecar_parent_sequence4_read as read_module
from trader.application import (
    SidecarParentSequence4ProofPort,
    SidecarParentSequence4SourceMode,
    SidecarParentSequence4SourceProof,
    prove_sidecar_parent_sequence4_source,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.jobs import DomainJob, JobIdentity, JobStatus, JobSubjectType
from trader.persistence import (
    SIDECAR_PARENT_EVENT_PROOF_BUDGET,
    CandidateStore,
    PersistenceError,
    SidecarParentSequence4DurableScene,
    SidecarParentSequence4ReadCorruption,
    SidecarParentSequence4ReadRejection,
    SidecarParentSequence4ReadUnavailable,
    V3StoreIdentityError,
)
from trader.persistence.serialization import format_utc, parse_exact_utc
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    encode_sidecar_evidence,
)
from trader.persistence.sidecar_parent_sequence4_read import (
    _PARENT_SEQUENCE4_READ_REPOSITORY_CAPABILITY,
    SidecarParentSequence4ReadRepository,
)

# The focused d3b suite is the single source of the genuine completion
# scene harness (which itself loads the c4c2/c4c1/c4b3b/c4b2/c4b1
# suites); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying its scaffolding.
_SPEC = importlib.util.spec_from_file_location(
    "focused_d3b_parent_sequence4_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_binding_evidence.py",
)
d3b = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(d3b)
c4c2 = d3b.c4c2
c4b1 = d3b.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
OCCURRENCE_TABLE = "daily_review_sidecar_occurrences"
CHECKPOINT_TABLE = "daily_review_sidecar_checkpoints"
EVENTS_TABLE = "job_transition_events"
OWNER_A = c4b1.OWNER_A
OWNER_B = c4b1.OWNER_B
LEASE_UNTIL = c4c2.LEASE_UNTIL
DEADLINE = c4c2.DEADLINE
HOSTILE_TEXT = "HOSTILE-sentinel-VALUE-qqq"
HOSTILE_SQL_TEXT = "HOSTILE-sqlite-SENTINEL-text"
SCENE_REPR = "<durable parent sequence-4 read scene>"
PROOF_REPR = "<sidecar parent sequence-4 source proof>"
CURRENT = SidecarParentSequence4SourceMode.CURRENT_HEAD_SEQUENCE_4
HISTORICAL = SidecarParentSequence4SourceMode.HISTORICAL_SEQUENCE_4

_DURABLE_TABLES = d3b._DURABLE_TABLES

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


def _reader(store: CandidateStore) -> SidecarParentSequence4ReadRepository:
    return store.parent_sequence4_read_repository()


def _prove(reader, completion) -> SidecarParentSequence4SourceProof:
    return prove_sidecar_parent_sequence4_source(reader, completion)


def _counts(path: Path) -> dict:
    return {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}


def _extend_chain(repository, through: int):
    """Append foreign fixture rows from sequence 5 through ``through``."""

    for sequence in range(5, through + 1):
        c4c2._foreign_row(repository, sequence)


class _CountingPort:
    """Test-only counting port over the real read repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls: list[str] = []

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.calls.append(occurrence_id)
        return self._repository.read_durable_parent_sequence4_scene(
            occurrence_id,
        )


class _ZeroCallPort:
    """A port whose read must never be reached."""

    def __init__(self) -> None:
        self.calls = 0

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.calls += 1
        raise AssertionError("the read must never be reached")


class _ServingPort:
    """A port whose read serves one fixed scene value."""

    def __init__(self, value) -> None:
        self._value = value
        self.calls = 0

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.calls += 1
        return self._value


class _CrossWiredPort:
    """A port whose read ignores the derived occurrence argument."""

    def __init__(self, repository, served_occurrence: str) -> None:
        self._repository = repository
        self._served = served_occurrence

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        return self._repository.read_durable_parent_sequence4_scene(self._served)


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


class _RowFenceCursor:
    """A cursor that refuses to yield beyond one bounded row count."""

    def __init__(self, cursor, limit: int) -> None:
        self._cursor = cursor
        self._limit = limit
        self._fetched = 0

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is not None:
            self._fetched += 1
            if self._fetched > self._limit:
                raise AssertionError("the bounded read fetched beyond the limit")
        return row

    def fetchall(self):
        rows = []
        while True:
            row = self.fetchone()
            if row is None:
                return rows
            rows.append(row)

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class _RowFenceConn:
    """Test-only connection fencing every statement's fetched rows."""

    def __init__(self, conn, limit: int) -> None:
        self._conn = conn
        self._limit = limit

    def execute(self, sql, *args):
        return _RowFenceCursor(self._conn.execute(sql, *args), self._limit)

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


class _HostileGetAttrPort:
    """A port whose attribute access raises hostile text."""

    def __getattr__(self, name):
        raise RuntimeError(HOSTILE_TEXT)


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

#: A relaxed rebuild of the transition-event ledger for out-of-contract
#: row counts: identical 14 columns, but none of the CHECK/unique/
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


def _relax(store: CandidateStore, table: str, ddl: str) -> None:
    # Foreign keys are disabled only for the two DDL statements: the
    # genuine generation's ledger tables are parents of later sidecar
    # relations, and the relaxed rebuild must not be blocked by rows
    # the read under test never touches.
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(f"DROP TABLE {table}")
    store.conn.execute(ddl)
    store.conn.execute("PRAGMA foreign_keys = ON")


def _dummy_event_rows(count: int) -> list[tuple]:
    return [
        (
            None,
            1,
            "job-dr-1",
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


def _insert_dummy_events(store: CandidateStore, count: int) -> None:
    store.conn.executemany(
        f"INSERT INTO {EVENTS_TABLE} (id, schema_version, job_id, sequence, "
        "idempotency_key, fingerprint, prior_job_json, command_json, "
        "result_json, prior_status, result_status, prior_attempt_count, "
        "result_attempt_count, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        _dummy_event_rows(count),
    )


def _dummy_checkpoint_row(sequence: int) -> tuple:
    return (
        f"fx-cp-{sequence}",
        "occ-dr-1",
        1,
        sequence,
        "spawn",
        "completed",
        f"fx-key-{sequence}",
        "fx-op",
        "c" * 64,
        1,
        "2026-10-05T10:30:00.000000+00:00",
        "2026-10-05T10:30:01.000000+00:00",
        None,
        None,
        '[{"ref":"evidence://fx","sha256":"' + "a" * 64 + '"}]',
    )


def _write_checkpoint_row(store: CandidateStore, record) -> None:
    """Overwrite the persisted row of one record's exact identity."""

    store.conn.execute(
        f"UPDATE {CHECKPOINT_TABLE} SET checkpoint_id = ?, "
        "checkpoint_schema_version = ?, occurrence_id = ?, sequence = ?, "
        "phase = ?, kind = ?, idempotency_key = ?, operation_key = ?, "
        "semantic_fingerprint = ?, authorized_attempt_count = ?, "
        "occurred_at = ?, recorded_at = ?, predecessor_checkpoint_id = ?, "
        "predecessor_fingerprint = ?, evidence_json = ? "
        "WHERE checkpoint_id = ?",
        (
            record.checkpoint_id,
            record.schema_version,
            record.occurrence_id,
            record.sequence,
            record.phase.value,
            record.kind.value,
            record.idempotency_key,
            record.operation_key,
            record.semantic_fingerprint,
            record.authorized_attempt_count,
            format_utc(record.occurred_at),
            format_utc(record.recorded_at),
            record.predecessor_checkpoint_id,
            record.predecessor_fingerprint,
            encode_sidecar_evidence(record.evidence),
            _stored_checkpoint_id(store, record),
        ),
    )


def _stored_checkpoint_id(store: CandidateStore, record) -> str:
    row = store.conn.execute(
        f"SELECT checkpoint_id FROM {CHECKPOINT_TABLE} "
        "WHERE occurrence_id = ? AND sequence = ?",
        (record.occurrence_id, record.sequence),
    ).fetchone()
    assert row is not None
    return row["checkpoint_id"]


# -- 1. exact proofs ---------------------------------------------------------------


def test_the_head_four_scene_decodes_every_durable_truth(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scene.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        assert type(durable) is SidecarParentSequence4DurableScene
        assert durable.occurrence_id == "occ-dr-1"
        assert durable.parent_job.identity == spec.parent_job_identity
        assert durable.parent_job_fingerprint == spec.parent_job_fingerprint
        assert durable.parent_job.status is JobStatus.RUNNING
        assert type(durable.registered_at) is datetime
        # The complete parent event ledger of the running scene: the
        # initial claim and start.
        assert [record.sequence for record in durable.transition_events] == [1, 2]
        # The complete checkpoint ledger ends at the genuine source.
        assert [record.sequence for record in durable.checkpoints] == [1, 2, 3, 4]
        assert durable.checkpoints[3] == spec.checkpoint
        assert repr(durable) == SCENE_REPR
        assert copy.deepcopy(durable) == durable


@pytest.mark.v3_characterization
def test_head_four_proves_the_current_head_with_parent_observations(tmp_path):
    path = tmp_path / "head4.db"
    with c4b1._attempt_scene(tmp_path, "head4.db") as scene:
        completion, _ = _committed(scene)
        before = _counts(path)
        port = _CountingPort(_reader(scene.store))
        proof = prove_sidecar_parent_sequence4_source(port, completion)
        assert port.calls == ["occ-dr-1"]
        assert type(proof) is SidecarParentSequence4SourceProof
        assert proof.occurrence_id == "occ-dr-1"
        assert proof.mode is CURRENT
        assert proof.checkpoint_head_sequence == 4
        assert proof.parent_status is JobStatus.RUNNING
        assert proof.parent_attempt_count == 1
        assert proof.parent_lease_owner == OWNER_A[0]
        assert proof.parent_lease_until == LEASE_UNTIL
        assert repr(proof) == PROOF_REPR
        assert copy.deepcopy(proof) == proof
        # Pure read: no durable table changed.
        assert _counts(path) == before


@pytest.mark.parametrize("head", [5, 6, 8])
def test_a_complete_valid_advanced_head_classifies_the_slot_historical(tmp_path, head):
    with c4b1._attempt_scene(tmp_path, f"head{head}.db") as scene:
        completion, _ = _committed(scene)
        _extend_chain(scene.repository, head)
        proof = _prove(_reader(scene.store), completion)
        assert proof.mode is HISTORICAL
        assert proof.checkpoint_head_sequence == head
        # The genuine sequence-4 row is still the proven source under
        # the complete valid head.
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        assert durable.checkpoints[3] == (
            project_sidecar_child_job_specs(completion)[0].checkpoint
        )


def test_a_genuine_reconciled_scene_proves_the_same_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion, inventory = _committed_reconciled(scene)
        assert all(proof.reconciliation_history != () for proof in inventory.proofs)
        proof = _prove(_reader(scene.store), completion)
        assert proof.mode is CURRENT
        assert proof.checkpoint_head_sequence == 4


# -- 2. request and absence classification ------------------------------------------


class _StrSub(str):
    """An equal-content exact-type impostor occurrence id."""


@pytest.mark.parametrize("bad", ["", "   ", None, 4, _StrSub("occ-dr-1")])
def test_a_malformed_occurrence_argument_rejects_before_any_sql(tmp_path, bad):
    with c4b1._attempt_scene(tmp_path, "malformed.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("BEGIN",))
        try:
            with pytest.raises(SidecarParentSequence4ReadRejection) as excinfo:
                reader.read_durable_parent_sequence4_scene(bad)
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_an_absent_occurrence_is_a_typed_rejection_not_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarParentSequence4ReadRejection) as excinfo:
            reader.read_durable_parent_sequence4_scene("occ-not-registered")
        _clean(excinfo)


@pytest.mark.parametrize(
    "forged",
    [None, object(), "completion", 4, {"disposition": "committed"}],
)
def test_a_non_genuine_completion_rejects_before_any_port_call(tmp_path, forged):
    with c4b1._attempt_scene(tmp_path, "forged.db") as scene:
        _committed(scene)
        port = _ZeroCallPort()
        with pytest.raises(SidecarParentSequence4ReadRejection) as excinfo:
            prove_sidecar_parent_sequence4_source(port, forged)
        _clean(excinfo)
        assert port.calls == 0


def test_a_genuine_zero_write_disposition_rejects_before_any_port_call(tmp_path):
    with c4b1._attempt_scene(tmp_path, "zero-write.db") as scene:
        inventory = c4c2._mixed_inventory(scene)
        blocked = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert blocked.disposition is c4c2.REJECTED_BLOCKED
        port = _ZeroCallPort()
        with pytest.raises(SidecarParentSequence4ReadRejection):
            prove_sidecar_parent_sequence4_source(port, blocked)
        assert port.calls == 0


def test_a_hostile_port_attribute_is_a_fixed_typed_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-port.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(TypeError) as excinfo:
            prove_sidecar_parent_sequence4_source(_HostileGetAttrPort(), completion)
        _clean(excinfo)


class _RaisingPort:
    """A callable read method raising hostile value-bearing text."""

    def __init__(self) -> None:
        self.calls = 0

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.calls += 1
        raise RuntimeError(HOSTILE_TEXT)


class _TypedRaisingPort:
    """A callable read method raising one supplied exception."""

    def __init__(self, error) -> None:
        self._error = error
        self.calls = 0

    def read_durable_parent_sequence4_scene(self, occurrence_id: str):
        self.calls += 1
        raise self._error


def test_a_hostile_port_read_failure_is_a_fixed_typed_unavailable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "raising-port.db") as scene:
        completion, _ = _committed(scene)
        port = _RaisingPort()
        with pytest.raises(SidecarParentSequence4ReadUnavailable) as excinfo:
            prove_sidecar_parent_sequence4_source(port, completion)
        # The hostile value-bearing exception text never survives the
        # fixed message, a cause, a context, or any traceback.
        _clean(excinfo)
        assert str(excinfo.value) == composition_module._PORT_READ_FAILED_TEXT
        assert port.calls == 1


def test_a_duck_port_raising_a_bare_persistence_error_is_typed_unavailable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "bare-persistence.db") as scene:
        completion, _ = _committed(scene)
        port = _TypedRaisingPort(PersistenceError(HOSTILE_TEXT))
        with pytest.raises(SidecarParentSequence4ReadUnavailable) as excinfo:
            prove_sidecar_parent_sequence4_source(port, completion)
        # An unexpected persistence subclass — not one of the three
        # read categories — is the one fixed typed unavailable outcome;
        # the hostile sentinel never survives anywhere.
        _clean(excinfo)
        assert str(excinfo.value) == composition_module._PORT_READ_FAILED_TEXT
        assert port.calls == 1


@pytest.mark.parametrize(
    "error, category, text",
    [
        (
            SidecarParentSequence4ReadRejection(HOSTILE_TEXT),
            SidecarParentSequence4ReadRejection,
            composition_module._PORT_REJECTED_TEXT,
        ),
        (
            SidecarParentSequence4ReadCorruption(HOSTILE_TEXT),
            SidecarParentSequence4ReadCorruption,
            composition_module._PORT_CORRUPT_TEXT,
        ),
        (
            SidecarParentSequence4ReadUnavailable(HOSTILE_TEXT),
            SidecarParentSequence4ReadUnavailable,
            composition_module._PORT_READ_FAILED_TEXT,
        ),
    ],
)
def test_a_duck_port_raising_a_typed_persistence_error_is_refixed(
    tmp_path, error, category, text
):
    with c4b1._attempt_scene(tmp_path, "typed-persistence.db") as scene:
        completion, _ = _committed(scene)
        port = _TypedRaisingPort(error)
        with pytest.raises(category) as excinfo:
            prove_sidecar_parent_sequence4_source(port, completion)
        # The exact category survives, but the port-supplied exception
        # object never propagates: the fresh fixed value-free message
        # replaces the hostile text with cause and context suppressed.
        assert type(excinfo.value) is category
        assert str(excinfo.value) == text
        _clean(excinfo)
        assert port.calls == 1


def test_the_repository_unavailable_category_propagates_through_the_composition(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "repo-unavailable.db") as scene:
        completion, _ = _committed(scene)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("SELECT",))
        try:
            with pytest.raises(SidecarParentSequence4ReadUnavailable) as excinfo:
                prove_sidecar_parent_sequence4_source(reader, completion)
        finally:
            reader._conn = real_conn
        _clean(excinfo)


# -- 3. one consistent bounded read view --------------------------------------------


def test_one_read_view_under_a_competing_connection(tmp_path):
    path = tmp_path / "competing.db"
    with c4b1._attempt_scene(tmp_path, "competing.db") as scene:
        completion, _ = _committed(scene)
        reader = _reader(scene.store)
        # A rival holds one uncommitted deletion of the sequence-4 row
        # on a second connection.
        rival = sqlite3.connect(str(path), isolation_level=None)
        try:
            rival.execute("BEGIN IMMEDIATE")
            rival.execute(
                f"DELETE FROM {CHECKPOINT_TABLE} "
                "WHERE occurrence_id = 'occ-dr-1' AND sequence = 4"
            )
            # The reader's single read transaction observes the
            # pre-write snapshot: the complete genuine chain.
            first = _prove(reader, completion)
            assert first.mode is CURRENT
            assert first.checkpoint_head_sequence == 4
            rival.execute("COMMIT")
        finally:
            rival.close()
        # The already-returned proof is untouched by the later commit,
        # and the next read — a new transaction and snapshot — sees
        # the post-commit durable truth as the short no-proof prefix.
        assert first.mode is CURRENT
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _prove(reader, completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_one_read_view_survives_a_mid_read_rival_commit(tmp_path):
    path = tmp_path / "wal.db"
    with c4b1._attempt_scene(tmp_path, "wal.db") as scene:
        completion, _ = _committed(scene)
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
                c4c2._foreign_row(rival.sidecar_repository(), 5)
            finally:
                rival.close()
            fired.append(True)

        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(real_conn, rival_commit, "FROM jobs")
        try:
            observed = reader.read_durable_parent_sequence4_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        # The rival really committed between the occurrence read and
        # the parent projection read, and the reader's one transaction
        # still observed the earlier coherent four-row snapshot: the
        # composition over exactly that completed view proves the
        # current head 4.
        assert fired == [True]
        assert [record.sequence for record in observed.checkpoints] == [1, 2, 3, 4]
        in_view = prove_sidecar_parent_sequence4_source(
            _ServingPort(observed), completion
        )
        assert in_view.mode is CURRENT
        assert in_view.checkpoint_head_sequence == 4
        # The next read — a new transaction and snapshot — sees the
        # rival's committed truth as the advanced head.
        composition = _prove(_reader(scene.store), completion)
        assert composition.mode is HISTORICAL
        assert composition.checkpoint_head_sequence == 5


# -- 4. the bounded reads -----------------------------------------------------------


def test_the_ninth_checkpoint_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "nine-cp.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax(scene.store, CHECKPOINT_TABLE, _RELAXED_CHECKPOINT_DDL)
        for sequence in range(1, 10):
            store_row = _dummy_checkpoint_row(sequence)
            scene.store.conn.execute(
                f"INSERT INTO {CHECKPOINT_TABLE} VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                store_row,
            )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            reader.read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


@pytest.mark.parametrize("row_count", [9, 12])
def test_the_bounded_checkpoint_read_never_fetches_beyond_nine_rows(
    tmp_path, row_count
):
    with c4b1._attempt_scene(tmp_path, f"fence-cp-{row_count}.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax(scene.store, CHECKPOINT_TABLE, _RELAXED_CHECKPOINT_DDL)
        for sequence in range(1, row_count + 1):
            scene.store.conn.execute(
                f"INSERT INTO {CHECKPOINT_TABLE} VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                _dummy_checkpoint_row(sequence),
            )
        real_conn = reader._conn
        reader._conn = _RowFenceConn(real_conn, limit=9)
        try:
            with pytest.raises(SidecarParentSequence4ReadCorruption):
                reader.read_durable_parent_sequence4_scene("occ-dr-1")
        finally:
            reader._conn = real_conn


def test_an_oversized_parent_event_ledger_is_the_typed_no_proof_outcome(tmp_path):
    with c4b1._attempt_scene(tmp_path, "events-budget.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax(scene.store, EVENTS_TABLE, _RELAXED_EVENTS_DDL)
        _insert_dummy_events(scene.store, SIDECAR_PARENT_EVENT_PROOF_BUDGET + 1)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            reader.read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)
        assert "proof budget" in str(excinfo.value)


@pytest.mark.parametrize("row_count", [65, 70])
def test_the_bounded_event_read_never_fetches_beyond_the_budget_row(
    tmp_path, row_count
):
    with c4b1._attempt_scene(tmp_path, f"fence-ev-{row_count}.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax(scene.store, EVENTS_TABLE, _RELAXED_EVENTS_DDL)
        _insert_dummy_events(scene.store, row_count)
        real_conn = reader._conn
        reader._conn = _RowFenceConn(
            real_conn, limit=SIDECAR_PARENT_EVENT_PROOF_BUDGET + 1
        )
        try:
            with pytest.raises(SidecarParentSequence4ReadCorruption):
                reader.read_durable_parent_sequence4_scene("occ-dr-1")
        finally:
            reader._conn = real_conn


# -- 5. checkpoint ledger corruption -----------------------------------------------


def test_a_valid_prefix_shorter_than_four_is_no_proof(tmp_path):
    with c4b1._attempt_scene(tmp_path, "short.db") as scene:
        completion, _ = _committed(scene)
        c4c2._mutate(
            tmp_path / "short.db",
            f"DELETE FROM {CHECKPOINT_TABLE} "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 4",
        )
        reader = _reader(scene.store)
        # The repository read itself succeeds: the prefix 1..3 is
        # valid durable truth.
        durable = reader.read_durable_parent_sequence4_scene("occ-dr-1")
        assert [record.sequence for record in durable.checkpoints] == [1, 2, 3]
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _prove(reader, completion)
        _clean(excinfo, *_VALUE_FREE_GUARD_TOKENS)


def test_a_registered_occurrence_with_no_checkpoints_reads_an_empty_scene(
    tmp_path,
):
    store = CandidateStore.open(tmp_path / "empty.db")
    try:
        job = c4b1._scheduled_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        c4b1._running_owner(store)
        durable = _reader(store).read_durable_parent_sequence4_scene("occ-dr-1")
        assert durable.checkpoints == ()
        # The claim/start ownership of the running parent is already a
        # complete two-event ledger with no checkpoints yet.
        assert [record.sequence for record in durable.transition_events] == [1, 2]
    finally:
        store.close()


def test_a_skipped_sequence_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "skip.db") as scene:
        _committed(scene)
        # Deleting the interior sequence-2 row leaves the ordered
        # ledger 1, 3, 4: not the exact prefix 1..n, and the gap is
        # never silently skipped or relinked.
        c4c2._mutate(
            tmp_path / "skip.db",
            f"DELETE FROM {CHECKPOINT_TABLE} "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 2",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_reordered_sequence_pair_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reorder.db") as scene:
        _committed(scene)
        # A three-way rotation within the fixed 1..8 window swaps the
        # sequence labels of rows two and three; the moved row's
        # stored fingerprint no longer reconstructs under its new
        # sequence.
        c4c2._mutate(
            tmp_path / "reorder.db",
            f"UPDATE {CHECKPOINT_TABLE} SET sequence = 8 "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 2",
            f"UPDATE {CHECKPOINT_TABLE} SET sequence = 2 "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 3",
            f"UPDATE {CHECKPOINT_TABLE} SET sequence = 3 "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 8",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_duplicate_sequence_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "dup.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        # The genuine rows are captured before the relaxed rebuild.
        rows = _reload_genuine_checkpoint_rows(tmp_path / "dup.db")
        _relax(scene.store, CHECKPOINT_TABLE, _RELAXED_CHECKPOINT_DDL)
        for values in rows:
            scene.store.conn.execute(
                f"INSERT INTO {CHECKPOINT_TABLE} VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        # One duplicate of the sequence-4 boundary under another
        # checkpoint id.
        duplicate = list(rows[3])
        duplicate[0] = "drscp_" + "7" * 64
        scene.store.conn.execute(
            f"INSERT INTO {CHECKPOINT_TABLE} VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tuple(duplicate),
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            reader.read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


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


def test_a_cross_occurrence_row_is_never_read_as_this_occurrence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cross.db") as scene:
        completion, _ = _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_checkpoint_rows(tmp_path / "cross.db")
        _relax(scene.store, CHECKPOINT_TABLE, _RELAXED_CHECKPOINT_DDL)
        for values in rows[:3]:
            scene.store.conn.execute(
                f"INSERT INTO {CHECKPOINT_TABLE} VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        foreign = list(rows[3])
        foreign[1] = "occ-other"
        scene.store.conn.execute(
            f"INSERT INTO {CHECKPOINT_TABLE} VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tuple(foreign),
        )
        durable = reader.read_durable_parent_sequence4_scene("occ-dr-1")
        assert [record.sequence for record in durable.checkpoints] == [1, 2, 3]
        with pytest.raises(SidecarParentSequence4ReadCorruption):
            _prove(reader, completion)


def test_a_recorded_metadata_drift_is_a_source_mismatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "recorded.db") as scene:
        completion, _ = _committed(scene)
        genuine = project_sidecar_child_job_specs(completion)[0].checkpoint
        drifted = c4c2._rebind(
            genuine, recorded_at=genuine.recorded_at + timedelta(seconds=1)
        )
        _write_checkpoint_row(scene.store, drifted)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, genuine.checkpoint_id, genuine.recorded_at.isoformat())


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


@pytest.mark.parametrize("sequence", [2, 3])
def test_a_carried_predecessor_recorded_time_drift_is_a_lineage_mismatch(
    tmp_path, sequence
):
    with c4b1._attempt_scene(tmp_path, f"lineage-{sequence}.db") as scene:
        completion, _ = _committed(scene)
        # The chain stays internally valid and the sequence-4 row is
        # untouched: only the persisted predecessor's canonical recorded
        # time moved. The genuine completion carries the complete
        # sequence-2 and sequence-3 records, so the drifted durable
        # prefix no longer equals the carried lineage.
        _drift_recorded_at(scene.store, sequence)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo)


def test_a_carried_predecessor_drift_under_an_advanced_head_is_still_a_mismatch(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "lineage-head5.db") as scene:
        completion, _ = _committed(scene)
        _extend_chain(scene.repository, 5)
        assert _prove(_reader(scene.store), completion).mode is HISTORICAL
        _drift_recorded_at(scene.store, 3)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo)


@pytest.mark.parametrize(
    "changes",
    [
        {"idempotency_key": "forged-different-key"},
        {"occurred_at": None},
    ],
)
def test_a_self_consistent_forged_sequence4_row_is_a_source_mismatch(tmp_path, changes):
    with c4b1._attempt_scene(tmp_path, "forged-row.db") as scene:
        completion, _ = _committed(scene)
        genuine = project_sidecar_child_job_specs(completion)[0].checkpoint
        if changes.get("occurred_at") is None:
            changes = dict(
                changes, occurred_at=genuine.occurred_at + timedelta(seconds=1)
            )
        forged = c4c2._rebind(genuine, **changes)
        assert forged != genuine
        _write_checkpoint_row(scene.store, forged)
        # The repository decodes the self-consistent forged row; only
        # the composition's comparison against the genuine source
        # fails closed.
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        assert durable.checkpoints[3] == forged
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _prove(_reader(scene.store), completion)
        _clean(excinfo, forged.checkpoint_id)


def test_a_cross_wired_port_serving_the_wrong_occurrence_fails_closed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crosswired.db") as scene:
        completion, _ = _committed(scene)
        _extend_chain(scene.repository, 5)
        port = _CrossWiredPort(_reader(scene.store), "occ-not-registered")
        with pytest.raises(SidecarParentSequence4ReadRejection):
            prove_sidecar_parent_sequence4_source(port, completion)


# -- 6. parent truths corruption ----------------------------------------------------


def test_a_missing_parent_projection_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-parent.db") as scene:
        _committed(scene)
        c4c2._mutate(tmp_path / "no-parent.db", "DELETE FROM jobs")
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_changed_current_projection_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift.db") as scene:
        _committed(scene)
        c4c2._mutate(
            tmp_path / "drift.db",
            "UPDATE jobs SET runtime_ref = 'drifted-runtime' WHERE job_id = 'job-dr-1'",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_mutated_immutable_parent_field_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "immutable.db") as scene:
        _committed(scene)
        c4c2._mutate(
            tmp_path / "immutable.db",
            "UPDATE jobs SET input_hash = '" + "b" * 64 + "' WHERE job_id = 'job-dr-1'",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_an_immutable_registration_drift_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "regdrift.db") as scene:
        _committed(scene)
        c4c2._mutate(
            tmp_path / "regdrift.db",
            f"UPDATE {OCCURRENCE_TABLE} SET parent_job_fingerprint = '"
            + "e" * 64
            + "' WHERE occurrence_id = 'occ-dr-1'",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_foreign_parent_registration_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign.db") as scene:
        _committed(scene)
        other = c4b1._scheduled_job(job_id="job-dr-2", occurrence_id="occ-dr-2")
        scene.store.job_repository().create(other)
        c4c2._mutate(
            tmp_path / "foreign.db",
            f"UPDATE {OCCURRENCE_TABLE} SET parent_job_id = 'job-dr-2' "
            "WHERE occurrence_id = 'occ-dr-1'",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_non_sidecar_parent_scene_is_present_corruption_not_unavailable(tmp_path):
    # A shape-valid registration whose parent is an initially scheduled
    # non-sidecar DomainJob, with a matching recomputed immutable
    # fingerprint and empty valid event/checkpoint ledgers: every SQL
    # read succeeds and only the frozen scene contract fails, which is
    # present corruption and never an uncertain read outcome.
    path = tmp_path / "nonsidecar.db"
    store = CandidateStore.open(path)
    try:
        other = DomainJob(
            identity=JobIdentity(
                job_id="job-other-1",
                job_type="other.job.type",
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-other-1",
                idempotency_key="idem-other-1",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=c4b1.SCHEDULED_AT,
            deadline_at=c4c2.DEADLINE,
            attempt_count=0,
            max_attempts=3,
            input_ref="runs/run-other/inputs.json",
            input_hash="a" * 64,
            created_at=c4b1.NOW,
        )
        store.job_repository().create(other)
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                f"INSERT INTO {OCCURRENCE_TABLE} (occurrence_id, "
                "occurrence_schema_version, parent_job_id, "
                "parent_job_fingerprint, registered_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    "occ-other-1",
                    1,
                    "job-other-1",
                    daily_review_sidecar_parent_fingerprint(other),
                    format_utc(c4b1.NOW),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(store).read_durable_parent_sequence4_scene("occ-other-1")
        _clean(excinfo)
    finally:
        store.close()


def test_a_missing_parent_event_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-event.db") as scene:
        _committed(scene)
        c4c2._mutate(
            tmp_path / "no-event.db",
            f"DELETE FROM {EVENTS_TABLE} WHERE job_id = 'job-dr-1' AND sequence = 1",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_gapped_parent_event_chain_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "gap.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_event_rows(tmp_path / "gap.db")
        _relax(scene.store, EVENTS_TABLE, _RELAXED_EVENTS_DDL)
        # Drop the anchored first event, keeping the second: the
        # remaining chain is not the exact per-job sequence 1..n.
        for values in rows[1:]:
            scene.store.conn.execute(
                f"INSERT INTO {EVENTS_TABLE} (id, schema_version, job_id, "
                "sequence, idempotency_key, fingerprint, prior_job_json, "
                "command_json, result_json, prior_status, result_status, "
                "prior_attempt_count, result_attempt_count, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (None, *values[1:]),
            )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            reader.read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_conflicting_parent_event_column_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "conflict.db") as scene:
        _committed(scene)
        c4c2._mutate(
            tmp_path / "conflict.db",
            f"UPDATE {EVENTS_TABLE} SET result_status = 'completed' "
            "WHERE job_id = 'job-dr-1' AND sequence = 1",
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


def test_a_duplicate_parent_event_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "dup-ev.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        rows = _reload_genuine_event_rows(tmp_path / "dup-ev.db")
        _relax(scene.store, EVENTS_TABLE, _RELAXED_EVENTS_DDL)
        for values in rows:
            scene.store.conn.execute(
                f"INSERT INTO {EVENTS_TABLE} (id, schema_version, job_id, "
                "sequence, idempotency_key, fingerprint, prior_job_json, "
                "command_json, result_json, prior_status, result_status, "
                "prior_attempt_count, result_attempt_count, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (None, *values[1:]),
            )
        # A duplicate of the first event under a new row id.
        scene.store.conn.execute(
            f"INSERT INTO {EVENTS_TABLE} (id, schema_version, job_id, "
            "sequence, idempotency_key, fingerprint, prior_job_json, "
            "command_json, result_json, prior_status, result_status, "
            "prior_attempt_count, result_attempt_count, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (None, *rows[0][1:]),
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            reader.read_durable_parent_sequence4_scene("occ-dr-1")
        _clean(excinfo)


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


# -- 7. parent lifecycle is observation, never authority ----------------------------


def test_a_reclaimed_parent_is_proven_state_not_ownership(tmp_path):
    path = tmp_path / "reclaim.db"
    with c4b1._attempt_scene(tmp_path, "reclaim.db") as scene:
        completion, _ = _committed(scene)
        c4c2._reclaim_to(
            scene.store,
            OWNER_B,
            suffix="1",
            at=LEASE_UNTIL,
            lease_until=DEADLINE - timedelta(minutes=30),
        )
        before = _counts(path)
        proof = _prove(_reader(scene.store), completion)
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
        c4c2._fail(scene.store)
        before = _counts(path)
        proof = _prove(_reader(scene.store), completion)
        assert proof.mode is CURRENT
        assert proof.parent_status is JobStatus.FAILED
        assert proof.parent_lease_owner is None
        assert proof.parent_lease_until is None
        assert _counts(path) == before


def test_a_completed_parent_keeps_the_genuine_immutable_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "parent-complete.db") as scene:
        completion, _ = _committed(scene)
        c4c2._complete(scene.store)
        proof = _prove(_reader(scene.store), completion)
        assert proof.mode is CURRENT
        assert proof.parent_status is JobStatus.COMPLETED


def test_a_lease_only_renewal_is_proven_state_not_ownership(tmp_path):
    with c4b1._attempt_scene(tmp_path, "renew.db") as scene:
        completion, _ = _committed(scene)
        c4c2._apply(
            scene.store,
            c4c2.JobTransition(
                kind=c4c2.JobTransitionKind.RENEW,
                idempotency_key="renew-1",
                expected_attempt_count=1,
                occurred_at=c4c2.MID_LEASE,
                lease_owner=OWNER_A[0],
                claim_token=OWNER_A[1],
                lease_until=DEADLINE - timedelta(minutes=15),
            ),
        )
        proof = _prove(_reader(scene.store), completion)
        assert proof.mode is CURRENT
        assert proof.parent_status is JobStatus.RUNNING
        assert proof.parent_attempt_count == 1
        assert proof.parent_lease_until == DEADLINE - timedelta(minutes=15)


# -- 8. hostile and malformed scene data ---------------------------------------------


@pytest.mark.parametrize(
    "value",
    [["not", "a", "scene"], "scene-text", 4, None, object()],
)
def test_malformed_present_port_data_is_typed_corruption(tmp_path, value):
    with c4b1._attempt_scene(tmp_path, "hostile-data.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(value), completion)
        _clean(excinfo)


def test_a_hostile_scene_parent_mismatch_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-parent.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        foreign_parent = dataclasses.replace(
            durable.parent_job,
            identity=dataclasses.replace(
                durable.parent_job.identity, idempotency_key="idem-forged"
            ),
        )
        assert foreign_parent != durable.parent_job
        hostile = dataclasses.replace(durable, parent_job=foreign_parent)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_hostile_scene_forged_slot_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-slot.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        genuine = project_sidecar_child_job_specs(completion)[0].checkpoint
        forged = c4c2._rebind(genuine, idempotency_key="hostile-forged-key")
        hostile = dataclasses.replace(
            durable,
            checkpoints=(
                *durable.checkpoints[:3],
                forged,
            ),
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo, forged.checkpoint_id)


def test_a_hostile_scene_short_prefix_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-short.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        hostile = dataclasses.replace(durable, checkpoints=durable.checkpoints[:3])
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_duck_scene_with_an_empty_event_ledger_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "duck-empty.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        assert durable.parent_job.status is JobStatus.RUNNING
        # The copied scene passes every shape fence: an empty event
        # tuple is a legal scene shape. Only the pure transition-chain
        # revalidation over the returned values proves it false for a
        # RUNNING parent, so no proof leaves the composition.
        hostile = dataclasses.replace(durable, transition_events=())
        assert type(hostile) is SidecarParentSequence4DurableScene
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_duck_scene_with_a_truncated_event_ledger_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "duck-trunc.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        # Dropping the START event leaves a CLAIMED head under the
        # RUNNING projection: internally inconsistent, shape-valid.
        hostile = dataclasses.replace(
            durable, transition_events=durable.transition_events[:1]
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_duck_scene_with_a_drifted_parent_recompute_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "duck-fp.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        # A reflectively valid parent snapshot whose immutable input
        # hash differs keeps the stored fingerprint text unchanged:
        # only the fingerprint recompute over the returned values
        # detects the drift.
        drifted_parent = dataclasses.replace(durable.parent_job, input_hash="b" * 64)
        hostile = dataclasses.replace(durable, parent_job=drifted_parent)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_duck_scene_with_a_reforged_event_fingerprint_is_typed_corruption(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "duck-event-fp.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        # Another lowercase 64-hex digest keeps every constructor and
        # the whole chain validator happy — the pure chain check never
        # recomputes a record's own canonical fingerprint — so only the
        # per-record semantic revalidation detects the reforged value.
        first, second = durable.transition_events
        reforged = dataclasses.replace(first, fingerprint="e" * 64)
        hostile = dataclasses.replace(durable, transition_events=(reforged, second))
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo, "e" * 64)


def test_a_duck_scene_with_a_kernel_false_event_result_is_typed_corruption(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "duck-kernel.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        # A recorded result whose occurrence time no kernel replay of
        # the frozen prior/command pair reproduces keeps every frozen
        # constructor, the chain adjacency, and the head intact: only
        # the per-record kernel revalidation detects it.
        first, second = durable.transition_events
        forged_result = dataclasses.replace(
            first.result, occurred_at=first.result.occurred_at + timedelta(seconds=1)
        )
        reforged = dataclasses.replace(first, result=forged_result)
        hostile = dataclasses.replace(durable, transition_events=(reforged, second))
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_duck_scene_with_a_str_subclass_parent_subject_is_typed_corruption(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "duck-impostor.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        # An equal-content str-subclass subject id survives the parent
        # constructor, every equality, the scene fence, and the
        # canonical fingerprint: only the exact nested identity scalar
        # contract detects the impostor.
        identity = durable.parent_job.identity
        impostor = dataclasses.replace(
            identity, subject_id=_StrSub(identity.subject_id)
        )
        assert impostor == identity
        hostile = dataclasses.replace(
            durable,
            parent_job=dataclasses.replace(durable.parent_job, identity=impostor),
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


def test_a_duck_scene_with_a_reforged_head_checkpoint_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "duck-cp-fp.db") as scene:
        completion, _ = _committed(scene)
        _extend_chain(scene.repository, 8)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        assert len(durable.checkpoints) == 8
        # The advanced head's last row is referenced by no later
        # predecessor link, so another valid hex digest beside an
        # intact chain shape passes every chain validator: only the
        # per-record canonical checkpoint revalidation detects it.
        last = durable.checkpoints[-1]
        reforged = dataclasses.replace(last, semantic_fingerprint="e" * 64)
        hostile = dataclasses.replace(
            durable, checkpoints=(*durable.checkpoints[:-1], reforged)
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo, "e" * 64)


class _HostileAttributeScene:
    """A scene value whose every public attribute access raises."""

    def __init__(self, error) -> None:
        object.__setattr__(self, "_error", error)

    def __getattribute__(self, name):
        if name.startswith("_"):
            return object.__getattribute__(self, name)
        raise object.__getattribute__(self, "_error")


def test_a_hostile_scene_attribute_raising_a_typed_secret_is_refixed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-scene.db") as scene:
        completion, _ = _committed(scene)
        # The scene's attribute access raises the composition's own
        # typed corruption class over hostile value-bearing text: the
        # port-supplied exception object never propagates, and the
        # fresh fixed malformed-scene message replaces it.
        hostile = _HostileAttributeScene(
            SidecarParentSequence4ReadCorruption(HOSTILE_TEXT)
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        assert str(excinfo.value) == composition_module._MALFORMED_SCENE_TEXT
        _clean(excinfo)


def test_a_hostile_scene_attribute_raising_whitelisted_text_keeps_it(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-whitelist.db") as scene:
        completion, _ = _committed(scene)
        # Only an exact closed fixed-text whitelist match keeps the
        # distinct message, and even that is a fresh error object with
        # cause and context suppressed.
        hostile = _HostileAttributeScene(
            SidecarParentSequence4ReadCorruption(
                composition_module._SOURCE_MISMATCH_TEXT
            )
        )
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        assert str(excinfo.value) == composition_module._SOURCE_MISMATCH_TEXT
        _clean(excinfo)


def test_a_hostile_scene_attribute_raising_a_generic_error_is_refixed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-generic.db") as scene:
        completion, _ = _committed(scene)
        hostile = _HostileAttributeScene(RuntimeError(HOSTILE_TEXT))
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        assert str(excinfo.value) == composition_module._MALFORMED_SCENE_TEXT
        _clean(excinfo)


def test_a_hostile_fingerprint_mismatch_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-fp.db") as scene:
        completion, _ = _committed(scene)
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        hostile = dataclasses.replace(durable, parent_job_fingerprint="f" * 64)
        with pytest.raises(SidecarParentSequence4ReadCorruption) as excinfo:
            prove_sidecar_parent_sequence4_source(_ServingPort(hostile), completion)
        _clean(excinfo)


# -- 9. read, commit, and rollback uncertainty --------------------------------------


@pytest.mark.parametrize("fail_prefix", ["BEGIN", "SELECT", "COMMIT", "ROLLBACK"])
def test_read_commit_and_rollback_failures_are_one_typed_unavailable(
    tmp_path, fail_prefix
):
    with c4b1._attempt_scene(tmp_path, f"fail-{fail_prefix}.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        real_conn = reader._conn
        if fail_prefix == "ROLLBACK":
            # A rollback failure after an already-classified corruption
            # downgrades to the unavailable category without leaking
            # the prior one.
            c4c2._mutate(
                tmp_path / f"fail-{fail_prefix}.db",
                f"UPDATE {CHECKPOINT_TABLE} SET evidence_json = '{{}}' "
                "WHERE occurrence_id = 'occ-dr-1' AND sequence = 1",
            )
        reader._conn = _FailingConn(real_conn, (fail_prefix,))
        try:
            with pytest.raises(SidecarParentSequence4ReadUnavailable) as excinfo:
                reader.read_durable_parent_sequence4_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_no_durable_write_happens_on_any_read_or_failure_path(tmp_path):
    path = tmp_path / "no-write.db"
    with c4b1._attempt_scene(tmp_path, "no-write.db") as scene:
        completion, _ = _committed(scene)
        reader = _reader(scene.store)
        before = _counts(path)
        assert _prove(reader, completion).mode is CURRENT
        with pytest.raises(SidecarParentSequence4ReadRejection):
            reader.read_durable_parent_sequence4_scene("occ-absent")
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("SELECT",))
        try:
            with pytest.raises(SidecarParentSequence4ReadUnavailable):
                reader.read_durable_parent_sequence4_scene("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert _counts(path) == before


# -- 10. closed value and shape fences ----------------------------------------------

_VALUE_FREE_GUARD_TEXTS = (HOSTILE_TEXT, HOSTILE_SQL_TEXT)


def test_the_scene_constructor_fences_hostile_shapes(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fence.db") as scene:
        durable = _reader(scene.store).read_durable_parent_sequence4_scene("occ-dr-1")
        # ``dataclasses.replace`` reruns the frozen constructor, so
        # every hostile shape rejects at construction with the one
        # fixed value-free fence.
        for hostile_changes in (
            {"occurrence_id": ""},
            {"parent_job_fingerprint": "zz"},
            {"transition_events": ["x"]},
            {"checkpoints": ("not-a-record",)},
            # A later prefix cannot occupy the anchor: the record at
            # position one is not sequence one.
            {"checkpoints": durable.checkpoints[1:]},
        ):
            with pytest.raises(ValueError) as excinfo:
                dataclasses.replace(durable, **hostile_changes)
            for token in _VALUE_FREE_GUARD_TEXTS:
                assert token not in str(excinfo.value)


def test_the_proof_constructor_fences_hostile_shapes(tmp_path):
    with c4b1._attempt_scene(tmp_path, "proof-fence.db") as scene:
        completion, _ = _committed(scene)
        proof = _prove(_reader(scene.store), completion)
        base = {
            "occurrence_id": proof.occurrence_id,
            "mode": proof.mode,
            "checkpoint_head_sequence": proof.checkpoint_head_sequence,
            "parent_status": proof.parent_status,
            "parent_attempt_count": proof.parent_attempt_count,
            "parent_lease_owner": proof.parent_lease_owner,
            "parent_lease_until": proof.parent_lease_until,
        }
        for hostile in (
            {**base, "occurrence_id": " "},
            {**base, "mode": "current_head_sequence_4"},
            {**base, "checkpoint_head_sequence": 3},
            {**base, "checkpoint_head_sequence": 9},
            {**base, "parent_status": "running"},
            {**base, "parent_attempt_count": -1},
            {**base, "parent_lease_owner": None},
            {**base, "parent_lease_until": None},
        ):
            with pytest.raises(ValueError):
                SidecarParentSequence4SourceProof(**hostile)
        # A historical head requires 5..8 and a current head exactly 4.
        with pytest.raises(ValueError):
            SidecarParentSequence4SourceProof(**{**base, "mode": HISTORICAL})
        with pytest.raises(ValueError):
            SidecarParentSequence4SourceProof(
                **{
                    **base,
                    "checkpoint_head_sequence": 6,
                    "mode": CURRENT,
                }
            )
        # Plain-value copy semantics hold.
        assert copy.deepcopy(proof) == proof


# -- 11. closed module and API guards ----------------------------------------------


def test_the_read_repository_public_surface_is_exactly_one_read_method(tmp_path):
    with c4b1._attempt_scene(tmp_path, "surface.db") as scene:
        reader = _reader(scene.store)
        for surface in (SidecarParentSequence4ReadRepository, reader):
            assert {name for name in dir(surface) if not name.startswith("_")} == {
                "read_durable_parent_sequence4_scene"
            }
        source = Path(read_module.__file__).read_text(encoding="utf-8")
        for forbidden in (
            "INSERT INTO",
            "UPDATE ",
            "DELETE FROM",
            "CREATE TABLE",
            "DROP TABLE",
            "BEGIN IMMEDIATE",
            "subprocess",
            "socket",
            "threading",
            "prefect",
            "AUTO_POLYMARKET_DB_PATH",
            "data/trader.db",
        ):
            assert forbidden not in source, forbidden
        assert read_module._EVENT_READ_LIMIT == (SIDECAR_PARENT_EVENT_PROOF_BUDGET + 1)
        assert read_module._CHECKPOINT_READ_LIMIT == 9


def test_the_seam_name_tokens_stay_absent_from_every_surface(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tokens.db") as scene:
        store = scene.store
        surfaces = (
            store.job_repository(),
            store.sidecar_repository(),
            store.child_job_binding_read_repository(),
            store.parent_sequence4_read_repository(),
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
        reader = store.parent_sequence4_read_repository()
        assert type(reader) is SidecarParentSequence4ReadRepository
        assert store.parent_sequence4_read_repository() is reader
    with CandidateStore.open(tmp_path / "factory-2.db"):
        pass
    conn = sqlite3.connect(str(tmp_path / "factory-2.db"), isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        with pytest.raises(V3StoreIdentityError) as excinfo:
            SidecarParentSequence4ReadRepository(
                conn,
                _PARENT_SEQUENCE4_READ_REPOSITORY_CAPABILITY,
            )
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
    memory_conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError):
            SidecarParentSequence4ReadRepository(memory_conn)
    finally:
        memory_conn.close()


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
    composition_path = application_dir / "sidecar_parent_sequence4_proof.py"
    assert _imported_modules(composition_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "trader.application.sidecar_child_job_spec",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_parent_sequence4_read",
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
    read_path = (
        REPO_ROOT / "trader" / "persistence" / ("sidecar_parent_sequence4_read.py")
    )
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
            "sidecar_parent_sequence4_read.py",
        ):
            continue
        assert "sidecar_parent_sequence4_proof" not in source, path
        if path.name != "sidecar_parent_sequence4_read.py":
            assert "sidecar_parent_sequence4_read" not in source, path


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SidecarParentSequence4ProofPort",
        "SidecarParentSequence4SourceMode",
        "SidecarParentSequence4SourceProof",
        "prove_sidecar_parent_sequence4_source",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SIDECAR_PARENT_EVENT_PROOF_BUDGET",
        "SidecarParentSequence4DurableScene",
        "SidecarParentSequence4ReadCorruption",
        "SidecarParentSequence4ReadRejection",
        "SidecarParentSequence4ReadUnavailable",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    assert application.SidecarParentSequence4SourceProof is (
        composition_module.SidecarParentSequence4SourceProof
    )
    assert (
        application.prove_sidecar_parent_sequence4_source
        is composition_module.prove_sidecar_parent_sequence4_source
    )
    assert persistence.SidecarParentSequence4DurableScene is (
        read_module.SidecarParentSequence4DurableScene
    )
    # No writer, registration, replay, or authority surface is added.
    for later_surface in (
        "RegisterSidecarChildBinding",
        "WriteSidecarParentSequence4",
        "ResolveSidecarParentSequence4",
        "ReplaySidecarParentSequence4",
        "MintSidecarParentSequence4",
        "AdmitSidecarChildJob",
        "ExecuteSidecarChildJob",
    ):
        assert not hasattr(application, later_surface), later_surface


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
        for name in vars(SidecarParentSequence4ProofPort)
        if not name.startswith("_")
    ] == ["read_durable_parent_sequence4_scene"]
