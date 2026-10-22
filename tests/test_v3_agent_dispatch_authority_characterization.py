"""V3-04V3d4c5d0 agent dispatch authority characterization tests.

Deterministic, store-free characterization of the frozen boundary in
``docs/architecture/2026-10-22-v3-04v3d4c5d0-agent-dispatch-authority-
characterization-adr.md``: no existing V3 surface provides a durable,
child-bound, lease-fenced, restart-safe first-dispatch authorization.
V2b CAN trigger a transport call from a genuine routed task — it
merely requires and consumes no durable child intent, binds no child
lease/fence, and has no durable exactly-once or unknown-outcome
handling. Nothing here implies V2b enforces an absence-of-intent
check; it does not.

(a) the c5c STARTED-child projection API/result is one inert V2a
    RoutedAgentTask plus bounded read proof — no durable intent,
    attempt, AgentResult, output, receipt, or publication field;
(b) projection-only activity: the central-factory mint, the c5c
    projection value, and constructing a facade over a counting fake
    transport make zero transport calls. The suite deliberately never
    invokes run — this is NOT evidence that a direct V2b invocation
    without intent is blocked (nothing blocks it; the ADR records that
    exact gap);
(c) the V2b RouteAwareOpenClawFacade signature is exactly one genuine
    RoutedAgentTask over injected ports only, and neither that facade
    nor the stateless AgentGateway acceptance kernel behind it carries
    any durable intent/reconciliation/idempotency/unknown-outcome
    store — the facade + gateway composition is fully in-memory and
    has no durable exactly-once or unknown-outcome semantics (static
    AST and field fences, never an invocation);
(d) C2a/C2b are downstream receipt/publication values, never dispatch
    inputs (field sets, type hints, import sets; no operation calls);
(e) a stale START or a route snapshot alone infers no authority: the
    existing c5c stale-start guards are referenced by name, the pure
    frozen judge-route table rejects stale/unknown/cross-role
    fingerprints, and neither the route snapshot nor the projection
    result carries any V3-02 lease-fence field.

No DB, filesystem publication, live data, provider, OpenClaw
transport, Gateway invocation, network, or runtime dependency is
touched. The POSIX-only c5c store scenes are referenced, never
executed, so every test runs on all platforms including Windows.
"""

import ast
import dataclasses
import importlib.util
import inspect
import typing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.agents.backends.openclaw_route import RouteAwareOpenClawFacade
from trader.agents.contracts import AgentResult, AgentTask, ArtifactRef
from trader.agents.gateway import AgentGateway, GatewayOutcome
from trader.agents.routing import (
    JUDGE_A_ROUTE_POLICY,
    JUDGE_B_ROUTE_POLICY,
    AgentRouteSelection,
    AgentRouteSnapshot,
    AgentTaskBusinessInputs,
    RoutedAgentTask,
    derive_agent_route_snapshot,
    route_agent_task,
)
from trader.application.sidecar_child_routed_task_projection import (
    _ROUTE_MISMATCH_TEXT,
    SidecarChildRoutedTaskProjectionRejection,
    SidecarStartedChildRoutedAgentTaskProjection,
    _resolve_judge_route,
    project_started_sidecar_child_routed_agent_task,
)
from trader.jobs import DomainJob, sidecar_prepare_task_spec_sha256
from trader.persistence.agent_publication import AgentPublicationRequestV1
from trader.persistence.agent_receipt import AgentAcceptanceReceipt

pytestmark = pytest.mark.v3_characterization

#: The existing c5c focused suite holding the stale-start guards.
_C5C_SUITE = (
    Path(__file__).resolve().parent
    / "test_v3_sidecar_child_routed_task_projection.py"
)

#: The existing c5c guards proving that an absent, unstarted,
#: claimed-not-started, or status-only forged-START child never
#: projects. This slice references them; it does not re-execute the
#: POSIX-only store scenes.
_C5C_STALE_START_TESTS = (
    "test_absent_child_id_rejects",
    "test_unstarted_child_rejects",
    "test_claimed_not_started_child_rejects",
    "test_status_only_running_without_chain_rejects",
)

