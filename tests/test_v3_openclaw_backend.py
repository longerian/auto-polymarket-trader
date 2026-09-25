"""V3-03C1: the OpenClaw backend transport adapter (trader/agents/backends/).

Adversarial coverage for the Codex-approved contract in
``docs/architecture/v3-03c1-openclaw-backend-plan.md``, following its
acceptance matrix:

1. byte-identical canonical envelope rendering for equal tasks with
   every task field mutation changing bytes; the exact schema object,
   canonical JSON/UTC rules, explicit bounds (values never rendered),
   no secret/path/prompt/transcript/control capability, and the
   derived bounded invocation-scoped session key;
2. the exact injected one-method port signature called exactly once on
   every dispatch path; two interchangeable fake transports; missing
   dependencies failing before calls; no signature probing, alternate
   or recovery transport path, retry, or backend branch on task type;
3. primary success and allowed native fallback mapping to exact valid
   ``AgentResult`` values with task-pinned output schemas, while
   task/invocation/session/requested/effective/fallback fields
   independently mismatched all fail closed;
4. typed provider/auth/quota/timeout/cancelled transport exceptions and
   equivalent strict response statuses — typed classification only for
   the exact exception class still carrying an exact closed code, so
   subclasses and mutated/absent codes map to internal without
   hashing, comparing, or rendering the untrusted code; arbitrary
   exceptions mapping to internal; a raising clock-port read (initial
   or post-call, including while a secret-bearing transport exception
   is active) becoming one fixed secret-safe ``ValueError`` with no
   chaining or payload leakage while ``BaseException`` propagates; no
   exception, payload, or secret leakage and no error-string
   classification;
5. invalid/missing/oversized/non-bytes responses, malformed UTF-8 or
   JSON, duplicate or unknown keys, noncanonical timestamps on both
   time fields, receipt times reversed or outside the observed
   transport-call interval (while a narrower valid receipt interval is
   preserved into the result), wrong scalars/containers/enums/integers,
   duplicate or conflicting artifact refs, missing/empty staging
   output, stale task or session identity, and the unsupported
   semantic-retry response all failing closed;
6. completed UNVALIDATED and VALID taking the same gateway route, a
   completed INVALID result rejecting before any artifact read, and the
   backend being unable to bypass gateway validation or create a
   bundle itself;
7. the hermetic vertical ``AgentTask -> OpenClawBackend ->
   AgentGateway -> accepted/rejected`` wiring with a fake
   transport/artifact/schema/evidence/validator/clock where the
   accepted bundle's output bytes are the fake transport-staged
   ``tmp_path`` bytes independently read and hashed by the gateway;
   forged model/fallback/session evidence, stale or conflicting
   staging, auth/quota/timeout failures, and declared invalid output
   yielding closed rejection and no bundle;
8. structural AST/import tests proving isolated dependencies and no
   production IO, the exact module and package surfaces, strict record
   construction, temp-only hermetic staging (issue #181 L-008), and the
   phase workflow (focused, all-V3, characterization, Ruff, diff)
   recorded by Codex review.

No production behavior changes; production authority remains V2 until
V3-10.
"""

import ast
import dataclasses
import inspect
import json
import traceback
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

import pytest

from trader.agents import (
    OPENCLAW_AGENT_PROFILE_ID,
    OPENCLAW_MAX_ENVELOPE_BYTES,
    OPENCLAW_MAX_FALLBACK_MODELS,
    OPENCLAW_MAX_INPUT_REFS,
    OPENCLAW_MAX_RESPONSE_BYTES,
    OPENCLAW_MAX_TOOL_CAPABILITIES,
    OPENCLAW_REQUEST_SCHEMA,
    OPENCLAW_RESPONSE_SCHEMA,
    OPENCLAW_TRANSPORT_CONTRACT_VERSION,
    AgentGateway,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    GatewayReason,
    ModelIdentity,
    ModelRequest,
    OpenClawBackend,
    OpenClawBackendClock,
    OpenClawTransport,
    OpenClawTransportError,
    OpenClawTransportErrorCode,
    OpenClawTransportRequest,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    ValidationState,
    derive_openclaw_session_key,
    render_openclaw_envelope,
)
from trader.agents.gateway import ArtifactContent

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 12, 10, 0, tzinfo=UTC)
# The backend's own clock observations around the one transport call.
ATTEMPT_START = datetime(2026, 9, 12, 8, 11, tzinfo=UTC)
ATTEMPT_FINISH = datetime(2026, 9, 12, 8, 12, tzinfo=UTC)
# The gateway's independent dispatch/return observations around that.
DISPATCH = datetime(2026, 9, 12, 8, 10, tzinfo=UTC)
RETURNED = datetime(2026, 9, 12, 8, 13, tzinfo=UTC)
T3 = datetime(2026, 9, 12, 8, 14, tzinfo=UTC)
T4 = datetime(2026, 9, 12, 8, 15, tzinfo=UTC)
T5 = datetime(2026, 9, 12, 8, 16, tzinfo=UTC)
T6 = datetime(2026, 9, 12, 8, 17, tzinfo=UTC)
T7 = datetime(2026, 9, 12, 8, 18, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)
SECRET = "s3cr3t-SENTINEL-zzz"

PRIMARY = ModelIdentity(provider="openclaw", model="research-pro")
FALLBACK_MODEL = ModelIdentity(provider="openclaw", model="research-lite")
UNSANCTIONED = ModelIdentity(provider="other", model="unknown-model")
SCHEMA_NAME = "football_1x2_research"
SCHEMA_VERSION = 3
PROMPT = ArtifactRef(ref="run-42-brief", sha256="a" * 64)
PROVENANCE = ExpectedProvenance(
    invocation_id="inv-7f3a", prompt=PROMPT, code_revision="b" * 40
)
INPUT_REF = ArtifactRef(ref="run-42-input", sha256="d" * 64)

SCHEMA_BYTES = json.dumps(
    {
        "name": SCHEMA_NAME,
        "version": SCHEMA_VERSION,
        "required": ["subject_id", "schema", "evidence_time", "ranking"],
    },
    sort_keys=True,
).encode("utf-8")
SCHEMA = SchemaIdentity(
    name=SCHEMA_NAME,
    version=SCHEMA_VERSION,
    sha256=sha256(SCHEMA_BYTES).hexdigest(),
)

EXECUTION_PAIR = ["run-42-execution", "e" * 64]
OUTPUT_PAIR = ["run-42-output", "1" * 64]
PROOF_PAIR = ["run-42-proof", "2" * 64]


