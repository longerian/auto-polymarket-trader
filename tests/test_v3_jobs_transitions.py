"""V3-02B2 (+ the V3-02C3a renew edge and the V3-02C3b reclaim edge):
pure DomainJob lifecycle transition kernel (trader/jobs/).

Coverage for the lifecycle half of V3-02B over the immutable B1
snapshots: the exact ``JobTransitionKind`` vocabulary
(claim/start/renew/reclaim/requeue/complete/fail/expire), the frozen/slots
``JobTransition`` command (kind, non-empty per-command
``idempotency_key`` distinct from ``JobIdentity.idempotency_key``, the
exact-current ``expected_attempt_count`` stale guard, UTC
``occurred_at``, and only the kind-specific lease/output/error/runtime
evidence), the frozen/slots ``JobTransitionResult`` evidence record
(new snapshot plus prior/result status and attempt count, command key,
occurrence time, and explicit output/error/runtime evidence), the one
pure ``apply_job_transition(job, command)``, and the typed secret-safe
rejections ``StaleAttemptRejection``/``IllegalEdgeRejection``/
``TransitionInvariantRejection``. ``JobTransitionResult`` is also
adversarially proven on direct construction: every forged
occurrence-time record — before ``created_at``/``scheduled_at``,
across the hard deadline boundary, outside the claim lease window,
with a ``started_at``/``completed_at`` that differs from the
occurrence time, with a start lease not live at the occurrence time,
or a requeue without a remaining attempt — and every forged
reachability record — a claim/requeue snapshot retaining the runtime
provenance those transformations clear, a terminal snapshot whose
``started_at`` presence contradicts the declared prior status, or a
declared claimed/running prior status at attempt zero (claim is the
sole initial entrance and increments the counter first, while reclaim
requires an already claim-reached source and increments itself) —
fails closed with the same fixed texts, while the exact equality
boundaries (at the floors, at the deadline, at both lease window
edges, at both terminal started-provenance directions, and at prior
attempt one) stay acceptable evidence.

The closed transition table is proven exhaustively: all fourteen declared
kind/source edges succeed while the remaining twenty-eight kind/status
pairs — including every same-state transition outside ``renew``'s two
owned-lease edges and ``reclaim``'s claimed-to-claimed recovery edge,
every reclaim source outside claimed/running, and every transition out
of ``completed``/``failed``/``expired`` — fail closed with
``IllegalEdgeRejection``. ``claim`` and ``reclaim`` are the two attempt
increments, each requiring an unconsumed attempt and a complete new
lease triple, and
exhaustion fails closed; a claimed/running source at attempt zero is
unreachable lifecycle evidence and fails closed on every declared
edge (after the stale and edge guards) while scheduled attempt zero
(claim and expire) and scheduled-after-requeue counts stay valid;
``start``/``renew``/``requeue``/``complete``/``fail``
are attempt-owned commands requiring the exact current claim token and
``occurred_at`` before ``lease_until``. ``renew`` (V3-02C3a) is the
sole owner-authorized, owner-fenced lease-extension edge: it carries the
complete current owner/token/expiry triple, requires the exact current
lease owner, ``occurred_at`` strictly before the current lease expiry
and the hard deadline, and a new ``lease_until`` strictly beyond the
current one and no later than the deadline — ``occurred_at`` equal to
either boundary rejects, a new lease equal to the current one rejects,
and a new lease exactly at the deadline is allowed — and success
changes exactly ``lease_until`` with no retry inference from any error
class or history. ``reclaim`` (V3-02C3b) is the sole expired-lease
recovery edge: it carries the complete new lease owner/token/until
triple and no prior-owner credential, requires the current
claimed/running snapshot's exact attempt count with an unconsumed
attempt, an occurrence at or after the expired ``lease_until`` and
strictly before the hard deadline, a new lease strictly after the
occurrence and no later than the deadline, and a rotated claim token
while the owner may stay the same logical worker — the equality
boundaries are exact (occurrence equal to the expired lease is
reclaimable, one microsecond before is not; occurrence equal to the
deadline is too late; a new lease equal to the occurrence rejects; a
new lease exactly at the deadline is allowed; an exhausted attempt
budget rejects) — and success returns the job to ``claimed`` with the
attempt counter incremented exactly once, the lease triple replaced,
and the prior attempt's ``started_at``/``runtime_ref`` evidence
cleared, with no output/error/completion evidence created and no
recovery ever selected from an error class or history. Timestamp
boundaries are
exhaustive including the exact equality cases: no transition before
``scheduled_at``/``created_at``, non-expire kinds strictly before
``deadline_at`` while ``expire`` requires ``occurred_at`` at or after
it, a new lease strictly after ``occurred_at`` and no later than
``deadline_at``, and completion never preceding a preserved
``started_at``. Error evidence stays descriptive (#120/#127/#131):
requeue's optional classification is audit evidence only and never a
current retry signal, ``REMOTE_STATE_UNKNOWN`` + ``SYSTEM`` has no
generic halt behavior, and no class/scope ever selects an edge,
sibling, lane, priority, or capacity action. The per-command
idempotency key is validated and carried with deterministic equality
but has no replay/dedup/CAS/persistence surface, and every rejection
message is fixed text that never echoes rejected values. The kernel
has no clock access and stays inside the stdlib-only ``trader.jobs``
boundary with no V2 production dependency.
"""

import ast
import dataclasses
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from enum import StrEnum
from pathlib import Path

import pytest

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    IllegalEdgeRejection,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    JobTransitionRejection,
    JobTransitionResult,
    StaleAttemptRejection,
    TransitionInvariantRejection,
    apply_job_transition,
)
from trader.jobs import job_transitions as transitions_module

CREATED = datetime(2026, 9, 5, 0, 0, tzinfo=UTC)
SCHEDULED_AT = datetime(2026, 9, 5, 1, 0, tzinfo=UTC)
RUNNING_STARTED = datetime(2026, 9, 5, 1, 45, tzinfo=UTC)
OCCURRED = datetime(2026, 9, 5, 2, 0, tzinfo=UTC)
LEASE_UNTIL = datetime(2026, 9, 5, 2, 30, tzinfo=UTC)
RENEWED_UNTIL = datetime(2026, 9, 5, 2, 45, tzinfo=UTC)
RECLAIMED_UNTIL = datetime(2026, 9, 5, 2, 45, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 5, 3, 0, tzinfo=UTC)
EXPIRED_AT = datetime(2026, 9, 5, 3, 30, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)

SHA_IN = "a" * 64
SHA_OUT = "b" * 64
SHA_PARTIAL = "c" * 64
INPUT_REF = "runs/run-1/research/candidate-1.json"
OUTPUT_REF = "runs/run-1/staging/candidate-1.out.json"
PARTIAL_REF = "runs/run-1/staging/candidate-1.partial.json"
RUNTIME_REF = "prefect-run-9d7f"
PRIOR_RUNTIME_REF = "prefect-run-0a2b"
LEASE_OWNER = "worker-t2-3"
CLAIM_TOKEN = "claim-4f2a1b"
FORGED_TOKEN = "claim-forged-e0f1"
NEW_LEASE_OWNER = "worker-base-7"
NEW_CLAIM_TOKEN = "claim-9e31d0"
RECLAIM_CLAIM_TOKEN = "claim-7c4e9a"

INVALID_OUTPUT_ERROR = ErrorClassification(
    error_class=ErrorClass.INVALID_OUTPUT, error_scope=ErrorScope.TASK
)
TRANSIENT_ERROR = ErrorClassification(
    error_class=ErrorClass.TRANSIENT, error_scope=ErrorScope.TASK
)
REMOTE_UNKNOWN_SYSTEM_ERROR = ErrorClassification(
    error_class=ErrorClass.REMOTE_STATE_UNKNOWN, error_scope=ErrorScope.SYSTEM
)
DEADLINE_ERROR = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)

COMMAND_FIELDS = (
    # Required command fields.
    "kind",
    "idempotency_key",
    "expected_attempt_count",
    "occurred_at",
    # Optional kind-specific evidence; absent means "not supplied".
    "lease_owner",
    "claim_token",
    "lease_until",
    "runtime_ref",
    "output_ref",
    "output_hash",
    "error_classification",
)
RESULT_FIELDS = (
    "job",
    "kind",
    "prior_status",
    "result_status",
    "prior_attempt_count",
    "result_attempt_count",
    "idempotency_key",
    "occurred_at",
    "output_ref",
    "output_hash",
    "error_classification",
    "runtime_ref",
)
KERNEL_CONTRACT_NAMES = frozenset(
    {
        "IllegalEdgeRejection",
        "JobTransition",
        "JobTransitionKind",
        "JobTransitionRejection",
        "JobTransitionResult",
        "StaleAttemptRejection",
        "TransitionInvariantRejection",
        "apply_job_transition",
    }
)

