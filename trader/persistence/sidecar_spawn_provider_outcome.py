"""Canonical V3-04V3c4b2 provider-neutral spawn provider attempt/outcome
codec.

This module owns the deterministic value half of the c4b2 boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-06-v3-04v3c4b2-provider-neutral-one-unit-spawn-outcome-plan.md``
is authoritative; this docstring maps it to code): the immutable
provider-neutral :class:`SidecarSpawnProviderBinding`, the immutable
content-addressed :class:`SidecarSpawnProviderRequest` built only from
one strictly read durable c4b1 ``REQUESTED`` record and the injected
port's binding, the immutable pre-call
:class:`SidecarSpawnProviderAttempt` authorization value with its
public read handoff :class:`SidecarSpawnProviderAttemptRecord`, the
module-private one-object dispatch capability minted only after a fresh
authorization insert, the immutable :class:`SidecarSpawnProviderOutcome`
evidence fact with its :class:`SidecarSpawnProviderOutcomeRecord`, the
strict fail-closed payload/row decoders bounded by one fixed documented
byte limit, the redundant-column helpers, and the module-private
one-object command capabilities with their module-private mints.

The one honest cross-boundary contract this module serves is the
durable fresh pre-call authorization: a fresh insert of the
authorization row mints exactly one dispatch capability bound — by
object identity — to the one fresh result and the exact provider
request; every replay, crash gap, transport ambiguity, or unresolved
persistence result carries no capability, can never call a provider,
and can never rewrite an immutable outcome fact. ``UNKNOWN`` is a
successful containment fact: the closed
:class:`SidecarSpawnUnknownReason` vocabulary distinguishes
``provider_unknown``, ``provider_exception``, ``provider_timeout``,
``provider_cancelled``, ``provider_malformed``, and
``restart_unresolved``, and no source exception text, rejected value,
message, transcript, path, URL, credential, or metadata bag is ever
persisted or rendered. Exactly-once external effects are never claimed:
SQLite and an external provider do not share one atomic transaction,
and this module records facts only.

Decoding rejects anything the encoder would not have produced: payload
text beyond the fixed byte bound, JSON that does not parse, duplicate
keys at any level, unknown or missing keys at any level, non-finite
number spellings, booleans where integers are required, wrong leaf
types, arrays where objects are required and objects where arrays are
required, noncanonical timestamps, wrong enum/version/schema/state
values, blank or overlength identifiers, uppercase or short digests,
unknown unknown-reason values, noncanonical external handles, values
the frozen constructors reject, and — decisively — any spelling whose
re-encoded canonical payload is not the exact stored text. The
reconstructed values re-derive their own fingerprints and ids through
construction, re-prove the frozen c4a route/blind-packet/unit identity
relations of the embedded c4b1 semantics, and every redundant column
must agree with the semantics it summarizes; the repository additionally
re-proves every embedded c4b1 field against the strictly decoded durable
c4b1 row and its complete predecessor chain on every write, replay, and
read. Corrupt rows raise the typed secret-safe corruption with
value-bearing exception chaining suppressed. Nothing is normalized,
inferred, or repaired.

The command and grant capabilities are minted only by this module's
private mints; they are immutable, repr-excluded, non-serializable, and
copy-rejecting, and each carries a module-private capability bound —
exactly once, by object identity — to the one original object it
authorizes, so an exact-class clone with every slot copied, a reused or
copied capability, a direct construction, a subclass, and a duck type
all reject in the repository's pre-SQL revalidation or at the dispatch
consume. The dispatch capability is single-use: the one genuine consume
succeeds exactly once and every reuse rejects. The claim token a begin
command carries is transaction fencing input only: it is never
persisted, fingerprinted, returned, or rendered. Capabilities are never
persisted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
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
from trader.persistence.errors import (
    SidecarSpawnProviderAttemptCorruption,
    SidecarSpawnProviderOutcomeCorruption,
)
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    sha256_hex,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_ATTEMPT_ORDINAL,
    SIDECAR_SPAWN_ATTEMPT_ID_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE,
    SidecarSpawnAttemptRequestRecord,
    sidecar_spawn_attempt_unit_fingerprint,
)

#: The frozen provider-binding contract version this family accepts.
SIDECAR_SPAWN_PROVIDER_BINDING_CONTRACT_VERSION = 1

#: Domain-separation tag of the canonical provider-binding fingerprint.
SIDECAR_SPAWN_PROVIDER_BINDING_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-binding.fingerprint.v1"
)

#: The frozen provider-request contract version this family accepts.
SIDECAR_SPAWN_PROVIDER_REQUEST_CONTRACT_VERSION = 1

#: Domain-separation tag of the canonical provider-request payload; the
#: payload text is the one provider-request fingerprint preimage.
SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-request.semantic.v1"
)

#: Domain-separation tag of the canonical provider-request identity.
SIDECAR_SPAWN_PROVIDER_REQUEST_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-request.identity.v1"
)

#: Opaque fixed prefix of every derived provider-request id.
SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX = "drsspreq_"

#: Domain-separation tag of the canonical provider idempotency key.
SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider.idempotency.v1"
)

#: Opaque fixed prefix of every derived provider idempotency key.
SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX = "drsspik_"

#: The fixed provider-attempt ordinal of the one logical first provider
#: call the provider idempotency key binds.
SIDECAR_SPAWN_PROVIDER_ATTEMPT_ORDINAL = 1

#: The frozen authorization schema version this family records.
SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA_VERSION = 1

#: Domain-separation tag of the canonical authorization payload; the
#: payload text is the one authorization fingerprint preimage.
SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-authorization.semantic.v1"
)

#: Domain-separation tag of the canonical authorization identity.
SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-authorization.identity.v1"
)

#: Opaque fixed prefix of every derived authorization id.
SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX = "drsspaa_"

#: The frozen outcome schema version this family records.
SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION = 1

#: Domain-separation tag of the canonical outcome payload; the payload
#: text is the one outcome fingerprint preimage.
SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-outcome.semantic.v1"
)

#: Domain-separation tag of the canonical outcome identity.
SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-outcome.identity.v1"
)

#: Opaque fixed prefix of every derived outcome id.
SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX = "drsspo_"

#: The closed outcome state vocabulary of schema version 1.
SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE = "accepted"
SIDECAR_SPAWN_PROVIDER_REJECTED_STATE = "rejected"
SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE = "unknown"
SIDECAR_SPAWN_PROVIDER_OUTCOME_STATES = frozenset(
    {
        SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
        SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
        SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    }
)

#: The one documented fixed byte bound of each canonical payload text.
#: Anything at or beyond this length is rejected before JSON parsing,
#: never truncated.
SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES = 32768

#: The one documented fixed maximum nesting depth of each canonical
#: payload. Hostile nesting beyond it is rejected by the bounded
#: container walk before any domain reconstruction, never by parser
#: recursion luck.
SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_DEPTH = 8

#: The one documented fixed maximum array length of each canonical
#: payload (the outputs list is the only legitimate array, and its
#: bound stays far below this). Longer arrays reject before any domain
#: reconstruction.
SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_LIST_LENGTH = 64

#: The fixed bound of every non-empty external handle.
SIDECAR_SPAWN_PROVIDER_EXTERNAL_HANDLE_MAX_LENGTH = 256

_HEX_DIGITS = frozenset("0123456789abcdef")


class SidecarSpawnUnknownReason(StrEnum):
    """The closed containment reason vocabulary of one unknown outcome.

    ``provider_unknown`` is the provider's own typed unknown decision;
    every other member is the application's synthesized containment of
    an ambiguous provider event (exception, typed timeout, typed
    cancellation, malformed or mismatched evidence) or of an unresolved
    restart gap (``restart_unresolved``). No member is a retry decision
    or evidence of acceptance or rejection, and no source exception
    text or rejected value is ever persisted or rendered beside one.
    """

    PROVIDER_UNKNOWN = "provider_unknown"
    PROVIDER_EXCEPTION = "provider_exception"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_CANCELLED = "provider_cancelled"
    PROVIDER_MALFORMED = "provider_malformed"
    RESTART_UNRESOLVED = "restart_unresolved"


#: Frozen per-level key sets of the canonical payloads.
_BINDING_KEYS = frozenset(
    {"contract_version", "provider_id", "adapter_id"}
)
_REQUEST_KEYS = frozenset(
    {
        "$schema",
        "request_contract_version",
        "provider_binding",
        "spawn_attempt",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "spawn_intent",
        "spawn_descriptor",
        "selected_unit",
        "dispatch_at",
    }
)
_REQUEST_ATTEMPT_KEYS = frozenset(
    {
        "attempt_id",
        "request_fingerprint",
        "idempotency_key",
        "state",
        "attempt_ordinal",
        "authorized_attempt_count",
        "requested_at",
        "recorded_at",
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
_AUTHORIZATION_KEYS = frozenset(
    {"$schema", "authorization_schema_version", "provider_request"}
)
_OUTCOME_KEYS = frozenset(
    {
        "$schema",
        "outcome_schema_version",
        "authorization",
        "spawn_attempt",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "spawn_intent",
        "spawn_descriptor",
        "selected_unit",
        "provider_binding",
        "provider_request",
        "state",
        "unknown_reason",
        "external_handle",
        "observed_at",
    }
)
_OUTCOME_AUTHORIZATION_KEYS = frozenset(
    {"authorization_id", "authorization_fingerprint"}
)
_OUTCOME_ATTEMPT_KEYS = frozenset(
    {"attempt_id", "request_fingerprint", "idempotency_key"}
)
_OUTCOME_INTENT_KEYS = frozenset({"checkpoint_id", "fingerprint"})
_OUTCOME_DESCRIPTOR_KEYS = frozenset(
    {"descriptor_id", "descriptor_fingerprint"}
)
_OUTCOME_UNIT_KEYS = frozenset({"unit_id", "unit_fingerprint"})
_OUTCOME_PROVIDER_REQUEST_KEYS = frozenset(
    {"request_id", "request_fingerprint", "idempotency_key"}
)

#: The redundant columns of one authorization row the write path
#: computes from the validated payload and the read path recomputes and
#: compares, in INSERT order.
SIDECAR_SPAWN_PROVIDER_ATTEMPT_COLUMNS: tuple[str, ...] = (
    "authorization_id",
    "provider_idempotency_key",
    "spawn_attempt_id",
    "attempt_schema_version",
    "provider_binding_fingerprint",
    "provider_id",
    "adapter_id",
    "occurrence_id",
    "intent_checkpoint_id",
    "parent_job_id",
    "parent_job_fingerprint",
    "intent_fingerprint",
    "descriptor_id",
    "descriptor_fingerprint",
    "unit_id",
    "unit_fingerprint",
    "unit_ordinal",
    "work_item_ordinal",
    "task_ordinal",
    "work_item_id",
    "task_id",
    "route_id",
    "blind_packet_id",
    "provider_request_id",
    "dispatch_at",
    "requested_at",
)

#: The redundant columns of one outcome row, in INSERT order.
SIDECAR_SPAWN_PROVIDER_OUTCOME_COLUMNS: tuple[str, ...] = (
    "outcome_id",
    "authorization_id",
    "outcome_schema_version",
    "state",
    "unknown_reason",
    "external_handle",
    "spawn_attempt_id",
    "spawn_attempt_fingerprint",
    "spawn_attempt_idempotency_key",
    "provider_idempotency_key",
    "provider_binding_fingerprint",
    "occurrence_id",
    "parent_job_id",
    "parent_job_fingerprint",
    "intent_checkpoint_id",
    "intent_fingerprint",
    "descriptor_id",
    "descriptor_fingerprint",
    "unit_id",
    "unit_fingerprint",
    "provider_request_id",
    "provider_request_fingerprint",
    "observed_at",
)


# -- the frozen provider-neutral binding ---------------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderBinding:
    """One immutable provider-neutral provider capability identity.

    The closed binding contract version, the bounded canonical provider
    id, the bounded canonical adapter id, and the domain-separated
    fingerprint over that complete tuple. The value identifies a
    provider-shaped capability without naming any concrete runtime,
    transport, process, network endpoint, or credential: no registered
    production binding exists in this slice. The constructor re-runs
    every exact-class, bounded canonical text, and fingerprint
    re-derivation check, so a rebuilt value around drifted identity
    text or a copied fingerprint rejects. Pure data with zero
    authority: the binding alone names a capability, it never grants a
    call.
    """

    contract_version: int
    provider_id: str
    adapter_id: str
    binding_fingerprint: str

    def __post_init__(self) -> None:
        if (
            type(self.contract_version) is not int
            or self.contract_version
            != SIDECAR_SPAWN_PROVIDER_BINDING_CONTRACT_VERSION
        ):
            _reject(
                "contract_version must be the exact provider binding "
                "contract version"
            )
        _require_canonical_text("provider_id", self.provider_id)
        _require_canonical_text("adapter_id", self.adapter_id)
        _require_hex64("binding_fingerprint", self.binding_fingerprint)
        if self.binding_fingerprint != sidecar_spawn_provider_binding_fingerprint(
            provider_id=self.provider_id, adapter_id=self.adapter_id
        ):
            _reject(
                "binding_fingerprint must match the canonical provider "
                "binding payload"
            )


def sidecar_spawn_provider_binding_fingerprint(
    *, provider_id: str, adapter_id: str
) -> str:
    """Recompute the canonical provider-binding fingerprint."""

    payload = {
        "$schema": SIDECAR_SPAWN_PROVIDER_BINDING_FINGERPRINT_SCHEMA,
        "contract_version": SIDECAR_SPAWN_PROVIDER_BINDING_CONTRACT_VERSION,
        "provider_id": provider_id,
        "adapter_id": adapter_id,
    }
    return sha256_hex(_canonical_dumps(payload))


def build_sidecar_spawn_provider_binding(
    *, provider_id: str, adapter_id: str
) -> SidecarSpawnProviderBinding:
    """Derive the one complete binding value from its identity fields."""

    return SidecarSpawnProviderBinding(
        contract_version=SIDECAR_SPAWN_PROVIDER_BINDING_CONTRACT_VERSION,
        provider_id=provider_id,
        adapter_id=adapter_id,
        binding_fingerprint=sidecar_spawn_provider_binding_fingerprint(
            provider_id=provider_id, adapter_id=adapter_id
        ),
    )


# -- the deterministic provider-neutral request ---------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderRequest:
    """One immutable content-addressed provider-neutral spawn request.

    The exact deterministic request the c4b2 boundary derives from one
    strictly read durable c4b1 ``REQUESTED`` record plus the injected
    port's immutable binding and one exact UTC dispatch time: the
    closed request contract version, the complete provider binding, the
    exact c4b1 attempt identity/fingerprint/key/state/ordinal/authorized
    attempt and request/record times, the exact occurrence and immutable
    parent binding, the exact sequence-3 intent identity, the c4a
    descriptor identity and unit count, the complete selected-unit
    semantics including the exact ordered output expectations and the
    frozen c4a route/blind-packet/unit identity relations, and the
    dispatch time. The constructor re-runs every exact-class, exact
    built-in type, bounded text, lowercase SHA-256, derived-identity,
    ordinal-range, unit-matrix, canonical time, and fingerprint/id/key
    re-derivation check, so a fully self-consistent rebuild around
    drifted semantics rejects before any port call. The provider
    idempotency key binds provider, c4b1 request, unit, and the fixed
    provider-attempt ordinal 1; it deliberately excludes the claim
    token and mutable lease ownership so every replay addresses the
    same possible remote effect. Pure data with zero authority: it
    authorizes nothing until a fresh authorization row mints a dispatch
    capability over exactly this value.
    """

    request_contract_version: int
    binding: SidecarSpawnProviderBinding
    spawn_attempt_id: str
    spawn_attempt_fingerprint: str
    spawn_attempt_idempotency_key: str
    spawn_attempt_state: str
    spawn_attempt_ordinal: int
    authorized_attempt_count: int
    spawn_requested_at: datetime
    spawn_recorded_at: datetime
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
    dispatch_at: datetime
    provider_request_fingerprint: str
    provider_request_id: str
    provider_idempotency_key: str

    def __post_init__(self) -> None:
        if (
            type(self.request_contract_version) is not int
            or self.request_contract_version
            != SIDECAR_SPAWN_PROVIDER_REQUEST_CONTRACT_VERSION
        ):
            _reject(
                "request_contract_version must be the exact provider "
                "request contract version"
            )
        if type(self.binding) is not SidecarSpawnProviderBinding:
            _reject("binding must be a SidecarSpawnProviderBinding")
        SidecarSpawnProviderBinding.__post_init__(self.binding)
        _require_derived_key(
            "spawn_attempt_id",
            self.spawn_attempt_id,
            SIDECAR_SPAWN_ATTEMPT_ID_PREFIX,
        )
        _require_hex64(
            "spawn_attempt_fingerprint", self.spawn_attempt_fingerprint
        )
        _require_derived_key(
            "spawn_attempt_idempotency_key",
            self.spawn_attempt_idempotency_key,
            SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
        )
        if self.spawn_attempt_state != SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE:
            _reject("spawn_attempt_state must be the exact requested state")
        if (
            type(self.spawn_attempt_ordinal) is not int
            or self.spawn_attempt_ordinal
            != SIDECAR_SPAWN_ATTEMPT_ATTEMPT_ORDINAL
        ):
            _reject(
                "spawn_attempt_ordinal must be the exact first attempt "
                "ordinal"
            )
        _require_positive_int(
            "authorized_attempt_count", self.authorized_attempt_count
        )
        _require_utc("spawn_requested_at", self.spawn_requested_at)
        _require_utc("spawn_recorded_at", self.spawn_recorded_at)
        if self.spawn_recorded_at < self.spawn_requested_at:
            _reject(
                "spawn_recorded_at must not precede spawn_requested_at; "
                "the copied c4b1 record time never predates its request"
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
            or self.descriptor_contract_version != 1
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
        _require_derived_key("unit_id", self.unit_id, "drssu_")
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
        # The claimed c4a unit identity is recomputed over every copied
        # selected-unit semantic under the frozen c4a schema, exactly as
        # the c4b1 record itself proves it.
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
                "fingerprint of the copied selected-unit semantics"
            )
        _require_utc("dispatch_at", self.dispatch_at)
        if self.dispatch_at < self.spawn_requested_at:
            _reject(
                "dispatch_at must not precede the c4b1 request time it "
                "consumes"
            )
        _require_hex64(
            "provider_request_fingerprint", self.provider_request_fingerprint
        )
        _require_derived_key(
            "provider_request_id",
            self.provider_request_id,
            SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX,
        )
        _require_derived_key(
            "provider_idempotency_key",
            self.provider_idempotency_key,
            SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX,
        )
        payload_text = _canonical_dumps(_request_payload(self))
        if len(payload_text.encode("utf-8")) > (
            SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES
        ):
            _reject("the canonical provider request exceeds the fixed bound")
        if self.provider_request_fingerprint != sha256_hex(payload_text):
            _reject(
                "provider_request_fingerprint must match the canonical "
                "provider request payload"
            )
        if (
            self.provider_request_id
            != _derive_provider_request_id(
                provider_request_fingerprint=(
                    self.provider_request_fingerprint
                ),
                provider_idempotency_key=self.provider_idempotency_key,
            )
        ):
            _reject(
                "provider_request_id must be derived from the exact "
                "provider request scene"
            )
        if self.provider_idempotency_key != _derive_provider_idempotency_key(
            binding_fingerprint=self.binding.binding_fingerprint,
            spawn_attempt_id=self.spawn_attempt_id,
            spawn_attempt_fingerprint=self.spawn_attempt_fingerprint,
            spawn_attempt_idempotency_key=(
                self.spawn_attempt_idempotency_key
            ),
            unit_id=self.unit_id,
            unit_fingerprint=self.unit_fingerprint,
        ):
            _reject(
                "provider_idempotency_key must be derived from the exact "
                "provider, c4b1 request, and unit binding scene"
            )


def build_sidecar_spawn_provider_request(
    *,
    binding: SidecarSpawnProviderBinding,
    record: SidecarSpawnAttemptRequestRecord,
    dispatch_at: datetime,
) -> SidecarSpawnProviderRequest:
    """Derive the one complete provider request; copies nothing new.

    The single-sourced write-path construction: the c4b1 record is
    re-proven through its own constructor, the binding through its own,
    and every committed identity — c4b1 attempt/fingerprint/key/state/
    ordinal/authorized attempt/request and record times, occurrence,
    parent, sequence-3 intent, descriptor, complete selected unit, and
    the exact ordered outputs — is copied unchanged from that record.
    Callers supply the binding, the record, and the dispatch time only;
    no derived identity is ever caller-controlled.
    """

    if type(binding) is not SidecarSpawnProviderBinding:
        _reject("binding must be a SidecarSpawnProviderBinding")
    SidecarSpawnProviderBinding.__post_init__(binding)
    if type(record) is not SidecarSpawnAttemptRequestRecord:
        _reject("record must be a SidecarSpawnAttemptRequestRecord")
    SidecarSpawnAttemptRequestRecord.__post_init__(record)
    _require_utc("dispatch_at", dispatch_at)
    request = record.request
    provider_idempotency_key = _derive_provider_idempotency_key(
        binding_fingerprint=binding.binding_fingerprint,
        spawn_attempt_id=request.attempt_id,
        spawn_attempt_fingerprint=request.request_fingerprint,
        spawn_attempt_idempotency_key=request.idempotency_key,
        unit_id=request.unit_id,
        unit_fingerprint=request.unit_fingerprint,
    )
    semantics = SimpleNamespace(
        request_contract_version=(
            SIDECAR_SPAWN_PROVIDER_REQUEST_CONTRACT_VERSION
        ),
        binding=binding,
        spawn_attempt_id=request.attempt_id,
        spawn_attempt_fingerprint=request.request_fingerprint,
        spawn_attempt_idempotency_key=request.idempotency_key,
        spawn_attempt_state=request.state,
        spawn_attempt_ordinal=request.attempt_ordinal,
        authorized_attempt_count=request.authorized_attempt_count,
        spawn_requested_at=request.requested_at,
        spawn_recorded_at=record.recorded_at,
        occurrence_id=request.occurrence_id,
        parent_job_identity=request.parent_job_identity,
        parent_job_fingerprint=request.parent_job_fingerprint,
        spawn_intent_checkpoint_id=request.spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=request.spawn_intent_fingerprint,
        spawn_intent_operation_key=request.spawn_intent_operation_key,
        spawn_intent_idempotency_key=request.spawn_intent_idempotency_key,
        descriptor_contract_version=request.descriptor_contract_version,
        descriptor_id=request.descriptor_id,
        descriptor_fingerprint=request.descriptor_fingerprint,
        descriptor_unit_count=request.descriptor_unit_count,
        unit_ordinal=request.unit_ordinal,
        work_item_ordinal=request.work_item_ordinal,
        task_ordinal=request.task_ordinal,
        unit_id=request.unit_id,
        unit_fingerprint=request.unit_fingerprint,
        work_item_id=request.work_item_id,
        work_item_semantic_sha256=request.work_item_semantic_sha256,
        task_id=request.task_id,
        task_spec_sha256=request.task_spec_sha256,
        route_id=request.route_id,
        route_fingerprint=request.route_fingerprint,
        blind_packet_id=request.blind_packet_id,
        blind_packet_sha256=request.blind_packet_sha256,
        outputs=request.outputs,
        dispatch_at=dispatch_at,
    )
    provider_request_fingerprint = sha256_hex(
        _canonical_dumps(_request_payload_values(semantics))
    )
    return SidecarSpawnProviderRequest(
        request_contract_version=(
            SIDECAR_SPAWN_PROVIDER_REQUEST_CONTRACT_VERSION
        ),
        binding=binding,
        spawn_attempt_id=semantics.spawn_attempt_id,
        spawn_attempt_fingerprint=semantics.spawn_attempt_fingerprint,
        spawn_attempt_idempotency_key=(
            semantics.spawn_attempt_idempotency_key
        ),
        spawn_attempt_state=semantics.spawn_attempt_state,
        spawn_attempt_ordinal=semantics.spawn_attempt_ordinal,
        authorized_attempt_count=semantics.authorized_attempt_count,
        spawn_requested_at=semantics.spawn_requested_at,
        spawn_recorded_at=semantics.spawn_recorded_at,
        occurrence_id=semantics.occurrence_id,
        parent_job_identity=semantics.parent_job_identity,
        parent_job_fingerprint=semantics.parent_job_fingerprint,
        spawn_intent_checkpoint_id=semantics.spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=semantics.spawn_intent_fingerprint,
        spawn_intent_operation_key=semantics.spawn_intent_operation_key,
        spawn_intent_idempotency_key=(
            semantics.spawn_intent_idempotency_key
        ),
        descriptor_contract_version=semantics.descriptor_contract_version,
        descriptor_id=semantics.descriptor_id,
        descriptor_fingerprint=semantics.descriptor_fingerprint,
        descriptor_unit_count=semantics.descriptor_unit_count,
        unit_ordinal=semantics.unit_ordinal,
        work_item_ordinal=semantics.work_item_ordinal,
        task_ordinal=semantics.task_ordinal,
        unit_id=semantics.unit_id,
        unit_fingerprint=semantics.unit_fingerprint,
        work_item_id=semantics.work_item_id,
        work_item_semantic_sha256=semantics.work_item_semantic_sha256,
        task_id=semantics.task_id,
        task_spec_sha256=semantics.task_spec_sha256,
        route_id=semantics.route_id,
        route_fingerprint=semantics.route_fingerprint,
        blind_packet_id=semantics.blind_packet_id,
        blind_packet_sha256=semantics.blind_packet_sha256,
        outputs=semantics.outputs,
        dispatch_at=semantics.dispatch_at,
        provider_request_fingerprint=provider_request_fingerprint,
        provider_request_id=_derive_provider_request_id(
            provider_request_fingerprint=provider_request_fingerprint,
            provider_idempotency_key=provider_idempotency_key,
        ),
        provider_idempotency_key=provider_idempotency_key,
    )


# -- the immutable pre-call authorization --------------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderAttempt:
    """One immutable content-addressed pre-call authorization value.

    The closed authorization schema version and the one complete
    provider request whose durable insert authorizes exactly one
    provider call for exactly one fresh application invocation. The
    constructor re-proves the embedded request through its own complete
    invariants and re-derives the fingerprint over the canonical
    authorization payload — the exact fingerprint preimage — and the
    authorization id under its own domain-separated schema. Pure data
    with zero dispatch authority: only the one-object grant minted by
    the repository's fresh-insert path over a committed row carries the
    dispatch capability.
    """

    authorization_schema_version: int
    provider_request: SidecarSpawnProviderRequest
    authorization_fingerprint: str
    authorization_id: str

    def __post_init__(self) -> None:
        if (
            type(self.authorization_schema_version) is not int
            or self.authorization_schema_version
            != SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA_VERSION
        ):
            _reject(
                "authorization_schema_version must be the exact provider "
                "authorization schema version"
            )
        if type(self.provider_request) is not SidecarSpawnProviderRequest:
            _reject("provider_request must be a SidecarSpawnProviderRequest")
        SidecarSpawnProviderRequest.__post_init__(self.provider_request)
        _require_hex64(
            "authorization_fingerprint", self.authorization_fingerprint
        )
        _require_derived_key(
            "authorization_id",
            self.authorization_id,
            SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX,
        )
        if self.authorization_fingerprint != sha256_hex(
            _canonical_dumps(_authorization_payload(self))
        ):
            _reject(
                "authorization_fingerprint must match the canonical "
                "authorization payload"
            )
        if (
            self.authorization_id
            != _derive_authorization_id(
                provider_request_id=(
                    self.provider_request.provider_request_id
                ),
                provider_idempotency_key=(
                    self.provider_request.provider_idempotency_key
                ),
                authorization_fingerprint=self.authorization_fingerprint,
            )
        ):
            _reject(
                "authorization_id must be derived from the exact provider "
                "request and authorization scene"
            )


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderAttemptRecord:
    """One immutable typed read of one committed authorization row.

    The pure authorization value plus the store-observed commit time.
    ``recorded_at`` carries no authorization semantics and is excluded
    from the fingerprint; the pair carries one stable ordering
    invariant — ``recorded_at`` never precedes the authorized dispatch
    time — so a metadata pair no committed row could satisfy fails
    closed at construction and at decode. The record is a pure value,
    not a capability: copying or constructing an equal record creates no
    durable truth and no dispatch authority.
    """

    authorization: SidecarSpawnProviderAttempt
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.authorization) is not SidecarSpawnProviderAttempt:
            _reject("authorization must be a SidecarSpawnProviderAttempt")
        SidecarSpawnProviderAttempt.__post_init__(self.authorization)
        _require_utc("recorded_at", self.recorded_at)
        if self.recorded_at < self.authorization.provider_request.dispatch_at:
            _reject(
                "recorded_at must not precede the authorized dispatch time; "
                "the store commit time never predates the authorization it "
                "records"
            )


def build_sidecar_spawn_provider_attempt(
    *, provider_request: SidecarSpawnProviderRequest
) -> SidecarSpawnProviderAttempt:
    """Derive the one complete authorization value from its request."""

    if type(provider_request) is not SidecarSpawnProviderRequest:
        _reject("provider_request must be a SidecarSpawnProviderRequest")
    SidecarSpawnProviderRequest.__post_init__(provider_request)
    authorization_fingerprint = sha256_hex(
        _canonical_dumps(_authorization_payload_values(provider_request))
    )
    return SidecarSpawnProviderAttempt(
        authorization_schema_version=(
            SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA_VERSION
        ),
        provider_request=provider_request,
        authorization_fingerprint=authorization_fingerprint,
        authorization_id=_derive_authorization_id(
            provider_request_id=provider_request.provider_request_id,
            provider_idempotency_key=(
                provider_request.provider_idempotency_key
            ),
            authorization_fingerprint=authorization_fingerprint,
        ),
    )


# -- the immutable outcome evidence ---------------------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderOutcome:
    """One immutable content-addressed provider outcome evidence value.

    The closed outcome schema version, the immutable authorization
    binding, the exact c4b1 request identity, the exact occurrence/
    parent/intent/descriptor/unit/provider bindings copied unchanged
    from the authorized provider request, the outcome state
    (``accepted``, ``rejected``, or ``unknown``), the closed containment
    reason exactly when the state is ``unknown``, the optional external
    handle exactly when the state is ``accepted``, the exact UTC
    observation time, and the derived fingerprint and id. The
    constructor re-runs every check including the closed state/reason/
    handle matrix — a handle on a non-accepted state, a missing handle
    or reason on an accepted/unknown state, an unknown reason value, or
    a noncanonical handle rejects — and re-derives the fingerprint over
    the canonical payload and the id under its own schema. An immutable
    ``unknown`` outcome is a containment fact: nothing here rewrites,
    reconciles, or re-decides it.
    """

    outcome_schema_version: int
    authorization_id: str
    authorization_fingerprint: str
    spawn_attempt_id: str
    spawn_attempt_fingerprint: str
    spawn_attempt_idempotency_key: str
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    spawn_intent_checkpoint_id: str
    spawn_intent_fingerprint: str
    descriptor_id: str
    descriptor_fingerprint: str
    unit_id: str
    unit_fingerprint: str
    provider_binding: SidecarSpawnProviderBinding
    provider_request_id: str
    provider_request_fingerprint: str
    provider_idempotency_key: str
    state: str
    unknown_reason: SidecarSpawnUnknownReason | None
    external_handle: str | None
    observed_at: datetime
    outcome_fingerprint: str
    outcome_id: str

    def __post_init__(self) -> None:
        if (
            type(self.outcome_schema_version) is not int
            or self.outcome_schema_version
            != SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION
        ):
            _reject(
                "outcome_schema_version must be the exact provider outcome "
                "schema version"
            )
        _require_derived_key(
            "authorization_id",
            self.authorization_id,
            SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX,
        )
        _require_hex64(
            "authorization_fingerprint", self.authorization_fingerprint
        )
        _require_derived_key(
            "spawn_attempt_id",
            self.spawn_attempt_id,
            SIDECAR_SPAWN_ATTEMPT_ID_PREFIX,
        )
        _require_hex64(
            "spawn_attempt_fingerprint", self.spawn_attempt_fingerprint
        )
        _require_derived_key(
            "spawn_attempt_idempotency_key",
            self.spawn_attempt_idempotency_key,
            SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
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
                "the outcome parent binding must be internally consistent: "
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
        _require_text("descriptor_id", self.descriptor_id)
        _require_hex64(
            "descriptor_fingerprint", self.descriptor_fingerprint
        )
        _require_derived_key("unit_id", self.unit_id, "drssu_")
        _require_hex64("unit_fingerprint", self.unit_fingerprint)
        if type(self.provider_binding) is not SidecarSpawnProviderBinding:
            _reject("provider_binding must be a SidecarSpawnProviderBinding")
        SidecarSpawnProviderBinding.__post_init__(self.provider_binding)
        _require_derived_key(
            "provider_request_id",
            self.provider_request_id,
            SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX,
        )
        _require_hex64(
            "provider_request_fingerprint",
            self.provider_request_fingerprint,
        )
        _require_derived_key(
            "provider_idempotency_key",
            self.provider_idempotency_key,
            SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX,
        )
        if self.state not in SIDECAR_SPAWN_PROVIDER_OUTCOME_STATES:
            _reject("state must be one of the closed outcome states")
        if self.state == SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE:
            if type(self.unknown_reason) is not SidecarSpawnUnknownReason:
                _reject(
                    "an unknown outcome must carry exactly one closed "
                    "containment reason"
                )
        elif self.unknown_reason is not None:
            _reject(
                "only an unknown outcome carries a containment reason"
            )
        if self.state == SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE:
            _require_canonical_handle("external_handle", self.external_handle)
        elif self.external_handle is not None:
            _reject(
                "only an accepted outcome carries an external handle"
            )
        _require_utc("observed_at", self.observed_at)
        _require_hex64("outcome_fingerprint", self.outcome_fingerprint)
        _require_derived_key(
            "outcome_id",
            self.outcome_id,
            SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX,
        )
        if self.outcome_fingerprint != sha256_hex(
            _canonical_dumps(_outcome_payload(self))
        ):
            _reject(
                "outcome_fingerprint must match the canonical outcome "
                "payload"
            )
        if (
            self.outcome_id
            != _derive_outcome_id(
                authorization_id=self.authorization_id,
                provider_idempotency_key=self.provider_idempotency_key,
                outcome_fingerprint=self.outcome_fingerprint,
            )
        ):
            _reject(
                "outcome_id must be derived from the exact authorization "
                "and outcome scene"
            )


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderOutcomeRecord:
    """One immutable typed read of one committed outcome row.

    The pure outcome value plus the store-observed commit time.
    ``recorded_at`` carries no outcome semantics and is excluded from
    the fingerprint; the pair carries one stable ordering invariant —
    ``recorded_at`` never precedes the observed time — so a metadata
    pair no committed row could satisfy fails closed at construction
    and at decode. The record is a pure value, not a capability.
    """

    outcome: SidecarSpawnProviderOutcome
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.outcome) is not SidecarSpawnProviderOutcome:
            _reject("outcome must be a SidecarSpawnProviderOutcome")
        SidecarSpawnProviderOutcome.__post_init__(self.outcome)
        _require_utc("recorded_at", self.recorded_at)
        if self.recorded_at < self.outcome.observed_at:
            _reject(
                "recorded_at must not precede the observed time; the store "
                "commit time never predates the outcome it records"
            )


def build_sidecar_spawn_provider_outcome(
    *,
    authorization: SidecarSpawnProviderAttempt,
    state: str,
    observed_at: datetime,
    unknown_reason: SidecarSpawnUnknownReason | None = None,
    external_handle: str | None = None,
) -> SidecarSpawnProviderOutcome:
    """Derive the one outcome value; copies every binding unchanged.

    The single-sourced outcome construction: the authorization is
    re-proven through its own constructor, every occurrence/parent/
    intent/descriptor/unit/provider binding is copied unchanged from
    that committed authorization, and only the outcome state, the
    closed reason, the optional handle, and the observation time are
    supplied. The constructor's closed matrix re-proves the state/
    reason/handle pairing and every derived identity, so the builder
    can never mint a value the boundary would reject as forged.
    """

    if type(authorization) is not SidecarSpawnProviderAttempt:
        _reject("authorization must be a SidecarSpawnProviderAttempt")
    SidecarSpawnProviderAttempt.__post_init__(authorization)
    _require_utc("observed_at", observed_at)
    request = authorization.provider_request
    semantics = SimpleNamespace(
        outcome_schema_version=SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION,
        authorization_id=authorization.authorization_id,
        authorization_fingerprint=authorization.authorization_fingerprint,
        spawn_attempt_id=request.spawn_attempt_id,
        spawn_attempt_fingerprint=request.spawn_attempt_fingerprint,
        spawn_attempt_idempotency_key=(
            request.spawn_attempt_idempotency_key
        ),
        occurrence_id=request.occurrence_id,
        parent_job_identity=request.parent_job_identity,
        parent_job_fingerprint=request.parent_job_fingerprint,
        spawn_intent_checkpoint_id=request.spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=request.spawn_intent_fingerprint,
        descriptor_id=request.descriptor_id,
        descriptor_fingerprint=request.descriptor_fingerprint,
        unit_id=request.unit_id,
        unit_fingerprint=request.unit_fingerprint,
        provider_binding=request.binding,
        provider_request_id=request.provider_request_id,
        provider_request_fingerprint=request.provider_request_fingerprint,
        provider_idempotency_key=request.provider_idempotency_key,
        state=state,
        unknown_reason=unknown_reason,
        external_handle=external_handle,
        observed_at=observed_at,
    )
    outcome_fingerprint = sha256_hex(
        _canonical_dumps(_outcome_payload_values(semantics))
    )
    return SidecarSpawnProviderOutcome(
        outcome_schema_version=SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION,
        authorization_id=semantics.authorization_id,
        authorization_fingerprint=semantics.authorization_fingerprint,
        spawn_attempt_id=semantics.spawn_attempt_id,
        spawn_attempt_fingerprint=semantics.spawn_attempt_fingerprint,
        spawn_attempt_idempotency_key=(
            semantics.spawn_attempt_idempotency_key
        ),
        occurrence_id=semantics.occurrence_id,
        parent_job_identity=semantics.parent_job_identity,
        parent_job_fingerprint=semantics.parent_job_fingerprint,
        spawn_intent_checkpoint_id=semantics.spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=semantics.spawn_intent_fingerprint,
        descriptor_id=semantics.descriptor_id,
        descriptor_fingerprint=semantics.descriptor_fingerprint,
        unit_id=semantics.unit_id,
        unit_fingerprint=semantics.unit_fingerprint,
        provider_binding=semantics.provider_binding,
        provider_request_id=semantics.provider_request_id,
        provider_request_fingerprint=(
            semantics.provider_request_fingerprint
        ),
        provider_idempotency_key=semantics.provider_idempotency_key,
        state=semantics.state,
        unknown_reason=semantics.unknown_reason,
        external_handle=semantics.external_handle,
        observed_at=semantics.observed_at,
        outcome_fingerprint=outcome_fingerprint,
        outcome_id=_derive_outcome_id(
            authorization_id=semantics.authorization_id,
            provider_idempotency_key=semantics.provider_idempotency_key,
            outcome_fingerprint=outcome_fingerprint,
        ),
    )


# -- encode ---------------------------------------------------------------------


def sidecar_spawn_provider_attempt_payload_json(
    authorization: SidecarSpawnProviderAttempt,
) -> str:
    """Freeze the canonical authorization payload text of one value."""

    if type(authorization) is not SidecarSpawnProviderAttempt:
        _reject("authorization must be a SidecarSpawnProviderAttempt")
    text = _canonical_dumps(_authorization_payload(authorization))
    if len(text.encode("utf-8")) > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES:
        _reject("the canonical authorization payload exceeds the fixed bound")
    return text


def sidecar_spawn_provider_attempt_row(
    authorization: SidecarSpawnProviderAttempt,
    *,
    recorded_at: datetime,
) -> dict[str, Any]:
    """Compute every column of one authorization row from the value."""

    if type(authorization) is not SidecarSpawnProviderAttempt:
        _reject("authorization must be a SidecarSpawnProviderAttempt")
    _require_utc("recorded_at", recorded_at)
    request = authorization.provider_request
    return {
        "authorization_id": authorization.authorization_id,
        "provider_idempotency_key": request.provider_idempotency_key,
        "spawn_attempt_id": request.spawn_attempt_id,
        "attempt_schema_version": (
            authorization.authorization_schema_version
        ),
        "provider_binding_fingerprint": request.binding.binding_fingerprint,
        "provider_id": request.binding.provider_id,
        "adapter_id": request.binding.adapter_id,
        "occurrence_id": request.occurrence_id,
        "intent_checkpoint_id": request.spawn_intent_checkpoint_id,
        "parent_job_id": request.parent_job_identity.job_id,
        "parent_job_fingerprint": request.parent_job_fingerprint,
        "intent_fingerprint": request.spawn_intent_fingerprint,
        "descriptor_id": request.descriptor_id,
        "descriptor_fingerprint": request.descriptor_fingerprint,
        "unit_id": request.unit_id,
        "unit_fingerprint": request.unit_fingerprint,
        "unit_ordinal": request.unit_ordinal,
        "work_item_ordinal": request.work_item_ordinal,
        "task_ordinal": request.task_ordinal,
        "work_item_id": request.work_item_id,
        "task_id": request.task_id,
        "route_id": request.route_id,
        "blind_packet_id": request.blind_packet_id,
        "provider_request_id": request.provider_request_id,
        "dispatch_at": format_utc(request.dispatch_at),
        "requested_at": format_utc(request.spawn_requested_at),
        "recorded_at": format_utc(recorded_at),
        "payload_json": sidecar_spawn_provider_attempt_payload_json(
            authorization
        ),
    }


def sidecar_spawn_provider_outcome_payload_json(
    outcome: SidecarSpawnProviderOutcome,
) -> str:
    """Freeze the canonical outcome payload text of one value."""

    if type(outcome) is not SidecarSpawnProviderOutcome:
        _reject("outcome must be a SidecarSpawnProviderOutcome")
    text = _canonical_dumps(_outcome_payload(outcome))
    if len(text.encode("utf-8")) > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES:
        _reject("the canonical outcome payload exceeds the fixed bound")
    return text


def sidecar_spawn_provider_outcome_row(
    outcome: SidecarSpawnProviderOutcome,
    *,
    recorded_at: datetime,
) -> dict[str, Any]:
    """Compute every column of one outcome row from the value."""

    if type(outcome) is not SidecarSpawnProviderOutcome:
        _reject("outcome must be a SidecarSpawnProviderOutcome")
    _require_utc("recorded_at", recorded_at)
    return {
        "outcome_id": outcome.outcome_id,
        "authorization_id": outcome.authorization_id,
        "outcome_schema_version": outcome.outcome_schema_version,
        "state": outcome.state,
        "unknown_reason": (
            None
            if outcome.unknown_reason is None
            else outcome.unknown_reason.value
        ),
        "external_handle": outcome.external_handle,
        "spawn_attempt_id": outcome.spawn_attempt_id,
        "spawn_attempt_fingerprint": outcome.spawn_attempt_fingerprint,
        "spawn_attempt_idempotency_key": (
            outcome.spawn_attempt_idempotency_key
        ),
        "provider_idempotency_key": outcome.provider_idempotency_key,
        "provider_binding_fingerprint": (
            outcome.provider_binding.binding_fingerprint
        ),
        "occurrence_id": outcome.occurrence_id,
        "parent_job_id": outcome.parent_job_identity.job_id,
        "parent_job_fingerprint": outcome.parent_job_fingerprint,
        "intent_checkpoint_id": outcome.spawn_intent_checkpoint_id,
        "intent_fingerprint": outcome.spawn_intent_fingerprint,
        "descriptor_id": outcome.descriptor_id,
        "descriptor_fingerprint": outcome.descriptor_fingerprint,
        "unit_id": outcome.unit_id,
        "unit_fingerprint": outcome.unit_fingerprint,
        "provider_request_id": outcome.provider_request_id,
        "provider_request_fingerprint": (
            outcome.provider_request_fingerprint
        ),
        "observed_at": format_utc(outcome.observed_at),
        "recorded_at": format_utc(recorded_at),
        "payload_json": sidecar_spawn_provider_outcome_payload_json(outcome),
    }


# -- decode ---------------------------------------------------------------------


def decode_sidecar_spawn_provider_attempt_row(
    row: Any,
) -> SidecarSpawnProviderAttemptRecord:
    """Strictly decode one persisted authorization row; fail closed."""

    try:
        return _decode_attempt_row(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        pass
    raise SidecarSpawnProviderAttemptCorruption(
        "a persisted daily-review sidecar spawn-provider authorization row "
        "does not reconstruct as its canonical frozen semantics; corrupt "
        "rows are never normalized or repaired"
    ) from None


def decode_sidecar_spawn_provider_outcome_row(
    row: Any,
) -> SidecarSpawnProviderOutcomeRecord:
    """Strictly decode one persisted outcome row; fail closed."""

    try:
        return _decode_outcome_row(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        pass
    raise SidecarSpawnProviderOutcomeCorruption(
        "a persisted daily-review sidecar spawn-provider outcome row does "
        "not reconstruct as its canonical frozen semantics; corrupt rows "
        "are never normalized or repaired"
    ) from None


def _decode_attempt_row(row: Any) -> SidecarSpawnProviderAttemptRecord:
    recorded_at = _decode_canonical_time(row, "recorded_at")
    authorization = _decode_authorization_payload(
        _row_text(row, "payload_json")
    )
    if recorded_at < authorization.provider_request.dispatch_at:
        raise ValueError("recorded_at predates the authorized dispatch time")
    expected = sidecar_spawn_provider_attempt_row(
        authorization, recorded_at=recorded_at
    )
    for column in SIDECAR_SPAWN_PROVIDER_ATTEMPT_COLUMNS:
        expected_value = expected[column]
        stored = row[column]
        if type(expected_value) is int:
            if _row_int(row, column) != expected_value:
                raise ValueError(
                    f"persisted spawn-provider authorization row .{column} "
                    "disagrees with the payload"
                )
        elif stored != expected_value:
            raise ValueError(
                f"persisted spawn-provider authorization row .{column} "
                "disagrees with the payload"
            )
    return SidecarSpawnProviderAttemptRecord(
        authorization=authorization,
        recorded_at=recorded_at,
    )


def _decode_outcome_row(row: Any) -> SidecarSpawnProviderOutcomeRecord:
    recorded_at = _decode_canonical_time(row, "recorded_at")
    outcome = _decode_outcome_payload(_row_text(row, "payload_json"))
    if recorded_at < outcome.observed_at:
        raise ValueError("recorded_at predates the outcome it records")
    expected = sidecar_spawn_provider_outcome_row(
        outcome, recorded_at=recorded_at
    )
    for column in SIDECAR_SPAWN_PROVIDER_OUTCOME_COLUMNS:
        expected_value = expected[column]
        stored = row[column]
        if type(expected_value) is int:
            if _row_int(row, column) != expected_value:
                raise ValueError(
                    f"persisted spawn-provider outcome row .{column} "
                    "disagrees with the payload"
                )
        elif stored != expected_value:
            raise ValueError(
                f"persisted spawn-provider outcome row .{column} "
                "disagrees with the payload"
            )
    return SidecarSpawnProviderOutcomeRecord(
        outcome=outcome,
        recorded_at=recorded_at,
    )


def _decode_authorization_payload(raw: str) -> SidecarSpawnProviderAttempt:
    if type(raw) is not str:
        raise ValueError("payload must be text")
    if len(raw.encode("utf-8")) > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES:
        raise ValueError("payload exceeds the fixed byte bound")
    payload = json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_non_finite,
    )
    _validate_container_bounds(payload)
    if type(payload) is not dict or set(payload) != _AUTHORIZATION_KEYS:
        raise ValueError("payload has an unknown field set")
    if payload["$schema"] != SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA:
        raise ValueError("payload carries an unknown schema tag")
    if _decode_int(payload["authorization_schema_version"]) != (
        SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA_VERSION
    ):
        raise ValueError("unknown provider authorization schema version")
    provider_request = _decode_request_payload(payload["provider_request"])
    authorization_fingerprint = sha256_hex(raw)
    authorization = SidecarSpawnProviderAttempt(
        authorization_schema_version=_decode_int(
            payload["authorization_schema_version"]
        ),
        provider_request=provider_request,
        authorization_fingerprint=authorization_fingerprint,
        authorization_id=_derive_authorization_id(
            provider_request_id=provider_request.provider_request_id,
            provider_idempotency_key=(
                provider_request.provider_idempotency_key
            ),
            authorization_fingerprint=authorization_fingerprint,
        ),
    )
    if sidecar_spawn_provider_attempt_payload_json(authorization) != raw:
        raise ValueError("provider authorization payload is not canonical")
    return authorization


def _decode_request_payload(payload: Any) -> SidecarSpawnProviderRequest:
    if type(payload) is not dict or set(payload) != _REQUEST_KEYS:
        raise ValueError("provider request has an unknown field set")
    if payload["$schema"] != SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA:
        raise ValueError("provider request carries an unknown schema tag")
    if _decode_int(payload["request_contract_version"]) != (
        SIDECAR_SPAWN_PROVIDER_REQUEST_CONTRACT_VERSION
    ):
        raise ValueError("unknown provider request contract version")
    binding = _decode_binding_payload(payload["provider_binding"])
    attempt = payload["spawn_attempt"]
    if type(attempt) is not dict or set(attempt) != _REQUEST_ATTEMPT_KEYS:
        raise ValueError("spawn attempt has an unknown field set")
    identity = _decode_parent_identity(payload["parent_job_identity"])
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
    dispatch_at_text = _decode_text(payload["dispatch_at"])
    dispatch_at = parse_exact_utc("dispatch_at", dispatch_at_text)
    if format_utc(dispatch_at) != dispatch_at_text:
        raise ValueError("dispatch_at is not canonical")
    requested_at_text = _decode_text(attempt["requested_at"])
    requested_at = parse_exact_utc("requested_at", requested_at_text)
    if format_utc(requested_at) != requested_at_text:
        raise ValueError("requested_at is not canonical")
    recorded_at_text = _decode_text(attempt["recorded_at"])
    recorded_at = parse_exact_utc("recorded_at", recorded_at_text)
    if format_utc(recorded_at) != recorded_at_text:
        raise ValueError("recorded_at is not canonical")
    request_semantics = SimpleNamespace(
        request_contract_version=(
            SIDECAR_SPAWN_PROVIDER_REQUEST_CONTRACT_VERSION
        ),
        binding=binding,
        spawn_attempt_id=_decode_text(attempt["attempt_id"]),
        spawn_attempt_fingerprint=_decode_text(attempt["request_fingerprint"]),
        spawn_attempt_idempotency_key=_decode_text(
            attempt["idempotency_key"]
        ),
        spawn_attempt_state=_decode_text(attempt["state"]),
        spawn_attempt_ordinal=_decode_int(attempt["attempt_ordinal"]),
        authorized_attempt_count=_decode_int(
            attempt["authorized_attempt_count"]
        ),
        spawn_requested_at=requested_at,
        spawn_recorded_at=recorded_at,
        occurrence_id=_decode_text(payload["occurrence_id"]),
        parent_job_identity=identity,
        parent_job_fingerprint=_decode_text(
            payload["parent_job_fingerprint"]
        ),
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
        descriptor_unit_count=_decode_int(
            descriptor_payload["unit_count"]
        ),
        unit_ordinal=_decode_int(unit_payload["unit_ordinal"]),
        work_item_ordinal=_decode_int(unit_payload["work_item_ordinal"]),
        task_ordinal=_decode_int(unit_payload["task_ordinal"]),
        unit_id=_decode_text(unit_payload["unit_id"]),
        unit_fingerprint=_decode_text(unit_payload["unit_fingerprint"]),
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
        dispatch_at=dispatch_at,
    )
    request_payload_text = _canonical_dumps(
        _request_payload_values(request_semantics)
    )
    provider_request_fingerprint = sha256_hex(request_payload_text)
    provider_idempotency_key = _derive_provider_idempotency_key(
        binding_fingerprint=binding.binding_fingerprint,
        spawn_attempt_id=request_semantics.spawn_attempt_id,
        spawn_attempt_fingerprint=(
            request_semantics.spawn_attempt_fingerprint
        ),
        spawn_attempt_idempotency_key=(
            request_semantics.spawn_attempt_idempotency_key
        ),
        unit_id=request_semantics.unit_id,
        unit_fingerprint=request_semantics.unit_fingerprint,
    )
    request = SidecarSpawnProviderRequest(
        request_contract_version=_decode_int(
            payload["request_contract_version"]
        ),
        binding=binding,
        spawn_attempt_id=request_semantics.spawn_attempt_id,
        spawn_attempt_fingerprint=(
            request_semantics.spawn_attempt_fingerprint
        ),
        spawn_attempt_idempotency_key=(
            request_semantics.spawn_attempt_idempotency_key
        ),
        spawn_attempt_state=request_semantics.spawn_attempt_state,
        spawn_attempt_ordinal=request_semantics.spawn_attempt_ordinal,
        authorized_attempt_count=(
            request_semantics.authorized_attempt_count
        ),
        spawn_requested_at=request_semantics.spawn_requested_at,
        spawn_recorded_at=request_semantics.spawn_recorded_at,
        occurrence_id=request_semantics.occurrence_id,
        parent_job_identity=request_semantics.parent_job_identity,
        parent_job_fingerprint=request_semantics.parent_job_fingerprint,
        spawn_intent_checkpoint_id=(
            request_semantics.spawn_intent_checkpoint_id
        ),
        spawn_intent_fingerprint=(
            request_semantics.spawn_intent_fingerprint
        ),
        spawn_intent_operation_key=(
            request_semantics.spawn_intent_operation_key
        ),
        spawn_intent_idempotency_key=(
            request_semantics.spawn_intent_idempotency_key
        ),
        descriptor_contract_version=(
            request_semantics.descriptor_contract_version
        ),
        descriptor_id=request_semantics.descriptor_id,
        descriptor_fingerprint=(
            request_semantics.descriptor_fingerprint
        ),
        descriptor_unit_count=request_semantics.descriptor_unit_count,
        unit_ordinal=request_semantics.unit_ordinal,
        work_item_ordinal=request_semantics.work_item_ordinal,
        task_ordinal=request_semantics.task_ordinal,
        unit_id=request_semantics.unit_id,
        unit_fingerprint=request_semantics.unit_fingerprint,
        work_item_id=request_semantics.work_item_id,
        work_item_semantic_sha256=(
            request_semantics.work_item_semantic_sha256
        ),
        task_id=request_semantics.task_id,
        task_spec_sha256=request_semantics.task_spec_sha256,
        route_id=request_semantics.route_id,
        route_fingerprint=request_semantics.route_fingerprint,
        blind_packet_id=request_semantics.blind_packet_id,
        blind_packet_sha256=request_semantics.blind_packet_sha256,
        outputs=request_semantics.outputs,
        dispatch_at=request_semantics.dispatch_at,
        provider_request_fingerprint=provider_request_fingerprint,
        provider_request_id=_derive_provider_request_id(
            provider_request_fingerprint=provider_request_fingerprint,
            provider_idempotency_key=provider_idempotency_key,
        ),
        provider_idempotency_key=provider_idempotency_key,
    )
    # Canonical spelling: the reconstructed request must re-encode to
    # the exact nested payload text the authorization payload carried.
    if _canonical_dumps(_request_payload(request)) != request_payload_text:
        raise ValueError("provider request payload is not canonical")
    return request


def _decode_binding_payload(payload: Any) -> SidecarSpawnProviderBinding:
    if type(payload) is not dict or set(payload) != _BINDING_KEYS:
        raise ValueError("provider binding has an unknown field set")
    binding = SidecarSpawnProviderBinding(
        contract_version=_decode_int(payload["contract_version"]),
        provider_id=_decode_text(payload["provider_id"]),
        adapter_id=_decode_text(payload["adapter_id"]),
        binding_fingerprint=sidecar_spawn_provider_binding_fingerprint(
            provider_id=_decode_text(payload["provider_id"]),
            adapter_id=_decode_text(payload["adapter_id"]),
        ),
    )
    return binding


def _decode_parent_identity(payload: Any) -> JobIdentity:
    if type(payload) is not dict or set(payload) != _PARENT_IDENTITY_KEYS:
        raise ValueError("parent job identity has an unknown field set")
    return JobIdentity(
        job_id=_decode_text(payload["job_id"]),
        job_type=_decode_text(payload["job_type"]),
        subject_type=JobSubjectType(_decode_text(payload["subject_type"])),
        subject_id=_decode_text(payload["subject_id"]),
        idempotency_key=_decode_text(payload["idempotency_key"]),
    )


def _decode_outcome_payload(raw: str) -> SidecarSpawnProviderOutcome:
    if type(raw) is not str:
        raise ValueError("payload must be text")
    if len(raw.encode("utf-8")) > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES:
        raise ValueError("payload exceeds the fixed byte bound")
    payload = json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_non_finite,
    )
    _validate_container_bounds(payload)
    if type(payload) is not dict or set(payload) != _OUTCOME_KEYS:
        raise ValueError("payload has an unknown field set")
    if payload["$schema"] != SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA:
        raise ValueError("payload carries an unknown schema tag")
    if _decode_int(payload["outcome_schema_version"]) != (
        SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION
    ):
        raise ValueError("unknown provider outcome schema version")
    authorization_payload = payload["authorization"]
    if type(authorization_payload) is not dict or set(
        authorization_payload
    ) != _OUTCOME_AUTHORIZATION_KEYS:
        raise ValueError("outcome authorization has an unknown field set")
    attempt_payload = payload["spawn_attempt"]
    if type(attempt_payload) is not dict or set(attempt_payload) != (
        _OUTCOME_ATTEMPT_KEYS
    ):
        raise ValueError("outcome spawn attempt has an unknown field set")
    intent_payload = payload["spawn_intent"]
    if type(intent_payload) is not dict or set(intent_payload) != (
        _OUTCOME_INTENT_KEYS
    ):
        raise ValueError("outcome spawn intent has an unknown field set")
    descriptor_payload = payload["spawn_descriptor"]
    if type(descriptor_payload) is not dict or set(descriptor_payload) != (
        _OUTCOME_DESCRIPTOR_KEYS
    ):
        raise ValueError("outcome spawn descriptor has an unknown field set")
    unit_payload = payload["selected_unit"]
    if type(unit_payload) is not dict or set(unit_payload) != (
        _OUTCOME_UNIT_KEYS
    ):
        raise ValueError("outcome selected unit has an unknown field set")
    provider_request_payload = payload["provider_request"]
    if type(provider_request_payload) is not dict or set(
        provider_request_payload
    ) != _OUTCOME_PROVIDER_REQUEST_KEYS:
        raise ValueError("outcome provider request has an unknown field set")
    unknown_reason_payload = payload["unknown_reason"]
    if unknown_reason_payload is not None:
        unknown_reason_payload = SidecarSpawnUnknownReason(
            _decode_text(unknown_reason_payload)
        )
    external_handle_payload = payload["external_handle"]
    if external_handle_payload is not None:
        external_handle_payload = _decode_text(external_handle_payload)
    observed_at_text = _decode_text(payload["observed_at"])
    observed_at = parse_exact_utc("observed_at", observed_at_text)
    if format_utc(observed_at) != observed_at_text:
        raise ValueError("observed_at is not canonical")
    outcome_fingerprint = sha256_hex(raw)
    semantics = SimpleNamespace(
        authorization_id=_decode_text(
            authorization_payload["authorization_id"]
        ),
        authorization_fingerprint=_decode_text(
            authorization_payload["authorization_fingerprint"]
        ),
        spawn_attempt_id=_decode_text(attempt_payload["attempt_id"]),
        spawn_attempt_fingerprint=_decode_text(
            attempt_payload["request_fingerprint"]
        ),
        spawn_attempt_idempotency_key=_decode_text(
            attempt_payload["idempotency_key"]
        ),
        occurrence_id=_decode_text(payload["occurrence_id"]),
        parent_job_identity=_decode_parent_identity(
            payload["parent_job_identity"]
        ),
        parent_job_fingerprint=_decode_text(
            payload["parent_job_fingerprint"]
        ),
        spawn_intent_checkpoint_id=_decode_text(
            intent_payload["checkpoint_id"]
        ),
        spawn_intent_fingerprint=_decode_text(intent_payload["fingerprint"]),
        descriptor_id=_decode_text(descriptor_payload["descriptor_id"]),
        descriptor_fingerprint=_decode_text(
            descriptor_payload["descriptor_fingerprint"]
        ),
        unit_id=_decode_text(unit_payload["unit_id"]),
        unit_fingerprint=_decode_text(unit_payload["unit_fingerprint"]),
        provider_binding=_decode_binding_payload(
            payload["provider_binding"]
        ),
        provider_request_id=_decode_text(
            provider_request_payload["request_id"]
        ),
        provider_request_fingerprint=_decode_text(
            provider_request_payload["request_fingerprint"]
        ),
        provider_idempotency_key=_decode_text(
            provider_request_payload["idempotency_key"]
        ),
        state=_decode_text(payload["state"]),
        unknown_reason=unknown_reason_payload,
        external_handle=external_handle_payload,
        observed_at=observed_at,
    )
    outcome = SidecarSpawnProviderOutcome(
        outcome_schema_version=_decode_int(
            payload["outcome_schema_version"]
        ),
        authorization_id=semantics.authorization_id,
        authorization_fingerprint=semantics.authorization_fingerprint,
        spawn_attempt_id=semantics.spawn_attempt_id,
        spawn_attempt_fingerprint=semantics.spawn_attempt_fingerprint,
        spawn_attempt_idempotency_key=(
            semantics.spawn_attempt_idempotency_key
        ),
        occurrence_id=semantics.occurrence_id,
        parent_job_identity=semantics.parent_job_identity,
        parent_job_fingerprint=semantics.parent_job_fingerprint,
        spawn_intent_checkpoint_id=semantics.spawn_intent_checkpoint_id,
        spawn_intent_fingerprint=semantics.spawn_intent_fingerprint,
        descriptor_id=semantics.descriptor_id,
        descriptor_fingerprint=semantics.descriptor_fingerprint,
        unit_id=semantics.unit_id,
        unit_fingerprint=semantics.unit_fingerprint,
        provider_binding=semantics.provider_binding,
        provider_request_id=semantics.provider_request_id,
        provider_request_fingerprint=(
            semantics.provider_request_fingerprint
        ),
        provider_idempotency_key=semantics.provider_idempotency_key,
        state=semantics.state,
        unknown_reason=semantics.unknown_reason,
        external_handle=semantics.external_handle,
        observed_at=semantics.observed_at,
        outcome_fingerprint=outcome_fingerprint,
        outcome_id=_derive_outcome_id(
            authorization_id=semantics.authorization_id,
            provider_idempotency_key=semantics.provider_idempotency_key,
            outcome_fingerprint=outcome_fingerprint,
        ),
    )
    if sidecar_spawn_provider_outcome_payload_json(outcome) != raw:
        raise ValueError("provider outcome payload is not canonical")
    return outcome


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
                output_schema_sha256=_decode_text(
                    item["output_schema_sha256"]
                ),
            )
        )
    return tuple(outputs)


# -- payload and identity derivations --------------------------------------------


def _request_payload(request: SidecarSpawnProviderRequest) -> dict:
    """The canonical payload of one already constructed request."""

    return _request_payload_values(request)


def _request_payload_values(values: Any) -> dict:
    """The single-sourced canonical provider-request payload.

    Covers every request semantic except the derived fingerprint, id,
    and idempotency key; ordered arrays preserve the exact output
    order. Called by the constructor's re-derivation, the pure builder,
    the authorization payload encoder, and the strict decoders over the
    same fields, so the four can never drift.
    """

    identity = values.parent_job_identity
    return {
        "$schema": SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA,
        "request_contract_version": values.request_contract_version,
        "provider_binding": _binding_payload(values.binding),
        "spawn_attempt": {
            "attempt_id": values.spawn_attempt_id,
            "request_fingerprint": values.spawn_attempt_fingerprint,
            "idempotency_key": values.spawn_attempt_idempotency_key,
            "state": values.spawn_attempt_state,
            "attempt_ordinal": values.spawn_attempt_ordinal,
            "authorized_attempt_count": values.authorized_attempt_count,
            "requested_at": format_utc(values.spawn_requested_at),
            "recorded_at": format_utc(values.spawn_recorded_at),
        },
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
        "dispatch_at": format_utc(values.dispatch_at),
    }


def _binding_payload(binding: SidecarSpawnProviderBinding) -> dict:
    return {
        "contract_version": binding.contract_version,
        "provider_id": binding.provider_id,
        "adapter_id": binding.adapter_id,
    }


def _authorization_payload(
    authorization: SidecarSpawnProviderAttempt,
) -> dict:
    """The canonical payload of one already constructed authorization."""

    return _authorization_payload_values(authorization.provider_request)


def _authorization_payload_values(
    provider_request: SidecarSpawnProviderRequest,
) -> dict:
    """The single-sourced canonical authorization payload."""

    return {
        "$schema": SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA,
        "authorization_schema_version": (
            SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA_VERSION
        ),
        "provider_request": _request_payload(provider_request),
    }


def _outcome_payload(outcome: SidecarSpawnProviderOutcome) -> dict:
    """The canonical payload of one already constructed outcome."""

    return _outcome_payload_values(outcome)


def _outcome_payload_values(values: Any) -> dict:
    """The single-sourced canonical outcome payload.

    Covers the complete immutable outcome semantics; the store-observed
    ``recorded_at`` is deliberately absent. Called by the constructor's
    re-derivation, the pure builder, the payload encoder, and the
    strict decoder over the same fields, so the four can never drift.
    """

    identity = values.parent_job_identity
    return {
        "$schema": SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA,
        "outcome_schema_version": values.outcome_schema_version,
        "authorization": {
            "authorization_id": values.authorization_id,
            "authorization_fingerprint": values.authorization_fingerprint,
        },
        "spawn_attempt": {
            "attempt_id": values.spawn_attempt_id,
            "request_fingerprint": values.spawn_attempt_fingerprint,
            "idempotency_key": values.spawn_attempt_idempotency_key,
        },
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
        },
        "spawn_descriptor": {
            "descriptor_id": values.descriptor_id,
            "descriptor_fingerprint": values.descriptor_fingerprint,
        },
        "selected_unit": {
            "unit_id": values.unit_id,
            "unit_fingerprint": values.unit_fingerprint,
        },
        "provider_binding": _binding_payload(values.provider_binding),
        "provider_request": {
            "request_id": values.provider_request_id,
            "request_fingerprint": values.provider_request_fingerprint,
            "idempotency_key": values.provider_idempotency_key,
        },
        "state": values.state,
        "unknown_reason": (
            None
            if values.unknown_reason is None
            else values.unknown_reason.value
        ),
        "external_handle": values.external_handle,
        "observed_at": format_utc(values.observed_at),
    }


def _derive_provider_idempotency_key(
    *,
    binding_fingerprint: str,
    spawn_attempt_id: str,
    spawn_attempt_fingerprint: str,
    spawn_attempt_idempotency_key: str,
    unit_id: str,
    unit_fingerprint: str,
) -> str:
    """Derive the opaque provider idempotency key.

    SHA-256 over a domain-separated canonical tuple of the provider
    binding fingerprint, the exact c4b1 attempt identity (id, request
    fingerprint, and idempotency key), the selected unit id and
    fingerprint, and the fixed provider-attempt ordinal 1. The claim
    token, current owner, lease, dispatch time, and every other mutable
    operational dimension are deliberately absent so every replay
    addresses the same possible remote effect.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_SCHEMA,
        "provider_binding_fingerprint": binding_fingerprint,
        "spawn_attempt": {
            "attempt_id": spawn_attempt_id,
            "request_fingerprint": spawn_attempt_fingerprint,
            "idempotency_key": spawn_attempt_idempotency_key,
        },
        "selected_unit": {
            "unit_id": unit_id,
            "unit_fingerprint": unit_fingerprint,
        },
        "provider_attempt_ordinal": SIDECAR_SPAWN_PROVIDER_ATTEMPT_ORDINAL,
    }
    return SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


