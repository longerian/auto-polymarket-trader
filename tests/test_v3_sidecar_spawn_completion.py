"""Hermetic V3-04V3c4c2 current-parent-fenced SPAWN completion tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the c4c2 completion
boundary against the real strict repository over one genuine c4c1
``SidecarSpawnTerminalInventory`` minted by the unchanged predecessor
chain, loaded file-direct from the focused c4c1/c4b3b/c4b2/c4b1
suites. The mandatory acceptance matrix is covered end to end: the
one nonempty all-accepted sequence-4 append with unchanged
provider/child/table counts and exact replay; the closed
rejected-units/empty policy blockers with zero IO and the
unknown-outcome input impossibility; constructor and entry rejection
of forged/copied/replaced/subclassed/serialized/nested-mutated
inventories with zero port calls; the durable-truth family —
per-unit attempt/outcome/history disappearance, valid foreign
replacement, recorded-time drift, corruption, failure, and
uncertainty — rejecting before any append; the complete prefix family
— short, foreign, drifted, digest/id-changed, conflicting, exact, and
advanced chains that never replay the historical slot 4; the
ownership/time fence family including reclaim, the final authorized
attempt, and after-read drift; two-connection atomicity with at most
one append and one row; the one-read failure resolution family
including absent/conflicting/advanced/unavailable/corrupt reads and
the fixed commit-unknown; the returned-row reconstruction matrix; the
committed-result seal including recorded time and the object-bound
capability against copy/replace/subclass/duck/reuse attacks; the
secret-safety of every public repr and error; and the closed
source/import/API surface including byte-for-byte predecessor source
identity. Only hermetic in-memory fake ports and isolated tmp_path
stores run here; no real provider, network, process, credential,
filesystem-under-test, Agent, backend, runtime, spawn call, V2, or
production surface is touched, and exactly-once external effects are
never claimed.
"""

import ast
import copy
import dataclasses
import hashlib
import importlib.util
import pickle
import sqlite3
import threading
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.application import (
    SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
    CompleteSidecarSpawnRequest,
    SidecarSpawnCompletionCommitUnknown,
    SidecarSpawnCompletionDisposition,
    SidecarSpawnCompletionRejection,
    SidecarSpawnCompletionResult,
    SidecarSpawnCompletionService,
    SidecarSpawnEffectProofRejection,
    SidecarSpawnTerminalInventoryClassification,
)
from trader.application.sidecar_spawn_completion import (
    _mint_completion,
    _validate_genuine_spawn_completion_result,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobTransition,
    JobTransitionKind,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    JobEventCorruption,
    JobSnapshotCorruption,
    SidecarCheckpointConflict,
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarOccurrenceCorruption,
    SidecarStoreError,
)
from trader.persistence.sidecar_checkpoint import (
    derive_sidecar_checkpoint_id,
    sidecar_checkpoint_semantic_fingerprint,
)

# The focused c4c1 suite is the single source of the genuine
# predecessor scene harness (which itself loads the c4b3b, c4b2, and
# c4b1 suites); loading it file-direct keeps this suite synchronized
# with the real c4a/c4b1/c4b2/c4b3a/c4b3b/c4c1 chain instead of
# copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c1_spawn_completion_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_terminal_inventory.py",
)
c4c1 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c1)
c4b3b = c4c1.c4b3b
c4b2 = c4c1.c4b2
c4b1 = c4b2.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
NOW = c4b1.NOW
SCHEDULED_AT = c4b1.SCHEDULED_AT
DEADLINE = c4b1.DEADLINE
LEASE_UNTIL = NOW + timedelta(hours=1)
MID_LEASE = c4b1.MID_LEASE
LATER_THAN_MID_LEASE = MID_LEASE + timedelta(seconds=1)
AFTER_RECLAIM = NOW + timedelta(minutes=90)
SHA_A = "a" * 64
OWNER_A = c4b1.OWNER_A
OWNER_B = c4b1.OWNER_B
SENTINEL_CLAIM = "s3cr3t-SENTINEL-zzz"
ERROR = ErrorClassification(
    error_class=ErrorClass.DETERMINISTIC, error_scope=ErrorScope.OCCURRENCE
)
DEADLINE_ERROR = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)

COMMITTED = SidecarSpawnCompletionDisposition.COMMITTED
REJECTED_BLOCKED = SidecarSpawnCompletionDisposition.REJECTED_UNITS_BLOCKED
EMPTY_BLOCKED = SidecarSpawnCompletionDisposition.EMPTY_INVENTORY_BLOCKED
MISMATCH = SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH
NOT_AT_INTENT = SidecarSpawnCompletionDisposition.NOT_AT_SPAWN_INTENT
CONFLICT = SidecarSpawnCompletionDisposition.SPAWN_COMPLETION_CONFLICT
ALREADY_ADVANCED = SidecarSpawnCompletionDisposition.ALREADY_ADVANCED
OWNERSHIP_REQUIRED = SidecarSpawnCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED
TERMINAL_PARENT = SidecarSpawnCompletionDisposition.TERMINAL_PARENT
FENCE_REJECTED = SidecarSpawnCompletionDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
STATE_CHANGED = SidecarSpawnCompletionDisposition.CURRENT_STATE_CHANGED

#: Predecessor source digests at the frozen plan commit 8687d79; this
#: slice must leave every one of these modules byte-for-byte unchanged.
_PREDECESSOR_SOURCE_DIGESTS = {
    "trader/application/sidecar_spawn_intent.py": (
        "ea758b1ba68d33a3ccf446a44d18d10d14371964d17e80b04f24077a68fed126"
    ),
    "trader/application/sidecar_spawn_attempt_request.py": (
        "e77eefb5d3ec1c48c4acd941f5f30a38396ea7c6819d2addad585e3fa6d1ef24"
    ),
    "trader/application/sidecar_spawn_provider_outcome.py": (
        "cdb6ce6fe7c810c59407f6bd7e7282fe4ed0834a258604cbe7e01bb31e80b9c7"
    ),
    "trader/application/sidecar_spawn_provider_reconciliation.py": (
        "8b8047c0e7fa0a4e641d91f4c6fc8837b5a35939bdb8a510fa6e4aa95a60292e"
    ),
    "trader/application/sidecar_spawn_effect_proof.py": (
        "798a2452a580f504a3f8eeef40de422db48f5403f221c109d3e890c59a0dd5e1"
    ),
    "trader/application/sidecar_spawn_terminal_inventory.py": (
        "4f58ad485cd21b1c6ff9c51619dad875c3e4223c0d81831fe8762c1a3ee3583f"
    ),
    "trader/persistence/sidecar_spawn_attempt_request.py": (
        "1f763caf532760daa9aaa94938dc6d79400c150310d9ab80dcdd7f96feea2355"
    ),
    "trader/persistence/sidecar_spawn_provider_outcome.py": (
        "60cfbcdbaf839048b307c9b518589a54f2fcdf376a225b84ae7e9a315891a24b"
    ),
    "trader/persistence/sidecar_spawn_provider_reconciliation.py": (
        "788f46eb4f3daf9aee0e244ca2e83279f2f1ed0c9843ada8acbe6f705e78fd41"
    ),
    "trader/persistence/sidecar_checkpoint.py": (
        "104961c9b006c55a7cf27e23b71c0c91345b3dc09a6736fd912bc895ba9700d2"
    ),
    "trader/persistence/sidecar_prepare_manifest.py": (
        "84f51da806dc06840a2cc125834c5124d055f4630eb52d4e48d95c5fb8e4ec76"
    ),
    "trader/persistence/serialization.py": (
        "f45792bd8808c73c76597fd747faa6352a4e7bfdde3e433cf94a695d0080c036"
    ),
    "trader/persistence/job_repository.py": (
        "53921a932aa56891e4a4266f6e2a6685ceaa7ecb201371cdcca97d42b50dd698"
    ),
    "trader/persistence/job_events.py": (
        "88ef2035f75e3130b451abe1641e3b1839cb7d3d2ad18f91519e8efe9807bb6f"
    ),
    # V3-04V3d4c5b re-froze this digest: the repository gained the two
    # additive task-binding evidence methods (new acceptance and read
    # edges only; the manifest-only semantics above are unchanged).
    # V3-04V3e1a re-froze this digest again: the two frozen manifest
    # and spawn-attempt record revalidations moved verbatim into
    # module-level no-transaction binding validators of this same
    # module, with the two repository methods delegating to them, so
    # the read-only prepare/spawn audit seam reuses the exact frozen
    # revalidations inside its own single read view (behavior, typed
    # categories, fixed texts, and public APIs unchanged).
    "trader/persistence/sidecar_repository.py": (
        "eb381695105f59f50b96be18026fb9a7e26985dc877b7eb460acc1a4fd68050c"
    ),
}


# -- scene and port plumbing ---------------------------------------------------------


def _accepted_inventory(scene):
    """One genuine all-accepted original-truth inventory per unit."""

    return c4c1._verify(
        scene.repository,
        scene.spawn_result,
        c4c1._accepted_inventory_proofs(scene),
    )


def _mixed_inventory(scene):
    """One genuine mixed inventory with accepted and rejected units."""

    accepted_1, _ = c4c1._terminal_original(scene, 1, c4c1._accepted("run-1"))
    rejected_2, _ = c4c1._terminal_original(scene, 2, c4b2._rejected)
    reconciled_3, _ = c4c1._terminal_reconciled(
        scene,
        3,
        state=c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
        handle="reconciled-run-3",
    )
    rejected_4, _ = c4c1._terminal_reconciled(
        scene,
        4,
        state=c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    )
    return c4c1._verify(
        scene.repository,
        scene.spawn_result,
        (accepted_1, rejected_2, reconciled_3, rejected_4),
    )


def _all_rejected_inventory(scene):
    proofs = tuple(
        c4c1._terminal_original(scene, ordinal, c4b2._rejected)[0]
        for ordinal in range(1, 5)
    )
    return c4c1._verify(scene.repository, scene.spawn_result, proofs)


def _reconciled_accepted_inventory(scene):
    """One genuine all-accepted inventory closed by reconciliation."""

    proofs = tuple(
        c4c1._terminal_reconciled(
            scene,
            ordinal,
            state=c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
            handle=f"reconciled-run-{ordinal}",
        )[0]
        for ordinal in range(1, 5)
    )
    return c4c1._verify(scene.repository, scene.spawn_result, proofs)


