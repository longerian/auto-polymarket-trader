"""Focused V3-04V3d4c5c STARTED-child RoutedAgentTask projection tests.

Adversarial coverage for the read-only projection of the frozen ADR
``docs/architecture/2026-10-22-v3-04v3d4c5c-started-child-routed-agent-
task-projection-adr.md`` over the genuine file-direct d4c4 start
scene harness (which itself loads the d4c3 claim, d4c2 registration,
c4c2, c4b1, and manifest suites), wrapped once by the c5b evidence
patch so the scene's PREPARE manifest commits with its task-binding
evidence batch through the one d4c5b atomic transaction:

1. both judge paths project positively: one Judge A and one Judge B
   child — each validly claimed then started — project to exactly one
   genuine central-factory ``RoutedAgentTask`` whose snapshot is the
   role's current V2a route, whose task reproduces the verified
   evidence task's exact business fields and original task-spec
   digest, and whose companion observations are bounded and redacted;
2. the projection performs zero writes: every durable table count and
   the publication root's complete file set are unchanged, for both
   successes and rejections, and a repeated call is idempotent;
3. fail-closed selection: an absent child id, an unstarted scheduled
   child, and a claimed-not-started child all reject with the typed
   fixed texts and no routed task;
4. fail-closed sources: lookalike entry arguments, a caller-modified
   policy result, a foreign store, and a foreign root all reject
   before any projection;
5. fail-closed lineage: a cross-wired or partial registration batch,
   a status-only ``running`` jobs row without the anchored event
   chain, a removed publication leaf, and an evidence-missing
   legacy manifest all reject through the unchanged predecessor
   seams;
6. fail-closed routing: an unknown, cross-role, or duplicate route
   fingerprint match rejects at the frozen judge-route table;
7. fresh-process import/scope guards keep ``trader.application`` lazy,
   keep every runtime surface free of the module, and prove the
   module imports no backend, gateway, Product Control, CLI, V2, or
   trading dependency.

Everything is hermetic under ``tmp_path`` isolated V3 stores and
explicit temporary private child-input roots only. The publication
protocol is POSIX-only, so every scene test skips on Windows; the
import/scope guards run everywhere. No test reads, moves, renames,
replaces, or mutates ``data/`` or ``data/trader.db``, and no provider,
credential, network, Agent backend, or production artifact is
contacted.
"""

import contextlib
import dataclasses
import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from trader.agents.routing import (
    JUDGE_A_ROUTE_POLICY,
    JUDGE_B_ROUTE_POLICY,
    AgentRole,
    _carries_central_factory_capability,
    derive_agent_route_snapshot,
)
from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_binding_source_payload,
)
from trader.application.sidecar_child_chain_proof import (
    prove_sidecar_child_job_chains,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_child_routed_task_projection import (
    _CHILD_NOT_RUNNING_TEXT,
    _CHILD_SELECTION_TEXT,
    _ENTRY_ARGUMENT_TEXT,
    _POLICY_MISMATCH_TEXT,
    _RESULT_SHAPE_TEXT,
    _ROUTE_MISMATCH_TEXT,
    _SOURCE_MISMATCH_TEXT,
    SidecarChildRoutedTaskProjectionRejection,
    SidecarStartedChildRoutedAgentTaskProjection,
    _prove_source_agreement,
    _resolve_judge_route,
    project_started_sidecar_child_routed_agent_task,
)
from trader.jobs import (
    SIDECAR_PREPARE_JUDGE_A_ROLE,
    SIDECAR_PREPARE_JUDGE_B_ROLE,
)
from trader.persistence.errors import (
    SidecarChildChainReadCorruption,
    SidecarPrepareTaskBindingEvidenceCorruption,
    SidecarPrepareTaskBindingEvidenceRejection,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _derive_publication_id,
)
from trader.persistence.store import CandidateStore

# The focused d4c4 start suite is the single source of the genuine
# completion/registration/claim/start scene harness (which itself
# loads the d4c3, d4c2, c4c2, c4b3b, c4b2, and c4b1 suites); loading
# it file-direct keeps this suite synchronized with the real
# predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_d4c4_projection_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_start.py",
)
d4c4 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(d4c4)
d4c3 = d4c4.d4c3
d4c2 = d4c3.d4c2
c4b1 = d4c2.c4b1

posix_only = d4c2.posix_only

#: The claim token doubles as the leak sentinel: every redaction
#: assertion proves this exact value never reaches a rendered string.
_SENTINEL = d4c2._SENTINEL

