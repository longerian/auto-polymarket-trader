"""Pure V3-02B2 DomainJob lifecycle transition kernel.

``JobTransitionKind`` is the exact typed command vocabulary and
``JobTransition`` is the frozen/slots immutable command: the kind, a
non-empty per-command ``idempotency_key`` (distinct from
``JobIdentity.idempotency_key``), the exact current
``expected_attempt_count`` stale-command guard, the UTC ``occurred_at``,
and only the kind-specific lease/output/error/runtime evidence the
closed table admits. ``JobTransitionResult`` is the frozen/slots
immutable evidence record: the new ``DomainJob`` snapshot plus the
prior/result status, prior/result attempt count, command idempotency
key, occurrence time, and the explicit output/error/runtime evidence
the transition attached; its direct construction proves the same
occurrence-time evidence the kernel enforces — the
created/scheduled floors, the hard deadline boundary, the claim
and reclaim lease windows, ``renew``'s lease still live at the
occurrence time and within the deadline, ``start``'s exact
``started_at`` binding
with a lease still live at the occurrence time, the terminal
``completed_at`` binding, and requeue's remaining-attempt budget —
plus the
reachability evidence of the declared edge itself: claim, reclaim,
and requeue results cannot retain the snapshot runtime provenance
those transformations clear, terminal results must carry
``started_at``
exactly when the declared prior status was running, and a declared
prior claimed/running status cannot sit at attempt zero.
``apply_job_transition(job, command)`` is the
one pure function: deterministic, side-effect-free, clock-free (every
time is an explicit command input), and fail-closed through the typed
secret-safe rejections ``StaleAttemptRejection``,
``IllegalEdgeRejection``, and ``TransitionInvariantRejection``.

Only these edges exist; every other kind/status pair, every same-state
transition outside ``renew``'s two owned-lease edges and ``reclaim``'s
claimed-to-claimed recovery edge, and every
transition out of a terminal status fails closed:

.. code-block:: text

    claim    scheduled            -> claimed
    start    claimed              -> running
    renew    claimed | running    -> claimed | running (same status)
    reclaim  claimed | running    -> claimed
    requeue  claimed | running    -> scheduled
    complete running              -> completed
    fail     claimed | running    -> failed
    expire   scheduled | claimed | running -> expired

No edge is ever chosen from an exception class, elapsed time, attempt
count, Prefect state, scheduler state, or historical error. ``claim``
and ``reclaim`` are the two attempt increments; each requires an
unconsumed attempt plus a complete new lease owner/token/expiry triple
ending strictly after ``occurred_at`` and no later than ``deadline_at``.
Because ``claim`` is
the sole initial entrance into ``claimed``/``running`` (from
``scheduled``, with no active lease) and increments the counter before
any other edge may act — and ``reclaim``, the only other edge landing
in ``claimed``, requires an already claim-reached source and
increments the counter itself — those two statuses can never
legitimately sit at attempt zero: both ``apply_job_transition`` and
direct ``JobTransitionResult`` construction reject such unreachable
snapshots on any declared edge (a scheduled snapshot at attempt zero,
including ``scheduled -> expire``, and scheduled-after-requeue counts
stay valid). ``start``/``renew``/``requeue``/``complete``/``fail`` are
attempt-owned: they carry the current claim token explicitly and must
match the input snapshot (a pure precondition only — atomic
ownership/fence enforcement is V3-02C), and their ``occurred_at`` must
precede the active ``lease_until``. ``renew`` (V3-02C3a) is the sole
owner-authorized, owner-fenced lease-extension edge: it carries the
complete owner/token/expiry triple of the lease it renews, requires the
exact current lease owner and claim token, requires ``occurred_at``
strictly before both the current ``lease_until`` and the hard
``deadline_at``, and requires the new ``lease_until`` strictly beyond
the current one and no later than ``deadline_at`` — ``occurred_at``
equal to the current lease expiry or to the deadline rejects, a new
lease equal to the current one rejects, and a new lease exactly at the
deadline is allowed. Success changes exactly ``lease_until``; status,
attempt count, owner, token, and all other evidence pass through
untouched, and no retry is ever inferred from an error class or
history. ``reclaim`` (V3-02C3b) is the sole expired-lease recovery
edge: it carries the complete new lease owner/token/expiry triple and
no prior-owner credential, requires ``occurred_at`` at or after the
expired ``lease_until`` and strictly before the hard ``deadline_at``,
and requires a rotated claim token while the owner may stay the same
logical worker (the rotated token plus incremented attempt is the
stale-process fence). Its equality boundaries are exact: an occurrence
equal to the expired lease is reclaimable and one microsecond before
is not, an occurrence equal to the deadline is too late, a new lease
equal to the occurrence rejects, a new lease exactly at the deadline
is allowed, and an exhausted attempt budget rejects. Success returns
the job to ``claimed`` with the attempt counter incremented exactly
once, the lease triple replaced, and the prior attempt's
``started_at``/``runtime_ref`` evidence cleared; no output, error, or
completion evidence is created, and recovery is never an action
authorized by the expired owner or inferred from an error class or
history. ``requeue`` is
an explicit caller decision that clears the lease and all
current-attempt snapshot evidence while preserving the consumed attempt
count; any error classification it carries is audit evidence on the
result only and is never copied into the scheduled snapshot (#120).
``complete`` requires a paired output ref/hash and forbids error
evidence; ``fail`` requires caller-supplied ``ErrorClassification`` and
may carry paired partial-output evidence; ``expire`` does not require
an attempt-owner token and requires a classification whose class is
exactly ``DEADLINE_EXPIRED``. Identity, job type/subject, job-level
idempotency key, scheduled/deadline/created times, max attempts, and
the input ref/hash are immutable across every transition, and every
result snapshot is revalidated by the B1 constructor invariants.

The kernel validates and carries the per-command idempotency key but
performs no lookup, replay, deduplication, semantic-fingerprint
conflict check, transaction, compare-and-swap, or event write: calling
the pure function twice against the same original snapshot
deterministically yields equal results, and V3-02C owns atomic
same-key replay/conflict behavior together with claim/reclaim and
fencing. Evidence stays descriptive only: no retry/halt/backoff/
capacity/fairness property or classifier exists here (#127/#131), and
the kernel never submits or retries an order. Direct construction is
strict and non-coercing with fixed rejection text that never echoes
rejected identifiers, refs, claim tokens, hashes, or arbitrary values.
The module imports only the standard library plus its own
``trader.jobs`` contracts.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from trader.jobs.errors import ErrorClass, ErrorClassification
from trader.jobs.job import DomainJob, JobStatus


class JobTransitionKind(StrEnum):
    """Typed lifecycle command for one durable V3 job transition."""

    CLAIM = "claim"
    START = "start"
    RENEW = "renew"
    RECLAIM = "reclaim"
    REQUEUE = "requeue"
    COMPLETE = "complete"
    FAIL = "fail"
    EXPIRE = "expire"


class JobTransitionRejection(ValueError):
    """Base of the typed, secret-safe domain transition rejections."""


class StaleAttemptRejection(JobTransitionRejection):
    """The command's expected attempt count is not the current one."""


