"""Typed failures for the isolated V3 persistence package.

Every error message is built only from ids, paths, table/column names,
and typed reasons, so it is safe to persist and surface in diagnostics.
The job-store, agent-acceptance, agent-publication, sidecar-occurrence,
sidecar-checkpoint, sidecar-prepare-manifest, candidate-row, and
legacy-import corruption failures additionally use fixed secret-safe
text that never echoes job
or task ids, idempotency keys, refs, tokens, hashes, paths, payloads,
or SQLite text; the publication failures expose only closed
reason/stage enums plus that fixed text.
"""

from __future__ import annotations

from enum import StrEnum


class PersistenceError(RuntimeError):
    """Base class for isolated V3 store failures."""


class V3StorePathError(PersistenceError):
    """The caller-supplied path is not an isolated store path.

    Raised for the canonical live V2 ``data/trader.db`` path (including
    symlink aliases) in every mode, not only under pytest.
    """


class V3StoreIdentityError(PersistenceError):
    """The file at the caller-supplied path is not this V3 store."""

    def __init__(self, message: str, *, reason: str) -> None:
        self.reason = reason
        super().__init__(message)


class CandidateNotFound(PersistenceError):
    """No candidate aggregate exists for the referenced id."""


class CandidateIdentityConflict(PersistenceError):
    """Native create collided on candidate_id or legacy key identity."""


class CandidateIdempotencyConflict(PersistenceError):
    """Same candidate/idempotency key replayed with different semantics."""


class LegacyExportConflict(PersistenceError):
    """A legacy source ref was replayed with changed export content."""


class ImportedCandidateTradeForbidden(PersistenceError):
    """An imported lineage can never reach trade-authority states."""


class CandidateSnapshotCorruption(PersistenceError):
    """A persisted candidate projection row does not reconstruct canonically."""


class CandidateEventCorruption(PersistenceError):
    """A persisted candidate event row does not reconstruct canonically."""


class LegacyImportCorruption(PersistenceError):
    """A persisted legacy import row does not reconstruct canonically."""


class JobCreateRejection(PersistenceError):
    """create() received a snapshot that is not an initial scheduled job."""


class JobCreateConflict(PersistenceError):
    """create() collided on job_id or the job-level idempotency key."""


class JobSnapshotCorruption(PersistenceError):
    """A persisted job row does not reconstruct as a valid DomainJob."""


class JobNotFound(PersistenceError):
    """No job projection exists for the referenced job id."""


class JobTransitionConflict(PersistenceError):
    """Same job/command key replayed with different semantic content."""


class JobProjectionConflict(PersistenceError):
    """The job projection changed before a transition could commit."""


class JobEventCorruption(PersistenceError):
    """A persisted transition event or its chain does not reconstruct."""


class JobDueSelectionConflict(PersistenceError):
    """Same selection key replayed with different semantic content.

    Also raised when a new selection's key already exists as a command
    key on the selected job's event chain: the selection surface cannot
    attest a second transition under it.
    """


class JobDueSelectionCorruption(PersistenceError):
    """A persisted due-selection row does not reconstruct canonically."""


class AgentAcceptanceRejection(PersistenceError):
    """accept() received evidence the trusted gateway did not mint.

    A bare bundle or result, a backend self-report, a rejected or
    forged outcome, a mutated private marker, or an invalid
    idempotency key is rejected before any database write. The read
    handoff raises the same fixed-text rejection for a malformed
    lookup identifier, also before any SQL runs.
    """


class AgentAcceptanceConflict(PersistenceError):
    """Same acceptance key replayed with different semantic content."""


class AgentAcceptanceCorruption(PersistenceError):
    """A persisted acceptance receipt does not reconstruct canonically."""


class AgentAcceptanceStoreError(PersistenceError):
    """An acceptance commit's outcome is unknown; no receipt is returned.

    The failure may sit exactly at the commit boundary, so durable
    state is never reported as unrecorded: the caller resolves it only
    by replaying the exact acceptance or reading the committed row.
    """


class AgentPublicationReason(StrEnum):
    """Closed reason vocabulary for agent publication failures."""

    REQUEST = "request"
    ROOT = "root"
    RECEIPT = "receipt"
    SOURCE = "source"
    TARGET = "target"
    TEMPORARY = "temporary"
    REPLAY = "replay"
    CLAIM = "claim"
    CORRUPTION = "corruption"
    UNKNOWN = "unknown"


