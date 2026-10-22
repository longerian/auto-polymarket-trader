"""Focused V3-04V3c1 durable PREPARE manifest contracts over the store.

Covers the frozen adversarial matrix of
``2026-09-29-v3-04v3c1-durable-prepare-manifest-foundation-plan.md``:
the strict value/codec contracts (exact classes, the closed producer
contract, namespace uniqueness, derived-id content addressing, the
empty work set), canonical happy paths with close/reopen
reconstruction, lineage attacks, replay after reclaim/advancement/
chain growth, genuine two-thread/two-connection races, exact
ownership/lease/deadline/intent-time/store-clock fencing, prefix
fences, TOCTOU
hooks that advance the chain or parent inside the acceptance
transaction, commit uncertainty and read-after resolution, the full
column/payload corruption matrix, secret safety over errors/reprs/
persisted bytes, the AST/import boundary (no producer, no
proof/completion authority, no Agent/IO/V2 surface), and the schema
generation 10 migration acceptance — including a genuine two-thread
open race — over the genuine frozen v9 fixture
``tests/fixtures/v3_schema_v9.sql`` rendered from the exact f081ac98
baseline. Every database lives under ``tmp_path``; no live data,
credential, Agent backend, network, subprocess, or production path is
touched, and the producer adapter, effect proof, PREPARE completion,
checkpoint append, and #260/#229 reconciliation remain unimplemented
later requirements recorded here as absence, not behavior.
"""

import ast
import contextlib
import json
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.persistence.schema as schema_module
import trader.persistence.sidecar_repository as repository_module
from trader.jobs import (
    DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    AcceptSidecarPrepareManifestCommand,
    DailyReviewSidecarPrepareManifest,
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
    SidecarPrepareBlindPacketRef,
    SidecarPrepareInputRef,
    SidecarPrepareManifestRecord,
    SidecarPrepareOutputExpectation,
    SidecarPrepareRouteRef,
    SidecarPrepareTask,
    SidecarPrepareWorkItem,
    SidecarPrepareWorkPlanRef,
    apply_job_transition,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_manifest_id,
    derive_sidecar_prepare_route_id,
    derive_sidecar_prepare_work_plan_id,
    sidecar_prepare_manifest_payload_json,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH
from trader.persistence import CandidateStore, V3StoreIdentityError
from trader.persistence.errors import (
    SidecarOccurrenceCorruption,
    SidecarPrepareManifestConflict,
    SidecarPrepareManifestCorruption,
    SidecarPrepareManifestRejection,
    SidecarStoreError,
)
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
    sha256_hex,
)
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    derive_sidecar_checkpoint_id,
    encode_sidecar_evidence,
    sidecar_checkpoint_semantic_fingerprint,
)
from trader.persistence.sidecar_prepare_manifest import (
    decode_sidecar_prepare_manifest_row,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
DEADLINE = NOW + timedelta(hours=4)
CLAIMED_AT = NOW + timedelta(minutes=6)
INTENT_AT = NOW + timedelta(minutes=7)
ACCEPT_AT = NOW + timedelta(minutes=8)
#: The frozen store-clock moment of the fixed-clock fence tests: one
#: exact in-window time the repository's ``recorded_at`` sample returns.
STORE_CLOCK = ACCEPT_AT
LEASE_UNTIL = NOW + timedelta(hours=1)
FAIL_AT = NOW + timedelta(minutes=30)
MICROSECOND = timedelta(microseconds=1)
OWNER = ("worker-a", "token-a")
OWNER_B = ("worker-b", "token-b")
SHA_A = "a" * 64
SHA_B = "b" * 64
PLAN_SHA = "1" * 64
INPUT_SHA = "2" * 64
ROUTE_FP = "3" * 64
OUTPUT_SCHEMA_SHA = "5" * 64
SUMMARY_SCHEMA_SHA = "7" * 64
OUTPUT_CONTRACT = "daily_review.dual_judge.judge_output"
SUMMARY_CONTRACT = "daily_review.dual_judge.judge_summary"


def _digest(char: str, index: int) -> str:
    return (char * 63 + str(index))[:64]


def _open(tmp_path, name: str = "prepare.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _sidecar_job(
    *,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
    max_attempts: int = 3,
    deadline: datetime = DEADLINE,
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
        deadline_at=deadline,
        attempt_count=0,
        max_attempts=max_attempts,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW,
    )


def _claim(job_id: str, key: str, owner: tuple[str, str], attempt: int = 0):
    return JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=CLAIMED_AT,
        lease_owner=owner[0],
        claim_token=owner[1],
        lease_until=LEASE_UNTIL,
    )


def _start(job_id: str, key: str, owner: tuple[str, str], attempt: int = 1):
    return JobTransition(
        kind=JobTransitionKind.START,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=CLAIMED_AT,
        claim_token=owner[1],
    )


def _running_owner(
    store: CandidateStore,
    job_id: str = "job-dr-1",
    owner: tuple[str, str] = OWNER,
    *,
    lease_until: datetime = LEASE_UNTIL,
) -> None:
    repo = store.job_repository()
    repo.apply_transition(
        job_id, replace(_claim(job_id, "claim-1", owner), lease_until=lease_until)
    )
    repo.apply_transition(job_id, _start(job_id, "start-1", owner))


def _intent_command(
    *,
    occurrence_id: str = "occ-dr-1",
    owner: tuple[str, str] = OWNER,
    attempt: int = 1,
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=occurrence_id,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="pi-1",
        operation_key="op-prepare",
        expected_attempt_count=attempt,
        occurred_at=INTENT_AT,
        claim_token=owner[1],
        predecessor_checkpoint_id=None,
        evidence=(SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_B),),
    )


def _completed_command(
    intent: SidecarCheckpointRecord,
    *,
    owner: tuple[str, str] = OWNER,
    attempt: int = 1,
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=intent.occurrence_id,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.COMPLETED,
        idempotency_key="pc-1",
        operation_key=intent.operation_key,
        expected_attempt_count=attempt,
        occurred_at=INTENT_AT + timedelta(minutes=1),
        claim_token=owner[1],
        predecessor_checkpoint_id=intent.checkpoint_id,
        evidence=(SidecarEvidenceRef(ref="evidence://prepared", sha256=SHA_B),),
    )


@contextlib.contextmanager
def _intent_scene(
    tmp_path, name: str = "prepare.db", owner: tuple[str, str] = OWNER, **job_kwargs
):
    """One registered, running sidecar occurrence with its intent row."""

    store = _open(tmp_path, name)
    try:
        job = _sidecar_job(**job_kwargs)
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store, job.identity.job_id, owner)
        intent = store.sidecar_repository().append_checkpoint(
            _intent_command(owner=owner)
        )
        yield store, SimpleNamespace(
            job=job,
            intent=intent,
            parent_fingerprint=daily_review_sidecar_parent_fingerprint(job),
        )
    finally:
        store.close()


def _default_inputs() -> tuple[SidecarPrepareInputRef, ...]:
    return (
        SidecarPrepareInputRef(
            input_id="in-1", ref="runs/run-1/in-1.json", sha256=INPUT_SHA
        ),
        SidecarPrepareInputRef(
            input_id="in-2", ref="runs/run-1/in-2.json", sha256=_digest("6", 2)
        ),
    )


def _default_work_plan() -> SidecarPrepareWorkPlanRef:
    return SidecarPrepareWorkPlanRef(
        plan_id=derive_sidecar_prepare_work_plan_id(PLAN_SHA),
        ref="runs/run-1/plan.json",
        sha256=PLAN_SHA,
    )


def _work_items(
    count: int, *, tasks_per_item: int = 1
) -> tuple[SidecarPrepareWorkItem, ...]:
    items = []
    for index in range(count):
        route = SidecarPrepareRouteRef(
            route_id=derive_sidecar_prepare_route_id(ROUTE_FP),
            route_fingerprint=ROUTE_FP,
        )
        tasks = []
        for task_index in range(tasks_per_item):
            # One running slot counter: _digest keeps only the first
            # digit of its index, so slots must stay single-digit and
            # pairwise distinct within a call.
            slot = index * tasks_per_item + task_index
            packet = SidecarPrepareBlindPacketRef(
                blind_packet_id=derive_sidecar_prepare_blind_packet_id(
                    _digest("4", slot)
                ),
                sha256=_digest("4", slot),
            )
            outputs = (
                SidecarPrepareOutputExpectation(
                    output_id=f"out-{slot}",
                    output_contract=OUTPUT_CONTRACT,
                    output_schema_sha256=OUTPUT_SCHEMA_SHA,
                ),
                SidecarPrepareOutputExpectation(
                    output_id=f"out-alt-{slot}",
                    output_contract=SUMMARY_CONTRACT,
                    output_schema_sha256=SUMMARY_SCHEMA_SHA,
                ),
            )
            tasks.append(
                SidecarPrepareTask(
                    task_id=f"task-{slot}",
                    task_spec_sha256=_digest("8", slot),
                    route=route,
                    blind_packet=packet,
                    outputs=outputs,
                )
            )
        items.append(
            SidecarPrepareWorkItem(
                work_item_id=f"wi-{index}",
                semantic_sha256=_digest("9", index),
                tasks=tuple(tasks),
            )
        )
    return tuple(items)


def _build_manifest(
    scene,
    *,
    occurrence_id: str | None = None,
    parent_identity: JobIdentity | None = None,
    parent_job_fingerprint: str | None = None,
    intent_checkpoint_id: str | None = None,
    intent_fingerprint: str | None = None,
    intent_operation_key: str | None = None,
    intent_idempotency_key: str | None = None,
    intent_evidence: tuple[SidecarEvidenceRef, ...] | None = None,
    inputs: tuple[SidecarPrepareInputRef, ...] | None = None,
    work_plan: SidecarPrepareWorkPlanRef | None = None,
    work_items: tuple[SidecarPrepareWorkItem, ...] | None = None,
) -> DailyReviewSidecarPrepareManifest:
    """Test-owned producer simulation: build the canonical payload,
    digest it, and construct the strict value (which re-proves the
    content addressing). Drift parameters default to the exact durable
    scene truth so the happy path binds by construction."""

    intent = scene.intent
    identity = parent_identity if parent_identity is not None else scene.job.identity
    occurrence = occurrence_id if occurrence_id is not None else intent.occurrence_id
    chosen_inputs = inputs if inputs is not None else _default_inputs()
    chosen_plan = work_plan if work_plan is not None else _default_work_plan()
    chosen_items = work_items if work_items is not None else ()
    chosen_evidence = (
        intent_evidence if intent_evidence is not None else intent.evidence
    )
    payload = {
        "$schema": "v3.daily-review-sidecar.prepare-manifest.semantic.v1",
        "manifest_schema_version": DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
        "producer_contract": DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
        "producer_contract_version": DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
        "occurrence_id": occurrence,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": (
            parent_job_fingerprint
            if parent_job_fingerprint is not None
            else scene.parent_fingerprint
        ),
        "intent_checkpoint_id": (
            intent_checkpoint_id
            if intent_checkpoint_id is not None
            else intent.checkpoint_id
        ),
        "intent_fingerprint": (
            intent_fingerprint
            if intent_fingerprint is not None
            else intent.semantic_fingerprint
        ),
        "intent_operation_key": (
            intent_operation_key
            if intent_operation_key is not None
            else intent.operation_key
        ),
        "intent_idempotency_key": (
            intent_idempotency_key
            if intent_idempotency_key is not None
            else intent.idempotency_key
        ),
        "intent_evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in chosen_evidence
        ],
        "inputs": [
            {
                "input_id": item.input_id,
                "ref": item.ref,
                "sha256": item.sha256,
            }
            for item in chosen_inputs
        ],
        "work_plan": {
            "plan_id": chosen_plan.plan_id,
            "ref": chosen_plan.ref,
            "sha256": chosen_plan.sha256,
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
                                "output_schema_sha256": (
                                    output.output_schema_sha256
                                ),
                            }
                            for output in task.outputs
                        ],
                    }
                    for task in item.tasks
                ],
            }
            for item in chosen_items
        ],
    }
    text = canonical_json(payload)
    fingerprint = sha256_hex(text)
    return DailyReviewSidecarPrepareManifest(
        manifest_schema_version=DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
        producer_contract=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
        producer_contract_version=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
        occurrence_id=occurrence,
        parent_job_identity=identity,
        parent_job_fingerprint=payload["parent_job_fingerprint"],
        intent_checkpoint_id=payload["intent_checkpoint_id"],
        intent_fingerprint=payload["intent_fingerprint"],
        intent_operation_key=payload["intent_operation_key"],
        intent_idempotency_key=payload["intent_idempotency_key"],
        intent_evidence=chosen_evidence,
        inputs=chosen_inputs,
        work_plan=chosen_plan,
        work_items=chosen_items,
        manifest_fingerprint=fingerprint,
        manifest_id=derive_sidecar_prepare_manifest_id(
            payload["intent_checkpoint_id"], fingerprint
        ),
    )


def _accept_command(
    manifest: DailyReviewSidecarPrepareManifest,
    *,
    occurrence_id: str | None = None,
    attempt: int = 1,
    occurred_at: datetime = ACCEPT_AT,
    claim_token: str = OWNER[1],
) -> AcceptSidecarPrepareManifestCommand:
    return AcceptSidecarPrepareManifestCommand(
        occurrence_id=(
            occurrence_id if occurrence_id is not None else manifest.occurrence_id
        ),
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=claim_token,
        manifest=manifest,
    )


def _gated_acceptor(tmp_path, name, manifest, gate, results, errors):
    """One racing acceptance caller on its own connection and thread.

    The store is opened before the barrier so both callers hold live
    connections when the gate releases; every outcome — record or
    exception — is recorded for the caller to classify.
    """

    def run():
        with _open(tmp_path, name) as store:
            gate.wait()
            try:
                results.append(
                    store.sidecar_repository().accept_prepare_manifest(
                        _accept_command(manifest)
                    )
                )
            except BaseException as exc:  # noqa: BLE001 - recorded below
                errors.append(exc)

    return run


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _manifest_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT manifest_id, occurrence_id, intent_checkpoint_id, "
                "authorized_attempt_count, accepted_at FROM "
                "daily_review_sidecar_prepare_manifests"
            )
        ]
    finally:
        conn.close()


def _manifest_row_dict(path: Path) -> dict[str, object]:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM daily_review_sidecar_prepare_manifests"
        ).fetchone()
        return {key: row[key] for key in row.keys()}
    finally:
        conn.close()


# -- matrix 1: canonical happy paths ----------------------------------------


def test_multi_work_item_manifest_accepts_once_and_reconstructs(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene, work_items=_work_items(3))
        record = sidecar.accept_prepare_manifest(_accept_command(manifest))
        assert record.manifest == manifest
        assert record.authorized_attempt_count == 1
        assert record.accepted_at == ACCEPT_AT
        assert record.recorded_at >= record.accepted_at
        assert len(_manifest_rows(tmp_path / "prepare.db")) == 1

        reread = sidecar.get_prepare_manifest("occ-dr-1")
        assert reread == record

    with _open(tmp_path) as reopened:
        after = reopened.sidecar_repository().get_prepare_manifest("occ-dr-1")
        assert after == record
        assert sidecar_prepare_manifest_payload_json(after.manifest) == (
            sidecar_prepare_manifest_payload_json(manifest)
        )
        # The occurrence read is unchanged by the manifest fact.
        occurrence = reopened.sidecar_repository().get("occ-dr-1")
        assert len(occurrence.checkpoints) == 1