class IllegalEdgeRejection(JobTransitionRejection):
    """The kind/status pair is outside the closed transition table."""


class TransitionInvariantRejection(JobTransitionRejection):
    """A pure precondition or evidence invariant of a declared edge."""


# The closed table: the only (kind, source status) -> result status
# edges that exist. Everything else fails closed, including every
# same-state transition outside renew's two owned-lease edges and
# reclaim's claimed-to-claimed recovery edge and every
# transition out of a terminal status.
_TRANSITION_RESULTS: dict[tuple[JobTransitionKind, JobStatus], JobStatus] = {
    (JobTransitionKind.CLAIM, JobStatus.SCHEDULED): JobStatus.CLAIMED,
    (JobTransitionKind.START, JobStatus.CLAIMED): JobStatus.RUNNING,
    (JobTransitionKind.RENEW, JobStatus.CLAIMED): JobStatus.CLAIMED,
    (JobTransitionKind.RENEW, JobStatus.RUNNING): JobStatus.RUNNING,
    (JobTransitionKind.RECLAIM, JobStatus.CLAIMED): JobStatus.CLAIMED,
    (JobTransitionKind.RECLAIM, JobStatus.RUNNING): JobStatus.CLAIMED,
    (JobTransitionKind.REQUEUE, JobStatus.CLAIMED): JobStatus.SCHEDULED,
    (JobTransitionKind.REQUEUE, JobStatus.RUNNING): JobStatus.SCHEDULED,
    (JobTransitionKind.COMPLETE, JobStatus.RUNNING): JobStatus.COMPLETED,
    (JobTransitionKind.FAIL, JobStatus.CLAIMED): JobStatus.FAILED,
    (JobTransitionKind.FAIL, JobStatus.RUNNING): JobStatus.FAILED,
    (JobTransitionKind.EXPIRE, JobStatus.SCHEDULED): JobStatus.EXPIRED,
    (JobTransitionKind.EXPIRE, JobStatus.CLAIMED): JobStatus.EXPIRED,
    (JobTransitionKind.EXPIRE, JobStatus.RUNNING): JobStatus.EXPIRED,
}

