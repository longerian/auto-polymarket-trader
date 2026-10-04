"""Focused V3-04V3c3b PREPARE effect-proof tests.

Adversarial coverage for the frozen ADR
``docs/architecture/2026-10-03-v3-04v3c3b-prepare-effect-proof-foundation-plan.md``
(section 13 matrix):

1. canonical happy paths: one ready candidate, multiple ready
   candidates in ordinal order, mixed non-ready dispositions, and
   the explicit zero-candidate scene each mint exactly one proof
   whose replayed facts equal the committed manifest and whose
   derived facts bind every source/candidate/packet/input identity;
2. manifest tuple multiplicity: absent record, empty tuple, two or
   more records (duplicate and conflicting), a non-tuple container,
   and a wrong item class all reject with distinct fixed text;
3. bounded-inventory set discipline: missing, extra, duplicate, and
   digest-conflicting inventory entries or captures, a capture
   outside the inventory, incomplete coverage, and any mismatch
   between the bundle and the committed manifest's ordered inputs;
4. task/output set discipline: a missing, extra, or reordered work
   item or reordered inputs relative to the replayed candidates
   reject via the full manifest inequality;
5. digest tamper: the expected manifest id/fingerprint and a bundle
   inventory digest or captured bytes fail closed with no partial
   proof;
6. wrong-binding attacks on every request field, checkpoint
   kind/sequence, and candidate identity;
7. current-state drift: an advanced checkpoint prefix, non-RUNNING
   or terminal parent, rotated attempt, lease/deadline
   equality/expiry, accepted time before the intent, recorded-before
   -accepted metadata, route-policy drift behind the c2a factory,
   and code-revision drift between the bundle and the committed
   plan;
8. disposition coverage: zero candidates, every distinct non-ready
   disposition with no packets, and multiple ready candidates with
   distinct role-bound A/B packet digests are all provable and
   distinct;
9. ordering: canonical sorted-source order and manifest input order
   are preserved end-to-end, bundle order variance mints the equal
   proof, and candidate/ordinal changes change the fingerprint;
10. determinism: repeated verification, a fresh interpreter, every
    covered field change (including a committed record differing
    only in ``recorded_at``), and the separate fingerprint/proof-id
    domain separators;
11. source failures: absence, a raised source exception, a wrong
    return class, and a wrong container fail closed with fixed
    secret-safe text and no cause, context, value, or sentinel;
12. proof genuineness: direct construction, copied/reconstructed
    capabilities, ``replace``, an exact-class clone, a subclass, a
    duck type, and reflective mutation cannot mint or masquerade;
13. secret safety: the claim token, raw capture bytes, derived
    bytes, and every forbidden sentinel never appear in the proof,
    any ``repr``, any error text, or the canonical payload; and
14. AST/import/API guards proving no persistence write, no c2b
    call, no checkpoint append or ``COMPLETED`` construction, no
    Agent/runtime/IO/V2 invocation, no concrete adapter, no
    #260/#229/delivery/Product Control/CLI/Web/trading authority,
    and no public export of the private handoff.

Everything is hermetic: exact in-memory values only, no ``data/``
access, no live database, no provider, credential, network, Agent
backend, or production artifact. The persistence acceptance boundary
stays uncalled.
"""

import ast
import dataclasses
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.agents import AgentRole
from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
    AssembleSidecarPrepareManifestRequest,
    PrepareBlindPacketFact,
    PrepareCandidateDisposition,
    PrepareCandidateFact,
    PrepareCapturedSource,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareEffectEvidence,
    SidecarPrepareEffectProof,
    SidecarPrepareEffectProofRejection,
    SidecarPrepareEffectProofSource,
    SidecarPrepareEffectVerifier,
    SidecarPrepareEffectVerifierIdentity,
    VerifySidecarPrepareEffectRequest,
    assemble_sidecar_prepare_manifest,
    produce_daily_review_prepare_facts,
)
from trader.application import sidecar_prepare_effect_proof as proof_module
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    DailyReviewSidecarOccurrence,
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    SidecarPrepareManifestRecord,
    build_daily_review_sidecar_prepare_manifest,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

NOW = datetime(2026, 10, 3, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
STARTED_AT = NOW + timedelta(minutes=6)
INTENT_AT = NOW + timedelta(minutes=7)
ACCEPTED_AT = NOW + timedelta(minutes=8)
RECORDED_AT = NOW + timedelta(minutes=9)
CUTOFF = NOW + timedelta(hours=2)
LEASE_UNTIL = NOW + timedelta(hours=1)
DEADLINE = NOW + timedelta(hours=4)
MICROSECOND = timedelta(microseconds=1)

OCCURRENCE_ID = "occ-dr-1"
JOB_ID = "job-dr-1"
INTENT_ID = "drscp_" + "0" * 64
INTENT_FINGERPRINT = "c" * 64
PARENT_FINGERPRINT = "f" * 64
SENTINEL_CLAIM = "s3cr3t-SENTINEL-zzz"
CODE_REVISION = "d" * 40
DRIFTED_REVISION = "e" * 40
EVIDENCE_A = SidecarEvidenceRef(ref="evidence://prepare", sha256="e" * 64)
EVIDENCE_B = SidecarEvidenceRef(ref="evidence://prepare-2", sha256="6" * 64)

CUTOFF_TEXT = CUTOFF.isoformat()
DEADLINE_TEXT = DEADLINE.isoformat()
PRE_CUTOFF_TEXT = (CUTOFF - timedelta(hours=1)).isoformat()
POST_CUTOFF_TEXT = (CUTOFF + timedelta(hours=1)).isoformat()


# -- durable scene builders --------------------------------------------------------


def _sidecar_job(
    *,
    status: JobStatus = JobStatus.RUNNING,
    attempt_count: int = 1,
    claim_token: str | None = SENTINEL_CLAIM,
    job_id: str = JOB_ID,
    occurrence_id: str = OCCURRENCE_ID,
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
        input_hash="a" * 64,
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
    occurrence_id: str = OCCURRENCE_ID,
    job_id: str = JOB_ID,
    checkpoint_id: str = INTENT_ID,
    semantic_fingerprint: str = INTENT_FINGERPRINT,
    evidence: tuple[SidecarEvidenceRef, ...] = (EVIDENCE_A,),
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


def _completed_record(intent: SidecarCheckpointRecord):
    return SidecarCheckpointRecord(
        checkpoint_id="drscp_" + "1" * 64,
        schema_version=1,
        occurrence_id=intent.occurrence_id,
        parent_job_id=intent.parent_job_id,
        sequence=2,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.COMPLETED,
        idempotency_key="pc-1",
        operation_key=intent.operation_key,
        semantic_fingerprint="9" * 64,
        authorized_attempt_count=1,
        occurred_at=intent.occurred_at + timedelta(minutes=1),
        recorded_at=intent.occurred_at + timedelta(minutes=1),
        predecessor_checkpoint_id=intent.checkpoint_id,
        predecessor_fingerprint=intent.semantic_fingerprint,
        evidence=intent.evidence,
    )


def _occurrence(
    *,
    job: DomainJob | None = None,
    checkpoints: tuple[SidecarCheckpointRecord, ...] | None = None,
    fingerprint: str = PARENT_FINGERPRINT,
) -> DailyReviewSidecarOccurrence:
    if job is None:
        job = _sidecar_job()
    if checkpoints is None:
        checkpoints = (_intent_record(),)
    return DailyReviewSidecarOccurrence(
        occurrence_id=job.identity.subject_id,
        occurrence_schema_version=1,
        parent_job=job,
        parent_job_fingerprint=fingerprint,
        registered_at=NOW,
        checkpoints=checkpoints,
    )


# -- capture envelope builders -----------------------------------------------------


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
    occurrence_id: str = OCCURRENCE_ID,
    parent_job_fingerprint: str = PARENT_FINGERPRINT,
    intent_checkpoint_id: str = INTENT_ID,
    intent_fingerprint: str = INTENT_FINGERPRINT,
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
        captured_sha256=sha256(capture.content_bytes).hexdigest(),
    )


# -- the verified scene, the fake source, and the verifier -------------------------


def _scene(
    specs: dict | None = None,
    *,
    verify_occurrence: DailyReviewSidecarOccurrence | None = None,
    evidence: tuple[SidecarEvidenceRef, ...] = (EVIDENCE_A,),
    code_revision: str = CODE_REVISION,
    bundle_code_revision: str | None = None,
):
    """Build one complete verified scene from ordered source specs.

    Produces the genuine c3a facts, assembles the committed c2a
    manifest, freezes the C1 record and the bounded bundle, and binds
    the exact expected request. ``verify_occurrence`` substitutes the
    occurrence the verifier loads at verify time (current-state
    drift) while the committed record and bundle stay frozen, and
    ``bundle_code_revision`` deliberately drifts the bundle's revision
    away from the committed plan's revision.
    """

    occurrence = _occurrence(checkpoints=(_intent_record(evidence=evidence),))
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
            assembler_contract_version=DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
            occurrence=occurrence,
            facts=production.fact_set,
            expected_attempt_count=1,
            occurred_at=ACCEPTED_AT,
            claim_token=SENTINEL_CLAIM,
            code_revision=code_revision,
        )
    )
    record = SidecarPrepareManifestRecord(
        manifest=result.manifest,
        authorized_attempt_count=1,
        accepted_at=ACCEPTED_AT,
        recorded_at=RECORDED_AT,
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=inventory,
        captures=captures,
        code_revision=(
            code_revision if bundle_code_revision is None else bundle_code_revision
        ),
    )
    intent = occurrence.checkpoints[0]
    request = VerifySidecarPrepareEffectRequest(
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
        expected_manifest_id=result.manifest.manifest_id,
        expected_manifest_fingerprint=result.manifest.manifest_fingerprint,
    )
    return SimpleNamespace(
        occurrence=occurrence,
        verify_occurrence=verify_occurrence or occurrence,
        production=production,
        result=result,
        record=record,
        bundle=bundle,
        request=request,
        captures=captures,
        inventory=inventory,
    )