class _Port:
    """Test-only counting completion port over one repository.

    Records every port call by name and every submitted command, and
    supports one optional per-read override (keyed by method name, fed
    the read key), one optional custom append, and one optional hook
    run immediately before the delegated append — the read/append
    TOCTOU seam.
    """

    def __init__(self, repository, *, reads=None, append=None, before_append=None):
        self._repository = repository
        self._reads = dict(reads or {})
        self._append = append
        self._before_append = before_append
        self.calls: list[str] = []
        self.append_calls = 0
        self.commands: list[SidecarCheckpointCommand] = []

    def _read(self, name: str, key: str):
        self.calls.append(name)
        override = self._reads.get(name)
        if override is not None:
            return override(key)
        return getattr(self._repository, name)(key)

    def get(self, occurrence_id: str):
        return self._read("get", occurrence_id)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        return self._read("get_spawn_provider_attempt", provider_idempotency_key)

    def get_spawn_provider_outcome(self, authorization_id):
        return self._read("get_spawn_provider_outcome", authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        return self._read("list_spawn_provider_reconciliations", authorization_id)

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        if self._before_append is not None:
            self._before_append()
        if self._append is not None:
            return self._append(command)
        return self._repository.append_checkpoint(command)


class _Rival:
    """One rival connection's sidecar repository on the same store."""

    def __init__(self, tmp_path, name: str) -> None:
        self._tmp_path = tmp_path
        self._name = name

    def __enter__(self):
        self._store = CandidateStore.open(self._tmp_path / self._name)
        return self._store.sidecar_repository()

    def __exit__(self, *exc_info) -> None:
        self._store.close()


def _apply(store: CandidateStore, transition: JobTransition) -> None:
    store.job_repository().apply_transition("job-dr-1", transition)


def _requeue(store: CandidateStore) -> None:
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.REQUEUE,
            idempotency_key="requeue-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        ),
    )


def _claim_again(store: CandidateStore) -> None:
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key="claim-2",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            lease_owner=OWNER_B[0],
            claim_token=OWNER_B[1],
            lease_until=DEADLINE - timedelta(minutes=30),
        ),
    )


def _fail(store: CandidateStore) -> None:
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.FAIL,
            idempotency_key="fail-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
            error_classification=ERROR,
        ),
    )


def _complete(store: CandidateStore) -> None:
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.COMPLETE,
            idempotency_key="complete-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
            output_ref="runs/run-1/outputs.json",
            output_hash="b" * 64,
        ),
    )


def _expire(store: CandidateStore) -> None:
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.EXPIRE,
            idempotency_key="expire-1",
            expected_attempt_count=1,
            occurred_at=DEADLINE,
            error_classification=DEADLINE_ERROR,
        ),
    )


def _reclaim_to(
    store: CandidateStore,
    owner,
    *,
    suffix: str,
    at: datetime,
    lease_until: datetime,
) -> None:
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key=f"reclaim-{suffix}",
            expected_attempt_count=int(suffix),
            occurred_at=at,
            lease_owner=owner[0],
            claim_token=owner[1],
            lease_until=lease_until,
        ),
    )
    _apply(
        store,
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key=f"start-after-{suffix}",
            expected_attempt_count=int(suffix) + 1,
            occurred_at=at,
            claim_token=owner[1],
        ),
    )


_STATUS_SETUPS = {
    "running": lambda store: None,
    "scheduled": _requeue,
    "claimed": lambda store: (_requeue(store), _claim_again(store)),
    "completed": _complete,
    "failed": _fail,
    "expired": _expire,
}


def _foreign_row(repository, sequence: int):
    """Append one foreign fixture row at the next chain boundary."""

    chain = repository.get("occ-dr-1").checkpoints
    phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[sequence - 1]
    head = chain[-1]
    return repository.append_checkpoint(
        SidecarCheckpointCommand(
            occurrence_id="occ-dr-1",
            phase=phase,
            kind=kind,
            idempotency_key=f"fx-rival-{sequence}",
            operation_key=(
                head.operation_key
                if kind is SidecarCheckpointKind.COMPLETED
                else f"fx-op-{phase.value}-rival"
            ),
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
            predecessor_checkpoint_id=head.checkpoint_id,
            evidence=(
                SidecarEvidenceRef(ref=f"evidence://rival-{sequence}", sha256=SHA_A),
            ),
        )
    )


def _rebind(record: SidecarCheckpointRecord, **changes):
    """Rebuild one checkpoint record with recomputed identity fields."""

    updated = dataclasses.replace(record, **changes)
    fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id=updated.occurrence_id,
        parent_job_id=updated.parent_job_id,
        sequence=updated.sequence,
        phase=updated.phase,
        kind=updated.kind,
        operation_key=updated.operation_key,
        authorized_attempt_count=updated.authorized_attempt_count,
        occurred_at=updated.occurred_at,
        predecessor_checkpoint_id=updated.predecessor_checkpoint_id,
        predecessor_fingerprint=updated.predecessor_fingerprint,
        evidence=updated.evidence,
    )
    checkpoint_id = derive_sidecar_checkpoint_id(
        updated.occurrence_id, updated.idempotency_key, fingerprint
    )
    return dataclasses.replace(
        updated, semantic_fingerprint=fingerprint, checkpoint_id=checkpoint_id
    )


def _occurrence_with(repository, checkpoints):
    """Rebuild the durable occurrence over one drifted tuple."""

    return dataclasses.replace(
        repository.get("occ-dr-1"), checkpoints=tuple(checkpoints)
    )


def _fixed_occurrence_port(repository, occurrence, **kwargs):
    """One port whose occurrence read serves one fixed value."""

    return _Port(repository, reads={"get": lambda _key: occurrence}, **kwargs)


def _request(
    inventory,
    *,
    attempt: int = 1,
    occurred_at: datetime = MID_LEASE,
    claim_token: object = OWNER_A[1],
) -> CompleteSidecarSpawnRequest:
    return CompleteSidecarSpawnRequest(
        inventory=inventory,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=claim_token,
    )


def _complete_spawn(port, request):
    return SidecarSpawnCompletionService(port).complete_spawn(request)


def _row_count(path: Path, table: str) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def _checkpoint_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT sequence, phase, kind, idempotency_key, "
                "operation_key FROM daily_review_sidecar_checkpoints "
                "ORDER BY sequence"
            )
        ]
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


def _unit_provider_key(proof) -> str:
    return proof.attempt_record.authorization.provider_request.provider_idempotency_key


def _unit_authorization_id(proof) -> str:
    return proof.attempt_record.authorization.authorization_id


def _unit_scoped_read(repository, proof, *, name, value):
    """One per-unit read substitution for one exact unit key."""

    key = (
        _unit_provider_key(proof)
        if name == "get_spawn_provider_attempt"
        else _unit_authorization_id(proof)
    )

    def override(read_key):
        if read_key == key:
            return value
        return getattr(repository, name)(read_key)

    return override


def _is_hex_key(value: str, prefix: str) -> bool:
    return (
        type(value) is str
        and value.startswith(prefix)
        and len(value) == len(prefix) + 64
        and all(char in "0123456789abcdef" for char in value[len(prefix) :])
    )


# -- 1. the one valid inventory-gated append ----------------------------------------


def test_nonempty_accepted_inventory_appends_one_sequence_4(tmp_path):
    name = "happy.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        intent = inventory.spawn_intent_result.checkpoint
        before = {
            table: _row_count(tmp_path / name, table)
            for table in (
                "jobs",
                "job_transition_events",
                "daily_review_sidecar_spawn_provider_attempts",
                "daily_review_sidecar_spawn_provider_outcomes",
                "daily_review_sidecar_spawn_provider_reconciliations",
                "daily_review_sidecar_spawn_attempt_requests",
            )
        }
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is COMMITTED
        assert result.occurrence_id == "occ-dr-1"
        assert result.inventory is inventory
        record = result.checkpoint
        assert record is not None
        assert record.sequence == 4
        assert record.phase is SidecarPhase.SPAWN
        assert record.kind is SidecarCheckpointKind.COMPLETED
        assert record.occurrence_id == "occ-dr-1"
        assert record.parent_job_id == intent.parent_job_id
        assert record.operation_key == intent.operation_key
        assert record.predecessor_checkpoint_id == intent.checkpoint_id
        assert record.predecessor_fingerprint == intent.semantic_fingerprint
        assert record.authorized_attempt_count == 1
        assert record.occurred_at == MID_LEASE
        descriptor = inventory.spawn_intent_result.descriptor
        assert record.evidence == (
            SidecarEvidenceRef(
                ref=inventory.inventory_id,
                sha256=inventory.inventory_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=descriptor.descriptor_id,
                sha256=descriptor.descriptor_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=intent.checkpoint_id, sha256=intent.semantic_fingerprint
            ),
        )
        assert _is_hex_key(
            record.idempotency_key,
            SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
        )
        assert record.idempotency_key == (_mint_completion(inventory).idempotency_key)
        _validate_genuine_spawn_completion_result(result)
        # One occurrence read, then the per-unit attempt/outcome/
        # history triple in canonical descriptor order, then one
        # append, then the one final-head confirmation read; the
        # strict five-method port surface only, with exactly two
        # occurrence reads and one append in total.
        assert port.calls == [
            "get",
            "get_spawn_provider_attempt",
            "get_spawn_provider_outcome",
            "list_spawn_provider_reconciliations",
        ] * 1 + [
            "get_spawn_provider_attempt",
            "get_spawn_provider_outcome",
            "list_spawn_provider_reconciliations",
        ] * 3 + ["get"]
        assert port.calls.count("get") == 2
        assert port.append_calls == 1
        assert port.commands == [
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=SidecarPhase.SPAWN,
                kind=SidecarCheckpointKind.COMPLETED,
                idempotency_key=record.idempotency_key,
                operation_key=intent.operation_key,
                expected_attempt_count=1,
                occurred_at=MID_LEASE,
                claim_token=OWNER_A[1],
                predecessor_checkpoint_id=intent.checkpoint_id,
                evidence=record.evidence,
            )
        ]
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 4
        assert rows[-1] == (
            4,
            "spawn",
            "completed",
            record.idempotency_key,
            intent.operation_key,
        )
        # No provider row, child job, or any other table changed.
        after = {table: _row_count(tmp_path / name, table) for table in before}
        assert after == before


