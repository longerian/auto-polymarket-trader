"""Canonical V3-04V3c4b1 durable one-unit spawn-attempt request codec.

This module owns the deterministic serialization half of the c4b1
boundary (the Codex-approved frozen contract
``docs/architecture/2026-10-06-v3-04v3c4b1-durable-spawn-attempt-request-foundation-plan.md``
is authoritative; this docstring maps it to code): one immutable
content-addressed ``SidecarSpawnAttemptRequest`` pure value — the one
durable ``REQUESTED`` fact for exactly one unit of the chain-ending
sequence-3 SPAWN ``INTENT`` committed by V3-04V3c4a — the public read
handoff ``SidecarSpawnAttemptRequestRecord`` wrapping it with the
store-observed ``recorded_at``, the canonical semantic payload text
(the exact ``payload_json`` column and the one fingerprint preimage),
the strict fail-closed payload/row decoder bounded by one fixed
documented byte limit, the redundant-column helper the write path
computes and the read path recomputes and compares, and the
module-private one-object persistence command capability with its
module-private mint.

``REQUESTED`` means exactly that the deterministic kernel durably
selected and fenced one exact spawn unit as the one request a later
executor may consume. It does not mean a provider call began,
returned, accepted, rejected, created a child, or is safe to retry:
this module records no provider handle, accepted/rejected/provider-
unknown outcome, child task, session, or run, and adds no mutable
status, update, delete, replacement, retry counter, or repair edge.
The module imports only the standard library, public pure
``trader.jobs`` contracts, and its own ``trader.persistence``
contracts; it performs no I/O, owns no transaction, connection,
backend, Gateway, Agent task, process, network, scheduler, fairness, or
capacity policy, and grants no production authority (V2 remains
production until V3-10).

Decoding rejects anything the encoder would not have produced: payload
text beyond the fixed byte bound, JSON that does not parse (including
the parser's own recursion failure), duplicate keys at any level,
unknown or missing keys at any level, non-finite number spellings,
booleans where integers are required, wrong leaf types, arrays where
objects are required and objects where arrays are required,
noncanonical timestamps, wrong enum/version/schema/state values, blank
or overlength identifiers, uppercase or short digests, duplicate
outputs, values the frozen constructors reject, and — decisively — any
spelling whose re-encoded canonical payload is not the exact stored
text. The reconstructed request re-derives its own fingerprint,
attempt id, and idempotency key through construction, proves the
derived route and blind-packet identities of its embedded digests,
recomputes the frozen c4a canonical spawn-unit fingerprint over every
selected-unit semantic while proving the c4a unit-id prefix shape,
and every redundant column must agree with the semantics it
summarizes; the repository additionally proves the scene-bound c4a
unit id against the durable sequence-3 intent's non-null sequence-2
predecessor on every write, replay, and strict read, so a hostile
row rebuilt with every c4b1 outer identity recomputed around drifted
unit semantics still fails closed. Corrupt rows raise the typed
secret-safe corruption with
value-bearing exception chaining suppressed — the fixed message never
echoes ids, keys, refs, tokens, hashes, payloads, or SQLite text, and
neither ``__cause__`` nor ``__context__`` can carry a value-bearing
rejection into any traceback or log rendering. Nothing is normalized,
inferred, or repaired.

The command capability is minted only by this module's private mint
after the caller has revalidated the exact genuine committed c4a
result and selected one unit of its exact ordered descriptor; it is
immutable, repr-excluded, non-serializable, and copy-rejecting, and
carries a module-private capability bound — exactly once, by object
identity — to the one original command object and its complete
semantic request, so an exact-class clone with every slot copied, a
reused or copied capability, a direct construction, a subclass, and
a duck type all reject in the repository's pre-SQL revalidation. The
claim token it carries is transaction fencing input only: it is
never persisted, fingerprinted, returned, or rendered.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, NoReturn

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    JobIdentity,
    JobSubjectType,
    SidecarPrepareOutputExpectation,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_route_id,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH
from trader.persistence.errors import SidecarSpawnAttemptCorruption
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    sha256_hex,
)

#: Domain-separation tag of the canonical request semantic payload; the
#: payload text is the one fingerprint preimage.
SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA = (
    "v3.daily-review-sidecar.spawn-attempt-request.semantic.v1"
)

#: The exact receipt schema version of this request family.
SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION = 1

#: The one request state authorized in schema version 1.
SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE = "requested"

#: The fixed attempt ordinal of the one logical first request.
SIDECAR_SPAWN_ATTEMPT_ATTEMPT_ORDINAL = 1

#: The frozen c4a spawn-intent descriptor contract version this
#: request family snapshots; it is the one value the c4a descriptor
#: constructor accepts.
SIDECAR_SPAWN_ATTEMPT_DESCRIPTOR_CONTRACT_VERSION = 1

#: The frozen c4a canonical spawn-unit fingerprint schema this
#: contract recomputes over every selected-unit semantic; identical
#: to V3-04V3c4a's frozen ``SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA``.
#: Single-sourced here because the persistence contract cannot import
#: application modules; c4a's ADR froze both spellings.
SIDECAR_SPAWN_ATTEMPT_UNIT_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-unit.fingerprint.v1"
)

#: The frozen c4a scene-bound spawn-unit identity schema this
#: contract recomputes; identical to V3-04V3c4a's frozen
#: ``SIDECAR_SPAWN_UNIT_ID_SCHEMA``.
SIDECAR_SPAWN_ATTEMPT_UNIT_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-unit.identity.v1"
)

#: The opaque fixed prefix of every c4a spawn-unit id; identical to
#: V3-04V3c4a's frozen ``SIDECAR_SPAWN_UNIT_ID_PREFIX``.
SIDECAR_SPAWN_ATTEMPT_UNIT_ID_PREFIX = "drssu_"

#: Domain-separation tag of the canonical request identity payload.
SIDECAR_SPAWN_ATTEMPT_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-attempt.identity.v1"
)

#: Opaque fixed prefix of every derived request id.
SIDECAR_SPAWN_ATTEMPT_ID_PREFIX = "drssar_"

#: Domain-separation tag of the canonical request idempotency payload.
SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.spawn-attempt.idempotency.v1"
)

#: Opaque fixed prefix of every derived request idempotency key.
SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX = "drssak_"

#: The one documented fixed byte bound of the canonical payload text;
#: it also bounds the variable output-expectation list of the fixed
#: shallow payload shape. Anything at or beyond this length is
#: rejected before JSON parsing, never truncated.
SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES = 32768

_HEX_DIGITS = frozenset("0123456789abcdef")

#: Frozen per-level key sets of the canonical payload.
_PAYLOAD_KEYS = frozenset(
    {
        "$schema",
        "receipt_schema_version",
        "state",
        "attempt_ordinal",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "spawn_intent",
        "spawn_descriptor",
        "selected_unit",
        "authorized_attempt_count",
        "requested_at",
    }
)
_PARENT_IDENTITY_KEYS = frozenset(
    {"job_id", "job_type", "subject_type", "subject_id", "idempotency_key"}
)
_INTENT_KEYS = frozenset(
    {"checkpoint_id", "fingerprint", "operation_key", "idempotency_key"}
)
_DESCRIPTOR_KEYS = frozenset(
    {
        "contract_version",
        "descriptor_id",
        "descriptor_fingerprint",
        "unit_count",
    }
)
_UNIT_KEYS = frozenset(
    {
        "unit_ordinal",
        "work_item_ordinal",
        "task_ordinal",
        "unit_id",
        "unit_fingerprint",
        "work_item_id",
        "work_item_semantic_sha256",
        "task_id",
        "task_spec_sha256",
        "route_id",
        "route_fingerprint",
        "blind_packet_id",
        "blind_packet_sha256",
        "outputs",
    }
)
_OUTPUT_KEYS = frozenset(
    {"output_id", "output_contract", "output_schema_sha256"}
)

#: The redundant columns the write path computes from the validated
#: payload and the read path recomputes and compares, in INSERT order.
SIDECAR_SPAWN_ATTEMPT_REQUEST_COLUMNS: tuple[str, ...] = (
    "attempt_id",
    "idempotency_key",
    "receipt_schema_version",
    "state",
    "occurrence_id",
    "intent_checkpoint_id",
    "parent_job_id",
    "parent_job_fingerprint",
    "intent_fingerprint",
    "intent_operation_key",
    "intent_idempotency_key",
    "descriptor_contract_version",
    "descriptor_id",
    "descriptor_fingerprint",
    "descriptor_unit_count",
    "unit_ordinal",
    "work_item_ordinal",
    "task_ordinal",
    "unit_id",
    "unit_fingerprint",
    "work_item_id",
    "work_item_semantic_sha256",
    "task_id",
    "task_spec_sha256",
    "route_id",
    "route_fingerprint",
    "blind_packet_id",
    "blind_packet_sha256",
    "output_count",
    "authorized_attempt_count",
    "attempt_ordinal",
    "requested_at",
)


@dataclass(frozen=True, slots=True)
class SidecarSpawnAttemptRequest:
    """One immutable content-addressed one-unit request value.

    The exact durable ``REQUESTED`` semantics of one spawn unit of one
    chain-ending sequence-3 SPAWN ``INTENT``: the closed receipt
    schema version and state, the fixed first attempt ordinal, the
    exact occurrence/parent binding, the exact sequence-3 intent
    record identity, the c4a descriptor identity and total unit count,
    the complete selected-unit snapshot (ordinals, identities, digests,
    route and blind-packet bindings, and the exact ordered non-empty
    output expectations), the positive authorized parent attempt, and
    the exact UTC requested time. The constructor re-runs every
    exact-class, exact built-in type, bounded text, lowercase
    SHA-256, ordinal-range, derived route and blind-packet identity,
    output-matrix, and canonical fingerprint/id/key re-derivation
    check, and recomputes the frozen c4a spawn-unit fingerprint over
    every selected-unit semantic while proving the c4a unit-id
    prefix shape, so a fully self-consistent rebuild around drifted
    task/route/packet/output semantics — or around a drifted unit
    fingerprint or unit id — rejects before any port call. The
    scene-bound c4a unit-id relation needs durable truth and is
    proven by the repository against the bound sequence-3 intent's
    non-null sequence-2 predecessor on every write, replay, and
    strict read. Pure data with zero authority: direct construction
    and copying
    stay legal, and only the module-private command capability minted
    from the genuine c4a result can cross the repository boundary.
    """

    receipt_schema_version: int
    state: str
    attempt_ordinal: int
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    spawn_intent_checkpoint_id: str
    spawn_intent_fingerprint: str
    spawn_intent_operation_key: str
    spawn_intent_idempotency_key: str
    descriptor_contract_version: int
    descriptor_id: str
    descriptor_fingerprint: str
    descriptor_unit_count: int
    unit_ordinal: int
    work_item_ordinal: int
    task_ordinal: int
    unit_id: str
    unit_fingerprint: str
    work_item_id: str
    work_item_semantic_sha256: str
    task_id: str
    task_spec_sha256: str
    route_id: str
    route_fingerprint: str
    blind_packet_id: str
    blind_packet_sha256: str
    outputs: tuple[SidecarPrepareOutputExpectation, ...]
    authorized_attempt_count: int
    requested_at: datetime
    request_fingerprint: str
    attempt_id: str
    idempotency_key: str

    def __post_init__(self) -> None:
        if (
            type(self.receipt_schema_version) is not int
            or self.receipt_schema_version
            != SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION
        ):
            _reject(
                "receipt_schema_version must be the exact spawn-attempt "
                "request schema version"
            )
        if (
            type(self.state) is not str
            or self.state != SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE
        ):
            _reject("state must be the exact requested state")
        if (
            type(self.attempt_ordinal) is not int
            or self.attempt_ordinal != SIDECAR_SPAWN_ATTEMPT_ATTEMPT_ORDINAL
        ):
            _reject(
                "attempt_ordinal must be the exact first attempt ordinal"
            )
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.parent_job_identity) is not JobIdentity:
            _reject("parent_job_identity must be a JobIdentity")
        identity = self.parent_job_identity
        _require_text("parent_job_identity.job_id", identity.job_id)
        _require_text("parent_job_identity.job_type", identity.job_type)
        if type(identity.subject_type) is not JobSubjectType:
            _reject(
                "parent_job_identity.subject_type must be a JobSubjectType "
                "member"
            )
        _require_text("parent_job_identity.subject_id", identity.subject_id)
        _require_text(
            "parent_job_identity.idempotency_key", identity.idempotency_key
        )
        if (
            identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE
            or identity.subject_type is not JobSubjectType.OCCURRENCE
            or identity.subject_id != self.occurrence_id
        ):
            _reject(
                "the request parent binding must be internally consistent: "
                "the exact daily_review.sidecar occurrence parent with the "
                "occurrence subject id"
            )
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text(
            "spawn_intent_checkpoint_id", self.spawn_intent_checkpoint_id
        )
        _require_hex64(
            "spawn_intent_fingerprint", self.spawn_intent_fingerprint
        )
        _require_text(
            "spawn_intent_operation_key", self.spawn_intent_operation_key
        )
        _require_text(
            "spawn_intent_idempotency_key", self.spawn_intent_idempotency_key
        )
        if (
            type(self.descriptor_contract_version) is not int
            or self.descriptor_contract_version
            != SIDECAR_SPAWN_ATTEMPT_DESCRIPTOR_CONTRACT_VERSION
        ):
            _reject(
                "descriptor_contract_version must be the frozen c4a spawn "
                "intent descriptor contract version"
            )
        _require_text("descriptor_id", self.descriptor_id)
        _require_hex64(
            "descriptor_fingerprint", self.descriptor_fingerprint
        )
        if (
            type(self.descriptor_unit_count) is not int
            or self.descriptor_unit_count < 0
        ):
            _reject(
                "descriptor_unit_count must be a nonnegative integer"
            )
        _require_positive_int("unit_ordinal", self.unit_ordinal)
        if self.unit_ordinal > self.descriptor_unit_count:
            _reject(
                "unit_ordinal must be one-based and within the descriptor "
                "unit count"
            )
        _require_positive_int("work_item_ordinal", self.work_item_ordinal)
        _require_positive_int("task_ordinal", self.task_ordinal)
        _require_derived_key(
            "unit_id", self.unit_id, SIDECAR_SPAWN_ATTEMPT_UNIT_ID_PREFIX
        )
        _require_hex64("unit_fingerprint", self.unit_fingerprint)
        _require_text("work_item_id", self.work_item_id)
        _require_hex64(
            "work_item_semantic_sha256", self.work_item_semantic_sha256
        )
        _require_text("task_id", self.task_id)
        _require_hex64("task_spec_sha256", self.task_spec_sha256)
        _require_text("route_id", self.route_id)
        _require_hex64("route_fingerprint", self.route_fingerprint)
        if self.route_id != derive_sidecar_prepare_route_id(
            self.route_fingerprint
        ):
            _reject(
                "route_id must be the derived route identity of the route "
                "fingerprint"
            )
        _require_text("blind_packet_id", self.blind_packet_id)
        _require_hex64("blind_packet_sha256", self.blind_packet_sha256)
        if self.blind_packet_id != derive_sidecar_prepare_blind_packet_id(
            self.blind_packet_sha256
        ):
            _reject(
                "blind_packet_id must be the derived blind-packet identity "
                "of the packet digest"
            )
        if type(self.outputs) is not tuple or not self.outputs:
            _reject(
                "outputs must be a non-empty tuple of output expectations"
            )
        seen_output_ids: set[str] = set()
        for output in self.outputs:
            if type(output) is not SidecarPrepareOutputExpectation:
                _reject(
                    "outputs items must be SidecarPrepareOutputExpectation "
                    "values"
                )
            if output.output_id in seen_output_ids:
                _reject("output ids must not repeat within one unit")
            seen_output_ids.add(output.output_id)
        # The claimed c4a unit identity is recomputed over every
        # selected-unit semantic — ordinals, work-item/task identity
        # and digests, route and blind-packet bindings, and the exact
        # ordered outputs — under the frozen c4a spawn-unit
        # fingerprint schema, so a rebuilt value whose own outer
        # fingerprint, id, and key are recomputed around drifted unit
        # semantics still rejects here.
        if self.unit_fingerprint != sidecar_spawn_attempt_unit_fingerprint(
            ordinal=self.unit_ordinal,
            work_item_ordinal=self.work_item_ordinal,
            task_ordinal=self.task_ordinal,
            work_item_id=self.work_item_id,
            work_item_semantic_sha256=self.work_item_semantic_sha256,
            task_id=self.task_id,
            task_spec_sha256=self.task_spec_sha256,
            route_id=self.route_id,
            route_fingerprint=self.route_fingerprint,
            blind_packet_id=self.blind_packet_id,
            blind_packet_sha256=self.blind_packet_sha256,
            outputs=self.outputs,
        ):
            _reject(
                "unit_fingerprint must be the canonical c4a spawn-unit "
                "fingerprint of the selected-unit semantics"
            )
        _require_positive_int(
            "authorized_attempt_count", self.authorized_attempt_count
        )
        _require_utc("requested_at", self.requested_at)
        _require_hex64("request_fingerprint", self.request_fingerprint)
        _require_derived_key(
            "attempt_id", self.attempt_id, SIDECAR_SPAWN_ATTEMPT_ID_PREFIX
        )
        _require_derived_key(
            "idempotency_key",
            self.idempotency_key,
            SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
        )
        payload_text = _canonical_dumps(_request_payload(self))
        if len(payload_text.encode("utf-8")) > (
            SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES
        ):
            _reject("the canonical request payload exceeds the fixed bound")
        if self.request_fingerprint != sha256_hex(payload_text):
            _reject(
                "request_fingerprint must match the canonical request "
                "payload"
            )
        if (
            self.attempt_id
            != _derive_attempt_id(
                occurrence_id=self.occurrence_id,
                spawn_intent_checkpoint_id=self.spawn_intent_checkpoint_id,
                spawn_intent_fingerprint=self.spawn_intent_fingerprint,
                descriptor_id=self.descriptor_id,
                descriptor_fingerprint=self.descriptor_fingerprint,
                unit_ordinal=self.unit_ordinal,
                unit_id=self.unit_id,
                unit_fingerprint=self.unit_fingerprint,
                attempt_ordinal=self.attempt_ordinal,
                request_fingerprint=self.request_fingerprint,
            )
        ):
            _reject(
                "attempt_id must be derived from the exact request scene "
                "and semantic fingerprint"
            )
        if self.idempotency_key != _derive_idempotency_key_values(
            occurrence_id=self.occurrence_id,
            parent_job_identity=self.parent_job_identity,
            parent_job_fingerprint=self.parent_job_fingerprint,
            spawn_intent_checkpoint_id=self.spawn_intent_checkpoint_id,
            spawn_intent_fingerprint=self.spawn_intent_fingerprint,
            spawn_intent_operation_key=self.spawn_intent_operation_key,
            spawn_intent_idempotency_key=self.spawn_intent_idempotency_key,
            descriptor_contract_version=self.descriptor_contract_version,
            descriptor_id=self.descriptor_id,
            descriptor_fingerprint=self.descriptor_fingerprint,
            descriptor_unit_count=self.descriptor_unit_count,
            unit_ordinal=self.unit_ordinal,
            unit_id=self.unit_id,
            unit_fingerprint=self.unit_fingerprint,
            attempt_ordinal=self.attempt_ordinal,
        ):
            _reject(
                "idempotency_key must be derived from the exact request "
                "binding scene"
            )


@dataclass(frozen=True, slots=True)
class SidecarSpawnAttemptRequestRecord:
    """One immutable typed read of one committed request row.

    The pure request value plus the store-observed commit time.
    ``recorded_at`` carries no request semantics and is excluded from
    the semantic fingerprint; the pair carries one stable ordering
    invariant — ``recorded_at`` never precedes ``requested_at`` — so a
    metadata pair no committed row could satisfy fails closed at
    construction and at decode, never as a readable record. The record
    is a pure value, not a capability: copying or constructing an
    equal record creates no durable truth; only a strict repository
    read or a confirmed service return proves persistence.
    """

    request: SidecarSpawnAttemptRequest
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.request) is not SidecarSpawnAttemptRequest:
            _reject("request must be a SidecarSpawnAttemptRequest")
        SidecarSpawnAttemptRequest.__post_init__(self.request)
        _require_utc("recorded_at", self.recorded_at)
        if self.recorded_at < self.request.requested_at:
            _reject(
                "recorded_at must not precede requested_at; the store "
                "commit time never predates the request it records"
            )


# -- the frozen c4a unit-identity recomputation ------------------------------


def sidecar_spawn_attempt_unit_fingerprint(
    *,
    ordinal: int,
    work_item_ordinal: int,
    task_ordinal: int,
    work_item_id: str,
    work_item_semantic_sha256: str,
    task_id: str,
    task_spec_sha256: str,
    route_id: str,
    route_fingerprint: str,
    blind_packet_id: str,
    blind_packet_sha256: str,
    outputs: tuple[SidecarPrepareOutputExpectation, ...],
) -> str:
    """Recompute the frozen c4a canonical spawn-unit fingerprint.

    SHA-256 over the exact c4a spawn-unit fingerprint payload — the
    one-based ordinals, the work-item identity and semantic digest,
    the task identity and spec digest, the content-addressed route
    and blind-packet bindings, and the exact ordered output
    expectations — under c4a's frozen domain-separated schema tag.
    Single-sourced here so the request value's constructor, the pure
    builder, and the strict decoder all re-prove the same embedded
    relation without importing the application module that first
    defined it; c4a's ADR froze both spellings.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_ATTEMPT_UNIT_FINGERPRINT_SCHEMA,
        "ordinal": ordinal,
        "work_item_ordinal": work_item_ordinal,
        "task_ordinal": task_ordinal,
        "work_item_id": work_item_id,
        "work_item_semantic_sha256": work_item_semantic_sha256,
        "task_id": task_id,
        "task_spec_sha256": task_spec_sha256,
        "route_id": route_id,
        "route_fingerprint": route_fingerprint,
        "blind_packet_id": blind_packet_id,
        "blind_packet_sha256": blind_packet_sha256,
        "outputs": [
            {
                "output_id": output.output_id,
                "output_contract": output.output_contract,
                "output_schema_sha256": output.output_schema_sha256,
            }
            for output in outputs
        ],
    }
    return sha256_hex(_canonical_dumps(payload))


