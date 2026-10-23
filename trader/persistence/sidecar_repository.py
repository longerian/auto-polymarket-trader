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
``get_spawn_attempt``/``begin_spawn_provider_attempt``/
``get_spawn_provider_attempt``/``append_spawn_provider_outcome``/
``get_spawn_provider_outcome``/``list_spawn_provider_reconciliations``/
``append_spawn_provider_reconciliation``/
``get_spawn_provider_reconciliation``:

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

- ``begin_spawn_provider_attempt(command)`` revalidates the exact
  private one-object command capability of the c4b2 persistence
  contract before any SQL, then opens ``BEGIN IMMEDIATE`` and in that
  same transaction strictly reloads and validates the occurrence
  registration, the complete parent ``DomainJob`` projection and
  transition chain, the complete checkpoint chain, and the consumed
  c4b1 request row through the existing decoders. Replay and collision
  are decided before any current-owner check: the globally unique
  provider idempotency key with identical semantics returns the
  original authorization record — with no dispatch capability, because
  replay grants no new provider call — while the same key with
  different semantics and every partially agreeing occupancy is a
  typed conflict. A new row must embed exactly the durable c4b1
  record's every field and prove current ownership of the running
  parent — the exact current positive attempt count and claim token,
  ``scheduled_at <= dispatch_at < lease_until``, ``dispatch_at <
  deadline_at``, ``dispatch_at >= requested_at``, and ``dispatch_at``
  not exceeding the one store clock sampled inside the same locked
  transaction. Exactly one immutable row commits, and only after the
  commit does the fresh path mint the module-private one-object
  dispatch capability over the strictly decoded record; there is no
  update, delete, replacement, retry, sleep, loop, reclaim, renewal,
  provider call, or reconciliation edge. This repository never calls a
  provider: only the application executor, holding the freshly minted
  capability, may.
- ``get_spawn_provider_attempt(provider_idempotency_key)`` uses one
  strict read transaction over the exact globally unique key and
  returns the record, or ``None`` only when no row exists. A present
  row fully revalidates its occurrence lineage and the consumed c4b1
  request row; present-but-invalid data raises typed fixed-text
  corruption and never becomes absence, normalization, or repair. A
  returned authorization grants no dispatch capability.
- ``append_spawn_provider_outcome(command)`` opens ``BEGIN IMMEDIATE``
  and decides replay first: an existing outcome row for the same
  authorization replays only with identical semantics and returns the
  original record, while different evidence for an occupied provider
  authorization is a typed conflict — never an update or winner
  selection. A new row must strictly re-prove its authorization row,
  equal it on every copied binding, prove a non-empty external handle
  globally unclaimed by any other outcome row, and observe a time at
  or after the authorized dispatch time and at or before the one store
  clock sampled in the transaction. Exactly
  one immutable row commits; an immutable ``UNKNOWN`` fact is never
  rewritten and no reconciliation edge exists.
- ``get_spawn_provider_outcome(authorization_id)`` uses one strict
  read transaction over the exact authorization binding and returns
  the record, or ``None`` only when no row exists, with the same
  present-but-invalid-is-corruption discipline.

- ``list_spawn_provider_reconciliations(authorization_id)`` uses one
  strict read transaction returning the complete append-only
  reconciliation observation history of one c4b2 provider
  authorization in canonical ``(provider_observed_at, observation_id)``
  order, subject to the frozen maximum history-row bound: exceeding
  the bound is typed corruption that fails closed, never a truncated
  prefix. Every row is fully decoded and rebound to the exact durable
  c4b2 authorization/outcome pair through the existing c4b2 decoders;
  present-but-invalid data raises typed fixed-text corruption and
  never becomes absence, normalization, or repair. The lookup never
  writes.
- ``append_spawn_provider_reconciliation(command)`` revalidates the
  exact private one-object command capability of the c4b3a persistence
  contract before any SQL, then opens ``BEGIN IMMEDIATE`` and in that
  same transaction strictly reloads and re-proves the exact durable
  c4b2 authorization/outcome pair the observation's canonical request
  names. Replay and conflict are decided under the lock: an existing
  observation row with identical complete semantics returns the
  original record with its original ``recorded_at`` — exact replay,
  because replay grants no new provider query — while any different
  observation after an already-terminal observation, any terminal
  contradiction of an earlier terminal decision, terminal handle
  drift, and every post-terminal unknown is a typed conflict that
  never weakens terminal truth. Multiple nonterminal ``unknown`` rows
  are legitimate append-only history and are never rewritten, hidden,
  or reordered. A non-empty external handle must be globally unclaimed
  by every other observation row and by every c4b2 outcome row — the
  cross-table rule one immediate transaction enforces — and the
  provider observation time must fall between the authorized dispatch
  time and the one store clock sampled inside the locked transaction.
  Exactly one immutable row commits and only the strictly decoded
  record is returned; there is no update, delete, replacement, retry,
  sleep, loop, provider call, or query edge, and the history-row bound
  fails closed. The stored row is reconciliation truth only: it mints
  no spawn-effect proof, validates no AgentResult, appends no
  sequence-4 row, and authorizes no later phase transition.