def _derive_provider_request_id(
    *,
    provider_request_fingerprint: str,
    provider_idempotency_key: str,
) -> str:
    """Derive the opaque provider-request id under its own schema."""

    payload = {
        "$schema": SIDECAR_SPAWN_PROVIDER_REQUEST_ID_SCHEMA,
        "provider_request_fingerprint": provider_request_fingerprint,
        "provider_idempotency_key": provider_idempotency_key,
    }
    return SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


def _derive_authorization_id(
    *,
    provider_request_id: str,
    provider_idempotency_key: str,
    authorization_fingerprint: str,
) -> str:
    """Derive the opaque authorization id under its own schema."""

    payload = {
        "$schema": SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_SCHEMA,
        "provider_request_id": provider_request_id,
        "provider_idempotency_key": provider_idempotency_key,
        "authorization_fingerprint": authorization_fingerprint,
    }
    return SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


def _derive_outcome_id(
    *,
    authorization_id: str,
    provider_idempotency_key: str,
    outcome_fingerprint: str,
) -> str:
    """Derive the opaque outcome id under its own schema."""

    payload = {
        "$schema": SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_SCHEMA,
        "authorization_id": authorization_id,
        "provider_idempotency_key": provider_idempotency_key,
        "outcome_fingerprint": outcome_fingerprint,
    }
    return SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX + sha256_hex(
        _canonical_dumps(payload)
    )


