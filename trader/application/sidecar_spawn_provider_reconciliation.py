"""V3-04V3c4b3a application provider-neutral one-unit spawn
reconciliation truth.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-07-v3-04v3c4b3a-provider-neutral-spawn-reconciliation-plan.md``
is authoritative; this docstring maps it to code): one bounded service
that consumes exactly one genuine durable c4b2 provider
attempt/outcome pair, asks one injected read-only reconciliation port
whether the exact provider/idempotency/request/unit binding already
authorized by c4b2 has a terminal provider disposition, and appends at
most one immutable normalized observation. Reconciliation is not a
second spawn attempt and is not evidence that a child task ran or
succeeded: an ``accepted`` observation proves only that the same remote
spawn request was accepted, a ``rejected`` observation proves only that
it was rejected, and neither proves Agent result validity, child
execution, output publication, semantic success, sequence-4 SPAWN
completion, global completeness, or run GREEN. There is no OpenClaw,
Gateway, Agent backend, process, network, session, credential,
environment, filesystem, CLI, API, scheduler, Prefect, Product Control,
or production composition, no concrete provider selection call site, no
spawn call, retry, fallback, cancel, replace, close, health check, or
any other provider mutation, no batch or global reconciliation, no
#260 expected-vs-actual completeness, no #229 fairness/capacity policy,
no effect-proof capability, and no c4b3b authority. V2 remains
production.

Only an original c4b2 ``UNKNOWN`` outcome may reach the injected
reconciliation port: original ``ACCEPTED`` and ``REJECTED`` outcomes
are already terminal provider evidence, so the service returns them as
the typed ``terminal_original`` result with zero reconciliation
queries and zero writes. An existing terminal reconciliation
observation returns as ``terminal_reconciled`` with zero queries and
zero writes. Every ambiguous provider event — typed unknown, absence,
exception, typed timeout, typed cancellation, wrong return type,
malformed fields, mismatched request echo, binding drift, or time
drift — maps to the corresponding synthesized immutable ``UNKNOWN``
observation; no source exception text or hostile return value is
persisted or rendered, and a normal return alone never means accepted.
Multiple nonterminal ``UNKNOWN`` observations are legitimate
append-only history because a future caller may invoke the bounded
service again; this module defines no schedule, retry policy, backoff,
or automatic loop.

The genuine predecessors are consumed, never reconstructed: the
authority-bearing one-use :class:`ReconcileSidecarSpawnOutcome` request
is minted only by the module-private mint over one exact
:class:`SidecarSpawnProviderAttemptRecord` and one exact
:class:`SidecarSpawnProviderOutcomeRecord` pair whose complete bindings
reconstruct against each other, and the service independently
strict-reads both from the injected persistence port and requires exact
equality. The service consumes the request's one query authorization at
entry, so the same minted object can never perform a second bounded
invocation. The caller cannot supply or override a provider id, lookup
key, request, occurrence, unit, handle, outcome, or evidence binding:
the canonical reconciliation request is derived entirely from the
durable pair and the frozen injected reconciliation binding, and the
sole lookup value is the already-frozen c4b2 provider idempotency key
under the fixed ``provider_idempotency_key_v1`` lookup contract. The
injected history is never trusted by shape alone: before any query, the
whole returned value must be the exact strictly-ordered bounded tuple
of constructor-valid observations whose every embedded request is
exactly the derived canonical request binding the durable pair, with
unique ids and at most one terminal observation — malformed,
mismatched, or conflicting history fails closed on zero queries.

The result carries no effect-proof capability: it cannot be consumed by
sequence-4 or any other phase transition, and the immediate c4b3b
proof slice must independently strict-read and revalidate the original
c4b2 pair and the optional terminal c4b3a evidence instead of trusting
it. No fixed failure or ``repr`` includes claim tokens, canonical
payload JSON, provider request content, routes, task/packet/output
content, external handles, ids, fingerprints, idempotency keys, source
exception text, SQL text, paths, URLs, environment, credentials,
prompts, sessions, or hostile values; exception chaining is suppressed
at the fixed secret-safe boundaries. This module imports only the
standard library, the public c4b1/c4b2 pure value contracts, the c4b3a
persistence value/codec contract with its module-private command mint,
and the isolated V3 persistence error taxonomy; it grants no production
authority.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.persistence.errors import (
    SidecarSpawnProviderReconciliationConflict,
    SidecarSpawnProviderReconciliationCorruption,
    SidecarSpawnProviderReconciliationRejection,
    SidecarStoreError,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderOutcomeRecord,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    SidecarSpawnProviderReconciliationBinding,
    SidecarSpawnProviderReconciliationObservation,
    SidecarSpawnProviderReconciliationObservationRecord,
    SidecarSpawnProviderReconciliationRequest,
    SidecarSpawnProviderReconciliationUnknownReason,
    _mint_spawn_provider_reconciliation_command,
    build_sidecar_spawn_provider_reconciliation_observation,
    build_sidecar_spawn_provider_reconciliation_request,
    sidecar_spawn_provider_outcome_record_binds_attempt,
    sidecar_spawn_provider_reconciliation_request_binds_pair,
)

_UNPROVEN_PAIR_TEXT = (
    "the supplied provider attempt or outcome record does not equal the "
    "one durable c4b2 record of its exact pair; no reconciliation "
    "request is derived and no provider query is attempted"
)

_UNPROVEN_BINDING_TEXT = (
    "the injected reconciliation port's binding does not wrap the exact "
    "c4b2 provider binding of the durable authorization; drift is never "
    "adopted and no provider query is attempted"
)

_UNPROVEN_HISTORY_TEXT = (
    "the read reconciliation observation history does not carry the "
    "exact canonical reconciliation request of this scene; nothing is "
    "returned and no provider query is attempted"
)

_HISTORY_MALFORMED_TEXT = (
    "the read reconciliation observation history is not the exact "
    "strictly-ordered bounded tuple of constructor-valid observations "
    "binding this exact durable pair; no provider query is attempted"
)

_HISTORY_TERMINAL_CONFLICT_TEXT = (
    "the read reconciliation observation history carries more than one "
    "terminal observation; conflicting terminal truth is never adopted, "
    "weakened, or re-decided"
)

_UNPROVEN_APPEND_RETURN_TEXT = (
    "the append_spawn_provider_reconciliation return does not "
    "reconstruct the appended observation semantics; no observation is "
    "returned"
)

_NOT_GENUINE_BINDING_TEXT = (
    "the injected reconciliation port must carry one exact genuine "
    "immutable SidecarSpawnProviderReconciliationBinding"
)

_NOT_GENUINE_REQUEST_TEXT = (
    "reconcile_one requires an exact minted ReconcileSidecarSpawnOutcome "
    "carrying one genuine durable c4b2 provider attempt/outcome pair"
)

_REQUEST_REUSED_TEXT = (
    "the one query authorization of this sidecar spawn-provider "
    "reconciliation request was already consumed; one minted request "
    "grants exactly one bounded invocation, and a fresh invocation must "
    "mint a fresh request over the same durable pair"
)


class SidecarSpawnProviderReconciliationDecision(StrEnum):
    """The closed provider decision vocabulary of one typed evidence."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class SidecarSpawnProviderReconciliationTimeout(Exception):
    """One typed reconciliation provider timeout signal.

    A hermetic reconciliation port raises exactly this class — never a
    bare ``TimeoutError`` or arbitrary text — to report an ambiguous
    transport timeout; the service maps it to the synthesized
    ``UNKNOWN/provider_timeout`` containment observation and persists no
    exception text.
    """

    TIMEOUT_TEXT = "the reconciliation call timed out; the disposition is unknown"

    def __init__(self) -> None:
        super().__init__(self.TIMEOUT_TEXT)


