"""Isolated V3 truth persistence (V3-01B, V3-02C1/C2/C3a/C3b/C3c).

This package is pre-cutover rehearsal infrastructure, not production
routing. It owns a completely isolated V3-only SQLite store:

- opened only through an explicit caller-supplied path — no default
  production path and no ``AUTO_POLYMARKET_DB_PATH`` fallback;
- marked by a dedicated ``PRAGMA application_id`` and its own
  ``v3_schema_migrations`` ledger, fully separate from
  ``trader/schema.sql``, ``trader/migrations.py``,
  ``CURRENT_SCHEMA_VERSION``, and the existing V2 ``Storage``;
- fail-closed in every mode against the live V2 ``data/trader.db``
  (including symlink aliases) and against V2-shaped, foreign,
  mixed-marker, malformed, and newer-schema files;
- reachable as a repository only through ``CandidateStore.repository()``,
  ``CandidateStore.job_repository()``,
  ``CandidateStore.acceptance_repository()``,
  ``CandidateStore.sidecar_repository()``,
  ``CandidateStore.child_job_binding_read_repository()`` (the one
  read-only V3-04V3d3c1 structural binding seam: untrusted snapshot
  evidence only, never a writer, registration verdict, or exact
  replay resolver),
  ``CandidateStore.parent_sequence4_read_repository()`` (the one
  read-only V3-04V3d3c2 durable parent sequence-4 scene seam: one
  bounded one-view strictly decoded read of the registration, parent
  projection, transition-event ledger, and checkpoint ledger, never a
  writer, capability, or sequence-4 authority),
  ``CandidateStore.child_job_chain_read_repository()`` (the one
  read-only V3-04V3d3c3 durable child-chain scene seam: one bounded
  one-view strictly decoded read of the complete occurrence-scoped
  child-binding batch, every referenced current child ``jobs``
  projection, and every referenced child's complete bounded
  transition-event ledger, never a writer, capability, registration
  verdict, or replay resolver), and
  ``CandidateStore.unified_scene_read_repository()`` (the one
  read-only V3-04V3d3c4a durable unified structural scene seam: one
  bounded one-view strictly decoded read of the registration, the
  parent projection, the parent transition-event ledger, the
  checkpoint ledger, the complete child-binding batch, and every
  referenced child's current projection and complete bounded
  transition-event ledger, never a writer, capability, registration
  verdict, or replay resolver), and
  ``CandidateStore.publication_repository(root)``: none of the repository
  classes is part of the package public API, and each constructor
  itself fails closed — an arbitrary, unvalidated, V2, mixed,
  malformed, unmigrated, or foreign-key-disabled connection is
  rejected even if the private construction token is imported;
- schema v2 (``job-store-v1``) adds the ``jobs`` current-projection
  table for scheduled-job create/read persistence (V3-02C1), schema
  v3 (``job-transition-events-v1``) adds the append-only
  ``job_transition_events`` ledger for atomic transition/event
  persistence (V3-02C2), schema v4 (``job-lease-renewal-v1``) is
  the V3-02C3a owned-lease-renewal capability marker, schema v5
  (``job-expired-lease-reclaim-v1``) is the V3-02C3b expired-lease
  reclaim capability marker — each a ledger-only
  generation that owns no table and changes no DDL shape — schema
  v6 (``job-deadline-due-selection-v1``) adds the append-only
  ``job_due_selections`` ledger for the V3-02C3c deadline/due scan and
  cross-row atomic selection, and schema v7
  (``agent-acceptance-receipts-v1``) adds the append-only
  ``agent_acceptance_receipts`` ledger for the V3-03C2a durable
  gateway acceptance receipts (pre-cutover cognitive evidence with no
  Candidate/Job foreign keys), and schema v8
  (``agent-artifact-publications-v1``) adds the append-only
  ``agent_publication_intents``/``agent_publication_commits`` pair for
  the V3-03C2b immutable filesystem publication authority (durable
  intent committed before any filesystem mutation, derived COMMITTED
  state, and no Candidate/Job foreign keys), and schema v9
  (``daily-review-sidecar-checkpoints-v1``) adds the V3-04V1
  ``daily_review_sidecar_occurrences``/
  ``daily_review_sidecar_checkpoints`` pair — one immutable
  occurrence-scoped registration row per ``daily_review.sidecar``
  parent ``DomainJob`` plus the append-only fixed-order
  intent/completed checkpoint ledger — and schema v10
  (``daily-review-sidecar-prepare-manifests-v1``) adds the V3-04V3c1
  ``daily_review_sidecar_prepare_manifests`` table: exactly one
  immutable, content-addressed daily-review PREPARE manifest fact per
  occurrence and per bound sequence-1 prepare intent (effect-output
  registration only — it proves no execution and authorizes no
  checkpoint), each with
  an additive, transactional, concurrent-safe migration. The committed
  receipt value itself, ``AgentAcceptanceReceipt``, is the package's
  one public acceptance handoff: the read-only durable evidence type
  restart, audit, and the publication protocol consume without
  resubmitting anything to the gateway; ``AgentPublicationRecord`` is
  the matching public publication handoff; the sidecar read handoffs
  ``DailyReviewSidecarOccurrence`` and ``SidecarCheckpointRecord``
  (with their command/evidence input types), the prepare-manifest
  handoffs ``DailyReviewSidecarPrepareManifest``,
  ``AcceptSidecarPrepareManifestCommand``, and
  ``SidecarPrepareManifestRecord`` re-exported from the
  frozen ``trader.jobs`` domain contracts, and the V3-04V3c4b1
  one-unit ``REQUESTED`` request handoffs
  ``SidecarSpawnAttemptRequest`` and
  ``SidecarSpawnAttemptRequestRecord`` re-exported from the c4b1
  persistence value/codec module, and the V3-04V3c4b2 provider-neutral
  spawn handoffs ``SidecarSpawnProviderBinding``,
  ``SidecarSpawnProviderRequest``, ``SidecarSpawnProviderAttempt``,
  ``SidecarSpawnProviderAttemptRecord``,
  ``SidecarSpawnProviderAttemptGrant``, ``SidecarSpawnProviderOutcome``,
  ``SidecarSpawnProviderOutcomeRecord``, and ``SidecarSpawnUnknownReason``
  re-exported from the c4b2 persistence value/codec module, and the
  V3-04V3c4b3a provider-neutral reconciliation handoffs
  ``SidecarSpawnProviderReconciliationBinding``,
  ``SidecarSpawnProviderReconciliationLookupContract``,
  ``SidecarSpawnProviderReconciliationRequest``,
  ``SidecarSpawnProviderReconciliationObservation``,
  ``SidecarSpawnProviderReconciliationObservationRecord``, and
  ``SidecarSpawnProviderReconciliationUnknownReason`` re-exported from
  the c4b3a persistence value/codec module are the package's sidecar
  read surfaces, and the V3-04V3d3c1 read-only structural child-job
  binding handoff — the plain immutable untrusted
  ``SidecarChildBindingStructuralRowSnapshot`` with its fixed redacted
  repr plus its typed rejection/corruption/read-unavailable error
  trio — is re-exported from the read-only binding repository module,
  as is the V3-04V3d3c2 read-only durable parent sequence-4 scene
  handoff — the plain immutable
  ``SidecarParentSequence4DurableScene`` with its fixed redacted repr,
  the frozen ``SIDECAR_PARENT_EVENT_PROOF_BUDGET`` read ceiling, and
  its own typed rejection/corruption/read-unavailable error trio —
  from the read-only parent scene repository module, as is the
  V3-04V3d3c3 read-only durable child-chain scene handoff — the plain
  immutable ``SidecarChildChainDurableScene`` and
  ``SidecarChildChainDurableChildScene`` with their fixed redacted
  reprs, the frozen ``SIDECAR_CHILD_EVENT_PROOF_BUDGET`` read ceiling,
  and their own typed rejection/corruption/read-unavailable error trio
  — from the read-only child-chain scene repository module, as is the
  V3-04V3d3c4a read-only durable unified structural scene handoff —
  the plain immutable ``SidecarUnifiedDurableScene`` and
  ``SidecarUnifiedDurableChildScene`` with their fixed redacted reprs,
  the frozen ``SIDECAR_UNIFIED_EVENT_PROOF_BUDGET`` and
  ``SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET`` read ceilings, and their
  own typed rejection/corruption/read-unavailable error trio — from
  the read-only unified scene repository module, as is the
  V3-04V3e1a read-only durable prepare/spawn audit scene handoff —
  the plain immutable ``SidecarPrepareSpawnAuditScene`` with its fixed
  redacted repr, the frozen
  ``SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET``,
  ``SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES``,
  ``SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS``, and
  ``SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES`` read
  ceilings — extended by the V3-04V3e1b terminal-inventory audit of
  the same seam with the complete occurrence-scoped c4b2 provider
  authorization/outcome and c4b3a observation batches and their frozen
  ``SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS`` /
  ``_MAX_PROVIDER_OUTCOMES`` / ``_MAX_PROVIDER_RECONCILIATIONS`` and
  matching aggregate read ceilings — extended again by the
  V3-04V3e1c child registration and binding batch audit of the same
  seam with the complete occurrence-scoped frozen-v14 child-job
  binding batch and its frozen
  ``SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS`` /
  ``_CHILD_BINDING_PAYLOAD_MAX_BYTES`` /
  ``_CHILD_BINDING_AGGREGATE_MAX_BYTES`` read ceilings — extended once
  more by the V3-04V3e1d child current-chain audit of the same seam
  with every referenced child's decoded projection-and-ledger scene
  (the plain immutable ``SidecarPrepareSpawnAuditChildScene``) and its
  frozen ``SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET`` /
  ``_MAX_CHILD_EVENT_ROWS`` read ceilings — and its own
  typed
  rejection/corruption/read-unavailable
  error trio — from the read-only prepare/spawn audit scene repository
  module, as is the
  V3-04V3d4b1 read-only child-input content filesystem seam — the
  typed fixed-secret-safe ``SidecarChildInputContentReadRejection``
  of the module-private bounded no-follow verification of one fixed
  derived content store path under an explicitly selected isolated
  ordinary root, as is the V3-04V3d4b2b1 private child-input content
  root initializer/verifier seam — the typed fixed-secret-safe
  ``SidecarChildInputContentRootStoreRejection`` of the
  module-private POSIX private-root creation/verification that
  creates only a fresh private ``0700`` root, its exact canonical
  versioned root record, and the two fixed ``0700`` namespace
  directories and never a content payload, publication intent, or
  commit record. The seam functions themselves
  (``_read_verified_sidecar_child_input_content``,
  ``_initialize_private_sidecar_child_input_content_root``, and
  ``_verify_private_sidecar_child_input_content_root``) are deliberately
  not package exports: direct low-level bytes/hash/path arguments
  are never presented as source authority, and only the source-derived
  application resolver of the same slice is a public entry (the seam
  creates, writes, publishes, and registers nothing, and its success
  is only an instant verified observation, never a durable
  publication);
- permanently disconnected from the V2 CLI, automation, Storage, risk,
  approval, and execution composition roots. Production authority
  remains V2 until the V3-10 cutover.
"""

