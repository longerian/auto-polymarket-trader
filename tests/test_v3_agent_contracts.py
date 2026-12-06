"""V3-03A: pure agent request/result contracts (trader/agents/).

Adversarial coverage for the Codex-approved contract in
``docs/architecture/v3-03a-agent-contract-plan.md``, following its
acceptance matrix:

1. minimal and fully populated task/result envelopes, native-provider
   and semantic-retry fallback, fake-backend substitution through the
   ``AgentBackend`` Protocol, all four statuses, and unknown failed
   identity staying ``None`` instead of being fabricated;
2. freeze/hashability/alias resistance at every tuple and nested
   value, exact nested types, raw enum strings, bool/int confusion,
   unknown envelope versions, malformed hashes, whitespace/empty/
   control/over-length identifiers, and duplicate or conflicting
   refs/tools/models/errors/outputs — plus the exact-type battery:
   mutable/ordinary scalar, container, datetime, tzinfo, enum, and
   nested-contract subclasses are rejected at every site (no
   ``isinstance`` acceptance), immutable ``timezone`` instances at
   exact zero offset are accepted, and cross-enum members are never
   coerced;
3. UTC strictness (naive and nonzero offsets rejected), the exact
   creation/deadline, cutoff/deadline, start/deadline, and completed
   finish/deadline boundaries with microsecond neighbors, reversed
   timestamps, and derived-only latency/total (never independently
   inconsistent) plus negative usage rejection;
4. every identity/provenance/requested/effective/fallback component
   independently mismatched, unsanctioned effective models, missing
   fallback reason/proof, forbidden layer/reason pairings, changed
   prompt hash/code revision/invocation, and wrong output schema
   components;
5. an exhaustive status x validation x output x provenance x fallback
   x error-code grid checked against an independent oracle, so no
   late, missing, or invalid result can claim structural
   completed-valid evidence, and every result carries exactly one
   explicit ``FallbackEvidence`` (never an omitted or ``None`` field);
6. secret-sentinel rejection rendering (str/repr/traceback, no
   chaining) never leaks values — including rejections raised inside
   an active sentinel-bearing exception handler, where chaining is
   suppressed rather than erased — no rejected value is ever rendered
   (no attacker-controlled repr/str/format/eq/hash/utcoffset call),
   no free-text/credential field exists,
   the stdlib/own-package AST import boundary holds (with synthetic
   evasion attempts), no V2 production module imports
   ``trader.agents``, and the test-only fakes do no subprocess,
   network, tool, or file work. The isolation checks are narrowly
   extended (V3-03B) to recognize the own-package
   ``trader/agents/gateway.py`` module and its exports, then again
   (V3-03C1) to recognize the own-package
   ``trader/agents/backends/`` adapter subpackage, its exports, and
   the stdlib ``json`` module its canonical rendering uses, then again
   (V3-04V2a) to recognize the own-package
   ``trader/agents/routing.py`` module and its exports, then again
   (V3-04V2b) to recognize the own-package
   ``trader/agents/backends/openclaw_route.py`` module and its
   exports, then again (V3-09A1) to exempt exactly the root standalone
   ``trader/decision_evidence.py`` module (V3-owned, importing the
   frozen ``trader.agents.contracts.ArtifactRef``), with every
   registered standalone name asserted to exist — while
   keeping every no-production-consumer check;
7. validation itself runs in the phase workflow (focused, all-V3,
   characterization, smoke, Ruff, diff) and is recorded by Codex.

No production behavior changes; production authority remains V2 until
V3-10.
"""

import ast
import dataclasses
import inspect
import traceback
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from trader.agents import (
    AGENT_CONTRACT_VERSION,
    IDENTIFIER_MAX_LENGTH,
    AgentBackend,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    Usage,
    ValidationState,
)

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 12, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 9, 12, 8, 30, tzinfo=UTC)
FINISHED = datetime(2026, 9, 12, 9, 30, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)

PRIMARY = ModelIdentity(provider="openclaw", model="research-pro")
FALLBACK_MODEL = ModelIdentity(provider="openclaw", model="research-lite")
UNSANCTIONED = ModelIdentity(provider="other", model="unknown-model")
SCHEMA = SchemaIdentity(
    name="football_1x2_research", version=3, sha256="c" * 64
)
PROMPT = ArtifactRef(ref="run-42-brief", sha256="a" * 64)
PROVENANCE = ExpectedProvenance(
    invocation_id="inv-7f3a", prompt=PROMPT, code_revision="b" * 40
)
EXECUTION_REF = ArtifactRef(ref="run-42-execution", sha256="e" * 64)
INPUT_REF = ArtifactRef(ref="run-42-input", sha256="d" * 64)
OUTPUT_ARTIFACT = OutputArtifact(
    schema=SCHEMA, artifact=ArtifactRef("run-42-output", "1" * 64)
)
FALLBACK_PROOF = ArtifactRef(ref="run-42-proof", sha256="2" * 64)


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


def _provenance(**overrides) -> ResultProvenance:
    values = dict(
        expected=PROVENANCE,
        requested=PRIMARY,
        effective=PRIMARY,
        execution=EXECUTION_REF,
    )
    values.update(overrides)
    return ResultProvenance(**values)


def _result(**overrides) -> AgentResult:
    values = dict(
        contract_version=1,
        task=_task(),
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.VALID,
        errors=(),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
        provenance=_provenance(),
        outputs=(OUTPUT_ARTIFACT,),
    )
    values.update(overrides)
    return AgentResult(**values)


def _failed_result(**overrides) -> AgentResult:
    values = dict(
        contract_version=1,
        task=_task(),
        status=ResultStatus.FAILED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.UNVALIDATED,
        errors=(SafeErrorCode.PROVIDER,),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
    )
    values.update(overrides)
    return AgentResult(**values)


# ----------------------------------------------------------------------
# Matrix 1: minimal/fully populated, fallback, substitution, statuses.
# ----------------------------------------------------------------------


def test_minimal_task_and_completed_result_construct() -> None:
    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity("task-1", "t24_research", "cand-9"),
        model_request=ModelRequest(primary=PRIMARY),
        input_refs=(INPUT_REF,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        tool_policy=ToolPolicy(()),
        output_schema=SCHEMA,
        expected_provenance=PROVENANCE,
    )
    assert task.model_request.capability is None
    assert task.model_request.fallbacks == ()
    assert task.tool_policy.capabilities == ()

    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.UNVALIDATED,
        errors=(),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
        provenance=_provenance(),
        outputs=(OUTPUT_ARTIFACT,),
    )
    assert result.fallback_evidence.layer is FallbackLayer.NONE
    assert result.usage is None
    assert result.task_id == "task-1"
    assert result.provenance.effective == PRIMARY


def test_fully_populated_task_and_result_construct() -> None:
    task = _task()
    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.INVALID,
        errors=(SafeErrorCode.INVALID_OUTPUT,),
        provenance=_provenance(effective=FALLBACK_MODEL),
        fallback_evidence=FallbackEvidence(
            layer=FallbackLayer.NATIVE_PROVIDER,
            reason=FallbackReason.TIMEOUT,
            proof=ArtifactRef("run-42-proof", "2" * 64),
        ),
        outputs=(OUTPUT_ARTIFACT,),
        usage=Usage(input_tokens=1200, output_tokens=300),
    )
    assert result.task is task
    assert result.usage.total_tokens == 1500
    assert result.fallback_evidence.layer is FallbackLayer.NATIVE_PROVIDER


def test_native_provider_fallback_allowed_with_explicit_proof() -> None:
    for reason in (
        FallbackReason.RATE_LIMIT,
        FallbackReason.QUOTA,
        FallbackReason.BILLING,
        FallbackReason.TIMEOUT,
        FallbackReason.PROVIDER,
        FallbackReason.AUTH,
    ):
        result = _result(
            validation_state=ValidationState.VALID,
            provenance=_provenance(effective=FALLBACK_MODEL),
            fallback_evidence=FallbackEvidence(
                layer=FallbackLayer.NATIVE_PROVIDER,
                reason=reason,
                proof=ArtifactRef("run-42-proof", "2" * 64),
            ),
        )
        assert result.fallback_evidence.reason is reason


def test_semantic_retry_fallback_requires_invalid_artifact_reason() -> None:
    result = _result(
        validation_state=ValidationState.INVALID,
        errors=(SafeErrorCode.INVALID_OUTPUT,),
        provenance=_provenance(effective=FALLBACK_MODEL),
        fallback_evidence=FallbackEvidence(
            layer=FallbackLayer.SEMANTIC_RETRY,
            reason=FallbackReason.INVALID_ARTIFACT,
            proof=ArtifactRef("run-42-proof", "2" * 64),
        ),
    )
    assert result.status is ResultStatus.COMPLETED


