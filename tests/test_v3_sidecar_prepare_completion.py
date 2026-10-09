"""Hermetic V3-04V3c3c proof-gated PREPARE completion tests.

Every test runs against either an explicit isolated temporary V3 store
under ``tmp_path`` (never the live DB) or exact in-memory strict value
scenes, and proves the one-step application completion service against
the real V3-04V1 repository, the V3-04V3a projector, and genuine
V3-04V3c3b prepare effect proofs minted by the real verifier: the full
prefix/parent status matrix, the complete durable proof-binding
re-proof, fake and tampered proof rejection before any port call,
reflective nested manifest mutation defense, the exact ownership/
attempt/lease/deadline fences, deterministic TOCTOU hooks between the
strict read and the one append, genuine two-connection threaded
races, repository exact replay at prefix 2, advancement versus replay
(prefix 3+ and conflicting sequence-2 rows are never replay success),
commit-uncertainty resolution that proves success only for the exact
chain-ending sequence-2 record, corruption and unavailability
fail-closed behavior, the domain-separated deterministic three-entry
proof/manifest/work-plan completion identity, the strict request/
result contracts, and the closed source/import surface. No real
provider, network, credential, filesystem-under-test, Agent, backend,
runtime, V2, or production surface is touched.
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
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.application.sidecar_prepare_completion as completion_module
import trader.application.sidecar_prepare_effect_proof as proof_module
from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
    AssembleSidecarPrepareManifestRequest,
    CompleteSidecarPrepareRequest,
    PrepareCapturedSource,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareCompletionCommitUnknown,
    SidecarPrepareCompletionDisposition,
    SidecarPrepareCompletionResult,
    SidecarPrepareCompletionService,
    SidecarPrepareEffectEvidence,
    SidecarPrepareEffectProof,
    SidecarPrepareEffectProofRejection,
    SidecarPrepareEffectVerifier,
    SidecarPrepareEffectVerifierIdentity,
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
RECORDED_AT = NOW + timedelta(minutes=9)
CUTOFF = NOW + timedelta(hours=2)
LEASE_UNTIL = NOW + timedelta(hours=1)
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
DRIFTED_EVIDENCE = (
    SidecarEvidenceRef(ref="evidence://prepare-2", sha256="6" * 64),
)
COMMITTED = SidecarPrepareCompletionDisposition.COMMITTED
MISMATCH = SidecarPrepareCompletionDisposition.PROOF_OR_STATE_MISMATCH
NOT_AT_PREPARE = SidecarPrepareCompletionDisposition.NOT_AT_PREPARE_INTENT
ALREADY_ADVANCED = SidecarPrepareCompletionDisposition.ALREADY_ADVANCED
OWNERSHIP_REQUIRED = (
    SidecarPrepareCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED
)
TERMINAL_PARENT = SidecarPrepareCompletionDisposition.TERMINAL_PARENT
FENCE_REJECTED = (
    SidecarPrepareCompletionDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
)
STATE_CHANGED = SidecarPrepareCompletionDisposition.CURRENT_STATE_CHANGED

CUTOFF_TEXT = CUTOFF.isoformat()
DEADLINE_TEXT = DEADLINE.isoformat()
PRE_CUTOFF_TEXT = (CUTOFF - timedelta(hours=1)).isoformat()


# -- in-memory strict-value scene builders -----------------------------------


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
        lease_until=LEASE_UNTIL if lease_active else None,
        started_at=STARTED_AT if (status is JobStatus.RUNNING or terminal) else None,
        completed_at=NOW + timedelta(minutes=10) if terminal else None,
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


def _intent_record(
    *,
    occurred_at: datetime = INTENT_AT,
    occurrence_id: str = "occ-dr-1",
    job_id: str = "job-dr-1",
    checkpoint_id: str = "drscp_" + "0" * 64,
    semantic_fingerprint: str = "c" * 64,
    evidence: tuple[SidecarEvidenceRef, ...] = INTENT_EVIDENCE,
) -> SidecarCheckpointRecord:
    return SidecarCheckpointRecord(
        checkpoint_id=checkpoint_id,
        schema_version=1,
        occurrence_id=occurrence_id,
        parent_job_id=job_id,
        sequence=1,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="pi-1",
        operation_key="op-prepare",
        semantic_fingerprint=semantic_fingerprint,
        authorized_attempt_count=1,
        occurred_at=occurred_at,
        recorded_at=occurred_at,
        predecessor_checkpoint_id=None,
        predecessor_fingerprint=None,
        evidence=evidence,
    )


def _evidence_item(published_at=PRE_CUTOFF_TEXT, **overrides) -> dict:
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
    *,
    cutoff_text=CUTOFF_TEXT,
    deadline_text=DEADLINE_TEXT,
    research=None,
) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": False,
        "decision_cutoff": cutoff_text,
        "deadline": deadline_text,
        "research": research if research is not None else _ready_research(),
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


def _verify_request_for(
    occurrence: DailyReviewSidecarOccurrence, record
) -> VerifySidecarPrepareEffectRequest:
    intent = occurrence.checkpoints[0]
    return VerifySidecarPrepareEffectRequest(
        proof_contract_version=SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        verifier_identity=(
            SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
        ),
        verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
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


def _mint_proof(occurrence, record, bundle) -> SidecarPrepareEffectProof:
    return SidecarPrepareEffectVerifier(
        FakeProofSource(occurrence, (record,), bundle)
    ).verify_prepare_effect(_verify_request_for(occurrence, record))


def _assemble_scene(
    occurrence, specs, *, code_revision=CODE_REVISION, claim=SENTINEL_CLAIM
):
    """Genuinely produce, assemble, and freeze one scene over a value."""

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
            assembler_contract_version=DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
            occurrence=occurrence,
            facts=production.fact_set,
            expected_attempt_count=1,
            occurred_at=ACCEPTED_AT,
            claim_token=claim,
            code_revision=code_revision,
        )
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=inventory,
        captures=captures,
        code_revision=code_revision,
    )
    return SimpleNamespace(
        production=production, result=result, bundle=bundle
    )


def _in_memory_scene(
    *,
    specs=None,
    record_recorded_at=RECORDED_AT,
    code_revision=CODE_REVISION,
    **occurrence_kwargs,
):
    """One genuine proof over an in-memory prefix-1 PREPARE INTENT scene."""

    occurrence = _in_memory_occurrence(INTENT_EVIDENCE, **occurrence_kwargs)
    if specs is None:
        specs = {"source-0": _ready_candidate()}
    assembled = _assemble_scene(
        occurrence, specs, code_revision=code_revision, claim=SENTINEL_CLAIM
    )
    record = SidecarPrepareManifestRecord(
        manifest=assembled.result.manifest,
        authorized_attempt_count=1,
        accepted_at=ACCEPTED_AT,
        recorded_at=record_recorded_at,
    )
    proof = _mint_proof(occurrence, record, assembled.bundle)
    return SimpleNamespace(
        occurrence=occurrence,
        assembled=assembled,
        record=record,
        bundle=assembled.bundle,
        proof=proof,
    )


# -- isolated store fixtures ---------------------------------------------------


def _open(tmp_path, name: str) -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _scheduled_job(
    *,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
    max_attempts: int = 3,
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
        max_attempts=max_attempts,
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
            lease_until=LEASE_UNTIL,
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
    suffix: str = "1",
) -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key=f"reclaim-{suffix}",
            expected_attempt_count=int(suffix),
            occurred_at=LEASE_UNTIL,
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
                idempotency_key=f"start-after-{suffix}",
                expected_attempt_count=int(suffix) + 1,
                occurred_at=LEASE_UNTIL,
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
    start: int = 2,
    key_prefix: str = "fx",
) -> None:
    """Append boundaries ``start..count`` through the repository itself.

    Test-only chain fixtures: hand-rolled keys unrelated to the
    service's derivation, exactly like the V3-04V1 repository tests.
    """

    sidecar = store.sidecar_repository()
    predecessor = (
        None
        if start == 1
        else sidecar.get("occ-dr-1").checkpoints[start - 2].checkpoint_id
    )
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
def _prepare_scene(
    tmp_path,
    name: str,
    *,
    chain: int = 1,
    status: str = "running",
    specs: dict | None = None,
    key_prefix: str = "fx",
):
    """One isolated real-store occurrence whose prefix-1 intent is proven.

    Registers the parent, takes running ownership, appends the exact
    sequence-1 PREPARE INTENT through the repository, genuinely
    produces and assembles the manifest over the durable occurrence,
    commits it through the unchanged c2b acceptance transaction, and
    mints one genuine c3b proof through the real verifier before any
    advancement or status fixture is applied, so the returned proof is
    always bound to the exact durable prefix-1 PREPARE INTENT scene.
    ``chain > 1`` extends the durable chain past the proven INTENT
    with foreign fixture rows.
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
            _captured(
                source_id, _scene_envelope(occurrence, source_id, candidate)
            )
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
        proof = _mint_proof(sidecar.get("occ-dr-1"), record, bundle)
        if chain > 1:
            _append_fixture_chain(store, chain, start=2, key_prefix=key_prefix)
        elif status != "running":
            _STATUS_SETUPS[status](store)
        yield SimpleNamespace(
            store=store,
            repository=sidecar,
            proof=proof,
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
    chain: int = 0,
    status: str = "running",
):
    """One isolated occurrence fixture at an exact shorter prefix.

    The same parent identity as ``_prepare_scene`` so a genuine proof
    minted elsewhere binds this occurrence's parent; the checkpoint
    prefix never reaches the sequence-1 boundary here (chain 0), and
    chain >= 1 appends foreign fixture rows instead.
    """

    store = _open(tmp_path, name)
    try:
        job = _scheduled_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store)
        _append_fixture_chain(store, chain, start=1)
        _STATUS_SETUPS[status](store)
        yield store
    finally:
        store.close()


_UNSET = object()