def _task(**overrides) -> AgentTask:
    values = dict(
        contract_version=1,
        identity=TaskIdentity("task-1", "t24_research", "cand-9"),
        model_request=ModelRequest(
            primary=PRIMARY,
            capability="deep-research",
            fallbacks=(FALLBACK_MODEL,),
        ),
        input_refs=(INPUT_REF,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        tool_policy=ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
        output_schema=SCHEMA,
        expected_provenance=PROVENANCE,
    )
    values.update(overrides)
    return AgentTask(**values)


def _response_document() -> dict:
    """One strict, fully evidenced completed primary-run receipt."""

    return {
        "schema": [OPENCLAW_RESPONSE_SCHEMA, 1],
        "task_id": "task-1",
        "invocation_id": "inv-7f3a",
        "session_key": derive_openclaw_session_key(_task()),
        "status": "completed",
        "started_at": ATTEMPT_START.isoformat(),
        "finished_at": ATTEMPT_FINISH.isoformat(),
        "requested": [PRIMARY.provider, PRIMARY.model],
        "effective": [PRIMARY.provider, PRIMARY.model],
        "fallback": {"layer": "none", "reason": None, "proof": None},
        "execution_evidence": list(EXECUTION_PAIR),
        "staging_outputs": [list(OUTPUT_PAIR)],
        "usage": {"input_tokens": 120, "output_tokens": 80},
        "validation_state": "unvalidated",
        "errors": [],
    }


def _encode(document: dict) -> bytes:
    return json.dumps(document).encode("utf-8")


class ScriptedClock:
    """Test-only deterministic clock serving a scripted read sequence."""

    def __init__(self, *reads: datetime) -> None:
        self._reads = list(reads)
        self.reads = 0

    def now(self) -> datetime:
        index = self.reads
        self.reads += 1
        if index < len(self._reads):
            return self._reads[index]
        return self._reads[-1]


class StubTransport:
    """Test-only in-memory transport recording the one exact request."""

    def __init__(self, respond: object) -> None:
        self.respond = respond
        self.calls: list[OpenClawTransportRequest] = []

    def run(self, request: OpenClawTransportRequest) -> bytes:
        self.calls.append(request)
        if isinstance(self.respond, BaseException):
            raise self.respond
        return self.respond  # type: ignore[return-value]


def _backend(
    respond: object, *, reads: tuple[datetime, ...] = ()
) -> tuple[OpenClawBackend, StubTransport]:
    transport = StubTransport(respond)
    clock = ScriptedClock(*(reads or (ATTEMPT_START, ATTEMPT_FINISH)))
    return OpenClawBackend(transport=transport, clock=clock), transport


def _run(
    respond: object,
    *,
    task: AgentTask | None = None,
    reads: tuple[datetime, ...] = (),
) -> tuple[AgentResult, StubTransport]:
    backend, transport = _backend(respond, reads=reads)
    return backend.run(task if task is not None else _task()), transport


def _internal(result: AgentResult) -> bool:
    return (
        result.status is ResultStatus.FAILED
        and result.errors == (SafeErrorCode.INTERNAL,)
        and result.validation_state is ValidationState.UNVALIDATED
        and not result.outputs
        and result.provenance is None
        and result.usage is None
        and result.fallback_evidence.layer is FallbackLayer.NONE
    )


# ----------------------------------------------------------------------
# Matrix 1: deterministic canonical rendering and session derivation.
# ----------------------------------------------------------------------


def test_envelope_matches_the_exact_schema_object() -> None:
    raw = render_openclaw_envelope(_task())
    expected = {
        "schema": [OPENCLAW_REQUEST_SCHEMA, 1],
        "agent_contract_version": 1,
        "identity": {
            "task_id": "task-1",
            "task_type": "t24_research",
            "subject_id": "cand-9",
        },
        "inputs": [["run-42-input", "d" * 64]],
        "models": {
            "primary": ["openclaw", "research-pro"],
            "capability": "deep-research",
            "fallbacks": [["openclaw", "research-lite"]],
        },
        "timing": {
            "created_at": CREATED.isoformat(),
            "decision_cutoff": CUTOFF.isoformat(),
            "deadline": DEADLINE.isoformat(),
        },
        "tools": ["read_input", "web_search"],
        "output_schema": [SCHEMA_NAME, SCHEMA_VERSION, SCHEMA.sha256],
        "provenance": {
            "invocation_id": "inv-7f3a",
            "prompt": ["run-42-brief", "a" * 64],
            "code_revision": "b" * 40,
        },
        "authority": {
            "staging_references_only": True,
            "authoritative_artifact_write": False,
            "scheduler_authority": False,
            "domain_authority": False,
            "retry_authority": False,
            "trading_authority": False,
        },
    }
    canonical = (
        json.dumps(
            expected,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
        + b"\n"
    )
    assert raw == canonical
    assert json.loads(raw) == expected
    # Compact canonical JSON: no spaces, sorted keys, trailing newline.
    assert b" " not in raw
    assert raw.endswith(b"}\n")


def test_envelope_is_ascii_escaped_and_byte_identical_for_equal_tasks() -> None:
    task = _task(
        identity=TaskIdentity("task-1", "t24_research", "cand-é")
    )
    raw = render_openclaw_envelope(task)
    assert b"\\u00e9" in raw
    assert raw.decode("utf-8").endswith("\n")
    assert render_openclaw_envelope(_task()) == render_openclaw_envelope(
        _task()
    )
    assert render_openclaw_envelope(task) == render_openclaw_envelope(
        _task(identity=TaskIdentity("task-1", "t24_research", "cand-é"))
    )


ENVELOPE_FIELD_VARIANTS = (
    ("task_id", {"identity": TaskIdentity("task-2", "t24", "cand-9")}),
    ("task_type", {"identity": TaskIdentity("task-1", "probe", "cand-9")}),
    ("subject_id", {"identity": TaskIdentity("task-1", "t24", "cand-10")}),
    (
        "primary_provider",
        {
            "model_request": ModelRequest(
                ModelIdentity("other", "research-pro"),
                "deep-research",
                (FALLBACK_MODEL,),
            )
        },
    ),
    (
        "primary_model",
        {
            "model_request": ModelRequest(
                ModelIdentity("openclaw", "research-max"),
                "deep-research",
                (FALLBACK_MODEL,),
            )
        },
    ),
    (
        "capability",
        {
            "model_request": ModelRequest(
                PRIMARY, "fast-research", (FALLBACK_MODEL,)
            )
        },
    ),
    (
        "capability_absent",
        {
            "model_request": ModelRequest(PRIMARY, None, (FALLBACK_MODEL,))
        },
    ),
    (
        "fallbacks",
        {"model_request": ModelRequest(PRIMARY, "deep-research", ())},
    ),
    (
        "input_refs",
        {"input_refs": (ArtifactRef("run-42-input-2", "d" * 64),)},
    ),
    ("created_at", {"created_at": CREATED - MICROSECOND}),
    ("decision_cutoff", {"decision_cutoff": CUTOFF - MICROSECOND}),
    ("deadline", {"deadline": DEADLINE + MICROSECOND}),
    ("tool_policy", {"tool_policy": ToolPolicy(())}),
    (
        "tool_order",
        {
            "tool_policy": ToolPolicy(
                (ToolCapability.WEB_SEARCH, ToolCapability.READ_INPUT)
            )
        },
    ),
    (
        "schema_name",
        {
            "output_schema": SchemaIdentity(
                "other_schema", SCHEMA_VERSION, SCHEMA.sha256
            )
        },
    ),
    (
        "schema_version",
        {
            "output_schema": SchemaIdentity(
                SCHEMA_NAME, SCHEMA_VERSION + 1, SCHEMA.sha256
            )
        },
    ),
    (
        "schema_digest",
        {
            "output_schema": SchemaIdentity(
                SCHEMA_NAME, SCHEMA_VERSION, "9" * 64
            )
        },
    ),
    (
        "invocation_id",
        {
            "expected_provenance": ExpectedProvenance(
                "inv-other", PROMPT, "b" * 40
            )
        },
    ),
    (
        "prompt_ref",
        {
            "expected_provenance": ExpectedProvenance(
                "inv-7f3a", ArtifactRef("run-43-brief", "a" * 64), "b" * 40
            )
        },
    ),
    (
        "prompt_digest",
        {
            "expected_provenance": ExpectedProvenance(
                "inv-7f3a", ArtifactRef("run-42-brief", "9" * 64), "b" * 40
            )
        },
    ),
    (
        "code_revision",
        {
            "expected_provenance": ExpectedProvenance(
                "inv-7f3a", PROMPT, "c" * 40
            )
        },
    ),
)


@pytest.mark.parametrize(
    "field,overrides",
    ENVELOPE_FIELD_VARIANTS,
    ids=[variant[0] for variant in ENVELOPE_FIELD_VARIANTS],
)
def test_every_task_field_mutation_changes_envelope(field, overrides) -> None:
    base = render_openclaw_envelope(_task())
    assert render_openclaw_envelope(_task(**overrides)) != base, field


def test_session_key_is_bounded_deterministic_and_invocation_scoped() -> None:
    key = derive_openclaw_session_key(_task())
    assert key.startswith("openclaw-session-")
    assert len(key) == len("openclaw-session-") + 64
    assert all(char in "0123456789abcdef" for char in key.split("-")[-1])
    assert derive_openclaw_session_key(_task()) == key
    # A new physical invocation id produces a new session key (#112).
    fresh = derive_openclaw_session_key(
        _task(
            expected_provenance=ExpectedProvenance(
                "inv-9b2c", PROMPT, "b" * 40
            )
        )
    )
    assert fresh != key
    # Every task-identity component changes the key; model choice does
    # not — the key is dispatch identity, not cognition parameters.
    for overrides in (
        {"identity": TaskIdentity("task-2", "t24", "cand-9")},
        {"identity": TaskIdentity("task-1", "probe", "cand-9")},
        {"identity": TaskIdentity("task-1", "t24", "cand-10")},
    ):
        assert derive_openclaw_session_key(_task(**overrides)) != key
    assert derive_openclaw_session_key(
        _task(
            model_request=ModelRequest(
                ModelIdentity("other", "other-model"), None, ()
            )
        )
    ) == key
    # The bounded key never contains attacker-controlled task text.
    for fragment in ("task-1", "t24", "cand-9", "inv-7f3a"):
        assert fragment not in key


def test_transport_bounds_fail_closed_before_the_transport_call() -> None:
    sixteen = tuple(
        ArtifactRef(f"run-42-input-{index}", "d" * 64)
        for index in range(OPENCLAW_MAX_INPUT_REFS)
    )
    at_limit = _task(input_refs=sixteen)
    assert len(render_openclaw_envelope(at_limit)) <= (
        OPENCLAW_MAX_ENVELOPE_BYTES
    )
    four_fallbacks = tuple(
        ModelIdentity(f"provider-{index}", "model")
        for index in range(OPENCLAW_MAX_FALLBACK_MODELS)
    )
    render_openclaw_envelope(
        _task(
            model_request=ModelRequest(PRIMARY, None, four_fallbacks)
        )
    )

    seventeen = sixteen + (ArtifactRef("run-42-input-x", "d" * 64),)
    five_fallbacks = four_fallbacks + (
        ModelIdentity("provider-x", "model"),
    )
    long = "x" * 256
    long_input_refs = tuple(
        ArtifactRef(f"{long[:-2]}{10 + index}", "d" * 64)
        for index in range(OPENCLAW_MAX_INPUT_REFS)
    )
    oversized = _task(
        identity=TaskIdentity(long, long, long),
        model_request=ModelRequest(
            ModelIdentity(long, long),
            long,
            tuple(
                ModelIdentity(f"{long[:-2]}{10 + index}", long)
                for index in range(OPENCLAW_MAX_FALLBACK_MODELS)
            ),
        ),
        input_refs=long_input_refs,
        expected_provenance=ExpectedProvenance(
            long, ArtifactRef(long, "a" * 64), "b" * 40
        ),
        output_schema=SchemaIdentity(long, SCHEMA_VERSION, "c" * 64),
    )
    with pytest.raises(
        ValueError, match="exceeds the OpenClaw transport byte limit"
    ):
        render_openclaw_envelope(oversized)
    clock = ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH)
    transport = StubTransport(_encode(_response_document()))
    backend = OpenClawBackend(transport=transport, clock=clock)
    for task in (
        _task(input_refs=seventeen),
        _task(model_request=ModelRequest(PRIMARY, None, five_fallbacks)),
        oversized,
    ):
        with pytest.raises(ValueError, match="OpenClaw transport"):
            backend.run(task)
        assert transport.calls == []
    # The bounds rejection fired after exactly one clock read, before
    # any transport call, and never rendered a rejected value.
    assert clock.reads == 3


# ----------------------------------------------------------------------
# Matrix 2: injected port signature, one call, injection failures.
# ----------------------------------------------------------------------


def test_backend_requires_explicit_injection_before_any_call() -> None:
    transport = StubTransport(_encode(_response_document()))
    clock = ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH)
    with pytest.raises(ValueError, match="transport must be injected"):
        OpenClawBackend(transport=None, clock=clock)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="clock must be injected"):
        OpenClawBackend(transport=transport, clock=None)  # type: ignore[arg-type]
    assert transport.calls == []
    assert clock.reads == 0