# The closed table: every declared (kind, source) -> result edge.
DECLARED_EDGES = {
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
ALL_KIND_STATUS_PAIRS = [
    (kind, status) for kind in JobTransitionKind for status in JobStatus
]
UNDECLARED_PAIRS = [
    pair for pair in ALL_KIND_STATUS_PAIRS if pair not in DECLARED_EDGES
]
# Claim and reclaim are the two attempt increments; every other
# declared edge preserves the attempt count.
NON_INCREMENTING_EDGES = [
    pair
    for pair in DECLARED_EDGES
    if pair[0]
    not in (JobTransitionKind.CLAIM, JobTransitionKind.RECLAIM)
]
# Every declared edge whose source status holds a consumed attempt:
# claim is the sole initial entrance to claimed/running (from
# scheduled, with no active lease) and increments first, while reclaim
# requires an already claim-reached source and increments again.
CLAIM_REACHED_EDGES = sorted(
    pair
    for pair in DECLARED_EDGES
    if pair[1] in (JobStatus.CLAIMED, JobStatus.RUNNING)
)
ATTEMPT_OWNED_KINDS = (
    JobTransitionKind.START,
    JobTransitionKind.RENEW,
    JobTransitionKind.REQUEUE,
    JobTransitionKind.COMPLETE,
    JobTransitionKind.FAIL,
)
TERMINAL_STATUSES = (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.EXPIRED)


class _NullOffsetTz(tzinfo):
    """A tzinfo whose utcoffset() is None: naive despite tzinfo."""

    def utcoffset(self, dt):
        return None

    def tzname(self, dt):
        return None

    def dst(self, dt):
        return None


def make_identity(**overrides) -> JobIdentity:
    values = {
        "job_id": "job-7c1d",
        "job_type": "t2.research",
        "subject_type": JobSubjectType.CANDIDATE,
        "subject_id": "candidate-9a",
        "idempotency_key": "t2.research:candidate-9a:run-1",
    }
    values.update(overrides)
    return JobIdentity(**values)


def _base_kwargs() -> dict:
    return {
        "identity": make_identity(),
        "scheduled_at": SCHEDULED_AT,
        "deadline_at": DEADLINE,
        "max_attempts": 3,
        "input_ref": INPUT_REF,
        "input_hash": SHA_IN,
        "created_at": CREATED,
    }


def scheduled_job(**overrides) -> DomainJob:
    kwargs = _base_kwargs()
    kwargs.update(status=JobStatus.SCHEDULED, attempt_count=0)
    kwargs.update(overrides)
    return DomainJob(**kwargs)


def claimed_job(**overrides) -> DomainJob:
    kwargs = _base_kwargs()
    kwargs.update(
        status=JobStatus.CLAIMED,
        attempt_count=1,
        lease_owner=LEASE_OWNER,
        claim_token=CLAIM_TOKEN,
        lease_until=LEASE_UNTIL,
    )
    kwargs.update(overrides)
    return DomainJob(**kwargs)


def running_job(**overrides) -> DomainJob:
    kwargs = _base_kwargs()
    kwargs.update(
        status=JobStatus.RUNNING,
        attempt_count=1,
        lease_owner=LEASE_OWNER,
        claim_token=CLAIM_TOKEN,
        lease_until=LEASE_UNTIL,
        started_at=RUNNING_STARTED,
    )
    kwargs.update(overrides)
    return DomainJob(**kwargs)


def completed_job(**overrides) -> DomainJob:
    kwargs = _base_kwargs()
    kwargs.update(
        status=JobStatus.COMPLETED,
        attempt_count=1,
        completed_at=OCCURRED,
        output_ref=OUTPUT_REF,
        output_hash=SHA_OUT,
    )
    kwargs.update(overrides)
    return DomainJob(**kwargs)


def failed_job(**overrides) -> DomainJob:
    kwargs = _base_kwargs()
    kwargs.update(
        status=JobStatus.FAILED,
        attempt_count=1,
        started_at=RUNNING_STARTED,
        completed_at=OCCURRED,
        error_classification=INVALID_OUTPUT_ERROR,
    )
    kwargs.update(overrides)
    return DomainJob(**kwargs)


def expired_job(**overrides) -> DomainJob:
    kwargs = _base_kwargs()
    kwargs.update(
        status=JobStatus.EXPIRED,
        attempt_count=1,
        started_at=RUNNING_STARTED,
        completed_at=OCCURRED,
        error_classification=DEADLINE_ERROR,
    )
    kwargs.update(overrides)
    return DomainJob(**kwargs)


STATUS_BUILDERS = {
    JobStatus.SCHEDULED: scheduled_job,
    JobStatus.CLAIMED: claimed_job,
    JobStatus.RUNNING: running_job,
    JobStatus.COMPLETED: completed_job,
    JobStatus.FAILED: failed_job,
    JobStatus.EXPIRED: expired_job,
}


def build_job(status: JobStatus, **overrides) -> DomainJob:
    return STATUS_BUILDERS[status](**overrides)


def claim_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    job = source if source is not None else scheduled_job()
    values = {
        "kind": JobTransitionKind.CLAIM,
        "idempotency_key": "cmd-claim-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": OCCURRED,
        "lease_owner": NEW_LEASE_OWNER,
        "claim_token": NEW_CLAIM_TOKEN,
        "lease_until": LEASE_UNTIL,
    }
    values.update(overrides)
    return JobTransition(**values)


def start_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    job = source if source is not None else claimed_job()
    values = {
        "kind": JobTransitionKind.START,
        "idempotency_key": "cmd-start-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": OCCURRED,
        "claim_token": CLAIM_TOKEN,
    }
    values.update(overrides)
    return JobTransition(**values)


def renew_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    # Renew carries the complete current owner/token/expiry triple plus
    # the strictly-greater new expiry.
    job = source if source is not None else claimed_job()
    values = {
        "kind": JobTransitionKind.RENEW,
        "idempotency_key": "cmd-renew-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": OCCURRED,
        "lease_owner": job.lease_owner if job.lease_owner is not None else LEASE_OWNER,
        "claim_token": job.claim_token if job.claim_token is not None else CLAIM_TOKEN,
        "lease_until": RENEWED_UNTIL,
    }
    values.update(overrides)
    return JobTransition(**values)


def reclaim_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    # Reclaim carries the complete NEW lease owner/token/until triple and
    # no prior-owner credential; the occurrence time defaults to the
    # exact expired-lease boundary, which is reclaimable.
    job = source if source is not None else claimed_job()
    expired_at = job.lease_until if job.lease_until is not None else LEASE_UNTIL
    values = {
        "kind": JobTransitionKind.RECLAIM,
        "idempotency_key": "cmd-reclaim-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": expired_at,
        "lease_owner": job.lease_owner if job.lease_owner is not None else LEASE_OWNER,
        "claim_token": RECLAIM_CLAIM_TOKEN,
        "lease_until": RECLAIMED_UNTIL,
    }
    values.update(overrides)
    return JobTransition(**values)


def requeue_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    job = source if source is not None else claimed_job()
    values = {
        "kind": JobTransitionKind.REQUEUE,
        "idempotency_key": "cmd-requeue-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": OCCURRED,
        "claim_token": CLAIM_TOKEN,
    }
    values.update(overrides)
    return JobTransition(**values)


def complete_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    job = source if source is not None else running_job()
    values = {
        "kind": JobTransitionKind.COMPLETE,
        "idempotency_key": "cmd-complete-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": OCCURRED,
        "claim_token": CLAIM_TOKEN,
        "output_ref": OUTPUT_REF,
        "output_hash": SHA_OUT,
    }
    values.update(overrides)
    return JobTransition(**values)


def fail_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    job = source if source is not None else running_job()
    values = {
        "kind": JobTransitionKind.FAIL,
        "idempotency_key": "cmd-fail-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": OCCURRED,
        "claim_token": CLAIM_TOKEN,
        "error_classification": INVALID_OUTPUT_ERROR,
    }
    values.update(overrides)
    return JobTransition(**values)


def expire_command(source: DomainJob | None = None, **overrides) -> JobTransition:
    job = source if source is not None else scheduled_job()
    values = {
        "kind": JobTransitionKind.EXPIRE,
        "idempotency_key": "cmd-expire-0001",
        "expected_attempt_count": job.attempt_count,
        "occurred_at": EXPIRED_AT,
        "error_classification": DEADLINE_ERROR,
    }
    values.update(overrides)
    return JobTransition(**values)


COMMAND_BUILDERS = {
    JobTransitionKind.CLAIM: claim_command,
    JobTransitionKind.START: start_command,
    JobTransitionKind.RENEW: renew_command,
    JobTransitionKind.RECLAIM: reclaim_command,
    JobTransitionKind.REQUEUE: requeue_command,
    JobTransitionKind.COMPLETE: complete_command,
    JobTransitionKind.FAIL: fail_command,
    JobTransitionKind.EXPIRE: expire_command,
}


def command_for(kind: JobTransitionKind, source: DomainJob) -> JobTransition:
    return COMMAND_BUILDERS[kind](source)


def apply_edge(kind: JobTransitionKind, source: DomainJob) -> JobTransitionResult:
    return apply_job_transition(source, command_for(kind, source))


def result_kwargs(result: JobTransitionResult) -> dict:
    return {
        "job": result.job,
        "kind": result.kind,
        "prior_status": result.prior_status,
        "result_status": result.result_status,
        "prior_attempt_count": result.prior_attempt_count,
        "result_attempt_count": result.result_attempt_count,
        "idempotency_key": result.idempotency_key,
        "occurred_at": result.occurred_at,
        "output_ref": result.output_ref,
        "output_hash": result.output_hash,
        "error_classification": result.error_classification,
        "runtime_ref": result.runtime_ref,
    }


# --- vocabularies and module surface -----------------------------------------


def test_transition_kind_vocabulary_is_exact():
    assert issubclass(JobTransitionKind, StrEnum)
    assert [member.value for member in JobTransitionKind] == [
        "claim",
        "start",
        "renew",
        "reclaim",
        "requeue",
        "complete",
        "fail",
        "expire",
    ]
    assert len(JobTransitionKind) == 8
    assert {name for name in vars(JobTransitionKind) if not name.startswith("_")} == {
        "CLAIM",
        "START",
        "RENEW",
        "RECLAIM",
        "REQUEUE",
        "COMPLETE",
        "FAIL",
        "EXPIRE",
    }


def test_module_defines_exactly_the_kernel_contracts():
    defined = {
        name
        for name, obj in vars(transitions_module).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None) == "trader.jobs.job_transitions"
    }

    assert defined == KERNEL_CONTRACT_NAMES


def test_package_binds_the_kernel_contracts_to_their_module():
    import trader.jobs

    for name in KERNEL_CONTRACT_NAMES:
        assert getattr(trader.jobs, name) is getattr(transitions_module, name)
    assert set(KERNEL_CONTRACT_NAMES) <= set(trader.jobs.__all__)


# --- frozen/slots shapes ------------------------------------------------------


def test_command_is_frozen_slots_with_exactly_the_architecture_fields():
    assert JobTransition.__dataclass_params__.frozen is True
    assert JobTransition.__slots__ == COMMAND_FIELDS
    assert [field.name for field in dataclasses.fields(JobTransition)] == list(
        COMMAND_FIELDS
    )
    for field in dataclasses.fields(JobTransition)[:4]:
        assert field.default is dataclasses.MISSING, field.name
        assert field.default_factory is dataclasses.MISSING, field.name
    for field in dataclasses.fields(JobTransition)[4:]:
        assert field.default is None, field.name
        assert field.default_factory is dataclasses.MISSING, field.name

    command = claim_command()
    with pytest.raises(dataclasses.FrozenInstanceError):
        command.kind = JobTransitionKind.FAIL
    with pytest.raises((AttributeError, TypeError)):
        command.extra = "must not be attachable"
    with pytest.raises(TypeError, match="missing 4 required positional"):
        JobTransition()


def test_result_is_frozen_slots_with_exactly_the_architecture_fields():
    assert JobTransitionResult.__dataclass_params__.frozen is True
    assert JobTransitionResult.__slots__ == RESULT_FIELDS
    assert [field.name for field in dataclasses.fields(JobTransitionResult)] == list(
        RESULT_FIELDS
    )
    for field in dataclasses.fields(JobTransitionResult)[:8]:
        assert field.default is dataclasses.MISSING, field.name
        assert field.default_factory is dataclasses.MISSING, field.name
    for field in dataclasses.fields(JobTransitionResult)[8:]:
        assert field.default is None, field.name
        assert field.default_factory is dataclasses.MISSING, field.name

    result = apply_edge(JobTransitionKind.CLAIM, scheduled_job())
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.result_status = JobStatus.FAILED
    with pytest.raises((AttributeError, TypeError)):
        result.extra = "must not be attachable"
    with pytest.raises(TypeError, match="missing 8 required positional"):
        JobTransitionResult()


def test_result_round_trips_with_equality_and_hash():
    result = apply_edge(JobTransitionKind.COMPLETE, running_job())
    rebuilt = JobTransitionResult(**result_kwargs(result))

    assert rebuilt == result
    assert hash(rebuilt) == hash(result)


# --- strict command validation ------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "claim",
        "CLAIM",
        "Claim",
        "",
        None,
        True,
        1,
        b"claim",
        JobStatus.CLAIMED,
        ErrorClass.TRANSIENT,
        JobTransitionKind,
    ],
)
def test_command_rejects_non_member_kind(value):
    with pytest.raises(ValueError) as excinfo:
        claim_command(kind=value)

    assert str(excinfo.value) == "kind must be a JobTransitionKind member"


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("", "empty"),
        ("   \t ", "whitespace only"),
        (None, "none"),
        (7, "int"),
        (True, "bool"),
        (3.5, "float"),
        (["key"], "list"),
        (b"key", "bytes"),
    ],
)
def test_command_idempotency_key_requires_non_empty_text(value, why):
    with pytest.raises(ValueError) as excinfo:
        claim_command(idempotency_key=value)

    assert str(excinfo.value) == "idempotency_key must be non-empty text"


@pytest.mark.parametrize("value", [True, False, 1.0, "1", None, [0], 0.5])
def test_command_expected_attempt_count_rejects_non_int_values(value):
    with pytest.raises(ValueError) as excinfo:
        claim_command(expected_attempt_count=value)

    assert str(excinfo.value) == "expected_attempt_count must be an integer"


def test_command_expected_attempt_count_rejects_negative_values():
    with pytest.raises(ValueError) as excinfo:
        claim_command(expected_attempt_count=-1)

    assert str(excinfo.value) == "expected_attempt_count cannot be negative"


BAD_DATETIMES = [
    pytest.param(datetime(2026, 9, 5, 2, 0), id="naive"),
    pytest.param(
        datetime(2026, 9, 5, 2, 0, tzinfo=timezone(timedelta(hours=8))),
        id="utc-plus-8",
    ),
    pytest.param(
        datetime(2026, 9, 5, 2, 0, tzinfo=timezone(timedelta(hours=-5))),
        id="utc-minus-5",
    ),
    pytest.param(datetime(2026, 9, 5, 2, 0, tzinfo=_NullOffsetTz()), id="null-tz"),
    pytest.param("2026-09-05T02:00:00+00:00", id="text"),
    pytest.param(1791000000, id="int"),
    pytest.param(True, id="bool"),
    pytest.param(date(2026, 9, 5), id="date-not-datetime"),
]


@pytest.mark.parametrize("value", BAD_DATETIMES)
def test_command_occurred_at_requires_a_utc_datetime(value):
    with pytest.raises(ValueError) as excinfo:
        claim_command(occurred_at=value)

    assert str(excinfo.value) == "occurred_at must be a UTC-aware datetime"


def test_command_lease_until_requires_a_utc_datetime_when_present():
    with pytest.raises(ValueError) as excinfo:
        claim_command(lease_until=OCCURRED.replace(tzinfo=None))

    assert str(excinfo.value) == "lease_until must be a UTC-aware datetime"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lease_owner", 12),
        ("lease_owner", True),
        ("claim_token", 12),
        ("runtime_ref", 12),
        ("output_ref", 12),
    ],
)
def test_command_optional_text_fields_require_non_empty_text(field, value):
    with pytest.raises(ValueError) as excinfo:
        fail_command(**{field: value})

    assert str(excinfo.value) == f"{field} must be non-empty text"


def test_command_output_hash_must_be_a_lowercase_sha256_digest():
    with pytest.raises(ValueError) as excinfo:
        complete_command(output_hash="B" * 64)

    assert str(excinfo.value) == "output_hash must be a lowercase SHA-256 hex digest"


@pytest.mark.parametrize(
    "value",
    [("transient", "task"), "transient", ErrorClass.TRANSIENT, None.__class__, 5],
)
def test_command_error_evidence_must_be_an_error_classification(value):
    with pytest.raises(ValueError) as excinfo:
        fail_command(error_classification=value)

    assert str(excinfo.value) == "error_classification must be an ErrorClassification"


@pytest.mark.parametrize(
    "overrides",
    [
        {"output_ref": PARTIAL_REF, "output_hash": None},
        {"output_ref": None, "output_hash": SHA_PARTIAL},
    ],
)
def test_command_output_fields_must_be_paired(overrides):
    with pytest.raises(ValueError) as excinfo:
        fail_command(**overrides)

    assert str(excinfo.value) == (
        "output_ref and output_hash must be either both present or both absent"
    )


