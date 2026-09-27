"""V3-04V3b1 application one-step daily-review sidecar next-intent
issuance.

This module owns exactly one new application authority boundary (the
Codex-approved contract
``docs/architecture/v3-04v3b1-durable-one-step-sidecar-next-intent-issuance-plan.md``
is authoritative; this docstring maps it to code): one application
service issues at most one durable, exact-next ``INTENT`` checkpoint for
one strictly reconstructed daily-review sidecar occurrence. The service
attempts that single append only when the reviewed V3-04V3a projector
projects ``append_exact_next_phase_intent`` with no operational
prerequisite, and the existing V3-04V1 repository transaction
independently re-proves the complete current ownership, attempt, claim
token, lease/deadline window, occurrence, chain head, and exact next
boundary at the persistence boundary. The initial read plus projection
is an authorization to attempt, never a durable decision: a concurrent
append, reclaim, requeue, terminal transition, boundary crossing, chain
change, or corruption between the projection and the append is rejected
by the repository transaction and resolved by at most one further
strict read-only reconstruction.

The service executes no phase and never appends a ``COMPLETED``
checkpoint: prefixes that already end in a committed intent always
return the typed reconciliation-required outcome across every parent
status, prefix 8 always returns chain-complete, and no API here can
cross the completion boundary (future V3-04V3b2 owns external-effect
proof and any completion append). Each invocation performs zero or one
``append_checkpoint`` call — never a loop across phases, never a retry
of a rejected append, never an automatic reclaim/renew/requeue/start,
never a parent finalization.

The caller supplies only the current ownership capability/evidence and
the opaque evidence to bind: the frozen
:class:`IssueSidecarNextIntentRequest` carries the occurrence id, the
exact positive attempt count, the UTC occurrence time, the secret claim
token (excluded from ``repr``), and the exact non-empty evidence tuple —
never a phase, checkpoint kind, sequence, predecessor, key, progress
value, continuation action, completion boolean, route or gateway
outcome, job snapshot, projector output, repository, clock, backend,
runtime, command, path, or network handle. Only the service mints the
intent's ``operation_key`` and ``idempotency_key``: SHA-256 over
domain-separated, versioned canonical JSON binding the occurrence id,
the immutable parent-job identity/fingerprint, the projector-selected
phase and ``INTENT`` kind, the current checkpoint count and predecessor
id/fingerprint pair (an explicit null anchor at prefix zero), and the
complete ordered evidence refs/hashes — deliberately excluding owner,
claim token, attempt, lease, deadline, and occurrence time so a reclaim
never silently mints a different phase operation for the same durable
prefix and evidence. The two keys use distinct domain separators; no
secret or raw evidence content appears in any key, ``repr``,
exception, or outcome.

The frozen :class:`SidecarIntentIssuanceResult` carries the exact
occurrence id it binds, one closed
:class:`SidecarIntentIssuanceDisposition`, the exact V3-04V3a
projection, and — exactly for a proven committed append — the exact
``SidecarCheckpointRecord``; direct construction re-derives the
projector action/prerequisite matrix for the carried cell and proves an
appended record carries that exact occurrence id, so an appended result
cannot be forged against a non-issuance projection, a reconciliation
cannot be downgraded into issuance, and a record cannot be attached to
a foreign occurrence/phase/kind/boundary (the service additionally
proves the record's occurrence binding before returning it). Every
non-appended disposition is a zero-write outcome. Corruption, an
unavailable store, an unresolvable unknown commit outcome, and an
absent occurrence remain typed fixed-text failures — never absence,
success, or a shorter prefix — and exact durable facts win over
exception classification: a post-failure read that proves the service's
minted intent committed returns exactly that committed record, even
when later checkpoints were appended before that read.

The service receives a narrow :class:`SidecarIntentIssuancePort`
Protocol exposing only the existing strict ``get(occurrence_id)`` and
``append_checkpoint(command)`` repository semantics; the concrete
isolated V3 sidecar repository satisfies it without a wrapper store,
shadow ledger, transaction callback, or duplicate decoder, and the
service never reaches into a connection or private repository
internals. This module imports only the standard library, the pure
``trader.jobs`` contracts/projector, and the public persistence error
taxonomy; it touches no Agent/backend/route/transport/runtime/
scheduler/filesystem/network/V2/strategy/CLI/Web surface, owns no
completeness (#260), fairness, or capacity (#229) policy, and grants no
production authority (V2 remains production until V3-10).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Protocol

from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarContinuationProjection,
    DailyReviewSidecarOccurrence,
    JobStatus,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarContinuationAction,
    SidecarOperationalPrerequisite,
    SidecarPhase,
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

#: Domain-separation tag of the canonical intent operation-key payload.
SIDECAR_INTENT_OPERATION_KEY_SCHEMA = (
    "v3.daily-review-sidecar.intent.operation.v1"
)

#: Domain-separation tag of the canonical intent idempotency-key payload.
SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.intent.idempotency.v1"
)

#: Opaque fixed prefix of every minted intent operation key.
SIDECAR_INTENT_OPERATION_KEY_PREFIX = "drsiop_"

#: Opaque fixed prefix of every minted intent idempotency key.
SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX = "drsiik_"

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no next intent can be issued"
)

_UNPROVEN_RECORD_TEXT = (
    "the append outcome does not reconstruct the minted intent "
    "identity; no appended result is returned"
)

#: The parent statuses whose only missing operational fact is running
#: ownership; the exact prefix action stays eligible underneath them.
_OWNERSHIP_PENDING_STATUSES = (JobStatus.SCHEDULED, JobStatus.CLAIMED)


class SidecarIntentIssuanceDisposition(StrEnum):
    """Typed closed disposition of one issuance invocation.

    ``appended`` is the only disposition carrying exactly one
    committed checkpoint row; every other member is a zero-write
    outcome of the current durable facts.
    """

    APPENDED = "appended"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    CHAIN_COMPLETE = "chain_complete"
    RUNNING_OWNERSHIP_REQUIRED = "running_ownership_required"
    TERMINAL_INCOMPLETE = "terminal_incomplete"
    CURRENT_STATE_CHANGED = "current_state_changed"
    OWNERSHIP_OR_TIME_FENCE_REJECTED = "ownership_or_time_fence_rejected"


@dataclass(frozen=True, slots=True)
class IssueSidecarNextIntentRequest:
    """One immutable next-intent issuance request; fail-closed.

    The caller supplies only the current ownership
    capability/evidence and the opaque evidence to bind into the
    intent: the exact occurrence id, the exact positive current
    attempt count, the exact UTC occurrence time, the secret claim
    token (never rendered), and the exact non-empty evidence tuple.
    No field can name a phase, kind, sequence, predecessor, key,
    progress value, action, completion fact, route outcome, snapshot,
    or any runtime/persistence object. Rejections are fixed text with
    suppressed exception chaining, so a malformed secret-bearing
    payload cannot leak into logs.
    """

    occurrence_id: str
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)
    evidence: tuple[SidecarEvidenceRef, ...]

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)
        _require_evidence(self.evidence)


@dataclass(frozen=True, slots=True)
class SidecarIntentIssuanceResult:
    """One immutable typed issuance outcome; fail-closed on forging.

    ``checkpoint`` is present exactly for the ``appended`` disposition.
    ``occurrence_id`` is the result's explicit identity binding: the
    reused projection intentionally carries no occurrence identity, so
    construction itself must prove an appended record binds this exact
    occurrence. Direct construction re-derives the projector matrix for
    the carried projection cell: an appended result must sit on the
    append-eligible cell (even incomplete prefix, running parent, append
    action, no prerequisite, ``INTENT`` target) and its record must bind
    that cell's exact next boundary, phase, kind, and occurrence id;
    every zero-write disposition must carry the cell the projector rules
    for it and no checkpoint. The service proves the returned record's
    occurrence binding on top of these construction proofs.
    """

    occurrence_id: str
    disposition: SidecarIntentIssuanceDisposition
    projection: DailyReviewSidecarContinuationProjection
    checkpoint: SidecarCheckpointRecord | None

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.disposition) is not SidecarIntentIssuanceDisposition:
            _reject(
                "disposition must be a SidecarIntentIssuanceDisposition "
                "member"
            )
        if type(self.projection) is not DailyReviewSidecarContinuationProjection:
            _reject(
                "projection must be a "
                "DailyReviewSidecarContinuationProjection"
            )
        if self.checkpoint is not None and (
            type(self.checkpoint) is not SidecarCheckpointRecord
        ):
            _reject("checkpoint must be a SidecarCheckpointRecord")
        append_eligible = _is_append_eligible(self.projection)
        if self.disposition is SidecarIntentIssuanceDisposition.APPENDED:
            if self.checkpoint is None:
                _reject(
                    "the appended disposition carries exactly one "
                    "checkpoint record"
                )
            if not append_eligible:
                _reject(
                    "the appended disposition requires the "
                    "append-eligible continuation cell"
                )
            record = self.checkpoint
            if record.kind is not SidecarCheckpointKind.INTENT:
                _reject(
                    "the appended disposition carries only an INTENT "
                    "checkpoint"
                )
            if record.occurrence_id != self.occurrence_id:
                _reject(
                    "the appended record must carry the result's exact "
                    "occurrence id"
                )
            if record.sequence != self.projection.checkpoint_count + 1:
                _reject(
                    "the appended record must occupy the projection's "
                    "exact next boundary"
                )
            if record.phase is not self.projection.phase:
                _reject(
                    "the appended record must carry the projection's "
                    "exact phase"
                )
            return
        if self.checkpoint is not None:
            _reject("only the appended disposition carries a checkpoint")
        projection = self.projection
        if (
            self.disposition
            is SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
        ):
            if (
                projection.action
                is not SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT
            ):
                _reject(
                    "reconciliation requires the intent-only continuation "
                    "cell"
                )
        elif self.disposition is SidecarIntentIssuanceDisposition.CHAIN_COMPLETE:
            if projection.checkpoint_count != len(SIDECAR_CHECKPOINT_SEQUENCE):
                _reject(
                    "chain completion requires the complete checkpoint "
                    "chain"
                )
        elif (
            self.disposition
            is SidecarIntentIssuanceDisposition.RUNNING_OWNERSHIP_REQUIRED
        ):
            if (
                projection.action
                is not SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT
                or projection.operational_prerequisite
                is not SidecarOperationalPrerequisite.RUNNING_OWNERSHIP_REQUIRED
            ):
                _reject(
                    "the running-ownership disposition requires an "
                    "ownership-pending append-eligible cell"
                )
        elif (
            self.disposition is SidecarIntentIssuanceDisposition.TERMINAL_INCOMPLETE
        ):
            if (
                projection.action
                is not SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED
            ):
                _reject(
                    "the terminal-incomplete disposition requires the "
                    "terminal fail-closed continuation cell"
                )
        elif not append_eligible:
            # ownership_or_time_fence_rejected and current_state_changed
            # both report an append-eligible current cell: the fence
            # outcome because nothing else changed, the changed outcome
            # because a different append-eligible prefix now stands.
            _reject(
                "the disposition requires an append-eligible current "
                "continuation cell"
            )


class SidecarIntentIssuancePort(Protocol):
    """The narrow persistence surface one issuance may use.

    Exactly the existing strict V3-04V1 repository semantics: one
    read-only ``get(occurrence_id)`` returning the strictly decoded
    occurrence or ``None``, and one transactional
    ``append_checkpoint(command)`` returning only a committed record.
    The concrete isolated V3 sidecar repository satisfies this Protocol
    structurally; no wrapper store, shadow ledger, connection, or
    private repository interior is reachable through it.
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
class _MintedIntent:
    """The complete identity the service mints for one append attempt."""

    phase: SidecarPhase
    sequence: int
    idempotency_key: str
    operation_key: str
    predecessor_checkpoint_id: str | None
    predecessor_fingerprint: str | None
    parent_job_id: str