class _SubAgentTask(AgentTask):
    """Plain AgentTask subclass."""


def test_non_exact_task_rejected_before_dependency_calls() -> None:
    fields = {
        field: getattr(_task(), field)
        for field in (
            "contract_version",
            "identity",
            "model_request",
            "input_refs",
            "created_at",
            "decision_cutoff",
            "deadline",
            "tool_policy",
            "output_schema",
            "expected_provenance",
        )
    }
    clock = ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH)
    transport = StubTransport(_encode(_response_document()))
    backend = OpenClawBackend(transport=transport, clock=clock)
    with pytest.raises(ValueError, match="task must be an AgentTask"):
        backend.run(_SubAgentTask(**fields))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="task must be an AgentTask"):
        render_openclaw_envelope(_SubAgentTask(**fields))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="task must be an AgentTask"):
        derive_openclaw_session_key(_SubAgentTask(**fields))  # type: ignore[arg-type]
    assert clock.reads == 0
    assert transport.calls == []


def test_transport_called_exactly_once_with_the_exact_request() -> None:
    task = _task()
    result, transport = _run(_encode(_response_document()), task=task)
    assert result.status is ResultStatus.COMPLETED
    assert len(transport.calls) == 1
    request = transport.calls[0]
    assert request.transport_contract_version == 1
    assert request.agent_profile_id == "polymarket-specialist"
    assert request.task is task
    assert request.session_key == derive_openclaw_session_key(task)
    assert request.envelope == render_openclaw_envelope(task)


def test_two_interchangeable_fake_transports() -> None:
    payload = _encode(_response_document())
    results = []
    for _ in range(2):
        result, transport = _run(payload)
        results.append(result)
        assert len(transport.calls) == 1
    assert results[0] == results[1]


class _NoRunTransport:
    """Test-only fake exposing a similar-but-wrong method name."""

    def __init__(self) -> None:
        self.recovery_calls = 0

    def execute(self, request: OpenClawTransportRequest) -> bytes:
        self.recovery_calls += 1
        return b"{}"


class _NoArgumentTransport:
    """Test-only fake whose run method has the wrong arity."""

    def __init__(self) -> None:
        self.recovery_calls = 0

    def run(self) -> bytes:
        self.recovery_calls += 1
        return b"{}"


class _KwargsOnlyTransport:
    """Test-only fake whose run method accepts only keyword arguments."""

    def __init__(self) -> None:
        self.recovery_calls = 0

    def run(self, **kwargs: object) -> bytes:
        self.recovery_calls += 1
        return b"{}"


@pytest.mark.parametrize(
    "fake",
    [_NoRunTransport, _NoArgumentTransport, _KwargsOnlyTransport],
    ids=["wrong-name", "wrong-arity", "kwargs-only"],
)
def test_broken_transport_signature_fails_closed_without_recovery(fake) -> None:
    transport = fake()
    backend = OpenClawBackend(
        transport=transport,  # type: ignore[arg-type]
        clock=ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH),
    )
    result = backend.run(_task())
    assert _internal(result)
    assert getattr(transport, "recovery_calls") == 0
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH


def test_one_call_on_every_dispatch_path() -> None:
    payloads = (
        _encode(_response_document()),
        OpenClawTransportError(OpenClawTransportErrorCode.AUTH),
        RuntimeError("boom"),
        b"not-json",
        None,
    )
    for payload in payloads:
        result, transport = _run(payload)
        assert len(transport.calls) == 1
        assert result.status is not None


# ----------------------------------------------------------------------
# Matrix 3: identity echo, success shapes, forged identity.
# ----------------------------------------------------------------------


def test_primary_completed_receipt_maps_to_exact_result() -> None:
    task = _task()
    result, _ = _run(_encode(_response_document()), task=task)
    assert result.contract_version == 1
    assert result.task is task
    assert result.status is ResultStatus.COMPLETED
    assert result.validation_state is ValidationState.UNVALIDATED
    assert result.errors == ()
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert result.latency == ATTEMPT_FINISH - ATTEMPT_START
    assert result.fallback_evidence == FallbackEvidence(FallbackLayer.NONE)
    provenance = result.provenance
    assert provenance is not None
    assert provenance.expected == task.expected_provenance
    assert provenance.requested == task.model_request.primary
    assert provenance.effective == task.model_request.primary
    assert provenance.execution == ArtifactRef(*EXECUTION_PAIR)
    assert len(result.outputs) == 1
    # Outputs are pinned to the task's own schema, never the transport's.
    assert result.outputs[0].schema is task.output_schema
    assert result.outputs[0].artifact == ArtifactRef(*OUTPUT_PAIR)
    usage = result.usage
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens) == (120, 80)
    assert usage.total_tokens == 200


def test_allowed_native_fallback_receipt_maps_to_exact_result() -> None:
    task = _task()
    document = _response_document()
    document["effective"] = [FALLBACK_MODEL.provider, FALLBACK_MODEL.model]
    document["fallback"] = {
        "layer": "native_provider",
        "reason": "timeout",
        "proof": list(PROOF_PAIR),
    }
    result, _ = _run(_encode(document), task=task)
    assert result.status is ResultStatus.COMPLETED
    assert result.fallback_evidence == FallbackEvidence(
        FallbackLayer.NATIVE_PROVIDER,
        FallbackReason.TIMEOUT,
        ArtifactRef(*PROOF_PAIR),
    )
    provenance = result.provenance
    assert provenance is not None
    assert provenance.effective == FALLBACK_MODEL
    assert provenance.requested == PRIMARY


IDENTITY_DEFECTS = (
    ("schema_name", {"schema": ["v3.agent.openclaw-response.v2", 1]}),
    ("schema_version", {"schema": [OPENCLAW_RESPONSE_SCHEMA, 2]}),
    (
        "schema_bool_version",
        {"schema": [OPENCLAW_RESPONSE_SCHEMA, True]},
    ),
    ("schema_string", {"schema": OPENCLAW_RESPONSE_SCHEMA}),
    ("task_id", {"task_id": "task-2"}),
    ("task_id_int", {"task_id": 1}),
    ("invocation_id", {"invocation_id": "inv-other"}),
    (
        "session_key",
        {"session_key": "openclaw-session-" + "9" * 64},
    ),
    (
        "session_key_prefix_only",
        {"session_key": "openclaw-session"},
    ),
    (
        "requested_provider",
        {"requested": ["other", "research-pro"]},
    ),
    ("requested_model", {"requested": ["openclaw", "research-max"]}),
    ("requested_string", {"requested": "openclaw/research-pro"}),
)


@pytest.mark.parametrize(
    "label,overrides",
    IDENTITY_DEFECTS,
    ids=[defect[0] for defect in IDENTITY_DEFECTS],
)
def test_identity_echo_defects_fail_closed(label, overrides) -> None:
    document = _response_document()
    document.update(overrides)
    result, _ = _run(_encode(document))
    assert _internal(result), label