class _FakeCompletedBackend:
    """Test-only fake: returns one canned completed result."""

    def run(self, task: AgentTask) -> AgentResult:
        return _result(task=task)


class _FakeFailedBackend:
    """Test-only fake: one failed result, unknown identity."""

    def run(self, task: AgentTask) -> AgentResult:
        return _failed_result(task=task)


def test_fake_backends_satisfy_the_protocol_and_stay_replaceable() -> None:
    fakes = (_FakeCompletedBackend(), _FakeFailedBackend())
    assert all(isinstance(fake, AgentBackend) for fake in fakes)

    class _NotABackend:
        pass

    assert not isinstance(_NotABackend(), AgentBackend)

    for fake in fakes:
        returned = fake.run(_task())
        assert isinstance(returned, AgentResult)
        assert returned.task_id == "task-1"
        assert returned.task.expected_provenance is PROVENANCE


def test_protocol_surface_is_exactly_one_run_method() -> None:
    assert [name for name in AgentBackend.__protocol_attrs__] == ["run"]
    for forbidden in ("submit", "poll", "cancel", "retry", "close"):
        assert not hasattr(AgentBackend, forbidden)
    with pytest.raises(TypeError):
        AgentBackend()  # type: ignore[abstract]


def test_all_statuses_representable() -> None:
    results = (
        _result(),
        _failed_result(),
        _failed_result(
            status=ResultStatus.TIMED_OUT, errors=(SafeErrorCode.TIMEOUT,)
        ),
        _failed_result(
            status=ResultStatus.CANCELLED,
            errors=(SafeErrorCode.CANCELLED,),
        ),
    )
    assert [result.status for result in results] == [
        ResultStatus.COMPLETED,
        ResultStatus.FAILED,
        ResultStatus.TIMED_OUT,
        ResultStatus.CANCELLED,
    ]


def test_unknown_identity_on_failure_stays_none_unfabricated() -> None:
    result = _failed_result()
    assert result.provenance is None
    assert result.fallback_evidence.layer is FallbackLayer.NONE
    assert result.usage is None
    # A failed result may still carry known provenance evidence, but
    # nothing fabricates it from the request.
    known = _failed_result(provenance=_provenance())
    assert known.provenance is not None


def test_task_id_and_latency_are_read_only_projections() -> None:
    result = _result()
    assert result.task_id == result.task.identity.task_id
    assert result.latency == FINISHED - STARTED
    field_names = {
        field.name for field in dataclasses.fields(AgentResult)
    }
    assert "task_id" not in field_names
    assert "latency" not in field_names
    # Overwriting a projection is rejected: a frozen/slots dataclass
    # raises FrozenInstanceError/TypeError variants by CPython version.
    with pytest.raises((AttributeError, TypeError)):
        result.task_id = "task-2"  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        result.latency = timedelta(0)  # type: ignore[misc]


# ----------------------------------------------------------------------
# Matrix 2: freeze/hashability/alias, exact types, vocabularies.
# ----------------------------------------------------------------------


def test_vocabularies_are_exact() -> None:
    assert AGENT_CONTRACT_VERSION == 1
    assert IDENTIFIER_MAX_LENGTH == 256
    assert [capability.value for capability in ToolCapability] == [
        "read_input",
        "web_search",
        "web_fetch",
    ]
    assert [layer.value for layer in FallbackLayer] == [
        "none",
        "native_provider",
        "semantic_retry",
    ]
    assert [reason.value for reason in FallbackReason] == [
        "rate_limit",
        "quota",
        "billing",
        "timeout",
        "provider",
        "auth",
        "invalid_artifact",
    ]
    assert [status.value for status in ResultStatus] == [
        "completed",
        "failed",
        "timed_out",
        "cancelled",
    ]
    assert [state.value for state in ValidationState] == [
        "unvalidated",
        "valid",
        "invalid",
    ]
    assert [code.value for code in SafeErrorCode] == [
        "provider",
        "auth",
        "quota",
        "timeout",
        "cancelled",
        "invalid_output",
        "internal",
    ]


EXPECTED_FIELDS = {
    SchemaIdentity: ("name", "version", "sha256"),
    ArtifactRef: ("ref", "sha256"),
    ModelIdentity: ("provider", "model"),
    ModelRequest: ("primary", "capability", "fallbacks"),
    ToolPolicy: ("capabilities",),
    TaskIdentity: ("task_id", "task_type", "subject_id"),
    ExpectedProvenance: ("invocation_id", "prompt", "code_revision"),
    AgentTask: (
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
    ),
    FallbackEvidence: ("layer", "reason", "proof"),
    ResultProvenance: ("expected", "requested", "effective", "execution"),
    OutputArtifact: ("schema", "artifact"),
    Usage: ("input_tokens", "output_tokens"),
    AgentResult: (
        "contract_version",
        "task",
        "status",
        "started_at",
        "finished_at",
        "validation_state",
        "errors",
        "fallback_evidence",
        "provenance",
        "outputs",
        "usage",
    ),
}
ALL_RECORDS = tuple(EXPECTED_FIELDS)


def test_every_record_carries_exactly_the_contract_fields() -> None:
    for record, expected in EXPECTED_FIELDS.items():
        assert dataclasses.is_dataclass(record)
        assert tuple(field.name for field in dataclasses.fields(record)) == (
            expected
        ), record.__name__


def test_no_free_text_or_credential_field_exists() -> None:
    forbidden_fragments = (
        "message",
        "detail",
        "secret",
        "credential",
        "password",
        "passphrase",
        "api_key",
        "apikey",
        "transcript",
        "prompt_text",
        "free_text",
        "last_error",
        "raw",
        "log",
    )
    for record, fields in EXPECTED_FIELDS.items():
        for name in fields:
            assert not any(
                fragment in name for fragment in forbidden_fragments
            ), (record.__name__, name)


def test_frozen_slots_assignment_and_deletion_impossible() -> None:
    sample_values = {
        "contract_version": 1,
        "version": 2,
        "name": "x",
        "ref": "x",
        "sha256": "0" * 64,
        "provider": "x",
        "model": "x",
        "primary": PRIMARY,
        "capability": "x",
        "fallbacks": (),
        "capabilities": (),
        "task_id": "x",
        "task_type": "x",
        "subject_id": "x",
        "invocation_id": "x",
        "prompt": PROMPT,
        "code_revision": "0" * 40,
        "identity": TaskIdentity("x", "y", "z"),
        "model_request": ModelRequest(PRIMARY),
        "input_refs": (INPUT_REF,),
        "created_at": CREATED,
        "decision_cutoff": CUTOFF,
        "deadline": DEADLINE,
        "tool_policy": ToolPolicy(()),
        "output_schema": SCHEMA,
        "expected_provenance": PROVENANCE,
        "layer": FallbackLayer.NONE,
        "reason": None,
        "proof": None,
        "expected": PROVENANCE,
        "requested": PRIMARY,
        "effective": PRIMARY,
        "execution": EXECUTION_REF,
        "schema": SCHEMA,
        "artifact": INPUT_REF,
        "input_tokens": 0,
        "output_tokens": 0,
        "task": _task(),
        "status": ResultStatus.FAILED,
        "started_at": STARTED,
        "finished_at": FINISHED,
        "validation_state": ValidationState.UNVALIDATED,
        "errors": (SafeErrorCode.PROVIDER,),
        "fallback_evidence": FallbackEvidence(FallbackLayer.NONE),
        "provenance": None,
        "outputs": (),
        "usage": None,
    }
    frozen_instances = (
        SchemaIdentity("s", 1, "0" * 64),
        ArtifactRef("r", "0" * 64),
        ModelIdentity("p", "m"),
        ModelRequest(PRIMARY),
        ToolPolicy(()),
        TaskIdentity("a", "b", "c"),
        ExpectedProvenance("i", PROMPT, "0" * 40),
        _task(),
        FallbackEvidence(FallbackLayer.NONE),
        _provenance(),
        OutputArtifact(SCHEMA, INPUT_REF),
        Usage(0, 0),
        _failed_result(),
    )
    for instance in frozen_instances:
        assert not hasattr(instance, "__dict__")
        for field in dataclasses.fields(instance):
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(instance, field.name, sample_values[field.name])
            with pytest.raises(dataclasses.FrozenInstanceError):
                delattr(instance, field.name)  # type: ignore[attr-defined]


