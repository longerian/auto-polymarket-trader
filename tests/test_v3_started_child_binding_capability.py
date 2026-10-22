"""Focused V3-04V3d4c6b STARTED-child binding capability tests.

Adversarial coverage for the read-only private capability mint of the
frozen ADR ``docs/architecture/2026-10-22-v3-04v3d4c6b-started-child-
binding-capability-adr.md`` over the genuine c5c STARTED-child scene
harness (loaded file-direct from the focused c5c suite, which itself
loads the d4c4/d4c3/d4c2/c4c2/c4b1 chain and the c5b evidence patch):

1. both judge paths mint positively: one Judge A and one Judge B child
   each yield exactly one module-private capability bound to the exact
   genuine child/task/route identity, task-spec digest, the c5c-issued
   source/batch proof fingerprint (bound verbatim, never derived in
   the capability module), and the mint-time event-head observation,
   plus the one inert c5c ``RoutedAgentTask`` — and the mint performs
   zero writes with fresh genuine re-mints;
2. the capability is minted only after the single genuine c5c proof:
   lookalike entry arguments, a caller-modified policy result, an
   absent child id, and any caller-supplied task/route/event-head/
   source-digest value are never accepted — there is no supported
   public construction, copy, deep-copy, dataclass-replacement, or
   serialization path, and no constructed lookalike ever equals a
   minted capability;
3. fail-closed event heads: a changed (kernel-valid RENEW) head
   yields a distinct observation only after a full fresh proof, a
   corrupt head rejects through the unchanged predecessor seam, and
   an already-minted capability is never current authorization — it
   carries no consume, authorize, or verify surface at all. No newly
   added scene completes or fails a child: every lease renewal stays
   confined to this suite's ``tmp_path`` fixture evidence;
4. fixed redacted ``repr``/errors: neither the capability, the mint,
   nor any fixed failure text renders a source value, identifier,
   digest, fingerprint, token, or hostile exception text;
5. fresh-process import/scope guards keep ``trader.application`` lazy,
   keep every runtime surface free of the module, pin the exact
   public surface and the frozen direct-import set, and prove no
   write, SQL-mutation, second route policy, or forbidden call site
   exists.

Everything is hermetic under ``tmp_path`` isolated V3 stores and
explicit temporary private child-input roots only. The publication
protocol is POSIX-only, so every scene test skips on Windows; the
import/scope guards run everywhere. No test reads, moves, renames,
replaces, or mutates ``data/`` or ``data/trader.db``, and no provider,
credential, network, Agent backend, receipt, publication, or
production artifact is contacted.
"""

import ast
import copy
import dataclasses
import importlib.util
import inspect
import pickle
import subprocess
import sys
from pathlib import Path

import pytest

from trader.agents.routing import (
    JUDGE_A_ROUTE_POLICY,
    JUDGE_B_ROUTE_POLICY,
    RoutedAgentTask,
    _carries_central_factory_capability,
    derive_agent_route_snapshot,
)
from trader.application.sidecar_child_routed_task_projection import (
    SidecarChildRoutedTaskProjectionRejection,
    project_started_sidecar_child_routed_agent_task,
)
from trader.application.sidecar_started_child_binding_capability import (
    _CAPABILITY_CONSTRUCTION_TEXT,
    _CAPABILITY_COPY_TEXT,
    _CAPABILITY_IMMUTABLE_TEXT,
    _CAPABILITY_SERIALIZATION_TEXT,
    _ENTRY_ARGUMENT_TEXT,
    _MINT_SHAPE_TEXT,
    SidecarStartedChildBindingCapabilityRejection,
    SidecarStartedChildBindingMint,
    _StartedChildBindingCapability,
    mint_started_sidecar_child_binding_capability,
)
from trader.jobs import (
    JobTransition,
    JobTransitionKind,
    apply_job_transition,
)
from trader.persistence.errors import SidecarChildChainReadCorruption
from trader.persistence.job_events import (
    encode_event_payloads,
    job_transition_semantic_fingerprint,
)
from trader.persistence.serialization import format_utc
from trader.persistence.store import CandidateStore

# The focused c5c suite is the single source of the genuine
# evidence-registered, claimed, and STARTED scene harness (which
# itself loads the d4c4/d4c3/d4c2/c4c2/c4b1 suites and the c5b
# evidence patch); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c5c_capability_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_child_routed_task_projection.py",
)
c5c = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c5c)

