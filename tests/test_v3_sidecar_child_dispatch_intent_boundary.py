"""Focused V3-04V3d4c5d dispatch-intent boundary proof tests.

Adversarial coverage for the smallest read-only proof/contract of the
frozen ADR ``docs/architecture/2026-10-22-v3-04v3d4c5d1-agent-dispatch-
intent-foundation-adr.md`` under its own blocked-write conditional:
the durable first-dispatch INTENT is **not implemented** because the
authenticated current runtime-profile evidence binding cannot be
independently re-read and validated at the intent transaction boundary
without caller override — the only profile-evidence interfaces are the
caller-injected V2b ``OpenClawRuntimeProfileEvidenceSource``/
``OpenClawRuntimeProfileEvidenceVerifier`` ports with no concrete
trusted production source or authenticator and no durable
profile-evidence persistence. The contract therefore proves, strictly
read-only, every binding that IS independently provable for one exact
currently RUNNING registered child (the complete c5c projection plus
the durable lease-fence observation) and names the exact one missing
trusted binding:

1. both judge paths prove positively: one Judge A and one Judge B
   child — each validly claimed then started — yield exactly one
   redacted boundary proof whose child, batch, anchored-chain,
   attempt, lease, task-digest, and route-profile observations agree
   with the genuine durable facts, whose one missing-binding marker
   is the exact frozen member, and whose field set is closed and
   capability-free (no routed task, no capability, no write handle);
2. the proof performs zero writes: every durable table count and the
   publication root's complete file set are unchanged, for successes,
   rejections, and repeated idempotent calls;
3. fail-closed sources: lookalike entry arguments reject with the
   typed fixed text, and the unchanged predecessor seams keep their
   own typed rejection families (c5c child selection and STARTED
   state rejections propagate unchanged);
4. fail-closed fence: a forged-but-shape-valid lease-fence observation
   — a non-RUNNING status, an anchored-event-count disagreement with
   the proven projection, or a RUNNING child holding no live lease
   pair — rejects with the one fixed fence text and zero writes;
5. the blocked-write contract itself: the entry signature accepts
   only the six c5c proof handles and never a profile, evidence,
   verifier, source, transport, backend, gateway, payload, or
   fingerprint input; the module exposes no durable-write or
   SQL-mutation surface; and the fixed blocked report names the two
   exact missing V2b interfaces;
6. fresh-process import/scope guards keep ``trader.application`` lazy,
   keep every runtime surface free of the module, and prove the
   module imports only the frozen isolated read set.

Everything is hermetic under ``tmp_path`` isolated V3 stores and
explicit temporary private child-input roots only. The publication
protocol is POSIX-only, so every scene test skips on Windows; the
pure signature/field-set/blocked-report/import-scope guards run
everywhere. No test reads, moves, renames, replaces, or mutates
``data/`` or ``data/trader.db``, and no provider, credential,
network, Agent backend, gateway, transport, or production artifact
is contacted.
"""

import ast
import dataclasses
import importlib.util
import inspect
import subprocess
import sys
from datetime import timedelta, timezone
from pathlib import Path

import pytest

from trader.agents.routing import (
    JUDGE_A_ROUTE_POLICY,
    JUDGE_B_ROUTE_POLICY,
    derive_agent_route_snapshot,
)
from trader.application.sidecar_child_dispatch_intent_boundary import (
    _BOUNDARY_CLOCK_TEXT,
    _ENTRY_ARGUMENT_TEXT,
    _FENCE_MISMATCH_TEXT,
    _RESULT_SHAPE_TEXT,
    SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT,
    SidecarChildDispatchIntentBoundaryRejection,
    SidecarDispatchIntentMissingBinding,
    SidecarStartedChildDispatchIntentBoundaryProof,
    prove_started_sidecar_child_dispatch_intent_boundary,
)
from trader.application.sidecar_child_routed_task_projection import (
    _CHILD_NOT_RUNNING_TEXT,
    _CHILD_SELECTION_TEXT,
    SidecarChildRoutedTaskProjectionRejection,
)
from trader.jobs import JobStatus

# The focused c5c projection suite is the single source of the genuine
# evidence-registered/started scene harness (which itself loads the
# d4c4 start, d4c3 claim, d4c2 registration, c4c2, c4b1, and manifest
# suites); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c5c_boundary_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_child_routed_task_projection.py",
)
c5c = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c5c)
d4c2 = c5c.d4c2