class SidecarSpawnProviderReconciliationCancelled(Exception):
    """One typed reconciliation provider cancellation signal.

    A hermetic reconciliation port raises exactly this class to report
    an ambiguous cancellation; the service maps it to the synthesized
    ``UNKNOWN/provider_cancelled`` containment observation and persists
    no exception text.
    """

    CANCELLED_TEXT = (
        "the reconciliation call was cancelled; the disposition is unknown"
    )

    def __init__(self) -> None:
        super().__init__(self.CANCELLED_TEXT)


class SidecarSpawnProviderReconciliationCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved observation-commit failure.

    Raised only after a :class:`SidecarStoreError` when the one strict
    observation read does not prove the exact appended observation row:
    the durable observation is never guessed as absent, unknown, or
    terminal, no write or provider retry happens, and durable state must
    be resolved by exact replay or read. The fixed text names only the
    failure category, and raise sites suppress exception chaining.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the spawn-provider reconciliation observation commit outcome is "
        "unknown and the exact observation row is not proven; no write or "
        "provider retry happens; durable state must be resolved by exact "
        "replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderReconciliationEvidence:
    """One immutable typed reconciliation provider evidence value;
    fail-closed.

    The complete exact canonical-request echo, one actual decision
    member, the exact UTC observation time, and the optional bounded
    external handle under the closed matrix: ``ACCEPTED`` requires one
    non-empty bounded handle, ``REJECTED`` and ``UNKNOWN`` carry none.
    The constructor re-runs the echoed request's complete frozen
    invariants and the evidence-time floor — the observation never
    precedes the original c4b2 outcome observation time it reconciles —
    so a drifted or forged echo, a non-member decision, a non-UTC time,
    a time drift, or a handle on a non-accepted state rejects before
    the value exists. The provider contract intentionally has no
    arbitrary message, exception, payload, transcript, path, URL,
    credential, or metadata bag, and an accepted disposition is never
    inferred from a normal Python return: only this exact class,
    revalidated by the service together with the complete echo
    equality, can produce a terminal observation.
    """

    request: SidecarSpawnProviderReconciliationRequest
    decision: SidecarSpawnProviderReconciliationDecision
    observed_at: datetime
    external_handle: str | None = None

    def __post_init__(self) -> None:
        if type(self.request) is not (
            SidecarSpawnProviderReconciliationRequest
        ):
            _reject(
                "request must be a "
                "SidecarSpawnProviderReconciliationRequest"
            )
        SidecarSpawnProviderReconciliationRequest.__post_init__(self.request)
        if type(self.decision) is not (
            SidecarSpawnProviderReconciliationDecision
        ):
            _reject(
                "decision must be a "
                "SidecarSpawnProviderReconciliationDecision member"
            )
        _require_utc("observed_at", self.observed_at)
        if self.observed_at < self.request.original_observed_at:
            _reject(
                "observed_at must not precede the original outcome "
                "observation time the request reconciles; the provider "
                "cannot observe before the outcome it addresses"
            )
        if self.decision is (
            SidecarSpawnProviderReconciliationDecision.ACCEPTED
        ):
            handle = self.external_handle
            if (
                type(handle) is not str
                or not handle
                or handle != handle.strip()
                or any(
                    not character.isprintable() or character in "\r\n\t"
                    for character in handle
                )
                or len(handle) > 256
            ):
                _reject(
                    "accepted evidence must carry one bounded canonical "
                    "external handle"
                )
        elif self.external_handle is not None:
            _reject(
                "only accepted evidence carries an external handle"
            )


class SidecarSpawnProviderReconciliationPort(Protocol):
    """The narrow provider-neutral read-only reconciliation surface.

    Exposes exactly the immutable
    :class:`SidecarSpawnProviderReconciliationBinding` property and one
    ``reconcile(request)`` returning typed evidence or ``None`` for the
    provider's typed absence answer. The binding declares the sole
    supported deterministic lookup contract — the frozen c4b2 provider
    idempotency key — without naming any concrete runtime; selecting
    and injecting the port is composition authority for a future slice.
    There is no ``spawn`` method, no second lookup, no status, cancel,
    replace, close, health check, retry, backoff, loop, or mutation
    method here, and one service invocation calls ``reconcile`` zero or
    one times.
    """

    @property
    def binding(self) -> SidecarSpawnProviderReconciliationBinding:
        """The immutable reconciliation binding of this port."""
        ...

    def reconcile(
        self, request: SidecarSpawnProviderReconciliationRequest
    ) -> SidecarSpawnProviderReconciliationEvidence | None:
        """Perform the one read-only lookup; return typed evidence or
        ``None`` for provider absence."""
        ...