class AgentPublicationStage(StrEnum):
    """Closed stage vocabulary for agent publication failures."""

    REQUEST = "request"
    RECEIPT = "receipt"
    PREPARE = "prepare"
    SOURCES = "sources"
    TEMPORARY = "temporary"
    PUBLISH = "publish"
    VERIFY = "verify"
    COMMIT = "commit"
    REPLAY = "replay"
    LOOKUP = "lookup"
    CLEANUP = "cleanup"


class AgentPublicationError(PersistenceError):
    """Base class for V3-03C2b immutable publication failures.

    Carries only the closed reason/stage enums and fixed secret-safe
    text; no path, ref, key, hash, payload, or SQLite text is ever
    echoed.
    """

    def __init__(
        self,
        message: str,
        *,
        reason: AgentPublicationReason,
        stage: AgentPublicationStage,
    ) -> None:
        self.reason = reason
        self.stage = stage
        super().__init__(message)


class AgentPublicationRejection(AgentPublicationError):
    """publish/recover received a malformed request, identifier, or root.

    The refusal fires before any store or filesystem mutation.
    """

    REJECTION_TEXT = (
        "the agent publication request was refused before any store or "
        "filesystem mutation"
    )

    def __init__(
        self,
        *,
        reason: AgentPublicationReason,
        stage: AgentPublicationStage,
    ) -> None:
        super().__init__(self.REJECTION_TEXT, reason=reason, stage=stage)


class AgentPublicationConflict(AgentPublicationError):
    """The publication conflicts with durable or protocol-owned facts.

    Same key with different semantics, an output or target claimed by
    another intent, a pre-existing or unprovable target, or an
    owner-marker/snapshot anomaly: nothing is adopted, overwritten,
    repaired, quarantined, renamed away, or deleted.
    """

    CONFLICT_TEXT = (
        "the agent publication conflicts with durable intent, claim, "
        "target, or protocol-owned temporary facts; nothing was adopted, "
        "overwritten, repaired, or deleted"
    )

    def __init__(
        self,
        *,
        reason: AgentPublicationReason,
        stage: AgentPublicationStage,
    ) -> None:
        super().__init__(self.CONFLICT_TEXT, reason=reason, stage=stage)


class AgentPublicationSourceFailure(AgentPublicationError):
    """A publication source failed exact revalidation.

    Missing, changed, reordered, aliased, hard-linked, or non-regular
    staging sources never publish and never mutate the target.
    """

    SOURCE_TEXT = (
        "an agent publication source failed exact revalidation; no commit "
        "was recorded and no target was mutated"
    )

    def __init__(
        self,
        *,
        reason: AgentPublicationReason = AgentPublicationReason.SOURCE,
        stage: AgentPublicationStage = AgentPublicationStage.SOURCES,
    ) -> None:
        super().__init__(self.SOURCE_TEXT, reason=reason, stage=stage)


class AgentPublicationCorruption(AgentPublicationError):
    """A persisted publication row does not reconstruct canonically."""

    CORRUPTION_TEXT = (
        "a persisted agent publication row does not reconstruct as its "
        "canonical frozen semantics; corrupt rows are never normalized "
        "or repaired"
    )

    def __init__(
        self,
        *,
        reason: AgentPublicationReason = AgentPublicationReason.CORRUPTION,
        stage: AgentPublicationStage = AgentPublicationStage.LOOKUP,
    ) -> None:
        super().__init__(self.CORRUPTION_TEXT, reason=reason, stage=stage)


class AgentPublicationStoreError(AgentPublicationError):
    """A publication transaction's outcome is unknown; no success is returned.

    The failure may sit exactly at a commit boundary, so durable state
    is never reported as absent: the caller resolves it only by exact
    replay or read.
    """

    STORE_TEXT = (
        "the agent publication store outcome is unknown; no success is "
        "returned; durable state must be resolved by exact replay or read"
    )

    def __init__(
        self,
        *,
        reason: AgentPublicationReason = AgentPublicationReason.UNKNOWN,
        stage: AgentPublicationStage,
    ) -> None:
        super().__init__(self.STORE_TEXT, reason=reason, stage=stage)


class AgentPublicationFilesystemError(AgentPublicationError):
    """A protocol filesystem operation failed; no false success is returned.

    The durable intent and the protocol-owned temporary facts are
    retained for exact replay; only an owned partial snapshot or the
    owned marker may ever be retried or cleaned. No target or source
    is touched by the failure path.
    """

    FILESYSTEM_TEXT = (
        "an agent publication filesystem operation failed; no success is "
        "returned and the durable facts are retained for exact replay"
    )

    def __init__(
        self,
        *,
        reason: AgentPublicationReason,
        stage: AgentPublicationStage,
    ) -> None:
        super().__init__(self.FILESYSTEM_TEXT, reason=reason, stage=stage)


