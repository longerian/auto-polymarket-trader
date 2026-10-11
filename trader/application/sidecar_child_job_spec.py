"""V3-04V3d1 prospective child-job specification projection.

One isolated pure projection over the frozen contract
``docs/architecture/2026-10-11-v3-04v3d1-child-job-spec-foundation-plan.md``:
``project_sidecar_child_job_specs(completion)`` consumes exactly one
genuine committed V3-04V3c4c2 ``SidecarSpawnCompletionResult`` —
revalidated through the c4c2 module-private genuine-result handoff —
and derives one immutable ``SidecarChildJobSpec`` per canonical c4a
descriptor unit, in the descriptor's one-based ordinal order. Every
unit binds the exact genuine c4b3b ``accepted`` proof's justified
external handle. The caller supplies, filters, reorders, or overrides
no unit, proof, handle, identity, or source checkpoint.

The output is pure data, not authority to create a job. No
``DomainJob`` is constructed, written, claimed, scheduled, admitted,
started, retried, or completed; no child task, agent, or backend value
is constructed or validated; and the projection performs zero port
calls and zero IO. The bound sequence-4 checkpoint says only that
provider spawn was accepted for the descriptor; it does not prove
child execution, output validity, global completeness (#260), parent
success, or run GREEN. An accepted external handle is an opaque
provider correlation value, not semantic success or a callable
capability. This slice deliberately does not choose ``scheduled_at``,
``deadline_at``, ``max_attempts``, capacity/admission, retry, or child
lifecycle: a later separately reviewed slice must re-prove this exact
source before materializing any job and cannot treat a copied
specification as a write authorization.

The spec carries the prospective V3-02 ``JobIdentity`` for the child
under the fixed job type ``daily_review.sidecar.child`` scoped to the
parent occurrence, with ``job_id``/``idempotency_key`` derived by this
module as separately domain-separated versioned content-addressed
digests; the exact occurrence/parent identity and immutable
fingerprint; the c4a descriptor and c4c1 inventory identities and
fingerprints; the complete sequence-4 checkpoint record with its
semantic fields — authorized attempt, occurrence time, evidence, both
keys, the predecessor pair, and the store-observed ``recorded_at`` —
bound inside the spec fingerprint so a reflectively changed metadata
field beside an unchanged digest cannot alias; the exact c4a unit
descriptor; the exact c4b3b proof identity/fingerprint; and the one
justified accepted handle. It carries no schedule, deadline, attempt
count, lease, status, claim token, input ref/hash, output evidence,
error classification, or runtime reference, and it claims no
dereferenceable artifact — a c4a digest is not a materialized job
input.

Identity derivation is deterministic and single-sourced: canonical
JSON with explicit domain/version tags, sorted keys, compact
separators, and fixed UTF-8 encoding — never ``repr``, delimiter
concatenation, or a Python object hash — over the exact occurrence and
parent, the c4a descriptor, the c4c1 inventory, the c4c2 checkpoint,
the unit, the proof, the accepted handle, the fixed job type, and the
subject. ``spec_fingerprint``, ``spec_id``, ``job_id``, and
``idempotency_key`` use four distinct domain separators. There is no
clock, randomness, global registry, provider lookup, or mutable
counter: the same exact genuine source reprojects byte-identical
identities and specs, while a different unit, handle, proof,
descriptor, inventory, checkpoint, or occurrence cannot alias them.

The spec constructor rechecks exact built-in types, reruns the
complete nested frozen constructors — both identities, the unit with
each exact ordered output expectation's own constructor rerun so a
reflectively malformed nested value cannot survive beside a
self-consistently recomputed unit fingerprint, and the complete
checkpoint record with its evidence — reconstructs the checkpoint's
canonical semantic fingerprint and derived id through the public pure
helpers, enforces the fixed sidecar parent/occurrence matrix and the
fixed prospective job-identity matrix, and
re-derives every canonical identity — but it makes no claim to prove
source genuineness: direct construction and copying of a fully self-
consistent spec remain harmless pure data. Canonical identity
derivation normalizes every encoding failure — for example an
unpaired Unicode surrogate — to the one fixed value-free rejection
with suppressed chaining, at the constructor and at the public
projection boundary alike. Entry rejects every
forged, subclassed, copied, replaced, serialized, reflectively
mutated, or noncommitted completion — including a genuine zero-write
disposition, a stripped or reused capability, and nested
c4a/c4c1/c4b3b/checkpoint drift — before any spec exists, and no
source or property failure can partially return a tuple. Every
public repr and rejection is fixed and value-free: no claim token,
task/packet/output material, provider handle, id or digest, source
exception text, path, credential, or hostile sentinel is ever
rendered, and exception chaining is suppressed at this boundary. The
module imports only the standard library, public pure ``trader.jobs``
identity and checkpoint values, the public c4a unit value, the c4b3b
proof disposition, the c4c1 classification, the c4c2 committed
result/disposition with its existing private validation-only
handoff, and the public pure checkpoint identity helpers needed to
bind the complete record.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import NoReturn

from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionDisposition,
    SidecarSpawnCompletionResult,
    _validate_genuine_spawn_completion_result,
)
from trader.application.sidecar_spawn_effect_proof import (
    SidecarSpawnEffectDisposition,
)
from trader.application.sidecar_spawn_intent import SidecarSpawnUnitDescriptor
from trader.application.sidecar_spawn_terminal_inventory import (
    SidecarSpawnTerminalInventoryClassification,
)
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    JobIdentity,
    JobSubjectType,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    SidecarPrepareOutputExpectation,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH
from trader.persistence.sidecar_checkpoint import (
    derive_sidecar_checkpoint_id,
    sidecar_checkpoint_semantic_fingerprint,
)

#: The frozen contract version of the prospective child-job
#: specification value.
SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION = 1

#: The fixed prospective job type of every projected child job.
SIDECAR_CHILD_JOB_TYPE = "daily_review.sidecar.child"

#: Domain-separation tag of the canonical spec fingerprint payload;
#: distinct from the spec id, job id, and idempotency-key domains and
#: from every predecessor identity.
SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.child-job-spec.fingerprint.v1"
)

#: Domain-separation tag of the canonical spec id payload.
SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA = "v3.daily-review-sidecar.child-job-spec.spec-id.v1"

#: Domain-separation tag of the canonical prospective job id payload.
SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA = (
    "v3.daily-review-sidecar.child-job-spec.job-id.v1"
)

#: Domain-separation tag of the canonical prospective idempotency-key
#: payload.
SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.child-job-spec.idempotency-key.v1"
)

#: Opaque fixed prefix of every minted spec id.
SIDECAR_CHILD_JOB_SPEC_ID_PREFIX = "drscjs_"

#: Opaque fixed prefix of every minted prospective job id.
SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX = "drscjj_"

#: Opaque fixed prefix of every minted prospective idempotency key.
SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX = "drscjik_"

#: The fixed checkpoint sequence of the bound SPAWN completion.
_SPAWN_COMPLETION_SEQUENCE = 4

_NOT_GENUINE_COMPLETION_TEXT = (
    "project_sidecar_child_job_specs requires one genuine committed "
    "spawn completion result minted by the completion service over "
    "proven durable facts"
)

_NOT_PROJECTABLE_TEXT = (
    "only a nonempty all-accepted inventory carrying its sequence-4 "
    "spawn completion checkpoint projects to child job specifications"
)

_PROJECTION_RELATION_TEXT = (
    "the completion's units, accepted proofs, and handles do not bind "
    "one exact ordered per-unit relation; no specification is projected"
)

_CANONICAL_ENCODING_TEXT = (
    "the canonical specification payload must encode as fixed UTF-8 "
    "canonical JSON; no specification identity is derived and no value "
    "is rendered"
)


class SidecarChildJobSpecRejection(Exception):
    """One typed fixed-secret-safe fail-closed projection failure.

    The fixed message text names only the failure category — a value
    that is not the one genuine committed completion, an inventory the
    frozen policy cannot project, or an unprovable per-unit relation.
    No rejected value, handle, id, fingerprint, key, payload, or
    source exception text is ever echoed, and ``from None`` at every
    raise site suppresses exception chaining.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildJobSpec:
    """One immutable prospective child-job specification value.

    Pure data with zero execution authority: the prospective V3-02
    ``JobIdentity`` of one child job, the exact occurrence/parent,
    descriptor, inventory, sequence-4 checkpoint, c4a unit, c4b3b
    proof, and justified accepted handle it correlates, and this
    module's canonical ``spec_fingerprint``/``spec_id``. Construction
    rechecks every exact built-in type, reruns the complete nested
    frozen constructors, reconstructs the checkpoint's canonical
    semantics, enforces the fixed sidecar parent/occurrence matrix and
    the fixed prospective job-identity matrix, and
    re-derives every canonical identity — a value whose carried
    identities do not reconstruct from its own fields rejects with
    fixed value-free text. A fully self-consistent value constructs
    and copies freely and still proves nothing about the genuine
    durable source: downstream code may use a spec only after
    independently validating the original genuine c4c2 result and the
    exact full projection equality.
    """

    spec_contract_version: int
    spec_fingerprint: str
    spec_id: str
    job_identity: JobIdentity
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    descriptor_contract_version: int
    descriptor_id: str
    descriptor_fingerprint: str
    inventory_contract_version: int
    inventory_id: str
    inventory_fingerprint: str
    checkpoint: SidecarCheckpointRecord
    unit: SidecarSpawnUnitDescriptor
    proof_id: str
    proof_fingerprint: str
    accepted_external_handle: str

    _REPR_TEXT = "<prospective sidecar child job specification>"

    def __post_init__(self) -> None:
        if (
            type(self.spec_contract_version) is not int
            or self.spec_contract_version != SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION
        ):
            _reject(
                "spec_contract_version must be the exact child job "
                "specification contract version"
            )
        if type(self.job_identity) is not JobIdentity:
            _reject("job_identity must be a JobIdentity")
        if type(self.parent_job_identity) is not JobIdentity:
            _reject("parent_job_identity must be a JobIdentity")
        if type(self.checkpoint) is not SidecarCheckpointRecord:
            _reject("checkpoint must be a SidecarCheckpointRecord")
        if type(self.unit) is not SidecarSpawnUnitDescriptor:
            _reject("unit must be a SidecarSpawnUnitDescriptor")
        # The unit's own constructor requires exact output classes but
        # never reruns each nested output's constructor, so a
        # reflectively malformed expectation — for example an emptied
        # ``output_contract`` — would survive beside a self-consistently
        # recomputed unit fingerprint; every exact nested output value
        # is constructor-proven here before any canonical hashing.
        if type(self.unit.outputs) is not tuple or not self.unit.outputs:
            _reject("the unit must carry ordered non-empty output expectations")
        for output in self.unit.outputs:
            if type(output) is not SidecarPrepareOutputExpectation:
                _reject(
                    "nested unit outputs must be SidecarPrepareOutputExpectation values"
                )
        try:
            JobIdentity.__post_init__(self.job_identity)
            JobIdentity.__post_init__(self.parent_job_identity)
            SidecarSpawnUnitDescriptor.__post_init__(self.unit)
            for output in self.unit.outputs:
                SidecarPrepareOutputExpectation.__post_init__(output)
            SidecarCheckpointRecord.__post_init__(self.checkpoint)
            for evidence in self.checkpoint.evidence:
                SidecarEvidenceRef.__post_init__(evidence)
        except Exception:
            _reject("nested values must satisfy their complete frozen constructors")
        # ``JobIdentity``'s own text checks are isinstance-based, so an
        # equal-content scalar impostor survives content comparison;
        # exact built-in classes are required here as everywhere else.
        for identity in (self.job_identity, self.parent_job_identity):
            if (
                type(identity.job_id) is not str
                or type(identity.job_type) is not str
                or type(identity.subject_type) is not JobSubjectType
                or type(identity.subject_id) is not str
                or type(identity.idempotency_key) is not str
            ):
                _reject("nested identity scalars must be exact built-ins")
        _require_text("occurrence_id", self.occurrence_id)
        _require_hex64("spec_fingerprint", self.spec_fingerprint)
        _require_text("spec_id", self.spec_id)
        _require_prefixed_hex64(
            "spec_id", self.spec_id, SIDECAR_CHILD_JOB_SPEC_ID_PREFIX
        )
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        if (
            type(self.descriptor_contract_version) is not int
            or self.descriptor_contract_version < 1
        ):
            _reject("descriptor_contract_version must be a positive integer")
        _require_text("descriptor_id", self.descriptor_id)
        _require_hex64("descriptor_fingerprint", self.descriptor_fingerprint)
        if (
            type(self.inventory_contract_version) is not int
            or self.inventory_contract_version < 1
        ):
            _reject("inventory_contract_version must be a positive integer")
        _require_text("inventory_id", self.inventory_id)
        _require_hex64("inventory_fingerprint", self.inventory_fingerprint)
        _require_text("proof_id", self.proof_id)
        _require_hex64("proof_fingerprint", self.proof_fingerprint)
        _require_text("accepted_external_handle", self.accepted_external_handle)
        self._prove_checkpoint()
        self._prove_parent_identity()
        self._prove_job_identity()
        self._prove_canonical_identities()

    def _prove_checkpoint(self) -> None:
        """Prove the bound record is the exact completion boundary.

        The record's own semantic fingerprint and derived checkpoint id
        are independently recomputed through the public pure helpers, so
        a replaced authorized attempt, occurrence time, key, evidence
        tuple, or predecessor pair never survives beside a stale digest
        or id; the recorded store-observed time is constructor-checked
        and bound inside the spec fingerprint below. The record must be
        the one sequence-4 SPAWN ``COMPLETED`` row of exactly this
        occurrence and parent job id.
        """

        record = self.checkpoint
        if (
            record.sequence != _SPAWN_COMPLETION_SEQUENCE
            or record.phase is not SidecarPhase.SPAWN
            or record.kind is not SidecarCheckpointKind.COMPLETED
        ):
            _reject("checkpoint must be the exact sequence-4 spawn completion boundary")
        if (
            record.occurrence_id != self.occurrence_id
            or record.parent_job_id != self.parent_job_identity.job_id
        ):
            _reject("checkpoint must bind the exact occurrence and parent")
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
            _reject("checkpoint must reconstruct its canonical semantics")
        if (
            semantic_fingerprint != record.semantic_fingerprint
            or derived_id != record.checkpoint_id
        ):
            _reject("checkpoint must reconstruct its canonical semantics")

    def _prove_parent_identity(self) -> None:
        """Prove the fixed sidecar parent/occurrence matrix.

        The exact public daily-review sidecar job type, the
        ``OCCURRENCE`` subject, and the parent subject binding to this
        spec's exact occurrence are structural fields of the value
        itself: a valid but unrelated ``JobIdentity`` cannot occupy the
        parent slot of a self-consistently rehashed spec even though
        the checkpoint check binds only the parent job id. This proves
        only the value's own parent matrix, never source genuineness.
        """

        identity = self.parent_job_identity
        if (
            identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE
            or identity.subject_type is not JobSubjectType.OCCURRENCE
            or identity.subject_id != self.occurrence_id
        ):
            _reject(
                "parent_job_identity must be the exact daily-review "
                "sidecar occurrence parent of this specification"
            )

    def _prove_job_identity(self) -> None:
        """Prove the fixed prospective job-identity matrix."""

        identity = self.job_identity
        if (
            identity.job_type != SIDECAR_CHILD_JOB_TYPE
            or identity.subject_type is not JobSubjectType.OCCURRENCE
            or identity.subject_id != self.occurrence_id
            or not identity.job_id.startswith(SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX)
            or not identity.idempotency_key.startswith(
                SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX
            )
        ):
            _reject(
                "job_identity must be this module's fixed prospective "
                "child identity for the bound occurrence"
            )

    def _prove_canonical_identities(self) -> None:
        """Re-derive every canonical identity from the carried fields."""

        fingerprint = _spec_fingerprint(self)
        job_id = _derive_job_id(fingerprint, self.occurrence_id, self.unit.unit_id)
        idempotency_key = _derive_idempotency_key(
            fingerprint, self.occurrence_id, self.unit.unit_id
        )
        spec_id = _derive_spec_id(
            fingerprint,
            job_id,
            idempotency_key,
            self.occurrence_id,
            self.unit.unit_id,
        )
        if self.spec_fingerprint != fingerprint:
            _reject("spec_fingerprint must match the canonical spec payload")
        if (
            self.job_identity.job_id != job_id
            or self.job_identity.idempotency_key != idempotency_key
        ):
            _reject(
                "the prospective job identity must be derived from the "
                "canonical spec payload"
            )
        if self.spec_id != spec_id:
            _reject("spec_id must be derived from the canonical spec payload")

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the one public pure projector ----------------------------------------------------