# -- the module-private one-object command capabilities -------------------------


class _CommandMintToken:
    """Module-private construction token for the command capabilities."""

    __slots__ = ()


_COMMAND_MINT_TOKEN = _CommandMintToken()

_COMMAND_SEAL_SCHEMA = "v3.daily-review-sidecar.spawn-provider.command.v1"

_COMMAND_REPR_TEXT = "<private sidecar spawn-provider command>"

_COMMAND_DIRECT_TEXT = (
    "the spawn-provider persistence command is created only by the "
    "module-private mint of the persistence contract"
)

_COMMAND_NOT_GENUINE_TEXT = (
    "the supplied value is not an exact minted sidecar spawn-provider "
    "command carrying one complete semantic value"
)

_COMMAND_CAPABILITY_BIND_TEXT = (
    "the command capability is bound to exactly one minted command; a "
    "copied or reused capability cannot mint a second command"
)

_COMMAND_COPY_FORBIDDEN_TEXT = (
    "a spawn-provider command is one single minted object; no shallow "
    "copy or deep copy can produce a second one"
)

_COMMAND_NOT_SERIALIZABLE_TEXT = (
    "the spawn-provider command is not serializable; a minted command "
    "cannot be reconstructed as a second object"
)


class _CommandCapability:
    """Module-private one-object capability of one minted command.

    Created only by the module-private mint's token, and bound —
    exactly once, at the genuine construction — to the one original
    command object it authorizes: the first ``_bind_command`` claim
    wins, rebinding to any other object rejects with the one fixed
    secret-safe bind text, and validation later proves object identity
    through ``is_bound_to``. Because the binding is identity, not any
    copied value, an exact-class clone that copies every slot — this
    capability included — still fails validation. Immutable,
    non-serializable, never rendered; like every authority boundary
    here not a sandbox against reflection.
    """

    __slots__ = ("_command",)

    def __init__(self, token: _CommandMintToken) -> None:
        if token is not _COMMAND_MINT_TOKEN:
            _reject(_COMMAND_DIRECT_TEXT)
        object.__setattr__(self, "_command", None)

    def _bind_command(self, command: object) -> None:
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


