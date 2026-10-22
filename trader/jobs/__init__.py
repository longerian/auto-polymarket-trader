"""Isolated V3 durable-job contracts.

``trader.jobs`` currently exposes exactly the V3-02A pure error
taxonomy (the typed ``ErrorClass``/``ErrorScope`` vocabularies and the
minimal frozen/slots ``ErrorClassification`` evidence pair), the V3-02B1
immutable job snapshots (the exact ``JobStatus``/``JobSubjectType``
vocabularies, the frozen/slots ``JobIdentity``, and the frozen/slots
``DomainJob`` with its strict non-coercing construction and per-status
evidence-shape invariants), and the V3-02B2 pure lifecycle transition
kernel: the exact ``JobTransitionKind`` vocabulary, the frozen/slots
``JobTransition`` command and ``JobTransitionResult`` evidence record,
the one pure ``apply_job_transition(job, command)`` function over the
closed transition table, and the typed secret-safe
``StaleAttemptRejection``/``IllegalEdgeRejection``/
``TransitionInvariantRejection`` domain rejections. The kernel is
deterministic, side-effect-free, and clock-free; it performs no
persistence, replay/deduplication, transaction, compare-and-swap,
claim/reclaim, or fencing (V3-02C+). It also exposes the V3-04V1 pure
daily-review sidecar occurrence/checkpoint contracts: the exact
``SidecarPhase``/``SidecarCheckpointKind`` vocabularies, the one fixed
``SIDECAR_CHECKPOINT_SEQUENCE`` chain, the frozen/slots
``SidecarEvidenceRef``/``SidecarCheckpointCommand``/
``SidecarCheckpointRecord``/``DailyReviewSidecarOccurrence`` values,
and the sidecar parent-job identity contract — value shapes only; the
canonical fingerprints, derived ids, strict row codecs, and the private
repository are owned by ``trader.persistence``. It also exposes the
V3-04V3a pure deterministic continuation projection: the exact
``SidecarCheckpointProgress``/``SidecarContinuationAction``/
``SidecarOperationalPrerequisite``/``SidecarContinuationReason``
vocabularies, the frozen/slots matrix-validated
``DailyReviewSidecarContinuationProjection`` record, and the one pure
``project_daily_review_sidecar_continuation`` projector over one
already strictly reconstructed occurrence — interpretation only; the
projector executes no phase, writes no checkpoint, and owns no
runtime/Agent/persistence authority. It also exposes the V3-04V3c1
pure daily-review PREPARE manifest contracts: the closed
``daily_review.dual_judge.prepare`` producer contract/version, the
frozen/slots input/work-plan/route/blind-packet/output-expectation/
task/work-item refs, the structurally content-addressed
``DailyReviewSidecarPrepareManifest`` (whose constructor recomputes
its fingerprint and derived identity), the claim-token-fenced
``AcceptSidecarPrepareManifestCommand``, the
``SidecarPrepareManifestRecord`` read handoff, and the canonical
payload/derivation builders — value shapes only; the strict row
codec, the redundant-column fence, and the sole acceptance
transaction are owned by ``trader.persistence``. The package imports no
V2 production module (operations, storage, automation, CLI, execution)
and is imported by no V2 production module. ``DomainJob`` is a data
snapshot, not an order-submission abstraction. Production authority
remains V2 until the V3-10 cutover.
"""

