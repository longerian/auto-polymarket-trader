"""Hermetic V3-04V3c4a durable sequence-3 SPAWN INTENT tests.

Every test runs against either an explicit isolated temporary V3 store
under ``tmp_path`` (never the live DB) or exact in-memory strict value
scenes, and proves the one-step application issuance service against
the real V3-04V1 repository, the V3-04V3a projector, and genuine
V3-04V3c3c prepare completions minted by the real completion service
over genuine V3-04V3c3b proofs: the full prefix/parent status matrix,
the complete durable completion-binding re-proof, fake and tampered
completion rejection before any port call, reflective nested manifest
mutation defense, the canonical pure descriptor contract (exact
flattening order, one-based gap-free ordinals, deterministic
content-addressed fingerprints/ids, the explicit zero-unit inventory,
adversarial delimiter-like text, and domain separation), the exact
ownership/attempt/lease/deadline fences, deterministic TOCTOU hooks
between the strict read and the one append, genuine two-connection
threaded races, repository exact replay at the chain-ending sequence-3
boundary, advancement and conflict versus replay, commit-uncertainty
resolution, corruption and unavailability fail-closed behavior, the
strict request/result contracts, and the closed source/import surface.
No real provider, network, credential, filesystem-under-test, Agent,
backend, runtime, V2, or production surface is touched.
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

import trader.application.sidecar_prepare_completion as completion_module
import trader.application.sidecar_spawn_intent as spawn_module
from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX,
    SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA,
    SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX,
    SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA,
    SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_UNIT_ID_PREFIX,
    SIDECAR_SPAWN_UNIT_ID_SCHEMA,
    AssembleSidecarPrepareManifestRequest,
    CompleteSidecarPrepareRequest,
    IssueSidecarSpawnIntentRequest,
    PrepareCapturedSource,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareCompletionDisposition,
    SidecarPrepareCompletionResult,
    SidecarPrepareCompletionService,
    SidecarPrepareEffectEvidence,
    SidecarPrepareEffectVerifier,
    SidecarPrepareEffectVerifierIdentity,
    SidecarSpawnIntentCommitUnknown,
    SidecarSpawnIntentDescriptor,
    SidecarSpawnIntentDisposition,
    SidecarSpawnIntentIssuanceService,
    SidecarSpawnIntentResult,
    SidecarSpawnUnitDescriptor,
    VerifySidecarPrepareEffectRequest,
    assemble_sidecar_prepare_manifest,
    produce_daily_review_prepare_facts,
)
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    SidecarPrepareManifestRecord,
    SidecarPrepareOutputExpectation,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_route_id,
    project_daily_review_sidecar_continuation,
    sidecar_prepare_manifest_payload,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    SidecarCheckpointConflict,
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarOccurrenceCorruption,
    SidecarStoreError,
)

NOW = datetime(2026, 10, 5, 10, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
DEADLINE = NOW + timedelta(hours=4)
CLAIMED_AT = NOW + timedelta(minutes=6)
STARTED_AT = NOW + timedelta(minutes=6)
INTENT_AT = CLAIMED_AT
ACCEPTED_AT = NOW + timedelta(minutes=8)
COMPLETED_AT = NOW + timedelta(minutes=9)
MID_LEASE = NOW + timedelta(minutes=30)
LATER_THAN_MID_LEASE = MID_LEASE + timedelta(seconds=1)
MICROSECOND = timedelta(microseconds=1)
SHA_A = "a" * 64
PARENT_FINGERPRINT = "e" * 64
SENTINEL_CLAIM = "s3cr3t-SENTINEL-zzz"
CODE_REVISION = "d" * 40
OWNER_A = ("worker-a", "token-a")
OWNER_B = ("worker-b", "token-b")
ERROR = ErrorClassification(
    error_class=ErrorClass.DETERMINISTIC, error_scope=ErrorScope.OCCURRENCE
)
DEADLINE_ERROR = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)
INTENT_EVIDENCE = (SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_A),)
COMMITTED = SidecarSpawnIntentDisposition.COMMITTED
MISMATCH = SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH
NOT_AT_COMPLETION = SidecarSpawnIntentDisposition.NOT_AT_PREPARE_COMPLETION
SPAWN_CONFLICT = SidecarSpawnIntentDisposition.SPAWN_INTENT_CONFLICT
ALREADY_ADVANCED = SidecarSpawnIntentDisposition.ALREADY_ADVANCED
OWNERSHIP_REQUIRED = SidecarSpawnIntentDisposition.RUNNING_OWNERSHIP_REQUIRED
TERMINAL_PARENT = SidecarSpawnIntentDisposition.TERMINAL_PARENT
FENCE_REJECTED = (
    SidecarSpawnIntentDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
)
STATE_CHANGED = SidecarSpawnIntentDisposition.CURRENT_STATE_CHANGED

CUTOFF = NOW + timedelta(hours=2)
CUTOFF_TEXT = CUTOFF.isoformat()
DEADLINE_TEXT = DEADLINE.isoformat()


# -- shared strict-value scene builders -----------------------------------------


def _sidecar_job(
    *,
    status: JobStatus = JobStatus.RUNNING,
    attempt_count: int = 1,
    claim_token: str | None = SENTINEL_CLAIM,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
) -> DomainJob:
    lease_active = status in (JobStatus.CLAIMED, JobStatus.RUNNING)
    terminal = status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.EXPIRED)
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=occurrence_id,
            idempotency_key=f"idem-{job_id}",
        ),
        status=status,
        scheduled_at=SCHEDULED_AT,
        deadline_at=DEADLINE,
        attempt_count=attempt_count,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW,
        lease_owner="worker-a" if lease_active else None,
        claim_token=claim_token if lease_active else None,
        lease_until=NOW + timedelta(hours=1) if lease_active else None,
        started_at=STARTED_AT if (status is JobStatus.RUNNING or terminal) else None,
        completed_at=COMPLETED_AT if terminal else None,
        output_ref="runs/run-1/out.json" if status is JobStatus.COMPLETED else None,
        output_hash="b" * 64 if status is JobStatus.COMPLETED else None,
        error_classification=(
            ErrorClassification(
                error_class=ErrorClass.INTERNAL_INVARIANT,
                error_scope=ErrorScope.OCCURRENCE,
            )
            if status in (JobStatus.FAILED, JobStatus.EXPIRED)
            else None
        ),
    )


def _evidence_item(
    published_at=(CUTOFF - timedelta(hours=1)).isoformat(), **overrides
) -> dict:
    item = {
        "claim": "fixture claim",
        "source_url": "https://example.test/report",
        "source_name": "Fixture Wire",
        "published_at": published_at,
        "supports": "home",
    }
    item.update(overrides)
    return item


def _ready_research(evidence=None, **overrides) -> dict:
    research = {
        "ranking": "home",
        "confidence": "medium",
        "contrary_case": "fixture contrary case",
        "summary": "fixture summary",
        "evidence": [_evidence_item()] if evidence is None else evidence,
    }
    research.update(overrides)
    return research


def _ready_candidate(
    candidate_id: str = "cand-1",
    ordinal: int = 0,
) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": False,
        "decision_cutoff": CUTOFF_TEXT,
        "deadline": DEADLINE_TEXT,
        "research": _ready_research(),
    }


def _suppressed_candidate(candidate_id: str, ordinal: int = 0) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": True,
        "decision_cutoff": None,
        "deadline": None,
        "research": {},
    }


def _envelope(
    source_id: str,
    candidate,
    *,
    schema: str = DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    occurrence_id: str = "occ-dr-1",
    parent_job_fingerprint: str = PARENT_FINGERPRINT,
    intent_checkpoint_id: str = "drscp_" + "0" * 64,
    intent_fingerprint: str = "c" * 64,
) -> dict:
    return {
        "$schema": schema,
        "source_id": source_id,
        "occurrence_id": occurrence_id,
        "parent_job_fingerprint": parent_job_fingerprint,
        "intent_checkpoint_id": intent_checkpoint_id,
        "intent_fingerprint": intent_fingerprint,
        "candidate": candidate,
    }


def _scene_envelope(occurrence: DailyReviewSidecarOccurrence, source_id, candidate):
    """One envelope whose lineage binds the exact supplied scene."""

    intent = occurrence.checkpoints[0]
    return _envelope(
        source_id,
        candidate,
        occurrence_id=occurrence.occurrence_id,
        parent_job_fingerprint=occurrence.parent_job_fingerprint,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
    )


def _capture_bytes(envelope: dict) -> bytes:
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _captured(source_id: str, envelope: dict) -> PrepareCapturedSource:
    return PrepareCapturedSource(
        source_id=source_id, content_bytes=_capture_bytes(envelope)
    )


def _entry_for(capture: PrepareCapturedSource) -> PrepareSourceInventoryEntry:
    return PrepareSourceInventoryEntry(
        source_id=capture.source_id,
        captured_sha256=hashlib.sha256(capture.content_bytes).hexdigest(),
    )


class FakeProofSource:
    """In-memory double of the narrow read-only c3b proof-source Protocol."""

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


def _mint_completion(occurrence, record, bundle, port):
    """Mint one genuine c3c committed completion through the real service."""

    intent = occurrence.checkpoints[0]
    request = VerifySidecarPrepareEffectRequest(
        proof_contract_version=1,
        verifier_identity=(
            SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
        ),
        verifier_version=1,
        occurrence_id=occurrence.occurrence_id,
        parent_job_identity=occurrence.parent_job.identity,
        parent_job_fingerprint=occurrence.parent_job_fingerprint,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
        phase=SidecarPhase.PREPARE,
        intent_idempotency_key=intent.idempotency_key,
        operation_key=intent.operation_key,
        evidence=intent.evidence,
        expected_manifest_id=record.manifest.manifest_id,
        expected_manifest_fingerprint=record.manifest.manifest_fingerprint,
    )
    proof = SidecarPrepareEffectVerifier(
        FakeProofSource(occurrence, (record,), bundle)
    ).verify_prepare_effect(request)
    result = SidecarPrepareCompletionService(port).complete_prepare(
        CompleteSidecarPrepareRequest(
            proof=proof,
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        )
    )
    assert result.disposition is SidecarPrepareCompletionDisposition.COMMITTED
    return result


# -- isolated store fixtures ------------------------------------------------------


def _open(tmp_path, name: str) -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _scheduled_job(
    *,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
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


def _apply(store: CandidateStore, job_id: str, transition: JobTransition) -> None:
    store.job_repository().apply_transition(job_id, transition)


def _running_owner(
    store: CandidateStore,
    job_id: str = "job-dr-1",
    owner: tuple[str, str] = OWNER_A,
) -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key="claim-1",
            expected_attempt_count=0,
            occurred_at=CLAIMED_AT,
            lease_owner=owner[0],
            claim_token=owner[1],
            lease_until=NOW + timedelta(hours=1),
        ),
    )
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-1",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=owner[1],
        ),
    )


def _reclaim(
    store: CandidateStore,
    owner: tuple[str, str],
    *,
    job_id: str = "job-dr-1",
    start: bool = True,
) -> None:
    _apply(
        store,
        job_id,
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
    if start:
        _apply(
            store,
            job_id,
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-after-reclaim",
                expected_attempt_count=2,
                occurred_at=NOW + timedelta(hours=1),
                claim_token=owner[1],
            ),
        )


def _requeue(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.REQUEUE,
            idempotency_key="requeue-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        ),
    )


def _claim_again(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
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


def _fail(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.FAIL,
            idempotency_key="fail-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
            error_classification=ERROR,
        ),
    )


def _complete(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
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


def _expire(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.EXPIRE,
            idempotency_key="expire-1",
            expected_attempt_count=1,
            occurred_at=DEADLINE,
            error_classification=DEADLINE_ERROR,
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


def _evidence(step: str) -> tuple[SidecarEvidenceRef, ...]:
    return (SidecarEvidenceRef(ref=f"evidence://{step}", sha256=SHA_A),)


def _repo_command(
    phase: SidecarPhase,
    kind: SidecarCheckpointKind,
    *,
    key: str,
    operation: str,
    predecessor: str | None,
    evidence: tuple[SidecarEvidenceRef, ...] | None = None,
    occurred_at: datetime = CLAIMED_AT,
    attempt: int = 1,
    claim_token: str = OWNER_A[1],
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id="occ-dr-1",
        phase=phase,
        kind=kind,
        idempotency_key=key,
        operation_key=operation,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=claim_token,
        predecessor_checkpoint_id=predecessor,
        evidence=_evidence("fx-step") if evidence is None else evidence,
    )


def _append_fixture_chain(
    store: CandidateStore,
    count: int,
    *,
    start: int,
    key_prefix: str = "fx",
) -> None:
    """Append boundaries ``start..count`` through the repository itself."""

    sidecar = store.sidecar_repository()
    predecessor = sidecar.get("occ-dr-1").checkpoints[start - 2].checkpoint_id
    for index in range(start, count + 1):
        phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[index - 1]
        record = sidecar.append_checkpoint(
            _repo_command(
                phase,
                kind,
                key=f"{key_prefix}-k-{index}",
                operation=f"{key_prefix}-op-{phase.value}",
                predecessor=predecessor,
            )
        )
        predecessor = record.checkpoint_id


@contextlib.contextmanager
def _spawn_scene(
    tmp_path,
    name: str,
    *,
    chain: int = 2,
    status: str = "running",
    specs: dict | None = None,
    key_prefix: str = "fx",
):
    """One isolated real-store genuine completion at the sequence-2 prefix.

    Registers the parent, takes running ownership, appends the exact
    sequence-1 PREPARE INTENT through the repository, genuinely
    produces and assembles the manifest over the durable occurrence,
    commits it through the unchanged c2b acceptance transaction, mints
    one genuine c3b proof through the real verifier, and commits the
    exact sequence-2 PREPARE COMPLETED row through the real c3c
    completion service — so the returned completion result is always
    the one genuine one-object-bound authority this slice consumes.
    ``chain > 2`` extends the durable chain past the completion with
    foreign fixture rows; ``status != "running"`` applies the parent
    status fixture after the completion committed.
    """

    store = _open(tmp_path, name)
    try:
        job = _scheduled_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store)
        sidecar = store.sidecar_repository()
        sidecar.append_checkpoint(
            _repo_command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key=f"{key_prefix}-k-1",
                operation=f"{key_prefix}-op-prepare",
                predecessor=None,
                evidence=INTENT_EVIDENCE,
            )
        )
        occurrence = sidecar.get("occ-dr-1")
        if specs is None:
            specs = {"source-0": _ready_candidate()}
        captures = tuple(
            _captured(source_id, _scene_envelope(occurrence, source_id, candidate))
            for source_id, candidate in specs.items()
        )
        inventory = tuple(_entry_for(capture) for capture in captures)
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
        result = assemble_sidecar_prepare_manifest(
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
        record = sidecar.accept_prepare_manifest(result.accept_command)
        bundle = SidecarPrepareEffectEvidence(
            source_inventory=inventory,
            captures=captures,
            code_revision=CODE_REVISION,
        )
        completion = _mint_completion(
            sidecar.get("occ-dr-1"), record, bundle, sidecar
        )
        if chain > 2:
            _append_fixture_chain(store, chain, start=3, key_prefix=key_prefix)
        elif status != "running":
            _STATUS_SETUPS[status](store)
        yield SimpleNamespace(
            store=store,
            repository=sidecar,
            completion=completion,
            record=record,
            bundle=bundle,
            result=result,
        )
    finally:
        store.close()


@contextlib.contextmanager
def _plain_store(
    tmp_path,
    name: str,
    *,
    intent: bool = False,
    status: str = "running",
):
    """One isolated occurrence fixture at an exact shorter prefix.

    The same parent identity as ``_spawn_scene`` so a genuine
    completion minted elsewhere binds this occurrence's parent.
    ``intent=True`` appends the exact deterministic replica of the
    scene's own sequence-1 PREPARE INTENT row (identical command
    semantics derive the identical row), so the prefix-1 store is the
    genuine predecessor prefix rather than a drifted foreign chain.
    """

    store = _open(tmp_path, name)
    try:
        job = _scheduled_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store)
        if intent:
            store.sidecar_repository().append_checkpoint(
                _repo_command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="fx-k-1",
                    operation="fx-op-prepare",
                    predecessor=None,
                    evidence=INTENT_EVIDENCE,
                )
            )
        _STATUS_SETUPS[status](store)
        yield store
    finally:
        store.close()


_UNSET = object()


def _request(
    completion,
    *,
    attempt: int = 1,
    occurred_at: datetime = MID_LEASE,
    owner: tuple[str, str] = OWNER_A,
    claim_token: object = _UNSET,
) -> IssueSidecarSpawnIntentRequest:
    """Build one request; ``claim_token`` overrides ``owner[1]`` verbatim."""

    return IssueSidecarSpawnIntentRequest(
        prepare_completion=completion,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=owner[1] if claim_token is _UNSET else claim_token,
    )


class _HookPort:
    """Test-only port wrapper delegating to the real repository.

    Counts every port call, captures the exact commands submitted to
    the one append operation, and runs one optional deterministic hook
    immediately before the delegated append — the read/append TOCTOU
    seam.
    """

    def __init__(self, repository, before_append=None) -> None:
        self._repository = repository
        self._before_append = before_append
        self.get_calls = 0
        self.append_calls = 0
        self.commands: list[SidecarCheckpointCommand] = []

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        self.get_calls += 1
        return self._repository.get(occurrence_id)

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        if self._before_append is not None:
            self._before_append()
        return self._repository.append_checkpoint(command)


class _UncertainCommitPort(_HookPort):
    """Delegates the append — it commits — then reports an unknown outcome."""

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        self._repository.append_checkpoint(command)
        raise SidecarStoreError("injected unknown commit outcome")


class _FailingAppendPort(_HookPort):
    """Fails the append before any write with an unknown-outcome error."""

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        raise SidecarStoreError("injected pre-commit failure")


class _RejectedAppendPort(_HookPort):
    """Fails the append with a typed proved-no-write rejection."""

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        raise SidecarCheckpointRejection("injected rejection")


class _ScriptedPort:
    """Returns one fixed in-memory occurrence; never appends."""

    def __init__(self, occurrence) -> None:
        self._occurrence = occurrence
        self.get_calls = 0
        self.append_calls = 0

    def get(self, occurrence_id: str):
        self.get_calls += 1
        return self._occurrence

    def append_checkpoint(self, command):
        self.append_calls += 1
        raise AssertionError("no append may be attempted for this state")


def _drifted_occurrence(
    occurrence: DailyReviewSidecarOccurrence,
    *,
    job: DomainJob | None = None,
    parent_fingerprint: str | None = None,
    intent_overrides: dict | None = None,
    completion_overrides: dict | None = None,
) -> DailyReviewSidecarOccurrence:
    """Rebuild one two-row occurrence with drifted durable bindings."""

    occurrence_id = occurrence.occurrence_id
    if job is None:
        job = occurrence.parent_job
    else:
        assert job.identity.subject_id == occurrence_id
    intent, completion_row = occurrence.checkpoints
    intent = dataclasses.replace(
        intent,
        parent_job_id=job.identity.job_id,
        **(intent_overrides or {}),
    )
    completion_row = dataclasses.replace(
        completion_row,
        parent_job_id=job.identity.job_id,
        **(completion_overrides or {}),
    )
    return DailyReviewSidecarOccurrence(
        occurrence_id=occurrence_id,
        occurrence_schema_version=1,
        parent_job=job,
        parent_job_fingerprint=(
            occurrence.parent_job_fingerprint
            if parent_fingerprint is None
            else parent_fingerprint
        ),
        registered_at=occurrence.registered_at,
        checkpoints=(intent, completion_row),
    )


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


def _is_hex_key(value: str, prefix: str) -> bool:
    return (
        type(value) is str
        and value.startswith(prefix)
        and len(value) == len(prefix) + 64
        and all(char in "0123456789abcdef" for char in value[len(prefix) :])
    )


# -- canonical derivation oracles (test mirrors) -----------------------------------


def _canonical(payload) -> str:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _oracle_unit_fingerprint(unit) -> str:
    payload = {
        "$schema": SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
        "ordinal": unit.ordinal,
        "work_item_ordinal": unit.work_item_ordinal,
        "task_ordinal": unit.task_ordinal,
        "work_item_id": unit.work_item_id,
        "work_item_semantic_sha256": unit.work_item_semantic_sha256,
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
    }
    return _sha(_canonical(payload))


def _oracle_descriptor_fingerprint(descriptor) -> str:
    identity = descriptor.parent_job_identity
    payload = {
        "$schema": SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA,
        "descriptor_contract_version": descriptor.descriptor_contract_version,
        "occurrence_id": descriptor.occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": descriptor.parent_job_fingerprint,
        "prepare_completion": {
            "checkpoint_id": descriptor.prepare_completion_checkpoint_id,
            "fingerprint": descriptor.prepare_completion_fingerprint,
            "operation_key": descriptor.prepare_completion_operation_key,
            "idempotency_key": descriptor.prepare_completion_idempotency_key,
        },
        "prepare_proof": {
            "proof_id": descriptor.prepare_proof_id,
            "fingerprint": descriptor.prepare_proof_fingerprint,
        },
        "prepare_manifest": {
            "manifest_id": descriptor.prepare_manifest_id,
            "fingerprint": descriptor.prepare_manifest_fingerprint,
        },
        "prepare_work_plan": {
            "plan_id": descriptor.prepare_work_plan_id,
            "ref": descriptor.prepare_work_plan_ref,
            "sha256": descriptor.prepare_work_plan_sha256,
        },
        "spawn_units": [
            {
                "$schema": SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
                "ordinal": unit.ordinal,
                "work_item_ordinal": unit.work_item_ordinal,
                "task_ordinal": unit.task_ordinal,
                "work_item_id": unit.work_item_id,
                "work_item_semantic_sha256": unit.work_item_semantic_sha256,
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
                "unit_fingerprint": unit.unit_fingerprint,
                "unit_id": unit.unit_id,
            }
            for unit in descriptor.spawn_units
        ],
    }
    return _sha(_canonical(payload))


# -- 1. the one valid descriptor-bound append -------------------------------------


def test_genuine_completion_appends_the_unique_spawn_intent(tmp_path):
    name = "happy.db"
    with _spawn_scene(tmp_path, name) as scene:
        repository = scene.repository
        completion = scene.completion
        port = _HookPort(repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(completion)
        )
        assert result.disposition is COMMITTED
        assert result.occurrence_id == "occ-dr-1"
        assert result.prepare_completion is completion
        assert result.descriptor.occurrence_id == "occ-dr-1"
        assert result.projection.checkpoint_count == 2
        assert result.projection.parent_status is JobStatus.RUNNING
        record = result.checkpoint
        assert record is not None
        assert record.sequence == 3
        assert record.phase is SidecarPhase.SPAWN
        assert record.kind is SidecarCheckpointKind.INTENT
        assert record.occurrence_id == "occ-dr-1"
        assert record.parent_job_id == completion.proof.parent_job_identity.job_id
        assert record.predecessor_checkpoint_id == completion.checkpoint.checkpoint_id
        assert (
            record.predecessor_fingerprint
            == completion.checkpoint.semantic_fingerprint
        )
        assert record.authorized_attempt_count == 1
        assert record.occurred_at == MID_LEASE
        assert record.evidence == (
            SidecarEvidenceRef(
                ref=completion.checkpoint.checkpoint_id,
                sha256=completion.checkpoint.semantic_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=completion.proof.proof_id,
                sha256=completion.proof.proof_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=completion.proof.manifest.manifest_id,
                sha256=completion.proof.manifest.manifest_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=completion.proof.manifest.work_plan.plan_id,
                sha256=completion.proof.manifest.work_plan.sha256,
            ),
            SidecarEvidenceRef(
                ref=result.descriptor.descriptor_id,
                sha256=result.descriptor.descriptor_fingerprint,
            ),
        )
        assert _is_hex_key(
            record.idempotency_key, SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX
        )
        assert _is_hex_key(
            record.operation_key, SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX
        )
        assert port.get_calls == 1
        assert port.append_calls == 1
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 3
        assert rows[-1] == (
            3,
            "spawn",
            "intent",
            record.idempotency_key,
            record.operation_key,
        )
        # The service-minted committed result keeps revalidating as a
        # no-op of its own one-object capability.
        result.__post_init__()
        assert result._mint.is_bound_to(result)

        # The repeated identical call proves the same exact committed
        # record with zero further appends and never duplicates slot 3.
        second_port = _HookPort(repository)
        second = SidecarSpawnIntentIssuanceService(
            second_port
        ).issue_spawn_intent(_request(completion))
        assert second.disposition is COMMITTED
        assert second.checkpoint == record
        assert second.checkpoint.checkpoint_id == record.checkpoint_id
        assert second.projection.checkpoint_count == 3
        assert second_port.get_calls == 1
        assert second_port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 3
        second.__post_init__()


def test_real_repository_satisfies_the_port_surface(tmp_path):
    with _spawn_scene(tmp_path, "protocol.db") as scene:
        repository = scene.repository
        assert callable(repository.get)
        assert callable(repository.append_checkpoint)
        # The concrete strict repository satisfies the narrow Protocol
        # structurally: the service consumes it directly with no
        # adapter, wrapper store, or second ledger.
        assert SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion)).disposition is COMMITTED


def test_service_requires_exact_request_type_and_port_surface(tmp_path):
    with _spawn_scene(tmp_path, "surface.db") as scene:
        with pytest.raises(TypeError):
            SidecarSpawnIntentIssuanceService(object())
        with pytest.raises(TypeError):
            SidecarSpawnIntentIssuanceService(None)
        service = SidecarSpawnIntentIssuanceService(scene.repository)
        with pytest.raises(TypeError):
            service.issue_spawn_intent({"prepare_completion": scene.completion})
        with pytest.raises(TypeError):
            service.issue_spawn_intent(None)

        class _RequestSub(IssueSidecarSpawnIntentRequest):
            pass

        base = _request(scene.completion)
        with pytest.raises(TypeError):
            service.issue_spawn_intent(
                _RequestSub(
                    prepare_completion=base.prepare_completion,
                    expected_attempt_count=base.expected_attempt_count,
                    occurred_at=base.occurred_at,
                    claim_token=base.claim_token,
                )
            )


# -- 2. the pure descriptor contract ------------------------------------------------


def test_descriptor_flattens_the_manifest_in_exact_order(tmp_path):
    specs = {
        "source-0": _ready_candidate("cand-1", ordinal=0),
        "source-1": _ready_candidate("cand-2", ordinal=1),
    }
    with _spawn_scene(tmp_path, "flatten.db", specs=specs) as scene:
        completion = scene.completion
        manifest = completion.proof.manifest
        descriptor = spawn_module._derive_spawn_intent_descriptor(completion)
        assert len(manifest.work_items) == 2
        assert len(descriptor.spawn_units) == 4
        flat_tasks = [
            task
            for item in manifest.work_items
            for task in item.tasks
        ]
        assert len(flat_tasks) == 4
        for index, (unit, item, task) in enumerate(
            zip(
                descriptor.spawn_units,
                [i for i in manifest.work_items for _ in i.tasks],
                flat_tasks,
            )
        ):
            assert unit.ordinal == index + 1
            assert unit.work_item_ordinal == (index // 2) + 1
            assert unit.task_ordinal == (index % 2) + 1
            assert unit.work_item_id == item.work_item_id
            assert unit.work_item_semantic_sha256 == item.semantic_sha256
            assert unit.task_id == task.task_id
            assert unit.task_spec_sha256 == task.task_spec_sha256
            assert unit.route_id == task.route.route_id
            assert unit.route_fingerprint == task.route.route_fingerprint
            assert unit.blind_packet_id == task.blind_packet.blind_packet_id
            assert unit.blind_packet_sha256 == task.blind_packet.sha256
            assert unit.outputs == task.outputs
            assert all(
                type(output) is SidecarPrepareOutputExpectation
                for output in unit.outputs
            )
        # Work-item order then task order; the two work items stay
        # contiguous blocks in manifest order.
        assert [unit.work_item_id for unit in descriptor.spawn_units] == [
            item.work_item_id
            for item in manifest.work_items
            for _ in item.tasks
        ]
        # The derivation is a pure copy: new descriptor values carry
        # copies of the manifest scalars, never caller containers.
        assert descriptor.parent_job_identity == manifest.parent_job_identity
        assert descriptor.prepare_manifest_id == manifest.manifest_id
        assert (
            descriptor.prepare_work_plan_sha256 == manifest.work_plan.sha256
        )
        assert (
            descriptor.prepare_completion_checkpoint_id
            == completion.checkpoint.checkpoint_id
        )


def test_zero_work_item_manifest_yields_the_explicit_empty_descriptor(tmp_path):
    specs = {"source-0": None, "source-1": None}
    with _spawn_scene(tmp_path, "zero-units.db", specs=specs) as scene:
        completion = scene.completion
        manifest = completion.proof.manifest
        assert manifest.work_items == ()
        descriptor = spawn_module._derive_spawn_intent_descriptor(completion)
        assert type(descriptor.spawn_units) is tuple
        assert descriptor.spawn_units == ()
        assert len(descriptor.descriptor_fingerprint) == 64
        assert descriptor.descriptor_id.startswith(
            SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX
        )
        # The explicit zero-unit inventory still issues one durable
        # intent; it claims no completeness, no-op success, or GREEN.
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(completion)
        )
        assert result.disposition is COMMITTED
        assert result.descriptor.spawn_units == ()
        assert result.checkpoint.evidence[-1].ref == (
            result.descriptor.descriptor_id
        )


def test_descriptor_fingerprints_and_ids_are_deterministic(tmp_path):
    with _spawn_scene(tmp_path, "deterministic.db") as scene:
        completion = scene.completion
        first = spawn_module._derive_spawn_intent_descriptor(completion)
        second = spawn_module._derive_spawn_intent_descriptor(completion)
        assert first == second
        assert first is not second
        assert first.descriptor_fingerprint == second.descriptor_fingerprint
        assert first.descriptor_id == second.descriptor_id
        for unit_a, unit_b in zip(first.spawn_units, second.spawn_units):
            assert unit_a.unit_fingerprint == unit_b.unit_fingerprint
            assert unit_a.unit_id == unit_b.unit_id
        # The mirrored test oracle reconstructs every derived identity.
        assert first.descriptor_fingerprint == (
            _oracle_descriptor_fingerprint(first)
        )
        for unit in first.spawn_units:
            assert unit.unit_fingerprint == _oracle_unit_fingerprint(unit)
        assert first.descriptor_id == (
            SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX
            + _sha(
                _canonical(
                    {
                        "$schema": SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA,
                        "occurrence_id": first.occurrence_id,
                        "prepare_completion_checkpoint_id": (
                            first.prepare_completion_checkpoint_id
                        ),
                        "descriptor_fingerprint": first.descriptor_fingerprint,
                    }
                )
            )
        )
        for unit in first.spawn_units:
            assert unit.unit_id == (
                SIDECAR_SPAWN_UNIT_ID_PREFIX
                + _sha(
                    _canonical(
                        {
                            "$schema": SIDECAR_SPAWN_UNIT_ID_SCHEMA,
                            "occurrence_id": first.occurrence_id,
                            "parent_job_fingerprint": first.parent_job_fingerprint,
                            "prepare_completion_checkpoint_id": (
                                first.prepare_completion_checkpoint_id
                            ),
                            "unit_fingerprint": unit.unit_fingerprint,
                        }
                    )
                )
            )


def test_descriptor_identifiers_use_domain_separated_schemas(tmp_path):
    with _spawn_scene(tmp_path, "domains.db") as scene:
        completion = scene.completion
        descriptor = spawn_module._derive_spawn_intent_descriptor(completion)
        minted = spawn_module._mint_spawn_intent(completion, descriptor)
        schemas = {
            SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
            SIDECAR_SPAWN_UNIT_ID_SCHEMA,
            SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA,
            SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA,
            SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA,
            SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA,
            spawn_module._RESULT_SEMANTICS_SCHEMA,
        }
        # Every schema tag of this slice is pairwise distinct and
        # distinct from every predecessor identity schema.
        assert len(schemas) == 7
        predecessors = {
            "v3.daily-review-sidecar.intent.operation.v1",
            "v3.daily-review-sidecar.intent.idempotency.v1",
            "v3.daily-review-sidecar.prepare-completion.idempotency.v1",
            "v3.daily-review-sidecar.prepare-effect-proof.fingerprint.v1",
            "v3.daily-review-sidecar.prepare-effect-proof.identity.v1",
            "v3.daily-review-sidecar.prepare-manifest.semantic.v1",
        }
        assert schemas.isdisjoint(predecessors)
        prefixes = {
            SIDECAR_SPAWN_UNIT_ID_PREFIX,
            SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX,
            SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX,
            SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX,
            "drsiop_",
            "drsiik_",
            "drspcik_",
            "drspepp_",
        }
        assert len(prefixes) == 8
        # The four identities of one scene are four distinct digests.
        unit = descriptor.spawn_units[0]
        digests = {
            unit.unit_fingerprint,
            unit.unit_id[len(SIDECAR_SPAWN_UNIT_ID_PREFIX) :],
            descriptor.descriptor_fingerprint,
            descriptor.descriptor_id[len(SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX) :],
            minted.idempotency_key[
                len(SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX) :
            ],
            minted.operation_key[
                len(SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX) :
            ],
        }
        assert len(digests) == 6


def _adversarial_unit(**overrides):
    """One directly constructed valid unit over delimiter-like text.

    Direct construction stays legal for the pure values; the text is
    adversarial for any delimiter-concatenation or ``repr``-based
    derivation because it embeds quotes, colons, braces, and combining
    characters exactly where naive spellings would alias.
    """

    base = dict(
        ordinal=1,
        work_item_ordinal=1,
        task_ordinal=1,
        work_item_id='wí"{":}',
        work_item_semantic_sha256="1" * 64,
        task_id='task "id:\\x',
        task_spec_sha256="2" * 64,
        route_id=derive_sidecar_prepare_route_id("3" * 64),
        route_fingerprint="3" * 64,
        blind_packet_id=derive_sidecar_prepare_blind_packet_id("4" * 64),
        blind_packet_sha256="4" * 64,
        outputs=(
            SidecarPrepareOutputExpectation(
                output_id='drspot_"{"',
                output_contract="contract‑:verbatim",
                output_schema_sha256="5" * 64,
            ),
        ),
        unit_fingerprint="",
        unit_id="",
    )
    base.update(overrides)
    base["unit_fingerprint"] = _oracle_unit_fingerprint(
        SimpleNamespace(**{key: value for key, value in base.items()})
    )
    base["unit_id"] = SIDECAR_SPAWN_UNIT_ID_PREFIX + _sha(
        _canonical(
            {
                "$schema": SIDECAR_SPAWN_UNIT_ID_SCHEMA,
                "occurrence_id": 'occ"{"́',
                "parent_job_fingerprint": "6" * 64,
                "prepare_completion_checkpoint_id": "drscp_" + "7" * 64,
                "unit_fingerprint": base["unit_fingerprint"],
            }
        )
    )
    return SidecarSpawnUnitDescriptor(**base)


def test_canonical_encoding_survives_delimiter_like_text():
    # Canonical JSON over adversarial delimiter-like text: two units
    # whose field values differ only by a cross-field character move
    # derive distinct fingerprints, and the fixed rejections never
    # render the adversarial text.
    unit_a = _adversarial_unit()
    unit_b = _adversarial_unit(
        work_item_id='wí"{":}x',
        task_id='task "id:\\',
    )
    assert unit_a.unit_fingerprint != unit_b.unit_fingerprint
    # Any single-field mutation of a valid unit breaks the structural
    # content addressing at construction.
    for field, value in (
        ("task_id", "tampered"),
        ("ordinal", 2),
        ("route_fingerprint", "9" * 64),
        ("unit_fingerprint", "8" * 64),
    ):
        with pytest.raises(ValueError) as excinfo:
            dataclasses.replace(unit_a, **{field: value})
        rendered = str(excinfo.value)
        assert 'wí' not in rendered
        assert 'task ' not in rendered
        assert "{:" not in rendered


def _rebuilt_unit(unit, descriptor, **overrides):
    """One internally valid unit with recomputed derived identities.

    Rebuilds the structural content addressing over the overridden
    semantic fields, so the resulting unit constructs cleanly (its own
    fingerprint matches) while carrying the drift the descriptor-level
    matrix must reject — scene-bound unit ids included.
    """

    fields = {
        field.name: getattr(unit, field.name)
        for field in dataclasses.fields(unit)
    }
    fields.update(overrides)
    fields["unit_fingerprint"] = _oracle_unit_fingerprint(
        SimpleNamespace(**fields)
    )
    fields["unit_id"] = SIDECAR_SPAWN_UNIT_ID_PREFIX + _sha(
        _canonical(
            {
                "$schema": SIDECAR_SPAWN_UNIT_ID_SCHEMA,
                "occurrence_id": descriptor.occurrence_id,
                "parent_job_fingerprint": descriptor.parent_job_fingerprint,
                "prepare_completion_checkpoint_id": (
                    descriptor.prepare_completion_checkpoint_id
                ),
                "unit_fingerprint": fields["unit_fingerprint"],
            }
        )
    )
    return SidecarSpawnUnitDescriptor(**fields)


def _rebuilt_descriptor(descriptor, **overrides):
    """One internally rebuilt descriptor with recomputed derived ids.

    Rebuilds the structural content addressing over the overridden
    semantic fields, so the resulting fingerprint and id match the
    tampered payload exactly — only the embedded relation, parent
    contract, or matrix invariant the drift violates can reject.
    """

    fields = {
        field.name: getattr(descriptor, field.name)
        for field in dataclasses.fields(descriptor)
    }
    fields.update(overrides)
    fields["descriptor_fingerprint"] = _oracle_descriptor_fingerprint(
        SimpleNamespace(**fields)
    )
    fields["descriptor_id"] = SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX + _sha(
        _canonical(
            {
                "$schema": SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA,
                "occurrence_id": fields["occurrence_id"],
                "prepare_completion_checkpoint_id": fields[
                    "prepare_completion_checkpoint_id"
                ],
                "descriptor_fingerprint": fields["descriptor_fingerprint"],
            }
        )
    )
    return SidecarSpawnIntentDescriptor(**fields)


def test_rebuilt_values_reject_inconsistent_embedded_identities():
    # Fully self-consistent rebuilds — every fingerprint and id
    # recomputed over the tampered payload — around invalid embedded
    # relations: only the embedded identity derivation checks can
    # reject, with fixed text that never renders the values.
    for kwargs, message in (
        ({"route_id": derive_sidecar_prepare_route_id("9" * 64)},
         "derived route identity"),
        (
            {
                "blind_packet_id": (
                    derive_sidecar_prepare_blind_packet_id("9" * 64)
                )
            },
            "derived blind-packet identity",
        ),
    ):
        with pytest.raises(ValueError, match=message) as excinfo:
            _adversarial_unit(**kwargs)
        assert excinfo.value.__cause__ is None
        rendered = str(excinfo.value)
        assert "drspmr_" not in rendered
        assert "drspmp_" not in rendered


def test_rebuilt_descriptors_reject_parent_and_work_plan_drift(tmp_path):
    with _spawn_scene(tmp_path, "embedded-ids.db") as scene:
        descriptor = spawn_module._derive_spawn_intent_descriptor(
            scene.completion
        )
        identity = descriptor.parent_job_identity
        # Parent-contract drift: exact JobIdentity shape, bounded
        # fields, fingerprint and id recomputed over the drifted
        # payload — only the exact daily_review.sidecar occurrence
        # parent binding rejects.
        for drifted_identity in (
            dataclasses.replace(identity, job_type="weekly_review.other"),
            dataclasses.replace(
                identity, subject_type=JobSubjectType.CANDIDATE
            ),
            dataclasses.replace(identity, subject_id="occ-dr-2"),
        ):
            with pytest.raises(
                ValueError, match="internally consistent"
            ) as excinfo:
                _rebuilt_descriptor(
                    descriptor, parent_job_identity=drifted_identity
                )
            assert excinfo.value.__cause__ is None
        # Work-plan identity drift: a well-formed derived-shaped id
        # that is not the derivation of the digest beside it.
        with pytest.raises(ValueError, match="derived work-plan identity"):
            _rebuilt_descriptor(
                descriptor,
                prepare_work_plan_id="drspmw_" + "9" * 64,
            )


def test_rebuilt_descriptor_rejects_output_contract_schema_conflict(
    tmp_path,
):
    with _spawn_scene(tmp_path, "output-contract.db") as scene:
        descriptor = spawn_module._derive_spawn_intent_descriptor(
            scene.completion
        )
        units = descriptor.spawn_units
        assert len(units) > 1
        first, second = units[0], units[1]
        # One fully rebuilt unit whose output reuses the first unit's
        # output-contract name under a different schema digest: every
        # derived identity of the unit and the descriptor is
        # recomputed self-consistently, so only the predecessor
        # one-contract-one-schema manifest invariant rejects.
        conflicting = _rebuilt_unit(
            second,
            descriptor,
            outputs=(
                SidecarPrepareOutputExpectation(
                    output_id="drspot-conflicting-output",
                    output_contract=first.outputs[0].output_contract,
                    output_schema_sha256="7" * 64,
                ),
            ),
        )
        with pytest.raises(
            ValueError, match="different schema digests"
        ) as excinfo:
            _rebuilt_descriptor(
                descriptor,
                spawn_units=(first, conflicting, *units[2:]),
            )
        assert excinfo.value.__cause__ is None
        # The same rebuilt inventory under two different contract
        # names — the control case — constructs cleanly.
        renamed = _rebuilt_unit(
            second,
            descriptor,
            outputs=(
                SidecarPrepareOutputExpectation(
                    output_id="drspot-renamed-output",
                    output_contract="contract-renamed",
                    output_schema_sha256="7" * 64,
                ),
            ),
        )
        rebuilt = _rebuilt_descriptor(
            descriptor,
            spawn_units=(first, renamed, *units[2:]),
        )
        assert rebuilt != descriptor
        rebuilt.__post_init__()


def test_descriptor_direct_construction_is_legal_but_drift_rejects(tmp_path):
    with _spawn_scene(tmp_path, "pure-values.db") as scene:
        completion = scene.completion
        descriptor = spawn_module._derive_spawn_intent_descriptor(completion)
        # Pure data: shallow copy and deep copy stay legal and equal.
        copied = copy.copy(descriptor)
        assert copied == descriptor
        deep = copy.deepcopy(descriptor)
        assert deep == descriptor
        copied.__post_init__()
        # Any drift — identity, ordering, uniqueness, fingerprint, or
        # derived id — rejects at construction, before any port call.
        units = descriptor.spawn_units
        if units:
            with pytest.raises(ValueError, match="global order"):
                dataclasses.replace(
                    descriptor,
                    spawn_units=(
                        _rebuilt_unit(units[0], descriptor, ordinal=5),
                        *units[1:],
                    ),
                )
            if len(units) > 2:
                with pytest.raises(ValueError, match="manifest order"):
                    dataclasses.replace(
                        descriptor,
                        spawn_units=(
                            units[0],
                            _rebuilt_unit(
                                units[1],
                                descriptor,
                                work_item_ordinal=3,
                                task_ordinal=1,
                            ),
                            *units[2:],
                        ),
                    )
                with pytest.raises(ValueError, match="within each work item"):
                    dataclasses.replace(
                        descriptor,
                        spawn_units=(
                            units[0],
                            _rebuilt_unit(units[1], descriptor, task_ordinal=3),
                            *units[2:],
                        ),
                    )
                with pytest.raises(ValueError, match="unique"):
                    dataclasses.replace(
                        descriptor,
                        spawn_units=(
                            _rebuilt_unit(
                                units[0], descriptor, task_id=units[1].task_id
                            ),
                            *units[1:],
                        ),
                    )
                with pytest.raises(ValueError, match="parent descriptor scene"):
                    dataclasses.replace(
                        descriptor,
                        spawn_units=(
                            dataclasses.replace(
                                units[0],
                                unit_id=(
                                    SIDECAR_SPAWN_UNIT_ID_PREFIX + "9" * 64
                                ),
                            ),
                            *units[1:],
                        ),
                    )
        with pytest.raises(ValueError, match="canonical descriptor"):
            dataclasses.replace(descriptor, descriptor_fingerprint="9" * 64)
        with pytest.raises(ValueError, match="derived"):
            dataclasses.replace(
                descriptor,
                descriptor_id=SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX + "9" * 64,
            )
        with pytest.raises(ValueError, match="contract version"):
            dataclasses.replace(descriptor, descriptor_contract_version=2)
        with pytest.raises(ValueError, match="lowercase SHA-256"):
            dataclasses.replace(descriptor, prepare_proof_fingerprint="z" * 64)
        with pytest.raises(ValueError, match="bounded non-empty text"):
            dataclasses.replace(descriptor, prepare_work_plan_ref="")


# -- 3. fake and tampered completions reject before any port call ------------------


def test_request_rejects_non_completion_values_with_fixed_text(tmp_path):
    with _spawn_scene(tmp_path, "fake-completion.db") as scene:
        completion = scene.completion
        for bad in (
            None,
            True,
            {"occurrence_id": completion.occurrence_id},
            (completion.occurrence_id,),
            "completion",
            0,
            SimpleNamespace(),
            completion.proof,
            completion.checkpoint,
            completion.proof.manifest,
        ):
            with pytest.raises(ValueError, match="must be a"):
                _request(bad)


class _CompletionSub(SidecarPrepareCompletionResult):
    """Subclass completion carrying a genuine service-minted mint."""


def test_zero_write_and_subclass_completions_reject(tmp_path):
    with _spawn_scene(tmp_path, "zero-write.db", status="scheduled") as scene:
        repository = scene.repository
        # A genuine but zero-write completion (the c3c advancement
        # disposition under a different authorized time) carries no
        # committed record and no capability: it can never enter the
        # issuance boundary.
        zero_write = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=scene.completion.proof,
                expected_attempt_count=1,
                occurred_at=LATER_THAN_MID_LEASE,
                claim_token=OWNER_A[1],
            )
        )
        assert (
            zero_write.disposition
            is SidecarPrepareCompletionDisposition.ALREADY_ADVANCED
        )
        assert zero_write.checkpoint is None
        with pytest.raises(ValueError) as excinfo:
            _request(zero_write)
        assert str(excinfo.value) == spawn_module._NOT_GENUINE_COMPLETION_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True

        # An exact-field subclass replaying the genuine mint cannot
        # even construct: the c3c one-object bind claims exactly the
        # one original committed result, so the issuance boundary's
        # exact-class gate can never be reached with a subclass.
        committed = scene.completion
        fields = {
            field.name: getattr(committed, field.name)
            for field in dataclasses.fields(committed)
            if field.name != "_mint"
        }
        with pytest.raises(ValueError, match="bound to exactly one"):
            _CompletionSub(**fields, _mint=committed._mint)
        with pytest.raises(ValueError, match="minted only by"):
            _CompletionSub(**fields)


def test_committed_completion_clone_replace_copy_and_pickle_reject(tmp_path):
    with _spawn_scene(tmp_path, "clone.db") as scene:
        completion = scene.completion
        # An exact-field direct clone replaying the original mint: the
        # c3c one-object bind rejects inside the handoff.
        with pytest.raises(ValueError) as excinfo:
            SidecarPrepareCompletionResult(
                occurrence_id=completion.occurrence_id,
                proof=completion.proof,
                disposition=completion.disposition,
                projection=completion.projection,
                checkpoint=completion.checkpoint,
                _mint=completion._mint,
            )
        assert (
            str(excinfo.value)
            == completion_module._RESULT_CAPABILITY_BIND_TEXT
        )
        with pytest.raises(ValueError, match="bound to exactly one"):
            dataclasses.replace(completion)
        for copier in (copy.copy, copy.deepcopy):
            with pytest.raises(ValueError):
                copier(completion)
        with pytest.raises(ValueError):
            pickle.dumps(completion)


def test_tampered_exact_class_completion_rejects_at_request_and_service(
    tmp_path,
):
    with _spawn_scene(tmp_path, "tampered.db") as scene:
        repository = scene.repository

        # Reflective top-level mutation of the genuine object: the c3c
        # constructor invariants re-run by the handoff reject.
        for attr, value in (
            ("occurrence_id", "occ-dr-2"),
            ("disposition", SidecarPrepareCompletionDisposition.ALREADY_ADVANCED),
        ):
            completion = scene.completion
            original = getattr(completion, attr)
            object.__setattr__(completion, attr, value)
            port = _HookPort(repository)
            with pytest.raises(ValueError) as excinfo:
                _request(completion)
            assert str(excinfo.value) == (
                spawn_module._NOT_GENUINE_COMPLETION_TEXT
            )
            assert port.get_calls == 0
            assert port.append_calls == 0
            object.__setattr__(completion, attr, original)

        # Defense in depth: mutation after a valid request still
        # rejects at service entry, before any port call.
        request = _request(scene.completion)
        object.__setattr__(
            request.prepare_completion, "occurrence_id", "occ-dr-2"
        )
        port = _HookPort(repository)
        with pytest.raises(ValueError):
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(request)
        assert port.get_calls == 0
        assert port.append_calls == 0
        object.__setattr__(
            request.prepare_completion, "occurrence_id", "occ-dr-1"
        )


def test_reflective_nested_manifest_mutation_rejects(tmp_path):
    # The issuance boundary re-proves the exact committed manifest's
    # complete frozen semantics through c3c's own constructor
    # invariants, so a reflectively mutated nested manifest field
    # cannot ride a genuine completion.
    with _spawn_scene(tmp_path, "nested-tamper.db") as scene:
        repository = scene.repository
        manifest = scene.completion.proof.manifest
        work_item = manifest.work_items[0]
        task = work_item.tasks[0]
        tamperings = (
            (manifest.work_plan, "ref", "work-plan://tampered"),
            (work_item, "work_item_id", "drspmw-tampered"),
            (task.route, "route_fingerprint", "9" * 64),
            (task.blind_packet, "sha256", "8" * 64),
            (task.outputs[0], "output_id", "drspot_tampered"),
        )
        for target, field_name, value in tamperings:
            original = getattr(target, field_name)
            assert original != value
            object.__setattr__(target, field_name, value)
            port = _HookPort(repository)
            with pytest.raises(ValueError) as request_exc:
                _request(scene.completion)
            assert str(request_exc.value) == (
                spawn_module._NOT_GENUINE_COMPLETION_TEXT
            )
            assert request_exc.value.__cause__ is None
            with pytest.raises(ValueError):
                SidecarSpawnIntentIssuanceService(
                    _HookPort(repository)
                ).issue_spawn_intent(_request(scene.completion))
            assert port.get_calls == 0
            assert port.append_calls == 0
            object.__setattr__(target, field_name, original)
        # After full restoration the genuine completion issues again.
        result = SidecarSpawnIntentIssuanceService(
            _HookPort(repository)
        ).issue_spawn_intent(_request(scene.completion))
        assert result.disposition is COMMITTED


def test_private_handoff_revalidates_every_genuine_check(tmp_path):
    with _spawn_scene(tmp_path, "handoff.db") as scene:
        assert (
            spawn_module._validate_genuine_prepare_completion(
                scene.completion
            )
            is None
        )
        for bad in (
            None,
            True,
            {"occurrence_id": "x"},
            ("x",),
            SimpleNamespace(),
            scene.completion.proof,
            scene.completion.checkpoint,
        ):
            with pytest.raises(ValueError) as excinfo:
                spawn_module._validate_genuine_prepare_completion(bad)
            assert str(excinfo.value) == (
                spawn_module._NOT_GENUINE_COMPLETION_TEXT
            )
            assert excinfo.value.__cause__ is None


# -- 4. genuine completion versus durable binding drift ------------------------------


def test_durable_binding_drift_reports_completion_mismatch(tmp_path):
    with _spawn_scene(tmp_path, "drift.db") as scene:
        completion = scene.completion
        occurrence = scene.repository.get("occ-dr-1")
        drifted = (
            _drifted_occurrence(occurrence, parent_fingerprint="9" * 64),
            _drifted_occurrence(
                occurrence, job=_sidecar_job(job_id="job-dr-2")
            ),
            _drifted_occurrence(
                occurrence, intent_overrides={"checkpoint_id": "drscp_" + "9" * 64}
            ),
            _drifted_occurrence(
                occurrence, intent_overrides={"semantic_fingerprint": "9" * 64}
            ),
            _drifted_occurrence(
                occurrence, intent_overrides={"idempotency_key": "pi-9"}
            ),
            _drifted_occurrence(
                occurrence, intent_overrides={"operation_key": "op-9"}
            ),
            _drifted_occurrence(
                occurrence, intent_overrides={"evidence": _evidence("drift")}
            ),
            _drifted_occurrence(
                occurrence,
                completion_overrides={"checkpoint_id": "drscp_" + "9" * 64},
            ),
            _drifted_occurrence(
                occurrence,
                completion_overrides={"semantic_fingerprint": "9" * 64},
            ),
            _drifted_occurrence(
                occurrence, completion_overrides={"idempotency_key": "drspcik-x"}
            ),
            _drifted_occurrence(
                occurrence, completion_overrides={"operation_key": "op-9"}
            ),
            _drifted_occurrence(
                occurrence, completion_overrides={"evidence": _evidence("drift")}
            ),
        )
        for drifted_occurrence in drifted:
            port = _ScriptedPort(drifted_occurrence)
            result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(completion)
            )
            assert result.disposition is MISMATCH
            assert result.checkpoint is None
            assert port.get_calls == 1
            assert port.append_calls == 0


def test_foreign_occurrence_id_is_absent_or_mismatched(tmp_path):
    with _spawn_scene(tmp_path, "foreign-occ.db") as scene:
        # The completion names an occurrence this store never
        # registered: absence is the typed rejection, never a state
        # outcome.
        port = _HookPort(scene.repository)
        with pytest.raises(
            SidecarCheckpointRejection, match="not registered"
        ) as excinfo:
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(_in_memory_completion_with_occurrence("occ-missing"))
            )
        assert excinfo.value.__cause__ is None
        assert port.get_calls == 1
        assert port.append_calls == 0


def _in_memory_completion_with_occurrence(occurrence_id: str):
    """One genuine completion whose proof binds another occurrence id.

    Built by deriving a fresh in-memory scene over a drifted
    occurrence id — the c3b verifier mints a genuine proof for that
    scene, and the completion service commits over an in-memory
    append port, producing a genuine one-object completion bound to
    the drifted occurrence.
    """

    cache = _in_memory_completion_with_occurrence.__dict__.setdefault(
        "_cache", {}
    )
    if occurrence_id in cache:
        return cache[occurrence_id]
    job = _sidecar_job(occurrence_id=occurrence_id)
    intent = SidecarCheckpointRecord(
        checkpoint_id="drscp_" + "0" * 64,
        schema_version=1,
        occurrence_id=occurrence_id,
        parent_job_id=job.identity.job_id,
        sequence=1,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="pi-1",
        operation_key="op-prepare",
        semantic_fingerprint="c" * 64,
        authorized_attempt_count=1,
        occurred_at=INTENT_AT,
        recorded_at=INTENT_AT,
        predecessor_checkpoint_id=None,
        predecessor_fingerprint=None,
        evidence=INTENT_EVIDENCE,
    )
    occurrence = DailyReviewSidecarOccurrence(
        occurrence_id=occurrence_id,
        occurrence_schema_version=1,
        parent_job=job,
        parent_job_fingerprint=PARENT_FINGERPRINT,
        registered_at=NOW,
        checkpoints=(intent,),
    )
    candidate = _ready_candidate()
    capture = _captured(
        "source-0",
        _scene_envelope(occurrence, "source-0", candidate),
    )
    inventory = (_entry_for(capture),)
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
            claim_token=SENTINEL_CLAIM,
            code_revision=CODE_REVISION,
        )
    )
    record = SidecarPrepareManifestRecord(
        manifest=assembled.manifest,
        authorized_attempt_count=1,
        accepted_at=ACCEPTED_AT,
        recorded_at=COMPLETED_AT,
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=inventory,
        captures=(capture,),
        code_revision=CODE_REVISION,
    )
    completion = _mint_completion(
        occurrence,
        record,
        bundle,
        _InMemoryCompletionPort(occurrence),
    )
    cache[occurrence_id] = completion
    return completion


class _InMemoryCompletionPort:
    """In-memory get/append double that records the c3c completion row."""

    def __init__(self, occurrence) -> None:
        self._occurrence = occurrence
        self._record = None

    def get(self, occurrence_id: str):
        if self._record is None:
            return self._occurrence
        return dataclasses.replace(
            self._occurrence,
            checkpoints=self._occurrence.checkpoints + (self._record,),
        )

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        record = SidecarCheckpointRecord(
            checkpoint_id="drscp_" + "1" * 64,
            schema_version=1,
            occurrence_id=command.occurrence_id,
            parent_job_id=self._occurrence.parent_job.identity.job_id,
            sequence=2,
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.COMPLETED,
            idempotency_key=command.idempotency_key,
            operation_key=command.operation_key,
            semantic_fingerprint="2" * 64,
            authorized_attempt_count=command.expected_attempt_count,
            occurred_at=command.occurred_at,
            recorded_at=datetime.now(UTC),
            predecessor_checkpoint_id=command.predecessor_checkpoint_id,
            predecessor_fingerprint="c" * 64,
            evidence=command.evidence,
        )
        self._record = record
        return record


# -- 5. prefix and parent-status matrix ----------------------------------------------


def test_shorter_prefixes_report_not_at_prepare_completion(tmp_path):
    with _spawn_scene(tmp_path, "prefix2.db") as scene:
        completion = scene.completion
        for status in _STATUS_SETUPS:
            for with_intent in (False, True):
                name = f"short-{status}-{int(with_intent)}.db"
                with _plain_store(
                    tmp_path, name, intent=with_intent, status=status
                ) as store:
                    port = _HookPort(store.sidecar_repository())
                    result = SidecarSpawnIntentIssuanceService(
                        port
                    ).issue_spawn_intent(_request(completion))
                    assert result.disposition is NOT_AT_COMPLETION, (
                        status,
                        with_intent,
                    )
                    assert result.checkpoint is None
                    assert result.projection.checkpoint_count == (
                        1 if with_intent else 0
                    )
                    assert result.projection.parent_status is JobStatus(status)
                    assert port.get_calls == 1
                    assert port.append_calls == 0
                    assert len(_checkpoint_rows(tmp_path / name)) == (
                        1 if with_intent else 0
                    )


@pytest.mark.parametrize("status", ["scheduled", "claimed"])
def test_prefix2_without_running_ownership_requires_ownership(
    tmp_path, status
):
    name = f"ownership-{status}.db"
    with _spawn_scene(tmp_path, name, status=status) as scene:
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 2
        assert result.projection.parent_status is JobStatus(status)
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 2


@pytest.mark.parametrize("status", ["completed", "failed", "expired"])
def test_prefix2_with_terminal_parent_fails_closed(tmp_path, status):
    name = f"terminal-{status}.db"
    with _spawn_scene(tmp_path, name, status=status) as scene:
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is TERMINAL_PARENT
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 2
        assert result.projection.parent_status is JobStatus(status)
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 2


def test_conflicting_sequence3_reports_spawn_intent_conflict(tmp_path):
    name = "conflict.db"
    with _spawn_scene(tmp_path, name, chain=3) as scene:
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is SPAWN_CONFLICT
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 3
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 3


@pytest.mark.parametrize("chain", [4, 5])
def test_prefix_past_three_reports_already_advanced(tmp_path, chain):
    name = f"advanced-{chain}.db"
    with _spawn_scene(tmp_path, name, chain=chain) as scene:
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is ALREADY_ADVANCED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == chain
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == chain


def test_exact_intent_then_sequence4_is_already_advanced(tmp_path):
    # The service's own exact sequence-3 intent (not a foreign fixture)
    # followed by a sequence-4 row before a new initial invocation:
    # prefix 4 is advancement even though the old slot still holds the
    # exact minted record, and the old slot is never treated as
    # replay.
    name = "exact-then-seq4.db"
    with _spawn_scene(tmp_path, name) as scene:
        repository = scene.repository
        first = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        assert first.disposition is COMMITTED
        intent_key = first.checkpoint.idempotency_key
        head = repository.get("occ-dr-1").checkpoints[-1]
        repository.append_checkpoint(
            _repo_command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.COMPLETED,
                key="fx-k-4",
                operation=first.checkpoint.operation_key,
                predecessor=head.checkpoint_id,
                evidence=_evidence("fx-4"),
            )
        )
        port = _HookPort(repository)
        second = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert second.disposition is ALREADY_ADVANCED
        assert second.checkpoint is None
        assert second.projection.checkpoint_count == 4
        assert port.get_calls == 1
        assert port.append_calls == 0
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 4
        # The exact minted record still stands at slot 3 underneath the
        # advancement — proving it is nevertheless not replay success.
        assert rows[2][3] == intent_key


def test_same_key_different_owner_facts_reports_conflict(tmp_path):
    # An earlier owner committed sequence 3 under the identical
    # deterministic spawn-intent identity but a different authorized
    # occurrence time: a later invocation cannot claim that commit as
    # its own different command semantics.
    name = "earlier-owner.db"
    with _spawn_scene(tmp_path, name) as scene:
        capture = _RejectedAppendPort(scene.repository)
        SidecarSpawnIntentIssuanceService(capture).issue_spawn_intent(
            _request(scene.completion)
        )
        command = capture.commands[0]
        scene.repository.append_checkpoint(
            dataclasses.replace(command, occurred_at=LATER_THAN_MID_LEASE)
        )
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is SPAWN_CONFLICT
        assert result.checkpoint is None
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 3


# -- 6. ownership and time fences ------------------------------------------------------


def test_stale_owner_after_reclaim_reports_fence_without_retry(tmp_path):
    name = "reclaim-fence.db"
    with _spawn_scene(tmp_path, name) as scene:
        _reclaim(scene.store, OWNER_B)
        port = _HookPort(scene.repository)
        service = SidecarSpawnIntentIssuanceService(port)
        stale = service.issue_spawn_intent(
            _request(
                scene.completion,
                occurred_at=NOW + timedelta(hours=1, microseconds=1),
            )
        )
        assert stale.disposition is FENCE_REJECTED
        assert stale.checkpoint is None
        assert stale.projection.checkpoint_count == 2
        assert stale.projection.parent_status is JobStatus.RUNNING
        wrong_token = service.issue_spawn_intent(
            _request(
                scene.completion,
                attempt=2,
                owner=OWNER_A,
                occurred_at=NOW + timedelta(hours=1, microseconds=1),
            )
        )
        assert wrong_token.disposition is FENCE_REJECTED
        assert port.append_calls == 2
        assert port.get_calls == 4
        assert len(_checkpoint_rows(tmp_path / name)) == 2
        # The new authorized owner still issues: the fence is exact,
        # not weakened and not over-broad.
        fresh = service.issue_spawn_intent(
            _request(
                scene.completion,
                attempt=2,
                owner=OWNER_B,
                occurred_at=NOW + timedelta(hours=1, microseconds=1),
            )
        )
        assert fresh.disposition is COMMITTED
        assert fresh.checkpoint.authorized_attempt_count == 2


def test_reclaim_without_start_requires_running_ownership(tmp_path):
    name = "reclaim-claimed.db"
    with _spawn_scene(tmp_path, name) as scene:
        _reclaim(scene.store, OWNER_B, start=False)
        port = _HookPort(scene.repository)
        service = SidecarSpawnIntentIssuanceService(port)
        for attempt, owner in ((1, OWNER_A), (2, OWNER_B)):
            result = service.issue_spawn_intent(
                _request(
                    scene.completion,
                    attempt=attempt,
                    owner=owner,
                    occurred_at=NOW + timedelta(hours=1, microseconds=1),
                )
            )
            assert result.disposition is OWNERSHIP_REQUIRED
            assert result.projection.parent_status is JobStatus.CLAIMED
        assert port.append_calls == 0
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2


@pytest.mark.parametrize(
    "occurred_at",
    [
        SCHEDULED_AT - MICROSECOND,
        NOW + timedelta(hours=1),
        DEADLINE,
        DEADLINE + MICROSECOND,
    ],
)
def test_time_fences_reject_at_and_outside_the_exact_window(
    tmp_path, occurred_at
):
    name = f"fence-{occurred_at.isoformat()}.db".replace(":", "")
    with _spawn_scene(tmp_path, name) as scene:
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion, occurred_at=occurred_at)
        )
        assert result.disposition is FENCE_REJECTED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 2
        assert result.projection.parent_status is JobStatus.RUNNING
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2


# -- 7. TOCTOU hooks between the strict read and the one append ------------------------


def _rival_spawn_command(repo, *, key: str = "rival-spawn-key"):
    head = repo.get("occ-dr-1").checkpoints[-1]
    return _repo_command(
        SidecarPhase.SPAWN,
        SidecarCheckpointKind.INTENT,
        key=key,
        operation="rival-op-spawn",
        predecessor=head.checkpoint_id,
        evidence=_evidence("rival-spawn"),
    )


def test_foreign_intent_between_read_and_append_is_conflict(tmp_path):
    name = "toctou-foreign.db"
    with _spawn_scene(tmp_path, name) as scene:
        rival = _open(tmp_path, name)

        def land_foreign_intent() -> None:
            rival_repo = rival.sidecar_repository()
            rival_repo.append_checkpoint(_rival_spawn_command(rival_repo))

        try:
            port = _HookPort(
                scene.repository, before_append=land_foreign_intent
            )
            result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
            assert result.disposition is SPAWN_CONFLICT
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 3
            assert port.append_calls == 1
            assert port.get_calls == 2
            rows = _checkpoint_rows(tmp_path / name)
            assert len(rows) == 3
            assert rows[-1][3] == "rival-spawn-key"
        finally:
            rival.close()


def test_intent_and_completion_between_read_and_append_changed_state(tmp_path):
    name = "toctou-advance.db"
    with _spawn_scene(tmp_path, name) as scene:
        rival = _open(tmp_path, name)

        def advance_chain() -> None:
            repo = rival.sidecar_repository()
            intent = repo.append_checkpoint(_rival_spawn_command(repo))
            repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.SPAWN,
                    SidecarCheckpointKind.COMPLETED,
                    key="rival-spawn-completed-key",
                    operation=intent.operation_key,
                    predecessor=intent.checkpoint_id,
                    evidence=_evidence("rival-spawn-completed"),
                )
            )

        try:
            port = _HookPort(scene.repository, before_append=advance_chain)
            result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
            assert result.disposition is STATE_CHANGED
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 4
            assert port.append_calls == 1
            assert port.get_calls == 2
            assert len(_checkpoint_rows(tmp_path / name)) == 4
        finally:
            rival.close()


class _EqualRivalThenConflictPort(_HookPort):
    """An equal concurrent intent plus sequence 4 land before the
    service's own append reports a typed proved-no-write conflict."""

    def __init__(self, repository, tmp_path, name: str) -> None:
        super().__init__(repository)
        self._tmp_path = tmp_path
        self._name = name

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        rival = _open(self._tmp_path, self._name)
        try:
            repo = rival.sidecar_repository()
            repo.append_checkpoint(command)
            head = repo.get("occ-dr-1").checkpoints[-1]
            repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.SPAWN,
                    SidecarCheckpointKind.COMPLETED,
                    key="rival-spawn-completed-key",
                    operation=command.operation_key,
                    predecessor=head.checkpoint_id,
                    evidence=_evidence("rival-spawn-completed"),
                )
            )
        finally:
            rival.close()
        raise SidecarCheckpointConflict("injected typed conflict")


