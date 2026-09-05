"""V3-02B1: immutable DomainJob snapshot contracts (trader/jobs/).

Coverage for the snapshot half of V3-02B: the exact ``JobStatus``/
``JobSubjectType`` vocabularies, the frozen/slots ``JobIdentity``
(``job_id``, opaque non-empty ``job_type``, ``subject_type``,
``subject_id``, ``idempotency_key``), and the frozen/slots
``DomainJob`` immutable snapshot (identity, status, UTC
scheduled/deadline timestamps, attempt counters, current lease
owner/token/expiry, required input ref/hash, paired optional output
ref/hash, optional ``ErrorClassification`` evidence, an optional
runtime ref (operational provenance), and created/started/completed
timestamps).

Construction is strict, non-coercing, and fail-closed: enum fields
require actual members, text fields require non-empty text, counters
require real ints (bool is never an int here), hashes are lowercase
64-character SHA-256 hex digests, datetimes are UTC-aware, lease
fields and output fields are all-present-or-all-absent, counters and
timestamps obey their cross-field order, and every status admits
exactly its own evidence shape — ``scheduled`` carries no lease,
start, completion, output, or error evidence; ``claimed`` carries an
active lease and no other evidence; ``running`` adds ``started_at``;
terminal ``completed``/``failed``/``expired`` drop the lease, require
``completed_at``, split output/error evidence, and never carry error
evidence while non-terminal. ``runtime_ref`` is optional operational
provenance rather than status-gated evidence, so no status requires
or forbids it. Rejection messages are fixed text that never echo the
rejected value. The snapshot deliberately exposes no
lifecycle, transition, retry, backoff, halt, capacity, fairness,
scheduler, or execution surface — the transition kernel follows in
V3-02B2 — and the module stays inside the stdlib-only
``trader.jobs`` boundary with no V2 production dependency.
"""

import dataclasses
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from enum import StrEnum

import pytest

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.jobs import job as job_module

NOW = datetime(2026, 9, 5, 1, 0, tzinfo=UTC)
EARLIER = datetime(2026, 9, 5, 0, 0, tzinfo=UTC)
LATER = datetime(2026, 9, 5, 2, 30, tzinfo=UTC)
FINAL = datetime(2026, 9, 5, 3, 0, tzinfo=UTC)
SHA_A = "a" * 64
SHA_B = "b" * 64
INPUT_REF = "runs/run-1/research/candidate-1.json"
OUTPUT_REF = "runs/run-1/staging/candidate-1.out.json"
RUNTIME_REF = "prefect-run-9d7f"
LEASE_OWNER = "worker-t2-3"
CLAIM_TOKEN = "claim-4f2a1b"

INVALID_OUTPUT_ERROR = ErrorClassification(
    error_class=ErrorClass.INVALID_OUTPUT, error_scope=ErrorScope.TASK
)
DEADLINE_ERROR = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)
AUTH_ERROR = ErrorClassification(
    error_class=ErrorClass.AUTH, error_scope=ErrorScope.PROVIDER
)

DOMAIN_JOB_FIELDS = (
    # Required snapshot fields.
    "identity",
    "status",
    "scheduled_at",
    "deadline_at",
    "attempt_count",
    "max_attempts",
    "input_ref",
    "input_hash",
    "created_at",
    # Optional status-gated evidence: absent means "no evidence".
    # runtime_ref is the exception — operational provenance that no
    # status gates.
    "lease_owner",
    "claim_token",
    "lease_until",
    "output_ref",
    "output_hash",
    "error_classification",
    "runtime_ref",
    "started_at",
    "completed_at",
)
REQUIRED_FIELDS = DOMAIN_JOB_FIELDS[:9]
OPTIONAL_FIELDS = DOMAIN_JOB_FIELDS[9:]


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


def _scheduled_kwargs() -> dict:
    return {
        "identity": make_identity(),
        "status": JobStatus.SCHEDULED,
        "scheduled_at": NOW,
        "deadline_at": LATER,
        "attempt_count": 0,
        "max_attempts": 3,
        "input_ref": INPUT_REF,
        "input_hash": SHA_A,
        "created_at": NOW,
    }


