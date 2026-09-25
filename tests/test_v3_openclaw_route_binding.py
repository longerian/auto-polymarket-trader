"""Focused V3-04V2b route-aware OpenClaw backend/profile binding tests.

Adversarial coverage for the Codex-approved contract in
``docs/architecture/v3-04v2b-route-aware-openclaw-backend-binding-plan.md``,
following its acceptance matrix (section 12):

1. exact valid Judge A and Judge B routed tasks bind only to their
   exact dedicated profile; the fake transport observes the exact
   profile, route fingerprint, profile-evidence fingerprint, and
   exact task exactly once;
2. bare ``AgentTask``, lookalikes, subclasses at every public level,
   missing/replayed factory capability, unknown and stale route, and
   corrupt snapshot/fingerprint reject with fixed secret-safe text
   before any profile-source, verifier, or transport call;
3. every route/snapshot/task/fingerprint field tampered one at a time
   re-proves and fails with zero transport calls;
4. profile evidence covering absent, duplicate/conflicting, subclass/
   wrong type, future, boundary-stale and stale, wrong profile,
   primary, fallback identity, fallback order, tool, validity window,
   and source proof; source/verifier exceptions, false, and non-boolean
   verdicts all fail closed with zero transport calls;
5. the public facade invocation signature accepts only
   ``RoutedAgentTask`` with no override kwargs or ``**kwargs``; the
   outbound request type has no explicit model/provider/fallback
   runtime override field and the profile is proven equal to the
   snapshot;
6. the hermetic #238 fixture proves the historical explicit
   ``model=kimi/k3`` call shape is structurally unrepresentable and
   cannot change the outbound request; task-envelope model facts stay
   metadata only;
7. execution evidence missing the route proof, carrying an extra or
   ambiguous proof, or changing every snapshot/profile/proof field
   fails under the existing gateway evidence reason; valid evidence
   calls the existing base verifier exactly once with the unchanged
   complete bytes;
8. hash/auth binding: the execution ``ArtifactRef.sha256`` covers the
   complete route/profile proof, a changed proof changes the hash and
   the C2a receipt semantic fingerprint, and a gateway-accepted
   outcome is recorded by the unchanged C2a repository and bound by
   unchanged C2b publication values;
9. existing backend failure, timeout, cancel, arbitrary exception,
   invalid bytes, wrong echo, and clock cases keep their exact typed
   result and ``AgentGateway`` semantics with no artifact/evidence/
   validator call on non-completed results;
10. valid A-primary, A-native-fallback, and B-primary results pass
    the route verifier and the existing gateway; invalid
    effective/fallback evidence stays rejected by existing authority;
11. cross-judge independence stays effective-model based;
12. concurrent and repeated A/B calls on one facade keep independent
    request, binding, profile proof, and verifier state;
13. AST/import/API fences: the new module has no persistence/jobs/
    application/V2/config/prompt/runtime/scheduler/strategy/risk/
    approval/execution/CLI/Web import and no file/database/network/
    subprocess/env IO, and never constructs the fixed
    ``polymarket-specialist`` backend;
14. existing V3-03/V3-04 contracts stay unchanged (covered by the
    unchanged sibling suites run beside this one).

Codex review R1 amendments covered here: the outbound request is
capability-gated (no caller can supply, rebuild, or replace any
profile, route, or profile-proof value) and carries the complete
route snapshot plus accepted profile evidence so a one-method
transport derives the proof solely from the request (the fake holds
no constructor-supplied snapshot/evidence); the facade declares the
distinct ``OpenClawRouteBoundTransport`` port while the reviewed
V3-03C1 ``OpenClawTransport`` port stays untouched; and
profile-evidence freshness is re-proven against the backend dispatch
clock read immediately before request construction, with equality at
``valid_until`` rejecting and zero transport calls.

Everything is hermetic: no ``data/`` access, no live database, no
real profile, provider, credential, OpenClaw runtime, network, or
production artifact. Fakes and injected ports only.
"""

import ast
import dataclasses
import inspect
import json
import threading
from datetime import UTC, datetime, timedelta, tzinfo
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import PROJECT_ROOT

from trader.agents import (
    OPENCLAW_RESPONSE_SCHEMA,
    AgentRole,
    AgentRouteIdentity,
    ArtifactRef,
    FallbackLayer,
    GatewayReason,
    ModelIdentity,
    OpenClawBackend,
    OpenClawRouteBoundTransportRequest,
    OpenClawRuntimeProfileEvidence,
    OpenClawRuntimeProfileEvidenceSource,
    OpenClawRuntimeProfileEvidenceVerifier,
    OpenClawTransportError,
    OpenClawTransportErrorCode,
    ResultStatus,
    RouteAwareOpenClawFacade,
    RoutedAgentTask,
    SchemaIdentity,
    ToolCapability,
    ToolPolicy,
    derive_openclaw_session_key,
    render_openclaw_envelope,
    route_agent_task,
)
from trader.agents import routing as routing_module
from trader.agents.backends import openclaw_route as route_module

# ---------------------------------------------------------------------------
# Hermetic scene constants
# ---------------------------------------------------------------------------

CREATED = datetime(2026, 9, 25, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 25, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 25, 10, 0, tzinfo=UTC)
OBSERVED_AT = datetime(2026, 9, 25, 7, 0, tzinfo=UTC)
VALID_UNTIL = datetime(2026, 9, 25, 12, 0, tzinfo=UTC)
# One shared trusted clock sequence: the facade's single binding-time
# read, the gateway's dispatch read, the bound backend's two reads,
# the gateway's return read, and the gateway's post-port reads.
BINDING_TIME = datetime(2026, 9, 25, 8, 5, tzinfo=UTC)
DISPATCH = datetime(2026, 9, 25, 8, 6, tzinfo=UTC)
ATTEMPT_START = datetime(2026, 9, 25, 8, 7, tzinfo=UTC)
ATTEMPT_FINISH = datetime(2026, 9, 25, 8, 8, tzinfo=UTC)
RETURNED = datetime(2026, 9, 25, 8, 9, tzinfo=UTC)
T3 = datetime(2026, 9, 25, 8, 10, tzinfo=UTC)
T4 = datetime(2026, 9, 25, 8, 11, tzinfo=UTC)
T5 = datetime(2026, 9, 25, 8, 12, tzinfo=UTC)
T6 = datetime(2026, 9, 25, 8, 13, tzinfo=UTC)
T7 = datetime(2026, 9, 25, 8, 14, tzinfo=UTC)
T8 = datetime(2026, 9, 25, 8, 15, tzinfo=UTC)
DEFAULT_READS = (
    BINDING_TIME,
    DISPATCH,
    ATTEMPT_START,
    ATTEMPT_FINISH,
    RETURNED,
    T3,
    T4,
    T5,
    T6,
    T7,
    T8,
)
MICROSECOND = timedelta(microseconds=1)
_UNSET = object()

JUDGE_A_POLICY = routing_module.JUDGE_A_ROUTE_POLICY
JUDGE_B_POLICY = routing_module.JUDGE_B_ROUTE_POLICY
JUDGE_A_SELECTION = routing_module.AgentRouteSelection(
    identity=JUDGE_A_POLICY.identity
)
JUDGE_B_SELECTION = routing_module.AgentRouteSelection(
    identity=JUDGE_B_POLICY.identity
)
SCHEMA_BYTES = routing_module.DUAL_JUDGE_OUTPUT_SCHEMA_BYTES.encode(
    "utf-8"
)

K3 = ModelIdentity(provider="kimi", model="k3")
GLM = ModelIdentity(provider="zai", model="glm-5.2")
OTHER_MODEL = ModelIdentity(provider="other", model="unknown-model")
SHA_A = "a" * 64
SHA_B = "b" * 64
CODE_REVISION = "d" * 40
INPUT_REF = ArtifactRef(ref="run-90-blind-packet", sha256=SHA_B)
SOURCE_PROOF = ArtifactRef(
    ref="profiles/openclaw-profiles.json", sha256=SHA_A
)
SOURCE_PROOF_2 = ArtifactRef(
    ref="profiles/openclaw-profiles-v2.json", sha256=SHA_B
)

FIXTURE_PATH = (
    PROJECT_ROOT / "tests" / "fixtures" / "issue238_route_override.json"
)


class _SentinelDateTime(datetime):
    pass


class _FixedOffsetTz(tzinfo):
    def utcoffset(self, dt):
        return timedelta(hours=8)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "SENTINEL+08"


class _SubModelIdentity(ModelIdentity):
    pass


class _SubTuple(tuple):
    pass


class _SubEvidence(OpenClawRuntimeProfileEvidence):
    pass


def _as_subclass_evidence(evidence):
    return _SubEvidence(
        profile_id=evidence.profile_id,
        primary_model=evidence.primary_model,
        native_fallbacks=evidence.native_fallbacks,
        tool_policy=evidence.tool_policy,
        observed_at=evidence.observed_at,
        valid_until=evidence.valid_until,
        source_proof=evidence.source_proof,
        evidence_fingerprint=evidence.evidence_fingerprint,
    )


def _inputs(**overrides):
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
    return routing_module.AgentTaskBusinessInputs(**params)


def _routed_a(**overrides):
    return route_agent_task(JUDGE_A_SELECTION, _inputs(**overrides))


def _routed_b():
    return route_agent_task(
        JUDGE_B_SELECTION,
        _inputs(task_id="task-judge-b-90", invocation_id="inv-7f3b"),
    )


# ---------------------------------------------------------------------------
# Test-side canonical oracles: independent reimplementations of the
# documented canonical evidence fingerprint and route-binding proof.
# ---------------------------------------------------------------------------


def _canonical(payload) -> str:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _model_payload(model: ModelIdentity) -> dict:
    return {"provider": model.provider, "model": model.model}


def _ref_payload(ref: ArtifactRef) -> dict:
    return {"ref": ref.ref, "sha256": ref.sha256}


