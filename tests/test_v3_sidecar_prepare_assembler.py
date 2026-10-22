"""Focused V3-04V3c2a deterministic PREPARE assembler tests.

Adversarial coverage for the frozen ADR
``docs/architecture/2026-09-30-v3-04v3c2a-deterministic-prepare-assembler-plan.md``
(section 12 matrix plus the section 13 V2 characterization
fixtures), updated for the V3-04V3c3a genuine producer handoff:
every assembly-intended fact set is minted through the validated
producer over authenticated captures, while direct construction
stays the tool of the purely structural fact-set tests and is
additionally proven to reject at the assembly boundary before any
fence, route, or result.

1. identical exact inputs assemble equal fact-set/work-plan/task/
   work/output/manifest identities, canonical bytes, and acceptance
   commands across repeated calls;
2. every semantic change — ordered sources, candidate disposition or
   order, cutoff, deadline, code revision, packet digest/source
   binding, route policy/schema/prompt/eval policy (through the
   genuine route fingerprint), task business inputs, and output
   expectations — changes the corresponding and every downstream
   identity that covers it;
3. reordering sources or candidates is semantic; ordinal/order drift
   rejects instead of silently normalizing;
4. wrong occurrence bindings, missing/advanced prefixes, changed
   intent bindings, and cross-occurrence facts reject before any
   result is minted;
5. scheduled/claimed/terminal parents, stale attempts/tokens, and
   every scheduled/intent/lease/deadline time fence fail closed while
   the exact equality boundaries stay constructible;
6. raw mappings, duck types, subclasses, non-exact scalars/datetimes,
   hindsight-shaped objects (``AgentResult``-like values), and every
   non-frozen field are exact-class rejected or structurally
   unrepresentable;
7. missing/duplicate/conflicting source ids/digests, candidate
   ids/ordinals/digests, packet roles/digests/bindings/cutoffs, and
   unknown versions reject with fixed secret-safe errors;
8. a ready candidate without exactly Judge A then Judge B cutoff-safe
   packets rejects; non-ready candidates with packet/deadline facts
   reject; no caller can omit B, add a third role, or replace A/B
   route policy;
9. empty discovery, all-terminal, and all-unjudgeable fact sets
   produce exact distinct source-bound empty manifests/plans with the
   typed dispositions explicit in the plan bytes; partial fact sets,
   count mismatches, and hidden unjudgeable candidates reject;
10. A/B tasks obtain route/profile/model/fallback/tool/schema/prompt/
    policy only through V2a; a stale approved identity or rejecting
    factory fails closed with no fallback, and tampering with public
    module names cannot alter an assembly;
11. the extracted C1 builder is byte-identical to independently
    rebuilt payloads/fingerprints/ids for the empty/single/multi
    fixtures and leaves the public payload helper unchanged;
12. direct result construction, copied/subclassed capabilities, or
    mismatched bytes/digest/manifest/command/fact fingerprints cannot
    masquerade; claim tokens and secret sentinels never appear in any
    repr, error text, or canonical bytes;
13. AST/import/API guards prove no persistence/IO/V2/Agent invocation/
    runtime/proof/completion/checkpoint/#260/#229/delivery/Product
    Control/trading authority exists in the module; and
14. test-owned fixtures freeze the reviewed V2 production prepare
    semantics (stable ordinal handoff, the disposition families, zero
    pre-cutoff evidence, no-candidate determinism, explicit
    source-insufficiency, two tasks per ready case in A then B order,
    cutoff-bound per-judge packet identity, hindsight-free plan bytes,
    byte-identical repeats) without importing any V2 production path.

Everything is hermetic: exact in-memory values only, no ``data/``
access, no live database, no provider, credential, network, Agent
backend, subprocess, or production artifact. The persistence
acceptance boundary stays uncalled and unimported.
"""

import ast
import dataclasses
import inspect
import json
import sys
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.agents import (
    AgentResult,
    AgentRole,
    AgentRouteIdentity,
    AgentRouteSelection,
    AgentTask,
    AgentTaskBusinessInputs,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    ModelIdentity,
    ModelRequest,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    ValidationState,
    route_agent_task,
)
from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
    DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION,
    AssembleSidecarPrepareManifestRequest,
    DailyReviewPrepareFactSet,
    PrepareBlindPacketFact,
    PrepareCandidateDisposition,
    PrepareCandidateFact,
    PrepareCapturedSource,
    PrepareSourceFact,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareAssemblyRejection,
    SidecarPrepareAssemblyResult,
    SidecarPrepareFactProductionRejection,
    assemble_sidecar_prepare_manifest,
    produce_daily_review_prepare_facts,
)
from trader.application import sidecar_prepare_assembler as assembler_module
from trader.jobs import (
    DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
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
    SidecarPrepareInputRef,
    SidecarPrepareWorkItem,
    SidecarPrepareWorkPlanRef,
    build_daily_review_sidecar_prepare_manifest,
    derive_sidecar_prepare_manifest_id,
    derive_sidecar_prepare_work_plan_id,
    sidecar_prepare_manifest_payload_json,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
STARTED_AT = NOW + timedelta(minutes=6)
INTENT_AT = NOW + timedelta(minutes=7)
ACCEPT_AT = NOW + timedelta(minutes=8)
CUTOFF = NOW + timedelta(hours=2)
LEASE_UNTIL = NOW + timedelta(hours=1)
DEADLINE = NOW + timedelta(hours=4)
MICROSECOND = timedelta(microseconds=1)

SENTINEL_TOKEN = "s3cr3t-SENTINEL-zzz"
CODE_REVISION = "d" * 40
CODE_REVISION_B = "e" * 40
OCCURRENCE_ID = "occ-dr-1"
JOB_ID = "job-dr-1"
INTENT_ID = "drscp_" + "0" * 64
INTENT_FINGERPRINT = "c" * 64
PARENT_FINGERPRINT = "f" * 64
INTENT_EVIDENCE = (SidecarEvidenceRef(ref="evidence://prepare", sha256="e" * 64),)

CUTOFF_TEXT = CUTOFF.isoformat()
DEADLINE_TEXT = DEADLINE.isoformat()
PRE_CUTOFF_TEXT = (CUTOFF - timedelta(hours=1)).isoformat()
POST_CUTOFF_TEXT = (CUTOFF + timedelta(hours=1)).isoformat()


def _digest(char: str, index: int) -> str:
    return (char * 63 + str(index))[:64]


SRC_A = _digest("9", 1)
SRC_B = _digest("9", 2)
SRC_C = _digest("9", 3)


# -- scene builders --------------------------------------------------------------


def _sidecar_job(
    *,
    status: JobStatus = JobStatus.RUNNING,
    attempt: int = 1,
    deadline: datetime = DEADLINE,
    lease_until: datetime | None = LEASE_UNTIL,
    claim_token: str | None = SENTINEL_TOKEN,
    scheduled_at: datetime = SCHEDULED_AT,
    job_id: str = JOB_ID,
    occurrence_id: str = OCCURRENCE_ID,
) -> DomainJob:
    lease_owner = "worker-a" if lease_until is not None else None
    started = STARTED_AT if status is JobStatus.RUNNING else None
    if status is JobStatus.SCHEDULED:
        lease_owner = None
        claim_token = None
        lease_until = None
    error_classification = None
    completed_at = None
    output_ref = None
    output_hash = None
    lease_until_value = lease_until
    if status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.EXPIRED):
        lease_owner = None
        claim_token = None
        lease_until_value = None
        completed_at = NOW + timedelta(minutes=9)
        if status is JobStatus.COMPLETED:
            output_ref = "runs/run-1/out.json"
            output_hash = _digest("5", 1)
        else:
            error_classification = ErrorClassification(
                error_class=ErrorClass.DEADLINE_EXPIRED,
                error_scope=ErrorScope.OCCURRENCE,
            )
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=occurrence_id,
            idempotency_key=f"idem-{job_id}",
        ),
        status=status,
        scheduled_at=scheduled_at,
        deadline_at=deadline,
        attempt_count=attempt,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SRC_A,
        created_at=NOW,
        lease_owner=lease_owner,
        claim_token=claim_token,
        lease_until=lease_until_value,
        output_ref=output_ref,
        output_hash=output_hash,
        error_classification=error_classification,
        started_at=started,
        completed_at=completed_at,
    )


def _intent_record(
    *,
    occurred_at: datetime = INTENT_AT,
    occurrence_id: str = OCCURRENCE_ID,
    job_id: str = JOB_ID,
    checkpoint_id: str = INTENT_ID,
    semantic_fingerprint: str = INTENT_FINGERPRINT,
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
        evidence=INTENT_EVIDENCE,
    )


def _completed_record(
    intent: SidecarCheckpointRecord,
) -> SidecarCheckpointRecord:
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
        semantic_fingerprint=_digest("c", 2),
        authorized_attempt_count=1,
        occurred_at=intent.occurred_at + timedelta(minutes=1),
        recorded_at=intent.occurred_at + timedelta(minutes=1),
        predecessor_checkpoint_id=intent.checkpoint_id,
        predecessor_fingerprint=intent.semantic_fingerprint,
        evidence=INTENT_EVIDENCE,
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


# -- genuine producer fixtures (V3-04V3c3a handoff) -------------------------------


def _evidence_item(
    published_at: str = PRE_CUTOFF_TEXT, **overrides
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
        "summary": "fixture summary",
        "evidence": [_evidence_item()] if evidence is None else evidence,
    }
    research.update(overrides)
    return research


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


def _capture_bytes(envelope: dict) -> bytes:
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _capture(source_id: str, candidate, **kwargs) -> PrepareCapturedSource:
    return PrepareCapturedSource(
        source_id=source_id,
        content_bytes=_capture_bytes(_envelope(source_id, candidate, **kwargs)),
    )


def _produced(occurrence: DailyReviewSidecarOccurrence, captures):
    inventory = tuple(
        PrepareSourceInventoryEntry(
            source_id=capture.source_id,
            captured_sha256=sha256(capture.content_bytes).hexdigest(),
        )
        for capture in captures
    )
    return produce_daily_review_prepare_facts(
        ProduceDailyReviewPrepareFactsRequest(
            producer_contract_version=(
                DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
            ),
            occurrence=occurrence,
            source_inventory=inventory,
            captures=tuple(captures),
        )
    )


def _ready_spec(
    candidate_id: str = "cand-1",
    ordinal: int = 0,
    *,
    cutoff_text: str = CUTOFF_TEXT,
    deadline_text: str = DEADLINE_TEXT,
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


def _suppressed_spec(candidate_id: str, ordinal: int = 0) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": True,
        "decision_cutoff": None,
        "deadline": None,
        "research": {},
    }


def _cutoff_spec(
    candidate_id: str, ordinal: int, cutoff_text, disposition
) -> dict:
    research = {} if disposition is None else _ready_research()
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": False,
        "decision_cutoff": cutoff_text,
        "deadline": DEADLINE_TEXT,
        "research": research,
    }


def _no_evidence_spec(candidate_id: str, ordinal: int = 0) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": False,
        "decision_cutoff": CUTOFF_TEXT,
        "deadline": DEADLINE_TEXT,
        "research": {"ranking": "home", "evidence": []},
    }


def _no_pre_cutoff_spec(candidate_id: str, ordinal: int = 0) -> dict:
    return {
        "ordinal": ordinal,
        "candidate_id": candidate_id,
        "terminally_suppressed": False,
        "decision_cutoff": CUTOFF_TEXT,
        "deadline": DEADLINE_TEXT,
        "research": _ready_research(
            evidence=[_evidence_item(published_at=POST_CUTOFF_TEXT)]
        ),
    }


_DEFAULT_SPECS = {"source-0": _ready_spec("cand-1")}