# --- kind-specific command evidence shaping -----------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {"lease_owner": None},
            "claim requires lease_owner, claim_token, and lease_until",
        ),
        (
            {"claim_token": None},
            "claim requires lease_owner, claim_token, and lease_until",
        ),
        (
            {"lease_until": None},
            "claim requires lease_owner, claim_token, and lease_until",
        ),
        ({"runtime_ref": RUNTIME_REF}, "claim cannot carry runtime_ref"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
            "claim cannot carry output evidence",
        ),
        (
            {"error_classification": TRANSIENT_ERROR},
            "claim cannot carry error evidence",
        ),
    ],
)
def test_claim_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        claim_command(**overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"claim_token": None}, "start requires a claim token"),
        ({"lease_owner": LEASE_OWNER}, "start cannot carry lease evidence"),
        ({"lease_until": LEASE_UNTIL}, "start cannot carry lease evidence"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
            "start cannot carry output evidence",
        ),
        (
            {"error_classification": TRANSIENT_ERROR},
            "start cannot carry error evidence",
        ),
    ],
)
def test_start_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        start_command(**overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {"lease_owner": None},
            "renew requires lease_owner, claim_token, and lease_until",
        ),
        (
            {"claim_token": None},
            "renew requires lease_owner, claim_token, and lease_until",
        ),
        (
            {"lease_until": None},
            "renew requires lease_owner, claim_token, and lease_until",
        ),
        ({"runtime_ref": RUNTIME_REF}, "renew cannot carry runtime_ref"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
            "renew cannot carry output evidence",
        ),
        (
            {"error_classification": TRANSIENT_ERROR},
            "renew cannot carry error evidence",
        ),
    ],
)
def test_renew_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        renew_command(**overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {"lease_owner": None},
            "reclaim requires lease_owner, claim_token, and lease_until",
        ),
        (
            {"claim_token": None},
            "reclaim requires lease_owner, claim_token, and lease_until",
        ),
        (
            {"lease_until": None},
            "reclaim requires lease_owner, claim_token, and lease_until",
        ),
        ({"runtime_ref": RUNTIME_REF}, "reclaim cannot carry runtime_ref"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
            "reclaim cannot carry output evidence",
        ),
        (
            {"error_classification": TRANSIENT_ERROR},
            "reclaim cannot carry error evidence",
        ),
    ],
)
def test_reclaim_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        reclaim_command(**overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"claim_token": None}, "requeue requires a claim token"),
        ({"lease_owner": LEASE_OWNER}, "requeue cannot carry lease evidence"),
        ({"lease_until": LEASE_UNTIL}, "requeue cannot carry lease evidence"),
        ({"runtime_ref": RUNTIME_REF}, "requeue cannot carry runtime_ref"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
            "requeue cannot carry output evidence",
        ),
    ],
)
def test_requeue_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        requeue_command(**overrides)

    assert str(excinfo.value) == message


def test_requeue_command_may_carry_audit_error_evidence():
    command = requeue_command(error_classification=TRANSIENT_ERROR)

    assert command.error_classification is TRANSIENT_ERROR


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"claim_token": None}, "complete requires a claim token"),
        ({"lease_owner": LEASE_OWNER}, "complete cannot carry lease evidence"),
        ({"lease_until": LEASE_UNTIL}, "complete cannot carry lease evidence"),
        ({"runtime_ref": RUNTIME_REF}, "complete cannot carry runtime_ref"),
        (
            {"output_ref": None, "output_hash": None},
            "complete requires output evidence",
        ),
        (
            {"error_classification": TRANSIENT_ERROR},
            "complete cannot carry error evidence",
        ),
    ],
)
def test_complete_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        complete_command(**overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"claim_token": None}, "fail requires a claim token"),
        ({"lease_owner": LEASE_OWNER}, "fail cannot carry lease evidence"),
        ({"lease_until": LEASE_UNTIL}, "fail cannot carry lease evidence"),
        ({"runtime_ref": RUNTIME_REF}, "fail cannot carry runtime_ref"),
        ({"error_classification": None}, "fail requires error evidence"),
    ],
)
def test_fail_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        fail_command(**overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"claim_token": CLAIM_TOKEN}, "expire cannot carry a claim token"),
        ({"lease_owner": LEASE_OWNER}, "expire cannot carry lease evidence"),
        ({"lease_until": LEASE_UNTIL}, "expire cannot carry lease evidence"),
        ({"runtime_ref": RUNTIME_REF}, "expire cannot carry runtime_ref"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
            "expire cannot carry output evidence",
        ),
        ({"error_classification": None}, "expire requires error evidence"),
        (
            {"error_classification": TRANSIENT_ERROR},
            "expire requires a DEADLINE_EXPIRED classification",
        ),
        (
            {"error_classification": INVALID_OUTPUT_ERROR},
            "expire requires a DEADLINE_EXPIRED classification",
        ),
    ],
)
def test_expire_command_evidence_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        expire_command(**overrides)

    assert str(excinfo.value) == message


# --- strict result validation -------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"job": "not-a-job"}, "job must be a DomainJob"),
        ({"kind": "claim"}, "kind must be a JobTransitionKind member"),
        ({"prior_status": "scheduled"}, "prior_status must be a JobStatus member"),
        ({"result_status": "claimed"}, "result_status must be a JobStatus member"),
        ({"prior_attempt_count": True}, "prior_attempt_count must be an integer"),
        ({"result_attempt_count": 1.0}, "result_attempt_count must be an integer"),
        ({"prior_attempt_count": -1}, "prior_attempt_count cannot be negative"),
        ({"result_attempt_count": -1}, "result_attempt_count cannot be negative"),
        ({"idempotency_key": "  "}, "idempotency_key must be non-empty text"),
        (
            {"occurred_at": OCCURRED.replace(tzinfo=None)},
            "occurred_at must be a UTC-aware datetime",
        ),
        (
            {"output_ref": PARTIAL_REF, "output_hash": None},
            "output_ref and output_hash must be either both present or both absent",
        ),
    ],
)
def test_result_rejects_malformed_fields(overrides, message):
    result = apply_edge(JobTransitionKind.COMPLETE, running_job())
    values = result_kwargs(result)
    values.update(overrides)

    with pytest.raises(ValueError) as excinfo:
        JobTransitionResult(**values)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("kind", "prior_status", "result_status"),
    [
        (JobTransitionKind.CLAIM, JobStatus.RUNNING, JobStatus.CLAIMED),
        (JobTransitionKind.START, JobStatus.SCHEDULED, JobStatus.RUNNING),
        (JobTransitionKind.REQUEUE, JobStatus.COMPLETED, JobStatus.SCHEDULED),
        (JobTransitionKind.COMPLETE, JobStatus.CLAIMED, JobStatus.COMPLETED),
        (JobTransitionKind.FAIL, JobStatus.FAILED, JobStatus.FAILED),
        (JobTransitionKind.EXPIRE, JobStatus.EXPIRED, JobStatus.EXPIRED),
        (JobTransitionKind.CLAIM, JobStatus.COMPLETED, JobStatus.FAILED),
        (JobTransitionKind.REQUEUE, JobStatus.SCHEDULED, JobStatus.SCHEDULED),
        (JobTransitionKind.RENEW, JobStatus.SCHEDULED, JobStatus.CLAIMED),
        # Reclaim's sources outside claimed/running are undeclared pairs;
        # a wrong result on the declared running source is a forged
        # declared-edge record instead (proven below).
        (JobTransitionKind.RECLAIM, JobStatus.SCHEDULED, JobStatus.CLAIMED),
    ],
)
def test_result_rejects_undeclared_edges(kind, prior_status, result_status):
    # The job snapshot content is irrelevant to the edge proof; any
    # valid snapshot lets the constructor reach the table check.
    values = {
        "job": scheduled_job(),
        "kind": kind,
        "prior_status": prior_status,
        "result_status": result_status,
        "prior_attempt_count": 0,
        "result_attempt_count": 0,
        "idempotency_key": "cmd-forged-0000",
        "occurred_at": OCCURRED,
    }

    with pytest.raises(IllegalEdgeRejection) as excinfo:
        JobTransitionResult(**values)

    assert str(excinfo.value) == (
        f"{kind.value} cannot transition from {prior_status.value}"
    )


def test_result_rejects_result_status_that_disagrees_with_the_table():
    values = {
        "job": claimed_job(claim_token=NEW_CLAIM_TOKEN, lease_owner=NEW_LEASE_OWNER),
        "kind": JobTransitionKind.CLAIM,
        "prior_status": JobStatus.SCHEDULED,
        "result_status": JobStatus.FAILED,
        "prior_attempt_count": 0,
        "result_attempt_count": 1,
        "idempotency_key": "cmd-forged-0000",
        "occurred_at": OCCURRED,
    }

    with pytest.raises(IllegalEdgeRejection) as excinfo:
        JobTransitionResult(**values)

    assert str(excinfo.value) == (
        "result_status does not match the declared transition"
    )

    # Reclaim's running edge returns to claimed only: a running result
    # on the declared source is a forged declared-edge record with the
    # same fixed text, not an undeclared kind/status pair.
    reclaimed = {
        "job": scheduled_job(),
        "kind": JobTransitionKind.RECLAIM,
        "prior_status": JobStatus.RUNNING,
        "result_status": JobStatus.RUNNING,
        "prior_attempt_count": 1,
        "result_attempt_count": 2,
        "idempotency_key": "cmd-forged-0000",
        "occurred_at": OCCURRED,
    }
    with pytest.raises(IllegalEdgeRejection) as excinfo:
        JobTransitionResult(**reclaimed)

    assert str(excinfo.value) == (
        "result_status does not match the declared transition"
    )


@pytest.mark.parametrize(
    ("kind", "prior", "prior_count", "result_count"),
    [
        (JobTransitionKind.CLAIM, JobStatus.SCHEDULED, 0, 0),
        (JobTransitionKind.CLAIM, JobStatus.SCHEDULED, 0, 2),
        (JobTransitionKind.START, JobStatus.CLAIMED, 1, 0),
        (JobTransitionKind.START, JobStatus.CLAIMED, 1, 2),
    ],
)
def test_result_rejects_attempt_count_inconsistencies(
    kind, prior, prior_count, result_count
):
    values = {
        "job": build_job(DECLARED_EDGES[(kind, prior)]),
        "kind": kind,
        "prior_status": prior,
        "result_status": DECLARED_EDGES[(kind, prior)],
        "prior_attempt_count": prior_count,
        "result_attempt_count": result_count,
        "idempotency_key": "cmd-forged-0000",
        "occurred_at": OCCURRED,
    }

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        JobTransitionResult(**values)

    assert str(excinfo.value) == (
        "result_attempt_count does not match the transition kind"
    )


def test_result_rejects_snapshot_status_and_count_mismatches():
    wrong_status = {
        "job": running_job(),
        "kind": JobTransitionKind.CLAIM,
        "prior_status": JobStatus.SCHEDULED,
        "result_status": JobStatus.CLAIMED,
        "prior_attempt_count": 0,
        "result_attempt_count": 1,
        "idempotency_key": "cmd-forged-0000",
        "occurred_at": OCCURRED,
    }
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        JobTransitionResult(**wrong_status)
    assert str(excinfo.value) == "job status does not match result_status"

    wrong_count = {
        "job": claimed_job(attempt_count=2),
        "kind": JobTransitionKind.CLAIM,
        "prior_status": JobStatus.SCHEDULED,
        "result_status": JobStatus.CLAIMED,
        "prior_attempt_count": 0,
        "result_attempt_count": 1,
        "idempotency_key": "cmd-forged-0000",
        "occurred_at": OCCURRED,
    }
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        JobTransitionResult(**wrong_count)
    assert str(excinfo.value) == (
        "job attempt_count does not match result_attempt_count"
    )


@pytest.mark.parametrize(
    ("kind", "overrides", "message"),
    [
        (
            JobTransitionKind.CLAIM,
            {"error_classification": TRANSIENT_ERROR},
            "claim cannot carry error evidence",
        ),
        (
            JobTransitionKind.CLAIM,
            {"runtime_ref": RUNTIME_REF},
            "claim cannot carry runtime_ref",
        ),
        (
            JobTransitionKind.START,
            {"error_classification": TRANSIENT_ERROR},
            "start cannot carry error evidence",
        ),
        (
            JobTransitionKind.RENEW,
            {"error_classification": TRANSIENT_ERROR},
            "renew cannot carry error evidence",
        ),
        (
            JobTransitionKind.RENEW,
            {"runtime_ref": RUNTIME_REF},
            "renew cannot carry runtime_ref",
        ),
        (
            JobTransitionKind.RECLAIM,
            {"error_classification": TRANSIENT_ERROR},
            "reclaim cannot carry error evidence",
        ),
        (
            JobTransitionKind.RECLAIM,
            {"runtime_ref": RUNTIME_REF},
            "reclaim cannot carry runtime_ref",
        ),
        (
            JobTransitionKind.REQUEUE,
            {"runtime_ref": RUNTIME_REF},
            "requeue cannot carry runtime_ref",
        ),
        (
            JobTransitionKind.COMPLETE,
            {"output_ref": None, "output_hash": None},
            "complete requires output evidence",
        ),
        (
            JobTransitionKind.COMPLETE,
            {"error_classification": TRANSIENT_ERROR},
            "complete cannot carry error evidence",
        ),
        (
            JobTransitionKind.FAIL,
            {"error_classification": None},
            "fail requires error evidence",
        ),
        (
            JobTransitionKind.FAIL,
            {"runtime_ref": RUNTIME_REF},
            "fail cannot carry runtime_ref",
        ),
        (
            JobTransitionKind.EXPIRE,
            {"runtime_ref": RUNTIME_REF},
            "expire cannot carry runtime_ref",
        ),
        (
            JobTransitionKind.EXPIRE,
            {"error_classification": TRANSIENT_ERROR},
            "expire requires a DEADLINE_EXPIRED classification",
        ),
    ],
)
def test_result_rejects_wrong_evidence_shapes(kind, overrides, message):
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    result = apply_edge(kind, build_job(source_status))
    values = result_kwargs(result)
    values.update(overrides)

    with pytest.raises(ValueError) as excinfo:
        JobTransitionResult(**values)

    assert str(excinfo.value) == message