def _request(
    proof,
    *,
    attempt: int = 1,
    occurred_at: datetime = MID_LEASE,
    owner: tuple[str, str] = OWNER_A,
    claim_token: object = _UNSET,
) -> CompleteSidecarPrepareRequest:
    """Build one request; ``claim_token`` overrides ``owner[1]`` verbatim."""

    return CompleteSidecarPrepareRequest(
        proof=proof,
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


class _CaptureOnlyPort:
    """Returns one fixed in-memory occurrence; captures and rejects appends."""

    def __init__(self, occurrence) -> None:
        self._occurrence = occurrence
        self.get_calls = 0
        self.append_calls = 0
        self.commands: list[SidecarCheckpointCommand] = []

    def get(self, occurrence_id: str):
        self.get_calls += 1
        return self._occurrence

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


class _RivalRowsOnReadPort(_HookPort):
    """Rival rows land on the service's resolution read.

    ``first`` selects what the rival connection appends before the
    second ``get``: a foreign sequence-2 completion, or nothing (the
    service's own committed completion already stands). Either way a
    sequence-3 SPAWN INTENT then advances the chain head.
    ``uncertain`` selects whether the append delegates (it commits)
    before reporting the unknown outcome or fails before any write.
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
                chain = repo.get(occurrence_id).checkpoints
                if self._first == "foreign-completion":
                    intent = chain[0]
                    repo.append_checkpoint(
                        _repo_command(
                            SidecarPhase.PREPARE,
                            SidecarCheckpointKind.COMPLETED,
                            key="rival-completion-key",
                            operation=intent.operation_key,
                            predecessor=intent.checkpoint_id,
                            evidence=_evidence("rival-completion"),
                        )
                    )
                head = repo.get(occurrence_id).checkpoints[-1]
                repo.append_checkpoint(
                    _repo_command(
                        SidecarPhase.SPAWN,
                        SidecarCheckpointKind.INTENT,
                        key="rival-spawn-key",
                        operation="rival-op-spawn",
                        predecessor=head.checkpoint_id,
                        evidence=_evidence("rival-spawn"),
                    )
                )
            finally:
                rival.close()
        self.get_calls += 1
        return self._repository.get(occurrence_id)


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


# -- 1. the one valid proof-gated append ---------------------------------------


def test_genuine_current_proof_appends_the_unique_completion(tmp_path):
    name = "happy.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        intent = repository.get("occ-dr-1").checkpoints[0]
        port = _HookPort(repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is COMMITTED
        assert result.occurrence_id == "occ-dr-1"
        assert result.proof is scene.proof
        assert result.projection.checkpoint_count == 1
        assert result.projection.parent_status is JobStatus.RUNNING
        record = result.checkpoint
        assert record is not None
        assert record.sequence == 2
        assert record.phase is SidecarPhase.PREPARE
        assert record.kind is SidecarCheckpointKind.COMPLETED
        assert record.occurrence_id == "occ-dr-1"
        assert record.parent_job_id == intent.parent_job_id
        assert record.operation_key == intent.operation_key
        assert record.predecessor_checkpoint_id == intent.checkpoint_id
        assert record.predecessor_fingerprint == intent.semantic_fingerprint
        assert record.authorized_attempt_count == 1
        assert record.occurred_at == MID_LEASE
        assert record.evidence == (
            SidecarEvidenceRef(
                ref=scene.proof.proof_id,
                sha256=scene.proof.proof_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=scene.proof.manifest.manifest_id,
                sha256=scene.proof.manifest.manifest_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=scene.proof.manifest.work_plan.plan_id,
                sha256=scene.proof.manifest.work_plan.sha256,
            ),
        )
        assert _is_hex_key(
            record.idempotency_key,
            SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
        )
        assert port.get_calls == 1
        assert port.append_calls == 1
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 2
        assert rows[-1] == (
            2,
            "prepare",
            "completed",
            record.idempotency_key,
            intent.operation_key,
        )
        # The one manifest row still stands untouched.
        assert repository.get_prepare_manifest("occ-dr-1").manifest == (
            scene.proof.manifest
        )

        # The repeated identical call proves the same exact committed
        # record with zero further appends and never duplicates slot 2.
        second_port = _HookPort(repository)
        second = SidecarPrepareCompletionService(second_port).complete_prepare(
            _request(scene.proof)
        )
        assert second.disposition is COMMITTED
        assert second.checkpoint == record
        assert second.checkpoint.checkpoint_id == record.checkpoint_id
        assert second.projection.checkpoint_count == 2
        assert second_port.get_calls == 1
        assert second_port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 2


def test_real_repository_satisfies_the_port_surface(tmp_path):
    with _prepare_scene(tmp_path, "protocol.db") as scene:
        repository = scene.repository
        assert callable(repository.get)
        assert callable(repository.append_checkpoint)
        # The concrete strict repository satisfies the narrow Protocol
        # structurally: the service consumes it directly with no
        # adapter, wrapper store, or second ledger.
        assert SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof)).disposition is COMMITTED


def test_repository_exact_replay_returns_the_one_record(tmp_path):
    name = "replay.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        first = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        assert first.disposition is COMMITTED

        # Slot 2 already proves this request's exact minted record at
        # the initial read, so no second append is ever attempted and
        # the one exact committed record is returned again.
        port = _HookPort(repository)
        second = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert second.disposition is COMMITTED
        assert second.checkpoint == first.checkpoint
        assert port.append_calls == 0
        assert port.get_calls == 1
        assert len(_checkpoint_rows(tmp_path / name)) == 2
        # The service-minted results remain ordinary-validation-valid
        # under exact replay: the one-object capability re-binds to its
        # own original result as a no-op.
        first.__post_init__()
        second.__post_init__()


def test_exact_completion_then_sequence3_is_already_advanced(tmp_path):
    # The service's own exact sequence-2 completion (not a foreign
    # fixture) followed by a sequence-3 SPAWN INTENT before a new
    # initial invocation: prefix 3 is advancement even though the old
    # slot still holds the exact minted record, and the old slot is
    # never treated as replay.
    name = "exact-then-seq3.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        first = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        assert first.disposition is COMMITTED
        completion_key = first.checkpoint.idempotency_key
        head = repository.get("occ-dr-1").checkpoints[-1]
        repository.append_checkpoint(
            _repo_command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.INTENT,
                key="fx-k-3",
                operation="fx-op-spawn",
                predecessor=head.checkpoint_id,
                evidence=_evidence("fx-3"),
            )
        )
        port = _HookPort(repository)
        second = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert second.disposition is ALREADY_ADVANCED
        assert second.checkpoint is None
        assert second.projection.checkpoint_count == 3
        assert port.get_calls == 1
        assert port.append_calls == 0
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 3
        # The exact minted record still stands at slot 2 underneath the
        # advancement — proving it is nevertheless not replay success.
        assert rows[1][3] == completion_key


# -- 2. fake proofs reject before any port call ---------------------------------


def test_request_rejects_non_proof_values_with_fixed_text(tmp_path):
    with _prepare_scene(tmp_path, "fake-proof.db") as scene:
        proof = scene.proof
        for bad in (
            None,
            True,
            {"proof_id": proof.proof_id},
            (proof.proof_id,),
            "proof",
            0,
            SimpleNamespace(),
            proof.manifest,
            scene.bundle,
            scene.record,
        ):
            with pytest.raises(ValueError, match="must be a"):
                _request(bad)


class _ProofSub(SidecarPrepareEffectProof):
    """Subclass proof carrying a genuine minted capability."""


def test_subclass_proof_cannot_pass_the_request_or_handoff(tmp_path):
    with _prepare_scene(tmp_path, "sub-proof.db") as scene:
        fields = {
            field.name: getattr(scene.proof, field.name)
            for field in dataclasses.fields(scene.proof)
            if field.name != "_capability"
        }
        sub = _ProofSub(**fields, _capability=scene.proof._capability)
        port = _HookPort(scene.repository)
        with pytest.raises(ValueError, match="must be a"):
            _request(sub)
        # The handoff itself rejects the subclass value with the typed
        # fixed-secret-safe rejection, before any durable read.
        with pytest.raises(
            SidecarPrepareEffectProofRejection,
            match="not an exact genuine prepare effect proof",
        ) as excinfo:
            proof_module._validate_genuine_prepare_effect_proof(sub)
        assert excinfo.value.__cause__ is None
        assert port.get_calls == 0
        assert port.append_calls == 0


def test_tampered_exact_class_proof_rejects_at_request_and_service(tmp_path):
    with _prepare_scene(tmp_path, "tampered-proof.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPrepareEffectProof:
            return _mint_proof(durable, scene.record, scene.bundle)

        for attr, value in (
            ("occurrence_id", "occ-dr-2"),
            ("proof_fingerprint", "9" * 64),
            ("proof_id", "drspepp_" + "9" * 64),
            ("verifier_version", 2),
            ("proof_contract_version", 2),
            ("verifier_identity", "prepare.other-verifier"),
            ("phase", SidecarPhase.COLLECT),
        ):
            proof = fresh_proof()
            object.__setattr__(proof, attr, value)
            port = _HookPort(repository)
            # Request construction re-runs the genuine-proof handoff,
            # so the tampered exact-class copy rejects with the typed
            # fixed-secret-safe rejection before the request exists.
            with pytest.raises(SidecarPrepareEffectProofRejection) as excinfo:
                _request(proof)
            assert excinfo.value.__cause__ is None
            assert port.get_calls == 0
            assert port.append_calls == 0

        # An unbound or duck-typed verifier capability rejects
        # identically, and so does another proof's genuine capability.
        for bad_capability in (
            SimpleNamespace(),
            None,
            _other_scene_proof_capability(),
        ):
            proof = fresh_proof()
            object.__setattr__(proof, "_capability", bad_capability)
            with pytest.raises(SidecarPrepareEffectProofRejection):
                _request(proof)

        # Defense in depth: a proof tampered after a valid request was
        # constructed still rejects at service entry, before any port
        # call.
        request = _request(fresh_proof())
        object.__setattr__(request.proof, "proof_fingerprint", "9" * 64)
        port = _HookPort(repository)
        with pytest.raises(SidecarPrepareEffectProofRejection):
            SidecarPrepareCompletionService(port).complete_prepare(request)
        assert port.get_calls == 0
        assert port.append_calls == 0


def _other_scene_proof_capability():
    """One genuine proof capability from an independent in-memory scene."""

    cache = _other_scene_proof_capability.__dict__.setdefault("_cache", {})
    if "capability" not in cache:
        scene = _in_memory_scene(
            specs={"source-0": _suppressed_candidate("cand-1")}
        )
        cache["capability"] = scene.proof._capability
    return cache["capability"]


class _StrSub(str):
    pass


class _TupleSub(tuple):
    """Equal-valued tuple subclass; rejected by exact container shape."""


class _EvidenceRefSub(SidecarEvidenceRef):
    """Equal-valued evidence-ref subclass; rejected by exact shape."""


class _JobIdentitySub(JobIdentity):
    """Equal-valued parent-identity subclass; rejected by exact shape."""


class _SourceEffectFactSub(proof_module.SidecarPrepareSourceEffectFact):
    """Equal-valued source-effect-fact subclass; rejected by shape."""


def _tampering_matrix(proof: SidecarPrepareEffectProof):
    """Reflective tamperings of one already minted exact-class proof.

    The malformed values would raise raw type/attribute errors inside
    the canonical derivation if the handoff did not normalize them; the
    equal-valued subclass fields preserve the canonical digest and the
    capability binding while skipping the exact value-shape invariants
    the proof constructor originally enforced.
    """

    identity = proof.parent_job_identity
    evidence = proof.evidence
    fact = proof.source_effect_facts[0]
    candidate = proof.candidates[0]
    return (
        ("evidence", object()),
        ("evidence", (object(),)),
        ("source_effect_facts", object()),
        ("source_effect_facts", (object(),)),
        ("candidates", object()),
        ("candidates", (object(),)),
        ("parent_job_identity", object()),
        ("occurrence_id", object()),
        ("intent_fingerprint", object()),
        ("proof_fingerprint", object()),
        ("verifier_identity", object()),
        ("phase", object()),
        ("manifest", object()),
        ("occurrence_id", _StrSub(proof.occurrence_id)),
        ("evidence", _TupleSub(evidence)),
        (
            "evidence",
            (
                _EvidenceRefSub(ref=evidence[0].ref, sha256=evidence[0].sha256),
                *evidence[1:],
            ),
        ),
        (
            "parent_job_identity",
            _JobIdentitySub(
                job_id=identity.job_id,
                job_type=identity.job_type,
                subject_type=identity.subject_type,
                subject_id=identity.subject_id,
                idempotency_key=identity.idempotency_key,
            ),
        ),
        (
            "source_effect_facts",
            (
                _SourceEffectFactSub(
                    source_id=fact.source_id,
                    captured_sha256=fact.captured_sha256,
                    decision_source_sha256=fact.decision_source_sha256,
                    manifest_input_id=fact.manifest_input_id,
                    manifest_input_ref=fact.manifest_input_ref,
                    manifest_input_sha256=fact.manifest_input_sha256,
                ),
                *proof.source_effect_facts[1:],
            ),
        ),
        (
            "candidates",
            (
                dataclasses.replace(candidate, ordinal=9),
                *proof.candidates[1:],
            ),
        ),
    )


def test_malformed_or_subclassed_tampering_rejects_typed_at_request(tmp_path):
    with _prepare_scene(tmp_path, "malformed-proof.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPrepareEffectProof:
            return _mint_proof(durable, scene.record, scene.bundle)

        for attr, value in _tampering_matrix(fresh_proof()):
            proof = fresh_proof()
            object.__setattr__(proof, attr, value)
            port = _HookPort(repository)
            with pytest.raises(SidecarPrepareEffectProofRejection) as excinfo:
                _request(proof)
            assert (
                str(excinfo.value) == proof_module._NOT_GENUINE_PROOF_TEXT
            )
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__ is True
            assert port.get_calls == 0
            assert port.append_calls == 0


def test_malformed_or_subclassed_tampering_rejects_typed_at_service(tmp_path):
    with _prepare_scene(tmp_path, "malformed-service.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPrepareEffectProof:
            return _mint_proof(durable, scene.record, scene.bundle)

        for attr, value in _tampering_matrix(fresh_proof()):
            request = _request(fresh_proof())
            object.__setattr__(request.proof, attr, value)
            port = _HookPort(repository)
            with pytest.raises(SidecarPrepareEffectProofRejection) as excinfo:
                SidecarPrepareCompletionService(port).complete_prepare(request)
            assert (
                str(excinfo.value) == proof_module._NOT_GENUINE_PROOF_TEXT
            )
            assert excinfo.value.__cause__ is None
            assert port.get_calls == 0
            assert port.append_calls == 0


def test_reflective_nested_manifest_mutation_rejects_at_request_and_service(
    tmp_path,
):
    # The completion boundary re-proves the exact committed manifest's
    # complete frozen semantics through the c3b handoff at request
    # construction and service entry, so a reflectively mutated nested
    # manifest field cannot ride a genuine proof.
    with _prepare_scene(tmp_path, "nested-tamper.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPrepareEffectProof:
            return _mint_proof(durable, scene.record, scene.bundle)

        manifest = scene.proof.manifest
        work_item = manifest.work_items[0]
        task = work_item.tasks[0]
        tamperings = (
            (manifest.inputs[0], "ref", "artifact://tampered"),
            (task.route, "route_fingerprint", "9" * 64),
            (task.blind_packet, "sha256", "8" * 64),
            (task.outputs[0], "output_id", "drspot_" + "7" * 64),
            (manifest.work_plan, "ref", "work-plan://tampered"),
            (manifest.work_plan, "sha256", "6" * 64),
            (work_item, "work_item_id", "drspmw-tampered"),
        )
        for target, field, value in tamperings:
            proof = fresh_proof()
            original = getattr(target, field)
            assert original != value
            object.__setattr__(target, field, value)
            port = _HookPort(repository)
            with pytest.raises(SidecarPrepareEffectProofRejection) as request_exc:
                _request(proof)
            assert request_exc.value.__cause__ is None
            assert port.get_calls == 0
            object.__setattr__(target, field, original)
            # A valid request minted before the tamper still rejects
            # at service entry under the same mutation.
            request = _request(fresh_proof())
            object.__setattr__(target, field, value)
            with pytest.raises(SidecarPrepareEffectProofRejection):
                SidecarPrepareCompletionService(port).complete_prepare(request)
            assert port.get_calls == 0
            assert port.append_calls == 0
            object.__setattr__(target, field, original)
        # After full restoration the genuine proof validates and
        # completes again.
        proof = fresh_proof()
        proof_module._validate_genuine_prepare_effect_proof(proof)
        result = SidecarPrepareCompletionService(
            _HookPort(repository)
        ).complete_prepare(_request(proof))
        assert result.disposition is COMMITTED


def test_private_handoff_revalidates_every_genuine_check(tmp_path):
    with _prepare_scene(tmp_path, "handoff.db") as scene:
        assert (
            proof_module._validate_genuine_prepare_effect_proof(scene.proof)
            is None
        )
        for bad in (
            None,
            True,
            {"proof_id": "x"},
            ("x",),
            SimpleNamespace(),
            scene.proof.manifest,
            scene.bundle,
            scene.record,
        ):
            with pytest.raises(
                SidecarPrepareEffectProofRejection,
                match="not an exact genuine prepare effect proof",
            ) as excinfo:
                proof_module._validate_genuine_prepare_effect_proof(bad)
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__ is True


def test_service_requires_exact_request_type_and_port_surface(tmp_path):
    with _prepare_scene(tmp_path, "surface.db") as scene:
        repository = scene.repository
        with pytest.raises(TypeError):
            SidecarPrepareCompletionService(object())
        with pytest.raises(TypeError):
            SidecarPrepareCompletionService(None)
        service = SidecarPrepareCompletionService(repository)
        with pytest.raises(TypeError):
            service.complete_prepare({"proof": scene.proof})
        with pytest.raises(TypeError):
            service.complete_prepare(None)

        class _RequestSub(CompleteSidecarPrepareRequest):
            pass

        base = _request(scene.proof)
        with pytest.raises(TypeError):
            service.complete_prepare(
                _RequestSub(
                    proof=base.proof,
                    expected_attempt_count=base.expected_attempt_count,
                    occurred_at=base.occurred_at,
                    claim_token=base.claim_token,
                )
            )


# -- 3. genuine proof versus durable binding drift ------------------------------


def _in_memory_occurrence(
    evidence,
    *,
    occurrence_id: str = "occ-dr-1",
    job_id: str = "job-dr-1",
    parent_fingerprint: str = PARENT_FINGERPRINT,
    intent_checkpoint_id: str | None = None,
    intent_fingerprint: str | None = None,
    intent_idempotency_key: str | None = None,
    intent_operation_key: str | None = None,
    job: DomainJob | None = None,
):
    if job is None:
        job = _sidecar_job(job_id=job_id, occurrence_id=occurrence_id)
    else:
        assert job.identity.subject_id == occurrence_id
    base = _intent_record(occurrence_id=occurrence_id, job_id=job_id)
    intent = dataclasses.replace(
        base,
        checkpoint_id=(
            base.checkpoint_id
            if intent_checkpoint_id is None
            else intent_checkpoint_id
        ),
        semantic_fingerprint=(
            base.semantic_fingerprint
            if intent_fingerprint is None
            else intent_fingerprint
        ),
        idempotency_key=(
            base.idempotency_key
            if intent_idempotency_key is None
            else intent_idempotency_key
        ),
        operation_key=(
            base.operation_key if intent_operation_key is None
            else intent_operation_key
        ),
        evidence=evidence,
    )
    return DailyReviewSidecarOccurrence(
        occurrence_id=occurrence_id,
        occurrence_schema_version=1,
        parent_job=job,
        parent_job_fingerprint=parent_fingerprint,
        registered_at=NOW,
        checkpoints=(intent,),
    )


def test_durable_binding_drift_reports_proof_or_state_mismatch(tmp_path):
    base = _in_memory_scene()
    proof = base.proof
    drifted = (
        _in_memory_occurrence(INTENT_EVIDENCE, occurrence_id="occ-dr-2"),
        _in_memory_occurrence(INTENT_EVIDENCE, job_id="job-dr-2"),
        _in_memory_occurrence(INTENT_EVIDENCE, parent_fingerprint="9" * 64),
        _in_memory_occurrence(
            INTENT_EVIDENCE, intent_checkpoint_id="drscp_" + "9" * 64
        ),
        _in_memory_occurrence(INTENT_EVIDENCE, intent_fingerprint="9" * 64),
        _in_memory_occurrence(INTENT_EVIDENCE, intent_idempotency_key="pi-9"),
        _in_memory_occurrence(INTENT_EVIDENCE, intent_operation_key="op-9"),
    )
    for occurrence in drifted:
        port = _ScriptedPort(occurrence)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(proof)
        )
        assert result.disposition is MISMATCH
        assert result.checkpoint is None
        assert port.get_calls == 1
        assert port.append_calls == 0


def test_drifted_or_reordered_intent_evidence_reports_mismatch(tmp_path):
    base = _in_memory_scene()
    for evidence in (
        DRIFTED_EVIDENCE,
        (DRIFTED_EVIDENCE[0], INTENT_EVIDENCE[0]),
    ):
        port = _ScriptedPort(_in_memory_occurrence(evidence))
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(base.proof)
        )
        assert result.disposition is MISMATCH
        assert result.checkpoint is None
        assert port.append_calls == 0


def test_manifest_binding_drift_fails_closed_through_genuineness(tmp_path):
    # A genuine proof minted over a different committed manifest cannot
    # be minted at all over this scene: the c3b verifier is the proof
    # authority, so manifest/work-plan drift surfaces as a minting
    # rejection, never as completion authority.
    base = _in_memory_scene()
    other = _in_memory_scene(specs={"source-0": _ready_candidate("cand-2")})
    assert other.proof.manifest != base.proof.manifest
    assert other.proof.manifest.work_plan.sha256 != (
        base.proof.manifest.work_plan.sha256
    )
    with pytest.raises(SidecarPrepareEffectProofRejection):
        _mint_proof(
            base.occurrence,
            other.record,
            base.bundle,
        )


# -- 4. prefix and parent-status matrix ------------------------------------------


def test_empty_prefix_reports_not_at_prepare_intent(tmp_path):
    # One full prefix-1 store mints the genuine proof; a second store
    # with the same parent identity carries the empty current prefix.
    with _prepare_scene(tmp_path, "prefix1.db") as scene:
        proof = scene.proof
        for status in _STATUS_SETUPS:
            name = f"empty-{status}.db"
            with _plain_store(tmp_path, name, chain=0, status=status) as store:
                port = _HookPort(store.sidecar_repository())
                result = SidecarPrepareCompletionService(port).complete_prepare(
                    _request(proof)
                )
                assert result.disposition is NOT_AT_PREPARE, status
                assert result.checkpoint is None
                assert result.projection.checkpoint_count == 0
                assert result.projection.parent_status is JobStatus(status)
                assert port.get_calls == 1
                assert port.append_calls == 0
                assert len(_checkpoint_rows(tmp_path / name)) == 0


@pytest.mark.parametrize("status", ["scheduled", "claimed"])
def test_prefix1_without_running_ownership_requires_ownership(
    tmp_path, status
):
    name = f"ownership-{status}.db"
    with _prepare_scene(tmp_path, name, status=status) as scene:
        port = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 1
        assert result.projection.parent_status is JobStatus(status)
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 1


@pytest.mark.parametrize("status", ["completed", "failed", "expired"])
def test_prefix1_with_terminal_parent_fails_closed(tmp_path, status):
    name = f"terminal-{status}.db"
    with _prepare_scene(tmp_path, name, status=status) as scene:
        port = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is TERMINAL_PARENT
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 1
        assert result.projection.parent_status is JobStatus(status)
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 1


@pytest.mark.parametrize("chain", [2, 3, 4])
def test_conflicting_or_advanced_prefix_reports_already_advanced(
    tmp_path, chain
):
    name = f"advanced-{chain}.db"
    with _prepare_scene(tmp_path, name, chain=chain) as scene:
        port = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        # The foreign fixture completion at slot 2 and any prefix
        # past 2 are advancement, never replay success.
        assert result.disposition is ALREADY_ADVANCED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == chain
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == chain


def test_same_key_different_owner_facts_reports_already_advanced(tmp_path):
    # An earlier owner committed sequence 2 under the identical
    # deterministic completion identity but a different authorized
    # occurrence time: a later invocation cannot claim that commit as
    # its own different command semantics.
    name = "earlier-owner.db"
    with _prepare_scene(tmp_path, name) as scene:
        capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(capture).complete_prepare(
            _request(scene.proof)
        )
        command = capture.commands[0]
        scene.repository.append_checkpoint(
            dataclasses.replace(command, occurred_at=LATER_THAN_MID_LEASE)
        )
        port = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is ALREADY_ADVANCED
        assert result.checkpoint is None
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 2


# -- 5. ownership and time fences -------------------------------------------------


def test_stale_owner_after_reclaim_reports_fence_without_retry(tmp_path):
    name = "reclaim-fence.db"
    with _prepare_scene(tmp_path, name) as scene:
        _reclaim(scene.store, OWNER_B)
        port = _HookPort(scene.repository)
        service = SidecarPrepareCompletionService(port)
        stale = service.complete_prepare(
            _request(scene.proof, occurred_at=LEASE_UNTIL + MICROSECOND)
        )
        assert stale.disposition is FENCE_REJECTED
        assert stale.checkpoint is None
        assert stale.projection.checkpoint_count == 1
        assert stale.projection.parent_status is JobStatus.RUNNING
        wrong_token = service.complete_prepare(
            _request(
                scene.proof,
                attempt=2,
                owner=OWNER_A,
                occurred_at=LEASE_UNTIL + MICROSECOND,
            )
        )
        assert wrong_token.disposition is FENCE_REJECTED
        assert port.append_calls == 2
        assert port.get_calls == 4
        assert len(_checkpoint_rows(tmp_path / name)) == 1
        # The new authorized owner still completes: the fence is exact,
        # not weakened and not over-broad.
        fresh = service.complete_prepare(
            _request(
                scene.proof,
                attempt=2,
                owner=OWNER_B,
                occurred_at=LEASE_UNTIL + MICROSECOND,
            )
        )
        assert fresh.disposition is COMMITTED
        assert fresh.checkpoint.authorized_attempt_count == 2


def test_reclaim_without_start_requires_running_ownership(tmp_path):
    name = "reclaim-claimed.db"
    with _prepare_scene(tmp_path, name) as scene:
        _reclaim(scene.store, OWNER_B, start=False)
        port = _HookPort(scene.repository)
        service = SidecarPrepareCompletionService(port)
        for attempt, owner in ((1, OWNER_A), (2, OWNER_B)):
            result = service.complete_prepare(
                _request(
                    scene.proof,
                    attempt=attempt,
                    owner=owner,
                    occurred_at=LEASE_UNTIL + MICROSECOND,
                )
            )
            assert result.disposition is OWNERSHIP_REQUIRED
            assert result.projection.parent_status is JobStatus.CLAIMED
        # The claimed parent is decided at the initial strict read with
        # zero append attempts, for the stale and the fresh owner alike.
        assert port.append_calls == 0
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


@pytest.mark.parametrize(
    "occurred_at",
    [
        SCHEDULED_AT - MICROSECOND,
        LEASE_UNTIL,
        DEADLINE,
        DEADLINE + MICROSECOND,
    ],
)
def test_time_fences_reject_at_and_outside_the_exact_window(
    tmp_path, occurred_at
):
    name = f"fence-{occurred_at.isoformat()}.db".replace(":", "")
    with _prepare_scene(tmp_path, name) as scene:
        port = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof, occurred_at=occurred_at)
        )
        assert result.disposition is FENCE_REJECTED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 1
        assert result.projection.parent_status is JobStatus.RUNNING
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_final_authorized_running_attempt_remains_valid_authority(tmp_path):
    name = "final-attempt.db"
    with _prepare_scene(tmp_path, name) as scene:
        store = scene.store
        _apply(
            store,
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-1",
                expected_attempt_count=1,
                occurred_at=LEASE_UNTIL,
                lease_owner=OWNER_B[0],
                claim_token=OWNER_B[1],
                lease_until=DEADLINE - timedelta(minutes=45),
            ),
        )
        _apply(
            store,
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-2",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL,
                claim_token=OWNER_B[1],
            ),
        )
        _apply(
            store,
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-2",
                expected_attempt_count=2,
                occurred_at=DEADLINE - timedelta(minutes=44),
                lease_owner=OWNER_A[0],
                claim_token=OWNER_A[1],
                lease_until=DEADLINE - timedelta(minutes=10),
            ),
        )
        _apply(
            store,
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-3",
                expected_attempt_count=3,
                occurred_at=DEADLINE - timedelta(minutes=44),
                claim_token=OWNER_A[1],
            ),
        )
        result = SidecarPrepareCompletionService(
            scene.repository
        ).complete_prepare(
            _request(
                scene.proof,
                attempt=3,
                occurred_at=DEADLINE - timedelta(minutes=15),
            )
        )
        assert result.disposition is COMMITTED
        assert result.checkpoint.authorized_attempt_count == 3
        assert len(_checkpoint_rows(tmp_path / name)) == 2


# -- 6. TOCTOU hooks between the strict read and the one append -------------------


def _rival_completion_command(repo, *, key: str = "rival-completion-key"):
    intent = repo.get("occ-dr-1").checkpoints[0]
    return _repo_command(
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.COMPLETED,
        key=key,
        operation=intent.operation_key,
        predecessor=intent.checkpoint_id,
        evidence=_evidence("rival-completion"),
    )


def test_foreign_completion_between_read_and_append_changed_state(tmp_path):
    name = "toctou-foreign.db"
    with _prepare_scene(tmp_path, name) as scene:
        rival = _open(tmp_path, name)

        def land_foreign_completion() -> None:
            rival_repo = rival.sidecar_repository()
            rival_repo.append_checkpoint(_rival_completion_command(rival_repo))

        try:
            port = _HookPort(
                scene.repository, before_append=land_foreign_completion
            )
            result = SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
            assert result.disposition is STATE_CHANGED
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 2
            assert result.projection.parent_status is JobStatus.RUNNING
            assert port.append_calls == 1
            assert port.get_calls == 2
            rows = _checkpoint_rows(tmp_path / name)
            assert len(rows) == 2
            assert rows[-1][3] == "rival-completion-key"
        finally:
            rival.close()


def test_foreign_completion_and_spawn_intent_between_read_and_append(tmp_path):
    name = "toctou-advance.db"
    with _prepare_scene(tmp_path, name) as scene:
        rival = _open(tmp_path, name)

        def advance_chain() -> None:
            repo = rival.sidecar_repository()
            completion = repo.append_checkpoint(_rival_completion_command(repo))
            repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.SPAWN,
                    SidecarCheckpointKind.INTENT,
                    key="rival-spawn-key",
                    operation="rival-op-spawn",
                    predecessor=completion.checkpoint_id,
                    evidence=_evidence("rival-spawn"),
                )
            )

        try:
            port = _HookPort(scene.repository, before_append=advance_chain)
            result = SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
            # The exact original sequence-2 slot was inspected even
            # though sequence 3 now exists; phase/kind alone never
            # proves success and prefix 3 is never replay.
            assert result.disposition is STATE_CHANGED
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 3
            assert port.append_calls == 1
            assert port.get_calls == 2
            assert len(_checkpoint_rows(tmp_path / name)) == 3
        finally:
            rival.close()


class _EqualRivalThenConflictPort(_HookPort):
    """An equal concurrent completion plus sequence 3 land before the
    service's own append reports a typed proved-no-write conflict.

    The rival connection commits the service's exact captured command
    (the identical deterministic completion identity — the equal
    concurrent invocation) and then advances the chain head with a
    sequence-3 SPAWN INTENT; the service's append then reports the
    typed conflict.
    """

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
                    SidecarCheckpointKind.INTENT,
                    key="rival-spawn-key",
                    operation="rival-op-spawn",
                    predecessor=head.checkpoint_id,
                    evidence=_evidence("rival-spawn"),
                )
            )
        finally:
            rival.close()
        raise SidecarCheckpointConflict("injected typed conflict")


def test_equal_concurrent_command_and_sequence3_is_changed_state(tmp_path):
    # An equal concurrent command (the exact minted identity) plus a
    # sequence-3 SPAWN INTENT land between the strict read and a typed
    # proved-no-write conflict: slot 2 holds this very invocation's
    # exact record, yet the advancement means the outcome can never be
    # committed — it is the changed current state.
    name = "toctou-equal-advance.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _EqualRivalThenConflictPort(repository, tmp_path, name)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is STATE_CHANGED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 3
        assert result.projection.parent_status is JobStatus.RUNNING
        assert port.append_calls == 1
        assert port.get_calls == 2
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 3
        # Slot 2 is the service's own exact minted completion row —
        # standing under the later advancement — and the sequence-3
        # row is the rival's SPAWN INTENT.
        assert rows[1][3] == port.commands[0].idempotency_key
        assert rows[2][1:4] == ("spawn", "intent", "rival-spawn-key")


def test_parent_fails_between_read_and_append_reports_terminal(tmp_path):
    name = "toctou-fail.db"
    with _prepare_scene(tmp_path, name) as scene:
        port = _HookPort(
            scene.repository, before_append=lambda: _fail(scene.store)
        )
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is TERMINAL_PARENT
        assert result.projection.parent_status is JobStatus.FAILED
        assert result.projection.checkpoint_count == 1
        assert result.checkpoint is None
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_parent_reclaimed_between_read_and_append_requires_ownership(tmp_path):
    name = "toctou-reclaim.db"
    with _prepare_scene(tmp_path, name) as scene:

        def reclaim_only() -> None:
            _reclaim(scene.store, OWNER_B, start=False)

        port = _HookPort(scene.repository, before_append=reclaim_only)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.projection.parent_status is JobStatus.CLAIMED
        assert result.projection.checkpoint_count == 1
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_parent_requeued_between_read_and_append_requires_ownership(tmp_path):
    name = "toctou-requeue.db"
    with _prepare_scene(tmp_path, name) as scene:
        port = _HookPort(
            scene.repository, before_append=lambda: _requeue(scene.store)
        )
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.projection.parent_status is JobStatus.SCHEDULED
        assert result.projection.checkpoint_count == 1
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


# -- 7. unknown commit outcome resolution -----------------------------------------


def test_unknown_commit_outcome_resolves_to_the_proven_record(tmp_path):
    name = "uncertain-commit.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _UncertainCommitPort(repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is COMMITTED
        committed = repository.get("occ-dr-1").checkpoints[1]
        assert result.checkpoint == committed
        assert result.projection.checkpoint_count == 1
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 2
        # The service-minted result remains ordinary-validation-valid
        # under commit-uncertainty resolution.
        result.__post_init__()


def test_uncertain_commit_then_later_sequence3_stays_commit_unknown(tmp_path):
    # Unlike the collect boundary, a later advancement after an
    # unknown store outcome does not prove this invocation's bounded
    # outcome: success requires the exact chain-ending sequence-2
    # record, so the rival's sequence-3 SPAWN INTENT keeps the outcome
    # commit-unknown even though this invocation's row committed.
    name = "uncertain-then-seq3.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _RivalRowsOnReadPort(
            repository, tmp_path, name, first="none", uncertain=True
        )
        with pytest.raises(SidecarPrepareCompletionCommitUnknown) as excinfo:
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert (
            str(excinfo.value)
            == SidecarPrepareCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert excinfo.value.__cause__ is None
        head = repository.get("occ-dr-1").checkpoints[-1]
        assert head.sequence == 3
        assert head.kind is SidecarCheckpointKind.INTENT
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 3


def test_unknown_outcome_without_commit_is_commit_unknown(tmp_path):
    name = "uncertain-noop.db"
    with _prepare_scene(tmp_path, name) as scene:
        port = _FailingAppendPort(scene.repository)
        with pytest.raises(SidecarPrepareCompletionCommitUnknown) as excinfo:
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert excinfo.value.__cause__ is None
        assert (
            str(excinfo.value)
            == SidecarPrepareCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_foreign_completion_then_sequence3_is_never_guessed_successful(
    tmp_path,
):
    name = "uncertain-foreign.db"
    with _prepare_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _RivalRowsOnReadPort(
            repository,
            tmp_path,
            name,
            first="foreign-completion",
            uncertain=False,
        )
        with pytest.raises(SidecarPrepareCompletionCommitUnknown):
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert port.append_calls == 1
        assert port.get_calls == 2
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 3
        assert rows[1][3] == "rival-completion-key"
        assert rows[1][4] == (
            repository.get("occ-dr-1").checkpoints[0].operation_key
        )


def test_uncertain_resolution_read_unavailable_propagates(tmp_path):
    name = "uncertain-unavailable.db"
    with _prepare_scene(tmp_path, name) as scene:
        class _ResolutionUnavailablePort(_FailingAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    raise SidecarStoreError("injected read failure")
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _ResolutionUnavailablePort(scene.repository)
        with pytest.raises(SidecarStoreError):
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1


def test_uncertain_resolution_read_corrupt_propagates(tmp_path):
    name = "uncertain-corrupt.db"
    with _prepare_scene(tmp_path, name) as scene:
        class _ResolutionCorruptPort(_FailingAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    raise SidecarOccurrenceCorruption("injected corruption")
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _ResolutionCorruptPort(scene.repository)
        with pytest.raises(SidecarOccurrenceCorruption):
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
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
    with _prepare_scene(tmp_path, name) as scene:
        port = _AbsentOnResolutionPort(scene.repository)
        with pytest.raises(SidecarPrepareCompletionCommitUnknown) as excinfo:
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        # The successful absence is never guessed as an absence
        # rejection, fence outcome, or success after the unknown store
        # result: it stays the unresolved commit outcome with the one
        # fixed text, exactly one append and one post-failure read.
        assert (
            str(excinfo.value)
            == SidecarPrepareCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True
        assert _ABSENT_TEXT not in str(excinfo.value)
        assert not isinstance(excinfo.value, SidecarCheckpointRejection)
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_proved_no_write_resolution_absence_keeps_the_rejection(tmp_path):
    name = "rejected-absent.db"
    with _prepare_scene(tmp_path, name) as scene:
        class _AbsentOnResolutionAfterRejectionPort(_RejectedAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    self.get_calls += 1
                    return None
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _AbsentOnResolutionAfterRejectionPort(scene.repository)
        # The proved-no-write resolution keeps the ordinary typed
        # absence rejection; only the unknown-outcome path classifies
        # a successful absence as commit_unknown.
        with pytest.raises(
            SidecarCheckpointRejection, match="not registered"
        ) as excinfo:
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert excinfo.value.__cause__ is None
        assert port.append_calls == 1
        assert port.get_calls == 2


# -- 8. genuine two-connection races ----------------------------------------------


def _race(tmp_path, name, requests):
    barrier = threading.Barrier(len(requests))
    outcomes: dict[int, object] = {}
    errors: dict[int, BaseException] = {}

    def run(index: int, request: CompleteSidecarPrepareRequest) -> None:
        store = _open(tmp_path, name)
        try:
            repository = store.sidecar_repository()

            def wait_then_append() -> None:
                barrier.wait(timeout=30)

            port = _HookPort(repository, before_append=wait_then_append)
            outcomes[index] = SidecarPrepareCompletionService(
                port
            ).complete_prepare(request)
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
    with _prepare_scene(tmp_path, name) as scene:
        scene.store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [_request(scene.proof), _request(scene.proof)],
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
    assert len(rows) == 2


def test_conflicting_completion_race_keeps_exactly_one_winner(tmp_path):
    name = "race-distinct.db"
    with _prepare_scene(tmp_path, name) as scene:
        scene.store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [
                _request(scene.proof, occurred_at=MID_LEASE),
                _request(scene.proof, occurred_at=LATER_THAN_MID_LEASE),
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
    # The loser observed the advancement either at its append (the
    # changed current state) or at its initial read (already advanced):
    # the one frozen advanced/current-state outcome either way.
    assert losers in ([STATE_CHANGED], [ALREADY_ADVANCED])
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 2
    assert committed[0].checkpoint.occurred_at in (
        MID_LEASE,
        LATER_THAN_MID_LEASE,
    )


# -- 9. corruption and absence -----------------------------------------------------


def test_corrupt_chain_fails_closed_on_read(tmp_path):
    name = "corrupt.db"
    with _prepare_scene(tmp_path, name) as scene:
        scene.store.close()
        _mutate(
            tmp_path / name,
            "UPDATE daily_review_sidecar_checkpoints SET "
            "semantic_fingerprint = '" + "c" * 64 + "' WHERE sequence = 1",
        )
        clean = _open(tmp_path, name)
        try:
            port = _HookPort(clean.sidecar_repository())
            with pytest.raises(SidecarCheckpointCorruption):
                SidecarPrepareCompletionService(port).complete_prepare(
                    _request(scene.proof)
                )
            assert port.append_calls == 0
            assert port.get_calls == 1
        finally:
            clean.close()


def test_corruption_during_append_propagates_without_resolution(tmp_path):
    name = "corrupt-append.db"
    with _prepare_scene(tmp_path, name) as scene:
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
        # The registration row was mutated behind the repository's
        # back; the strict append decodes typed corruption, which the
        # service propagates — no resolution read, no second append,
        # and no mutated value or secret is ever rendered.
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1
        rendered = str(excinfo.value)
        assert "d" * 64 not in rendered
        assert "token-a" not in rendered


def test_absent_occurrence_fails_closed(tmp_path):
    name = "absent.db"
    with _prepare_scene(tmp_path, name) as scene:
        missing = _in_memory_scene(occurrence_id="occ-missing")
        port = _HookPort(scene.repository)
        with pytest.raises(
            SidecarCheckpointRejection, match="not registered"
        ) as exc:
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(missing.proof)
            )
        assert exc.value.__cause__ is None
        assert port.get_calls == 1
        assert port.append_calls == 0


def test_initial_read_unavailability_is_never_a_state_mismatch(tmp_path):
    name = "unavailable.db"
    with _prepare_scene(tmp_path, name) as scene:
        class _UnavailableReadPort(_HookPort):
            def get(self, occurrence_id: str):
                self.get_calls += 1
                raise SidecarStoreError("injected read failure")

        port = _UnavailableReadPort(scene.repository)
        with pytest.raises(SidecarStoreError):
            SidecarPrepareCompletionService(port).complete_prepare(
                _request(scene.proof)
            )
        assert "token-a" not in repr(port.commands)
        assert port.append_calls == 0
        assert port.get_calls == 1


# -- 10. completion identity derivation ---------------------------------------------


def _expected_completion_key(occurrence, proof) -> str:
    """Mirror of the service's canonical derivation (test oracle)."""

    intent = occurrence.checkpoints[0]
    identity = occurrence.parent_job.identity
    manifest = proof.manifest
    payload = {
        "$schema": SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
        "intent": {
            "authorized_attempt_count": intent.authorized_attempt_count,
            "checkpoint_id": intent.checkpoint_id,
            "evidence": [
                {"ref": item.ref, "sha256": item.sha256}
                for item in intent.evidence
            ],
            "fingerprint": intent.semantic_fingerprint,
            "idempotency_key": intent.idempotency_key,
            "occurred_at": intent.occurred_at.isoformat().replace("+00:00", "Z"),
            "operation_key": intent.operation_key,
            "predecessor": {
                "checkpoint_id": intent.predecessor_checkpoint_id,
                "fingerprint": intent.predecessor_fingerprint,
            },
        },
        "manifest": {
            "content_address": {
                "manifest_fingerprint": manifest.manifest_fingerprint,
                "manifest_id": manifest.manifest_id,
            },
            "semantics": sidecar_prepare_manifest_payload(manifest),
            "work_plan": {
                "plan_id": manifest.work_plan.plan_id,
                "ref": manifest.work_plan.ref,
                "sha256": manifest.work_plan.sha256,
            },
        },
        "occurrence_id": occurrence.occurrence_id,
        "parent_job_fingerprint": occurrence.parent_job_fingerprint,
        "parent_job_identity": {
            "idempotency_key": identity.idempotency_key,
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_id": identity.subject_id,
            "subject_type": identity.subject_type.value,
        },
        "proof": {
            "accepted_at": proof.accepted_at.isoformat().replace("+00:00", "Z"),
            "artifact_set_fingerprint": proof.artifact_set_fingerprint,
            "authorized_attempt_count": proof.authorized_attempt_count,
            "candidates": [
                {
                    "ordinal": candidate.ordinal,
                    "candidate_id": candidate.candidate_id,
                    "source_sha256": candidate.source_sha256,
                    "disposition": candidate.disposition.value,
                    "decision_cutoff": (
                        None
                        if candidate.decision_cutoff is None
                        else candidate.decision_cutoff.isoformat()
                    ),
                    "deadline": (
                        None
                        if candidate.deadline is None
                        else candidate.deadline.isoformat()
                    ),
                    "blind_packets": [
                        {
                            "role": packet.role.value,
                            "packet_sha256": packet.packet_sha256,
                            "decision_cutoff": packet.decision_cutoff.isoformat(),
                            "source_sha256": packet.source_sha256,
                        }
                        for packet in candidate.blind_packets
                    ],
                }
                for candidate in proof.candidates
            ],
            "code_revision": proof.code_revision,
            "fact_set_fingerprint": proof.fact_set_fingerprint,
            "phase": proof.phase.value,
            "proof_contract_version": proof.proof_contract_version,
            "proof_fingerprint": proof.proof_fingerprint,
            "proof_id": proof.proof_id,
            "recorded_at": proof.recorded_at.isoformat().replace("+00:00", "Z"),
            "source_effect_facts": [
                {
                    "captured_sha256": fact.captured_sha256,
                    "decision_source_sha256": fact.decision_source_sha256,
                    "manifest_input_id": fact.manifest_input_id,
                    "manifest_input_ref": fact.manifest_input_ref,
                    "manifest_input_sha256": fact.manifest_input_sha256,
                    "source_id": fact.source_id,
                }
                for fact in proof.source_effect_facts
            ],
            "verifier_identity": proof.verifier_identity.value,
            "verifier_version": proof.verifier_version,
        },
        "target": {
            "checkpoint_kind": SidecarCheckpointKind.COMPLETED.value,
            "phase": SidecarPhase.PREPARE.value,
            "predecessor": {
                "checkpoint_id": intent.checkpoint_id,
                "fingerprint": intent.semantic_fingerprint,
            },
            "sequence": 2,
        },
    }
    digest = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    return SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX + digest


def test_completion_key_is_canonical_and_domain_separated(tmp_path):
    with _prepare_scene(tmp_path, "canonical.db") as scene:
        occurrence = scene.repository.get("occ-dr-1")
        capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(capture).complete_prepare(
            _request(scene.proof)
        )
        command = capture.commands[0]
        assert command.idempotency_key == (
            _expected_completion_key(occurrence, scene.proof)
        )
        assert command.operation_key == occurrence.checkpoints[0].operation_key
        assert command.phase is SidecarPhase.PREPARE
        assert command.kind is SidecarCheckpointKind.COMPLETED
        assert command.evidence == (
            SidecarEvidenceRef(
                ref=scene.proof.proof_id,
                sha256=scene.proof.proof_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=scene.proof.manifest.manifest_id,
                sha256=scene.proof.manifest.manifest_fingerprint,
            ),
            SidecarEvidenceRef(
                ref=scene.proof.manifest.work_plan.plan_id,
                sha256=scene.proof.manifest.work_plan.sha256,
            ),
        )
        assert SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA != (
            "v3.daily-review-sidecar.intent.idempotency.v1"
        )
        assert SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA != (
            "v3.daily-review-sidecar.prepare-effect-proof.fingerprint.v1"
        )
        assert SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX != "drsccik_"
        assert SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX != "drspepp_"


def test_completion_key_is_deterministic_and_reclaim_stable(tmp_path):
    with _prepare_scene(tmp_path, "stable.db") as scene:
        first_capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(first_capture).complete_prepare(
            _request(scene.proof, occurred_at=MID_LEASE)
        )
        second_capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(second_capture).complete_prepare(
            _request(scene.proof, occurred_at=MID_LEASE)
        )
        assert first_capture.commands[0] == second_capture.commands[0]

        _reclaim(scene.store, OWNER_B)
        reclaimed = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(reclaimed).complete_prepare(
            _request(
                scene.proof,
                attempt=2,
                owner=OWNER_B,
                occurred_at=LEASE_UNTIL + MICROSECOND,
            )
        )
        assert result.disposition is COMMITTED
        command = reclaimed.commands[0]
        assert (
            command.idempotency_key == first_capture.commands[0].idempotency_key
        )
        assert command.operation_key == first_capture.commands[0].operation_key
        assert command.expected_attempt_count == 2
        assert command.claim_token == OWNER_B[1]
        assert command.occurred_at == LEASE_UNTIL + MICROSECOND
        assert result.checkpoint.authorized_attempt_count == 2


def test_completion_key_is_distinct_across_intents_and_manifests(tmp_path):
    keys = {}
    with _prepare_scene(tmp_path, "distinct-a.db") as scene:
        occurrence = scene.repository.get("occ-dr-1")
        capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(capture).complete_prepare(
            _request(scene.proof)
        )
        keys[capture.commands[0].idempotency_key] = "intent-1-manifest-1"
        assert capture.commands[0].idempotency_key == (
            _expected_completion_key(occurrence, scene.proof)
        )

    with _prepare_scene(tmp_path, "distinct-b.db", key_prefix="alt") as scene:
        # A different durable INTENT identity (different fixture keys)
        # derives a distinct key even for identical capture scenes.
        capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(capture).complete_prepare(
            _request(scene.proof)
        )
        keys[capture.commands[0].idempotency_key] = "intent-2"

    with _prepare_scene(
        tmp_path, "distinct-c.db", specs={"source-0": None, "source-1": None}
    ) as scene:
        # A different committed manifest/work-plan semantics (the
        # explicit zero-candidate scene) derives a distinct key.
        capture = _RejectedAppendPort(scene.repository)
        SidecarPrepareCompletionService(capture).complete_prepare(
            _request(scene.proof)
        )
        keys[capture.commands[0].idempotency_key] = "zero-candidate"

    # Proof-level durable metadata drift changes the key: the same
    # in-memory INTENT scene proven with a later store-recorded time.
    base = _in_memory_scene()
    later = _in_memory_scene(record_recorded_at=RECORDED_AT + MICROSECOND)
    assert later.proof.proof_id != base.proof.proof_id
    base_port = _CaptureOnlyPort(base.occurrence)
    later_port = _CaptureOnlyPort(later.occurrence)
    SidecarPrepareCompletionService(base_port).complete_prepare(
        _request(base.proof)
    )
    SidecarPrepareCompletionService(later_port).complete_prepare(
        _request(later.proof)
    )
    keys[base_port.commands[0].idempotency_key] = "recorded-1"
    keys[later_port.commands[0].idempotency_key] = "recorded-2"

    assert len(keys) == 5


def test_no_secret_or_proof_fact_is_ever_rendered(tmp_path):
    secret_token = "secret-token-xyz-9f"
    with _prepare_scene(tmp_path, "secrets.db") as scene:
        # The parent's current owner really holds the secret token, so
        # the one append commits while carrying it.
        _reclaim(scene.store, ("worker-secret", secret_token))
        request = _request(
            scene.proof,
            attempt=2,
            occurred_at=LEASE_UNTIL + MICROSECOND,
            claim_token=secret_token,
        )
        assert secret_token not in repr(request)
        port = _HookPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(request)
        assert result.disposition is COMMITTED
        for rendered in (
            repr(result),
            str(result),
            repr(port.commands[0]),
            str(port.commands[0]),
            repr(scene.bundle),
        ):
            assert secret_token not in rendered
            assert "fixture claim" not in rendered
            assert "https://example.test" not in rendered
        assert secret_token not in result.checkpoint.idempotency_key
        for failure_text in (
            SidecarPrepareCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT,
            _ABSENT_TEXT,
            completion_module._UNPROVEN_RECORD_TEXT,
        ):
            assert secret_token not in failure_text
            assert "drspcik_" not in failure_text
        # The canonical completion payload carries only identities and
        # digests, never raw capture bytes or free text.
        occurrence = scene.repository.get("occ-dr-1")
        payload_text = _expected_completion_key(occurrence, scene.proof)
        assert payload_text.startswith("drspcik_")
        assert "fixture claim" not in json.dumps(
            sidecar_prepare_manifest_payload(scene.proof.manifest)
        )


_ABSENT_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no prepare completion can be appended"
)