class SidecarNextIntentIssuanceService:
    """The one application one-step INTENT issuance service (V3-04V3b1).

    Constructed over one injected :class:`SidecarIntentIssuancePort`.
    One ``issue_next_intent`` invocation performs the exact bounded
    flow: strict request validation, one strict occurrence read, one
    projector call, zero or one append attempt of one ``INTENT``
    command whose keys the service alone mints, a proof that a returned
    record reconstructs the minted identity, and — only after a typed
    rejection, conflict, or unknown store outcome — at most one further
    strict read plus projector call to report the current typed state.
    There is no loop, retry, sleep, reclaim, renewal, requeue, start,
    parent finalization, next-phase iteration, or recursive call.
    """

    def __init__(self, port: SidecarIntentIssuancePort) -> None:
        if not callable(getattr(port, "get", None)) or not callable(
            getattr(port, "append_checkpoint", None)
        ):
            raise TypeError(
                "SidecarNextIntentIssuanceService requires a port "
                "exposing get and append_checkpoint"
            ) from None
        self._port = port

    def issue_next_intent(
        self, request: IssueSidecarNextIntentRequest
    ) -> SidecarIntentIssuanceResult:
        """Issue at most one durable exact-next INTENT checkpoint."""
        if type(request) is not IssueSidecarNextIntentRequest:
            raise TypeError(
                "issue_next_intent requires an "
                "IssueSidecarNextIntentRequest"
            ) from None
        occurrence = self._port.get(request.occurrence_id)
        if occurrence is None:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        projection = project_daily_review_sidecar_continuation(occurrence)
        disposition = _pre_append_disposition(projection)
        if disposition is not None:
            return SidecarIntentIssuanceResult(
                occurrence_id=request.occurrence_id,
                disposition=disposition,
                projection=projection,
                checkpoint=None,
            )
        minted = _mint_intent(occurrence, projection, request)
        command = SidecarCheckpointCommand(
            occurrence_id=request.occurrence_id,
            phase=minted.phase,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key=minted.idempotency_key,
            operation_key=minted.operation_key,
            expected_attempt_count=request.expected_attempt_count,
            occurred_at=request.occurred_at,
            claim_token=request.claim_token,
            predecessor_checkpoint_id=minted.predecessor_checkpoint_id,
            evidence=request.evidence,
        )
        try:
            record = self._port.append_checkpoint(command)
        except (
            SidecarCheckpointRejection,
            SidecarCheckpointConflict,
            SidecarStoreError,
        ):
            return self._resolve_after_failure(request, projection, minted)
        if not _proves_minted_intent(record, minted, request):
            raise SidecarCheckpointConflict(_UNPROVEN_RECORD_TEXT) from None
        return SidecarIntentIssuanceResult(
            occurrence_id=request.occurrence_id,
            disposition=SidecarIntentIssuanceDisposition.APPENDED,
            projection=projection,
            checkpoint=record,
        )

    def _resolve_after_failure(
        self,
        request: IssueSidecarNextIntentRequest,
        projection: DailyReviewSidecarContinuationProjection,
        minted: _MintedIntent,
    ) -> SidecarIntentIssuanceResult:
        """One strict read-only resolution of the current durable state.

        Never a second append: the exact durable facts decide. If the
        service's minted intent provably committed — even when a later
        owner appended further checkpoints before this read — its exact
        record is returned as ``appended``; otherwise the current
        projection maps to the typed zero-write outcome. Corruption or
        unavailability of this read propagates as the typed fixed-text
        failure.
        """

        current = self._port.get(request.occurrence_id)
        if current is None:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        current_projection = project_daily_review_sidecar_continuation(current)
        if (
            current_projection.checkpoint_count
            >= projection.checkpoint_count + 1
        ):
            candidate = current.checkpoints[projection.checkpoint_count]
            if _proves_minted_intent(candidate, minted, request):
                return SidecarIntentIssuanceResult(
                    occurrence_id=request.occurrence_id,
                    disposition=SidecarIntentIssuanceDisposition.APPENDED,
                    projection=projection,
                    checkpoint=candidate,
                )
        return SidecarIntentIssuanceResult(
            occurrence_id=request.occurrence_id,
            disposition=_post_failure_disposition(
                current_projection, projection.checkpoint_count
            ),
            projection=current_projection,
            checkpoint=None,
        )