d4c3 = c5c.d4c3
d4c4 = c5c.d4c4
d4c2 = c5c.d4c2

posix_only = c5c.posix_only

#: The claim token doubles as the leak sentinel: every redaction
#: assertion proves this exact value never reaches a rendered string.
_SENTINEL = c5c._SENTINEL

_HEX_DIGITS = frozenset("0123456789abcdef")

_REJECTION_TEXTS = frozenset(
    {
        _ENTRY_ARGUMENT_TEXT,
        _CAPABILITY_CONSTRUCTION_TEXT,
        _CAPABILITY_IMMUTABLE_TEXT,
        _CAPABILITY_COPY_TEXT,
        _CAPABILITY_SERIALIZATION_TEXT,
        _MINT_SHAPE_TEXT,
    }
)


def _is_hex64(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )


def _mint(scene, root, completion, parent, policy, child_job_id):
    return mint_started_sidecar_child_binding_capability(
        scene.store, root, completion, parent, policy, child_job_id
    )


def _project(scene, root, completion, parent, policy, child_job_id):
    """One direct c5c projection over the same genuine scene."""

    return project_started_sidecar_child_routed_agent_task(
        scene.store, root, completion, parent, policy, child_job_id
    )


# -- 1. the two positive judge paths ---------------------------------------------