class _SidecarSpawnProviderAttemptCommand:
    """Module-private one-object pre-call authorization command.

    Minted only by :func:`_mint_spawn_provider_attempt_command` over
    one already validated complete provider request, the exact positive
    current parent attempt count, and the transaction fencing claim
    token, and bound to exactly that one original object: construction
    requires the module-private token, the module-private one-object
    capability is created and bound — exactly once — to this original
    command, and the repository's pre-SQL validation rechecks that
    object identity plus the complete semantics, so an exact-class
    clone that copies every slot, a reused or copied capability, a
    direct construction, a subclass, and a duck type all reject before
    any transaction opens. The claim token is excluded from ``repr``
    and never persisted, fingerprinted, returned, or rendered; the
    identity pin holds the very same token object, so tamper evidence
    for it is object identity, while a domain-separated seal over the
    request's own content-addressed fingerprints catches a reflectively
    swapped request.
    """

    __slots__ = (
        "_request",
        "_expected_attempt_count",
        "_claim_token",
        "_token_pin",
        "_seal",
        "_capability",
    )

    def __init__(
        self,
        token: _CommandMintToken,
        *,
        provider_request: SidecarSpawnProviderRequest,
        expected_attempt_count: int,
        claim_token: str,
    ) -> None:
        if token is not _COMMAND_MINT_TOKEN:
            _reject(_COMMAND_DIRECT_TEXT)
        object.__setattr__(self, "_request", provider_request)
        object.__setattr__(self, "_expected_attempt_count", expected_attempt_count)
        object.__setattr__(self, "_claim_token", claim_token)
        object.__setattr__(self, "_token_pin", claim_token)
        object.__setattr__(
            self,
            "_seal",
            _command_seal(
                provider_request,
                expected_attempt_count=expected_attempt_count,
            ),
        )
        capability = _CommandCapability(token)
        object.__setattr__(self, "_capability", capability)
        capability._bind_command(self)

    @property
    def provider_request(self) -> SidecarSpawnProviderRequest:
        """The one complete semantic provider request."""

        return self._request

    @property
    def expected_attempt_count(self) -> int:
        """The exact current parent attempt count this begin fences."""

        return self._expected_attempt_count

    @property
    def claim_token(self) -> str:
        """The transaction fencing token; never rendered or persisted."""

        return self._claim_token

    def is_bound_original(self) -> bool:
        """Whether this exact object is the one the capability binds.

        The seal is recomputed over the object's current provider
        request semantics *and its current expected attempt count*, so
        a reflectively swapped request or a structurally injected
        attempt-count replacement — either one made through
        ``object.__setattr__`` past the ordinary mutation boundary —
        breaks the seal here and the repository's pre-SQL validation
        rejects the command. The claim token stays out of every
        fingerprint; its tamper evidence remains the identity pin.
        """

        return (
            type(self._capability) is _CommandCapability
            and self._capability.is_bound_to(self)
            and self._seal
            == _command_seal(
                self._request,
                expected_attempt_count=self._expected_attempt_count,
            )
            and self._claim_token is self._token_pin
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the spawn-provider command is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the spawn-provider command is immutable")

    def __copy__(self) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_COMMAND_NOT_SERIALIZABLE_TEXT)

    def __repr__(self) -> str:
        return _COMMAND_REPR_TEXT


