"""Hermetic V3-04V3b2b proof-gated COLLECT completion tests.

Every test runs against either an explicit isolated temporary V3 store
under ``tmp_path`` (never the live DB) or exact in-memory strict value
scenes, and proves the one-step application completion service against
the real V3-04V1 repository, the V3-04V3a projector, and genuine
V3-04V3b2a proofs minted by the real verifier: the full prefix/parent
status matrix, the complete durable proof-binding re-proof, fake and
tampered proof rejection before any port call, the exact ownership/
attempt/lease/deadline fences, deterministic TOCTOU hooks between the
strict read and the one append, genuine two-connection threaded races,
repository exact replay, commit-uncertainty resolution including the
exact original slot after a later sequence-7 append, corruption and
unavailability fail-closed behavior, the domain-separated deterministic
completion identity, the strict request/result contracts, and the
closed source/import surface. No real provider, network, credential,
filesystem-under-test, Agent, backend, runtime, V2, or production
surface is touched.
"""

import ast
import contextlib
import dataclasses
import hashlib
import json
import sqlite3
import threading
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.application.sidecar_collect_completion as completion_module
import trader.application.sidecar_collect_effect_proof as proof_module
from trader.agents.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    Usage,
    ValidationState,
)
from trader.agents.gateway import GatewayOutcome, GatewayReason
from trader.application import (
    SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION,
    SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION,
    CompleteSidecarCollectRequest,
    SidecarCollectCommitUnknown,
    SidecarCollectCompletionDisposition,
    SidecarCollectCompletionResult,
    SidecarCollectCompletionService,
    SidecarCollectPublicationVerifier,
    SidecarCollectReceiptFact,
    SidecarPhaseEffectProof,
    SidecarPhaseEffectProofRejection,
    SidecarPhaseEffectVerifierIdentity,
    VerifySidecarCollectEffectRequest,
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
    project_daily_review_sidecar_continuation,
)
from trader.persistence import AgentAcceptanceReceipt, CandidateStore
from trader.persistence.agent_publication import (
    AgentPublicationCommit,
    AgentPublicationRecord,
    AgentPublicationSourceBinding,
    AgentPublicationState,
    build_publication_intent,
    derive_publication_target_identity,
)
from trader.persistence.agent_receipt import (
    agent_acceptance_semantic_fingerprint,
    derive_agent_acceptance_receipt_id,
)
from trader.persistence.errors import (
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarOccurrenceCorruption,
    SidecarStoreError,
)

NOW = datetime(2026, 9, 28, 10, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
DEADLINE = NOW + timedelta(hours=4)
CLAIMED_AT = NOW + timedelta(minutes=6)
LEASE_UNTIL = NOW + timedelta(hours=1)
MID_LEASE = NOW + timedelta(minutes=30)
MICROSECOND = timedelta(microseconds=1)
LATER_THAN_MID_LEASE = MID_LEASE + timedelta(seconds=1)
RESULT_STARTED = NOW + timedelta(minutes=1)
RESULT_FINISHED = NOW + timedelta(minutes=2)
CHECKED_AT = RESULT_FINISHED + timedelta(seconds=30)
RECORDED_AT = CLAIMED_AT - timedelta(minutes=1)
PREPARED_AT = CLAIMED_AT + timedelta(minutes=5)
COMMITTED_AT = CLAIMED_AT + timedelta(minutes=10)
SHA_A = "a" * 64
PARENT_FINGERPRINT = "e" * 64
ROOT_IDENTITY = "c:/isolated/secret-root-xyz"
RESOLVED_ROOT = "C:/isolated/secret-root-xyz"
ROOT_DEVICE = 1001
ROOT_INODE = 2002
NONCE = "abcdef0123456789abcdef0123456789"
OUTPUT_DIGITS = "123456789abcdef0"
OWNER_A = ("worker-a", "token-a")
OWNER_B = ("worker-b", "token-b")
ERROR = ErrorClassification(
    error_class=ErrorClass.DETERMINISTIC, error_scope=ErrorScope.OCCURRENCE
)
DEADLINE_ERROR = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)
COMMITTED = SidecarCollectCompletionDisposition.COMMITTED
MISMATCH = SidecarCollectCompletionDisposition.PROOF_OR_STATE_MISMATCH
NOT_AT_COLLECT = SidecarCollectCompletionDisposition.NOT_AT_COLLECT_INTENT
ALREADY_ADVANCED = SidecarCollectCompletionDisposition.ALREADY_ADVANCED
OWNERSHIP_REQUIRED = (
    SidecarCollectCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED
)
TERMINAL_PARENT = SidecarCollectCompletionDisposition.TERMINAL_PARENT
FENCE_REJECTED = (
    SidecarCollectCompletionDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
)
STATE_CHANGED = SidecarCollectCompletionDisposition.CURRENT_STATE_CHANGED


# -- agent receipt / publication fixtures (genuine proof inputs) ---------------


def _task(task_id: str, output_count: int) -> AgentTask:
    return AgentTask(
        contract_version=AGENT_CONTRACT_VERSION,
        identity=TaskIdentity(
            task_id=task_id,
            task_type="daily_review_judge",
            subject_id="occ-dr-1",
        ),
        model_request=ModelRequest(
            primary=ModelIdentity(provider="openclaw", model="glm-4.7"),
        ),
        input_refs=(ArtifactRef(ref="urn:agent:input-1", sha256="1" * 64),),
        created_at=NOW,
        decision_cutoff=NOW + timedelta(minutes=30),
        deadline=NOW + timedelta(hours=2),
        tool_policy=ToolPolicy(capabilities=(ToolCapability.WEB_SEARCH,)),
        output_schema=SchemaIdentity(
            name="judge-verdict", version=1, sha256="2" * 64
        ),
        expected_provenance=ExpectedProvenance(
            invocation_id=f"inv-{task_id}",
            prompt=ArtifactRef(ref="urn:agent:prompt", sha256="3" * 64),
            code_revision="4" * 40,
        ),
    )


def _receipt(*, task_id: str, output_count: int):
    task = _task(task_id, output_count)
    outputs = tuple(
        ArtifactRef(
            ref=f"urn:agent:output-{task_id}-{index}",
            sha256=OUTPUT_DIGITS[index % 16] * 64,
        )
        for index in range(output_count)
    )
    result = AgentResult(
        contract_version=AGENT_CONTRACT_VERSION,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=RESULT_STARTED,
        finished_at=RESULT_FINISHED,
        validation_state=ValidationState.UNVALIDATED,
        errors=(),
        fallback_evidence=FallbackEvidence(layer=FallbackLayer.NONE),
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=task.model_request.primary,
            effective=task.model_request.primary,
            execution=ArtifactRef(ref="urn:agent:execution", sha256="5" * 64),
        ),
        outputs=tuple(
            OutputArtifact(schema=task.output_schema, artifact=artifact)
            for artifact in outputs
        ),
        usage=Usage(input_tokens=100, output_tokens=200),
    )
    fingerprint = agent_acceptance_semantic_fingerprint(task, result, CHECKED_AT)
    key = f"acceptance-secret-key-{task_id}"
    return AgentAcceptanceReceipt(
        receipt_schema_version=1,
        receipt_id=derive_agent_acceptance_receipt_id(key, fingerprint),
        idempotency_key=key,
        semantic_fingerprint=fingerprint,
        task=task,
        result=result,
        output_schema=task.output_schema,
        outputs=outputs,
        checked_at=CHECKED_AT,
        recorded_at=RECORDED_AT,
    )


def _publication(
    receipt,
    output_index: int,
    *,
    key: str,
    target_path: str,
    target_bytes: int = 2048,
):
    intent = build_publication_intent(
        idempotency_key=key,
        receipt=receipt,
        sources=tuple(
            AgentPublicationSourceBinding(
                output_ref=output.ref,
                source_path=f"staging/secret-source-{index}.json",
            )
            for index, output in enumerate(receipt.outputs)
        ),
        selected_output_ref=receipt.outputs[output_index].ref,
        root_identity=ROOT_IDENTITY,
        resolved_root=RESOLVED_ROOT,
        root_device=ROOT_DEVICE,
        root_inode=ROOT_INODE,
        target_path=target_path,
        nonce=NONCE,
        prepared_at=PREPARED_AT,
    )
    return AgentPublicationRecord(
        publication_id=intent.publication_id,
        state=AgentPublicationState.COMMITTED,
        intent=intent,
        commit=AgentPublicationCommit(
            commit_schema_version=1,
            publication_id=intent.publication_id,
            intent_fingerprint=intent.semantic_fingerprint,
            receipt_id=intent.receipt_id,
            receipt_fingerprint=intent.receipt_fingerprint,
            selected_output_ref=intent.selected_output_ref,
            selected_output_sha256=intent.selected_output_sha256,
            root_identity=intent.root_identity,
            target_identity=derive_publication_target_identity(
                intent.root_identity, intent.target_path
            ),
            target_bytes=target_bytes,
            target_device=3003,
            target_inode=4004,
            committed_at=COMMITTED_AT,
        ),
    )