def _oracle_evidence_fingerprint(evidence) -> str:
    payload = {
        "$schema": route_module.OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA,
        "profile_id": evidence.profile_id,
        "primary_model": _model_payload(evidence.primary_model),
        "native_fallbacks": [
            _model_payload(model) for model in evidence.native_fallbacks
        ],
        "tool_capabilities": [
            capability.value
            for capability in evidence.tool_policy.capabilities
        ],
        "observed_at": evidence.observed_at.isoformat(),
        "valid_until": evidence.valid_until.isoformat(),
        "source_proof": _ref_payload(evidence.source_proof),
    }
    return sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _evidence_for(snapshot, **overrides):
    """Build valid evidence for a snapshot through the test oracle."""

    fields = dict(
        profile_id=snapshot.agent_profile_id,
        primary_model=snapshot.model_request.primary,
        native_fallbacks=snapshot.model_request.fallbacks,
        tool_policy=snapshot.tool_policy,
        observed_at=OBSERVED_AT,
        valid_until=VALID_UNTIL,
        source_proof=SOURCE_PROOF,
        evidence_fingerprint="0" * 64,
    )
    fields.update(overrides)
    if "evidence_fingerprint" not in overrides:
        try:
            fields["evidence_fingerprint"] = _oracle_evidence_fingerprint(
                SimpleNamespace(**fields)
            )
        except Exception:
            # Bad-type fields reject on their own type check before
            # the digest is ever consulted.
            fields["evidence_fingerprint"] = "0" * 64
    return OpenClawRuntimeProfileEvidence(**fields)


def _snapshot_proof(snapshot) -> dict:
    return {
        "route_contract_version": snapshot.contract_version,
        "role": snapshot.identity.role.value,
        "route_key": snapshot.identity.route_key,
        "route_version": snapshot.identity.route_version,
        "task_type": snapshot.task_type,
        "backend": snapshot.backend.value,
        "agent_profile_id": snapshot.agent_profile_id,
        "primary_model": _model_payload(snapshot.model_request.primary),
        "fallback_models": [
            _model_payload(model)
            for model in snapshot.model_request.fallbacks
        ],
        "tool_capabilities": [
            capability.value
            for capability in snapshot.tool_policy.capabilities
        ],
        "output_schema": {
            "name": snapshot.output_schema.name,
            "version": snapshot.output_schema.version,
            "sha256": snapshot.output_schema.sha256,
        },
        "prompt": _ref_payload(snapshot.prompt_policy.prompt),
        "policy": _ref_payload(snapshot.prompt_policy.policy),
        "route_fingerprint": snapshot.route_fingerprint,
    }


def _evidence_proof(evidence) -> dict:
    return {
        "profile_id": evidence.profile_id,
        "primary_model": _model_payload(evidence.primary_model),
        "native_fallbacks": [
            _model_payload(model) for model in evidence.native_fallbacks
        ],
        "tool_capabilities": [
            capability.value
            for capability in evidence.tool_policy.capabilities
        ],
        "observed_at": evidence.observed_at.isoformat(),
        "valid_until": evidence.valid_until.isoformat(),
        "source_proof": _ref_payload(evidence.source_proof),
        "evidence_fingerprint": evidence.evidence_fingerprint,
    }


def _proof(snapshot, evidence) -> dict:
    return {
        "$schema": route_module.OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA,
        "route_snapshot": _snapshot_proof(snapshot),
        "route_fingerprint": snapshot.route_fingerprint,
        "profile_evidence": _evidence_proof(evidence),
        "approved_profile_id": snapshot.agent_profile_id,
    }


# ---------------------------------------------------------------------------
# Hermetic fakes
# ---------------------------------------------------------------------------


class ScriptedClock:
    """Test-only deterministic clock serving a scripted read sequence."""

    def __init__(self, *reads: datetime, raise_at: int | None = None):
        self._reads = list(reads)
        self._raise_at = raise_at
        self.reads = 0

    def now(self) -> datetime:
        index = self.reads
        self.reads += 1
        if self._raise_at is not None and index == self._raise_at:
            raise RuntimeError("clock port failure")
        if index < len(self._reads):
            return self._reads[index]
        return self._reads[-1]


class ConstantClock:
    """Thread-safe clock returning one fixed UTC time on every read."""

    def __init__(self, fixed: datetime):
        self._fixed = fixed

    def now(self) -> datetime:
        return self._fixed


class FakeProfileSource:
    """Test-only profile-evidence source with per-profile rows."""

    def __init__(self, rows_by_profile: dict):
        self._rows_by_profile = dict(rows_by_profile)
        self.calls: list[str] = []

    def read(self, profile_id: str):
        self.calls.append(profile_id)
        rows = self._rows_by_profile.get(profile_id, ())
        if isinstance(rows, BaseException):
            raise rows
        return rows


class FakeProfileVerifier:
    """Test-only profile-evidence verifier with a fixed verdict."""

    def __init__(self, verdict=True):
        self.verdict = verdict
        self.calls: list = []

    def verify(self, evidence):
        self.calls.append(evidence)
        if isinstance(self.verdict, BaseException):
            raise self.verdict
        return self.verdict


class RecordingEvidenceVerifier:
    """Test-only trusted base execution-evidence verifier."""

    def __init__(self, verdict=True):
        self.verdict = verdict
        self.calls: list[tuple] = []

    def verify(self, task, result, execution, fallback):
        self.calls.append((task, result, execution, fallback))
        return self.verdict


class RecordingValidator:
    """Test-only trusted output validator."""

    def __init__(self, verdict=True):
        self.verdict = verdict
        self.calls: list[tuple] = []

    def validate(self, task, schema, outputs):
        self.calls.append((task, schema, outputs))
        return self.verdict


class FakeSchemaSource:
    """Test-only schema registry binding exact (name, version) pairs."""

    def __init__(self, registry: dict):
        self._registry = dict(registry)

    def read(self, schema: SchemaIdentity) -> bytes:
        return self._registry[(schema.name, schema.version)]


class MappingArtifactSource:
    """Test-only trusted source resolving refs to staged bytes."""

    def __init__(self, staged: dict):
        self._staged = staged
        self.read_log: list[str] = []

    def read(self, ref) -> bytes:
        self.read_log.append(ref.ref)
        return self._staged[ref.ref]


class RouteStagingTransport:
    """Test-only route-bound transport recording and staging evidence.

    Serves one strict completed receipt per request, staging the
    execution evidence (with the canonical route-binding proof), the
    optional native-fallback proof, and the judge output into an
    in-memory mapping the trusted artifact source resolves. The fake
    holds no snapshot/evidence of its own: like a real one-method
    transport, it derives the complete route-binding proof solely
    from the received request's carried snapshot and accepted profile
    evidence (the injected ``proof``/``proof_by_fingerprint`` options
    serve deliberately tampered proofs for adversarial cases only).
    """

    def __init__(
        self,
        *,
        fallback: bool = False,
        validation_state: str = "unvalidated",
        proof=None,
        omit_proof: bool = False,
        duplicate_proof_key: bool = False,
        effective=None,
        session_override: str | None = None,
        respond=None,
        proof_by_fingerprint: dict | None = None,
        claim_times: tuple[datetime, datetime] | None = None,
    ):
        self.fallback = fallback
        self.validation_state = validation_state
        self.proof = proof
        self.omit_proof = omit_proof
        self.duplicate_proof_key = duplicate_proof_key
        self.effective = effective
        self.session_override = session_override
        self.respond = respond
        self.proof_by_fingerprint = proof_by_fingerprint
        self.claim_started, self.claim_finished = (
            claim_times or (ATTEMPT_START, ATTEMPT_FINISH)
        )
        self.calls: list[OpenClawRouteBoundTransportRequest] = []
        self.staged: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def _stage(self, ref_id: str, content: bytes) -> ArtifactRef:
        with self._lock:
            self.staged[ref_id] = content
        return ArtifactRef(ref_id, sha256(content).hexdigest())

    def _proof_for(self, request) -> dict:
        if self.proof_by_fingerprint is not None:
            return self.proof_by_fingerprint[request.route_fingerprint]
        if self.proof is not None:
            return self.proof
        return _proof(request.snapshot, request.profile_evidence)

    def _execution_bytes(
        self, request, output_ref: ArtifactRef, effective: ModelIdentity
    ) -> bytes:
        task = request.task
        proof = self._proof_for(request)
        base = {
            "invocation_id": task.expected_provenance.invocation_id,
            "requested": [
                task.model_request.primary.provider,
                task.model_request.primary.model,
            ],
            "effective": [effective.provider, effective.model],
            "started_at": self.claim_started.isoformat(),
            "finished_at": self.claim_finished.isoformat(),
            "output_bindings": [[output_ref.ref, output_ref.sha256]],
        }
        if self.duplicate_proof_key:
            proof_text = json.dumps(proof, sort_keys=True)
            base_text = json.dumps(base, sort_keys=True)
            spliced = (
                base_text[:-1]
                + ',"route_binding":' + proof_text
                + ',"route_binding":' + proof_text
                + "}"
            )
            return spliced.encode("utf-8")
        if not self.omit_proof:
            base[route_module.OPENCLAW_ROUTE_BINDING_PROOF_KEY] = proof
        return json.dumps(base, sort_keys=True).encode("utf-8")

    def run(self, request) -> bytes:
        with self._lock:
            self.calls.append(request)
        if isinstance(self.respond, BaseException):
            raise self.respond
        if self.respond is not None:
            return self.respond
        task = request.task
        suffix = task.expected_provenance.invocation_id
        output_content = json.dumps(
            {
                "case_id": task.identity.subject_id,
                "judge_id": task.identity.task_id,
                "label": "CLEAR",
                "confidence": 0.9,
                "material_evidence_ids": [INPUT_REF.ref],
                "rationale": "hermetic fixture output",
            },
            sort_keys=True,
        ).encode("utf-8")
        output_ref = self._stage(
            f"run-90-output-{suffix}", output_content
        )
        if self.effective is not None:
            effective = self.effective
        elif self.fallback:
            effective = task.model_request.fallbacks[0]
        else:
            effective = task.model_request.primary
        execution_ref = self._stage(
            f"run-90-execution-{suffix}",
            self._execution_bytes(request, output_ref, effective),
        )
        proof_ref = None
        fallback_object = {"layer": "none", "reason": None, "proof": None}
        if self.fallback:
            proof_content = json.dumps(
                {"layer": "native_provider", "reason": "timeout"},
                sort_keys=True,
            ).encode("utf-8")
            proof_ref = self._stage(
                f"run-90-proof-{suffix}", proof_content
            )
            fallback_object = {
                "layer": "native_provider",
                "reason": "timeout",
                "proof": [proof_ref.ref, proof_ref.sha256],
            }
        errors: list[str] = []
        if self.validation_state == "invalid":
            errors = ["invalid_output"]
        document = {
            "schema": [OPENCLAW_RESPONSE_SCHEMA, 1],
            "task_id": task.identity.task_id,
            "invocation_id": task.expected_provenance.invocation_id,
            "session_key": (
                self.session_override
                if self.session_override is not None
                else request.session_key
            ),
            "status": "completed",
            "started_at": self.claim_started.isoformat(),
            "finished_at": self.claim_finished.isoformat(),
            "requested": [
                task.model_request.primary.provider,
                task.model_request.primary.model,
            ],
            "effective": [effective.provider, effective.model],
            "fallback": fallback_object,
            "execution_evidence": [
                execution_ref.ref,
                execution_ref.sha256,
            ],
            "staging_outputs": [[output_ref.ref, output_ref.sha256]],
            "usage": {"input_tokens": 120, "output_tokens": 80},
            "validation_state": self.validation_state,
            "errors": errors,
        }
        return json.dumps(document).encode("utf-8")


