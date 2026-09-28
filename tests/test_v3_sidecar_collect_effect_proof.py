"""Hermetic V3-04V3b2a collect phase-effect proof foundation tests.

Every test runs against exact in-memory strict value fixtures — a
V3-04V1 sidecar occurrence whose prefix ends in the exact persisted
COLLECT INTENT, C2a ``AgentAcceptanceReceipt`` values, and C2b
``AgentPublicationRecord`` values — supplied through one fake of the
narrow read-only ``SidecarPhaseEffectProofSource`` Protocol. The
fakes are harness evidence only: they rebuild hermetic equivalents of
the already strict durable facts, never a production source. Coverage
follows the acceptance and adversarial matrix of the frozen contract
(``docs/architecture/
v3-04v3b2a-collect-phase-effect-proof-foundation-plan.md``):

1. positive proofs for one receipt/one output, one receipt/multiple
   ordered outputs, and multiple ordered receipts, with derived facts
   in the receipt's durable output order regardless of source order;
2. every request-to-durable-INTENT binding rejection, including
   kind/sequence absence and a non-collect checkpoint binding;
3. the complete evidence-failure set: absent receipt/publication,
   wrong type/subclass, PREPARED-only, duplicate/extra/missing/
   reordered/conflicting publication, cross-receipt record, wrong
   receipt fingerprint, incomplete/reordered source set, duplicate
   publication/output/target claims, receipt recorded after the
   INTENT, and publication committed before the INTENT;
4. deterministic repetition, per-field fingerprint sensitivity, order
   preservation, and the separate domain separators of the canonical
   fingerprint and proof-id derivations;
5. direct-construction, copied/subclass/duck capability, and
   masquerade rejections — no boolean, mapping, free text,
   ``GatewayOutcome``, bare result, or outside-receipt value can mint
   or impersonate a proof;
6. source absence, exception, wrong container/item, and inconsistent
   strict facts fail closed with fixed secret-safe text and no source
   value or exception text in the error;
7. closed import/API/source guards — no checkpoint append or
   ``COMPLETED`` construction, no repository/SQLite/runtime/filesystem/
   network/V2/strategy/risk/approval/execution surface;
8. strict fail-closed construction of the request, facts, and proof.

No real store, SQLite file, ``data/`` path, filesystem-under-test,
Agent, backend, network, runtime, V2, or production surface is
touched.
"""

import ast
import dataclasses
import hashlib
import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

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
    SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA,
    SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA,
    SIDECAR_COLLECT_PROOF_ID_SCHEMA,
    SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION,
    SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX,
    SidecarCollectPublicationFact,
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
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
)
from trader.persistence import (
    AgentAcceptanceReceipt,
    AgentPublicationRecord,
    AgentPublicationState,
)
from trader.persistence.agent_publication import (
    AgentPublicationBoundSource,
    AgentPublicationCommit,
    AgentPublicationIntent,
    AgentPublicationSourceBinding,
    build_publication_intent,
    derive_agent_publication_id,
    derive_publication_target_identity,
    derive_publication_temp_paths,
    publication_intent_semantic_fingerprint,
)
from trader.persistence.agent_receipt import (
    agent_acceptance_semantic_fingerprint,
    derive_agent_acceptance_receipt_id,
)

TASK_CREATED = datetime(2026, 9, 24, 10, 0, tzinfo=UTC)
RESULT_STARTED = TASK_CREATED + timedelta(minutes=5)
RESULT_FINISHED = RESULT_STARTED + timedelta(minutes=10)
CHECKED_AT = RESULT_FINISHED + timedelta(seconds=30)
RECORDED_AT = RESULT_FINISHED + timedelta(minutes=1)
INTENT_OCCURRED_AT = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
INTENT_RECORDED_AT = INTENT_OCCURRED_AT + timedelta(seconds=30)
PREPARED_AT = INTENT_OCCURRED_AT + timedelta(minutes=5)
COMMITTED_AT = INTENT_OCCURRED_AT + timedelta(minutes=10)
LATE_RECORDED_AT = INTENT_OCCURRED_AT + timedelta(minutes=1)
EARLY_COMMITTED_AT = INTENT_OCCURRED_AT - timedelta(seconds=1)
SHA_A = "a" * 64
PARENT_FINGERPRINT = "e" * 64
ROOT_IDENTITY = "c:/isolated/secret-root-xyz"
RESOLVED_ROOT = "C:/isolated/secret-root-xyz"
ROOT_DEVICE = 1001
ROOT_INODE = 2002
NONCE = "abcdef0123456789abcdef0123456789"
OUTPUT_DIGITS = "123456789abcdef0"


# -- fixture builders ---------------------------------------------------------


def _sidecar_job(
    *,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
    status: JobStatus = JobStatus.SCHEDULED,
) -> DomainJob:
    completed = status in (JobStatus.COMPLETED, JobStatus.FAILED)
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=occurrence_id,
            idempotency_key=f"idem-{job_id}",
        ),
        status=status,
        scheduled_at=TASK_CREATED + timedelta(minutes=10),
        deadline_at=TASK_CREATED + timedelta(hours=4),
        attempt_count=2 if completed else 0,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=TASK_CREATED,
        output_ref="runs/run-1/outputs.json" if status is JobStatus.COMPLETED else None,
        output_hash=SHA_A if status is JobStatus.COMPLETED else None,
        started_at=RESULT_STARTED if completed else None,
        completed_at=RESULT_FINISHED if completed else None,
    )


def _task(task_id: str, output_count: int) -> AgentTask:
    return AgentTask(
        contract_version=AGENT_CONTRACT_VERSION,
        identity=TaskIdentity(
            task_id=task_id, task_type="daily_review_judge", subject_id="occ-dr-1"
        ),
        model_request=ModelRequest(
            primary=ModelIdentity(provider="openclaw", model="glm-4.7"),
        ),
        input_refs=(ArtifactRef(ref="urn:agent:input-1", sha256="1" * 64),),
        created_at=TASK_CREATED,
        decision_cutoff=TASK_CREATED + timedelta(minutes=30),
        deadline=TASK_CREATED + timedelta(hours=2),
        tool_policy=ToolPolicy(
            capabilities=(ToolCapability.WEB_SEARCH,)
        ),
        output_schema=SchemaIdentity(
            name="judge-verdict", version=1, sha256="2" * 64
        ),
        expected_provenance=ExpectedProvenance(
            invocation_id=f"inv-{task_id}",
            prompt=ArtifactRef(ref="urn:agent:prompt", sha256="3" * 64),
            code_revision="4" * 40,
        ),
    )


def _receipt(
    *,
    task_id: str,
    output_count: int,
    recorded_at: datetime = RECORDED_AT,
) -> AgentAcceptanceReceipt:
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
        recorded_at=recorded_at,
    )


