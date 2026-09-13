"""V3-03B Agent Gateway validation kernel — deterministic acceptance.

This module owns exactly one authority boundary: deterministic acceptance
of one cognitive invocation's untrusted result into an immutable
in-memory :class:`ValidatedBundle`. It performs no production IO and no
promotion: durable promotion, filesystem staging, receipt persistence,
atomic writes and replay fencing are a second authority deferred to a
separately contracted slice. An accepted bundle is evidence at a point
in time — never permission to write a path, advance a job or candidate,
or trade.

``AgentGateway(backend, artifacts, schemas, evidence, validator,
clock)`` takes six explicitly injected dependencies — no defaults, no
discovery, no backend-specific branches — and ``run(task)`` executes
one closed sequence:

1. a non-exact ``AgentTask`` is rejected with a fixed safe
   ``ValueError`` from ``None`` before any dependency call (03A
   constructors are the structural boundary; reflective mutation is
   not a sandbox guarantee);
2. the trusted clock is read before dispatch: a time strictly before
   ``created_at`` rejects ``not_started`` and a time at or after
   ``deadline`` rejects ``deadline_expired``, with zero backend calls;
3. ``backend.run(task)`` is invoked exactly once — no internal retry,
   fallback execution, cancellation, queue, dedup store or scheduling;
   ``TimeoutError`` becomes ``backend_timeout`` and any other
   ``Exception`` becomes ``backend_error`` while ``BaseException``
   propagates, returning no bundle;
4. the clock is read again after return (also after an ordinary
   exception): deadline equality or later rejects regardless of a
   timely backend self-report, and a bad or backward read rejects as
   ``clock_error`` — a synchronous function cannot preempt a hung
   dependency, so transport timeout enforcement stays with the
   runtime;
5. the return must be an exact ``AgentResult`` whose full frozen task
   snapshot equals the submitted task (not only ``task_id``), with
   ``dispatch <= started <= finished <= observed return``; non-completed
   statuses yield ``backend_failed``/``backend_timeout``/
   ``backend_cancelled`` and a backend-declared INVALID result yields
   ``invalid_output`` — all without output reads or validation, while
   VALID and UNVALIDATED take the identical independent route;
6. schema bytes and execution/fallback/output artifact bytes are
   snapshotted once per exact ref (conflicting digests for one opaque
   ref across roles reject ``artifact_ref_conflict``), each byte
   payload is digest-checked by this kernel, and the clock is checked
   after every external port call — expiry or a backward clock
   prevents any further call and discards any partial output — then
   execution evidence is authenticated and the complete output tuple
   is validated; there is no partial success;
7. the last clock read (the post-validator read) is the final check
   before acceptance, and the bundle carries the same exact immutable
   bytes that were hashed and passed to the validator.

Every failure returns a closed :class:`GatewayReason` only — no
result, payload or bundle, and no exception string, payload text or
traceback ever enters an outcome. Port booleans require ``is True``,
never truthiness or coercion; port exceptions and wrong return types
fail closed into the port's own error reason. After-call clock
failure or expiry outranks that call's exception or invalid return.
Ports do not decide gateway acceptance, retry, scheduling, promotion
or domain terminality; the kernel chooses acceptance only after all
checks pass.

The composition root must supply trusted, read-only, deterministic
ports independently of backend self-report:
:class:`ArtifactSource` resolves exactly the requested opaque ref to
immutable bytes (the kernel requires exact bytes and computes SHA-256
itself); :class:`SchemaSource` supplies the exact pinned schema
definition and must bind name/version as well as hash to its trusted
registry (the kernel can only check exact bytes and digest — a
version-blind source serving matching bytes for a wrong identity is a
trusted-port failure the kernel cannot detect);
:class:`ExecutionEvidenceVerifier` independently authenticates runtime
evidence — task/invocation/prompt/code, requested and effective
identity, the explicit fallback layer/reason including NONE, attempt
times, and binding of every output reference/digest to this
invocation — and must reject missing, ambiguous, cross-session or
merely model-authored assertions, because the kernel supplies only
digest-verified evidence bytes and hash equality is not
authentication; :class:`OutputValidator` performs the authoritative
deterministic validation of the entire output set against the exact
schema and task-specific subject/input/cutoff constraints — no
backend VALID flag bypasses it, incomplete or invalid payloads,
unknown schemas and evidence later than ``task.decision_cutoff``
(cutoff inclusive; an evidence boundary, not a second invocation
deadline, so retrospective cutoffs stay supported) are its
rejections, not new research policy; :class:`GatewayClock` returns
the exact UTC datetime with reads that never move backwards. The
Protocols are typing contracts, not a sandbox: any object with the
one method satisfies them structurally.

``ArtifactContent`` binds one ``ArtifactRef`` to its exact bytes with
the digest checked on construction. ``ValidatedBundle`` re-checks a
completed non-invalid result, the exact schema digest, the exact full
output ref tuple in result order, and ``finished_at <= checked_at <
deadline`` — public records prove structural consistency, not
cryptographic authorization, so direct construction can never
substitute for running the trusted validation, and no API in this
phase consumes a bundle as a promotion capability.

One accepted outcome additionally carries a module-private
``_GatewayAcceptance`` identity capability, minted only on the
gateway's success path after every check and bound by object identity
to the exact bundle of that acceptance. Structural validity of a
``ValidatedBundle`` is not proof the trusted gateway ran, so the V3
acceptance persistence layer (separately contracted in V3-03C2a)
refuses any outcome that does not carry one. Like every authority
boundary in this codebase this is a supported-Python-API boundary,
not a security sandbox against reflection or ``object.__setattr__``:
the capability has no public constructor, factory, or export, never
serializes, is immutable under ordinary supported Python operations,
and is excluded from the outcome's repr, equality, and
hash, so the accepted-outcome public shape stays exactly as it was.
The module imports
only the standard library and its own package's contracts.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum
from hashlib import sha256
from typing import NoReturn, Protocol, runtime_checkable

from trader.agents.backend import AgentBackend
from trader.agents.contracts import (
    AgentResult,
    AgentTask,
    ArtifactRef,
    FallbackLayer,
    ResultStatus,
    SchemaIdentity,
    ValidationState,
)


class GatewayReason(StrEnum):
    """Closed outcome vocabulary for one gateway invocation."""

    ACCEPTED = "accepted"
    NOT_STARTED = "not_started"
    DEADLINE_EXPIRED = "deadline_expired"
    CLOCK_ERROR = "clock_error"
    BACKEND_TIMEOUT = "backend_timeout"
    BACKEND_ERROR = "backend_error"
    INVALID_RESULT = "invalid_result"
    TASK_MISMATCH = "task_mismatch"
    INVALID_TIMING = "invalid_timing"
    BACKEND_FAILED = "backend_failed"
    BACKEND_CANCELLED = "backend_cancelled"
    INVALID_OUTPUT = "invalid_output"
    ARTIFACT_ERROR = "artifact_error"
    ARTIFACT_HASH_MISMATCH = "artifact_hash_mismatch"
    ARTIFACT_REF_CONFLICT = "artifact_ref_conflict"
    SCHEMA_ERROR = "schema_error"
    SCHEMA_HASH_MISMATCH = "schema_hash_mismatch"
    EVIDENCE_ERROR = "evidence_error"
    EVIDENCE_REJECTED = "evidence_rejected"
    VALIDATION_ERROR = "validation_error"


@dataclass(frozen=True, slots=True)
class ArtifactContent:
    """One artifact ref bound to its exact immutable, digest-checked bytes.

    Construction is fail-closed: only the exact ``ArtifactRef`` and
    exact ``bytes`` are accepted (no ``bytearray``, ``memoryview``,
    ``str``, or subclasses), and the lowercase SHA-256 of the content
    must equal ``ref.sha256``. The record proves which bytes were
    hashed; it is never a path or write permission.
    """

    ref: ArtifactRef
    content: bytes

    def __post_init__(self) -> None:
        if type(self.ref) is not ArtifactRef:
            _reject("ref must be an ArtifactRef")
        if type(self.content) is not bytes:
            _reject("content must be bytes")
        if sha256(self.content).hexdigest() != self.ref.sha256:
            _reject("content must match the ref sha256 digest")


@runtime_checkable
class ArtifactSource(Protocol):
    """Resolve exactly one opaque artifact reference to immutable bytes.

    A trusted, read-only, deterministic port: it resolves only the
    requested opaque ref — no implicit path or URL handling — and the
    kernel requires exact bytes and computes the SHA-256 itself,
    matching the requested digest.
    """

    def read(self, ref: ArtifactRef) -> bytes:
        """Return the exact immutable bytes the ref identifies."""

        ...


@runtime_checkable
class SchemaSource(Protocol):
    """Supply the exact pinned schema definition bytes.

    A trusted, read-only, deterministic port. The kernel checks exact
    bytes and SHA-256 against the schema identity's hash; binding the
    name and version as well as the hash to the trusted registry is
    the source's own responsibility, not the kernel's.
    """

    def read(self, schema: SchemaIdentity) -> bytes:
        """Return the exact schema definition bytes for this identity."""

        ...


@runtime_checkable
class ExecutionEvidenceVerifier(Protocol):
    """Independently authenticate one result's runtime evidence.

    A trusted, deterministic port. It must authenticate task,
    invocation, prompt and code identity, requested and effective
    model identity, the explicit fallback layer and reason (including
    NONE), the attempt times, and the binding of every output
    reference and digest to this invocation — rejecting missing,
    ambiguous, cross-session or merely model-authored assertions. The
    kernel supplies only digest-verified evidence bytes; hash equality
    alone is not authentication.
    """

    def verify(
        self,
        task: AgentTask,
        result: AgentResult,
        execution: bytes,
        fallback: bytes | None,
    ) -> bool:
        """Authenticate the execution evidence for this invocation."""

        ...


@runtime_checkable
class OutputValidator(Protocol):
    """Authoritatively validate the complete output set.

    A trusted, deterministic port. It validates every output against
    the exact schema bytes and the task-specific subject/input/cutoff
    constraints — rejecting incomplete or invalid payloads, unknown
    schemas, and evidence later than the task's inclusive
    ``decision_cutoff`` — and no backend VALID flag bypasses it.
    """

    def validate(
        self,
        task: AgentTask,
        schema: bytes,
        outputs: tuple[ArtifactContent, ...],
    ) -> bool:
        """Validate the entire output tuple against the exact schema."""

        ...


@runtime_checkable
class GatewayClock(Protocol):
    """Supply the exact trusted UTC datetime; reads never move backwards."""

    def now(self) -> datetime:
        """Return the current exact UTC-aware datetime."""

        ...


@dataclass(frozen=True, slots=True)
class ValidatedBundle:
    """One accepted invocation's immutable, in-memory validated output.

    Construction is fail-closed: the result must be an exact completed
    non-invalid ``AgentResult``; the schema bytes must hash to the
    task's pinned output-schema digest; the outputs must be the exact
    full ``ArtifactContent`` tuple matching the result's output refs
    in order; and ``checked_at`` must be an exact UTC datetime with
    ``result.finished_at <= checked_at < task.deadline``. The record
    proves structural consistency, never cryptographic authorization:
    direct construction cannot substitute for running the trusted
    validation, and no API in this phase consumes it as a promotion
    capability.
    """

    result: AgentResult
    schema: bytes
    outputs: tuple[ArtifactContent, ...]
    checked_at: datetime

    def __post_init__(self) -> None:
        if type(self.result) is not AgentResult:
            _reject("result must be an AgentResult")
        if self.result.status is not ResultStatus.COMPLETED:
            _reject("result must be a completed result")
        if self.result.validation_state is ValidationState.INVALID:
            _reject("result must not be declared invalid")
        if type(self.schema) is not bytes:
            _reject("schema must be bytes")
        if (
            sha256(self.schema).hexdigest()
            != self.result.task.output_schema.sha256
        ):
            _reject("schema must match the task output schema digest")
        if type(self.outputs) is not tuple:
            _reject("outputs must be a tuple")
        for content in self.outputs:
            if type(content) is not ArtifactContent:
                _reject("outputs items must be ArtifactContent values")
        expected_refs = tuple(
            output.artifact for output in self.result.outputs
        )
        if tuple(content.ref for content in self.outputs) != expected_refs:
            _reject("outputs must match the result outputs in order")
        _require_utc("checked_at", self.checked_at)
        if self.checked_at < self.result.finished_at:
            _reject("checked_at cannot precede the result finished_at")
        if self.checked_at >= self.result.task.deadline:
            _reject("checked_at must precede the task deadline")


class _GatewayAcceptanceToken:
    """Module-private construction token for the acceptance capability."""

    __slots__ = ()


_GATEWAY_ACCEPTANCE_TOKEN = _GatewayAcceptanceToken()


class _GatewayAcceptance:
    """Module-private identity capability for one accepted outcome.

    Minted only by this module's gateway success path — after every
    schema/artifact/evidence/validator/clock check — and bound by
    object identity to the exact :class:`ValidatedBundle` of that
    acceptance, so a capability replayed against a different bundle
    carries no proof. It has no public constructor, factory, or
    export: the class and its token are reachable only outside the
    supported Python API, and like every authority boundary here this
    is not a sandbox against reflection. The bundle binding is
    immutable under ordinary supported Python operations — attribute
    assignment and deletion reject with fixed text — so a genuine
    capability cannot be rebound to another bundle without stepping
    outside the supported API. It never serializes and never renders
    the bundle it binds.
    """

    __slots__ = ("_bundle",)

    def __init__(
        self,
        token: _GatewayAcceptanceToken,
        bundle: ValidatedBundle,
    ) -> None:
        if token is not _GATEWAY_ACCEPTANCE_TOKEN:
            _reject(
                "the gateway acceptance capability is created only by "
                "the gateway success path"
            )
        object.__setattr__(self, "_bundle", bundle)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the gateway acceptance capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the gateway acceptance capability is immutable")

    def __reduce__(self) -> NoReturn:
        _reject("the gateway acceptance capability is not serializable")


@dataclass(frozen=True, slots=True)
class GatewayOutcome:
    """Closed outcome of one gateway invocation.

    ``reason`` is ``accepted`` if and only if a bundle is present;
    every failure carries exactly its closed reason and nothing else —
    no result, payload, exception text, or traceback. An accepted
    outcome additionally carries the module-private gateway
    acceptance capability (V3-03C2a) in ``_acceptance``; it is
    excluded from repr, equality, and hash, so the public shape and
    value semantics of every outcome stay exactly as they were.
    """

    reason: GatewayReason
    bundle: ValidatedBundle | None = None
    _acceptance: _GatewayAcceptance | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def __post_init__(self) -> None:
        if type(self.reason) is not GatewayReason:
            _reject("reason must be a GatewayReason member")
        if self.bundle is not None and type(self.bundle) is not (
            ValidatedBundle
        ):
            _reject("bundle must be a ValidatedBundle")
        if self.reason is GatewayReason.ACCEPTED:
            if self.bundle is None:
                _reject("accepted requires a bundle")
        elif self.bundle is not None:
            _reject("only accepted carries a bundle")


@dataclass(frozen=True, slots=True)
class AgentGateway:
    """Deterministic acceptance kernel over one injected backend and ports.

    All six dependencies are explicit and required — the backend plus
    the five trusted, read-only ports — with no defaults, discovery,
    or backend-specific branches. The gateway is stateless: every
    ``run`` executes the full closed sequence independently, so each
    caller must allocate a fresh invocation id per physical invocation
    (durable reuse fencing is later work).
    """

    backend: AgentBackend
    artifacts: ArtifactSource
    schemas: SchemaSource
    evidence: ExecutionEvidenceVerifier
    validator: OutputValidator
    clock: GatewayClock

    def __post_init__(self) -> None:
        dependencies = (
            ("backend", self.backend),
            ("artifacts", self.artifacts),
            ("schemas", self.schemas),
            ("evidence", self.evidence),
            ("validator", self.validator),
            ("clock", self.clock),
        )
        for name, dependency in dependencies:
            if dependency is None:
                _reject(f"{name} must be injected")

    def run(self, task: AgentTask) -> GatewayOutcome:
        """Accept or reject one cognitive invocation's untrusted result."""

        if type(task) is not AgentTask:
            _reject("task must be an AgentTask")
        try:
            return _Invocation(self, task).execute()
        except _Halt as halt:
            return GatewayOutcome(reason=halt.reason)