_ATTEMPT_OWNED_KINDS = frozenset(
    {
        JobTransitionKind.START,
        JobTransitionKind.RENEW,
        JobTransitionKind.REQUEUE,
        JobTransitionKind.COMPLETE,
        JobTransitionKind.FAIL,
    }
)
_TERMINAL_KINDS = frozenset(
    {JobTransitionKind.COMPLETE, JobTransitionKind.FAIL, JobTransitionKind.EXPIRE}
)
# Kinds whose result record carries terminal output/error evidence, plus
# requeue's audit-only error classification.
_EVIDENCE_OUTPUT_KINDS = _TERMINAL_KINDS
_EVIDENCE_ERROR_KINDS = _TERMINAL_KINDS | {JobTransitionKind.REQUEUE}
# Claim is the sole initial entrance into these statuses (from
# scheduled, with no active lease) and it increments the attempt
# counter first; reclaim, the only other edge landing in claimed,
# requires an already claim-reached source and increments again, so
# neither can legitimately sit at attempt zero (B1 alone permits any
# count in [0, max_attempts] for any status).
_CLAIM_REACHED_STATUSES = frozenset({JobStatus.CLAIMED, JobStatus.RUNNING})


@dataclass(frozen=True, slots=True)
class JobTransition:
    """One immutable lifecycle command; fail-closed on construction.

    The four required fields carry the command identity and the stale
    guard; the optional evidence fields default to ``None`` meaning
    "not supplied", and the per-kind shape rules decide which of them a
    command of that kind may actually carry.
    """

    kind: JobTransitionKind
    idempotency_key: str
    expected_attempt_count: int
    occurred_at: datetime
    lease_owner: str | None = None
    claim_token: str | None = None
    lease_until: datetime | None = None
    runtime_ref: str | None = None
    output_ref: str | None = None
    output_hash: str | None = None
    error_classification: ErrorClassification | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, JobTransitionKind):
            raise ValueError("kind must be a JobTransitionKind member")
        _require_text("idempotency_key", self.idempotency_key)
        _require_counter("expected_attempt_count", self.expected_attempt_count)
        if self.expected_attempt_count < 0:
            raise ValueError("expected_attempt_count cannot be negative")
        _require_utc("occurred_at", self.occurred_at)
        _require_optional_text("lease_owner", self.lease_owner)
        _require_optional_text("claim_token", self.claim_token)
        _require_optional_text("runtime_ref", self.runtime_ref)
        _require_optional_text("output_ref", self.output_ref)
        _require_optional_hex64("output_hash", self.output_hash)
        _require_optional_utc("lease_until", self.lease_until)
        if self.error_classification is not None and not isinstance(
            self.error_classification, ErrorClassification
        ):
            raise ValueError(
                "error_classification must be an ErrorClassification"
            )
        if (self.output_ref is None) != (self.output_hash is None):
            raise ValueError(
                "output_ref and output_hash must be either both present"
                " or both absent"
            )
        _validate_command_evidence(self)


@dataclass(frozen=True, slots=True)
class JobTransitionResult:
    """Immutable evidence of one applied transition; fail-closed.

    Carries the new ``DomainJob`` snapshot plus exactly the evidence
    sufficient to prove the prior/result status and attempt count, the
    command idempotency key, the occurrence time, and the explicit
    output/error/runtime evidence the transition attached. Requeue's
    optional error classification is audit evidence on this record only
    and is never present on the scheduled snapshot. No event
    persistence is included or implied.
    """

    job: DomainJob
    kind: JobTransitionKind
    prior_status: JobStatus
    result_status: JobStatus
    prior_attempt_count: int
    result_attempt_count: int
    idempotency_key: str
    occurred_at: datetime
    output_ref: str | None = None
    output_hash: str | None = None
    error_classification: ErrorClassification | None = None
    runtime_ref: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.job, DomainJob):
            raise ValueError("job must be a DomainJob")
        if not isinstance(self.kind, JobTransitionKind):
            raise ValueError("kind must be a JobTransitionKind member")
        if not isinstance(self.prior_status, JobStatus):
            raise ValueError("prior_status must be a JobStatus member")
        if not isinstance(self.result_status, JobStatus):
            raise ValueError("result_status must be a JobStatus member")
        _require_counter("prior_attempt_count", self.prior_attempt_count)
        _require_counter("result_attempt_count", self.result_attempt_count)
        if self.prior_attempt_count < 0:
            raise ValueError("prior_attempt_count cannot be negative")
        if self.result_attempt_count < 0:
            raise ValueError("result_attempt_count cannot be negative")
        _require_text("idempotency_key", self.idempotency_key)
        _require_utc("occurred_at", self.occurred_at)
        _require_optional_text("output_ref", self.output_ref)
        _require_optional_hex64("output_hash", self.output_hash)
        _require_optional_text("runtime_ref", self.runtime_ref)
        if self.error_classification is not None and not isinstance(
            self.error_classification, ErrorClassification
        ):
            raise ValueError(
                "error_classification must be an ErrorClassification"
            )
        if (self.output_ref is None) != (self.output_hash is None):
            raise ValueError(
                "output_ref and output_hash must be either both present"
                " or both absent"
            )

        declared = _TRANSITION_RESULTS.get((self.kind, self.prior_status))
        if declared is None:
            raise IllegalEdgeRejection(
                f"{self.kind.value} cannot transition from"
                f" {self.prior_status.value}"
            )
        if self.result_status is not declared:
            raise IllegalEdgeRejection(
                "result_status does not match the declared transition"
            )
        if (
            self.prior_status in _CLAIM_REACHED_STATUSES
            and self.prior_attempt_count < 1
        ):
            raise TransitionInvariantRejection(
                "prior claimed or running status requires prior_attempt_count"
                " of at least one"
            )
        if self.kind in (JobTransitionKind.CLAIM, JobTransitionKind.RECLAIM):
            if self.result_attempt_count != self.prior_attempt_count + 1:
                raise TransitionInvariantRejection(
                    "result_attempt_count does not match the transition kind"
                )
        elif self.result_attempt_count != self.prior_attempt_count:
            raise TransitionInvariantRejection(
                "result_attempt_count does not match the transition kind"
            )
        if self.job.status is not self.result_status:
            raise TransitionInvariantRejection(
                "job status does not match result_status"
            )
        if self.job.attempt_count != self.result_attempt_count:
            raise TransitionInvariantRejection(
                "job attempt_count does not match result_attempt_count"
            )
        _validate_result_occurrence(self)
        _validate_result_evidence(self)