class _SidecarSpawnProviderOutcomeCommand:
    """Module-private one-object outcome-append command.

    Minted only by :func:`_mint_spawn_provider_outcome_command` over
    one already validated complete outcome value and bound to exactly
    that one original object, with the same one-object capability,
    seal, copy, serialization, and mutation defenses as the begin
    command. It carries no claim token: the outcome append owns no
    lease and fences nothing — the immutable authorization row already
    fenced the one provider call this outcome records.
    """

    __slots__ = ("_outcome", "_seal", "_capability")

    def __init__(
        self,
        token: _CommandMintToken,
        *,
        outcome: SidecarSpawnProviderOutcome,
    ) -> None:
        if token is not _COMMAND_MINT_TOKEN:
            _reject(_COMMAND_DIRECT_TEXT)
        object.__setattr__(self, "_outcome", outcome)
        object.__setattr__(self, "_seal", _outcome_command_seal(outcome))
        capability = _CommandCapability(token)
        object.__setattr__(self, "_capability", capability)
        capability._bind_command(self)

    @property
    def outcome(self) -> SidecarSpawnProviderOutcome:
        """The one complete semantic outcome value."""

        return self._outcome

    def is_bound_original(self) -> bool:
        """Whether this exact object is the one the capability binds."""

        return (
            type(self._capability) is _CommandCapability
            and self._capability.is_bound_to(self)
            and self._seal == _outcome_command_seal(self._outcome)
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the spawn-provider command is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the spawn-provider command is immutable")

    def __copy__(self) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_COMMAND_NOT_SERIALIZABLE_TEXT)

    def __repr__(self) -> str:
        return _COMMAND_REPR_TEXT