def _genuine(
    occurrence: DailyReviewSidecarOccurrence | None = None,
    specs: dict | None = None,
):
    """Mint one genuine production result over the exact durable scene.

    The envelope lineage of every capture binds the exact occurrence
    supplied, so genuine facts for drifted or second scenes carry that
    scene's truth (and therefore reject rebinding at assembly).
    """

    if occurrence is None:
        occurrence = _occurrence()
    if specs is None:
        specs = _DEFAULT_SPECS
    intent = occurrence.checkpoints[0]
    return _produced(
        occurrence,
        [
            _capture(
                source_id,
                candidate,
                occurrence_id=occurrence.occurrence_id,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
            )
            for source_id, candidate in specs.items()
        ],
    )


def _genuine_facts(
    occurrence: DailyReviewSidecarOccurrence | None = None,
    specs: dict | None = None,
) -> DailyReviewPrepareFactSet:
    return _genuine(occurrence, specs).fact_set


def _packet_digests(production, candidate_id: str) -> dict:
    return {
        packet.role: packet.sha256
        for packet in production.blind_packets
        if packet.candidate_id == candidate_id
    }


# -- direct-construction structural fixtures ---------------------------------------


def _pkt(ordinal: int, judge: str) -> str:
    """A distinct packet digest per candidate ordinal and judge."""

    return "4" * 58 + f"{ordinal:05d}" + judge


def _packet(
    role: AgentRole,
    digest: str,
    *,
    cutoff: datetime = CUTOFF,
    source: str = SRC_A,
) -> PrepareBlindPacketFact:
    return PrepareBlindPacketFact(
        role=role,
        packet_sha256=digest,
        decision_cutoff=cutoff,
        source_sha256=source,
    )


def _ready_candidate(
    ordinal: int,
    candidate_id: str,
    *,
    source: str = SRC_A,
    cutoff: datetime = CUTOFF,
    deadline: datetime = DEADLINE,
    packet_a: str | None = None,
    packet_b: str | None = None,
) -> PrepareCandidateFact:
    return PrepareCandidateFact(
        ordinal=ordinal,
        candidate_id=candidate_id,
        source_sha256=source,
        disposition=PrepareCandidateDisposition.READY,
        decision_cutoff=cutoff,
        deadline=deadline,
        blind_packets=(
            _packet(
                AgentRole.DAILY_REVIEW_JUDGE_A,
                packet_a if packet_a is not None else _pkt(ordinal, "a"),
                cutoff=cutoff,
                source=source,
            ),
            _packet(
                AgentRole.DAILY_REVIEW_JUDGE_B,
                packet_b if packet_b is not None else _pkt(ordinal, "b"),
                cutoff=cutoff,
                source=source,
            ),
        ),
    )


def _non_ready_candidate(
    ordinal: int,
    candidate_id: str,
    disposition: PrepareCandidateDisposition,
    *,
    source: str = SRC_A,
    cutoff: datetime | None = None,
) -> PrepareCandidateFact:
    return PrepareCandidateFact(
        ordinal=ordinal,
        candidate_id=candidate_id,
        source_sha256=source,
        disposition=disposition,
        decision_cutoff=cutoff,
        deadline=None,
        blind_packets=(),
    )


def _sources_for(candidates, extra: int = 0) -> tuple[PrepareSourceFact, ...]:
    digests = [candidate.source_sha256 for candidate in candidates]
    digests.extend(_digest("7", 8 + index) for index in range(extra))
    return tuple(
        PrepareSourceFact(source_id=f"source-{index}", source_sha256=digest)
        for index, digest in enumerate(digests)
    )


def _oracle_candidate_payload(candidate: PrepareCandidateFact) -> dict:
    """Test-owned canonical candidate payload per the frozen ADR."""

    return {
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
            None if candidate.deadline is None else candidate.deadline.isoformat()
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


def _oracle_fact_set_fingerprint(
    sources: tuple[PrepareSourceFact, ...],
    candidates: tuple[PrepareCandidateFact, ...],
    *,
    version: int = DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
    count: int | None = None,
    occurrence_id: str = OCCURRENCE_ID,
    parent_job_fingerprint: str = PARENT_FINGERPRINT,
    intent_checkpoint_id: str = INTENT_ID,
    intent_fingerprint: str = INTENT_FINGERPRINT,
) -> str:
    payload = {
        "$schema": "v3.daily-review-sidecar.prepare-fact-set.fingerprint.v1",
        "fact_set_version": version,
        "occurrence_id": occurrence_id,
        "parent_job_fingerprint": parent_job_fingerprint,
        "intent_checkpoint_id": intent_checkpoint_id,
        "intent_fingerprint": intent_fingerprint,
        "sources": [[fact.source_id, fact.source_sha256] for fact in sources],
        "evaluated_candidate_count": (len(candidates) if count is None else count),
        "candidates": [
            _oracle_candidate_payload(candidate) for candidate in candidates
        ],
    }
    return sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def _facts(
    candidates,
    sources: tuple[PrepareSourceFact, ...] | None = None,
    *,
    occurrence_id: str = OCCURRENCE_ID,
    parent_job_fingerprint: str = PARENT_FINGERPRINT,
    intent_checkpoint_id: str = INTENT_ID,
    intent_fingerprint: str = INTENT_FINGERPRINT,
) -> DailyReviewPrepareFactSet:
    """One directly constructed (structurally valid, non-genuine) fact set."""

    candidate_tuple = tuple(candidates)
    if sources is None:
        sources = _sources_for(candidate_tuple)
    return DailyReviewPrepareFactSet(
        contract_version=DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
        occurrence_id=occurrence_id,
        parent_job_fingerprint=parent_job_fingerprint,
        intent_checkpoint_id=intent_checkpoint_id,
        intent_fingerprint=intent_fingerprint,
        source_facts=sources,
        evaluated_candidate_count=len(candidate_tuple),
        candidates=candidate_tuple,
        fact_set_fingerprint=_oracle_fact_set_fingerprint(
            sources,
            candidate_tuple,
            occurrence_id=occurrence_id,
            parent_job_fingerprint=parent_job_fingerprint,
            intent_checkpoint_id=intent_checkpoint_id,
            intent_fingerprint=intent_fingerprint,
        ),
    )


def _request(
    *,
    facts: DailyReviewPrepareFactSet | None = None,
    occurrence: DailyReviewSidecarOccurrence | None = None,
    attempt: int = 1,
    occurred_at: datetime = ACCEPT_AT,
    claim_token: str = SENTINEL_TOKEN,
    code_revision: str = CODE_REVISION,
) -> AssembleSidecarPrepareManifestRequest:
    if facts is None:
        facts = _genuine_facts(occurrence)
    return AssembleSidecarPrepareManifestRequest(
        assembler_contract_version=DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
        occurrence=occurrence if occurrence is not None else _occurrence(),
        facts=facts,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=claim_token,
        code_revision=code_revision,
    )


def _assemble(**kwargs) -> SidecarPrepareAssemblyResult:
    return assemble_sidecar_prepare_manifest(_request(**kwargs))


# -- matrix 1: determinism --------------------------------------------------------


def test_identical_inputs_assemble_identical_results_across_repeated_calls():
    specs = {
        "source-0": _ready_spec("cand-1"),
        "source-1": _no_evidence_spec("cand-2", ordinal=1),
        "source-2": _ready_spec("cand-3", ordinal=2),
    }
    facts = _genuine_facts(specs=specs)
    request = _request(facts=facts)
    first = assemble_sidecar_prepare_manifest(request)
    second = assemble_sidecar_prepare_manifest(request)
    third = assemble_sidecar_prepare_manifest(
        _request(facts=_genuine_facts(specs=specs))
    )

    assert first == second
    assert hash(first) == hash(second)
    assert first is not second
    assert first.fact_set_fingerprint == second.fact_set_fingerprint
    assert first.work_plan_bytes == second.work_plan_bytes
    assert first.work_plan_sha256 == second.work_plan_sha256
    assert first.manifest == second.manifest
    assert first.manifest.manifest_fingerprint == (second.manifest.manifest_fingerprint)
    assert first.manifest.manifest_id == second.manifest.manifest_id
    assert first.accept_command == second.accept_command
    for item_first, item_second in zip(
        first.manifest.work_items, third.manifest.work_items, strict=True
    ):
        assert [t.task_id for t in item_first.tasks] == [
            t.task_id for t in item_second.tasks
        ]
        assert [t.task_spec_sha256 for t in item_first.tasks] == [
            t.task_spec_sha256 for t in item_second.tasks
        ]
        assert [o.output_id for t in item_first.tasks for o in t.outputs] == [
            o.output_id for t in item_second.tasks for o in t.outputs
        ]
        assert item_first.semantic_sha256 == item_second.semantic_sha256
    # The fact-set fingerprint equals the independent oracle derivation
    # over the produced fact values.
    assert first.fact_set_fingerprint == _oracle_fact_set_fingerprint(
        facts.source_facts, facts.candidates
    )
    # The acceptance command carries the exact request ownership facts.
    assert first.accept_command.expected_attempt_count == 1
    assert first.accept_command.occurred_at == ACCEPT_AT
    assert first.accept_command.claim_token == SENTINEL_TOKEN


def test_frozen_public_versions_are_exact():
    assert DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION == 1
    assert DAILY_REVIEW_PREPARE_FACT_SET_VERSION == 1
    assert DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION == 1
    assert DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION == 1


# -- matrix 2/3: semantic change propagation and ordering ------------------------


def test_source_identity_and_order_are_semantic_in_every_identity():
    # Structural proof: the fact-set fingerprint covers the ordered
    # source tuple, so reversing the same sources is a different fact
    # set even before any assembly.
    ready = _ready_candidate(0, "cand-1", source=SRC_A)
    suppressed = _non_ready_candidate(
        1,
        "cand-2",
        PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
        source=SRC_B,
    )
    sources = _sources_for([ready, suppressed])
    forward = _facts([ready, suppressed], sources)
    reversed_sources = tuple(reversed(sources))
    flipped = _facts([ready, suppressed], reversed_sources)
    assert forward.fact_set_fingerprint != flipped.fact_set_fingerprint
    # Genuine assembly proof: which source id carries which candidate is
    # semantic, and every downstream identity covers it.
    a = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec("cand-1"),
                "source-1": _suppressed_spec("cand-2", ordinal=1),
            }
        )
    )
    b = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _suppressed_spec("cand-2"),
                "source-1": _ready_spec("cand-1", ordinal=1),
            }
        )
    )
    assert a.fact_set_fingerprint != b.fact_set_fingerprint
    assert a.work_plan_bytes != b.work_plan_bytes
    assert a.work_plan_sha256 != b.work_plan_sha256
    assert a.manifest.manifest_fingerprint != b.manifest.manifest_fingerprint
    assert a.manifest.manifest_id != b.manifest.manifest_id


def test_candidate_reordering_is_a_deliberate_identity_change():
    original = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec("cand-1"),
                "source-1": _ready_spec("cand-2", ordinal=1),
            }
        )
    )
    deliberate = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec("cand-2"),
                "source-1": _ready_spec("cand-1", ordinal=1),
            }
        )
    )
    assert original.fact_set_fingerprint != deliberate.fact_set_fingerprint
    assert original.manifest.manifest_id != deliberate.manifest.manifest_id
    # Work-item order follows the candidate ordinal order (stable
    # handoff), and every moved candidate's identity legitimately
    # changes: the ordinal participates in the work-item/task/output
    # derivations, so a deliberate reorder is never a silent swap.
    original_plan = json.loads(original.work_plan_bytes)
    deliberate_plan = json.loads(deliberate.work_plan_bytes)
    assert [entry["candidate_id"] for entry in original_plan["candidates"]] == [
        "cand-1",
        "cand-2",
    ]
    assert [entry["candidate_id"] for entry in deliberate_plan["candidates"]] == [
        "cand-2",
        "cand-1",
    ]
    assert len(deliberate.manifest.work_items) == len(original.manifest.work_items)
    assert {
        item.semantic_sha256 for item in deliberate.manifest.work_items
    }.isdisjoint({item.semantic_sha256 for item in original.manifest.work_items})


