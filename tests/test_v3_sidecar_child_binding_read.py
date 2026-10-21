"""Hermetic V3-04V3d3c1 persisted child-binding structural read tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the narrow read-only seam
over the v14 ``daily_review_sidecar_child_job_bindings`` relation: the
repository's one bounded structural row-snapshot read — returned as
one plain immutable untrusted snapshot value with a fixed redacted
repr — and the small application composition that validates the
genuine c4c2 source first, reads strictly by the derived occurrence
id, and then invokes the unchanged d3b pure structural validator. The
genuine predecessor scenes (original and reconciled accepted proofs)
are minted by the unchanged predecessor chain, loaded file-direct from
the focused d3b suite (which itself loads the c4c2/c4c1/c4b3b/c4b2/
c4b1 suites); the persisted binding rows and their child ``jobs``
foreign-key targets are hypothetical test-only SQL fixtures seeded
directly in the isolated store — never a writer, never a
``JobRepository.create`` child, never a dispatched job.

The mandatory acceptance matrix is covered end to end: exact complete
reads of the 42-column values with byte-preserved BLOBs in ordinal
order, zero-row absence over an existing occurrence, the typed
rejection of malformed requests and absent occurrences, one consistent
read view under a competing connection — including a WAL-mode rival
committing between the reader's occurrence read and its bounded
binding read inside one invocation — with concurrent writer changes
never rewriting an observed snapshot, rejection of a 65th row and of
an oversized payload BLOB (1 MiB plus one byte) by a bounded scalar
precheck that never reads beyond 65 rows (proven by a row fence over a
damaged relaxed table) and never materializes an unbounded payload,
with a NULL, zero, or noninteger precheck length classified as typed
corruption,
extra/cross-wired units, partial batches, every BLOB or digest drift,
noncanonical bytes, corrupt d3a scalars, local
occurrence/checkpoint/child-job foreign-key drift, and injected
read/commit/rollback failures as the one dedicated typed
read-unavailable error — raised outside every except handler so no
hostile SQLite text survives a cause, context, or traceback, and a
rollback failure after an already-classified corruption never leaks
the prior category; a present but incomplete, invalid, or malformed
set is typed fixed-text corruption and never ``None`` or a shorter
prefix. The genuine source is validated before the port is touched at
all, so a hostile port attribute can never run or leak for a forged
completion, while hostile port data normalizes to the fixed typed
categories. The structural-only probe proves coherent caller-chosen
policy markers, times, attempts, and input references remain merely
structural data that create no job and no authority, that mutating the
frozen container's exposed untrusted rows changes nothing durable, and
that every durable table count stays unchanged on every read and
failure path. The closed guards prove the d2 no-writer tokens stay
absent from every public surface, the read repository's public surface
is exactly one read method, the snapshot repr stays value-free under
hostile data, the snapshot constructor fences hostile non-string keys
before any hashing can leak, the new modules import only their allowed
dependencies with the d3b codec staying outside persistence, and no
production module imports either new module. No provider, network,
process, credential, V2, or ``data/`` surface is ever touched.
"""

import ast
import copy
import hashlib
import importlib.util
import sqlite3
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.application.sidecar_child_binding_structural_read as composition_module
import trader.persistence.sidecar_child_binding_read as read_module
from trader.application import (
    SidecarChildBindingEvidenceStructure,
    SidecarChildBindingStructuralReadPort,
    read_sidecar_child_binding_structural_evidence,
)
from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpecRejection,
    project_sidecar_child_job_specs,
)
from trader.jobs import JobIdentity, JobSubjectType
from trader.persistence import (
    CandidateStore,
    SidecarChildBindingReadCorruption,
    SidecarChildBindingReadRejection,
    SidecarChildBindingReadUnavailable,
    SidecarChildBindingStructuralRowSnapshot,
    V3StoreIdentityError,
)
from trader.persistence.sidecar_child_binding_read import (
    _CHILD_BINDING_READ_REPOSITORY_CAPABILITY,
    SidecarChildBindingReadRepository,
)

# The focused d3b suite is the single source of the genuine completion
# scene harness and the complete detached-row builder (which itself
# loads the c4c2/c4c1/c4b3b/c4b2/c4b1 suites); loading it file-direct
# keeps this suite synchronized with the real predecessor chain and
# the real 42-column row shape instead of copying either.
_SPEC = importlib.util.spec_from_file_location(
    "focused_d3b_child_binding_read_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_binding_evidence.py",
)
d3b = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(d3b)
c4c2 = d3b.c4c2
c4b1 = d3b.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
BINDING_TABLE = "daily_review_sidecar_child_job_bindings"
NOW = datetime(2026, 10, 13, 9, 0, tzinfo=UTC)
HOSTILE_TEXT = "HOSTILE-sentinel-VALUE-qqq"
HOSTILE_SQL_TEXT = "HOSTILE-sqlite-SENTINEL-text"
JOB_SHA = "a" * 64
SNAPSHOT_REPR = "<untrusted structural child-job binding row snapshot>"


def _clean(excinfo) -> None:
    """Assert neither a cause nor a context carries any value."""

    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    rendered = "".join(
        traceback.format_exception(
            type(excinfo.value), excinfo.value, excinfo.value.__traceback__
        )
    )
    for sentinel in (HOSTILE_TEXT, HOSTILE_SQL_TEXT):
        assert sentinel not in rendered
        assert sentinel not in str(excinfo.value)


#: The exact 42 d3a columns the snapshot must carry.
_EXPECTED_COLUMNS = read_module._BINDING_READ_COLUMNS
assert len(_EXPECTED_COLUMNS) == 42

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

_DURABLE_TABLES = d3b._DURABLE_TABLES


class _StrSub(str):
    """An equal-content exact-type impostor occurrence id."""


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


