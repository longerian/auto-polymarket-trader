"""Focused V3-04V3d4c5b source-bound task-binding evidence tests.

Adversarial coverage for the frozen ADR
``docs/architecture/2026-10-21-v3-04v3d4c5b-task-binding-evidence-adr.md``
(acceptance criteria 1-5), hermetic under ``tmp_path`` isolated V3
stores only:

1. the genuine c2a assembly result carries one immutable versioned
   evidence batch derived from the exact original routed task objects —
   every manifest task, its original subject/ordered input refs,
   creation/cutoff/deadline, invocation provenance, route identity,
   and the existing task-spec digest, with the batch's canonical
   bytes/digest binding the exact work plan and manifest;
2. the evidence acceptance commits the first manifest acceptance and
   the complete evidence batch atomically under one transaction after
   the unchanged C1 fences, rolls back both on any failure, and
   replays exactly only when both facts exist and strictly verify;
3. a manifest that already exists without this evidence generation —
   the legacy manifest-only path — rejects without backfill, on both
   the write and the read edge;
4. strict decoding revalidates schema/version, canonical encoding,
   digest, task count, unique ids, fixed Judge A/B order, input-ref
   order, UTC timestamps, route identity, and the original task-spec
   digest recomputed over the exact stored values, and every tampered
   row fails closed with the typed fixed-secret-safe corruption;
5. the one application publication service accepts only an exact
   genuine assembly result and resolves an unknown store outcome only
   when one strict read proves both the exact manifest and the exact
   complete evidence batch;
6. the read-only lineage verifier proves the manifest binding and the
   d4c2/d3b unit association wherever those contracts carry the link
   and names the exact missing association when one is absent.

The full downstream publication-verified lineage (d4b2b2b over the
private child-input root) is POSIX-only and lives in the focused
lineage suite; everything here runs on every platform. No test reads,
moves, renames, replaces, or mutates ``data/`` or ``data/trader.db``,
and no provider, credential, network, Agent backend, subprocess, or
production artifact is contacted.
"""

import dataclasses
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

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
from trader.application import sidecar_prepare_assembler as assembler_module
from trader.jobs import (
    DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION,
    SIDECAR_PREPARE_JUDGE_A_ROLE,
    SIDECAR_PREPARE_JUDGE_B_ROLE,
    SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA,
    AcceptSidecarPrepareManifestCommand,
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
    SidecarPrepareTaskBindingEvidence,
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskInputRef,
    build_sidecar_prepare_task_binding_evidence,
    derive_sidecar_prepare_task_binding_evidence_id,
    sidecar_prepare_task_binding_evidence_payload_json,
    sidecar_prepare_task_spec_sha256,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    SidecarPrepareManifestConflict,
    SidecarPrepareManifestRejection,
    SidecarPrepareTaskBindingEvidenceConflict,
    SidecarPrepareTaskBindingEvidenceCorruption,
    SidecarPrepareTaskBindingEvidenceRejection,
    SidecarStoreError,
)
from trader.persistence.schema import V3_LEDGER_HISTORY, V3_SCHEMA_VERSION

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
CLAIMED_AT = NOW + timedelta(minutes=6)
INTENT_AT = NOW + timedelta(minutes=7)
ACCEPT_AT = NOW + timedelta(minutes=8)
CUTOFF = NOW + timedelta(hours=2)
LEASE_UNTIL = NOW + timedelta(hours=1)
DEADLINE = NOW + timedelta(hours=4)

SENTINEL_TOKEN = "s3cr3t-SENTINEL-zzz"
OWNER = ("worker-a", SENTINEL_TOKEN)
CODE_REVISION = "d" * 40
OCCURRENCE_ID = "occ-dr-1"
JOB_ID = "job-dr-1"
SHA_A = "a" * 64
SHA_B = "b" * 64


# -- durable scene builders (mirrors of the frozen C1 fixtures) ----------------


def _open(tmp_path, name: str = "evidence.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _sidecar_job() -> DomainJob:
    return DomainJob(
        identity=JobIdentity(
            job_id=JOB_ID,
            job_type="daily_review.sidecar",
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=OCCURRENCE_ID,
            idempotency_key="idem-job-dr-1",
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


def _running_owner(store: CandidateStore) -> None:
    repo = store.job_repository()
    repo.apply_transition(
        JOB_ID,
        JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key="claim-1",
            expected_attempt_count=0,
            occurred_at=CLAIMED_AT,
            lease_owner=OWNER[0],
            claim_token=OWNER[1],
            lease_until=LEASE_UNTIL,
        ),
    )
    repo.apply_transition(
        JOB_ID,
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-1",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=OWNER[1],
        ),
    )


def _intent_command() -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=OCCURRENCE_ID,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="pi-1",
        operation_key="op-prepare",
        expected_attempt_count=1,
        occurred_at=INTENT_AT,
        claim_token=OWNER[1],
        predecessor_checkpoint_id=None,
        evidence=(SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_B),),
    )