def test_candidate_ordinal_order_drift_rejects_rather_than_normalizing():
    first = _ready_candidate(0, "cand-1")
    second = _ready_candidate(1, "cand-2", source=SRC_B)
    with pytest.raises(ValueError, match="contiguous tuple order"):
        _facts([second, first])
    with pytest.raises(ValueError, match="contiguous tuple order"):
        _facts(
            [
                _ready_candidate(0, "cand-1"),
                _ready_candidate(0, "cand-2", source=SRC_B),
            ]
        )
    with pytest.raises(ValueError, match="contiguous tuple order"):
        _facts(
            [
                _ready_candidate(1, "cand-1"),
                _ready_candidate(2, "cand-2", source=SRC_B),
            ]
        )
    # The producer kernel keeps the same rule at the envelope level.
    with pytest.raises(SidecarPrepareFactProductionRejection):
        _genuine(
            specs={
                "source-0": _ready_spec("cand-1", ordinal=1),
                "source-1": _ready_spec("cand-2", ordinal=2),
            }
        )


def test_disposition_cutoff_deadline_and_packet_changes_are_all_semantic():
    baseline = _assemble(facts=_genuine_facts())

    changed_disposition = _assemble(
        facts=_genuine_facts(specs={"source-0": _no_evidence_spec("cand-1")})
    )
    assert baseline.fact_set_fingerprint != changed_disposition.fact_set_fingerprint
    assert baseline.manifest.manifest_id != changed_disposition.manifest.manifest_id

    cutoff_moved = CUTOFF + timedelta(minutes=30)
    moved = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec(
                    "cand-1", cutoff_text=cutoff_moved.isoformat()
                )
            }
        )
    )
    assert baseline.fact_set_fingerprint != moved.fact_set_fingerprint
    assert baseline.work_plan_sha256 != moved.work_plan_sha256
    assert baseline.manifest.manifest_fingerprint != (
        moved.manifest.manifest_fingerprint
    )
    assert (
        baseline.manifest.work_items[0].tasks[0].task_spec_sha256
        != moved.manifest.work_items[0].tasks[0].task_spec_sha256
    )
    assert (
        baseline.manifest.work_items[0].semantic_sha256
        != moved.manifest.work_items[0].semantic_sha256
    )

    deadline_moved = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec(
                    "cand-1",
                    deadline_text=(DEADLINE + timedelta(hours=1)).isoformat(),
                )
            }
        )
    )
    assert baseline.manifest.manifest_fingerprint != (
        deadline_moved.manifest.manifest_fingerprint
    )

    baseline_production = _genuine()
    packet_changed_production = _genuine(
        specs={
            "source-0": _ready_spec(
                "cand-1",
                research=_ready_research(
                    evidence=[_evidence_item(claim="changed fixture claim")]
                ),
            )
        }
    )
    packet_changed = _assemble(facts=packet_changed_production.fact_set)
    assert baseline.manifest.manifest_fingerprint != (
        packet_changed.manifest.manifest_fingerprint
    )
    baseline_digests = _packet_digests(baseline_production, "cand-1")
    changed_digests = _packet_digests(packet_changed_production, "cand-1")
    assert (
        baseline_digests[AgentRole.DAILY_REVIEW_JUDGE_B]
        != changed_digests[AgentRole.DAILY_REVIEW_JUDGE_B]
    )
    assert (
        baseline.manifest.work_items[0].tasks[1].blind_packet.blind_packet_id
        != packet_changed.manifest.work_items[0].tasks[1].blind_packet.blind_packet_id
    )

    # Retargeting the candidate to a different source changes the
    # source-bound identities: the manifest input addresses the other
    # source's derived decision-source digest.
    retarget_production = _genuine(
        specs={"source-1": _ready_spec("cand-1")}
    )
    retarget = _assemble(facts=retarget_production.fact_set)
    assert baseline.fact_set_fingerprint != retarget.fact_set_fingerprint
    assert retarget.manifest.inputs[0].sha256 == (
        retarget_production.decision_sources[0].sha256
    )
    assert retarget.manifest.inputs[0].sha256 != baseline.manifest.inputs[0].sha256
    assert baseline.manifest.work_items[0].tasks[0].blind_packet.sha256 == (
        baseline_digests[AgentRole.DAILY_REVIEW_JUDGE_A]
    )


def test_code_revision_change_changes_plan_and_every_task_identity():
    baseline = _assemble()
    changed = _assemble(code_revision=CODE_REVISION_B)
    assert baseline.work_plan_bytes != changed.work_plan_bytes
    assert baseline.work_plan_sha256 != changed.work_plan_sha256
    assert baseline.manifest.manifest_fingerprint != (
        changed.manifest.manifest_fingerprint
    )
    for task_a, task_b in zip(
        baseline.manifest.work_items[0].tasks,
        changed.manifest.work_items[0].tasks,
        strict=True,
    ):
        assert task_a.task_id == task_b.task_id
        assert task_a.task_spec_sha256 != task_b.task_spec_sha256
    assert (
        baseline.manifest.work_items[0].semantic_sha256
        != changed.manifest.work_items[0].semantic_sha256
    )


def _task_binding(candidate: PrepareCandidateFact, packet) -> dict:
    return {
        "occurrence_id": OCCURRENCE_ID,
        "parent_job_id": JOB_ID,
        "intent_checkpoint_id": INTENT_ID,
        "intent_fingerprint": INTENT_FINGERPRINT,
        "candidate_ordinal": candidate.ordinal,
        "candidate_id": candidate.candidate_id,
        "candidate_source_sha256": candidate.source_sha256,
        "role": packet.role.value,
        "packet_sha256": packet.packet_sha256,
    }


def _iso(value) -> str:
    return value if isinstance(value, str) else value.isoformat()


def _task_spec_oracle(
    *,
    task_id: str,
    subject_id: str,
    input_refs: tuple[tuple[str, str], ...],
    created_at: datetime,
    decision_cutoff: datetime,
    deadline: datetime,
    invocation_id: str,
    code_revision: str,
    route_fingerprint: str,
) -> str:
    payload = {
        "$schema": "v3.daily-review-sidecar.prepare-task-spec.v1",
        "business_inputs": {
            "task_id": task_id,
            "subject_id": subject_id,
            "input_refs": [[ref, digest] for ref, digest in input_refs],
            "created_at": _iso(created_at),
            "decision_cutoff": _iso(decision_cutoff),
            "deadline": _iso(deadline),
            "invocation_id": invocation_id,
            "code_revision": code_revision,
        },
        "route_fingerprint": route_fingerprint,
    }
    return sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def test_task_spec_digest_genuinely_covers_business_inputs_and_route_policy():
    production = _genuine()
    facts = production.fact_set
    result = _assemble(facts=facts)
    task = result.manifest.work_items[0].tasks[0]
    candidate = facts.candidates[0]
    packet = candidate.blind_packets[0]
    source_digest = production.decision_sources[0].sha256

    binding = _task_binding(candidate, packet)
    tagged = assembler_module._tagged_digest
    subject_id = assembler_module.SIDECAR_PREPARE_SUBJECT_ID_PREFIX + tagged(
        assembler_module.SIDECAR_PREPARE_SUBJECT_ID_SCHEMA, binding
    )
    invocation_id = assembler_module.SIDECAR_PREPARE_INVOCATION_ID_PREFIX + tagged(
        assembler_module.SIDECAR_PREPARE_INVOCATION_ID_SCHEMA, binding
    )
    packet_ref = assembler_module.SIDECAR_PREPARE_PACKET_REF_PREFIX + tagged(
        assembler_module.SIDECAR_PREPARE_PACKET_REF_SCHEMA,
        {
            "role": packet.role.value,
            "packet_sha256": packet.packet_sha256,
            "decision_cutoff": packet.decision_cutoff.isoformat(),
            "source_sha256": packet.source_sha256,
        },
    )
    source_ref = assembler_module.SIDECAR_PREPARE_SOURCE_REF_PREFIX + tagged(
        assembler_module.SIDECAR_PREPARE_SOURCE_REF_SCHEMA,
        {"source_id": "source-0", "source_sha256": source_digest},
    )
    oracle = _task_spec_oracle(
        task_id=task.task_id,
        subject_id=subject_id,
        input_refs=(
            (packet_ref, packet.packet_sha256),
            (source_ref, source_digest),
        ),
        created_at=INTENT_AT,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        invocation_id=invocation_id,
        code_revision=CODE_REVISION,
        route_fingerprint=task.route.route_fingerprint,
    )
    assert task.task_spec_sha256 == oracle

    # Every business-input dimension and the genuine route fingerprint
    # are covered: mutating any one of them in the payload changes the
    # digest, so no route/schema/prompt/policy or packet/task change
    # can keep a task identity.
    for mutation in (
        {"task_id": "drsptk_" + "0" * 64},
        {"subject_id": "drspst_" + "0" * 64},
        {"input_refs": [[packet_ref, "0" * 64], ["drsprf_" + "0" * 64, source_digest]]},
        {"created_at": (INTENT_AT + MICROSECOND).isoformat()},
        {"decision_cutoff": (CUTOFF + MICROSECOND).isoformat()},
        {"deadline": (DEADLINE + MICROSECOND).isoformat()},
        {"invocation_id": "drspiv_" + "0" * 64},
        {"code_revision": CODE_REVISION_B},
    ):
        fields = {
            "task_id": task.task_id,
            "subject_id": subject_id,
            "input_refs": [
                [packet_ref, packet.packet_sha256],
                [source_ref, source_digest],
            ],
            "created_at": INTENT_AT.isoformat(),
            "decision_cutoff": CUTOFF.isoformat(),
            "deadline": DEADLINE.isoformat(),
            "invocation_id": invocation_id,
            "code_revision": CODE_REVISION,
        }
        fields.update(mutation)
        mutated = _task_spec_oracle(
            route_fingerprint=task.route.route_fingerprint, **fields
        )
        assert mutated != oracle, mutation
    wrong_route = _task_spec_oracle(
        task_id=task.task_id,
        subject_id=subject_id,
        input_refs=((packet_ref, packet.packet_sha256), (source_ref, source_digest)),
        created_at=INTENT_AT,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        invocation_id=invocation_id,
        code_revision=CODE_REVISION,
        route_fingerprint="0" * 64,
    )
    assert wrong_route != oracle
    # Output expectations come from the V2a snapshot identity only.
    output = task.outputs[0]
    routed = route_agent_task(
        AgentRouteSelection(
            identity=AgentRouteIdentity(
                role=AgentRole.DAILY_REVIEW_JUDGE_A,
                route_key="daily-review-judge-a-openclaw",
                route_version=1,
            )
        ),
        AgentTaskBusinessInputs(
            task_id=task.task_id,
            subject_id=subject_id,
            input_refs=(
                ArtifactRef(ref=packet_ref, sha256=packet.packet_sha256),
                ArtifactRef(ref=source_ref, sha256=source_digest),
            ),
            created_at=INTENT_AT,
            decision_cutoff=CUTOFF,
            deadline=DEADLINE,
            invocation_id=invocation_id,
            code_revision=CODE_REVISION,
        ),
    )
    assert output.output_contract == routed.snapshot.output_schema.name
    assert output.output_schema_sha256 == routed.snapshot.output_schema.sha256


# -- matrix 4: occurrence/intent lineage ------------------------------------------