def _claimed_kwargs() -> dict:
    kwargs = _scheduled_kwargs()
    kwargs.update(
        status=JobStatus.CLAIMED,
        lease_owner=LEASE_OWNER,
        claim_token=CLAIM_TOKEN,
        lease_until=LATER,
    )
    return kwargs


def _running_kwargs() -> dict:
    kwargs = _claimed_kwargs()
    kwargs.update(status=JobStatus.RUNNING, started_at=LATER)
    return kwargs


def _completed_kwargs() -> dict:
    kwargs = _running_kwargs()
    kwargs.update(
        status=JobStatus.COMPLETED,
        attempt_count=1,
        lease_owner=None,
        claim_token=None,
        lease_until=None,
        completed_at=FINAL,
        output_ref=OUTPUT_REF,
        output_hash=SHA_B,
        runtime_ref=RUNTIME_REF,
    )
    return kwargs


def _failed_kwargs() -> dict:
    kwargs = _completed_kwargs()
    kwargs.update(
        status=JobStatus.FAILED,
        output_ref=None,
        output_hash=None,
        runtime_ref=None,
        error_classification=INVALID_OUTPUT_ERROR,
    )
    return kwargs


def _expired_kwargs() -> dict:
    kwargs = _failed_kwargs()
    kwargs.update(status=JobStatus.EXPIRED, error_classification=DEADLINE_ERROR)
    return kwargs


STATUS_KWARGS = {
    JobStatus.SCHEDULED: _scheduled_kwargs,
    JobStatus.CLAIMED: _claimed_kwargs,
    JobStatus.RUNNING: _running_kwargs,
    JobStatus.COMPLETED: _completed_kwargs,
    JobStatus.FAILED: _failed_kwargs,
    JobStatus.EXPIRED: _expired_kwargs,
}


def build_job(status: JobStatus = JobStatus.SCHEDULED, **overrides) -> DomainJob:
    # The positional status picks the canonical valid shape to build
    # from; an invalid status value (or any later override) is passed
    # through to the constructor so the validator rejects it.
    base = status if isinstance(status, JobStatus) else JobStatus.SCHEDULED
    kwargs = STATUS_KWARGS[base]()
    kwargs.update(overrides)
    if not isinstance(status, JobStatus):
        kwargs["status"] = status
    return DomainJob(**kwargs)


# --- vocabularies -----------------------------------------------------------


def test_job_status_vocabulary_is_exact():
    assert issubclass(JobStatus, StrEnum)
    assert [member.value for member in JobStatus] == [
        "scheduled",
        "claimed",
        "running",
        "completed",
        "failed",
        "expired",
    ]
    assert len(JobStatus) == 6
    assert {name for name in vars(JobStatus) if not name.startswith("_")} == {
        "SCHEDULED",
        "CLAIMED",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "EXPIRED",
    }


def test_job_subject_type_vocabulary_is_exact():
    assert issubclass(JobSubjectType, StrEnum)
    assert [member.value for member in JobSubjectType] == [
        "candidate",
        "occurrence",
        "provider",
        "system",
    ]
    assert len(JobSubjectType) == 4
    assert {name for name in vars(JobSubjectType) if not name.startswith("_")} == {
        "CANDIDATE",
        "OCCURRENCE",
        "PROVIDER",
        "SYSTEM",
    }


# --- JobIdentity ------------------------------------------------------------


def test_identity_is_frozen_slots_with_exactly_five_required_fields():
    assert JobIdentity.__dataclass_params__.frozen is True
    assert JobIdentity.__slots__ == (
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
    )
    assert [field.name for field in dataclasses.fields(JobIdentity)] == [
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
    ]
    for field in dataclasses.fields(JobIdentity):
        assert field.default is dataclasses.MISSING
        assert field.default_factory is dataclasses.MISSING

    identity = make_identity()
    with pytest.raises(dataclasses.FrozenInstanceError):
        identity.job_id = "job-other"
    with pytest.raises((AttributeError, TypeError)):
        identity.extra = "must not be attachable"
    with pytest.raises(TypeError, match="missing 5 required positional"):
        JobIdentity()
    # No defaults anywhere: identity is all-or-nothing on construction.
    with pytest.raises(TypeError, match="missing 1 required positional"):
        JobIdentity(
            job_id="job-1",
            job_type="t2.research",
            subject_type=JobSubjectType.CANDIDATE,
            subject_id="candidate-1",
        )


