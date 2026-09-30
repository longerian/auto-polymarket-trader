"""Pure V3-04V3c1 daily-review PREPARE manifest value contracts.

This module freezes the domain half of exactly one authority boundary:
the durable, content-addressed registration of what a (future,
separately reviewed) deterministic daily-review PREPARE producer
planned — ordered source-bound inputs, one content-addressed work
plan, ordered work items, tasks with route and blind-packet bindings,
and ordered output expectations — bound to one already registered
sidecar occurrence, its immutable parent ``JobIdentity``/fingerprint,
and the exact persisted sequence-1 ``prepare`` ``intent`` checkpoint.
The stored manifest is effect-output registration only: it proves no
prepare work executed, no output content exists, and no blind packet
was consumed; it carries, authorizes, and infers no checkpoint, and it
makes no SPAWN, Agent, backend/route, IO, runtime, scheduler,
delivery, Product Control, or trading decision.

The closed producer contract is exactly
``daily_review.dual_judge.prepare`` version ``1``: only that exact
pair may construct a manifest, and every other identifier, version
(including ``0``, ``2``, negatives, and ``bool``), or coercion path
rejects with fixed secret-safe text before any transaction. The
manifest is strict **data**, not a capability: direct construction is
legal, but content addressing is enforced structurally —
``__post_init__`` recomputes ``manifest_fingerprint`` and
``manifest_id`` from the semantic fields and rejects any mismatch, so
a forged identity/fingerprint pair cannot construct, and no private
mint capability exists.
:func:`build_daily_review_sidecar_prepare_manifest` is the one pure
producer-side builder over the exact semantic fields: it single-sources
the canonical payload builder, fingerprint, and manifest-id derivation
through the same helpers every reader uses (the V3-04V3c2a ADR §7.1
minimal extraction), changes no value/codec/persistence semantics, and
grants no acceptance or effect authority.

Direct construction is strict and non-coercing: exact built-in
``str``/``int``/``tuple`` types only (never subclasses, ``bool``,
lists, or duck types), nested refs/expectations/tasks/items require
their exact classes, every embedded parent-identity field is
revalidated through the same exact bounded rules, identifiers and
refs are bounded nonblank text,
every digest/fingerprint is exactly 64 lowercase hex digits, times
require the exact UTC ``datetime`` shape of the sibling contracts, and
``intent_evidence`` reuses the existing ``SidecarEvidenceRef``. The
namespace rules are structural: input ids and refs, work-item ids,
task ids, task-spec digests, blind-packet ids, and output ids are each
unique across their namespace (task ids, task-spec digests,
blind-packet ids, and output ids globally across the manifest), one
output-contract name never appears with two different schema digests,
and the derived ``plan_id``/``route_id``/``blind_packet_id`` must
equal their digest-derived identities. An ordered empty
``work_items`` tuple is a valid manifest — the deterministic
zero-ready PREPARE result — and stays source-bound through the
required non-empty inputs and the one work-plan binding. The
command's ``claim_token`` is an ownership capability input excluded
from ``repr`` and from every persisted payload, fingerprint, and
record. Rejections are fixed text that never echoes the rejected
value. The module imports only the standard library and its own
``trader.jobs`` contracts; the strict row codec and the
redundant-column cross-validation live in
:mod:`trader.persistence.sidecar_prepare_manifest`, and the sole
acceptance authority is the repository transaction.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps as _json_dumps

from trader.jobs.daily_review_sidecar import (
    SIDECAR_IDENTIFIER_MAX_LENGTH,
    SidecarEvidenceRef,
)
from trader.jobs.job import JobIdentity, JobSubjectType

#: The one closed producer contract that may register a manifest.
DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT = "daily_review.dual_judge.prepare"

#: The one closed producer contract version that may register a manifest.
DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION = 1

#: Exact schema version of one prepare-manifest row.
DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION = 1

#: Domain-separation tag for the manifest semantic fingerprint.
SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA = (
    "v3.daily-review-sidecar.prepare-manifest.semantic.v1"
)

#: Domain-separation tag for the derived manifest identity tuple.
SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA = (
    "v3.daily-review-sidecar.prepare-manifest.identity.v1"
)

#: Domain-separation tag for the derived work-plan identity.
SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-manifest.work-plan-identity.v1"
)

#: Domain-separation tag for the derived route identity.
SIDECAR_PREPARE_ROUTE_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-manifest.route-identity.v1"
)

#: Domain-separation tag for the derived blind-packet identity.
SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-manifest.blind-packet-identity.v1"
)

#: Opaque fixed prefix of every derived manifest id.
SIDECAR_PREPARE_MANIFEST_ID_PREFIX = "drspm_"

#: Opaque fixed prefix of every derived work-plan id.
SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX = "drspmw_"

#: Opaque fixed prefix of every derived route id.
SIDECAR_PREPARE_ROUTE_ID_PREFIX = "drspmr_"

#: Opaque fixed prefix of every derived blind-packet id.
SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX = "drspmp_"

_HEX_DIGITS = frozenset("0123456789abcdef")


def _canonical_json(payload) -> str:
    """Deterministic JSON: sorted keys, no whitespace, unicode kept.

    Byte-identical to the store's canonical serialization helper; kept
    local so the pure value module imports only the standard library
    and its own ``trader.jobs`` contracts, exactly like the sibling
    sidecar domain module. Delimiter concatenation and ``repr`` are
    forbidden everywhere identities are derived.
    """

    return _json_dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha256_hex(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _manifest_semantic_payload(
    *,
    manifest_schema_version: int,
    producer_contract: str,
    producer_contract_version: int,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    intent_checkpoint_id: str,
    intent_fingerprint: str,
    intent_operation_key: str,
    intent_idempotency_key: str,
    intent_evidence: tuple,
    inputs: tuple,
    work_plan: "SidecarPrepareWorkPlanRef",
    work_items: tuple,
) -> dict:
    """The one single-sourced canonical semantic payload over exact fields.

    Both the public manifest payload helper and the pure manifest
    builder below build their payload exclusively through this
    function, so the payload text, the fingerprint preimage, and the
    manifest identity derivation can never drift apart.
    """

    identity = parent_job_identity
    return {
        "$schema": SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA,
        "manifest_schema_version": manifest_schema_version,
        "producer_contract": producer_contract,
        "producer_contract_version": producer_contract_version,
        "occurrence_id": occurrence_id,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "parent_job_fingerprint": parent_job_fingerprint,
        "intent_checkpoint_id": intent_checkpoint_id,
        "intent_fingerprint": intent_fingerprint,
        "intent_operation_key": intent_operation_key,
        "intent_idempotency_key": intent_idempotency_key,
        "intent_evidence": [
            {"ref": item.ref, "sha256": item.sha256}
            for item in intent_evidence
        ],
        "inputs": [
            {
                "input_id": item.input_id,
                "ref": item.ref,
                "sha256": item.sha256,
            }
            for item in inputs
        ],
        "work_plan": {
            "plan_id": work_plan.plan_id,
            "ref": work_plan.ref,
            "sha256": work_plan.sha256,
        },
        "work_items": [
            {
                "work_item_id": item.work_item_id,
                "semantic_sha256": item.semantic_sha256,
                "tasks": [
                    {
                        "task_id": task.task_id,
                        "task_spec_sha256": task.task_spec_sha256,
                        "route": {
                            "route_id": task.route.route_id,
                            "route_fingerprint": task.route.route_fingerprint,
                        },
                        "blind_packet": {
                            "blind_packet_id": task.blind_packet.blind_packet_id,
                            "sha256": task.blind_packet.sha256,
                        },
                        "outputs": [
                            {
                                "output_id": output.output_id,
                                "output_contract": output.output_contract,
                                "output_schema_sha256": output.output_schema_sha256,
                            }
                            for output in task.outputs
                        ],
                    }
                    for task in item.tasks
                ],
            }
            for item in work_items
        ],
    }


def sidecar_prepare_manifest_payload(manifest: "DailyReviewSidecarPrepareManifest"):
    """Build the canonical ``$schema``-tagged semantic payload object.

    Covers the manifest schema version, the producer contract/version,
    the occurrence id, the complete parent ``JobIdentity`` fields plus
    the parent fingerprint, the complete intent binding with the
    ordered intent evidence, the ordered inputs, the work-plan
    binding, and every ordered work item/task/route/blind-packet/
    output field. Ownership and time are deliberately excluded: the
    authorized attempt count, acceptance times, and the claim token
    never participate, so the identical manifest accepted by a
    replacement owner after reclaim stays byte/semantically identical
    and replays.
    """

    return _manifest_semantic_payload(
        manifest_schema_version=manifest.manifest_schema_version,
        producer_contract=manifest.producer_contract,
        producer_contract_version=manifest.producer_contract_version,
        occurrence_id=manifest.occurrence_id,
        parent_job_identity=manifest.parent_job_identity,
        parent_job_fingerprint=manifest.parent_job_fingerprint,
        intent_checkpoint_id=manifest.intent_checkpoint_id,
        intent_fingerprint=manifest.intent_fingerprint,
        intent_operation_key=manifest.intent_operation_key,
        intent_idempotency_key=manifest.intent_idempotency_key,
        intent_evidence=manifest.intent_evidence,
        inputs=manifest.inputs,
        work_plan=manifest.work_plan,
        work_items=manifest.work_items,
    )


def sidecar_prepare_manifest_payload_json(
    manifest: "DailyReviewSidecarPrepareManifest",
) -> str:
    """Freeze the exact canonical semantic payload text of one manifest.

    This text is the stored ``payload_json`` column and the one
    fingerprint preimage; reordering any ordered collection changes it
    and therefore the manifest identity.
    """

    return _canonical_json(sidecar_prepare_manifest_payload(manifest))


def derive_sidecar_prepare_manifest_id(
    intent_checkpoint_id: str, manifest_fingerprint: str
) -> str:
    """Derive the opaque manifest id from its intent binding plus digest.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact sequence-1 intent checkpoint id and the manifest fingerprint,
    carrying the opaque fixed prefix. Canonical JSON, never delimiter
    concatenation, so identifier and digest boundaries can never alias.
    """

    _require_text("intent_checkpoint_id", intent_checkpoint_id)
    _require_hex64("manifest_fingerprint", manifest_fingerprint)
    payload = {
        "$schema": SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA,
        "intent_checkpoint_id": intent_checkpoint_id,
        "manifest_fingerprint": manifest_fingerprint,
    }
    return SIDECAR_PREPARE_MANIFEST_ID_PREFIX + _sha256_hex(
        _canonical_json(payload)
    )


def derive_sidecar_prepare_work_plan_id(sha256: str) -> str:
    """Derive the opaque work-plan id from the work-plan digest."""

    _require_hex64("sha256", sha256)
    payload = {"$schema": SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA, "sha256": sha256}
    return SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX + _sha256_hex(
        _canonical_json(payload)
    )


def derive_sidecar_prepare_route_id(route_fingerprint: str) -> str:
    """Derive the opaque route id from the route fingerprint."""

    _require_hex64("route_fingerprint", route_fingerprint)
    payload = {
        "$schema": SIDECAR_PREPARE_ROUTE_ID_SCHEMA,
        "route_fingerprint": route_fingerprint,
    }
    return SIDECAR_PREPARE_ROUTE_ID_PREFIX + _sha256_hex(_canonical_json(payload))


def derive_sidecar_prepare_blind_packet_id(sha256: str) -> str:
    """Derive the opaque blind-packet id from the packet digest."""

    _require_hex64("sha256", sha256)
    payload = {"$schema": SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA, "sha256": sha256}
    return SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX + _sha256_hex(
        _canonical_json(payload)
    )


def build_daily_review_sidecar_prepare_manifest(
    *,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    intent_checkpoint_id: str,
    intent_fingerprint: str,
    intent_operation_key: str,
    intent_idempotency_key: str,
    intent_evidence: tuple[SidecarEvidenceRef, ...],
    inputs: "tuple[SidecarPrepareInputRef, ...]",
    work_plan: "SidecarPrepareWorkPlanRef",
    work_items: "tuple[SidecarPrepareWorkItem, ...]",
) -> "DailyReviewSidecarPrepareManifest":
    """Build one manifest from its exact semantic fields (V3-04V3c2a §7.1).

    The minimal pure producer-side extraction permitted by the frozen
    ADR: the caller supplies only the manifest's semantic fields — the
    schema version, producer contract, and producer contract version
    are the frozen C1 constants, and the manifest fingerprint and id
    are derived here through the same single-sourced payload builder
    and identity helpers every other reader uses. The returned strict
    constructor re-proves the complete content addressing, so the
    builder can never mint a manifest the repository would reject as
    forged. It grants no persistence, acceptance, or effect authority.
    """

    manifest_fingerprint = _sha256_hex(
        _canonical_json(
            _manifest_semantic_payload(
                manifest_schema_version=(DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION),
                producer_contract=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
                producer_contract_version=(
                    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION
                ),
                occurrence_id=occurrence_id,
                parent_job_identity=parent_job_identity,
                parent_job_fingerprint=parent_job_fingerprint,
                intent_checkpoint_id=intent_checkpoint_id,
                intent_fingerprint=intent_fingerprint,
                intent_operation_key=intent_operation_key,
                intent_idempotency_key=intent_idempotency_key,
                intent_evidence=intent_evidence,
                inputs=inputs,
                work_plan=work_plan,
                work_items=work_items,
            )
        )
    )
    return DailyReviewSidecarPrepareManifest(
        manifest_schema_version=DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
        producer_contract=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
        producer_contract_version=DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
        occurrence_id=occurrence_id,
        parent_job_identity=parent_job_identity,
        parent_job_fingerprint=parent_job_fingerprint,
        intent_checkpoint_id=intent_checkpoint_id,
        intent_fingerprint=intent_fingerprint,
        intent_operation_key=intent_operation_key,
        intent_idempotency_key=intent_idempotency_key,
        intent_evidence=intent_evidence,
        inputs=inputs,
        work_plan=work_plan,
        work_items=work_items,
        manifest_fingerprint=manifest_fingerprint,
        manifest_id=derive_sidecar_prepare_manifest_id(
            intent_checkpoint_id, manifest_fingerprint
        ),
    )


@dataclass(frozen=True, slots=True)
class SidecarPrepareInputRef:
    """One ordered source-bound input binding: id, ref, and digest."""

    input_id: str
    ref: str
    sha256: str

    def __post_init__(self) -> None:
        _require_text("input_id", self.input_id)
        _require_text("ref", self.ref)
        _require_hex64("sha256", self.sha256)


@dataclass(frozen=True, slots=True)
class SidecarPrepareWorkPlanRef:
    """The one content-addressed work-plan binding of a manifest.

    ``plan_id`` is derived from ``sha256`` under the work-plan
    identity separator; an id that does not equal the derived identity
    of the digest beside it rejects.
    """

    plan_id: str
    ref: str
    sha256: str

    def __post_init__(self) -> None:
        _require_text("ref", self.ref)
        _require_hex64("sha256", self.sha256)
        _require_text("plan_id", self.plan_id)
        if self.plan_id != derive_sidecar_prepare_work_plan_id(self.sha256):
            raise ValueError(
                "plan_id must be the derived work-plan identity of the "
                "work-plan digest"
            )


@dataclass(frozen=True, slots=True)
class SidecarPrepareRouteRef:
    """One opaque route binding: id plus its content fingerprint.

    ``route_id`` is derived from ``route_fingerprint`` under the route
    identity separator; the fingerprint is producer-supplied content
    addressing only — this module performs no route resolution,
    activation, or profile check.
    """

    route_id: str
    route_fingerprint: str

    def __post_init__(self) -> None:
        _require_hex64("route_fingerprint", self.route_fingerprint)
        _require_text("route_id", self.route_id)
        if self.route_id != derive_sidecar_prepare_route_id(
            self.route_fingerprint
        ):
            raise ValueError(
                "route_id must be the derived route identity of the route "
                "fingerprint"
            )


@dataclass(frozen=True, slots=True)
class SidecarPrepareBlindPacketRef:
    """One opaque blind-packet binding: id plus its digest."""

    blind_packet_id: str
    sha256: str

    def __post_init__(self) -> None:
        _require_hex64("sha256", self.sha256)
        _require_text("blind_packet_id", self.blind_packet_id)
        if self.blind_packet_id != derive_sidecar_prepare_blind_packet_id(
            self.sha256
        ):
            raise ValueError(
                "blind_packet_id must be the derived blind-packet identity "
                "of the packet digest"
            )


@dataclass(frozen=True, slots=True)
class SidecarPrepareOutputExpectation:
    """One ordered expected-output binding.

    Identifies the future output and binds an expected output contract
    plus that contract's schema digest. It deliberately carries no
    output-content digest: the future output does not exist at PREPARE
    time, so a digest of it is structurally unrepresentable.
    """

    output_id: str
    output_contract: str
    output_schema_sha256: str

    def __post_init__(self) -> None:
        _require_text("output_id", self.output_id)
        _require_text("output_contract", self.output_contract)
        _require_hex64("output_schema_sha256", self.output_schema_sha256)


@dataclass(frozen=True, slots=True)
class SidecarPrepareTask:
    """One ordered task of one work item.

    Carries the task identity, the full task-spec digest, the
    content-addressed route binding, the blind-packet binding, and the
    ordered non-empty output expectations the future SPAWN boundary
    will anchor on.
    """

    task_id: str
    task_spec_sha256: str
    route: SidecarPrepareRouteRef
    blind_packet: SidecarPrepareBlindPacketRef
    outputs: tuple[SidecarPrepareOutputExpectation, ...]

    def __post_init__(self) -> None:
        _require_text("task_id", self.task_id)
        _require_hex64("task_spec_sha256", self.task_spec_sha256)
        if type(self.route) is not SidecarPrepareRouteRef:
            raise ValueError("route must be a SidecarPrepareRouteRef")
        if type(self.blind_packet) is not SidecarPrepareBlindPacketRef:
            raise ValueError("blind_packet must be a SidecarPrepareBlindPacketRef")
        if type(self.outputs) is not tuple or not self.outputs:
            raise ValueError(
                "outputs must be a non-empty tuple of output expectations"
            )
        for output in self.outputs:
            if type(output) is not SidecarPrepareOutputExpectation:
                raise ValueError(
                    "outputs items must be SidecarPrepareOutputExpectation values"
                )


@dataclass(frozen=True, slots=True)
class SidecarPrepareWorkItem:
    """One ordered work item: identity, semantic digest, and tasks."""

    work_item_id: str
    semantic_sha256: str
    tasks: tuple[SidecarPrepareTask, ...]

    def __post_init__(self) -> None:
        _require_text("work_item_id", self.work_item_id)
        _require_hex64("semantic_sha256", self.semantic_sha256)
        if type(self.tasks) is not tuple or not self.tasks:
            raise ValueError("tasks must be a non-empty tuple of tasks")
        for task in self.tasks:
            if type(task) is not SidecarPrepareTask:
                raise ValueError("tasks items must be SidecarPrepareTask values")


@dataclass(frozen=True, slots=True)
class DailyReviewSidecarPrepareManifest:
    """One immutable, content-addressed daily-review PREPARE manifest.

    Construction validates the closed producer contract, the strict
    value shapes, every namespace uniqueness rule, the internal parent
    binding, and — structurally — the content addressing: the
    ``manifest_fingerprint`` must be the SHA-256 of the canonical
    semantic payload and the ``manifest_id`` its derived identity, so a
    forged identity/fingerprint pair cannot construct. Ownership and
    acceptance time are not manifest semantics and never participate.
    """

    manifest_schema_version: int
    producer_contract: str
    producer_contract_version: int
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    intent_checkpoint_id: str
    intent_fingerprint: str
    intent_operation_key: str
    intent_idempotency_key: str
    intent_evidence: tuple[SidecarEvidenceRef, ...]
    inputs: tuple[SidecarPrepareInputRef, ...]
    work_plan: SidecarPrepareWorkPlanRef
    work_items: tuple[SidecarPrepareWorkItem, ...]
    manifest_fingerprint: str
    manifest_id: str

    def __post_init__(self) -> None:
        if (
            type(self.manifest_schema_version) is not int
            or self.manifest_schema_version
            != DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION
        ):
            raise ValueError(
                "manifest_schema_version must be the exact prepare-manifest "
                "schema version"
            )
        if (
            type(self.producer_contract) is not str
            or self.producer_contract != DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT
        ):
            raise ValueError(
                "producer_contract must be the exact closed daily-review "
                "prepare producer contract"
            )
        if (
            type(self.producer_contract_version) is not int
            or self.producer_contract_version
            != DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION
        ):
            raise ValueError(
                "producer_contract_version must be the exact closed "
                "daily-review prepare producer contract version"
            )
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.parent_job_identity) is not JobIdentity:
            raise ValueError("parent_job_identity must be a JobIdentity")
        # The manifest payload owns every embedded identity field: the
        # legacy JobIdentity constructor accepts str subclasses and
        # unbounded text, so each embedded field is revalidated under
        # this contract's exact bounded rules.
        parent_identity = self.parent_job_identity
        _require_text("parent_job_identity.job_id", parent_identity.job_id)
        _require_text("parent_job_identity.job_type", parent_identity.job_type)
        if type(parent_identity.subject_type) is not JobSubjectType:
            raise ValueError(
                "parent_job_identity.subject_type must be a JobSubjectType member"
            )
        _require_text("parent_job_identity.subject_id", parent_identity.subject_id)
        _require_text(
            "parent_job_identity.idempotency_key",
            parent_identity.idempotency_key,
        )
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        _require_text("intent_operation_key", self.intent_operation_key)
        _require_text("intent_idempotency_key", self.intent_idempotency_key)
        _require_evidence(self.intent_evidence)
        if type(self.parent_job_identity.subject_id) is not str or (
            self.parent_job_identity.subject_id != self.occurrence_id
        ):
            raise ValueError(
                "the manifest parent binding must be internally consistent: "
                "the parent job subject must equal the occurrence id"
            )
        if type(self.inputs) is not tuple or not self.inputs:
            raise ValueError("inputs must be a non-empty tuple of input refs")
        input_ids: set[str] = set()
        input_refs: set[str] = set()
        for item in self.inputs:
            if type(item) is not SidecarPrepareInputRef:
                raise ValueError("inputs items must be SidecarPrepareInputRef values")
            if item.input_id in input_ids:
                raise ValueError("input ids must be unique within the inputs")
            if item.ref in input_refs:
                raise ValueError(
                    "input refs must not repeat, even when byte-identical"
                )
            input_ids.add(item.input_id)
            input_refs.add(item.ref)
        if type(self.work_plan) is not SidecarPrepareWorkPlanRef:
            raise ValueError("work_plan must be a SidecarPrepareWorkPlanRef")
        if type(self.work_items) is not tuple:
            raise ValueError("work_items must be a tuple of work items")
        work_item_ids: set[str] = set()
        task_ids: set[str] = set()
        task_spec_digests: set[str] = set()
        blind_packet_ids: set[str] = set()
        output_ids: set[str] = set()
        output_contract_digests: dict[str, str] = {}
        for item in self.work_items:
            if type(item) is not SidecarPrepareWorkItem:
                raise ValueError(
                    "work_items items must be SidecarPrepareWorkItem values"
                )
            if item.work_item_id in work_item_ids:
                raise ValueError(
                    "work item ids must be unique within the work items"
                )
            work_item_ids.add(item.work_item_id)
            for task in item.tasks:
                if task.task_id in task_ids:
                    raise ValueError(
                        "task ids must be unique across the entire manifest"
                    )
                task_ids.add(task.task_id)
                if task.task_spec_sha256 in task_spec_digests:
                    raise ValueError(
                        "task spec digests must be unique across the entire "
                        "manifest; equal task specs are duplicate work"
                    )
                task_spec_digests.add(task.task_spec_sha256)
                if task.blind_packet.blind_packet_id in blind_packet_ids:
                    raise ValueError(
                        "blind packet ids must be unique per task across the "
                        "entire manifest"
                    )
                blind_packet_ids.add(task.blind_packet.blind_packet_id)
                for output in task.outputs:
                    if output.output_id in output_ids:
                        raise ValueError(
                            "output ids must be unique across the entire "
                            "manifest"
                        )
                    output_ids.add(output.output_id)
                    previous = output_contract_digests.setdefault(
                        output.output_contract, output.output_schema_sha256
                    )
                    if previous != output.output_schema_sha256:
                        raise ValueError(
                            "one output contract name must not appear with "
                            "two different schema digests"
                        )
        _require_hex64("manifest_fingerprint", self.manifest_fingerprint)
        _require_text("manifest_id", self.manifest_id)
        fingerprint = _sha256_hex(sidecar_prepare_manifest_payload_json(self))
        if self.manifest_fingerprint != fingerprint:
            raise ValueError(
                "manifest_fingerprint must be the digest of the canonical "
                "manifest payload"
            )
        if self.manifest_id != derive_sidecar_prepare_manifest_id(
            self.intent_checkpoint_id, fingerprint
        ):
            raise ValueError(
                "manifest_id must be the derived identity of the intent "
                "binding and the manifest fingerprint"
            )


@dataclass(frozen=True, slots=True)
class AcceptSidecarPrepareManifestCommand:
    """One immutable manifest acceptance request; fail-closed on
    construction.

    ``occurrence_id`` is the identity/binding of the registered
    occurrence the acceptance targets and must equal the manifest's
    own occurrence binding. The claim token is an ownership capability
    input only: it is never rendered (excluded from ``repr``) and
    never persisted, fingerprinted, or exposed by any read value.
    """

    occurrence_id: str
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)
    manifest: DailyReviewSidecarPrepareManifest

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.expected_attempt_count) is not int:
            raise ValueError("expected_attempt_count must be an integer")
        if self.expected_attempt_count < 1:
            raise ValueError("expected_attempt_count must be positive")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)
        if type(self.manifest) is not DailyReviewSidecarPrepareManifest:
            raise ValueError(
                "manifest must be a DailyReviewSidecarPrepareManifest"
            )
        if self.manifest.occurrence_id != self.occurrence_id:
            raise ValueError(
                "the command occurrence id must equal the manifest "
                "occurrence binding"
            )


@dataclass(frozen=True, slots=True)
class SidecarPrepareManifestRecord:
    """One immutable typed read of a committed manifest row.

    Construction validates the frozen value shape; the canonical
    payload, the recomputed fingerprint/id, every derived identity,
    and every redundant column are proven by the persistence codec on
    every read. ``accepted_at`` is the command's occurrence time and
    ``recorded_at`` is store-observed commit time; neither carries
    manifest semantics, but the pair carries one stable ordering
    invariant — ``recorded_at`` never precedes ``accepted_at`` — so an
    acceptance-metadata pair no committed row could satisfy fails
    closed at construction and at decode, never as a readable record.
    """

    manifest: DailyReviewSidecarPrepareManifest
    authorized_attempt_count: int
    accepted_at: datetime
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.manifest) is not DailyReviewSidecarPrepareManifest:
            raise ValueError(
                "manifest must be a DailyReviewSidecarPrepareManifest"
            )
        if type(self.authorized_attempt_count) is not int:
            raise ValueError("authorized_attempt_count must be an integer")
        if self.authorized_attempt_count < 1:
            raise ValueError("authorized_attempt_count must be positive")
        _require_utc("accepted_at", self.accepted_at)
        _require_utc("recorded_at", self.recorded_at)
        if self.recorded_at < self.accepted_at:
            raise ValueError(
                "recorded_at must not precede accepted_at; the store "
                "commit time never predates the acceptance it records"
            )


def _require_evidence(evidence: tuple[SidecarEvidenceRef, ...]) -> None:
    if type(evidence) is not tuple or not evidence:
        raise ValueError("evidence must be a non-empty tuple of evidence refs")
    seen: set[str] = set()
    for item in evidence:
        if type(item) is not SidecarEvidenceRef:
            raise ValueError("evidence items must be SidecarEvidenceRef values")
        if item.ref in seen:
            raise ValueError("evidence refs must not repeat")
        seen.add(item.ref)


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        raise ValueError(f"{name} must be bounded non-empty text")


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        raise ValueError(f"{name} must be a UTC-aware datetime")


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