def test_reconciled_all_accepted_inventory_also_commits(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        inventory = _reconciled_accepted_inventory(scene)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is COMMITTED
        assert all(p.reconciliation_history != () for p in inventory.proofs)
        assert port.append_calls == 1


def test_exact_prefix4_replay_returns_committed_without_new_write(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        inventory = _accepted_inventory(scene)
        first = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert first.disposition is COMMITTED
        port = _Port(scene.repository)
        second = _complete_spawn(port, _request(inventory))
        assert second.disposition is COMMITTED
        assert second.checkpoint == first.checkpoint
        assert second.checkpoint.checkpoint_id == (first.checkpoint.checkpoint_id)
        # Replay revalidates the durable evidence and confirms the
        # current head through the one final strict read, yet
        # authorizes no new write and needs no second append.
        assert port.append_calls == 0
        assert port.calls == [
            "get",
            "get_spawn_provider_attempt",
            "get_spawn_provider_outcome",
            "list_spawn_provider_reconciliations",
        ] * 1 + [
            "get_spawn_provider_attempt",
            "get_spawn_provider_outcome",
            "list_spawn_provider_reconciliations",
        ] * 3 + ["get"]
        assert port.calls.count("get") == 2
        assert len(_checkpoint_rows(tmp_path / "replay.db")) == 4


def test_real_repository_satisfies_the_port_surface(tmp_path):
    with c4b1._attempt_scene(tmp_path, "port.db") as scene:
        inventory = _accepted_inventory(scene)
        # The concrete repository satisfies the Protocol structurally
        # with no wrapper: the service accepts it directly.
        result = _complete_spawn(scene.repository, _request(inventory))
        assert result.disposition is COMMITTED


# -- 2. closed policy: rejected units, empty, unknown --------------------------------


def test_mixed_rejected_inventory_blocks_with_zero_io(tmp_path):
    with c4b1._attempt_scene(tmp_path, "mixed.db") as scene:
        inventory = _mixed_inventory(scene)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is REJECTED_BLOCKED
        assert result.checkpoint is None
        assert result.occurrence_id == "occ-dr-1"
        # Accepted effects stay represented; the disposition is never
        # a relabeled no-spawn success.
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
        )
        assert port.calls == []
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / "mixed.db")) == 3


def test_all_rejected_inventory_blocks_with_zero_io(tmp_path):
    with c4b1._attempt_scene(tmp_path, "all-rejected.db") as scene:
        inventory = _all_rejected_inventory(scene)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is REJECTED_BLOCKED
        assert port.calls == []
        assert port.append_calls == 0


def test_genuine_empty_inventory_blocks_with_zero_io(tmp_path):
    with c4b1._zero_unit_scene(tmp_path, "empty.db") as spawn_result:
        with CandidateStore.open(tmp_path / "empty.db") as store:
            inventory = c4c1._verify(store.sidecar_repository(), spawn_result, ())
            assert inventory.classification is (
                SidecarSpawnTerminalInventoryClassification.EMPTY
            )
            port = _Port(store.sidecar_repository())
            result = _complete_spawn(port, _request(inventory))
            assert result.disposition is EMPTY_BLOCKED
            assert result.checkpoint is None
            assert port.calls == []
            assert port.append_calls == 0


def test_unknown_outcome_scene_cannot_produce_inventory_input(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unknown.db") as scene:
        pair = c4c1._dispatch(scene, 1, c4b2._provider_unknown)
        # An unresolved UNKNOWN never mints a c4b3b proof, so no
        # inventory — and no completion input — can exist for it.
        with pytest.raises(SidecarSpawnEffectProofRejection):
            c4b3b._verify(scene.repository, pair.attempt_record, pair.outcome_record)


# -- 3. genuine input: construction and entry hostility ------------------------------


def test_request_rejects_non_inventory_values_with_zero_port_calls(tmp_path):
    with c4b1._attempt_scene(tmp_path, "input.db") as scene:
        inventory = _accepted_inventory(scene)
        for hostile in (
            None,
            "inventory",
            7,
            SimpleNamespace(inventory=inventory),
            (inventory,),
            c4c1.VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=inventory.spawn_intent_result,
                proofs=inventory.proofs,
            ),
        ):
            with pytest.raises(ValueError):
                CompleteSidecarSpawnRequest(
                    inventory=hostile,
                    expected_attempt_count=1,
                    occurred_at=MID_LEASE,
                    claim_token=OWNER_A[1],
                )


