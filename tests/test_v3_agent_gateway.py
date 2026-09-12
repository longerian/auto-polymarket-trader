"""V3-03B: the Agent Gateway validation kernel (trader/agents/gateway.py).

Adversarial coverage for the Codex-approved contract in
``docs/architecture/v3-03b-agent-validation-plan.md``, following its
acceptance matrix:

1. two interchangeable hermetic backends through one gateway wiring;
   primary, allowed native-provider, and declared semantic fallback
   accepted; a VALID self-report cannot skip independent validation;
   no invented retry;
2. a non-exact AgentTask rejected with a fixed safe ValueError from
   None before any dependency call; every task field independently
   mismatched (sibling and prior invocation results) rejected as
   task_mismatch while an equal reconstructed task is accepted; wrong
   result type or subclass rejected safely as invalid_result;
3. deadline/creation equality with microsecond neighbors, backward
   and invalid clock reads, false timely self-report, before-dispatch
   start, future finish, and expiry at every port boundary with no
   subsequent calls and no accepted partial result;
4. failed/cancelled/timeout/exception backend paths mapped to closed
   reasons with zero/one exact backend calls, no artifact or
   validator calls on early rejection, BaseException propagating with
   no bundle, and sentinel-bearing exceptions never leaking text;
5. schema name/version/hash and content-hash failures, cross-role ref
   conflicts, wrong or missing artifacts, execution/fallback proof
   disagreement, declared INVALID output, and false or truthy
   non-bool verifier/validator verdicts failing closed;
6. accepted bundles carrying the exact immutable bytes that were
   hashed and passed to the validator, multi-output all-or-none, a
   source changing after read unable to substitute an output, and
   per-ref read caching;
7. the hermetic fake validator demonstrating valid-JSON vs complete
   schema/subject/cutoff rejection with cutoff equality accepted and
   one microsecond after rejected — cutoff is an inclusive evidence
   boundary, not new research policy — and the trusted ports' own
   responsibilities and limits (registry binding, evidence
   authenticity, authoritative validation, clock trust) exercised
   explicitly;
8. strict frozen/slots construction and alias/subclass/enum/UTC
   safety for ``ArtifactContent``/``ValidatedBundle``/
   ``GatewayOutcome``, the closed ``GatewayReason`` vocabulary,
   explicit dependency injection, exact module surface, no IO in the
   kernel or the test fakes, and the phase workflow (focused, all-V3,
   characterization, Ruff, diff) recorded by Codex review.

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
from types import SimpleNamespace

import pytest

from trader.agents import (
    AgentGateway,
    AgentResult,
    AgentTask,
    ArtifactContent,
    ArtifactRef,
    ArtifactSource,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    GatewayOutcome,
    GatewayReason,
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
    ValidatedBundle,
    ValidationState,
)

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 12, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 9, 12, 8, 20, tzinfo=UTC)
FINISHED = datetime(2026, 9, 12, 8, 40, tzinfo=UTC)
T1 = datetime(2026, 9, 12, 8, 15, tzinfo=UTC)
T2 = datetime(2026, 9, 12, 8, 45, tzinfo=UTC)
T3 = datetime(2026, 9, 12, 8, 46, tzinfo=UTC)
T4 = datetime(2026, 9, 12, 8, 47, tzinfo=UTC)
T5 = datetime(2026, 9, 12, 8, 48, tzinfo=UTC)
T6 = datetime(2026, 9, 12, 8, 49, tzinfo=UTC)
T7 = datetime(2026, 9, 12, 8, 50, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)
SECRET = "s3cr3t-SENTINEL-zzz"

PRIMARY = ModelIdentity(provider="openclaw", model="research-pro")
FALLBACK_MODEL = ModelIdentity(provider="openclaw", model="research-lite")
SCHEMA_NAME = "football_1x2_research"
SCHEMA_VERSION = 3
PROMPT = ArtifactRef(ref="run-42-brief", sha256="a" * 64)
PROVENANCE = ExpectedProvenance(
    invocation_id="inv-7f3a", prompt=PROMPT, code_revision="b" * 40
)
INPUT_REF = ArtifactRef(ref="run-42-input", sha256="d" * 64)

_NO_OVERRIDE = object()


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


SCHEMA_BYTES = json.dumps(
    {
        "name": SCHEMA_NAME,
        "version": SCHEMA_VERSION,
        "required": ["subject_id", "schema", "evidence_time", "ranking"],
    },
    sort_keys=True,
).encode("utf-8")
SCHEMA = SchemaIdentity(
    name=SCHEMA_NAME, version=SCHEMA_VERSION, sha256=_digest(SCHEMA_BYTES)
)
OTHER_SCHEMA_BYTES = json.dumps(
    {
        "name": "other_schema",
        "version": 1,
        "required": ["subject_id"],
    },
    sort_keys=True,
).encode("utf-8")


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


def _output_content(
    subject_id: str = "cand-9",
    evidence_time: datetime = CUTOFF,
    drop_keys: tuple[str, ...] = (),
) -> bytes:
    payload = {
        "subject_id": subject_id,
        "schema": [SCHEMA_NAME, SCHEMA_VERSION],
        "evidence_time": evidence_time.isoformat(),
        "ranking": {"home": 0.5, "draw": 0.3, "away": 0.2},
    }
    for key in drop_keys:
        payload.pop(key)
    return json.dumps(payload, sort_keys=True).encode("utf-8")


def _execution_content(
    task: AgentTask,
    effective: ModelIdentity,
    started_at: datetime,
    finished_at: datetime,
    bindings: list,
) -> bytes:
    return json.dumps(
        {
            "invocation_id": task.expected_provenance.invocation_id,
            "prompt_sha256": task.expected_provenance.prompt.sha256,
            "code_revision": task.expected_provenance.code_revision,
            "requested": [
                task.model_request.primary.provider,
                task.model_request.primary.model,
            ],
            "effective": [effective.provider, effective.model],
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "output_bindings": bindings,
        },
        sort_keys=True,
    ).encode("utf-8")


def _build_scene(
    *,
    task: AgentTask | None = None,
    started_at: datetime = STARTED,
    finished_at: datetime = FINISHED,
    effective: ModelIdentity | None = None,
    fallback: tuple[FallbackLayer, FallbackReason] | None = None,
    validation_state: ValidationState = ValidationState.VALID,
    output_specs: tuple = (("run-42-output", None),),
    evidence_time: datetime = CUTOFF,
    subject_id: str = "cand-9",
    output_schema: SchemaIdentity | None = None,
    execution_ref_id: str = "run-42-execution",
) -> SimpleNamespace:
    """Build one internally consistent completed-result scene."""

    task = task or _task()
    if output_schema is not None:
        task = dataclasses.replace(task, output_schema=output_schema)
    effective = effective or task.model_request.primary
    contents: dict[str, bytes] = {}
    output_artifacts = []
    bindings = []
    for ref_id, content in output_specs:
        if content is None:
            content = _output_content(
                subject_id=subject_id, evidence_time=evidence_time
            )
        contents[ref_id] = content
        ref = ArtifactRef(ref_id, _digest(content))
        output_artifacts.append(
            OutputArtifact(schema=task.output_schema, artifact=ref)
        )
        bindings.append([ref.ref, ref.sha256])

    proof_ref: ArtifactRef | None = None
    fallback_evidence = FallbackEvidence(FallbackLayer.NONE)
    if fallback is not None:
        layer, reason = fallback
        proof_content = json.dumps(
            {"layer": layer.value, "reason": reason.value}, sort_keys=True
        ).encode("utf-8")
        proof_ref = ArtifactRef("run-42-proof", _digest(proof_content))
        contents[proof_ref.ref] = proof_content
        fallback_evidence = FallbackEvidence(layer, reason, proof_ref)

    execution_content = _execution_content(
        task, effective, started_at, finished_at, bindings
    )
    execution_ref = ArtifactRef(
        execution_ref_id, _digest(execution_content)
    )
    contents[execution_ref.ref] = execution_content

    errors: tuple[SafeErrorCode, ...] = ()
    if validation_state is ValidationState.INVALID:
        errors = (SafeErrorCode.INVALID_OUTPUT,)
    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=started_at,
        finished_at=finished_at,
        validation_state=validation_state,
        errors=errors,
        fallback_evidence=fallback_evidence,
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=task.model_request.primary,
            effective=effective,
            execution=execution_ref,
        ),
        outputs=tuple(output_artifacts),
    )
    return SimpleNamespace(
        task=task,
        result=result,
        schema_bytes=SCHEMA_BYTES,
        schema=task.output_schema,
        artifacts=contents,
        registry={(SCHEMA_NAME, SCHEMA_VERSION): SCHEMA_BYTES},
        execution_ref=execution_ref,
        proof_ref=proof_ref,
    )


def _attempt_result(
    status: ResultStatus,
    errors: tuple[SafeErrorCode, ...],
    task: AgentTask | None = None,
    started_at: datetime = STARTED,
    finished_at: datetime = FINISHED,
) -> AgentResult:
    return AgentResult(
        contract_version=1,
        task=task or _task(),
        status=status,
        started_at=started_at,
        finished_at=finished_at,
        validation_state=ValidationState.UNVALIDATED,
        errors=errors,
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
    )


class FakeClock:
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


class _NaiveClock:
    """Test-only clock returning a naive datetime."""

    def now(self) -> datetime:
        return datetime(2026, 9, 12, 8, 15)


class _OffsetClock:
    """Test-only clock returning a nonzero-offset datetime."""

    def now(self) -> datetime:
        return datetime(
            2026, 9, 12, 8, 15, tzinfo=timezone(timedelta(hours=8))
        )


class _TextClock:
    """Test-only clock returning a string."""

    def now(self) -> datetime:
        return "2026-09-12T08:15:00Z"  # type: ignore[return-value]


class _RaisingClock:
    """Test-only clock raising a sentinel-bearing exception."""

    def now(self) -> datetime:
        raise RuntimeError(f"clock {SECRET}")


class FakeArtifactSource:
    """Test-only ref->bytes store counting every read."""

    def __init__(self, content: dict[str, bytes]) -> None:
        self._content = dict(content)
        self.read_log: list[str] = []
        self.raise_on: set[str] = set()
        self.wrong_type_on: set[str] = set()
        self.override: dict[str, bytes] = {}

    def read(self, ref: ArtifactRef) -> bytes:
        self.read_log.append(ref.ref)
        if ref.ref in self.raise_on:
            raise LookupError(f"artifact {SECRET}")
        if ref.ref in self.wrong_type_on:
            return "not-bytes"  # type: ignore[return-value]
        if ref.ref in self.override:
            return self.override[ref.ref]
        return self._content[ref.ref]


class FakeSchemaSource:
    """Test-only schema registry binding exact (name, version) pairs."""

    def __init__(self, registry: dict) -> None:
        self._registry = dict(registry)
        self.reads = 0

    def read(self, schema: SchemaIdentity) -> bytes:
        self.reads += 1
        return self._registry[(schema.name, schema.version)]


class NameOnlySchemaSource:
    """Test-only version-blind source demonstrating the port's duty."""

    def __init__(self, by_name: dict[str, bytes]) -> None:
        self._by_name = dict(by_name)
        self.reads = 0

    def read(self, schema: SchemaIdentity) -> bytes:
        self.reads += 1
        return self._by_name[schema.name]


