"""V3-04V3c4b2 application provider-neutral one-unit spawn executor.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-06-v3-04v3c4b2-provider-neutral-one-unit-spawn-outcome-plan.md``
is authoritative; this docstring maps it to code): one bounded service
that consumes exactly one strict durable c4b1 ``REQUESTED`` record,
constructs one deterministic bounded provider-neutral request from that
record, durably crosses a pre-call authorization boundary, invokes one
injected provider port at most once only when this invocation owns the
freshly inserted authorization, and appends one immutable ``ACCEPTED``,
``REJECTED``, or ``UNKNOWN`` outcome fact. It is the first V3-04V3c4
slice permitted to invoke a provider-shaped port — and only an injected
hermetic fake exists here. There is no OpenClaw, Gateway, Agent
backend, process, network, session, credential, environment,
filesystem, CLI, API, scheduler, Prefect, Product Control, or
production composition, no concrete provider selection call site, no
Agent result construction or validation, no child ``DomainJob``,
task, output, artifact, session, or runtime row, no sequence-4 SPAWN
proof or ``COMPLETED`` checkpoint, no batch execution, no
reconciliation after an immutable ``UNKNOWN`` fact, and no retry,
rotation, admission, reservation, capacity, concurrency, fairness,
batching, or deadline-service policy. V2 remains production authority.

The slice does not claim exactly-once external effects: SQLite and an
external provider do not share one atomic transaction. The one honest
cross-boundary contract is that a durable fresh pre-call authorization
grants one application invocation the one provider call; every replay,
crash gap, transport ambiguity, or unresolved persistence result fails
closed without another provider call. ``UNKNOWN`` is a successful
containment fact, not a retry decision and not evidence of acceptance
or rejection: a restart that finds an authorization without an outcome
appends exactly one ``UNKNOWN/restart_unresolved`` fact with zero
provider calls and never rewrites it, and only a separately reviewed
reconciliation slice may ever resolve it further.

The genuine predecessors are consumed, never reconstructed: the frozen
``ExecuteSidecarSpawnAttempt`` carries only the exact c4b1
``SidecarSpawnAttemptRequestRecord`` (revalidated through its own
constructor at request construction and again at service entry), the
exact positive current parent attempt count, the exact UTC dispatch
time, and the secret claim token (excluded from ``repr``). The service
performs exactly one strict ``get_spawn_attempt`` read and requires
exact equality to the supplied record including the store-observed
``recorded_at``; the concrete repository then independently reloads
and re-proves every binding. The caller cannot supply or override a
provider id, contract version, binding fingerprint, request id,
fingerprint, or idempotency key, any occurrence/parent/intent/
descriptor/unit/work-item/task/route/packet/output/model/profile/
fallback/tool/schema/prompt binding, an external handle, outcome,
reason, provider evidence, or retry behavior: the route fingerprint
and every content address are copied unchanged from the committed c4b1
record, and the provider binding is an immutable property of the
injected port validated by the service without external IO.

The typed evidence contract has no arbitrary message, exception,
payload, transcript, path, URL, credential, or metadata bag: an
accepted state is never inferred from a normal Python return, and only
an exact-class :class:`SidecarSpawnProviderEvidence` value whose
constructor invariants and complete request echo pass can produce
``ACCEPTED``. A provider exception, typed timeout, typed cancellation,
wrong return type, malformed or mismatched evidence, or any other
ambiguous provider return maps to the corresponding synthesized
``UNKNOWN`` containment reason; no source exception text or rejected
value is persisted or rendered.

No fixed failure or ``repr`` includes claim tokens, canonical payload
JSON, provider request content, routes, task/packet/output content,
external handles, ids, fingerprints, idempotency keys, source
exception text, SQL text, paths, URLs, environment, credentials,
prompts, sessions, or hostile values; exception chaining is suppressed
at the fixed secret-safe boundaries. This module imports only the
standard library and the public c4b1/c4b2 persistence value contracts
plus their module-private command mints and the dispatch consume; it
grants no production authority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.persistence.errors import (
    SidecarSpawnProviderAttemptRejection,
    SidecarSpawnProviderOutcomeConflict,
    SidecarStoreError,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SidecarSpawnAttemptRequestRecord,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_EXTERNAL_HANDLE_MAX_LENGTH,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnProviderAttempt,
    SidecarSpawnProviderAttemptGrant,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderBinding,
    SidecarSpawnProviderOutcome,
    SidecarSpawnProviderOutcomeRecord,
    SidecarSpawnProviderRequest,
    SidecarSpawnUnknownReason,
    _consume_spawn_provider_attempt_dispatch,
    _mint_spawn_provider_attempt_command,
    _mint_spawn_provider_outcome_command,
    build_sidecar_spawn_provider_attempt,
    build_sidecar_spawn_provider_outcome,
    build_sidecar_spawn_provider_request,
)

_UNPROVEN_C4B1_RECORD_TEXT = (
    "the supplied spawn-attempt record does not equal the one durable "
    "REQUESTED record of its occurrence and unit; no provider request "
    "is built and no authorization is attempted"
)

_UNPROVEN_BEGIN_RETURN_TEXT = (
    "the begin_spawn_provider_attempt return is neither the exact fresh "
    "grant nor the exact replayed authorization of the derived provider "
    "request; nothing is dispatched"
)

_UNPROVEN_OUTCOME_RETURN_TEXT = (
    "the append_spawn_provider_outcome return does not reconstruct the "
    "appended outcome semantics; no outcome is returned"
)

_UNPROVEN_RESOLUTION_OUTCOME_TEXT = (
    "the read provider outcome does not bind the held authorization; "
    "nothing is returned"
)

_NOT_GENUINE_BINDING_TEXT = (
    "the injected provider port must carry one exact genuine immutable "
    "SidecarSpawnProviderBinding"
)


class SidecarSpawnProviderDecision(StrEnum):
    """The closed provider decision vocabulary of one typed evidence."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class SidecarSpawnProviderTimeout(Exception):
    """One typed provider timeout signal.

    A hermetic provider port raises exactly this class — never a bare
    ``TimeoutError`` or arbitrary text — to report an ambiguous
    transport timeout; the executor maps it to the synthesized
    ``UNKNOWN/provider_timeout`` containment fact and persists no
    exception text.
    """

    TIMEOUT_TEXT = "the provider call timed out; the outcome is unknown"

    def __init__(self) -> None:
        super().__init__(self.TIMEOUT_TEXT)