def test_records_are_hashable_and_equality_is_structural() -> None:
    assert hash(_task()) == hash(_task())
    assert _task() == _task()
    assert {_task(), _task()} == {_task()}
    assert {_result(), _result()} == {_result()}

    # Schema identity equality covers all three components.
    same_name = SchemaIdentity("football_1x2_research", 3, "c" * 64)
    other_version = SchemaIdentity("football_1x2_research", 4, "c" * 64)
    other_digest = SchemaIdentity("football_1x2_research", 3, "f" * 64)
    other_name = SchemaIdentity("other_schema", 3, "c" * 64)
    assert SCHEMA == same_name
    assert SCHEMA != other_version
    assert SCHEMA != other_digest
    assert SCHEMA != other_name

    assert len({_result(), _failed_result()}) == 2


def test_iterables_and_mappings_are_rejected_without_coercion() -> None:
    bad_sequences = (
        [INPUT_REF],
        {INPUT_REF},
        iter((INPUT_REF,)),
        {"input-1": INPUT_REF},
    )
    for bad in bad_sequences:
        with pytest.raises(ValueError, match="input_refs must be a tuple"):
            _task(input_refs=bad)
    with pytest.raises(ValueError, match="fallbacks must be a tuple"):
        ModelRequest(PRIMARY, fallbacks=[FALLBACK_MODEL])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="capabilities must be a tuple"):
        ToolPolicy([ToolCapability.READ_INPUT])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="errors must be a tuple"):
        _failed_result(errors=[SafeErrorCode.PROVIDER])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="outputs must be a tuple"):
        _result(outputs=[OUTPUT_ARTIFACT])  # type: ignore[arg-type]


def test_nested_values_require_exact_types() -> None:
    with pytest.raises(ValueError, match="identity must be a TaskIdentity"):
        _task(identity={"task_id": "task-1"})  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="model_request must be a ModelRequest"
    ):
        _task(model_request=PRIMARY)  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="tool_policy must be a ToolPolicy"
    ):
        _task(tool_policy=(ToolCapability.READ_INPUT,))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="output_schema must be a SchemaIdentity"
    ):
        _task(output_schema="football_1x2_research")  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="expected_provenance must be an Expected"
    ):
        _task(expected_provenance=PROMPT)  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="input_refs items must be ArtifactRef values"
    ):
        _task(input_refs=(INPUT_REF.ref,))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="fallbacks items must be ModelIdentity values"
    ):
        ModelRequest(PRIMARY, fallbacks=(("openclaw", "research-lite"),))
    with pytest.raises(
        ValueError, match="capabilities items must be ToolCapability"
    ):
        ToolPolicy(("read_input",))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="outputs items must be OutputArtifact values"
    ):
        _result(outputs=(SCHEMA,))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="errors items must be SafeErrorCode"
    ):
        _failed_result(errors=("provider",))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="provenance must be a ResultProvenance"
    ):
        _result(provenance=PROVENANCE)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="usage must be a Usage"):
        _result(usage=(1, 2))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="task must be an AgentTask"
    ):
        _result(task=TaskIdentity("a", "b", "c"))  # type: ignore[arg-type]


def test_raw_enum_strings_are_never_coerced() -> None:
    with pytest.raises(
        ValueError, match="capabilities items must be ToolCapability"
    ):
        ToolPolicy(("web_search",))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="layer must be a FallbackLayer"):
        FallbackEvidence("native_provider")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reason must be a FallbackReason"):
        FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            "rate_limit",  # type: ignore[arg-type]
            ArtifactRef("run-42-proof", "2" * 64),
        )
    with pytest.raises(ValueError, match="status must be a ResultStatus"):
        _failed_result(status="failed")  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="validation_state must be a ValidationState"
    ):
        _failed_result(validation_state="unvalidated")  # type: ignore[arg-type]


def test_cross_enum_members_are_never_coerced() -> None:
    # Same string values across vocabularies stay distinct types.
    assert SafeErrorCode.TIMEOUT.value == FallbackReason.TIMEOUT.value
    with pytest.raises(ValueError, match="layer must be a FallbackLayer"):
        FallbackEvidence(ResultStatus.FAILED)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reason must be a FallbackReason"):
        FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            SafeErrorCode.TIMEOUT,  # type: ignore[arg-type]
            FALLBACK_PROOF,
        )
    with pytest.raises(ValueError, match="status must be a ResultStatus"):
        _failed_result(status=FallbackLayer.NONE)  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="validation_state must be a ValidationState"
    ):
        _failed_result(
            validation_state=SafeErrorCode.INTERNAL  # type: ignore[arg-type]
        )
    with pytest.raises(
        ValueError, match="errors items must be SafeErrorCode"
    ):
        _failed_result(errors=(FallbackReason.TIMEOUT,))  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="capabilities items must be ToolCapability"
    ):
        ToolPolicy((FallbackReason.RATE_LIMIT,))  # type: ignore[arg-type]


class _MutableArtifactRef(ArtifactRef):
    """Ordinary subclass that unlocks frozen-field assignment.

    The parent stays frozen; overriding ``__setattr__`` makes this
    subclass assignable in place, so accepting it anywhere would let a
    frozen parent's nested value change after construction.
    """

    def __setattr__(self, name: str, value: object) -> None:
        object.__setattr__(self, name, value)


class _IntSubclass(int):
    """int subclass (attribute-mutable side channel)."""


class _StrSubclass(str):
    """str subclass."""


class _TupleSubclass(tuple):
    """tuple subclass."""


def test_mutable_nested_contract_subclass_cannot_smuggle() -> None:
    smuggled = _MutableArtifactRef("run-42-brief", "a" * 64)
    # The threat is real: the subclass instance really mutates in
    # place, so accepting it would let a frozen parent's nested
    # evidence change after construction.
    smuggled.sha256 = "9" * 64
    assert smuggled.sha256 == "9" * 64
    with pytest.raises(ValueError, match="prompt must be an ArtifactRef"):
        ExpectedProvenance("i", smuggled, "0" * 40)
    with pytest.raises(ValueError, match="execution must be an ArtifactRef"):
        ResultProvenance(PROVENANCE, PRIMARY, PRIMARY, smuggled)
    with pytest.raises(ValueError, match="artifact must be an ArtifactRef"):
        OutputArtifact(SCHEMA, smuggled)
    with pytest.raises(
        ValueError, match="input_refs items must be ArtifactRef values"
    ):
        _task(input_refs=(smuggled,))
    with pytest.raises(ValueError, match="proof must be an ArtifactRef"):
        FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER, FallbackReason.TIMEOUT, smuggled
        )


class _SubArtifactRef(ArtifactRef):
    """Plain (still-frozen) ArtifactRef subclass."""


class _SubModelIdentity(ModelIdentity):
    """Plain ModelIdentity subclass."""


class _SubTaskIdentity(TaskIdentity):
    """Plain TaskIdentity subclass."""


class _SubModelRequest(ModelRequest):
    """Plain ModelRequest subclass."""


class _SubToolPolicy(ToolPolicy):
    """Plain ToolPolicy subclass."""


class _SubSchemaIdentity(SchemaIdentity):
    """Plain SchemaIdentity subclass."""


class _SubExpectedProvenance(ExpectedProvenance):
    """Plain ExpectedProvenance subclass."""


class _SubFallbackEvidence(FallbackEvidence):
    """Plain FallbackEvidence subclass."""


class _SubResultProvenance(ResultProvenance):
    """Plain ResultProvenance subclass."""


class _SubOutputArtifact(OutputArtifact):
    """Plain OutputArtifact subclass."""


class _SubUsage(Usage):
    """Plain Usage subclass."""


class _SubAgentTask(AgentTask):
    """Plain AgentTask subclass."""


def test_every_nested_contract_site_rejects_ordinary_subclasses() -> None:
    # Plain subclasses remain frozen but are still not the exact
    # declared class, so every nested contract site rejects them.
    sub_model = _SubModelIdentity("openclaw", "research-pro")
    sub_artifact = _SubArtifactRef("run-42-input", "d" * 64)
    sub_provenance = _SubExpectedProvenance("inv-7f3a", PROMPT, "b" * 40)
    sub_schema = _SubSchemaIdentity("s", 1, "0" * 64)
    sites = (
        lambda: ModelRequest(primary=sub_model),
        lambda: ModelRequest(PRIMARY, fallbacks=(sub_model,)),
        lambda: _task(
            identity=_SubTaskIdentity("task-1", "t24_research", "cand-9")
        ),
        lambda: _task(model_request=_SubModelRequest(PRIMARY)),
        lambda: _task(tool_policy=_SubToolPolicy(())),
        lambda: _task(output_schema=sub_schema),
        lambda: _task(expected_provenance=sub_provenance),
        lambda: _task(input_refs=(sub_artifact,)),
        lambda: ExpectedProvenance("i", sub_artifact, "0" * 40),
        lambda: ResultProvenance(
            sub_provenance, PRIMARY, PRIMARY, EXECUTION_REF
        ),
        lambda: ResultProvenance(PROVENANCE, sub_model, PRIMARY, EXECUTION_REF),
        lambda: ResultProvenance(PROVENANCE, PRIMARY, sub_model, EXECUTION_REF),
        lambda: ResultProvenance(PROVENANCE, PRIMARY, PRIMARY, sub_artifact),
        lambda: OutputArtifact(sub_schema, INPUT_REF),
        lambda: OutputArtifact(SCHEMA, sub_artifact),
        lambda: FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            FallbackReason.TIMEOUT,
            _SubArtifactRef("run-42-proof", "2" * 64),
        ),
        lambda: _result(
            task=_SubAgentTask(
                **{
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
            )
        ),
        lambda: _result(
            fallback_evidence=_SubFallbackEvidence(FallbackLayer.NONE)
        ),
        lambda: _result(
            provenance=_SubResultProvenance(
                PROVENANCE, PRIMARY, PRIMARY, EXECUTION_REF
            )
        ),
        lambda: _result(outputs=(_SubOutputArtifact(SCHEMA, INPUT_REF),)),
        lambda: _result(usage=_SubUsage(1, 1)),
    )
    for build in sites:
        with pytest.raises(ValueError):
            build()