def test_tampered_exact_class_inventory_rejects_at_request_and_entry(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tamper.db") as scene:
        inventory = _accepted_inventory(scene)
        request = _request(inventory)
        # A reflectively mutated inventory fingerprint breaks the c4c1
        # seal: construction and entry both reject with zero port IO.
        object.__setattr__(inventory, "inventory_fingerprint", "0" * 64)
        with pytest.raises(c4c1.SidecarSpawnTerminalInventoryRejection):
            _request(inventory)
        port = _Port(scene.repository)
        with pytest.raises(TypeError):
            _complete_spawn(port, request)
        assert port.calls == []
        # A nested recorded-time mutation of the carried sequence-3
        # record is likewise detected by the c4c1 handoff.
        fresh = _accepted_inventory(scene)
        intent = fresh.spawn_intent_result.checkpoint
        object.__setattr__(intent, "recorded_at", MID_LEASE + timedelta(1))
        with pytest.raises(c4c1.SidecarSpawnTerminalInventoryRejection):
            _request(fresh)


def test_request_scalar_contract_is_frozen_bounded_and_secret_safe(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scalar.db") as scene:
        inventory = _accepted_inventory(scene)
        for bad_attempt in (True, "1", 1.0, None, 0, -1):
            with pytest.raises(ValueError, match="expected_attempt_count"):
                _request(inventory, attempt=bad_attempt)
        for bad_time in (
            datetime(2026, 10, 5, 10, 30),
            datetime(2026, 10, 5, 12, 30, tzinfo=timezone(timedelta(hours=2))),
            "2026-10-05T10:00:00Z",
            None,
        ):
            with pytest.raises(ValueError, match="UTC"):
                _request(inventory, occurred_at=bad_time)
        for bad_token in ("", "   ", 5, None, "x" * 257):
            with pytest.raises(ValueError, match="claim_token"):
                _request(inventory, claim_token=bad_token)
        request = _request(inventory, claim_token=SENTINEL_CLAIM)
        assert repr(request) == "<sidecar spawn completion request>"
        assert SENTINEL_CLAIM not in repr(request)


class _DateTimeSub(datetime):
    pass


def test_request_rejects_datetime_subclass_and_bool_attempt(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tz.db") as scene:
        inventory = _accepted_inventory(scene)
        with pytest.raises(ValueError, match="UTC"):
            _request(
                inventory,
                occurred_at=_DateTimeSub(2026, 10, 5, 10, 30, tzinfo=UTC),
            )
        with pytest.raises(ValueError, match="expected_attempt_count"):
            _request(inventory, attempt=True)
        # The genuine boundary value itself constructs.
        assert _request(inventory, occurred_at=MID_LEASE) is not None


def test_service_entry_reruns_every_request_invariant(tmp_path):
    with c4b1._attempt_scene(tmp_path, "entry.db") as scene:
        inventory = _accepted_inventory(scene)
        port = _Port(scene.repository)
        for hostile in (None, "request", SimpleNamespace()):
            with pytest.raises(TypeError):
                _complete_spawn(port, hostile)
        request = _request(inventory)
        object.__setattr__(inventory, "classification", None)
        with pytest.raises(TypeError):
            _complete_spawn(port, request)
        assert port.calls == []
        assert port.append_calls == 0


def test_service_requires_the_exact_five_method_port_surface(tmp_path):
    with c4b1._attempt_scene(tmp_path, "surface.db") as scene:
        repository = scene.repository

        class _Missing:
            def get(self, occurrence_id):
                return repository.get(occurrence_id)

        with pytest.raises(TypeError, match="exposing"):
            SidecarSpawnCompletionService(_Missing())

        class _RaisingProperty:
            @property
            def get(self):
                raise RuntimeError("SENTINEL property")

        with pytest.raises(TypeError, match="interface failed"):
            SidecarSpawnCompletionService(_RaisingProperty())


# -- 4. durable terminal-evidence truth ----------------------------------------------


@pytest.mark.parametrize(
    "method",
    [
        "get_spawn_provider_attempt",
        "get_spawn_provider_outcome",
        "list_spawn_provider_reconciliations",
    ],
)
def test_per_unit_evidence_disappearance_rejects_before_append(tmp_path, method):
    with c4b1._attempt_scene(tmp_path, f"absent-{method}.db") as scene:
        inventory = _reconciled_accepted_inventory(scene)
        proof = inventory.proofs[1]
        port = _Port(
            scene.repository,
            reads={
                method: _unit_scoped_read(
                    scene.repository, proof, name=method, value=None
                )
            },
        )
        with pytest.raises(SidecarSpawnCompletionRejection):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 0
        # The failing unit stops the traversal immediately: units
        # after it are never read.
        assert port.calls.count(method) == 2


def test_valid_foreign_replacement_rejects_before_append(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign-unit.db") as scene:
        inventory = _accepted_inventory(scene)
        proof = inventory.proofs[0]
        record = c4b2._record_attempt(scene, unit_ordinal=1)
        foreign_attempt, foreign_outcome = c4c1._rebuilt_accepted_pair(
            record, "foreign-handle"
        )
        port = _Port(
            scene.repository,
            reads={
                "get_spawn_provider_attempt": _unit_scoped_read(
                    scene.repository,
                    proof,
                    name="get_spawn_provider_attempt",
                    value=foreign_attempt,
                ),
                "get_spawn_provider_outcome": _unit_scoped_read(
                    scene.repository,
                    proof,
                    name="get_spawn_provider_outcome",
                    value=foreign_outcome,
                ),
            },
        )
        with pytest.raises(SidecarSpawnCompletionRejection):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 0


def test_unit_recorded_time_drift_rejects_before_append(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift-unit.db") as scene:
        inventory = _accepted_inventory(scene)
        proof = inventory.proofs[2]
        drifted = dataclasses.replace(
            proof.outcome_record,
            recorded_at=proof.outcome_record.recorded_at + timedelta(1),
        )
        port = _Port(
            scene.repository,
            reads={
                "get_spawn_provider_outcome": _unit_scoped_read(
                    scene.repository,
                    proof,
                    name="get_spawn_provider_outcome",
                    value=drifted,
                )
            },
        )
        with pytest.raises(SidecarSpawnCompletionRejection):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 0


def test_history_drift_rejects_before_append(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift-history.db") as scene:
        inventory = _reconciled_accepted_inventory(scene)
        proof = inventory.proofs[0]
        port = _Port(
            scene.repository,
            reads={
                "list_spawn_provider_reconciliations": _unit_scoped_read(
                    scene.repository,
                    proof,
                    name="list_spawn_provider_reconciliations",
                    value=(),
                )
            },
        )
        with pytest.raises(SidecarSpawnCompletionRejection):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 0


def test_hostile_occurrence_read_rejects_with_fixed_text(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-read.db") as scene:
        inventory = _accepted_inventory(scene)

        def raise_hostile(_key):
            raise RuntimeError("SENTINEL read failure")

        port = _Port(scene.repository, reads={"get": raise_hostile})
        with pytest.raises(SidecarSpawnCompletionRejection) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__
        assert port.append_calls == 0


def test_corrupt_durable_chain_rejects_before_append(tmp_path):
    name = "corrupt-read.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        scene.store.close()
        _mutate(
            tmp_path / name,
            "UPDATE daily_review_sidecar_checkpoints SET "
            "semantic_fingerprint = '" + "c" * 64 + "' WHERE sequence = 3",
        )
        clean = CandidateStore.open(tmp_path / name)
        try:
            port = _Port(clean.sidecar_repository())
            with pytest.raises(SidecarCheckpointCorruption) as excinfo:
                _complete_spawn(port, _request(inventory))
            assert "c" * 64 not in str(excinfo.value)
            assert excinfo.value.__cause__ is None
            assert port.append_calls == 0
        finally:
            clean.close()


# -- 4b. review R1: exact read/append categories and nested parent identity ----------


_READ_CATEGORY_TEXTS = {
    SidecarStoreError: (
        "the spawn completion occurrence read is unavailable; no "
        "spawn completion outcome is decided and durable state must "
        "be resolved by exact replay or read"
    ),
    SidecarOccurrenceCorruption: (
        "the spawn completion occurrence read decoded a corrupt "
        "occurrence scene; no spawn completion outcome is decided"
    ),
    SidecarCheckpointCorruption: (
        "the spawn completion occurrence read decoded a corrupt "
        "checkpoint chain; no spawn completion outcome is decided"
    ),
    JobSnapshotCorruption: (
        "the spawn completion occurrence read decoded a corrupt parent "
        "job snapshot; no spawn completion outcome is decided"
    ),
    JobEventCorruption: (
        "the spawn completion occurrence read decoded a corrupt parent "
        "job event chain; no spawn completion outcome is decided"
    ),
}


@pytest.mark.parametrize(
    "error_class",
    [
        SidecarStoreError,
        SidecarOccurrenceCorruption,
        SidecarCheckpointCorruption,
        JobSnapshotCorruption,
        JobEventCorruption,
    ],
)
def test_known_read_failures_keep_exact_categories_at_initial_read(
    tmp_path, error_class
):
    with c4b1._attempt_scene(tmp_path, f"stage-initial-{error_class.__name__}.db") as (
        scene
    ):
        inventory = _accepted_inventory(scene)

        def hostile_get(_key):
            raise error_class("SENTINEL injected read failure")

        port = _Port(scene.repository, reads={"get": hostile_get})
        with pytest.raises(error_class) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert str(excinfo.value) == _READ_CATEGORY_TEXTS[error_class]
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__
        assert port.append_calls == 0


@pytest.mark.parametrize(
    "error_class",
    [
        SidecarStoreError,
        SidecarOccurrenceCorruption,
        SidecarCheckpointCorruption,
        JobSnapshotCorruption,
        JobEventCorruption,
    ],
)
def test_known_read_failures_keep_exact_categories_at_resolution_read(
    tmp_path, error_class
):
    with c4b1._attempt_scene(tmp_path, f"stage-resolve-{error_class.__name__}.db") as (
        scene
    ):
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            raise error_class("SENTINEL resolution failure")

        def reject_append(command: SidecarCheckpointCommand):
            raise SidecarCheckpointRejection("injected rejection")

        port = _Port(
            scene.repository,
            reads={"get": scripted_get},
            append=reject_append,
        )
        with pytest.raises(error_class) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert str(excinfo.value) == _READ_CATEGORY_TEXTS[error_class]
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 1
        assert state["reads"] == 2


def test_unexpected_read_errors_remain_the_fixed_application_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "stage-unexpected.db") as scene:
        inventory = _accepted_inventory(scene)

        def hostile_get(_key):
            raise RuntimeError("SENTINEL unexpected read")

        port = _Port(scene.repository, reads={"get": hostile_get})
        with pytest.raises(SidecarSpawnCompletionRejection) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 0


@pytest.mark.parametrize(
    "statements, error_class, fixed_text",
    [
        (
            ("UPDATE jobs SET input_hash = 'zz' WHERE job_id = 'job-dr-1'",),
            JobSnapshotCorruption,
            "the spawn completion occurrence read decoded a corrupt "
            "parent job snapshot; no spawn completion outcome is "
            "decided",
        ),
        (
            (
                "UPDATE job_transition_events SET result_json = '{' "
                "WHERE id = (SELECT MIN(id) FROM job_transition_events)",
            ),
            JobEventCorruption,
            "the spawn completion occurrence read decoded a corrupt "
            "parent job event chain; no spawn completion outcome is "
            "decided",
        ),
    ],
)
def test_genuine_parent_corruption_keeps_category_at_initial_read(
    tmp_path, statements, error_class, fixed_text
):
    name = f"parent-read-{error_class.__name__}.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        scene.store.close()
        _mutate(tmp_path / name, *statements)
        clean = CandidateStore.open(tmp_path / name)
        try:
            port = _Port(clean.sidecar_repository())
            with pytest.raises(error_class) as excinfo:
                _complete_spawn(port, _request(inventory))
            assert str(excinfo.value) == fixed_text
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__
            assert port.append_calls == 0
            assert port.calls.count("get") == 1
        finally:
            clean.close()


@pytest.mark.parametrize(
    "statements, error_class, fixed_text",
    [
        (
            ("UPDATE jobs SET input_hash = 'zz' WHERE job_id = 'job-dr-1'",),
            JobSnapshotCorruption,
            "the spawn completion append decoded a corrupt parent job "
            "snapshot; no committed result is returned",
        ),
        (
            (
                "UPDATE job_transition_events SET result_json = '{' "
                "WHERE id = (SELECT MIN(id) FROM job_transition_events)",
            ),
            JobEventCorruption,
            "the spawn completion append decoded a corrupt parent job "
            "event chain; no committed result is returned",
        ),
    ],
)
def test_genuine_parent_corruption_keeps_category_at_append(
    tmp_path, statements, error_class, fixed_text
):
    name = f"parent-append-{error_class.__name__}.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        path = tmp_path / name

        def corrupt_parent_before_append() -> None:
            _mutate(path, *statements)

        port = _Port(scene.repository, before_append=corrupt_parent_before_append)
        with pytest.raises(error_class) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert str(excinfo.value) == fixed_text
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__
        # Durable parent corruption is never commit-uncertainty
        # evidence: exactly the initial read and the one append, with
        # no resolution read and no retry.
        assert port.calls.count("get") == 1
        assert port.append_calls == 1


def test_malformed_returned_occurrence_structures_are_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "malformed.db") as scene:
        inventory = _accepted_inventory(scene)

        def serves(value):
            return lambda _key: value

        # A non-occurrence structure is the explicit occurrence-level
        # corruption category, never a state disposition or a generic
        # application rejection.
        for hostile in (SimpleNamespace(), "occurrence", {"occurrence_id": "occ-dr-1"}):
            port = _Port(scene.repository, reads={"get": serves(hostile)})
            with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
                _complete_spawn(port, _request(inventory))
            assert excinfo.value.__cause__ is None
            assert port.append_calls == 0
        # Occurrence-level shape: a reflectively imposed non-tuple
        # checkpoint container on an exact occurrence object.
        occurrence = scene.repository.get("occ-dr-1")
        object.__setattr__(occurrence, "checkpoints", "checkpoints")
        port = _Port(scene.repository, reads={"get": serves(occurrence)})
        with pytest.raises(SidecarOccurrenceCorruption):
            _complete_spawn(port, _request(inventory))
        # A constructor-valid empty prefix stays a disposition, never
        # corruption: the not-at-intent outcome answers it.
        port = _Port(
            scene.repository,
            reads={"get": serves(_occurrence_with(scene.repository, ()))},
        )
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is NOT_AT_INTENT
        # Checkpoint-level shape: an impostor nested evidence digest
        # passes the occurrence constructor yet fails the rerun
        # record/evidence constructors.
        occurrence = scene.repository.get("occ-dr-1")
        records = list(occurrence.checkpoints)
        object.__setattr__(records[0].evidence[0], "sha256", "not-a-digest")
        port = _Port(scene.repository, reads={"get": serves(occurrence)})
        with pytest.raises(SidecarCheckpointCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "not-a-digest" not in str(excinfo.value)
        assert port.append_calls == 0
        # Checkpoint-level shape: a broken predecessor link passes the
        # record constructors yet fails the strict chain validation.
        occurrence = scene.repository.get("occ-dr-1")
        records = list(occurrence.checkpoints)
        drifted = dataclasses.replace(
            records[2], predecessor_checkpoint_id=records[0].checkpoint_id
        )
        port = _Port(
            scene.repository,
            reads={
                "get": serves(
                    _occurrence_with(scene.repository, (*records[:2], drifted))
                )
            },
        )
        with pytest.raises(SidecarCheckpointCorruption):
            _complete_spawn(port, _request(inventory))


class _StrSub(str):
    pass


@pytest.mark.parametrize(
    "field", ["subject_id", "job_id", "job_type", "idempotency_key"]
)
def test_equal_content_parent_identity_impostors_reject_before_append(tmp_path, field):
    with c4b1._attempt_scene(tmp_path, f"impostor-{field}.db") as scene:
        inventory = _accepted_inventory(scene)
        occurrence = scene.repository.get("occ-dr-1")
        identity = occurrence.parent_job.identity
        genuine = getattr(identity, field)
        # The impostor is genuinely equal-content: it compares equal
        # to the exact original value and to the inventory's carried
        # descriptor identity, and it re-serializes to the identical
        # canonical parent fingerprint, so only the exact nested
        # identity value contract can catch it.
        object.__setattr__(identity, field, _StrSub(genuine))
        assert getattr(identity, field) == genuine
        assert identity == inventory.spawn_intent_result.descriptor.parent_job_identity
        port = _fixed_occurrence_port(scene.repository, occurrence)
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 0


def test_equal_content_parent_identity_impostor_at_resolution_read_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "impostor-resolve.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            occurrence = real_get(key)
            if state["reads"] == 1:
                return occurrence
            object.__setattr__(
                occurrence.parent_job.identity,
                "subject_id",
                _StrSub(occurrence.parent_job.identity.subject_id),
            )
            return occurrence

        def reject_append(command: SidecarCheckpointCommand):
            raise SidecarCheckpointRejection("injected rejection")

        port = _Port(
            scene.repository,
            reads={"get": scripted_get},
            append=reject_append,
        )
        with pytest.raises(SidecarOccurrenceCorruption):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 1
        assert state["reads"] == 2


def _failed_parent_occurrence(scene):
    """One strict occurrence whose parent genuinely failed.

    Fails the parent through the real job repository transition — so
    ``error_classification`` is genuine durable truth — and returns the
    strict post-transition occurrence snapshot.
    """

    _fail(scene.store)
    return scene.repository.get("occ-dr-1")


@pytest.mark.parametrize(
    "mutate",
    [
        "error-class-impostor",
        "error-scope-impostor",
        "classification-duck",
    ],
)
def test_nested_parent_error_impostors_reject_at_initial_replay_read(tmp_path, mutate):
    with c4b1._attempt_scene(tmp_path, f"error-{mutate}.db") as scene:
        inventory = _accepted_inventory(scene)
        committed = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert committed.disposition is COMMITTED
        occurrence = _failed_parent_occurrence(scene)
        error_classification = occurrence.parent_job.error_classification
        assert error_classification is not None
        if mutate == "error-class-impostor":
            object.__setattr__(error_classification, "error_class", "not-an-error-enum")
        elif mutate == "error-scope-impostor":
            object.__setattr__(error_classification, "error_scope", "not-an-error-enum")
        else:
            object.__setattr__(
                occurrence.parent_job,
                "error_classification",
                SimpleNamespace(error_class="deterministic", error_scope="occurrence"),
            )
        port = _fixed_occurrence_port(scene.repository, occurrence)
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 0
        assert port.calls.count("get") == 1


def test_nested_parent_error_impostor_rejects_at_final_confirmation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "error-confirm.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            occurrence = _failed_parent_occurrence(scene)
            object.__setattr__(
                occurrence.parent_job.error_classification,
                "error_class",
                "not-an-error-enum",
            )
            return occurrence

        port = _Port(scene.repository, reads={"get": scripted_get})
        with pytest.raises(SidecarOccurrenceCorruption):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 1
        assert state["reads"] == 2


def test_nested_parent_error_impostor_rejects_at_resolution_read(tmp_path):
    with c4b1._attempt_scene(tmp_path, "error-resolve.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            occurrence = _failed_parent_occurrence(scene)
            object.__setattr__(
                occurrence.parent_job.error_classification,
                "error_scope",
                "not-an-error-enum",
            )
            return occurrence

        def reject_append(command: SidecarCheckpointCommand):
            raise SidecarCheckpointRejection("injected rejection")

        port = _Port(
            scene.repository,
            reads={"get": scripted_get},
            append=reject_append,
        )
        with pytest.raises(SidecarOccurrenceCorruption):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 1
        assert state["reads"] == 2


def test_valid_terminal_parent_error_classification_replays_committed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "error-control.db") as scene:
        inventory = _accepted_inventory(scene)
        committed = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert committed.disposition is COMMITTED
        # The same genuinely failed parent with its well-formed
        # classification stays valid durable truth: the exact replay
        # commits through the injected strict snapshot.
        occurrence = _failed_parent_occurrence(scene)
        assert occurrence.parent_job.error_classification is not None
        port = _fixed_occurrence_port(scene.repository, occurrence)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is COMMITTED
        assert result.checkpoint == committed.checkpoint
        assert port.append_calls == 0
        assert port.calls.count("get") == 2


# -- 5. prefix matrix ----------------------------------------------------------------


def test_short_prefix_reports_not_at_spawn_intent(tmp_path):
    with c4b1._attempt_scene(tmp_path, "short.db") as scene:
        inventory = _accepted_inventory(scene)
        occurrence = scene.repository.get("occ-dr-1")
        for length in (0, 1, 2):
            port = _fixed_occurrence_port(
                scene.repository,
                _occurrence_with(scene.repository, occurrence.checkpoints[:length]),
            )
            result = _complete_spawn(port, _request(inventory))
            assert result.disposition is NOT_AT_INTENT
            assert port.append_calls == 0


def test_foreign_prefix_records_report_mismatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign-prefix.db") as scene:
        inventory = _accepted_inventory(scene)
        occurrence = scene.repository.get("occ-dr-1")
        foreign = _rebind(
            occurrence.checkpoints[2], idempotency_key="fx-foreign-intent"
        )
        port = _fixed_occurrence_port(
            scene.repository,
            _occurrence_with(scene.repository, (*occurrence.checkpoints[:2], foreign)),
        )
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is MISMATCH
        assert port.append_calls == 0


def test_prefix_recorded_time_drift_reports_mismatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift-prefix.db") as scene:
        inventory = _accepted_inventory(scene)
        occurrence = scene.repository.get("occ-dr-1")
        drifted = dataclasses.replace(
            occurrence.checkpoints[2],
            recorded_at=occurrence.checkpoints[2].recorded_at + timedelta(1),
        )
        port = _fixed_occurrence_port(
            scene.repository,
            _occurrence_with(scene.repository, (*occurrence.checkpoints[:2], drifted)),
        )
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is MISMATCH
        assert port.append_calls == 0


def test_sequence1_recorded_time_is_not_an_anchored_expectation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift-first.db") as scene:
        inventory = _accepted_inventory(scene)
        occurrence = scene.repository.get("occ-dr-1")
        drifted = dataclasses.replace(
            occurrence.checkpoints[0],
            recorded_at=occurrence.checkpoints[0].recorded_at + timedelta(1),
        )
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return _occurrence_with(
                    scene.repository, (drifted, *occurrence.checkpoints[1:3])
                )
            return real_get(key)

        port = _Port(scene.repository, reads={"get": scripted_get})
        # The sequence-1 recorded time is deliberately not anchored by
        # the c3b proof, so its drift alone never blocks completion.
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is COMMITTED
        assert len(_checkpoint_rows(tmp_path / "drift-first.db")) == 4


def test_changed_digest_or_id_is_a_typed_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "digest.db") as scene:
        inventory = _accepted_inventory(scene)
        occurrence = scene.repository.get("occ-dr-1")
        stale = dataclasses.replace(
            occurrence.checkpoints[2], semantic_fingerprint="e" * 64
        )
        port = _fixed_occurrence_port(
            scene.repository,
            _occurrence_with(scene.repository, (*occurrence.checkpoints[:2], stale)),
        )
        with pytest.raises(SidecarCheckpointCorruption):
            _complete_spawn(port, _request(inventory))


def test_foreign_parent_scene_reports_mismatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "parent-a.db") as scene_a:
        inventory = _accepted_inventory(scene_a)
        with c4b1._attempt_scene(tmp_path, "parent-b.db") as scene_b:
            port = _Port(scene_b.repository)
            result = _complete_spawn(port, _request(inventory))
            assert result.disposition is MISMATCH
            assert port.append_calls == 0


def test_absent_occurrence_is_a_typed_absence_rejection(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent.db") as scene:
        inventory = _accepted_inventory(scene)
        port = _Port(scene.repository, reads={"get": lambda _key: None})
        with pytest.raises(
            SidecarCheckpointRejection, match="not registered"
        ) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 0


@pytest.mark.parametrize("extra", [2, 3, 5])
def test_advanced_chains_never_replay_the_historical_slot_4(tmp_path, extra):
    with c4b1._attempt_scene(tmp_path, f"chain-{extra}.db") as scene:
        inventory = _accepted_inventory(scene)
        for sequence in range(4, 4 + extra):
            _foreign_row(scene.repository, sequence)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is ALREADY_ADVANCED
        assert result.checkpoint is None
        assert port.append_calls == 0
        # The historical slot 4 is never returned, even though a
        # sequence-4 row exists in the advanced chain.
        assert len(scene.repository.get("occ-dr-1").checkpoints) >= 4


def test_conflicting_head_4_reports_spawn_completion_conflict(tmp_path):
    with c4b1._attempt_scene(tmp_path, "conflict.db") as scene:
        inventory = _accepted_inventory(scene)
        _foreign_row(scene.repository, 4)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is CONFLICT
        assert result.checkpoint is None
        assert port.append_calls == 0
        # A replay under changed attempt/time facts can never alias
        # the conflicting row either.
        again = _complete_spawn(port, _request(inventory, attempt=1))
        assert again.disposition is CONFLICT


# -- 6. ownership and time fences -----------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"claim_token": OWNER_B[1]},
        {"attempt": 2},
        {"occurred_at": SCHEDULED_AT - timedelta(minutes=1)},
        {"occurred_at": LEASE_UNTIL},
        {"occurred_at": LEASE_UNTIL + timedelta(microseconds=1)},
        {"occurred_at": DEADLINE},
    ],
)
def test_ownership_and_time_fences_reject_without_retry(tmp_path, kwargs):
    with c4b1._attempt_scene(tmp_path, "fence.db") as scene:
        inventory = _accepted_inventory(scene)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory, **kwargs))
        assert result.disposition is FENCE_REJECTED
        assert result.checkpoint is None
        # One append attempt, then the one resolution read: never a
        # retry.
        assert port.append_calls == 1
        assert port.calls.count("get") == 2


@pytest.mark.parametrize("status", ["scheduled", "claimed"])
def test_ownership_pending_statuses_require_running_ownership(tmp_path, status):
    with c4b1._attempt_scene(tmp_path, f"status-{status}.db") as scene:
        inventory = _accepted_inventory(scene)
        _STATUS_SETUPS[status](scene.store)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is OWNERSHIP_REQUIRED
        assert port.append_calls == 0


@pytest.mark.parametrize("status", ["completed", "failed", "expired"])
def test_terminal_parent_statuses_are_terminal(tmp_path, status):
    with c4b1._attempt_scene(tmp_path, f"terminal-{status}.db") as scene:
        inventory = _accepted_inventory(scene)
        _STATUS_SETUPS[status](scene.store)
        port = _Port(scene.repository)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is TERMINAL_PARENT
        assert port.append_calls == 0


def test_valid_reclaim_completes_with_the_stable_key_and_new_attempt(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reclaim.db") as scene:
        inventory = _accepted_inventory(scene)
        stable_key = _mint_completion(inventory).idempotency_key
        _reclaim_to(
            scene.store,
            OWNER_B,
            suffix="1",
            at=LEASE_UNTIL,
            lease_until=DEADLINE - timedelta(minutes=30),
        )
        port = _Port(scene.repository)
        result = _complete_spawn(
            port,
            _request(
                inventory,
                attempt=2,
                occurred_at=AFTER_RECLAIM,
                claim_token=OWNER_B[1],
            ),
        )
        assert result.disposition is COMMITTED
        assert result.checkpoint.idempotency_key == stable_key
        assert result.checkpoint.authorized_attempt_count == 2
        assert result.checkpoint.occurred_at == AFTER_RECLAIM
        # Only the actual new attempt/time can replay the row.
        replay = _complete_spawn(
            _Port(scene.repository),
            _request(
                inventory,
                attempt=2,
                occurred_at=AFTER_RECLAIM,
                claim_token=OWNER_B[1],
            ),
        )
        assert replay.disposition is COMMITTED
        stale = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert stale.disposition is CONFLICT


def test_final_authorized_attempt_remains_valid_authority(tmp_path):
    with c4b1._attempt_scene(tmp_path, "final-attempt.db") as scene:
        inventory = _accepted_inventory(scene)
        _reclaim_to(
            scene.store,
            OWNER_B,
            suffix="1",
            at=LEASE_UNTIL,
            lease_until=DEADLINE - timedelta(minutes=30),
        )
        _reclaim_to(
            scene.store,
            OWNER_A,
            suffix="2",
            at=DEADLINE - timedelta(minutes=30),
            lease_until=DEADLINE - timedelta(minutes=10),
        )
        parent = scene.repository.get("occ-dr-1").parent_job
        assert parent.attempt_count == parent.max_attempts == 3
        result = _complete_spawn(
            _Port(scene.repository),
            _request(
                inventory,
                attempt=3,
                occurred_at=DEADLINE - timedelta(minutes=20),
                claim_token=OWNER_A[1],
            ),
        )
        assert result.disposition is COMMITTED


def test_after_read_ownership_drift_maps_to_the_fence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "toctou-owner.db") as scene:
        inventory = _accepted_inventory(scene)

        def reclaim_before_append() -> None:
            _reclaim_to(
                scene.store,
                OWNER_B,
                suffix="1",
                at=LEASE_UNTIL,
                lease_until=DEADLINE - timedelta(minutes=30),
            )

        port = _Port(scene.repository, before_append=reclaim_before_append)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is FENCE_REJECTED
        assert port.append_calls == 1
        assert port.calls.count("get") == 2


def test_after_read_requeue_drift_requires_running_ownership(tmp_path):
    with c4b1._attempt_scene(tmp_path, "toctou-requeue.db") as scene:
        inventory = _accepted_inventory(scene)

        def requeue_before_append() -> None:
            _requeue(scene.store)

        port = _Port(scene.repository, before_append=requeue_before_append)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is OWNERSHIP_REQUIRED
        assert port.append_calls == 1


def test_after_read_terminal_drift_reports_terminal_parent(tmp_path):
    with c4b1._attempt_scene(tmp_path, "toctou-terminal.db") as scene:
        inventory = _accepted_inventory(scene)

        def complete_before_append() -> None:
            _complete(scene.store)

        port = _Port(scene.repository, before_append=complete_before_append)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is TERMINAL_PARENT
        assert port.append_calls == 1


def test_after_read_foreign_completion_maps_to_conflict(tmp_path):
    name = "toctou-foreign.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)

        def rival_completion() -> None:
            with _Rival(tmp_path, name) as rival:
                _foreign_row(rival, 4)

        port = _Port(scene.repository, before_append=rival_completion)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is CONFLICT
        assert port.append_calls == 1
        assert port.calls.count("get") == 2


def test_after_read_advancement_maps_to_current_state_changed(tmp_path):
    name = "toctou-advanced.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)

        def rival_advances() -> None:
            with _Rival(tmp_path, name) as rival:
                _foreign_row(rival, 4)
                _foreign_row(rival, 5)

        port = _Port(scene.repository, before_append=rival_advances)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is STATE_CHANGED
        assert result.checkpoint is None
        assert port.append_calls == 1


# -- 7. atomicity: two-connection races -----------------------------------------------


def _race(tmp_path, name, requests):
    barrier = threading.Barrier(len(requests))
    outcomes: dict[int, object] = {}
    errors: dict[int, BaseException] = {}

    def run(index: int, request: CompleteSidecarSpawnRequest) -> None:
        store = CandidateStore.open(tmp_path / name)
        try:

            def wait_then_append() -> None:
                barrier.wait(timeout=30)

            port = _Port(store.sidecar_repository(), before_append=wait_then_append)
            outcomes[index] = _complete_spawn(port, request)
        except BaseException as error:  # noqa: BLE001 - test capture
            errors[index] = error
        finally:
            store.close()

    threads = [
        threading.Thread(target=run, args=(index, request))
        for index, request in enumerate(requests)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return outcomes, errors


def test_equal_completion_race_commits_exactly_one_row(tmp_path):
    name = "race-same.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        scene.store.close()
        outcomes, errors = _race(
            tmp_path, name, [_request(inventory), _request(inventory)]
        )
    assert errors == {}
    assert len(outcomes) == 2
    assert all(result.disposition is COMMITTED for result in outcomes.values())
    checkpoint_ids = {result.checkpoint.checkpoint_id for result in outcomes.values()}
    assert len(checkpoint_ids) == 1
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 4


def test_conflicting_completion_race_keeps_exactly_one_winner(tmp_path):
    name = "race-distinct.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        scene.store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [
                _request(inventory, occurred_at=MID_LEASE),
                _request(inventory, occurred_at=LATER_THAN_MID_LEASE),
            ],
        )
    assert errors == {}
    committed = [
        result for result in outcomes.values() if result.disposition is COMMITTED
    ]
    assert len(committed) == 1
    losers = [
        result.disposition for result in outcomes.values() if result is not committed[0]
    ]
    assert losers in ([CONFLICT], [ALREADY_ADVANCED], [STATE_CHANGED])
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 4