#: The closed field set of the c5c projection result.
_PROJECTION_RESULT_FIELDS = (
    "routed_task",
    "child_job_id",
    "occurrence_id",
    "unit_ordinal",
    "batch_unit_count",
    "transition_event_count",
    "event_head_fingerprint",
    "source_batch_fingerprint",
    "task_spec_sha256",
)

#: Field-name fragments a read-only projection result must never carry.
_PROJECTION_FORBIDDEN_FRAGMENTS = (
    "intent",
    "attempt",
    "claim",
    "lease",
    "token",
    "dispatch",
    "invoke",
    "transport",
    "backend",
    "gateway",
    "provider",
    "result",
    "output",
    "receipt",
    "publication",
)

_HEX_DIGITS = frozenset("0123456789abcdef")
_CREATED_AT = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
_INPUT_SHA256 = "a" * 64


class _CountingTransport:
    """One counting fake southbound transport; never a real surface."""

    def __init__(self) -> None:
        self.calls = 0

    def run(self, request: object) -> bytes:
        self.calls += 1
        return b""


def _direct_imports(module_name: str) -> set[str]:
    """Every module any import statement of one module names."""
    spec = importlib.util.find_spec(module_name)
    assert spec is not None and spec.origin is not None
    tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    return imported


def _public_names(module: object) -> set[str]:
    """The non-underscore module-level names of one module."""
    return {name for name in vars(module) if not name.startswith("_")}


def _callable_public_attributes(value: object) -> list[str]:
    """Non-underscore callable attributes: a dispatch surface probe."""
    return [
        name
        for name in dir(value)
        if not name.startswith("_") and callable(getattr(value, name))
    ]


def _business_inputs() -> AgentTaskBusinessInputs:
    """One fixed genuine business-input value for the central factory."""
    return AgentTaskBusinessInputs(
        task_id="daily-review-task-a1",
        subject_id="cand-1",
        input_refs=(
            ArtifactRef(
                ref="v3://child-inputs/sha256:" + _INPUT_SHA256,
                sha256=_INPUT_SHA256,
            ),
        ),
        created_at=_CREATED_AT,
        decision_cutoff=_CREATED_AT + timedelta(hours=1),
        deadline=_CREATED_AT + timedelta(hours=2),
        invocation_id="inv-20261001-a1",
        code_revision="0" * 40,
    )


def _inert_routed_task() -> RoutedAgentTask:
    """One genuine inert V2a handoff minted by the central factory."""
    return route_agent_task(
        AgentRouteSelection(identity=JUDGE_A_ROUTE_POLICY.identity),
        _business_inputs(),
    )


def _projection_over(
    routed: RoutedAgentTask,
) -> SidecarStartedChildRoutedAgentTaskProjection:
    """One c5c result value over the minted handoff, as c5c would return."""
    task = routed.task
    digest = sidecar_prepare_task_spec_sha256(
        task_id=task.identity.task_id,
        subject_id=task.identity.subject_id,
        input_refs=tuple((item.ref, item.sha256) for item in task.input_refs),
        created_at=task.created_at,
        decision_cutoff=task.decision_cutoff,
        deadline=task.deadline,
        invocation_id=task.expected_provenance.invocation_id,
        code_revision=task.expected_provenance.code_revision,
        route_fingerprint=routed.snapshot.route_fingerprint,
    )
    return SidecarStartedChildRoutedAgentTaskProjection(
        routed_task=routed,
        child_job_id="drscj-1",
        occurrence_id="occ-dr-1",
        unit_ordinal=1,
        batch_unit_count=4,
        transition_event_count=2,
        event_head_fingerprint="b" * 64,
        source_batch_fingerprint="c" * 64,
        task_spec_sha256=digest,
    )


# -- (a) the c5c projection is inert read-only data ------------------------------


