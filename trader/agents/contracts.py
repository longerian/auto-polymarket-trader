"""Pure V3-03A immutable cognitive request/result evidence contracts.

This module defines the versioned, in-memory task/result envelopes one
agent backend invocation may carry: the typed identity/evidence records
(``SchemaIdentity``, ``ArtifactRef``, ``ModelIdentity``,
``ModelRequest``, ``ToolPolicy``, ``TaskIdentity``,
``ExpectedProvenance``, ``FallbackEvidence``, ``ResultProvenance``,
``OutputArtifact``, ``Usage``) and the two aggregate envelopes
``AgentTask`` and ``AgentResult`` over the exact
``ResultStatus``/``ValidationState``/``SafeErrorCode`` vocabularies.

Every record is a frozen/slots dataclass over exact nested value types
and immutable tuples: lists, dicts, sets, and iterators are rejected
without coercion, enum fields require actual members (raw strings are
never coerced), counters require exact ints (``bool`` is never
accepted), and public constructors validate every field. Exactness is
structural, not ``isinstance``-based: every field accepts only the
exact declared type — builtin ``str``/``int``/``tuple``, the exact
``datetime`` class carrying an immutable ``datetime.timezone`` at
exact zero offset (datetime subclasses, naive spoofing subclasses, and
mutable custom tzinfo are rejected, never normalized or copied), the
exact nested contract class, and the exact enum member — so an
ordinary subclass cannot smuggle mutability into a frozen parent
after construction. Frozen instances stay hashable, and ordinary
assignment, deletion, or nested mutation is impossible — Python
reflective bypasses such as ``object.__setattr__`` are not a security
sandbox and are out of scope. Validation never renders a rejected
value: no rejection path calls an attacker-controlled ``repr``,
``str``, ``format``, or ``utcoffset``.

Every rejection flows through one central helper that raises a fixed
``ValueError`` text — naming only the field and the expectation — with
suppressed exception chaining: a rejected value is never echoed, and
a payload-bearing exception active at the raise site can never travel
into any later traceback rendering. There is deliberately no
free-text error, exception, log, prompt, transcript, or credential
field on any record.

The contracts are structural evidence only. An ``ArtifactRef`` is an
opaque ref identifier plus a content digest — not a path or URL
permission, never resolved, read, or written; verifying external bytes
and schema contents belongs to later adapters. A ``ModelRequest``
capability does not resolve or relax the pinned primary model. A
``ToolPolicy`` grants no IO rights — returning a value never opens one.
``ValidationState`` is declared evidence only, never an authorization
to promote or mutate; the later kernel must independently validate real
output. Result provenance proves structural consistency, never backend
or session authenticity. Every ``AgentResult`` carries exactly one
explicit ``FallbackEvidence`` — a ``NONE`` layer when no fallback
occurred — so fallback evidence can never be silently omitted. No
status, fallback, or error field chooses a retry, cancellation action,
deadline clock, or candidate/job terminality. The module imports
nothing outside the standard library.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn

#: The one task/result envelope contract version this module defines.
AGENT_CONTRACT_VERSION = 1

#: Maximum length every bounded canonical identifier field accepts.
IDENTIFIER_MAX_LENGTH = 256

_HEX_DIGITS = frozenset("0123456789abcdef")


class ToolCapability(StrEnum):
    """Typed tool capability an agent task may explicitly allow."""

    READ_INPUT = "read_input"
    WEB_SEARCH = "web_search"
    WEB_FETCH = "web_fetch"


class FallbackLayer(StrEnum):
    """Typed fallback layer one result may declare as evidence."""

    NONE = "none"
    NATIVE_PROVIDER = "native_provider"
    SEMANTIC_RETRY = "semantic_retry"


class FallbackReason(StrEnum):
    """Typed reason a declared fallback layer was entered."""

    RATE_LIMIT = "rate_limit"
    QUOTA = "quota"
    BILLING = "billing"
    TIMEOUT = "timeout"
    PROVIDER = "provider"
    AUTH = "auth"
    INVALID_ARTIFACT = "invalid_artifact"


class ResultStatus(StrEnum):
    """Typed status of exactly one agent attempt."""

    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class ValidationState(StrEnum):
    """Typed declared validation evidence for one result's output."""

    UNVALIDATED = "unvalidated"
    VALID = "valid"
    INVALID = "invalid"


class SafeErrorCode(StrEnum):
    """Typed safe error vocabulary a result may carry."""

    PROVIDER = "provider"
    AUTH = "auth"
    QUOTA = "quota"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    INVALID_OUTPUT = "invalid_output"
    INTERNAL = "internal"