class _FakeSource:
    """Hermetic in-memory proof source with failure injection."""

    def __init__(self, occurrence=None, records=("unset",), bundle="unset"):
        self.occurrence = occurrence
        self.records = records
        self.bundle = bundle
        self.occurrence_error = None
        self.records_error = None
        self.bundle_error = None

    def get_occurrence(self, occurrence_id):
        if self.occurrence_error is not None:
            raise self.occurrence_error
        return self.occurrence

    def get_prepare_manifests(self, occurrence_id):
        if self.records_error is not None:
            raise self.records_error
        return self.records

    def get_prepare_effect_evidence(self, intent_checkpoint_id):
        if self.bundle_error is not None:
            raise self.bundle_error
        return self.bundle


def _source_for(scene, *, records=None, bundle=None):
    return _FakeSource(
        scene.verify_occurrence,
        (scene.record,) if records is None else records,
        scene.bundle if bundle is None else bundle,
    )


def _verify(scene, source=None):
    if source is None:
        source = _source_for(scene)
    return SidecarPrepareEffectVerifier(source).verify_prepare_effect(scene.request)


def _rejects(scene, source=None, match=None):
    with pytest.raises(SidecarPrepareEffectProofRejection, match=match) as excinfo:
        _verify(scene, source)
    text = str(excinfo.value)
    assert SENTINEL_CLAIM not in text
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
    return text


def _proof_payload(proof) -> dict:
    """Rebuild the canonical fingerprint payload of one proof."""

    return proof_module._proof_fingerprint_payload(
        proof_contract_version=proof.proof_contract_version,
        verifier_identity=proof.verifier_identity,
        verifier_version=proof.verifier_version,
        occurrence_id=proof.occurrence_id,
        parent_job_identity=proof.parent_job_identity,
        parent_job_fingerprint=proof.parent_job_fingerprint,
        intent_checkpoint_id=proof.intent_checkpoint_id,
        intent_fingerprint=proof.intent_fingerprint,
        phase=proof.phase,
        intent_idempotency_key=proof.intent_idempotency_key,
        operation_key=proof.operation_key,
        evidence=proof.evidence,
        manifest=proof.manifest,
        authorized_attempt_count=proof.authorized_attempt_count,
        accepted_at=proof.accepted_at,
        recorded_at=proof.recorded_at,
        fact_set_fingerprint=proof.fact_set_fingerprint,
        artifact_set_fingerprint=proof.artifact_set_fingerprint,
        source_effect_facts=proof.source_effect_facts,
        candidates=proof.candidates,
        code_revision=proof.code_revision,
    )


# -- matrix 1: canonical happy paths ------------------------------------------------


def test_single_ready_candidate_scene_mints_the_exact_proof():
    scene = _scene({"source-0": _ready_candidate()})
    proof = _verify(scene)

    assert (
        proof.proof_contract_version == SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
    )
    assert (
        proof.verifier_identity
        is SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
    )
    assert proof.verifier_version == SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION
    assert proof.proof_id.startswith("drspepp_")
    assert len(proof.proof_id) == len("drspepp_") + 64
    assert proof.occurrence_id == OCCURRENCE_ID
    assert proof.parent_job_identity == scene.occurrence.parent_job.identity
    assert proof.parent_job_fingerprint == PARENT_FINGERPRINT
    assert proof.intent_checkpoint_id == INTENT_ID
    assert proof.intent_fingerprint == INTENT_FINGERPRINT
    assert proof.phase is SidecarPhase.PREPARE
    assert proof.intent_idempotency_key == "pi-1"
    assert proof.operation_key == "op-prepare"
    assert proof.evidence == (EVIDENCE_A,)
    assert proof.manifest == scene.result.manifest
    assert proof.manifest is scene.record.manifest
    assert proof.authorized_attempt_count == 1
    assert proof.accepted_at == ACCEPTED_AT
    assert proof.recorded_at == RECORDED_AT
    assert proof.fact_set_fingerprint == scene.production.fact_set.fact_set_fingerprint
    assert (
        proof.artifact_set_fingerprint == scene.production.artifact_set_fingerprint
    )
    assert proof.code_revision == CODE_REVISION
    # The replayed candidates are the genuine fact set's candidates.
    assert proof.candidates == scene.production.fact_set.candidates
    # One derived source effect fact per source, one-to-one with the
    # committed manifest's ordered inputs in canonical sorted order.
    assert [fact.source_id for fact in proof.source_effect_facts] == ["source-0"]
    captured_by_source = {
        entry.source_id: entry.captured_sha256 for entry in scene.inventory
    }
    for fact, item in zip(proof.source_effect_facts, proof.manifest.inputs):
        assert fact.manifest_input_id == item.input_id
        assert fact.manifest_input_ref == item.ref
        assert fact.manifest_input_sha256 == item.sha256
        assert fact.decision_source_sha256 == item.sha256
        assert fact.captured_sha256 == captured_by_source[fact.source_id]
        assert fact.captured_sha256 != fact.decision_source_sha256
    # The one ready candidate has exactly one work item with two
    # role-bound tasks whose packet digests match in order.
    candidate = proof.candidates[0]
    assert candidate.disposition is PrepareCandidateDisposition.READY
    (work_item,) = proof.manifest.work_items
    assert [task.blind_packet.sha256 for task in work_item.tasks] == [
        packet.packet_sha256 for packet in candidate.blind_packets
    ]
    assert [packet.role for packet in candidate.blind_packets] == [
        AgentRole.DAILY_REVIEW_JUDGE_A,
        AgentRole.DAILY_REVIEW_JUDGE_B,
    ]
    assert all(len(task.outputs) == 1 for task in work_item.tasks)
    # The proof equals an independent verification and hashes stably.
    assert proof == _verify(scene)
    assert hash(proof) == hash(_verify(scene))


def test_multiple_ready_candidates_stay_in_ordinal_order():
    scene = _scene(
        {
            "source-2": _ready_candidate("cand-c", ordinal=2),
            "source-0": _ready_candidate("cand-a", ordinal=0),
            "source-1": _ready_candidate("cand-b", ordinal=1),
        }
    )
    proof = _verify(scene)
    assert [candidate.candidate_id for candidate in proof.candidates] == [
        "cand-a",
        "cand-b",
        "cand-c",
    ]
    ready = [
        candidate
        for candidate in proof.candidates
        if candidate.disposition is PrepareCandidateDisposition.READY
    ]
    assert len(proof.manifest.work_items) == len(ready) == 3
    for candidate, item in zip(ready, proof.manifest.work_items):
        assert [task.blind_packet.sha256 for task in item.tasks] == [
            packet.packet_sha256 for packet in candidate.blind_packets
        ]
    # Sorted-source order end-to-end, independent of spec order.
    assert [fact.source_id for fact in proof.source_effect_facts] == [
        "source-0",
        "source-1",
        "source-2",
    ]