class SidecarRegistrationRejection(PersistenceError):
    """register() received a request outside the sidecar parent contract.

    A non-DomainJob, a wrong job type/subject, an unpersisted parent
    job, or a parent that is no longer the initially reachable
    scheduled attempt-zero snapshot is rejected before any occurrence
    row is written.
    """


class SidecarOccurrenceConflict(PersistenceError):
    """The occurrence registration conflicts with durable facts.

    The same occurrence already bound to another parent job, the same
    job already registered for another occurrence, or changed immutable
    parent semantics under an existing registration: nothing is
    adopted, overwritten, or repaired.
    """


class SidecarCheckpointRejection(PersistenceError):
    """append_checkpoint() cannot authorize a new checkpoint row.

    An unknown predecessor, a non-next boundary, a stale owner or
    attempt, a claimed-not-running or terminal parent, exhausted
    attempts, or a lease/deadline boundary violation rejects the write
    before any row is inserted.
    """


class SidecarCheckpointConflict(PersistenceError):
    """The checkpoint conflicts with durable chain facts.

    The same (occurrence, idempotency key) recorded with different
    semantic content, or a different key colliding with an already
    occupied phase/kind boundary: nothing is appended or replaced.
    """


class SidecarOccurrenceCorruption(PersistenceError):
    """A persisted sidecar occurrence registration does not reconstruct."""


class SidecarCheckpointCorruption(PersistenceError):
    """A persisted sidecar checkpoint row or chain does not reconstruct."""


class SidecarPrepareManifestRejection(PersistenceError):
    """accept_prepare_manifest() cannot authorize a new manifest row.

    A request, intent binding, prefix, ownership, or time outside the
    acceptance contract — an unregistered occurrence, a stale or
    foreign intent binding, a chain that is not exactly the one-row
    sequence-1 prepare intent, a stale owner or attempt, or a
    lease/deadline boundary violation — rejects the write before any
    manifest row is inserted.
    """


class SidecarPrepareManifestConflict(PersistenceError):
    """The manifest conflicts with durable manifest facts.

    The same occurrence or bound intent already recorded with changed
    manifest semantics: nothing is adopted, overwritten, quarantined,
    or repaired.
    """


class SidecarPrepareManifestCorruption(PersistenceError):
    """A persisted prepare-manifest row does not reconstruct.

    A row, canonical payload, redundant column, or lineage binding
    that does not reconstruct canonically fails closed; it never
    becomes absence, a partial value, a normalization, or a repair.
    """


class SidecarPrepareTaskBindingEvidenceRejection(PersistenceError):
    """The task-binding evidence edge fails closed (V3-04V3d4c5b).

    The evidence acceptance or read cannot be authorized: the exact
    genuine manifest-and-evidence pair does not both exist and strictly
    verify — a manifest row that already exists without this evidence
    generation is a legacy row that stays evidence-missing forever, a
    required downstream association is absent, or a request binding
    does not equal the durable truth. Legacy rows are never backfilled
    and the proof is never weakened.
    """


class SidecarPrepareTaskBindingEvidenceConflict(PersistenceError):
    """The task-binding evidence conflicts with durable facts.

    The same occurrence already carries a manifest or evidence batch
    with different semantics: nothing is adopted, overwritten,
    completed, or repaired.
    """


class SidecarPrepareTaskBindingEvidenceCorruption(PersistenceError):
    """A persisted task-binding evidence row does not reconstruct.

    A row, canonical payload, redundant column, derived identity, or
    manifest binding that does not reconstruct canonically fails
    closed; it never becomes absence, a partial value, a
    normalization, or a repair.
    """


class SidecarSpawnAttemptRejection(PersistenceError):
    """record_spawn_attempt() cannot authorize a new request row.

    A request, chain-head, intent/descriptor binding, ownership, or
    time outside the one-unit request contract — an unregistered
    occurrence, a chain that does not end exactly at the sequence-3
    SPAWN INTENT, a stale intent/descriptor/unit binding, a stale
    owner or attempt, or a lease/deadline/intent-time boundary
    violation — rejects the write before any request row is inserted.
    """