def _harness(tmp_path: Path, **overrides) -> SimpleNamespace:
    """Build one hermetic facade scene over injected fakes."""
    routed = overrides.pop("routed", None) or _routed_a()
    snapshot = routed.snapshot
    evidence = overrides.pop("evidence", None) or _evidence_for(snapshot)
    transport = overrides.pop("transport", None) or RouteStagingTransport()
    rows = overrides.pop("rows", _UNSET)
    if rows is _UNSET:
        rows = (evidence,)
    source = overrides.pop("source", None) or FakeProfileSource(
        {snapshot.agent_profile_id: rows}
    )
    verifier = overrides.pop("verifier", None) or FakeProfileVerifier()
    base = overrides.pop("base", None) or RecordingEvidenceVerifier()
    validator = overrides.pop("validator", None) or RecordingValidator()
    clock = overrides.pop("clock", None) or ScriptedClock(*DEFAULT_READS)
    artifacts = overrides.pop(
        "artifacts", None
    ) or MappingArtifactSource(transport.staged)
    facade = RouteAwareOpenClawFacade(
        transport=transport,
        profile_evidence=source,
        profile_verifier=verifier,
        artifacts=artifacts,
        schemas=FakeSchemaSource(
            {
                (snapshot.output_schema.name, snapshot.output_schema.version): (
                    SCHEMA_BYTES
                )
            }
        ),
        evidence=base,
        validator=validator,
        clock=clock,
    )
    return SimpleNamespace(
        facade=facade,
        routed=routed,
        snapshot=snapshot,
        evidence=evidence,
        transport=transport,
        source=source,
        verifier=verifier,
        base=base,
        validator=validator,
        clock=clock,
        artifacts=artifacts,
    )


# ---------------------------------------------------------------------------
# 1. The strict runtime profile-evidence value
# ---------------------------------------------------------------------------


def test_evidence_constructs_frozen_slotted_and_hashable() -> None:
    routed = _routed_a()
    evidence = _evidence_for(routed.snapshot)
    assert evidence.profile_id == "polymarket-judge-a"
    assert evidence.primary_model == K3
    assert evidence.native_fallbacks == (GLM,)
    assert evidence.tool_policy == ToolPolicy(
        (ToolCapability.READ_INPUT,)
    )
    assert evidence.observed_at == OBSERVED_AT
    assert evidence.valid_until == VALID_UNTIL
    assert evidence.source_proof == SOURCE_PROOF
    assert hash(evidence) == hash(_evidence_for(routed.snapshot))
    with pytest.raises((AttributeError, TypeError)):
        evidence.profile_id = "other"  # type: ignore[misc]


def test_evidence_fingerprint_matches_the_documented_oracle() -> None:
    routed = _routed_a()
    evidence = _evidence_for(routed.snapshot)
    assert evidence.evidence_fingerprint == (
        _oracle_evidence_fingerprint(evidence)
    )
    other = _evidence_for(_routed_b().snapshot)
    assert other.evidence_fingerprint != evidence.evidence_fingerprint


def test_evidence_fingerprint_covers_every_field_in_order() -> None:
    routed = _routed_a()
    base = _evidence_for(routed.snapshot)
    changed = [
        _evidence_for(routed.snapshot, profile_id="polymarket-judge-b"),
        _evidence_for(routed.snapshot, primary_model=GLM),
        _evidence_for(routed.snapshot, native_fallbacks=()),
        _evidence_for(
            routed.snapshot, native_fallbacks=(GLM, OTHER_MODEL)
        ),
        _evidence_for(
            routed.snapshot,
            tool_policy=ToolPolicy(
                (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
            ),
        ),
        _evidence_for(
            routed.snapshot, observed_at=OBSERVED_AT + MICROSECOND
        ),
        _evidence_for(
            routed.snapshot, valid_until=VALID_UNTIL + MICROSECOND
        ),
        _evidence_for(routed.snapshot, source_proof=SOURCE_PROOF_2),
    ]
    fingerprints = {item.evidence_fingerprint for item in changed}
    assert base.evidence_fingerprint not in fingerprints
    assert len(fingerprints) == len(changed)
    # Ordered tuples are preserved exactly: reordered fallback chains
    # are different evidence.
    reordered = _evidence_for(
        routed.snapshot, native_fallbacks=(OTHER_MODEL, GLM)
    )
    ordered = _evidence_for(
        routed.snapshot, native_fallbacks=(GLM, OTHER_MODEL)
    )
    assert reordered.evidence_fingerprint != ordered.evidence_fingerprint


def test_evidence_rejects_non_exact_fields_and_shapes() -> None:
    snapshot = _routed_a().snapshot
    with pytest.raises(ValueError, match="profile_id must be"):
        _evidence_for(snapshot, profile_id=object())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="primary_model must be"):
        _evidence_for(snapshot, primary_model=object())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="native_fallbacks must be a"):
        _evidence_for(snapshot, native_fallbacks=[GLM])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="native_fallbacks items must"):
        _evidence_for(
            snapshot,
            native_fallbacks=(_SubModelIdentity("zai", "glm-5.2"),),  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="native_fallbacks must not"):
        _evidence_for(snapshot, native_fallbacks=(GLM, GLM))
    with pytest.raises(ValueError, match="native_fallbacks must be a"):
        _evidence_for(snapshot, native_fallbacks=_SubTuple((GLM,)))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="tool_policy must be"):
        _evidence_for(snapshot, tool_policy=object())  # type: ignore[arg-type]
    sentinel_time = _SentinelDateTime(2026, 9, 25, 7, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="observed_at must be"):
        _evidence_for(snapshot, observed_at=sentinel_time)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="observed_at must be"):
        _evidence_for(
            snapshot, observed_at=datetime(2026, 9, 25, 7, 0)  # type: ignore[arg-type]
        )
    offset_time = datetime(2026, 9, 25, 7, 0, tzinfo=_FixedOffsetTz())
    with pytest.raises(ValueError, match="valid_until must be"):
        _evidence_for(snapshot, valid_until=offset_time)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="source_proof must be"):
        _evidence_for(snapshot, source_proof=object())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="observed_at must precede"):
        _evidence_for(
            snapshot, observed_at=VALID_UNTIL, valid_until=VALID_UNTIL
        )
    # A corrupt digest is unrepresentable: construction re-proves it.
    with pytest.raises(
        ValueError, match="evidence_fingerprint must match"
    ):
        _evidence_for(snapshot, evidence_fingerprint="0" * 64)
    with pytest.raises(ValueError, match="evidence_fingerprint must be"):
        _evidence_for(snapshot, evidence_fingerprint="Z" * 64)


def test_source_and_verifier_protocols_are_structural() -> None:
    assert isinstance(
        FakeProfileSource({}), OpenClawRuntimeProfileEvidenceSource
    )
    assert isinstance(
        FakeProfileVerifier(), OpenClawRuntimeProfileEvidenceVerifier
    )


# ---------------------------------------------------------------------------
# 2. Genuine routed-task binding (matrix 1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("routed_factory", (_routed_a, _routed_b))
def test_valid_routed_tasks_bind_only_their_dedicated_profile(
    tmp_path: Path, routed_factory
) -> None:
    routed = routed_factory()
    scene = _harness(tmp_path, routed=routed)

    outcome = scene.facade.run(routed)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert outcome.bundle is not None
    assert len(scene.transport.calls) == 1
    request = scene.transport.calls[0]
    assert type(request) is OpenClawRouteBoundTransportRequest
    assert request.agent_profile_id == routed.snapshot.agent_profile_id
    assert request.route_fingerprint == routed.snapshot.route_fingerprint
    assert (
        request.profile_evidence_fingerprint
        == scene.evidence.evidence_fingerprint
    )
    assert request.profile_evidence_source_proof == (
        scene.evidence.source_proof
    )
    assert request.task is routed.task
    assert request.envelope == render_openclaw_envelope(routed.task)
    assert request.session_key == derive_openclaw_session_key(routed.task)
    assert request.transport_contract_version == 1
    # The profile source was called exactly once with the approved id.
    assert scene.source.calls == [routed.snapshot.agent_profile_id]
    assert len(scene.verifier.calls) == 1
    assert scene.verifier.calls[0] is scene.evidence
    # The dedicated judge profiles, never the shared specialist.
    assert request.agent_profile_id in (
        "polymarket-judge-a",
        "polymarket-judge-b",
    )


def test_judge_a_and_judge_b_never_share_a_profile(tmp_path: Path) -> None:
    routed_a = _routed_a()
    routed_b = _routed_b()
    outcome_a = _harness(tmp_path, routed=routed_a).facade.run(routed_a)
    outcome_b = _harness(tmp_path, routed=routed_b).facade.run(routed_b)
    assert outcome_a.reason is GatewayReason.ACCEPTED
    assert outcome_b.reason is GatewayReason.ACCEPTED


# ---------------------------------------------------------------------------
# 3. Genuine-handoff revalidation before any port call (matrix 2)
# ---------------------------------------------------------------------------


