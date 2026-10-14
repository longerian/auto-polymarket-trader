"""Private read-only durable unified structural scene repository over
the isolated V3 store (V3-04V3d3c4a).

This module owns exactly one narrow read-only seam over the durable
unified truths of one registered sidecar occurrence:
:meth:`SidecarUnifiedSceneReadRepository.read_durable_unified_scene`.
One plain SQLite ``BEGIN`` read transaction through ``COMMIT`` covers
the occurrence registration, the current parent ``jobs`` projection,
the complete parent ``job_transition_events`` ledger, the complete
sidecar checkpoint ledger, the complete occurrence-scoped
``daily_review_sidecar_child_job_bindings`` batch, every referenced
current child ``jobs`` projection, and every referenced child's
complete bounded ``job_transition_events`` ledger, and returns the
strictly decoded values as one plain frozen scene container with a
fixed redacted repr — nothing more. The deferred read transaction
starts its snapshot with the first scoped read, so a concurrent writer
may commit before or after it; the result describes exactly that one
completed read view and carries no ongoing fence. The d3c1, d3c2, and
d3c3 public readers each own their own separate read transactions:
this repository never calls them and never joins their separately
committed results into an alleged single snapshot, and no read after
the commit repairs or silently refreshes the view. The repository
inserts, updates, deletes, claims, retries, repairs, and dispatches
nothing, calls no provider or Agent, reads no clock, and exposes no
capability or writer method: it is never a durable registration
verdict, an exact replay resolver, a claim/lease write fence, a policy
authorization, a schedulability verdict, a child success, a parent
finish, or a run GREEN claim, and it can never be handed to a writer
as authorization.

Inside that one read view every value is strictly decoded and
validated through the existing predecessor decoders and pure chain
validators — never a weaker duplicate: the registration row through
the V3-04V1 occurrence decoder, the parent and each child projection
through the V3-02C1 snapshot decoder, every parent and child
transition event through the V3-02C2 event decoder plus the pure
anchored chain validator proving anchor, adjacency, identity,
continuity, and head-projection agreement, the immutable parent
fingerprint independently recomputed and compared with the stored
registration, every checkpoint row through the V3-04V1 checkpoint
decoder plus the pure chain validator proving the fixed order, the
lineage binding, the operation-key rule, and the authorized-attempt
bounds, and the binding rows copied as exact untrusted 42-column
structural values with the BLOB bytes preserved without coercion. The
queries are bounded and never an unbounded join or cross-product: the
parent scene first, then the complete binding batch cardinality
preflighted at the existing 64-unit cap with the four payload-BLOB
lengths before one payload byte is materialized — at most 65 binding
scalar/length rows ordered by ordinal, so a 65th row is typed
fixed-text corruption; each of the four binding BLOBs at most 1 MiB;
the four payload lengths of all rows together at most 16 MiB
aggregate; at most nine checkpoint rows for the fixed eight-cell
chain; at most
:data:`SIDECAR_UNIFIED_EVENT_PROOF_BUDGET` plus one parent or per
child event rows; and at most
:data:`SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET` child event rows in
total including the overflow probes, so an oversized history is the
typed fixed-text no-proof/unsupported-history outcome, never a
truncated proof. Every bound is a read resource ceiling only, never a job
retry, admission, claim, deadline, or scheduling rule. Missing,
foreign, duplicate, skipped, reordered, cross-wired, or malformed
present rows are strictly rejected — never silently deduplicated,
never returned as a partial batch. The complete binding batch's
structural comparison against the genuine source and the per-child
proof that the ledger is anchored at the exact initial SCHEDULED
``DomainJob`` snapshot encoded in its binding are deliberately not
performed here; the small application composition that holds the
genuine c4c2 result performs them over this scene. Zero binding rows
over an existing occurrence is ``None`` only after the successful
registered read and the complete valid parent scene; a partial or
malformed present batch can never become absence.

Failures classify by **origin**, never by exception text, in three
fixed value-free categories with neither a ``__cause__`` nor a
``__context__`` carrying any value: a malformed request argument —
anything but an exact non-empty ``str`` — or an unregistered occurrence
is a typed rejection raised before or inside the transaction with no
repair; a present registration, projection, event ledger, checkpoint
chain, binding row, or child scene that is missing, duplicate,
skipped, reordered, foreign, forged, drifted, beyond the frozen read
bounds, or otherwise invalid is typed fixed-text corruption — the
typed no-proof/unsupported-history outcome for an over-budget ledger
included; and every failure originating at a SQL call site — ``BEGIN``,
any scoped execute or fetch, ``COMMIT``, or the best-effort rollback —
is the one dedicated typed read-unavailable/uncertain failure,
regardless of the underlying exception's class or text. The origin
fence is structural: the repository's private SQL wrappers convert
every failure at those call sites into one module-private marker
before it can carry any class or text, because a hostile connection
can raise even the repository's own typed classes over hostile or
spoofed fixed text from any SQL call — and every direct post-fetch
field access, slice materialization, and comparison outside the
strictly fenced decoders runs through the same fence, because a
hostile cursor can likewise return row or scalar objects whose access
or comparison dunders raise anything, so the marker covers the
fetched rows and their values too. Every multi-row fetch is
materialized by bounded manual iteration that consumes at most the
statement's documented row budget — the budget's final row is itself
the overflow probe — so a hostile iterable that ignores the SQL
``LIMIT`` is consumed only up to that finite bound and never beyond. A
typed error reaching the
transaction shell's handlers therefore originates in the repository's
own validation code by construction and re-emerges, after the handler
and any best-effort rollback have finished, as a fresh fixed-text
error object of its own category, never the caught object; a failed
cleanup supersedes any already-classified category the same way.
Genuine ``sqlite3.Row`` values pass every fence unchanged and keep
their decoder semantics, so present durable corruption stays present
corruption. Every
unavailable failure is raised outside every except handler so no
underlying error survives as hidden context, never absence or
corruption. No id, handle, input byte, ref, token, path, digest, SQL
text, or hostile exception text is ever exposed in a message, repr, or
chained context, and no retry, repair, cleanup, row write, claim,
provider call, clock, or network access follows any failure.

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
from datetime import datetime, timedelta, timezone

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobSubjectType,
    SidecarCheckpointRecord,
)
from trader.persistence.errors import (
    SidecarUnifiedReadCorruption,
    SidecarUnifiedReadRejection,
    SidecarUnifiedReadUnavailable,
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

#: The documented finite parent and per-child event proof budget of one
#: read view. The bound is a read resource ceiling over one job's
#: complete transition-event ledger — far above every legitimate
#: claim/reclaim cycle of the bounded sidecar jobs this seam serves —
#: and never a job retry, admission, claim, deadline, or scheduling
#: rule: a history beyond the budget is the typed fixed-text no-proof
#: unsupported-history outcome, never a truncated proof.
SIDECAR_UNIFIED_EVENT_PROOF_BUDGET = 64

#: One row beyond the proof budget detects overflow, so each single
#: ordered event read fetches at most 65 rows and never materializes an
#: unbounded result.
_EVENT_READ_LIMIT = SIDECAR_UNIFIED_EVENT_PROOF_BUDGET + 1

#: The frozen maximum total of child transition-event rows one read
#: view may fetch including the overflow probes: the frozen batch bound
#: times the per-child fetch limit (64 * 65 = 4,160). The bound is a
#: read resource ceiling over the whole occurrence-scoped child ledger
#: cross-product — the bounded queries already imply it, and the
#: explicit counter enforces it — and never a scheduling rule.
SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET = 64 * _EVENT_READ_LIMIT

#: One row beyond the fixed eight-cell checkpoint chain detects
#: overflow, so the single ordered read fetches at most 9 checkpoint
#: rows and never materializes an unbounded result.
_CHECKPOINT_READ_LIMIT = len(SIDECAR_CHECKPOINT_SEQUENCE) + 1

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

#: The frozen maximum aggregate of the four payload BLOB lengths across
#: every row of one occurrence-scoped batch — a proof resource ceiling
#: over the whole batch, checked in the same bounded scalar preflight
#: before any payload byte is materialized, and never an admission,
#: retry, deadline, or scheduler rule.
_MAX_AGGREGATE_PAYLOAD_BYTES = 16 * 1_048_576

#: The frozen count of payload-length cells one preflight row carries;
#: the bounded scalar materialization consumes at most these four,
#: never a hostile unbounded slice.
_LENGTH_CELL_COUNT = 4

#: The fixed checkpoint sequence of the one SPAWN COMPLETED boundary
#: the unified structural read view structurally presupposes — the v14
#: binding relation pins every row's source checkpoint to exactly this
#: cell — so a valid prefix shorter than it is present corruption,
#: never absence. The genuine-source comparison of that row against
#: the caller's c4c2 completion stays in the application composition.
_SPAWN_COMPLETION_SEQUENCE = 4

_MALFORMED_OCCURRENCE_TEXT = (
    "the durable unified scene read requires one exact non-empty text occurrence id"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the durable unified scene read references a sidecar occurrence "
    "that is not registered in this store"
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
    "finite unified proof budget; an oversized history is a typed "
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

_CHECKPOINT_PREFIX_SHORT_TEXT = (
    "the persisted sidecar checkpoint ledger of the occurrence is a "
    "valid prefix shorter than the sequence-4 spawn-completed boundary "
    "every unified structural read view presupposes; a shorter prefix "
    "is typed present corruption, never absence or a partial value"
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

_OVERSIZED_AGGREGATE_TEXT = (
    "the persisted child-job binding payload lengths of one occurrence "
    "are together beyond the frozen structural aggregate bound; the "
    "bound is a proof resource ceiling and corrupt rows are never "
    "truncated or repaired"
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
    "finite unified per-child or total proof budget; an oversized "
    "history is a typed no-proof unsupported-history outcome, never a "
    "truncated proof"
)

_CHILD_LEDGER_CORRUPT_TEXT = (
    "the persisted child transition-event ledger does not reconstruct "
    "as the complete anchored chain of kernel-accepted transitions "
    "whose head equals the current projection; corrupt rows are never "
    "normalized or repaired"
)

_SCENE_SHAPE_TEXT = (
    "the durable unified scene requires one bounded exact occurrence "
    "id, one parent DomainJob with the sidecar parent contract, one "
    "hex parent fingerprint, one UTC registration time, exact bounded "
    "tuples of parent transition-event and checkpoint records, one "
    "bounded exact tuple of exact binding row mappings, and one "
    "parallel bounded exact tuple of per-child projection-and-ledger "
    "scenes"
)

_SCENE_CONTRACT_TEXT = (
    "the strictly decoded durable truths of the occurrence do not "
    "satisfy the frozen unified scene contract; present corruption is "
    "never relabeled as an uncertain read outcome"
)

_READ_UNAVAILABLE_TEXT = (
    "the durable unified scene could not be read; the read outcome is "
    "unknown and no value is returned"
)

#: Private sentinel marking a transaction whose outcome must become the
#: typed read-unavailable failure. The failure is raised only after the
#: except handler has finished, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_READ_FAILED = object()


class _SqlFailure(Exception):
    """Private origin marker for any failure at a SQL call site.

    Raised with no text and no cause by the repository's private SQL
    wrappers over ``BEGIN``, every scoped ``execute`` and its fetch,
    and ``COMMIT``, regardless of the underlying exception's class or
    text — a hostile connection can raise even the repository's own
    typed classes over value-bearing or spoofed fixed text from any
    SQL call, so origin, never text, decides the category. The marker
    is module-private, never rendered, and mapped only to the one
    fresh fixed-text read-unavailable failure.
    """

    __slots__ = ()


_HEX_DIGITS = frozenset("0123456789abcdef")

#: The exact d3a columns of one binding row, copied as-is. The tuple is
#: restated here — not imported from the sibling read modules — because
#: their frozen import fences forbid any other persistence file from
#: mentioning them.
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
class SidecarUnifiedDurableChildScene:
    """One referenced child's strictly decoded durable read view.

    Carries the child job id, the current strictly decoded ``jobs``
    projection, and the complete bounded strictly decoded
    ``job_transition_events`` ledger of that child inside the one
    completed unified read view. The container is immutable with a
    fixed redacted repr; every value inside was decoded and validated
    by the existing predecessor decoders and the pure anchored chain
    validator inside the one read transaction. It is untrusted input
    to the application composition's per-child proof: it is never a
    capability, never write authority, never a schedulability or child
    success claim, and never a registration or replay verdict.
    Constructing one directly is a pure shape fence only — a
    self-consistent value proves nothing about any durable store.
    """

    child_job_id: str
    current_projection: DomainJob
    transition_events: tuple[JobTransitionEventRecord, ...]

    _REPR_TEXT = "<durable unified structural child read scene>"

    def __post_init__(self) -> None:
        if type(self.child_job_id) is not str or not self.child_job_id.strip():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if type(self.current_projection) is not DomainJob:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if self.current_projection.identity.job_id != self.child_job_id:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.transition_events) is not tuple
            or len(self.transition_events) > SIDECAR_UNIFIED_EVENT_PROOF_BUDGET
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
class SidecarUnifiedDurableScene:
    """One plain frozen container over one completed unified read view.

    Carries the strictly decoded durable truths of one occurrence-
    scoped read view: the occurrence id, the current parent
    ``DomainJob`` projection, the stored immutable parent fingerprint,
    the registration time, the complete bounded parent transition-event
    ledger, the complete bounded checkpoint ledger, the complete
    occurrence-scoped binding batch as exact untrusted 42-column row
    mappings — positionally parallel to ``children`` in the read's
    ordinal order — and one per-child scene for every referenced child
    job. The container is immutable with a fixed redacted repr, while
    the row mappings inside stay the plain mutable untrusted values
    they were copied as: mutating an exposed row mapping changes
    nothing durable, proves nothing about any later read, and grants no
    authority. The scene is **UNTRUSTED / STRUCTURAL evidence of one
    consistent read view only** — never a registration verdict, an
    exact replay resolver, a claim/lease write fence, a policy
    authorization, a schedulability verdict, a child success, a parent
    finish, or a run GREEN claim — and the application composition
    that holds the genuine c4c2 source performs the complete parent,
    binding, and per-child proofs over it. Constructing one directly
    is a pure shape fence only.
    """

    occurrence_id: str
    parent_job: DomainJob
    parent_job_fingerprint: str
    registered_at: datetime
    parent_transition_events: tuple[JobTransitionEventRecord, ...]
    checkpoints: tuple[SidecarCheckpointRecord, ...]
    binding_rows: tuple[dict, ...]
    children: tuple[SidecarUnifiedDurableChildScene, ...]

    _REPR_TEXT = "<durable unified structural read scene>"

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
            type(self.parent_transition_events) is not tuple
            or len(self.parent_transition_events) > SIDECAR_UNIFIED_EVENT_PROOF_BUDGET
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        for record in self.parent_transition_events:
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
            if type(child) is not SidecarUnifiedDurableChildScene:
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


class _UnifiedSceneReadRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_UNIFIED_SCENE_READ_REPOSITORY_CAPABILITY = _UnifiedSceneReadRepositoryCapability()


class SidecarUnifiedSceneReadRepository:
    """Read-only durable unified structural scene persistence.

    Constructed only by
    :meth:`CandidateStore.unified_scene_read_repository`, which shares
    the connection ``CandidateStore.open`` already validated, migrated,
    and foreign-key-enabled. The private capability token is a naming
    convention that can be imported, so construction itself fails
    closed as well, exactly like the sibling repositories. The
    repository exposes exactly one public read method, updates nothing,
    and carries no delete, repair, claim, or dispatch edge.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _UnifiedSceneReadRepositoryCapability | None = None,
    ) -> None:
        if capability is not _UNIFIED_SCENE_READ_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarUnifiedSceneReadRepository is constructed only "
                "through CandidateStore.unified_scene_read_repository, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarUnifiedSceneReadRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the private SQL origin fence -------------------------------------------

    def _run(self, sql: str):
        """Run one transaction statement; every failure becomes the marker."""

        try:
            return self._conn.execute(sql)
        except Exception:
            raise _SqlFailure() from None

    def _row(self, sql: str, parameters: tuple = ()):
        """One scoped single-row SQL read under the origin marker."""

        try:
            return self._conn.execute(sql, parameters).fetchone()
        except Exception:
            raise _SqlFailure() from None

    def _rows(self, sql: str, parameters: tuple = (), *, limit: int):
        """One scoped multi-row SQL read under the origin marker.

        The fetched container is materialized inside the fence into one
        plain list by bounded manual iteration, so a hostile fetch
        result that fails to iterate is a SQL-origin failure and —
        because a hostile iterable ignores the statement's SQL
        ``LIMIT`` — at most ``limit`` rows are ever consumed, never an
        unbounded result: the frozen budget's final row is itself the
        overflow probe, and the caller's existing ``len(rows) >=
        limit`` check classifies it. The copied rows are then read only
        through :func:`_cell`/:func:`_tail`, and every later comparison
        over them runs through :func:`_compare`, which keep all
        post-fetch access on the same origin fence.
        """

        rows = []
        try:
            for row in self._conn.execute(sql, parameters).fetchall():
                rows.append(row)
                if len(rows) >= limit:
                    break
            return rows
        except Exception:
            raise _SqlFailure() from None

    # -- the one durable unified scene read ------------------------------------

    def read_durable_unified_scene(
        self, occurrence_id: str
    ) -> SidecarUnifiedDurableScene | None:
        """Return the occurrence's strictly decoded unified scene.

        A malformed argument — anything but an exact non-empty ``str``
        — rejects as the typed fixed-text read rejection before any
        SQL. One plain ``BEGIN`` read transaction through ``COMMIT``
        then covers the occurrence registration, the current parent
        ``jobs`` projection, the complete bounded parent
        ``job_transition_events`` ledger, the complete bounded sidecar
        checkpoint ledger, the complete occurrence-scoped binding batch
        (after the bounded scalar preflight of each row's ordinal and
        four payload-BLOB lengths — at most 65 rows, each BLOB at most
        1 MiB, all lengths together at most 16 MiB aggregate — so every
        frozen bound rejects before any payload byte is materialized),
        every referenced current child ``jobs`` projection, and every
        referenced child's complete bounded ``job_transition_events``
        ledger within the frozen total budget; the deferred snapshot
        starts with the first scoped read and the returned scene
        describes exactly that completed read view with no ongoing
        fence. Every projection, event, and checkpoint value is
        strictly decoded and validated through the existing predecessor
        decoders and pure chain validators, and every oversized history
        is the typed no-proof unsupported-history outcome, never a
        truncated proof. Zero binding rows over an existing occurrence
        with a complete valid parent scene is ``None``; one to 64 rows
        are copied with the referenced child scenes as one plain frozen
        container with a fixed redacted repr. An unregistered
        occurrence is the typed rejection; a present invalid
        registration, projection, ledger, chain, or binding row is
        typed corruption; and every failure originating at a SQL call
        site — begin, any scoped execute or fetch, commit, any direct
        post-fetch field access or comparison on fetched data, or the
        best-effort rollback — is the typed read-unavailable failure
        regardless of the underlying exception's class or text,
        decided by the private SQL origin fence rather than by any
        rendered text, with every multi-row fetch materialized by
        bounded iteration that never consumes beyond the documented
        row budget whose final row is itself the overflow probe. No
        caught exception object ever propagates: the
        repository's own validation categories re-emerge only as fresh
        fixed-text error objects raised after the handler, while a
        failed cleanup supersedes any prior category the same way,
        with no cause, context, or hostile text anywhere. The lookup
        never writes.
        """
        if type(occurrence_id) is not str or not occurrence_id.strip():
            raise SidecarUnifiedReadRejection(_MALFORMED_OCCURRENCE_TEXT)
        outcome: object = _READ_FAILED
        classified: tuple | None = None
        try:
            self._run("BEGIN")
            outcome = self._durable_scene(occurrence_id)
            self._run("COMMIT")
        except _SqlFailure:
            # Every failure originating at a SQL call site — BEGIN, any
            # scoped execute or fetch, or COMMIT — arrives only as this
            # private origin marker, regardless of the underlying
            # exception's class or text: a hostile connection can raise
            # even the repository's own typed classes over hostile or
            # spoofed fixed text from any SQL call, so origin, never
            # text, decides the category. The outcome is the one fresh
            # fixed-text read-unavailable failure, never absence or
            # corruption and never a caller-supplied object.
            outcome = _READ_FAILED
            classified = None
            self._rollback()
        except SidecarUnifiedReadRejection as typed:
            # With every SQL call site fenced, a typed error arriving
            # here originates in the repository's own validation code
            # and keeps its fixed category — re-raised as a fresh
            # fixed-text error object only after this handler and any
            # best-effort rollback have finished, while a failed
            # cleanup always supersedes it with the unavailable
            # failure.
            outcome = _READ_FAILED
            text = _fixed_text(typed)
            if text is not None and self._rollback():
                classified = (SidecarUnifiedReadRejection, text)
        except SidecarUnifiedReadCorruption as typed:
            outcome = _READ_FAILED
            text = _fixed_text(typed)
            if text is not None and self._rollback():
                classified = (SidecarUnifiedReadCorruption, text)
        except Exception:
            # Any remaining non-SQL, non-typed failure through the
            # transaction shell is the same one fixed typed
            # read-unavailable outcome.
            outcome = _READ_FAILED
            classified = None
            self._rollback()
        except BaseException:
            self._rollback()
            raise
        if classified is not None:
            category, text = classified
            raise category(text) from None
        if outcome is _READ_FAILED:
            raise SidecarUnifiedReadUnavailable(_READ_UNAVAILABLE_TEXT) from None
        return outcome

    # -- internals --------------------------------------------------------------

    def _durable_scene(self, occurrence_id: str) -> SidecarUnifiedDurableScene | None:
        """The one-read-view strictly decoded unified durable scene."""

        # The first scoped read starts the transaction's snapshot; the
        # complete parent scene runs first, exactly as the frozen d3c2
        # seam reads it, before any binding or child truth is touched.
        registration_row = self._row(
            "SELECT * FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        )
        if registration_row is None:
            raise SidecarUnifiedReadRejection(_ABSENT_OCCURRENCE_TEXT)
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
        job_row = self._row("SELECT * FROM jobs WHERE job_id = ?", (parent_job_id,))
        if job_row is None:
            raise SidecarUnifiedReadCorruption(_PARENT_ROW_MISSING_TEXT)
        parent_job = _strictly(
            lambda: decode_job_snapshot(job_row),
            _PARENT_SNAPSHOT_CORRUPT_TEXT,
        )
        event_rows = self._rows(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (parent_job_id, _EVENT_READ_LIMIT),
            limit=_EVENT_READ_LIMIT,
        )
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarUnifiedReadCorruption(_EVENT_LEDGER_OVERSIZED_TEXT)
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _EVENT_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(parent_job_id, records, parent_job),
            _EVENT_LEDGER_CORRUPT_TEXT,
        )
        if daily_review_sidecar_parent_fingerprint(parent_job) != stored_fingerprint:
            raise SidecarUnifiedReadCorruption(_REGISTRATION_DRIFT_TEXT)
        checkpoint_rows = self._rows(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence LIMIT ?",
            (occurrence_id, _CHECKPOINT_READ_LIMIT),
            limit=_CHECKPOINT_READ_LIMIT,
        )
        if len(checkpoint_rows) >= _CHECKPOINT_READ_LIMIT:
            raise SidecarUnifiedReadCorruption(_CHECKPOINT_LEDGER_OVERSIZED_TEXT)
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
        # The structural floor of the unified read view: the v14
        # binding relation pins every row's source checkpoint to the
        # sequence-4 SPAWN COMPLETED cell, so a ledger that stops
        # short of that boundary — beside zero binding rows included —
        # is present corruption, never the zero-row absence. This is
        # the structural presupposition only; the genuine-source
        # comparison of the persisted sequence-4 row against the
        # caller's completion belongs to the application composition.
        if len(checkpoints) < _SPAWN_COMPLETION_SEQUENCE:
            raise SidecarUnifiedReadCorruption(_CHECKPOINT_PREFIX_SHORT_TEXT)
        # The bounded scalar preflight: only each row's ordinal identity
        # and its four payload BLOB lengths, at most 65 rows of this
        # same read view and never more, so the frozen batch, per-BLOB,
        # and aggregate bounds all reject before any payload byte is
        # materialized. A length that is not an exact positive integer
        # within the bound — a NULL or otherwise damaged column under a
        # relaxed table — is present corruption, never an unexpected
        # read failure.
        lengths = self._rows(
            "SELECT unit_ordinal, length(source_payload), "
            "length(envelope_payload), length(child_job_snapshot), "
            "length(child_input_payload) "
            "FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
            limit=_READ_ROW_LIMIT,
        )
        if len(lengths) >= _READ_ROW_LIMIT:
            raise SidecarUnifiedReadCorruption(_OVERSIZED_BATCH_TEXT)
        aggregate = 0
        for length_row in lengths:
            for value in _tail(length_row):
                if type(value) is not int or value <= 0 or value > _MAX_PAYLOAD_BYTES:
                    raise SidecarUnifiedReadCorruption(_OVERSIZED_PAYLOAD_TEXT)
                aggregate += value
        if aggregate > _MAX_AGGREGATE_PAYLOAD_BYTES:
            raise SidecarUnifiedReadCorruption(_OVERSIZED_AGGREGATE_TEXT)
        if not lengths:
            return None
        stored = self._rows(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
            limit=_READ_ROW_LIMIT,
        )
        rows = tuple(
            self._structural_row(row, occurrence_id, registration_row) for row in stored
        )
        # The frozen total child-event ceiling — including the overflow
        # probes — is enforced across the whole batch while every child
        # read stays inside the one transaction.
        total_child_events = 0
        children = []
        for row in rows:
            child, fetched = self._child_scene(row["child_job_id"])
            children.append(child)
            total_child_events += fetched
        if total_child_events > SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET:
            raise SidecarUnifiedReadCorruption(_CHILD_LEDGER_OVERSIZED_TEXT)
        # The final assembly reruns the frozen scene contract — the
        # sidecar parent contract, the bounded parallel row/child
        # tuples, and every per-record identity agreement — over values
        # that each already passed their own decoders and validators.
        # A failure here is present corruption of the durable scene,
        # never an uncertain SQL read outcome.
        return _strictly(
            lambda: SidecarUnifiedDurableScene(
                occurrence_id=occurrence_id,
                parent_job=parent_job,
                parent_job_fingerprint=stored_fingerprint,
                registered_at=registered_at,
                parent_transition_events=tuple(records),
                checkpoints=checkpoints,
                binding_rows=rows,
                children=tuple(children),
            ),
            _SCENE_CONTRACT_TEXT,
        )

    def _structural_row(
        self, row: sqlite3.Row, occurrence_id: str, registration_row: sqlite3.Row
    ) -> dict:
        """Copy one binding row's exact values after the local FK checks.

        Referential/row-shape checking only: the v14 foreign-key targets
        must exist inside this same read view and the local
        occurrence/checkpoint identity copies must agree with their
        referenced rows. Every direct field access and every comparison
        over fetched values runs through the private SQL origin fence,
        so a hostile cursor row whose access or comparison dunders
        raise anything is a read failure, never a leaked class or text;
        genuine ``sqlite3.Row`` values pass unchanged. The complete
        binding batch's structural validation against the genuine
        source and the per-child chain proofs are not performed here.
        """

        # Every comparison over fetched values runs under the origin
        # fence: a hostile row can return scalar objects whose
        # comparison dunders raise anything, so drift classification
        # itself stays a repository-owned fresh fixed-text outcome.
        if _compare(
            lambda: (
                _cell(row, "parent_job_id") != _cell(registration_row, "parent_job_id")
                or _cell(row, "parent_job_fingerprint")
                != _cell(registration_row, "parent_job_fingerprint")
            )
        ):
            raise SidecarUnifiedReadCorruption(_OCCURRENCE_DRIFT_TEXT)
        checkpoint_row = self._row(
            "SELECT occurrence_id, sequence, phase, kind, "
            "semantic_fingerprint FROM daily_review_sidecar_checkpoints "
            "WHERE checkpoint_id = ?",
            (_cell(row, "source_checkpoint_id"),),
        )
        if checkpoint_row is None:
            raise SidecarUnifiedReadCorruption(_MISSING_CHECKPOINT_TEXT)
        if _compare(
            lambda: (
                _cell(checkpoint_row, "occurrence_id") != occurrence_id
                or _cell(checkpoint_row, "sequence")
                != _cell(row, "source_checkpoint_sequence")
                or _cell(checkpoint_row, "phase")
                != _cell(row, "source_checkpoint_phase")
                or _cell(checkpoint_row, "kind") != _cell(row, "source_checkpoint_kind")
                or _cell(checkpoint_row, "semantic_fingerprint")
                != _cell(row, "source_checkpoint_fingerprint")
            )
        ):
            raise SidecarUnifiedReadCorruption(_CHECKPOINT_DRIFT_TEXT)
        child_job_row = self._row(
            "SELECT 1 FROM jobs WHERE job_id = ?", (_cell(row, "child_job_id"),)
        )
        if child_job_row is None:
            raise SidecarUnifiedReadCorruption(_MISSING_CHILD_JOB_TEXT)
        return {column: _cell(row, column) for column in _BINDING_READ_COLUMNS}

    def _child_scene(
        self, child_job_id: str
    ) -> tuple[SidecarUnifiedDurableChildScene, int]:
        """One referenced child's decoded scene and fetched row count."""

        job_row = self._row("SELECT * FROM jobs WHERE job_id = ?", (child_job_id,))
        if job_row is None:
            raise SidecarUnifiedReadCorruption(_MISSING_CHILD_JOB_TEXT)
        projection = _strictly(
            lambda: decode_job_snapshot(job_row),
            _CHILD_SNAPSHOT_CORRUPT_TEXT,
        )
        event_rows = self._rows(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (child_job_id, _EVENT_READ_LIMIT),
            limit=_EVENT_READ_LIMIT,
        )
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarUnifiedReadCorruption(_CHILD_LEDGER_OVERSIZED_TEXT)
        child_records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _CHILD_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(child_job_id, child_records, projection),
            _CHILD_LEDGER_CORRUPT_TEXT,
        )
        scene = _strictly(
            lambda: SidecarUnifiedDurableChildScene(
                child_job_id=child_job_id,
                current_projection=projection,
                transition_events=tuple(child_records),
            ),
            _SCENE_CONTRACT_TEXT,
        )
        return scene, len(event_rows)

    def _rollback(self) -> bool:
        """Best-effort rollback; reports whether cleanup succeeded.

        Never raises and never replaces the primary failure: any error
        the cleanup itself meets — a SQLite error, a hostile
        non-SQLite exception from the injected connection's
        ``in_transaction`` or ``ROLLBACK``, or anything else — reports
        failure, and the caller then downgrades the already classified
        outcome to the one fixed typed read-unavailable failure with
        no cause, context, or prior category surviving.
        """

        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            return True
        except Exception:
            return False