def project_sidecar_child_job_specs(
    completion: SidecarSpawnCompletionResult,
) -> tuple[SidecarChildJobSpec, ...]:
    """Project one genuine committed completion to per-unit specs.

    Performs the one genuine-result validation through the c4c2
    module-private handoff, requires the nonempty all-accepted
    inventory with its sequence-4 checkpoint, proves the exact
    unit-to-accepted-proof-and-handle relation with no truncation,
    and returns one exact-class spec per canonical descriptor unit in
    one-based ordinal order. The function is pure: zero port calls,
    zero IO, no clock, and no partial tuple — any failure raises the
    one typed fixed-secret-safe rejection before anything is
    returned.
    """

    if type(completion) is not SidecarSpawnCompletionResult:
        _reject_projection(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        _validate_genuine_spawn_completion_result(completion)
    except Exception:
        _reject_projection(_NOT_GENUINE_COMPLETION_TEXT)
    inventory = completion.inventory
    if (
        completion.disposition is not SidecarSpawnCompletionDisposition.COMMITTED
        or inventory.classification
        is not SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        or completion.checkpoint is None
    ):
        _reject_projection(_NOT_PROJECTABLE_TEXT)
    checkpoint = completion.checkpoint
    intent_result = inventory.spawn_intent_result
    descriptor = intent_result.descriptor
    units = descriptor.spawn_units
    if not units:
        _reject_projection(_NOT_PROJECTABLE_TEXT)
    proofs_by_unit: dict[str, object] = {}
    for proof in inventory.proofs:
        unit_id = proof.attempt_record.authorization.provider_request.unit_id
        if unit_id in proofs_by_unit:
            _reject_projection(_PROJECTION_RELATION_TEXT)
        proofs_by_unit[unit_id] = proof
    if len(proofs_by_unit) != len(units):
        _reject_projection(_PROJECTION_RELATION_TEXT)
    specs: list[SidecarChildJobSpec] = []
    for index, unit in enumerate(units):
        if unit.ordinal != index + 1:
            _reject_projection(_PROJECTION_RELATION_TEXT)
        proof = proofs_by_unit.get(unit.unit_id)
        if proof is None:
            _reject_projection(_PROJECTION_RELATION_TEXT)
        if proof.effect_disposition is not (SidecarSpawnEffectDisposition.ACCEPTED):
            _reject_projection(_PROJECTION_RELATION_TEXT)
        handle = proof.justified_external_handle
        if (
            type(handle) is not str
            or not handle.strip()
            or len(handle) > SIDECAR_IDENTIFIER_MAX_LENGTH
        ):
            _reject_projection(_PROJECTION_RELATION_TEXT)
        try:
            fingerprint = _derive_spec_fingerprint(
                spec_contract_version=SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION,
                occurrence_id=descriptor.occurrence_id,
                parent_job_identity=descriptor.parent_job_identity,
                parent_job_fingerprint=descriptor.parent_job_fingerprint,
                descriptor_contract_version=(descriptor.descriptor_contract_version),
                descriptor_id=descriptor.descriptor_id,
                descriptor_fingerprint=descriptor.descriptor_fingerprint,
                inventory_contract_version=(inventory.inventory_contract_version),
                inventory_id=inventory.inventory_id,
                inventory_fingerprint=inventory.inventory_fingerprint,
                checkpoint=checkpoint,
                unit=unit,
                proof_id=proof.proof_id,
                proof_fingerprint=proof.proof_fingerprint,
                accepted_external_handle=handle,
            )
            job_id = _derive_job_id(fingerprint, descriptor.occurrence_id, unit.unit_id)
            idempotency_key = _derive_idempotency_key(
                fingerprint, descriptor.occurrence_id, unit.unit_id
            )
            spec_id = _derive_spec_id(
                fingerprint,
                job_id,
                idempotency_key,
                descriptor.occurrence_id,
                unit.unit_id,
            )
            specs.append(
                SidecarChildJobSpec(
                    spec_contract_version=(SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION),
                    spec_fingerprint=fingerprint,
                    spec_id=spec_id,
                    job_identity=JobIdentity(
                        job_id=job_id,
                        job_type=SIDECAR_CHILD_JOB_TYPE,
                        subject_type=JobSubjectType.OCCURRENCE,
                        subject_id=descriptor.occurrence_id,
                        idempotency_key=idempotency_key,
                    ),
                    occurrence_id=descriptor.occurrence_id,
                    parent_job_identity=descriptor.parent_job_identity,
                    parent_job_fingerprint=descriptor.parent_job_fingerprint,
                    descriptor_contract_version=(
                        descriptor.descriptor_contract_version
                    ),
                    descriptor_id=descriptor.descriptor_id,
                    descriptor_fingerprint=descriptor.descriptor_fingerprint,
                    inventory_contract_version=(inventory.inventory_contract_version),
                    inventory_id=inventory.inventory_id,
                    inventory_fingerprint=inventory.inventory_fingerprint,
                    checkpoint=checkpoint,
                    unit=unit,
                    proof_id=proof.proof_id,
                    proof_fingerprint=proof.proof_fingerprint,
                    accepted_external_handle=handle,
                )
            )
        except Exception:
            # Canonical serialization — or the construction it feeds —
            # can still fail closed on malformed text that survived
            # every predecessor gate; the public boundary converts that
            # to the one typed fixed value-free rejection so no raw
            # encoder failure and no partial tuple can escape.
            _reject_projection(_PROJECTION_RELATION_TEXT)
    job_ids = [spec.job_identity.job_id for spec in specs]
    idempotency_keys = [spec.job_identity.idempotency_key for spec in specs]
    spec_ids = [spec.spec_id for spec in specs]
    if (
        len(set(job_ids)) != len(job_ids)
        or len(set(idempotency_keys)) != len(idempotency_keys)
        or len(set(spec_ids)) != len(spec_ids)
    ):
        _reject_projection(_PROJECTION_RELATION_TEXT)
    return tuple(specs)


# -- single-sourced canonical identity derivation -------------------------------------


def _spec_fingerprint(spec: SidecarChildJobSpec) -> str:
    """Re-derive the canonical fingerprint of one carried spec value."""

    return _derive_spec_fingerprint(
        spec_contract_version=spec.spec_contract_version,
        occurrence_id=spec.occurrence_id,
        parent_job_identity=spec.parent_job_identity,
        parent_job_fingerprint=spec.parent_job_fingerprint,
        descriptor_contract_version=spec.descriptor_contract_version,
        descriptor_id=spec.descriptor_id,
        descriptor_fingerprint=spec.descriptor_fingerprint,
        inventory_contract_version=spec.inventory_contract_version,
        inventory_id=spec.inventory_id,
        inventory_fingerprint=spec.inventory_fingerprint,
        checkpoint=spec.checkpoint,
        unit=spec.unit,
        proof_id=spec.proof_id,
        proof_fingerprint=spec.proof_fingerprint,
        accepted_external_handle=spec.accepted_external_handle,
    )


def _derive_spec_fingerprint(
    *,
    spec_contract_version: int,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    descriptor_contract_version: int,
    descriptor_id: str,
    descriptor_fingerprint: str,
    inventory_contract_version: int,
    inventory_id: str,
    inventory_fingerprint: str,
    checkpoint: SidecarCheckpointRecord,
    unit: SidecarSpawnUnitDescriptor,
    proof_id: str,
    proof_fingerprint: str,
    accepted_external_handle: str,
) -> str:
    """The domain-separated canonical spec fingerprint digest.

    Single source of truth for both the projector's derivation and the
    constructor's recomputation. Covers the contract version, the
    exact occurrence and complete parent identity/fingerprint, the c4a
    descriptor identity, the c4c1 inventory identity, the complete
    sequence-4 checkpoint semantics including the store-observed
    recorded time and every evidence ref, the complete c4a unit payload
    with its ordered output expectations, the c4b3b proof identity, the
    justified accepted handle, and the fixed prospective job type and
    subject.
    """

    payload = {
        "$schema": SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA,
        "spec_contract_version": spec_contract_version,
        "occurrence_id": occurrence_id,
        "parent_job_identity": _identity_payload(parent_job_identity),
        "parent_job_fingerprint": parent_job_fingerprint,
        "spawn_descriptor": {
            "descriptor_contract_version": descriptor_contract_version,
            "descriptor_id": descriptor_id,
            "descriptor_fingerprint": descriptor_fingerprint,
        },
        "spawn_inventory": {
            "inventory_contract_version": inventory_contract_version,
            "inventory_id": inventory_id,
            "inventory_fingerprint": inventory_fingerprint,
        },
        "spawn_completion_checkpoint": _checkpoint_payload(checkpoint),
        "spawn_unit": _unit_payload(unit),
        "terminal_proof": {
            "proof_id": proof_id,
            "proof_fingerprint": proof_fingerprint,
        },
        "accepted_external_handle": accepted_external_handle,
        "prospective_job": {
            "job_type": SIDECAR_CHILD_JOB_TYPE,
            "subject_type": JobSubjectType.OCCURRENCE.value,
            "subject_id": occurrence_id,
        },
    }
    return _sha256_hex(_canonical_dumps(payload))


def _derive_job_id(spec_fingerprint: str, occurrence_id: str, unit_id: str) -> str:
    """The prospective job id under its own domain separator."""

    payload = {
        "$schema": SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA,
        "spec_fingerprint": spec_fingerprint,
        "occurrence_id": occurrence_id,
        "unit_id": unit_id,
    }
    return SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX + _sha256_hex(_canonical_dumps(payload))


def _derive_idempotency_key(
    spec_fingerprint: str, occurrence_id: str, unit_id: str
) -> str:
    """The prospective idempotency key under its own domain."""

    payload = {
        "$schema": SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA,
        "spec_fingerprint": spec_fingerprint,
        "occurrence_id": occurrence_id,
        "unit_id": unit_id,
    }
    return SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX + _sha256_hex(
        _canonical_dumps(payload)
    )


def _derive_spec_id(
    spec_fingerprint: str,
    job_id: str,
    idempotency_key: str,
    occurrence_id: str,
    unit_id: str,
) -> str:
    """The spec id under its own domain, over the derived identities."""

    payload = {
        "$schema": SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA,
        "spec_fingerprint": spec_fingerprint,
        "job_id": job_id,
        "idempotency_key": idempotency_key,
        "occurrence_id": occurrence_id,
        "unit_id": unit_id,
    }
    return SIDECAR_CHILD_JOB_SPEC_ID_PREFIX + _sha256_hex(_canonical_dumps(payload))


def _identity_payload(identity: JobIdentity) -> dict:
    """The complete canonical payload of one job identity."""

    return {
        "job_id": identity.job_id,
        "job_type": identity.job_type,
        "subject_type": identity.subject_type.value,
        "subject_id": identity.subject_id,
        "idempotency_key": identity.idempotency_key,
    }


def _checkpoint_payload(record: SidecarCheckpointRecord) -> dict:
    """The complete canonical payload of the bound checkpoint record.

    Every semantic field participates — both keys, the authorized
    attempt, the occurrence time, the complete evidence tuple, the
    predecessor pair, the semantic fingerprint and derived id — and so
    does the store-observed ``recorded_at``: the spec fingerprint binds
    the recorded checkpoint semantics directly instead of trusting the
    record's own digest beside reflectively changed metadata.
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
            {"ref": item.ref, "sha256": item.sha256} for item in record.evidence
        ],
    }


def _unit_payload(unit: SidecarSpawnUnitDescriptor) -> dict:
    """The complete canonical payload of the bound c4a unit."""

    return {
        "ordinal": unit.ordinal,
        "work_item_ordinal": unit.work_item_ordinal,
        "task_ordinal": unit.task_ordinal,
        "work_item_id": unit.work_item_id,
        "work_item_semantic_sha256": unit.work_item_semantic_sha256,
        "task_id": unit.task_id,
        "task_spec_sha256": unit.task_spec_sha256,
        "route_id": unit.route_id,
        "route_fingerprint": unit.route_fingerprint,
        "blind_packet_id": unit.blind_packet_id,
        "blind_packet_sha256": unit.blind_packet_sha256,
        "outputs": [
            {
                "output_id": output.output_id,
                "output_contract": output.output_contract,
                "output_schema_sha256": output.output_schema_sha256,
            }
            for output in unit.outputs
        ],
        "unit_fingerprint": unit.unit_fingerprint,
        "unit_id": unit.unit_id,
    }


# -- shared fixed helpers -------------------------------------------------------------


def _canonical_dumps(payload: object) -> str:
    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except Exception:
        # Malformed text — for example an unpaired Unicode surrogate —
        # has no fixed UTF-8 canonical JSON encoding; the raw encoder
        # failure never travels with its value-bearing message.
        _reject(_CANONICAL_ENCODING_TEXT)


def _sha256_hex(text: str) -> str:
    try:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    except Exception:
        _reject(_CANONICAL_ENCODING_TEXT)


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
        or any(char not in "0123456789abcdef" for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_prefixed_hex64(name: str, value: str, prefix: str) -> None:
    if not value.startswith(prefix):
        _reject(f"{name} must start with its fixed prefix")
    _require_hex64(name, value[len(prefix) :])


def _reject_projection(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe projection rejection."""

    raise SidecarChildJobSpecRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None
