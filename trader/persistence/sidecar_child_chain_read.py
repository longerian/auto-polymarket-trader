"""Private read-only durable child-job chain scene repository over the
isolated V3 store (V3-04V3d3c3).

This module owns exactly one narrow read-only seam over the durable
child truths of one registered sidecar occurrence:
:meth:`SidecarChildChainReadRepository.read_durable_child_chain_scene`.
One plain SQLite ``BEGIN`` read transaction through ``COMMIT`` covers
the occurrence registration, the complete occurrence-scoped
``daily_review_sidecar_child_job_bindings`` batch, every referenced
current child ``jobs`` projection, and every referenced child's
complete bounded ``job_transition_events`` ledger, and returns the
strictly decoded values as one plain frozen scene container with a
fixed redacted repr — nothing more. The deferred read transaction
starts its snapshot with the first scoped read, so a concurrent writer
may commit before or after it; the result describes exactly that one
completed read view and carries no ongoing fence, no second independent
repository read may be joined into an alleged single atomic snapshot,
and no read after the commit repairs or silently refreshes it. The
repository inserts, updates, deletes, claims, retries, repairs, and
dispatches nothing, calls no provider or Agent, reads no clock, and
exposes no capability or writer method: it is never a durable
registration verdict, an exact replay resolver, a claim/lease write
fence, a policy authorization, a schedulability verdict, a child
success, a parent finish, or a run GREEN claim, and it can never be
handed to a writer as authorization. This seam deliberately does not
read the parent chain and cannot prove parent/child all-chain
agreement in one transaction.

Inside that one read view every value is strictly decoded and
validated through the existing predecessor decoders — never a weaker
duplicate: each child ``jobs`` projection through the V3-02C1 snapshot
decoder, every child transition event through the V3-02C2 event decoder
plus the pure anchored chain validator proving anchor, adjacency,
identity, continuity, and head-projection agreement, and the binding
rows copied as exact untrusted 42-column structural values with the
BLOB bytes preserved without coercion. The queries are bounded and
never an unbounded cross-product: the complete batch cardinality is
preflighted at the existing 64-unit cap with the four payload BLOB
lengths before one payload byte is materialized — at most 65 binding
rows ordered by ordinal, so a 65th row is typed fixed-text corruption —
and each referenced child's ledger is fetched as at most
:data:`SIDECAR_CHILD_EVENT_PROOF_BUDGET` plus one ordered event rows,
so an oversized child history is the typed fixed-text
no-proof/unsupported-history outcome, never a truncated proof. Both
bounds are read resource ceilings only, never a job retry, admission,
claim, deadline, or scheduling rule. Missing, foreign, duplicate,
skipped, reordered, cross-wired, or malformed present rows are strictly
rejected — never silently deduplicated, never returned as a partial
batch. The complete binding batch's structural comparison against the
genuine source and the per-child proof that the ledger is anchored at
the exact initial SCHEDULED ``DomainJob`` snapshot encoded in its
binding are deliberately not performed here; the small application
composition that holds the genuine c4c2 result performs them over this
scene. Zero binding rows over an existing occurrence is ``None`` only
after that successful registered read; a partial or malformed present
batch can never become absence.

Failures classify in three fixed value-free categories with neither a
``__cause__`` nor a ``__context__`` carrying any value: a malformed
request argument — anything but an exact non-empty ``str`` — or an
unregistered occurrence is a typed rejection raised before or inside
the transaction with no repair; a present projection, event ledger, or
binding row that is missing, duplicate, skipped, reordered, foreign,
drifted, beyond the frozen read bounds, or otherwise invalid is typed
fixed-text corruption — the typed no-proof/unsupported-history outcome
for an over-budget ledger included — and a SQLite read, transaction
begin/commit, or rollback failure — including a rollback failure after
an already-classified corruption, which never leaks its prior category
— is the one dedicated typed read-unavailable/uncertain failure,
raised outside every except handler so no underlying SQLite error
survives as hidden context, never absence or corruption. No id,
handle, input byte, ref, token, path, digest, SQL text, or hostile
exception text is ever exposed in a message, repr, or chained context,
and no retry, repair, cleanup, row write, claim, provider call, clock,
or network access follows any failure.

This module imports only the standard library, the public pure
``trader.jobs`` values, the public persistence error/schema contracts,
and the existing predecessor decoders and pure chain validators; it
imports no application module (the d3b pure codec stays outside
persistence), no scheduler, no Agent, no Product Control, no CLI, no
V2, and no trading surface.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from trader.jobs import DomainJob
from trader.persistence.errors import (
    PersistenceError,
    SidecarChildChainReadCorruption,
    SidecarChildChainReadRejection,
    SidecarChildChainReadUnavailable,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    JobTransitionEventRecord,
    decode_job_transition_event,
    validate_transition_chain,
)
from trader.persistence.job_repository import decode_job_snapshot
from trader.persistence.schema import validate_existing_store

#: The documented finite per-child event proof budget of one read view.
#: The bound is a read resource ceiling over one child job's complete
#: transition-event ledger — far above every legitimate claim/reclaim
#: cycle of the bounded sidecar children this seam serves — and never a
#: job retry, admission, claim, deadline, or scheduling rule: a child
#: history beyond the budget is the typed fixed-text no-proof
#: unsupported-history outcome, never a truncated proof.
SIDECAR_CHILD_EVENT_PROOF_BUDGET = 64

#: One row beyond the proof budget detects overflow, so each child's
#: single ordered read fetches at most 65 event rows and never
#: materializes an unbounded result.
_EVENT_READ_LIMIT = SIDECAR_CHILD_EVENT_PROOF_BUDGET + 1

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
    "the durable child-chain scene read requires one exact non-empty text occurrence id"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the durable child-chain scene read references a sidecar occurrence "
    "that is not registered in this store"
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

_CHILD_SNAPSHOT_CORRUPT_TEXT = (
    "the persisted child job projection does not reconstruct as a "
    "valid immutable DomainJob snapshot; corrupt rows are never "
    "normalized or repaired"
)

_CHILD_LEDGER_OVERSIZED_TEXT = (
    "the persisted child transition-event ledger is beyond the frozen "
    "finite child-chain proof budget; an oversized history is a typed "
    "no-proof unsupported-history outcome, never a truncated proof"
)

_CHILD_LEDGER_CORRUPT_TEXT = (
    "the persisted child transition-event ledger does not reconstruct "
    "as the complete anchored chain of kernel-accepted transitions "
    "whose head equals the current projection; corrupt rows are never "
    "normalized or repaired"
)

_SCENE_SHAPE_TEXT = (
    "the durable child-chain scene requires one bounded exact "
    "occurrence id, one bounded exact tuple of exact binding row "
    "mappings, and one parallel bounded exact tuple of per-child "
    "projection-and-ledger scenes"
)

_SCENE_CONTRACT_TEXT = (
    "the strictly decoded durable truths of the occurrence do not "
    "satisfy the frozen child-chain scene contract; present corruption "
    "is never relabeled as an uncertain read outcome"
)

_READ_UNAVAILABLE_TEXT = (
    "the durable child-chain scene could not be read; the read outcome "
    "is unknown and no value is returned"
)

#: Private sentinel marking a transaction whose outcome must become the
#: typed read-unavailable failure. The failure is raised only after the
#: except handler has finished, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_READ_FAILED = object()

#: The exact d3a columns of one binding row, copied as-is. The tuple is
#: restated here — not imported from the sibling d3c1 read module —
#: because that module's frozen import fence forbids any other
#: persistence file from mentioning it.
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
class SidecarChildChainDurableChildScene:
    """One referenced child's strictly decoded durable read view.

    Carries the child job id, the current strictly decoded ``jobs``
    projection, and the complete bounded strictly decoded
    ``job_transition_events`` ledger of that child inside the one
    completed read view. The container is immutable with a fixed
    redacted repr; every value inside was decoded and validated by the
    existing predecessor decoders and the pure anchored chain validator
    inside the one read transaction. It is untrusted input to the
    application composition's per-child proof: it is never a
    capability, never write authority, never a schedulability or child
    success claim, and never a registration or replay verdict.
    Constructing one directly is a pure shape fence only — a
    self-consistent value proves nothing about any durable store.
    """

    child_job_id: str
    current_projection: DomainJob
    transition_events: tuple[JobTransitionEventRecord, ...]

    _REPR_TEXT = "<durable child-chain child read scene>"

    def __post_init__(self) -> None:
        if type(self.child_job_id) is not str or not self.child_job_id.strip():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if type(self.current_projection) is not DomainJob:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if self.current_projection.identity.job_id != self.child_job_id:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.transition_events) is not tuple
            or len(self.transition_events) > SIDECAR_CHILD_EVENT_PROOF_BUDGET
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        for record in self.transition_events:
            if type(record) is not JobTransitionEventRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if record.job_id != self.child_job_id:
                raise ValueError(_SCENE_SHAPE_TEXT)

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildChainDurableScene:
    """One plain frozen container over one completed durable read view.

    Carries the occurrence id, the complete occurrence-scoped binding
    batch as exact untrusted 42-column row mappings — positionally
    parallel to ``children`` in the read's ordinal order — and one
    per-child scene for every referenced child job. The container is
    immutable with a fixed redacted repr, while the row mappings inside
    stay the plain mutable untrusted values they were copied as:
    mutating an exposed row mapping changes nothing durable, proves
    nothing about any later read, and grants no authority. The scene is
    **UNTRUSTED / STRUCTURAL evidence of one consistent read view
    only** — never a registration verdict, an exact replay resolver, a
    claim/lease write fence, a policy authorization, a schedulability
    verdict, a child success, a parent finish, or a run GREEN claim —
    and the application composition that holds the genuine c4c2 source
    performs the complete binding and per-child proofs over it.
    Constructing one directly is a pure shape fence only.
    """

    occurrence_id: str
    binding_rows: tuple[dict, ...]
    children: tuple[SidecarChildChainDurableChildScene, ...]

    _REPR_TEXT = "<durable child-chain read scene>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if not self._rows_are_structural():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if not self._children_are_structural():
            raise ValueError(_SCENE_SHAPE_TEXT)

    def _children_are_structural(self) -> bool:
        """Fence the parallel per-child tuple before any adoption.

        Runs only after the row fence has proven the exact bounded
        tuple of exact 42-key dicts, so the zip is bounded and every
        row lookup is a plain dict access. The per-child exact-type and
        positional child-job-id agreement keeps a scrambled or
        cross-wired children tuple out of every later comparison.
        """

        if type(self.children) is not tuple or len(self.children) != len(
            self.binding_rows
        ):
            return False
        for row, child in zip(self.binding_rows, self.children):
            if type(child) is not SidecarChildChainDurableChildScene:
                return False
            if child.child_job_id != row["child_job_id"]:
                return False
        return True

    def _rows_are_structural(self) -> bool:
        """Fence every nested row before any key hashing occurs.

        The exact-container, cardinality, exact-dict, key-count, and
        exact-key-type fences all run before the column-key set is
        constructed, so a hostile key can never leak a raw hashing or
        equality error; every malformed shape normalizes to the
        constructor's one fixed value-free rejection, raised in normal
        flow with no cause and no context.
        """

        if (
            type(self.binding_rows) is not tuple
            or not 1 <= len(self.binding_rows) <= _MAX_BATCH_UNITS
        ):
            return False
        expected_columns = frozenset(_BINDING_READ_COLUMNS)
        column_count = len(_BINDING_READ_COLUMNS)
        for row in self.binding_rows:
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


class _ChildChainReadRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_CHILD_CHAIN_READ_REPOSITORY_CAPABILITY = _ChildChainReadRepositoryCapability()


class SidecarChildChainReadRepository:
    """Read-only durable child-chain scene persistence.

    Constructed only by
    :meth:`CandidateStore.child_job_chain_read_repository`, which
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
        capability: _ChildChainReadRepositoryCapability | None = None,
    ) -> None:
        if capability is not _CHILD_CHAIN_READ_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarChildChainReadRepository is constructed only "
                "through CandidateStore.child_job_chain_read_repository, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarChildChainReadRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the one durable scene read --------------------------------------------

    def read_durable_child_chain_scene(
        self, occurrence_id: str
    ) -> SidecarChildChainDurableScene | None:
        """Return the occurrence's strictly decoded durable child scene.

        A malformed argument — anything but an exact non-empty ``str``
        — rejects as the typed fixed-text read rejection before any
        SQL. One plain ``BEGIN`` read transaction through ``COMMIT``
        then covers the occurrence registration, the complete
        occurrence-scoped binding batch (after the bounded scalar
        preflight of each row's ordinal and four payload-BLOB lengths,
        at most 65 rows: a 65th row is typed corruption before any
        payload is materialized), every referenced current child
        ``jobs`` projection, and every referenced child's complete
        bounded ``job_transition_events`` ledger; the deferred snapshot
        starts with the first scoped read and the returned scene
        describes exactly that completed read view with no ongoing
        fence. Every projection and event value is strictly decoded and
        validated through the existing predecessor decoders and the
        pure anchored chain validator, and the per-child bound — the
        documented finite event proof budget plus one — is the typed
        no-proof unsupported-history outcome when exceeded, never a
        truncated proof. Zero binding rows over an existing occurrence
        is ``None``; one to 64 rows are copied with the referenced
        child scenes as one plain frozen container with a fixed
        redacted repr. An unregistered occurrence is the typed
        rejection; a present invalid projection, ledger, or binding row
        is typed corruption; and a failed read, begin, commit, or
        rollback is the typed read-unavailable failure. The lookup
        never writes.
        """
        if type(occurrence_id) is not str or not occurrence_id.strip():
            raise SidecarChildChainReadRejection(_MALFORMED_OCCURRENCE_TEXT)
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
            raise SidecarChildChainReadUnavailable(_READ_UNAVAILABLE_TEXT)
        return outcome

    # -- internals --------------------------------------------------------------

    def _durable_scene(
        self, occurrence_id: str
    ) -> SidecarChildChainDurableScene | None:
        """The one-read-view strictly decoded durable child scene."""

        conn = self._conn
        # The first scoped read starts the transaction's snapshot.
        occurrence_row = conn.execute(
            "SELECT parent_job_id, parent_job_fingerprint "
            "FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        ).fetchone()
        if occurrence_row is None:
            raise SidecarChildChainReadRejection(_ABSENT_OCCURRENCE_TEXT)
        # The bounded scalar preflight: only each row's ordinal identity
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
            raise SidecarChildChainReadCorruption(_OVERSIZED_BATCH_TEXT)
        for length_row in lengths:
            for value in length_row[1:]:
                if type(value) is not int or value <= 0 or value > _MAX_PAYLOAD_BYTES:
                    raise SidecarChildChainReadCorruption(_OVERSIZED_PAYLOAD_TEXT)
        if not lengths:
            return None
        stored = conn.execute(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
        ).fetchall()
        rows = tuple(
            self._structural_row(row, occurrence_id, occurrence_row) for row in stored
        )
        children = tuple(self._child_scene(row["child_job_id"]) for row in rows)
        # The final assembly reruns the frozen scene contract — the
        # bounded parallel row/child tuples and the per-value identity
        # agreement — over values that each already passed their own
        # decoders and validators. A failure here is present corruption
        # of the durable scene, never an uncertain SQL read outcome.
        return _strictly(
            lambda: SidecarChildChainDurableScene(
                occurrence_id=occurrence_id,
                binding_rows=rows,
                children=children,
            ),
            _SCENE_CONTRACT_TEXT,
        )

    def _structural_row(
        self, row: sqlite3.Row, occurrence_id: str, occurrence_row: sqlite3.Row
    ) -> dict:
        """Copy one binding row's exact values after the local FK checks.

        Referential/row-shape checking only: the v14 foreign-key targets
        must exist inside this same read view and the local
        occurrence/checkpoint identity copies must agree with their
        referenced rows. The complete binding batch's structural
        validation against the genuine source and the per-child chain
        proofs are not performed here.
        """

        conn = self._conn
        if (
            row["parent_job_id"] != occurrence_row["parent_job_id"]
            or row["parent_job_fingerprint"] != occurrence_row["parent_job_fingerprint"]
        ):
            raise SidecarChildChainReadCorruption(_OCCURRENCE_DRIFT_TEXT)
        checkpoint_row = conn.execute(
            "SELECT occurrence_id, sequence, phase, kind, "
            "semantic_fingerprint FROM daily_review_sidecar_checkpoints "
            "WHERE checkpoint_id = ?",
            (row["source_checkpoint_id"],),
        ).fetchone()
        if checkpoint_row is None:
            raise SidecarChildChainReadCorruption(_MISSING_CHECKPOINT_TEXT)
        if (
            checkpoint_row["occurrence_id"] != occurrence_id
            or checkpoint_row["sequence"] != row["source_checkpoint_sequence"]
            or checkpoint_row["phase"] != row["source_checkpoint_phase"]
            or checkpoint_row["kind"] != row["source_checkpoint_kind"]
            or checkpoint_row["semantic_fingerprint"]
            != row["source_checkpoint_fingerprint"]
        ):
            raise SidecarChildChainReadCorruption(_CHECKPOINT_DRIFT_TEXT)
        child_job_row = conn.execute(
            "SELECT 1 FROM jobs WHERE job_id = ?", (row["child_job_id"],)
        ).fetchone()
        if child_job_row is None:
            raise SidecarChildChainReadCorruption(_MISSING_CHILD_JOB_TEXT)
        return {column: row[column] for column in _BINDING_READ_COLUMNS}

    def _child_scene(self, child_job_id: str) -> SidecarChildChainDurableChildScene:
        """One referenced child's strictly decoded projection and ledger."""

        conn = self._conn
        job_row = conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (child_job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarChildChainReadCorruption(_MISSING_CHILD_JOB_TEXT)
        projection = _strictly(
            lambda: decode_job_snapshot(job_row),
            _CHILD_SNAPSHOT_CORRUPT_TEXT,
        )
        event_rows = conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (child_job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildChainReadCorruption(_CHILD_LEDGER_OVERSIZED_TEXT)
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _CHILD_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(child_job_id, records, projection),
            _CHILD_LEDGER_CORRUPT_TEXT,
        )
        return _strictly(
            lambda: SidecarChildChainDurableChildScene(
                child_job_id=child_job_id,
                current_projection=projection,
                transition_events=tuple(records),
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
    raise SidecarChildChainReadCorruption(text) from None