def test_equal_concurrent_command_and_sequence4_is_changed_state(tmp_path):
    # An equal concurrent command (the exact minted identity) plus a
    # sequence-4 row land between the strict read and a typed
    # proved-no-write conflict: slot 3 holds this very invocation's
    # exact record, yet the advancement means the outcome can never be
    # committed — it is the changed current state.
    name = "toctou-equal-advance.db"
    with _spawn_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _EqualRivalThenConflictPort(repository, tmp_path, name)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is STATE_CHANGED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 4
        assert port.append_calls == 1
        assert port.get_calls == 2
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 4
        assert rows[2][3] == port.commands[0].idempotency_key
        assert rows[3][1:4] == (
            "spawn",
            "completed",
            "rival-spawn-completed-key",
        )


def test_parent_fails_between_read_and_append_reports_terminal(tmp_path):
    name = "toctou-fail.db"
    with _spawn_scene(tmp_path, name) as scene:
        port = _HookPort(
            scene.repository, before_append=lambda: _fail(scene.store)
        )
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is TERMINAL_PARENT
        assert result.projection.parent_status is JobStatus.FAILED
        assert result.projection.checkpoint_count == 2
        assert result.checkpoint is None
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2


def test_parent_requeued_between_read_and_append_requires_ownership(tmp_path):
    name = "toctou-requeue.db"
    with _spawn_scene(tmp_path, name) as scene:
        port = _HookPort(
            scene.repository, before_append=lambda: _requeue(scene.store)
        )
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.projection.parent_status is JobStatus.SCHEDULED
        assert result.projection.checkpoint_count == 2
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2