def test_non_routed_invocation_inputs_reject_before_any_call(
    tmp_path: Path,
) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed
    bare_values = (
        routed.task,
        routed.snapshot,
        None,
        object(),
        "task-judge-a-90",
    )
    for value in bare_values:
        with pytest.raises(ValueError):
            scene.facade.run(value)  # type: ignore[arg-type]
    assert scene.transport.calls == []
    assert scene.source.calls == []
    assert scene.verifier.calls == []


def test_routed_task_subclass_rejects(tmp_path: Path) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed

    class _SubRouted(RoutedAgentTask):
        pass

    subtyped = _SubRouted(
        snapshot=routed.snapshot,
        task=routed.task,
        _capability=routed._capability,
    )
    with pytest.raises(ValueError, match="routed must be a RoutedAgentTask"):
        scene.facade.run(subtyped)
    assert scene.transport.calls == []
    assert scene.source.calls == []


def test_missing_replayed_and_forged_capability_reject(
    tmp_path: Path,
) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed
    other = _routed_a(invocation_id="inv-replay")

    stripped = dataclasses.replace(routed, task=routed.task)
    object.__setattr__(stripped, "_capability", None)
    with pytest.raises(ValueError):
        scene.facade.run(stripped)

    with pytest.raises(
        ValueError,
        match="routed task capability does not match this snapshot",
    ):
        dataclasses.replace(routed, task=other.task)

    with pytest.raises(
        ValueError, match="routed task requires the central factory"
    ):
        RoutedAgentTask(
            snapshot=routed.snapshot, task=routed.task, _capability=object()
        )
    assert scene.transport.calls == []
    assert scene.source.calls == []


def test_unknown_and_stale_route_identities_reject(tmp_path: Path) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed

    routed = _routed_a()
    object.__setattr__(
        routed.snapshot,
        "identity",
        AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_A,
            route_key="daily-review-judge-a-unknown",
            route_version=1,
        ),
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)
    assert scene.transport.calls == []
    assert scene.source.calls == []

    stale = _routed_a()
    object.__setattr__(
        stale.snapshot,
        "identity",
        dataclasses.replace(stale.snapshot.identity, route_version=2),
    )
    with pytest.raises(ValueError):
        scene.facade.run(stale)
    assert scene.transport.calls == []


def test_corrupt_route_fingerprint_rejects(tmp_path: Path) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed
    object.__setattr__(routed.snapshot, "route_fingerprint", "e" * 64)
    with pytest.raises(ValueError):
        scene.facade.run(routed)
    assert scene.transport.calls == []
    assert scene.source.calls == []


def test_corrupt_snapshot_and_task_field_tampering_reject(
    tmp_path: Path,
) -> None:
    """Every covered snapshot/task field tampered one at a time."""

    scene = _harness(tmp_path)
    other_schema = SchemaIdentity(
        name="dual_judge_output", version=2, sha256="c" * 64
    )
    snapshot_tampers = {
        "contract_version": 2,
        "identity": AgentRouteIdentity(
            role=AgentRole.DAILY_REVIEW_JUDGE_B,
            route_key="daily-review-judge-b-openclaw",
            route_version=1,
        ),
        "task_type": "daily_review.other",
        "backend": "other-backend",
        "agent_profile_id": "polymarket-judge-b",
        "model_request": JUDGE_B_POLICY.model_request,
        "tool_policy": ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
        "output_schema": other_schema,
        "prompt_policy": routing_module.PromptPolicyBinding(
            prompt=ArtifactRef(ref="other-prompt", sha256="f" * 64),
            policy=JUDGE_A_POLICY.prompt_policy.policy,
        ),
        "route_fingerprint": "0" * 64,
    }
    for field, corrupt in snapshot_tampers.items():
        routed = _routed_a()
        object.__setattr__(routed.snapshot, field, corrupt)
        with pytest.raises(ValueError):
            scene.facade.run(routed)
        assert scene.transport.calls == [], field
        assert scene.source.calls == [], field
        assert scene.verifier.calls == [], field

    # Nested value drift inside a shallow-valid snapshot: a replaced
    # copy of the nested value is swapped in (never a mutation of the
    # shared module-level policy objects).
    routed = _routed_a()
    object.__setattr__(
        routed.snapshot,
        "identity",
        dataclasses.replace(routed.snapshot.identity, route_key="mutated"),
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)
    routed = _routed_a()
    object.__setattr__(
        routed.snapshot,
        "model_request",
        dataclasses.replace(
            routed.snapshot.model_request, primary=OTHER_MODEL
        ),
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)
    routed = _routed_a()
    object.__setattr__(
        routed.snapshot,
        "prompt_policy",
        routing_module.PromptPolicyBinding(
            prompt=ArtifactRef(ref="mutated-prompt", sha256="e" * 64),
            policy=routed.snapshot.prompt_policy.policy,
        ),
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)

    task_tampers = {
        "identity": lambda task: dataclasses.replace(
            task.identity, task_id="task-mutated"
        ),
        "model_request": lambda task: JUDGE_B_POLICY.model_request,
        "input_refs": lambda task: (
            ArtifactRef(ref="run-90-other-input", sha256="9" * 64),
        ),
        "created_at": lambda task: task.created_at + MICROSECOND,
        "decision_cutoff": lambda task: task.decision_cutoff + MICROSECOND,
        "deadline": lambda task: task.deadline + MICROSECOND,
        "tool_policy": lambda task: ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
        "output_schema": lambda task: other_schema,
        "expected_provenance": lambda task: dataclasses.replace(
            task.expected_provenance, invocation_id="inv-mutated"
        ),
    }
    for field, corrupt in task_tampers.items():
        routed = _routed_a()
        object.__setattr__(routed.task, field, corrupt(routed.task))
        with pytest.raises(ValueError):
            scene.facade.run(routed)
        assert scene.transport.calls == [], field
        assert scene.source.calls == [], field

    # Nested provenance and identity drift inside a valid task.
    routed = _routed_a()
    object.__setattr__(
        routed.task,
        "expected_provenance",
        dataclasses.replace(
            routed.task.expected_provenance, invocation_id="inv-mutated"
        ),
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)
    routed = _routed_a()
    object.__setattr__(
        routed.task,
        "identity",
        dataclasses.replace(
            routed.task.identity, subject_id="case-mutated"
        ),
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)


def test_tampering_rejections_are_secret_safe(tmp_path: Path) -> None:
    scene = _harness(tmp_path)
    routed = _routed_a()
    object.__setattr__(
        routed.snapshot, "agent_profile_id", "s3cr3t-SENTINEL"
    )
    with pytest.raises(ValueError) as raised:
        scene.facade.run(routed)
    assert "s3cr3t" not in str(raised.value)


# ---------------------------------------------------------------------------
# 4. Runtime profile-evidence boundary (matrix 4)
# ---------------------------------------------------------------------------


def test_profile_evidence_matrix_fails_closed_before_transport(
    tmp_path: Path,
) -> None:
    snapshot = _routed_a().snapshot
    evidence = _evidence_for(snapshot)
    wrong_profile = _evidence_for(_routed_b().snapshot)
    wrong_primary = _evidence_for(snapshot, primary_model=GLM)
    wrong_fallback = _evidence_for(snapshot, native_fallbacks=())
    wrong_fallback_identity = _evidence_for(
        snapshot, native_fallbacks=(OTHER_MODEL,)
    )
    wrong_tools = _evidence_for(
        snapshot,
        tool_policy=ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
    )
    future = _evidence_for(snapshot, observed_at=BINDING_TIME + MICROSECOND)
    boundary_stale = _evidence_for(snapshot, valid_until=BINDING_TIME)
    stale = _evidence_for(snapshot, valid_until=BINDING_TIME - MICROSECOND)

    cases = {
        "missing": dict(rows=()),
        "duplicate-byte-equal": dict(rows=(evidence, evidence)),
        "conflicting": dict(rows=(evidence, wrong_profile)),
        "subclass-row": dict(rows=(_as_subclass_evidence(evidence),)),
        "wrong-return-list": dict(rows=[evidence]),
        "wrong-return-none": dict(rows=None),
        "source-raises": dict(
            source=FakeProfileSource(
                {snapshot.agent_profile_id: RuntimeError("s3cr3t-boom")}
            )
        ),
        "wrong-profile": dict(rows=(wrong_profile,)),
        "wrong-primary": dict(rows=(wrong_primary,)),
        "wrong-fallback": dict(rows=(wrong_fallback,)),
        "wrong-fallback-identity": dict(rows=(wrong_fallback_identity,)),
        "wrong-tools": dict(rows=(wrong_tools,)),
        "future": dict(rows=(future,)),
        "boundary-stale": dict(rows=(boundary_stale,)),
        "stale": dict(rows=(stale,)),
        "verifier-raises": dict(
            verifier=FakeProfileVerifier(RuntimeError("s3cr3t-verdict"))
        ),
        "verifier-false": dict(verifier=FakeProfileVerifier(False)),
        "verifier-non-bool": dict(verifier=FakeProfileVerifier("yes")),
        "verifier-int": dict(verifier=FakeProfileVerifier(1)),
        "verifier-none": dict(verifier=FakeProfileVerifier(None)),
    }
    for name, overrides in cases.items():
        scene = _harness(tmp_path, **overrides)
        with pytest.raises(ValueError):
            scene.facade.run(scene.routed)
        assert scene.transport.calls == [], name
        assert "s3cr3t" not in name


