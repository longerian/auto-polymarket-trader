"""Private exact registered-child START transaction writer and strict
whole-batch verifier over the isolated V3 store (V3-04V3d4c4).

This module owns exactly one narrow write seam:
:meth:`SidecarChildStartRepository.start_sidecar_child_job`. It adds
no column, no migration, and no generic batch API, and it never calls
a nested transaction-owning public repository method: the generic
``JobRepository.create``/``apply_transition``/``select_due``
semantics, the V3-02 pure kernel, and every predecessor decoder stay
untouched. The START transaction re-expresses the one V3-02
single-job transition replay — strict projection decode, complete
bounded event-chain proof, per-job command-key replay/conflict
decision, kernel application, one event insert, one compare-and-swapped
projection update — over the same shared codecs and kernel, inside
this seam's own ``BEGIN IMMEDIATE``, with the event-insert and CAS
SQL reproduced verbatim from the V3-02 writer so the generic
repository file itself is never modified.

One ``BEGIN IMMEDIATE`` transaction holds every decision. Inside it,
the occurrence registration, the exact persisted parent ``DomainJob``
projection, its complete bounded transition-event ledger, the
independently recomputed immutable parent fingerprint, the complete
bounded checkpoint chain, the complete bounded v14 binding batch, and
every child ``jobs`` projection with its complete bounded anchored
event chain are strictly reloaded and revalidated through the
unchanged predecessor decoders and pure validators — the same strict
reads and proofs as the d4c2 registration and d4c3 claim writers,
re-expressed over the same decoders with this seam's own typed fixed
failures. The persisted complete binding batch must equal the freshly
derived expected evidence exactly — every column, every BLOB byte, the
derived deterministic binding id, and the one canonical batch
``registered_at`` — while each live child projection is proven the
valid head of its own complete chain anchored exactly at the
binding-encoded immutable initial snapshot: a child may legitimately
have advanced past that initial snapshot, and a drifted projection
over an empty ledger or an internally valid chain anchored at a
foreign snapshot is typed corruption. Any corrupt, missing, partial,
extra, divergent, or cross-wired sibling or selected-child record
fails closed before any mutation.

The request names exactly one child: the requested id must resolve to
exactly one unit of the exact batch. There is no scan, pick,
ordering, ``due_jobs``, ``select_due``, batch start, or fallback to a
sibling. The named child is then started under the unchanged V3-02
rules: a recorded command idempotency key with matching semantic
fingerprint returns the originally recorded START result read-only —
even after later child advancement, with no second event — while the
same key with different semantics is the one typed fixed conflict; a
new key applies the unchanged V3-02 ``start`` kernel to the current
proven head (current ``CLAIMED`` status, exact
``expected_attempt_count``, the exact current claim token, and
``created_at <= scheduled_at <= occurred_at < deadline_at`` with
``occurred_at < lease_until`` — every freshness relation evaluated
from the explicit command time; no clock is read, no lease is
renewed, reclaimed, or derived, and the attempt count and active
lease pass through unchanged with ``started_at = occurred_at``) and
persists exactly one event row and one compare-and-swapped projection
update before the one commit. No sibling, binding, parent, or
checkpoint row is ever touched by the write. No lease, output, error,
or runtime evidence is carried, asserted, or mutated: no external
runtime fact is claimed by a START.

A proven rollback of any failure returns the typed fixed non-commit
rejection or conflict; an unprovable commit or rollback outcome
returns the one fixed outcome-unknown failure resolved only by a
fresh strict read or an exact replay of the start command — never an
automatic retry, a repair, or an inferred execution outcome. The
claim token is an ownership capability: it is persisted only in the
existing V3-02 job/event evidence this seam extends, and is never
rendered, logged, or exposed in a new error or repr.

This module performs no filesystem access and no publication
verification: input publication is a prerequisite durable fact proven
separately by the read-only d4b2b2b verifier seam before the
transaction begins, and the read-only d3c/d4c3 structural/chain views
are never write authorization. Failures carry neither ``__cause__``
nor ``__context__`` values: no id, handle, token, payload, hash, SQL
text, or hostile exception text is ever exposed. The repository is
constructed only through the store factory's private construction
plumbing (no public accessor), is not exported from the package
public API, and imports only the standard library, the public pure
``trader.jobs`` values and kernel, the existing predecessor
decoders/validators of the persistence layer, and the frozen d4c2
batch values and deterministic binding-id derivation; it imports no
application module, no scheduler, no Agent, no Product Control, no
CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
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
    SidecarChildStartStoreConflict,
    SidecarChildStartStoreRejection,
    SidecarChildStartStoreUnknown,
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

_SPAWN_COMPLETION_SEQUENCE = 4

_START_ARGUMENT_TEXT = (
    "the exact child start requires the exact complete derived "
    "registration batch, one bounded registered child job id, and one "
    "V3-02 start command"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the exact child start references a sidecar occurrence that is "
    "not registered in this store"
)

_SCENE_CORRUPT_TEXT = (
    "the persisted occurrence, parent projection, event chain, or "
    "checkpoint chain of the start does not reconstruct as its "
    "canonical frozen truth; corrupt rows are never normalized or "
    "repaired"
)

_PARENT_MISMATCH_TEXT = (
    "the persisted parent of the start occurrence is not the exact "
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

_START_CONFLICT_TEXT = (
    "the start command idempotency key is already recorded for the "
    "named child with different semantic content"
)

_KERNEL_REJECTION_TEXT = (
    "the unchanged V3-02 start kernel rejected the named child; the "
    "command time, claim token, attempt count, or current state is "
    "not an exact start"
)

_PROJECTION_CONFLICT_TEXT = (
    "the child projection changed before the start could commit; the "
    "start was not applied"
)

_INSERT_FAILED_TEXT = (
    "the child start insert failed before commit; a proven rollback "
    "left no start event or projection change"
)

_UNKNOWN_TEXT = (
    "the child start commit outcome is unknown; no disposition is "
    "returned and durable state must be resolved only by a fresh "
    "strict read or an exact replay of the start command"
)

_TYPE_ERROR_TEXT = (
    "start_sidecar_child_job requires the exact complete "
    "SidecarChildRegistrationBatch, one bounded registered child job "
    "id, and one V3-02 start JobTransition"
)

#: Private sentinel marking a start transaction whose outcome must be
#: decided only after its except handlers have finished: the typed
#: failure is raised in normal flow, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_START_FAILED = object()


class SidecarChildStartDisposition(StrEnum):
    """The closed start disposition of the one named-child operation.

    ``STARTED`` states that exactly one START event and one
    compare-and-swapped projection update for the named child
    committed together in one transaction after every proof passed.
    ``EXACT_REPLAY`` states that a recorded start command key with
    matching semantic fingerprint returned the originally recorded
    START result read-only, with no second event, even after later
    child advancement. The closed vocabulary holds exactly these two
    members; the receipt proves the one START only and grants no
    execution result, provider/Agent outcome, renewal, reclaim,
    retry, scheduling, due-selection, child-completion, parent,
    aggregate, GREEN, Product Control, approval, or trading
    authority.
    """

    STARTED = "started"
    EXACT_REPLAY = "exact_replay"


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildStartStoreOutcome:
    """The one immutable persisted START outcome of the transaction.

    Carries the closed disposition, the occurrence, the named child
    job id, and the exact ``JobTransitionResult`` of the applied or
    replayed V3-02 START. It is redacted evidence of the one START;
    its fixed ``repr`` exposes no claim token or other value, it
    grants no lease renewal, execution result, retry, or completion
    authority, and it is never an execution or provider result.
    """

    disposition: SidecarChildStartDisposition
    occurrence_id: str
    child_job_id: str
    result: JobTransitionResult

    _REPR_TEXT = "<sidecar child start store outcome>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildStartDisposition:
            raise ValueError(_START_ARGUMENT_TEXT) from None
        for name in ("occurrence_id", "child_job_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or len(value) > 256:
                raise ValueError(_START_ARGUMENT_TEXT) from None
        if type(self.result) is not JobTransitionResult:
            raise ValueError(_START_ARGUMENT_TEXT) from None
        if self.result.job.identity.job_id != self.child_job_id:
            raise ValueError(_START_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


class _ChildStartRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_CHILD_START_REPOSITORY_CAPABILITY = _ChildStartRepositoryCapability()


class SidecarChildStartRepository:
    """The one exact registered-child START writer.

    Constructed only by the ``CandidateStore`` factory's private
    construction plumbing, which shares the connection
    ``CandidateStore.open`` already validated, migrated, and
    foreign-key-enabled. The private capability token is a naming
    convention that can be imported, so construction itself fails
    closed as well. The repository exposes exactly one public start
    method, performs no scan, selection, scheduling, or lease
    mutation, and connects to no scheduler, runtime, or provider
    surface.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _ChildStartRepositoryCapability | None = None,
    ) -> None:
        if capability is not _CHILD_START_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarChildStartRepository is constructed only "
                "through the CandidateStore factory's private "
                "construction plumbing, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarChildStartRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the one exact named-child START ----------------------------------

    def start_sidecar_child_job(
        self,
        batch: SidecarChildRegistrationBatch,
        child_job_id: str,
        command: JobTransition,
    ) -> SidecarChildStartStoreOutcome:
        """Start or exactly replay one explicitly named registered child.

        One ``BEGIN IMMEDIATE`` transaction performs the strict
        durable whole-batch reload and proof, resolves the requested
        id to exactly one unit of the exact complete persisted batch,
        proves that child's complete event chain and current head,
        decides the recorded V3-02 command key, and — on the new-key
        path only — applies the unchanged START kernel and persists
        exactly one event row and one compare-and-swapped projection
        update before the one commit. A proven rollback of any
        failure returns the typed fixed non-commit rejection or
        conflict; an unprovable commit or rollback outcome returns
        the one fixed outcome-unknown failure. No retry, repair,
        sibling fallback, or lease mutation ever follows.
        """
        if (
            type(batch) is not SidecarChildRegistrationBatch
            or not _proves_own_shape(
                lambda: SidecarChildRegistrationBatch.__post_init__(batch)
            )
            or type(child_job_id) is not str
            or not child_job_id.strip()
            or len(child_job_id) > 256
            or type(command) is not JobTransition
            or command.kind is not JobTransitionKind.START
            or not _proves_own_shape(lambda: JobTransition.__post_init__(command))
        ):
            # The fence's one typed failure is raised in normal flow —
            # no value-bearing shape rejection survives as a hidden
            # cause or context.
            raise TypeError(_TYPE_ERROR_TEXT) from None
        outcome: object = _START_FAILED
        failure: BaseException | None = None
        begun = False
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            begun = True
            result = self._start_locked(batch, child_job_id, command)
            self._commit()
            outcome = result
        except sqlite3.IntegrityError:
            # Under the write lock and the just-proven chain, an
            # integrity failure at the insert boundary is, after a
            # proven rollback, the typed fixed conflict with nothing
            # persisted.
            if self._rollback_proven(begun):
                failure = SidecarChildStartStoreConflict(_START_CONFLICT_TEXT)
            else:
                failure = SidecarChildStartStoreUnknown(_UNKNOWN_TEXT)
        except PersistenceError as caught:
            # A proven rollback preserves the typed category; an
            # unprovable commit or rollback outcome becomes the one
            # fixed unknown failure. Both are raised only after this
            # handler has finished, so no value-bearing error can
            # survive as a hidden cause or context.
            if self._rollback_proven(begun):
                failure = caught
            else:
                failure = SidecarChildStartStoreUnknown(_UNKNOWN_TEXT)
        except Exception:
            if self._rollback_proven(begun):
                failure = SidecarChildStartStoreRejection(_INSERT_FAILED_TEXT)
            else:
                failure = SidecarChildStartStoreUnknown(_UNKNOWN_TEXT)
        except BaseException:
            self._rollback_quiet()
            raise
        if outcome is _START_FAILED:
            assert failure is not None
            raise failure from None
        return outcome  # type: ignore[return-value]

    # -- the locked decision flow ------------------------------------------

    def _start_locked(
        self,
        batch: SidecarChildRegistrationBatch,
        child_job_id: str,
        command: JobTransition,
    ) -> SidecarChildStartStoreOutcome:
        """Prove the whole batch and start the one named child."""

        scene = self._durable_scene(batch.occurrence_id)
        self._prove_scene_agreement(batch, scene)
        rows = self._existing_binding_rows(batch.occurrence_id)
        heads = self._prove_complete_batch(batch, rows)
        selected = self._resolve_named_child(batch, child_job_id)
        unit, current, records = heads[selected]
        fingerprint = job_transition_semantic_fingerprint(command)
        replay = next(
            (
                record
                for record in records
                if record.idempotency_key == command.idempotency_key
            ),
            None,
        )
        if replay is not None:
            # The replayed record is taken from the proven chain, so
            # the returned result is provably part of it — even after
            # later child advancement, with no second event.
            if replay.fingerprint != fingerprint:
                raise SidecarChildStartStoreConflict(_START_CONFLICT_TEXT) from None
            return self._outcome(
                SidecarChildStartDisposition.EXACT_REPLAY,
                batch,
                unit,
                replay.result,
            )
        result = self._apply_start_kernel(current, command)
        self._insert_transition_event(
            unit.child_job.identity.job_id,
            len(records) + 1,
            fingerprint,
            current,
            command,
            result,
        )
        self._cas_update_projection(current, result)
        return self._outcome(SidecarChildStartDisposition.STARTED, batch, unit, result)

    def _durable_scene(
        self, occurrence_id: str
    ) -> tuple[DomainJob, str, tuple[SidecarCheckpointRecord, ...]]:
        """Strictly reload the occurrence, parent chain, and checkpoints.

        The same strict reads and predecessor decoders/validators as
        the d4c2 registration and d4c3 claim writers and the
        read-only durable scene seams, inside this transaction's write
        lock: the registration row, the parent ``jobs`` projection,
        the complete bounded transition-event ledger with its anchored
        chain proof, the independently recomputed immutable parent
        fingerprint, and the complete bounded checkpoint chain with
        its fixed-order lineage proof.
        """

        conn = self._conn
        registration_row = conn.execute(
            "SELECT * FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        ).fetchone()
        if registration_row is None:
            raise SidecarChildStartStoreRejection(_ABSENT_OCCURRENCE_TEXT) from None
        decoded = _strictly(lambda: decode_sidecar_occurrence_row(registration_row))
        _, _, parent_job_id, stored_fingerprint, _ = decoded
        job_row = conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (parent_job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarChildStartStoreConflict(_SCENE_CORRUPT_TEXT) from None
        parent_job = _strictly(lambda: decode_job_snapshot(job_row))
        event_rows = conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (parent_job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildStartStoreConflict(_SCENE_CORRUPT_TEXT) from None
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows]
        )
        _strictly(lambda: validate_transition_chain(parent_job_id, records, parent_job))
        if (
            _strictly(lambda: daily_review_sidecar_parent_fingerprint(parent_job))
            != stored_fingerprint
        ):
            raise SidecarChildStartStoreConflict(_SCENE_CORRUPT_TEXT) from None
        checkpoint_rows = conn.execute(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence LIMIT ?",
            (occurrence_id, _CHECKPOINT_READ_LIMIT),
        ).fetchall()
        if len(checkpoint_rows) >= _CHECKPOINT_READ_LIMIT:
            raise SidecarChildStartStoreConflict(_SCENE_CORRUPT_TEXT) from None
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
            raise SidecarChildStartStoreConflict(_PARENT_MISMATCH_TEXT) from None
        if not any(record == batch.source_checkpoint for record in checkpoints):
            raise SidecarChildStartStoreConflict(_SOURCE_MISMATCH_TEXT) from None

    def _existing_binding_rows(self, occurrence_id: str) -> list[dict]:
        """The bounded occurrence-scoped binding rows, decoded as-is."""

        rows = self._conn.execute(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
        ).fetchall()
        if len(rows) >= _READ_ROW_LIMIT:
            raise SidecarChildStartStoreConflict(_EXISTING_BATCH_CORRUPT_TEXT) from None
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
            raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
        registered_at = rows[0]["registered_at"]
        if not _is_bounded_text(registered_at):
            raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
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
                raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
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
        never startable — and the unchanged chain proof — complete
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
            raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
        current = _strictly(lambda: decode_job_snapshot(job_row), _BATCH_CONFLICT_TEXT)
        event_rows = self._conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _BATCH_CONFLICT_TEXT,
        )
        if records:
            if records[0].prior_job != unit.child_job:
                raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
        elif current != unit.child_job:
            raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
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
            raise SidecarChildStartStoreRejection(_CHILD_NOT_IN_BATCH_TEXT) from None
        return matches[0]

    def _apply_start_kernel(
        self, current: DomainJob, command: JobTransition
    ) -> JobTransitionResult:
        """Apply the unchanged V3-02 START kernel to the proven head.

        Every status, attempt, token, and freshness relation is the
        kernel's own, evaluated from the explicit command time;
        nothing is derived, clipped, renewed, or clock-read here, and
        the kernel alone decides that the current head is ``CLAIMED``.
        Every typed kernel rejection is normalized to the one fixed
        value-free start rejection, raised only after the handler has
        finished so neither ``__cause__`` nor ``__context__`` can
        carry the kernel's rejection.
        """

        try:
            return apply_job_transition(current, command)
        except JobTransitionRejection:
            pass
        raise SidecarChildStartStoreRejection(_KERNEL_REJECTION_TEXT) from None

    def _outcome(
        self,
        disposition: SidecarChildStartDisposition,
        batch: SidecarChildRegistrationBatch,
        unit: SidecarChildRegistrationUnit,
        result: JobTransitionResult,
    ) -> SidecarChildStartStoreOutcome:
        """Assemble the one immutable start outcome.

        The typed failure is raised only after the handler has
        finished, so neither ``__cause__`` nor ``__context__`` can
        carry a value-bearing construction rejection.
        """

        try:
            outcome = SidecarChildStartStoreOutcome(
                disposition=disposition,
                occurrence_id=batch.occurrence_id,
                child_job_id=unit.child_job.identity.job_id,
                result=result,
            )
        except ValueError:
            outcome = None
        if outcome is None:
            raise SidecarChildStartStoreConflict(_BATCH_CONFLICT_TEXT) from None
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
        """Insert the one START event row; SQL verbatim from V3-02."""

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

        The WHERE clause is the SQL half of the unchanged V3-02
        fencing contract, reproduced verbatim: the job id, the prior
        status, the exact prior attempt count, and the null-safe prior
        lease owner, claim token, and lease expiry (``IS`` compares
        NULL as a value; the stored expiry text is the same canonical
        spelling this seam's writers produce, so text equality is
        datetime equality). This seam's ``BEGIN IMMEDIATE`` serializes
        writers; the owner/token/expiry binding is defense-in-depth
        for any unexpected projection mutation between the validated
        read and this swap. Any rowcount other than one fails closed:
        the whole transaction — event row included — rolls back
        through the typed conflict.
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
            raise SidecarChildStartStoreConflict(_PROJECTION_CONFLICT_TEXT)

    # -- the transaction boundary helpers -----------------------------------

    def _commit(self) -> None:
        """The one transaction commit seam.

        Narrow and private like the registration writer's: the sole
        ``COMMIT`` of the start transaction routes through here so the
        commit boundary itself is one named step of this repository,
        with the rollback/unknown guarantees living unchanged in the
        handlers around it.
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
    this fence. The typed fixed-text conflict is raised only after
    the handler has finished, so neither ``__cause__`` nor
    ``__context__`` can carry the underlying value-bearing rejection.
    """

    try:
        return step()
    except Exception:
        pass
    raise SidecarChildStartStoreConflict(text) from None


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