# -- 8. unknown commit outcome resolution ---------------------------------------------


def test_unknown_commit_outcome_resolves_to_the_proven_record(tmp_path):
    name = "uncertain-commit.db"
    with _spawn_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _UncertainCommitPort(repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is COMMITTED
        committed = repository.get("occ-dr-1").checkpoints[2]
        assert result.checkpoint == committed
        assert result.projection.checkpoint_count == 2
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 3
        result.__post_init__()


class _RivalRowsOnReadPort(_HookPort):
    """Rival rows land on the service's resolution read.

    ``first`` selects what the rival connection appends before the
    second ``get``: nothing (this invocation's committed intent may
    already stand), or a foreign sequence-3 intent. Either way a
    sequence-4 row then advances the chain head. ``uncertain`` selects
    whether the append delegates (it commits) before reporting the
    unknown outcome or fails before any write.
    """

    def __init__(
        self,
        repository,
        tmp_path,
        name: str,
        *,
        first: str,
        uncertain: bool,
    ) -> None:
        super().__init__(repository)
        self._tmp_path = tmp_path
        self._name = name
        self._first = first
        self._uncertain = uncertain

    def append_checkpoint(self, command: SidecarCheckpointCommand):
        self.append_calls += 1
        self.commands.append(command)
        if self._uncertain:
            self._repository.append_checkpoint(command)
            raise SidecarStoreError("injected unknown commit outcome")
        raise SidecarStoreError("injected pre-commit failure")

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        if self.get_calls == 1:
            rival = _open(self._tmp_path, self._name)
            try:
                repo = rival.sidecar_repository()
                if self._first == "foreign-intent":
                    repo.append_checkpoint(_rival_spawn_command(repo))
                head = repo.get(occurrence_id).checkpoints[-1]
                repo.append_checkpoint(
                    _repo_command(
                        SidecarPhase.SPAWN,
                        SidecarCheckpointKind.COMPLETED,
                        key="rival-spawn-completed-key",
                        operation=head.operation_key,
                        predecessor=head.checkpoint_id,
                        evidence=_evidence("rival-spawn-completed"),
                    )
                )
            finally:
                rival.close()
        self.get_calls += 1
        return self._repository.get(occurrence_id)


def test_uncertain_commit_then_later_sequence4_stays_commit_unknown(tmp_path):
    # A later advancement after an unknown store outcome does not prove
    # this invocation's bounded outcome: success requires the exact
    # chain-ending sequence-3 record.
    name = "uncertain-then-seq4.db"
    with _spawn_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _RivalRowsOnReadPort(
            repository, tmp_path, name, first="none", uncertain=True
        )
        with pytest.raises(SidecarSpawnIntentCommitUnknown) as excinfo:
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert (
            str(excinfo.value)
            == SidecarSpawnIntentCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert excinfo.value.__cause__ is None
        head = repository.get("occ-dr-1").checkpoints[-1]
        assert head.sequence == 4
        assert head.kind is SidecarCheckpointKind.COMPLETED
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 4


def test_foreign_intent_then_sequence4_is_never_guessed_successful(tmp_path):
    name = "uncertain-foreign.db"
    with _spawn_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _RivalRowsOnReadPort(
            repository,
            tmp_path,
            name,
            first="foreign-intent",
            uncertain=False,
        )
        with pytest.raises(SidecarSpawnIntentCommitUnknown):
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert port.append_calls == 1
        assert port.get_calls == 2
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 4
        assert rows[2][3] == "rival-spawn-key"


def test_unknown_outcome_without_commit_is_commit_unknown(tmp_path):
    name = "uncertain-noop.db"
    with _spawn_scene(tmp_path, name) as scene:
        port = _FailingAppendPort(scene.repository)
        with pytest.raises(SidecarSpawnIntentCommitUnknown) as excinfo:
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert excinfo.value.__cause__ is None
        assert (
            str(excinfo.value)
            == SidecarSpawnIntentCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2


def test_uncertain_resolution_read_unavailable_propagates(tmp_path):
    name = "uncertain-unavailable.db"
    with _spawn_scene(tmp_path, name) as scene:
        class _ResolutionUnavailablePort(_FailingAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    raise SidecarStoreError("injected read failure")
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _ResolutionUnavailablePort(scene.repository)
        with pytest.raises(SidecarStoreError):
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1


def test_uncertain_resolution_read_corrupt_propagates(tmp_path):
    name = "uncertain-corrupt.db"
    with _spawn_scene(tmp_path, name) as scene:
        class _ResolutionCorruptPort(_FailingAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    raise SidecarOccurrenceCorruption("injected corruption")
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _ResolutionCorruptPort(scene.repository)
        with pytest.raises(SidecarOccurrenceCorruption):
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1


class _AbsentOnResolutionPort(_FailingAppendPort):
    """The append reports an unknown outcome; the one resolution read
    is successful but returns no occurrence."""

    def get(self, occurrence_id: str):
        if self.get_calls == 1:
            self.get_calls += 1
            return None
        self.get_calls += 1
        return self._repository.get(occurrence_id)


def test_unknown_outcome_with_absent_resolution_read_is_commit_unknown(tmp_path):
    name = "uncertain-absent.db"
    with _spawn_scene(tmp_path, name) as scene:
        port = _AbsentOnResolutionPort(scene.repository)
        with pytest.raises(SidecarSpawnIntentCommitUnknown) as excinfo:
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert (
            str(excinfo.value)
            == SidecarSpawnIntentCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True
        assert not isinstance(excinfo.value, SidecarCheckpointRejection)
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2


def test_proved_no_write_resolution_absence_keeps_the_rejection(tmp_path):
    name = "rejected-absent.db"
    with _spawn_scene(tmp_path, name) as scene:
        class _AbsentOnResolutionAfterRejectionPort(_RejectedAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    self.get_calls += 1
                    return None
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _AbsentOnResolutionAfterRejectionPort(scene.repository)
        with pytest.raises(
            SidecarCheckpointRejection, match="not registered"
        ) as excinfo:
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 1
        assert port.get_calls == 2


# -- 9. genuine two-connection races ---------------------------------------------------


def _race(tmp_path, name, requests):
    barrier = threading.Barrier(len(requests))
    outcomes: dict[int, object] = {}
    errors: dict[int, BaseException] = {}

    def run(index: int, request: IssueSidecarSpawnIntentRequest) -> None:
        store = _open(tmp_path, name)
        try:
            repository = store.sidecar_repository()

            def wait_then_append() -> None:
                barrier.wait(timeout=30)

            port = _HookPort(repository, before_append=wait_then_append)
            outcomes[index] = SidecarSpawnIntentIssuanceService(
                port
            ).issue_spawn_intent(request)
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


def test_equal_intent_race_commits_exactly_one_row(tmp_path):
    name = "race-same.db"
    with _spawn_scene(tmp_path, name) as scene:
        scene.store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [_request(scene.completion), _request(scene.completion)],
        )
    assert errors == {}
    assert len(outcomes) == 2
    committed = [
        result
        for result in outcomes.values()
        if result.disposition is COMMITTED
    ]
    assert len(committed) == 2, [
        getattr(o, "disposition", o) for o in outcomes.values()
    ]
    checkpoint_ids = {result.checkpoint.checkpoint_id for result in committed}
    assert len(checkpoint_ids) == 1
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 3


def test_distinct_time_race_keeps_exactly_one_winner(tmp_path):
    name = "race-distinct.db"
    with _spawn_scene(tmp_path, name) as scene:
        scene.store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [
                _request(scene.completion, occurred_at=MID_LEASE),
                _request(scene.completion, occurred_at=LATER_THAN_MID_LEASE),
            ],
        )
    assert errors == {}
    committed = [
        result
        for result in outcomes.values()
        if result.disposition is COMMITTED
    ]
    assert len(committed) == 1
    losers = [
        result.disposition
        for result in outcomes.values()
        if result is not committed[0]
    ]
    # The loser's same stable identity with different authorization
    # facts can never claim the winner's row: the conflict outcome.
    assert losers in ([SPAWN_CONFLICT], [ALREADY_ADVANCED])
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 3
    assert committed[0].checkpoint.occurred_at in (
        MID_LEASE,
        LATER_THAN_MID_LEASE,
    )


# -- 10. corruption and absence --------------------------------------------------


def test_corrupt_chain_fails_closed_on_read(tmp_path):
    name = "corrupt.db"
    with _spawn_scene(tmp_path, name) as scene:
        scene.store.close()
        _mutate(
            tmp_path / name,
            "UPDATE daily_review_sidecar_checkpoints SET "
            "semantic_fingerprint = '" + "c" * 64 + "' WHERE sequence = 2",
        )
        clean = _open(tmp_path, name)
        try:
            port = _HookPort(clean.sidecar_repository())
            with pytest.raises(SidecarCheckpointCorruption):
                SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                    _request(scene.completion)
                )
            assert port.append_calls == 0
            assert port.get_calls == 1
        finally:
            clean.close()


def test_corruption_during_append_propagates_without_resolution(tmp_path):
    name = "corrupt-append.db"
    with _spawn_scene(tmp_path, name) as scene:
        path = tmp_path / name

        def corrupt_before_append() -> None:
            _mutate(
                path,
                "UPDATE daily_review_sidecar_occurrences SET "
                "parent_job_fingerprint = '" + "d" * 64 + "'",
            )

        port = _HookPort(
            scene.repository, before_append=corrupt_before_append
        )
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1
        rendered = str(excinfo.value)
        assert "d" * 64 not in rendered
        assert "token-a" not in rendered


def test_initial_read_unavailability_is_never_a_state_outcome(tmp_path):
    name = "unavailable.db"
    with _spawn_scene(tmp_path, name) as scene:
        class _UnavailableReadPort(_HookPort):
            def get(self, occurrence_id: str):
                self.get_calls += 1
                raise SidecarStoreError("injected read failure")

        port = _UnavailableReadPort(scene.repository)
        with pytest.raises(SidecarStoreError):
            SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
                _request(scene.completion)
            )
        assert "token-a" not in repr(port.commands)
        assert port.append_calls == 0
        assert port.get_calls == 1


# -- 11. spawn intent identity derivation ----------------------------------------


def _expected_spawn_key(completion, descriptor, schema, prefix) -> str:
    """Mirror of the service's canonical key derivation (test oracle)."""

    proof = completion.proof
    completion_record = completion.checkpoint
    manifest = proof.manifest
    identity = proof.parent_job_identity
    payload = {
        "$schema": schema,
        "occurrence_id": completion.occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": proof.parent_job_fingerprint,
        "target": {
            "checkpoint_kind": SidecarCheckpointKind.INTENT.value,
            "phase": SidecarPhase.SPAWN.value,
            "sequence": 3,
        },
        "predecessor": {
            "checkpoint_id": completion_record.checkpoint_id,
            "fingerprint": completion_record.semantic_fingerprint,
            "operation_key": completion_record.operation_key,
            "idempotency_key": completion_record.idempotency_key,
        },
        "prepare_proof": {
            "proof_id": proof.proof_id,
            "fingerprint": proof.proof_fingerprint,
        },
        "prepare_manifest": {
            "manifest_id": manifest.manifest_id,
            "fingerprint": manifest.manifest_fingerprint,
        },
        "prepare_work_plan": {
            "plan_id": manifest.work_plan.plan_id,
            "ref": manifest.work_plan.ref,
            "sha256": manifest.work_plan.sha256,
        },
        "spawn_descriptor": {
            "descriptor_contract_version": (
                descriptor.descriptor_contract_version
            ),
            "descriptor_id": descriptor.descriptor_id,
            "descriptor_fingerprint": descriptor.descriptor_fingerprint,
        },
        "descriptor_payload_json": _canonical(
            _oracle_descriptor_payload(descriptor)
        ),
    }
    return prefix + _sha(_canonical(payload))


def _oracle_descriptor_payload(descriptor) -> dict:
    return {
        "$schema": SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA,
        "descriptor_contract_version": descriptor.descriptor_contract_version,
        "occurrence_id": descriptor.occurrence_id,
        "parent_job_identity": {
            "job_id": descriptor.parent_job_identity.job_id,
            "job_type": descriptor.parent_job_identity.job_type,
            "subject_type": (
                descriptor.parent_job_identity.subject_type.value
            ),
            "subject_id": descriptor.parent_job_identity.subject_id,
            "idempotency_key": descriptor.parent_job_identity.idempotency_key,
        },
        "parent_job_fingerprint": descriptor.parent_job_fingerprint,
        "prepare_completion": {
            "checkpoint_id": descriptor.prepare_completion_checkpoint_id,
            "fingerprint": descriptor.prepare_completion_fingerprint,
            "operation_key": descriptor.prepare_completion_operation_key,
            "idempotency_key": descriptor.prepare_completion_idempotency_key,
        },
        "prepare_proof": {
            "proof_id": descriptor.prepare_proof_id,
            "fingerprint": descriptor.prepare_proof_fingerprint,
        },
        "prepare_manifest": {
            "manifest_id": descriptor.prepare_manifest_id,
            "fingerprint": descriptor.prepare_manifest_fingerprint,
        },
        "prepare_work_plan": {
            "plan_id": descriptor.prepare_work_plan_id,
            "ref": descriptor.prepare_work_plan_ref,
            "sha256": descriptor.prepare_work_plan_sha256,
        },
        "spawn_units": [
            {
                "$schema": SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
                "ordinal": unit.ordinal,
                "work_item_ordinal": unit.work_item_ordinal,
                "task_ordinal": unit.task_ordinal,
                "work_item_id": unit.work_item_id,
                "work_item_semantic_sha256": unit.work_item_semantic_sha256,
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
                "unit_fingerprint": unit.unit_fingerprint,
                "unit_id": unit.unit_id,
            }
            for unit in descriptor.spawn_units
        ],
    }


def test_spawn_intent_keys_are_canonical_and_domain_separated(tmp_path):
    with _spawn_scene(tmp_path, "canonical.db") as scene:
        completion = scene.completion
        descriptor = spawn_module._derive_spawn_intent_descriptor(completion)
        minted = spawn_module._mint_spawn_intent(completion, descriptor)
        assert minted.idempotency_key == _expected_spawn_key(
            completion,
            descriptor,
            SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA,
            SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX,
        )
        assert minted.operation_key == _expected_spawn_key(
            completion,
            descriptor,
            SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA,
            SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX,
        )
        assert minted.predecessor_checkpoint_id == completion.checkpoint.checkpoint_id
        # The keys are stable across rotated ownership facts.
        other_attempt = spawn_module._mint_spawn_intent(
            completion, descriptor
        )
        assert other_attempt.idempotency_key == minted.idempotency_key
        assert other_attempt.operation_key == minted.operation_key


def test_spawn_intent_keys_are_deterministic_and_reclaim_stable(tmp_path):
    name = "stable.db"
    with _spawn_scene(tmp_path, name) as scene:
        first_capture = _RejectedAppendPort(scene.repository)
        SidecarSpawnIntentIssuanceService(first_capture).issue_spawn_intent(
            _request(scene.completion, occurred_at=MID_LEASE)
        )
        second_capture = _RejectedAppendPort(scene.repository)
        SidecarSpawnIntentIssuanceService(second_capture).issue_spawn_intent(
            _request(scene.completion, occurred_at=MID_LEASE)
        )
        assert first_capture.commands[0] == second_capture.commands[0]

        _reclaim(scene.store, OWNER_B)
        reclaimed = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(reclaimed).issue_spawn_intent(
            _request(
                scene.completion,
                attempt=2,
                owner=OWNER_B,
                occurred_at=NOW + timedelta(hours=1, microseconds=1),
            )
        )
        assert result.disposition is COMMITTED
        command = reclaimed.commands[0]
        assert (
            command.idempotency_key
            == first_capture.commands[0].idempotency_key
        )
        assert command.operation_key == first_capture.commands[0].operation_key
        assert command.expected_attempt_count == 2
        assert command.claim_token == OWNER_B[1]
        assert result.checkpoint.authorized_attempt_count == 2


def test_spawn_intent_keys_are_distinct_across_scenes(tmp_path):
    keys = {}
    with _spawn_scene(tmp_path, "distinct-a.db") as scene:
        capture = _RejectedAppendPort(scene.repository)
        SidecarSpawnIntentIssuanceService(capture).issue_spawn_intent(
            _request(scene.completion)
        )
        keys[capture.commands[0].idempotency_key] = "scene-1"

    with _spawn_scene(
        tmp_path, "distinct-b.db", key_prefix="alt"
    ) as scene:
        # A different durable completion identity (different fixture
        # intent keys) derives a distinct key even for identical
        # capture scenes.
        capture = _RejectedAppendPort(scene.repository)
        SidecarSpawnIntentIssuanceService(capture).issue_spawn_intent(
            _request(scene.completion)
        )
        keys[capture.commands[0].idempotency_key] = "scene-2"

    with _spawn_scene(
        tmp_path, "distinct-c.db", specs={"source-0": None, "source-1": None}
    ) as scene:
        # A different committed bounded inventory (the explicit
        # zero-unit manifest) derives a distinct key.
        capture = _RejectedAppendPort(scene.repository)
        SidecarSpawnIntentIssuanceService(capture).issue_spawn_intent(
            _request(scene.completion)
        )
        keys[capture.commands[0].idempotency_key] = "zero-units"

    assert len(keys) == 3


def test_no_secret_or_inventory_content_is_ever_rendered(tmp_path):
    secret_token = "secret-token-xyz-9f"
    with _spawn_scene(tmp_path, "secrets.db") as scene:
        _reclaim(scene.store, ("worker-secret", secret_token))
        request = _request(
            scene.completion,
            attempt=2,
            occurred_at=NOW + timedelta(hours=1, microseconds=1),
            claim_token=secret_token,
        )
        assert secret_token not in repr(request)
        port = _HookPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            request
        )
        assert result.disposition is COMMITTED
        for rendered in (
            repr(result),
            str(result),
            repr(port.commands[0]),
            str(port.commands[0]),
            repr(result.descriptor),
        ):
            assert secret_token not in rendered
            assert "fixture claim" not in rendered
            assert "https://example.test" not in rendered
        assert secret_token not in result.checkpoint.idempotency_key
        for failure_text in (
            SidecarSpawnIntentCommitUnknown.COMMIT_UNKNOWN_TEXT,
            spawn_module._ABSENT_OCCURRENCE_TEXT,
            spawn_module._UNPROVEN_RECORD_TEXT,
            spawn_module._NOT_GENUINE_COMPLETION_TEXT,
        ):
            assert secret_token not in failure_text
            assert "fixture claim" not in failure_text
        # The canonical payload carries only identities and digests,
        # never raw capture bytes or free text.
        descriptor = result.descriptor
        assert "fixture claim" not in json.dumps(
            sidecar_prepare_manifest_payload(scene.completion.proof.manifest)
        )
        assert "fixture claim" not in json.dumps(
            _oracle_descriptor_payload(descriptor)
        )


def test_fixed_failure_texts_are_frozen_secret_safe_categories():
    frozen = {
        spawn_module._ABSENT_OCCURRENCE_TEXT,
        spawn_module._UNPROVEN_RECORD_TEXT,
        spawn_module._NOT_GENUINE_COMPLETION_TEXT,
        SidecarSpawnIntentCommitUnknown.COMMIT_UNKNOWN_TEXT,
        spawn_module._RESULT_CAPABILITY_BIND_TEXT,
        spawn_module._RESULT_COPY_FORBIDDEN_TEXT,
        spawn_module._RESULT_NOT_SERIALIZABLE_TEXT,
    }
    assert len(frozen) == 7
    for text in frozen:
        assert text == text.strip()
        assert "{" not in text and "}" not in text
        assert SENTINEL_CLAIM not in text
    # The commit-unknown failures of the spawn and prepare families
    # stay distinct names with distinct fixed texts.
    assert SidecarSpawnIntentCommitUnknown is not (
        completion_module.SidecarPrepareCompletionCommitUnknown
    )
    assert (
        SidecarSpawnIntentCommitUnknown.COMMIT_UNKNOWN_TEXT
        != completion_module.SidecarPrepareCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT
    )


# -- 12. request and result construction matrix -----------------------------------


class _StrSub(str):
    pass


class _IntSub(int):
    pass


class _DateTimeSub(datetime):
    pass


def test_request_contract_is_frozen_bounded_and_secret_safe(tmp_path):
    with _spawn_scene(tmp_path, "request.db") as scene:
        request = _request(scene.completion)
        assert request.prepare_completion is scene.completion
        assert request.expected_attempt_count == 1
        assert request.occurred_at == MID_LEASE
        assert request.claim_token == OWNER_A[1]
        rendered = repr(request)
        assert OWNER_A[1] not in rendered
        assert "prepare_completion=" in rendered
        names = [field.name for field in dataclasses.fields(request)]
        assert names == [
            "prepare_completion",
            "expected_attempt_count",
            "occurred_at",
            "claim_token",
        ]
        claim_field = next(
            field
            for field in dataclasses.fields(request)
            if field.name == "claim_token"
        )
        assert claim_field.repr is False
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            request.expected_attempt_count = 2


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"attempt": True}, "positive integer"),
        ({"attempt": 0}, "positive integer"),
        ({"attempt": -1}, "positive integer"),
        ({"attempt": _IntSub(1)}, "positive integer"),
        ({"attempt": 1.0}, "positive integer"),
        (
            {"occurred_at": datetime(2026, 10, 5, 12, 0)},
            "UTC-aware datetime",
        ),
        (
            {
                "occurred_at": _DateTimeSub(
                    2026, 10, 5, 12, 30, tzinfo=UTC
                )
            },
            "UTC-aware datetime",
        ),
        ({"claim_token": ""}, "bounded non-empty text"),
        ({"claim_token": _StrSub("token-a")}, "bounded non-empty text"),
        ({"claim_token": None}, "bounded non-empty text"),
        ({"claim_token": "x" * 257}, "bounded non-empty text"),
    ],
)
def test_request_rejects_malformed_inputs_with_fixed_text(
    tmp_path, kwargs, message
):
    with _spawn_scene(tmp_path, "request-matrix.db") as scene:
        with pytest.raises(ValueError, match=message) as excinfo:
            _request(scene.completion, **kwargs)
        assert excinfo.value.__cause__ is None