def test_scalar_and_container_subclasses_are_rejected() -> None:
    with pytest.raises(ValueError, match="version must be a positive"):
        SchemaIdentity("s", _IntSubclass(1), "0" * 64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="contract_version must be"):
        _task(contract_version=_IntSubclass(1))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="contract_version must be"):
        _result(contract_version=_IntSubclass(1))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="input_tokens must be"):
        Usage(_IntSubclass(0), 0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="output_tokens must be"):
        Usage(0, _IntSubclass(0))  # type: ignore[arg-type]
    # Canonical content does not rescue a subclassed scalar: the
    # rejection is the exact-type check itself.
    with pytest.raises(ValueError, match="name must be a canonical"):
        SchemaIdentity(_StrSubclass("s"), 1, "0" * 64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="ref must be a canonical"):
        ArtifactRef(_StrSubclass("r"), "0" * 64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="sha256 must be"):
        ArtifactRef("r", _StrSubclass("0" * 64))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="code_revision must be"):
        ExpectedProvenance(
            "i", PROMPT, _StrSubclass("0" * 40)  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="capability must be"):
        ModelRequest(
            PRIMARY, capability=_StrSubclass("deep-research")  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="invocation_id must be"):
        ExpectedProvenance(
            _StrSubclass("inv-7f3a"), PROMPT, "0" * 40  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="input_refs must be a tuple"):
        _task(input_refs=_TupleSubclass((INPUT_REF,)))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="fallbacks must be a tuple"):
        ModelRequest(PRIMARY, fallbacks=_TupleSubclass(()))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="capabilities must be a tuple"):
        ToolPolicy(_TupleSubclass(()))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="errors must be a tuple"):
        _failed_result(
            errors=_TupleSubclass((SafeErrorCode.PROVIDER,))  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="outputs must be a tuple"):
        _result(outputs=_TupleSubclass(()))  # type: ignore[arg-type]


def test_bool_and_float_are_never_accepted_as_ints() -> None:
    for bad_version in (True, False, 1.0, "1"):
        with pytest.raises(ValueError, match="contract_version must be"):
            _task(contract_version=bad_version)
        with pytest.raises(ValueError, match="contract_version must be"):
            _result(contract_version=bad_version)
        with pytest.raises(ValueError, match="version must be a positive"):
            SchemaIdentity("s", bad_version, "0" * 64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="input_tokens must be"):
        Usage(True, 0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="output_tokens must be"):
        Usage(0, False)  # type: ignore[arg-type]


def test_unknown_envelope_versions_rejected() -> None:
    for bad in (0, 2, -1):
        with pytest.raises(ValueError, match="contract_version must be"):
            _task(contract_version=bad)
        with pytest.raises(ValueError, match="contract_version must be"):
            _result(contract_version=bad)


def test_malformed_digests_rejected() -> None:
    for bad in ("A" * 64, "z" * 64, "0" * 63, "0" * 65, "", 64):
        with pytest.raises(ValueError, match="sha256 must be"):
            SchemaIdentity("s", 1, bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="sha256 must be"):
            ArtifactRef("r", bad)  # type: ignore[arg-type]
    for bad in ("G" * 40, "0" * 39, "0" * 41, ""):
        with pytest.raises(ValueError, match="code_revision must be"):
            ExpectedProvenance("i", PROMPT, bad)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_identifier",
    [
        "",
        " ",
        " x",
        "x ",
        "x\ty",
        "x\ny",
        "\x00x",
        "x\x7f",
        "a b",
        "a" * 257,
        42,
        b"bytes-id",
    ],
)
def test_noncanonical_identifiers_rejected(bad_identifier) -> None:
    with pytest.raises(ValueError, match="name must be a canonical"):
        SchemaIdentity(bad_identifier, 1, "0" * 64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="ref must be a canonical"):
        ArtifactRef(bad_identifier, "0" * 64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="provider must be a canonical"):
        ModelIdentity(bad_identifier, "m")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="model must be a canonical"):
        ModelIdentity("p", bad_identifier)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="task_id must be a canonical"):
        TaskIdentity(bad_identifier, "t", "s")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="task_type must be a canonical"):
        TaskIdentity("a", bad_identifier, "s")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="subject_id must be a canonical"):
        TaskIdentity("a", "t", bad_identifier)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="invocation_id must be"):
        ExpectedProvenance(bad_identifier, PROMPT, "0" * 40)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="capability must be"):
        ModelRequest(PRIMARY, capability=bad_identifier)  # type: ignore[arg-type]


def test_bounded_canonical_identifier_boundary_is_exact() -> None:
    longest = "a" * IDENTIFIER_MAX_LENGTH
    assert SchemaIdentity(longest, 1, "0" * 64).name == longest
    assert ModelIdentity("p", longest).model == longest


def test_duplicate_refs_tools_models_errors_outputs_rejected() -> None:
    same_id_other_digest = ArtifactRef("run-42-input", "9" * 64)
    for duplicate in (
        (INPUT_REF, INPUT_REF),
        (INPUT_REF, same_id_other_digest),
    ):
        with pytest.raises(
            ValueError, match="input_refs must not repeat a ref identifier"
        ):
            _task(input_refs=duplicate)
    with pytest.raises(
        ValueError, match="fallbacks must not repeat a model identity"
    ):
        ModelRequest(PRIMARY, fallbacks=(FALLBACK_MODEL, FALLBACK_MODEL))
    with pytest.raises(
        ValueError, match="fallbacks must not repeat the primary model"
    ):
        ModelRequest(PRIMARY, fallbacks=(FALLBACK_MODEL, PRIMARY))
    with pytest.raises(
        ValueError, match="capabilities must not repeat a capability"
    ):
        ToolPolicy(
            (ToolCapability.WEB_SEARCH, ToolCapability.WEB_SEARCH)
        )
    with pytest.raises(
        ValueError, match="errors must not repeat an error code"
    ):
        _failed_result(
            errors=(SafeErrorCode.PROVIDER, SafeErrorCode.PROVIDER)
        )
    duplicate_output = OutputArtifact(
        schema=SCHEMA,
        artifact=ArtifactRef("run-42-output", "9" * 64),
    )
    for outputs in (
        (OUTPUT_ARTIFACT, OUTPUT_ARTIFACT),
        (OUTPUT_ARTIFACT, duplicate_output),
    ):
        with pytest.raises(
            ValueError, match="outputs must not repeat an artifact ref"
        ):
            _result(outputs=outputs)
    assert ModelRequest(PRIMARY, fallbacks=(FALLBACK_MODEL,)).fallbacks == (
        FALLBACK_MODEL,
    )


# ----------------------------------------------------------------------
# Matrix 3: UTC strictness and exact time ordering.
# ----------------------------------------------------------------------


def test_naive_and_nonzero_offset_datetimes_rejected() -> None:
    naive = datetime(2026, 9, 12, 8, 0)
    shanghai = datetime(2026, 9, 12, 8, 0, tzinfo=timezone(timedelta(hours=8)))
    for bad in (naive, shanghai, "2026-09-12T08:00:00Z"):
        with pytest.raises(ValueError, match="created_at must be a UTC"):
            _task(created_at=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="decision_cutoff must be"):
            _task(decision_cutoff=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="deadline must be a UTC"):
            _task(deadline=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="started_at must be a UTC"):
            _failed_result(started_at=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="finished_at must be a UTC"):
            _failed_result(finished_at=bad)  # type: ignore[arg-type]


def test_zero_utc_offset_is_accepted_regardless_of_zone_name() -> None:
    zero_zone = timezone(timedelta(0))
    equivalent = datetime(2026, 9, 12, 8, 0, tzinfo=zero_zone)
    assert _task(created_at=equivalent).created_at == CREATED