def _publications_for(output_counts, *, target_bytes: int = 2048):
    receipts = tuple(
        _receipt(task_id=f"task-collect-{index}", output_count=count)
        for index, count in enumerate(output_counts)
    )
    publications = []
    for receipt in receipts:
        task_id = receipt.task.identity.task_id
        publications.extend(
            _publication(
                receipt,
                index,
                key=f"pub-secret-key-{task_id}-{index}",
                target_path=f"published/{task_id}-{index}.json",
                target_bytes=target_bytes,
            )
            for index in range(len(receipt.outputs))
        )
    evidence = tuple(
        SidecarEvidenceRef(
            ref=receipt.receipt_id, sha256=receipt.semantic_fingerprint
        )
        for receipt in receipts
    )
    return SimpleNamespace(
        receipts=receipts,
        publications=tuple(publications),
        evidence=evidence,
    )


class FakeSource:
    """In-memory double of the narrow read-only proof-source Protocol."""

    def __init__(self, *, occurrences=(), receipts=(), publications=()) -> None:
        self._occurrences = {
            occurrence.occurrence_id: occurrence for occurrence in occurrences
        }
        self._receipts = {receipt.receipt_id: receipt for receipt in receipts}
        listings: dict[str, list] = {}
        for record in publications:
            listings.setdefault(record.intent.receipt_id, []).append(record)
        self._listings = {
            receipt_id: tuple(rows) for receipt_id, rows in listings.items()
        }

    def get_occurrence(self, occurrence_id: str):
        return self._occurrences.get(occurrence_id)

    def get_acceptance_receipt(self, receipt_id: str):
        return self._receipts.get(receipt_id)

    def get_publications_for_receipt(self, receipt_id: str):
        return self._listings.get(receipt_id, ())


def _verify_request_for(occurrence: DailyReviewSidecarOccurrence):
    intent = occurrence.checkpoints[4]
    return VerifySidecarCollectEffectRequest(
        proof_contract_version=SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION,
        verifier_identity=(
            SidecarPhaseEffectVerifierIdentity.COLLECT_C2A_C2B_PUBLICATIONS
        ),
        verifier_version=SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION,
        occurrence_id=occurrence.occurrence_id,
        parent_job_identity=occurrence.parent_job.identity,
        parent_job_fingerprint=occurrence.parent_job_fingerprint,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
        phase=SidecarPhase.COLLECT,
        intent_idempotency_key=intent.idempotency_key,
        operation_key=intent.operation_key,
        evidence=intent.evidence,
    )


def _mint_proof(occurrence, scene) -> SidecarPhaseEffectProof:
    source = FakeSource(
        occurrences=(occurrence,),
        receipts=scene.receipts,
        publications=scene.publications,
    )
    return SidecarCollectPublicationVerifier(
        source
    ).verify_collect_effect(_verify_request_for(occurrence))


# -- isolated store fixtures ---------------------------------------------------


def _open(tmp_path, name: str) -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _sidecar_job(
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
    occurrence_id: str = "occ-dr-1",
    evidence: tuple[SidecarEvidenceRef, ...] | None = None,
    occurred_at: datetime = CLAIMED_AT,
    attempt: int = 1,
    claim_token: str = OWNER_A[1],
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=occurrence_id,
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
    start: int = 1,
    key_prefix: str = "fx",
    intent_evidence: tuple[SidecarEvidenceRef, ...] | None = None,
) -> None:
    """Append boundaries ``start..count`` through the repository itself.

    Test-only chain fixtures: hand-rolled keys unrelated to the
    service's derivation, exactly like the V3-04V1 repository tests.
    The sequence-5 COLLECT INTENT carries the receipt evidence the
    genuine proof binds when ``intent_evidence`` is supplied.
    """

    sidecar = store.sidecar_repository()
    predecessor = (
        None
        if start == 1
        else sidecar.get("occ-dr-1").checkpoints[start - 2].checkpoint_id
    )
    for index in range(start, count + 1):
        phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[index - 1]
        evidence = (
            intent_evidence
            if index == 5 and intent_evidence is not None
            else _evidence(f"{key_prefix}-{index}")
        )
        record = sidecar.append_checkpoint(
            _repo_command(
                phase,
                kind,
                key=f"{key_prefix}-k-{index}",
                operation=f"{key_prefix}-op-{phase.value}",
                predecessor=predecessor,
                evidence=evidence,
            )
        )
        predecessor = record.checkpoint_id