def _projection_for(store, occurrence_id="occ-dr-1"):
    return project_daily_review_sidecar_continuation(
        store.sidecar_repository().get(occurrence_id)
    )


def test_result_direct_construction_committed_matrix(tmp_path):
    with _spawn_scene(tmp_path, "matrix.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        assert eligible.checkpoint_count == 2
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        record = result.checkpoint
        assert result.disposition is COMMITTED

        # The service-minted capability proves the exact semantics and
        # is one-object bound: the original keeps revalidating as a
        # no-op while any reconstruction carrying the copied capability
        # rejects (proved further below).
        result.__post_init__()
        repeated = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        assert repeated.disposition is COMMITTED
        assert repeated.projection.checkpoint_count == 3
        repeated.__post_init__()
        with pytest.raises(ValueError, match="bound to exactly one"):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=result.descriptor,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
                _mint=result._mint,
            )

        # Forgery matrix: every mismatch rejects with fixed text.
        for kwargs, message in (
            (
                {
                    "occurrence_id": "occ-dr-1",
                    "prepare_completion": scene.completion,
                    "descriptor": result.descriptor,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": None,
                },
                "exactly one checkpoint record",
            ),
            (
                {
                    "occurrence_id": "occ-dr-2",
                    "prepare_completion": scene.completion,
                    "descriptor": result.descriptor,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": record,
                },
                "exact occurrence",
            ),
            (
                {
                    "occurrence_id": "occ-dr-1",
                    "prepare_completion": scene.completion,
                    "descriptor": result.descriptor,
                    "disposition": ALREADY_ADVANCED,
                    "projection": repeated.projection,
                    "checkpoint": record,
                },
                "only the committed disposition",
            ),
            (
                {
                    "occurrence_id": "occ-dr-1",
                    "prepare_completion": scene.completion,
                    "descriptor": result.descriptor,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": repository.get("occ-dr-1").checkpoints[1],
                },
                "exact sequence-3",
            ),
            (
                {
                    "occurrence_id": _StrSub("occ-dr-1"),
                    "prepare_completion": scene.completion,
                    "descriptor": result.descriptor,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": record,
                },
                "bounded non-empty text",
            ),
        ):
            with pytest.raises(ValueError, match=message):
                SidecarSpawnIntentResult(**kwargs)

        # A later durable prefix is advancement and never accompanies
        # committed: after a sequence-4 append, even the original
        # result's own capability cannot carry the advanced cell.
        head = repository.get("occ-dr-1").checkpoints[-1]
        repository.append_checkpoint(
            _repo_command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.COMPLETED,
                key="fx-k-4",
                operation=record.operation_key,
                predecessor=head.checkpoint_id,
                evidence=_evidence("fx-4"),
            )
        )
        advanced = _projection_for(scene.store)
        assert advanced.checkpoint_count == 4
        with pytest.raises(
            ValueError, match="never accompanies committed"
        ):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=result.descriptor,
                disposition=COMMITTED,
                projection=advanced,
                checkpoint=record,
                _mint=result._mint,
            )