class HermeticVerifier:
    """Test-only trusted port: authenticates execution/fallback JSON.

    Demonstrates the verifier's own responsibility: it binds task,
    invocation, prompt and code identity, requested/effective model,
    attempt times, and every output reference/digest to this
    invocation, and treats an explicit fallback layer/reason
    (including NONE) as required evidence. Hash equality alone is not
    authentication, so structurally valid but cross-invocation
    evidence is rejected here, not by the kernel.
    """

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.respond: object = _NO_OVERRIDE

    def verify(
        self,
        task: AgentTask,
        result: AgentResult,
        execution: bytes,
        fallback: bytes | None,
    ) -> bool:
        self.calls.append((task, result, execution, fallback))
        if self.respond is not _NO_OVERRIDE:
            if isinstance(self.respond, BaseException):
                raise self.respond
            return self.respond  # type: ignore[return-value]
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
    """Test-only trusted port: authoritative schema/subject/cutoff check.

    Demonstrates the validator's own responsibility: validate the
    complete output tuple against the exact schema bytes (a known
    schema name, every required key present, subject bound to the
    task) and reject evidence later than the task's inclusive
    ``decision_cutoff`` — an evidence boundary, not a second
    invocation deadline and not new research policy.
    """

    def __init__(self, known: frozenset[str] = frozenset({SCHEMA_NAME})):
        self._known = known
        self.calls: list[tuple] = []
        self.respond: object = _NO_OVERRIDE

    def validate(
        self,
        task: AgentTask,
        schema: bytes,
        outputs: tuple[ArtifactContent, ...],
    ) -> bool:
        self.calls.append((task, schema, outputs))
        if self.respond is not _NO_OVERRIDE:
            if isinstance(self.respond, BaseException):
                raise self.respond
            return self.respond  # type: ignore[return-value]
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


class EchoBackend:
    """Test-only backend returning one canned completed result."""

    def __init__(
        self, template: AgentResult, echo_task: bool = True
    ) -> None:
        self.template = template
        self.echo_task = echo_task
        self.calls = 0
        self.returns: list[AgentResult] = []

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        result = (
            dataclasses.replace(self.template, task=task)
            if self.echo_task
            else self.template
        )
        self.returns.append(result)
        return result


class _CyclingClock:
    """Test-only clock replaying one monotonic script per invocation."""

    def __init__(self, *reads: datetime) -> None:
        self._script = list(reads)
        self.reads = 0

    def now(self) -> datetime:
        value = self._script[self.reads % len(self._script)]
        self.reads += 1
        return value


class MultiEchoBackend:
    """Test-only backend keyed by the caller-allocated invocation id."""

    def __init__(self, templates: dict[str, AgentResult]) -> None:
        self.templates = dict(templates)
        self.calls = 0

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        template = self.templates[task.expected_provenance.invocation_id]
        return dataclasses.replace(template, task=task)


class _TimeoutBackend:
    """Test-only backend raising TimeoutError."""

    calls = 0

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        raise TimeoutError(f"transport {SECRET}")


class _ErrorBackend:
    """Test-only backend raising a sentinel-bearing RuntimeError."""

    calls = 0

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        raise RuntimeError(f"backend {SECRET}")


class _InterruptBackend:
    """Test-only backend raising a BaseException."""

    calls = 0

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        raise KeyboardInterrupt(f"stop {SECRET}")


class _JunkBackend:
    """Test-only backend returning a non-AgentResult value."""

    calls = 0

    def __init__(self, value: object) -> None:
        self.value = value

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        return self.value  # type: ignore[return-value]


class _MutatingSource(FakeArtifactSource):
    """Test-only source serving different bytes after a ref's first read."""

    def __init__(
        self, content: dict[str, bytes], flip_ref: str, flipped: bytes
    ) -> None:
        super().__init__(content)
        self._flip_ref = flip_ref
        self._flipped = flipped

    def read(self, ref: ArtifactRef) -> bytes:
        seen_before = ref.ref in self.read_log
        value = super().read(ref)
        if ref.ref == self._flip_ref and seen_before:
            return self._flipped
        return value