_REJECTION_TEXTS = frozenset(
    {
        _ENTRY_ARGUMENT_TEXT,
        _POLICY_MISMATCH_TEXT,
        _CHILD_SELECTION_TEXT,
        _CHILD_NOT_RUNNING_TEXT,
        _SOURCE_MISMATCH_TEXT,
        _ROUTE_MISMATCH_TEXT,
        _RESULT_SHAPE_TEXT,
    }
)


# -- deterministic scene plumbing ------------------------------------------------


@contextlib.contextmanager
def _evidence_registered(tmp_path, name: str):
    """One fully registered scene whose manifest carried evidence.

    The unchanged d4c3 registered harness accepts the c2a manifest
    through its manifest-only path; this context manager wraps the
    harness's assembler call and the store's sidecar-repository
    factory so the genuine assembly result's exact manifest and
    evidence batch commit first through the one d4c5b atomic
    transaction, and the harness's own manifest-only acceptance then
    replays the identical manifest row unchanged.
    """

    real_assemble = c4b1.assemble_sidecar_prepare_manifest
    real_factory = CandidateStore.sidecar_repository
    accepted = {}

    def assembling_with_evidence(request):
        result = real_assemble(request)
        accepted["result"] = result
        return result

    class _EvidenceAcceptProxy:
        def __init__(self, repository) -> None:
            self._repository = repository

        def accept_prepare_manifest(self, command):
            result = accepted.get("result")
            if result is not None and command is result.accept_command:
                self._repository.accept_prepare_manifest_with_task_binding_evidence(
                    command, result.task_binding_evidence
                )
            return self._repository.accept_prepare_manifest(command)

        def __getattr__(self, name):
            return getattr(self._repository, name)

    def factory(self):
        return _EvidenceAcceptProxy(real_factory(self))

    c4b1.assemble_sidecar_prepare_manifest = assembling_with_evidence
    CandidateStore.sidecar_repository = factory
    try:
        with d4c3._registered(tmp_path, name) as context:
            yield (*context, accepted["result"])
    finally:
        c4b1.assemble_sidecar_prepare_manifest = real_assemble
        CandidateStore.sidecar_repository = real_factory


@contextlib.contextmanager
def _started(tmp_path, name: str, *, index: int = 1):
    """One evidence scene whose child ``index`` is validly started."""

    with _evidence_registered(tmp_path, name) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        candidate = policy.candidates[index]
        d4c3._claim(scene, root, completion, parent, d4c3._command(candidate))
        claimed = scene.store.job_repository().get(candidate.child_job_id)
        assert claimed.status.value == "claimed"
        d4c4._start(scene, root, completion, parent, d4c4._command(claimed))
        running = scene.store.job_repository().get(candidate.child_job_id)
        assert running.status.value == "running"
        yield completion, parent, scene, root, policy, receipt, result


def _project(scene, root, completion, parent, policy, child_job_id):
    return project_started_sidecar_child_routed_agent_task(
        scene.store, root, completion, parent, policy, child_job_id
    )


def _evidence_task(result, index: int):
    task = result.task_binding_evidence.tasks[index]
    assert task.ordinal == index + 1
    return task


def _chain_observation(scene, completion, unit_ordinal: int):
    """The d3c3 observation of one child over the same store."""

    proof = prove_sidecar_child_job_chains(
        scene.store.child_job_chain_read_repository(), completion
    )
    assert proof is not None
    for child in proof.children:
        if child.unit_ordinal == unit_ordinal:
            return child
    raise AssertionError("child-chain observation not found")


def _expected_unit_publications(completion):
    """Independently derive every unit's publication binding tuple."""

    source = encode_sidecar_child_binding_source_payload(completion)
    publications = []
    for ordinal in range(1, len(project_sidecar_child_job_specs(completion)) + 1):
        content = derive_sidecar_child_input_content(completion, ordinal)
        publications.append(
            (
                ordinal,
                _derive_publication_id(source.sha256, ordinal, content.sha256),
                content.ref,
                content.sha256,
            )
        )
    return tuple(publications)