FORGED_MODEL_DEFECTS = (
    (
        "unsanctioned_effective",
        {"effective": [UNSANCTIONED.provider, UNSANCTIONED.model]},
    ),
    (
        "fallback_model_without_layer",
        {"effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model]},
    ),
    (
        "primary_effective_with_native_layer",
        {
            "effective": [PRIMARY.provider, PRIMARY.model],
            "fallback": {
                "layer": "native_provider",
                "reason": "timeout",
                "proof": list(PROOF_PAIR),
            },
        },
    ),
    (
        "effective_without_execution",
        {"execution_evidence": None, "usage": None},
    ),
    (
        "execution_without_effective",
        {"effective": None, "usage": None},
    ),
    (
        "completed_without_provenance",
        {
            "effective": None,
            "execution_evidence": None,
            "usage": None,
        },
    ),
    ("effective_short", {"effective": ["openclaw"]}),
    ("effective_bool", {"effective": [True, "research-pro"]}),
)


@pytest.mark.parametrize(
    "label,overrides",
    FORGED_MODEL_DEFECTS,
    ids=[defect[0] for defect in FORGED_MODEL_DEFECTS],
)
def test_forged_model_or_provenance_fails_closed(label, overrides) -> None:
    document = _response_document()
    document.update(overrides)
    result, _ = _run(_encode(document))
    assert _internal(result), label


FALLBACK_DEFECTS = (
    (
        "semantic_retry_layer",
        {
            "fallback": {
                "layer": "semantic_retry",
                "reason": "invalid_artifact",
                "proof": list(PROOF_PAIR),
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "none_with_reason",
        {"fallback": {"layer": "none", "reason": "timeout", "proof": None}},
    ),
    (
        "none_with_proof",
        {
            "fallback": {
                "layer": "none",
                "reason": None,
                "proof": list(PROOF_PAIR),
            }
        },
    ),
    (
        "native_without_reason",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": None,
                "proof": list(PROOF_PAIR),
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "native_without_proof",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": "timeout",
                "proof": None,
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "native_invalid_artifact_reason",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": "invalid_artifact",
                "proof": list(PROOF_PAIR),
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "native_rate_limit_reason",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": "rate_limit",
                "proof": list(PROOF_PAIR),
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "native_billing_reason",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": "billing",
                "proof": list(PROOF_PAIR),
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "native_unknown_reason",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": "crash",
                "proof": list(PROOF_PAIR),
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "execution_proof_digest_conflict",
        {
            "fallback": {
                "layer": "native_provider",
                "reason": "quota",
                "proof": ["run-42-execution", "9" * 64],
            },
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
        },
    ),
    (
        "layer_unknown",
        {"fallback": {"layer": "provider", "reason": None, "proof": None}},
    ),
    (
        "layer_case",
        {"fallback": {"layer": "None", "reason": None, "proof": None}},
    ),
    ("fallback_container", {"fallback": ["none"]}),
)


@pytest.mark.parametrize(
    "label,overrides",
    FALLBACK_DEFECTS,
    ids=[defect[0] for defect in FALLBACK_DEFECTS],
)
def test_fallback_defects_fail_closed(label, overrides) -> None:
    document = _response_document()
    document.update(overrides)
    result, _ = _run(_encode(document))
    assert _internal(result), label


# ----------------------------------------------------------------------
# Matrix 4: typed transport failures and exception discipline.
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "code,status,errors",
    (
        (
            OpenClawTransportErrorCode.PROVIDER,
            ResultStatus.FAILED,
            (SafeErrorCode.PROVIDER,),
        ),
        (
            OpenClawTransportErrorCode.AUTH,
            ResultStatus.FAILED,
            (SafeErrorCode.AUTH,),
        ),
        (
            OpenClawTransportErrorCode.QUOTA,
            ResultStatus.FAILED,
            (SafeErrorCode.QUOTA,),
        ),
        (
            OpenClawTransportErrorCode.TIMEOUT,
            ResultStatus.TIMED_OUT,
            (SafeErrorCode.TIMEOUT,),
        ),
        (
            OpenClawTransportErrorCode.CANCELLED,
            ResultStatus.CANCELLED,
            (SafeErrorCode.CANCELLED,),
        ),
    ),
    ids=[code.name for code in OpenClawTransportErrorCode],
)
def test_typed_transport_errors_map_to_closed_results(
    code, status, errors
) -> None:
    result, transport = _run(OpenClawTransportError(code))
    assert result.status is status
    assert result.errors == errors
    assert len(transport.calls) == 1
    # The typed path carries a real observed attempt interval.
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert result.started_at < result.finished_at
    assert result.outputs == ()
    assert result.provenance is None


def test_arbitrary_exception_maps_to_internal_without_leakage() -> None:
    result, _ = _run(RuntimeError(f"transport {SECRET}"))
    assert _internal(result)
    assert SECRET not in repr(result)
    assert SECRET not in str(result)


class _LeakyTransportError(OpenClawTransportError):
    """Test-only subclass smuggling payload text into its args."""

    def __init__(self, code: OpenClawTransportErrorCode) -> None:
        super().__init__(code)
        self.args = (f"provider body {SECRET}",)


def test_transport_error_payload_text_never_travels() -> None:
    # A subclass is an arbitrary transport failure even with a valid
    # closed code: it maps to internal, never typed classification.
    result, transport = _run(
        _LeakyTransportError(OpenClawTransportErrorCode.AUTH)
    )
    assert _internal(result)
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert len(transport.calls) == 1
    assert SECRET not in repr(result)
    assert SECRET not in str(result)


class _PlainSubclassTransportError(OpenClawTransportError):
    """Plain typed-looking subclass carrying a valid closed code."""


class _AdversarialCode:
    """Test-only fake code value leaking a secret through any use."""

    def __hash__(self) -> int:
        raise RuntimeError(f"error-code {SECRET}")

    def __eq__(self, other: object) -> bool:
        raise RuntimeError(f"error-code {SECRET}")

    def __str__(self) -> str:
        raise RuntimeError(f"error-code {SECRET}")

    __repr__ = __str__


def test_transport_error_subclass_with_valid_code_maps_internal() -> None:
    result, transport = _run(
        _PlainSubclassTransportError(OpenClawTransportErrorCode.AUTH)
    )
    assert _internal(result)
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert len(transport.calls) == 1


def test_mutated_transport_error_code_fails_closed_without_use() -> None:
    error = OpenClawTransportError(OpenClawTransportErrorCode.AUTH)
    error.code = _AdversarialCode()  # type: ignore[assignment]
    result, transport = _run(error)
    # The untrusted code is never hashed, compared, or rendered.
    assert _internal(result)
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert len(transport.calls) == 1
    assert SECRET not in repr(result)
    assert SECRET not in str(result)


def test_foreign_or_absent_transport_error_code_maps_internal() -> None:
    string_coded = OpenClawTransportError(OpenClawTransportErrorCode.QUOTA)
    string_coded.code = "auth"  # type: ignore[assignment]
    assert _internal(_run(string_coded)[0])

    absent = OpenClawTransportError(OpenClawTransportErrorCode.TIMEOUT)
    del absent.code
    result, transport = _run(absent)
    assert _internal(result)
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert len(transport.calls) == 1


def test_base_exception_propagates_with_no_result() -> None:
    clock = ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH)
    transport = StubTransport(KeyboardInterrupt(f"stop {SECRET}"))
    backend = OpenClawBackend(transport=transport, clock=clock)
    with pytest.raises(KeyboardInterrupt):
        backend.run(_task())
    assert len(transport.calls) == 1
    assert clock.reads == 1


def test_bad_clock_reads_raise_fixed_safe_value_error() -> None:
    class _NaiveClock:
        def now(self) -> datetime:
            return datetime(2026, 9, 12, 8, 11)

    class _TextClock:
        def now(self) -> datetime:
            return "2026-09-12T08:11:00+00:00"  # type: ignore[return-value]

    class _OffsetClock:
        def now(self) -> datetime:
            return datetime(
                2026, 9, 12, 8, 11, tzinfo=timezone(timedelta(hours=8))
            )

    class _BackwardClock(ScriptedClock):
        def __init__(self) -> None:
            super().__init__(ATTEMPT_START, ATTEMPT_START - MICROSECOND)

    payload = _encode(_response_document())
    for clock in (_NaiveClock(), _TextClock(), _OffsetClock()):
        transport = StubTransport(payload)
        backend = OpenClawBackend(transport=transport, clock=clock)  # type: ignore[arg-type]
        with pytest.raises(
            ValueError, match="clock must return a UTC-aware datetime"
        ):
            backend.run(_task())
        assert transport.calls == []
    backward_transport = StubTransport(payload)
    backward = OpenClawBackend(
        transport=backward_transport, clock=_BackwardClock()
    )
    with pytest.raises(ValueError, match="clock reads must not move"):
        backward.run(_task())
    assert len(backward_transport.calls) == 1


class ExplodingClock:
    """Test-only clock port whose reads raise a secret-bearing error."""

    def __init__(self, fail_from_read: int) -> None:
        self.fail_from_read = fail_from_read
        self.reads = 0

    def now(self) -> datetime:
        self.reads += 1
        if self.reads >= self.fail_from_read:
            raise RuntimeError(f"clock {SECRET}")
        return ATTEMPT_START


def _assert_fixed_safe_value_error(excinfo) -> None:
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert SECRET not in str(excinfo.value)
    assert SECRET not in rendered
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_clock_port_exception_becomes_one_fixed_safe_value_error() -> None:
    payload = _encode(_response_document())
    # The initial read: the transport is never called.
    clock = ExplodingClock(fail_from_read=1)
    transport = StubTransport(payload)
    backend = OpenClawBackend(transport=transport, clock=clock)
    with pytest.raises(
        ValueError, match="clock read must not raise"
    ) as excinfo:
        backend.run(_task())
    _assert_fixed_safe_value_error(excinfo)
    assert clock.reads == 1
    assert transport.calls == []
    # The post-call read after a valid payload: exactly one transport
    # call happened before the failure.
    clock = ExplodingClock(fail_from_read=2)
    transport = StubTransport(payload)
    backend = OpenClawBackend(transport=transport, clock=clock)
    with pytest.raises(
        ValueError, match="clock read must not raise"
    ) as excinfo:
        backend.run(_task())
    _assert_fixed_safe_value_error(excinfo)
    assert clock.reads == 2
    assert len(transport.calls) == 1


def test_post_call_clock_exception_over_secret_transport_exception() -> None:
    # The second read fails while a secret-bearing transport exception
    # is the active handler context: the one fixed safe ValueError
    # suppresses that context and leaks neither payload.
    clock = ExplodingClock(fail_from_read=2)
    secret_error = RuntimeError(f"transport {SECRET}")
    transport = StubTransport(secret_error)
    backend = OpenClawBackend(transport=transport, clock=clock)
    with pytest.raises(
        ValueError, match="clock read must not raise"
    ) as excinfo:
        backend.run(_task())
    _assert_fixed_safe_value_error(excinfo)
    # The secret-bearing transport exception is genuinely active in the
    # suppressed context chain (clock error -> transport error) but is
    # never rendered by the one fixed safe rejection.
    context = excinfo.value.__context__
    assert context is not None
    assert context.__context__ is secret_error
    assert clock.reads == 2
    assert len(transport.calls) == 1


def test_clock_base_exception_propagates_untouched() -> None:
    class _InterruptingClock:
        def now(self) -> datetime:
            raise KeyboardInterrupt(f"stop {SECRET}")

    transport = StubTransport(_encode(_response_document()))
    backend = OpenClawBackend(
        transport=transport, clock=_InterruptingClock()  # type: ignore[arg-type]
    )
    with pytest.raises(KeyboardInterrupt):
        backend.run(_task())
    assert transport.calls == []


@pytest.mark.parametrize(
    "first_read", [DEADLINE, DEADLINE + MICROSECOND]
)
def test_dispatch_read_at_or_after_deadline_fails_before_call(
    first_read,
) -> None:
    clock = ScriptedClock(first_read, ATTEMPT_FINISH)
    transport = StubTransport(_encode(_response_document()))
    backend = OpenClawBackend(transport=transport, clock=clock)
    with pytest.raises(
        ValueError, match="dispatch clock read must precede the task"
    ):
        backend.run(_task())
    assert transport.calls == []


def test_rejection_rendering_is_secret_safe() -> None:
    backend, _ = _backend(_encode(_response_document()))

    class _PayloadError(Exception):
        pass

    try:
        raise _PayloadError(SECRET)
    except _PayloadError:
        with pytest.raises(ValueError) as excinfo:
            backend.run(f"{SECRET}-task")  # type: ignore[arg-type]

    message = str(excinfo.value)
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert SECRET not in message
    assert SECRET not in rendered
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


# ----------------------------------------------------------------------
# Matrix 5: the strict response codec.
# ----------------------------------------------------------------------


class _SubBytes(bytes):
    """bytes subclass."""


RAW_DEFECTS = (
    ("str", "response"),
    ("bytearray", bytearray(b"{}")),
    ("memoryview", memoryview(b"{}")),
    ("int", 42),
    ("none", None),
    ("bytes_subclass", _SubBytes(b"{}")),
    ("empty", b""),
    ("oversized", b" " * (OPENCLAW_MAX_RESPONSE_BYTES + 1)),
    ("invalid_utf8", b"\xff\xfe{}"),
    ("truncated_json", b"{"),
    ("array_root", b"[]"),
    ("string_root", b'"completed"'),
    ("number_root", b"42"),
    ("boolean_root", b"true"),
    ("null_root", b"null"),
)


@pytest.mark.parametrize(
    "label,payload",
    RAW_DEFECTS,
    ids=[defect[0] for defect in RAW_DEFECTS],
)
def test_malformed_raw_payloads_fail_closed(label, payload) -> None:
    result, _ = _run(payload)
    assert _internal(result), label


def test_duplicate_keys_and_noncanonical_numbers_fail_closed() -> None:
    duplicated = _encode(_response_document())
    duplicated = duplicated[:-1] + b', "task_id": "task-1"}'
    result, _ = _run(duplicated)
    assert _internal(result)

    with_nan = _encode(_response_document()).replace(
        b'"input_tokens": 120', b'"input_tokens": NaN'
    )
    assert b"NaN" in with_nan
    result, _ = _run(with_nan)
    assert _internal(result)


RESPONSE_KEYS = (
    "schema",
    "task_id",
    "invocation_id",
    "session_key",
    "status",
    "started_at",
    "finished_at",
    "requested",
    "effective",
    "fallback",
    "execution_evidence",
    "staging_outputs",
    "usage",
    "validation_state",
    "errors",
)


@pytest.mark.parametrize("key", RESPONSE_KEYS)
def test_missing_response_keys_fail_closed(key) -> None:
    document = _response_document()
    del document[key]
    result, _ = _run(_encode(document))
    assert _internal(result), key


def test_unknown_response_keys_fail_closed_at_every_level() -> None:
    document = _response_document()
    document["unexpected"] = 1
    assert _internal(_run(_encode(document))[0])

    document = _response_document()
    document["fallback"]["unexpected"] = 1
    assert _internal(_run(_encode(document))[0])

    document = _response_document()
    document["usage"]["unexpected"] = 1
    assert _internal(_run(_encode(document))[0])


TIMESTAMP_DEFECTS = (
    ("naive", "2026-09-12T08:11:00"),
    ("zulu", "2026-09-12T08:11:00Z"),
    ("nonzero_offset", "2026-09-12T16:11:00+08:00"),
    ("garbage", "yesterday"),
    ("int", 1),
    ("space_separator", "2026-09-12 08:11:00+00:00"),
)


@pytest.mark.parametrize("key", ("started_at", "finished_at"))
@pytest.mark.parametrize(
    "label,value",
    TIMESTAMP_DEFECTS,
    ids=[defect[0] for defect in TIMESTAMP_DEFECTS],
)
def test_noncanonical_timestamps_fail_closed(label, value, key) -> None:
    document = _response_document()
    document[key] = value
    assert _internal(_run(_encode(document))[0]), label


RECEIPT_INTERVAL_DEFECTS = (
    (
        "reversed",
        {
            "started_at": ATTEMPT_FINISH.isoformat(),
            "finished_at": ATTEMPT_START.isoformat(),
        },
    ),
    (
        "reversed_inside_interval",
        {
            "started_at": (ATTEMPT_FINISH - MICROSECOND).isoformat(),
            "finished_at": (ATTEMPT_START + MICROSECOND).isoformat(),
        },
    ),
    (
        "started_before_observation",
        {"started_at": (ATTEMPT_START - MICROSECOND).isoformat()},
    ),
    (
        "finished_before_observation",
        {
            "started_at": (ATTEMPT_START - 2 * MICROSECOND).isoformat(),
            "finished_at": (ATTEMPT_START - MICROSECOND).isoformat(),
        },
    ),
    (
        "finished_after_observation",
        {"finished_at": (ATTEMPT_FINISH + MICROSECOND).isoformat()},
    ),
    (
        "started_after_observation",
        {
            "started_at": (ATTEMPT_FINISH + MICROSECOND).isoformat(),
            "finished_at": (ATTEMPT_FINISH + 2 * MICROSECOND).isoformat(),
        },
    ),
)


@pytest.mark.parametrize(
    "label,overrides",
    RECEIPT_INTERVAL_DEFECTS,
    ids=[defect[0] for defect in RECEIPT_INTERVAL_DEFECTS],
)
def test_receipt_times_outside_the_observed_interval_fail_closed(
    label, overrides
) -> None:
    document = _response_document()
    document.update(overrides)
    result, transport = _run(_encode(document))
    # An out-of-interval claim is an ordinary decode defect: the safe
    # failure still reports the trusted observed attempt interval.
    assert _internal(result), label
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH
    assert len(transport.calls) == 1


def test_narrower_receipt_interval_is_preserved_into_the_result() -> None:
    inner_start = ATTEMPT_START + MICROSECOND
    inner_finish = ATTEMPT_FINISH - MICROSECOND
    document = _response_document()
    document["started_at"] = inner_start.isoformat()
    document["finished_at"] = inner_finish.isoformat()
    result, _ = _run(_encode(document))
    assert result.status is ResultStatus.COMPLETED
    assert result.started_at == inner_start
    assert result.finished_at == inner_finish
    assert result.latency == inner_finish - inner_start
    # The inclusive boundary itself — the observed interval — is valid.
    boundary = _response_document()
    boundary["started_at"] = ATTEMPT_START.isoformat()
    boundary["finished_at"] = ATTEMPT_FINISH.isoformat()
    result, _ = _run(_encode(boundary))
    assert result.status is ResultStatus.COMPLETED
    assert result.started_at == ATTEMPT_START
    assert result.finished_at == ATTEMPT_FINISH


STAGING_DEFECTS = (
    ("completed_without_staging", {"staging_outputs": []}),
    (
        "failed_with_staging",
        {
            "status": "failed",
            "errors": ["provider"],
            "staging_outputs": [list(OUTPUT_PAIR)],
        },
    ),
    (
        "duplicate_staging_refs",
        {
            "staging_outputs": [
                list(OUTPUT_PAIR),
                ["run-42-output", "2" * 64],
            ]
        },
    ),
    (
        "staging_reuses_execution_role",
        {"staging_outputs": [list(EXECUTION_PAIR)]},
    ),
    (
        "staging_reuses_proof_role",
        {
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
            "fallback": {
                "layer": "native_provider",
                "reason": "timeout",
                "proof": list(PROOF_PAIR),
            },
            "staging_outputs": [list(PROOF_PAIR)],
        },
    ),
    ("staging_not_list", {"staging_outputs": {"run-42-output": "1" * 64}}),
    ("staging_item_string", {"staging_outputs": ["run-42-output"]}),
    (
        "staging_item_triple",
        {"staging_outputs": [["run-42-output", "1" * 64, "x"]]},
    ),
    (
        "uppercase_digest",
        {"staging_outputs": [["run-42-output", "1" * 63 + "F"]]},
    ),
    ("short_digest", {"staging_outputs": [["run-42-output", "1" * 63]]}),
    ("ref_with_space", {"staging_outputs": [["run 42", "1" * 64]]}),
    ("execution_uppercase", {"execution_evidence": ["run-42-exec", "E" * 64]}),
)


@pytest.mark.parametrize(
    "label,overrides",
    STAGING_DEFECTS,
    ids=[defect[0] for defect in STAGING_DEFECTS],
)
def test_staging_ref_defects_fail_closed(label, overrides) -> None:
    document = _response_document()
    document.update(overrides)
    assert _internal(_run(_encode(document))[0]), label


USAGE_DEFECTS = (
    ("negative", {"usage": {"input_tokens": -1, "output_tokens": 0}}),
    ("bool_input", {"usage": {"input_tokens": True, "output_tokens": 0}}),
    ("bool_output", {"usage": {"input_tokens": 1, "output_tokens": False}}),
    (
        "string_tokens",
        {"usage": {"input_tokens": "120", "output_tokens": 0}},
    ),
    (
        "float_tokens",
        {"usage": {"input_tokens": 1.5, "output_tokens": 0}},
    ),
    (
        "missing_output_tokens",
        {"usage": {"input_tokens": 1}},
    ),
    (
        "usage_without_provenance",
        {
            "status": "failed",
            "errors": ["provider"],
            "effective": None,
            "execution_evidence": None,
            "staging_outputs": [],
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    ),
)


@pytest.mark.parametrize(
    "label,overrides",
    USAGE_DEFECTS,
    ids=[defect[0] for defect in USAGE_DEFECTS],
)
def test_usage_defects_fail_closed(label, overrides) -> None:
    document = _response_document()
    document.update(overrides)
    assert _internal(_run(_encode(document))[0]), label


ERROR_SHAPE_DEFECTS = (
    ("unvalidated_with_errors", {"errors": ["provider"]}),
    (
        "valid_with_errors",
        {"validation_state": "valid", "errors": ["provider"]},
    ),
    ("invalid_without_error", {"validation_state": "invalid"}),
    (
        "invalid_with_two_errors",
        {"validation_state": "invalid", "errors": ["invalid_output", "auth"]},
    ),
    (
        "failed_without_errors",
        {"status": "failed", "errors": [], "staging_outputs": []},
    ),
    (
        "failed_with_timeout_error",
        {"status": "failed", "errors": ["timeout"], "staging_outputs": []},
    ),
    (
        "failed_with_cancelled_error",
        {"status": "failed", "errors": ["cancelled"], "staging_outputs": []},
    ),
    (
        "failed_with_invalid_output_error",
        {
            "status": "failed",
            "errors": ["invalid_output"],
            "staging_outputs": [],
        },
    ),
    (
        "failed_declaring_valid",
        {
            "status": "failed",
            "errors": ["provider"],
            "validation_state": "valid",
            "staging_outputs": [],
        },
    ),
    (
        "timed_out_with_extra_error",
        {
            "status": "timed_out",
            "errors": ["timeout", "provider"],
            "staging_outputs": [],
        },
    ),
    (
        "timed_out_without_error",
        {"status": "timed_out", "errors": [], "staging_outputs": []},
    ),
    (
        "cancelled_with_wrong_error",
        {"status": "cancelled", "errors": ["provider"], "staging_outputs": []},
    ),
    (
        "duplicate_errors",
        {
            "status": "failed",
            "errors": ["provider", "provider"],
            "staging_outputs": [],
        },
    ),
    (
        "unknown_error_code",
        {"status": "failed", "errors": ["crash"], "staging_outputs": []},
    ),
    ("int_error_code", {"status": "failed", "errors": [1], "staging_outputs": []}),
    (
        "errors_string",
        {"status": "failed", "errors": "provider", "staging_outputs": []},
    ),
    ("validation_state_unknown", {"validation_state": "checked"}),
    ("status_unknown", {"status": "ok"}),
    ("status_case", {"status": "COMPLETED"}),
    ("status_int", {"status": 1}),
)


@pytest.mark.parametrize(
    "label,overrides",
    ERROR_SHAPE_DEFECTS,
    ids=[defect[0] for defect in ERROR_SHAPE_DEFECTS],
)
def test_status_and_error_shape_defects_fail_closed(label, overrides) -> None:
    document = _response_document()
    document.update(overrides)
    assert _internal(_run(_encode(document))[0]), label


def test_accepted_non_completed_shapes_map_exactly() -> None:
    # A failed attempt may carry multiple closed machine-readable
    # errors and even an explicitly evidenced native fallback.
    document = _response_document()
    document.update(
        {
            "status": "failed",
            "errors": ["provider", "auth"],
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
            "fallback": {
                "layer": "native_provider",
                "reason": "provider",
                "proof": list(PROOF_PAIR),
            },
            "staging_outputs": [],
        }
    )
    result, _ = _run(_encode(document))
    assert result.status is ResultStatus.FAILED
    assert result.errors == (SafeErrorCode.PROVIDER, SafeErrorCode.AUTH)
    assert result.fallback_evidence == FallbackEvidence(
        FallbackLayer.NATIVE_PROVIDER,
        FallbackReason.PROVIDER,
        ArtifactRef(*PROOF_PAIR),
    )
    assert result.provenance is not None
    assert result.outputs == ()

    cancelled = _response_document()
    cancelled.update(
        {
            "status": "cancelled",
            "errors": ["cancelled"],
            "effective": None,
            "execution_evidence": None,
            "staging_outputs": [],
            "usage": None,
        }
    )
    result, _ = _run(_encode(cancelled))
    assert result.status is ResultStatus.CANCELLED
    assert result.errors == (SafeErrorCode.CANCELLED,)

    zero_usage = _response_document()
    zero_usage["usage"] = {"input_tokens": 0, "output_tokens": 0}
    result, _ = _run(_encode(zero_usage))
    assert result.usage is not None
    assert result.usage.total_tokens == 0

    # The execution and fallback proof may share one opaque ref when
    # the digest agrees; only a conflicting digest rejects.
    shared = _response_document()
    shared.update(
        {
            "effective": [FALLBACK_MODEL.provider, FALLBACK_MODEL.model],
            "fallback": {
                "layer": "native_provider",
                "reason": "quota",
                "proof": list(EXECUTION_PAIR),
            },
        }
    )
    result, _ = _run(_encode(shared))
    assert result.status is ResultStatus.COMPLETED
    assert result.provenance is not None
    assert result.provenance.execution == result.fallback_evidence.proof


def test_completed_validation_states_map_exactly() -> None:
    valid = _response_document()
    valid["validation_state"] = "valid"
    result, _ = _run(_encode(valid))
    assert result.validation_state is ValidationState.VALID
    assert result.errors == ()

    invalid = _response_document()
    invalid["validation_state"] = "invalid"
    invalid["errors"] = ["invalid_output"]
    result, _ = _run(_encode(invalid))
    assert result.validation_state is ValidationState.INVALID
    assert result.errors == (SafeErrorCode.INVALID_OUTPUT,)


# ----------------------------------------------------------------------
# Matrix 6/7: the hermetic AgentTask -> OpenClawBackend -> AgentGateway
# vertical over tmp_path-staged fake transport bytes.
# ----------------------------------------------------------------------


class StagingTransport:
    """Test-only fake OpenClaw staging hermetic artifacts under tmp_path."""

    def __init__(
        self,
        root: Path,
        *,
        fallback: bool = False,
        validation_state: str = "unvalidated",
        session_override: str | None = None,
        stale_invocation: bool = False,
        lying_proof: bool = False,
    ) -> None:
        self.root = root
        self.fallback = fallback
        self.validation_state = validation_state
        self.session_override = session_override
        self.stale_invocation = stale_invocation
        self.lying_proof = lying_proof
        self.calls: list[OpenClawTransportRequest] = []
        self.touched: list[Path] = []

    def _stage(self, ref_id: str, content: bytes) -> ArtifactRef:
        path = self.root / f"{ref_id}.json"
        self.touched.append(path)
        path.write_bytes(content)
        return ArtifactRef(ref_id, sha256(content).hexdigest())

    def run(self, request: OpenClawTransportRequest) -> bytes:
        self.calls.append(request)
        task = request.task
        output_content = json.dumps(
            {
                "subject_id": task.identity.subject_id,
                "schema": [
                    task.output_schema.name,
                    task.output_schema.version,
                ],
                "evidence_time": task.decision_cutoff.isoformat(),
                "ranking": {"home": 0.5, "draw": 0.3, "away": 0.2},
            },
            sort_keys=True,
        ).encode("utf-8")
        output_ref = self._stage("run-42-output", output_content)
        if self.fallback:
            effective = task.model_request.fallbacks[0]
        else:
            effective = task.model_request.primary
        execution_content = json.dumps(
            {
                "invocation_id": (
                    "inv-other" if self.stale_invocation
                    else task.expected_provenance.invocation_id
                ),
                "prompt_sha256": task.expected_provenance.prompt.sha256,
                "code_revision": task.expected_provenance.code_revision,
                "requested": [
                    task.model_request.primary.provider,
                    task.model_request.primary.model,
                ],
                "effective": [effective.provider, effective.model],
                "started_at": ATTEMPT_START.isoformat(),
                "finished_at": ATTEMPT_FINISH.isoformat(),
                "output_bindings": [
                    [output_ref.ref, output_ref.sha256]
                ],
            },
            sort_keys=True,
        ).encode("utf-8")
        execution_ref = self._stage("run-42-execution", execution_content)
        proof_ref = None
        fallback_object = {"layer": "none", "reason": None, "proof": None}
        if self.fallback:
            proof_layer = (
                "semantic_retry" if self.lying_proof else "native_provider"
            )
            proof_content = json.dumps(
                {"layer": proof_layer, "reason": "timeout"},
                sort_keys=True,
            ).encode("utf-8")
            proof_ref = self._stage("run-42-proof", proof_content)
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
            "started_at": ATTEMPT_START.isoformat(),
            "finished_at": ATTEMPT_FINISH.isoformat(),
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


class TmpPathArtifactSource:
    """Test-only trusted source resolving refs to tmp_path files."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.read_log: list[str] = []
        self.override: dict[str, bytes] = {}

    def read(self, ref: ArtifactRef) -> bytes:
        self.read_log.append(ref.ref)
        if ref.ref in self.override:
            return self.override[ref.ref]
        return (self.root / f"{ref.ref}.json").read_bytes()


class FakeSchemaSource:
    """Test-only schema registry binding exact (name, version) pairs."""

    def __init__(self, registry: dict) -> None:
        self._registry = dict(registry)
        self.reads = 0

    def read(self, schema: SchemaIdentity) -> bytes:
        self.reads += 1
        return self._registry[(schema.name, schema.version)]


class HermeticVerifier:
    """Test-only trusted port: authenticates execution/fallback JSON."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def verify(
        self,
        task: AgentTask,
        result: AgentResult,
        execution: bytes,
        fallback: bytes | None,
    ) -> bool:
        self.calls.append((task, result, execution, fallback))
        try:
            record = json.loads(execution.decode("utf-8"))
        except Exception:
            return False
        expected = task.expected_provenance
        if result.task != task:
            return False
        checks = (
            record.get("invocation_id") == expected.invocation_id,
            record.get("prompt_sha256") == expected.prompt.sha256,
            record.get("code_revision") == expected.code_revision,
            record.get("requested")
            == [
                task.model_request.primary.provider,
                task.model_request.primary.model,
            ],
            record.get("effective")
            == [
                result.provenance.effective.provider,
                result.provenance.effective.model,
            ],
            record.get("started_at") == result.started_at.isoformat(),
            record.get("finished_at") == result.finished_at.isoformat(),
            record.get("output_bindings")
            == [
                [output.artifact.ref, output.artifact.sha256]
                for output in result.outputs
            ],
        )
        if not all(checks):
            return False
        layer = result.fallback_evidence.layer
        if layer is FallbackLayer.NONE:
            return fallback is None and "fallback" not in record
        if not isinstance(fallback, bytes):
            return False
        try:
            proof = json.loads(fallback.decode("utf-8"))
        except Exception:
            return False
        return (
            proof.get("layer") == layer.value
            and proof.get("reason") == result.fallback_evidence.reason.value
        )


class HermeticValidator:
    """Test-only trusted port: schema/subject/cutoff validation."""

    def __init__(self, known: frozenset[str]) -> None:
        self._known = known
        self.calls: list[tuple] = []

    def validate(
        self,
        task: AgentTask,
        schema: bytes,
        outputs: tuple[ArtifactContent, ...],
    ) -> bool:
        self.calls.append((task, schema, outputs))
        try:
            descriptor = json.loads(schema.decode("utf-8"))
        except Exception:
            return False
        if descriptor.get("name") not in self._known:
            return False
        if descriptor.get("version") != task.output_schema.version:
            return False
        for content in outputs:
            try:
                payload = json.loads(content.content.decode("utf-8"))
            except Exception:
                return False
            for key in descriptor.get("required", ()):
                if key not in payload:
                    return False
            if payload.get("subject_id") != task.identity.subject_id:
                return False
            if payload.get("schema") != [
                task.output_schema.name,
                task.output_schema.version,
            ]:
                return False
            try:
                evidence_time = datetime.fromisoformat(payload["evidence_time"])
            except Exception:
                return False
            if evidence_time > task.decision_cutoff:
                return False
        return True


def _vertical(tmp_path: Path, **transport_kwargs):
    transport = StagingTransport(tmp_path, **transport_kwargs)
    backend = OpenClawBackend(
        transport=transport, clock=ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH)
    )
    artifacts = TmpPathArtifactSource(tmp_path)
    gateway = AgentGateway(
        backend=backend,
        artifacts=artifacts,
        schemas=FakeSchemaSource({(SCHEMA_NAME, SCHEMA_VERSION): SCHEMA_BYTES}),
        evidence=HermeticVerifier(),
        validator=HermeticValidator(frozenset({SCHEMA_NAME})),
        clock=ScriptedClock(DISPATCH, RETURNED, T3, T4, T5, T6, T7),
    )
    return gateway, transport, artifacts


