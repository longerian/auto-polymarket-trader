"""Pure V3-02B1 immutable DomainJob snapshot contracts.

``JobStatus`` and ``JobSubjectType`` are the exact typed vocabularies,
``JobIdentity`` is the frozen/slots identity record, and ``DomainJob``
is the frozen/slots immutable snapshot a durable job may carry: UTC
scheduling/deadline timestamps, attempt counters, the current lease
owner/claim token/expiry, the required input ref/hash pair, the paired
optional output ref/hash pair, optional ``ErrorClassification``
evidence, an optional runtime ref (operational provenance), and the
created/started/completed timestamps.

``DomainJob`` is a data snapshot, not an order-submission abstraction
and not a lifecycle: this module defines no transition, no constructor
that advances state, no claim/reclaim/lease-extension/retry/halt/
capacity/fairness/deadline policy, and no scheduler or execution
command — the pure transition kernel follows in V3-02B2 and isolated
persistence/claim fencing in V3-02C. Direct construction is strict
and non-coercing: enum fields require actual members, text
identifiers/refs require non-empty text, counters require real ints
(``bool`` is never accepted), hashes are lowercase 64-character
SHA-256 hex digests, datetimes are UTC-aware, lease and output fields
are each all-present-or-all-absent, and every status admits exactly
its own shape of lease/start/completion/output/error evidence.
``runtime_ref`` is optional operational provenance rather than
status-gated evidence: no status requires or forbids it. Rejection
messages are fixed text that names only the expectation and never
echoes the rejected value, so a mistyped secret-bearing payload cannot
leak into logs. ``job_type``
deliberately stays an opaque non-empty string here: the Base/T-2/
recovery/eval adapters define and prove their vocabulary in later
mapping PRs, so B1 must not freeze an incomplete list as policy. The
module imports only the error-taxonomy contracts from its own package
and nothing outside the standard library.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from trader.jobs.errors import ErrorClassification


class JobStatus(StrEnum):
    """Typed lifecycle status for a durable V3 job snapshot."""

    SCHEDULED = "scheduled"
    CLAIMED = "claimed"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    EXPIRED = "expired"


class JobSubjectType(StrEnum):
    """Typed subject kind a durable V3 job is scoped to."""

    CANDIDATE = "candidate"
    OCCURRENCE = "occurrence"
    PROVIDER = "provider"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class JobIdentity:
    """Immutable identity of one durable job; fail-closed on construction."""

    job_id: str
    job_type: str
    subject_type: JobSubjectType
    subject_id: str
    idempotency_key: str

    def __post_init__(self) -> None:
        _require_text("job_id", self.job_id)
        # Opaque by contract: any non-empty text is a valid job type.
        _require_text("job_type", self.job_type)
        if not isinstance(self.subject_type, JobSubjectType):
            raise ValueError("subject_type must be a JobSubjectType member")
        _require_text("subject_id", self.subject_id)
        _require_text("idempotency_key", self.idempotency_key)


@dataclass(frozen=True, slots=True)
class DomainJob:
    """One immutable durable-job snapshot; fail-closed on construction.

    The nine required fields carry the scheduling envelope and the
    mandatory input evidence; the optional lease/start/completion/
    output/error fields default to ``None`` meaning "no evidence", and
    the per-status shape rules decide which of them a snapshot may
    actually carry. ``runtime_ref`` is optional operational provenance,
    not evidence: no status requires or forbids it.
    """

    identity: JobIdentity
    status: JobStatus
    scheduled_at: datetime
    deadline_at: datetime
    attempt_count: int
    max_attempts: int
    input_ref: str
    input_hash: str
    created_at: datetime
    lease_owner: str | None = None
    claim_token: str | None = None
    lease_until: datetime | None = None
    output_ref: str | None = None
    output_hash: str | None = None
    error_classification: ErrorClassification | None = None
    # Operational provenance, not status-gated evidence.
    runtime_ref: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.identity, JobIdentity):
            raise ValueError("identity must be a JobIdentity")
        if not isinstance(self.status, JobStatus):
            raise ValueError("status must be a JobStatus member")
        _require_utc("scheduled_at", self.scheduled_at)
        _require_utc("deadline_at", self.deadline_at)
        _require_utc("created_at", self.created_at)
        _require_optional_utc("started_at", self.started_at)
        _require_optional_utc("completed_at", self.completed_at)
        _require_optional_utc("lease_until", self.lease_until)
        _require_counter("attempt_count", self.attempt_count)
        _require_counter("max_attempts", self.max_attempts)
        _require_text("input_ref", self.input_ref)
        _require_hex64("input_hash", self.input_hash)
        _require_optional_text("output_ref", self.output_ref)
        _require_optional_hex64("output_hash", self.output_hash)
        _require_optional_text("runtime_ref", self.runtime_ref)
        _require_optional_text("lease_owner", self.lease_owner)
        _require_optional_text("claim_token", self.claim_token)
        if self.error_classification is not None and not isinstance(
            self.error_classification, ErrorClassification
        ):
            raise ValueError(
                "error_classification must be an ErrorClassification"
            )

        if self.deadline_at < self.scheduled_at:
            raise ValueError("deadline_at cannot precede scheduled_at")
        if self.scheduled_at < self.created_at:
            raise ValueError("scheduled_at cannot precede created_at")
        if self.started_at is not None and self.started_at < self.created_at:
            raise ValueError("started_at cannot precede created_at")
        if self.completed_at is not None and self.completed_at < self.created_at:
            raise ValueError("completed_at cannot precede created_at")
        if self.lease_until is not None and self.lease_until < self.created_at:
            raise ValueError("lease_until cannot precede created_at")
        if (
            self.started_at is not None
            and self.completed_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError("completed_at cannot precede started_at")

        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.attempt_count < 0:
            raise ValueError("attempt_count cannot be negative")
        if self.attempt_count > self.max_attempts:
            raise ValueError("attempt_count cannot exceed max_attempts")

        lease_fields = (self.lease_owner, self.claim_token, self.lease_until)
        if any(field is None for field in lease_fields) and not all(
            field is None for field in lease_fields
        ):
            raise ValueError("lease fields must be either all present or all absent")
        if (self.output_ref is None) != (self.output_hash is None):
            raise ValueError(
                "output_ref and output_hash must be either both present"
                " or both absent"
            )

        _validate_evidence_shape(
            status=self.status,
            lease_active=self.lease_owner is not None,
            has_started=self.started_at is not None,
            has_completed=self.completed_at is not None,
            has_output=self.output_ref is not None,
            has_error=self.error_classification is not None,
        )


def _validate_evidence_shape(
    *,
    status: JobStatus,
    lease_active: bool,
    has_started: bool,
    has_completed: bool,
    has_output: bool,
    has_error: bool,
) -> None:
    """Check the evidence shape one ``JobStatus`` may carry.

    ``scheduled`` carries no evidence at all; ``claimed`` adds an
    active lease; ``running`` adds ``started_at``; each terminal status
    drops the lease and requires ``completed_at``, with ``completed``
    requiring output evidence and forbidding error evidence while
    ``failed``/``expired`` require terminal error evidence. Only the
    lease/start/completion/output/error evidence is status-gated;
    ``runtime_ref`` is optional operational provenance that no status
    forbids. Raises the first violated invariant; constructs nothing
    and mutates nothing.
    """

    name = status.value
    if status is JobStatus.SCHEDULED:
        if lease_active:
            raise ValueError(f"{name} cannot carry an active lease")
        if has_started:
            raise ValueError(f"{name} cannot carry started_at")
        if has_completed:
            raise ValueError(f"{name} cannot carry completed_at")
        if has_output:
            raise ValueError(f"{name} cannot carry output evidence")
        if has_error:
            raise ValueError(f"{name} cannot carry error evidence")
    elif status is JobStatus.CLAIMED:
        if not lease_active:
            raise ValueError(f"{name} requires an active lease")
        if has_started:
            raise ValueError(f"{name} cannot carry started_at")
        if has_completed:
            raise ValueError(f"{name} cannot carry completed_at")
        if has_output:
            raise ValueError(f"{name} cannot carry output evidence")
        if has_error:
            raise ValueError(f"{name} cannot carry error evidence")
    elif status is JobStatus.RUNNING:
        if not lease_active:
            raise ValueError(f"{name} requires an active lease")
        if not has_started:
            raise ValueError(f"{name} requires started_at")
        if has_completed:
            raise ValueError(f"{name} cannot carry completed_at")
        if has_output:
            raise ValueError(f"{name} cannot carry output evidence")
        if has_error:
            raise ValueError(f"{name} cannot carry error evidence")
    else:
        if lease_active:
            raise ValueError(f"{name} cannot carry an active lease")
        if not has_completed:
            raise ValueError(f"{name} requires completed_at")
        if status is JobStatus.COMPLETED:
            if not has_output:
                raise ValueError(f"{name} requires output evidence")
            if has_error:
                raise ValueError(f"{name} cannot carry error evidence")
        elif not has_error:
            raise ValueError(f"{name} requires error evidence")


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
