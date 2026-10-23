"""Private exact registered-child never-STARTed EXPIRE transaction
writer and strict whole-batch verifier over the isolated V3 store
(V3-04V3d4c7c).

This module owns exactly one narrow write seam:
:meth:`SidecarChildExpireRepository.expire_sidecar_child_job`. It adds
no column, no migration, and no generic batch API, and it never calls
a nested transaction-owning public repository method: the generic
``JobRepository.create``/``apply_transition``/``select_due``
semantics, the V3-02 pure kernel, and every predecessor decoder stay
untouched. The EXPIRE transaction re-expresses the one V3-02
single-job transition replay — strict projection decode, complete
bounded event-chain proof, per-job command-key replay/conflict
decision, kernel application, one event insert, one fenced
compare-and-swapped projection update — over the same shared codecs
and kernel, inside this seam's own ``BEGIN IMMEDIATE``, with the
event-insert and CAS SQL reproduced verbatim from the V3-02 writer so
the generic repository file itself is never modified.

The generic kernel admits ``SCHEDULED -> EXPIRED``, ``CLAIMED ->
EXPIRED``, and ``RUNNING -> EXPIRED``; this seam authorizes only the
first two cases and adds no generic semantics. One ``BEGIN
IMMEDIATE`` transaction holds every decision. Inside it, the
occurrence registration, the exact persisted parent ``DomainJob``
projection, its complete bounded transition-event ledger, the
independently recomputed immutable parent fingerprint, the complete
bounded checkpoint chain, the complete bounded v14 binding batch, and
every child ``jobs`` projection with its complete bounded anchored
event chain are strictly reloaded and revalidated through the
unchanged predecessor decoders and pure validators — the same strict
reads and proofs as the d4c2 registration, d4c3 claim, d4c4 start,
and d4c7a/d4c7b lease writers, re-expressed over the same decoders
with this seam's own typed fixed failures. The persisted complete
binding batch must equal the freshly derived expected evidence
exactly — every column, every BLOB byte, the derived deterministic
binding id, and the one canonical batch ``registered_at`` — while
each live child projection is proven the valid head of its own
complete chain anchored exactly at the binding-encoded immutable
initial snapshot. Any corrupt, missing, partial, extra, divergent, or
cross-wired sibling or selected-child record fails closed before any
mutation.

The request names exactly one child: the requested id must resolve to
exactly one unit of the exact batch. There is no scan, pick,
ordering, ``due_jobs``, ``select_due``, batch expiry, or fallback to
a sibling. The caller's authority is exactly the redacted three-field
command — the named child id, the per-job idempotency key, and the
explicit UTC occurrence time — and nothing else: no attempt override,
lease owner/until, claim token, task, route, profile, output, runtime
reference, scheduler hint, or retry decision exists on that path.
The complete V3-02 ``EXPIRE`` command is derived inside this locked
transaction from the strictly decoded current child's attempt count,
the exact named key/time, and the one fixed
``ErrorClassification(DEADLINE_EXPIRED, TASK)`` the implementation
chooses; the caller controls neither the classification nor any
transition input besides those three fields.

A recorded command idempotency key whose derived semantic fingerprint
matches returns the originally recorded result read-only — with no
second event — but only after the recorded record itself is proven
one EXPIRE from a scheduled-or-claimed prior snapshot carrying
exactly ``DEADLINE_EXPIRED + TASK`` at an occurrence at or after the
deadline, with no earlier START in its prefix; the same key with
different semantics, or a recorded key that does not prove that
expire shape — a generic running-source expire, or a
start-then-expire key — is one typed fixed conflict. A new key never
reaches the kernel before the locked state gate proves the selected
child currently ``SCHEDULED`` or ``CLAIMED`` with no START event
anywhere in its validated anchored chain — a currently ``RUNNING``
child is always rejected here, so the generic kernel's running edge
is unreachable through this seam, and a child that started and later
returned to either allowed status is rejected by the complete-history
proof, never by the current projection alone — and the explicit
deadline gate requires the occurrence at or after the current hard
``deadline_at``, so nothing is ever written before the deadline. Only
then does the unchanged V3-02 ``expire`` kernel apply to the proven
current head, with no clock reading participating in any expire
decision; the one wall-clock value this seam writes is the existing
V3-02 ``recorded_at`` event persistence metadata stamped at the
insert, never an authority input. The one commit persists exactly one
event row and one fenced compare-and-swapped projection update: the
status becomes ``expired``, the attempt counter is unchanged, the
lease triple clears, ``completed_at`` binds the occurrence time, the
snapshot classification is exactly ``DEADLINE_EXPIRED + TASK``, and
no sibling, binding, parent, or checkpoint row is ever touched by the
write. No due selection, retry, backoff, dispatch, or capability
action ever follows, and this operation expires no other row.

A proven rollback of any failure returns the typed fixed non-commit
rejection or conflict; an unprovable commit or rollback outcome
returns the one fixed outcome-unknown failure resolved only by a
fresh strict read or an exact replay of the expire command — never an
automatic retry, a repair, or an inferred execution outcome. The
returned store outcome is redacted evidence of the one EXPIRE only
and is never a dispatch, retry, or selection credential.

This module performs no filesystem access and no publication
verification: input publication is a prerequisite durable fact proven
separately by the read-only d4b2b2b verifier seam before the
transaction begins, and the read-only d3c/d4c3/d4c4 structural/chain
views are never write authorization. Failures carry neither
``__cause__`` nor ``__context__`` values: no id, handle, token,
payload, hash, SQL text, or hostile exception text is ever exposed.
The repository is constructed only through the store factory's
private construction plumbing (no public accessor), is not exported
from the package public API, and imports only the standard library,
the public pure ``trader.jobs`` values and kernel, the existing
predecessor decoders/validators of the persistence layer, and the
frozen d4c2 batch values and deterministic binding-id derivation; it
imports no application module, no scheduler, no Agent, no Product
Control, no CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    JobTransitionResult,
    SidecarCheckpointRecord,
    apply_job_transition,
)
from trader.jobs.job_transitions import JobTransitionRejection
from trader.persistence.errors import (
    PersistenceError,
    SidecarChildExpireStoreConflict,
    SidecarChildExpireStoreRejection,
    SidecarChildExpireStoreUnknown,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    JOB_TRANSITION_EVENT_SCHEMA_VERSION,
    decode_job_transition_event,
    encode_event_payloads,
    job_transition_semantic_fingerprint,
    validate_transition_chain,
)
from trader.persistence.job_repository import decode_job_snapshot
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import format_utc, parse_exact_utc
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    decode_sidecar_checkpoint_row,
    decode_sidecar_occurrence_row,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_child_registration_store import (
    _BINDING_COLUMNS,
    SidecarChildRegistrationBatch,
    SidecarChildRegistrationUnit,
    _derive_binding_id,
)

#: The bounded read of one child's transition-event ledger: the same
#: documented parent proof budget the d4c2 writer restates for
#: children; one row beyond it is typed corruption.
_EVENT_READ_LIMIT = 65

#: One row beyond the frozen batch bound detects overflow before any
#: row is materialized (d3a bound, d4c2 read).
_READ_ROW_LIMIT = 65

#: One row beyond the fixed eight-cell checkpoint chain detects
#: overflow before any row is materialized.
_CHECKPOINT_READ_LIMIT = len(SIDECAR_CHECKPOINT_SEQUENCE) + 1

#: The one fixed classification every expire through this seam
#: carries: the caller controls neither class nor scope.
_DEADLINE_EXPIRED_TASK = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED,
    error_scope=ErrorScope.TASK,
)

_EXPIRE_ARGUMENT_TEXT = (
    "the exact child expire requires the exact complete derived "
    "registration batch, one bounded registered child job id, one "
    "bounded idempotency key, and one exact UTC occurrence time"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the exact child expire references a sidecar occurrence "
    "that is not registered in this store"
)

_SCENE_CORRUPT_TEXT = (
    "the persisted occurrence, parent projection, event chain, or "
    "checkpoint chain of the expire does not reconstruct as its "
    "canonical frozen truth; corrupt rows are never normalized or "
    "repaired"
)

_PARENT_MISMATCH_TEXT = (
    "the persisted parent of the expire occurrence is not the exact "
    "durable parent the genuine completion binds"
)

_SOURCE_MISMATCH_TEXT = (
    "the persisted checkpoint chain does not carry the exact sequence-4 "
    "spawn completion of the genuine source"
)

_EXISTING_BATCH_CORRUPT_TEXT = (
    "the persisted child-registration rows of the occurrence are beyond "
    "the frozen batch bound; corrupt rows are never truncated or "
    "repaired"
)

_BATCH_CONFLICT_TEXT = (
    "the persisted child-registration batch of the occurrence is "
    "partial, divergent, or corrupt, or a child projection does not "
    "reconstruct as the valid head of its complete anchored chain; a "
    "batch is never repaired, completed, replaced, or adopted"
)

_CHILD_NOT_IN_BATCH_TEXT = (
    "the requested child job id does not name exactly one unit of the "
    "exact complete registration batch; no sibling is ever substituted, "
    "scanned, or picked"
)

_STATE_REJECTION_TEXT = (
    "the named child is not expirable: only one currently scheduled or "
    "claimed child is ever expired, and a running, terminal, malformed, "
    "or invalid-status child is rejected before the kernel is ever "
    "applied"
)

_PRIOR_START_TEXT = (
    "the complete anchored history of the named child contains a START "
    "event; a child that ever started is never expired through this "
    "seam, whatever its current projection says"
)

_BEFORE_DEADLINE_TEXT = (
    "the expire occurrence time precedes the named child's hard "
    "deadline; a child is never expired before its deadline_at"
)

_EXPIRE_CONFLICT_TEXT = (
    "the expire command idempotency key is already recorded for the "
    "named child with different semantic content"
)

_REPLAY_NOT_EXPIRE_TEXT = (
    "the recorded command key of the named child does not prove one "
    "expire from a scheduled-or-claimed prior snapshot with exactly "
    "DEADLINE_EXPIRED and TASK at or after the deadline and no earlier "
    "start in its prefix"
)

_KERNEL_REJECTION_TEXT = (
    "the unchanged V3-02 expire kernel rejected the named child; the "
    "command time, deadline boundary, attempt count, or current state "
    "is not an exact expire"
)

_PROJECTION_CONFLICT_TEXT = (
    "the child projection changed before the expire could commit; the "
    "expire was not applied"
)

_INSERT_FAILED_TEXT = (
    "the child expire insert failed before commit; a proven rollback "
    "left no expire event or projection change"
)

_UNKNOWN_TEXT = (
    "the child expire commit outcome is unknown; no disposition is "
    "returned and durable state must be resolved only by a fresh "
    "strict read or an exact replay of the expire command"
)

_TYPE_ERROR_TEXT = (
    "expire_sidecar_child_job requires the exact complete "
    "SidecarChildRegistrationBatch, one bounded registered child job "
    "id, one bounded idempotency key, and one exact UTC occurrence "
    "time"
)

#: Private sentinel marking an expire transaction whose outcome must be
#: decided only after its except handlers have finished: the typed
#: failure is raised in normal flow, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_EXPIRE_FAILED = object()


class SidecarChildExpireDisposition(StrEnum):
    """The closed expire disposition of the one named-child operation.

    ``EXPIRED`` states that exactly one EXPIRE event and one fenced
    compare-and-swapped projection update for the named
    never-started child committed together in one transaction after
    every proof passed: the status became ``expired``, the attempt
    counter stayed unchanged, the lease triple cleared, and the
    snapshot classification is exactly ``DEADLINE_EXPIRED + TASK``.
    ``EXACT_REPLAY`` states that a recorded expire command key whose
    derived semantic fingerprint matches — the recorded record itself
    proven one EXPIRE from a scheduled-or-claimed prior snapshot with
    exactly ``DEADLINE_EXPIRED + TASK`` at or after the deadline and
    no earlier START in its prefix — returned the originally recorded
    result read-only, with no second event. The closed vocabulary
    holds exactly these two members; the outcome proves the one
    deadline expiry only and grants no execution or runtime result,
    provider/Agent outcome, retry, dispatch, scheduling,
    due-selection, child-completion, parent, aggregate, GREEN,
    Product Control, approval, or trading authority.
    """

    EXPIRED = "expired"
    EXACT_REPLAY = "exact_replay"


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildExpireStoreOutcome:
    """The one immutable persisted EXPIRE outcome of the transaction.

    Carries the closed disposition, the occurrence, the named child
    job id, and the exact ``JobTransitionResult`` of the applied or
    replayed V3-02 EXPIRE. It is redacted evidence of the one deadline
    expiry; its fixed ``repr`` exposes no value, it is never a
    dispatch or selection credential, and it grants no execution
    result, retry, or completion authority.
    """

    disposition: SidecarChildExpireDisposition
    occurrence_id: str
    child_job_id: str
    result: JobTransitionResult

    _REPR_TEXT = "<sidecar child expire store outcome>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildExpireDisposition:
            raise ValueError(_EXPIRE_ARGUMENT_TEXT) from None
        for name in ("occurrence_id", "child_job_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or len(value) > 256:
                raise ValueError(_EXPIRE_ARGUMENT_TEXT) from None
        if type(self.result) is not JobTransitionResult:
            raise ValueError(_EXPIRE_ARGUMENT_TEXT) from None
        if self.result.job.identity.job_id != self.child_job_id:
            raise ValueError(_EXPIRE_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


class _ChildExpireRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_CHILD_EXPIRE_REPOSITORY_CAPABILITY = _ChildExpireRepositoryCapability()


class SidecarChildExpireRepository:
    """The one exact registered-child never-STARTed EXPIRE writer.

    Constructed only by the ``CandidateStore`` factory's private
    construction plumbing, which shares the connection
    ``CandidateStore.open`` already validated, migrated, and
    foreign-key-enabled. The private capability token is a naming
    convention that can be imported, so construction itself fails
    closed as well. The repository exposes exactly one public expire
    method, performs no scan, selection, scheduling, claim, renew,
    reclaim, or dispatch, expires no child whose history ever held a
    START event and no child before its hard deadline, and connects
    to no scheduler, runtime, or provider surface.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _ChildExpireRepositoryCapability | None = None,
    ) -> None:
        if capability is not _CHILD_EXPIRE_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarChildExpireRepository is constructed only "
                "through the CandidateStore factory's private "
                "construction plumbing, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarChildExpireRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the one exact named-child EXPIRE --------------------------------

    def expire_sidecar_child_job(
        self,
        batch: SidecarChildRegistrationBatch,
        child_job_id: str,
        idempotency_key: str,
        occurred_at: datetime,
    ) -> SidecarChildExpireStoreOutcome:
        """Expire or exactly replay one explicitly named registered
        never-started child at or after its hard deadline.

        One ``BEGIN IMMEDIATE`` transaction performs the strict
        durable whole-batch reload and proof, resolves the requested
        id to exactly one unit of the exact complete persisted batch,
        proves that child's complete event chain and current head,
        derives the complete V3-02 EXPIRE command inside the lock
        from the strictly decoded current attempt count, the exact
        named key/time, and the fixed ``DEADLINE_EXPIRED + TASK``
        classification, decides the recorded command key, and — on
        the new-key path only, after the
        scheduled-or-claimed/no-START state gate and the hard-deadline
        gate — applies the unchanged EXPIRE kernel and persists
        exactly one event row and one fenced compare-and-swapped
        projection update before the one commit. A proven rollback of
        any failure returns the typed fixed non-commit rejection or
        conflict; an unprovable commit or rollback outcome returns
        the one fixed outcome-unknown failure. No retry, repair,
        sibling fallback, running-child expiry, due selection, or
        dispatch ever follows.
        """
        if (
            type(batch) is not SidecarChildRegistrationBatch
            or not _proves_own_shape(
                lambda: SidecarChildRegistrationBatch.__post_init__(batch)
            )
            or not _is_bounded_text(child_job_id)
            or not _is_bounded_text(idempotency_key)
            or type(occurred_at) is not datetime
            or occurred_at.utcoffset() != timedelta(0)
        ):
            # The fence's one typed failure is raised in normal flow —
            # no value-bearing shape rejection survives as a hidden
            # cause or context.
            raise TypeError(_TYPE_ERROR_TEXT) from None
        outcome: object = _EXPIRE_FAILED
        failure: BaseException | None = None
        begun = False
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            begun = True
            result = self._expire_locked(
                batch, child_job_id, idempotency_key, occurred_at
            )
            self._commit()
            outcome = result
        except sqlite3.IntegrityError:
            # Under the write lock and the just-proven chain, an
            # integrity failure at the insert boundary is, after a
            # proven rollback, the typed fixed conflict with nothing
            # persisted.
            if self._rollback_proven(begun):
                failure = SidecarChildExpireStoreConflict(_EXPIRE_CONFLICT_TEXT)
            else:
                failure = SidecarChildExpireStoreUnknown(_UNKNOWN_TEXT)
        except PersistenceError as caught:
            # A proven rollback preserves the typed category; an
            # unprovable commit or rollback outcome becomes the one
            # fixed unknown failure. Both are raised only after this
            # handler has finished, so no value-bearing error can
            # survive as a hidden cause or context.
            if self._rollback_proven(begun):
                failure = caught
            else:
                failure = SidecarChildExpireStoreUnknown(_UNKNOWN_TEXT)
        except Exception:
            if self._rollback_proven(begun):
                failure = SidecarChildExpireStoreRejection(_INSERT_FAILED_TEXT)
            else:
                failure = SidecarChildExpireStoreUnknown(_UNKNOWN_TEXT)
        except BaseException:
            self._rollback_quiet()
            raise
        if outcome is _EXPIRE_FAILED:
            assert failure is not None
            raise failure from None
        return outcome  # type: ignore[return-value]

    # -- the locked decision flow ------------------------------------------

    def _expire_locked(
        self,
        batch: SidecarChildRegistrationBatch,
        child_job_id: str,
        idempotency_key: str,
        occurred_at: datetime,
    ) -> SidecarChildExpireStoreOutcome:
        """Prove the whole batch and expire the one named child."""

        scene = self._durable_scene(batch.occurrence_id)
        self._prove_scene_agreement(batch, scene)
        rows = self._existing_binding_rows(batch.occurrence_id)
        heads = self._prove_complete_batch(batch, rows)
        selected = self._resolve_named_child(batch, child_job_id)
        unit, current, records = heads[selected]
        # The one derived command: the exact named key/time, the
        # strictly decoded current attempt count as the stale guard,
        # and the one fixed classification. The caller supplied
        # nothing else, and nothing here reads a clock.
        command = self._derived_expire_command(
            current, idempotency_key, occurred_at
        )
        fingerprint = job_transition_semantic_fingerprint(command)
        replay = next(
            (
                record
                for record in records
                if record.idempotency_key == idempotency_key
            ),
            None,
        )
        if replay is not None:
            # The replayed record is taken from the proven chain, so
            # the returned result is provably part of it — with no
            # second event. The recorded record must itself prove one
            # EXPIRE from a scheduled-or-claimed prior snapshot with
            # exactly DEADLINE_EXPIRED + TASK at or after the deadline
            # and no earlier START in its prefix: a generic
            # running-source expire, or a start-then-expire key, is
            # never replay authority here.
            if replay.fingerprint != fingerprint:
                raise SidecarChildExpireStoreConflict(
                    _EXPIRE_CONFLICT_TEXT
                ) from None
            if not self._proves_recorded_expire(replay, records):
                raise SidecarChildExpireStoreConflict(
                    _REPLAY_NOT_EXPIRE_TEXT
                ) from None
            return self._outcome(
                SidecarChildExpireDisposition.EXACT_REPLAY,
                batch,
                unit,
                replay.result,
            )
        self._prove_expirable_child(current, records, occurred_at)
        result = self._apply_expire_kernel(current, command)
        self._insert_transition_event(
            unit.child_job.identity.job_id,
            len(records) + 1,
            fingerprint,
            current,
            command,
            result,
        )
        self._cas_update_projection(current, result)
        return self._outcome(
            SidecarChildExpireDisposition.EXPIRED, batch, unit, result
        )

    def _durable_scene(
        self, occurrence_id: str
    ) -> tuple[DomainJob, str, tuple[SidecarCheckpointRecord, ...]]:
        """Strictly reload the occurrence, parent chain, and checkpoints.

        The same strict reads and predecessor decoders/validators as
        the d4c2 registration, d4c3 claim, d4c4 start, and d4c7a/d4c7b
        lease writers and the read-only durable scene seams, inside
        this transaction's write lock: the registration row, the
        parent ``jobs`` projection, the complete bounded
        transition-event ledger with its anchored chain proof, the
        independently recomputed immutable parent fingerprint, and the
        complete bounded checkpoint chain with its fixed-order lineage
        proof.
        """

        conn = self._conn
        registration_row = conn.execute(
            "SELECT * FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        ).fetchone()
        if registration_row is None:
            raise SidecarChildExpireStoreRejection(_ABSENT_OCCURRENCE_TEXT) from None
        decoded = _strictly(lambda: decode_sidecar_occurrence_row(registration_row))
        _, _, parent_job_id, stored_fingerprint, _ = decoded
        job_row = conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (parent_job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarChildExpireStoreConflict(_SCENE_CORRUPT_TEXT) from None
        parent_job = _strictly(lambda: decode_job_snapshot(job_row))
        event_rows = conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (parent_job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildExpireStoreConflict(_SCENE_CORRUPT_TEXT) from None
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows]
        )
        _strictly(lambda: validate_transition_chain(parent_job_id, records, parent_job))
        if (
            _strictly(lambda: daily_review_sidecar_parent_fingerprint(parent_job))
            != stored_fingerprint
        ):
            raise SidecarChildExpireStoreConflict(_SCENE_CORRUPT_TEXT) from None
        checkpoint_rows = conn.execute(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence LIMIT ?",
            (occurrence_id, _CHECKPOINT_READ_LIMIT),
        ).fetchall()
        if len(checkpoint_rows) >= _CHECKPOINT_READ_LIMIT:
            raise SidecarChildExpireStoreConflict(_SCENE_CORRUPT_TEXT) from None
        checkpoints = _strictly(
            lambda: tuple(
                decode_sidecar_checkpoint_row(
                    row,
                    occurrence_id=occurrence_id,
                    parent_job_id=parent_job_id,
                )
                for row in checkpoint_rows
            )
        )
        _strictly(
            lambda: validate_sidecar_checkpoint_chain(
                checkpoints,
                occurrence_id=occurrence_id,
                parent_job_id=parent_job_id,
                parent_job=parent_job,
            )
        )
        return parent_job, stored_fingerprint, checkpoints

    def _prove_scene_agreement(
        self,
        batch: SidecarChildRegistrationBatch,
        scene: tuple[DomainJob, str, tuple[SidecarCheckpointRecord, ...]],
    ) -> None:
        """Prove the durable scene is the genuine completion's own."""

        parent_job, stored_fingerprint, checkpoints = scene
        identity = parent_job.identity
        if (
            identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE
            or identity.subject_type is not JobSubjectType.OCCURRENCE
            or identity.subject_id != batch.occurrence_id
            or identity.job_id != batch.parent_job_id
            or stored_fingerprint != batch.parent_job_fingerprint
        ):
            raise SidecarChildExpireStoreConflict(_PARENT_MISMATCH_TEXT) from None
        if not any(record == batch.source_checkpoint for record in checkpoints):
            raise SidecarChildExpireStoreConflict(_SOURCE_MISMATCH_TEXT) from None

    def _existing_binding_rows(self, occurrence_id: str) -> list[dict]:
        """The bounded occurrence-scoped binding rows, decoded as-is."""

        rows = self._conn.execute(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
        ).fetchall()
        if len(rows) >= _READ_ROW_LIMIT:
            raise SidecarChildExpireStoreConflict(
                _EXISTING_BATCH_CORRUPT_TEXT
            ) from None
        return [{column: row[column] for column in _BINDING_COLUMNS} for row in rows]

    def _prove_complete_batch(
        self,
        batch: SidecarChildRegistrationBatch,
        rows: list[dict],
    ) -> list[tuple[SidecarChildRegistrationUnit, DomainJob, list]]:
        """Prove the persisted complete batch and every child head.

        Every persisted binding row must equal the freshly derived
        expected evidence exactly — every column, every BLOB byte, the
        derived deterministic binding id, and the one canonical batch
        ``registered_at`` — and every child ``jobs`` row must exist
        and be proven the valid head of its own complete bounded event
        chain anchored exactly at the binding-encoded immutable
        initial snapshot. Unlike the d4c2 exact-replay proof, a live
        child projection may legitimately have advanced past that
        initial snapshot: the binding BLOB and the chain anchor carry
        the initial truth and the chain proof carries the current one.
        """

        if len(rows) != len(batch.units):
            raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        registered_at = rows[0]["registered_at"]
        if not _is_bounded_text(registered_at):
            raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        _strictly(
            lambda: _canonical_registered_at(registered_at),
            _BATCH_CONFLICT_TEXT,
        )
        heads: list[tuple[SidecarChildRegistrationUnit, DomainJob, list]] = []
        for unit, row in zip(batch.units, rows):
            expected = dict(unit.row)
            expected["binding_id"] = _derive_binding_id(
                batch.occurrence_id,
                batch.source_checkpoint.checkpoint_id,
                unit.row["unit_ordinal"],
                unit.row["child_job_id"],
            )
            expected["registered_at"] = registered_at
            if any(row[key] != value for key, value in expected.items()):
                raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
            heads.append(self._prove_child_head(unit))
        return heads

    def _prove_child_head(
        self, unit: SidecarChildRegistrationUnit
    ) -> tuple[SidecarChildRegistrationUnit, DomainJob, list]:
        """Prove one child's current projection and anchored chain.

        Two independent proofs: the binding-anchor proof — the chain,
        or with no events at all the current projection itself, sits
        exactly on the immutable initial ``SCHEDULED`` snapshot the
        d4c2 binding row encodes, so a drifted current snapshot over
        an empty ledger or an internally valid chain anchored at a
        foreign initially-reachable snapshot is typed corruption
        never expirable — and the unchanged chain proof — complete
        ordered anchored continuity with head-equals-projection
        agreement. A child that legitimately advanced keeps its first
        event anchored at the exact initial snapshot, so advancement
        stays legal.
        """

        job_id = unit.child_job.identity.job_id
        job_row = self._conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        current = _strictly(lambda: decode_job_snapshot(job_row), _BATCH_CONFLICT_TEXT)
        event_rows = self._conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _BATCH_CONFLICT_TEXT,
        )
        if records:
            if records[0].prior_job != unit.child_job:
                raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        elif current != unit.child_job:
            raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        _strictly(
            lambda: validate_transition_chain(job_id, records, current),
            _BATCH_CONFLICT_TEXT,
        )
        return unit, current, records

    def _resolve_named_child(
        self, batch: SidecarChildRegistrationBatch, child_job_id: str
    ) -> int:
        """Resolve the requested id to exactly one unit of the batch."""

        matches = [
            index
            for index, unit in enumerate(batch.units)
            if unit.row["child_job_id"] == child_job_id
        ]
        if len(matches) != 1:
            raise SidecarChildExpireStoreRejection(_CHILD_NOT_IN_BATCH_TEXT) from None
        return matches[0]

    def _derived_expire_command(
        self, current: DomainJob, idempotency_key: str, occurred_at: datetime
    ) -> JobTransition:
        """Derive the one complete V3-02 EXPIRE command inside the lock.

        The stale guard is the strictly decoded current attempt count
        of the proven head — never a caller input — and the
        classification is the one fixed ``DEADLINE_EXPIRED + TASK``
        pair; the kind, key, and occurrence time are the exact
        named-command fields. Construction is fenced behind the typed
        fixed rejection so no value-bearing shape rejection can
        survive as a hidden cause or context, though the fenced
        arguments already satisfy the frozen command contract.
        """

        return _strictly(
            lambda: JobTransition(
                kind=JobTransitionKind.EXPIRE,
                idempotency_key=idempotency_key,
                expected_attempt_count=current.attempt_count,
                occurred_at=occurred_at,
                error_classification=_DEADLINE_EXPIRED_TASK,
            ),
            _TYPE_ERROR_TEXT,
        )

    def _proves_recorded_expire(self, replay, records: list) -> bool:
        """Whether one proven chain record is expire replay authority.

        The recorded event must itself prove EXPIRE from a
        scheduled-or-claimed prior snapshot with exactly the fixed
        ``DEADLINE_EXPIRED + TASK`` classification at an occurrence at
        or after the immutable deadline, and no earlier record of the
        validated chain may be a START: the kind, prior status,
        classification, and times are read off the kernel-replayed
        record, and every earlier record of the validated chain is
        scanned for a START. A recorded generic running-source expire,
        a differently scoped classification, or a start-then-expire
        key is never exact-replay authority for this seam even when
        its fingerprint matches.
        """

        if (
            replay.result.kind is not JobTransitionKind.EXPIRE
            or replay.result.prior_status
            not in (JobStatus.SCHEDULED, JobStatus.CLAIMED)
            or replay.result.error_classification != _DEADLINE_EXPIRED_TASK
            or replay.result.occurred_at < replay.result.job.deadline_at
        ):
            return False
        return not any(
            record.result.kind is JobTransitionKind.START
            for record in records[: replay.sequence - 1]
        )

    def _prove_expirable_child(
        self, current: DomainJob, records: list, occurred_at: datetime
    ) -> None:
        """Prove the named child is one currently scheduled-or-claimed
        never-started child at or after its hard deadline.

        This is the fresh-mutation state gate the ADR places before
        the kernel: the current projection must be exactly
        ``SCHEDULED`` or ``CLAIMED`` — a currently ``RUNNING`` child
        is always rejected here, regardless of lease expiry or
        history, so the generic kernel's running edge is unreachable
        through this seam, and every terminal or other status is
        rejected likewise — no event in the complete validated
        anchored chain may be a START, so a child that started and
        later returned to either allowed status through any edge is
        refused by its history, never by its current projection alone
        — and the explicit occurrence time must sit at or after the
        current hard ``deadline_at``, so nothing is ever written
        before the deadline.
        """

        if current.status not in (JobStatus.SCHEDULED, JobStatus.CLAIMED):
            raise SidecarChildExpireStoreRejection(_STATE_REJECTION_TEXT) from None
        if any(
            record.result.kind is JobTransitionKind.START for record in records
        ):
            raise SidecarChildExpireStoreRejection(_PRIOR_START_TEXT) from None
        if occurred_at < current.deadline_at:
            raise SidecarChildExpireStoreRejection(_BEFORE_DEADLINE_TEXT) from None

    def _apply_expire_kernel(
        self, current: DomainJob, command: JobTransition
    ) -> JobTransitionResult:
        """Apply the unchanged V3-02 EXPIRE kernel to the proven head.

        Every deadline, occurrence-time, and evidence relation is the
        kernel's own, evaluated from the explicit command time;
        nothing is derived, clipped, selected, claimed, started, or
        dispatched here, and the pure kernel application itself reads
        no clock — the only wall-clock value on the write path is the
        existing V3-02 ``recorded_at`` event metadata stamped later at
        the insert seam, persistence bookkeeping that is never an
        authority input. The state and deadline gates have already
        proven the scheduled-or-claimed never-started head at or after
        the deadline, so the kernel's running edge is unreachable
        here. Every typed kernel rejection is normalized to the one
        fixed value-free expire rejection, raised only after the
        handler has finished so neither ``__cause__`` nor
        ``__context__`` can carry the kernel's rejection.
        """

        try:
            return apply_job_transition(current, command)
        except JobTransitionRejection:
            pass
        raise SidecarChildExpireStoreRejection(_KERNEL_REJECTION_TEXT) from None

    def _outcome(
        self,
        disposition: SidecarChildExpireDisposition,
        batch: SidecarChildRegistrationBatch,
        unit: SidecarChildRegistrationUnit,
        result: JobTransitionResult,
    ) -> SidecarChildExpireStoreOutcome:
        """Assemble the one immutable expire outcome.

        The typed failure is raised only after the handler has
        finished, so neither ``__cause__`` nor ``__context__`` can
        carry a value-bearing construction rejection.
        """

        try:
            outcome = SidecarChildExpireStoreOutcome(
                disposition=disposition,
                occurrence_id=batch.occurrence_id,
                child_job_id=unit.child_job.identity.job_id,
                result=result,
            )
        except ValueError:
            outcome = None
        if outcome is None:
            raise SidecarChildExpireStoreConflict(_BATCH_CONFLICT_TEXT) from None
        return outcome

    # -- the verbatim V3-02 event/projection persistence -------------------

    def _insert_transition_event(
        self,
        job_id: str,
        sequence: int,
        fingerprint: str,
        prior_job: DomainJob,
        command: JobTransition,
        result: JobTransitionResult,
    ) -> int:
        """Insert the one EXPIRE event row; SQL verbatim from V3-02."""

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
        """Swap the projection to the result snapshot under the fence.

        The WHERE clause is the SQL half of the unchanged V3-02
        fencing contract, reproduced verbatim: the job id, the prior
        status, the exact prior attempt count, and the null-safe prior
        lease owner, claim token, and lease expiry (``IS`` compares
        NULL as a value, so the same fence holds the all-null lease of
        a scheduled child and the complete triple of a claimed one;
        the stored expiry text is the same canonical spelling this
        seam's writers produce, so text equality is datetime
        equality). This seam's ``BEGIN IMMEDIATE`` serializes writers;
        the identity binding is defense-in-depth for any unexpected
        projection mutation between the validated read and this swap.
        Any rowcount other than one fails closed: the whole
        transaction — event row included — rolls back through the
        typed conflict.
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
            raise SidecarChildExpireStoreConflict(_PROJECTION_CONFLICT_TEXT)

    # -- the transaction boundary helpers -----------------------------------

    def _commit(self) -> None:
        """The one transaction commit seam.

        Narrow and private like the registration writer's: the sole
        ``COMMIT`` of the expire transaction routes through here so
        the commit boundary itself is one named step of this
        repository, with the rollback/unknown guarantees living
        unchanged in the handlers around it.
        """

        self._conn.execute("COMMIT")

    def _rollback_proven(self, begun: bool) -> bool:
        """Attempt one rollback; ``True`` only when non-commit is proven.

        A transaction that never opened provably committed nothing. An
        open transaction is rolled back and proven closed; a
        transaction that already ended without this rollback — a
        failed commit whose landing state cannot be proven — is never
        reported as a proven non-commit, so the caller keeps the
        outcome-unknown failure.
        """

        if not begun:
            return True
        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            else:
                return False
            return not self._conn.in_transaction
        except sqlite3.Error:
            return False

    def _rollback_quiet(self) -> None:
        """Best-effort rollback that never replaces the primary failure."""

        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass


# -- fixed helpers -----------------------------------------------------------


def _proves_own_shape(step) -> bool:
    """Whether one frozen value's own shape revalidation passes.

    The thunk re-runs a frozen value's ``__post_init__`` shape proof;
    the boolean keeps the caller's typed failure in normal flow so no
    value-bearing shape rejection can survive as a hidden cause or
    context.
    """

    try:
        step()
    except Exception:
        return False
    return True


def _strictly(step, text: str = _SCENE_CORRUPT_TEXT):
    """Run one pure decode/validate step; normalize every failure.

    The thunk performs no SQL, so only present-data failures reach
    this fence. The typed fixed-text conflict is raised only after the
    handler has finished, so neither ``__cause__`` nor ``__context__``
    can carry the underlying value-bearing rejection.
    """

    try:
        return step()
    except Exception:
        pass
    raise SidecarChildExpireStoreConflict(text) from None


def _canonical_registered_at(value: str) -> datetime:
    """Decode one persisted registration timestamp canonically.

    The stored text must decode as exact actual UTC and re-encode
    to the identical canonical spelling the d4c2 writer produced; any
    drift is raised for the caller's typed corruption fence to
    normalize.
    """

    parsed = parse_exact_utc("registered_at", value)
    if format_utc(parsed) != value:
        raise ValueError("noncanonical registered_at") from None
    return parsed


def _format_optional_utc(moment: datetime | None) -> str | None:
    return None if moment is None else format_utc(moment)


def _is_bounded_text(value: object) -> bool:
    return type(value) is str and bool(value.strip()) and len(value) <= 256