def test_result_rejects_evidence_that_disagrees_with_the_snapshot():
    completed = apply_edge(JobTransitionKind.COMPLETE, running_job())
    wrong_output = result_kwargs(completed)
    wrong_output["output_ref"] = PARTIAL_REF
    wrong_output["output_hash"] = SHA_PARTIAL
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        JobTransitionResult(**wrong_output)
    assert str(excinfo.value) == (
        "result output evidence does not match the snapshot"
    )

    failed = apply_edge(JobTransitionKind.FAIL, running_job())
    wrong_error = result_kwargs(failed)
    wrong_error["error_classification"] = TRANSIENT_ERROR
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        JobTransitionResult(**wrong_error)
    assert str(excinfo.value) == (
        "result error evidence does not match the snapshot"
    )

    started = apply_edge(JobTransitionKind.START, claimed_job())
    wrong_runtime = result_kwargs(started)
    wrong_runtime["runtime_ref"] = RUNTIME_REF
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        JobTransitionResult(**wrong_runtime)
    assert str(excinfo.value) == (
        "result runtime evidence does not match the snapshot"
    )


# --- result occurrence-time evidence (direct construction) ---------------------


def rebuild_result(
    result: JobTransitionResult, **overrides
) -> JobTransitionResult:
    """Directly construct a result record from a genuine one."""

    values = result_kwargs(result)
    values.update(overrides)
    return JobTransitionResult(**values)


def direct_result(
    kind: JobTransitionKind,
    prior_status: JobStatus,
    snapshot: DomainJob,
    occurred_at: datetime,
    **overrides,
) -> JobTransitionResult:
    """Directly construct one declared edge's record, adversary-style.

    Kind-required evidence is supplied by the caller via
    ``overrides``; the snapshot's attempt count is the result count
    and the prior count follows the kind.
    """

    values = {
        "job": snapshot,
        "kind": kind,
        "prior_status": prior_status,
        "result_status": DECLARED_EDGES[(kind, prior_status)],
        "prior_attempt_count": snapshot.attempt_count
        - (
            1
            if kind
            in (JobTransitionKind.CLAIM, JobTransitionKind.RECLAIM)
            else 0
        ),
        "result_attempt_count": snapshot.attempt_count,
        "idempotency_key": "cmd-direct-0000",
        "occurred_at": occurred_at,
    }
    values.update(overrides)
    return JobTransitionResult(**values)


def test_result_rejects_occurred_at_preceding_created_or_scheduled():
    result = apply_edge(JobTransitionKind.CLAIM, scheduled_job())

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(result, occurred_at=CREATED - MICROSECOND)
    assert str(excinfo.value) == "occurred_at cannot precede created_at"

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(result, occurred_at=SCHEDULED_AT - MICROSECOND)
    assert str(excinfo.value) == "occurred_at cannot precede scheduled_at"

    # Equality at either floor is legal occurrence evidence.
    at_scheduled = rebuild_result(result, occurred_at=SCHEDULED_AT)
    assert at_scheduled.occurred_at == SCHEDULED_AT
    from_created = apply_job_transition(
        scheduled_job(scheduled_at=CREATED),
        claim_command(occurred_at=CREATED),
    )
    assert rebuild_result(from_created).occurred_at == CREATED


@pytest.mark.parametrize("kind", list(JobTransitionKind))
def test_result_rejects_deadline_boundary_violations_for_every_kind(kind):
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    result = apply_edge(kind, build_job(source_status))
    if kind is JobTransitionKind.EXPIRE:
        with pytest.raises(TransitionInvariantRejection) as excinfo:
            rebuild_result(result, occurred_at=DEADLINE - MICROSECOND)
        assert str(excinfo.value) == (
            "expire requires occurred_at at or after deadline_at"
        )
        return
    for forged in (DEADLINE, DEADLINE + MICROSECOND):
        with pytest.raises(TransitionInvariantRejection) as excinfo:
            rebuild_result(result, occurred_at=forged)
        assert str(excinfo.value) == (
            f"{kind.value} requires occurred_at before deadline_at"
        )


