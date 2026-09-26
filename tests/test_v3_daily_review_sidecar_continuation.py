"""Focused V3-04V3a pure daily-review sidecar continuation projection.

Covers the frozen adversarial matrix of
``v3-04v3a-deterministic-sidecar-continuation-projection-plan.md``: the
exact nine-row checkpoint-prefix table 0..8, every ``JobStatus`` across
every key prefix (L-015 duality: running versus scheduled/claimed
ownership, each terminal status with an incomplete chain, the
completed-parent/missing-checkpoint contradiction, full-chain running,
full-chain scheduled/claimed, and full-chain terminal), reclaim
attempt/ownership invariance, the intent-only never-run/respawn/retry
invariant, the #142/#226/#255/#322 incident fixture catalog, the
explicitly unconsumed #260 completeness boundary, strict exact-class
construction with fixed secret-safe rejections and suppressed
exception chains, immutability/hashability, non-mutation and repeat
determinism, the absence of any route/gateway input or representation,
and the AST/import/API authority fences. Everything runs against
in-memory values only; no V2 data, no persistence, no Agent backend,
no network, no subprocess, no production path.
"""

import ast
import dataclasses
import inspect
import traceback
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

import pytest

from trader.agents.gateway import GatewayOutcome, GatewayReason
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarContinuationProjection,
    DailyReviewSidecarOccurrence,
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointKind,
    SidecarCheckpointProgress,
    SidecarCheckpointRecord,
    SidecarContinuationAction,
    SidecarContinuationReason,
    SidecarEvidenceRef,
    SidecarOperationalPrerequisite,
    SidecarPhase,
    project_daily_review_sidecar_continuation,
    sidecar_boundary_for_sequence,
)

NOW = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)
FURTHER = NOW + timedelta(minutes=10)
LEASE_UNTIL = NOW + timedelta(hours=1)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SECRET = "s3cr3t-SENTINEL-zzz"

_TERMINAL_STATUSES = (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.EXPIRED)


def _evidence(*names: str) -> tuple[SidecarEvidenceRef, ...]:
    return tuple(
        SidecarEvidenceRef(ref=f"evidence://{name}", sha256=SHA_B)
        for name in names
    )


def _chain(count: int) -> tuple[SidecarCheckpointRecord, ...]:
    """One valid domain-shaped durable prefix of exactly ``count``."""

    records: list[SidecarCheckpointRecord] = []
    for sequence in range(1, count + 1):
        phase, kind = sidecar_boundary_for_sequence(sequence)
        predecessor = records[-1] if records else None
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=f"checkpoint-{sequence}",
                schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
                occurrence_id="occ-dr-1",
                parent_job_id="job-dr-1",
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=f"k-{sequence}",
                operation_key=f"op-{phase.value}",
                semantic_fingerprint=SHA_C,
                authorized_attempt_count=1,
                occurred_at=LATER + timedelta(minutes=sequence),
                recorded_at=FURTHER,
                predecessor_checkpoint_id=(
                    None if predecessor is None else predecessor.checkpoint_id
                ),
                predecessor_fingerprint=(
                    None
                    if predecessor is None
                    else predecessor.semantic_fingerprint
                ),
                evidence=_evidence(f"step-{sequence}"),
            )
        )
    return tuple(records)


def _job(
    status: JobStatus = JobStatus.RUNNING,
    *,
    attempt_count: int | None = None,
    lease_owner: str = "worker-a",
    claim_token: str = "token-a",
    lease_until: datetime | None = None,
) -> DomainJob:
    """One valid parent snapshot for ``status``.

    Only the lifecycle facts a reclaim/requeue rotates (attempt count,
    lease identity, lease expiry) are overridable; the immutable
    scheduling envelope stays fixed.
    """

    lease_active = status in (JobStatus.CLAIMED, JobStatus.RUNNING)
    if attempt_count is None:
        attempt_count = 0 if status is JobStatus.SCHEDULED else 1
    started_at = (
        None
        if status in (JobStatus.SCHEDULED, JobStatus.CLAIMED)
        else NOW
    )
    lease_until_value = LEASE_UNTIL if lease_until is None else lease_until
    return DomainJob(
        identity=JobIdentity(
            job_id="job-dr-1",
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id="occ-dr-1",
            idempotency_key="idem-job-dr-1",
        ),
        status=status,
        scheduled_at=NOW,
        deadline_at=NOW + timedelta(hours=4),
        attempt_count=attempt_count,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW - timedelta(minutes=5),
        lease_owner=lease_owner if lease_active else None,
        claim_token=claim_token if lease_active else None,
        lease_until=lease_until_value if lease_active else None,
        started_at=started_at,
        completed_at=FURTHER if status in _TERMINAL_STATUSES else None,
        output_ref=(
            "runs/run-1/out.json"
            if status is JobStatus.COMPLETED
            else None
        ),
        output_hash=SHA_B if status is JobStatus.COMPLETED else None,
        error_classification=(
            ErrorClassification(
                error_class=ErrorClass.DETERMINISTIC,
                error_scope=ErrorScope.OCCURRENCE,
            )
            if status in (JobStatus.FAILED, JobStatus.EXPIRED)
            else None
        ),
    )


def _occurrence(
    *,
    status: JobStatus = JobStatus.RUNNING,
    count: int = 0,
    job: DomainJob | None = None,
) -> DailyReviewSidecarOccurrence:
    return DailyReviewSidecarOccurrence(
        occurrence_id="occ-dr-1",
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=_job(status) if job is None else job,
        parent_job_fingerprint=SHA_C,
        registered_at=NOW,
        checkpoints=_chain(count),
    )


# -- the contract tables, restated as literal test data --------------------------