class SidecarSpawnProviderReconciliationPersistencePort(Protocol):
    """The narrow persistence surface one reconciliation may use.

    Exactly the two existing strict c4b2 one-read semantics and the
    three c4b3a repository semantics: the read-transaction
    ``get_spawn_provider_attempt(provider_idempotency_key)``, the
    read-transaction ``get_spawn_provider_outcome(authorization_id)``,
    the bounded read-transaction
    ``list_spawn_provider_reconciliations(authorization_id)``, the
    transactional ``append_spawn_provider_reconciliation(command)``,
    and the read-transaction
    ``get_spawn_provider_reconciliation(observation_id)``. The concrete
    isolated V3 sidecar repository satisfies this Protocol
    structurally; no wrapper store, second ledger, connection, private
    repository interior, or any other read or write is reachable
    through it.
    """

    def get_spawn_provider_attempt(
        self, provider_idempotency_key: str
    ) -> SidecarSpawnProviderAttemptRecord | None:
        """Return the strictly decoded authorization, or ``None``."""
        ...

    def get_spawn_provider_outcome(
        self, authorization_id: str
    ) -> SidecarSpawnProviderOutcomeRecord | None:
        """Return the strictly decoded original outcome, or ``None``."""
        ...

    def list_spawn_provider_reconciliations(
        self, authorization_id: str
    ) -> tuple[SidecarSpawnProviderReconciliationObservationRecord, ...]:
        """Return the complete bounded observation history."""
        ...

    def append_spawn_provider_reconciliation(
        self, command: object
    ) -> SidecarSpawnProviderReconciliationObservationRecord:
        """Append exactly one immutable observation row, with exact
        replay."""
        ...

    def get_spawn_provider_reconciliation(
        self, observation_id: str
    ) -> SidecarSpawnProviderReconciliationObservationRecord | None:
        """Return the strictly decoded observation, or ``None``."""
        ...


class SidecarSpawnProviderReconciliationDisposition(StrEnum):
    """The closed result disposition of one bounded invocation."""

    TERMINAL_ORIGINAL = "terminal_original"
    TERMINAL_RECONCILED = "terminal_reconciled"
    APPENDED = "appended"
    REPLAYED = "replayed"


@dataclass(frozen=True, slots=True, repr=False)
class SidecarSpawnProviderReconciliationResult:
    """One immutable typed reconciliation result; fail-closed.

    Carries only the exact durable c4b2 pair, the closed disposition,
    the original terminal outcome (exactly for ``terminal_original``),
    the appended or replayed or already-terminal observation (for every
    other disposition), and the exact canonical reconciliation request
    of that observation (mandatory for every non-``terminal_original``
    disposition and never a pair-compatible different request). It
    carries **no effect-proof capability**: it cannot be consumed by
    sequence-4 or any other phase transition, and the c4b3b proof slice
    must independently strict-read the durable scene instead of trusting
    it. Construction revalidates the complete result matrix and every
    nested canonical invariant — the pair, the pair binding, the
    observation's own request binding, the exact request identity of the
    observation, and the disposition/terminal/request pairing — so a
    reflectively mutated or forged result fails closed at construction
    or revalidation. The fixed ``repr`` carries no value-bearing text.
    """

    attempt_record: SidecarSpawnProviderAttemptRecord
    outcome_record: SidecarSpawnProviderOutcomeRecord
    disposition: SidecarSpawnProviderReconciliationDisposition
    terminal_outcome: SidecarSpawnProviderOutcomeRecord | None = None
    observation: (
        SidecarSpawnProviderReconciliationObservationRecord | None
    ) = None
    request: SidecarSpawnProviderReconciliationRequest | None = None

    _REPR_TEXT = "<sidecar spawn-provider reconciliation result>"

    def __post_init__(self) -> None:
        if type(self.attempt_record) is not SidecarSpawnProviderAttemptRecord:
            _reject(
                "attempt_record must be a SidecarSpawnProviderAttemptRecord"
            )
        SidecarSpawnProviderAttemptRecord.__post_init__(self.attempt_record)
        if type(self.outcome_record) is not (
            SidecarSpawnProviderOutcomeRecord
        ):
            _reject(
                "outcome_record must be a SidecarSpawnProviderOutcomeRecord"
            )
        SidecarSpawnProviderOutcomeRecord.__post_init__(self.outcome_record)
        if not sidecar_spawn_provider_outcome_record_binds_attempt(
            self.outcome_record, self.attempt_record
        ):
            _reject(
                "the result pair must be the exact genuine c4b2 "
                "attempt/outcome pair whose bindings reconstruct against "
                "each other"
            )
        if type(self.disposition) is not (
            SidecarSpawnProviderReconciliationDisposition
        ):
            _reject(
                "disposition must be a "
                "SidecarSpawnProviderReconciliationDisposition member"
            )
        if (
            self.disposition
            is SidecarSpawnProviderReconciliationDisposition.TERMINAL_ORIGINAL
        ):
            if self.terminal_outcome is None or (
                self.terminal_outcome != self.outcome_record
            ):
                _reject(
                    "a terminal_original result carries exactly the "
                    "original terminal outcome record"
                )
            if (
                self.outcome_record.outcome.state
                == SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
            ):
                _reject(
                    "a terminal_original result requires an already "
                    "terminal original outcome"
                )
            if self.observation is not None or self.request is not None:
                _reject(
                    "a terminal_original result carries no observation "
                    "and no canonical reconciliation request"
                )
            return
        if self.terminal_outcome is not None:
            _reject(
                "only a terminal_original result carries the original "
                "terminal outcome record"
            )
        if type(self.observation) is not (
            SidecarSpawnProviderReconciliationObservationRecord
        ):
            _reject(
                "the result must carry the appended, replayed, or "
                "already-terminal observation record"
            )
        SidecarSpawnProviderReconciliationObservationRecord.__post_init__(
            self.observation
        )
        if not sidecar_spawn_provider_reconciliation_request_binds_pair(
            self.observation.observation.request,
            self.attempt_record,
            self.outcome_record,
        ):
            _reject(
                "the carried observation must bind the exact result pair"
            )
        if type(self.request) is not (
            SidecarSpawnProviderReconciliationRequest
        ):
            _reject(
                "an appended, replayed, or terminal-reconciled result "
                "must carry the exact canonical reconciliation request"
            )
        SidecarSpawnProviderReconciliationRequest.__post_init__(self.request)
        if not sidecar_spawn_provider_reconciliation_request_binds_pair(
            self.request, self.attempt_record, self.outcome_record
        ):
            _reject(
                "the canonical reconciliation request must bind the "
                "exact result pair"
            )
        if self.request != self.observation.observation.request:
            _reject(
                "the canonical reconciliation request must be the exact "
                "request of the carried observation; a pair-compatible "
                "different request never substitutes"
            )
        if (
            self.disposition
            is SidecarSpawnProviderReconciliationDisposition.TERMINAL_RECONCILED
            and self.observation.observation.state
            == SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        ):
            _reject(
                "a terminal_reconciled result carries a terminal "
                "observation, never an unresolved unknown one"
            )

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the authority-bearing one-object application request ---------------------------