def _publication(
    receipt: AgentAcceptanceReceipt,
    output_index: int,
    *,
    key: str,
    target_path: str,
    committed_at: datetime = COMMITTED_AT,
    target_bytes: int = 2048,
) -> AgentPublicationRecord:
    """One exact COMMITTED record selecting one receipt output."""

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
            committed_at=committed_at,
        ),
    )


def _prepared_only(
    receipt: AgentAcceptanceReceipt,
    output_index: int,
    *,
    key: str,
    target_path: str,
) -> AgentPublicationRecord:
    record = _publication(
        receipt, output_index, key=key, target_path=target_path
    )
    return AgentPublicationRecord(
        publication_id=record.publication_id,
        state=AgentPublicationState.PREPARED,
        intent=record.intent,
        commit=None,
    )


def _forged_record(
    receipt: AgentAcceptanceReceipt,
    output_index: int,
    *,
    key: str,
    target_path: str,
    sources: tuple[ArtifactRef, ...],
    receipt_fingerprint: str | None = None,
    receipt_id: str | None = None,
    committed_at: datetime = COMMITTED_AT,
) -> AgentPublicationRecord:
    """A validly constructed record with attacker-chosen bindings.

    ``sources`` overrides the bound source tuple (order/content), and
    the receipt binding fields may be repointed, exactly like the
    mismatched-publication fixtures of the reviewed V3-04A tests.
    """

    bound = tuple(
        AgentPublicationBoundSource(
            output_ref=output.ref,
            sha256=output.sha256,
            source_path=f"staging/forged-{index}.json",
        )
        for index, output in enumerate(sources)
    )
    bound_receipt_id = receipt.receipt_id if receipt_id is None else receipt_id
    bound_fingerprint = (
        receipt.semantic_fingerprint
        if receipt_fingerprint is None
        else receipt_fingerprint
    )
    selected = bound[output_index]
    fingerprint = publication_intent_semantic_fingerprint(
        receipt_id=bound_receipt_id,
        receipt_fingerprint=bound_fingerprint,
        sources=bound,
        selected_index=output_index,
        selected_output_ref=selected.output_ref,
        selected_output_sha256=selected.sha256,
        root_identity=ROOT_IDENTITY,
        root_device=ROOT_DEVICE,
        root_inode=ROOT_INODE,
        target_path=target_path,
    )
    publication_id = derive_agent_publication_id(key, fingerprint)
    marker_path, snapshot_path = derive_publication_temp_paths(
        publication_id, NONCE
    )
    intent = AgentPublicationIntent(
        intent_schema_version=1,
        publication_id=publication_id,
        idempotency_key=key,
        semantic_fingerprint=fingerprint,
        receipt_id=bound_receipt_id,
        receipt_fingerprint=bound_fingerprint,
        sources=bound,
        selected_index=output_index,
        selected_output_ref=selected.output_ref,
        selected_output_sha256=selected.sha256,
        root_identity=ROOT_IDENTITY,
        resolved_root=RESOLVED_ROOT,
        root_device=ROOT_DEVICE,
        root_inode=ROOT_INODE,
        target_path=target_path,
        marker_path=marker_path,
        snapshot_path=snapshot_path,
        nonce=NONCE,
        prepared_at=PREPARED_AT,
    )
    return AgentPublicationRecord(
        publication_id=publication_id,
        state=AgentPublicationState.COMMITTED,
        intent=intent,
        commit=AgentPublicationCommit(
            commit_schema_version=1,
            publication_id=publication_id,
            intent_fingerprint=fingerprint,
            receipt_id=bound_receipt_id,
            receipt_fingerprint=bound_fingerprint,
            selected_output_ref=selected.output_ref,
            selected_output_sha256=selected.sha256,
            root_identity=ROOT_IDENTITY,
            target_identity=derive_publication_target_identity(
                ROOT_IDENTITY, target_path
            ),
            target_bytes=2048,
            target_device=3003,
            target_inode=4004,
            committed_at=committed_at,
        ),
    )


def _checkpoints(
    *,
    occurrence_id: str,
    job_id: str,
    evidence: tuple[SidecarEvidenceRef, ...],
    count: int = 5,
) -> tuple[SidecarCheckpointRecord, ...]:
    """The first ``count`` boundaries; sequence 5 binds the evidence."""

    records: list[SidecarCheckpointRecord] = []
    for sequence, (phase, kind) in enumerate(
        SIDECAR_CHECKPOINT_SEQUENCE[:count], start=1
    ):
        row_evidence = evidence if sequence == 5 else (
            SidecarEvidenceRef(ref=f"evidence://fx-{sequence}", sha256=SHA_A),
        )
        occurred_at = (
            INTENT_OCCURRED_AT
            if sequence == 5
            else INTENT_OCCURRED_AT - timedelta(minutes=(6 - sequence) * 10)
        )
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=f"scp-{occurrence_id}-{sequence}",
                schema_version=1,
                occurrence_id=occurrence_id,
                parent_job_id=job_id,
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=f"fx-idem-{sequence}",
                operation_key=f"fx-op-{sequence}",
                semantic_fingerprint=hashlib.sha256(
                    f"{occurrence_id}:{sequence}".encode()
                ).hexdigest(),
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
    return tuple(records)


def _occurrence(
    evidence: tuple[SidecarEvidenceRef, ...],
    *,
    occurrence_id: str = "occ-dr-1",
    job_id: str = "job-dr-1",
    parent_status: JobStatus = JobStatus.SCHEDULED,
    parent_fingerprint: str = PARENT_FINGERPRINT,
    chain: int = 5,
) -> DailyReviewSidecarOccurrence:
    return DailyReviewSidecarOccurrence(
        occurrence_id=occurrence_id,
        occurrence_schema_version=1,
        parent_job=_sidecar_job(
            job_id=job_id, occurrence_id=occurrence_id, status=parent_status
        ),
        parent_job_fingerprint=parent_fingerprint,
        registered_at=TASK_CREATED,
        checkpoints=_checkpoints(
            occurrence_id=occurrence_id, job_id=job_id, evidence=evidence,
            count=chain,
        ),
    )


