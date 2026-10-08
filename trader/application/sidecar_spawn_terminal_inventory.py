"""V3-04V3c4c1 descriptor-scoped terminal-proof inventory.

One isolated read-only inventory verifier over the frozen contract
``docs/architecture/2026-10-08-v3-04v3c4c1-descriptor-terminal-proof-inventory-plan.md``:
its input is exactly one genuine c4a ``COMMITTED``
:class:`SidecarSpawnIntentResult` and one bounded tuple holding one
genuine c4b3b :class:`SidecarSpawnEffectProof` per descriptor unit. A
caller's list, count, boolean, descriptor reconstruction, or proof
fingerprint alone establishes nothing: request construction and
verifier entry both reject wrong/subclass/duck/container types, apply
the fixed verification cardinality limits before recursive predecessor
validation, rerun the complete c4a and c4b3b constructors and
one-object capability invariants, and independently compare every
proof's authorization/provider-request lineage to this c4a result
before any read. The closed classification is ``all_accepted``,
``rejected_units``, or ``empty``; any rejected unit blocks successful
SPAWN completion eligibility, ``rejected_units`` still preserves the
verified complete inventory, and ``empty`` explicitly means the genuine
committed descriptor contains no units — never vacuous success. No
classification appends sequence 4, grants dispatch, proves child
success, implies agent-result validity, #260 completeness/GREEN, or
#229 fairness; UNKNOWN never counts because a missing terminal proof
rejects the whole inventory.

The injected :class:`SidecarSpawnTerminalInventoryReadSource`
Protocol exposes only the existing four strict read methods. After
complete prevalidation the occurrence is read exactly once and the
current chain must end at exactly sequence 3 matching the complete
expected PREPARE/PREPARE/SPAWN prefix, with the immutable parent
fingerprint and every checkpoint semantic fingerprint and checkpoint
id **recomputed** through the public pure persistence helpers, the
complete available sequence-2/3 records (recorded times included)
equal to the exact carried predecessor records, and the sequence-1
record's recomputed semantics plus its existing proof-bound fields
(its store-observed recorded time is not carried by the c3b proof and
is never claimed as an anchored expectation); then, in canonical
descriptor order, the unchanged c4b3b verifier is invoked once per
proof over this same source using the carried exact expected pair,
and only complete semantic equality — content address and recorded
times included — with the freshly minted genuine proof accepts; the
output carries the freshly verified proofs. Input permutation is
proven an exact set equality first and then canonicalized to
descriptor ordinal order, never silently deduplicated. Every bounded
container is checked before traversal — the proof count before the
tuple iteration, the nested unit/task output and proof history
containers before any delegated replay or serialization — and every
exact nested frozen constructor is explicitly rerun, so equal-content
exact-type impostors reject. Repeated accepted handles across units
reject. Missing, extra, duplicate, foreign, conflicting, forged,
copied, mutated or aliased proofs reject. These separate reads are
advisory observations, not an atomic snapshot or current-parent
fence; immutable terminal evidence does not expire. An unchanged
replay mints a different genuine result with equal content address.
No classification appends sequence 4, grants dispatch, or implies
child ``DomainJob`` or agent-result validity.

The service-minted :class:`SidecarSpawnTerminalInventory` is an exact
frozen value with contract version, genuine c4a result, proofs in
canonical descriptor order, derived classification, separately
domain-separated inventory fingerprint/id, and a private object-bound
capability excluded from comparison/hash/repr; the constructor and the
module-private validation-only handoff rederive the full matrix,
canonical ordering, classification and identities, so no direct
construction, clone, replacement, subclass, copy/deepcopy,
pickle/reduce, serialized reconstruction, copied/reused capability, or
reflective nested mutation passes. Every rejection is fixed,
value-free, and chained-suppressed, distinguishing invalid input,
inventory mismatch, stale/absent scene, and unproven durable
evidence; no payload, key/id/digest, handle, route/packet/output,
URL/path, SQL, token, credential, or hostile value is ever echoed and
no parser/decoder is added.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.application.sidecar_spawn_effect_proof import (
    SidecarSpawnEffectDisposition,
    SidecarSpawnEffectProof,
    SidecarSpawnEffectVerifier,
    VerifySidecarSpawnEffectRequest,
    _validate_genuine_spawn_effect_proof,
)
from trader.application.sidecar_spawn_intent import (
    SidecarSpawnIntentDescriptor,
    SidecarSpawnIntentDisposition,
    SidecarSpawnIntentResult,
    SidecarSpawnUnitDescriptor,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
    DailyReviewSidecarPrepareManifest,
    DomainJob,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    SidecarPrepareBlindPacketRef,
    SidecarPrepareOutputExpectation,
    SidecarPrepareRouteRef,
    SidecarPrepareTask,
    SidecarPrepareWorkItem,
    project_daily_review_sidecar_continuation,
)
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    derive_sidecar_checkpoint_id,
    sidecar_checkpoint_semantic_fingerprint,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SidecarSpawnProviderAttempt,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderOutcomeRecord,
    SidecarSpawnProviderRequest,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SidecarSpawnProviderReconciliationObservation,
    SidecarSpawnProviderReconciliationObservationRecord,
    SidecarSpawnProviderReconciliationRequest,
)

#: Exact contract version of this terminal inventory family.
SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION = 1

#: Exact closed version of the descriptor-scoped inventory verifier.
SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION = 1

#: Domain-separation tag of the canonical inventory-fingerprint payload.
SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-terminal-inventory.fingerprint.v1"
)

#: Domain-separation tag of the canonical inventory-id payload.
SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-terminal-inventory.identity.v1"
)

#: Opaque fixed prefix of every derived terminal-inventory id.
SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX = "drssti_"

#: Verification bound on descriptor units per inventory; inputs over
#: this limit reject and are never truncated or split.
SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS = 64

#: Verification bound on proofs per inventory.
SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS = 64

#: Verification bound on outputs per descriptor unit.
SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT = 64

#: Verification bound on the related c4a manifest work-item container.
SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS = 64

#: Verification bound on tasks per related c4a manifest work item. The
#: reconciliation-history bound stays the predecessor's maximum of 8
#: and is re-proven transitively by the c4b3b handoff.
SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM = 64

_HEX_DIGITS = frozenset("0123456789abcdef")

#: The fixed checkpoint sequence the current chain must end at.
_SPAWN_INTENT_SEQUENCE = 3

_PREPARE_COMPLETION_SEQUENCE = 2

_NOT_GENUINE_RESULT_TEXT = (
    "the supplied value is not an exact genuine committed spawn intent "
    "result minted by the issuance service over proven durable facts"
)

_NOT_GENUINE_PROOF_TEXT = (
    "the supplied value is not an exact genuine spawn effect proof "
    "minted by the verifier over proven durable facts"
)

_NOT_GENUINE_REQUEST_TEXT = (
    "verify_spawn_terminal_inventory requires a "
    "VerifySidecarSpawnTerminalInventoryRequest carrying one genuine "
    "committed c4a spawn intent result and one genuine c4b3b terminal "
    "effect proof per descriptor unit"
)

_SHAPE_BOUND_TEXT = (
    "the spawn terminal inventory exceeds a fixed verification "
    "cardinality limit; the input rejects and is never truncated or "
    "split"
)

_INVENTORY_RELATION_TEXT = (
    "the supplied proofs are not exactly one genuine terminal proof "
    "per descriptor unit: missing, extra, or duplicate units reject "
    "the whole inventory"
)

_LINEAGE_MISMATCH_TEXT = (
    "a supplied proof's authorization/provider-request scene does not "
    "equal this spawn intent result's exact lineage"
)

_HANDLE_ALIASING_TEXT = (
    "two accepted units carry the same external handle; repeated "
    "accepted handles reject the whole inventory"
)

_SOURCE_FAILURE_TEXT = (
    "the spawn terminal inventory source failed; no inventory can be "
    "verified"
)

_SOURCE_INTERFACE_TEXT = (
    "the spawn terminal inventory source interface failed; no "
    "inventory can be verified"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no spawn terminal inventory can be verified"
)

_SCENE_SHORT_TEXT = (
    "the durable chain ends before the sequence-3 SPAWN INTENT "
    "boundary; no spawn terminal inventory can be verified"
)

_SCENE_ADVANCED_TEXT = (
    "the durable chain has advanced past the sequence-3 SPAWN INTENT "
    "boundary; no spawn terminal inventory can be verified"
)

_SCENE_MISMATCH_TEXT = (
    "the durable occurrence/parent/checkpoint scene does not equal the "
    "genuine spawn intent result's complete expected prefix"
)

_SCENE_CORRUPT_TEXT = (
    "the durable occurrence scene is malformed; no spawn terminal "
    "inventory can be verified"
)

_UNPROVEN_EVIDENCE_TEXT = (
    "a supplied terminal proof does not re-verify against this exact "
    "source; no spawn terminal inventory is returned"
)

_REPLAY_MISMATCH_TEXT = (
    "the freshly verified terminal proof does not equal the supplied "
    "proof in complete semantics; no spawn terminal inventory is "
    "returned"
)

_NOT_GENUINE_INVENTORY_TEXT = (
    "the supplied value is not an exact genuine spawn terminal "
    "inventory minted by the verifier over proven durable facts"
)

_INVENTORY_MINT_TEXT = (
    "a spawn terminal inventory is minted only by the verifier over "
    "proven durable facts"
)

_INVENTORY_CAPABILITY_MATCH_TEXT = (
    "the spawn terminal-inventory capability does not match this "
    "inventory's complete semantics"
)

_INVENTORY_CAPABILITY_BIND_TEXT = (
    "the spawn terminal-inventory capability is bound to exactly one "
    "genuine inventory"
)

_INVENTORY_CAPABILITY_IMMUTABLE_TEXT = (
    "the inventory capability is immutable"
)

_INVENTORY_CAPABILITY_NOT_SERIALIZABLE_TEXT = (
    "the inventory capability is not serializable"
)


class SidecarSpawnTerminalInventoryClassification(StrEnum):
    """The closed classification of one complete terminal inventory.

    ``all_accepted`` means only that every exact descriptor unit has
    accepted effect truth. ``rejected_units`` means at least one unit
    is rejected — an entirely rejected inventory remains
    ``rejected_units`` — and still preserves the accepted units with
    their exact handles alongside rejected units without handles; any
    rejected unit blocks successful SPAWN completion eligibility.
    ``empty`` explicitly means the genuine committed descriptor
    contains no units and the proof tuple is empty; it is not vacuous
    accepted success or a completion recommendation. No member appends
    sequence 4, grants dispatch, or proves child success.
    """

    ALL_ACCEPTED = "all_accepted"
    REJECTED_UNITS = "rejected_units"
    EMPTY = "empty"


class SidecarSpawnTerminalInventoryRejection(Exception):
    """One typed fixed-secret-safe fail-closed inventory outcome.

    The fixed message text names only the failure category: invalid
    input, inventory mismatch, stale/absent scene, or unproven durable
    evidence. No rejected value, handle, id, fingerprint, payload, or
    source exception text is ever echoed, and ``from None`` at every
    raise site suppresses exception chaining.
    """


@dataclass(frozen=True, slots=True, repr=False)
class VerifySidecarSpawnTerminalInventoryRequest:
    """One immutable descriptor-scoped inventory verification request.

    Every field is a pure expectation with zero authority: the exact
    genuine committed c4a result and the exact bounded tuple of genuine
    c4b3b terminal proofs, in any permutation. Construction rejects
    wrong/subclass/duck/container types before inspecting values,
    applies the fixed cardinality limits before recursive predecessor
    validation, reruns the complete c4a and c4b3b constructors and
    one-object capability invariants, requires exactly one genuine
    proof per descriptor unit with complete lineage equality and no
    repeated accepted handles, and derives the canonical descriptor
    order without mutating the input tuple. No scene, route, packet,
    output, unit-count, policy, time, status, handle, fingerprint, or
    identifier override is exposed. The fixed ``repr`` carries no
    value-bearing text.
    """

    spawn_intent_result: SidecarSpawnIntentResult
    proofs: tuple[SidecarSpawnEffectProof, ...]

    _REPR_TEXT = "<sidecar spawn terminal-inventory verification request>"

    def __post_init__(self) -> None:
        _prevalidate_request(self.spawn_intent_result, self.proofs)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarSpawnTerminalInventoryReadSource(Protocol):
    """The narrow read-only inventory source protocol (V3-04V3c4c1).

    One trusted strict durable read boundary exposing exactly the
    existing occurrence read and the three existing strict c4b2/c4b3a
    reads the per-unit c4b3b verifier already consumes. There is no
    write, provider, query, mutation port, raw row, SQL, connection,
    clock, or second store on this surface; these separate reads are
    advisory observations, not an atomic snapshot or current-parent
    fence.
    """

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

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


# -- prevalidation: shape, cardinality, genuineness, lineage -----------------------


def _prevalidate_request(
    result: SidecarSpawnIntentResult,
    proofs: tuple[SidecarSpawnEffectProof, ...],
) -> tuple[SidecarSpawnEffectProof, ...]:
    """The one shared request validation; returns canonical order.

    The single source of truth run at request construction and again
    at verifier entry: exact types before values, fixed cardinality
    limits before any recursive predecessor constructor replay, the
    complete genuine c4a and per-proof c4b3b revalidation, and the
    complete lineage/set-equality matrix ending in the canonical
    descriptor-ordinal ordering of the proofs.
    """

    _require_bounded_request_shape(result, proofs)
    _validate_genuine_spawn_intent_result(result)
    for proof in proofs:
        try:
            _validate_genuine_spawn_effect_proof(proof)
        except Exception:
            _reject(_NOT_GENUINE_PROOF_TEXT)
    return _prove_inventory_relation(result, proofs)


def _require_bounded_request_shape(
    result: SidecarSpawnIntentResult,
    proofs: tuple[SidecarSpawnEffectProof, ...],
) -> None:
    """Reject wrong types and over-bound shapes before any replay.

    Every container is exact-type-checked and cardinality-bounded
    before it or any nested value is traversed, replayed, or
    serialized: the proof count before the tuple iteration, the
    descriptor units and per-unit outputs, the related c4a manifest
    work-item/task/task-output containers before the c4a constructor
    replay walks them, and every carried proof's reconciliation
    history (the predecessor's fixed maximum) before the delegated
    c4b3b replay or any canonical serialization reaches it. The exact
    nested frozen constructors — manifest work items, tasks, route and
    blind-packet refs, output expectations, and descriptor units with
    their outputs — are then explicitly rerun, so a reflectively
    mutated nested field or an equal-content exact-type impostor (for
    example a string subclass) rejects here regardless of what any
    inherited comparison would admit.
    """

    if type(result) is not SidecarSpawnIntentResult:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    if type(proofs) is not tuple:
        _reject("proofs must be a tuple of spawn effect proofs")
    if len(proofs) > SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS:
        _reject(_SHAPE_BOUND_TEXT)
    for proof in proofs:
        if type(proof) is not SidecarSpawnEffectProof:
            _reject("proofs items must be SidecarSpawnEffectProof values")
        history = proof.reconciliation_history
        if type(history) is not tuple or (
            len(history)
            > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
        ):
            _reject(_SHAPE_BOUND_TEXT)
        _preflight_proof_containers(proof)
    descriptor = result.descriptor
    if type(descriptor) is not SidecarSpawnIntentDescriptor:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    units = descriptor.spawn_units
    if type(units) is not tuple or (
        len(units) > SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS
    ):
        _reject(_SHAPE_BOUND_TEXT)
    for unit in units:
        if type(unit) is not SidecarSpawnUnitDescriptor:
            _reject(_NOT_GENUINE_RESULT_TEXT)
        _require_bounded_outputs(unit.outputs, _NOT_GENUINE_RESULT_TEXT)
        try:
            SidecarSpawnUnitDescriptor.__post_init__(unit)
        except Exception:
            _reject(_NOT_GENUINE_RESULT_TEXT)
    # The related c4a manifest containers are bounded and their exact
    # nested constructors rerun before the c4a constructor replay
    # walks them.
    try:
        manifest = result.prepare_completion.proof.manifest
    except Exception:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    if type(manifest) is not DailyReviewSidecarPrepareManifest:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    work_items = manifest.work_items
    if type(work_items) is not tuple or (
        len(work_items) > SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS
    ):
        _reject(_SHAPE_BOUND_TEXT)
    for item in work_items:
        if type(item) is not SidecarPrepareWorkItem:
            _reject(_NOT_GENUINE_RESULT_TEXT)
        tasks = item.tasks
        if type(tasks) is not tuple or (
            len(tasks)
            > SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM
        ):
            _reject(_SHAPE_BOUND_TEXT)
        for task in tasks:
            if type(task) is not SidecarPrepareTask:
                _reject(_NOT_GENUINE_RESULT_TEXT)
            _require_bounded_outputs(
                task.outputs, _NOT_GENUINE_RESULT_TEXT
            )
            if type(task.route) is not SidecarPrepareRouteRef:
                _reject(_NOT_GENUINE_RESULT_TEXT)
            if type(task.blind_packet) is not SidecarPrepareBlindPacketRef:
                _reject(_NOT_GENUINE_RESULT_TEXT)
            try:
                SidecarPrepareRouteRef.__post_init__(task.route)
                SidecarPrepareBlindPacketRef.__post_init__(task.blind_packet)
                SidecarPrepareTask.__post_init__(task)
            except Exception:
                _reject(_NOT_GENUINE_RESULT_TEXT)
        try:
            SidecarPrepareWorkItem.__post_init__(item)
        except Exception:
            _reject(_NOT_GENUINE_RESULT_TEXT)


def _require_bounded_outputs(outputs: object, rejection: str) -> None:
    """Bound one nested output container and rerun its constructors.

    The fixed per-unit output limit applies to every output container
    this boundary traverses — descriptor units, manifest tasks, and
    the carried proofs' nested provider and reconciliation request
    containers —
    before any delegated predecessor replay or serialization walks
    it; every item must be the exact frozen output class and re-prove
    its own constructor, so an equal-content exact-type impostor
    rejects too.
    """

    if type(outputs) is not tuple or (
        len(outputs)
        > SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT
    ):
        _reject(_SHAPE_BOUND_TEXT)
    for output in outputs:
        if type(output) is not SidecarPrepareOutputExpectation:
            _reject(rejection)
        try:
            SidecarPrepareOutputExpectation.__post_init__(output)
        except Exception:
            _reject(rejection)


def _preflight_proof_containers(proof: SidecarSpawnEffectProof) -> None:
    """Preflight a proof's nested c4b2/c4b3a request containers.

    Walks the exact predecessor value classes down to the nested
    provider request of the carried c4b2 authorization and the
    canonical reconciliation request embedded in every carried history
    observation, bounding and constructor-revalidating both output
    tuples before the delegated c4b3b genuine-proof handoff or any
    canonical serialization can traverse them: an oversized or
    impostor-hostile nested request never reaches predecessor
    delegation.
    """

    attempt_record = proof.attempt_record
    if type(attempt_record) is not SidecarSpawnProviderAttemptRecord:
        _reject(_NOT_GENUINE_PROOF_TEXT)
    authorization = attempt_record.authorization
    if type(authorization) is not SidecarSpawnProviderAttempt:
        _reject(_NOT_GENUINE_PROOF_TEXT)
    provider_request = authorization.provider_request
    if type(provider_request) is not SidecarSpawnProviderRequest:
        _reject(_NOT_GENUINE_PROOF_TEXT)
    _require_bounded_outputs(
        provider_request.outputs, _NOT_GENUINE_PROOF_TEXT
    )
    for history_record in proof.reconciliation_history:
        if type(history_record) is not (
            SidecarSpawnProviderReconciliationObservationRecord
        ):
            _reject(_NOT_GENUINE_PROOF_TEXT)
        observation = history_record.observation
        if type(observation) is not (
            SidecarSpawnProviderReconciliationObservation
        ):
            _reject(_NOT_GENUINE_PROOF_TEXT)
        request = observation.request
        if type(request) is not (
            SidecarSpawnProviderReconciliationRequest
        ):
            _reject(_NOT_GENUINE_PROOF_TEXT)
        _require_bounded_outputs(request.outputs, _NOT_GENUINE_PROOF_TEXT)


def _validate_genuine_spawn_intent_result(
    result: SidecarSpawnIntentResult,
) -> None:
    """Module-private genuine c4a-result revalidation (V3-04V3c4c1).

    Requires the exact :class:`SidecarSpawnIntentResult` class — never
    a subclass, clone, replacement, mapping, tuple, or duck type —
    carrying the exact committed disposition, and re-runs the c4a
    class's own complete ``__post_init__`` single source of truth over
    the supplied value's current fields: the genuine c3c completion
    revalidation, the canonical descriptor re-derivation and equality,
    the committed sequence-3 record matrix, and the private one-object
    capability bound to exactly that object. Every failure normalizes
    to the one fixed secret-safe rejection with suppressed chaining.
    """

    if type(result) is not SidecarSpawnIntentResult:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    if result.disposition is not SidecarSpawnIntentDisposition.COMMITTED:
        _reject(_NOT_GENUINE_RESULT_TEXT)
    try:
        SidecarSpawnIntentResult.__post_init__(result)
    except Exception:
        _reject(_NOT_GENUINE_RESULT_TEXT)


def _prove_inventory_relation(
    result: SidecarSpawnIntentResult,
    proofs: tuple[SidecarSpawnEffectProof, ...],
) -> tuple[SidecarSpawnEffectProof, ...]:
    """Prove exact set equality and complete lineage; canonicalize.

    Every proof's authorization/provider-request scene is compared to
    this c4a result field by field — occurrence, complete parent
    identity and fingerprint, the sequence-3 checkpoint
    id/fingerprint/operation/idempotency, the descriptor
    contract/id/fingerprint/count, the global/work-item/task ordinals,
    the unit id/fingerprint, the work-item id/digest, task id/spec
    digest, route id/digest, blind-packet id/digest, and the exact
    ordered output id/contract/schema tuple — and every unit must be
    covered exactly once: missing, extra, duplicate (two equal genuine
    replay objects included), foreign, or conflicting proofs reject,
    and repeated accepted handles across units reject. Returns the
    proofs in canonical descriptor ordinal order; the input tuple is
    never silently deduplicated.
    """

    descriptor = result.descriptor
    units = descriptor.spawn_units
    checkpoint = result.checkpoint
    if len(proofs) != len(units):
        _reject(_INVENTORY_RELATION_TEXT)
    unit_slots: dict[str, tuple[int, SidecarSpawnUnitDescriptor]] = {
        unit.unit_id: (index, unit)
        for index, unit in enumerate(units)
    }
    ordered: list[SidecarSpawnEffectProof | None] = [None] * len(units)
    seen_handles: set[str] = set()
    for proof in proofs:
        request = proof.attempt_record.authorization.provider_request
        unit_id = request.unit_id
        if unit_id not in unit_slots:
            _reject(_INVENTORY_RELATION_TEXT)
        index, unit = unit_slots[unit_id]
        if ordered[index] is not None:
            _reject(_INVENTORY_RELATION_TEXT)
        if (
            request.occurrence_id != descriptor.occurrence_id
            or request.parent_job_identity != descriptor.parent_job_identity
            or request.parent_job_fingerprint
            != descriptor.parent_job_fingerprint
            or request.spawn_intent_checkpoint_id
            != checkpoint.checkpoint_id
            or request.spawn_intent_fingerprint
            != checkpoint.semantic_fingerprint
            or request.spawn_intent_operation_key
            != checkpoint.operation_key
            or request.spawn_intent_idempotency_key
            != checkpoint.idempotency_key
            or request.descriptor_contract_version
            != descriptor.descriptor_contract_version
            or request.descriptor_id != descriptor.descriptor_id
            or request.descriptor_fingerprint
            != descriptor.descriptor_fingerprint
            or request.descriptor_unit_count != len(units)
            or request.unit_ordinal != unit.ordinal
            or request.work_item_ordinal != unit.work_item_ordinal
            or request.task_ordinal != unit.task_ordinal
            or request.unit_fingerprint != unit.unit_fingerprint
            or request.work_item_id != unit.work_item_id
            or request.work_item_semantic_sha256
            != unit.work_item_semantic_sha256
            or request.task_id != unit.task_id
            or request.task_spec_sha256 != unit.task_spec_sha256
            or request.route_id != unit.route_id
            or request.route_fingerprint != unit.route_fingerprint
            or request.blind_packet_id != unit.blind_packet_id
            or request.blind_packet_sha256 != unit.blind_packet_sha256
            or request.outputs != unit.outputs
        ):
            _reject(_LINEAGE_MISMATCH_TEXT)
        if proof.effect_disposition is (
            SidecarSpawnEffectDisposition.ACCEPTED
        ):
            handle = proof.justified_external_handle
            if handle in seen_handles:
                _reject(_HANDLE_ALIASING_TEXT)
            seen_handles.add(handle)
        ordered[index] = proof
    return tuple(ordered)


def _derive_classification(
    units: tuple[SidecarSpawnUnitDescriptor, ...],
    proofs: tuple[SidecarSpawnEffectProof, ...],
) -> SidecarSpawnTerminalInventoryClassification:
    """Derive the closed classification from the verified proofs."""

    if not units:
        return SidecarSpawnTerminalInventoryClassification.EMPTY
    for proof in proofs:
        if proof.effect_disposition is not (
            SidecarSpawnEffectDisposition.ACCEPTED
        ):
            return SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
    return SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED


# -- the module-private verifier capability ----------------------------------------


class _InventoryMintToken:
    """Module-private construction token for the verifier capability."""

    __slots__ = ()


_INVENTORY_MINT_TOKEN = _InventoryMintToken()


class _InventoryCapability:
    """Module-private verifier capability minted only by this module.

    Bound by object identity to the complete immutable public semantics
    of exactly one original :class:`SidecarSpawnTerminalInventory` and
    to that one inventory object: the one genuine construction performs
    the first and only bind, revalidating that same original object is
    no-op, and every other object — a second equal-semantics value, an
    exact-class clone, a ``dataclasses.replace`` reconstruction, or a
    reflectively mutated field — carries no authority. Immutable under
    ordinary supported Python operations and non-serializable; like
    every boundary here this is a supported-Python-API marker, not a
    sandbox against reflection.
    """

    __slots__ = (
        "_inventory_contract_version",
        "_verifier_version",
        "_spawn_intent_result",
        "_proofs",
        "_classification",
        "_inventory_fingerprint",
        "_inventory_id",
        "_inventory",
    )

    def __init__(
        self,
        token: _InventoryMintToken,
        *,
        inventory_contract_version: int,
        verifier_version: int,
        spawn_intent_result: SidecarSpawnIntentResult,
        proofs: tuple[SidecarSpawnEffectProof, ...],
        classification: SidecarSpawnTerminalInventoryClassification,
        inventory_fingerprint: str,
        inventory_id: str,
    ) -> None:
        if token is not _INVENTORY_MINT_TOKEN:
            _reject(_INVENTORY_MINT_TEXT)
        object.__setattr__(
            self, "_inventory_contract_version", inventory_contract_version
        )
        object.__setattr__(self, "_verifier_version", verifier_version)
        object.__setattr__(
            self, "_spawn_intent_result", spawn_intent_result
        )
        object.__setattr__(self, "_proofs", proofs)
        object.__setattr__(self, "_classification", classification)
        object.__setattr__(
            self, "_inventory_fingerprint", inventory_fingerprint
        )
        object.__setattr__(self, "_inventory_id", inventory_id)
        object.__setattr__(self, "_inventory", None)

    def _bind_inventory(
        self, inventory: SidecarSpawnTerminalInventory
    ) -> None:
        """Claim this capability for exactly one genuine inventory."""

        bound = self._inventory
        if bound is None:
            object.__setattr__(self, "_inventory", inventory)
        elif bound is not inventory:
            _reject(_INVENTORY_CAPABILITY_BIND_TEXT)

    def _matches(self, inventory: SidecarSpawnTerminalInventory) -> bool:
        """Whether every public inventory field equals the snapshot."""

        return (
            self._inventory_contract_version
            == inventory.inventory_contract_version
            and self._verifier_version == inventory.verifier_version
            and self._spawn_intent_result
            == inventory.spawn_intent_result
            and self._proofs == inventory.proofs
            and self._classification == inventory.classification
            and self._inventory_fingerprint
            == inventory.inventory_fingerprint
            and self._inventory_id == inventory.inventory_id
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_INVENTORY_CAPABILITY_IMMUTABLE_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_INVENTORY_CAPABILITY_IMMUTABLE_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_INVENTORY_CAPABILITY_NOT_SERIALIZABLE_TEXT)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarSpawnTerminalInventory:
    """One immutable content-addressed terminal spawn inventory.

    Carries the exact inventory/verifier contract versions, the one
    genuine c4a committed result, the freshly verified genuine c4b3b
    proofs in canonical descriptor order, the derived closed
    classification, and the separately domain-separated inventory
    fingerprint and id. Construction reruns the complete request
    prevalidation, requires the proofs already in canonical order,
    re-derives the classification and both identities, and requires
    the module-private verifier capability bound to exactly those
    semantics and exactly one original object — so direct
    construction, clones, replacements, subclasses,
    ``dataclasses.replace`` copies, serialized reconstructions, copied
    or reused capabilities, and reflectively mutated nested values all
    reject. The capability is excluded from ``repr``, equality, and
    hash. A valid inventory asserts only the narrow descriptor-scoped
    terminal-proof contract of this module: nothing about sequence-4
    completion, child jobs, agent-result validity, #260, #229, GREEN,
    or production.
    """

    inventory_contract_version: int
    verifier_version: int
    spawn_intent_result: SidecarSpawnIntentResult
    proofs: tuple[SidecarSpawnEffectProof, ...]
    classification: SidecarSpawnTerminalInventoryClassification
    inventory_fingerprint: str
    inventory_id: str
    _capability: _InventoryCapability | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    _REPR_TEXT = "<genuine sidecar spawn terminal inventory>"

    def __post_init__(self) -> None:
        if (
            type(self.inventory_contract_version) is not int
            or self.inventory_contract_version
            != SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
        ):
            _reject(
                "inventory_contract_version must be the exact spawn "
                "terminal inventory contract version"
            )
        if (
            type(self.verifier_version) is not int
            or self.verifier_version
            != SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION
        ):
            _reject(
                "verifier_version must be the exact spawn terminal "
                "inventory verifier version"
            )
        if type(self.classification) is not (
            SidecarSpawnTerminalInventoryClassification
        ):
            _reject(
                "classification must be a spawn terminal inventory "
                "classification member"
            )
        _require_hex64(
            "inventory_fingerprint", self.inventory_fingerprint
        )
        _require_inventory_id("inventory_id", self.inventory_id)
        _require_bounded_request_shape(
            self.spawn_intent_result, self.proofs
        )
        _validate_genuine_spawn_intent_result(self.spawn_intent_result)
        for proof in self.proofs:
            try:
                _validate_genuine_spawn_effect_proof(proof)
            except Exception:
                _reject(_NOT_GENUINE_PROOF_TEXT)
        # The two carried predecessor records are re-proven through
        # their own and their evidence refs' exact frozen constructors
        # before any canonical hashing of the seal: a reflectively
        # mutated field, recorded time, or equal-content exact-type
        # impostor nested inside either record rejects here.
        completion_record = (
            self.spawn_intent_result.prepare_completion.checkpoint
        )
        intent_record = self.spawn_intent_result.checkpoint
        try:
            SidecarCheckpointRecord.__post_init__(completion_record)
            SidecarCheckpointRecord.__post_init__(intent_record)
            for evidence in (
                *completion_record.evidence,
                *intent_record.evidence,
            ):
                SidecarEvidenceRef.__post_init__(evidence)
        except Exception:
            _reject(_NOT_GENUINE_RESULT_TEXT)
        if self.proofs != _prove_inventory_relation(
            self.spawn_intent_result, self.proofs
        ):
            _reject(
                "the inventory proofs must be in canonical descriptor "
                "order"
            )
        if (
            self.classification
            != _derive_classification(
                self.spawn_intent_result.descriptor.spawn_units, self.proofs
            )
        ):
            _reject(
                "classification must be the derivation of the verified "
                "proofs"
            )
        if (
            _sha256_hex(
                _canonical_dumps(
                    _inventory_fingerprint_payload(
                        inventory_contract_version=(
                            self.inventory_contract_version
                        ),
                        verifier_version=self.verifier_version,
                        spawn_intent_result=self.spawn_intent_result,
                        proofs=self.proofs,
                        classification=self.classification,
                    )
                )
            )
            != self.inventory_fingerprint
        ):
            _reject(
                "inventory_fingerprint must match the canonical "
                "inventory payload"
            )
        if (
            _derive_inventory_id(
                occurrence_id=(
                    self.spawn_intent_result.descriptor.occurrence_id
                ),
                descriptor_id=(
                    self.spawn_intent_result.descriptor.descriptor_id
                ),
                inventory_fingerprint=self.inventory_fingerprint,
            )
            != self.inventory_id
        ):
            _reject(
                "inventory_id must be derived from the exact inventory "
                "scene"
            )
        if type(self._capability) is not _InventoryCapability:
            _reject(_INVENTORY_MINT_TEXT)
        capability = self._capability
        if not capability._matches(self):
            _reject(_INVENTORY_CAPABILITY_MATCH_TEXT)
        # The one-object bind: only the exact inventory class claims
        # the binding; a subclass constructs unbound exactly as before
        # and stays rejected by every exact-class gate downstream.
        if type(self) is SidecarSpawnTerminalInventory:
            capability._bind_inventory(self)

    def __repr__(self) -> str:
        return self._REPR_TEXT


def _validate_genuine_spawn_terminal_inventory(
    inventory: SidecarSpawnTerminalInventory,
) -> None:
    """Module-private genuine-inventory validation handoff
    (V3-04V3c4c1).

    The minimum private handoff a future separately reviewed
    sequence-4 boundary consumes before any durable read or append
    attempt. It is not exported from ``trader.application`` and is not
    a second constructor: it requires the exact
    :class:`SidecarSpawnTerminalInventory` class and re-runs the
    complete frozen invariants from their single source of truth, the
    class's own ``__post_init__``, over the supplied value's current
    fields — every request prevalidation, canonical ordering,
    classification, both identity re-derivations, and the private
    capability bound to exactly those semantics and that one object.
    Every validation failure normalizes to the one typed fixed
    secret-safe rejection with suppressed chaining. It mints nothing
    and adds no completion behavior.
    """

    if type(inventory) is not SidecarSpawnTerminalInventory:
        _reject_typed(_NOT_GENUINE_INVENTORY_TEXT)
    try:
        SidecarSpawnTerminalInventory.__post_init__(inventory)
    except Exception:
        _reject_typed(_NOT_GENUINE_INVENTORY_TEXT)


# -- the one read-only verifier -----------------------------------------------------


class SidecarSpawnTerminalInventoryVerifier:
    """The one read-only descriptor-scoped inventory verifier.

    Constructed over one injected
    :class:`SidecarSpawnTerminalInventoryReadSource`. One
    ``verify_spawn_terminal_inventory`` invocation performs the bounded
    flow of the frozen contract: strict request prevalidation, the one
    strict occurrence read with the complete chain-ending sequence-3
    prefix proof (empty inventory stops here), then — strictly in
    canonical descriptor order — the unchanged c4b3b verifier invoked
    once per supplied proof over this same source using the carried
    exact expected attempt/outcome pair, requiring complete semantic
    equality including content address and recorded times, and the one
    service mint of the inventory over the freshly verified proofs.
    Any read failure, missing or different row, changed history,
    corruption, or reported commit uncertainty rejects with no
    inventory and no retry; no provider/query/mutation port is called
    and no write is ever performed.
    """

    def __init__(
        self, source: SidecarSpawnTerminalInventoryReadSource
    ) -> None:
        # The interface capture itself is a hostile boundary: a source
        # attribute may be any raising property, so every capture
        # failure is normalized to the one fixed suppressed error
        # before any source text can travel.
        try:
            captured = {
                name: callable(getattr(source, name, None))
                for name in (
                    "get",
                    "get_spawn_provider_attempt",
                    "get_spawn_provider_outcome",
                    "list_spawn_provider_reconciliations",
                )
            }
        except Exception:
            raise TypeError(_SOURCE_INTERFACE_TEXT) from None
        for name, is_callable in captured.items():
            if not is_callable:
                raise TypeError(
                    "SidecarSpawnTerminalInventoryVerifier requires a "
                    f"source exposing {name}"
                ) from None
        self._source = source

    def verify_spawn_terminal_inventory(
        self, request: VerifySidecarSpawnTerminalInventoryRequest
    ) -> SidecarSpawnTerminalInventory:
        """Prove one complete descriptor terminal inventory, or fail."""

        if type(request) is not (
            VerifySidecarSpawnTerminalInventoryRequest
        ):
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        try:
            _prevalidate_request(
                request.spawn_intent_result, request.proofs
            )
        except Exception:
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        result = request.spawn_intent_result
        occurrence_id = result.occurrence_id
        occurrence = self._read_occurrence(occurrence_id)
        if occurrence is None:
            _reject_typed(_ABSENT_OCCURRENCE_TEXT)
        _validate_durable_scene(result, occurrence)
        canonical = _prove_inventory_relation(result, request.proofs)
        # The delegated c4b3b verifier re-captures the same source
        # interface at its own construction; that repeated capture is
        # wrapped here too, so a raising source property can never
        # leak through the delegated constructor either.
        try:
            verifier = SidecarSpawnEffectVerifier(self._source)
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)
        fresh_proofs: list[SidecarSpawnEffectProof] = []
        for proof in canonical:
            try:
                fresh = verifier.verify_spawn_effect(
                    VerifySidecarSpawnEffectRequest(
                        attempt_record=proof.attempt_record,
                        outcome_record=proof.outcome_record,
                    )
                )
            except Exception:
                _reject_typed(_UNPROVEN_EVIDENCE_TEXT)
            if fresh != proof:
                _reject_typed(_REPLAY_MISMATCH_TEXT)
            fresh_proofs.append(fresh)
        proofs = tuple(fresh_proofs)
        classification = _derive_classification(
            result.descriptor.spawn_units, proofs
        )
        fingerprint = _sha256_hex(
            _canonical_dumps(
                _inventory_fingerprint_payload(
                    inventory_contract_version=(
                        SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
                    ),
                    verifier_version=(
                        SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION
                    ),
                    spawn_intent_result=result,
                    proofs=proofs,
                    classification=classification,
                )
            )
        )
        inventory_id = _derive_inventory_id(
            occurrence_id=occurrence_id,
            descriptor_id=result.descriptor.descriptor_id,
            inventory_fingerprint=fingerprint,
        )
        inventory = SidecarSpawnTerminalInventory(
            inventory_contract_version=(
                SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
            ),
            verifier_version=(
                SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION
            ),
            spawn_intent_result=result,
            proofs=proofs,
            classification=classification,
            inventory_fingerprint=fingerprint,
            inventory_id=inventory_id,
            _capability=_InventoryCapability(
                _INVENTORY_MINT_TOKEN,
                inventory_contract_version=(
                    SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
                ),
                verifier_version=(
                    SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION
                ),
                spawn_intent_result=result,
                proofs=proofs,
                classification=classification,
                inventory_fingerprint=fingerprint,
                inventory_id=inventory_id,
            ),
        )
        # One final complete self-revalidation of the minted inventory.
        SidecarSpawnTerminalInventory.__post_init__(inventory)
        return inventory

    def _read_occurrence(
        self, occurrence_id: str
    ) -> DailyReviewSidecarOccurrence | None:
        """Run the one strict occurrence read; suppress source text."""

        try:
            return self._source.get(occurrence_id)
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)


def _validate_durable_scene(
    result: SidecarSpawnIntentResult,
    occurrence: DailyReviewSidecarOccurrence,
) -> None:
    """Prove the exact chain-ending sequence-3 scene; fail closed.

    Requires the exact occurrence class and constructor, exact-class
    constructor-valid checkpoint records, the complete ordered chain
    validation, the immutable parent fingerprint **reconstructed**
    from the parent snapshot through the public pure helper (a
    repeated fingerprint string over a mutated parent job rejects),
    per-record checkpoint semantic-fingerprint and checkpoint-id
    recomputation through the public pure helpers (so a replaced
    authorized attempt count, occurrence time, idempotency key, or
    predecessor pair never survives beside a stale digest or id), a
    current chain ending at exactly sequence 3, the complete expected
    prefix — the sequence-1 PREPARE intent's recomputed semantics plus
    its existing proof-bound fields (its store-observed recorded time
    is not carried by the c3b proof and is deliberately not claimed as
    an anchored expectation), and the complete available sequence-2
    and sequence-3 records including their recorded times equal to the
    exact carried predecessor records — and a reconstructing canonical
    continuation projection. Current parent status, attempt, and lease
    are deliberately not execution authority here.
    """

    if type(occurrence) is not DailyReviewSidecarOccurrence:
        _reject_typed(_SCENE_CORRUPT_TEXT)
    # The checkpoint container is exact-type-checked and count-bounded
    # before any constructor or validator traverses it: an oversized
    # hostile source value never triggers unbounded record
    # constructors. The bound is the length of the one fixed
    # phase/kind chain a valid occurrence prefix can never exceed.
    checkpoints = occurrence.checkpoints
    if type(checkpoints) is not tuple or len(checkpoints) > len(
        SIDECAR_CHECKPOINT_SEQUENCE
    ):
        _reject_typed(_SCENE_CORRUPT_TEXT)
    try:
        DailyReviewSidecarOccurrence.__post_init__(occurrence)
        DomainJob.__post_init__(occurrence.parent_job)
        for record in checkpoints:
            SidecarCheckpointRecord.__post_init__(record)
        validate_sidecar_checkpoint_chain(
            occurrence.checkpoints,
            occurrence_id=occurrence.occurrence_id,
            parent_job_id=occurrence.parent_job.identity.job_id,
            parent_job=occurrence.parent_job,
        )
    except Exception:
        _reject_typed(_SCENE_CORRUPT_TEXT)
    descriptor = result.descriptor
    if (
        occurrence.occurrence_id != descriptor.occurrence_id
        or occurrence.parent_job.identity != descriptor.parent_job_identity
        or occurrence.parent_job_fingerprint
        != descriptor.parent_job_fingerprint
        or daily_review_sidecar_parent_fingerprint(occurrence.parent_job)
        != occurrence.parent_job_fingerprint
    ):
        _reject_typed(_SCENE_MISMATCH_TEXT)
    if len(checkpoints) < _SPAWN_INTENT_SEQUENCE:
        _reject_typed(_SCENE_SHORT_TEXT)
    if len(checkpoints) > _SPAWN_INTENT_SEQUENCE:
        _reject_typed(_SCENE_ADVANCED_TEXT)
    for record in checkpoints:
        # The recomputed semantic fingerprint covers every boundary
        # semantic — including the authorized attempt count and the
        # occurrence time — and the derived id additionally binds the
        # idempotency key, so no field substitution survives beside a
        # stale digest or id. recorded_at is store-observed replay
        # time and never carries semantics.
        try:
            semantic_fingerprint = sidecar_checkpoint_semantic_fingerprint(
                occurrence_id=record.occurrence_id,
                parent_job_id=record.parent_job_id,
                sequence=record.sequence,
                phase=record.phase,
                kind=record.kind,
                operation_key=record.operation_key,
                authorized_attempt_count=record.authorized_attempt_count,
                occurred_at=record.occurred_at,
                predecessor_checkpoint_id=record.predecessor_checkpoint_id,
                predecessor_fingerprint=record.predecessor_fingerprint,
                evidence=record.evidence,
            )
            derived_id = derive_sidecar_checkpoint_id(
                record.occurrence_id,
                record.idempotency_key,
                semantic_fingerprint,
            )
        except Exception:
            _reject_typed(_SCENE_CORRUPT_TEXT)
        if (
            semantic_fingerprint != record.semantic_fingerprint
            or derived_id != record.checkpoint_id
        ):
            _reject_typed(_SCENE_MISMATCH_TEXT)
    completion = result.prepare_completion
    completion_proof = completion.proof
    intent = checkpoints[0]
    if (
        intent.phase is not SidecarPhase.PREPARE
        or intent.kind is not SidecarCheckpointKind.INTENT
        or intent.checkpoint_id != completion_proof.intent_checkpoint_id
        or intent.semantic_fingerprint
        != completion_proof.intent_fingerprint
        or intent.idempotency_key
        != completion_proof.intent_idempotency_key
        or intent.operation_key != completion_proof.operation_key
        or intent.evidence != completion_proof.evidence
    ):
        _reject_typed(_SCENE_MISMATCH_TEXT)
    completed = checkpoints[_PREPARE_COMPLETION_SEQUENCE - 1]
    if (
        completed.sequence != _PREPARE_COMPLETION_SEQUENCE
        or completed.phase is not SidecarPhase.PREPARE
        or completed.kind is not SidecarCheckpointKind.COMPLETED
        or completed != completion.checkpoint
    ):
        _reject_typed(_SCENE_MISMATCH_TEXT)
    spawn_intent = checkpoints[_SPAWN_INTENT_SEQUENCE - 1]
    if (
        spawn_intent.sequence != _SPAWN_INTENT_SEQUENCE
        or spawn_intent.phase is not SidecarPhase.SPAWN
        or spawn_intent.kind is not SidecarCheckpointKind.INTENT
        or spawn_intent != result.checkpoint
    ):
        _reject_typed(_SCENE_MISMATCH_TEXT)
    try:
        projection = project_daily_review_sidecar_continuation(occurrence)
    except Exception:
        _reject_typed(_SCENE_CORRUPT_TEXT)
    if projection.checkpoint_count != _SPAWN_INTENT_SEQUENCE:
        _reject_typed(_SCENE_CORRUPT_TEXT)


# -- canonical payload and identity derivation -------------------------------------


def _inventory_fingerprint_payload(
    *,
    inventory_contract_version: int,
    verifier_version: int,
    spawn_intent_result: SidecarSpawnIntentResult,
    proofs: tuple[SidecarSpawnEffectProof, ...],
    classification: SidecarSpawnTerminalInventoryClassification,
) -> dict:
    """The domain-separated canonical inventory semantics payload.

    Binds the full immutable occurrence/parent/intent/descriptor scene,
    the complete available sequence-2 completion and sequence-3 spawn
    intent records — every persisted field including their recorded
    times and ordered evidence, which are immutable metadata of this
    exact scene and never an incidental read time or current-owner
    policy — and the complete canonical ordered unit-to-proof
    relation: every unit ordinal/id/fingerprint with its verified
    proof id/fingerprint/source/disposition/justified handle. The
    sequence-1 record's store-observed metadata is deliberately absent
    because the predecessor carries none of it. Predecessor payloads
    are bound transitively through content addresses whose
    constructors and relations have already independently revalidated.
    The input tuple order, mutable parent projection, capability
    identity, current time, and incidental read time never
    participate; optional handles are explicit ``null``s, never
    ambiguous omissions.
    """

    descriptor = spawn_intent_result.descriptor
    identity = descriptor.parent_job_identity
    return {
        "$schema": SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA,
        "inventory_contract_version": inventory_contract_version,
        "verifier_version": verifier_version,
        "occurrence_id": descriptor.occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": descriptor.parent_job_fingerprint,
        "prepare_completion_checkpoint": _checkpoint_record_payload(
            spawn_intent_result.prepare_completion.checkpoint
        ),
        "spawn_intent_checkpoint": _checkpoint_record_payload(
            spawn_intent_result.checkpoint
        ),
        "descriptor": {
            "descriptor_contract_version": (
                descriptor.descriptor_contract_version
            ),
            "descriptor_id": descriptor.descriptor_id,
            "descriptor_fingerprint": descriptor.descriptor_fingerprint,
            "unit_count": len(descriptor.spawn_units),
        },
        "classification": classification.value,
        "unit_proofs": [
            {
                "unit_ordinal": unit.ordinal,
                "unit_id": unit.unit_id,
                "unit_fingerprint": unit.unit_fingerprint,
                "proof_id": proof.proof_id,
                "proof_fingerprint": proof.proof_fingerprint,
                "proof_source": proof.proof_source.value,
                "effect_disposition": proof.effect_disposition.value,
                "justified_external_handle": (
                    proof.justified_external_handle
                ),
            }
            for unit, proof in zip(
                descriptor.spawn_units, proofs, strict=True
            )
        ],
    }


def _checkpoint_record_payload(record: SidecarCheckpointRecord) -> dict:
    """The complete canonical payload of one carried checkpoint record.

    Covers every persisted field of the exact record — the derived
    identities, both keys, the authorized attempt, both semantic
    times, the predecessor pair, and the complete ordered evidence —
    so a nested mutation of any of them, recorded times included,
    changes the inventory content address and fails the seal's
    re-derivation.
    """

    return {
        "checkpoint_id": record.checkpoint_id,
        "schema_version": record.schema_version,
        "occurrence_id": record.occurrence_id,
        "parent_job_id": record.parent_job_id,
        "sequence": record.sequence,
        "phase": record.phase.value,
        "kind": record.kind.value,
        "idempotency_key": record.idempotency_key,
        "operation_key": record.operation_key,
        "semantic_fingerprint": record.semantic_fingerprint,
        "authorized_attempt_count": record.authorized_attempt_count,
        "occurred_at": record.occurred_at.isoformat(),
        "recorded_at": record.recorded_at.isoformat(),
        "predecessor_checkpoint_id": record.predecessor_checkpoint_id,
        "predecessor_fingerprint": record.predecessor_fingerprint,
        "evidence": [
            {"ref": item.ref, "sha256": item.sha256}
            for item in record.evidence
        ],
    }


def _derive_inventory_id(
    *,
    occurrence_id: str,
    descriptor_id: str,
    inventory_fingerprint: str,
) -> str:
    """Derive the deterministic opaque terminal inventory id.

    SHA-256 over a separate domain-separated canonical object binding
    the exact occurrence id, descriptor id, and inventory fingerprint,
    carrying the opaque fixed prefix. Canonical JSON, never delimiter
    concatenation, and a domain separator distinct from the
    fingerprint schema, so exact replay produces the same id and any
    scene, unit, proof, or handle change produces a different or
    invalid id.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA,
        "occurrence_id": occurrence_id,
        "descriptor_id": descriptor_id,
        "inventory_fingerprint": inventory_fingerprint,
    }
    return SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX + _sha256_hex(
        _canonical_dumps(payload)
    )


def _canonical_dumps(payload: object) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_inventory_id(name: str, value: str) -> None:
    prefix = SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived spawn terminal-inventory id")


def _reject_typed(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe inventory rejection."""

    raise SidecarSpawnTerminalInventoryRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None