def test_single_task_manifest_and_empty_work_set_are_both_valid(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        single = _build_manifest(scene, work_items=_work_items(1))
        record_single = sidecar.accept_prepare_manifest(_accept_command(single))
        assert len(record_single.manifest.work_items) == 1
        assert len(record_single.manifest.work_items[0].tasks) == 1

    with _intent_scene(tmp_path, "empty.db") as (store, scene):
        sidecar = store.sidecar_repository()
        empty = _build_manifest(scene)
        assert empty.work_items == ()
        record = sidecar.accept_prepare_manifest(_accept_command(empty))
        assert record.manifest.inputs  # still source-bound
        assert record.manifest.work_plan.sha256 == PLAN_SHA
        assert len(_manifest_rows(tmp_path / "empty.db")) == 1
        with _open(tmp_path, "empty.db") as reopened:
            assert (
                reopened.sidecar_repository().get_prepare_manifest(
                    "occ-dr-1"
                ).manifest.work_items
                == ()
            )


def test_reordering_inputs_or_work_items_changes_the_identity(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        first = _build_manifest(scene, inputs=_default_inputs())
        reordered = _build_manifest(
            scene, inputs=tuple(reversed(_default_inputs()))
        )
        assert first.manifest_fingerprint != reordered.manifest_fingerprint
        assert first.manifest_id != reordered.manifest_id
        items_a = _build_manifest(scene, work_items=_work_items(2))
        items_b = _build_manifest(
            scene, work_items=tuple(reversed(_work_items(2)))
        )
        assert items_a.manifest_fingerprint != items_b.manifest_fingerprint


def test_multi_task_work_item_manifest_accepts_and_reconstructs(tmp_path):
    # A genuine valid manifest whose one work item carries two ordered
    # tasks: it accepts once, persists one row, and reconstructs the
    # exact task order after close/reopen.
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        items = _work_items(1, tasks_per_item=2)
        assert len(items[0].tasks) == 2
        manifest = _build_manifest(scene, work_items=items)
        record = sidecar.accept_prepare_manifest(_accept_command(manifest))
        assert record.manifest == manifest
        assert sidecar.get_prepare_manifest("occ-dr-1") == record
        assert len(_manifest_rows(tmp_path / "prepare.db")) == 1

    with _open(tmp_path) as reopened:
        after = reopened.sidecar_repository().get_prepare_manifest("occ-dr-1")
        assert after == record
        assert [task.task_id for task in after.manifest.work_items[0].tasks] == [
            task.task_id for task in items[0].tasks
        ]


def test_task_and_output_reordering_change_the_identity(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        items = _work_items(1, tasks_per_item=2)
        first = _build_manifest(scene, work_items=items)

        # Task order inside one work item is semantic.
        reordered_tasks = _build_manifest(
            scene,
            work_items=(
                replace(items[0], tasks=tuple(reversed(items[0].tasks))),
            ),
        )
        assert reordered_tasks.manifest_fingerprint != first.manifest_fingerprint
        assert reordered_tasks.manifest_id != first.manifest_id

        # Output-expectation order inside one task is semantic too.
        task = items[0].tasks[0]
        reordered_outputs = _build_manifest(
            scene,
            work_items=(
                replace(
                    items[0],
                    tasks=(replace(task, outputs=tuple(reversed(task.outputs))),),
                ),
            ),
        )
        assert (
            reordered_outputs.manifest_fingerprint != first.manifest_fingerprint
        )
        assert reordered_outputs.manifest_id != first.manifest_id


# -- matrix 2/3: exact classes, non-coercion, closed contract ----------------


class _InputRefSub(SidecarPrepareInputRef):
    pass


class _OutputExpectationSub(SidecarPrepareOutputExpectation):
    pass


class _Str(str):
    """A minimal str subclass: exact-class rules must reject it."""


class _DatetimeSub(datetime):
    pass


class _FixedClockDatetime(datetime):
    """A ``datetime`` stand-in whose ``now`` is one frozen store moment.

    Only the repository's store-clock ``recorded_at`` sample reads it;
    every other datetime behavior is inherited unchanged.
    """

    @classmethod
    def now(cls, tz=None) -> datetime:
        return STORE_CLOCK


def _task(output_id: str = "out-x") -> SidecarPrepareTask:
    return SidecarPrepareTask(
        task_id="task-x",
        task_spec_sha256=SHA_A,
        route=SidecarPrepareRouteRef(
            route_id=derive_sidecar_prepare_route_id(ROUTE_FP),
            route_fingerprint=ROUTE_FP,
        ),
        blind_packet=SidecarPrepareBlindPacketRef(
            blind_packet_id=derive_sidecar_prepare_blind_packet_id(INPUT_SHA),
            sha256=INPUT_SHA,
        ),
        outputs=(
            SidecarPrepareOutputExpectation(
                output_id=output_id,
                output_contract=OUTPUT_CONTRACT,
                output_schema_sha256=OUTPUT_SCHEMA_SHA,
            ),
        ),
    )


def test_manifest_values_reject_every_non_exact_shape():
    # Scalar and text strictness on the leaf refs.
    with pytest.raises(ValueError):
        SidecarPrepareInputRef(
            input_id="in-1", ref="runs/in.json", sha256=SHA_B.upper()
        )
    with pytest.raises(ValueError):
        SidecarPrepareInputRef(input_id="in-1", ref="runs/in.json", sha256="b" * 63)
    with pytest.raises(ValueError):
        SidecarPrepareInputRef(input_id="  ", ref="runs/in.json", sha256=INPUT_SHA)
    with pytest.raises(ValueError):
        SidecarPrepareInputRef(
            input_id="x" * 257, ref="runs/in.json", sha256=INPUT_SHA
        )
    # A tuple-as-record is not a route; a mapping is not an input ref.
    with pytest.raises(ValueError):
        SidecarPrepareTask(
            task_id="task-x",
            task_spec_sha256=SHA_A,
            route=("drspmr_" + "0" * 64, ROUTE_FP),
            blind_packet=SidecarPrepareBlindPacketRef(
                blind_packet_id=derive_sidecar_prepare_blind_packet_id(INPUT_SHA),
                sha256=INPUT_SHA,
            ),
            outputs=_task().outputs,
        )
    with pytest.raises(ValueError):
        SidecarPrepareWorkItem(
            work_item_id="wi-x",
            semantic_sha256=SHA_A,
            tasks=(_task(), {"task_id": "task-y"}),
        )
    # A list is never a tuple.
    with pytest.raises(ValueError):
        SidecarPrepareTask(
            task_id="task-x",
            task_spec_sha256=SHA_A,
            route=SidecarPrepareRouteRef(
                route_id=derive_sidecar_prepare_route_id(ROUTE_FP),
                route_fingerprint=ROUTE_FP,
            ),
            blind_packet=SidecarPrepareBlindPacketRef(
                blind_packet_id=derive_sidecar_prepare_blind_packet_id(INPUT_SHA),
                sha256=INPUT_SHA,
            ),
            outputs=list(_task().outputs),
        )
    # A subclass is never the exact nested ref class.
    with pytest.raises(ValueError):
        SidecarPrepareWorkItem(
            work_item_id="wi-sub",
            semantic_sha256=SHA_A,
            tasks=(
                SidecarPrepareTask(
                    task_id="task-sub",
                    task_spec_sha256=SHA_A,
                    route=SidecarPrepareRouteRef(
                        route_id=derive_sidecar_prepare_route_id(ROUTE_FP),
                        route_fingerprint=ROUTE_FP,
                    ),
                    blind_packet=SidecarPrepareBlindPacketRef(
                        blind_packet_id=derive_sidecar_prepare_blind_packet_id(
                            INPUT_SHA
                        ),
                        sha256=INPUT_SHA,
                    ),
                    outputs=(
                        _OutputExpectationSub(
                            output_id="out-sub",
                            output_contract=OUTPUT_CONTRACT,
                            output_schema_sha256=OUTPUT_SCHEMA_SHA,
                        ),
                    ),
                ),
            ),
        )
    with pytest.raises(ValueError):
        # bool is never an int where an exact int belongs.
        SidecarPrepareOutputExpectation(
            output_id="out-x",
            output_contract=OUTPUT_CONTRACT,
            output_schema_sha256=True,
        )
    with pytest.raises(ValueError):
        # A subclassed input ref inside the manifest inputs rejects.
        DailyReviewSidecarPrepareManifest(
            manifest_schema_version=DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
            producer_contract=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
            producer_contract_version=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
            occurrence_id="occ-1",
            parent_job_identity=JobIdentity(
                job_id="job-1",
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-1",
                idempotency_key="idem-1",
            ),
            parent_job_fingerprint=SHA_A,
            intent_checkpoint_id="drscp_" + "0" * 64,
            intent_fingerprint=SHA_A,
            intent_operation_key="op",
            intent_idempotency_key="k",
            intent_evidence=(
                SidecarEvidenceRef(ref="evidence://x", sha256=SHA_B),
            ),
            inputs=(
                _InputRefSub(
                    input_id="in-1", ref="runs/in.json", sha256=INPUT_SHA
                ),
            ),
            work_plan=SidecarPrepareWorkPlanRef(
                plan_id=derive_sidecar_prepare_work_plan_id(PLAN_SHA),
                ref="runs/plan.json",
                sha256=PLAN_SHA,
            ),
            work_items=(),
            manifest_fingerprint="0" * 64,
            manifest_id="drspm_" + "0" * 64,
        )


#: The parent-identity text fields the manifest payload embeds and owns.
_PARENT_IDENTITY_TEXT_FIELDS = (
    "job_id",
    "job_type",
    "subject_id",
    "idempotency_key",
)


def _smuggled_identity(base: JobIdentity, field: str, value: str) -> JobIdentity:
    """One JobIdentity whose single field was set past its constructor.

    The legacy constructor cannot be the manifest's fence — it accepts
    str subclasses and unbounded text — so the hostile value is written
    through ``object.__setattr__`` directly, proving the manifest
    rejects it on its own contract.
    """

    hostile = replace(base)
    object.__setattr__(hostile, field, value)
    return hostile


@pytest.mark.parametrize("field", _PARENT_IDENTITY_TEXT_FIELDS)
def test_parent_identity_str_subclasses_cannot_enter(tmp_path, field):
    # The legacy JobIdentity constructor accepts a str subclass (the
    # exact gap the second exact-head review reproduced); the manifest
    # payload owns its embedded fields and must reject it anyway.
    with _intent_scene(tmp_path) as (_, scene):
        hostile = replace(
            scene.job.identity,
            **{field: _Str(getattr(scene.job.identity, field))},
        )
        assert type(getattr(hostile, field)) is not str  # legacy accepted it
        with pytest.raises(ValueError):
            _build_manifest(scene, parent_identity=hostile)


@pytest.mark.parametrize("field", _PARENT_IDENTITY_TEXT_FIELDS)
def test_parent_identity_unbounded_text_cannot_enter(tmp_path, field):
    # An overlong exact str constructs through the legacy JobIdentity
    # (its own rule is only non-empty text); the manifest's bounded
    # text rule must still reject the embedded field.
    with _intent_scene(tmp_path) as (_, scene):
        overlong = "x" * (SIDECAR_IDENTIFIER_MAX_LENGTH + 1)
        hostile = replace(scene.job.identity, **{field: overlong})
        with pytest.raises(ValueError):
            _build_manifest(scene, parent_identity=hostile)


@pytest.mark.parametrize("field", _PARENT_IDENTITY_TEXT_FIELDS)
def test_parent_identity_blank_text_cannot_enter_past_the_legacy(
    tmp_path, field
):
    # A blank exact str cannot pass the legacy constructor at all, so
    # it is smuggled past it: the manifest's own nonblank rule still
    # rejects the embedded field.
    with _intent_scene(tmp_path) as (_, scene):
        hostile = _smuggled_identity(scene.job.identity, field, "   ")
        with pytest.raises(ValueError):
            _build_manifest(scene, parent_identity=hostile)


def test_exact_parent_identity_constructs_and_decodes_as_exact_built_ins(
    tmp_path,
):
    # The fence is exactness, not rejection of the parent binding: one
    # normal exact identity constructs, accepts, and reconstructs from
    # the persisted payload with every embedded field an exact built-in.
    with _intent_scene(tmp_path) as (store, scene):
        manifest = _build_manifest(scene)
        identity = manifest.parent_job_identity
        assert type(identity.job_id) is str
        assert type(identity.job_type) is str
        assert type(identity.subject_id) is str
        assert type(identity.idempotency_key) is str
        assert type(identity.subject_type) is JobSubjectType
        record = store.sidecar_repository().accept_prepare_manifest(
            _accept_command(manifest)
        )
        assert record.manifest == manifest
    with _open(tmp_path) as reopened:
        after = reopened.sidecar_repository().get_prepare_manifest("occ-dr-1")
        decoded = after.manifest.parent_job_identity
        assert type(decoded.job_id) is str
        assert type(decoded.job_type) is str
        assert type(decoded.subject_id) is str
        assert type(decoded.idempotency_key) is str
        assert type(decoded.subject_type) is JobSubjectType
        assert decoded == scene.job.identity


def test_command_and_record_reject_non_exact_shapes(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        manifest = _build_manifest(scene)
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-1",
                expected_attempt_count=True,
                occurred_at=ACCEPT_AT,
                claim_token=OWNER[1],
                manifest=manifest,
            )
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-1",
                expected_attempt_count=0,
                occurred_at=ACCEPT_AT,
                claim_token=OWNER[1],
                manifest=manifest,
            )
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-1",
                expected_attempt_count=1,
                occurred_at=ACCEPT_AT.replace(
                    tzinfo=timezone(timedelta(hours=8))
                ),
                claim_token=OWNER[1],
                manifest=manifest,
            )
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-1",
                expected_attempt_count=1,
                occurred_at=_DatetimeSub(2026, 9, 24, 12, 8, tzinfo=UTC),
                claim_token=OWNER[1],
                manifest=manifest,
            )
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-1",
                expected_attempt_count=1,
                occurred_at=ACCEPT_AT,
                claim_token=" ",
                manifest=manifest,
            )
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-2",
                expected_attempt_count=1,
                occurred_at=ACCEPT_AT,
                claim_token=OWNER[1],
                manifest=manifest,
            )
        with pytest.raises(ValueError):
            AcceptSidecarPrepareManifestCommand(
                occurrence_id="occ-dr-1",
                expected_attempt_count=1,
                occurred_at=ACCEPT_AT,
                claim_token=OWNER[1],
                manifest="not-a-manifest",
            )
        with pytest.raises(ValueError):
            SidecarPrepareManifestRecord(
                manifest=manifest,
                authorized_attempt_count=0,
                accepted_at=ACCEPT_AT,
                recorded_at=ACCEPT_AT,
            )
        with pytest.raises(ValueError):
            SidecarPrepareManifestRecord(
                manifest=manifest,
                authorized_attempt_count=1,
                accepted_at=ACCEPT_AT,
                recorded_at=ACCEPT_AT.replace(tzinfo=None),
            )