def _wiring(
    scene: SimpleNamespace,
    *,
    backend=None,
    clock=None,
    artifacts=None,
    schemas=None,
    evidence=None,
    validator=None,
) -> tuple[AgentGateway, SimpleNamespace]:
    parts = SimpleNamespace(
        backend=backend if backend is not None else EchoBackend(scene.result),
        clock=clock
        if clock is not None
        else FakeClock(T1, T2, T3, T4, T5, T6, T7),
        artifacts=artifacts
        if artifacts is not None
        else FakeArtifactSource(scene.artifacts),
        schemas=schemas
        if schemas is not None
        else FakeSchemaSource(scene.registry),
        evidence=evidence if evidence is not None else HermeticVerifier(),
        validator=validator if validator is not None else HermeticValidator(),
    )
    gateway = AgentGateway(
        backend=parts.backend,
        artifacts=parts.artifacts,
        schemas=parts.schemas,
        evidence=parts.evidence,
        validator=parts.validator,
        clock=parts.clock,
    )
    return gateway, parts


# ----------------------------------------------------------------------
# Matrix 1: acceptance paths, interchangeable backends, no retry.
# ----------------------------------------------------------------------


def test_primary_completed_result_accepted_with_exact_bundle() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    bundle = outcome.bundle
    assert bundle is not None
    assert bundle.result is parts.backend.returns[0]
    assert bundle.schema is scene.schema_bytes
    assert len(bundle.outputs) == 1
    assert bundle.outputs[0].ref == scene.result.outputs[0].artifact
    assert bundle.outputs[0].content is scene.artifacts["run-42-output"]
    assert bundle.checked_at == T7
    assert parts.backend.calls == 1
    assert parts.schemas.reads == 1
    assert parts.artifacts.read_log == ["run-42-execution", "run-42-output"]
    assert len(parts.evidence.calls) == 1
    assert len(parts.validator.calls) == 1
    # dispatch, post-return, post-schema, post-execution, post-output,
    # post-verifier, post-validator reads.
    assert parts.clock.reads == 7


def test_unvalidated_and_valid_take_identical_route() -> None:
    for state in (ValidationState.UNVALIDATED, ValidationState.VALID):
        scene = _build_scene(validation_state=state)
        gateway, parts = _wiring(scene)

        outcome = gateway.run(scene.task)

        assert outcome.reason is GatewayReason.ACCEPTED, state
        assert len(parts.validator.calls) == 1, state
        assert parts.clock.reads == 7, state


def test_two_interchangeable_hermetic_backends_accepted() -> None:
    scene = _build_scene()
    first, first_parts = _wiring(scene)
    second, second_parts = _wiring(scene, backend=EchoBackend(scene.result))

    assert first.run(scene.task).reason is GatewayReason.ACCEPTED
    assert second.run(scene.task).reason is GatewayReason.ACCEPTED
    assert first_parts.backend.calls == 1
    assert second_parts.backend.calls == 1


def test_declared_native_fallback_accepted_with_explicit_proof() -> None:
    scene = _build_scene(
        effective=FALLBACK_MODEL,
        fallback=(FallbackLayer.NATIVE_PROVIDER, FallbackReason.TIMEOUT),
    )
    gateway, parts = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert parts.artifacts.read_log == [
        "run-42-execution",
        "run-42-proof",
        "run-42-output",
    ]
    task_arg, result_arg, execution_arg, fallback_arg = (
        parts.evidence.calls[0]
    )
    assert task_arg is scene.task
    assert result_arg is parts.backend.returns[0]
    assert execution_arg is scene.artifacts["run-42-execution"]
    assert fallback_arg is scene.artifacts["run-42-proof"]


def test_declared_semantic_fallback_accepted() -> None:
    scene = _build_scene(
        effective=FALLBACK_MODEL,
        fallback=(
            FallbackLayer.SEMANTIC_RETRY,
            FallbackReason.INVALID_ARTIFACT,
        ),
    )
    gateway, parts = _wiring(scene)

    assert gateway.run(scene.task).reason is GatewayReason.ACCEPTED
    assert parts.clock.reads == 8


def test_valid_self_report_cannot_skip_validation() -> None:
    scene = _build_scene(validation_state=ValidationState.VALID)
    validator = HermeticValidator()
    validator.respond = False
    gateway, parts = _wiring(scene, validator=validator)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.VALIDATION_ERROR
    assert outcome.bundle is None
    assert len(parts.validator.calls) == 1


def test_no_invented_retry_and_fresh_invocation_per_run() -> None:
    scene = _build_scene()
    other = dataclasses.replace(
        scene.task,
        expected_provenance=ExpectedProvenance(
            "inv-9b2c", PROMPT, "b" * 40
        ),
    )
    other_scene = _build_scene(
        task=other, execution_ref_id="inv-9b2c-execution"
    )
    backend = MultiEchoBackend(
        {"inv-7f3a": scene.result, "inv-9b2c": other_scene.result}
    )
    gateway, _ = _wiring(
        scene,
        backend=backend,
        clock=_CyclingClock(T1, T2, T3, T4, T5, T6, T7),
        artifacts=FakeArtifactSource(
            {**scene.artifacts, **other_scene.artifacts}
        ),
    )

    first = gateway.run(scene.task)
    second = gateway.run(other)

    assert first.reason is GatewayReason.ACCEPTED
    assert second.reason is GatewayReason.ACCEPTED
    assert backend.calls == 2


def test_failed_attempt_is_terminal_no_retry() -> None:
    scene = _build_scene()
    backend = EchoBackend(
        _attempt_result(ResultStatus.FAILED, (SafeErrorCode.PROVIDER,))
    )
    gateway, parts = _wiring(scene, backend=backend)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.BACKEND_FAILED
    assert outcome.bundle is None
    assert backend.calls == 1


# ----------------------------------------------------------------------
# Matrix 2: task identity, result envelope, backend failure paths.
# ----------------------------------------------------------------------


class _SubAgentTask(AgentTask):
    """Plain AgentTask subclass."""