class SidecarSpawnProviderCancelled(Exception):
    """One typed provider cancellation signal.

    A hermetic provider port raises exactly this class to report an
    ambiguous cancellation; the executor maps it to the synthesized
    ``UNKNOWN/provider_cancelled`` containment fact and persists no
    exception text.
    """

    CANCELLED_TEXT = "the provider call was cancelled; the outcome is unknown"

    def __init__(self) -> None:
        super().__init__(self.CANCELLED_TEXT)


class SidecarSpawnProviderAttemptCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved begin-commit failure.

    Distinctly named so it can never collide with any predecessor
    application's same-scene commit-unknown failure or with the outcome
    commit-unknown type. Raised only after a ``SidecarStoreError`` when
    the one strict authorization read does not prove the exact derived
    authorization row: the outcome is never guessed as a rejection, an
    absence, or an authorization, no dispatch capability exists, and
    durable state must be resolved by exact replay or read. The fixed
    text names only the failure category, and raise sites suppress
    exception chaining.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the spawn-provider authorization commit outcome is unknown and "
        "the exact authorization row is not proven; no provider call is "
        "made; durable state must be resolved by exact replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


class SidecarSpawnProviderOutcomeCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved outcome-commit failure.

    Raised only after a ``SidecarStoreError`` when the one strict
    outcome read does not prove the exact appended outcome row: the
    outcome is never guessed as absent, rejected, or successful, no
    write or provider retry happens, and durable state must be resolved
    by exact replay or read.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the spawn-provider outcome commit outcome is unknown and the "
        "exact outcome row is not proven; no write or provider retry "
        "happens; durable state must be resolved by exact replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderEvidence:
    """One immutable typed provider evidence value; fail-closed.

    The complete exact provider-request echo, one actual decision
    member, the exact UTC observation time, and the optional bounded
    external handle under the closed matrix: ``ACCEPTED`` requires one
    non-empty bounded handle, ``REJECTED`` and ``UNKNOWN`` carry none.
    The constructor re-runs the echoed request's complete frozen
    invariants, so a drifted or forged echo, a non-member decision, a
    non-UTC time, or a handle on a non-accepted state rejects before
    the value exists. The provider contract intentionally has no
    arbitrary message, exception, payload, transcript, path, URL,
    credential, or metadata bag, and an accepted state is never
    inferred from a normal Python return: only this exact class,
    revalidated by the executor together with the complete echo
    equality, can produce ``ACCEPTED``.
    """

    request: SidecarSpawnProviderRequest
    decision: SidecarSpawnProviderDecision
    observed_at: datetime
    external_handle: str | None = None

    def __post_init__(self) -> None:
        if type(self.request) is not SidecarSpawnProviderRequest:
            _reject("request must be a SidecarSpawnProviderRequest")
        SidecarSpawnProviderRequest.__post_init__(self.request)
        if type(self.decision) is not SidecarSpawnProviderDecision:
            _reject("decision must be a SidecarSpawnProviderDecision member")
        _require_utc("observed_at", self.observed_at)
        if self.observed_at < self.request.dispatch_at:
            _reject(
                "observed_at must not precede the echoed request's "
                "dispatch time; the provider cannot observe before the "
                "authorized dispatch"
            )
        if self.decision is SidecarSpawnProviderDecision.ACCEPTED:
            handle = self.external_handle
            if (
                type(handle) is not str
                or not handle
                or len(handle)
                > SIDECAR_SPAWN_PROVIDER_EXTERNAL_HANDLE_MAX_LENGTH
                or handle != handle.strip()
                or any(
                    not character.isprintable() or character in "\r\n\t"
                    for character in handle
                )
            ):
                _reject(
                    "accepted evidence must carry one bounded canonical "
                    "external handle"
                )
        elif self.external_handle is not None:
            _reject(
                "only accepted evidence carries an external handle"
            )