from trader.jobs import (
    DailyReviewSidecarOccurrence,
    SidecarCheckpointCommand,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
)
from trader.persistence.agent_publication import (
    AgentPublicationRecord,
    AgentPublicationState,
)
from trader.persistence.agent_receipt import AgentAcceptanceReceipt
from trader.persistence.errors import (
    AgentAcceptanceConflict,
    AgentAcceptanceCorruption,
    AgentAcceptanceRejection,
    AgentAcceptanceStoreError,
    AgentPublicationConflict,
    AgentPublicationCorruption,
    AgentPublicationFilesystemError,
    AgentPublicationReason,
    AgentPublicationRejection,
    AgentPublicationSourceFailure,
    AgentPublicationStage,
    AgentPublicationStoreError,
    CandidateIdempotencyConflict,
    CandidateIdentityConflict,
    CandidateNotFound,
    ImportedCandidateTradeForbidden,
    JobCreateConflict,
    JobCreateRejection,
    JobDueSelectionConflict,
    JobDueSelectionCorruption,
    JobEventCorruption,
    JobNotFound,
    JobProjectionConflict,
    JobSnapshotCorruption,
    JobTransitionConflict,
    LegacyExportConflict,
    PersistenceError,
    SidecarCheckpointConflict,
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarChildBindingReadCorruption,
    SidecarChildBindingReadRejection,
    SidecarChildBindingReadUnavailable,
    SidecarChildChainReadCorruption,
    SidecarChildChainReadRejection,
    SidecarChildChainReadUnavailable,
    SidecarOccurrenceConflict,
    SidecarOccurrenceCorruption,
    SidecarParentSequence4ReadCorruption,
    SidecarParentSequence4ReadRejection,
    SidecarParentSequence4ReadUnavailable,
    SidecarPrepareSpawnAuditReadCorruption,
    SidecarPrepareSpawnAuditReadRejection,
    SidecarPrepareSpawnAuditReadUnavailable,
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
    SidecarUnifiedReadCorruption,
    SidecarUnifiedReadRejection,
    SidecarUnifiedReadUnavailable,
    V3StoreIdentityError,
    V3StorePathError,
)
from trader.persistence.identity import derive_candidate_id
from trader.persistence.job_events import job_transition_semantic_fingerprint
from trader.persistence.legacy_import import (
    LegacyCandidateExport,
    LegacyImportOutcome,
    legacy_record_json,
    legacy_semantic_fingerprint,
)
from trader.persistence.repository import (
    IMPORT_FORBIDDEN_TARGET_STATES,
    ORIGIN_LEGACY_IMPORT,
    ORIGIN_NATIVE,
)
from trader.persistence.schema import (
    V3_APPLICATION_ID,
    V3_LEDGER_TABLE,
    V3_SCHEMA_VERSION,
)
from trader.persistence.serialization import (
    transition_semantic_fingerprint,
)
from trader.persistence.sidecar_child_binding_read import (
    SidecarChildBindingStructuralRowSnapshot,
)
from trader.persistence.sidecar_child_chain_read import (
    SIDECAR_CHILD_EVENT_PROOF_BUDGET,
    SidecarChildChainDurableChildScene,
    SidecarChildChainDurableScene,
)
from trader.persistence.sidecar_child_input_content_read import (
    SidecarChildInputContentReadRejection,
)
from trader.persistence.sidecar_child_input_content_root_store import (
    SidecarChildInputContentRootStoreRejection,
)
from trader.persistence.sidecar_parent_sequence4_read import (
    SIDECAR_PARENT_EVENT_PROOF_BUDGET,
    SidecarParentSequence4DurableScene,
)
from trader.persistence.sidecar_prepare_spawn_audit_read import (
    SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_AGGREGATE_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET,
    SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET,
    SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS,
    SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_ATTEMPT_AGGREGATE_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_OUTCOME_AGGREGATE_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_RECONCILIATION_AGGREGATE_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES,
    SidecarPrepareSpawnAuditChildScene,
    SidecarPrepareSpawnAuditScene,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SidecarSpawnAttemptRequest,
    SidecarSpawnAttemptRequestRecord,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_BINDING_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_REQUEST_ID_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnProviderAttempt,
    SidecarSpawnProviderAttemptGrant,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderBinding,
    SidecarSpawnProviderOutcome,
    SidecarSpawnProviderOutcomeRecord,
    SidecarSpawnProviderRequest,
    SidecarSpawnUnknownReason,
    build_sidecar_spawn_provider_binding,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_PREFIX,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    SidecarSpawnProviderReconciliationBinding,
    SidecarSpawnProviderReconciliationLookupContract,
    SidecarSpawnProviderReconciliationObservation,
    SidecarSpawnProviderReconciliationObservationRecord,
    SidecarSpawnProviderReconciliationRequest,
    SidecarSpawnProviderReconciliationUnknownReason,
    build_sidecar_spawn_provider_reconciliation_binding,
)
from trader.persistence.sidecar_unified_scene_read import (
    SIDECAR_UNIFIED_EVENT_PROOF_BUDGET,
    SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET,
    SidecarUnifiedDurableChildScene,
    SidecarUnifiedDurableScene,
)
from trader.persistence.store import CandidateStore

