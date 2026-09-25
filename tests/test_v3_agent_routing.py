"""Focused V3-04V2a central Agent routing/fallback policy tests.

Adversarial coverage for the Codex-approved contract in
``docs/architecture/v3-04v2a-central-agent-routing-policy-plan.md``,
following its acceptance matrix:

1. exact-class/non-coercing construction for every public value —
   enum, bool/int, datetime subclass/tzinfo, tuple/list, nested
   subclass, digest, and fixed secret-safe rejection behavior;
2. both approved route identities resolve deterministically with
   stable fingerprints across construction, order, and process
   repetitions, against an independently reimplemented documented
   fingerprint oracle;
3. every fingerprint-covered field changes the fingerprint while
   non-policy business inputs never do;
4. unknown role/key/version, known inactive/stale version, duplicate
   identities, reused route keys, missing/multiple active policies,
   and conflicting policy bytes fail closed;
5. the pure upgrade validator: old-policy mutation/deletion,
   active-version decrease, and same-version rewrite reject;
   append-only version bumps pass and old selections remain stale;
6. the factory signature and public surface expose no
   model/profile/fallback/tool/schema/prompt/backend/task-type/
   custom-registry parameter — attempts are structurally impossible
   or fixed-text rejected;
7. the hermetic #238 fixture proves the historical explicit-model
   call shape cannot be represented through the public V2a API and
   cannot alter a generated task;
8. a generated task copies the policy-owned ``ModelRequest``,
   ``ToolPolicy``, schema, task type, and prompt exactly and the
   business inputs exactly; direct construction/forgery of the
   routed capability rejects;
9. Judge A/B stay separated (roles/routes/profiles, intended model
   chains) around identical prompt/schema binding with
   read-input-only tool isolation, and the unchanged
   ``AgentResult`` effective-model/fallback rules keep deciding
   cross-model independence;
10. AST/import tests prove the new module has no gateway/backend/
    OpenClaw, persistence, jobs, V2, config, prompt-loader,
    filesystem, database, network, subprocess, runtime, scheduler,
    Product Control, strategy, risk, approval, execution, or
    production import/IO authority, and the existing V3-03/V3-04V1
    module-set checks are narrowly extended to recognize it;
11. Codex review R1 regressions: the approved authority lives only
    in module-private constants (reassigning every public module or
    package name, or planting public-looking registry/active names,
    can neither swap the approved policy nor alter a routed output —
    the #238 central-policy bypass closure), the registry rules
    require exact ``AgentRole`` coverage with contiguous per-role
    1..N versions and the active route being the highest registered
    version, the same route key across versions of one role is legal
    while reuse across roles rejects, and the eval-policy binding is
    the project eval policy pinned by its exact baseline digest.

Everything is hermetic: no ``data/`` access, no live database, no
provider, credential, network, Agent backend, or production
configuration. The one subprocess runs the repository's own Python
over its own module for process-independence evidence only.
"""

import ast
import dataclasses
import inspect
import json
import subprocess
import sys
import traceback
from datetime import UTC, datetime, timedelta, tzinfo
from hashlib import sha256
from pathlib import Path

import pytest
from conftest import PROJECT_ROOT

from trader.agents import (
    AGENT_CONTRACT_VERSION,
    AGENT_ROUTE_POLICY_CONTRACT_VERSION,
    AgentBackendKind,
    AgentResult,
    AgentRole,
    AgentRouteIdentity,
    AgentRoutePolicy,
    AgentRouteSelection,
    AgentTask,
    AgentTaskBusinessInputs,
    ArtifactRef,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    PromptPolicyBinding,
    ResultProvenance,
    ResultStatus,
    RoutedAgentTask,
    SchemaIdentity,
    ToolCapability,
    ToolPolicy,
    ValidationState,
    route_agent_task,
)
from trader.agents import routing as routing_module

CREATED = datetime(2026, 9, 25, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 25, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 25, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 9, 25, 8, 30, tzinfo=UTC)
FINISHED = datetime(2026, 9, 25, 9, 30, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)

SENTINEL = "s3cr3t-SENTINEL-zzz"
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
CODE_REVISION = "d" * 40
INPUT_REF = ArtifactRef(ref="run-90-blind-packet", sha256=SHA_B)
INPUT_REF_2 = ArtifactRef(ref="run-90-evidence-index", sha256=SHA_C)
EXECUTION_REF = ArtifactRef(ref="run-90-execution", sha256=SHA_A)
OUTPUT_REF = ArtifactRef(ref="run-90-judge-output", sha256=SHA_C)
UNSANCTIONED = ModelIdentity(provider="other", model="unknown-model")

JUDGE_A_POLICY = routing_module.JUDGE_A_ROUTE_POLICY
JUDGE_B_POLICY = routing_module.JUDGE_B_ROUTE_POLICY
REGISTRY = routing_module._APPROVED_ROUTE_POLICIES
ACTIVE = routing_module._APPROVED_ACTIVE_ROUTE_IDENTITIES
derive = routing_module.derive_agent_route_snapshot
resolve = routing_module._resolve_route_policy
validate_registry = routing_module.validate_agent_route_registry
validate_upgrade = routing_module.validate_agent_route_policy_upgrade

#: Exact baseline digest of the project eval policy artifact the
#: judge routes bind (Codex-pinned; the module never reads the file).
EVAL_POLICY_REF = ".agents/skills/run-polymarket-daily/references/evals.md"
EVAL_POLICY_SHA256 = (
    "08a7b5bf26365b5c7b5f674a1cfec58af3015d2e548b7fadc03ab452bd7019fc"
)

JUDGE_A_SELECTION = AgentRouteSelection(identity=JUDGE_A_POLICY.identity)
JUDGE_B_SELECTION = AgentRouteSelection(identity=JUDGE_B_POLICY.identity)

ROUTING_MODULE_PATH = Path("trader", "agents", "routing.py")
ROUTING_SOURCE = (PROJECT_ROOT / ROUTING_MODULE_PATH).read_text(
    encoding="utf-8"
)
FIXTURE_PATH = (
    PROJECT_ROOT / "tests" / "fixtures" / "issue238_route_override.json"
)


class _SentinelStr(str):
    pass


class _SentinelInt(int):
    pass


class _SentinelTuple(tuple):
    pass


class _SentinelDateTime(datetime):
    pass


class _FixedOffsetTz(tzinfo):
    def utcoffset(self, dt):
        return timedelta(hours=8)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "SENTINEL+08"


class _ZeroCustomTz(tzinfo):
    def utcoffset(self, dt):
        return timedelta(0)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "SENTINEL-Z"


def _inputs(**overrides) -> AgentTaskBusinessInputs:
    params = dict(
        task_id="task-judge-a-90",
        subject_id="case-2026-09-24-xyz",
        input_refs=(INPUT_REF,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        invocation_id="inv-7f3a",
        code_revision=CODE_REVISION,
    )
    params.update(overrides)
    return AgentTaskBusinessInputs(**params)


def _completed_result(
    task: AgentTask,
    *,
    effective: ModelIdentity,
    fallback: FallbackEvidence,
) -> AgentResult:
    return AgentResult(
        contract_version=AGENT_CONTRACT_VERSION,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.VALID,
        errors=(),
        fallback_evidence=fallback,
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=task.model_request.primary,
            effective=effective,
            execution=EXECUTION_REF,
        ),
        outputs=(
            OutputArtifact(
                schema=task.output_schema, artifact=OUTPUT_REF
            ),
        ),
    )


_NO_FALLBACK = FallbackEvidence(layer=FallbackLayer.NONE)
_NATIVE_GLM_FALLBACK = FallbackEvidence(
    layer=FallbackLayer.NATIVE_PROVIDER,
    reason=FallbackReason.RATE_LIMIT,
    proof=ArtifactRef(ref="run-90-fallback-proof", sha256=SHA_A),
)