def test_fixed_failure_texts_are_frozen_secret_safe_categories():
    frozen = {
        _ABSENT_TEXT,
        completion_module._UNPROVEN_RECORD_TEXT,
        SidecarPrepareCompletionCommitUnknown.COMMIT_UNKNOWN_TEXT,
        completion_module._RESULT_CAPABILITY_BIND_TEXT,
        completion_module._RESULT_COPY_FORBIDDEN_TEXT,
        completion_module._RESULT_NOT_SERIALIZABLE_TEXT,
    }
    assert len(frozen) == 6
    for text in frozen:
        assert text == text.strip()
        assert "{" not in text and "}" not in text
        assert SENTINEL_CLAIM not in text
    # The two commit-unknown failures of the prepare family stay
    # distinct names with distinct fixed texts.
    from trader.application import SidecarPrepareCommitUnknown

    assert SidecarPrepareCommitUnknown is not (
        SidecarPrepareCompletionCommitUnknown
    )
    assert SidecarPrepareCommitUnknown.__name__ == "SidecarPrepareCommitUnknown"


# -- 11. request and result construction matrix -------------------------------------


class _IntSub(int):
    pass


class _DateTimeSub(datetime):
    pass


def test_request_contract_is_frozen_bounded_and_secret_safe(tmp_path):
    with _prepare_scene(tmp_path, "request.db") as scene:
        request = _request(scene.proof)
        assert request.proof is scene.proof
        assert request.expected_attempt_count == 1
        assert request.occurred_at == MID_LEASE
        assert request.claim_token == OWNER_A[1]
        rendered = repr(request)
        assert OWNER_A[1] not in rendered
        assert "proof=" in rendered
        names = [field.name for field in dataclasses.fields(request)]
        assert names == [
            "proof",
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
        ({"occurred_at": datetime(2026, 10, 5, 12, 0)}, "UTC-aware datetime"),
        ({"claim_token": ""}, "bounded non-empty text"),
        ({"claim_token": _StrSub("token-a")}, "bounded non-empty text"),
        ({"claim_token": None}, "bounded non-empty text"),
        ({"claim_token": "x" * 257}, "bounded non-empty text"),
    ],
)
def test_request_rejects_malformed_inputs_with_fixed_text(
    tmp_path, kwargs, message
):
    with _prepare_scene(tmp_path, "request-matrix.db") as scene:
        with pytest.raises(ValueError, match=message) as excinfo:
            _request(scene.proof, **kwargs)
        assert excinfo.value.__cause__ is None


