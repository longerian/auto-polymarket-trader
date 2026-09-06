"""Scheduled-job create/read repository over the isolated V3 store.

V3-02C1 substrate only. The ``jobs`` table is the current projection:
one typed column per ``DomainJob`` field, ``job_id`` primary key, and a
globally unique job-level idempotency key. The C1 API is exactly
``create``/``get``/``get_by_idempotency_key``:

- ``create`` inserts the supplied immutable snapshot without deriving
  timestamps, ids, hashes, policy, or transitions, and accepts only an
  initially reachable job (actual ``scheduled`` status,
  ``attempt_count == 0``, no lease/start/completion/output/error/
  runtime evidence);
- exact replay of the same complete persisted snapshot returns the
  stored snapshot without a second row;
- a collision on either ``job_id`` or the idempotency key with any
  different persisted field raises a typed conflict with fixed
  secret-safe text;
- reads reconstruct and revalidate the exact immutable domain value
  through ``DomainJob``; direct SQL corruption fails closed during
  decoding and is never normalized or silently repaired.

There is no update, transition application, event append/read API,
claim/reclaim, lease extension, deadline scan/expiry, compare-and-swap,
command-level replay, scheduler query, delete, or import/backfill in
this slice — those belong to V3-02C2/C3.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from enum import StrEnum

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.persistence.errors import (
    JobCreateConflict,
    JobCreateRejection,
    JobSnapshotCorruption,
    V3StoreIdentityError,
)
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import format_utc


class _JobRepositoryCapability:
    """Private construction token held only by :meth:`CandidateStore.open`."""

    __slots__ = ()


_JOB_REPOSITORY_CAPABILITY = _JobRepositoryCapability()


class JobRepository:
    """Create/read persistence for the V3-02C1 scheduled-job projection.

    Constructed only by :meth:`CandidateStore.open`, which first
    validates store identity, applies any registered migration, and
    enables foreign-key enforcement. The private capability token is a
    naming convention that can be imported, so construction itself
    fails closed as well: the connection is revalidated as a supported
    current-version V3 store. A V2, foreign, mixed, malformed,
    unmigrated, or foreign-key-disabled ``sqlite3.Connection`` can never
    be stored or mutated through this class, and the repository is not
    exported from the package public API.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _JobRepositoryCapability | None = None,
    ) -> None:
        if capability is not _JOB_REPOSITORY_CAPABILITY:
            raise TypeError(
                "JobRepository is constructed only through "
                "CandidateStore.open, which validates store identity and "
                "schema before any repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "JobRepository requires PRAGMA foreign_keys to already "
                "be enabled on the connection; construct it through "
                "CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- create -----------------------------------------------------------

    def create(self, job: DomainJob) -> DomainJob:
        """Persist one initially reachable scheduled job snapshot.

        The supplied immutable snapshot is inserted verbatim; nothing is
        derived. Exact replay of the same complete persisted snapshot
        returns the stored snapshot without a second row; a collision on
        either ``job_id`` or the globally unique job-level idempotency
        key with any different persisted field is a typed conflict whose
        fixed message never echoes the colliding values.
        """
        if not isinstance(job, DomainJob):
            raise TypeError("create requires a DomainJob snapshot")
        _require_initially_scheduled(job)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            by_id = self._job_row(job.identity.job_id)
            if by_id is not None:
                stored = self._to_job(by_id)
                if stored == job:
                    conn.execute("COMMIT")
                    return stored
                raise JobCreateConflict(
                    "a job with this job_id is already persisted with "
                    "different fields; job identity is immutable"
                )
            by_key = conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?",
                (job.identity.idempotency_key,),
            ).fetchone()
            if by_key is not None:
                raise JobCreateConflict(
                    "the job-level idempotency key is already persisted "
                    "for a different job snapshot"
                )
            self._insert_job(job)
            conn.execute("COMMIT")
            return job
        except BaseException:
            self._rollback()
            raise

    # -- reads ------------------------------------------------------------

    def get(self, job_id: str) -> DomainJob | None:
        """Reconstruct and revalidate the job for ``job_id``, if any."""
        _require_text("job_id", job_id)
        row = self._job_row(job_id)
        return None if row is None else self._to_job(row)

    def get_by_idempotency_key(self, key: str) -> DomainJob | None:
        """Reconstruct and revalidate the job holding ``key``, if any."""
        _require_text("idempotency_key", key)
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE idempotency_key = ?", (key,)
        ).fetchone()
        return None if row is None else self._to_job(row)

    # -- internals ----------------------------------------------------------

    def _rollback(self) -> None:
        if self._conn.in_transaction:
            self._conn.execute("ROLLBACK")

    def _job_row(self, job_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()

    def _insert_job(self, job: DomainJob) -> None:
        classification = job.error_classification
        self._conn.execute(
            """
            INSERT INTO jobs (
              job_id, job_type, subject_type, subject_id,
              idempotency_key, status, scheduled_at, deadline_at,
              attempt_count, max_attempts, lease_owner, claim_token,
              lease_until, input_ref, input_hash, output_ref,
              output_hash, error_class, error_scope, runtime_ref,
              created_at, started_at, completed_at
            ) VALUES (
              ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
              ?, ?, ?, ?, ?, ?
            )
            """,
            (
                job.identity.job_id,
                job.identity.job_type,
                job.identity.subject_type.value,
                job.identity.subject_id,
                job.identity.idempotency_key,
                job.status.value,
                format_utc(job.scheduled_at),
                format_utc(job.deadline_at),
                job.attempt_count,
                job.max_attempts,
                job.lease_owner,
                job.claim_token,
                _format_optional_utc(job.lease_until),
                job.input_ref,
                job.input_hash,
                job.output_ref,
                job.output_hash,
                (
                    classification.error_class.value
                    if classification is not None
                    else None
                ),
                (
                    classification.error_scope.value
                    if classification is not None
                    else None
                ),
                job.runtime_ref,
                format_utc(job.created_at),
                _format_optional_utc(job.started_at),
                _format_optional_utc(job.completed_at),
            ),
        )

    def _to_job(self, row: sqlite3.Row) -> DomainJob:
        """Rebuild the immutable domain value, fail-closed on corruption."""
        try:
            return _decode_job(row)
        except (ValueError, TypeError, KeyError):
            # The decoder's rejection messages echo the rejected stored
            # value (enum, isoformat, and similar parsers include it).
            # The failure is raised only after this handler has exited,
            # so neither __cause__ nor __context__ can chain the
            # value-bearing rejection into any traceback or log
            # rendering; only the fixed secret-safe text surfaces.
            pass
        raise JobSnapshotCorruption(
            "a persisted job row does not reconstruct as a valid "
            "immutable DomainJob snapshot; corrupt rows are never "
            "normalized or repaired"
        )


def _require_initially_scheduled(job: DomainJob) -> None:
    """Accept only a snapshot the job-store create path can own.

    The ``DomainJob`` constructor already proves a ``scheduled`` snapshot
    carries no lease/start/completion/output/error evidence; the create
    path additionally requires a fresh attempt budget and no operational
    runtime provenance, so only an initially reachable job ever enters
    the store. Later lifecycle states arrive exclusively through the
    C2/C3 transition authorities.
    """
    if (
        job.status is not JobStatus.SCHEDULED
        or job.attempt_count != 0
        or job.runtime_ref is not None
    ):
        raise JobCreateRejection(
            "create accepts only an initially reachable scheduled job: "
            "actual scheduled status, attempt_count zero, and no lease, "
            "start, completion, output, error, or runtime evidence"
        )


def _decode_job(row: sqlite3.Row) -> DomainJob:
    """Strictly typed row -> ``DomainJob``; never coerces or repairs."""
    classification: ErrorClassification | None = None
    error_class = _optional_member(row, "error_class", ErrorClass)
    error_scope = _optional_member(row, "error_scope", ErrorScope)
    if error_class is not None or error_scope is not None:
        # A half-present pair fails closed inside the domain constructor.
        classification = ErrorClassification(
            error_class=error_class, error_scope=error_scope
        )
    return DomainJob(
        identity=JobIdentity(
            job_id=_row_text(row, "job_id"),
            job_type=_row_text(row, "job_type"),
            subject_type=JobSubjectType(_row_text(row, "subject_type")),
            subject_id=_row_text(row, "subject_id"),
            idempotency_key=_row_text(row, "idempotency_key"),
        ),
        status=JobStatus(_row_text(row, "status")),
        scheduled_at=_row_utc(row, "scheduled_at"),
        deadline_at=_row_utc(row, "deadline_at"),
        attempt_count=_row_int(row, "attempt_count"),
        max_attempts=_row_int(row, "max_attempts"),
        input_ref=_row_text(row, "input_ref"),
        input_hash=_row_text(row, "input_hash"),
        created_at=_row_utc(row, "created_at"),
        lease_owner=_optional_text(row, "lease_owner"),
        claim_token=_optional_text(row, "claim_token"),
        lease_until=_optional_utc(row, "lease_until"),
        output_ref=_optional_text(row, "output_ref"),
        output_hash=_optional_text(row, "output_hash"),
        error_classification=classification,
        runtime_ref=_optional_text(row, "runtime_ref"),
        started_at=_optional_utc(row, "started_at"),
        completed_at=_optional_utc(row, "completed_at"),
    )


def _require_text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def _row_text(row: sqlite3.Row, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(f"persisted jobs.{name} must be text")
    return value


def _optional_text(row: sqlite3.Row, name: str) -> str | None:
    value = row[name]
    return None if value is None else _row_text(row, name)


def _row_int(row: sqlite3.Row, name: str) -> int:
    value = row[name]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"persisted jobs.{name} must be an integer")
    return value


def _row_utc(row: sqlite3.Row, name: str) -> datetime:
    return _parse_stored_utc(name, _row_text(row, name))


def _parse_stored_utc(name: str, value: str) -> datetime:
    """Decode one stored job timestamp strictly as actual UTC.

    Job-store corruption is never normalized: a stored value carrying a
    non-zero UTC offset — or no offset at all — is rejected instead of
    being folded into an equivalent UTC datetime. The candidate store
    keeps its own shared decoder; this strictness is job-only in C1.
    """
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    offset = parsed.utcoffset()
    if offset is None:
        raise ValueError(f"persisted jobs.{name} must be timezone-aware")
    if offset != timedelta(0):
        raise ValueError(f"persisted jobs.{name} must be actual UTC")
    return parsed


def _optional_utc(row: sqlite3.Row, name: str) -> datetime | None:
    value = row[name]
    return None if value is None else _row_utc(row, name)


def _optional_member(
    row: sqlite3.Row, name: str, enum: type[StrEnum]
) -> StrEnum | None:
    value = row[name]
    return None if value is None else enum(value)


def _format_optional_utc(moment: datetime | None) -> str | None:
    return None if moment is None else format_utc(moment)