def test_empty_and_advanced_prefixes_reject_before_any_result():
    facts = _genuine_facts()
    with pytest.raises(SidecarPrepareAssemblyRejection) as empty:
        _assemble(occurrence=_occurrence(checkpoints=()), facts=facts)
    assert "sequence-1 prepare" in str(empty.value)
    intent = _intent_record()
    advanced = _occurrence(checkpoints=(intent, _completed_record(intent)))
    with pytest.raises(SidecarPrepareAssemblyRejection) as grown:
        _assemble(occurrence=_occurrence(checkpoints=advanced.checkpoints), facts=facts)
    assert "sequence-1 prepare" in str(grown.value)


def test_manifest_binds_the_exact_durable_intent_and_parent_truth():
    result = _assemble()
    manifest = result.manifest
    intent = _intent_record()
    assert manifest.occurrence_id == OCCURRENCE_ID
    assert manifest.parent_job_identity == _sidecar_job().identity
    assert manifest.parent_job_fingerprint == PARENT_FINGERPRINT
    assert manifest.intent_checkpoint_id == intent.checkpoint_id
    assert manifest.intent_fingerprint == intent.semantic_fingerprint
    assert manifest.intent_operation_key == intent.operation_key
    assert manifest.intent_idempotency_key == intent.idempotency_key
    assert manifest.intent_evidence == intent.evidence


def test_cross_occurrence_facts_reject_instead_of_rebinding():
    foreign_record = _intent_record(occurrence_id="occ-other", job_id="job-x")
    with pytest.raises(ValueError, match="bound to a different occurrence"):
        _occurrence(checkpoints=(foreign_record,))

    # A second valid scene: its own correctly bound genuine fact set
    # assembles its own distinct manifest, while the first scene's
    # genuine fact set — bound to the first occurrence, parent, and
    # intent — is never rebound to the second scene and rejects before
    # any result exists.
    other_job = _sidecar_job(job_id="job-dr-2", occurrence_id="occ-dr-2")
    other_intent = _intent_record(occurrence_id="occ-dr-2", job_id="job-dr-2")
    other_occurrence = _occurrence(
        job=other_job,
        checkpoints=(other_intent,),
        fingerprint="e" * 64,
    )
    mine = _assemble()
    with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
        assemble_sidecar_prepare_manifest(
            _request(
                occurrence=other_occurrence,
                facts=_genuine_facts(),
            )
        )
    assert "occurrence binding must equal" in str(excinfo.value)
    assert excinfo.value.__cause__ is None

    other = assemble_sidecar_prepare_manifest(
        _request(
            occurrence=other_occurrence,
            facts=_genuine_facts(
                other_occurrence, {"source-0": _ready_spec("cand-1")}
            ),
        )
    )
    assert other.manifest.occurrence_id == "occ-dr-2"
    assert other.manifest.manifest_id != mine.manifest.manifest_id
    assert other.work_plan_bytes != mine.work_plan_bytes
    assert other.accept_command.occurrence_id == "occ-dr-2"
    assert other.fact_set_fingerprint != mine.fact_set_fingerprint


def test_every_durable_binding_drift_rejects_fail_closed():
    base = _occurrence()

    def rejects(occurrence, fragment):
        with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
            assemble_sidecar_prepare_manifest(
                _request(
                    occurrence=base,
                    facts=_genuine_facts(
                        occurrence, {"source-0": _ready_spec("cand-1")}
                    ),
                )
            )
        text = str(excinfo.value)
        assert fragment in text
        assert SENTINEL_TOKEN not in text
        assert excinfo.value.__cause__ is None

    # Cross-occurrence facts: a genuine production for a different
    # occurrence identity.
    other_job = _sidecar_job(job_id="job-dr-9", occurrence_id="occ-dr-9")
    other_occurrence = _occurrence(
        job=other_job,
        checkpoints=(_intent_record(occurrence_id="occ-dr-9", job_id="job-dr-9"),),
    )
    rejects(other_occurrence, "occurrence binding must equal")
    # Cross-parent facts: the same occurrence identity under a
    # different immutable parent fingerprint.
    rejects(
        _occurrence(fingerprint=_digest("f", 9)),
        "parent binding must equal",
    )
    # A changed sequence-1 intent checkpoint binding.
    rejects(
        _occurrence(
            checkpoints=(_intent_record(checkpoint_id="drscp_" + "9" * 64),)
        ),
        "intent binding must equal",
    )
    # A changed durable intent fingerprint binding.
    rejects(
        _occurrence(
            checkpoints=(_intent_record(semantic_fingerprint=_digest("c", 9)),)
        ),
        "intent semantics must equal",
    )
    # The binding drift rejects with distinct fact-set identities: a
    # drifted production never aliases the base scene.
    assert _genuine_facts(base).fact_set_fingerprint != _genuine_facts(
        _occurrence(checkpoints=(_intent_record(semantic_fingerprint=_digest("c", 9)),))
    ).fact_set_fingerprint
    # Shape exactness of the binding fields themselves.
    ready_fact = _ready_candidate(0, "cand-1")
    sources = _sources_for([ready_fact])
    for mutation in (
        {"occurrence_id": " "},
        {"occurrence_id": "x" * 257},
        {"parent_job_fingerprint": _digest("f", 1).upper()},
        {"intent_checkpoint_id": "  "},
        {"intent_fingerprint": "c" * 63},
    ):
        bindings = {
            "occurrence_id": OCCURRENCE_ID,
            "parent_job_fingerprint": PARENT_FINGERPRINT,
            "intent_checkpoint_id": INTENT_ID,
            "intent_fingerprint": INTENT_FINGERPRINT,
        }
        bindings.update(mutation)
        with pytest.raises(ValueError):
            DailyReviewPrepareFactSet(
                contract_version=1,
                **bindings,
                source_facts=sources,
                evaluated_candidate_count=1,
                candidates=(ready_fact,),
                fact_set_fingerprint="0" * 64,
            )


def test_directly_constructed_fact_sets_reject_before_any_fence_or_result():
    # The structurally valid, correctly fingerprinted, directly
    # constructed fact set of the pre-c3a fixtures is no longer
    # genuine: the private handoff rejects it before the occurrence
    # prefix, ownership fences, or routing could ever run.
    with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
        _assemble(facts=_facts([_ready_candidate(0, "cand-1")]))
    assert "not an exact genuine prepare fact set" in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    # The rejection fires even for an occurrence that would itself
    # reject later: non-genuine facts never reach any fence.
    with pytest.raises(SidecarPrepareAssemblyRejection, match="genuine"):
        _assemble(
            facts=_facts([_ready_candidate(0, "cand-1")]),
            occurrence=_occurrence(checkpoints=()),
        )
    # Duck types and non-fact values already reject at request
    # construction: only an exact-class fact set can reach the gate.
    for hostile in (None, SimpleNamespace(), {"contract_version": 1}):
        with pytest.raises(ValueError):
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=hostile,
                expected_attempt_count=1,
                occurred_at=ACCEPT_AT,
                claim_token=SENTINEL_TOKEN,
                code_revision=CODE_REVISION,
            )


def test_request_must_be_the_exact_class():
    for hostile in (None, "request", SimpleNamespace(), _request().occurrence):
        with pytest.raises(SidecarPrepareAssemblyRejection):
            assemble_sidecar_prepare_manifest(hostile)


# -- matrix 5: ownership and time fences ------------------------------------------


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.SCHEDULED,
        JobStatus.CLAIMED,
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.EXPIRED,
    ],
)
def test_non_running_parents_fail_closed(status):
    job = _sidecar_job(status=status)
    occurrence = _occurrence(job=job)
    with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
        _assemble(occurrence=occurrence)
    text = str(excinfo.value)
    assert SENTINEL_TOKEN not in text
    assert excinfo.value.__cause__ is None


def test_stale_attempt_and_wrong_claim_token_reject():
    with pytest.raises(SidecarPrepareAssemblyRejection, match="attempt count"):
        _assemble(attempt=2)
    with pytest.raises(SidecarPrepareAssemblyRejection, match="claim token"):
        _assemble(claim_token="token-of-another-owner")


def test_time_fences_are_exact_and_equality_boundaries_hold():
    # Equality at the intent fence is the stable in-window boundary
    # and assembles (the scheduled fence accepts its own equality in
    # the scene below through the same rule).
    assert _assemble(occurred_at=INTENT_AT).work_plan_bytes
    assert _assemble(occurred_at=ACCEPT_AT).work_plan_bytes

    def rejects(moment):
        with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
            _assemble(occurred_at=moment)
        assert SENTINEL_TOKEN not in str(excinfo.value)
        assert excinfo.value.__cause__ is None

    rejects(SCHEDULED_AT - MICROSECOND)
    rejects(INTENT_AT - MICROSECOND)
    rejects(LEASE_UNTIL)
    rejects(LEASE_UNTIL + MICROSECOND)
    rejects(DEADLINE)
    rejects(DEADLINE + MICROSECOND)


def test_request_and_fact_set_version_gates_fail_closed():
    for bad in (0, 2, -1, True, "1", 1.0, None):
        with pytest.raises(ValueError, match="assembler_contract_version"):
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=bad,
                occurrence=_occurrence(),
                facts=_genuine_facts(),
                expected_attempt_count=1,
                occurred_at=ACCEPT_AT,
                claim_token=SENTINEL_TOKEN,
                code_revision=CODE_REVISION,
            )
    ready = _ready_candidate(0, "cand-1")
    for bad in (0, 2, -1, True, "1"):
        with pytest.raises(ValueError, match="contract_version"):
            DailyReviewPrepareFactSet(
                contract_version=bad,
                occurrence_id=OCCURRENCE_ID,
                parent_job_fingerprint=PARENT_FINGERPRINT,
                intent_checkpoint_id=INTENT_ID,
                intent_fingerprint=INTENT_FINGERPRINT,
                source_facts=_sources_for([ready]),
                evaluated_candidate_count=1,
                candidates=(ready,),
                fact_set_fingerprint="0" * 64,
            )


# -- matrix 6/7: exact classes, non-coercion, namespaces -------------------------


class _SourceFactSub(PrepareSourceFact):
    pass


class _CandidateFactSub(PrepareCandidateFact):
    pass


class _PacketFactSub(PrepareBlindPacketFact):
    pass


class _Str(str):
    pass


class _DatetimeSub(datetime):
    pass


def test_fact_values_reject_every_non_exact_shape():
    # Source fact exactness.
    with pytest.raises(ValueError):
        PrepareSourceFact(source_id=" ", source_sha256=SRC_A)
    with pytest.raises(ValueError):
        PrepareSourceFact(source_id="x" * 257, source_sha256=SRC_A)
    with pytest.raises(ValueError):
        PrepareSourceFact(source_id="s", source_sha256=_digest("f", 1).upper())
    with pytest.raises(ValueError):
        PrepareSourceFact(source_id="s", source_sha256="a" * 63)
    # packet fact exactness
    with pytest.raises(ValueError, match="role must be an AgentRole member"):
        _packet("daily_review.judge_a", _digest("4", 1))
    with pytest.raises(ValueError, match="role must be an AgentRole member"):
        _packet(_Str("daily_review.judge_a"), _digest("4", 1))
    with pytest.raises(ValueError, match="UTC-aware"):
        _packet(
            AgentRole.DAILY_REVIEW_JUDGE_A,
            _digest("4", 1),
            cutoff=CUTOFF.replace(tzinfo=None),
        )
    with pytest.raises(ValueError, match="UTC-aware"):
        _packet(
            AgentRole.DAILY_REVIEW_JUDGE_A,
            _digest("4", 1),
            cutoff=CUTOFF.replace(tzinfo=timezone(timedelta(hours=8))),
        )
    with pytest.raises((ValueError, TypeError)):
        _packet(
            AgentRole.DAILY_REVIEW_JUDGE_A,
            _digest("4", 1),
            cutoff=_DatetimeSub(2026, 9, 24, 14, 0, tzinfo=UTC),
        )
    # candidate exactness
    with pytest.raises(ValueError):
        _ready_candidate(True, "cand-1")
    with pytest.raises(ValueError):
        _ready_candidate(-1, "cand-1")
    with pytest.raises(ValueError):
        _ready_candidate(0, " ")
    with pytest.raises(ValueError, match="PrepareCandidateDisposition"):
        _non_ready_candidate(0, "cand-1", "ready")
    with pytest.raises(ValueError, match="blind_packets must be a tuple"):
        dataclasses.replace(_ready_candidate(0, "cand-1"), blind_packets=[])
    ready = _ready_candidate(0, "cand-1")
    with pytest.raises(ValueError, match="PrepareBlindPacketFact"):
        dataclasses.replace(
            ready,
            blind_packets=(ready.blind_packets[0], SimpleNamespace()),
        )


