"""Private atomic all-unit child-registration transaction writer and
strict decoder over the isolated V3 store (V3-04V3d4c2).

This module owns exactly one narrow write seam over the existing V3-02
``jobs`` projection and the existing frozen v14
``daily_review_sidecar_child_job_bindings`` relation of
V3-04V3d3a:
:meth:`SidecarChildRegistrationRepository.register_sidecar_child_job_batch`.
It adds no column, no migration, and no generic batch API: the
generic ``JobRepository.create`` keeps its one-job-per-transaction
semantics and is never nested or composed here.

One ``BEGIN IMMEDIATE`` transaction holds every decision. Inside it,
the occurrence registration, the exact persisted parent ``DomainJob``
projection, its complete bounded transition-event ledger, the
immutable recomputed parent fingerprint, and the complete bounded
sidecar checkpoint chain are strictly reloaded and revalidated
through the unchanged predecessor decoders and pure chain
validators; the persisted sequence-4 SPAWN ``COMPLETED`` source
checkpoint of the genuine completion is proven equal down to
recorded metadata; and the occurrence's existing binding rows are
read bounded. A complete persisted batch that matches the freshly
derived expected evidence exactly — every column, every BLOB byte,
every derived binding id, every child projection, and every child's
anchored event chain — returns read-only as ``EXACT_REPLAY`` with the
originally stored rows and their original ``registered_at``, without
current claim credentials and after any parent advancement. Only
when no binding row exists may the frozen V3-04V3d2
fresh-registration fence run: the persisted parent must be currently
``RUNNING`` under the caller's exact current claim token and attempt
count, the command ``occurred_at`` must sit at or after
``scheduled_at`` and strictly before both ``lease_until`` and
``deadline_at`` — the same ownership and time checks as
``DailyReviewSidecarRepository.append_checkpoint`` — and the exact
c4c2 sequence-4 completion must be the current checkpoint head; a
historical slot 4 beneath sequence 5+ never authorizes a new batch.
These are read-only authorization checks: this seam applies no
transition, claims, renews, reclaims, appends no checkpoint, and
performs no due selection.

After the fence, every initially scheduled child ``jobs`` row and
every immutable v14 binding row is inserted, reread, and re-proven
inside the same transaction — the persisted snapshot BLOBs must
survive byte-identically and the projections must decode to the
exact expected snapshots — before the one commit. No child row or
binding is visible without its complete sibling set. Any partial,
duplicate, extra, divergent, cross-wired, malformed, or colliding
set, and any job id, job idempotency key, binding id, unit, ordinal,
spec, occurrence, or source-checkpoint collision, is the one typed
fixed value-free conflict that rolls back the entire attempted
transaction; a batch is never finished, repaired, normalized,
replaced, deleted, or adopted. A proven rollback returns a fixed
non-commit rejection; an unprovable commit or rollback outcome
returns the one fixed outcome-unknown failure resolved only by a
fresh strict read or an exact replay call — never an automatic
retry. The claim token is never persisted, rendered, or logged.

This module performs no filesystem access and no publication
verification: input publication is a prerequisite durable fact proven
separately by the read-only d4b2b2b verifier seam before the
transaction begins. Failures carry neither ``__cause__`` nor
``__context__`` values: no id, handle, token, payload, hash, SQL
text, or hostile exception text is ever exposed. The repository is
constructed only through the store factory's private construction
plumbing (no public accessor),
is not exported from the package public API, and imports only the
standard library, the public pure ``trader.jobs`` values, and the
existing predecessor decoders/validators of the persistence layer;
it imports no application module, no scheduler, no Agent, no Product
Control, no CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from types import MappingProxyType

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarPhase,
)
from trader.persistence.errors import (
    PersistenceError,
    SidecarChildRegistrationStoreConflict,
    SidecarChildRegistrationStoreRejection,
    SidecarChildRegistrationStoreUnknown,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    decode_job_transition_event,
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

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

#: One row beyond the frozen batch bound is typed corruption, so the
#: single ordered read fetches at most 65 rows.
_READ_ROW_LIMIT = _MAX_BATCH_UNITS + 1

#: The bounded read of one child's transition-event ledger: the
#: documented parent proof budget restated for children.
_EVENT_READ_LIMIT = 65

#: One row beyond the fixed eight-cell checkpoint chain detects
#: overflow before any row is materialized.
_CHECKPOINT_READ_LIMIT = len(SIDECAR_CHECKPOINT_SEQUENCE) + 1

#: The identity domain marker of the deterministic per-unit binding id.
_BINDING_ID_SCHEMA = "v3.daily-review-sidecar.child-job-binding-id.v1"

#: The one fixed opaque prefix of every binding id.
_BINDING_ID_PREFIX = "v3cjb_"

#: The exact 42 v14 columns of one persisted binding row.
_BINDING_COLUMNS: tuple[str, ...] = (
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

#: The 40 evidence columns the application derives per unit; the two
#: writer-time columns ``binding_id`` and ``registered_at`` are
#: derived here and compared exactly on replay.
_EXPECTED_ROW_COLUMNS: frozenset[str] = frozenset(_BINDING_COLUMNS) - {
    "binding_id",
    "registered_at",
}

_BATCH_ARGUMENT_TEXT = (
    "the all-unit child registration batch requires the exact derived "
    "occurrence, parent lineage, sequence-4 source checkpoint, complete "
    "ordinal-ordered per-unit evidence, and optional fresh-write "
    "authorization tuple"
)

_UNIT_ARGUMENT_TEXT = (
    "one all-unit child registration unit requires the exact initial "
    "DomainJob snapshot and its complete v14 binding evidence columns"
)

_ABSENT_OCCURRENCE_TEXT = (
    "the all-unit child registration references a sidecar occurrence "
    "that is not registered in this store"
)

_SCENE_CORRUPT_TEXT = (
    "the persisted occurrence, parent projection, event chain, or "
    "checkpoint chain of the registration does not reconstruct as its "
    "canonical frozen truth; corrupt rows are never normalized or "
    "repaired"
)

_PARENT_MISMATCH_TEXT = (
    "the persisted parent of the registration occurrence is not the "
    "exact durable parent the genuine completion binds"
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

_REPLAY_CONFLICT_TEXT = (
    "the persisted child-registration batch of the occurrence is "
    "partial, divergent, or corrupt; a batch is never repaired, "
    "completed, replaced, or adopted"
)

_MISSING_AUTHORIZATION_TEXT = (
    "a fresh all-unit child registration requires the fresh-write "
    "authorization tuple of the parent's current claim"
)

_PARENT_NOT_RUNNING_TEXT = (
    "a fresh all-unit child registration requires the parent job to be "
    "currently running"
)

_ATTEMPT_MISMATCH_TEXT = (
    "the fresh-write authorization attempt count is not the parent "
    "job's current attempt count"
)

_TOKEN_MISMATCH_TEXT = (
    "the fresh-write authorization claim token does not match the "
    "parent job's current lease"
)

_BEFORE_SCHEDULE_TEXT = (
    "the fresh-write authorization occurred_at cannot precede the "
    "parent job's scheduled_at"
)

_LEASE_EXPIRED_TEXT = (
    "the fresh-write authorization occurred_at must precede the parent "
    "job's lease_until; equality at lease expiry cannot register"
)

_DEADLINE_TEXT = (
    "the fresh-write authorization occurred_at must precede the parent job's deadline"
)

_HEAD_NOT_SOURCE_TEXT = (
    "a fresh all-unit child registration requires the exact sequence-4 "
    "spawn completion as the current checkpoint head; a historical "
    "slot beneath a later head cannot authorize a new batch"
)

_COLLISION_TEXT = (
    "the all-unit child registration collides with an existing child "
    "job, idempotency key, or binding identity; nothing is replaced, "
    "adopted, or repaired"
)

_INSERT_FAILED_TEXT = (
    "the all-unit child registration insert failed before commit; a "
    "proven rollback left no newly inserted child job or binding row"
)

_UNKNOWN_TEXT = (
    "the all-unit child registration commit outcome is unknown; no "
    "disposition is returned and durable state must be resolved only "
    "by a fresh strict read or an exact replay call"
)

_HEX_DIGITS = frozenset("0123456789abcdef")

_SPAWN_COMPLETION_SEQUENCE = 4

#: Private sentinel marking a batch transaction whose outcome must be
#: decided only after its except handlers have finished: the typed
#: failure is raised in normal flow, so neither ``__cause__`` nor
#: ``__context__`` can carry the underlying value-bearing error.
_BATCH_FAILED = object()


class SidecarChildRegistrationDisposition(StrEnum):
    """The closed registration disposition of the one batch operation.

    ``REGISTERED`` states that the complete child ``jobs`` rows and
    immutable v14 binding rows of the batch committed together in one
    transaction after every proof and fence passed. ``EXACT_REPLAY``
    states that an already persisted complete batch matched the
    freshly re-derived request exactly and was returned read-only
    with its original rows, snapshots, and original
    ``registered_at``. The closed vocabulary holds exactly these two
    members; the receipt proves registration only and grants no
    claim, lease, due-selection, execution, scheduling, child-success,
    parent-finish, aggregate, GREEN, Product Control, approval, or
    trading authority.
    """

    REGISTERED = "registered"
    EXACT_REPLAY = "exact_replay"


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildRegistrationUnit:
    """One app-derived per-unit expected evidence and initial snapshot.

    Carries the exact initially scheduled child ``DomainJob`` and the
    exact 40 derived v14 evidence columns of its binding row — every
    value derived by the application from the one genuine source and
    the active d4c1 policy, never caller-supplied spellings.
    Construction rechecks the exact shapes and the row/job agreement
    the writer then proves against the persisted bytes; it grants no
    authority by itself.
    """

    child_job: DomainJob
    row: dict

    _REPR_TEXT = "<sidecar child registration unit evidence>"

    def __post_init__(self) -> None:
        if type(self.child_job) is not DomainJob:
            raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        if type(self.row) is not dict or set(self.row) != (_EXPECTED_ROW_COLUMNS):
            raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        for key in self.row:
            if type(key) is not str:
                raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        for key in (
            "occurrence_id",
            "source_checkpoint_id",
            "child_job_id",
            "parent_job_id",
            "descriptor_id",
            "inventory_id",
            "spec_id",
            "unit_id",
            "proof_id",
            "accepted_external_handle",
            "child_input_ref",
        ):
            if not _is_bounded_text(self.row[key]):
                raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        for key in (
            "source_checkpoint_fingerprint",
            "parent_job_fingerprint",
            "descriptor_fingerprint",
            "inventory_fingerprint",
            "spec_fingerprint",
            "unit_fingerprint",
            "proof_fingerprint",
            "source_payload_sha256",
            "envelope_fingerprint",
            "child_job_fingerprint",
            "child_input_hash",
            "child_input_payload_sha256",
        ):
            if not _is_hex64(self.row[key]):
                raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        for key in (
            "binding_schema_version",
            "source_checkpoint_sequence",
            "descriptor_contract_version",
            "inventory_contract_version",
            "spec_contract_version",
            "unit_ordinal",
            "batch_unit_count",
            "child_max_attempts",
        ):
            if type(self.row[key]) is not int:
                raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        for key in (
            "source_checkpoint_phase",
            "source_checkpoint_kind",
            "child_created_at",
            "child_scheduled_at",
            "child_deadline_at",
        ):
            if not _is_bounded_text(self.row[key]):
                raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        for key in (
            "source_payload",
            "envelope_payload",
            "child_job_snapshot",
            "child_input_payload",
        ):
            blob = self.row[key]
            if type(blob) is not bytes or not blob:
                raise ValueError(_UNIT_ARGUMENT_TEXT) from None
        job = self.child_job
        if (
            self.row["child_job_id"] != job.identity.job_id
            or self.row["child_input_ref"] != job.input_ref
            or self.row["child_input_hash"] != job.input_hash
            or self.row["child_max_attempts"] != job.max_attempts
            or self.row["child_created_at"] != job.created_at.isoformat()
            or self.row["child_scheduled_at"] != job.scheduled_at.isoformat()
            or self.row["child_deadline_at"] != job.deadline_at.isoformat()
        ):
            raise ValueError(_UNIT_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildRegistrationBatch:
    """One complete app-derived registration request over one source.

    Carries the derived occurrence, the exact durable parent lineage,
    the genuine completion's sequence-4 source checkpoint, the
    complete ordinal-ordered per-unit evidence — one per descriptor
    unit with no subset, reordering, or replacement — and the optional
    fresh-write authorization tuple ``(claim_token,
    expected_attempt_count, occurred_at)``. The tuple is required only
    when the transaction selects the new-write path; it is a credential
    of the existing parent claim, never a request to claim, renew, or
    reclaim, and the claim token is never persisted or rendered.
    """

    occurrence_id: str
    parent_job_id: str
    parent_job_fingerprint: str
    source_checkpoint: SidecarCheckpointRecord
    units: tuple[SidecarChildRegistrationUnit, ...]
    authorization: tuple[str, int, datetime] | None = None

    _REPR_TEXT = "<sidecar child registration batch>"

    def __post_init__(self) -> None:
        for name in ("occurrence_id", "parent_job_id"):
            if not _is_bounded_text(getattr(self, name)):
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        if not _is_hex64(self.parent_job_fingerprint):
            raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        checkpoint = self.source_checkpoint
        if type(checkpoint) is not SidecarCheckpointRecord or (
            checkpoint.sequence != _SPAWN_COMPLETION_SEQUENCE
            or checkpoint.phase is not SidecarPhase.SPAWN
            or checkpoint.kind is not SidecarCheckpointKind.COMPLETED
            or checkpoint.occurrence_id != self.occurrence_id
            or checkpoint.parent_job_id != self.parent_job_id
        ):
            raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        if (
            type(self.units) is not tuple
            or not 1 <= len(self.units) <= _MAX_BATCH_UNITS
        ):
            raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        for unit in self.units:
            if type(unit) is not SidecarChildRegistrationUnit:
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None
            try:
                SidecarChildRegistrationUnit.__post_init__(unit)
            except Exception:
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        for index, unit in enumerate(self.units):
            row = unit.row
            if (
                row["unit_ordinal"] != index + 1
                or row["occurrence_id"] != self.occurrence_id
                or row["parent_job_id"] != self.parent_job_id
                or row["parent_job_fingerprint"] != self.parent_job_fingerprint
                or row["source_checkpoint_id"] != checkpoint.checkpoint_id
                or row["batch_unit_count"] != len(self.units)
            ):
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        authorization = self.authorization
        if authorization is not None:
            if (
                type(authorization) is not tuple
                or len(authorization) != 3
                or not _is_bounded_text(authorization[0])
                or type(authorization[1]) is not int
                or authorization[1] < 1
                or type(authorization[2]) is not datetime
                or authorization[2].utcoffset() != timedelta(0)
            ):
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildRegistrationStoreOutcome:
    """The one immutable persisted batch outcome of the transaction.

    Carries the closed disposition, the occurrence, the one original
    ``registered_at`` timestamp of the complete batch, the exact
    persisted initially scheduled child snapshots in ordinal order,
    and the exact persisted 42-column binding rows in ordinal order.
    It is redacted evidence of what was proven and persisted; it
    grants no claim, lease, scheduling, execution, or completion
    authority.
    """

    disposition: SidecarChildRegistrationDisposition
    occurrence_id: str
    registered_at: str
    children: tuple[DomainJob, ...]
    rows: tuple[MappingProxyType, ...]

    _REPR_TEXT = "<sidecar child registration store outcome>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildRegistrationDisposition:
            raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        if not _is_bounded_text(self.occurrence_id) or not _is_bounded_text(
            self.registered_at
        ):
            raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        if (
            type(self.children) is not tuple
            or type(self.rows) is not tuple
            or not 1 <= len(self.children) <= _MAX_BATCH_UNITS
            or len(self.children) != len(self.rows)
        ):
            raise ValueError(_BATCH_ARGUMENT_TEXT) from None
        for child, row in zip(self.children, self.rows):
            # Every persisted row is carried as one deeply
            # immutable read-only mapping over its exact stored
            # values; persisted bytes are never mutable through
            # the outcome or any receipt built on it.
            if type(child) is not DomainJob or type(row) is not (MappingProxyType):
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None
            if set(row) != frozenset(_BINDING_COLUMNS):
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None
            if row["child_job_id"] != child.identity.job_id:
                raise ValueError(_BATCH_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


class _ChildRegistrationRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_CHILD_REGISTRATION_REPOSITORY_CAPABILITY = _ChildRegistrationRepositoryCapability()


class SidecarChildRegistrationRepository:
    """The one atomic all-unit child-job/binding batch writer.

    Constructed only by
    the ``CandidateStore`` factory's private construction plumbing, which shares
    the connection ``CandidateStore.open`` already validated,
    migrated, and foreign-key-enabled. The private capability token
    is a naming convention that can be imported, so construction
    itself fails closed as well. The repository exposes exactly one
    public batch method, claims nothing, appends no checkpoint, and
    connects to no scheduler, runtime, or provider surface.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _ChildRegistrationRepositoryCapability | None = None,
    ) -> None:
        if capability is not _CHILD_REGISTRATION_REPOSITORY_CAPABILITY:
            raise TypeError(
                "SidecarChildRegistrationRepository is constructed only "
                "through the CandidateStore factory's private "
                "construction plumbing, "
                "which validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "SidecarChildRegistrationRepository requires PRAGMA "
                "foreign_keys to already be enabled on the connection; "
                "construct it through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- the one atomic batch registration ---------------------------------

    def register_sidecar_child_job_batch(
        self, batch: SidecarChildRegistrationBatch
    ) -> SidecarChildRegistrationStoreOutcome:
        """Register or exactly replay one complete all-unit batch.

        One ``BEGIN IMMEDIATE`` transaction performs the strict
        durable reloads, the replay-or-new-write decision, the frozen
        fresh-registration fence, and — on the new-write path only —
        every child ``jobs`` and binding insert with its in-transaction
        read-back proof, before the one commit. A proven rollback of
        any failure returns the typed fixed non-commit rejection or
        conflict; an unprovable commit/rollback outcome returns the
        one fixed outcome-unknown failure. No retry, repair, or
        fallback ever follows.
        """
        if type(batch) is not SidecarChildRegistrationBatch:
            raise TypeError(
                "register_sidecar_child_job_batch requires one "
                "SidecarChildRegistrationBatch"
            )
        try:
            SidecarChildRegistrationBatch.__post_init__(batch)
        except Exception:
            raise TypeError(
                "register_sidecar_child_job_batch requires one "
                "SidecarChildRegistrationBatch"
            ) from None
        outcome: object = _BATCH_FAILED
        failure: BaseException | None = None
        begun = False
        try:
            self._begin_immediate()
            begun = True
            result = self._register_locked(batch)
            self._commit()
            outcome = result
        except sqlite3.IntegrityError:
            # An identity collision surfaced at the insert
            # boundary — including the deterministic binding
            # id's unique edge — is, after a proven rollback,
            # the typed fixed conflict with nothing persisted.
            if self._rollback_proven(begun):
                failure = SidecarChildRegistrationStoreConflict(_COLLISION_TEXT)
            else:
                failure = SidecarChildRegistrationStoreUnknown(_UNKNOWN_TEXT)
        except PersistenceError as caught:
            # A proven rollback preserves the typed category; an
            # unprovable commit or rollback outcome becomes the one
            # fixed unknown failure. Both are raised only after this
            # handler has finished, so no value-bearing error can
            # survive as a hidden cause or context.
            if self._rollback_proven(begun):
                failure = caught
            else:
                failure = SidecarChildRegistrationStoreUnknown(_UNKNOWN_TEXT)
        except Exception:
            if self._rollback_proven(begun):
                failure = SidecarChildRegistrationStoreRejection(_INSERT_FAILED_TEXT)
            else:
                failure = SidecarChildRegistrationStoreUnknown(_UNKNOWN_TEXT)
        except BaseException:
            self._rollback_quiet()
            raise
        if outcome is _BATCH_FAILED:
            assert failure is not None
            raise failure from None
        return outcome  # type: ignore[return-value]

    # -- the locked decision flow -------------------------------------------

    def _register_locked(
        self, batch: SidecarChildRegistrationBatch
    ) -> SidecarChildRegistrationStoreOutcome:
        """Decide replay or the one authorized new batch under the lock."""

        scene = self._durable_scene(batch.occurrence_id)
        self._prove_scene_agreement(batch, scene)
        rows = self._existing_binding_rows(batch.occurrence_id)
        if rows:
            return self._resolve_exact_replay(batch, rows)
        self._enforce_fresh_fence(batch, scene)
        return self._insert_batch(batch)

    def _durable_scene(
        self, occurrence_id: str
    ) -> tuple[DomainJob, str, tuple[SidecarCheckpointRecord, ...]]:
        """Strictly reload the occurrence, parent chain, and checkpoints.

        The same strict reads and predecessor decoders/validators as
        the read-only durable scene seams, inside this transaction's
        write lock: the registration row, the parent ``jobs``
        projection, the complete bounded transition-event ledger with
        its anchored chain proof, the independently recomputed
        immutable parent fingerprint, and the complete bounded
        checkpoint chain with its fixed-order lineage proof.
        """

        conn = self._conn
        registration_row = conn.execute(
            "SELECT * FROM daily_review_sidecar_occurrences WHERE occurrence_id = ?",
            (occurrence_id,),
        ).fetchone()
        if registration_row is None:
            raise SidecarChildRegistrationStoreRejection(
                _ABSENT_OCCURRENCE_TEXT
            ) from None
        decoded = _strictly(lambda: decode_sidecar_occurrence_row(registration_row))
        _, _, parent_job_id, stored_fingerprint, _ = decoded
        job_row = conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (parent_job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarChildRegistrationStoreConflict(_SCENE_CORRUPT_TEXT) from None
        parent_job = _strictly(lambda: decode_job_snapshot(job_row))
        event_rows = conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (parent_job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildRegistrationStoreConflict(_SCENE_CORRUPT_TEXT) from None
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows]
        )
        _strictly(lambda: validate_transition_chain(parent_job_id, records, parent_job))
        if (
            _strictly(lambda: daily_review_sidecar_parent_fingerprint(parent_job))
            != stored_fingerprint
        ):
            raise SidecarChildRegistrationStoreConflict(_SCENE_CORRUPT_TEXT) from None
        checkpoint_rows = conn.execute(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence LIMIT ?",
            (occurrence_id, _CHECKPOINT_READ_LIMIT),
        ).fetchall()
        if len(checkpoint_rows) >= _CHECKPOINT_READ_LIMIT:
            raise SidecarChildRegistrationStoreConflict(_SCENE_CORRUPT_TEXT) from None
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
            raise SidecarChildRegistrationStoreConflict(_PARENT_MISMATCH_TEXT) from None
        if not any(record == batch.source_checkpoint for record in checkpoints):
            raise SidecarChildRegistrationStoreConflict(_SOURCE_MISMATCH_TEXT) from None

    def _existing_binding_rows(self, occurrence_id: str) -> list[dict]:
        """The bounded occurrence-scoped binding rows, decoded as-is."""

        rows = self._conn.execute(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "WHERE occurrence_id = ? ORDER BY unit_ordinal LIMIT ?",
            (occurrence_id, _READ_ROW_LIMIT),
        ).fetchall()
        if len(rows) >= _READ_ROW_LIMIT:
            raise SidecarChildRegistrationStoreConflict(
                _EXISTING_BATCH_CORRUPT_TEXT
            ) from None
        return [{column: row[column] for column in _BINDING_COLUMNS} for row in rows]

    def _resolve_exact_replay(
        self,
        batch: SidecarChildRegistrationBatch,
        rows: list[dict],
    ) -> SidecarChildRegistrationStoreOutcome:
        """Prove the persisted complete batch equals the fresh request."""

        if len(rows) != len(batch.units):
            raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
        registered_at = rows[0]["registered_at"]
        if not _is_bounded_text(registered_at):
            raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
        # The original registration timestamp is decoded as the exact
        # canonical UTC spelling the writer produced; a malformed,
        # naive, non-UTC-offset, or noncanonical stored value is typed
        # corruption — never normalized, refreshed, or replayed.
        _strictly(
            lambda: _canonical_registered_at(registered_at),
            _REPLAY_CONFLICT_TEXT,
        )
        children: list[DomainJob] = []
        for unit, row in zip(batch.units, rows):
            expected = self._expected_row(batch, unit, registered_at)
            if any(row[key] != value for key, value in expected.items()):
                raise SidecarChildRegistrationStoreConflict(
                    _REPLAY_CONFLICT_TEXT
                ) from None
            children.append(self._prove_child_projection(unit, row))
        return SidecarChildRegistrationStoreOutcome(
            disposition=SidecarChildRegistrationDisposition.EXACT_REPLAY,
            occurrence_id=batch.occurrence_id,
            registered_at=registered_at,
            children=tuple(children),
            rows=tuple(MappingProxyType(row) for row in rows),
        )

    def _expected_row(
        self,
        batch: SidecarChildRegistrationBatch,
        unit: SidecarChildRegistrationUnit,
        registered_at: str,
    ) -> dict:
        """The exact expected persisted row of one unit."""

        expected = dict(unit.row)
        expected["binding_id"] = self._binding_id(batch, unit)
        expected["registered_at"] = registered_at
        return expected

    def _binding_id(
        self,
        batch: SidecarChildRegistrationBatch,
        unit: SidecarChildRegistrationUnit,
    ) -> str:
        """The deterministic binding identity of one unit."""

        return _derive_binding_id(
            batch.occurrence_id,
            batch.source_checkpoint.checkpoint_id,
            unit.row["unit_ordinal"],
            unit.row["child_job_id"],
        )

    def _prove_child_projection(
        self, unit: SidecarChildRegistrationUnit, row: dict
    ) -> DomainJob:
        """Prove the current child jobs row and its anchored chain."""

        job_id = unit.child_job.identity.job_id
        job_row = self._conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if job_row is None:
            raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
        child = _strictly(lambda: decode_job_snapshot(job_row), _REPLAY_CONFLICT_TEXT)
        if child != unit.child_job:
            raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
        event_rows = self._conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (job_id, _EVENT_READ_LIMIT),
        ).fetchall()
        if len(event_rows) >= _EVENT_READ_LIMIT:
            raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _REPLAY_CONFLICT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(job_id, records, child),
            _REPLAY_CONFLICT_TEXT,
        )
        return child

    def _enforce_fresh_fence(
        self,
        batch: SidecarChildRegistrationBatch,
        scene: tuple[DomainJob, str, tuple[SidecarCheckpointRecord, ...]],
    ) -> None:
        """Enforce the frozen fresh-registration fence, read-only.

        The same ownership and time checks as
        ``DailyReviewSidecarRepository.append_checkpoint``, proven
        against the current persisted parent head inside this write
        lock: running status, exact current claim token and attempt,
        the command window over ``scheduled_at``/``lease_until``/
        ``deadline_at`` with equality-at-expiry rejected, and the
        exact c4c2 sequence-4 completion as the current checkpoint
        head. No transition, lease, or checkpoint is created, changed,
        or appended here.
        """

        if batch.authorization is None:
            raise SidecarChildRegistrationStoreRejection(
                _MISSING_AUTHORIZATION_TEXT
            ) from None
        claim_token, expected_attempt_count, occurred_at = batch.authorization
        parent_job, _fingerprint, checkpoints = scene
        if parent_job.status is not JobStatus.RUNNING:
            raise SidecarChildRegistrationStoreRejection(
                _PARENT_NOT_RUNNING_TEXT
            ) from None
        if parent_job.attempt_count != expected_attempt_count:
            raise SidecarChildRegistrationStoreRejection(
                _ATTEMPT_MISMATCH_TEXT
            ) from None
        if parent_job.claim_token != claim_token:
            raise SidecarChildRegistrationStoreRejection(_TOKEN_MISMATCH_TEXT) from None
        if occurred_at < parent_job.scheduled_at:
            raise SidecarChildRegistrationStoreRejection(
                _BEFORE_SCHEDULE_TEXT
            ) from None
        if occurred_at >= parent_job.lease_until:
            raise SidecarChildRegistrationStoreRejection(_LEASE_EXPIRED_TEXT) from None
        if occurred_at >= parent_job.deadline_at:
            raise SidecarChildRegistrationStoreRejection(_DEADLINE_TEXT) from None
        if (
            not checkpoints
            or len(checkpoints) != _SPAWN_COMPLETION_SEQUENCE
            or checkpoints[-1].sequence != _SPAWN_COMPLETION_SEQUENCE
            or checkpoints[-1] != batch.source_checkpoint
        ):
            raise SidecarChildRegistrationStoreRejection(
                _HEAD_NOT_SOURCE_TEXT
            ) from None

    def _insert_batch(
        self, batch: SidecarChildRegistrationBatch
    ) -> SidecarChildRegistrationStoreOutcome:
        """Insert and re-prove the complete batch before one commit."""

        self._prove_no_collisions(batch)
        registered_at = format_utc(datetime.now(UTC))
        for unit in batch.units:
            self._insert_job_row(unit.child_job)
        for unit in batch.units:
            self._insert_binding_row(
                batch, unit, self._binding_id(batch, unit), registered_at
            )
        # The in-transaction read-back proof: the persisted rows must
        # equal the expected evidence byte for byte, the derived
        # binding ids, and the one batch timestamp, and every child
        # projection must decode to the exact expected snapshot with
        # its anchored chain — all before the commit.
        rows = self._existing_binding_rows(batch.occurrence_id)
        if len(rows) != len(batch.units):
            raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
        children: list[DomainJob] = []
        for unit, row in zip(batch.units, rows):
            expected = self._expected_row(batch, unit, registered_at)
            if any(row[key] != value for key, value in expected.items()):
                raise SidecarChildRegistrationStoreConflict(
                    _REPLAY_CONFLICT_TEXT
                ) from None
            children.append(self._prove_child_projection(unit, row))
        return SidecarChildRegistrationStoreOutcome(
            disposition=SidecarChildRegistrationDisposition.REGISTERED,
            occurrence_id=batch.occurrence_id,
            registered_at=registered_at,
            children=tuple(children),
            rows=tuple(MappingProxyType(row) for row in rows),
        )

    def _prove_no_collisions(self, batch: SidecarChildRegistrationBatch) -> None:
        """Prove no existing row collides with any batch identity."""

        conn = self._conn
        for unit in batch.units:
            job_id = unit.child_job.identity.job_id
            key = unit.child_job.identity.idempotency_key
            if (
                conn.execute(
                    "SELECT 1 FROM jobs WHERE job_id = ?", (job_id,)
                ).fetchone()
                is not None
                or conn.execute(
                    "SELECT 1 FROM jobs WHERE idempotency_key = ?", (key,)
                ).fetchone()
                is not None
                or conn.execute(
                    "SELECT 1 FROM daily_review_sidecar_child_job_bindings "
                    "WHERE child_job_id = ?",
                    (job_id,),
                ).fetchone()
                is not None
                or conn.execute(
                    "SELECT 1 FROM daily_review_sidecar_child_job_bindings "
                    "WHERE spec_id = ?",
                    (unit.row["spec_id"],),
                ).fetchone()
                is not None
            ):
                raise SidecarChildRegistrationStoreConflict(_COLLISION_TEXT) from None

    def _insert_job_row(self, job: DomainJob) -> None:
        """Insert one initially scheduled child snapshot, verbatim."""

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

    def _insert_binding_row(
        self,
        batch: SidecarChildRegistrationBatch,
        unit: SidecarChildRegistrationUnit,
        binding_id: str,
        registered_at: str,
    ) -> None:
        """Insert one immutable v14 binding row, verbatim."""

        row = unit.row
        self._conn.execute(
            f"""
            INSERT INTO daily_review_sidecar_child_job_bindings (
              {", ".join(_BINDING_COLUMNS)}
            ) VALUES (
              {", ".join("?" for _ in _BINDING_COLUMNS)}
            )
            """,
            tuple(
                (
                    binding_id
                    if column == "binding_id"
                    else registered_at
                    if column == "registered_at"
                    else row[column]
                )
                for column in _BINDING_COLUMNS
            ),
        )

    # -- the transaction boundary helpers -----------------------------------

    def _begin_immediate(self) -> None:
        self._conn.execute("BEGIN IMMEDIATE")

    def _commit(self) -> None:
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


