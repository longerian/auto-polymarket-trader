"""Pure V3-04V3a deterministic daily-review sidecar continuation projection.

This module owns exactly one new authority boundary (the Codex-approved
contract
``docs/architecture/v3-04v3a-deterministic-sidecar-continuation-projection-plan.md``
is authoritative; this docstring maps it to code): one pure,
side-effect-free, and deterministic continuation projector accepts one
already strictly reconstructed :class:`DailyReviewSidecarOccurrence` —
the current parent ``DomainJob`` plus the complete durable checkpoint
prefix — and projects the one next safe application action, its
operational prerequisite, and the separate operational/checkpoint
progress facts. The projector interprets existing durable truth only.
It executes no phase, constructs or appends no checkpoint command,
persists or reads no row, calls no Agent backend, acquires, renews, or
checks no ownership, chooses no attempt, lease, deadline, queueing,
fairness, or capacity rule, runs no scheduler, completes no parent job,
reconciles no external side effect, authorizes no publication, and
claims no semantic success.

The projection is the product of exactly two independent dimensions
(L-015: the parent operational status and the checkpoint progress are
never collapsed). The checkpoint dimension is the one fixed prefix
length 0..8 of the V3-04V1 chain: a prefix that ends before a next
intent (0/2/4/6) projects ``append_exact_next_phase_intent`` targeting
the next boundary; a prefix that ends in an intent (1/3/5/7) projects
only ``reconcile_or_prove_current_phase_effect`` — it can never project
a run, spawn, respawn, retry, recollect, or refinalize — and prefix 8
means only that the durable checkpoint chain is complete, never
semantic greenness, runtime success, source coverage, or any
delivery/publication fact. The parent dimension rules eligibility: a
``RUNNING`` parent leaves the prefix action eligible with no
prerequisite; a ``SCHEDULED``/``CLAIMED`` parent keeps the action
semantically exact but reports ``running_ownership_required``; a
terminal ``COMPLETED``/``FAILED``/``EXPIRED`` parent with an incomplete
chain is visibly terminal and fail-closed (an intent-only prefix keeps
its reconciliation/proof action, blocked by the terminal parent; a
next-intent prefix becomes ``terminal_incomplete_fail_closed``); and a
complete chain plus a terminal parent is
``fully_terminal_no_further_continuation`` with no prerequisite —
"fully terminal" distinguishes neither semantic success from failure
nor authorizes anything.

The frozen record
:class:`DailyReviewSidecarContinuationProjection` re-derives the
deterministic matrix row for its exact ``(parent_status,
checkpoint_count)`` pair and rejects any direct construction whose
progress, action, phase, target boundary, prerequisite, or reason
disagrees, so a forged projection cannot exist. Every field is strict
and non-coercing: enum fields require their exact member classes,
``checkpoint_count`` is an exact ``int`` in 0..8 (``bool`` and int
subclasses reject), and nested values require their exact classes.
Rejections are fixed text that names only the expectation, never the
rejected value, and exception chaining is suppressed, so a
secret-bearing payload cannot leak into any later rendering. There is
no free-text message, success boolean, retry bit, execution command,
claim token, attempt number, lease or deadline timestamp, route or
gateway value, artifact/evidence content, Product Control status, or
public semantic-health vocabulary anywhere in the output.

Determinism is total: attempt count, owner, claim token, lease, and
every route/backend/invocation outcome are deliberately absent from
both the decision key and the output, so a reclaim with a higher
attempt and rotated ownership projects exactly the same value for the
same parent status and persisted prefix, and no gateway acceptance can
turn an intent into a completed checkpoint. Only a later independently
durable checkpoint fact changes the prefix. This module imports only
the standard library and its own ``trader.jobs`` contracts; no
persistence, Agent, backend, application, Product Control, V2, config,
prompt, runtime, scheduler, CLI, or Web module is imported, and no
file, database, network, process, ambient-configuration, or clock
access exists here. Out-of-band completeness reconciliation (#260) and
fairness/capacity evidence (#229) remain later separate authorities.
"""

