"""V3-03C1 OpenClaw backend transport adapter — one cognitive invocation.

This module owns exactly one authority boundary: adapting one immutable
:class:`~trader.agents.contracts.AgentTask` into one versioned, bounded
OpenClaw cognitive invocation through an injected southbound transport
port, and decoding that transport's untrusted receipt into exactly one
structurally valid
:class:`~trader.agents.contracts.AgentResult`. It is a new isolated
concrete :class:`OpenClawBackend` over the 03A
``AgentBackend`` Protocol: no V2 module imports or calls it and V3 has
no production composition root before V3-10, so production behavior is
unchanged.

There is deliberately no real OpenClaw CLI, spawned process, network
client, session store, filesystem artifact source/sink, durable
staging, promotion, persistence, replay/idempotency store,
retry/backoff, scheduler, prompt/cron/config wiring, or trading
authority here. The injected :class:`OpenClawTransport` is the only
future component allowed to cross into OpenClaw/session/tool/staging
IO, and this module tests that port with hermetic fakes only.

``OpenClawBackend(transport, clock)`` takes both dependencies explicitly
— no discovery, no defaults. ``run(task)`` executes one closed sequence:

1. a non-exact ``AgentTask`` is rejected with a fixed safe
   ``ValueError`` from ``None`` before any dependency call;
2. the injected exact-UTC clock is read once; a bad read or a read at
   or after the task deadline raises a fixed safe ``ValueError`` (the
   gateway maps an escaping backend exception to ``backend_error``);
3. the canonical request is rendered and checked against this backend's
   explicit transport limits — a valid 03A task outside those limits
   fails closed with fixed safe ``ValueError`` text before any
   transport call; a hung dependency cannot be preempted by this
   synchronous backend, so the transport enforces its own wire/session
   timeout against the request deadline while the gateway keeps its
   independent observed deadline checks;
4. ``transport.run(request)`` is called exactly once with that exact
   one-method signature on every dispatch path — no signature probing,
   alternate/default/recovery method, ``**kwargs`` fallback, or
   duck-typed "similar" call;
5. the clock is read again immediately after the one call (also after a
   transport exception), giving typed exception paths a real attempt
   interval; a raising, bad, or backward clock read becomes one fixed
   secret-safe ``ValueError``; a decoded receipt must claim an attempt
   interval within the backend's observed one, and an accepted result
   carries the receipt's exact claimed times while typed exception and
   malformed-receipt results carry the trusted observed interval
   (timing is still independently checked by ``AgentResult`` and the
   gateway);
6. ``OpenClawTransportError`` — the only typed operational exception the
   port may use, carrying one closed
   ``OpenClawTransportErrorCode`` — maps to the corresponding 03A
   status/error only when it is the exact class carrying an exact code
   member: a subclass, a mutated or absent ``code``, or any other
   ``Exception`` maps to ``FAILED + INTERNAL`` without hashing,
   comparing, or rendering the untrusted code, while
   ``BaseException`` propagates. Transport exception text is
   never inspected, copied, logged, or returned;
7. the returned receipt must be exact ``bytes`` bounded before UTF-8/
   JSON decoding and is decoded by a strict codec: malformed UTF-8 or
   JSON, duplicate keys, unknown or missing keys at every level,
   noncanonical timestamps or receipt times outside the observed
   transport-call interval, raw or coerced enums, booleans posing as
   integers, non-lowercase digests, duplicate refs or errors, wrong
   containers or scalars, identity echoes that do not match the request
   exactly, and every unsanctioned, missing, ambiguous, conflicting, or
   cross-session field fail closed into a safe ``FAILED + INTERNAL``
   result — never repaired, promoted, or retried, and no rejected value
   or decoder exception text reaches the result.

Steps 2-7 of that sequence live in one module-private shared dispatch
helper, so the fixed-profile backend here and the V3-04V2b
invocation-local route-bound backend in
``trader.agents.backends.openclaw_route`` execute the exact same
clock/deadline/one-call/exception/decode/result semantics without a
second decoder or result kernel; the public ``OpenClawBackend``
behavior is unchanged.

The canonical request envelope is deterministic UTF-8 JSON (sorted
keys, compact separators, ``ensure_ascii``, no NaN, trailing newline)
under the exact schema ``v3.agent.openclaw-request.v1``. It carries
only envelope/agent contract versions, task identity, the full ordered
input ref/hash tuple, primary and explicitly allowed fallback
provider/model identities, canonical UTC created/cutoff/deadline
strings, the exact ordered typed tool capabilities, the output schema
identity, the expected invocation id, prompt ref/hash, and code
revision, and fixed authority declarations (staging references only; no
authoritative artifact write; no scheduler, domain, retry, or trading
authority). It contains no input artifact bytes, path, URL, secret,
credential, free-form prompt, transcript, parent session, arbitrary
tool name, shell command, or authoritative destination, and it is
bounded by explicit constants. The dispatch-scoped session key is
derived — never supplied by a model or transport — as a fixed prefix
plus SHA-256 over a domain-separated canonical tuple of the full task
identity and the caller-allocated invocation id, so a new physical
invocation id produces a new bounded key (#112) that never contains
attacker-controlled task text. Rendering is public and deterministic
for testing/audit and grants no IO capability.

The response schema ``v3.agent.openclaw-response.v1`` carries the task,
invocation, derived session, and requested identity echoes, one closed
status, canonical UTC started/finished times lying within the backend's
observed transport-call interval (they become the accepted result's own
times), requested and optional
effective provider/model identity, one explicit fallback object
(``none | native_provider``) with its typed reason and optional proof
ref, optional execution-evidence ref, ordered unique staging output
refs, optional exact nonnegative token usage, and the declared
validation state with unique closed 03A error codes. ``semantic_retry``
is intentionally not a transport response value in C1: this backend
invokes one physical cognitive attempt and never decides or performs a
business retry; native provider fallback may occur inside that one
invocation only when explicitly evidenced. Completed requires trusted
structural provenance, execution evidence, and one or more staging
output refs, and the backend pins every
:class:`~trader.agents.contracts.OutputArtifact` to the task's own
schema — never a transport-supplied one. Backend-declared ``VALID``
remains non-authoritative: the gateway always performs its existing
independent byte/schema/evidence validation, and this backend never
reads, writes, moves, deletes, recovers, or promotes artifact bytes —
opaque staging references are evidence, not path authority. The module
imports only the standard library and its own package's contracts.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from hashlib import sha256
from json import dumps, loads
from typing import NoReturn, Protocol, runtime_checkable

from trader.agents.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentResult,
    AgentTask,
    ArtifactRef,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    ModelIdentity,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SafeErrorCode,
    Usage,
    ValidationState,
)

#: The one southbound OpenClaw transport contract version (schema pair
#: component of both wire documents).
OPENCLAW_TRANSPORT_CONTRACT_VERSION = 1

#: Fixed agent profile id every request of this backend carries.
OPENCLAW_AGENT_PROFILE_ID = "polymarket-specialist"

#: Exact request envelope schema name.
OPENCLAW_REQUEST_SCHEMA = "v3.agent.openclaw-request.v1"

#: Exact response receipt schema name.
OPENCLAW_RESPONSE_SCHEMA = "v3.agent.openclaw-response.v1"

#: Domain separation prefix hashed into every derived session key.
OPENCLAW_SESSION_DOMAIN = "v3.agent.openclaw-session.v1"

#: Fixed textual prefix of every derived session key.
OPENCLAW_SESSION_PREFIX = "openclaw-session"

#: Maximum input refs one request envelope may carry.
OPENCLAW_MAX_INPUT_REFS = 16

#: Maximum explicitly allowed fallback model identities.
OPENCLAW_MAX_FALLBACK_MODELS = 4

#: Maximum typed tool capabilities one request envelope may carry.
OPENCLAW_MAX_TOOL_CAPABILITIES = 3

#: Maximum rendered request envelope length in bytes.
OPENCLAW_MAX_ENVELOPE_BYTES = 8192

#: Maximum transport response length in bytes, checked before decoding.
OPENCLAW_MAX_RESPONSE_BYTES = 65536


class OpenClawTransportErrorCode(StrEnum):
    """Closed typed operational vocabulary of the transport port."""

    PROVIDER = "provider"
    AUTH = "auth"
    QUOTA = "quota"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class OpenClawTransportError(Exception):
    """The one typed operational exception the transport port may use.

    Carries exactly one closed :class:`OpenClawTransportErrorCode`
    member — no free-text payload, provider body, credential, prompt,
    transcript, or chained exception. The rendered message is derived
    from the closed code vocabulary alone. Construction enforces the
    code, but the field stays a plain attribute: the backend grants
    typed classification only to this exact class still carrying an
    exact code member, so a subclass or a post-construction mutated or
    absent ``code`` is treated as an arbitrary transport failure.
    """

    def __init__(self, code: OpenClawTransportErrorCode) -> None:
        if type(code) is not OpenClawTransportErrorCode:
            _reject("code must be an OpenClawTransportErrorCode member")
        super().__init__(
            f"openclaw transport failure: {code.value}"
        )
        self.code = code


@dataclass(frozen=True, slots=True)
class OpenClawTransportRequest:
    """One immutable, versioned OpenClaw cognitive invocation request.

    Carries only the exact transport contract version, the fixed agent
    profile id, the deterministic dispatch-scoped session key, the
    exact submitted task snapshot, and the canonical envelope bytes.
    Construction accepts only exact declared types and verifies that
    the envelope bytes are the deterministic rendering of the task and
    that the session key is the deterministic key for the task. It is
    a request value, not permission to write an authoritative path.
    """

    transport_contract_version: int
    agent_profile_id: str
    session_key: str
    task: AgentTask
    envelope: bytes

    def __post_init__(self) -> None:
        if (
            type(self.transport_contract_version) is not int
            or self.transport_contract_version
            != OPENCLAW_TRANSPORT_CONTRACT_VERSION
        ):
            _reject(
                "transport_contract_version must be exactly"
                f" {OPENCLAW_TRANSPORT_CONTRACT_VERSION}"
            )
        if (
            type(self.agent_profile_id) is not str
            or self.agent_profile_id != OPENCLAW_AGENT_PROFILE_ID
        ):
            _reject(
                "agent_profile_id must be exactly"
                f" {OPENCLAW_AGENT_PROFILE_ID!r}"
            )
        if type(self.task) is not AgentTask:
            _reject("task must be an AgentTask")
        if (
            type(self.session_key) is not str
            or self.session_key != derive_openclaw_session_key(self.task)
        ):
            _reject("session_key must be the derived key for the task")
        if (
            type(self.envelope) is not bytes
            or self.envelope != render_openclaw_envelope(self.task)
        ):
            _reject("envelope must be the canonical rendering of the task")


@runtime_checkable
class OpenClawTransport(Protocol):
    """Execute exactly one OpenClaw invocation request.

    The injected implementation is the only future component allowed
    to cross into OpenClaw/session/tool/staging IO. It returns exact
    ``bytes`` and enforces its own wire/session timeout against the
    request deadline; operational failures raise
    :class:`OpenClawTransportError` with one closed code.
    """

    def run(self, request: OpenClawTransportRequest) -> bytes:
        """Return the untrusted receipt bytes for this exact request."""

        ...


@runtime_checkable
class OpenClawBackendClock(Protocol):
    """Supply the exact trusted UTC datetime; reads never move backwards."""

    def now(self) -> datetime:
        """Return the current exact UTC-aware datetime."""

        ...


def derive_openclaw_session_key(task: AgentTask) -> str:
    """Derive the deterministic dispatch-scoped session key for a task.

    A fixed prefix plus SHA-256 over a domain-separated canonical tuple
    of the full task identity and the caller-allocated invocation id:
    a new physical invocation id produces a new session key (#112),
    while the bounded key never contains attacker-controlled task
    text. Public for testing/audit; grants no IO capability.
    """

    if type(task) is not AgentTask:
        _reject("task must be an AgentTask")
    canonical = "\x1f".join(
        (
            OPENCLAW_SESSION_DOMAIN,
            task.identity.task_id,
            task.identity.task_type,
            task.identity.subject_id,
            task.expected_provenance.invocation_id,
        )
    )
    digest = sha256(canonical.encode("utf-8")).hexdigest()
    return f"{OPENCLAW_SESSION_PREFIX}-{digest}"


def render_openclaw_envelope(task: AgentTask) -> bytes:
    """Render the deterministic canonical request envelope bytes.

    UTF-8 JSON with sorted keys, compact separators, ``ensure_ascii``,
    no NaN, and a trailing newline under the exact schema
    ``v3.agent.openclaw-request.v1``. A valid 03A task outside this
    backend's explicit transport limits fails closed with fixed safe
    ``ValueError`` text before any transport call; values are never
    rendered. Public for testing/audit; grants no IO capability.
    """

    if type(task) is not AgentTask:
        _reject("task must be an AgentTask")
    if len(task.input_refs) > OPENCLAW_MAX_INPUT_REFS:
        _reject("task input_refs exceed the OpenClaw transport limit")
    if len(task.model_request.fallbacks) > OPENCLAW_MAX_FALLBACK_MODELS:
        _reject("task fallbacks exceed the OpenClaw transport limit")
    if len(task.tool_policy.capabilities) > OPENCLAW_MAX_TOOL_CAPABILITIES:
        _reject(
            "task tool capabilities exceed the OpenClaw transport limit"
        )
    envelope = dumps(
        _envelope_object(task),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8") + b"\n"
    if len(envelope) > OPENCLAW_MAX_ENVELOPE_BYTES:
        _reject("task envelope exceeds the OpenClaw transport byte limit")
    return envelope


def _envelope_object(task: AgentTask) -> dict:
    """Build the canonical envelope object for one task."""

    request = task.model_request
    return {
        "schema": [
            OPENCLAW_REQUEST_SCHEMA,
            OPENCLAW_TRANSPORT_CONTRACT_VERSION,
        ],
        "agent_contract_version": task.contract_version,
        "identity": {
            "task_id": task.identity.task_id,
            "task_type": task.identity.task_type,
            "subject_id": task.identity.subject_id,
        },
        "inputs": [
            [ref.ref, ref.sha256] for ref in task.input_refs
        ],
        "models": {
            "primary": [request.primary.provider, request.primary.model],
            "capability": request.capability,
            "fallbacks": [
                [model.provider, model.model]
                for model in request.fallbacks
            ],
        },
        "timing": {
            "created_at": task.created_at.isoformat(),
            "decision_cutoff": task.decision_cutoff.isoformat(),
            "deadline": task.deadline.isoformat(),
        },
        "tools": [
            capability.value
            for capability in task.tool_policy.capabilities
        ],
        "output_schema": [
            task.output_schema.name,
            task.output_schema.version,
            task.output_schema.sha256,
        ],
        "provenance": {
            "invocation_id": task.expected_provenance.invocation_id,
            "prompt": [
                task.expected_provenance.prompt.ref,
                task.expected_provenance.prompt.sha256,
            ],
            "code_revision": task.expected_provenance.code_revision,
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


@dataclass(frozen=True, slots=True)
class OpenClawBackend:
    """One concrete ``AgentBackend`` over an injected transport and clock.

    Fulfilling exactly one immutable task with exactly one immutable
    result, it never reads, writes, moves, deletes, recovers, or
    promotes artifact bytes: opaque staging/evidence references are
    evidence, not path authority, and the existing
    :class:`~trader.agents.gateway.AgentGateway` independently reads,
    hashes, and validates the referenced bytes.
    """

    transport: OpenClawTransport
    clock: OpenClawBackendClock

    def __post_init__(self) -> None:
        if self.transport is None:
            _reject("transport must be injected")
        if self.clock is None:
            _reject("clock must be injected")

    def run(self, task: AgentTask) -> AgentResult:
        """Adapt one immutable task into one OpenClaw invocation result."""

        if type(task) is not AgentTask:
            _reject("task must be an AgentTask")
        return _dispatch_openclaw_invocation(
            self.transport,
            self.clock,
            task,
            lambda dispatch_time: OpenClawTransportRequest(
                transport_contract_version=OPENCLAW_TRANSPORT_CONTRACT_VERSION,
                agent_profile_id=OPENCLAW_AGENT_PROFILE_ID,
                session_key=derive_openclaw_session_key(task),
                task=task,
                envelope=render_openclaw_envelope(task),
            ),
        )


def _read_openclaw_clock(
    clock: OpenClawBackendClock, previous: datetime | None = None
) -> datetime:
    """Read the injected backend clock once; bad/backward reads reject."""

    try:
        value = clock.now()
    except Exception:
        # A raising clock port is one fixed secret-safe rejection —
        # never an escaped dependency exception — and a
        # ``BaseException`` still propagates untouched.
        _reject("clock read must not raise")
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject("clock must return a UTC-aware datetime")
    if previous is not None and value < previous:
        _reject("clock reads must not move backwards")
    return value


class _OneCallTransport[TransportRequest](Protocol):
    """Module-private structural typing for the shared dispatch helper.

    One ``run`` method taking the exact request type of the calling
    backend and returning receipt bytes: the public fixed-profile
    :class:`OpenClawTransport` port and the V3-04V2b route-bound
    transport port each satisfy it for their own request type without
    either public port being redefined or widened. Typing only — no
    runtime surface exists here.
    """

    def run(self, request: TransportRequest) -> bytes:
        """Execute exactly one invocation request."""

        ...


def _dispatch_openclaw_invocation[TransportRequest](
    transport: _OneCallTransport[TransportRequest],
    clock: OpenClawBackendClock,
    task: AgentTask,
    request_factory: Callable[[datetime], TransportRequest],
) -> AgentResult:
    """Run the one shared OpenClaw transport dispatch sequence.

    The exact V3-03C1 closed sequence after task validation, shared
    unchanged by the fixed-profile :class:`OpenClawBackend` and the
    V3-04V2b invocation-local route-bound backend: read the injected
    clock once, reject a dispatch at or after the task deadline with
    fixed safe text, construct the exact request through the injected
    factory — handing it the already-read dispatch time so a caller
    may guard dispatch-time preconditions against that same read —
    call ``transport.run(request)`` exactly once, re-read the clock
    immediately after the one call (also after a transport exception),
    map the one typed transport exception class, strictly decode the
    receipt against the request's session key, and build the one
    ``AgentResult`` — with no retry, alternate dispatch path, or
    behavior branch of any kind.
    """

    started_at = _read_openclaw_clock(clock)
    if started_at >= task.deadline:
        _reject("dispatch clock read must precede the task deadline")
    request = request_factory(started_at)
    try:
        payload = transport.run(request)
    except Exception as error:
        finished_at = _read_openclaw_clock(clock, started_at)
        mapped = _typed_transport_result(error)
        if mapped is None:
            return _attempt_failure_result(
                task,
                started_at,
                finished_at,
                ResultStatus.FAILED,
                (SafeErrorCode.INTERNAL,),
            )
        status, errors = mapped
        return _attempt_failure_result(
            task, started_at, finished_at, status, errors
        )
    finished_at = _read_openclaw_clock(clock, started_at)
    receipt = _decode_response(
        payload, task, request.session_key, started_at, finished_at
    )
    if receipt is None:
        return _attempt_failure_result(
            task,
            started_at,
            finished_at,
            ResultStatus.FAILED,
            (SafeErrorCode.INTERNAL,),
        )
    return _build_result(task, started_at, finished_at, receipt)


_TRANSPORT_ERROR_RESULTS: dict[
    OpenClawTransportErrorCode, tuple[ResultStatus, tuple[SafeErrorCode, ...]]
] = {
    OpenClawTransportErrorCode.PROVIDER: (
        ResultStatus.FAILED,
        (SafeErrorCode.PROVIDER,),
    ),
    OpenClawTransportErrorCode.AUTH: (
        ResultStatus.FAILED,
        (SafeErrorCode.AUTH,),
    ),
    OpenClawTransportErrorCode.QUOTA: (
        ResultStatus.FAILED,
        (SafeErrorCode.QUOTA,),
    ),
    OpenClawTransportErrorCode.TIMEOUT: (
        ResultStatus.TIMED_OUT,
        (SafeErrorCode.TIMEOUT,),
    ),
    OpenClawTransportErrorCode.CANCELLED: (
        ResultStatus.CANCELLED,
        (SafeErrorCode.CANCELLED,),
    ),
}


def _typed_transport_result(
    error: Exception,
) -> tuple[ResultStatus, tuple[SafeErrorCode, ...]] | None:
    """Typed classification for one transport exception, or ``None``.

    Only the exact :class:`OpenClawTransportError` class still carrying
    an exact :class:`OpenClawTransportErrorCode` member receives typed
    classification. A subclass — even with a valid closed code — and a
    mutated, absent, or foreign ``code`` are arbitrary transport
    failures for the caller. The exact-class checks run before the code
    is read or used as a dictionary key, so no exception-controlled
    hashing, equality, or stringification can run: ``getattr`` over the
    plain instance attribute of the one exact class performs no
    attacker-controlled lookup.
    """

    if type(error) is not OpenClawTransportError:
        return None
    code = getattr(error, "code", None)
    if type(code) is not OpenClawTransportErrorCode:
        return None
    return _TRANSPORT_ERROR_RESULTS.get(code)

_FAILED_ERROR_CODES = frozenset(
    {
        SafeErrorCode.PROVIDER,
        SafeErrorCode.AUTH,
        SafeErrorCode.QUOTA,
        SafeErrorCode.INTERNAL,
    }
)
_RESPONSE_KEYS = frozenset(
    {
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
    }
)
_FALLBACK_KEYS = frozenset({"layer", "reason", "proof"})
_USAGE_KEYS = frozenset({"input_tokens", "output_tokens"})
_RESPONSE_STATUSES: dict[str, ResultStatus] = {
    status.value: status for status in ResultStatus
}
_RESPONSE_VALIDATION_STATES: dict[str, ValidationState] = {
    state.value: state for state in ValidationState
}
_RESPONSE_ERROR_CODES: dict[str, SafeErrorCode] = {
    code.value: code for code in SafeErrorCode
}
_RESPONSE_FALLBACK_REASONS: dict[str, FallbackReason] = {
    FallbackReason.PROVIDER.value: FallbackReason.PROVIDER,
    FallbackReason.AUTH.value: FallbackReason.AUTH,
    FallbackReason.QUOTA.value: FallbackReason.QUOTA,
    FallbackReason.TIMEOUT.value: FallbackReason.TIMEOUT,
}


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None


def _attempt_failure_result(
    task: AgentTask,
    started_at: datetime,
    finished_at: datetime,
    status: ResultStatus,
    errors: tuple[SafeErrorCode, ...],
) -> AgentResult:
    """Build the closed output-free failure result for one attempt."""

    return AgentResult(
        contract_version=AGENT_CONTRACT_VERSION,
        task=task,
        status=status,
        started_at=started_at,
        finished_at=finished_at,
        validation_state=ValidationState.UNVALIDATED,
        errors=errors,
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
    )


@dataclass(frozen=True, slots=True)
class _DecodedReceipt:
    """Module-private decoded transport receipt for one invocation."""

    started_at: datetime
    finished_at: datetime
    status: ResultStatus
    validation_state: ValidationState
    errors: tuple[SafeErrorCode, ...]
    effective: ModelIdentity | None
    execution: ArtifactRef | None
    layer: FallbackLayer
    reason: FallbackReason | None
    proof: ArtifactRef | None
    staging: tuple[ArtifactRef, ...]
    usage: Usage | None


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    """Reject JSON objects carrying duplicate keys at any level."""

    document: dict = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("response object carries duplicate keys")
        document[key] = value
    return document


def _reject_constant(name: str) -> object:
    """Reject NaN/Infinity constants in a transport response."""

    raise ValueError("response carries a noncanonical number")


def _artifact_ref(value: object) -> ArtifactRef | None:
    """Decode one exact ``[ref, sha256]`` pair, or ``None`` for null."""

    if value is None:
        return None
    if (
        type(value) is not list
        or len(value) != 2
        or type(value[0]) is not str
        or type(value[1]) is not str
    ):
        return None
    try:
        return ArtifactRef(value[0], value[1])
    except ValueError:
        return None


def _model_identity(value: object) -> ModelIdentity | None:
    """Decode one exact ``[provider, model]`` pair."""

    if (
        type(value) is not list
        or len(value) != 2
        or type(value[0]) is not str
        or type(value[1]) is not str
    ):
        return None
    try:
        return ModelIdentity(value[0], value[1])
    except ValueError:
        return None


def _canonical_utc(value: object) -> datetime | None:
    """Decode one canonical UTC ``datetime.isoformat()`` string."""

    if type(value) is not str:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if (
        parsed.isoformat() != value
        or type(parsed.tzinfo) is not timezone
        or parsed.utcoffset() != timedelta(0)
    ):
        return None
    return parsed


def _decode_response(
    payload: object,
    task: AgentTask,
    session_key: str,
    started_at: datetime,
    finished_at: datetime,
) -> _DecodedReceipt | None:
    """Strictly decode one transport receipt, or ``None`` on any defect.

    Every rejection is a plain ``None`` — a closed internal failure at
    the caller — so no rejected value or decoder exception text can
    reach the result. The receipt's self-reported times must be
    canonical and claim an interval within the backend's observed
    transport-call interval — ``started_at <= receipt.started_at <=
    receipt.finished_at <= finished_at`` — and an accepted receipt
    carries its exact claimed times into the result; a reversal or a
    claim outside the observed interval is an ordinary decode defect,
    so the caller's safe failure still reports the trusted observed
    interval. Timing is independently checked by ``AgentResult`` and
    the gateway.
    """

    if (
        type(payload) is not bytes
        or len(payload) > OPENCLAW_MAX_RESPONSE_BYTES
    ):
        return None
    try:
        document = loads(
            payload.decode("utf-8"),
            object_pairs_hook=_unique_keys,
            parse_constant=_reject_constant,
        )
    except Exception:
        return None
    if type(document) is not dict or set(document) != _RESPONSE_KEYS:
        return None

    schema = document["schema"]
    if not (
        type(schema) is list
        and len(schema) == 2
        and type(schema[0]) is str
        and schema[0] == OPENCLAW_RESPONSE_SCHEMA
        and type(schema[1]) is int
        and schema[1] == OPENCLAW_TRANSPORT_CONTRACT_VERSION
    ):
        return None
    if (
        type(document["task_id"]) is not str
        or document["task_id"] != task.identity.task_id
    ):
        return None
    if (
        type(document["invocation_id"]) is not str
        or document["invocation_id"]
        != task.expected_provenance.invocation_id
    ):
        return None
    if (
        type(document["session_key"]) is not str
        or document["session_key"] != session_key
    ):
        return None
    if document["requested"] != [
        task.model_request.primary.provider,
        task.model_request.primary.model,
    ]:
        return None
    receipt_started = _canonical_utc(document["started_at"])
    receipt_finished = _canonical_utc(document["finished_at"])
    if receipt_started is None or receipt_finished is None:
        return None
    if not (
        started_at <= receipt_started <= receipt_finished <= finished_at
    ):
        return None

    status_value = document["status"]
    if type(status_value) is not str:
        return None
    status = _RESPONSE_STATUSES.get(status_value)
    if status is None:
        return None

    effective = (
        None
        if document["effective"] is None
        else _model_identity(document["effective"])
    )
    if document["effective"] is not None and effective is None:
        return None

    fallback_value = document["fallback"]
    if type(fallback_value) is not dict or set(fallback_value) != (
        _FALLBACK_KEYS
    ):
        return None
    layer_value = fallback_value["layer"]
    if type(layer_value) is not str:
        return None
    reason: FallbackReason | None = None
    proof: ArtifactRef | None = None
    if layer_value == FallbackLayer.NONE.value:
        layer = FallbackLayer.NONE
        if (
            fallback_value["reason"] is not None
            or fallback_value["proof"] is not None
        ):
            return None
    elif layer_value == FallbackLayer.NATIVE_PROVIDER.value:
        layer = FallbackLayer.NATIVE_PROVIDER
        reason_value = fallback_value["reason"]
        if type(reason_value) is not str:
            return None
        reason = _RESPONSE_FALLBACK_REASONS.get(reason_value)
        if reason is None:
            return None
        proof = _artifact_ref(fallback_value["proof"])
        if proof is None:
            return None
    else:
        return None

    execution = _artifact_ref(document["execution_evidence"])
    if document["execution_evidence"] is not None and execution is None:
        return None

    staging_value = document["staging_outputs"]
    if type(staging_value) is not list:
        return None
    staging: list[ArtifactRef] = []
    for item in staging_value:
        ref = _artifact_ref(item)
        if ref is None:
            return None
        staging.append(ref)
    if status is ResultStatus.COMPLETED:
        if not staging:
            return None
    elif staging:
        return None
    if len({ref.ref for ref in staging}) != len(staging):
        return None
    if execution is not None and execution.ref in {
        ref.ref for ref in staging
    }:
        return None
    if proof is not None and proof.ref in {ref.ref for ref in staging}:
        return None
    if (
        execution is not None
        and proof is not None
        and execution.ref == proof.ref
        and execution.sha256 != proof.sha256
    ):
        return None

    usage_value = document["usage"]
    usage: Usage | None = None
    if usage_value is not None:
        if type(usage_value) is not dict or set(usage_value) != (
            _USAGE_KEYS
        ):
            return None
        input_tokens = usage_value["input_tokens"]
        output_tokens = usage_value["output_tokens"]
        if (
            type(input_tokens) is not int
            or input_tokens < 0
            or type(output_tokens) is not int
            or output_tokens < 0
        ):
            return None
        usage = Usage(input_tokens, output_tokens)

    validation_value = document["validation_state"]
    if type(validation_value) is not str:
        return None
    validation_state = _RESPONSE_VALIDATION_STATES.get(validation_value)
    if validation_state is None:
        return None

    errors_value = document["errors"]
    if type(errors_value) is not list:
        return None
    errors: list[SafeErrorCode] = []
    for item in errors_value:
        if type(item) is not str:
            return None
        code = _RESPONSE_ERROR_CODES.get(item)
        if code is None:
            return None
        errors.append(code)
    if len(set(errors)) != len(errors):
        return None

    if status is ResultStatus.COMPLETED:
        if validation_state is ValidationState.INVALID:
            if errors != [SafeErrorCode.INVALID_OUTPUT]:
                return None
        elif errors:
            return None
    else:
        if validation_state is not ValidationState.UNVALIDATED:
            return None
        if status is ResultStatus.FAILED:
            if not errors or any(
                code not in _FAILED_ERROR_CODES for code in errors
            ):
                return None
        elif status is ResultStatus.TIMED_OUT:
            if errors != [SafeErrorCode.TIMEOUT]:
                return None
        elif errors != [SafeErrorCode.CANCELLED]:
            return None

    if (effective is None) != (execution is None):
        return None
    if status is ResultStatus.COMPLETED and effective is None:
        return None
    if layer is FallbackLayer.NONE:
        if (
            effective is not None
            and effective != task.model_request.primary
        ):
            return None
    elif (
        effective is None
        or effective not in task.model_request.fallbacks
    ):
        return None
    if usage is not None and execution is None:
        return None

    return _DecodedReceipt(
        started_at=receipt_started,
        finished_at=receipt_finished,
        status=status,
        validation_state=validation_state,
        errors=tuple(errors),
        effective=effective,
        execution=execution,
        layer=layer,
        reason=reason,
        proof=proof,
        staging=tuple(staging),
        usage=usage,
    )


def _build_result(
    task: AgentTask,
    started_at: datetime,
    finished_at: datetime,
    receipt: _DecodedReceipt,
) -> AgentResult:
    """Build the exact 03A result from one decoded receipt.

    Every output artifact is pinned to the task's own output schema —
    never a transport-supplied one — and the contracts' own
    construction checks remain the final structural authority. The
    attempt window is the receipt's claimed times, already bounded by
    the backend's observed interval in ``_decode_response`` — never a
    silently substituted outer observation.
    """

    fallback_evidence = FallbackEvidence(FallbackLayer.NONE)
    if receipt.layer is FallbackLayer.NATIVE_PROVIDER:
        fallback_evidence = FallbackEvidence(
            FallbackLayer.NATIVE_PROVIDER, receipt.reason, receipt.proof
        )
    provenance = None
    if receipt.execution is not None:
        provenance = ResultProvenance(
            expected=task.expected_provenance,
            requested=task.model_request.primary,
            effective=receipt.effective,
            execution=receipt.execution,
        )
    outputs = tuple(
        OutputArtifact(schema=task.output_schema, artifact=ref)
        for ref in receipt.staging
    )
    return AgentResult(
        contract_version=AGENT_CONTRACT_VERSION,
        task=task,
        status=receipt.status,
        started_at=receipt.started_at,
        finished_at=receipt.finished_at,
        validation_state=receipt.validation_state,
        errors=receipt.errors,
        fallback_evidence=fallback_evidence,
        provenance=provenance,
        outputs=outputs,
        usage=receipt.usage,
    )
