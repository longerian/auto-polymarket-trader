"""V3-04V3c4b1 application one-step durable spawn-attempt request.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-06-v3-04v3c4b1-durable-spawn-attempt-request-foundation-plan.md``
is authoritative; this docstring maps it to code): one bounded
service that durably records — at most once — the one immutable
``REQUESTED`` request fact for exactly one unit of the chain-ending
sequence-3 SPAWN ``INTENT`` committed by V3-04V3c4a, and resolves an
uncertain store commit outcome with at most one strict read.
``REQUESTED`` means exactly that the deterministic kernel durably
selected and fenced one exact spawn unit as the one request a later
executor may consume; it does not mean that a provider call began,
returned, accepted, rejected, created a child, or is safe to retry.
This module performs no external spawn, constructs no Agent task,
calls no Agent, backend, Gateway, OpenClaw, provider, transport,
process, network, or session, creates no child ``DomainJob``, task,
or output row, appends no sequence-4 ``SPAWN COMPLETED`` row, loops
across no batch of units, reconciles no #260 global completeness,
implements no #229 fairness/capacity/retry policy, finalizes no
parent, authorizes no delivery, and claims no semantic GREEN. V2
remains production authority until V3-10.

The genuine predecessor is consumed, never reconstructed: request
construction and service entry both revalidate the exact original
committed V3-04V3c4a ``SidecarSpawnIntentResult`` through that
class's own existing constructor and one-object capability
invariants — the exact result class, the committed disposition, the
complete committed-record matrix including the canonical descriptor
re-derivation and the module-private result capability bound to
exactly that one object — so a subclass, mapping, tuple, duck type,
directly constructed, cloned, replaced, shallow/deep-copied,
serialized, or reflectively mutated value cannot enter the request
boundary. The frozen :class:`RequestSidecarSpawnAttempt` carries only
that exact genuine result, the one-based selected unit ordinal, the
positive expected parent attempt count, the exact UTC requested time,
and the secret claim token (excluded from ``repr``); the result alone
determines the occurrence, parent, sequence-3 intent, descriptor, and
complete unit inventory, and every derived request identity comes
from the persistence contract's single-sourced builder. The selected
unit is independently re-proven through the exact current c4a unit
constructor invariants, and a zero-unit descriptor therefore rejects
every request before any port call.

The service constructs the one persistence command through the
persistence contract's module-private mint — a one-object capability
binding the one original command object and its complete semantic
request — and submits it at most once to the narrow
:class:`SidecarSpawnAttemptPersistencePort` exposing only
``record_spawn_attempt(command)`` and
``get_spawn_attempt(occurrence_id, unit_id)``; the concrete private
repository satisfies the Protocol structurally and revalidates the
command capability before any SQL. A successful return is proven by
exact class and exact semantic equality against the minted request
before it leaves the service. An uncertain store commit outcome —
only a ``SidecarStoreError`` — performs at most one strict
``get_spawn_attempt`` read that succeeds only for the exact original
request; absence, a different valid row, a wrong type, or a partial
row raises the fixed chaining-free
:class:`SidecarSpawnAttemptCommitUnknown`, and a resolution read's
own typed corruption or store failure propagates unchanged. Typed
rejections, conflicts, and corruption from the write propagate
unchanged with no retry, resolution write, sleep, backoff, loop, or
second call. Store commit uncertainty and future provider
uncertainty are separate types and are never collapsed.

No fixed failure or ``repr`` includes claim tokens, raw canonical
payload JSON, task, packet, route, output, or schema content, ids,
refs, fingerprints, or idempotency keys where an error path could
echo hostile persisted data, provider/session/process handles (none
exist here), source exception or SQLite text, paths, credentials,
environment, prompt text, or secret sentinels; exception chaining is
suppressed at the fixed secret-safe boundaries. This module imports
only the standard library, the public c4a result and its pure
descriptor values, public pure ``trader.jobs`` contracts, and the
public c4b1 persistence value contract plus its module-private
command mint; it owns no second persistence truth and grants no
execution or production authority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import NoReturn, Protocol

from trader.application.sidecar_spawn_intent import (
    SidecarSpawnIntentDescriptor,
    SidecarSpawnIntentDisposition,
    SidecarSpawnIntentResult,
    SidecarSpawnUnitDescriptor,
)
from trader.jobs import SidecarPrepareOutputExpectation
from trader.persistence.errors import (
    SidecarSpawnAttemptConflict,
    SidecarStoreError,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SidecarSpawnAttemptRequest,
    SidecarSpawnAttemptRequestRecord,
    _mint_spawn_attempt_command,
    build_sidecar_spawn_attempt_request,
)

_NOT_GENUINE_RESULT_TEXT = (
    "the supplied value is not an exact genuine committed spawn intent "
    "result minted by the issuance service over proven durable facts"
)

_ABSENT_RECORD_TEXT = (
    "the record_spawn_attempt outcome does not reconstruct the minted "
    "spawn-attempt request semantics; no record is returned"
)

_UNIT_OUT_OF_RANGE_TEXT = (
    "unit_ordinal must be one-based and within the spawn descriptor unit "
    "count; a zero-unit descriptor admits no request"
)


class SidecarSpawnAttemptCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved commit-uncertainty failure.

    Distinctly named so it can never collide with any predecessor
    application's same-scene commit-unknown failure or with any future
    provider-uncertainty type. Raised only after a ``SidecarStoreError``
    when the one strict resolution read does not prove the exact
    original request row: the outcome is never guessed as a rejection,
    an absence, or a success, and durable state must be resolved by
    exact replay or read. The fixed text names only the failure
    category, and raise sites suppress exception chaining so no
    value-bearing failure can travel into any traceback or log
    rendering.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the spawn-attempt request commit outcome is unknown and the "
        "exact requested row is not proven; no success or rejection "
        "outcome is returned; durable state must be resolved by exact "
        "replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


@dataclass(frozen=True, slots=True)
class RequestSidecarSpawnAttempt:
    """One immutable one-unit spawn-attempt request; fail-closed.

    The caller supplies only the exact genuine committed V3-04V3c4a
    result, the one-based ordinal of the one unit whose request this
    invocation records, the exact positive parent attempt count the
    request authorizes, the exact UTC requested time, and the secret
    claim token (never rendered). Construction re-runs the
    genuine-result validation over the supplied value — the exact
    result class, the committed disposition, and c4a's own complete
    constructor and one-object capability invariants — plus the
    in-range positive unit ordinal check, so a subclass, mapping,
    tuple, duck type, tampered exact-class copy, exact-class clone,
    copied or reconstructed capability, serialized reconstruction,
    reflectively mutated nested value, or out-of-range ordinal
    rejects with fixed secret-safe text before the request value
    exists. The service independently re-validates the same checks at
    entry as defense in depth. No field can name a request id,
    fingerprint, idempotency key, unit object, route, packet, output
    list, child, provider, run, session, task handle, retry bit,
    repository, clock, backend, path, or IO handle.
    """

    spawn_intent_result: SidecarSpawnIntentResult
    unit_ordinal: int
    expected_attempt_count: int
    requested_at: datetime
    claim_token: str = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.spawn_intent_result) is not SidecarSpawnIntentResult:
            _reject(
                "spawn_intent_result must be a SidecarSpawnIntentResult"
            )
        _validate_genuine_spawn_intent_result(self.spawn_intent_result)
        if (
            type(self.unit_ordinal) is not int
            or self.unit_ordinal < 1
            or self.unit_ordinal
            > len(self.spawn_intent_result.descriptor.spawn_units)
        ):
            _reject(_UNIT_OUT_OF_RANGE_TEXT)
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("requested_at", self.requested_at)
        _require_text("claim_token", self.claim_token)


class SidecarSpawnAttemptPersistencePort(Protocol):
    """The narrow persistence surface one request may use.

    Exactly the two c4b1 repository semantics: one transactional
    ``record_spawn_attempt(command)`` accepting only the persistence
    contract's module-private minted command and returning the exact
    strictly decoded durable record, and one read-transaction
    ``get_spawn_attempt(occurrence_id, unit_id)`` returning the
    strictly decoded record or ``None`` only when no row exists for
    that exact pair. The concrete isolated V3 sidecar repository
    satisfies this Protocol structurally; no wrapper store, second
    ledger, connection, private repository interior, or any other
    read or write is reachable through it.
    """

    def record_spawn_attempt(
        self, command: object
    ) -> SidecarSpawnAttemptRequestRecord:
        """Record exactly one immutable request row under the one
        transaction, with exact replay and typed conflict edges."""
        ...

    def get_spawn_attempt(
        self, occurrence_id: str, unit_id: str
    ) -> SidecarSpawnAttemptRequestRecord | None:
        """Return the strictly decoded request record, or ``None``."""
        ...


class SidecarSpawnAttemptRequestService:
    """The one application one-step spawn-attempt request service.

    Constructed over one injected
    :class:`SidecarSpawnAttemptPersistencePort`. One
    ``request_spawn_attempt`` invocation performs the exact bounded
    flow: strict request and genuine-c4a validation, unit selection
    and independent c4a unit revalidation, complete request semantics
    derivation through the persistence contract's single-sourced
    builder, the one module-private command mint, at most one
    ``record_spawn_attempt`` call, exact-class and exact-semantic
    proof of a returned record, and — only for an uncertain store
    commit outcome — at most one strict ``get_spawn_attempt`` read.
    There is no loop, recursion, sleep, backoff, retry, second record
    call, batch iteration, reclaim, renewal, requeue, parent
    transition, or external call.
    """

    def __init__(self, port: SidecarSpawnAttemptPersistencePort) -> None:
        if not callable(
            getattr(port, "record_spawn_attempt", None)
        ) or not callable(getattr(port, "get_spawn_attempt", None)):
            raise TypeError(
                "SidecarSpawnAttemptRequestService requires a port "
                "exposing record_spawn_attempt and get_spawn_attempt"
            ) from None
        self._port = port

    def request_spawn_attempt(
        self, request: RequestSidecarSpawnAttempt
    ) -> SidecarSpawnAttemptRequestRecord:
        """Durably record at most once the one unit's REQUESTED fact."""
        if type(request) is not RequestSidecarSpawnAttempt:
            raise TypeError(
                "request_spawn_attempt requires a "
                "RequestSidecarSpawnAttempt"
            ) from None
        result = request.spawn_intent_result
        _validate_genuine_spawn_intent_result(result)
        semantics = _derive_request_semantics(request)
        command = _mint_spawn_attempt_command(
            request=semantics,
            claim_token=request.claim_token,
        )
        try:
            record = self._port.record_spawn_attempt(command)
        except SidecarStoreError:
            return self._resolve_unknown_commit(semantics)
        if not _record_proves_request(record, semantics):
            raise SidecarSpawnAttemptConflict(_ABSENT_RECORD_TEXT) from None
        return record

    def _resolve_unknown_commit(
        self, semantics: SidecarSpawnAttemptRequest
    ) -> SidecarSpawnAttemptRequestRecord:
        """One strict read-only resolution of an unknown commit outcome.

        The store outcome is unknown, so no rejection, absence, or
        success is guessed: the read succeeds only when it proves the
        exact originally minted request row. A read that is itself
        unavailable or corrupt propagates that exact category.
        """

        record = self._port.get_spawn_attempt(
            semantics.occurrence_id, semantics.unit_id
        )
        if _record_proves_request(record, semantics):
            return record
        raise SidecarSpawnAttemptCommitUnknown() from None