@pytest.mark.parametrize(
    ("kind", "prior_status", "occurred_at", "snapshot", "evidence"),
    [
        (
            JobTransitionKind.CLAIM,
            JobStatus.SCHEDULED,
            DEADLINE - MICROSECOND,
            claimed_job(lease_until=DEADLINE),
            {},
        ),
        (
            JobTransitionKind.START,
            JobStatus.CLAIMED,
            DEADLINE - MICROSECOND,
            running_job(
                started_at=DEADLINE - MICROSECOND, lease_until=DEADLINE
            ),
            {},
        ),
        (
            JobTransitionKind.REQUEUE,
            JobStatus.CLAIMED,
            DEADLINE - MICROSECOND,
            scheduled_job(attempt_count=1),
            {},
        ),
        (
            JobTransitionKind.RENEW,
            JobStatus.CLAIMED,
            DEADLINE - MICROSECOND,
            claimed_job(lease_until=DEADLINE),
            {},
        ),
        (
            JobTransitionKind.RECLAIM,
            JobStatus.CLAIMED,
            DEADLINE - MICROSECOND,
            claimed_job(
                attempt_count=2,
                claim_token=RECLAIM_CLAIM_TOKEN,
                lease_until=DEADLINE,
            ),
            {},
        ),
        (
            JobTransitionKind.COMPLETE,
            JobStatus.RUNNING,
            DEADLINE - MICROSECOND,
            completed_job(
                completed_at=DEADLINE - MICROSECOND, started_at=RUNNING_STARTED
            ),
            {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
        ),
        (
            JobTransitionKind.FAIL,
            JobStatus.RUNNING,
            DEADLINE - MICROSECOND,
            failed_job(completed_at=DEADLINE - MICROSECOND),
            {"error_classification": INVALID_OUTPUT_ERROR},
        ),
        (
            JobTransitionKind.EXPIRE,
            JobStatus.RUNNING,
            DEADLINE,
            expired_job(completed_at=DEADLINE),
            {"error_classification": DEADLINE_ERROR},
        ),
    ],
    ids=["claim", "start", "requeue", "renew", "reclaim", "complete", "fail", "expire"],
)
def test_result_accepts_the_exact_deadline_boundary(
    kind, prior_status, occurred_at, snapshot, evidence
):
    result = direct_result(kind, prior_status, snapshot, occurred_at, **evidence)

    assert result.occurred_at == occurred_at
    assert result.result_status is DECLARED_EDGES[(kind, prior_status)]


def test_result_rejects_claim_lease_outside_the_window():
    result = apply_edge(JobTransitionKind.CLAIM, scheduled_job())

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(result, job=claimed_job(lease_until=OCCURRED))
    assert str(excinfo.value) == "lease_until must be after occurred_at"

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(
            result, job=claimed_job(lease_until=DEADLINE + MICROSECOND)
        )
    assert str(excinfo.value) == "lease_until cannot exceed deadline_at"

    just_after = rebuild_result(
        result, job=claimed_job(lease_until=OCCURRED + MICROSECOND)
    )
    assert just_after.job.lease_until == OCCURRED + MICROSECOND
    at_deadline = rebuild_result(result, job=claimed_job(lease_until=DEADLINE))
    assert at_deadline.job.lease_until == DEADLINE


def test_result_rejects_start_started_at_that_differs_from_occurrence():
    result = apply_edge(JobTransitionKind.START, claimed_job())

    for forged in (OCCURRED + MICROSECOND, OCCURRED - MICROSECOND):
        with pytest.raises(TransitionInvariantRejection) as excinfo:
            rebuild_result(result, occurred_at=forged)
        assert str(excinfo.value) == "job started_at does not match occurred_at"

    # The binding is exact equality, not an ordering: any occurrence
    # time equal to the snapshot's started_at is legal evidence.
    rebound = rebuild_result(
        result,
        occurred_at=RUNNING_STARTED,
        job=running_job(started_at=RUNNING_STARTED),
    )
    assert rebound.occurred_at == RUNNING_STARTED
    assert rebound.job.started_at == RUNNING_STARTED


def test_result_rejects_start_lease_not_live_at_occurrence():
    result = apply_edge(JobTransitionKind.START, claimed_job())

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(
            result,
            job=running_job(started_at=OCCURRED, lease_until=OCCURRED),
        )
    assert str(excinfo.value) == "occurred_at must precede lease_until"

    live = rebuild_result(
        result,
        job=running_job(
            started_at=OCCURRED, lease_until=OCCURRED + MICROSECOND
        ),
    )
    assert live.job.lease_until == OCCURRED + MICROSECOND


@pytest.mark.parametrize(
    "kind",
    [
        JobTransitionKind.COMPLETE,
        JobTransitionKind.FAIL,
        JobTransitionKind.EXPIRE,
    ],
)
def test_result_rejects_terminal_completed_at_that_differs_from_occurrence(kind):
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    result = apply_edge(kind, build_job(source_status))

    for forged in (result.occurred_at + MICROSECOND, result.occurred_at - MICROSECOND):
        with pytest.raises(TransitionInvariantRejection) as excinfo:
            rebuild_result(result, occurred_at=forged)
        assert str(excinfo.value) == "job completed_at does not match occurred_at"

    assert rebuild_result(result).occurred_at == result.job.completed_at


def test_result_rejects_requeue_without_a_remaining_attempt():
    result = apply_edge(JobTransitionKind.REQUEUE, claimed_job())

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(
            result,
            job=scheduled_job(attempt_count=3, max_attempts=3),
            prior_attempt_count=3,
            result_attempt_count=3,
        )
    assert str(excinfo.value) == (
        "requeue requires attempt_count below max_attempts"
    )

    boundary = rebuild_result(
        result,
        job=scheduled_job(attempt_count=2, max_attempts=3),
        prior_attempt_count=2,
        result_attempt_count=2,
    )
    assert boundary.result_attempt_count == 2


# --- result reachability evidence (direct construction) -------------------------


def test_result_rejects_claim_snapshot_retaining_runtime_provenance():
    # Claim clears every trace of the current attempt, so a claimed
    # snapshot that still carries runtime provenance cannot be the
    # result of a claim, whatever the record fields say.
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        direct_result(
            JobTransitionKind.CLAIM,
            JobStatus.SCHEDULED,
            claimed_job(runtime_ref=PRIOR_RUNTIME_REF),
            OCCURRED,
        )
    assert str(excinfo.value) == "claim must clear the snapshot runtime_ref"

    # The exact boundary stays legal: a runtime-free claimed snapshot.
    cleared = direct_result(
        JobTransitionKind.CLAIM, JobStatus.SCHEDULED, claimed_job(), OCCURRED
    )
    assert cleared.job.runtime_ref is None


@pytest.mark.parametrize("prior", [JobStatus.CLAIMED, JobStatus.RUNNING])
def test_result_rejects_reclaim_snapshot_retaining_runtime_provenance(prior):
    # Reclaim clears every trace of the expired attempt, so a reclaimed
    # snapshot that still carries runtime provenance cannot be the
    # result of a reclaim, whatever the record fields say.
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        direct_result(
            JobTransitionKind.RECLAIM,
            prior,
            claimed_job(
                attempt_count=2,
                claim_token=RECLAIM_CLAIM_TOKEN,
                lease_until=RECLAIMED_UNTIL,
                runtime_ref=PRIOR_RUNTIME_REF,
            ),
            LEASE_UNTIL,
        )
    assert str(excinfo.value) == "reclaim must clear the snapshot runtime_ref"

    # The exact boundary stays legal: a runtime-free reclaimed snapshot.
    cleared = direct_result(
        JobTransitionKind.RECLAIM,
        prior,
        claimed_job(
            attempt_count=2, claim_token=RECLAIM_CLAIM_TOKEN,
            lease_until=RECLAIMED_UNTIL,
        ),
        LEASE_UNTIL,
    )
    assert cleared.job.runtime_ref is None


@pytest.mark.parametrize("prior", [JobStatus.CLAIMED, JobStatus.RUNNING])
def test_result_rejects_requeue_snapshot_retaining_runtime_provenance(prior):
    # Requeue clears all current-attempt snapshot evidence, runtime
    # provenance included, before the next attempt claims again.
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        direct_result(
            JobTransitionKind.REQUEUE,
            prior,
            scheduled_job(attempt_count=1, runtime_ref=PRIOR_RUNTIME_REF),
            OCCURRED,
        )
    assert str(excinfo.value) == "requeue must clear the snapshot runtime_ref"

    cleared = direct_result(
        JobTransitionKind.REQUEUE,
        prior,
        scheduled_job(attempt_count=1),
        OCCURRED,
    )
    assert cleared.job.runtime_ref is None


UNREACHABLE_PRIOR_EVIDENCE = [
    pytest.param(
        JobTransitionKind.START,
        JobStatus.CLAIMED,
        running_job(attempt_count=0, started_at=OCCURRED),
        OCCURRED,
        {},
        id="start-from-claimed-at-zero",
    ),
    pytest.param(
        JobTransitionKind.REQUEUE,
        JobStatus.CLAIMED,
        scheduled_job(attempt_count=0),
        OCCURRED,
        {},
        id="requeue-from-claimed-at-zero",
    ),
    pytest.param(
        JobTransitionKind.REQUEUE,
        JobStatus.RUNNING,
        scheduled_job(attempt_count=0),
        OCCURRED,
        {},
        id="requeue-from-running-at-zero",
    ),
    pytest.param(
        JobTransitionKind.COMPLETE,
        JobStatus.RUNNING,
        completed_job(attempt_count=0, started_at=RUNNING_STARTED),
        OCCURRED,
        {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
        id="complete-from-running-at-zero",
    ),
    pytest.param(
        JobTransitionKind.FAIL,
        JobStatus.CLAIMED,
        failed_job(attempt_count=0, started_at=None),
        OCCURRED,
        {"error_classification": INVALID_OUTPUT_ERROR},
        id="fail-from-claimed-at-zero",
    ),
    pytest.param(
        JobTransitionKind.FAIL,
        JobStatus.RUNNING,
        failed_job(attempt_count=0),
        OCCURRED,
        {"error_classification": INVALID_OUTPUT_ERROR},
        id="fail-from-running-at-zero",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.CLAIMED,
        expired_job(attempt_count=0, started_at=None, completed_at=EXPIRED_AT),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-claimed-at-zero",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.RUNNING,
        expired_job(attempt_count=0, completed_at=EXPIRED_AT),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-running-at-zero",
    ),
]


@pytest.mark.parametrize(
    ("kind", "prior", "snapshot", "occurred_at", "evidence"),
    UNREACHABLE_PRIOR_EVIDENCE,
)
def test_result_rejects_claim_reached_prior_status_at_attempt_zero(
    kind, prior, snapshot, occurred_at, evidence
):
    # A declared prior claimed/running status at attempt zero is
    # evidence no legitimate lifecycle could have produced: claim is
    # the sole initial entrance and increments the counter first, and
    # reclaim requires an already claim-reached source and increments
    # again.
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        direct_result(kind, prior, snapshot, occurred_at, **evidence)

    assert str(excinfo.value) == (
        "prior claimed or running status requires prior_attempt_count"
        " of at least one"
    )


@pytest.mark.parametrize(
    ("kind", "prior", "snapshot", "occurred_at", "evidence"),
    UNREACHABLE_PRIOR_EVIDENCE,
)
def test_result_accepts_claim_reached_prior_status_at_exact_attempt_one(
    kind, prior, snapshot, occurred_at, evidence
):
    boundary = dataclasses.replace(snapshot, attempt_count=1)
    result = direct_result(kind, prior, boundary, occurred_at, **evidence)

    assert result.prior_attempt_count == 1
    assert result.result_attempt_count == 1


TERMINAL_STARTED_EVIDENCE = [
    pytest.param(
        JobTransitionKind.COMPLETE,
        JobStatus.RUNNING,
        completed_job(),
        OCCURRED,
        {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
        id="complete-from-running-without-started",
    ),
    pytest.param(
        JobTransitionKind.FAIL,
        JobStatus.CLAIMED,
        failed_job(started_at=RUNNING_STARTED),
        OCCURRED,
        {"error_classification": INVALID_OUTPUT_ERROR},
        id="fail-from-claimed-with-started",
    ),
    pytest.param(
        JobTransitionKind.FAIL,
        JobStatus.RUNNING,
        failed_job(started_at=None),
        OCCURRED,
        {"error_classification": INVALID_OUTPUT_ERROR},
        id="fail-from-running-without-started",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.SCHEDULED,
        expired_job(completed_at=EXPIRED_AT, started_at=RUNNING_STARTED),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-scheduled-with-started",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.CLAIMED,
        expired_job(completed_at=EXPIRED_AT, started_at=RUNNING_STARTED),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-claimed-with-started",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.RUNNING,
        expired_job(completed_at=EXPIRED_AT, started_at=None),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-running-without-started",
    ),
    pytest.param(
        JobTransitionKind.COMPLETE,
        JobStatus.RUNNING,
        completed_job(started_at=RUNNING_STARTED),
        OCCURRED,
        {"output_ref": OUTPUT_REF, "output_hash": SHA_OUT},
        id="complete-from-running-with-started",
    ),
    pytest.param(
        JobTransitionKind.FAIL,
        JobStatus.CLAIMED,
        failed_job(started_at=None),
        OCCURRED,
        {"error_classification": INVALID_OUTPUT_ERROR},
        id="fail-from-claimed-without-started",
    ),
    pytest.param(
        JobTransitionKind.FAIL,
        JobStatus.RUNNING,
        failed_job(started_at=RUNNING_STARTED),
        OCCURRED,
        {"error_classification": INVALID_OUTPUT_ERROR},
        id="fail-from-running-with-started",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.SCHEDULED,
        expired_job(completed_at=EXPIRED_AT, started_at=None),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-scheduled-without-started",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.CLAIMED,
        expired_job(completed_at=EXPIRED_AT, started_at=None),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-claimed-without-started",
    ),
    pytest.param(
        JobTransitionKind.EXPIRE,
        JobStatus.RUNNING,
        expired_job(completed_at=EXPIRED_AT, started_at=RUNNING_STARTED),
        EXPIRED_AT,
        {"error_classification": DEADLINE_ERROR},
        id="expire-from-running-with-started",
    ),
]
IMPOSSIBLE_STARTED = TERMINAL_STARTED_EVIDENCE[:6]
REACHABLE_STARTED = TERMINAL_STARTED_EVIDENCE[6:]


@pytest.mark.parametrize(
    ("kind", "prior", "snapshot", "occurred_at", "evidence"),
    IMPOSSIBLE_STARTED,
)
def test_result_rejects_terminal_started_provenance_contradicting_the_prior(
    kind, prior, snapshot, occurred_at, evidence
):
    # The terminal kinds preserve started provenance exactly as the
    # declared prior status leaves it: running requires started_at
    # while claimed and scheduled forbid it, so a terminal snapshot
    # whose started_at presence contradicts the declared prior status
    # is evidence the declared edge cannot have produced.
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        direct_result(kind, prior, snapshot, occurred_at, **evidence)

    assert str(excinfo.value) == (
        "job started_at presence does not match the declared prior status"
    )


@pytest.mark.parametrize(
    ("kind", "prior", "snapshot", "occurred_at", "evidence"),
    REACHABLE_STARTED,
)
def test_result_accepts_the_exact_terminal_started_provenance_boundaries(
    kind, prior, snapshot, occurred_at, evidence
):
    result = direct_result(kind, prior, snapshot, occurred_at, **evidence)

    assert result.job.started_at is snapshot.started_at
    assert result.prior_status is prior
    assert result.result_status is DECLARED_EDGES[(kind, prior)]


# --- apply: argument types -----------------------------------------------------


def test_apply_rejects_non_domain_job_and_non_command_arguments():
    command = claim_command()

    with pytest.raises(TypeError) as excinfo:
        apply_job_transition("not-a-job", command)
    assert str(excinfo.value) == "job must be a DomainJob"

    with pytest.raises(TypeError) as excinfo:
        apply_job_transition(scheduled_job(), "not-a-command")
    assert str(excinfo.value) == "command must be a JobTransition"

    with pytest.raises(TypeError) as excinfo:
        apply_job_transition(command, command)
    assert str(excinfo.value) == "job must be a DomainJob"


# --- the closed transition table ----------------------------------------------


@pytest.mark.parametrize(("kind", "source_status"), sorted(DECLARED_EDGES))
def test_every_declared_edge_succeeds(kind, source_status):
    source = build_job(source_status)
    result = apply_edge(kind, source)

    expected = DECLARED_EDGES[(kind, source_status)]
    assert isinstance(result, JobTransitionResult)
    assert result.kind is kind
    assert result.prior_status is source_status
    assert result.result_status is expected
    assert result.job.status is expected


@pytest.mark.parametrize(("kind", "source_status"), UNDECLARED_PAIRS)
def test_every_undeclared_kind_status_pair_fails_closed(kind, source_status):
    source = build_job(source_status)
    command = command_for(kind, source)

    with pytest.raises(IllegalEdgeRejection) as excinfo:
        apply_job_transition(source, command)

    assert isinstance(excinfo.value, JobTransitionRejection)
    assert str(excinfo.value) == (
        f"{kind.value} cannot transition from {source_status.value}"
    )


@pytest.mark.parametrize("status", TERMINAL_STATUSES)
@pytest.mark.parametrize("kind", list(JobTransitionKind))
def test_terminal_statuses_cannot_transition(kind, status):
    with pytest.raises(IllegalEdgeRejection):
        apply_edge(kind, build_job(status))


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        (JobTransitionKind.CLAIM, JobStatus.CLAIMED),
        (JobTransitionKind.START, JobStatus.RUNNING),
        (JobTransitionKind.REQUEUE, JobStatus.SCHEDULED),
        (JobTransitionKind.COMPLETE, JobStatus.COMPLETED),
        (JobTransitionKind.FAIL, JobStatus.FAILED),
        (JobTransitionKind.EXPIRE, JobStatus.EXPIRED),
        (JobTransitionKind.CLAIM, JobStatus.RUNNING),
        (JobTransitionKind.COMPLETE, JobStatus.CLAIMED),
        (JobTransitionKind.FAIL, JobStatus.SCHEDULED),
        (JobTransitionKind.START, JobStatus.SCHEDULED),
        # Scheduled stays claimable only through the claim edge: reclaim
        # is recovery authority over an expired lease, never a first
        # claim.
        (JobTransitionKind.RECLAIM, JobStatus.SCHEDULED),
    ],
)
def test_same_state_transitions_and_status_skipping_are_impossible(kind, status):
    # Renew's claimed -> claimed and running -> running edges are the
    # deliberate owner-fenced lease-extension exception and reclaim's
    # claimed -> claimed edge is recovery authority; every other
    # same-state or status-skipping pair stays closed.
    with pytest.raises(IllegalEdgeRejection):
        apply_edge(kind, build_job(status))


# --- attempt rules --------------------------------------------------------------


def test_claim_increments_the_attempt_count():
    first = apply_edge(JobTransitionKind.CLAIM, scheduled_job())
    assert first.prior_attempt_count == 0
    assert first.result_attempt_count == 1
    assert first.job.attempt_count == 1

    again = apply_edge(JobTransitionKind.CLAIM, scheduled_job(attempt_count=2))
    assert again.prior_attempt_count == 2
    assert again.result_attempt_count == 3

    last = apply_edge(
        JobTransitionKind.CLAIM,
        scheduled_job(attempt_count=5, max_attempts=6),
    )
    assert last.result_attempt_count == 6


def test_reclaim_increments_the_attempt_count_exactly_once():
    first = apply_edge(JobTransitionKind.RECLAIM, claimed_job())
    assert first.prior_attempt_count == 1
    assert first.result_attempt_count == 2
    assert first.job.attempt_count == 2

    from_running = apply_edge(JobTransitionKind.RECLAIM, running_job(attempt_count=2))
    assert from_running.prior_attempt_count == 2
    assert from_running.result_attempt_count == 3

    last = apply_edge(
        JobTransitionKind.RECLAIM,
        claimed_job(attempt_count=5, max_attempts=6),
    )
    assert last.result_attempt_count == 6


@pytest.mark.parametrize(
    ("kind", "source_status"), sorted(NON_INCREMENTING_EDGES)
)
def test_every_non_incrementing_edge_preserves_attempt_count_and_max(
    kind, source_status
):
    source = build_job(source_status)
    result = apply_edge(kind, source)

    assert result.prior_attempt_count == source.attempt_count
    assert result.result_attempt_count == source.attempt_count
    assert result.job.attempt_count == source.attempt_count
    assert result.job.max_attempts == source.max_attempts


def test_claim_fails_closed_when_attempts_are_exhausted():
    exhausted = scheduled_job(attempt_count=3, max_attempts=3)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(exhausted, claim_command(exhausted))

    assert str(excinfo.value) == "claim requires attempt_count below max_attempts"


def test_requeue_fails_closed_when_no_future_attempt_remains():
    exhausted = claimed_job(attempt_count=3, max_attempts=3)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(exhausted, requeue_command(exhausted))

    assert str(excinfo.value) == "requeue requires attempt_count below max_attempts"


def test_reclaim_fails_closed_when_attempts_are_exhausted():
    exhausted = claimed_job(attempt_count=3, max_attempts=3)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(exhausted, reclaim_command(exhausted))

    assert str(excinfo.value) == "reclaim requires attempt_count below max_attempts"


@pytest.mark.parametrize(("kind", "source_status"), CLAIM_REACHED_EDGES)
def test_claim_reached_sources_fail_closed_at_attempt_zero(kind, source_status):
    # Claim is the sole initial entrance to claimed/running and it
    # increments the counter first, and reclaim requires an already
    # claim-reached source and increments again, so those statuses can
    # never legitimately sit at attempt zero, whatever B1 alone would
    # permit.
    unreachable = build_job(source_status, attempt_count=0)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(unreachable, command_for(kind, unreachable))

    assert str(excinfo.value) == (
        "claimed and running snapshots require attempt_count of at least one"
    )


@pytest.mark.parametrize(("kind", "source_status"), CLAIM_REACHED_EDGES)
def test_claim_reached_sources_succeed_at_the_exact_attempt_one(
    kind, source_status
):
    boundary = build_job(source_status, attempt_count=1)
    result = apply_job_transition(boundary, command_for(kind, boundary))

    assert result.prior_attempt_count == 1
    expected_count = (
        2
        if kind in (JobTransitionKind.CLAIM, JobTransitionKind.RECLAIM)
        else 1
    )
    assert result.result_attempt_count == expected_count
    assert result.job.attempt_count == expected_count
    assert result.result_status is DECLARED_EDGES[(kind, source_status)]


def test_scheduled_attempt_zero_remains_valid_for_claim_and_expire():
    claimed = apply_edge(JobTransitionKind.CLAIM, scheduled_job())
    assert claimed.prior_attempt_count == 0
    assert claimed.job.attempt_count == 1

    expired = apply_edge(JobTransitionKind.EXPIRE, scheduled_job())
    assert expired.prior_attempt_count == 0
    assert expired.job.status is JobStatus.EXPIRED

    # A scheduled snapshot after a requeue carries a positive count and
    # claims again legally.
    requeued = apply_edge(JobTransitionKind.REQUEUE, claimed_job())
    reclaimed = apply_job_transition(requeued.job, claim_command(requeued.job))
    assert reclaimed.prior_attempt_count == 1
    assert reclaimed.job.attempt_count == 2


def test_reachability_floor_keeps_the_stale_and_edge_guards_first():
    unreachable = claimed_job(attempt_count=0)

    stale = claim_command(unreachable, expected_attempt_count=5)
    with pytest.raises(StaleAttemptRejection):
        apply_job_transition(unreachable, stale)

    # An undeclared edge from an unreachable snapshot still reports the
    # closed table: the floor only governs declared edges.
    with pytest.raises(IllegalEdgeRejection) as excinfo:
        apply_job_transition(unreachable, complete_command(unreachable))
    assert str(excinfo.value) == "complete cannot transition from claimed"


@pytest.mark.parametrize("kind", list(JobTransitionKind))
def test_stale_expected_attempt_count_fails_for_every_kind(kind):
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    source = build_job(source_status)
    stale_high = dataclasses.replace(
        command_for(kind, source),
        expected_attempt_count=source.attempt_count + 1,
    )

    with pytest.raises(StaleAttemptRejection) as excinfo:
        apply_job_transition(source, stale_high)

    assert str(excinfo.value) == (
        "expected_attempt_count does not match the current attempt count"
    )

    if source.attempt_count > 0:
        stale_low = dataclasses.replace(
            stale_high, expected_attempt_count=source.attempt_count - 1
        )
        with pytest.raises(StaleAttemptRejection):
            apply_job_transition(source, stale_low)


def test_stale_guard_precedes_the_edge_guard():
    # A stale claim against an already-claimed snapshot reports the
    # stale attempt count first: the guard order is deterministic.
    source = claimed_job()
    stale = claim_command(source, expected_attempt_count=0)

    with pytest.raises(StaleAttemptRejection):
        apply_job_transition(source, stale)


# --- per-kind evidence shaping on the result -----------------------------------


def test_claim_attaches_the_new_lease_and_no_other_evidence():
    result = apply_edge(JobTransitionKind.CLAIM, scheduled_job())

    assert result.job.lease_owner == NEW_LEASE_OWNER
    assert result.job.claim_token == NEW_CLAIM_TOKEN
    assert result.job.lease_until == LEASE_UNTIL
    assert result.job.started_at is None
    assert result.job.completed_at is None
    assert result.job.output_ref is None
    assert result.job.output_hash is None
    assert result.job.error_classification is None
    assert result.job.runtime_ref is None
    assert result.output_ref is None
    assert result.output_hash is None
    assert result.error_classification is None
    assert result.runtime_ref is None


def test_start_preserves_the_active_lease_and_sets_started_at():
    result = apply_edge(JobTransitionKind.START, claimed_job())

    assert result.job.lease_owner == LEASE_OWNER
    assert result.job.claim_token == CLAIM_TOKEN
    assert result.job.lease_until == LEASE_UNTIL
    assert result.job.started_at == OCCURRED
    assert result.job.runtime_ref is None
    assert result.runtime_ref is None


def test_start_may_attach_one_optional_runtime_ref():
    result = apply_job_transition(
        claimed_job(),
        start_command(runtime_ref=RUNTIME_REF),
    )

    assert result.job.runtime_ref == RUNTIME_REF
    assert result.runtime_ref == RUNTIME_REF


def test_start_preserves_existing_runtime_provenance_when_none_is_attached():
    result = apply_job_transition(
        claimed_job(runtime_ref=PRIOR_RUNTIME_REF),
        start_command(),
    )

    assert result.job.runtime_ref == PRIOR_RUNTIME_REF
    assert result.runtime_ref == PRIOR_RUNTIME_REF


def test_requeue_clears_the_lease_and_all_current_attempt_evidence():
    source = running_job(runtime_ref=PRIOR_RUNTIME_REF)
    result = apply_job_transition(source, requeue_command(source))

    assert result.job.status is JobStatus.SCHEDULED
    assert result.job.lease_owner is None
    assert result.job.claim_token is None
    assert result.job.lease_until is None
    assert result.job.started_at is None
    assert result.job.completed_at is None
    assert result.job.output_ref is None
    assert result.job.output_hash is None
    assert result.job.error_classification is None
    assert result.job.runtime_ref is None
    assert result.job.attempt_count == 1
    assert result.runtime_ref is None
    assert result.output_ref is None


def test_requeue_error_classification_is_audit_evidence_only():
    # #120: the classification a caller records with a requeue can
    # never become a current retry signal on the scheduled snapshot.
    source = running_job()
    command = requeue_command(source, error_classification=TRANSIENT_ERROR)
    result = apply_job_transition(source, command)

    assert result.error_classification is TRANSIENT_ERROR
    assert result.job.error_classification is None
    assert result.job.status is JobStatus.SCHEDULED

    # The next attempt starts from a clean, evidence-free snapshot.
    reclaimed = apply_job_transition(result.job, claim_command(result.job))
    assert reclaimed.job.status is JobStatus.CLAIMED
    assert reclaimed.job.attempt_count == 2
    assert reclaimed.job.error_classification is None


def test_complete_sets_output_and_completion_preserving_provenance():
    source = running_job(runtime_ref=PRIOR_RUNTIME_REF)
    result = apply_job_transition(source, complete_command(source))

    assert result.job.status is JobStatus.COMPLETED
    assert result.job.completed_at == OCCURRED
    assert result.job.started_at == RUNNING_STARTED
    assert result.job.runtime_ref == PRIOR_RUNTIME_REF
    assert result.job.output_ref == OUTPUT_REF
    assert result.job.output_hash == SHA_OUT
    assert result.job.error_classification is None
    assert result.job.lease_owner is None
    assert result.job.claim_token is None
    assert result.job.lease_until is None
    assert result.output_ref == OUTPUT_REF
    assert result.output_hash == SHA_OUT
    assert result.error_classification is None


def test_fail_sets_error_and_completion_with_optional_partial_output():
    source = running_job(runtime_ref=PRIOR_RUNTIME_REF)
    without_output = apply_job_transition(source, fail_command(source))
    assert without_output.job.status is JobStatus.FAILED
    assert without_output.job.completed_at == OCCURRED
    assert without_output.job.started_at == RUNNING_STARTED
    assert without_output.job.runtime_ref == PRIOR_RUNTIME_REF
    assert without_output.job.error_classification is INVALID_OUTPUT_ERROR
    assert without_output.job.output_ref is None
    assert without_output.job.lease_owner is None

    with_output = apply_job_transition(
        source,
        fail_command(source, output_ref=PARTIAL_REF, output_hash=SHA_PARTIAL),
    )
    assert with_output.job.output_ref == PARTIAL_REF
    assert with_output.job.output_hash == SHA_PARTIAL
    assert with_output.output_ref == PARTIAL_REF
    assert with_output.error_classification is INVALID_OUTPUT_ERROR


def test_expire_sets_deadline_classification_and_clears_any_lease():
    source_scheduled = scheduled_job()
    from_scheduled = apply_job_transition(
        source_scheduled, expire_command(source_scheduled)
    )
    assert from_scheduled.job.status is JobStatus.EXPIRED
    assert from_scheduled.job.completed_at == EXPIRED_AT
    assert from_scheduled.job.started_at is None
    assert from_scheduled.job.error_classification is DEADLINE_ERROR
    assert from_scheduled.job.lease_owner is None
    assert from_scheduled.error_classification is DEADLINE_ERROR

    source = running_job(runtime_ref=PRIOR_RUNTIME_REF)
    from_running = apply_job_transition(source, expire_command(source))
    assert from_running.job.started_at == RUNNING_STARTED
    assert from_running.job.runtime_ref == PRIOR_RUNTIME_REF
    assert from_running.job.lease_owner is None
    assert from_running.job.claim_token is None
    assert from_running.job.lease_until is None


@pytest.mark.parametrize(("kind", "source_status"), sorted(DECLARED_EDGES))
def test_immutable_fields_survive_every_transition(kind, source_status):
    source = build_job(source_status)
    result = apply_edge(kind, source)

    assert result.job.identity is source.identity
    assert result.job.identity.idempotency_key == source.identity.idempotency_key
    assert result.job.scheduled_at is source.scheduled_at
    assert result.job.deadline_at is source.deadline_at
    assert result.job.created_at is source.created_at
    assert result.job.max_attempts == source.max_attempts
    assert result.job.input_ref == source.input_ref
    assert result.job.input_hash == source.input_hash


def test_apply_never_mutates_the_input_snapshot():
    source = running_job()
    frozen_copy = running_job()
    result = apply_edge(JobTransitionKind.COMPLETE, source)

    assert source == frozen_copy
    assert result.job is not source
    assert result.job != source
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.job.status = JobStatus.RUNNING


# --- timestamp boundaries --------------------------------------------------------


def test_transition_cannot_occur_before_created_or_scheduled():
    source = scheduled_job()

    before_created = claim_command(source, occurred_at=CREATED - MICROSECOND)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, before_created)
    assert str(excinfo.value) == "occurred_at cannot precede created_at"

    before_scheduled = claim_command(
        source, occurred_at=SCHEDULED_AT - MICROSECOND
    )
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, before_scheduled)
    assert str(excinfo.value) == "occurred_at cannot precede scheduled_at"

    at_scheduled = claim_command(source, occurred_at=SCHEDULED_AT)
    assert (
        apply_job_transition(source, at_scheduled).job.status is JobStatus.CLAIMED
    )


