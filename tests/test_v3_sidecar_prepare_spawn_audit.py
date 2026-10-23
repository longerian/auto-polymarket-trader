"""V3-04V3e1a occurrence-scoped PREPARE/SPAWN evidence audit tests.

Exercises the frozen contract of
``docs/architecture/2026-10-23-v3-04v3e1a-occurrence-scoped-prepare-
spawn-audit-plan.md`` over both new surfaces — the read-only durable
prepare/spawn audit scene repository seam
(:mod:`trader.persistence.sidecar_prepare_spawn_audit_read`) and the
read-only application audit composition
(:mod:`trader.application.sidecar_prepare_spawn_audit`) — against real
isolated V3 stores built through the genuine predecessor chain
(register → claim/start → sequence-1 intent → genuine c2b manifest
acceptance → genuine c3b/c3c → genuine c4a → genuine c4b1/c4b2/c4b3b/
c4c1/c4c2), plus out-of-contract rows, hostile connections, hostile
ports, doctored scene values, and one mid-read rival commit.

The closed classification vocabulary is pinned exactly: a valid
registered occurrence with a genuinely absent manifest row is
``MISSING_PLAN`` in both of its shapes — the valid sequence-1 PREPARE
INTENT prefix and, per the Codex scope correction, the valid empty
checkpoint prefix of an occurrence whose PREPARE has not yet emitted
its intent, with expected tasks unknown either way; a validated
manifest deriving tasks
without the validated sequence-4 SPAWN COMPLETED boundary — including
zero observed spawn units — is ``EXPECTED_SPAWN_MISSING``; an exact
valid SPAWN COMPLETED boundary — the frozen c3c/c4a/c4c2 mint tuples
with the c4a spawn descriptor independently re-derived from the read
view's own manifest through the existing pure c4a derivation
contracts — is
``SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN``
(the Codex exact-diff review revision: deliberately weaker than a
presence claim, because the c4c1 terminal-inventory pair stays
carried opaque) and never GREEN, complete, successful, or permission
to continue; a strictly valid empty work-items plan is
``ZERO_EXPECTED_TASKS``, an observation and never a success;
SQL/transaction uncertainty is ``READ_UNAVAILABLE``;
and every present corruption — a corrupt or duplicated manifest row, a
checkpoint prefix shorter than the sequence-1 boundary, a chain that
advanced past the manifest-acceptance boundary without its manifest
row, SPAWN checkpoint evidence linked to another manifest, a
re-fingerprinted forged sequence-3/sequence-4 evidence tuple, a spawn
descriptor over a missing task, an extra
or duplicate spawn unit, malformed or cross-wired rows, and over-budget
histories — is ``CORRUPT_OR_UNSUPPORTED``, never downgraded to
absence. Expected work comes only from the strictly persisted c3c1
manifest; no caller expected count, LLM, provider, or c4c2 completion
is ever an anchor, and the missing-SPAWN case is observed without
requiring a genuine completion to detect its absence. No id, handle,
ref, digest, payload, SQL, or hostile exception text ever escapes
into an error, repr, or chained context; multi-row reads iterate the
cursor bounded and never call ``fetchall``. Closed guards prove the two
new modules import only their allowed dependencies, no production
module imports either new module, the repository's public surface is
exactly one read method, the store factory and private capability
fail closed, and no writer, registration, replay, alert, or authority
surface is added. No provider, network, process, credential, V2, or
``data/`` surface is ever touched; every store lives under
``tmp_path``.
"""

import ast
import dataclasses
import hashlib
import importlib.util
import inspect
import sqlite3
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import trader.application.sidecar_prepare_spawn_audit as composition_module
import trader.persistence.sidecar_prepare_spawn_audit_read as read_module
from trader.application import (
    SidecarPrepareSpawnAuditClassification,
    SidecarPrepareSpawnAuditObservation,
    audit_sidecar_prepare_spawn_evidence,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarPrepareManifest,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarEvidenceRef,
    SidecarPhase,
    derive_sidecar_prepare_manifest_id,
    sidecar_prepare_manifest_payload,
)
from trader.persistence import (
    SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET,
    SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS,
    CandidateStore,
    SidecarPrepareSpawnAuditReadCorruption,
    SidecarPrepareSpawnAuditReadRejection,
    SidecarPrepareSpawnAuditReadUnavailable,
)
from trader.persistence.serialization import canonical_json, sha256_hex
from trader.persistence.sidecar_checkpoint import (
    derive_sidecar_checkpoint_id,
    encode_sidecar_evidence,
    sidecar_checkpoint_semantic_fingerprint,
)
from trader.persistence.sidecar_prepare_manifest import (
    sidecar_prepare_manifest_row,
)

# The focused c4c2 suite is the single source of the genuine committed
# SPAWN scene harness (which itself loads the c4c1/c4b3b/c4b2/c4b1
# chain); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying its scaffolding.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_prepare_spawn_audit_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT_TABLE = "daily_review_sidecar_checkpoints"
MANIFEST_TABLE = "daily_review_sidecar_prepare_manifests"
SPAWN_ATTEMPT_TABLE = "daily_review_sidecar_spawn_attempt_requests"
HOSTILE_TEXT = "HOSTILE-sentinel-VALUE-qqq"
HOSTILE_SQL_TEXT = "HOSTILE-sqlite-SENTINEL-text"
SCENE_REPR = "<durable prepare/spawn audit read scene>"
OBSERVATION_REPR = "<sidecar prepare/spawn evidence audit observation>"
OWNER_A = c4b1.OWNER_A
MID_LEASE = c4b1.MID_LEASE
ACCEPTED_AT = c4b1.ACCEPTED_AT
SHA_A = c4b1.SHA_A

MISSING_PLAN = SidecarPrepareSpawnAuditClassification.MISSING_PLAN
SPAWN_MISSING = SidecarPrepareSpawnAuditClassification.EXPECTED_SPAWN_MISSING
SPAWN_PRESENT = (
    SidecarPrepareSpawnAuditClassification
    .SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN
)
ZERO_TASKS = SidecarPrepareSpawnAuditClassification.ZERO_EXPECTED_TASKS
READ_UNAVAILABLE = (
    SidecarPrepareSpawnAuditClassification.READ_UNAVAILABLE
)
CORRUPT = SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED

_THE_CLASSIFICATION_VOCABULARY = frozenset(
    {
        MISSING_PLAN,
        SPAWN_MISSING,
        SPAWN_PRESENT,
        ZERO_TASKS,
        READ_UNAVAILABLE,
        CORRUPT,
    }
)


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


def _clean_observation(observation) -> None:
    """Assert the classification vocabulary and the fixed repr."""

    assert observation.classification in _THE_CLASSIFICATION_VOCABULARY
    assert repr(observation) == OBSERVATION_REPR
    rendered = repr(observation) + str(observation.classification)
    assert HOSTILE_TEXT not in rendered
    assert HOSTILE_SQL_TEXT not in rendered


def _reader(store: CandidateStore):
    return store.prepare_spawn_audit_read_repository()


def _audit(reader, occurrence_id: str = "occ-dr-1"):
    return audit_sidecar_prepare_spawn_evidence(reader, occurrence_id)


# -- scene builders -----------------------------------------------------------