class _DatetimeSubclass(datetime):
    """Plain datetime subclass (no spoofing needed)."""


class _SpoofingDatetime(datetime):
    """Datetime subclass claiming a zero offset via a custom hook.

    Counts calls so validation can be proven never to consult an
    attacker-controlled ``utcoffset``.
    """

    utcoffset_calls = 0

    def utcoffset(self, *args):
        _SpoofingDatetime.utcoffset_calls += 1
        return timedelta(0)


class _MutableZone(tzinfo):
    """Custom tzinfo whose offset changes in place after acceptance.

    Counts calls so validation can be proven never to consult an
    attacker-controlled ``utcoffset``.
    """

    utcoffset_calls = 0

    def __init__(self) -> None:
        self._offset = timedelta(0)

    def utcoffset(self, dt):
        _MutableZone.utcoffset_calls += 1
        return self._offset

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "MUT"

    def shift(self) -> None:
        self._offset = timedelta(hours=5)


_DATETIME_SITES = (
    ("created_at must be a UTC", lambda dt: _task(created_at=dt)),
    ("decision_cutoff must be", lambda dt: _task(decision_cutoff=dt)),
    ("deadline must be a UTC", lambda dt: _task(deadline=dt)),
    ("started_at must be a UTC", lambda dt: _failed_result(started_at=dt)),
    ("finished_at must be a UTC", lambda dt: _failed_result(finished_at=dt)),
)


def test_datetime_subclasses_are_rejected_at_every_site() -> None:
    before = _SpoofingDatetime.utcoffset_calls
    for bad in (
        _DatetimeSubclass(2026, 9, 12, 8, 0, tzinfo=UTC),
        _SpoofingDatetime(2026, 9, 12, 8, 0, tzinfo=UTC),
    ):
        for match_text, build in _DATETIME_SITES:
            with pytest.raises(ValueError, match=match_text):
                build(bad)
    # The spoofing hook was never consulted: rejection is the exact
    # type check, short-circuited before any datetime method call.
    assert _SpoofingDatetime.utcoffset_calls == before


def test_mutable_tzinfo_cannot_shift_an_accepted_offset() -> None:
    before = _MutableZone.utcoffset_calls
    # The threat is real: a custom tzinfo's offset really changes in
    # place, so a datetime accepted at zero offset would drift later.
    zone = _MutableZone()
    drifting = datetime(2026, 9, 12, 8, 0, tzinfo=zone)
    assert drifting.utcoffset() == timedelta(0)
    zone.shift()
    assert drifting.utcoffset() == timedelta(hours=5)
    probe_calls = _MutableZone.utcoffset_calls - before

    for match_text, build in _DATETIME_SITES:
        with pytest.raises(ValueError, match=match_text):
            build(datetime(2026, 9, 12, 8, 0, tzinfo=_MutableZone()))
    # The mutable zone's utcoffset was never consulted during the
    # rejections: every recorded call came from the explicit drift
    # probe, none from validation.
    assert _MutableZone.utcoffset_calls - before == probe_calls == 2


def test_the_timezone_class_itself_resists_subclassing() -> None:
    # CPython makes datetime.timezone an unacceptable base type, so
    # the accepted tzinfo vocabulary is machine-verifiably closed:
    # only exact timezone instances (immutable, fixed offset) and
    # rejected custom tzinfo subclasses exist.
    with pytest.raises(TypeError):
        type(
            "_TimezoneSubclass",
            (timezone,),
            {},
        )


def test_exact_zero_offset_timezone_instances_are_accepted() -> None:
    for zone in (timezone(timedelta(0)), UTC):
        assert type(zone) is timezone
        accepted = _task(
            created_at=datetime(2026, 9, 12, 8, 0, tzinfo=zone)
        )
        assert accepted.created_at.utcoffset() == timedelta(0)
        assert _failed_result(
            started_at=datetime(2026, 9, 12, 8, 30, tzinfo=zone)
        ).started_at.utcoffset() == timedelta(0)


def test_creation_deadline_and_cutoff_boundaries_are_exact() -> None:
    shrunk = CREATED + MICROSECOND
    assert _task(deadline=shrunk, decision_cutoff=shrunk).deadline == shrunk
    with pytest.raises(ValueError, match="created_at must precede deadline"):
        _task(deadline=CREATED)
    with pytest.raises(ValueError, match="created_at must precede deadline"):
        _task(deadline=CREATED - MICROSECOND)
    # Cutoff equal to the deadline is allowed; after it is not; a
    # retrospective cutoff before creation is allowed.
    assert _task(decision_cutoff=DEADLINE).decision_cutoff == DEADLINE
    with pytest.raises(
        ValueError, match="decision_cutoff cannot be after deadline"
    ):
        _task(decision_cutoff=DEADLINE + MICROSECOND)
    retrospective = CREATED - timedelta(hours=1)
    assert _task(decision_cutoff=retrospective).decision_cutoff == (
        retrospective
    )


def test_attempt_window_boundaries_are_exact() -> None:
    assert _result(started_at=CREATED, finished_at=CREATED).started_at == (
        CREATED
    )
    with pytest.raises(
        ValueError, match="started_at cannot precede task created_at"
    ):
        _result(started_at=CREATED - MICROSECOND)
    with pytest.raises(
        ValueError, match="started_at must precede the task deadline"
    ):
        _result(started_at=DEADLINE)
    edge = _result(
        started_at=DEADLINE - MICROSECOND, finished_at=DEADLINE - MICROSECOND
    )
    assert edge.latency == timedelta(0)
    with pytest.raises(
        ValueError, match="finished_at cannot precede started_at"
    ):
        _result(finished_at=STARTED - MICROSECOND)


def test_completed_finishes_strictly_before_deadline() -> None:
    with pytest.raises(
        ValueError, match="completed results must finish strictly"
    ):
        _result(finished_at=DEADLINE)
    assert _result(finished_at=DEADLINE - MICROSECOND).status is (
        ResultStatus.COMPLETED
    )
    # Earlier operational timeouts stay representable: a non-completed
    # attempt may finish at or after the deadline.
    late = _failed_result(
        status=ResultStatus.TIMED_OUT,
        errors=(SafeErrorCode.TIMEOUT,),
        finished_at=DEADLINE + timedelta(minutes=5),
    )
    assert late.finished_at > late.task.deadline


def test_latency_and_totals_are_derived_never_inconsistent() -> None:
    result = _result()
    assert result.latency == result.finished_at - result.started_at
    assert result.latency >= timedelta(0)
    usage = Usage(7, 5)
    assert usage.total_tokens == 12
    projected_names = {field.name for field in dataclasses.fields(Usage)}
    assert "total_tokens" not in projected_names
    for bad in (-1, -100):
        with pytest.raises(ValueError, match="input_tokens must be"):
            Usage(bad, 1)
        with pytest.raises(ValueError, match="output_tokens must be"):
            Usage(1, bad)
    assert Usage(0, 0).total_tokens == 0


# ----------------------------------------------------------------------
# Matrix 4: independent echo/model/fallback/schema mismatches.
# ----------------------------------------------------------------------


def test_provenance_echo_rejects_every_changed_component() -> None:
    changed_provenances = (
        ExpectedProvenance("inv-other", PROMPT, "b" * 40),
        ExpectedProvenance(
            "inv-7f3a",
            ArtifactRef("run-42-brief", "9" * 64),
            "b" * 40,
        ),
        ExpectedProvenance(
            "inv-7f3a",
            ArtifactRef("run-43-brief", "a" * 64),
            "b" * 40,
        ),
        ExpectedProvenance("inv-7f3a", PROMPT, "c" * 40),
    )
    for changed in changed_provenances:
        with pytest.raises(
            ValueError, match="provenance must echo the task expected"
        ):
            _result(provenance=_provenance(expected=changed))


def test_requested_model_must_echo_the_primary() -> None:
    with pytest.raises(
        ValueError, match="provenance must echo the primary requested model"
    ):
        _result(provenance=_provenance(requested=FALLBACK_MODEL))
    # A capability never relaxes the pinned primary model either.
    capable = _task()
    assert capable.model_request.capability == "deep-research"
    with pytest.raises(
        ValueError, match="provenance must echo the primary requested model"
    ):
        _result(
            task=capable,
            provenance=_provenance(requested=FALLBACK_MODEL),
        )