def _hypothetical_identity(job_id: str, idempotency_key: str) -> JobIdentity:
    """One hypothetical projected-style child identity for fixtures."""

    return JobIdentity(
        job_id=job_id,
        job_type="daily_review.sidecar.child",
        subject_type=JobSubjectType.OCCURRENCE,
        subject_id="occ-dr-1",
        idempotency_key=idempotency_key,
    )


def _seed_child_jobs(conn, identities) -> None:
    """Insert hypothetical child ``jobs`` rows as pure SQL fixtures.

    Shape-valid rows carrying exactly the supplied identities exist
    only as foreign-key targets for the binding fixtures; they are
    never created through a job repository and never claimed to be a
    registered, schedulable, or dispatched child.
    """

    for identity in identities:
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
                identity.job_id,
                identity.job_type,
                identity.subject_type.value,
                identity.subject_id,
                identity.idempotency_key,
                "scheduled",
                d3b.SCHEDULED_AT.isoformat(),
                d3b.DEADLINE_AT.isoformat(),
                0,
                3,
                None,
                None,
                None,
                d3b.DEFAULT_INPUT_REF,
                JOB_SHA,
                None,
                None,
                None,
                None,
                None,
                d3b.CREATED_AT.isoformat(),
                None,
                None,
            ),
        )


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
    ``jobs`` foreign-key targets, inserts the binding rows, and returns
    ``(specs, rows)``.
    """

    specs, rows = d3b._sample_rows(completion, **job_overrides)
    _seed_child_jobs(scene.store.conn, [spec.job_identity for spec in specs])
    _insert_binding_rows(scene.store.conn, rows)
    return specs, rows


def _reader(store: CandidateStore) -> SidecarChildBindingReadRepository:
    return store.child_job_binding_read_repository()


def _occurrence_fingerprint(store: CandidateStore) -> str:
    row = store.conn.execute(
        "SELECT parent_job_fingerprint FROM daily_review_sidecar_occurrences "
        "WHERE occurrence_id = 'occ-dr-1'"
    ).fetchone()
    return row["parent_job_fingerprint"]


class _CountingPort:
    """Test-only counting port over the real read repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls: list[str] = []

    def read_structural_child_job_binding_rows(self, occurrence_id: str):
        self.calls.append(occurrence_id)
        return self._repository.read_structural_child_job_binding_rows(
            occurrence_id,
        )


class _ZeroCallPort:
    """A port whose read must never be reached."""

    def __init__(self) -> None:
        self.calls = 0

    def read_structural_child_job_binding_rows(self, occurrence_id: str):
        self.calls += 1
        raise AssertionError("the read must never be reached")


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

    def __init__(self, conn, limit: int = 65) -> None:
        self._conn = conn
        self._limit = limit

    def execute(self, sql, *args):
        return _RowFenceCursor(self._conn.execute(sql, *args), self._limit)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _MidReadRivalConn:
    """Runs one rival action just before the first binding-table read."""

    def __init__(self, conn, action) -> None:
        self._conn = conn
        self._action = action
        self._fired = False

    def execute(self, sql, *args):
        if not self._fired and "daily_review_sidecar_child_job_bindings" in sql:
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
    """Test-only connection doctoring the bounded length precheck.

    Intercepts exactly the scalar length-precheck statement and yields
    one damaged length row, proving the read classifies a NULL, zero,
    or noninteger present length as typed corruption rather than an
    unexpected read failure.
    """

    def __init__(self, conn, row) -> None:
        self._conn = conn
        self._row = row

    def execute(self, sql, *args):
        if "length(source_payload)" in sql:
            return _DoctoredLengthCursor(self._row)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _HostileKey:
    """A key whose hashing and equality raise once armed."""

    def __init__(self) -> None:
        self.armed = False

    def arm(self) -> None:
        self.armed = True

    def __hash__(self):
        if self.armed:
            raise RuntimeError(HOSTILE_TEXT)
        return 42

    def __eq__(self, other):
        if self.armed:
            raise RuntimeError(HOSTILE_TEXT)
        return self is other


class _HostileGetAttrPort:
    """A port whose attribute access raises hostile text."""

    def __getattr__(self, name):
        raise RuntimeError(HOSTILE_TEXT)


def _counts(path: Path) -> dict:
    return {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}


# -- 1. exact complete structural reads ---------------------------------------------


def test_genuine_scene_reads_the_complete_structural_batch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "happy.db") as scene:
        completion, _ = _committed(scene)
        specs, seeded = _seed_genuine_batch(scene, completion)
        # The scene's durable registration is exactly what the genuine
        # rows bind, so the local occurrence correlation holds.
        occurrence = scene.store.conn.execute(
            "SELECT parent_job_id, parent_job_fingerprint "
            "FROM daily_review_sidecar_occurrences WHERE occurrence_id = "
            "'occ-dr-1'"
        ).fetchone()
        assert specs[0].parent_job_identity.job_id == occurrence["parent_job_id"]
        assert specs[0].parent_job_fingerprint == occurrence["parent_job_fingerprint"]
        snapshot = _reader(scene.store).read_structural_child_job_binding_rows(
            "occ-dr-1",
        )
        assert type(snapshot) is SidecarChildBindingStructuralRowSnapshot
        assert type(snapshot.rows) is tuple
        assert len(snapshot.rows) == 4
        for row, spec, original in zip(snapshot.rows, specs, seeded):
            assert type(row) is dict
            assert set(row) == set(_EXPECTED_COLUMNS)
            assert len(row) == 42
            # Exact 42-column copy in ordinal order with BLOB bytes
            # preserved without coercion.
            assert row["unit_ordinal"] == spec.unit.ordinal
            assert row["spec_id"] == spec.spec_id
            assert row["child_job_id"] == spec.job_identity.job_id
            assert type(row["source_payload"]) is bytes
            assert row["source_payload"] == original["source_payload"]
            assert row["child_input_payload"] == original["child_input_payload"]
            assert row["child_job_snapshot"] == original["child_job_snapshot"]
            assert row["envelope_payload"] == original["envelope_payload"]
            assert row["source_payload_sha256"] == original["source_payload_sha256"]
            assert row["registered_at"] == original["registered_at"]
        assert [row["unit_ordinal"] for row in snapshot.rows] == [1, 2, 3, 4]
        # Every row carries the identical whole-batch source evidence.
        assert len({row["source_payload"] for row in snapshot.rows}) == 1
        assert len({row["batch_unit_count"] for row in snapshot.rows}) == 1
        assert snapshot.rows[0]["batch_unit_count"] == 4