def test_closed_producer_contract_rejects_before_any_transaction(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        manifest = _build_manifest(scene)
        for contract in (
            "daily_review.dual_judge.prepare.v2",
            "daily_review.dual_judge.spawn",
            "other",
            "",
        ):
            with pytest.raises(ValueError, match="producer_contract"):
                replace(manifest, producer_contract=contract)
        for version in (0, 2, -1, True, "1", 1.0):
            with pytest.raises(ValueError, match="producer_contract_version"):
                replace(manifest, producer_contract_version=version)
        for version in (0, 2, True, "1"):
            with pytest.raises(ValueError, match="manifest_schema_version"):
                replace(manifest, manifest_schema_version=version)
        with pytest.raises(ValueError):
            replace(manifest, producer_contract=None)


# -- matrix 4: reference discipline ------------------------------------------


def test_reference_discipline_rejects_duplicates_and_conflicts(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        manifest = _build_manifest(scene)
        duplicate_input_id = _default_inputs() + (
            SidecarPrepareInputRef(
                input_id="in-1", ref="runs/run-1/in-9.json", sha256=INPUT_SHA
            ),
        )
        with pytest.raises(ValueError, match="input ids must be unique"):
            _build_manifest(scene, inputs=duplicate_input_id)
        duplicate_input_ref = _default_inputs() + (
            SidecarPrepareInputRef(
                input_id="in-9", ref="runs/run-1/in-2.json", sha256=INPUT_SHA
            ),
        )
        with pytest.raises(ValueError, match="input refs must not repeat"):
            _build_manifest(scene, inputs=duplicate_input_ref)
        with pytest.raises(ValueError, match="inputs must be a non-empty"):
            _build_manifest(scene, inputs=())

        with pytest.raises(ValueError, match="plan_id must be the derived"):
            SidecarPrepareWorkPlanRef(
                plan_id=derive_sidecar_prepare_route_id(PLAN_SHA),
                ref="runs/run-1/plan.json",
                sha256=PLAN_SHA,
            )
        with pytest.raises(ValueError, match="route_id must be the derived"):
            SidecarPrepareRouteRef(
                route_id=derive_sidecar_prepare_work_plan_id(ROUTE_FP),
                route_fingerprint=ROUTE_FP,
            )
        with pytest.raises(ValueError, match="blind_packet_id must be the derived"):
            SidecarPrepareBlindPacketRef(
                blind_packet_id=derive_sidecar_prepare_route_id(INPUT_SHA),
                sha256=INPUT_SHA,
            )
        # Two tasks in one work item sharing one blind packet reject:
        # packets are unique per task across the entire manifest (the
        # shared route itself stays legal — one route may serve many
        # tasks — so only the packet rule fires).
        shared_route = SidecarPrepareRouteRef(
            route_id=derive_sidecar_prepare_route_id(ROUTE_FP),
            route_fingerprint=ROUTE_FP,
        )
        shared_packet = SidecarPrepareBlindPacketRef(
            blind_packet_id=derive_sidecar_prepare_blind_packet_id(INPUT_SHA),
            sha256=INPUT_SHA,
        )
        with pytest.raises(ValueError, match="blind packet ids must be unique"):
            _build_manifest(
                scene,
                work_items=(
                    SidecarPrepareWorkItem(
                        work_item_id="wi-packet",
                        semantic_sha256=SHA_B,
                        tasks=tuple(
                            SidecarPrepareTask(
                                task_id=f"task-packet-{n}",
                                task_spec_sha256=_digest("8", 5 + n),
                                route=shared_route,
                                blind_packet=shared_packet,
                                outputs=(
                                    SidecarPrepareOutputExpectation(
                                        output_id=f"out-packet-{n}",
                                        output_contract=OUTPUT_CONTRACT,
                                        output_schema_sha256=OUTPUT_SCHEMA_SHA,
                                    ),
                                ),
                            )
                            for n in range(2)
                        ),
                    ),
                ),
            )

        items = list(_work_items(2))
        # Same task spec digest across tasks is duplicate work.
        cloned_task = replace(
            items[1].tasks[0],
            task_id="task-dup",
            blind_packet=SidecarPrepareBlindPacketRef(
                blind_packet_id=derive_sidecar_prepare_blind_packet_id(
                    _digest("4", 9)
                ),
                sha256=_digest("4", 9),
            ),
            outputs=(
                SidecarPrepareOutputExpectation(
                    output_id="out-9",
                    output_contract=OUTPUT_CONTRACT,
                    output_schema_sha256=OUTPUT_SCHEMA_SHA,
                ),
            ),
        )
        cloned_task = replace(
            cloned_task, task_spec_sha256=items[0].tasks[0].task_spec_sha256
        )
        with pytest.raises(ValueError, match="task spec digests must be unique"):
            _build_manifest(
                scene, work_items=(items[0], replace(items[1], tasks=(cloned_task,)))
            )
        # Duplicate task id, work item id, and output id each reject.
        with pytest.raises(ValueError, match="task ids must be unique"):
            _build_manifest(
                scene,
                work_items=(
                    items[0],
                    replace(items[1], work_item_id="wi-other", tasks=(replace(
                        items[1].tasks[0],
                        task_id=items[0].tasks[0].task_id,
                        task_spec_sha256=_digest("8", 7),
                        blind_packet=SidecarPrepareBlindPacketRef(
                            blind_packet_id=derive_sidecar_prepare_blind_packet_id(
                                _digest("4", 7)
                            ),
                            sha256=_digest("4", 7),
                        ),
                        outputs=(
                            SidecarPrepareOutputExpectation(
                                output_id="out-7",
                                output_contract=OUTPUT_CONTRACT,
                                output_schema_sha256=OUTPUT_SCHEMA_SHA,
                            ),
                        ),
                    ),)),
                ),
            )
        with pytest.raises(ValueError, match="work item ids must be unique"):
            _build_manifest(scene, work_items=(items[0], items[0]))
        with pytest.raises(ValueError, match="output ids must be unique"):
            _build_manifest(
                scene,
                work_items=(
                    replace(
                        items[0],
                        tasks=(
                            replace(
                                items[0].tasks[0],
                                outputs=(
                                    SidecarPrepareOutputExpectation(
                                        output_id="out-shared",
                                        output_contract=OUTPUT_CONTRACT,
                                        output_schema_sha256=OUTPUT_SCHEMA_SHA,
                                    ),
                                    SidecarPrepareOutputExpectation(
                                        output_id="out-shared",
                                        output_contract=OUTPUT_CONTRACT,
                                        output_schema_sha256=OUTPUT_SCHEMA_SHA,
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        # One contract name with two schema digests rejects; two outputs
        # sharing one contract and digest stay valid.
        with pytest.raises(ValueError, match="two different schema digests"):
            _build_manifest(
                scene,
                work_items=(
                    replace(
                        items[0],
                        tasks=(
                            replace(
                                items[0].tasks[0],
                                outputs=(
                                    SidecarPrepareOutputExpectation(
                                        output_id="out-x",
                                        output_contract=OUTPUT_CONTRACT,
                                        output_schema_sha256=OUTPUT_SCHEMA_SHA,
                                    ),
                                    SidecarPrepareOutputExpectation(
                                        output_id="out-y",
                                        output_contract=OUTPUT_CONTRACT,
                                        output_schema_sha256=_digest("7", 5),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        # Missing required members reject.
        with pytest.raises(ValueError):
            _build_manifest(
                scene,
                work_items=(
                    SidecarPrepareWorkItem(
                        work_item_id="wi-empty", semantic_sha256=SHA_A, tasks=()
                    ),
                ),
            )
        with pytest.raises(ValueError):
            _build_manifest(scene, intent_evidence=())
        assert manifest.inputs


def test_forged_identity_or_fingerprint_cannot_construct(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        manifest = _build_manifest(scene)
        with pytest.raises(ValueError, match="manifest_fingerprint must be"):
            replace(manifest, manifest_fingerprint=SHA_A)
        with pytest.raises(ValueError, match="manifest_id must be"):
            replace(
                manifest,
                manifest_id=derive_sidecar_prepare_manifest_id(
                    manifest.intent_checkpoint_id, SHA_A
                ),
            )
        with pytest.raises(ValueError, match="manifest_id must be"):
            replace(manifest, manifest_id="drspm_" + "0" * 64)


# -- matrix 5: lineage attacks ------------------------------------------------


def test_lineage_attacks_cannot_register(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        foreign_identity = replace(
            scene.job.identity, job_id="job-other", idempotency_key="idem-other"
        )
        attacks = {
            "parent identity": _build_manifest(
                scene, parent_identity=foreign_identity
            ),
            "parent fingerprint": _build_manifest(
                scene, parent_job_fingerprint=SHA_B
            ),
            "foreign checkpoint": _build_manifest(
                scene, intent_checkpoint_id="drscp_" + "0" * 64
            ),
            "foreign intent fingerprint": _build_manifest(
                scene, intent_fingerprint=SHA_B
            ),
            "foreign operation key": _build_manifest(
                scene, intent_operation_key="op-spawn"
            ),
            "foreign idempotency key": _build_manifest(
                scene, intent_idempotency_key="pi-other"
            ),
            "edited evidence": _build_manifest(
                scene,
                intent_evidence=(
                    SidecarEvidenceRef(ref="evidence://edited", sha256=SHA_B),
                ),
            ),
        }
        for label, manifest in attacks.items():
            with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
                sidecar.accept_prepare_manifest(_accept_command(manifest))
            assert "drift is never adopted" in str(excinfo.value), label
        assert _manifest_rows(tmp_path / "prepare.db") == []


def test_cross_occurrence_manifest_is_drift(tmp_path):
    # One store holding two registered occurrences, each with its own
    # sequence-1 intent: a manifest that swaps the occurrence binding
    # while keeping the other occurrence's intent facts is drift.
    with _open(tmp_path, "two.db") as store:
        repo = store.job_repository()
        jobs = [
            _sidecar_job(),
            _sidecar_job(job_id="job-dr-2", occurrence_id="occ-dr-2"),
        ]
        for job in jobs:
            repo.create(job)
            store.sidecar_repository().register(job)
        _running_owner(store, "job-dr-1")
        _running_owner(store, "job-dr-2")
        sidecar = store.sidecar_repository()
        intent_one = sidecar.append_checkpoint(_intent_command())
        intent_two = sidecar.append_checkpoint(
            _intent_command(occurrence_id="occ-dr-2")
        )
        scene_one = SimpleNamespace(
            job=jobs[0],
            intent=intent_one,
            parent_fingerprint=daily_review_sidecar_parent_fingerprint(jobs[0]),
        )
        scene_two = SimpleNamespace(
            job=jobs[1],
            intent=intent_two,
            parent_fingerprint=daily_review_sidecar_parent_fingerprint(jobs[1]),
        )
        # Occurrence two's identity, occurrence one's intent facts.
        swapped = _build_manifest(
            scene_two,
            intent_checkpoint_id=intent_one.checkpoint_id,
            intent_fingerprint=intent_one.semantic_fingerprint,
            intent_operation_key=intent_one.operation_key,
            intent_idempotency_key=intent_one.idempotency_key,
            intent_evidence=intent_one.evidence,
        )
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            sidecar.accept_prepare_manifest(_accept_command(swapped))
        assert "drift is never adopted" in str(excinfo.value)
        # Each occurrence still accepts its own exact manifest.
        assert sidecar.accept_prepare_manifest(
            _accept_command(_build_manifest(scene_one))
        )
        assert sidecar.accept_prepare_manifest(
            _accept_command(_build_manifest(scene_two))
        )
        assert len(_manifest_rows(tmp_path / "two.db")) == 2


# -- matrix 6: replay ---------------------------------------------------------


def test_exact_replay_returns_original_record_after_advancement(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene, work_items=_work_items(1))
        command = _accept_command(manifest)
        original = sidecar.accept_prepare_manifest(command)

        # Replay before any change.
        replay = sidecar.accept_prepare_manifest(command)
        assert replay == original

        # Replay after checkpoint-chain growth: no prefix requirement.
        sidecar.append_checkpoint(_completed_command(scene.intent))
        grown = sidecar.accept_prepare_manifest(command)
        assert grown == original
        assert grown.accepted_at == original.accepted_at
        assert grown.authorized_attempt_count == original.authorized_attempt_count

        # Replay with a different (even stale) owner and time: replay
        # grants no new write and requires no ownership.
        stale = AcceptSidecarPrepareManifestCommand(
            occurrence_id="occ-dr-1",
            expected_attempt_count=9,
            occurred_at=DEADLINE,
            claim_token="token-rotated",
            manifest=manifest,
        )
        assert sidecar.accept_prepare_manifest(stale) == original

        # Replay after the parent went terminal.
        store.job_repository().apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="fail-1",
                expected_attempt_count=1,
                occurred_at=FAIL_AT,
                claim_token=OWNER[1],
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DEADLINE_EXPIRED,
                    error_scope=ErrorScope.OCCURRENCE,
                ),
            ),
        )
        assert sidecar.accept_prepare_manifest(command) == original
        assert len(_manifest_rows(tmp_path / "prepare.db")) == 1


def test_changed_manifest_semantics_conflicts_and_never_duplicates(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        first = sidecar.accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
        rivals = (
            _build_manifest(scene, work_items=_work_items(1)),
            _build_manifest(
                scene,
                inputs=(
                    SidecarPrepareInputRef(
                        input_id="in-x", ref="runs/run-1/in-x.json", sha256=SHA_B
                    ),
                ),
            ),
            _build_manifest(
                scene,
                work_plan=SidecarPrepareWorkPlanRef(
                    plan_id=derive_sidecar_prepare_work_plan_id(SHA_B),
                    ref="runs/run-1/plan-2.json",
                    sha256=SHA_B,
                ),
            ),
        )
        for rival in rivals:
            with pytest.raises(SidecarPrepareManifestConflict):
                sidecar.accept_prepare_manifest(_accept_command(rival))
        rows = _manifest_rows(tmp_path / "prepare.db")
        assert len(rows) == 1
        assert rows[0][0] == first.manifest.manifest_id
        conn = sqlite3.connect(str(tmp_path / "prepare.db"))
        try:
            assert conn.execute(
                "SELECT COUNT(DISTINCT intent_checkpoint_id) FROM "
                "daily_review_sidecar_prepare_manifests"
            ).fetchone()[0] == 1
        finally:
            conn.close()


def test_replay_after_reclaim_by_replacement_owner(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene)
        original = sidecar.accept_prepare_manifest(_accept_command(manifest))

        # Reclaim to a replacement owner and start attempt two.
        repo = store.job_repository()
        repo.apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-1",
                expected_attempt_count=1,
                occurred_at=LEASE_UNTIL,
                lease_owner=OWNER_B[0],
                claim_token=OWNER_B[1],
                lease_until=DEADLINE - timedelta(minutes=1),
            ),
        )
        repo.apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-2",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL,
                claim_token=OWNER_B[1],
            ),
        )
        # The identical manifest replays with the original metadata; the
        # old owner's stale command also only replays.
        assert sidecar.accept_prepare_manifest(
            _accept_command(
                manifest, attempt=2, claim_token=OWNER_B[1], occurred_at=LEASE_UNTIL
            )
        ) == original
        with pytest.raises(SidecarPrepareManifestConflict):
            sidecar.accept_prepare_manifest(
                _accept_command(_build_manifest(scene, work_items=_work_items(1)))
            )
        assert len(_manifest_rows(tmp_path / "prepare.db")) == 1


# -- matrix 7: races ----------------------------------------------------------


def test_concurrent_equal_accept_race_yields_one_row_and_equal_records(tmp_path):
    path = tmp_path / "race.db"
    with _intent_scene(tmp_path, "race.db") as (_, scene):
        equal = _build_manifest(scene, work_items=_work_items(2))

    results: list = []
    errors: list[BaseException] = []
    gate = threading.Barrier(2)
    threads = [
        threading.Thread(
            target=_gated_acceptor(
                tmp_path, "race.db", equal, gate, results, errors
            )
        ),
        threading.Thread(
            target=_gated_acceptor(
                tmp_path, "race.db", equal, gate, results, errors
            )
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert len(results) == 2
    assert results[0] == results[1]
    assert len(_manifest_rows(path)) == 1


def test_concurrent_conflicting_accept_race_on_a_fresh_store(tmp_path):
    # A fresh store holding no manifest yet: two different manifests
    # race from two connections and threads, so the loser reaches the
    # replay edge against the winner's own row, not a pre-seeded one.
    # Exactly one write winner, one typed conflict, one row.
    path = tmp_path / "conflict-race.db"
    with _intent_scene(tmp_path, "conflict-race.db") as (_, scene):
        equal = _build_manifest(scene, work_items=_work_items(2))

    conflicting = _build_manifest(scene, work_items=_work_items(1))
    assert conflicting.manifest_fingerprint != equal.manifest_fingerprint

    results: list = []
    errors: list[BaseException] = []
    gate = threading.Barrier(2)
    threads = [
        threading.Thread(
            target=_gated_acceptor(
                tmp_path, "conflict-race.db", equal, gate, results, errors
            )
        ),
        threading.Thread(
            target=_gated_acceptor(
                tmp_path, "conflict-race.db", conflicting, gate, results, errors
            )
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) + len(errors) == 2
    conflicts = [
        exc for exc in errors if isinstance(exc, SidecarPrepareManifestConflict)
    ]
    assert len(conflicts) == 1
    assert len(errors) == 1
    assert len(results) == 1
    rows = _manifest_rows(path)
    assert len(rows) == 1
    stored_id = rows[0][0]
    assert stored_id in {equal.manifest_id, conflicting.manifest_id}
    assert results[0].manifest.manifest_id == stored_id


def test_locked_database_returns_store_error_and_read_resolves(tmp_path):
    path = tmp_path / "locked.db"
    with _intent_scene(tmp_path, "locked.db") as (store, scene):
        sidecar = store.sidecar_repository()
        store.conn.execute("PRAGMA busy_timeout = 0")
        rival = sqlite3.connect(str(path), isolation_level=None)
        try:
            rival.execute("BEGIN IMMEDIATE")
            with pytest.raises(SidecarStoreError):
                sidecar.accept_prepare_manifest(
                    _accept_command(_build_manifest(scene))
                )
        finally:
            rival.execute("ROLLBACK")
            rival.close()
            store.conn.execute("PRAGMA busy_timeout = 5000")
        assert _manifest_rows(path) == []
        record = sidecar.accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
        assert sidecar.get_prepare_manifest("occ-dr-1") == record


# -- matrix 8: ownership fences -----------------------------------------------


def test_ownership_and_window_boundaries_are_exact(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene)

        def rejects(command, fragment):
            with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
                sidecar.accept_prepare_manifest(command)
            assert fragment in str(excinfo.value)

        rejects(
            _accept_command(manifest, attempt=2), "expected attempt count"
        )
        rejects(
            _accept_command(manifest, claim_token="token-b"), "claim token"
        )
        rejects(
            _accept_command(manifest, occurred_at=LEASE_UNTIL),
            "equality at lease expiry",
        )
        rejects(
            _accept_command(manifest, occurred_at=LEASE_UNTIL + MICROSECOND),
            "must precede the parent job's lease_until",
        )
        rejects(
            _accept_command(manifest, occurred_at=SCHEDULED_AT - MICROSECOND),
            "cannot precede the parent job's scheduled_at",
        )
        rejects(
            _accept_command(manifest, occurred_at=INTENT_AT - MICROSECOND),
            "cannot predate the prepare intent",
        )
        # A correct command still accepts after all the rejections.
        assert sidecar.accept_prepare_manifest(_accept_command(manifest))
        assert len(_manifest_rows(tmp_path / "prepare.db")) == 1


def test_store_clock_fence_equality_accepts_and_microsecond_future_rejects(
    tmp_path, monkeypatch
):
    with _intent_scene(tmp_path, "clock-equal.db") as (store, scene):
        sidecar = store.sidecar_repository()
        monkeypatch.setattr(repository_module, "datetime", _FixedClockDatetime)
        # Equality with the sampled store time is the stable boundary:
        # recorded_at == accepted_at commits and stays readable.
        record = sidecar.accept_prepare_manifest(
            _accept_command(_build_manifest(scene), occurred_at=STORE_CLOCK)
        )
        assert record.accepted_at == STORE_CLOCK
        assert record.recorded_at == STORE_CLOCK
        assert sidecar.get_prepare_manifest("occ-dr-1") == record

    with _intent_scene(tmp_path, "clock-future.db") as (store, scene):
        sidecar = store.sidecar_repository()
        monkeypatch.setattr(repository_module, "datetime", _FixedClockDatetime)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            sidecar.accept_prepare_manifest(
                _accept_command(
                    _build_manifest(scene), occurred_at=STORE_CLOCK + MICROSECOND
                )
            )
        assert "store's own clock" in str(excinfo.value)
        assert _manifest_rows(tmp_path / "clock-future.db") == []
        assert sidecar.get_prepare_manifest("occ-dr-1") is None


def test_in_window_future_command_time_cannot_create_a_self_corrupting_row(
    tmp_path, monkeypatch
):
    with _intent_scene(tmp_path, "skew.db") as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene)
        monkeypatch.setattr(repository_module, "datetime", _FixedClockDatetime)
        # Five minutes ahead of the store clock yet inside every
        # scheduled/lease/deadline/intent fence: still fenced, because
        # the row it would create violates the recorded_at >=
        # accepted_at read invariant against its own metadata.
        skewed = STORE_CLOCK + timedelta(minutes=5)
        assert scene.intent.occurred_at < skewed < LEASE_UNTIL
        assert skewed < DEADLINE
        with pytest.raises(SidecarPrepareManifestRejection):
            sidecar.accept_prepare_manifest(
                _accept_command(manifest, occurred_at=skewed)
            )
        assert _manifest_rows(tmp_path / "skew.db") == []
        assert sidecar.get_prepare_manifest("occ-dr-1") is None
        # The same manifest at an in-store-window time commits and reads.
        record = sidecar.accept_prepare_manifest(
            _accept_command(manifest, occurred_at=STORE_CLOCK)
        )
        assert sidecar.get_prepare_manifest("occ-dr-1") == record
        assert len(_manifest_rows(tmp_path / "skew.db")) == 1


def test_record_and_codec_enforce_the_recorded_at_invariant(tmp_path):
    # Direct invalid record construction fails closed; equality is the
    # stable boundary and constructs.
    with _intent_scene(tmp_path) as (_, scene):
        manifest = _build_manifest(scene)
        with pytest.raises(ValueError, match="recorded_at must not precede"):
            SidecarPrepareManifestRecord(
                manifest=manifest,
                authorized_attempt_count=1,
                accepted_at=ACCEPT_AT,
                recorded_at=ACCEPT_AT - MICROSECOND,
            )
        assert SidecarPrepareManifestRecord(
            manifest=manifest,
            authorized_attempt_count=1,
            accepted_at=ACCEPT_AT,
            recorded_at=ACCEPT_AT,
        )

    # A persisted row whose recorded_at predates accepted_at fails
    # closed in the strict codec itself, before any repository-level
    # lineage revalidation could run.
    path = tmp_path / "inverted.db"
    with _intent_scene(tmp_path, "inverted.db") as (store, scene):
        record = store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
    row = _manifest_row_dict(path)
    assert row["recorded_at"] >= row["accepted_at"]
    inverted = dict(row)
    inverted["recorded_at"] = format_utc(record.accepted_at - MICROSECOND)
    with pytest.raises(SidecarPrepareManifestCorruption):
        decode_sidecar_prepare_manifest_row(inverted)


def test_non_running_parents_fail_closed(tmp_path):
    # Scheduled parent: never claimed, no intent exists, so the fence is
    # the missing intent plus the ownership rule on the stored parent.
    with _open(tmp_path, "scheduled.db") as store:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            store.sidecar_repository().accept_prepare_manifest(
                _accept_command(_build_manifest(_fake_scene(job)))
            )
        assert "sequence-1 prepare intent checkpoint to exist" in str(excinfo.value)
        assert _manifest_rows(tmp_path / "scheduled.db") == []

    # Claimed but not started: the intent cannot exist under a
    # claimed parent (append requires running), so the intent fence
    # fires; the ownership rule is exercised over a synthetic intent
    # bound to the claimed projection via the lineage matrix below.
    with _open(tmp_path, "claimed.db") as store:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        store.job_repository().apply_transition(
            "job-dr-1", _claim("job-dr-1", "claim-1", OWNER)
        )
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            store.sidecar_repository().accept_prepare_manifest(
                _accept_command(_build_manifest(_fake_scene(job)))
            )
        assert "sequence-1 prepare intent checkpoint to exist" in str(excinfo.value)
        assert _manifest_rows(tmp_path / "claimed.db") == []


def test_terminal_parent_and_final_attempt_boundaries(tmp_path):
    # Terminal parent after the intent: new acceptance rejects.
    with _intent_scene(tmp_path, "terminal.db") as (store, scene):
        store.job_repository().apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="fail-1",
                expected_attempt_count=1,
                occurred_at=FAIL_AT,
                claim_token=OWNER[1],
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DEADLINE_EXPIRED,
                    error_scope=ErrorScope.OCCURRENCE,
                ),
            ),
        )
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            store.sidecar_repository().accept_prepare_manifest(
                _accept_command(_build_manifest(scene))
            )
        assert "currently running" in str(excinfo.value)
        assert _manifest_rows(tmp_path / "terminal.db") == []

    # A parent running its final authorized attempt remains valid
    # acceptance authority.
    with _intent_scene(tmp_path, "final.db", max_attempts=1) as (store, scene):
        record = store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
        assert record.authorized_attempt_count == 1

    # Lease exactly at the deadline: equality at either boundary rejects.
    with _intent_scene(
        tmp_path,
        "edge.db",
        deadline=LEASE_UNTIL,
    ) as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene)
        with pytest.raises(SidecarPrepareManifestRejection):
            sidecar.accept_prepare_manifest(
                _accept_command(manifest, occurred_at=LEASE_UNTIL)
            )
        with pytest.raises(SidecarPrepareManifestRejection):
            sidecar.accept_prepare_manifest(
                _accept_command(manifest, occurred_at=LEASE_UNTIL + MICROSECOND)
            )
        assert _manifest_rows(tmp_path / "edge.db") == []


def test_requeue_reclaim_then_old_owner_is_fenced(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        repo = store.job_repository()
        repo.apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-1",
                expected_attempt_count=1,
                occurred_at=LEASE_UNTIL,
                lease_owner=OWNER_B[0],
                claim_token=OWNER_B[1],
                lease_until=DEADLINE - timedelta(minutes=1),
            ),
        )
        repo.apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-2",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL,
                claim_token=OWNER_B[1],
            ),
        )
        with pytest.raises(SidecarPrepareManifestRejection):
            sidecar.accept_prepare_manifest(
                _accept_command(_build_manifest(scene), attempt=1)
            )
        with pytest.raises(SidecarPrepareManifestRejection):
            sidecar.accept_prepare_manifest(
                _accept_command(
                    _build_manifest(scene), attempt=2, claim_token=OWNER[1]
                )
            )
        record = sidecar.accept_prepare_manifest(
            _accept_command(
                _build_manifest(scene), attempt=2, claim_token=OWNER_B[1]
            )
        )
        assert record.authorized_attempt_count == 2


# -- matrix 9: prefix fences --------------------------------------------------


def test_prefix_fences_empty_and_advanced_chains(tmp_path):
    # No intent at all: rejection with the no-intent message.
    with _open(tmp_path, "nointent.db") as store:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            store.sidecar_repository().accept_prepare_manifest(
                _accept_command(_build_manifest(_fake_scene(job)))
            )
        assert "sequence-1 prepare intent checkpoint to exist" in str(excinfo.value)
        assert _manifest_rows(tmp_path / "nointent.db") == []

    # An advanced chain (two or more rows) with no manifest recorded
    # yet rejects new acceptance: no late backfill exists. Once a row
    # exists, identical replay still succeeds (covered by the replay
    # matrix) while changed semantics conflicts.
    with _intent_scene(tmp_path, "advanced.db") as (store, scene):
        sidecar = store.sidecar_repository()
        sidecar.append_checkpoint(_completed_command(scene.intent))
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            sidecar.accept_prepare_manifest(
                _accept_command(_build_manifest(scene))
            )
        assert "no late manifest registration" in str(excinfo.value)
        assert _manifest_rows(tmp_path / "advanced.db") == []

    with _intent_scene(tmp_path, "occupied.db") as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene)
        original = sidecar.accept_prepare_manifest(_accept_command(manifest))
        sidecar.append_checkpoint(_completed_command(scene.intent))
        with pytest.raises(SidecarPrepareManifestConflict):
            sidecar.accept_prepare_manifest(
                _accept_command(_build_manifest(scene, work_items=_work_items(1)))
            )
        assert sidecar.accept_prepare_manifest(
            _accept_command(manifest)
        ) == original
        assert len(_manifest_rows(tmp_path / "occupied.db")) == 1


def _fake_scene(job: DomainJob) -> SimpleNamespace:
    """A scene whose intent fields are placeholders: used only for
    cases that must reject before the intent binding matters."""

    return SimpleNamespace(
        job=job,
        intent=SimpleNamespace(
            occurrence_id=job.identity.subject_id,
            checkpoint_id="drscp_" + "0" * 64,
            semantic_fingerprint=SHA_A,
            operation_key="op-prepare",
            idempotency_key="pi-1",
            evidence=(SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_B),),
        ),
        parent_fingerprint=daily_review_sidecar_parent_fingerprint(job),
    )


def test_unregistered_occurrence_and_malformed_lookup_reject(tmp_path):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        missing_job = replace(
            scene.job, identity=replace(scene.job.identity, subject_id="occ-missing")
        )
        with pytest.raises(SidecarPrepareManifestRejection):
            sidecar.accept_prepare_manifest(
                _accept_command(_build_manifest(_fake_scene(missing_job)))
            )
        with pytest.raises(TypeError):
            sidecar.accept_prepare_manifest("not-a-command")
        with pytest.raises(ValueError):
            sidecar.get_prepare_manifest("")
        assert sidecar.get_prepare_manifest("occ-missing") is None


# -- matrix 10: TOCTOU --------------------------------------------------------


def _sql_append_prepare_completed(conn, intent: SidecarCheckpointRecord) -> None:
    """Write one codec-correct sequence-2 row the v9-era writer shape."""

    occurred_at = intent.occurred_at + timedelta(minutes=1)
    fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id=intent.occurrence_id,
        parent_job_id=intent.parent_job_id,
        sequence=2,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.COMPLETED,
        operation_key=intent.operation_key,
        authorized_attempt_count=intent.authorized_attempt_count,
        occurred_at=occurred_at,
        predecessor_checkpoint_id=intent.checkpoint_id,
        predecessor_fingerprint=intent.semantic_fingerprint,
        evidence=(SidecarEvidenceRef(ref="evidence://prepared", sha256=SHA_B),),
    )
    checkpoint_id = derive_sidecar_checkpoint_id(
        intent.occurrence_id, "pc-toctou", fingerprint
    )
    conn.execute(
        """
        INSERT INTO daily_review_sidecar_checkpoints (
          checkpoint_id, occurrence_id, checkpoint_schema_version,
          sequence, phase, kind, idempotency_key, operation_key,
          semantic_fingerprint, authorized_attempt_count, occurred_at,
          recorded_at, predecessor_checkpoint_id,
          predecessor_fingerprint, evidence_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            checkpoint_id,
            intent.occurrence_id,
            1,
            2,
            SidecarPhase.PREPARE.value,
            SidecarCheckpointKind.COMPLETED.value,
            "pc-toctou",
            intent.operation_key,
            fingerprint,
            intent.authorized_attempt_count,
            format_utc(occurred_at),
            format_utc(occurred_at + timedelta(minutes=1)),
            intent.checkpoint_id,
            intent.semantic_fingerprint,
            encode_sidecar_evidence(
                (SidecarEvidenceRef(ref="evidence://prepared", sha256=SHA_B),)
            ),
        ),
    )


def _sql_fail_parent(conn, job_id: str) -> None:
    """Apply one codec-correct FAIL transition via raw SQL."""

    from trader.persistence.job_events import (
        JOB_TRANSITION_EVENT_SCHEMA_VERSION,
        encode_event_payloads,
        job_transition_semantic_fingerprint,
    )
    from trader.persistence.job_repository import decode_job_snapshot

    row = conn.execute(
        "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
    ).fetchone()
    job = decode_job_snapshot(row)
    command = JobTransition(
        kind=JobTransitionKind.FAIL,
        idempotency_key="toctou-fail",
        expected_attempt_count=job.attempt_count,
        occurred_at=FAIL_AT,
        claim_token=job.claim_token,
        error_classification=ErrorClassification(
            error_class=ErrorClass.DEADLINE_EXPIRED,
            error_scope=ErrorScope.OCCURRENCE,
        ),
    )
    result = apply_job_transition(job, command)
    prior_json, command_json, result_json = encode_event_payloads(
        job, command, result
    )
    count = conn.execute(
        "SELECT COUNT(*) FROM job_transition_events WHERE job_id = ?",
        (job_id,),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO job_transition_events (
          schema_version, job_id, sequence, idempotency_key, fingerprint,
          prior_job_json, command_json, result_json, prior_status,
          result_status, prior_attempt_count, result_attempt_count,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            JOB_TRANSITION_EVENT_SCHEMA_VERSION,
            job_id,
            count + 1,
            command.idempotency_key,
            job_transition_semantic_fingerprint(command),
            prior_json,
            command_json,
            result_json,
            result.prior_status.value,
            result.result_status.value,
            result.prior_attempt_count,
            result.result_attempt_count,
            format_utc(datetime.now(UTC)),
        ),
    )
    failed = result.job
    classification = failed.error_classification
    conn.execute(
        """
        UPDATE jobs
        SET status = ?, attempt_count = ?, lease_owner = NULL,
            claim_token = NULL, lease_until = NULL, output_ref = NULL,
            output_hash = NULL, error_class = ?, error_scope = ?,
            completed_at = ?
        WHERE job_id = ?
        """,
        (
            failed.status.value,
            failed.attempt_count,
            None if classification is None else classification.error_class.value,
            None if classification is None else classification.error_scope.value,
            format_utc(failed.completed_at),
            job_id,
        ),
    )


def test_toctou_chain_advance_lands_in_revalidation_and_rejects(
    tmp_path, monkeypatch
):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        # The external read sees the valid one-row prefix.
        assert sidecar.get("occ-dr-1").checkpoints[-1].sequence == 1
        state = {"armed": True}
        original = repository_module.decode_sidecar_occurrence_row

        def hook(row):
            if state["armed"]:
                state["armed"] = False
                _sql_append_prepare_completed(sidecar._conn, scene.intent)
            return original(row)

        monkeypatch.setattr(
            repository_module, "decode_sidecar_occurrence_row", hook
        )
        try:
            with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
                sidecar.accept_prepare_manifest(
                    _accept_command(_build_manifest(scene))
                )
            assert "no late manifest registration" in str(excinfo.value)
        finally:
            monkeypatch.undo()
        # The stale command never committed a manifest row.
        assert _manifest_rows(tmp_path / "prepare.db") == []


def test_toctou_parent_advance_lands_in_revalidation_and_rejects(
    tmp_path, monkeypatch
):
    with _intent_scene(tmp_path) as (store, scene):
        sidecar = store.sidecar_repository()
        state = {"armed": True}
        original = repository_module.decode_sidecar_occurrence_row

        def hook(row):
            if state["armed"]:
                state["armed"] = False
                _sql_fail_parent(sidecar._conn, "job-dr-1")
            return original(row)

        monkeypatch.setattr(
            repository_module, "decode_sidecar_occurrence_row", hook
        )
        try:
            with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
                sidecar.accept_prepare_manifest(
                    _accept_command(_build_manifest(scene))
                )
            assert "currently running" in str(excinfo.value)
        finally:
            monkeypatch.undo()
        assert _manifest_rows(tmp_path / "prepare.db") == []


# -- matrix 11: commit uncertainty and read-after ------------------------------


class _FailingConn:
    """Connection proxy that injects failures at chosen SQL boundaries."""

    def __init__(self, conn, fail_prefixes: tuple[str, ...]) -> None:
        self._conn = conn
        self._fail_prefixes = fail_prefixes

    def execute(self, sql, *args):
        for prefix in self._fail_prefixes:
            if sql.strip().upper().startswith(prefix):
                raise sqlite3.OperationalError("injected failure")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_failure_injection_returns_no_record_and_read_resolves(tmp_path):
    path = tmp_path / "inject.db"
    with _intent_scene(tmp_path, "inject.db") as (store, scene):
        sidecar = store.sidecar_repository()
        manifest = _build_manifest(scene)
        command = _accept_command(manifest)

        # Before insert: the lineage validator itself fails.
        original_validator = repository_module.validate_sidecar_checkpoint_chain

        def poisoned(*args, **kwargs):
            raise RuntimeError("injected before insert")

        repository_module.validate_sidecar_checkpoint_chain = poisoned
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.accept_prepare_manifest(command)
        finally:
            repository_module.validate_sidecar_checkpoint_chain = (
                original_validator
            )
        assert sidecar.get_prepare_manifest("occ-dr-1") is None

        real_conn = sidecar._conn
        # After insert / before commit: the COMMIT boundary fails.
        sidecar._conn = _FailingConn(real_conn, ("COMMIT",))
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.accept_prepare_manifest(command)
        finally:
            sidecar._conn = real_conn
        assert sidecar.get_prepare_manifest("occ-dr-1") is None

        # At insert: the write itself fails.
        sidecar._conn = _FailingConn(
            real_conn, ("INSERT INTO DAILY_REVIEW_SIDECAR_PREPARE_MANIFESTS",)
        )
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.accept_prepare_manifest(command)
        finally:
            sidecar._conn = real_conn
        assert sidecar.get_prepare_manifest("occ-dr-1") is None

        # The exact retry then commits, and the strict read resolves it.
        record = sidecar.accept_prepare_manifest(command)
        assert sidecar.get_prepare_manifest("occ-dr-1") == record
        assert len(_manifest_rows(path)) == 1


def test_rollback_failure_leaves_outcome_resolvable_by_reopen(tmp_path):
    path = tmp_path / "rollback-failure.db"
    with _intent_scene(tmp_path, "rollback-failure.db") as (store, scene):
        sidecar = store.sidecar_repository()
        command = _accept_command(_build_manifest(scene))
        real_conn = sidecar._conn
        original_validator = repository_module.validate_sidecar_checkpoint_chain

        def poisoned(*args, **kwargs):
            raise RuntimeError("injected primary failure")

        repository_module.validate_sidecar_checkpoint_chain = poisoned
        sidecar._conn = _FailingConn(real_conn, ("ROLLBACK",))
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.accept_prepare_manifest(command)
        finally:
            repository_module.validate_sidecar_checkpoint_chain = (
                original_validator
            )
            sidecar._conn = real_conn

    # The abandoned connection cannot resolve anything further; the
    # follow-up strict read over a fresh connection resolves the truth.
    with _open(tmp_path, "rollback-failure.db") as reopened:
        assert reopened.sidecar_repository().get_prepare_manifest("occ-dr-1") is None
        record = reopened.sidecar_repository().accept_prepare_manifest(command)
        assert reopened.sidecar_repository().get_prepare_manifest("occ-dr-1") == record
        assert len(_manifest_rows(path)) == 1


# -- matrix 12: corruption -----------------------------------------------------


def test_every_column_tamper_fails_closed(tmp_path):
    path = tmp_path / "corrupt.db"
    with _intent_scene(tmp_path, "corrupt.db") as (store, scene):
        sidecar = store.sidecar_repository()
        record = sidecar.accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
    original = _manifest_row_dict(path)

    def tamper(column, value):
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                f"UPDATE daily_review_sidecar_prepare_manifests "
                f"SET {column} = ?",
                (value,),
            )
            conn.commit()
        finally:
            conn.close()

    def restore():
        conn = sqlite3.connect(str(path))
        try:
            for column, value in original.items():
                conn.execute(
                    f"UPDATE daily_review_sidecar_prepare_manifests "
                    f"SET {column} = ?",
                    (value,),
                )
            conn.commit()
        finally:
            conn.close()

    text_tampers = {
        "manifest_id": "drspm_" + "ab" * 32,
        "parent_job_id": "job-other",
        "parent_job_fingerprint": "e" * 64,
        "intent_checkpoint_id": "drscp_" + "ab" * 32,
        "intent_fingerprint": "e" * 64,
        "intent_operation_key": "op-other",
        "intent_idempotency_key": "pi-other",
        "manifest_fingerprint": "e" * 64,
        "work_plan_id": "drspmw_" + "ab" * 32,
        "work_plan_sha256": "e" * 64,
        "accepted_at": format_utc(INTENT_AT - timedelta(seconds=1)),
        "recorded_at": format_utc(ACCEPT_AT - timedelta(seconds=1)),
    }
    int_tampers = {
        "input_count": 9,
        "work_item_count": 9,
        "task_count": 9,
        "output_expectation_count": 9,
        "authorized_attempt_count": 9,
    }
    check_fenced_tampers = {
        "manifest_schema_version": 2,
        "producer_contract_version": 2,
    }
    with _open(tmp_path, "corrupt.db") as store:
        sidecar = store.sidecar_repository()
        # A tampered occurrence binding hides the row from the valid
        # lookup and fails closed under the tampered id: the
        # registration it names does not exist.
        tamper("occurrence_id", "occ-missing")
        with pytest.raises(SidecarPrepareManifestCorruption):
            sidecar.get_prepare_manifest("occ-missing")
        assert sidecar.get_prepare_manifest("occ-dr-1") is None
        restore()
        assert sidecar.get_prepare_manifest("occ-dr-1") == record
        for column, value in text_tampers.items():
            tamper(column, value)
            with pytest.raises(SidecarPrepareManifestCorruption):
                sidecar.get_prepare_manifest("occ-dr-1")
            restore()
            assert sidecar.get_prepare_manifest("occ-dr-1") == record
        for column, value in int_tampers.items():
            tamper(column, value)
            with pytest.raises(SidecarPrepareManifestCorruption):
                sidecar.get_prepare_manifest("occ-dr-1")
            restore()
            assert sidecar.get_prepare_manifest("occ-dr-1") == record
        for column, value in check_fenced_tampers.items():
            with pytest.raises(sqlite3.IntegrityError):
                tamper(column, value)
            restore()
            assert sidecar.get_prepare_manifest("occ-dr-1") == record
        with pytest.raises(sqlite3.IntegrityError):
            tamper("producer_contract", "other.prepare")
        restore()
        assert sidecar.get_prepare_manifest("occ-dr-1") == record


def test_payload_tampering_fails_closed(tmp_path):
    path = tmp_path / "payload.db"
    with _intent_scene(tmp_path, "payload.db") as (store, scene):
        record = store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
    original = _manifest_row_dict(path)["payload_json"]

    def swap_payload(text):
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                "UPDATE daily_review_sidecar_prepare_manifests "
                "SET payload_json = ?",
                (text,),
            )
            conn.commit()
        finally:
            conn.close()

    variants = {
        "malformed": "{",
        "noncanonical": json.dumps(
            json.loads(original), sort_keys=True, indent=2
        ),
        "duplicate-key": json.dumps(json.loads(original), sort_keys=True).replace(
            '"occurrence_id":', '"occurrence_id":"occ-dr-1","occurrence_id":',
            1,
        ),
        "extra-key": json.dumps(
            {**json.loads(original), "extra": 1}, sort_keys=True,
            separators=(",", ":"),
        ),
        "missing-key": json.dumps(
            {
                key: value
                for key, value in json.loads(original).items()
                if key != "inputs"
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
        "empty-inputs": json.dumps(
            {**json.loads(original), "inputs": []},
            sort_keys=True,
            separators=(",", ":"),
        ),
    }
    with _open(tmp_path, "payload.db") as store:
        sidecar = store.sidecar_repository()
        for label, text in variants.items():
            swap_payload(text)
            with pytest.raises(SidecarPrepareManifestCorruption):
                sidecar.get_prepare_manifest("occ-dr-1")
            swap_payload(original)
            assert sidecar.get_prepare_manifest("occ-dr-1") == record


def test_nested_payload_corruption_fails_closed_at_every_level(tmp_path):
    # Missing, extra, and wrong-typed keys at every nested payload
    # level — parent identity, evidence item, input item, work plan,
    # work item, task, route, blind packet, output — each reject as
    # typed corruption and restore to the readable exact record.
    path = tmp_path / "nested-payload.db"
    with _intent_scene(tmp_path, "nested-payload.db") as (store, scene):
        record = store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene, work_items=_work_items(2)))
        )
    original = _manifest_row_dict(path)["payload_json"]

    def nested_levels(payload) -> dict[str, dict]:
        """The mutable mapping of each nested payload level."""

        task = payload["work_items"][0]["tasks"][0]
        return {
            "parent_job_identity": payload["parent_job_identity"],
            "intent_evidence-item": payload["intent_evidence"][0],
            "input-item": payload["inputs"][0],
            "work_plan": payload["work_plan"],
            "work_item": payload["work_items"][0],
            "task": task,
            "route": task["route"],
            "blind_packet": task["blind_packet"],
            "output": task["outputs"][0],
        }

    def variants():
        levels = nested_levels(json.loads(original))
        for level in levels:
            for key in sorted(levels[level]):
                dropped = json.loads(original)
                del nested_levels(dropped)[level][key]
                yield f"{level}: drop {key}", canonical_json(dropped)
                mistyped = json.loads(original)
                value = nested_levels(mistyped)[level][key]
                nested_levels(mistyped)[level][key] = (
                    [] if isinstance(value, dict)
                    else {} if isinstance(value, list)
                    else True
                )
                yield f"{level}: wrong-type {key}", canonical_json(mistyped)
            extra = json.loads(original)
            nested_levels(extra)[level]["unexpected"] = 1
            yield f"{level}: extra key", canonical_json(extra)

    def swap_payload(text):
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                "UPDATE daily_review_sidecar_prepare_manifests "
                "SET payload_json = ?",
                (text,),
            )
            conn.commit()
        finally:
            conn.close()

    with _open(tmp_path, "nested-payload.db") as store:
        sidecar = store.sidecar_repository()
        for label, text in variants():
            swap_payload(text)
            with pytest.raises(SidecarPrepareManifestCorruption):
                sidecar.get_prepare_manifest("occ-dr-1")
            swap_payload(original)
            assert sidecar.get_prepare_manifest("occ-dr-1") == record, label


def test_lineage_corruption_blocks_reads_and_acceptance(tmp_path):
    path = tmp_path / "lineage.db"
    with _intent_scene(tmp_path, "lineage.db") as (store, scene):
        store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
    # The referenced occurrence registration disappears while the
    # manifest row remains (the mutate connection runs FK-off).
    _mutate(
        path,
        "DELETE FROM daily_review_sidecar_checkpoints",
        "DELETE FROM daily_review_sidecar_occurrences",
    )
    with _open(tmp_path, "lineage.db") as store:
        with pytest.raises(SidecarPrepareManifestCorruption):
            store.sidecar_repository().get_prepare_manifest("occ-dr-1")

    # A registration whose parent projection mutated under the stored
    # fingerprint is corruption, never a new occurrence truth.
    path_two = tmp_path / "lineage2.db"
    with _intent_scene(tmp_path, "lineage2.db") as (store, scene):
        store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene))
        )
    _mutate(
        path_two,
        "UPDATE jobs SET input_hash = '" + "e" * 64 + "' WHERE job_id = 'job-dr-1'",
    )
    with _open(tmp_path, "lineage2.db") as store:
        from trader.persistence.errors import JobEventCorruption, PersistenceError

        with pytest.raises(
            (JobEventCorruption, SidecarOccurrenceCorruption, PersistenceError)
        ):
            store.sidecar_repository().get_prepare_manifest("occ-dr-1")


# -- matrix 13: secret safety ---------------------------------------------------


def test_claim_token_never_leaks_through_repr_errors_or_rows(tmp_path):
    token = "super-secret-token"
    owner = ("worker-a", token)
    with _intent_scene(tmp_path, owner=owner) as (store, scene):
        sidecar = store.sidecar_repository()
        command = _accept_command(_build_manifest(scene), claim_token=token)
        assert token not in repr(command)
        assert token not in repr(command.manifest)

        # Fixed rejection texts never echo digests, refs, ids, or keys;
        # the drift rejection is checked before any row exists.
        drift = _build_manifest(scene, intent_operation_key="op-secret-op")
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            sidecar.accept_prepare_manifest(_accept_command(drift))
        text = str(excinfo.value)
        assert "op-secret-op" not in text
        assert command.manifest.manifest_fingerprint not in text
        assert command.manifest.manifest_id not in text
        assert "runs/run-1" not in text
        assert excinfo.value.__cause__ is None

        record = sidecar.accept_prepare_manifest(command)
        assert token not in repr(record)

        # Persisted bytes contain no claim-token material.
        conn = sqlite3.connect(str(tmp_path / "prepare.db"))
        try:
            dump = "\n".join(
                str(row)
                for table in (
                    "daily_review_sidecar_prepare_manifests",
                    "daily_review_sidecar_checkpoints",
                    "daily_review_sidecar_occurrences",
                )
                for row in conn.execute(f"SELECT * FROM {table}")
            )
        finally:
            conn.close()
        assert token not in dump

        with pytest.raises(SidecarPrepareManifestConflict) as conflict:
            sidecar.accept_prepare_manifest(
                _accept_command(
                    _build_manifest(scene, work_items=_work_items(1)),
                    claim_token=token,
                )
            )
        assert token not in str(conflict.value)
        assert conflict.value.__cause__ is None


def test_value_rejections_are_secret_safe_with_suppressed_chains(tmp_path):
    with _intent_scene(tmp_path) as (_, scene):
        manifest = _build_manifest(scene)
        secret_digest = "f" * 64
        cases = (
            (ValueError, lambda: replace(manifest, manifest_fingerprint=secret_digest)),
            (ValueError, lambda: replace(manifest, intent_fingerprint=secret_digest)),
            (ValueError, lambda: replace(manifest, producer_contract="secret.prepare")),
            (ValueError, lambda: replace(manifest, work_items=("not-a-work-item",))),
        )
        for _, builder in cases:
            with pytest.raises(ValueError) as excinfo:
                builder()
            text = str(excinfo.value)
            assert secret_digest not in text
            assert "secret.prepare" not in text
            assert excinfo.value.__cause__ is None


# -- matrix 14: AST/import/API guards -------------------------------------------


_ALLOWED_JOBS_MODULE_ROOTS = {
    "__future__",
    "dataclasses",
    "datetime",
    "hashlib",
    "json",
    "trader.jobs.daily_review_sidecar",
    "trader.jobs.job",
}

_ALLOWED_CODEC_ROOTS = {
    "__future__",
    "datetime",
    "json",
    "typing",
    "trader.jobs",
    "trader.persistence.errors",
    "trader.persistence.serialization",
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


def test_new_modules_import_only_the_allowed_surface():
    jobs_source = Path(
        repository_module.__file__
    ).parent.parent / "jobs" / "daily_review_sidecar_prepare.py"
    codec_source = (
        Path(repository_module.__file__).parent / "sidecar_prepare_manifest.py"
    )
    assert _import_roots(jobs_source) <= _ALLOWED_JOBS_MODULE_ROOTS
    assert _import_roots(codec_source) <= _ALLOWED_CODEC_ROOTS
    for source in (jobs_source, codec_source):
        text = source.read_text(encoding="utf-8")
        for forbidden in (
            "sqlite3",
            "subprocess",
            "socket",
            "threading",
            "import os",
            "prefect",
            "trader.agents",
            "trader.application",
            "CandidateStore",
            "AUTO_POLYMARKET_DB_PATH",
            "data/trader.db",
            "GatewayOutcome",
            "SidecarPhaseEffectProof",
            "append_checkpoint",
        ):
            assert forbidden not in text, (source.name, forbidden)


def test_repository_surface_and_no_checkpoint_authority_in_new_methods():
    from trader.persistence.sidecar_repository import DailyReviewSidecarRepository

    public = {
        name
        for name in dir(DailyReviewSidecarRepository)
        if not name.startswith("_")
    }
    assert public == {
        "register",
        "get",
        "get_by_job_id",
        "append_checkpoint",
        "accept_prepare_manifest",
        "get_prepare_manifest",
        # V3-04V3d4c5b added the two narrow task-binding evidence
        # methods; the manifest-only semantics above stay unchanged.
        "accept_prepare_manifest_with_task_binding_evidence",
        "get_prepare_task_binding_evidence",
        # V3-04V3c4b1 added the two narrow one-unit request methods.
        "record_spawn_attempt",
        "get_spawn_attempt",
        # V3-04V3c4b2 added the four narrow provider attempt/outcome
        # methods.
        "begin_spawn_provider_attempt",
        "get_spawn_provider_attempt",
        "append_spawn_provider_outcome",
        "get_spawn_provider_outcome",
        # V3-04V3c4b3a added the three narrow provider-neutral
        # reconciliation observation methods.
        "list_spawn_provider_reconciliations",
        "append_spawn_provider_reconciliation",
        "get_spawn_provider_reconciliation",
    }
    source = Path(repository_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    repository_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "DailyReviewSidecarRepository"
    )
    prepare_methods = [
        node
        for node in repository_class.body
        if isinstance(node, ast.FunctionDef)
    ]
    names = {node.name for node in prepare_methods}
    assert "accept_prepare_manifest" in names
    assert "get_prepare_manifest" in names
    for node in prepare_methods:
        if node.name not in {
            "accept_prepare_manifest",
            "_accept_prepare_locked",
            "_replay_prepare_manifest",
            "get_prepare_manifest",
            "_read_manifest_row",
            "_revalidate_prepare_manifest_record",
            "_manifest_row",
            # The c4b1 one-unit request methods own no checkpoint,
            # manifest, registration, or parent authority either.
            "record_spawn_attempt",
            "_record_spawn_attempt_locked",
            "_replay_spawn_attempt",
            "get_spawn_attempt",
            "_read_spawn_attempt_row",
            "_revalidate_spawn_attempt_record",
            "_spawn_attempt_row",
            # The c4b2 provider attempt/outcome methods own no
            # checkpoint, manifest, registration, or parent authority
            # either.
            "begin_spawn_provider_attempt",
            "_begin_spawn_provider_locked",
            "_replay_spawn_provider_attempt",
            "get_spawn_provider_attempt",
            "_read_spawn_provider_attempt_row",
            "_revalidate_spawn_provider_attempt_record",
            "append_spawn_provider_outcome",
            "_append_spawn_provider_outcome_locked",
            "get_spawn_provider_outcome",
            "_read_spawn_provider_outcome_row",
            "_spawn_provider_attempt_row",
            "_spawn_provider_outcome_row",
            # The c4b3a reconciliation observation methods own no
            # checkpoint, manifest, registration, or parent authority
            # either.
            "list_spawn_provider_reconciliations",
            "append_spawn_provider_reconciliation",
            "_append_reconciliation_locked",
            "get_spawn_provider_reconciliation",
            "_reconciliation_records",
            "_load_reconciliation_pair",
            "_read_reconciliation_row",
            "_decode_reconciliation_row",
            "_reconciliation_rows",
            "_reconciliation_row",
        }:
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call):
                if isinstance(inner.func, ast.Name):
                    assert inner.func.id != "SidecarCheckpointCommand", node.name
                if isinstance(inner.func, ast.Attribute):
                    assert inner.func.attr != "append_checkpoint", node.name
                    assert inner.func.attr != "register", node.name
            assert not isinstance(inner, (ast.While, ast.AsyncFor))


def test_manifest_handoffs_and_errors_are_public(tmp_path):
    import trader.jobs as jobs_package

    for name in (
        "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT",
        "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION",
        "DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION",
        "AcceptSidecarPrepareManifestCommand",
        "DailyReviewSidecarPrepareManifest",
        "SidecarPrepareInputRef",
        "SidecarPrepareWorkPlanRef",
        "SidecarPrepareRouteRef",
        "SidecarPrepareBlindPacketRef",
        "SidecarPrepareOutputExpectation",
        "SidecarPrepareTask",
        "SidecarPrepareWorkItem",
        "SidecarPrepareManifestRecord",
    ):
        assert name in jobs_package.__all__
        assert getattr(jobs_package, name) is not None

    from trader.persistence.errors import (
        SidecarPrepareManifestConflict as Conflict,
    )
    from trader.persistence.errors import (
        SidecarPrepareManifestCorruption as Corruption,
    )
    from trader.persistence.errors import (
        SidecarPrepareManifestRejection as Rejection,
    )
    from trader.persistence.errors import (
        SidecarStoreError as Store,
    )

    assert Rejection is not Conflict is not Corruption is not Store
    for cls in (Rejection, Conflict, Corruption):
        assert cls.__name__.startswith("SidecarPrepareManifest")


def test_request_and_record_expose_only_the_frozen_fields():
    import dataclasses

    command_fields = dataclasses.fields(AcceptSidecarPrepareManifestCommand)
    assert {field.name for field in command_fields} == {
        "occurrence_id",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
        "manifest",
    }
    record_fields = dataclasses.fields(SidecarPrepareManifestRecord)
    assert {field.name for field in record_fields} == {
        "manifest",
        "authorized_attempt_count",
        "accepted_at",
        "recorded_at",
    }


# -- schema generation 10: the frozen v9 fixture matrix -------------------------


FULL_LEDGER = [
    (1, "candidate-store-v1"),
    (2, "job-store-v1"),
    (3, "job-transition-events-v1"),
    (4, "job-lease-renewal-v1"),
    (5, "job-expired-lease-reclaim-v1"),
    (6, "job-deadline-due-selection-v1"),
    (7, "agent-acceptance-receipts-v1"),
    (8, "agent-artifact-publications-v1"),
    (9, "daily-review-sidecar-checkpoints-v1"),
    (10, "daily-review-sidecar-prepare-manifests-v1"),
    (11, "daily-review-sidecar-spawn-attempt-requests-v1"),
    (12, "daily-review-sidecar-spawn-provider-outcomes-v1"),
    (13, "daily-review-sidecar-spawn-provider-reconciliations-v1"),
    (14, "daily-review-sidecar-child-job-bindings-v1"),
    (15, "daily-review-sidecar-prepare-task-binding-evidence-v1"),
]
V9_LEDGER = FULL_LEDGER[:9]

#: The frozen v9 schema fixture: test-owned immutable SQL holding the
#: exact 18 DDL statements rendered from ``trader/persistence/schema.py``
#: at the baseline commit f081ac986d3ae01f5ad80575f52766221e72ba6f
#: (``V3_SCHEMA_VERSION = 9``, the last v9 binary). The fixture is
#: copied, never derived: it is not regenerated from current code and
#: the builder below never consults the current cumulative initializer,
#: ``_ddl_statements``, the per-generation DDL helpers, or any v10
#: statement set, and never initializes v10 and deletes/drops v10 state.
_V9_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v9.sql"
_V9_APPLICATION_ID = 0x56334331

REPRESENTATIVE_TABLES = (
    "candidates",
    "candidate_events",
    "legacy_imports",
    "jobs",
    "job_transition_events",
    "job_due_selections",
    "agent_acceptance_receipts",
    "agent_publication_intents",
    "agent_publication_commits",
    "daily_review_sidecar_occurrences",
    "daily_review_sidecar_checkpoints",
)


def _frozen_v9_ddl_statements() -> tuple[str, ...]:
    text = _V9_SCHEMA_FIXTURE.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _digest_bytes(content: bytes) -> str:
    return sha256(content).hexdigest()


def _build_v9_store(path: Path) -> Path:
    """Create a genuine synthetic schema-v9 store directly.

    The file is built the way a v9-era binary left it: the frozen
    baseline v9 schema statements and the exact v1..v9 ledger rows are
    applied over one raw connection — never through the current v10
    cumulative initializer or DDL helpers, and never by deleting or
    dropping v10 state — with representative committed candidate,
    candidate-event, legacy-import, job, job-event, due-selection, C2a
    receipt, C2b committed-publication, and v9 sidecar
    occurrence/checkpoint rows written through the codecs exactly as
    the v9-era writers produced them.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"PRAGMA application_id = {_V9_APPLICATION_ID}")
        for statement in _frozen_v9_ddl_statements():
            conn.execute(statement)
        for version, name in V9_LEDGER:
            conn.execute(
                "INSERT INTO v3_schema_migrations(version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (version, name, format_utc(NOW)),
            )
        _insert_representative_v9_rows(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return path


def _insert_representative_v9_rows(conn) -> None:
    """Fill every pre-v10 surface with representative committed rows."""

    from trader.domain.candidate import CandidateState
    from trader.domain.candidate_events import (
        CANDIDATE_EVENT_SCHEMA_VERSION,
        CandidateTransition,
        EvidenceRef,
    )
    from trader.persistence.job_due_selection import (
        JobDueSelectionRequest,
        encode_selection_request,
        job_due_selection_semantic_fingerprint,
    )
    from trader.persistence.job_events import (
        JOB_TRANSITION_EVENT_SCHEMA_VERSION,
        encode_event_payloads,
        job_transition_semantic_fingerprint,
    )
    from trader.persistence.legacy_import import (
        LegacyCandidateExport,
        legacy_record_json,
        legacy_semantic_fingerprint,
    )
    from trader.persistence.serialization import (
        evidence_payload,
        transition_semantic_fingerprint,
    )

    conn.execute(
        """
        INSERT INTO candidates (
          candidate_id, workflow_id, candidate_key, market_id, event_id,
          state, terminal_reason_code, terminal_reason_detail, version,
          strategy_id, approval_fingerprint, origin_kind, created_at,
          updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "cand-m001",
            "workflow-1",
            "m001",
            "market-m001",
            "event-1",
            CandidateState.T24_RESEARCH_PENDING.value,
            None,
            None,
            1,
            None,
            None,
            "native",
            format_utc(NOW),
            format_utc(NOW + timedelta(minutes=1)),
        ),
    )
    command = CandidateTransition(
        target_state=CandidateState.T24_RESEARCH_PENDING,
        expected_version=0,
        idempotency_key="k1",
        input_fingerprint=SHA_A,
        evidence=(EvidenceRef(ref="artifact://step-1", sha256=SHA_B),),
        occurred_at=NOW + timedelta(minutes=1),
        actor="test-kernel",
        originating_job_id="job-a",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )
    conn.execute(
        """
        INSERT INTO candidate_events (
          schema_version, candidate_id, prior_state, result_state,
          prior_version, result_version, idempotency_key,
          semantic_fingerprint, input_fingerprint, evidence_json,
          occurred_at, actor, terminal_reason_code,
          terminal_reason_detail, strategy_id, approval_fingerprint,
          originating_job_id, originating_attempt, occurrence_id,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            CANDIDATE_EVENT_SCHEMA_VERSION,
            "cand-m001",
            CandidateState.DISCOVERED.value,
            CandidateState.T24_RESEARCH_PENDING.value,
            0,
            1,
            command.idempotency_key,
            transition_semantic_fingerprint(command),
            command.input_fingerprint,
            canonical_json(evidence_payload(command.evidence)),
            format_utc(command.occurred_at),
            command.actor,
            None,
            None,
            None,
            None,
            command.originating_job_id,
            command.originating_attempt,
            command.occurrence_id,
            format_utc(NOW + timedelta(minutes=2)),
        ),
    )
    export = LegacyCandidateExport(
        source_ref="export://20260924/m001",
        source_hash=SHA_B,
        workflow_id="workflow-2",
        candidate_key="m001x",
        market_id="market-m001x",
        event_id="event-2",
        state=CandidateState.NO_TRADE,
        version=7,
        terminal_reason=None,
        strategy_id=None,
        approval_fingerprint=None,
        created_at=NOW,
        updated_at=NOW,
        snapshot_hash=SHA_A,
    )
    conn.execute(
        """
        INSERT INTO legacy_imports (
          source_ref, source_hash, status, candidate_id, snapshot_hash,
          semantic_fingerprint, record_json, reason, imported_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            export.source_ref,
            export.source_hash,
            "legacy_unresolved",
            None,
            export.snapshot_hash,
            legacy_semantic_fingerprint(export),
            legacy_record_json(export),
            "invalid_snapshot_hash",
            format_utc(NOW + timedelta(minutes=2)),
        ),
    )

    def scheduled_job(job_id: str, deadline: datetime) -> DomainJob:
        return DomainJob(
            identity=JobIdentity(
                job_id=job_id,
                job_type="t2.research",
                subject_type=JobSubjectType.CANDIDATE,
                subject_id=f"candidate-{job_id}",
                idempotency_key=f"idem-{job_id}",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=deadline,
            attempt_count=0,
            max_attempts=3,
            input_ref="runs/run-1/research/candidate-1.json",
            input_hash=SHA_A,
            created_at=NOW - timedelta(minutes=5),
        )

    def claim(key: str, token: str) -> JobTransition:
        return JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key=key,
            expected_attempt_count=0,
            occurred_at=CLAIMED_AT,
            lease_owner="worker-v9",
            claim_token=token,
            lease_until=LEASE_UNTIL,
        )

    selection = JobDueSelectionRequest(
        idempotency_key="sel-v9",
        occurred_at=CLAIMED_AT,
        lease_owner="worker-v9",
        claim_token="token-v9b",
        lease_until=LEASE_UNTIL,
        error_classification=ErrorClassification(
            error_class=ErrorClass.DEADLINE_EXPIRED,
            error_scope=ErrorScope.OCCURRENCE,
        ),
    )
    selection_event_id = None
    for job_id, deadline, job_command, request in (
        ("job-a", NOW + timedelta(hours=1), claim("claim-1", "token-v9a"), None),
        (
            "job-b",
            NOW + timedelta(hours=2),
            claim("sel-v9", "token-v9b"),
            selection,
        ),
    ):
        prior = scheduled_job(job_id, deadline)
        result = apply_job_transition(prior, job_command)
        _insert_v9_job_row(conn, result.job)
        prior_json, command_json, result_json = encode_event_payloads(
            prior, job_command, result
        )
        cursor = conn.execute(
            """
            INSERT INTO job_transition_events (
              schema_version, job_id, sequence, idempotency_key, fingerprint,
              prior_job_json, command_json, result_json, prior_status,
              result_status, prior_attempt_count, result_attempt_count,
              recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                JOB_TRANSITION_EVENT_SCHEMA_VERSION,
                job_id,
                1,
                job_command.idempotency_key,
                job_transition_semantic_fingerprint(job_command),
                prior_json,
                command_json,
                result_json,
                result.prior_status.value,
                result.result_status.value,
                result.prior_attempt_count,
                result.result_attempt_count,
                format_utc(NOW + timedelta(minutes=2)),
            ),
        )
        if request is not None:
            selection_event_id = int(cursor.lastrowid)
    conn.execute(
        """
        INSERT INTO job_due_selections (
          idempotency_key, fingerprint, request_json, outcome, event_id,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            selection.idempotency_key,
            job_due_selection_semantic_fingerprint(selection),
            encode_selection_request(selection),
            "claimed",
            selection_event_id,
            format_utc(NOW + timedelta(minutes=2)),
        ),
    )

    _insert_v9_agent_rows(conn)

    # One v9 sidecar occurrence with a two-row checkpoint chain,
    # written the way the v9-era repository wrote it: the parent is
    # claimed and started exactly like the repository's own writers.
    sidecar_job = _sidecar_job(job_id="job-dr-v9", occurrence_id="occ-dr-v9")
    running = sidecar_job
    claim_command = JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key="claim-dr",
        expected_attempt_count=0,
        occurred_at=CLAIMED_AT,
        lease_owner=OWNER[0],
        claim_token=OWNER[1],
        lease_until=LEASE_UNTIL,
    )
    start_command = JobTransition(
        kind=JobTransitionKind.START,
        idempotency_key="start-dr",
        expected_attempt_count=1,
        occurred_at=CLAIMED_AT,
        claim_token=OWNER[1],
    )
    # The projection is the running head the chain validator requires,
    # exactly as the repository's CAS would have left it; the events
    # reference it, so the row lands first.
    for command in (claim_command, start_command):
        running = apply_job_transition(running, command).job
    _insert_v9_job_row(conn, running)
    running = sidecar_job
    for command in (claim_command, start_command):
        result = apply_job_transition(running, command)
        prior_json, command_json, result_json = encode_event_payloads(
            running, command, result
        )
        conn.execute(
            """
            INSERT INTO job_transition_events (
              schema_version, job_id, sequence, idempotency_key, fingerprint,
              prior_job_json, command_json, result_json, prior_status,
              result_status, prior_attempt_count, result_attempt_count,
              recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                JOB_TRANSITION_EVENT_SCHEMA_VERSION,
                "job-dr-v9",
                len(
                    conn.execute(
                        "SELECT 1 FROM job_transition_events "
                        "WHERE job_id = 'job-dr-v9'"
                    ).fetchall()
                )
                + 1,
                command.idempotency_key,
                job_transition_semantic_fingerprint(command),
                prior_json,
                command_json,
                result_json,
                result.prior_status.value,
                result.result_status.value,
                result.prior_attempt_count,
                result.result_attempt_count,
                format_utc(NOW + timedelta(minutes=2)),
            ),
        )
        running = result.job
    conn.execute(
        """
        INSERT INTO daily_review_sidecar_occurrences (
          occurrence_id, occurrence_schema_version, parent_job_id,
          parent_job_fingerprint, registered_at
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            "occ-dr-v9",
            1,
            "job-dr-v9",
            daily_review_sidecar_parent_fingerprint(sidecar_job),
            format_utc(NOW),
        ),
    )
    intent_evidence = (SidecarEvidenceRef(ref="evidence://v9", sha256=SHA_B),)
    intent_fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id="occ-dr-v9",
        parent_job_id="job-dr-v9",
        sequence=1,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        operation_key="op-prepare",
        authorized_attempt_count=1,
        occurred_at=INTENT_AT,
        predecessor_checkpoint_id=None,
        predecessor_fingerprint=None,
        evidence=intent_evidence,
    )
    intent_id = derive_sidecar_checkpoint_id("occ-dr-v9", "pi-v9", intent_fingerprint)
    completed_at = INTENT_AT + timedelta(minutes=1)
    completed_fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id="occ-dr-v9",
        parent_job_id="job-dr-v9",
        sequence=2,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.COMPLETED,
        operation_key="op-prepare",
        authorized_attempt_count=1,
        occurred_at=completed_at,
        predecessor_checkpoint_id=intent_id,
        predecessor_fingerprint=intent_fingerprint,
        evidence=(SidecarEvidenceRef(ref="evidence://v9c", sha256=SHA_B),),
    )
    completed_id = derive_sidecar_checkpoint_id(
        "occ-dr-v9", "pc-v9", completed_fingerprint
    )
    checkpoint_rows = (
        (
            intent_id,
            1,
            "intent",
            intent_fingerprint,
            INTENT_AT,
            None,
            None,
            intent_evidence,
        ),
        (
            completed_id,
            2,
            "completed",
            completed_fingerprint,
            completed_at,
            intent_id,
            intent_fingerprint,
            (SidecarEvidenceRef(ref="evidence://v9c", sha256=SHA_B),),
        ),
    )
    for (
        checkpoint_id,
        sequence,
        kind,
        fingerprint,
        occurred_at,
        pred_id,
        pred_fp,
        evidence,
    ) in checkpoint_rows:
        conn.execute(
            """
            INSERT INTO daily_review_sidecar_checkpoints (
              checkpoint_id, occurrence_id, checkpoint_schema_version,
              sequence, phase, kind, idempotency_key, operation_key,
              semantic_fingerprint, authorized_attempt_count, occurred_at,
              recorded_at, predecessor_checkpoint_id,
              predecessor_fingerprint, evidence_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                checkpoint_id,
                "occ-dr-v9",
                1,
                sequence,
                "prepare",
                kind,
                "pi-v9" if sequence == 1 else "pc-v9",
                "op-prepare",
                fingerprint,
                1,
                format_utc(occurred_at),
                format_utc(occurred_at),
                pred_id,
                pred_fp,
                encode_sidecar_evidence(evidence),
            ),
        )
    del running


def _insert_v9_agent_rows(conn) -> None:
    """One committed C2a receipt plus one committed C2b publication."""

    from trader.agents import (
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
        ValidationState,
    )
    from trader.persistence.agent_publication import (
        AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION,
        AgentPublicationCommit,
        AgentPublicationSourceBinding,
        build_publication_intent,
        derive_publication_target_identity,
        encode_publication_commit_payload,
        encode_publication_intent_payload,
    )
    from trader.persistence.agent_receipt import (
        AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        AgentAcceptanceReceipt,
        agent_acceptance_semantic_fingerprint,
        derive_agent_acceptance_receipt_id,
        encode_agent_acceptance_payload,
    )

    created = NOW - timedelta(hours=2)
    schema = SchemaIdentity(
        name="football_1x2_research",
        version=3,
        sha256=_digest_bytes(
            json.dumps(
                {"name": "football_1x2_research", "version": 3},
                sort_keys=True,
            ).encode("utf-8")
        ),
    )
    primary = ModelIdentity(provider="openclaw", model="research-pro")
    fallback = ModelIdentity(provider="openclaw", model="research-lite")
    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity("task-v9", "t24_research", "cand-9"),
        model_request=ModelRequest(
            primary=primary, capability="deep-research", fallbacks=(fallback,)
        ),
        input_refs=(ArtifactRef("run-42-input", "d" * 64),),
        created_at=created,
        decision_cutoff=created + timedelta(hours=1),
        deadline=created + timedelta(hours=2),
        tool_policy=ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
        output_schema=schema,
        expected_provenance=ExpectedProvenance(
            invocation_id="inv-v9",
            prompt=ArtifactRef("run-42-brief", "a" * 64),
            code_revision="b" * 40,
        ),
    )
    out_bytes = b'{"subject_id":"cand-9","ranking":{"home":4}}'
    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=created + timedelta(minutes=30),
        finished_at=created + timedelta(hours=1),
        validation_state=ValidationState.VALID,
        errors=(),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=primary,
            effective=primary,
            execution=ArtifactRef("run-42-execution", "c" * 64),
        ),
        outputs=(
            OutputArtifact(
                schema=schema,
                artifact=ArtifactRef("run-42-output-2", _digest_bytes(out_bytes)),
            ),
        ),
        usage=None,
    )
    checked_at = created + timedelta(hours=1, minutes=5)
    receipt_fingerprint = agent_acceptance_semantic_fingerprint(
        task, result, checked_at
    )
    receipt_id = derive_agent_acceptance_receipt_id("key-v9", receipt_fingerprint)
    conn.execute(
        """
        INSERT INTO agent_acceptance_receipts (
          receipt_id, idempotency_key, semantic_fingerprint, task_id,
          invocation_id, schema_name, schema_version, schema_sha256,
          checked_at, recorded_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            "key-v9",
            receipt_fingerprint,
            task.identity.task_id,
            task.expected_provenance.invocation_id,
            task.output_schema.name,
            task.output_schema.version,
            task.output_schema.sha256,
            format_utc(checked_at),
            format_utc(NOW),
            encode_agent_acceptance_payload(task, result, checked_at),
        ),
    )
    receipt = AgentAcceptanceReceipt(
        receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        receipt_id=receipt_id,
        idempotency_key="key-v9",
        semantic_fingerprint=receipt_fingerprint,
        task=task,
        result=result,
        output_schema=task.output_schema,
        outputs=tuple(
            output.artifact for output in result.outputs
        ),
        checked_at=checked_at,
        recorded_at=NOW,
    )
    intent = build_publication_intent(
        idempotency_key="pub-v9",
        receipt=receipt,
        sources=(
            AgentPublicationSourceBinding(
                output_ref="run-42-output-2", source_path="staging/run-42/out.json"
            ),
        ),
        selected_output_ref="run-42-output-2",
        root_identity="d:/dev/tmp/pubroot-v9",
        resolved_root="D:/Dev/tmp/pubroot-v9",
        root_device=17,
        root_inode=34,
        target_path="published/run-42/out.json",
        nonce="ab" * 16,
        prepared_at=NOW,
    )
    conn.execute(
        """
        INSERT INTO agent_publication_intents (
          publication_id, idempotency_key, semantic_fingerprint,
          receipt_id, receipt_fingerprint, intent_schema_version,
          selected_output_ref, selected_output_sha256, root_identity,
          resolved_root, root_device, root_inode, target_identity,
          nonce, prepared_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            intent.publication_id,
            intent.idempotency_key,
            intent.semantic_fingerprint,
            intent.receipt_id,
            intent.receipt_fingerprint,
            intent.intent_schema_version,
            intent.selected_output_ref,
            intent.selected_output_sha256,
            intent.root_identity,
            intent.resolved_root,
            format(intent.root_device, "x"),
            format(intent.root_inode, "x"),
            derive_publication_target_identity(
                intent.root_identity, intent.target_path
            ),
            intent.nonce,
            format_utc(intent.prepared_at),
            encode_publication_intent_payload(intent),
        ),
    )
    commit = AgentPublicationCommit(
        commit_schema_version=AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION,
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
        target_bytes=len(out_bytes),
        target_device=18,
        target_inode=35,
        committed_at=NOW,
    )
    conn.execute(
        """
        INSERT INTO agent_publication_commits (
          publication_id, commit_schema_version, intent_fingerprint,
          receipt_id, receipt_fingerprint, selected_output_ref,
          selected_output_sha256, root_identity, target_identity,
          target_bytes, target_device, target_inode, committed_at,
          payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            commit.publication_id,
            commit.commit_schema_version,
            commit.intent_fingerprint,
            commit.receipt_id,
            commit.receipt_fingerprint,
            commit.selected_output_ref,
            commit.selected_output_sha256,
            commit.root_identity,
            commit.target_identity,
            commit.target_bytes,
            format(commit.target_device, "x"),
            format(commit.target_inode, "x"),
            format_utc(commit.committed_at),
            encode_publication_commit_payload(commit),
        ),
    )


def _insert_v9_job_row(conn, job: DomainJob) -> None:
    classification = job.error_classification
    conn.execute(
        """
        INSERT INTO jobs (
          job_id, job_type, subject_type, subject_id, idempotency_key,
          status, scheduled_at, deadline_at, attempt_count, max_attempts,
          lease_owner, claim_token, lease_until, input_ref, input_hash,
          output_ref, output_hash, error_class, error_scope, runtime_ref,
          created_at, started_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job.identity.job_id,
            job.identity.job_type,
            job.identity.subject_type.value,
            job.identity.subject_id,
            job.identity.idempotency_key,
            job.status.value,
            format_utc(job.scheduled_at),
            format_utc(job.deadline_at),
            job.attempt_count,
            job.max_attempts,
            job.lease_owner,
            job.claim_token,
            None if job.lease_until is None else format_utc(job.lease_until),
            job.input_ref,
            job.input_hash,
            job.output_ref,
            job.output_hash,
            None if classification is None else classification.error_class.value,
            None if classification is None else classification.error_scope.value,
            job.runtime_ref,
            format_utc(job.created_at),
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
        ),
    )


def _ledger(path: Path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT version, name FROM v3_schema_migrations ORDER BY version"
            )
        ]
    finally:
        conn.close()


def _table_names(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()


def _dump_tables(path: Path, tables: tuple[str, ...]) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            table: [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
            for table in tables
        }
    finally:
        conn.close()


def test_v9_builder_is_frozen_independently_of_current_ddl_helpers(
    tmp_path, monkeypatch
):
    def poisoned(*args, **kwargs):
        raise AssertionError("the frozen v9 fixture must not call the current helpers")

    class _PoisonedDDL:
        def __iter__(self):
            raise AssertionError("the frozen v9 fixture must not read the current _DDL")

    monkeypatch.setattr(schema_module, "_ddl_statements", poisoned)
    monkeypatch.setattr(schema_module, "_DDL", _PoisonedDDL())
    monkeypatch.setattr(schema_module, "_job_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_job_transition_events_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_job_due_selections_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_agent_acceptance_receipts_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_agent_publications_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_daily_review_sidecar_ddl_statements", poisoned
    )
    monkeypatch.setattr(
        schema_module, "_sidecar_prepare_manifests_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "initialize_store", poisoned)
    monkeypatch.setattr(schema_module, "upgrade_store", poisoned)

    path = _build_v9_store(tmp_path / "frozen-v9.db")
    assert "daily_review_sidecar_prepare_manifests" not in _table_names(path)
    assert _ledger(path) == V9_LEDGER
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA application_id").fetchone()[0] == 0x56334331
    finally:
        conn.close()

    # The poison lifts only for the current binary's own open path: the
    # frozen v9 store upgrades through the registered v10 step.
    monkeypatch.undo()
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "daily_review_sidecar_prepare_manifests" in _table_names(path)
        assert store.job_repository().get("job-a") is not None
        occurrence = store.sidecar_repository().get("occ-dr-v9")
        assert [record.sequence for record in occurrence.checkpoints] == [1, 2]


def test_fresh_v10_initialization_and_exact_reopen(tmp_path):
    from trader.persistence.schema import V3_SCHEMA_VERSION

    path = tmp_path / "fresh-v10.db"
    with CandidateStore.open(path) as store:
        assert V3_SCHEMA_VERSION == 15
        columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_prepare_manifests)"
            )
        }
        assert columns == frozenset(
            {
                "manifest_id",
                "occurrence_id",
                "manifest_schema_version",
                "producer_contract",
                "producer_contract_version",
                "parent_job_id",
                "parent_job_fingerprint",
                "intent_checkpoint_id",
                "intent_fingerprint",
                "intent_operation_key",
                "intent_idempotency_key",
                "manifest_fingerprint",
                "work_plan_id",
                "work_plan_sha256",
                "input_count",
                "work_item_count",
                "task_count",
                "output_expectation_count",
                "authorized_attempt_count",
                "accepted_at",
                "recorded_at",
                "payload_json",
            }
        )
        assert [
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_prepare_manifests)"
            )
            if int(row[5]) > 0
        ] == ["manifest_id"]
        unique = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute(
                "PRAGMA index_list(daily_review_sidecar_prepare_manifests)"
            )
            if row[2]
        }
        assert ("occurrence_id",) in unique
        assert ("intent_checkpoint_id",) in unique
        lookup = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute(
                "PRAGMA index_list(daily_review_sidecar_prepare_manifests)"
            )
            if not row[2]
        }
        assert ("parent_job_id",) in lookup
        foreign_keys = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in store.conn.execute(
                "PRAGMA foreign_key_list("
                "daily_review_sidecar_prepare_manifests)"
            )
        }
        assert (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ) in foreign_keys
        assert (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ) in foreign_keys
        assert _ledger(path) == FULL_LEDGER

    def ledger_with_timestamps():
        conn = sqlite3.connect(str(path))
        try:
            return [
                tuple(row)
                for row in conn.execute(
                    "SELECT version, name, applied_at FROM "
                    "v3_schema_migrations ORDER BY version"
                )
            ]
        finally:
            conn.close()

    first = ledger_with_timestamps()
    with CandidateStore.open(path) as store:
        assert ledger_with_timestamps() == first
        store.sidecar_repository()
    assert ledger_with_timestamps() == first