def derive_sidecar_spawn_attempt_scene_unit_id(
    *,
    occurrence_id: str,
    parent_job_fingerprint: str,
    prepare_completion_checkpoint_id: str,
    unit_fingerprint: str,
) -> str:
    """Derive the frozen c4a scene-bound spawn-unit id.

    SHA-256 over the exact c4a spawn-unit identity payload — the
    occurrence id, the immutable parent fingerprint, the exact
    sequence-2 completion checkpoint id (the non-null predecessor of
    the bound sequence-3 SPAWN INTENT), and the unit fingerprint —
    under c4a's frozen domain-separated schema tag, carrying the
    opaque fixed c4a unit prefix. The repository proves this relation
    against durable truth on every new write, replay, and strict
    read, so a persisted unit id that is not the scene-bound c4a
    identity of its claimed fingerprint is typed corruption or
    rejection, never a readable record.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_ATTEMPT_UNIT_ID_SCHEMA,
        "occurrence_id": occurrence_id,
        "parent_job_fingerprint": parent_job_fingerprint,
        "prepare_completion_checkpoint_id": prepare_completion_checkpoint_id,
        "unit_fingerprint": unit_fingerprint,
    }
    return SIDECAR_SPAWN_ATTEMPT_UNIT_ID_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


# -- construction ------------------------------------------------------------


def build_sidecar_spawn_attempt_request(
    *,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    spawn_intent_checkpoint_id: str,
    spawn_intent_fingerprint: str,
    spawn_intent_operation_key: str,
    spawn_intent_idempotency_key: str,
    descriptor_contract_version: int,
    descriptor_id: str,
    descriptor_fingerprint: str,
    descriptor_unit_count: int,
    unit_ordinal: int,
    work_item_ordinal: int,
    task_ordinal: int,
    unit_id: str,
    unit_fingerprint: str,
    work_item_id: str,
    work_item_semantic_sha256: str,
    task_id: str,
    task_spec_sha256: str,
    route_id: str,
    route_fingerprint: str,
    blind_packet_id: str,
    blind_packet_sha256: str,
    outputs: tuple[SidecarPrepareOutputExpectation, ...],
    authorized_attempt_count: int,
    requested_at: datetime,
) -> SidecarSpawnAttemptRequest:
    """Derive the one complete request value from its semantic fields.

    The single-sourced write-path construction: the semantic payload
    is frozen, its SHA-256 becomes the request fingerprint, and the
    attempt id and idempotency key are derived under their own
    domain-separated schemas — exactly the re-derivations the strict
    constructor then re-proves, so the builder can never mint a value
    the boundary would reject as forged. Callers supply semantics
    only; no derived identity is ever caller-controlled.
    """

    semantics = SimpleNamespace(
        receipt_schema_version=SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION,
        state=SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE,
        attempt_ordinal=SIDECAR_SPAWN_ATTEMPT_ATTEMPT_ORDINAL,
        occurrence_id=occurrence_id,
        parent_job_identity=parent_job_identity,
        parent_job_fingerprint=parent_job_fingerprint,
        spawn_intent_checkpoint_id=spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=spawn_intent_fingerprint,
        spawn_intent_operation_key=spawn_intent_operation_key,
        spawn_intent_idempotency_key=spawn_intent_idempotency_key,
        descriptor_contract_version=descriptor_contract_version,
        descriptor_id=descriptor_id,
        descriptor_fingerprint=descriptor_fingerprint,
        descriptor_unit_count=descriptor_unit_count,
        unit_ordinal=unit_ordinal,
        work_item_ordinal=work_item_ordinal,
        task_ordinal=task_ordinal,
        unit_id=unit_id,
        unit_fingerprint=unit_fingerprint,
        work_item_id=work_item_id,
        work_item_semantic_sha256=work_item_semantic_sha256,
        task_id=task_id,
        task_spec_sha256=task_spec_sha256,
        route_id=route_id,
        route_fingerprint=route_fingerprint,
        blind_packet_id=blind_packet_id,
        blind_packet_sha256=blind_packet_sha256,
        outputs=outputs,
        authorized_attempt_count=authorized_attempt_count,
        requested_at=requested_at,
    )
    request_fingerprint = sha256_hex(
        _canonical_dumps(_request_payload_values(semantics))
    )
    return SidecarSpawnAttemptRequest(
        receipt_schema_version=semantics.receipt_schema_version,
        state=semantics.state,
        attempt_ordinal=semantics.attempt_ordinal,
        occurrence_id=occurrence_id,
        parent_job_identity=parent_job_identity,
        parent_job_fingerprint=parent_job_fingerprint,
        spawn_intent_checkpoint_id=spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=spawn_intent_fingerprint,
        spawn_intent_operation_key=spawn_intent_operation_key,
        spawn_intent_idempotency_key=spawn_intent_idempotency_key,
        descriptor_contract_version=descriptor_contract_version,
        descriptor_id=descriptor_id,
        descriptor_fingerprint=descriptor_fingerprint,
        descriptor_unit_count=descriptor_unit_count,
        unit_ordinal=unit_ordinal,
        work_item_ordinal=work_item_ordinal,
        task_ordinal=task_ordinal,
        unit_id=unit_id,
        unit_fingerprint=unit_fingerprint,
        work_item_id=work_item_id,
        work_item_semantic_sha256=work_item_semantic_sha256,
        task_id=task_id,
        task_spec_sha256=task_spec_sha256,
        route_id=route_id,
        route_fingerprint=route_fingerprint,
        blind_packet_id=blind_packet_id,
        blind_packet_sha256=blind_packet_sha256,
        outputs=outputs,
        authorized_attempt_count=authorized_attempt_count,
        requested_at=requested_at,
        request_fingerprint=request_fingerprint,
        attempt_id=_derive_attempt_id(
            occurrence_id=occurrence_id,
            spawn_intent_checkpoint_id=spawn_intent_checkpoint_id,
            spawn_intent_fingerprint=spawn_intent_fingerprint,
            descriptor_id=descriptor_id,
            descriptor_fingerprint=descriptor_fingerprint,
            unit_ordinal=unit_ordinal,
            unit_id=unit_id,
            unit_fingerprint=unit_fingerprint,
            attempt_ordinal=semantics.attempt_ordinal,
            request_fingerprint=request_fingerprint,
        ),
        idempotency_key=_derive_idempotency_key_values(
            occurrence_id=occurrence_id,
            parent_job_identity=parent_job_identity,
            parent_job_fingerprint=parent_job_fingerprint,
            spawn_intent_checkpoint_id=spawn_intent_checkpoint_id,
            spawn_intent_fingerprint=spawn_intent_fingerprint,
            spawn_intent_operation_key=spawn_intent_operation_key,
            spawn_intent_idempotency_key=spawn_intent_idempotency_key,
            descriptor_contract_version=descriptor_contract_version,
            descriptor_id=descriptor_id,
            descriptor_fingerprint=descriptor_fingerprint,
            descriptor_unit_count=descriptor_unit_count,
            unit_ordinal=unit_ordinal,
            unit_id=unit_id,
            unit_fingerprint=unit_fingerprint,
            attempt_ordinal=semantics.attempt_ordinal,
        ),
    )


# -- encode -----------------------------------------------------------------


def sidecar_spawn_attempt_request_payload_json(
    request: SidecarSpawnAttemptRequest,
) -> str:
    """Freeze the canonical payload text of one validated request.

    The exact stored ``payload_json`` column and the one fingerprint
    preimage, single-sourced through the value's own payload builder
    so construction-time content addressing and the persisted text are
    the same truth. The one fixed byte bound is enforced here too, so
    the write path can never commit a row the read contract would
    reject as oversize.
    """

    if type(request) is not SidecarSpawnAttemptRequest:
        _reject("request must be a SidecarSpawnAttemptRequest")
    text = _canonical_dumps(_request_payload(request))
    if len(text.encode("utf-8")) > SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES:
        _reject("the canonical request payload exceeds the fixed bound")
    return text


def sidecar_spawn_attempt_request_row(
    request: SidecarSpawnAttemptRequest,
    *,
    recorded_at: datetime,
) -> dict[str, Any]:
    """Compute every column of one request row from the validated value.

    The write-path half of the redundant-column fence: each persisted
    duplicate of payload truth is derived here, never supplied by the
    caller, so the read path can recompute and compare each one
    against domain reconstruction as the final authority.
    """

    if type(request) is not SidecarSpawnAttemptRequest:
        _reject("request must be a SidecarSpawnAttemptRequest")
    _require_utc("recorded_at", recorded_at)
    return {
        "attempt_id": request.attempt_id,
        "idempotency_key": request.idempotency_key,
        "receipt_schema_version": request.receipt_schema_version,
        "state": request.state,
        "occurrence_id": request.occurrence_id,
        "intent_checkpoint_id": request.spawn_intent_checkpoint_id,
        "parent_job_id": request.parent_job_identity.job_id,
        "parent_job_fingerprint": request.parent_job_fingerprint,
        "intent_fingerprint": request.spawn_intent_fingerprint,
        "intent_operation_key": request.spawn_intent_operation_key,
        "intent_idempotency_key": request.spawn_intent_idempotency_key,
        "descriptor_contract_version": request.descriptor_contract_version,
        "descriptor_id": request.descriptor_id,
        "descriptor_fingerprint": request.descriptor_fingerprint,
        "descriptor_unit_count": request.descriptor_unit_count,
        "unit_ordinal": request.unit_ordinal,
        "work_item_ordinal": request.work_item_ordinal,
        "task_ordinal": request.task_ordinal,
        "unit_id": request.unit_id,
        "unit_fingerprint": request.unit_fingerprint,
        "work_item_id": request.work_item_id,
        "work_item_semantic_sha256": request.work_item_semantic_sha256,
        "task_id": request.task_id,
        "task_spec_sha256": request.task_spec_sha256,
        "route_id": request.route_id,
        "route_fingerprint": request.route_fingerprint,
        "blind_packet_id": request.blind_packet_id,
        "blind_packet_sha256": request.blind_packet_sha256,
        "output_count": len(request.outputs),
        "authorized_attempt_count": request.authorized_attempt_count,
        "attempt_ordinal": request.attempt_ordinal,
        "requested_at": format_utc(request.requested_at),
        "recorded_at": format_utc(recorded_at),
        "payload_json": sidecar_spawn_attempt_request_payload_json(request),
    }


# -- decode -----------------------------------------------------------------


def decode_sidecar_spawn_attempt_request_row(
    row: Any,
) -> SidecarSpawnAttemptRequestRecord:
    """Strictly decode one persisted request row; fail closed on
    anything the encoder would not have produced.

    The payload text is bounded before JSON parsing, decoded without
    duplicate keys and without non-finite number spellings, every
    level must carry exactly its frozen key set, every leaf must be
    the exact built-in type, the reconstructed value must satisfy
    every constructor invariant (including the recomputed
    fingerprint, attempt id, and idempotency key and the derived
    route and blind-packet identities), re-encoding the value must
    reproduce the exact stored text, and every redundant column must
    agree with the semantics it summarizes. Corrupt rows are never
    normalized or repaired; the fixed secret-safe rejection is raised
    only after the value-bearing decoder failure has been fully
    handled.
    """

    try:
        return _decode_row(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        pass
    raise SidecarSpawnAttemptCorruption(
        "a persisted daily-review sidecar spawn-attempt request row does "
        "not reconstruct as its canonical frozen semantics; corrupt rows "
        "are never normalized or repaired"
    ) from None


def _decode_row(row: Any) -> SidecarSpawnAttemptRequestRecord:
    recorded_at = _decode_canonical_time(row, "recorded_at")
    request = _decode_payload(_row_text(row, "payload_json"))
    if recorded_at < request.requested_at:
        raise ValueError("recorded_at predates the request it records")
    expected = sidecar_spawn_attempt_request_row(
        request, recorded_at=recorded_at
    )
    for column in SIDECAR_SPAWN_ATTEMPT_REQUEST_COLUMNS:
        expected_value = expected[column]
        stored = row[column]
        if type(expected_value) is int:
            if _row_int(row, column) != expected_value:
                raise ValueError(
                    f"persisted spawn-attempt request row .{column} "
                    "disagrees with the payload"
                )
        elif stored != expected_value:
            raise ValueError(
                f"persisted spawn-attempt request row .{column} disagrees "
                "with the payload"
            )
    return SidecarSpawnAttemptRequestRecord(
        request=request,
        recorded_at=recorded_at,
    )


def _decode_payload(raw: str) -> SidecarSpawnAttemptRequest:
    if type(raw) is not str:
        raise ValueError("payload must be text")
    if len(raw.encode("utf-8")) > SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES:
        raise ValueError("payload exceeds the fixed byte bound")
    payload = json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_non_finite,
    )
    if type(payload) is not dict or set(payload) != _PAYLOAD_KEYS:
        raise ValueError("payload has an unknown field set")
    if payload["$schema"] != SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA:
        raise ValueError("payload carries an unknown schema tag")
    if _decode_int(payload["receipt_schema_version"]) != (
        SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION
    ):
        raise ValueError("unknown spawn-attempt request schema version")
    if _decode_text(payload["state"]) != SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE:
        raise ValueError("unknown spawn-attempt request state")
    if (
        _decode_int(payload["attempt_ordinal"])
        != SIDECAR_SPAWN_ATTEMPT_ATTEMPT_ORDINAL
    ):
        raise ValueError("unknown spawn-attempt attempt ordinal")
    occurrence_id = _decode_text(payload["occurrence_id"])
    identity_payload = payload["parent_job_identity"]
    if type(identity_payload) is not dict or set(identity_payload) != (
        _PARENT_IDENTITY_KEYS
    ):
        raise ValueError("parent job identity has an unknown field set")
    identity = JobIdentity(
        job_id=_decode_text(identity_payload["job_id"]),
        job_type=_decode_text(identity_payload["job_type"]),
        subject_type=JobSubjectType(
            _decode_text(identity_payload["subject_type"])
        ),
        subject_id=_decode_text(identity_payload["subject_id"]),
        idempotency_key=_decode_text(identity_payload["idempotency_key"]),
    )
    intent_payload = payload["spawn_intent"]
    if type(intent_payload) is not dict or set(intent_payload) != (
        _INTENT_KEYS
    ):
        raise ValueError("spawn intent has an unknown field set")
    descriptor_payload = payload["spawn_descriptor"]
    if type(descriptor_payload) is not dict or set(descriptor_payload) != (
        _DESCRIPTOR_KEYS
    ):
        raise ValueError("spawn descriptor has an unknown field set")
    unit_payload = payload["selected_unit"]
    if type(unit_payload) is not dict or set(unit_payload) != _UNIT_KEYS:
        raise ValueError("selected unit has an unknown field set")
    outputs = _decode_outputs(unit_payload["outputs"])
    requested_at_text = _decode_text(payload["requested_at"])
    requested_at = parse_exact_utc("requested_at", requested_at_text)
    if format_utc(requested_at) != requested_at_text:
        raise ValueError("requested_at is not canonical")
    # The fingerprint, attempt id, and idempotency key are recomputed
    # from the exact stored text and decoded semantics, never read
    # from the payload, so value construction re-proves them.
    request_fingerprint = sha256_hex(raw)
    decoded = SimpleNamespace(
        occurrence_id=occurrence_id,
        parent_job_identity=identity,
        parent_job_fingerprint=_decode_text(payload["parent_job_fingerprint"]),
        spawn_intent_checkpoint_id=_decode_text(
            intent_payload["checkpoint_id"]
        ),
        spawn_intent_fingerprint=_decode_text(intent_payload["fingerprint"]),
        spawn_intent_operation_key=_decode_text(
            intent_payload["operation_key"]
        ),
        spawn_intent_idempotency_key=_decode_text(
            intent_payload["idempotency_key"]
        ),
        descriptor_contract_version=_decode_int(
            descriptor_payload["contract_version"]
        ),
        descriptor_id=_decode_text(descriptor_payload["descriptor_id"]),
        descriptor_fingerprint=_decode_text(
            descriptor_payload["descriptor_fingerprint"]
        ),
        descriptor_unit_count=_decode_int(descriptor_payload["unit_count"]),
        unit_ordinal=_decode_int(unit_payload["unit_ordinal"]),
        unit_id=_decode_text(unit_payload["unit_id"]),
        unit_fingerprint=_decode_text(unit_payload["unit_fingerprint"]),
        attempt_ordinal=_decode_int(payload["attempt_ordinal"]),
    )
    request = SidecarSpawnAttemptRequest(
        receipt_schema_version=_decode_int(payload["receipt_schema_version"]),
        state=_decode_text(payload["state"]),
        attempt_ordinal=decoded.attempt_ordinal,
        occurrence_id=decoded.occurrence_id,
        parent_job_identity=decoded.parent_job_identity,
        parent_job_fingerprint=decoded.parent_job_fingerprint,
        spawn_intent_checkpoint_id=decoded.spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=decoded.spawn_intent_fingerprint,
        spawn_intent_operation_key=decoded.spawn_intent_operation_key,
        spawn_intent_idempotency_key=decoded.spawn_intent_idempotency_key,
        descriptor_contract_version=decoded.descriptor_contract_version,
        descriptor_id=decoded.descriptor_id,
        descriptor_fingerprint=decoded.descriptor_fingerprint,
        descriptor_unit_count=decoded.descriptor_unit_count,
        unit_ordinal=decoded.unit_ordinal,
        work_item_ordinal=_decode_int(unit_payload["work_item_ordinal"]),
        task_ordinal=_decode_int(unit_payload["task_ordinal"]),
        unit_id=decoded.unit_id,
        unit_fingerprint=decoded.unit_fingerprint,
        work_item_id=_decode_text(unit_payload["work_item_id"]),
        work_item_semantic_sha256=_decode_text(
            unit_payload["work_item_semantic_sha256"]
        ),
        task_id=_decode_text(unit_payload["task_id"]),
        task_spec_sha256=_decode_text(unit_payload["task_spec_sha256"]),
        route_id=_decode_text(unit_payload["route_id"]),
        route_fingerprint=_decode_text(unit_payload["route_fingerprint"]),
        blind_packet_id=_decode_text(unit_payload["blind_packet_id"]),
        blind_packet_sha256=_decode_text(
            unit_payload["blind_packet_sha256"]
        ),
        outputs=outputs,
        authorized_attempt_count=_decode_int(
            payload["authorized_attempt_count"]
        ),
        requested_at=requested_at,
        request_fingerprint=request_fingerprint,
        attempt_id=_derive_attempt_id(
            occurrence_id=decoded.occurrence_id,
            spawn_intent_checkpoint_id=decoded.spawn_intent_checkpoint_id,
            spawn_intent_fingerprint=decoded.spawn_intent_fingerprint,
            descriptor_id=decoded.descriptor_id,
            descriptor_fingerprint=decoded.descriptor_fingerprint,
            unit_ordinal=decoded.unit_ordinal,
            unit_id=decoded.unit_id,
            unit_fingerprint=decoded.unit_fingerprint,
            attempt_ordinal=decoded.attempt_ordinal,
            request_fingerprint=request_fingerprint,
        ),
        idempotency_key=_derive_idempotency_key_values(
            occurrence_id=decoded.occurrence_id,
            parent_job_identity=decoded.parent_job_identity,
            parent_job_fingerprint=decoded.parent_job_fingerprint,
            spawn_intent_checkpoint_id=decoded.spawn_intent_checkpoint_id,
            spawn_intent_fingerprint=decoded.spawn_intent_fingerprint,
            spawn_intent_operation_key=decoded.spawn_intent_operation_key,
            spawn_intent_idempotency_key=decoded.spawn_intent_idempotency_key,
            descriptor_contract_version=decoded.descriptor_contract_version,
            descriptor_id=decoded.descriptor_id,
            descriptor_fingerprint=decoded.descriptor_fingerprint,
            descriptor_unit_count=decoded.descriptor_unit_count,
            unit_ordinal=decoded.unit_ordinal,
            unit_id=decoded.unit_id,
            unit_fingerprint=decoded.unit_fingerprint,
            attempt_ordinal=decoded.attempt_ordinal,
        ),
    )
    # Canonical spelling: the reconstructed request must re-encode to
    # the exact stored text.
    if sidecar_spawn_attempt_request_payload_json(request) != raw:
        raise ValueError("spawn-attempt request payload is not canonical")
    return request


def _decode_outputs(payload: Any) -> tuple[SidecarPrepareOutputExpectation, ...]:
    if type(payload) is not list or not payload:
        raise ValueError("outputs must be a non-empty JSON array")
    outputs: list[SidecarPrepareOutputExpectation] = []
    for item in payload:
        if type(item) is not dict or set(item) != _OUTPUT_KEYS:
            raise ValueError("outputs items have an unknown field set")
        outputs.append(
            SidecarPrepareOutputExpectation(
                output_id=_decode_text(item["output_id"]),
                output_contract=_decode_text(item["output_contract"]),
                output_schema_sha256=_decode_text(item["output_schema_sha256"]),
            )
        )
    return tuple(outputs)


# -- payload and identity derivations ----------------------------------------


def _request_payload(request: SidecarSpawnAttemptRequest) -> dict:
    """The canonical payload of one already constructed request."""

    return _request_payload_values(request)


def _request_payload_values(values: Any) -> dict:
    """The single-sourced canonical request payload over the semantics.

    Covers every request semantic except the derived fingerprint,
    attempt id, and idempotency key; ordered arrays preserve the exact
    output order. Called by the constructor's re-derivation, the pure
    builder, and the payload encoder over the same fields, so the
    three can never drift.
    """

    identity = values.parent_job_identity
    return {
        "$schema": SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA,
        "receipt_schema_version": values.receipt_schema_version,
        "state": values.state,
        "attempt_ordinal": values.attempt_ordinal,
        "occurrence_id": values.occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": values.parent_job_fingerprint,
        "spawn_intent": {
            "checkpoint_id": values.spawn_intent_checkpoint_id,
            "fingerprint": values.spawn_intent_fingerprint,
            "operation_key": values.spawn_intent_operation_key,
            "idempotency_key": values.spawn_intent_idempotency_key,
        },
        "spawn_descriptor": {
            "contract_version": values.descriptor_contract_version,
            "descriptor_id": values.descriptor_id,
            "descriptor_fingerprint": values.descriptor_fingerprint,
            "unit_count": values.descriptor_unit_count,
        },
        "selected_unit": {
            "unit_ordinal": values.unit_ordinal,
            "work_item_ordinal": values.work_item_ordinal,
            "task_ordinal": values.task_ordinal,
            "unit_id": values.unit_id,
            "unit_fingerprint": values.unit_fingerprint,
            "work_item_id": values.work_item_id,
            "work_item_semantic_sha256": values.work_item_semantic_sha256,
            "task_id": values.task_id,
            "task_spec_sha256": values.task_spec_sha256,
            "route_id": values.route_id,
            "route_fingerprint": values.route_fingerprint,
            "blind_packet_id": values.blind_packet_id,
            "blind_packet_sha256": values.blind_packet_sha256,
            "outputs": [
                {
                    "output_id": output.output_id,
                    "output_contract": output.output_contract,
                    "output_schema_sha256": output.output_schema_sha256,
                }
                for output in values.outputs
            ],
        },
        "authorized_attempt_count": values.authorized_attempt_count,
        "requested_at": format_utc(values.requested_at),
    }


def _derive_attempt_id(
    *,
    occurrence_id: str,
    spawn_intent_checkpoint_id: str,
    spawn_intent_fingerprint: str,
    descriptor_id: str,
    descriptor_fingerprint: str,
    unit_ordinal: int,
    unit_id: str,
    unit_fingerprint: str,
    attempt_ordinal: int,
    request_fingerprint: str,
) -> str:
    """Derive the opaque request id under its own identity schema.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact occurrence id, the sequence-3 intent checkpoint id and
    fingerprint, the descriptor id and fingerprint, the selected unit
    ordinal, id, and fingerprint, the fixed attempt ordinal, and the
    semantic fingerprint, carrying the opaque fixed prefix. Canonical
    JSON, never delimiter concatenation, and a domain separator
    distinct from the payload and idempotency schemas. Called by the
    constructor's re-derivation and the decoder over the same decoded
    semantics, so the two can never drift.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_ATTEMPT_ID_SCHEMA,
        "occurrence_id": occurrence_id,
        "spawn_intent": {
            "checkpoint_id": spawn_intent_checkpoint_id,
            "fingerprint": spawn_intent_fingerprint,
        },
        "spawn_descriptor": {
            "descriptor_id": descriptor_id,
            "descriptor_fingerprint": descriptor_fingerprint,
        },
        "selected_unit": {
            "unit_ordinal": unit_ordinal,
            "unit_id": unit_id,
            "unit_fingerprint": unit_fingerprint,
        },
        "attempt_ordinal": attempt_ordinal,
        "request_fingerprint": request_fingerprint,
    }
    return SIDECAR_SPAWN_ATTEMPT_ID_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