def test_non_exact_task_rejected_before_dependency_calls() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(scene)
    fields = {
        field: getattr(scene.task, field)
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
    subclass_task = _SubAgentTask(**fields)

    with pytest.raises(ValueError, match="task must be an AgentTask"):
        gateway.run(subclass_task)  # type: ignore[arg-type]

    assert parts.clock.reads == 0
    assert parts.backend.calls == 0
    assert parts.schemas.reads == 0


def test_non_exact_task_rejection_is_secret_safe() -> None:
    scene = _build_scene()
    gateway, _ = _wiring(scene)

    class _PayloadError(Exception):
        pass

    try:
        raise _PayloadError(SECRET)
    except _PayloadError:
        with pytest.raises(ValueError) as excinfo:
            gateway.run(f"{SECRET}-task")  # type: ignore[arg-type]

    message = str(excinfo.value)
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert SECRET not in message
    assert SECRET not in rendered
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


TASK_FIELD_VARIANTS = (
    ("task_id", {"identity": TaskIdentity("task-2", "t24_research", "cand-9")}),
    ("task_type", {"identity": TaskIdentity("task-1", "t24_probe", "cand-9")}),
    (
        "subject_id",
        {"identity": TaskIdentity("task-1", "t24_research", "cand-10")},
    ),
    (
        "primary_provider",
        {
            "model_request": ModelRequest(
                primary=ModelIdentity("other", "research-pro"),
                capability="deep-research",
                fallbacks=(FALLBACK_MODEL,),
            )
        },
    ),
    (
        "primary_model",
        {
            "model_request": ModelRequest(
                primary=ModelIdentity("openclaw", "research-max"),
                capability="deep-research",
                fallbacks=(FALLBACK_MODEL,),
            )
        },
    ),
    (
        "capability",
        {
            "model_request": ModelRequest(
                primary=PRIMARY,
                capability="fast-research",
                fallbacks=(FALLBACK_MODEL,),
            )
        },
    ),
    (
        "fallbacks",
        {
            "model_request": ModelRequest(
                primary=PRIMARY, capability="deep-research", fallbacks=()
            )
        },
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
    TASK_FIELD_VARIANTS,
    ids=[variant[0] for variant in TASK_FIELD_VARIANTS],
)
def test_every_task_field_independently_mismatched(field, overrides) -> None:
    # A sibling/prior invocation result echoing a variant task must
    # never be accepted for the submitted task.
    scene = _build_scene(task=_task(**overrides))
    gateway, parts = _wiring(
        _build_scene(),
        backend=EchoBackend(scene.result, echo_task=False),
    )

    outcome = gateway.run(_task())

    assert outcome.reason is GatewayReason.TASK_MISMATCH, field
    assert outcome.bundle is None
    assert parts.backend.calls == 1
    assert parts.schemas.reads == 0


def test_equal_reconstructed_task_accepted() -> None:
    scene = _build_scene()
    backend = EchoBackend(scene.result, echo_task=False)
    gateway, _ = _wiring(scene, backend=backend)

    outcome = gateway.run(_task())

    assert outcome.reason is GatewayReason.ACCEPTED
    assert outcome.bundle.result.task is scene.task


class _SubAgentResult(AgentResult):
    """Plain AgentResult subclass."""


def test_wrong_result_type_rejected_safely() -> None:
    scene = _build_scene()
    exact = scene.result
    subclass_result = _SubAgentResult(
        **{
            field.name: getattr(exact, field.name)
            for field in dataclasses.fields(AgentResult)
        }
    )
    for junk in (
        {"task_id": "task-1"},
        [scene.result],
        "result",
        None,
        subclass_result,
    ):
        gateway, _ = _wiring(scene, backend=_JunkBackend(junk))
        outcome = gateway.run(scene.task)
        assert outcome.reason is GatewayReason.INVALID_RESULT, junk
        assert outcome.bundle is None


def test_failed_timeout_cancelled_map_closed_reasons() -> None:
    scene = _build_scene()
    cases = (
        (
            ResultStatus.FAILED,
            (SafeErrorCode.PROVIDER,),
            GatewayReason.BACKEND_FAILED,
        ),
        (
            ResultStatus.TIMED_OUT,
            (SafeErrorCode.TIMEOUT,),
            GatewayReason.BACKEND_TIMEOUT,
        ),
        (
            ResultStatus.CANCELLED,
            (SafeErrorCode.CANCELLED,),
            GatewayReason.BACKEND_CANCELLED,
        ),
    )
    for status, errors, reason in cases:
        backend = EchoBackend(_attempt_result(status, errors))
        gateway, parts = _wiring(scene, backend=backend)

        outcome = gateway.run(scene.task)

        assert outcome.reason is reason, status
        assert outcome.bundle is None
        assert parts.schemas.reads == 0
        assert parts.artifacts.read_log == []
        assert parts.evidence.calls == []
        assert parts.validator.calls == []


def test_backend_exception_paths_map_closed_reasons() -> None:
    scene = _build_scene()
    for backend, reason in (
        (_TimeoutBackend(), GatewayReason.BACKEND_TIMEOUT),
        (_ErrorBackend(), GatewayReason.BACKEND_ERROR),
    ):
        gateway, parts = _wiring(scene, backend=backend)
        outcome = gateway.run(scene.task)
        assert outcome.reason is reason
        assert SECRET not in repr(outcome)
        assert SECRET not in str(outcome)
        assert parts.backend.calls == 1
        assert parts.schemas.reads == 0


def test_base_exception_propagates_returning_no_bundle() -> None:
    scene = _build_scene()
    backend = _InterruptBackend()
    gateway, parts = _wiring(scene, backend=backend)

    with pytest.raises(KeyboardInterrupt):
        gateway.run(scene.task)

    assert parts.clock.reads == 1
    assert parts.schemas.reads == 0


def test_declared_invalid_output_rejects_without_reads() -> None:
    scene = _build_scene(validation_state=ValidationState.INVALID)
    gateway, parts = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.INVALID_OUTPUT
    assert outcome.bundle is None
    assert parts.schemas.reads == 0
    assert parts.artifacts.read_log == []
    assert parts.evidence.calls == []
    assert parts.validator.calls == []


# ----------------------------------------------------------------------
# Matrix 3: clock, deadline, and timing boundaries.
# ----------------------------------------------------------------------


def test_before_creation_rejects_not_started_zero_calls() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(CREATED - MICROSECOND, T2)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.NOT_STARTED
    assert outcome.bundle is None
    assert parts.backend.calls == 0
    assert parts.clock.reads == 1


def test_creation_equality_proceeds() -> None:
    scene = _build_scene()
    gateway, _ = _wiring(scene, clock=FakeClock(CREATED, T2, T3, T4, T5, T6))

    assert gateway.run(scene.task).reason is GatewayReason.ACCEPTED


@pytest.mark.parametrize(
    "offset", [timedelta(0), MICROSECOND, timedelta(minutes=5)]
)
def test_pre_dispatch_deadline_rejects_zero_calls(offset) -> None:
    scene = _build_scene()
    gateway, parts = _wiring(scene, clock=FakeClock(DEADLINE + offset))

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED
    assert parts.backend.calls == 0


def test_post_return_deadline_equality_outranks_timely_self_report() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(DEADLINE - MICROSECOND, DEADLINE)
    )

    outcome = gateway.run(scene.task)

    # The result self-reports finishing at 08:40, comfortably early,
    # but the observed return time touches the deadline.
    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED
    assert outcome.bundle is None
    assert parts.backend.calls == 1
    assert parts.schemas.reads == 0


def test_deadline_expiry_outranks_backend_exception() -> None:
    scene = _build_scene()
    gateway, _ = _wiring(
        scene, backend=_ErrorBackend(), clock=FakeClock(T1, DEADLINE)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED


def test_clock_error_outranks_backend_exception() -> None:
    scene = _build_scene()

    class _FailSecondRead(FakeClock):
        """Test-only clock failing exactly on its second read."""

        def now(self) -> datetime:
            if self.reads == 1:
                raise RuntimeError(f"clock {SECRET}")
            return super().now()

    gateway, _ = _wiring(
        scene, backend=_ErrorBackend(), clock=_FailSecondRead(T1)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.CLOCK_ERROR
    assert outcome.bundle is None


def test_invalid_clock_values_reject_closed() -> None:
    scene = _build_scene()
    for clock in (_NaiveClock(), _OffsetClock(), _TextClock(), _RaisingClock()):
        gateway, parts = _wiring(scene, clock=clock)
        outcome = gateway.run(scene.task)
        assert outcome.reason is GatewayReason.CLOCK_ERROR
        assert outcome.bundle is None
        assert parts.backend.calls == 0


def test_backward_clock_after_return_rejects() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(T1, T1 - MICROSECOND)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.CLOCK_ERROR
    assert parts.backend.calls == 1


def test_started_before_dispatch_rejects_invalid_timing() -> None:
    scene = _build_scene(started_at=T1 - MICROSECOND)
    gateway, _ = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.INVALID_TIMING
    assert outcome.bundle is None


def test_finished_after_observed_return_rejects_invalid_timing() -> None:
    scene = _build_scene(finished_at=T2 + MICROSECOND)
    gateway, _ = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.INVALID_TIMING


def test_observed_interval_equality_accepted() -> None:
    scene = _build_scene(started_at=T1, finished_at=T2)
    gateway, _ = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert outcome.bundle.checked_at == T7


def test_reason_precedence_type_snapshot_timing() -> None:
    scene = _build_scene()
    # A subclass result is rejected by type before any snapshot check.
    subclass_result = _SubAgentResult(
        **{
            field.name: getattr(scene.result, field.name)
            for field in dataclasses.fields(AgentResult)
        }
    )
    gateway, _ = _wiring(scene, backend=_JunkBackend(subclass_result))
    assert gateway.run(scene.task).reason is GatewayReason.INVALID_RESULT

    # A mismatched snapshot outranks an impossible interval.
    variant = _build_scene(
        task=_task(identity=TaskIdentity("task-2", "t24_research", "cand-9")),
        started_at=T1 - MICROSECOND,
    )
    gateway, _ = _wiring(
        scene, backend=EchoBackend(variant.result, echo_task=False)
    )
    assert gateway.run(scene.task).reason is GatewayReason.TASK_MISMATCH

    # An impossible interval outranks a non-completed status.
    early = _attempt_result(
        ResultStatus.FAILED,
        (SafeErrorCode.PROVIDER,),
        started_at=T1 - MICROSECOND,
    )
    gateway, _ = _wiring(scene, backend=EchoBackend(early))
    assert gateway.run(scene.task).reason is GatewayReason.INVALID_TIMING


# ----------------------------------------------------------------------
# Matrix 4: expiry at every port boundary; no partial acceptance.
# ----------------------------------------------------------------------


def test_expiry_after_schema_read_prevents_artifact_calls() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(T1, T2, DEADLINE)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED
    assert outcome.bundle is None
    assert parts.schemas.reads == 1
    assert parts.artifacts.read_log == []
    assert parts.evidence.calls == []
    assert parts.validator.calls == []


def test_expiry_after_artifact_read_prevents_further_calls() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(T1, T2, T3, DEADLINE)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED
    assert parts.artifacts.read_log == ["run-42-execution"]
    assert parts.evidence.calls == []
    assert parts.validator.calls == []


def test_expiry_after_verifier_prevents_validation() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(T1, T2, T3, T4, T5, DEADLINE)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED
    assert len(parts.evidence.calls) == 1
    assert parts.validator.calls == []
    assert outcome.bundle is None


def test_expiry_after_validator_prevents_acceptance() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(T1, T2, T3, T4, T5, T6, DEADLINE)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED
    assert len(parts.validator.calls) == 1
    assert outcome.bundle is None


def test_backward_clock_mid_phase_prevents_further_calls() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(
        scene, clock=FakeClock(T1, T2, T3, T3 - MICROSECOND)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.CLOCK_ERROR
    assert outcome.bundle is None
    assert parts.artifacts.read_log == ["run-42-execution"]
    assert parts.validator.calls == []


def test_clock_failure_after_port_call_outranks_port_exception() -> None:
    scene = _build_scene()
    artifacts = FakeArtifactSource(scene.artifacts)
    artifacts.raise_on = {"run-42-execution"}
    gateway, _ = _wiring(
        scene,
        artifacts=artifacts,
        clock=FakeClock(T1, T2, T3, DEADLINE),
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.DEADLINE_EXPIRED


# ----------------------------------------------------------------------
# Matrix 5: schema, artifact, evidence, and validation failures.
# ----------------------------------------------------------------------


def test_unknown_schema_rejects_schema_error() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(scene, schemas=FakeSchemaSource({}))

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.SCHEMA_ERROR
    assert outcome.bundle is None
    assert parts.schemas.reads == 1
    assert parts.artifacts.read_log == []
    assert parts.validator.calls == []


class _TextSchemaSource:
    """Test-only schema source returning non-bytes."""

    reads = 0

    def read(self, schema: SchemaIdentity) -> bytes:
        self.reads += 1
        return f"{SECRET}-schema"  # type: ignore[return-value]


def test_schema_wrong_type_rejects_schema_error() -> None:
    scene = _build_scene()
    gateway, _ = _wiring(scene, schemas=_TextSchemaSource())

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.SCHEMA_ERROR
    assert SECRET not in repr(outcome)


def test_schema_digest_mismatch_rejects() -> None:
    scene = _build_scene()
    tampered = FakeSchemaSource(
        {(SCHEMA_NAME, SCHEMA_VERSION): b'{"name": "tampered"}'}
    )
    gateway, parts = _wiring(scene, schemas=tampered)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.SCHEMA_HASH_MISMATCH
    assert outcome.bundle is None
    assert parts.artifacts.read_log == []


def test_version_blind_schema_source_is_a_trusted_port_gap() -> None:
    # The kernel checks exact bytes and digest only; binding the
    # schema NAME and VERSION to the trusted registry is the source's
    # responsibility. A version-blind source serving the right bytes
    # for a wrong version therefore passes the kernel's digest check —
    # demonstrated here with permissive verifier/validator so only the
    # kernel's own checks are exercised.
    wrong_version = SchemaIdentity(
        SCHEMA_NAME, SCHEMA_VERSION + 1, SCHEMA.sha256
    )
    scene = _build_scene(output_schema=wrong_version)
    assert scene.task.output_schema is wrong_version
    source = NameOnlySchemaSource({SCHEMA_NAME: SCHEMA_BYTES})
    evidence = HermeticVerifier()
    evidence.respond = True
    validator = HermeticValidator()
    validator.respond = True
    gateway, _ = _wiring(
        scene, schemas=source, evidence=evidence, validator=validator
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    # The exact-registry source closes that gap with schema_error.
    binding = FakeSchemaSource({(SCHEMA_NAME, SCHEMA_VERSION): SCHEMA_BYTES})
    gateway, _ = _wiring(
        scene,
        schemas=binding,
        evidence=evidence,
        validator=validator,
    )
    assert gateway.run(scene.task).reason is GatewayReason.SCHEMA_ERROR


def test_missing_artifact_rejects_artifact_error_not_schema_diagnosis():
    scene = _build_scene()
    artifacts = FakeArtifactSource(
        {"run-42-execution": scene.artifacts["run-42-execution"]}
    )
    gateway, parts = _wiring(scene, artifacts=artifacts)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ARTIFACT_ERROR
    assert outcome.bundle is None
    assert parts.validator.calls == []
    assert parts.evidence.calls == []


def test_artifact_wrong_type_rejects_artifact_error() -> None:
    scene = _build_scene()
    artifacts = FakeArtifactSource(scene.artifacts)
    artifacts.wrong_type_on = {"run-42-output"}
    gateway, _ = _wiring(scene, artifacts=artifacts)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ARTIFACT_ERROR
    assert SECRET not in repr(outcome)


def test_artifact_digest_mismatch_rejects() -> None:
    scene = _build_scene()
    artifacts = FakeArtifactSource(scene.artifacts)
    artifacts.override = {
        "run-42-output": _output_content(subject_id="cand-9-spoofed")
    }
    gateway, _ = _wiring(scene, artifacts=artifacts)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ARTIFACT_HASH_MISMATCH
    assert outcome.bundle is None


def test_same_ref_conflicting_digest_across_roles_rejects() -> None:
    shared_id = "run-42-shared"
    execution = b'{"execution": true}'
    output = b'{"output": true}'
    conflicting = ArtifactRef(shared_id, _digest(output))
    scene = _build_scene()
    result = dataclasses.replace(
        scene.result,
        provenance=dataclasses.replace(
            scene.result.provenance,
            execution=ArtifactRef(shared_id, _digest(execution)),
        ),
        outputs=(OutputArtifact(schema=SCHEMA, artifact=conflicting),),
    )
    gateway, parts = _wiring(
        scene, backend=EchoBackend(result, echo_task=False)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ARTIFACT_REF_CONFLICT
    assert outcome.bundle is None
    assert parts.schemas.reads == 1
    assert parts.artifacts.read_log == []


def test_fallback_proof_ref_conflict_rejects() -> None:
    shared_id = "run-42-dup"
    proof = b'{"layer": "native_provider", "reason": "timeout"}'
    output = b'{"output": true}'
    scene = _build_scene()
    result = dataclasses.replace(
        scene.result,
        provenance=dataclasses.replace(
            scene.result.provenance,
            effective=FALLBACK_MODEL,
        ),
        fallback_evidence=FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            FallbackReason.TIMEOUT,
            ArtifactRef(shared_id, _digest(proof)),
        ),
        outputs=(
            OutputArtifact(
                schema=SCHEMA, artifact=ArtifactRef(shared_id, _digest(output))
            ),
        ),
    )
    gateway, parts = _wiring(
        scene, backend=EchoBackend(result, echo_task=False)
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ARTIFACT_REF_CONFLICT
    assert parts.artifacts.read_log == []


def test_same_ref_same_digest_read_once_and_shared() -> None:
    shared = b'{"shared": true}'
    shared_ref = ArtifactRef("run-42-shared", _digest(shared))
    scene = _build_scene()
    result = dataclasses.replace(
        scene.result,
        provenance=dataclasses.replace(
            scene.result.provenance, execution=shared_ref
        ),
        outputs=(OutputArtifact(schema=SCHEMA, artifact=shared_ref),),
    )
    evidence = HermeticVerifier()
    evidence.respond = True
    validator = HermeticValidator()
    validator.respond = True
    artifacts = FakeArtifactSource({"run-42-shared": shared})
    gateway, parts = _wiring(
        scene,
        backend=EchoBackend(result, echo_task=False),
        artifacts=artifacts,
        evidence=evidence,
        validator=validator,
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert parts.artifacts.read_log == ["run-42-shared"]
    assert outcome.bundle.outputs[0].content is shared


def test_verifier_false_rejects_evidence_rejected() -> None:
    scene = _build_scene()
    evidence = HermeticVerifier()
    evidence.respond = False
    gateway, parts = _wiring(scene, evidence=evidence)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.EVIDENCE_REJECTED
    assert outcome.bundle is None
    assert parts.validator.calls == []


@pytest.mark.parametrize("verdict", [1, 0, "pass", None, [True]])
def test_verifier_truthy_non_bool_rejects_evidence_error(verdict) -> None:
    scene = _build_scene()
    evidence = HermeticVerifier()
    evidence.respond = verdict
    gateway, _ = _wiring(scene, evidence=evidence)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.EVIDENCE_ERROR


def test_verifier_exception_rejects_evidence_error() -> None:
    scene = _build_scene()
    evidence = HermeticVerifier()
    evidence.respond = RuntimeError(f"verify {SECRET}")
    gateway, _ = _wiring(scene, evidence=evidence)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.EVIDENCE_ERROR
    assert SECRET not in repr(outcome)
    assert SECRET not in str(outcome)


def test_cross_invocation_execution_evidence_rejected_by_verifier() -> None:
    # Digest-consistent execution bytes naming another invocation:
    # the kernel cannot detect this (hash equality is not
    # authentication); the trusted verifier port must.
    foreign_task = _task(
        expected_provenance=ExpectedProvenance(
            "inv-other", PROMPT, "b" * 40
        )
    )
    foreign_execution = _execution_content(
        foreign_task,
        PRIMARY,
        STARTED,
        FINISHED,
        [[ref.artifact.ref, ref.artifact.sha256]
         for ref in _build_scene().result.outputs],
    )
    scene = _build_scene()
    result = dataclasses.replace(
        scene.result,
        provenance=dataclasses.replace(
            scene.result.provenance,
            execution=ArtifactRef(
                "run-42-execution", _digest(foreign_execution)
            ),
        ),
    )
    artifacts = FakeArtifactSource(
        {**scene.artifacts, "run-42-execution": foreign_execution}
    )
    gateway, parts = _wiring(
        scene,
        backend=EchoBackend(result, echo_task=False),
        artifacts=artifacts,
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.EVIDENCE_REJECTED
    assert parts.validator.calls == []


def test_fallback_proof_disagreement_rejected_by_verifier() -> None:
    # The proof bytes declare a different layer than the result.
    lying_proof = json.dumps(
        {"layer": "semantic_retry", "reason": "invalid_artifact"},
        sort_keys=True,
    ).encode("utf-8")
    scene = _build_scene(
        effective=FALLBACK_MODEL,
        fallback=(FallbackLayer.NATIVE_PROVIDER, FallbackReason.TIMEOUT),
    )
    result = dataclasses.replace(
        scene.result,
        fallback_evidence=FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER,
            FallbackReason.TIMEOUT,
            ArtifactRef("run-42-proof", _digest(lying_proof)),
        ),
    )
    artifacts = FakeArtifactSource(
        {**scene.artifacts, "run-42-proof": lying_proof}
    )
    gateway, parts = _wiring(
        scene,
        backend=EchoBackend(result, echo_task=False),
        artifacts=artifacts,
        clock=FakeClock(T1, T2, T3, T4, T5, T6, T7),
    )

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.EVIDENCE_REJECTED


@pytest.mark.parametrize("verdict", [False, 1, 0, "no", None, [False]])
def test_validator_non_true_rejects_validation_error(verdict) -> None:
    scene = _build_scene()
    validator = HermeticValidator()
    validator.respond = verdict
    gateway, parts = _wiring(scene, validator=validator)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.VALIDATION_ERROR
    assert outcome.bundle is None
    assert len(parts.validator.calls) == 1


def test_validator_exception_rejects_validation_error() -> None:
    scene = _build_scene()
    validator = HermeticValidator()
    validator.respond = RuntimeError(f"validate {SECRET}")
    gateway, _ = _wiring(scene, validator=validator)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.VALIDATION_ERROR
    assert SECRET not in repr(outcome)
    assert SECRET not in str(outcome)


# ----------------------------------------------------------------------
# Matrix 6: exact byte binding, all-or-none, and read caching.
# ----------------------------------------------------------------------


def test_accepted_bytes_are_the_validator_input() -> None:
    scene = _build_scene()
    gateway, parts = _wiring(scene)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    call_task, call_schema, call_outputs = parts.validator.calls[0]
    assert call_task is scene.task
    assert call_schema is scene.schema_bytes
    assert call_outputs is outcome.bundle.outputs
    assert call_outputs[0] is outcome.bundle.outputs[0]
    verify_task, verify_result, execution_arg, fallback_arg = (
        parts.evidence.calls[0]
    )
    assert verify_task is scene.task
    assert verify_result is parts.backend.returns[0]
    assert execution_arg is scene.artifacts["run-42-execution"]
    assert fallback_arg is None


def test_multi_output_all_or_none() -> None:
    scene = _build_scene(
        output_specs=(
            ("run-42-output-a", None),
            ("run-42-output-b", _output_content(evidence_time=CUTOFF)),
        )
    )
    gateway, parts = _wiring(scene)
    assert gateway.run(scene.task).reason is GatewayReason.ACCEPTED

    missing = FakeArtifactSource(
        {
            key: value
            for key, value in scene.artifacts.items()
            if key != "run-42-output-b"
        }
    )
    gateway, parts = _wiring(scene, artifacts=missing)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ARTIFACT_ERROR
    assert outcome.bundle is None
    assert parts.validator.calls == []
    assert parts.evidence.calls == []


def test_source_changed_after_read_cannot_substitute_output() -> None:
    scene = _build_scene()
    flipped = _output_content(subject_id="cand-9-flipped")
    artifacts = _MutatingSource(
        scene.artifacts, "run-42-output", flipped
    )
    gateway, _ = _wiring(scene, artifacts=artifacts)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert artifacts.read_log.count("run-42-output") == 1
    # The accepted bytes are the exact first-read bytes that were
    # hashed and validated; the source never gets a second chance.
    assert outcome.bundle.outputs[0].content is (
        scene.artifacts["run-42-output"]
    )


def test_outputs_never_reread_after_validation() -> None:
    scene = _build_scene()
    artifacts = FakeArtifactSource(scene.artifacts)
    gateway, _ = _wiring(scene, artifacts=artifacts)

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.ACCEPTED
    assert artifacts.read_log == ["run-42-execution", "run-42-output"]


# ----------------------------------------------------------------------
# Matrix 7: the hermetic validator's schema/subject/cutoff contract.
# ----------------------------------------------------------------------


def test_cutoff_equality_accepted_one_microsecond_after_rejected() -> None:
    equal = _build_scene(evidence_time=CUTOFF)
    gateway, _ = _wiring(equal)
    assert gateway.run(equal.task).reason is GatewayReason.ACCEPTED

    late = _build_scene(evidence_time=CUTOFF + MICROSECOND)
    gateway, _ = _wiring(late)
    outcome = gateway.run(late.task)
    assert outcome.reason is GatewayReason.VALIDATION_ERROR
    assert outcome.bundle is None


def test_retrospective_cutoff_supported_as_evidence_boundary() -> None:
    retrospective = CREATED - timedelta(hours=1)
    task = _task(decision_cutoff=retrospective)
    equal = _build_scene(
        task=task, evidence_time=retrospective
    )
    gateway, _ = _wiring(equal)
    assert gateway.run(task).reason is GatewayReason.ACCEPTED

    late = _build_scene(task=task, evidence_time=retrospective + MICROSECOND)
    gateway, _ = _wiring(late)
    assert gateway.run(task).reason is GatewayReason.VALIDATION_ERROR


def test_incomplete_payload_rejected_by_validator() -> None:
    scene = _build_scene(
        output_specs=(
            ("run-42-output", _output_content(drop_keys=("ranking",))),
        )
    )
    gateway, _ = _wiring(scene)

    assert gateway.run(scene.task).reason is GatewayReason.VALIDATION_ERROR


def test_unknown_schema_name_rejected_by_validator() -> None:
    other = SchemaIdentity(
        "other_schema", 1, _digest(OTHER_SCHEMA_BYTES)
    )
    scene = _build_scene(output_schema=other)
    registry = {("other_schema", 1): OTHER_SCHEMA_BYTES}
    gateway, _ = _wiring(scene, schemas=FakeSchemaSource(registry))

    outcome = gateway.run(scene.task)

    assert outcome.reason is GatewayReason.VALIDATION_ERROR


def test_wrong_subject_binding_rejected_by_validator() -> None:
    scene = _build_scene(subject_id="cand-10")
    gateway, _ = _wiring(scene)

    assert gateway.run(scene.task).reason is GatewayReason.VALIDATION_ERROR


def test_malformed_output_bytes_rejected_by_validator() -> None:
    scene = _build_scene(
        output_specs=(("run-42-output", b"not json"),)
    )
    gateway, _ = _wiring(scene)

    assert gateway.run(scene.task).reason is GatewayReason.VALIDATION_ERROR


# ----------------------------------------------------------------------
# Matrix 8: strict records, injection, surface, and isolation.
# ----------------------------------------------------------------------


def test_gateway_reason_vocabulary_is_exact() -> None:
    assert [reason.value for reason in GatewayReason] == [
        "accepted",
        "not_started",
        "deadline_expired",
        "clock_error",
        "backend_timeout",
        "backend_error",
        "invalid_result",
        "task_mismatch",
        "invalid_timing",
        "backend_failed",
        "backend_cancelled",
        "invalid_output",
        "artifact_error",
        "artifact_hash_mismatch",
        "artifact_ref_conflict",
        "schema_error",
        "schema_hash_mismatch",
        "evidence_error",
        "evidence_rejected",
        "validation_error",
    ]
    # Cross-enum safety: raw strings never coerce.
    with pytest.raises(ValueError):
        GatewayOutcome(reason="accepted")  # type: ignore[arg-type]


def _accepted_bundle() -> ValidatedBundle:
    scene = _build_scene()
    gateway, _ = _wiring(scene)
    outcome = gateway.run(scene.task)
    assert outcome.bundle is not None
    return outcome.bundle


class _SubArtifactRef(ArtifactRef):
    """Plain ArtifactRef subclass."""


class _SubBytes(bytes):
    """bytes subclass."""


class _SubValidatedBundle(ValidatedBundle):
    """Plain ValidatedBundle subclass."""


def test_artifact_content_strict_construction() -> None:
    content = _output_content()
    ref = ArtifactRef("run-42-output", _digest(content))
    assert ArtifactContent(ref, content).content is content

    with pytest.raises(ValueError, match="ref must be an ArtifactRef"):
        ArtifactContent("run-42-output", content)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="ref must be an ArtifactRef"):
        ArtifactContent(
            _SubArtifactRef("run-42-output", _digest(content)), content
        )
    for bad in ("text", bytearray(content), memoryview(content), 42, None):
        with pytest.raises(ValueError, match="content must be bytes"):
            ArtifactContent(ref, bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="content must be bytes"):
        ArtifactContent(ref, _SubBytes(content))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="content must match"):
        ArtifactContent(ref, b"tampered")

    record = ArtifactContent(ref, content)
    assert not hasattr(record, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.content = b"x"  # type: ignore[misc]
    assert hash(record) == hash(ArtifactContent(ref, content))


def test_validated_bundle_strict_construction() -> None:
    bundle = _accepted_bundle()
    result = bundle.result
    good = ValidatedBundle(
        result=result,
        schema=bundle.schema,
        outputs=bundle.outputs,
        checked_at=bundle.checked_at,
    )
    assert good == bundle

    # Direct construction is possible but proves structural
    # consistency only — never authorization.
    assert ValidatedBundle(
        result=result,
        schema=bundle.schema,
        outputs=bundle.outputs,
        checked_at=result.finished_at,
    ).checked_at == result.finished_at

    failed = _attempt_result(
        ResultStatus.FAILED, (SafeErrorCode.PROVIDER,), task=result.task
    )
    with pytest.raises(ValueError, match="result must be a completed"):
        ValidatedBundle(
            result=failed,  # type: ignore[arg-type]
            schema=bundle.schema,
            outputs=bundle.outputs,
            checked_at=bundle.checked_at,
        )
    invalid_scene = _build_scene(
        task=result.task, validation_state=ValidationState.INVALID
    )
    with pytest.raises(ValueError, match="result must not be declared"):
        ValidatedBundle(
            result=invalid_scene.result,
            schema=bundle.schema,
            outputs=bundle.outputs,
            checked_at=bundle.checked_at,
        )
    with pytest.raises(ValueError, match="schema must be bytes"):
        ValidatedBundle(
            result=result,
            schema="schema",  # type: ignore[arg-type]
            outputs=bundle.outputs,
            checked_at=bundle.checked_at,
        )
    with pytest.raises(ValueError, match="schema must match"):
        ValidatedBundle(
            result=result,
            schema=b'{"tampered": true}',
            outputs=bundle.outputs,
            checked_at=bundle.checked_at,
        )
    with pytest.raises(ValueError, match="outputs must be a tuple"):
        ValidatedBundle(
            result=result,
            schema=bundle.schema,
            outputs=list(bundle.outputs),  # type: ignore[arg-type]
            checked_at=bundle.checked_at,
        )
    with pytest.raises(
        ValueError, match="outputs items must be ArtifactContent"
    ):
        ValidatedBundle(
            result=result,
            schema=bundle.schema,
            outputs=(bundle.schema,),  # type: ignore[arg-type]
            checked_at=bundle.checked_at,
        )
    with pytest.raises(ValueError, match="outputs must match"):
        ValidatedBundle(
            result=result,
            schema=bundle.schema,
            outputs=(),
            checked_at=bundle.checked_at,
        )
    extra_bytes = _output_content(evidence_time=CUTOFF - timedelta(1))
    extra_content = ArtifactContent(
        ArtifactRef("run-42-extra", _digest(extra_bytes)), extra_bytes
    )
    with pytest.raises(ValueError, match="outputs must match"):
        ValidatedBundle(
            result=result,
            schema=bundle.schema,
            outputs=(extra_content,),
            checked_at=bundle.checked_at,
        )
    with pytest.raises(
        ValueError, match="checked_at must be a UTC-aware datetime"
    ):
        ValidatedBundle(
            result=result,
            schema=bundle.schema,
            outputs=bundle.outputs,
            checked_at=datetime(2026, 9, 12, 8, 49),
        )
    deadline = result.task.deadline
    for bad_at in (
        result.finished_at - MICROSECOND,
        deadline,
        deadline + MICROSECOND,
    ):
        with pytest.raises(ValueError, match="checked_at"):
            ValidatedBundle(
                result=result,
                schema=bundle.schema,
                outputs=bundle.outputs,
                checked_at=bad_at,
            )
    subclass_result = _SubAgentResult(
        **{
            field.name: getattr(result, field.name)
            for field in dataclasses.fields(AgentResult)
        }
    )
    with pytest.raises(ValueError, match="result must be an AgentResult"):
        ValidatedBundle(
            result=subclass_result,  # type: ignore[arg-type]
            schema=bundle.schema,
            outputs=bundle.outputs,
            checked_at=bundle.checked_at,
        )
    with pytest.raises(ValueError, match="bundle must be a Validated"):
        GatewayOutcome(
            reason=GatewayReason.ACCEPTED,
            bundle=_SubValidatedBundle(
                result=result,
                schema=bundle.schema,
                outputs=bundle.outputs,
                checked_at=bundle.checked_at,
            ),
        )
    assert not hasattr(bundle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        bundle.checked_at = T1  # type: ignore[misc]


def test_gateway_outcome_reason_bundle_pairing() -> None:
    bundle = _accepted_bundle()
    accepted = GatewayOutcome(reason=GatewayReason.ACCEPTED, bundle=bundle)
    assert accepted.bundle is bundle

    with pytest.raises(
        ValueError, match="reason must be a GatewayReason member"
    ):
        GatewayOutcome(reason="accepted")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reason must be a GatewayReason"):
        GatewayOutcome(reason=ResultStatus.FAILED)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="accepted requires a bundle"):
        GatewayOutcome(reason=GatewayReason.ACCEPTED)
    with pytest.raises(ValueError, match="only accepted carries a bundle"):
        GatewayOutcome(
            reason=GatewayReason.BACKEND_ERROR, bundle=bundle
        )
    with pytest.raises(ValueError, match="bundle must be a Validated"):
        GatewayOutcome(
            reason=GatewayReason.ACCEPTED, bundle="bundle"  # type: ignore[arg-type]
        )
    assert not hasattr(accepted, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        accepted.reason = GatewayReason.BACKEND_ERROR  # type: ignore[misc]


def test_gateway_requires_explicit_injection() -> None:
    scene = _build_scene()
    parts = SimpleNamespace(
        backend=EchoBackend(scene.result),
        artifacts=FakeArtifactSource(scene.artifacts),
        schemas=FakeSchemaSource(scene.registry),
        evidence=HermeticVerifier(),
        validator=HermeticValidator(),
        clock=FakeClock(T1, T2, T3, T4, T5, T6),
    )
    with pytest.raises(TypeError):
        AgentGateway(backend=parts.backend)  # type: ignore[call-arg]
    names = (
        "backend",
        "artifacts",
        "schemas",
        "evidence",
        "validator",
        "clock",
    )
    for name in names:
        kwargs = {field: getattr(parts, field) for field in names}
        kwargs[name] = None
        with pytest.raises(ValueError, match=f"{name} must be injected"):
            AgentGateway(**kwargs)  # type: ignore[arg-type]


def test_outcomes_carry_no_payload_text_for_any_failure() -> None:
    scene = _build_scene()
    sentinel_cases = []
    artifacts = FakeArtifactSource(scene.artifacts)
    artifacts.raise_on = {"run-42-output"}
    sentinel_cases.append(("artifact", artifacts))
    evidence = HermeticVerifier()
    evidence.respond = RuntimeError(f"evidence {SECRET}")
    sentinel_cases.append(("evidence", evidence))
    validator = HermeticValidator()
    validator.respond = RuntimeError(f"validate {SECRET}")
    sentinel_cases.append(("validator", validator))

    for label, port in sentinel_cases:
        gateway, _ = _wiring(
            scene,
            artifacts=port if label == "artifact" else None,
            evidence=port if label == "evidence" else None,
            validator=port if label == "validator" else None,
        )
        outcome = gateway.run(scene.task)
        assert outcome.bundle is None, label
        assert SECRET not in str(outcome), label
        assert SECRET not in repr(outcome), label

    gateway, _ = _wiring(scene, backend=_ErrorBackend())
    outcome = gateway.run(scene.task)
    assert SECRET not in repr(outcome)


def test_gateway_module_public_surface_is_exact() -> None:
    import trader.agents.gateway as gateway_module

    defined = {
        name
        for name, obj in vars(gateway_module).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None) == "trader.agents.gateway"
    }
    assert defined == {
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
    }
    # Protocols are typing contracts, not concrete classes: any object
    # with the one method satisfies them structurally.
    class _StructuralSource:
        def read(self, ref):
            return b""

    assert isinstance(_StructuralSource(), ArtifactSource)


GATEWAY_FORBIDDEN_FRAGMENTS = (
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


def test_kernel_and_fakes_do_no_io() -> None:
    kernel_source = Path(
        __file__).resolve().parents[1] / "trader" / "agents" / "gateway.py"
    sources = {"gateway.py": kernel_source.read_text(encoding="utf-8")}
    fakes = (
        FakeClock,
        _NaiveClock,
        _OffsetClock,
        _TextClock,
        _RaisingClock,
        FakeArtifactSource,
        FakeSchemaSource,
        NameOnlySchemaSource,
        HermeticVerifier,
        HermeticValidator,
        EchoBackend,
        MultiEchoBackend,
        _TimeoutBackend,
        _ErrorBackend,
        _InterruptBackend,
        _JunkBackend,
        _MutatingSource,
    )
    for fake in fakes:
        sources[fake.__name__] = inspect.getsource(fake)
    for name, source in sources.items():
        for fragment in GATEWAY_FORBIDDEN_FRAGMENTS:
            assert fragment not in source, (name, fragment)


def test_gateway_module_imports_stay_within_own_package() -> None:
    kernel_path = Path(
        __file__).resolve().parents[1] / "trader" / "agents" / "gateway.py"
    tree = ast.parse(
        kernel_path.read_text(encoding="utf-8"), filename=str(kernel_path)
    )
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    stdlib = {
        "collections.abc",
        "dataclasses",
        "datetime",
        "enum",
        "hashlib",
        "typing",
    }
    own = {
        "trader.agents.backend",
        "trader.agents.contracts",
    }
    assert imported <= stdlib | own, imported - (stdlib | own)