def test_exact_v9_store_upgrades_to_v10_preserving_every_row(tmp_path):
    path = _build_v9_store(tmp_path / "migrate-v9.db")
    assert "daily_review_sidecar_prepare_manifests" not in _table_names(path)
    assert _ledger(path) == V9_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)
    assert len(before["candidates"]) == 1
    assert len(before["candidate_events"]) == 1
    assert len(before["legacy_imports"]) == 1
    assert len(before["jobs"]) == 3
    assert len(before["job_transition_events"]) == 4
    assert len(before["job_due_selections"]) == 1
    assert len(before["agent_acceptance_receipts"]) == 1
    assert len(before["agent_publication_intents"]) == 1
    assert len(before["agent_publication_commits"]) == 1
    assert len(before["daily_review_sidecar_occurrences"]) == 1
    assert len(before["daily_review_sidecar_checkpoints"]) == 2

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "daily_review_sidecar_prepare_manifests" in _table_names(path)
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        assert store.job_repository().get("job-a") is not None
        assert [
            record.sequence
            for record in store.sidecar_repository().get("occ-dr-v9").checkpoints
        ] == [1, 2]

    # An exact v10 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_manifest_boundary_is_usable_over_the_migrated_v9_store(tmp_path):
    path = _build_v9_store(tmp_path / "manifest-v9.db")
    with CandidateStore.open(path) as store:
        job = _sidecar_job(job_id="job-dr-new", occurrence_id="occ-dr-new")
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store, "job-dr-new")
        intent = store.sidecar_repository().append_checkpoint(
            _intent_command(occurrence_id="occ-dr-new")
        )
        scene = SimpleNamespace(
            job=job,
            intent=intent,
            parent_fingerprint=daily_review_sidecar_parent_fingerprint(job),
        )
        record = store.sidecar_repository().accept_prepare_manifest(
            _accept_command(_build_manifest(scene, work_items=_work_items(1)))
        )
        assert store.sidecar_repository().get_prepare_manifest(
            "occ-dr-new"
        ) == record
    with CandidateStore.open(path) as reopened:
        assert (
            reopened.sidecar_repository().get_prepare_manifest("occ-dr-new")
            == record
        )