from dataclasses import dataclass
from enum import StrEnum

from trader.jobs.daily_review_sidecar import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
    SidecarCheckpointKind,
    SidecarPhase,
)
from trader.jobs.job import JobStatus


class SidecarCheckpointProgress(StrEnum):
    """Typed durable checkpoint-prefix progress of one occurrence."""

    NO_CHECKPOINTS = "no_checkpoints"
    PREPARE_INTENT_COMMITTED = "prepare_intent_committed"
    PREPARE_COMPLETED = "prepare_completed"
    SPAWN_INTENT_COMMITTED = "spawn_intent_committed"
    SPAWN_COMPLETED = "spawn_completed"
    COLLECT_INTENT_COMMITTED = "collect_intent_committed"
    COLLECT_COMPLETED = "collect_completed"
    FINALIZE_INTENT_COMMITTED = "finalize_intent_committed"
    CHECKPOINT_CHAIN_COMPLETE = "checkpoint_chain_complete"


class SidecarContinuationAction(StrEnum):
    """Typed one-next-safe-application-action ruling of the projector."""

    APPEND_EXACT_NEXT_PHASE_INTENT = "append_exact_next_phase_intent"
    RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT = (
        "reconcile_or_prove_current_phase_effect"
    )
    CHECKPOINT_CHAIN_COMPLETE_PENDING_PARENT_FINALIZATION = (
        "checkpoint_chain_complete_pending_parent_finalization"
    )
    TERMINAL_INCOMPLETE_FAIL_CLOSED = "terminal_incomplete_fail_closed"
    FULLY_TERMINAL_NO_FURTHER_CONTINUATION = (
        "fully_terminal_no_further_continuation"
    )


class SidecarOperationalPrerequisite(StrEnum):
    """Typed operational fact a caller must still hold or accept."""

    NONE = "none"
    RUNNING_OWNERSHIP_REQUIRED = "running_ownership_required"
    PARENT_FINALIZATION_REQUIRED = "parent_finalization_required"
    TERMINAL_PARENT_FAIL_CLOSED = "terminal_parent_fail_closed"


class SidecarContinuationReason(StrEnum):
    """Typed deterministic reason of one matrix cell."""

    NEXT_INTENT_READY = "next_intent_ready"
    NEXT_INTENT_REQUIRES_RUNNING_OWNERSHIP = (
        "next_intent_requires_running_ownership"
    )
    INTENT_EFFECT_PROOF_REQUIRED = "intent_effect_proof_required"
    INTENT_EFFECT_PROOF_REQUIRES_RUNNING_OWNERSHIP = (
        "intent_effect_proof_requires_running_ownership"
    )
    INTENT_EFFECT_PROOF_BLOCKED_BY_TERMINAL_PARENT = (
        "intent_effect_proof_blocked_by_terminal_parent"
    )
    TERMINAL_PARENT_BEFORE_NEXT_INTENT = "terminal_parent_before_next_intent"
    CHAIN_COMPLETE_PARENT_RUNNING = "chain_complete_parent_running"
    CHAIN_COMPLETE_REQUIRES_RUNNING_OWNERSHIP = (
        "chain_complete_requires_running_ownership"
    )
    CHAIN_COMPLETE_PARENT_TERMINAL = "chain_complete_parent_terminal"


#: The nine prefix-indexed progress values (index = checkpoint count).
_PREFIX_PROGRESS: tuple[SidecarCheckpointProgress, ...] = (
    SidecarCheckpointProgress.NO_CHECKPOINTS,
    SidecarCheckpointProgress.PREPARE_INTENT_COMMITTED,
    SidecarCheckpointProgress.PREPARE_COMPLETED,
    SidecarCheckpointProgress.SPAWN_INTENT_COMMITTED,
    SidecarCheckpointProgress.SPAWN_COMPLETED,
    SidecarCheckpointProgress.COLLECT_INTENT_COMMITTED,
    SidecarCheckpointProgress.COLLECT_COMPLETED,
    SidecarCheckpointProgress.FINALIZE_INTENT_COMMITTED,
    SidecarCheckpointProgress.CHECKPOINT_CHAIN_COMPLETE,
)