def test_mixed_dispositions_prove_only_the_ready_candidates():
    scene = _scene(
        {
            "source-0": _ready_candidate("cand-ready"),
            "source-1": _suppressed_candidate("cand-suppressed", ordinal=1),
            "source-2": None,
        }
    )
    proof = _verify(scene)
    dispositions = [candidate.disposition for candidate in proof.candidates]
    assert dispositions == [
        PrepareCandidateDisposition.READY,
        PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
    ]
    assert len(proof.manifest.work_items) == 1
    assert len(proof.source_effect_facts) == 3
    suppressed = proof.candidates[1]
    assert suppressed.blind_packets == ()
    assert suppressed.deadline is None


def test_zero_candidate_scene_mints_the_explicit_zero_proof():
    scene = _scene({"source-0": None, "source-1": None})
    proof = _verify(scene)
    assert proof.candidates == ()
    assert proof.manifest.work_items == ()
    assert len(proof.source_effect_facts) == 2
    assert proof.fact_set_fingerprint == scene.production.fact_set.fact_set_fingerprint
    assert proof.proof_id.startswith("drspepp_")


# -- matrix 2: manifest tuple multiplicity ------------------------------------------


def test_empty_manifest_tuple_is_absence_and_rejects():
    scene = _scene()
    text = _rejects(
        scene,
        _source_for(scene, records=()),
        match="no committed prepare manifest record",
    )
    assert text == proof_module._ABSENT_MANIFEST_TEXT


def test_duplicate_manifest_records_reject_even_when_identical():
    scene = _scene()
    text = _rejects(
        scene,
        _source_for(scene, records=(scene.record, scene.record)),
        match="more than one committed prepare manifest record",
    )
    assert text == proof_module._DUPLICATE_MANIFEST_TEXT


def test_conflicting_manifest_records_reject_with_the_same_category():
    scene = _scene({"source-0": _ready_candidate()})
    conflicting = _scene({"source-0": _suppressed_candidate("cand-1")}).record
    assert conflicting.manifest != scene.record.manifest
    text = _rejects(
        scene,
        _source_for(scene, records=(scene.record, conflicting)),
        match="more than one committed prepare manifest record",
    )
    assert text == proof_module._DUPLICATE_MANIFEST_TEXT


def test_non_tuple_containers_and_wrong_item_classes_reject():
    scene = _scene()
    for hostile in (
        [scene.record],
        (scene.result.manifest,),
        ("record",),
        None,
        SimpleNamespace(),
    ):
        source = _source_for(scene)
        source.records = hostile
        text = _rejects(scene, source, match="inexact value")
        assert text == proof_module._INEXACT_SOURCE_TEXT


# -- matrix 3: bounded-inventory set discipline -------------------------------------


def test_bundle_inventory_and_capture_drift_rejects_through_the_replay():
    scene = _scene({"source-0": _ready_candidate(), "source-1": None})
    capture_a, capture_b = scene.captures

    # A declared entry without its capture (incomplete coverage).
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=scene.inventory,
        captures=(capture_a,),
        code_revision=CODE_REVISION,
    )
    _rejects(
        scene,
        _source_for(scene, bundle=bundle),
        match="producers rejected the replay",
    )
    # A capture absent from the inventory.
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=(scene.inventory[0],),
        captures=(capture_a, capture_b),
        code_revision=CODE_REVISION,
    )
    _rejects(
        scene,
        _source_for(scene, bundle=bundle),
        match="producers rejected the replay",
    )
    # A digest-conflicting inventory entry.
    wrong_entry = PrepareSourceInventoryEntry(
        source_id="source-0", captured_sha256="0" * 64
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=(wrong_entry, scene.inventory[1]),
        captures=scene.captures,
        code_revision=CODE_REVISION,
    )
    _rejects(
        scene,
        _source_for(scene, bundle=bundle),
        match="producers rejected the replay",
    )
    # Tampered capture bytes under the original declared digest.
    flipped = PrepareCapturedSource(
        source_id="source-0",
        content_bytes=capture_a.content_bytes.replace(b"cand-1", b"cand-2", 1),
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=scene.inventory,
        captures=(flipped, capture_b),
        code_revision=CODE_REVISION,
    )
    _rejects(
        scene,
        _source_for(scene, bundle=bundle),
        match="producers rejected the replay",
    )


def test_bundle_constructor_enforces_the_exact_shape_rules():
    scene = _scene()
    capture = scene.captures[0]
    entry = scene.inventory[0]
    for hostile_inventory in ((), [], (SimpleNamespace(),), (entry, entry)):
        with pytest.raises(ValueError):
            SidecarPrepareEffectEvidence(
                source_inventory=hostile_inventory,
                captures=(capture,),
                code_revision=CODE_REVISION,
            )
    for hostile_captures in ((), [], (SimpleNamespace(),), (capture, capture)):
        with pytest.raises(ValueError):
            SidecarPrepareEffectEvidence(
                source_inventory=(entry,),
                captures=hostile_captures,
                code_revision=CODE_REVISION,
            )
    for hostile_revision in ("", "x" * 39, "x" * 41, "X" * 40, "g" * 40, 40):
        with pytest.raises(ValueError):
            SidecarPrepareEffectEvidence(
                source_inventory=(entry,),
                captures=(capture,),
                code_revision=hostile_revision,
            )
    # Subclasses of the frozen bundle items are never the exact classes.
    class _EntrySub(PrepareSourceInventoryEntry):
        pass

    class _CaptureSub(PrepareCapturedSource):
        pass

    with pytest.raises(ValueError, match="items must be"):
        SidecarPrepareEffectEvidence(
            source_inventory=(
                _EntrySub(source_id="source-0", captured_sha256=entry.captured_sha256),
            ),
            captures=(capture,),
            code_revision=CODE_REVISION,
        )
    with pytest.raises(ValueError, match="items must be"):
        SidecarPrepareEffectEvidence(
            source_inventory=(entry,),
            captures=(
                _CaptureSub(source_id="source-0", content_bytes=capture.content_bytes),
            ),
            code_revision=CODE_REVISION,
        )


def test_bundle_and_committed_manifest_disagreement_rejects_in_full():
    scene_a = _scene({"source-0": _ready_candidate()})
    scene_b = _scene({"source-0": _ready_candidate("cand-other")})
    # The bundle of scene b replayed against scene a's committed record.
    _rejects(
        scene_a,
        _source_for(scene_a, bundle=scene_b.bundle),
        match="does not equal the committed manifest in full",
    )
    # Code-revision drift between the bundle and the committed plan
    # changes the reconstructed work-plan digest and therefore the
    # reconstructed manifest.
    drifted = _scene(
        {"source-0": _ready_candidate()}, bundle_code_revision=DRIFTED_REVISION
    )
    assert drifted.bundle.code_revision != scene_a.bundle.code_revision
    _rejects(
        scene_a,
        _source_for(scene_a, bundle=drifted.bundle),
        match="does not equal the committed manifest in full",
    )


# -- matrix 4: task/output set discipline -------------------------------------------


def _manifest_with(scene, *, inputs=None, work_items=None):
    manifest = scene.result.manifest
    return build_daily_review_sidecar_prepare_manifest(
        occurrence_id=manifest.occurrence_id,
        parent_job_identity=manifest.parent_job_identity,
        parent_job_fingerprint=manifest.parent_job_fingerprint,
        intent_checkpoint_id=manifest.intent_checkpoint_id,
        intent_fingerprint=manifest.intent_fingerprint,
        intent_operation_key=manifest.intent_operation_key,
        intent_idempotency_key=manifest.intent_idempotency_key,
        intent_evidence=manifest.intent_evidence,
        inputs=manifest.inputs if inputs is None else inputs,
        work_plan=manifest.work_plan,
        work_items=manifest.work_items if work_items is None else work_items,
    )