# -- 7b. review R1 addendum: bounded final-head confirmation -------------------------


def test_rival_exact_command_then_advancement_never_replays_head_4(tmp_path):
    name = "final-race.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        minted = _mint_completion(inventory)
        request = _request(inventory)
        rival_command = SidecarCheckpointCommand(
            occurrence_id=minted.occurrence_id,
            phase=SidecarPhase.SPAWN,
            kind=SidecarCheckpointKind.COMPLETED,
            idempotency_key=minted.idempotency_key,
            operation_key=minted.operation_key,
            expected_attempt_count=request.expected_attempt_count,
            occurred_at=request.occurred_at,
            claim_token=request.claim_token,
            predecessor_checkpoint_id=minted.predecessor_checkpoint_id,
            evidence=minted.evidence,
        )

        def rival_exact_then_advance() -> None:
            with _Rival(tmp_path, name) as rival:
                rival.append_checkpoint(rival_command)
                _foreign_row(rival, 5)

        port = _Port(scene.repository, before_append=rival_exact_then_advance)
        result = _complete_spawn(port, request)
        # The unchanged writer replays the exact recorded key under
        # the advanced head, so the proven receipt alone is never
        # success: the final strict read observes head 5 and returns
        # the changed current state, never the historical slot.
        assert result.disposition is STATE_CHANGED
        assert result.checkpoint is None
        assert port.calls.count("get") == 2
        assert port.append_calls == 1
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 5