def _mint_intent(
    occurrence: DailyReviewSidecarOccurrence,
    projection: DailyReviewSidecarContinuationProjection,
    request: IssueSidecarNextIntentRequest,
) -> _MintedIntent:
    """Derive the one evidence-bound intent identity for this attempt.

    Both keys are SHA-256 over domain-separated, versioned canonical
    JSON of the same durable facts with distinct schema tags; owner,
    claim token, attempt, lease, deadline, and occurrence time are
    deliberately absent, so reclaim with rotated ownership and a fresh
    attempt re-derives the identical keys for the same durable prefix
    and evidence.
    """

    checkpoints = occurrence.checkpoints
    count = len(checkpoints)
    predecessor_id = checkpoints[-1].checkpoint_id if checkpoints else None
    predecessor_fingerprint = (
        checkpoints[-1].semantic_fingerprint if checkpoints else None
    )
    phase = projection.phase
    if type(phase) is not SidecarPhase:
        _reject("the projection must name the exact target phase")
    return _MintedIntent(
        phase=phase,
        sequence=count + 1,
        idempotency_key=_intent_key(
            SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA,
            SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
            occurrence=occurrence,
            phase=phase,
            count=count,
            predecessor_id=predecessor_id,
            predecessor_fingerprint=predecessor_fingerprint,
            evidence=request.evidence,
        ),
        operation_key=_intent_key(
            SIDECAR_INTENT_OPERATION_KEY_SCHEMA,
            SIDECAR_INTENT_OPERATION_KEY_PREFIX,
            occurrence=occurrence,
            phase=phase,
            count=count,
            predecessor_id=predecessor_id,
            predecessor_fingerprint=predecessor_fingerprint,
            evidence=request.evidence,
        ),
        predecessor_checkpoint_id=predecessor_id,
        predecessor_fingerprint=predecessor_fingerprint,
        parent_job_id=occurrence.parent_job.identity.job_id,
    )