class _RequestMintToken:
    """Module-private construction token for the application request."""

    __slots__ = ()


_REQUEST_MINT_TOKEN = _RequestMintToken()

_REQUEST_SEAL_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation.request.v1"
)

_REQUEST_REPR_TEXT = "<sidecar spawn-provider reconciliation request>"

_REQUEST_DIRECT_TEXT = (
    "the sidecar spawn-provider reconciliation request is minted only by "
    "the module-private mint of the application contract over one "
    "genuine durable c4b2 attempt/outcome pair"
)

_REQUEST_CAPABILITY_BIND_TEXT = (
    "the request capability is bound to exactly one minted request; a "
    "copied or reused capability cannot authorize a provider query"
)

_REQUEST_COPY_FORBIDDEN_TEXT = (
    "a sidecar spawn-provider reconciliation request is one single "
    "minted object; no shallow copy or deep copy can produce a second "
    "one"
)

_REQUEST_NOT_SERIALIZABLE_TEXT = (
    "the sidecar spawn-provider reconciliation request is not "
    "serializable; a minted request cannot be reconstructed as a second "
    "object"
)


class _RequestCapability:
    """Module-private one-object one-use capability of one minted
    request.

    Created only by the mint's token, and bound — exactly once, at the
    genuine construction — to the one original request object it
    authorizes: the first ``_bind_request`` claim wins, rebinding to
    any other object rejects with the one fixed secret-safe bind text,
    and validation later proves object identity through
    ``is_bound_to``. The single ``_consume`` proves that same identity
    and flips its one-use marker — every second consume rejects with
    the one fixed secret-safe reuse text — so the one minted request
    object grants exactly one bounded invocation no matter how many
    times it is handed back to the service; a fresh invocation must
    mint a fresh request over the same durable pair. Because the
    binding is identity, not any copied value, an exact-class clone
    that copies every slot — this capability included — still fails
    validation. Immutable under ordinary supported Python operations,
    non-serializable, never rendered; like every authority boundary
    here not a sandbox against reflection.
    """

    __slots__ = ("_request", "_consumed")

    def __init__(self, token: _RequestMintToken) -> None:
        if token is not _REQUEST_MINT_TOKEN:
            _reject(_REQUEST_DIRECT_TEXT)
        object.__setattr__(self, "_request", None)
        object.__setattr__(self, "_consumed", False)

    def _bind_request(self, request: object) -> None:
        """Claim this capability for exactly one genuine request."""

        bound = self._request
        if bound is None:
            object.__setattr__(self, "_request", request)
        elif bound is not request:
            _reject(_REQUEST_CAPABILITY_BIND_TEXT)

    def _consume(self, request: object) -> None:
        """Consume the one query authorization of exactly this object.

        Requires the exact bound request object — never an equal value
        — and rejects every reuse with the one fixed secret-safe reuse
        text.
        """

        if self._consumed:
            _reject(_REQUEST_REUSED_TEXT)
        if self._request is not request:
            _reject(_REQUEST_CAPABILITY_BIND_TEXT)
        object.__setattr__(self, "_consumed", True)

    def is_bound_to(self, request: object) -> bool:
        """Whether this capability authorizes exactly this object."""

        return self._request is request

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_REQUEST_CAPABILITY_BIND_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_REQUEST_CAPABILITY_BIND_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_REQUEST_NOT_SERIALIZABLE_TEXT)