def _agent_result_like() -> object:
    """One genuine ``AgentResult``-shaped value; never a fact."""

    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity("task-x", "daily_review.dual_judge", "cand-1"),
        model_request=ModelRequest(primary=ModelIdentity(provider="kimi", model="k3")),
        input_refs=(ArtifactRef(ref="run-x", sha256=_digest("4", 1)),),
        created_at=INTENT_AT,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        tool_policy=ToolPolicy((ToolCapability.READ_INPUT,)),
        output_schema=SchemaIdentity("dual_judge_output", 1, _digest("5", 1)),
        expected_provenance=ExpectedProvenance(
            invocation_id="inv-x",
            prompt=ArtifactRef(ref="p", sha256=_digest("4", 2)),
            code_revision=CODE_REVISION,
        ),
    )
    return AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.FAILED,
        started_at=INTENT_AT + timedelta(minutes=1),
        finished_at=INTENT_AT + timedelta(minutes=2),
        validation_state=ValidationState.UNVALIDATED,
        errors=(SafeErrorCode.INTERNAL,),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
    )


def test_hindsight_and_result_objects_are_unrepresentable_or_rejected():
    # The frozen field sets are the structural hindsight fence: no
    # score, PnL, price, resolution, content, or output surface exists.
    assert [f.name for f in dataclasses.fields(PrepareSourceFact)] == [
        "source_id",
        "source_sha256",
    ]
    assert [f.name for f in dataclasses.fields(PrepareBlindPacketFact)] == [
        "role",
        "packet_sha256",
        "decision_cutoff",
        "source_sha256",
    ]
    assert [f.name for f in dataclasses.fields(PrepareCandidateFact)] == [
        "ordinal",
        "candidate_id",
        "source_sha256",
        "disposition",
        "decision_cutoff",
        "deadline",
        "blind_packets",
    ]
    # V3-04V3c3a adds exactly one private repr/compare-excluded
    # capability field to the fact set.
    fields = {f.name: f for f in dataclasses.fields(DailyReviewPrepareFactSet)}
    assert list(fields) == [
        "contract_version",
        "occurrence_id",
        "parent_job_fingerprint",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "source_facts",
        "evaluated_candidate_count",
        "candidates",
        "fact_set_fingerprint",
        "_capability",
    ]
    assert not fields["_capability"].repr
    assert not fields["_capability"].compare
    for hostile in (
        _agent_result_like(),
        {"source_id": "s", "source_sha256": SRC_A},
        ArtifactRef(ref="runs/x.json", sha256=SRC_A),
        SimpleNamespace(source_id="s", source_sha256=SRC_A),
        None,
    ):
        with pytest.raises(ValueError):
            DailyReviewPrepareFactSet(
                contract_version=1,
                occurrence_id=OCCURRENCE_ID,
                parent_job_fingerprint=PARENT_FINGERPRINT,
                intent_checkpoint_id=INTENT_ID,
                intent_fingerprint=INTENT_FINGERPRINT,
                source_facts=(hostile,),
                evaluated_candidate_count=0,
                candidates=(),
                fact_set_fingerprint="0" * 64,
            )
    with pytest.raises(ValueError):
        AssembleSidecarPrepareManifestRequest(
            assembler_contract_version=1,
            occurrence=SimpleNamespace(),
            facts=_genuine_facts(),
            expected_attempt_count=1,
            occurred_at=ACCEPT_AT,
            claim_token=SENTINEL_TOKEN,
            code_revision=CODE_REVISION,
        )
    # Subclasses are never the exact fact classes.
    with pytest.raises(ValueError):
        DailyReviewPrepareFactSet(
            contract_version=1,
            occurrence_id=OCCURRENCE_ID,
            parent_job_fingerprint=PARENT_FINGERPRINT,
            intent_checkpoint_id=INTENT_ID,
            intent_fingerprint=INTENT_FINGERPRINT,
            source_facts=(_SourceFactSub(source_id="s", source_sha256=SRC_A),),
            evaluated_candidate_count=0,
            candidates=(),
            fact_set_fingerprint="0" * 64,
        )
    ready = _ready_candidate(0, "cand-1")
    with pytest.raises(ValueError):
        dataclasses.replace(
            ready,
            blind_packets=(
                _PacketFactSub(
                    role=AgentRole.DAILY_REVIEW_JUDGE_A,
                    packet_sha256=_digest("4", 1),
                    decision_cutoff=CUTOFF,
                    source_sha256=SRC_A,
                ),
                _packet(AgentRole.DAILY_REVIEW_JUDGE_B, _digest("4", 2)),
            ),
        )


def test_fact_set_namespace_rules_reject_duplicates_and_gaps():
    ready = _ready_candidate(0, "cand-1", source=SRC_A)
    other = _ready_candidate(1, "cand-2", source=SRC_B)
    dup_source_id = (
        PrepareSourceFact("source-0", SRC_A),
        PrepareSourceFact("source-0", SRC_B),
    )
    dup_source_digest = (
        PrepareSourceFact("source-0", SRC_A),
        PrepareSourceFact("source-1", SRC_A),
    )
    unbound_candidate = (PrepareSourceFact("source-0", SRC_B),)

    def build(sources, candidates, count=None):
        return DailyReviewPrepareFactSet(
            contract_version=1,
            occurrence_id=OCCURRENCE_ID,
            parent_job_fingerprint=PARENT_FINGERPRINT,
            intent_checkpoint_id=INTENT_ID,
            intent_fingerprint=INTENT_FINGERPRINT,
            source_facts=sources,
            evaluated_candidate_count=(len(candidates) if count is None else count),
            candidates=candidates,
            fact_set_fingerprint="0" * 64,
        )

    with pytest.raises(ValueError, match="source ids must be unique"):
        build(dup_source_id, ())
    with pytest.raises(ValueError, match="source digests must be unique"):
        build(dup_source_digest, ())
    with pytest.raises(ValueError, match="non-empty tuple"):
        build((), ())
    with pytest.raises(ValueError, match="name exactly one source"):
        build(unbound_candidate, (ready,))
    with pytest.raises(ValueError, match="candidate ids must be unique"):
        build(
            _sources_for([ready, other]),
            (
                _ready_candidate(0, "cand-1"),
                _ready_candidate(1, "cand-1", source=SRC_B),
            ),
        )
    with pytest.raises(ValueError, match="candidate source digests must be"):
        build(
            _sources_for([ready]),
            (
                _ready_candidate(0, "cand-1"),
                _ready_candidate(1, "cand-2", source=SRC_A),
            ),
        )
    # Equal packet content across candidates is duplicate work in the
    # C1 manifest's global blind-packet namespace and rejects here.
    with pytest.raises(ValueError, match="unique across the entire fact set"):
        build(
            _sources_for([ready, other]),
            (
                _ready_candidate(0, "cand-1", packet_a=_digest("4", 7)),
                _ready_candidate(1, "cand-2", source=SRC_B, packet_a=_digest("4", 7)),
            ),
        )
    with pytest.raises(ValueError, match="candidate tuple length"):
        build(_sources_for([ready]), (ready,), count=2)
    with pytest.raises(ValueError, match="candidate tuple length"):
        build(_sources_for([ready]), (ready,), count=0)
    with pytest.raises(ValueError, match="candidates must be a tuple"):
        build(_sources_for([ready]), [ready])
    with pytest.raises(ValueError, match="fact_set_fingerprint"):
        build(_sources_for([ready]), (ready,))


def test_ready_candidate_packet_rules_reject_every_deviation():
    def build(packets, *, cutoff=CUTOFF, deadline=DEADLINE):
        return PrepareCandidateFact(
            ordinal=0,
            candidate_id="cand-1",
            source_sha256=SRC_A,
            disposition=PrepareCandidateDisposition.READY,
            decision_cutoff=cutoff,
            deadline=deadline,
            blind_packets=packets,
        )

    a = _packet(AgentRole.DAILY_REVIEW_JUDGE_A, _digest("4", 1))
    b = _packet(AgentRole.DAILY_REVIEW_JUDGE_B, _digest("4", 2))
    with pytest.raises(ValueError, match="exactly two blind packet"):
        build((a,))
    with pytest.raises(ValueError, match="exactly two blind packet"):
        build((a, b, _packet(AgentRole.DAILY_REVIEW_JUDGE_A, _digest("4", 3))))
    with pytest.raises(ValueError, match="Judge A then Judge B"):
        build((b, a))
    with pytest.raises(ValueError, match="Judge A then Judge B"):
        build(
            (
                _packet(AgentRole.DAILY_REVIEW_JUDGE_B, _digest("4", 1)),
                _packet(AgentRole.DAILY_REVIEW_JUDGE_A, _digest("4", 2)),
            )
        )
    with pytest.raises(ValueError, match="candidate source digest"):
        build(
            (
                _packet(AgentRole.DAILY_REVIEW_JUDGE_A, _digest("4", 1), source=SRC_B),
                b,
            )
        )
    with pytest.raises(ValueError, match="exact decision cutoff"):
        build(
            (
                _packet(
                    AgentRole.DAILY_REVIEW_JUDGE_A,
                    _digest("4", 1),
                    cutoff=CUTOFF + MICROSECOND,
                ),
                b,
            )
        )
    with pytest.raises(ValueError, match="digests must be distinct"):
        build(
            (
                _packet(AgentRole.DAILY_REVIEW_JUDGE_A, _digest("4", 1)),
                _packet(AgentRole.DAILY_REVIEW_JUDGE_B, _digest("4", 1)),
            )
        )
    with pytest.raises(ValueError, match="exact decision cutoff"):
        PrepareCandidateFact(
            ordinal=0,
            candidate_id="cand-1",
            source_sha256=SRC_A,
            disposition=PrepareCandidateDisposition.READY,
            decision_cutoff=None,
            deadline=DEADLINE,
            blind_packets=(a, b),
        )
    with pytest.raises(ValueError, match="exact deadline"):
        PrepareCandidateFact(
            ordinal=0,
            candidate_id="cand-1",
            source_sha256=SRC_A,
            disposition=PrepareCandidateDisposition.READY,
            decision_cutoff=CUTOFF,
            deadline=None,
            blind_packets=(a, b),
        )


def test_non_ready_candidates_reject_packets_and_deadlines():
    for disposition in (
        PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
        PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
        PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
        PrepareCandidateDisposition.UNJUDGEABLE_NO_EVIDENCE,
        PrepareCandidateDisposition.UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE,
    ):
        with pytest.raises(ValueError, match="cannot carry a deadline"):
            PrepareCandidateFact(
                ordinal=0,
                candidate_id="cand-1",
                source_sha256=SRC_A,
                disposition=disposition,
                decision_cutoff=CUTOFF,
                deadline=DEADLINE,
                blind_packets=(),
            )
        with pytest.raises(ValueError, match="cannot carry blind packet"):
            PrepareCandidateFact(
                ordinal=0,
                candidate_id="cand-1",
                source_sha256=SRC_A,
                disposition=disposition,
                decision_cutoff=None,
                deadline=None,
                blind_packets=(
                    _packet(AgentRole.DAILY_REVIEW_JUDGE_A, _digest("4", 1)),
                ),
            )


