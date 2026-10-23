"""Private read-only durable PREPARE/SPAWN audit scene repository over
the isolated V3 store (V3-04V3e1a).

This module owns exactly one narrow read-only seam over the durable
PREPARE and SPAWN truths of one registered sidecar occurrence:
:meth:`SidecarPrepareSpawnAuditReadRepository.read_durable_prepare_spawn_audit_scene`.
One plain SQLite ``BEGIN`` read transaction through ``COMMIT`` covers
the occurrence registration, the current parent ``jobs`` projection,
the complete parent ``job_transition_events`` ledger, the complete
sidecar checkpoint ledger as a valid prefix of the fixed chain, the
occurrence's ``daily_review_sidecar_prepare_manifests`` row with its
redundant columns, and the complete occurrence-scoped
``daily_review_sidecar_spawn_attempt_requests`` batch, and returns the
strictly decoded values as one plain frozen scene container with a
fixed redacted repr — nothing more. The deferred read transaction
starts its snapshot with the first scoped read, so a concurrent writer
may commit before or after it; the result describes exactly that one
completed read view and carries no ongoing fence. The V3-04V1, c2b,
c4b1, and e1a-predecessor public readers each own their own separate
read transactions: this repository never calls them and never joins
their separately committed results into an alleged single snapshot,
and no read after the commit repairs or silently refreshes the view.
The repository inserts, updates, deletes, claims, retries, repairs,
and dispatches nothing, calls no provider or Agent, reads no clock,
and exposes no capability or writer method: it is never a completion
gate, a GREEN claim, an authorization to continue work, an exact
replay resolver, or a repair surface, and it can never be handed to a
writer as authorization.

Inside that one read view every value is strictly decoded and
validated through the existing predecessor decoders and pure chain
validators — never a weaker duplicate: the registration row through
the V3-04V1 occurrence decoder, the parent projection through the
V3-02C1 snapshot decoder, every parent transition event through the
V3-02C2 event decoder plus the pure anchored chain validator proving
anchor, adjacency, identity, continuity, and head-projection
agreement, the immutable parent fingerprint independently recomputed
and compared with the stored registration, every checkpoint row
through the V3-04V1 checkpoint decoder plus the pure chain validator
proving the fixed order, the lineage binding, the operation-key rule,
and the authorized-attempt bounds across the complete prefix, the
manifest row through the V3-04V3c1 codec's strict row decoder plus
the repository's own frozen no-transaction manifest binding
revalidation extracted verbatim for this seam, and every spawn-attempt
row through the V3-04V3c4b1 codec's strict row decoder plus the
repository's own frozen no-transaction request binding revalidation
extracted verbatim for this seam. The two extracted validators are
imported from ``trader.persistence.sidecar_repository`` — the one
sanctioned reuse edge of this slice, decided by origin: they own no
transaction and no SQL, their bodies moved verbatim into module-level
functions of their original module so behavior, typed categories, and
fixed texts are unchanged, and this seam re-raises every one of their
failures as its own fresh fixed-text corruption after the handler has
finished.

The audit's structural fences are seam-level, and the Codex scope
correction froze the empty-prefix semantics among them: the valid
V3-04V1 occurrence value permits an empty checkpoint tuple, and a
strictly valid registered occurrence whose PREPARE has not yet
emitted sequence-1 INTENT, whose manifest row is absent, and that
carries no spawn-attempt rows is the genuine-absence ``MISSING_PLAN``
scope — carried as the one empty-prefix scene shape, never corruption.
Every non-empty chain must still be a strict prefix of the fixed
chain, a manifest row presupposes its sequence-1 intent (a manifest
present over an empty chain is present corruption, as is a manifest
genuinely absent at or past the sequence-2 acceptance boundary — the
c2b acceptance the sequence-2 completion presupposes can never be
re-proven), and a spawn-attempt row presupposes its sequence-3 SPAWN
INTENT. A valid sequence-1 intent with a genuinely absent manifest row
is the other genuine-absence shape, also carried as
``manifest=None``. The checkpoint prefix is otherwise never required
to reach any later boundary: unlike the d3c4a seam this read view
structurally presupposes no SPAWN completion, and the missing-SPAWN
case is a first-class observable state, never a prerequisite failure.

The queries are bounded and never an unbounded join or cross-product:
at most :data:`SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET` plus
one parent event rows; at most nine checkpoint rows for the fixed
eight-cell chain; at most two manifest rows so a second row for one
occurrence is typed fixed-text duplicate corruption; and the complete
spawn-attempt batch cardinality preflighted at the frozen 64-unit
batch bound with each payload length before one payload byte is
materialized — at most 65 scalar/length rows ordered by unit ordinal,
each payload at most the frozen c4b1 byte bound, all lengths together
at most the frozen aggregate bound — so an oversized or duplicated
history is the typed fixed-text no-proof/unsupported-history outcome,
never a truncated view. Every bound is a read resource ceiling only,
never a job retry, admission, claim, deadline, or scheduling rule.
Missing, foreign, duplicate, skipped, reordered, cross-wired, or
malformed present rows are strictly rejected — never silently
deduplicated, never returned as a partial batch. The manifest-to-child
binding proof is deliberately not attempted here: the unchanged d3b
structural validator requires a genuine c4c2 completion this seam must
not demand, so child registration and binding rows stay unread and
downstream work stays unproven.

Failures classify by **origin**, never by exception text, in three
fixed value-free categories with neither a ``__cause__`` nor a
``__context__`` carrying any value: a malformed request argument —
anything but an exact non-empty ``str`` — or an unregistered occurrence
is a typed rejection raised before or inside the transaction with no
repair; a present registration, projection, event ledger, checkpoint
chain, manifest row, or spawn-attempt batch that is missing,
duplicate, skipped, reordered, foreign, forged, drifted, beyond the
frozen read bounds, or otherwise invalid is typed fixed-text
corruption — the typed no-proof/unsupported-history outcome for an
over-budget history included; and every failure originating at a SQL
call site — ``BEGIN``, any scoped execute or fetch, ``COMMIT``, or the
best-effort rollback — is the one dedicated typed
read-unavailable/uncertain failure, regardless of the underlying
exception's class or text. The origin fence is structural: the
repository's private SQL wrappers convert every failure at those call
sites into one module-private marker before it can carry any class or
text, because a hostile connection can raise even the repository's
own typed classes over hostile or spoofed fixed text from any SQL
call — and every direct post-fetch field access, slice materialization,
and comparison outside the strictly fenced decoders runs through the
same fence, because a hostile cursor can likewise return row or
scalar objects whose access or comparison dunders raise anything, so
the marker covers the fetched rows and their values too. Every
multi-row fetch is materialized by bounded manual iteration that
consumes at most the statement's documented row budget — the budget's
final row is itself the overflow probe — so a hostile iterable that
ignores the SQL ``LIMIT`` is consumed only up to that finite bound and
never beyond. A typed error reaching the transaction shell's handlers
therefore originates in the repository's own validation code by
construction and re-emerges, after the handler and any best-effort
rollback have finished, as a fresh fixed-text error object of its own
category, never the caught object; a failed cleanup supersedes any
already-classified category the same way. Genuine ``sqlite3.Row``
values pass every fence unchanged and keep their decoder semantics,
so present durable corruption stays present corruption. Every
unavailable failure is raised outside every except handler so no
underlying error survives as hidden context, never absence or
corruption. No id, handle, input byte, ref, token, path, digest, SQL
text, or hostile exception text is ever exposed in a message, repr, or
chained context, and no retry, repair, cleanup, row write, claim,
provider call, clock, or network access follows any failure.

This module imports only the standard library, the public pure
``trader.jobs`` values, the public persistence error/schema contracts,
the existing predecessor decoders and pure chain validators, and the
two frozen no-transaction binding validators of the sidecar
repository module; it imports no application module, no scheduler, no
Agent, no Product Control, no CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
    DomainJob,
    JobSubjectType,
    SidecarCheckpointRecord,
    SidecarPrepareManifestRecord,
)
from trader.persistence.errors import (
    SidecarPrepareSpawnAuditReadCorruption,
    SidecarPrepareSpawnAuditReadRejection,
    SidecarPrepareSpawnAuditReadUnavailable,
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
from trader.persistence.sidecar_prepare_manifest import (
    decode_sidecar_prepare_manifest_row,
)
from trader.persistence.sidecar_repository import (
    _revalidate_prepare_manifest_record_binding,
    _revalidate_spawn_attempt_record_binding,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES,
    SidecarSpawnAttemptRequestRecord,
    decode_sidecar_spawn_attempt_request_row,
)

#: The documented finite parent event proof budget of one read view.
#: The bound is a read resource ceiling over one job's complete
#: transition-event ledger — far above every legitimate claim/reclaim
#: cycle of the bounded sidecar jobs this seam serves — and never a
#: job retry, admission, claim, deadline, or scheduling rule: a
#: history beyond the budget is the typed fixed-text no-proof
#: unsupported-history outcome, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET = 64

#: One row beyond the proof budget detects overflow, so the single
#: ordered event read fetches at most 65 rows and never materializes
#: an unbounded result.
_EVENT_READ_LIMIT = SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET + 1

#: One row beyond the fixed eight-cell checkpoint chain detects
#: overflow, so the single ordered read fetches at most 9 checkpoint
#: rows and never materializes an unbounded result.
_CHECKPOINT_READ_LIMIT = len(SIDECAR_CHECKPOINT_SEQUENCE) + 1

#: The frozen maximum cardinality of one occurrence's complete
#: spawn-attempt request batch, mirroring the frozen c4a/d3 batch
#: bound. The bound is a read resource ceiling only; a batch beyond
#: it is typed fixed-text corruption, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS = 64

#: One row beyond the frozen batch bound detects overflow, so each
#: ordered spawn-attempt read fetches at most 65 rows and never
#: materializes an unbounded result.
_SPAWN_UNIT_READ_LIMIT = SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS + 1

#: The frozen maximum size of one persisted prepare-manifest payload
#: text, materialized only after the bounded scalar length preflight;
#: an oversized present payload is typed corruption before any byte is
#: materialized.
SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES = 1_048_576

#: One manifest row exists per occurrence; one row beyond it is typed
#: duplicate corruption, so the manifest reads fetch at most 2 rows and
#: never materialize an unbounded result.
_MANIFEST_READ_LIMIT = 2

#: The frozen maximum aggregate of the spawn-attempt payload lengths
#: across one occurrence-scoped batch — the frozen batch bound times
#: the frozen c4b1 per-payload byte bound — a proof resource ceiling
#: checked in the same bounded scalar preflight before any payload
#: byte is materialized, and never an admission, retry, deadline, or
#: scheduler rule.
SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS
    * SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES
)

#: The valid V3-04V1 occurrence value permits an empty checkpoint
#: tuple, so the audit's read view permits the one empty-prefix shape
#: exactly as the Codex scope correction froze it: a strictly valid
#: registered occurrence whose PREPARE has not yet emitted sequence-1
#: INTENT and whose manifest row is absent is the genuine-absence
#: ``MISSING_PLAN`` scope, never corruption. The scene contract couples
#: the empty prefix to its only consistent company — no manifest row
#: and no spawn-attempt rows — while every non-empty chain stays a
#: strict prefix of the fixed chain.

#: The fixed checkpoint sequence of the first boundary that
#: presupposes an accepted manifest (the c2b acceptance precedes any
#: sequence-2 append), so a chain at or past it without the manifest
#: row is present inconsistent history, never genuine manifest
#: absence.
_MANIFEST_ACCEPTANCE_BOUNDARY = 2

#: The fixed checkpoint sequence a spawn-attempt request row binds
#: through (the c4b1 write contract requires the chain-ending
#: sequence-3 SPAWN INTENT), so a spawn-attempt batch over a shorter
#: prefix is present inconsistent history, never an observation.
_SPAWN_INTENT_SEQUENCE = 3

_MALFORMED_OCCURRENCE_TEXT = (
    "the durable prepare/spawn audit scene read requires one exact "
    "non-empty text occurrence id"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the durable prepare/spawn audit scene read references a sidecar "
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
    "finite prepare/spawn audit proof budget; an oversized history is "
    "a typed no-proof unsupported-history outcome, never a truncated "
    "view"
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

_MANIFEST_DUPLICATE_TEXT = (
    "the persisted prepare-manifest rows of one occurrence are "
    "duplicated; corrupt rows are never deduplicated or repaired"
)

_MANIFEST_PAYLOAD_OVERSIZED_TEXT = (
    "a persisted prepare-manifest payload length of one occurrence is "
    "malformed or beyond the frozen audit payload bound; corrupt rows "
    "are never truncated or repaired"
)

_MANIFEST_CORRUPT_TEXT = (
    "the persisted prepare-manifest row of one occurrence does not "
    "reconstruct as its canonical frozen semantics or does not bind "
    "the exact registration, parent job, or sequence-1 prepare intent "
    "of its occurrence; corrupt rows are never normalized or repaired"
)

_MANIFEST_MISSING_AFTER_BOUNDARY_TEXT = (
    "the persisted sidecar checkpoint ledger of the occurrence "
    "advanced past the prepare-manifest acceptance boundary without "
    "the occurrence's prepare-manifest row; inconsistent history is "
    "typed present corruption, never manifest absence"
)

_SPAWN_UNIT_BATCH_OVERSIZED_TEXT = (
    "the persisted spawn-attempt request rows of one occurrence are "
    "beyond the frozen audit batch bound; corrupt rows are never "
    "truncated or repaired"
)

_SPAWN_UNIT_PAYLOAD_OVERSIZED_TEXT = (
    "a persisted spawn-attempt request payload length of one "
    "occurrence is malformed or beyond the frozen c4b1 payload bound; "
    "corrupt rows are never truncated or repaired"
)

_SPAWN_UNIT_AGGREGATE_OVERSIZED_TEXT = (
    "the persisted spawn-attempt request payload lengths of one "
    "occurrence are together beyond the frozen audit aggregate bound; "
    "the bound is a proof resource ceiling and corrupt rows are never "
    "truncated or repaired"
)

_SPAWN_UNIT_CORRUPT_TEXT = (
    "a persisted spawn-attempt request row of one occurrence does not "
    "reconstruct as its canonical frozen semantics or does not bind "
    "the exact registration, parent job, sequence-3 SPAWN INTENT, "
    "descriptor, or scene-bound c4a unit identity of its occurrence; "
    "corrupt rows are never normalized or repaired"
)

_SPAWN_UNIT_DUPLICATE_TEXT = (
    "the persisted spawn-attempt request rows of one occurrence "
    "repeat one spawn unit; corrupt rows are never deduplicated or "
    "repaired"
)

_SCENE_SHAPE_TEXT = (
    "the durable prepare/spawn audit scene requires one bounded exact "
    "occurrence id, one parent DomainJob with the sidecar parent "
    "contract, one hex parent fingerprint, one UTC registration time, "
    "one bounded exact tuple of parent transition-event and checkpoint "
    "records in fixed sequence order — the valid empty prefix included, "
    "coupled to an absent manifest and an empty spawn-attempt batch, "
    "with a manifest requiring its sequence-1 intent and a spawn-attempt "
    "batch requiring its sequence-3 chain — one optional exact "
    "manifest record bound to the occurrence, and one bounded exact "
    "tuple of occurrence-bound spawn-attempt records with unique unit "
    "ordinals"
)

_SCENE_CONTRACT_TEXT = (
    "the strictly decoded durable truths of the occurrence do not "
    "satisfy the frozen prepare/spawn audit scene contract; present "
    "corruption is never relabeled as an uncertain read outcome"
)

_READ_UNAVAILABLE_TEXT = (
    "the durable prepare/spawn audit scene could not be read; the "
    "read outcome is unknown and no value is returned"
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


@dataclass(frozen=True, slots=True, repr=False)
class SidecarPrepareSpawnAuditScene:
    """One plain frozen container over one completed audit read view.

    Carries the strictly decoded durable truths of one occurrence-
    scoped read view: the occurrence id, the current parent
    ``DomainJob`` projection, the stored immutable parent fingerprint,
    the registration time, the complete bounded parent transition-event
    ledger, the complete bounded checkpoint ledger as one valid prefix
    of the fixed chain — the valid empty prefix of a registered
    occurrence included, coupled by the frozen scene contract to an
    absent manifest row and an empty spawn-attempt batch — the strictly
    decoded and binding-validated PREPARE manifest record — or ``None``
    only for the two genuine-absence shapes of the valid empty prefix
    and the valid sequence-1 prefix — and the complete occurrence-
    scoped spawn-attempt request batch, each row strictly decoded and
    binding-validated against the same occurrence, with unique unit
    ordinals and its sequence-3 chain. The container is
    immutable with a fixed redacted repr. The scene is **UNTRUSTED /
    STRUCTURAL evidence of one consistent read view only** — it is
    never a completion gate, a GREEN or success claim, an
    authorization to continue work, a registration verdict, an exact
    replay resolver, a claim/lease write fence, a policy decision, or
    a writer/capability — and the application audit composition
    performs the manifest-relative classification over it. Constructing
    one directly is a pure shape fence only; a self-consistent value
    proves nothing about any durable store.
    """

    occurrence_id: str
    parent_job: DomainJob
    parent_job_fingerprint: str
    registered_at: datetime
    parent_transition_events: tuple[JobTransitionEventRecord, ...]
    checkpoints: tuple[SidecarCheckpointRecord, ...]
    manifest: SidecarPrepareManifestRecord | None
    spawn_attempts: tuple[SidecarSpawnAttemptRequestRecord, ...]

    _REPR_TEXT = "<durable prepare/spawn audit read scene>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if type(self.parent_job) is not DomainJob:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.parent_job_fingerprint) is not str
            or len(self.parent_job_fingerprint) != 64
            or any(
                char not in _HEX_DIGITS for char in self.parent_job_fingerprint
            )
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
            or len(self.parent_transition_events)
            > SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        for record in self.parent_transition_events:
            if type(record) is not JobTransitionEventRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if record.job_id != identity.job_id:
                raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.checkpoints) is not tuple
            or len(self.checkpoints) > len(SIDECAR_CHECKPOINT_SEQUENCE)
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
        if self.manifest is not None:
            if type(self.manifest) is not SidecarPrepareManifestRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if self.manifest.manifest.occurrence_id != self.occurrence_id:
                raise ValueError(_SCENE_SHAPE_TEXT)
            # The c2b acceptance presupposes the sequence-1 intent, so
            # a manifest row over an empty checkpoint chain is
            # inconsistent history, never a readable plan.
            if not self.checkpoints:
                raise ValueError(_SCENE_SHAPE_TEXT)
        else:
            # The genuine-absence scope: a manifest may be absent only
            # while the prefix has not advanced past the
            # manifest-acceptance boundary — the valid empty prefix of
            # a registered occurrence included; a longer prefix
            # without the row is inconsistent history, never absence.
            if len(self.checkpoints) >= _MANIFEST_ACCEPTANCE_BOUNDARY:
                raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.spawn_attempts) is not tuple
            or len(self.spawn_attempts)
            > SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        if self.spawn_attempts and len(self.checkpoints) < (
            _SPAWN_INTENT_SEQUENCE
        ):
            # The c4b1 write contract binds every request row to the
            # chain-ending sequence-3 SPAWN INTENT, so a spawn-attempt
            # batch over a shorter prefix — the empty prefix included
            # — is inconsistent history, never an observation.
            raise ValueError(_SCENE_SHAPE_TEXT)
        ordinals: set[int] = set()
        for record in self.spawn_attempts:
            if type(record) is not SidecarSpawnAttemptRequestRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if record.request.occurrence_id != self.occurrence_id:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if record.request.unit_ordinal in ordinals:
                raise ValueError(_SCENE_SHAPE_TEXT)
            ordinals.add(record.request.unit_ordinal)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class _PrepareSpawnAuditReadRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_PREPARE_SPAWN_AUDIT_READ_REPOSITORY_CAPABILITY = (
    _PrepareSpawnAuditReadRepositoryCapability()
)


class SidecarPrepareSpawnAuditReadRepository:
    """Read-only durable PREPARE/SPAWN audit scene persistence.

    Constructed only by
    :meth:`CandidateStore.prepare_spawn_audit_read_repository`, which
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
        capability: _PrepareSpawnAuditReadRepositoryCapability | None = None,
    ) -> None:
        if capability is not _PREPARE_SPAWN_AUDIT_READ_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarPrepareSpawnAuditReadRepository is constructed "
                "only through "
                "CandidateStore.prepare_spawn_audit_read_repository, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarPrepareSpawnAuditReadRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables "
                "it",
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

        The result is materialized inside the fence into one plain
        list by bounded manual iteration over the cursor itself —
        never ``fetchall()``, which would materialize the cursor's
        entire result before the loop could stop — so a hostile cursor
        that fails to iterate is a SQL-origin failure and, because a
        hostile iterable ignores the statement's SQL ``LIMIT``, at
        most ``limit`` rows are ever pulled from the iterator, never
        an unbounded result: the frozen budget's final row is itself
        the overflow probe, the caller's existing ``len(rows) >=
        limit`` check classifies it, and the iterator is never
        advanced one row farther. The copied rows are then read only
        through :func:`_cell`, and every later comparison over them
        runs through :func:`_compare`, which keep all post-fetch
        access on the same origin fence.
        """

        rows = []
        try:
            for row in self._conn.execute(sql, parameters):
                rows.append(row)
                if len(rows) >= limit:
                    break
            return rows
        except Exception:
            raise _SqlFailure() from None

    # -- the one durable prepare/spawn audit scene read --------------------------

    def read_durable_prepare_spawn_audit_scene(
        self, occurrence_id: str
    ) -> SidecarPrepareSpawnAuditScene:
        """Return the occurrence's strictly decoded audit scene.

        A malformed argument — anything but an exact non-empty ``str``
        — rejects as the typed fixed-text read rejection before any
        SQL. One plain ``BEGIN`` read transaction through ``COMMIT``
        then covers the occurrence registration, the current parent
        ``jobs`` projection, the complete bounded parent
        ``job_transition_events`` ledger, the complete bounded sidecar
        checkpoint ledger as a valid prefix of the fixed chain — the
        valid empty prefix included — the occurrence's manifest
        row after the bounded scalar duplicate/length preflight, and
        the complete occurrence-scoped spawn-attempt batch after its
        own bounded scalar cardinality/length preflight; the deferred
        snapshot starts with the first scoped read and the returned
        scene describes exactly that completed read view with no
        ongoing fence. Every projection, event, checkpoint, manifest,
        and spawn-attempt value is strictly decoded and validated
        through the existing predecessor decoders, pure chain
        validators, and the two verbatim-extracted frozen binding
        revalidations, and every oversized history is the typed
        no-proof unsupported-history outcome, never a truncated view.
        A manifest row genuinely absent under the valid empty prefix or
        a valid sequence-1 prefix is carried as ``manifest=None``;
        every other absence or inconsistent company — parent
        projection, a manifest row over an empty chain, a manifest
        absent at or past the acceptance boundary, a spawn-attempt row
        without its sequence-3 chain — is typed present corruption or
        the typed rejection. An unregistered occurrence is the typed
        rejection; and every failure originating at a SQL call site —
        begin, any scoped execute or fetch, commit, any direct
        post-fetch field access or comparison on fetched data, or the
        best-effort rollback — is the typed read-unavailable failure
        regardless of the underlying exception's class or text,
        decided by the private SQL origin fence rather than by any
        rendered text, with every multi-row fetch materialized by
        bounded iteration that never consumes beyond the documented
        row budget whose final row is itself the overflow probe. No
        caught exception object ever propagates: the repository's own
        validation categories re-emerge only as fresh fixed-text error
        objects raised after the handler, while a failed cleanup
        supersedes any prior category the same way, with no cause,
        context, or hostile text anywhere. The lookup never writes.
        """
        if type(occurrence_id) is not str or not occurrence_id.strip():
            raise SidecarPrepareSpawnAuditReadRejection(
                _MALFORMED_OCCURRENCE_TEXT
            )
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
        except SidecarPrepareSpawnAuditReadRejection as typed:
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
                classified = (SidecarPrepareSpawnAuditReadRejection, text)
        except SidecarPrepareSpawnAuditReadCorruption as typed:
            outcome = _READ_FAILED
            text = _fixed_text(typed)
            if text is not None and self._rollback():
                classified = (SidecarPrepareSpawnAuditReadCorruption, text)
        except Exception:
            # Any remaining non-SQL, non-typed failure through the
            # transaction shell is the same one fixed typed
            # read-unavailable/uncertain outcome, never a leaked class
            # or text.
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
            raise SidecarPrepareSpawnAuditReadUnavailable(
                _READ_UNAVAILABLE_TEXT
            ) from None
        return outcome

    # -- internals --------------------------------------------------------------
    def _durable_scene(
        self, occurrence_id: str
    ) -> SidecarPrepareSpawnAuditScene:
        """The one-read-view strictly decoded audit durable scene."""

        # The first scoped read starts the transaction's snapshot; the
        # complete parent scene runs first, exactly as the frozen d3c2
        # seam reads it, before any manifest or spawn-attempt truth is
        # touched.
        registration_row = self._row(
            "SELECT * FROM daily_review_sidecar_occurrences "
            "WHERE occurrence_id = ?",
            (occurrence_id,),
        )
        if registration_row is None:
            raise SidecarPrepareSpawnAuditReadRejection(_ABSENT_OCCURRENCE_TEXT)
        (
            _,
            occurrence_schema_version,
            parent_job_id,
            stored_fingerprint,
            registered_at,
        ) = _strictly(
            lambda: decode_sidecar_occurrence_row(registration_row),
            _OCCURRENCE_CORRUPT_TEXT,
        )
        job_row = self._row(
            "SELECT * FROM jobs WHERE job_id = ?", (parent_job_id,)
        )
        if job_row is None:
            raise SidecarPrepareSpawnAuditReadCorruption(_PARENT_ROW_MISSING_TEXT)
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
            raise SidecarPrepareSpawnAuditReadCorruption(
                _EVENT_LEDGER_OVERSIZED_TEXT
            )
        event_records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _EVENT_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(
                parent_job_id, event_records, parent_job
            ),
            _EVENT_LEDGER_CORRUPT_TEXT,
        )
        if (
            _compare(
                lambda: daily_review_sidecar_parent_fingerprint(parent_job)
            )
            != stored_fingerprint
        ):
            raise SidecarPrepareSpawnAuditReadCorruption(_REGISTRATION_DRIFT_TEXT)
        checkpoint_rows = self._rows(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence LIMIT ?",
            (occurrence_id, _CHECKPOINT_READ_LIMIT),
            limit=_CHECKPOINT_READ_LIMIT,
        )
        if len(checkpoint_rows) >= _CHECKPOINT_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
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
        # The Codex scope correction: the valid V3-04V1 occurrence
        # value permits the empty checkpoint tuple, and the empty
        # prefix with an absent manifest row and no spawn-attempt rows
        # is the genuine-absence MISSING_PLAN scope, never corruption.
        # Every non-empty chain above already proved itself a strict
        # prefix of the fixed chain, and the manifest and spawn-attempt
        # fences below keep their inconsistent company fail-closed.
        occurrence = _strictly(
            lambda: DailyReviewSidecarOccurrence(
                occurrence_id=occurrence_id,
                occurrence_schema_version=occurrence_schema_version,
                parent_job=parent_job,
                parent_job_fingerprint=stored_fingerprint,
                registered_at=registered_at,
                checkpoints=checkpoints,
            ),
            _OCCURRENCE_CORRUPT_TEXT,
        )
        # The bounded manifest preflight: the occurrence's manifest
        # cardinality and payload length, at most two scalar rows of
        # this same read view, so the frozen duplicate and payload
        # bounds reject before any payload byte is materialized. A
        # length that is not an exact positive integer within the
        # bound — a NULL or otherwise damaged column under a relaxed
        # table — is present corruption, never an unexpected read
        # failure.
        manifest_lengths = self._rows(
            "SELECT length(payload_json) "
            "FROM daily_review_sidecar_prepare_manifests "
            "WHERE occurrence_id = ? LIMIT ?",
            (occurrence_id, _MANIFEST_READ_LIMIT),
            limit=_MANIFEST_READ_LIMIT,
        )
        if len(manifest_lengths) >= _MANIFEST_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(_MANIFEST_DUPLICATE_TEXT)
        manifest_record = None
        for length_row in manifest_lengths:
            length = _cell(length_row, 0)
            if (
                type(length) is not int
                or length <= 0
                or length
                > SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES
            ):
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _MANIFEST_PAYLOAD_OVERSIZED_TEXT
                )
        if not manifest_lengths:
            # The one genuine-absence fence: the sequence-2 completion
            # presupposes the c2b acceptance, so a prefix that advanced
            # past the acceptance boundary without the manifest row is
            # inconsistent history, never MISSING_PLAN-shaped absence.
            if len(checkpoints) >= _MANIFEST_ACCEPTANCE_BOUNDARY:
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _MANIFEST_MISSING_AFTER_BOUNDARY_TEXT
                )
        else:
            manifest_rows = self._rows(
                "SELECT * FROM daily_review_sidecar_prepare_manifests "
                "WHERE occurrence_id = ? LIMIT ?",
                (occurrence_id, _MANIFEST_READ_LIMIT),
                limit=_MANIFEST_READ_LIMIT,
            )
            if len(manifest_rows) >= _MANIFEST_READ_LIMIT:
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _MANIFEST_DUPLICATE_TEXT
                )
            decoded = _strictly(
                lambda: decode_sidecar_prepare_manifest_row(manifest_rows[0]),
                _MANIFEST_CORRUPT_TEXT,
            )
            # The frozen c2b binding revalidation, verbatim-extracted
            # from the repository: every persistence-typed failure it
            # raises is re-raised as this seam's own fresh fixed-text
            # corruption after the handler has finished.
            _strictly(
                lambda: _revalidate_prepare_manifest_record_binding(
                    decoded, occurrence
                ),
                _MANIFEST_CORRUPT_TEXT,
            )
            manifest_record = decoded
        # The bounded spawn-attempt preflight: the occurrence-scoped
        # batch cardinality and each payload length, at most 65 scalar
        # rows ordered by unit ordinal, so the frozen batch, per-payload,
        # and aggregate bounds reject before any payload byte is
        # materialized.
        unit_lengths = self._rows(
            "SELECT length(payload_json) "
            "FROM daily_review_sidecar_spawn_attempt_requests "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _SPAWN_UNIT_READ_LIMIT),
            limit=_SPAWN_UNIT_READ_LIMIT,
        )
        if len(unit_lengths) >= _SPAWN_UNIT_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _SPAWN_UNIT_BATCH_OVERSIZED_TEXT
            )
        aggregate = 0
        for length_row in unit_lengths:
            length = _cell(length_row, 0)
            if (
                type(length) is not int
                or length <= 0
                or length > SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES
            ):
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _SPAWN_UNIT_PAYLOAD_OVERSIZED_TEXT
                )
            aggregate += length
        if aggregate > SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _SPAWN_UNIT_AGGREGATE_OVERSIZED_TEXT
            )
        # The one complete ordered batch fetch of this same read view —
        # never a per-unit refetch, so a duplicated unit row under a
        # relaxed table stays visible here and is rejected by the
        # batch uniqueness fence instead of silently collapsing into
        # one fetched row.
        attempts = []
        if unit_lengths:
            unit_rows = self._rows(
                "SELECT * FROM daily_review_sidecar_spawn_attempt_requests "
                "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
                (occurrence_id, _SPAWN_UNIT_READ_LIMIT),
                limit=_SPAWN_UNIT_READ_LIMIT,
            )
            if len(unit_rows) >= _SPAWN_UNIT_READ_LIMIT:
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _SPAWN_UNIT_BATCH_OVERSIZED_TEXT
                )
            for unit_row in unit_rows:
                record = _strictly(
                    lambda row=unit_row: (
                        decode_sidecar_spawn_attempt_request_row(row)
                    ),
                    _SPAWN_UNIT_CORRUPT_TEXT,
                )
                # The frozen c4b1 binding revalidation,
                # verbatim-extracted from the repository: the exact
                # occurrence, parent, sequence-3 intent, descriptor,
                # and scene-bound unit identity proof, re-raised as
                # this seam's own fresh fixed-text corruption after
                # the handler has finished.
                _strictly(
                    lambda value=record: (
                        _revalidate_spawn_attempt_record_binding(
                            value, occurrence
                        )
                    ),
                    _SPAWN_UNIT_CORRUPT_TEXT,
                )
                attempts.append(record)
        # The complete batch's structural uniqueness fence: a repeated
        # unit ordinal, unit id, attempt id, idempotency key, or task
        # identity inside one occurrence's batch is present corruption,
        # never a silently deduplicated view.
        _strictly(
            lambda: _require_unique_spawn_units(attempts),
            _SPAWN_UNIT_DUPLICATE_TEXT,
        )
        # The final assembly reruns the frozen scene contract — the
        # sidecar parent contract, the bounded non-empty checkpoint
        # tuple in fixed sequence order, the manifest presence fence,
        # and every per-record identity agreement — over values that
        # each already passed their own decoders and validators. A
        # failure here is present corruption of the durable scene,
        # never an uncertain SQL read outcome.
        return _strictly(
            lambda: SidecarPrepareSpawnAuditScene(
                occurrence_id=occurrence_id,
                parent_job=parent_job,
                parent_job_fingerprint=stored_fingerprint,
                registered_at=registered_at,
                parent_transition_events=tuple(event_records),
                checkpoints=checkpoints,
                manifest=manifest_record,
                spawn_attempts=tuple(attempts),
            ),
            _SCENE_CONTRACT_TEXT,
        )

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


def _require_unique_spawn_units(attempts: list) -> None:
    """Fence the batch's structural uniqueness; raise on any repeat.

    Pure comparison over already-decoded records only: every unit
    ordinal, unit id, attempt id, idempotency key, and task identity
    must be unique across the whole bounded batch.
    """

    ordinals: set[int] = set()
    unit_ids: set[str] = set()
    attempt_ids: set[str] = set()
    idempotency_keys: set[str] = set()
    task_ids: set[str] = set()
    for record in attempts:
        request = record.request
        if (
            request.unit_ordinal in ordinals
            or request.unit_id in unit_ids
            or request.attempt_id in attempt_ids
            or request.idempotency_key in idempotency_keys
            or request.task_id in task_ids
        ):
            raise ValueError("repeated spawn unit identity")
        ordinals.add(request.unit_ordinal)
        unit_ids.add(request.unit_id)
        attempt_ids.add(request.attempt_id)
        idempotency_keys.add(request.idempotency_key)
        task_ids.add(request.task_id)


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
    raise SidecarPrepareSpawnAuditReadCorruption(text) from None