#: Contract section 5: prefix -> (progress, phase, target kind).
PREFIX_ROWS: dict[
    int,
    tuple[
        SidecarCheckpointProgress,
        SidecarPhase | None,
        SidecarCheckpointKind | None,
    ],
] = {
    0: (
        SidecarCheckpointProgress.NO_CHECKPOINTS,
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.INTENT,
    ),
    1: (
        SidecarCheckpointProgress.PREPARE_INTENT_COMMITTED,
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.COMPLETED,
    ),
    2: (
        SidecarCheckpointProgress.PREPARE_COMPLETED,
        SidecarPhase.SPAWN,
        SidecarCheckpointKind.INTENT,
    ),
    3: (
        SidecarCheckpointProgress.SPAWN_INTENT_COMMITTED,
        SidecarPhase.SPAWN,
        SidecarCheckpointKind.COMPLETED,
    ),
    4: (
        SidecarCheckpointProgress.SPAWN_COMPLETED,
        SidecarPhase.COLLECT,
        SidecarCheckpointKind.INTENT,
    ),
    5: (
        SidecarCheckpointProgress.COLLECT_INTENT_COMMITTED,
        SidecarPhase.COLLECT,
        SidecarCheckpointKind.COMPLETED,
    ),
    6: (
        SidecarCheckpointProgress.COLLECT_COMPLETED,
        SidecarPhase.FINALIZE,
        SidecarCheckpointKind.INTENT,
    ),
    7: (
        SidecarCheckpointProgress.FINALIZE_INTENT_COMMITTED,
        SidecarPhase.FINALIZE,
        SidecarCheckpointKind.COMPLETED,
    ),
    8: (SidecarCheckpointProgress.CHECKPOINT_CHAIN_COMPLETE, None, None),
}

#: Contract section 6: (status class, continuation class) ->
# (action, prerequisite, reason).
STATUS_RULINGS: dict[
    tuple[str, str],
    tuple[
        SidecarContinuationAction,
        SidecarOperationalPrerequisite,
        SidecarContinuationReason,
    ],
] = {
    ("running", "next_intent"): (
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
        SidecarOperationalPrerequisite.NONE,
        SidecarContinuationReason.NEXT_INTENT_READY,
    ),
    ("running", "intent_effect"): (
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
        SidecarOperationalPrerequisite.NONE,
        SidecarContinuationReason.INTENT_EFFECT_PROOF_REQUIRED,
    ),
    ("running", "chain_complete"): (
        SidecarContinuationAction(
            "checkpoint_chain_complete_pending_parent_finalization"
        ),
        SidecarOperationalPrerequisite.PARENT_FINALIZATION_REQUIRED,
        SidecarContinuationReason.CHAIN_COMPLETE_PARENT_RUNNING,
    ),
    ("ownership_pending", "next_intent"): (
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
        SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED,
        SidecarContinuationReason.NEXT_INTENT_REQUIRES_RUNNING_OWNERSHIP,
    ),
    ("ownership_pending", "intent_effect"): (
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
        SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED,
        SidecarContinuationReason(
            "intent_effect_proof_requires_running_ownership"
        ),
    ),
    ("ownership_pending", "chain_complete"): (
        SidecarContinuationAction(
            "checkpoint_chain_complete_pending_parent_finalization"
        ),
        SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED,
        SidecarContinuationReason.CHAIN_COMPLETE_REQUIRES_RUNNING_OWNERSHIP,
    ),
    ("terminal", "next_intent"): (
        SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED,
        SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED,
        SidecarContinuationReason.TERMINAL_PARENT_BEFORE_NEXT_INTENT,
    ),
    ("terminal", "intent_effect"): (
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
        SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED,
        SidecarContinuationReason(
            "intent_effect_proof_blocked_by_terminal_parent"
        ),
    ),
    ("terminal", "chain_complete"): (
        SidecarContinuationAction.FULLY_TERMINAL_NO_FURTHER_CONTINUATION,
        SidecarOperationalPrerequisite.NONE,
        SidecarContinuationReason.CHAIN_COMPLETE_PARENT_TERMINAL,
    ),
}

_STATUS_CLASSES = {
    JobStatus.RUNNING: "running",
    JobStatus.SCHEDULED: "ownership_pending",
    JobStatus.CLAIMED: "ownership_pending",
    JobStatus.COMPLETED: "terminal",
    JobStatus.FAILED: "terminal",
    JobStatus.EXPIRED: "terminal",
}


def _expected(
    status: JobStatus, count: int
) -> tuple[
    SidecarCheckpointProgress,
    SidecarPhase | None,
    SidecarCheckpointKind | None,
    SidecarContinuationAction,
    SidecarOperationalPrerequisite,
    SidecarContinuationReason,
]:
    """The literal-table oracle: prefix row crossed with status ruling."""

    progress, phase, target = PREFIX_ROWS[count]
    if count == 8:
        continuation_class = "chain_complete"
    elif count % 2 == 1:
        continuation_class = "intent_effect"
    else:
        continuation_class = "next_intent"
    action, prerequisite, reason = STATUS_RULINGS[
        (_STATUS_CLASSES[status], continuation_class)
    ]
    return progress, phase, target, action, prerequisite, reason


def _expected_kwargs(
    status: JobStatus, count: int
) -> dict[str, object]:
    (
        progress,
        phase,
        target,
        action,
        prerequisite,
        reason,
    ) = _expected(status, count)
    return {
        "parent_status": status,
        "checkpoint_count": count,
        "progress": progress,
        "action": action,
        "phase": phase,
        "target_checkpoint_kind": target,
        "operational_prerequisite": prerequisite,
        "reason": reason,
    }


# -- frozen vocabularies --------------------------------------------------------


def test_wire_values_and_vocabularies_are_frozen() -> None:
    assert [member.value for member in SidecarCheckpointProgress] == [
        "no_checkpoints",
        "prepare_intent_committed",
        "prepare_completed",
        "spawn_intent_committed",
        "spawn_completed",
        "collect_intent_committed",
        "collect_completed",
        "finalize_intent_committed",
        "checkpoint_chain_complete",
    ]
    assert [member.value for member in SidecarContinuationAction] == [
        "append_exact_next_phase_intent",
        "reconcile_or_prove_current_phase_effect",
        "checkpoint_chain_complete_pending_parent_finalization",
        "terminal_incomplete_fail_closed",
        "fully_terminal_no_further_continuation",
    ]
    assert [member.value for member in SidecarOperationalPrerequisite] == [
        "none",
        "running_ownership_required",
        "parent_finalization_required",
        "terminal_parent_fail_closed",
    ]
    assert [member.value for member in SidecarContinuationReason] == [
        "next_intent_ready",
        "next_intent_requires_running_ownership",
        "intent_effect_proof_required",
        "intent_effect_proof_requires_running_ownership",
        "intent_effect_proof_blocked_by_terminal_parent",
        "terminal_parent_before_next_intent",
        "chain_complete_parent_running",
        "chain_complete_requires_running_ownership",
        "chain_complete_parent_terminal",
    ]