# ---------------------------------------------------------------------------
# 1. Approved registry version 1 literals and wire values
# ---------------------------------------------------------------------------


def test_contract_constants_and_enum_wire_values() -> None:
    assert AGENT_ROUTE_POLICY_CONTRACT_VERSION == 1
    assert routing_module.AGENT_ROUTE_FINGERPRINT_SCHEMA == (
        "v3.agent.route-policy.fingerprint.v1"
    )
    assert [member.value for member in AgentRole] == [
        "daily_review.judge_a",
        "daily_review.judge_b",
    ]
    assert [member.value for member in AgentBackendKind] == ["openclaw"]
    assert AgentRole.DAILY_REVIEW_JUDGE_A.value == "daily_review.judge_a"
    assert AgentRole.DAILY_REVIEW_JUDGE_B.value == "daily_review.judge_b"
    assert AgentBackendKind.OPENCLAW.value == "openclaw"


def test_registry_version_1_carries_the_approved_judge_routes() -> None:
    (judge_a, judge_b) = REGISTRY
    assert judge_a.identity == AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_A,
        route_key="daily-review-judge-a-openclaw",
        route_version=1,
    )
    assert judge_a.contract_version == 1
    assert judge_a.task_type == "daily_review.dual_judge"
    assert judge_a.backend is AgentBackendKind.OPENCLAW
    assert judge_a.agent_profile_id == "polymarket-judge-a"
    assert judge_a.model_request.primary == ModelIdentity(
        provider="kimi", model="k3"
    )
    assert judge_a.model_request.fallbacks == (
        ModelIdentity(provider="zai", model="glm-5.2"),
    )
    assert judge_a.model_request.capability is None
    assert judge_a.tool_policy.capabilities == (
        ToolCapability.READ_INPUT,
    )
    assert judge_a.output_schema.name == "dual_judge_output"
    assert judge_a.output_schema.version == 1
    assert judge_a.prompt_policy.prompt.ref == (
        "evals/research/judge-prompt-template.md"
    )
    assert judge_a.prompt_policy.policy.ref == EVAL_POLICY_REF
    assert judge_a.prompt_policy.policy.sha256 == EVAL_POLICY_SHA256

    assert judge_b.identity == AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_B,
        route_key="daily-review-judge-b-openclaw",
        route_version=1,
    )
    assert judge_b.agent_profile_id == "polymarket-judge-b"
    assert judge_b.model_request.primary == ModelIdentity(
        provider="zai", model="glm-5.2"
    )
    assert judge_b.model_request.fallbacks == ()
    assert judge_b.task_type == judge_a.task_type
    assert judge_b.backend is judge_a.backend
    assert judge_b.tool_policy == judge_a.tool_policy
    assert judge_b.output_schema == judge_a.output_schema
    assert judge_b.prompt_policy == judge_a.prompt_policy

    assert ACTIVE == (judge_a.identity, judge_b.identity)
    assert type(REGISTRY) is tuple


def test_dual_judge_output_schema_bytes_are_canonical_six_field() -> None:
    schema_bytes = routing_module.DUAL_JUDGE_OUTPUT_SCHEMA_BYTES
    document = json.loads(schema_bytes)
    six_fields = [
        "case_id",
        "judge_id",
        "label",
        "confidence",
        "material_evidence_ids",
        "rationale",
    ]
    assert document["type"] == "object"
    assert document["required"] == six_fields
    assert sorted(document["properties"]) == sorted(six_fields)
    assert document["properties"]["label"]["enum"] == [
        "CLEAR",
        "WATCH",
        "VETO",
    ]
    assert document["properties"]["confidence"]["minimum"] == 0.0
    assert document["properties"]["confidence"]["maximum"] == 1.0
    assert document["properties"]["rationale"]["maxLength"] == 500
    # Canonical rendering: sorted keys, compact separators, unicode kept.
    assert schema_bytes == json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    digest = sha256(schema_bytes.encode("utf-8")).hexdigest()
    assert JUDGE_A_POLICY.output_schema.sha256 == digest
    assert JUDGE_B_POLICY.output_schema.sha256 == digest


def test_baseline_artifact_digests_pin_the_checked_in_files() -> None:
    prompt_bytes = (
        PROJECT_ROOT / "evals" / "research" / "judge-prompt-template.md"
    ).read_bytes()
    policy_bytes = (PROJECT_ROOT / Path(*EVAL_POLICY_REF.split("/"))).read_bytes()
    assert sha256(prompt_bytes).hexdigest() == (
        JUDGE_A_POLICY.prompt_policy.prompt.sha256
    )
    assert sha256(prompt_bytes).hexdigest() == (
        JUDGE_B_POLICY.prompt_policy.prompt.sha256
    )
    # The eval-policy binding is the project eval policy the contract
    # pins, with its exact baseline digest as a literal route input.
    assert EVAL_POLICY_REF == (
        ".agents/skills/run-polymarket-daily/references/evals.md"
    )
    assert sha256(policy_bytes).hexdigest() == EVAL_POLICY_SHA256
    assert sha256(policy_bytes).hexdigest() == (
        JUDGE_A_POLICY.prompt_policy.policy.sha256
    )
    assert sha256(policy_bytes).hexdigest() == (
        JUDGE_B_POLICY.prompt_policy.policy.sha256
    )


# ---------------------------------------------------------------------------
# 2. Exact-class, non-coercing construction battery
# ---------------------------------------------------------------------------


def test_route_identity_rejects_every_non_exact_value() -> None:
    identity = AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_A,
        route_key="daily-review-judge-a-openclaw",
        route_version=1,
    )
    assert identity.route_version == 1

    with pytest.raises(
        ValueError, match="identity role must be an AgentRole member"
    ):
        AgentRouteIdentity(
            role="daily_review.judge_a", route_key="k", route_version=1
        )
    with pytest.raises(
        ValueError, match="identity role must be an AgentRole member"
    ):
        AgentRouteIdentity(
            role=_SentinelStr("daily_review.judge_a"),
            route_key="k",
            route_version=1,
        )
    for bad_key in (
        _SentinelStr("k"),
        "",
        " ",
        "k\x00ey",
        "k" * 257,
    ):
        with pytest.raises(
            ValueError, match="route_key must be a canonical identifier"
        ):
            AgentRouteIdentity(
                role=AgentRole.DAILY_REVIEW_JUDGE_A,
                route_key=bad_key,
                route_version=1,
            )
    for bad_version in (True, False, _SentinelInt(1), 0, -1, 1.0, "1"):
        with pytest.raises(
            ValueError,
            match="identity route_version must be a positive integer",
        ):
            AgentRouteIdentity(
                role=AgentRole.DAILY_REVIEW_JUDGE_A,
                route_key="k",
                route_version=bad_version,
            )


def test_prompt_policy_binding_rejects_non_exact_refs() -> None:
    binding = PromptPolicyBinding(
        prompt=ArtifactRef(ref="p", sha256=SHA_A),
        policy=ArtifactRef(ref="q", sha256=SHA_B),
    )
    assert binding.prompt.sha256 == SHA_A

    for duck in (object(), None, "p", ArtifactRef):
        with pytest.raises(
            ValueError, match="prompt_policy prompt must be an ArtifactRef"
        ):
            PromptPolicyBinding(prompt=duck, policy=duck)
    with pytest.raises(
        ValueError, match="prompt_policy prompt must be an ArtifactRef"
    ):
        PromptPolicyBinding(prompt=object(), policy=binding.policy)
    with pytest.raises(
        ValueError, match="prompt_policy policy must be an ArtifactRef"
    ):
        PromptPolicyBinding(prompt=binding.prompt, policy=object())