@contextlib.contextmanager
def _collect_scene(
    tmp_path,
    name: str,
    *,
    chain: int = 5,
    status: str = "running",
    output_counts: tuple[int, ...] = (1,),
    target_bytes: int = 2048,
    key_prefix: str = "fx",
):
    """One isolated real-store occurrence whose prefix-5 intent is proven.

    The scene mints one genuine V3-04V3b2a proof over the durable
    occurrence (through the in-memory read-only proof source double)
    before any advancement or status fixture is applied, so the
    returned proof is always bound to the exact durable sequence-5
    COLLECT INTENT. ``chain > 5`` extends the durable chain past the
    proven INTENT with foreign fixture rows.
    """

    store = _open(tmp_path, name)
    try:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store)
        scene = _publications_for(output_counts, target_bytes=target_bytes)
        _append_fixture_chain(
            store, 5, key_prefix=key_prefix, intent_evidence=scene.evidence
        )
        repository = store.sidecar_repository()
        occurrence = repository.get("occ-dr-1")
        proof = _mint_proof(occurrence, scene)
        if chain > 5:
            _append_fixture_chain(store, chain, start=6, key_prefix=key_prefix)
        elif status != "running":
            _STATUS_SETUPS[status](store)
        yield SimpleNamespace(
            store=store,
            repository=repository,
            proof=proof,
            scene=scene,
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

    The same parent identity as ``_collect_scene`` so a genuine proof
    minted elsewhere binds this occurrence's parent; the checkpoint
    prefix never reaches the sequence-5 boundary here.
    """

    store = _open(tmp_path, name)
    try:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store)
        _append_fixture_chain(store, chain)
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
) -> CompleteSidecarCollectRequest:
    """Build one request; ``claim_token`` overrides ``owner[1]`` verbatim."""

    return CompleteSidecarCollectRequest(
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


class _RivalRowsOnReadPort(_HookPort):
    """Rival rows land on the service's resolution read.

    ``first`` selects what the rival connection appends before the
    second ``get``: a foreign sequence-6 completion, or nothing (the
    service's own committed completion already stands). Either way a
    sequence-7 FINALIZE INTENT then advances the chain head.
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
                    intent = chain[4]
                    repo.append_checkpoint(
                        _repo_command(
                            SidecarPhase.COLLECT,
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
                        SidecarPhase.FINALIZE,
                        SidecarCheckpointKind.INTENT,
                        key="rival-finalize-key",
                        operation="rival-op-finalize",
                        predecessor=head.checkpoint_id,
                        evidence=_evidence("rival-finalize"),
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
    with _collect_scene(tmp_path, name) as scene:
        repository = scene.repository
        intent = repository.get("occ-dr-1").checkpoints[4]
        port = _HookPort(repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is COMMITTED
        assert result.occurrence_id == "occ-dr-1"
        assert result.proof is scene.proof
        assert result.projection.checkpoint_count == 5
        assert result.projection.parent_status is JobStatus.RUNNING
        record = result.checkpoint
        assert record is not None
        assert record.sequence == 6
        assert record.phase is SidecarPhase.COLLECT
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
        )
        assert _is_hex_key(
            record.idempotency_key,
            SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
        )
        assert port.get_calls == 1
        assert port.append_calls == 1
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 6
        assert rows[-1] == (
            6,
            "collect",
            "completed",
            record.idempotency_key,
            intent.operation_key,
        )

        # The repeated identical call proves the same exact committed
        # record with zero further appends and never duplicates slot 6.
        second_port = _HookPort(repository)
        second = SidecarCollectCompletionService(second_port).complete_collect(
            _request(scene.proof)
        )
        assert second.disposition is COMMITTED
        assert second.checkpoint == record
        assert second.checkpoint.checkpoint_id == record.checkpoint_id
        assert second.projection.checkpoint_count == 6
        assert second_port.get_calls == 1
        assert second_port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 6


def test_real_repository_satisfies_the_port_surface(tmp_path):
    with _collect_scene(tmp_path, "protocol.db") as scene:
        repository = scene.repository
        assert callable(repository.get)
        assert callable(repository.append_checkpoint)
        result = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
        assert result.disposition is COMMITTED


def test_repository_exact_replay_returns_the_one_record(tmp_path):
    name = "replay.db"
    with _collect_scene(tmp_path, name) as scene:
        repository = scene.repository
        first = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
        assert first.disposition is COMMITTED

        # Slot 6 already proves this request's exact minted record at
        # the initial read, so no second append is ever attempted and
        # the one exact committed record is returned again.
        port = _HookPort(repository)
        second = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert second.disposition is COMMITTED
        assert second.checkpoint == first.checkpoint
        assert port.append_calls == 0
        assert port.get_calls == 1
        assert len(_checkpoint_rows(tmp_path / name)) == 6
        # The service-minted result remains construction-valid under
        # exact replay.
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=COMMITTED,
            projection=second.projection,
            checkpoint=second.checkpoint,
            _mint=second._mint,
        )


# -- 2. fake proofs reject before any port call ---------------------------------


def test_request_rejects_non_proof_values_with_fixed_text(tmp_path):
    with _collect_scene(tmp_path, "fake-proof.db") as scene:
        proof = scene.proof
        for bad in (
            None,
            True,
            {"proof_id": proof.proof_id},
            (proof.proof_id,),
            "proof",
            0,
            GatewayOutcome(reason=GatewayReason.BACKEND_ERROR),
            scene.scene.receipts[0].result,
            ArtifactRef(ref="urn:agent:route-only", sha256="7" * 64),
            scene.repository.get("occ-dr-1"),
        ):
            with pytest.raises(ValueError, match="must be a"):
                _request(bad)


class _ProofSub(SidecarPhaseEffectProof):
    """Subclass proof carrying a genuine minted capability."""


def test_subclass_proof_cannot_pass_the_request_or_handoff(tmp_path):
    with _collect_scene(tmp_path, "sub-proof.db") as scene:
        fields = {
            field.name: getattr(scene.proof, field.name)
            for field in dataclasses.fields(scene.proof)
            if field.name != "_mint"
        }
        sub = _ProofSub(**fields, _mint=scene.proof._mint)
        port = _HookPort(scene.repository)
        with pytest.raises(ValueError, match="must be a"):
            _request(sub)
        # The handoff itself rejects the subclass value with the typed
        # fixed-secret-safe rejection, before any durable read.
        with pytest.raises(
            SidecarPhaseEffectProofRejection,
            match="not an exact genuine collect phase-effect proof",
        ) as excinfo:
            proof_module._validate_genuine_collect_proof(sub)
        assert excinfo.value.__cause__ is None
        assert port.get_calls == 0
        assert port.append_calls == 0


class _DuckProofMint:
    """Duck-typed proof capability carrying the same method name."""

    def proves(self, proof_fingerprint: str, proof_id: str) -> bool:
        return True


def test_tampered_exact_class_proof_rejects_at_request_and_service(tmp_path):
    with _collect_scene(tmp_path, "tampered-proof.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPhaseEffectProof:
            return _mint_proof(durable, scene.scene)

        for attr, value in (
            ("occurrence_id", "occ-dr-2"),
            ("proof_fingerprint", "9" * 64),
            ("proof_id", "drspep_" + "9" * 64),
            ("verifier_version", 2),
            ("proof_contract_version", 2),
            ("verifier_identity", "collect.spawn-manifest"),
            ("phase", SidecarPhase.FINALIZE),
        ):
            proof = fresh_proof()
            object.__setattr__(proof, attr, value)
            port = _HookPort(repository)
            # Request construction re-runs the genuine-proof handoff,
            # so the tampered exact-class copy rejects with the typed
            # fixed-secret-safe rejection before the request exists.
            with pytest.raises(SidecarPhaseEffectProofRejection) as excinfo:
                _request(proof)
            assert excinfo.value.__cause__ is None
            assert port.get_calls == 0
            assert port.append_calls == 0

        # An unbound or duck-typed mint capability rejects identically,
        # and so does another proof's genuine capability.
        for bad_mint in (
            _DuckProofMint(),
            None,
            _other_scene_proof_mint(),
        ):
            proof = fresh_proof()
            object.__setattr__(proof, "_mint", bad_mint)
            with pytest.raises(SidecarPhaseEffectProofRejection):
                _request(proof)

        # Defense in depth: a proof tampered after a valid request was
        # constructed still rejects at service entry, before any port
        # call.
        request = _request(fresh_proof())
        object.__setattr__(request.proof, "proof_fingerprint", "9" * 64)
        port = _HookPort(repository)
        with pytest.raises(SidecarPhaseEffectProofRejection):
            SidecarCollectCompletionService(port).complete_collect(request)
        assert port.get_calls == 0
        assert port.append_calls == 0


def _other_scene_proof_mint():
    """One genuine proof capability from an independent in-memory scene."""

    cache = _other_scene_proof_mint.__dict__.setdefault("_cache", {})
    if "mint" not in cache:
        scene = _publications_for((1,), target_bytes=4096)
        occurrence = _in_memory_occurrence(scene.evidence)
        cache["mint"] = _mint_proof(occurrence, scene)._mint
    return cache["mint"]


class _EvidenceRefSub(SidecarEvidenceRef):
    """Equal-valued evidence-ref subclass; rejected by exact shape."""


class _JobIdentitySub(JobIdentity):
    """Equal-valued parent-identity subclass; rejected by exact shape."""


class _ReceiptFactSub(SidecarCollectReceiptFact):
    """Equal-valued receipt-fact subclass; rejected by exact shape."""


class _TupleSub(tuple):
    """Equal-valued tuple subclass; rejected by exact container shape."""


def _tampering_matrix(proof: SidecarPhaseEffectProof):
    """Reflective tamperings of one already minted exact-class proof.

    The malformed values would raise raw type/attribute errors inside
    the canonical derivation if the handoff did not normalize them; the
    equal-valued subclass fields preserve the canonical digest and the
    mint binding while skipping the exact value-shape invariants the
    proof constructor originally enforced.
    """

    identity = proof.parent_job_identity
    evidence = proof.evidence
    fact = proof.receipt_facts[0]
    return (
        ("evidence", object()),
        ("evidence", (object(),)),
        ("receipt_facts", object()),
        ("receipt_facts", (object(),)),
        ("parent_job_identity", object()),
        ("occurrence_id", object()),
        ("intent_fingerprint", object()),
        ("proof_fingerprint", object()),
        ("verifier_identity", object()),
        ("phase", object()),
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
            "receipt_facts",
            (
                _ReceiptFactSub(
                    receipt_id=fact.receipt_id,
                    receipt_fingerprint=fact.receipt_fingerprint,
                    recorded_at=fact.recorded_at,
                    publications=fact.publications,
                ),
                *proof.receipt_facts[1:],
            ),
        ),
    )


def test_malformed_or_subclassed_tampering_rejects_typed_at_request(tmp_path):
    with _collect_scene(tmp_path, "malformed-proof.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPhaseEffectProof:
            return _mint_proof(durable, scene.scene)

        for attr, value in _tampering_matrix(fresh_proof()):
            proof = fresh_proof()
            object.__setattr__(proof, attr, value)
            port = _HookPort(repository)
            with pytest.raises(
                SidecarPhaseEffectProofRejection
            ) as excinfo:
                _request(proof)
            assert (
                str(excinfo.value) == proof_module._NOT_GENUINE_PROOF_TEXT
            )
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__ is True
            assert port.get_calls == 0
            assert port.append_calls == 0


def test_malformed_or_subclassed_tampering_rejects_typed_at_service(tmp_path):
    with _collect_scene(tmp_path, "malformed-service.db") as scene:
        repository = scene.repository
        durable = repository.get("occ-dr-1")

        def fresh_proof() -> SidecarPhaseEffectProof:
            return _mint_proof(durable, scene.scene)

        for attr, value in _tampering_matrix(fresh_proof()):
            request = _request(fresh_proof())
            object.__setattr__(request.proof, attr, value)
            port = _HookPort(repository)
            with pytest.raises(
                SidecarPhaseEffectProofRejection
            ) as excinfo:
                SidecarCollectCompletionService(port).complete_collect(
                    request
                )
            assert (
                str(excinfo.value) == proof_module._NOT_GENUINE_PROOF_TEXT
            )
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__ is True
            assert port.get_calls == 0
            assert port.append_calls == 0


def test_private_handoff_revalidates_every_genuine_check(tmp_path):
    with _collect_scene(tmp_path, "handoff.db") as scene:
        assert proof_module._validate_genuine_collect_proof(scene.proof) is None
        for bad in (
            None,
            True,
            {"proof_id": "x"},
            ("x",),
            GatewayOutcome(reason=GatewayReason.BACKEND_ERROR),
            scene.scene.receipts[0].result,
            ArtifactRef(ref="urn:agent:route-only", sha256="7" * 64),
        ):
            with pytest.raises(
                SidecarPhaseEffectProofRejection,
                match="not an exact genuine collect phase-effect proof",
            ) as excinfo:
                proof_module._validate_genuine_collect_proof(bad)
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__ is True


def test_service_requires_exact_request_type_and_port_surface(tmp_path):
    with _collect_scene(tmp_path, "surface.db") as scene:
        repository = scene.repository
        with pytest.raises(TypeError):
            SidecarCollectCompletionService(object())
        with pytest.raises(TypeError):
            SidecarCollectCompletionService(None)
        service = SidecarCollectCompletionService(repository)
        with pytest.raises(TypeError):
            service.complete_collect({"proof": scene.proof})
        with pytest.raises(TypeError):
            service.complete_collect(None)

        class _RequestSub(CompleteSidecarCollectRequest):
            pass

        base = _request(scene.proof)
        with pytest.raises(TypeError):
            service.complete_collect(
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
    chain: int = 5,
    occurrence_id: str = "occ-dr-1",
    job_id: str = "job-dr-1",
    parent_fingerprint: str = PARENT_FINGERPRINT,
    intent_checkpoint_id: str | None = None,
    intent_fingerprint: str | None = None,
    intent_idempotency_key: str | None = None,
    intent_operation_key: str | None = None,
):
    job = DomainJob(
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
    records: list[SidecarCheckpointRecord] = []
    for sequence, (phase, kind) in enumerate(
        SIDECAR_CHECKPOINT_SEQUENCE[:chain], start=1
    ):
        row_evidence = evidence if sequence == 5 else _evidence(f"fx-{sequence}")
        occurred_at = (
            CLAIMED_AT if sequence == 5 else CLAIMED_AT - timedelta(minutes=1)
        )
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=(
                    f"scp-{occurrence_id}-{sequence}"
                    if intent_checkpoint_id is None or sequence != 5
                    else intent_checkpoint_id
                ),
                schema_version=1,
                occurrence_id=occurrence_id,
                parent_job_id=job_id,
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=(
                    f"fx-idem-{sequence}"
                    if intent_idempotency_key is None or sequence != 5
                    else intent_idempotency_key
                ),
                operation_key=(
                    f"fx-op-{sequence}"
                    if intent_operation_key is None or sequence != 5
                    else intent_operation_key
                ),
                semantic_fingerprint=(
                    hashlib.sha256(
                        f"{occurrence_id}:{sequence}".encode()
                    ).hexdigest()
                    if intent_fingerprint is None or sequence != 5
                    else intent_fingerprint
                ),
                authorized_attempt_count=1,
                occurred_at=occurred_at,
                recorded_at=occurred_at + timedelta(seconds=30),
                predecessor_checkpoint_id=(
                    None if sequence == 1 else records[-1].checkpoint_id
                ),
                predecessor_fingerprint=(
                    None if sequence == 1 else records[-1].semantic_fingerprint
                ),
                evidence=row_evidence,
            )
        )
    return DailyReviewSidecarOccurrence(
        occurrence_id=occurrence_id,
        occurrence_schema_version=1,
        parent_job=job,
        parent_job_fingerprint=parent_fingerprint,
        registered_at=NOW,
        checkpoints=tuple(records),
    )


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


def _in_memory_scene(**occurrence_kwargs):
    """One genuine proof over an in-memory prefix-5 COLLECT INTENT scene."""

    scene = _publications_for((1,))
    occurrence = _in_memory_occurrence(scene.evidence, **occurrence_kwargs)
    return SimpleNamespace(
        occurrence=occurrence,
        scene=scene,
        proof=_mint_proof(occurrence, scene),
    )


def test_durable_binding_drift_reports_proof_or_state_mismatch():
    base = _in_memory_scene()
    proof = base.proof
    drifted = (
        _in_memory_occurrence(base.scene.evidence, occurrence_id="occ-dr-2"),
        _in_memory_occurrence(base.scene.evidence, job_id="job-dr-2"),
        _in_memory_occurrence(base.scene.evidence, parent_fingerprint="9" * 64),
        _in_memory_occurrence(
            base.scene.evidence, intent_checkpoint_id="scp-other"
        ),
        _in_memory_occurrence(
            base.scene.evidence, intent_fingerprint="9" * 64
        ),
        _in_memory_occurrence(
            base.scene.evidence, intent_idempotency_key="fx-idem-other"
        ),
        _in_memory_occurrence(
            base.scene.evidence, intent_operation_key="fx-op-other"
        ),
    )
    for occurrence in drifted:
        port = _ScriptedPort(occurrence)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(proof)
        )
        assert result.disposition is MISMATCH
        assert result.checkpoint is None
        assert port.get_calls == 1
        assert port.append_calls == 0


def test_drifted_or_reordered_intent_evidence_reports_mismatch():
    base = _in_memory_scene()
    other = _publications_for((1, 1))
    assert other.evidence != base.scene.evidence
    wider = _publications_for((1, 1))
    reordered = tuple(reversed(wider.evidence))
    for evidence in (other.evidence, reordered):
        port = _ScriptedPort(_in_memory_occurrence(evidence))
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(base.proof)
        )
        assert result.disposition is MISMATCH
        assert port.append_calls == 0


# -- 4. prefix and parent-status matrix ------------------------------------------


def test_prefix_before_collect_reports_not_at_collect_intent(tmp_path):
    # One full prefix-5 store mints the genuine proof; a second store
    # with the same parent identity carries the shorter current prefix.
    with _collect_scene(tmp_path, "prefix5.db") as scene:
        proof = scene.proof
        for prefix in range(0, 5):
            for status in _STATUS_SETUPS:
                name = f"short-{prefix}-{status}.db"
                with _plain_store(
                    tmp_path, name, chain=prefix, status=status
                ) as store:
                    port = _HookPort(store.sidecar_repository())
                    result = SidecarCollectCompletionService(
                        port
                    ).complete_collect(_request(proof))
                    assert result.disposition is NOT_AT_COLLECT, (
                        prefix,
                        status,
                    )
                    assert result.checkpoint is None
                    assert result.projection.checkpoint_count == prefix
                    assert result.projection.parent_status is JobStatus(status)
                    assert port.get_calls == 1
                    assert port.append_calls == 0
                    assert len(_checkpoint_rows(tmp_path / name)) == prefix


@pytest.mark.parametrize("status", ["scheduled", "claimed"])
def test_prefix5_without_running_ownership_requires_ownership(
    tmp_path, status
):
    name = f"ownership-{status}.db"
    with _collect_scene(tmp_path, name, status=status) as scene:
        port = _HookPort(scene.repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 5
        assert result.projection.parent_status is JobStatus(status)
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 5


@pytest.mark.parametrize("status", ["completed", "failed", "expired"])
def test_prefix5_with_terminal_parent_fails_closed(tmp_path, status):
    name = f"terminal-{status}.db"
    with _collect_scene(tmp_path, name, status=status) as scene:
        port = _HookPort(scene.repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is TERMINAL_PARENT
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 5
        assert result.projection.parent_status is JobStatus(status)
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 5


@pytest.mark.parametrize("chain", [6, 7, 8])
def test_prefix6_or_later_reports_already_advanced(tmp_path, chain):
    name = f"advanced-{chain}.db"
    with _collect_scene(tmp_path, name, chain=chain) as scene:
        port = _HookPort(scene.repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is ALREADY_ADVANCED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == chain
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == chain


def test_same_key_different_owner_facts_reports_already_advanced(tmp_path):
    # An earlier owner committed sequence 6 under the identical
    # deterministic completion identity but different authorized
    # occurrence time: a later invocation cannot claim that commit as
    # its own different command semantics.
    name = "earlier-owner.db"
    with _collect_scene(tmp_path, name) as scene:
        capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(capture).complete_collect(
            _request(scene.proof)
        )
        command = capture.commands[0]
        scene.repository.append_checkpoint(
            dataclasses.replace(
                command, occurred_at=LATER_THAN_MID_LEASE
            )
        )
        port = _HookPort(scene.repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is ALREADY_ADVANCED
        assert result.checkpoint is None
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 6


# -- 5. ownership and time fences -------------------------------------------------


def test_stale_owner_after_reclaim_reports_fence_without_retry(tmp_path):
    name = "reclaim-fence.db"
    with _collect_scene(tmp_path, name) as scene:
        _reclaim(scene.store, OWNER_B)
        port = _HookPort(scene.repository)
        service = SidecarCollectCompletionService(port)
        stale = service.complete_collect(
            _request(scene.proof, occurred_at=LEASE_UNTIL + MICROSECOND)
        )
        assert stale.disposition is FENCE_REJECTED
        assert stale.checkpoint is None
        assert stale.projection.checkpoint_count == 5
        assert stale.projection.parent_status is JobStatus.RUNNING
        wrong_token = service.complete_collect(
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
        assert len(_checkpoint_rows(tmp_path / name)) == 5
        # The new authorized owner still completes: the fence is exact,
        # not weakened and not over-broad.
        fresh = service.complete_collect(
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
    with _collect_scene(tmp_path, name) as scene:
        _reclaim(scene.store, OWNER_B, start=False)
        port = _HookPort(scene.repository)
        service = SidecarCollectCompletionService(port)
        for attempt, owner in ((1, OWNER_A), (2, OWNER_B)):
            result = service.complete_collect(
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
        assert len(_checkpoint_rows(tmp_path / name)) == 5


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
    with _collect_scene(tmp_path, name) as scene:
        port = _HookPort(scene.repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof, occurred_at=occurred_at)
        )
        assert result.disposition is FENCE_REJECTED
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 5
        assert result.projection.parent_status is JobStatus.RUNNING
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 5


def test_final_authorized_running_attempt_remains_valid_authority(tmp_path):
    name = "final-attempt.db"
    with _collect_scene(tmp_path, name) as scene:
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
        result = SidecarCollectCompletionService(
            scene.repository
        ).complete_collect(
            _request(
                scene.proof,
                attempt=3,
                occurred_at=DEADLINE - timedelta(minutes=15),
            )
        )
        assert result.disposition is COMMITTED
        assert result.checkpoint.authorized_attempt_count == 3
        assert len(_checkpoint_rows(tmp_path / name)) == 6


# -- 6. TOCTOU hooks between the strict read and the one append -------------------


def _rival_completion_command(repo, *, key: str = "rival-completion-key"):
    intent = repo.get("occ-dr-1").checkpoints[4]
    return _repo_command(
        SidecarPhase.COLLECT,
        SidecarCheckpointKind.COMPLETED,
        key=key,
        operation=intent.operation_key,
        predecessor=intent.checkpoint_id,
        evidence=_evidence("rival-completion"),
    )


def test_foreign_completion_between_read_and_append_changed_state(tmp_path):
    name = "toctou-foreign.db"
    with _collect_scene(tmp_path, name) as scene:
        rival = _open(tmp_path, name)

        def land_foreign_completion() -> None:
            rival_repo = rival.sidecar_repository()
            rival_repo.append_checkpoint(_rival_completion_command(rival_repo))

        try:
            port = _HookPort(
                scene.repository, before_append=land_foreign_completion
            )
            result = SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
            assert result.disposition is STATE_CHANGED
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 6
            assert result.projection.parent_status is JobStatus.RUNNING
            assert port.append_calls == 1
            assert port.get_calls == 2
            rows = _checkpoint_rows(tmp_path / name)
            assert len(rows) == 6
            assert rows[-1][3] == "rival-completion-key"
        finally:
            rival.close()


def test_foreign_completion_and_finalize_between_read_and_append(tmp_path):
    name = "toctou-advance.db"
    with _collect_scene(tmp_path, name) as scene:
        rival = _open(tmp_path, name)

        def advance_chain() -> None:
            repo = rival.sidecar_repository()
            completion = repo.append_checkpoint(_rival_completion_command(repo))
            repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.FINALIZE,
                    SidecarCheckpointKind.INTENT,
                    key="rival-finalize-key",
                    operation="rival-op-finalize",
                    predecessor=completion.checkpoint_id,
                    evidence=_evidence("rival-finalize"),
                )
            )

        try:
            port = _HookPort(scene.repository, before_append=advance_chain)
            result = SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
            # The exact original sequence-6 slot was inspected even
            # though sequence 7 now exists; phase/kind alone never
            # proves success.
            assert result.disposition is STATE_CHANGED
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 7
            assert port.append_calls == 1
            assert port.get_calls == 2
            assert len(_checkpoint_rows(tmp_path / name)) == 7
        finally:
            rival.close()


def test_parent_fails_between_read_and_append_reports_terminal(tmp_path):
    name = "toctou-fail.db"
    with _collect_scene(tmp_path, name) as scene:
        port = _HookPort(
            scene.repository, before_append=lambda: _fail(scene.store)
        )
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is TERMINAL_PARENT
        assert result.projection.parent_status is JobStatus.FAILED
        assert result.projection.checkpoint_count == 5
        assert result.checkpoint is None
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 5


def test_parent_reclaimed_between_read_and_append_requires_ownership(tmp_path):
    name = "toctou-reclaim.db"
    with _collect_scene(tmp_path, name) as scene:

        def reclaim_only() -> None:
            _reclaim(scene.store, OWNER_B, start=False)

        port = _HookPort(scene.repository, before_append=reclaim_only)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.projection.parent_status is JobStatus.CLAIMED
        assert result.projection.checkpoint_count == 5
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 5


def test_parent_requeued_between_read_and_append_requires_ownership(tmp_path):
    name = "toctou-requeue.db"
    with _collect_scene(tmp_path, name) as scene:
        port = _HookPort(
            scene.repository, before_append=lambda: _requeue(scene.store)
        )
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is OWNERSHIP_REQUIRED
        assert result.projection.parent_status is JobStatus.SCHEDULED
        assert result.projection.checkpoint_count == 5
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 5


# -- 7. unknown commit outcome resolution -----------------------------------------


def test_unknown_commit_outcome_resolves_to_the_proven_record(tmp_path):
    name = "uncertain-commit.db"
    with _collect_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _UncertainCommitPort(repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is COMMITTED
        committed = repository.get("occ-dr-1").checkpoints[5]
        assert result.checkpoint == committed
        assert result.projection.checkpoint_count == 5
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 6
        # The service-minted result remains construction-valid under
        # commit-uncertainty resolution.
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=COMMITTED,
            projection=result.projection,
            checkpoint=result.checkpoint,
            _mint=result._mint,
        )


def test_uncertain_commit_then_later_sequence7_proves_the_original_slot(
    tmp_path,
):
    name = "uncertain-then-seq7.db"
    with _collect_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _RivalRowsOnReadPort(
            repository, tmp_path, name, first="none", uncertain=True
        )
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        # The committed completion is proven at the exact original
        # sequence-6 slot even though a later owner's FINALIZE INTENT
        # advanced the chain head before the resolution read.
        assert result.disposition is COMMITTED
        committed = repository.get("occ-dr-1").checkpoints[5]
        assert result.checkpoint == committed
        assert result.checkpoint.sequence == 6
        assert result.projection.checkpoint_count == 5
        head = repository.get("occ-dr-1").checkpoints[-1]
        assert head.sequence == 7
        assert head.kind is SidecarCheckpointKind.INTENT
        assert head is not result.checkpoint
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 7
        # The service-minted result remains construction-valid even
        # with the later sequence-7 row standing.
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=COMMITTED,
            projection=result.projection,
            checkpoint=result.checkpoint,
            _mint=result._mint,
        )


def test_unknown_outcome_without_commit_is_commit_unknown(tmp_path):
    name = "uncertain-noop.db"
    with _collect_scene(tmp_path, name) as scene:
        port = _FailingAppendPort(scene.repository)
        with pytest.raises(
            SidecarCollectCommitUnknown
        ) as excinfo:
            SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
        assert excinfo.value.__cause__ is None
        assert (
            str(excinfo.value)
            == SidecarCollectCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 5


def test_foreign_completion_then_sequence7_is_never_guessed_successful(
    tmp_path,
):
    name = "uncertain-foreign.db"
    with _collect_scene(tmp_path, name) as scene:
        repository = scene.repository
        port = _RivalRowsOnReadPort(
            repository,
            tmp_path,
            name,
            first="foreign-completion",
            uncertain=False,
        )
        with pytest.raises(SidecarCollectCommitUnknown):
            SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
        assert port.append_calls == 1
        assert port.get_calls == 2
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == 7
        assert rows[5][3] == "rival-completion-key"
        assert rows[5][4] == (
            repository.get("occ-dr-1").checkpoints[4].operation_key
        )


def test_uncertain_resolution_read_unavailable_propagates(tmp_path):
    name = "uncertain-unavailable.db"
    with _collect_scene(tmp_path, name) as scene:
        class _ResolutionUnavailablePort(_FailingAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    raise SidecarStoreError("injected read failure")
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _ResolutionUnavailablePort(scene.repository)
        with pytest.raises(SidecarStoreError):
            SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1


def test_uncertain_resolution_read_corrupt_propagates(tmp_path):
    name = "uncertain-corrupt.db"
    with _collect_scene(tmp_path, name) as scene:
        class _ResolutionCorruptPort(_FailingAppendPort):
            def get(self, occurrence_id: str):
                if self.get_calls == 1:
                    raise SidecarOccurrenceCorruption("injected corruption")
                self.get_calls += 1
                return self._repository.get(occurrence_id)

        port = _ResolutionCorruptPort(scene.repository)
        with pytest.raises(SidecarOccurrenceCorruption):
            SidecarCollectCompletionService(port).complete_collect(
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
    with _collect_scene(tmp_path, name) as scene:
        port = _AbsentOnResolutionPort(scene.repository)
        with pytest.raises(SidecarCollectCommitUnknown) as excinfo:
            SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
        # The successful absence is never guessed as an absence
        # rejection, fence outcome, or success after the unknown store
        # result: it stays the unresolved commit outcome with the one
        # fixed text, exactly one append and one post-failure read.
        assert (
            str(excinfo.value)
            == SidecarCollectCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True
        assert _ABSENT_TEXT not in str(excinfo.value)
        assert not isinstance(excinfo.value, SidecarCheckpointRejection)
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 5


def test_proved_no_write_resolution_absence_keeps_the_rejection(tmp_path):
    name = "rejected-absent.db"
    with _collect_scene(tmp_path, name) as scene:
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
            SidecarCollectCompletionService(port).complete_collect(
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

    def run(index: int, request: CompleteSidecarCollectRequest) -> None:
        store = _open(tmp_path, name)
        try:
            repository = store.sidecar_repository()

            def wait_then_append() -> None:
                barrier.wait(timeout=30)

            port = _HookPort(repository, before_append=wait_then_append)
            outcomes[index] = SidecarCollectCompletionService(
                port
            ).complete_collect(request)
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
    with _collect_scene(tmp_path, name) as scene:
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
    assert len(rows) == 6


def test_conflicting_completion_race_keeps_exactly_one_winner(tmp_path):
    name = "race-distinct.db"
    with _collect_scene(tmp_path, name) as scene:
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
    assert len(rows) == 6
    assert committed[0].checkpoint.occurred_at in (
        MID_LEASE,
        LATER_THAN_MID_LEASE,
    )


# -- 9. corruption and absence -----------------------------------------------------


def test_corrupt_chain_fails_closed_on_read(tmp_path):
    name = "corrupt.db"
    with _collect_scene(tmp_path, name) as scene:
        scene.store.close()
        _mutate(
            tmp_path / name,
            "UPDATE daily_review_sidecar_checkpoints SET "
            "semantic_fingerprint = '" + "c" * 64 + "' WHERE sequence = 5",
        )
        clean = _open(tmp_path, name)
        try:
            port = _HookPort(clean.sidecar_repository())
            with pytest.raises(SidecarCheckpointCorruption):
                SidecarCollectCompletionService(port).complete_collect(
                    _request(scene.proof)
                )
            assert port.append_calls == 0
            assert port.get_calls == 1
        finally:
            clean.close()


def test_corruption_during_append_propagates_without_resolution(tmp_path):
    name = "corrupt-append.db"
    with _collect_scene(tmp_path, name) as scene:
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
            SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
        assert port.append_calls == 1
        assert port.get_calls == 1
        rendered = str(excinfo.value)
        assert "d" * 64 not in rendered
        assert "token-a" not in rendered


def test_absent_occurrence_fails_closed(tmp_path):
    name = "absent.db"
    with _collect_scene(tmp_path, name) as scene:
        missing = _in_memory_scene(occurrence_id="occ-missing")
        port = _HookPort(scene.repository)
        with pytest.raises(
            SidecarCheckpointRejection, match="not registered"
        ) as exc:
            SidecarCollectCompletionService(port).complete_collect(
                _request(missing.proof)
            )
        assert exc.value.__cause__ is None
        assert port.get_calls == 1
        assert port.append_calls == 0


def test_initial_read_unavailability_is_never_a_state_mismatch(tmp_path):
    name = "unavailable.db"
    with _collect_scene(tmp_path, name) as scene:
        class _UnavailableReadPort(_HookPort):
            def get(self, occurrence_id: str):
                self.get_calls += 1
                raise SidecarStoreError("injected read failure")

        port = _UnavailableReadPort(scene.repository)
        with pytest.raises(SidecarStoreError) as excinfo:
            SidecarCollectCompletionService(port).complete_collect(
                _request(scene.proof)
            )
        assert "token-a" not in str(excinfo.value)
        assert port.append_calls == 0
        assert port.get_calls == 1


# -- 10. completion identity derivation ---------------------------------------------


def _expected_completion_key(occurrence, proof) -> str:
    """Mirror of the service's canonical derivation (test oracle)."""

    intent = occurrence.checkpoints[4]
    identity = occurrence.parent_job.identity
    payload = {
        "$schema": SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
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
            "proof_contract_version": proof.proof_contract_version,
            "proof_fingerprint": proof.proof_fingerprint,
            "proof_id": proof.proof_id,
            "receipt_facts": [
                {
                    "publications": [
                        {
                            "committed_at": publication.committed_at.isoformat()
                            .replace("+00:00", "Z"),
                            "output_ref": publication.output_ref,
                            "output_sha256": publication.output_sha256,
                            "prepared_at": publication.prepared_at.isoformat()
                            .replace("+00:00", "Z"),
                            "publication_commit_digest": (
                                publication.publication_commit_digest
                            ),
                            "publication_id": publication.publication_id,
                            "publication_intent_fingerprint": (
                                publication.publication_intent_fingerprint
                            ),
                            "receipt_fingerprint": (
                                publication.receipt_fingerprint
                            ),
                            "receipt_id": publication.receipt_id,
                            "target_identity": publication.target_identity,
                        }
                        for publication in fact.publications
                    ],
                    "receipt_fingerprint": fact.receipt_fingerprint,
                    "receipt_id": fact.receipt_id,
                    "recorded_at": fact.recorded_at.isoformat().replace(
                        "+00:00", "Z"
                    ),
                }
                for fact in proof.receipt_facts
            ],
            "verifier_identity": proof.verifier_identity.value,
            "verifier_version": proof.verifier_version,
        },
        "target": {
            "checkpoint_kind": SidecarCheckpointKind.COMPLETED.value,
            "phase": SidecarPhase.COLLECT.value,
            "predecessor": {
                "checkpoint_id": intent.checkpoint_id,
                "fingerprint": intent.semantic_fingerprint,
            },
            "sequence": 6,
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
    return SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX + digest


def test_completion_key_is_canonical_and_domain_separated(tmp_path):
    with _collect_scene(tmp_path, "canonical.db") as scene:
        occurrence = scene.repository.get("occ-dr-1")
        capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(capture).complete_collect(
            _request(scene.proof)
        )
        command = capture.commands[0]
        assert command.idempotency_key == (
            _expected_completion_key(occurrence, scene.proof)
        )
        assert command.operation_key == occurrence.checkpoints[4].operation_key
        assert command.evidence == (
            SidecarEvidenceRef(
                ref=scene.proof.proof_id,
                sha256=scene.proof.proof_fingerprint,
            ),
        )
        assert SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA != (
            "v3.daily-review-sidecar.intent.idempotency.v1"
        )
        assert SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA != (
            "v3.daily-review-sidecar.collect-proof.fingerprint.v1"
        )


def test_completion_key_is_deterministic_and_reclaim_stable(tmp_path):
    with _collect_scene(tmp_path, "stable.db") as scene:
        first_capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(first_capture).complete_collect(
            _request(scene.proof, occurred_at=MID_LEASE)
        )
        second_capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(second_capture).complete_collect(
            _request(scene.proof, occurred_at=MID_LEASE)
        )
        assert first_capture.commands[0] == second_capture.commands[0]

        _reclaim(scene.store, OWNER_B)
        reclaimed = _HookPort(scene.repository)
        result = SidecarCollectCompletionService(reclaimed).complete_collect(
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


def test_completion_key_is_distinct_across_intents_and_proofs(tmp_path):
    keys = {}
    with _collect_scene(tmp_path, "distinct-a.db") as scene:
        occurrence = scene.repository.get("occ-dr-1")
        capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(capture).complete_collect(
            _request(scene.proof)
        )
        keys[capture.commands[0].idempotency_key] = "intent-1-proof-1"

        # A different genuine proof over the same durable INTENT (a
        # different publication fact semantics) derives a distinct key.
        other_scene = _publications_for((1,), target_bytes=4096)
        other_proof = _mint_proof(occurrence, other_scene)
        assert other_proof.proof_id != scene.proof.proof_id
        capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(capture).complete_collect(
            _request(other_proof)
        )
        keys[capture.commands[0].idempotency_key] = "intent-1-proof-2"

    with _collect_scene(tmp_path, "distinct-b.db", key_prefix="alt") as scene:
        # A different durable INTENT identity (different fixture keys)
        # derives a distinct key even for identical receipt scenes.
        capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(capture).complete_collect(
            _request(scene.proof)
        )
        keys[capture.commands[0].idempotency_key] = "intent-2-proof-1"

    with _collect_scene(tmp_path, "distinct-c.db", output_counts=(1, 2)) as (
        scene
    ):
        capture = _RejectedAppendPort(scene.repository)
        SidecarCollectCompletionService(capture).complete_collect(
            _request(scene.proof)
        )
        keys[capture.commands[0].idempotency_key] = "wider-evidence"

    assert len(keys) == 4


def test_no_secret_or_proof_fact_is_ever_rendered(tmp_path):
    secret_token = "secret-token-xyz-9f"
    with _collect_scene(tmp_path, "secrets.db") as scene:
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
        result = SidecarCollectCompletionService(port).complete_collect(request)
        assert result.disposition is COMMITTED
        for rendered in (
            repr(result),
            str(result),
            repr(port.commands[0]),
            str(port.commands[0]),
        ):
            assert secret_token not in rendered
        assert secret_token not in result.checkpoint.idempotency_key
        for failure_text in (
            SidecarCollectCommitUnknown.COMMIT_UNKNOWN_TEXT,
            _ABSENT_TEXT,
        ):
            assert secret_token not in failure_text
            assert "drsccik_" not in failure_text


_ABSENT_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no collect completion can be appended"
)


# -- 11. request and result construction matrix -------------------------------------


class _StrSub(str):
    pass


class _IntSub(int):
    pass


class _DateTimeSub(datetime):
    pass


def test_request_contract_is_frozen_bounded_and_secret_safe(tmp_path):
    with _collect_scene(tmp_path, "request.db") as scene:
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
        ({"occurred_at": datetime(2026, 9, 28, 12, 0)}, "UTC-aware datetime"),
        ({"claim_token": ""}, "bounded non-empty text"),
        ({"claim_token": _StrSub("token-a")}, "bounded non-empty text"),
        ({"claim_token": None}, "bounded non-empty text"),
        ({"claim_token": "x" * 257}, "bounded non-empty text"),
    ],
)
def test_request_rejects_malformed_inputs_with_fixed_text(
    tmp_path, kwargs, message
):
    with _collect_scene(tmp_path, "request-matrix.db") as scene:
        with pytest.raises(ValueError, match=message) as excinfo:
            _request(scene.proof, **kwargs)
        assert excinfo.value.__cause__ is None


def test_request_rejects_datetime_subclass_and_non_utc_zone(tmp_path):
    with _collect_scene(tmp_path, "request-dt.db") as scene:
        with pytest.raises(ValueError, match="UTC-aware datetime"):
            _request(
                scene.proof,
                occurred_at=_DateTimeSub(2026, 9, 28, 12, 30, tzinfo=UTC),
            )
        shanghai = timezone(timedelta(hours=8))
        with pytest.raises(ValueError, match="UTC-aware datetime"):
            _request(scene.proof, occurred_at=MID_LEASE.astimezone(shanghai))


def _projection_for(store, occurrence_id="occ-dr-1"):
    return project_daily_review_sidecar_continuation(
        store.sidecar_repository().get(occurrence_id)
    )


def test_result_direct_construction_committed_matrix(tmp_path):
    with _collect_scene(tmp_path, "matrix.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        assert eligible.checkpoint_count == 5
        result = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
        record = result.checkpoint
        assert result.disposition is COMMITTED

        # The service-minted capability proves the exact semantics, so
        # the identical committed pair reconstructs on the original
        # cell — and on the current post-append projection with the
        # repeated call's own cell-bound capability.
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=COMMITTED,
            projection=eligible,
            checkpoint=record,
            _mint=result._mint,
        )
        repeated = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
        assert repeated.disposition is COMMITTED
        assert repeated.projection.checkpoint_count == 6
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=COMMITTED,
            projection=repeated.projection,
            checkpoint=record,
            _mint=repeated._mint,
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
                    "checkpoint": repository.get("occ-dr-1").checkpoints[4],
                },
                "exact sequence-6",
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
                SidecarCollectCompletionResult(**kwargs)


def test_result_committed_rejects_foreign_proof_and_earlier_cell(tmp_path):
    with _collect_scene(tmp_path, "matrix-proof.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
        record = result.checkpoint
        # A different genuine proof over the same INTENT cannot ride a
        # committed result minted from the first proof's evidence.
        other_proof = _mint_proof(
            repository.get("occ-dr-1"),
            _publications_for((1,), target_bytes=4096),
        )
        with pytest.raises(ValueError, match="minimal proof"):
            SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=other_proof,
                disposition=COMMITTED,
                projection=eligible,
                checkpoint=record,
                _mint=result._mint,
            )
        with _plain_store(tmp_path, "matrix-short.db", chain=4) as store:
            prefix4 = _projection_for(store)
            with pytest.raises(ValueError, match="completion-eligible cell"):
                SidecarCollectCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=prefix4,
                    checkpoint=record,
                    _mint=result._mint,
                )


def test_committed_result_rejects_same_shape_identity_replacement(tmp_path):
    # The record value class does not re-derive the persistence
    # fingerprint/id, so a well-shaped replaced identity still
    # constructs as a record — only the service-minted result
    # capability proves the exact minted completion identity.
    with _collect_scene(tmp_path, "forge-key.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
        record = result.checkpoint
        tampered_identities = (
            dataclasses.replace(
                record,
                idempotency_key="drsccik_" + "9" * 64,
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
                    SidecarEvidenceRef(ref="drsccik_" + "9" * 64, sha256="9" * 64),
                ),
            ),
        )
        for tampered in tampered_identities:
            # Neither bare construction nor the genuine capability of
            # the untampered result can carry a swapped identity.
            with pytest.raises(ValueError):
                SidecarCollectCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=tampered,
                )
            with pytest.raises(ValueError):
                SidecarCollectCompletionResult(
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
                SidecarCollectCompletionResult(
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
    with _collect_scene(tmp_path, "forge-capability.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarCollectCompletionService(
            repository
        ).complete_collect(_request(scene.proof))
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
                SidecarCollectCompletionResult(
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
            SidecarCollectCompletionResult(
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
        with _collect_scene(
            tmp_path, "forge-capability-b.db", key_prefix="alt"
        ) as second:
            second_result = SidecarCollectCompletionService(
                second.repository
            ).complete_collect(_request(second.proof))
            assert second_result.disposition is COMMITTED
            assert second_result.checkpoint != record
            for mint in (result._mint, second_result._mint):
                with pytest.raises(ValueError):
                    SidecarCollectCompletionResult(
                        occurrence_id="occ-dr-1",
                        proof=scene.proof,
                        disposition=COMMITTED,
                        projection=eligible,
                        checkpoint=second_result.checkpoint,
                        _mint=mint,
                    )


def test_zero_write_result_binds_the_proof_occurrence(tmp_path):
    with _collect_scene(tmp_path, "matrix-cross.db", status="scheduled") as (
        scene
    ):
        scheduled = _projection_for(scene.store)
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=OWNERSHIP_REQUIRED,
            projection=scheduled,
            checkpoint=None,
        )
        for disposition in (
            OWNERSHIP_REQUIRED,
            MISMATCH,
            NOT_AT_COLLECT,
            TERMINAL_PARENT,
        ):
            with pytest.raises(ValueError, match="proof's exact occurrence"):
                SidecarCollectCompletionResult(
                    occurrence_id="occ-dr-2",
                    proof=scene.proof,
                    disposition=disposition,
                    projection=scheduled,
                    checkpoint=None,
                )
        with pytest.raises(ValueError, match="proof's exact occurrence"):
            SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=_in_memory_scene(occurrence_id="occ-dr-2").proof,
                disposition=MISMATCH,
                projection=scheduled,
                checkpoint=None,
            )


def test_result_zero_write_disposition_matrix(tmp_path):
    with _collect_scene(tmp_path, "matrix-zero.db", status="scheduled") as (
        scene
    ):
        scheduled = _projection_for(scene.store)
        assert scheduled.parent_status is JobStatus.SCHEDULED
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=OWNERSHIP_REQUIRED,
            projection=scheduled,
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="terminal parent"):
            SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=TERMINAL_PARENT,
                projection=scheduled,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="before the sequence-5"):
            SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=NOT_AT_COLLECT,
                projection=scheduled,
                checkpoint=None,
            )
        # A mismatch carries any truthful current cell.
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=MISMATCH,
            projection=scheduled,
            checkpoint=None,
        )

    with _collect_scene(tmp_path, "matrix-fence.db") as scene:
        fence = _projection_for(scene.store)
        assert fence.parent_status is JobStatus.RUNNING
        port = _RejectedAppendPort(scene.repository)
        result = SidecarCollectCompletionService(port).complete_collect(
            _request(scene.proof)
        )
        assert result.disposition is FENCE_REJECTED
        assert result.projection == fence
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=scene.proof,
            disposition=FENCE_REJECTED,
            projection=fence,
            checkpoint=None,
        )
        for disposition in (
            NOT_AT_COLLECT,
            ALREADY_ADVANCED,
            STATE_CHANGED,
            TERMINAL_PARENT,
        ):
            with pytest.raises(ValueError):
                SidecarCollectCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=disposition,
                    projection=fence,
                    checkpoint=None,
                )

    with _collect_scene(tmp_path, "matrix-advanced.db", chain=7) as scene:
        advanced = _projection_for(scene.store)
        assert advanced.checkpoint_count == 7
        for disposition in (ALREADY_ADVANCED, STATE_CHANGED):
            assert SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=disposition,
                projection=advanced,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="before the sequence-5"):
            SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=scene.proof,
                disposition=NOT_AT_COLLECT,
                projection=advanced,
                checkpoint=None,
            )

    with _plain_store(tmp_path, "matrix-short2.db", chain=3) as store:
        prefix3 = _projection_for(store)
        shared = _shared_in_memory_proof()
        assert SidecarCollectCompletionResult(
            occurrence_id="occ-dr-1",
            proof=shared,
            disposition=NOT_AT_COLLECT,
            projection=prefix3,
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="sequence-6 boundary or later"):
            SidecarCollectCompletionResult(
                occurrence_id="occ-dr-1",
                proof=shared,
                disposition=ALREADY_ADVANCED,
                projection=prefix3,
                checkpoint=None,
            )