def _scene(
    *,
    output_counts: tuple[int, ...] = (2,),
    occurrence_id: str = "occ-dr-1",
    job_id: str = "job-dr-1",
    parent_status: JobStatus = JobStatus.SCHEDULED,
    committed_at: datetime = COMMITTED_AT,
    target_bytes: int = 2048,
    reverse_publications: bool = False,
) -> SimpleNamespace:
    """One complete hermetic scene: occurrence, receipts, publications."""

    receipts = tuple(
        _receipt(task_id=f"task-collect-{index}", output_count=count)
        for index, count in enumerate(output_counts)
    )
    evidence = tuple(
        SidecarEvidenceRef(
            ref=receipt.receipt_id, sha256=receipt.semantic_fingerprint
        )
        for receipt in receipts
    )
    occurrence = _occurrence(
        evidence,
        occurrence_id=occurrence_id,
        job_id=job_id,
        parent_status=parent_status,
    )
    publications: list[AgentPublicationRecord] = []
    for receipt in receipts:
        task_id = receipt.task.identity.task_id
        rows = [
            _publication(
                receipt,
                index,
                key=f"pub-secret-key-{task_id}-{index}",
                target_path=f"published/{task_id}-{index}.json",
                committed_at=committed_at,
                target_bytes=target_bytes,
            )
            for index in range(len(receipt.outputs))
        ]
        if reverse_publications:
            rows.reverse()
        publications.extend(rows)
    return SimpleNamespace(
        occurrence=occurrence,
        receipts=receipts,
        evidence=evidence,
        publications=tuple(publications),
        request=_request_for(occurrence),
    )


def _request_for(
    occurrence: DailyReviewSidecarOccurrence,
) -> VerifySidecarCollectEffectRequest:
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


class FakeSource:
    """In-memory double of the narrow read-only proof-source Protocol."""

    def __init__(
        self,
        *,
        occurrences: tuple[DailyReviewSidecarOccurrence, ...] = (),
        receipts: tuple[AgentAcceptanceReceipt, ...] = (),
        publications: tuple[AgentPublicationRecord, ...] = (),
    ) -> None:
        self._occurrences = {
            occurrence.occurrence_id: occurrence for occurrence in occurrences
        }
        self._receipts = {
            receipt.receipt_id: receipt for receipt in receipts
        }
        listings: dict[str, list[AgentPublicationRecord]] = {}
        for record in publications:
            listings.setdefault(record.intent.receipt_id, []).append(record)
        self._listings = {
            receipt_id: tuple(rows) for receipt_id, rows in listings.items()
        }
        self.calls: list[tuple[str, str]] = []

    def get_occurrence(self, occurrence_id: str):
        self.calls.append(("get_occurrence", occurrence_id))
        return self._occurrences.get(occurrence_id)

    def get_acceptance_receipt(self, receipt_id: str):
        self.calls.append(("get_acceptance_receipt", receipt_id))
        return self._receipts.get(receipt_id)

    def get_publications_for_receipt(self, receipt_id: str):
        self.calls.append(("get_publications_for_receipt", receipt_id))
        return self._listings.get(receipt_id, ())


class RaisingSource(FakeSource):
    """Raises one fixed value-bearing error on a chosen read."""

    def __init__(self, scene, read_name: str, error: BaseException) -> None:
        super().__init__(
            occurrences=(scene.occurrence,),
            receipts=scene.receipts,
            publications=scene.publications,
        )
        self._read_name = read_name
        self._error = error

    def _maybe_raise(self, name: str, receipt_id: str = "") -> None:
        self.calls.append((name, receipt_id))
        if name == self._read_name:
            raise self._error

    def get_occurrence(self, occurrence_id: str):
        self._maybe_raise("get_occurrence", occurrence_id)
        return self._occurrences.get(occurrence_id)

    def get_acceptance_receipt(self, receipt_id: str):
        self._maybe_raise("get_acceptance_receipt", receipt_id)
        return self._receipts.get(receipt_id)

    def get_publications_for_receipt(self, receipt_id: str):
        self._maybe_raise("get_publications_for_receipt", receipt_id)
        return self._listings.get(receipt_id, ())


def _verify(scene):
    source = FakeSource(
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=scene.publications,
    )
    return SidecarCollectPublicationVerifier(source).verify_collect_effect(
        scene.request
    ), source


def _rejects(scene, message: str, **source_overrides) -> None:
    verifier = SidecarCollectPublicationVerifier(
        FakeSource(**source_overrides)
    )
    with pytest.raises(SidecarPhaseEffectProofRejection, match=message) as excinfo:
        verifier.verify_collect_effect(scene.request)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


# -- 1. positive proofs -------------------------------------------------------


def test_proves_one_receipt_one_output():
    scene = _scene(output_counts=(1,))
    proof, source = _verify(scene)
    intent = scene.occurrence.checkpoints[4]
    receipt = scene.receipts[0]

    assert proof.proof_contract_version == 1
    assert (
        proof.verifier_identity
        is SidecarPhaseEffectVerifierIdentity.COLLECT_C2A_C2B_PUBLICATIONS
    )
    assert proof.verifier_version == 1
    assert proof.occurrence_id == scene.occurrence.occurrence_id
    assert proof.parent_job_identity == scene.occurrence.parent_job.identity
    assert proof.parent_job_fingerprint == PARENT_FINGERPRINT
    assert proof.intent_checkpoint_id == intent.checkpoint_id
    assert proof.intent_fingerprint == intent.semantic_fingerprint
    assert proof.phase is SidecarPhase.COLLECT
    assert proof.intent_idempotency_key == intent.idempotency_key
    assert proof.operation_key == intent.operation_key
    assert proof.evidence == intent.evidence

    assert len(proof.receipt_facts) == 1
    fact = proof.receipt_facts[0]
    assert fact.receipt_id == receipt.receipt_id
    assert fact.receipt_fingerprint == receipt.semantic_fingerprint
    assert fact.recorded_at == receipt.recorded_at
    assert len(fact.publications) == 1
    publication = fact.publications[0]
    record = scene.publications[0]
    assert publication.publication_id == record.publication_id
    assert (
        publication.publication_intent_fingerprint
        == record.intent.semantic_fingerprint
    )
    assert publication.receipt_id == receipt.receipt_id
    assert publication.receipt_fingerprint == receipt.semantic_fingerprint
    assert publication.output_ref == receipt.outputs[0].ref
    assert publication.output_sha256 == receipt.outputs[0].sha256
    assert publication.target_identity == record.commit.target_identity
    assert publication.prepared_at == PREPARED_AT
    assert publication.committed_at == COMMITTED_AT
    # Exactly one occurrence read and one bounded traversal.
    assert ("get_occurrence", "occ-dr-1") in source.calls
    assert ("get_acceptance_receipt", receipt.receipt_id) in source.calls
    assert ("get_publications_for_receipt", receipt.receipt_id) in source.calls


def test_proves_one_receipt_multiple_ordered_outputs_regardless_of_source_order():
    scene = _scene(output_counts=(3,), reverse_publications=True)
    proof, _ = _verify(scene)
    receipt = scene.receipts[0]

    assert len(proof.receipt_facts) == 1
    fact = proof.receipt_facts[0]
    # Derived facts follow the receipt's durable output order, never the
    # source listing order (which the fixture deliberately reversed).
    assert tuple(item.output_ref for item in fact.publications) == tuple(
        output.ref for output in receipt.outputs
    )
    for item, output in zip(fact.publications, receipt.outputs):
        assert item.output_sha256 == output.sha256
    identities = {item.publication_id for item in fact.publications}
    assert len(identities) == 3
    targets = [item.target_identity for item in fact.publications]
    assert len(set(targets)) == 3