class _Scene:
    """One registered, running sidecar occurrence with its intent row."""

    def __init__(self, tmp_path, name: str = "evidence.db") -> None:
        self.path = tmp_path / name
        self.store = _open(tmp_path, name)
        self.job = _sidecar_job()
        self.store.job_repository().create(self.job)
        self.repository = self.store.sidecar_repository()
        self.repository.register(self.job)
        _running_owner(self.store)
        self.intent = self.repository.append_checkpoint(_intent_command())
        self.occurrence = self.repository.get(OCCURRENCE_ID)

    def close(self) -> None:
        self.store.close()

    def __enter__(self) -> "_Scene":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


def _facts(occurrence, candidate_ids: list[str]):
    from trader.application import DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA

    intent = occurrence.checkpoints[0]
    captures = []
    inventory = []
    for ordinal, candidate_id in enumerate(candidate_ids):
        source_id = f"source-{ordinal}"
        envelope = {
            "$schema": DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
            "source_id": source_id,
            "occurrence_id": occurrence.occurrence_id,
            "parent_job_fingerprint": occurrence.parent_job_fingerprint,
            "intent_checkpoint_id": intent.checkpoint_id,
            "intent_fingerprint": intent.semantic_fingerprint,
            "candidate": {
                "ordinal": ordinal,
                "candidate_id": candidate_id,
                "terminally_suppressed": False,
                "decision_cutoff": CUTOFF.isoformat(),
                "deadline": DEADLINE.isoformat(),
                "research": {
                    "ranking": "home",
                    "confidence": "medium",
                    "evidence": [
                        {
                            "claim": "fixture claim",
                            "source_url": "https://example.test/report",
                            "source_name": "Fixture Wire",
                            "published_at": (CUTOFF - timedelta(hours=1)).isoformat(),
                            "supports": "home",
                        }
                    ],
                },
            },
        }
        content = json.dumps(
            envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        captures.append(
            PrepareCapturedSource(source_id=source_id, content_bytes=content)
        )
        inventory.append(
            PrepareSourceInventoryEntry(
                source_id=source_id, captured_sha256=sha256(content).hexdigest()
            )
        )
    return produce_daily_review_prepare_facts(
        ProduceDailyReviewPrepareFactsRequest(
            producer_contract_version=(
                DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
            ),
            occurrence=occurrence,
            source_inventory=tuple(inventory),
            captures=tuple(captures),
        )
    ).fact_set


def _genuine_result(scene: _Scene, candidate_ids: list[str] | None = None):
    if candidate_ids is None:
        candidate_ids = ["cand-1"]
    return assemble_sidecar_prepare_manifest(
        AssembleSidecarPrepareManifestRequest(
            assembler_contract_version=(
                DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
            ),
            occurrence=scene.occurrence,
            facts=_facts(scene.occurrence, candidate_ids),
            expected_attempt_count=1,
            occurred_at=ACCEPT_AT,
            claim_token=OWNER[1],
            code_revision=CODE_REVISION,
        )
    )


def _accept_with_evidence(scene: _Scene, result):
    return scene.repository.accept_prepare_manifest_with_task_binding_evidence(
        result.accept_command, result.task_binding_evidence
    )


def _task_fields(task):
    return dataclasses.fields(task)


def _evidence_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT evidence_id, occurrence_id, manifest_id, "
                "evidence_schema_version, evidence_fingerprint, task_count "
                "FROM daily_review_sidecar_prepare_task_binding_evidence"
            )
        ]
    finally:
        conn.close()