def test_vertical_accepted_end_to_end(tmp_path: Path) -> None:
    task = _task()
    gateway, transport, artifacts = _vertical(tmp_path)

    outcome = gateway.run(task)

    assert outcome.reason is GatewayReason.ACCEPTED
    bundle = outcome.bundle
    assert bundle is not None
    assert bundle.result.task is task
    assert bundle.schema is SCHEMA_BYTES
    assert bundle.checked_at == T7
    assert len(transport.calls) == 1
    # The accepted bytes are the fake transport-staged tmp_path bytes,
    # independently read and hashed by the gateway.
    staged = (tmp_path / "run-42-output.json").read_bytes()
    assert bundle.outputs[0].content == staged
    assert sha256(staged).hexdigest() == bundle.outputs[0].ref.sha256
    assert artifacts.read_log == ["run-42-execution", "run-42-output"]
    assert gateway.clock.reads == 7


def test_vertical_native_fallback_accepted(tmp_path: Path) -> None:
    task = _task()
    gateway, transport, artifacts = _vertical(tmp_path, fallback=True)

    outcome = gateway.run(task)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert outcome.bundle is not None
    assert outcome.bundle.result.fallback_evidence.layer is (
        FallbackLayer.NATIVE_PROVIDER
    )
    assert artifacts.read_log == [
        "run-42-execution",
        "run-42-proof",
        "run-42-output",
    ]
    assert gateway.clock.reads == 8