class ReconcileSidecarSpawnOutcome:
    """The one authority-bearing one-unit reconciliation request;
    fail-closed.

    Minted only by :func:`_mint_reconcile_sidecar_spawn_outcome` over
    one exact genuine durable c4b2
    :class:`SidecarSpawnProviderAttemptRecord` and
    :class:`SidecarSpawnProviderOutcomeRecord` pair whose complete
    bindings reconstruct against each other. Construction requires the
    module-private token; the module-private one-object one-use
    capability is created and bound — exactly once — to this original
    request, so an exact-class clone with every slot copied, a reused
    or copied capability, a direct construction, a subclass, a shallow
    or deep copy, a pickle, a mapping/tuple/duck substitution, and a
    reflectively mutated nested record all reject at the service entry
    or the capability revalidation, before any provider query. The
    service consumes the one query authorization at entry — before any
    store read or provider query — so the same minted object can never
    perform a second query; a fresh invocation must mint a fresh
    request over the same durable pair. The carried records remain
    pure copyable durable data; only this exact object carries query
    authority, and exactly once.
    """

    __slots__ = ("_attempt_record", "_outcome_record", "_seal", "_capability")

    def __init__(
        self,
        token: _RequestMintToken,
        *,
        attempt_record: SidecarSpawnProviderAttemptRecord,
        outcome_record: SidecarSpawnProviderOutcomeRecord,
    ) -> None:
        if token is not _REQUEST_MINT_TOKEN:
            _reject(_REQUEST_DIRECT_TEXT)
        object.__setattr__(self, "_attempt_record", attempt_record)
        object.__setattr__(self, "_outcome_record", outcome_record)
        object.__setattr__(
            self, "_seal", _request_seal(attempt_record, outcome_record)
        )
        capability = _RequestCapability(token)
        object.__setattr__(self, "_capability", capability)
        capability._bind_request(self)

    @property
    def attempt_record(self) -> SidecarSpawnProviderAttemptRecord:
        """The one genuine durable c4b2 authorization record."""

        return self._attempt_record

    @property
    def outcome_record(self) -> SidecarSpawnProviderOutcomeRecord:
        """The one genuine durable c4b2 original outcome record."""

        return self._outcome_record

    def is_bound_original(self) -> bool:
        """Whether this exact object is the one the capability binds.

        The seal is recomputed over the object's current complete record
        semantics — both records' content-addressed fingerprints and
        store-observed commit times — so a reflectively swapped or
        drifted record — one made through ``object.__setattr__`` past
        the ordinary mutation boundary — breaks the seal here and the
        service rejects the request before any strict read or provider
        query.
        """

        return (
            type(self._capability) is _RequestCapability
            and self._capability.is_bound_to(self)
            and self._seal
            == _request_seal(
                self._attempt_record, self._outcome_record
            )
        )

    def _consume_query_authorization(self) -> None:
        """Consume the one query authorization; reuse rejects.

        The service's entry consume: proves this exact object is still
        the capability's sealed bound original and then consumes the
        capability's one-use marker, so the same minted request object
        can never perform a second bounded invocation — every reuse
        rejects here, before any store read, history read, or provider
        query, with the fixed secret-safe reuse text.
        """

        if not self.is_bound_original():
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        self._capability._consume(self)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(
            "the sidecar spawn-provider reconciliation request is "
            "immutable"
        )

    def __delattr__(self, name: str) -> NoReturn:
        _reject(
            "the sidecar spawn-provider reconciliation request is "
            "immutable"
        )

    def __copy__(self) -> NoReturn:
        _reject(_REQUEST_COPY_FORBIDDEN_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_REQUEST_COPY_FORBIDDEN_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_REQUEST_NOT_SERIALIZABLE_TEXT)

    def __repr__(self) -> str:
        return _REQUEST_REPR_TEXT


def _mint_reconcile_sidecar_spawn_outcome(
    *,
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
) -> ReconcileSidecarSpawnOutcome:
    """Mint the one reconciliation request over one genuine pair.

    The only construction path: both records must be the exact pure
    value classes re-proven through their complete frozen invariants,
    and the outcome must bind the exact authorization record. The
    service still independently strict-reads both from the injected
    persistence port and requires exact equality; the mint grants no
    durable truth of its own.
    """

    if type(attempt_record) is not SidecarSpawnProviderAttemptRecord:
        _reject(_REQUEST_DIRECT_TEXT)
    if type(outcome_record) is not SidecarSpawnProviderOutcomeRecord:
        _reject(_REQUEST_DIRECT_TEXT)
    try:
        SidecarSpawnProviderAttemptRecord.__post_init__(attempt_record)
        SidecarSpawnProviderOutcomeRecord.__post_init__(outcome_record)
        if not sidecar_spawn_provider_outcome_record_binds_attempt(
            outcome_record, attempt_record
        ):
            raise ValueError("the pair does not reconstruct against itself")
    except Exception:
        _reject(_REQUEST_DIRECT_TEXT)
    return ReconcileSidecarSpawnOutcome(
        _REQUEST_MINT_TOKEN,
        attempt_record=attempt_record,
        outcome_record=outcome_record,
    )


def _request_seal(
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
) -> str:
    """The domain-separated tamper-evidence seal of one minted request.

    Covers both carried records' complete frozen semantics: the
    content-addressed authorization, provider-request, and outcome
    fingerprints plus both store-observed commit times, so swapping or
    drifting either record through any path breaks the seal the mint
    froze.
    """

    payload = {
        "$schema": _REQUEST_SEAL_SCHEMA,
        "authorization_fingerprint": (
            attempt_record.authorization.authorization_fingerprint
        ),
        "provider_request_fingerprint": (
            attempt_record.authorization.provider_request
            .provider_request_fingerprint
        ),
        "attempt_recorded_at": (
            attempt_record.recorded_at.isoformat()
        ),
        "outcome_fingerprint": (
            outcome_record.outcome.outcome_fingerprint
        ),
        "outcome_recorded_at": outcome_record.recorded_at.isoformat(),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


# -- the one-use module-private query capability ------------------------------------


class _QueryMintToken:
    """Module-private construction token for the one-use query."""

    __slots__ = ()


_QUERY_MINT_TOKEN = _QueryMintToken()

_QUERY_BIND_TEXT = (
    "the reconciliation query capability is bound to exactly one "
    "canonical request; a copied, reused, or rebound capability cannot "
    "query"
)

_QUERY_REUSED_TEXT = (
    "the one reconciliation query capability was already consumed; one "
    "bounded invocation grants exactly one provider query"
)

_QUERY_NOT_SERIALIZABLE_TEXT = (
    "the reconciliation query capability is not serializable"
)


class _SidecarSpawnProviderReconciliationQuery:
    """Module-private one-use query capability (V3-04V3c4b3a).

    Minted once per service invocation over the exact derived canonical
    request object and consumed exactly once immediately before the one
    ``port.reconcile`` call: the single consume proves request object
    identity before flipping its one-use marker, so a second consume of
    any capability rejects with the one fixed secret-safe reuse text.
    Because the binding is object identity, not any copied value, a
    reconstructed equal request can never spend another invocation's
    query. Immutable under ordinary supported Python operations,
    non-serializable, never rendered; like every authority boundary
    here not a sandbox against reflection.
    """

    __slots__ = ("_request", "_consumed")

    def __init__(self, token: _QueryMintToken) -> None:
        if token is not _QUERY_MINT_TOKEN:
            _reject(_QUERY_BIND_TEXT)
        object.__setattr__(self, "_request", None)
        object.__setattr__(self, "_consumed", False)

    def _bind_request(
        self, request: SidecarSpawnProviderReconciliationRequest
    ) -> None:
        bound = self._request
        if bound is None:
            object.__setattr__(self, "_request", request)
        elif bound is not request:
            _reject(_QUERY_BIND_TEXT)

    def _consume(
        self, request: SidecarSpawnProviderReconciliationRequest
    ) -> None:
        """Consume the one query exactly once for the bound request."""

        if self._consumed:
            _reject(_QUERY_REUSED_TEXT)
        if (
            self._request is not request
            or type(request)
            is not SidecarSpawnProviderReconciliationRequest
        ):
            _reject(_QUERY_BIND_TEXT)
        object.__setattr__(self, "_consumed", True)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_QUERY_BIND_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_QUERY_BIND_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_QUERY_NOT_SERIALIZABLE_TEXT)