def test_reordering_tampering_or_adding_work_rejects_via_full_inequality():
    scene = _scene(
        {
            "source-0": _ready_candidate("cand-a"),
            "source-1": _ready_candidate("cand-b", ordinal=1),
        }
    )
    manifest = scene.result.manifest
    assert len(manifest.work_items) == 2

    reordered_items = _manifest_with(
        scene, work_items=tuple(reversed(manifest.work_items))
    )
    missing_item = _manifest_with(scene, work_items=manifest.work_items[:1])
    reordered_inputs = _manifest_with(scene, inputs=tuple(reversed(manifest.inputs)))
    other_scene = _scene({"source-9": _ready_candidate("cand-z")})
    extra_item = _manifest_with(
        scene,
        work_items=manifest.work_items + other_scene.result.manifest.work_items,
    )
    for alternate in (reordered_items, missing_item, reordered_inputs, extra_item):
        assert alternate != manifest
        # The caller asserts the tampered manifest's own identity as
        # expected, so the expected-identity gate passes and the full
        # replay inequality is what rejects.
        original_request = scene.request
        scene.request = dataclasses.replace(
            scene.request,
            expected_manifest_id=alternate.manifest_id,
            expected_manifest_fingerprint=alternate.manifest_fingerprint,
        )
        drifted_record = dataclasses.replace(scene.record, manifest=alternate)
        source = _source_for(scene)
        source.records = (drifted_record,)
        text = _rejects(
            scene, source, match="does not equal the committed manifest in full"
        )
        assert text == proof_module._MANIFEST_INEQUALITY_TEXT
        scene.request = original_request


def test_ready_candidate_work_correspondence_is_one_to_one_in_order():
    scene = _scene(
        {
            "source-0": _ready_candidate("cand-a"),
            "source-1": _suppressed_candidate("cand-b", ordinal=1),
            "source-2": _ready_candidate("cand-c", ordinal=2),
        }
    )
    proof = _verify(scene)
    ready = [
        candidate
        for candidate in proof.candidates
        if candidate.disposition is PrepareCandidateDisposition.READY
    ]
    assert len(ready) == len(proof.manifest.work_items) == 2
    for candidate, item in zip(ready, proof.manifest.work_items):
        assert len(item.tasks) == 2
        assert [task.blind_packet.sha256 for task in item.tasks] == [
            packet.packet_sha256 for packet in candidate.blind_packets
        ]
        for task, packet in zip(item.tasks, candidate.blind_packets):
            (output,) = task.outputs
            assert output.output_id
            assert task.route.route_fingerprint
            assert task.blind_packet.sha256 == packet.packet_sha256


# -- matrix 5: digest tamper ---------------------------------------------------------


def test_expected_manifest_identity_tamper_rejects():
    scene = _scene()
    scene.request = dataclasses.replace(
        scene.request, expected_manifest_fingerprint="0" * 64
    )
    text = _rejects(scene, match="expected prepare manifest identity")
    assert text == proof_module._EXPECTED_MANIFEST_TEXT
    scene = _scene()
    scene.request = dataclasses.replace(
        scene.request, expected_manifest_id="drspm_" + "0" * 64
    )
    _rejects(scene, match="expected prepare manifest identity")


def test_committed_manifest_digest_tamper_cannot_construct_or_prove():
    scene = _scene()
    manifest = scene.result.manifest
    # A forged fingerprint/id pair cannot construct the strict
    # content-addressed manifest at all.
    with pytest.raises(ValueError, match="manifest_fingerprint must be"):
        dataclasses.replace(manifest, manifest_fingerprint="0" * 64)
    with pytest.raises(ValueError, match="manifest_id must be"):
        dataclasses.replace(
            manifest,
            manifest_id="drspm_" + "0" * 64,
            manifest_fingerprint=manifest.manifest_fingerprint,
        )
    # A tampered manifest input digest rejects through the manifest's
    # own content addressing.
    with pytest.raises(ValueError, match="manifest_fingerprint must be"):
        dataclasses.replace(
            manifest,
            inputs=(
                dataclasses.replace(manifest.inputs[0], sha256="0" * 64),
                *manifest.inputs[1:],
            ),
        )


# -- matrix 6: wrong-binding attacks -------------------------------------------------


def test_request_binding_drift_rejects_every_dimension():
    drifted_identity = JobIdentity(
        job_id="job-dr-9",
        job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
        subject_type=JobSubjectType.OCCURRENCE,
        subject_id=OCCURRENCE_ID,
        idempotency_key="idem-job-dr-9",
    )
    drifted_evidence = SidecarEvidenceRef(ref="evidence://prepare-3", sha256="7" * 64)
    for kwargs in (
        {"occurrence_id": "occ-dr-9"},
        {"parent_job_identity": drifted_identity},
        {"parent_job_fingerprint": "9" * 64},
        {"intent_checkpoint_id": "drscp_" + "9" * 64},
        {"intent_fingerprint": "9" * 64},
        {"intent_idempotency_key": "pi-9"},
        {"operation_key": "op-prepare-9"},
        {"evidence": (EVIDENCE_B, EVIDENCE_A)},
        {"evidence": (EVIDENCE_A, drifted_evidence)},
        {"evidence": (drifted_evidence, EVIDENCE_B)},
    ):
        scene = _scene(evidence=(EVIDENCE_A, EVIDENCE_B))
        scene.request = dataclasses.replace(scene.request, **kwargs)
        text = _rejects(scene, match="does not equal the persisted prepare intent")
        assert text == proof_module._BINDING_TEXT


def test_request_constructor_fences_reject_every_non_exact_shape():
    scene = _scene()

    def request(**overrides):
        fields = {
            "proof_contract_version": SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
            "verifier_identity": (
                SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
            ),
            "verifier_version": SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
            "occurrence_id": OCCURRENCE_ID,
            "parent_job_identity": scene.occurrence.parent_job.identity,
            "parent_job_fingerprint": PARENT_FINGERPRINT,
            "intent_checkpoint_id": INTENT_ID,
            "intent_fingerprint": INTENT_FINGERPRINT,
            "phase": SidecarPhase.PREPARE,
            "intent_idempotency_key": "pi-1",
            "operation_key": "op-prepare",
            "evidence": (EVIDENCE_A,),
            "expected_manifest_id": scene.result.manifest.manifest_id,
            "expected_manifest_fingerprint": (
                scene.result.manifest.manifest_fingerprint
            ),
        }
        fields.update(overrides)
        return VerifySidecarPrepareEffectRequest(**fields)

    for bad_version in (0, 2, True, "1", 1.0, None):
        with pytest.raises(ValueError, match="proof_contract_version"):
            request(proof_contract_version=bad_version)
        with pytest.raises(ValueError, match="verifier_version"):
            request(verifier_version=bad_version)
    for hostile in ("prepare.c3a-c2a-c1-replay", None, 1, SimpleNamespace()):
        with pytest.raises(ValueError, match="verifier_identity"):
            request(verifier_identity=hostile)
    for bad_phase in (
        SidecarPhase.SPAWN,
        SidecarPhase.COLLECT,
        SidecarPhase.FINALIZE,
        "prepare",
        None,
    ):
        with pytest.raises(ValueError, match="phase"):
            request(phase=bad_phase)
    for hostile in (None, "occurrence", SimpleNamespace(), _sidecar_job()):
        with pytest.raises(ValueError, match="parent_job_identity"):
            request(parent_job_identity=hostile)
    unbounded = JobIdentity(
        job_id="j" * 300,
        job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
        subject_type=JobSubjectType.OCCURRENCE,
        subject_id=OCCURRENCE_ID,
        idempotency_key="idem",
    )
    with pytest.raises(ValueError, match="parent_job_identity.job_id"):
        request(parent_job_identity=unbounded)
    for bad_text in ("", "   ", "x" * 257, 7, None):
        with pytest.raises(ValueError, match="occurrence_id"):
            request(occurrence_id=bad_text)
        with pytest.raises(ValueError, match="intent_checkpoint_id"):
            request(intent_checkpoint_id=bad_text)
        with pytest.raises(ValueError, match="expected_manifest_id"):
            request(expected_manifest_id=bad_text)
    for bad_digest in ("", "0" * 63, "0" * 65, "A" * 64, 7, None):
        with pytest.raises(ValueError, match="parent_job_fingerprint"):
            request(parent_job_fingerprint=bad_digest)
        with pytest.raises(ValueError, match="intent_fingerprint"):
            request(intent_fingerprint=bad_digest)
        with pytest.raises(ValueError, match="expected_manifest_fingerprint"):
            request(expected_manifest_fingerprint=bad_digest)
    for bad_evidence in ((), [], ("evidence",), (EVIDENCE_A, EVIDENCE_A), None):
        with pytest.raises(ValueError, match="evidence"):
            request(evidence=bad_evidence)
    # The operation itself takes only the exact request class.
    for hostile in (None, "request", SimpleNamespace()):
        with pytest.raises(TypeError, match="VerifySidecarPrepareEffectRequest"):
            SidecarPrepareEffectVerifier(_source_for(scene)).verify_prepare_effect(
                hostile
            )