#: Parent statuses whose only missing operational fact is running
#: ownership; the prefix action stays semantically exact.
_OWNERSHIP_PENDING_STATUSES: tuple[JobStatus, ...] = (
    JobStatus.SCHEDULED,
    JobStatus.CLAIMED,
)

#: Parent statuses that are operationally terminal; the exact status
#: stays visible and no projection repairs, restarts, or completes it.
_TERMINAL_PARENT_STATUSES: tuple[JobStatus, ...] = (
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.EXPIRED,
)

#: Private short bindings of the three matrix members whose dotted
#: names exceed the line budget inside the frozen row tuples below.
_PENDING_FINALIZATION = (
    SidecarContinuationAction.CHECKPOINT_CHAIN_COMPLETE_PENDING_PARENT_FINALIZATION
)
_PROOF_REQUIRES_RUNNING_OWNERSHIP = (
    SidecarContinuationReason.INTENT_EFFECT_PROOF_REQUIRES_RUNNING_OWNERSHIP
)
_PROOF_BLOCKED_BY_TERMINAL_PARENT = (
    SidecarContinuationReason.INTENT_EFFECT_PROOF_BLOCKED_BY_TERMINAL_PARENT
)


def _reject(message: str) -> None:
    """Raise the one fixed secret-safe rejection used by every check.

    The message names only the field and the expectation — a rejected
    value is never rendered into it — and ``from None`` suppresses
    exception chaining, so an exception active at the raise site can
    never travel into any later ``str``/``repr``/traceback rendering
    of the rejection.
    """

    raise ValueError(message) from None


@dataclass(frozen=True, slots=True)
class DailyReviewSidecarContinuationProjection:
    """One immutable deterministic continuation ruling; fail-closed.

    ``parent_status`` and ``checkpoint_count`` name the exact matrix
    cell; every remaining field must equal that cell's frozen row, so
    direct construction can never forge a different action, phase,
    target boundary, prerequisite, progress, or reason. The record is
    the whole output: it carries no message, success flag, execution
    command, ownership capability, timing fact, route value, or
    evidence content.
    """

    parent_status: JobStatus
    checkpoint_count: int
    progress: SidecarCheckpointProgress
    action: SidecarContinuationAction
    phase: SidecarPhase | None
    target_checkpoint_kind: SidecarCheckpointKind | None
    operational_prerequisite: SidecarOperationalPrerequisite
    reason: SidecarContinuationReason

    def __post_init__(self) -> None:
        if type(self.parent_status) is not JobStatus:
            _reject("parent_status must be a JobStatus member")
        if (
            type(self.checkpoint_count) is not int
            or not 0 <= self.checkpoint_count <= len(_PREFIX_PROGRESS) - 1
        ):
            _reject(
                "checkpoint_count must be an integer in the exact "
                "checkpoint prefix range 0..8"
            )
        if type(self.progress) is not SidecarCheckpointProgress:
            _reject("progress must be a SidecarCheckpointProgress member")
        if type(self.action) is not SidecarContinuationAction:
            _reject("action must be a SidecarContinuationAction member")
        if self.phase is not None and type(self.phase) is not SidecarPhase:
            _reject("phase must be a SidecarPhase member or None")
        if (
            self.target_checkpoint_kind is not None
            and type(self.target_checkpoint_kind) is not SidecarCheckpointKind
        ):
            _reject(
                "target_checkpoint_kind must be a SidecarCheckpointKind "
                "member or None"
            )
        if (
            type(self.operational_prerequisite)
            is not SidecarOperationalPrerequisite
        ):
            _reject(
                "operational_prerequisite must be a "
                "SidecarOperationalPrerequisite member"
            )
        if type(self.reason) is not SidecarContinuationReason:
            _reject("reason must be a SidecarContinuationReason member")
        (
            progress,
            action,
            phase,
            target_checkpoint_kind,
            operational_prerequisite,
            reason,
        ) = _continuation_matrix_row(
            self.parent_status, self.checkpoint_count
        )
        if self.progress is not progress:
            _reject(
                "progress must equal the deterministic continuation "
                "matrix row"
            )
        if self.action is not action:
            _reject(
                "action must equal the deterministic continuation matrix "
                "row"
            )
        if self.phase is not phase:
            _reject(
                "phase must equal the deterministic continuation matrix row"
            )
        if self.target_checkpoint_kind is not target_checkpoint_kind:
            _reject(
                "target_checkpoint_kind must equal the deterministic "
                "continuation matrix row"
            )
        if self.operational_prerequisite is not operational_prerequisite:
            _reject(
                "operational_prerequisite must equal the deterministic "
                "continuation matrix row"
            )
        if self.reason is not reason:
            _reject(
                "reason must equal the deterministic continuation matrix "
                "row"
            )