def _derive_idempotency_key_values(
    *,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    spawn_intent_checkpoint_id: str,
    spawn_intent_fingerprint: str,
    spawn_intent_operation_key: str,
    spawn_intent_idempotency_key: str,
    descriptor_contract_version: int,
    descriptor_id: str,
    descriptor_fingerprint: str,
    descriptor_unit_count: int,
    unit_ordinal: int,
    unit_id: str,
    unit_fingerprint: str,
    attempt_ordinal: int,
) -> str:
    """Derive the opaque request idempotency key.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact occurrence and immutable parent binding, the sequence-3
    intent checkpoint id, fingerprint, and both keys, the descriptor
    contract version, id, fingerprint, and unit count, the selected
    unit ordinal, id, and fingerprint, and the fixed attempt ordinal.
    The claim token, current owner, lease, requested time, and
    authorized parent attempt are deliberately absent so a replay
    addresses the same logical first request while changed semantic
    timing or authorization under that key is a conflict, never a
    second attempt. Canonical JSON, never delimiter concatenation,
    and a domain separator distinct from the payload and identity
    schemas.
    """

    identity = parent_job_identity
    payload = {
        "$schema": SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_SCHEMA,
        "occurrence_id": occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": parent_job_fingerprint,
        "spawn_intent": {
            "checkpoint_id": spawn_intent_checkpoint_id,
            "fingerprint": spawn_intent_fingerprint,
            "operation_key": spawn_intent_operation_key,
            "idempotency_key": spawn_intent_idempotency_key,
        },
        "spawn_descriptor": {
            "contract_version": descriptor_contract_version,
            "descriptor_id": descriptor_id,
            "descriptor_fingerprint": descriptor_fingerprint,
            "unit_count": descriptor_unit_count,
        },
        "selected_unit": {
            "unit_ordinal": unit_ordinal,
            "unit_id": unit_id,
            "unit_fingerprint": unit_fingerprint,
        },
        "attempt_ordinal": attempt_ordinal,
    }
    return SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