def test_the_snapshot_repr_is_fixed_and_value_free(tmp_path):
    with c4b1._attempt_scene(tmp_path, "repr.db") as scene:
        completion, _ = _committed(scene)
        specs, seeded = _seed_genuine_batch(scene, completion)
        snapshot = _reader(scene.store).read_structural_child_job_binding_rows(
            "occ-dr-1",
        )
        rendered = repr(snapshot)
        assert rendered == SNAPSHOT_REPR
        # No id, handle, ref, digest, or payload byte ever renders.
        for secret in (
            specs[0].spec_id,
            specs[0].unit.unit_id,
            specs[0].accepted_external_handle,
            specs[0].job_identity.job_id,
            seeded[0]["child_input_ref"],
            seeded[0]["source_payload_sha256"],
            HOSTILE_TEXT,
        ):
            assert secret not in rendered
        # The snapshot value's own invariants reject malformed nesting
        # and any non-42-column row mapping with one fixed value-free
        # error.
        for bad_rows in ((), [], (object(),), ("row",), (dict(), dict())):
            with pytest.raises(ValueError) as excinfo:
                SidecarChildBindingStructuralRowSnapshot(rows=bad_rows)
            assert HOSTILE_TEXT not in str(excinfo.value)
        # Copy semantics stay plain values: equal snapshots compare
        # equal and deepcopy round-trips.
        assert snapshot == copy.deepcopy(snapshot)