def _manifest_count(path: Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(
            conn.execute(
                "SELECT count(*) FROM daily_review_sidecar_prepare_manifests"
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _mutate(path: Path, *statements: object) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            if isinstance(statement, tuple):
                sql, params = statement
                conn.execute(sql, params)
            else:
                conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


# -- matrix 1: the evidence value and its single-sourced digest ----------------


def test_genuine_result_carries_complete_evidence_matching_manifest(tmp_path):
    with _Scene(tmp_path, "carry.db") as scene:
        result = _genuine_result(scene, ["cand-1", "cand-2"])
        manifest = result.manifest
        evidence = result.task_binding_evidence

        assert type(evidence) is SidecarPrepareTaskBindingEvidenceBatch
        assert evidence.evidence_schema_version == (
            DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION
        )
        assert evidence.occurrence_id == manifest.occurrence_id
        assert evidence.intent_checkpoint_id == manifest.intent_checkpoint_id
        assert evidence.intent_fingerprint == manifest.intent_fingerprint
        assert evidence.manifest_id == manifest.manifest_id
        assert evidence.manifest_fingerprint == manifest.manifest_fingerprint
        assert evidence.work_plan_id == manifest.work_plan.plan_id
        assert evidence.work_plan_sha256 == manifest.work_plan.sha256
        assert evidence.task_count == 4 == len(evidence.tasks)

        # Deterministic canonical bytes and content-addressed identity.
        payload = sidecar_prepare_task_binding_evidence_payload_json(evidence)
        assert evidence.evidence_fingerprint == sha256(
            payload.encode("utf-8")
        ).hexdigest()
        assert evidence.evidence_id == (
            derive_sidecar_prepare_task_binding_evidence_id(
                evidence.occurrence_id, evidence.evidence_fingerprint
            )
        )
        assert json.loads(payload)["$schema"] == (
            SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA
        )

        # One evidence task per manifest task, fixed Judge A/B order per
        # work item, and exact agreement on every field both carry.
        manifest_tasks = [
            (item.work_item_id, task)
            for item in manifest.work_items
            for task in item.tasks
        ]
        assert len(manifest_tasks) == len(evidence.tasks)
        work_item_ordinals = sorted(
            {task.work_item_ordinal for task in evidence.tasks}
        )
        assert work_item_ordinals == [1, 2]
        for evidence_task, (work_item_id, task) in zip(
            evidence.tasks, manifest_tasks
        ):
            assert type(evidence_task) is SidecarPrepareTaskBindingEvidence
            assert evidence_task.work_item_id == work_item_id
            assert evidence_task.task_id == task.task_id
            assert evidence_task.task_spec_sha256 == task.task_spec_sha256
            assert evidence_task.route_id == task.route.route_id
            assert evidence_task.route_fingerprint == task.route.route_fingerprint
            assert evidence_task.blind_packet_id == task.blind_packet.blind_packet_id
            assert evidence_task.blind_packet_sha256 == task.blind_packet.sha256
            assert evidence_task.candidate_id
            assert evidence_task.source_sha256 in {
                item.sha256 for item in manifest.inputs
            }
            assert evidence_task.code_revision == CODE_REVISION
            assert evidence_task.invocation_id
            assert evidence_task.subject_id
            assert evidence_task.created_at == evidence_task.created_at
            assert type(evidence_task.input_refs) is tuple
            refs = [ref.ref for ref in evidence_task.input_refs]
            assert len(refs) == len(set(refs)) >= 1
            assert all(
                type(ref) is SidecarPrepareTaskInputRef
                for ref in evidence_task.input_refs
            )
            # The original task-spec digest recomputes exactly from the
            # evidence fields and the registered route fingerprint.
            assert evidence_task.task_spec_sha256 == sidecar_prepare_task_spec_sha256(
                task_id=evidence_task.task_id,
                subject_id=evidence_task.subject_id,
                input_refs=tuple(
                    (ref.ref, ref.sha256) for ref in evidence_task.input_refs
                ),
                created_at=evidence_task.created_at,
                decision_cutoff=evidence_task.decision_cutoff,
                deadline=evidence_task.deadline,
                invocation_id=evidence_task.invocation_id,
                code_revision=evidence_task.code_revision,
                route_fingerprint=evidence_task.route_fingerprint,
            )
        for index in (0, 2):
            assert evidence.tasks[index].role == SIDECAR_PREPARE_JUDGE_A_ROLE
            assert evidence.tasks[index + 1].role == SIDECAR_PREPARE_JUDGE_B_ROLE
            first, second = evidence.tasks[index : index + 2]
            assert first.work_item_id == second.work_item_id
        assert len({task.task_id for task in evidence.tasks}) == 4
        assert len({task.blind_packet_sha256 for task in evidence.tasks}) == 4


def test_evidence_value_rejects_forged_and_tampered_semantics(tmp_path):
    with _Scene(tmp_path, "forge.db") as scene:
        result = _genuine_result(scene)
        evidence = result.task_binding_evidence
        genuine = evidence.tasks[0]

        def rebuild(**overrides):
            fields = {
                field.name: getattr(genuine, field.name)
                for field in dataclasses.fields(genuine)
            }
            fields.update(overrides)
            rebuilt_first = SidecarPrepareTaskBindingEvidence(**fields)
            return build_sidecar_prepare_task_binding_evidence(
                evidence_schema_version=evidence.evidence_schema_version,
                occurrence_id=evidence.occurrence_id,
                intent_checkpoint_id=evidence.intent_checkpoint_id,
                intent_fingerprint=evidence.intent_fingerprint,
                manifest_id=evidence.manifest_id,
                manifest_fingerprint=evidence.manifest_fingerprint,
                work_plan_id=evidence.work_plan_id,
                work_plan_sha256=evidence.work_plan_sha256,
                tasks=(rebuilt_first, evidence.tasks[1]),
            )

        # The exact original semantics reconstruct; a substituted
        # subject breaks the committed task-spec digest and rejects.
        assert rebuild().tasks[0] == genuine
        with pytest.raises(ValueError):
            rebuild(subject_id=genuine.subject_id[:-1] + "0")
        with pytest.raises(ValueError):
            rebuild(task_spec_sha256="0" * 64)
        with pytest.raises(ValueError):
            rebuild(route_id=genuine.route_id[:-1] + "0")
        with pytest.raises(ValueError):
            rebuild(blind_packet_id=genuine.blind_packet_id[:-1] + "0")
        with pytest.raises(ValueError):
            rebuild(role=SIDECAR_PREPARE_JUDGE_B_ROLE)
        with pytest.raises(ValueError):
            rebuild(input_refs=(genuine.input_refs[0], genuine.input_refs[0]))
        with pytest.raises(ValueError):
            rebuild(
                created_at=datetime(2026, 9, 24, 12, 0),
            )
        # The batch fingerprint is content addressing: a mismatched
        # declared digest never constructs.
        fields = {
            field: getattr(evidence, field)
            for field in (
                "evidence_schema_version",
                "occurrence_id",
                "intent_checkpoint_id",
                "intent_fingerprint",
                "manifest_id",
                "manifest_fingerprint",
                "work_plan_id",
                "work_plan_sha256",
                "tasks",
            )
        }
        with pytest.raises(ValueError):
            SidecarPrepareTaskBindingEvidenceBatch(
                **fields,
                evidence_fingerprint="0" * 64,
                evidence_id=evidence.evidence_id,
            )


def test_tampered_result_evidence_fails_genuine_validation(tmp_path):
    with _Scene(tmp_path, "tamper-result.db") as scene:
        result = _genuine_result(scene)
        object.__setattr__(
            result,
            "task_binding_evidence",
            _genuine_result(scene).task_binding_evidence,
        )
        with pytest.raises(assembler_module.SidecarPrepareAssemblyRejection):
            assembler_module._validate_genuine_prepare_assembly_result(result)


# -- matrix 2/3: atomic first acceptance, replay, and legacy rejection ---------


def test_first_acceptance_commits_manifest_and_evidence_atomically(tmp_path):
    name = "atomic.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        record = _accept_with_evidence(scene, result)

        assert record.evidence == result.task_binding_evidence
        assert record.manifest == result.manifest
        assert record.authorized_attempt_count == 1
        assert record.accepted_at == ACCEPT_AT
        assert record.recorded_at >= record.accepted_at
        assert _manifest_count(scene.path) == 1
        assert len(_evidence_rows(scene.path)) == 1
        # The manifest-only read API stays unchanged and valid.
        manifest_record = scene.repository.get_prepare_manifest(OCCURRENCE_ID)
        assert manifest_record.manifest == result.manifest

    with _open(tmp_path, name) as reopened:
        reread = reopened.sidecar_repository().get_prepare_task_binding_evidence(
            OCCURRENCE_ID
        )
        assert reread == record


def test_evidence_failure_rolls_back_the_manifest_row(tmp_path, monkeypatch):
    from trader.persistence import sidecar_repository as repository_module

    with _Scene(tmp_path, "rollback.db") as scene:
        result = _genuine_result(scene)
        real_decode = (
            repository_module.decode_sidecar_prepare_task_binding_evidence_row
        )
        calls = {"count": 0}

        def poisoned(row):
            calls["count"] += 1
            if calls["count"] == 1:
                raise ValueError("injected post-insert decode failure")
            return real_decode(row)

        monkeypatch.setattr(
            repository_module,
            "decode_sidecar_prepare_task_binding_evidence_row",
            poisoned,
        )
        with pytest.raises(SidecarStoreError):
            _accept_with_evidence(scene, result)
        monkeypatch.undo()
        assert _manifest_count(scene.path) == 0
        assert _evidence_rows(scene.path) == []
        # The scene is still healthy for a fresh exact acceptance.
        record = _accept_with_evidence(scene, result)
        assert record.evidence == result.task_binding_evidence


def test_exact_retry_replays_both_facts_without_ownership(tmp_path):
    from trader.jobs import SidecarPrepareTaskBindingEvidence as _Evidence
    from trader.jobs import build_sidecar_prepare_task_binding_evidence

    with _Scene(tmp_path, "retry.db") as scene:
        result = _genuine_result(scene)
        first = _accept_with_evidence(scene, result)
        # Reclaim rotates ownership after the original acceptance; the
        # exact retry still replays the original rows read-only.
        scene.store.job_repository().apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-1",
                expected_attempt_count=1,
                occurred_at=LEASE_UNTIL + timedelta(minutes=1),
                lease_owner="worker-b",
                claim_token="token-b",
                lease_until=LEASE_UNTIL + timedelta(hours=1),
            ),
        )
        stale = _accept_with_evidence(scene, result)
        assert stale == first
        assert _manifest_count(scene.path) == 1
        assert len(_evidence_rows(scene.path)) == 1
        # Changed manifest semantics under the same occurrence is the
        # unchanged C1 typed conflict, never an adoption.
        other = _genuine_result(scene, ["cand-2"])
        with pytest.raises(SidecarPrepareManifestConflict):
            scene.repository.accept_prepare_manifest_with_task_binding_evidence(
                other.accept_command, other.task_binding_evidence
            )
        # The exact manifest with a different evidence batch is the
        # evidence conflict: nothing is adopted or completed.
        stored = first.evidence
        genuine_task = stored.tasks[0]
        tampered_task = _Evidence(
            **{
                **{
                    field.name: getattr(genuine_task, field.name)
                    for field in _task_fields(genuine_task)
                },
                "candidate_id": "cand-forged",
            }
        )
        divergent = build_sidecar_prepare_task_binding_evidence(
            evidence_schema_version=stored.evidence_schema_version,
            occurrence_id=stored.occurrence_id,
            intent_checkpoint_id=stored.intent_checkpoint_id,
            intent_fingerprint=stored.intent_fingerprint,
            manifest_id=stored.manifest_id,
            manifest_fingerprint=stored.manifest_fingerprint,
            work_plan_id=stored.work_plan_id,
            work_plan_sha256=stored.work_plan_sha256,
            tasks=(tampered_task,) + stored.tasks[1:],
        )
        with pytest.raises(SidecarPrepareTaskBindingEvidenceConflict):
            scene.repository.accept_prepare_manifest_with_task_binding_evidence(
                result.accept_command, divergent
            )
        assert _manifest_count(scene.path) == 1
        assert len(_evidence_rows(scene.path)) == 1


def test_legacy_manifest_only_row_rejects_without_backfill(tmp_path):
    with _Scene(tmp_path, "legacy.db") as scene:
        result = _genuine_result(scene)
        # The pre-existing manifest-only C1 path stays unchanged.
        scene.repository.accept_prepare_manifest(result.accept_command)
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection):
            _accept_with_evidence(scene, result)
        # No evidence row is ever backfilled.
        assert _evidence_rows(scene.path) == []
        # The strict read edge fails closed on the legacy row too.
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection):
            scene.repository.get_prepare_task_binding_evidence(OCCURRENCE_ID)
        # The unchanged manifest-only API still replays.
        replay = scene.repository.accept_prepare_manifest(result.accept_command)
        assert replay.manifest == result.manifest