def test_output_vocabulary_claims_no_semantic_or_runtime_success() -> None:
    values = [
        member.value
        for enum_class in (
            SidecarCheckpointProgress,
            SidecarContinuationAction,
            SidecarOperationalPrerequisite,
            SidecarContinuationReason,
        )
        for member in enum_class
    ]
    for forbidden in (
        "green",
        "success",
        "accepted",
        "delivered",
        "healthy",
        "degraded",
        "passed",
    ):
        assert all(forbidden not in value for value in values), forbidden


# -- the complete 0..8 prefix matrix --------------------------------------------


def test_prefix_rows_zero_through_eight_are_exact() -> None:
    # The nine rows for one action-eligible (RUNNING) parent, asserted
    # field-by-field against the literal contract table.
    zero = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=0)
    )
    assert (
        zero.progress,
        zero.phase,
        zero.target_checkpoint_kind,
        zero.action,
        zero.operational_prerequisite,
        zero.reason,
    ) == (
        SidecarCheckpointProgress.NO_CHECKPOINTS,
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.INTENT,
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
        SidecarOperationalPrerequisite.NONE,
        SidecarContinuationReason.NEXT_INTENT_READY,
    )
    one = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=1)
    )
    assert (
        one.progress,
        one.phase,
        one.target_checkpoint_kind,
        one.action,
        one.reason,
    ) == (
        SidecarCheckpointProgress.PREPARE_INTENT_COMMITTED,
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.COMPLETED,
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
        SidecarContinuationReason.INTENT_EFFECT_PROOF_REQUIRED,
    )
    two = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=2)
    )
    assert (
        two.progress,
        two.phase,
        two.target_checkpoint_kind,
        two.action,
    ) == (
        SidecarCheckpointProgress.PREPARE_COMPLETED,
        SidecarPhase.SPAWN,
        SidecarCheckpointKind.INTENT,
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
    )
    three = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=3)
    )
    assert (
        three.progress,
        three.phase,
        three.target_checkpoint_kind,
        three.action,
    ) == (
        SidecarCheckpointProgress.SPAWN_INTENT_COMMITTED,
        SidecarPhase.SPAWN,
        SidecarCheckpointKind.COMPLETED,
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
    )
    four = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=4)
    )
    assert (
        four.progress,
        four.phase,
        four.target_checkpoint_kind,
        four.action,
    ) == (
        SidecarCheckpointProgress.SPAWN_COMPLETED,
        SidecarPhase.COLLECT,
        SidecarCheckpointKind.INTENT,
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
    )
    five = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=5)
    )
    assert (
        five.progress,
        five.phase,
        five.target_checkpoint_kind,
        five.action,
    ) == (
        SidecarCheckpointProgress.COLLECT_INTENT_COMMITTED,
        SidecarPhase.COLLECT,
        SidecarCheckpointKind.COMPLETED,
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
    )
    six = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=6)
    )
    assert (
        six.progress,
        six.phase,
        six.target_checkpoint_kind,
        six.action,
    ) == (
        SidecarCheckpointProgress.COLLECT_COMPLETED,
        SidecarPhase.FINALIZE,
        SidecarCheckpointKind.INTENT,
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
    )
    seven = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=7)
    )
    assert (
        seven.progress,
        seven.phase,
        seven.target_checkpoint_kind,
        seven.action,
    ) == (
        SidecarCheckpointProgress.FINALIZE_INTENT_COMMITTED,
        SidecarPhase.FINALIZE,
        SidecarCheckpointKind.COMPLETED,
        SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
    )
    eight = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=8)
    )
    assert (
        eight.progress,
        eight.phase,
        eight.target_checkpoint_kind,
        eight.action,
        eight.operational_prerequisite,
        eight.reason,
    ) == (
        SidecarCheckpointProgress.CHECKPOINT_CHAIN_COMPLETE,
        None,
        None,
        SidecarContinuationAction(
            "checkpoint_chain_complete_pending_parent_finalization"
        ),
        SidecarOperationalPrerequisite.PARENT_FINALIZATION_REQUIRED,
        SidecarContinuationReason.CHAIN_COMPLETE_PARENT_RUNNING,
    )
    # Every prefix row is unique before parent status is applied.
    prefix_columns = {
        (
            project_daily_review_sidecar_continuation(
                _occurrence(status=JobStatus.RUNNING, count=count)
            ).progress,
            project_daily_review_sidecar_continuation(
                _occurrence(status=JobStatus.RUNNING, count=count)
            ).phase,
            project_daily_review_sidecar_continuation(
                _occurrence(status=JobStatus.RUNNING, count=count)
            ).target_checkpoint_kind,
        )
        for count in range(9)
    }
    assert len(prefix_columns) == 9


# -- every JobStatus across every prefix (L-015 duality) -------------------------


def test_every_status_across_every_prefix_matches_the_frozen_matrix() -> None:
    for status in JobStatus:
        for count in range(9):
            projection = project_daily_review_sidecar_continuation(
                _occurrence(status=status, count=count)
            )
            (
                progress,
                phase,
                target,
                action,
                prerequisite,
                reason,
            ) = _expected(status, count)
            assert projection.parent_status is status
            assert projection.checkpoint_count == count
            assert projection.progress is progress
            assert projection.action is action
            assert projection.phase is phase
            assert projection.target_checkpoint_kind is target
            assert projection.operational_prerequisite is prerequisite
            assert projection.reason is reason
            # The projector output equals the direct construction of
            # the same matrix cell.
            assert projection == DailyReviewSidecarContinuationProjection(
                **_expected_kwargs(status, count)
            )