def test_occurrence_prefix_and_boundary_drift_reject():
    scene = _scene({"source-0": _ready_candidate()})
    for hostile_checkpoints in (
        (),
        (_intent_record(), _completed_record(_intent_record())),
    ):
        scene.verify_occurrence = _occurrence(checkpoints=hostile_checkpoints)
        text = _rejects(scene, match="sequence-1 prepare intent")
        assert text == proof_module._PREPARE_INTENT_PREFIX_TEXT


def test_candidate_identity_drift_rejects_via_the_replay():
    scene = _scene({"source-0": _ready_candidate()})
    drifted = _scene({"source-0": _ready_candidate("cand-drifted")})
    _rejects(
        scene,
        _source_for(scene, bundle=drifted.bundle),
        match="does not equal the committed manifest in full",
    )
    ordinal_drift = _scene(
        {
            "source-0": _ready_candidate("cand-1", ordinal=1),
            "source-1": _ready_candidate("cand-2", ordinal=0),
        }
    )
    base = _scene(
        {
            "source-0": _ready_candidate("cand-1", ordinal=0),
            "source-1": _ready_candidate("cand-2", ordinal=1),
        }
    )
    _rejects(
        base,
        _source_for(base, bundle=ordinal_drift.bundle),
        match="does not equal the committed manifest in full",
    )


# -- matrix 7: current-state drift ---------------------------------------------------


def test_non_running_or_terminal_parent_rejects_before_any_replay():
    for status in (
        JobStatus.SCHEDULED,
        JobStatus.CLAIMED,
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.EXPIRED,
    ):
        scene = _scene(verify_occurrence=_occurrence(job=_sidecar_job(status=status)))
        text = _rejects(scene, match="sequence-1 prepare intent")
        assert text == proof_module._PREPARE_INTENT_PREFIX_TEXT


def test_rotated_attempt_rejects_the_stale_record():
    scene = _scene(verify_occurrence=_occurrence(job=_sidecar_job(attempt_count=2)))
    text = _rejects(scene, match="ownership or time fences")
    assert text == proof_module._OWNERSHIP_FENCE_TEXT


def test_lease_and_deadline_time_fences_reject_equality_and_expiry():
    scene = _scene()
    # Equality at the lease expiry cannot prove.
    drifted = dataclasses.replace(
        scene.record, accepted_at=LEASE_UNTIL, recorded_at=LEASE_UNTIL
    )
    source = _source_for(scene)
    source.records = (drifted,)
    text = _rejects(scene, source, match="ownership or time fences")
    assert text == proof_module._OWNERSHIP_FENCE_TEXT
    # Equality at the deadline cannot prove.
    drifted = dataclasses.replace(
        scene.record, accepted_at=DEADLINE, recorded_at=DEADLINE
    )
    source = _source_for(scene)
    source.records = (drifted,)
    _rejects(scene, source, match="ownership or time fences")
    # Accepted before the scheduled time and before the intent.
    drifted = dataclasses.replace(scene.record, accepted_at=SCHEDULED_AT - MICROSECOND)
    source = _source_for(scene)
    source.records = (drifted,)
    _rejects(scene, source, match="ownership or time fences")
    drifted = dataclasses.replace(scene.record, accepted_at=INTENT_AT - MICROSECOND)
    source = _source_for(scene)
    source.records = (drifted,)
    _rejects(scene, source, match="ownership or time fences")
    # Recorded-before-accepted store metadata (a corrupt read the
    # record constructor would never mint) still fails closed.
    forged = scene.record
    object.__setattr__(forged, "recorded_at", ACCEPTED_AT - MICROSECOND)
    source = _source_for(scene)
    source.records = (forged,)
    _rejects(scene, source, match="ownership or time fences")
    # The intent-time boundary itself is the valid in-window edge.
    boundary = dataclasses.replace(
        scene.record, accepted_at=INTENT_AT, recorded_at=RECORDED_AT
    )
    source = _source_for(scene)
    source.records = (boundary,)
    assert _verify(scene, source).accepted_at == INTENT_AT


def test_route_policy_drift_behind_the_c2a_factory_fails_closed(monkeypatch):
    from trader.application import sidecar_prepare_assembler as assembler_module

    scene = _scene()
    original_factory = assembler_module._ROUTE_FACTORY

    def drifted_factory(selection, inputs):
        routed = original_factory(selection, inputs)
        snapshot = routed.snapshot
        return SimpleNamespace(
            snapshot=SimpleNamespace(
                route_fingerprint="9" * 64,
                output_schema=snapshot.output_schema,
            ),
            task=routed.task,
        )

    monkeypatch.setattr(assembler_module, "_ROUTE_FACTORY", drifted_factory)
    text = _rejects(scene, match="does not equal the committed manifest in full")
    assert text == proof_module._MANIFEST_INEQUALITY_TEXT


# -- matrix 8: disposition coverage --------------------------------------------------


def test_every_distinct_disposition_proves_its_own_distinct_shape():
    builders = (
        lambda: _suppressed_candidate("cand-1"),
        lambda: _ready_candidate("cand-1", cutoff_text=None),
        lambda: _ready_candidate("cand-1", cutoff_text="not-a-timestamp"),
        lambda: _ready_candidate(
            "cand-1", research={"ranking": "home", "evidence": []}
        ),
        lambda: _ready_candidate(
            "cand-1",
            research=_ready_research(
                evidence=[_evidence_item(published_at=POST_CUTOFF_TEXT)]
            ),
        ),
        lambda: _ready_candidate("cand-1"),
    )
    expected = (
        PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
        PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
        PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
        PrepareCandidateDisposition.UNJUDGEABLE_NO_EVIDENCE,
        PrepareCandidateDisposition.UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE,
        PrepareCandidateDisposition.READY,
    )
    fingerprints = set()
    for builder, disposition in zip(builders, expected):
        scene = _scene({"source-0": builder()})
        proof = _verify(scene)
        (candidate,) = proof.candidates
        assert candidate.disposition is disposition
        if disposition is PrepareCandidateDisposition.READY:
            assert len(candidate.blind_packets) == 2
            assert candidate.deadline is not None
            assert len(proof.manifest.work_items) == 1
        else:
            assert candidate.blind_packets == ()
            assert candidate.deadline is None
            assert proof.manifest.work_items == ()
        fingerprints.add(proof.proof_fingerprint)
    assert len(fingerprints) == len(expected)


def test_hostile_candidate_shapes_cannot_construct_or_prove():
    packet_kwargs = dict(
        packet_sha256="1" * 64,
        decision_cutoff=CUTOFF,
        source_sha256="2" * 64,
    )
    packet_a = PrepareBlindPacketFact(
        role=AgentRole.DAILY_REVIEW_JUDGE_A, **packet_kwargs
    )
    packet_b = PrepareBlindPacketFact(
        role=AgentRole.DAILY_REVIEW_JUDGE_B, **packet_kwargs
    )
    base = dict(
        ordinal=0,
        candidate_id="cand-1",
        source_sha256="2" * 64,
        disposition=PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
        decision_cutoff=None,
        deadline=None,
        blind_packets=(),
    )
    # A non-ready candidate cannot carry a deadline or packets.
    with pytest.raises(ValueError, match="cannot carry a deadline"):
        PrepareCandidateFact(**{**base, "deadline": DEADLINE})
    with pytest.raises(ValueError, match="cannot carry blind packet facts"):
        PrepareCandidateFact(
            **{
                **base,
                "disposition": PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
                "blind_packets": (packet_a,),
            }
        )
    # A ready candidate requires exactly Judge A then Judge B with
    # distinct digests.
    ready = dict(base)
    ready.update(
        disposition=PrepareCandidateDisposition.READY,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
    )
    with pytest.raises(ValueError, match="exactly two blind packet facts"):
        PrepareCandidateFact(**{**ready, "blind_packets": (packet_a,)})
    with pytest.raises(ValueError, match="Judge A"):
        PrepareCandidateFact(**{**ready, "blind_packets": (packet_b, packet_a)})
    with pytest.raises(ValueError, match="distinct"):
        PrepareCandidateFact(
            **{
                **ready,
                "blind_packets": (
                    PrepareBlindPacketFact(
                        role=AgentRole.DAILY_REVIEW_JUDGE_A, **packet_kwargs
                    ),
                    PrepareBlindPacketFact(
                        role=AgentRole.DAILY_REVIEW_JUDGE_B, **packet_kwargs
                    ),
                ),
            }
        )


# -- matrix 9: ordering ---------------------------------------------------------------