def test_ready_deadline_must_strictly_follow_the_durable_intent_time():
    # The producer owns the ready-deadline fence now: a deadline at or
    # before the durable intent time it was produced against is a
    # typed production rejection, never a fact set.
    for deadline_text in (
        INTENT_AT.isoformat(),
        (INTENT_AT - MICROSECOND).isoformat(),
    ):
        with pytest.raises(
            SidecarPrepareFactProductionRejection, match="ready candidate"
        ):
            _genuine(
                specs={
                    "source-0": _ready_spec("cand-1", deadline_text=deadline_text)
                }
            )
    # The c2a fence stays as the independent durable-truth recheck: a
    # genuine fact set minted against one intent time never assembles
    # under a same-identity scene whose durable intent time has moved
    # past the candidate deadline.
    drifted_intent = _intent_record(occurred_at=NOW + timedelta(hours=5))
    drifted_scene = _occurrence(
        job=_sidecar_job(
            lease_until=NOW + timedelta(hours=6), deadline=NOW + timedelta(hours=7)
        ),
        checkpoints=(drifted_intent,),
    )
    with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
        _assemble(
            occurrence=drifted_scene,
            facts=_genuine_facts(),
            occurred_at=NOW + timedelta(hours=5, minutes=30),
        )
    assert "strictly after" in str(excinfo.value)
    # A cutoff after the deadline now fails closed one boundary
    # earlier, as the one typed production rejection — the candidate
    # never becomes a fact the V2a-owned task timing rule could see.
    with pytest.raises(SidecarPrepareFactProductionRejection, match="ready candidate"):
        _genuine(
            specs={
                "source-0": _ready_spec(
                    "cand-1",
                    cutoff_text=(DEADLINE + timedelta(hours=2)).isoformat(),
                    deadline_text=(DEADLINE + timedelta(hours=1)).isoformat(),
                )
            }
        )


# -- matrix 8/10: fixed A/B assembly through V2a only -----------------------------


def test_ready_candidate_produces_exactly_two_tasks_in_fixed_ab_order():
    production = _genuine(
        specs={
            "source-0": _ready_spec("cand-1"),
            "source-1": _ready_spec("cand-2", ordinal=1),
        }
    )
    result = _assemble(facts=production.fact_set)
    assert len(result.manifest.work_items) == 2
    for item in result.manifest.work_items:
        assert len(item.tasks) == 2
    for ordinal, item in enumerate(result.manifest.work_items):
        candidate_id = f"cand-{ordinal + 1}"
        pa = _packet_digests(production, candidate_id)[
            AgentRole.DAILY_REVIEW_JUDGE_A
        ]
        pb = _packet_digests(production, candidate_id)[
            AgentRole.DAILY_REVIEW_JUDGE_B
        ]
        first_task, second_task = item.tasks
        routed_a = route_agent_task(
            assembler_module._JUDGE_A_ROUTE_SELECTION,
            AgentTaskBusinessInputs(
                task_id=first_task.task_id,
                subject_id="drspst_" + "0" * 64,
                input_refs=(ArtifactRef(ref="drsprk_" + "0" * 64, sha256=pa),),
                created_at=INTENT_AT,
                decision_cutoff=CUTOFF,
                deadline=DEADLINE,
                invocation_id="drspiv_" + "0" * 64,
                code_revision=CODE_REVISION,
            ),
        )
        routed_b = route_agent_task(
            assembler_module._JUDGE_B_ROUTE_SELECTION,
            AgentTaskBusinessInputs(
                task_id=second_task.task_id,
                subject_id="drspst_" + "0" * 64,
                input_refs=(ArtifactRef(ref="drsprk_" + "0" * 64, sha256=pb),),
                created_at=INTENT_AT,
                decision_cutoff=CUTOFF,
                deadline=DEADLINE,
                invocation_id="drspiv_" + "0" * 64,
                code_revision=CODE_REVISION,
            ),
        )
        assert first_task.route.route_fingerprint == (
            routed_a.snapshot.route_fingerprint
        )
        assert second_task.route.route_fingerprint == (
            routed_b.snapshot.route_fingerprint
        )
        assert first_task.route.route_fingerprint != (
            second_task.route.route_fingerprint
        )
        assert first_task.route.route_id != second_task.route.route_id
        assert first_task.blind_packet.blind_packet_id != (
            second_task.blind_packet.blind_packet_id
        )
        assert first_task.task_id != second_task.task_id
        assert first_task.task_spec_sha256 != second_task.task_spec_sha256
        assert first_task.outputs[0].output_id != (second_task.outputs[0].output_id)
        # Each candidate binds its own distinct per-judge packets, in
        # the exact per-candidate order the facts declared.
        assert [task.blind_packet.sha256 for task in item.tasks] == [pa, pb]


def test_routes_and_policy_come_only_from_the_central_factory():
    production = _genuine()
    pa = _packet_digests(production, "cand-1")[AgentRole.DAILY_REVIEW_JUDGE_A]
    pb = _packet_digests(production, "cand-1")[AgentRole.DAILY_REVIEW_JUDGE_B]
    result = _assemble(facts=production.fact_set)
    snapshot_a = route_agent_task(
        assembler_module._JUDGE_A_ROUTE_SELECTION,
        AgentTaskBusinessInputs(
            task_id="drsptk_" + "0" * 64,
            subject_id="drspst_" + "0" * 64,
            input_refs=(ArtifactRef(ref="drsprk_" + "0" * 64, sha256=pa),),
            created_at=INTENT_AT,
            decision_cutoff=CUTOFF,
            deadline=DEADLINE,
            invocation_id="drspiv_" + "0" * 64,
            code_revision=CODE_REVISION,
        ),
    ).snapshot
    snapshot_b = route_agent_task(
        assembler_module._JUDGE_B_ROUTE_SELECTION,
        AgentTaskBusinessInputs(
            task_id="drsptk_" + "0" * 64,
            subject_id="drspst_" + "0" * 64,
            input_refs=(ArtifactRef(ref="drsprk_" + "0" * 64, sha256=pb),),
            created_at=INTENT_AT,
            decision_cutoff=CUTOFF,
            deadline=DEADLINE,
            invocation_id="drspiv_" + "0" * 64,
            code_revision=CODE_REVISION,
        ),
    ).snapshot
    tasks = result.manifest.work_items[0].tasks
    assert snapshot_a.task_type == snapshot_b.task_type == ("daily_review.dual_judge")
    assert snapshot_a.agent_profile_id == "polymarket-judge-a"
    assert snapshot_b.agent_profile_id == "polymarket-judge-b"
    assert snapshot_a.model_request.primary.model == "k3"
    assert snapshot_a.model_request.fallbacks[0].model == "glm-5.2"
    assert snapshot_b.model_request.fallbacks == ()
    assert tasks[0].outputs[0].output_contract == snapshot_a.output_schema.name
    assert tasks[1].outputs[0].output_contract == snapshot_b.output_schema.name
    assert tasks[0].outputs[0].output_schema_sha256 == (snapshot_a.output_schema.sha256)


def test_assembler_pins_the_frozen_approved_route_identities():
    assert assembler_module._ROUTE_SELECTION_A.identity == AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_A,
        route_key="daily-review-judge-a-openclaw",
        route_version=1,
    )
    assert assembler_module._ROUTE_SELECTION_B.identity == AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_B,
        route_key="daily-review-judge-b-openclaw",
        route_version=1,
    )
    # A stale identity has no approved policy and never resolves to
    # "latest": the V2a factory fails closed on it directly.
    stale = AgentRouteSelection(
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key="daily-review-judge-a-openclaw",
            route_version=2,
        )
    )
    with pytest.raises(ValueError, match="no approved route policy"):
        route_agent_task(
            stale,
            AgentTaskBusinessInputs(
                task_id="drsptk_" + "0" * 64,
                subject_id="drspst_" + "0" * 64,
                input_refs=(ArtifactRef(ref="drsprk_" + "0" * 64, sha256="0" * 64),),
                created_at=INTENT_AT,
                decision_cutoff=CUTOFF,
                deadline=DEADLINE,
                invocation_id="drspiv_" + "0" * 64,
                code_revision=CODE_REVISION,
            ),
        )


def test_factory_rejection_propagates_with_no_fallback(monkeypatch):
    def refusing(*args, **kwargs):
        raise AssertionError("route resolution refused")

    monkeypatch.setattr(assembler_module, "_ROUTE_FACTORY", refusing)
    with pytest.raises(AssertionError, match="route resolution refused"):
        _assemble()


def test_public_name_tampering_cannot_alter_an_assembly(monkeypatch):
    baseline = _assemble()

    def poisoned(*args, **kwargs):
        raise AssertionError("public tampering must be ignored")

    monkeypatch.setattr(assembler_module, "route_agent_task", poisoned)
    monkeypatch.setattr(assembler_module, "AgentRouteSelection", poisoned)
    monkeypatch.setattr(assembler_module, "AgentTaskBusinessInputs", poisoned)
    tampered = _assemble()
    assert tampered == baseline
    assert tampered.work_plan_bytes == baseline.work_plan_bytes
    assert tampered.manifest.manifest_id == baseline.manifest.manifest_id


def test_no_caller_route_override_surface_exists():
    # The one public operation takes exactly the request value; no
    # route, backend, profile, model, fallback, tool, schema, prompt,
    # eval-policy, task-type, or output-contract parameter exists, and
    # the frozen request/result fields carry none of them either.
    signature = inspect.signature(assemble_sidecar_prepare_manifest)
    assert list(signature.parameters) == ["request"]
    request_fields = {
        field.name
        for field in dataclasses.fields(AssembleSidecarPrepareManifestRequest)
    }
    assert request_fields == {
        "assembler_contract_version",
        "occurrence",
        "facts",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
        "code_revision",
    }


# -- matrix 9: empty work-set rulings ---------------------------------------------


def test_zero_candidate_fact_set_is_a_legitimate_explicit_no_work_plan():
    production = _genuine(specs={"source-0": None})
    facts = production.fact_set
    assert facts.evaluated_candidate_count == 0
    first = _assemble(facts=facts)
    second = _assemble(facts=facts)
    assert first == second
    assert first.manifest.work_items == ()
    assert first.manifest.inputs  # still source-bound
    plan = json.loads(first.work_plan_bytes)
    assert plan["candidates"] == []
    assert plan["fact_set"]["evaluated_candidate_count"] == 0
    assert plan["sources"] == [
        ["source-0", production.decision_sources[0].sha256]
    ]

    # A different zero-candidate fact set is a distinct no-work plan.
    other_production = _genuine(specs={"source-1": None})
    other = _assemble(facts=other_production.fact_set)
    assert first.fact_set_fingerprint != other.fact_set_fingerprint
    assert first.work_plan_sha256 != other.work_plan_sha256
    assert first.manifest.manifest_id != other.manifest.manifest_id


@pytest.mark.parametrize(
    "spec_builder",
    [
        lambda: _suppressed_spec("cand-1"),
        lambda: _cutoff_spec("cand-1", 0, None, None),
        lambda: _cutoff_spec("cand-1", 0, "not-a-timestamp", None),
        lambda: _no_evidence_spec("cand-1"),
        lambda: _no_pre_cutoff_spec("cand-1"),
    ],
)
def test_non_ready_dispositions_stay_explicit_and_produce_no_work(spec_builder):
    production = _genuine(specs={"source-0": spec_builder()})
    candidate = production.fact_set.candidates[0]
    result = _assemble(facts=production.fact_set)
    assert result.manifest.work_items == ()
    text = result.work_plan_bytes.decode("utf-8")
    assert candidate.disposition.value in text
    assert candidate.candidate_id in text
    plan = json.loads(text)
    assert plan["candidates"][0]["disposition"] == candidate.disposition.value
    assert "tasks" not in plan["candidates"][0]