class SidecarSpawnAttemptConflict(PersistenceError):
    """The one-unit request conflicts with durable request facts.

    The same idempotency key recorded with different semantic content,
    a unit id or unit ordinal already claimed under another request,
    or a request-id collision: nothing is adopted, overwritten, or
    repaired.
    """


class SidecarSpawnAttemptCorruption(PersistenceError):
    """A persisted one-unit spawn-attempt request row does not
    reconstruct.

    A row, canonical payload, redundant column, or occurrence/parent/
    intent/descriptor binding that does not reconstruct canonically
    fails closed; it never becomes absence, a partial value, a
    normalization, or a repair.
    """


class SidecarSpawnProviderAttemptRejection(PersistenceError):
    """begin_spawn_provider_attempt() cannot authorize a new attempt row.

    A provider request, c4b1 record binding, ownership, or time outside
    the pre-call authorization contract — an absent c4b1 request row, a
    drifted occurrence/parent/intent/descriptor/unit binding, a stale
    owner or attempt, or a lease/deadline/request-time/store-clock
    boundary violation — rejects the write before any authorization row
    is inserted and no dispatch capability is minted.
    """


class SidecarSpawnProviderAttemptConflict(PersistenceError):
    """The pre-call authorization conflicts with durable attempt facts.

    The same provider idempotency key recorded with different semantic
    content, or an authorization id or c4b1 spawn-attempt id already
    claimed by another authorization: nothing is adopted, overwritten,
    or repaired.
    """


class SidecarSpawnProviderAttemptCorruption(PersistenceError):
    """A persisted pre-call authorization row does not reconstruct.

    A row, canonical payload, redundant column, or occurrence/parent/
    intent/descriptor/unit/c4b1 binding that does not reconstruct
    canonically fails closed; it never becomes absence, a partial value,
    a normalization, or a repair.
    """


class SidecarSpawnProviderOutcomeRejection(PersistenceError):
    """append_spawn_provider_outcome() cannot append the outcome fact.

    An outcome whose authorization, occurrence/parent/intent/descriptor/
    unit/provider binding does not equal the durable authorization row,
    or whose observation time exceeds the store clock, rejects before
    any outcome row is inserted.
    """


class SidecarSpawnProviderOutcomeConflict(PersistenceError):
    """The provider outcome conflicts with durable outcome facts.

    The same provider authorization already carrying a different
    outcome, or a non-empty external handle already claimed by another
    outcome: nothing is adopted, overwritten, or repaired.
    """


class SidecarSpawnProviderOutcomeCorruption(PersistenceError):
    """A persisted provider-outcome row does not reconstruct.

    A row, canonical payload, redundant column, or authorization/
    predecessor binding that does not reconstruct canonically fails
    closed; it never becomes absence, a partial value, a normalization,
    or a repair.
    """


class SidecarSpawnProviderReconciliationRejection(PersistenceError):
    """append_spawn_provider_reconciliation() cannot append the
    observation.

    An observation whose durable c4b2 pair is absent from this store,
    whose every embedded binding does not equal the durable c4b2
    authorization/outcome rows, or whose provider observation time
    precedes the authorized dispatch or the original outcome it
    reconciles (or exceeds the store clock) rejects before any
    observation row is inserted.
    """


class SidecarSpawnProviderReconciliationConflict(PersistenceError):
    """The reconciliation observation conflicts with durable truth.

    A different terminal observation after terminal truth, a terminal
    observation contradicting an earlier terminal decision, terminal
    handle drift, a post-terminal unknown, or a non-empty external
    handle already claimed by another observation or by a c4b2 outcome
    row: nothing is adopted, overwritten, or repaired.
    """


class SidecarSpawnProviderReconciliationCorruption(PersistenceError):
    """A persisted reconciliation observation row does not reconstruct.

    A row, canonical payload, redundant column, history bound, or
    authorization/original-outcome binding that does not reconstruct
    canonically fails closed; it never becomes absence, a partial
    value, a truncation, a normalization, or a repair.
    """


class SidecarChildBindingReadRejection(PersistenceError):
    """read_structural_child_job_binding_rows() cannot scope the read.

    The occurrence the genuine completion derives is not registered in
    this store, or the request argument is not usable text: no row is
    read and nothing is created, changed, or repaired. This is a
    request/scope failure, never a statement about present rows.
    """