def test_identity_round_trips_with_equality_and_hash():
    assert make_identity() == make_identity()
    assert hash(make_identity()) == hash(make_identity())
    assert make_identity() != make_identity(job_id="job-other")
    assert make_identity() != make_identity(job_type="base.scan")


@pytest.mark.parametrize(
    "field", ["job_id", "job_type", "subject_id", "idempotency_key"]
)
@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("", "empty"),
        ("   \t ", "whitespace only"),
        (None, "none"),
        (7, "int"),
        (True, "bool"),
        (3.5, "float"),
        (["job"], "list"),
        (b"job-1", "bytes"),
    ],
)
def test_identity_rejects_non_text_identifiers(field, value, why):
    with pytest.raises(ValueError) as excinfo:
        make_identity(**{field: value})

    assert str(excinfo.value) == f"{field} must be non-empty text"


@pytest.mark.parametrize(
    "value",
    [
        "candidate",
        "CANDIDATE",
        "Candidate",
        "",
        None,
        True,
        False,
        1,
        0,
        b"candidate",
        ["candidate"],
        JobStatus.SCHEDULED,
        ErrorScope.CANDIDATE,
        JobStatus,
        JobSubjectType,
    ],
)
def test_identity_rejects_non_member_subject_type(value):
    with pytest.raises(ValueError) as excinfo:
        make_identity(subject_type=value)

    assert str(excinfo.value) == "subject_type must be a JobSubjectType member"


@pytest.mark.parametrize("member", list(JobSubjectType))
def test_identity_accepts_every_subject_type_member(member):
    identity = make_identity(subject_type=member)

    assert identity.subject_type is member


SECRET_LIKE_SUBJECT_TYPE = "sk-live-v3b1-subject-SECRET-never-log-me"


def test_identity_rejection_messages_never_echo_secret_like_values():
    # Opaque text fields legitimately accept any non-empty text, so a
    # secret-like payload can only be rejected where a typed member is
    # required; the fixed message must never quote it back.
    with pytest.raises(ValueError) as excinfo:
        make_identity(subject_type=SECRET_LIKE_SUBJECT_TYPE)
    assert str(excinfo.value) == "subject_type must be a JobSubjectType member"
    assert SECRET_LIKE_SUBJECT_TYPE not in str(excinfo.value)
    assert "SECRET" not in str(excinfo.value)


# --- DomainJob shape --------------------------------------------------------


def test_job_is_frozen_slots_with_the_exact_architecture_fields():
    assert DomainJob.__dataclass_params__.frozen is True
    assert DomainJob.__slots__ == DOMAIN_JOB_FIELDS
    assert [field.name for field in dataclasses.fields(DomainJob)] == list(
        DOMAIN_JOB_FIELDS
    )
    for name in REQUIRED_FIELDS:
        field = {f.name: f for f in dataclasses.fields(DomainJob)}[name]
        assert field.default is dataclasses.MISSING, name
        assert field.default_factory is dataclasses.MISSING, name
    for name in OPTIONAL_FIELDS:
        field = {f.name: f for f in dataclasses.fields(DomainJob)}[name]
        assert field.default is None, name
        assert field.default_factory is dataclasses.MISSING, name

    job = build_job()
    with pytest.raises(dataclasses.FrozenInstanceError):
        job.status = JobStatus.CLAIMED
    with pytest.raises((AttributeError, TypeError)):
        job.last_error = "must not be attachable"
    with pytest.raises(TypeError, match="missing 9 required positional"):
        DomainJob()


def test_scheduled_snapshot_constructs_minimally_and_round_trips():
    # The nine required fields only: an evidence-free scheduled job.
    job = DomainJob(
        identity=make_identity(),
        status=JobStatus.SCHEDULED,
        scheduled_at=NOW,
        deadline_at=LATER,
        attempt_count=0,
        max_attempts=3,
        input_ref=INPUT_REF,
        input_hash=SHA_A,
        created_at=NOW,
    )
    same = build_job()

    assert job == same
    assert hash(job) == hash(same)
    assert job.identity is same.identity or job.identity == same.identity
    assert job.status is JobStatus.SCHEDULED
    assert job.lease_owner is None
    assert job.claim_token is None
    assert job.lease_until is None
    assert job.output_ref is None
    assert job.output_hash is None
    assert job.error_classification is None
    assert job.runtime_ref is None
    assert job.started_at is None
    assert job.completed_at is None