def test_permissive_verifier_cannot_make_mismatched_evidence_eligible(
    tmp_path: Path,
) -> None:
    routed = _routed_a()
    snapshot = routed.snapshot
    mismatches = (
        _evidence_for(_routed_b().snapshot),
        _evidence_for(snapshot, primary_model=GLM),
        _evidence_for(snapshot, native_fallbacks=()),
        _evidence_for(
            snapshot,
            tool_policy=ToolPolicy(
                (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
            ),
        ),
        _evidence_for(snapshot, valid_until=BINDING_TIME),
    )
    for evidence in mismatches:
        scene = _harness(
            tmp_path, routed=routed, evidence=evidence, rows=(evidence,)
        )
        with pytest.raises(ValueError):
            scene.facade.run(routed)
        assert scene.transport.calls == []
        # The mismatch is rejected before the verifier is consulted.
        assert scene.verifier.calls == []


def test_source_proof_authentication_belongs_to_the_verifier(
    tmp_path: Path,
) -> None:
    routed = _routed_a()
    different = _evidence_for(routed.snapshot, source_proof=SOURCE_PROOF_2)
    # A permissive verifier accepts different trusted source proofs:
    # their authentication is the verifier's own trusted authority.
    scene = _harness(tmp_path, evidence=different, rows=(different,))
    assert scene.facade.run(routed).reason is GatewayReason.ACCEPTED
    # A verifier that rejects its source proof blocks the binding.
    scene = _harness(
        tmp_path, rows=(different,), verifier=FakeProfileVerifier(False)
    )
    with pytest.raises(ValueError):
        scene.facade.run(routed)
    assert scene.transport.calls == []


def test_binding_clock_failures_reject_before_any_port_call(
    tmp_path: Path,
) -> None:
    scene = _harness(
        tmp_path, clock=ScriptedClock(*DEFAULT_READS, raise_at=0)
    )
    with pytest.raises(ValueError, match="clock read must not raise"):
        scene.facade.run(scene.routed)
    assert scene.source.calls == []
    assert scene.transport.calls == []

    sentinel = _SentinelDateTime(2026, 9, 25, 8, 5, tzinfo=UTC)
    scene = _harness(tmp_path, clock=ScriptedClock(sentinel))
    with pytest.raises(ValueError, match="clock must return"):
        scene.facade.run(scene.routed)
    assert scene.source.calls == []


# ---------------------------------------------------------------------------
# 5. Public facade and request surface (matrix 5)
# ---------------------------------------------------------------------------


def test_facade_run_signature_is_exactly_one_routed_task() -> None:
    signature = inspect.signature(RouteAwareOpenClawFacade.run)
    parameters = list(signature.parameters)
    assert parameters == ["self", "routed"]
    for parameter in signature.parameters.values():
        assert parameter.kind is not inspect.Parameter.VAR_KEYWORD
        assert parameter.kind is not inspect.Parameter.VAR_POSITIONAL


def test_facade_fields_are_injected_ports_only() -> None:
    fields = {
        field.name
        for field in dataclasses.fields(RouteAwareOpenClawFacade)
    }
    assert fields == {
        "transport",
        "profile_evidence",
        "profile_verifier",
        "artifacts",
        "schemas",
        "evidence",
        "validator",
        "clock",
    }
    forbidden = {
        "profile",
        "profile_id",
        "model",
        "primary",
        "fallback",
        "fallbacks",
        "tools",
        "tool_policy",
        "schema",
        "output_schema",
        "task_type",
        "route",
        "registry",
        "policies",
        "prompt",
        "policy",
        "backend",
    }
    assert not fields & forbidden


def test_route_bound_request_has_no_runtime_override_field() -> None:
    fields = {
        field.name
        for field in dataclasses.fields(OpenClawRouteBoundTransportRequest)
    }
    assert fields == {
        "transport_contract_version",
        "agent_profile_id",
        "session_key",
        "task",
        "envelope",
        "route_fingerprint",
        "profile_evidence_fingerprint",
        "profile_evidence_source_proof",
        # Complete audit/proof material derived solely from the
        # private binding — never standalone override inputs.
        "snapshot",
        "profile_evidence",
        "_binding",
    }
    forbidden = {
        "model",
        "provider",
        "fallback",
        "fallbacks",
        "models",
        "capability",
        "alias",
        "tools",
        "tool_policy",
        "schema",
        "task_type",
        "route",
        "registry",
    }
    assert not fields & forbidden


def test_facade_requires_every_injected_port(tmp_path: Path) -> None:
    scene = _harness(tmp_path)
    fields = {
        field.name: getattr(scene.facade, field.name)
        for field in dataclasses.fields(RouteAwareOpenClawFacade)
    }
    for name in fields:
        broken = dict(fields)
        broken[name] = None
        with pytest.raises(ValueError, match="must be injected"):
            RouteAwareOpenClawFacade(**broken)


def test_route_bound_request_construction_is_capability_gated(
    tmp_path: Path,
) -> None:
    """No caller can supply, rebuild, or replace binding values (R1-1)."""

    scene = _harness(tmp_path)
    scene.facade.run(scene.routed)
    request = scene.transport.calls[0]
    fields = {
        field.name: getattr(request, field.name)
        for field in dataclasses.fields(OpenClawRouteBoundTransportRequest)
        if field.name != "_binding"
    }

    # Without the module-private binding capability, no construction
    # with any values is possible.
    for bad_binding in (None, object(), "not-a-binding"):
        with pytest.raises(
            ValueError, match="minted only from the module-private route"
        ):
            OpenClawRouteBoundTransportRequest(
                **fields, _binding=bad_binding
            )
    with pytest.raises(
        ValueError, match="minted only from the module-private route"
    ):
        OpenClawRouteBoundTransportRequest(**fields)

    # Even a genuine binding (read back from the minted request for
    # adversarial purposes only) cannot express any other profile,
    # route, task, evidence, or derived value.
    binding = request._binding
    other = _routed_b()
    tampered = dict(fields)
    tampered["agent_profile_id"] = "polymarket-judge-b"
    tampered["route_fingerprint"] = "0" * 64
    tampered["profile_evidence_fingerprint"] = "1" * 64
    tampered["profile_evidence_source_proof"] = SOURCE_PROOF_2
    tampered["session_key"] = "openclaw-session-" + "9" * 64
    tampered["envelope"] = b"{}\n"
    tampered["task"] = other.task
    tampered["snapshot"] = other.snapshot
    tampered["profile_evidence"] = _evidence_for(other.snapshot)
    tampered["transport_contract_version"] = 2
    for name, value in tampered.items():
        bad = dict(fields)
        bad[name] = value
        with pytest.raises(ValueError):
            OpenClawRouteBoundTransportRequest(**bad, _binding=binding)
    # The binding's own values are the only constructible shape.
    rebuilt = OpenClawRouteBoundTransportRequest(
        **fields, _binding=binding
    )
    assert rebuilt == request
    assert rebuilt is not request

    # Replacement cannot change any value either.
    for name, value in tampered.items():
        with pytest.raises(ValueError):
            dataclasses.replace(request, **{name: value})
    assert dataclasses.replace(request) == request


def test_route_bound_request_carries_the_complete_proof_material(
    tmp_path: Path,
) -> None:
    """The request alone suffices to render the proof (R1-2)."""

    scene = _harness(tmp_path)
    scene.facade.run(scene.routed)
    request = scene.transport.calls[0]
    assert request.snapshot is scene.routed.snapshot
    assert request.profile_evidence is scene.evidence
    assert request.snapshot is request._binding._snapshot
    assert request.profile_evidence is request._binding._evidence
    # The fake transport derived the accepted proof solely from the
    # received request and holds no constructor-supplied binding
    # inputs of its own.
    parameters = inspect.signature(RouteStagingTransport.__init__).parameters
    assert "snapshot" not in parameters
    assert "evidence" not in parameters
    suffix = scene.routed.task.expected_provenance.invocation_id
    execution = scene.transport.staged[f"run-90-execution-{suffix}"]
    document = json.loads(execution.decode("utf-8"))
    assert document[route_module.OPENCLAW_ROUTE_BINDING_PROOF_KEY] == (
        _proof(request.snapshot, request.profile_evidence)
    )


def test_facade_uses_the_distinct_route_bound_transport_port(
    tmp_path: Path,
) -> None:
    """The facade declares its own port; the C1 port is untouched (R1-3)."""

    import typing

    import trader.agents

    assert typing.get_type_hints(RouteAwareOpenClawFacade)[
        "transport"
    ] is route_module.OpenClawRouteBoundTransport
    assert route_module.OpenClawRouteBoundTransport is not (
        trader.agents.OpenClawTransport
    )
    assert typing.get_type_hints(OpenClawBackend)["transport"] is (
        trader.agents.OpenClawTransport
    )
    scene = _harness(tmp_path)
    assert isinstance(scene.transport, route_module.OpenClawRouteBoundTransport)
    # The distinct port accepts only the route-bound request shape.
    signature = inspect.signature(
        route_module.OpenClawRouteBoundTransport.run
    )
    assert signature.parameters["request"].annotation is (
        OpenClawRouteBoundTransportRequest
    )


def test_dispatch_time_evidence_expiry_rejects_with_zero_transport_calls(
    tmp_path: Path,
) -> None:
    """Freshness is re-proven at the dispatch clock read (R1-4)."""

    # valid_until equal to the backend dispatch read rejects: the
    # window must still cover the dispatch strictly.
    routed = _routed_a()
    evidence = _evidence_for(routed.snapshot, valid_until=ATTEMPT_START)
    scene = _harness(tmp_path, evidence=evidence, rows=(evidence,))
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.BACKEND_ERROR
    assert outcome.bundle is None
    assert scene.transport.calls == []
    # The binding-time proof passed; only the dispatch-time authority
    # rejected, before any transport call.
    assert scene.verifier.calls == [evidence]

    # Evidence expiring between the binding proof and the dispatch
    # rejects the same way.
    expiring = _evidence_for(
        routed.snapshot, valid_until=BINDING_TIME + MICROSECOND
    )
    scene = _harness(tmp_path, evidence=expiring, rows=(expiring,))
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.BACKEND_ERROR
    assert scene.transport.calls == []
    assert scene.verifier.calls == [expiring]

    # A window still covering the dispatch read accepts.
    covering = _evidence_for(
        routed.snapshot, valid_until=ATTEMPT_START + MICROSECOND
    )
    scene = _harness(tmp_path, evidence=covering, rows=(covering,))
    assert scene.facade.run(routed).reason is GatewayReason.ACCEPTED


# ---------------------------------------------------------------------------
# 6. The #238 explicit-override fixture (matrix 6)
# ---------------------------------------------------------------------------


def _issue238_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_issue238_historical_call_shapes_cannot_be_expressed(
    tmp_path: Path,
) -> None:
    fixture = _issue238_fixture()
    scene = _harness(tmp_path)
    routed = scene.routed
    for shape in fixture["incident"]["historical_call_shapes"]:
        kwargs = {
            key: value
            for key, value in shape.items()
            if key != "transport"
        }
        with pytest.raises(TypeError):
            scene.facade.run(routed, **kwargs)  # type: ignore[arg-type]
    explicit = fixture["incident"]["historical_call_shapes"][1]["model"]
    with pytest.raises(TypeError):
        scene.facade.run(routed, model=explicit)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        scene.facade.run(model=explicit)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        scene.facade.run(agentId="polymarket-specialist")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        scene.facade.run(routed, fallbacks=["zai/glm-5.2"])  # type: ignore[arg-type]
    assert scene.transport.calls == []


def test_issue238_envelope_model_facts_stay_audit_metadata_only(
    tmp_path: Path,
) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.ACCEPTED
    request = scene.transport.calls[0]
    envelope = json.loads(request.envelope.decode("utf-8"))
    # The envelope retains the V3-03C1 models/tools audit metadata...
    assert envelope["models"]["primary"] == ["kimi", "k3"]
    assert envelope["models"]["fallbacks"] == [["zai", "glm-5.2"]]
    assert envelope["tools"] == ["read_input"]
    # ...while the outbound request itself exposes no model override.
    request_fields = {
        field.name
        for field in dataclasses.fields(OpenClawRouteBoundTransportRequest)
    }
    assert not request_fields & {"model", "models", "fallback"}
    # The route fingerprint still pins the model facts, and the
    # profile stays the snapshot's dedicated one.
    assert request.route_fingerprint == routed.snapshot.route_fingerprint
    assert request.agent_profile_id == "polymarket-judge-a"


def test_issue238_judges_dispatch_only_as_their_dedicated_profiles(
    tmp_path: Path,
) -> None:
    fixture = _issue238_fixture()
    approved = fixture["v3_04v2a_ruling"]["approved_route_v1"]
    requests = {}
    for role, factory in (
        ("daily_review.judge_a", _routed_a),
        ("daily_review.judge_b", _routed_b),
    ):
        routed = factory()
        scene = _harness(tmp_path, routed=routed)
        assert scene.facade.run(routed).reason is GatewayReason.ACCEPTED
        requests[role] = scene.transport.calls[0]
        assert requests[role].agent_profile_id == (
            approved[role]["agent_profile_id"]
        )
    assert requests["daily_review.judge_a"].agent_profile_id != (
        requests["daily_review.judge_b"].agent_profile_id
    )
    # The shared specialist profile of the incident is never used.
    specialist = fixture["incident"]["historical_call_shapes"][0][
        "agentId"
    ]
    assert all(
        request.agent_profile_id not in (specialist, "polymarket-specialist")
        for request in requests.values()
    )


# ---------------------------------------------------------------------------
# 7. Execution-evidence route-binding proof (matrix 7)
# ---------------------------------------------------------------------------


def test_valid_route_proof_calls_base_verifier_once_with_complete_bytes(
    tmp_path: Path,
) -> None:
    scene = _harness(tmp_path)
    routed = scene.routed
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.ACCEPTED
    assert len(scene.base.calls) == 1
    task, result, execution, fallback = scene.base.calls[0]
    assert task is routed.task
    assert result is outcome.bundle.result
    suffix = routed.task.expected_provenance.invocation_id
    assert execution == scene.transport.staged[
        f"run-90-execution-{suffix}"
    ]
    assert fallback is None
    # The proof is inside the digest-checked artifact bytes.
    document = json.loads(execution.decode("utf-8"))
    assert document[route_module.OPENCLAW_ROUTE_BINDING_PROOF_KEY] == (
        _proof(scene.snapshot, scene.evidence)
    )


def test_missing_and_ambiguous_route_proof_fail_closed(
    tmp_path: Path,
) -> None:
    routed = _routed_a()
    for kwargs in (
        dict(omit_proof=True),
        dict(duplicate_proof_key=True),
    ):
        transport = RouteStagingTransport(**kwargs)
        scene = _harness(tmp_path, routed=routed, transport=transport)
        outcome = scene.facade.run(routed)
        assert outcome.reason is GatewayReason.EVIDENCE_REJECTED, kwargs
        assert outcome.bundle is None
        assert scene.base.calls == [], kwargs


def test_route_proof_field_tampering_fails_under_gateway_reason(
    tmp_path: Path,
) -> None:
    routed = _routed_a()
    snapshot = routed.snapshot
    evidence = _evidence_for(snapshot)
    other = _routed_b()
    other_evidence = _evidence_for(other.snapshot)

    def proof_with(**overrides):
        proof = _proof(snapshot, evidence)
        proof.update(overrides)
        return proof

    def snapshot_proof_with(**overrides):
        proof = _proof(snapshot, evidence)
        inner = dict(proof["route_snapshot"])
        inner.update(overrides)
        proof["route_snapshot"] = inner
        return proof

    def evidence_proof_with(**overrides):
        proof = _proof(snapshot, evidence)
        inner = dict(proof["profile_evidence"])
        inner.update(overrides)
        proof["profile_evidence"] = inner
        return proof

    wrong_schema = dict(_snapshot_proof(snapshot)["output_schema"])
    wrong_schema["version"] = 2
    tampers = {
        "schema-tag": proof_with(**{"$schema": "other.schema.v1"}),
        "route-fingerprint": proof_with(route_fingerprint="0" * 64),
        "approved-profile": proof_with(
            approved_profile_id="polymarket-judge-b"
        ),
        "cross-route-snapshot": proof_with(
            route_snapshot=_snapshot_proof(other.snapshot)
        ),
        "cross-route-evidence": proof_with(
            profile_evidence=_evidence_proof(other_evidence)
        ),
        "snapshot-role": snapshot_proof_with(role="daily_review.judge_b"),
        "snapshot-key": snapshot_proof_with(route_key="mutated-key"),
        "snapshot-version": snapshot_proof_with(route_version=2),
        "snapshot-task-type": snapshot_proof_with(
            task_type="daily_review.other"
        ),
        "snapshot-profile": snapshot_proof_with(
            agent_profile_id="polymarket-judge-b"
        ),
        "snapshot-primary": snapshot_proof_with(
            primary_model=_model_payload(GLM)
        ),
        "snapshot-fallbacks": snapshot_proof_with(fallback_models=[]),
        "snapshot-tools": snapshot_proof_with(
            tool_capabilities=["read_input", "web_search"]
        ),
        "snapshot-schema": snapshot_proof_with(output_schema=wrong_schema),
        "snapshot-fingerprint": snapshot_proof_with(
            route_fingerprint="1" * 64
        ),
        "evidence-profile": evidence_proof_with(
            profile_id="polymarket-judge-b"
        ),
        "evidence-primary": evidence_proof_with(
            primary_model=_model_payload(GLM)
        ),
        "evidence-fallbacks": evidence_proof_with(native_fallbacks=[]),
        "evidence-tools": evidence_proof_with(
            tool_capabilities=["read_input", "web_search"]
        ),
        "evidence-window": evidence_proof_with(
            observed_at="2026-09-25T06:00:00+00:00"
        ),
        "evidence-source-proof": evidence_proof_with(
            source_proof=_ref_payload(SOURCE_PROOF_2)
        ),
        "evidence-fingerprint": evidence_proof_with(
            evidence_fingerprint="2" * 64
        ),
        "extra-proof-key": proof_with(extra="unsanctioned"),
    }
    for name, proof in tampers.items():
        transport = RouteStagingTransport(proof=proof)
        scene = _harness(tmp_path, routed=routed, transport=transport)
        outcome = scene.facade.run(routed)
        assert outcome.reason is GatewayReason.EVIDENCE_REJECTED, name
        assert outcome.bundle is None
        assert scene.base.calls == [], name


def test_route_proof_strict_type_rejection(tmp_path: Path) -> None:
    routed = _routed_a()
    snapshot = routed.snapshot
    evidence = _evidence_for(snapshot)
    bool_version = dict(_snapshot_proof(snapshot))
    bool_version["route_version"] = True
    bool_contract = dict(_snapshot_proof(snapshot))
    bool_contract["route_contract_version"] = True
    duplicate_fallbacks = dict(_snapshot_proof(snapshot))
    duplicate_fallbacks["fallback_models"] = [
        _model_payload(GLM),
        _model_payload(GLM),
    ]
    proofs = (
        _proof(snapshot, evidence)
        | {"route_snapshot": bool_version},
        _proof(snapshot, evidence)
        | {"route_snapshot": bool_contract},
        _proof(snapshot, evidence)
        | {"route_snapshot": duplicate_fallbacks},
    )
    for proof in proofs:
        transport = RouteStagingTransport(proof=proof)
        scene = _harness(tmp_path, routed=routed, transport=transport)
        outcome = scene.facade.run(routed)
        assert outcome.reason is GatewayReason.EVIDENCE_REJECTED
        assert scene.base.calls == []


def test_wrapper_preserves_base_verifier_gateway_semantics(
    tmp_path: Path,
) -> None:
    for verdict, expected in (
        (False, GatewayReason.EVIDENCE_REJECTED),
        (1, GatewayReason.EVIDENCE_ERROR),
        ("yes", GatewayReason.EVIDENCE_ERROR),
        (None, GatewayReason.EVIDENCE_ERROR),
    ):
        scene = _harness(
            tmp_path, base=RecordingEvidenceVerifier(verdict)
        )
        outcome = scene.facade.run(scene.routed)
        assert outcome.reason is expected, verdict
        assert outcome.bundle is None
        assert len(scene.base.calls) == 1

    scene = _harness(
        tmp_path, base=RecordingEvidenceVerifier(RuntimeError("s3cr3t"))
    )
    outcome = scene.facade.run(scene.routed)
    assert outcome.reason is GatewayReason.EVIDENCE_ERROR

    # An invalid route proof never reaches the base verifier.
    routed = _routed_a()
    transport = RouteStagingTransport(omit_proof=True)
    scene = _harness(tmp_path, routed=routed, transport=transport)
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.EVIDENCE_REJECTED
    assert scene.base.calls == []


# ---------------------------------------------------------------------------
# 8. Hash/auth binding into unchanged acceptance and publication
# ---------------------------------------------------------------------------


def test_execution_artifact_hash_covers_the_route_proof(
    tmp_path: Path,
) -> None:
    scene = _harness(tmp_path)
    outcome = scene.facade.run(scene.routed)
    assert outcome.reason is GatewayReason.ACCEPTED
    result = outcome.bundle.result
    suffix = scene.routed.task.expected_provenance.invocation_id
    execution_bytes = scene.transport.staged[
        f"run-90-execution-{suffix}"
    ]
    assert sha256(execution_bytes).hexdigest() == (
        result.provenance.execution.sha256
    )
    document = json.loads(execution_bytes.decode("utf-8"))
    assert route_module.OPENCLAW_ROUTE_BINDING_PROOF_KEY in document

    # Serve mutated proof bytes under the original digest-bearing ref.
    mutated = dict(document)
    mutated[route_module.OPENCLAW_ROUTE_BINDING_PROOF_KEY] = _proof(
        _routed_b().snapshot, _evidence_for(_routed_b().snapshot)
    )
    staged = dict(scene.transport.staged)
    staged[result.provenance.execution.ref] = json.dumps(
        mutated, sort_keys=True
    ).encode("utf-8")
    scene2 = _harness(
        tmp_path,
        routed=scene.routed,
        artifacts=MappingArtifactSource(staged),
    )
    outcome2 = scene2.facade.run(scene2.routed)
    assert outcome2.reason in (
        GatewayReason.ARTIFACT_HASH_MISMATCH,
        GatewayReason.EVIDENCE_REJECTED,
    )


def test_changed_proof_changes_hash_and_receipt_fingerprint(
    tmp_path: Path,
) -> None:
    from trader.persistence import CandidateStore
    from trader.persistence.errors import AgentAcceptanceConflict

    outcomes = {}
    receipts = {}
    for name, source_proof in (
        ("one", SOURCE_PROOF),
        ("two", SOURCE_PROOF_2),
    ):
        # The same routed invocation shape; only the accepted profile
        # evidence (and with it the authenticated proof bytes) differ.
        routed = _routed_a(invocation_id="inv-proof")
        evidence = _evidence_for(
            routed.snapshot, source_proof=source_proof
        )
        scene = _harness(
            tmp_path, routed=routed, evidence=evidence, rows=(evidence,)
        )
        outcome = scene.facade.run(routed)
        assert outcome.reason is GatewayReason.ACCEPTED
        outcomes[name] = outcome
        with CandidateStore.open(tmp_path / f"v3-{name}.db") as store:
            receipts[name] = store.acceptance_repository().accept(
                f"key-{name}", outcome
            )
    execution_one = outcomes["one"].bundle.result.provenance.execution
    execution_two = outcomes["two"].bundle.result.provenance.execution
    assert execution_one.sha256 != execution_two.sha256
    assert receipts["one"].semantic_fingerprint != (
        receipts["two"].semantic_fingerprint
    )
    # The identical task under one idempotency key with different
    # route-proof semantics conflicts rather than double-recording.
    with pytest.raises(AgentAcceptanceConflict):
        with CandidateStore.open(tmp_path / "v3-one.db") as store:
            store.acceptance_repository().accept("key-one", outcomes["two"])


def test_accepted_outcome_records_through_c2a_and_binds_c2b(
    tmp_path: Path,
) -> None:
    from trader.persistence import CandidateStore
    from trader.persistence.agent_publication import (
        AgentPublicationRequestV1,
        AgentPublicationSourceBinding,
        AgentPublicationState,
    )

    scene = _harness(tmp_path)
    outcome = scene.facade.run(scene.routed)
    assert outcome.reason is GatewayReason.ACCEPTED
    result = outcome.bundle.result
    output_ref = result.outputs[0].artifact

    db_path = tmp_path / "v3-route-binding.db"
    with CandidateStore.open(db_path) as store:
        receipt = store.acceptance_repository().accept(
            "key-route", outcome
        )
        assert receipt.result is result
        assert receipt.outputs == (output_ref,)

    root = tmp_path / "pubroot"
    for sub in ("staging/run-90", "published/run-90", ".publication-tmp"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "staging" / "run-90" / "judge-a.json").write_bytes(
        scene.transport.staged[output_ref.ref]
    )
    request = AgentPublicationRequestV1(
        idempotency_key="pub-route-1",
        receipt_id=receipt.receipt_id,
        selected_output_ref=output_ref.ref,
        sources=(
            AgentPublicationSourceBinding(
                output_ref.ref, "staging/run-90/judge-a.json"
            ),
        ),
        target_path="published/run-90/judge-a.json",
    )
    with CandidateStore.open(db_path) as store:
        record = store.publication_repository(root).publish(request)
    assert record.state is AgentPublicationState.COMMITTED
    assert record.intent.receipt_fingerprint == receipt.semantic_fingerprint
    assert record.intent.sources[0].sha256 == output_ref.sha256
    assert (
        root / "published" / "run-90" / "judge-a.json"
    ).read_bytes() == scene.transport.staged[output_ref.ref]


# ---------------------------------------------------------------------------
# 9. Backend failure/timeout/invalid-response compatibility (matrix 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "code,reason",
    (
        (OpenClawTransportErrorCode.PROVIDER, GatewayReason.BACKEND_FAILED),
        (OpenClawTransportErrorCode.AUTH, GatewayReason.BACKEND_FAILED),
        (OpenClawTransportErrorCode.QUOTA, GatewayReason.BACKEND_FAILED),
        (OpenClawTransportErrorCode.TIMEOUT, GatewayReason.BACKEND_TIMEOUT),
        (
            OpenClawTransportErrorCode.CANCELLED,
            GatewayReason.BACKEND_CANCELLED,
        ),
    ),
)
def test_typed_transport_failures_keep_gateway_semantics(
    tmp_path: Path, code, reason
) -> None:
    routed = _routed_a()
    evidence = _evidence_for(routed.snapshot)
    transport = RouteStagingTransport(
        respond=OpenClawTransportError(code)
    )
    scene = _harness(tmp_path, routed=routed, transport=transport)
    outcome = scene.facade.run(routed)
    assert outcome.reason is reason
    assert outcome.bundle is None
    assert len(transport.calls) == 1
    # The profile proof was required before the attempted call, and a
    # non-completed result makes no artifact/evidence/validator call.
    assert scene.verifier.calls == [evidence]
    assert scene.base.calls == []
    assert scene.validator.calls == []
    assert scene.artifacts.read_log == []