def test_vertical_unvalidated_and_valid_take_identical_route(
    tmp_path: Path,
) -> None:
    for state in ("unvalidated", "valid"):
        gateway, _, _ = _vertical(tmp_path, validation_state=state)
        assert gateway.run(_task()).reason is GatewayReason.ACCEPTED, state
        assert len(gateway.validator.calls) == 1, state


def test_vertical_invalid_output_rejects_before_artifact_reads(
    tmp_path: Path,
) -> None:
    gateway, transport, artifacts = _vertical(
        tmp_path, validation_state="invalid"
    )
    task = _task()

    outcome = gateway.run(task)

    assert outcome.reason is GatewayReason.INVALID_OUTPUT
    assert outcome.bundle is None
    assert artifacts.read_log == []
    assert len(transport.calls) == 1


def test_vertical_forged_session_rejects_before_reads(tmp_path: Path) -> None:
    gateway, transport, artifacts = _vertical(
        tmp_path, session_override="openclaw-session-" + "9" * 64
    )

    outcome = gateway.run(_task())

    assert outcome.reason is GatewayReason.BACKEND_FAILED
    assert outcome.bundle is None
    assert artifacts.read_log == []
    assert gateway.schemas.reads == 0
    assert len(transport.calls) == 1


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
def test_vertical_typed_transport_failures_reject_closed(
    tmp_path: Path, code, reason
) -> None:
    transport = StubTransport(OpenClawTransportError(code))
    backend = OpenClawBackend(
        transport=transport, clock=ScriptedClock(ATTEMPT_START, ATTEMPT_FINISH)
    )
    artifacts = TmpPathArtifactSource(tmp_path)
    gateway = AgentGateway(
        backend=backend,
        artifacts=artifacts,
        schemas=FakeSchemaSource(
            {(SCHEMA_NAME, SCHEMA_VERSION): SCHEMA_BYTES}
        ),
        evidence=HermeticVerifier(),
        validator=HermeticValidator(frozenset({SCHEMA_NAME})),
        clock=ScriptedClock(DISPATCH, RETURNED, T3, T4, T5, T6, T7),
    )

    outcome = gateway.run(_task())

    assert outcome.reason is reason
    assert outcome.bundle is None
    assert artifacts.read_log == []
    assert len(transport.calls) == 1