def _expected_source_batch_fingerprint(completion, result, index: int, **drift):
    """Independently recompute the c5c source/batch proof fingerprint.

    The oracle mirrors the frozen rule exactly: the domain-separated
    canonical JSON over the verified c5b manifest/evidence lineage
    identities and fingerprints, the complete registered batch's
    canonical source digest and per-unit committed publication
    id/ref/digest bindings, and the selected registration/task-binding/
    route identity. Keyword drifts substitute one covered input to
    prove the derivation is difference-bound.
    """

    evidence = result.task_binding_evidence
    task = evidence.tasks[index]
    values = {
        "occurrence_id": evidence.occurrence_id,
        "manifest_id": evidence.manifest_id,
        "manifest_fingerprint": evidence.manifest_fingerprint,
        "work_plan_sha256": evidence.work_plan_sha256,
        "intent_fingerprint": evidence.intent_fingerprint,
        "evidence_id": evidence.evidence_id,
        "evidence_fingerprint": evidence.evidence_fingerprint,
        "source_payload_sha256": encode_sidecar_child_binding_source_payload(
            completion
        ).sha256,
        "unit_publications": _expected_unit_publications(completion),
        "selected_unit_ordinal": task.ordinal,
        "selected_child_job_id": project_sidecar_child_job_specs(completion)[
            index
        ].job_identity.job_id,
        "selected_task_id": task.task_id,
        "selected_task_spec_sha256": task.task_spec_sha256,
        "selected_blind_packet_sha256": task.blind_packet_sha256,
        "selected_route_id": task.route_id,
        "selected_route_fingerprint": task.route_fingerprint,
    }
    values.update(drift)
    payload = {
        "$schema": (
            "v3.daily-review-sidecar.started-child.source-batch-proof.v1"
        ),
        "occurrence_id": values["occurrence_id"],
        "manifest_id": values["manifest_id"],
        "manifest_fingerprint": values["manifest_fingerprint"],
        "work_plan_sha256": values["work_plan_sha256"],
        "intent_fingerprint": values["intent_fingerprint"],
        "evidence_id": values["evidence_id"],
        "evidence_fingerprint": values["evidence_fingerprint"],
        "source_payload_sha256": values["source_payload_sha256"],
        "batch_unit_count": len(values["unit_publications"]),
        "unit_publications": [
            [ordinal, publication_id, ref, content_sha256]
            for ordinal, publication_id, ref, content_sha256 in values[
                "unit_publications"
            ]
        ],
        "selected_unit_ordinal": values["selected_unit_ordinal"],
        "selected_child_job_id": values["selected_child_job_id"],
        "selected_task_id": values["selected_task_id"],
        "selected_task_spec_sha256": values["selected_task_spec_sha256"],
        "selected_blind_packet_sha256": values["selected_blind_packet_sha256"],
        "selected_route_id": values["selected_route_id"],
        "selected_route_fingerprint": values["selected_route_fingerprint"],
    }
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def _root_files(root) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in Path(root).rglob("*"))


def _mutate(path: Path, *statements: object) -> None:
    """Execute bare SQL statements and ``(sql, params)`` pairs."""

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


#: The durable tables a rejected projection must leave byte-identical.
_COUNTED_TABLES = (
    "jobs",
    "job_transition_events",
    "daily_review_sidecar_occurrences",
    "daily_review_sidecar_checkpoints",
    "daily_review_sidecar_prepare_manifests",
    "daily_review_sidecar_prepare_task_binding_evidence",
    "daily_review_sidecar_child_job_bindings",
)


def _table_counts(path: Path) -> dict:
    """The durable row counts of one isolated store file."""

    conn = sqlite3.connect(str(path))
    try:
        return {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in _COUNTED_TABLES
        }
    finally:
        conn.close()


# -- 1. the two positive judge paths ---------------------------------------------