def _intent_key(
    schema: str,
    prefix: str,
    *,
    occurrence: DailyReviewSidecarOccurrence,
    phase: SidecarPhase,
    count: int,
    predecessor_id: str | None,
    predecessor_fingerprint: str | None,
    evidence: tuple[SidecarEvidenceRef, ...],
) -> str:
    """One bounded opaque key: prefix plus SHA-256 of canonical JSON.

    The payload is canonical JSON (sorted keys, no whitespace, no
    delimiter concatenation) over the domain-separated version tag, the
    occurrence and immutable parent identity, the projector-selected
    phase and ``INTENT`` kind, the current checkpoint count, the
    predecessor id/fingerprint pair with an explicit null anchor at
    prefix zero, and the complete ordered evidence refs/hashes.
    """

    payload = {
        "$schema": schema,
        "occurrence_id": occurrence.occurrence_id,
        "parent_job_id": occurrence.parent_job.identity.job_id,
        "parent_job_fingerprint": occurrence.parent_job_fingerprint,
        "phase": phase.value,
        "checkpoint_kind": SidecarCheckpointKind.INTENT.value,
        "checkpoint_count": count,
        "predecessor": (
            None
            if predecessor_id is None
            else {
                "checkpoint_id": predecessor_id,
                "fingerprint": predecessor_fingerprint,
            }
        ),
        "evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in evidence
        ],
    }
    digest = hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()
    return prefix + digest