def test_v9_to_v10_migration_rolls_back_table_and_ledger_together(tmp_path):
    path = _build_v9_store(tmp_path / "rollback-v9.db")

    original = schema_module.format_utc

    def injected(moment):
        raise RuntimeError("injected migration failure")

    schema_module.format_utc = injected
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        with pytest.raises(RuntimeError, match="injected"):
            schema_module.upgrade_store(conn)
    finally:
        schema_module.format_utc = original
        conn.close()

    assert "daily_review_sidecar_prepare_manifests" not in _table_names(path)
    assert _ledger(path) == V9_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_stale_prelock_ledger_view_sees_v9_migration_completes_exactly_once(
    tmp_path, monkeypatch
):
    # Sequential by construction (one same-thread nested opener inside a
    # poisoned pre-lock ledger read): the outer open holds a stale v9
    # ledger view, the nested open completes the exact v10 generation,
    # and the outer still ends with exactly one v10 generation. This is
    # the stale-prelock edge, not a real-concurrency proof.
    path = _build_v9_store(tmp_path / "stale-view-v9.db")

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-a") is not None
        finally:
            state["injecting"] = False
        return list(schema_module.V3_LEDGER_HISTORY[:9])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 10"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0] == 15
        )
    finally:
        conn.close()

    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_two_thread_v9_open_race_leaves_one_exact_v10_generation(tmp_path):
    # A genuine two-thread/two-connection race over the same exact v9
    # fixture: both callers barrier-release together on their own
    # connections, both must open successfully (a loser may observe the
    # already completed exact generation and no-op per the migration
    # contract), no unexpected error surfaces, exactly one v10 ledger
    # row and table exist, and the full representative data survives.
    path = _build_v9_store(tmp_path / "thread-race-v9.db")
    before = _dump_tables(path, REPRESENTATIVE_TABLES)

    errors: list[BaseException] = []
    gate = threading.Barrier(2)

    def opener():
        try:
            with CandidateStore.open(path) as store:
                assert store.job_repository().get("job-a") is not None
        except BaseException as exc:  # noqa: BLE001 - recorded below
            errors.append(exc)

    def gated_opener():
        gate.wait()
        opener()

    threads = [
        threading.Thread(target=gated_opener),
        threading.Thread(target=gated_opener),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 10"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0] == 15
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                "AND name = 'daily_review_sidecar_prepare_manifests'"
            ).fetchone()[0]
            == 1
        )
    finally:
        conn.close()
    assert _ledger(path) == FULL_LEDGER
    assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
    with CandidateStore.open(path) as store:
        assert [
            record.sequence
            for record in store.sidecar_repository().get("occ-dr-v9").checkpoints
        ] == [1, 2]