def test_parent_status_and_checkpoint_progress_stay_separate() -> None:
    # L-015: for one fixed prefix, every status keeps the identical
    # progress/phase/target columns while exposing its own exact
    # status, action, prerequisite, and reason.
    for count in (0, 3, 8):
        fixed_rows = {
            (
                projection.progress,
                projection.phase,
                projection.target_checkpoint_kind,
                projection.checkpoint_count,
            )
            for projection in (
                project_daily_review_sidecar_continuation(
                    _occurrence(status=status, count=count)
                )
                for status in JobStatus
            )
        }
        assert len(fixed_rows) == 1, count

    # Nonterminal duality: running is eligible; scheduled/claimed
    # report the ownership prerequisite without changing the action.
    for count in range(8):
        running = project_daily_review_sidecar_continuation(
            _occurrence(status=JobStatus.RUNNING, count=count)
        )
        assert running.operational_prerequisite is (
            SidecarOperationalPrerequisite.NONE
        )
        for pending in (JobStatus.SCHEDULED, JobStatus.CLAIMED):
            pending_projection = project_daily_review_sidecar_continuation(
                _occurrence(status=pending, count=count)
            )
            assert pending_projection.action is running.action
            assert pending_projection.operational_prerequisite is (
                SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED
            )

    # Every terminal status with an incomplete chain is visibly
    # terminal and fail-closed; the completed-parent contradiction is
    # as fail-closed as failed/expired and never auto-repaired.
    for status in _TERMINAL_STATUSES:
        for count in range(8):
            projection = project_daily_review_sidecar_continuation(
                _occurrence(status=status, count=count)
            )
            assert projection.parent_status is status
            assert projection.checkpoint_count == count
            assert projection.operational_prerequisite is (
                SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED
            )
            if count % 2 == 1:
                assert projection.action is (
                    SidecarContinuationAction(
                        "reconcile_or_prove_current_phase_effect"
                    )
                )
                assert projection.reason is SidecarContinuationReason(
                    "intent_effect_proof_blocked_by_terminal_parent"
                )
            else:
                assert projection.action is (
                    SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED
                )
                assert projection.reason is (
                    SidecarContinuationReason.TERMINAL_PARENT_BEFORE_NEXT_INTENT
                )

    # Full-chain combinations: running, scheduled/claimed, terminal.
    full_chain_running = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=8)
    )
    assert full_chain_running.action is SidecarContinuationAction(
        "checkpoint_chain_complete_pending_parent_finalization"
    )
    assert full_chain_running.operational_prerequisite is (
        SidecarOperationalPrerequisite.PARENT_FINALIZATION_REQUIRED
    )
    assert full_chain_running.reason is (
        SidecarContinuationReason.CHAIN_COMPLETE_PARENT_RUNNING
    )
    for pending in (JobStatus.SCHEDULED, JobStatus.CLAIMED):
        pending_projection = project_daily_review_sidecar_continuation(
            _occurrence(status=pending, count=8)
        )
        assert pending_projection.action is full_chain_running.action
        assert pending_projection.operational_prerequisite is (
            SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED
        )
        assert pending_projection.reason is (
            SidecarContinuationReason.CHAIN_COMPLETE_REQUIRES_RUNNING_OWNERSHIP
        )
    for status in _TERMINAL_STATUSES:
        terminal_projection = project_daily_review_sidecar_continuation(
            _occurrence(status=status, count=8)
        )
        assert terminal_projection.action is (
            SidecarContinuationAction.FULLY_TERMINAL_NO_FURTHER_CONTINUATION
        )
        assert terminal_projection.operational_prerequisite is (
            SidecarOperationalPrerequisite.NONE
        )
        assert terminal_projection.reason is (
            SidecarContinuationReason.CHAIN_COMPLETE_PARENT_TERMINAL
        )


# -- reclaim invariance ----------------------------------------------------------


def test_reclaim_attempt_and_ownership_rotation_change_nothing() -> None:
    for status in (JobStatus.RUNNING, JobStatus.CLAIMED):
        first = project_daily_review_sidecar_continuation(
            _occurrence(status=status, count=5)
        )
        rotated = project_daily_review_sidecar_continuation(
            _occurrence(
                status=status,
                count=5,
                job=_job(
                    status,
                    attempt_count=3,
                    lease_owner="replacement-owner",
                    claim_token="rotated-capability",
                    lease_until=NOW + timedelta(minutes=30),
                ),
            )
        )
        assert rotated == first
        assert rotated is not first
    # A requeued scheduled parent with consumed attempts projects the
    # same value as a fresh one.
    assert project_daily_review_sidecar_continuation(
        _occurrence(
            status=JobStatus.SCHEDULED,
            count=2,
            job=_job(JobStatus.SCHEDULED, attempt_count=2),
        )
    ) == project_daily_review_sidecar_continuation(
        _occurrence(
            status=JobStatus.SCHEDULED,
            count=2,
            job=_job(JobStatus.SCHEDULED, attempt_count=0),
        )
    )
    # Attempt, owner, token, and lease facts are absent from the
    # output rendering.
    rendered = repr(
        project_daily_review_sidecar_continuation(
            _occurrence(
                status=JobStatus.RUNNING,
                count=5,
                job=_job(
                    JobStatus.RUNNING,
                    claim_token=SECRET,
                    lease_owner="lease-owner-b",
                ),
            )
        )
    )
    for absent in ("attempt", "token", "lease", SECRET, "worker-a"):
        assert absent not in rendered


# -- intent-only prefixes never run, respawn, or retry ---------------------------


def test_intent_only_prefixes_never_project_execution_or_respawn() -> None:
    for status in JobStatus:
        for count in (1, 3, 5, 7):
            projection = project_daily_review_sidecar_continuation(
                _occurrence(status=status, count=count)
            )
            assert projection.action is SidecarContinuationAction(
                "reconcile_or_prove_current_phase_effect"
            ), (status, count)
            assert projection.target_checkpoint_kind is (
                SidecarCheckpointKind.COMPLETED
            )
            assert projection.phase is PREFIX_ROWS[count][1]

    # The closed action vocabulary structurally contains no execute,
    # run, spawn, respawn, retry, recollect, refinalize, or restart.
    for member in SidecarContinuationAction:
        for token in (
            "execute",
            "respawn",
            "retry",
            "recollect",
            "refinalize",
            "restart",
            "rerun",
            "spawn_",
        ):
            assert token not in member.value, (member, token)


def test_projector_signature_admits_only_the_occurrence() -> None:
    signature = inspect.signature(project_daily_review_sidecar_continuation)
    assert list(signature.parameters) == ["occurrence"]
    for parameter in signature.parameters.values():
        assert parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
        assert parameter.default is inspect.Parameter.empty


# -- incident fixture catalog (#142, #226, #255, #322) ---------------------------

INCIDENT_CATALOG = {
    # #226 / #255 zero spawn: prepare completed and spawn intent are
    # durable, no spawn completion exists, and the next safe
    # continuation remains spawn-effect reconciliation/proof.
    "zero-spawn": {
        "issues": ("226", "255"),
        "prefix": 3,
        "parent": JobStatus.RUNNING,
    },
    # #142 spawn then executor exit: the collect intent is the next
    # boundary; no session wakeup is assumed.
    "spawn-then-exit": {
        "issues": ("142",),
        "prefix": 4,
        "parent": JobStatus.RUNNING,
    },
    # #142/#226 collect intent durable, finalize missing.
    "collect-intent-missing-finalize": {
        "issues": ("142", "226"),
        "prefix": 5,
        "parent": JobStatus.RUNNING,
    },
    # #142/#226 collect completed, finalize missing.
    "collect-completed-missing-finalize": {
        "issues": ("142", "226"),
        "prefix": 6,
        "parent": JobStatus.RUNNING,
    },
    # #322 timeout: the parent deadline transition expired the job
    # while an incomplete intent prefix survives.
    "timeout": {
        "issues": ("322",),
        "prefix": 5,
        "parent": JobStatus.EXPIRED,
    },
    # #226/#322 ad-hoc shell failure: prepare intent only, with the
    # parent operationally failed.
    "adhoc-shell": {
        "issues": ("226", "322"),
        "prefix": 1,
        "parent": JobStatus.FAILED,
    },
}