def test_committed_result_rejects_same_shape_identity_replacement(tmp_path):
    # The record value class does not re-derive the persistence
    # fingerprint/id, so a well-shaped replaced identity still
    # constructs as a record — only the service-minted result
    # capability proves the exact minted intent identity.
    with _spawn_scene(tmp_path, "forge-key.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        record = result.checkpoint
        tampered_identities = (
            dataclasses.replace(
                record, idempotency_key="drssik_" + "9" * 64
            ),
            dataclasses.replace(record, semantic_fingerprint="9" * 64),
            dataclasses.replace(record, checkpoint_id="drscp_" + "9" * 64),
            dataclasses.replace(record, operation_key="drssop_" + "9" * 64),
            dataclasses.replace(record, authorized_attempt_count=2),
            dataclasses.replace(record, occurred_at=LATER_THAN_MID_LEASE),
            dataclasses.replace(
                record,
                evidence=(
                    SidecarEvidenceRef(ref="drssik_" + "9" * 64, sha256="9" * 64),
                ),
            ),
            dataclasses.replace(record, evidence=record.evidence[:4]),
            dataclasses.replace(record, evidence=tuple(reversed(record.evidence))),
        )
        with pytest.raises(ValueError, match="evidence refs must not repeat"):
            dataclasses.replace(
                record, evidence=record.evidence + record.evidence[:1]
            )
        for tampered in tampered_identities:
            with pytest.raises(ValueError):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=tampered,
                )
            with pytest.raises(ValueError):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=tampered,
                    _mint=result._mint,
                )


