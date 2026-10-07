"""Canonical V3-04V3c4b3a provider-neutral spawn reconciliation codec.

This module owns the deterministic value half of the c4b3a boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-07-v3-04v3c4b3a-provider-neutral-spawn-reconciliation-plan.md``
is authoritative; this docstring maps it to code): the additive immutable
provider-neutral :class:`SidecarSpawnProviderReconciliationBinding`
wrapping one exact unchanged c4b2 :class:`SidecarSpawnProviderBinding`
plus the one sole supported deterministic lookup contract, the immutable
content-addressed canonical
:class:`SidecarSpawnProviderReconciliationRequest` derived only from one
exact durable c4b2 authorization/outcome pair, the immutable
:class:`SidecarSpawnProviderReconciliationObservation` normalized
evidence fact with its :class:`SidecarSpawnProviderReconciliationObservationRecord`
read handoff, the strict fail-closed payload/row decoders bounded by one
fixed documented byte/depth/list bound plus the one frozen history-row
bound, the redundant-column helper, the pure pair-binding predicates, and
the module-private one-object append command capability with its
module-private mint.

Reconciliation asks only whether the exact provider/idempotency/request/
unit binding already authorized by c4b2 has a terminal provider
disposition. It is not a second spawn attempt and is not evidence that a
child task ran or succeeded: an ``accepted`` reconciliation proves only
that the same remote spawn request was accepted, a ``rejected``
reconciliation proves only that it was rejected, and neither proves
AgentResult validity, child execution, output publication, semantic
success, sequence-4 SPAWN completion, global completeness, or run GREEN.
Only an original c4b2 ``UNKNOWN`` outcome may ever be reconciled —
accepted and rejected originals are already terminal provider evidence —
so the canonical request freezes the original state as exactly
``unknown`` and an absent original external handle is expected. The sole
lookup value is the already-frozen c4b2 provider idempotency key under
the fixed ``provider_idempotency_key_v1`` lookup contract; no generic
URL, endpoint, query template, credential, metadata bag, or arbitrary
provider capability exists here.

Observation history is append-only truth: multiple nonterminal
``UNKNOWN`` observations may exist for one original outcome because a
future caller may invoke the bounded service again, exact same evidence
is exact replay, every row is immutable, and once a terminal observation
exists every different later observation is a typed conflict. External
handles are globally unique across the c4b2 outcome rows and these
observation rows; the repository transaction enforces the cross-table
rule. The closed ``SidecarSpawnProviderReconciliationUnknownReason``
vocabulary distinguishes the provider's own typed unknown, provider
absence, exception, typed timeout, typed cancellation, and malformed or
mismatched evidence; no source exception text, hostile return value,
message, transcript, path, URL, credential, or metadata bag is ever
persisted or rendered.

Decoding rejects anything the encoder would not have produced: payload
text beyond the fixed byte bound, JSON that does not parse, duplicate
keys at any level, unknown or missing keys at any level, non-finite
number spellings, booleans where integers are required, wrong leaf
types, arrays where objects are required and objects where arrays are
required, noncanonical timestamps, wrong enum/version/schema/state
values, blank or overlength identifiers, uppercase or short digests,
unknown unknown-reason or lookup-contract values, noncanonical external
handles, an original state other than ``unknown``, values the frozen
constructors reject, and — decisively — any spelling whose re-encoded
canonical payload is not the exact stored text. The reconstructed values
re-derive their own fingerprints and ids through construction, re-prove
the frozen c4a route/blind-packet/unit identity relations of the
embedded c4b1 semantics, and every redundant column must agree with the
semantics it summarizes; the repository additionally re-proves every
embedded binding against the strictly decoded durable c4b2 pair on every
write, replay, and read. Corrupt rows raise the typed secret-safe
corruption with value-bearing exception chaining suppressed. Nothing is
normalized, inferred, or repaired.

The append command capability is minted only by this module's private
mint over one already validated complete observation value; it is
immutable, repr-excluded, non-serializable, and copy-rejecting, and it
carries a module-private capability bound — exactly once, by object
identity — to the one original command object it authorizes, so an
exact-class clone with every slot copied, a reused or copied capability,
a direct construction, a subclass, and a duck type all reject in the
repository's pre-SQL revalidation. The module imports only the standard
library, public pure job/c4b1/c4b2 contracts, and the isolated V3
persistence error taxonomy; it performs no I/O, owns no transaction,
connection, transport, process, network, credential, scheduler, or
production authority, and mints no capability consumable by sequence-4
or any later phase.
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
    SidecarSpawnProviderReconciliationCorruption,
)
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    sha256_hex,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_ID_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
    sidecar_spawn_attempt_unit_fingerprint,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderBinding,
    SidecarSpawnProviderOutcomeRecord,
    sidecar_spawn_provider_binding_fingerprint,
)

#: The frozen reconciliation-binding contract version this family accepts.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_CONTRACT_VERSION = 1

#: Domain-separation tag of the canonical reconciliation-binding
#: fingerprint; the payload covers the complete embedded c4b2 binding and
#: the closed lookup contract.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation-binding"
    ".fingerprint.v1"
)

#: The frozen reconciliation-request contract version this family accepts.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_CONTRACT_VERSION = 1

#: Domain-separation tag of the canonical reconciliation-request payload;
#: the payload text is the one request fingerprint preimage.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation-request"
    ".semantic.v1"
)

#: Domain-separation tag of the canonical reconciliation-request identity.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation-request"
    ".identity.v1"
)

#: Opaque fixed prefix of every derived reconciliation-request id.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_PREFIX = "drssprr_"

#: The frozen observation schema version this family records.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION = 1

#: Domain-separation tag of the canonical observation payload; the
#: payload text is the one observation fingerprint preimage.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation-observation"
    ".semantic.v1"
)

#: Domain-separation tag of the canonical observation identity.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation-observation"
    ".identity.v1"
)

#: Opaque fixed prefix of every derived observation id.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_PREFIX = "drsspro_"

#: The closed observation state vocabulary of schema version 1.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE = "accepted"
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE = "rejected"
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE = "unknown"
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_STATES = frozenset(
    {
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    }
)

#: The one documented fixed byte bound of each canonical payload text.
#: Anything at or beyond this length is rejected before JSON parsing,
#: never truncated.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES = 32768

#: The one documented fixed maximum nesting depth of each canonical
#: payload. Hostile nesting beyond it is rejected by the bounded
#: container walk before any domain reconstruction, never by parser
#: recursion luck.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_DEPTH = 8

#: The one documented fixed maximum array length of each canonical
#: payload (the outputs list is the only legitimate array, and its bound
#: stays far below this).
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_LIST_LENGTH = 64

#: The fixed bound of every non-empty external handle.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_EXTERNAL_HANDLE_MAX_LENGTH = 256

#: The frozen maximum number of observation rows one authorization may
#: carry. The complete history is the only honest answer a bounded read
#: can return, so exceeding the bound is typed corruption that fails
#: closed — never a truncated prefix.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY = 8

_HEX_DIGITS = frozenset("0123456789abcdef")


class SidecarSpawnProviderReconciliationLookupContract(StrEnum):
    """The closed deterministic lookup contract of one reconciliation.

    The sole supported member names the exact frozen rule: the c4b3a
    query addresses the provider with the already-frozen c4b2 provider
    idempotency key of the one authorized request. No URL, endpoint,
    query template, credential, or arbitrary provider capability is ever
    part of this contract.
    """

    PROVIDER_IDEMPOTENCY_KEY_V1 = "provider_idempotency_key_v1"


class SidecarSpawnProviderReconciliationUnknownReason(StrEnum):
    """The closed containment reason vocabulary of one unknown
    observation.

    ``provider_unknown`` is the provider's own typed unknown decision,
    ``provider_absent`` the provider's typed absence answer, and every
    other member is the application's synthesized containment of an
    ambiguous provider event (exception, typed timeout, typed
    cancellation, malformed or mismatched evidence). No member is a
    retry decision, evidence of acceptance or rejection, or spawn
    authority, and no source exception text or hostile value is ever
    persisted or rendered beside one.
    """

    PROVIDER_UNKNOWN = "provider_unknown"
    PROVIDER_ABSENT = "provider_absent"
    PROVIDER_EXCEPTION = "provider_exception"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_CANCELLED = "provider_cancelled"
    PROVIDER_MALFORMED = "provider_malformed"


#: Frozen per-level key sets of the canonical payloads.
_BINDING_KEYS = frozenset(
    {"contract_version", "spawn_provider_binding", "lookup_contract"}
)
_EMBEDDED_BINDING_KEYS = frozenset(
    {"contract_version", "provider_id", "adapter_id"}
)
_REQUEST_KEYS = frozenset(
    {
        "$schema",
        "request_contract_version",
        "reconciliation_binding",
        "authorization",
        "original_outcome",
        "spawn_attempt",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "spawn_intent",
        "spawn_descriptor",
        "selected_unit",
        "provider_request",
    }
)
_REQUEST_AUTHORIZATION_KEYS = frozenset(
    {"authorization_id", "authorization_fingerprint", "dispatch_at"}
)
_REQUEST_ORIGINAL_OUTCOME_KEYS = frozenset(
    {"outcome_id", "outcome_fingerprint", "state", "observed_at"}
)
_REQUEST_ATTEMPT_KEYS = frozenset(
    {"attempt_id", "request_fingerprint", "idempotency_key"}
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
_REQUEST_PROVIDER_REQUEST_KEYS = frozenset(
    {"request_id", "request_fingerprint", "idempotency_key"}
)
_OBSERVATION_KEYS = frozenset(
    {
        "$schema",
        "observation_schema_version",
        "request",
        "state",
        "unknown_reason",
        "external_handle",
        "provider_observed_at",
    }
)

#: The redundant columns of one observation row the write path computes
#: from the validated payload and the read path recomputes and compares,
#: in INSERT order.
SIDECAR_SPAWN_PROVIDER_RECONCILIATION_COLUMNS: tuple[str, ...] = (
    "observation_id",
    "authorization_id",
    "original_outcome_id",
    "observation_schema_version",
    "state",
    "unknown_reason",
    "external_handle",
    "provider_idempotency_key",
    "spawn_attempt_id",
    "reconciliation_binding_fingerprint",
    "lookup_contract",
    "occurrence_id",
    "intent_checkpoint_id",
    "parent_job_id",
    "parent_job_fingerprint",
    "intent_fingerprint",
    "descriptor_id",
    "descriptor_fingerprint",
    "unit_id",
    "unit_fingerprint",
    "provider_request_id",
    "provider_observed_at",
)


# -- the frozen additive reconciliation binding -----------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderReconciliationBinding:
    """One immutable provider-neutral reconciliation capability identity.

    The closed binding contract version, the exact unchanged c4b2
    provider binding this reconciliation addresses, the one sole
    supported deterministic lookup contract, and the domain-separated
    fingerprint over that complete tuple. The value declares the exact
    lookup rule required before any reconciliation query is permitted;
    it names no concrete runtime, transport, process, network endpoint,
    credential, URL, or query template, and no registered production
    binding exists in this slice. The constructor re-runs every
    exact-class, enum-member, bounded text, and fingerprint
    re-derivation check, so a rebuilt value around a drifted embedded
    binding, a foreign lookup contract, or a copied fingerprint rejects.
    Pure data with zero authority: the binding alone declares a
    capability, it never grants a query.
    """

    contract_version: int
    spawn_provider_binding: SidecarSpawnProviderBinding
    lookup_contract: SidecarSpawnProviderReconciliationLookupContract
    binding_fingerprint: str

    def __post_init__(self) -> None:
        if (
            type(self.contract_version) is not int
            or self.contract_version
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_CONTRACT_VERSION
        ):
            _reject(
                "contract_version must be the exact provider "
                "reconciliation binding contract version"
            )
        if type(self.spawn_provider_binding) is not (
            SidecarSpawnProviderBinding
        ):
            _reject(
                "spawn_provider_binding must be a "
                "SidecarSpawnProviderBinding"
            )
        SidecarSpawnProviderBinding.__post_init__(self.spawn_provider_binding)
        if (
            type(self.lookup_contract)
            is not SidecarSpawnProviderReconciliationLookupContract
        ):
            _reject(
                "lookup_contract must be the one sole supported "
                "deterministic lookup contract member"
            )
        _require_hex64("binding_fingerprint", self.binding_fingerprint)
        if self.binding_fingerprint != (
            sidecar_spawn_provider_reconciliation_binding_fingerprint(
                spawn_provider_binding=self.spawn_provider_binding,
                lookup_contract=self.lookup_contract,
            )
        ):
            _reject(
                "binding_fingerprint must match the canonical provider "
                "reconciliation binding payload"
            )


def sidecar_spawn_provider_reconciliation_binding_fingerprint(
    *,
    spawn_provider_binding: SidecarSpawnProviderBinding,
    lookup_contract: SidecarSpawnProviderReconciliationLookupContract,
) -> str:
    """Recompute the canonical reconciliation-binding fingerprint."""

    payload = {
        "$schema": (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_FINGERPRINT_SCHEMA
        ),
        "contract_version": (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_CONTRACT_VERSION
        ),
        "spawn_provider_binding": {
            "contract_version": (
                spawn_provider_binding.contract_version
            ),
            "provider_id": spawn_provider_binding.provider_id,
            "adapter_id": spawn_provider_binding.adapter_id,
        },
        "lookup_contract": lookup_contract.value,
    }
    return sha256_hex(_canonical_dumps(payload))


def build_sidecar_spawn_provider_reconciliation_binding(
    *, spawn_provider_binding: SidecarSpawnProviderBinding
) -> SidecarSpawnProviderReconciliationBinding:
    """Derive the one complete reconciliation binding; copies nothing
    new.

    The single-sourced construction: the embedded c4b2 binding is
    re-proven through its own constructor and embedded unchanged, and
    the lookup contract is the one fixed member — never caller-supplied.
    """

    if type(spawn_provider_binding) is not SidecarSpawnProviderBinding:
        _reject("spawn_provider_binding must be a SidecarSpawnProviderBinding")
    SidecarSpawnProviderBinding.__post_init__(spawn_provider_binding)
    return SidecarSpawnProviderReconciliationBinding(
        contract_version=(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_CONTRACT_VERSION
        ),
        spawn_provider_binding=spawn_provider_binding,
        lookup_contract=(
            SidecarSpawnProviderReconciliationLookupContract
            .PROVIDER_IDEMPOTENCY_KEY_V1
        ),
        binding_fingerprint=(
            sidecar_spawn_provider_reconciliation_binding_fingerprint(
                spawn_provider_binding=spawn_provider_binding,
                lookup_contract=(
                    SidecarSpawnProviderReconciliationLookupContract
                    .PROVIDER_IDEMPOTENCY_KEY_V1
                ),
            )
        ),
    )


# -- the canonical reconciliation request ------------------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderReconciliationRequest:
    """One immutable content-addressed provider reconciliation request.

    The exact deterministic lookup request the c4b3a boundary derives
    from one strictly read durable c4b2 authorization/outcome pair plus
    the frozen reconciliation binding: the complete authorization
    identity and dispatch time, the complete original outcome identity,
    state — frozen as exactly ``unknown``, because accepted and rejected
    originals are already terminal provider evidence and never reach a
    query — and observation time, the exact c4b1 attempt identity, the
    exact occurrence and immutable parent binding, the exact sequence-3
    intent identity, the c4a descriptor identity and unit count, the
    complete selected-unit semantics including the exact ordered output
    expectations and the frozen c4a route/blind-packet/unit identity
    relations, and the c4b2 provider request identity and provider
    idempotency key that is the sole lookup value. The constructor
    re-runs every exact-class, exact built-in type, bounded text,
    lowercase SHA-256, derived-identity, ordinal-range, canonical time,
    and fingerprint/id re-derivation check, so a fully self-consistent
    rebuild around drifted semantics rejects before any port call. No
    caller time participates in lookup identity. Pure data with zero
    authority: it authorizes nothing until the bounded application
    service consumes its private one-use query capability over exactly
    this value.
    """

    request_contract_version: int
    binding: SidecarSpawnProviderReconciliationBinding
    authorization_id: str
    authorization_fingerprint: str
    authorization_dispatch_at: datetime
    original_outcome_id: str
    original_outcome_fingerprint: str
    original_state: str
    original_observed_at: datetime
    spawn_attempt_id: str
    spawn_attempt_fingerprint: str
    spawn_attempt_idempotency_key: str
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
    provider_request_id: str
    provider_request_fingerprint: str
    provider_idempotency_key: str
    request_fingerprint: str
    request_id: str

    def __post_init__(self) -> None:
        if (
            type(self.request_contract_version) is not int
            or self.request_contract_version
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_CONTRACT_VERSION
        ):
            _reject(
                "request_contract_version must be the exact provider "
                "reconciliation request contract version"
            )
        if type(self.binding) is not (
            SidecarSpawnProviderReconciliationBinding
        ):
            _reject(
                "binding must be a "
                "SidecarSpawnProviderReconciliationBinding"
            )
        SidecarSpawnProviderReconciliationBinding.__post_init__(self.binding)
        _require_derived_key(
            "authorization_id",
            self.authorization_id,
            SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX,
        )
        _require_hex64(
            "authorization_fingerprint", self.authorization_fingerprint
        )
        _require_utc("authorization_dispatch_at", self.authorization_dispatch_at)
        _require_derived_key(
            "original_outcome_id",
            self.original_outcome_id,
            SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX,
        )
        _require_hex64(
            "original_outcome_fingerprint", self.original_outcome_fingerprint
        )
        if (
            self.original_state
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        ):
            _reject(
                "only an original unknown provider outcome may be "
                "reconciled; accepted and rejected originals are already "
                "terminal provider evidence"
            )
        _require_utc("original_observed_at", self.original_observed_at)
        if self.original_observed_at < self.authorization_dispatch_at:
            _reject(
                "original_observed_at must not precede the authorized "
                "dispatch time of the outcome it reconciles"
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
        _require_derived_key(
            "unit_id",
            self.unit_id,
            "drssu_",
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
        _require_derived_key(
            "provider_request_id",
            self.provider_request_id,
            SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX,
        )
        _require_hex64(
            "provider_request_fingerprint", self.provider_request_fingerprint
        )
        _require_derived_key(
            "provider_idempotency_key",
            self.provider_idempotency_key,
            SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX,
        )
        _require_hex64("request_fingerprint", self.request_fingerprint)
        _require_derived_key(
            "request_id",
            self.request_id,
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_PREFIX,
        )
        payload_text = _canonical_dumps(_request_payload(self))
        if len(payload_text.encode("utf-8")) > (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
        ):
            _reject("the canonical reconciliation request exceeds the fixed bound")
        if self.request_fingerprint != sha256_hex(payload_text):
            _reject(
                "request_fingerprint must match the canonical provider "
                "reconciliation request payload"
            )
        if (
            self.request_id
            != _derive_reconciliation_request_id(
                authorization_id=self.authorization_id,
                provider_idempotency_key=self.provider_idempotency_key,
                request_fingerprint=self.request_fingerprint,
            )
        ):
            _reject(
                "request_id must be derived from the exact provider "
                "reconciliation scene"
            )


def build_sidecar_spawn_provider_reconciliation_request(
    *,
    binding: SidecarSpawnProviderReconciliationBinding,
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
) -> SidecarSpawnProviderReconciliationRequest:
    """Derive the one complete reconciliation request; copies nothing
    new.

    The single-sourced write-path construction: the reconciliation
    binding, the c4b2 authorization record, and the c4b2 outcome record
    are re-proven through their own constructors, the outcome must bind
    the exact authorization record and be in the ``unknown`` state, and
    every identity — the complete authorization, original outcome, c4b1
    attempt, occurrence, parent, sequence-3 intent, descriptor, complete
    selected unit, exact ordered outputs, and provider request — is
    copied unchanged from that durable pair. Callers supply the binding
    and the pair only; no derived identity or lookup value is ever
    caller-controlled.
    """

    if type(binding) is not SidecarSpawnProviderReconciliationBinding:
        _reject(
            "binding must be a "
            "SidecarSpawnProviderReconciliationBinding"
        )
    SidecarSpawnProviderReconciliationBinding.__post_init__(binding)
    if type(attempt_record) is not SidecarSpawnProviderAttemptRecord:
        _reject("attempt_record must be a SidecarSpawnProviderAttemptRecord")
    SidecarSpawnProviderAttemptRecord.__post_init__(attempt_record)
    if type(outcome_record) is not SidecarSpawnProviderOutcomeRecord:
        _reject("outcome_record must be a SidecarSpawnProviderOutcomeRecord")
    SidecarSpawnProviderOutcomeRecord.__post_init__(outcome_record)
    if not sidecar_spawn_provider_outcome_record_binds_attempt(
        outcome_record, attempt_record
    ):
        _reject(
            "the supplied outcome record does not bind the supplied "
            "authorization record; no reconciliation request is derived"
        )
    request = attempt_record.authorization.provider_request
    outcome = outcome_record.outcome
    if outcome.state != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE:
        _reject(
            "only an original unknown provider outcome may be reconciled; "
            "accepted and rejected originals are already terminal provider "
            "evidence"
        )
    semantics = SimpleNamespace(
        request_contract_version=(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_CONTRACT_VERSION
        ),
        binding=binding,
        authorization_id=attempt_record.authorization.authorization_id,
        authorization_fingerprint=(
            attempt_record.authorization.authorization_fingerprint
        ),
        authorization_dispatch_at=request.dispatch_at,
        original_outcome_id=outcome.outcome_id,
        original_outcome_fingerprint=outcome.outcome_fingerprint,
        original_state=outcome.state,
        original_observed_at=outcome.observed_at,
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
        provider_request_id=request.provider_request_id,
        provider_request_fingerprint=request.provider_request_fingerprint,
        provider_idempotency_key=request.provider_idempotency_key,
    )
    request_fingerprint = sha256_hex(
        _canonical_dumps(_request_payload_values(semantics))
    )
    return SidecarSpawnProviderReconciliationRequest(
        request_contract_version=(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_CONTRACT_VERSION
        ),
        binding=binding,
        authorization_id=semantics.authorization_id,
        authorization_fingerprint=semantics.authorization_fingerprint,
        authorization_dispatch_at=semantics.authorization_dispatch_at,
        original_outcome_id=semantics.original_outcome_id,
        original_outcome_fingerprint=(
            semantics.original_outcome_fingerprint
        ),
        original_state=semantics.original_state,
        original_observed_at=semantics.original_observed_at,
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
        work_item_semantic_sha256=(
            semantics.work_item_semantic_sha256
        ),
        task_id=semantics.task_id,
        task_spec_sha256=semantics.task_spec_sha256,
        route_id=semantics.route_id,
        route_fingerprint=semantics.route_fingerprint,
        blind_packet_id=semantics.blind_packet_id,
        blind_packet_sha256=semantics.blind_packet_sha256,
        outputs=semantics.outputs,
        provider_request_id=semantics.provider_request_id,
        provider_request_fingerprint=(
            semantics.provider_request_fingerprint
        ),
        provider_idempotency_key=semantics.provider_idempotency_key,
        request_fingerprint=request_fingerprint,
        request_id=_derive_reconciliation_request_id(
            authorization_id=semantics.authorization_id,
            provider_idempotency_key=semantics.provider_idempotency_key,
            request_fingerprint=request_fingerprint,
        ),
    )


# -- the immutable reconciliation observation --------------------------------------


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderReconciliationObservation:
    """One immutable content-addressed reconciliation observation value.

    The closed observation schema version, the complete canonical
    reconciliation request, the normalized state (``accepted``,
    ``rejected``, or ``unknown``), the closed containment reason exactly
    when the state is ``unknown``, the optional external handle exactly
    when the state is ``accepted``, the exact UTC provider observation
    time — never preceding the authorized dispatch or the original
    outcome observation it reconciles — and the derived fingerprint and
    id. The constructor re-runs every check including the closed
    state/reason/handle matrix and re-derives the fingerprint over the
    canonical payload and the id under its own schema. An immutable
    ``unknown`` observation is a containment fact: nothing here rewrites,
    re-decides, or re-queries it, and no value here is a spawn-effect
    proof or a capability of any later phase.
    """

    observation_schema_version: int
    request: SidecarSpawnProviderReconciliationRequest
    state: str
    unknown_reason: (
        SidecarSpawnProviderReconciliationUnknownReason | None
    )
    external_handle: str | None
    provider_observed_at: datetime
    observation_fingerprint: str
    observation_id: str

    def __post_init__(self) -> None:
        if (
            type(self.observation_schema_version) is not int
            or self.observation_schema_version
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION
        ):
            _reject(
                "observation_schema_version must be the exact provider "
                "reconciliation observation schema version"
            )
        if type(self.request) is not (
            SidecarSpawnProviderReconciliationRequest
        ):
            _reject(
                "request must be a "
                "SidecarSpawnProviderReconciliationRequest"
            )
        SidecarSpawnProviderReconciliationRequest.__post_init__(self.request)
        if self.state not in SIDECAR_SPAWN_PROVIDER_RECONCILIATION_STATES:
            _reject("state must be one of the closed observation states")
        if self.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        ):
            if type(self.unknown_reason) is not (
                SidecarSpawnProviderReconciliationUnknownReason
            ):
                _reject(
                    "an unknown observation must carry exactly one closed "
                    "containment reason"
                )
        elif self.unknown_reason is not None:
            _reject(
                "only an unknown observation carries a containment reason"
            )
        if self.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
        ):
            _require_canonical_handle(
                "external_handle", self.external_handle
            )
        elif self.external_handle is not None:
            _reject(
                "only an accepted observation carries an external handle"
            )
        _require_utc("provider_observed_at", self.provider_observed_at)
        if self.provider_observed_at < self.request.original_observed_at:
            _reject(
                "provider_observed_at must not precede the original "
                "outcome observation time it reconciles"
            )
        if self.provider_observed_at < (
            self.request.authorization_dispatch_at
        ):
            _reject(
                "provider_observed_at must not precede the authorized "
                "dispatch time it reconciles"
            )
        _require_hex64(
            "observation_fingerprint", self.observation_fingerprint
        )
        _require_derived_key(
            "observation_id",
            self.observation_id,
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_PREFIX,
        )
        if self.observation_fingerprint != sha256_hex(
            _canonical_dumps(_observation_payload(self))
        ):
            _reject(
                "observation_fingerprint must match the canonical provider "
                "reconciliation observation payload"
            )
        if (
            self.observation_id
            != _derive_reconciliation_observation_id(
                authorization_id=self.request.authorization_id,
                provider_idempotency_key=(
                    self.request.provider_idempotency_key
                ),
                observation_fingerprint=self.observation_fingerprint,
            )
        ):
            _reject(
                "observation_id must be derived from the exact "
                "authorization and observation scene"
            )


@dataclass(frozen=True, slots=True)
class SidecarSpawnProviderReconciliationObservationRecord:
    """One immutable typed read of one committed observation row.

    The pure observation value plus the store-observed commit time.
    ``recorded_at`` carries no observation semantics and is excluded
    from the fingerprint; the pair carries one stable ordering invariant
    — ``recorded_at`` never precedes the provider observation time — so
    a metadata pair no committed row could satisfy fails closed at
    construction and at decode. The record is a pure value, not a
    capability: copying or constructing an equal record creates no
    durable truth, no query authority, and no effect proof.
    """

    observation: SidecarSpawnProviderReconciliationObservation
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.observation) is not (
            SidecarSpawnProviderReconciliationObservation
        ):
            _reject(
                "observation must be a "
                "SidecarSpawnProviderReconciliationObservation"
            )
        SidecarSpawnProviderReconciliationObservation.__post_init__(
            self.observation
        )
        _require_utc("recorded_at", self.recorded_at)
        if self.recorded_at < self.observation.provider_observed_at:
            _reject(
                "recorded_at must not precede the provider observation "
                "time; the store commit time never predates the "
                "observation it records"
            )


def build_sidecar_spawn_provider_reconciliation_observation(
    *,
    request: SidecarSpawnProviderReconciliationRequest,
    state: str,
    provider_observed_at: datetime,
    unknown_reason: (
        SidecarSpawnProviderReconciliationUnknownReason | None
    ) = None,
    external_handle: str | None = None,
) -> SidecarSpawnProviderReconciliationObservation:
    """Derive the one observation value; copies every binding unchanged.

    The single-sourced observation construction: the canonical request
    is re-proven through its own constructor, and only the normalized
    state, the closed reason, the optional handle, and the provider
    observation time are supplied. The constructor's closed matrix
    re-proves the state/reason/handle pairing, the observation-time
    floors, and every derived identity, so the builder can never mint a
    value the boundary would reject as forged.
    """

    if type(request) is not SidecarSpawnProviderReconciliationRequest:
        _reject(
            "request must be a "
            "SidecarSpawnProviderReconciliationRequest"
        )
    SidecarSpawnProviderReconciliationRequest.__post_init__(request)
    _require_utc("provider_observed_at", provider_observed_at)
    semantics = SimpleNamespace(
        observation_schema_version=(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION
        ),
        request=request,
        state=state,
        unknown_reason=unknown_reason,
        external_handle=external_handle,
        provider_observed_at=provider_observed_at,
    )
    observation_fingerprint = sha256_hex(
        _canonical_dumps(_observation_payload_values(semantics))
    )
    return SidecarSpawnProviderReconciliationObservation(
        observation_schema_version=(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION
        ),
        request=request,
        state=state,
        unknown_reason=unknown_reason,
        external_handle=external_handle,
        provider_observed_at=provider_observed_at,
        observation_fingerprint=observation_fingerprint,
        observation_id=_derive_reconciliation_observation_id(
            authorization_id=request.authorization_id,
            provider_idempotency_key=request.provider_idempotency_key,
            observation_fingerprint=observation_fingerprint,
        ),
    )


# -- pure pair-binding predicates ----------------------------------------------------


def sidecar_spawn_provider_outcome_record_binds_attempt(
    outcome_record: SidecarSpawnProviderOutcomeRecord,
    attempt_record: SidecarSpawnProviderAttemptRecord,
) -> bool:
    """Whether one c4b2 outcome record binds the exact c4b2 attempt.

    Every binding the outcome copied from the authorized provider
    request — the authorization identity and fingerprint, the c4b1
    attempt identity, the occurrence and immutable parent binding, the
    sequence-3 intent identity, the descriptor and selected-unit
    identities, the complete provider binding, and the provider request
    identity, fingerprint, and idempotency key — must equal the supplied
    strictly revalidated authorization record. Pure comparison only.
    """

    request = attempt_record.authorization.provider_request
    outcome = outcome_record.outcome
    return (
        outcome.authorization_id
        == attempt_record.authorization.authorization_id
        and outcome.authorization_fingerprint
        == attempt_record.authorization.authorization_fingerprint
        and outcome.spawn_attempt_id == request.spawn_attempt_id
        and outcome.spawn_attempt_fingerprint
        == request.spawn_attempt_fingerprint
        and outcome.spawn_attempt_idempotency_key
        == request.spawn_attempt_idempotency_key
        and outcome.occurrence_id == request.occurrence_id
        and outcome.parent_job_identity == request.parent_job_identity
        and outcome.parent_job_fingerprint == request.parent_job_fingerprint
        and outcome.spawn_intent_checkpoint_id
        == request.spawn_intent_checkpoint_id
        and outcome.spawn_intent_fingerprint
        == request.spawn_intent_fingerprint
        and outcome.descriptor_id == request.descriptor_id
        and outcome.descriptor_fingerprint == request.descriptor_fingerprint
        and outcome.unit_id == request.unit_id
        and outcome.unit_fingerprint == request.unit_fingerprint
        and outcome.provider_binding == request.binding
        and outcome.provider_request_id == request.provider_request_id
        and outcome.provider_request_fingerprint
        == request.provider_request_fingerprint
        and outcome.provider_idempotency_key
        == request.provider_idempotency_key
        and outcome.observed_at >= request.dispatch_at
    )


def sidecar_spawn_provider_reconciliation_request_binds_pair(
    request: SidecarSpawnProviderReconciliationRequest,
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
) -> bool:
    """Whether one reconciliation request binds the exact durable pair.

    Every identity the canonical request copied from the strictly
    revalidated c4b2 authorization/outcome pair — the complete
    authorization binding and dispatch time, the complete original
    outcome identity, state, and observation time, the c4b1 attempt
    identity, the occurrence, immutable parent, and sequence-3 intent
    bindings, the descriptor identity, the complete selected-unit
    semantics including the exact ordered outputs, and the provider
    request identity — must equal that pair, and the embedded
    reconciliation binding must wrap the attempt's own embedded provider
    binding. Pure comparison only; it constructs and mutates nothing.
    """

    provider_request = attempt_record.authorization.provider_request
    outcome = outcome_record.outcome
    return (
        request.authorization_id
        == attempt_record.authorization.authorization_id
        and request.authorization_fingerprint
        == attempt_record.authorization.authorization_fingerprint
        and request.authorization_dispatch_at == provider_request.dispatch_at
        and request.original_outcome_id == outcome.outcome_id
        and request.original_outcome_fingerprint
        == outcome.outcome_fingerprint
        and request.original_state == outcome.state
        and request.original_observed_at == outcome.observed_at
        and request.spawn_attempt_id == provider_request.spawn_attempt_id
        and request.spawn_attempt_fingerprint
        == provider_request.spawn_attempt_fingerprint
        and request.spawn_attempt_idempotency_key
        == provider_request.spawn_attempt_idempotency_key
        and request.occurrence_id == provider_request.occurrence_id
        and request.parent_job_identity
        == provider_request.parent_job_identity
        and request.parent_job_fingerprint
        == provider_request.parent_job_fingerprint
        and request.spawn_intent_checkpoint_id
        == provider_request.spawn_intent_checkpoint_id
        and request.spawn_intent_fingerprint
        == provider_request.spawn_intent_fingerprint
        and request.spawn_intent_operation_key
        == provider_request.spawn_intent_operation_key
        and request.spawn_intent_idempotency_key
        == provider_request.spawn_intent_idempotency_key
        and request.descriptor_contract_version
        == provider_request.descriptor_contract_version
        and request.descriptor_id == provider_request.descriptor_id
        and request.descriptor_fingerprint
        == provider_request.descriptor_fingerprint
        and request.descriptor_unit_count
        == provider_request.descriptor_unit_count
        and request.unit_ordinal == provider_request.unit_ordinal
        and request.work_item_ordinal == provider_request.work_item_ordinal
        and request.task_ordinal == provider_request.task_ordinal
        and request.unit_id == provider_request.unit_id
        and request.unit_fingerprint == provider_request.unit_fingerprint
        and request.work_item_id == provider_request.work_item_id
        and request.work_item_semantic_sha256
        == provider_request.work_item_semantic_sha256
        and request.task_id == provider_request.task_id
        and request.task_spec_sha256 == provider_request.task_spec_sha256
        and request.route_id == provider_request.route_id
        and request.route_fingerprint
        == provider_request.route_fingerprint
        and request.blind_packet_id == provider_request.blind_packet_id
        and request.blind_packet_sha256
        == provider_request.blind_packet_sha256
        and request.outputs == provider_request.outputs
        and request.provider_request_id
        == provider_request.provider_request_id
        and request.provider_request_fingerprint
        == provider_request.provider_request_fingerprint
        and request.provider_idempotency_key
        == provider_request.provider_idempotency_key
        and request.binding.spawn_provider_binding
        == provider_request.binding
    )


# -- encode -------------------------------------------------------------------------


def sidecar_spawn_provider_reconciliation_observation_payload_json(
    observation: SidecarSpawnProviderReconciliationObservation,
) -> str:
    """Freeze the canonical observation payload text of one value."""

    if type(observation) is not (
        SidecarSpawnProviderReconciliationObservation
    ):
        _reject(
            "observation must be a "
            "SidecarSpawnProviderReconciliationObservation"
        )
    text = _canonical_dumps(_observation_payload(observation))
    if len(text.encode("utf-8")) > (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
    ):
        _reject("the canonical observation payload exceeds the fixed bound")
    return text


def sidecar_spawn_provider_reconciliation_row(
    observation: SidecarSpawnProviderReconciliationObservation,
    *,
    recorded_at: datetime,
) -> dict[str, Any]:
    """Compute every column of one observation row from the value."""

    if type(observation) is not (
        SidecarSpawnProviderReconciliationObservation
    ):
        _reject(
            "observation must be a "
            "SidecarSpawnProviderReconciliationObservation"
        )
    _require_utc("recorded_at", recorded_at)
    request = observation.request
    return {
        "observation_id": observation.observation_id,
        "authorization_id": request.authorization_id,
        "original_outcome_id": request.original_outcome_id,
        "observation_schema_version": observation.observation_schema_version,
        "state": observation.state,
        "unknown_reason": (
            None
            if observation.unknown_reason is None
            else observation.unknown_reason.value
        ),
        "external_handle": observation.external_handle,
        "provider_idempotency_key": request.provider_idempotency_key,
        "spawn_attempt_id": request.spawn_attempt_id,
        "reconciliation_binding_fingerprint": (
            request.binding.binding_fingerprint
        ),
        "lookup_contract": request.binding.lookup_contract.value,
        "occurrence_id": request.occurrence_id,
        "intent_checkpoint_id": request.spawn_intent_checkpoint_id,
        "parent_job_id": request.parent_job_identity.job_id,
        "parent_job_fingerprint": request.parent_job_fingerprint,
        "intent_fingerprint": request.spawn_intent_fingerprint,
        "descriptor_id": request.descriptor_id,
        "descriptor_fingerprint": request.descriptor_fingerprint,
        "unit_id": request.unit_id,
        "unit_fingerprint": request.unit_fingerprint,
        "provider_request_id": request.provider_request_id,
        "provider_observed_at": format_utc(observation.provider_observed_at),
        "recorded_at": format_utc(recorded_at),
        "payload_json": (
            sidecar_spawn_provider_reconciliation_observation_payload_json(
                observation
            )
        ),
    }


# -- decode -------------------------------------------------------------------------


def decode_sidecar_spawn_provider_reconciliation_row(
    row: Any,
) -> SidecarSpawnProviderReconciliationObservationRecord:
    """Strictly decode one persisted observation row; fail closed."""

    try:
        return _decode_observation_row(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        pass
    raise SidecarSpawnProviderReconciliationCorruption(
        "a persisted daily-review sidecar spawn-provider reconciliation "
        "observation row does not reconstruct as its canonical frozen "
        "semantics; corrupt rows are never normalized or repaired"
    ) from None


def _decode_observation_row(
    row: Any,
) -> SidecarSpawnProviderReconciliationObservationRecord:
    recorded_at = _decode_canonical_time(row, "recorded_at")
    observation = _decode_observation_payload(_row_text(row, "payload_json"))
    if recorded_at < observation.provider_observed_at:
        raise ValueError(
            "recorded_at predates the observation it records"
        )
    expected = sidecar_spawn_provider_reconciliation_row(
        observation, recorded_at=recorded_at
    )
    for column in SIDECAR_SPAWN_PROVIDER_RECONCILIATION_COLUMNS:
        expected_value = expected[column]
        stored = row[column]
        if type(expected_value) is int:
            if _row_int(row, column) != expected_value:
                raise ValueError(
                    f"persisted spawn-provider reconciliation row "
                    f".{column} disagrees with the payload"
                )
        elif stored != expected_value:
            raise ValueError(
                f"persisted spawn-provider reconciliation row .{column} "
                "disagrees with the payload"
            )
    return SidecarSpawnProviderReconciliationObservationRecord(
        observation=observation,
        recorded_at=recorded_at,
    )


def _decode_observation_payload(
    raw: str,
) -> SidecarSpawnProviderReconciliationObservation:
    if type(raw) is not str:
        raise ValueError("payload must be text")
    if len(raw.encode("utf-8")) > (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
    ):
        raise ValueError("payload exceeds the fixed byte bound")
    payload = json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_non_finite,
    )
    _validate_container_bounds(payload)
    if type(payload) is not dict or set(payload) != _OBSERVATION_KEYS:
        raise ValueError("payload has an unknown field set")
    if payload["$schema"] != (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA
    ):
        raise ValueError("payload carries an unknown schema tag")
    if _decode_int(payload["observation_schema_version"]) != (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION
    ):
        raise ValueError("unknown provider reconciliation schema version")
    request = _decode_request_payload(payload["request"])
    unknown_reason_payload = payload["unknown_reason"]
    if unknown_reason_payload is not None:
        unknown_reason_payload = (
            SidecarSpawnProviderReconciliationUnknownReason(
                _decode_text(unknown_reason_payload)
            )
        )
    external_handle_payload = payload["external_handle"]
    if external_handle_payload is not None:
        external_handle_payload = _decode_text(external_handle_payload)
    observed_at_text = _decode_text(payload["provider_observed_at"])
    provider_observed_at = parse_exact_utc(
        "provider_observed_at", observed_at_text
    )
    if format_utc(provider_observed_at) != observed_at_text:
        raise ValueError("provider_observed_at is not canonical")
    observation_fingerprint = sha256_hex(raw)
    observation = SidecarSpawnProviderReconciliationObservation(
        observation_schema_version=_decode_int(
            payload["observation_schema_version"]
        ),
        request=request,
        state=_decode_text(payload["state"]),
        unknown_reason=unknown_reason_payload,
        external_handle=external_handle_payload,
        provider_observed_at=provider_observed_at,
        observation_fingerprint=observation_fingerprint,
        observation_id=_derive_reconciliation_observation_id(
            authorization_id=request.authorization_id,
            provider_idempotency_key=request.provider_idempotency_key,
            observation_fingerprint=observation_fingerprint,
        ),
    )
    if (
        sidecar_spawn_provider_reconciliation_observation_payload_json(
            observation
        )
        != raw
    ):
        raise ValueError("provider reconciliation payload is not canonical")
    return observation


def _decode_request_payload(
    payload: Any,
) -> SidecarSpawnProviderReconciliationRequest:
    if type(payload) is not dict or set(payload) != _REQUEST_KEYS:
        raise ValueError(
            "provider reconciliation request has an unknown field set"
        )
    if payload["$schema"] != (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA
    ):
        raise ValueError(
            "provider reconciliation request carries an unknown schema tag"
        )
    if _decode_int(payload["request_contract_version"]) != (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_CONTRACT_VERSION
    ):
        raise ValueError(
            "unknown provider reconciliation request contract version"
        )
    binding = _decode_reconciliation_binding_payload(
        payload["reconciliation_binding"]
    )
    authorization_payload = payload["authorization"]
    if type(authorization_payload) is not dict or set(
        authorization_payload
    ) != _REQUEST_AUTHORIZATION_KEYS:
        raise ValueError(
            "provider reconciliation authorization has an unknown field set"
        )
    original_payload = payload["original_outcome"]
    if type(original_payload) is not dict or set(original_payload) != (
        _REQUEST_ORIGINAL_OUTCOME_KEYS
    ):
        raise ValueError(
            "provider reconciliation original outcome has an unknown "
            "field set"
        )
    attempt_payload = payload["spawn_attempt"]
    if type(attempt_payload) is not dict or set(attempt_payload) != (
        _REQUEST_ATTEMPT_KEYS
    ):
        raise ValueError(
            "provider reconciliation spawn attempt has an unknown field set"
        )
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
    provider_request_payload = payload["provider_request"]
    if type(provider_request_payload) is not dict or set(
        provider_request_payload
    ) != _REQUEST_PROVIDER_REQUEST_KEYS:
        raise ValueError(
            "provider reconciliation provider request has an unknown "
            "field set"
        )
    outputs = _decode_outputs(unit_payload["outputs"])
    dispatch_at_text = _decode_text(authorization_payload["dispatch_at"])
    dispatch_at = parse_exact_utc("dispatch_at", dispatch_at_text)
    if format_utc(dispatch_at) != dispatch_at_text:
        raise ValueError("dispatch_at is not canonical")
    original_observed_text = _decode_text(original_payload["observed_at"])
    original_observed_at = parse_exact_utc(
        "original_observed_at", original_observed_text
    )
    if format_utc(original_observed_at) != original_observed_text:
        raise ValueError("original observed_at is not canonical")
    semantics = SimpleNamespace(
        request_contract_version=(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_CONTRACT_VERSION
        ),
        binding=binding,
        authorization_id=_decode_text(
            authorization_payload["authorization_id"]
        ),
        authorization_fingerprint=_decode_text(
            authorization_payload["authorization_fingerprint"]
        ),
        authorization_dispatch_at=dispatch_at,
        original_outcome_id=_decode_text(original_payload["outcome_id"]),
        original_outcome_fingerprint=_decode_text(
            original_payload["outcome_fingerprint"]
        ),
        original_state=_decode_text(original_payload["state"]),
        original_observed_at=original_observed_at,
        spawn_attempt_id=_decode_text(attempt_payload["attempt_id"]),
        spawn_attempt_fingerprint=_decode_text(
            attempt_payload["request_fingerprint"]
        ),
        spawn_attempt_idempotency_key=_decode_text(
            attempt_payload["idempotency_key"]
        ),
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
        provider_request_id=_decode_text(
            provider_request_payload["request_id"]
        ),
        provider_request_fingerprint=_decode_text(
            provider_request_payload["request_fingerprint"]
        ),
        provider_idempotency_key=_decode_text(
            provider_request_payload["idempotency_key"]
        ),
    )
    request_payload_text = _canonical_dumps(
        _request_payload_values(semantics)
    )
    request_fingerprint = sha256_hex(request_payload_text)
    request = SidecarSpawnProviderReconciliationRequest(
        request_contract_version=_decode_int(
            payload["request_contract_version"]
        ),
        binding=binding,
        authorization_id=semantics.authorization_id,
        authorization_fingerprint=semantics.authorization_fingerprint,
        authorization_dispatch_at=semantics.authorization_dispatch_at,
        original_outcome_id=semantics.original_outcome_id,
        original_outcome_fingerprint=(
            semantics.original_outcome_fingerprint
        ),
        original_state=semantics.original_state,
        original_observed_at=semantics.original_observed_at,
        spawn_attempt_id=semantics.spawn_attempt_id,
        spawn_attempt_fingerprint=semantics.spawn_attempt_fingerprint,
        spawn_attempt_idempotency_key=(
            semantics.spawn_attempt_idempotency_key
        ),
        occurrence_id=semantics.occurrence_id,
        parent_job_identity=semantics.parent_job_identity,
        parent_job_fingerprint=semantics.parent_job_fingerprint,
        spawn_intent_checkpoint_id=(
            semantics.spawn_intent_checkpoint_id
        ),
        spawn_intent_fingerprint=(
            semantics.spawn_intent_fingerprint
        ),
        spawn_intent_operation_key=(
            semantics.spawn_intent_operation_key
        ),
        spawn_intent_idempotency_key=(
            semantics.spawn_intent_idempotency_key
        ),
        descriptor_contract_version=(
            semantics.descriptor_contract_version
        ),
        descriptor_id=semantics.descriptor_id,
        descriptor_fingerprint=(
            semantics.descriptor_fingerprint
        ),
        descriptor_unit_count=semantics.descriptor_unit_count,
        unit_ordinal=semantics.unit_ordinal,
        work_item_ordinal=semantics.work_item_ordinal,
        task_ordinal=semantics.task_ordinal,
        unit_id=semantics.unit_id,
        unit_fingerprint=semantics.unit_fingerprint,
        work_item_id=semantics.work_item_id,
        work_item_semantic_sha256=(
            semantics.work_item_semantic_sha256
        ),
        task_id=semantics.task_id,
        task_spec_sha256=semantics.task_spec_sha256,
        route_id=semantics.route_id,
        route_fingerprint=semantics.route_fingerprint,
        blind_packet_id=semantics.blind_packet_id,
        blind_packet_sha256=semantics.blind_packet_sha256,
        outputs=semantics.outputs,
        provider_request_id=semantics.provider_request_id,
        provider_request_fingerprint=(
            semantics.provider_request_fingerprint
        ),
        provider_idempotency_key=semantics.provider_idempotency_key,
        request_fingerprint=request_fingerprint,
        request_id=_derive_reconciliation_request_id(
            authorization_id=semantics.authorization_id,
            provider_idempotency_key=semantics.provider_idempotency_key,
            request_fingerprint=request_fingerprint,
        ),
    )
    # Canonical spelling: the reconstructed request must re-encode to
    # the exact nested payload text the observation payload carried.
    if _canonical_dumps(_request_payload(request)) != request_payload_text:
        raise ValueError(
            "provider reconciliation request payload is not canonical"
        )
    return request


def _decode_reconciliation_binding_payload(
    payload: Any,
) -> SidecarSpawnProviderReconciliationBinding:
    if type(payload) is not dict or set(payload) != _BINDING_KEYS:
        raise ValueError(
            "provider reconciliation binding has an unknown field set"
        )
    embedded = payload["spawn_provider_binding"]
    if type(embedded) is not dict or set(embedded) != (
        _EMBEDDED_BINDING_KEYS
    ):
        raise ValueError(
            "the embedded provider binding has an unknown field set"
        )
    lookup_contract = SidecarSpawnProviderReconciliationLookupContract(
        _decode_text(payload["lookup_contract"])
    )
    spawn_binding = SidecarSpawnProviderBinding(
        contract_version=_decode_int(embedded["contract_version"]),
        provider_id=_decode_text(embedded["provider_id"]),
        adapter_id=_decode_text(embedded["adapter_id"]),
        binding_fingerprint=sidecar_spawn_provider_binding_fingerprint(
            provider_id=_decode_text(embedded["provider_id"]),
            adapter_id=_decode_text(embedded["adapter_id"]),
        ),
    )
    return SidecarSpawnProviderReconciliationBinding(
        contract_version=_decode_int(payload["contract_version"]),
        spawn_provider_binding=spawn_binding,
        lookup_contract=lookup_contract,
        binding_fingerprint=(
            sidecar_spawn_provider_reconciliation_binding_fingerprint(
                spawn_provider_binding=spawn_binding,
                lookup_contract=lookup_contract,
            )
        ),
    )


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


# -- payload and identity derivations ------------------------------------------------


def _request_payload(
    request: SidecarSpawnProviderReconciliationRequest,
) -> dict:
    """The canonical payload of one already constructed request."""

    return _request_payload_values(request)


def _request_payload_values(values: Any) -> dict:
    """The single-sourced canonical reconciliation-request payload.

    Covers every request semantic except the derived fingerprint and id;
    ordered arrays preserve the exact output order. Called by the
    constructor's re-derivation, the pure builder, the observation
    payload encoder, and the strict decoder over the same fields, so the
    four can never drift.
    """

    identity = values.parent_job_identity
    return {
        "$schema": (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA
        ),
        "request_contract_version": values.request_contract_version,
        "reconciliation_binding": _reconciliation_binding_payload(
            values.binding
        ),
        "authorization": {
            "authorization_id": values.authorization_id,
            "authorization_fingerprint": (
                values.authorization_fingerprint
            ),
            "dispatch_at": format_utc(values.authorization_dispatch_at),
        },
        "original_outcome": {
            "outcome_id": values.original_outcome_id,
            "outcome_fingerprint": values.original_outcome_fingerprint,
            "state": values.original_state,
            "observed_at": format_utc(values.original_observed_at),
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
        "provider_request": {
            "request_id": values.provider_request_id,
            "request_fingerprint": values.provider_request_fingerprint,
            "idempotency_key": values.provider_idempotency_key,
        },
    }


def _reconciliation_binding_payload(
    binding: SidecarSpawnProviderReconciliationBinding,
) -> dict:
    embedded = binding.spawn_provider_binding
    return {
        "contract_version": binding.contract_version,
        "spawn_provider_binding": {
            "contract_version": embedded.contract_version,
            "provider_id": embedded.provider_id,
            "adapter_id": embedded.adapter_id,
        },
        "lookup_contract": binding.lookup_contract.value,
    }


def _observation_payload(
    observation: SidecarSpawnProviderReconciliationObservation,
) -> dict:
    """The canonical payload of one already constructed observation."""

    return _observation_payload_values(observation)


def _observation_payload_values(values: Any) -> dict:
    """The single-sourced canonical observation payload.

    Covers the complete immutable observation semantics — the complete
    canonical request plus the normalized evidence semantics — while the
    store-observed ``recorded_at`` is deliberately absent. Called by the
    constructor's re-derivation, the pure builder, the payload encoder,
    and the strict decoder over the same fields, so the four can never
    drift.
    """

    return {
        "$schema": (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA
        ),
        "observation_schema_version": values.observation_schema_version,
        "request": _request_payload(values.request),
        "state": values.state,
        "unknown_reason": (
            None
            if values.unknown_reason is None
            else values.unknown_reason.value
        ),
        "external_handle": values.external_handle,
        "provider_observed_at": format_utc(values.provider_observed_at),
    }


def _derive_reconciliation_request_id(
    *,
    authorization_id: str,
    provider_idempotency_key: str,
    request_fingerprint: str,
) -> str:
    """Derive the opaque reconciliation-request id under its own schema."""

    payload = {
        "$schema": (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_SCHEMA
        ),
        "authorization_id": authorization_id,
        "provider_idempotency_key": provider_idempotency_key,
        "request_fingerprint": request_fingerprint,
    }
    return (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_PREFIX
        + sha256_hex(_canonical_dumps(payload))
    )


def _derive_reconciliation_observation_id(
    *,
    authorization_id: str,
    provider_idempotency_key: str,
    observation_fingerprint: str,
) -> str:
    """Derive the opaque observation id under its own schema."""

    payload = {
        "$schema": (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_SCHEMA
        ),
        "authorization_id": authorization_id,
        "provider_idempotency_key": provider_idempotency_key,
        "observation_fingerprint": observation_fingerprint,
    }
    return (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_PREFIX
        + sha256_hex(_canonical_dumps(payload))
    )


# -- the module-private one-object append command capability ------------------------


class _CommandMintToken:
    """Module-private construction token for the append command."""

    __slots__ = ()


_COMMAND_MINT_TOKEN = _CommandMintToken()

_COMMAND_SEAL_SCHEMA = (
    "v3.daily-review-sidecar.spawn-provider-reconciliation.command.v1"
)

_COMMAND_REPR_TEXT = (
    "<private sidecar spawn-provider reconciliation command>"
)

_COMMAND_DIRECT_TEXT = (
    "the spawn-provider reconciliation persistence command is created "
    "only by the module-private mint of the persistence contract"
)

_COMMAND_NOT_GENUINE_TEXT = (
    "the supplied value is not an exact minted sidecar spawn-provider "
    "reconciliation command carrying one complete semantic value"
)

_COMMAND_CAPABILITY_BIND_TEXT = (
    "the command capability is bound to exactly one minted command; a "
    "copied or reused capability cannot mint a second command"
)

_COMMAND_COPY_FORBIDDEN_TEXT = (
    "a spawn-provider reconciliation command is one single minted "
    "object; no shallow copy or deep copy can produce a second one"
)

_COMMAND_NOT_SERIALIZABLE_TEXT = (
    "the spawn-provider reconciliation command is not serializable; a "
    "minted command cannot be reconstructed as a second object"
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


class _SidecarSpawnProviderReconciliationCommand:
    """Module-private one-object observation-append command.

    Minted only by
    :func:`_mint_spawn_provider_reconciliation_command` over one
    already validated complete observation value and bound to exactly
    that one original object, with the same one-object capability,
    seal, copy, serialization, and mutation defenses as the predecessor
    c4b2 commands. It carries no claim token and fences nothing: the
    immutable observation row is append-only truth and no lease, retry,
    or provider call exists behind it.
    """

    __slots__ = ("_observation", "_seal", "_capability")

    def __init__(
        self,
        token: _CommandMintToken,
        *,
        observation: SidecarSpawnProviderReconciliationObservation,
    ) -> None:
        if token is not _COMMAND_MINT_TOKEN:
            _reject(_COMMAND_DIRECT_TEXT)
        object.__setattr__(self, "_observation", observation)
        object.__setattr__(
            self, "_seal", _observation_command_seal(observation)
        )
        capability = _CommandCapability(token)
        object.__setattr__(self, "_capability", capability)
        capability._bind_command(self)

    @property
    def observation(self) -> SidecarSpawnProviderReconciliationObservation:
        """The one complete semantic observation value."""

        return self._observation

    def is_bound_original(self) -> bool:
        """Whether this exact object is the one the capability binds."""

        return (
            type(self._capability) is _CommandCapability
            and self._capability.is_bound_to(self)
            and self._seal
            == _observation_command_seal(self._observation)
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the spawn-provider reconciliation command is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the spawn-provider reconciliation command is immutable")

    def __copy__(self) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_COMMAND_COPY_FORBIDDEN_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_COMMAND_NOT_SERIALIZABLE_TEXT)

    def __repr__(self) -> str:
        return _COMMAND_REPR_TEXT


def _mint_spawn_provider_reconciliation_command(
    *,
    observation: SidecarSpawnProviderReconciliationObservation,
) -> _SidecarSpawnProviderReconciliationCommand:
    """Mint the one observation-append command over one validated value.

    The only construction path: the observation must be the exact pure
    value class re-proven through its complete frozen invariants. The
    bounded application service calls this after its one provider query;
    a bare caller-assembled command cannot exist because the token never
    leaves this module.
    """

    _validate_observation_value(observation)
    return _SidecarSpawnProviderReconciliationCommand(
        _COMMAND_MINT_TOKEN,
        observation=observation,
    )


def _validate_spawn_provider_reconciliation_command(command: object) -> None:
    """Revalidate the exact append command capability before any SQL."""

    if type(command) is not _SidecarSpawnProviderReconciliationCommand:
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        if not command.is_bound_original():
            raise ValueError("the command is not the bound original object")
        SidecarSpawnProviderReconciliationObservation.__post_init__(
            command.observation
        )
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


def _observation_command_seal(
    observation: SidecarSpawnProviderReconciliationObservation,
) -> str:
    """The domain-separated tamper-evidence seal of one append command."""

    payload = {
        "$schema": _COMMAND_SEAL_SCHEMA,
        "observation_fingerprint": observation.observation_fingerprint,
        "request_fingerprint": (
            observation.request.request_fingerprint
        ),
    }
    return sha256_hex(_canonical_dumps(payload))


def _validate_observation_value(
    observation: SidecarSpawnProviderReconciliationObservation,
) -> None:
    """Re-prove one observation through its single source of truth."""

    if type(observation) is not (
        SidecarSpawnProviderReconciliationObservation
    ):
        _reject(_COMMAND_NOT_GENUINE_TEXT)
    try:
        SidecarSpawnProviderReconciliationObservation.__post_init__(
            observation
        )
    except Exception:
        _reject(_COMMAND_NOT_GENUINE_TEXT)


# -- shared strict helpers -------------------------------------------------------------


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
    """Reject hostile nesting depth and array length before
    reconstruction.

    One deterministic bounded walk over the freshly parsed payload:
    nesting deeper than the fixed documented bound and any array longer
    than the fixed documented bound reject here — before any key-set,
    leaf-type, or domain reconstruction runs — so neither the
    exact-shape decoder nor the parser's own recursion behavior decides
    those edges. The walk recurses only after proving the child stays
    within the depth bound, so it can never itself recurse unboundedly.
    """

    if depth > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_DEPTH:
        raise ValueError("payload nesting exceeds the fixed depth bound")
    if type(node) is list:
        if len(node) > (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_LIST_LENGTH
        ):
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


def _require_canonical_handle(name: str, value: str | None) -> None:
    """Require one non-empty bounded canonical external handle."""

    if (
        type(value) is not str
        or not value
        or len(value)
        > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_EXTERNAL_HANDLE_MAX_LENGTH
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