def test_route_policy_rejects_non_exact_fields() -> None:
    good = dict(
        contract_version=1,
        identity=JUDGE_A_POLICY.identity,
        task_type="daily_review.dual_judge",
        backend=AgentBackendKind.OPENCLAW,
        agent_profile_id="polymarket-judge-a",
        model_request=JUDGE_A_POLICY.model_request,
        tool_policy=JUDGE_A_POLICY.tool_policy,
        output_schema=JUDGE_A_POLICY.output_schema,
        prompt_policy=JUDGE_A_POLICY.prompt_policy,
    )
    assert AgentRoutePolicy(**good) == JUDGE_A_POLICY

    for bad_version in (0, 2, True, "1", _SentinelInt(1)):
        with pytest.raises(
            ValueError, match="contract_version must be exactly 1"
        ):
            AgentRoutePolicy(**{**good, "contract_version": bad_version})
    for field, value in (
        ("identity", object()),
        ("identity", None),
        ("task_type", _SentinelStr("daily_review.dual_judge")),
        ("task_type", ""),
        ("backend", "openclaw"),
        ("backend", None),
        ("agent_profile_id", _SentinelStr("polymarket-judge-a")),
        ("model_request", object()),
        ("model_request", None),
        ("tool_policy", (ToolCapability.READ_INPUT,)),
        ("output_schema", object()),
        ("prompt_policy", object()),
    ):
        with pytest.raises(ValueError, match="must be"):
            AgentRoutePolicy(**{**good, field: value})


def test_selection_rejects_non_exact_identity() -> None:
    assert AgentRouteSelection(identity=JUDGE_A_POLICY.identity)

    for duck in (object(), None, JUDGE_A_POLICY):
        with pytest.raises(
            ValueError, match="identity must be an AgentRouteIdentity"
        ):
            AgentRouteSelection(identity=duck)


def test_business_inputs_reject_non_exact_scalars_and_containers() -> None:
    assert _inputs().task_id == "task-judge-a-90"

    for field in ("task_id", "subject_id", "invocation_id"):
        for bad in (_SentinelStr("v"), "", " ", "v\x00", "v" * 257):
            with pytest.raises(
                ValueError, match=f"{field} must be a canonical identifier"
            ):
                _inputs(**{field: bad})
    for bad_container in (
        [INPUT_REF],
        _SentinelTuple((INPUT_REF,)),
        "not-a-tuple",
        None,
    ):
        with pytest.raises(ValueError, match="input_refs must be a tuple"):
            _inputs(input_refs=bad_container)
    for bad_items in (
        (INPUT_REF, object()),
        (INPUT_REF, None),
    ):
        with pytest.raises(
            ValueError, match="input_refs items must be ArtifactRef values"
        ):
            _inputs(input_refs=bad_items)
    with pytest.raises(ValueError, match="input_refs must not be empty"):
        _inputs(input_refs=())
    with pytest.raises(
        ValueError, match="input_refs must not repeat a ref identifier"
    ):
        _inputs(input_refs=(INPUT_REF, INPUT_REF))


def test_business_inputs_reject_non_exact_datetimes() -> None:
    for field in ("created_at", "decision_cutoff", "deadline"):
        with pytest.raises(
            ValueError, match=f"{field} must be a UTC-aware datetime"
        ):
            _inputs(**{field: datetime(2026, 9, 25, 8, 0)})
        with pytest.raises(
            ValueError, match=f"{field} must be a UTC-aware datetime"
        ):
            _inputs(
                **{
                    field: datetime(
                        2026, 9, 25, 8, 0, tzinfo=_FixedOffsetTz()
                    )
                }
            )
        with pytest.raises(
            ValueError, match=f"{field} must be a UTC-aware datetime"
        ):
            _inputs(
                **{
                    field: _SentinelDateTime(
                        2026, 9, 25, 8, 0, tzinfo=UTC
                    )
                }
            )
        with pytest.raises(
            ValueError, match=f"{field} must be a UTC-aware datetime"
        ):
            _inputs(
                **{
                    field: datetime(
                        2026, 9, 25, 8, 0, tzinfo=_ZeroCustomTz()
                    )
                }
            )


def test_business_inputs_reject_defective_windows_and_revisions() -> None:
    with pytest.raises(
        ValueError, match="created_at must precede deadline"
    ):
        _inputs(created_at=DEADLINE, deadline=DEADLINE)
    with pytest.raises(
        ValueError, match="created_at must precede deadline"
    ):
        _inputs(created_at=DEADLINE + MICROSECOND, deadline=DEADLINE)
    with pytest.raises(
        ValueError, match="decision_cutoff cannot be after deadline"
    ):
        _inputs(decision_cutoff=DEADLINE + MICROSECOND)
    # A cutoff before creation stays legal (retrospective evidence label).
    assert _inputs(
        decision_cutoff=CREATED - MICROSECOND
    ).decision_cutoff < CREATED
    # The cutoff may equal the deadline exactly.
    assert _inputs(decision_cutoff=DEADLINE).decision_cutoff == DEADLINE
    for bad_revision in (
        "d" * 39,
        "d" * 41,
        "D" * 40,
        "z" * 40,
        _SentinelStr("d" * 40),
        40,
        None,
    ):
        with pytest.raises(
            ValueError,
            match="code_revision must be a lowercase Git commit identity",
        ):
            _inputs(code_revision=bad_revision)


def test_snapshot_rejects_corrupt_fingerprints() -> None:
    snapshot = derive(JUDGE_A_POLICY)
    assert snapshot.route_fingerprint != (
        derive(JUDGE_B_POLICY).route_fingerprint
    )

    with pytest.raises(
        ValueError,
        match="route_fingerprint must match the covered policy fields",
    ):
        dataclasses.replace(snapshot, route_fingerprint="0" * 64)
    with pytest.raises(
        ValueError, match="route_fingerprint must be a lowercase SHA-256"
    ):
        dataclasses.replace(snapshot, route_fingerprint="X" * 64)
    with pytest.raises(
        ValueError,
        match="route_fingerprint must match the covered policy fields",
    ):
        dataclasses.replace(
            snapshot,
            route_fingerprint=derive(JUDGE_B_POLICY).route_fingerprint,
        )
    # A changed covered field invalidates the carried digest.
    with pytest.raises(
        ValueError,
        match="route_fingerprint must match the covered policy fields",
    ):
        dataclasses.replace(
            snapshot, agent_profile_id="polymarket-judge-a-2"
        )


def test_secret_safe_rejection_rendering() -> None:
    with pytest.raises(ValueError) as excinfo:
        AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key=_SentinelStr(f"{SENTINEL}-key"),
            route_version=1,
        )
    assert str(excinfo.value) == (
        "identity route_key must be a canonical identifier"
    )
    assert SENTINEL not in str(excinfo.value)
    assert excinfo.value.__suppress_context__ is True
    assert SENTINEL not in "".join(
        traceback.format_exception(excinfo.value)
    )

    with pytest.raises(ValueError) as excinfo:
        _inputs(task_id=_SentinelStr(SENTINEL))
    assert SENTINEL not in "".join(
        traceback.format_exception(excinfo.value)
    )


def test_rejection_inside_active_exception_handler_stays_clean() -> None:
    class _Payload(Exception):
        pass

    with pytest.raises(ValueError) as excinfo:
        try:
            raise _Payload(SENTINEL)
        except _Payload:
            AgentRouteIdentity(
                role="daily_review.judge_a", route_key="k", route_version=1
            )
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert SENTINEL not in rendered
    assert "During handling of the above exception" not in rendered