@posix_only
def test_judge_a_started_child_projects(tmp_path):
    with _started(tmp_path, "projection-a.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        task = _evidence_task(result, 0)
        assert task.role == "daily_review.judge_a"
        child_job_id = policy.candidates[0].child_job_id
        before_counts = d4c2._counts(scene)
        before_files = _root_files(root)
        projection = _project(scene, root, completion, parent, policy, child_job_id)
        routed = projection.routed_task
        # The snapshot is exactly the current Judge A V2a route.
        assert routed.snapshot == derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY)
        assert routed.snapshot.route_fingerprint == task.route_fingerprint
        assert routed.task.identity.task_type == routed.snapshot.task_type
        assert routed.task.identity.task_type == "daily_review.dual_judge"
        # The task reproduces the verified evidence task exactly.
        assert routed.task.identity.task_id == task.task_id
        assert routed.task.identity.subject_id == task.subject_id
        assert [item.ref for item in routed.task.input_refs] == [
            item.ref for item in task.input_refs
        ]
        assert [item.sha256 for item in routed.task.input_refs] == [
            item.sha256 for item in task.input_refs
        ]
        assert routed.task.created_at == task.created_at
        assert routed.task.decision_cutoff == task.decision_cutoff
        assert routed.task.deadline == task.deadline
        assert routed.task.expected_provenance.invocation_id == task.invocation_id
        assert routed.task.expected_provenance.code_revision == task.code_revision
        # The handoff is one genuine central-factory value.
        assert _carries_central_factory_capability(routed) is True
        # The companion observations are bounded and redacted.
        assert projection.child_job_id == child_job_id
        assert projection.occurrence_id == "occ-dr-1"
        assert projection.unit_ordinal == 1
        assert projection.batch_unit_count == 4
        assert projection.transition_event_count == 2
        assert projection.task_spec_sha256 == task.task_spec_sha256
        # The additive source/batch proof fingerprint (V3-04V3d4c6b)
        # is the frozen domain-separated rule over the verified
        # manifest/evidence lineage, the complete batch's publications,
        # and the selected binding — one lowercase SHA-256 hex digest.
        assert projection.source_batch_fingerprint == (
            _expected_source_batch_fingerprint(completion, result, 0)
        )
        assert len(projection.source_batch_fingerprint) == 64
        assert all(
            char in "0123456789abcdef"
            for char in projection.source_batch_fingerprint
        )
        # The additive event-head observation (V3-04V3d4c6b) is exactly
        # the d3c3 observation of this child over the same child-chain
        # proof view: one lowercase SHA-256 hex digest.
        observation = _chain_observation(scene, completion, 1)
        assert projection.event_head_fingerprint == (
            observation.event_head_fingerprint
        )
        assert len(projection.event_head_fingerprint) == 64
        assert all(
            char in "0123456789abcdef"
            for char in projection.event_head_fingerprint
        )
        assert repr(projection) == (
            "<started sidecar child routed agent task projection>"
        )
        assert _SENTINEL not in repr(projection)
        # Zero writes: the durable tables and the publication root are
        # untouched, and a repeated call is idempotent.
        again = _project(scene, root, completion, parent, policy, child_job_id)
        assert again.routed_task.task == routed.task
        assert again.routed_task.snapshot == routed.snapshot
        assert d4c2._counts(scene) == before_counts
        assert _root_files(root) == before_files


@posix_only
def test_judge_b_started_child_projects(tmp_path):
    with _started(tmp_path, "projection-b.db", index=1) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        task = _evidence_task(result, 1)
        assert task.role == "daily_review.judge_b"
        child_job_id = policy.candidates[1].child_job_id
        before_counts = d4c2._counts(scene)
        projection = _project(scene, root, completion, parent, policy, child_job_id)
        routed = projection.routed_task
        assert routed.snapshot == derive_agent_route_snapshot(JUDGE_B_ROUTE_POLICY)
        assert routed.snapshot.route_fingerprint == task.route_fingerprint
        assert routed.task.identity.task_id == task.task_id
        assert routed.task.identity.subject_id == task.subject_id
        assert routed.task.decision_cutoff == task.decision_cutoff
        assert routed.task.expected_provenance.invocation_id == task.invocation_id
        assert routed.task.expected_provenance.code_revision == task.code_revision
        assert _carries_central_factory_capability(routed) is True
        assert projection.unit_ordinal == 2
        assert projection.batch_unit_count == 4
        assert projection.transition_event_count == 2
        # The selected Judge B binding derives a distinct source/batch
        # proof fingerprint from the same verified batch.
        assert projection.source_batch_fingerprint == (
            _expected_source_batch_fingerprint(completion, result, 1)
        )
        observation = _chain_observation(scene, completion, 2)
        assert projection.event_head_fingerprint == (
            observation.event_head_fingerprint
        )
        assert d4c2._counts(scene) == before_counts


@posix_only
def test_source_batch_proof_fingerprint_is_derivation_bound(tmp_path):
    """The source/batch proof fingerprint binds the verified proofs.

    Every covered input — the manifest/evidence lineage identities and
    fingerprints, the canonical registered-batch source digest, one
    unit's committed publication digest, and the selected
    registration/task-binding/route identity — changes the derived
    value, and no caller field can supply it: the projection entry's
    parameter set carries no digest input, and the value is derived
    inside the module only after the complete proofs succeed.
    """

    with _started(tmp_path, "projection-source-batch.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        projection = _project(
            scene, root, completion, parent, policy,
            policy.candidates[0].child_job_id,
        )
        genuine = _expected_source_batch_fingerprint(completion, result, 0)
        assert projection.source_batch_fingerprint == genuine
        publications = _expected_unit_publications(completion)
        drifted_publication = (
            publications[0][0],
            publications[0][1],
            publications[0][2],
            "d" * 64,
        )
        for drift in (
            {"manifest_id": "drspm-forged"},
            {"manifest_fingerprint": "e" * 64},
            {"work_plan_sha256": "1" * 64},
            {"intent_fingerprint": "2" * 64},
            {"evidence_id": "drspe-forged"},
            {"evidence_fingerprint": "3" * 64},
            {"source_payload_sha256": "4" * 64},
            {"unit_publications": (drifted_publication, *publications[1:])},
            {"selected_child_job_id": "drscj-forged"},
            {"selected_task_id": "task-forged"},
            {"selected_task_spec_sha256": "5" * 64},
            {"selected_blind_packet_sha256": "6" * 64},
            {"selected_route_id": "route-forged"},
            {"selected_route_fingerprint": "7" * 64},
        ):
            drifted = _expected_source_batch_fingerprint(
                completion, result, 0, **drift
            )
            assert drifted != genuine, sorted(drift)
        # The two judges' selected bindings derive distinct values over
        # the same verified batch.
        other = _expected_source_batch_fingerprint(completion, result, 1)
        assert other != genuine
        # No caller field can supply the value: the projection entry
        # accepts exactly the six proof inputs and nothing else.
        import inspect

        assert list(
            inspect.signature(
                project_started_sidecar_child_routed_agent_task
            ).parameters
        ) == [
            "store",
            "root",
            "completion",
            "parent_job",
            "policy",
            "child_job_id",
        ]