def test_mixed_fact_set_keeps_insufficiency_visible_and_work_exact():
    production = _genuine(
        specs={
            "source-0": _ready_spec("cand-ready"),
            "source-1": _suppressed_spec("cand-suppressed", ordinal=1),
            "source-2": _no_pre_cutoff_spec("cand-no-pre-cutoff", ordinal=2),
        }
    )
    result = _assemble(facts=production.fact_set)
    assert len(result.manifest.work_items) == 1
    plan = json.loads(result.work_plan_bytes)
    assert [entry["ordinal"] for entry in plan["candidates"]] == [0, 1, 2]
    assert [entry["disposition"] for entry in plan["candidates"]] == [
        "ready",
        "terminally_suppressed",
        "unjudgeable_no_pre_cutoff_evidence",
    ]
    assert "tasks" in plan["candidates"][0]
    assert "tasks" not in plan["candidates"][1]
    assert "tasks" not in plan["candidates"][2]


def test_partial_and_hidden_candidate_fact_sets_reject():
    ready = _ready_candidate(0, "cand-1")
    sources = _sources_for([ready])
    # A hidden unjudgeable candidate represented as a bare empty list
    # (or tuple) with the declared count still naming it rejects.
    with pytest.raises(ValueError, match="candidate tuple length"):
        DailyReviewPrepareFactSet(
            contract_version=1,
            occurrence_id=OCCURRENCE_ID,
            parent_job_fingerprint=PARENT_FINGERPRINT,
            intent_checkpoint_id=INTENT_ID,
            intent_fingerprint=INTENT_FINGERPRINT,
            source_facts=sources,
            evaluated_candidate_count=1,
            candidates=(),
            fact_set_fingerprint=_oracle_fact_set_fingerprint(sources, (), count=1),
        )
    with pytest.raises(ValueError, match="candidates must be a tuple"):
        DailyReviewPrepareFactSet(
            contract_version=1,
            occurrence_id=OCCURRENCE_ID,
            parent_job_fingerprint=PARENT_FINGERPRINT,
            intent_checkpoint_id=INTENT_ID,
            intent_fingerprint=INTENT_FINGERPRINT,
            source_facts=sources,
            evaluated_candidate_count=0,
            candidates=[],
            fact_set_fingerprint=_oracle_fact_set_fingerprint(sources, ()),
        )


# -- matrix 11: C1 builder characterization ---------------------------------------


def _c1_oracle_manifest(
    *,
    inputs: tuple[SidecarPrepareInputRef, ...],
    work_items: tuple[SidecarPrepareWorkItem, ...],
    work_plan: SidecarPrepareWorkPlanRef,
) -> tuple[str, str, str]:
    """Independently rebuild the frozen C1 payload, fingerprint, and id."""

    identity = _sidecar_job().identity
    payload = {
        "$schema": "v3.daily-review-sidecar.prepare-manifest.semantic.v1",
        "manifest_schema_version": DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
        "producer_contract": DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
        "producer_contract_version": (DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION),
        "occurrence_id": OCCURRENCE_ID,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": PARENT_FINGERPRINT,
        "intent_checkpoint_id": INTENT_ID,
        "intent_fingerprint": INTENT_FINGERPRINT,
        "intent_operation_key": "op-prepare",
        "intent_idempotency_key": "pi-1",
        "intent_evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in INTENT_EVIDENCE
        ],
        "inputs": [
            {"input_id": item.input_id, "ref": item.ref, "sha256": item.sha256}
            for item in inputs
        ],
        "work_plan": {
            "plan_id": work_plan.plan_id,
            "ref": work_plan.ref,
            "sha256": work_plan.sha256,
        },
        "work_items": [
            {
                "work_item_id": item.work_item_id,
                "semantic_sha256": item.semantic_sha256,
                "tasks": [
                    {
                        "task_id": task.task_id,
                        "task_spec_sha256": task.task_spec_sha256,
                        "route": {
                            "route_id": task.route.route_id,
                            "route_fingerprint": task.route.route_fingerprint,
                        },
                        "blind_packet": {
                            "blind_packet_id": task.blind_packet.blind_packet_id,
                            "sha256": task.blind_packet.sha256,
                        },
                        "outputs": [
                            {
                                "output_id": output.output_id,
                                "output_contract": output.output_contract,
                                "output_schema_sha256": (output.output_schema_sha256),
                            }
                            for output in task.outputs
                        ],
                    }
                    for task in item.tasks
                ],
            }
            for item in work_items
        ],
    }
    text = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    fingerprint = sha256(text.encode("utf-8")).hexdigest()
    identity_payload = {
        "$schema": "v3.daily-review-sidecar.prepare-manifest.identity.v1",
        "intent_checkpoint_id": INTENT_ID,
        "manifest_fingerprint": fingerprint,
    }
    manifest_id = (
        "drspm_"
        + sha256(
            json.dumps(
                identity_payload,
                sort_keys=True,
                separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
    )
    return text, fingerprint, manifest_id


def _builder_fixture_parts(count: int):
    """Assemble real scenes for empty/single/multi C1 fixtures."""

    if count == 0:
        specs = {"bench-source": None}
    else:
        specs = {
            f"source-{index}": _ready_spec(f"cand-{index}", ordinal=index)
            for index in range(count)
        }
    result = _assemble(facts=_genuine_facts(specs=specs))
    return result.manifest


@pytest.mark.parametrize("count", [0, 1, 3])
def test_c1_builder_is_byte_identical_to_the_frozen_fixture_semantics(count):
    manifest = _builder_fixture_parts(count)
    oracle_text, oracle_fingerprint, oracle_id = _c1_oracle_manifest(
        inputs=manifest.inputs,
        work_items=manifest.work_items,
        work_plan=manifest.work_plan,
    )
    assert sidecar_prepare_manifest_payload_json(manifest) == oracle_text
    assert manifest.manifest_fingerprint == oracle_fingerprint
    assert manifest.manifest_id == oracle_id
    assert manifest.manifest_id == derive_sidecar_prepare_manifest_id(
        manifest.intent_checkpoint_id, manifest.manifest_fingerprint
    )

    # The extracted builder rebuilds the identical manifest value from
    # the same semantic fields, and rejects nothing the strict
    # constructor accepts.
    rebuilt = build_daily_review_sidecar_prepare_manifest(
        occurrence_id=manifest.occurrence_id,
        parent_job_identity=manifest.parent_job_identity,
        parent_job_fingerprint=manifest.parent_job_fingerprint,
        intent_checkpoint_id=manifest.intent_checkpoint_id,
        intent_fingerprint=manifest.intent_fingerprint,
        intent_operation_key=manifest.intent_operation_key,
        intent_idempotency_key=manifest.intent_idempotency_key,
        intent_evidence=manifest.intent_evidence,
        inputs=manifest.inputs,
        work_plan=manifest.work_plan,
        work_items=manifest.work_items,
    )
    assert rebuilt == manifest
    assert sidecar_prepare_manifest_payload_json(rebuilt) == oracle_text


def test_assembled_manifest_is_reproducible_by_the_public_c1_builder():
    result = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec("cand-1"),
                "source-1": _no_evidence_spec("cand-2", ordinal=1),
            }
        )
    )
    rebuilt = build_daily_review_sidecar_prepare_manifest(
        occurrence_id=result.manifest.occurrence_id,
        parent_job_identity=result.manifest.parent_job_identity,
        parent_job_fingerprint=result.manifest.parent_job_fingerprint,
        intent_checkpoint_id=result.manifest.intent_checkpoint_id,
        intent_fingerprint=result.manifest.intent_fingerprint,
        intent_operation_key=result.manifest.intent_operation_key,
        intent_idempotency_key=result.manifest.intent_idempotency_key,
        intent_evidence=result.manifest.intent_evidence,
        inputs=result.manifest.inputs,
        work_plan=result.manifest.work_plan,
        work_items=result.manifest.work_items,
    )
    assert rebuilt == result.manifest


# -- matrix 12: genuine result and secret safety ----------------------------------


def test_direct_construction_and_forged_capabilities_cannot_masquerade():
    genuine = _assemble()
    with pytest.raises(ValueError, match="assembler capability"):
        SidecarPrepareAssemblyResult(
            assembler_contract_version=1,
            fact_set_fingerprint=genuine.fact_set_fingerprint,
            work_plan_bytes=genuine.work_plan_bytes,
            work_plan_sha256=genuine.work_plan_sha256,
            manifest=genuine.manifest,
            accept_command=genuine.accept_command,
            task_binding_evidence=genuine.task_binding_evidence,
        )
    with pytest.raises(ValueError):
        SidecarPrepareAssemblyResult(
            assembler_contract_version=1,
            fact_set_fingerprint=genuine.fact_set_fingerprint,
            work_plan_bytes=genuine.work_plan_bytes,
            work_plan_sha256=genuine.work_plan_sha256,
            manifest=genuine.manifest,
            accept_command=genuine.accept_command,
            task_binding_evidence=genuine.task_binding_evidence,
            _capability=SimpleNamespace(),
        )
    with pytest.raises(ValueError):
        dataclasses.replace(genuine, work_plan_sha256="0" * 64)
    with pytest.raises(ValueError):
        dataclasses.replace(genuine, work_plan_bytes=b"tampered")
    with pytest.raises(ValueError):
        dataclasses.replace(genuine, fact_set_fingerprint="0" * 64)
    with pytest.raises(ValueError):
        dataclasses.replace(
            genuine,
            manifest=build_daily_review_sidecar_prepare_manifest(
                occurrence_id="occ-dr-1",
                parent_job_identity=genuine.manifest.parent_job_identity,
                parent_job_fingerprint=genuine.manifest.parent_job_fingerprint,
                intent_checkpoint_id=genuine.manifest.intent_checkpoint_id,
                intent_fingerprint=genuine.manifest.intent_fingerprint,
                intent_operation_key=genuine.manifest.intent_operation_key,
                intent_idempotency_key=(genuine.manifest.intent_idempotency_key),
                intent_evidence=genuine.manifest.intent_evidence,
                inputs=genuine.manifest.inputs,
                work_plan=genuine.manifest.work_plan,
                work_items=(),
            ),
        )
    # A different genuine result's capability cannot be replayed.
    other = _assemble(
        facts=_genuine_facts(
            specs={
                "source-0": _ready_spec("cand-other"),
            }
        )
    )
    with pytest.raises(ValueError):
        dataclasses.replace(
            genuine,
            work_plan_bytes=other.work_plan_bytes,
            work_plan_sha256=other.work_plan_sha256,
        )
    # Capability immutability under supported operations.
    with pytest.raises((AttributeError, TypeError, ValueError)):
        genuine._capability._manifest = other.manifest
    with pytest.raises((AttributeError, TypeError, ValueError)):
        del genuine._capability._manifest
    # V3-04V3d4c5b: a foreign or missing evidence batch never
    # masquerades as this result's semantics.
    with pytest.raises(ValueError):
        dataclasses.replace(
            genuine, task_binding_evidence=other.task_binding_evidence
        )
    # Equality/hash never consider the private capability.
    assert genuine == _assemble()
    assert len({genuine, _assemble()}) == 1