def test_vertical_conflicting_staged_bytes_reject_closed(
    tmp_path: Path,
) -> None:
    gateway, transport, artifacts = _vertical(tmp_path)
    flipped = json.dumps({"subject_id": "cand-9-flipped"}).encode("utf-8")
    artifacts.override["run-42-output"] = flipped

    outcome = gateway.run(_task())

    assert outcome.reason is GatewayReason.ARTIFACT_HASH_MISMATCH
    assert outcome.bundle is None
    assert len(gateway.validator.calls) == 0
    assert len(transport.calls) == 1


def test_vertical_forged_fallback_proof_rejects_closed(tmp_path: Path) -> None:
    gateway, _, _ = _vertical(tmp_path, fallback=True, lying_proof=True)

    outcome = gateway.run(_task())

    assert outcome.reason is GatewayReason.EVIDENCE_REJECTED
    assert outcome.bundle is None


def test_vertical_stale_invocation_evidence_rejects_closed(
    tmp_path: Path,
) -> None:
    gateway, _, _ = _vertical(tmp_path, stale_invocation=True)

    outcome = gateway.run(_task())

    assert outcome.reason is GatewayReason.EVIDENCE_REJECTED
    assert outcome.bundle is None


def test_vertical_staging_stays_within_tmp_path(tmp_path: Path) -> None:
    gateway, transport, _ = _vertical(tmp_path, fallback=True)

    assert gateway.run(_task()).reason is GatewayReason.ACCEPTED

    assert transport.touched
    for path in transport.touched:
        assert path.parent == tmp_path