@dataclass(frozen=True, slots=True)
class SchemaIdentity:
    """Immutable identity of one output schema; fail-closed on construction.

    Equality covers all three fields: two schemas are the same schema
    only when the name, the version, and the digest all match. The
    schema version is a positive exact int independent from the task
    envelope contract version.
    """

    name: str
    version: int
    sha256: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("name", self.name)
        _require_positive_int("version", self.version)
        _require_sha256("sha256", self.sha256)


@dataclass(frozen=True, slots=True)
class ArtifactRef:
    """Immutable reference to one immutable artifact by digest.

    The ref identifier is an opaque bounded canonical token plus the
    lowercase SHA-256 of the referenced content. It is a declaration,
    not a path or URL permission: nothing in this package resolves,
    reads, or writes it, and verifying the actual external bytes
    belongs to later adapters.
    """

    ref: str
    sha256: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("ref", self.ref)
        _require_sha256("sha256", self.sha256)


@dataclass(frozen=True, slots=True)
class ModelIdentity:
    """Immutable identity of one pinned model; fail-closed on construction."""

    provider: str
    model: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("provider", self.provider)
        _require_canonical_identifier("model", self.model)


@dataclass(frozen=True, slots=True)
class ModelRequest:
    """Immutable model request for one agent task.

    Requires one primary pinned ``ModelIdentity``, an optional
    capability identifier, and the tuple of explicitly allowed fallback
    identities — unique, and never repeating the primary. A capability
    does not resolve or relax the pinned primary model.
    """

    primary: ModelIdentity
    capability: str | None = None
    fallbacks: tuple[ModelIdentity, ...] = ()

    def __post_init__(self) -> None:
        if type(self.primary) is not ModelIdentity:
            _reject("primary must be a ModelIdentity")
        if self.capability is not None:
            _require_canonical_identifier("capability", self.capability)
        _require_tuple_of("fallbacks", self.fallbacks, ModelIdentity)
        seen: set[ModelIdentity] = set()
        for fallback in self.fallbacks:
            if fallback in seen:
                _reject("fallbacks must not repeat a model identity")
            seen.add(fallback)
        if self.primary in self.fallbacks:
            _reject("fallbacks must not repeat the primary model")


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    """Immutable explicit tool capability set for one agent task.

    A tuple of unique actual ``ToolCapability`` members; the empty set
    is allowed. No arbitrary tool name and no shell, write, control,
    spawn, scheduler, or trading capability exists in the vocabulary,
    and returning a value grants no IO rights.
    """

    capabilities: tuple[ToolCapability, ...] = ()

    def __post_init__(self) -> None:
        _require_tuple_of(
            "capabilities", self.capabilities, ToolCapability
        )
        if len(set(self.capabilities)) != len(self.capabilities):
            _reject("capabilities must not repeat a capability")


@dataclass(frozen=True, slots=True)
class TaskIdentity:
    """Immutable identity of one agent task; fail-closed on construction."""

    task_id: str
    task_type: str
    subject_id: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("task_id", self.task_id)
        # Opaque by contract: any canonical identifier is a valid type.
        _require_canonical_identifier("task_type", self.task_type)
        _require_canonical_identifier("subject_id", self.subject_id)


@dataclass(frozen=True, slots=True)
class ExpectedProvenance:
    """Immutable provenance echo one task requires of its result.

    ``invocation_id`` is caller allocated per physical invocation;
    ``prompt`` is the immutable prompt artifact; ``code_revision`` is
    the lowercase 40-hex Git identity. There is no default session
    identity, no runtime allocation, and no uniqueness lookup here.
    """

    invocation_id: str
    prompt: ArtifactRef
    code_revision: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("invocation_id", self.invocation_id)
        if type(self.prompt) is not ArtifactRef:
            _reject("prompt must be an ArtifactRef")
        if (
            type(self.code_revision) is not str
            or len(self.code_revision) != 40
            or any(char not in _HEX_DIGITS for char in self.code_revision)
        ):
            _reject("code_revision must be a lowercase Git commit identity")