# -- the module-private one-object command capability ------------------------


class _CommandMintToken:
    """Module-private construction token for the command capability."""

    __slots__ = ()


_COMMAND_MINT_TOKEN = _CommandMintToken()

#: Domain-separation tag of the command tamper-evidence seal.
_COMMAND_SEAL_SCHEMA = "v3.daily-review-sidecar.spawn-attempt.command.v1"

_COMMAND_REPR_TEXT = "<private sidecar spawn-attempt command>"

_COMMAND_DIRECT_TEXT = (
    "the spawn-attempt persistence command is created only by the "
    "module-private mint of the persistence contract"
)

_COMMAND_NOT_GENUINE_TEXT = (
    "the supplied value is not an exact minted sidecar spawn-attempt "
    "command carrying one complete semantic request"
)

_COMMAND_CAPABILITY_BIND_TEXT = (
    "the command capability is bound to exactly one minted command; a "
    "copied or reused capability cannot mint a second command"
)

_COMMAND_COPY_FORBIDDEN_TEXT = (
    "a spawn-attempt command is one single minted object; no shallow "
    "copy or deep copy can produce a second one"
)

_COMMAND_NOT_SERIALIZABLE_TEXT = (
    "the spawn-attempt command is not serializable; a minted command "
    "cannot be reconstructed as a second object"
)