def _consume_spawn_provider_reconciliation_query(
    capability: _SidecarSpawnProviderReconciliationQuery,
    request: SidecarSpawnProviderReconciliationRequest,
) -> None:
    """Consume the one query capability; the port call follows it."""

    if type(capability) is not _SidecarSpawnProviderReconciliationQuery:
        _reject(_QUERY_BIND_TEXT)
    if type(request) is not SidecarSpawnProviderReconciliationRequest:
        _reject(_QUERY_BIND_TEXT)
    capability._consume(request)


# -- the one bounded application service ---------------------------------------------


def _validated_history(
    history: object,
    *,
    canonical_request: SidecarSpawnProviderReconciliationRequest,
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
) -> tuple[
    SidecarSpawnProviderReconciliationObservationRecord | None,
    set[str],
]:
    """Strictly validate the whole injected history; fail closed.

    The persistence-port return is never trusted by shape alone: it
    must be the exact tuple within the frozen maximum history-row
    bound; every record must be the exact record class and re-prove
    its own complete constructor; every embedded request must bind the
    exact durable c4b2 pair and be exactly the derived canonical
    request — so a genuine-looking record rebuilt around a foreign
    reconciliation binding rejects; the records must appear in the
    canonical strict ``(provider_observed_at, observation_id)`` order
    with no duplicate ids; and at most one terminal observation may
    exist. Malformed, mismatched, or conflicting history raises the
    typed fixed-text corruption or conflict here, before any provider
    query is attempted. Returns the single terminal record (or
    ``None``) and the set of seen observation ids.
    """

    if type(history) is not tuple:
        raise SidecarSpawnProviderReconciliationCorruption(
            _HISTORY_MALFORMED_TEXT
        ) from None
    if len(history) > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY:
        raise SidecarSpawnProviderReconciliationCorruption(
            _HISTORY_MALFORMED_TEXT
        ) from None
    terminal = None
    seen_observation_ids: set[str] = set()
    previous_key: tuple | None = None
    for record in history:
        if type(record) is not (
            SidecarSpawnProviderReconciliationObservationRecord
        ):
            raise SidecarSpawnProviderReconciliationCorruption(
                _HISTORY_MALFORMED_TEXT
            ) from None
        try:
            SidecarSpawnProviderReconciliationObservationRecord.__post_init__(
                record
            )
        except Exception:
            raise SidecarSpawnProviderReconciliationCorruption(
                _HISTORY_MALFORMED_TEXT
            ) from None
        if record.observation.request != canonical_request:
            raise SidecarSpawnProviderReconciliationConflict(
                _UNPROVEN_HISTORY_TEXT
            ) from None
        if not sidecar_spawn_provider_reconciliation_request_binds_pair(
            record.observation.request, attempt_record, outcome_record
        ):
            raise SidecarSpawnProviderReconciliationCorruption(
                _HISTORY_MALFORMED_TEXT
            ) from None
        observation_id = record.observation.observation_id
        if observation_id in seen_observation_ids:
            raise SidecarSpawnProviderReconciliationCorruption(
                _HISTORY_MALFORMED_TEXT
            ) from None
        seen_observation_ids.add(observation_id)
        key = (record.observation.provider_observed_at, observation_id)
        if previous_key is not None and key <= previous_key:
            raise SidecarSpawnProviderReconciliationCorruption(
                _HISTORY_MALFORMED_TEXT
            ) from None
        previous_key = key
        if (
            record.observation.state
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        ):
            if terminal is not None:
                raise SidecarSpawnProviderReconciliationConflict(
                    _HISTORY_TERMINAL_CONFLICT_TEXT
                ) from None
            terminal = record
    return terminal, seen_observation_ids