def apply_job_transition(
    job: DomainJob, command: JobTransition
) -> JobTransitionResult:
    """Apply one lifecycle command to one immutable snapshot purely.

    Validation order is fixed: argument types, the stale attempt guard,
    the closed edge table, the source reachability floor (a
    claimed/running snapshot needs at least one consumed attempt), the
    attempt budget (claim/reclaim/requeue), the occurrence-time
    boundaries (created/scheduled, then the hard deadline boundary and
    the lease boundary), the attempt-owner claim token (and, for renew,
    the exact lease owner, the strictly-growing new lease, and the
    deadline cap; for reclaim, the expired lease boundary, the rotated
    token, and the new lease window), and the completion/started
    ordering; only then is the new snapshot assembled and revalidated by
    the B1 constructor. Every rejection is typed, deterministic, and
    fixed safe text.
    """

    if not isinstance(job, DomainJob):
        raise TypeError("job must be a DomainJob")
    if not isinstance(command, JobTransition):
        raise TypeError("command must be a JobTransition")

    if command.expected_attempt_count != job.attempt_count:
        raise StaleAttemptRejection(
            "expected_attempt_count does not match the current attempt count"
        )

    result_status = _TRANSITION_RESULTS.get((command.kind, job.status))
    if result_status is None:
        raise IllegalEdgeRejection(
            f"{command.kind.value} cannot transition from {job.status.value}"
        )
    if job.status in _CLAIM_REACHED_STATUSES and job.attempt_count < 1:
        raise TransitionInvariantRejection(
            "claimed and running snapshots require attempt_count of at least one"
        )

    kind = command.kind
    occurred_at = command.occurred_at

    if kind in (
        JobTransitionKind.CLAIM,
        JobTransitionKind.RECLAIM,
        JobTransitionKind.REQUEUE,
    ):
        if job.attempt_count >= job.max_attempts:
            raise TransitionInvariantRejection(
                f"{kind.value} requires attempt_count below max_attempts"
            )

    if occurred_at < job.created_at:
        raise TransitionInvariantRejection(
            "occurred_at cannot precede created_at"
        )
    if occurred_at < job.scheduled_at:
        raise TransitionInvariantRejection(
            "occurred_at cannot precede scheduled_at"
        )
    if kind is JobTransitionKind.EXPIRE:
        if occurred_at < job.deadline_at:
            raise TransitionInvariantRejection(
                "expire requires occurred_at at or after deadline_at"
            )
    elif occurred_at >= job.deadline_at:
        raise TransitionInvariantRejection(
            f"{kind.value} requires occurred_at before deadline_at"
        )

    if kind is JobTransitionKind.CLAIM:
        if command.lease_until <= occurred_at:
            raise TransitionInvariantRejection(
                "lease_until must be after occurred_at"
            )
        if command.lease_until > job.deadline_at:
            raise TransitionInvariantRejection(
                "lease_until cannot exceed deadline_at"
            )
    elif kind in _ATTEMPT_OWNED_KINDS:
        if occurred_at >= job.lease_until:
            raise TransitionInvariantRejection(
                "occurred_at must precede lease_until"
            )
        if command.claim_token != job.claim_token:
            raise TransitionInvariantRejection(
                "claim token does not match the current lease"
            )
    if kind is JobTransitionKind.RENEW:
        if command.lease_owner != job.lease_owner:
            raise TransitionInvariantRejection(
                "lease owner does not match the current lease"
            )
        if command.lease_until <= job.lease_until:
            raise TransitionInvariantRejection(
                "lease_until must exceed the current lease"
            )
        if command.lease_until > job.deadline_at:
            raise TransitionInvariantRejection(
                "lease_until cannot exceed deadline_at"
            )
    if kind is JobTransitionKind.RECLAIM:
        # The lease must have expired: equality at the expiry is the
        # first reclaimable moment. (Because every lease ends at or
        # before the deadline, an occurrence at or after the deadline is
        # already rejected above, so the boundary order is total.)
        if occurred_at < job.lease_until:
            raise TransitionInvariantRejection(
                "reclaim requires occurred_at at or after lease_until"
            )
        # Recovery authority carries no prior-owner credential: the new
        # token must rotate away from the expired one (the owner may
        # stay the same logical worker).
        if command.claim_token == job.claim_token:
            raise TransitionInvariantRejection(
                "reclaim requires a claim token different from the expired lease"
            )
        if command.lease_until <= occurred_at:
            raise TransitionInvariantRejection(
                "lease_until must be after occurred_at"
            )
        if command.lease_until > job.deadline_at:
            raise TransitionInvariantRejection(
                "lease_until cannot exceed deadline_at"
            )

    if (
        kind in _TERMINAL_KINDS
        and job.started_at is not None
        and occurred_at < job.started_at
    ):
        raise TransitionInvariantRejection(
            "completed_at cannot precede started_at"
        )

    new_job = _build_result_job(job, command, result_status)
    return JobTransitionResult(
        job=new_job,
        kind=kind,
        prior_status=job.status,
        result_status=result_status,
        prior_attempt_count=job.attempt_count,
        result_attempt_count=new_job.attempt_count,
        idempotency_key=command.idempotency_key,
        occurred_at=occurred_at,
        output_ref=new_job.output_ref
        if kind in _EVIDENCE_OUTPUT_KINDS
        else None,
        output_hash=new_job.output_hash
        if kind in _EVIDENCE_OUTPUT_KINDS
        else None,
        error_classification=command.error_classification
        if kind in _EVIDENCE_ERROR_KINDS
        else None,
        runtime_ref=new_job.runtime_ref
        if kind is JobTransitionKind.START
        else None,
    )