def _mint_spawn_provider_attempt_command(
    *,
    provider_request: SidecarSpawnProviderRequest,
    expected_attempt_count: int,
    claim_token: str,
) -> _SidecarSpawnProviderAttemptCommand:
    """Mint the one pre-call authorization command.

    The only construction path: the provider request must be the exact
    pure value class re-proven through its complete frozen invariants,
    the expected attempt count a positive integer, and the claim token
    bounded non-empty text. The application service calls this after
    its one strict c4b1 equality read; a bare caller-assembled command
    cannot exist because the token never leaves this module.
    """

    _validate_provider_request_value(provider_request)
    _require_positive_int("expected_attempt_count", expected_attempt_count)
    _require_text("claim_token", claim_token)
    return _SidecarSpawnProviderAttemptCommand(
        _COMMAND_MINT_TOKEN,
        provider_request=provider_request,
        expected_attempt_count=expected_attempt_count,
        claim_token=claim_token,
    )


def _mint_spawn_provider_outcome_command(
    *,
    outcome: SidecarSpawnProviderOutcome,
) -> _SidecarSpawnProviderOutcomeCommand:
    """Mint the one outcome-append command over one validated outcome."""

    _validate_outcome_value(outcome)
    return _SidecarSpawnProviderOutcomeCommand(
        _COMMAND_MINT_TOKEN,
        outcome=outcome,
    )