def test_proves_multiple_ordered_receipts_in_intent_evidence_order():
    scene = _scene(output_counts=(1, 3, 2))
    proof, _ = _verify(scene)

    assert tuple(fact.receipt_id for fact in proof.receipt_facts) == tuple(
        receipt.receipt_id for receipt in scene.receipts
    )
    assert tuple(
        (fact.receipt_id, len(fact.publications))
        for fact in proof.receipt_facts
    ) == (
        (scene.receipts[0].receipt_id, 1),
        (scene.receipts[1].receipt_id, 3),
        (scene.receipts[2].receipt_id, 2),
    )
    all_publication_ids = [
        publication.publication_id
        for fact in proof.receipt_facts
        for publication in fact.publications
    ]
    assert len(set(all_publication_ids)) == 6


def test_proof_is_independent_of_parent_operational_status():
    for status in (JobStatus.SCHEDULED, JobStatus.COMPLETED):
        scene = _scene(output_counts=(1,), parent_status=status)
        proof, _ = _verify(scene)
        assert proof.parent_job_identity == scene.occurrence.parent_job.identity
    # The proof asserts only the collect publication effect: the parent
    # completion status changes nothing about minting.


# -- 2. request-to-durable-INTENT binding rejections --------------------------


def _binding_mutations(scene):
    occurrence = scene.occurrence
    intent = occurrence.checkpoints[4]
    other_identity = dataclasses.replace(
        occurrence.parent_job.identity, job_id="job-dr-2"
    )
    return {
        "occurrence": {"occurrence_id": "occ-dr-2"},
        "parent-identity": {"parent_job_identity": other_identity},
        "parent-fingerprint": {"parent_job_fingerprint": "9" * 64},
        "checkpoint-id": {"intent_checkpoint_id": "scp-other"},
        "intent-fingerprint": {"intent_fingerprint": "9" * 64},
        "idempotency-key": {"intent_idempotency_key": "fx-idem-other"},
        "operation-key": {"operation_key": "fx-op-other"},
        "evidence-digest": {
            "evidence": (
                SidecarEvidenceRef(
                    ref=intent.evidence[0].ref, sha256="9" * 64
                ),
            )
        },
        "evidence-ref": {
            "evidence": (
                SidecarEvidenceRef(
                    ref="agrec_" + "9" * 64, sha256=intent.evidence[0].sha256
                ),
            )
        },
    }


def test_request_binding_mismatches_reject_with_fixed_text():
    scene = _scene(output_counts=(1,))
    mutations = _binding_mutations(scene)
    # The wrong-occurrence mutation targets an id the source has never
    # registered, so it resolves to the distinct absence outcome below —
    # not to the binding comparison.
    wrong_occurrence = mutations.pop("occurrence")
    for overrides in mutations.values():
        request = dataclasses.replace(scene.request, **overrides)
        with pytest.raises(
            SidecarPhaseEffectProofRejection, match="durable facts win"
        ):
            SidecarCollectPublicationVerifier(
                FakeSource(
                    occurrences=(scene.occurrence,),
                    receipts=scene.receipts,
                    publications=scene.publications,
                )
            ).verify_collect_effect(request)
    with pytest.raises(
        SidecarPhaseEffectProofRejection,
        match="is not registered in this proof source",
    ):
        SidecarCollectPublicationVerifier(
            FakeSource(
                occurrences=(scene.occurrence,),
                receipts=scene.receipts,
                publications=scene.publications,
            )
        ).verify_collect_effect(
            dataclasses.replace(scene.request, **wrong_occurrence)
        )


def test_reordered_or_partial_evidence_rejects():
    scene = _scene(output_counts=(1, 1))
    intent = scene.occurrence.checkpoints[4]
    assert len(intent.evidence) == 2
    reversed_evidence = tuple(reversed(intent.evidence))
    for evidence in (reversed_evidence, intent.evidence[:1]):
        assert evidence != intent.evidence
        request = dataclasses.replace(scene.request, evidence=evidence)
        with pytest.raises(
            SidecarPhaseEffectProofRejection, match="durable facts win"
        ):
            SidecarCollectPublicationVerifier(
                FakeSource(
                    occurrences=(scene.occurrence,),
                    receipts=scene.receipts,
                    publications=scene.publications,
                )
            ).verify_collect_effect(request)


def test_absence_of_collect_intent_at_fixed_sequence_rejects():
    scene = _scene(output_counts=(1,))
    evidence = scene.occurrence.checkpoints[4].evidence
    for chain in (0, 4):
        short = _occurrence(evidence, chain=chain)
        assert len(short.checkpoints) < 5
        _rejects(
            scene,
            "no persisted COLLECT INTENT",
            occurrences=(short,),
        )


def test_request_binding_a_non_collect_checkpoint_rejects():
    # A longer prefix whose sequence-7 finalize INTENT exists: naming
    # that checkpoint still fails the exact sequence-5 binding.
    scene = _scene(output_counts=(1,))
    evidence = scene.occurrence.checkpoints[4].evidence
    longer = _occurrence(evidence, chain=7)
    finalize = longer.checkpoints[6]
    assert finalize.phase is SidecarPhase.FINALIZE
    request = dataclasses.replace(
        _request_for(longer),
        intent_checkpoint_id=finalize.checkpoint_id,
        intent_fingerprint=finalize.semantic_fingerprint,
    )
    _rejects(
        SimpleNamespace(request=request),
        "durable facts win",
        occurrences=(longer,),
        receipts=scene.receipts,
        publications=scene.publications,
    )


def test_wrong_contract_identity_or_version_rejects_at_construction():
    scene = _scene(output_counts=(1,))
    for overrides in (
        {"proof_contract_version": 2},
        {"proof_contract_version": True},
        {"verifier_version": 0},
        {"verifier_version": "1"},
        {"phase": SidecarPhase.FINALIZE},
        {"phase": "collect"},
    ):
        with pytest.raises(ValueError):
            dataclasses.replace(scene.request, **overrides)
    with pytest.raises(ValueError):
        SidecarPhaseEffectVerifierIdentity("collect.spawn-manifest")
    assert (
        SidecarPhaseEffectVerifierIdentity.COLLECT_C2A_C2B_PUBLICATIONS.value
        == "collect.c2a-c2b-publications"
    )


def test_absent_occurrence_is_a_distinct_fail_closed_outcome():
    scene = _scene(output_counts=(1,))
    _rejects(
        scene,
        "is not registered in this proof source",
        receipts=scene.receipts,
        publications=scene.publications,
    )


# -- 3. evidence failures -----------------------------------------------------


def test_absent_receipt_rejects():
    scene = _scene(output_counts=(1,))
    _rejects(
        scene,
        "acceptance receipt is absent",
        occurrences=(scene.occurrence,),
        publications=scene.publications,
    )