def test_c5c_projection_api_is_one_inert_routed_task_and_read_proof():
    parameters = list(
        inspect.signature(
            project_started_sidecar_child_routed_agent_task
        ).parameters
    )
    assert parameters == [
        "store",
        "root",
        "completion",
        "parent_job",
        "policy",
        "child_job_id",
    ]
    result_fields = tuple(
        field.name
        for field in dataclasses.fields(
            SidecarStartedChildRoutedAgentTaskProjection
        )
    )
    assert result_fields == _PROJECTION_RESULT_FIELDS
    hints = typing.get_type_hints(SidecarStartedChildRoutedAgentTaskProjection)
    assert set(hints) == set(_PROJECTION_RESULT_FIELDS)
    assert hints["routed_task"] is RoutedAgentTask
    assert [
        name
        for name in result_fields
        if any(fragment in name for fragment in _PROJECTION_FORBIDDEN_FRAGMENTS)
    ] == []


def test_c5c_module_has_no_dispatch_or_result_surface():
    import trader.application.sidecar_child_routed_task_projection as module

    assert not hasattr(module, "AgentResult")
    assert not hasattr(module, "GatewayOutcome")
    offenders = sorted(
        name
        for name in _public_names(module)
        if any(
            fragment in name.lower()
            for fragment in (
                "gateway",
                "transport",
                "backend",
                "invok",
                "dispatch",
                "intent",
                "attempt",
            )
        )
    )
    assert offenders == []
    imports = _direct_imports(
        "trader.application.sidecar_child_routed_task_projection"
    )
    assert not any(
        name.startswith("trader.agents.gateway")
        or name.startswith("trader.agents.backends")
        for name in imports
    )


def test_c5c_projection_value_is_inert_redacted_and_digest_bound():
    routed = _inert_routed_task()
    projection = _projection_over(routed)
    assert repr(projection) == (
        "<started sidecar child routed agent task projection>"
    )
    assert "token" not in repr(projection)
    assert _callable_public_attributes(routed) == []
    assert _callable_public_attributes(projection) == []
    digest = projection.task_spec_sha256
    assert len(digest) == 64 and all(char in _HEX_DIGITS for char in digest)
    task = routed.task
    assert projection.task_spec_sha256 == sidecar_prepare_task_spec_sha256(
        task_id=task.identity.task_id,
        subject_id=task.identity.subject_id,
        input_refs=tuple((item.ref, item.sha256) for item in task.input_refs),
        created_at=task.created_at,
        decision_cutoff=task.decision_cutoff,
        deadline=task.deadline,
        invocation_id=task.expected_provenance.invocation_id,
        code_revision=task.expected_provenance.code_revision,
        route_fingerprint=routed.snapshot.route_fingerprint,
    )


# -- (b) projection-only activity: zero transport calls --------------------------


def test_projection_activity_and_facade_construction_never_call_the_transport():
    transport = _CountingTransport()
    facade = RouteAwareOpenClawFacade(
        transport=transport,
        profile_evidence=object(),
        profile_verifier=object(),
        artifacts=object(),
        schemas=object(),
        evidence=object(),
        validator=object(),
        clock=object(),
    )
    # Narrow scope: the central-factory mint, the c5c projection value,
    # and facade construction itself perform zero transport calls. The
    # suite deliberately never invokes facade.run and builds no
    # gateway. This is NOT a guard proving V2b blocks intentless
    # dispatch — nothing blocks it; the ADR records that gap for the
    # future dispatcher/integration slice.
    projection = _projection_over(_inert_routed_task())
    assert facade.transport is transport
    assert projection is not None
    assert transport.calls == 0


# -- (c) V2b facade + stateless gateway: no durable store ------------------------


def test_v2b_facade_signature_is_one_genuine_routed_task_only():
    facade_fields = [
        field.name for field in dataclasses.fields(RouteAwareOpenClawFacade)
    ]
    assert facade_fields == [
        "transport",
        "profile_evidence",
        "profile_verifier",
        "artifacts",
        "schemas",
        "evidence",
        "validator",
        "clock",
    ]
    parameters = list(
        inspect.signature(RouteAwareOpenClawFacade.run).parameters
    )
    assert parameters == ["self", "routed"]
    # The public run signature carries no durable-intent parameter:
    # nothing at the API boundary requires, consumes, or even accepts
    # one — a caller holding a genuine routed task can call run
    # directly. Closing that invocation-integration gap (a dispatcher
    # consuming a fresh projection plus a committed intent before any
    # run) is future, separately reviewed work.
    assert not any(
        fragment in name
        for name in parameters
        for fragment in ("intent", "receipt", "store", "checkpoint")
    )
    hints = typing.get_type_hints(RouteAwareOpenClawFacade.run)
    assert hints["routed"] is RoutedAgentTask
    assert hints["return"] is GatewayOutcome
    public_methods = [
        name
        for name in vars(RouteAwareOpenClawFacade)
        if not name.startswith("_")
        and callable(getattr(RouteAwareOpenClawFacade, name, None))
    ]
    # run is the one public method, and it demands no durable child
    # intent — absence of the parameter is a characterized gap, not a
    # protection.
    assert public_methods == ["run"]