@pytest.mark.parametrize("status", list(JobStatus))
def test_every_status_has_a_canonical_valid_snapshot(status):
    job = build_job(status)

    assert job.status is status
    assert job == build_job(status)
    if status in {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.EXPIRED}:
        assert job.completed_at is not None
        assert job.lease_owner is None


def test_attempt_counter_boundaries_are_inclusive():
    assert build_job(attempt_count=0, max_attempts=1).attempt_count == 0
    exhausted = build_job(
        status=JobStatus.FAILED, attempt_count=1, max_attempts=1
    )
    assert exhausted.attempt_count == exhausted.max_attempts


# --- strict field validation -------------------------------------------------

BAD_DATETIMES = [
    pytest.param(datetime(2026, 9, 5, 1, 0), id="naive"),
    pytest.param(
        datetime(2026, 9, 5, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        id="utc-plus-8",
    ),
    pytest.param(
        datetime(2026, 9, 5, 1, 0, tzinfo=timezone(timedelta(hours=-5))),
        id="utc-minus-5",
    ),
    pytest.param(datetime(2026, 9, 5, 1, 0, tzinfo=_NullOffsetTz()), id="null-tz"),
    pytest.param("2026-09-05T01:00:00+00:00", id="text"),
    pytest.param(1791000000, id="int"),
    pytest.param(True, id="bool"),
    pytest.param(date(2026, 9, 5), id="date-not-datetime"),
]
REQUIRED_DATETIME_FIELDS = ["scheduled_at", "deadline_at", "created_at"]
OPTIONAL_DATETIME_CASES = [  # (field, builder status)
    ("started_at", JobStatus.RUNNING),
    ("completed_at", JobStatus.COMPLETED),
    ("lease_until", JobStatus.CLAIMED),
]


@pytest.mark.parametrize(
    "field", REQUIRED_DATETIME_FIELDS + [case[0] for case in OPTIONAL_DATETIME_CASES]
)
@pytest.mark.parametrize(
    "value", BAD_DATETIMES + [pytest.param(None, id="none")]
)
def test_datetime_fields_reject_non_utc_and_non_datetime_values(field, value):
    # None is a legal "absent" only for the optional fields; required
    # fields reject it with the same fixed UTC message.
    status = dict(OPTIONAL_DATETIME_CASES).get(field, JobStatus.SCHEDULED)
    if field in dict(OPTIONAL_DATETIME_CASES) and value is None:
        pytest.skip("absent is valid evidence for optional fields")

    with pytest.raises(ValueError) as excinfo:
        build_job(status, **{field: value})

    assert str(excinfo.value) == f"{field} must be a UTC-aware datetime"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("attempt_count", True),
        ("attempt_count", False),
        ("attempt_count", 1.0),
        ("attempt_count", "1"),
        ("attempt_count", None),
        ("max_attempts", True),
        ("max_attempts", 2.5),
        ("max_attempts", "3"),
        ("max_attempts", None),
        ("max_attempts", 0),
        ("max_attempts", -1),
    ],
)
def test_counters_reject_bool_float_text_and_invalid_ranges(field, value):
    expected = (
        "max_attempts must be at least 1"
        if field == "max_attempts" and isinstance(value, int)
        and not isinstance(value, bool)
        else f"{field} must be an integer"
    )
    with pytest.raises(ValueError) as excinfo:
        build_job(**{field: value})

    assert str(excinfo.value) == expected


def test_attempt_count_must_stay_within_max_attempts():
    with pytest.raises(ValueError) as excinfo:
        build_job(attempt_count=-1)
    assert str(excinfo.value) == "attempt_count cannot be negative"

    with pytest.raises(ValueError) as excinfo:
        build_job(attempt_count=4, max_attempts=3)
    assert str(excinfo.value) == "attempt_count cannot exceed max_attempts"


@pytest.mark.parametrize(
    "value",
    [
        "A" * 64,
        "a" * 63,
        "a" * 65,
        "g" * 64,
        " " + "a" * 63,
        "",
        "   ",
        123,
        None,
        True,
        ["a" * 64],
    ],
)
def test_input_hash_must_be_a_lowercase_sha256_digest(value):
    with pytest.raises(ValueError) as excinfo:
        build_job(input_hash=value)

    assert str(excinfo.value) == "input_hash must be a lowercase SHA-256 hex digest"