def _build_result_job(
    job: DomainJob, command: JobTransition, result_status: JobStatus
) -> DomainJob:
    """Assemble the next immutable snapshot for one declared edge.

    Identity, job-level idempotency key, scheduled/deadline/created
    times, max attempts, and the input ref/hash pass through untouched;
    only the status, attempt counter, and status-gated evidence change,
    exactly as the kind's contract describes. The B1 constructor
    revalidates the result, so a wrong assembly fails closed.
    """

    kind = command.kind
    occurred_at = command.occurred_at
    if kind is JobTransitionKind.CLAIM:
        return replace(
            job,
            status=result_status,
            attempt_count=job.attempt_count + 1,
            lease_owner=command.lease_owner,
            claim_token=command.claim_token,
            lease_until=command.lease_until,
            started_at=None,
            completed_at=None,
            output_ref=None,
            output_hash=None,
            error_classification=None,
            runtime_ref=None,
        )
    if kind is JobTransitionKind.START:
        return replace(
            job,
            status=result_status,
            started_at=occurred_at,
            runtime_ref=(
                command.runtime_ref
                if command.runtime_ref is not None
                else job.runtime_ref
            ),
        )
    if kind is JobTransitionKind.RENEW:
        # The sole owner-authorized, owner-fenced lease-extension edge:
        # exactly the lease expiry moves, and the B1 constructor
        # revalidates the renewed triple.
        return replace(
            job,
            status=result_status,
            lease_until=command.lease_until,
        )
    if kind is JobTransitionKind.RECLAIM:
        # Recovery installs a fresh attempt exactly like a first claim:
        # the complete new lease triple replaces the expired one and
        # every trace of the prior attempt's evidence clears.
        return replace(
            job,
            status=result_status,
            attempt_count=job.attempt_count + 1,
            lease_owner=command.lease_owner,
            claim_token=command.claim_token,
            lease_until=command.lease_until,
            started_at=None,
            completed_at=None,
            output_ref=None,
            output_hash=None,
            error_classification=None,
            runtime_ref=None,
        )
    if kind is JobTransitionKind.REQUEUE:
        return replace(
            job,
            status=result_status,
            lease_owner=None,
            claim_token=None,
            lease_until=None,
            started_at=None,
            completed_at=None,
            output_ref=None,
            output_hash=None,
            error_classification=None,
            runtime_ref=None,
        )
    if kind is JobTransitionKind.COMPLETE:
        return replace(
            job,
            status=result_status,
            lease_owner=None,
            claim_token=None,
            lease_until=None,
            completed_at=occurred_at,
            output_ref=command.output_ref,
            output_hash=command.output_hash,
            error_classification=None,
        )
    if kind is JobTransitionKind.FAIL:
        return replace(
            job,
            status=result_status,
            lease_owner=None,
            claim_token=None,
            lease_until=None,
            completed_at=occurred_at,
            output_ref=command.output_ref,
            output_hash=command.output_hash,
            error_classification=command.error_classification,
        )
    # expire: no attempt-owner token, lease cleared, provenance kept.
    return replace(
        job,
        status=result_status,
        lease_owner=None,
        claim_token=None,
        lease_until=None,
        completed_at=occurred_at,
        output_ref=None,
        output_hash=None,
        error_classification=command.error_classification,
    )