def test_v2b_holds_no_durable_intent_or_reconciliation_store():
    import trader.agents.backends.openclaw_route as module

    imports = _direct_imports("trader.agents.backends.openclaw_route")
    for forbidden_root in (
        "trader.persistence",
        "trader.jobs",
        "trader.application",
    ):
        assert not any(
            name == forbidden_root or name.startswith(forbidden_root + ".")
            for name in imports
        ), forbidden_root
    offenders = sorted(
        name
        for name in _public_names(module)
        if any(
            fragment in name.lower()
            for fragment in (
                "intent",
                "reconcil",
                "resend",
                "retry",
                "store",
                "repository",
                "checkpoint",
                "journal",
            )
        )
    )
    assert offenders == []


def test_agent_gateway_is_a_stateless_in_memory_acceptance_kernel():
    import trader.agents.gateway as module

    gateway_fields = [
        field.name for field in dataclasses.fields(AgentGateway)
    ]
    assert gateway_fields == [
        "backend",
        "artifacts",
        "schemas",
        "evidence",
        "validator",
        "clock",
    ]
    parameters = list(inspect.signature(AgentGateway.run).parameters)
    assert parameters == ["self", "task"]
    hints = typing.get_type_hints(AgentGateway.run)
    assert hints["task"] is AgentTask
    assert hints["return"] is GatewayOutcome
    public_methods = [
        name
        for name in vars(AgentGateway)
        if not name.startswith("_")
        and callable(getattr(AgentGateway, name, None))
    ]
    # run is the one public method: deterministic acceptance is the
    # only operation, and the kernel is stateless — every run executes
    # the full closed sequence independently.
    assert public_methods == ["run"]
    imports = _direct_imports("trader.agents.gateway")
    for forbidden_root in (
        "trader.persistence",
        "trader.jobs",
        "trader.application",
    ):
        assert not any(
            name == forbidden_root or name.startswith(forbidden_root + ".")
            for name in imports
        ), forbidden_root
    offenders = sorted(
        name
        for name in _public_names(module)
        if any(
            fragment in name.lower()
            for fragment in (
                "intent",
                "reconcil",
                "idempot",
                "unknown",
                "resend",
                "retry",
                "dedup",
                "store",
                "repository",
                "checkpoint",
                "journal",
            )
        )
    )
    assert offenders == []
    # The V2b facade + gateway composition is fully in-memory: neither
    # module can even name a durable seam, so the composition has no
    # durable exactly-once or unknown-outcome semantics.
    facade_imports = _direct_imports(
        "trader.agents.backends.openclaw_route"
    )
    for name in (*imports, *facade_imports):
        assert not (
            name.startswith("trader.persistence")
            or name.startswith("trader.jobs")
            or name.startswith("trader.application")
        ), name


# -- (d) C2a/C2b are downstream, never dispatch inputs ---------------------------