posix_only = c5c.posix_only

#: The claim token doubles as the leak sentinel: every redaction
#: assertion proves this exact value never reaches a rendered string.
_SENTINEL = c5c._SENTINEL


def _prove(scene, root, completion, parent, policy, child_job_id):
    return prove_started_sidecar_child_dispatch_intent_boundary(
        scene.store, root, completion, parent, policy, child_job_id
    )


def _root_files(root) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in Path(root).rglob("*"))


def _freeze_boundary_clock(monkeypatch, module, lease_until):
    """Pin the fence's current-time boundary just inside the lease.

    The proof owns its time authority — the public entry accepts no
    clock — so tests freeze the module-private canonical-time seam to
    one deterministic instant strictly before the child's durable
    lease expiry, keeping every positive proof independent of real
    wall-clock time. The proof's own reader still fences the seam
    read, exactly as it fences the real wall clock.
    """

    monkeypatch.setattr(
        module,
        "_current_utc_instant",
        lambda: lease_until - timedelta(microseconds=1),
    )


#: The one closed field set of the boundary proof: bounded redacted
#: child, batch, anchored-chain, fence, task-digest, and route-profile
#: observations plus the one named missing trusted binding — and
#: nothing else: no routed task, capability, claim token, payload,
#: event bytes, profile evidence, or write handle ever leaves.
_PROOF_FIELDS = frozenset(
    {
        "child_job_id",
        "occurrence_id",
        "unit_ordinal",
        "batch_unit_count",
        "transition_event_count",
        "attempt_count",
        "lease_held",
        "lease_until",
        "task_spec_sha256",
        "route_fingerprint",
        "agent_profile_id",
        "missing_binding",
    }
)


# -- 1. the two positive judge paths ---------------------------------------------


@posix_only
def test_judge_a_started_child_boundary_proves_and_names_the_missing_binding(
    tmp_path, monkeypatch
):
    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-a.db", index=0) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        task = result.task_binding_evidence.tasks[0]
        child_job_id = policy.candidates[0].child_job_id
        running = scene.store.job_repository().get(child_job_id)
        assert running.status.value == "running"
        assert running.lease_until is not None
        _freeze_boundary_clock(monkeypatch, module, running.lease_until)
        before_counts = d4c2._counts(scene)
        before_files = _root_files(root)
        proof = _prove(scene, root, completion, parent, policy, child_job_id)
        # The bounded redacted observations agree with the durable facts.
        assert proof.child_job_id == child_job_id
        assert proof.occurrence_id == "occ-dr-1"
        assert proof.unit_ordinal == 1
        assert proof.batch_unit_count == 4
        assert proof.transition_event_count == 2
        assert proof.attempt_count == running.attempt_count
        assert proof.attempt_count >= 1
        assert proof.lease_held is True
        assert proof.lease_until == running.lease_until
        assert proof.task_spec_sha256 == task.task_spec_sha256
        assert proof.route_fingerprint == (
            derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY).route_fingerprint
        )
        assert proof.route_fingerprint == task.route_fingerprint
        assert proof.agent_profile_id == "polymarket-judge-a"
        # The one named missing trusted binding is the exact member.
        assert proof.missing_binding is (
            SidecarDispatchIntentMissingBinding.AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE
        )
        # The field set is closed and capability-free, the repr is fixed
        # and secret-safe, and repeated proof is idempotent.
        assert {f.name for f in dataclasses.fields(proof)} == _PROOF_FIELDS
        assert repr(proof) == "<started sidecar child dispatch intent boundary proof>"
        assert _SENTINEL not in repr(proof)
        again = _prove(scene, root, completion, parent, policy, child_job_id)
        assert again == proof
        # Zero writes: the durable tables and the publication root are
        # untouched by both calls.
        assert d4c2._counts(scene) == before_counts
        assert _root_files(root) == before_files


