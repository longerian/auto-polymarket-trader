"""Private read-only durable parent sequence-4 scene repository over
the isolated V3 store (V3-04V3d3c2).

This module owns exactly one narrow read-only seam over the durable
parent truths of one registered sidecar occurrence:
:meth:`SidecarParentSequence4ReadRepository.read_durable_parent_sequence4_scene`.
One plain SQLite ``BEGIN`` read transaction through ``COMMIT`` covers
the occurrence registration, the current parent ``jobs`` projection,
the complete parent ``job_transition_events`` ledger, and the complete
sidecar checkpoint ledger, and returns the strictly decoded values as
one plain frozen scene container with a fixed redacted repr — nothing
more. The deferred read transaction starts its snapshot with the first
scoped read, so a concurrent writer may advance before or after it;
the result describes exactly that completed read view and carries no
continuing fence, no second independent repository read is composed
into an alleged single snapshot, and no read after commit repairs or
silently refreshes it. The repository inserts, updates, deletes,
claims, retries, repairs, and dispatches nothing, calls no provider or
Agent, reads no clock, and exposes no capability or writer method: it
is never new-write permission, exact replay authority, a registration
verdict, registered children, schedulability, child success, parent
finish, or run GREEN.

Inside that one read view every value is strictly decoded and
validated through the existing predecessor decoders — never a weaker
duplicate: the registration row through the V3-04V1 occurrence
decoder, the parent projection through the V3-02C1 snapshot decoder,
every transition event through the V3-02C2 event decoder plus the
pure anchored chain validator proving anchor, adjacency, identity,
continuity, and head-projection agreement, the immutable parent
fingerprint independently recomputed and compared with the stored
registration, and every checkpoint row through the V3-04V1 checkpoint
decoder plus the pure chain validator proving the fixed order, the
lineage binding, the operation-key rule, and the authorized-attempt
bounds. The queries are bounded: at most nine checkpoint rows for the
fixed eight-cell chain — a ninth row is typed fixed-text corruption,
never a truncated proof — and at most
:data:`SIDECAR_PARENT_EVENT_PROOF_BUDGET` plus one transition-event
rows, so an oversized parent history is the typed fixed-text
no-proof/unsupported-history outcome. Both bounds are read resource
ceilings only, never a job retry, admission, or scheduling rule. The
genuine-source comparison, the sequence-4 equality proof down to
recorded metadata, and the current-head-versus-historical-slot
classification are deliberately not performed here; the small
application composition that holds the genuine c4c2 result performs
them over this scene.

Failures classify in three fixed value-free categories with neither a
``__cause__`` nor a ``__context__`` carrying any value: a malformed
request argument — anything but an exact non-empty ``str`` — or an
unregistered occurrence is a typed rejection raised before or inside
the transaction with no repair; a present projection, event ledger,
checkpoint chain, or registration that is missing, duplicate, skipped,
reordered, foreign, forged, drifted, beyond the frozen read bound, or
otherwise invalid is typed fixed-text corruption — a present but
invalid scene is never returned as a shorter prefix or a partial
value; and a SQLite read, transaction begin/commit, or rollback
failure — including a rollback failure after an already-classified
corruption, which never leaks its prior category — is the one
dedicated typed read-unavailable/uncertain failure, raised outside
every except handler so no underlying SQLite error survives as hidden
context, never absence or corruption. No id, handle, token, path,
payload, hash, SQL text, or hostile exception text is ever exposed in
a message, repr, or chained context, and no retry, repair, cleanup,
row write, claim, provider call, clock, or network access follows any
failure.

This module imports only the standard library, the public pure
``trader.jobs`` values, the public persistence error/schema
contracts, and the existing predecessor decoders and pure chain
validators; it imports no application module, no scheduler, no Agent,
no Product Control, no CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobSubjectType,
    SidecarCheckpointRecord,
)
from trader.persistence.errors import (
    PersistenceError,
    SidecarParentSequence4ReadCorruption,
    SidecarParentSequence4ReadRejection,
    SidecarParentSequence4ReadUnavailable,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    JobTransitionEventRecord,
    decode_job_transition_event,
    validate_transition_chain,
)
from trader.persistence.job_repository import decode_job_snapshot
from trader.persistence.schema import validate_existing_store
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    decode_sidecar_checkpoint_row,
    decode_sidecar_occurrence_row,
    validate_sidecar_checkpoint_chain,
)

#: The documented finite parent-event proof budget of one read view.
#: The bound is a read resource ceiling over one parent job's complete
#: transition-event ledger — far above every legitimate claim/reclaim
#: cycle of the bounded sidecar parents this seam serves — and never a
#: job retry, admission, or scheduling rule: a parent history beyond
#: the budget is the typed fixed-text no-proof/unsupported-history
#: outcome, never a truncated proof.
SIDECAR_PARENT_EVENT_PROOF_BUDGET = 64

#: One row beyond the proof budget detects overflow, so the single
#: ordered read fetches at most 65 event rows and never materializes
#: an unbounded result.
_EVENT_READ_LIMIT = SIDECAR_PARENT_EVENT_PROOF_BUDGET + 1

#: One row beyond the fixed eight-cell checkpoint chain detects
#: overflow, so the single ordered read fetches at most 9 checkpoint
#: rows and never materializes an unbounded result.
_CHECKPOINT_READ_LIMIT = len(SIDECAR_CHECKPOINT_SEQUENCE) + 1

_MALFORMED_OCCURRENCE_TEXT = (
    "the durable parent sequence-4 scene read requires one exact "
    "non-empty text occurrence id"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the durable parent sequence-4 scene read references a sidecar "
    "occurrence that is not registered in this store"
)

_OCCURRENCE_CORRUPT_TEXT = (
    "the persisted sidecar occurrence registration does not reconstruct "
    "as its canonical frozen registration; corrupt rows are never "
    "normalized or repaired"
)

_PARENT_ROW_MISSING_TEXT = (
    "the persisted sidecar occurrence registration references a parent "
    "job projection that does not exist in this store"
)

_PARENT_SNAPSHOT_CORRUPT_TEXT = (
    "the persisted parent job projection does not reconstruct as a "
    "valid immutable DomainJob snapshot; corrupt rows are never "
    "normalized or repaired"
)

_EVENT_LEDGER_OVERSIZED_TEXT = (
    "the persisted parent transition-event ledger is beyond the frozen "
    "finite sequence-4 proof budget; an oversized history is a typed "
    "no-proof unsupported-history outcome, never a truncated proof"
)

_EVENT_LEDGER_CORRUPT_TEXT = (
    "the persisted parent transition-event ledger does not reconstruct "
    "as the complete anchored chain of kernel-accepted transitions "
    "whose head equals the current projection; corrupt rows are never "
    "normalized or repaired"
)

_REGISTRATION_DRIFT_TEXT = (
    "the current parent job projection no longer carries the immutable "
    "parent semantics of the stored occurrence registration; drift is "
    "never normalized or repaired"
)

_CHECKPOINT_LEDGER_OVERSIZED_TEXT = (
    "the persisted sidecar checkpoint ledger of the occurrence is "
    "beyond the fixed eight-cell chain; corrupt rows are never "
    "truncated or repaired"
)

_CHECKPOINT_LEDGER_CORRUPT_TEXT = (
    "the persisted sidecar checkpoint ledger does not reconstruct as "
    "the complete valid fixed-order chain of this occurrence and "
    "parent; corrupt rows are never normalized or repaired"
)

_SCENE_SHAPE_TEXT = (
    "the durable parent sequence-4 scene requires one bounded exact "
    "occurrence id, one parent DomainJob with the sidecar parent "
    "contract, one hex parent fingerprint, one UTC registration time, "
    "and exact bounded tuples of transition-event and checkpoint "
    "records"
)

_SCENE_CONTRACT_TEXT = (
    "the strictly decoded durable truths of the occurrence do not "
    "satisfy the frozen sidecar parent binding contract of one scene; "
    "present corruption is never relabeled as an uncertain read "
    "outcome"
)

_READ_UNAVAILABLE_TEXT = (
    "the durable parent sequence-4 scene could not be read; the read "
    "outcome is unknown and no value is returned"
)

#: Private sentinel marking a transaction whose outcome must become the
#: typed read-unavailable failure. The failure is raised only after the
#: except handler has finished, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_READ_FAILED = object()

_HEX_DIGITS = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True, repr=False)
class SidecarParentSequence4DurableScene:
    """One plain frozen container over one completed durable read view.

    Carries the strictly decoded durable parent truths of one
    occurrence-scoped read view: the occurrence id, the current parent
    ``DomainJob`` projection, the stored immutable parent fingerprint,
    the registration time, the complete bounded transition-event
    ledger, and the complete bounded checkpoint ledger. The container
    is immutable with a fixed redacted repr; every value inside was
    decoded and validated by the existing predecessor decoders and
    pure chain validators inside the one read transaction. It is
    untrusted input to the application composition's genuine-source
    comparison: it is never a capability, never write authority, never
    a registration or replay verdict, and never a schedulability or
    success claim. Constructing one directly is a pure shape fence
    only — a self-consistent value proves nothing about any durable
    store.
    """

    occurrence_id: str
    parent_job: DomainJob
    parent_job_fingerprint: str
    registered_at: datetime
    transition_events: tuple[JobTransitionEventRecord, ...]
    checkpoints: tuple[SidecarCheckpointRecord, ...]

    _REPR_TEXT = "<durable parent sequence-4 read scene>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if type(self.parent_job) is not DomainJob:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.parent_job_fingerprint) is not str
            or len(self.parent_job_fingerprint) != 64
            or any(char not in _HEX_DIGITS for char in self.parent_job_fingerprint)
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.registered_at) is not datetime
            or type(self.registered_at.tzinfo) is not timezone
            or self.registered_at.utcoffset() != timedelta(0)
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        identity = self.parent_job.identity
        if (
            identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE
            or identity.subject_type is not JobSubjectType.OCCURRENCE
            or identity.subject_id != self.occurrence_id
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.transition_events) is not tuple
            or len(self.transition_events) > SIDECAR_PARENT_EVENT_PROOF_BUDGET
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        for record in self.transition_events:
            if type(record) is not JobTransitionEventRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
        if type(self.checkpoints) is not tuple or len(self.checkpoints) > len(
            SIDECAR_CHECKPOINT_SEQUENCE
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        for position, record in enumerate(self.checkpoints, start=1):
            if type(record) is not SidecarCheckpointRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if (
                record.occurrence_id != self.occurrence_id
                or record.parent_job_id != identity.job_id
                or record.sequence != position
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class _ParentSequence4ReadRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_PARENT_SEQUENCE4_READ_REPOSITORY_CAPABILITY = (
    _ParentSequence4ReadRepositoryCapability()
)


class SidecarParentSequence4ReadRepository:
    """Read-only durable parent sequence-4 scene persistence.

    Constructed only by
    :meth:`CandidateStore.parent_sequence4_read_repository`, which
    shares the connection ``CandidateStore.open`` already validated,
    migrated, and foreign-key-enabled. The private capability token is
    a naming convention that can be imported, so construction itself
    fails closed as well, exactly like the sibling repositories. The
    repository exposes exactly one public read method, updates nothing,
    and carries no delete, repair, claim, or dispatch edge.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _ParentSequence4ReadRepositoryCapability | None = None,
    ) -> None:
        if capability is not _PARENT_SEQUENCE4_READ_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarParentSequence4ReadRepository is constructed only "
                "through CandidateStore.parent_sequence4_read_repository, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarParentSequence4ReadRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the one durable scene read -------------------------------------------

    def read_durable_parent_sequence4_scene(
        self, occurrence_id: str
    ) -> SidecarParentSequence4DurableScene:
        """Return the occurrence's strictly decoded durable scene.

        A malformed argument — anything but an exact non-empty ``str``
        — rejects as the typed fixed-text read rejection before any
        SQL. One plain ``BEGIN`` read transaction through ``COMMIT``
        then covers the occurrence registration, the current parent
        ``jobs`` projection, the complete bounded parent
        ``job_transition_events`` ledger, and the complete bounded
        sidecar checkpoint ledger; the deferred snapshot starts with
        the first scoped read and the returned scene describes exactly
        that completed read view with no continuing fence. Every value
        is strictly decoded and validated through the existing
        predecessor decoders and pure chain validators, the immutable
        parent fingerprint is independently recomputed and compared
        with the stored registration, and the two bounds — at most
        nine checkpoint rows and the documented finite parent-event
        proof budget plus one — are typed corruption when exceeded,
        never truncated proofs. An unregistered occurrence is the
        typed rejection; a present invalid projection, ledger, chain,
        or registration is typed corruption; and a failed read, begin,
        commit, or rollback is the typed read-unavailable failure. The
        lookup never writes.
        """
        if type(occurrence_id) is not str or not occurrence_id.strip():
            raise SidecarParentSequence4ReadRejection(_MALFORMED_OCCURRENCE_TEXT)
        conn = self._conn
        outcome: object = _READ_FAILED
        try:
            conn.execute("BEGIN")
            outcome = self._durable_scene(occurrence_id)
            conn.execute("COMMIT")
        except PersistenceError:
            # A failed cleanup never leaks the prior category, and the
            # fixed unavailable error is raised only after this
            # handler has finished, so no value-bearing SQLite error
            # survives as a hidden context.
            if self._rollback():
                raise
            outcome = _READ_FAILED
        except Exception:
            self._rollback()
            outcome = _READ_FAILED
        except BaseException:
            self._rollback()
            raise
        if outcome is _READ_FAILED:
            raise SidecarParentSequence4ReadUnavailable(_READ_UNAVAILABLE_TEXT)
        return outcome  # type: ignore[return-value]

    # -- internals --------------------------------------------------------------

    def _durable_scene(self, occurrence_id: str) -> SidecarParentSequence4DurableScene:
        """The one-read-view strictly decoded durable parent scene."""

        conn = self._conn
        # The first scoped read starts the transaction's snapshot.
        registration_row = conn.execute(
            "SELECT * FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        ).fetchone()
        if registration_row is None:
            raise SidecarParentSequence4ReadRejection(_ABSENT_OCCURRENCE_TEXT)
        (
            _,
            _,
            parent_job_id,
            stored_fingerprint,
            registered_at,
        ) = _strictly(
            lambda: decode_sidecar_occurrence_row(registration_row),
            _OCCURRENCE_CORRUPT_TEXT,
        )
        job_row = conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (parent_job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarParentSequence4ReadCorruption(_PARENT_ROW_MISSING_TEXT)
        parent_job = _strictly(
            lambda: decode_job_snapshot(job_row),
            _PARENT_SNAPSHOT_CORRUPT_TEXT,
        )
        event_rows = conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (parent_job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarParentSequence4ReadCorruption(_EVENT_LEDGER_OVERSIZED_TEXT)
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _EVENT_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(parent_job_id, records, parent_job),
            _EVENT_LEDGER_CORRUPT_TEXT,
        )
        if daily_review_sidecar_parent_fingerprint(parent_job) != stored_fingerprint:
            raise SidecarParentSequence4ReadCorruption(_REGISTRATION_DRIFT_TEXT)
        checkpoint_rows = conn.execute(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence LIMIT ?",
            (occurrence_id, _CHECKPOINT_READ_LIMIT),
        ).fetchall()
        if len(checkpoint_rows) >= _CHECKPOINT_READ_LIMIT:
            raise SidecarParentSequence4ReadCorruption(
                _CHECKPOINT_LEDGER_OVERSIZED_TEXT
            )
        checkpoints = _strictly(
            lambda: tuple(
                decode_sidecar_checkpoint_row(
                    row,
                    occurrence_id=occurrence_id,
                    parent_job_id=parent_job_id,
                )
                for row in checkpoint_rows
            ),
            _CHECKPOINT_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_sidecar_checkpoint_chain(
                checkpoints,
                occurrence_id=occurrence_id,
                parent_job_id=parent_job_id,
                parent_job=parent_job,
            ),
            _CHECKPOINT_LEDGER_CORRUPT_TEXT,
        )
        # The final assembly reruns the frozen scene contract — the
        # exact sidecar parent job type, the occurrence subject
        # binding, and the per-record occurrence/parent/sequence
        # agreement — over values that each already passed their own
        # decoders and validators. A failure here is present corruption
        # of the durable scene, never an uncertain SQL read outcome.
        return _strictly(
            lambda: SidecarParentSequence4DurableScene(
                occurrence_id=occurrence_id,
                parent_job=parent_job,
                parent_job_fingerprint=stored_fingerprint,
                registered_at=registered_at,
                transition_events=tuple(records),
                checkpoints=checkpoints,
            ),
            _SCENE_CONTRACT_TEXT,
        )

    def _rollback(self) -> bool:
        """Best-effort rollback; reports whether cleanup succeeded.

        Never raises and never replaces the primary failure: the caller
        decides whether a failed cleanup must downgrade the already
        classified error to the typed read-unavailable failure.
        """

        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            return True
        except sqlite3.Error:
            return False


def _strictly(step, text: str):
    """Run one pure decode/validate step; normalize every failure.

    The thunk performs no SQL, so only present-data failures reach
    this fence. The typed fixed-text corruption is raised only after
    the handler has finished, so neither ``__cause__`` nor
    ``__context__`` can carry the underlying value-bearing rejection
    into any traceback or log rendering.
    """

    try:
        return step()
    except Exception:
        pass
    raise SidecarParentSequence4ReadCorruption(text) from None