def test_request_rejects_datetime_subclass_and_non_utc_zone(tmp_path):
    with _prepare_scene(tmp_path, "request-dt.db") as scene:
        with pytest.raises(ValueError, match="UTC-aware datetime"):
            _request(
                scene.proof,
                occurred_at=_DateTimeSub(2026, 10, 5, 12, 30, tzinfo=UTC),
            )
        shanghai = timezone(timedelta(hours=8))
        with pytest.raises(ValueError, match="UTC-aware datetime"):
            _request(scene.proof, occurred_at=MID_LEASE.astimezone(shanghai))


def _projection_for(store, occurrence_id="occ-dr-1"):
    return project_daily_review_sidecar_continuation(
        store.sidecar_repository().get(occurrence_id)
    )


def test_result_direct_construction_committed_matrix(tmp_path):
    with _prepare_scene(tmp_path, "matrix.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        assert eligible.checkpoint_count == 1
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        record = result.checkpoint
        assert result.disposition is COMMITTED

        # The service-minted capability proves the exact semantics and
        # is one-object bound, so each original result keeps
        # revalidating as a no-op while any reconstruction carrying the
        # copied capability rejects (proved further below).
        result.__post_init__()
        repeated = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        assert repeated.disposition is COMMITTED
        assert repeated.projection.checkpoint_count == 2
        repeated.__post_init__()
        with pytest.raises(ValueError, match="bound to exactly one"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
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
                    "proof": scene.proof,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": None,
                },
                "exactly one checkpoint record",
            ),
            (
                {
                    "occurrence_id": "occ-dr-2",
                    "proof": scene.proof,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": record,
                    "_mint": result._mint,
                },
                "proof's exact occurrence",
            ),
            (
                {
                    "occurrence_id": "occ-dr-1",
                    "proof": scene.proof,
                    "disposition": ALREADY_ADVANCED,
                    "projection": repeated.projection,
                    "checkpoint": record,
                },
                "only the committed disposition",
            ),
            (
                {
                    "occurrence_id": "occ-dr-1",
                    "proof": scene.proof,
                    "disposition": COMMITTED,
                    "projection": repeated.projection,
                    "checkpoint": repository.get("occ-dr-1").checkpoints[0],
                },
                "exact sequence-2",
            ),
            (
                {
                    "occurrence_id": _StrSub("occ-dr-1"),
                    "proof": scene.proof,
                    "disposition": COMMITTED,
                    "projection": eligible,
                    "checkpoint": record,
                },
                "bounded non-empty text",
            ),
        ):
            with pytest.raises(ValueError, match=message):
                SidecarPrepareCompletionResult(**kwargs)

        # A later durable prefix is advancement and never accompanies
        # committed: after a sequence-3 append, even the original
        # result's own capability cannot carry the advanced cell.
        repository.append_checkpoint(
            _repo_command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.INTENT,
                key="fx-k-3",
                operation="fx-op-spawn",
                predecessor=repository.get("occ-dr-1")
                .checkpoints[-1]
                .checkpoint_id,
                evidence=_evidence("fx-3"),
            )
        )
        advanced = _projection_for(scene.store)
        assert advanced.checkpoint_count == 3
        with pytest.raises(
            ValueError, match="never accompanies committed"
        ):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=COMMITTED,
                projection=advanced,
                checkpoint=record,
                _mint=result._mint,
            )