def test_new_path_enforces_the_same_c1_ownership_fences(tmp_path):
    with _Scene(tmp_path, "fences.db") as scene:
        result = _genuine_result(scene)
        command = AcceptSidecarPrepareManifestCommand(
            occurrence_id=result.accept_command.occurrence_id,
            expected_attempt_count=result.accept_command.expected_attempt_count,
            occurred_at=result.accept_command.occurred_at,
            claim_token="wrong-token-entirely",
            manifest=result.accept_command.manifest,
        )
        with pytest.raises(SidecarPrepareManifestRejection):
            scene.repository.accept_prepare_manifest_with_task_binding_evidence(
                command, result.task_binding_evidence
            )
        assert _manifest_count(scene.path) == 0
        assert _evidence_rows(scene.path) == []


def test_strict_read_absent_manifest_is_none_and_writes_nothing(tmp_path):
    with _Scene(tmp_path, "absent.db") as scene:
        assert (
            scene.repository.get_prepare_task_binding_evidence(OCCURRENCE_ID) is None
        )
        assert _manifest_count(scene.path) == 0
        assert _evidence_rows(scene.path) == []


# -- matrix 4: strict decoding fails closed on tampered rows -------------------


def _committed(tmp_path, name: str):
    scene = _Scene(tmp_path, name)
    result = _genuine_result(scene)
    record = _accept_with_evidence(scene, result)
    return scene, result, record