def test_incident_catalog_is_test_owned_and_carries_no_production_artifacts():
    assert set(INCIDENT_CATALOG) == {
        "zero-spawn",
        "spawn-then-exit",
        "collect-intent-missing-finalize",
        "collect-completed-missing-finalize",
        "timeout",
        "adhoc-shell",
    }
    for entry in INCIDENT_CATALOG.values():
        assert entry["issues"]
        assert 1 <= entry["prefix"] <= 8
        assert entry["parent"] in JobStatus
    # The catalog itself contains no prompt, transcript, credential,
    # or production path material — only issue numbers, prefixes, and
    # statuses.
    catalog_text = repr(INCIDENT_CATALOG)
    for forbidden in (
        "openclaw",
        "trader.db",
        "api_key",
        "passphrase",
        "prompt",
        "transcript",
    ):
        assert forbidden not in catalog_text


def _incident_projection(name: str) -> DailyReviewSidecarContinuationProjection:
    entry = INCIDENT_CATALOG[name]
    return project_daily_review_sidecar_continuation(
        _occurrence(status=entry["parent"], count=entry["prefix"])
    )


def test_incident_zero_spawn_projects_spawn_proof_never_success() -> None:
    projection = _incident_projection("zero-spawn")
    assert projection.checkpoint_count == 3
    assert projection.progress is (
        SidecarCheckpointProgress.SPAWN_INTENT_COMMITTED
    )
    assert projection.action is SidecarContinuationAction(
        "reconcile_or_prove_current_phase_effect"
    )
    assert projection.phase is SidecarPhase.SPAWN
    assert projection.target_checkpoint_kind is SidecarCheckpointKind.COMPLETED
    assert projection.reason is (
        SidecarContinuationReason.INTENT_EFFECT_PROOF_REQUIRED
    )
    # Never a complete occurrence and never a respawn: the durable
    # fact that no spawn completion exists stays visible.
    assert projection.progress is not SidecarCheckpointProgress.SPAWN_COMPLETED
    assert projection.progress is not (
        SidecarCheckpointProgress.CHECKPOINT_CHAIN_COMPLETE
    )


def test_incident_spawn_then_exit_restarts_at_collect_intent() -> None:
    projection = _incident_projection("spawn-then-exit")
    assert projection.progress is SidecarCheckpointProgress.SPAWN_COMPLETED
    assert projection.action is (
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT
    )
    assert projection.phase is SidecarPhase.COLLECT
    assert projection.target_checkpoint_kind is SidecarCheckpointKind.INTENT
    assert projection.reason is SidecarContinuationReason.NEXT_INTENT_READY
    # No session wakeup assumption: a different owner holding the
    # same durable prefix projects the identical value.
    assert projection == project_daily_review_sidecar_continuation(
        _occurrence(
            status=JobStatus.RUNNING,
            count=4,
            job=_job(
                JobStatus.RUNNING,
                attempt_count=2,
                lease_owner="replacement-owner",
                claim_token="rotated-capability",
            ),
        )
    )


def test_incident_missing_collect_or_finalize_stays_visible() -> None:
    intent_only = _incident_projection("collect-intent-missing-finalize")
    assert intent_only.progress is (
        SidecarCheckpointProgress.COLLECT_INTENT_COMMITTED
    )
    assert intent_only.action is SidecarContinuationAction(
        "reconcile_or_prove_current_phase_effect"
    )
    assert intent_only.phase is SidecarPhase.COLLECT
    completed = _incident_projection("collect-completed-missing-finalize")
    assert completed.progress is SidecarCheckpointProgress.COLLECT_COMPLETED
    assert completed.action is (
        SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT
    )
    assert completed.phase is SidecarPhase.FINALIZE
    assert completed.target_checkpoint_kind is SidecarCheckpointKind.INTENT
    # The missing finalize boundary stays visible: neither projection
    # claims the chain complete.
    assert intent_only.progress is not (
        SidecarCheckpointProgress.CHECKPOINT_CHAIN_COMPLETE
    )
    assert completed.progress is not (
        SidecarCheckpointProgress.CHECKPOINT_CHAIN_COMPLETE
    )


def test_incident_timeout_cannot_manufacture_checkpoint_progress() -> None:
    projection = _incident_projection("timeout")
    # The operational expiry changed only the status columns; the
    # durable prefix facts survive unchanged.
    assert projection.parent_status is JobStatus.EXPIRED
    assert projection.checkpoint_count == 5
    assert (
        projection.progress,
        projection.phase,
        projection.target_checkpoint_kind,
    ) == (
        project_daily_review_sidecar_continuation(
            _occurrence(status=JobStatus.RUNNING, count=5)
        ).progress,
        SidecarPhase.COLLECT,
        SidecarCheckpointKind.COMPLETED,
    )
    assert projection.action is SidecarContinuationAction(
        "reconcile_or_prove_current_phase_effect"
    )
    assert projection.operational_prerequisite is (
        SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED
    )
    assert projection.reason is SidecarContinuationReason(
        "intent_effect_proof_blocked_by_terminal_parent"
    )


def test_incident_adhoc_shell_failure_creates_no_semantic_success() -> None:
    projection = _incident_projection("adhoc-shell")
    assert projection.parent_status is JobStatus.FAILED
    assert projection.checkpoint_count == 1
    assert projection.progress is (
        SidecarCheckpointProgress.PREPARE_INTENT_COMMITTED
    )
    assert projection.action is SidecarContinuationAction(
        "reconcile_or_prove_current_phase_effect"
    )
    assert projection.operational_prerequisite is (
        SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED
    )
    # The requeued variant keeps the same reconciliation/proof action
    # and only reports the ownership prerequisite.
    requeued = project_daily_review_sidecar_continuation(
        _occurrence(
            status=JobStatus.SCHEDULED,
            count=1,
            job=_job(JobStatus.SCHEDULED, attempt_count=1),
        )
    )
    assert requeued.action is projection.action
    assert requeued.operational_prerequisite is (
        SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED
    )
    assert requeued.reason is SidecarContinuationReason(
        "intent_effect_proof_requires_running_ownership"
    )