class SidecarChildBindingReadCorruption(PersistenceError):
    """A persisted child-job binding row set does not reconstruct.

    A present set beyond the frozen structural batch bound, an
    oversized payload BLOB, a missing or cross-wired local
    foreign-key target, local occurrence or checkpoint identity
    drift, or a present set that fails the strict structural
    validation fails closed as typed fixed-text corruption; it never
    becomes absence, ``None``, a shorter prefix, a normalization, or
    a repair, and no value is echoed.
    """


class SidecarChildBindingReadUnavailable(PersistenceError):
    """The structural child-job binding read outcome is uncertain.

    A SQLite read, transaction begin/commit, or rollback failure —
    including a rollback failure after an already-classified
    corruption, which must never leak its prior category — is one
    typed fixed-text read-unavailable/uncertain failure: never
    absence, never present corruption, and no raw SQLite text or
    exception chaining is exposed.
    """


class SidecarParentSequence4ReadRejection(PersistenceError):
    """read_durable_parent_sequence4_scene() cannot scope the read.

    The occurrence the genuine completion derives is not registered in
    this store, or the request argument or genuine source is not
    usable: no row is read and nothing is created, changed, or
    repaired. This is a request/scope failure, never a statement
    about present rows.
    """


class SidecarParentSequence4ReadCorruption(PersistenceError):
    """The durable parent sequence-4 scene does not reconstruct or does
    not match the genuine source.

    A present parent projection, transition-event ledger, checkpoint
    chain, or occurrence registration that is missing, duplicate,
    skipped, reordered, foreign, forged, drifted, beyond the frozen
    read bounds, or otherwise present but invalid — or a complete
    valid scene whose persisted sequence-4 row differs from the
    genuine c4c2 checkpoint down to recorded metadata — fails closed
    as typed fixed-text corruption or mismatch; it never becomes
    absence, a shorter prefix, a truncated proof, a normalization, or
    a repair, and no value is echoed.
    """


class SidecarParentSequence4ReadUnavailable(PersistenceError):
    """The durable parent sequence-4 read outcome is uncertain.

    A SQLite read, transaction begin/commit, or rollback failure —
    including a rollback failure after an already-classified
    corruption, which must never leak its prior category — is one
    typed fixed-text read-unavailable/uncertain failure: never
    absence, never present corruption, and no raw SQLite text or
    exception chaining is exposed.
    """


class SidecarChildChainReadRejection(PersistenceError):
    """read_durable_child_chain_scene() cannot scope the read.

    The occurrence the genuine completion derives is not registered in
    this store, or the request argument is not usable text: no row is
    read and nothing is created, changed, or repaired. This is a
    request/scope failure, never a statement about present rows.
    """


class SidecarChildChainReadCorruption(PersistenceError):
    """The durable child-chain scene does not reconstruct.

    A present binding batch beyond the frozen structural bound, an
    oversized payload BLOB, a missing or cross-wired local foreign-key
    target, a missing child ``jobs`` projection, a child transition-event
    ledger beyond the frozen finite proof budget, or any present
    projection, event, or binding row that does not reconstruct as the
    complete strictly decoded anchored chain whose head equals the
    current projection fails closed as typed fixed-text corruption or as
    the typed no-proof unsupported-history outcome; it never becomes
    absence, ``None``, a shorter prefix, a truncated proof, a
    normalization, or a repair, and no value is echoed.
    """


class SidecarChildChainReadUnavailable(PersistenceError):
    """The durable child-chain scene read outcome is uncertain.

    A SQLite read, transaction begin/commit, or rollback failure —
    including a rollback failure after an already-classified corruption,
    which must never leak its prior category — is one typed fixed-text
    read-unavailable/uncertain failure: never absence, never present
    corruption, and no raw SQLite text or exception chaining is exposed.
    """


class SidecarUnifiedReadRejection(PersistenceError):
    """read_durable_unified_scene() cannot scope the read.

    The occurrence the genuine completion derives is not registered in
    this store, or the request argument is not usable text: no row is
    read and nothing is created, changed, or repaired. This is a
    request/scope failure, never a statement about present rows.
    """


class SidecarUnifiedReadCorruption(PersistenceError):
    """The durable unified scene does not reconstruct.

    A present parent projection, parent transition-event ledger,
    checkpoint chain, occurrence registration, binding batch beyond the
    frozen structural bound, an oversized per-BLOB or aggregate payload
    length, a missing or cross-wired local foreign-key target, a child
    ``jobs`` projection, a child transition-event ledger beyond the
    frozen finite per-child or total proof budgets, or any present
    parent, binding, projection, or event value that does not
    reconstruct as the complete strictly decoded anchored chains whose
    heads equal the current projections fails closed as typed fixed-text
    corruption or as the typed no-proof unsupported-history outcome; it
    never becomes absence, ``None``, a shorter prefix, a truncated
    proof, a normalization, or a repair, and no value is echoed.
    """


