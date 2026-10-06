"""V3-04V3c4a application one-step durable sequence-3 SPAWN INTENT.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-05-v3-04v3c4a-durable-spawn-intent-foundation-plan.md``
is authoritative; this docstring maps it to code): one pure
content-addressed spawn intent descriptor — the canonical flattening of
the exact committed PREPARE manifest's ordered work items and tasks —
and one bounded application service that may append at most one durable
sequence-3 SPAWN ``INTENT`` checkpoint through the unchanged V3-04V1
occurrence/checkpoint transaction. The descriptor is a pure value with
zero execution authority; the durable checkpoint records only the
intent to spawn exactly that bounded inventory in a future separately
reviewed slice. This module spawns no work, creates no child
``DomainJob``, task, output, or spawn row, calls no Agent, backend,
Gateway, runtime, provider, transport, scheduler, or process, executes
no task, allocates no capacity, proves no spawn effect, appends no
sequence-4 ``COMPLETED`` row, loops across no phase, retries no
append, reconciles no #260 global completeness, implements no #229
fairness/capacity policy, finalizes no parent, authorizes no delivery,
and claims no semantic GREEN.

The genuine predecessor is consumed, never reconstructed: request
construction and service entry both revalidate the exact original
committed V3-04V3c3c ``SidecarPrepareCompletionResult`` through that
class's own existing constructor and one-object capability invariants
(the exact result class, the committed disposition, the complete
committed-record matrix, the genuine c3b proof revalidation, and the
module-private result capability bound to exactly that one object),
normalizing every failure to the one fixed secret-safe rejection, so a
directly constructed, cloned, replaced, subclass, mapping, tuple, duck
type, shallow/deep-copied, serialized, or reflectively mutated value
cannot enter the issuance boundary. The frozen
:class:`IssueSidecarSpawnIntentRequest` carries only that exact
genuine completion and the current ownership capability — the exact
positive attempt count, the exact UTC occurrence time, and the secret
claim token (excluded from ``repr``); the completion alone determines
the occurrence, parent, proof, manifest, work plan, predecessor, and
task inventory, and every command semantic except the ownership/time
capability is derived by the service.

The :class:`SidecarSpawnUnitDescriptor` and
:class:`SidecarSpawnIntentDescriptor` values are strict, immutable,
exact-class pure data with structural content addressing: the unit
fingerprint is SHA-256 over versioned, domain-separated canonical JSON
covering every unit field except its derived fingerprint/id, the unit
id a separately domain-separated digest over the unit fingerprint plus
the exact parent descriptor scene, the descriptor fingerprint covers
the complete descriptor payload including every complete ordered unit
payload, and the descriptor id is derived under its own identity
schema from the exact occurrence, sequence-2 checkpoint id, and
descriptor fingerprint. The canonical payload builders are
single-sourced so construction, service revalidation, and tests can
never drift. The one pure builder derives the descriptor only from the
genuine completion — callers cannot provide, reorder, omit, or
override units — copying semantic scalars into new exact-class values,
flattening work-item order then task order with one-based gap-free
ordinals, and yielding one explicit empty-``spawn_units`` descriptor
for an empty manifest ``work_items`` tuple (a bounded-plan fact, never
a completeness, no-op-success, or GREEN claim). Direct construction
and copying stay legal because the values carry zero authority, but
every constructor re-runs the complete exact-class, exact built-in
type, bounded text, lowercase SHA-256, positive/gap-free ordinal,
ordering, uniqueness, canonical fingerprint, derived-id, and
scene-binding checks, so a mutated or drifted copy rejects before any
port call. No decoder or external byte parser exists.

The service derives the one canonical sequence-3 SPAWN ``INTENT``
``SidecarCheckpointCommand`` whose operation and idempotency keys use
distinct versioned domain separators and fixed prefixes over the
complete occurrence/parent binding, the exact target sequence/phase/
kind, the exact sequence-2 predecessor id/fingerprint and its
operation/idempotency keys, the PREPARE proof, manifest, and work-plan
identities, the descriptor contract/id/fingerprint, and the
descriptor's complete canonical payload bytes — the claim token,
owner, attempt, lease, deadline, and occurrence time deliberately
absent so a valid reclaim re-derives the identical keys under rotated
ownership. The fixed five-entry evidence tuple binds the predecessor
completion record, the proof, the committed manifest, the work plan,
and the derived descriptor, transitively covering every source,
candidate, packet, route, task, and output expectation frozen by
PREPARE without claiming any real-world completeness beyond that
committed bounded plan.

The frozen disposition vocabulary distinguishes a proven ``committed``
append or exact chain-ending replay at sequence 3 from a stale genuine
completion (``prepare_completion_mismatch``), a prefix before the
sequence-2 completion (``not_at_prepare_completion``), a conflicting
chain-ending sequence-3 row (``spawn_intent_conflict``), advancement
to prefix 4 or later on the initial read (``already_advanced`` —
never replay success), missing running ownership at the exact prefix-2
cell (``running_ownership_required``), a terminal parent
(``terminal_parent``), an unchanged prefix under a stale owner or
crossed lease/deadline fence
(``ownership_or_time_fence_rejected``, equality at either boundary
rejects with no grace window), and every other changed current state
(``current_state_changed``). The frozen
:class:`SidecarSpawnIntentResult` carries the exact occurrence id, the
genuine completion, the canonical descriptor, the disposition, the
current (zero-write) or original (committed) V3-04V3a projection, and
a checkpoint exactly for ``committed`` — one single service-minted
object whose shallow copy, deep copy, and reduce-style serialization
reject immediately with fixed secret-safe text, while harmless
zero-write results stay freely copyable immutable values. Durable
corruption and store unavailability propagate as their exact existing
typed persistence failures; unresolved commit uncertainty is the one
new distinctly named typed fixed-text failure
:class:`SidecarSpawnIntentCommitUnknown`: after a
``SidecarStoreError`` the service performs exactly one strict
resolution read and returns ``committed`` only when the current chain
ends at sequence 3 and that exact record reconstructs the originally
minted command; every other read outcome — absence, an unchanged
prefix, a conflicting or advanced chain, or any binding mismatch —
raises the commit-unknown failure. There is no retry, second append,
phase loop, sleep, backoff, reclaim, renewal, requeue, start, or
parent transition. No fixed failure or ``repr`` includes claim
tokens, raw descriptor bytes, proof/manifest facts, task, input,
packet, or output content, source exception or SQL text, paths,
credentials, or secret sentinels; exception chaining is suppressed at
the fixed secret-safe boundaries. This module imports only the
standard library, public pure ``trader.jobs``
contracts/projector/manifest values, the public c3c completion result
and disposition, and the public persistence error taxonomy; it owns no
completeness (#260), fairness, or capacity (#229) policy and grants no
production authority (V2 remains production until V3-10).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.application.sidecar_prepare_completion import (
    SidecarPrepareCompletionDisposition,
    SidecarPrepareCompletionResult,
)
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    DailyReviewSidecarContinuationProjection,
    DailyReviewSidecarOccurrence,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarContinuationAction,
    SidecarOperationalPrerequisite,
    SidecarPhase,
    SidecarPrepareOutputExpectation,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_route_id,
    derive_sidecar_prepare_work_plan_id,
    project_daily_review_sidecar_continuation,
)
from trader.jobs.daily_review_sidecar import (
    SIDECAR_IDENTIFIER_MAX_LENGTH,
    SidecarEvidenceRef,
)
from trader.persistence.errors import (
    SidecarCheckpointConflict,
    SidecarCheckpointRejection,
    SidecarStoreError,
)

#: Exact contract version of this spawn intent descriptor family.
SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION = 1

#: Domain-separation tag of the canonical spawn-unit fingerprint payload.
SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-unit.fingerprint.v1"
)

#: Domain-separation tag of the canonical spawn-unit identity payload.
SIDECAR_SPAWN_UNIT_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-unit.identity.v1"
)

#: Domain-separation tag of the canonical descriptor fingerprint payload.
SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-descriptor.fingerprint.v1"
)

#: Domain-separation tag of the canonical descriptor identity payload.
SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-descriptor.identity.v1"
)

#: Opaque fixed prefix of every derived spawn-unit id.
SIDECAR_SPAWN_UNIT_ID_PREFIX = "drssu_"

#: Opaque fixed prefix of every derived spawn-descriptor id.
SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX = "drssd_"

#: Domain-separation tag of the canonical spawn-intent operation key.
SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA = (
    "v3.daily-review-sidecar.spawn-intent.operation.v1"
)

#: Domain-separation tag of the canonical spawn-intent idempotency key.
SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.spawn-intent.idempotency.v1"
)

#: Opaque fixed prefix of every minted spawn-intent operation key.
SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX = "drssop_"

#: Opaque fixed prefix of every minted spawn-intent idempotency key.
SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX = "drssik_"

#: Domain-separation tag of the canonical committed-result semantics the
#: module-private result capability binds; distinct from every other
#: identity minted here.
_RESULT_SEMANTICS_SCHEMA = "v3.daily-review-sidecar.spawn-intent.result.v1"

#: The fixed checkpoint sequence of the one PREPARE INTENT boundary.
_PREPARE_INTENT_SEQUENCE = 1

#: The fixed checkpoint sequence of the one PREPARE COMPLETED boundary.
_PREPARE_COMPLETION_SEQUENCE = 2

#: The fixed checkpoint sequence of the one SPAWN INTENT boundary.
_SPAWN_INTENT_SEQUENCE = 3

#: The parent statuses whose only missing operational fact is running
#: ownership at the exact prefix-2 spawn-issuance cell.
_OWNERSHIP_PENDING_STATUSES = (JobStatus.SCHEDULED, JobStatus.CLAIMED)

#: The parent statuses that are operationally terminal.
_TERMINAL_PARENT_STATUSES = (
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.EXPIRED,
)

_HEX_DIGITS = frozenset("0123456789abcdef")

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no spawn intent can be issued"
)

_UNPROVEN_RECORD_TEXT = (
    "the append outcome does not reconstruct the minted spawn intent "
    "identity; no committed result is returned"
)

_NOT_GENUINE_COMPLETION_TEXT = (
    "the supplied value is not an exact genuine committed prepare "
    "completion minted by the completion service over proven durable "
    "facts"
)

_RESULT_CAPABILITY_BIND_TEXT = (
    "the committed-result capability is bound to exactly one committed "
    "result; a copied or reused capability cannot mint a second result"
)

_RESULT_COPY_FORBIDDEN_TEXT = (
    "a committed result is one single service-minted object; no shallow "
    "copy or deep copy can produce a second one"
)

_RESULT_NOT_SERIALIZABLE_TEXT = (
    "the spawn intent result is not serializable; a committed result "
    "cannot be reconstructed as a second object"
)


class SidecarSpawnIntentDisposition(StrEnum):
    """Typed closed disposition of one spawn-intent invocation.

    ``committed`` deliberately covers both a fresh append and a proven
    exact replay at the chain-ending sequence-3 boundary: the unchanged
    repository returns the same record for both and exposes no
    insert-versus-replay flag, so the result proves the one exact
    minted intent exists as the current chain head at sequence 3
    instead of claiming which physical transaction inserted it. The
    disposition grants no spawn or execution authority. Every other
    member is a zero-write outcome of the current durable facts; a
    conflicting sequence-3 row and any prefix past 3 are advancement or
    conflict on the initial read — never replay success — even when an
    equal-identity row still occupies the old slot under a later head.
    """

    COMMITTED = "committed"
    PREPARE_COMPLETION_MISMATCH = "prepare_completion_mismatch"
    NOT_AT_PREPARE_COMPLETION = "not_at_prepare_completion"
    SPAWN_INTENT_CONFLICT = "spawn_intent_conflict"
    ALREADY_ADVANCED = "already_advanced"
    RUNNING_OWNERSHIP_REQUIRED = "running_ownership_required"
    TERMINAL_PARENT = "terminal_parent"
    OWNERSHIP_OR_TIME_FENCE_REJECTED = "ownership_or_time_fence_rejected"
    CURRENT_STATE_CHANGED = "current_state_changed"


class SidecarSpawnIntentCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved commit-uncertainty failure.

    Distinctly named so it can never collide with any predecessor
    application's same-scene commit-unknown failure. Raised only after
    a ``SidecarStoreError`` when the one strict resolution read does
    not prove the exact originally minted sequence-3 record as the
    current chain head: the outcome is never guessed as a fence
    rejection, an absence rejection, or a success, and durable state
    must be resolved by exact replay or read. The fixed text names
    only the failure category, and raise sites suppress exception
    chaining so no value-bearing failure can travel into any
    traceback or log rendering.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the spawn intent append outcome is unknown and the exact "
        "minted sequence-3 record is not proven; no success or fence "
        "outcome is returned; durable state must be resolved by exact "
        "replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


@dataclass(frozen=True, slots=True)
class SidecarSpawnUnitDescriptor:
    """One immutable flattened spawn-unit pure value; fail-closed.

    One canonical spawn unit of the exact committed PREPARE manifest
    inventory, in manifest order: the one-based gap-free global,
    work-item, and task ordinals, the work-item identity and semantic
    digest, the task identity and spec digest, the content-addressed
    route and blind-packet bindings, and the exact ordered non-empty
    output expectations (each preserving the committed manifest's
    ``output_id``, ``output_contract``, and ``output_schema_sha256``).
    The constructor re-runs the complete exact-class, exact built-in
    type, bounded text, lowercase SHA-256, ordinal, ordering, and
    canonical fingerprint checks, plus the predecessor contracts'
    embedded content-addressed identity derivations — the route id
    must be the derived route identity of the route fingerprint and
    the blind-packet id the derived blind-packet identity of the
    packet digest — so a rebuilt value whose own fingerprint and id
    are recomputed around an inconsistent embedded identity still
    rejects; the unit id is prefix-shaped here and its scene-bound
    derivation is proven by the enclosing descriptor's own
    constructor. The value is pure data with zero authority: direct
    construction and copying stay legal, and no capability exists to
    forge.
    """

    ordinal: int
    work_item_ordinal: int
    task_ordinal: int
    work_item_id: str
    work_item_semantic_sha256: str
    task_id: str
    task_spec_sha256: str
    route_id: str
    route_fingerprint: str
    blind_packet_id: str
    blind_packet_sha256: str
    outputs: tuple[SidecarPrepareOutputExpectation, ...]
    unit_fingerprint: str
    unit_id: str

    def __post_init__(self) -> None:
        _require_positive_int("ordinal", self.ordinal)
        _require_positive_int("work_item_ordinal", self.work_item_ordinal)
        _require_positive_int("task_ordinal", self.task_ordinal)
        _require_text("work_item_id", self.work_item_id)
        _require_hex64("work_item_semantic_sha256", self.work_item_semantic_sha256)
        _require_text("task_id", self.task_id)
        _require_hex64("task_spec_sha256", self.task_spec_sha256)
        _require_text("route_id", self.route_id)
        _require_hex64("route_fingerprint", self.route_fingerprint)
        _require_text("blind_packet_id", self.blind_packet_id)
        _require_hex64("blind_packet_sha256", self.blind_packet_sha256)
        if type(self.outputs) is not tuple or not self.outputs:
            _reject(
                "outputs must be a non-empty tuple of output expectations"
            )
        for output in self.outputs:
            if type(output) is not SidecarPrepareOutputExpectation:
                _reject(
                    "outputs items must be SidecarPrepareOutputExpectation "
                    "values"
                )
        if self.route_id != derive_sidecar_prepare_route_id(
            self.route_fingerprint
        ):
            _reject(
                "route_id must be the derived route identity of the "
                "route fingerprint"
            )
        if self.blind_packet_id != derive_sidecar_prepare_blind_packet_id(
            self.blind_packet_sha256
        ):
            _reject(
                "blind_packet_id must be the derived blind-packet identity "
                "of the packet digest"
            )
        _require_hex64("unit_fingerprint", self.unit_fingerprint)
        _require_derived_id(
            "unit_id", self.unit_id, SIDECAR_SPAWN_UNIT_ID_PREFIX
        )
        if (
            self.unit_fingerprint
            != _sha256_hex(
                _canonical_dumps(
                    _unit_fingerprint_payload(
                        ordinal=self.ordinal,
                        work_item_ordinal=self.work_item_ordinal,
                        task_ordinal=self.task_ordinal,
                        work_item_id=self.work_item_id,
                        work_item_semantic_sha256=(
                            self.work_item_semantic_sha256
                        ),
                        task_id=self.task_id,
                        task_spec_sha256=self.task_spec_sha256,
                        route_id=self.route_id,
                        route_fingerprint=self.route_fingerprint,
                        blind_packet_id=self.blind_packet_id,
                        blind_packet_sha256=self.blind_packet_sha256,
                        outputs=self.outputs,
                    )
                )
            )
        ):
            _reject("unit_fingerprint must match the canonical unit payload")


@dataclass(frozen=True, slots=True)
class SidecarSpawnIntentDescriptor:
    """One immutable canonical spawn-intent inventory pure value.

    The one bounded intent inventory derived only from a genuine
    committed V3-04V3c3c completion: the closed descriptor contract
    version, the exact occurrence/parent binding, the exact sequence-2
    completion record identity (checkpoint id/fingerprint and both
    keys), the exact PREPARE proof/manifest/work-plan identities, and
    the exact ordered tuple of flattened spawn units (an empty tuple
    permitted — the explicit zero-unit bounded plan, never a
    completeness or success claim). The constructor re-runs every
    shape check plus the positive/gap-free one-based ordinal matrix,
    the work-item/task ordering, every namespace uniqueness rule
    including the one-output-contract-one-schema-digest rule, the
    internally consistent exact ``daily_review.sidecar`` occurrence
    parent binding, the derived work-plan identity of the work-plan
    digest, the canonical fingerprint re-derivation over the complete
    payload including every complete nested unit payload in order, the
    scene-bound derived unit ids, and the separately derived
    descriptor id. Pure data with zero authority: direct construction
    and copying stay legal, and no capability exists to forge.
    """

    descriptor_contract_version: int
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    prepare_completion_checkpoint_id: str
    prepare_completion_fingerprint: str
    prepare_completion_operation_key: str
    prepare_completion_idempotency_key: str
    prepare_proof_id: str
    prepare_proof_fingerprint: str
    prepare_manifest_id: str
    prepare_manifest_fingerprint: str
    prepare_work_plan_id: str
    prepare_work_plan_ref: str
    prepare_work_plan_sha256: str
    spawn_units: tuple[SidecarSpawnUnitDescriptor, ...]
    descriptor_fingerprint: str
    descriptor_id: str

    def __post_init__(self) -> None:
        if (
            type(self.descriptor_contract_version) is not int
            or self.descriptor_contract_version
            != SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION
        ):
            _reject(
                "descriptor_contract_version must be the exact spawn "
                "intent descriptor contract version"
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
                "the descriptor parent binding must be internally "
                "consistent: the exact daily_review.sidecar occurrence "
                "parent with the occurrence subject id"
            )
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text(
            "prepare_completion_checkpoint_id",
            self.prepare_completion_checkpoint_id,
        )
        _require_hex64(
            "prepare_completion_fingerprint",
            self.prepare_completion_fingerprint,
        )
        _require_text(
            "prepare_completion_operation_key",
            self.prepare_completion_operation_key,
        )
        _require_text(
            "prepare_completion_idempotency_key",
            self.prepare_completion_idempotency_key,
        )
        _require_text("prepare_proof_id", self.prepare_proof_id)
        _require_hex64(
            "prepare_proof_fingerprint", self.prepare_proof_fingerprint
        )
        _require_text("prepare_manifest_id", self.prepare_manifest_id)
        _require_hex64(
            "prepare_manifest_fingerprint", self.prepare_manifest_fingerprint
        )
        _require_text("prepare_work_plan_id", self.prepare_work_plan_id)
        _require_text("prepare_work_plan_ref", self.prepare_work_plan_ref)
        _require_hex64(
            "prepare_work_plan_sha256", self.prepare_work_plan_sha256
        )
        if self.prepare_work_plan_id != derive_sidecar_prepare_work_plan_id(
            self.prepare_work_plan_sha256
        ):
            _reject(
                "prepare_work_plan_id must be the derived work-plan "
                "identity of the work-plan digest"
            )
        if type(self.spawn_units) is not tuple:
            _reject("spawn_units must be a tuple of spawn unit descriptors")
        self._prove_unit_matrix()
        _require_hex64("descriptor_fingerprint", self.descriptor_fingerprint)
        _require_derived_id(
            "descriptor_id",
            self.descriptor_id,
            SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX,
        )
        if (
            self.descriptor_fingerprint
            != _sha256_hex(
                _canonical_dumps(_descriptor_fingerprint_payload(self))
            )
        ):
            _reject(
                "descriptor_fingerprint must match the canonical descriptor "
                "payload"
            )
        if (
            self.descriptor_id
            != _derive_descriptor_id(
                occurrence_id=self.occurrence_id,
                prepare_completion_checkpoint_id=(
                    self.prepare_completion_checkpoint_id
                ),
                descriptor_fingerprint=self.descriptor_fingerprint,
            )
        ):
            _reject(
                "descriptor_id must be derived from the occurrence, the "
                "sequence-2 checkpoint id, and the descriptor fingerprint"
            )

    def _prove_unit_matrix(self) -> None:
        """Prove the complete ordered unit matrix and every derived id.

        Global, work-item, and task ordinals are one-based and
        gap-free; work-item groups are contiguous, each group carries
        one work-item id and semantic digest, and the manifest
        namespace rules — unique task ids, task-spec digests,
        blind-packet ids, and output ids across the whole inventory,
        with one output-contract name never appearing under two
        different schema digests — hold. Every unit id is re-derived
        under its own identity schema from the unit fingerprint plus
        this descriptor's exact scene binding, so a swapped or forged
        nested id rejects here.
        """

        seen_work_item_ids: set[str] = set()
        seen_task_ids: set[str] = set()
        seen_task_specs: set[str] = set()
        seen_packet_ids: set[str] = set()
        seen_output_ids: set[str] = set()
        output_contract_digests: dict[str, str] = {}
        seen_unit_fingerprints: set[str] = set()
        seen_unit_ids: set[str] = set()
        expected_work_item_ordinal = 0
        expected_task_ordinal = 0
        current_work_item_id = ""
        current_work_item_semantic = ""
        for expected_global_ordinal, unit in enumerate(
            self.spawn_units, start=1
        ):
            if type(unit) is not SidecarSpawnUnitDescriptor:
                _reject(
                    "spawn_units items must be SidecarSpawnUnitDescriptor "
                    "values"
                )
            if unit.ordinal != expected_global_ordinal:
                _reject(
                    "spawn unit ordinals must be the contiguous one-based "
                    "global order"
                )
            if unit.task_ordinal == 1:
                expected_work_item_ordinal += 1
                expected_task_ordinal = 1
                if unit.work_item_ordinal != expected_work_item_ordinal:
                    _reject(
                        "work-item ordinals must be the contiguous "
                        "one-based manifest order"
                    )
                if unit.work_item_id in seen_work_item_ids:
                    _reject(
                        "work item ids must be unique within the spawn "
                        "units"
                    )
                seen_work_item_ids.add(unit.work_item_id)
                current_work_item_id = unit.work_item_id
                current_work_item_semantic = unit.work_item_semantic_sha256
            else:
                expected_task_ordinal += 1
                if unit.work_item_ordinal != expected_work_item_ordinal:
                    _reject(
                        "every unit of one work item carries that item's "
                        "exact ordinal"
                    )
                if (
                    unit.work_item_id != current_work_item_id
                    or unit.work_item_semantic_sha256
                    != current_work_item_semantic
                ):
                    _reject(
                        "every unit of one work item carries that item's "
                        "exact identity and semantic digest"
                    )
            if unit.task_ordinal != expected_task_ordinal:
                _reject(
                    "task ordinals must be the contiguous one-based order "
                    "within each work item"
                )
            if unit.task_id in seen_task_ids:
                _reject("task ids must be unique across the spawn units")
            seen_task_ids.add(unit.task_id)
            if unit.task_spec_sha256 in seen_task_specs:
                _reject(
                    "task spec digests must be unique across the spawn "
                    "units; equal task specs are duplicate work"
                )
            seen_task_specs.add(unit.task_spec_sha256)
            if unit.blind_packet_id in seen_packet_ids:
                _reject(
                    "blind packet ids must be unique across the spawn units"
                )
            seen_packet_ids.add(unit.blind_packet_id)
            for output in unit.outputs:
                if output.output_id in seen_output_ids:
                    _reject(
                        "output ids must be unique across the spawn units"
                    )
                seen_output_ids.add(output.output_id)
                previous_digest = output_contract_digests.setdefault(
                    output.output_contract, output.output_schema_sha256
                )
                if previous_digest != output.output_schema_sha256:
                    _reject(
                        "one output contract name must not appear with "
                        "two different schema digests"
                    )
            if unit.unit_fingerprint in seen_unit_fingerprints:
                _reject(
                    "spawn unit fingerprints must be unique across the "
                    "spawn units"
                )
            seen_unit_fingerprints.add(unit.unit_fingerprint)
            if unit.unit_id in seen_unit_ids:
                _reject("spawn unit ids must be unique across the units")
            seen_unit_ids.add(unit.unit_id)
            if (
                unit.unit_id
                != _derive_unit_id(
                    occurrence_id=self.occurrence_id,
                    parent_job_fingerprint=self.parent_job_fingerprint,
                    prepare_completion_checkpoint_id=(
                        self.prepare_completion_checkpoint_id
                    ),
                    unit_fingerprint=unit.unit_fingerprint,
                )
            ):
                _reject(
                    "unit ids must be derived from the unit fingerprint "
                    "and the exact parent descriptor scene"
                )


@dataclass(frozen=True, slots=True)
class IssueSidecarSpawnIntentRequest:
    """One immutable spawn-intent issuance request; fail-closed.

    The caller supplies only the exact genuine committed
    V3-04V3c3c completion value and the current ownership capability:
    the exact positive attempt count, the exact UTC occurrence time,
    and the secret claim token (never rendered). Construction re-runs
    the genuine-completion validation over the supplied value — the
    exact result class, the committed disposition, and c3c's own
    complete constructor and one-object capability invariants — so a
    subclass, mapping, tuple, duck type, tampered exact-class copy,
    exact-class clone, copied or reconstructed capability, serialized
    reconstruction, or reflectively mutated nested proof/manifest
    value rejects with the fixed secret-safe rejection before the
    request value exists. The service independently re-validates the
    same checks at entry as defense in depth. No field can name an
    occurrence, parent, proof, manifest, work plan, descriptor, task,
    phase, kind, sequence, predecessor, key, evidence, projection,
    checkpoint, retry bit, repository, clock, backend, path, or IO
    handle.
    """

    prepare_completion: SidecarPrepareCompletionResult
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.prepare_completion) is not (
            SidecarPrepareCompletionResult
        ):
            _reject(
                "prepare_completion must be a "
                "SidecarPrepareCompletionResult"
            )
        _validate_genuine_prepare_completion(self.prepare_completion)
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)


class _ResultMintToken:
    """Module-private construction token for the result capability."""

    __slots__ = ()


_RESULT_MINT_TOKEN = _ResultMintToken()


class _ResultMint:
    """Module-private committed-result capability (V3-04V3c4a).

    Minted only by this module's issuance service over one proven
    committed result and bound to the domain-separated canonical
    fingerprint of that result's complete semantics — the occurrence
    binding, the genuine completion identity, the canonical
    descriptor, the committed disposition, the exact projection cell,
    and every semantic field of the exact minted sequence-3 record —
    and, following the predecessor one-object bind discipline, to
    exactly that one original result object: the one genuine
    construction performs the first and only bind, revalidating that
    same original object is a no-op, and every second exact-class
    clone, ``dataclasses.replace`` copy, shallow copy, subclass, or
    duck type replaying the capability carries no authority and
    rejects with the one fixed secret-safe bind text. It has no public
    constructor, factory, or export: the class and its token are
    reachable only outside the supported Python API, and like every
    authority boundary here this is not a sandbox against reflection.
    The binding is immutable under ordinary supported Python
    operations and never renders the semantics it binds.
    """

    __slots__ = ("_result_fingerprint", "_result")

    def __init__(
        self,
        token: _ResultMintToken,
        *,
        result_fingerprint: str,
    ) -> None:
        if token is not _RESULT_MINT_TOKEN:
            _reject(
                "the committed-result capability is created only by the "
                "issuance service"
            )
        object.__setattr__(self, "_result_fingerprint", result_fingerprint)
        object.__setattr__(self, "_result", None)

    def _bind_result(self, result: SidecarSpawnIntentResult) -> None:
        """Claim this capability for exactly one genuine result object."""

        bound = self._result
        if bound is None:
            object.__setattr__(self, "_result", result)
        elif bound is not result:
            _reject(_RESULT_CAPABILITY_BIND_TEXT)

    def proves(self, result_fingerprint: str) -> bool:
        """Whether this capability binds exactly this result semantics."""

        return self._result_fingerprint == result_fingerprint

    def is_bound_to(self, result: object) -> bool:
        """Whether this capability is claimed by exactly this object."""

        return self._result is result

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the committed-result capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the committed-result capability is immutable")

    def __reduce__(self) -> NoReturn:
        _reject("the committed-result capability is not serializable")


@dataclass(frozen=True, slots=True)
class SidecarSpawnIntentResult:
    """One immutable typed spawn-intent outcome; fail-closed on forging.

    ``checkpoint`` is present exactly for the ``committed``
    disposition, whose record must be the exact sequence-3 SPAWN
    ``INTENT`` row of the completion's occurrence and parent, bound to
    the exact sequence-2 predecessor the completion names, carrying
    the service-minted operation and idempotency keys and the fixed
    five-entry completion/proof/manifest/work-plan/descriptor
    evidence — and the module-private committed-result capability
    bound to the complete result semantics and to exactly that one
    result object, so a same-shape foreign key, a swapped record,
    slot, projection, descriptor, or completion, a copied, cloned,
    replaced, subclass, or duck-typed capability, or a bare direct
    construction can never forge a committed result: the exact minted
    intent identity is proven, not merely its shape. Construction
    revalidates the genuine completion, re-derives and equals-checks
    the canonical descriptor, and proves the projection/disposition
    matrix for the carried cell; every disposition additionally binds
    the completion's exact occurrence id. The projection is the
    current cell for every zero-write disposition; a ``committed``
    result carries exactly the prefix-2 issuance-eligible cell of its
    own append or the exact prefix-3 chain-ending replay cell — a
    later durable prefix is advancement and never accompanies
    ``committed``. The capability is excluded from ``repr``, equality,
    and hash. A committed result is one single service-minted object:
    shallow copy, deep copy, and reduce-style serialization of it
    reject immediately with fixed secret-safe text, while harmless
    zero-write results stay freely copyable.
    """

    occurrence_id: str
    prepare_completion: SidecarPrepareCompletionResult
    descriptor: SidecarSpawnIntentDescriptor
    disposition: SidecarSpawnIntentDisposition
    projection: DailyReviewSidecarContinuationProjection
    checkpoint: SidecarCheckpointRecord | None
    _mint: _ResultMint | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        _validate_genuine_prepare_completion(self.prepare_completion)
        if type(self.descriptor) is not SidecarSpawnIntentDescriptor:
            _reject("descriptor must be a SidecarSpawnIntentDescriptor")
        SidecarSpawnIntentDescriptor.__post_init__(self.descriptor)
        if (
            _derive_spawn_intent_descriptor(self.prepare_completion)
            != self.descriptor
        ):
            _reject(
                "the descriptor must be the canonical derivation of the "
                "genuine completion"
            )
        if type(self.disposition) is not SidecarSpawnIntentDisposition:
            _reject(
                "disposition must be a SidecarSpawnIntentDisposition member"
            )
        if type(self.projection) is not (
            DailyReviewSidecarContinuationProjection
        ):
            _reject(
                "projection must be a "
                "DailyReviewSidecarContinuationProjection"
            )
        if self.checkpoint is not None and (
            type(self.checkpoint) is not SidecarCheckpointRecord
        ):
            _reject("checkpoint must be a SidecarCheckpointRecord")
        if self.occurrence_id != self.prepare_completion.occurrence_id:
            _reject(
                "a result binds the completion's exact occurrence id"
            )
        if self.descriptor.occurrence_id != self.occurrence_id:
            _reject(
                "a result binds the descriptor's exact occurrence id"
            )
        if self.disposition is SidecarSpawnIntentDisposition.COMMITTED:
            self._prove_committed()
            return
        if self.checkpoint is not None:
            _reject("only the committed disposition carries a checkpoint")
        if self._mint is not None:
            _reject("only the committed disposition carries a capability")
        self._prove_zero_write_matrix()

    def _prove_committed(self) -> None:
        completion = self.prepare_completion
        record = self.checkpoint
        if record is None:
            _reject(
                "the committed disposition carries exactly one checkpoint "
                "record"
            )
        projection = self.projection
        if not (
            projection.checkpoint_count == _SPAWN_INTENT_SEQUENCE
            or (
                projection.checkpoint_count == _PREPARE_COMPLETION_SEQUENCE
                and _is_issuance_cell(projection)
            )
        ):
            _reject(
                "the committed disposition requires the issuance-eligible "
                "cell or the exact chain-ending prefix-3 replay cell; a "
                "later durable prefix is advancement and never accompanies "
                "committed"
            )
        if record.occurrence_id != completion.occurrence_id:
            _reject(
                "the committed record must carry the completion's exact "
                "occurrence id"
            )
        if record.parent_job_id != completion.proof.parent_job_identity.job_id:
            _reject(
                "the committed record must bind the completion's exact "
                "parent job"
            )
        if (
            record.sequence != _SPAWN_INTENT_SEQUENCE
            or record.phase is not SidecarPhase.SPAWN
            or record.kind is not SidecarCheckpointKind.INTENT
        ):
            _reject(
                "the committed record must occupy the exact sequence-3 "
                "SPAWN INTENT boundary"
            )
        completion_record = completion.checkpoint
        if (
            record.predecessor_checkpoint_id
            != completion_record.checkpoint_id
            or record.predecessor_fingerprint
            != completion_record.semantic_fingerprint
        ):
            _reject(
                "the committed record must bind the completion's exact "
                "sequence-2 predecessor"
            )
        minted = _mint_spawn_intent(completion, self.descriptor)
        if record.operation_key != minted.operation_key:
            _reject(
                "the committed record must carry the minted spawn intent "
                "operation key"
            )
        prefix = SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX
        idempotency_key = record.idempotency_key
        if (
            type(idempotency_key) is not str
            or not idempotency_key.startswith(prefix)
            or len(idempotency_key) != len(prefix) + 64
            or any(
                char not in "0123456789abcdef"
                for char in idempotency_key[len(prefix) :]
            )
        ):
            _reject(
                "the committed record must carry the service-minted spawn "
                "intent idempotency key"
            )
        if idempotency_key != minted.idempotency_key:
            _reject(
                "the committed record must carry the service-minted spawn "
                "intent idempotency key"
            )
        if record.evidence != minted.evidence:
            _reject(
                "the committed record must carry the fixed completion/"
                "proof/manifest/work-plan/descriptor evidence"
            )
        if (
            type(self._mint) is not _ResultMint
            or not self._mint.proves(
                _result_fingerprint(
                    occurrence_id=self.occurrence_id,
                    completion=completion,
                    descriptor=self.descriptor,
                    disposition=self.disposition,
                    projection=projection,
                    checkpoint=record,
                )
            )
        ):
            _reject(
                "a committed result is minted only by the issuance service "
                "over proven durable facts"
            )
        # The one-object bind: the service-created original claims the
        # capability exactly once, revalidating that same object is a
        # no-op, and every second exact-class clone, replace copy,
        # shallow copy, subclass, or duck type replaying it rejects with
        # the fixed secret-safe bind text.
        self._mint._bind_result(self)

    def _prove_zero_write_matrix(self) -> None:
        projection = self.projection
        disposition = self.disposition
        if disposition is (
            SidecarSpawnIntentDisposition.NOT_AT_PREPARE_COMPLETION
        ):
            if projection.checkpoint_count >= _PREPARE_COMPLETION_SEQUENCE:
                _reject(
                    "the not-at-completion disposition requires a durable "
                    "prefix before the sequence-2 PREPARE COMPLETED row"
                )
        elif disposition is SidecarSpawnIntentDisposition.ALREADY_ADVANCED:
            if projection.checkpoint_count <= _SPAWN_INTENT_SEQUENCE:
                _reject(
                    "the already-advanced disposition requires a durable "
                    "prefix past the sequence-3 SPAWN INTENT boundary"
                )
        elif disposition is SidecarSpawnIntentDisposition.SPAWN_INTENT_CONFLICT:
            if projection.checkpoint_count != _SPAWN_INTENT_SEQUENCE:
                _reject(
                    "the conflict disposition requires the chain-ending "
                    "sequence-3 boundary"
                )
        elif disposition is (
            SidecarSpawnIntentDisposition.CURRENT_STATE_CHANGED
        ):
            if projection.checkpoint_count < _SPAWN_INTENT_SEQUENCE:
                _reject(
                    "the current-state-changed disposition requires the "
                    "sequence-3 boundary or later"
                )
        elif disposition is (
            SidecarSpawnIntentDisposition.RUNNING_OWNERSHIP_REQUIRED
        ):
            if not (
                projection.checkpoint_count == _PREPARE_COMPLETION_SEQUENCE
                and projection.parent_status in _OWNERSHIP_PENDING_STATUSES
            ):
                _reject(
                    "the running-ownership disposition requires the "
                    "ownership-pending parent at the exact prefix-2 cell"
                )
        elif disposition is SidecarSpawnIntentDisposition.TERMINAL_PARENT:
            if not (
                projection.checkpoint_count == _PREPARE_COMPLETION_SEQUENCE
                and projection.parent_status in _TERMINAL_PARENT_STATUSES
            ):
                _reject(
                    "the terminal-parent disposition requires the terminal "
                    "parent at the exact prefix-2 cell"
                )
        elif disposition is (
            SidecarSpawnIntentDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        ):
            if not _is_issuance_cell(projection):
                _reject(
                    "the fence disposition requires the unchanged "
                    "issuance-eligible cell"
                )
        # prepare_completion_mismatch: a genuine completion that does
        # not equal the durable binding can disagree with any current
        # projection cell, so the mismatch disposition carries no
        # narrower matrix.

    def __copy__(self) -> SidecarSpawnIntentResult:
        """One immediate shallow-copy boundary on committed authority.

        A committed result is one single service-minted object: copying
        it rejects right here with fixed secret-safe text, before any
        second authority-bearing object can exist — never only at a
        later optional revalidation. A zero-write result carries no
        checkpoint, capability, or authority, so copying it stays the
        harmless immutable-value behavior.
        """

        if self.disposition is SidecarSpawnIntentDisposition.COMMITTED:
            _reject(_RESULT_COPY_FORBIDDEN_TEXT)
        return dataclass_replace(self)

    def __deepcopy__(self, memo) -> SidecarSpawnIntentResult:
        """One immediate deep-copy boundary on committed authority."""

        if self.disposition is SidecarSpawnIntentDisposition.COMMITTED:
            _reject(_RESULT_COPY_FORBIDDEN_TEXT)
        return dataclass_replace(self)

    def __reduce__(self) -> NoReturn:
        """One immediate serialization/reduction boundary.

        No pickle/reduce-style reconstruction of the result value
        exists: a committed result must never reappear as a second
        object through any serialization path, and no consumer of this
        boundary serializes results.
        """

        _reject(_RESULT_NOT_SERIALIZABLE_TEXT)


class SidecarSpawnIntentIssuancePort(Protocol):
    """The narrow persistence surface one issuance may use.

    Exactly the existing strict V3-04V1 repository semantics: one
    read-only ``get(occurrence_id)`` returning the strictly decoded
    occurrence or ``None``, and one transactional
    ``append_checkpoint(command)`` returning only a committed record.
    The concrete isolated V3 sidecar repository satisfies this Protocol
    structurally; no wrapper store, second ledger, connection, private
    repository interior, manifest table, or any other read is reachable
    through it.
    """

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ) -> SidecarCheckpointRecord:
        """Append one exact checkpoint row under the one transaction."""
        ...


@dataclass(frozen=True, slots=True)
class _MintedSpawnIntent:
    """The complete identity the service mints for one append attempt."""

    occurrence_id: str
    idempotency_key: str
    operation_key: str
    predecessor_checkpoint_id: str
    predecessor_fingerprint: str
    evidence: tuple[SidecarEvidenceRef, ...]
    parent_job_id: str


class SidecarSpawnIntentIssuanceService:
    """The one application one-step SPAWN INTENT issuance service.

    Constructed over one injected
    :class:`SidecarSpawnIntentIssuancePort`. One ``issue_spawn_intent``
    invocation performs the exact bounded flow: strict request and
    genuine-completion validation, pure descriptor derivation with
    independent canonical revalidation, one strict occurrence read,
    the complete occurrence/parent/sequence-1/sequence-2 binding
    comparison against the completion's proof/manifest/work plan, the
    current-prefix and parent-status classification, zero or one
    append attempt of the sole sequence-3 SPAWN ``INTENT`` command
    whose identity the service alone mints, a proof that a returned
    record reconstructs the minted identity, and — only after a typed
    proved-no-write rejection/conflict or an unknown store outcome —
    at most one further strict read to report the proven typed state
    or the fixed commit-unknown failure. There is no loop, recursion,
    sleep, backoff, retry, reclaim, renewal, requeue, start,
    parent-transition, next-phase iteration, or second append call.
    """

    def __init__(self, port: SidecarSpawnIntentIssuancePort) -> None:
        if not callable(getattr(port, "get", None)) or not callable(
            getattr(port, "append_checkpoint", None)
        ):
            raise TypeError(
                "SidecarSpawnIntentIssuanceService requires a port "
                "exposing get and append_checkpoint"
            ) from None
        self._port = port

    def issue_spawn_intent(
        self, request: IssueSidecarSpawnIntentRequest
    ) -> SidecarSpawnIntentResult:
        """Append at most one durable sequence-3 SPAWN INTENT."""
        if type(request) is not IssueSidecarSpawnIntentRequest:
            raise TypeError(
                "issue_spawn_intent requires an "
                "IssueSidecarSpawnIntentRequest"
            ) from None
        completion = request.prepare_completion
        _validate_genuine_prepare_completion(completion)
        descriptor = _derive_spawn_intent_descriptor(completion)
        # Independent canonical revalidation of the derived value.
        SidecarSpawnIntentDescriptor.__post_init__(descriptor)
        minted = _mint_spawn_intent(completion, descriptor)
        occurrence = self._port.get(completion.occurrence_id)
        if occurrence is None:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        if _occurrence_binding_mismatch(occurrence, completion):
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH,
                occurrence,
            )
        checkpoints = occurrence.checkpoints
        if len(checkpoints) < _PREPARE_INTENT_SEQUENCE:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.NOT_AT_PREPARE_COMPLETION,
                occurrence,
            )
        if _intent_binding_mismatch(
            checkpoints[_PREPARE_INTENT_SEQUENCE - 1], completion
        ):
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH,
                occurrence,
            )
        if len(checkpoints) < _PREPARE_COMPLETION_SEQUENCE:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.NOT_AT_PREPARE_COMPLETION,
                occurrence,
            )
        if _completion_binding_mismatch(
            checkpoints[_PREPARE_COMPLETION_SEQUENCE - 1], completion
        ):
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH,
                occurrence,
            )
        if len(checkpoints) > _SPAWN_INTENT_SEQUENCE:
            # A prefix past 3 is advancement even when an equal-identity
            # row still occupies the old sequence-3 slot: the old slot
            # is never treated as replay, and no record is minted or
            # inspected for it.
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.ALREADY_ADVANCED,
                occurrence,
            )
        if len(checkpoints) == _SPAWN_INTENT_SEQUENCE:
            slot = checkpoints[_SPAWN_INTENT_SEQUENCE - 1]
            if _proves_minted_spawn_intent(slot, minted, request):
                return _committed_result(
                    completion=completion,
                    descriptor=descriptor,
                    projection=project_daily_review_sidecar_continuation(
                        occurrence
                    ),
                    checkpoint=slot,
                )
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.SPAWN_INTENT_CONFLICT,
                occurrence,
            )
        projection = project_daily_review_sidecar_continuation(occurrence)
        status = projection.parent_status
        if status in _OWNERSHIP_PENDING_STATUSES:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.RUNNING_OWNERSHIP_REQUIRED,
                occurrence,
                projection,
            )
        if status in _TERMINAL_PARENT_STATUSES:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.TERMINAL_PARENT,
                occurrence,
                projection,
            )
        command = SidecarCheckpointCommand(
            occurrence_id=completion.occurrence_id,
            phase=SidecarPhase.SPAWN,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key=minted.idempotency_key,
            operation_key=minted.operation_key,
            expected_attempt_count=request.expected_attempt_count,
            occurred_at=request.occurred_at,
            claim_token=request.claim_token,
            predecessor_checkpoint_id=minted.predecessor_checkpoint_id,
            evidence=minted.evidence,
        )
        try:
            record = self._port.append_checkpoint(command)
        except SidecarStoreError:
            return self._resolve_unknown_commit(
                request, completion, descriptor, minted, projection
            )
        except (SidecarCheckpointRejection, SidecarCheckpointConflict):
            return self._resolve_after_rejection(
                request, completion, descriptor, minted, projection
            )
        if not _proves_minted_spawn_intent(record, minted, request):
            raise SidecarCheckpointConflict(_UNPROVEN_RECORD_TEXT) from None
        return _committed_result(
            completion=completion,
            descriptor=descriptor,
            projection=projection,
            checkpoint=record,
        )

    def _zero_write(
        self,
        completion: SidecarPrepareCompletionResult,
        descriptor: SidecarSpawnIntentDescriptor,
        disposition: SidecarSpawnIntentDisposition,
        occurrence: DailyReviewSidecarOccurrence,
        projection: DailyReviewSidecarContinuationProjection | None = None,
    ) -> SidecarSpawnIntentResult:
        """Assemble one zero-write outcome over the current cell."""

        return SidecarSpawnIntentResult(
            occurrence_id=completion.occurrence_id,
            prepare_completion=completion,
            descriptor=descriptor,
            disposition=disposition,
            projection=(
                project_daily_review_sidecar_continuation(occurrence)
                if projection is None
                else projection
            ),
            checkpoint=None,
        )

    def _resolve_current(
        self,
        completion: SidecarPrepareCompletionResult,
        *,
        absent_is_unknown: bool = False,
    ) -> DailyReviewSidecarOccurrence | None:
        """The one post-failure strict read shared by both resolutions.

        Never a second append: the exact durable facts decide. A read
        failure or corruption propagates as its exact typed category;
        it is never turned into a state outcome. A successful ``None``
        read keeps its ordinary typed absence rejection for the
        proved-no-write resolution, while the unknown-outcome
        resolution classifies the unresolved commit outcome instead:
        the store already reported an unknown result, so a returned
        absence proves nothing and is never guessed as an absence
        rejection, fence, or success.
        """

        occurrence = self._port.get(completion.occurrence_id)
        if occurrence is None and not absent_is_unknown:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        return occurrence

    def _resolve_after_rejection(
        self,
        request: IssueSidecarSpawnIntentRequest,
        completion: SidecarPrepareCompletionResult,
        descriptor: SidecarSpawnIntentDescriptor,
        minted: _MintedSpawnIntent,
        original: DailyReviewSidecarContinuationProjection,
    ) -> SidecarSpawnIntentResult:
        """One strict read-only resolution after a proved no-write.

        The repository transaction already proved this invocation
        inserted nothing, so the current durable facts map to the typed
        zero-write outcome: the exact minted record proves
        ``committed`` only while the current chain still ends at
        sequence 3; a chain the initial read did not observe —
        including a later advancement standing on top of the exact
        minted sequence-3 record — is the changed current state
        (or the narrower conflict/ownership/terminal classification);
        an unchanged prefix-2 cell maps by the parent status, so a
        stale owner or crossed lease/deadline is the fence outcome,
        never a retry.
        """

        current = self._resolve_current(completion)
        if _occurrence_binding_mismatch(current, completion):
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH,
                current,
            )
        checkpoints = current.checkpoints
        if len(checkpoints) < _PREPARE_INTENT_SEQUENCE:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.NOT_AT_PREPARE_COMPLETION,
                current,
            )
        if _intent_binding_mismatch(
            checkpoints[_PREPARE_INTENT_SEQUENCE - 1], completion
        ):
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH,
                current,
            )
        if len(checkpoints) < _PREPARE_COMPLETION_SEQUENCE:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.NOT_AT_PREPARE_COMPLETION,
                current,
            )
        if _completion_binding_mismatch(
            checkpoints[_PREPARE_COMPLETION_SEQUENCE - 1], completion
        ):
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.PREPARE_COMPLETION_MISMATCH,
                current,
            )
        if len(checkpoints) > _SPAWN_INTENT_SEQUENCE:
            # A prefix past 3 is the changed current state — even when
            # an equal-identity row still occupies the old slot: the
            # old slot is never treated as replay.
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.CURRENT_STATE_CHANGED,
                current,
            )
        if len(checkpoints) == _SPAWN_INTENT_SEQUENCE:
            slot = checkpoints[_SPAWN_INTENT_SEQUENCE - 1]
            if _proves_minted_spawn_intent(slot, minted, request):
                return _committed_result(
                    completion=completion,
                    descriptor=descriptor,
                    projection=original,
                    checkpoint=slot,
                )
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.SPAWN_INTENT_CONFLICT,
                current,
            )
        projection = project_daily_review_sidecar_continuation(current)
        status = projection.parent_status
        if status in _OWNERSHIP_PENDING_STATUSES:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.RUNNING_OWNERSHIP_REQUIRED,
                current,
                projection,
            )
        if status in _TERMINAL_PARENT_STATUSES:
            return self._zero_write(
                completion,
                descriptor,
                SidecarSpawnIntentDisposition.TERMINAL_PARENT,
                current,
                projection,
            )
        return self._zero_write(
            completion,
            descriptor,
            SidecarSpawnIntentDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED,
            current,
            projection,
        )

    def _resolve_unknown_commit(
        self,
        request: IssueSidecarSpawnIntentRequest,
        completion: SidecarPrepareCompletionResult,
        descriptor: SidecarSpawnIntentDescriptor,
        minted: _MintedSpawnIntent,
        original: DailyReviewSidecarContinuationProjection,
    ) -> SidecarSpawnIntentResult:
        """One strict read-only resolution of an unknown commit outcome.

        The store outcome is unknown, so no fence rejection, absence
        rejection, or success is guessed: ``committed`` is returned
        only when the one strict read proves the exact originally
        minted sequence-3 record as the current chain head — a later
        advancement does not prove this invocation's bounded outcome —
        and every other successful read outcome, including a returned
        absence, is the typed fixed-text
        :class:`SidecarSpawnIntentCommitUnknown`. A read that is
        itself unavailable or corrupt propagates that exact category.
        """

        current = self._resolve_current(completion, absent_is_unknown=True)
        if current is None:
            raise SidecarSpawnIntentCommitUnknown() from None
        checkpoints = current.checkpoints
        if (
            not _occurrence_binding_mismatch(current, completion)
            and len(checkpoints) == _SPAWN_INTENT_SEQUENCE
            and not _intent_binding_mismatch(
                checkpoints[_PREPARE_INTENT_SEQUENCE - 1], completion
            )
            and not _completion_binding_mismatch(
                checkpoints[_PREPARE_COMPLETION_SEQUENCE - 1], completion
            )
            and _proves_minted_spawn_intent(
                checkpoints[_SPAWN_INTENT_SEQUENCE - 1], minted, request
            )
        ):
            return _committed_result(
                completion=completion,
                descriptor=descriptor,
                projection=original,
                checkpoint=checkpoints[_SPAWN_INTENT_SEQUENCE - 1],
            )
        raise SidecarSpawnIntentCommitUnknown() from None


def _validate_genuine_prepare_completion(
    completion: SidecarPrepareCompletionResult,
) -> None:
    """Module-private genuine-completion validation handoff (V3-04V3c4a).

    The minimum private handoff this issuance boundary runs at request
    construction and again at service entry, before any durable read
    or append attempt. It is not exported from
    ``trader.application`` and is not a second constructor: it
    requires the exact :class:`SidecarPrepareCompletionResult` class —
    never a subclass, clone, replacement, mapping, tuple, or duck type
    — carrying the exact committed disposition, and then re-runs the
    complete frozen completion-value invariants from their single
    source of truth, the completion class's own ``__post_init__`, over
    the supplied value's current fields: the genuine c3b proof
    revalidation (including the exact committed manifest's complete
    frozen semantics re-proved through the manifest class's own
    constructor invariants, so a reflectively tampered nested
    input/work-item/task/route/blind-packet/output field cannot
    masquerade), the complete committed-record matrix, and the private
    committed-result capability bound to exactly that one object —
    which a directly constructed, cloned, replace-copied, or
    serialized second object can never claim. Every validation
    failure — including a raw error raised by a malformed nested
    value — is normalized to the one fixed secret-safe rejection with
    suppressed cause and context, so no source message, value, ref,
    hash, token, or secret can leak. It mints nothing and adds no
    completion behavior.
    """

    if type(completion) is not SidecarPrepareCompletionResult:
        _reject(_NOT_GENUINE_COMPLETION_TEXT)
    if (
        completion.disposition
        is not SidecarPrepareCompletionDisposition.COMMITTED
    ):
        _reject(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        # The single source of truth for every completion-value
        # invariant and the private one-object capability binding,
        # re-run over the current field values of the already
        # constructed instance.
        SidecarPrepareCompletionResult.__post_init__(completion)
    except Exception:
        _reject(_NOT_GENUINE_COMPLETION_TEXT)


def _unit_fingerprint_payload(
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
) -> dict:
    """The single-sourced canonical unit-fingerprint payload.

    Covers every unit semantic except the derived fingerprint and id;
    ordered arrays preserve the exact output order. Called by both the
    unit constructor's re-derivation and the pure builder, so the two
    can never drift.
    """

    return {
        "$schema": SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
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


def _unit_payload(unit: SidecarSpawnUnitDescriptor) -> dict:
    """The complete canonical unit payload, derived id/fingerprint included.

    The exact nested spelling the descriptor payload and the operation
    and idempotency key preimages embed for every ordered unit.
    """

    payload = _unit_fingerprint_payload(
        ordinal=unit.ordinal,
        work_item_ordinal=unit.work_item_ordinal,
        task_ordinal=unit.task_ordinal,
        work_item_id=unit.work_item_id,
        work_item_semantic_sha256=unit.work_item_semantic_sha256,
        task_id=unit.task_id,
        task_spec_sha256=unit.task_spec_sha256,
        route_id=unit.route_id,
        route_fingerprint=unit.route_fingerprint,
        blind_packet_id=unit.blind_packet_id,
        blind_packet_sha256=unit.blind_packet_sha256,
        outputs=unit.outputs,
    )
    payload["unit_fingerprint"] = unit.unit_fingerprint
    payload["unit_id"] = unit.unit_id
    return payload


def _derive_unit_id(
    *,
    occurrence_id: str,
    parent_job_fingerprint: str,
    prepare_completion_checkpoint_id: str,
    unit_fingerprint: str,
) -> str:
    """Derive the opaque unit id from the unit fingerprint plus scene.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact occurrence id, the immutable parent fingerprint, the exact
    sequence-2 completion checkpoint id, and the unit fingerprint,
    carrying the opaque fixed unit prefix. Canonical JSON, never
    delimiter concatenation, so scene and digest boundaries can never
    alias, and the unit fingerprint and unit-id derivations use
    separate domain separators.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_UNIT_ID_SCHEMA,
        "occurrence_id": occurrence_id,
        "parent_job_fingerprint": parent_job_fingerprint,
        "prepare_completion_checkpoint_id": prepare_completion_checkpoint_id,
        "unit_fingerprint": unit_fingerprint,
    }
    return SIDECAR_SPAWN_UNIT_ID_PREFIX + _sha256_hex(
        _canonical_dumps(payload)
    )