class _CommandCapability:
    """Module-private one-object capability of one minted command.

    Created only by the module-private mint's token, and bound —
    exactly once, at the genuine construction — to the one original
    command object it authorizes: the first ``_bind_command`` claim
    wins, rebinding to any other object rejects with the one fixed
    secret-safe bind text, and validation later proves object
    identity through ``is_bound_to``. Because the binding is identity,
    not any copied value, an exact-class clone that copies every slot
    — this capability included — still fails validation: the one
    capability remains bound to the original object. It is immutable,
    non-serializable, never rendered, and like every authority
    boundary here not a sandbox against reflection.
    """

    __slots__ = ("_command",)

    def __init__(self, token: _CommandMintToken) -> None:
        if token is not _COMMAND_MINT_TOKEN:
            _reject(_COMMAND_DIRECT_TEXT)
        object.__setattr__(self, "_command", None)

    def _bind_command(self, command: _SidecarSpawnAttemptCommand) -> None:
        """Claim this capability for exactly one genuine command object."""

        bound = self._command
        if bound is None:
            object.__setattr__(self, "_command", command)
        elif bound is not command:
            _reject(_COMMAND_CAPABILITY_BIND_TEXT)

    def is_bound_to(self, command: object) -> bool:
        """Whether this capability authorizes exactly this object."""

        return self._command is command

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_COMMAND_CAPABILITY_BIND_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_COMMAND_CAPABILITY_BIND_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_COMMAND_NOT_SERIALIZABLE_TEXT)