class SidecarUnifiedReadUnavailable(PersistenceError):
    """The durable unified scene read outcome is uncertain.

    A SQLite read, transaction begin/commit, or rollback failure —
    including a rollback failure after an already-classified corruption,
    which must never leak its prior category — is one typed fixed-text
    read-unavailable/uncertain failure: never absence, never present
    corruption, and no raw SQLite text or exception chaining is exposed.
    """


class SidecarPrepareSpawnAuditReadRejection(PersistenceError):
    """read_durable_prepare_spawn_audit_scene() cannot scope the read.

    The requested occurrence is not registered in this store, or the
    request argument is not usable text: no row is read and nothing is
    created, changed, or repaired. This is a request/scope failure,
    never a statement about present rows and never an audit
    classification.
    """


class SidecarPrepareSpawnAuditReadCorruption(PersistenceError):
    """The durable prepare/spawn audit scene does not reconstruct.

    A present occurrence registration, parent projection, parent
    transition-event ledger, checkpoint chain, prepare-manifest row,
    or spawn-attempt request batch that is missing, duplicated,
    reordered, foreign, drifted, malformed, oversized, beyond the
    frozen read bounds, or otherwise invalid — including a checkpoint
    prefix shorter than the sequence-1 prepare-intent boundary this
    audit structurally requires and a checkpoint chain that advanced
    past the manifest-acceptance boundary without its manifest row —
    fails closed as typed fixed-text corruption or the typed no-proof
    unsupported-history outcome; it never becomes absence, ``None``, a
    shorter prefix, a truncated view, a normalization, or a repair,
    and no value is echoed.
    """


class SidecarPrepareSpawnAuditReadUnavailable(PersistenceError):
    """The durable prepare/spawn audit scene read outcome is uncertain.

    A SQLite read, transaction begin/commit, or rollback failure —
    including a rollback failure after an already-classified
    corruption, which must never leak its prior category — is one
    typed fixed-text read-unavailable/uncertain failure: never
    absence, never present corruption, and no raw SQLite text or
    exception chaining is exposed.
    """


class SidecarStoreError(PersistenceError):
    """A sidecar transaction's outcome is unknown; no value is returned.

    The failure may sit exactly at a commit boundary, so durable state
    is never reported as absent: the caller resolves it only by exact
    replay or read.
    """


class SidecarChildInputPublicationReadRejection(PersistenceError):
    """The read-only child-input publication verification failed.

    One unit's durable d4b2b2b intent/commit/content record chain is
    absent, partial, malformed, noncanonical, or in conflict with the
    freshly derived source/unit/ref/digest/size/nonce/target facts —
    or the seam arguments are not the internally derived facts. The
    failure is one typed fixed value-free rejection: nothing is
    adopted, repaired, or claimed, no registration fact is derived,
    and no path, identity, publication id, nonce, digest, handle,
    payload, or hostile exception text is ever echoed.
    """


class SidecarChildRegistrationStoreRejection(PersistenceError):
    """The all-unit child registration cannot proceed; nothing committed.

    A malformed registration argument, an absent occurrence, a
    mismatched durable parent or source checkpoint, the frozen
    fresh-registration fence (a parent not currently running, a stale
    claim token or attempt, a command time outside the parent lease
    and deadline window, a checkpoint head beyond the exact sequence-4
    completion, or a missing fresh-write authorization), or a proven
    pre-commit insert failure. A proven rollback makes this a fixed
    non-commit rejection: no child job or binding row from the
    invocation survives, and no value is echoed.
    """


class SidecarChildRegistrationStoreConflict(PersistenceError):
    """A persisted child-registration state conflicts or is corrupt.

    A partial, extra, duplicate, divergent, or cross-wired binding or
    child-job set, a collision on any child job id, job idempotency
    key, binding id, unit, ordinal, spec, occurrence, or source
    checkpoint, a malformed persisted row/event chain, or any
    differing persisted field fails closed as typed fixed-text
    conflict/corruption. A batch is never finished, repaired,
    normalized, replaced, deleted, or adopted, preexisting facts stay
    preserved, and no value is echoed.
    """