def test_result_committed_rejects_foreign_proof_and_earlier_cell(tmp_path):
    with _prepare_scene(tmp_path, "matrix-proof.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        record = result.checkpoint
        # A genuine proof over a different committed manifest cannot
        # ride a committed result minted from the first proof's
        # manifest: its intent binding, evidence, and key identity all
        # differ, and the first differing gate rejects it.
        other = _in_memory_scene(specs={"source-0": _ready_candidate("cand-9")})
        with pytest.raises(ValueError, match="sequence-1 predecessor"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=other.proof,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
                _mint=result._mint,
            )
        with _plain_store(tmp_path, "matrix-empty.db", chain=0) as store:
            empty = _projection_for(store)
            with pytest.raises(ValueError, match="completion-eligible cell"):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=empty,
                    checkpoint=record,
                    _mint=result._mint,
                )


def test_committed_result_rejects_same_shape_identity_replacement(tmp_path):
    # The record value class does not re-derive the persistence
    # fingerprint/id, so a well-shaped replaced identity still
    # constructs as a record — only the service-minted result
    # capability proves the exact minted completion identity.
    with _prepare_scene(tmp_path, "forge-key.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        record = result.checkpoint
        tampered_identities = (
            dataclasses.replace(
                record,
                idempotency_key="drspcik_" + "9" * 64,
            ),
            dataclasses.replace(
                record,
                semantic_fingerprint="9" * 64,
            ),
            dataclasses.replace(
                record,
                checkpoint_id="drscp_" + "9" * 64,
            ),
            dataclasses.replace(
                record,
                operation_key="drsiop_" + "9" * 64,
            ),
            dataclasses.replace(
                record,
                authorized_attempt_count=2,
            ),
            dataclasses.replace(
                record,
                occurred_at=LATER_THAN_MID_LEASE,
            ),
            dataclasses.replace(
                record,
                evidence=(
                    SidecarEvidenceRef(ref="drspcik_" + "9" * 64, sha256="9" * 64),
                ),
            ),
            dataclasses.replace(
                record,
                evidence=record.evidence[:2],
            ),
            dataclasses.replace(
                record,
                evidence=tuple(reversed(record.evidence)),
            ),
        )
        # Duplication is unconstructable even at the value layer: the
        # frozen record shape forbids a repeated evidence ref outright.
        with pytest.raises(ValueError, match="evidence refs must not repeat"):
            dataclasses.replace(
                record,
                evidence=record.evidence + record.evidence[:1],
            )
        for tampered in tampered_identities:
            # Neither bare construction nor the genuine capability of
            # the untampered result can carry a swapped identity.
            with pytest.raises(ValueError):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=tampered,
                )
            with pytest.raises(ValueError):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=tampered,
                    _mint=result._mint,
                )
        # The pure identity swaps pass every other binding and are
        # rejected by the capability binding itself.
        for tampered in tampered_identities[:3]:
            with pytest.raises(
                ValueError, match="minted only by the completion service"
            ):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=tampered,
                    _mint=result._mint,
                )