def test_advancement_during_initial_replay_proof_reads_reports_changed(tmp_path):
    name = "final-replay-advance.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        committed = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert committed.disposition is COMMITTED
        real_attempt = scene.repository.get_spawn_provider_attempt
        advanced = {"done": False}

        def hooking_attempt(key):
            if not advanced["done"]:
                advanced["done"] = True
                with _Rival(tmp_path, name) as rival:
                    _foreign_row(rival, 5)
            return real_attempt(key)

        port = _Port(
            scene.repository,
            reads={"get_spawn_provider_attempt": hooking_attempt},
        )
        result = _complete_spawn(port, _request(inventory))
        # The rival advanced the head while the replay candidate was
        # re-verifying its per-unit proofs; the final read answers
        # with the changed state and zero appends.
        assert result.disposition is STATE_CHANGED
        assert port.append_calls == 0
        assert port.calls.count("get") == 2


def test_changed_final_recorded_metadata_is_a_conflict_not_a_mint(tmp_path):
    with c4b1._attempt_scene(tmp_path, "final-recorded.db") as scene:
        inventory = _accepted_inventory(scene)

        def drift_receipt(command: SidecarCheckpointCommand):
            real = scene.repository.append_checkpoint(command)
            # Recorded time carries no checkpoint semantics, so the
            # receipt proof alone passes this impostor; only the final
            # head-4 confirmation comparing the complete record
            # including recorded metadata catches it.
            return dataclasses.replace(
                real, recorded_at=real.recorded_at + timedelta(seconds=1)
            )

        port = _Port(scene.repository, append=drift_receipt)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is CONFLICT
        assert result.checkpoint is None
        assert port.calls.count("get") == 2
        assert port.append_calls == 1