- ``get_spawn_provider_reconciliation(observation_id)`` uses one
  strict read transaction over the exact observation identity and
  returns the record, or ``None`` only when no row exists, with the
  same present-but-invalid-is-corruption discipline and the same
  complete rebind to the exact durable c4b2 pair.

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
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskBindingEvidenceRecord,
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
    SidecarPrepareTaskBindingEvidenceConflict,
    SidecarPrepareTaskBindingEvidenceCorruption,
    SidecarPrepareTaskBindingEvidenceRejection,
    SidecarRegistrationRejection,
    SidecarSpawnAttemptConflict,
    SidecarSpawnAttemptCorruption,
    SidecarSpawnAttemptRejection,
    SidecarSpawnProviderAttemptConflict,
    SidecarSpawnProviderAttemptCorruption,
    SidecarSpawnProviderAttemptRejection,
    SidecarSpawnProviderOutcomeConflict,
    SidecarSpawnProviderOutcomeCorruption,
    SidecarSpawnProviderOutcomeRejection,
    SidecarSpawnProviderReconciliationConflict,
    SidecarSpawnProviderReconciliationCorruption,
    SidecarSpawnProviderReconciliationRejection,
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
from trader.persistence.serialization import format_utc, parse_exact_utc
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
from trader.persistence.sidecar_prepare_task_binding_evidence import (
    decode_sidecar_prepare_task_binding_evidence_row,
    sidecar_prepare_task_binding_evidence_row,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_REQUEST_COLUMNS,
    SidecarSpawnAttemptRequestRecord,
    _validate_spawn_attempt_command,
    decode_sidecar_spawn_attempt_request_row,
    derive_sidecar_spawn_attempt_scene_unit_id,
    sidecar_spawn_attempt_request_row,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ATTEMPT_COLUMNS,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_COLUMNS,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnProviderAttemptGrant,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderOutcomeRecord,
    _mint_spawn_provider_attempt_grant,
    _validate_spawn_provider_attempt_command,
    _validate_spawn_provider_outcome_command,
    build_sidecar_spawn_provider_attempt,
    decode_sidecar_spawn_provider_attempt_row,
    decode_sidecar_spawn_provider_outcome_row,
    sidecar_spawn_provider_attempt_row,
    sidecar_spawn_provider_outcome_row,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_COLUMNS,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    SidecarSpawnProviderReconciliationObservationRecord,
    _validate_spawn_provider_reconciliation_command,
    decode_sidecar_spawn_provider_reconciliation_row,
    sidecar_spawn_provider_reconciliation_request_binds_pair,
    sidecar_spawn_provider_reconciliation_row,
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

_SPAWN_PROVIDER_BEGIN_ERROR_TEXT = (
    "the daily-review sidecar spawn-provider authorization outcome is "
    "unknown; no authorization or dispatch capability is returned; "
    "durable state must be resolved by exact replay or read"
)

_SPAWN_PROVIDER_ATTEMPT_READ_ERROR_TEXT = (
    "the daily-review sidecar spawn-provider authorization could not be "
    "read; no row was created or changed"
)

_SPAWN_PROVIDER_OUTCOME_APPEND_ERROR_TEXT = (
    "the daily-review sidecar spawn-provider outcome commit is unknown; "
    "no record is returned; durable state must be resolved by exact "
    "replay or read"
)

_SPAWN_PROVIDER_OUTCOME_READ_ERROR_TEXT = (
    "the daily-review sidecar spawn-provider outcome could not be read; "
    "no row was created or changed"
)

_SPAWN_PROVIDER_RECONCILIATION_APPEND_ERROR_TEXT = (
    "the daily-review sidecar spawn-provider reconciliation commit is "
    "unknown; no record is returned; durable state must be resolved by "
    "exact replay or read"
)

_SPAWN_PROVIDER_RECONCILIATION_READ_ERROR_TEXT = (
    "the daily-review sidecar spawn-provider reconciliation observation "
    "could not be read; no row was created or changed"
)

#: The INSERT column order of one reconciliation observation row.
_SPAWN_PROVIDER_RECONCILIATION_INSERT_COLUMNS = (
    *SIDECAR_SPAWN_PROVIDER_RECONCILIATION_COLUMNS,
    "recorded_at",
    "payload_json",
)

#: The INSERT column order of one request row: every redundant column
#: the codec owns, plus the store-observed time and the payload text.
_SPAWN_ATTEMPT_INSERT_COLUMNS = (
    *SIDECAR_SPAWN_ATTEMPT_REQUEST_COLUMNS,
    "recorded_at",
    "payload_json",
)

#: The INSERT column orders of the c4b2 provider rows.
_SPAWN_PROVIDER_ATTEMPT_INSERT_COLUMNS = (
    *SIDECAR_SPAWN_PROVIDER_ATTEMPT_COLUMNS,
    "recorded_at",
    "payload_json",
)
_SPAWN_PROVIDER_OUTCOME_INSERT_COLUMNS = (
    *SIDECAR_SPAWN_PROVIDER_OUTCOME_COLUMNS,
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

        # Replay first: an existing row decides before any ownership
        # or prefix requirement, so an exact re-issue succeeds even
        # after reclaim or checkpoint-chain advancement.
        existing = self._manifest_row("occurrence_id", occurrence_id)
        if existing is not None:
            return self._replay_prepare_manifest(command, occurrence, existing)

        values = self._authorize_new_prepare_acceptance(command, occurrence)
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

    def _authorize_new_prepare_acceptance(
        self,
        command: AcceptSidecarPrepareManifestCommand,
        occurrence: DailyReviewSidecarOccurrence,
    ) -> dict:
        """The frozen C1 new-acceptance fence set, shared unchanged.

        The exact prefix, binding, ownership, time, and store-clock
        checks of the pre-d4c5b new-acceptance path in their exact
        order, ending with the redundant manifest-row values. The
        manifest-only path and the d4c5b evidence path run this one
        fence set inside their own transactions; neither can accept
        under weaker checks.
        """

        records = occurrence.checkpoints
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
        return sidecar_prepare_manifest_row(
            command.manifest,
            authorized_attempt_count=command.expected_attempt_count,
            accepted_at=command.occurred_at,
            recorded_at=recorded_at,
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

        Delegates to the module-level no-transaction binding validator
        (the V3-04V3e1a extraction) so the read-only prepare/spawn
        audit seam reuses — never duplicates — this exact frozen
        revalidation inside its own single read transaction. Behavior,
        typed categories, and fixed texts are unchanged.
        """

        _revalidate_prepare_manifest_record_binding(record, occurrence)

    def _manifest_row(self, column: str, value: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_prepare_manifests "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    # -- task-binding evidence acceptance and read (V3-04V3d4c5b) ------------

    def accept_prepare_manifest_with_task_binding_evidence(
        self,
        command: AcceptSidecarPrepareManifestCommand,
        evidence: SidecarPrepareTaskBindingEvidenceBatch,
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """Accept one manifest and its complete evidence batch atomically.

        One ``BEGIN IMMEDIATE`` transaction runs the unchanged C1
        fences and commits the first manifest acceptance and the
        complete versioned task-binding evidence batch together: if
        either write fails, neither becomes visible. An exact retry
        after an unknown outcome succeeds only when both the exact
        manifest and the exact complete evidence batch already exist
        and strictly verify; a manifest that already exists without
        this evidence generation is a legacy row that rejects — no
        evidence is ever added later, backfilled, or inferred. The
        existing manifest-only ``accept_prepare_manifest`` semantics
        stay unchanged for existing callers.
        """
        if type(command) is not AcceptSidecarPrepareManifestCommand:
            raise TypeError(
                "accept_prepare_manifest_with_task_binding_evidence "
                "requires a prepare-manifest command"
            )
        if type(evidence) is not SidecarPrepareTaskBindingEvidenceBatch:
            raise TypeError(
                "accept_prepare_manifest_with_task_binding_evidence "
                "requires a task-binding evidence batch"
            )
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = self._accept_with_evidence_locked(command, evidence)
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

    def _accept_with_evidence_locked(
        self,
        command: AcceptSidecarPrepareManifestCommand,
        evidence: SidecarPrepareTaskBindingEvidenceBatch,
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """Decide evidence-aware replay or the one authorized new pair."""

        occurrence_id = command.occurrence_id
        registration_row = self._occurrence_row("occurrence_id", occurrence_id)
        if registration_row is None:
            raise SidecarPrepareTaskBindingEvidenceRejection(
                "the task-binding evidence acceptance references a sidecar "
                "occurrence that is not registered in this store"
            )
        occurrence = self._load_occurrence_row(registration_row)
        manifest = command.manifest
        if (
            evidence.occurrence_id != occurrence_id
            or evidence.manifest_id != manifest.manifest_id
            or evidence.manifest_fingerprint != manifest.manifest_fingerprint
            or evidence.intent_checkpoint_id != manifest.intent_checkpoint_id
            or evidence.intent_fingerprint != manifest.intent_fingerprint
            or evidence.work_plan_id != manifest.work_plan.plan_id
            or evidence.work_plan_sha256 != manifest.work_plan.sha256
        ):
            raise SidecarPrepareTaskBindingEvidenceRejection(
                "the task-binding evidence batch does not bind the exact "
                "manifest of the acceptance command; drift is never "
                "adopted"
            )
        existing = self._manifest_row("occurrence_id", occurrence_id)
        if existing is not None:
            return self._replay_with_evidence_locked(
                command, evidence, occurrence, existing
            )
        if self._evidence_row("occurrence_id", occurrence_id) is not None:
            raise SidecarPrepareTaskBindingEvidenceCorruption(
                "the persisted task-binding evidence row exists without "
                "its manifest; corrupt rows are never normalized or "
                "repaired"
            )
        values = self._authorize_new_prepare_acceptance(command, occurrence)
        evidence_values = sidecar_prepare_task_binding_evidence_row(
            evidence,
            accepted_at=command.occurred_at,
            recorded_at=parse_exact_utc(
                "recorded_at", values["recorded_at"]
            ),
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
        self._conn.execute(
            """
            INSERT INTO daily_review_sidecar_prepare_task_binding_evidence (
              evidence_id, occurrence_id, manifest_id,
              evidence_schema_version, intent_checkpoint_id,
              intent_fingerprint, work_plan_id, work_plan_sha256,
              manifest_fingerprint, task_count, evidence_fingerprint,
              accepted_at, recorded_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evidence_values["evidence_id"],
                evidence_values["occurrence_id"],
                evidence_values["manifest_id"],
                evidence_values["evidence_schema_version"],
                evidence_values["intent_checkpoint_id"],
                evidence_values["intent_fingerprint"],
                evidence_values["work_plan_id"],
                evidence_values["work_plan_sha256"],
                evidence_values["manifest_fingerprint"],
                evidence_values["task_count"],
                evidence_values["evidence_fingerprint"],
                evidence_values["accepted_at"],
                evidence_values["recorded_at"],
                evidence_values["payload_json"],
            ),
        )
        stored_manifest_row = self._manifest_row(
            "manifest_id", values["manifest_id"]
        )
        stored_evidence_row = self._evidence_row(
            "occurrence_id", occurrence_id
        )
        return self._assemble_evidence_record(
            decode_sidecar_prepare_manifest_row(stored_manifest_row),
            stored_evidence_row,
        )

    def _replay_with_evidence_locked(
        self,
        command: AcceptSidecarPrepareManifestCommand,
        evidence: SidecarPrepareTaskBindingEvidenceBatch,
        occurrence: DailyReviewSidecarOccurrence,
        row: sqlite3.Row,
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """Resolve the evidence-aware replay edge of one occurrence.

        The stored manifest row is strictly decoded with full lineage
        revalidation exactly like the manifest-only replay, and the
        stored evidence row must exist and strictly verify: a manifest
        that already exists without this evidence generation is a
        legacy row that rejects — evidence is never added later. With
        both rows present, the incoming command must reconstruct the
        stored manifest semantics and the incoming evidence batch must
        equal the stored batch exactly; anything else is the typed
        conflict with nothing adopted. No current lease, attempt, or
        prefix is required because replay grants no new write.
        """

        record = decode_sidecar_prepare_manifest_row(row)
        self._revalidate_prepare_manifest_record(record, occurrence)
        evidence_row = self._evidence_row(
            "occurrence_id", command.occurrence_id
        )
        if evidence_row is None:
            raise SidecarPrepareTaskBindingEvidenceRejection(
                "the sidecar occurrence already carries a recorded prepare "
                "manifest without this task-binding evidence generation; "
                "legacy rows are never backfilled"
            )
        combined = self._assemble_evidence_record(record, evidence_row)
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
        if evidence != combined.evidence:
            raise SidecarPrepareTaskBindingEvidenceConflict(
                "the sidecar occurrence already carries a recorded "
                "task-binding evidence batch with different semantics; "
                "nothing is adopted, overwritten, or repaired"
            )
        return combined

    def get_prepare_task_binding_evidence(
        self, occurrence_id: str
    ) -> SidecarPrepareTaskBindingEvidenceRecord | None:
        """Return the strictly decoded manifest-plus-evidence record,
        or ``None`` only when no manifest exists.

        One read transaction over the registration, the manifest row
        with its full lineage revalidation, and the evidence row with
        its canonical payload and redundant-column proof. A present
        manifest without an evidence row is a legacy row that fails
        closed as the typed evidence rejection — never absence, a
        partial value, or a repair. The lookup never writes.
        """
        _require_text("occurrence_id", occurrence_id)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            manifest_row = self._manifest_row("occurrence_id", occurrence_id)
            if manifest_row is None:
                record = None
            else:
                evidence_row = self._evidence_row(
                    "occurrence_id", occurrence_id
                )
                if evidence_row is None:
                    raise SidecarPrepareTaskBindingEvidenceRejection(
                        "the sidecar occurrence carries a recorded prepare "
                        "manifest without this task-binding evidence "
                        "generation; legacy rows are never backfilled"
                    )
                record = self._assemble_evidence_record(
                    self._read_manifest_row(manifest_row), evidence_row
                )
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

    def _assemble_evidence_record(
        self,
        record: SidecarPrepareManifestRecord,
        evidence_row: sqlite3.Row,
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """Decode one evidence row and prove it belongs to the manifest.

        The evidence row's payload and redundant columns are strictly
        decoded, and its manifest binding plus acceptance metadata
        must equal the manifest record's own row exactly — the two
        rows committed in one transaction or not at all, so any drift
        between them is typed corruption, never a readable record.
        """

        batch, accepted_at, recorded_at = (
            decode_sidecar_prepare_task_binding_evidence_row(evidence_row)
        )
        if (
            batch.manifest_id != record.manifest.manifest_id
            or batch.manifest_fingerprint != record.manifest.manifest_fingerprint
            or batch.occurrence_id != record.manifest.occurrence_id
            or batch.intent_checkpoint_id != record.manifest.intent_checkpoint_id
            or batch.intent_fingerprint != record.manifest.intent_fingerprint
            or batch.work_plan_id != record.manifest.work_plan.plan_id
            or batch.work_plan_sha256 != record.manifest.work_plan.sha256
            or accepted_at != record.accepted_at
            or recorded_at != record.recorded_at
        ):
            raise SidecarPrepareTaskBindingEvidenceCorruption(
                "the persisted task-binding evidence row does not bind the "
                "exact manifest row of its occurrence; corrupt rows are "
                "never normalized or repaired"
            ) from None
        return SidecarPrepareTaskBindingEvidenceRecord(
            evidence=batch,
            manifest=record.manifest,
            authorized_attempt_count=record.authorized_attempt_count,
            accepted_at=record.accepted_at,
            recorded_at=record.recorded_at,
        )

    def _evidence_row(self, column: str, value: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_prepare_task_binding_evidence "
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

        Delegates to the module-level no-transaction binding validator
        (the V3-04V3e1a extraction) so the read-only prepare/spawn
        audit seam reuses — never duplicates — this exact frozen
        revalidation inside its own single read transaction. Behavior,
        typed categories, and fixed texts are unchanged.
        """

        _revalidate_spawn_attempt_record_binding(record, occurrence)

    def _spawn_attempt_row(self, column: str, value: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_spawn_attempt_requests "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    # -- spawn-provider authorization and outcome (V3-04V3c4b2) -------------

    def begin_spawn_provider_attempt(
        self, command: object
    ) -> SidecarSpawnProviderAttemptGrant | SidecarSpawnProviderAttemptRecord:
        """Durably cross the pre-call authorization boundary at most once.

        The exact private command capability is revalidated before any
        SQL. One ``BEGIN IMMEDIATE`` transaction then strictly reloads
        and validates the occurrence registration, the complete parent
        ``DomainJob`` projection and transition chain, the complete
        checkpoint chain, and the consumed c4b1 request row through the
        existing decoders, decides exact replay or collision before any
        current-owner check, and — for a new row — proves every
        embedded c4b1 field equals the durable request record, proves
        current ownership of the running parent inside the lease,
        deadline, request-time, and store-clock fences, and commits
        exactly one canonical row. Only after the commit does the
        fresh-insert path mint the module-private one-object dispatch
        capability over the strictly decoded record; a replay returns
        the original immutable authorization record with no capability
        and no second-call authority. Every invocation performs zero or
        one insert attempt; there is no ``UPDATE``, ``DELETE``,
        ``INSERT OR REPLACE``, ``ON CONFLICT DO UPDATE``, retry, sleep,
        loop, reclaim, renewal, provider call, or reconciliation edge.
        """
        _validate_spawn_provider_attempt_command(command)
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record, fresh = self._begin_spawn_provider_locked(command)
            conn.execute("COMMIT")
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_BEGIN_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise
        if not fresh:
            return record
        return _mint_spawn_provider_attempt_grant(
            record=record,
            provider_request=command.provider_request,
        )

    def _begin_spawn_provider_locked(
        self, command: object
    ) -> tuple[SidecarSpawnProviderAttemptRecord, bool]:
        """Decide replay or the one authorized new row under the lock.

        Replay and collision are decided before any current-owner
        check: the globally unique provider idempotency key is the
        replay edge, and every other partially agreeing occupancy —
        the content-addressed authorization id or the unique c4b1
        spawn-attempt binding under another row — is a typed conflict.
        A new row strictly re-proves the complete occurrence, parent,
        and checkpoint chain, strictly decodes the consumed c4b1
        request row with its full lineage revalidation, requires every
        embedded c4b1 field of the provider request to equal that
        durable record, and then applies the running-parent ownership
        and time fences.
        """

        request = command.provider_request
        authorization = build_sidecar_spawn_provider_attempt(
            provider_request=request
        )
        key_row = self._spawn_provider_attempt_row(
            "provider_idempotency_key", request.provider_idempotency_key
        )
        if key_row is not None:
            return self._replay_spawn_provider_attempt(authorization, key_row)
        for column, value in (
            ("authorization_id", authorization.authorization_id),
            ("spawn_attempt_id", request.spawn_attempt_id),
        ):
            row = self._spawn_provider_attempt_row(column, value)
            if row is not None:
                raise SidecarSpawnProviderAttemptConflict(
                    "the spawn-provider authorization collides with an "
                    "already recorded authorization fact; nothing is "
                    "adopted, overwritten, or repaired"
                )

        attempt_row = self._spawn_attempt_row(
            "attempt_id", request.spawn_attempt_id
        )
        if attempt_row is None:
            raise SidecarSpawnProviderAttemptRejection(
                "the spawn-provider authorization requires the exact c4b1 "
                "REQUESTED row to be durable in this store; an absent "
                "request authorizes no provider call"
            )
        occurrence_row = self._occurrence_row(
            "occurrence_id", request.occurrence_id
        )
        if occurrence_row is None:
            raise SidecarSpawnProviderAttemptRejection(
                "the spawn-provider authorization references a sidecar "
                "occurrence that is not registered in this store"
            )
        occurrence = self._load_occurrence_row(occurrence_row)
        attempt_record = decode_sidecar_spawn_attempt_request_row(
            attempt_row
        )
        self._revalidate_spawn_attempt_record(attempt_record, occurrence)
        if not _spawn_provider_request_bound(request, attempt_record):
            raise SidecarSpawnProviderAttemptRejection(
                "the provider request's embedded c4b1 fields do not equal "
                "the durable spawn-attempt request record; drift is never "
                "adopted"
            )

        # Ownership and window proofs against the current parent head.
        # A running final authorized attempt is legitimate work: only
        # claim/reclaim consume the attempt budget, so no begin-time
        # exhaustion fence exists here.
        parent_job = occurrence.parent_job
        if parent_job.status is not JobStatus.RUNNING:
            raise SidecarSpawnProviderAttemptRejection(
                "a spawn-provider authorization requires the parent job "
                "to be currently running"
            )
        if parent_job.attempt_count != command.expected_attempt_count:
            raise SidecarSpawnProviderAttemptRejection(
                "the command's expected attempt count is not the parent "
                "job's current attempt count"
            )
        if parent_job.claim_token != command.claim_token:
            raise SidecarSpawnProviderAttemptRejection(
                "the command's claim token does not match the parent "
                "job's current lease"
            )
        if request.dispatch_at < parent_job.scheduled_at:
            raise SidecarSpawnProviderAttemptRejection(
                "the dispatch_at cannot precede the parent job's "
                "scheduled_at"
            )
        if request.dispatch_at >= parent_job.lease_until:
            raise SidecarSpawnProviderAttemptRejection(
                "the dispatch_at must precede the parent job's "
                "lease_until; equality at lease expiry cannot authorize"
            )
        if request.dispatch_at >= parent_job.deadline_at:
            raise SidecarSpawnProviderAttemptRejection(
                "the dispatch_at must precede the parent job's deadline"
            )
        if request.dispatch_at < attempt_record.request.requested_at:
            raise SidecarSpawnProviderAttemptRejection(
                "the dispatch_at cannot precede the c4b1 request time it "
                "consumes"
            )
        # The one store clock sample of this authorization: taken inside
        # the locked path before the insert, fenced against a future
        # dispatch time, and used verbatim as the stored recorded_at, so
        # no committed row can violate the stable recorded_at >=
        # dispatch_at read invariant against itself.
        recorded_at = datetime.now(UTC)
        if request.dispatch_at > recorded_at:
            raise SidecarSpawnProviderAttemptRejection(
                "the dispatch_at must not be later than the store's own "
                "clock sampled for this commit; a future event time is "
                "never authorized"
            )
        values = sidecar_spawn_provider_attempt_row(
            authorization, recorded_at=recorded_at
        )
        self._conn.execute(
            f"""
            INSERT INTO daily_review_sidecar_spawn_provider_attempts (
              {", ".join(_SPAWN_PROVIDER_ATTEMPT_INSERT_COLUMNS)}
            ) VALUES (
              {", ".join("?" for _ in _SPAWN_PROVIDER_ATTEMPT_INSERT_COLUMNS)}
            )
            """,
            tuple(
                values[column]
                for column in _SPAWN_PROVIDER_ATTEMPT_INSERT_COLUMNS
            ),
        )
        record = decode_sidecar_spawn_provider_attempt_row(
            self._spawn_provider_attempt_row(
                "authorization_id", values["authorization_id"]
            )
        )
        self._revalidate_spawn_provider_attempt_record(
            record, attempt_record
        )
        return record, True

    def _replay_spawn_provider_attempt(
        self,
        authorization,
        row: sqlite3.Row,
    ) -> tuple[SidecarSpawnProviderAttemptRecord, bool]:
        """Prove the recorded row's full lineage and return the original.

        The stored row is strictly decoded with every redundant column
        and payload cross-validation, its occurrence and the consumed
        c4b1 request row are re-proven, and the incoming authorization
        must reconstruct the stored semantics exactly. No current lease,
        attempt, status, or time is required because replay grants no
        new write, no dispatch capability, and no provider call;
        changed semantics under the same key is a typed conflict.
        """

        record = self._read_spawn_provider_attempt_row(row)
        if record.authorization != authorization:
            raise SidecarSpawnProviderAttemptConflict(
                "the spawn-provider authorization idempotency key is "
                "already recorded with different semantic content; "
                "nothing is adopted, overwritten, or repaired"
            )
        return record, False

    def get_spawn_provider_attempt(
        self, provider_idempotency_key: str
    ) -> SidecarSpawnProviderAttemptRecord | None:
        """Return the strictly decoded authorization, or ``None`` if absent.

        One read transaction over the exact globally unique provider
        idempotency key. A present row strictly re-proves its occurrence
        registration, parent job/event chain, the consumed c4b1 request
        row, and every embedded binding; present-but-invalid data is
        typed corruption and never becomes absence, normalization, or a
        repair. A returned authorization proves only that the durable
        pre-call boundary was crossed — it grants no dispatch
        capability and answers nothing about a provider call or
        outcome. The lookup never writes.
        """
        _require_text("provider_idempotency_key", provider_idempotency_key)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            row = self._spawn_provider_attempt_row(
                "provider_idempotency_key", provider_idempotency_key
            )
            record = None if row is None else (
                self._read_spawn_provider_attempt_row(row)
            )
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_ATTEMPT_READ_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _read_spawn_provider_attempt_row(
        self, row: sqlite3.Row
    ) -> SidecarSpawnProviderAttemptRecord:
        """Strictly decode one authorization row with proven context."""

        request = decode_sidecar_spawn_provider_attempt_row(
            row
        ).authorization.provider_request
        occurrence_row = self._occurrence_row(
            "occurrence_id", request.occurrence_id
        )
        if occurrence_row is None:
            raise SidecarSpawnProviderAttemptCorruption(
                "the persisted spawn-provider authorization row "
                "references a sidecar occurrence registration that does "
                "not exist in this store"
            )
        occurrence = self._load_occurrence_row(occurrence_row)
        attempt_row = self._spawn_attempt_row(
            "attempt_id", request.spawn_attempt_id
        )
        if attempt_row is None:
            raise SidecarSpawnProviderAttemptCorruption(
                "the persisted spawn-provider authorization row consumes "
                "a c4b1 request row that does not exist in this store"
            )
        attempt_record = decode_sidecar_spawn_attempt_request_row(
            attempt_row
        )
        self._revalidate_spawn_attempt_record(attempt_record, occurrence)
        record = decode_sidecar_spawn_provider_attempt_row(row)
        self._revalidate_spawn_provider_attempt_record(
            record, attempt_record
        )
        return record

    def _revalidate_spawn_provider_attempt_record(
        self,
        record: SidecarSpawnProviderAttemptRecord,
        attempt_record: SidecarSpawnAttemptRequestRecord,
    ) -> None:
        """Revalidate one decoded authorization against durable truth.

        Every embedded c4b1 field of the authorization's provider
        request — the attempt identity, fingerprint, key, state, and
        ordinals, the authorized parent attempt, the request and record
        times, the occurrence and immutable parent binding, and every
        descriptor/unit/work-item/task/route/packet/output semantic —
        must equal the strictly revalidated durable c4b1 record. Every
        rejection is typed fixed-text corruption; nothing is repaired.
        """

        request = record.authorization.provider_request
        attempt = attempt_record.request
        if not _spawn_provider_request_bound(request, attempt_record):
            raise SidecarSpawnProviderAttemptCorruption(
                "the persisted spawn-provider authorization row does not "
                "bind the exact c4b1 request record of its occurrence; "
                "corrupt rows are never normalized or repaired"
            )
        if record.recorded_at < attempt.requested_at:
            raise SidecarSpawnProviderAttemptCorruption(
                "the persisted spawn-provider authorization row records a "
                "store commit time that predates the c4b1 request it "
                "consumes"
            )

    def append_spawn_provider_outcome(
        self, command: object
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Append exactly one immutable provider outcome evidence fact.

        The exact private command capability is revalidated before any
        SQL. One ``BEGIN IMMEDIATE`` transaction decides replay first:
        an existing outcome row for the same authorization replays only
        with identical semantics and returns the original record even
        after any later durable change, while different evidence for an
        occupied provider authorization is a typed conflict — never an
        update or a winner selection. A new row must strictly re-prove
        its authorization row, equal it on every copied binding, prove
        its non-empty external handle globally unclaimed by any other
        outcome row, and observe a time at or before the one store
        clock sampled in the transaction. Exactly one row commits;
        there is no update, delete, rewrite, reconciliation, or retry
        edge, and an immutable ``UNKNOWN`` fact is never rewritten.
        """
        _validate_spawn_provider_outcome_command(command)
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = self._append_spawn_provider_outcome_locked(command)
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_OUTCOME_APPEND_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _append_spawn_provider_outcome_locked(
        self, command: object
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Decide replay or the one new outcome row under the lock."""

        outcome = command.outcome
        existing = self._spawn_provider_outcome_row(
            "authorization_id", outcome.authorization_id
        )
        if existing is not None:
            record = self._read_spawn_provider_outcome_row(existing)
            if record.outcome != outcome:
                raise SidecarSpawnProviderOutcomeConflict(
                    "the provider authorization already carries a "
                    "different outcome; an immutable outcome fact is "
                    "never rewritten, repaired, or re-decided"
                )
            return record
        if outcome.external_handle is not None:
            alias_row = self._spawn_provider_outcome_row(
                "external_handle", outcome.external_handle
            )
            if alias_row is not None:
                raise SidecarSpawnProviderOutcomeConflict(
                    "the external handle is already claimed by another "
                    "provider outcome; global handle uniqueness is never "
                    "relaxed, adopted, or repaired"
                )
        authorization_row = self._spawn_provider_attempt_row(
            "authorization_id", outcome.authorization_id
        )
        if authorization_row is None:
            raise SidecarSpawnProviderOutcomeRejection(
                "the provider outcome references an authorization row "
                "that is not durable in this store; no authorization "
                "means no outcome fact"
            )
        authorization_record = self._read_spawn_provider_attempt_row(
            authorization_row
        )
        if not _spawn_provider_outcome_bound(
            outcome, authorization_record
        ):
            raise SidecarSpawnProviderOutcomeRejection(
                "the provider outcome does not bind the exact durable "
                "authorization semantics; drift is never adopted"
            )
        # The observation never precedes the dispatch it observes: the
        # durable authorization's dispatch time is the lower bound of
        # every outcome time this boundary can record.
        if outcome.observed_at < (
            authorization_record.authorization.provider_request.dispatch_at
        ):
            raise SidecarSpawnProviderOutcomeRejection(
                "the outcome observed_at cannot precede the authorized "
                "dispatch time; an observation before dispatch is never "
                "recorded"
            )
        # The one store clock sample of this outcome: the stored
        # recorded_at never predates the observed time, so no committed
        # row can violate its own read invariant.
        recorded_at = datetime.now(UTC)
        if outcome.observed_at > recorded_at:
            raise SidecarSpawnProviderOutcomeRejection(
                "the outcome observed_at must not be later than the "
                "store's own clock sampled for this commit; a future "
                "event time is never recorded"
            )
        values = sidecar_spawn_provider_outcome_row(
            outcome, recorded_at=recorded_at
        )
        self._conn.execute(
            f"""
            INSERT INTO daily_review_sidecar_spawn_provider_outcomes (
              {", ".join(_SPAWN_PROVIDER_OUTCOME_INSERT_COLUMNS)}
            ) VALUES (
              {", ".join("?" for _ in _SPAWN_PROVIDER_OUTCOME_INSERT_COLUMNS)}
            )
            """,
            tuple(
                values[column]
                for column in _SPAWN_PROVIDER_OUTCOME_INSERT_COLUMNS
            ),
        )
        return self._read_spawn_provider_outcome_row(
            self._spawn_provider_outcome_row(
                "outcome_id", values["outcome_id"]
            )
        )

    def get_spawn_provider_outcome(
        self, authorization_id: str
    ) -> SidecarSpawnProviderOutcomeRecord | None:
        """Return the strictly decoded outcome, or ``None`` if absent.

        One read transaction over the exact authorization binding. A
        present row strictly re-proves its authorization row, its
        occurrence lineage, and every copied binding; present-but-
        invalid data is typed corruption and never becomes absence,
        normalization, or a repair. The lookup never writes.
        """
        _require_text("authorization_id", authorization_id)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            row = self._spawn_provider_outcome_row(
                "authorization_id", authorization_id
            )
            record = None if row is None else (
                self._read_spawn_provider_outcome_row(row)
            )
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_OUTCOME_READ_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _read_spawn_provider_outcome_row(
        self, row: sqlite3.Row
    ) -> SidecarSpawnProviderOutcomeRecord:
        """Strictly decode one outcome row with proven context."""

        record = decode_sidecar_spawn_provider_outcome_row(row)
        authorization_row = self._spawn_provider_attempt_row(
            "authorization_id", record.outcome.authorization_id
        )
        if authorization_row is None:
            raise SidecarSpawnProviderOutcomeCorruption(
                "the persisted spawn-provider outcome row references an "
                "authorization row that does not exist in this store"
            )
        authorization_record = self._read_spawn_provider_attempt_row(
            authorization_row
        )
        if not _spawn_provider_outcome_bound(
            record.outcome, authorization_record
        ):
            raise SidecarSpawnProviderOutcomeCorruption(
                "the persisted spawn-provider outcome row does not bind "
                "the exact durable authorization semantics; corrupt rows "
                "are never normalized or repaired"
            )
        if record.outcome.observed_at < (
            authorization_record.authorization.provider_request.dispatch_at
        ):
            raise SidecarSpawnProviderOutcomeCorruption(
                "the persisted spawn-provider outcome row records an "
                "observation time that precedes the authorized dispatch "
                "time; corrupt rows are never normalized or repaired"
            )
        return record

    def _spawn_provider_attempt_row(
        self, column: str, value: str
    ) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_spawn_provider_attempts "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    def _spawn_provider_outcome_row(
        self, column: str, value: str
    ) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM daily_review_sidecar_spawn_provider_outcomes "
            f"WHERE {column} = ?",
            (value,),
        ).fetchone()

    # -- spawn-provider reconciliation observations (V3-04V3c4b3a) ------

    def list_spawn_provider_reconciliations(
        self, authorization_id: str
    ) -> tuple[SidecarSpawnProviderReconciliationObservationRecord, ...]:
        """Return the complete bounded observation history, or fail
        closed.

        One strict read transaction over the exact authorization
        binding, returning every row in canonical
        ``(provider_observed_at, observation_id)`` order. The complete
        history is the only honest answer a bounded read can return: a
        history beyond the frozen maximum row bound is typed corruption,
        never a truncated prefix. Every row is fully decoded and
        rebound to the exact durable c4b2 authorization/outcome pair;
        present-but-invalid data raises typed fixed-text corruption and
        never becomes absence, normalization, or repair. The lookup
        never writes and grants no query authority.
        """
        _require_text("authorization_id", authorization_id)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            records = self._reconciliation_records(authorization_id)
            conn.execute("COMMIT")
            return records
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_RECONCILIATION_READ_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def append_spawn_provider_reconciliation(
        self, command: object
    ) -> SidecarSpawnProviderReconciliationObservationRecord:
        """Append exactly one immutable reconciliation observation.

        The exact private command capability is revalidated before any
        SQL. One ``BEGIN IMMEDIATE`` transaction then strictly reloads
        and re-proves the exact durable c4b2 authorization/outcome pair
        the canonical request names, decides exact replay and every
        terminal conflict under the lock, proves a non-empty external
        handle globally unclaimed across both the observation and c4b2
        outcome tables, and commits exactly one immutable row whose
        provider observation time falls between the authorized dispatch
        time and the one store clock sampled inside the transaction.
        Multiple nonterminal ``unknown`` rows are legitimate history;
        terminal truth is never weakened, rewritten, or hidden. There is
        no update, delete, replacement, retry, sleep, loop, provider
        call, or query edge, and the frozen history-row bound fails
        closed.
        """
        _validate_spawn_provider_reconciliation_command(command)
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = self._append_reconciliation_locked(command)
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_RECONCILIATION_APPEND_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _append_reconciliation_locked(
        self, command: object
    ) -> SidecarSpawnProviderReconciliationObservationRecord:
        """Decide replay or the one new observation row under the
        lock."""

        observation = command.observation
        request = observation.request
        attempt_record, outcome_record = (
            self._load_reconciliation_pair(request)
        )
        rows = self._reconciliation_rows(request.authorization_id)
        if len(rows) > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY:
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation history of "
                "one provider authorization is beyond the frozen maximum "
                "row bound; corrupt rows are never truncated or repaired"
            )
        for row in rows:
            existing = self._decode_reconciliation_row(
                row, attempt_record, outcome_record
            )
            if existing.observation == observation:
                # Exact same evidence is exact replay: the original row
                # and its original recorded time return with zero
                # provider-query authority.
                return existing
            if (
                existing.observation.state
                != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
            ):
                raise SidecarSpawnProviderReconciliationConflict(
                    "the provider authorization already carries a "
                    "terminal reconciliation observation; terminal truth "
                    "is never weakened, rewritten, or re-decided"
                )
        if observation.external_handle is not None:
            outcome_alias = self._spawn_provider_outcome_row(
                "external_handle", observation.external_handle
            )
            if outcome_alias is not None:
                raise SidecarSpawnProviderReconciliationConflict(
                    "the external handle is already claimed by a c4b2 "
                    "provider outcome; global handle uniqueness is never "
                    "relaxed, adopted, or repaired"
                )
            reconciliation_alias = self._reconciliation_row(
                "external_handle", observation.external_handle
            )
            if reconciliation_alias is not None:
                raise SidecarSpawnProviderReconciliationConflict(
                    "the external handle is already claimed by another "
                    "reconciliation observation; global handle uniqueness "
                    "is never relaxed, adopted, or repaired"
                )
        if len(rows) >= SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY:
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation history of "
                "one provider authorization is beyond the frozen maximum "
                "row bound; corrupt rows are never truncated or repaired"
            )
        # The observation never precedes the dispatch it observes: the
        # durable authorization's dispatch time is the lower bound of
        # every observation time this boundary can record.
        if observation.provider_observed_at < request.authorization_dispatch_at:
            raise SidecarSpawnProviderReconciliationRejection(
                "the observation provider_observed_at cannot precede the "
                "authorized dispatch time; an observation before dispatch "
                "is never recorded"
            )
        # The one store clock sample of this observation: the stored
        # recorded_at never predates the observation time, so no
        # committed row can violate its own read invariant.
        recorded_at = datetime.now(UTC)
        if observation.provider_observed_at > recorded_at:
            raise SidecarSpawnProviderReconciliationRejection(
                "the observation provider_observed_at must not be later "
                "than the store's own clock sampled for this commit; a "
                "future event time is never recorded"
            )
        values = sidecar_spawn_provider_reconciliation_row(
            observation, recorded_at=recorded_at
        )
        self._conn.execute(
            f"""
            INSERT INTO daily_review_sidecar_spawn_provider_reconciliations (
              {", ".join(_SPAWN_PROVIDER_RECONCILIATION_INSERT_COLUMNS)}
            ) VALUES (
              {", ".join(
                  "?" for _ in _SPAWN_PROVIDER_RECONCILIATION_INSERT_COLUMNS
              )}
            )
            """,
            tuple(
                values[column]
                for column in _SPAWN_PROVIDER_RECONCILIATION_INSERT_COLUMNS
            ),
        )
        return self._read_reconciliation_row(
            self._reconciliation_row(
                "observation_id", values["observation_id"]
            )
        )

    def get_spawn_provider_reconciliation(
        self, observation_id: str
    ) -> SidecarSpawnProviderReconciliationObservationRecord | None:
        """Return the strictly decoded observation, or ``None`` if
        absent.

        One read transaction over the exact observation identity. A
        present row strictly re-proves the exact durable c4b2
        authorization/outcome pair it binds and every redundant column;
        present-but-invalid data is typed corruption and never becomes
        absence, normalization, or a repair. The lookup never writes
        and grants no query or proof authority.
        """
        _require_text("observation_id", observation_id)
        conn = self._conn
        try:
            conn.execute("BEGIN")
            row = self._reconciliation_row("observation_id", observation_id)
            record = None if row is None else (
                self._read_reconciliation_row(row)
            )
            conn.execute("COMMIT")
            return record
        except PersistenceError:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise SidecarStoreError(
                _SPAWN_PROVIDER_RECONCILIATION_READ_ERROR_TEXT
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _reconciliation_records(
        self, authorization_id: str
    ) -> tuple[SidecarSpawnProviderReconciliationObservationRecord, ...]:
        """Strictly decode the complete bounded history of one
        authorization, in canonical order."""

        rows = self._reconciliation_rows(authorization_id)
        if len(rows) > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY:
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation history of "
                "one provider authorization is beyond the frozen maximum "
                "row bound; corrupt rows are never truncated or repaired"
            )
        if not rows:
            return ()
        first = self._read_reconciliation_row(rows[0])
        attempt_record, outcome_record = self._load_reconciliation_pair(
            first.observation.request
        )
        records = [first]
        for row in rows[1:]:
            records.append(
                self._decode_reconciliation_row(
                    row, attempt_record, outcome_record
                )
            )
        return tuple(records)

    def _load_reconciliation_pair(self, request):
        """Strictly reload and re-prove the exact durable c4b2 pair.

        The write-path form: an absent authorization or original outcome
        row is a typed rejection — no durable pair means no observation
        fact — while a present-but-invalid row raises the existing c4b2
        typed corruption. The canonical request must bind the exact
        pair on every field; drift is never adopted.
        """

        authorization_row = self._spawn_provider_attempt_row(
            "authorization_id", request.authorization_id
        )
        if authorization_row is None:
            raise SidecarSpawnProviderReconciliationRejection(
                "the reconciliation observation references a c4b2 "
                "authorization row that is not durable in this store; "
                "no authorization means no reconciliation fact"
            )
        attempt_record = self._read_spawn_provider_attempt_row(
            authorization_row
        )
        outcome_row = self._spawn_provider_outcome_row(
            "outcome_id", request.original_outcome_id
        )
        if outcome_row is None:
            raise SidecarSpawnProviderReconciliationRejection(
                "the reconciliation observation references a c4b2 "
                "original outcome row that is not durable in this store; "
                "no original outcome means no reconciliation fact"
            )
        outcome_record = self._read_spawn_provider_outcome_row(outcome_row)
        if not sidecar_spawn_provider_reconciliation_request_binds_pair(
            request, attempt_record, outcome_record
        ):
            raise SidecarSpawnProviderReconciliationRejection(
                "the reconciliation observation does not bind the exact "
                "durable c4b2 authorization/outcome pair; drift is never "
                "adopted"
            )
        return attempt_record, outcome_record

    def _read_reconciliation_row(
        self, row: sqlite3.Row
    ) -> SidecarSpawnProviderReconciliationObservationRecord:
        """Strictly decode one observation row with proven context.

        The referenced c4b2 authorization and original outcome rows are
        strictly re-proven through the existing c4b2 decoders — a
        missing row is typed corruption on the read path — and the
        decoded canonical request must bind that exact pair on every
        field before the read value is assembled.
        """

        record = decode_sidecar_spawn_provider_reconciliation_row(row)
        request = record.observation.request
        authorization_row = self._spawn_provider_attempt_row(
            "authorization_id", request.authorization_id
        )
        if authorization_row is None:
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation row "
                "references a c4b2 authorization row that does not exist "
                "in this store"
            )
        attempt_record = self._read_spawn_provider_attempt_row(
            authorization_row
        )
        outcome_row = self._spawn_provider_outcome_row(
            "outcome_id", request.original_outcome_id
        )
        if outcome_row is None:
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation row "
                "references a c4b2 original outcome row that does not "
                "exist in this store"
            )
        outcome_record = self._read_spawn_provider_outcome_row(outcome_row)
        return self._decode_reconciliation_row(
            row, attempt_record, outcome_record
        )

    def _decode_reconciliation_row(
        self,
        row: sqlite3.Row,
        attempt_record: SidecarSpawnProviderAttemptRecord,
        outcome_record: SidecarSpawnProviderOutcomeRecord,
    ) -> SidecarSpawnProviderReconciliationObservationRecord:
        """Decode one observation row and rebind it to the exact pair."""

        record = decode_sidecar_spawn_provider_reconciliation_row(row)
        if not sidecar_spawn_provider_reconciliation_request_binds_pair(
            record.observation.request, attempt_record, outcome_record
        ):
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation row does not "
                "bind the exact durable c4b2 authorization/outcome pair; "
                "corrupt rows are never normalized or repaired"
            )
        if outcome_record.outcome.state != (
            SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        ):
            raise SidecarSpawnProviderReconciliationCorruption(
                "the persisted spawn-provider reconciliation row "
                "reconciles an original outcome that is not the unknown "
                "one; corrupt rows are never normalized or repaired"
            )
        return record

    def _reconciliation_rows(self, authorization_id: str) -> list:
        return self._conn.execute(
            "SELECT * FROM "
            "daily_review_sidecar_spawn_provider_reconciliations "
            "WHERE authorization_id = ? "
            "ORDER BY provider_observed_at, observation_id",
            (authorization_id,),
        ).fetchall()

    def _reconciliation_row(
        self, column: str, value: str
    ) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM "
            "daily_review_sidecar_spawn_provider_reconciliations "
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


def _spawn_provider_request_bound(request, attempt_record) -> bool:
    """Whether the provider request embeds the exact c4b1 record.

    Every field the provider request copied from the durable c4b1
    ``REQUESTED`` record — the attempt identity, fingerprint, key,
    state, and ordinals, the authorized parent attempt, both record
    times, the occurrence and immutable parent binding, and every
    descriptor/unit/work-item/task/route/packet/output semantic
    including the exact ordered outputs — must equal that strictly
    revalidated record. Pure comparison only.
    """

    attempt = attempt_record.request
    return (
        request.spawn_attempt_id == attempt.attempt_id
        and request.spawn_attempt_fingerprint == attempt.request_fingerprint
        and request.spawn_attempt_idempotency_key == attempt.idempotency_key
        and request.spawn_attempt_state == attempt.state
        and request.spawn_attempt_ordinal == attempt.attempt_ordinal
        and request.authorized_attempt_count == attempt.authorized_attempt_count
        and request.spawn_requested_at == attempt.requested_at
        and request.spawn_recorded_at == attempt_record.recorded_at
        and request.occurrence_id == attempt.occurrence_id
        and request.parent_job_identity == attempt.parent_job_identity
        and request.parent_job_fingerprint == attempt.parent_job_fingerprint
        and request.spawn_intent_checkpoint_id
        == attempt.spawn_intent_checkpoint_id
        and request.spawn_intent_fingerprint == attempt.spawn_intent_fingerprint
        and request.spawn_intent_operation_key
        == attempt.spawn_intent_operation_key
        and request.spawn_intent_idempotency_key
        == attempt.spawn_intent_idempotency_key
        and request.descriptor_contract_version
        == attempt.descriptor_contract_version
        and request.descriptor_id == attempt.descriptor_id
        and request.descriptor_fingerprint == attempt.descriptor_fingerprint
        and request.descriptor_unit_count == attempt.descriptor_unit_count
        and request.unit_ordinal == attempt.unit_ordinal
        and request.work_item_ordinal == attempt.work_item_ordinal
        and request.task_ordinal == attempt.task_ordinal
        and request.unit_id == attempt.unit_id
        and request.unit_fingerprint == attempt.unit_fingerprint
        and request.work_item_id == attempt.work_item_id
        and request.work_item_semantic_sha256
        == attempt.work_item_semantic_sha256
        and request.task_id == attempt.task_id
        and request.task_spec_sha256 == attempt.task_spec_sha256
        and request.route_id == attempt.route_id
        and request.route_fingerprint == attempt.route_fingerprint
        and request.blind_packet_id == attempt.blind_packet_id
        and request.blind_packet_sha256 == attempt.blind_packet_sha256
        and request.outputs == attempt.outputs
    )


def _spawn_provider_outcome_bound(outcome, authorization_record) -> bool:
    """Whether the outcome binds the exact durable authorization.

    Every binding the outcome copied from the authorized provider
    request — the authorization identity and fingerprint, the c4b1
    attempt identity, the occurrence and immutable parent binding, the
    sequence-3 intent identity, the descriptor and selected-unit
    identities, the complete provider binding, and the provider request
    identity, fingerprint, and idempotency key — must equal that
    strictly revalidated authorization row. Pure comparison only.
    """

    request = authorization_record.authorization.provider_request
    return (
        outcome.authorization_id
        == authorization_record.authorization.authorization_id
        and outcome.authorization_fingerprint
        == authorization_record.authorization.authorization_fingerprint
        and outcome.spawn_attempt_id == request.spawn_attempt_id
        and outcome.spawn_attempt_fingerprint
        == request.spawn_attempt_fingerprint
        and outcome.spawn_attempt_idempotency_key
        == request.spawn_attempt_idempotency_key
        and outcome.occurrence_id == request.occurrence_id
        and outcome.parent_job_identity == request.parent_job_identity
        and outcome.parent_job_fingerprint == request.parent_job_fingerprint
        and outcome.spawn_intent_checkpoint_id
        == request.spawn_intent_checkpoint_id
        and outcome.spawn_intent_fingerprint
        == request.spawn_intent_fingerprint
        and outcome.descriptor_id == request.descriptor_id
        and outcome.descriptor_fingerprint == request.descriptor_fingerprint
        and outcome.unit_id == request.unit_id
        and outcome.unit_fingerprint == request.unit_fingerprint
        and outcome.provider_binding == request.binding
        and outcome.provider_request_id == request.provider_request_id
        and outcome.provider_request_fingerprint
        == request.provider_request_fingerprint
        and outcome.provider_idempotency_key
        == request.provider_idempotency_key
    )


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


def _revalidate_prepare_manifest_record_binding(
    record,
    occurrence: DailyReviewSidecarOccurrence,
) -> None:
    """Revalidate one decoded manifest record against durable truth.

    The V3-04V3e1a module-level no-transaction extraction of the
    frozen repository revalidation, byte-identical in behavior, typed
    categories, and fixed texts: the record's occurrence, parent, and
    intent binding must equal the strictly revalidated registration,
    parent projection, and sequence-1 prepare intent, and the
    acceptance metadata must stay inside the stable bounds the
    acceptance contract froze. Pure comparison only — no SQL, no
    transaction, no repair — so the read-only prepare/spawn audit seam
    reuses this exact validator inside its own single read view.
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


def _revalidate_spawn_attempt_record_binding(
    record,
    occurrence: DailyReviewSidecarOccurrence,
) -> None:
    """Revalidate one decoded request record against durable truth.

    The V3-04V3e1a module-level no-transaction extraction of the
    frozen repository revalidation, byte-identical in behavior, typed
    categories, and fixed texts: the record's occurrence, parent, and
    sequence-3 intent binding must equal the strictly revalidated
    registration, parent projection, and the chain's sequence-3 SPAWN
    INTENT row — located by its fixed position even when later
    checkpoints exist — the descriptor identity must be the one that
    intent's evidence binds, and the authorization metadata must stay
    inside the stable bounds the record contract froze. Pure
    comparison only — no SQL, no transaction, no repair — so the
    read-only prepare/spawn audit seam reuses this exact validator
    inside its own single read view.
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