class _SidecarSpawnAttemptCommand:
    """Module-private one-object persistence command (V3-04V3c4b1).

    Minted only by :func:`_mint_spawn_attempt_command` over one
    already validated complete semantic request and its transaction
    fencing claim token, and bound to exactly that one original
    object: construction requires the module-private token, the
    module-private one-object capability is created and bound —
    exactly once — to this original command, and the repository's
    pre-SQL validation rechecks that object identity plus the complete
    semantics, so an exact-class clone that copies every slot, a
    reused or copied capability, a direct construction, a subclass,
    and a duck type all reject before any transaction opens. The
    claim token is excluded from ``repr`` and never persisted,
    fingerprinted, returned, or rendered; the identity pin holds the
    very same token object, so tamper evidence for it is object
    identity, while a domain-separated seal over the request's own
    content-addressed fingerprint catches a reflectively swapped
    request; shallow copy, deep copy, and reduce-style serialization
    reject immediately with fixed secret-safe text. It has no public
    constructor, factory, or export: the class and its tokens are
    reachable only outside the supported Python API, and like every
    authority boundary here this is not a sandbox against reflection.
    """

    __slots__ = ("_request", "_claim_token", "_token_pin", "_seal", "_capability")

    def __init__(
        self,
        token: _CommandMintToken,
        *,
        request: SidecarSpawnAttemptRequest,
        claim_token: str,
    ) -> None:
        if token is not _COMMAND_MINT_TOKEN:
            _reject(_COMMAND_DIRECT_TEXT)
        object.__setattr__(self, "_request", request)
        object.__setattr__(self, "_claim_token", claim_token)
        # The identity pin holds the very same token object: the claim
        # token is never fingerprinted, so tamper evidence for it is
        # object identity, not a digest.
        object.__setattr__(self, "_token_pin", claim_token)
        object.__setattr__(self, "_seal", _command_seal(request))
        # The one-object bind: this genuine construction claims the
        # fresh capability for exactly this original command object.
        capability = _CommandCapability(token)
        object.__setattr__(self, "_capability", capability)
        capability._bind_command(self)

    @property
    def request(self) -> SidecarSpawnAttemptRequest:
        """The one complete semantic request this command carries."""

        return self._request

    @property
    def claim_token(self) -> str:
        """The transaction fencing token; never rendered or persisted."""

        return self._claim_token

    def is_bound_original(self) -> bool:
        """Whether this exact object is the one the capability binds.

        Recomputes the domain-separated seal over the object's current
        request semantics, re-checks the identity-pinned fencing
        token, and proves the one-object capability still authorizes
        exactly this object — so a reflectively swapped request or
        token and an exact-class clone carrying copied capability
        state all fail here, and the repository's pre-SQL validation
        rejects the command.
        """

        return (
            type(self._capability) is _CommandCapability
            and self._capability.is_bound_to(self)
            and self._seal == _command_seal(self._request)
            and self._claim_token is self._token_pin
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the spawn-attempt command is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the spawn-attempt command is immutable")

    def __copy__(self) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_COMMAND_NOT_SERIALIZABLE_TEXT)

    def __repr__(self) -> str:
        return _COMMAND_REPR_TEXT


