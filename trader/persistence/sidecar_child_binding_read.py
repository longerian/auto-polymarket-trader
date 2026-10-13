"""Private read-only structural child-job binding repository over the
isolated V3 store (V3-04V3d3c1).

This module owns exactly one narrow read-only seam over the v14
``daily_review_sidecar_child_job_bindings`` relation frozen by
V3-04V3d3a:
:meth:`SidecarChildBindingReadRepository.read_structural_child_job_binding_rows`.
It copies a bounded persisted row snapshot of one occurrence-scoped
binding set as exact untrusted structural values inside one plain
frozen snapshot container over mutable untrusted row data, with a
fixed redacted repr — nothing more.
The result is **UNTRUSTED / STRUCTURAL evidence of one consistent read
view only**: it is not a durable registration verdict, an exact replay
resolver, a current-head/claim/lease proof, an authorized policy, an
admission, a schedulability statement, a child success, a parent
success, or a run GREEN claim. The repository has no capability and no
write method: it inserts, updates, deletes, claims, retries, repairs,
and dispatches nothing, calls no provider or Agent, reads no clock, and
can never be handed to a writer as authorization. A later strict durable
resolver must independently prove the complete parent job-event and
checkpoint chains and the exact current job rows; this seam must not
imply those proofs.

The public method is constructed only through
:meth:`CandidateStore.child_job_binding_read_repository`, which shares
the one already validated isolated V3 connection. A malformed request
argument — anything but an exact non-empty ``str`` — is the typed
fixed-text read rejection raised before any SQL. One invocation then
uses exactly one SQLite ``BEGIN`` read transaction through ``COMMIT``
for the occurrence presence check, the occurrence-scoped binding rows,
and the per-row local foreign-key existence/correlation checks; no
second read after the commit repairs an incomplete snapshot, and
concurrent writer changes before or after the read never turn the
snapshot into current durable truth. Inside that one read view a
bounded scalar precheck comes first: only each row's ordinal identity
and its four payload BLOB lengths, at most 65 rows ordered by ordinal,
so a 65th row is typed fixed-text corruption and neither the precheck
nor any later statement ever reads an unbounded number of occurrence
rows; any malformed or oversized payload length rejects next — before
one payload byte is materialized — and only then are the exact
42-column rows of that bounded batch fetched. Zero rows is ``None``
only after a successful read of an existing occurrence, and 1..64 rows
are copied as exact 42-column values, preserving BLOB bytes without
coercion. The per-row checks are
referential/row-shape checks only — each of the three v14
foreign-key targets (the occurrence registration, the exact
sequence-4 checkpoint row, and the child ``jobs`` row) must exist in
the same read view and the local occurrence/checkpoint identity copies
must agree with their referenced rows — while the complete parent
transition and checkpoint chains, the current head, the exact persisted
child ``DomainJob`` event chain, claim, lease, and schedule policy are
deliberately not decoded or asserted here; the existing d3b pure codec
validator performs that complete structural comparison over these
values elsewhere.

Failures classify in three fixed value-free categories with neither a
``__cause__`` nor a ``__context__`` carrying any value: a malformed
request or an unregistered occurrence is a typed rejection; a present
row set beyond the frozen bound, an oversized payload BLOB, a missing
or cross-wired foreign-key target, local occurrence/checkpoint
identity drift, or any present set that fails the strict structural
validation is typed fixed-text corruption — a present but
incomplete/invalid set is never returned as ``None`` or a shorter
prefix; and a SQLite read, transaction begin/commit, or rollback
failure — including a rollback failure after an already-classified
corruption, which never leaks its prior category — is the one
dedicated typed read-unavailable/uncertain failure, raised outside
every except handler so no underlying SQLite error survives as hidden
context, never absence or corruption. No id, handle, input byte, ref,
token, path, digest, SQL text, or hostile exception text is ever
exposed in a message, repr, or chained context, and no retry, repair,
cleanup, row write, claim, provider call, clock, or network access
follows any failure.

This module imports only the standard library and the persistence
error/schema contracts; it imports no application module (the d3b
pure codec stays outside persistence), no scheduler, no Agent, no
Product Control, no CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from trader.persistence.errors import (
    PersistenceError,
    SidecarChildBindingReadCorruption,
    SidecarChildBindingReadRejection,
    SidecarChildBindingReadUnavailable,
    V3StoreIdentityError,
)
from trader.persistence.schema import validate_existing_store

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

#: One row beyond the frozen batch bound is typed corruption, so the
#: single ordered read fetches at most 65 rows and never materializes
#: an unbounded result.
_READ_ROW_LIMIT = _MAX_BATCH_UNITS + 1

#: The frozen maximum size of any one canonical payload BLOB, mirroring
#: the d3b codec's payload bound; the value is restated here because a
#: persistence module must not import the pure application codec. An
#: oversized present BLOB is typed corruption before any row is
#: materialized.
_MAX_PAYLOAD_BYTES = 1_048_576

_MALFORMED_OCCURRENCE_TEXT = (
    "the structural child-job binding read requires one exact non-empty "
    "text occurrence id"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the structural child-job binding read references a sidecar "
    "occurrence that is not registered in this store"
)

_OVERSIZED_BATCH_TEXT = (
    "the persisted child-job binding rows of one occurrence are beyond "
    "the frozen structural batch bound; corrupt rows are never "
    "truncated or repaired"
)

_OVERSIZED_PAYLOAD_TEXT = (
    "a persisted child-job binding payload length of one occurrence is "
    "malformed or beyond the frozen structural payload bound; corrupt "
    "rows are never truncated or repaired"
)

_OCCURRENCE_DRIFT_TEXT = (
    "the persisted child-job binding row does not carry the parent "
    "identity of its occurrence registration; corrupt rows are never "
    "normalized or repaired"
)

_MISSING_CHECKPOINT_TEXT = (
    "the persisted child-job binding row references a checkpoint row "
    "that does not exist in this store"
)

_CHECKPOINT_DRIFT_TEXT = (
    "the persisted child-job binding row does not carry the identity of "
    "the checkpoint row it references; corrupt rows are never "
    "normalized or repaired"
)

_MISSING_CHILD_JOB_TEXT = (
    "the persisted child-job binding row references a child jobs row "
    "that does not exist in this store"
)

_SNAPSHOT_SHAPE_TEXT = (
    "the structural child-job binding row snapshot requires one bounded "
    "exact tuple of exact row mappings"
)

_READ_UNAVAILABLE_TEXT = (
    "the daily-review sidecar child-job binding structural rows could "
    "not be read; the read outcome is unknown and no value is returned"
)

#: Private sentinel marking a transaction whose outcome must become the
#: typed read-unavailable failure. The failure is raised only after the
#: except handler has finished, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_READ_FAILED = object()

#: The exact 42 d3a columns of one binding row, copied as-is.
_BINDING_READ_COLUMNS: tuple[str, ...] = (
    "binding_id",
    "binding_schema_version",
    "occurrence_id",
    "source_checkpoint_id",
    "source_checkpoint_sequence",
    "source_checkpoint_phase",
    "source_checkpoint_kind",
    "source_checkpoint_fingerprint",
    "child_job_id",
    "parent_job_id",
    "parent_job_fingerprint",
    "descriptor_contract_version",
    "descriptor_id",
    "descriptor_fingerprint",
    "inventory_contract_version",
    "inventory_id",
    "inventory_fingerprint",
    "spec_contract_version",
    "spec_id",
    "spec_fingerprint",
    "unit_id",
    "unit_ordinal",
    "unit_fingerprint",
    "proof_id",
    "proof_fingerprint",
    "accepted_external_handle",
    "batch_unit_count",
    "source_payload",
    "source_payload_sha256",
    "envelope_payload",
    "envelope_fingerprint",
    "child_job_snapshot",
    "child_job_fingerprint",
    "child_created_at",
    "child_scheduled_at",
    "child_deadline_at",
    "child_max_attempts",
    "child_input_ref",
    "child_input_hash",
    "child_input_payload",
    "child_input_payload_sha256",
    "registered_at",
)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildBindingStructuralRowSnapshot:
    """One plain frozen container over mutable untrusted row data.

    Carries the bounded exact 42-column row mappings of one
    occurrence-scoped read view as untrusted structural data. The
    container is immutable with a fixed redacted repr, while the row
    mappings inside stay the plain mutable untrusted values they were
    copied as: mutating an exposed row mapping changes nothing
    durable, proves nothing about any later read, and grants no
    authority. It is never a capability, never a registration or
    replay verdict, and never write authority: a consumer must
    revalidate everything against a genuine source before deriving
    any decision from it.
    """

    rows: tuple[dict, ...]

    _REPR_TEXT = "<untrusted structural child-job binding row snapshot>"

    def __post_init__(self) -> None:
        if not self._rows_are_structural():
            raise ValueError(_SNAPSHOT_SHAPE_TEXT)

    def _rows_are_structural(self) -> bool:
        """Fence every nested row before any key hashing occurs.

        The exact-container, cardinality, exact-dict, key-count, and
        exact-key-type fences all run before the column-key set is
        constructed, so a hostile key can never leak a raw hashing or
        equality error; every malformed shape normalizes to the
        constructor's one fixed value-free rejection, raised in normal
        flow with no cause and no context.
        """

        if type(self.rows) is not tuple or not 1 <= len(self.rows) <= _MAX_BATCH_UNITS:
            return False
        expected_columns = frozenset(_BINDING_READ_COLUMNS)
        column_count = len(_BINDING_READ_COLUMNS)
        for row in self.rows:
            if type(row) is not dict or len(row) != column_count:
                return False
            for key in row:
                if type(key) is not str:
                    return False
            if set(row) != expected_columns:
                return False
        return True

    def __repr__(self) -> str:
        return self._REPR_TEXT


class _ChildBindingReadRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_CHILD_BINDING_READ_REPOSITORY_CAPABILITY = _ChildBindingReadRepositoryCapability()


class SidecarChildBindingReadRepository:
    """Read-only structural child-job binding snapshot persistence.

    Constructed only by
    :meth:`CandidateStore.child_job_binding_read_repository`, which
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
        capability: _ChildBindingReadRepositoryCapability | None = None,
    ) -> None:
        if capability is not _CHILD_BINDING_READ_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarChildBindingReadRepository is constructed only "
                "through CandidateStore.child_job_binding_read_repository, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarChildBindingReadRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the one structural read ----------------------------------------------

    def read_structural_child_job_binding_rows(
        self, occurrence_id: str
    ) -> SidecarChildBindingStructuralRowSnapshot | None:
        """Return the occurrence's untrusted structural row snapshot.

        A malformed argument — anything but an exact non-empty ``str``
        — rejects as the typed fixed-text read rejection before any
        SQL. One ``BEGIN`` read transaction through ``COMMIT`` then
        covers the occurrence presence check, the bounded scalar
        precheck (each row's ordinal and four payload-BLOB lengths, at
        most 65 rows: a 65th row is typed corruption before any
        payload is materialized, then any malformed or oversized
        length rejects), the exact 42-column rows of that bounded
        batch, and the per-row local foreign-key
        existence/correlation checks. Zero
        rows over an existing occurrence is ``None``; 1..64 rows are
        copied as exact 42-column values with BLOB bytes preserved
        without coercion into one plain frozen snapshot container with
        a fixed redacted repr. The returned value is untrusted
        structural evidence of one consistent read view only — never a
        registration, replay, head, claim, lease, policy, admission, or
        success verdict — and the lookup never writes.
        """
        if type(occurrence_id) is not str or not occurrence_id.strip():
            raise SidecarChildBindingReadRejection(_MALFORMED_OCCURRENCE_TEXT)
        conn = self._conn
        outcome: object = _READ_FAILED
        try:
            conn.execute("BEGIN")
            outcome = self._structural_snapshot(occurrence_id)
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
            raise SidecarChildBindingReadUnavailable(_READ_UNAVAILABLE_TEXT)
        return outcome

    # -- internals --------------------------------------------------------------

    def _structural_snapshot(
        self, occurrence_id: str
    ) -> SidecarChildBindingStructuralRowSnapshot | None:
        """The one-read-view bounded snapshot, or ``None`` when absent."""

        conn = self._conn
        occurrence_row = conn.execute(
            "SELECT parent_job_id, parent_job_fingerprint "
            "FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        ).fetchone()
        if occurrence_row is None:
            raise SidecarChildBindingReadRejection(_ABSENT_OCCURRENCE_TEXT)
        # The bounded scalar precheck: only each row's ordinal identity
        # and its four payload BLOB lengths, at most 65 rows of this
        # same read view and never more, so the frozen batch bound
        # rejects before any payload byte is materialized. A length
        # that is not an exact positive integer within the bound — a
        # NULL or otherwise damaged column under a relaxed table — is
        # present corruption, never an unexpected read failure.
        lengths = conn.execute(
            "SELECT unit_ordinal, length(source_payload), "
            "length(envelope_payload), length(child_job_snapshot), "
            "length(child_input_payload) "
            "FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
        ).fetchall()
        if len(lengths) >= _READ_ROW_LIMIT:
            raise SidecarChildBindingReadCorruption(_OVERSIZED_BATCH_TEXT)
        for length_row in lengths:
            for value in length_row[1:]:
                if type(value) is not int or value <= 0 or value > _MAX_PAYLOAD_BYTES:
                    raise SidecarChildBindingReadCorruption(_OVERSIZED_PAYLOAD_TEXT)
        if not lengths:
            return None
        stored = conn.execute(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
        ).fetchall()
        return SidecarChildBindingStructuralRowSnapshot(
            rows=tuple(
                self._structural_row(row, occurrence_id, occurrence_row)
                for row in stored
            )
        )

    def _structural_row(
        self, row: sqlite3.Row, occurrence_id: str, occurrence_row: sqlite3.Row
    ) -> dict:
        """Copy one row's exact 42 values after the local FK checks.

        Referential/row-shape checking only: the three v14
        foreign-key targets must exist inside this same read view and
        the local occurrence/checkpoint identity copies must agree with
        their referenced rows. The parent transition and checkpoint
        chains, the current head, the child ``DomainJob`` event chain,
        claim, lease, and schedule policy are not decoded or asserted
        here.
        """
        conn = self._conn
        if (
            row["parent_job_id"] != occurrence_row["parent_job_id"]
            or row["parent_job_fingerprint"] != occurrence_row["parent_job_fingerprint"]
        ):
            raise SidecarChildBindingReadCorruption(_OCCURRENCE_DRIFT_TEXT)
        checkpoint_row = conn.execute(
            "SELECT occurrence_id, sequence, phase, kind, "
            "semantic_fingerprint FROM daily_review_sidecar_checkpoints "
            "WHERE checkpoint_id = ?",
            (row["source_checkpoint_id"],),
        ).fetchone()
        if checkpoint_row is None:
            raise SidecarChildBindingReadCorruption(_MISSING_CHECKPOINT_TEXT)
        if (
            checkpoint_row["occurrence_id"] != occurrence_id
            or checkpoint_row["sequence"] != row["source_checkpoint_sequence"]
            or checkpoint_row["phase"] != row["source_checkpoint_phase"]
            or checkpoint_row["kind"] != row["source_checkpoint_kind"]
            or checkpoint_row["semantic_fingerprint"]
            != row["source_checkpoint_fingerprint"]
        ):
            raise SidecarChildBindingReadCorruption(_CHECKPOINT_DRIFT_TEXT)
        child_job_row = conn.execute(
            "SELECT 1 FROM jobs WHERE job_id = ?", (row["child_job_id"],)
        ).fetchone()
        if child_job_row is None:
            raise SidecarChildBindingReadCorruption(_MISSING_CHILD_JOB_TEXT)
        return {column: row[column] for column in _BINDING_READ_COLUMNS}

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