def test_bundle_order_variance_mints_the_equal_proof():
    scene = _scene(
        {
            "source-0": _ready_candidate("cand-0"),
            "source-1": _suppressed_candidate("cand-1", ordinal=1),
            "source-2": None,
        }
    )
    base = _verify(scene)
    reordered = SidecarPrepareEffectEvidence(
        source_inventory=tuple(reversed(scene.bundle.source_inventory)),
        captures=tuple(reversed(scene.bundle.captures)),
        code_revision=scene.bundle.code_revision,
    )
    source = _source_for(scene)
    source.bundle = reordered
    varied = _verify(scene, source)
    assert varied == base
    assert varied.proof_id == base.proof_id
    assert varied.proof_fingerprint == base.proof_fingerprint
    assert varied.source_effect_facts == base.source_effect_facts


def test_candidate_and_ordinal_order_changes_change_the_fingerprint():
    first = _verify(
        _scene(
            {
                "source-0": _ready_candidate("cand-a", ordinal=0),
                "source-1": _ready_candidate("cand-b", ordinal=1),
            }
        )
    )
    second = _verify(
        _scene(
            {
                "source-0": _ready_candidate("cand-b", ordinal=0),
                "source-1": _ready_candidate("cand-a", ordinal=1),
            }
        )
    )
    assert [candidate.candidate_id for candidate in first.candidates] == [
        "cand-a",
        "cand-b",
    ]
    assert [candidate.candidate_id for candidate in second.candidates] == [
        "cand-b",
        "cand-a",
    ]
    assert first.proof_fingerprint != second.proof_fingerprint
    assert first.proof_id != second.proof_id


# -- matrix 10: determinism -----------------------------------------------------------


def test_repeated_verification_returns_equal_proofs():
    scene = _scene({"source-0": _ready_candidate(), "source-1": None})
    proofs = [_verify(scene) for _ in range(3)]
    assert proofs[0] == proofs[1] == proofs[2]
    assert len({proof.proof_id for proof in proofs}) == 1
    assert len({proof.proof_fingerprint for proof in proofs}) == 1
    assert len({hash(proof) for proof in proofs}) == 1
    assert len({id(proof) for proof in proofs}) == 3


