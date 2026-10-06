"""Private daily-review sidecar occurrence/checkpoint repository over
the isolated V3 store.

V3-04V1 owns exactly one authority boundary here: an already persisted,
occurrence-scoped ``daily_review.sidecar`` ``DomainJob`` may be
registered once as a durable sidecar occurrence, and that occurrence
may append the strict, hash-bound checkpoint chain across the four
deterministic phase boundaries. The parent ``DomainJob`` remains the
sole owner of operational scheduling, deadline, attempts, lease,
reclaim, and terminal status; this repository owns only the durable
sidecar phase intent/completion facts and their opaque evidence
bindings. It records facts: it never decides whether to retry,
respawn, recollect, finalize, deliver, fail, requeue, or complete the
parent job, never calls an Agent backend, never reconciles
completeness, never authorizes delivery, and never selects routing.

The public method set is exactly ``register``/``get``/``get_by_job_id``/
``append_checkpoint``/``accept_prepare_manifest``/
``get_prepare_manifest``/``record_spawn_attempt``/
``get_spawn_attempt``:

- ``register(parent_job)`` opens ``BEGIN IMMEDIATE``, reloads and
  strictly proves the exact stored parent job and its complete job
  event chain, and requires the exact sidecar job type/occurrence
  subject contract plus the initially reachable scheduled attempt-zero
  snapshot before inserting one immutable occurrence row. Exact replay
  returns the original registration including ``registered_at``; the
  same occurrence with another job, the same job with another
  occurrence, or changed immutable parent semantics is a typed
  conflict.
- ``get``/``get_by_job_id`` use one read transaction and strictly
  decode the registration, the parent job and complete transition
  chain, all checkpoint rows in sequence order, and every duplicated
  column, canonical evidence payload, fingerprint, derived id,
  predecessor link, phase order, operation-key rule, and parent
  attempt bound. Present-but-invalid data raises typed fixed-text
  corruption; it never becomes absence, a shorter prefix, a normalized
  value, or a repair. Every read recomputes the immutable parent
  fingerprint: a mutated parent projection or event chain is
  corruption, never a new occurrence truth.
- ``append_checkpoint(command)`` opens ``BEGIN IMMEDIATE`` and proves
  the complete occurrence, parent job chain, and checkpoint chain
  before any replay or write decision, resolved strictly inside the
  occurrence the command's ``occurrence_id`` names — corruption in an
  unrelated occurrence can never block a healthy occurrence's append.
  A recorded ``(occurrence, idempotency_key)`` pair is exact replay
  only when every incoming semantic field reconstructs the stored
  fingerprint — it returns the original record even after the parent
  later advanced, with no current lease needed because replay grants no
  new write or side effect; the same key with different semantics is a
  typed conflict. A new key must be the exact next row of the fixed
  chain: a different key colliding with an occupied phase/kind is a
  conflict, and any other non-next boundary is rejected. A new write
  additionally requires the parent job currently ``RUNNING``, the
  command's exact current positive attempt count, the exact current
  claim token, and ``scheduled_at <= occurred_at < lease_until <=
  deadline_at`` (a running final authorized attempt remains valid
  checkpoint authority), so a stale owner after requeue/reclaim can
  never append. The transaction
  appends exactly one row and returns only after commit; lock, decode,
  write, or commit failure returns no record, and best-effort rollback
  never replaces the primary fixed-text failure. The claim token is an
  ownership capability input only: it is never persisted, rendered, or
  exposed by any read value.

- ``accept_prepare_manifest(command)`` opens ``BEGIN IMMEDIATE`` and
  in that same transaction strictly reloads and validates the
  occurrence registration, the complete parent ``DomainJob``
  projection and transition chain, and the complete checkpoint chain
  through the existing V3-04V1 decoders — never a second decoder.
  Replay is decided first: an existing manifest row for the command's
  occurrence is strictly decoded with full lineage revalidation and,
  when the incoming manifest reconstructs the stored fingerprint and
  identity, the original record is returned — including its original
  acceptance metadata, even after reclaim or checkpoint-chain
  advancement — with no current lease, attempt, or prefix required,
  because replay grants no new write or side effect; changed manifest
  semantics under the same occurrence is a typed conflict and nothing
  is adopted. A new acceptance must equal durable truth on every
  parent and intent binding, must find the checkpoint chain exactly
  the one-row sequence-1 prepare intent prefix (no late backfill once
  the chain has advanced), and must prove current ownership of the
  running parent — the exact current positive attempt count and claim
  token, ``scheduled_at <= occurred_at < lease_until`` and
  ``occurred_at < deadline_at``, with equality at lease expiry or the
  deadline rejecting, the acceptance never predating the intent it
  binds, and the acceptance never exceeding the one store clock time
  sampled inside the same locked transaction
  (``occurred_at <= recorded_at``; a future event time is never
  accepted, so no row can commit that its own read contract would
  classify as corrupt); a parent running its final authorized attempt
  remains valid
  acceptance authority exactly as claim/reclaim fence attempt
  consumption. Exactly one immutable row — the canonical payload plus
  the redundant lineage columns computed from it — commits, and the
  record is returned only after commit; lock, decode, write, or
  commit failure returns no record, and best-effort rollback never
  replaces the primary fixed-text failure. The stored manifest is
  effect-output registration only: the repository never decides
  whether prepare work was correct or complete, never appends or
  authorizes any checkpoint through it, and never makes any SPAWN,
  Agent, backend, IO, runtime, scheduler, delivery, or trading
  decision.
- ``get_prepare_manifest(occurrence_id)`` uses one strict read
  transaction and returns the record, or ``None`` only when no row
  exists. A present row fully revalidates the occurrence registration,
  parent job/event chain, immutable parent fingerprint, the exact
  sequence-1 prepare intent and every manifest intent binding against
  it, the canonical payload with duplicate-key and exact-key-set
  rejection plus re-encoding equality, the recomputed fingerprint,
  identity, and derived ids, and every redundant column;
  present-but-invalid data raises typed fixed-text corruption and
  never becomes absence, a partial value, a normalization, or a
  repair.

- ``record_spawn_attempt(command)`` revalidates the exact private
  one-object command capability of the c4b1 persistence contract
  before any SQL, then opens ``BEGIN IMMEDIATE`` and in that same
  transaction strictly reloads and validates the occurrence
  registration, the complete parent ``DomainJob`` projection and
  transition chain, and the complete checkpoint chain through the
  existing V3-04V1 decoders. Replay and collision are decided before
  any current-owner check: the recorded idempotency key with
  identical semantics returns the original row and its original
  ``recorded_at`` — even after claim rotation, parent terminality, or
  later checkpoint advancement, because replay grants no new write or
  side effect — while the same key with different semantics, an
  already-claimed unit id, unit ordinal, or request id, and every
  partially agreeing occupancy is a typed conflict. A new row must
  bind the occurrence whose checkpoint chain ends exactly at the
  sequence-3 SPAWN INTENT, equal durable truth on every occurrence,
  parent, intent, and descriptor-evidence identity, and prove current
  ownership of the running parent — the exact current positive
  attempt count and claim token, ``scheduled_at <= requested_at <
  lease_until`` and ``requested_at < deadline_at``, equality at
  either boundary rejecting, the request never predating the intent
  it binds, and the request never exceeding the one store clock
  sampled inside the same locked transaction. Exactly one immutable
  row — the canonical payload plus the redundant lineage columns
  computed from it — commits, and the record is returned only after
  commit. Every invocation performs zero or one insert attempt; there
  is no update, delete, replacement, retry, sleep, loop, reclaim,
  renewal, or external call. The stored row is the one durable
  ``REQUESTED`` request fact only: it records no provider handle,
  accepted/rejected/provider-unknown outcome, child task, or effect,
  and a future outcome ledger must be append-only and separately
  reviewed.
- ``get_spawn_attempt(occurrence_id, unit_id)`` uses one strict read
  transaction over the exact pair and returns the record, or ``None``
  only when no row exists for that pair. A present row strictly
  reconstructs the occurrence, immutable parent, and complete
  checkpoint chain, finds the referenced sequence-3 SPAWN INTENT
  checkpoint even when later checkpoints exist, decodes the bounded
  canonical payload with duplicate-key and exact-key-set rejection
  plus re-encoding equality, recomputes the request fingerprint,
  idempotency key, and id, compares every redundant row column, and
  re-proves the exact occurrence/parent/intent/descriptor binding;
  present-but-invalid data raises typed fixed-text corruption and
  never becomes absence, normalization, repair, truncation, or a
  shorter prefix.

The repository is constructed only through
:meth:`CandidateStore.sidecar_repository`, which shares the one
already validated isolated V3 connection; an arbitrary connection can
never become a second writer.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from trader.jobs import (
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_CHECKPOINT_SEQUENCE,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    AcceptSidecarPrepareManifestCommand,
    DailyReviewSidecarOccurrence,
    DomainJob,
    JobStatus,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarPhase,
    SidecarPrepareManifestRecord,
    require_sidecar_parent_contract,
    sidecar_boundary_for_sequence,
)
from trader.persistence.errors import (
    PersistenceError,
    SidecarCheckpointConflict,
    SidecarCheckpointRejection,
    SidecarOccurrenceConflict,
    SidecarOccurrenceCorruption,
    SidecarPrepareManifestConflict,
    SidecarPrepareManifestCorruption,
    SidecarPrepareManifestRejection,
    SidecarRegistrationRejection,
    SidecarSpawnAttemptConflict,
    SidecarSpawnAttemptCorruption,
    SidecarSpawnAttemptRejection,
    SidecarStoreError,
    V3StoreIdentityError,
)
from trader.persistence.job_events import (
    decode_job_transition_event,
    is_initially_reachable_snapshot,
    validate_transition_chain,
)
from trader.persistence.job_repository import decode_job_snapshot
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import format_utc
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    decode_sidecar_checkpoint_row,
    decode_sidecar_occurrence_row,
    derive_sidecar_checkpoint_id,
    encode_sidecar_evidence,
    sidecar_command_semantic_fingerprint,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_prepare_manifest import (
    decode_sidecar_prepare_manifest_row,
    sidecar_prepare_manifest_row,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_REQUEST_COLUMNS,
    SidecarSpawnAttemptRequestRecord,
    _validate_spawn_attempt_command,
    decode_sidecar_spawn_attempt_request_row,
    derive_sidecar_spawn_attempt_scene_unit_id,
    sidecar_spawn_attempt_request_row,
)


class _SidecarRepositoryCapability:
    """Private construction token held only by the store factory."""

    __slots__ = ()


_SIDECAR_REPOSITORY_CAPABILITY = _SidecarRepositoryCapability()

_READ_ERROR_TEXT = (
    "the daily-review sidecar occurrence could not be read; no row was "
    "created or changed"
)

_PREPARE_READ_ERROR_TEXT = (
    "the daily-review sidecar prepare manifest could not be read; no "
    "row was created or changed"
)

_PREPARE_ACCEPT_ERROR_TEXT = (
    "the daily-review sidecar prepare-manifest outcome is unknown; no "
    "record is returned; durable state must be resolved by exact replay "
    "or read"
)

_SPAWN_ATTEMPT_RECORD_ERROR_TEXT = (
    "the daily-review sidecar spawn-attempt request outcome is unknown; "
    "no record is returned; durable state must be resolved by exact "
    "replay or read"
)

_SPAWN_ATTEMPT_READ_ERROR_TEXT = (
    "the daily-review sidecar spawn-attempt request could not be read; "
    "no row was created or changed"
)

#: The INSERT column order of one request row: every redundant column
#: the codec owns, plus the store-observed time and the payload text.
_SPAWN_ATTEMPT_INSERT_COLUMNS = (
    *SIDECAR_SPAWN_ATTEMPT_REQUEST_COLUMNS,
    "recorded_at",
    "payload_json",
)

#: The fixed checkpoint sequence of the one SPAWN INTENT boundary a
#: request row binds.
_SPAWN_INTENT_SEQUENCE = 3


class DailyReviewSidecarRepository:
    """Append-only sidecar occurrence/checkpoint persistence for V3-04V1.

    Constructed only by :meth:`CandidateStore.sidecar_repository`,
    which shares the connection ``CandidateStore.open`` already
    validated, migrated, and foreign-key-enabled. The private
    capability token is a naming convention that can be imported, so
    construction itself fails closed as well, exactly like the sibling
    repositories. The repository is not exported from the package
    public API, updates nothing, and exposes no delete or repair edge.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _SidecarRepositoryCapability | None = None,
    ) -> None:
        if capability is not _SIDECAR_REPOSITORY_CAPABILITY:
            raise TypeError(
                "DailyReviewSidecarRepository is constructed only "
                "through CandidateStore.sidecar_repository, which "
                "validates store identity and schema before any "
                "repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "DailyReviewSidecarRepository requires PRAGMA foreign_keys "
                "to already be enabled on the connection; construct it "
                "through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- registration -------------------------------------------------------

    def register(self, parent_job: DomainJob) -> DailyReviewSidecarOccurrence:
        """Register the persisted parent job once as a sidecar occurrence.

        The stored parent job — never the caller's snapshot — is the
        authority: it is reloaded and strictly proven together with its
        complete transition chain inside ``BEGIN IMMEDIATE`` before any
        decision. A new registration requires the exact sidecar job
        type/occurrence subject contract and the initially reachable
        scheduled attempt-zero snapshot, and inserts exactly one
        immutable occurrence row. Exact replay returns the original
        registration, its original ``registered_at`` included; the same
        occurrence bound to another job, the same job bound to another
        occurrence, or changed immutable parent semantics is a typed
        conflict. A failed call never returns an occurrence; only a
        committed registration does.
        """
        if type(parent_job) is not DomainJob:
            raise TypeError("register requires a DomainJob snapshot")
        try:
            require_sidecar_parent_contract(parent_job)
        except ValueError:
            raise SidecarRegistrationRejection(
                "register accepts only a daily_review.sidecar parent job "
                "scoped to the occurrence subject"
            ) from None
        occurrence_id = parent_job.identity.subject_id
        job_id = parent_job.identity.job_id
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            job_row = self._conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if job_row is None:
                raise SidecarRegistrationRejection(
                    "register requires a parent job already persisted in this "
                    "store; an unpersisted job carries no sidecar authority"
                )
            current = self._prove_job_row(job_row, job_id)
            try:
                require_sidecar_parent_contract(current)
            except ValueError:
                raise SidecarRegistrationRejection(
                    "the persisted parent job does not carry the exact "
                    "daily_review.sidecar occurrence subject contract"
                ) from None
            row_job = self._occurrence_row("parent_job_id", job_id)
            row_occurrence = self._occurrence_row("occurrence_id", occurrence_id)
            if row_job is None and row_occurrence is None:
                self._register_new(parent_job, current)
            elif (
                row_job is not None
                and row_occurrence is not None
                and row_job["occurrence_id"] == row_occurrence["occurrence_id"]
            ):
                self._replay_registration(parent_job, current, row_job)
            elif row_occurrence is not None:
                raise SidecarOccurrenceConflict(
                    "the sidecar occurrence id is already registered for "
                    "another parent job; one occurrence binds exactly one "
                    "parent"
                )
            else:
                raise SidecarOccurrenceConflict(
                    "the parent job is already registered for another "
                    "sidecar occurrence; one parent job carries exactly "
                    "one occurrence"
                )
            occurrence = self._load_occurrence_row(
                self._occurrence_row("occurrence_id", occurrence_id)
            )
            conn.execute("COMMIT")
            return occurrence
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                "the daily-review sidecar registration outcome is unknown; "
                "no occurrence is returned; durable state must be resolved "
                "by exact replay or read"
            ) from None
        except BaseException:
            self._rollback()
            raise

    # -- reads ----------------------------------------------------------------

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly decoded occurrence, or ``None`` if absent.

        One read transaction over the registration, the parent job and
        its complete transition chain, and every checkpoint row in
        sequence order. Present-but-invalid data is typed corruption,
        never absence or a shorter prefix. The lookup never writes.
        """
        _require_text("occurrence_id", occurrence_id)
        return self._read_occurrence("occurrence_id", occurrence_id)

    def get_by_job_id(self, job_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the occurrence registered for ``job_id``, if any.

        The unique parent-job binding read as a pure lookup with the
        same strict one-transaction decode as ``get``; it never writes.
        """
        _require_text("job_id", job_id)
        return self._read_occurrence("parent_job_id", job_id)

    # -- checkpoint append ------------------------------------------------------

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ) -> SidecarCheckpointRecord:
        """Append the exact next checkpoint row, with exact replay.

        One ``BEGIN IMMEDIATE`` transaction proves the complete
        occurrence, parent job chain, and checkpoint chain before any
        replay or write decision, resolved strictly inside the
        occurrence the command's ``occurrence_id`` binds. A recorded
        ``(occurrence, idempotency_key)`` pair replays only with
        identical semantics; a new key must be the exact next boundary
        of the fixed chain and must prove current ownership of the
        running parent job — a running final authorized attempt
        (``attempt_count == max_attempts``) remains valid checkpoint
        authority, because claim/reclaim fencing already guards attempt
        consumption. Exactly one row commits, and the record is
        returned only after commit; every failure returns no record.
        """
        if type(command) is not SidecarCheckpointCommand:
            raise TypeError("append_checkpoint requires a checkpoint command")
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = self._append_locked(command)
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                "the daily-review sidecar checkpoint outcome is unknown; no "
                "record is returned; durable state must be resolved by "
                "exact replay or read"
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _append_locked(
        self, command: SidecarCheckpointCommand
    ) -> SidecarCheckpointRecord:
        """Decide replay or the one authorized new row under the lock.

        Every decision is scoped to the occurrence the command's
        ``occurrence_id`` names: an unregistered occurrence is a typed
        rejection, the replay edge is the exact
        ``(occurrence_id, idempotency_key)`` pair, and a new write
        strictly reconstructs that occurrence's registration (including
        the stored immutable parent fingerprint), parent projection and
        event chain, and complete checkpoint chain before any insert.
        Corruption in an unrelated occurrence can never block this
        occurrence's append.
        """

        occurrence_id = command.occurrence_id
        registration_row = self._occurrence_row("occurrence_id", occurrence_id)
        if registration_row is None:
            raise SidecarCheckpointRejection(
                "the checkpoint command references a sidecar occurrence "
                "that is not registered in this store"
            )
        key_row = self._conn.execute(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? AND idempotency_key = ?",
            (occurrence_id, command.idempotency_key),
        ).fetchone()
        if key_row is not None:
            return self._replay_checkpoint(command)

        occurrence = self._load_occurrence_row(registration_row)
        parent_job = occurrence.parent_job
        job_id = parent_job.identity.job_id
        records = occurrence.checkpoints

        if any(
            record.phase is command.phase and record.kind is command.kind
            for record in records
        ):
            raise SidecarCheckpointConflict(
                "the requested phase/kind boundary is already occupied on "
                "this sidecar occurrence; a different key cannot alias it"
            )
        sequence = len(records) + 1
        if sequence > len(SIDECAR_CHECKPOINT_SEQUENCE):
            raise SidecarCheckpointRejection(
                "the sidecar checkpoint chain is already complete; no "
                "further boundary exists"
            )
        if (
            sidecar_boundary_for_sequence(sequence)
            != (command.phase, command.kind)
        ):
            raise SidecarCheckpointRejection(
                "a new checkpoint must be the exact next boundary of the "
                "fixed prepare/spawn/collect/finalize chain"
            )
        # The write path enforces the operation-key chain rules the
        # read path proves, so no append can commit a row the strict
        # chain validator would reject: a completion carries its phase
        # intent's operation key, and a later phase never reuses an
        # earlier phase's operation key.
        if command.kind is SidecarCheckpointKind.COMPLETED:
            head = records[-1]
            if command.operation_key != head.operation_key:
                raise SidecarCheckpointRejection(
                    "a completed checkpoint must carry its phase intent's "
                    "operation key"
                )
        else:
            for record in records:
                if (
                    record.kind is SidecarCheckpointKind.INTENT
                    and record.operation_key == command.operation_key
                ):
                    raise SidecarCheckpointRejection(
                        "a later phase must use an operation key distinct "
                        "from every earlier phase's operation key"
                    )
        if records:
            head = records[-1]
            if command.predecessor_checkpoint_id != head.checkpoint_id:
                raise SidecarCheckpointRejection(
                    "the command's predecessor does not bind the current "
                    "checkpoint chain head of this occurrence"
                )
            predecessor_checkpoint_id = head.checkpoint_id
            predecessor_fingerprint = head.semantic_fingerprint
        else:
            predecessor_checkpoint_id = None
            predecessor_fingerprint = None

        # Ownership and window proofs against the current parent head.
        # A running final authorized attempt is legitimate work: only
        # claim/reclaim consume the attempt budget, so no append-time
        # exhaustion fence exists here.
        if command.expected_attempt_count < 1:
            raise SidecarCheckpointRejection(
                "a checkpoint append requires a positive attempt count"
            )
        if parent_job.status is not JobStatus.RUNNING:
            raise SidecarCheckpointRejection(
                "a checkpoint append requires the parent job to be "
                "currently running"
            )
        if parent_job.attempt_count != command.expected_attempt_count:
            raise SidecarCheckpointRejection(
                "the command's expected attempt count is not the parent "
                "job's current attempt count"
            )
        if parent_job.claim_token != command.claim_token:
            raise SidecarCheckpointRejection(
                "the command's claim token does not match the parent job's "
                "current lease"
            )
        if command.occurred_at < parent_job.scheduled_at:
            raise SidecarCheckpointRejection(
                "the checkpoint occurred_at cannot precede the parent "
                "job's scheduled_at"
            )
        if command.occurred_at >= parent_job.lease_until:
            raise SidecarCheckpointRejection(
                "the checkpoint occurred_at must precede the parent job's "
                "lease_until; equality at lease expiry cannot append"
            )
        if command.occurred_at >= parent_job.deadline_at:
            raise SidecarCheckpointRejection(
                "the checkpoint occurred_at must precede the parent job's "
                "deadline"
            )
        if records and command.expected_attempt_count < (
            records[-1].authorized_attempt_count
        ):
            raise SidecarCheckpointRejection(
                "the authorized attempt count cannot decrease across the "
                "checkpoint chain"
            )

        fingerprint = sidecar_command_semantic_fingerprint(
            command,
            parent_job_id=job_id,
            sequence=sequence,
            predecessor_fingerprint=predecessor_fingerprint,
        )
        checkpoint_id = derive_sidecar_checkpoint_id(
            occurrence_id, command.idempotency_key, fingerprint
        )
        record = SidecarCheckpointRecord(
            checkpoint_id=checkpoint_id,
            schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
            occurrence_id=occurrence_id,
            parent_job_id=job_id,
            sequence=sequence,
            phase=command.phase,
            kind=command.kind,
            idempotency_key=command.idempotency_key,
            operation_key=command.operation_key,
            semantic_fingerprint=fingerprint,
            authorized_attempt_count=command.expected_attempt_count,
            occurred_at=command.occurred_at,
            recorded_at=datetime.now(UTC),
            predecessor_checkpoint_id=predecessor_checkpoint_id,
            predecessor_fingerprint=predecessor_fingerprint,
            evidence=command.evidence,
        )
        self._insert_checkpoint(record)
        return record

    def _replay_checkpoint(
        self, command: SidecarCheckpointCommand
    ) -> SidecarCheckpointRecord:
        """Prove the recorded key's chain and return the original record.

        The complete occurrence the command's ``occurrence_id`` binds,
        its parent job chain, and its checkpoint chain are strictly
        decoded and validated first; a mutated chain fails closed on
        replay too and never returns a stale recorded result. The
        incoming semantics must reconstruct the stored fingerprint
        exactly — the command's attempt count is the authorized attempt
        the original append recorded — and no current lease is needed
        because replay grants no new write or side effect.
        """
        occurrence = self._load_occurrence_row(
            self._occurrence_row("occurrence_id", command.occurrence_id)
        )
        record = next(
            record
            for record in occurrence.checkpoints
            if record.idempotency_key == command.idempotency_key
        )
        fingerprint = sidecar_command_semantic_fingerprint(
            command,
            parent_job_id=occurrence.parent_job.identity.job_id,
            sequence=record.sequence,
            predecessor_fingerprint=record.predecessor_fingerprint,
        )
        if fingerprint != record.semantic_fingerprint:
            raise SidecarCheckpointConflict(
                "the checkpoint idempotency key is already recorded for "
                "this occurrence with different semantic content"
            )
        return record

    # -- prepare-manifest acceptance and read ---------------------------------

    def accept_prepare_manifest(
        self, command: AcceptSidecarPrepareManifestCommand
    ) -> SidecarPrepareManifestRecord:
        """Accept exactly one immutable, content-addressed manifest fact.

        One ``BEGIN IMMEDIATE`` transaction strictly reloads and
        validates the occurrence registration, the complete parent job
        projection and transition chain, and the complete checkpoint
        chain through the existing V3-04V1 decoders before any replay
        or write decision. Replay is decided first and returns the
        original record with no current lease, attempt, or prefix
        required; a new acceptance must equal durable truth on every
        parent and intent binding, must find the exact one-row
        sequence-1 prepare intent prefix, and must prove current
        ownership of the running parent. Exactly one row commits, and
        the record is returned only after commit; every failure
        returns no record. The stored fact is effect-output
        registration only — it appends and authorizes no checkpoint
        and decides nothing downstream.
        """
        if type(command) is not AcceptSidecarPrepareManifestCommand:
            raise TypeError(
                "accept_prepare_manifest requires a prepare-manifest command"
            )
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = self._accept_prepare_locked(command)
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(_PREPARE_ACCEPT_ERROR_TEXT) from None
        except BaseException:
            self._rollback()
            raise

    def _accept_prepare_locked(
        self, command: AcceptSidecarPrepareManifestCommand
    ) -> SidecarPrepareManifestRecord:
        """Decide replay or the one authorized new row under the lock.

        Every decision is scoped to the occurrence the command's
        ``occurrence_id`` names: an unregistered occurrence is a typed
        rejection, the full lineage is strictly revalidated in this
        transaction before any replay or ownership decision, the
        replay edge is the occurrence's one recorded manifest row, and
        a new write additionally requires the exact intent binding,
        the exact one-row prepare intent prefix, and current
        ownership. Corruption in an unrelated occurrence can never
        block this occurrence's acceptance.
        """

        occurrence_id = command.occurrence_id
        registration_row = self._occurrence_row("occurrence_id", occurrence_id)
        if registration_row is None:
            raise SidecarPrepareManifestRejection(
                "the prepare-manifest command references a sidecar "
                "occurrence that is not registered in this store"
            )
        occurrence = self._load_occurrence_row(registration_row)
        records = occurrence.checkpoints

        # Replay first: an existing row decides before any ownership
        # or prefix requirement, so an exact re-issue succeeds even
        # after reclaim or checkpoint-chain advancement.
        existing = self._manifest_row("occurrence_id", occurrence_id)
        if existing is not None:
            return self._replay_prepare_manifest(command, occurrence, existing)

        if not records:
            raise SidecarPrepareManifestRejection(
                "a prepare-manifest acceptance requires the occurrence's "
                "sequence-1 prepare intent checkpoint to exist first"
            )
        if not _prepare_manifest_binding_matches(command.manifest, occurrence):
            raise SidecarPrepareManifestRejection(
                "the manifest's occurrence, parent, or intent binding does "
                "not equal the durable sidecar truth; drift is never "
                "adopted"
            )
        if len(records) >= 2:
            raise SidecarPrepareManifestRejection(
                "the sidecar checkpoint chain has advanced beyond the "
                "sequence-1 prepare intent; no late manifest registration "
                "or backfill exists"
            )

        # Ownership and window proofs against the current parent head.
        # A running final authorized attempt is legitimate work: only
        # claim/reclaim consume the attempt budget, so no
        # acceptance-time exhaustion fence exists here.
        parent_job = occurrence.parent_job
        if parent_job.status is not JobStatus.RUNNING:
            raise SidecarPrepareManifestRejection(
                "a prepare-manifest acceptance requires the parent job to "
                "be currently running"
            )
        if parent_job.attempt_count != command.expected_attempt_count:
            raise SidecarPrepareManifestRejection(
                "the command's expected attempt count is not the parent "
                "job's current attempt count"
            )
        if parent_job.claim_token != command.claim_token:
            raise SidecarPrepareManifestRejection(
                "the command's claim token does not match the parent job's "
                "current lease"
            )
        if command.occurred_at < parent_job.scheduled_at:
            raise SidecarPrepareManifestRejection(
                "the acceptance occurred_at cannot precede the parent "
                "job's scheduled_at"
            )
        if command.occurred_at >= parent_job.lease_until:
            raise SidecarPrepareManifestRejection(
                "the acceptance occurred_at must precede the parent job's "
                "lease_until; equality at lease expiry cannot accept"
            )
        if command.occurred_at >= parent_job.deadline_at:
            raise SidecarPrepareManifestRejection(
                "the acceptance occurred_at must precede the parent job's "
                "deadline"
            )
        if command.occurred_at < records[0].occurred_at:
            raise SidecarPrepareManifestRejection(
                "the acceptance cannot predate the prepare intent it binds"
            )

        # The one store clock sample of this acceptance: taken inside
        # the locked path before the insert, fenced against a future
        # command event time, and used verbatim as the stored
        # recorded_at, so no accepted row can ever violate the stable
        # recorded_at >= accepted_at read invariant against itself.
        recorded_at = datetime.now(UTC)
        if command.occurred_at > recorded_at:
            raise SidecarPrepareManifestRejection(
                "the acceptance occurred_at must not be later than the "
                "store's own clock sampled for this commit; a future "
                "event time is never accepted"
            )
        values = sidecar_prepare_manifest_row(
            command.manifest,
            authorized_attempt_count=command.expected_attempt_count,
            accepted_at=command.occurred_at,
            recorded_at=recorded_at,
        )
        self._conn.execute(
            """
            INSERT INTO daily_review_sidecar_prepare_manifests (
              manifest_id, occurrence_id, manifest_schema_version,
              producer_contract, producer_contract_version, parent_job_id,
              parent_job_fingerprint, intent_checkpoint_id,
              intent_fingerprint, intent_operation_key,
              intent_idempotency_key, manifest_fingerprint, work_plan_id,
              work_plan_sha256, input_count, work_item_count, task_count,
              output_expectation_count, authorized_attempt_count,
              accepted_at, recorded_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?)
            """,
            (
                values["manifest_id"],
                values["occurrence_id"],
                values["manifest_schema_version"],
                values["producer_contract"],
                values["producer_contract_version"],
                values["parent_job_id"],
                values["parent_job_fingerprint"],
                values["intent_checkpoint_id"],
                values["intent_fingerprint"],
                values["intent_operation_key"],
                values["intent_idempotency_key"],
                values["manifest_fingerprint"],
                values["work_plan_id"],
                values["work_plan_sha256"],
                values["input_count"],
                values["work_item_count"],
                values["task_count"],
                values["output_expectation_count"],
                values["authorized_attempt_count"],
                values["accepted_at"],
                values["recorded_at"],
                values["payload_json"],
            ),
        )
        return decode_sidecar_prepare_manifest_row(
            self._manifest_row("manifest_id", values["manifest_id"])
        )

    def _replay_prepare_manifest(
        self,
        command: AcceptSidecarPrepareManifestCommand,
        occurrence: DailyReviewSidecarOccurrence,
        row: sqlite3.Row,
    ) -> SidecarPrepareManifestRecord:
        """Prove the recorded row's full lineage and return the original.

        The stored row is strictly decoded with every redundant column
        and payload cross-validation, and its occurrence, parent, and
        intent binding must still equal the strictly revalidated
        durable truth; a mutated lineage fails closed on replay too
        and never returns a stale recorded result. The incoming
        manifest must reconstruct the stored fingerprint and identity
        exactly; changed semantics under the same occurrence is a
        typed conflict, and no current lease, attempt, or prefix is
        required because replay grants no new write or side effect.
        """

        record = decode_sidecar_prepare_manifest_row(row)
        self._revalidate_prepare_manifest_record(record, occurrence)
        if (
            command.manifest.manifest_fingerprint
            != record.manifest.manifest_fingerprint
            or command.manifest.manifest_id != record.manifest.manifest_id
        ):
            raise SidecarPrepareManifestConflict(
                "the sidecar occurrence already carries a recorded prepare "
                "manifest with different semantics; nothing is adopted, "
                "overwritten, or repaired"
            )
        return record

    def get_prepare_manifest(
        self, occurrence_id: str
    ) -> SidecarPrepareManifestRecord | None:
        """Return the strictly decoded manifest record, or ``None`` if
        absent.

        One read transaction over the registration, the parent job and
        its complete transition chain, the checkpoint chain, the
        canonical payload, and every redundant column. Present-but-
        invalid data is typed corruption, never absence or a partial
        value. The lookup never writes.
        """
        _require_text("occurrence_id", occurrence_id)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            row = self._manifest_row("occurrence_id", occurrence_id)
            record = None if row is None else self._read_manifest_row(row)
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(_PREPARE_READ_ERROR_TEXT) from None
        except BaseException:
            self._rollback()
            raise

    def _read_manifest_row(self, row: sqlite3.Row) -> SidecarPrepareManifestRecord:
        """Strictly decode one persisted manifest row with proven context.

        The referenced occurrence registration is proven with its
        parent job chain and immutable fingerprint, the exact
        sequence-1 prepare intent is revalidated against every
        manifest intent binding, and the row itself is decoded with
        full payload and redundant-column cross-validation before the
        read value is assembled.
        """

        occurrence_row = self._occurrence_row(
            "occurrence_id", row["occurrence_id"]
        )
        if occurrence_row is None:
            raise SidecarPrepareManifestCorruption(
                "the persisted prepare-manifest row references a sidecar "
                "occurrence registration that does not exist in this store"
            )
        occurrence = self._load_occurrence_row(occurrence_row)
        record = decode_sidecar_prepare_manifest_row(row)
        self._revalidate_prepare_manifest_record(record, occurrence)
        return record

    def _revalidate_prepare_manifest_record(
        self,
        record: SidecarPrepareManifestRecord,
        occurrence: DailyReviewSidecarOccurrence,
    ) -> None:
        """Revalidate one decoded manifest record against durable truth.

        The record's occurrence, parent, and intent binding must equal
        the strictly revalidated registration, parent projection, and
        sequence-1 prepare intent, and the acceptance metadata must
        stay inside the stable bounds the acceptance contract froze:
        the authorized attempt count between the bound intent's and
        the parent's current attempt count (attempts never decrease),
        the acceptance time at or after the intent's own occurrence
        time, and the store-observed commit time at or after the
        acceptance time. Every rejection is typed fixed-text
        corruption; nothing is repaired.
        """

        if not _prepare_manifest_binding_matches(record.manifest, occurrence):
            raise SidecarPrepareManifestCorruption(
                "the persisted prepare-manifest row does not bind the "
                "exact registration, parent job, or sequence-1 prepare "
                "intent of its occurrence; corrupt rows are never "
                "normalized or repaired"
            )
        intent = occurrence.checkpoints[0]
        if record.authorized_attempt_count < intent.authorized_attempt_count:
            raise SidecarPrepareManifestCorruption(
                "the persisted prepare-manifest row authorizes an attempt "
                "below its bound intent's authorized attempt count"
            )
        if record.authorized_attempt_count > occurrence.parent_job.attempt_count:
            raise SidecarPrepareManifestCorruption(
                "the persisted prepare-manifest row authorizes an attempt "
                "beyond the parent job's current attempt count"
            )
        if record.accepted_at < intent.occurred_at:
            raise SidecarPrepareManifestCorruption(
                "the persisted prepare-manifest row records an acceptance "
                "time that predates the prepare intent it binds"
            )
        if record.recorded_at < record.accepted_at:
            raise SidecarPrepareManifestCorruption(
                "the persisted prepare-manifest row records a store commit "
                "time that predates its acceptance time"
            )

    def _manifest_row(self, column: str, value: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_prepare_manifests "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    # -- spawn-attempt request record and read -------------------------------

    def record_spawn_attempt(
        self, command: object
    ) -> SidecarSpawnAttemptRequestRecord:
        """Record exactly one immutable one-unit request row.

        The exact private command capability is revalidated before any
        SQL. One ``BEGIN IMMEDIATE`` transaction then strictly reloads
        and validates the occurrence registration, the complete parent
        ``DomainJob`` projection and transition chain, and the complete
        checkpoint chain through the existing V3-04V1 decoders, decides
        exact replay or collision before any current-owner check, and —
        for a new row — requires the chain to end exactly at the
        sequence-3 SPAWN INTENT whose every stored field equals the
        request, proves the occurrence/parent/intent/descriptor binding
        and the current ownership/time fences, and commits exactly one
        canonical row before returning the strictly decoded record.
        Every invocation performs zero or one insert attempt; there is
        no ``UPDATE``, ``DELETE``, ``INSERT OR REPLACE``, ``ON CONFLICT
        DO UPDATE``, retry, sleep, loop, reclaim, renewal, or external
        call. The stored row is the one durable ``REQUESTED`` request
        fact only: it records no provider handle, accepted/rejected/
        provider-unknown outcome, child task, or effect, and authorizes
        no execution.
        """
        _validate_spawn_attempt_command(command)
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = self._record_spawn_attempt_locked(command)
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_ATTEMPT_RECORD_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _record_spawn_attempt_locked(
        self, command: object
    ) -> SidecarSpawnAttemptRequestRecord:
        """Decide replay or the one authorized new row under the lock.

        Every decision is scoped to the occurrence the command's
        request names: an unregistered occurrence is a typed rejection,
        the full lineage is strictly revalidated in this transaction
        before any replay or ownership decision, the replay edge is
        the globally unique request idempotency key, every other
        partially agreeing occupancy (unit id, unit ordinal, or request
        id under another row) is a typed conflict, and a new write
        additionally requires the exact chain-ending sequence-3 SPAWN
        INTENT binding, the exact occurrence/parent/descriptor
        identity, and current ownership of the running parent inside
        the lease, deadline, intent-time, and store-clock fences.
        """

        request = command.request
        occurrence_id = request.occurrence_id
        registration_row = self._occurrence_row("occurrence_id", occurrence_id)
        if registration_row is None:
            raise SidecarSpawnAttemptRejection(
                "the spawn-attempt command references a sidecar "
                "occurrence that is not registered in this store"
            )
        occurrence = self._load_occurrence_row(registration_row)
        records = occurrence.checkpoints

        # Replay and collision are decided before any current-owner
        # check: an exact replay returns the original row and its
        # original recorded_at even after claim rotation, parent
        # terminality, or later checkpoint advancement, because it
        # creates no new external effect.
        key_row = self._spawn_attempt_row("idempotency_key", request.idempotency_key)
        if key_row is not None:
            return self._replay_spawn_attempt(request, occurrence, key_row)
        for column, value in (
            ("attempt_id", request.attempt_id),
            ("unit_id", request.unit_id),
        ):
            row = self._conn.execute(
                "SELECT * FROM daily_review_sidecar_spawn_attempt_requests "
                f"WHERE {column} = ?",
                (value,),
            ).fetchone()
            if row is not None:
                raise SidecarSpawnAttemptConflict(
                    "the spawn-attempt request collides with an already "
                    "recorded request fact; nothing is adopted, "
                    "overwritten, or repaired"
                )
        ordinal_row = self._conn.execute(
            "SELECT * FROM daily_review_sidecar_spawn_attempt_requests "
            "WHERE intent_checkpoint_id = ? AND unit_ordinal = ?",
            (request.spawn_intent_checkpoint_id, request.unit_ordinal),
        ).fetchone()
        if ordinal_row is not None:
            raise SidecarSpawnAttemptConflict(
                "the spawn-attempt unit ordinal is already claimed under "
                "this intent by another request; nothing is adopted, "
                "overwritten, or repaired"
            )

        # A new row must bind the exact chain-ending sequence-3 SPAWN
        # INTENT and equal durable truth on every identity field.
        if (
            len(records) != _SPAWN_INTENT_SEQUENCE
            or records[_SPAWN_INTENT_SEQUENCE - 1].phase
            is not SidecarPhase.SPAWN
            or records[_SPAWN_INTENT_SEQUENCE - 1].kind
            is not SidecarCheckpointKind.INTENT
        ):
            raise SidecarSpawnAttemptRejection(
                "a spawn-attempt request requires the occurrence's "
                "checkpoint chain to end exactly at the sequence-3 SPAWN "
                "INTENT boundary"
            )
        intent = records[_SPAWN_INTENT_SEQUENCE - 1]
        if (
            occurrence.occurrence_id != request.occurrence_id
            or occurrence.parent_job.identity != request.parent_job_identity
            or occurrence.parent_job_fingerprint
            != request.parent_job_fingerprint
        ):
            raise SidecarSpawnAttemptRejection(
                "the request's occurrence or parent binding does not equal "
                "the durable sidecar truth; drift is never adopted"
            )
        if (
            intent.checkpoint_id != request.spawn_intent_checkpoint_id
            or intent.semantic_fingerprint != request.spawn_intent_fingerprint
            or intent.operation_key != request.spawn_intent_operation_key
            or intent.idempotency_key != request.spawn_intent_idempotency_key
        ):
            raise SidecarSpawnAttemptRejection(
                "the request's sequence-3 intent binding does not equal the "
                "durable sidecar truth; drift is never adopted"
            )
        if not _spawn_attempt_descriptor_bound(request, intent):
            raise SidecarSpawnAttemptRejection(
                "the request's spawn descriptor identity is not the one "
                "the durable sequence-3 intent evidence binds; drift is "
                "never adopted"
            )
        # The claimed unit id must be the exact scene-bound c4a unit
        # identity of its claimed fingerprint under the durable scene:
        # the occurrence, the immutable parent fingerprint, and the
        # sequence-2 completion checkpoint the bound intent names as
        # its non-null predecessor.
        if request.unit_id != derive_sidecar_spawn_attempt_scene_unit_id(
            occurrence_id=request.occurrence_id,
            parent_job_fingerprint=request.parent_job_fingerprint,
            prepare_completion_checkpoint_id=(
                intent.predecessor_checkpoint_id
            ),
            unit_fingerprint=request.unit_fingerprint,
        ):
            raise SidecarSpawnAttemptRejection(
                "the request's unit id is not the exact scene-bound c4a "
                "spawn-unit identity of its claimed fingerprint under the "
                "durable scene; drift is never adopted"
            )

        # Ownership and window proofs against the current parent head.
        # A running final authorized attempt is legitimate work: only
        # claim/reclaim consume the attempt budget, so no
        # record-time exhaustion fence exists here.
        parent_job = occurrence.parent_job
        if parent_job.status is not JobStatus.RUNNING:
            raise SidecarSpawnAttemptRejection(
                "a spawn-attempt request requires the parent job to be "
                "currently running"
            )
        if parent_job.attempt_count != request.authorized_attempt_count:
            raise SidecarSpawnAttemptRejection(
                "the request's authorized attempt count is not the parent "
                "job's current attempt count"
            )
        if parent_job.claim_token != command.claim_token:
            raise SidecarSpawnAttemptRejection(
                "the command's claim token does not match the parent job's "
                "current lease"
            )
        if request.requested_at < parent_job.scheduled_at:
            raise SidecarSpawnAttemptRejection(
                "the request requested_at cannot precede the parent job's "
                "scheduled_at"
            )
        if request.requested_at >= parent_job.lease_until:
            raise SidecarSpawnAttemptRejection(
                "the request requested_at must precede the parent job's "
                "lease_until; equality at lease expiry cannot record"
            )
        if request.requested_at >= parent_job.deadline_at:
            raise SidecarSpawnAttemptRejection(
                "the request requested_at must precede the parent job's "
                "deadline"
            )
        if request.requested_at < intent.occurred_at:
            raise SidecarSpawnAttemptRejection(
                "the request cannot predate the sequence-3 intent it binds"
            )
        # The one store clock sample of this record: taken inside the
        # locked path before the insert, fenced against a future
        # request event time, and used verbatim as the stored
        # recorded_at, so no committed row can violate the stable
        # recorded_at >= requested_at read invariant against itself.
        recorded_at = datetime.now(UTC)
        if request.requested_at > recorded_at:
            raise SidecarSpawnAttemptRejection(
                "the request requested_at must not be later than the "
                "store's own clock sampled for this commit; a future "
                "event time is never recorded"
            )
        values = sidecar_spawn_attempt_request_row(
            request, recorded_at=recorded_at
        )
        self._conn.execute(
            """
            INSERT INTO daily_review_sidecar_spawn_attempt_requests (
              attempt_id, idempotency_key, receipt_schema_version, state,
              occurrence_id, intent_checkpoint_id, parent_job_id,
              parent_job_fingerprint, intent_fingerprint,
              intent_operation_key, intent_idempotency_key,
              descriptor_contract_version, descriptor_id,
              descriptor_fingerprint, descriptor_unit_count, unit_ordinal,
              work_item_ordinal, task_ordinal, unit_id, unit_fingerprint,
              work_item_id, work_item_semantic_sha256, task_id,
              task_spec_sha256, route_id, route_fingerprint, blind_packet_id,
              blind_packet_sha256, output_count, authorized_attempt_count,
              attempt_ordinal, requested_at, recorded_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tuple(values[column] for column in _SPAWN_ATTEMPT_INSERT_COLUMNS),
        )
        return decode_sidecar_spawn_attempt_request_row(
            self._spawn_attempt_row("attempt_id", values["attempt_id"])
        )

    def _replay_spawn_attempt(
        self,
        request,
        occurrence: DailyReviewSidecarOccurrence,
        row: sqlite3.Row,
    ) -> SidecarSpawnAttemptRequestRecord:
        """Prove the recorded row's full lineage and return the original.

        The stored row is strictly decoded with every redundant column
        and payload cross-validation, and its occurrence, parent, and
        sequence-3 intent binding must still equal the strictly
        revalidated durable truth; a mutated lineage fails closed on
        replay too and never returns a stale recorded result. The
        incoming request must reconstruct the stored semantics
        exactly; changed semantics under the same idempotency key is a
        typed conflict, and no current lease, attempt, status, or
        prefix is required because replay grants no new write or side
        effect.
        """

        record = decode_sidecar_spawn_attempt_request_row(row)
        self._revalidate_spawn_attempt_record(record, occurrence)
        if record.request != request:
            raise SidecarSpawnAttemptConflict(
                "the spawn-attempt request idempotency key is already "
                "recorded with different semantic content; nothing is "
                "adopted, overwritten, or repaired"
            )
        return record

    def get_spawn_attempt(
        self, occurrence_id: str, unit_id: str
    ) -> SidecarSpawnAttemptRequestRecord | None:
        """Return the strictly decoded request record, or ``None`` if
        absent.

        One read transaction over the exact ``(occurrence_id, unit_id)``
        pair. A present row fully revalidates the occurrence
        registration, parent job/event chain, the referenced
        sequence-3 SPAWN INTENT checkpoint — found even when later
        checkpoints exist — the canonical bounded payload with
        duplicate-key and exact-key-set rejection plus re-encoding
        equality, the recomputed fingerprint, identity, and
        idempotency key, every redundant column, and the exact
        occurrence/parent/intent/descriptor binding;
        present-but-invalid data is typed corruption and never becomes
        absence, a partial value, a normalization, or a repair. A
        returned ``REQUESTED`` record is restart truth that the unit
        crossed the durable request boundary; it does not answer
        whether an external call occurred. The lookup never writes.
        """
        _require_text("occurrence_id", occurrence_id)
        _require_text("unit_id", unit_id)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            rows = self._conn.execute(
                "SELECT * FROM daily_review_sidecar_spawn_attempt_requests "
                "WHERE occurrence_id = ? AND unit_id = ?",
                (occurrence_id, unit_id),
            ).fetchall()
            if len(rows) > 1:
                raise SidecarSpawnAttemptCorruption(
                    "more than one persisted spawn-attempt request row "
                    "claims one occurrence and unit; corrupt rows are "
                    "never normalized or repaired"
                )
            record = (
                None if not rows else self._read_spawn_attempt_row(rows[0])
            )
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(_SPAWN_ATTEMPT_READ_ERROR_TEXT) from None
        except BaseException:
            self._rollback()
            raise

    def _read_spawn_attempt_row(
        self, row: sqlite3.Row
    ) -> SidecarSpawnAttemptRequestRecord:
        """Strictly decode one persisted request row with proven context.

        The referenced occurrence registration is proven with its
        parent job chain and immutable fingerprint, the referenced
        sequence-3 SPAWN INTENT is revalidated against every request
        binding, and the row itself is decoded with full payload and
        redundant-column cross-validation before the read value is
        assembled.
        """

        occurrence_row = self._occurrence_row(
            "occurrence_id", row["occurrence_id"]
        )
        if occurrence_row is None:
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row references a "
                "sidecar occurrence registration that does not exist in "
                "this store"
            )
        occurrence = self._load_occurrence_row(occurrence_row)
        record = decode_sidecar_spawn_attempt_request_row(row)
        self._revalidate_spawn_attempt_record(record, occurrence)
        return record

    def _revalidate_spawn_attempt_record(
        self,
        record: SidecarSpawnAttemptRequestRecord,
        occurrence: DailyReviewSidecarOccurrence,
    ) -> None:
        """Revalidate one decoded request record against durable truth.

        The record's occurrence, parent, and sequence-3 intent binding
        must equal the strictly revalidated registration, parent
        projection, and the chain's sequence-3 SPAWN INTENT row —
        located by its fixed position even when later checkpoints
        exist — the descriptor identity must be the one that intent's
        evidence binds, and the authorization metadata must stay
        inside the stable bounds the record contract froze: the
        authorized attempt count between the bound intent's and the
        parent's current attempt count (attempts never decrease), the
        request time at or after the intent's own occurrence time, and
        the store-observed commit time at or after the request time.
        Every rejection is typed fixed-text corruption; nothing is
        repaired.
        """

        request = record.request
        records = occurrence.checkpoints
        if len(records) < _SPAWN_INTENT_SEQUENCE:
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row binds an "
                "occurrence whose checkpoint chain never reached the "
                "sequence-3 SPAWN INTENT; corrupt rows are never "
                "normalized or repaired"
            )
        intent = records[_SPAWN_INTENT_SEQUENCE - 1]
        if (
            intent.phase is not SidecarPhase.SPAWN
            or intent.kind is not SidecarCheckpointKind.INTENT
            or intent.predecessor_checkpoint_id is None
            or request.occurrence_id != occurrence.occurrence_id
            or request.parent_job_identity != occurrence.parent_job.identity
            or request.parent_job_fingerprint
            != occurrence.parent_job_fingerprint
            or request.spawn_intent_checkpoint_id != intent.checkpoint_id
            or request.spawn_intent_fingerprint != intent.semantic_fingerprint
            or request.spawn_intent_operation_key != intent.operation_key
            or request.spawn_intent_idempotency_key != intent.idempotency_key
            or not _spawn_attempt_descriptor_bound(request, intent)
            or request.unit_id
            != derive_sidecar_spawn_attempt_scene_unit_id(
                occurrence_id=request.occurrence_id,
                parent_job_fingerprint=request.parent_job_fingerprint,
                prepare_completion_checkpoint_id=(
                    intent.predecessor_checkpoint_id
                ),
                unit_fingerprint=request.unit_fingerprint,
            )
        ):
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row does not bind the "
                "exact registration, parent job, sequence-3 SPAWN INTENT, "
                "descriptor, or scene-bound c4a unit identity of its "
                "occurrence; corrupt rows are never normalized or repaired"
            )
        if request.authorized_attempt_count < intent.authorized_attempt_count:
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row authorizes an "
                "attempt below its bound intent's authorized attempt count"
            )
        if request.authorized_attempt_count > occurrence.parent_job.attempt_count:
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row authorizes an "
                "attempt beyond the parent job's current attempt count"
            )
        if request.requested_at < intent.occurred_at:
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row records a request "
                "time that predates the sequence-3 intent it binds"
            )
        if record.recorded_at < request.requested_at:
            raise SidecarSpawnAttemptCorruption(
                "the persisted spawn-attempt request row records a store "
                "commit time that predates its request time"
            )

    def _spawn_attempt_row(self, column: str, value: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_spawn_attempt_requests "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    # -- internals ----------------------------------------------------------

    def _register_new(self, parent_job: DomainJob, current: DomainJob) -> None:
        if not is_initially_reachable_snapshot(current):
            raise SidecarRegistrationRejection(
                "register accepts only an initially reachable scheduled "
                "parent job: actual scheduled status, attempt_count zero, "
                "and no lease, start, completion, output, error, or "
                "runtime evidence"
            )
        if current != parent_job:
            raise SidecarOccurrenceConflict(
                "the supplied parent job snapshot does not equal the "
                "stored parent job projection; the stored job is the "
                "registration authority"
            )
        self._conn.execute(
            """
            INSERT INTO daily_review_sidecar_occurrences (
              occurrence_id, occurrence_schema_version, parent_job_id,
              parent_job_fingerprint, registered_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                current.identity.subject_id,
                SIDECAR_OCCURRENCE_SCHEMA_VERSION,
                current.identity.job_id,
                daily_review_sidecar_parent_fingerprint(current),
                format_utc(datetime.now(UTC)),
            ),
        )

    def _replay_registration(
        self, parent_job: DomainJob, current: DomainJob, row: sqlite3.Row
    ) -> None:
        """Prove the stored registration against the current parent head.

        The stored registration's immutable parent fingerprint must
        equal both the current stored job's recomputed fingerprint and
        the supplied snapshot's: the first mismatch is changed durable
        semantics (a typed conflict), the second is changed semantics
        under the caller's request (the same typed conflict).
        """
        stored = decode_sidecar_occurrence_row(row)
        stored_fingerprint = stored[3]
        if daily_review_sidecar_parent_fingerprint(current) != stored_fingerprint:
            raise SidecarOccurrenceConflict(
                "the persisted parent job no longer carries the immutable "
                "semantics of the stored occurrence registration"
            )
        if (
            daily_review_sidecar_parent_fingerprint(parent_job)
            != stored_fingerprint
        ):
            raise SidecarOccurrenceConflict(
                "the registration request carries different immutable "
                "parent semantics than the stored occurrence registration"
            )

    def _load_proven_job(self, job_id: str) -> DomainJob:
        """Strictly decode one parent job and prove its event chain.

        Read-path form: a missing projection under an existing
        registration is typed corruption, never absence.
        """

        row = self._conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise SidecarOccurrenceCorruption(
                "the sidecar occurrence registration references a parent "
                "job projection that does not exist in this store"
            )
        return self._prove_job_row(row, job_id)

    def _prove_job_row(self, row: sqlite3.Row, job_id: str) -> DomainJob:
        job = decode_job_snapshot(row)
        records = self._job_event_records(job_id)
        validate_transition_chain(job_id, records, job)
        return job

    def _load_occurrence_row(
        self, row: sqlite3.Row | None
    ) -> DailyReviewSidecarOccurrence:
        """Strictly decode one registration row with proven context.

        The row must exist (callers decide absence separately), the
        parent job and its complete transition chain are proven, the
        immutable parent fingerprint is recomputed and must match the
        stored registration, and the full checkpoint chain is decoded
        and validated before the read value is assembled.
        """
        if row is None:
            raise SidecarOccurrenceCorruption(
                "the sidecar occurrence registration does not exist in "
                "this store"
            )
        (
            occurrence_id,
            schema_version,
            parent_job_id,
            stored_fingerprint,
            registered_at,
        ) = decode_sidecar_occurrence_row(row)
        parent_job = self._load_proven_job(parent_job_id)
        if daily_review_sidecar_parent_fingerprint(parent_job) != (
            stored_fingerprint
        ):
            raise SidecarOccurrenceCorruption(
                "the parent job projection no longer carries the immutable "
                "semantics of the stored occurrence registration; a "
                "mutated projection is never a new occurrence truth"
            )
        records = self._checkpoint_records(occurrence_id, parent_job_id)
        validate_sidecar_checkpoint_chain(
            records,
            occurrence_id=occurrence_id,
            parent_job_id=parent_job_id,
            parent_job=parent_job,
        )
        return DailyReviewSidecarOccurrence(
            occurrence_id=occurrence_id,
            occurrence_schema_version=schema_version,
            parent_job=parent_job,
            parent_job_fingerprint=stored_fingerprint,
            registered_at=registered_at,
            checkpoints=records,
        )

    def _read_occurrence(
        self, column: str, value: str
    ) -> DailyReviewSidecarOccurrence | None:
        """One exact non-mutating lookup; strict decode or ``None``."""

        conn = self._conn
        try:
            conn.execute("BEGIN")
            row = self._occurrence_row(column, value)
            occurrence = (
                None if row is None else self._load_occurrence_row(row)
            )
            conn.execute("COMMIT")
            return occurrence
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(_READ_ERROR_TEXT) from None
        except BaseException:
            self._rollback()
            raise

    def _checkpoint_records(
        self, occurrence_id: str, parent_job_id: str
    ) -> tuple[SidecarCheckpointRecord, ...]:
        rows = self._conn.execute(
            "SELECT * FROM daily_review_sidecar_checkpoints "
            "WHERE occurrence_id = ? ORDER BY sequence",
            (occurrence_id,),
        ).fetchall()
        return tuple(
            decode_sidecar_checkpoint_row(
                row, occurrence_id=occurrence_id, parent_job_id=parent_job_id
            )
            for row in rows
        )

    def _occurrence_row(self, column: str, value: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_occurrences "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    def _job_event_records(self, job_id: str) -> list:
        rows = self._conn.execute(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence",
            (job_id,),
        ).fetchall()
        return [decode_job_transition_event(row) for row in rows]

    def _insert_checkpoint(self, record: SidecarCheckpointRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO daily_review_sidecar_checkpoints (
              checkpoint_id, occurrence_id, checkpoint_schema_version,
              sequence, phase, kind, idempotency_key, operation_key,
              semantic_fingerprint, authorized_attempt_count, occurred_at,
              recorded_at, predecessor_checkpoint_id,
              predecessor_fingerprint, evidence_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.checkpoint_id,
                record.occurrence_id,
                record.schema_version,
                record.sequence,
                record.phase.value,
                record.kind.value,
                record.idempotency_key,
                record.operation_key,
                record.semantic_fingerprint,
                record.authorized_attempt_count,
                format_utc(record.occurred_at),
                format_utc(record.recorded_at),
                record.predecessor_checkpoint_id,
                record.predecessor_fingerprint,
                encode_sidecar_evidence(record.evidence),
            ),
        )

    def _rollback(self) -> None:
        """Best-effort rollback; never replaces the primary failure."""

        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass


def _require_text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def _spawn_attempt_descriptor_bound(request, intent) -> bool:
    """Whether the intent's evidence binds exactly this descriptor.

    The durable sequence-3 SPAWN INTENT row's evidence carries the c4a
    descriptor id/fingerprint pair; a request binds that occurrence's
    genuine descriptor exactly when one evidence ref resolves to the
    request's descriptor id with the identical fingerprint. Evidence
    refs never repeat (the checkpoint decoder rejects duplicates), so
    exactly one ref may resolve. Pure comparison only.
    """

    matches = [
        ref for ref in intent.evidence if ref.ref == request.descriptor_id
    ]
    return len(matches) == 1 and (
        matches[0].sha256 == request.descriptor_fingerprint
    )


def _prepare_manifest_binding_matches(
    manifest, occurrence: DailyReviewSidecarOccurrence
) -> bool:
    """Whether the manifest binds the occurrence's exact durable truth.

    The complete parent ``JobIdentity``, the stored immutable parent
    fingerprint, and every intent field — checkpoint id, fingerprint,
    operation key, idempotency key, and the ordered evidence — must
    equal the strictly revalidated sequence-1 prepare intent record.
    An occurrence whose chain carries no checkpoints has no intent to
    bind. Pure comparison only; it constructs and mutates nothing.
    """

    records = occurrence.checkpoints
    if not records:
        return False
    intent = records[0]
    return (
        manifest.parent_job_identity == occurrence.parent_job.identity
        and manifest.parent_job_fingerprint == occurrence.parent_job_fingerprint
        and manifest.intent_checkpoint_id == intent.checkpoint_id
        and manifest.intent_fingerprint == intent.semantic_fingerprint
        and manifest.intent_operation_key == intent.operation_key
        and manifest.intent_idempotency_key == intent.idempotency_key
        and manifest.intent_evidence == intent.evidence
    )