def _mint_spawn_attempt_command(
    *,
    request: SidecarSpawnAttemptRequest,
    claim_token: str,
) -> _SidecarSpawnAttemptCommand:
    """Mint the one persistence command over one validated request.

    The only construction path of the command capability: the request
    must be the exact pure value class and re-prove its complete
    frozen semantics, and the claim token must be bounded non-empty
    text. The application service calls this after revalidating the
    exact genuine committed c4a result and selecting one unit of its
    exact ordered descriptor; a bare caller-assembled command cannot
    exist because the token never leaves this module.
    """

    _validate_spawn_attempt_request_value(request)
    _require_text("claim_token", claim_token)
    return _SidecarSpawnAttemptCommand(
        _COMMAND_MINT_TOKEN,
        request=request,
        claim_token=claim_token,
    )


def _validate_spawn_attempt_request_value(
    request: SidecarSpawnAttemptRequest,
) -> None:
    """Re-prove one request value through its single source of truth."""

    if type(request) is not SidecarSpawnAttemptRequest:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        SidecarSpawnAttemptRequest.__post_init__(request)
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


def _command_seal(request: SidecarSpawnAttemptRequest) -> str:
    """The domain-separated tamper-evidence seal of one command.

    SHA-256 over a versioned canonical tuple of the request's own
    content-addressed fingerprint, under the command's own schema;
    the fencing token is deliberately absent because it is never
    fingerprinted — its tamper evidence is the mint's identity pin.
    The seal is never rendered, persisted, or compared against
    anything but the same object's current fields.
    """

    payload = {
        "$schema": _COMMAND_SEAL_SCHEMA,
        "request_fingerprint": request.request_fingerprint,
    }
    return sha256_hex(_canonical_dumps(payload))