def test_tampered_payload_fails_closed(tmp_path):
    with _Scene(tmp_path, "tamper-payload.db") as scene:
        result = _genuine_result(scene)
        _accept_with_evidence(scene, result)
        evidence = result.task_binding_evidence
        payload = json.loads(
            sidecar_prepare_task_binding_evidence_payload_json(evidence)
        )
        payload["tasks"][0]["subject_id"] = "drspst_forged"
        _mutate(
            scene.path,
            (
                "UPDATE daily_review_sidecar_prepare_task_binding_evidence "
                "SET payload_json = ?",
                (json.dumps(payload, sort_keys=True, separators=(",", ":")),),
            ),
        )
    with _open(tmp_path, "tamper-payload.db") as reopened:
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            reopened.sidecar_repository().get_prepare_task_binding_evidence(
                OCCURRENCE_ID
            )


def test_tampered_redundant_columns_fail_closed(tmp_path):
    for column, value in (
        ("evidence_fingerprint", "0" * 64),
        ("task_count", 0),
        ("work_plan_sha256", "0" * 64),
        ("manifest_id", "drspm_" + "0" * 64),
    ):
        with _Scene(tmp_path, f"tamper-{column}.db") as scene:
            result = _genuine_result(scene)
            _accept_with_evidence(scene, result)
            _mutate(
                scene.path,
                (
                    "UPDATE daily_review_sidecar_prepare_task_binding_evidence "
                    f"SET {column} = ?",
                    (value,),
                ),
            )
            scene.store.close()
        with _open(tmp_path, f"tamper-{column}.db") as reopened:
            with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
                reopened.sidecar_repository().get_prepare_task_binding_evidence(
                    OCCURRENCE_ID
                )


# -- matrix 5: the application publication service ----------------------------


class _HookPort:
    """Test-only port wrapper delegating to the real repository."""

    def __init__(self, repository, accept_wrapper=None) -> None:
        self._repository = repository
        self._accept_wrapper = accept_wrapper
        self.get_calls = 0
        self.accept_calls = 0
        self.read_calls = 0

    def get(self, occurrence_id: str):
        self.get_calls += 1
        return self._repository.get(occurrence_id)

    def accept_prepare_manifest_with_task_binding_evidence(self, command, evidence):
        self.accept_calls += 1
        if self._accept_wrapper is not None:
            return self._accept_wrapper(
                self._repository, command, evidence
            )
        return (
            self._repository.accept_prepare_manifest_with_task_binding_evidence(
                command, evidence
            )
        )

    def get_prepare_task_binding_evidence(self, occurrence_id: str):
        self.read_calls += 1
        return self._repository.get_prepare_task_binding_evidence(occurrence_id)