__all__ = [
    "IMPORT_FORBIDDEN_TARGET_STATES",
    "ORIGIN_LEGACY_IMPORT",
    "ORIGIN_NATIVE",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_ID_PREFIX",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_ID_PREFIX",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE",
    "SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE",
    "SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_ID_PREFIX",
    "SIDECAR_SPAWN_PROVIDER_BINDING_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_PREFIX",
    "SIDECAR_SPAWN_PROVIDER_OUTCOME_ID_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA_VERSION",
    "SIDECAR_SPAWN_PROVIDER_REJECTED_STATE",
    "SIDECAR_SPAWN_PROVIDER_REQUEST_ID_PREFIX",
    "SIDECAR_SPAWN_PROVIDER_REQUEST_ID_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE",
    "V3_APPLICATION_ID",
    "V3_LEDGER_TABLE",
    "V3_SCHEMA_VERSION",
    "AgentAcceptanceConflict",
    "AgentAcceptanceCorruption",
    "AgentAcceptanceReceipt",
    "AgentAcceptanceRejection",
    "AgentAcceptanceStoreError",
    "AgentPublicationConflict",
    "AgentPublicationCorruption",
    "AgentPublicationFilesystemError",
    "AgentPublicationReason",
    "AgentPublicationRecord",
    "AgentPublicationRejection",
    "AgentPublicationSourceFailure",
    "AgentPublicationStage",
    "AgentPublicationState",
    "AgentPublicationStoreError",
    "CandidateIdempotencyConflict",
    "CandidateIdentityConflict",
    "CandidateNotFound",
    "CandidateStore",
    "DailyReviewSidecarOccurrence",
    "ImportedCandidateTradeForbidden",
    "JobCreateConflict",
    "JobCreateRejection",
    "JobDueSelectionConflict",
    "JobDueSelectionCorruption",
    "JobEventCorruption",
    "JobNotFound",
    "JobProjectionConflict",
    "JobSnapshotCorruption",
    "JobTransitionConflict",
    "LegacyCandidateExport",
    "LegacyExportConflict",
    "LegacyImportOutcome",
    "PersistenceError",
    "SidecarCheckpointConflict",
    "SidecarCheckpointCommand",
    "SidecarCheckpointCorruption",
    "SidecarCheckpointRecord",
    "SidecarCheckpointRejection",
    "SidecarChildBindingReadCorruption",
    "SidecarChildBindingReadRejection",
    "SidecarChildBindingReadUnavailable",
    "SidecarChildBindingStructuralRowSnapshot",
    "SidecarChildChainDurableChildScene",
    "SidecarChildChainDurableScene",
    "SidecarChildChainReadCorruption",
    "SidecarChildChainReadRejection",
    "SidecarChildChainReadUnavailable",
    "SidecarChildInputContentReadRejection",
    "SidecarChildInputContentRootStoreRejection",
    "SIDECAR_CHILD_EVENT_PROOF_BUDGET",
    "SIDECAR_PARENT_EVENT_PROOF_BUDGET",
    "SIDECAR_UNIFIED_EVENT_PROOF_BUDGET",
    "SIDECAR_UNIFIED_TOTAL_CHILD_EVENT_BUDGET",
    "SidecarParentSequence4DurableScene",
    "SidecarParentSequence4ReadCorruption",
    "SidecarParentSequence4ReadRejection",
    "SidecarParentSequence4ReadUnavailable",
    "SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_AGGREGATE_MAX_BYTES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS",
    "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS",
    "SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_ATTEMPT_AGGREGATE_MAX_BYTES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_OUTCOME_AGGREGATE_MAX_BYTES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_RECONCILIATION_AGGREGATE_MAX_BYTES",
    "SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES",
    "SidecarPrepareSpawnAuditReadCorruption",
    "SidecarPrepareSpawnAuditReadRejection",
    "SidecarPrepareSpawnAuditReadUnavailable",
    "SidecarPrepareSpawnAuditChildScene",
    "SidecarPrepareSpawnAuditScene",
    "SidecarUnifiedDurableChildScene",
    "SidecarUnifiedDurableScene",
    "SidecarUnifiedReadCorruption",
    "SidecarUnifiedReadRejection",
    "SidecarUnifiedReadUnavailable",
    "SidecarEvidenceRef",
    "SidecarOccurrenceConflict",
    "SidecarOccurrenceCorruption",
    "SidecarRegistrationRejection",
    "SidecarSpawnAttemptConflict",
    "SidecarSpawnAttemptCorruption",
    "SidecarSpawnAttemptRejection",
    "SidecarSpawnAttemptRequest",
    "SidecarSpawnAttemptRequestRecord",
    "SidecarSpawnProviderAttempt",
    "SidecarSpawnProviderAttemptConflict",
    "SidecarSpawnProviderAttemptCorruption",
    "SidecarSpawnProviderAttemptGrant",
    "SidecarSpawnProviderAttemptRecord",
    "SidecarSpawnProviderAttemptRejection",
    "SidecarSpawnProviderBinding",
    "SidecarSpawnProviderOutcome",
    "SidecarSpawnProviderOutcomeConflict",
    "SidecarSpawnProviderOutcomeCorruption",
    "SidecarSpawnProviderOutcomeRecord",
    "SidecarSpawnProviderOutcomeRejection",
    "SidecarSpawnProviderReconciliationBinding",
    "SidecarSpawnProviderReconciliationConflict",
    "SidecarSpawnProviderReconciliationCorruption",
    "SidecarSpawnProviderReconciliationLookupContract",
    "SidecarSpawnProviderReconciliationObservation",
    "SidecarSpawnProviderReconciliationObservationRecord",
    "SidecarSpawnProviderReconciliationRejection",
    "SidecarSpawnProviderReconciliationRequest",
    "SidecarSpawnProviderReconciliationUnknownReason",
    "SidecarSpawnProviderRequest",
    "SidecarSpawnUnknownReason",
    "SidecarStoreError",
    "V3StoreIdentityError",
    "V3StorePathError",
    "build_sidecar_spawn_provider_binding",
    "build_sidecar_spawn_provider_reconciliation_binding",
    "derive_candidate_id",
    "job_transition_semantic_fingerprint",
    "legacy_record_json",
    "legacy_semantic_fingerprint",
    "transition_semantic_fingerprint",
]