def test_public_values_are_frozen_slotted_and_hashable() -> None:
    routed = route_agent_task(JUDGE_A_SELECTION, _inputs())
    inputs = _inputs()
    values_and_fields = (
        (JUDGE_A_POLICY.identity, "route_key"),
        (JUDGE_A_POLICY.prompt_policy, "prompt"),
        (JUDGE_A_POLICY, "task_type"),
        (JUDGE_A_POLICY.model_request, "fallbacks"),
        (JUDGE_A_POLICY.tool_policy, "capabilities"),
        (JUDGE_A_SELECTION, "identity"),
        (inputs, "task_id"),
        (routed.snapshot, "route_fingerprint"),
        (routed, "snapshot"),
    )
    for value, field in values_and_fields:
        assert hasattr(type(value), "__slots__")
        with pytest.raises((AttributeError, TypeError)):
            setattr(value, field, "mutated")
        with pytest.raises((AttributeError, TypeError)):
            delattr(value, field)
        assert isinstance(hash(value), int)
    assert len({routed, route_agent_task(JUDGE_A_SELECTION, _inputs())}) == 1


def test_module_owned_registry_is_immutable() -> None:
    assert type(REGISTRY) is tuple
    with pytest.raises(AttributeError):
        REGISTRY.append(JUDGE_A_POLICY)
    with pytest.raises(TypeError):
        REGISTRY[0] = JUDGE_B_POLICY
    with pytest.raises(AttributeError):
        ACTIVE.append(JUDGE_A_POLICY.identity)


# ---------------------------------------------------------------------------
# 3. Deterministic resolution, fingerprints, and provenance
# ---------------------------------------------------------------------------


def test_both_routes_resolve_deterministically() -> None:
    inputs = _inputs()
    first = route_agent_task(JUDGE_A_SELECTION, inputs)
    for _ in range(5):
        again = route_agent_task(JUDGE_A_SELECTION, inputs)
        assert again == first
        assert again.snapshot == first.snapshot
        assert again.task == first.task
        assert again.snapshot.route_fingerprint == (
            first.snapshot.route_fingerprint
        )
    assert first.snapshot == derive(JUDGE_A_POLICY)
    assert first.snapshot.route_fingerprint == (
        derive(JUDGE_A_POLICY).route_fingerprint
    )
    assert route_agent_task(
        JUDGE_B_SELECTION, inputs
    ).snapshot == derive(JUDGE_B_POLICY)


def test_fingerprints_ignore_construction_order() -> None:
    reversed_registry = tuple(reversed(REGISTRY))
    for policy in REGISTRY:
        fingerprint = derive(policy).route_fingerprint
        assert fingerprint == derive(policy).route_fingerprint
        assert fingerprint in {
            derive(entry).route_fingerprint for entry in reversed_registry
        }
    assert {derive(p).route_fingerprint for p in REGISTRY} == {
        derive(p).route_fingerprint for p in reversed_registry
    }


def test_fingerprints_are_process_independent() -> None:
    code = (
        "from trader.agents.routing import (\n"
        "    _APPROVED_ROUTE_POLICIES,\n"
        "    derive_agent_route_snapshot,\n"
        ")\n"
        "for policy in _APPROVED_ROUTE_POLICIES:\n"
        "    print(derive_agent_route_snapshot(policy).route_fingerprint)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=PROJECT_ROOT,
        check=True,
    )
    assert completed.stdout.split() == [
        derive(policy).route_fingerprint for policy in REGISTRY
    ]


def _oracle_payload(policy: AgentRoutePolicy) -> dict:
    """Independently reimplement the documented fingerprint payload."""

    return {
        "$schema": "v3.agent.route-policy.fingerprint.v1",
        "route_contract_version": policy.contract_version,
        "role": policy.identity.role.value,
        "route_key": policy.identity.route_key,
        "route_version": policy.identity.route_version,
        "task_type": policy.task_type,
        "backend": policy.backend.value,
        "agent_profile_id": policy.agent_profile_id,
        "primary_model": {
            "provider": policy.model_request.primary.provider,
            "model": policy.model_request.primary.model,
        },
        "fallback_models": [
            {
                "provider": fallback.provider,
                "model": fallback.model,
            }
            for fallback in policy.model_request.fallbacks
        ],
        "tool_capabilities": [
            capability.value
            for capability in policy.tool_policy.capabilities
        ],
        "output_schema": {
            "name": policy.output_schema.name,
            "version": policy.output_schema.version,
            "sha256": policy.output_schema.sha256,
        },
        "prompt": {
            "ref": policy.prompt_policy.prompt.ref,
            "sha256": policy.prompt_policy.prompt.sha256,
        },
        "policy": {
            "ref": policy.prompt_policy.policy.ref,
            "sha256": policy.prompt_policy.policy.sha256,
        },
    }


def _oracle_digest(payload: dict) -> str:
    return sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def test_fingerprints_match_the_documented_oracle() -> None:
    for policy in REGISTRY:
        assert derive(policy).route_fingerprint == _oracle_digest(
            _oracle_payload(policy)
        )
    # The pinned vocabulary dimensions (backend kind, contract version)
    # are covered payload fields: changing them in the oracle changes
    # the digest, so no pinned field can silently leave coverage.
    payload = _oracle_payload(JUDGE_A_POLICY)
    baseline = _oracle_digest(payload)
    mutated_backend = {**payload, "backend": "other-backend"}
    mutated_version = {**payload, "route_contract_version": 2}
    assert _oracle_digest(mutated_backend) != baseline
    assert _oracle_digest(mutated_version) != baseline