@pytest.mark.parametrize(
    "value",
    ["A" * 64, "a" * 63, "g" * 64, "", 64, True],
)
def test_output_hash_must_be_a_lowercase_sha256_digest_when_paired(value):
    with pytest.raises(ValueError) as excinfo:
        build_job(
            status=JobStatus.COMPLETED,
            output_ref=OUTPUT_REF,
            output_hash=value,
        )

    assert str(excinfo.value) == "output_hash must be a lowercase SHA-256 hex digest"


@pytest.mark.parametrize(
    ("field", "status"),
    [("input_ref", JobStatus.SCHEDULED)]
    + [("output_ref", JobStatus.COMPLETED)]
    + [("runtime_ref", JobStatus.RUNNING)]
    + [("lease_owner", JobStatus.CLAIMED)]
    + [("claim_token", JobStatus.CLAIMED)],
)
@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("", "empty"),
        ("   ", "whitespace only"),
        (None, "none"),
        (12, "int"),
        (True, "bool"),
        (3.5, "float"),
        (["ref"], "list"),
    ],
)
def test_text_refs_must_be_non_empty_text(field, status, value, why):
    if field != "input_ref" and value is None:
        pytest.skip("absent is valid evidence for optional text fields")

    with pytest.raises(ValueError) as excinfo:
        build_job(status, **{field: value})

    assert str(excinfo.value) == f"{field} must be non-empty text"


LEASING = {"lease_owner": LEASE_OWNER, "claim_token": CLAIM_TOKEN, "lease_until": LATER}


@pytest.mark.parametrize(
    "present",
    [
        ("lease_owner",),
        ("claim_token",),
        ("lease_until",),
        ("lease_owner", "claim_token"),
        ("lease_owner", "lease_until"),
        ("claim_token", "lease_until"),
    ],
)
def test_lease_fields_must_be_all_present_or_all_absent(present):
    overrides = {name: None for name in LEASING if name not in present}
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.CLAIMED, **overrides)

    assert str(excinfo.value) == (
        "lease fields must be either all present or all absent"
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"output_ref": OUTPUT_REF, "output_hash": None},
        {"output_ref": None, "output_hash": SHA_B},
    ],
)
def test_output_fields_must_be_paired(overrides):
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.COMPLETED, **overrides)

    assert str(excinfo.value) == (
        "output_ref and output_hash must be either both present or both absent"
    )


@pytest.mark.parametrize(
    "value",
    [
        ("transient", "task"),
        "transient",
        {"error_class": "transient", "error_scope": "task"},
        ErrorClass.TRANSIENT,
        ErrorScope.TASK,
        None.__class__,
        ["transient", "task"],
    ],
)
def test_error_evidence_must_be_an_error_classification(value):
    with pytest.raises(ValueError) as excinfo:
        build_job(
            JobStatus.FAILED,
            error_classification=value,
        )

    assert str(excinfo.value) == "error_classification must be an ErrorClassification"


@pytest.mark.parametrize(
    "value", [None, {}, ("job", "type", "candidate", "subj", "idem"), "job-1"]
)
def test_identity_field_must_be_a_job_identity(value):
    with pytest.raises(ValueError) as excinfo:
        build_job(identity=value)

    assert str(excinfo.value) == "identity must be a JobIdentity"


@pytest.mark.parametrize(
    "value",
    [
        "running",
        "RUNNING",
        "Running",
        "",
        None,
        True,
        1,
        0,
        b"running",
        JobSubjectType.CANDIDATE,
        ErrorClass.TRANSIENT,
        JobStatus,
    ],
)
def test_status_must_be_a_job_status_member(value):
    with pytest.raises(ValueError) as excinfo:
        build_job(status=value)

    assert str(excinfo.value) == "status must be a JobStatus member"


# --- cross-field ordering ----------------------------------------------------


def test_deadline_cannot_precede_scheduled_at():
    with pytest.raises(ValueError) as excinfo:
        build_job(scheduled_at=LATER, deadline_at=NOW)
    assert str(excinfo.value) == "deadline_at cannot precede scheduled_at"