class SidecarSpawnProviderReconciliationService:
    """The one application provider-neutral one-unit reconciliation
    service.

    Constructed over one injected
    :class:`SidecarSpawnProviderReconciliationPersistencePort` and one
    injected :class:`SidecarSpawnProviderReconciliationPort`. One
    ``reconcile_one`` invocation performs the exact bounded flow: the
    one-use entry consume of the request's query authorization,
    request and pair revalidation, the one strict c4b2 attempt
    equality read, the one strict c4b2 outcome equality read, the
    injected binding validation without external IO, the
    ``terminal_original`` return for an already-terminal original with
    zero queries and zero writes, the canonical request derivation and
    independent revalidation, the one strict bounded history read
    validated as a whole — exact tuple within the frozen bound, every
    record exact-class and constructor-valid, every embedded request
    exactly the derived canonical request binding the durable pair,
    canonical strict ordering, no duplicate ids, and at most one
    terminal observation, with every malformed, mismatched, or
    conflicting history failing closed on zero queries — the
    ``terminal_reconciled`` return for an existing exact terminal
    observation, exactly one ``port.reconcile`` call only through the
    private one-use query capability, the fixed fail-closed evidence
    normalization, at most one observation append, and at most one
    observation resolution read. There is no loop, recursion, sleep,
    backoff, retry, second query, second append, spawn call, or
    external mutation.
    """

    def __init__(
        self,
        persistence_port: SidecarSpawnProviderReconciliationPersistencePort,
        reconciliation_port: SidecarSpawnProviderReconciliationPort,
    ) -> None:
        for name in (
            "get_spawn_provider_attempt",
            "get_spawn_provider_outcome",
            "list_spawn_provider_reconciliations",
            "append_spawn_provider_reconciliation",
            "get_spawn_provider_reconciliation",
        ):
            if not callable(getattr(persistence_port, name, None)):
                raise TypeError(
                    "SidecarSpawnProviderReconciliationService requires a "
                    "persistence port exposing the two c4b2 one-read "
                    "semantics and the three c4b3a reconciliation "
                    "semantics"
                ) from None
        if not callable(getattr(reconciliation_port, "reconcile", None)):
            raise TypeError(
                "SidecarSpawnProviderReconciliationService requires a "
                "reconciliation port exposing reconcile"
            ) from None
        # The binding is read exactly once, here: the property itself
        # may be computed, so one normalized read freezes the validated
        # immutable value this service uses for every request. No later
        # re-read exists, so an alternating property can never validate
        # one binding and query under another, and a throwing property
        # surfaces only the fixed secret-safe rejection.
        self._binding = _read_genuine_reconciliation_binding(
            reconciliation_port
        )
        self._port = persistence_port
        self._reconciliation_port = reconciliation_port

    def reconcile_one(
        self, request: ReconcileSidecarSpawnOutcome
    ) -> SidecarSpawnProviderReconciliationResult:
        """Reconcile at most one provider query for one unknown
        outcome."""
        if type(request) is not ReconcileSidecarSpawnOutcome:
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        # The one query authorization is consumed at entry — before any
        # store read, history read, or provider query — so the same
        # minted request object can never perform a second bounded
        # invocation; a fresh invocation must mint a fresh request over
        # the same durable pair.
        request._consume_query_authorization()
        attempt_record = request.attempt_record
        outcome_record = request.outcome_record
        SidecarSpawnProviderAttemptRecord.__post_init__(attempt_record)
        SidecarSpawnProviderOutcomeRecord.__post_init__(outcome_record)
        # Steps 2-3: the two strict c4b2 equality reads. Absence, a
        # wrong type, a different valid record, or corruption fails
        # closed; the store's own typed failures propagate unchanged.
        durable_attempt = self._port.get_spawn_provider_attempt(
            outcome_record.outcome.provider_idempotency_key
        )
        if (
            type(durable_attempt) is not SidecarSpawnProviderAttemptRecord
            or durable_attempt != attempt_record
        ):
            raise SidecarSpawnProviderReconciliationRejection(
                _UNPROVEN_PAIR_TEXT
            ) from None
        durable_outcome = self._port.get_spawn_provider_outcome(
            attempt_record.authorization.authorization_id
        )
        if (
            type(durable_outcome) is not SidecarSpawnProviderOutcomeRecord
            or durable_outcome != outcome_record
            or not sidecar_spawn_provider_outcome_record_binds_attempt(
                durable_outcome, durable_attempt
            )
        ):
            raise SidecarSpawnProviderReconciliationRejection(
                _UNPROVEN_PAIR_TEXT
            ) from None
        # The injected reconciliation binding must wrap the exact c4b2
        # provider binding of the durable authorization: drift rejects
        # before any terminal authority, history read, or query.
        if (
            self._binding.spawn_provider_binding
            != attempt_record.authorization.provider_request.binding
        ):
            raise SidecarSpawnProviderReconciliationRejection(
                _UNPROVEN_BINDING_TEXT
            ) from None
        # Step 4: an accepted or rejected original is already terminal
        # provider evidence — zero queries, zero writes.
        if (
            outcome_record.outcome.state
            != SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        ):
            return self._result(
                attempt_record=attempt_record,
                outcome_record=outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition
                    .TERMINAL_ORIGINAL
                ),
                terminal_outcome=outcome_record,
                observation=None,
                request=None,
            )
        # Step 7 first: derive and independently revalidate the canonical
        # request from the durable pair and the frozen binding before any
        # history is adopted, because the history is validated against
        # this exact canonical value.
        canonical_request = (
            build_sidecar_spawn_provider_reconciliation_request(
                binding=self._binding,
                attempt_record=durable_attempt,
                outcome_record=durable_outcome,
            )
        )
        # Step 5-6: the one strict bounded history read, validated as a
        # whole before anything is adopted: the exact tuple within the
        # frozen bound, every record exact-class and constructor-valid,
        # every embedded request exactly the derived canonical request
        # binding the durable pair, canonical strict ordering, no
        # duplicate ids, and at most one terminal observation. Malformed,
        # mismatched, or conflicting history fails closed with zero
        # queries. An existing terminal observation is terminal
        # reconciliation truth — zero queries, zero writes.
        terminal, seen_observation_ids = _validated_history(
            self._port.list_spawn_provider_reconciliations(
                attempt_record.authorization.authorization_id
            ),
            canonical_request=canonical_request,
            attempt_record=durable_attempt,
            outcome_record=durable_outcome,
        )
        if terminal is not None:
            return self._result(
                attempt_record=attempt_record,
                outcome_record=outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition
                    .TERMINAL_RECONCILED
                ),
                terminal_outcome=None,
                observation=terminal,
                request=canonical_request,
            )
        # Steps 8-9: exactly one provider query through the private
        # one-use capability, then fixed fail-closed normalization.
        observation = self._query_provider(canonical_request)
        # Step 10: at most one append of the immutable observation.
        record = self._append_observation(observation)
        disposition = (
            SidecarSpawnProviderReconciliationDisposition.REPLAYED
            if record.observation.observation_id in seen_observation_ids
            else SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        return self._result(
            attempt_record=attempt_record,
            outcome_record=outcome_record,
            disposition=disposition,
            terminal_outcome=None,
            observation=record,
            request=canonical_request,
        )

    def _query_provider(
        self,
        request: SidecarSpawnProviderReconciliationRequest,
    ) -> SidecarSpawnProviderReconciliationObservation:
        """Call the reconciliation port exactly once and normalize.

        Only exact valid typed evidence of the exact request echo may
        become terminal; ``None`` (the provider's typed absence), a
        provider exception, typed timeout, typed cancellation, wrong
        return type, or malformed/mismatched evidence becomes the
        corresponding synthesized ``UNKNOWN`` containment observation.
        Every synthesized observation time is sampled *after* the
        ambiguous provider event — after the raise, the absence, or the
        validation failure — so the recorded time never precedes the
        event it observes. No source exception text or rejected value
        is persisted or rendered.
        """

        capability = _SidecarSpawnProviderReconciliationQuery(
            _QUERY_MINT_TOKEN
        )
        capability._bind_request(request)
        _consume_spawn_provider_reconciliation_query(capability, request)
        try:
            evidence = self._reconciliation_port.reconcile(request)
        except SidecarSpawnProviderReconciliationTimeout:
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
                ),
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_TIMEOUT
                ),
                provider_observed_at=_now_utc(),
            )
        except SidecarSpawnProviderReconciliationCancelled:
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
                ),
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_CANCELLED
                ),
                provider_observed_at=_now_utc(),
            )
        except Exception:
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
                ),
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_EXCEPTION
                ),
                provider_observed_at=_now_utc(),
            )
        if evidence is None:
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
                ),
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_ABSENT
                ),
                provider_observed_at=_now_utc(),
            )
        try:
            if type(evidence) is not (
                SidecarSpawnProviderReconciliationEvidence
            ):
                raise ValueError("wrong provider return type")
            SidecarSpawnProviderReconciliationEvidence.__post_init__(evidence)
            if evidence.request != request:
                raise ValueError("the request echo drifted")
        except Exception:
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
                ),
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_MALFORMED
                ),
                provider_observed_at=_now_utc(),
            )
        if (
            evidence.decision
            is SidecarSpawnProviderReconciliationDecision.ACCEPTED
        ):
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
                ),
                provider_observed_at=evidence.observed_at,
                external_handle=evidence.external_handle,
            )
        if (
            evidence.decision
            is SidecarSpawnProviderReconciliationDecision.REJECTED
        ):
            return build_sidecar_spawn_provider_reconciliation_observation(
                request=request,
                state=(
                    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE
                ),
                provider_observed_at=evidence.observed_at,
            )
        return build_sidecar_spawn_provider_reconciliation_observation(
            request=request,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
            unknown_reason=(
                SidecarSpawnProviderReconciliationUnknownReason
                .PROVIDER_UNKNOWN
            ),
            provider_observed_at=evidence.observed_at,
        )

    def _append_observation(
        self,
        observation: SidecarSpawnProviderReconciliationObservation,
    ) -> SidecarSpawnProviderReconciliationObservationRecord:
        """Append the immutable observation at most once; resolve an
        uncertain commit with at most one strict read."""

        command = _mint_spawn_provider_reconciliation_command(
            observation=observation
        )
        try:
            record = self._port.append_spawn_provider_reconciliation(
                command
            )
        except SidecarStoreError:
            read = self._port.get_spawn_provider_reconciliation(
                observation.observation_id
            )
            if (
                type(read)
                is SidecarSpawnProviderReconciliationObservationRecord
                and _observation_record_reconstructs(read)
                and read.observation == observation
            ):
                return read
            raise SidecarSpawnProviderReconciliationCommitUnknown() from None
        if (
            type(record)
            is not SidecarSpawnProviderReconciliationObservationRecord
            or not _observation_record_reconstructs(record)
            or record.observation != observation
        ):
            raise SidecarSpawnProviderReconciliationConflict(
                _UNPROVEN_APPEND_RETURN_TEXT
            ) from None
        return record

    def _result(
        self,
        *,
        attempt_record: SidecarSpawnProviderAttemptRecord,
        outcome_record: SidecarSpawnProviderOutcomeRecord,
        disposition: SidecarSpawnProviderReconciliationDisposition,
        terminal_outcome,
        observation,
        request,
    ) -> SidecarSpawnProviderReconciliationResult:
        """Assemble and revalidate the one immutable result value."""

        result = SidecarSpawnProviderReconciliationResult(
            attempt_record=attempt_record,
            outcome_record=outcome_record,
            disposition=disposition,
            terminal_outcome=terminal_outcome,
            observation=observation,
            request=request,
        )
        SidecarSpawnProviderReconciliationResult.__post_init__(result)
        return result