def _cell(row, key):
    """Read one fetched row's cell under the SQL origin fence.

    A fetched row is read-channel data, never durable truth: a hostile
    cursor can return row objects whose field access raises anything —
    the repository's own typed classes over value-bearing text
    included — so every direct post-fetch subscript outside the
    strictly fenced decoders runs through this fence and any access
    failure becomes the module-private SQL-origin marker, never a
    leaked class or text. Genuine ``sqlite3.Row`` values pass through
    unchanged and keep their decoder semantics.
    """

    try:
        return row[key]
    except Exception:
        raise _SqlFailure() from None


def _tail(row):
    """Read one fetched preflight row's length cells under the fence.

    The slice result is materialized by bounded manual iteration that
    consumes at most the frozen four length cells — never a hostile
    unbounded slice — inside the fence.
    """

    cells = []
    try:
        for value in row[1:]:
            cells.append(value)
            if len(cells) >= _LENGTH_CELL_COUNT:
                break
        return cells
    except Exception:
        raise _SqlFailure() from None


def _compare(step):
    """Run one post-fetch comparison under the SQL origin fence.

    A fetched value is read-channel data too: a hostile row can return
    scalar objects whose comparison dunders raise anything — the
    repository's own typed classes over value-bearing text included —
    so every direct comparison over fetched values outside the
    strictly fenced decoders runs through this fence and any failure
    becomes the module-private SQL-origin marker. Genuine
    ``sqlite3.Row`` values are plain built-ins whose comparisons never
    raise, so genuine drift classification is unchanged.
    """

    try:
        return step()
    except Exception:
        raise _SqlFailure() from None


def _fixed_text(typed: Exception) -> str | None:
    """Render one repository-owned typed error's fixed text safely.

    With every SQL call site fenced behind the private origin marker,
    a typed error reaching the transaction shell's handlers
    originates in the repository's own validation code, whose messages
    are all module constants; the defensive render returns ``None``
    for any value that cannot render, and the caller then fails
    closed to the one fixed typed read-unavailable failure.
    """

    try:
        return str(typed)
    except Exception:
        return None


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
    raise SidecarUnifiedReadCorruption(text) from None