def _proves_minted_intent(
    record: SidecarCheckpointRecord,
    minted: _MintedIntent,
    request: IssueSidecarNextIntentRequest,
) -> bool:
    """Prove one record reconstructs the complete minted identity.

    Success is never inferred from the phase/kind slot being occupied:
    every minted identity and semantic fact available in the record —
    occurrence and parent binding, sequence, phase, kind, both keys,
    authorized attempt, occurrence time, both predecessor fields, and
    the complete evidence tuple — must equal the minted command's.
    """

    return (
        type(record) is SidecarCheckpointRecord
        and record.occurrence_id == request.occurrence_id
        and record.parent_job_id == minted.parent_job_id
        and record.sequence == minted.sequence
        and record.phase is minted.phase
        and record.kind is SidecarCheckpointKind.INTENT
        and record.idempotency_key == minted.idempotency_key
        and record.operation_key == minted.operation_key
        and record.authorized_attempt_count == request.expected_attempt_count
        and record.occurred_at == request.occurred_at
        and record.predecessor_checkpoint_id == minted.predecessor_checkpoint_id
        and record.predecessor_fingerprint == minted.predecessor_fingerprint
        and record.evidence == request.evidence
    )


def _pre_append_disposition(
    projection: DailyReviewSidecarContinuationProjection,
) -> SidecarIntentIssuanceDisposition | None:
    """Map one projection to its zero-write disposition, or ``None``.

    ``None`` means the exact one append attempt is authorized: even
    incomplete prefix, running parent, append action, no prerequisite.
    Every other cell is a typed zero-write outcome; the projector's
    matrix is the sole interpretation and this mapping cannot redefine
    it.
    """

    if (
        projection.action
        is SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT
    ):
        if (
            projection.operational_prerequisite
            is SidecarOperationalPrerequisite.NONE
        ):
            return None
        return SidecarIntentIssuanceDisposition.RUNNING_OWNERSHIP_REQUIRED
    if (
        projection.action
        is SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT
    ):
        return SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
    if (
        projection.action
        is SidecarContinuationAction.TERMINAL_INCOMPLETE_FAIL_CLOSED
    ):
        return SidecarIntentIssuanceDisposition.TERMINAL_INCOMPLETE
    return SidecarIntentIssuanceDisposition.CHAIN_COMPLETE