def test_timestamps_cannot_precede_created_at():
    cases = [
        (
            JobStatus.SCHEDULED,
            {"scheduled_at": EARLIER},
            "scheduled_at cannot precede created_at",
        ),
        (
            JobStatus.RUNNING,
            {"started_at": EARLIER},
            "started_at cannot precede created_at",
        ),
        (
            JobStatus.COMPLETED,
            {"completed_at": EARLIER},
            "completed_at cannot precede created_at",
        ),
        (
            JobStatus.CLAIMED,
            {"lease_until": EARLIER},
            "lease_until cannot precede created_at",
        ),
    ]
    for status, overrides, message in cases:
        with pytest.raises(ValueError) as excinfo:
            build_job(status, **overrides)
        assert str(excinfo.value) == message


def test_completed_at_cannot_precede_started_at_when_both_exist():
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.COMPLETED, completed_at=NOW)  # started_at is LATER
    assert str(excinfo.value) == "completed_at cannot precede started_at"


def test_ordering_boundaries_allow_equal_timestamps():
    scheduled = build_job(scheduled_at=NOW, deadline_at=NOW, created_at=NOW)
    assert scheduled.deadline_at == scheduled.scheduled_at == scheduled.created_at

    finished = build_job(
        JobStatus.FAILED, started_at=LATER, completed_at=LATER
    )
    assert finished.completed_at == finished.started_at


# --- per-status evidence shapes ----------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (LEASING, "scheduled cannot carry an active lease"),
        ({"started_at": LATER}, "scheduled cannot carry started_at"),
        ({"completed_at": FINAL}, "scheduled cannot carry completed_at"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_B},
            "scheduled cannot carry output evidence",
        ),
        (
            {"error_classification": AUTH_ERROR},
            "scheduled cannot carry error evidence",
        ),
    ],
)
def test_scheduled_shape_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.SCHEDULED, **overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {name: None for name in LEASING},
            "claimed requires an active lease",
        ),
        ({"started_at": LATER}, "claimed cannot carry started_at"),
        ({"completed_at": FINAL}, "claimed cannot carry completed_at"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_B},
            "claimed cannot carry output evidence",
        ),
        (
            {"error_classification": AUTH_ERROR},
            "claimed cannot carry error evidence",
        ),
    ],
)
def test_claimed_shape_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.CLAIMED, **overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({name: None for name in LEASING}, "running requires an active lease"),
        ({"started_at": None}, "running requires started_at"),
        ({"completed_at": FINAL}, "running cannot carry completed_at"),
        (
            {"output_ref": OUTPUT_REF, "output_hash": SHA_B},
            "running cannot carry output evidence",
        ),
        (
            {"error_classification": AUTH_ERROR},
            "running cannot carry error evidence",
        ),
    ],
)
def test_running_shape_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.RUNNING, **overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (LEASING, "completed cannot carry an active lease"),
        ({"completed_at": None}, "completed requires completed_at"),
        (
            {"output_ref": None, "output_hash": None},
            "completed requires output evidence",
        ),
        (
            {"error_classification": AUTH_ERROR},
            "completed cannot carry error evidence",
        ),
    ],
)
def test_completed_shape_rules(overrides, message):
    with pytest.raises(ValueError) as excinfo:
        build_job(JobStatus.COMPLETED, **overrides)

    assert str(excinfo.value) == message


@pytest.mark.parametrize("status", [JobStatus.FAILED, JobStatus.EXPIRED])
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (LEASING, "X cannot carry an active lease"),
        ({"completed_at": None}, "X requires completed_at"),
        ({"error_classification": None}, "X requires error evidence"),
    ],
)
def test_failed_and_expired_shape_rules(status, overrides, message):
    with pytest.raises(ValueError) as excinfo:
        build_job(status, **overrides)

    assert str(excinfo.value) == message.replace("X", status.value)


@pytest.mark.parametrize("status", [JobStatus.FAILED, JobStatus.EXPIRED])
def test_failed_and_expired_may_carry_output_evidence(status):
    # INVALID_OUTPUT-style terminal failure: output evidence exists and
    # is still paired, while the error evidence explains why it was not
    # accepted. B1 forbids output only where the spec says so.
    job = build_job(
        status,
        output_ref=OUTPUT_REF,
        output_hash=SHA_B,
        error_classification=INVALID_OUTPUT_ERROR,
    )

    assert job.output_ref == OUTPUT_REF
    assert job.error_classification is INVALID_OUTPUT_ERROR