@dataclass(frozen=True, slots=True)
class AgentTask:
    """One immutable cognitive request envelope (contract version 1).

    Carries the exact identity, model request, nonempty unique input
    refs, UTC creation/cutoff/deadline timestamps, tool policy, output
    schema identity, and expected provenance. ``created_at`` must
    precede ``deadline`` and ``decision_cutoff`` must not be after it;
    the cutoff may precede creation for retrospective tasks because it
    only labels the caller's evidence boundary — it never inspects
    evidence or changes any research regime. The task is a request
    envelope, not an execution command: it schedules nothing, opens no
    file, and invokes no tool.
    """

    contract_version: int
    identity: TaskIdentity
    model_request: ModelRequest
    input_refs: tuple[ArtifactRef, ...]
    created_at: datetime
    decision_cutoff: datetime
    deadline: datetime
    tool_policy: ToolPolicy
    output_schema: SchemaIdentity
    expected_provenance: ExpectedProvenance

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        if type(self.identity) is not TaskIdentity:
            _reject("identity must be a TaskIdentity")
        if type(self.model_request) is not ModelRequest:
            _reject("model_request must be a ModelRequest")
        _require_tuple_of("input_refs", self.input_refs, ArtifactRef)
        if not self.input_refs:
            _reject("input_refs must not be empty")
        refs = [artifact_ref.ref for artifact_ref in self.input_refs]
        if len(set(refs)) != len(refs):
            _reject("input_refs must not repeat a ref identifier")
        _require_utc("created_at", self.created_at)
        _require_utc("decision_cutoff", self.decision_cutoff)
        _require_utc("deadline", self.deadline)
        if type(self.tool_policy) is not ToolPolicy:
            _reject("tool_policy must be a ToolPolicy")
        if type(self.output_schema) is not SchemaIdentity:
            _reject("output_schema must be a SchemaIdentity")
        if type(self.expected_provenance) is not ExpectedProvenance:
            _reject("expected_provenance must be an ExpectedProvenance")
        if self.created_at >= self.deadline:
            _reject("created_at must precede deadline")
        if self.decision_cutoff > self.deadline:
            _reject("decision_cutoff cannot be after deadline")


@dataclass(frozen=True, slots=True)
class FallbackEvidence:
    """Immutable declared fallback evidence for one result.

    Describes evidence only; it chooses no retry. ``none`` requires
    both the reason and the proof to be absent, every other layer
    requires both present; ``semantic_retry`` requires the
    ``invalid_artifact`` reason while ``native_provider`` forbids it.
    """

    layer: FallbackLayer
    reason: FallbackReason | None = None
    proof: ArtifactRef | None = None

    def __post_init__(self) -> None:
        if type(self.layer) is not FallbackLayer:
            _reject("layer must be a FallbackLayer member")
        if self.reason is not None and type(self.reason) is not (
            FallbackReason
        ):
            _reject("reason must be a FallbackReason member")
        if self.proof is not None and type(self.proof) is not ArtifactRef:
            _reject("proof must be an ArtifactRef")
        if self.layer is FallbackLayer.NONE:
            if self.reason is not None or self.proof is not None:
                _reject(
                    "fallback layer none requires no reason and no proof"
                )
        elif self.reason is None or self.proof is None:
            _reject("fallback evidence requires both reason and proof")
        if (
            self.layer is FallbackLayer.SEMANTIC_RETRY
            and self.reason is not FallbackReason.INVALID_ARTIFACT
        ):
            _reject(
                "semantic_retry fallback requires the invalid_artifact reason"
            )
        if (
            self.layer is FallbackLayer.NATIVE_PROVIDER
            and self.reason is FallbackReason.INVALID_ARTIFACT
        ):
            _reject(
                "native_provider fallback forbids the invalid_artifact reason"
            )


@dataclass(frozen=True, slots=True)
class ResultProvenance:
    """Immutable execution provenance one result may declare.

    ``expected`` must exactly echo the submitted task's expected
    provenance, ``requested`` its primary model — checked by
    ``AgentResult`` against the frozen task snapshot, never assumed
    here. ``execution`` is the execution evidence artifact. The record
    proves structural consistency only; backend/session truth must
    later be verified outside model self-report.
    """

    expected: ExpectedProvenance
    requested: ModelIdentity
    effective: ModelIdentity
    execution: ArtifactRef

    def __post_init__(self) -> None:
        if type(self.expected) is not ExpectedProvenance:
            _reject("expected must be an ExpectedProvenance")
        if type(self.requested) is not ModelIdentity:
            _reject("requested must be a ModelIdentity")
        if type(self.effective) is not ModelIdentity:
            _reject("effective must be a ModelIdentity")
        if type(self.execution) is not ArtifactRef:
            _reject("execution must be an ArtifactRef")


@dataclass(frozen=True, slots=True)
class OutputArtifact:
    """Immutable typed output reference: schema identity plus artifact."""

    schema: SchemaIdentity
    artifact: ArtifactRef

    def __post_init__(self) -> None:
        if type(self.schema) is not SchemaIdentity:
            _reject("schema must be a SchemaIdentity")
        if type(self.artifact) is not ArtifactRef:
            _reject("artifact must be an ArtifactRef")