class _Halt(Exception):
    """Module-private control flow carrying one closed reason out of run.

    Never escapes the gateway and never carries text: only the frozen
    ``GatewayReason`` member is read.
    """

    def __init__(self, reason: GatewayReason) -> None:
        super().__init__()
        self.reason = reason


_PORT_FAILED = object()
_NO_READ: datetime = datetime(1, 1, 1, tzinfo=UTC)


class _Invocation:
    """Module-private state for one linear run sequence."""

    __slots__ = ("_deadline", "_gateway", "_last_read", "_read_cache",
                 "_result", "_task")

    def __init__(
        self, gateway: AgentGateway, task: AgentTask
    ) -> None:
        self._gateway = gateway
        self._task = task
        self._deadline = task.deadline
        self._result: AgentResult | None = None
        self._last_read: datetime = _NO_READ
        self._read_cache: dict[str, bytes] = {}

    def execute(self) -> GatewayOutcome:
        dispatch_time = self._read_clock()
        if dispatch_time < self._task.created_at:
            raise _Halt(GatewayReason.NOT_STARTED)
        if dispatch_time >= self._deadline:
            raise _Halt(GatewayReason.DEADLINE_EXPIRED)

        backend_failure: GatewayReason | None = None
        result: object = None
        try:
            result = self._gateway.backend.run(self._task)
        except TimeoutError:
            backend_failure = GatewayReason.BACKEND_TIMEOUT
        except Exception:
            backend_failure = GatewayReason.BACKEND_ERROR

        return_time = self._read_clock()
        if return_time >= self._deadline:
            raise _Halt(GatewayReason.DEADLINE_EXPIRED)
        if backend_failure is not None:
            raise _Halt(backend_failure)

        if type(result) is not AgentResult:
            raise _Halt(GatewayReason.INVALID_RESULT)
        if result.task != self._task:
            raise _Halt(GatewayReason.TASK_MISMATCH)
        if (
            result.started_at < dispatch_time
            or result.finished_at < result.started_at
            or result.finished_at > return_time
        ):
            raise _Halt(GatewayReason.INVALID_TIMING)
        if result.status is ResultStatus.FAILED:
            raise _Halt(GatewayReason.BACKEND_FAILED)
        if result.status is ResultStatus.TIMED_OUT:
            raise _Halt(GatewayReason.BACKEND_TIMEOUT)
        if result.status is ResultStatus.CANCELLED:
            raise _Halt(GatewayReason.BACKEND_CANCELLED)
        if result.validation_state is ValidationState.INVALID:
            raise _Halt(GatewayReason.INVALID_OUTPUT)

        self._result = result
        schema_bytes = self._read_schema()
        execution_bytes, fallback_bytes = self._read_artifacts()
        outputs = tuple(
            ArtifactContent(
                ref=output.artifact,
                content=self._read_cache[output.artifact.ref],
            )
            for output in self._result.outputs
        )
        self._verify_evidence(execution_bytes, fallback_bytes)
        self._validate_outputs(schema_bytes, outputs)

        # The post-validator clock read (inside _validate_outputs) is
        # the final check before acceptance; the bundle constructor
        # re-checks the whole window fail-closed.
        checked_at = self._last_read
        bundle = ValidatedBundle(
            result=self._result,
            schema=schema_bytes,
            outputs=outputs,
            checked_at=checked_at,
        )
        # The private capability is minted only here, on the one
        # success path, after every check and bound to this exact
        # bundle.
        return GatewayOutcome(
            reason=GatewayReason.ACCEPTED,
            bundle=bundle,
            _acceptance=_GatewayAcceptance(_GATEWAY_ACCEPTANCE_TOKEN, bundle),
        )

    def _read_clock(self) -> datetime:
        """Read the trusted clock once; bad or backward reads halt closed."""

        try:
            value = self._gateway.clock.now()
        except Exception:
            raise _Halt(GatewayReason.CLOCK_ERROR) from None
        if (
            type(value) is not datetime
            or type(value.tzinfo) is not timezone
            or value.utcoffset() != timedelta(0)
        ):
            raise _Halt(GatewayReason.CLOCK_ERROR)
        if value < self._last_read:
            raise _Halt(GatewayReason.CLOCK_ERROR)
        self._last_read = value
        return value

    def _call_port(
        self, failure: GatewayReason, port_call: Callable[[], object]
    ) -> object:
        """Invoke one external port, then check the clock after the call.

        An after-call clock failure or deadline expiry outranks the
        call's own exception or invalid return, prevents any further
        call, and discards any partial output.
        """

        try:
            value = port_call()
        except Exception:
            value = _PORT_FAILED
        self._read_clock()
        if self._last_read >= self._deadline:
            raise _Halt(GatewayReason.DEADLINE_EXPIRED)
        if value is _PORT_FAILED:
            raise _Halt(failure)
        return value

    def _read_schema(self) -> bytes:
        value = self._call_port(
            GatewayReason.SCHEMA_ERROR,
            lambda: self._gateway.schemas.read(self._task.output_schema),
        )
        if type(value) is not bytes:
            raise _Halt(GatewayReason.SCHEMA_ERROR)
        if sha256(value).hexdigest() != self._task.output_schema.sha256:
            raise _Halt(GatewayReason.SCHEMA_HASH_MISMATCH)
        return value

    def _read_artifacts(self) -> tuple[bytes, bytes | None]:
        """Snapshot execution/fallback/output bytes once per exact ref."""

        result = self._result
        roles: list[ArtifactRef] = [result.provenance.execution]
        fallback_ref: ArtifactRef | None = None
        if result.fallback_evidence.layer is not FallbackLayer.NONE:
            fallback_ref = result.fallback_evidence.proof
            roles.append(fallback_ref)
        roles.extend(output.artifact for output in result.outputs)

        unique: dict[str, ArtifactRef] = {}
        for ref in roles:
            previous = unique.setdefault(ref.ref, ref)
            if previous.sha256 != ref.sha256:
                raise _Halt(GatewayReason.ARTIFACT_REF_CONFLICT)
        for ref_id, ref in unique.items():
            self._read_cache[ref_id] = self._read_one_artifact(ref)
        return (
            self._read_cache[result.provenance.execution.ref],
            None
            if fallback_ref is None
            else self._read_cache[fallback_ref.ref],
        )

    def _read_one_artifact(self, ref: ArtifactRef) -> bytes:
        value = self._call_port(
            GatewayReason.ARTIFACT_ERROR,
            lambda: self._gateway.artifacts.read(ref),
        )
        if type(value) is not bytes:
            raise _Halt(GatewayReason.ARTIFACT_ERROR)
        if sha256(value).hexdigest() != ref.sha256:
            raise _Halt(GatewayReason.ARTIFACT_HASH_MISMATCH)
        return value

    def _verify_evidence(
        self, execution: bytes, fallback: bytes | None
    ) -> None:
        verdict = self._call_port(
            GatewayReason.EVIDENCE_ERROR,
            lambda: self._gateway.evidence.verify(
                self._task, self._result, execution, fallback
            ),
        )
        if verdict is True:
            return
        if type(verdict) is bool:
            raise _Halt(GatewayReason.EVIDENCE_REJECTED)
        raise _Halt(GatewayReason.EVIDENCE_ERROR)

    def _validate_outputs(
        self, schema_bytes: bytes, outputs: tuple[ArtifactContent, ...]
    ) -> None:
        verdict = self._call_port(
            GatewayReason.VALIDATION_ERROR,
            lambda: self._gateway.validator.validate(
                self._task, schema_bytes, outputs
            ),
        )
        if verdict is not True:
            raise _Halt(GatewayReason.VALIDATION_ERROR)


def _carries_gateway_acceptance(outcome: GatewayOutcome) -> bool:
    """Whether ``outcome`` carries this gateway's private acceptance proof.

    The supported-Python-API authority boundary consumed by the V3
    acceptance persistence layer: the answer is true only for an
    exact accepted outcome whose module-private capability was minted
    by this module's success path for that exact bundle. A rejected
    outcome, a bare constructed outcome, a mutated marker, or a
    genuine capability replayed against a different bundle carries
    none. Never raises and never renders any value.
    """

    if type(outcome) is not GatewayOutcome:
        return False
    if outcome.reason is not GatewayReason.ACCEPTED:
        return False
    if type(outcome.bundle) is not ValidatedBundle:
        return False
    acceptance = outcome._acceptance
    if type(acceptance) is not _GatewayAcceptance:
        return False
    return acceptance._bundle is outcome.bundle


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None


def _require_utc(name: str, value: datetime) -> None:
    """Require the exact ``datetime`` with an immutable zero-UTC zone."""

    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")