def test_service_publishes_once_and_returns_the_exact_record(tmp_path):
    from trader.application.sidecar_prepare_evidence_publication import (
        SidecarPrepareEvidencePublicationService,
    )

    with _Scene(tmp_path, "service.db") as scene:
        result = _genuine_result(scene)
        port = _HookPort(scene.repository)
        record = (
            SidecarPrepareEvidencePublicationService(port)
            .publish_prepare_with_task_binding_evidence(result)
        )
        assert record.evidence == result.task_binding_evidence
        assert record.manifest == result.manifest
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert port.read_calls == 0


def test_service_resolves_unknown_commit_only_with_both_facts(tmp_path):
    from trader.application.sidecar_prepare_evidence_publication import (
        SidecarPrepareEvidenceCommitUnknown,
        SidecarPrepareEvidencePublicationService,
    )

    with _Scene(tmp_path, "unknown.db") as scene:
        result = _genuine_result(scene)

        def committed_but_unknown(repository, command, evidence):
            repository.accept_prepare_manifest_with_task_binding_evidence(
                command, evidence
            )
            raise SidecarStoreError("injected unknown commit outcome")

        port = _HookPort(scene.repository, accept_wrapper=committed_but_unknown)
        record = (
            SidecarPrepareEvidencePublicationService(port)
            .publish_prepare_with_task_binding_evidence(result)
        )
        assert record.evidence == result.task_binding_evidence
        assert port.read_calls == 1

    with _Scene(tmp_path, "unknown-fail.db") as scene:
        result = _genuine_result(scene)
        # The manifest exists (legacy path) but the evidence batch does
        # not: the unknown outcome never resolves as success.
        scene.repository.accept_prepare_manifest(result.accept_command)

        def failing_accept(repository, command, evidence):
            raise SidecarStoreError("injected pre-commit failure")

        port = _HookPort(scene.repository, accept_wrapper=failing_accept)
        with pytest.raises(SidecarPrepareEvidenceCommitUnknown):
            SidecarPrepareEvidencePublicationService(
                port
            ).publish_prepare_with_task_binding_evidence(result)


def test_service_rejects_non_genuine_results_before_any_port_call(tmp_path):
    from trader.application.sidecar_prepare_evidence_publication import (
        SidecarPrepareEvidencePublicationService,
    )

    with _Scene(tmp_path, "nongenuine.db") as scene:
        result = _genuine_result(scene)
        object.__setattr__(
            result, "work_plan_bytes", result.work_plan_bytes + b"x"
        )
        port = _HookPort(scene.repository)
        with pytest.raises(assembler_module.SidecarPrepareAssemblyRejection):
            SidecarPrepareEvidencePublicationService(
                port
            ).publish_prepare_with_task_binding_evidence(result)
        assert port.get_calls == 0
        assert port.accept_calls == 0


# -- matrix 6: schema generation and migration ---------------------------------


def test_fresh_store_initializes_the_v15_generation(tmp_path):
    assert V3_SCHEMA_VERSION == 15
    assert V3_LEDGER_HISTORY[-1] == (
        15,
        "daily-review-sidecar-prepare-task-binding-evidence-v1",
    )
    with _open(tmp_path, "fresh.db"):
        conn = sqlite3.connect(str(tmp_path / "fresh.db"))
        try:
            rows = conn.execute(
                "SELECT version, name FROM v3_schema_migrations ORDER BY version"
            ).fetchall()
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        finally:
            conn.close()
        assert rows[-1] == (
            15,
            "daily-review-sidecar-prepare-task-binding-evidence-v1",
        )
        assert "daily_review_sidecar_prepare_task_binding_evidence" in tables


def test_exact_v14_store_upgrades_to_v15_with_zero_retroactive_rows(tmp_path):
    name = "upgrade.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        # The pre-evidence C1 acceptance is the supported prior path.
        scene.repository.accept_prepare_manifest(result.accept_command)
        scene.store.close()
        # Rewind the file to the exact supported prior generation.
        _mutate(
            tmp_path / name,
            "DROP TABLE daily_review_sidecar_prepare_task_binding_evidence",
            "DELETE FROM v3_schema_migrations WHERE version = 15",
        )
    with _open(tmp_path, name) as upgraded:
        repository = upgraded.sidecar_repository()
        # The legacy manifest row survives byte-for-byte and still
        # fails closed on the evidence edge; no evidence is inferred.
        assert _manifest_count(tmp_path / name) == 1
        assert _evidence_rows(tmp_path / name) == []
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection):
            repository.get_prepare_task_binding_evidence(OCCURRENCE_ID)
        # The manifest-only replay path still works after the upgrade.
        replay = repository.accept_prepare_manifest(result.accept_command)
        assert replay.manifest == result.manifest


# -- matrix 7: read-only downstream lineage (DB-provable links) -----------------