def test_terminal_snapshot_may_carry_started_at_and_runtime_ref():
    job = build_job(JobStatus.EXPIRED, runtime_ref=RUNTIME_REF)

    assert job.started_at is not None
    assert job.runtime_ref == RUNTIME_REF


# --- fixed safe messages never echo rejected values --------------------------

SECRET_LIKE_STATUS = "Bearer v3b1-status-SECRET-never-log-me"
SECRET_LIKE_IDENTITY = "sk-live-v3b1-identity-SECRET-never-log-me"
SECRET_LIKE_ERROR = "Bearer v3b1-error-evidence-SECRET-never-log-me"
SECRET_LIKE_INPUT_HASH = "sk-live-v3b1-input-hash-SECRET-never-log-me"


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (
            lambda: build_job(status=SECRET_LIKE_STATUS),
            "status must be a JobStatus member",
        ),
        (
            lambda: build_job(identity=SECRET_LIKE_IDENTITY),
            "identity must be a JobIdentity",
        ),
        (
            lambda: build_job(JobStatus.FAILED, error_classification=SECRET_LIKE_ERROR),
            "error_classification must be an ErrorClassification",
        ),
        (
            lambda: build_job(input_hash=SECRET_LIKE_INPUT_HASH),
            "input_hash must be a lowercase SHA-256 hex digest",
        ),
    ],
)
def test_domain_job_rejection_messages_never_echo_secret_like_values(
    build, expected
):
    # Secret-like payloads are only ever rejected by the typed/digest
    # field validators; each fixed message names only the expectation.
    with pytest.raises(ValueError) as excinfo:
        build()

    assert str(excinfo.value) == expected
    assert "SECRET" not in str(excinfo.value)


# --- descriptive snapshot only: no lifecycle/authority surface ----------------

FORBIDDEN_SURFACE = (
    "retry retryable should_retry retry_after backoff halt should_halt"
    " open_halt close_halt resume terminal is_terminal fatal action"
    " execute submit reschedule deadline authority authorize classify"
    " from_exception from_message message detail last_error claim"
    " reclaim renew extend finish complete fail expire advance"
    " transition next_attempt can_retry cancel defer enqueue dequeue"
).split()


def test_snapshot_exposes_no_lifecycle_or_authority_surface():
    for status in JobStatus:
        job = build_job(status)
        public = {name for name in dir(job) if not name.startswith("_")}
        assert public == set(DOMAIN_JOB_FIELDS)
        for name in FORBIDDEN_SURFACE:
            assert not hasattr(job, name), name

    identity = make_identity()
    assert {name for name in dir(identity) if not name.startswith("_")} == {
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
    }
    for name in FORBIDDEN_SURFACE:
        assert not hasattr(identity, name), name

    # The classes define no methods at all beyond dataclass machinery:
    # every public class attribute is a field (a slots descriptor,
    # optionally holding the None default), never a factory,
    # transition, or query method.
    identity_class_public = {
        name for name in vars(JobIdentity) if not name.startswith("_")
    }
    assert identity_class_public == {
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
    }
    for name in identity_class_public:
        assert not callable(getattr(JobIdentity, name)), name
    job_class_public = {name for name in vars(DomainJob) if not name.startswith("_")}
    assert job_class_public == set(DOMAIN_JOB_FIELDS)
    for name in job_class_public:
        assert not callable(getattr(DomainJob, name)), name
    for container in (DomainJob, JobIdentity, JobStatus, JobSubjectType):
        for name in FORBIDDEN_SURFACE:
            assert not hasattr(container, name), (container, name)


def test_job_module_defines_exactly_the_four_contracts():
    defined = {
        name
        for name, obj in vars(job_module).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None) == "trader.jobs.job"
    }

    assert defined == {"JobStatus", "JobSubjectType", "JobIdentity", "DomainJob"}


def test_package_binds_the_job_contracts_to_their_module():
    import trader.jobs

    assert trader.jobs.DomainJob is job_module.DomainJob
    assert trader.jobs.JobIdentity is job_module.JobIdentity
    assert trader.jobs.JobStatus is job_module.JobStatus
    assert trader.jobs.JobSubjectType is job_module.JobSubjectType