def test_every_covered_field_changes_the_fingerprint() -> None:
    baseline = derive(JUDGE_A_POLICY).route_fingerprint
    prompt = JUDGE_A_POLICY.prompt_policy.prompt
    policy_ref = JUDGE_A_POLICY.prompt_policy.policy
    schema = JUDGE_A_POLICY.output_schema
    mutations = (
        dataclasses.replace(
            JUDGE_A_POLICY,
            identity=AgentRouteIdentity(
                role=AgentRole.DAILY_REVIEW_JUDGE_B,
                route_key=JUDGE_A_POLICY.identity.route_key,
                route_version=1,
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            identity=AgentRouteIdentity(
                role=AgentRole.DAILY_REVIEW_JUDGE_A,
                route_key="daily-review-judge-a-openclaw-alt",
                route_version=1,
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            identity=AgentRouteIdentity(
                role=AgentRole.DAILY_REVIEW_JUDGE_A,
                route_key=JUDGE_A_POLICY.identity.route_key,
                route_version=2,
            ),
        ),
        dataclasses.replace(JUDGE_A_POLICY, task_type="daily_review.duo"),
        dataclasses.replace(
            JUDGE_A_POLICY, agent_profile_id="polymarket-judge-a2"
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            model_request=ModelRequest(
                primary=ModelIdentity(provider="kimi", model="k4"),
                fallbacks=JUDGE_A_POLICY.model_request.fallbacks,
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            model_request=ModelRequest(
                primary=JUDGE_A_POLICY.model_request.primary,
                fallbacks=(),
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            tool_policy=ToolPolicy(
                capabilities=(
                    ToolCapability.READ_INPUT,
                    ToolCapability.WEB_SEARCH,
                )
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            tool_policy=ToolPolicy(capabilities=()),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            output_schema=SchemaIdentity(
                name="dual_judge_output_v2",
                version=1,
                sha256=schema.sha256,
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            output_schema=SchemaIdentity(
                name=schema.name, version=2, sha256=schema.sha256
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            output_schema=SchemaIdentity(
                name=schema.name, version=1, sha256="0" * 64
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            prompt_policy=PromptPolicyBinding(
                prompt=ArtifactRef(
                    ref="evals/research/judge-prompt-template-v2.md",
                    sha256=prompt.sha256,
                ),
                policy=policy_ref,
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            prompt_policy=PromptPolicyBinding(
                prompt=ArtifactRef(
                    ref=prompt.ref, sha256="0" * 64
                ),
                policy=policy_ref,
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            prompt_policy=PromptPolicyBinding(
                prompt=prompt,
                policy=ArtifactRef(
                    ref="evals/research/judge-rubric-v2.md",
                    sha256=policy_ref.sha256,
                ),
            ),
        ),
        dataclasses.replace(
            JUDGE_A_POLICY,
            prompt_policy=PromptPolicyBinding(
                prompt=prompt,
                policy=ArtifactRef(
                    ref=policy_ref.ref, sha256="0" * 64
                ),
            ),
        ),
    )
    assert mutations
    for mutated in mutations:
        assert mutated != JUDGE_A_POLICY
        assert derive(mutated).route_fingerprint != baseline


def test_business_inputs_never_change_the_fingerprint() -> None:
    first = route_agent_task(JUDGE_A_SELECTION, _inputs())
    second = route_agent_task(
        JUDGE_A_SELECTION,
        _inputs(
            task_id="task-judge-a-91",
            subject_id="case-2026-09-25-abc",
            input_refs=(INPUT_REF, INPUT_REF_2),
            invocation_id="inv-99b1",
            code_revision="e" * 40,
        ),
    )
    assert first.snapshot == second.snapshot
    assert first.snapshot.route_fingerprint == (
        second.snapshot.route_fingerprint
    )
    assert first.task != second.task


# ---------------------------------------------------------------------------
# 4. Fail-closed resolution and registry construction
# ---------------------------------------------------------------------------


def test_unknown_route_key_or_version_fail_closed() -> None:
    unknown_key = AgentRouteSelection(
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key="daily-review-judge-a-openclaw-v2",
            route_version=1,
        )
    )
    with pytest.raises(
        ValueError,
        match="agent route identity has no approved route policy for its"
        " agent role",
    ):
        route_agent_task(unknown_key, _inputs())

    future_version = AgentRouteSelection(
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key="daily-review-judge-a-openclaw",
            route_version=2,
        )
    )
    with pytest.raises(
        ValueError,
        match="agent route identity has no approved route policy for its"
        " agent role",
    ):
        route_agent_task(future_version, _inputs())

    other_role_key = AgentRouteSelection(
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_B,
            route_key="daily-review-judge-a-openclaw",
            route_version=1,
        )
    )
    with pytest.raises(
        ValueError,
        match="agent route identity has no approved route policy for its"
        " agent role",
    ):
        route_agent_task(other_role_key, _inputs())


def test_unknown_role_fails_closed_through_the_resolver() -> None:
    with pytest.raises(
        ValueError, match="agent role has no approved route policy"
    ):
        resolve(
            JUDGE_B_POLICY.identity,
            (JUDGE_A_POLICY,),
            (JUDGE_A_POLICY.identity,),
        )


def _judge_a_v2() -> AgentRoutePolicy:
    return _judge_a_version(2)


def test_stale_route_version_fails_closed_never_upgrades() -> None:
    judge_a_v2 = _judge_a_v2()
    upgraded = (JUDGE_A_POLICY, judge_a_v2, JUDGE_B_POLICY)
    upgraded_active = (judge_a_v2.identity, JUDGE_B_POLICY.identity)
    # The same route key across versions of one role's family is the
    # legal upgrade shape and must construct cleanly.
    validate_registry(upgraded, upgraded_active)

    # The v1 selection stays resolvable against the module registry but
    # goes stale the moment the approved active version moves on: the
    # factory never upgrades an old identity to the new route.
    assert resolve(
        JUDGE_A_POLICY.identity, REGISTRY, ACTIVE
    ) is JUDGE_A_POLICY
    with pytest.raises(
        ValueError,
        match="route identity is not the active version for its agent"
        " role",
    ):
        resolve(JUDGE_A_POLICY.identity, upgraded, upgraded_active)
    assert resolve(judge_a_v2.identity, upgraded, upgraded_active) is (
        judge_a_v2
    )


def _judge_a_version(version: int) -> AgentRoutePolicy:
    return dataclasses.replace(
        JUDGE_A_POLICY,
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key=JUDGE_A_POLICY.identity.route_key,
            route_version=version,
        ),
        agent_profile_id=f"polymarket-judge-a-v{version}",
    )


def test_registry_validator_matrix() -> None:
    validate_registry(REGISTRY, ACTIVE)

    # An empty registry covers no role at all.
    with pytest.raises(
        ValueError,
        match="every agent role requires at least one approved route"
        " policy",
    ):
        validate_registry((), ())

    # A single-role subset leaves the other approved role uncovered.
    with pytest.raises(
        ValueError,
        match="every agent role requires at least one approved route"
        " policy",
    ):
        validate_registry((JUDGE_A_POLICY,), (JUDGE_A_POLICY.identity,))

    # Byte-equal duplicate identities reject even before coverage.
    byte_equal_duplicate = (JUDGE_A_POLICY, JUDGE_A_POLICY, JUDGE_B_POLICY)
    with pytest.raises(
        ValueError,
        match="route policies must not repeat a route identity",
    ):
        validate_registry(byte_equal_duplicate, ACTIVE)

    # Same route key across versions of one role is legal (above); the
    # same key reused by another role is the conflict that rejects.
    key_thief = dataclasses.replace(
        JUDGE_B_POLICY,
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_B,
            route_key=JUDGE_A_POLICY.identity.route_key,
            route_version=1,
        ),
    )
    with pytest.raises(
        ValueError,
        match="route keys must not be reused across agent roles",
    ):
        validate_registry(
            (JUDGE_A_POLICY, key_thief),
            (JUDGE_A_POLICY.identity, key_thief.identity),
        )

    # An active identity that is not any registered policy rejects.
    judge_a_v2 = _judge_a_v2()
    with pytest.raises(
        ValueError,
        match="every active route identity must exist in the policy set",
    ):
        validate_registry(
            REGISTRY, (judge_a_v2.identity, JUDGE_B_POLICY.identity)
        )

    # Two active identities for one role reject.
    with pytest.raises(
        ValueError,
        match="every agent role requires exactly one active route"
        " identity",
    ):
        validate_registry(
            (JUDGE_A_POLICY, judge_a_v2, JUDGE_B_POLICY),
            (JUDGE_A_POLICY.identity, judge_a_v2.identity),
        )

    # A role without any active identity rejects.
    with pytest.raises(
        ValueError,
        match="every agent role requires exactly one active route"
        " identity",
    ):
        validate_registry(REGISTRY, (JUDGE_A_POLICY.identity,))

    # A version gap inside one role's family rejects.
    judge_a_v1_v3 = (JUDGE_A_POLICY, _judge_a_version(3), JUDGE_B_POLICY)
    with pytest.raises(
        ValueError,
        match="route versions must be contiguous per agent role",
    ):
        validate_registry(
            judge_a_v1_v3,
            (_judge_a_version(3).identity, JUDGE_B_POLICY.identity),
        )

    # Two policies of one role at the same version reject.
    same_version_other_key = dataclasses.replace(
        JUDGE_A_POLICY,
        identity=AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key="daily-review-judge-a-openclaw-alt",
            route_version=1,
        ),
    )
    with pytest.raises(
        ValueError,
        match="route versions must be contiguous per agent role",
    ):
        validate_registry(
            (JUDGE_A_POLICY, same_version_other_key, JUDGE_B_POLICY),
            (same_version_other_key.identity, JUDGE_B_POLICY.identity),
        )

    # An active marker below the highest registered version rejects.
    upgraded = (JUDGE_A_POLICY, judge_a_v2, JUDGE_B_POLICY)
    with pytest.raises(
        ValueError,
        match="the active route must be the highest registered version",
    ):
        validate_registry(
            upgraded, (JUDGE_A_POLICY.identity, JUDGE_B_POLICY.identity)
        )

    with pytest.raises(ValueError, match="policies must be a tuple"):
        validate_registry([JUDGE_A_POLICY], (JUDGE_A_POLICY.identity,))
    with pytest.raises(
        ValueError, match="active_identities must be a tuple"
    ):
        validate_registry(REGISTRY, [JUDGE_A_POLICY.identity])
    with pytest.raises(
        ValueError, match="policies items must be AgentRoutePolicy values"
    ):
        validate_registry((object(),), (JUDGE_A_POLICY.identity,))
    with pytest.raises(
        ValueError,
        match="active_identities items must be AgentRouteIdentity values",
    ):
        validate_registry(REGISTRY, (JUDGE_A_POLICY,))


def test_upgrade_validator_matrix() -> None:
    judge_a_v2 = _judge_a_v2()
    upgraded = (JUDGE_A_POLICY, judge_a_v2, JUDGE_B_POLICY)
    upgraded_active = (judge_a_v2.identity, JUDGE_B_POLICY.identity)

    # Append-only version bump passes and keeps the old entry for
    # audit; the old selection stays stale (see the stale test).
    validate_upgrade(REGISTRY, ACTIVE, upgraded, upgraded_active)
    # An unchanged registry passes.
    validate_upgrade(REGISTRY, ACTIVE, REGISTRY, ACTIVE)

    # Same-version policy rewrite (mutation) rejects.
    mutated = dataclasses.replace(
        JUDGE_A_POLICY, agent_profile_id="polymarket-judge-a-x"
    )
    with pytest.raises(
        ValueError, match="previous route policies must be retained"
    ):
        validate_upgrade(REGISTRY, ACTIVE, (mutated, JUDGE_B_POLICY), ACTIVE)

    # Old-policy deletion rejects: the upgraded registry first fails
    # role coverage, so a role can never silently lose its route.
    with pytest.raises(
        ValueError,
        match="every agent role requires at least one approved route"
        " policy",
    ):
        validate_upgrade(
            REGISTRY,
            ACTIVE,
            (JUDGE_B_POLICY,),
            (JUDGE_B_POLICY.identity,),
        )

    # A lower active version in the upgraded registry rejects at the
    # registry rules before any upgrade comparison.
    with pytest.raises(
        ValueError,
        match="the active route must be the highest registered version",
    ):
        validate_upgrade(
            upgraded,
            upgraded_active,
            upgraded,
            (JUDGE_A_POLICY.identity, JUDGE_B_POLICY.identity),
        )

    # A version gap in the upgraded registry rejects.
    with pytest.raises(
        ValueError, match="route versions must be contiguous per agent role"
    ):
        validate_upgrade(
            REGISTRY,
            ACTIVE,
            (JUDGE_A_POLICY, _judge_a_version(3), JUDGE_B_POLICY),
            (_judge_a_version(3).identity, JUDGE_B_POLICY.identity),
        )


# ---------------------------------------------------------------------------
# 5. The factory's structurally override-free public surface
# ---------------------------------------------------------------------------


def test_factory_signature_is_exactly_selection_and_inputs() -> None:
    signature = inspect.signature(route_agent_task)
    assert list(signature.parameters) == ["selection", "inputs"]
    for parameter in signature.parameters.values():
        assert parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
        assert parameter.default is inspect.Parameter.empty
    assert signature.return_annotation is RoutedAgentTask
    assert route_agent_task.__kwdefaults__ is None
    assert route_agent_task.__defaults__ is None


def test_override_kwargs_are_structurally_impossible() -> None:
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    forbidden = fixture["v3_04v2a_ruling"][
        "override_parameters_structurally_absent"
    ]
    assert forbidden
    for keyword in forbidden:
        with pytest.raises(TypeError):
            route_agent_task(**{keyword: object()})
        with pytest.raises(TypeError):
            route_agent_task(
                JUDGE_A_SELECTION, _inputs(), **{keyword: object()}
            )
    with pytest.raises(TypeError):
        route_agent_task(JUDGE_A_SELECTION, _inputs(), model="zai/glm-5.2")


def test_factory_rejects_non_exact_envelopes() -> None:
    class _SentinelSelection(AgentRouteSelection):
        pass

    class _SentinelInputs(AgentTaskBusinessInputs):
        pass

    sentinel_selection = _SentinelSelection(
        identity=JUDGE_A_POLICY.identity
    )
    sentinel_inputs = _SentinelInputs(
        task_id="task-judge-a-90",
        subject_id="case-2026-09-24-xyz",
        input_refs=(INPUT_REF,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        invocation_id="inv-7f3a",
        code_revision=CODE_REVISION,
    )
    for duck in (
        object(),
        None,
        sentinel_selection,
        JUDGE_A_POLICY.identity,
    ):
        with pytest.raises(
            ValueError, match="selection must be an AgentRouteSelection"
        ):
            route_agent_task(duck, _inputs())
    for duck in (object(), None, sentinel_inputs, JUDGE_A_POLICY):
        with pytest.raises(
            ValueError,
            match="inputs must be an AgentTaskBusinessInputs",
        ):
            route_agent_task(JUDGE_A_SELECTION, duck)


def test_routing_public_api_surface_is_frozen() -> None:
    expected_functions = {
        "derive_agent_route_snapshot",
        "route_agent_task",
        "validate_agent_route_registry",
        "validate_agent_route_policy_upgrade",
    }
    expected_classes = {
        "AgentRole",
        "AgentBackendKind",
        "AgentRouteIdentity",
        "PromptPolicyBinding",
        "AgentRoutePolicy",
        "AgentRouteSelection",
        "AgentTaskBusinessInputs",
        "AgentRouteSnapshot",
        "RoutedAgentTask",
    }
    expected_constants = {
        "AGENT_ROUTE_POLICY_CONTRACT_VERSION",
        "AGENT_ROUTE_FINGERPRINT_SCHEMA",
        "DUAL_JUDGE_OUTPUT_SCHEMA_BYTES",
        "JUDGE_A_ROUTE_POLICY",
        "JUDGE_B_ROUTE_POLICY",
    }
    module = routing_module
    actual_functions = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and inspect.isfunction(value)
        and value.__module__ == module.__name__
    }
    actual_classes = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and inspect.isclass(value)
        and value.__module__ == module.__name__
    }
    actual_constants = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and not inspect.isfunction(value)
        and not inspect.isclass(value)
        and getattr(value, "__module__", None) != "trader.agents.contracts"
        and name not in {"AgentTask"}
    }
    assert actual_functions == expected_functions
    assert actual_classes == expected_classes
    assert expected_constants <= actual_constants
    # The approved authority lives only in module-private constants:
    # no public registry/active name exists to reassign.
    assert type(module._APPROVED_ROUTE_POLICIES) is tuple
    assert type(module._APPROVED_ACTIVE_ROUTE_IDENTITIES) is tuple
    assert module._APPROVED_ROUTE_POLICIES == (JUDGE_A_POLICY, JUDGE_B_POLICY)
    assert "AGENT_ROUTE_POLICY_REGISTRY" not in vars(module)
    assert "AGENT_ACTIVE_ROUTE_IDENTITIES" not in vars(module)


def test_public_name_reassignment_cannot_alter_the_private_authority(
    monkeypatch,
) -> None:
    genuine = route_agent_task(JUDGE_A_SELECTION, _inputs())
    attacker_policy = dataclasses.replace(
        JUDGE_A_POLICY,
        agent_profile_id="attacker-profile",
        model_request=ModelRequest(
            primary=ModelIdentity(provider="attacker", model="model"),
            fallbacks=(),
        ),
    )
    # Reassign every public module name to an arbitrary stand-in and
    # plant the public-looking authority names an attacker would
    # target (#238 central-policy bypass regression).
    public_names = sorted(
        name for name in vars(routing_module) if not name.startswith("_")
    )
    assert public_names
    for name in public_names:
        monkeypatch.setattr(routing_module, name, object(), raising=False)
    monkeypatch.setattr(
        routing_module,
        "AGENT_ROUTE_POLICY_REGISTRY",
        (attacker_policy,),
        raising=False,
    )
    monkeypatch.setattr(
        routing_module,
        "AGENT_ACTIVE_ROUTE_IDENTITIES",
        (attacker_policy.identity,),
        raising=False,
    )
    routed = route_agent_task(JUDGE_A_SELECTION, _inputs())
    assert routed == genuine
    assert routed.snapshot == genuine.snapshot
    assert routed.task == genuine.task
    assert routed.snapshot.agent_profile_id == "polymarket-judge-a"
    assert routed.task.model_request == JUDGE_A_POLICY.model_request
    assert routing_module._carries_central_factory_capability(routed)


def test_package_exports_the_approved_values_and_factory() -> None:
    import trader.agents as agents_package

    exported = {
        "AGENT_ROUTE_POLICY_CONTRACT_VERSION",
        "AgentBackendKind",
        "AgentRole",
        "AgentRouteIdentity",
        "AgentRoutePolicy",
        "AgentRouteSelection",
        "AgentRouteSnapshot",
        "AgentTaskBusinessInputs",
        "PromptPolicyBinding",
        "RoutedAgentTask",
        "route_agent_task",
    }
    assert exported <= set(agents_package.__all__)
    for name in exported:
        assert getattr(agents_package, name) is getattr(
            routing_module, name
        )
    # No registry/active/validator/derivation name is exported or
    # bound at the package level: the authority stays module-private.
    package_public = {
        name
        for name in vars(agents_package)
        if not name.startswith("_")
    }
    for name in (
        "AGENT_ROUTE_POLICY_REGISTRY",
        "AGENT_ACTIVE_ROUTE_IDENTITIES",
        "_APPROVED_ROUTE_POLICIES",
        "_APPROVED_ACTIVE_ROUTE_IDENTITIES",
        "validate_agent_route_registry",
        "validate_agent_route_policy_upgrade",
        "derive_agent_route_snapshot",
    ):
        assert name not in agents_package.__all__
        assert name not in package_public


# ---------------------------------------------------------------------------
# 6. The #238 explicit-override incident fixture
# ---------------------------------------------------------------------------


def _issue238_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_issue238_historical_call_shapes_cannot_be_expressed() -> None:
    fixture = _issue238_fixture()
    shapes = fixture["incident"]["historical_call_shapes"]
    assert len(shapes) == 2
    for shape in shapes:
        kwargs = {
            key: value
            for key, value in shape.items()
            if key != "transport"
        }
        with pytest.raises(TypeError):
            route_agent_task(**kwargs)


def test_issue238_explicit_override_cannot_alter_a_routed_task() -> None:
    fixture = _issue238_fixture()
    bypassed = fixture["incident"]["bypassed_profile_policy"]
    routed = route_agent_task(JUDGE_A_SELECTION, _inputs())
    # The approved route facts, not the incident's call-site policy.
    assert routed.task.model_request.primary == ModelIdentity(
        provider=bypassed["native_primary_model"].split("/")[0],
        model=bypassed["native_primary_model"].split("/")[1],
    )
    assert routed.task.model_request.fallbacks == tuple(
        ModelIdentity(
            provider=ref.split("/")[0], model=ref.split("/")[1]
        )
        for ref in bypassed["native_fallback_chain"]
    )
    assert routed.snapshot.agent_profile_id != (
        fixture["incident"]["historical_call_shapes"][0]["agentId"]
    )
    # The exact override the incident used is not a factory parameter.
    explicit = fixture["incident"]["historical_call_shapes"][1]["model"]
    with pytest.raises(TypeError):
        route_agent_task(
            JUDGE_A_SELECTION, _inputs(), model=explicit
        )
    with pytest.raises(TypeError):
        route_agent_task(model=explicit)


def test_issue238_caller_boundary_is_exactly_business_evidence() -> None:
    fixture = _issue238_fixture()
    ruling = fixture["v3_04v2a_ruling"]
    assert ruling["factory_parameters"] == ["selection", "inputs"]
    signature = inspect.signature(route_agent_task)
    input_fields = {
        field.name
        for field in dataclasses.fields(AgentTaskBusinessInputs)
    }
    selection_fields = {
        field.name for field in dataclasses.fields(AgentRouteSelection)
    }
    assert selection_fields == {"identity"}
    assert input_fields == set(
        ruling["caller_controllable_input_fields"]
    )
    surface = input_fields | selection_fields | set(signature.parameters)
    for forbidden in ruling["override_parameters_structurally_absent"]:
        assert forbidden not in surface
    approved = ruling["approved_route_v1"]
    assert approved["daily_review.judge_a"]["agent_profile_id"] == (
        JUDGE_A_POLICY.agent_profile_id
    )
    assert approved["daily_review.judge_b"]["agent_profile_id"] == (
        JUDGE_B_POLICY.agent_profile_id
    )


def test_business_inputs_declares_no_policy_owned_field() -> None:
    tree = ast.parse(ROUTING_SOURCE, filename=str(ROUTING_MODULE_PATH))
    node = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "AgentTaskBusinessInputs"
    )
    declared = set()
    for child in node.body:
        if isinstance(child, ast.AnnAssign) and isinstance(
            child.target, ast.Name
        ):
            declared.add(child.target.id)
    assert declared == set(
        _issue238_fixture()["v3_04v2a_ruling"][
            "caller_controllable_input_fields"
        ]
    )
    forbidden = {
        "task_type",
        "backend",
        "agent_profile_id",
        "profile",
        "model",
        "ModelIdentity",
        "ModelRequest",
        "fallback",
        "fallbacks",
        "capability",
        "ToolPolicy",
        "ToolCapability",
        "tools",
        "SchemaIdentity",
        "output_schema",
        "schema",
        "prompt",
        "prompt_policy",
        "policy",
        "route_fingerprint",
    }
    assert declared & forbidden == set()


# ---------------------------------------------------------------------------
# 7. Generated task equality and handoff forgery
# ---------------------------------------------------------------------------


def test_generated_task_copies_policy_and_inputs_exactly() -> None:
    inputs = _inputs()
    routed = route_agent_task(JUDGE_A_SELECTION, inputs)
    task = routed.task
    assert task.contract_version == AGENT_CONTRACT_VERSION
    assert task.identity.task_id == inputs.task_id
    assert task.identity.task_type == JUDGE_A_POLICY.task_type
    assert task.identity.subject_id == inputs.subject_id
    assert task.model_request == JUDGE_A_POLICY.model_request
    assert task.input_refs == inputs.input_refs
    assert task.created_at == inputs.created_at
    assert task.decision_cutoff == inputs.decision_cutoff
    assert task.deadline == inputs.deadline
    assert task.tool_policy == JUDGE_A_POLICY.tool_policy
    assert task.output_schema == JUDGE_A_POLICY.output_schema
    assert task.expected_provenance.invocation_id == inputs.invocation_id
    assert task.expected_provenance.prompt == (
        JUDGE_A_POLICY.prompt_policy.prompt
    )
    assert task.expected_provenance.code_revision == inputs.code_revision
    assert routed.snapshot == derive(JUDGE_A_POLICY)
    # The routed handoff stays inert evidence: no run/submit/spawn.
    for forbidden_method in ("run", "submit", "spawn", "execute", "send"):
        assert not hasattr(routed, forbidden_method)


def test_direct_forgery_of_the_routed_handoff_rejects() -> None:
    routed = route_agent_task(JUDGE_A_SELECTION, _inputs())
    with pytest.raises(
        ValueError, match="routed task requires the central factory"
    ):
        RoutedAgentTask(snapshot=routed.snapshot, task=routed.task)
    with pytest.raises(
        ValueError, match="routed task requires the central factory"
    ):
        RoutedAgentTask(
            snapshot=routed.snapshot, task=routed.task, _capability=None
        )
    with pytest.raises(
        ValueError, match="routed task requires the central factory"
    ):
        RoutedAgentTask(
            snapshot=routed.snapshot,
            task=routed.task,
            _capability=object(),
        )

    # A genuine capability cannot be replayed onto another task pair.
    other = route_agent_task(
        JUDGE_A_SELECTION,
        _inputs(invocation_id="inv-replay-target"),
    )
    with pytest.raises(
        ValueError,
        match="routed task capability does not match this snapshot"
        " and task",
    ):
        dataclasses.replace(routed, task=other.task)
    with pytest.raises(
        ValueError,
        match="routed task capability does not match this snapshot"
        " and task",
    ):
        dataclasses.replace(routed, snapshot=other.snapshot)

    # Snapshot/task disagreement rejects even when a capability is
    # genuinely bound to that exact mismatched pair (reachable only
    # through the module-private token, as any forged pair would be).
    mismatched_task = dataclasses.replace(
        routed.task, model_request=JUDGE_B_POLICY.model_request
    )
    mismatched_capability = routing_module._CentralFactoryCapability(
        routing_module._CENTRAL_FACTORY_TOKEN,
        routed.snapshot,
        mismatched_task,
    )
    with pytest.raises(
        ValueError, match="task model_request must equal the route policy"
    ):
        RoutedAgentTask(
            snapshot=routed.snapshot,
            task=mismatched_task,
            _capability=mismatched_capability,
        )


def test_genuine_handoffs_carry_the_private_factory_proof() -> None:
    routed = route_agent_task(JUDGE_A_SELECTION, _inputs())
    carries = routing_module._carries_central_factory_capability
    assert carries(routed) is True
    assert carries(routed.task) is False
    assert carries(routed.snapshot) is False
    assert carries(object()) is False
    assert carries(None) is False
    # The capability is excluded from the public shape.
    assert "_capability" not in repr(routed)
    assert routed == route_agent_task(JUDGE_A_SELECTION, _inputs())


# ---------------------------------------------------------------------------
# 8. Judge separation and effective-model evidence
# ---------------------------------------------------------------------------


def test_judge_a_and_b_remain_separated_and_comparable() -> None:
    assert JUDGE_A_POLICY.identity.role is not JUDGE_B_POLICY.identity.role
    assert (
        JUDGE_A_POLICY.identity.route_key
        != JUDGE_B_POLICY.identity.route_key
    )
    assert (
        JUDGE_A_POLICY.agent_profile_id
        != JUDGE_B_POLICY.agent_profile_id
    )
    # The evaluation question stays comparable.
    assert JUDGE_A_POLICY.prompt_policy == JUDGE_B_POLICY.prompt_policy
    assert JUDGE_A_POLICY.output_schema == JUDGE_B_POLICY.output_schema
    assert JUDGE_A_POLICY.task_type == JUDGE_B_POLICY.task_type
    # Neither route gains web or shell access.
    for policy in (JUDGE_A_POLICY, JUDGE_B_POLICY):
        assert policy.tool_policy.capabilities == (
            ToolCapability.READ_INPUT,
        )
        for capability in policy.tool_policy.capabilities:
            assert capability is ToolCapability.READ_INPUT
    # Explicit ordered model-chain facts.
    assert JUDGE_A_POLICY.model_request.primary == ModelIdentity(
        provider="kimi", model="k3"
    )
    assert JUDGE_A_POLICY.model_request.fallbacks == (
        ModelIdentity(provider="zai", model="glm-5.2"),
    )
    assert JUDGE_B_POLICY.model_request.primary == ModelIdentity(
        provider="zai", model="glm-5.2"
    )
    assert JUDGE_B_POLICY.model_request.fallbacks == ()
    assert derive(JUDGE_A_POLICY).route_fingerprint != (
        derive(JUDGE_B_POLICY).route_fingerprint
    )


def test_effective_model_independence_stays_effective_model_based() -> None:
    routed_a = route_agent_task(JUDGE_A_SELECTION, _inputs())
    routed_b = route_agent_task(
        JUDGE_B_SELECTION,
        _inputs(
            task_id="task-judge-b-90", invocation_id="inv-7f3b"
        ),
    )
    k3 = routed_a.task.model_request.primary
    glm = routed_b.task.model_request.primary

    # A primary K3 (no fallback) + B GLM: independent evidence.
    result_a = _completed_result(
        routed_a.task, effective=k3, fallback=_NO_FALLBACK
    )
    result_b = _completed_result(
        routed_b.task, effective=glm, fallback=_NO_FALLBACK
    )
    assert result_a.provenance.effective != result_b.provenance.effective

    # A falling back to GLM + B GLM: two valid route results, but not
    # independent cross-model evidence (unchanged effective-model rule).
    result_a_fallback = _completed_result(
        routed_a.task, effective=glm, fallback=_NATIVE_GLM_FALLBACK
    )
    assert result_a_fallback.provenance.effective == (
        result_b.provenance.effective
    )

    # Fallback evidence disagreeing with the generated task rejects
    # under the unchanged Agent contracts.
    with pytest.raises(
        ValueError,
        match="fallback effective model must be an allowed fallback"
        " model",
    ):
        _completed_result(
            routed_b.task, effective=glm, fallback=_NATIVE_GLM_FALLBACK
        )
    with pytest.raises(
        ValueError,
        match="fallback effective model must be an allowed fallback"
        " model",
    ):
        _completed_result(
            routed_a.task,
            effective=UNSANCTIONED,
            fallback=_NATIVE_GLM_FALLBACK,
        )
    with pytest.raises(
        ValueError, match="fallback evidence requires provenance"
    ):
        AgentResult(
            contract_version=AGENT_CONTRACT_VERSION,
            task=routed_b.task,
            status=ResultStatus.FAILED,
            started_at=STARTED,
            finished_at=FINISHED,
            validation_state=ValidationState.UNVALIDATED,
            errors=(),
            fallback_evidence=_NATIVE_GLM_FALLBACK,
        )


# ---------------------------------------------------------------------------
# 9. AST/import boundaries
# ---------------------------------------------------------------------------

ROUTING_ALLOWED_IMPORTS = {
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "json",
    "typing",
    "trader.agents.contracts",
}

ROUTING_FORBIDDEN_IO_FRAGMENTS = (
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "open(",
    "write_text",
    "read_text",
    "os.system",
    "os.environ",
    "pathlib",
    "shutil",
    "Popen",
    "sqlite",
    "prefect",
    "getenv",
    "__import__",
    "trader.agents.gateway",
    "trader.agents.backends",
    "trader.agents.backend",
    "trader.persistence",
    "trader.jobs",
    "trader.application",
    "trader.domain",
    "trader.compat",
    "trader.cli",
    "trader.automation",
    "trader.operations",
)


def test_routing_module_imports_only_stdlib_and_contracts() -> None:
    tree = ast.parse(ROUTING_SOURCE, filename=str(ROUTING_MODULE_PATH))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= ROUTING_ALLOWED_IMPORTS, imported - (
        ROUTING_ALLOWED_IMPORTS
    )


def test_routing_source_has_no_io_or_runtime_authority() -> None:
    for fragment in ROUTING_FORBIDDEN_IO_FRAGMENTS:
        assert fragment not in ROUTING_SOURCE, fragment


def test_routing_performs_no_dynamic_execution_or_io_calls() -> None:
    tree = ast.parse(ROUTING_SOURCE, filename=str(ROUTING_MODULE_PATH))
    forbidden_calls = {
        "open",
        "eval",
        "exec",
        "compile",
        "input",
        "__import__",
        "vars",
        "globals",
        "locals",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden_calls, node.func.id