def test_lineage_verifier_names_missing_associations_exactly(tmp_path):
    from trader.application.sidecar_prepare_evidence_lineage import (
        verify_sidecar_prepare_task_binding_evidence_lineage,
    )

    # No manifest at all: the missing association is the PREPARE
    # manifest/evidence pair itself.
    with _Scene(tmp_path, "lineage-absent.db") as scene:
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection) as caught:
            verify_sidecar_prepare_task_binding_evidence_lineage(
                scene.store, OCCURRENCE_ID, root=tmp_path / "absent-root"
            )
        assert "prepare manifest" in str(caught.value)

    # Manifest + evidence exist but no child registration: the missing
    # association is the d4c2 registration batch.
    with _Scene(tmp_path, "lineage-unregistered.db") as scene:
        result = _genuine_result(scene)
        _accept_with_evidence(scene, result)
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection) as caught:
            verify_sidecar_prepare_task_binding_evidence_lineage(
                scene.store, OCCURRENCE_ID, root=tmp_path / "unregistered-root"
            )
        assert "registration" in str(caught.value)


def test_lineage_verifier_requires_the_publication_root(tmp_path):
    # ADR criterion 4 (Codex review finding): the d4b2b2b publication
    # proof is a required part of successful lineage verification —
    # a missing root can never return a verified record.
    import inspect

    from trader.application.sidecar_prepare_evidence_lineage import (
        verify_sidecar_prepare_task_binding_evidence_lineage,
    )

    signature = inspect.signature(
        verify_sidecar_prepare_task_binding_evidence_lineage
    )
    assert signature.parameters["root"].default is inspect.Parameter.empty
    with _Scene(tmp_path, "lineage-no-root.db") as scene:
        result = _genuine_result(scene)
        _accept_with_evidence(scene, result)
        with pytest.raises(TypeError, match="root"):
            verify_sidecar_prepare_task_binding_evidence_lineage(
                scene.store, OCCURRENCE_ID
            )