# -- 2. fail-closed child selection ----------------------------------------------


@posix_only
def test_absent_child_id_rejects(tmp_path):
    with _started(tmp_path, "projection-absent.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_CHILD_SELECTION_TEXT
        ):
            _project(scene, root, completion, parent, policy, "drscj_nonexistent")
        assert d4c2._counts(scene) == before


@posix_only
def test_unstarted_child_rejects(tmp_path):
    with _started(tmp_path, "projection-unstarted.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        # Child 3 stays at its registered SCHEDULED state with no
        # event: it is a genuine batch member, but not a STARTED one.
        child_job_id = policy.candidates[2].child_job_id
        scheduled = scene.store.job_repository().get(child_job_id)
        assert scheduled.status.value == "scheduled"
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_CHILD_NOT_RUNNING_TEXT
        ) as caught:
            _project(scene, root, completion, parent, policy, child_job_id)
        assert str(caught.value) in _REJECTION_TEXTS
        assert _SENTINEL not in str(caught.value)
        assert d4c2._counts(scene) == before


@posix_only
def test_claimed_not_started_child_rejects(tmp_path):
    with _started(tmp_path, "projection-claimed.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        candidate = policy.candidates[3]
        d4c3._claim(scene, root, completion, parent, d4c3._command(candidate))
        claimed = scene.store.job_repository().get(candidate.child_job_id)
        assert claimed.status.value == "claimed"
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_CHILD_NOT_RUNNING_TEXT
        ):
            _project(scene, root, completion, parent, policy, candidate.child_job_id)
        assert d4c2._counts(scene) == before


# -- 3. fail-closed entry arguments and source ownership -------------------------


@posix_only
@pytest.mark.parametrize(
    "mutate",
    [
        lambda c, p, po, cid: (None, po[1], c, p, po[0], cid),
        lambda c, p, po, cid: (po[0], None, c, p, po[0], cid),
        lambda c, p, po, cid: (po[0], po[1], object(), p, po[0], cid),
        lambda c, p, po, cid: (po[0], po[1], c, object(), po[0], cid),
        lambda c, p, po, cid: (po[0], po[1], c, p, object(), cid),
        lambda c, p, po, cid: (po[0], po[1], c, p, po[0], ""),
        lambda c, p, po, cid: (po[0], po[1], c, p, po[0], "x" * 257),
    ],
)
def test_lookalike_entry_arguments_reject(tmp_path, mutate):
    with _started(tmp_path, "projection-entry.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        before = d4c2._counts(scene)
        arguments = mutate(
            completion,
            parent,
            (scene, root),
            policy.candidates[0].child_job_id,
        )
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_ENTRY_ARGUMENT_TEXT
        ):
            project_started_sidecar_child_routed_agent_task(*arguments)
        assert d4c2._counts(scene) == before


@posix_only
def test_caller_modified_policy_rejects(tmp_path):
    with _started(tmp_path, "projection-policy.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        # A caller-modified lookalike: the same frozen value with one
        # drifted scalar never equals the fresh derivation. (The drift
        # is written past the frozen constructor — every constructor-
        # valid spelling of this result is already derivation-bound.)
        modified = dataclasses.replace(
            policy,
            occurrence_id=policy.occurrence_id,
        )
        object.__setattr__(modified, "occurrence_id", "occ-forged")
        assert modified != policy
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_POLICY_MISMATCH_TEXT
        ):
            _project(
                scene,
                root,
                completion,
                parent,
                modified,
                policy.candidates[0].child_job_id,
            )
        assert d4c2._counts(scene) == before