def test_arbitrary_transport_exception_and_invalid_responses(
    tmp_path: Path,
) -> None:
    routed = _routed_a()
    for respond in (
        RuntimeError("s3cr3t-provider-body"),
        b"not json",
        b"{}",
        b"",
    ):
        transport = RouteStagingTransport(respond=respond)
        scene = _harness(tmp_path, routed=routed, transport=transport)
        outcome = scene.facade.run(routed)
        assert outcome.reason is GatewayReason.BACKEND_FAILED, respond
        assert outcome.bundle is None
        assert scene.base.calls == []
        assert scene.validator.calls == []
        assert scene.artifacts.read_log == []

    for kwargs in (
        dict(session_override="openclaw-session-" + "9" * 64),
        dict(validation_state="invalid"),
    ):
        transport = RouteStagingTransport(**kwargs)
        scene = _harness(tmp_path, routed=routed, transport=transport)
        outcome = scene.facade.run(routed)
        assert outcome.bundle is None, kwargs
        assert scene.base.calls == [], kwargs
        assert scene.artifacts.read_log == [], kwargs


def test_bound_backend_matches_fixed_backend_typed_behavior(
    tmp_path: Path,
) -> None:
    """Same task + same failure -> same typed mapping as OpenClawBackend."""

    routed = _routed_a()
    task = routed.task

    class _EchoTransport:
        def __init__(self, respond):
            self.respond = respond
            self.calls = []

        def run(self, request):
            self.calls.append(request)
            if isinstance(self.respond, BaseException):
                raise self.respond
            return self.respond

    for respond in (
        OpenClawTransportError(OpenClawTransportErrorCode.PROVIDER),
        OpenClawTransportError(OpenClawTransportErrorCode.TIMEOUT),
        OpenClawTransportError(OpenClawTransportErrorCode.CANCELLED),
        RuntimeError("s3cr3t"),
        b"garbage",
    ):
        fixed_transport = _EchoTransport(respond)
        fixed = OpenClawBackend(
            transport=fixed_transport,
            clock=ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH),
        )
        fixed_result = fixed.run(task)

        route_transport = RouteStagingTransport(respond=respond)
        scene = _harness(
            tmp_path, routed=routed, transport=route_transport
        )
        outcome = scene.facade.run(routed)
        expected_reason = {
            ResultStatus.FAILED: GatewayReason.BACKEND_FAILED,
            ResultStatus.TIMED_OUT: GatewayReason.BACKEND_TIMEOUT,
            ResultStatus.CANCELLED: GatewayReason.BACKEND_CANCELLED,
        }[fixed_result.status]
        assert outcome.reason is expected_reason, respond
        # The fixed specialist backend still dispatches its own
        # fixed-profile request shape; the facade dispatches the
        # route-bound dedicated profile for the same task.
        assert fixed_transport.calls[0].agent_profile_id == (
            "polymarket-specialist"
        )
        assert route_transport.calls[0].agent_profile_id == (
            "polymarket-judge-a"
        )