class SidecarChildRegistrationStoreUnknown(PersistenceError):
    """The all-unit child registration commit outcome is unknown.

    The failure may sit exactly at a commit or rollback boundary, so
    durable state is never reported as absent or committed: the
    caller resolves it only by a fresh strict read or an exact replay
    call, and no automatic retry, repair, or cleanup follows. No raw
    SQLite text or exception chaining is exposed.
    """


class SidecarChildClaimStoreRejection(PersistenceError):
    """The one named-child claim cannot proceed; nothing committed.

    A malformed claim argument, a child id outside the exact complete
    batch, the unchanged V3-02 claim kernel rejecting the named child
    (a stale expected attempt count, a non-scheduled state, an
    exhausted attempt budget, a command time before ``scheduled_at``,
    at or after ``deadline_at``, or a lease triple outside the claim
    window), or a proven pre-commit insert/update failure. A proven
    rollback makes this a fixed non-commit rejection: no claim event
    or projection change from the invocation survives, and no value is
    echoed.
    """


class SidecarChildClaimStoreConflict(PersistenceError):
    """A persisted child-claim state conflicts or is corrupt.

    A partial, extra, duplicate, divergent, or cross-wired persisted
    binding or child-job set, a malformed persisted parent/child event
    chain or projection head, a noncanonical persisted batch
    timestamp, or the same claim command idempotency key already
    recorded for the named child with different semantic content fails
    closed as typed fixed-text conflict/corruption. Nothing is
    repaired, normalized, replaced, deleted, or adopted, preexisting
    facts stay preserved, and no value is echoed.
    """


class SidecarChildClaimStoreUnknown(PersistenceError):
    """The one named-child claim commit outcome is unknown.

    The failure may sit exactly at a commit or rollback boundary, so
    durable state is never reported as absent or committed: the
    caller resolves it only by a fresh strict read or an exact replay
    of the claim command, and no automatic retry, repair, or cleanup
    follows. No raw SQLite text or exception chaining is exposed.
    """


class SidecarChildStartStoreRejection(PersistenceError):
    """The one named-child START cannot proceed; nothing committed.

    A malformed start argument, a child id outside the exact complete
    batch, the unchanged V3-02 start kernel rejecting the named child
    (a stale expected attempt count, a non-claimed state, a wrong
    claim token, a command time before ``scheduled_at``, at or after
    ``deadline_at``, or at or after the active ``lease_until``), or a
    proven pre-commit insert/update failure. A proven rollback makes
    this a fixed non-commit rejection: no start event or projection
    change from the invocation survives, and no value is echoed.
    """


class SidecarChildStartStoreConflict(PersistenceError):
    """A persisted child-START state conflicts or is corrupt.

    A partial, extra, duplicate, divergent, or cross-wired persisted
    binding or child-job set, a malformed persisted parent/child event
    chain or projection head, a noncanonical persisted batch
    timestamp, or the same start command idempotency key already
    recorded for the named child with different semantic content fails
    closed as typed fixed-text conflict/corruption. Nothing is
    repaired, normalized, replaced, deleted, or adopted, preexisting
    facts stay preserved, and no value is echoed.
    """


class SidecarChildStartStoreUnknown(PersistenceError):
    """The one named-child START commit outcome is unknown.

    The failure may sit exactly at a commit or rollback boundary, so
    durable state is never reported as absent or committed: the
    caller resolves it only by a fresh strict read or an exact replay
    of the start command, and no automatic retry, repair, or cleanup
    follows. No raw SQLite text or exception chaining is exposed.
    """


class SidecarChildRenewStoreRejection(PersistenceError):
    """The one named-child lease RENEW cannot proceed; nothing committed.

    A malformed renew argument, a child id outside the exact complete
    batch, the unchanged V3-02 renew kernel rejecting the named child
    (a stale expected attempt count, a non-claimed/non-running state, a
    wrong lease owner or claim token, a command time before
    ``scheduled_at``, at or after ``deadline_at``, or at or after the
    active ``lease_until``, or a requested expiry that does not
    strictly extend the current lease or exceeds the deadline), or a
    proven pre-commit insert/update failure. A proven rollback makes
    this a fixed non-commit rejection: no renew event or projection
    change from the invocation survives, and no value is echoed.
    """