def test_the_snapshot_constructor_fences_hostile_keys(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-key.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        # One exact 42-key row mapping whose one non-string key is
        # armed to raise during any later hashing or equality: the
        # fenced constructor rejects the shape before any key set is
        # constructed, so no raw hashing error can leak.
        hostile_key = _HostileKey()
        row = {column: None for column in _EXPECTED_COLUMNS}
        del row["binding_id"]
        row[hostile_key] = None
        assert len(row) == 42
        hostile_key.arm()
        with pytest.raises(ValueError) as excinfo:
            SidecarChildBindingStructuralRowSnapshot(rows=(row,))
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        rendered = "".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert HOSTILE_TEXT not in rendered
        assert HOSTILE_TEXT not in str(excinfo.value)
        # The repository read over the genuine batch is unaffected.
        snapshot = _reader(scene.store).read_structural_child_job_binding_rows(
            "occ-dr-1",
        )
        assert len(snapshot.rows) == 4


@pytest.mark.v3_characterization
def test_the_composition_returns_the_plain_d3b_structure(tmp_path):
    with c4b1._attempt_scene(tmp_path, "compose.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        structure = read_sidecar_child_binding_structural_evidence(
            _reader(scene.store),
            completion,
        )
        assert type(structure) is SidecarChildBindingEvidenceStructure
        expected = d3b.validate_sidecar_child_binding_evidence_rows(
            completion,
            copy.deepcopy(seeded),
        )
        assert structure == expected
        assert structure.occurrence_id == "occ-dr-1"
        assert structure.batch_unit_count == 4
        assert [row.unit_ordinal for row in structure.rows] == [1, 2, 3, 4]
        assert copy.deepcopy(structure) == structure


def test_reconciled_accepted_scene_reads_the_same_shape(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion, inventory = _committed_reconciled(scene)
        assert all(proof.reconciliation_history != () for proof in inventory.proofs)
        _seed_genuine_batch(scene, completion)
        structure = read_sidecar_child_binding_structural_evidence(
            _reader(scene.store),
            completion,
        )
        assert structure is not None and structure.batch_unit_count == 4


def test_exact_cardinality_follows_the_unit_set(tmp_path):
    with c4b1._attempt_scene(tmp_path, "single.db", two_work_items=False) as scene:
        inventory = c4c2.c4c1._verify(
            scene.repository,
            scene.spawn_result,
            c4c2.c4c1._accepted_inventory_proofs(scene, count=2),
        )
        completion = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert completion.disposition is c4c2.COMMITTED
        specs, _ = _seed_genuine_batch(scene, completion)
        snapshot = _reader(scene.store).read_structural_child_job_binding_rows(
            "occ-dr-1",
        )
        assert [row["unit_ordinal"] for row in snapshot.rows] == [1, 2]
        assert [row["unit_id"] for row in snapshot.rows] == [
            spec.unit.unit_id for spec in specs
        ]


def test_row_order_in_the_table_is_irrelevant_to_the_snapshot(tmp_path):
    with c4b1._attempt_scene(tmp_path, "order.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(f"DELETE FROM {BINDING_TABLE}")
        _insert_binding_rows(scene.store.conn, list(reversed(seeded)))
        snapshot = _reader(scene.store).read_structural_child_job_binding_rows(
            "occ-dr-1",
        )
        assert [row["unit_ordinal"] for row in snapshot.rows] == [1, 2, 3, 4]
        assert (
            read_sidecar_child_binding_structural_evidence(
                _reader(scene.store),
                completion,
            )
            is not None
        )


# -- 2. absence and request classification ------------------------------------------


def test_zero_rows_over_an_existing_occurrence_is_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent-rows.db") as scene:
        completion, _ = _committed(scene)
        reader = _reader(scene.store)
        assert reader.read_structural_child_job_binding_rows("occ-dr-1") is None
        assert (
            read_sidecar_child_binding_structural_evidence(reader, completion) is None
        )


def test_absent_occurrence_is_a_typed_rejection_not_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent-occ.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarChildBindingReadRejection) as excinfo:
            reader.read_structural_child_job_binding_rows("occ-not-registered")
        assert excinfo.value.__cause__ is None
        assert "occ-not-registered" not in str(excinfo.value)


@pytest.mark.parametrize("bad", ["", "   ", None, 4, _StrSub("occ-dr-1")])
def test_malformed_occurrence_argument_rejects_before_any_sql(tmp_path, bad):
    with c4b1._attempt_scene(tmp_path, "malformed.db") as scene:
        reader = _reader(scene.store)
        real_conn = reader._conn
        # Any SQL execution would fail loudly: the rejection must be
        # raised before the transaction is even begun.
        reader._conn = _FailingConn(real_conn, ("BEGIN",))
        try:
            with pytest.raises(SidecarChildBindingReadRejection) as excinfo:
                reader.read_structural_child_job_binding_rows(bad)
        finally:
            reader._conn = real_conn
        assert excinfo.value.__cause__ is None
        assert HOSTILE_TEXT not in str(excinfo.value)


# -- 3. one consistent read view under a competing connection ------------------------


def test_one_consistent_read_view_under_a_competing_connection(tmp_path):
    path = tmp_path / "competing.db"
    with c4b1._attempt_scene(tmp_path, "competing.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        # One extra shape-valid fifth row plus its hypothetical child
        # jobs foreign-key target, written by a rival connection.
        extra = dict(seeded[0])
        extra.update(
            binding_id="binding-rival-5",
            unit_id="unit-rival-5",
            unit_ordinal=5,
            spec_id="spec-rival-5",
            child_job_id="job-rival-5",
        )
        _seed_child_jobs(
            scene.store.conn,
            [_hypothetical_identity("job-rival-5", "idem-rival-5")],
        )
        rival = CandidateStore.open(path)
        try:
            rival.conn.execute("BEGIN IMMEDIATE")
            _insert_binding_rows(rival.conn, [extra])
            # The reader's single read transaction observes the
            # pre-write snapshot: exactly the four committed rows.
            first = reader.read_structural_child_job_binding_rows("occ-dr-1")
            assert [row["unit_ordinal"] for row in first.rows] == [1, 2, 3, 4]
            rival.conn.execute("COMMIT")
        finally:
            rival.close()
        # The already-observed snapshot is untouched by the later
        # commit, and the next read sees the new durable truth.
        assert [row["unit_ordinal"] for row in first.rows] == [1, 2, 3, 4]
        assert first.rows[0]["source_payload"] == seeded[0]["source_payload"]
        second = reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert [row["unit_ordinal"] for row in second.rows] == [1, 2, 3, 4, 5]


def test_one_read_view_survives_a_mid_read_rival_commit(tmp_path):
    path = tmp_path / "wal.db"
    with c4b1._attempt_scene(tmp_path, "wal.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        # WAL mode: a rival writer may commit while this reader's
        # transaction is open, which is the only way to interleave a
        # durable change between the reader's occurrence read and its
        # bounded binding read inside one invocation.
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
        )
        extra = dict(seeded[0])
        extra.update(
            binding_id="binding-rival-5",
            unit_id="unit-rival-5",
            unit_ordinal=5,
            spec_id="spec-rival-5",
            child_job_id="job-rival-5",
        )
        _seed_child_jobs(
            scene.store.conn,
            [_hypothetical_identity("job-rival-5", "idem-rival-5")],
        )
        fired: list[bool] = []

        def rival_commit() -> None:
            rival = sqlite3.connect(str(path), isolation_level=None)
            try:
                rival.execute("PRAGMA foreign_keys = ON")
                rival.execute("BEGIN IMMEDIATE")
                _insert_binding_rows(rival, [extra])
                rival.execute("COMMIT")
            finally:
                rival.close()
            fired.append(True)

        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(real_conn, rival_commit)
        try:
            snapshot = reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            reader._conn = real_conn
        # The rival really committed between the occurrence read and
        # the bounded binding read, and the reader's one transaction
        # still observed the earlier coherent four-row snapshot.
        assert fired == [True]
        assert [row["unit_ordinal"] for row in snapshot.rows] == [1, 2, 3, 4]
        assert snapshot.rows[0]["source_payload"] == seeded[0]["source_payload"]
        # The next read — a new transaction and snapshot — sees the
        # rival's committed truth.
        second = reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert [row["unit_ordinal"] for row in second.rows] == [1, 2, 3, 4, 5]


# -- 4. the bounded read and the local foreign-key checks ----------------------------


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


#: A relaxed rebuild of the binding relation for out-of-contract row
#: counts and missing foreign-key targets: identical 42 columns and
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


def _relax_binding_table(store: CandidateStore) -> None:
    store.conn.execute(f"DROP TABLE {BINDING_TABLE}")
    store.conn.execute(_RELAXED_BINDING_DDL)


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
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(
                _reader(scene.store),
                completion,
            )


@pytest.mark.parametrize(
    "doctored",
    [
        (1, None, 10, 10, 10),
        (1, 0, 10, 10, 10),
        (1, "10", 10, 10, 10),
    ],
)
def test_a_malformed_precheck_length_is_typed_corruption(tmp_path, doctored):
    # A NULL, zero, or noninteger present length under a damaged table
    # is typed corruption, never an unexpected read failure or absence.
    with c4b1._attempt_scene(tmp_path, "doctored-length.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _DoctoredLengthConn(real_conn, doctored)
        try:
            with pytest.raises(SidecarChildBindingReadCorruption):
                reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            reader._conn = real_conn


def test_the_sixty_fifth_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversized.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        for ordinal in range(1, 66):
            _insert_binding_rows(
                scene.store.conn,
                [
                    _fixture_row(
                        binding_id=f"binding-fx-{ordinal}",
                        unit_id=f"unit-fx-{ordinal}",
                        unit_ordinal=ordinal,
                        spec_id=f"spec-fx-{ordinal}",
                    )
                ],
            )
        with pytest.raises(SidecarChildBindingReadCorruption) as excinfo:
            reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert excinfo.value.__cause__ is None
        assert "binding-fx" not in str(excinfo.value)


@pytest.mark.parametrize("row_count", [65, 100])
def test_the_bounded_precheck_never_reads_beyond_the_row_bound(tmp_path, row_count):
    # A damaged relaxed table carrying more rows than the frozen batch
    # bound: the bounded scalar precheck must stop at 65 fetched rows
    # and reject the 65th row before any payload is materialized. The
    # row fence fails the test if any single statement ever yields
    # more than 65 rows.
    with c4b1._attempt_scene(tmp_path, f"fence-{row_count}.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        for ordinal in range(1, row_count + 1):
            _insert_binding_rows(
                scene.store.conn,
                [
                    _fixture_row(
                        binding_id=f"binding-fx-{ordinal}",
                        unit_id=f"unit-fx-{ordinal}",
                        unit_ordinal=ordinal,
                        spec_id=f"spec-fx-{ordinal}",
                    )
                ],
            )
        real_conn = reader._conn
        reader._conn = _RowFenceConn(real_conn, limit=65)
        try:
            with pytest.raises(SidecarChildBindingReadCorruption):
                reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            reader._conn = real_conn


def test_a_missing_child_jobs_target_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-child.db") as scene:
        completion, _ = _committed(scene)
        checkpoint = project_sidecar_child_job_specs(completion)[0].checkpoint
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        _insert_binding_rows(
            scene.store.conn,
            [
                _fixture_row(
                    source_checkpoint_id=checkpoint.checkpoint_id,
                    source_checkpoint_fingerprint=checkpoint.semantic_fingerprint,
                    parent_job_fingerprint=_occurrence_fingerprint(scene.store),
                    child_job_id="job-that-does-not-exist",
                )
            ],
        )
        with pytest.raises(SidecarChildBindingReadCorruption):
            reader.read_structural_child_job_binding_rows("occ-dr-1")


def test_a_missing_checkpoint_target_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-checkpoint.db") as scene:
        _committed(scene)
        reader = _reader(scene.store)
        _relax_binding_table(scene.store)
        _insert_binding_rows(
            scene.store.conn,
            [
                _fixture_row(
                    source_checkpoint_id="ckpt-that-does-not-exist",
                    parent_job_fingerprint=_occurrence_fingerprint(scene.store),
                )
            ],
        )
        with pytest.raises(SidecarChildBindingReadCorruption):
            reader.read_structural_child_job_binding_rows("occ-dr-1")


# -- 5. present invalid sets are corruption, never absence or a prefix ---------------


def test_partial_batch_is_typed_corruption_never_a_prefix(tmp_path):
    with c4b1._attempt_scene(tmp_path, "partial.db") as scene:
        completion, _ = _committed(scene)
        specs, _ = _seed_genuine_batch(scene, completion)
        # Drop the ordinal-2 row: the repository still copies the three
        # present rows, and the composition classifies the incomplete
        # present set as typed corruption — never None, never a prefix.
        scene.store.conn.execute(f"DELETE FROM {BINDING_TABLE} WHERE unit_ordinal = 2")
        reader = _reader(scene.store)
        snapshot = reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert len(snapshot.rows) == 3
        with pytest.raises(SidecarChildBindingReadCorruption) as excinfo:
            read_sidecar_child_binding_structural_evidence(reader, completion)
        assert excinfo.value.__cause__ is None
        rendered = str(excinfo.value)
        for secret in (specs[1].spec_id, specs[1].unit.unit_id, HOSTILE_TEXT):
            assert secret not in rendered


def test_extra_unit_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "extra.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        extra = dict(seeded[0])
        extra.update(
            binding_id="binding-extra-5",
            unit_id="unit-extra-5",
            unit_ordinal=5,
            spec_id="spec-extra-5",
            child_job_id="job-extra-5",
        )
        _seed_child_jobs(
            scene.store.conn,
            [_hypothetical_identity("job-extra-5", "idem-extra-5")],
        )
        _insert_binding_rows(scene.store.conn, [extra])
        reader = _reader(scene.store)
        snapshot = reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert len(snapshot.rows) == 5
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(reader, completion)


def test_cross_wired_ordinals_are_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crosswired.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        # Cross-wire the ordinals of the first two rows through one
        # free intermediate ordinal, so every single UPDATE satisfies
        # the unique (occurrence, ordinal) edge: the bytes each row
        # carries still bind the other row's ordinal.
        conn = scene.store.conn
        conn.execute(
            f"UPDATE {BINDING_TABLE} SET unit_ordinal = 9 WHERE unit_ordinal = 1"
        )
        conn.execute(
            f"UPDATE {BINDING_TABLE} SET unit_ordinal = 1 WHERE unit_ordinal = 2"
        )
        conn.execute(
            f"UPDATE {BINDING_TABLE} SET unit_ordinal = 2 WHERE unit_ordinal = 9"
        )
        reader = _reader(scene.store)
        snapshot = reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert [row["unit_ordinal"] for row in snapshot.rows] == [1, 2, 3, 4]
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(reader, completion)


@pytest.mark.parametrize(
    "key,digest_key",
    [
        ("source_payload", "source_payload_sha256"),
        ("child_input_payload", "child_input_payload_sha256"),
        ("child_job_snapshot", "child_job_fingerprint"),
        ("envelope_payload", "envelope_fingerprint"),
    ],
)
def test_every_payload_byte_or_digest_drift_is_typed_corruption(
    tmp_path,
    key,
    digest_key,
):
    with c4b1._attempt_scene(tmp_path, "drift.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        conn = scene.store.conn
        blob = bytearray(seeded[0][key])
        blob[-1] ^= 0x01
        conn.execute(
            f"UPDATE {BINDING_TABLE} SET {key} = ?, {digest_key} = ? "
            "WHERE unit_ordinal = 1",
            (bytes(blob), hashlib.sha256(bytes(blob)).hexdigest()),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(reader, completion)


@pytest.mark.parametrize(
    "blob",
    [
        b'{"$schema": "spaced.json"}',
        b'\xef\xbb\xbf{"$schema":"bom.json"}',
        b' {"$schema":"leading.json"}',
    ],
)
def test_noncanonical_bytes_are_typed_corruption(tmp_path, blob):
    with c4b1._attempt_scene(tmp_path, "noncanonical.db") as scene:
        completion, _ = _committed(scene)
        _, seeded = _seed_genuine_batch(scene, completion)
        conn = scene.store.conn
        conn.execute(
            f"UPDATE {BINDING_TABLE} SET source_payload = ?, "
            "source_payload_sha256 = ? WHERE unit_ordinal = 1",
            (blob, hashlib.sha256(blob).hexdigest()),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(reader, completion)


def test_corrupt_d3a_scalar_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scalar.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET child_max_attempts = 9 WHERE unit_ordinal = 1"
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(reader, completion)


@pytest.mark.parametrize(
    "column,value",
    [
        ("source_checkpoint_fingerprint", "e" * 64),
        ("parent_job_fingerprint", "e" * 64),
    ],
)
def test_local_identity_drift_is_typed_corruption(tmp_path, column, value):
    with c4b1._attempt_scene(tmp_path, "fk-drift.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET {column} = ? WHERE unit_ordinal = 1",
            (value,),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarChildBindingReadCorruption) as excinfo:
            reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert value not in str(excinfo.value)
        assert excinfo.value.__cause__ is None


def test_retargeted_checkpoint_reference_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "retarget.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        # The genuine sequence-3 SPAWN INTENT row of the same occurrence
        # exists, so the foreign key holds, but its identity does not
        # equal the row's sequence-4 copies.
        intent_id = scene.store.conn.execute(
            "SELECT checkpoint_id FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = 'occ-dr-1' AND sequence = 3"
        ).fetchone()[0]
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET source_checkpoint_id = ? "
            "WHERE unit_ordinal = 1",
            (intent_id,),
        )
        with pytest.raises(SidecarChildBindingReadCorruption):
            _reader(scene.store).read_structural_child_job_binding_rows("occ-dr-1")


# -- 6. failure injection -----------------------------------------------------------


@pytest.mark.parametrize("fail_prefix", ["SELECT", "COMMIT"])
def test_injected_read_and_commit_failures_are_read_unavailable(tmp_path, fail_prefix):
    with c4b1._attempt_scene(tmp_path, f"inject-{fail_prefix}.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, (fail_prefix,))
        try:
            with pytest.raises(SidecarChildBindingReadUnavailable) as excinfo:
                read_sidecar_child_binding_structural_evidence(reader, completion)
        finally:
            reader._conn = real_conn
        # Neither a cause nor a context carries the hostile SQLite
        # text: the fixed unavailable error is raised outside every
        # except handler.
        _clean(excinfo)
        # The failed read changed nothing and left the store readable.
        structure = read_sidecar_child_binding_structural_evidence(
            reader,
            completion,
        )
        assert structure is not None and structure.batch_unit_count == 4


def test_a_rollback_failure_never_leaks_the_prior_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rollback-corrupt.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(
            f"UPDATE {BINDING_TABLE} SET parent_job_fingerprint = ? "
            "WHERE unit_ordinal = 1",
            ("e" * 64,),
        )
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("ROLLBACK",))
        try:
            # The occurrence drift is corruption, but the cleanup of
            # that classified failure itself fails: the one honest
            # answer is the dedicated read-unavailable error, never
            # the corruption category and never absence, and no
            # hostile rollback text survives a cause or context.
            with pytest.raises(SidecarChildBindingReadUnavailable) as excinfo:
                reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_a_rollback_failure_on_an_unexpected_error_is_unavailable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rollback-error.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("SELECT", "ROLLBACK"))
        try:
            with pytest.raises(SidecarChildBindingReadUnavailable) as excinfo:
                reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            reader._conn = real_conn
        _clean(excinfo)


def test_sqlite_lock_failure_is_typed_read_unavailable(tmp_path):
    path = tmp_path / "locked.db"
    with c4b1._attempt_scene(tmp_path, "locked.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        scene.store.conn.execute("PRAGMA busy_timeout = 0")
        rival = sqlite3.connect(str(path), isolation_level=None)
        try:
            rival.execute("BEGIN EXCLUSIVE")
            with pytest.raises(SidecarChildBindingReadUnavailable):
                reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            rival.execute("ROLLBACK")
            rival.close()
            scene.store.conn.execute("PRAGMA busy_timeout = 5000")
        assert (
            read_sidecar_child_binding_structural_evidence(reader, completion)
            is not None
        )


# -- 7. the genuine source alone scopes the read -------------------------------------


def test_zero_write_dispositions_reject_before_any_port_call(tmp_path):
    with c4b1._attempt_scene(tmp_path, "zero-write.db") as scene:
        inventory = c4c2._mixed_inventory(scene)
        result = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert result.disposition is not c4c2.COMMITTED
        port = _ZeroCallPort()
        with pytest.raises(SidecarChildJobSpecRejection):
            read_sidecar_child_binding_structural_evidence(port, result)
        assert port.calls == 0


@pytest.mark.parametrize("bad", [None, object(), "completion", 4])
def test_non_completion_sources_reject_before_any_port_call(bad):
    port = _ZeroCallPort()
    with pytest.raises(SidecarChildJobSpecRejection):
        read_sidecar_child_binding_structural_evidence(port, bad)
    assert port.calls == 0


def test_the_genuine_source_derives_the_occurrence_never_the_caller(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scope.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        port = _CountingPort(_reader(scene.store))
        structure = read_sidecar_child_binding_structural_evidence(port, completion)
        assert structure is not None
        # Exactly one read, scoped strictly to the derived occurrence.
        assert port.calls == ["occ-dr-1"]


def test_a_port_without_the_read_method_is_a_malformed_request(tmp_path):
    with c4b1._attempt_scene(tmp_path, "port.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(TypeError) as excinfo:
            read_sidecar_child_binding_structural_evidence(object(), completion)
        _clean(excinfo)


def test_a_hostile_port_is_never_touched_for_a_forged_completion(tmp_path):
    # The genuine source is validated before the port is touched at
    # all: the hostile attribute access never runs, so it can never
    # observe, mutate, or leak for a non-genuine completion.
    with c4b1._attempt_scene(tmp_path, "forged-port.db") as scene:
        inventory = c4c2._mixed_inventory(scene)
        result = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert result.disposition is not c4c2.COMMITTED
        with pytest.raises(SidecarChildJobSpecRejection) as excinfo:
            read_sidecar_child_binding_structural_evidence(
                _HostileGetAttrPort(), result
            )
        assert HOSTILE_TEXT not in str(excinfo.value)


def test_hostile_port_attribute_access_normalizes_to_the_typed_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-attr.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(TypeError) as excinfo:
            read_sidecar_child_binding_structural_evidence(
                _HostileGetAttrPort(), completion
            )
        # The fixed typed rejection carries neither a cause nor a
        # context: the hostile property error never survives.
        _clean(excinfo)


def test_the_port_read_failures_keep_their_typed_categories(tmp_path):
    class _RejectingPort:
        def read_structural_child_job_binding_rows(self, occurrence_id: str):
            raise SidecarChildBindingReadRejection("fixed rejection text")

    class _UnavailablePort:
        def read_structural_child_job_binding_rows(self, occurrence_id: str):
            raise SidecarChildBindingReadUnavailable("fixed unavailable text")

    with c4b1._attempt_scene(tmp_path, "categories.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(SidecarChildBindingReadRejection):
            read_sidecar_child_binding_structural_evidence(_RejectingPort(), completion)
        with pytest.raises(SidecarChildBindingReadUnavailable):
            read_sidecar_child_binding_structural_evidence(
                _UnavailablePort(), completion
            )


class _HostileRowsSnapshot:
    """A snapshot impostor whose rows access raises hostile text."""

    @property
    def rows(self):
        raise RuntimeError(HOSTILE_TEXT)


class _MalformedPorts:
    """Ports returning malformed present data instead of a snapshot."""

    def __init__(self, value) -> None:
        self._value = value

    def read_structural_child_job_binding_rows(self, occurrence_id: str):
        return self._value


@pytest.mark.parametrize(
    "value",
    [
        ["not", "a", "snapshot"],
        _HostileRowsSnapshot(),
        "snapshot-text",
        4,
    ],
)
def test_malformed_present_port_data_is_typed_corruption(tmp_path, value):
    with c4b1._attempt_scene(tmp_path, "hostile-port.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(SidecarChildBindingReadCorruption) as excinfo:
            read_sidecar_child_binding_structural_evidence(
                _MalformedPorts(value),
                completion,
            )
        # The normalized corruption carries neither a cause nor a
        # context: the hostile rows access never survives.
        _clean(excinfo)


# -- 8. structural data only: no authority, no write ---------------------------------


def test_coherent_caller_chosen_values_stay_structural_data(tmp_path):
    path = tmp_path / "structural.db"
    with c4b1._attempt_scene(tmp_path, "structural.db") as scene:
        completion, _ = _committed(scene)
        policy = "caller.chosen.policy.marker"
        _seed_genuine_batch(
            scene,
            completion,
            policy=policy,
            policy_version=5,
            input_ref="runs/run-other/inputs/unit.json",
            max_attempts=7,
            created_at=NOW,
            scheduled_at=NOW + timedelta(minutes=5),
            deadline_at=NOW + timedelta(hours=2),
        )
        after_seeding = _counts(path)
        assert after_seeding[BINDING_TABLE] == 4
        reader = _reader(scene.store)
        structure = read_sidecar_child_binding_structural_evidence(
            reader,
            completion,
        )
        assert structure is not None
        # The caller-chosen coherent values are carried as plain
        # structural data and authorize nothing.
        assert structure.rows[0].policy_contract == policy
        assert structure.rows[0].policy_contract_version == 5
        assert structure.rows[0].child_max_attempts == 7
        assert structure.rows[0].child_input_ref == ("runs/run-other/inputs/unit.json")
        assert structure.rows[0].child_created_at == NOW.isoformat()
        assert (
            structure.rows[0].child_scheduled_at
            == (NOW + timedelta(minutes=5)).isoformat()
        )
        # No durable table changed across the read and validation, and
        # no child DomainJob was created by the read: the jobs count
        # holds at the seeded fixture targets.
        job_count = c4c2._row_count(path, "jobs")
        read_sidecar_child_binding_structural_evidence(reader, completion)
        assert c4c2._row_count(path, "jobs") == job_count
        assert _counts(path) == after_seeding


def test_mutating_the_exposed_snapshot_changes_nothing_durable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "mutate.db") as scene:
        completion, _ = _committed(scene)
        specs, seeded = _seed_genuine_batch(scene, completion)
        reader = _reader(scene.store)
        snapshot = reader.read_structural_child_job_binding_rows("occ-dr-1")
        # The container is frozen over mutable untrusted row data:
        # mutating an exposed row mapping is plain local tampering —
        # it changes no durable row, proves nothing about any later
        # read, and grants no authority.
        # Plain assignment to the frozen container's field rejects.
        with pytest.raises((AttributeError, TypeError)):
            snapshot.rows = ("tampered",)
        snapshot.rows[0]["unit_ordinal"] = 99
        snapshot.rows[0]["source_payload"] = b"tampered-bytes"
        snapshot.rows[0]["accepted_external_handle"] = HOSTILE_TEXT
        fresh = reader.read_structural_child_job_binding_rows("occ-dr-1")
        assert [row["unit_ordinal"] for row in fresh.rows] == [1, 2, 3, 4]
        assert fresh.rows[0]["source_payload"] == seeded[0]["source_payload"]
        assert fresh.rows[0]["accepted_external_handle"] == (
            specs[0].accepted_external_handle
        )
        stored = scene.store.conn.execute(
            f"SELECT unit_ordinal, source_payload FROM {BINDING_TABLE} "
            "WHERE unit_ordinal = 1"
        ).fetchone()
        assert stored["unit_ordinal"] == 1
        assert stored["source_payload"] == seeded[0]["source_payload"]


def test_no_durable_write_happens_on_any_read_or_failure_path(tmp_path):
    path = tmp_path / "no-write.db"
    with c4b1._attempt_scene(tmp_path, "no-write.db") as scene:
        completion, _ = _committed(scene)
        _seed_genuine_batch(scene, completion)
        scene.store.conn.execute(f"DELETE FROM {BINDING_TABLE} WHERE unit_ordinal = 3")
        reader = _reader(scene.store)
        before = _counts(path)
        with pytest.raises(SidecarChildBindingReadCorruption):
            read_sidecar_child_binding_structural_evidence(reader, completion)
        with pytest.raises(SidecarChildBindingReadRejection):
            reader.read_structural_child_job_binding_rows("occ-absent")
        real_conn = reader._conn
        reader._conn = _FailingConn(real_conn, ("SELECT",))
        try:
            with pytest.raises(SidecarChildBindingReadUnavailable):
                reader.read_structural_child_job_binding_rows("occ-dr-1")
        finally:
            reader._conn = real_conn
        assert _counts(path) == before


# -- 9. closed module and API guards ------------------------------------------------


def test_the_read_repository_public_surface_is_exactly_one_read_method(tmp_path):
    with c4b1._attempt_scene(tmp_path, "surface.db") as scene:
        reader = _reader(scene.store)
        for surface in (SidecarChildBindingReadRepository, reader):
            assert {name for name in dir(surface) if not name.startswith("_")} == {
                "read_structural_child_job_binding_rows"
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


def test_the_d2_seam_tokens_stay_absent_from_every_surface(tmp_path):
    # V3-04V3d4c2 deliberately added the one registration writer,
    # constructed by the store factory per open and reachable only
    # through the private ``_child_registration_repository`` field
    # consumed by the one application registration seam; every public
    # surface — repositories, store instance, and the CandidateStore
    # class — stays free of the seam tokens.
    with c4b1._attempt_scene(tmp_path, "tokens.db") as scene:
        store = scene.store
        surfaces = (
            store.job_repository(),
            store.sidecar_repository(),
            store.child_job_binding_read_repository(),
            store._child_registration_repository,
        )
        for surface in surfaces:
            for name in dir(surface):
                if name.startswith("_"):
                    continue
                for token in _SEAM_NAME_TOKENS:
                    assert token not in name, (name, token)
        for surface in (store, type(store)):
            for name in dir(surface):
                if name.startswith("_"):
                    continue
                for token in _SEAM_NAME_TOKENS:
                    assert token not in name, (name, token)


def test_the_store_factory_and_constructor_fail_closed(tmp_path):
    with CandidateStore.open(tmp_path / "factory.db") as store:
        reader = store.child_job_binding_read_repository()
        assert type(reader) is SidecarChildBindingReadRepository
        assert store.child_job_binding_read_repository() is reader
    with CandidateStore.open(tmp_path / "factory-2.db"):
        pass
    conn = sqlite3.connect(str(tmp_path / "factory-2.db"), isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        with pytest.raises(V3StoreIdentityError) as excinfo:
            SidecarChildBindingReadRepository(
                conn,
                _CHILD_BINDING_READ_REPOSITORY_CAPABILITY,
            )
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
    memory_conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError):
            SidecarChildBindingReadRepository(memory_conn)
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
    composition_path = application_dir / "sidecar_child_binding_structural_read.py"
    assert _imported_modules(composition_path) == {
        "__future__",
        "typing",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_job_spec",
        "trader.persistence.errors",
        "trader.persistence.sidecar_child_binding_read",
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
    read_path = REPO_ROOT / "trader" / "persistence" / "sidecar_child_binding_read.py"
    assert _imported_modules(read_path) == {
        "__future__",
        "dataclasses",
        "sqlite3",
        "trader.persistence.errors",
        "trader.persistence.schema",
    }


def test_the_d3b_codec_module_stays_outside_persistence():
    # The d3b pure-module import boundary is preserved: the persistence
    # read module must not import (or mention) the pure codec.
    read_source = Path(read_module.__file__).read_text(encoding="utf-8")
    assert "sidecar_child_binding_evidence" not in read_source
    assert "validate_sidecar_child_binding_evidence_rows" not in read_source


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
            "sidecar_child_binding_read.py",
        ):
            continue
        assert "sidecar_child_binding_structural_read" not in source, path
        if path.name != "sidecar_child_binding_read.py":
            assert "sidecar_child_binding_read" not in source, path


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SidecarChildBindingStructuralReadPort",
        "read_sidecar_child_binding_structural_evidence",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SidecarChildBindingReadCorruption",
        "SidecarChildBindingReadRejection",
        "SidecarChildBindingReadUnavailable",
        "SidecarChildBindingStructuralRowSnapshot",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    assert application.SidecarChildBindingStructuralReadPort is (
        composition_module.SidecarChildBindingStructuralReadPort
    )
    assert (
        application.read_sidecar_child_binding_structural_evidence
        is composition_module.read_sidecar_child_binding_structural_evidence
    )
    assert persistence.SidecarChildBindingStructuralRowSnapshot is (
        read_module.SidecarChildBindingStructuralRowSnapshot
    )
    # No writer, registration, or resolver surface is added.
    for later_surface in (
        "RegisterSidecarChildBinding",
        "WriteSidecarChildBinding",
        "ResolveSidecarChildBinding",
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
        for name in vars(SidecarChildBindingStructuralReadPort)
        if not name.startswith("_")
    ] == ["read_structural_child_job_binding_rows"]
