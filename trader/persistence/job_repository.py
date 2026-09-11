"""Scheduled-job create/read/transition repository over the isolated
V3 store.

V3-02C1 substrate plus the V3-02C2 atomic transition/event authority,
the V3-02C3a owned-lease renewal edge, the V3-02C3b expired-lease
reclaim edge, and the V3-02C3c deadline/due scan with cross-row atomic
selection.
The ``jobs`` table is the current projection: one typed column per
``DomainJob`` field, ``job_id`` primary key, and a globally unique
job-level idempotency key. The ``job_transition_events`` table is the
append-only ledger: one canonical, kernel-proven event row per applied
transition, unique per-job sequence and per-job command key. The
``job_due_selections`` table is the V3-02C3c append-only selection
ledger: one row per globally unique selection key recording the
canonical request, its fingerprint, and the exact outcome — the empty
scan included.

The C1 API stays exactly ``create``/``get``/
``get_by_idempotency_key``:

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

C2 adds ``apply_transition``/``events``:

- ``apply_transition(job_id, command)`` opens ``BEGIN IMMEDIATE``,
  reloads and strictly decodes the current projection, proves the full
  ordered event chain and head projection, and only then decides the
  recorded command key: same semantics replays the validated stored
  record's original result, even after later advancement, with no
  write; different semantics is a typed fixed secret-safe conflict.
  A new key applies the pure B2 kernel and persists the event row and
  the compare-and-swapped projection atomically — SQL CAS on the job
  id, prior status, exact attempt count, null-safe prior lease owner,
  claim token, and lease expiry with rowcount one;
- ``events(job_id)`` returns the deterministic immutable typed read of
  the complete ordered ledger, strictly decoded and chain/head
  validated.

B2 fencing stays exactly the kernel's: attempt-owned kinds need the
exact current claim token and attempt, claim needs the full lease
triple, expire is tokenless. V3-02C3a adds the kernel's owned-lease
renewal edge (``renew`` claimed -> claimed and running -> running)
through the same atomic event/projection path with the CAS binding the
exact prior owner, token, and lease expiry: ``BEGIN IMMEDIATE``
serializes writers, so a later distinct-key renewal reloads the
committed head and strictly extends the current lease, and the
strengthened CAS is defense-in-depth — any unexpected projection
mutation between the validated read and the swap fails closed and
rolls the whole transaction back. V3-02C3b adds the kernel's
expired-lease reclaim edge (``reclaim`` claimed -> claimed and
running -> claimed) through the same unchanged path verbatim: the
command carries the complete new lease owner/token/until triple and no
prior-owner credential, the kernel enforces the expired lease, the
deadline, the rotated token, and the unconsumed attempt, and the same
CAS binds the exact expired prior lease triple — competing connections
serialize under ``BEGIN IMMEDIATE``, so two same-time distinct-key
reclaims cannot both win: the loser reloads the fresh active lease and
new attempt and fails closed, and a genuinely later command may
reclaim only after that newer lease also expires and another attempt
remains. The old owner is fenced twice after a reclaim (stale expected
attempt plus superseded token), and reusing the prior token for a
reclaim is itself rejected.

C3c adds the deadline/due read scan and the cross-row atomic
selection, both store/repository-only:

- ``due_jobs(occurred_at)`` is a read-only snapshot scan. It strictly
  reconstructs every persisted job row before eligibility is decided —
  a corrupt status/timestamp/counter cannot disappear from the
  authority scan through a SQL predicate — derives the eligible set in
  Python over decoded UTC datetimes, returns exactly the currently
  eligible nonterminal jobs in the deterministic total order
  ``(deadline_at, scheduled_at, job_id)``, validates the chains of
  every returned row, mutates nothing, and grants no ownership;
- ``select_due(request)`` is one ``BEGIN IMMEDIATE`` cross-row
  selection. A recorded selection key is replay: the strictly decoded
  stored request must fingerprint-match the incoming request (any
  semantic difference is a typed secret-safe conflict), a non-empty
  outcome strictly decodes its referenced event, validates the
  selected job's full chain/current head, and returns the originally
  recorded result; a ``none`` outcome returns the original ``None``
  with no rescan. A new key scans, picks the deterministic head,
  validates its chain, builds exactly one existing command (tokenless
  ``expire`` for an overdue winner, ``claim`` for a due scheduled one)
  from the request key and the selected snapshot's current attempt
  count, and commits event, projection, and selection outcome together
  — or appends one durable ``none`` outcome for an exact empty scan
  and commits no job/event change. If the earliest winner cannot
  accept the exact requested claim evidence the entire operation fails
  closed; a later row is never substituted, and no lease is ever
  clipped or normalized.

There is no scheduler/runtime wiring, lane/batch/capacity/fairness
policy, delete, or import/backfill in this slice.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from enum import StrEnum

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    JobTransitionResult,
    apply_job_transition,
)
from trader.persistence.errors import (
    JobCreateConflict,
    JobCreateRejection,
    JobDueSelectionConflict,
    JobDueSelectionCorruption,
    JobNotFound,
    JobProjectionConflict,
    JobSnapshotCorruption,
    JobTransitionConflict,
    V3StoreIdentityError,
)
from trader.persistence.job_due_selection import (
    JobDueSelectionOutcome,
    JobDueSelectionRecord,
    JobDueSelectionRequest,
    decode_job_due_selection,
    due_selection_order_key,
    encode_selection_request,
    is_due_selection_eligible,
    job_due_selection_semantic_fingerprint,
)
from trader.persistence.job_events import (
    JOB_TRANSITION_EVENT_SCHEMA_VERSION,
    JobTransitionEventRecord,
    decode_job_transition_event,
    encode_event_payloads,
    is_initially_reachable_snapshot,
    job_transition_semantic_fingerprint,
    validate_transition_chain,
)
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    require_utc,
)


class _JobRepositoryCapability:
    """Private construction token held only by :meth:`CandidateStore.open`."""

    __slots__ = ()


_JOB_REPOSITORY_CAPABILITY = _JobRepositoryCapability()


class JobRepository:
    """Create/read/transition persistence for the V3-02C1/C2 job store.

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

    # -- transitions (V3-02C2) ---------------------------------------------

    def apply_transition(
        self, job_id: str, command: JobTransition
    ) -> JobTransitionResult:
        """Apply one B2 lifecycle command atomically, with replay.

        ``BEGIN IMMEDIATE`` serializes writers, then the exact job is
        reloaded and strictly decoded. The corruption contract is
        proven before any replay or conflict decision, exactly as for a
        new key: the current projection is strictly decoded, the
        complete ordered event chain is decoded, and the chain and head
        are validated to agree — a mutated head or an undecodable
        current row fails closed on replay too and never returns a
        stale recorded result. A recorded command idempotency key for
        this job is then replay: when the validated record's
        fingerprint matches the command's semantics, the originally
        recorded result is returned with no write — even if the job has
        since advanced; different semantics under the same key is a
        typed fixed secret-safe conflict. A new key applies the pure
        kernel and persists the event row plus the compare-and-swapped
        projection in the one commit; the SQL CAS matches the job id,
        prior status, exact attempt count, and the null-safe prior
        lease owner, claim token, and lease expiry, and any rowcount
        other than one is a typed conflict that
        rolls everything back.
        """
        _require_text("job_id", job_id)
        if not isinstance(command, JobTransition):
            raise TypeError("apply_transition requires a JobTransition")
        fingerprint = job_transition_semantic_fingerprint(command)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._job_row(job_id)
            if row is None:
                raise JobNotFound(
                    "no job projection exists for the referenced job id in this store"
                )
            current = self._to_job(row)
            records = self._event_records(job_id)
            validate_transition_chain(job_id, records, current)
            replay = conn.execute(
                "SELECT * FROM job_transition_events "
                "WHERE job_id = ? AND idempotency_key = ?",
                (job_id, command.idempotency_key),
            ).fetchone()
            if replay is not None:
                # The replayed record is taken from the proven chain, so
                # the returned result is provably part of it.
                record = next(
                    record
                    for record in records
                    if record.idempotency_key == command.idempotency_key
                )
                if record.fingerprint != fingerprint:
                    raise JobTransitionConflict(
                        "the command idempotency key is already recorded "
                        "for this job with different semantic content"
                    )
                conn.execute("COMMIT")
                return record.result
            result = apply_job_transition(current, command)
            self._insert_transition_event(
                job_id,
                len(records) + 1,
                fingerprint,
                current,
                command,
                result,
            )
            self._cas_update_projection(current, result)
            conn.execute("COMMIT")
            return result
        except BaseException:
            self._rollback()
            raise

    def events(self, job_id: str) -> tuple[JobTransitionEventRecord, ...]:
        """Read the complete ordered transition ledger for one job.

        The deterministic immutable typed read: every persisted event
        row is strictly decoded through the canonical codec (unknown or
        noncanonical payload spellings, fingerprint mismatches, and
        kernel-disproven results fail closed) and the resulting chain
        is proven against the current projection — anchors, identity,
        adjacency, immutable fields, and head agreement included. An
        unknown job id is a typed not-found; a job with no transitions
        reads as the empty chain over its initial projection.
        """
        _require_text("job_id", job_id)
        conn = self._conn
        conn.execute("BEGIN")
        try:
            row = self._job_row(job_id)
            if row is None:
                raise JobNotFound(
                    "no job projection exists for the referenced job id in this store"
                )
            current = self._to_job(row)
            records = self._event_records(job_id)
            validate_transition_chain(job_id, records, current)
            conn.execute("COMMIT")
        except BaseException:
            self._rollback()
            raise
        return tuple(records)

    # -- deadline/due scan and cross-row selection (V3-02C3c) ----------------

    def due_jobs(self, occurred_at: datetime) -> tuple[DomainJob, ...]:
        """Read-only snapshot scan of the currently eligible jobs.

        Every persisted job row is strictly reconstructed before
        eligibility is decided, so a corrupt status, timestamp, or
        counter cannot disappear from the authority scan through a SQL
        predicate. Eligibility and the deterministic total order
        ``(deadline_at, scheduled_at, job_id)`` are derived in Python
        over decoded UTC datetimes; the chains of every returned row
        are validated. The scan mutates nothing, records nothing, and
        grants no ownership — it discovers eligible work across rows
        without choosing a winner.
        """
        require_utc("occurred_at", occurred_at)
        conn = self._conn
        conn.execute("BEGIN")
        try:
            due = self._scan_due(occurred_at)
            for job in due:
                job_id = job.identity.job_id
                validate_transition_chain(
                    job_id, self._event_records(job_id), job
                )
            conn.execute("COMMIT")
        except BaseException:
            self._rollback()
            raise
        return tuple(due)

    def select_due(
        self, request: JobDueSelectionRequest
    ) -> JobTransitionResult | None:
        """Atomically select and apply one cross-row winner, with replay.

        One ``BEGIN IMMEDIATE`` transaction. A recorded selection key
        is replay: the strictly decoded stored request must carry the
        incoming request's exact fingerprint (any semantic difference
        is a typed secret-safe conflict that changes nothing), a
        non-empty outcome strictly decodes its referenced event and
        validates the selected job's full chain/current head before
        returning the originally recorded result, and a ``none``
        outcome returns the original ``None`` — before or after later
        job creation or advancement, with no write and without
        selecting another row.

        A new key strictly decodes the cross-row snapshot, derives the
        eligible set and total order, and validates the selected job's
        complete event chain/head before any mutation. An overdue
        winner applies one tokenless ``expire`` carrying the request's
        explicit deadline classification; a due scheduled winner
        applies one ``claim`` with the request's exact lease triple.
        Either way the request key is the per-job command key, and
        event, compare-and-swapped projection, and selection outcome
        commit together — or all roll back. An exact empty scan appends
        one durable ``none`` outcome and commits no job/event change.
        If the earliest winner cannot accept the exact requested claim
        evidence the entire operation fails closed; a later row is
        never substituted.
        """
        if not isinstance(request, JobDueSelectionRequest):
            raise TypeError("select_due requires a JobDueSelectionRequest")
        fingerprint = job_due_selection_semantic_fingerprint(request)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            stored = conn.execute(
                "SELECT * FROM job_due_selections WHERE idempotency_key = ?",
                (request.idempotency_key,),
            ).fetchone()
            if stored is not None:
                record = decode_job_due_selection(stored)
                if record.fingerprint != fingerprint:
                    raise JobDueSelectionConflict(
                        "the selection idempotency key is already "
                        "recorded with different semantic content"
                    )
                if record.outcome == JobDueSelectionOutcome.NONE:
                    conn.execute("COMMIT")
                    return None
                result = self._replay_due_selection(record)
                conn.execute("COMMIT")
                return result

            due = self._scan_due(request.occurred_at)
            if not due:
                self._insert_due_selection(
                    request, fingerprint, JobDueSelectionOutcome.NONE, None
                )
                conn.execute("COMMIT")
                return None

            winner = due[0]
            job_id = winner.identity.job_id
            records = self._event_records(job_id)
            validate_transition_chain(job_id, records, winner)
            if any(
                record.idempotency_key == request.idempotency_key
                for record in records
            ):
                raise JobDueSelectionConflict(
                    "the selection idempotency key is already recorded "
                    "as a command key on the selected job's transition "
                    "chain"
                )
            overdue = winner.deadline_at <= request.occurred_at
            if overdue:
                command = JobTransition(
                    kind=JobTransitionKind.EXPIRE,
                    idempotency_key=request.idempotency_key,
                    expected_attempt_count=winner.attempt_count,
                    occurred_at=request.occurred_at,
                    error_classification=request.error_classification,
                )
                outcome = JobDueSelectionOutcome.EXPIRED
            else:
                command = JobTransition(
                    kind=JobTransitionKind.CLAIM,
                    idempotency_key=request.idempotency_key,
                    expected_attempt_count=winner.attempt_count,
                    occurred_at=request.occurred_at,
                    lease_owner=request.lease_owner,
                    claim_token=request.claim_token,
                    lease_until=request.lease_until,
                )
                outcome = JobDueSelectionOutcome.CLAIMED
            result = apply_job_transition(winner, command)
            event_id = self._insert_transition_event(
                job_id,
                len(records) + 1,
                job_transition_semantic_fingerprint(command),
                winner,
                command,
                result,
            )
            self._cas_update_projection(winner, result)
            self._insert_due_selection(request, fingerprint, outcome, event_id)
            conn.execute("COMMIT")
            return result
        except BaseException:
            self._rollback()
            raise

    # -- internals ----------------------------------------------------------

    def _rollback(self) -> None:
        if self._conn.in_transaction:
            self._conn.execute("ROLLBACK")

    def _job_row(self, job_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()

    def _event_records(self, job_id: str) -> list[JobTransitionEventRecord]:
        rows = self._conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? ORDER BY sequence",
            (job_id,),
        ).fetchall()
        return [decode_job_transition_event(row) for row in rows]

    def _scan_due(self, occurred_at: datetime) -> list[DomainJob]:
        """Strictly decode every job row and derive the eligible order.

        The whole cross-row snapshot is reconstructed through
        ``DomainJob`` first — never filtered through SQL predicates —
        then eligibility and the deterministic total order are decided
        in Python over the decoded UTC datetimes. A corrupt row
        anywhere in the store fails the scan, even a row that would
        never be eligible.
        """
        rows = self._conn.execute("SELECT * FROM jobs").fetchall()
        jobs = [self._to_job(row) for row in rows]
        eligible = [
            job for job in jobs if is_due_selection_eligible(job, occurred_at)
        ]
        eligible.sort(key=due_selection_order_key)
        return eligible

    def _replay_due_selection(
        self, record: JobDueSelectionRecord
    ) -> JobTransitionResult:
        """Prove the recorded outcome and return its original result.

        The request and the referenced event are strictly decoded (both
        fingerprints recomputed by their decoders), the selected job's
        full chain and current head are validated, the referenced event
        must be exactly the chain transition recorded under the
        selection key, and the event's kind, result status, and command
        evidence must match the declared outcome and the frozen
        request. A replay never returns stale unvalidated evidence.
        """
        row = self._conn.execute(
            "SELECT * FROM job_transition_events WHERE id = ?",
            (record.event_id,),
        ).fetchone()
        if row is None:
            raise JobDueSelectionCorruption(
                "the persisted selection references a transition event "
                "that does not exist"
            )
        event = decode_job_transition_event(row)
        job_id = event.job_id
        current_row = self._job_row(job_id)
        if current_row is None:
            raise JobDueSelectionCorruption(
                "the persisted selection references a job projection "
                "that does not exist"
            )
        current = self._to_job(current_row)
        records = self._event_records(job_id)
        validate_transition_chain(job_id, records, current)
        matches = [
            item
            for item in records
            if item.idempotency_key == record.idempotency_key
        ]
        if len(matches) != 1 or matches[0] != event:
            raise JobDueSelectionCorruption(
                "the persisted selection's referenced event is not the "
                "recorded transition of the selection key"
            )
        command = event.command
        request = record.request
        if record.outcome == JobDueSelectionOutcome.CLAIMED:
            if command.kind is not JobTransitionKind.CLAIM:
                raise JobDueSelectionCorruption(
                    "the persisted selection outcome does not match the "
                    "kind of its referenced transition event"
                )
            if event.result.result_status is not JobStatus.CLAIMED:
                raise JobDueSelectionCorruption(
                    "the persisted selection outcome does not match the "
                    "result of its referenced transition event"
                )
            if command.occurred_at != request.occurred_at or (
                command.lease_owner,
                command.claim_token,
                command.lease_until,
            ) != (
                request.lease_owner,
                request.claim_token,
                request.lease_until,
            ):
                raise JobDueSelectionCorruption(
                    "the referenced transition event was not built from "
                    "the frozen selection request"
                )
        else:
            if command.kind is not JobTransitionKind.EXPIRE:
                raise JobDueSelectionCorruption(
                    "the persisted selection outcome does not match the "
                    "kind of its referenced transition event"
                )
            if event.result.result_status is not JobStatus.EXPIRED:
                raise JobDueSelectionCorruption(
                    "the persisted selection outcome does not match the "
                    "result of its referenced transition event"
                )
            if (
                command.occurred_at != request.occurred_at
                or command.error_classification != request.error_classification
            ):
                raise JobDueSelectionCorruption(
                    "the referenced transition event was not built from "
                    "the frozen selection request"
                )
        return event.result

    def _insert_due_selection(
        self,
        request: JobDueSelectionRequest,
        fingerprint: str,
        outcome: str,
        event_id: int | None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO job_due_selections (
              idempotency_key, fingerprint, request_json, outcome,
              event_id, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request.idempotency_key,
                fingerprint,
                encode_selection_request(request),
                outcome,
                event_id,
                format_utc(datetime.now(UTC)),
            ),
        )

    def _insert_transition_event(
        self,
        job_id: str,
        sequence: int,
        fingerprint: str,
        prior_job: DomainJob,
        command: JobTransition,
        result: JobTransitionResult,
    ) -> int:
        prior_json, command_json, result_json = encode_event_payloads(
            prior_job, command, result
        )
        cursor = self._conn.execute(
            """
            INSERT INTO job_transition_events (
              schema_version, job_id, sequence, idempotency_key,
              fingerprint, prior_job_json, command_json, result_json,
              prior_status, result_status, prior_attempt_count,
              result_attempt_count, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                JOB_TRANSITION_EVENT_SCHEMA_VERSION,
                job_id,
                sequence,
                command.idempotency_key,
                fingerprint,
                prior_json,
                command_json,
                result_json,
                result.prior_status.value,
                result.result_status.value,
                result.prior_attempt_count,
                result.result_attempt_count,
                format_utc(datetime.now(UTC)),
            ),
        )
        return int(cursor.lastrowid)

    def _cas_update_projection(
        self, current: DomainJob, result: JobTransitionResult
    ) -> None:
        """Swap the projection to the result snapshot under ownership.

        The WHERE clause is the SQL half of the fencing contract: the
        job id, the prior status, the exact prior attempt count, the
        null-safe prior lease owner, claim token, and lease expiry
        (``IS`` compares NULL as a value; the stored expiry text is the
        same canonical spelling this module wrote, so text equality is
        datetime equality). The caller's ``BEGIN IMMEDIATE`` serializes
        writers, so an ordinary rival renewal never moves
        ``lease_until`` between the validated read and this swap: a
        later distinct-key renewal reloads the committed head and
        strictly extends the current lease. The owner/token/expiry
        binding is defense-in-depth for any unexpected projection
        mutation between that read and this update — a renewal changes
        neither status, attempt, nor token, so the exact owner and
        expiry are the edges that detect a lease-only mutation. Any
        rowcount other than one fails closed: the whole transaction —
        event row included — rolls back through the typed conflict.
        """
        job = result.job
        classification = job.error_classification
        cursor = self._conn.execute(
            """
            UPDATE jobs
            SET status = ?, attempt_count = ?, lease_owner = ?,
                claim_token = ?, lease_until = ?, output_ref = ?,
                output_hash = ?, error_class = ?, error_scope = ?,
                runtime_ref = ?, started_at = ?, completed_at = ?
            WHERE job_id = ? AND status = ? AND attempt_count = ?
              AND lease_owner IS ? AND claim_token IS ? AND lease_until IS ?
            """,
            (
                job.status.value,
                job.attempt_count,
                job.lease_owner,
                job.claim_token,
                _format_optional_utc(job.lease_until),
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
                _format_optional_utc(job.started_at),
                _format_optional_utc(job.completed_at),
                current.identity.job_id,
                current.status.value,
                current.attempt_count,
                current.lease_owner,
                current.claim_token,
                _format_optional_utc(current.lease_until),
            ),
        )
        if cursor.rowcount != 1:
            raise JobProjectionConflict(
                "the job projection changed before the transition "
                "could commit; the transition was not applied"
            )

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
    C2/C3 transition authorities. The same predicate anchors the first
    event of every persisted chain in :mod:`trader.persistence.job_events`.
    """
    if not is_initially_reachable_snapshot(job):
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
    keeps its own normalizing decoder; this strictness is job-only.
    """
    return parse_exact_utc(f"persisted jobs.{name}", value)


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