from trader.jobs.daily_review_sidecar import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_CHECKPOINT_SEQUENCE,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarOccurrence,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    require_sidecar_parent_contract,
    sidecar_boundary_for_sequence,
)
from trader.jobs.daily_review_sidecar_continuation import (
    DailyReviewSidecarContinuationProjection,
    SidecarCheckpointProgress,
    SidecarContinuationAction,
    SidecarContinuationReason,
    SidecarOperationalPrerequisite,
    project_daily_review_sidecar_continuation,
)
from trader.jobs.daily_review_sidecar_prepare import (
    DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
    SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX,
    SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA,
    SIDECAR_PREPARE_MANIFEST_ID_PREFIX,
    SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA,
    SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA,
    SIDECAR_PREPARE_ROUTE_ID_PREFIX,
    SIDECAR_PREPARE_ROUTE_ID_SCHEMA,
    SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX,
    SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA,
    AcceptSidecarPrepareManifestCommand,
    DailyReviewSidecarPrepareManifest,
    SidecarPrepareBlindPacketRef,
    SidecarPrepareInputRef,
    SidecarPrepareManifestRecord,
    SidecarPrepareOutputExpectation,
    SidecarPrepareRouteRef,
    SidecarPrepareTask,
    SidecarPrepareWorkItem,
    SidecarPrepareWorkPlanRef,
    build_daily_review_sidecar_prepare_manifest,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_manifest_id,
    derive_sidecar_prepare_route_id,
    derive_sidecar_prepare_work_plan_id,
    sidecar_prepare_manifest_payload,
    sidecar_prepare_manifest_payload_json,
)
from trader.jobs.daily_review_sidecar_prepare_evidence import (
    DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION,
    SIDECAR_PREPARE_JUDGE_A_ROLE,
    SIDECAR_PREPARE_JUDGE_B_ROLE,
    SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_PREFIX,
    SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_SCHEMA,
    SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA,
    SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA,
    SidecarPrepareTaskBindingEvidence,
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskBindingEvidenceRecord,
    SidecarPrepareTaskInputRef,
    build_sidecar_prepare_task_binding_evidence,
    derive_sidecar_prepare_task_binding_evidence_id,
    sidecar_prepare_task_binding_evidence_payload_json,
    sidecar_prepare_task_spec_sha256,
)
from trader.jobs.errors import (
    ErrorClass,
    ErrorClassification,
    ErrorScope,
)
from trader.jobs.job import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.jobs.job_transitions import (
    IllegalEdgeRejection,
    JobTransition,
    JobTransitionKind,
    JobTransitionRejection,
    JobTransitionResult,
    StaleAttemptRejection,
    TransitionInvariantRejection,
    apply_job_transition,
)

__all__ = [
    "DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION",
    "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT",
    "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION",
    "DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION",
    "DAILY_REVIEW_SIDECAR_JOB_TYPE",
    "DailyReviewSidecarContinuationProjection",
    "DailyReviewSidecarOccurrence",
    "DailyReviewSidecarPrepareManifest",
    "DomainJob",
    "ErrorClass",
    "ErrorClassification",
    "ErrorScope",
    "IllegalEdgeRejection",
    "JobIdentity",
    "JobStatus",
    "JobSubjectType",
    "JobTransition",
    "JobTransitionKind",
    "JobTransitionRejection",
    "JobTransitionResult",
    "SIDECAR_CHECKPOINT_SCHEMA_VERSION",
    "SIDECAR_CHECKPOINT_SEQUENCE",
    "SIDECAR_OCCURRENCE_SCHEMA_VERSION",
    "SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX",
    "SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA",
    "SIDECAR_PREPARE_MANIFEST_ID_PREFIX",
    "SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA",
    "SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA",
    "SIDECAR_PREPARE_JUDGE_A_ROLE",
    "SIDECAR_PREPARE_JUDGE_B_ROLE",
    "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_PREFIX",
    "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_SCHEMA",
    "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA",
    "SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA",
    "SIDECAR_PREPARE_ROUTE_ID_PREFIX",
    "SIDECAR_PREPARE_ROUTE_ID_SCHEMA",
    "SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX",
    "SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA",
    "AcceptSidecarPrepareManifestCommand",
    "SidecarCheckpointCommand",
    "SidecarCheckpointKind",
    "SidecarCheckpointProgress",
    "SidecarCheckpointRecord",
    "SidecarContinuationAction",
    "SidecarContinuationReason",
    "SidecarEvidenceRef",
    "SidecarOperationalPrerequisite",
    "SidecarPhase",
    "SidecarPrepareBlindPacketRef",
    "SidecarPrepareInputRef",
    "SidecarPrepareManifestRecord",
    "SidecarPrepareOutputExpectation",
    "SidecarPrepareRouteRef",
    "SidecarPrepareTask",
    "SidecarPrepareTaskBindingEvidence",
    "SidecarPrepareTaskBindingEvidenceBatch",
    "SidecarPrepareTaskBindingEvidenceRecord",
    "SidecarPrepareTaskInputRef",
    "SidecarPrepareWorkItem",
    "SidecarPrepareWorkPlanRef",
    "StaleAttemptRejection",
    "TransitionInvariantRejection",
    "apply_job_transition",
    "derive_sidecar_prepare_blind_packet_id",
    "derive_sidecar_prepare_manifest_id",
    "derive_sidecar_prepare_route_id",
    "derive_sidecar_prepare_work_plan_id",
    "build_daily_review_sidecar_prepare_manifest",
    "build_sidecar_prepare_task_binding_evidence",
    "project_daily_review_sidecar_continuation",
    "require_sidecar_parent_contract",
    "sidecar_boundary_for_sequence",
    "derive_sidecar_prepare_task_binding_evidence_id",
    "sidecar_prepare_manifest_payload",
    "sidecar_prepare_manifest_payload_json",
    "sidecar_prepare_task_binding_evidence_payload_json",
    "sidecar_prepare_task_spec_sha256",
]