def _validate_command_evidence(command: JobTransition) -> None:
    """Check the evidence shape one command kind may carry."""

    kind = command.kind
    name = kind.value
    carries_lease_evidence = (
        command.lease_owner is not None or command.lease_until is not None
    )
    if kind is JobTransitionKind.CLAIM:
        if (
            command.lease_owner is None
            or command.claim_token is None
            or command.lease_until is None
        ):
            raise ValueError(
                "claim requires lease_owner, claim_token, and lease_until"
            )
        if command.runtime_ref is not None:
            raise ValueError("claim cannot carry runtime_ref")
        if command.output_ref is not None:
            raise ValueError("claim cannot carry output evidence")
        if command.error_classification is not None:
            raise ValueError("claim cannot carry error evidence")
        return
    if kind is JobTransitionKind.RENEW:
        if (
            command.lease_owner is None
            or command.claim_token is None
            or command.lease_until is None
        ):
            raise ValueError(
                "renew requires lease_owner, claim_token, and lease_until"
            )
        if command.runtime_ref is not None:
            raise ValueError("renew cannot carry runtime_ref")
        if command.output_ref is not None:
            raise ValueError("renew cannot carry output evidence")
        if command.error_classification is not None:
            raise ValueError("renew cannot carry error evidence")
        return
    if kind is JobTransitionKind.RECLAIM:
        if (
            command.lease_owner is None
            or command.claim_token is None
            or command.lease_until is None
        ):
            raise ValueError(
                "reclaim requires lease_owner, claim_token, and lease_until"
            )
        if command.runtime_ref is not None:
            raise ValueError("reclaim cannot carry runtime_ref")
        if command.output_ref is not None:
            raise ValueError("reclaim cannot carry output evidence")
        if command.error_classification is not None:
            raise ValueError("reclaim cannot carry error evidence")
        return
    if kind is JobTransitionKind.EXPIRE:
        if command.claim_token is not None:
            raise ValueError("expire cannot carry a claim token")
        if carries_lease_evidence:
            raise ValueError("expire cannot carry lease evidence")
        if command.runtime_ref is not None:
            raise ValueError("expire cannot carry runtime_ref")
        if command.output_ref is not None:
            raise ValueError("expire cannot carry output evidence")
        if command.error_classification is None:
            raise ValueError("expire requires error evidence")
        if (
            command.error_classification.error_class
            is not ErrorClass.DEADLINE_EXPIRED
        ):
            raise ValueError("expire requires a DEADLINE_EXPIRED classification")
        return
    # start/requeue/complete/fail are attempt-owned commands; renew
    # and reclaim carried their full lease triples through their own
    # branches above.
    if command.claim_token is None:
        raise ValueError(f"{name} requires a claim token")
    if carries_lease_evidence:
        raise ValueError(f"{name} cannot carry lease evidence")
    if kind is JobTransitionKind.START:
        if command.output_ref is not None:
            raise ValueError("start cannot carry output evidence")
        if command.error_classification is not None:
            raise ValueError("start cannot carry error evidence")
        return
    if kind is JobTransitionKind.REQUEUE:
        if command.runtime_ref is not None:
            raise ValueError("requeue cannot carry runtime_ref")
        if command.output_ref is not None:
            raise ValueError("requeue cannot carry output evidence")
        # Optional error classification is audit evidence only.
        return
    if kind is JobTransitionKind.COMPLETE:
        if command.runtime_ref is not None:
            raise ValueError("complete cannot carry runtime_ref")
        if command.output_ref is None:
            raise ValueError("complete requires output evidence")
        if command.error_classification is not None:
            raise ValueError("complete cannot carry error evidence")
        return
    # fail
    if command.runtime_ref is not None:
        raise ValueError("fail cannot carry runtime_ref")
    if command.error_classification is None:
        raise ValueError("fail requires error evidence")