def _lineage_unit_payload(task, ordinal: int, semantic_sha256: str) -> bytes:
    """One well-formed d3b child-input payload for one evidence task."""

    return json.dumps(
        {
            "unit": {
                "ordinal": ordinal,
                "work_item_ordinal": task.work_item_ordinal,
                "task_ordinal": ordinal - (task.work_item_ordinal - 1) * 2,
                "work_item_id": task.work_item_id,
                "work_item_semantic_sha256": semantic_sha256,
                "task_id": task.task_id,
                "task_spec_sha256": task.task_spec_sha256,
                "route_id": task.route_id,
                "route_fingerprint": task.route_fingerprint,
                "blind_packet_id": task.blind_packet_id,
                "blind_packet_sha256": task.blind_packet_sha256,
                "unit_id": f"unit-{ordinal}",
            }
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _lineage_stub_store(scene: _Scene, rows: list):
    """One test-only store: real evidence reads, fabricated bindings."""

    from types import SimpleNamespace

    class _StubBindingRead:
        def read_structural_child_job_binding_rows(self, occurrence_id):
            assert occurrence_id == OCCURRENCE_ID
            return SimpleNamespace(rows=list(rows))

    class _StubStore:
        def sidecar_repository(self):
            return scene.repository

        def child_job_binding_read_repository(self):
            return _StubBindingRead()

    return _StubStore()


@pytest.mark.parametrize(
    "label",
    [
        "duplicate-ordinal",
        "reordered-association",
        "scalar-unit",
        "list-payload",
        "true-ordinal",
        "wrong-work-item-ordinal",
        "wrong-task-ordinal",
        "wrong-semantic-sha",
    ],
)
def test_lineage_verifier_fails_closed_on_invalid_binding_shapes(
    tmp_path, label
):
    # ADR criterion 5 (Codex review): duplicate and reordered lineage
    # fail closed with the exact typed corruption, and non-object d3b
    # payload shapes — including a scalar ``unit`` and a JSON-boolean
    # embedded ordinal — never leak a raw AttributeError and never
    # pass the identity comparison (true != 1 under the exact-int
    # fence). The unit's work-item ordinal, fixed Judge A/B
    # in-work-item task ordinal, and the manifest work item's semantic
    # digest are each proven against the manifest. Every case supplies
    # the complete four-task batch so the cardinality fence never
    # short-circuits the shape under test; nothing is written on any
    # path.
    from trader.application.sidecar_prepare_evidence_lineage import (
        verify_sidecar_prepare_task_binding_evidence_lineage,
    )

    def reunit(payload: bytes, **overrides) -> bytes:
        unit = json.loads(payload)["unit"]
        unit.update(overrides)
        return json.dumps(
            {"unit": unit}, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

    with _Scene(tmp_path, f"lineage-{label}.db") as scene:
        result = _genuine_result(scene, ["cand-1", "cand-2"])
        _accept_with_evidence(scene, result)
        tasks = result.task_binding_evidence.tasks
        assert len(tasks) == 4
        semantic = {
            index + 1: item.semantic_sha256
            for index, item in enumerate(result.manifest.work_items)
        }
        payloads = {
            task.ordinal: _lineage_unit_payload(
                task, task.ordinal, semantic[task.work_item_ordinal]
            )
            for task in tasks
        }
        rows = [
            {
                "unit_ordinal": task.ordinal,
                "unit_id": f"unit-{task.ordinal}",
                "child_input_payload": payloads[task.ordinal],
            }
            for task in tasks
        ]
        if label == "duplicate-ordinal":
            # Four rows, one ordinal repeated: the batch cardinality
            # matches, the duplicate-ordinal fence fires.
            rows[3]["unit_ordinal"] = 1
        elif label == "reordered-association":
            # All four rows present; two ordinals carry each other's
            # payload with the mismatched embedded ordinal.
            rows[0]["child_input_payload"] = payloads[2]
            rows[1]["child_input_payload"] = payloads[1]
        elif label == "scalar-unit":
            rows[0]["child_input_payload"] = b'{"unit": 5}'
        elif label == "true-ordinal":
            # The unit of ordinal 1 claims the JSON boolean true as its
            # embedded ordinal; true == 1 in Python, so only the
            # exact-int fence rejects it.
            rows[0]["child_input_payload"] = reunit(payloads[1], ordinal=True)
        elif label == "wrong-work-item-ordinal":
            # The first unit claims membership of the second work item
            # while every other association stays exact.
            rows[0]["child_input_payload"] = reunit(
                payloads[1], work_item_ordinal=2
            )
        elif label == "wrong-task-ordinal":
            # The Judge A unit claims the Judge B in-work-item position.
            rows[0]["child_input_payload"] = reunit(payloads[1], task_ordinal=2)
        elif label == "wrong-semantic-sha":
            # The unit claims a foreign work-item semantic digest.
            rows[0]["child_input_payload"] = reunit(
                payloads[1], work_item_semantic_sha256="0" * 64
            )
        else:
            rows[0]["child_input_payload"] = b"[1, 2]"
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            verify_sidecar_prepare_task_binding_evidence_lineage(
                _lineage_stub_store(scene, rows),
                OCCURRENCE_ID,
                root=tmp_path / f"{label}-root",
            )
        # No write happened through the real store on any failure path.
        assert _manifest_count(scene.path) == 1
        assert len(_evidence_rows(scene.path)) == 1


def test_self_consistent_foreign_work_plan_binding_fails_closed(tmp_path):
    # Codex review: a row whose canonical payload, fingerprint, id,
    # and redundant columns are all recomputed can be internally valid
    # while claiming a foreign work-plan binding under the same
    # manifest identity. The strict read must prove the batch's exact
    # manifest, occurrence, intent, and work-plan bindings against the
    # decoded manifest row and fail closed with the typed corruption.
    from trader.jobs import derive_sidecar_prepare_work_plan_id
    from trader.jobs import (
        sidecar_prepare_task_binding_evidence_payload_json as payload_text,
    )

    with _Scene(tmp_path, "foreign-plan.db") as scene:
        result = _genuine_result(scene)
        _accept_with_evidence(scene, result)
        stored = result.task_binding_evidence
        foreign_sha = "e" * 64
        foreign = build_sidecar_prepare_task_binding_evidence(
            evidence_schema_version=stored.evidence_schema_version,
            occurrence_id=stored.occurrence_id,
            intent_checkpoint_id=stored.intent_checkpoint_id,
            intent_fingerprint=stored.intent_fingerprint,
            manifest_id=stored.manifest_id,
            manifest_fingerprint=stored.manifest_fingerprint,
            work_plan_id=derive_sidecar_prepare_work_plan_id(foreign_sha),
            work_plan_sha256=foreign_sha,
            tasks=stored.tasks,
        )
        _mutate(
            scene.path,
            (
                "UPDATE daily_review_sidecar_prepare_task_binding_evidence "
                "SET evidence_id = ?, work_plan_id = ?, work_plan_sha256 = ?, "
                "evidence_fingerprint = ?, payload_json = ? "
                "WHERE occurrence_id = ?",
                (
                    foreign.evidence_id,
                    foreign.work_plan_id,
                    foreign.work_plan_sha256,
                    foreign.evidence_fingerprint,
                    payload_text(foreign),
                    stored.occurrence_id,
                ),
            ),
        )
        scene.store.close()
    with _open(tmp_path, "foreign-plan.db") as reopened:
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            reopened.sidecar_repository().get_prepare_task_binding_evidence(
                OCCURRENCE_ID
            )


def test_lineage_verifier_is_read_only(tmp_path):
    from trader.application.sidecar_prepare_evidence_lineage import (
        verify_sidecar_prepare_task_binding_evidence_lineage,
    )

    with _Scene(tmp_path, "lineage-readonly.db") as scene:
        result = _genuine_result(scene)
        _accept_with_evidence(scene, result)
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection):
            verify_sidecar_prepare_task_binding_evidence_lineage(
                scene.store, OCCURRENCE_ID, root=tmp_path / "readonly-root"
            )
        # No write happened through the verifier: the durable tables
        # carry exactly the acceptance rows this scene wrote.
        conn = sqlite3.connect(str(scene.path))
        try:
            counts = {
                table: conn.execute(
                    f"SELECT count(*) FROM {table}"
                ).fetchone()[0]
                for table in (
                    "jobs",
                    "job_transition_events",
                    "daily_review_sidecar_checkpoints",
                    "daily_review_sidecar_prepare_manifests",
                    "daily_review_sidecar_prepare_task_binding_evidence",
                    "daily_review_sidecar_child_job_bindings",
                )
            }
        finally:
            conn.close()
        assert counts["daily_review_sidecar_prepare_manifests"] == 1
        assert counts["daily_review_sidecar_prepare_task_binding_evidence"] == 1
        assert counts["daily_review_sidecar_child_job_bindings"] == 0