def _validate_genuine_spawn_intent_result(
    result: SidecarSpawnIntentResult,
) -> None:
    """Module-private genuine-result validation (V3-04V3c4b1).

    The minimum private check this request boundary runs at request
    construction and again at service entry, before any durable read
    or write attempt: it requires the exact
    :class:`SidecarSpawnIntentResult` class — never a subclass, clone,
    replacement, mapping, tuple, or duck type — carrying the exact
    committed disposition, and then re-runs the complete frozen result
    invariants from their single source of truth, the result class's
    own ``__post_init__``, over the supplied value's current fields:
    the genuine c3c completion revalidation, the canonical descriptor
    re-derivation and equality, the committed sequence-3 record
    matrix, and the private one-object capability bound to exactly
    that result object. Every validation failure — including a raw
    error raised by a malformed nested value — is normalized to the
    one fixed secret-safe rejection with suppressed cause and
    context, so no source message, value, ref, hash, token, or
    secret can leak. It mints nothing and adds no c4a behavior.
    """

    if type(result) is not SidecarSpawnIntentResult:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    if result.disposition is not SidecarSpawnIntentDisposition.COMMITTED:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    try:
        # The single source of truth for every committed-result
        # invariant and the private one-object capability binding,
        # re-run over the current field values of the already
        # constructed instance.
        SidecarSpawnIntentResult.__post_init__(result)
    except Exception:
        _reject(_NOT_GENUINE_RESULT_TEXT)