def _validate_result_occurrence(result: JobTransitionResult) -> None:
    """Prove every occurrence-time relation the result evidence carries.

    Mirrors the kernel's apply-time boundaries on direct construction,
    so a record that did not come from ``apply_job_transition`` still
    cannot claim occurrence-time evidence the kernel would have
    rejected: requeue's remaining-attempt budget, the
    created/scheduled floors, the hard deadline boundary (``expire``
    at or after it, every other kind strictly before it), the claim
    lease window (strictly after ``occurred_at``, within the
    deadline), ``renew``'s lease still live at the occurrence time and
    within the deadline (the prior lease it exceeded is proven by the
    event chain, not by this record), ``reclaim``'s fresh lease window
    (strictly after ``occurred_at``, within the deadline; the expired
    lease it recovers is likewise proven by the event chain, not by
    this record), ``start``'s exact ``started_at``
    binding plus a lease
    still live at the occurrence time, and the terminal kinds' exact
    ``completed_at`` binding (B1 already orders it after
    ``started_at``). Requeue binds no result timestamp field but still
    meets the common and deadline relations. Every message is fixed
    safe text; nothing from the record is echoed.
    """

    kind = result.kind
    job = result.job
    occurred_at = result.occurred_at

    if kind is JobTransitionKind.REQUEUE:
        if job.attempt_count >= job.max_attempts:
            raise TransitionInvariantRejection(
                "requeue requires attempt_count below max_attempts"
            )
    if occurred_at < job.created_at:
        raise TransitionInvariantRejection(
            "occurred_at cannot precede created_at"
        )
    if occurred_at < job.scheduled_at:
        raise TransitionInvariantRejection(
            "occurred_at cannot precede scheduled_at"
        )
    if kind is JobTransitionKind.EXPIRE:
        if occurred_at < job.deadline_at:
            raise TransitionInvariantRejection(
                "expire requires occurred_at at or after deadline_at"
            )
    elif occurred_at >= job.deadline_at:
        raise TransitionInvariantRejection(
            f"{kind.value} requires occurred_at before deadline_at"
        )
    if kind is JobTransitionKind.CLAIM:
        if job.lease_until <= occurred_at:
            raise TransitionInvariantRejection(
                "lease_until must be after occurred_at"
            )
        if job.lease_until > job.deadline_at:
            raise TransitionInvariantRejection(
                "lease_until cannot exceed deadline_at"
            )
    elif kind is JobTransitionKind.START:
        if job.started_at != occurred_at:
            raise TransitionInvariantRejection(
                "job started_at does not match occurred_at"
            )
        if job.lease_until <= occurred_at:
            raise TransitionInvariantRejection(
                "occurred_at must precede lease_until"
            )
    elif kind is JobTransitionKind.RENEW:
        if job.lease_until <= occurred_at:
            raise TransitionInvariantRejection(
                "occurred_at must precede lease_until"
            )
        if job.lease_until > job.deadline_at:
            raise TransitionInvariantRejection(
                "lease_until cannot exceed deadline_at"
            )
    elif kind is JobTransitionKind.RECLAIM:
        # The fresh lease window mirrors claim's; the expired lease it
        # recovers is prior-snapshot evidence the event chain proves,
        # not evidence this record carries.
        if job.lease_until <= occurred_at:
            raise TransitionInvariantRejection(
                "lease_until must be after occurred_at"
            )
        if job.lease_until > job.deadline_at:
            raise TransitionInvariantRejection(
                "lease_until cannot exceed deadline_at"
            )
    elif kind in _TERMINAL_KINDS and job.completed_at != occurred_at:
        raise TransitionInvariantRejection(
            "job completed_at does not match occurred_at"
        )