def _shared_in_memory_proof():
    """One genuine proof over an in-memory scene (cached per run)."""

    cache = _shared_in_memory_proof.__dict__.setdefault("_cache", {})
    if "proof" not in cache:
        scene = _publications_for((1,))
        occurrence = _in_memory_occurrence(scene.evidence)
        cache["proof"] = _mint_proof(occurrence, scene)
    return cache["proof"]


def test_result_rejects_foreign_records_and_values(tmp_path):
    with _collect_scene(tmp_path, "foreign.db") as scene:
        repository = scene.repository
        eligible = _projection_for(scene.store)
        result = SidecarCollectCompletionService(repository).complete_collect(
            _request(scene.proof)
        )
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
        assert representation.startswith("SidecarCollectCompletionResult(")
        assert "_mint" not in representation
        assert "ResultMint" not in representation
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            result.occurrence_id = "occ-dr-2"
        # A foreign completed record from another durable INTENT cannot
        # ride a committed result.
        with _collect_scene(
            tmp_path, "foreign-b.db", key_prefix="alt"
        ) as other:
            other_record = SidecarCollectCompletionService(
                other.repository
            ).complete_collect(_request(other.proof)).checkpoint
            assert other_record.occurrence_id == "occ-dr-1"
            assert other_record.checkpoint_id != record.checkpoint_id
            with pytest.raises(ValueError, match="sequence-5 predecessor"):
                SidecarCollectCompletionResult(
                    occurrence_id="occ-dr-1",
                    proof=scene.proof,
                    disposition=COMMITTED,
                    projection=eligible,
                    checkpoint=other_record,
                )
        for malformed in (_StrSub("occ-dr-1"), "", "   ", "x" * 257, 123):
            with pytest.raises(ValueError, match="bounded non-empty text"):
                SidecarCollectCompletionResult(
                    occurrence_id=malformed,
                    proof=scene.proof,
                    disposition=MISMATCH,
                    projection=eligible,
                    checkpoint=None,
                )
        for bad_disposition in ("committed", None, True):
            with pytest.raises(ValueError, match="member"):
                SidecarCollectCompletionResult(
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
        "trader.application.sidecar_collect_effect_proof",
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
        "SidecarCollectPublicationVerifier",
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
            assert node.attr != "PREPARE"
            assert node.attr != "SPAWN"
            assert node.attr != "register"
            assert node.attr != "sleep"
            assert node.attr != "verify_collect_effect"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id == "SidecarCheckpointCommand":
                    command_constructions += 1
                if node.func.id == "SidecarPhaseEffectProof":
                    proof_constructions += 1
                if node.func.id == "_validate_genuine_collect_proof":
                    handoff_calls += 1
                if node.func.id == "_ResultMint":
                    result_capability_constructions += 1
            if isinstance(node.func, ast.Attribute):
                if node.func.attr == "append_checkpoint":
                    append_calls += 1
                if node.func.attr == "get":
                    get_calls += 1
    assert append_calls == 1
    assert get_calls == 2
    assert command_constructions == 1
    assert proof_constructions == 0
    assert handoff_calls >= 3
    # The committed-result capability is minted at exactly one site.
    assert result_capability_constructions == 1


def test_request_exposes_no_policy_or_capability_fields():
    names = {
        field.name for field in dataclasses.fields(CompleteSidecarCollectRequest)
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
        "SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA",
        "CompleteSidecarCollectRequest",
        "SidecarCollectCommitUnknown",
        "SidecarCollectCompletionDisposition",
        "SidecarCollectCompletionPort",
        "SidecarCollectCompletionResult",
        "SidecarCollectCompletionService",
    ):
        assert name in package.__all__
        assert getattr(package, name) is not None
    # The genuine-proof handoff stays module-private: no public proof
    # constructor or validator is added to the package surface.
    assert "_validate_genuine_collect_proof" not in package.__all__
    assert not hasattr(package, "_validate_genuine_collect_proof")