def test_effective_model_rules_are_exact() -> None:
    # Without fallback the effective model must equal the primary.
    with pytest.raises(
        ValueError, match="effective model must equal the primary"
    ):
        _result(provenance=_provenance(effective=FALLBACK_MODEL))
    assert _result().provenance.effective == PRIMARY

    # A non-none fallback requires an explicitly allowed effective
    # model: the primary itself and unsanctioned models are rejected.
    proof = ArtifactRef("run-42-proof", "2" * 64)
    fallback = FallbackEvidence(
        FallbackLayer.NATIVE_PROVIDER, FallbackReason.TIMEOUT, proof
    )
    for bad_effective in (PRIMARY, UNSANCTIONED):
        with pytest.raises(
            ValueError, match="fallback effective model must be an allowed"
        ):
            _result(
                provenance=_provenance(effective=bad_effective),
                fallback_evidence=fallback,
            )
    allowed = _result(
        provenance=_provenance(effective=FALLBACK_MODEL),
        fallback_evidence=fallback,
    )
    assert allowed.provenance.effective == FALLBACK_MODEL

    # A present-but-none fallback layer is still "no fallback".
    with pytest.raises(
        ValueError, match="effective model must equal the primary"
    ):
        _result(
            provenance=_provenance(effective=FALLBACK_MODEL),
            fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
        )


def test_fallback_reason_and_proof_presence_rules() -> None:
    proof = ArtifactRef("run-42-proof", "2" * 64)
    with pytest.raises(
        ValueError, match="fallback layer none requires no reason"
    ):
        FallbackEvidence(FallbackLayer.NONE, FallbackReason.TIMEOUT, proof)
    with pytest.raises(
        ValueError, match="fallback layer none requires no reason"
    ):
        FallbackEvidence(FallbackLayer.NONE, None, proof)
    with pytest.raises(
        ValueError, match="fallback evidence requires both reason and proof"
    ):
        FallbackEvidence(FallbackLayer.NATIVE_PROVIDER, None, proof)
    with pytest.raises(
        ValueError, match="fallback evidence requires both reason and proof"
    ):
        FallbackEvidence(FallbackLayer.SEMANTIC_RETRY, FallbackReason.QUOTA)


def test_forbidden_layer_reason_pairings_rejected() -> None:
    proof = ArtifactRef("run-42-proof", "2" * 64)
    with pytest.raises(
        ValueError, match="semantic_retry fallback requires the"
    ):
        FallbackEvidence(
            FallbackLayer.SEMANTIC_RETRY, FallbackReason.TIMEOUT, proof
        )
    with pytest.raises(
        ValueError, match="native_provider fallback forbids the"
    ):
        FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            FallbackReason.INVALID_ARTIFACT,
            proof,
        )


def test_missing_provenance_never_permits_fallback_or_usage() -> None:
    fallback = FallbackEvidence(
        FallbackLayer.NATIVE_PROVIDER,
        FallbackReason.TIMEOUT,
        ArtifactRef("run-42-proof", "2" * 64),
    )
    with pytest.raises(
        ValueError, match="fallback evidence requires provenance"
    ):
        _failed_result(fallback_evidence=fallback)
    with pytest.raises(ValueError, match="usage requires provenance"):
        _failed_result(usage=Usage(1, 1))


def test_wrong_output_schema_component_rejected() -> None:
    for wrong_schema in (
        SchemaIdentity("other_schema", 3, "c" * 64),
        SchemaIdentity("football_1x2_research", 4, "c" * 64),
        SchemaIdentity("football_1x2_research", 3, "9" * 64),
    ):
        with pytest.raises(
            ValueError, match="output schemas must equal the task"
        ):
            _result(
                outputs=(
                    OutputArtifact(
                        schema=wrong_schema,
                        artifact=ArtifactRef("run-42-output", "1" * 64),
                    ),
                )
            )


# ----------------------------------------------------------------------
# Matrix 5: exhaustive shape combinations against an independent
# oracle, so no late/missing/invalid result can claim completed-valid
# structural evidence.
# ----------------------------------------------------------------------

ERROR_SETS = (
    (),
    (SafeErrorCode.PROVIDER,),
    (SafeErrorCode.TIMEOUT,),
    (SafeErrorCode.CANCELLED,),
    (SafeErrorCode.INVALID_OUTPUT,),
    (SafeErrorCode.INTERNAL,),
    (SafeErrorCode.PROVIDER, SafeErrorCode.AUTH),
    (SafeErrorCode.INVALID_OUTPUT, SafeErrorCode.INTERNAL),
    (SafeErrorCode.TIMEOUT, SafeErrorCode.PROVIDER),
)
FAILED_LEGAL = frozenset(
    {
        SafeErrorCode.PROVIDER,
        SafeErrorCode.AUTH,
        SafeErrorCode.QUOTA,
        SafeErrorCode.INTERNAL,
    }
)


def _oracle_accepts(
    status: ResultStatus,
    validation_state: ValidationState,
    has_output: bool,
    has_provenance: bool,
    errors: tuple[SafeErrorCode, ...],
    fallback_active: bool,
) -> bool:
    """Independent restatement of the plan's status-shape rules."""

    if fallback_active and not has_provenance:
        return False
    if status is ResultStatus.COMPLETED:
        if not has_provenance or not has_output:
            return False
        if validation_state is ValidationState.UNVALIDATED:
            return not errors
        if validation_state is ValidationState.VALID:
            return not errors
        return errors == (SafeErrorCode.INVALID_OUTPUT,)
    if validation_state is not ValidationState.UNVALIDATED:
        return False
    if has_output or not errors:
        return False
    if status is ResultStatus.FAILED:
        return all(code in FAILED_LEGAL for code in errors)
    if status is ResultStatus.TIMED_OUT:
        return errors == (SafeErrorCode.TIMEOUT,)
    return errors == (SafeErrorCode.CANCELLED,)


FALLBACK_GRID = ("none", "native", "semantic")


def _grid_fallback(kind: str) -> FallbackEvidence:
    if kind == "none":
        return FallbackEvidence(FallbackLayer.NONE)
    if kind == "native":
        return FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            FallbackReason.TIMEOUT,
            FALLBACK_PROOF,
        )
    return FallbackEvidence(
        FallbackLayer.SEMANTIC_RETRY,
        FallbackReason.INVALID_ARTIFACT,
        FALLBACK_PROOF,
    )


def test_fallback_evidence_is_mandatory_and_explicit() -> None:
    # Omitting the field entirely fails construction outright...
    with pytest.raises(TypeError):
        AgentResult(
            contract_version=1,
            task=_task(),
            status=ResultStatus.FAILED,
            started_at=STARTED,
            finished_at=FINISHED,
            validation_state=ValidationState.UNVALIDATED,
            errors=(SafeErrorCode.PROVIDER,),
        )
    # ...and None is a fixed-message rejection, not an implied
    # "no fallback": omission ambiguity is closed (#112).
    with pytest.raises(
        ValueError, match="fallback_evidence must be a FallbackEvidence"
    ):
        _failed_result(fallback_evidence=None)  # type: ignore[arg-type]
    for kind in FALLBACK_GRID:
        fallback = _grid_fallback(kind)
        result = _failed_result(
            fallback_evidence=fallback,
            provenance=_provenance(
                effective=FALLBACK_MODEL if kind != "none" else PRIMARY
            ),
        )
        assert result.fallback_evidence.layer is fallback.layer


@pytest.mark.parametrize("status", list(ResultStatus))
@pytest.mark.parametrize("validation_state", list(ValidationState))
@pytest.mark.parametrize("has_output", [False, True])
@pytest.mark.parametrize("has_provenance", [False, True])
@pytest.mark.parametrize("errors", ERROR_SETS, ids=repr)
@pytest.mark.parametrize("fallback", FALLBACK_GRID)
def test_status_shape_matrix_matches_the_oracle(
    status, validation_state, has_output, has_provenance, errors, fallback
) -> None:
    fallback_active = fallback != "none"
    expected = _oracle_accepts(
        status,
        validation_state,
        has_output,
        has_provenance,
        errors,
        fallback_active,
    )
    try:
        _result(
            status=status,
            validation_state=validation_state,
            outputs=(OUTPUT_ARTIFACT,) if has_output else (),
            provenance=(
                _provenance(
                    effective=FALLBACK_MODEL if fallback_active else PRIMARY
                )
                if has_provenance
                else None
            ),
            fallback_evidence=_grid_fallback(fallback),
            errors=errors,
        )
    except ValueError:
        assert not expected
    else:
        assert expected


# ----------------------------------------------------------------------
# Matrix 6: secret-safe rendering and structural isolation.
# ----------------------------------------------------------------------

SECRET = "s3cr3t-SENTINEL-zzz"
# Identifier rejections need a noncanonical shape (whitespace) to
# actually fail while still carrying the sentinel payload.
NONCANONICAL_SECRET = f"{SECRET} tail"