class SidecarSpawnProviderPort(Protocol):
    """The narrow provider-neutral surface one executor may call.

    Exposes exactly the immutable :class:`SidecarSpawnProviderBinding`
    property and one ``spawn(request)`` returning typed evidence. The
    binding identifies a provider-shaped capability without naming any
    concrete runtime; selecting and injecting the port is composition
    authority for a future slice. There is no second method, retry,
    status lookup, cancel, replace, close, health check, sleep,
    backoff, loop, or fallback here, and one service invocation calls
    ``spawn`` zero or one times.
    """

    @property
    def binding(self) -> SidecarSpawnProviderBinding:
        """The immutable provider binding of this port."""
        ...

    def spawn(
        self, request: SidecarSpawnProviderRequest
    ) -> SidecarSpawnProviderEvidence:
        """Perform the one provider call; return typed evidence."""
        ...


class SidecarSpawnProviderPersistencePort(Protocol):
    """The narrow persistence surface one executor may use.

    Exactly the existing strict c4b1 one-read ``get_spawn_attempt`` and
    the four c4b2 repository semantics: the transactional
    ``begin_spawn_provider_attempt(command)`` returning the fresh grant
    or the replayed authorization record, the read-transaction
    ``get_spawn_provider_attempt(provider_idempotency_key)``, the
    transactional ``append_spawn_provider_outcome(command)``, and the
    read-transaction ``get_spawn_provider_outcome(authorization_id)``.
    The concrete isolated V3 sidecar repository satisfies this Protocol
    structurally; no wrapper store, second ledger, connection, private
    repository interior, or any other read or write is reachable
    through it.
    """

    def get_spawn_attempt(
        self, occurrence_id: str, unit_id: str
    ) -> SidecarSpawnAttemptRequestRecord | None:
        """Return the strictly decoded c4b1 record, or ``None``."""
        ...

    def begin_spawn_provider_attempt(
        self, command: object
    ) -> SidecarSpawnProviderAttemptGrant | SidecarSpawnProviderAttemptRecord:
        """Authorize at most once; return the fresh grant or replay."""
        ...

    def get_spawn_provider_attempt(
        self, provider_idempotency_key: str
    ) -> SidecarSpawnProviderAttemptRecord | None:
        """Return the strictly decoded authorization, or ``None``."""
        ...

    def append_spawn_provider_outcome(
        self, command: object
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Append exactly one immutable outcome row, with exact replay."""
        ...

    def get_spawn_provider_outcome(
        self, authorization_id: str
    ) -> SidecarSpawnProviderOutcomeRecord | None:
        """Return the strictly decoded outcome, or ``None``."""
        ...


@dataclass(frozen=True, slots=True)
class ExecuteSidecarSpawnAttempt:
    """One immutable one-unit provider dispatch request; fail-closed.

    The caller supplies only the exact c4b1 ``REQUESTED`` record this
    invocation consumes, the exact positive current parent attempt
    count the authorization fences, the exact UTC dispatch time, and
    the secret claim token (never rendered). Construction re-runs the
    record's complete constructor invariants, so a subclass, mapping,
    tuple, duck type, tampered exact-class copy, or reflectively
    mutated nested value rejects with fixed secret-safe text before the
    request value exists; the service independently re-validates the
    same checks at entry as defense in depth. No field can name a
    provider id, binding fingerprint, request id, fingerprint, or
    idempotency key, an occurrence, parent, intent, descriptor, unit,
    work item, task, route, model, profile, fallback, tool policy,
    packet, output, prompt, or schema binding, an external handle, an
    outcome, provider evidence, or any retry behavior.
    """

    spawn_attempt_record: SidecarSpawnAttemptRequestRecord
    expected_attempt_count: int
    dispatch_at: datetime
    claim_token: str = field(repr=False)

    def __post_init__(self) -> None:
        if (
            type(self.spawn_attempt_record)
            is not SidecarSpawnAttemptRequestRecord
        ):
            _reject(
                "spawn_attempt_record must be a "
                "SidecarSpawnAttemptRequestRecord"
            )
        SidecarSpawnAttemptRequestRecord.__post_init__(
            self.spawn_attempt_record
        )
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("dispatch_at", self.dispatch_at)
        if self.dispatch_at < self.spawn_attempt_record.request.requested_at:
            _reject(
                "dispatch_at must not precede the c4b1 request time it "
                "consumes"
            )
        if type(self.claim_token) is not str or not self.claim_token.strip():
            _reject("claim_token must be non-empty text")


class SidecarSpawnProviderExecutor:
    """The one application provider-neutral one-unit executor.

    Constructed over one injected
    :class:`SidecarSpawnProviderPersistencePort` and one injected
    :class:`SidecarSpawnProviderPort`. One ``execute_one`` invocation
    performs the exact bounded flow: strict request and c4b1 record
    revalidation, the one strict c4b1 equality read, the injected
    binding validation without external IO, the deterministic provider
    request build, at most one ``begin_spawn_provider_attempt`` call,
    at most one authorization resolution read, the one outcome read or
    synthesized ``UNKNOWN/restart_unresolved`` append with zero
    provider calls for every replayed or resolution-read
    authorization, exactly one ``provider.spawn`` call only through
    the fresh grant's single-use dispatch capability, the typed
    evidence interpretation, at most one outcome append, and at most
    one outcome resolution read. There is no loop, recursion, sleep,
    backoff, retry, second provider call, second begin call, second
    outcome append, batch iteration, or fallback call.
    """

    def __init__(
        self,
        persistence_port: SidecarSpawnProviderPersistencePort,
        provider: SidecarSpawnProviderPort,
    ) -> None:
        for name in (
            "get_spawn_attempt",
            "begin_spawn_provider_attempt",
            "get_spawn_provider_attempt",
            "append_spawn_provider_outcome",
            "get_spawn_provider_outcome",
        ):
            if not callable(getattr(persistence_port, name, None)):
                raise TypeError(
                    "SidecarSpawnProviderExecutor requires a persistence "
                    "port exposing the c4b1 one-read and the four c4b2 "
                    "spawn-provider semantics"
                ) from None
        if not callable(getattr(provider, "spawn", None)):
            raise TypeError(
                "SidecarSpawnProviderExecutor requires a provider port "
                "exposing spawn"
            ) from None
        # The binding is read exactly once, here: the property itself
        # may be computed, so one normalized read freezes the validated
        # immutable value this executor uses for every request. No
        # later re-read exists, so an alternating property can never
        # validate one binding and authorize another, and a throwing
        # property surfaces only the fixed secret-safe rejection.
        self._binding = _read_genuine_provider_binding(provider)
        self._port = persistence_port
        self._provider = provider

    def execute_one(
        self, request: ExecuteSidecarSpawnAttempt
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Execute at most one provider call for one authorized unit."""
        if type(request) is not ExecuteSidecarSpawnAttempt:
            raise TypeError(
                "execute_one requires an ExecuteSidecarSpawnAttempt"
            ) from None
        record = request.spawn_attempt_record
        SidecarSpawnAttemptRequestRecord.__post_init__(record)
        # Step 2: the one strict c4b1 equality read. Absence, a wrong
        # type, a different valid record, or corruption fails closed;
        # the store's own typed failures propagate unchanged.
        durable = self._port.get_spawn_attempt(
            record.request.occurrence_id, record.request.unit_id
        )
        if type(durable) is not SidecarSpawnAttemptRequestRecord or (
            durable != record
        ):
            raise SidecarSpawnProviderAttemptRejection(
                _UNPROVEN_C4B1_RECORD_TEXT
            ) from None
        # Step 4: the one deterministic provider-neutral request, built
        # only from the construction-frozen binding and committed
        # values.
        provider_request = build_sidecar_spawn_provider_request(
            binding=self._binding,
            record=durable,
            dispatch_at=request.dispatch_at,
        )
        command = _mint_spawn_provider_attempt_command(
            provider_request=provider_request,
            expected_attempt_count=request.expected_attempt_count,
            claim_token=request.claim_token,
        )
        try:
            result = self._port.begin_spawn_provider_attempt(command)
        except SidecarStoreError:
            return self._resolve_after_unknown_begin(provider_request)
        if type(result) is SidecarSpawnProviderAttemptGrant:
            # Steps 8-11: only the fresh grant's single-use capability
            # permits the one provider call.
            authorization_record = _consume_spawn_provider_attempt_dispatch(
                result, provider_request
            )
            outcome = self._invoke_provider(
                provider_request,
                authorization_record.authorization,
            )
            return self._append_outcome(outcome)
        if type(result) is SidecarSpawnProviderAttemptRecord:
            authorization = build_sidecar_spawn_provider_attempt(
                provider_request=provider_request
            )
            if not _record_proves_authorization(result, authorization):
                raise SidecarSpawnProviderAttemptRejection(
                    _UNPROVEN_BEGIN_RETURN_TEXT
                ) from None
            return self._resolve_no_dispatch_outcome(result)
        raise SidecarSpawnProviderAttemptRejection(
            _UNPROVEN_BEGIN_RETURN_TEXT
        ) from None

    def _resolve_after_unknown_begin(
        self, provider_request: SidecarSpawnProviderRequest
    ) -> SidecarSpawnProviderOutcomeRecord:
        """One strict authorization read; never a dispatch.

        The begin commit outcome is unknown: an exact row proves only
        that the authorization may have committed and grants no
        dispatch capability; absence or a different row raises the
        fixed commit-unknown and makes zero provider calls. A read that
        is itself unavailable or corrupt propagates that exact
        category.
        """

        read = self._port.get_spawn_provider_attempt(
            provider_request.provider_idempotency_key
        )
        authorization = build_sidecar_spawn_provider_attempt(
            provider_request=provider_request
        )
        if not _record_proves_authorization(read, authorization):
            raise SidecarSpawnProviderAttemptCommitUnknown() from None
        return self._resolve_no_dispatch_outcome(read)

    def _resolve_no_dispatch_outcome(
        self, authorization_record: SidecarSpawnProviderAttemptRecord
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Replay containment: one outcome read or one synthesized
        ``UNKNOWN`` append, with zero provider calls."""

        existing = self._port.get_spawn_provider_outcome(
            authorization_record.authorization.authorization_id
        )
        if existing is not None:
            if not _outcome_record_proves_authorization(
                existing, authorization_record
            ):
                raise SidecarSpawnProviderOutcomeConflict(
                    _UNPROVEN_RESOLUTION_OUTCOME_TEXT
                ) from None
            return existing
        outcome = build_sidecar_spawn_provider_outcome(
            authorization=authorization_record.authorization,
            state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
            unknown_reason=SidecarSpawnUnknownReason.RESTART_UNRESOLVED,
            observed_at=_now_utc(),
        )
        return self._append_outcome(outcome)

    def _invoke_provider(
        self,
        provider_request: SidecarSpawnProviderRequest,
        authorization: SidecarSpawnProviderAttempt,
    ) -> SidecarSpawnProviderOutcome:
        """Call the provider exactly once and interpret the evidence.

        Only exact valid typed evidence of the exact request becomes
        accepted, rejected, or provider-unknown; a provider exception,
        typed timeout, typed cancellation, wrong return type, or
        malformed/mismatched evidence becomes the corresponding
        synthesized ``UNKNOWN`` containment fact. Every synthesized
        observation time is sampled *after* the ambiguous provider
        event — after the raise or after the validation failure — so
        the recorded time never precedes the event it observes. No
        source exception text or rejected value is persisted or
        rendered.
        """

        try:
            evidence = self._provider.spawn(provider_request)
        except SidecarSpawnProviderTimeout:
            return build_sidecar_spawn_provider_outcome(
                authorization=authorization,
                state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
                unknown_reason=SidecarSpawnUnknownReason.PROVIDER_TIMEOUT,
                observed_at=_now_utc(),
            )
        except SidecarSpawnProviderCancelled:
            return build_sidecar_spawn_provider_outcome(
                authorization=authorization,
                state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
                unknown_reason=SidecarSpawnUnknownReason.PROVIDER_CANCELLED,
                observed_at=_now_utc(),
            )
        except Exception:
            return build_sidecar_spawn_provider_outcome(
                authorization=authorization,
                state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
                unknown_reason=SidecarSpawnUnknownReason.PROVIDER_EXCEPTION,
                observed_at=_now_utc(),
            )
        try:
            if type(evidence) is not SidecarSpawnProviderEvidence:
                raise ValueError("wrong provider return type")
            SidecarSpawnProviderEvidence.__post_init__(evidence)
            if evidence.request != provider_request:
                raise ValueError("the request echo drifted")
        except Exception:
            return build_sidecar_spawn_provider_outcome(
                authorization=authorization,
                state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
                unknown_reason=SidecarSpawnUnknownReason.PROVIDER_MALFORMED,
                observed_at=_now_utc(),
            )
        if evidence.decision is SidecarSpawnProviderDecision.ACCEPTED:
            return build_sidecar_spawn_provider_outcome(
                authorization=authorization,
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
                observed_at=evidence.observed_at,
                external_handle=evidence.external_handle,
            )
        if evidence.decision is SidecarSpawnProviderDecision.REJECTED:
            return build_sidecar_spawn_provider_outcome(
                authorization=authorization,
                state=SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
                observed_at=evidence.observed_at,
            )
        return build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
            unknown_reason=SidecarSpawnUnknownReason.PROVIDER_UNKNOWN,
            observed_at=evidence.observed_at,
        )

    def _append_outcome(
        self, outcome: SidecarSpawnProviderOutcome
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Append the immutable outcome at most once; resolve an
        uncertain commit with at most one strict read."""

        command = _mint_spawn_provider_outcome_command(outcome=outcome)
        try:
            record = self._port.append_spawn_provider_outcome(command)
        except SidecarStoreError:
            read = self._port.get_spawn_provider_outcome(
                outcome.authorization_id
            )
            if type(read) is SidecarSpawnProviderOutcomeRecord and (
                _outcome_record_reconstructs(read)
                and read.outcome == outcome
            ):
                return read
            raise SidecarSpawnProviderOutcomeCommitUnknown() from None
        if (
            type(record) is not SidecarSpawnProviderOutcomeRecord
            or not _outcome_record_reconstructs(record)
            or record.outcome != outcome
        ):
            raise SidecarSpawnProviderOutcomeConflict(
                _UNPROVEN_OUTCOME_RETURN_TEXT
            ) from None
        return record


def _now_utc() -> datetime:
    """The one local UTC observation clock of synthesized containment."""

    return datetime.now(UTC)


def _read_genuine_provider_binding(
    provider: object,
) -> SidecarSpawnProviderBinding:
    """Read and validate the port's binding exactly once, fail-closed.

    The single property read of the executor's lifetime: any property
    failure — a raise, a wrong type, a forged value — surfaces only
    the fixed secret-safe rejection with suppressed chaining, and the
    validated immutable value this returns is the one binding every
    provider request of this executor is built from. There is no later
    re-read, so a computed or alternating property can never split
    validation from authorization.
    """

    try:
        binding = provider.binding
    except Exception:
        raise TypeError(_NOT_GENUINE_BINDING_TEXT) from None
    if type(binding) is not SidecarSpawnProviderBinding:
        raise TypeError(_NOT_GENUINE_BINDING_TEXT) from None
    try:
        SidecarSpawnProviderBinding.__post_init__(binding)
    except Exception:
        raise TypeError(_NOT_GENUINE_BINDING_TEXT) from None
    return binding


def _record_proves_authorization(
    record: object,
    authorization: SidecarSpawnProviderAttempt,
) -> bool:
    """Whether one returned authorization record is the exact original.

    Defense in depth at the application boundary: the exact record
    class is required, its complete constructor invariants — including
    the store-observed ``recorded_at`` never preceding the authorized
    dispatch time — are re-run over the supplied value's current
    fields, and every authorization semantic must equal the freshly
    derived authorization. A structurally injected port returning a
    self-consistent record around drifted semantics or an impossible
    metadata pair therefore fails closed instead of authorizing
    anything.
    """

    if type(record) is not SidecarSpawnProviderAttemptRecord:
        return False
    try:
        SidecarSpawnProviderAttemptRecord.__post_init__(record)
    except Exception:
        return False
    return record.authorization == authorization


def _outcome_record_reconstructs(record: object) -> bool:
    """Whether one outcome record re-proves its own constructor."""

    if type(record) is not SidecarSpawnProviderOutcomeRecord:
        return False
    try:
        SidecarSpawnProviderOutcomeRecord.__post_init__(record)
    except Exception:
        return False
    return True


def _outcome_record_proves_authorization(
    record: object,
    authorization_record: SidecarSpawnProviderAttemptRecord,
) -> bool:
    """Whether one read outcome record proves the held authorization.

    The exact record class and its complete constructor invariants are
    re-run first, then every binding the outcome copied from the
    authorized provider request — the authorization identity and
    fingerprint, the c4b1 attempt identity, the occurrence and
    immutable parent binding, the sequence-3 intent identity, the
    descriptor and selected-unit identities, the complete provider
    binding, the provider request identity, and the observation-time
    floor — must equal the held authorization. A structurally injected
    port returning a self-consistent accepted outcome rebuilt around
    the same shaped authorization id but any other binding therefore
    fails closed instead of reporting acceptance.
    """

    if not _outcome_record_reconstructs(record):
        return False
    held = authorization_record.authorization.provider_request
    outcome = record.outcome
    return (
        outcome.authorization_id
        == authorization_record.authorization.authorization_id
        and outcome.authorization_fingerprint
        == authorization_record.authorization.authorization_fingerprint
        and outcome.spawn_attempt_id == held.spawn_attempt_id
        and outcome.spawn_attempt_fingerprint
        == held.spawn_attempt_fingerprint
        and outcome.spawn_attempt_idempotency_key
        == held.spawn_attempt_idempotency_key
        and outcome.occurrence_id == held.occurrence_id
        and outcome.parent_job_identity == held.parent_job_identity
        and outcome.parent_job_fingerprint == held.parent_job_fingerprint
        and outcome.spawn_intent_checkpoint_id
        == held.spawn_intent_checkpoint_id
        and outcome.spawn_intent_fingerprint == held.spawn_intent_fingerprint
        and outcome.descriptor_id == held.descriptor_id
        and outcome.descriptor_fingerprint == held.descriptor_fingerprint
        and outcome.unit_id == held.unit_id
        and outcome.unit_fingerprint == held.unit_fingerprint
        and outcome.provider_binding == held.binding
        and outcome.provider_request_id == held.provider_request_id
        and outcome.provider_request_fingerprint
        == held.provider_request_fingerprint
        and outcome.provider_idempotency_key
        == held.provider_idempotency_key
        and outcome.observed_at >= held.dispatch_at
    )


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection used by every check."""

    raise ValueError(message) from None