@posix_only
def test_judge_a_started_child_mints_one_bound_capability(tmp_path):
    with c5c._started(tmp_path, "capability-a.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        task = c5c._evidence_task(result, 0)
        child_job_id = policy.candidates[0].child_job_id
        before_counts = d4c2._counts(scene)
        before_files = c5c._root_files(root)
        mint_value = _mint(scene, root, completion, parent, policy, child_job_id)
        capability = mint_value.capability
        # One inert genuine central-factory routed task is returned.
        assert type(mint_value.routed_task) is RoutedAgentTask
        assert _carries_central_factory_capability(mint_value.routed_task)
        assert mint_value.routed_task.snapshot == derive_agent_route_snapshot(
            JUDGE_A_ROUTE_POLICY
        )
        # The capability binds the exact genuine child/task/route.
        assert type(capability) is _StartedChildBindingCapability
        assert capability.child_job_id == child_job_id
        assert capability.occurrence_id == "occ-dr-1"
        assert capability.unit_ordinal == 1
        assert capability.batch_unit_count == 4
        assert capability.task_id == task.task_id
        assert capability.task_type == "daily_review.dual_judge"
        assert capability.subject_id == task.subject_id
        assert capability.task_spec_sha256 == task.task_spec_sha256
        assert capability.route_role.value == "daily_review.judge_a"
        assert capability.route_id == "daily-review-judge-a-openclaw"
        assert capability.route_version == 1
        assert capability.route_fingerprint == task.route_fingerprint
        # The source/batch proof fingerprint is the c5c-issued value,
        # bound verbatim: it equals the direct c5c projection's own
        # field over the same genuine scene — one lowercase SHA-256
        # hex digest the capability module never derives itself.
        assert _is_hex64(capability.source_batch_fingerprint)
        projection = _project(
            scene, root, completion, parent, policy, child_job_id
        )
        assert capability.source_batch_fingerprint == (
            projection.source_batch_fingerprint
        )
        # The mint-time event-head observation of the verified chain.
        assert capability.transition_event_count == 2
        assert _is_hex64(capability.event_head_fingerprint)
        observation = c5c._chain_observation(scene, completion, 1)
        assert capability.event_head_fingerprint == (
            observation.event_head_fingerprint
        )
        # Fixed redacted reprs.
        assert repr(capability) == "<started sidecar child binding capability>"
        assert repr(mint_value) == "<started sidecar child binding mint>"
        for rendered in (repr(capability), repr(mint_value), str(capability)):
            assert _SENTINEL not in rendered
            assert child_job_id not in rendered
            assert task.task_id not in rendered
            assert task.task_spec_sha256 not in rendered
            assert capability.event_head_fingerprint not in rendered
        # Zero writes: durable tables and the publication root are
        # untouched, and a repeated mint over the unchanged scene is a
        # fresh genuine proof yielding a fresh distinct capability.
        again = _mint(scene, root, completion, parent, policy, child_job_id)
        assert again.routed_task.task == mint_value.routed_task.task
        assert again.routed_task.snapshot == mint_value.routed_task.snapshot
        assert again.capability is not capability
        assert again.capability != capability
        assert again.capability.event_head_fingerprint == (
            capability.event_head_fingerprint
        )
        assert again.capability.source_batch_fingerprint == (
            capability.source_batch_fingerprint
        )
        assert d4c2._counts(scene) == before_counts
        assert c5c._root_files(root) == before_files


@posix_only
def test_judge_b_started_child_mints_one_bound_capability(tmp_path):
    with c5c._started(tmp_path, "capability-b.db", index=1) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        task = c5c._evidence_task(result, 1)
        child_job_id = policy.candidates[1].child_job_id
        before_counts = d4c2._counts(scene)
        mint_value = _mint(scene, root, completion, parent, policy, child_job_id)
        capability = mint_value.capability
        assert capability.child_job_id == child_job_id
        assert capability.unit_ordinal == 2
        assert capability.task_id == task.task_id
        assert capability.subject_id == task.subject_id
        assert capability.task_spec_sha256 == task.task_spec_sha256
        assert capability.route_role.value == "daily_review.judge_b"
        assert capability.route_id == "daily-review-judge-b-openclaw"
        assert capability.route_fingerprint == task.route_fingerprint
        assert capability.route_fingerprint == (
            derive_agent_route_snapshot(JUDGE_B_ROUTE_POLICY).route_fingerprint
        )
        assert mint_value.routed_task.snapshot == derive_agent_route_snapshot(
            JUDGE_B_ROUTE_POLICY
        )
        assert capability.transition_event_count == 2
        assert d4c2._counts(scene) == before_counts


@posix_only
def test_the_two_judge_capabilities_are_mutually_distinct(tmp_path):
    with c5c._started(tmp_path, "capability-ab.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        # The scene harness starts only child 1 (Judge A); start child
        # 2 (Judge B) through the same genuine claim/start writers, so
        # both capabilities mint over validly STARTED RUNNING children.
        # No completion or failure transition exists anywhere in this
        # scene.
        candidate = policy.candidates[1]
        d4c3._claim(scene, root, completion, parent, d4c3._command(candidate))
        claimed = scene.store.job_repository().get(candidate.child_job_id)
        assert claimed.status.value == "claimed"
        d4c4._start(scene, root, completion, parent, d4c4._command(claimed))
        running = scene.store.job_repository().get(candidate.child_job_id)
        assert running.status.value == "running"
        first = _mint(
            scene, root, completion, parent, policy,
            policy.candidates[0].child_job_id,
        )
        second = _mint(
            scene, root, completion, parent, policy,
            policy.candidates[1].child_job_id,
        )
        # Different children, tasks, roles, and routes bind distinct
        # source/batch and event-head observations — and no capability
        # ever equals another minted one.
        assert first.capability.child_job_id != second.capability.child_job_id
        assert first.capability.task_id != second.capability.task_id
        assert first.capability.route_role != second.capability.route_role
        assert first.capability.route_id != second.capability.route_id
        assert (
            first.capability.source_batch_fingerprint
            != second.capability.source_batch_fingerprint
        )
        assert (
            first.capability.event_head_fingerprint
            != second.capability.event_head_fingerprint
        )
        assert first.capability != second.capability
        assert first.capability is not second.capability


# -- 2. no supported construction, copy, or serialization path --------------------


@posix_only
def test_direct_construction_and_forged_containers_reject(tmp_path):
    with c5c._started(tmp_path, "capability-forged.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        mint_value = _mint(
            scene,
            root,
            completion,
            parent,
            policy,
            policy.candidates[0].child_job_id,
        )
        genuine = mint_value.capability
        # Direct construction without the module-private mint token
        # rejects, even when every field value is copied verbatim from
        # one genuine capability.
        with pytest.raises(
            SidecarStartedChildBindingCapabilityRejection,
            match=_CAPABILITY_CONSTRUCTION_TEXT,
        ) as caught:
            _construct_lookalike(genuine)
        assert _SENTINEL not in str(caught.value)
        assert str(caught.value) in _REJECTION_TEXTS
        # A forged mint result container never carries a capability or
        # routed-task lookalike.
        with pytest.raises(ValueError, match=_MINT_SHAPE_TEXT):
            SidecarStartedChildBindingMint(
                capability=object(), routed_task=mint_value.routed_task
            )
        with pytest.raises(ValueError, match=_MINT_SHAPE_TEXT):
            SidecarStartedChildBindingMint(
                capability=genuine, routed_task=object()
            )


def _construct_lookalike(genuine) -> _StartedChildBindingCapability:
    """One token-less construction over a genuine capability's values."""

    return _StartedChildBindingCapability(
        None,
        occurrence_id=genuine.occurrence_id,
        unit_ordinal=genuine.unit_ordinal,
        batch_unit_count=genuine.batch_unit_count,
        child_job_id=genuine.child_job_id,
        task_id=genuine.task_id,
        task_type=genuine.task_type,
        subject_id=genuine.subject_id,
        task_spec_sha256=genuine.task_spec_sha256,
        route_role=genuine.route_role,
        route_id=genuine.route_id,
        route_version=genuine.route_version,
        route_fingerprint=genuine.route_fingerprint,
        source_batch_fingerprint=genuine.source_batch_fingerprint,
        event_head_fingerprint=genuine.event_head_fingerprint,
        transition_event_count=genuine.transition_event_count,
    )


@posix_only
def test_copy_deepcopy_replace_and_serialization_reject(tmp_path):
    with c5c._started(tmp_path, "capability-copy.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        mint_value = _mint(
            scene,
            root,
            completion,
            parent,
            policy,
            policy.candidates[0].child_job_id,
        )
        capability = mint_value.capability
        for operation, text in (
            (lambda: copy.copy(capability), _CAPABILITY_COPY_TEXT),
            (lambda: copy.deepcopy(capability), _CAPABILITY_COPY_TEXT),
            (lambda: copy.deepcopy(mint_value), _CAPABILITY_COPY_TEXT),
            (lambda: pickle.dumps(capability), _CAPABILITY_SERIALIZATION_TEXT),
            (lambda: pickle.dumps(mint_value), _CAPABILITY_SERIALIZATION_TEXT),
        ):
            with pytest.raises(
                SidecarStartedChildBindingCapabilityRejection, match=text
            ):
                operation()
        # Dataclass replacement cannot create an equivalent
        # capability: the capability is not a dataclass at all.
        with pytest.raises(TypeError):
            dataclasses.replace(capability, child_job_id="drscj-forged")
        replaced = dataclasses.replace(
            mint_value, routed_task=mint_value.routed_task
        )
        assert replaced.capability is capability
        with pytest.raises(ValueError, match=_MINT_SHAPE_TEXT):
            dataclasses.replace(mint_value, capability=None)
        # Attribute mutation and deletion reject with fixed text.
        with pytest.raises(
            SidecarStartedChildBindingCapabilityRejection,
            match=_CAPABILITY_IMMUTABLE_TEXT,
        ):
            setattr(capability, "child_job_id", "drscj-forged")
        with pytest.raises(
            SidecarStartedChildBindingCapabilityRejection,
            match=_CAPABILITY_IMMUTABLE_TEXT,
        ):
            delattr(capability, "child_job_id")


@posix_only
def test_lookalike_entry_arguments_reject_before_any_proof(tmp_path):
    with c5c._started(tmp_path, "capability-entry.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        child_job_id = policy.candidates[0].child_job_id
        before = d4c2._counts(scene)
        for arguments in (
            (None, root, completion, parent, policy, child_job_id),
            (scene.store, None, completion, parent, policy, child_job_id),
            (scene.store, root, object(), parent, policy, child_job_id),
            (scene.store, root, completion, object(), policy, child_job_id),
            (scene.store, root, completion, parent, object(), child_job_id),
            (scene.store, root, completion, parent, policy, ""),
            (scene.store, root, completion, parent, policy, "x" * 257),
        ):
            with pytest.raises(
                SidecarStartedChildBindingCapabilityRejection,
                match=_ENTRY_ARGUMENT_TEXT,
            ) as caught:
                mint_started_sidecar_child_binding_capability(*arguments)
            assert _SENTINEL not in str(caught.value)
        assert d4c2._counts(scene) == before


@posix_only
def test_caller_modified_policy_result_rejects_through_c5c(tmp_path):
    with c5c._started(tmp_path, "capability-policy.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        modified = dataclasses.replace(
            policy, occurrence_id=policy.occurrence_id
        )
        object.__setattr__(modified, "occurrence_id", "occ-forged")
        before = d4c2._counts(scene)
        with pytest.raises(SidecarChildRoutedTaskProjectionRejection):
            _mint(
                scene,
                root,
                completion,
                parent,
                modified,
                policy.candidates[0].child_job_id,
            )
        assert d4c2._counts(scene) == before


@posix_only
def test_absent_child_id_rejects_through_c5c(tmp_path):
    with c5c._started(tmp_path, "capability-absent.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        before = d4c2._counts(scene)
        with pytest.raises(SidecarChildRoutedTaskProjectionRejection):
            _mint(scene, root, completion, parent, policy, "drscj_nonexistent")
        assert d4c2._counts(scene) == before


def test_the_mint_holds_exactly_one_c5c_delegation_and_no_route_policy():
    """The mint delegates the complete proof to the one c5c entry.

    The module holds exactly one c5c call site and re-implements no
    part of the projection proof or routing policy: no second route
    table, no central-factory call, no snapshot derivation. The
    source/batch proof fingerprint is the c5c-issued value bound
    verbatim — the module derives no fingerprint of its own, so no
    caller field or local digest can ever supply one.
    """

    source = Path(
        importlib.util.find_spec(
            "trader.application.sidecar_started_child_binding_capability"
        ).origin
    ).read_text(encoding="utf-8")
    assert source.count("project_started_sidecar_child_routed_agent_task(") == 1
    assert "route_agent_task(" not in source
    assert "_JUDGE_ROUTES" not in source
    assert "derive_agent_route_snapshot(" not in source
    # No local fingerprint derivation exists — proven by AST
    # inspection of every import and every call, never by substring
    # scans that would falsely match legitimate bound-field names
    # (``task_spec_sha256``): no hashing or canonical-JSON module is
    # imported and no hash/JSON call site exists anywhere.
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported = [node.module]
        else:
            imported = []
        for name in imported:
            assert name not in ("hashlib", "json"), name
        if isinstance(node, ast.Call):
            callee = node.func
            if isinstance(callee, ast.Name):
                called = callee.id
            elif isinstance(callee, ast.Attribute):
                called = callee.attr
            else:
                called = None
            assert called not in ("sha256", "dumps", "hexdigest"), called
    # No derivation payload marker exists, and the one bound value is
    # the projection's own field, passed verbatim.
    assert "$schema" not in source
    assert (
        "source_batch_fingerprint=projection.source_batch_fingerprint" in source
    )


# -- 3. fail-closed event heads and stale capabilities ----------------------------


def _record_valid_transition(store, child_job_id: str, command) -> None:
    """Append one kernel-valid event and advance the projection row.

    Raw SQL over the isolated store through the same pure V3-02 codec
    the d3c3 fixtures use — never a production writer — mirroring the
    established `_record_event`/`_update_projection` fixture helpers.
    Only used for kernel-valid lease renewals that keep the child
    exactly RUNNING: no newly added scene completes or fails a child
    (V3-04V3d4c6b).
    """

    job = store.job_repository().get(child_job_id)
    result = apply_job_transition(job, command)
    prior_json, command_json, result_json = encode_event_payloads(
        job, command, result
    )
    conn = store.conn
    conn.execute(
        "INSERT INTO job_transition_events ("
        "schema_version, job_id, sequence, idempotency_key, fingerprint,"
        "prior_job_json, command_json, result_json, prior_status,"
        "result_status, prior_attempt_count, result_attempt_count,"
        "recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            1,
            child_job_id,
            len(store.conn.execute(
                "SELECT sequence FROM job_transition_events "
                "WHERE job_id = ? ORDER BY sequence",
                (child_job_id,),
            ).fetchall()) + 1,
            command.idempotency_key,
            job_transition_semantic_fingerprint(command),
            prior_json,
            command_json,
            result_json,
            result.prior_status.value,
            result.result_status.value,
            result.prior_attempt_count,
            result.result_attempt_count,
            format_utc(command.occurred_at),
        ),
    )
    error = result.job.error_classification
    conn.execute(
        "UPDATE jobs SET status = ?, scheduled_at = ?, deadline_at = ?,"
        " attempt_count = ?, max_attempts = ?, lease_owner = ?,"
        " claim_token = ?, lease_until = ?, input_ref = ?, input_hash = ?,"
        " output_ref = ?, output_hash = ?, error_class = ?, error_scope = ?,"
        " runtime_ref = ?, created_at = ?, started_at = ?, completed_at = ?"
        " WHERE job_id = ?",
        (
            result.job.status.value,
            format_utc(result.job.scheduled_at),
            format_utc(result.job.deadline_at),
            result.job.attempt_count,
            result.job.max_attempts,
            result.job.lease_owner,
            result.job.claim_token,
            None if result.job.lease_until is None
            else format_utc(result.job.lease_until),
            result.job.input_ref,
            result.job.input_hash,
            result.job.output_ref,
            result.job.output_hash,
            None if error is None else error.error_class.value,
            None if error is None else error.error_scope.value,
            result.job.runtime_ref,
            format_utc(result.job.created_at),
            None if result.job.started_at is None
            else format_utc(result.job.started_at),
            None if result.job.completed_at is None
            else format_utc(result.job.completed_at),
            child_job_id,
        ),
    )
    conn.commit()


@posix_only
def test_changed_event_head_yields_a_distinct_observation_after_full_proof(tmp_path):
    with c5c._started(tmp_path, "capability-renew.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        child_job_id = policy.candidates[0].child_job_id
        first = _mint(scene, root, completion, parent, policy, child_job_id)
        job = scene.store.job_repository().get(child_job_id)
        # One kernel-valid RENEW keeps the child exactly RUNNING with
        # one more anchored event: a fresh full proof still succeeds
        # and the mint-time event-head observation is distinct. The
        # command sits strictly inside the live lease window and
        # extends the lease strictly beyond the current one, both
        # derived from the job's own windows.
        occurred = job.started_at + (job.lease_until - job.started_at) / 2
        _record_valid_transition(
            scene.store,
            child_job_id,
            JobTransition(
                kind=JobTransitionKind.RENEW,
                idempotency_key="capability-renew",
                expected_attempt_count=job.attempt_count,
                occurred_at=occurred,
                lease_owner=job.lease_owner,
                claim_token=job.claim_token,
                lease_until=job.lease_until
                + (job.deadline_at - job.lease_until) / 2,
            ),
        )
        second = _mint(scene, root, completion, parent, policy, child_job_id)
        assert second.capability.transition_event_count == 3
        assert second.capability.event_head_fingerprint != (
            first.capability.event_head_fingerprint
        )
        # The source/batch binding is unchanged: the same genuine
        # child/task/route lineage, freshly re-proved.
        assert second.capability.source_batch_fingerprint == (
            first.capability.source_batch_fingerprint
        )
        # The stale first capability keeps its mint-time observation
        # (an immutable record) and — with no consumer, validator, or
        # authorization surface anywhere — cannot be presented as the
        # current observation: nothing accepts it.
        assert first.capability.transition_event_count == 2
        public_methods = [
            name
            for name in dir(first.capability)
            if not name.startswith("_")
            and callable(getattr(first.capability, name))
        ]
        assert public_methods == []


@posix_only
def test_corrupt_event_head_rejects_a_fresh_mint(tmp_path):
    with c5c._started(tmp_path, "capability-corrupt.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        child_job_id = policy.candidates[0].child_job_id
        first = _mint(scene, root, completion, parent, policy, child_job_id)
        before = c5c._table_counts(scene.store.path)
        # Corrupt the verified final event's recorded fingerprint: the
        # strict chain proof recomputes it and a fresh mint rejects
        # through the unchanged predecessor seam.
        scene.store.close()
        c5c._mutate(
            scene.store.path,
            (
                "UPDATE job_transition_events SET fingerprint = ? "
                "WHERE job_id = ? AND sequence = 2",
                ("b" * 64, child_job_id),
            ),
        )
    with CandidateStore.open(scene.store.path) as reopened:
        with pytest.raises(SidecarChildChainReadCorruption) as caught:
            mint_started_sidecar_child_binding_capability(
                reopened, root, completion, parent, policy, child_job_id
            )
        assert _SENTINEL not in str(caught.value)
    assert c5c._table_counts(scene.store.path) == before
    # The already-minted capability stays an inert immutable record.
    assert first.capability.transition_event_count == 2


# -- 4. redaction and zero-interaction fences -------------------------------------


@posix_only
def test_no_write_and_no_forbidden_artifact_occurs(tmp_path):
    with c5c._started(tmp_path, "capability-zero.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        before = d4c2._counts(scene)
        before_files = c5c._root_files(root)
        mint_value = _mint(
            scene,
            root,
            completion,
            parent,
            policy,
            policy.candidates[0].child_job_id,
        )
        assert d4c2._counts(scene) == before
        assert c5c._root_files(root) == before_files
        # The mint result carries exactly the capability and the one
        # inert routed task: no receipt, publication, output, result,
        # or acceptance artifact exists on it.
        public_fields = [field.name for field in dataclasses.fields(mint_value)]
        assert public_fields == ["capability", "routed_task"]
        for name in ("consume", "authorize", "verify", "validate", "accept"):
            assert not hasattr(mint_value, name)
            assert not hasattr(mint_value.capability, name)


def test_every_fixed_error_text_is_value_free():
    for text in _REJECTION_TEXTS:
        assert isinstance(text, str) and text.strip()
        assert _SENTINEL not in text
        for fragment in ("drscj", "occ-dr", "sha256:", "token"):
            assert fragment not in text


# -- 5. import/scope guards --------------------------------------------------------


def test_package_import_never_loads_the_capability_module():
    """The application package import stays free of the authority."""

    code = (
        "import sys, trader.application, trader.persistence; "
        "assert 'trader.application.sidecar_started_child_binding_capability' "
        "not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_runtime_surface_imports_the_capability_module():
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
            "assert 'trader.application.sidecar_started_child_binding_capability' "
            "not in sys.modules"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (surface, completed.stderr)


def test_the_module_public_surface_is_exact():
    """Exactly the one mint entry, the mint result, and the rejection."""

    import trader.application.sidecar_started_child_binding_capability as module

    # The names this module itself defines (imported dependencies keep
    # their own home modules) are exactly the one mint entry, the
    # mint result, and the typed rejection — nothing else.
    defined = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and getattr(value, "__module__", None) == module.__name__
    }
    assert defined == {
        "SidecarStartedChildBindingCapabilityRejection",
        "SidecarStartedChildBindingMint",
        "mint_started_sidecar_child_binding_capability",
    }
    signature = inspect.signature(
        mint_started_sidecar_child_binding_capability
    )
    parameters = list(signature.parameters)
    assert parameters == [
        "store",
        "root",
        "completion",
        "parent_job",
        "policy",
        "child_job_id",
    ]
    for parameter in signature.parameters.values():
        assert parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    # The mint entry accepts no capability, task, route, digest,
    # event-head, mapping, backend, or runtime value.
    for forbidden in (
        "task",
        "route",
        "fingerprint",
        "digest",
        "event_head",
        "capability",
        "receipt",
        "mapping",
        "backend",
        "runtime",
        "profile",
        "snapshot",
    ):
        assert forbidden not in parameters, (forbidden, parameters)


#: The one frozen direct-import set of the capability module: the
#: standard library, the inert routed-task contract, the frozen c5c
#: projection entry, and the exact proof-handle contracts. Any new
#: dependency is a scope change that must fail this guard.
_ALLOWED_MODULE_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "pathlib",
        "typing",
        "trader.agents.routing",
        "trader.application.sidecar_child_envelope_policy",
        "trader.application.sidecar_child_routed_task_projection",
        "trader.application.sidecar_spawn_completion",
        "trader.jobs",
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
    """The declared import graph is the frozen isolated read set."""

    module_path = Path(
        importlib.util.find_spec(
            "trader.application.sidecar_started_child_binding_capability"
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


def test_module_source_carries_no_write_or_second_policy_surface():
    """No SQL mutation, no second route policy, no forbidden call."""

    module_path = Path(
        importlib.util.find_spec(
            "trader.application.sidecar_started_child_binding_capability"
        ).origin
    )
    source = module_path.read_text(encoding="utf-8")
    for banned in (
        ".execute(",
        ".executescript(",
        ".commit(",
        ".rollback(",
        "INSERT INTO",
        "DELETE FROM",
        "CREATE TABLE",
        "BEGIN IMMEDIATE",
        "route_agent_task(",
        "_JUDGE_ROUTES",
        "derive_agent_route_snapshot(",
        "accept(",
        "publish(",
        ".run(",
        "append_checkpoint",
        "child_job_chain_read_repository",
    ):
        assert banned not in source, banned
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for verb in ("write", "insert", "commit", "authorize", "consume"):
                assert verb not in node.name, (verb, node.name)


def test_fresh_process_import_smoke():
    """One clean process imports the module without any side effect."""

    code = (
        "import trader.application.sidecar_started_child_binding_capability "
        "as module\n"
        "assert module.SidecarStartedChildBindingMint\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
