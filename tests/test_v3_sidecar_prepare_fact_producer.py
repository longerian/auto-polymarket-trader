"""Focused V3-04V3c3a validated PREPARE fact-producer tests.

Adversarial coverage for the frozen ADR
``docs/architecture/2026-10-02-v3-04v3c3a-validated-prepare-fact-producer-plan.md``
(section 12 matrix):

1. happy-path single/multi/zero-candidate production and the exact
   c3a-to-c2a assembly handoff;
2. byte-identical replay, fresh-interpreter determinism,
   inventory/capture order variance, and stable ordinal ordering;
3. captured-byte/digest tamper, invalid UTF-8/JSON, duplicate JSON
   keys, and same parsed JSON with changed bytes;
4. future, missing, malformed, date-only, naive, and non-UTC evidence
   timestamps;
5. cutoff equality retained and post-cutoff evidence excluded;
6. every explicit missing-evidence and cutoff disposition;
7. top-level and nested hindsight/settlement leakage rejection, plus
   proof that no forbidden key or hindsight value occurs in any
   derived bytes or c2a work-plan bytes;
8. cross-source, cross-candidate, cross-occurrence, cross-parent,
   cross-intent, and ordinal reuse/rebinding;
9. missing, extra, duplicate, digest-conflicting, and incomplete
   bounded source inventories;
10. malformed ids, fingerprints, ordinals, cutoffs, deadlines, and
    exact-class violations;
11. direct fact-set construction, duck types, subclasses,
    copied/wrong capability, ``replace``, exact-class clone, and
    reflective mutation failing before c2a routing;
12. fixed A/B packet order, distinct role-bound packet digests, and
    non-ready candidates producing no packets;
13. exception/repr/secret safety with suppressed chains; and
14. AST/import/API guards proving no persistence, filesystem,
    network, provider, V2 runtime, Agent invocation, scheduler,
    CLI/API/Web/UI, proof, completion, SPAWN/COLLECT/FINALIZE,
    #260/#229, strategy, risk, approval, execution, settlement, or
    trading authority.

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
    AssembleSidecarPrepareManifestRequest,
    DailyReviewPrepareFactSet,
    PrepareCandidateDisposition,
    PrepareCapturedSource,
    PrepareFactProductionResult,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareAssemblyRejection,
    SidecarPrepareFactProductionRejection,
    assemble_sidecar_prepare_manifest,
    produce_daily_review_prepare_facts,
)
from trader.application import sidecar_prepare_fact_producer as producer_module
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    DailyReviewSidecarOccurrence,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

NOW = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
STARTED_AT = NOW + timedelta(minutes=6)
INTENT_AT = NOW + timedelta(minutes=7)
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

CUTOFF_TEXT = CUTOFF.isoformat()
DEADLINE_TEXT = DEADLINE.isoformat()
PRE_CUTOFF_TEXT = (CUTOFF - timedelta(hours=1)).isoformat()
POST_CUTOFF_TEXT = (CUTOFF + timedelta(hours=1)).isoformat()

FORBIDDEN_KEYS = (
    "final_score",
    "realized_pnl",
    "closing_price",
    "result",
    "outcome",
    "actual_result",
    "settlement",
    "resolution",
    "winning_outcome",
    "realized_return",
)


# -- durable scene builders --------------------------------------------------------


def _sidecar_job(
    *,
    status: JobStatus = JobStatus.RUNNING,
    job_id: str = JOB_ID,
    occurrence_id: str = OCCURRENCE_ID,
) -> DomainJob:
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
        attempt_count=1,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash="a" * 64,
        created_at=NOW,
        lease_owner="worker-a" if status is JobStatus.RUNNING else None,
        claim_token=SENTINEL_CLAIM if status is JobStatus.RUNNING else None,
        lease_until=LEASE_UNTIL if status is JobStatus.RUNNING else None,
        started_at=STARTED_AT if status is JobStatus.RUNNING else None,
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
        evidence=(SidecarEvidenceRef(ref="evidence://prepare", sha256="e" * 64),),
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


def _produce(
    occurrence: DailyReviewSidecarOccurrence | None = None,
    captures: tuple[PrepareCapturedSource, ...] | None = None,
    *,
    inventory=None,
):
    """Produce over explicit captures, with optional raw inventory control."""

    if occurrence is None:
        occurrence = _occurrence()
    if captures is None:
        captures = (
            _captured("source-0", _scene_envelope(occurrence, "source-0", None)),
        )
    if inventory is None:
        inventory = tuple(_entry_for(capture) for capture in captures)
    return produce_daily_review_prepare_facts(
        ProduceDailyReviewPrepareFactsRequest(
            producer_contract_version=(
                DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
            ),
            occurrence=occurrence,
            source_inventory=inventory,
            captures=captures,
        )
    )


def _produce_specs(
    occurrence: DailyReviewSidecarOccurrence | None = None,
    specs: dict | None = None,
):
    """Produce over ordered source_id -> candidate (or None) specs."""

    if occurrence is None:
        occurrence = _occurrence()
    if specs is None:
        specs = {"source-0": _ready_candidate()}
    captures = tuple(
        _captured(source_id, _scene_envelope(occurrence, source_id, candidate))
        for source_id, candidate in specs.items()
    )
    return _produce(occurrence, captures)


def _assemble(production: PrepareFactProductionResult):
    return assemble_sidecar_prepare_manifest(
        AssembleSidecarPrepareManifestRequest(
            assembler_contract_version=(
                DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
            ),
            occurrence=_occurrence(),
            facts=production.fact_set,
            expected_attempt_count=1,
            occurred_at=NOW + timedelta(minutes=8),
            claim_token=SENTINEL_CLAIM,
            code_revision=CODE_REVISION,
        )
    )


def _rejects(exception_type, occurrence, captures, inventory=None, match=None):
    with pytest.raises(exception_type, match=match) as excinfo:
        _produce(occurrence, captures, inventory=inventory)
    text = str(excinfo.value)
    assert SENTINEL_CLAIM not in text
    assert excinfo.value.__cause__ is None
    return text


# -- matrix 1: happy paths and the c3a-to-c2a handoff ------------------------------


def test_single_ready_candidate_production_is_exact_and_assembles():
    production = _produce_specs()

    assert production.producer_contract_version == 1
    assert production.decision_sources
    assert len(production.blind_packets) == 2
    source = production.decision_sources[0]
    facts = production.fact_set
    # The decision-source digest — not the capture digest — is the
    # source identity c2a consumes, and every packet binds it.
    assert facts.source_facts[0].source_id == "source-0"
    assert facts.source_facts[0].source_sha256 == source.sha256
    assert sha256(source.content_bytes).hexdigest() == source.sha256
    captured_digest = sha256(
        _capture_bytes(_envelope("source-0", _ready_candidate()))
    ).hexdigest()
    assert source.sha256 != captured_digest
    document = json.loads(source.content_bytes)
    assert document["$schema"] == producer_module._DECISION_SOURCE_SCHEMA
    assert document["source_id"] == "source-0"
    assert document["captured_sha256"] == captured_digest
    assert document["candidate"] == {"ordinal": 0, "candidate_id": "cand-1"}
    assert document["disposition"] == "ready"
    assert document["decision_cutoff"] == CUTOFF_TEXT
    assert document["deadline"] == DEADLINE_TEXT
    assert document["research"]["evidence"][0]["evidence_id"] == (
        "evidence-0-fixture-wire"
    )

    candidate = facts.candidates[0]
    assert candidate.disposition is PrepareCandidateDisposition.READY
    assert candidate.decision_cutoff == CUTOFF
    assert candidate.deadline == DEADLINE
    assert [packet.role for packet in candidate.blind_packets] == [
        AgentRole.DAILY_REVIEW_JUDGE_A,
        AgentRole.DAILY_REVIEW_JUDGE_B,
    ]
    assert [packet.packet_sha256 for packet in candidate.blind_packets] == [
        packet.sha256 for packet in production.blind_packets
    ]
    assert all(
        packet.source_sha256 == source.sha256 for packet in candidate.blind_packets
    )
    assert facts.evaluated_candidate_count == 1
    assert facts.occurrence_id == OCCURRENCE_ID
    assert facts.parent_job_fingerprint == PARENT_FINGERPRINT
    assert facts.intent_checkpoint_id == INTENT_ID
    assert facts.intent_fingerprint == INTENT_FINGERPRINT

    # The exact c3a-to-c2a handoff: the genuine fact set assembles.
    result = _assemble(production)
    assert result.fact_set_fingerprint == facts.fact_set_fingerprint
    assert result.manifest.inputs[0].sha256 == source.sha256
    assert [
        task.blind_packet.sha256
        for task in result.manifest.work_items[0].tasks
    ] == [packet.packet_sha256 for packet in candidate.blind_packets]


def test_multi_candidate_mixed_disposition_production_covers_every_source():
    specs = {
        "source-0": _ready_candidate("cand-ready"),
        "source-1": _suppressed_candidate("cand-suppressed", ordinal=1),
        "source-2": None,
        "source-3": _ready_candidate("cand-ready-2", ordinal=2),
    }
    production = _produce_specs(specs=specs)
    facts = production.fact_set

    # One decision-source artifact per inventory source, in sorted
    # source order, including null-candidate sources.
    assert [artifact.source_id for artifact in production.decision_sources] == [
        "source-0",
        "source-1",
        "source-2",
        "source-3",
    ]
    assert [fact.source_id for fact in facts.source_facts] == [
        "source-0",
        "source-1",
        "source-2",
        "source-3",
    ]
    # Candidates in ordinal order regardless of source order.
    assert [candidate.candidate_id for candidate in facts.candidates] == [
        "cand-ready",
        "cand-suppressed",
        "cand-ready-2",
    ]
    # Packets only for the two ready candidates, A then B each.
    assert [packet.role for packet in production.blind_packets] == [
        AgentRole.DAILY_REVIEW_JUDGE_A,
        AgentRole.DAILY_REVIEW_JUDGE_B,
    ] * 2
    assert [packet.candidate_id for packet in production.blind_packets] == [
        "cand-ready",
        "cand-ready",
        "cand-ready-2",
        "cand-ready-2",
    ]
    null_source = json.loads(production.decision_sources[2].content_bytes)
    assert null_source["candidate"] is None
    assert null_source["disposition"] is None
    assert null_source["research"] == {}
    assert _assemble(production).manifest.work_items is not None


def test_zero_candidate_production_is_an_explicit_genuine_fact_set():
    production = _produce_specs(
        specs={"source-0": None, "source-1": None}
    )
    facts = production.fact_set
    assert facts.candidates == ()
    assert facts.evaluated_candidate_count == 0
    assert len(facts.source_facts) == 2
    assert production.blind_packets == ()
    result = _assemble(production)
    assert result.manifest.work_items == ()
    plan = json.loads(result.work_plan_bytes)
    assert plan["candidates"] == []
    assert plan["fact_set"]["evaluated_candidate_count"] == 0


# -- matrix 2: determinism, replay, order variance ---------------------------------


def test_replay_is_equal_and_byte_identical():
    occurrence = _occurrence()
    envelope = _scene_envelope(occurrence, "source-0", _ready_candidate())
    capture = _captured("source-0", envelope)
    first = _produce(occurrence, (capture,))
    second = _produce(occurrence, (capture,))

    assert first == second
    assert hash(first) == hash(second)
    assert first is not second
    assert (
        first.fact_set.fact_set_fingerprint == second.fact_set.fact_set_fingerprint
    )
    assert (
        first.artifact_set_fingerprint == second.artifact_set_fingerprint
    )
    for one, two in zip(first.decision_sources, second.decision_sources):
        assert one.content_bytes == two.content_bytes
        assert one.sha256 == two.sha256
    for one, two in zip(first.blind_packets, second.blind_packets):
        assert one.content_bytes == two.content_bytes
    # The genuine capability is per-object but never affects value
    # equality: two independent productions are equal and both genuine.
    assert first.fact_set == second.fact_set
    assert first.fact_set is not second.fact_set
    _assemble(first)
    _assemble(second)


def test_inventory_and_capture_order_variance_changes_nothing():
    occurrence = _occurrence()
    specs = {
        "source-0": _ready_candidate("cand-0"),
        "source-1": _ready_candidate("cand-1", ordinal=1),
        "source-2": _suppressed_candidate("cand-2", ordinal=2),
    }
    captures = tuple(
        _captured(source_id, _scene_envelope(occurrence, source_id, candidate))
        for source_id, candidate in specs.items()
    )
    forward = _produce(occurrence, captures)
    backward = _produce(occurrence, tuple(reversed(captures)))
    shuffled_inventory = _produce(
        occurrence,
        captures,
        inventory=tuple(_entry_for(capture) for capture in reversed(captures)),
    )
    assert forward == backward
    assert forward == shuffled_inventory
    assert forward.fact_set == backward.fact_set
    assert forward.artifact_set_fingerprint == backward.artifact_set_fingerprint
    assert [
        candidate.ordinal for candidate in forward.fact_set.candidates
    ] == [0, 1, 2]


def test_capture_order_never_changes_ordinal_ordering():
    occurrence = _occurrence()
    # Ordinal 1 submitted before ordinal 0: candidate order stays
    # ordinal order.
    high = _captured(
        "source-1", _scene_envelope(occurrence, "source-1", _ready_candidate("b", 1))
    )
    low = _captured(
        "source-0", _scene_envelope(occurrence, "source-0", _ready_candidate("a", 0))
    )
    production = _produce(occurrence, (high, low))
    assert [candidate.candidate_id for candidate in production.fact_set.candidates] == [
        "a",
        "b",
    ]


def test_production_and_assembly_survive_a_fresh_interpreter():
    program = (
        "import importlib.util, sys\n"
        f"path = {str(Path(__file__).resolve())!r}\n"
        "spec = importlib.util.spec_from_file_location("
        "'producer_fresh_interpreter_probe', path)\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "production = module._produce_specs()\n"
        "print(production.artifact_set_fingerprint)\n"
        "print(module._assemble(production).work_plan_sha256)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    local = _produce_specs()
    lines = completed.stdout.split()
    assert lines[0] == local.artifact_set_fingerprint
    assert lines[1] == _assemble(local).work_plan_sha256


# -- matrix 3: tamper, invalid bytes, duplicate keys, changed bytes -----------------


def test_digest_tamper_rejects_the_whole_request():
    occurrence = _occurrence()
    capture = _captured(
        "source-0", _scene_envelope(occurrence, "source-0", _ready_candidate())
    )
    wrong_entry = PrepareSourceInventoryEntry(
        source_id="source-0", captured_sha256="0" * 64
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (capture,),
        inventory=(wrong_entry,),
        match="authenticate",
    )
    # A changed byte sequence in the capture with the original
    # declared digest is the same tamper category.
    original = capture.content_bytes
    flipped = original.replace(b"cand-1", b"cand-2", 1)
    assert flipped != original
    tampered = PrepareCapturedSource(source_id="source-0", content_bytes=flipped)
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (tampered,),
        inventory=(
            _entry_for(
                PrepareCapturedSource(
                    source_id="source-0", content_bytes=original
                )
            ),
        ),
        match="authenticate",
    )


def test_invalid_utf8_and_json_reject_with_a_fixed_category():
    occurrence = _occurrence()
    invalid_utf8 = PrepareCapturedSource(
        source_id="source-0", content_bytes=b"\xff\xfe{}"
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (invalid_utf8,),
        match="exact UTF-8 JSON",
    )
    for bad_bytes in (b"{", b"[]", b"null", b'"text"', b"\x00"):
        capture = PrepareCapturedSource(source_id="source-0", content_bytes=bad_bytes)
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (capture,),
            match="exact UTF-8 JSON",
        )


def test_duplicate_json_keys_reject_at_every_level():
    occurrence = _occurrence()
    document = (
        '{"$schema": "v3.daily-review-sidecar.prepare-captured-source.v1",'
        '"$schema": "v3.daily-review-sidecar.prepare-captured-source.v1",'
        '"source_id": "source-0", "occurrence_id": "occ-dr-1",'
        '"parent_job_fingerprint": "' + "f" * 64 + '",'
        '"intent_checkpoint_id": "' + "drscp_" + "0" * 64 + '",'
        '"intent_fingerprint": "' + "c" * 64 + '", "candidate": null}'
    ).encode("utf-8")
    top_level = PrepareCapturedSource(source_id="source-0", content_bytes=document)
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (top_level,),
        match="unique keys",
    )
    nested = (
        '{"$schema": "v3.daily-review-sidecar.prepare-captured-source.v1",'
        '"source_id": "source-0", "occurrence_id": "occ-dr-1",'
        '"parent_job_fingerprint": "' + "f" * 64 + '",'
        '"intent_checkpoint_id": "' + "drscp_" + "0" * 64 + '",'
        '"intent_fingerprint": "' + "c" * 64 + '",'
        '"candidate": {"ordinal": 0, "candidate_id": "cand-1",'
        '"candidate_id": "cand-1", "terminally_suppressed": false,'
        '"decision_cutoff": null, "deadline": null, "research": {}}}'
    ).encode("utf-8")
    nested_capture = PrepareCapturedSource(
        source_id="source-0", content_bytes=nested
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (nested_capture,),
        match="unique keys",
    )


def test_non_finite_json_numeric_values_reject_as_one_fixed_category():
    occurrence = _occurrence()
    # json.dumps renders the float sentinels as the non-standard
    # NaN/Infinity literals inside otherwise valid envelope bytes.
    for hostile_value in (float("nan"), float("inf"), float("-inf")):
        research = _ready_research()
        research["source_count"] = hostile_value
        candidate = _ready_candidate(research=research)
        capture = _captured(
            "source-0", _scene_envelope(occurrence, "source-0", candidate)
        )
        text = _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (capture,),
            match="finite JSON numeric values",
        )
        assert text == producer_module._NON_FINITE_TEXT
        assert str(hostile_value) not in text
    # A decimal literal that overflows a finite float is the same
    # category — hand-written bytes, because json.dumps cannot emit it.
    overflowing = (
        '{"$schema":"v3.daily-review-sidecar.prepare-captured-source.v1",'
        '"source_id":"source-0","occurrence_id":"occ-dr-1",'
        '"parent_job_fingerprint":"' + "f" * 64 + '",'
        '"intent_checkpoint_id":"' + "drscp_" + "0" * 64 + '",'
        '"intent_fingerprint":"' + "c" * 64 + '",'
        '"candidate":{"ordinal":0,"candidate_id":"cand-1",'
        '"terminally_suppressed":true,"decision_cutoff":null,'
        '"deadline":null,"research":{"source_count":1e999}}}'
    ).encode("utf-8")
    capture = PrepareCapturedSource(source_id="source-0", content_bytes=overflowing)
    text = _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (capture,),
        match="finite JSON numeric values",
    )
    assert text == producer_module._NON_FINITE_TEXT


def test_derived_artifacts_remain_strict_json_without_non_finite_tokens():
    research = _ready_research()
    research["source_count"] = 2.5
    production = _produce_specs(
        specs={"source-0": _ready_candidate(research=research)}
    )

    def _reject_constant(token):
        raise AssertionError(f"non-finite token in derived bytes: {token}")

    payloads = [artifact.content_bytes for artifact in production.decision_sources]
    payloads += [packet.content_bytes for packet in production.blind_packets]
    payloads.append(_assemble(production).work_plan_bytes)
    for payload in payloads:
        json.loads(payload.decode("utf-8"), parse_constant=_reject_constant)
        assert b"NaN" not in payload
        assert b"Infinity" not in payload
    # The finite float itself survives into the derived payload.
    document = json.loads(production.decision_sources[0].content_bytes)
    assert document["research"]["source_count"] == 2.5


def test_depth_hostile_captures_normalize_to_the_typed_rejection():
    occurrence = _occurrence()
    deep_arrays = b'{"x":' + b"[" * 100000 + b"]" * 100000 + b"}"
    deep_objects = b'{"x":' + b'{"y":' * 50000 + b"1" + b"}" * 50000 + b"}"
    for hostile in (deep_arrays, deep_objects):
        capture = PrepareCapturedSource(source_id="source-0", content_bytes=hostile)
        text = _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (capture,),
            match="exact UTF-8 JSON",
        )
        assert text == producer_module._CAPTURE_SHAPE_TEXT
    # An oversized integer literal above the interpreter digit limit
    # normalizes to the same fixed decode category.
    oversized = (
        b'{"$schema":"v3.daily-review-sidecar.prepare-captured-source.v1",'
        b'"source_id":"source-0","occurrence_id":"occ-dr-1",'
        b'"parent_job_fingerprint":"' + b"f" * 64 + b'",'
        b'"intent_checkpoint_id":"drscp_' + b"0" * 64 + b'",'
        b'"intent_fingerprint":"' + b"c" * 64 + b'",'
        b'"candidate":{"ordinal":0,"candidate_id":"cand-1",'
        b'"terminally_suppressed":true,"decision_cutoff":null,'
        b'"deadline":null,"research":{"source_count":' + b"9" * 5000 + b'}}}'
    )
    capture = PrepareCapturedSource(source_id="source-0", content_bytes=oversized)
    assert _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (capture,),
        match="exact UTF-8 JSON",
    ) == producer_module._CAPTURE_SHAPE_TEXT


def test_derivation_recursion_failures_normalize_to_the_typed_rejection(monkeypatch):
    # A depth-hostile capture that still decodes must surface the typed
    # rejection at the operation boundary — never a raw
    # RecursionError — with the chain suppressed.
    def _depth_hostile(_payload):
        raise RecursionError("depth-hostile fixture")

    monkeypatch.setattr(producer_module, "_canonical_json", _depth_hostile)
    occurrence = _occurrence()
    capture = _captured(
        "source-0", _scene_envelope(occurrence, "source-0", _ready_candidate())
    )
    with pytest.raises(
        SidecarPrepareFactProductionRejection, match="exact UTF-8 JSON"
    ) as excinfo:
        _produce(occurrence, (capture,))
    assert str(excinfo.value) == producer_module._CAPTURE_SHAPE_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_same_parsed_json_with_changed_bytes_changes_every_identity():
    occurrence = _occurrence()
    envelope = _scene_envelope(occurrence, "source-0", _ready_candidate())
    compact = _captured("source-0", envelope)
    indented_bytes = json.dumps(envelope, sort_keys=True, indent=2).encode("utf-8")
    assert json.loads(compact.content_bytes) == json.loads(indented_bytes)
    indented = PrepareCapturedSource(source_id="source-0", content_bytes=indented_bytes)

    compact_production = _produce(occurrence, (compact,))
    indented_production = _produce(occurrence, (indented,))
    # The authenticated capture digests differ, so every identity that
    # covers them differs — including the derived source digest,
    # because the decision-source artifact embeds the captured digest.
    assert (
        compact_production.decision_sources[0].sha256
        != indented_production.decision_sources[0].sha256
    )
    assert (
        compact_production.fact_set.fact_set_fingerprint
        != indented_production.fact_set.fact_set_fingerprint
    )
    assert (
        compact_production.artifact_set_fingerprint
        != indented_production.artifact_set_fingerprint
    )
    assert [p.sha256 for p in compact_production.blind_packets] != [
        p.sha256 for p in indented_production.blind_packets
    ]
    # The semantic payload itself is equal: only the covering
    # identities moved.
    compact_document = json.loads(compact_production.decision_sources[0].content_bytes)
    indented_document = json.loads(
        indented_production.decision_sources[0].content_bytes
    )
    compact_document.pop("captured_sha256")
    indented_document.pop("captured_sha256")
    assert compact_document == indented_document


# -- matrix 4/5: evidence timestamps and cutoff filtering ---------------------------


@pytest.mark.parametrize(
    "published_at",
    [
        None,
        "",
        "not-a-timestamp",
        "2026-10-02",
        "2026-10-02T11:00:00",
        "2026-10-02T11:00:00+08:00",
        "2026-10-02T11:00:00+00",
        "2026-10-02T11:00:00+0000",
        "2026-10-02T11:00:00-00:00",
        "2026-10-02T11:00:00+00:00:00",
        "2026-10-02T11:00:00z",
    ],
)
def test_invalid_evidence_timestamps_never_become_forward_evidence(published_at):
    research = _ready_research(evidence=[_evidence_item(published_at=published_at)])
    production = _produce_specs(specs={"source-0": _ready_candidate(research=research)})
    candidate = production.fact_set.candidates[0]
    assert candidate.disposition is (
        PrepareCandidateDisposition.UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE
    )
    document = json.loads(production.decision_sources[0].content_bytes)
    assert document["research"]["evidence"] == []
    assert production.blind_packets == ()


def test_post_cutoff_evidence_is_excluded_and_cutoff_equality_retained():
    at_cutoff = _evidence_item(published_at=CUTOFF_TEXT)
    after_cutoff = _evidence_item(published_at=POST_CUTOFF_TEXT)
    production = _produce_specs(
        specs={
            "source-0": _ready_candidate(
                research=_ready_research(evidence=[after_cutoff, at_cutoff])
            )
        }
    )
    candidate = production.fact_set.candidates[0]
    assert candidate.disposition is PrepareCandidateDisposition.READY
    document = json.loads(production.decision_sources[0].content_bytes)
    # Original order preserved; equality at the cutoff retained; the
    # original index of the retained item drives its id.
    assert [item["evidence_id"] for item in document["research"]["evidence"]] == [
        "evidence-1-fixture-wire"
    ]
    assert document["research"]["evidence"][0]["published_at"] == CUTOFF_TEXT


def test_evidence_slug_rule_and_order_preservation():
    evidence = [
        _evidence_item(source_name="Example Site!"),
        _evidence_item(source_name="ANC--Press!!"),
        _evidence_item(source_name=""),
        _evidence_item(source_name="北京日报"),
    ]
    production = _produce_specs(
        specs={
            "source-0": _ready_candidate(
                research=_ready_research(evidence=evidence)
            )
        }
    )
    document = json.loads(production.decision_sources[0].content_bytes)
    assert [item["evidence_id"] for item in document["research"]["evidence"]] == [
        "evidence-0-example-site",
        "evidence-1-anc-press",
        "evidence-2-unknown",
        "evidence-3-unknown",
    ]


def test_non_object_and_extra_key_evidence_items_are_not_retained():
    evidence = [
        "bare string",
        {"claim": "x", "published_at": PRE_CUTOFF_TEXT, "extra_key": 1},
        _evidence_item(),
    ]
    production = _produce_specs(
        specs={
            "source-0": _ready_candidate(
                research=_ready_research(evidence=evidence)
            )
        }
    )
    document = json.loads(production.decision_sources[0].content_bytes)
    assert [item["evidence_id"] for item in document["research"]["evidence"]] == [
        "evidence-2-fixture-wire"
    ]
    assert "extra_key" not in document["research"]["evidence"][0]


# -- matrix 6: the explicit disposition families -----------------------------------


@pytest.mark.parametrize(
    ("candidate_builder", "disposition"),
    [
        (
            lambda: _suppressed_candidate("cand-1"),
            PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
        ),
        (
            lambda: _ready_candidate("cand-1", cutoff_text=None),
            PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
        ),
        (
            lambda: _ready_candidate("cand-1", cutoff_text="   "),
            PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
        ),
        (
            lambda: _ready_candidate("cand-1", cutoff_text="not-a-timestamp"),
            PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
        ),
        (
            lambda: _ready_candidate("cand-1", cutoff_text="2026-10-02"),
            PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
        ),
        (
            lambda: _ready_candidate("cand-1", cutoff_text="2026-10-02T14:00:00"),
            PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
        ),
        (
            lambda: _ready_candidate("cand-1", cutoff_text="2026-10-02T14:00:00+08:00"),
            PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
        ),
        (
            lambda: _ready_candidate(
                "cand-1", research={"evidence": [], "ranking": "home"}
            ),
            PrepareCandidateDisposition.UNJUDGEABLE_NO_EVIDENCE,
        ),
        (
            lambda: _ready_candidate("cand-1", research={"ranking": "home"}),
            PrepareCandidateDisposition.UNJUDGEABLE_NO_EVIDENCE,
        ),
        (
            lambda: _ready_candidate(
                "cand-1", research={"ranking": "home", "evidence": "nope"}
            ),
            PrepareCandidateDisposition.UNJUDGEABLE_NO_EVIDENCE,
        ),
        (
            lambda: _ready_candidate(
                "cand-1",
                research=_ready_research(
                    evidence=[_evidence_item(published_at=POST_CUTOFF_TEXT)]
                ),
            ),
            PrepareCandidateDisposition.UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE,
        ),
        (lambda: _ready_candidate("cand-1"), PrepareCandidateDisposition.READY),
    ],
)
def test_every_disposition_family_is_explicit(candidate_builder, disposition):
    production = _produce_specs(specs={"source-0": candidate_builder()})
    candidate = production.fact_set.candidates[0]
    assert candidate.disposition is disposition
    document = json.loads(production.decision_sources[0].content_bytes)
    assert document["disposition"] == disposition.value
    if disposition is PrepareCandidateDisposition.READY:
        assert production.blind_packets
        assert candidate.blind_packets
        assert document["deadline"] == DEADLINE_TEXT
    else:
        assert production.blind_packets == ()
        assert candidate.blind_packets == ()
        assert candidate.deadline is None
        assert document["deadline"] is None
    # The canonical cutoff value each disposition allows: null for the
    # suppressed and missing/invalid cutoff families, the exact instant
    # otherwise.
    if disposition in (
        PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
        PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
        PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
    ):
        assert document["decision_cutoff"] is None
        assert candidate.decision_cutoff is None
    else:
        assert document["decision_cutoff"] == CUTOFF_TEXT
        assert candidate.decision_cutoff == CUTOFF


def test_equivalent_z_and_offset_forms_canonicalize_to_one_utc_form():
    z_form = _produce_specs(
        specs={
            "source-0": _ready_candidate(
                cutoff_text=CUTOFF_TEXT.replace("+00:00", "Z"),
                deadline_text=DEADLINE_TEXT.replace("+00:00", "Z"),
            )
        }
    )
    offset_form = _produce_specs(specs={"source-0": _ready_candidate()})
    assert (
        z_form.fact_set.candidates[0].decision_cutoff
        == offset_form.fact_set.candidates[0].decision_cutoff
        == CUTOFF
    )
    z_document = json.loads(z_form.decision_sources[0].content_bytes)
    assert z_document["decision_cutoff"] == CUTOFF_TEXT
    assert z_document["deadline"] == DEADLINE_TEXT


@pytest.mark.parametrize(
    "spelling",
    [
        CUTOFF_TEXT.replace("+00:00", "+00"),
        CUTOFF_TEXT.replace("+00:00", "+0000"),
        CUTOFF_TEXT.replace("+00:00", "-00:00"),
        CUTOFF_TEXT.replace("+00:00", "+00:00:00"),
        CUTOFF_TEXT.replace("+00:00", "z"),
        CUTOFF_TEXT.replace("+00:00", "Zulu"),
    ],
)
def test_alternative_zero_offset_spellings_are_never_valid_utc(spelling):
    # Only a terminal ``Z`` or the exact ``+00:00`` suffix is a UTC
    # designation; every alternative spelling is an invalid cutoff.
    production = _produce_specs(
        specs={"source-0": _ready_candidate(cutoff_text=spelling)}
    )
    assert production.fact_set.candidates[0].disposition is (
        PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF
    )
    document = json.loads(production.decision_sources[0].content_bytes)
    assert document["decision_cutoff"] is None
    assert production.blind_packets == ()


# -- matrix 7: the hindsight/settlement leakage fence -------------------------------


@pytest.mark.parametrize("forbidden_key", FORBIDDEN_KEYS)
def test_hindsight_keys_reject_at_the_top_level_and_nested(forbidden_key):
    occurrence = _occurrence()
    top_level = dict(_envelope("source-0", None))
    top_level[forbidden_key] = "2-1"
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (_captured("source-0", top_level),),
        match="hindsight",
    )
    nested_research = _ready_candidate(
        research=_ready_research(**{forbidden_key: "2-1"})
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (
            _captured(
                "source-0", _scene_envelope(occurrence, "source-0", nested_research)
            ),
        ),
        match="hindsight",
    )
    nested_evidence = _ready_candidate(
        research=_ready_research(
            evidence=[_evidence_item(**{forbidden_key: "2-1"})]
        )
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (
            _captured(
                "source-0", _scene_envelope(occurrence, "source-0", nested_evidence)
            ),
        ),
        match="hindsight",
    )


def test_the_leakage_fence_rejects_keys_at_deep_parseable_nesting():
    # The fence walks an explicit worklist, so a forbidden key buried
    # hundreds of containers deep inside an allowed research value is
    # still rejected without any interpreter recursion failure.
    occurrence = _occurrence()
    nested = {FORBIDDEN_KEYS[0]: "2-1"}
    for _ in range(300):
        nested = {"level": [nested]}
    research = _ready_research()
    research["limitations"] = nested
    capture = _captured(
        "source-0",
        _scene_envelope(occurrence, "source-0", _ready_candidate(research=research)),
    )
    assert _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (capture,),
        match="hindsight",
    ) == producer_module._HINDSIGHT_TEXT


def test_derived_and_plan_bytes_never_contain_forbidden_keys_or_hindsight_values():
    production = _produce_specs(
        specs={
            "source-0": _ready_candidate("cand-1"),
            "source-1": _suppressed_candidate("cand-2", ordinal=1),
        }
    )
    result = _assemble(production)
    byte_strings = [result.work_plan_bytes] + [
        artifact.content_bytes for artifact in production.decision_sources
    ] + [packet.content_bytes for packet in production.blind_packets]
    for payload in byte_strings:
        text = payload.decode("utf-8")
        for forbidden_key in FORBIDDEN_KEYS:
            assert f'"{forbidden_key}"' not in text, forbidden_key
        for hindsight_value in ("2-1", "home won", "settled yes"):
            assert hindsight_value not in text

    # The derived key vocabulary is the frozen derived schemas.
    def _keys(value, keys=None):
        keys = set() if keys is None else keys
        if isinstance(value, dict):
            keys.update(value)
            for item in value.values():
                _keys(item, keys)
        elif isinstance(value, list):
            for item in value:
                _keys(item, keys)
        return keys

    for artifact in production.decision_sources:
        assert _keys(json.loads(artifact.content_bytes)) <= {
            "$schema",
            "producer_contract_version",
            "occurrence_id",
            "parent_job_fingerprint",
            "intent_checkpoint_id",
            "intent_fingerprint",
            "source_id",
            "captured_sha256",
            "candidate",
            "ordinal",
            "candidate_id",
            "disposition",
            "decision_cutoff",
            "deadline",
            "research",
            "ranking",
            "confidence",
            "market_consistency",
            "contrary_case",
            "summary",
            "evidence",
            "veto_reasons",
            "limitations",
            "ranking_rationale",
            "source_count",
            "timestamp",
            "evidence_id",
            "claim",
            "source_url",
            "source_name",
            "published_at",
            "supports",
        }
    for packet in production.blind_packets:
        assert _keys(json.loads(packet.content_bytes)) <= {
            "$schema",
            "producer_contract_version",
            "occurrence_id",
            "parent_job_fingerprint",
            "intent_checkpoint_id",
            "intent_fingerprint",
            "candidate",
            "ordinal",
            "candidate_id",
            "role",
            "decision_cutoff",
            "source_sha256",
            "research",
            "ranking",
            "confidence",
            "market_consistency",
            "contrary_case",
            "summary",
            "evidence",
            "veto_reasons",
            "limitations",
            "ranking_rationale",
            "source_count",
            "timestamp",
            "evidence_id",
            "claim",
            "source_url",
            "source_name",
            "published_at",
            "supports",
        }


def test_raw_capture_bytes_never_reach_a_packet_or_c2a():
    occurrence = _occurrence()
    envelope = _scene_envelope(occurrence, "source-0", _ready_candidate())
    capture = _captured("source-0", envelope)
    production = _produce(occurrence, (capture,))
    raw_text = capture.content_bytes.decode("utf-8")
    for packet in production.blind_packets:
        packet_text = packet.content_bytes.decode("utf-8")
        # The raw envelope — schema tag and captured digest — is not
        # the packet; the packet addresses the derived source digest.
        assert producer_module.DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA not in (
            packet_text
        )
        assert sha256(capture.content_bytes).hexdigest() not in packet_text
        assert packet_text != raw_text
    result = _assemble(production)
    assert capture.content_bytes not in (
        result.work_plan_bytes,
    )
    assert capture.content_bytes.decode("utf-8") not in (
        result.work_plan_bytes.decode("utf-8")
    )


# -- matrix 8: scene, source, candidate, and ordinal rebinding ----------------------


def test_envelope_source_id_must_equal_the_declared_capture_identity():
    occurrence = _occurrence()
    capture = _captured("source-0", _scene_envelope(occurrence, "source-1", None))
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (capture,),
        match="exact source and durable prepare scene",
    )


def test_cross_scene_lineage_rebinding_rejects_every_dimension():
    occurrence = _occurrence()
    for kwargs, fragment in (
        (
            {"occurrence_id": "occ-dr-9"},
            "exact source and durable prepare scene",
        ),
        (
            {"parent_job_fingerprint": "9" * 64},
            "exact source and durable prepare scene",
        ),
        (
            {"intent_checkpoint_id": "drscp_" + "9" * 64},
            "exact source and durable prepare scene",
        ),
        (
            {"intent_fingerprint": "9" * 64},
            "exact source and durable prepare scene",
        ),
    ):
        drift = _envelope("source-0", None, **kwargs)
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (_captured("source-0", drift),),
            match=fragment,
        )


def test_produced_facts_never_rebind_across_scenes_at_assembly():
    # A genuine production for a second valid scene rejects at the c2a
    # handoff's binding fences rather than being rebound.
    other_job = _sidecar_job(job_id="job-dr-2", occurrence_id="occ-dr-2")
    other_occurrence = _occurrence(
        job=other_job,
        checkpoints=(_intent_record(occurrence_id="occ-dr-2", job_id="job-dr-2"),),
        fingerprint="e" * 64,
    )
    production = _produce_specs(
        other_occurrence, {"source-0": _ready_candidate()}
    )
    with pytest.raises(SidecarPrepareAssemblyRejection, match="binding must equal"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=production.fact_set,
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )


def test_candidate_ids_and_ordinals_reject_reuse_gaps_and_drift():
    occurrence = _occurrence()
    reused_id = (
        _captured(
            "source-0",
            _scene_envelope(occurrence, "source-0", _ready_candidate("cand-1")),
        ),
        _captured(
            "source-1",
            _scene_envelope(
                occurrence, "source-1", _ready_candidate("cand-1", ordinal=1)
            ),
        ),
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        reused_id,
        match="candidate ids must be unique",
    )
    for ordinals in ((1,), (0, 0), (0, 2)):
        captures = tuple(
            _captured(
                f"source-{index}",
                _scene_envelope(
                    occurrence,
                    f"source-{index}",
                    _ready_candidate(f"cand-{index}", ordinal=ordinal),
                ),
            )
            for index, ordinal in enumerate(ordinals)
        )
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            captures,
            match="contiguous from zero",
        )
    # A swapped-but-complete ordinal set is legitimate: candidate order
    # is ordinal order, independent of capture order.
    swapped = _produce(
        occurrence,
        (
            _captured(
                "source-0",
                _scene_envelope(
                    occurrence, "source-0", _ready_candidate("cand-b", ordinal=1)
                ),
            ),
            _captured(
                "source-1",
                _scene_envelope(
                    occurrence, "source-1", _ready_candidate("cand-a", ordinal=0)
                ),
            ),
        ),
    )
    assert [
        candidate.candidate_id for candidate in swapped.fact_set.candidates
    ] == ["cand-a", "cand-b"]


def test_bad_ordinal_and_id_types_reject_fail_closed():
    occurrence = _occurrence()
    for ordinal in (True, 1.0, -1, "0"):
        capture = _captured(
            "source-0",
            _scene_envelope(
                occurrence,
                "source-0",
                {
                    "ordinal": ordinal,
                    "candidate_id": "cand-1",
                    "terminally_suppressed": False,
                    "decision_cutoff": None,
                    "deadline": None,
                    "research": {},
                },
            ),
        )
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (capture,),
            match="contiguous from zero" if ordinal in (True, 1.0) else None,
        )
    for candidate_id in ("", "   ", "x" * 257, 7):
        capture = _captured(
            "source-0",
            _scene_envelope(
                occurrence,
                "source-0",
                {
                    "ordinal": 0,
                    "candidate_id": candidate_id,
                    "terminally_suppressed": False,
                    "decision_cutoff": None,
                    "deadline": None,
                    "research": {},
                },
            ),
        )
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (capture,),
            match="exact prepare capture candidate object",
        )


# -- matrix 9: bounded inventory completeness --------------------------------------


def _null_captures(occurrence, *source_ids):
    return tuple(
        _captured(source_id, _scene_envelope(occurrence, source_id, None))
        for source_id in source_ids
    )


def test_inventory_completeness_rules_reject_every_deviation():
    occurrence = _occurrence()
    source_a, source_b = _null_captures(occurrence, "source-0", "source-1")

    # A declared entry without its capture.
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (source_a,),
        inventory=(_entry_for(source_a), _entry_for(source_b)),
        match="exactly one matching capture",
    )
    # A capture absent from the inventory: the outside-inventory fence.
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (source_a, source_b),
        inventory=(_entry_for(source_a),),
        match="outside the bounded source inventory",
    )
    # A capture outside the inventory entirely.
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (source_a, source_b),
        inventory=(
            _entry_for(source_a),
            _entry_for(PrepareCapturedSource(source_id="source-9", content_bytes=b"x")),
        ),
        match="outside the bounded source inventory",
    )
    # Duplicate inventory ids.
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (source_a,),
        inventory=(_entry_for(source_a), _entry_for(source_a)),
        match="source ids must be unique",
    )
    # Duplicate capture ids under a distinct inventory.
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (
            source_a,
            PrepareCapturedSource(
                source_id="source-0", content_bytes=source_a.content_bytes + b" "
            ),
        ),
        inventory=(_entry_for(source_a), _entry_for(source_b)),
        match="capture ids must be unique",
    )
    # Two entries declaring the same expected digest alias one capture.
    same_bytes = PrepareCapturedSource(
        source_id="source-1", content_bytes=source_a.content_bytes
    )
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (source_a, same_bytes),
        inventory=(_entry_for(source_a), _entry_for(same_bytes)),
        match="expected capture digests must be unique",
    )
    # Identical bytes under two ids reject even through equal valid
    # entries — the bounded inventory never aliases one digest twice.
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (source_a, same_bytes),
        match="expected capture digests must be unique",
    )


# -- matrix 10: malformed envelope values and exact-class request fences ------------


def test_envelope_schema_and_shape_violations_reject():
    occurrence = _occurrence()
    wrong_schema = _envelope("source-0", None, schema="v3.other-schema.v1")
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (_captured("source-0", wrong_schema),),
        match="exact prepare capture schema",
    )
    extra_key = dict(_envelope("source-0", None), extra="x")
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (_captured("source-0", extra_key),),
        match="exact prepare capture schema",
    )
    missing_key = {
        key: value
        for key, value in _envelope("source-0", None).items()
        if key != "intent_fingerprint"
    }
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (_captured("source-0", missing_key),),
        match="exact prepare capture schema",
    )
    candidate_extra = _ready_candidate()
    candidate_extra["extra"] = 1
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (
            _captured(
                "source-0",
                _scene_envelope(occurrence, "source-0", candidate_extra),
            ),
        ),
        match="exact prepare capture candidate object",
    )
    candidate_missing = {
        key: value
        for key, value in _ready_candidate().items()
        if key != "research"
    }
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (
            _captured(
                "source-0",
                _scene_envelope(occurrence, "source-0", candidate_missing),
            ),
        ),
        match="exact prepare capture candidate object",
    )
    for mutation in (
        {"terminally_suppressed": "false"},
        {"terminally_suppressed": 0},
        {"decision_cutoff": 5},
        {"deadline": 5},
        {"research": None},
        {"research": []},
    ):
        candidate = _ready_candidate()
        candidate.update(mutation)
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (
                _captured(
                    "source-0", _scene_envelope(occurrence, "source-0", candidate)
                ),
            ),
            match="exact prepare capture candidate object",
        )
    # A suppressed candidate must carry null cutoff and deadline.
    suppressed_with_cutoff = _suppressed_candidate("cand-1")
    suppressed_with_cutoff["decision_cutoff"] = CUTOFF_TEXT
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (
            _captured(
                "source-0",
                _scene_envelope(occurrence, "source-0", suppressed_with_cutoff),
            ),
        ),
        match="exact prepare capture candidate object",
    )


def test_untrimmed_identities_reject_with_fixed_categories():
    occurrence = _occurrence()
    # Inventory and capture identities must be trimmed canonical text.
    for padded in (" source-0", "source-0 ", " source-0 ", "\tsource-0\n"):
        with pytest.raises(ValueError, match="bounded non-empty text"):
            PrepareSourceInventoryEntry(source_id=padded, captured_sha256="0" * 64)
        with pytest.raises(ValueError, match="bounded non-empty text"):
            PrepareCapturedSource(source_id=padded, content_bytes=b"{}")
    # Captured candidate ids follow the same trimmed identity rule and
    # reject through the typed production category.
    for padded_id in (" cand-1", "cand-1 ", "cand-1\t"):
        capture = _captured(
            "source-0",
            _scene_envelope(
                occurrence, "source-0", _ready_candidate(candidate_id=padded_id)
            ),
        )
        assert _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (capture,),
            match="exact prepare capture candidate object",
        ) == producer_module._CANDIDATE_SHAPE_TEXT
    # The derived artifact identities enforce the same rule.
    production = _produce_specs()
    with pytest.raises(ValueError, match="bounded non-empty text"):
        dataclasses.replace(production.decision_sources[0], source_id=" source-0 ")
    with pytest.raises(ValueError, match="bounded non-empty text"):
        dataclasses.replace(production.blind_packets[0], candidate_id=" cand-1 ")


def test_unknown_research_keys_reject():
    occurrence = _occurrence()
    for key in ("cutoff_at", "researched_at", "case_id", "market_id", "id", "notes"):
        research = _ready_research()
        research[key] = "value"
        _rejects(
            SidecarPrepareFactProductionRejection,
            occurrence,
            (
                _captured(
                    "source-0",
                    _scene_envelope(
                        occurrence, "source-0", _ready_candidate(research=research)
                    ),
                ),
            ),
            match="allowed prepare research fields",
        )


@pytest.mark.parametrize(
    "deadline_text",
    [
        None,
        "",
        "not-a-timestamp",
        "2026-10-02",
        "2026-10-02T16:00:00",
        "2026-10-02T16:00:00+08:00",
        "2026-10-02T16:00:00+00",
        "2026-10-02T16:00:00+0000",
        "2026-10-02T16:00:00-00:00",
        "2026-10-02T16:00:00+00:00:00",
        "2026-10-02T16:00:00z",
        INTENT_AT.isoformat(),
        (INTENT_AT - MICROSECOND).isoformat(),
        (CUTOFF - MICROSECOND).isoformat(),
    ],
)
def test_malformed_ready_deadlines_are_the_one_typed_rejection(deadline_text):
    occurrence = _occurrence()
    candidate = _ready_candidate(deadline_text=deadline_text)
    _rejects(
        SidecarPrepareFactProductionRejection,
        occurrence,
        (_captured("source-0", _scene_envelope(occurrence, "source-0", candidate)),),
        match="ready candidate requires a valid UTC deadline",
    )


def test_ready_deadline_at_cutoff_boundary_is_valid():
    # A deadline exactly at the cutoff is the in-window boundary.
    production = _produce_specs(
        specs={"source-0": _ready_candidate(deadline_text=CUTOFF_TEXT)}
    )
    assert (
        production.fact_set.candidates[0].disposition
        is PrepareCandidateDisposition.READY
    )


def test_request_and_value_exactness_rejects_every_non_exact_shape():
    occurrence = _occurrence()
    capture = _captured(
        "source-0", _scene_envelope(occurrence, "source-0", None)
    )
    entry = _entry_for(capture)

    def request(**overrides):
        fields = {
            "producer_contract_version": 1,
            "occurrence": occurrence,
            "source_inventory": (entry,),
            "captures": (capture,),
        }
        fields.update(overrides)
        return ProduceDailyReviewPrepareFactsRequest(**fields)

    for bad_version in (0, 2, True, "1", 1.0, None):
        with pytest.raises(ValueError, match="producer_contract_version"):
            request(producer_contract_version=bad_version)
    for hostile in (None, "occurrence", SimpleNamespace(), _sidecar_job()):
        with pytest.raises(ValueError, match="occurrence"):
            request(occurrence=hostile)
    for bad_inventory in ((), [], (SimpleNamespace(),), None):
        with pytest.raises(ValueError, match="source_inventory"):
            request(source_inventory=bad_inventory)
    for bad_captures in ((), [], (SimpleNamespace(),), None):
        with pytest.raises(ValueError, match="captures"):
            request(captures=bad_captures)
    # Duplicate entries inside the exact-class tuples are the
    # operation's inventory-uniqueness fences, not constructor errors.
    with pytest.raises(
        SidecarPrepareFactProductionRejection, match="source ids must be unique"
    ):
        produce_daily_review_prepare_facts(request(source_inventory=(entry, entry)))
    with pytest.raises(
        SidecarPrepareFactProductionRejection, match="capture ids must be unique"
    ):
        produce_daily_review_prepare_facts(request(captures=(capture, capture)))
    with pytest.raises((ValueError, TypeError)):
        request(source_inventory=(("source-0", "0" * 64),))
    for bad_entry in (
        {"source_id": "source-0", "captured_sha256": "A" * 64},
        {"source_id": " ", "captured_sha256": "0" * 64},
        {"source_id": "source-0", "captured_sha256": "0" * 63},
        {"source_id": "x" * 257, "captured_sha256": "0" * 64},
    ):
        with pytest.raises(ValueError):
            PrepareSourceInventoryEntry(**bad_entry)
    with pytest.raises((ValueError, TypeError)):
        request(captures=(("source-0", b"x"),))
    for bad_capture in (
        {"source_id": "source-0", "content_bytes": bytearray(b"x")},
        {"source_id": "source-0", "content_bytes": b""},
        {"source_id": "source-0", "content_bytes": "text"},
        {"source_id": "source-0", "content_bytes": memoryview(b"x")},
        {"source_id": "x" * 257, "content_bytes": b"x"},
    ):
        with pytest.raises((ValueError, TypeError)):
            PrepareCapturedSource(**bad_capture)
    # Subclasses of the frozen values are never the exact classes.
    class _EntrySub(PrepareSourceInventoryEntry):
        pass

    class _CaptureSub(PrepareCapturedSource):
        pass

    with pytest.raises(ValueError, match="source_inventory items"):
        request(
            source_inventory=(
                _EntrySub(source_id="source-0", captured_sha256=entry.captured_sha256),
            )
        )
    with pytest.raises(ValueError, match="captures items"):
        request(
            captures=(
                _CaptureSub(
                    source_id="source-0", content_bytes=capture.content_bytes
                ),
            )
        )
    # The operation itself takes only the exact request class.
    for hostile in (None, "request", SimpleNamespace()):
        with pytest.raises(
            SidecarPrepareFactProductionRejection,
            match="requires a ProduceDailyReviewPrepareFactsRequest",
        ):
            produce_daily_review_prepare_facts(hostile)


def test_occurrence_prefix_must_be_the_exact_sequence_1_prepare_intent():
    capture = _captured("source-0", _envelope("source-0", None))
    for hostile in (
        _occurrence(checkpoints=()),
        _occurrence(
            checkpoints=(
                _intent_record(),
                _completed_record(_intent_record()),
            )
        ),
    ):
        with pytest.raises(
            SidecarPrepareFactProductionRejection, match="sequence-1"
        ) as excinfo:
            _produce(hostile, (capture,))
        assert excinfo.value.__cause__ is None


# -- matrix 11: the genuine fact-set capability handoff -----------------------------


def _oracle_candidate_payload(candidate) -> dict:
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


def _oracle_fact_set_fingerprint(facts) -> str:
    payload = {
        "$schema": "v3.daily-review-sidecar.prepare-fact-set.fingerprint.v1",
        "fact_set_version": facts.contract_version,
        "occurrence_id": facts.occurrence_id,
        "parent_job_fingerprint": facts.parent_job_fingerprint,
        "intent_checkpoint_id": facts.intent_checkpoint_id,
        "intent_fingerprint": facts.intent_fingerprint,
        "sources": [
            [fact.source_id, fact.source_sha256] for fact in facts.source_facts
        ],
        "evaluated_candidate_count": facts.evaluated_candidate_count,
        "candidates": [
            _oracle_candidate_payload(candidate) for candidate in facts.candidates
        ],
    }
    return sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def test_direct_construction_is_structurally_valid_but_never_genuine():
    production = _produce_specs()
    facts = production.fact_set
    # A directly constructed equal-semantics fact set constructs,
    # equals, and hashes like the genuine one — the capability is
    # excluded from equality — but c2a rejects it before routing.
    direct = DailyReviewPrepareFactSet(
        contract_version=facts.contract_version,
        occurrence_id=facts.occurrence_id,
        parent_job_fingerprint=facts.parent_job_fingerprint,
        intent_checkpoint_id=facts.intent_checkpoint_id,
        intent_fingerprint=facts.intent_fingerprint,
        source_facts=facts.source_facts,
        evaluated_candidate_count=facts.evaluated_candidate_count,
        candidates=facts.candidates,
        fact_set_fingerprint=_oracle_fact_set_fingerprint(facts),
    )
    assert direct == facts
    assert hash(direct) == hash(facts)
    assert "_capability" not in repr(direct)
    assert "_capability" not in repr(facts)
    with pytest.raises(
        SidecarPrepareAssemblyRejection, match="not an exact genuine"
    ) as excinfo:
        _assemble(PrepareFactProductionResult(
            producer_contract_version=1,
            fact_set=direct,
            decision_sources=production.decision_sources,
            blind_packets=production.blind_packets,
            artifact_set_fingerprint=production.artifact_set_fingerprint,
        ))
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=direct,
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )
    # Duck types and subclasses never pass the request constructor.
    for hostile in (None, SimpleNamespace(), "facts"):
        with pytest.raises(ValueError):
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=hostile,
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )


def test_wrong_and_copied_capabilities_reject_before_routing():
    production = _produce_specs()
    genuine = production.fact_set
    # A lookalike capability object on an exact-class clone.
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=dataclasses.replace(genuine, _capability=SimpleNamespace()),
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )
    # A copied genuine capability from a second production of the same
    # scene: equal semantics, but bound to a different object.
    twin = _produce_specs().fact_set
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=dataclasses.replace(genuine, _capability=twin._capability),
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )
    # A capability of a semantically different production.
    other = _produce_specs(
        specs={"source-0": _suppressed_candidate("cand-1")}
    ).fact_set
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=dataclasses.replace(genuine, _capability=other._capability),
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )


def test_exact_class_clone_and_replace_with_the_genuine_capability_reject():
    production = _produce_specs()
    genuine = production.fact_set
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=dataclasses.replace(genuine),
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=DailyReviewPrepareFactSet(
                    contract_version=genuine.contract_version,
                    occurrence_id=genuine.occurrence_id,
                    parent_job_fingerprint=genuine.parent_job_fingerprint,
                    intent_checkpoint_id=genuine.intent_checkpoint_id,
                    intent_fingerprint=genuine.intent_fingerprint,
                    source_facts=genuine.source_facts,
                    evaluated_candidate_count=genuine.evaluated_candidate_count,
                    candidates=genuine.candidates,
                    fact_set_fingerprint=genuine.fact_set_fingerprint,
                    _capability=genuine._capability,
                ),
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )
    # The one original object keeps validating; a fresh genuine twin
    # validates too.
    producer_module._validate_genuine_prepare_fact_set(genuine)
    twin = _produce_specs().fact_set
    producer_module._validate_genuine_prepare_fact_set(twin)


def test_reflective_mutation_fails_before_routing():
    production = _produce_specs()
    genuine = production.fact_set
    # Supported mutation APIs reject on the frozen value itself.
    with pytest.raises((AttributeError, TypeError, ValueError)):
        genuine.candidates = ()
    # Reflective mutation bypasses frozen slots but can never pass the
    # capability snapshot recheck at the c2a handoff.
    object.__setattr__(genuine, "evaluated_candidate_count", 0)
    with pytest.raises(SidecarPrepareAssemblyRejection, match="not an exact genuine"):
        assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=1,
                occurrence=_occurrence(),
                facts=genuine,
                expected_attempt_count=1,
                occurred_at=NOW + timedelta(minutes=8),
                claim_token=SENTINEL_CLAIM,
                code_revision=CODE_REVISION,
            )
        )
    object.__setattr__(genuine, "evaluated_candidate_count", 1)
    producer_module._validate_genuine_prepare_fact_set(genuine)
    # The capability is immutable under supported operations.
    with pytest.raises((AttributeError, TypeError, ValueError)):
        genuine._capability._candidates = ()
    with pytest.raises((AttributeError, TypeError, ValueError)):
        del genuine._capability._candidates


def test_capability_is_excluded_from_equality_repr_and_fingerprints():
    first = _produce_specs()
    second = _produce_specs()
    assert first.fact_set == second.fact_set
    assert hash(first.fact_set) == hash(second.fact_set)
    assert repr(first.fact_set) == repr(second.fact_set)
    assert "_capability" not in repr(first.fact_set)
    assert first.artifact_set_fingerprint == second.artifact_set_fingerprint
    fingerprint_payload = producer_module._fact_set_payload
    assert "capability" not in fingerprint_payload(first.fact_set).__str__()


# -- matrix 12: fixed A/B packet order and role-bound digests ------------------------


def test_packet_order_is_fixed_and_role_bound_digests_stay_distinct():
    production = _produce_specs(
        specs={
            "source-0": _ready_candidate("cand-1"),
            "source-1": _ready_candidate("cand-2", ordinal=1),
        }
    )
    assert [packet.role for packet in production.blind_packets] == [
        AgentRole.DAILY_REVIEW_JUDGE_A,
        AgentRole.DAILY_REVIEW_JUDGE_B,
        AgentRole.DAILY_REVIEW_JUDGE_A,
        AgentRole.DAILY_REVIEW_JUDGE_B,
    ]
    first_a, first_b, second_a, second_b = production.blind_packets
    # Role is inside the packet bytes: A and B digests differ even for
    # equal research content.
    assert first_a.sha256 != first_b.sha256
    # Candidate identity is inside the packet bytes: equal research
    # across candidates still cannot collide.
    assert first_a.sha256 != second_a.sha256
    assert first_b.sha256 != second_b.sha256
    assert len({p.sha256 for p in production.blind_packets}) == 4
    for packet in production.blind_packets:
        document = json.loads(packet.content_bytes)
        assert document["$schema"] == producer_module._BLIND_PACKET_SCHEMA
        assert document["role"] == packet.role.value
        assert document["decision_cutoff"] == CUTOFF_TEXT
        assert document["source_sha256"] == packet.source_sha256
        assert sha256(packet.content_bytes).hexdigest() == packet.sha256


def test_non_ready_and_zero_candidate_productions_mint_no_packets():
    for specs in (
        {"source-0": _suppressed_candidate("cand-1")},
        {"source-0": _ready_candidate(research={"evidence": []})},
        {"source-0": None, "source-1": None},
    ):
        production = _produce_specs(specs=specs)
        assert production.blind_packets == ()
        assert all(
            not candidate.blind_packets
            for candidate in production.fact_set.candidates
        )


# -- matrix 13: secret safety and suppressed chains ---------------------------------


def test_rejection_texts_are_fixed_categories_without_interpolation():
    occurrence = _occurrence()
    secret_envelope = _envelope("source-0", None)
    secret_envelope["occurrence_id"] = "s3cr3t-scene"
    capture = _captured("source-0", secret_envelope)
    with pytest.raises(SidecarPrepareFactProductionRejection) as excinfo:
        _produce(occurrence, (capture,))
    message = str(excinfo.value)
    assert message == (
        "the captured envelope must bind the exact source and durable prepare scene"
    )
    assert "s3cr3t-scene" not in message
    assert capture.content_bytes.decode("utf-8") not in message
    assert sha256(capture.content_bytes).hexdigest() not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
    # Every typed rejection category is one of the frozen texts.
    frozen = {
        producer_module._NOT_REQUEST_TEXT,
        producer_module._PREFIX_TEXT,
        producer_module._DUPLICATE_INVENTORY_ID_TEXT,
        producer_module._DUPLICATE_CAPTURE_ID_TEXT,
        producer_module._DUPLICATE_EXPECTED_DIGEST_TEXT,
        producer_module._CAPTURE_OUTSIDE_INVENTORY_TEXT,
        producer_module._INCOMPLETE_COVERAGE_TEXT,
        producer_module._DIGEST_AUTHENTICATION_TEXT,
        producer_module._CAPTURE_SHAPE_TEXT,
        producer_module._SCENE_BINDING_TEXT,
        producer_module._CANDIDATE_SHAPE_TEXT,
        producer_module._CANDIDATE_NAMESPACE_TEXT,
        producer_module._ORDINAL_TEXT,
        producer_module._HINDSIGHT_TEXT,
        producer_module._RESEARCH_FIELD_TEXT,
        producer_module._READY_DEADLINE_TEXT,
        producer_module._NON_FINITE_TEXT,
    }
    assert all(text == text.strip() for text in frozen)
    for text in frozen:
        assert "{" not in text and "}" not in text


def test_repr_never_shows_bytes_tokens_or_raw_captures():
    production = _produce_specs()
    capture_digest = sha256(
        _capture_bytes(_scene_envelope(_occurrence(), "source-0", _ready_candidate()))
    ).hexdigest()
    for value in (
        production,
        production.decision_sources[0],
        production.blind_packets[0],
    ):
        rendering = repr(value)
        assert "content_bytes" not in rendering
        assert SENTINEL_CLAIM not in rendering
        assert "fixture claim" not in rendering
        assert "https://example.test" not in rendering
        assert capture_digest not in rendering
    request_repr = repr(
        ProduceDailyReviewPrepareFactsRequest(
            producer_contract_version=1,
            occurrence=_occurrence(),
            source_inventory=production.fact_set.source_facts and (
                _entry_for(
                    _captured(
                        "source-0",
                        _scene_envelope(_occurrence(), "source-0", None),
                    )
                ),
            ),
            captures=(
                _captured(
                    "source-0", _scene_envelope(_occurrence(), "source-0", None)
                ),
            ),
        )
    )
    assert "fixture claim" not in request_repr


def test_public_surface_exports_exactly_the_frozen_names():
    import trader.application as package

    for name in (
        "DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION",
        "DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA",
        "PrepareSourceInventoryEntry",
        "PrepareCapturedSource",
        "ProduceDailyReviewPrepareFactsRequest",
        "PrepareDecisionSourceArtifact",
        "PrepareBlindPacketArtifact",
        "PrepareFactProductionResult",
        "SidecarPrepareFactProductionRejection",
        "produce_daily_review_prepare_facts",
    ):
        assert name in package.__all__, name
        assert getattr(package, name) is getattr(producer_module, name)
    # The private handoff is not exported anywhere.
    assert "_validate_genuine_prepare_fact_set" not in package.__all__
    assert not hasattr(package, "_validate_genuine_prepare_fact_set")
    assert not hasattr(package, "_PrepareFactCapability")
    # No protocol, service, adapter, or runtime surface is added.
    for later_surface in (
        "SidecarPrepareFactProductionPort",
        "SidecarPrepareFactProducerService",
        "SidecarPrepareFactProductionStore",
    ):
        assert not hasattr(package, later_surface)


# -- matrix 14: AST/import/API guards ------------------------------------------------


_ALLOWED_IMPORT_ROOTS = {
    "json",
    "math",
    "re",
    "dataclasses",
    "datetime",
    "hashlib",
    "typing",
    "trader.agents",
    "trader.jobs",
    "trader.jobs.daily_review_sidecar",
    "trader.application.sidecar_prepare_assembler",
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
    source = Path(producer_module.__file__)
    assert _import_roots(source) <= _ALLOWED_IMPORT_ROOTS


def test_no_persistence_io_runtime_or_authority_surface_exists():
    source = Path(producer_module.__file__).read_text(encoding="utf-8")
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
    tree = ast.parse(Path(producer_module.__file__).read_text(encoding="utf-8"))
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
        "collect",
        "finalize",
        "finalization",
        "persist",
        "persistence",
        "fairness",
        "capacity",
        "delivery",
        "product_control",
        "reconcile_adjudication",
        "complete",
        "completion",
        "proof",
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


def test_derived_artifact_constructors_recompute_and_verify_hashes():
    production = _produce_specs()
    source = production.decision_sources[0]
    packet = production.blind_packets[0]
    with pytest.raises(ValueError, match="digest of the decision-source bytes"):
        dataclasses.replace(source, sha256="0" * 64)
    with pytest.raises(ValueError, match="exact bytes"):
        dataclasses.replace(source, content_bytes=bytearray(b"x"))
    with pytest.raises(ValueError, match="digest of the blind-packet bytes"):
        dataclasses.replace(packet, sha256="0" * 64)
    with pytest.raises(ValueError, match="AgentRole"):
        dataclasses.replace(packet, role="daily_review.judge_a")
    with pytest.raises(ValueError, match="UTC-aware"):
        dataclasses.replace(packet, decision_cutoff=CUTOFF.replace(tzinfo=None))
    with pytest.raises(ValueError, match="bounded non-empty text"):
        dataclasses.replace(packet, candidate_id=" ")