def test_absent_publications_reject():
    scene = _scene(output_counts=(1,))
    _rejects(
        scene,
        "has no publication records",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
    )


def test_prepared_only_publication_rejects():
    scene = _scene(output_counts=(1,))
    prepared = _prepared_only(
        scene.receipts[0],
        0,
        key="pub-prepared-key",
        target_path="published/prepared.json",
    )
    _rejects(
        scene,
        "is not COMMITTED",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=(prepared,),
    )


def test_duplicate_publication_identity_rejects():
    scene = _scene(output_counts=(2,))
    _rejects(
        scene,
        "repeat a publication identity",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=scene.publications + scene.publications[:1],
    )


def test_extra_or_repeated_output_claim_rejects():
    scene = _scene(output_counts=(2,))
    extra = _publication(
        scene.receipts[0],
        0,
        key="pub-extra-key",
        target_path="published/extra.json",
    )
    _rejects(
        scene,
        "repeat one receipt output claim",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=scene.publications + (extra,),
    )


def test_missing_publication_coverage_rejects():
    scene = _scene(output_counts=(2,))
    _rejects(
        scene,
        "has no COMMITTED publication",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=scene.publications[:1],
    )


def test_cross_receipt_publication_rejects():
    scene = _scene(output_counts=(1, 1))
    foreign = scene.publications[1]
    assert foreign.intent.receipt_id != scene.receipts[0].receipt_id

    class CrossListingSource(FakeSource):
        """Lists another receipt's committed record under this receipt."""

        def get_publications_for_receipt(self, receipt_id: str):
            self.calls.append(("get_publications_for_receipt", receipt_id))
            if receipt_id == scene.receipts[0].receipt_id:
                return (scene.publications[0], foreign)
            return self._listings.get(receipt_id, ())

    with pytest.raises(
        SidecarPhaseEffectProofRejection,
        match="does not bind its acceptance receipt",
    ):
        SidecarCollectPublicationVerifier(
            CrossListingSource(
                occurrences=(scene.occurrence,),
                receipts=scene.receipts,
            )
        ).verify_collect_effect(scene.request)


def test_wrong_receipt_fingerprint_publication_rejects():
    scene = _scene(output_counts=(1,))
    receipt = scene.receipts[0]
    forged = _forged_record(
        receipt,
        0,
        key="pub-wrong-fingerprint-key",
        target_path="published/wrong-fingerprint.json",
        sources=receipt.outputs,
        receipt_fingerprint="9" * 64,
    )
    assert forged.intent.receipt_id == receipt.receipt_id
    assert forged.intent.receipt_fingerprint != receipt.semantic_fingerprint
    _rejects(
        scene,
        "does not bind the acceptance receipt fingerprint",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=(forged,),
    )


def test_reordered_source_set_publication_rejects():
    scene = _scene(output_counts=(3,))
    receipt = scene.receipts[0]
    forged = _forged_record(
        receipt,
        2,
        key="pub-reordered-sources-key",
        target_path="published/reordered-sources.json",
        sources=tuple(reversed(receipt.outputs)),
    )
    _rejects(
        scene,
        "does not bind the complete ordered receipt outputs",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=tuple(
            record
            for record in scene.publications[1:]
        ) + (forged,),
    )


def test_incomplete_source_set_publication_rejects():
    scene = _scene(output_counts=(2,))
    receipt = scene.receipts[0]
    forged = _forged_record(
        receipt,
        0,
        key="pub-short-sources-key",
        target_path="published/short-sources.json",
        sources=receipt.outputs[:1],
    )
    _rejects(
        scene,
        "does not bind the complete ordered receipt outputs",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=(forged,),
    )


def test_conflicting_target_identity_rejects():
    scene = _scene(output_counts=(2,))
    receipt = scene.receipts[0]
    squatter = _publication(
        receipt,
        1,
        key="pub-squatter-key",
        target_path=scene.publications[0].intent.target_path,
    )
    assert squatter.publication_id != scene.publications[0].publication_id
    assert (
        squatter.commit.target_identity
        == scene.publications[0].commit.target_identity
    )
    _rejects(
        scene,
        "conflict on one target identity",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=(scene.publications[0], squatter),
    )


def test_conflicting_target_identity_across_receipts_rejects():
    scene = _scene(output_counts=(1, 1))
    rival = _publication(
        scene.receipts[1],
        0,
        key="pub-rival-key",
        target_path=scene.publications[0].intent.target_path,
    )
    _rejects(
        scene,
        "conflict on one target identity",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=(scene.publications[0], rival),
    )


def test_receipt_recorded_after_intent_rejects():
    late = _receipt(task_id="task-late", output_count=1, recorded_at=LATE_RECORDED_AT)
    evidence = (
        SidecarEvidenceRef(ref=late.receipt_id, sha256=late.semantic_fingerprint),
    )
    occurrence = _occurrence(evidence)
    request = _request_for(occurrence)
    late_publication = _publication(
        late,
        0,
        key="pub-late-key",
        target_path="published/late.json",
    )
    _rejects(
        SimpleNamespace(request=request),
        "was recorded after the COLLECT INTENT",
        occurrences=(occurrence,),
        receipts=(late,),
        publications=(late_publication,),
    )


def test_publication_committed_before_intent_rejects():
    scene = _scene(output_counts=(1,))
    early = _publication(
        scene.receipts[0],
        0,
        key="pub-early-key",
        target_path="published/early.json",
        committed_at=EARLY_COMMITTED_AT,
    )
    _rejects(
        scene,
        "committed before the COLLECT INTENT",
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=(early,),
    )


# -- 4. determinism and derivation -------------------------------------------


def _sha256(payload) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def test_repeated_verification_is_deterministic():
    scene = _scene(output_counts=(1, 3))
    first, _ = _verify(scene)
    second, _ = _verify(scene)
    assert first is not second
    assert first.proof_id == second.proof_id
    assert first.proof_fingerprint == second.proof_fingerprint
    assert first == second
    assert hash(first) == hash(second)
    assert first.proof_id.startswith(SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX)
    assert len(first.proof_id) == len(SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX) + 64
    assert first.proof_id != first.proof_fingerprint


def test_every_covered_field_changes_the_fingerprint():
    base = _scene(output_counts=(1,))
    base_proof, _ = _verify(base)
    variants = (
        _scene(output_counts=(1,), occurrence_id="occ-dr-2"),
        _scene(output_counts=(1,), job_id="job-dr-2"),
        _scene(output_counts=(1,), committed_at=COMMITTED_AT + timedelta(seconds=1)),
        _scene(output_counts=(1,), target_bytes=4096),
    )
    for variant in variants:
        proof, _ = _verify(variant)
        assert proof.proof_fingerprint != base_proof.proof_fingerprint
    # A different receipt set (different evidence) changes it too.
    wider = _scene(output_counts=(1, 1))
    wider_proof, _ = _verify(wider)
    assert wider_proof.proof_fingerprint != base_proof.proof_fingerprint