@pytest.mark.parametrize(
    "kind", [k for k in JobTransitionKind if k is not JobTransitionKind.EXPIRE]
)
def test_non_expire_kinds_require_occurred_strictly_before_deadline(kind):
    if kind is JobTransitionKind.RENEW:
        # A renewal must fit strictly beyond the current lease and no
        # later than the deadline, so the boundary scenario carries the
        # current lease just inside the deadline and the last legal
        # renewal lands its new lease exactly at the deadline.
        source = claimed_job(lease_until=DEADLINE - MICROSECOND)
        at_deadline = renew_command(
            source, occurred_at=DEADLINE, lease_until=DEADLINE
        )
        with pytest.raises(TransitionInvariantRejection) as excinfo:
            apply_job_transition(source, at_deadline)
        assert str(excinfo.value) == (
            "renew requires occurred_at before deadline_at"
        )
        last = renew_command(
            source,
            occurred_at=DEADLINE - 2 * MICROSECOND,
            lease_until=DEADLINE,
        )
        assert apply_job_transition(source, last).job.lease_until == DEADLINE
        return
    if kind is JobTransitionKind.RECLAIM:
        # A reclaim must fit at or after the expired lease and strictly
        # before the deadline, so the boundary scenario expires the lease
        # two microseconds inside the deadline and the last legal
        # reclaim lands its new lease exactly at the deadline.
        source = claimed_job(lease_until=DEADLINE - 2 * MICROSECOND)
        at_deadline = reclaim_command(
            source, occurred_at=DEADLINE, lease_until=DEADLINE
        )
        with pytest.raises(TransitionInvariantRejection) as excinfo:
            apply_job_transition(source, at_deadline)
        assert str(excinfo.value) == (
            "reclaim requires occurred_at before deadline_at"
        )
        last = reclaim_command(
            source,
            occurred_at=DEADLINE - MICROSECOND,
            lease_until=DEADLINE,
        )
        assert apply_job_transition(source, last).job.lease_until == DEADLINE
        return
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    source = build_job(source_status)
    if source.lease_until is not None and source.lease_until < DEADLINE:
        # Keep the source lease open across the whole boundary window so
        # the deadline rule is the rule under test, not the lease rule.
        source = dataclasses.replace(source, lease_until=DEADLINE)
    at_deadline = dataclasses.replace(
        command_for(kind, source),
        occurred_at=DEADLINE,
        # A claim at the boundary still needs its own well-formed lease
        # so the deadline rule is the rule under test.
        lease_until=DEADLINE if kind is JobTransitionKind.CLAIM else None,
    )

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, at_deadline)

    assert str(excinfo.value) == (
        f"{kind.value} requires occurred_at before deadline_at"
    )

    just_before = dataclasses.replace(
        at_deadline, occurred_at=DEADLINE - MICROSECOND
    )
    assert apply_job_transition(source, just_before).kind is kind