def test_rejections_never_leak_the_rejected_value() -> None:
    attacks = (
        lambda: SchemaIdentity(NONCANONICAL_SECRET, 1, "0" * 64),
        lambda: SchemaIdentity("s", 1, SECRET),
        lambda: ArtifactRef(NONCANONICAL_SECRET, "0" * 64),
        lambda: ArtifactRef("r", SECRET),
        lambda: ModelIdentity(NONCANONICAL_SECRET, "m"),
        lambda: ModelRequest(PRIMARY, capability=NONCANONICAL_SECRET),
        lambda: ModelRequest(
            PRIMARY,
            fallbacks=(ModelIdentity("openclaw", NONCANONICAL_SECRET),),
        ),
        lambda: TaskIdentity(NONCANONICAL_SECRET, "t", "s"),
        lambda: TaskIdentity("a", NONCANONICAL_SECRET, "s"),
        lambda: TaskIdentity("a", "t", NONCANONICAL_SECRET),
        lambda: ExpectedProvenance(NONCANONICAL_SECRET, PROMPT, "0" * 40),
        lambda: ExpectedProvenance("i", PROMPT, SECRET),
        lambda: _task(contract_version=2),
        lambda: Usage(-1, SECRET.count("z")),
        lambda: _failed_result(errors=(SafeErrorCode.PROVIDER, "auth")),  # type: ignore[arg-type]
    )
    for attack in attacks:
        with pytest.raises(ValueError) as excinfo:
            attack()
        message = str(excinfo.value)
        rendered = "".join(
            traceback.format_exception(excinfo.value)
        )
        assert SECRET not in message
        assert SECRET not in rendered
        assert SECRET not in repr(excinfo.value)
        # Rejections are never chained, so no payload-bearing
        # cause/context can travel into later log renderings.
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
        assert excinfo.value.__suppress_context__ is True


def test_rejection_inside_active_secret_bearing_handler_is_safe() -> None:
    class _PayloadError(Exception):
        pass

    try:
        raise _PayloadError(SECRET)
    except _PayloadError:
        with pytest.raises(ValueError) as excinfo:
            SchemaIdentity(NONCANONICAL_SECRET, 1, "0" * 64)

    # str/repr/formatted traceback omit the sentinel even though a
    # sentinel-bearing exception was active at the raise site.
    assert SECRET not in str(excinfo.value)
    assert SECRET not in repr(excinfo.value)
    assert SECRET not in "".join(
        traceback.format_exception(excinfo.value)
    )
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
    # Python still records the implicit __context__; the guarantee is
    # suppression (renderings stay clean), not erasure, so requiring
    # __context__ to be None here would be false.
    assert isinstance(excinfo.value.__context__, _PayloadError)


class _BombStr(str):
    """str subclass counting every repr/str/format render."""

    renders = 0

    def __repr__(self) -> str:
        _BombStr.renders += 1
        return "<bomb>"

    def __str__(self) -> str:
        _BombStr.renders += 1
        return "<bomb>"

    def __format__(self, format_spec: str) -> str:
        _BombStr.renders += 1
        return "<bomb>"


class _BombInt(int):
    """int subclass counting every repr/str/format render."""

    renders = 0

    def __repr__(self) -> str:
        _BombInt.renders += 1
        return "<bomb>"

    def __str__(self) -> str:
        _BombInt.renders += 1
        return "<bomb>"

    def __format__(self, format_spec: str) -> str:
        _BombInt.renders += 1
        return "<bomb>"


class _BombArtifactRef(ArtifactRef):
    """ArtifactRef subclass counting renders and equality probes."""

    renders = 0
    comparisons = 0

    def __repr__(self) -> str:
        _BombArtifactRef.renders += 1
        return "<bomb>"

    def __str__(self) -> str:
        _BombArtifactRef.renders += 1
        return "<bomb>"

    def __eq__(self, other: object) -> bool:
        _BombArtifactRef.comparisons += 1
        return NotImplemented

    def __hash__(self) -> int:
        _BombArtifactRef.comparisons += 1
        return object.__hash__(self)


def test_validation_never_renders_or_compares_rejected_values() -> None:
    before = (
        _BombStr.renders,
        _BombInt.renders,
        _BombArtifactRef.renders,
        _BombArtifactRef.comparisons,
        _SpoofingDatetime.utcoffset_calls,
        _MutableZone.utcoffset_calls,
    )
    # Every payload below carries canonical content, so the rejection
    # can only come from the exact-type checks themselves.
    bomb_str = _BombStr("valid-id")
    bomb_sha = _BombStr("0" * 64)
    attacks = (
        lambda: SchemaIdentity(bomb_str, 1, "0" * 64),
        lambda: ArtifactRef(bomb_str, "0" * 64),
        lambda: ArtifactRef("r", bomb_sha),
        lambda: ModelIdentity(bomb_str, "m"),
        lambda: TaskIdentity(bomb_str, "t", "s"),
        lambda: ExpectedProvenance(bomb_str, PROMPT, "0" * 40),
        lambda: ExpectedProvenance("i", PROMPT, _BombStr("0" * 40)),
        lambda: ModelRequest(PRIMARY, capability=bomb_str),
        lambda: Usage(_BombInt(3), 0),
        lambda: SchemaIdentity("s", _BombInt(1), "0" * 64),
        lambda: _task(contract_version=_BombInt(1)),
        # Nested-contract bombs: the exact-type check fires before any
        # dedup equality/hash work could consult the subclass.
        lambda: ModelRequest(primary=_BombArtifactRef("p", "0" * 64)),
        lambda: _task(input_refs=(_BombArtifactRef("r", "0" * 64),)),
        lambda: _task(
            created_at=_SpoofingDatetime(2026, 9, 12, 8, 0, tzinfo=UTC)
        ),
        lambda: _task(
            created_at=datetime(2026, 9, 12, 8, 0, tzinfo=_MutableZone())
        ),
    )
    for attack in attacks:
        with pytest.raises(ValueError):
            attack()
    assert (
        _BombStr.renders,
        _BombInt.renders,
        _BombArtifactRef.renders,
        _BombArtifactRef.comparisons,
        _SpoofingDatetime.utcoffset_calls,
        _MutableZone.utcoffset_calls,
    ) == before


EXPECTED_CONTRACTS_EXPORTS = {
    "AGENT_CONTRACT_VERSION",
    "IDENTIFIER_MAX_LENGTH",
    "AgentResult",
    "AgentTask",
    "ArtifactRef",
    "ExpectedProvenance",
    "FallbackEvidence",
    "FallbackLayer",
    "FallbackReason",
    "ModelIdentity",
    "ModelRequest",
    "OutputArtifact",
    "ResultProvenance",
    "ResultStatus",
    "SafeErrorCode",
    "SchemaIdentity",
    "TaskIdentity",
    "ToolCapability",
    "ToolPolicy",
    "Usage",
    "ValidationState",
}


def test_package_exports_exactly_the_contract_surface() -> None:
    import trader.agents
    import trader.agents.backend
    import trader.agents.contracts

    expected_exports = EXPECTED_CONTRACTS_EXPORTS | {
        "AgentBackend",
        # Narrow V3-03B extension: the gateway kernel surface.
        "AgentGateway",
        "ArtifactContent",
        "ArtifactSource",
        "ExecutionEvidenceVerifier",
        "GatewayClock",
        "GatewayOutcome",
        "GatewayReason",
        "OutputValidator",
        "SchemaSource",
        "ValidatedBundle",
    } | {
        # Narrow V3-03C1 extension: the OpenClaw backend adapter surface.
        "OPENCLAW_AGENT_PROFILE_ID",
        "OPENCLAW_MAX_ENVELOPE_BYTES",
        "OPENCLAW_MAX_FALLBACK_MODELS",
        "OPENCLAW_MAX_INPUT_REFS",
        "OPENCLAW_MAX_RESPONSE_BYTES",
        "OPENCLAW_MAX_TOOL_CAPABILITIES",
        "OPENCLAW_REQUEST_SCHEMA",
        "OPENCLAW_RESPONSE_SCHEMA",
        "OPENCLAW_TRANSPORT_CONTRACT_VERSION",
        "OpenClawBackend",
        "OpenClawBackendClock",
        "OpenClawTransport",
        "OpenClawTransportError",
        "OpenClawTransportErrorCode",
        "OpenClawTransportRequest",
        "derive_openclaw_session_key",
        "render_openclaw_envelope",
    } | {
        # Narrow V3-04V2a extension: the central routing-policy
        # surface — the approved selection/input/snapshot/handoff
        # values and the single central factory. The approved
        # registry/active identities stay module-private.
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
    } | {
        # Narrow V3-04V2b extension: the route-aware OpenClaw binding
        # surface — the strict profile-evidence value/ports and the
        # facade plus its route-bound request. The binding capability,
        # bound backend, and verifier decorator stay module-private.
        "OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA",
        "OPENCLAW_ROUTE_BINDING_PROOF_KEY",
        "OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA",
        "OpenClawRouteBoundTransport",
        "OpenClawRouteBoundTransportRequest",
        "OpenClawRuntimeProfileEvidence",
        "OpenClawRuntimeProfileEvidenceSource",
        "OpenClawRuntimeProfileEvidenceVerifier",
        "RouteAwareOpenClawFacade",
    }
    assert sorted(trader.agents.__all__) == sorted(expected_exports)
    package_public = {
        name for name in vars(trader.agents) if not name.startswith("_")
    }
    submodules = {"backend", "backends", "contracts", "gateway", "routing"}
    assert package_public - submodules == expected_exports
    defined = {
        name
        for name, obj in vars(trader.agents.contracts).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None)
        == "trader.agents.contracts"
    }
    # Plain int constants carry no __module__; assert them directly.
    assert defined | {
        "AGENT_CONTRACT_VERSION",
        "IDENTIFIER_MAX_LENGTH",
    } == EXPECTED_CONTRACTS_EXPORTS
    assert trader.agents.contracts.AGENT_CONTRACT_VERSION == 1
    assert trader.agents.contracts.IDENTIFIER_MAX_LENGTH == 256
    backend_defined = {
        name
        for name, obj in vars(trader.agents.backend).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None) == "trader.agents.backend"
    }
    assert "AgentBackend" in backend_defined