def test_committed_result_rejects_foreign_descriptor_and_completion(tmp_path):
    with _spawn_scene(tmp_path, "forge-descriptor.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        record = result.checkpoint
        # A foreign genuine completion cannot ride this result: its
        # canonical descriptor derivation differs, so the equality
        # gate rejects before any mint check.
        with _spawn_scene(
            tmp_path, "forge-descriptor-b.db", key_prefix="alt"
        ) as other:
            with pytest.raises(ValueError, match="canonical derivation"):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=other.completion,
                    descriptor=result.descriptor,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=record,
                    _mint=result._mint,
                )
            # The symmetric swap — this scene's completion with the
            # other scene's validly constructed descriptor — rejects
            # identically, and the drifted pure-data descriptor cannot
            # even construct.
            other_descriptor = spawn_module._derive_spawn_intent_descriptor(
                other.completion
            )
            with pytest.raises(ValueError, match="canonical derivation"):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=other_descriptor,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=record,
                    _mint=result._mint,
                )
        with pytest.raises(ValueError, match="canonical descriptor"):
            dataclasses.replace(
                result.descriptor, descriptor_fingerprint="9" * 64
            )


class _DuckResultMint:
    """Duck-typed result capability carrying the same method names."""

    def proves(self, result_fingerprint: str) -> bool:
        return True

    def is_bound_to(self, result: object) -> bool:
        return True

    def _bind_result(self, result) -> None:
        return None