def _descriptor_fingerprint_payload_values(
    *,
    descriptor_contract_version: int,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    prepare_completion_checkpoint_id: str,
    prepare_completion_fingerprint: str,
    prepare_completion_operation_key: str,
    prepare_completion_idempotency_key: str,
    prepare_proof_id: str,
    prepare_proof_fingerprint: str,
    prepare_manifest_id: str,
    prepare_manifest_fingerprint: str,
    prepare_work_plan_id: str,
    prepare_work_plan_ref: str,
    prepare_work_plan_sha256: str,
    spawn_units: tuple[SidecarSpawnUnitDescriptor, ...],
) -> dict:
    """The single-sourced canonical descriptor-fingerprint payload.

    Covers every descriptor semantic except the derived fingerprint
    and id — the contract version, the complete occurrence/parent
    binding, the exact sequence-2 completion record identity, the
    exact PREPARE proof/manifest/work-plan identities, and every
    complete nested spawn-unit payload in the exact order. Called by
    the descriptor constructor's re-derivation, the pure builder, and
    the key derivations only through the values they already hold, so
    construction, revalidation, and preimages can never drift.
    """

    identity = parent_job_identity
    return {
        "$schema": SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA,
        "descriptor_contract_version": descriptor_contract_version,
        "occurrence_id": occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": parent_job_fingerprint,
        "prepare_completion": {
            "checkpoint_id": prepare_completion_checkpoint_id,
            "fingerprint": prepare_completion_fingerprint,
            "operation_key": prepare_completion_operation_key,
            "idempotency_key": prepare_completion_idempotency_key,
        },
        "prepare_proof": {
            "proof_id": prepare_proof_id,
            "fingerprint": prepare_proof_fingerprint,
        },
        "prepare_manifest": {
            "manifest_id": prepare_manifest_id,
            "fingerprint": prepare_manifest_fingerprint,
        },
        "prepare_work_plan": {
            "plan_id": prepare_work_plan_id,
            "ref": prepare_work_plan_ref,
            "sha256": prepare_work_plan_sha256,
        },
        "spawn_units": [_unit_payload(unit) for unit in spawn_units],
    }


