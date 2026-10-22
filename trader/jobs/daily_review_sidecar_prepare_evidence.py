"""V3-04V3d4c5b pure source-bound PREPARE task-binding evidence values.

This module owns exactly the pure value half of the d4c5b evidence
boundary: the frozen per-task original binding, the immutable
versioned evidence batch over one exact PREPARE manifest, the one
canonical payload text that is the single source of the batch's
content-addressed fingerprint and derived id, and the one frozen
task-spec digest rule the assembler mints and every strict reader
re-proves. It is value shapes and pure derivations only: it performs
no I/O, owns no transaction, row codec, or repository, decides no
acceptance, and never projects, routes, executes, or claims any task.

Every field of :class:`SidecarPrepareTaskBindingEvidence` is the exact
original business value of one genuine routed task captured while the
original routed task objects were still in memory at PREPARE assembly
time — the task and subject identities, the ordered input refs with
their exact digests, the UTC creation/decision-cutoff/deadline window,
the original invocation id and code revision, the content-addressed
route identity, the role-bound blind-packet binding, and the existing
``task_spec_sha256``. The constructor re-proves every derived identity
(``route_id``, ``blind_packet_id``) and recomputes the task-spec
digest from exactly these stored fields plus the registered route
fingerprint, so a substituted, partial, reordered, or hindsight value
never constructs. The batch constructor additionally re-proves the
work-plan identity, the manifest binding, the contiguous one-based
task ordinals, the fixed Judge A then Judge B role order inside every
contiguous work-item group, unique task ids and blind-packet digests,
and the canonical payload fingerprint and derived evidence id, so a
forged batch cannot exist and the persistence codec can treat value
construction as the final semantic authority exactly like the C1
manifest value it accompanies.

Canonical bytes are exact UTF-8 JSON with one domain-separated
``$schema`` tag, sorted keys, compact separators, ``ensure_ascii=False``
and no floats, booleans, or nulls anywhere in the frozen shape. The
task-spec digest is the one frozen rule the c2a assembler applies at
mint time (single-sourced here since d4c5b) — SHA-256 over the
domain-separated canonical payload of the complete business inputs
plus the route fingerprint — and it is deliberately unchanged in
schema and meaning from the pre-d4c5b assembler output.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from trader.jobs.daily_review_sidecar_prepare import (
    DailyReviewSidecarPrepareManifest,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_route_id,
    derive_sidecar_prepare_work_plan_id,
)

#: The one closed evidence schema version of this contract.
DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION = 1

#: Domain-separation tag of the canonical evidence batch payload.
SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA = (
    "v3.daily-review-sidecar.prepare-task-binding-evidence.v1"
)

#: Domain-separation tag of the derived evidence identity.
SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-task-binding-evidence-id.v1"
)

#: The one fixed opaque prefix of every evidence id.
SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_PREFIX = "drspe_"

#: Domain-separation tag of the one frozen task-spec digest payload.
#: Single-sourced here since d4c5b; the c2a assembler consumes this
#: helper so the minted digest and every later re-proof are one rule.
SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA = (
    "v3.daily-review-sidecar.prepare-task-spec.v1"
)

#: The exact original Judge A role spelling of the fixed order.
SIDECAR_PREPARE_JUDGE_A_ROLE = "daily_review.judge_a"

#: The exact original Judge B role spelling of the fixed order.
SIDECAR_PREPARE_JUDGE_B_ROLE = "daily_review.judge_b"

_HEX_DIGITS = frozenset("0123456789abcdef")


def sidecar_prepare_task_spec_sha256(
    *,
    task_id: str,
    subject_id: str,
    input_refs: tuple,
    created_at: datetime,
    decision_cutoff: datetime,
    deadline: datetime,
    invocation_id: str,
    code_revision: str,
    route_fingerprint: str,
) -> str:
    """The one frozen task-spec digest over the exact original values.

    SHA-256 over the domain-separated canonical JSON payload of the
    complete business inputs plus the registered route fingerprint —
    the exact rule the c2a assembler applied at mint time. The digest
    schema is deliberately unchanged: recomputing it verifies the
    original digest and never creates a fresh invocation or a new
    digest rule.
    """

    return _sha256_hex(
        _canonical_json(
            {
                "$schema": SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA,
                "business_inputs": {
                    "task_id": task_id,
                    "subject_id": subject_id,
                    "input_refs": [
                        [ref, ref_sha256] for ref, ref_sha256 in input_refs
                    ],
                    "created_at": created_at.isoformat(),
                    "decision_cutoff": decision_cutoff.isoformat(),
                    "deadline": deadline.isoformat(),
                    "invocation_id": invocation_id,
                    "code_revision": code_revision,
                },
                "route_fingerprint": route_fingerprint,
            }
        )
    )


def derive_sidecar_prepare_task_binding_evidence_id(
    occurrence_id: str, evidence_fingerprint: str
) -> str:
    """Derive the opaque evidence id from its occurrence and digest."""

    _require_text("occurrence_id", occurrence_id)
    _require_hex64("evidence_fingerprint", evidence_fingerprint)
    payload = {
        "$schema": SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_SCHEMA,
        "occurrence_id": occurrence_id,
        "evidence_fingerprint": evidence_fingerprint,
    }
    return SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_PREFIX + _sha256_hex(
        _canonical_json(payload)
    )


@dataclass(frozen=True, slots=True)
class SidecarPrepareTaskInputRef:
    """One ordered original task input ref and its exact digest."""

    ref: str
    sha256: str

    def __post_init__(self) -> None:
        _require_text("ref", self.ref)
        _require_hex64("sha256", self.sha256)


@dataclass(frozen=True, slots=True)
class SidecarPrepareTaskBindingEvidence:
    """One exact original routed-task binding captured at assembly.

    Every field is the original value from the exact routed task
    object and its V2a route snapshot; construction re-proves the
    derived route and blind-packet identities and recomputes the
    existing task-spec digest from exactly these fields, so a
    substituted subject, ref, time, provenance, or route value — any
    of which changes the committed digest — never constructs.
    """

    ordinal: int
    work_item_ordinal: int
    role: str
    work_item_id: str
    candidate_id: str
    source_sha256: str
    task_id: str
    subject_id: str
    input_refs: tuple[SidecarPrepareTaskInputRef, ...]
    created_at: datetime
    decision_cutoff: datetime
    deadline: datetime
    invocation_id: str
    code_revision: str
    route_id: str
    route_fingerprint: str
    blind_packet_id: str
    blind_packet_sha256: str
    task_spec_sha256: str

    def __post_init__(self) -> None:
        if type(self.ordinal) is not int or self.ordinal < 1:
            raise ValueError("ordinal must be a positive integer")
        if type(self.work_item_ordinal) is not int or self.work_item_ordinal < 1:
            raise ValueError("work_item_ordinal must be a positive integer")
        if self.role not in (
            SIDECAR_PREPARE_JUDGE_A_ROLE,
            SIDECAR_PREPARE_JUDGE_B_ROLE,
        ):
            raise ValueError("role must be one of the two fixed judge roles")
        for name in ("work_item_id", "candidate_id", "task_id", "subject_id"):
            _require_text(name, getattr(self, name))
        _require_hex64("source_sha256", self.source_sha256)
        if type(self.input_refs) is not tuple or not self.input_refs:
            raise ValueError("input_refs must be a non-empty tuple")
        refs: set[str] = set()
        for item in self.input_refs:
            if type(item) is not SidecarPrepareTaskInputRef:
                raise ValueError("input_refs items must be task input refs")
            if item.ref in refs:
                raise ValueError("input_refs must not repeat a ref identifier")
            refs.add(item.ref)
        _require_utc("created_at", self.created_at)
        _require_utc("decision_cutoff", self.decision_cutoff)
        _require_utc("deadline", self.deadline)
        _require_text("invocation_id", self.invocation_id)
        _require_code_revision("code_revision", self.code_revision)
        _require_hex64("route_fingerprint", self.route_fingerprint)
        _require_hex64("blind_packet_sha256", self.blind_packet_sha256)
        _require_hex64("task_spec_sha256", self.task_spec_sha256)
        if self.created_at >= self.deadline:
            raise ValueError("created_at must precede deadline")
        if self.decision_cutoff > self.deadline:
            raise ValueError("decision_cutoff cannot be after deadline")
        if self.route_id != derive_sidecar_prepare_route_id(self.route_fingerprint):
            raise ValueError(
                "route_id must be the derived route identity of the route "
                "fingerprint"
            )
        if self.blind_packet_id != derive_sidecar_prepare_blind_packet_id(
            self.blind_packet_sha256
        ):
            raise ValueError(
                "blind_packet_id must be the derived blind-packet identity "
                "of the packet digest"
            )
        if self.task_spec_sha256 != sidecar_prepare_task_spec_sha256(
            task_id=self.task_id,
            subject_id=self.subject_id,
            input_refs=tuple((item.ref, item.sha256) for item in self.input_refs),
            created_at=self.created_at,
            decision_cutoff=self.decision_cutoff,
            deadline=self.deadline,
            invocation_id=self.invocation_id,
            code_revision=self.code_revision,
            route_fingerprint=self.route_fingerprint,
        ):
            raise ValueError(
                "task_spec_sha256 must recompute from the exact evidence "
                "fields and the registered route fingerprint"
            )


@dataclass(frozen=True, slots=True)
class SidecarPrepareTaskBindingEvidenceBatch:
    """One immutable versioned evidence batch over one exact manifest.

    Carries the exact scene/intent/manifest/work-plan bindings and the
    complete ordered task evidence, plus the content-addressed batch
    fingerprint and derived id. Construction re-proves the work-plan
    identity, the contiguous one-based ordinals, the fixed Judge A
    then Judge B order inside every contiguous work-item group, unique
    task ids and blind-packet digests, and the fingerprint/id pair
    over the single-sourced canonical payload.
    """

    evidence_schema_version: int
    occurrence_id: str
    intent_checkpoint_id: str
    intent_fingerprint: str
    manifest_id: str
    manifest_fingerprint: str
    work_plan_id: str
    work_plan_sha256: str
    tasks: tuple[SidecarPrepareTaskBindingEvidence, ...]
    evidence_fingerprint: str
    evidence_id: str

    def __post_init__(self) -> None:
        if (
            type(self.evidence_schema_version) is not int
            or self.evidence_schema_version
            != DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION
        ):
            raise ValueError(
                "evidence_schema_version must be the exact evidence version"
            )
        _require_text("occurrence_id", self.occurrence_id)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        _require_text("manifest_id", self.manifest_id)
        _require_hex64("manifest_fingerprint", self.manifest_fingerprint)
        _require_hex64("work_plan_sha256", self.work_plan_sha256)
        _require_text("work_plan_id", self.work_plan_id)
        if self.work_plan_id != derive_sidecar_prepare_work_plan_id(
            self.work_plan_sha256
        ):
            raise ValueError(
                "work_plan_id must be the derived work-plan identity of the "
                "work-plan digest"
            )
        if type(self.tasks) is not tuple:
            raise ValueError("tasks must be a tuple of task evidence values")
        seen_task_ids: set[str] = set()
        seen_packets: set[str] = set()
        current_work_item_ordinal = 0
        expected_role: str | None = None
        for index, task in enumerate(self.tasks):
            if type(task) is not SidecarPrepareTaskBindingEvidence:
                raise ValueError("tasks items must be task evidence values")
            if task.ordinal != index + 1:
                raise ValueError("task ordinals must be the contiguous order 1..N")
            if task.task_id in seen_task_ids:
                raise ValueError("task ids must be unique within the batch")
            if task.blind_packet_sha256 in seen_packets:
                raise ValueError(
                    "blind packet digests must be unique within the batch"
                )
            seen_task_ids.add(task.task_id)
            seen_packets.add(task.blind_packet_sha256)
            if task.work_item_ordinal != current_work_item_ordinal:
                if task.work_item_ordinal != current_work_item_ordinal + 1:
                    raise ValueError(
                        "work item ordinals must be the contiguous order 1..M"
                    )
                current_work_item_ordinal = task.work_item_ordinal
                expected_role = SIDECAR_PREPARE_JUDGE_A_ROLE
            if task.role != expected_role:
                raise ValueError(
                    "each work item's tasks must carry the fixed Judge A "
                    "then Judge B role order"
                )
            expected_role = (
                SIDECAR_PREPARE_JUDGE_B_ROLE
                if expected_role is SIDECAR_PREPARE_JUDGE_A_ROLE
                else None
            )
        for group_ordinal in range(1, current_work_item_ordinal + 1):
            members = [
                task
                for task in self.tasks
                if task.work_item_ordinal == group_ordinal
            ]
            work_item_ids = {task.work_item_id for task in members}
            if len(work_item_ids) != 1 or len(members) != 2:
                raise ValueError(
                    "each work item must carry exactly two task evidence "
                    "values under one work item identity"
                )
        seen_work_item_ids = {
            task.work_item_id for task in self.tasks
        }
        if len(seen_work_item_ids) != current_work_item_ordinal:
            raise ValueError("work item ids must be unique within the batch")
        _require_hex64("evidence_fingerprint", self.evidence_fingerprint)
        if self.evidence_fingerprint != _sha256_hex(
            sidecar_prepare_task_binding_evidence_payload_json(self)
        ):
            raise ValueError(
                "evidence_fingerprint must be the digest of the canonical "
                "evidence payload"
            )
        _require_text("evidence_id", self.evidence_id)
        if self.evidence_id != derive_sidecar_prepare_task_binding_evidence_id(
            self.occurrence_id, self.evidence_fingerprint
        ):
            raise ValueError(
                "evidence_id must be the derived identity of the occurrence "
                "and the evidence fingerprint"
            )

    @property
    def task_count(self) -> int:
        """The complete task count of the batch: the tuple length."""

        return len(self.tasks)


@dataclass(frozen=True, slots=True)
class SidecarPrepareTaskBindingEvidenceRecord:
    """One immutable typed read of a committed evidence batch.

    Construction validates the frozen value shape and the stable
    cross-invariants — the evidence binds exactly the record's
    manifest identity and the store commit time never predates the
    acceptance it records. The canonical payload, the recomputed
    fingerprint/id, and every redundant column are proven by the
    persistence codec on every read.
    """

    evidence: SidecarPrepareTaskBindingEvidenceBatch
    manifest: DailyReviewSidecarPrepareManifest
    authorized_attempt_count: int
    accepted_at: datetime
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.manifest) is not DailyReviewSidecarPrepareManifest:
            raise ValueError(
                "manifest must be a DailyReviewSidecarPrepareManifest"
            )
        if type(self.evidence) is not SidecarPrepareTaskBindingEvidenceBatch:
            raise ValueError(
                "evidence must be a SidecarPrepareTaskBindingEvidenceBatch"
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
        if (
            self.evidence.manifest_id != self.manifest.manifest_id
            or self.evidence.manifest_fingerprint
            != self.manifest.manifest_fingerprint
        ):
            raise ValueError(
                "the evidence batch must bind the record's exact manifest"
            )


def build_sidecar_prepare_task_binding_evidence(
    *,
    evidence_schema_version: int,
    occurrence_id: str,
    intent_checkpoint_id: str,
    intent_fingerprint: str,
    manifest_id: str,
    manifest_fingerprint: str,
    work_plan_id: str,
    work_plan_sha256: str,
    tasks: tuple[SidecarPrepareTaskBindingEvidence, ...],
) -> SidecarPrepareTaskBindingEvidenceBatch:
    """Build one evidence batch from its exact captured task values.

    The minimal pure producer-side extraction: the caller (the one
    genuine PREPARE assembler path) supplies only the captured original
    values; the fingerprint and id are derived here through the same
    single-sourced payload builder every strict reader re-proves. The
    returned strict constructor re-proves the complete content
    addressing, so this builder can never mint a batch any reader
    would classify as forged. It grants no persistence, acceptance,
    projection, or execution authority.
    """

    fingerprint = _sha256_hex(
        _canonical_json(
            _evidence_payload(
                evidence_schema_version=evidence_schema_version,
                occurrence_id=occurrence_id,
                intent_checkpoint_id=intent_checkpoint_id,
                intent_fingerprint=intent_fingerprint,
                manifest_id=manifest_id,
                manifest_fingerprint=manifest_fingerprint,
                work_plan_id=work_plan_id,
                work_plan_sha256=work_plan_sha256,
                tasks=tasks,
            )
        )
    )
    return SidecarPrepareTaskBindingEvidenceBatch(
        evidence_schema_version=evidence_schema_version,
        occurrence_id=occurrence_id,
        intent_checkpoint_id=intent_checkpoint_id,
        intent_fingerprint=intent_fingerprint,
        manifest_id=manifest_id,
        manifest_fingerprint=manifest_fingerprint,
        work_plan_id=work_plan_id,
        work_plan_sha256=work_plan_sha256,
        tasks=tasks,
        evidence_fingerprint=fingerprint,
        evidence_id=derive_sidecar_prepare_task_binding_evidence_id(
            occurrence_id, fingerprint
        ),
    )


def sidecar_prepare_task_binding_evidence_payload_json(
    batch: SidecarPrepareTaskBindingEvidenceBatch,
) -> str:
    """Freeze the canonical payload text of one validated batch.

    The exact stored ``payload_json`` column and the one fingerprint
    preimage; single-sourced here so capture-time content addressing
    and persistence-time encoding can never diverge.
    """

    return _canonical_json(
        _evidence_payload(
            evidence_schema_version=batch.evidence_schema_version,
            occurrence_id=batch.occurrence_id,
            intent_checkpoint_id=batch.intent_checkpoint_id,
            intent_fingerprint=batch.intent_fingerprint,
            manifest_id=batch.manifest_id,
            manifest_fingerprint=batch.manifest_fingerprint,
            work_plan_id=batch.work_plan_id,
            work_plan_sha256=batch.work_plan_sha256,
            tasks=batch.tasks,
        )
    )


def _evidence_payload(
    *,
    evidence_schema_version: int,
    occurrence_id: str,
    intent_checkpoint_id: str,
    intent_fingerprint: str,
    manifest_id: str,
    manifest_fingerprint: str,
    work_plan_id: str,
    work_plan_sha256: str,
    tasks: tuple,
) -> dict:
    """The canonical semantic payload of one batch: every field."""

    return {
        "$schema": SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA,
        "evidence_schema_version": evidence_schema_version,
        "occurrence_id": occurrence_id,
        "intent_checkpoint_id": intent_checkpoint_id,
        "intent_fingerprint": intent_fingerprint,
        "manifest_id": manifest_id,
        "manifest_fingerprint": manifest_fingerprint,
        "work_plan_id": work_plan_id,
        "work_plan_sha256": work_plan_sha256,
        "task_count": len(tasks),
        "tasks": [
            {
                "ordinal": task.ordinal,
                "work_item_ordinal": task.work_item_ordinal,
                "role": task.role,
                "work_item_id": task.work_item_id,
                "candidate_id": task.candidate_id,
                "source_sha256": task.source_sha256,
                "task_id": task.task_id,
                "subject_id": task.subject_id,
                "input_refs": [
                    [item.ref, item.sha256] for item in task.input_refs
                ],
                "created_at": task.created_at.isoformat(),
                "decision_cutoff": task.decision_cutoff.isoformat(),
                "deadline": task.deadline.isoformat(),
                "invocation_id": task.invocation_id,
                "code_revision": task.code_revision,
                "route_id": task.route_id,
                "route_fingerprint": task.route_fingerprint,
                "blind_packet_id": task.blind_packet_id,
                "blind_packet_sha256": task.blind_packet_sha256,
                "task_spec_sha256": task.task_spec_sha256,
            }
            for task in tasks
        ],
    }


def _canonical_json(payload: object) -> str:
    """Deterministic JSON: sorted keys, compact, unicode kept."""

    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha256_hex(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _require_text(name: str, value: str) -> None:
    if type(value) is not str or not value or len(value) > 256:
        raise ValueError(f"{name} must be bounded non-empty text")


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")


def _require_code_revision(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 40
        or any(char not in _HEX_DIGITS for char in value)
    ):
        raise ValueError(f"{name} must be a lowercase Git commit identity")


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        raise ValueError(f"{name} must be a UTC-aware datetime")