def _now_utc() -> datetime:
    """The one local UTC observation clock of synthesized containment."""

    return datetime.now(UTC)


def _read_genuine_reconciliation_binding(
    provider: object,
) -> SidecarSpawnProviderReconciliationBinding:
    """Read and validate the port's binding exactly once, fail-closed.

    The single property read of the service's lifetime: any property
    failure — a raise, a wrong type, a forged value — surfaces only the
    fixed secret-safe rejection with suppressed chaining, and the
    validated immutable value this returns is the one binding every
    canonical request of this service is built from. There is no later
    re-read, so a computed or alternating property can never split
    validation from authorization.
    """

    try:
        binding = provider.binding
    except Exception:
        raise TypeError(_NOT_GENUINE_BINDING_TEXT) from None
    if type(binding) is not SidecarSpawnProviderReconciliationBinding:
        raise TypeError(_NOT_GENUINE_BINDING_TEXT) from None
    try:
        SidecarSpawnProviderReconciliationBinding.__post_init__(binding)
    except Exception:
        raise TypeError(_NOT_GENUINE_BINDING_TEXT) from None
    return binding


def _observation_record_reconstructs(record: object) -> bool:
    """Whether one observation record re-proves its own constructor."""

    if type(record) is not (
        SidecarSpawnProviderReconciliationObservationRecord
    ):
        return False
    try:
        SidecarSpawnProviderReconciliationObservationRecord.__post_init__(
            record
        )
    except Exception:
        return False
    return True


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