# -- the deterministic binding id --------------------------------------------


def _derive_binding_id(
    occurrence_id: str,
    source_checkpoint_id: str,
    unit_ordinal: int,
    child_job_id: str,
) -> str:
    """The deterministic per-unit binding identity of one registration.

    SHA-256 over the canonical UTF-8 JSON encoding of the frozen
    ordered tuple — the identity domain marker, the occurrence, the
    exact sequence-4 source checkpoint, the one-based unit ordinal,
    and the child job id — under the established strict codec profile,
    prefixed by the one fixed opaque prefix. Deterministic on replay:
    the original binding id is stored and never rewritten.
    """

    identity_tuple = [
        _BINDING_ID_SCHEMA,
        occurrence_id,
        source_checkpoint_id,
        unit_ordinal,
        child_job_id,
    ]
    try:
        text = json.dumps(
            identity_tuple,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except Exception:
        raise SidecarChildRegistrationStoreConflict(_REPLAY_CONFLICT_TEXT) from None
    return _BINDING_ID_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- fixed helpers -----------------------------------------------------------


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
    raise SidecarChildRegistrationStoreConflict(text) from None


def _canonical_registered_at(value: str) -> datetime:
    """Decode one persisted registration timestamp canonically.

    The stored text must decode as exact actual UTC and re-encode
    to the identical canonical spelling the writer produced; any
    drift is raised for the caller's typed corruption fence to
    normalize.
    """

    parsed = parse_exact_utc("registered_at", value)
    if format_utc(parsed) != value:
        raise ValueError("noncanonical registered_at") from None
    return parsed


def _format_optional_utc(moment: datetime | None) -> str | None:
    return None if moment is None else format_utc(moment)


def _is_hex64(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )


def _is_bounded_text(value: object) -> bool:
    return type(value) is str and bool(value.strip()) and len(value) <= 256