class _ResultMintSub(spawn_module._ResultMint):
    """Subclass capability: rejected by the exact-type check."""


def test_committed_result_capability_rejects_copy_subclass_and_duck(tmp_path):
    with _spawn_scene(tmp_path, "forge-capability.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        record = result.checkpoint
        assert result._mint.is_bound_to(result)
        assert not result._mint.is_bound_to(object())
        assert not result._mint.is_bound_to(SimpleNamespace())
        for bad_mint in (
            None,
            object(),
            _DuckResultMint(),
            "capability",
            {"result_fingerprint": "x"},
        ):
            with pytest.raises(
                ValueError, match="minted only by the issuance service"
            ):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=record,
                    _mint=bad_mint,
                )
        sub = _ResultMintSub(
            spawn_module._RESULT_MINT_TOKEN,
            result_fingerprint=spawn_module._result_fingerprint(
                occurrence_id="occ-dr-1",
                completion=scene.completion,
                descriptor=result.descriptor,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
            ),
        )
        with pytest.raises(
            ValueError, match="minted only by the issuance service"
        ):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=result.descriptor,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
                _mint=sub,
            )
        # A genuine capability of one committed result cannot mint a
        # different committed result: another store's exact intent
        # carries a distinct record identity, so neither capability
        # pairing can carry it.
        with _spawn_scene(
            tmp_path, "forge-capability-b.db", key_prefix="alt"
        ) as second:
            second_result = SidecarSpawnIntentIssuanceService(
                second.repository
            ).issue_spawn_intent(_request(second.completion))
            assert second_result.disposition is COMMITTED
            assert second_result.checkpoint != record
            for mint in (result._mint, second_result._mint):
                with pytest.raises(ValueError):
                    SidecarSpawnIntentResult(
                        occurrence_id="occ-dr-1",
                        prepare_completion=scene.completion,
                        descriptor=result.descriptor,
                        disposition=COMMITTED,
                        projection=eligible,
                        checkpoint=second_result.checkpoint,
                        _mint=mint,
                    )