def test_backend_clock_failure_maps_to_backend_error(tmp_path: Path) -> None:
    # The shared clock raises on the bound backend's post-call read:
    # the fixed secret-safe ValueError escapes the backend and the
    # gateway maps it to backend_error exactly as for the fixed
    # backend; the profile proof was still required before the
    # attempted transport call.
    scene = _harness(
        tmp_path, clock=ScriptedClock(*DEFAULT_READS, raise_at=3)
    )
    outcome = scene.facade.run(scene.routed)
    assert outcome.reason is GatewayReason.BACKEND_ERROR
    assert outcome.bundle is None
    assert len(scene.transport.calls) == 1
    assert scene.verifier.calls == [scene.evidence]


# ---------------------------------------------------------------------------
# 10. Judge results and effective fallback (matrix 10)
# ---------------------------------------------------------------------------


def test_a_primary_a_native_fallback_and_b_primary_all_accept(
    tmp_path: Path,
) -> None:
    # Judge A primary: requested/effective kimi/k3, fallback layer none.
    scene = _harness(tmp_path)
    outcome = scene.facade.run(scene.routed)
    result = outcome.bundle.result
    assert result.provenance.requested == K3
    assert result.provenance.effective == K3
    assert result.fallback_evidence.layer is FallbackLayer.NONE

    # Judge A native fallback: requested kimi/k3, effective zai/glm-5.2.
    routed = _routed_a()
    evidence = _evidence_for(routed.snapshot)
    transport = RouteStagingTransport(fallback=True)
    scene = _harness(tmp_path, routed=routed, transport=transport)
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.ACCEPTED
    result = outcome.bundle.result
    assert result.provenance.requested == K3
    assert result.provenance.effective == GLM
    assert result.fallback_evidence.layer is FallbackLayer.NATIVE_PROVIDER

    # Judge B primary: requested/effective zai/glm-5.2, no fallback.
    routed = _routed_b()
    evidence = _evidence_for(routed.snapshot)
    scene = _harness(tmp_path, routed=routed, evidence=evidence)
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.ACCEPTED
    result = outcome.bundle.result
    assert result.provenance.requested == GLM
    assert result.provenance.effective == GLM
    assert result.fallback_evidence.layer is FallbackLayer.NONE