def test_partial_v10_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v9 ledger already carrying the v10-owned table is an ambiguous
    # partial future generation: rejected before any write.
    path = _build_v9_store(tmp_path / "partial-v9.db")
    _mutate(
        path,
        "CREATE TABLE daily_review_sidecar_prepare_manifests ("
        "manifest_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == V9_LEDGER

    far = _build_v9_store(tmp_path / "partial-far-v9.db")
    _mutate(
        far,
        "DELETE FROM v3_schema_migrations WHERE version >= 3",
        "DROP TABLE daily_review_sidecar_checkpoints",
        "DROP TABLE daily_review_sidecar_occurrences",
        "DROP TABLE agent_publication_commits",
        "DROP TABLE agent_publication_intents",
        "DROP TABLE agent_acceptance_receipts",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
        "CREATE TABLE daily_review_sidecar_prepare_manifests ("
        "manifest_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(far)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(far) == FULL_LEDGER[:2]

    # A v10 ledger with the table dropped is a partial current shape
    # and fails closed on reopen.
    incomplete = tmp_path / "incomplete-v10.db"
    with CandidateStore.open(incomplete):
        pass
    _mutate(
        incomplete,
        "DROP TABLE daily_review_sidecar_spawn_provider_reconciliations",
        "DROP TABLE daily_review_sidecar_spawn_provider_outcomes",
        "DROP TABLE daily_review_sidecar_spawn_provider_attempts",
        "DROP TABLE daily_review_sidecar_spawn_attempt_requests",
        "DROP TABLE daily_review_sidecar_prepare_manifests",
        "DELETE FROM v3_schema_migrations WHERE version = 10",
        "INSERT INTO v3_schema_migrations(version, name, applied_at) "
        "VALUES (10, 'daily-review-sidecar-prepare-manifests-v1', "
        "'2026-09-29T00:00:00Z')",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(incomplete)
    assert excinfo.value.reason == "malformed_schema"


def test_v10_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 10",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'daily-review-sidecar-prepare-manifests-v1' "
            "WHERE version = 9",
            "malformed_schema",
        ),
        "newer": (
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (16, 'future', '2027-01-01T00:00:00Z')",
            "newer_schema",
        ),
    }
    for label, (statement, reason) in cases.items():
        path = tmp_path / f"ledger-{label}.db"
        with CandidateStore.open(path):
            pass
        _mutate(path, statement)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == reason, label
        assert _ledger(path) != FULL_LEDGER, label


def test_older_binary_v9_view_fences_a_v10_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v10.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 9)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:9]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER


def test_live_v2_and_identity_guards_remain(tmp_path):
    from trader.dbpaths import live_db_path

    live = live_db_path()
    with pytest.raises(Exception) as excinfo:
        CandidateStore.open(live)
    assert "live V2 runtime database" in str(excinfo.value)

    alias = tmp_path / "alias.db"
    alias.symlink_to(live)
    try:
        with pytest.raises(Exception) as excinfo:
            CandidateStore.open(alias)
        assert "live V2 runtime database" in str(excinfo.value)
    finally:
        alias.unlink()

    v2_shaped = tmp_path / "v2-shaped.db"
    conn = sqlite3.connect(str(v2_shaped))
    try:
        conn.execute("CREATE TABLE markets (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE strategies (id INTEGER PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(v2_shaped)
    assert excinfo.value.reason == "v2_store"

    mixed = tmp_path / "mixed.db"
    with CandidateStore.open(mixed):
        pass
    _mutate(
        mixed,
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(mixed)
    assert excinfo.value.reason == "mixed_marker"

    foreign = tmp_path / "foreign.db"
    conn = sqlite3.connect(str(foreign))
    try:
        conn.execute("PRAGMA application_id = 12345")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(foreign)
    assert excinfo.value.reason == "foreign_application_id"

    # A foreign-key-disabled connection can never construct the
    # sidecar repository even with the private token imported.
    from trader.persistence.sidecar_repository import (
        _SIDECAR_REPOSITORY_CAPABILITY,
        DailyReviewSidecarRepository,
    )

    guarded = tmp_path / "guarded.db"
    with CandidateStore.open(guarded):
        pass
    conn = sqlite3.connect(str(guarded), isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        with pytest.raises(V3StoreIdentityError) as excinfo:
            DailyReviewSidecarRepository(conn, _SIDECAR_REPOSITORY_CAPABILITY)
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