AGENTS_PACKAGE_DIR = Path("trader", "agents")
ALLOWED_STDLIB_IMPORTS = frozenset(
    {
        "__future__",
        "collections.abc",
        "dataclasses",
        "datetime",
        "enum",
        "hashlib",
        "json",
        "typing",
    }
)
ALLOWED_AGENTS_IMPORTS = frozenset(
    {
        "trader.agents",
        "trader.agents.contracts",
        "trader.agents.backend",
        "trader.agents.backends",
        "trader.agents.backends.openclaw",
        "trader.agents.backends.openclaw_route",
        "trader.agents.gateway",
        "trader.agents.routing",
    }
)
FORBIDDEN_IMPORT_ROOTS = (
    "trader.execution",
    "trader.auto_execution",
    "trader.automation",
    "trader.operations",
    "trader.k3_dispatch",
    "trader.net_recovery",
    "trader.recovery_dispatch",
    "trader.cli",
    "trader.domain",
    "trader.persistence",
    "trader.compat",
    "trader.jobs",
)
ROOT_PACKAGE = "trader"


def test_agents_package_is_exactly_the_contract_and_gateway_modules() -> None:
    agents_root = Path(__file__).resolve().parents[1] / AGENTS_PACKAGE_DIR
    assert {path.name for path in agents_root.glob("*.py")} == {
        "__init__.py",
        "backend.py",
        "contracts.py",
        "gateway.py",
        "routing.py",
    }
    # Narrow V3-03C1 extension: the own-package adapter subpackage,
    # extended (V3-04V2b) by the route-aware binding module.
    backends_root = agents_root / "backends"
    assert {path.name for path in backends_root.glob("*.py")} == {
        "__init__.py",
        "openclaw.py",
        "openclaw_route.py",
    }


def test_agents_imports_stay_within_the_exact_stdlib_boundary() -> None:
    agents_root = Path(__file__).resolve().parents[1] / AGENTS_PACKAGE_DIR
    violations: list[str] = []
    for path in sorted(agents_root.rglob("*.py")):
        tree = ast.parse(
            path.read_text(encoding="utf-8"), filename=str(path)
        )
        violations.extend(
            _import_violations(
                path.name, _imported_modules("trader.agents", tree)
            )
        )

    assert violations == []


def test_boundary_rejects_production_and_sibling_imports_synthetic() -> None:
    tree = ast.parse(
        "from dataclasses import dataclass\n"
        "import trader.execution\n"
        "from trader.jobs.job import DomainJob\n"
        "from trader.agents.contracts import AgentTask\n"
        "import requests\n"
    )
    violations = _import_violations(
        "synthetic_agents.py", _imported_modules("trader.agents", tree)
    )
    assert violations == [
        "synthetic_agents.py: unexpected import requests",
        "synthetic_agents.py: forbidden import trader.execution",
        "synthetic_agents.py: forbidden import trader.jobs.job",
    ]


def test_boundary_cannot_be_evaded_by_root_package_from_imports() -> None:
    agents_names = _imported_modules(
        "trader.agents", ast.parse("from trader import execution")
    )
    assert agents_names == {"trader", "trader.execution"}
    assert _import_violations("synthetic_agents.py", agents_names) == [
        "synthetic_agents.py: unexpected import trader",
        "synthetic_agents.py: forbidden import trader.execution",
    ]

    own_names = _imported_modules(
        "trader.agents",
        ast.parse("from trader.agents.contracts import AgentTask\n"),
    )
    assert own_names == {"trader.agents.contracts"}
    assert _import_violations("synthetic_agents.py", own_names) == []


V3_PACKAGES = {"agents", "application", "compat", "domain", "jobs", "persistence"}
# Root-level standalone V3 modules (V3-09A1): exact file names directly
# under ``trader/`` that are V3-owned and may import the frozen
# ``trader.agents.contracts`` values. Only these exact root-level names
# leave the V2 scan — a same-named module nested deeper stays scanned —
# and the scan asserts every registered name exists on disk, so a
# rename or deletion cannot leave a silently widening exemption.
V3_STANDALONE_MODULES = {"decision_evidence.py"}
V2_COMPOSITION_ROOTS = {
    "cli.py",
    "operations.py",
    "automation.py",
    "storage.py",
    "execution.py",
    "approvals.py",
}


def test_no_v2_production_module_imports_agents() -> None:
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    scanned: set[str] = set()
    violations: list[str] = []

    # Regression guard: every registered standalone V3 module must
    # exist, so a stale registration cannot silently widen the skip.
    for name in sorted(V3_STANDALONE_MODULES):
        assert (trader_root / name).is_file(), name

    for path in sorted(trader_root.rglob("*.py")):
        relative = path.relative_to(trader_root).parts
        if relative[0] in V3_PACKAGES:
            continue
        # Narrow V3-09A1 skip: exact root-level standalone names only,
        # never a same-named module nested deeper inside the package.
        if len(relative) == 1 and relative[0] in V3_STANDALONE_MODULES:
            continue
        scanned.add("/".join(relative))
        package = ".".join(("trader",) + relative[:-1])
        tree = ast.parse(
            path.read_text(encoding="utf-8"), filename=str(path)
        )
        for name in sorted(_imported_modules(package, tree)):
            if name == "trader.agents" or name.startswith(
                "trader.agents."
            ):
                violations.append(f"{path}: imports {name}")

    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(
        root_entry.read_text(encoding="utf-8"), filename="trader.py"
    )
    for name in sorted(_imported_modules("trader", tree)):
        if name == "trader.agents" or name.startswith("trader.agents."):
            violations.append(f"{root_entry}: imports {name}")

    assert V2_COMPOSITION_ROOTS <= scanned
    assert violations == []


def test_fake_backends_do_no_subprocess_network_tool_or_file_work() -> None:
    forbidden_fragments = (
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
    )
    for fake in (_FakeCompletedBackend, _FakeFailedBackend):
        source = inspect.getsource(fake)
        for fragment in forbidden_fragments:
            assert fragment not in source, (fake.__name__, fragment)


def _root_matches(name: str, roots: tuple[str, ...]) -> bool:
    return any(name == root or name.startswith(root + ".") for root in roots)


def _import_violations(filename: str, names: set[str]) -> list[str]:
    """Classify one module's imports against the boundary rules."""

    violations: list[str] = []
    for name in sorted(names):
        if _root_matches(name, FORBIDDEN_IMPORT_ROOTS):
            violations.append(f"{filename}: forbidden import {name}")
        elif name.startswith("trader"):
            if name not in ALLOWED_AGENTS_IMPORTS:
                violations.append(f"{filename}: unexpected import {name}")
        elif name not in ALLOWED_STDLIB_IMPORTS:
            violations.append(f"{filename}: unexpected import {name}")
    return violations


def _imported_modules(package: str, tree: ast.Module) -> set[str]:
    """Collect every module path the tree's imports can bind."""

    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            target = _absolute_from_target(package, node)
            if target is None:
                continue
            names.add(target)
            if target == ROOT_PACKAGE:
                names.update(
                    f"{target}.{alias.name}" for alias in node.names
                )
    return names


def _absolute_from_target(package: str, node: ast.ImportFrom) -> str | None:
    """Resolve an ast.ImportFrom to its absolute dotted module path."""

    module = node.module or ""
    if not node.level:
        return module or None
    parts = package.split(".") if package else []
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    return ".".join([*parts, module]) if module else ".".join(parts)