def test_evidence_order_is_semantic():
    one = _scene(output_counts=(1, 1))
    receipts = one.receipts
    evidence_a = one.evidence
    evidence_b = tuple(reversed(evidence_a))
    occurrence_a = one.occurrence
    occurrence_b = _occurrence(evidence_b)
    # Identical checkpoint identities and fact sets, opposite evidence
    # order: both verify, the fingerprints differ by order alone.
    assert occurrence_a.checkpoints[4].evidence == evidence_a
    assert occurrence_b.checkpoints[4].evidence == evidence_b
    proof_a, _ = _verify(
        SimpleNamespace(
            occurrence=occurrence_a,
            receipts=receipts,
            publications=one.publications,
            request=_request_for(occurrence_a),
        )
    )
    proof_b, _ = _verify(
        SimpleNamespace(
            occurrence=occurrence_b,
            receipts=receipts,
            publications=one.publications,
            request=_request_for(occurrence_b),
        )
    )
    assert proof_a.receipt_facts != proof_b.receipt_facts
    assert proof_a.proof_fingerprint != proof_b.proof_fingerprint
    assert proof_a.intent_checkpoint_id == proof_b.intent_checkpoint_id


def test_proof_id_derivation_uses_a_separate_domain_separator():
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    assert SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA != SIDECAR_COLLECT_PROOF_ID_SCHEMA
    assert SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA not in (
        SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA,
        SIDECAR_COLLECT_PROOF_ID_SCHEMA,
    )
    expected_id = SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX + _sha256(
        {
            "$schema": SIDECAR_COLLECT_PROOF_ID_SCHEMA,
            "intent_checkpoint_id": proof.intent_checkpoint_id,
            "proof_fingerprint": proof.proof_fingerprint,
        }
    )
    assert proof.proof_id == expected_id