class _IntentOnlyScene:
    """Context manager building the pre-completion durable prefix.

    Registers the parent, takes running ownership, and appends the
    exact sequence-1 PREPARE INTENT through the unchanged repository —
    everything before the genuine c2b acceptance. ``manifest=True``
    additionally produces and accepts one genuine single-work-item
    manifest (two tasks) and nothing else.
    """

    def __init__(self, tmp_path, name: str, *, manifest: bool = False) -> None:
        self._tmp_path = tmp_path
        self._name = name
        self._manifest = manifest

    def __enter__(self):
        from trader.application import (
            DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
            DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
            AssembleSidecarPrepareManifestRequest,
            PrepareCapturedSource,
            PrepareSourceInventoryEntry,
            ProduceDailyReviewPrepareFactsRequest,
            assemble_sidecar_prepare_manifest,
            produce_daily_review_prepare_facts,
        )

        self.store = CandidateStore.open(self._tmp_path / self._name)
        try:
            job = c4b1._scheduled_job()
            self.store.job_repository().create(job)
            sidecar = self.store.sidecar_repository()
            sidecar.register(job)
            c4b1._running_owner(self.store)
            sidecar.append_checkpoint(
                SidecarCheckpointCommand(
                    occurrence_id="occ-dr-1",
                    phase=SidecarPhase.PREPARE,
                    kind=SidecarCheckpointKind.INTENT,
                    idempotency_key="fx-k-1",
                    operation_key="fx-op-prepare",
                    expected_attempt_count=1,
                    occurred_at=c4b1.CLAIMED_AT,
                    claim_token=OWNER_A[1],
                    predecessor_checkpoint_id=None,
                    evidence=c4b1.INTENT_EVIDENCE,
                )
            )
            self.manifest_record = None
            if self._manifest:
                occurrence = sidecar.get("occ-dr-1")
                intent = occurrence.checkpoints[0]
                envelope = {
                    "$schema": c4b1.DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
                    "source_id": "source-0",
                    "occurrence_id": "occ-dr-1",
                    "parent_job_fingerprint": occurrence.parent_job_fingerprint,
                    "intent_checkpoint_id": intent.checkpoint_id,
                    "intent_fingerprint": intent.semantic_fingerprint,
                    "candidate": c4b1._ready_candidate("cand-1", 0),
                }
                capture = c4b1._capture_bytes(envelope)
                production = produce_daily_review_prepare_facts(
                    ProduceDailyReviewPrepareFactsRequest(
                        producer_contract_version=(
                            DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                        ),
                        occurrence=occurrence,
                        source_inventory=(
                            PrepareSourceInventoryEntry(
                                source_id="source-0",
                                captured_sha256=hashlib.sha256(
                                    capture
                                ).hexdigest(),
                            ),
                        ),
                        captures=(
                            PrepareCapturedSource(
                                source_id="source-0", content_bytes=capture
                            ),
                        ),
                    )
                )
                assembled = assemble_sidecar_prepare_manifest(
                    AssembleSidecarPrepareManifestRequest(
                        assembler_contract_version=(
                            DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
                        ),
                        occurrence=occurrence,
                        facts=production.fact_set,
                        expected_attempt_count=1,
                        occurred_at=ACCEPTED_AT,
                        claim_token=OWNER_A[1],
                        code_revision=c4b1.CODE_REVISION,
                    )
                )
                self.manifest_record = sidecar.accept_prepare_manifest(
                    assembled.accept_command
                )
            self.repository = sidecar
            return self
        except BaseException:
            self.store.close()
            raise

    def __exit__(self, exc_type, exc, tb) -> None:
        self.store.close()