class _DuckResultMint:
    """Duck-typed result capability carrying the same method name."""

    def proves(self, result_fingerprint: str) -> bool:
        return True


class _ResultMintSub(completion_module._ResultMint):
    """Subclass capability: rejected by the exact-type check."""


def test_committed_result_capability_rejects_copy_subclass_and_duck(
    tmp_path,
):
    with _prepare_scene(tmp_path, "forge-capability.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        record = result.checkpoint
        assert result._mint.proves(
            completion_module._result_fingerprint(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
            )
        )
        # The capability is one-object bound to exactly the original
        # service-minted result.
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
                ValueError, match="minted only by the completion service"
            ):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=record,
                    _mint=bad_mint,
                )
        sub = _ResultMintSub(
            completion_module._RESULT_MINT_TOKEN,
            result_fingerprint=completion_module._result_fingerprint(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
            ),
        )
        with pytest.raises(
            ValueError, match="minted only by the completion service"
        ):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
                _mint=sub,
            )
        # A genuine capability of one committed result cannot mint a
        # different committed result: another store's exact completion
        # carries a distinct record identity and proof binding, so
        # neither capability pairing can carry it.
        with _prepare_scene(
            tmp_path, "forge-capability-b.db", key_prefix="alt"
        ) as second:
            second_result = SidecarPrepareCompletionService(
                second.repository
            ).complete_prepare(_request(second.proof))
            assert second_result.disposition is COMMITTED
            assert second_result.checkpoint != record
            for mint in (result._mint, second_result._mint):
                with pytest.raises(ValueError):
                    SidecarPrepareCompletionResult(
                        occurrence_id="occ-dr-1",
                        proof=scene.proof,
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
    with _prepare_scene(tmp_path, "forge-clone.db") as scene:
        repository = scene.repository
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        assert result.disposition is COMMITTED

        # An exact-field direct clone replaying the original capability.
        with pytest.raises(ValueError) as excinfo:
            SidecarPrepareCompletionResult(
                occurrence_id=result.occurrence_id,
                proof=result.proof,
                disposition=result.disposition,
                projection=result.projection,
                checkpoint=result.checkpoint,
                _mint=result._mint,
            )
        assert (
            str(excinfo.value)
            == completion_module._RESULT_CAPABILITY_BIND_TEXT
        )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True

        # dataclasses.replace re-runs construction with the copied
        # capability and rejects identically.
        with pytest.raises(ValueError, match="bound to exactly one"):
            dataclasses.replace(result)

        # Shallow and deep copies of the committed result reject
        # immediately — before any second authority-bearing object
        # exists, never only at a later optional revalidation.
        for copier in (copy.copy, copy.deepcopy):
            with pytest.raises(ValueError) as copy_exc:
                copier(result)
            assert (
                str(copy_exc.value)
                == completion_module._RESULT_COPY_FORBIDDEN_TEXT
            )
            assert copy_exc.value.__cause__ is None
            assert copy_exc.value.__suppress_context__ is True

        # Pickle/reduce-style reconstruction rejects immediately.
        for reducer in (
            pickle.dumps,
            lambda value: pickle.dumps(value, protocol=2),
            lambda value: value.__reduce__(),
        ):
            with pytest.raises(ValueError) as reduce_exc:
                reducer(result)
            assert (
                str(reduce_exc.value)
                == completion_module._RESULT_NOT_SERIALIZABLE_TEXT
            )

        # The capability itself refuses copying just the same.
        for copier in (copy.copy, copy.deepcopy):
            with pytest.raises(ValueError, match="not serializable"):
                copier(result._mint)

        # Harmless zero-write results stay freely copyable: they carry
        # no checkpoint, capability, or authority.
        eligible = _projection_for(scene.store)
        zero_write = SidecarPrepareCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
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


def test_zero_write_result_binds_the_proof_occurrence(tmp_path):
    with _prepare_scene(tmp_path, "matrix-cross.db", status="scheduled") as (
        scene
    ):
        scheduled = _projection_for(scene.store)
        assert SidecarPrepareCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=OWNERSHIP_REQUIRED,
            projection=scheduled,
            checkpoint=None,
        )
        for disposition in (
            OWNERSHIP_REQUIRED,
            MISMATCH,
            NOT_AT_PREPARE,
            TERMINAL_PARENT,
        ):
            with pytest.raises(ValueError, match="proof's exact occurrence"):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-2",
                    proof=scene.proof,
                    disposition=disposition,
                    projection=scheduled,
                    checkpoint=None,
                )
        with pytest.raises(ValueError, match="proof's exact occurrence"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=_in_memory_scene(occurrence_id="occ-dr-2").proof,
                disposition=MISMATCH,
                projection=scheduled,
                checkpoint=None,
            )