def _post_failure_disposition(
    projection: DailyReviewSidecarContinuationProjection,
    original_count: int,
) -> SidecarIntentIssuanceDisposition:
    """Map the one post-failure reconstruction to its typed outcome.

    An intent-only prefix always reconciles and a complete chain is
    complete, regardless of parent status; an even incomplete prefix
    under an ownership-pending or terminal parent reports that typed
    outcome; an append-eligible prefix that did not move means the
    supplied attempt/token or time fence was stale or expired; any
    other valid append-eligible prefix means the current state changed.
    """

    count = projection.checkpoint_count
    if count % 2 == 1:
        return SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
    if count == len(SIDECAR_CHECKPOINT_SEQUENCE):
        return SidecarIntentIssuanceDisposition.CHAIN_COMPLETE
    if projection.parent_status is JobStatus.RUNNING:
        if count == original_count:
            return (
                SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
            )
        return SidecarIntentIssuanceDisposition.CURRENT_STATE_CHANGED
    if projection.parent_status in _OWNERSHIP_PENDING_STATUSES:
        return SidecarIntentIssuanceDisposition.RUNNING_OWNERSHIP_REQUIRED
    return SidecarIntentIssuanceDisposition.TERMINAL_INCOMPLETE


def _is_append_eligible(
    projection: DailyReviewSidecarContinuationProjection,
) -> bool:
    """Whether the cell is the one append-eligible issuance cell."""

    return (
        projection.action
        is SidecarContinuationAction.APPEND_EXACT_NEXT_PHASE_INTENT
        and projection.operational_prerequisite
        is SidecarOperationalPrerequisite.NONE
        and projection.target_checkpoint_kind is SidecarCheckpointKind.INTENT
        and projection.checkpoint_count % 2 == 0
        and projection.checkpoint_count < len(SIDECAR_CHECKPOINT_SEQUENCE)
    )


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        _reject(f"{name} must be bounded non-empty text")


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_evidence(evidence: tuple[SidecarEvidenceRef, ...]) -> None:
    if type(evidence) is not tuple or not evidence:
        _reject("evidence must be a non-empty tuple of evidence refs")
    seen: set[str] = set()
    for item in evidence:
        if type(item) is not SidecarEvidenceRef:
            _reject("evidence items must be SidecarEvidenceRef values")
        if item.ref in seen:
            _reject("evidence refs must not repeat")
        seen.add(item.ref)


def _reject(message: str) -> None:
    """Raise the one fixed secret-safe rejection used by every check."""

    raise ValueError(message) from None