def test_committed_result_rejects_clone_replace_and_copies(tmp_path):
    # The one-object capability bind plus the immediate copy and
    # serialization boundaries: only the service-created original
    # validates, and no second committed result can ever exist as an
    # object — not via construction, replace, shallow copy, deep copy,
    # or pickle/reduce-style reconstruction.
    with _spawn_scene(tmp_path, "forge-clone.db") as scene:
        result = SidecarSpawnIntentIssuanceService(
            scene.repository
        ).issue_spawn_intent(_request(scene.completion))
        assert result.disposition is COMMITTED

        # An exact-field direct clone replaying the original capability.
        with pytest.raises(ValueError) as excinfo:
            SidecarSpawnIntentResult(
                occurrence_id=result.occurrence_id,
                prepare_completion=result.prepare_completion,
                descriptor=result.descriptor,
                disposition=result.disposition,
                projection=result.projection,
                checkpoint=result.checkpoint,
                _mint=result._mint,
            )
        assert str(excinfo.value) == (
            spawn_module._RESULT_CAPABILITY_BIND_TEXT
        )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True

        # dataclasses.replace re-runs construction with the copied
        # capability and rejects identically.
        with pytest.raises(ValueError, match="bound to exactly one"):
            dataclasses.replace(result)

        for copier in (copy.copy, copy.deepcopy):
            with pytest.raises(ValueError) as copy_exc:
                copier(result)
            assert str(copy_exc.value) == (
                spawn_module._RESULT_COPY_FORBIDDEN_TEXT
            )
            assert copy_exc.value.__cause__ is None
            assert copy_exc.value.__suppress_context__ is True

        for reducer in (
            pickle.dumps,
            lambda value: pickle.dumps(value, protocol=2),
            lambda value: value.__reduce__(),
        ):
            with pytest.raises(ValueError) as reduce_exc:
                reducer(result)
            assert str(reduce_exc.value) == (
                spawn_module._RESULT_NOT_SERIALIZABLE_TEXT
            )

        # The capability itself refuses copying just the same.
        for copier in (copy.copy, copy.deepcopy):
            with pytest.raises(ValueError, match="not serializable"):
                copier(result._mint)

        # Harmless zero-write results stay freely copyable: they carry
        # no checkpoint, capability, or authority.
        eligible = _projection_for(scene.store)
        zero_write = SidecarSpawnIntentResult(
            occurrence_id="occ-dr-1",
            prepare_completion=scene.completion,
            descriptor=result.descriptor,
            disposition=MISMATCH,
            projection=eligible,
            checkpoint=None,
        )
        for copier in (copy.copy, copy.deepcopy):
            copied = copier(zero_write)
            assert copied is not zero_write
            assert copied == zero_write
            assert copied._mint is None
            copied.__post_init__()

        # The one original keeps validating after every attack.
        result.__post_init__()
        assert result._mint.is_bound_to(result)


def test_result_zero_write_disposition_matrix(tmp_path):
    with _spawn_scene(tmp_path, "matrix-zero.db", status="scheduled") as scene:
        scheduled = _projection_for(scene.store)
        assert scheduled.parent_status is JobStatus.SCHEDULED
        assert SidecarSpawnIntentResult(
            occurrence_id="occ-dr-1",
            prepare_completion=scene.completion,
            descriptor=spawn_module._derive_spawn_intent_descriptor(
                scene.completion
            ),
            disposition=OWNERSHIP_REQUIRED,
            projection=scheduled,
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="terminal parent"):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=spawn_module._derive_spawn_intent_descriptor(
                    scene.completion
                ),
                disposition=TERMINAL_PARENT,
                projection=scheduled,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="before the sequence-2"):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=spawn_module._derive_spawn_intent_descriptor(
                    scene.completion
                ),
                disposition=NOT_AT_COMPLETION,
                projection=scheduled,
                checkpoint=None,
            )
        # A mismatch carries any truthful current cell.
        assert SidecarSpawnIntentResult(
            occurrence_id="occ-dr-1",
            prepare_completion=scene.completion,
            descriptor=spawn_module._derive_spawn_intent_descriptor(
                scene.completion
            ),
            disposition=MISMATCH,
            projection=scheduled,
            checkpoint=None,
        )

    with _spawn_scene(tmp_path, "matrix-fence.db") as scene:
        fence = _projection_for(scene.store)
        assert fence.parent_status is JobStatus.RUNNING
        port = _RejectedAppendPort(scene.repository)
        result = SidecarSpawnIntentIssuanceService(port).issue_spawn_intent(
            _request(scene.completion)
        )
        assert result.disposition is FENCE_REJECTED
        assert result.projection == fence
        assert SidecarSpawnIntentResult(
            occurrence_id="occ-dr-1",
            prepare_completion=scene.completion,
            descriptor=result.descriptor,
            disposition=FENCE_REJECTED,
            projection=fence,
            checkpoint=None,
        )
        for disposition in (
            NOT_AT_COMPLETION,
            ALREADY_ADVANCED,
            SPAWN_CONFLICT,
            STATE_CHANGED,
            TERMINAL_PARENT,
        ):
            with pytest.raises(ValueError):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=disposition,
                    projection=fence,
                    checkpoint=None,
                )

    with _spawn_scene(tmp_path, "matrix-conflict.db", chain=3) as scene:
        conflict = _projection_for(scene.store)
        assert conflict.checkpoint_count == 3
        for disposition in (SPAWN_CONFLICT, STATE_CHANGED):
            assert SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=spawn_module._derive_spawn_intent_descriptor(
                    scene.completion
                ),
                disposition=disposition,
                projection=conflict,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="before the sequence-2"):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=spawn_module._derive_spawn_intent_descriptor(
                    scene.completion
                ),
                disposition=NOT_AT_COMPLETION,
                projection=conflict,
                checkpoint=None,
            )

    with _spawn_scene(tmp_path, "matrix-advanced.db", chain=4) as scene:
        advanced = _projection_for(scene.store)
        assert advanced.checkpoint_count == 4
        for disposition in (ALREADY_ADVANCED, STATE_CHANGED):
            assert SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=spawn_module._derive_spawn_intent_descriptor(
                    scene.completion
                ),
                disposition=disposition,
                projection=advanced,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="sequence-3"):
            SidecarSpawnIntentResult(
                occurrence_id="occ-dr-1",
                prepare_completion=scene.completion,
                descriptor=spawn_module._derive_spawn_intent_descriptor(
                    scene.completion
                ),
                disposition=SPAWN_CONFLICT,
                projection=advanced,
                checkpoint=None,
            )


def test_result_rejects_foreign_records_and_values(tmp_path):
    with _spawn_scene(tmp_path, "foreign.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(_request(scene.completion))
        names = [field.name for field in dataclasses.fields(result)]
        assert names == [
            "occurrence_id",
            "prepare_completion",
            "descriptor",
            "disposition",
            "projection",
            "checkpoint",
            "_mint",
        ]
        mint_field = next(
            field
            for field in dataclasses.fields(result)
            if field.name == "_mint"
        )
        assert mint_field.repr is False
        assert mint_field.compare is False
        representation = repr(result)
        assert representation.startswith("SidecarSpawnIntentResult(")
        assert "_mint" not in representation
        assert "ResultMint" not in representation
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            result.occurrence_id = "occ-dr-2"
        # A foreign intent record from another durable completion
        # cannot ride a committed result.
        with _spawn_scene(
            tmp_path, "foreign-b.db", key_prefix="alt"
        ) as other:
            other_result = SidecarSpawnIntentIssuanceService(
                other.repository
            ).issue_spawn_intent(_request(other.completion))
            assert other_result.checkpoint.occurrence_id == "occ-dr-1"
            with pytest.raises(ValueError, match="sequence-2 predecessor"):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=other_result.checkpoint,
                )
        for malformed in (_StrSub("occ-dr-1"), "", "   ", "x" * 257, 123):
            with pytest.raises(ValueError, match="bounded non-empty text"):
                SidecarSpawnIntentResult(
                    occurrence_id=malformed,
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=MISMATCH,
                    projection=eligible,
                    checkpoint=None,
                )
        for bad_disposition in ("committed", None, True):
            with pytest.raises(ValueError, match="member"):
                SidecarSpawnIntentResult(
                    occurrence_id="occ-dr-1",
                    prepare_completion=scene.completion,
                    descriptor=result.descriptor,
                    disposition=bad_disposition,
                    projection=eligible,
                    checkpoint=None,
                )


# -- 13. closed source and import surface ----------------------------------------------


def test_module_import_surface_is_closed():
    source_path = Path(spawn_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    allowed = {
        "__future__",
        "hashlib",
        "json",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "trader.application.sidecar_prepare_completion",
        "trader.jobs",
        "trader.jobs.daily_review_sidecar",
        "trader.persistence.errors",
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
        "GatewayOutcome",
        "AgentResult",
        "ArtifactRef",
        "SidecarPrepareEffectVerifier",
        "verify_prepare_effect",
        "accept_prepare_manifest",
        "produce_daily_review_prepare_facts",
        "assemble_sidecar_prepare_manifest",
        "sidecar_collect",
        "SidecarPrepareCommitUnknown",
        "sidecar_prepare_persistence",
        "sidecar_prepare_assembler",
        "sidecar_prepare_fact_producer",
        "sidecar_intent_issuance",
        "get_prepare_manifest",
        "complete_prepare",
        "issue_next_intent",
        "SidecarPrepareCompletionService",
    ):
        assert forbidden not in source, forbidden


def test_module_performs_no_completion_or_retry_construct():
    tree = ast.parse(
        Path(spawn_module.__file__).read_text(encoding="utf-8")
    )
    append_calls = 0
    get_calls = 0
    command_constructions = 0
    descriptor_constructions = 0
    unit_constructions = 0
    handoff_calls = 0
    result_capability_constructions = 0
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "FINALIZE", node.attr
            assert node.attr != "COLLECT", node.attr
            assert node.attr != "register"
            assert node.attr != "sleep"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id == "SidecarCheckpointCommand":
                    command_constructions += 1
                if node.func.id == "SidecarSpawnIntentDescriptor":
                    descriptor_constructions += 1
                if node.func.id == "SidecarSpawnUnitDescriptor":
                    unit_constructions += 1
                if node.func.id == "_validate_genuine_prepare_completion":
                    handoff_calls += 1
                if node.func.id == "_ResultMint":
                    result_capability_constructions += 1
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node.func, ast.Attribute):
                if node.func.attr == "append_checkpoint":
                    append_calls += 1
                if node.func.attr == "get":
                    get_calls += 1
                assert node.func.attr not in {
                    "accept_prepare_manifest",
                    "register",
                    "now",
                    "today",
                    "utcnow",
                    "read_text",
                    "write_text",
                    "complete_prepare",
                    "verify_prepare_effect",
                    "issue_next_intent",
                }, node.func.attr
            if isinstance(node, ast.Attribute):
                assert node.attr != "environ", node.attr
            if isinstance(node, ast.Name):
                assert node.id != "os", node.id
    assert append_calls == 1
    assert get_calls == 2
    assert command_constructions == 1
    assert descriptor_constructions == 1
    assert unit_constructions == 1
    assert handoff_calls >= 3
    # The committed-result capability is minted at exactly one site.
    assert result_capability_constructions == 1


def test_module_names_no_execution_or_production_authority():
    tree = ast.parse(Path(spawn_module.__file__).read_text(encoding="utf-8"))
    identifiers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            identifiers.add(node.name)
    for later_authority in (
        "finalize",
        "finalization",
        "collect",
        "fairness",
        "capacity",
        "delivery",
        "product_control",
        "strategy",
        "risk",
        "approval",
        "trading",
        "scheduler",
        "network",
        "provider",
        "backend",
        "filesystem",
        "prefect",
        "subprocess",
        "DomainJob",
        "child_job",
    ):
        assert later_authority not in identifiers, later_authority


def test_request_exposes_no_policy_or_capability_fields():
    names = {
        field.name
        for field in dataclasses.fields(IssueSidecarSpawnIntentRequest)
    }
    assert names == {
        "prepare_completion",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
    }


def test_public_exports_are_available_from_trader_application():
    import trader.application as package

    for name in (
        "SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION",
        "SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA",
        "SIDECAR_SPAWN_UNIT_ID_PREFIX",
        "SIDECAR_SPAWN_UNIT_ID_SCHEMA",
        "SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA",
        "SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX",
        "SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA",
        "SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA",
        "SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX",
        "SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA",
        "IssueSidecarSpawnIntentRequest",
        "SidecarSpawnIntentCommitUnknown",
        "SidecarSpawnIntentDescriptor",
        "SidecarSpawnIntentDisposition",
        "SidecarSpawnIntentIssuancePort",
        "SidecarSpawnIntentIssuanceService",
        "SidecarSpawnIntentResult",
        "SidecarSpawnUnitDescriptor",
    ):
        assert name in package.__all__
        assert getattr(package, name) is not None
    assert getattr(package, "IssueSidecarSpawnIntentRequest") is (
        getattr(spawn_module, "IssueSidecarSpawnIntentRequest")
    )
    # The genuine-completion handoff stays module-private: no public
    # completion constructor or validator is added to the package
    # surface.
    assert "_validate_genuine_prepare_completion" not in package.__all__
    assert not hasattr(package, "_validate_genuine_prepare_completion")
    # No execution, sequence-4, or executor surface is added.
    # V3-04V3c4c2 landed the one inventory-gated completion request;
    # every other future-slice name stays absent.
    for later_surface in (
        "SidecarSpawnCompletedRequest",
        "SidecarSpawnExecutor",
        "SidecarSpawnExecutionService",
        "SidecarSpawnResult",
    ):
        assert not hasattr(package, later_surface)