# ----------------------------------------------------------------------
# Matrix 8: strict records, surfaces, and structural isolation.
# ----------------------------------------------------------------------


def test_openclaw_transport_error_strict_construction() -> None:
    error = OpenClawTransportError(OpenClawTransportErrorCode.PROVIDER)
    assert error.code is OpenClawTransportErrorCode.PROVIDER
    assert str(error) == "openclaw transport failure: provider"
    for bad in (
        "provider",
        SafeErrorCode.PROVIDER,
        ResultStatus.FAILED,
        None,
        True,
    ):
        with pytest.raises(
            ValueError, match="code must be an OpenClawTransportErrorCode"
        ):
            OpenClawTransportError(bad)  # type: ignore[arg-type]


def test_openclaw_transport_request_strict_construction() -> None:
    task = _task()
    request = OpenClawTransportRequest(
        transport_contract_version=1,
        agent_profile_id=OPENCLAW_AGENT_PROFILE_ID,
        session_key=derive_openclaw_session_key(task),
        task=task,
        envelope=render_openclaw_envelope(task),
    )
    assert request.task is task
    assert request.envelope == render_openclaw_envelope(task)

    other = _task(identity=TaskIdentity("task-2", "t24", "cand-9"))
    tampered = render_openclaw_envelope(task)[:-2] + b"x}\n"
    assert tampered != request.envelope
    base = dict(
        transport_contract_version=1,
        agent_profile_id=OPENCLAW_AGENT_PROFILE_ID,
        session_key=derive_openclaw_session_key(task),
        task=task,
        envelope=render_openclaw_envelope(task),
    )
    variants = (
        ("version", {"transport_contract_version": 2}),
        ("version_bool", {"transport_contract_version": True}),
        ("version_string", {"transport_contract_version": "1"}),
        ("profile", {"agent_profile_id": "other-specialist"}),
        ("foreign_session", {
            "session_key": derive_openclaw_session_key(other),
        }),
        ("session_string", {"session_key": "openclaw-session"}),
        ("foreign_envelope", {"envelope": render_openclaw_envelope(other)}),
        ("tampered_envelope", {"envelope": tampered}),
        ("envelope_str", {"envelope": "envelope"}),
        ("envelope_bytearray", {"envelope": bytearray(request.envelope)}),
    )
    for label, overrides in variants:
        values = {**base, **overrides}
        with pytest.raises(ValueError):
            OpenClawTransportRequest(**values)
        assert label
    fields = {
        field: getattr(task, field)
        for field in (
            "contract_version",
            "identity",
            "model_request",
            "input_refs",
            "created_at",
            "decision_cutoff",
            "deadline",
            "tool_policy",
            "output_schema",
            "expected_provenance",
        )
    }
    with pytest.raises(ValueError, match="task must be an AgentTask"):
        OpenClawTransportRequest(
            **{
                **base,
                "task": _SubAgentTask(**fields),  # type: ignore[arg-type]
            }
        )
    assert not hasattr(request, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        request.envelope = b"x"  # type: ignore[misc]
    assert hash(request) == hash(
        OpenClawTransportRequest(**base)
    )


def test_backend_record_is_frozen_and_slotted() -> None:
    backend, _ = _backend(b"{}")
    assert not hasattr(backend, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        backend.transport = None  # type: ignore[misc]


def test_protocols_are_structural_typing_contracts() -> None:
    assert isinstance(StubTransport(b"{}"), OpenClawTransport)
    assert isinstance(ScriptedClock(ATTEMPT_START), OpenClawBackendClock)
    assert not isinstance(object(), OpenClawTransport)
    assert not isinstance(object(), OpenClawBackendClock)


def test_constants_and_wire_schema_names_are_exact() -> None:
    assert OPENCLAW_TRANSPORT_CONTRACT_VERSION == 1
    assert OPENCLAW_AGENT_PROFILE_ID == "polymarket-specialist"
    assert OPENCLAW_REQUEST_SCHEMA == "v3.agent.openclaw-request.v1"
    assert OPENCLAW_RESPONSE_SCHEMA == "v3.agent.openclaw-response.v1"
    assert OPENCLAW_MAX_INPUT_REFS == 16
    assert OPENCLAW_MAX_FALLBACK_MODELS == 4
    assert OPENCLAW_MAX_TOOL_CAPABILITIES == 3
    assert OPENCLAW_MAX_ENVELOPE_BYTES == 8192
    assert OPENCLAW_MAX_RESPONSE_BYTES == 65536
    assert [code.value for code in OpenClawTransportErrorCode] == [
        "provider",
        "auth",
        "quota",
        "timeout",
        "cancelled",
    ]


def test_openclaw_module_public_surface_is_exact() -> None:
    import trader.agents.backends.openclaw as module

    defined = {
        name
        for name, obj in vars(module).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None)
        == "trader.agents.backends.openclaw"
    }
    assert defined == {
        "OpenClawBackend",
        "OpenClawBackendClock",
        "OpenClawTransport",
        "OpenClawTransportError",
        "OpenClawTransportErrorCode",
        "OpenClawTransportRequest",
        "derive_openclaw_session_key",
        "render_openclaw_envelope",
    }


def test_backends_package_surface_is_exact() -> None:
    import trader.agents.backends as package

    assert sorted(package.__all__) == sorted(
        [
            "OPENCLAW_AGENT_PROFILE_ID",
            "OPENCLAW_MAX_ENVELOPE_BYTES",
            "OPENCLAW_MAX_FALLBACK_MODELS",
            "OPENCLAW_MAX_INPUT_REFS",
            "OPENCLAW_MAX_RESPONSE_BYTES",
            "OPENCLAW_MAX_TOOL_CAPABILITIES",
            # Narrow V3-04V2b extension: the route-aware binding
            # surface re-exported from openclaw_route.py.
            "OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA",
            "OPENCLAW_REQUEST_SCHEMA",
            "OPENCLAW_RESPONSE_SCHEMA",
            "OPENCLAW_ROUTE_BINDING_PROOF_KEY",
            "OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA",
            "OPENCLAW_TRANSPORT_CONTRACT_VERSION",
            "OpenClawBackend",
            "OpenClawBackendClock",
            "OpenClawRouteBoundTransport",
            "OpenClawRouteBoundTransportRequest",
            "OpenClawRuntimeProfileEvidence",
            "OpenClawRuntimeProfileEvidenceSource",
            "OpenClawRuntimeProfileEvidenceVerifier",
            "OpenClawTransport",
            "OpenClawTransportError",
            "OpenClawTransportErrorCode",
            "OpenClawTransportRequest",
            "RouteAwareOpenClawFacade",
            "derive_openclaw_session_key",
            "render_openclaw_envelope",
        ]
    )
    for name in package.__all__:
        assert getattr(package, name, None) is not None, name


BACKENDS_MODULES = (
    Path("trader", "agents", "backends", "__init__.py"),
    Path("trader", "agents", "backends", "openclaw.py"),
)

FORBIDDEN_IO_FRAGMENTS = (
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
    "pathlib",
    "shutil",
    "Popen",
    "sqlite",
)


def test_backend_modules_do_no_io() -> None:
    sources = Path(__file__).resolve().parents[1]
    for relative in BACKENDS_MODULES:
        source = (sources / relative).read_text(encoding="utf-8")
        for fragment in FORBIDDEN_IO_FRAGMENTS:
            assert fragment not in source, (relative, fragment)


def test_in_memory_fakes_do_no_io() -> None:
    for fake in (
        ScriptedClock,
        StubTransport,
        _NoRunTransport,
        _NoArgumentTransport,
        _KwargsOnlyTransport,
        TmpPathArtifactSource,
        FakeSchemaSource,
        HermeticVerifier,
        HermeticValidator,
    ):
        source = inspect.getsource(fake)
        for fragment in FORBIDDEN_IO_FRAGMENTS:
            assert fragment not in source, (fake.__name__, fragment)


def test_backend_modules_import_only_stdlib_and_own_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    allowed = {
        # Narrow V3-04V2b extension: the shared private dispatch helper
        # types its injected request factory with collections.abc.
        "collections.abc",
        "dataclasses",
        "datetime",
        "enum",
        "hashlib",
        "json",
        "typing",
        "trader.agents.backends.openclaw",
        # Narrow V3-04V2b extension: the route-aware binding module
        # re-exported by the package surface.
        "trader.agents.backends.openclaw_route",
        "trader.agents.contracts",
    }
    for relative in BACKENDS_MODULES:
        tree = ast.parse(
            (root / relative).read_text(encoding="utf-8"),
            filename=str(relative),
        )
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert imported <= allowed, (relative, imported - allowed)