def test_c2a_receipt_is_downstream_gateway_acceptance_evidence():
    receipt_fields = [
        field.name for field in dataclasses.fields(AgentAcceptanceReceipt)
    ]
    assert receipt_fields == [
        "receipt_schema_version",
        "receipt_id",
        "idempotency_key",
        "semantic_fingerprint",
        "task",
        "result",
        "output_schema",
        "outputs",
        "checked_at",
        "recorded_at",
    ]
    hints = typing.get_type_hints(AgentAcceptanceReceipt)
    assert hints["task"] is AgentTask
    assert hints["result"] is AgentResult
    # A receipt is the snapshot of an ALREADY accepted completed
    # result: no routed handoff, transport, child, lease, or intent
    # field exists to serve as a dispatch input.
    assert [
        name
        for name in receipt_fields
        if any(
            fragment in name
            for fragment in (
                "routed",
                "route",
                "transport",
                "backend",
                "child",
                "lease",
                "claim",
                "intent",
                "attempt",
                "dispatch",
                "token",
            )
        )
    ] == []
    imports = _direct_imports("trader.persistence.agent_receipt")
    assert not any(name.startswith("trader.agents.backends") for name in imports)


def test_c2b_publication_is_downstream_of_a_committed_receipt():
    request_fields = [
        field.name for field in dataclasses.fields(AgentPublicationRequestV1)
    ]
    assert request_fields == [
        "idempotency_key",
        "receipt_id",
        "selected_output_ref",
        "sources",
        "target_path",
    ]
    assert [
        name
        for name in request_fields
        if any(
            fragment in name
            for fragment in (
                "gateway",
                "outcome",
                "bundle",
                "result",
                "task",
                "model",
                "routed",
                "route",
                "transport",
                "backend",
                "child",
                "lease",
                "claim",
                "intent",
                "attempt",
                "dispatch",
            )
        )
    ] == []
    # The publication codec cannot even name an agent surface: its one
    # upstream value is the committed C2a receipt.
    imports = _direct_imports("trader.persistence.agent_publication")
    assert not any(
        name == "trader.agents" or name.startswith("trader.agents.")
        for name in imports
    )


# -- (e) stale START / route snapshot grant no authority -------------------------


def test_existing_c5c_stale_start_guards_are_referenced():
    assert _C5C_SUITE.is_file()
    tree = ast.parse(_C5C_SUITE.read_text(encoding="utf-8"))
    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for name in _C5C_STALE_START_TESTS:
        assert name in defined, name


def test_stale_or_cross_route_fingerprint_grants_nothing():
    judge_a = derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY)
    judge_b = derive_agent_route_snapshot(JUDGE_B_ROUTE_POLICY)
    # An unknown fingerprint under the correct role spelling.
    with pytest.raises(
        SidecarChildRoutedTaskProjectionRejection, match=_ROUTE_MISMATCH_TEXT
    ):
        _resolve_judge_route("daily_review.judge_a", "0" * 64)
    # The other judge's current fingerprint under this role: even a
    # current route snapshot alone is not authority.
    with pytest.raises(
        SidecarChildRoutedTaskProjectionRejection, match=_ROUTE_MISMATCH_TEXT
    ):
        _resolve_judge_route("daily_review.judge_a", judge_b.route_fingerprint)
    # The one exact current match still resolves: fail-closed, not
    # fail-everything.
    selection, snapshot = _resolve_judge_route(
        "daily_review.judge_a", judge_a.route_fingerprint
    )
    assert snapshot == judge_a
    assert selection.identity.role.value == "daily_review.judge_a"


def test_route_snapshot_and_projection_carry_no_lease_fence():
    snapshot_fields = [
        field.name for field in dataclasses.fields(AgentRouteSnapshot)
    ]
    assert [
        name
        for name in snapshot_fields
        if any(
            fragment in name
            for fragment in (
                "child",
                "job",
                "lease",
                "claim",
                "attempt",
                "token",
                "intent",
            )
        )
    ] == []
    lease_fence = {
        "attempt_count",
        "lease_owner",
        "claim_token",
        "lease_until",
        "started_at",
    }
    assert lease_fence <= {
        field.name for field in dataclasses.fields(DomainJob)
    }
    projection_fields = {
        field.name
        for field in dataclasses.fields(
            SidecarStartedChildRoutedAgentTaskProjection
        )
    }
    assert not (lease_fence & projection_fields)
    # A current snapshot and the minted inert handoff expose no
    # callable dispatch surface at all.
    snapshot = derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY)
    assert _callable_public_attributes(snapshot) == []
    assert _callable_public_attributes(_inert_routed_task()) == []