def test_absent_final_confirmation_is_commit_unknown(tmp_path):
    with c4b1._attempt_scene(tmp_path, "final-absent.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            return None

        port = _Port(scene.repository, reads={"get": scripted_get})
        with pytest.raises(SidecarSpawnCompletionCommitUnknown):
            _complete_spawn(port, _request(inventory))
        assert port.append_calls == 1
        assert state["reads"] == 2


@pytest.mark.parametrize(
    "error_class",
    [
        SidecarStoreError,
        SidecarOccurrenceCorruption,
        SidecarCheckpointCorruption,
        JobSnapshotCorruption,
        JobEventCorruption,
    ],
)
def test_unavailable_or_corrupt_final_confirmation_keeps_categories(
    tmp_path, error_class
):
    with c4b1._attempt_scene(tmp_path, f"final-{error_class.__name__}.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            raise error_class("SENTINEL final read")

        port = _Port(scene.repository, reads={"get": scripted_get})
        with pytest.raises(error_class) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 1
        assert state["reads"] == 2


def test_foreign_or_short_final_scene_classifies_not_mints(tmp_path):
    with c4b1._attempt_scene(tmp_path, "final-foreign.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        occurrence = real_get("occ-dr-1")

        def port_serving_on_final_read(final_occurrence):
            state = {"reads": 0}

            def scripted_get(key):
                state["reads"] += 1
                if state["reads"] == 1:
                    return real_get(key)
                return final_occurrence

            return _Port(scene.repository, reads={"get": scripted_get}), state

        # A foreign final scene returns the mismatch classification.
        foreign = _rebind(occurrence.checkpoints[2], idempotency_key="fx-final-foreign")
        port, state = port_serving_on_final_read(
            _occurrence_with(scene.repository, (*occurrence.checkpoints[:2], foreign))
        )
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is MISMATCH
        assert port.append_calls == 1
        assert state["reads"] == 2
    with c4b1._attempt_scene(tmp_path, "final-short.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        occurrence = real_get("occ-dr-1")
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            return _occurrence_with(scene.repository, occurrence.checkpoints[:2])

        port = _Port(scene.repository, reads={"get": scripted_get})
        # A short final scene returns the short classification.
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is NOT_AT_INTENT
        assert port.append_calls == 1
        assert state["reads"] == 2


# -- 8. failure resolution ------------------------------------------------------------


def test_rejection_after_rival_committed_the_same_request_is_committed(
    tmp_path,
):
    name = "reject-committed.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)

        def rival_then_reject(command: SidecarCheckpointCommand):
            with _Rival(tmp_path, name) as rival:
                rival.append_checkpoint(command)
            raise SidecarCheckpointRejection("injected SENTINEL rejection")

        port = _Port(scene.repository, append=rival_then_reject)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is COMMITTED
        assert port.append_calls == 1
        assert port.calls.count("get") == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 4


def test_uncertain_commit_resolves_to_the_proven_record(tmp_path):
    name = "uncertain.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)

        def commit_then_unknown(command: SidecarCheckpointCommand):
            scene.repository.append_checkpoint(command)
            raise SidecarStoreError("injected SENTINEL outcome")

        port = _Port(scene.repository, append=commit_then_unknown)
        result = _complete_spawn(port, _request(inventory))
        assert result.disposition is COMMITTED
        assert result.checkpoint.sequence == 4
        assert port.append_calls == 1
        assert port.calls.count("get") == 2


def test_uncertain_no_write_is_commit_unknown(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unknown.db") as scene:
        inventory = _accepted_inventory(scene)

        def fail_before_write(command: SidecarCheckpointCommand):
            raise SidecarStoreError("injected SENTINEL failure")

        port = _Port(scene.repository, append=fail_before_write)
        with pytest.raises(SidecarSpawnCompletionCommitUnknown) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 1
        assert port.calls.count("get") == 2


def test_unexpected_append_failure_fails_closed_without_leak(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unexpected.db") as scene:
        inventory = _accepted_inventory(scene)

        def hostile_append(command: SidecarCheckpointCommand):
            raise RuntimeError("SENTINEL unexpected append")

        port = _Port(scene.repository, append=hostile_append)
        with pytest.raises(SidecarSpawnCompletionCommitUnknown) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 1


def test_append_corruption_propagates_fixed_without_resolution(tmp_path):
    with c4b1._attempt_scene(tmp_path, "append-corrupt.db") as scene:
        inventory = _accepted_inventory(scene)

        def corrupt_append(command: SidecarCheckpointCommand):
            raise SidecarOccurrenceCorruption("SENTINEL corruption")

        def corrupt_append_checkpoint(command: SidecarCheckpointCommand):
            raise SidecarCheckpointCorruption("SENTINEL chain corruption")

        port = _Port(scene.repository, append=corrupt_append)
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.calls.count("get") == 1
        assert port.append_calls == 1
        # The distinct checkpoint-chain corruption class likewise keeps
        # its own exact category; neither is ever relabeled as the
        # other or as an unknown commit outcome.
        port = _Port(scene.repository, append=corrupt_append_checkpoint)
        with pytest.raises(SidecarCheckpointCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.calls.count("get") == 1
        assert port.append_calls == 1


@pytest.mark.parametrize(
    "resolution", ["absent", "foreign-head-4", "advanced-5", "unchanged-3"]
)
def test_unproving_unknown_resolutions_are_commit_unknown(tmp_path, resolution):
    name = f"resolve-{resolution}.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)

        def fail_before_write(command: SidecarCheckpointCommand):
            if resolution == "foreign-head-4":
                with _Rival(tmp_path, name) as rival:
                    _foreign_row(rival, 4)
            elif resolution == "advanced-5":
                with _Rival(tmp_path, name) as rival:
                    _foreign_row(rival, 4)
                    _foreign_row(rival, 5)
            raise SidecarStoreError("injected outcome")

        port = _Port(scene.repository, append=fail_before_write)
        with pytest.raises(SidecarSpawnCompletionCommitUnknown):
            _complete_spawn(port, _request(inventory))


def test_unknown_resolution_absent_read_is_commit_unknown(tmp_path):
    with c4b1._attempt_scene(tmp_path, "resolve-absent.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            return None

        def fail_before_write(command: SidecarCheckpointCommand):
            raise SidecarStoreError("injected outcome")

        port = _Port(
            scene.repository,
            reads={"get": scripted_get},
            append=fail_before_write,
        )
        with pytest.raises(SidecarSpawnCompletionCommitUnknown):
            _complete_spawn(port, _request(inventory))
        assert state["reads"] == 2


def test_unknown_resolution_read_failure_keeps_its_own_typed_error(tmp_path):
    with c4b1._attempt_scene(tmp_path, "resolve-fail.db") as scene:
        inventory = _accepted_inventory(scene)
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            raise SidecarStoreError("SENTINEL resolution read failure")

        def fail_before_write(command: SidecarCheckpointCommand):
            raise SidecarCheckpointRejection("injected rejection")

        port = _Port(
            scene.repository,
            reads={"get": scripted_get},
            append=fail_before_write,
        )
        with pytest.raises(SidecarStoreError) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "SENTINEL" not in str(excinfo.value)
        assert str(excinfo.value) == (
            "the spawn completion occurrence read is unavailable; no "
            "spawn completion outcome is decided and durable state "
            "must be resolved by exact replay or read"
        )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__
        assert state["reads"] == 2


def test_unknown_resolution_corrupt_read_keeps_its_own_typed_error(tmp_path):
    name = "resolve-corrupt.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        path = tmp_path / name
        real_get = scene.repository.get
        state = {"reads": 0}

        def scripted_get(key):
            state["reads"] += 1
            if state["reads"] == 1:
                return real_get(key)
            _mutate(
                path,
                "UPDATE daily_review_sidecar_checkpoints SET "
                "semantic_fingerprint = '" + "f" * 64 + "' WHERE sequence = 2",
            )
            return real_get(key)

        def fail_before_write(command: SidecarCheckpointCommand):
            raise SidecarStoreError("injected outcome")

        port = _Port(
            scene.repository,
            reads={"get": scripted_get},
            append=fail_before_write,
        )
        with pytest.raises(SidecarCheckpointCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "f" * 64 not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert state["reads"] == 2


def test_corruption_during_append_propagates_without_resolution(tmp_path):
    name = "corrupt-append.db"
    with c4b1._attempt_scene(tmp_path, name) as scene:
        inventory = _accepted_inventory(scene)
        path = tmp_path / name

        def corrupt_before_append() -> None:
            _mutate(
                path,
                "UPDATE daily_review_sidecar_occurrences SET "
                "parent_job_fingerprint = '" + "d" * 64 + "'",
            )

        port = _Port(scene.repository, before_append=corrupt_before_append)
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            _complete_spawn(port, _request(inventory))
        assert "d" * 64 not in str(excinfo.value)
        assert "token-a" not in str(excinfo.value)
        assert port.append_calls == 1
        assert port.calls.count("get") == 1


# -- 9. the returned row must reconstruct the minted identity -------------------------


def test_unprovable_returned_records_cannot_mint(tmp_path):
    """Same-scene returned-row mutation matrix (R1 addendum).

    Every case runs in its own fresh prefix-3 scene, delegates the
    real append so the exact record this same request just committed
    is the base, and substitutes exactly one field. The unmodified
    control therefore passes — proving each selected mutation is the
    detected difference, not a foreign-scene artifact.
    """

    def run_case(tmp_path, label, mutate):
        with c4b1._attempt_scene(tmp_path, f"returned-{label}.db") as scene:
            inventory = _accepted_inventory(scene)
            intent = inventory.spawn_intent_result.checkpoint
            request = _request(inventory)

            def returning_append(command: SidecarCheckpointCommand):
                real = scene.repository.append_checkpoint(command)
                return mutate(real, intent)

            port = _Port(scene.repository, append=returning_append)
            return _complete_spawn(port, request), port

    def control(real, intent):
        return real

    result, port = run_case(tmp_path, "control", control)
    assert result.disposition is COMMITTED
    assert port.calls.count("get") == 2
    assert port.append_calls == 1

    def wrong_type(real, intent):
        return SimpleNamespace()

    def wrong_attempt(real, intent):
        return _rebind(real, authorized_attempt_count=2)

    def wrong_time(real, intent):
        return _rebind(real, occurred_at=LATER_THAN_MID_LEASE)

    def wrong_key(real, intent):
        return _rebind(real, idempotency_key="fx-wrong-key")

    def wrong_operation(real, intent):
        return _rebind(real, operation_key="fx-op-wrong")

    def wrong_predecessor(real, intent):
        return _rebind(
            real,
            predecessor_checkpoint_id=intent.predecessor_checkpoint_id,
            predecessor_fingerprint=intent.predecessor_fingerprint,
        )

    def reordered_evidence(real, intent):
        return _rebind(real, evidence=real.evidence[::-1])

    def stale_digest(real, intent):
        return dataclasses.replace(real, semantic_fingerprint="b" * 64)

    def stale_id(real, intent):
        return dataclasses.replace(real, checkpoint_id="drscp_" + "9" * 64)

    def nested_invalid_evidence(real, intent):
        hostile = _rebind(real)
        object.__setattr__(hostile.evidence[0], "sha256", "not-a-digest")
        return hostile

    def invalid_recorded_time(real, intent):
        hostile = _rebind(real)
        object.__setattr__(
            hostile, "recorded_at", hostile.recorded_at.replace(tzinfo=None)
        )
        return hostile

    for label, mutate in (
        ("wrong-type", wrong_type),
        ("wrong-attempt", wrong_attempt),
        ("wrong-time", wrong_time),
        ("wrong-key", wrong_key),
        ("wrong-operation", wrong_operation),
        ("wrong-predecessor", wrong_predecessor),
        ("reordered-evidence", reordered_evidence),
        ("stale-digest", stale_digest),
        ("stale-id", stale_id),
        ("nested-invalid-evidence", nested_invalid_evidence),
        ("invalid-recorded-time", invalid_recorded_time),
    ):
        # Receipt-level failures raise the fixed unproven-record
        # conflict with no committed result.
        with pytest.raises(SidecarCheckpointConflict, match="does not reconstruct"):
            run_case(tmp_path, label, mutate)


# -- 10. the committed result seal and capability --------------------------------------


def test_committed_result_direct_construction_matrix(tmp_path):
    with c4b1._attempt_scene(tmp_path, "result-a.db") as scene_a:
        inventory = _accepted_inventory(scene_a)
        result = _complete_spawn(_Port(scene_a.repository), _request(inventory))
        assert result.disposition is COMMITTED
        record = result.checkpoint
        # No capability, no committed result.
        with pytest.raises(ValueError):
            SidecarSpawnCompletionResult(
                occurrence_id="occ-dr-1",
                inventory=inventory,
                disposition=COMMITTED,
                checkpoint=record,
            )
        with pytest.raises(ValueError):
            SidecarSpawnCompletionResult(
                occurrence_id="other-occ",
                inventory=inventory,
                disposition=COMMITTED,
                checkpoint=record,
                _capability=result._capability,
            )
        # A foreign genuine inventory can never mint over this scene.
        with c4b1._attempt_scene(tmp_path, "result-b.db") as scene_b:
            foreign_inventory = _accepted_inventory(scene_b)
            with pytest.raises(ValueError):
                SidecarSpawnCompletionResult(
                    occurrence_id="occ-dr-1",
                    inventory=foreign_inventory,
                    disposition=COMMITTED,
                    checkpoint=record,
                    _capability=result._capability,
                )


def test_result_capability_rejects_copy_replace_subclass_and_duck(tmp_path):
    with c4b1._attempt_scene(tmp_path, "capability.db") as scene:
        inventory = _accepted_inventory(scene)
        result = _complete_spawn(_Port(scene.repository), _request(inventory))
        _validate_genuine_spawn_completion_result(result)
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(copy.copy(result))
        # Deepcopy traverses the capability, which is non-serializable.
        with pytest.raises((ValueError, TypeError)):
            copy.deepcopy(result)
        with pytest.raises((ValueError, TypeError)):
            dataclasses.replace(result, occurrence_id="other-occ")
        with pytest.raises((ValueError, TypeError)):
            result._capability._result_fingerprint = "0" * 64
        with pytest.raises((ValueError, TypeError)):
            del result._capability._result
        with pytest.raises((ValueError, TypeError)):
            pickle.dumps(result._capability)

        class _Duck:
            def _matches(self, result):
                return True

            def _bind_result(self, result):
                return None

        with pytest.raises(ValueError):
            SidecarSpawnCompletionResult(
                occurrence_id="occ-dr-1",
                inventory=inventory,
                disposition=COMMITTED,
                checkpoint=result.checkpoint,
                _capability=_Duck(),
            )

        # A subclass constructs unbound but never passes the exact-class
        # gate of the module-private handoff.
        class _ResultSub(SidecarSpawnCompletionResult):
            __slots__ = ()

        sub = _ResultSub(
            occurrence_id="occ-dr-1",
            inventory=inventory,
            disposition=COMMITTED,
            checkpoint=result.checkpoint,
            _capability=result._capability,
        )
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(sub)


def test_result_rejects_reused_capability_and_nested_mutation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seal.db") as scene:
        inventory = _accepted_inventory(scene)
        first = _complete_spawn(_Port(scene.repository), _request(inventory))
        # A second committed result over a different genuine inventory
        # cannot reuse the first capability.
        with c4b1._attempt_scene(tmp_path, "seal-other.db") as scene_other:
            other = _accepted_inventory(scene_other)
            other_record = _complete_spawn(
                _Port(scene_other.repository), _request(other)
            ).checkpoint
            with pytest.raises(ValueError):
                SidecarSpawnCompletionResult(
                    occurrence_id="occ-dr-1",
                    inventory=other,
                    disposition=COMMITTED,
                    checkpoint=other_record,
                    _capability=first._capability,
                )
        # A reflectively mutated recorded time breaks the complete
        # result seal even though it never participates in any
        # checkpoint fingerprint.
        record = first.checkpoint
        object.__setattr__(record, "recorded_at", record.recorded_at + timedelta(1))
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(first)


def test_zero_write_results_carry_no_checkpoint_or_capability(tmp_path):
    with c4b1._attempt_scene(tmp_path, "zero.db") as scene:
        inventory = _mixed_inventory(scene)
        blocked = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert blocked.disposition is REJECTED_BLOCKED
        assert blocked.checkpoint is None
        assert blocked._capability is None
        with c4b1._attempt_scene(tmp_path, "zero-committed.db") as other:
            committed = _complete_spawn(
                _Port(other.repository), _request(_accepted_inventory(other))
            )
            with pytest.raises(ValueError):
                SidecarSpawnCompletionResult(
                    occurrence_id="occ-dr-1",
                    inventory=inventory,
                    disposition=REJECTED_BLOCKED,
                    checkpoint=committed.checkpoint,
                )
            with pytest.raises(ValueError):
                SidecarSpawnCompletionResult(
                    occurrence_id="occ-dr-1",
                    inventory=inventory,
                    disposition=NOT_AT_INTENT,
                    checkpoint=None,
                    _capability=committed._capability,
                )


def test_genuine_result_handoff_accepts_only_the_committed_original(tmp_path):
    with c4b1._attempt_scene(tmp_path, "handoff.db") as scene:
        inventory = _accepted_inventory(scene)
        committed = _complete_spawn(_Port(scene.repository), _request(inventory))
        # The one service-minted committed original passes.
        _validate_genuine_spawn_completion_result(committed)
        # A stripped committed mutation — the capability reflectively
        # removed after the genuine mint — carries no authority.
        stripped = _complete_spawn(_Port(scene.repository), _request(inventory))
        assert stripped.disposition is COMMITTED
        object.__setattr__(stripped, "_capability", None)
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(stripped)
        # A committed shape whose capability is bound to a different
        # original object — the clone case — never passes.
        clone = copy.copy(committed)
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(clone)
    with c4b1._attempt_scene(tmp_path, "handoff-blocked.db") as scene:
        # A genuine zero-write service result never passes, even
        # though the service itself minted it.
        genuine_blocked = _complete_spawn(
            _Port(scene.repository), _request(_mixed_inventory(scene))
        )
        assert genuine_blocked.disposition is REJECTED_BLOCKED
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(genuine_blocked)
        # A caller-constructed zero-write value remains pure and legal
        # yet never passes this authority handoff either.
        pure = SidecarSpawnCompletionResult(
            occurrence_id="occ-dr-1",
            inventory=genuine_blocked.inventory,
            disposition=NOT_AT_INTENT,
            checkpoint=None,
        )
        with pytest.raises(SidecarSpawnCompletionRejection):
            _validate_genuine_spawn_completion_result(pure)


# -- 11. secrecy ----------------------------------------------------------------------


def test_no_secret_or_hostile_value_is_ever_rendered(tmp_path):
    with c4b1._attempt_scene(tmp_path, "secrets.db") as scene:
        inventory = _accepted_inventory(scene)
        # A hostile secret-bearing claim token still constructs, its
        # request renders nothing, and its fence outcome renders
        # nothing either (checked at the still-eligible prefix 3).
        hostile_request = _request(inventory, claim_token=SENTINEL_CLAIM)
        assert SENTINEL_CLAIM not in repr(hostile_request)
        fenced = _complete_spawn(_Port(scene.repository), hostile_request)
        assert fenced.disposition is FENCE_REJECTED
        assert SENTINEL_CLAIM not in repr(fenced)
        request = _request(inventory)
        result = _complete_spawn(_Port(scene.repository), request)
        assert result.disposition is COMMITTED
        for rendered in (repr(request), repr(result)):
            for sentinel in (
                "SENTINEL",
                "token-a",
                inventory.inventory_id,
                inventory.inventory_fingerprint,
                "occ-dr-1",
            ):
                assert sentinel not in rendered, sentinel
        assert repr(inventory) == "<genuine sidecar spawn terminal inventory>"
        # The claim token is never persisted, hashed, or evidence.
        assert "token-a" not in result.checkpoint.idempotency_key
        assert all(
            "token-a" not in item.ref and item.sha256 != "token-a"
            for item in result.checkpoint.evidence
        )

        # Hostile source sentinels stay absent from every rendered
        # error with suppressed chaining.
        def hostile_get(_key):
            raise RuntimeError("SENTINEL source")

        with pytest.raises(SidecarSpawnCompletionRejection) as excinfo:
            _complete_spawn(
                _Port(scene.repository, reads={"get": hostile_get}), request
            )
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None


# -- 12. closed source and import surface ---------------------------------------------


def test_module_import_surface_is_closed():
    import trader.application.sidecar_spawn_completion as module

    source_path = Path(module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    allowed = {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "hashlib",
        "json",
        "typing",
        "trader.jobs",
        "trader.jobs.daily_review_sidecar",
        "trader.application.sidecar_spawn_effect_proof",
        "trader.application.sidecar_spawn_terminal_inventory",
        "trader.persistence.errors",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_spawn_provider_outcome",
        "trader.persistence.sidecar_spawn_provider_reconciliation",
    }
    assert roots <= allowed, roots - allowed
    source = source_path.read_text(encoding="utf-8")
    for forbidden in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "import os",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "trader.agents",
        "requests",
        "openclaw",
        "AgentTask",
        "AgentResult",
        "AgentGateway",
        "GatewayOutcome",
    ):
        assert forbidden not in source, forbidden


def test_module_performs_no_io_query_write_or_loop():
    import trader.application.sidecar_spawn_completion as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    calls = {"get": 0, "verify_spawn_effect": 0, "append_checkpoint": 0}
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "sleep", node.attr
            assert node.attr != "environ", node.attr
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr in calls:
                    calls[attr] += 1
                assert attr not in {
                    "spawn",
                    "reconcile",
                    "now",
                    "utcnow",
                    "register",
                    "accept_prepare_manifest",
                    "append_spawn_provider_outcome",
                    "append_spawn_provider_reconciliation",
                    "begin_spawn_provider_attempt",
                    "record_spawn_attempt",
                    "get_spawn_attempt",
                    "issue_spawn_intent",
                    "complete_prepare",
                    "verify_prepare_effect",
                    "verify_spawn_terminal_inventory",
                    "request_spawn_attempt",
                    "execute_one",
                    "reconcile_one",
                    "read_text",
                    "write_text",
                }, attr
    # One occurrence-read, one per-unit c4b3b verifier invocation, and
    # one append call site, all inside the single bounded flow.
    assert calls == {
        "get": 1,
        "verify_spawn_effect": 1,
        "append_checkpoint": 1,
    }


def test_module_declares_no_mutable_sql_or_transport():
    import trader.application.sidecar_spawn_completion as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "INSERT INTO",
        "UPDATE ",
        "DELETE FROM",
        "CREATE TABLE",
        "DROP TABLE",
        "sqlite3",
        "CandidateStore",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "requests",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
    ):
        assert forbidden not in source, forbidden


def test_predecessor_source_files_are_byte_for_byte_unchanged():
    for name, digest in _PREDECESSOR_SOURCE_DIGESTS.items():
        source = (REPO_ROOT / name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == digest, name


def test_public_exports_are_available_from_trader_application():
    import trader.application as application

    for name in (
        "SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA",
        "CompleteSidecarSpawnRequest",
        "SidecarSpawnCompletionCommitUnknown",
        "SidecarSpawnCompletionDisposition",
        "SidecarSpawnCompletionPort",
        "SidecarSpawnCompletionRejection",
        "SidecarSpawnCompletionResult",
        "SidecarSpawnCompletionService",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    assert SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX == "drsscik_"
    assert SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA.endswith(
        "spawn-completion.idempotency.v1"
    )
    assert len(SidecarSpawnCompletionDisposition) == 11
    assert {member.value for member in SidecarSpawnCompletionDisposition} == {
        "committed",
        "rejected_units_blocked",
        "empty_inventory_blocked",
        "inventory_or_state_mismatch",
        "not_at_spawn_intent",
        "spawn_completion_conflict",
        "already_advanced",
        "running_ownership_required",
        "terminal_parent",
        "ownership_or_time_fence_rejected",
        "current_state_changed",
    }
    assert (
        SidecarSpawnCompletionCommitUnknown().args[0]
        is SidecarSpawnCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT
    )
    # The module-private handoffs and capability are exported nowhere.
    for private in (
        "_validate_genuine_spawn_completion_result",
        "_ResultCapability",
        "_mint_completion",
        "_proves_minted_completion",
    ):
        assert private not in application.__all__
    # No child-job, dispatch, or production surface is added anywhere.
    import trader.persistence as persistence

    for later_surface in (
        "AppendSidecarSpawnCompletion",
        "SidecarSpawnCompleted",
        "DispatchSidecarSpawn",
        "CompleteSidecarSpawn",
    ):
        assert not hasattr(application, later_surface), later_surface
        assert not hasattr(persistence, later_surface), later_surface


def test_no_production_module_imports_the_completion_module():
    application_dir = REPO_ROOT / "trader" / "application"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        if application_dir in path.parents:
            continue
        source = path.read_text(encoding="utf-8")
        assert "sidecar_spawn_completion" not in source, path


def test_no_module_touches_the_live_data_directory():
    import trader.application.sidecar_spawn_completion as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "data/trader.db" not in source