def _descriptor_fingerprint_payload(
    descriptor: SidecarSpawnIntentDescriptor,
) -> dict:
    """The canonical payload of one already constructed descriptor."""

    return _descriptor_fingerprint_payload_values(
        descriptor_contract_version=descriptor.descriptor_contract_version,
        occurrence_id=descriptor.occurrence_id,
        parent_job_identity=descriptor.parent_job_identity,
        parent_job_fingerprint=descriptor.parent_job_fingerprint,
        prepare_completion_checkpoint_id=(
            descriptor.prepare_completion_checkpoint_id
        ),
        prepare_completion_fingerprint=(
            descriptor.prepare_completion_fingerprint
        ),
        prepare_completion_operation_key=(
            descriptor.prepare_completion_operation_key
        ),
        prepare_completion_idempotency_key=(
            descriptor.prepare_completion_idempotency_key
        ),
        prepare_proof_id=descriptor.prepare_proof_id,
        prepare_proof_fingerprint=descriptor.prepare_proof_fingerprint,
        prepare_manifest_id=descriptor.prepare_manifest_id,
        prepare_manifest_fingerprint=descriptor.prepare_manifest_fingerprint,
        prepare_work_plan_id=descriptor.prepare_work_plan_id,
        prepare_work_plan_ref=descriptor.prepare_work_plan_ref,
        prepare_work_plan_sha256=descriptor.prepare_work_plan_sha256,
        spawn_units=descriptor.spawn_units,
    )