def _validate_spawn_provider_attempt_command(command: object) -> None:
    """Revalidate the exact begin command capability before any SQL."""

    if type(command) is not _SidecarSpawnProviderAttemptCommand:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        _require_text("claim_token", command.claim_token)
        _require_positive_int(
            "expected_attempt_count", command.expected_attempt_count
        )
        if not command.is_bound_original():
            raise ValueError("the command is not the bound original object")
        SidecarSpawnProviderRequest.__post_init__(
            command.provider_request
        )
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


def _validate_spawn_provider_outcome_command(command: object) -> None:
    """Revalidate the exact outcome command capability before any SQL."""

    if type(command) is not _SidecarSpawnProviderOutcomeCommand:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        if not command.is_bound_original():
            raise ValueError("the command is not the bound original object")
        SidecarSpawnProviderOutcome.__post_init__(command.outcome)
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


def _command_seal(
    request: SidecarSpawnProviderRequest,
    *,
    expected_attempt_count: int,
) -> str:
    """The domain-separated tamper-evidence seal of one begin command.

    SHA-256 over a versioned canonical tuple of the request's own
    content-addressed fingerprint, its provider idempotency key, and
    the exact expected attempt count the command fences: swapping any
    one of them through any path breaks the seal the mint froze. The
    fencing claim token is deliberately absent because it is never
    fingerprinted — its tamper evidence is the mint's identity pin.
    """

    payload = {
        "$schema": _COMMAND_SEAL_SCHEMA,
        "provider_request_fingerprint": request.provider_request_fingerprint,
        "provider_idempotency_key": request.provider_idempotency_key,
        "expected_attempt_count": expected_attempt_count,
    }
    return sha256_hex(_canonical_dumps(payload))


def _outcome_command_seal(outcome: SidecarSpawnProviderOutcome) -> str:
    """The domain-separated tamper-evidence seal of one outcome command."""

    payload = {
        "$schema": _COMMAND_SEAL_SCHEMA,
        "outcome_fingerprint": outcome.outcome_fingerprint,
        "authorization_fingerprint": outcome.authorization_fingerprint,
    }
    return sha256_hex(_canonical_dumps(payload))


def _validate_provider_request_value(
    request: SidecarSpawnProviderRequest,
) -> None:
    """Re-prove one provider request through its single source of truth."""

    if type(request) is not SidecarSpawnProviderRequest:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        SidecarSpawnProviderRequest.__post_init__(request)
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


def _validate_outcome_value(outcome: SidecarSpawnProviderOutcome) -> None:
    """Re-prove one outcome through its single source of truth."""

    if type(outcome) is not SidecarSpawnProviderOutcome:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        SidecarSpawnProviderOutcome.__post_init__(outcome)
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