def test_expire_requires_occurred_at_at_or_after_deadline():
    source = running_job()
    before = expire_command(source, occurred_at=DEADLINE - MICROSECOND)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, before)

    assert str(excinfo.value) == "expire requires occurred_at at or after deadline_at"

    at_deadline = expire_command(source, occurred_at=DEADLINE)
    assert apply_job_transition(source, at_deadline).job.status is JobStatus.EXPIRED


def test_new_claim_lease_must_end_strictly_after_occurred_within_deadline():
    source = scheduled_job()

    at_occurred = claim_command(source, lease_until=OCCURRED)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, at_occurred)
    assert str(excinfo.value) == "lease_until must be after occurred_at"

    just_after = claim_command(source, lease_until=OCCURRED + MICROSECOND)
    assert (
        apply_job_transition(source, just_after).job.lease_until
        == OCCURRED + MICROSECOND
    )

    at_deadline = claim_command(source, lease_until=DEADLINE)
    assert apply_job_transition(source, at_deadline).job.lease_until == DEADLINE

    beyond = claim_command(source, lease_until=DEADLINE + MICROSECOND)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, beyond)
    assert str(excinfo.value) == "lease_until cannot exceed deadline_at"


@pytest.mark.parametrize("kind", list(ATTEMPT_OWNED_KINDS))
def test_attempt_owned_kinds_require_occurred_before_lease_until(kind):
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    source = build_job(source_status)
    at_lease_end = dataclasses.replace(
        command_for(kind, source), occurred_at=LEASE_UNTIL
    )

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, at_lease_end)

    assert str(excinfo.value) == "occurred_at must precede lease_until"

    just_before = dataclasses.replace(
        at_lease_end, occurred_at=LEASE_UNTIL - MICROSECOND
    )
    assert apply_job_transition(source, just_before).kind is kind


@pytest.mark.parametrize("kind", [JobTransitionKind.COMPLETE, JobTransitionKind.FAIL])
def test_completion_time_must_not_precede_preserved_started_at(kind):
    source = running_job()
    equal = dataclasses.replace(
        command_for(kind, source), occurred_at=RUNNING_STARTED
    )
    assert apply_job_transition(source, equal).job.completed_at == RUNNING_STARTED

    earlier = dataclasses.replace(equal, occurred_at=RUNNING_STARTED - MICROSECOND)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, earlier)
    assert str(excinfo.value) == "completed_at cannot precede started_at"


def test_expire_completion_time_must_not_precede_preserved_started_at():
    late_start = running_job(
        started_at=EXPIRED_AT + timedelta(minutes=5),
        lease_until=EXPIRED_AT + timedelta(minutes=10),
    )
    command = expire_command(late_start, occurred_at=EXPIRED_AT)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(late_start, command)

    assert str(excinfo.value) == "completed_at cannot precede started_at"


# --- lease ownership ------------------------------------------------------------


@pytest.mark.parametrize("kind", list(ATTEMPT_OWNED_KINDS))
def test_attempt_owned_kinds_require_the_exact_current_claim_token(kind):
    source_status = next(status for (k, status) in DECLARED_EDGES if k is kind)
    source = build_job(source_status)
    wrong_token = dataclasses.replace(
        command_for(kind, source), claim_token=FORGED_TOKEN
    )

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, wrong_token)

    assert str(excinfo.value) == "claim token does not match the current lease"
    assert apply_job_transition(source, command_for(kind, source)).kind is kind


def test_claim_supplies_a_brand_new_lease_triple():
    source = scheduled_job()
    result = apply_job_transition(source, claim_command(source))

    assert result.job.claim_token == NEW_CLAIM_TOKEN
    assert result.job.lease_owner == NEW_LEASE_OWNER


# --- owned-lease renewal (V3-02C3a) ---------------------------------------------


def test_renew_renews_the_claimed_lease_and_changes_only_lease_until():
    source = claimed_job()
    result = apply_job_transition(source, renew_command(source))

    assert result.kind is JobTransitionKind.RENEW
    assert result.prior_status is JobStatus.CLAIMED
    assert result.result_status is JobStatus.CLAIMED
    assert result.prior_attempt_count == 1
    assert result.result_attempt_count == 1
    assert result.job.lease_until == RENEWED_UNTIL
    # Success changes exactly the lease expiry: the result is the
    # source snapshot with only lease_until replaced.
    assert result.job == dataclasses.replace(source, lease_until=RENEWED_UNTIL)
    assert result.output_ref is None
    assert result.error_classification is None
    assert result.runtime_ref is None


def test_renew_renews_the_running_lease_preserving_started_and_runtime():
    source = running_job(runtime_ref=PRIOR_RUNTIME_REF)
    result = apply_job_transition(source, renew_command(source))

    assert result.prior_status is JobStatus.RUNNING
    assert result.result_status is JobStatus.RUNNING
    assert result.job == dataclasses.replace(source, lease_until=RENEWED_UNTIL)
    assert result.job.started_at == RUNNING_STARTED
    assert result.job.runtime_ref == PRIOR_RUNTIME_REF


def test_renew_requires_the_exact_current_lease_owner():
    source = claimed_job()
    wrong_owner = renew_command(source, lease_owner=NEW_LEASE_OWNER)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, wrong_owner)

    assert str(excinfo.value) == "lease owner does not match the current lease"
    assert (
        apply_job_transition(source, renew_command(source)).job.lease_until
        == RENEWED_UNTIL
    )


def test_renew_lease_window_equalities_and_boundaries():
    source = claimed_job()  # current lease LEASE_UNTIL, deadline DEADLINE.

    equal = renew_command(source, lease_until=LEASE_UNTIL)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, equal)
    assert str(excinfo.value) == "lease_until must exceed the current lease"

    backwards = renew_command(source, lease_until=LEASE_UNTIL - MICROSECOND)
    with pytest.raises(TransitionInvariantRejection):
        apply_job_transition(source, backwards)

    beyond = renew_command(source, lease_until=DEADLINE + MICROSECOND)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, beyond)
    assert str(excinfo.value) == "lease_until cannot exceed deadline_at"

    # The occurrence-time and exact-deadline-lease boundaries are shared
    # with the attempt-owned and deadline suites above; this test owns
    # only the renewal-window rules that are renew's alone.


def test_renew_after_a_prior_renew_uses_the_new_lease_as_its_floor():
    # Reapplying the same command to the renewed snapshot cannot shrink
    # or re-pin the lease: the renewed expiry is the new floor.
    source = claimed_job()
    renewed = apply_job_transition(source, renew_command(source)).job

    with pytest.raises(TransitionInvariantRejection):
        apply_job_transition(renewed, renew_command(renewed))

    further = renew_command(
        renewed,
        idempotency_key="cmd-renew-0002",
        occurred_at=RENEWED_UNTIL - MICROSECOND,
        lease_until=DEADLINE,
    )
    assert apply_job_transition(renewed, further).job.lease_until == DEADLINE


def test_renew_infers_no_retry_from_error_class_or_history():
    # #120/#127: renewal is ownership evidence only. The command cannot
    # carry an error classification (proven by the evidence rules
    # above), the result attaches none, and no class or history
    # selects, defers, or forbids the edge.
    source = running_job()
    result = apply_job_transition(source, renew_command(source))
    assert result.error_classification is None
    assert result.job.error_classification is None
    assert result.job.status is JobStatus.RUNNING


def test_result_rejects_renew_lease_not_live_at_occurrence():
    result = apply_job_transition(claimed_job(), renew_command())

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(result, occurred_at=RENEWED_UNTIL)

    assert str(excinfo.value) == "occurred_at must precede lease_until"


def test_result_rejects_renew_lease_beyond_the_deadline():
    result = apply_job_transition(claimed_job(), renew_command())
    beyond = dataclasses.replace(result.job, lease_until=DEADLINE + MICROSECOND)

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        dataclasses.replace(result, job=beyond)

    assert str(excinfo.value) == "lease_until cannot exceed deadline_at"


# --- expired-lease reclaim (V3-02C3b) -------------------------------------------


def test_reclaim_from_claimed_returns_to_claimed_with_a_fresh_attempt():
    source = claimed_job()
    result = apply_job_transition(source, reclaim_command(source))

    assert result.kind is JobTransitionKind.RECLAIM
    assert result.prior_status is JobStatus.CLAIMED
    assert result.result_status is JobStatus.CLAIMED
    assert result.prior_attempt_count == 1
    assert result.result_attempt_count == 2
    assert result.job.status is JobStatus.CLAIMED
    assert result.job.attempt_count == 2
    # The complete new lease triple replaces the expired one: the same
    # logical owner may recover, the token rotates, and the fresh lease
    # window opens strictly after the occurrence.
    assert result.job.lease_owner == LEASE_OWNER
    assert result.job.claim_token == RECLAIM_CLAIM_TOKEN
    assert result.job.lease_until == RECLAIMED_UNTIL
    # No prior-attempt start/completion/output/error/runtime evidence
    # survives into the fresh attempt.
    assert result.job.started_at is None
    assert result.job.completed_at is None
    assert result.job.output_ref is None
    assert result.job.output_hash is None
    assert result.job.error_classification is None
    assert result.job.runtime_ref is None
    # The record itself carries no output/error/runtime evidence.
    assert result.output_ref is None
    assert result.output_hash is None
    assert result.error_classification is None
    assert result.runtime_ref is None
    # Identity, schedule, deadline, budget, and input evidence survive.
    assert result.job.identity is source.identity
    assert result.job.scheduled_at is source.scheduled_at
    assert result.job.deadline_at is source.deadline_at
    assert result.job.created_at is source.created_at
    assert result.job.max_attempts == source.max_attempts
    assert result.job.input_ref == source.input_ref
    assert result.job.input_hash == source.input_hash


def test_reclaim_from_running_clears_prior_attempt_evidence():
    source = running_job(runtime_ref=PRIOR_RUNTIME_REF)
    result = apply_job_transition(source, reclaim_command(source))

    assert result.prior_status is JobStatus.RUNNING
    assert result.result_status is JobStatus.CLAIMED
    assert result.job.status is JobStatus.CLAIMED
    assert result.job.started_at is None
    assert result.job.runtime_ref is None
    assert result.job.claim_token == RECLAIM_CLAIM_TOKEN
    # A replacement worker starts over through the existing start edge.
    restarted = apply_job_transition(
        result.job,
        start_command(
            result.job,
            claim_token=RECLAIM_CLAIM_TOKEN,
            occurred_at=LEASE_UNTIL,
        ),
    )
    assert restarted.result_status is JobStatus.RUNNING
    assert restarted.job.started_at == LEASE_UNTIL


def test_reclaim_owner_may_stay_or_rotate():
    same_owner = apply_job_transition(
        claimed_job(), reclaim_command(claimed_job())
    )
    assert same_owner.job.lease_owner == LEASE_OWNER

    rotated = apply_job_transition(
        claimed_job(), reclaim_command(claimed_job(), lease_owner=NEW_LEASE_OWNER)
    )
    assert rotated.job.lease_owner == NEW_LEASE_OWNER
    # Either way the token and attempt rotate: the stale process fence
    # is the token, not the owner name.
    assert same_owner.job.claim_token == rotated.job.claim_token


def test_reclaim_requires_the_lease_to_have_expired():
    source = claimed_job()  # current lease LEASE_UNTIL.

    before = reclaim_command(source, occurred_at=LEASE_UNTIL - MICROSECOND)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, before)
    assert str(excinfo.value) == (
        "reclaim requires occurred_at at or after lease_until"
    )

    # Equality at the expired lease is reclaimable, and so is any later
    # moment still before the hard deadline.
    at_expiry = apply_job_transition(source, reclaim_command(source))
    assert at_expiry.job.claim_token == RECLAIM_CLAIM_TOKEN
    after = reclaim_command(
        source,
        idempotency_key="cmd-reclaim-later",
        occurred_at=LEASE_UNTIL + MICROSECOND,
    )
    assert apply_job_transition(source, after).job.attempt_count == 2