def project_daily_review_sidecar_continuation(
    occurrence: DailyReviewSidecarOccurrence,
) -> DailyReviewSidecarContinuationProjection:
    """The sole public projection operation (V3-04V3a).

    Accepts only the exact :class:`DailyReviewSidecarOccurrence` class
    — subclasses, duck types, mappings, tuples, job ids, claim tokens,
    and route outcomes are rejected — and reads exactly two facts from
    it: the parent job's operational status and the durable checkpoint
    prefix length. The result is the one deterministic matrix cell;
    repeated calls return equal values and never modify the occurrence
    or any nested value. The projector performs no IO, consults no
    clock, and decides nothing about retries, ownership, fairness,
    capacity, completeness, or semantic health.
    """

    if type(occurrence) is not DailyReviewSidecarOccurrence:
        _reject("occurrence must be a DailyReviewSidecarOccurrence")
    parent_status = occurrence.parent_job.status
    if type(parent_status) is not JobStatus:
        _reject("parent_status must be a JobStatus member")
    checkpoint_count = len(occurrence.checkpoints)
    (
        progress,
        action,
        phase,
        target_checkpoint_kind,
        operational_prerequisite,
        reason,
    ) = _continuation_matrix_row(parent_status, checkpoint_count)
    return DailyReviewSidecarContinuationProjection(
        parent_status=parent_status,
        checkpoint_count=checkpoint_count,
        progress=progress,
        action=action,
        phase=phase,
        target_checkpoint_kind=target_checkpoint_kind,
        operational_prerequisite=operational_prerequisite,
        reason=reason,
    )