def test_publication_commit_digest_is_a_deterministic_projection():
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    commit = scene.publications[0].commit
    canonical_commit = json.dumps(
        {
            "$schema": "v3.agent-publication.commit.v1",
            "commit_schema_version": commit.commit_schema_version,
            "committed_at": commit.committed_at.isoformat().replace("+00:00", "Z"),
            "intent_fingerprint": commit.intent_fingerprint,
            "publication_id": commit.publication_id,
            "receipt_fingerprint": commit.receipt_fingerprint,
            "receipt_id": commit.receipt_id,
            "root_identity": commit.root_identity,
            "selected": {
                "ref": commit.selected_output_ref,
                "sha256": commit.selected_output_sha256,
            },
            "target_bytes": commit.target_bytes,
            "target_device": format(commit.target_device, "x"),
            "target_identity": commit.target_identity,
            "target_inode": format(commit.target_inode, "x"),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    expected_digest = _sha256(
        {
            "$schema": SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA,
            "commit": canonical_commit,
        }
    )
    assert (
        proof.receipt_facts[0].publications[0].publication_commit_digest
        == expected_digest
    )


# -- 5. no masquerade or direct mint ------------------------------------------


class _DuckMint:
    """Duck-typed capability stand-in carrying the same method name."""

    def proves(self, proof_fingerprint: str, proof_id: str) -> bool:
        return True


class _SubMint(proof_module._ProofMint):
    """Subclass capability: rejected by the exact-type check."""


def test_direct_construction_cannot_mint_a_proof():
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    fields = {
        field.name: getattr(proof, field.name)
        for field in dataclasses.fields(proof)
        if field.name != "_mint"
    }
    for bad_mint in (
        None,
        object(),
        _DuckMint(),
        "capability",
        {"proof_fingerprint": proof.proof_fingerprint},
    ):
        with pytest.raises(ValueError, match="minted only by the verifier"):
            SidecarPhaseEffectProof(**fields, _mint=bad_mint)
    with pytest.raises(TypeError):
        SidecarPhaseEffectProof(**fields)


def test_copied_or_subclass_capability_cannot_mint_another_proof():
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    genuine = proof._mint
    assert genuine.proves(proof.proof_fingerprint, proof.proof_id)
    # Same capability, different semantics: the binding rejects.
    other = _scene(output_counts=(1,), target_bytes=4096)
    other_proof, _ = _verify(other)
    assert other_proof.proof_fingerprint != proof.proof_fingerprint
    fields = {
        field.name: getattr(other_proof, field.name)
        for field in dataclasses.fields(other_proof)
        if field.name != "_mint"
    }
    with pytest.raises(ValueError, match="minted only by the verifier"):
        SidecarPhaseEffectProof(**fields, _mint=genuine)
    # A subclass capability is constructible only outside the supported
    # API and still cannot mint a proof.
    sub = _SubMint(
        proof_module._PROOF_MINT_TOKEN,
        proof_fingerprint=other_proof.proof_fingerprint,
        proof_id=other_proof.proof_id,
    )
    with pytest.raises(ValueError, match="minted only by the verifier"):
        SidecarPhaseEffectProof(**fields, _mint=sub)
    # Tampering a minted proof's fields breaks the fingerprint binding.
    with pytest.raises(ValueError, match="must match the proof semantics"):
        dataclasses.replace(proof, occurrence_id="occ-dr-2")


def test_proof_hides_the_capability_and_rejects_mutation():
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    representation = repr(proof)
    assert "_mint" not in representation
    assert "ProofMint" not in representation
    assert "proof_fingerprint=" in representation
    # Never equal to foreign values of any shape.
    assert proof != scene.receipts[0]
    assert proof != {"proof_id": proof.proof_id}
    assert proof != (proof.proof_id,)
    assert proof != True  # noqa: E712 - bool masquerade check
    assert proof is not True
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        proof.occurrence_id = "occ-dr-2"
    with pytest.raises((AttributeError, TypeError)):
        proof.extra = "forbidden"


def test_non_request_inputs_are_refused_by_the_verifier():
    scene = _scene(output_counts=(1,))
    source = FakeSource(
        occurrences=(scene.occurrence,),
        receipts=scene.receipts,
        publications=scene.publications,
    )
    verifier = SidecarCollectPublicationVerifier(source)
    for bad_request in (
        None,
        True,
        {"occurrence_id": "occ-dr-1"},
        ("occ-dr-1",),
        "verify collect effect",
        # A process-status scalar is never a verifier request.
        0,
        # A gateway failure outcome, a bare AgentResult, and route-only
        # ArtifactRef evidence are invocation evidence, never requests.
        GatewayOutcome(reason=GatewayReason.BACKEND_ERROR),
        scene.receipts[0].result,
        ArtifactRef(ref="urn:agent:route-only", sha256="7" * 64),
        scene.occurrence,
        scene.receipts[0],
    ):
        with pytest.raises(TypeError, match="VerifySidecarCollectEffectRequest"):
            verifier.verify_collect_effect(bad_request)
    with pytest.raises(
        TypeError, match="requires a source exposing get_occurrence"
    ):
        SidecarCollectPublicationVerifier(object())


# -- 6. source failure suppression --------------------------------------------


SECRET_SENTINEL = "BOOM-SECRET-sentinel-token"


def test_source_exceptions_are_suppressed_behind_fixed_text():
    scene = _scene(output_counts=(1,))
    for read_name in (
        "get_occurrence",
        "get_acceptance_receipt",
        "get_publications_for_receipt",
    ):
        source = RaisingSource(
            scene, read_name, RuntimeError(SECRET_SENTINEL)
        )
        with pytest.raises(
            SidecarPhaseEffectProofRejection, match="the proof source failed"
        ) as excinfo:
            SidecarCollectPublicationVerifier(
                source
            ).verify_collect_effect(scene.request)
        assert SECRET_SENTINEL not in str(excinfo.value)
        assert SECRET_SENTINEL not in repr(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True


def test_inexact_source_values_fail_closed():
    scene = _scene(output_counts=(1,))

    class MappingOccurrenceSource(FakeSource):
        def get_occurrence(self, occurrence_id: str):
            self.calls.append(("get_occurrence", occurrence_id))
            return {"occurrence_id": occurrence_id}

    with pytest.raises(
        SidecarPhaseEffectProofRejection, match="returned an inexact value"
    ):
        SidecarCollectPublicationVerifier(
            MappingOccurrenceSource(
                receipts=scene.receipts, publications=scene.publications
            )
        ).verify_collect_effect(scene.request)

    class SubReceipt(AgentAcceptanceReceipt):
        pass

    sub_receipt = SubReceipt(
        **{
            field.name: getattr(scene.receipts[0], field.name)
            for field in dataclasses.fields(scene.receipts[0])
        }
    )
    assert type(sub_receipt) is not AgentAcceptanceReceipt
    with pytest.raises(
        SidecarPhaseEffectProofRejection, match="returned an inexact value"
    ):
        SidecarCollectPublicationVerifier(
            FakeSource(
                occurrences=(scene.occurrence,),
                receipts=(sub_receipt,),
                publications=scene.publications,
            )
        ).verify_collect_effect(scene.request)

    class ListingSource(FakeSource):
        def get_publications_for_receipt(self, receipt_id: str):
            self.calls.append(("get_publications_for_receipt", receipt_id))
            return list(self._listings.get(receipt_id, ()))

    with pytest.raises(
        SidecarPhaseEffectProofRejection, match="returned an inexact value"
    ):
        SidecarCollectPublicationVerifier(
            ListingSource(
                occurrences=(scene.occurrence,),
                receipts=scene.receipts,
                publications=scene.publications,
            )
        ).verify_collect_effect(scene.request)

    class ContaminatedSource(FakeSource):
        def get_publications_for_receipt(self, receipt_id: str):
            self.calls.append(("get_publications_for_receipt", receipt_id))
            return ("not-a-record",)

    with pytest.raises(
        SidecarPhaseEffectProofRejection, match="returned an inexact value"
    ):
        SidecarCollectPublicationVerifier(
            ContaminatedSource(
                occurrences=(scene.occurrence,),
                receipts=scene.receipts,
            )
        ).verify_collect_effect(scene.request)


def test_rejections_never_echo_values_or_secrets():
    scene = _scene(output_counts=(1,))
    intent = scene.occurrence.checkpoints[4]
    probes = (
        ("durable facts win", dataclasses.replace(scene.request, operation_key="x")),
    )
    for message, request in probes:
        with pytest.raises(
            SidecarPhaseEffectProofRejection, match=message
        ) as excinfo:
            SidecarCollectPublicationVerifier(
                FakeSource(
                    occurrences=(scene.occurrence,),
                    receipts=scene.receipts,
                    publications=scene.publications,
                )
            ).verify_collect_effect(request)
        text = str(excinfo.value)
        assert intent.operation_key not in text
        assert "fx-op-5" not in text
        assert SECRET_SENTINEL not in text


# -- 7. closed source and import surface --------------------------------------


def test_module_import_surface_is_closed():
    source_path = Path(proof_module.__file__)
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
        "trader.jobs",
        "trader.jobs.daily_review_sidecar",
        "trader.persistence.agent_publication",
        "trader.persistence.agent_receipt",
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
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "CandidateStore",
    ):
        assert forbidden not in source, forbidden


def test_module_appends_no_checkpoint_and_builds_no_completion():
    tree = ast.parse(
        Path(proof_module.__file__).read_text(encoding="utf-8")
    )
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "COMPLETED"
            assert node.attr != "append_checkpoint"
            assert node.attr != "register"
            assert node.attr != "sleep"
        if isinstance(node, ast.Name):
            assert node.id != "SidecarCheckpointCommand"
        if isinstance(node, ast.Call):
            assert not (
                isinstance(node.func, ast.Name)
                and node.func.id == "SidecarCheckpointCommand"
            )
    # The service exposes exactly one verification entry point.
    public_functions = [
        name
        for name, value in vars(proof_module).items()
        if callable(value) and not name.startswith("_")
    ]
    assert "SidecarCollectPublicationVerifier" in public_functions


def test_request_and_proof_expose_no_policy_or_capability_fields():
    request_names = {
        field.name for field in dataclasses.fields(VerifySidecarCollectEffectRequest)
    }
    assert request_names == {
        "proof_contract_version",
        "verifier_identity",
        "verifier_version",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "phase",
        "intent_idempotency_key",
        "operation_key",
        "evidence",
    }
    proof_names = {
        field.name for field in dataclasses.fields(SidecarPhaseEffectProof)
    }
    assert proof_names == {
        "proof_contract_version",
        "verifier_identity",
        "verifier_version",
        "proof_id",
        "proof_fingerprint",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "phase",
        "intent_idempotency_key",
        "operation_key",
        "evidence",
        "receipt_facts",
        "_mint",
    }


def test_public_exports_are_available_from_trader_application():
    import trader.application as package

    for name in (
        "SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA",
        "SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA",
        "SIDECAR_COLLECT_PROOF_ID_SCHEMA",
        "SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION",
        "SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION",
        "SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX",
        "SidecarCollectPublicationFact",
        "SidecarCollectPublicationVerifier",
        "SidecarCollectReceiptFact",
        "SidecarPhaseEffectProof",
        "SidecarPhaseEffectProofRejection",
        "SidecarPhaseEffectProofSource",
        "SidecarPhaseEffectVerifierIdentity",
        "VerifySidecarCollectEffectRequest",
    ):
        assert name in package.__all__
        assert getattr(package, name) is not None


# -- 8. strict fail-closed value construction ---------------------------------


class _StrSub(str):
    pass


def test_request_rejects_inexact_field_values():
    scene = _scene(output_counts=(1,))
    valid = scene.request
    identity = valid.parent_job_identity
    evidence = valid.evidence
    bad_cases = (
        {"proof_contract_version": 1.0},
        {"verifier_version": True},
        {"occurrence_id": _StrSub("occ-dr-1")},
        {"occurrence_id": "   "},
        {"occurrence_id": "x" * 257},
        {"parent_job_identity": ("job-dr-1",)},
        {"parent_job_fingerprint": "A" * 64},
        {"parent_job_fingerprint": "a" * 63},
        {"intent_checkpoint_id": 123},
        {"intent_fingerprint": True},
        {"intent_idempotency_key": ""},
        {"operation_key": None},
        {"evidence": list(evidence)},
        {"evidence": ()},
        {"evidence": (evidence[0], evidence[0])},
        {"evidence": (_StrSub(evidence[0].ref),)},
        {"evidence": ("ref",)},
    )
    for overrides in bad_cases:
        with pytest.raises(ValueError):
            dataclasses.replace(valid, **overrides)
    with pytest.raises(ValueError):
        VerifySidecarCollectEffectRequest(
            proof_contract_version=1,
            verifier_identity=(
                SidecarPhaseEffectVerifierIdentity.COLLECT_C2A_C2B_PUBLICATIONS
            ),
            verifier_version=1,
            occurrence_id="occ-dr-1",
            parent_job_identity=identity,
            parent_job_fingerprint=PARENT_FINGERPRINT,
            intent_checkpoint_id="scp-1",
            intent_fingerprint="a" * 64,
            phase=SidecarPhase.PREPARE,
            intent_idempotency_key="idem",
            operation_key="op",
            evidence=evidence,
        )


def _publication_fact(**overrides):
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    fact = proof.receipt_facts[0].publications[0]
    values = {
        field.name: getattr(fact, field.name)
        for field in dataclasses.fields(fact)
    }
    values.update(overrides)
    return SidecarCollectPublicationFact(**values)


def test_publication_fact_rejects_inexact_values():
    assert _publication_fact() == _publication_fact()
    for overrides in (
        {"publication_id": _StrSub("agpub_" + "0" * 64)},
        {"publication_intent_fingerprint": "A" * 64},
        {"receipt_id": ""},
        {"receipt_fingerprint": "z" * 64},
        {"output_ref": "   "},
        {"output_sha256": True},
        {"target_identity": "back\\slash"},
        {"target_identity": "x" * 1282},
        {"prepared_at": datetime(2026, 9, 24, 12, 5)},
        {"committed_at": _StrSub("2026-09-24T12:10:00Z")},
        {"publication_commit_digest": "0" * 63},
    ):
        with pytest.raises(ValueError):
            _publication_fact(**overrides)


def _receipt_fact(**overrides):
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)
    fact = proof.receipt_facts[0]
    values = {
        field.name: getattr(fact, field.name)
        for field in dataclasses.fields(fact)
    }
    values.update(overrides)
    return SidecarCollectReceiptFact(**values)


def test_receipt_fact_rejects_inexact_values_and_foreign_bindings():
    assert _receipt_fact() == _receipt_fact()
    scene = _scene(output_counts=(2,))
    proof, _ = _verify(scene)
    fact = proof.receipt_facts[0]
    first, second = fact.publications
    with pytest.raises(ValueError, match="non-empty tuple"):
        SidecarCollectReceiptFact(
            receipt_id=fact.receipt_id,
            receipt_fingerprint=fact.receipt_fingerprint,
            recorded_at=fact.recorded_at,
            publications=(),
        )
    with pytest.raises(ValueError, match="publications items"):
        SidecarCollectReceiptFact(
            receipt_id=fact.receipt_id,
            receipt_fingerprint=fact.receipt_fingerprint,
            recorded_at=fact.recorded_at,
            publications=(first, "not-a-fact"),
        )
    with pytest.raises(ValueError, match="repeat a publication id"):
        SidecarCollectReceiptFact(
            receipt_id=fact.receipt_id,
            receipt_fingerprint=fact.receipt_fingerprint,
            recorded_at=fact.recorded_at,
            publications=(first, first),
        )
    with pytest.raises(ValueError, match="repeat an output claim"):
        tampered = dataclasses.replace(
            second, output_ref=first.output_ref
        )
        SidecarCollectReceiptFact(
            receipt_id=fact.receipt_id,
            receipt_fingerprint=fact.receipt_fingerprint,
            recorded_at=fact.recorded_at,
            publications=(first, tampered),
        )
    with pytest.raises(ValueError, match="bind the receipt fact identity"):
        SidecarCollectReceiptFact(
            receipt_id=fact.receipt_id,
            receipt_fingerprint=fact.receipt_fingerprint,
            recorded_at=fact.recorded_at,
            publications=(
                dataclasses.replace(first, receipt_id="agrec_" + "9" * 64),
            ),
        )


def test_proof_class_rejects_duplicate_identities_across_facts():
    scene = _scene(output_counts=(1,))
    proof, _ = _verify(scene)

    def rebuild(receipt_facts):
        fields = {
            field.name: getattr(proof, field.name)
            for field in dataclasses.fields(proof)
            if field.name != "_mint"
        }
        fields["receipt_facts"] = receipt_facts
        fields["_mint"] = proof._mint
        return SidecarPhaseEffectProof(**fields)

    fact = proof.receipt_facts[0]
    with pytest.raises(ValueError, match="repeat a receipt id"):
        rebuild((fact, fact))
    with pytest.raises(ValueError, match="repeat a publication id"):
        rebuild(
            (
                dataclasses.replace(
                    fact,
                    publications=fact.publications + fact.publications[:1],
                ),
            )
        )
    squatted_target = dataclasses.replace(
        fact.publications[0],
        publication_id="agpub_" + hashlib.sha256(b"squat").hexdigest(),
        output_ref=fact.publications[0].output_ref + "-other",
    )
    with pytest.raises(ValueError, match="repeat a target identity"):
        rebuild(
            (
                dataclasses.replace(
                    fact, publications=fact.publications + (squatted_target,)
                ),
            )
        )
    with pytest.raises(ValueError, match="must be a derived"):
        dataclasses.replace(proof, proof_id="drspep_" + "X" * 64)
    with pytest.raises(ValueError, match="proof_id must be derived"):
        dataclasses.replace(proof, proof_id="drspep_" + "0" * 64)
    with pytest.raises(ValueError, match="phase must be the exact collect"):
        dataclasses.replace(proof, phase=SidecarPhase.FINALIZE)
    with pytest.raises(ValueError, match="must be exactly 1"):
        dataclasses.replace(proof, verifier_version=2)