def _validate_result_evidence(result: JobTransitionResult) -> None:
    """Check the evidence shape one result kind may carry and prove.

    Beyond the record-level shape rules, the snapshot itself must
    carry only reachability evidence the declared edge can produce:
    claim, reclaim, and requeue clear snapshot runtime provenance,
    and renew and the terminal kinds preserve started provenance
    exactly as the declared prior status leaves it (``running``
    requires ``started_at`` while ``claimed``/``scheduled`` forbid
    it, and B1 already gates the non-terminal kinds' own start
    evidence; reclaim instead clears the prior attempt's start
    provenance from both sources, which B1's claimed-result shape
    already enforces).
    """

    kind = result.kind
    if kind is JobTransitionKind.CLAIM:
        if result.output_ref is not None:
            raise ValueError("claim cannot carry output evidence")
        if result.error_classification is not None:
            raise ValueError("claim cannot carry error evidence")
        if result.runtime_ref is not None:
            raise ValueError("claim cannot carry runtime_ref")
        if result.job.runtime_ref is not None:
            raise TransitionInvariantRejection(
                "claim must clear the snapshot runtime_ref"
            )
        return
    if kind is JobTransitionKind.START:
        if result.output_ref is not None:
            raise ValueError("start cannot carry output evidence")
        if result.error_classification is not None:
            raise ValueError("start cannot carry error evidence")
        if result.runtime_ref != result.job.runtime_ref:
            raise TransitionInvariantRejection(
                "result runtime evidence does not match the snapshot"
            )
        return
    if kind is JobTransitionKind.REQUEUE:
        if result.runtime_ref is not None:
            raise ValueError("requeue cannot carry runtime_ref")
        if result.output_ref is not None:
            raise ValueError("requeue cannot carry output evidence")
        if result.job.runtime_ref is not None:
            raise TransitionInvariantRejection(
                "requeue must clear the snapshot runtime_ref"
            )
        # Optional error classification stays audit evidence only: the
        # scheduled snapshot itself never carries it.
        return
    if kind is JobTransitionKind.RECLAIM:
        if result.output_ref is not None:
            raise ValueError("reclaim cannot carry output evidence")
        if result.error_classification is not None:
            raise ValueError("reclaim cannot carry error evidence")
        if result.runtime_ref is not None:
            raise ValueError("reclaim cannot carry runtime_ref")
        if result.job.runtime_ref is not None:
            raise TransitionInvariantRejection(
                "reclaim must clear the snapshot runtime_ref"
            )
        # Recovery clears the prior attempt's start provenance from
        # both sources, so the shared started-presence tail below does
        # not apply: B1 already forbids started_at on the claimed
        # result, whatever the declared prior status was.
        return
    if kind is JobTransitionKind.RENEW:
        if result.output_ref is not None:
            raise ValueError("renew cannot carry output evidence")
        if result.error_classification is not None:
            raise ValueError("renew cannot carry error evidence")
        if result.runtime_ref is not None:
            raise ValueError("renew cannot carry runtime_ref")
        # Renew changes exactly lease_until: the snapshot keeps the
        # started provenance the declared prior status leaves, proven
        # by the shared tail check below like the terminal kinds.
    elif kind is JobTransitionKind.COMPLETE:
        if result.runtime_ref is not None:
            raise ValueError("complete cannot carry runtime_ref")
        if result.output_ref is None:
            raise ValueError("complete requires output evidence")
        if result.error_classification is not None:
            raise ValueError("complete cannot carry error evidence")
    elif kind is JobTransitionKind.FAIL:
        if result.runtime_ref is not None:
            raise ValueError("fail cannot carry runtime_ref")
        if result.error_classification is None:
            raise ValueError("fail requires error evidence")
    elif kind is JobTransitionKind.EXPIRE:
        if result.runtime_ref is not None:
            raise ValueError("expire cannot carry runtime_ref")
        if result.output_ref is not None:
            raise ValueError("expire cannot carry output evidence")
        if result.error_classification is None:
            raise ValueError("expire requires error evidence")
        if (
            result.error_classification.error_class
            is not ErrorClass.DEADLINE_EXPIRED
        ):
            raise ValueError("expire requires a DEADLINE_EXPIRED classification")
    if (result.job.started_at is not None) is not (
        result.prior_status is JobStatus.RUNNING
    ):
        raise TransitionInvariantRejection(
            "job started_at presence does not match the declared prior status"
        )
    if (result.output_ref, result.output_hash) != (
        result.job.output_ref,
        result.job.output_hash,
    ):
        raise TransitionInvariantRejection(
            "result output evidence does not match the snapshot"
        )
    if result.error_classification != result.job.error_classification:
        raise TransitionInvariantRejection(
            "result error evidence does not match the snapshot"
        )


def _require_text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def _require_optional_text(name: str, value: str | None) -> None:
    if value is not None:
        _require_text(name, value)


def _require_utc(name: str, value: datetime) -> None:
    offset = value.utcoffset() if isinstance(value, datetime) else None
    if offset != timedelta(0):
        raise ValueError(f"{name} must be a UTC-aware datetime")


def _require_optional_utc(name: str, value: datetime | None) -> None:
    if value is not None:
        _require_utc(name, value)


def _require_hex64(name: str, value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")


def _require_optional_hex64(name: str, value: str | None) -> None:
    if value is not None:
        _require_hex64(name, value)


def _require_counter(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