@dataclass(frozen=True, slots=True)
class Usage:
    """Immutable observed token usage for one attempt.

    Both counters are nonnegative exact ints; ``bool`` is rejected.
    ``None`` at the result means unobserved, never zero. The total is
    derived, so it can never be independently inconsistent.
    """

    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        _require_nonnegative_int("input_tokens", self.input_tokens)
        _require_nonnegative_int("output_tokens", self.output_tokens)

    @property
    def total_tokens(self) -> int:
        """Derived exact total; never an independent truth."""

        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class AgentResult:
    """One immutable attempt result envelope (contract version 1).

    Carries the full immutable task snapshot, one attempt status, one
    explicit fallback evidence record, optional provenance, unique
    output references, optional usage, and the attempt time window,
    plus the declared validation state and safe error codes. The
    fallback evidence is never optional: every result explicitly
    declares its layer — ``NONE`` when no fallback occurred — so an
    omitted field can never masquerade as "no fallback" (issue #112).
    ``task_id`` and ``latency`` are read-only projections from the
    frozen snapshot — never second truths. The invariants:
    ``task.created_at <= started_at < task.deadline``;
    ``finished_at >= started_at``; ``completed``
    additionally finishes strictly before the deadline and requires
    provenance and output; all output schemas equal the task's; every
    present provenance exactly echoes the task's expected provenance
    and primary requested model; without fallback the effective model
    equals the primary while a non-none fallback requires provenance
    and an explicitly allowed effective model; missing provenance never
    permits fallback, completion, validity, or usage; unknown identity
    on failure stays ``None`` and is never fabricated from the request;
    completed+unvalidated and completed+valid carry no errors while
    completed+invalid carries exactly ``invalid_output``; non-completed
    results are unvalidated, output-free, and carry at least one error
    — ``failed`` admits only provider/auth/quota/internal,
    ``timed_out`` exactly timeout, ``cancelled`` exactly cancelled.
    Earlier operational timeouts stay representable; no deadline
    clock, cancellation action, retry or terminal decision is
    inferred. ``ValidationState`` is declared evidence only — never an
    authorization or capability to promote or mutate.
    """

    contract_version: int
    task: AgentTask
    status: ResultStatus
    started_at: datetime
    finished_at: datetime
    validation_state: ValidationState
    errors: tuple[SafeErrorCode, ...]
    fallback_evidence: FallbackEvidence
    provenance: ResultProvenance | None = None
    outputs: tuple[OutputArtifact, ...] = ()
    usage: Usage | None = None

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        if type(self.task) is not AgentTask:
            _reject("task must be an AgentTask")
        if type(self.status) is not ResultStatus:
            _reject("status must be a ResultStatus member")
        _require_utc("started_at", self.started_at)
        _require_utc("finished_at", self.finished_at)
        if type(self.validation_state) is not ValidationState:
            _reject("validation_state must be a ValidationState member")
        _require_tuple_of("errors", self.errors, SafeErrorCode)
        if len(set(self.errors)) != len(self.errors):
            _reject("errors must not repeat an error code")
        if type(self.fallback_evidence) is not FallbackEvidence:
            _reject("fallback_evidence must be a FallbackEvidence")
        if self.provenance is not None and type(self.provenance) is not (
            ResultProvenance
        ):
            _reject("provenance must be a ResultProvenance")
        _require_tuple_of("outputs", self.outputs, OutputArtifact)
        artifact_refs = [output.artifact.ref for output in self.outputs]
        if len(set(artifact_refs)) != len(artifact_refs):
            _reject("outputs must not repeat an artifact ref identifier")
        for output in self.outputs:
            if output.schema != self.task.output_schema:
                _reject("output schemas must equal the task output_schema")
        if self.usage is not None and type(self.usage) is not Usage:
            _reject("usage must be a Usage")

        if self.started_at < self.task.created_at:
            _reject("started_at cannot precede task created_at")
        if self.started_at >= self.task.deadline:
            _reject("started_at must precede the task deadline")
        if self.finished_at < self.started_at:
            _reject("finished_at cannot precede started_at")

        if self.provenance is not None:
            if self.provenance.expected != self.task.expected_provenance:
                _reject("provenance must echo the task expected_provenance")
            if self.provenance.requested != self.task.model_request.primary:
                _reject("provenance must echo the primary requested model")
            if self.fallback_evidence.layer is not FallbackLayer.NONE:
                if (
                    self.provenance.effective
                    not in self.task.model_request.fallbacks
                ):
                    _reject(
                        "fallback effective model must be an allowed"
                        " fallback model"
                    )
            elif (
                self.provenance.effective != self.task.model_request.primary
            ):
                _reject(
                    "effective model must equal the primary requested model"
                    " without fallback"
                )

        if (
            self.fallback_evidence.layer is not FallbackLayer.NONE
            and self.provenance is None
        ):
            _reject("fallback evidence requires provenance")
        if self.usage is not None and self.provenance is None:
            _reject("usage requires provenance")

        if self.status is ResultStatus.COMPLETED:
            if self.finished_at >= self.task.deadline:
                _reject(
                    "completed results must finish strictly before"
                    " the deadline"
                )
            if self.provenance is None:
                _reject("completed results require provenance")
            if not self.outputs:
                _reject("completed results require output artifacts")
            if (
                self.validation_state is ValidationState.UNVALIDATED
                and self.errors
            ):
                _reject("unvalidated completed results cannot carry errors")
            if (
                self.validation_state is ValidationState.VALID
                and self.errors
            ):
                _reject("valid completed results cannot carry errors")
            if self.validation_state is ValidationState.INVALID and (
                self.errors != (SafeErrorCode.INVALID_OUTPUT,)
            ):
                _reject(
                    "invalid completed results must carry exactly"
                    " invalid_output"
                )
        else:
            if self.validation_state is not ValidationState.UNVALIDATED:
                _reject("non-completed results must be unvalidated")
            if self.outputs:
                _reject("non-completed results cannot carry output artifacts")
            if not self.errors:
                _reject("non-completed results require at least one error")
            if self.status is ResultStatus.FAILED:
                allowed = {
                    SafeErrorCode.PROVIDER,
                    SafeErrorCode.AUTH,
                    SafeErrorCode.QUOTA,
                    SafeErrorCode.INTERNAL,
                }
                if any(code not in allowed for code in self.errors):
                    _reject(
                        "failed results admit only provider, auth, quota,"
                        " and internal errors"
                    )
            elif self.status is ResultStatus.TIMED_OUT:
                if self.errors != (SafeErrorCode.TIMEOUT,):
                    _reject("timed_out results must carry exactly timeout")
            elif self.errors != (SafeErrorCode.CANCELLED,):
                _reject("cancelled results must carry exactly cancelled")

    @property
    def task_id(self) -> str:
        """Read-only projection of the frozen task's identity."""

        return self.task.identity.task_id

    @property
    def latency(self) -> timedelta:
        """Derived exact attempt latency; never an independent truth."""

        return self.finished_at - self.started_at


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection used by every check.

    The message names only the field and the expectation — a rejected
    value is never rendered into it — and ``from None`` suppresses
    exception chaining, so an exception active at the raise site can
    never travel into any later ``str``/``repr``/traceback rendering
    of the rejection.
    """

    raise ValueError(message) from None


def _require_canonical_identifier(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > IDENTIFIER_MAX_LENGTH
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be a canonical identifier")


def _require_contract_version(name: str, value: int) -> None:
    if (
        type(value) is not int
        or value != AGENT_CONTRACT_VERSION
    ):
        _reject(f"{name} must be exactly {AGENT_CONTRACT_VERSION}")


def _require_positive_int(name: str, value: int) -> None:
    if type(value) is not int or value < 1:
        _reject(f"{name} must be a positive integer")


def _require_nonnegative_int(name: str, value: int) -> None:
    if type(value) is not int or value < 0:
        _reject(f"{name} must be a non-negative integer")


def _require_sha256(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_utc(name: str, value: datetime) -> None:
    """Require the exact ``datetime`` with an immutable zero-UTC zone.

    Only the real ``datetime`` class with a ``datetime.timezone``
    instance whose offset is exactly zero is accepted: naive datetimes,
    nonzero offsets, datetime subclasses (including ones that spoof
    ``utcoffset``), custom or mutable tzinfo implementations, and
    plain dates are rejected — never normalized or copied — so an
    accepted temporal value cannot change its offset afterwards. The
    type checks short-circuit before ``utcoffset`` is ever consulted,
    so no attacker-controlled tzinfo method runs during validation.
    """

    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_tuple_of(name: str, value: tuple, item_type: type) -> None:
    if type(value) is not tuple:
        _reject(f"{name} must be a tuple")
    for item in value:
        if type(item) is not item_type:
            _reject(f"{name} items must be {item_type.__name__} values")