def test_verification_survives_a_fresh_interpreter():
    program = (
        "import importlib.util, sys\n"
        f"path = {str(Path(__file__).resolve())!r}\n"
        "spec = importlib.util.spec_from_file_location("
        "'proof_fresh_interpreter_probe', path)\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "scene = module._scene()\n"
        "proof = module._verify(scene)\n"
        "print(proof.proof_id)\n"
        "print(proof.proof_fingerprint)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    local = _verify(_scene())
    lines = completed.stdout.split()
    assert lines[0] == local.proof_id
    assert lines[1] == local.proof_fingerprint


def test_each_covered_field_change_changes_the_fingerprint():
    scene = _scene({"source-0": _ready_candidate()})
    base = _verify(scene)
    # A committed record differing only in recorded_at: the manifest
    # and every other semantic stay identical.
    later_record = dataclasses.replace(
        scene.record, recorded_at=RECORDED_AT + MICROSECOND
    )
    source = _source_for(scene)
    source.records = (later_record,)
    later = _verify(scene, source)
    assert later.manifest == base.manifest
    assert later.proof_fingerprint != base.proof_fingerprint
    # A different accepted time (still inside every fence).
    earlier_record = dataclasses.replace(
        scene.record, accepted_at=ACCEPTED_AT - MICROSECOND, recorded_at=RECORDED_AT
    )
    source = _source_for(scene)
    source.records = (earlier_record,)
    earlier = _verify(scene, source)
    assert earlier.manifest == base.manifest
    assert earlier.proof_fingerprint != base.proof_fingerprint
    assert later.proof_fingerprint != earlier.proof_fingerprint
    # A different candidate field and a different code revision move
    # the manifest and the fingerprint with it.
    other = _verify(_scene({"source-0": _ready_candidate("cand-other")}))
    assert other.proof_fingerprint != base.proof_fingerprint
    drifted_revision = _verify(
        _scene({"source-0": _ready_candidate()}, code_revision=DRIFTED_REVISION)
    )
    assert drifted_revision.proof_fingerprint != base.proof_fingerprint


def test_fingerprint_and_proof_id_use_separate_domain_separators():
    proof = _verify(_scene())
    assert (
        proof_module.SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA
        != proof_module.SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA
    )
    assert proof.proof_id != proof.proof_fingerprint
    assert not proof.proof_fingerprint.startswith("drspepp_")
    # The proof id is derived from the checkpoint id plus the
    # fingerprint under the identity separator alone: a different
    # checkpoint id moves the id for one equal fingerprint.
    derived = proof_module._derive_proof_id
    assert derived(INTENT_ID, proof.proof_fingerprint) == proof.proof_id
    assert derived("drscp_" + "9" * 64, proof.proof_fingerprint) != proof.proof_id
    payload = _proof_payload(proof)
    assert payload["$schema"] == (
        proof_module.SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA
    )
    assert (
        sha256(
            json.dumps(
                payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        == proof.proof_fingerprint
    )


# -- matrix 11: source failures --------------------------------------------------------


def test_source_failures_fail_closed_with_fixed_secret_safe_text():
    scene = _scene()
    # Absence.
    source = _source_for(scene)
    source.occurrence = None
    text = _rejects(scene, source, match="not registered in this proof source")
    assert text == proof_module._ABSENT_OCCURRENCE_TEXT
    source = _source_for(scene)
    source.bundle = None
    text = _rejects(scene, source, match="evidence bundle is absent")
    assert text == proof_module._ABSENT_EVIDENCE_TEXT
    # A raised source exception is suppressed to one fixed text.
    for attribute in ("occurrence_error", "records_error", "bundle_error"):
        source = _source_for(scene)
        setattr(source, attribute, RuntimeError(f"boom-{SENTINEL_CLAIM}"))
        text = _rejects(scene, source, match="proof source failed")
        assert text == proof_module._SOURCE_FAILURE_TEXT
        assert "boom" not in text
    # Wrong return classes.
    for hostile in ({"occurrence": 1}, SimpleNamespace(), "occurrence", 7):
        source = _source_for(scene)
        source.occurrence = hostile
        text = _rejects(scene, source, match="inexact value")
        assert text == proof_module._INEXACT_SOURCE_TEXT
    for hostile in (SimpleNamespace(), "bundle", scene.inventory, 7):
        source = _source_for(scene)
        source.bundle = hostile
        _rejects(scene, source, match="inexact value")
    # A structurally bad bundle value rejects before any replay.
    with pytest.raises(ValueError, match="Git commit identity"):
        SidecarPrepareEffectEvidence(
            source_inventory=scene.inventory,
            captures=scene.captures,
            code_revision="x" * 40,
        )


def test_verifier_requires_the_exact_source_surface():
    for hostile in (None, SimpleNamespace(), object(), 7):
        with pytest.raises(TypeError, match="requires a source"):
            SidecarPrepareEffectVerifier(hostile)
    partial = SimpleNamespace(
        get_occurrence=lambda occurrence_id: None,
        get_prepare_manifests=lambda occurrence_id: (),
    )
    with pytest.raises(TypeError, match="get_prepare_effect_evidence"):
        SidecarPrepareEffectVerifier(partial)


# -- matrix 12: proof genuineness ----------------------------------------------------


def test_direct_construction_cannot_mint_a_proof():
    proof = _verify(_scene())
    fields = {
        "proof_contract_version": proof.proof_contract_version,
        "verifier_identity": proof.verifier_identity,
        "verifier_version": proof.verifier_version,
        "proof_id": proof.proof_id,
        "proof_fingerprint": proof.proof_fingerprint,
        "occurrence_id": proof.occurrence_id,
        "parent_job_identity": proof.parent_job_identity,
        "parent_job_fingerprint": proof.parent_job_fingerprint,
        "intent_checkpoint_id": proof.intent_checkpoint_id,
        "intent_fingerprint": proof.intent_fingerprint,
        "phase": proof.phase,
        "intent_idempotency_key": proof.intent_idempotency_key,
        "operation_key": proof.operation_key,
        "evidence": proof.evidence,
        "manifest": proof.manifest,
        "authorized_attempt_count": proof.authorized_attempt_count,
        "accepted_at": proof.accepted_at,
        "recorded_at": proof.recorded_at,
        "fact_set_fingerprint": proof.fact_set_fingerprint,
        "artifact_set_fingerprint": proof.artifact_set_fingerprint,
        "source_effect_facts": proof.source_effect_facts,
        "candidates": proof.candidates,
        "code_revision": proof.code_revision,
    }
    # No capability: not minted by the verifier.
    with pytest.raises(ValueError, match="minted only by the verifier"):
        SidecarPrepareEffectProof(**fields)
    # Duck-typed and lookalike capabilities.
    for hostile in (None, SimpleNamespace(), "capability", object()):
        with pytest.raises(ValueError, match="minted only by the verifier"):
            SidecarPrepareEffectProof(**fields, _capability=hostile)


def test_copied_and_replayed_capabilities_cannot_prove_a_second_object():
    proof = _verify(_scene())
    twin = _verify(_scene())
    other = _verify(_scene({"source-0": _suppressed_candidate("cand-1")}))
    # An exact-class clone replaying its own genuine capability.
    with pytest.raises(ValueError, match="bound to exactly one genuine proof"):
        dataclasses.replace(proof)
    # A capability copied from an equal-semantics twin: the fields
    # match, but the binding belongs to the twin's one object.
    with pytest.raises(ValueError, match="bound to exactly one genuine proof"):
        dataclasses.replace(proof, _capability=twin._capability)
    # A capability of semantically different proof values.
    with pytest.raises(ValueError, match="does not match"):
        dataclasses.replace(proof, _capability=other._capability)
    # A reconstructed capability without the module-private token.
    with pytest.raises(ValueError, match="minted only by the verifier"):
        proof_module._ProofCapability(
            "not-the-token",
            proof_contract_version=proof.proof_contract_version,
            verifier_identity=proof.verifier_identity,
            verifier_version=proof.verifier_version,
            occurrence_id=proof.occurrence_id,
            parent_job_identity=proof.parent_job_identity,
            parent_job_fingerprint=proof.parent_job_fingerprint,
            intent_checkpoint_id=proof.intent_checkpoint_id,
            intent_fingerprint=proof.intent_fingerprint,
            phase=proof.phase,
            intent_idempotency_key=proof.intent_idempotency_key,
            operation_key=proof.operation_key,
            evidence=proof.evidence,
            manifest=proof.manifest,
            authorized_attempt_count=proof.authorized_attempt_count,
            accepted_at=proof.accepted_at,
            recorded_at=proof.recorded_at,
            fact_set_fingerprint=proof.fact_set_fingerprint,
            artifact_set_fingerprint=proof.artifact_set_fingerprint,
            source_effect_facts=proof.source_effect_facts,
            candidates=proof.candidates,
            code_revision=proof.code_revision,
        )
    # The originals keep validating.
    proof_module._validate_genuine_prepare_effect_proof(proof)
    proof_module._validate_genuine_prepare_effect_proof(twin)
    proof_module._validate_genuine_prepare_effect_proof(other)


def test_subclasses_and_duck_types_never_pass_the_private_handoff():
    proof = _verify(_scene())

    class _ProofSub(SidecarPrepareEffectProof):
        pass

    # A subclass never claims the one-object binding: it constructs
    # unbound and remains rejected by every exact-class gate.
    subclass = _ProofSub(
        proof_contract_version=proof.proof_contract_version,
        verifier_identity=proof.verifier_identity,
        verifier_version=proof.verifier_version,
        proof_id=proof.proof_id,
        proof_fingerprint=proof.proof_fingerprint,
        occurrence_id=proof.occurrence_id,
        parent_job_identity=proof.parent_job_identity,
        parent_job_fingerprint=proof.parent_job_fingerprint,
        intent_checkpoint_id=proof.intent_checkpoint_id,
        intent_fingerprint=proof.intent_fingerprint,
        phase=proof.phase,
        intent_idempotency_key=proof.intent_idempotency_key,
        operation_key=proof.operation_key,
        evidence=proof.evidence,
        manifest=proof.manifest,
        authorized_attempt_count=proof.authorized_attempt_count,
        accepted_at=proof.accepted_at,
        recorded_at=proof.recorded_at,
        fact_set_fingerprint=proof.fact_set_fingerprint,
        artifact_set_fingerprint=proof.artifact_set_fingerprint,
        source_effect_facts=proof.source_effect_facts,
        candidates=proof.candidates,
        code_revision=proof.code_revision,
        _capability=proof._capability,
    )
    for hostile in (subclass, proof.manifest, SimpleNamespace(), "proof", None):
        with pytest.raises(
            SidecarPrepareEffectProofRejection, match="not an exact genuine"
        ) as excinfo:
            proof_module._validate_genuine_prepare_effect_proof(hostile)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True
    # The one original still validates after all of the attacks.
    proof_module._validate_genuine_prepare_effect_proof(proof)


def test_reflective_nested_manifest_mutation_rejects_after_restoration_revalidates():
    # The proof fingerprint addresses the manifest only through its
    # content address and the capability snapshot shares the manifest
    # object, so a reflectively mutated nested manifest field must be
    # caught by the manifest class's own re-proof inside the proof's
    # frozen invariants (Codex R1 regression).
    scene = _scene({"source-0": _ready_candidate()})
    proof = _verify(scene)
    manifest = proof.manifest
    task = manifest.work_items[0].tasks[0]

    def _must_reject_tampered():
        with pytest.raises(
            SidecarPrepareEffectProofRejection, match="not an exact genuine"
        ) as excinfo:
            proof_module._validate_genuine_prepare_effect_proof(proof)
        assert str(excinfo.value) == proof_module._NOT_GENUINE_PROOF_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True

    # A tampered nested manifest input field: still bounded text, so
    # only the manifest's own canonical re-proof notices it.
    input_ref = manifest.inputs[0].ref
    assert input_ref != "artifact://tampered"
    object.__setattr__(manifest.inputs[0], "ref", "artifact://tampered")
    _must_reject_tampered()
    # The construction-path invariants fail the same tamper with the
    # structural constructor taxonomy, before any capability check.
    with pytest.raises((ValueError, TypeError)):
        SidecarPrepareEffectProof.__post_init__(proof)
    object.__setattr__(manifest.inputs[0], "ref", input_ref)
    proof_module._validate_genuine_prepare_effect_proof(proof)

    # A deeper tampered task route fingerprint: the derived route
    # identity no longer matches the fingerprint beside it.
    route_fingerprint = task.route.route_fingerprint
    object.__setattr__(task.route, "route_fingerprint", "9" * 64)
    _must_reject_tampered()
    with pytest.raises((ValueError, TypeError)):
        SidecarPrepareEffectProof.__post_init__(proof)
    object.__setattr__(task.route, "route_fingerprint", route_fingerprint)
    proof_module._validate_genuine_prepare_effect_proof(proof)

    # A tampered blind-packet digest: the derived blind-packet
    # identity no longer matches the digest beside it.
    packet_sha256 = task.blind_packet.sha256
    object.__setattr__(task.blind_packet, "sha256", "8" * 64)
    _must_reject_tampered()
    with pytest.raises((ValueError, TypeError)):
        SidecarPrepareEffectProof.__post_init__(proof)
    object.__setattr__(task.blind_packet, "sha256", packet_sha256)
    proof_module._validate_genuine_prepare_effect_proof(proof)

    # A tampered output expectation identity: the canonical manifest
    # payload — and therefore the recomputed fingerprint — moves.
    output_id = task.outputs[0].output_id
    object.__setattr__(task.outputs[0], "output_id", "drspot_" + "7" * 64)
    _must_reject_tampered()
    with pytest.raises((ValueError, TypeError)):
        SidecarPrepareEffectProof.__post_init__(proof)
    object.__setattr__(task.outputs[0], "output_id", output_id)
    proof_module._validate_genuine_prepare_effect_proof(proof)

    # An exact valid manifest still mints and replays deterministically.
    replay = _verify(scene)
    assert replay == proof
    assert replay.proof_id == proof.proof_id
    assert replay.proof_fingerprint == proof.proof_fingerprint
    proof_module._validate_genuine_prepare_effect_proof(replay)


def test_reflective_mutation_rejects_and_restoration_revalidates():
    proof = _verify(_scene())
    # Supported mutation APIs reject on the frozen value itself.
    with pytest.raises((AttributeError, TypeError, ValueError)):
        proof.code_revision = DRIFTED_REVISION
    # Reflectively tampered fields fail the private handoff.
    for field, value in (
        ("code_revision", DRIFTED_REVISION),
        ("recorded_at", RECORDED_AT + MICROSECOND),
        ("authorized_attempt_count", 2),
        ("occurrence_id", "occ-dr-9"),
        ("source_effect_facts", ()),
        ("candidates", ()),
        ("proof_fingerprint", "0" * 64),
        ("proof_id", "drspepp_" + "0" * 64),
    ):
        original = getattr(proof, field)
        object.__setattr__(proof, field, value)
        with pytest.raises(
            SidecarPrepareEffectProofRejection, match="not an exact genuine"
        ) as excinfo:
            proof_module._validate_genuine_prepare_effect_proof(proof)
        assert excinfo.value.__cause__ is None
        object.__setattr__(proof, field, original)
    proof_module._validate_genuine_prepare_effect_proof(proof)
    # The capability itself is immutable and not serializable.
    capability = proof._capability
    with pytest.raises((AttributeError, TypeError, ValueError)):
        capability._code_revision = DRIFTED_REVISION
    with pytest.raises((AttributeError, TypeError, ValueError)):
        del capability._code_revision
    with pytest.raises((AttributeError, TypeError, ValueError)):
        capability.__reduce__()


def test_capability_is_excluded_from_equality_repr_and_fingerprints():
    proof = _verify(_scene())
    twin = _verify(_scene())
    assert proof == twin
    assert hash(proof) == hash(twin)
    assert repr(proof) == repr(twin)
    assert "_capability" not in repr(proof)
    assert "capability" not in json.dumps(_proof_payload(proof))


# -- matrix 13: secret safety --------------------------------------------------------


def test_rejection_texts_are_fixed_frozen_categories():
    frozen = {
        proof_module._ABSENT_OCCURRENCE_TEXT,
        proof_module._PREPARE_INTENT_PREFIX_TEXT,
        proof_module._BINDING_TEXT,
        proof_module._SOURCE_FAILURE_TEXT,
        proof_module._INEXACT_SOURCE_TEXT,
        proof_module._ABSENT_MANIFEST_TEXT,
        proof_module._DUPLICATE_MANIFEST_TEXT,
        proof_module._MANIFEST_BINDING_TEXT,
        proof_module._OWNERSHIP_FENCE_TEXT,
        proof_module._EXPECTED_MANIFEST_TEXT,
        proof_module._ABSENT_EVIDENCE_TEXT,
        proof_module._REPLAY_TEXT,
        proof_module._MANIFEST_INEQUALITY_TEXT,
        proof_module._NOT_GENUINE_PROOF_TEXT,
    }
    assert len(frozen) == 14
    for text in frozen:
        assert text == text.strip()
        assert "{" not in text and "}" not in text
        assert SENTINEL_CLAIM not in text
    # A secret-bearing scene still rejects without echoing it.
    scene = _scene()
    scene.request = dataclasses.replace(
        scene.request, intent_idempotency_key=f"pi-{SENTINEL_CLAIM}"
    )
    with pytest.raises(SidecarPrepareEffectProofRejection) as excinfo:
        _verify(scene)
    message = str(excinfo.value)
    assert message == proof_module._BINDING_TEXT
    assert SENTINEL_CLAIM not in message


def test_repr_and_payloads_never_show_secrets_or_raw_bytes():
    scene = _scene({"source-0": _ready_candidate()})
    proof = _verify(scene)
    raw_capture_text = scene.captures[0].content_bytes.decode("utf-8")
    for rendering in (
        repr(proof),
        repr(scene.request),
        repr(scene.bundle),
        repr(proof.source_effect_facts[0]),
        repr(proof.candidates[0]),
    ):
        assert SENTINEL_CLAIM not in rendering
        assert "fixture claim" not in rendering
        assert "https://example.test" not in rendering
        assert "content_bytes" not in rendering
        assert raw_capture_text not in rendering
    # Raw capture bytes never reach the proof or its canonical
    # payload: only digests and the committed manifest identity. The
    # captured digest itself is a public inventory value the source
    # effect fact legitimately carries; the derived decision-source
    # digest beside it is a different, cutoff-safe identity.
    payload_text = json.dumps(_proof_payload(proof))
    assert "fixture claim" not in payload_text
    assert "https://example.test" not in payload_text
    assert raw_capture_text not in payload_text
    capture_digest = sha256(scene.captures[0].content_bytes).hexdigest()
    assert proof.source_effect_facts[0].captured_sha256 == capture_digest
    assert proof.source_effect_facts[0].decision_source_sha256 != capture_digest


# -- matrix 14: public surface and AST/import/API guards ------------------------------


def test_public_surface_exports_exactly_the_frozen_names():
    import trader.application as package

    for name in (
        "SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION",
        "SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION",
        "SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA",
        "SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA",
        "SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX",
        "SidecarPrepareEffectVerifierIdentity",
        "VerifySidecarPrepareEffectRequest",
        "SidecarPrepareEffectEvidence",
        "SidecarPrepareEffectProofSource",
        "SidecarPrepareSourceEffectFact",
        "SidecarPrepareEffectProof",
        "SidecarPrepareEffectProofRejection",
        "SidecarPrepareEffectVerifier",
    ):
        assert name in package.__all__, name
        assert getattr(package, name) is getattr(proof_module, name), name
    # The private handoff is not exported anywhere.
    assert "_validate_genuine_prepare_effect_proof" not in package.__all__
    assert not hasattr(package, "_validate_genuine_prepare_effect_proof")
    assert not hasattr(package, "_ProofCapability")
    assert not hasattr(package, "_ProofMintToken")
    # No completion, adapter, or later-phase surface is added.
    for later_surface in (
        "SidecarPrepareEffectCompletionRequest",
        "SidecarPrepareEffectCompletionService",
        "SidecarPrepareEffectCompletionPort",
        "SidecarPrepareEffectProofStore",
        "SidecarPrepareEffectProofRepository",
    ):
        assert not hasattr(package, later_surface)
    # The verifier identity is the one closed member.
    assert [member.value for member in SidecarPrepareEffectVerifierIdentity] == [
        "prepare.c3a-c2a-c1-replay"
    ]
    # The protocol exposes exactly the three frozen reads.
    public = {
        name
        for name in dir(SidecarPrepareEffectProofSource)
        if not name.startswith("_")
    }
    assert public == {
        "get_occurrence",
        "get_prepare_manifests",
        "get_prepare_effect_evidence",
    }


_ALLOWED_IMPORT_ROOTS = {
    "__future__",
    "hashlib",
    "json",
    "dataclasses",
    "datetime",
    "enum",
    "typing",
    "trader.jobs",
    "trader.jobs.daily_review_sidecar",
    "trader.application.sidecar_prepare_assembler",
    "trader.application.sidecar_prepare_fact_producer",
}


def _import_roots(source: Path) -> set[str]:
    tree = ast.parse(source.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    return roots


def test_module_imports_only_the_allowed_surface():
    source = Path(proof_module.__file__)
    assert _import_roots(source) <= _ALLOWED_IMPORT_ROOTS


def test_no_persistence_io_runtime_or_authority_surface_exists():
    source = Path(proof_module.__file__).read_text(encoding="utf-8")
    for banned_text in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "import os",
        "from pathlib",
        "Path(",
        "open(",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "trader.persistence",
        "trader.storage",
        "trader.cli",
        "trader.strategy",
        "trader.risk",
        "trader.execution",
        "research_bench",
        "judge_materialization",
        "discover_judge_cases",
        "runs/latest",
        "sidecar_prepare_persistence",
        "sidecar_collect",
    ):
        assert banned_text not in source, banned_text

    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {
                    "accept_prepare_manifest",
                    "append_checkpoint",
                    "register",
                    "now",
                    "today",
                    "utcnow",
                    "read_text",
                    "write_text",
                }, node.func.attr
                assert not node.func.attr.startswith("spawn"), node.func.attr
            if isinstance(node.func, ast.Name):
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node, ast.Attribute):
                assert node.attr != "environ", node.attr
            if isinstance(node, ast.Name):
                assert node.id != "os", node.id
        assert not isinstance(node, (ast.While, ast.AsyncFor))


def test_module_names_no_later_phase_or_production_authority():
    tree = ast.parse(Path(proof_module.__file__).read_text(encoding="utf-8"))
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
        "persist",
        "persistence",
        "fairness",
        "capacity",
        "delivery",
        "product_control",
        "reconcile_adjudication",
        "completion",
        "strategy",
        "risk",
        "approval",
        "trading",
        "scheduler",
        "network",
        "provider",
        "backend",
        "filesystem",
        "COMPLETED",
    ):
        assert later_authority not in identifiers, later_authority