def test_invalid_effective_or_fallback_evidence_stays_rejected(
    tmp_path: Path,
) -> None:
    # Judge A claims the native fallback model without declaring the
    # fallback layer: the strict decoder keeps rejecting it.
    routed = _routed_a()
    transport = RouteStagingTransport(effective=GLM)
    scene = _harness(tmp_path, routed=routed, transport=transport)
    outcome = scene.facade.run(routed)
    assert outcome.reason is GatewayReason.BACKEND_FAILED
    assert outcome.bundle is None
    assert scene.base.calls == []


def test_cross_judge_independence_remains_effective_model_based(
    tmp_path: Path,
) -> None:
    effective = {}
    for name, factory, fallback in (
        ("a-primary", _routed_a, False),
        ("a-fallback", _routed_a, True),
        ("b-primary", _routed_b, False),
    ):
        routed = factory()
        transport = RouteStagingTransport(fallback=fallback)
        scene = _harness(tmp_path, routed=routed, transport=transport)
        outcome = scene.facade.run(routed)
        assert outcome.reason is GatewayReason.ACCEPTED, name
        effective[name] = outcome.bundle.result.provenance.effective
    # A primary K3 plus B GLM: independent cross-model evidence.
    assert effective["a-primary"] != effective["b-primary"]
    # A falling back to GLM while B uses GLM: both individually valid
    # route-bound results, but not cross-model independent.
    assert effective["a-fallback"] == effective["b-primary"]


# ---------------------------------------------------------------------------
# 11. Concurrency and repeat isolation (matrix 12)
# ---------------------------------------------------------------------------


def _shared_scene_facades(tmp_path: Path):
    routed_a = _routed_a(invocation_id="inv-repeat-a")
    routed_b = _routed_b()
    evidence_a = _evidence_for(routed_a.snapshot)
    evidence_b = _evidence_for(routed_b.snapshot)
    transport = RouteStagingTransport(
        proof_by_fingerprint={
            routed_a.snapshot.route_fingerprint: _proof(
                routed_a.snapshot, evidence_a
            ),
            routed_b.snapshot.route_fingerprint: _proof(
                routed_b.snapshot, evidence_b
            ),
        },
    )
    source = FakeProfileSource(
        {
            routed_a.snapshot.agent_profile_id: (evidence_a,),
            routed_b.snapshot.agent_profile_id: (evidence_b,),
        }
    )
    base = RecordingEvidenceVerifier()
    transport.claim_started = ATTEMPT_START
    transport.claim_finished = ATTEMPT_START
    facade = RouteAwareOpenClawFacade(
        transport=transport,
        profile_evidence=source,
        profile_verifier=FakeProfileVerifier(),
        artifacts=MappingArtifactSource(transport.staged),
        schemas=FakeSchemaSource({("dual_judge_output", 1): SCHEMA_BYTES}),
        evidence=base,
        validator=RecordingValidator(),
        clock=ConstantClock(ATTEMPT_START),
    )
    return facade, transport, source, base, routed_a, routed_b


def test_repeated_calls_stay_isolated(tmp_path: Path) -> None:
    facade, transport, source, base, routed_a, routed_b = (
        _shared_scene_facades(tmp_path)
    )
    invocations = [
        routed_a,
        routed_b,
        _routed_a(invocation_id="inv-repeat-a2"),
    ]
    outcomes = [facade.run(routed) for routed in invocations]
    assert [outcome.reason for outcome in outcomes] == [
        GatewayReason.ACCEPTED,
        GatewayReason.ACCEPTED,
        GatewayReason.ACCEPTED,
    ]
    assert len(transport.calls) == 3
    assert [request.agent_profile_id for request in transport.calls] == [
        "polymarket-judge-a",
        "polymarket-judge-b",
        "polymarket-judge-a",
    ]
    assert (
        transport.calls[0].route_fingerprint
        == transport.calls[2].route_fingerprint
        != transport.calls[1].route_fingerprint
    )
    # Fresh business-input invocation ids produce fresh session keys.
    assert len({request.session_key for request in transport.calls}) == 3
    assert source.calls == [
        "polymarket-judge-a",
        "polymarket-judge-b",
        "polymarket-judge-a",
    ]
    assert len(base.calls) == 3


def test_concurrent_a_and_b_calls_stay_isolated(tmp_path: Path) -> None:
    facade, transport, source, base, routed_a, routed_b = (
        _shared_scene_facades(tmp_path)
    )
    results: dict[str, object] = {}
    barrier = threading.Barrier(2)

    def run(name: str, routed) -> None:
        barrier.wait()
        results[name] = facade.run(routed).reason

    threads = [
        threading.Thread(target=run, args=("a", routed_a)),
        threading.Thread(target=run, args=("b", routed_b)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == {
        "a": GatewayReason.ACCEPTED,
        "b": GatewayReason.ACCEPTED,
    }
    assert len(transport.calls) == 2
    by_profile = {
        request.agent_profile_id: request for request in transport.calls
    }
    assert set(by_profile) == {"polymarket-judge-a", "polymarket-judge-b"}
    assert by_profile["polymarket-judge-a"].task is routed_a.task
    assert by_profile["polymarket-judge-b"].task is routed_b.task
    assert len(base.calls) == 2
    assert source.calls.count("polymarket-judge-a") == 1
    assert source.calls.count("polymarket-judge-b") == 1


# ---------------------------------------------------------------------------
# 12. AST/import/public-API fences (matrix 13)
# ---------------------------------------------------------------------------

ROUTE_MODULE_PATH = Path(
    "trader", "agents", "backends", "openclaw_route.py"
)
ROUTE_SOURCE = (PROJECT_ROOT / ROUTE_MODULE_PATH).read_text(
    encoding="utf-8"
)

ROUTE_ALLOWED_IMPORTS = frozenset(
    {
        "dataclasses",
        "datetime",
        "hashlib",
        "json",
        "typing",
        "trader.agents.contracts",
        "trader.agents.routing",
        "trader.agents.gateway",
        "trader.agents.backends.openclaw",
    }
)

ROUTE_FORBIDDEN_IMPORT_ROOTS = (
    "trader.persistence",
    "trader.jobs",
    "trader.application",
    "trader.domain",
    "trader.compat",
    "trader.cli",
    "trader.automation",
    "trader.operations",
    "trader.execution",
    "trader.auto_execution",
    "trader.strategy",
    "trader.risk",
    "trader.approvals",
    "trader.config",
    "trader.dashboard",
    "trader.daily",
)

ROUTE_FORBIDDEN_IO_FRAGMENTS = (
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "open(",
    "write_text",
    "read_text",
    "write_bytes",
    "read_bytes",
    "os.system",
    "os.environ",
    "pathlib",
    "shutil",
    "Popen",
    "sqlite",
    "prefect",
    "getenv",
    "__import__",
)


def test_route_module_imports_only_stdlib_and_agents_contracts() -> None:
    tree = ast.parse(ROUTE_SOURCE, filename=str(ROUTE_MODULE_PATH))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= ROUTE_ALLOWED_IMPORTS, imported - (
        ROUTE_ALLOWED_IMPORTS
    )
    for root in ROUTE_FORBIDDEN_IMPORT_ROOTS:
        assert root not in imported, root


def test_route_module_source_has_no_io_or_runtime_authority() -> None:
    for fragment in ROUTE_FORBIDDEN_IO_FRAGMENTS:
        assert fragment not in ROUTE_SOURCE, fragment


def test_route_module_performs_no_dynamic_execution_or_io_calls() -> None:
    tree = ast.parse(ROUTE_SOURCE, filename=str(ROUTE_MODULE_PATH))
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


def test_route_module_never_uses_the_fixed_specialist_backend() -> None:
    tree = ast.parse(ROUTE_SOURCE, filename=str(ROUTE_MODULE_PATH))
    names = {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    # The fixed-profile backend class is neither imported nor used.
    assert "OpenClawBackend" not in names | imports
    assert "OPENCLAW_AGENT_PROFILE_ID" not in ROUTE_SOURCE
    # The facade delegates acceptance only through AgentGateway.run.
    assert "gateway.run(task)" in ROUTE_SOURCE
    assert RouteAwareOpenClawFacade.__module__ == (
        "trader.agents.backends.openclaw_route"
    )


def test_route_module_public_surface_is_exact() -> None:
    module = route_module
    expected_types = {
        "OpenClawRouteBoundTransport",
        "OpenClawRouteBoundTransportRequest",
        "OpenClawRuntimeProfileEvidence",
        "OpenClawRuntimeProfileEvidenceSource",
        "OpenClawRuntimeProfileEvidenceVerifier",
        "RouteAwareOpenClawFacade",
    }
    defined = {
        name
        for name, obj in vars(module).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None)
        == "trader.agents.backends.openclaw_route"
    }
    # Plain string constants carry no __module__; assert them by value.
    assert defined == expected_types
    assert module.OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA == (
        "v3.agent.openclaw-profile-evidence.v1"
    )
    assert module.OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA == (
        "v3.agent.openclaw-route-binding.v1"
    )
    assert module.OPENCLAW_ROUTE_BINDING_PROOF_KEY == "route_binding"
    # The invocation-local binding capability, bound backend, and
    # verifier decorator stay module-private.
    for private in (
        "_RouteBinding",
        "_BoundOpenClawBackend",
        "_RouteProofExecutionEvidenceVerifier",
    ):
        assert private not in defined