@posix_only
def test_judge_b_started_child_boundary_proves(tmp_path, monkeypatch):
    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-b.db", index=1) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        task = result.task_binding_evidence.tasks[1]
        child_job_id = policy.candidates[1].child_job_id
        running = scene.store.job_repository().get(child_job_id)
        assert running.lease_until is not None
        _freeze_boundary_clock(monkeypatch, module, running.lease_until)
        before_counts = d4c2._counts(scene)
        proof = _prove(scene, root, completion, parent, policy, child_job_id)
        assert proof.unit_ordinal == 2
        assert proof.batch_unit_count == 4
        assert proof.transition_event_count == 2
        assert proof.attempt_count == running.attempt_count
        assert proof.lease_held is True
        assert proof.lease_until == running.lease_until
        assert proof.task_spec_sha256 == task.task_spec_sha256
        assert proof.route_fingerprint == (
            derive_agent_route_snapshot(JUDGE_B_ROUTE_POLICY).route_fingerprint
        )
        assert proof.agent_profile_id == "polymarket-judge-b"
        assert proof.missing_binding is (
            SidecarDispatchIntentMissingBinding.AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE
        )
        assert d4c2._counts(scene) == before_counts


# -- 2. fail-closed entry arguments and predecessor seams ------------------------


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
    with c5c._started(tmp_path, "boundary-entry.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        before = d4c2._counts(scene)
        arguments = mutate(
            completion,
            parent,
            (scene, root),
            policy.candidates[0].child_job_id,
        )
        with pytest.raises(
            SidecarChildDispatchIntentBoundaryRejection, match=_ENTRY_ARGUMENT_TEXT
        ):
            prove_started_sidecar_child_dispatch_intent_boundary(*arguments)
        assert d4c2._counts(scene) == before


@posix_only
def test_absent_child_id_keeps_the_predecessor_rejection(tmp_path):
    with c5c._started(tmp_path, "boundary-absent.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_CHILD_SELECTION_TEXT
        ):
            _prove(scene, root, completion, parent, policy, "drscj_nonexistent")
        assert d4c2._counts(scene) == before


@posix_only
def test_unstarted_child_keeps_the_predecessor_rejection(tmp_path):
    with c5c._started(tmp_path, "boundary-unstarted.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        child_job_id = policy.candidates[2].child_job_id
        scheduled = scene.store.job_repository().get(child_job_id)
        assert scheduled.status.value == "scheduled"
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildRoutedTaskProjectionRejection, match=_CHILD_NOT_RUNNING_TEXT
        ) as caught:
            _prove(scene, root, completion, parent, policy, child_job_id)
        assert _SENTINEL not in str(caught.value)
        assert d4c2._counts(scene) == before


# -- 3. fail-closed lease-fence observation --------------------------------------


def _forged_scene_proof(monkeypatch, module, *, status=None, events=None, lease=False):
    """Patch the fence read with one shape-valid forged observation.

    The genuine proof is captured first; the forgery keeps every other
    observation intact and drifts exactly one fence fact of the
    selected child, so each drift lands in this module's own fence
    check and never in a predecessor seam.
    """

    real = module.prove_sidecar_child_job_chains

    def forged(port, completion):
        proof = real(port, completion)
        children = []
        for observation in proof.children:
            if observation.unit_ordinal != 1:
                children.append(observation)
                continue
            children.append(
                dataclasses.replace(
                    observation,
                    current_status=(
                        status if status is not None else observation.current_status
                    ),
                    transition_event_count=(
                        events if events is not None
                        else observation.transition_event_count
                    ),
                    lease_owner=None if lease else observation.lease_owner,
                    lease_until=None if lease else observation.lease_until,
                )
            )
        return dataclasses.replace(proof, children=tuple(children))

    monkeypatch.setattr(module, "prove_sidecar_child_job_chains", forged)


@posix_only
def test_forged_not_running_fence_observation_rejects(tmp_path, monkeypatch):
    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-fence-status.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        _forged_scene_proof(monkeypatch, module, status=JobStatus.CLAIMED)
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildDispatchIntentBoundaryRejection, match=_FENCE_MISMATCH_TEXT
        ):
            _prove(
                scene,
                root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert d4c2._counts(scene) == before


@posix_only
def test_forged_event_count_fence_observation_rejects(tmp_path, monkeypatch):
    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-fence-count.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        _forged_scene_proof(monkeypatch, module, events=1)
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildDispatchIntentBoundaryRejection, match=_FENCE_MISMATCH_TEXT
        ):
            _prove(
                scene,
                root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert d4c2._counts(scene) == before


@posix_only
def test_leaseless_running_fence_observation_rejects(tmp_path, monkeypatch):
    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-fence-lease.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        _forged_scene_proof(monkeypatch, module, lease=True)
        before = d4c2._counts(scene)
        with pytest.raises(
            SidecarChildDispatchIntentBoundaryRejection, match=_FENCE_MISMATCH_TEXT
        ):
            _prove(
                scene,
                root,
                completion,
                parent,
                policy,
                policy.candidates[0].child_job_id,
            )
        assert d4c2._counts(scene) == before


@posix_only
def test_expired_lease_fence_rejects(tmp_path, monkeypatch):
    """The fence is live only strictly inside its expiry instant.

    The current-time boundary is read by the proof itself — never
    supplied by the caller — so freezing the module-private canonical
    seam to the child's exact durable lease expiry, and one
    microsecond past it, must both fail closed, while one microsecond
    before it still proves. Exact equality at the expiry is already
    expired.
    """

    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-expired.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        child_job_id = policy.candidates[0].child_job_id
        running = scene.store.job_repository().get(child_job_id)
        assert running.lease_until is not None
        before = d4c2._counts(scene)

        def boundary_at(instant):
            return lambda: instant

        # Exact equality at the expiry instant is already expired.
        monkeypatch.setattr(
            module,
            "_current_utc_instant",
            boundary_at(running.lease_until),
        )
        with pytest.raises(
            SidecarChildDispatchIntentBoundaryRejection, match=_FENCE_MISMATCH_TEXT
        ) as caught:
            _prove(scene, root, completion, parent, policy, child_job_id)
        assert _SENTINEL not in str(caught.value)
        # One microsecond past the expiry instant is expired.
        monkeypatch.setattr(
            module,
            "_current_utc_instant",
            boundary_at(running.lease_until + timedelta(microseconds=1)),
        )
        with pytest.raises(
            SidecarChildDispatchIntentBoundaryRejection, match=_FENCE_MISMATCH_TEXT
        ):
            _prove(scene, root, completion, parent, policy, child_job_id)
        # One microsecond before the expiry instant is still live.
        monkeypatch.setattr(
            module,
            "_current_utc_instant",
            boundary_at(running.lease_until - timedelta(microseconds=1)),
        )
        proof = _prove(scene, root, completion, parent, policy, child_job_id)
        assert proof.lease_held is True
        assert proof.lease_until == running.lease_until
        assert d4c2._counts(scene) == before


@posix_only
def test_boundary_clock_failures_reject_secret_safe(tmp_path, monkeypatch):
    """A raising or non-UTC boundary clock read is one fixed rejection.

    The seam is the proof's own time authority, so a hostile read —
    one that raises value-bearing text, a naive instant, a wrong
    type, or a nonzero-offset instant — must normalize to the one
    fixed typed boundary-clock text with no exception chaining, never
    a leaked comparison error or a rendered hostile value.
    """

    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-clock.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        child_job_id = policy.candidates[0].child_job_id
        running = scene.store.job_repository().get(child_job_id)
        assert running.lease_until is not None
        before = d4c2._counts(scene)

        def hostile_raise():
            raise RuntimeError("secret-clock-context")

        for hostile in (
            hostile_raise,
            lambda: running.lease_until.replace(tzinfo=None),
            lambda: "2026-10-21T03:00:00+00:00",
            lambda: running.lease_until.replace(
                tzinfo=timezone(timedelta(hours=3))
            ),
        ):
            monkeypatch.setattr(module, "_current_utc_instant", hostile)
            with pytest.raises(
                SidecarChildDispatchIntentBoundaryRejection,
                match=_BOUNDARY_CLOCK_TEXT,
            ) as caught:
                _prove(scene, root, completion, parent, policy, child_job_id)
            assert str(caught.value) == _BOUNDARY_CLOCK_TEXT
            assert "secret-clock-context" not in str(caught.value)
            assert caught.value.__cause__ is None
            assert caught.value.__context__ is None
        assert d4c2._counts(scene) == before


# -- 4. the result's own shape fence ---------------------------------------------


@posix_only
def test_result_constructor_rejects_drifted_shapes(tmp_path, monkeypatch):
    import trader.application.sidecar_child_dispatch_intent_boundary as module

    with c5c._started(tmp_path, "boundary-shape.db", index=0) as context:
        completion, parent, scene, root, policy, receipt, result = context
        running = scene.store.job_repository().get(policy.candidates[0].child_job_id)
        assert running.lease_until is not None
        _freeze_boundary_clock(monkeypatch, module, running.lease_until)
        proof = _prove(
            scene, root, completion, parent, policy, policy.candidates[0].child_job_id
        )
        base = {f.name: getattr(proof, f.name) for f in dataclasses.fields(proof)}
        for drift in (
            {"unit_ordinal": 0},
            {"unit_ordinal": 5},
            {"batch_unit_count": 0},
            {"transition_event_count": 1},
            {"attempt_count": 0},
            {"lease_held": False},
            {"lease_until": None},
            {"task_spec_sha256": "not-a-digest"},
            {"task_spec_sha256": "A" * 64},
            {"route_fingerprint": "a" * 63},
            {"agent_profile_id": ""},
            {"agent_profile_id": "not canonical!"},
            {"missing_binding": "authenticated-runtime-profile-evidence"},
        ):
            with pytest.raises(ValueError, match=_RESULT_SHAPE_TEXT):
                SidecarStartedChildDispatchIntentBoundaryProof(
                    **{**base, **drift}
                )
        # The genuine shape still constructs to the same value.
        assert SidecarStartedChildDispatchIntentBoundaryProof(**base) == proof


# -- 5. the blocked-write contract -----------------------------------------------


def test_entry_signature_accepts_only_the_six_proof_handles():
    """No profile, evidence, verifier, source, or dispatch input exists."""

    parameters = inspect.signature(
        prove_started_sidecar_child_dispatch_intent_boundary
    ).parameters
    assert list(parameters) == [
        "store",
        "root",
        "completion",
        "parent_job",
        "policy",
        "child_job_id",
    ]
    for name, parameter in parameters.items():
        assert parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD, name
    for forbidden in (
        "profile",
        "evidence",
        "verifier",
        "source",
        "transport",
        "backend",
        "gateway",
        "payload",
        "fingerprint",
        "token",
    ):
        for name in parameters:
            assert forbidden not in name, (forbidden, name)


def test_module_exposes_no_write_or_mutation_surface():
    """No SQL mutation call and no write-named entry exists anywhere."""

    module_path = Path(
        importlib.util.find_spec(
            "trader.application.sidecar_child_dispatch_intent_boundary"
        ).origin
    )
    source = module_path.read_text(encoding="utf-8")
    for forbidden in (
        ".execute(",
        ".executescript(",
        ".commit(",
        ".rollback(",
        "INSERT INTO",
        "DELETE FROM",
        "CREATE TABLE",
        "BEGIN IMMEDIATE",
    ):
        assert forbidden not in source, forbidden
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for verb in (
                "write",
                "insert",
                "commit",
                "issue",
                "record",
                "append",
                "create",
                "delete",
            ):
                assert verb not in node.name, (verb, node.name)


def test_blocked_report_names_the_exact_missing_trusted_binding():
    """The frozen blocker text names the two exact missing interfaces."""

    assert "OpenClawRuntimeProfileEvidenceSource" in (
        SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT
    )
    assert "OpenClawRuntimeProfileEvidenceVerifier" in (
        SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT
    )
    assert "caller-injected" in SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT
    members = list(SidecarDispatchIntentMissingBinding)
    assert len(members) == 1
    assert members[0].value == "authenticated-runtime-profile-evidence"


# -- 6. import/scope guards --------------------------------------------------------


def test_package_import_never_loads_the_boundary_module():
    """The application package import stays free of the authority."""

    code = (
        "import sys, trader.application, trader.persistence; "
        "assert 'trader.application.sidecar_child_dispatch_intent_boundary' "
        "not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_runtime_surface_imports_the_boundary_module():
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
            "assert 'trader.application.sidecar_child_dispatch_intent_boundary' "
            "not in sys.modules"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (surface, completed.stderr)


#: The one frozen direct-import set of the boundary module: the
#: standard library, the frozen c5c projection entry, the d3c3
#: child-chain proof, and the exact proof-handle contracts. Any new
#: dependency is a scope change that must fail this guard.
_ALLOWED_MODULE_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "pathlib",
        "typing",
        "trader.application.sidecar_child_chain_proof",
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
            "trader.application.sidecar_child_dispatch_intent_boundary"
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
        "import trader.application.sidecar_child_dispatch_intent_boundary "
        "as module\n"
        "assert module.SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
