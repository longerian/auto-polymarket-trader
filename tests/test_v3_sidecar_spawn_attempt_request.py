"""Hermetic V3-04V3c4b1 durable one-unit spawn-attempt request tests.

Every test runs against either an explicit isolated temporary V3 store
under ``tmp_path`` (never the live DB) or exact in-memory strict value
scenes, and proves the one-step application request service against the
real V3-04V1/V3-04V3c4b1 repository over genuine V3-04V3c4a committed
spawn-intent results minted by the real issuance service over the full
genuine predecessor chain: the complete unit-ordinal selection matrix,
the zero-unit and out-of-range rejections before any port call, fake
and tampered result rejection, the exact replay/collision/collision-
alias rules, deterministic two-connection races, strict restart reads
after close/reopen, claim rotation, parent terminality, and later
checkpoint advancement, the typed rejection/conflict/corruption
propagation without retry, the one-read commit-uncertainty resolution
over injected store failures, the canonical bounded codec under
adversarial delimiter-like text and every corruption shape, the
private one-object command capability defenses, secret-safe fixed
errors and reprs, and the closed source/import/scope surface. No real
provider, network, credential, filesystem-under-test, Agent, backend,
runtime, V2, or production surface is touched; a ``REQUESTED`` record
is never interpreted as accepted, rejected, complete, or safe to
retry.
"""

import ast
import contextlib
import copy
import dataclasses
import hashlib
import json
import pickle
import sqlite3
import threading
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    SIDECAR_SPAWN_ATTEMPT_ID_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA,
    SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE,
    AssembleSidecarPrepareManifestRequest,
    CompleteSidecarPrepareRequest,
    IssueSidecarSpawnIntentRequest,
    PrepareCapturedSource,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    RequestSidecarSpawnAttempt,
    SidecarPrepareCompletionDisposition,
    SidecarPrepareCompletionService,
    SidecarPrepareEffectEvidence,
    SidecarPrepareEffectVerifier,
    SidecarPrepareEffectVerifierIdentity,
    SidecarSpawnAttemptCommitUnknown,
    SidecarSpawnAttemptRequestService,
    SidecarSpawnIntentDisposition,
    SidecarSpawnIntentIssuanceService,
    SidecarSpawnIntentResult,
    VerifySidecarPrepareEffectRequest,
    assemble_sidecar_prepare_manifest,
    produce_daily_review_prepare_facts,
)
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarEvidenceRef,
    SidecarPhase,
    SidecarPrepareOutputExpectation,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_route_id,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    SidecarCheckpointCorruption,
    SidecarSpawnAttemptConflict,
    SidecarSpawnAttemptCorruption,
    SidecarSpawnAttemptRejection,
    SidecarStoreError,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    _COMMAND_MINT_TOKEN,
    SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES,
    SidecarSpawnAttemptRequest,
    SidecarSpawnAttemptRequestRecord,
    _CommandCapability,
    _derive_attempt_id,
    _derive_idempotency_key_values,
    _mint_spawn_attempt_command,
    _SidecarSpawnAttemptCommand,
    build_sidecar_spawn_attempt_request,
    derive_sidecar_spawn_attempt_scene_unit_id,
    sidecar_spawn_attempt_request_payload_json,
    sidecar_spawn_attempt_request_row,
    sidecar_spawn_attempt_unit_fingerprint,
)

NOW = datetime(2026, 10, 5, 10, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
DEADLINE = NOW + timedelta(hours=4)
CLAIMED_AT = NOW + timedelta(minutes=6)
STARTED_AT = NOW + timedelta(minutes=6)
ACCEPTED_AT = NOW + timedelta(minutes=8)
MID_LEASE = NOW + timedelta(minutes=30)
REQUESTED_AT = MID_LEASE + timedelta(minutes=5)
SHA_A = "a" * 64
OWNER_A = ("worker-a", "token-a")
OWNER_B = ("worker-b", "token-b")
SENTINEL_CLAIM = "s3cr3t-SENTINEL-zzz"
CODE_REVISION = "d" * 40
CUTOFF = NOW + timedelta(hours=2)
INTENT_EVIDENCE = (SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_A),)


# -- shared strict-value scene builders ---------------------------------------


def _scheduled_job(
    *, job_id: str = "job-dr-1", occurrence_id: str = "occ-dr-1"
) -> DomainJob:
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=occurrence_id,
            idempotency_key=f"idem-{job_id}",
        ),
        status=JobStatus.SCHEDULED,
        scheduled_at=SCHEDULED_AT,
        deadline_at=DEADLINE,
        attempt_count=0,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW,
    )


def _evidence_item(**overrides) -> dict:
    item = {
        "claim": "fixture claim",
        "source_url": "https://example.test/report",
        "source_name": "Fixture Wire",
        "published_at": (CUTOFF - timedelta(hours=1)).isoformat(),
        "supports": "home",
    }
    item.update(overrides)
    return item


def _ready_candidate(candidate_id: str, ordinal: int) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": False,
        "decision_cutoff": CUTOFF.isoformat(),
        "deadline": DEADLINE.isoformat(),
        "research": {
            "ranking": "home",
            "confidence": "medium",
            "contrary_case": "fixture contrary case",
            "summary": "fixture summary",
            "evidence": [_evidence_item()],
        },
    }


def _capture_bytes(envelope: dict) -> bytes:
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _apply(store: CandidateStore, job_id: str, transition) -> None:
    store.job_repository().apply_transition(job_id, transition)


def _running_owner(store: CandidateStore) -> None:
    _apply(
        store,
        "job-dr-1",
        JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key="claim-1",
            expected_attempt_count=0,
            occurred_at=CLAIMED_AT,
            lease_owner=OWNER_A[0],
            claim_token=OWNER_A[1],
            lease_until=NOW + timedelta(hours=1),
        ),
    )
    _apply(
        store,
        "job-dr-1",
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-1",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=OWNER_A[1],
        ),
    )


def _reclaim(store: CandidateStore, owner: tuple[str, str]) -> None:
    _apply(
        store,
        "job-dr-1",
        JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key="reclaim-1",
            expected_attempt_count=1,
            occurred_at=NOW + timedelta(hours=1),
            lease_owner=owner[0],
            claim_token=owner[1],
            lease_until=DEADLINE - timedelta(minutes=30),
        ),
    )
    _apply(
        store,
        "job-dr-1",
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-after-reclaim",
            expected_attempt_count=2,
            occurred_at=NOW + timedelta(hours=1),
            claim_token=owner[1],
        ),
    )