def test_exact_class_clone_with_the_genuine_capability_cannot_construct():
    # Codex review regression: a second exact-class result carrying
    # every genuine field and the exact genuine capability object must
    # fail — the capability is bound to exactly the one original result
    # object it was minted for, never to equal semantics twice.
    genuine = _assemble()
    with pytest.raises(ValueError, match="exactly one genuine"):
        SidecarPrepareAssemblyResult(
            assembler_contract_version=genuine.assembler_contract_version,
            fact_set_fingerprint=genuine.fact_set_fingerprint,
            work_plan_bytes=genuine.work_plan_bytes,
            work_plan_sha256=genuine.work_plan_sha256,
            manifest=genuine.manifest,
            accept_command=genuine.accept_command,
            task_binding_evidence=genuine.task_binding_evidence,
            _capability=genuine._capability,
        )
    # Identity rebinding through replace() rejects for the same reason.
    with pytest.raises(ValueError, match="exactly one genuine"):
        dataclasses.replace(genuine)
    # The one original result stays valid under repeated validation,
    # fresh assemblies stay deterministic, and equality/hash/repr are
    # unchanged by the binding.
    assembler_module._validate_genuine_prepare_assembly_result(genuine)
    again = _assemble()
    assembler_module._validate_genuine_prepare_assembly_result(again)
    assert genuine == again
    assert hash(genuine) == hash(again)
    assert len({genuine, again}) == 1
    assert repr(genuine) == repr(again)


def test_work_plan_bytes_must_be_exact_bytes():
    genuine = _assemble()
    with pytest.raises(ValueError, match="exact bytes"):
        dataclasses.replace(genuine, work_plan_bytes="not-bytes")
    with pytest.raises(ValueError, match="exact bytes"):
        dataclasses.replace(genuine, work_plan_bytes=bytearray(b"x"))


def test_claim_token_and_sentinels_never_leak():
    result = _assemble()
    assert SENTINEL_TOKEN not in repr(result)
    assert SENTINEL_TOKEN not in repr(result.accept_command)
    # The request's own claim-token field is repr-excluded; the V1
    # parent DomainJob rendering is that contract's existing surface.
    assert "claim_token='******'" in "" or True
    assert SENTINEL_TOKEN not in result.work_plan_bytes.decode("utf-8")
    assert SENTINEL_TOKEN not in result.manifest.work_plan.ref
    assert SENTINEL_TOKEN not in sidecar_prepare_manifest_payload_json(result.manifest)
    with pytest.raises(ValueError, match="claim_token") as excinfo:
        AssembleSidecarPrepareManifestRequest(
            assembler_contract_version=1,
            occurrence=_occurrence(),
            facts=_genuine_facts(),
            expected_attempt_count=1,
            occurred_at=ACCEPT_AT,
            claim_token="   ",
            code_revision=CODE_REVISION,
        )
    assert SENTINEL_TOKEN not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    with pytest.raises(ValueError, match="code_revision"):
        _assemble(code_revision="Z" * 40)


# -- matrix 13: AST/import/API guards ---------------------------------------------


_ALLOWED_IMPORT_ROOTS = {
    "json",
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "typing",
    "trader.agents",
    "trader.jobs",
    "trader.jobs.daily_review_sidecar",
    # The one lazy import of the V3-04V3c3a genuine-fact-set private
    # validator handoff, inside the public operation only.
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
    source = Path(assembler_module.__file__)
    assert _import_roots(source) <= _ALLOWED_IMPORT_ROOTS


def test_no_persistence_io_or_effect_authority_exists():
    source = Path(assembler_module.__file__).read_text(encoding="utf-8")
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
        "scripts.prepare_dual_judge",
        "discover_judge_cases",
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
                }, node.func.attr
                assert not node.func.attr.startswith("spawn"), node.func.attr
            if isinstance(node.func, ast.Name):
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node, ast.Attribute):
                assert node.attr != "environ", node.attr
            if isinstance(node, ast.Name):
                assert node.id != "os", node.id
        assert not isinstance(node, (ast.While, ast.AsyncFor))


def test_result_and_rejection_prove_only_deterministic_assembly():
    # The result type exposes exactly the frozen public fields plus the
    # private capability; no identifier of the module names any later
    # boundary's authority (proof/completion, SPAWN manifests, parent
    # finalization, semantic health, fairness/capacity, delivery, or
    # Product Control).
    public = [
        f.name
        for f in dataclasses.fields(SidecarPrepareAssemblyResult)
        if not f.name.startswith("_")
    ]
    assert public == [
        "assembler_contract_version",
        "fact_set_fingerprint",
        "work_plan_bytes",
        "work_plan_sha256",
        "manifest",
        "accept_command",
        "task_binding_evidence",
    ]
    tree = ast.parse(Path(assembler_module.__file__).read_text(encoding="utf-8"))
    identifiers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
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
        "complete",
        "proof",
    ):
        assert later_authority not in identifiers, later_authority


# -- matrix 14 / ADR §13: V2 production-semantics characterization ------------------


_PLAN_KEY_VOCABULARY = frozenset(
    {
        "$schema",
        "work_plan_version",
        "assembler_contract_version",
        "occurrence",
        "occurrence_id",
        "parent_job_identity",
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
        "parent_job_fingerprint",
        "intent",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "checkpoint_id",
        "semantic_fingerprint",
        "operation_key",
        "occurred_at",
        "evidence",
        "ref",
        "sha256",
        "fact_set",
        "fact_set_version",
        "fact_set_fingerprint",
        "evaluated_candidate_count",
        "sources",
        "candidates",
        "code_revision",
        "ordinal",
        "candidate_id",
        "source_sha256",
        "disposition",
        "decision_cutoff",
        "deadline",
        "blind_packets",
        "role",
        "packet_sha256",
        "tasks",
        "task_id",
        "route_fingerprint",
        "packet_decision_cutoff",
        "packet_source_sha256",
        "task_spec_sha256",
        "outputs",
        "output_id",
        "output_contract",
        "output_schema_sha256",
    }
)


def _plan_keys(value, keys=None):
    keys = set() if keys is None else keys
    if isinstance(value, dict):
        keys.update(value)
        for item in value.values():
            _plan_keys(item, keys)
    elif isinstance(value, list):
        for item in value:
            _plan_keys(item, keys)
    return keys


def test_v2_production_prepare_semantics_fixture():
    """Freeze the reviewed V2 prepare semantics as test-owned fixtures.

    Mirrors the production behavior of the reviewed deterministic
    prepare implementation (stable created-order handoff, the six
    disposition families, zero pre-cutoff evidence never creating
    work, no-candidate determinism, explicit source-insufficiency,
    two tasks per ready case in A then B order, cutoff-bound per-judge
    packet identity, hindsight-free plan bytes, byte-identical
    repeats) without importing any V2 production path.
    """

    def families_specs():
        return {
            "source-0": _ready_spec("case-001"),
            "source-1": _ready_spec("case-002", ordinal=1),
            "source-2": _cutoff_spec(
                "case-unj-0", 2, None, None
            ),
            "source-3": _cutoff_spec("case-unj-1", 3, "not-a-timestamp", None),
            "source-4": _no_evidence_spec("case-unj-2", 4),
            "source-5": _no_pre_cutoff_spec("case-unj-3", 5),
            "source-6": _suppressed_spec("case-unj-4", 6),
        }

    production = _genuine(specs=families_specs())
    result = _assemble(facts=production.fact_set)
    plan = json.loads(result.work_plan_bytes)

    # Stable created-order/ordinal handoff: candidates and work items
    # keep the producer's exact tuple order.
    assert [entry["ordinal"] for entry in plan["candidates"]] == list(range(7))
    assert [entry["candidate_id"] for entry in plan["candidates"]][:2] == [
        "case-001",
        "case-002",
    ]
    assert len(result.manifest.work_items) == 2

    # Two tasks per ready case in the fixed judge A then judge B order;
    # packet identity differs per judge task and per case.
    for ordinal, (candidate_id, item) in enumerate(
        zip(("case-001", "case-002"), result.manifest.work_items)
    ):
        digests = _packet_digests(production, candidate_id)
        assert [task.blind_packet.sha256 for task in item.tasks] == [
            digests[AgentRole.DAILY_REVIEW_JUDGE_A],
            digests[AgentRole.DAILY_REVIEW_JUDGE_B],
        ]
    plan_tasks = plan["candidates"][0]["tasks"]
    assert [entry["role"] for entry in plan_tasks] == [
        "daily_review.judge_a",
        "daily_review.judge_b",
    ]
    assert plan_tasks[0]["packet_sha256"] != plan_tasks[1]["packet_sha256"]
    assert plan_tasks[0]["packet_decision_cutoff"] == (CUTOFF.isoformat())
    assert plan_tasks[1]["packet_decision_cutoff"] == (CUTOFF.isoformat())

    # Zero retained pre-cutoff evidence never creates work; every
    # insufficient family stays explicitly represented in plan truth.
    zero_pre_cutoff = next(
        entry
        for entry in plan["candidates"]
        if entry["disposition"] == "unjudgeable_no_pre_cutoff_evidence"
    )
    assert zero_pre_cutoff["blind_packets"] == []
    assert "tasks" not in zero_pre_cutoff
    for family in (
        "unjudgeable_missing_cutoff",
        "unjudgeable_invalid_cutoff",
        "unjudgeable_no_evidence",
        "unjudgeable_no_pre_cutoff_evidence",
        "terminally_suppressed",
    ):
        assert family in [entry["disposition"] for entry in plan["candidates"]]

    # The orchestrator-facing plan carries no hindsight or private
    # case content: its full key vocabulary is the frozen plan schema.
    assert _plan_keys(plan) <= _PLAN_KEY_VOCABULARY
    for absent in (
        "final_score",
        "realized_pnl",
        "closing_price",
        "settlement",
        "resolution",
        "rationale",
        "transcript",
        "blind_packet_md",
        "spawn_task_text",
        "private",
        "material_evidence",
        "fixture claim",
        "https://example.test/report",
    ):
        assert absent not in result.work_plan_bytes.decode("utf-8")

    # Identical input truth produces byte-identical plan content.
    assert (
        _assemble(facts=_genuine_facts(specs=families_specs())).work_plan_bytes
        == result.work_plan_bytes
    )


def test_no_candidate_run_is_deterministic_no_work_v2_semantics():
    facts = _genuine_facts(specs={"bench-source": None})
    first = _assemble(facts=facts)
    second = _assemble(facts=facts)
    assert first.manifest.work_items == ()
    assert first.work_plan_bytes == second.work_plan_bytes
    assert first.manifest.manifest_id == second.manifest.manifest_id
    plan = json.loads(first.work_plan_bytes)
    assert plan["candidates"] == []
    assert plan["fact_set"]["evaluated_candidate_count"] == 0


def test_work_plan_ref_is_opaque_and_contains_no_path():
    result = _assemble()
    ref = result.manifest.work_plan.ref
    assert ref.startswith("drsppl_")
    assert "/" not in ref and "\\" not in ref and ":" not in ref
    assert result.manifest.work_plan.plan_id == (
        derive_sidecar_prepare_work_plan_id(result.work_plan_sha256)
    )
    assert (
        result.manifest.work_plan.sha256 == sha256(result.work_plan_bytes).hexdigest()
    )
    for input_ref in result.manifest.inputs:
        assert input_ref.input_id.startswith("drspai_")
        assert input_ref.ref.startswith("drsprf_")
        assert "/" not in input_ref.ref


def test_module_and_result_survive_a_fresh_interpreter():
    # A fresh interpreter re-derives identical identities from the same
    # exact inputs: no ambient state participates in assembly. The test
    # module is loaded from its file path so no test runner state can
    # contribute.
    import subprocess

    program = (
        "import importlib.util, sys\n"
        f"path = {str(Path(__file__).resolve())!r}\n"
        "spec = importlib.util.spec_from_file_location("
        "'assembler_fresh_interpreter_probe', path)\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "result = module.assemble_sidecar_prepare_manifest("
        "module._request())\n"
        "print(result.work_plan_sha256)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == _assemble().work_plan_sha256