def test_reclaim_new_lease_window_equalities_and_boundaries():
    source = claimed_job()  # occurrence at the expired LEASE_UNTIL.

    at_occurred = reclaim_command(source, lease_until=LEASE_UNTIL)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, at_occurred)
    assert str(excinfo.value) == "lease_until must be after occurred_at"

    just_after = reclaim_command(
        source, lease_until=LEASE_UNTIL + MICROSECOND
    )
    assert (
        apply_job_transition(source, just_after).job.lease_until
        == LEASE_UNTIL + MICROSECOND
    )

    at_deadline = reclaim_command(source, lease_until=DEADLINE)
    assert apply_job_transition(source, at_deadline).job.lease_until == DEADLINE

    beyond = reclaim_command(source, lease_until=DEADLINE + MICROSECOND)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, beyond)
    assert str(excinfo.value) == "lease_until cannot exceed deadline_at"


def test_reclaim_requires_a_rotated_claim_token():
    source = claimed_job()

    reused = reclaim_command(source, claim_token=CLAIM_TOKEN)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, reused)
    assert str(excinfo.value) == (
        "reclaim requires a claim token different from the expired lease"
    )

    assert (
        apply_job_transition(source, reclaim_command(source)).job.claim_token
        == RECLAIM_CLAIM_TOKEN
    )


def test_reclaim_after_a_prior_reclaim_needs_the_new_lease_expired():
    source = claimed_job()
    reclaimed = apply_job_transition(source, reclaim_command(source))

    # The same command is stale against the fresh attempt, and the old
    # owner's evidence-fenced commands fail on the rotated token.
    with pytest.raises(StaleAttemptRejection):
        apply_job_transition(reclaimed.job, reclaim_command(source))
    with pytest.raises(TransitionInvariantRejection, match="claim token"):
        apply_job_transition(
            reclaimed.job, renew_command(reclaimed.job, claim_token=CLAIM_TOKEN)
        )

    # A further reclaim needs the reclaimed lease to have expired too,
    # another attempt to remain, and another fresh token.
    still_live = reclaim_command(
        reclaimed.job,
        idempotency_key="cmd-reclaim-early",
        occurred_at=RECLAIMED_UNTIL - MICROSECOND,
        lease_until=DEADLINE,
    )
    with pytest.raises(TransitionInvariantRejection, match="at or after"):
        apply_job_transition(reclaimed.job, still_live)

    again = reclaim_command(
        reclaimed.job,
        idempotency_key="cmd-reclaim-0002",
        occurred_at=RECLAIMED_UNTIL,
        claim_token=NEW_CLAIM_TOKEN,
        lease_until=DEADLINE,
    )
    twice = apply_job_transition(reclaimed.job, again)
    assert twice.result_attempt_count == 3
    assert twice.job.claim_token == NEW_CLAIM_TOKEN

    # The attempt budget eventually exhausts and the job stays fenced.
    exhausted = claimed_job(attempt_count=2, max_attempts=3)
    last = apply_job_transition(exhausted, reclaim_command(exhausted))
    with pytest.raises(TransitionInvariantRejection, match="below max_attempts"):
        apply_job_transition(
            last.job,
            reclaim_command(
                last.job, claim_token=NEW_CLAIM_TOKEN, lease_until=DEADLINE
            ),
        )


def test_reclaim_infers_no_recovery_from_error_class_or_history():
    # #120/#127/#131: reclaim is explicit recovery authority after lease
    # loss. The command cannot carry an error classification (proven by
    # the evidence rules above), the result attaches none, and no class
    # or history selects, defers, or forbids the edge.
    source = running_job()
    result = apply_job_transition(source, reclaim_command(source))
    assert result.error_classification is None
    assert result.job.error_classification is None
    assert result.job.status is JobStatus.CLAIMED


def test_result_rejects_reclaim_lease_outside_the_window():
    result = apply_job_transition(claimed_job(), reclaim_command())

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(
            result, job=claimed_job(attempt_count=2, lease_until=LEASE_UNTIL)
        )
    assert str(excinfo.value) == "lease_until must be after occurred_at"

    with pytest.raises(TransitionInvariantRejection) as excinfo:
        rebuild_result(
            result,
            job=claimed_job(attempt_count=2, lease_until=DEADLINE + MICROSECOND),
        )
    assert str(excinfo.value) == "lease_until cannot exceed deadline_at"

    windowed = rebuild_result(
        result, job=claimed_job(attempt_count=2, lease_until=RECLAIMED_UNTIL)
    )
    assert windowed.job.lease_until == RECLAIMED_UNTIL
    at_deadline = rebuild_result(
        result, job=claimed_job(attempt_count=2, lease_until=DEADLINE)
    )
    assert at_deadline.job.lease_until == DEADLINE


# --- descriptive evidence only: no inferred retry/halt/capacity behavior ---------


def test_rejections_and_records_expose_no_retry_or_halt_surface():
    # #120/#127/#131: evidence is descriptive only. The command, the
    # result, the kind enum, and the module expose none of the policy
    # vocabulary a classifier or scheduler would need.
    forbidden = (
        "replay dedup duplicate lookup fetch retrieve save load store"
        " persist write read transaction commit rollback fence fencing"
        " renew reclaim extend backoff retry retryable should_retry retry_after"
        " halt should_halt open_halt close_halt capacity fairness"
        " priority lane sibling select scheduler reschedule classify"
        " classifier from_exception submit execute cancel defer"
    ).split()
    result = apply_job_transition(
        running_job(),
        fail_command(
            running_job(),
            error_classification=REMOTE_UNKNOWN_SYSTEM_ERROR,
        ),
    )
    targets = (
        result,
        result.job,
        claim_command(),
        JobTransitionKind,
        JobTransitionResult,
        transitions_module,
    )
    for target in targets:
        for name in forbidden:
            assert not hasattr(target, name), (target, name)


def test_remote_state_unknown_system_evidence_has_no_generic_halt_behavior():
    # #127: REMOTE_STATE_UNKNOWN + SYSTEM stays representable evidence
    # on a failed snapshot, but nothing in the generic kernel halts,
    # retries, or reconciles because of it.
    source = running_job()
    result = apply_job_transition(
        source,
        fail_command(source, error_classification=REMOTE_UNKNOWN_SYSTEM_ERROR),
    )

    assert result.job.error_classification is REMOTE_UNKNOWN_SYSTEM_ERROR
    assert result.job.status is JobStatus.FAILED
    assert result.result_status is JobStatus.FAILED


def test_error_classification_never_selects_the_edge():
    # A fail command carrying a DEADLINE_EXPIRED classification still
    # fails; only an explicit expire command expires.
    source = running_job()
    result = apply_job_transition(
        source,
        fail_command(source, error_classification=DEADLINE_ERROR),
    )

    assert result.job.status is JobStatus.FAILED
    assert result.job.error_classification is DEADLINE_ERROR

    # And a fail may not happen at or after the hard deadline at all:
    # the deterministic boundary routes terminal work to expire only.
    late = dataclasses.replace(fail_command(source), occurred_at=DEADLINE)
    with pytest.raises(TransitionInvariantRejection) as excinfo:
        apply_job_transition(source, late)
    assert str(excinfo.value) == "fail requires occurred_at before deadline_at"


def test_kernel_never_selects_siblings_lanes_priority_or_capacity():
    # #131: the historical starvation case is test motivation only.
    # The kernel's only inputs are one snapshot and one command, so no
    # sibling/lane/priority/fairness/capacity selection can exist.
    result = apply_edge(JobTransitionKind.REQUEUE, claimed_job())

    assert [field.name for field in dataclasses.fields(JobTransitionResult)] == list(
        RESULT_FIELDS
    )
    for name in ("siblings", "lane", "priority", "fairness", "capacity", "queue"):
        assert not hasattr(result, name)
        assert not hasattr(transitions_module, name)


# --- idempotency boundary ---------------------------------------------------------


def test_command_key_is_distinct_from_the_job_level_key():
    source = scheduled_job()
    command = claim_command(source, idempotency_key="opaque-command-key-7f")
    result = apply_job_transition(source, command)

    assert result.idempotency_key == "opaque-command-key-7f"
    assert result.idempotency_key != source.identity.idempotency_key
    assert source.identity.idempotency_key == "t2.research:candidate-9a:run-1"


def test_apply_is_deterministic_and_carries_no_replay_surface():
    source = running_job()
    command = complete_command(source)

    first = apply_job_transition(source, command)
    second = apply_job_transition(source, command)

    assert first == second
    assert hash(first) == hash(second)
    assert first.job == second.job
    # The same command against the same original snapshot succeeds
    # again with an equal result: B2 performs no same-key replay,
    # deduplication, or conflict check of any kind.
    assert apply_job_transition(source, command) == first


def test_different_command_keys_yield_different_results():
    source = scheduled_job()
    first = apply_job_transition(
        source, claim_command(source, idempotency_key="cmd-key-a")
    )
    second = apply_job_transition(
        source, claim_command(source, idempotency_key="cmd-key-b")
    )

    assert first.job == second.job
    assert first != second
    assert first.idempotency_key == "cmd-key-a"
    assert second.idempotency_key == "cmd-key-b"


@pytest.mark.parametrize(("kind", "source_status"), sorted(DECLARED_EDGES))
def test_reapplying_the_same_command_to_the_result_is_rejected(
    kind, source_status
):
    source = build_job(source_status)
    result = apply_edge(kind, source)
    command = command_for(kind, source)

    with pytest.raises(JobTransitionRejection):
        apply_job_transition(result.job, command)


# --- secret-safe rejection messages -----------------------------------------------

SECRET_LIKE_KIND = "Bearer v3b2-kind-SECRET-never-log-me"
SECRET_LIKE_KEY = "sk-live-v3b2-idempotency-SECRET-never-log-me"
SECRET_LIKE_TOKEN = "claim-sk-live-v3b2-token-SECRET-never-log-me"
SECRET_LIKE_BYTES = b"sk-live-v3b2-bytes-SECRET-never-log-me"
SECRET_LIKE_HASH = "sk-live-v3b2-hash-SECRET-never-log-me"
ALL_SECRETS = (
    SECRET_LIKE_KIND,
    SECRET_LIKE_KEY,
    SECRET_LIKE_TOKEN,
    str(SECRET_LIKE_BYTES),
    SECRET_LIKE_HASH,
)


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        (
            lambda: claim_command(kind=SECRET_LIKE_KIND),
            "kind must be a JobTransitionKind member",
        ),
        (
            lambda: claim_command(lease_owner=SECRET_LIKE_BYTES),
            "lease_owner must be non-empty text",
        ),
        (
            lambda: complete_command(output_hash=SECRET_LIKE_HASH),
            "output_hash must be a lowercase SHA-256 hex digest",
        ),
        (
            lambda: apply_job_transition(
                running_job(),
                dataclasses.replace(
                    complete_command(running_job()),
                    expected_attempt_count=99,
                    idempotency_key=SECRET_LIKE_KEY,
                ),
            ),
            "expected_attempt_count does not match the current attempt count",
        ),
        (
            lambda: apply_job_transition(
                running_job(),
                dataclasses.replace(
                    complete_command(running_job()),
                    claim_token=SECRET_LIKE_TOKEN,
                ),
            ),
            "claim token does not match the current lease",
        ),
        (
            lambda: apply_job_transition(
                running_job(),
                dataclasses.replace(
                    complete_command(running_job()),
                    occurred_at=DEADLINE,
                    idempotency_key=SECRET_LIKE_KEY,
                ),
            ),
            "complete requires occurred_at before deadline_at",
        ),
        (
            lambda: apply_job_transition(
                completed_job(), complete_command(completed_job())
            ),
            "complete cannot transition from completed",
        ),
        (
            lambda: rebuild_result(
                apply_edge(JobTransitionKind.CLAIM, scheduled_job()),
                occurred_at=CREATED - MICROSECOND,
                idempotency_key=SECRET_LIKE_KEY,
            ),
            "occurred_at cannot precede created_at",
        ),
        (
            lambda: rebuild_result(
                apply_edge(JobTransitionKind.START, claimed_job()),
                occurred_at=OCCURRED + MICROSECOND,
                idempotency_key=SECRET_LIKE_KEY,
            ),
            "job started_at does not match occurred_at",
        ),
    ],
)
def test_rejection_messages_never_echo_secret_like_values(trigger, expected):
    with pytest.raises(ValueError) as excinfo:
        trigger()

    assert str(excinfo.value) == expected
    assert "SECRET" not in str(excinfo.value)
    for secret in ALL_SECRETS:
        assert secret not in str(excinfo.value)


# --- no clock access ----------------------------------------------------------------


def test_kernel_source_has_no_clock_access():
    source = Path(transitions_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(transitions_module.__file__))

    clock_calls = [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"now", "utcnow", "today"}
    ]

    assert clock_calls == []
    for forbidden in ("datetime.now", "datetime.utcnow", "date.today"):
        assert forbidden not in source