def _committed(scene):
    """One genuine committed spawn completion over a prefix-3 scene."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result


def _extend_chain(repository, through: int) -> None:
    """Append foreign fixture checkpoints past the current head."""

    from trader.jobs import SidecarEvidenceRef

    current = repository.get("occ-dr-1").checkpoints
    head = current[-1]
    predecessor = head.checkpoint_id
    for index in range(len(current) + 1, through + 1):
        phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[index - 1]
        record = repository.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=phase,
                kind=kind,
                idempotency_key=f"fx-k-{index}",
                operation_key=(
                    head.operation_key
                    if kind is SidecarCheckpointKind.COMPLETED
                    else f"fx-op-{phase.value}"
                ),
                expected_attempt_count=1,
                occurred_at=MID_LEASE,
                claim_token=OWNER_A[1],
                predecessor_checkpoint_id=predecessor,
                evidence=(
                    SidecarEvidenceRef(
                        ref=f"evidence://fx-{index}", sha256=SHA_A
                    ),
                ),
            )
        )
        predecessor = record.checkpoint_id
        head = record


def _variant_manifest(genuine, *, zero_tasks: bool):
    """One strictly valid variant manifest of a genuine one.

    Rebuilds the canonical semantic payload with an empty
    ``work_items`` array (``zero_tasks``) or with the first task id
    perturbed, so the reconstructed value satisfies every constructor
    invariant — the recomputed fingerprint and derived identity
    included — while carrying different content than the genuine row.
    """

    payload = sidecar_prepare_manifest_payload(genuine)
    if zero_tasks:
        work_items = ()
        payload["work_items"] = []
    else:
        item = genuine.work_items[0]
        task = item.tasks[0]
        variant_id = task.task_id + "-variant"
        variant_task = dataclasses.replace(task, task_id=variant_id)
        variant_item = dataclasses.replace(
            item, tasks=(variant_task, *item.tasks[1:])
        )
        work_items = (variant_item, *genuine.work_items[1:])
        payload["work_items"][0]["tasks"][0]["task_id"] = variant_id
    fingerprint = sha256_hex(canonical_json(payload))
    return DailyReviewSidecarPrepareManifest(
        manifest_schema_version=genuine.manifest_schema_version,
        producer_contract=genuine.producer_contract,
        producer_contract_version=genuine.producer_contract_version,
        occurrence_id=genuine.occurrence_id,
        parent_job_identity=genuine.parent_job_identity,
        parent_job_fingerprint=genuine.parent_job_fingerprint,
        intent_checkpoint_id=genuine.intent_checkpoint_id,
        intent_fingerprint=genuine.intent_fingerprint,
        intent_operation_key=genuine.intent_operation_key,
        intent_idempotency_key=genuine.intent_idempotency_key,
        intent_evidence=genuine.intent_evidence,
        inputs=genuine.inputs,
        work_plan=genuine.work_plan,
        work_items=work_items,
        manifest_fingerprint=fingerprint,
        manifest_id=derive_sidecar_prepare_manifest_id(
            genuine.intent_checkpoint_id, fingerprint
        ),
    )


def _insert_manifest_row(store, manifest, *, accepted_at: datetime) -> None:
    row = sidecar_prepare_manifest_row(
        manifest,
        authorized_attempt_count=1,
        accepted_at=accepted_at,
        recorded_at=accepted_at + timedelta(minutes=1),
    )
    columns = ",".join(row)
    placeholders = ",".join("?" for _ in row)
    store.conn.execute(
        f"INSERT INTO {MANIFEST_TABLE} ({columns}) VALUES ({placeholders})",
        tuple(row.values()),
    )


#: Relaxed rebuilds of the two audited sidecar relations for
#: out-of-contract row counts: identical columns and primary keys, but
#: none of the CHECK/unique/foreign-key fences the genuine generation
#: enforces. Only the already-constructed repository of the store
#: opened before the rebuild reads them.
_RELAXED_MANIFEST_DDL = f"""
CREATE TABLE {MANIFEST_TABLE} (
  manifest_id TEXT NOT NULL PRIMARY KEY,
  occurrence_id TEXT NOT NULL,
  manifest_schema_version INTEGER NOT NULL,
  producer_contract TEXT NOT NULL,
  producer_contract_version INTEGER NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  intent_operation_key TEXT NOT NULL,
  intent_idempotency_key TEXT NOT NULL,
  manifest_fingerprint TEXT NOT NULL,
  work_plan_id TEXT NOT NULL,
  work_plan_sha256 TEXT NOT NULL,
  input_count INTEGER NOT NULL,
  work_item_count INTEGER NOT NULL,
  task_count INTEGER NOT NULL,
  output_expectation_count INTEGER NOT NULL,
  authorized_attempt_count INTEGER NOT NULL,
  accepted_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""

_RELAXED_SPAWN_ATTEMPT_DDL = f"""
CREATE TABLE {SPAWN_ATTEMPT_TABLE} (
  attempt_id TEXT NOT NULL PRIMARY KEY,
  idempotency_key TEXT NOT NULL,
  receipt_schema_version INTEGER NOT NULL,
  state TEXT NOT NULL,
  occurrence_id TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  intent_operation_key TEXT NOT NULL,
  intent_idempotency_key TEXT NOT NULL,
  descriptor_contract_version INTEGER NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  descriptor_unit_count INTEGER NOT NULL,
  unit_ordinal INTEGER NOT NULL,
  work_item_ordinal INTEGER NOT NULL,
  task_ordinal INTEGER NOT NULL,
  unit_id TEXT NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  work_item_id TEXT NOT NULL,
  work_item_semantic_sha256 TEXT NOT NULL,
  task_id TEXT NOT NULL,
  task_spec_sha256 TEXT NOT NULL,
  route_id TEXT NOT NULL,
  route_fingerprint TEXT NOT NULL,
  blind_packet_id TEXT NOT NULL,
  blind_packet_sha256 TEXT NOT NULL,
  output_count INTEGER NOT NULL,
  authorized_attempt_count INTEGER NOT NULL,
  attempt_ordinal INTEGER NOT NULL,
  requested_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""


def _relax_table(store: CandidateStore, table: str, ddl: str) -> None:
    """Rebuild one table relaxed, preserving its current rows."""

    columns = [
        row[1]
        for row in store.conn.execute(f"PRAGMA table_info({table})")
    ]
    rows = [
        dict(row)
        for row in store.conn.execute(f"SELECT * FROM {table}")
    ]
    # Foreign keys are disabled only for the two DDL statements: the
    # genuine generation's relations are parents of later sidecar
    # tables, and the relaxed rebuild must not be blocked by rows the
    # read under test never touches.
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(f"DROP TABLE {table}")
    store.conn.execute(ddl)
    store.conn.execute("PRAGMA foreign_keys = ON")
    for row in rows:
        inserted = ",".join(columns)
        placeholders = ",".join("?" for _ in columns)
        store.conn.execute(
            f"INSERT INTO {table} ({inserted}) VALUES ({placeholders})",
            tuple(row[column] for column in columns),
        )


def _insert_dummy_events(store, count: int, job_id: str) -> None:
    """Genuine-shaped filler event rows past the existing ledger."""

    existing = store.conn.execute(
        "SELECT COUNT(*) FROM job_transition_events WHERE job_id = ?",
        (job_id,),
    ).fetchone()[0]
    rows = [
        (
            None,
            1,
            job_id,
            existing + index + 1,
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
    store.conn.executemany(
        "INSERT INTO job_transition_events (id, schema_version, job_id, "
        "sequence, idempotency_key, fingerprint, prior_job_json, "
        "command_json, result_json, prior_status, result_status, "
        "prior_attempt_count, result_attempt_count, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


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


class _TypedRaisingConn:
    """A connection raising typed corruption over hostile SQL text."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql, *args):
        raise SidecarPrepareSpawnAuditReadCorruption(HOSTILE_TEXT)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _RollbackFailingConn:
    """Delegates every read but fails the best-effort rollback."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql, *args):
        if sql.strip().upper().startswith("ROLLBACK"):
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


class _DoctoredLengthConn:
    """Test-only connection doctoring one bounded length precheck."""

    def __init__(self, conn, rows) -> None:
        self._conn = conn
        self._rows = rows

    def execute(self, sql, *args):
        if "length(payload_json)" in sql and MANIFEST_TABLE in sql:
            class _Cursor:
                def __init__(self, rows) -> None:
                    self._rows = rows

                def __iter__(self):
                    return iter(self._rows)

                def fetchall(self):
                    raise AssertionError("fetchall must never be used")

            return _Cursor(self._rows)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _ServingPort:
    """One port serving a fixed scene value and counting calls."""

    def __init__(self, scene) -> None:
        self._scene = scene
        self.calls = 0

    def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
        self.calls += 1
        return self._scene


class _HostileGetAttrPort:
    """A port whose attribute access raises hostile text."""

    def __getattribute__(self, name):
        raise RuntimeError(HOSTILE_TEXT)


class _CountingCursor:
    """A lazy hostile cursor counting pulls; fetchall is a canary.

    Iterates one row per ``__next__`` call and records every pull and
    any ``fetchall`` call, so the bounded-materialization contract —
    at most ``limit`` rows pulled, ``fetchall`` never used — is
    observable from the outside.
    """

    def __init__(self, rows, state: dict) -> None:
        self._rows = rows
        self._state = state
        self._index = 0

    def __iter__(self):
        return self

    def __next__(self):
        self._state["pulls"] += 1
        if self._index >= len(self._rows):
            raise StopIteration
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self):
        self._state["fetchall"] += 1
        return list(self._rows)

    def fetchone(self):
        self._state["pulls"] += 1
        return self._rows[0] if self._rows else None


class _HostileCursorConn:
    """Serves one oversized lazy cursor for one marked query."""

    def __init__(self, conn, marker: str, row_count: int) -> None:
        self._conn = conn
        self._marker = marker
        self._row_count = row_count
        self.state = {"pulls": 0, "fetchall": 0}

    def execute(self, sql, *args):
        if self._marker in sql:
            rows = [(index,) for index in range(self._row_count)]
            return _CountingCursor(rows, self.state)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _forge_checkpoint(
    store: CandidateStore, sequence: int, *, evidence=None, predecessor=None
) -> tuple[str, str]:
    """Rewrite one checkpoint row over forged evidence, re-fingerprinted.

    The row's evidence tuple and optionally its predecessor columns are
    replaced and the semantic fingerprint plus derived checkpoint id
    are recomputed over the row's complete semantics, so the forged
    row decodes and chain-validates exactly like a genuine one — the
    only remaining witness to the forgery is the audit's phase-evidence
    comparison. Returns the new ``(checkpoint_id, fingerprint)``.
    """

    # The row is read and decoded standalone — never through the
    # chain-validating repository read — because a multi-row forgery
    # briefly leaves later lineage columns pointing at old identities.
    from trader.persistence.sidecar_checkpoint import (
        decode_sidecar_checkpoint_row,
    )

    row = store.conn.execute(
        f"SELECT * FROM {CHECKPOINT_TABLE} "
        "WHERE occurrence_id = ? AND sequence = ?",
        ("occ-dr-1", sequence),
    ).fetchone()
    parent_job_id = store.conn.execute(
        "SELECT parent_job_id FROM daily_review_sidecar_occurrences "
        "WHERE occurrence_id = ?",
        ("occ-dr-1",),
    ).fetchone()[0]
    record = decode_sidecar_checkpoint_row(
        row, occurrence_id="occ-dr-1", parent_job_id=parent_job_id
    )
    new_evidence = record.evidence if evidence is None else evidence
    predecessor_id = record.predecessor_checkpoint_id
    predecessor_fingerprint = record.predecessor_fingerprint
    if predecessor is not None:
        predecessor_id, predecessor_fingerprint = predecessor
    fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id=record.occurrence_id,
        parent_job_id=record.parent_job_id,
        sequence=record.sequence,
        phase=record.phase,
        kind=record.kind,
        operation_key=record.operation_key,
        authorized_attempt_count=record.authorized_attempt_count,
        occurred_at=record.occurred_at,
        predecessor_checkpoint_id=predecessor_id,
        predecessor_fingerprint=predecessor_fingerprint,
        evidence=new_evidence,
    )
    checkpoint_id = derive_sidecar_checkpoint_id(
        record.occurrence_id, record.idempotency_key, fingerprint
    )
    # Foreign keys are disabled only for the one UPDATE: the forged
    # checkpoint id deliberately breaks the spawn-attempt and later
    # foreign-key references the genuine chain established.
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(
        f"UPDATE {CHECKPOINT_TABLE} SET evidence_json = ?, "
        "semantic_fingerprint = ?, checkpoint_id = ?, "
        "predecessor_checkpoint_id = ?, predecessor_fingerprint = ? "
        "WHERE occurrence_id = ? AND sequence = ?",
        (
            encode_sidecar_evidence(new_evidence),
            fingerprint,
            checkpoint_id,
            predecessor_id,
            predecessor_fingerprint,
            "occ-dr-1",
            sequence,
        ),
    )
    store.conn.execute("PRAGMA foreign_keys = ON")
    return (checkpoint_id, fingerprint)


def _forged_sub_manifest_descriptor_pair(value, manifest):
    """One descriptor pair over the manifest minus its last work item.

    Reuses the audit composition's own re-derivation over a read-only
    proxy carrying the truncated work items, so the forged pair is
    exactly the descriptor a missing-task SPAWN intent would carry:
    internally consistent, content-addressed over the sub-manifest,
    and distinguishable only by the audit's comparison against the
    full validated manifest.
    """

    import types

    proxy = types.SimpleNamespace(
        work_items=manifest.work_items[:-1],
        manifest_id=manifest.manifest_id,
        manifest_fingerprint=manifest.manifest_fingerprint,
        work_plan=manifest.work_plan,
    )
    return composition_module._rederived_descriptor_pair(
        value, proxy, value.checkpoints[1], _proof_pair(value)
    )


def _proof_pair(value) -> tuple[str, str]:
    """The carried c3b proof pair of the scene's sequence-2 evidence."""

    item = value.checkpoints[1].evidence[0]
    return (item.ref, item.sha256)


# -- matrix 1: MISSING_PLAN and the corrupt-manifest branch --------------------


def test_a_valid_prepare_intent_with_absent_manifest_is_missing_plan(tmp_path):
    with _IntentOnlyScene(tmp_path, "missing-plan.db") as scene:
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.manifest is None
        assert len(value.checkpoints) == 1
        assert value.spawn_attempts == ()
        assert repr(value) == SCENE_REPR
        observation = _audit(reader)
        assert observation.classification is MISSING_PLAN
        assert observation.checkpoint_head_sequence == 1
        assert observation.expected_task_count is None
        assert observation.expected_task_ids is None
        assert observation.observed_spawn_unit_count == 0
        _clean_observation(observation)


def test_a_present_corrupt_manifest_row_is_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "corrupt-manifest.db", manifest=True) as scene:
        payload = sidecar_prepare_manifest_payload(
            scene.manifest_record.manifest
        )
        damaged = canonical_json(payload)[:-2]
        scene.store.conn.execute(
            f"UPDATE {MANIFEST_TABLE} SET payload_json = ? "
            "WHERE occurrence_id = ?",
            (damaged, "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        assert observation.expected_task_count is None
        _clean_observation(observation)


def test_a_registered_occurrence_with_an_empty_prefix_is_missing_plan(tmp_path):
    # The Codex scope correction: the valid V3-04V1 occurrence value
    # permits the empty checkpoint tuple, and a strictly valid
    # registered occurrence whose PREPARE has not yet emitted
    # sequence-1 INTENT and whose manifest row is absent is the
    # genuine-absence MISSING_PLAN scope — never corruption — with the
    # expected tasks unknown.
    store = CandidateStore.open(tmp_path / "no-intent.db")
    try:
        job = c4b1._scheduled_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        reader = _reader(store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.checkpoints == ()
        assert value.manifest is None
        assert value.spawn_attempts == ()
        observation = _audit(reader)
        assert observation.classification is MISSING_PLAN
        assert observation.checkpoint_head_sequence == 0
        assert observation.expected_task_count is None
        assert observation.expected_task_ids is None
        assert observation.observed_spawn_unit_count == 0
        assert observation.parent_status is c4b1.JobStatus.SCHEDULED
        _clean_observation(observation)
    finally:
        store.close()


def test_an_empty_prefix_with_a_present_manifest_is_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "empty-manifest.db", manifest=True) as scene:
        # Delete the whole checkpoint chain under the accepted manifest
        # row: the c2b acceptance presupposes its sequence-1 intent, so
        # a manifest over an empty chain is inconsistent history, never
        # a readable plan.
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(
            f"DELETE FROM {CHECKPOINT_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_spawn_rows_without_their_sequence_3_chain_are_corruption(tmp_path):
    # One register-only store whose chain is empty, and one genuine
    # prefix-3 scene carrying a recorded spawn-attempt request row; the
    # decodable genuine row copied beside the empty chain is present
    # inconsistent history — the c4b1 write contract binds every
    # request to the chain-ending sequence-3 SPAWN INTENT.
    empty = CandidateStore.open(tmp_path / "empty.db")
    try:
        job = c4b1._scheduled_job()
        empty.job_repository().create(job)
        empty.sidecar_repository().register(job)
        with c4b1._attempt_scene(tmp_path, "unit-source.db", chain=3) as source:
            request = c4b1._request(source.spawn_result, unit_ordinal=1)
            c4b1.SidecarSpawnAttemptRequestService(
                source.repository
            ).request_spawn_attempt(request)
            row = dict(
                source.store.conn.execute(
                    f"SELECT * FROM {SPAWN_ATTEMPT_TABLE} "
                    "WHERE occurrence_id = ? AND unit_ordinal = 1",
                    ("occ-dr-1",),
                ).fetchone()
            )
        columns = ",".join(row)
        placeholders = ",".join("?" for _ in row)
        empty.conn.execute("PRAGMA foreign_keys = OFF")
        empty.conn.execute(
            f"INSERT INTO {SPAWN_ATTEMPT_TABLE} ({columns}) "
            f"VALUES ({placeholders})",
            tuple(row.values()),
        )
        empty.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(empty)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT
    finally:
        empty.close()


def test_a_chain_past_the_acceptance_boundary_without_manifest_is_corruption(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "boundary.db", chain=3) as scene:
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


# -- matrix 2/3: EXPECTED_SPAWN_MISSING across every short prefix --------------


def test_a_manifest_only_prefix_is_expected_spawn_missing(tmp_path):
    with _IntentOnlyScene(tmp_path, "manifest-only.db", manifest=True) as scene:
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 1
        assert observation.expected_task_count == 2
        assert observation.expected_task_ids == tuple(
            task.task_id
            for item in scene.manifest_record.manifest.work_items
            for task in item.tasks
        )
        assert observation.observed_spawn_unit_count == 0
        _clean_observation(observation)


def test_the_genuine_prefix_three_is_expected_spawn_missing(tmp_path):
    with c4b1._attempt_scene(tmp_path, "prefix-3.db", chain=3) as scene:
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 3
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 0
        _clean_observation(observation)


def test_a_prepare_completed_prefix_without_spawn_intent_is_missing(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head2.db", chain=3) as scene:
        # Trim the durable chain back to its sequence-2 prefix: the
        # genuine scene reached three, so deleting the sequence-3 row
        # leaves the valid shorter prefix of a completed PREPARE.
        scene.store.conn.execute(
            f"DELETE FROM {CHECKPOINT_TABLE} "
            "WHERE occurrence_id = ? AND sequence = 3",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        observation = _audit(reader)
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 2
        assert observation.expected_task_count == 4
        _clean_observation(observation)


def test_zero_observed_spawn_units_is_still_missing_evidence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-units.db", chain=3) as scene:
        # The genuine prefix-3 scene records no spawn-attempt request:
        # zero observed SPAWN units beside four expected tasks is
        # missing durable evidence, never success.
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 0


def test_partial_observed_spawn_units_stay_missing_evidence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "partial-units.db", chain=3) as scene:
        request = c4b1._request(scene.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(request)
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 1


# -- matrix 4: the exact valid SPAWN COMPLETED boundary -----------------------


def test_an_exact_valid_spawn_completed_boundary_is_bound_but_unproven(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "present.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert len(value.checkpoints) == 4
        assert len(value.spawn_attempts) == 4
        observation = _audit(reader)
        assert observation.classification is SPAWN_PRESENT
        assert observation.checkpoint_head_sequence == 4
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 4
        assert observation.parent_status is c4b1.JobStatus.RUNNING
        _clean_observation(observation)
        # The vocabulary is closed: no GREEN, complete, or success
        # member exists and none is ever returned.
        member_names = {
            member.name for member in SidecarPrepareSpawnAuditClassification
        }
        assert "GREEN" not in member_names
        assert observation.classification.name not in (
            "GREEN",
            "COMPLETE",
            "SUCCESS",
        )


@pytest.mark.parametrize("head", [5, 6, 8])
def test_an_advanced_valid_head_keeps_the_historical_spawn_slot(tmp_path, head):
    with c4b1._attempt_scene(tmp_path, f"head-{head}.db", chain=3) as scene:
        _committed(scene)
        _extend_chain(scene.repository, head)
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_PRESENT
        assert observation.checkpoint_head_sequence == head
        _clean_observation(observation)


def test_a_terminal_parent_is_an_observation_never_success(tmp_path):
    with c4b1._attempt_scene(tmp_path, "terminal.db", chain=3) as scene:
        _committed(scene)
        c4b1._complete_parent(scene.store)
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_PRESENT
        assert observation.parent_status is c4b1.JobStatus.COMPLETED
        _clean_observation(observation)


# -- matrix 5: zero tasks, wrong-chain evidence, duplicates, reordering --------


def test_zero_expected_tasks_is_an_observation_never_success(tmp_path):
    with _IntentOnlyScene(tmp_path, "zero.db", manifest=True) as scene:
        genuine = scene.manifest_record.manifest
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        variant = _variant_manifest(genuine, zero_tasks=True)
        assert variant.work_items == ()
        _insert_manifest_row(scene.store, variant, accepted_at=ACCEPTED_AT)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.manifest.manifest.work_items == ()
        observation = _audit(reader)
        assert observation.classification is ZERO_TASKS
        assert observation.expected_task_count == 0
        assert observation.expected_task_ids == ()
        assert observation.checkpoint_head_sequence == 1
        _clean_observation(observation)


def test_spawn_evidence_bound_to_another_manifest_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "swap.db", chain=3) as scene:
        genuine = scene.manifest_record.manifest
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        variant = _variant_manifest(genuine, zero_tasks=False)
        assert variant.manifest_id != genuine.manifest_id
        _insert_manifest_row(scene.store, variant, accepted_at=ACCEPTED_AT)
        reader = _reader(scene.store)
        # The swapped row decodes and binds the same intent, so the
        # seam reads it; the durable sequence-2/3 evidence still
        # resolves the genuine manifest identity, so the audit's
        # linkage comparison classifies corruption.
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.manifest.manifest.manifest_id == variant.manifest_id
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_refingerprinted_forged_sequence4_descriptor_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-seq4.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        record = value.checkpoints[3]
        # Re-fingerprinted forgery: the durable row's descriptor pair is
        # replaced and the checkpoint's semantic fingerprint and derived
        # id are fully recomputed, so the row decodes and chain-validates
        # exactly like a genuine one — only the audit's re-derived
        # descriptor comparison detects the forgery.
        forged = (
            record.evidence[0],
            SidecarEvidenceRef(ref="drssd_" + "f" * 64, sha256="e" * 64),
            record.evidence[2],
        )
        _forge_checkpoint(scene.store, 4, evidence=forged)
        reforged = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert len(reforged.checkpoints) == 4
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_refingerprinted_truncated_sequence3_evidence_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-seq3.db", chain=3) as scene:
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        record = value.checkpoints[2]
        # A four-entry SPAWN INTENT evidence tuple — the descriptor pair
        # dropped — re-fingerprinted so the row stays internally
        # consistent; the exact frozen c4a five-entry mint tuple is the
        # only witness.
        forged = record.evidence[:4]
        _forge_checkpoint(scene.store, 3, evidence=forged)
        assert _audit(reader).classification is CORRUPT


def test_a_missing_task_spawn_descriptor_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-missing.db", chain=3) as scene:
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        manifest = value.manifest.manifest
        assert len(manifest.work_items) == 2
        assert value.spawn_attempts == ()
        # The forged descriptor is the fully consistent descriptor of
        # the manifest minus its last work item — a SPAWN intent over a
        # missing task — carried by a sequence-3 row re-fingerprinted
        # over its complete semantics: every individual row decodes,
        # the chain validates, the manifest is genuine, and zero spawn
        # units are observed; only the audit's re-derivation over the
        # full validated manifest detects the missing task.
        forged_pair = _forged_sub_manifest_descriptor_pair(value, manifest)
        intent = value.checkpoints[2]
        forged_intent = (
            intent.evidence[0],
            intent.evidence[1],
            intent.evidence[2],
            intent.evidence[3],
            SidecarEvidenceRef(ref=forged_pair[0], sha256=forged_pair[1]),
        )
        assert forged_pair != (intent.evidence[4].ref, intent.evidence[4].sha256)
        _forge_checkpoint(scene.store, 3, evidence=forged_intent)
        reforged = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert len(reforged.checkpoints) == 3
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_the_carried_inventory_pair_stays_the_documented_gap(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-inventory.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        record = value.checkpoints[3]
        # The bounded gap pinned honestly: the c4c1 terminal-inventory
        # pair of the sequence-4 evidence is carried opaque — its
        # provider-outcome tables are outside this slice's frozen read
        # view — so even a re-fingerprinted forged inventory pair
        # cannot be distinguished here. The classification says exactly
        # that: bound to the manifest, inventory and downstream
        # unproven, never a presence claim.
        forged = (
            SidecarEvidenceRef(
                ref="drssti_" + "9" * 64, sha256="8" * 64
            ),
            record.evidence[1],
            record.evidence[2],
        )
        _forge_checkpoint(scene.store, 4, evidence=forged)
        observation = _audit(reader)
        assert observation.classification is SPAWN_PRESENT
        _clean_observation(observation)


def test_a_duplicate_manifest_row_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "dup-manifest.db", manifest=True) as scene:
        _relax_table(
            scene.store, MANIFEST_TABLE, _RELAXED_MANIFEST_DDL
        )
        row = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
                ("occ-dr-1",),
            ).fetchone()
        )
        row["manifest_id"] = row["manifest_id"] + "-dup"
        columns = ",".join(row)
        placeholders = ",".join("?" for _ in row)
        scene.store.conn.execute(
            f"INSERT INTO {MANIFEST_TABLE} ({columns}) "
            f"VALUES ({placeholders})",
            tuple(row.values()),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_a_skipped_checkpoint_sequence_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "skip.db", chain=3) as scene:
        scene.store.conn.execute(
            f"DELETE FROM {CHECKPOINT_TABLE} "
            "WHERE occurrence_id = ? AND sequence = 2",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_a_tampered_checkpoint_semantic_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "foreign.db") as scene:
        # The in-scope checkpoint row's operation key is tampered: the
        # recomputed semantic fingerprint no longer matches the stored
        # one, so the row is present cross-wired corruption. (A row
        # moved wholly to another occurrence id is simply out of the
        # scoped read — the scope then observes the valid empty prefix,
        # per the Codex scope correction.)
        scene.store.conn.execute(
            f"UPDATE {CHECKPOINT_TABLE} SET operation_key = ? "
            "WHERE occurrence_id = ?",
            ("fx-hostile", "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_a_damaged_manifest_length_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "length.db", manifest=True) as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _DoctoredLengthConn(real, [(None,)])
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_an_oversized_manifest_length_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "big-length.db", manifest=True) as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _DoctoredLengthConn(
            real,
            [(SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES + 1,)],
        )
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_a_tampered_spawn_unit_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tampered-unit.db", chain=3) as scene:
        request = c4b1._request(scene.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(request)
        scene.store.conn.execute(
            f"UPDATE {SPAWN_ATTEMPT_TABLE} SET task_id = ? "
            "WHERE occurrence_id = ? AND unit_ordinal = 1",
            ("task-hostile", "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_an_over_budget_spawn_unit_batch_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unit-budget.db", chain=3) as scene:
        request = c4b1._request(scene.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(request)
        _relax_table(
            scene.store, SPAWN_ATTEMPT_TABLE, _RELAXED_SPAWN_ATTEMPT_DDL
        )
        genuine = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {SPAWN_ATTEMPT_TABLE} "
                "WHERE occurrence_id = ? AND unit_ordinal = 1",
                ("occ-dr-1",),
            ).fetchone()
        )
        for ordinal in range(
            2, SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS + 2
        ):
            row = dict(genuine)
            row["attempt_id"] = f"fx-attempt-{ordinal}"
            row["idempotency_key"] = f"fx-key-{ordinal}"
            row["unit_id"] = f"fx-unit-{ordinal}"
            row["unit_ordinal"] = ordinal
            columns = ",".join(row)
            placeholders = ",".join("?" for _ in row)
            scene.store.conn.execute(
                f"INSERT INTO {SPAWN_ATTEMPT_TABLE} ({columns}) "
                f"VALUES ({placeholders})",
                tuple(row.values()),
            )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_a_missing_parent_projection_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "no-parent.db") as scene:
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(
            "DELETE FROM jobs WHERE job_id = ?", ("job-dr-1",)
        )
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_a_mutated_immutable_parent_field_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "drift.db") as scene:
        scene.store.conn.execute(
            "UPDATE jobs SET input_ref = ? WHERE job_id = ?",
            ("runs/run-9/inputs.json", "job-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_an_oversized_parent_event_ledger_is_the_no_proof_outcome(tmp_path):
    with _IntentOnlyScene(tmp_path, "events.db") as scene:
        _insert_dummy_events(
            scene.store,
            SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET,
            "job-dr-1",
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


# -- matrix 6: one coherent snapshot and every uncertain read ------------------


def test_one_read_view_survives_a_mid_read_rival_commit(tmp_path):
    path = tmp_path / "rival.db"
    with c4b1._attempt_scene(tmp_path, "rival.db", chain=3) as scene:
        reader = _reader(scene.store)
        # WAL mode: a rival writer may commit while this reader's
        # transaction is open, which is the only way to interleave a
        # durable change between the reader's occurrence read and its
        # later scoped reads inside one invocation.
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            == "wal"
        )
        fired: list[bool] = []

        def rival_commit() -> None:
            rival = CandidateStore.open(path)
            try:
                records = rival.sidecar_repository().get("occ-dr-1").checkpoints
                head = records[-1]
                intent = records[2]
                # The rival's completion row carries the exact frozen
                # c4c2 three-entry mint-tuple shape — an opaque carried
                # inventory pair, the SPAWN intent's own descriptor
                # pair, and the intent record pair — so the later read
                # classifies the advanced state through the audit's
                # exact phase-evidence validation, with the inventory
                # pair exercising the documented carried-opaque gap.
                descriptor_pair = intent.evidence[4]
                rival.sidecar_repository().append_checkpoint(
                    SidecarCheckpointCommand(
                        occurrence_id="occ-dr-1",
                        phase=SidecarPhase.SPAWN,
                        kind=SidecarCheckpointKind.COMPLETED,
                        idempotency_key="fx-rival-4",
                        operation_key=head.operation_key,
                        expected_attempt_count=1,
                        occurred_at=MID_LEASE,
                        claim_token=OWNER_A[1],
                        predecessor_checkpoint_id=head.checkpoint_id,
                        evidence=(
                            SidecarEvidenceRef(
                                ref="drssti_" + "9" * 64, sha256="8" * 64
                            ),
                            SidecarEvidenceRef(
                                ref=descriptor_pair.ref,
                                sha256=descriptor_pair.sha256,
                            ),
                            SidecarEvidenceRef(
                                ref=intent.checkpoint_id,
                                sha256=intent.semantic_fingerprint,
                            ),
                        ),
                    )
                )
            finally:
                rival.close()
            fired.append(True)

        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(
            real_conn, rival_commit, "FROM daily_review_sidecar_checkpoints"
        )
        try:
            observation = _audit(reader)
        finally:
            reader._conn = real_conn
        # The rival really committed between the registration read and
        # the checkpoint read, and the reader's one deferred-transaction
        # snapshot still observed the earlier coherent three-checkpoint
        # prefix — manifest, checkpoints, and units together.
        assert fired == [True]
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 3
        assert observation.expected_task_count == 4
        # The next read — a new transaction and snapshot — sees the
        # rival's committed truth as the advanced observation.
        after = _audit(_reader(scene.store))
        assert after.classification is SPAWN_PRESENT
        assert after.checkpoint_head_sequence == 4


@pytest.mark.parametrize(
    "fail_prefixes",
    [
        ("BEGIN",),
        ("SELECT * FROM DAILY_REVIEW_SIDECAR_OCCURRENCES",),
        ("COMMIT",),
    ],
)
def test_sql_origin_failures_stay_read_unavailable(tmp_path, fail_prefixes):
    with _IntentOnlyScene(tmp_path, "sql-fail.db") as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _FailingConn(real, fail_prefixes)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
            observation = _audit(reader)
            assert observation.classification is READ_UNAVAILABLE
            _clean_observation(observation)
        finally:
            reader._conn = real


def test_typed_text_over_a_sql_call_stays_read_unavailable(tmp_path):
    with _IntentOnlyScene(tmp_path, "typed-sql.db") as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _TypedRaisingConn(real)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_a_failed_rollback_supersedes_a_classified_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "rollback.db") as scene:
        # A mid-transaction classified corruption — the immutable
        # parent fingerprint drifted — whose best-effort rollback then
        # fails: the uncertain-read outcome supersedes the classified
        # category. (The empty checkpoint prefix is no longer a
        # corruption trigger, per the Codex scope correction.)
        scene.store.conn.execute(
            "UPDATE jobs SET input_ref = ? WHERE job_id = ?",
            ("runs/run-9/inputs.json", "job-dr-1"),
        )
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _RollbackFailingConn(real)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


@pytest.mark.parametrize(
    "marker,limit",
    [
        ("FROM daily_review_sidecar_checkpoints", 9),
        ("FROM daily_review_sidecar_spawn_attempt_requests", 65),
        ("FROM daily_review_sidecar_prepare_manifests", 2),
    ],
)
def test_multi_row_reads_iterate_the_cursor_bounded_never_fetchall(
    tmp_path, marker, limit
):
    with _IntentOnlyScene(tmp_path, "cursor.db") as scene:
        reader = _reader(scene.store)
        real = reader._conn
        hostile = _HostileCursorConn(real, marker, row_count=limit * 20)
        reader._conn = hostile
        try:
            with pytest.raises(SidecarPrepareSpawnAuditReadCorruption):
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        finally:
            reader._conn = real
        # The frozen bounded-materialization contract: exactly the
        # budget plus its overflow probe rows were pulled from the
        # iterator — never farther — and fetchall was never used.
        assert hostile.state["pulls"] == limit
        assert hostile.state["fetchall"] == 0


# -- matrix 7: hostile arguments, ports, scenes, and values --------------------


@pytest.mark.parametrize("argument", [None, "", "   ", 123, object()])
def test_malformed_occurrence_arguments_reject_before_any_sql(tmp_path, argument):
    with _IntentOnlyScene(tmp_path, "args.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene(argument)
        _clean(excinfo)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            _audit(reader, argument)
        _clean(excinfo)


def test_an_unregistered_occurrence_is_the_typed_rejection(tmp_path):
    with _IntentOnlyScene(tmp_path, "absent.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-none")
        _clean(excinfo)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            _audit(reader, "occ-none")
        _clean(excinfo)


def test_a_hostile_occurrence_id_never_escapes_into_any_error(tmp_path):
    with _IntentOnlyScene(tmp_path, "hostile-id.db") as scene:
        reader = _reader(scene.store)
        hostile = "occ-" + HOSTILE_TEXT
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene(hostile)
        _clean(excinfo)


def test_a_port_without_the_read_method_is_the_typed_rejection():
    # The plan's request-scope failure is the typed fixed-text
    # rejection — never a raw TypeError — and it is raised before any
    # port read with zero port I/O.
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(object(), "occ-dr-1")
    _clean(excinfo)

    # A present but non-callable read attribute is the same typed
    # rejection; nothing of the port runs.
    class _NonCallablePort:
        read_durable_prepare_spawn_audit_scene = 123

    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(_NonCallablePort(), "occ-dr-1")
    _clean(excinfo)

    # A hostile attribute access performs no port I/O and no hostile
    # text survives the rejection.
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(_HostileGetAttrPort(), "occ-dr-1")
    _clean(excinfo)


@pytest.mark.parametrize(
    "raised",
    [
        SidecarPrepareSpawnAuditReadRejection("typed"),
        SidecarPrepareSpawnAuditReadCorruption("typed"),
        ValueError(HOSTILE_TEXT),
        SidecarPrepareSpawnAuditReadCorruption(HOSTILE_TEXT),
    ],
)
def test_port_read_failures_normalize_to_fresh_categories(tmp_path, raised):
    class _RaisingPort:
        def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
            raise raised

    port = _RaisingPort()
    if isinstance(raised, SidecarPrepareSpawnAuditReadRejection):
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            _audit(port)
        _clean(excinfo)
        return
    observation = _audit(port)
    assert observation.classification in (CORRUPT, READ_UNAVAILABLE)
    _clean_observation(observation)


def test_a_non_scene_return_is_the_corrupt_observation(tmp_path):
    class _JunkPort:
        def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
            return "not-a-scene"

    observation = _audit(_JunkPort())
    assert observation.classification is CORRUPT
    _clean_observation(observation)


def test_doctored_scene_values_normalize_to_the_corrupt_observation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "doctor.db", chain=3) as scene:
        _committed(scene)
        value = _reader(scene.store).read_durable_prepare_spawn_audit_scene(
            "occ-dr-1"
        )
        assert len(value.spawn_attempts) == 4
        # The frozen scene fence rejects hostile shapes at construction
        # — a manifest dropped under an advanced head, a repeated spawn
        # unit, a foreign occurrence id, an empty checkpoint tuple
        # beside a present manifest, and a non-hex fingerprint.
        with pytest.raises(ValueError):
            dataclasses.replace(value, manifest=None)
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                spawn_attempts=(value.spawn_attempts[0],) * 2,
            )
        with pytest.raises(ValueError):
            dataclasses.replace(value, occurrence_id="")
        with pytest.raises(ValueError):
            dataclasses.replace(value, checkpoints=())
        with pytest.raises(ValueError):
            dataclasses.replace(value, parent_job_fingerprint="not-hex" * 8)
        # A served scene whose attribute access raises hostile text
        # never leaks it and normalizes to the corrupt observation.
        class _HostileScene:
            def __getattribute__(self, name):
                raise RuntimeError(HOSTILE_TEXT)

        observation = _audit(_ServingPort(_HostileScene()))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def _genuine_attempt_record(tmp_path):
    """One genuine recorded spawn-attempt record from a prefix-3 scene."""

    with c4b1._attempt_scene(tmp_path, "attempt-record.db", chain=3) as source:
        request = c4b1._request(source.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            source.repository
        ).request_spawn_attempt(request)
        value = _reader(source.store).read_durable_prepare_spawn_audit_scene(
            "occ-dr-1"
        )
        return value.spawn_attempts[0]


def test_the_empty_prefix_scene_shape_is_fenced_to_its_consistent_company(
    tmp_path,
):
    with _IntentOnlyScene(tmp_path, "empty-fence.db") as scene:
        value = _reader(scene.store).read_durable_prepare_spawn_audit_scene(
            "occ-dr-1"
        )
        assert len(value.checkpoints) == 1
        assert value.manifest is None
        # The valid empty-prefix shape constructs — the Codex scope
        # correction's one head-0 scene.
        empty = dataclasses.replace(value, checkpoints=())
        assert empty.checkpoints == ()
        # A spawn-attempt batch over the empty prefix fails the frozen
        # scene contract: the c4b1 write contract binds every request
        # to the chain-ending sequence-3 SPAWN INTENT.
        attempt = _genuine_attempt_record(tmp_path)
        with pytest.raises(ValueError):
            dataclasses.replace(empty, spawn_attempts=(attempt,))
        # A manifest row over the empty prefix fails it too: the c2b
        # acceptance presupposes the sequence-1 intent it binds.
        with _IntentOnlyScene(
            tmp_path, "empty-fence-manifest.db", manifest=True
        ) as manifest_scene:
            manifest_record = _reader(
                manifest_scene.store
            ).read_durable_prepare_spawn_audit_scene("occ-dr-1").manifest
            assert manifest_record is not None
            with pytest.raises(ValueError):
                dataclasses.replace(empty, manifest=manifest_record)


def test_observation_shape_fences_reject_hostile_values():
    with pytest.raises(ValueError):
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="",
            classification=MISSING_PLAN,
            checkpoint_head_sequence=1,
            expected_task_count=None,
            expected_task_ids=None,
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        # A fail-visible classification may carry no observation field.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=CORRUPT,
            checkpoint_head_sequence=1,
            expected_task_count=None,
            expected_task_ids=None,
            observed_spawn_unit_count=None,
            parent_status=None,
            parent_attempt_count=None,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        # A content classification requires the manifest-derived fields.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=2,
            expected_task_count=None,
            expected_task_ids=None,
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=9,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        # Checkpoint head 0 is the one valid empty-prefix shape and is
        # permitted only for MISSING_PLAN, never a derived
        # classification.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=0,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.SCHEDULED,
            parent_attempt_count=0,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    # The head-0 MISSING_PLAN shape itself constructs: the Codex scope
    # correction's empty-prefix observation with unknown tasks.
    SidecarPrepareSpawnAuditObservation(
        occurrence_id="occ-fx",
        classification=MISSING_PLAN,
        checkpoint_head_sequence=0,
        expected_task_count=None,
        expected_task_ids=None,
        observed_spawn_unit_count=0,
        parent_status=c4b1.JobStatus.SCHEDULED,
        parent_attempt_count=0,
        parent_lease_owner=None,
        parent_lease_until=None,
    )


# -- matrix 8: closed source, import, and scope surface -----------------------


def test_the_repository_public_surface_is_exactly_one_read_method(tmp_path):
    repository_class = read_module.SidecarPrepareSpawnAuditReadRepository
    public = [
        name for name in vars(repository_class) if not name.startswith("_")
    ]
    assert public == ["read_durable_prepare_spawn_audit_scene"]
    with pytest.raises(TypeError):
        repository_class(sqlite3.connect(":memory:"))
    with _IntentOnlyScene(tmp_path, "factory.db") as scene:
        reader = _reader(scene.store)
        assert _reader(scene.store) is reader


def test_the_audit_function_takes_no_expected_count_anchor():
    signature = inspect.signature(
        composition_module.audit_sidecar_prepare_spawn_evidence
    )
    assert list(signature.parameters) == ["port", "occurrence_id"]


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
    application_path = (
        REPO_ROOT / "trader" / "application" / "sidecar_prepare_spawn_audit.py"
    )
    assert _imported_modules(application_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_prepare_spawn_audit_read",
        "trader.application.sidecar_spawn_intent",
    }
    composition_source = application_path.read_text(encoding="utf-8")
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
        REPO_ROOT
        / "trader"
        / "persistence"
        / "sidecar_prepare_spawn_audit_read.py"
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
        "trader.persistence.sidecar_prepare_manifest",
        "trader.persistence.sidecar_repository",
        "trader.persistence.sidecar_spawn_attempt_request",
    }


def test_no_production_module_imports_the_new_modules():
    application_dir = REPO_ROOT / "trader" / "application"
    persistence_dir = REPO_ROOT / "trader" / "persistence"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if path.parent == application_dir:
            continue
        if path.parent == persistence_dir and path.name in (
            # The sanctioned persistence import sites: the store
            # factory, the package read-handoff re-export, and the
            # repository's own extracted-validator home.
            "store.py",
            "__init__.py",
            "sidecar_repository.py",
            "sidecar_prepare_spawn_audit_read.py",
        ):
            continue
        assert "sidecar_prepare_spawn_audit" not in source, path
        if path.name != "sidecar_prepare_spawn_audit_read.py":
            assert "sidecar_prepare_spawn_audit_read" not in source, path


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SidecarPrepareSpawnAuditPort",
        "SidecarPrepareSpawnAuditObservation",
        "SidecarPrepareSpawnAuditClassification",
        "audit_sidecar_prepare_spawn_evidence",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS",
        "SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES",
        "SidecarPrepareSpawnAuditScene",
        "SidecarPrepareSpawnAuditReadCorruption",
        "SidecarPrepareSpawnAuditReadRejection",
        "SidecarPrepareSpawnAuditReadUnavailable",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    assert application.audit_sidecar_prepare_spawn_evidence is (
        composition_module.audit_sidecar_prepare_spawn_evidence
    )
    assert persistence.SidecarPrepareSpawnAuditScene is (
        read_module.SidecarPrepareSpawnAuditScene
    )
    # No writer, registration, replay, alert, or authority surface is
    # added.
    for later_surface in (
        "WriteSidecarPrepareSpawnAuditScene",
        "RepairSidecarPrepareSpawnAuditScene",
        "AlertSidecarPrepareSpawnAudit",
        "DispatchSidecarPrepareSpawnAudit",
        "ApproveSidecarPrepareSpawnAudit",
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
    assert [
        name
        for name in vars(composition_module.SidecarPrepareSpawnAuditPort)
        if not name.startswith("_")
    ] == ["read_durable_prepare_spawn_audit_scene"]


def test_the_store_factory_exposes_the_read_repository_only(tmp_path):
    with _IntentOnlyScene(tmp_path, "surface.db") as scene:
        store = scene.store
        public = [name for name in vars(type(store)) if not name.startswith("_")]
        assert "prepare_spawn_audit_read_repository" in public
        for banned in (
            "prepare_spawn_audit_write_repository",
            "prepare_spawn_audit_repair_repository",
        ):
            assert banned not in public
        # The lookup writes nothing: the durable tables are unchanged.
        assert store.conn.execute(
            f"SELECT COUNT(*) FROM {CHECKPOINT_TABLE}"
        ).fetchone()[0] == 1