def _validate_spawn_attempt_command(command: object) -> None:
    """Revalidate the exact one-object command capability before any SQL.

    Requires the exact module-private command class — never a
    subclass, duck type, or reconstructed value — proves the
    module-private capability is bound to exactly this object (an
    exact-class clone carrying copied capability state, a reused
    capability, or a direct construction therefore rejects here),
    proves the minted tamper-evidence seal still matches the carried
    semantics and identity-pinned fencing token, and re-runs the
    complete frozen request invariants over the semantics it carries,
    normalizing every failure to the one fixed secret-safe rejection
    with suppressed cause and context.
    """

    if type(command) is not _SidecarSpawnAttemptCommand:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        _require_text("claim_token", command.claim_token)
        if not command.is_bound_original():
            raise ValueError("the command is not the bound original object")
        SidecarSpawnAttemptRequest.__post_init__(command.request)
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


# -- shared strict helpers ----------------------------------------------------


def _canonical_dumps(payload: object) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _decode_text(value: Any) -> str:
    if type(value) is not str or not value:
        raise ValueError("payload text fields must be non-empty strings")
    return value


def _decode_int(value: Any) -> int:
    if type(value) is not int:
        raise ValueError("payload integer fields must be integers")
    return value


def _decode_canonical_time(row: Any, name: str) -> datetime:
    text = _row_text(row, name)
    moment = parse_exact_utc(name, text)
    if format_utc(moment) != text:
        raise ValueError(f"{name} column is not canonical")
    return moment


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("payload objects must not repeat a key")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> NoReturn:
    raise ValueError("payload must not carry non-finite numbers")


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(
            f"persisted daily_review_sidecar_spawn_attempt_requests row "
            f".{name} must be text"
        )
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(
            f"persisted daily_review_sidecar_spawn_attempt_requests row "
            f".{name} must be an integer"
        )
    return value


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        _reject(f"{name} must be bounded non-empty text")


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_positive_int(name: str, value: int) -> None:
    if type(value) is not int or value < 1:
        _reject(f"{name} must be a positive integer")


def _require_derived_key(name: str, value: str, prefix: str) -> None:
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived spawn-attempt identity")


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