class SidecarChildRenewStoreConflict(PersistenceError):
    """A persisted child-RENEW state conflicts or is corrupt.

    A partial, extra, duplicate, divergent, or cross-wired persisted
    binding or child-job set, a malformed persisted parent/child event
    chain or projection head, a noncanonical persisted batch timestamp,
    or the same renew command idempotency key already recorded for the
    named child with different semantic content fails closed as typed
    fixed-text conflict/corruption. Nothing is repaired, normalized,
    replaced, deleted, or adopted, preexisting facts stay preserved,
    and no value is echoed.
    """


class SidecarChildRenewStoreUnknown(PersistenceError):
    """The one named-child lease RENEW commit outcome is unknown.

    The failure may sit exactly at a commit or rollback boundary, so
    durable state is never reported as absent or committed: the
    caller resolves it only by a fresh strict read or an exact replay
    of the renew command, and no automatic retry, repair, or cleanup
    follows. No raw SQLite text or exception chaining is exposed.
    """


class SidecarChildReclaimStoreRejection(PersistenceError):
    """The one named-child pre-START reclaim cannot proceed; nothing
    committed.

    A malformed reclaim argument, a child id outside the exact complete
    batch, a selected child that is not currently claimed, or whose
    current attempt is not positive and below ``max_attempts``, or whose
    current lease is incomplete, or whose complete anchored history
    contains a START event, or the unchanged V3-02 reclaim kernel
    rejecting the named child (a stale expected attempt count, a command
    time before the expired ``lease_until``, at or after
    ``deadline_at``, a claim token equal to the expired one, or a new
    lease at or before the command time or beyond the deadline), or a
    proven pre-commit insert/update failure. A proven rollback makes
    this a fixed non-commit rejection: no reclaim event or projection
    change from the invocation survives, and no value is echoed.
    """


class SidecarChildReclaimStoreConflict(PersistenceError):
    """A persisted child-RECLAIM state conflicts or is corrupt.

    A partial, extra, duplicate, divergent, or cross-wired persisted
    binding or child-job set, a malformed persisted parent/child event
    chain or projection head, a noncanonical persisted batch timestamp,
    the same reclaim command idempotency key already recorded for the
    named child with different semantic content, or a recorded command
    key that does not prove one reclaim from a claimed prior snapshot
    with no earlier START in its prefix fails closed as typed
    fixed-text conflict/corruption. Nothing is repaired, normalized,
    replaced, deleted, or adopted, preexisting facts stay preserved,
    and no value is echoed.
    """


class SidecarChildReclaimStoreUnknown(PersistenceError):
    """The one named-child pre-START reclaim commit outcome is unknown.

    The failure may sit exactly at a commit or rollback boundary, so
    durable state is never reported as absent or committed: the
    caller resolves it only by a fresh strict read or an exact replay
    of the reclaim command, and no automatic retry, repair, or cleanup
    follows. No raw SQLite text or exception chaining is exposed.
    """


class SidecarChildExpireStoreRejection(PersistenceError):
    """The one named-child never-STARTed expire cannot proceed;
    nothing committed.

    A malformed expire argument, a child id outside the exact complete
    batch, a selected child that is not currently scheduled or claimed,
    or whose complete anchored history contains a START event, or an
    occurrence time before the current hard ``deadline_at``, or the
    unchanged V3-02 expire kernel rejecting the named child, or a
    proven pre-commit insert/update failure. A proven rollback makes
    this a fixed non-commit rejection: no expire event or projection
    change from the invocation survives, and no value is echoed.
    """


class SidecarChildExpireStoreConflict(PersistenceError):
    """A persisted child-EXPIRE state conflicts or is corrupt.

    A partial, extra, duplicate, divergent, or cross-wired persisted
    binding or child-job set, a malformed persisted parent/child event
    chain or projection head, a noncanonical persisted batch timestamp,
    the same expire command idempotency key already recorded for the
    named child with different semantic content, or a recorded command
    key that does not prove one expire from a scheduled-or-claimed
    prior snapshot with exactly DEADLINE_EXPIRED and TASK at or after
    the deadline and no earlier START in its prefix fails closed as
    typed fixed-text conflict/corruption. Nothing is repaired,
    normalized, replaced, deleted, or adopted, preexisting facts stay
    preserved, and no value is echoed.
    """


class SidecarChildExpireStoreUnknown(PersistenceError):
    """The one named-child never-STARTed expire commit outcome is
    unknown.

    The failure may sit exactly at a commit or rollback boundary, so
    durable state is never reported as absent or committed: the
    caller resolves it only by a fresh strict read or an exact replay
    of the expire command, and no automatic retry, repair, or cleanup
    follows. No raw SQLite text or exception chaining is exposed.
    """