# -- #260 and #229 stay explicitly unconsumed ------------------------------------


def test_issue260_completeness_authority_remains_unconsumed() -> None:
    # #260 remains a later out-of-band completeness reconciler: this
    # projector never compares expected judge spawns to transcripts,
    # inspects artifacts, or reports coverage facts.
    for absent in (
        "expected_spawn",
        "transcript",
        "reconciler",
        "spawn_count",
    ):
        assert absent not in MODULE_SOURCE, absent
    # No projection field carries completeness semantics: the frozen
    # field set is exactly the contract's eight facts.
    assert [field.name for field in dataclasses.fields(
        DailyReviewSidecarContinuationProjection
    )] == [
        "parent_status",
        "checkpoint_count",
        "progress",
        "action",
        "phase",
        "target_checkpoint_kind",
        "operational_prerequisite",
        "reason",
    ]
    # A complete chain claims only durable prefix completeness.
    complete = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=8)
    )
    assert complete.progress.value == "checkpoint_chain_complete"


def test_issue229_fairness_and_capacity_authority_remains_unconsumed() -> None:
    import trader.jobs.daily_review_sidecar_continuation as module

    for name in vars(module):
        lowered = name.lower()
        for token in (
            "retry",
            "fair",
            "capacit",
            "queue",
            "backoff",
            "admission",
            "rotation",
            "starvation",
        ):
            assert token not in lowered, (name, token)


# -- route/gateway outcomes are not an input or output ---------------------------


def test_route_outcomes_cannot_be_passed_or_represented() -> None:
    outcome = GatewayOutcome(reason=GatewayReason.BACKEND_ERROR)
    with pytest.raises(ValueError) as excinfo:
        project_daily_review_sidecar_continuation(outcome)  # type: ignore[arg-type]
    assert str(excinfo.value) == (
        "occurrence must be a DailyReviewSidecarOccurrence"
    )
    # The same holds for the routed-task class and any route proof
    # object: only the exact occurrence class is accepted.
    import trader.agents.routing as routing_module

    with pytest.raises(ValueError, match="occurrence must be"):
        project_daily_review_sidecar_continuation(
            routing_module.RoutedAgentTask  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="occurrence must be"):
        project_daily_review_sidecar_continuation(
            {"parent_job": _job(), "checkpoints": _chain(3)}
        )
    # The projection carries no route, gateway, backend, invocation,
    # or receipt field at all.
    projection = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=3)
    )
    rendered = repr(projection)
    for absent in (
        "route",
        "gateway",
        "backend",
        "invocation",
        "receipt",
        "profile",
    ):
        assert absent not in rendered.lower(), absent


def test_invocation_acceptance_cannot_advance_a_checkpoint() -> None:
    occurrence = _occurrence(status=JobStatus.RUNNING, count=3)
    checkpoint_ids = [record.checkpoint_id for record in occurrence.checkpoints]
    for _ in range(3):
        projection = project_daily_review_sidecar_continuation(occurrence)
        assert projection.checkpoint_count == 3
    assert [record.checkpoint_id for record in occurrence.checkpoints] == (
        checkpoint_ids
    )
    # The output is a pure value: it names the next boundary only and
    # binds no command, key, predecessor, or evidence material.
    projection = project_daily_review_sidecar_continuation(occurrence)
    for absent in (
        "command",
        "idempotency",
        "predecessor",
        "evidence",
        "operation_key",
    ):
        assert absent not in repr(projection).lower()


# -- strict, non-coercing construction -------------------------------------------


def test_projector_rejects_non_occurrence_inputs() -> None:
    for bad in (
        None,
        "occ-dr-1",
        "job-dr-1",
        5,
        ("occ-dr-1", ()),
        {"occurrence_id": "occ-dr-1"},
        _job(),
        _chain(3),
        GatewayOutcome(reason=GatewayReason.BACKEND_ERROR),
    ):
        with pytest.raises(ValueError) as excinfo:
            project_daily_review_sidecar_continuation(bad)  # type: ignore[arg-type]
        assert str(excinfo.value) == (
            "occurrence must be a DailyReviewSidecarOccurrence"
        )

    class _OccurrenceSub(DailyReviewSidecarOccurrence):
        pass

    base = _occurrence(status=JobStatus.RUNNING, count=2)
    subclassed = _OccurrenceSub(
        **{f.name: getattr(base, f.name) for f in dataclasses.fields(base)}
    )
    assert isinstance(subclassed, DailyReviewSidecarOccurrence)
    with pytest.raises(ValueError, match="occurrence must be"):
        project_daily_review_sidecar_continuation(subclassed)


def test_every_valid_matrix_row_constructs_exactly() -> None:
    for status in JobStatus:
        for count in range(9):
            projection = DailyReviewSidecarContinuationProjection(
                **_expected_kwargs(status, count)
            )
            assert projection == project_daily_review_sidecar_continuation(
                _occurrence(status=status, count=count)
            )


def test_direct_construction_cannot_forge_a_mismatched_row() -> None:
    def rejected(**overrides):
        payload = _expected_kwargs(JobStatus.RUNNING, 5)
        payload.update(overrides)
        with pytest.raises(
            ValueError, match="must equal the deterministic continuation"
        ):
            DailyReviewSidecarContinuationProjection(**payload)

    rejected(parent_status=JobStatus.SCHEDULED)
    rejected(parent_status=JobStatus.COMPLETED)
    rejected(checkpoint_count=4)
    rejected(checkpoint_count=6)
    rejected(progress=SidecarCheckpointProgress.SPAWN_COMPLETED)
    rejected(progress=SidecarCheckpointProgress.NO_CHECKPOINTS)
    rejected(action=SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT)
    rejected(action=SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED)
    rejected(phase=SidecarPhase.FINALIZE)
    rejected(phase=SidecarPhase.PREPARE)
    rejected(target_checkpoint_kind=SidecarCheckpointKind.INTENT)
    rejected(
        operational_prerequisite=(
            SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED
        )
    )
    rejected(
        operational_prerequisite=(
            SidecarOperationalPrerequisite.PARENT_FINALIZATION_REQUIRED
        )
    )
    rejected(reason=SidecarContinuationReason.NEXT_INTENT_READY)
    rejected(reason=SidecarContinuationReason.CHAIN_COMPLETE_PARENT_TERMINAL)