def test_result_zero_write_disposition_matrix(tmp_path):
    with _prepare_scene(tmp_path, "matrix-zero.db", status="scheduled") as (
        scene
    ):
        scheduled = _projection_for(scene.store)
        assert scheduled.parent_status is JobStatus.SCHEDULED
        assert SidecarPrepareCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=OWNERSHIP_REQUIRED,
            projection=scheduled,
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="terminal parent"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=TERMINAL_PARENT,
                projection=scheduled,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="before the sequence-1"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=NOT_AT_PREPARE,
                projection=scheduled,
                checkpoint=None,
            )
        # A mismatch carries any truthful current cell.
        assert SidecarPrepareCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=MISMATCH,
            projection=scheduled,
            checkpoint=None,
        )

    with _prepare_scene(tmp_path, "matrix-fence.db") as scene:
        fence = _projection_for(scene.store)
        assert fence.parent_status is JobStatus.RUNNING
        port = _RejectedAppendPort(scene.repository)
        result = SidecarPrepareCompletionService(port).complete_prepare(
            _request(scene.proof)
        )
        assert result.disposition is FENCE_REJECTED
        assert result.projection == fence
        assert SidecarPrepareCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=FENCE_REJECTED,
            projection=fence,
            checkpoint=None,
        )
        for disposition in (
            NOT_AT_PREPARE,
            ALREADY_ADVANCED,
            STATE_CHANGED,
            TERMINAL_PARENT,
        ):
            with pytest.raises(ValueError):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=disposition,
                    projection=fence,
                    checkpoint=None,
                )

    with _prepare_scene(tmp_path, "matrix-advanced.db", chain=3) as scene:
        advanced = _projection_for(scene.store)
        assert advanced.checkpoint_count == 3
        for disposition in (ALREADY_ADVANCED, STATE_CHANGED):
            assert SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=disposition,
                projection=advanced,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="before the sequence-1"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=NOT_AT_PREPARE,
                projection=advanced,
                checkpoint=None,
            )

    with _plain_store(tmp_path, "matrix-empty2.db", chain=0) as store:
        empty = _projection_for(store)
        shared = _shared_in_memory_proof()
        assert SidecarPrepareCompletionResult(
            occurrence_id="occ-dr-1",
            proof=shared,
            disposition=NOT_AT_PREPARE,
            projection=empty,
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="sequence-2 boundary or later"):
            SidecarPrepareCompletionResult(
                occurrence_id="occ-dr-1",
                proof=shared,
                disposition=ALREADY_ADVANCED,
                projection=empty,
                checkpoint=None,
            )