def _derive_request_semantics(
    request: RequestSidecarSpawnAttempt,
) -> SidecarSpawnAttemptRequest:
    """Derive the one complete request semantics from the genuine result.

    The selected unit is taken by its one-based global ordinal from
    the genuine result's exact ordered descriptor — never supplied
    independently — after both the descriptor and the unit are
    independently re-proven through the exact current c4a constructor
    invariants. Every identity is copied unchanged from the proven
    result: the occurrence and immutable parent binding, the exact
    sequence-3 intent record identity, the descriptor identity and
    total unit count, and the complete selected-unit snapshot
    including the exact ordered output expectations. The persistence
    contract's single-sourced builder alone derives the fingerprint,
    attempt id, and idempotency key.
    """

    result = request.spawn_intent_result
    intent_record = result.checkpoint
    assert intent_record is not None  # committed disposition invariant
    descriptor = result.descriptor
    # Independent canonical revalidation of the derived values.
    SidecarSpawnIntentDescriptor.__post_init__(descriptor)
    unit = descriptor.spawn_units[request.unit_ordinal - 1]
    SidecarSpawnUnitDescriptor.__post_init__(unit)
    return build_sidecar_spawn_attempt_request(
        occurrence_id=result.occurrence_id,
        parent_job_identity=descriptor.parent_job_identity,
        parent_job_fingerprint=descriptor.parent_job_fingerprint,
        spawn_intent_checkpoint_id=intent_record.checkpoint_id,
        spawn_intent_fingerprint=intent_record.semantic_fingerprint,
        spawn_intent_operation_key=intent_record.operation_key,
        spawn_intent_idempotency_key=intent_record.idempotency_key,
        descriptor_contract_version=descriptor.descriptor_contract_version,
        descriptor_id=descriptor.descriptor_id,
        descriptor_fingerprint=descriptor.descriptor_fingerprint,
        descriptor_unit_count=len(descriptor.spawn_units),
        unit_ordinal=unit.ordinal,
        work_item_ordinal=unit.work_item_ordinal,
        task_ordinal=unit.task_ordinal,
        unit_id=unit.unit_id,
        unit_fingerprint=unit.unit_fingerprint,
        work_item_id=unit.work_item_id,
        work_item_semantic_sha256=unit.work_item_semantic_sha256,
        task_id=unit.task_id,
        task_spec_sha256=unit.task_spec_sha256,
        route_id=unit.route_id,
        route_fingerprint=unit.route_fingerprint,
        blind_packet_id=unit.blind_packet_id,
        blind_packet_sha256=unit.blind_packet_sha256,
        outputs=tuple(
            SidecarPrepareOutputExpectation(
                output_id=output.output_id,
                output_contract=output.output_contract,
                output_schema_sha256=output.output_schema_sha256,
            )
            for output in unit.outputs
        ),
        authorized_attempt_count=request.expected_attempt_count,
        requested_at=request.requested_at,
    )


def _record_proves_request(
    record: object,
    semantics: SidecarSpawnAttemptRequest,
) -> bool:
    """Prove one returned record reconstructs the minted request.

    Success is never inferred from the record's shape alone: the
    exact record and request classes are required and every semantic
    field must compare equal — dataclass equality over the complete
    request value, covering the id, fingerprint, idempotency key,
    intent, descriptor, unit, state, authorized attempt, and requested
    time. ``recorded_at`` is store-observed and carries no request
    semantics, so it is deliberately outside the proof.
    """

    return (
        type(record) is SidecarSpawnAttemptRequestRecord
        and type(record.request) is SidecarSpawnAttemptRequest
        and record.request == semantics
    )


def _require_text(name: str, value: str) -> None:
    if type(value) is not str or not value.strip():
        _reject(f"{name} must be non-empty text")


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