def _derive_descriptor_id(
    *,
    occurrence_id: str,
    prepare_completion_checkpoint_id: str,
    descriptor_fingerprint: str,
) -> str:
    """Derive the opaque descriptor id under its own identity schema.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact occurrence id, the exact sequence-2 completion checkpoint
    id, and the descriptor fingerprint, carrying the opaque fixed
    descriptor prefix. Canonical JSON, never delimiter concatenation,
    and a domain separator distinct from the fingerprint schema.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA,
        "occurrence_id": occurrence_id,
        "prepare_completion_checkpoint_id": prepare_completion_checkpoint_id,
        "descriptor_fingerprint": descriptor_fingerprint,
    }
    return SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX + _sha256_hex(
        _canonical_dumps(payload)
    )


def _derive_spawn_intent_descriptor(
    completion: SidecarPrepareCompletionResult,
) -> SidecarSpawnIntentDescriptor:
    """The one pure builder of the canonical descriptor (V3-04V3c4a).

    Derives the descriptor only from the exact genuine completion:
    the occurrence and immutable parent binding, the exact sequence-2
    completion record identity, the exact PREPARE proof, manifest, and
    work-plan identities, and the canonical flattening of the
    committed manifest's ordered work items and tasks — work-item
    order then task order, one-based gap-free ordinals, every output
    expectation copied into a new exact-class value. Callers cannot
    provide, reorder, omit, or override units; an empty manifest
    ``work_items`` tuple yields the one explicit empty-``spawn_units``
    descriptor. The strict constructors re-prove every derived
    fingerprint and id, so the builder can never mint a value the
    boundary would reject as forged.
    """

    proof = completion.proof
    manifest = proof.manifest
    identity = JobIdentity(
        job_id=proof.parent_job_identity.job_id,
        job_type=proof.parent_job_identity.job_type,
        subject_type=proof.parent_job_identity.subject_type,
        subject_id=proof.parent_job_identity.subject_id,
        idempotency_key=proof.parent_job_identity.idempotency_key,
    )
    completion_record = completion.checkpoint
    occurrence_id = completion.occurrence_id
    units: list[SidecarSpawnUnitDescriptor] = []
    for work_item_ordinal, item in enumerate(manifest.work_items, start=1):
        for task_ordinal, task in enumerate(item.tasks, start=1):
            outputs = tuple(
                SidecarPrepareOutputExpectation(
                    output_id=output.output_id,
                    output_contract=output.output_contract,
                    output_schema_sha256=output.output_schema_sha256,
                )
                for output in task.outputs
            )
            unit_fingerprint = _sha256_hex(
                _canonical_dumps(
                    _unit_fingerprint_payload(
                        ordinal=len(units) + 1,
                        work_item_ordinal=work_item_ordinal,
                        task_ordinal=task_ordinal,
                        work_item_id=item.work_item_id,
                        work_item_semantic_sha256=item.semantic_sha256,
                        task_id=task.task_id,
                        task_spec_sha256=task.task_spec_sha256,
                        route_id=task.route.route_id,
                        route_fingerprint=task.route.route_fingerprint,
                        blind_packet_id=task.blind_packet.blind_packet_id,
                        blind_packet_sha256=task.blind_packet.sha256,
                        outputs=outputs,
                    )
                )
            )
            units.append(
                SidecarSpawnUnitDescriptor(
                    ordinal=len(units) + 1,
                    work_item_ordinal=work_item_ordinal,
                    task_ordinal=task_ordinal,
                    work_item_id=item.work_item_id,
                    work_item_semantic_sha256=item.semantic_sha256,
                    task_id=task.task_id,
                    task_spec_sha256=task.task_spec_sha256,
                    route_id=task.route.route_id,
                    route_fingerprint=task.route.route_fingerprint,
                    blind_packet_id=task.blind_packet.blind_packet_id,
                    blind_packet_sha256=task.blind_packet.sha256,
                    outputs=outputs,
                    unit_fingerprint=unit_fingerprint,
                    unit_id=_derive_unit_id(
                        occurrence_id=occurrence_id,
                        parent_job_fingerprint=proof.parent_job_fingerprint,
                        prepare_completion_checkpoint_id=(
                            completion_record.checkpoint_id
                        ),
                        unit_fingerprint=unit_fingerprint,
                    ),
                )
            )
    # The content-addressed fingerprint and id are derived over the
    # value's own complete canonical payload — the same single-sourced
    # builders the strict constructor re-runs — and the final strict
    # construction re-proves both, so the builder can never mint a
    # value the boundary would reject as forged.
    fingerprint = _sha256_hex(
        _canonical_dumps(
            _descriptor_fingerprint_payload_values(
                descriptor_contract_version=(
                    SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION
                ),
                occurrence_id=occurrence_id,
                parent_job_identity=identity,
                parent_job_fingerprint=proof.parent_job_fingerprint,
                prepare_completion_checkpoint_id=(
                    completion_record.checkpoint_id
                ),
                prepare_completion_fingerprint=(
                    completion_record.semantic_fingerprint
                ),
                prepare_completion_operation_key=(
                    completion_record.operation_key
                ),
                prepare_completion_idempotency_key=(
                    completion_record.idempotency_key
                ),
                prepare_proof_id=proof.proof_id,
                prepare_proof_fingerprint=proof.proof_fingerprint,
                prepare_manifest_id=manifest.manifest_id,
                prepare_manifest_fingerprint=manifest.manifest_fingerprint,
                prepare_work_plan_id=manifest.work_plan.plan_id,
                prepare_work_plan_ref=manifest.work_plan.ref,
                prepare_work_plan_sha256=manifest.work_plan.sha256,
                spawn_units=tuple(units),
            )
        )
    )
    return SidecarSpawnIntentDescriptor(
        descriptor_contract_version=(
            SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION
        ),
        occurrence_id=occurrence_id,
        parent_job_identity=identity,
        parent_job_fingerprint=proof.parent_job_fingerprint,
        prepare_completion_checkpoint_id=completion_record.checkpoint_id,
        prepare_completion_fingerprint=(
            completion_record.semantic_fingerprint
        ),
        prepare_completion_operation_key=completion_record.operation_key,
        prepare_completion_idempotency_key=(
            completion_record.idempotency_key
        ),
        prepare_proof_id=proof.proof_id,
        prepare_proof_fingerprint=proof.proof_fingerprint,
        prepare_manifest_id=manifest.manifest_id,
        prepare_manifest_fingerprint=manifest.manifest_fingerprint,
        prepare_work_plan_id=manifest.work_plan.plan_id,
        prepare_work_plan_ref=manifest.work_plan.ref,
        prepare_work_plan_sha256=manifest.work_plan.sha256,
        spawn_units=tuple(units),
        descriptor_fingerprint=fingerprint,
        descriptor_id=_derive_descriptor_id(
            occurrence_id=occurrence_id,
            prepare_completion_checkpoint_id=completion_record.checkpoint_id,
            descriptor_fingerprint=fingerprint,
        ),
    )


def _prepare_completion_evidence(
    completion: SidecarPrepareCompletionResult,
) -> tuple[SidecarEvidenceRef, ...]:
    """The fixed three-entry evidence of the bound completion record.

    Exactly the genuine proof id/fingerprint, the committed manifest
    id/fingerprint, and the committed work-plan id/digest — the tuple
    the durable sequence-2 PREPARE ``COMPLETED`` row itself carries —
    so comparing the durable row against this tuple binds the current
    chain to the exact proof, manifest, and work plan the completion
    proves. Derived, never caller-supplied.
    """

    proof = completion.proof
    manifest = proof.manifest
    return (
        SidecarEvidenceRef(ref=proof.proof_id, sha256=proof.proof_fingerprint),
        SidecarEvidenceRef(
            ref=manifest.manifest_id, sha256=manifest.manifest_fingerprint
        ),
        SidecarEvidenceRef(
            ref=manifest.work_plan.plan_id, sha256=manifest.work_plan.sha256
        ),
    )


def _minted_evidence(
    completion: SidecarPrepareCompletionResult,
    descriptor: SidecarSpawnIntentDescriptor,
) -> tuple[SidecarEvidenceRef, ...]:
    """The fixed five-entry spawn-intent evidence of one scene.

    Exactly the sequence-2 completion checkpoint id/fingerprint, the
    genuine proof id/fingerprint, the committed manifest id/
    fingerprint, the committed work-plan id/digest, and the derived
    descriptor id/fingerprint, in this fixed order: the checkpoint
    directly binds the predecessor completion, the genuine effect
    proof, the exact committed PREPARE manifest, the exact committed
    work-plan identity, and the canonical spawn inventory. Caller
    override, reordering, omission, duplication, and alternate
    same-shape evidence are structurally impossible: the caller
    supplies no evidence anywhere.
    """

    completion_record = completion.checkpoint
    return (
        SidecarEvidenceRef(
            ref=completion_record.checkpoint_id,
            sha256=completion_record.semantic_fingerprint,
        ),
        *_prepare_completion_evidence(completion),
        SidecarEvidenceRef(
            ref=descriptor.descriptor_id,
            sha256=descriptor.descriptor_fingerprint,
        ),
    )


def _spawn_intent_key(
    schema: str,
    prefix: str,
    *,
    completion: SidecarPrepareCompletionResult,
    descriptor: SidecarSpawnIntentDescriptor,
) -> str:
    """One bounded opaque key: prefix plus SHA-256 of canonical JSON.

    The payload is canonical JSON (sorted keys, no whitespace, never
    delimiter concatenation or ``repr``) over the domain-separated
    version tag, the complete occurrence and immutable parent
    identity/fingerprint, the exact target sequence-3 SPAWN INTENT
    boundary, the exact sequence-2 predecessor id/fingerprint plus
    both of its keys, the PREPARE proof, manifest, and work-plan
    identities, the spawn descriptor contract version/id/fingerprint,
    and the descriptor's complete canonical payload text embedded
    unambiguously as one JSON string. Owner, claim token, attempt,
    lease, deadline, and occurrence time are deliberately absent, so a
    valid reclaim re-derives the identical keys under rotated
    ownership while the committed record carries the new
    authorization facts.
    """

    proof = completion.proof
    completion_record = completion.checkpoint
    manifest = proof.manifest
    identity = proof.parent_job_identity
    payload = {
        "$schema": schema,
        "occurrence_id": completion.occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": proof.parent_job_fingerprint,
        "target": {
            "checkpoint_kind": SidecarCheckpointKind.INTENT.value,
            "phase": SidecarPhase.SPAWN.value,
            "sequence": _SPAWN_INTENT_SEQUENCE,
        },
        "predecessor": {
            "checkpoint_id": completion_record.checkpoint_id,
            "fingerprint": completion_record.semantic_fingerprint,
            "operation_key": completion_record.operation_key,
            "idempotency_key": completion_record.idempotency_key,
        },
        "prepare_proof": {
            "proof_id": proof.proof_id,
            "fingerprint": proof.proof_fingerprint,
        },
        "prepare_manifest": {
            "manifest_id": manifest.manifest_id,
            "fingerprint": manifest.manifest_fingerprint,
        },
        "prepare_work_plan": {
            "plan_id": manifest.work_plan.plan_id,
            "ref": manifest.work_plan.ref,
            "sha256": manifest.work_plan.sha256,
        },
        "spawn_descriptor": {
            "descriptor_contract_version": (
                descriptor.descriptor_contract_version
            ),
            "descriptor_id": descriptor.descriptor_id,
            "descriptor_fingerprint": descriptor.descriptor_fingerprint,
        },
        "descriptor_payload_json": _canonical_dumps(
            _descriptor_fingerprint_payload(descriptor)
        ),
    }
    return prefix + _sha256_hex(_canonical_dumps(payload))


def _mint_spawn_intent(
    completion: SidecarPrepareCompletionResult,
    descriptor: SidecarSpawnIntentDescriptor,
) -> _MintedSpawnIntent:
    """Derive the one descriptor-bound spawn-intent identity."""

    completion_record = completion.checkpoint
    return _MintedSpawnIntent(
        occurrence_id=completion.occurrence_id,
        idempotency_key=_spawn_intent_key(
            SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA,
            SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX,
            completion=completion,
            descriptor=descriptor,
        ),
        operation_key=_spawn_intent_key(
            SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA,
            SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX,
            completion=completion,
            descriptor=descriptor,
        ),
        predecessor_checkpoint_id=completion_record.checkpoint_id,
        predecessor_fingerprint=completion_record.semantic_fingerprint,
        evidence=_minted_evidence(completion, descriptor),
        parent_job_id=completion.proof.parent_job_identity.job_id,
    )


def _committed_result(
    *,
    completion: SidecarPrepareCompletionResult,
    descriptor: SidecarSpawnIntentDescriptor,
    projection: DailyReviewSidecarContinuationProjection,
    checkpoint: SidecarCheckpointRecord,
) -> SidecarSpawnIntentResult:
    """Assemble the one committed result mint, capability included.

    The single construction site authority for a committed result: the
    capability is minted over exactly the semantics being returned, so
    the result that leaves the service always reconstructs its own
    committed identity.
    """

    return SidecarSpawnIntentResult(
        occurrence_id=completion.occurrence_id,
        prepare_completion=completion,
        descriptor=descriptor,
        disposition=SidecarSpawnIntentDisposition.COMMITTED,
        projection=projection,
        checkpoint=checkpoint,
        _mint=_ResultMint(
            _RESULT_MINT_TOKEN,
            result_fingerprint=_result_fingerprint(
                occurrence_id=completion.occurrence_id,
                completion=completion,
                descriptor=descriptor,
                disposition=SidecarSpawnIntentDisposition.COMMITTED,
                projection=projection,
                checkpoint=checkpoint,
            ),
        ),
    )


def _result_fingerprint(
    *,
    occurrence_id: str,
    completion: SidecarPrepareCompletionResult,
    descriptor: SidecarSpawnIntentDescriptor,
    disposition: SidecarSpawnIntentDisposition,
    projection: DailyReviewSidecarContinuationProjection,
    checkpoint: SidecarCheckpointRecord,
) -> str:
    """The domain-separated canonical committed-result semantics digest.

    Covers the complete result semantics the capability binds: the
    occurrence binding, the genuine completion identity (its sequence-2
    record, proof, manifest, and work-plan bindings), the canonical
    descriptor identity, the committed disposition, the exact
    projection cell, and every semantic field of the exact minted
    sequence-3 record — its derived id and semantic fingerprint, both
    keys, the authorized attempt, the occurrence time, the predecessor
    pair, and the complete evidence tuple. Only the store-observed
    ``recorded_at`` (which never carries semantics) is deliberately
    absent. Canonical JSON with sorted keys, never delimiter
    concatenation or ``repr``, so no two distinct result semantics can
    alias.
    """

    completion_record = completion.checkpoint
    payload = {
        "$schema": _RESULT_SEMANTICS_SCHEMA,
        "checkpoint": {
            "authorized_attempt_count": checkpoint.authorized_attempt_count,
            "checkpoint_id": checkpoint.checkpoint_id,
            "evidence": [
                {"ref": item.ref, "sha256": item.sha256}
                for item in checkpoint.evidence
            ],
            "idempotency_key": checkpoint.idempotency_key,
            "kind": checkpoint.kind.value,
            "occurred_at": _utc_text(checkpoint.occurred_at),
            "occurrence_id": checkpoint.occurrence_id,
            "operation_key": checkpoint.operation_key,
            "parent_job_id": checkpoint.parent_job_id,
            "phase": checkpoint.phase.value,
            "predecessor": {
                "checkpoint_id": checkpoint.predecessor_checkpoint_id,
                "fingerprint": checkpoint.predecessor_fingerprint,
            },
            "semantic_fingerprint": checkpoint.semantic_fingerprint,
            "sequence": checkpoint.sequence,
        },
        "descriptor_fingerprint": descriptor.descriptor_fingerprint,
        "descriptor_id": descriptor.descriptor_id,
        "disposition": disposition.value,
        "occurrence_id": occurrence_id,
        "prepare_completion": {
            "checkpoint_id": completion_record.checkpoint_id,
            "fingerprint": completion_record.semantic_fingerprint,
            "idempotency_key": completion_record.idempotency_key,
            "manifest_fingerprint": (
                completion.proof.manifest.manifest_fingerprint
            ),
            "manifest_id": completion.proof.manifest.manifest_id,
            "operation_key": completion_record.operation_key,
            "proof_fingerprint": completion.proof.proof_fingerprint,
            "proof_id": completion.proof.proof_id,
            "work_plan_sha256": completion.proof.manifest.work_plan.sha256,
        },
        "projection": {
            "checkpoint_count": projection.checkpoint_count,
            "parent_status": projection.parent_status.value,
        },
    }
    return _sha256_hex(_canonical_dumps(payload))


def _occurrence_binding_mismatch(
    occurrence: DailyReviewSidecarOccurrence,
    completion: SidecarPrepareCompletionResult,
) -> bool:
    """Whether the durable occurrence/parent binding differs."""

    proof = completion.proof
    return (
        occurrence.occurrence_id != completion.occurrence_id
        or occurrence.parent_job.identity != proof.parent_job_identity
        or occurrence.parent_job_fingerprint != proof.parent_job_fingerprint
    )


def _intent_binding_mismatch(
    intent: SidecarCheckpointRecord,
    completion: SidecarPrepareCompletionResult,
) -> bool:
    """Whether the durable sequence-1 INTENT differs from the proof.

    The record class's own fixed-chain invariants already bind the
    sequence-1 PREPARE INTENT boundary and its absent predecessor
    pair, so the binding comparison covers the phase and every
    identity/fingerprint/key/evidence field the proof carries.
    """

    proof = completion.proof
    return (
        intent.phase is not SidecarPhase.PREPARE
        or intent.checkpoint_id != proof.intent_checkpoint_id
        or intent.semantic_fingerprint != proof.intent_fingerprint
        or intent.idempotency_key != proof.intent_idempotency_key
        or intent.operation_key != proof.operation_key
        or intent.evidence != proof.evidence
    )


def _completion_binding_mismatch(
    record: SidecarCheckpointRecord,
    completion: SidecarPrepareCompletionResult,
) -> bool:
    """Whether the durable sequence-2 completion differs.

    Every identity field of the exact sequence-2 PREPARE ``COMPLETED``
    row must equal the genuine completion's record — the checkpoint
    id/fingerprint, both keys, the exact boundary, and the predecessor
    pair — and its evidence must equal the fixed proof/manifest/
    work-plan tuple derivable from the completion, so the durable row
    is bound to exactly the proof, manifest, and work plan the
    completion proves.
    """

    completion_record = completion.checkpoint
    return (
        record.sequence != _PREPARE_COMPLETION_SEQUENCE
        or record.phase is not SidecarPhase.PREPARE
        or record.kind is not SidecarCheckpointKind.COMPLETED
        or record.checkpoint_id != completion_record.checkpoint_id
        or record.semantic_fingerprint
        != completion_record.semantic_fingerprint
        or record.idempotency_key != completion_record.idempotency_key
        or record.operation_key != completion_record.operation_key
        or record.predecessor_checkpoint_id
        != completion_record.predecessor_checkpoint_id
        or record.predecessor_fingerprint
        != completion_record.predecessor_fingerprint
        or record.evidence != _prepare_completion_evidence(completion)
    )


def _proves_minted_spawn_intent(
    record: object,
    minted: _MintedSpawnIntent,
    request: IssueSidecarSpawnIntentRequest,
) -> bool:
    """Prove one record reconstructs the complete minted identity.

    Success is never inferred from the phase/kind slot being occupied:
    every minted identity and semantic fact available in the record —
    occurrence and parent binding, the exact sequence-3 SPAWN INTENT
    boundary, both keys, the request's authorized attempt and
    occurrence time, both predecessor fields, and the complete fixed
    five-entry evidence tuple — must equal the minted command's. The
    stored record's own derived checkpoint id and semantic
    fingerprint are pure functions of exactly these compared semantics
    under the one persistence codec, and the repository's strict decode
    proves the stored row reconstructs them, so equality here proves
    the exact minted id/fingerprint pair without this module
    importing the codec.
    """

    return (
        type(record) is SidecarCheckpointRecord
        and record.occurrence_id == minted.occurrence_id
        and record.parent_job_id == minted.parent_job_id
        and record.sequence == _SPAWN_INTENT_SEQUENCE
        and record.phase is SidecarPhase.SPAWN
        and record.kind is SidecarCheckpointKind.INTENT
        and record.idempotency_key == minted.idempotency_key
        and record.operation_key == minted.operation_key
        and record.authorized_attempt_count == request.expected_attempt_count
        and record.occurred_at == request.occurred_at
        and record.predecessor_checkpoint_id
        == minted.predecessor_checkpoint_id
        and record.predecessor_fingerprint == minted.predecessor_fingerprint
        and record.evidence == minted.evidence
    )


def _is_issuance_cell(
    projection: DailyReviewSidecarContinuationProjection,
) -> bool:
    """Whether the projection is the exact prefix-2 issuance cell."""

    return (
        projection.parent_status is JobStatus.RUNNING
        and projection.checkpoint_count == _PREPARE_COMPLETION_SEQUENCE
        and projection.action
        is SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT
        and projection.phase is SidecarPhase.SPAWN
        and projection.target_checkpoint_kind is SidecarCheckpointKind.INTENT
        and projection.operational_prerequisite
        is SidecarOperationalPrerequisite.NONE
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


def _utc_text(moment: datetime) -> str:
    """Canonical UTC text of one exact UTC datetime."""

    return moment.isoformat().replace("+00:00", "Z")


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


def _require_derived_id(name: str, value: str, prefix: str) -> None:
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived spawn identity")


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