class _IntSub(int):
    pass


class _ForgedProgress(StrEnum):
    FORGED = "forged"


def test_projection_rejects_inexact_and_coerced_values() -> None:
    def rejected(match: str, **overrides):
        payload = _expected_kwargs(JobStatus.RUNNING, 5)
        payload.update(overrides)
        with pytest.raises(ValueError, match=match):
            DailyReviewSidecarContinuationProjection(**payload)

    rejected(
        "checkpoint_count must be an integer in the exact",
        checkpoint_count=True,
    )
    rejected(
        "checkpoint_count must be an integer in the exact",
        checkpoint_count=_IntSub(5),
    )
    rejected(
        "checkpoint_count must be an integer in the exact",
        checkpoint_count=-1,
    )
    rejected(
        "checkpoint_count must be an integer in the exact",
        checkpoint_count=9,
    )
    rejected("parent_status must be a JobStatus member", parent_status="running")
    rejected(
        "parent_status must be a JobStatus member",
        parent_status=SidecarPhase.PREPARE,
    )
    rejected(
        "progress must be a SidecarCheckpointProgress member",
        progress="spawn_intent_committed",
    )
    rejected(
        "progress must be a SidecarCheckpointProgress member",
        progress=_ForgedProgress.FORGED,
    )
    rejected(
        "progress must be a SidecarCheckpointProgress member",
        progress=SidecarPhase.SPAWN,
    )
    rejected(
        "action must be a SidecarContinuationAction member",
        action="reconcile_or_prove_current_phase_effect",
    )
    rejected(
        "action must be a SidecarContinuationAction member",
        action=None,
    )
    rejected(
        "phase must be a SidecarPhase member or None",
        phase="collect",
    )
    rejected(
        "phase must be a SidecarPhase member or None",
        phase=JobStatus.RUNNING,
    )
    rejected(
        "target_checkpoint_kind must be a SidecarCheckpointKind member",
        target_checkpoint_kind="completed",
    )
    rejected(
        "target_checkpoint_kind must be a SidecarCheckpointKind member",
        target_checkpoint_kind=SidecarPhase.COLLECT,
    )
    rejected(
        "operational_prerequisite must be a",
        operational_prerequisite="none",
    )
    rejected(
        "operational_prerequisite must be a",
        operational_prerequisite=None,
    )
    rejected(
        "reason must be a SidecarContinuationReason member",
        reason="intent_effect_proof_required",
    )
    rejected(
        "reason must be a SidecarContinuationReason member",
        reason=SidecarCheckpointProgress.NO_CHECKPOINTS,
    )
    # A bool never passes as a count even where the int value would
    # name a real cell.
    rejected(
        "checkpoint_count must be an integer in the exact",
        **dict(_expected_kwargs(JobStatus.RUNNING, 1), checkpoint_count=True),
    )


def test_projection_is_frozen_slotted_and_hashable() -> None:
    projection = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.CLAIMED, count=7)
    )
    with pytest.raises(
        (dataclasses.FrozenInstanceError, AttributeError, TypeError)
    ):
        projection.action = (
            SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED
        )
    with pytest.raises((AttributeError, TypeError)):
        projection.forged = "value"  # type: ignore[attr-defined]
    assert not hasattr(projection, "__dict__")
    again = project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.CLAIMED, count=7)
    )
    assert hash(projection) == hash(again)
    assert len({projection, again}) == 1
    assert projection == again


def test_projection_class_surface_is_exactly_the_eight_fields() -> None:
    field_names = [
        field.name
        for field in dataclasses.fields(DailyReviewSidecarContinuationProjection)
    ]
    assert field_names == [
        "parent_status",
        "checkpoint_count",
        "progress",
        "action",
        "phase",
        "target_checkpoint_kind",
        "operational_prerequisite",
        "reason",
    ]
    public = {
        name
        for name in vars(DailyReviewSidecarContinuationProjection)
        if not name.startswith("_")
    }
    assert public == set(field_names)
    for name in public:
        assert not callable(
            getattr(DailyReviewSidecarContinuationProjection, name)
        ), name


# -- fixed secret-safe messages and suppressed chains ----------------------------


def test_rejections_are_fixed_text_that_never_echo_values() -> None:
    with pytest.raises(ValueError) as excinfo:
        DailyReviewSidecarContinuationProjection(
            **dict(_expected_kwargs(JobStatus.RUNNING, 5), parent_status=SECRET)
        )
    assert str(excinfo.value) == "parent_status must be a JobStatus member"
    assert SECRET not in str(excinfo.value)

    with pytest.raises(ValueError) as excinfo:
        DailyReviewSidecarContinuationProjection(
            **dict(
                _expected_kwargs(JobStatus.RUNNING, 5),
                checkpoint_count=SECRET,  # type: ignore[dict-item]
            )
        )
    assert str(excinfo.value) == (
        "checkpoint_count must be an integer in the exact checkpoint "
        "prefix range 0..8"
    )
    assert SECRET not in str(excinfo.value)

    with pytest.raises(ValueError) as excinfo:
        DailyReviewSidecarContinuationProjection(
            **dict(
                _expected_kwargs(JobStatus.RUNNING, 5),
                reason=SidecarCheckpointProgress.NO_CHECKPOINTS,
            )
        )
    assert str(excinfo.value) == (
        "reason must be a SidecarContinuationReason member"
    )


def test_rejections_suppress_value_bearing_exception_chains() -> None:
    try:
        raise RuntimeError(SECRET)
    except RuntimeError:
        with pytest.raises(ValueError) as excinfo:
            project_daily_review_sidecar_continuation(SECRET)  # type: ignore[arg-type]
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
    formatted = "".join(
        traceback.format_exception(
            type(excinfo.value), excinfo.value, excinfo.value.__traceback__
        )
    )
    assert SECRET not in formatted


def test_projection_repr_carries_no_secret() -> None:
    projection = project_daily_review_sidecar_continuation(
        _occurrence(
            status=JobStatus.RUNNING,
            count=5,
            job=_job(JobStatus.RUNNING, claim_token=SECRET),
        )
    )
    assert SECRET not in repr(projection)
    assert "s3cr3t" not in repr(projection)


# -- determinism, non-mutation, and no datetime consultation ----------------------