# -- the fresh grant and its one-object dispatch capability ----------------------


class _GrantMintToken:
    """Module-private construction token for the fresh grant."""

    __slots__ = ()


_GRANT_MINT_TOKEN = _GrantMintToken()

_GRANT_SEAL_SCHEMA = "v3.daily-review-sidecar.spawn-provider.grant.v1"

_GRANT_REPR_TEXT = "<fresh sidecar spawn-provider authorization grant>"

_GRANT_DIRECT_TEXT = (
    "a fresh spawn-provider authorization grant is minted only by the "
    "repository after one fresh authorization row commits"
)

_DISPATCH_BIND_TEXT = (
    "the dispatch capability is bound to exactly one fresh grant and "
    "one exact provider request; a copied, reused, or rebound "
    "capability cannot dispatch"
)

_DISPATCH_REUSED_TEXT = (
    "the one dispatch capability was already consumed; a fresh "
    "authorization grants exactly one provider call"
)

_DISPATCH_CONSUME_TEXT = (
    "the supplied value is not the one exact fresh spawn-provider "
    "grant carrying the exact provider request the dispatch capability "
    "bound"
)

_GRANT_COPY_FORBIDDEN_TEXT = (
    "a fresh spawn-provider grant is one single minted object; no "
    "shallow copy or deep copy can produce a second one"
)

_GRANT_NOT_SERIALIZABLE_TEXT = (
    "the fresh spawn-provider grant is not serializable; a minted "
    "grant cannot be reconstructed as a second object"
)


class _SidecarSpawnProviderDispatch:
    """Module-private one-object dispatch capability (V3-04V3c4b2).

    Created only by the grant mint's token, and bound — exactly once,
    at the genuine construction — to the one original grant object and
    the one exact provider request *object*: the first ``_bind_grant``
    claim wins, rebinding to any other object or request rejects with
    the one fixed secret-safe bind text, and the single ``_consume``
    proves grant identity plus request object identity before flipping
    its one-use marker — a second consume of any capability rejects
    with the one fixed secret-safe reuse text. Because the binding is
    object identity, not any copied value, an exact-class clone or a
    directly reconstructed equal request can never consume the dispatch
    even though it compares equal; only the one original request object
    the mint bound can. Immutable under ordinary supported Python
    operations, non-serializable, never rendered, and like every
    authority boundary here not a sandbox against reflection.
    """

    __slots__ = ("_grant", "_request", "_consumed")

    def __init__(self, token: _GrantMintToken) -> None:
        if token is not _GRANT_MINT_TOKEN:
            _reject(_GRANT_DIRECT_TEXT)
        object.__setattr__(self, "_grant", None)
        object.__setattr__(self, "_request", None)
        object.__setattr__(self, "_consumed", False)

    def _bind_grant(
        self,
        grant: SidecarSpawnProviderAttemptGrant,
        provider_request: SidecarSpawnProviderRequest,
    ) -> None:
        """Claim this capability for exactly one genuine grant."""

        bound = self._grant
        if bound is None:
            object.__setattr__(self, "_grant", grant)
            object.__setattr__(self, "_request", provider_request)
        elif bound is not grant or self._request is not provider_request:
            _reject(_DISPATCH_BIND_TEXT)

    def _consume(
        self,
        grant: SidecarSpawnProviderAttemptGrant,
        provider_request: SidecarSpawnProviderRequest,
    ) -> None:
        """Consume the one dispatch exactly once for the bound pair.

        Requires the exact same request object the mint bound — never
        an equal value — so a directly reconstructed exact-class equal
        request cannot spend another invocation's dispatch.
        """

        if self._consumed:
            _reject(_DISPATCH_REUSED_TEXT)
        if (
            self._grant is not grant
            or type(provider_request) is not SidecarSpawnProviderRequest
            or self._request is not provider_request
        ):
            _reject(_DISPATCH_BIND_TEXT)
        object.__setattr__(self, "_consumed", True)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_DISPATCH_BIND_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_DISPATCH_BIND_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_GRANT_NOT_SERIALIZABLE_TEXT)


class SidecarSpawnProviderAttemptGrant:
    """The one fresh-insert authority-bearing result; fail-closed.

    Minted only by :func:`_mint_spawn_provider_attempt_grant` after
    exactly one fresh authorization row committed, over the strictly
    decoded committed record and the exact provider request that row
    authorizes: construction requires the module-private token, and
    the module-private one-object dispatch capability is created and
    bound — exactly once — to this original grant and that exact
    request, so an exact-class clone that copies every slot, a reused
    or copied capability, a direct construction, a subclass, and a
    duck type all reject at the dispatch consume, and the application
    can call the provider only through
    :func:`_consume_spawn_provider_attempt_dispatch`. The grant is
    immutable, repr-safe, non-serializable, and copy-rejecting; it is
    never persisted, and a replayed authorization is returned as the
    plain record without any grant.
    """

    __slots__ = ("_record", "_capability", "_seal")

    def __init__(
        self,
        token: _GrantMintToken,
        *,
        record: SidecarSpawnProviderAttemptRecord,
        provider_request: SidecarSpawnProviderRequest,
    ) -> None:
        if token is not _GRANT_MINT_TOKEN:
            _reject(_GRANT_DIRECT_TEXT)
        object.__setattr__(self, "_record", record)
        object.__setattr__(self, "_seal", _grant_seal(record))
        capability = _SidecarSpawnProviderDispatch(token)
        object.__setattr__(self, "_capability", capability)
        capability._bind_grant(self, provider_request)

    @property
    def record(self) -> SidecarSpawnProviderAttemptRecord:
        """The one committed authorization record this grant proves."""

        return self._record

    def is_bound_original(self) -> bool:
        """Whether this exact object is the one the capability binds."""

        return (
            type(self._capability) is _SidecarSpawnProviderDispatch
            and self._seal == _grant_seal(self._record)
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_DISPATCH_BIND_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_DISPATCH_BIND_TEXT)

    def __copy__(self) -> NoReturn:
        _reject(_GRANT_COPY_FORBIDDEN_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_GRANT_COPY_FORBIDDEN_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_GRANT_NOT_SERIALIZABLE_TEXT)

    def __repr__(self) -> str:
        return _GRANT_REPR_TEXT


def _mint_spawn_provider_attempt_grant(
    *,
    record: SidecarSpawnProviderAttemptRecord,
    provider_request: SidecarSpawnProviderRequest,
) -> SidecarSpawnProviderAttemptGrant:
    """Mint the one fresh grant over one committed fresh record.

    The only construction path of the dispatch capability: the record
    must be the exact pure record class re-proven through its complete
    frozen invariants and carry the authorization of exactly the
    supplied provider request, which is itself re-proven through its
    complete invariants. Called only by the repository's fresh-insert
    path after the row committed; a bare caller-assembled grant cannot
    exist because the token never leaves this module.
    """

    if type(record) is not SidecarSpawnProviderAttemptRecord:
        _reject(_GRANT_DIRECT_TEXT)
    try:
        SidecarSpawnProviderAttemptRecord.__post_init__(record)
        if (
            record.authorization.provider_request != provider_request
            or type(provider_request) is not SidecarSpawnProviderRequest
        ):
            raise ValueError("the record does not bind the exact request")
        SidecarSpawnProviderRequest.__post_init__(provider_request)
    except Exception:
        _reject(_GRANT_DIRECT_TEXT)
    return SidecarSpawnProviderAttemptGrant(
        _GRANT_MINT_TOKEN,
        record=record,
        provider_request=provider_request,
    )


def _consume_spawn_provider_attempt_dispatch(
    grant: object,
    provider_request: SidecarSpawnProviderRequest,
) -> SidecarSpawnProviderAttemptRecord:
    """Consume the one dispatch; return the record it proves.

    The application's only path from a fresh authorization to the one
    provider call: the grant must be the exact minted class, still the
    bound original object, and the request the exact pure value the
    grant's decoded record proves (value equality) *and* the one exact
    request object the capability bound (object identity), and the
    consume is single-use — every second call, copied grant, cloned
    capability, replaced or merely equal reconstructed request, or duck
    type rejects with one of the fixed secret-safe texts before any
    provider call can proceed. Returns the committed authorization
    record the grant proves.
    """

    if type(grant) is not SidecarSpawnProviderAttemptGrant:
        _reject(_DISPATCH_CONSUME_TEXT)
    if (
        not grant.is_bound_original()
        or type(provider_request) is not SidecarSpawnProviderRequest
        or grant.record.authorization.provider_request != provider_request
    ):
        _reject(_DISPATCH_CONSUME_TEXT)
    # The capability's own consume requires the same request object it
    # bound and raises the one fixed secret-safe bind/reuse texts
    # directly: every text it can raise is already a frozen constant of
    # this module.
    grant._capability._consume(grant, provider_request)
    return grant.record


def _grant_seal(record: SidecarSpawnProviderAttemptRecord) -> str:
    """The domain-separated tamper-evidence seal of one grant."""

    payload = {
        "$schema": _GRANT_SEAL_SCHEMA,
        "authorization_fingerprint": (
            record.authorization.authorization_fingerprint
        ),
        "provider_request_fingerprint": (
            record.authorization.provider_request.provider_request_fingerprint
        ),
        "provider_idempotency_key": (
            record.authorization.provider_request.provider_idempotency_key
        ),
    }
    return sha256_hex(_canonical_dumps(payload))


# -- shared strict helpers ---------------------------------------------------------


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


def _validate_container_bounds(node: Any, depth: int = 1) -> None:
    """Reject hostile nesting depth and array length before reconstruction.

    One deterministic bounded walk over the freshly parsed payload:
    nesting deeper than the fixed documented bound and any array longer
    than the fixed documented bound reject here — before any key-set,
    leaf-type, or domain reconstruction runs — so neither the exact-
    shape decoder nor the parser's own recursion behavior decides those
    edges. The walk recurses only after proving the child stays within
    the depth bound, so it can never itself recurse unboundedly.
    """

    if depth > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_DEPTH:
        raise ValueError("payload nesting exceeds the fixed depth bound")
    if type(node) is list:
        if len(node) > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_LIST_LENGTH:
            raise ValueError(
                "payload arrays exceed the fixed length bound"
            )
        for item in node:
            _validate_container_bounds(item, depth + 1)
    elif type(node) is dict:
        for value in node.values():
            _validate_container_bounds(value, depth + 1)


def _reject_non_finite(value: str) -> NoReturn:
    raise ValueError("payload must not carry non-finite numbers")


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(
            "persisted daily_review_sidecar_spawn_provider row "
            f".{name} must be text"
        )
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(
            "persisted daily_review_sidecar_spawn_provider row "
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


def _require_canonical_text(name: str, value: str) -> None:
    """Require bounded canonical identifier text.

    Non-empty, within the identifier bound, free of surrounding
    whitespace, and free of every non-printable and line-breaking
    character: provider and adapter identities and external handles
    are canonical spellings, never arbitrary payload bags.
    """

    if (
        type(value) is not str
        or not value
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
        or value != value.strip()
        or any(
            not character.isprintable() or character in "\r\n\t"
            for character in value
        )
    ):
        _reject(f"{name} must be bounded canonical text")


def _require_canonical_handle(name: str, value: str | None) -> None:
    """Require one non-empty bounded canonical external handle."""

    if (
        type(value) is not str
        or not value
        or len(value) > SIDECAR_SPAWN_PROVIDER_EXTERNAL_HANDLE_MAX_LENGTH
        or value != value.strip()
        or any(
            not character.isprintable() or character in "\r\n\t"
            for character in value
        )
    ):
        _reject(
            f"{name} must be one non-empty bounded canonical external "
            "handle"
        )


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
        _reject(f"{name} must be a derived spawn-provider identity")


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