def _shared_in_memory_proof():
    """One genuine proof over an in-memory scene (cached per run)."""

    cache = _shared_in_memory_proof.__dict__.setdefault("_cache", {})
    if "proof" not in cache:
        cache["proof"] = _in_memory_scene().proof
    return cache["proof"]


def test_result_rejects_foreign_records_and_values(tmp_path):
    with _prepare_scene(tmp_path, "foreign.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(_request(scene.proof))
        record = result.checkpoint
        names = [field.name for field in dataclasses.fields(result)]
        assert names == [
            "occurrence_id",
            "proof",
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
        assert representation.startswith("SidecarPrepareCompletionResult(")
        assert "_mint" not in representation
        assert "ResultMint" not in representation
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            result.occurrence_id = "occ-dr-2"
        # A foreign completed record from another durable INTENT cannot
        # ride a committed result.
        with _prepare_scene(
            tmp_path, "foreign-b.db", key_prefix="alt"
        ) as other:
            other_record = SidecarPrepareCompletionService(
                other.repository
            ).complete_prepare(_request(other.proof)).checkpoint
            assert other_record.occurrence_id == "occ-dr-1"
            assert other_record.checkpoint_id != record.checkpoint_id
            with pytest.raises(ValueError, match="sequence-1 predecessor"):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=other_record,
                )
        for malformed in (_StrSub("occ-dr-1"), "", "   ", "x" * 257, 123):
            with pytest.raises(ValueError, match="bounded non-empty text"):
                SidecarPrepareCompletionResult(
                    occurrence_id=malformed,
                    proof=scene.proof,
                    disposition=MISMATCH,
                    projection=eligible,
                    checkpoint=None,
                )
        for bad_disposition in ("committed", None, True):
            with pytest.raises(ValueError, match="member"):
                SidecarPrepareCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=bad_disposition,
                    projection=eligible,
                    checkpoint=None,
                )


# -- 12. closed source and import surface -------------------------------------------


def test_module_import_surface_is_closed():
    source_path = Path(completion_module.__file__)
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
        "trader.application.sidecar_prepare_effect_proof",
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
        "get_prepare_manifest",
    ):
        assert forbidden not in source, forbidden


def test_module_performs_no_phase_effect_intent_or_retry_construct():
    tree = ast.parse(
        Path(completion_module.__file__).read_text(encoding="utf-8")
    )
    append_calls = 0
    get_calls = 0
    command_constructions = 0
    proof_constructions = 0
    handoff_calls = 0
    result_capability_constructions = 0
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "INTENT"
            assert node.attr != "FINALIZE"
            assert node.attr != "SPAWN"
            assert node.attr != "COLLECT"
            assert node.attr != "register"
            assert node.attr != "sleep"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id == "SidecarCheckpointCommand":
                    command_constructions += 1
                if node.func.id == "SidecarPrepareEffectProof":
                    proof_constructions += 1
                if node.func.id == "_validate_genuine_prepare_effect_proof":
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
                }, node.func.attr
                assert not node.func.attr.startswith("spawn"), node.func.attr
            if isinstance(node, ast.Attribute):
                assert node.attr != "environ", node.attr
            if isinstance(node, ast.Name):
                assert node.id != "os", node.id
    assert append_calls == 1
    assert get_calls == 2
    assert command_constructions == 1
    assert proof_constructions == 0
    assert handoff_calls >= 3
    # The committed-result capability is minted at exactly one site.
    assert result_capability_constructions == 1


def test_module_names_no_later_phase_or_production_authority():
    tree = ast.parse(Path(completion_module.__file__).read_text(encoding="utf-8"))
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
        "spawn",
        "finalize",
        "finalization",
        "fairness",
        "capacity",
        "delivery",
        "product_control",
        "reconcile_adjudication",
        "strategy",
        "risk",
        "approval",
        "trading",
        "scheduler",
        "network",
        "provider",
        "backend",
        "filesystem",
    ):
        assert later_authority not in identifiers, later_authority


def test_request_exposes_no_policy_or_capability_fields():
    names = {
        field.name for field in dataclasses.fields(CompleteSidecarPrepareRequest)
    }
    assert names == {
        "proof",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
    }


def test_public_exports_are_available_from_trader_application():
    import trader.application as package

    for name in (
        "SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA",
        "CompleteSidecarPrepareRequest",
        "SidecarPrepareCompletionCommitUnknown",
        "SidecarPrepareCompletionDisposition",
        "SidecarPrepareCompletionPort",
        "SidecarPrepareCompletionResult",
        "SidecarPrepareCompletionService",
    ):
        assert name in package.__all__
        assert getattr(package, name) is not None
    assert getattr(package, "CompleteSidecarPrepareRequest") is (
        getattr(completion_module, "CompleteSidecarPrepareRequest")
    )
    # The genuine-proof handoff stays module-private: no public proof
    # constructor or validator is added to the package surface.
    assert "_validate_genuine_prepare_effect_proof" not in package.__all__
    assert not hasattr(package, "_validate_genuine_prepare_effect_proof")
    # No SPAWN/next-phase surface is added.
    # V3-04V3c4c2 landed the one inventory-gated completion request;
    # every other future-slice name stays absent.
    for later_surface in (
        "SidecarSpawnIntentRequest",
        "SidecarSpawnIssuanceService",
        "SidecarPrepareCompletionStore",
        "SidecarPrepareCompletionRepository",
    ):
        assert not hasattr(package, later_surface)