def test_repeat_projection_is_deterministic_and_never_mutates() -> None:
    occurrence = _occurrence(status=JobStatus.RUNNING, count=6)
    parent = occurrence.parent_job
    checkpoints = occurrence.checkpoints
    first = project_daily_review_sidecar_continuation(occurrence)
    second = project_daily_review_sidecar_continuation(occurrence)
    third = project_daily_review_sidecar_continuation(occurrence)
    assert first == second == third
    assert len({first, second, third}) == 1
    # The occurrence and every nested value are untouched, by
    # equality and by identity.
    assert occurrence.parent_job is parent
    assert occurrence.checkpoints is checkpoints
    assert occurrence == _occurrence(status=JobStatus.RUNNING, count=6)
    assert checkpoints == _chain(6)
    # Two independently built equal occurrences project equally.
    assert first == project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=6)
    )


class _CountingDatetime(datetime):
    utcoffset_calls = 0

    def utcoffset(self, *args):
        _CountingDatetime.utcoffset_calls += 1
        return timedelta(0)


def test_no_datetime_value_is_ever_consulted() -> None:
    # The projector reads only the parent status and the prefix
    # length: spoofable datetime values inside the parent snapshot
    # are never read, and their tz hooks are never called.
    job = DomainJob(
        identity=JobIdentity(
            job_id="job-dr-1",
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id="occ-dr-1",
            idempotency_key="idem-job-dr-1",
        ),
        status=JobStatus.RUNNING,
        scheduled_at=_CountingDatetime(2026, 9, 26, 12, 0, tzinfo=UTC),
        deadline_at=_CountingDatetime(2026, 9, 26, 16, 0, tzinfo=UTC),
        attempt_count=1,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=_CountingDatetime(2026, 9, 26, 11, 55, tzinfo=UTC),
        lease_owner="worker-a",
        claim_token="token-a",
        lease_until=_CountingDatetime(2026, 9, 26, 13, 0, tzinfo=UTC),
        started_at=_CountingDatetime(2026, 9, 26, 12, 0, tzinfo=UTC),
    )
    occurrence = DailyReviewSidecarOccurrence(
        occurrence_id="occ-dr-1",
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=job,
        parent_job_fingerprint=SHA_C,
        registered_at=NOW,
        checkpoints=_chain(5),
    )
    after_construction = _CountingDatetime.utcoffset_calls
    projection = project_daily_review_sidecar_continuation(occurrence)
    assert _CountingDatetime.utcoffset_calls == after_construction
    assert projection == project_daily_review_sidecar_continuation(
        _occurrence(status=JobStatus.RUNNING, count=5)
    )


# -- AST / import / API authority fences -----------------------------------------

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "trader"
    / "jobs"
    / "daily_review_sidecar_continuation.py"
)
MODULE_SOURCE = MODULE_PATH.read_text(encoding="utf-8")

ALLOWED_STDLIB_IMPORTS = frozenset({"dataclasses", "enum"})
ALLOWED_JOBS_IMPORTS = frozenset(
    {
        "trader.jobs.daily_review_sidecar",
        "trader.jobs.job",
    }
)
FORBIDDEN_SOURCE_FRAGMENTS = (
    "trader.agents",
    "trader.persistence",
    "trader.application",
    "trader.storage",
    "trader.automation",
    "trader.execution",
    "trader.cli",
    "trader.config",
    "trader.domain",
    "trader.compat",
    "prefect",
    "openclaw",
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "shutil",
    "Popen",
    "tempfile",
    "sqlite",
    "environ",
    "pathlib",
    "read_text",
    "write_text",
    "os.system",
    "os.replace",
    "os.rename",
    "os.remove",
    "os.unlink",
    "SidecarCheckpointCommand",
    "append_checkpoint",
    "GatewayOutcome",
    "AgentGateway",
    "RouteAware",
)


def _imported_names(tree: ast.Module) -> set[str]:
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    return imported


def test_module_imports_only_stdlib_and_own_jobs_contracts() -> None:
    tree = ast.parse(MODULE_SOURCE, filename=str(MODULE_PATH))
    imported = _imported_names(tree)
    allowed = ALLOWED_STDLIB_IMPORTS | ALLOWED_JOBS_IMPORTS
    assert imported <= allowed, sorted(imported - allowed)
    # No time, typing, or clock module is imported at all.
    assert "datetime" not in imported
    assert "typing" not in imported
    assert "time" not in imported


def test_module_source_has_no_io_runtime_or_authority_fragments() -> None:
    for fragment in FORBIDDEN_SOURCE_FRAGMENTS:
        assert fragment not in MODULE_SOURCE, fragment


def test_module_performs_no_dynamic_execution_or_io_calls() -> None:
    tree = ast.parse(MODULE_SOURCE, filename=str(MODULE_PATH))
    forbidden_calls = {
        "open",
        "eval",
        "exec",
        "compile",
        "input",
        "__import__",
        "vars",
        "globals",
        "locals",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden_calls, node.func.id


def test_module_public_api_surface_is_frozen() -> None:
    import trader.jobs.daily_review_sidecar_continuation as module

    functions = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and inspect.isfunction(value)
        and value.__module__ == module.__name__
    }
    classes = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and inspect.isclass(value)
        and value.__module__ == module.__name__
    }
    assert functions == {"project_daily_review_sidecar_continuation"}
    assert classes == {
        "SidecarCheckpointProgress",
        "SidecarContinuationAction",
        "SidecarOperationalPrerequisite",
        "SidecarContinuationReason",
        "DailyReviewSidecarContinuationProjection",
    }
    # The only other public names are the exact re-exported own-package
    # contracts and the two stdlib names the module decorates with.
    others = (
        {name for name in vars(module) if not name.startswith("_")}
        - functions
        - classes
    )
    assert others == {
        "SIDECAR_CHECKPOINT_SEQUENCE",
        "DailyReviewSidecarOccurrence",
        "JobStatus",
        "SidecarCheckpointKind",
        "SidecarPhase",
        "StrEnum",
        "dataclass",
    }


def test_package_exports_the_projection_surface() -> None:
    import trader.jobs as jobs_package
    import trader.jobs.daily_review_sidecar_continuation as module

    exported = {
        "SidecarCheckpointProgress",
        "SidecarContinuationAction",
        "SidecarOperationalPrerequisite",
        "SidecarContinuationReason",
        "DailyReviewSidecarContinuationProjection",
        "project_daily_review_sidecar_continuation",
    }
    assert exported <= set(jobs_package.__all__)
    for name in exported:
        assert getattr(jobs_package, name) is getattr(module, name)