@posix_only
def test_foreign_store_rejects(tmp_path):
    with _started(tmp_path, "projection-store.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        foreign_path = tmp_path / "projection-foreign-store.db"
        with CandidateStore.open(foreign_path) as foreign:
            with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection):
                project_started_sidecar_child_routed_agent_task(
                    foreign,
                    root,
                    completion,
                    parent,
                    policy,
                    policy.candidates[0].child_job_id,
                )


@posix_only
def test_foreign_root_rejects(tmp_path):
    with _started(tmp_path, "projection-root.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        empty_root = d4c2._init_root(tmp_path, "projection-empty-root")
        with pytest.raises(Exception) as caught:
            _project(
                scene,
                empty_root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert type(caught.value) is not SidecarChildRoutedTaskProjectionRejection


# -- 4. fail-closed durable lineage ----------------------------------------------


@posix_only
def test_cross_wired_child_inputs_reject(tmp_path):
    with _started(tmp_path, "projection-cross.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        scene.store.close()
        conn = sqlite3.connect(str(scene.store.path))
        try:
            rows = conn.execute(
                "SELECT unit_ordinal, child_input_payload "
                "FROM daily_review_sidecar_child_job_bindings "
                "ORDER BY unit_ordinal"
            ).fetchall()
            first, second = rows[0], rows[1]
            conn.execute(
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET child_input_payload = ? WHERE unit_ordinal = 1",
                (second[1],),
            )
            conn.execute(
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET child_input_payload = ? WHERE unit_ordinal = 2",
                (first[1],),
            )
            conn.commit()
        finally:
            conn.close()
    with CandidateStore.open(scene.store.path) as reopened:
        before = _table_counts(scene.store.path)
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            project_started_sidecar_child_routed_agent_task(
                reopened,
                root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert _table_counts(scene.store.path) == before


@posix_only
def test_partial_registration_batch_rejects(tmp_path):
    with _started(tmp_path, "projection-partial.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        scene.store.close()
        _mutate(
            scene.store.path,
            "DELETE FROM daily_review_sidecar_child_job_bindings "
            "WHERE unit_ordinal = 4",
        )
    with CandidateStore.open(scene.store.path) as reopened:
        before = _table_counts(scene.store.path)
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            project_started_sidecar_child_routed_agent_task(
                reopened,
                root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert _table_counts(scene.store.path) == before


@posix_only
def test_status_only_running_without_chain_rejects(tmp_path):
    with _started(tmp_path, "projection-status-only.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        # Claim child 3, then forge its projection to the STARTED
        # state — status and started_at only, with no START event in
        # the ledger. (The schema's own CHECK already refuses a bare
        # status flip without the claim/lease/start fields, so the
        # forged row carries every scalar field a genuine START
        # writes.) The anchored-chain proof must still fail closed:
        # a stale or forged START receipt without the full anchor is
        # never a STARTED child.
        candidate = policy.candidates[3]
        d4c3._claim(scene, root, completion, parent, d4c3._command(candidate))
        claimed = scene.store.job_repository().get(candidate.child_job_id)
        assert claimed.status.value == "claimed"
        forged_start = (
            claimed.scheduled_at + (claimed.deadline_at - claimed.scheduled_at) * 9 / 16
        )
        child_job_id = candidate.child_job_id
        scene.store.close()
        _mutate(
            scene.store.path,
            (
                "UPDATE jobs SET status = 'running', started_at = ? WHERE job_id = ?",
                (forged_start.isoformat(), child_job_id),
            ),
        )
    with CandidateStore.open(scene.store.path) as reopened:
        before = _table_counts(scene.store.path)
        with pytest.raises(SidecarChildChainReadCorruption):
            project_started_sidecar_child_routed_agent_task(
                reopened,
                root,
                completion,
                parent,
                policy,
                child_job_id,
            )
        assert _table_counts(scene.store.path) == before


@posix_only
def test_removed_publication_leaf_rejects(tmp_path):
    import hashlib

    with _started(tmp_path, "projection-unpublished.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        conn = sqlite3.connect(str(scene.store.path))
        try:
            payload = conn.execute(
                "SELECT child_input_payload "
                "FROM daily_review_sidecar_child_job_bindings "
                "WHERE unit_ordinal = 1"
            ).fetchone()[0]
        finally:
            conn.close()
        digest = hashlib.sha256(payload).hexdigest()
        leaf = Path(root) / "child-inputs" / "sha256" / digest[:2] / f"{digest}.json"
        assert leaf.exists()
        scene.store.close()
        leaf.unlink()
    with CandidateStore.open(scene.store.path) as reopened:
        with pytest.raises(Exception) as caught:
            project_started_sidecar_child_routed_agent_task(
                reopened,
                root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert type(caught.value) is not SidecarChildRoutedTaskProjectionRejection


@posix_only
def test_legacy_manifest_without_evidence_rejects(tmp_path):
    # The same genuine registered/started scene built WITHOUT the
    # c5b evidence transaction: the lineage reader fails closed over
    # the evidence-missing manifest and nothing is projected.
    with d4c3._registered(tmp_path, "projection-legacy.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        d4c3._claim(scene, root, completion, parent, d4c3._command(candidate))
        claimed = scene.store.job_repository().get(candidate.child_job_id)
        d4c4._start(scene, root, completion, parent, d4c4._command(claimed))
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection):
            _project(scene, root, completion, parent, policy, candidate.child_job_id)


@posix_only
def test_result_constructor_rejects_drifted_shapes(tmp_path):
    """The companion result's own shape fence fails closed.

    The unit ordinal must sit inside the batch cardinality it names,
    and the task-spec digest must be exactly one lowercase SHA-256
    hex digest — never free text, an uppercase spelling, or a wrong
    length.
    """

    with _started(tmp_path, "projection-shape.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        projection = _project(
            scene, root, completion, parent, policy, policy.candidates[0].child_job_id
        )
        base = {
            "routed_task": projection.routed_task,
            "child_job_id": projection.child_job_id,
            "occurrence_id": projection.occurrence_id,
            "unit_ordinal": projection.unit_ordinal,
            "batch_unit_count": projection.batch_unit_count,
            "transition_event_count": projection.transition_event_count,
            "event_head_fingerprint": projection.event_head_fingerprint,
            "source_batch_fingerprint": projection.source_batch_fingerprint,
            "task_spec_sha256": projection.task_spec_sha256,
        }
        for drift in (
            {"unit_ordinal": 0},
            {"unit_ordinal": 5},
            {"batch_unit_count": 0},
            {"task_spec_sha256": "not-a-digest"},
            {"task_spec_sha256": "A" * 64},
            {"task_spec_sha256": "a" * 63},
            {"event_head_fingerprint": "not-a-digest"},
            {"event_head_fingerprint": "A" * 64},
            {"event_head_fingerprint": "a" * 63},
            {"source_batch_fingerprint": "not-a-digest"},
            {"source_batch_fingerprint": "A" * 64},
            {"source_batch_fingerprint": "a" * 63},
        ):
            with pytest.raises(ValueError, match=_RESULT_SHAPE_TEXT):
                SidecarStartedChildRoutedAgentTaskProjection(**{**base, **drift})
        # The genuine shape still constructs to the same value.
        assert SidecarStartedChildRoutedAgentTaskProjection(**base) == projection


@posix_only
def test_cross_role_evidence_task_rejects_source_agreement(tmp_path):
    """A judge role diverging from the unit's task ordinal is a mismatch.

    The genuine unit's fixed in-work-item task ordinal is the judge
    role — task 1 is Judge A, task 2 is Judge B — so an evidence task
    of unit 1 carrying the Judge B role spelling (constructible in
    isolation because the fixed A-then-B order is a batch-level
    invariant) must fail the source-agreement proof.
    """

    with _started(tmp_path, "projection-role.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        task_one = _evidence_task(result, 0)
        assert task_one.role == SIDECAR_PREPARE_JUDGE_A_ROLE
        forged = dataclasses.replace(task_one, role=SIDECAR_PREPARE_JUDGE_B_ROLE)
        spec = project_sidecar_child_job_specs(completion)[0]
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_SOURCE_MISMATCH_TEXT
        ):
            _prove_source_agreement(forged, spec)
        # The genuine pair still proves.
        _prove_source_agreement(task_one, spec)


# -- 5. fail-closed route matching -----------------------------------------------


@posix_only
def test_unknown_or_cross_role_route_fingerprints_reject():
    judge_a_fingerprint = derive_agent_route_snapshot(
        JUDGE_A_ROUTE_POLICY
    ).route_fingerprint
    judge_b_fingerprint = derive_agent_route_snapshot(
        JUDGE_B_ROUTE_POLICY
    ).route_fingerprint
    unknown = "0" * 64
    # A fingerprint that matches no current route.
    with pytest.raises(
        SidecarChildRoutedTaskProjectionRejection, match=_ROUTE_MISMATCH_TEXT
    ):
        _resolve_judge_route("daily_review.judge_a", unknown)
    # A cross-role substitution: Judge B's current fingerprint under
    # the Judge A role.
    with pytest.raises(
        SidecarChildRoutedTaskProjectionRejection, match=_ROUTE_MISMATCH_TEXT
    ):
        _resolve_judge_route("daily_review.judge_a", judge_b_fingerprint)
    # A role spelling outside the two fixed judge roles.
    with pytest.raises(
        SidecarChildRoutedTaskProjectionRejection, match=_ROUTE_MISMATCH_TEXT
    ):
        _resolve_judge_route("daily_review.judge_c", judge_a_fingerprint)
    # The one genuine match resolves.
    selection, snapshot = _resolve_judge_route(
        "daily_review.judge_a", judge_a_fingerprint
    )
    assert snapshot == derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY)
    assert selection.identity.role is AgentRole.DAILY_REVIEW_JUDGE_A


@posix_only
def test_duplicate_route_match_rejects(monkeypatch):
    import trader.application.sidecar_child_routed_task_projection as module

    judge_a_fingerprint = derive_agent_route_snapshot(
        JUDGE_A_ROUTE_POLICY
    ).route_fingerprint
    duplicated = (
        module._JUDGE_ROUTES[0],
        (
            "daily_review.judge_b",
            module.AgentRole.DAILY_REVIEW_JUDGE_B,
            JUDGE_A_ROUTE_POLICY,
            module._JUDGE_B_SELECTION,
        ),
    )
    monkeypatch.setattr(module, "_JUDGE_ROUTES", duplicated)
    with pytest.raises(
        SidecarChildRoutedTaskProjectionRejection, match=_ROUTE_MISMATCH_TEXT
    ):
        module._resolve_judge_route("daily_review.judge_a", judge_a_fingerprint)


# -- 6. import/scope guards --------------------------------------------------------


def test_package_import_never_loads_the_projection_module():
    """The application package import stays free of the authority."""

    code = (
        "import sys, trader.application, trader.persistence; "
        "assert 'trader.application.sidecar_child_routed_task_projection' "
        "not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_runtime_surface_imports_the_projection_module():
    """No CLI, automation, execution, or dashboard surface loads it."""

    surfaces = (
        "trader.cli",
        "trader.automation",
        "trader.execution",
        "trader.dashboard_server",
    )
    for surface in surfaces:
        code = (
            f"import sys, {surface}; "
            "assert 'trader.application.sidecar_child_routed_task_projection' "
            "not in sys.modules"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (surface, completed.stderr)


#: The one frozen direct-import set of the projection module: the
#: standard library, the pure Agent contracts and central routing
#: authority, the existing pure source/evidence derivation and
#: validation application modules, and the explicitly isolated
#: read-only V3 persistence/proof seams. Any new dependency is a
#: scope change that must fail this guard.
_ALLOWED_MODULE_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "hashlib",
        "json",
        "pathlib",
        "typing",
        "trader.agents.contracts",
        "trader.agents.routing",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_chain_proof",
        "trader.application.sidecar_child_envelope_policy",
        "trader.application.sidecar_child_input_content",
        "trader.application.sidecar_child_job_spec",
        "trader.application.sidecar_child_registration",
        "trader.application.sidecar_prepare_evidence_lineage",
        "trader.application.sidecar_spawn_completion",
        "trader.jobs",
        "trader.persistence.sidecar_child_input_publication_read",
        "trader.persistence.sidecar_child_input_staging_store",
        "trader.persistence.store",
    }
)

#: Roots the ADR forbids the module's declared import graph from
#: depending on: runtime/backend, gateway, Product Control, scheduler,
#: V2/live, CLI/UI, strategy/risk/approval, and trading surfaces.
_FORBIDDEN_IMPORT_ROOTS = (
    "trader.agents.backends",
    "trader.agents.gateway",
    "trader.agents.backend",
    "trader.application.product_control_read",
    "trader.application.product_control_store",
    "trader.cli",
    "trader.automation",
    "trader.execution",
    "trader.dashboard_server",
    "trader.operations",
    "trader.storage",
    "trader.approvals",
    "prefect",
)


def test_module_imports_only_allowed_dependencies():
    """The declared import graph is the frozen isolated read set.

    An AST-level fence over the module's own direct imports — the
    transitive package-initializer loads shared by the whole family
    (for example the agents package initializer) are outside this
    slice's authority and unchanged by it.
    """

    import ast

    module_path = Path(
        importlib.util.find_spec(
            "trader.application.sidecar_child_routed_task_projection"
        ).origin
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported == _ALLOWED_MODULE_IMPORTS, (
        imported - _ALLOWED_MODULE_IMPORTS,
        _ALLOWED_MODULE_IMPORTS - imported,
    )
    for name in sorted(imported):
        for root in _FORBIDDEN_IMPORT_ROOTS:
            assert not (name == root or name.startswith(root + ".")), (
                name,
                root,
            )


def test_fresh_process_import_smoke():
    """One clean process imports the module without any side effect."""

    code = (
        "import trader.application.sidecar_child_routed_task_projection "
        "as module\n"
        "assert module._JUDGE_ROUTES\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