def _continuation_matrix_row(
    parent_status: JobStatus, checkpoint_count: int
) -> tuple[
    SidecarCheckpointProgress,
    SidecarContinuationAction,
    SidecarPhase | None,
    SidecarCheckpointKind | None,
    SidecarOperationalPrerequisite,
    SidecarContinuationReason,
]:
    """The one deterministic row of one ``(status, prefix)`` cell.

    The progress/phase/target columns are fixed by the prefix alone;
    the action/prerequisite/reason columns apply the parent status
    rulings on top. Pure, total over the validated domain, and free of
    any other input.
    """

    progress = _PREFIX_PROGRESS[checkpoint_count]
    if checkpoint_count == len(SIDECAR_CHECKPOINT_SEQUENCE):
        # Prefix 8: only the durable chain is complete. What remains
        # is decided wholly by the parent operational status.
        if parent_status is JobStatus.RUNNING:
            return (
                progress,
                _PENDING_FINALIZATION,
                None,
                None,
                SidecarOperationalPrerequisite.PARENT_FINALIZATION_REQUIRED,
                SidecarContinuationReason.CHAIN_COMPLETE_PARENT_RUNNING,
            )
        if parent_status in _OWNERSHIP_PENDING_STATUSES:
            return (
                progress,
                _PENDING_FINALIZATION,
                None,
                None,
                SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED,
                SidecarContinuationReason.CHAIN_COMPLETE_REQUIRES_RUNNING_OWNERSHIP,
            )
        return (
            progress,
            SidecarContinuationAction.FULLY_TERMINAL_NO_FURTHER_CONTINUATION,
            None,
            None,
            SidecarOperationalPrerequisite.NONE,
            SidecarContinuationReason.CHAIN_COMPLETE_PARENT_TERMINAL,
        )

    # Prefix 0..7: the next fixed boundary names the phase/target of
    # the one safe application action, and an odd prefix (one that
    # ends in a committed intent) may only reconcile/prove that
    # intent's effect.
    next_phase, next_kind = SIDECAR_CHECKPOINT_SEQUENCE[checkpoint_count]
    intent_only = checkpoint_count % 2 == 1
    if parent_status is JobStatus.RUNNING:
        if intent_only:
            return (
                progress,
                SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
                next_phase,
                next_kind,
                SidecarOperationalPrerequisite.NONE,
                SidecarContinuationReason.INTENT_EFFECT_PROOF_REQUIRED,
            )
        return (
            progress,
            SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
            next_phase,
            next_kind,
            SidecarOperationalPrerequisite.NONE,
            SidecarContinuationReason.NEXT_INTENT_READY,
        )
    if parent_status in _OWNERSHIP_PENDING_STATUSES:
        if intent_only:
            return (
                progress,
                SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
                next_phase,
                next_kind,
                SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED,
                _PROOF_REQUIRES_RUNNING_OWNERSHIP,
            )
        return (
            progress,
            SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT,
            next_phase,
            next_kind,
            SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED,
            SidecarContinuationReason.NEXT_INTENT_REQUIRES_RUNNING_OWNERSHIP,
        )
    # Terminal parent with an incomplete chain: visibly terminal and
    # fail-closed. The intent-only action stays reconciliation/proof —
    # blocked, never turned into a respawn — and a next-intent prefix
    # fails closed outright. The missing boundary stays visible.
    if intent_only:
        return (
            progress,
            SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT,
            next_phase,
            next_kind,
            SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED,
            _PROOF_BLOCKED_BY_TERMINAL_PARENT,
        )
    return (
        progress,
        SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED,
        next_phase,
        next_kind,
        SidecarOperationalPrerequisite.TERMINAL_PARENT_FAIL_CLOSED,
        SidecarContinuationReason.TERMINAL_PARENT_BEFORE_NEXT_INTENT,
    )


def _validate_continuation_matrix_table() -> None:
    """Prove the frozen tables cover the whole closed domain at import.

    The nine progress values must line up with the fixed chain length,
    every ``JobStatus`` member must fall in exactly one parent ruling
    group, and every ``(status, prefix)`` cell must resolve to one
    complete row. A failure here is an import-time defect in this
    module, never a caller-visible behavior.
    """

    if len(_PREFIX_PROGRESS) != len(SIDECAR_CHECKPOINT_SEQUENCE) + 1:
        _reject("the continuation progress table must cover prefixes 0..8")
    grouped = (
        (JobStatus.RUNNING,)
        + _OWNERSHIP_PENDING_STATUSES
        + _TERMINAL_PARENT_STATUSES
    )
    for status in JobStatus:
        if grouped.count(status) != 1:
            _reject(
                "every JobStatus member must carry exactly one parent "
                "continuation ruling"
            )
    for status in JobStatus:
        for checkpoint_count in range(len(_PREFIX_PROGRESS)):
            _continuation_matrix_row(status, checkpoint_count)


# The frozen matrix tables are validated once at import: a gap or an
# uncovered status fails the import rather than ever reaching a call.
_validate_continuation_matrix_table()