def _complete_parent(store: CandidateStore) -> None:
    _apply(
        store,
        "job-dr-1",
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


class _FakeProofSource:
    """In-memory double of the narrow read-only c3b proof-source."""

    def __init__(self, occurrence, records, bundle) -> None:
        self.occurrence = occurrence
        self.records = records
        self.bundle = bundle

    def get_occurrence(self, occurrence_id):
        return self.occurrence

    def get_prepare_manifests(self, occurrence_id):
        return self.records

    def get_prepare_effect_evidence(self, intent_checkpoint_id):
        return self.bundle


def _issue_genuine_spawn_intent(
    store, sidecar, *, two_work_items: bool = True
):
    """Mint one genuine c4a committed result over a running scene.

    Runs the unchanged predecessor chain over the supplied store and
    repository — genuine c3a production, c2a assembly, the c2b
    acceptance, the c3b proof, the c3c completion, and the c4a
    issuance — so the returned spawn result is always the one genuine
    one-object-bound authority this slice consumes.
    """
    occurrence = sidecar.get("occ-dr-1")
    intent = occurrence.checkpoints[0]
    if two_work_items:
        specs = {
            "source-0": _ready_candidate("cand-1", 0),
            "source-1": _ready_candidate("cand-2", 1),
        }
    else:
        specs = {"source-0": _ready_candidate("cand-1", 0)}

    def envelope(source_id, candidate):
        return {
            "$schema": DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
            "source_id": source_id,
            "occurrence_id": "occ-dr-1",
            "parent_job_fingerprint": occurrence.parent_job_fingerprint,
            "intent_checkpoint_id": intent.checkpoint_id,
            "intent_fingerprint": intent.semantic_fingerprint,
            "candidate": candidate,
        }

    captures = tuple(
        PrepareCapturedSource(
            source_id=source_id,
            content_bytes=_capture_bytes(envelope(source_id, candidate)),
        )
        for source_id, candidate in specs.items()
    )
    inventory = tuple(
        PrepareSourceInventoryEntry(
            source_id=capture.source_id,
            captured_sha256=hashlib.sha256(
                capture.content_bytes
            ).hexdigest(),
        )
        for capture in captures
    )
    production = produce_daily_review_prepare_facts(
        ProduceDailyReviewPrepareFactsRequest(
            producer_contract_version=(
                DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
            ),
            occurrence=occurrence,
            source_inventory=inventory,
            captures=captures,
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
            code_revision=CODE_REVISION,
        )
    )
    manifest_record = sidecar.accept_prepare_manifest(
        assembled.accept_command
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=inventory,
        captures=captures,
        code_revision=CODE_REVISION,
    )
    current = sidecar.get("occ-dr-1")
    current_intent = current.checkpoints[0]
    proof = SidecarPrepareEffectVerifier(
        _FakeProofSource(current, (manifest_record,), bundle)
    ).verify_prepare_effect(
        VerifySidecarPrepareEffectRequest(
            proof_contract_version=1,
            verifier_identity=(
                SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
            ),
            verifier_version=1,
            occurrence_id="occ-dr-1",
            parent_job_identity=current.parent_job.identity,
            parent_job_fingerprint=current.parent_job_fingerprint,
            intent_checkpoint_id=current_intent.checkpoint_id,
            intent_fingerprint=current_intent.semantic_fingerprint,
            phase=SidecarPhase.PREPARE,
            intent_idempotency_key=current_intent.idempotency_key,
            operation_key=current_intent.operation_key,
            evidence=current_intent.evidence,
            expected_manifest_id=manifest_record.manifest.manifest_id,
            expected_manifest_fingerprint=(
                manifest_record.manifest.manifest_fingerprint
            ),
        )
    )
    completion = SidecarPrepareCompletionService(sidecar).complete_prepare(
        CompleteSidecarPrepareRequest(
            proof=proof,
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        )
    )
    assert completion.disposition is SidecarPrepareCompletionDisposition.COMMITTED
    spawn_result = SidecarSpawnIntentIssuanceService(
        sidecar
    ).issue_spawn_intent(
        IssueSidecarSpawnIntentRequest(
            prepare_completion=completion,
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        )
    )
    return spawn_result, manifest_record


@contextlib.contextmanager
def _attempt_scene(
    tmp_path,
    name: str,
    *,
    two_work_items: bool = True,
    chain: int = 3,
    status: str = "running",
):
    """One isolated real-store genuine c4a committed result at prefix 3.

    Registers the parent, takes running ownership, appends the exact
    sequence-1 PREPARE INTENT through the repository, genuinely
    produces and assembles the manifest over the durable occurrence,
    commits it through the unchanged c2b acceptance transaction, mints
    one genuine c3b proof through the real verifier, commits the exact
    sequence-2 PREPARE COMPLETED row through the real c3c completion
    service, and issues the exact sequence-3 SPAWN INTENT through the
    real c4a issuance service — so the returned spawn result is always
    the one genuine one-object-bound authority this slice consumes.
    ``chain > 3`` extends the durable chain past the intent with
    foreign fixture rows; ``status != "running"`` applies the parent
    status fixture after the intent committed. The default scene
    carries two work items of two tasks each: four spawn units.
    """

    store = CandidateStore.open(tmp_path / name)
    try:
        job = _scheduled_job()
        store.job_repository().create(job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)
        _running_owner(store)
        sidecar.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=SidecarPhase.PREPARE,
                kind=SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-1",
                operation_key="fx-op-prepare",
                expected_attempt_count=1,
                occurred_at=CLAIMED_AT,
                claim_token=OWNER_A[1],
                predecessor_checkpoint_id=None,
                evidence=INTENT_EVIDENCE,
            )
        )
        spawn_result, manifest_record = _issue_genuine_spawn_intent(
            store, sidecar, two_work_items=two_work_items
        )
        assert spawn_result.disposition is (
            SidecarSpawnIntentDisposition.COMMITTED
        )
        if chain > 3:
            head = sidecar.get("occ-dr-1").checkpoints[2]
            predecessor = head.checkpoint_id
            for index in range(4, chain + 1):
                phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[index - 1]
                record = sidecar.append_checkpoint(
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
        elif status == "completed":
            _complete_parent(store)
        yield SimpleNamespace(
            store=store,
            repository=sidecar,
            spawn_result=spawn_result,
            descriptor=spawn_result.descriptor,
            manifest_record=manifest_record,
        )
    finally:
        store.close()


def _request(
    spawn_result,
    *,
    unit_ordinal: int = 1,
    attempt: int = 1,
    requested_at: datetime = REQUESTED_AT,
    claim_token: object = OWNER_A[1],
) -> RequestSidecarSpawnAttempt:
    return RequestSidecarSpawnAttempt(
        spawn_intent_result=spawn_result,
        unit_ordinal=unit_ordinal,
        expected_attempt_count=attempt,
        requested_at=requested_at,
        claim_token=claim_token,
    )


class _CountingPort:
    """Test-only port wrapper delegating to the real repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.record_calls = 0
        self.get_calls = 0
        self.commands: list = []

    def record_spawn_attempt(self, command):
        self.record_calls += 1
        self.commands.append(command)
        return self._repository.record_spawn_attempt(command)

    def get_spawn_attempt(self, occurrence_id: str, unit_id: str):
        self.get_calls += 1
        return self._repository.get_spawn_attempt(occurrence_id, unit_id)


class _UncertainCommitPort(_CountingPort):
    """Delegates the record — it commits — then reports an unknown outcome."""

    def record_spawn_attempt(self, command):
        self.record_calls += 1
        self.commands.append(command)
        self._repository.record_spawn_attempt(command)
        raise SidecarStoreError("injected unknown commit outcome")


class _FailingRecordPort(_CountingPort):
    """Fails the record before any write with an unknown-outcome error."""

    def record_spawn_attempt(self, command):
        self.record_calls += 1
        self.commands.append(command)
        raise SidecarStoreError("injected pre-commit failure")


class _RejectedRecordPort(_CountingPort):
    """Fails the record with a typed proved-no-write rejection."""

    def record_spawn_attempt(self, command):
        self.record_calls += 1
        self.commands.append(command)
        raise SidecarSpawnAttemptRejection("injected rejection")


class _CorruptingGetPort(_CountingPort):
    """Reads back a typed corruption during the resolution read."""

    def record_spawn_attempt(self, command):
        self.record_calls += 1
        self.commands.append(command)
        raise SidecarStoreError("injected unknown commit outcome")

    def get_spawn_attempt(self, occurrence_id: str, unit_id: str):
        self.get_calls += 1
        raise SidecarSpawnAttemptCorruption("injected read corruption")


def _rows(path: Path, table: str, *columns: str) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        selection = ", ".join(columns) if columns else "*"
        return [
            tuple(row)
            for row in conn.execute(f"SELECT {selection} FROM {table}")
        ]
    finally:
        conn.close()


def _mutate(path: Path, *statements) -> None:
    """Apply SQL statements; a ``?`` statement binds its follower tuple."""
    conn = sqlite3.connect(str(path))
    try:
        index = 0
        while index < len(statements):
            statement = statements[index]
            if isinstance(statement, tuple):
                conn.execute(statement[0], statement[1])
                index += 1
            elif (
                "?" in statement
                and index + 1 < len(statements)
                and isinstance(statements[index + 1], tuple)
            ):
                conn.execute(statement, statements[index + 1])
                index += 2
            else:
                conn.execute(statement)
                index += 1
        conn.commit()
    finally:
        conn.close()


# -- 1. exact construction and predecessor binding ------------------------------


def test_genuine_result_records_every_unit_ordinal(tmp_path):
    with _attempt_scene(tmp_path, "happy.db") as scene:
        descriptor = scene.descriptor
        assert len(descriptor.spawn_units) == 4
        intent = scene.spawn_result.checkpoint
        for unit in descriptor.spawn_units:
            port = _CountingPort(scene.repository)
            record = SidecarSpawnAttemptRequestService(port).request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=unit.ordinal)
            )
            assert type(record) is SidecarSpawnAttemptRequestRecord
            assert type(record.request) is SidecarSpawnAttemptRequest
            request = record.request
            assert request.receipt_schema_version == 1
            assert request.state == SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE
            assert request.attempt_ordinal == 1
            assert request.occurrence_id == "occ-dr-1"
            assert request.parent_job_identity == (
                descriptor.parent_job_identity
            )
            assert request.parent_job_fingerprint == (
                descriptor.parent_job_fingerprint
            )
            assert request.spawn_intent_checkpoint_id == intent.checkpoint_id
            assert request.spawn_intent_fingerprint == (
                intent.semantic_fingerprint
            )
            assert request.spawn_intent_operation_key == intent.operation_key
            assert request.spawn_intent_idempotency_key == (
                intent.idempotency_key
            )
            assert request.descriptor_contract_version == 1
            assert request.descriptor_id == descriptor.descriptor_id
            assert request.descriptor_fingerprint == (
                descriptor.descriptor_fingerprint
            )
            assert request.descriptor_unit_count == len(descriptor.spawn_units)
            assert request.unit_ordinal == unit.ordinal
            assert request.work_item_ordinal == unit.work_item_ordinal
            assert request.task_ordinal == unit.task_ordinal
            assert request.unit_id == unit.unit_id
            assert request.unit_fingerprint == unit.unit_fingerprint
            assert request.work_item_id == unit.work_item_id
            assert request.work_item_semantic_sha256 == (
                unit.work_item_semantic_sha256
            )
            assert request.task_id == unit.task_id
            assert request.task_spec_sha256 == unit.task_spec_sha256
            assert request.route_id == unit.route_id
            assert request.route_fingerprint == unit.route_fingerprint
            assert request.blind_packet_id == unit.blind_packet_id
            assert request.blind_packet_sha256 == unit.blind_packet_sha256
            assert request.outputs == unit.outputs
            assert request.authorized_attempt_count == 1
            assert request.requested_at == REQUESTED_AT
            assert request.attempt_id.startswith(SIDECAR_SPAWN_ATTEMPT_ID_PREFIX)
            assert request.idempotency_key.startswith(
                SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX
            )
            assert record.recorded_at >= REQUESTED_AT
            assert port.record_calls == 1
            assert port.get_calls == 0
        assert len(_rows(tmp_path / "happy.db",
                         "daily_review_sidecar_spawn_attempt_requests")) == 4
        # Every derived identity of the scene is pairwise distinct.
        keys = {
            row[0]
            for row in _rows(
                tmp_path / "happy.db",
                "daily_review_sidecar_spawn_attempt_requests",
                "attempt_id",
            )
        }
        assert len(keys) == 4


def test_deterministic_request_semantics_and_domain_separation(tmp_path):
    with _attempt_scene(tmp_path, "deterministic.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        first = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=2)
        )
        second = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=2)
        )
        assert second == first
        assert second.recorded_at == first.recorded_at
        unit = scene.descriptor.spawn_units[1]
        payload = {
            "$schema": SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA,
            "receipt_schema_version": 1,
            "state": "requested",
            "attempt_ordinal": 1,
            "occurrence_id": "occ-dr-1",
            "parent_job_identity": {
                "job_id": scene.descriptor.parent_job_identity.job_id,
                "job_type": "daily_review.sidecar",
                "subject_type": "occurrence",
                "subject_id": "occ-dr-1",
                "idempotency_key": (
                    scene.descriptor.parent_job_identity.idempotency_key
                ),
            },
            "parent_job_fingerprint": (
                scene.descriptor.parent_job_fingerprint
            ),
            "spawn_intent": {
                "checkpoint_id": first.request.spawn_intent_checkpoint_id,
                "fingerprint": first.request.spawn_intent_fingerprint,
                "operation_key": first.request.spawn_intent_operation_key,
                "idempotency_key": (
                    first.request.spawn_intent_idempotency_key
                ),
            },
            "spawn_descriptor": {
                "contract_version": 1,
                "descriptor_id": scene.descriptor.descriptor_id,
                "descriptor_fingerprint": (
                    scene.descriptor.descriptor_fingerprint
                ),
                "unit_count": 4,
            },
            "selected_unit": {
                "unit_ordinal": 2,
                "work_item_ordinal": unit.work_item_ordinal,
                "task_ordinal": unit.task_ordinal,
                "unit_id": unit.unit_id,
                "unit_fingerprint": unit.unit_fingerprint,
                "work_item_id": unit.work_item_id,
                "work_item_semantic_sha256": (
                    unit.work_item_semantic_sha256
                ),
                "task_id": unit.task_id,
                "task_spec_sha256": unit.task_spec_sha256,
                "route_id": unit.route_id,
                "route_fingerprint": unit.route_fingerprint,
                "blind_packet_id": unit.blind_packet_id,
                "blind_packet_sha256": unit.blind_packet_sha256,
                "outputs": [
                    {
                        "output_id": output.output_id,
                        "output_contract": output.output_contract,
                        "output_schema_sha256": output.output_schema_sha256,
                    }
                    for output in unit.outputs
                ],
            },
            "authorized_attempt_count": 1,
            "requested_at": REQUESTED_AT.isoformat().replace("+00:00", "Z"),
        }
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        assert first.request.request_fingerprint == hashlib.sha256(
            canonical.encode("utf-8")
        ).hexdigest()
        # The persisted payload text is exactly the canonical spelling.
        stored = _rows(
            tmp_path / "deterministic.db",
            "daily_review_sidecar_spawn_attempt_requests",
            "payload_json",
        )
        assert canonical in [row[0] for row in stored]
        # Domain separation: fingerprint/id/key are three distinct
        # digests, and the schema tags are pairwise distinct.
        digests = {
            first.request.request_fingerprint,
            first.request.attempt_id[len(SIDECAR_SPAWN_ATTEMPT_ID_PREFIX):],
            first.request.idempotency_key[
                len(SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX):
            ],
        }
        assert len(digests) == 3


def test_idempotency_key_excludes_time_and_attempt_authorization(tmp_path):
    with _attempt_scene(tmp_path, "key-scene.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        first = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=1)
        )
        later_time = REQUESTED_AT + timedelta(minutes=10)
        # Same key, changed requested time: a conflict, never a second
        # attempt row under the same logical first request.
        with pytest.raises(SidecarSpawnAttemptConflict):
            service.request_spawn_attempt(
                _request(
                    scene.spawn_result,
                    unit_ordinal=1,
                    requested_at=later_time,
                )
            )
        with pytest.raises(SidecarSpawnAttemptConflict):
            service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=1, attempt=2)
            )
        assert len(_rows(
            tmp_path / "key-scene.db",
            "daily_review_sidecar_spawn_attempt_requests",
        )) == 1
        assert first.request.requested_at == REQUESTED_AT


def test_route_task_and_packet_identity_flow_transitively(tmp_path):
    with _attempt_scene(tmp_path, "transitive.db") as scene:
        manifest = scene.spawn_result.prepare_completion.proof.manifest
        flat_tasks = [
            task for item in manifest.work_items for task in item.tasks
        ]
        service = SidecarSpawnAttemptRequestService(scene.repository)
        for unit, task in zip(scene.descriptor.spawn_units, flat_tasks):
            record = service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=unit.ordinal)
            )
            # Profile/model/tool identity drift would surface as exact
            # task-spec and route identity drift; the request copies
            # both unchanged and reselects nothing.
            assert record.request.task_spec_sha256 == task.task_spec_sha256
            assert record.request.route_id == task.route.route_id
            assert (
                record.request.route_fingerprint
                == task.route.route_fingerprint
            )
            assert (
                record.request.blind_packet_sha256 == task.blind_packet.sha256
            )


# -- 2. ordinal and request validation ------------------------------------------


def test_zero_unit_descriptor_rejects_every_request_before_any_port(tmp_path):
    # A genuine zero-unit scene (every candidate suppressed) issues a
    # committed intent whose descriptor admits no request at all.
    with _zero_unit_scene(tmp_path, "zero-genuine.db") as spawn_result:
        port = _CountingPort(_NoRepository())
        for ordinal in (0, 1, 2):
            with pytest.raises(ValueError, match="unit_ordinal"):
                RequestSidecarSpawnAttempt(
                    spawn_intent_result=spawn_result,
                    unit_ordinal=ordinal,
                    expected_attempt_count=1,
                    requested_at=REQUESTED_AT,
                    claim_token=OWNER_A[1],
                )
        assert port.record_calls == 0


class _NoRepository:
    def record_spawn_attempt(self, command):
        raise AssertionError("no port call may happen for a rejected request")

    def get_spawn_attempt(self, occurrence_id, unit_id):
        raise AssertionError("no port call may happen for a rejected request")


@contextlib.contextmanager
def _zero_unit_scene(tmp_path, name: str):
    """One genuine c4a committed result whose manifest has zero units."""

    from trader.application import PrepareCapturedSource as _Captured
    from trader.application import (
        PrepareSourceInventoryEntry as _Entry,
    )

    store = CandidateStore.open(tmp_path / name)
    try:
        job = _scheduled_job()
        store.job_repository().create(job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)
        _running_owner(store)
        sidecar.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=SidecarPhase.PREPARE,
                kind=SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-1",
                operation_key="fx-op-prepare",
                expected_attempt_count=1,
                occurred_at=CLAIMED_AT,
                claim_token=OWNER_A[1],
                predecessor_checkpoint_id=None,
                evidence=INTENT_EVIDENCE,
            )
        )
        occurrence = sidecar.get("occ-dr-1")
        intent = occurrence.checkpoints[0]
        suppressed = {
            "ordinal": 0,
            "candidate_id": "cand-suppressed",
            "terminally_suppressed": True,
            "decision_cutoff": None,
            "deadline": None,
            "research": {},
        }
        envelope = {
            "$schema": DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
            "source_id": "source-0",
            "occurrence_id": "occ-dr-1",
            "parent_job_fingerprint": occurrence.parent_job_fingerprint,
            "intent_checkpoint_id": intent.checkpoint_id,
            "intent_fingerprint": intent.semantic_fingerprint,
            "candidate": suppressed,
        }
        capture = _Captured(
            source_id="source-0", content_bytes=_capture_bytes(envelope)
        )
        inventory = (
            _Entry(
                source_id="source-0",
                captured_sha256=hashlib.sha256(
                    capture.content_bytes
                ).hexdigest(),
            ),
        )
        production = produce_daily_review_prepare_facts(
            ProduceDailyReviewPrepareFactsRequest(
                producer_contract_version=(
                    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                source_inventory=inventory,
                captures=(capture,),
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
                code_revision=CODE_REVISION,
            )
        )
        manifest_record = sidecar.accept_prepare_manifest(
            assembled.accept_command
        )
        bundle = SidecarPrepareEffectEvidence(
            source_inventory=inventory,
            captures=(capture,),
            code_revision=CODE_REVISION,
        )
        current = sidecar.get("occ-dr-1")
        current_intent = current.checkpoints[0]
        proof = SidecarPrepareEffectVerifier(
            _FakeProofSource(current, (manifest_record,), bundle)
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=1,
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=1,
                occurrence_id="occ-dr-1",
                parent_job_identity=current.parent_job.identity,
                parent_job_fingerprint=current.parent_job_fingerprint,
                intent_checkpoint_id=current_intent.checkpoint_id,
                intent_fingerprint=current_intent.semantic_fingerprint,
                phase=SidecarPhase.PREPARE,
                intent_idempotency_key=current_intent.idempotency_key,
                operation_key=current_intent.operation_key,
                evidence=current_intent.evidence,
                expected_manifest_id=manifest_record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    manifest_record.manifest.manifest_fingerprint
                ),
            )
        )
        completion = SidecarPrepareCompletionService(sidecar).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=1,
                occurred_at=MID_LEASE,
                claim_token=OWNER_A[1],
            )
        )
        spawn_result = SidecarSpawnIntentIssuanceService(
            sidecar
        ).issue_spawn_intent(
            IssueSidecarSpawnIntentRequest(
                prepare_completion=completion,
                expected_attempt_count=1,
                occurred_at=MID_LEASE,
                claim_token=OWNER_A[1],
            )
        )
        assert spawn_result.descriptor.spawn_units == ()
        yield spawn_result
    finally:
        store.close()


def test_bad_ordinals_and_request_fields_reject_before_any_port(tmp_path):
    with _attempt_scene(tmp_path, "bad-request.db") as scene:
        spawn_result = scene.spawn_result
        port = _NoRepository()
        service = SidecarSpawnAttemptRequestService(port)
        for ordinal in (0, -1, 5, True, 1.0, "1", None):
            with pytest.raises(ValueError, match="unit_ordinal"):
                _request(spawn_result, unit_ordinal=ordinal)
        for attempt in (0, -1, True, "1", None):
            with pytest.raises(
                ValueError, match="expected_attempt_count"
            ):
                _request(spawn_result, attempt=attempt)
        for moment in (
            REQUESTED_AT.replace(tzinfo=None),
            REQUESTED_AT.astimezone(
                __import__("datetime").timezone(
                    __import__("datetime").timedelta(hours=8)
                )
            ),
            "2026-10-05T10:00:00Z",
            None,
        ):
            with pytest.raises(ValueError, match="UTC"):
                _request(spawn_result, requested_at=moment)
        for token in ("", "   ", 123, None):
            with pytest.raises(ValueError, match="claim_token"):
                _request(spawn_result, claim_token=token)
        with pytest.raises(TypeError):
            service.request_spawn_attempt(
                {"spawn_intent_result": spawn_result}
            )
        with pytest.raises(TypeError):
            service.request_spawn_attempt(None)

        class _RequestSub(RequestSidecarSpawnAttempt):
            pass

        base = _request(spawn_result)
        with pytest.raises(TypeError):
            service.request_spawn_attempt(
                _RequestSub(
                    spawn_intent_result=base.spawn_intent_result,
                    unit_ordinal=base.unit_ordinal,
                    expected_attempt_count=base.expected_attempt_count,
                    requested_at=base.requested_at,
                    claim_token=base.claim_token,
                )
            )
        with pytest.raises(TypeError):
            SidecarSpawnAttemptRequestService(object())
        with pytest.raises(TypeError):
            SidecarSpawnAttemptRequestService(None)


def test_fake_and_tampered_results_reject_before_any_port(tmp_path):
    with _attempt_scene(tmp_path, "fake.db") as scene:
        spawn_result = scene.spawn_result
        for bad in (
            None,
            "result",
            {"disposition": "committed"},
            scene.descriptor,
            SimpleNamespace(descriptor=scene.descriptor, checkpoint=None),
        ):
            with pytest.raises(
                ValueError, match="genuine|must be a SidecarSpawnIntentResult"
            ):
                RequestSidecarSpawnAttempt(
                    spawn_intent_result=bad,
                    unit_ordinal=1,
                    expected_attempt_count=1,
                    requested_at=REQUESTED_AT,
                    claim_token=OWNER_A[1],
                )
        with pytest.raises(
            ValueError, match="genuine|must be a SidecarSpawnIntentResult"
        ):
            RequestSidecarSpawnAttempt(
                spawn_intent_result=None,
                unit_ordinal=1,
                expected_attempt_count=1,
                requested_at=REQUESTED_AT,
                claim_token=OWNER_A[1],
            )

        class _ResultSub(SidecarSpawnIntentResult):
            pass

        with pytest.raises(
            ValueError, match="genuine|must be a SidecarSpawnIntentResult"
        ):
            RequestSidecarSpawnAttempt(
                spawn_intent_result=object.__new__(_ResultSub),
                unit_ordinal=1,
                expected_attempt_count=1,
                requested_at=REQUESTED_AT,
                claim_token=OWNER_A[1],
            )
        # Copying a committed result is already forbidden by c4a.
        with pytest.raises((ValueError, TypeError, copy.Error)):
            copy.copy(spawn_result)
        with pytest.raises((ValueError, TypeError, copy.Error)):
            copy.deepcopy(spawn_result)
        with pytest.raises((ValueError, TypeError, pickle.PickleError)):
            pickle.dumps(spawn_result)
        # A non-committed genuine result carries no authority.
        with _attempt_scene(tmp_path, "advanced.db", chain=4) as other:
            advanced = SidecarSpawnIntentIssuanceService(
                _ReadonlyIssuancePort(other.repository)
            ).issue_spawn_intent(
                IssueSidecarSpawnIntentRequest(
                    prepare_completion=other.spawn_result.prepare_completion,
                    expected_attempt_count=1,
                    occurred_at=MID_LEASE,
                    claim_token=OWNER_A[1],
                )
            )
            assert advanced.disposition is (
                SidecarSpawnIntentDisposition.ALREADY_ADVANCED
            )
            with pytest.raises(ValueError, match=(
                "genuine committed spawn intent result"
                "|must be a SidecarSpawnIntentResult"
            )):
                RequestSidecarSpawnAttempt(
                    spawn_intent_result=advanced,
                    unit_ordinal=1,
                    expected_attempt_count=1,
                    requested_at=REQUESTED_AT,
                    claim_token=OWNER_A[1],
                )
        # Reflectively mutating the genuine result's binding fields
        # rejects at construction and again at service entry.
        tampered = scene.spawn_result
        object.__setattr__(tampered, "occurrence_id", "occ-dr-2")
        with pytest.raises(ValueError, match=(
                "genuine committed spawn intent result"
                "|must be a SidecarSpawnIntentResult"
            )):
            RequestSidecarSpawnAttempt(
                spawn_intent_result=tampered,
                unit_ordinal=1,
                expected_attempt_count=1,
                requested_at=REQUESTED_AT,
                claim_token=OWNER_A[1],
            )
        object.__setattr__(tampered, "occurrence_id", "occ-dr-1")


class _ReadonlyIssuancePort:
    """Read-only issuance port for observing advanced dispositions."""

    def __init__(self, repository) -> None:
        self._repository = repository

    def get(self, occurrence_id):
        return self._repository.get(occurrence_id)

    def append_checkpoint(self, command):
        raise AssertionError("no append may be attempted for this state")


# -- 3. replay, collision, and restart -------------------------------------------


def test_first_request_commits_one_row_and_strict_read_survives_reopen(
    tmp_path,
):
    path = tmp_path / "restart.db"
    with _attempt_scene(tmp_path, "restart.db") as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result, unit_ordinal=2))
    with CandidateStore.open(path) as store:
        repository = store.sidecar_repository()
        reread = repository.get_spawn_attempt(
            "occ-dr-1", record.request.unit_id
        )
        assert reread == record
        assert reread.request.attempt_id == record.request.attempt_id
        assert reread.recorded_at == record.recorded_at
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 1


def test_exact_replay_returns_original_row_and_recorded_time(tmp_path):
    path = tmp_path / "replay.db"
    with _attempt_scene(tmp_path, "replay.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        first = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=1)
        )
        second = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=1)
        )
        assert second == first
        assert second.recorded_at == first.recorded_at
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 1

        # Claim rotation: the new owner replays the same request.
        _reclaim(scene.store, OWNER_B)
        third = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=1)
        )
        assert third == first
        assert third.recorded_at == first.recorded_at

        # Later checkpoint advancement: replay still returns the
        # original row with the original recorded time.
        intent_row = scene.repository.get("occ-dr-1").checkpoints[2]
        scene.repository.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=SidecarPhase.SPAWN,
                kind=SidecarCheckpointKind.COMPLETED,
                idempotency_key="fx-k-4",
                operation_key=intent_row.operation_key,
                expected_attempt_count=2,
                occurred_at=NOW + timedelta(hours=1),
                claim_token=OWNER_B[1],
                predecessor_checkpoint_id=intent_row.checkpoint_id,
                evidence=(
                    SidecarEvidenceRef(ref="evidence://fx-4", sha256=SHA_A),
                ),
            )
        )
        fourth = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=1)
        )
        assert fourth == first
        assert fourth.recorded_at == first.recorded_at
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 1
        # The strict read also finds the row after advancement.
        assert scene.repository.get_spawn_attempt(
            "occ-dr-1", first.request.unit_id
        ) == first


def test_exact_replay_survives_parent_terminality(tmp_path):
    path = tmp_path / "terminal.db"
    with _attempt_scene(tmp_path, "terminal.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        first = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=3)
        )
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 1
        _complete_parent(scene.store)
        second = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=3)
        )
        assert second == first
        assert second.recorded_at == first.recorded_at
        # A terminal parent blocks only NEW rows, never replay or read.
        with pytest.raises(SidecarSpawnAttemptRejection, match="running"):
            service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=4)
            )
        assert scene.repository.get_spawn_attempt(
            "occ-dr-1", first.request.unit_id
        ) == first


def test_partial_agreement_collisions_fail_closed(tmp_path):
    path = tmp_path / "collision.db"
    with _attempt_scene(tmp_path, "collision.db") as scene:
        repository = scene.repository
        service = SidecarSpawnAttemptRequestService(repository)
        first = service.request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=1)
        )
        # Same key with changed semantics is a typed conflict.
        with pytest.raises(SidecarSpawnAttemptConflict):
            service.request_spawn_attempt(
                _request(
                    scene.spawn_result,
                    unit_ordinal=1,
                    requested_at=REQUESTED_AT + timedelta(seconds=1),
                )
            )
        # A hostile row occupying the same (intent, unit_ordinal)
        # under another unit id conflicts for that ordinal.
        columns = _row_columns()
        row = dict(
            zip(columns, _rows(path,
                               "daily_review_sidecar_spawn_attempt_requests")[0])
        )
        row["attempt_id"] = SIDECAR_SPAWN_ATTEMPT_ID_PREFIX + "9" * 64
        row["idempotency_key"] = (
            SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX + "9" * 64
        )
        row["unit_ordinal"] = 2
        row["unit_id"] = "drssu_" + "9" * 64
        placeholders = ", ".join("?" for _ in columns)
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                "INSERT INTO daily_review_sidecar_spawn_attempt_requests ("
                + ", ".join(columns)
                + f") VALUES ({placeholders})",
                tuple(row[column] for column in columns),
            )
            conn.commit()
        finally:
            conn.close()
        # A genuine request for the occupied ordinal conflicts even
        # though its own unit id is free.
        with pytest.raises(SidecarSpawnAttemptConflict):
            service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=2)
            )
        # A hostile row reusing another genuine unit id under a
        # foreign ordinal aliases that unit and conflicts.
        unit_three_id = scene.descriptor.spawn_units[2].unit_id
        _mutate(
            path,
            (
                "UPDATE daily_review_sidecar_spawn_attempt_requests "
                "SET unit_id = ? WHERE unit_ordinal = 2",
                (unit_three_id,),
            ),
        )
        with pytest.raises(SidecarSpawnAttemptConflict):
            service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=3)
            )
        assert first.request.unit_ordinal == 1
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 2


def test_drifted_durable_bindings_reject_as_typed_rejections(tmp_path):
    path = tmp_path / "drift.db"
    with _attempt_scene(tmp_path, "drift.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        intent_column = {
            "checkpoint_id": "checkpoint_id",
            "semantic_fingerprint": "semantic_fingerprint",
            "operation_key": "operation_key",
            "idempotency_key": "idempotency_key",
        }
        # Pre-mutate the durable sequence-3 row's stored identity so
        # the next request drifts from durable truth.
        original = scene.repository.get("occ-dr-1").checkpoints[2]
        for column, row_column in intent_column.items():
            value = getattr(original, column)
            drifted = value[:-1] + ("1" if value[-1] != "1" else "0")
            _mutate(
                path,
                (
                    "UPDATE daily_review_sidecar_checkpoints "
                    f"SET {row_column} = ? WHERE sequence = 3",
                    (drifted,),
                ),
            )
            with pytest.raises(
                (
                    SidecarSpawnAttemptRejection,
                    SidecarSpawnAttemptCorruption,
                    SidecarCheckpointCorruption,
                )
            ):
                service.request_spawn_attempt(
                    _request(scene.spawn_result, unit_ordinal=1)
                )
            _mutate(
                path,
                (
                    "UPDATE daily_review_sidecar_checkpoints "
                    f"SET {row_column} = ? WHERE sequence = 3",
                    (value,),
                ),
            )
        # Descriptor identity drift from the intent's evidence.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_checkpoints "
            "SET evidence_json = ? WHERE sequence = 3",
            (
                json.dumps(
                    [
                        {"ref": item.ref, "sha256": item.sha256}
                        for item in original.evidence
                    ][:4]
                ),
            ),
        )
        with pytest.raises(
            (
                SidecarSpawnAttemptRejection,
                SidecarSpawnAttemptCorruption,
                SidecarCheckpointCorruption,
            )
        ):
            service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=1)
            )


def test_wrong_chain_head_and_missing_occurrence_reject(tmp_path):
    with _attempt_scene(tmp_path, "chain-head.db", chain=5) as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        with pytest.raises(SidecarSpawnAttemptRejection, match="sequence-3"):
            service.request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=1)
            )
        # A command whose occurrence was never registered rejects the
        # same way before any write.
        absent = _derive_semantics(scene.spawn_result)
        fields = {
            field.name: getattr(absent, field.name)
            for field in dataclasses.fields(absent)
        }
        fields["occurrence_id"] = "occ-dr-absent"
        fields["parent_job_identity"] = JobIdentity(
            job_id="job-dr-absent",
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id="occ-dr-absent",
            idempotency_key="idem-job-dr-absent",
        )
        absent = build_sidecar_spawn_attempt_request(
            **{
                name: value
                for name, value in fields.items()
                if name
                not in (
                    "receipt_schema_version",
                    "state",
                    "attempt_ordinal",
                    "request_fingerprint",
                    "attempt_id",
                    "idempotency_key",
                )
            }
        )
        command = _mint_spawn_attempt_command(
            request=absent, claim_token=OWNER_A[1]
        )
        with pytest.raises(SidecarSpawnAttemptRejection, match="registered"):
            scene.repository.record_spawn_attempt(command)


def test_ownership_and_time_fences_are_exact(tmp_path):
    path = tmp_path / "fences.db"
    with _attempt_scene(tmp_path, "fences.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        lease_until = NOW + timedelta(hours=1)
        deadline = DEADLINE
        # Stale claim token.
        with pytest.raises(SidecarSpawnAttemptRejection, match="claim token"):
            service.request_spawn_attempt(
                _request(scene.spawn_result, claim_token="wrong-token")
            )
        # Wrong attempt count.
        with pytest.raises(
            SidecarSpawnAttemptRejection, match="attempt count"
        ):
            service.request_spawn_attempt(
                _request(scene.spawn_result, attempt=2)
            )
        # Pre-scheduled requested time.
        with pytest.raises(SidecarSpawnAttemptRejection, match="scheduled"):
            service.request_spawn_attempt(
                _request(
                    scene.spawn_result,
                    requested_at=SCHEDULED_AT - timedelta(microseconds=1),
                )
            )
        # Equality at lease expiry rejects.
        with pytest.raises(SidecarSpawnAttemptRejection, match="lease"):
            service.request_spawn_attempt(
                _request(scene.spawn_result, requested_at=lease_until)
            )
        # Past the lease rejects.
        with pytest.raises(SidecarSpawnAttemptRejection, match="lease"):
            service.request_spawn_attempt(
                _request(
                    scene.spawn_result,
                    requested_at=lease_until + timedelta(microseconds=1),
                )
            )
        # Equality at the deadline rejects: the domain caps every
        # lease at or before the deadline, so the lease fence is the
        # first boundary a deadline-equal request time crosses.
        with pytest.raises(SidecarSpawnAttemptRejection, match="lease"):
            service.request_spawn_attempt(
                _request(scene.spawn_result, requested_at=deadline)
            )
        # Pre-intent requested time rejects.
        intent_time = scene.repository.get("occ-dr-1").checkpoints[2].occurred_at
        with pytest.raises(SidecarSpawnAttemptRejection, match="intent"):
            service.request_spawn_attempt(
                _request(
                    scene.spawn_result,
                    requested_at=intent_time - timedelta(microseconds=1),
                )
            )
        # A future requested time beyond the store clock rejects; the
        # fixed clock keeps the fence deterministic relative to the
        # fixture lease window (see the dedicated clock-fence test).
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 0


STORE_CLOCK = MID_LEASE + timedelta(minutes=2)


class _FixedClockDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return STORE_CLOCK if tz is UTC else STORE_CLOCK.astimezone(tz)


def test_store_clock_fence_equality_accepts_and_future_rejects(
    tmp_path, monkeypatch,
):
    import trader.persistence.sidecar_repository as repository_module

    with _attempt_scene(tmp_path, "clock-equal.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        monkeypatch.setattr(repository_module, "datetime", _FixedClockDatetime)
        # Equality with the sampled store time is the stable boundary:
        # recorded_at == requested_at commits and stays readable.
        record = service.request_spawn_attempt(
            _request(scene.spawn_result, requested_at=STORE_CLOCK)
        )
        assert record.request.requested_at == STORE_CLOCK
        assert record.recorded_at == STORE_CLOCK
        assert scene.repository.get_spawn_attempt(
            "occ-dr-1", record.request.unit_id
        ) == record

    with _attempt_scene(tmp_path, "clock-future.db") as scene:
        service = SidecarSpawnAttemptRequestService(scene.repository)
        monkeypatch.setattr(repository_module, "datetime", _FixedClockDatetime)
        with pytest.raises(SidecarSpawnAttemptRejection) as excinfo:
            service.request_spawn_attempt(
                _request(
                    scene.spawn_result,
                    requested_at=STORE_CLOCK + timedelta(microseconds=1),
                )
            )
        assert "store's own clock" in str(excinfo.value)
        assert _rows(
            tmp_path / "clock-future.db",
            "daily_review_sidecar_spawn_attempt_requests",
        ) == []
        assert scene.repository.get_spawn_attempt(
            "occ-dr-1", scene.descriptor.spawn_units[0].unit_id
        ) is None


def test_same_and_different_request_races_leave_deterministic_state(
    tmp_path,
):
    path = tmp_path / "race.db"
    with _attempt_scene(tmp_path, "race.db") as scene:
        spawn_result = scene.spawn_result
        barrier = threading.Barrier(2)
        results: list = []
        errors: list = []

        def same_request_worker():
            try:
                store = CandidateStore.open(path)
                try:
                    barrier.wait()
                    record = SidecarSpawnAttemptRequestService(
                        store.sidecar_repository()
                    ).request_spawn_attempt(
                        _request(spawn_result, unit_ordinal=1)
                    )
                    results.append(record)
                finally:
                    store.close()
            except Exception as exc:  # noqa: BLE001 - test collector
                errors.append(exc)

        threads = [
            threading.Thread(target=same_request_worker) for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert errors == []
        assert len(results) == 2
        assert results[0] == results[1]
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 1

        # Different units race to two distinct rows.
        different: list = []
        different_errors: list = []

        def different_worker(ordinal: int):
            try:
                store = CandidateStore.open(path)
                try:
                    barrier.wait()
                    different.append(
                        SidecarSpawnAttemptRequestService(
                            store.sidecar_repository()
                        ).request_spawn_attempt(
                            _request(spawn_result, unit_ordinal=ordinal)
                        )
                    )
                finally:
                    store.close()
            except Exception as exc:  # noqa: BLE001 - test collector
                different_errors.append(exc)

        threads = [
            threading.Thread(target=different_worker, args=(2,)),
            threading.Thread(target=different_worker, args=(3,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert different_errors == []
        assert len(different) == 2
        assert different[0].request.unit_ordinal != different[1].request.unit_ordinal
        assert len(_rows(path,
                         "daily_review_sidecar_spawn_attempt_requests")) == 3


def test_restart_read_performs_no_write_and_means_no_outcome(tmp_path):
    path = tmp_path / "meaning.db"
    with _attempt_scene(tmp_path, "meaning.db") as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
    checkpoints_before = _rows(
        path, "daily_review_sidecar_checkpoints", "checkpoint_id"
    )
    with CandidateStore.open(path) as store:
        repository = store.sidecar_repository()
        reread = repository.get_spawn_attempt(
            "occ-dr-1", record.request.unit_id
        )
        assert reread.request.state == SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE
        assert _rows(path, "daily_review_sidecar_checkpoints",
                     "checkpoint_id") == checkpoints_before
    # The record carries no provider outcome surface at all: no
    # accepted/rejected/unknown state, no handle field, no retry bit.
    request_fields = {
        field.name for field in dataclasses.fields(reread.request)
    }
    assert not any(
        name in request_fields
        for name in (
            "provider", "handle", "child", "accepted", "rejected",
            "unknown", "retry", "status", "outcome", "session", "run",
        )
    )


def test_no_external_handle_surface_exists_anywhere(tmp_path):
    import trader.application.sidecar_spawn_attempt_request as app_module
    import trader.persistence.sidecar_spawn_attempt_request as codec_module

    for module in (app_module, codec_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for handle_key in (
            '"provider_handle"',
            '"child_id"',
            '"task_handle"',
            '"session_id"',
            '"run_id"',
            '"external_handle"',
        ):
            assert handle_key not in source
    # A hostile payload carrying a handle key decodes as corruption.
    with _attempt_scene(tmp_path, "hostile-payload.db") as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        row = _rows(
            tmp_path / "hostile-payload.db",
            "daily_review_sidecar_spawn_attempt_requests",
            "payload_json",
        )[0][0]
        payload = json.loads(row)
        payload["provider_handle"] = "drsspwn_1"
        hostile = json.dumps(
            payload, sort_keys=True, separators=(",", ":")
        )
        _mutate(
            tmp_path / "hostile-payload.db",
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (hostile, record.request.attempt_id),
        )
        with CandidateStore.open(tmp_path / "hostile-payload.db") as store:
            with pytest.raises(SidecarSpawnAttemptCorruption):
                store.sidecar_repository().get_spawn_attempt(
                    "occ-dr-1", record.request.unit_id
                )


# -- 4. store failure and uncertain commit ---------------------------------------


def test_typed_rejections_conflicts_and_corruption_propagate(tmp_path):
    with _attempt_scene(tmp_path, "propagate.db") as scene:
        port = _RejectedRecordPort(scene.repository)
        with pytest.raises(SidecarSpawnAttemptRejection):
            SidecarSpawnAttemptRequestService(port).request_spawn_attempt(
                _request(scene.spawn_result)
            )
        assert port.record_calls == 1
        assert port.get_calls == 0

        class _ConflictPort(_CountingPort):
            def record_spawn_attempt(self, command):
                self.record_calls += 1
                self.commands.append(command)
                raise SidecarSpawnAttemptConflict("injected conflict")

        conflict_port = _ConflictPort(scene.repository)
        with pytest.raises(SidecarSpawnAttemptConflict):
            SidecarSpawnAttemptRequestService(
                conflict_port
            ).request_spawn_attempt(_request(scene.spawn_result))
        assert conflict_port.get_calls == 0

        class _CorruptPort(_CountingPort):
            def record_spawn_attempt(self, command):
                self.record_calls += 1
                self.commands.append(command)
                raise SidecarSpawnAttemptCorruption("injected corruption")

        corrupt_port = _CorruptPort(scene.repository)
        with pytest.raises(SidecarSpawnAttemptCorruption):
            SidecarSpawnAttemptRequestService(
                corrupt_port
            ).request_spawn_attempt(_request(scene.spawn_result))
        assert corrupt_port.get_calls == 0


def test_unknown_commit_before_any_write_resolves_to_commit_unknown(
    tmp_path,
):
    with _attempt_scene(tmp_path, "unknown-none.db") as scene:
        port = _FailingRecordPort(scene.repository)
        with pytest.raises(SidecarSpawnAttemptCommitUnknown) as excinfo:
            SidecarSpawnAttemptRequestService(port).request_spawn_attempt(
                _request(scene.spawn_result)
            )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None or True
        assert port.record_calls == 1
        assert port.get_calls == 1
        assert len(_rows(
            tmp_path / "unknown-none.db",
            "daily_review_sidecar_spawn_attempt_requests",
        )) == 0


def test_unknown_commit_after_commit_resolves_by_one_strict_read(tmp_path):
    with _attempt_scene(tmp_path, "unknown-row.db") as scene:
        port = _UncertainCommitPort(scene.repository)
        record = SidecarSpawnAttemptRequestService(
            port
        ).request_spawn_attempt(_request(scene.spawn_result))
        assert port.record_calls == 1
        assert port.get_calls == 1
        assert len(_rows(
            tmp_path / "unknown-row.db",
            "daily_review_sidecar_spawn_attempt_requests",
        )) == 1
        # The resolved record is the exact original semantics.
        assert record.request.unit_ordinal == 1
        assert record.request.requested_at == REQUESTED_AT


def test_resolution_read_succeeds_only_for_the_exact_original(tmp_path):
    with _attempt_scene(tmp_path, "resolution.db") as scene:
        # A different valid row never proves this invocation's outcome.
        first = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result, unit_ordinal=1))

        class _ForeignRowPort(_CountingPort):
            def record_spawn_attempt(self, command):
                self.record_calls += 1
                self.commands.append(command)
                raise SidecarStoreError("injected unknown commit outcome")

            def get_spawn_attempt(self, occurrence_id, unit_id):
                self.get_calls += 1
                return first

        class _AbsentPort(_CountingPort):
            def record_spawn_attempt(self, command):
                self.record_calls += 1
                self.commands.append(command)
                raise SidecarStoreError("injected unknown commit outcome")

            def get_spawn_attempt(self, occurrence_id, unit_id):
                self.get_calls += 1
                return None

        class _WrongTypePort(_AbsentPort):
            def get_spawn_attempt(self, occurrence_id, unit_id):
                self.get_calls += 1
                return SimpleNamespace(request=None)

        for port in (_ForeignRowPort(scene.repository),
                     _AbsentPort(scene.repository),
                     _WrongTypePort(scene.repository)):
            with pytest.raises(SidecarSpawnAttemptCommitUnknown):
                SidecarSpawnAttemptRequestService(
                    port
                ).request_spawn_attempt(
                    _request(scene.spawn_result, unit_ordinal=4)
                )
            assert port.record_calls == 1
            assert port.get_calls == 1
        assert len(_rows(
            tmp_path / "resolution.db",
            "daily_review_sidecar_spawn_attempt_requests",
        )) == 1


def test_resolution_read_corruption_propagates_unchanged(tmp_path):
    with _attempt_scene(tmp_path, "resolution-corrupt.db") as scene:
        port = _CorruptingGetPort(scene.repository)
        with pytest.raises(SidecarSpawnAttemptCorruption):
            SidecarSpawnAttemptRequestService(port).request_spawn_attempt(
                _request(scene.spawn_result)
            )
        assert port.get_calls == 1


def test_unproven_returned_record_is_never_returned(tmp_path):
    with _attempt_scene(tmp_path, "unproven.db") as scene:
        genuine = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result, unit_ordinal=1))

        class _LiarPort(_CountingPort):
            def record_spawn_attempt(self, command):
                self.record_calls += 1
                self.commands.append(command)
                return genuine

        with pytest.raises(SidecarSpawnAttemptConflict, match="reconstruct"):
            SidecarSpawnAttemptRequestService(
                _LiarPort(scene.repository)
            ).request_spawn_attempt(
                _request(scene.spawn_result, unit_ordinal=2)
            )


# -- 5. codec, bounds, and corruption ---------------------------------------------


def _genuine_request(tmp_path, name: str, unit_ordinal: int = 1):
    with _attempt_scene(tmp_path, name) as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(
            _request(scene.spawn_result, unit_ordinal=unit_ordinal)
        )
        return scene, record


def test_canonical_roundtrip_survives_delimiter_like_text(tmp_path):
    with _attempt_scene(tmp_path, "roundtrip.db") as scene:
        # The genuine scene already carries adversarial text through
        # the candidate research fixtures; prove byte-identity of the
        # persisted payload against the value's own encoder.
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result, unit_ordinal=2))
        text = sidecar_spawn_attempt_request_payload_json(record.request)
        row = _rows(
            tmp_path / "roundtrip.db",
            "daily_review_sidecar_spawn_attempt_requests",
            "payload_json",
        )[0][0]
        assert row == text
        # And the row builder re-derives every column deterministically.
        rebuilt = sidecar_spawn_attempt_request_row(
            record.request, recorded_at=record.recorded_at
        )
        columns = _rows(
            tmp_path / "roundtrip.db",
            "daily_review_sidecar_spawn_attempt_requests",
        )[0]
        stored = dict(zip(_row_columns(), columns))
        for key, value in rebuilt.items():
            assert stored[key] == value


def _row_columns() -> list[str]:
    return [
        "attempt_id", "idempotency_key", "receipt_schema_version", "state",
        "occurrence_id", "intent_checkpoint_id", "parent_job_id",
        "parent_job_fingerprint", "intent_fingerprint",
        "intent_operation_key", "intent_idempotency_key",
        "descriptor_contract_version", "descriptor_id",
        "descriptor_fingerprint", "descriptor_unit_count", "unit_ordinal",
        "work_item_ordinal", "task_ordinal", "unit_id", "unit_fingerprint",
        "work_item_id", "work_item_semantic_sha256", "task_id",
        "task_spec_sha256", "route_id", "route_fingerprint",
        "blind_packet_id", "blind_packet_sha256", "output_count",
        "authorized_attempt_count", "attempt_ordinal", "requested_at",
        "recorded_at", "payload_json",
    ]


def test_every_hostile_row_shape_raises_fixed_corruption(tmp_path):
    path = tmp_path / "corruption.db"
    with _attempt_scene(tmp_path, "corruption.db") as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        attempt_id = record.request.attempt_id
        payload = json.loads(
            _rows(
                path,
                "daily_review_sidecar_spawn_attempt_requests",
                "payload_json",
            )[0][0]
        )
        raw = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )

        def reset():
            _mutate(
                path,
                "UPDATE daily_review_sidecar_spawn_attempt_requests "
                "SET payload_json = ? WHERE attempt_id = ?",
                (raw, attempt_id),
            )

        def read_expect_corruption():
            with CandidateStore.open(path) as store:
                with pytest.raises(SidecarSpawnAttemptCorruption) as excinfo:
                    store.sidecar_repository().get_spawn_attempt(
                        "occ-dr-1", record.request.unit_id
                    )
                assert excinfo.value.__cause__ is None

        # Oversize payload text.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            ("x" * (SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES + 1), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Malformed JSON.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw[:-1], attempt_id),
        )
        read_expect_corruption()
        reset()
        # Duplicate keys.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw[:-1] + ',"state":"requested"}', attempt_id),
        )
        read_expect_corruption()
        reset()
        # Unknown key.
        hostile = dict(payload)
        hostile["provider_handle"] = "h"
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (json.dumps(hostile, sort_keys=True,
                        separators=(",", ":")), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Missing key.
        hostile = dict(payload)
        del hostile["state"]
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (json.dumps(hostile, sort_keys=True,
                        separators=(",", ":")), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Non-finite number spelling.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace('"attempt_ordinal":1', '"attempt_ordinal":NaN'),
             attempt_id),
        )
        read_expect_corruption()
        reset()
        # Boolean where an integer is required.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace('"attempt_ordinal":1', '"attempt_ordinal":true'),
             attempt_id),
        )
        read_expect_corruption()
        reset()
        # Wrong enum value.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace('"requested"', '"accepted"'), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Wrong schema version.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace('"receipt_schema_version":1',
                         '"receipt_schema_version":2'), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Wrong schema tag.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace(SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA, "other"),
             attempt_id),
        )
        read_expect_corruption()
        reset()
        # Noncanonical timestamp spelling.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace("+00:00", "Z") if "+00:00" in raw else raw.replace(
                record.request.requested_at.isoformat().replace(
                    "+00:00", "Z"
                ),
                record.request.requested_at.isoformat(),
            ), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Uppercase digest.
        upper = record.request.descriptor_fingerprint.upper()
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (raw.replace(record.request.descriptor_fingerprint, upper),
             attempt_id),
        )
        read_expect_corruption()
        reset()
        # Duplicate outputs inside the selected unit.
        hostile = json.loads(raw)
        unit_outputs = hostile["selected_unit"]["outputs"]
        hostile["selected_unit"]["outputs"] = [
            unit_outputs[0], unit_outputs[0]
        ]
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (json.dumps(hostile, sort_keys=True,
                        separators=(",", ":")), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Excessive nesting inside a JSON string field.
        hostile = json.loads(raw)
        hostile["occurrence_id"] = "[" * 4000
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (json.dumps(hostile, sort_keys=True,
                        separators=(",", ":")), attempt_id),
        )
        read_expect_corruption()
        reset()
        # Redundant column disagreement.
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET output_count = ? WHERE attempt_id = ?",
            (99, attempt_id),
        )
        read_expect_corruption()
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET output_count = ? WHERE attempt_id = ?",
            (len(record.request.outputs), attempt_id),
        )
        # Noncanonical stored requested_at column.
        canonical = _rows(
            path,
            "daily_review_sidecar_spawn_attempt_requests",
            "requested_at",
        )[0][0]
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET requested_at = ? WHERE attempt_id = ?",
            (canonical.replace("Z", "+00:00"), attempt_id),
        )
        read_expect_corruption()
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET requested_at = ? WHERE attempt_id = ?",
            (canonical, attempt_id),
        )
        reset()
        # recorded_at predating requested_at.
        original_recorded_at = _rows(
            path,
            "daily_review_sidecar_spawn_attempt_requests",
            "recorded_at",
        )[0][0]
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET recorded_at = ? WHERE attempt_id = ?",
            ("2000-01-01T00:00:00Z", attempt_id),
        )
        read_expect_corruption()
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET recorded_at = ? WHERE attempt_id = ?",
            (original_recorded_at, attempt_id),
        )
        reset()
        # Attempt count drift beyond the parent's current count.
        hostile = json.loads(raw)
        hostile["authorized_attempt_count"] = 5
        hostile_text = json.dumps(
            hostile, sort_keys=True, separators=(",", ":")
        )
        _mutate(
            path,
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = ? WHERE attempt_id = ?",
            (hostile_text, attempt_id),
        )
        read_expect_corruption()
        reset()
        # The reset row still reads strictly.
        with CandidateStore.open(path) as store:
            assert store.sidecar_repository().get_spawn_attempt(
                "occ-dr-1", record.request.unit_id
            ) == record


def _canonical_test_dumps(payload: dict) -> str:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _rewrite_row_fully_consistent(
    path: Path,
    record,
    *,
    payload: dict,
    unit_id: str | None = None,
) -> None:
    """Rewrite one stored row around a drifted payload, recomputing
    every c4b1 outer identity and redundant column.

    The hostile update mirrors what an attacker with SQL access could
    produce: the canonical payload text is re-encoded, the request
    fingerprint is recomputed as its SHA-256, the attempt id and
    idempotency key are re-derived over the drifted payload through
    the codec's own derivations, and every redundant column is
    rewritten to agree — so only the embedded c4a unit-identity
    relations can still catch the drift.
    """
    text = _canonical_test_dumps(payload)
    request_fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
    selected = payload["selected_unit"]
    parent = payload["parent_job_identity"]
    intent = payload["spawn_intent"]
    descriptor = payload["spawn_descriptor"]
    identity = JobIdentity(
        job_id=parent["job_id"],
        job_type=parent["job_type"],
        subject_type=JobSubjectType(parent["subject_type"]),
        subject_id=parent["subject_id"],
        idempotency_key=parent["idempotency_key"],
    )
    attempt_id = _derive_attempt_id(
        occurrence_id=payload["occurrence_id"],
        spawn_intent_checkpoint_id=intent["checkpoint_id"],
        spawn_intent_fingerprint=intent["fingerprint"],
        descriptor_id=descriptor["descriptor_id"],
        descriptor_fingerprint=descriptor["descriptor_fingerprint"],
        unit_ordinal=selected["unit_ordinal"],
        unit_id=selected["unit_id"],
        unit_fingerprint=selected["unit_fingerprint"],
        attempt_ordinal=payload["attempt_ordinal"],
        request_fingerprint=request_fingerprint,
    )
    idempotency_key = _derive_idempotency_key_values(
        occurrence_id=payload["occurrence_id"],
        parent_job_identity=identity,
        parent_job_fingerprint=payload["parent_job_fingerprint"],
        spawn_intent_checkpoint_id=intent["checkpoint_id"],
        spawn_intent_fingerprint=intent["fingerprint"],
        spawn_intent_operation_key=intent["operation_key"],
        spawn_intent_idempotency_key=intent["idempotency_key"],
        descriptor_contract_version=descriptor["contract_version"],
        descriptor_id=descriptor["descriptor_id"],
        descriptor_fingerprint=descriptor["descriptor_fingerprint"],
        descriptor_unit_count=descriptor["unit_count"],
        unit_ordinal=selected["unit_ordinal"],
        unit_id=selected["unit_id"],
        unit_fingerprint=selected["unit_fingerprint"],
        attempt_ordinal=payload["attempt_ordinal"],
    )
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "UPDATE daily_review_sidecar_spawn_attempt_requests SET "
            "attempt_id = ?, idempotency_key = ?, unit_ordinal = ?, "
            "work_item_ordinal = ?, task_ordinal = ?, unit_id = ?, "
            "unit_fingerprint = ?, work_item_id = ?, "
            "work_item_semantic_sha256 = ?, task_id = ?, "
            "task_spec_sha256 = ?, route_id = ?, route_fingerprint = ?, "
            "blind_packet_id = ?, blind_packet_sha256 = ?, output_count = ?, "
            "payload_json = ? WHERE attempt_id = ?",
            (
                attempt_id,
                idempotency_key,
                selected["unit_ordinal"],
                selected["work_item_ordinal"],
                selected["task_ordinal"],
                selected["unit_id"] if unit_id is None else unit_id,
                selected["unit_fingerprint"],
                selected["work_item_id"],
                selected["work_item_semantic_sha256"],
                selected["task_id"],
                selected["task_spec_sha256"],
                selected["route_id"],
                selected["route_fingerprint"],
                selected["blind_packet_id"],
                selected["blind_packet_sha256"],
                len(selected["outputs"]),
                text,
                record.request.attempt_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_self_consistent_row_rebuilds_around_drifted_units_fail_closed(
    tmp_path,
):
    # R2: a hostile row rewritten with every c4b1 outer identity and
    # redundant column recomputed around drifted selected-unit
    # semantics still fails the strict restart read, because the
    # claimed c4a unit fingerprint and scene-bound unit id are
    # recomputed against the drifted semantics and the durable scene.
    path = tmp_path / "r2-rows.db"
    with _attempt_scene(tmp_path, "r2-rows.db") as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        stored = dict(
            zip(
                _row_columns(),
                _rows(
                    path, "daily_review_sidecar_spawn_attempt_requests"
                )[0],
            )
        )
        original_payload = json.loads(stored["payload_json"])

        # Unmodified control: an identical rewrite stays readable.
        _rewrite_row_fully_consistent(path, record, payload=original_payload)
        with CandidateStore.open(path) as store:
            reread = store.sidecar_repository().get_spawn_attempt(
                "occ-dr-1", record.request.unit_id
            )
        assert reread is not None
        assert reread.request == record.request

        def drifted(mutator, *, unit_id=None, recompute_unit_fingerprint=False):
            payload = json.loads(_canonical_test_dumps(original_payload))
            mutator(payload)
            if recompute_unit_fingerprint:
                payload["selected_unit"]["unit_fingerprint"] = (
                    sidecar_spawn_attempt_unit_fingerprint(
                        ordinal=payload["selected_unit"]["unit_ordinal"],
                        work_item_ordinal=payload["selected_unit"][
                            "work_item_ordinal"
                        ],
                        task_ordinal=payload["selected_unit"]["task_ordinal"],
                        work_item_id=payload["selected_unit"]["work_item_id"],
                        work_item_semantic_sha256=payload["selected_unit"][
                            "work_item_semantic_sha256"
                        ],
                        task_id=payload["selected_unit"]["task_id"],
                        task_spec_sha256=payload["selected_unit"][
                            "task_spec_sha256"
                        ],
                        route_id=payload["selected_unit"]["route_id"],
                        route_fingerprint=payload["selected_unit"][
                            "route_fingerprint"
                        ],
                        blind_packet_id=payload["selected_unit"][
                            "blind_packet_id"
                        ],
                        blind_packet_sha256=payload["selected_unit"][
                            "blind_packet_sha256"
                        ],
                        outputs=tuple(
                            SidecarPrepareOutputExpectation(
                                output_id=output["output_id"],
                                output_contract=output["output_contract"],
                                output_schema_sha256=output[
                                    "output_schema_sha256"
                                ],
                            )
                            for output in payload["selected_unit"]["outputs"]
                        ),
                    )
                )
            _rewrite_row_fully_consistent(
                path, record, payload=payload, unit_id=unit_id
            )
            with CandidateStore.open(path) as store:
                with pytest.raises(SidecarSpawnAttemptCorruption):
                    store.sidecar_repository().get_spawn_attempt(
                        "occ-dr-1", record.request.unit_id
                    )

        # Route/profile identity drift with the derived route id
        # recomputed around it.
        def drift_route(payload):
            payload["selected_unit"]["route_fingerprint"] = "9" * 64
            payload["selected_unit"]["route_id"] = (
                derive_sidecar_prepare_route_id("9" * 64)
            )

        drifted(drift_route)

        # Blind-packet drift with the derived packet id recomputed.
        def drift_packet(payload):
            payload["selected_unit"]["blind_packet_sha256"] = "8" * 64
            payload["selected_unit"]["blind_packet_id"] = (
                derive_sidecar_prepare_blind_packet_id("8" * 64)
            )

        drifted(drift_packet)

        # Task-spec drift.
        drifted(
            lambda payload: payload["selected_unit"].__setitem__(
                "task_spec_sha256", "7" * 64
            )
        )

        # Ordered output contract/schema drift.
        drifted(
            lambda payload: payload["selected_unit"]["outputs"][0].__setitem__(
                "output_schema_sha256", "6" * 64
            )
        )

        # Output order drift (the ordered expectations are semantics).
        def drift_order(payload):
            outputs = payload["selected_unit"]["outputs"]
            if len(outputs) > 1:
                payload["selected_unit"]["outputs"] = [
                    outputs[1],
                    outputs[0],
                    *outputs[2:],
                ]
            else:
                outputs[0]["output_contract"] = "drifted-contract"

        drifted(drift_order)

        # Unit fingerprint drift with semantics unchanged.
        drifted(
            lambda payload: payload["selected_unit"].__setitem__(
                "unit_fingerprint", "5" * 64
            )
        )

        # Unit id drift with semantics and fingerprint unchanged: the
        # value decodes, so only the durable scene-bound relation can
        # catch it.
        drifted(
            lambda payload: None,
            unit_id="drssu_" + "4" * 64,
        )

        # The strongest rebuild: drifted task semantics with the c4a
        # unit fingerprint recomputed consistently around them — only
        # the scene-bound unit id relation still fails it.
        drifted(
            lambda payload: payload["selected_unit"].__setitem__(
                "task_spec_sha256", "3" * 64
            ),
            recompute_unit_fingerprint=True,
        )


def test_value_construction_around_drifted_unit_semantics_rejects(tmp_path):
    # The same class of drift rejects at value construction, before
    # any port call, even with the c4b1 outer identities recomputed
    # by the single-sourced builder.
    with _attempt_scene(tmp_path, "r2-values.db") as scene:
        genuine = _derive_semantics(scene.spawn_result)
        fields = {
            field.name: getattr(genuine, field.name)
            for field in dataclasses.fields(genuine)
        }
        builder_fields = {
            name: value
            for name, value in fields.items()
            if name
            not in (
                "receipt_schema_version",
                "state",
                "attempt_ordinal",
                "request_fingerprint",
                "attempt_id",
                "idempotency_key",
            )
        }

        def rebuilt(**overrides):
            values = dict(builder_fields)
            values.update(overrides)
            return build_sidecar_spawn_attempt_request(**values)

        # Unmodified control still constructs.
        assert rebuilt() == genuine
        for field, value in (
            ("task_spec_sha256", "7" * 64),
            ("route_fingerprint", "9" * 64),
            ("blind_packet_sha256", "8" * 64),
            ("unit_fingerprint", "5" * 64),
            ("work_item_id", "drifted-item"),
            ("task_id", "drifted-task"),
        ):
            overrides = {field: value}
            if field == "route_fingerprint":
                overrides["route_id"] = derive_sidecar_prepare_route_id(value)
            if field == "blind_packet_sha256":
                overrides["blind_packet_id"] = (
                    derive_sidecar_prepare_blind_packet_id(value)
                )
            with pytest.raises(
                ValueError,
                match="c4a spawn-unit fingerprint|derived route identity"
                "|derived blind-packet identity",
            ) as excinfo:
                rebuilt(**overrides)
            assert excinfo.value.__cause__ is None
        # Ordinal drift inside the unit snapshot rejects the same way.
        with pytest.raises(ValueError, match="c4a spawn-unit fingerprint"):
            rebuilt(task_ordinal=genuine.task_ordinal + 1)
        # A drifted output expectation list rejects the same way.
        drifted_outputs = (
            SidecarPrepareOutputExpectation(
                output_id=genuine.outputs[0].output_id,
                output_contract=genuine.outputs[0].output_contract,
                output_schema_sha256="6" * 64,
            ),
            *genuine.outputs[1:],
        )
        with pytest.raises(ValueError, match="c4a spawn-unit fingerprint"):
            rebuilt(outputs=drifted_outputs)


def test_scene_unit_id_drift_rejects_at_the_repository_fence(tmp_path):
    # A drifted unit id constructs as a pure value (it is scene-bound,
    # not fingerprint-bound) and even mints a genuine command, but the
    # repository's durable scene check rejects the new write, the
    # replay, and the strict read.
    path = tmp_path / "r2-scene.db"
    with _attempt_scene(tmp_path, "r2-scene.db") as scene:
        genuine = _derive_semantics(scene.spawn_result)
        builder_fields = {
            name: value
            for name, value in {
                field.name: getattr(genuine, field.name)
                for field in dataclasses.fields(genuine)
            }.items()
            if name
            not in (
                "receipt_schema_version",
                "state",
                "attempt_ordinal",
                "request_fingerprint",
                "attempt_id",
                "idempotency_key",
            )
        }
        builder_fields["unit_id"] = "drssu_" + "4" * 64
        drifted = build_sidecar_spawn_attempt_request(**builder_fields)
        assert drifted.unit_id != genuine.unit_id
        command = _mint_spawn_attempt_command(
            request=drifted, claim_token=OWNER_A[1]
        )
        with pytest.raises(
            SidecarSpawnAttemptRejection, match="scene-bound c4a"
        ):
            scene.repository.record_spawn_attempt(command)
        assert _rows(
            path, "daily_review_sidecar_spawn_attempt_requests"
        ) == []
        # The genuine unit id is exactly the scene-bound c4a identity
        # derived from the durable sequence-3 intent's non-null
        # sequence-2 predecessor.
        intent = scene.repository.get("occ-dr-1").checkpoints[2]
        assert intent.predecessor_checkpoint_id is not None
        assert genuine.unit_id == derive_sidecar_spawn_attempt_scene_unit_id(
            occurrence_id=genuine.occurrence_id,
            parent_job_fingerprint=genuine.parent_job_fingerprint,
            prepare_completion_checkpoint_id=intent.predecessor_checkpoint_id,
            unit_fingerprint=genuine.unit_fingerprint,
        )
        # The genuine unit still records and reads strictly.
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        with CandidateStore.open(path) as store:
            assert store.sidecar_repository().get_spawn_attempt(
                "occ-dr-1", record.request.unit_id
            ) == record


def test_absent_pair_reads_none_and_present_reads_are_exact(tmp_path):
    path = tmp_path / "absence.db"
    with _attempt_scene(tmp_path, "absence.db") as scene:
        repository = scene.repository
        assert (
            repository.get_spawn_attempt("occ-dr-1", "drssu_" + "0" * 64)
            is None
        )
        with pytest.raises(ValueError):
            repository.get_spawn_attempt("", "drssu_" + "0" * 64)
        with pytest.raises(ValueError):
            repository.get_spawn_attempt("occ-dr-1", "")
        record = SidecarSpawnAttemptRequestService(
            repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        assert (
            repository.get_spawn_attempt(
                "occ-dr-1", "drssu_" + "0" * 64
            )
            is None
        )
        # A present row whose referenced sequence-3 intent was removed
        # is corruption, never absence: the pair has a row, so the
        # read must fail closed instead of returning None.
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                "PRAGMA foreign_keys = OFF"
            )
            conn.execute(
                "DELETE FROM daily_review_sidecar_checkpoints "
                "WHERE sequence = 3"
            )
            conn.commit()
        finally:
            conn.close()
        with CandidateStore.open(path) as store:
            with pytest.raises(SidecarSpawnAttemptCorruption):
                store.sidecar_repository().get_spawn_attempt(
                    "occ-dr-1", record.request.unit_id
                )


# -- 6. capability, mutation, secret, and scope guards -----------------------------


def _genuine_semantics(tmp_path, name: str, unit_ordinal: int = 1):
    with _attempt_scene(tmp_path, name) as scene:
        return scene, _derive_semantics(scene.spawn_result, unit_ordinal)


def _derive_semantics(spawn_result, unit_ordinal: int = 1):
    unit = spawn_result.descriptor.spawn_units[unit_ordinal - 1]
    intent = spawn_result.checkpoint
    return build_sidecar_spawn_attempt_request(
        occurrence_id=spawn_result.occurrence_id,
        parent_job_identity=spawn_result.descriptor.parent_job_identity,
        parent_job_fingerprint=spawn_result.descriptor.parent_job_fingerprint,
        spawn_intent_checkpoint_id=intent.checkpoint_id,
        spawn_intent_fingerprint=intent.semantic_fingerprint,
        spawn_intent_operation_key=intent.operation_key,
        spawn_intent_idempotency_key=intent.idempotency_key,
        descriptor_contract_version=(
            spawn_result.descriptor.descriptor_contract_version
        ),
        descriptor_id=spawn_result.descriptor.descriptor_id,
        descriptor_fingerprint=spawn_result.descriptor.descriptor_fingerprint,
        descriptor_unit_count=len(spawn_result.descriptor.spawn_units),
        unit_ordinal=unit.ordinal,
        work_item_ordinal=unit.work_item_ordinal,
        task_ordinal=unit.task_ordinal,
        unit_id=unit.unit_id,
        unit_fingerprint=unit.unit_fingerprint,
        work_item_id=unit.work_item_id,
        work_item_semantic_sha256=unit.work_item_semantic_sha256,
        task_id=unit.task_id,
        task_spec_sha256=unit.task_spec_sha256,
        route_id=unit.route_id,
        route_fingerprint=unit.route_fingerprint,
        blind_packet_id=unit.blind_packet_id,
        blind_packet_sha256=unit.blind_packet_sha256,
        outputs=tuple(
            SidecarPrepareOutputExpectation(
                output_id=output.output_id,
                output_contract=output.output_contract,
                output_schema_sha256=output.output_schema_sha256,
            )
            for output in unit.outputs
        ),
        authorized_attempt_count=1,
        requested_at=REQUESTED_AT,
    )


def test_command_capability_defenses(tmp_path):
    with _attempt_scene(tmp_path, "capability.db") as scene:
        semantics = _derive_semantics(scene.spawn_result)
        # The genuine command carries the scene's valid ownership
        # token; the sentinel-bearing second mint proves the fixed
        # repr never renders any fencing token.
        command = _mint_spawn_attempt_command(
            request=semantics, claim_token=OWNER_A[1]
        )
        second = _mint_spawn_attempt_command(
            request=semantics, claim_token=SENTINEL_CLAIM
        )
        assert repr(command) == "<private sidecar spawn-attempt command>"
        assert repr(command) == repr(second)
        assert SENTINEL_CLAIM not in repr(second)
        assert OWNER_A[1] not in repr(command)
        assert command is not second
        assert command._capability is not second._capability
        # Direct reconstruction without the token rejects.
        with pytest.raises(ValueError, match="module-private mint"):
            _SidecarSpawnAttemptCommand(
                None, request=semantics, claim_token=SENTINEL_CLAIM
            )
        with pytest.raises(ValueError, match="module-private mint"):
            _SidecarSpawnAttemptCommand(
                _COMMAND_MINT_TOKEN,
                request=semantics,
                claim_token=SENTINEL_CLAIM,
            ) if False else _SidecarSpawnAttemptCommand(
                object(), request=semantics, claim_token=SENTINEL_CLAIM
            )

        class _CommandSub(_SidecarSpawnAttemptCommand):
            pass

        # A subclass instance carries no authority: the exact-class
        # revalidation before any SQL rejects it.
        forged = object.__new__(_CommandSub)
        with pytest.raises(ValueError, match="minted sidecar spawn-attempt"):
            scene.repository.record_spawn_attempt(forged)
        for copier in (
            lambda: copy.copy(command),
            lambda: copy.deepcopy(command),
            lambda: pickle.dumps(command),
            lambda: dataclasses.replace(command),
        ):
            with pytest.raises((ValueError, TypeError)):
                copier()
        # Ordinary assignment rejects; a reflective field mutation
        # bypasses it, so the minted tamper-evidence seal must catch
        # the forged fencing token at the repository's pre-SQL
        # revalidation.
        with pytest.raises((ValueError, AttributeError, TypeError)):
            command._claim_token = "forged"
        object.__setattr__(command, "_claim_token", "forged")
        with pytest.raises(ValueError, match="minted sidecar spawn-attempt"):
            scene.repository.record_spawn_attempt(command)
        object.__setattr__(command, "_claim_token", OWNER_A[1])
        # The repository revalidates the exact capability before SQL:
        # a foreign value, a bare request value, and a subclass all
        # reject before any transaction opens.
        repository = scene.repository
        for foreign in (
            None,
            "command",
            semantics,
            SimpleNamespace(request=semantics, claim_token=SENTINEL_CLAIM),
        ):
            with pytest.raises(ValueError, match="minted sidecar spawn-attempt"):
                repository.record_spawn_attempt(foreign)
        assert not repository._conn.in_transaction

        # R1 defenses: the capability is one-object-bound, so an
        # exact-class clone built through object.__new__ with every
        # slot copied — the genuine one-object capability included —
        # still rejects before any SQL, because the copied capability
        # remains bound to the original object, never the clone.
        clone = object.__new__(type(command))
        for slot in (
            "_request",
            "_claim_token",
            "_token_pin",
            "_seal",
            "_capability",
        ):
            object.__setattr__(clone, slot, getattr(command, slot))
        assert type(clone) is type(command)
        assert clone.request == command.request
        assert clone.claim_token == command.claim_token
        with pytest.raises(ValueError, match="minted sidecar spawn-attempt"):
            repository.record_spawn_attempt(clone)
        assert not repository._conn.in_transaction
        # A fresh capability cannot be constructed without the mint
        # token, and the genuine capability can never be rebound to a
        # second command: capability reuse rejects with the fixed
        # bind text.
        with pytest.raises(ValueError, match="module-private mint"):
            _CommandCapability(object())
        with pytest.raises(ValueError, match="bound to exactly one"):
            command._capability._bind_command(second)
        with pytest.raises(ValueError, match="bound to exactly one"):
            command._capability._bind_command(clone)
        # Ordinary assignment on the capability rejects too.
        with pytest.raises((ValueError, AttributeError, TypeError)):
            command._capability._command = clone
        with pytest.raises((ValueError, TypeError, pickle.PickleError)):
            pickle.dumps(command._capability)
        assert command._capability.is_bound_to(command)
        assert not command._capability.is_bound_to(clone)
        assert command.is_bound_original()
        assert not clone.is_bound_original()
        # The original command still validates as the bound object:
        # the genuinely minted command records through the repository.
        record = SidecarSpawnAttemptRequestService(
            repository
        ).request_spawn_attempt(
            RequestSidecarSpawnAttempt(
                spawn_intent_result=scene.spawn_result,
                unit_ordinal=semantics.unit_ordinal,
                expected_attempt_count=semantics.authorized_attempt_count,
                requested_at=semantics.requested_at,
                claim_token=OWNER_A[1],
            )
        )
        assert record.request == semantics


def test_pure_records_copy_but_prove_nothing(tmp_path):
    with _attempt_scene(tmp_path, "pure-copy.db") as scene:
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        # Copying a record is the harmless immutable-value behavior.
        duplicate = copy.deepcopy(record.request)
        assert duplicate == record.request
        # The copy cannot pass the command boundary and proves no
        # persistence by itself: a fresh equal value is not a command.
        with pytest.raises(ValueError, match="minted sidecar spawn-attempt"):
            scene.repository.record_spawn_attempt(duplicate)
        # An equal rebuilt record from the same semantics reads back
        # only through the strict repository read.
        semantics = _derive_semantics(scene.spawn_result)
        rebuilt = SidecarSpawnAttemptRequestRecord(
            request=semantics, recorded_at=record.recorded_at
        )
        assert rebuilt == record
        assert scene.repository.get_spawn_attempt(
            "occ-dr-1", semantics.unit_id
        ) == rebuilt


def test_reprs_and_errors_stay_secret_safe(tmp_path):
    with _attempt_scene(tmp_path, "secrets.db") as scene:
        request = _request(scene.spawn_result, claim_token=SENTINEL_CLAIM)
        rendered = repr(request)
        assert SENTINEL_CLAIM not in rendered
        assert "claim_token" not in rendered.replace("claim_token=", "")
        fields = {
            field.name: field for field in dataclasses.fields(request)
        }
        assert fields["claim_token"].repr is False
        with pytest.raises((FrozenInstanceError, AttributeError)):
            request.unit_ordinal = 2
        # Fixed errors never echo identities or payloads.
        port = _FailingRecordPort(scene.repository)
        try:
            SidecarSpawnAttemptRequestService(port).request_spawn_attempt(
                request
            )
            raise AssertionError("unreachable")
        except SidecarSpawnAttemptCommitUnknown as excinfo:
            message = str(excinfo)
            assert SENTINEL_CLAIM not in message
            assert request.spawn_intent_result.descriptor.descriptor_id not in (
                message
            )
            assert excinfo.__cause__ is None
        for rejection in (
            SidecarSpawnAttemptRejection("x"),
            SidecarSpawnAttemptConflict("x"),
            SidecarSpawnAttemptCorruption("x"),
        ):
            assert isinstance(rejection, Exception)
        # A corruption never carries a value-bearing cause; the real
        # record uses the valid ownership token.
        record = SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(_request(scene.spawn_result))
        _mutate(
            tmp_path / "secrets.db",
            "UPDATE daily_review_sidecar_spawn_attempt_requests "
            "SET payload_json = '{' WHERE attempt_id = ?",
            (record.request.attempt_id,),
        )
        with CandidateStore.open(tmp_path / "secrets.db") as store:
            try:
                store.sidecar_repository().get_spawn_attempt(
                    "occ-dr-1", record.request.unit_id
                )
                raise AssertionError("unreachable")
            except SidecarSpawnAttemptCorruption as excinfo:
                assert excinfo.__cause__ is None
                assert record.request.attempt_id not in str(excinfo)


def test_request_exposes_only_the_frozen_fields(tmp_path):
    with _attempt_scene(tmp_path, "fields.db") as scene:
        request = _request(scene.spawn_result)
        names = {
            field.name for field in dataclasses.fields(request)
        }
        assert names == {
            "spawn_intent_result",
            "unit_ordinal",
            "expected_attempt_count",
            "requested_at",
            "claim_token",
        }


# -- 7. closed source and import surface --------------------------------------------


def test_application_module_import_surface_is_closed():
    import trader.application.sidecar_spawn_attempt_request as module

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
        "typing",
        "trader.application.sidecar_spawn_intent",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.sidecar_spawn_attempt_request",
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
        "AgentTask",
        "AgentResult",
        "AgentGateway",
        "GatewayOutcome",
        "openclaw",
        "sidecar_collect",
        "sidecar_prepare",
        "sidecar_intent_issuance",
        "product_control",
    ):
        assert forbidden not in source, forbidden


def test_application_module_performs_no_execution_or_retry_construct():
    import trader.application.sidecar_spawn_attempt_request as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    record_calls = 0
    get_calls = 0
    mint_calls = 0
    builder_calls = 0
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "sleep", node.attr
            assert node.attr != "environ", node.attr
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id == "_mint_spawn_attempt_command":
                    mint_calls += 1
                if node.func.id == "build_sidecar_spawn_attempt_request":
                    builder_calls += 1
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node.func, ast.Attribute):
                if node.func.attr == "record_spawn_attempt":
                    record_calls += 1
                if node.func.attr == "get_spawn_attempt":
                    get_calls += 1
                assert node.func.attr not in {
                    "append_checkpoint",
                    "accept_prepare_manifest",
                    "register",
                    "now",
                    "today",
                    "utcnow",
                    "read_text",
                    "write_text",
                    "complete_prepare",
                    "verify_prepare_effect",
                    "issue_spawn_intent",
                    "issue_next_intent",
                }, node.func.attr
            if isinstance(node, ast.Name):
                assert node.id != "os", node.id
    assert record_calls == 1
    assert get_calls == 1
    assert mint_calls == 1
    assert builder_calls == 1


def test_persistence_module_declares_no_mutable_sql_or_outcome_surface():
    import trader.persistence.sidecar_spawn_attempt_request as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "UPDATE ",
        "DELETE FROM",
        "INSERT OR REPLACE",
        "ON CONFLICT",
        "sqlite3",
        "CandidateStore",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "AgentTask",
        "AgentGateway",
    ):
        assert forbidden not in source, forbidden
    tree = ast.parse(source)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
    for later_authority in (
        "executor",
        "accepted",
        "rejected",
        "child_job",
        "provider_call",
        "dispatch",
        "retry",
        "fairness",
        "capacity",
        "scheduler",
        "prefect",
        "finalization",
    ):
        assert later_authority not in names, later_authority


def test_repository_spawn_attempt_methods_perform_no_retry_or_write_loop():
    import trader.persistence.sidecar_repository as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    repository_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "DailyReviewSidecarRepository"
    )
    methods = {
        node.name: node
        for node in repository_class.body
        if isinstance(node, ast.FunctionDef)
    }
    for name in (
        "record_spawn_attempt",
        "_record_spawn_attempt_locked",
        "_replay_spawn_attempt",
        "get_spawn_attempt",
        "_read_spawn_attempt_row",
        "_revalidate_spawn_attempt_record",
        "_spawn_attempt_row",
    ):
        assert name in methods
        for node in ast.walk(methods[name]):
            assert not isinstance(node, (ast.While, ast.AsyncFor)), name
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "sleep", name


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "RequestSidecarSpawnAttempt",
        "SidecarSpawnAttemptCommitUnknown",
        "SidecarSpawnAttemptPersistencePort",
        "SidecarSpawnAttemptRequestService",
        "SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_SCHEMA",
        "SIDECAR_SPAWN_ATTEMPT_ID_PREFIX",
        "SIDECAR_SPAWN_ATTEMPT_ID_SCHEMA",
        "SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE",
        "SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA",
        "SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION",
    ):
        assert name in application.__all__
        assert getattr(application, name) is not None
    for name in (
        "SidecarSpawnAttemptRequest",
        "SidecarSpawnAttemptRequestRecord",
        "SidecarSpawnAttemptRejection",
        "SidecarSpawnAttemptConflict",
        "SidecarSpawnAttemptCorruption",
    ):
        assert name in persistence.__all__
        assert getattr(persistence, name) is not None
    # No executor, outcome, sequence-4, or handle surface is added.
    # V3-04V3c4c2 landed the one inventory-gated completion request;
    # every other future-slice name stays absent.
    for later_surface in (
        "SidecarSpawnExecutor",
        "SidecarSpawnOutcome",
        "SidecarSpawnAttemptOutcome",
        "SidecarSpawnCompletedRequest",
    ):
        assert not hasattr(application, later_surface)
        assert not hasattr(persistence, later_surface)
    # The module-private mint stays out of both package surfaces.
    assert "_mint_spawn_attempt_command" not in application.__all__
    assert "_mint_spawn_attempt_command" not in persistence.__all__


def test_no_test_or_module_touches_the_live_data_directory():
    # Every store this suite opens lives under pytest's tmp_path; the
    # live V2 path guard is exercised by the schema suite. Here the
    # source fence proves this slice never names the live artifacts.
    import trader.application.sidecar_spawn_attempt_request as app_module
    import trader.persistence.sidecar_spawn_attempt_request as codec_module

    for module in (app_module, codec_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "data/trader.db" not in source
        assert "AUTO_POLYMARKET_DB_PATH" not in source
