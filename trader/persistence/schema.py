"""Schema identity, DDL, and fail-closed validation for the V3 store.

The V3 store is a dedicated SQLite file, physically and semantically
separate from the V2 ``trader.db``:

- it carries its own ``PRAGMA application_id`` (``0x56334331``, the
  big-endian ASCII marker ``"V3C1"``) so a V2 or foreign database can
  never be mistaken for a V3 store;
- it owns its own ``v3_schema_migrations`` ledger, fully separate from
  the V2 ``schema_migrations`` table, ``trader/schema.sql``,
  ``trader/migrations.py``, and ``CURRENT_SCHEMA_VERSION``.

Schema v1 (``candidate-store-v1``) owns the Candidate projection, event
log, and legacy-import audit tables. Schema v2 (``job-store-v1``) adds
the ``jobs`` current-projection table for V3-02C1: one typed column per
``DomainJob`` field, ``job_id`` primary key, a globally unique job-level
idempotency key, and fail-closed CHECK constraints on status/subject/
error vocabularies, attempt bounds, lease and output pairing, and the
per-status evidence shapes. Schema v3
(``job-transition-events-v1``) adds the ``job_transition_events``
append-only ledger for V3-02C2: an integer primary key, a foreign key
to ``jobs``, a positive event schema version, the per-job sequence,
the command idempotency key, the lowercase SHA-256 semantic
fingerprint, the canonical complete prior-snapshot/command/result
payload texts, the typed prior/result statuses and attempt counts, and
the UTC recording timestamp, with unique per-job sequence and
per-job command keys. Schema v4 (``job-lease-renewal-v1``) is the
V3-02C3a owned-lease-renewal capability marker and schema v5
(``job-expired-lease-reclaim-v1``) is the V3-02C3b expired-lease
reclaim capability marker: each is a ledger-only
generation that owns no table and changes no DDL shape, because the
renewed/reclaimed lease lives in the existing ``jobs`` and
``job_transition_events`` columns and payloads exactly as before.
Schema v6 (``job-deadline-due-selection-v1``) adds the
``job_due_selections`` append-only ledger for the V3-02C3c cross-row
selection authority: the globally unique selection key, the lowercase
SHA-256 request fingerprint, the canonical complete request payload,
the exact outcome, the unique nullable reference to the one transition
event a non-empty outcome recorded, and the UTC recording timestamp.
Schema v7 (``agent-acceptance-receipts-v1``) adds the
``agent_acceptance_receipts`` append-only ledger for the V3-03C2a
durable agent acceptance authority: the opaque derived receipt id
(exact primary key), the unique idempotency key (the replay edge),
the lowercase SHA-256 semantic fingerprint (deliberately not globally
unique — distinct explicit keys may record equal semantics), the
minimum lookup/audit columns (task id, invocation id, schema
name/version/hash, checked and recorded times), and the canonical
complete payload. It carries strict digest and integer checks and no
foreign key to the Candidate or Job tables: it is pre-cutover
cognitive evidence, not domain state. Schema v8
(``agent-artifact-publications-v1``) adds the V3-03C2b publication
pair: the ``agent_publication_intents`` append-only ledger (the
opaque derived publication id as exact primary key, the unique
idempotency key as the replay edge, the lowercase SHA-256 semantic
fingerprint, the receipt binding, the exact intent schema version,
the selected output ref/hash, the case-folded canonical root
identity, the exact resolved root binding, the root directory's own
filesystem identity (device and inode as canonical bounded lowercase
hex), the unique canonical
target identity, the 128-bit lowercase nonce, and the
canonical complete payload) plus the one-to-one append-only
``agent_publication_commits`` ledger (publication state is derived by
commit-row existence, never by overwriting PREPARED evidence) binding
the intent fingerprint, the receipt binding, the selected output, the
root/target identities, the nonnegative target byte count, and the
exact post-publication filesystem identity (device and inode, stored
as canonical bounded lowercase hex because Windows volume serials are
unsigned 64-bit values outside SQLite's signed INTEGER range).
Unique edges cover the idempotency key, the
``(receipt_id, selected_output_ref)`` output claim, the canonical
target identity, and exactly one commit per publication; CHECK
constraints fence the exact versions, strict lowercase digests, and
nonnegative exact integers. Intents reference the C2a receipt and
commits reference intents; neither references Candidate or Job.
Schema v9 (``daily-review-sidecar-checkpoints-v1``) adds the V3-04V1
daily-review sidecar occurrence/checkpoint pair:
``daily_review_sidecar_occurrences`` (one immutable registration row per
occurrence and per parent job — the exact occurrence schema version, the
lowercase SHA-256 immutable parent-job fingerprint, the unique
foreign-keyed parent job binding, and the UTC registration time) and the
append-only ``daily_review_sidecar_checkpoints`` sequence ledger (the
opaque derived checkpoint id as exact primary key, the exact checkpoint
schema version, the phase/kind vocabularies, the 1..8 sequence, the
operation key, the lowercase SHA-256 semantic fingerprint, the positive
authorized attempt count, the occurrence/recording times, the paired
predecessor id/fingerprint link, and the canonical evidence JSON, with
unique edges over ``(occurrence_id, sequence)``,
``(occurrence_id, phase, kind)``, and ``(occurrence_id,
idempotency_key)``). Registration references ``jobs`` and checkpoints
reference the registration; domain reconstruction remains the final
authority.
Schema v10 (``daily-review-sidecar-prepare-manifests-v1``) adds the
V3-04V3c1 ``daily_review_sidecar_prepare_manifests`` table: exactly one
immutable, content-addressed daily-review PREPARE manifest fact per
occurrence and per bound intent — the opaque derived manifest id (exact
primary key), the unique occurrence and unique foreign-keyed sequence-1
intent checkpoint bindings, the exact manifest schema version, the
closed producer contract and version, the redundant indexed lineage
columns (parent job id/fingerprint, intent fingerprint, operation and
idempotency keys, work-plan id/digest), the exact nonnegative counters,
the positive authorized attempt count, the acceptance/recording times,
and the canonical payload text that is the exact fingerprint preimage.
CHECK constraints are the write-path half of the fence (exact versions,
strict lowercase digests, exact integers); the read path recomputes and
compares every redundant column, so domain reconstruction remains the
final authority here too.
Schema v11 (``daily-review-sidecar-spawn-attempt-requests-v1``) adds
the V3-04V3c4b1 ``daily_review_sidecar_spawn_attempt_requests`` table:
exactly one immutable, content-addressed durable one-unit ``REQUESTED``
spawn-attempt request fact per sequence-3 SPAWN intent and selected
unit — the opaque derived attempt id (exact primary key), the globally
unique idempotency key (the replay edge), the exact receipt schema
version and ``requested`` state, the foreign-keyed occurrence and
sequence-3 intent bindings, the redundant indexed lineage columns, the
exact one-based ordinal/count/attempt integers, and the canonical
payload text that is the exact fingerprint preimage, with unique edges
over the request idempotency key, the ``(intent_checkpoint_id,
unit_id)`` claim, and the ``(intent_checkpoint_id, unit_ordinal)``
claim. It intentionally carries no provider handle, child id, mutable
status, update, delete, or outcome column; a future outcome ledger
must be append-only and separately reviewed.
Schema v12 (``daily-review-sidecar-spawn-provider-outcomes-v1``) adds
the V3-04V3c4b2 provider-neutral pair: the
``daily_review_sidecar_spawn_provider_attempts`` table — exactly one
immutable, content-addressed pre-call authorization fact per provider
attempt, carrying the opaque derived authorization id (exact primary
key), the globally unique provider idempotency key (the replay edge),
the unique foreign-keyed c4b1 spawn-attempt binding, the exact
authorization schema version, the foreign-keyed occurrence and
sequence-3 intent bindings, the redundant indexed binding columns, and
the canonical provider-request payload text that is the exact
fingerprint preimage — and the
``daily_review_sidecar_spawn_provider_outcomes`` table — exactly one
immutable outcome evidence fact per authorization, carrying the opaque
derived outcome id (exact primary key), the unique foreign-keyed
authorization binding (the at-most-one-outcome edge), the closed
state/containment-reason vocabulary with the exact state/reason/handle
pairing, the globally unique non-null external handle enforced by one
partial unique index, the redundant indexed binding columns, and the
canonical payload text. Neither table carries any mutable status,
update, delete, retry, or reconciliation edge.
Schema v13
(``daily-review-sidecar-spawn-provider-reconciliations-v1``) adds the
V3-04V3c4b3a ``daily_review_sidecar_spawn_provider_reconciliations``
table: the append-only provider-neutral reconciliation observation
history for one c4b2 provider authorization and its one immutable
original outcome — the opaque derived observation id (exact primary
key), the foreign-keyed authorization and original-outcome bindings,
the exact observation schema version, the closed state/containment-
reason vocabulary with the exact state/reason/handle pairing, the
globally unique non-null external handle enforced by one partial
unique index, the redundant indexed bindings to the exact
authorization/original outcome/occurrence/parent/intent/descriptor/unit/
provider request, and the canonical payload text that is the exact
fingerprint preimage. Multiple nonterminal ``unknown`` rows per
authorization are legitimate append-only history; exactly one terminal
observation may exist, and that rule plus the cross-table external-
handle uniqueness are repository-transaction proofs, never a mutable
status column. The table alters no c4b2 table.
Schema v14
(``daily-review-sidecar-child-job-bindings-v1``) adds the V3-04V3d3a
``daily_review_sidecar_child_job_bindings`` table: the immutable
per-unit child-job binding relation reserved for the future d2
registration contract — the opaque immutable binding id (exact primary
key behind an explicit nonnull/nonempty exact-text fence, because
SQLite otherwise permits NULL in a TEXT primary key; its derivation
is frozen by the future writer, not here), the
foreign-keyed occurrence, exact sequence-4 SPAWN COMPLETED checkpoint
and child ``jobs`` bindings, the redundant fenced sequence/phase/kind
copies, the parent and descriptor/inventory/spec/unit/proof lineage
with pinned contract versions and lowercase SHA-256 fingerprints, the
accepted opaque external handle, the identical-on-every-row
whole-batch source evidence (bounded unit count, canonical source
payload bytes and digest), the complete chosen child job-envelope
evidence (canonical envelope decision bytes and fingerprint, initial
complete job snapshot bytes and fingerprint, UTC scheduling instants,
positive max attempts, input ref/hash, canonical input payload bytes
and digest), and the registration time. The CHECK constraints fence
write-path shape only: canonical encoding, byte digests, the genuine
sequence-4 source, the handle-inside-input-payload correlation, and
cross-row batch completeness are future strict decoder proofs, never
SQL facts. The table owns no writer, reader, or repository seam in
this generation and alters no earlier table.
Schema v15
(``daily-review-sidecar-prepare-task-binding-evidence-v1``) adds the
V3-04V3d4c5b ``daily_review_sidecar_prepare_task_binding_evidence``
table: exactly one immutable, content-addressed source-bound
task-binding evidence batch per occurrence, committed atomically with
the first acceptance of the exact manifest row it references — the
opaque derived evidence id (exact primary key), the unique
foreign-keyed occurrence, sequence-1 intent, and manifest bindings,
the exact evidence schema version, the redundant lineage columns
(intent fingerprint, work-plan id/digest, manifest fingerprint, task
count), the globally unique batch fingerprint, the acceptance and
store-clock recording times, and the canonical payload text that is
the exact fingerprint preimage. CHECK constraints are the write-path
half of the fence only; the strict codec's domain reconstruction is
the final authority. The migration is additive and creates no
evidence row for old manifests: existing and legacy manifest rows
stay evidence-missing forever and fail closed on the evidence edge.
A
fresh store initializes the cumulative
schema and every exact ledger row in one transaction; an exact older
store upgrades one registered generation at a time under
``BEGIN IMMEDIATE`` with DDL and the ledger row committing together.

Validation is fail-closed on open. A valid V3 ``application_id`` never
classifies a file by a generic table name alone: future V3 migrations
may add financial tables with familiar names, so unknown extra tables
are permitted and only the required table shapes (table, column,
primary-key, unique-index, and foreign-key sets) plus the exact ledger
history are validated. Primary keys and foreign keys are checked
through PRAGMA introspection, never by matching DDL text. The one
table-name check that remains is the V2-specific ``schema_migrations``
ledger, which marks a mixed V2/V3 file.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

from trader.domain.candidate import CandidateState
from trader.jobs import (
    ErrorClass,
    ErrorScope,
    JobStatus,
    JobSubjectType,
)
from trader.persistence.errors import V3StoreIdentityError
from trader.persistence.serialization import format_utc

#: Dedicated application id: big-endian ASCII "V3C1".
V3_APPLICATION_ID = 0x56334331

#: Current V3 store schema version. Bump only together with a new
#: ledger entry; a store whose ledger is newer than this is rejected.
V3_SCHEMA_VERSION = 15

V3_MIGRATION_V1 = (1, "candidate-store-v1")
V3_MIGRATION_V2 = (2, "job-store-v1")
V3_MIGRATION_V3 = (3, "job-transition-events-v1")
V3_MIGRATION_V4 = (4, "job-lease-renewal-v1")
V3_MIGRATION_V5 = (5, "job-expired-lease-reclaim-v1")
V3_MIGRATION_V6 = (6, "job-deadline-due-selection-v1")
V3_MIGRATION_V7 = (7, "agent-acceptance-receipts-v1")
V3_MIGRATION_V8 = (8, "agent-artifact-publications-v1")
V3_MIGRATION_V9 = (9, "daily-review-sidecar-checkpoints-v1")
V3_MIGRATION_V10 = (10, "daily-review-sidecar-prepare-manifests-v1")
V3_MIGRATION_V11 = (11, "daily-review-sidecar-spawn-attempt-requests-v1")
V3_MIGRATION_V12 = (
    12,
    "daily-review-sidecar-spawn-provider-outcomes-v1",
)
V3_MIGRATION_V13 = (
    13,
    "daily-review-sidecar-spawn-provider-reconciliations-v1",
)
V3_MIGRATION_V14 = (
    14,
    "daily-review-sidecar-child-job-bindings-v1",
)
V3_MIGRATION_V15 = (
    15,
    "daily-review-sidecar-prepare-task-binding-evidence-v1",
)

#: The exact complete ledger history a current-version store must show.
V3_LEDGER_HISTORY = (
    V3_MIGRATION_V1,
    V3_MIGRATION_V2,
    V3_MIGRATION_V3,
    V3_MIGRATION_V4,
    V3_MIGRATION_V5,
    V3_MIGRATION_V6,
    V3_MIGRATION_V7,
    V3_MIGRATION_V8,
    V3_MIGRATION_V9,
    V3_MIGRATION_V10,
    V3_MIGRATION_V11,
    V3_MIGRATION_V12,
    V3_MIGRATION_V13,
    V3_MIGRATION_V14,
    V3_MIGRATION_V15,
)

#: Tables introduced by each ledger version, in order. The v4 and v5
#: generations are capability markers only: each owns no table and
#: changes no DDL shape, so an exact v3 store already carries the full
#: v4/v5 table set.
V3_VERSION_TABLES: dict[int, frozenset[str]] = {
    1: frozenset(
        {
            "candidates",
            "candidate_events",
            "legacy_imports",
            "legacy_import_quarantine",
        }
    ),
    2: frozenset({"jobs"}),
    3: frozenset({"job_transition_events"}),
    4: frozenset(),
    5: frozenset(),
    6: frozenset({"job_due_selections"}),
    7: frozenset({"agent_acceptance_receipts"}),
    8: frozenset({"agent_publication_intents", "agent_publication_commits"}),
    9: frozenset(
        {"daily_review_sidecar_occurrences", "daily_review_sidecar_checkpoints"}
    ),
    10: frozenset({"daily_review_sidecar_prepare_manifests"}),
    11: frozenset({"daily_review_sidecar_spawn_attempt_requests"}),
    12: frozenset(
        {
            "daily_review_sidecar_spawn_provider_attempts",
            "daily_review_sidecar_spawn_provider_outcomes",
        }
    ),
    13: frozenset(
        {"daily_review_sidecar_spawn_provider_reconciliations"}
    ),
    14: frozenset({"daily_review_sidecar_child_job_bindings"}),
    15: frozenset({"daily_review_sidecar_prepare_task_binding_evidence"}),
}

#: The V3 store's own migration ledger table.
V3_LEDGER_TABLE = "v3_schema_migrations"

#: V2's migration ledger table — its presence inside a V3-marked file is
#: a mixed V2/V3 marker, not a generic table-name rule.
V2_LEDGER_TABLE = "schema_migrations"

#: Distinctively V2 tables used to describe a rejected V2-shaped file.
_V2_MARKER_TABLES = frozenset(
    {
        "schema_migrations",
        "markets",
        "strategies",
        "orders",
        "workflow_runs",
        "automation_runs",
    }
)

REQUIRED_TABLE_COLUMNS: dict[str, frozenset[str]] = {
    V3_LEDGER_TABLE: frozenset({"version", "name", "applied_at"}),
    "candidates": frozenset(
        {
            "candidate_id",
            "workflow_id",
            "candidate_key",
            "market_id",
            "event_id",
            "state",
            "terminal_reason_code",
            "terminal_reason_detail",
            "version",
            "strategy_id",
            "approval_fingerprint",
            "origin_kind",
            "created_at",
            "updated_at",
        }
    ),
    "candidate_events": frozenset(
        {
            "id",
            "schema_version",
            "candidate_id",
            "prior_state",
            "result_state",
            "prior_version",
            "result_version",
            "idempotency_key",
            "semantic_fingerprint",
            "input_fingerprint",
            "evidence_json",
            "occurred_at",
            "actor",
            "terminal_reason_code",
            "terminal_reason_detail",
            "strategy_id",
            "approval_fingerprint",
            "originating_job_id",
            "originating_attempt",
            "occurrence_id",
            "recorded_at",
        }
    ),
    "legacy_imports": frozenset(
        {
            "id",
            "source_ref",
            "source_hash",
            "status",
            "candidate_id",
            "snapshot_hash",
            "semantic_fingerprint",
            "record_json",
            "reason",
            "imported_at",
        }
    ),
    "legacy_import_quarantine": frozenset(
        {
            "id",
            "source_ref",
            "source_hash",
            "reason",
            "semantic_fingerprint",
            "record_json",
            "quarantined_at",
        }
    ),
    "jobs": frozenset(
        {
            "job_id",
            "job_type",
            "subject_type",
            "subject_id",
            "idempotency_key",
            "status",
            "scheduled_at",
            "deadline_at",
            "attempt_count",
            "max_attempts",
            "lease_owner",
            "claim_token",
            "lease_until",
            "input_ref",
            "input_hash",
            "output_ref",
            "output_hash",
            "error_class",
            "error_scope",
            "runtime_ref",
            "created_at",
            "started_at",
            "completed_at",
        }
    ),
    "job_transition_events": frozenset(
        {
            "id",
            "schema_version",
            "job_id",
            "sequence",
            "idempotency_key",
            "fingerprint",
            "prior_job_json",
            "command_json",
            "result_json",
            "prior_status",
            "result_status",
            "prior_attempt_count",
            "result_attempt_count",
            "recorded_at",
        }
    ),
    "job_due_selections": frozenset(
        {
            "id",
            "idempotency_key",
            "fingerprint",
            "request_json",
            "outcome",
            "event_id",
            "recorded_at",
        }
    ),
    "agent_acceptance_receipts": frozenset(
        {
            "receipt_id",
            "idempotency_key",
            "semantic_fingerprint",
            "task_id",
            "invocation_id",
            "schema_name",
            "schema_version",
            "schema_sha256",
            "checked_at",
            "recorded_at",
            "payload_json",
        }
    ),
    "agent_publication_intents": frozenset(
        {
            "publication_id",
            "idempotency_key",
            "semantic_fingerprint",
            "receipt_id",
            "receipt_fingerprint",
            "intent_schema_version",
            "selected_output_ref",
            "selected_output_sha256",
            "root_identity",
            "resolved_root",
            "root_device",
            "root_inode",
            "target_identity",
            "nonce",
            "prepared_at",
            "payload_json",
        }
    ),
    "agent_publication_commits": frozenset(
        {
            "publication_id",
            "commit_schema_version",
            "intent_fingerprint",
            "receipt_id",
            "receipt_fingerprint",
            "selected_output_ref",
            "selected_output_sha256",
            "root_identity",
            "target_identity",
            "target_bytes",
            "target_device",
            "target_inode",
            "committed_at",
            "payload_json",
        }
    ),
    "daily_review_sidecar_occurrences": frozenset(
        {
            "occurrence_id",
            "occurrence_schema_version",
            "parent_job_id",
            "parent_job_fingerprint",
            "registered_at",
        }
    ),
    "daily_review_sidecar_checkpoints": frozenset(
        {
            "checkpoint_id",
            "occurrence_id",
            "checkpoint_schema_version",
            "sequence",
            "phase",
            "kind",
            "idempotency_key",
            "operation_key",
            "semantic_fingerprint",
            "authorized_attempt_count",
            "occurred_at",
            "recorded_at",
            "predecessor_checkpoint_id",
            "predecessor_fingerprint",
            "evidence_json",
        }
    ),
    "daily_review_sidecar_prepare_manifests": frozenset(
        {
            "manifest_id",
            "occurrence_id",
            "manifest_schema_version",
            "producer_contract",
            "producer_contract_version",
            "parent_job_id",
            "parent_job_fingerprint",
            "intent_checkpoint_id",
            "intent_fingerprint",
            "intent_operation_key",
            "intent_idempotency_key",
            "manifest_fingerprint",
            "work_plan_id",
            "work_plan_sha256",
            "input_count",
            "work_item_count",
            "task_count",
            "output_expectation_count",
            "authorized_attempt_count",
            "accepted_at",
            "recorded_at",
            "payload_json",
        }
    ),
    "daily_review_sidecar_spawn_attempt_requests": frozenset(
        {
            "attempt_id",
            "idempotency_key",
            "receipt_schema_version",
            "state",
            "occurrence_id",
            "intent_checkpoint_id",
            "parent_job_id",
            "parent_job_fingerprint",
            "intent_fingerprint",
            "intent_operation_key",
            "intent_idempotency_key",
            "descriptor_contract_version",
            "descriptor_id",
            "descriptor_fingerprint",
            "descriptor_unit_count",
            "unit_ordinal",
            "work_item_ordinal",
            "task_ordinal",
            "unit_id",
            "unit_fingerprint",
            "work_item_id",
            "work_item_semantic_sha256",
            "task_id",
            "task_spec_sha256",
            "route_id",
            "route_fingerprint",
            "blind_packet_id",
            "blind_packet_sha256",
            "output_count",
            "authorized_attempt_count",
            "attempt_ordinal",
            "requested_at",
            "recorded_at",
            "payload_json",
        }
    ),
    "daily_review_sidecar_spawn_provider_attempts": frozenset(
        {
            "authorization_id",
            "provider_idempotency_key",
            "spawn_attempt_id",
            "attempt_schema_version",
            "provider_binding_fingerprint",
            "provider_id",
            "adapter_id",
            "occurrence_id",
            "intent_checkpoint_id",
            "parent_job_id",
            "parent_job_fingerprint",
            "intent_fingerprint",
            "descriptor_id",
            "descriptor_fingerprint",
            "unit_id",
            "unit_fingerprint",
            "unit_ordinal",
            "work_item_ordinal",
            "task_ordinal",
            "work_item_id",
            "task_id",
            "route_id",
            "blind_packet_id",
            "provider_request_id",
            "dispatch_at",
            "requested_at",
            "recorded_at",
            "payload_json",
        }
    ),
    "daily_review_sidecar_spawn_provider_outcomes": frozenset(
        {
            "outcome_id",
            "authorization_id",
            "outcome_schema_version",
            "state",
            "unknown_reason",
            "external_handle",
            "spawn_attempt_id",
            "spawn_attempt_fingerprint",
            "spawn_attempt_idempotency_key",
            "provider_idempotency_key",
            "provider_binding_fingerprint",
            "occurrence_id",
            "parent_job_id",
            "parent_job_fingerprint",
            "intent_checkpoint_id",
            "intent_fingerprint",
            "descriptor_id",
            "descriptor_fingerprint",
            "unit_id",
            "unit_fingerprint",
            "provider_request_id",
            "provider_request_fingerprint",
            "observed_at",
            "recorded_at",
            "payload_json",
        }
    ),
    "daily_review_sidecar_spawn_provider_reconciliations": frozenset(
        {
            "observation_id",
            "authorization_id",
            "original_outcome_id",
            "observation_schema_version",
            "state",
            "unknown_reason",
            "external_handle",
            "provider_idempotency_key",
            "spawn_attempt_id",
            "reconciliation_binding_fingerprint",
            "lookup_contract",
            "occurrence_id",
            "intent_checkpoint_id",
            "parent_job_id",
            "parent_job_fingerprint",
            "intent_fingerprint",
            "descriptor_id",
            "descriptor_fingerprint",
            "unit_id",
            "unit_fingerprint",
            "provider_request_id",
            "provider_observed_at",
            "recorded_at",
            "payload_json",
        }
    ),
    "daily_review_sidecar_child_job_bindings": frozenset(
        {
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
        }
    ),
    "daily_review_sidecar_prepare_task_binding_evidence": frozenset(
        {
            "evidence_id",
            "occurrence_id",
            "manifest_id",
            "evidence_schema_version",
            "intent_checkpoint_id",
            "intent_fingerprint",
            "work_plan_id",
            "work_plan_sha256",
            "manifest_fingerprint",
            "task_count",
            "evidence_fingerprint",
            "accepted_at",
            "recorded_at",
            "payload_json",
        }
    ),
}

#: Unique key shapes that the repository's concurrency and idempotency
#: guarantees rely on; validated on open so a mis-created store fails
#: closed instead of silently losing a uniqueness edge.
REQUIRED_UNIQUE_INDEXES: dict[str, tuple[tuple[str, ...], ...]] = {
    "candidates": (("workflow_id", "candidate_key"),),
    "candidate_events": (
        ("candidate_id", "idempotency_key"),
        ("candidate_id", "result_version"),
    ),
    "legacy_imports": (("source_ref",),),
    "jobs": (("idempotency_key",),),
    # The per-job sequence unique key is also the exact event lookup
    # edge; the per-job command key makes replay idempotent.
    "job_transition_events": (
        ("job_id", "sequence"),
        ("job_id", "idempotency_key"),
    ),
    # The selection key is globally unique on the selection surface and
    # one transition event can back at most one recorded selection.
    "job_due_selections": (
        ("idempotency_key",),
        ("event_id",),
    ),
    # The acceptance key is the replay edge; the semantic fingerprint
    # is deliberately not unique because distinct explicit keys may
    # intentionally record the same semantics.
    "agent_acceptance_receipts": (("idempotency_key",),),
    # The publication key is the replay edge; the canonical target
    # identity makes one target claimable by exactly one intent; the
    # (receipt_id, selected_output_ref) pair makes one accepted output
    # publishable to exactly one intent, so no second key can redirect
    # one accepted output to another target.
    "agent_publication_intents": (
        ("idempotency_key",),
        ("target_identity",),
        ("receipt_id", "selected_output_ref"),
    ),
    # One commit row per publication: the primary key alone is the
    # one-to-one edge; no second unique key is required or declared.
    "agent_publication_commits": (),
    # One occurrence per parent job and one parent job per occurrence;
    # the fixed chain edges make the sequence prefix, the phase/kind
    # boundary, and the command replay key each unique per occurrence.
    "daily_review_sidecar_occurrences": (("parent_job_id",),),
    "daily_review_sidecar_checkpoints": (
        ("occurrence_id", "sequence"),
        ("occurrence_id", "phase", "kind"),
        ("occurrence_id", "idempotency_key"),
    ),
    # One manifest fact per occurrence and one per bound intent; the
    # primary key alone anchors the content-addressed identity.
    "daily_review_sidecar_prepare_manifests": (
        ("occurrence_id",),
        ("intent_checkpoint_id",),
    ),
    # One evidence batch per occurrence, per manifest, and per
    # content-addressed fingerprint: the evidence generation commits
    # atomically with the first manifest acceptance and can never be
    # added to, replaced, or duplicated afterwards.
    "daily_review_sidecar_prepare_task_binding_evidence": (
        ("occurrence_id",),
        ("manifest_id",),
        ("evidence_fingerprint",),
    ),
    # The globally unique request idempotency key is the replay edge;
    # the per-intent unit id and unit ordinal pairs make one spawn
    # unit requestable exactly once under its intent. The request
    # attempt id primary key alone anchors the content-addressed
    # identity.
    "daily_review_sidecar_spawn_attempt_requests": (
        ("idempotency_key",),
        ("intent_checkpoint_id", "unit_id"),
        ("intent_checkpoint_id", "unit_ordinal"),
    ),
    # The globally unique provider idempotency key is the replay edge
    # and the one-provider-attempt-per-c4b1-request claim; the
    # authorization id primary key alone anchors the content-addressed
    # identity.
    "daily_review_sidecar_spawn_provider_attempts": (
        ("provider_idempotency_key",),
        ("spawn_attempt_id",),
    ),
    # One outcome row per provider authorization: the primary key
    # anchors the content-addressed identity and the unique
    # authorization binding is the at-most-one-outcome edge. The global
    # non-empty external-handle uniqueness lives in the partial unique
    # index below, not here.
    "daily_review_sidecar_spawn_provider_outcomes": (
        ("authorization_id",),
    ),
    # The reconciliation observation history is deliberately non-unique
    # on its authorization binding: multiple nonterminal unknown rows
    # are legitimate append-only history, and the one-terminal-rows and
    # cross-table handle rules are repository-transaction proofs. The
    # observation id primary key alone anchors the content-addressed
    # identity; the global non-null handle uniqueness lives in the
    # partial unique index below.
    "daily_review_sidecar_spawn_provider_reconciliations": (),
    # One binding per occurrence/unit and per unit ordinal, one child
    # job per binding, and one binding per globally derived spec
    # identity; the binding id primary key alone anchors row identity
    # (its derivation is frozen by the future writer PR).
    "daily_review_sidecar_child_job_bindings": (
        ("occurrence_id", "unit_id"),
        ("child_job_id",),
        ("occurrence_id", "unit_ordinal"),
        ("spec_id",),
    ),
}

#: Partial unique key shapes the durable uniqueness guarantees rely on.
#: A partial unique index covers only the rows matching its WHERE
#: clause, so it never satisfies a required full unique key above and
#: is validated separately: the provider-outcome family's global
#: external-handle uniqueness is exactly one partial unique index over
#: the non-null handle column.
REQUIRED_PARTIAL_UNIQUE_INDEXES: dict[str, tuple[tuple[str, ...], ...]] = {
    "daily_review_sidecar_spawn_provider_outcomes": (("external_handle",),),
    "daily_review_sidecar_spawn_provider_reconciliations": (
        ("external_handle",),
    ),
}

#: The exact predicate each required partial unique index must carry,
#: compared after case-folding and whitespace collapsing against the
#: index's stored SQL. A partial unique index is only as strong as its
#: WHERE clause: an index covering fewer rows — one constant handle, a
#: state-filtered subset — never enforces the required global non-null
#: uniqueness, so column shape plus the partial flag alone is not
#: identity. PRAGMA introspection exposes no predicate, so this one
#: edge reads the index's stored SQL text and matches the predicate
#: canonically, never the statement as a whole.
REQUIRED_PARTIAL_INDEX_PREDICATES: dict[
    str, dict[tuple[str, ...], str]
] = {
    "daily_review_sidecar_spawn_provider_outcomes": {
        ("external_handle",): "external_handle is not null",
    },
    "daily_review_sidecar_spawn_provider_reconciliations": {
        ("external_handle",): "external_handle is not null",
    },
}

#: Non-unique lookup indexes the declared schema requires. Validated by
#: exact column sequence through PRAGMA introspection, never by index
#: name: a dropped or reshaped lookup edge fails closed on reopen while
#: an identically-shaped index under any name still satisfies it.
REQUIRED_LOOKUP_INDEXES: dict[str, tuple[tuple[str, ...], ...]] = {
    "jobs": (
        ("subject_type", "subject_id"),
        ("status", "deadline_at"),
    ),
    "daily_review_sidecar_prepare_manifests": (("parent_job_id",),),
    "daily_review_sidecar_spawn_provider_attempts": (("occurrence_id",),),
    "daily_review_sidecar_spawn_provider_outcomes": (("occurrence_id",),),
    "daily_review_sidecar_spawn_provider_reconciliations": (
        ("authorization_id",),
        ("occurrence_id",),
    ),
    "daily_review_sidecar_child_job_bindings": (("occurrence_id",),),
}

#: Primary-key shapes that anchor row identity. A table rebuilt with the
#: exact columns and unique keys but without ``candidates.candidate_id``
#: identity (or log row ids) would silently permit duplicate truth, so
#: the exact single-column primary keys are validated on open.
REQUIRED_PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    V3_LEDGER_TABLE: ("version",),
    "candidates": ("candidate_id",),
    "candidate_events": ("id",),
    "legacy_imports": ("id",),
    "legacy_import_quarantine": ("id",),
    "jobs": ("job_id",),
    "job_transition_events": ("id",),
    "job_due_selections": ("id",),
    "agent_acceptance_receipts": ("receipt_id",),
    "agent_publication_intents": ("publication_id",),
    "agent_publication_commits": ("publication_id",),
    "daily_review_sidecar_occurrences": ("occurrence_id",),
    "daily_review_sidecar_checkpoints": ("checkpoint_id",),
    "daily_review_sidecar_prepare_manifests": ("manifest_id",),
    "daily_review_sidecar_prepare_task_binding_evidence": ("evidence_id",),
    "daily_review_sidecar_spawn_attempt_requests": ("attempt_id",),
    "daily_review_sidecar_spawn_provider_attempts": ("authorization_id",),
    "daily_review_sidecar_spawn_provider_outcomes": ("outcome_id",),
    "daily_review_sidecar_spawn_provider_reconciliations": (
        "observation_id",
    ),
    "daily_review_sidecar_child_job_bindings": ("binding_id",),
}

#: Foreign-key edges the repository's integrity guarantees rely on:
#: appended events and import audit rows must reference an existing
#: candidate row, and every persisted job transition event must
#: reference the job projection it advanced. A table rebuilt with the
#: exact columns and unique keys but without these references could
#: orphan authoritative lineage.
REQUIRED_FOREIGN_KEYS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "candidate_events": (("candidate_id", "candidates", "candidate_id"),),
    "legacy_imports": (("candidate_id", "candidates", "candidate_id"),),
    "job_transition_events": (("job_id", "jobs", "job_id"),),
    "job_due_selections": (("event_id", "job_transition_events", "id"),),
    # A publication intent must reference a committed C2a receipt and
    # a commit row must reference the intent it completes; neither
    # table carries a Candidate or Job reference.
    "agent_publication_intents": (
        ("receipt_id", "agent_acceptance_receipts", "receipt_id"),
    ),
    "agent_publication_commits": (
        ("publication_id", "agent_publication_intents", "publication_id"),
    ),
    # A sidecar occurrence registration must reference the persisted
    # parent job projection, and every checkpoint row must reference
    # the registration it extends.
    "daily_review_sidecar_occurrences": (
        ("parent_job_id", "jobs", "job_id"),
    ),
    "daily_review_sidecar_checkpoints": (
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
    ),
    # A prepare manifest must reference the registered sidecar
    # occurrence it belongs to and the checkpoint row of the exact
    # sequence-1 prepare intent it binds; the proof that the bound
    # checkpoint is that intent is a same-transaction domain
    # validation, not a SQL constraint.
    "daily_review_sidecar_prepare_manifests": (
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
        (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ),
    ),
    # A spawn-attempt request must reference the registered sidecar
    # occurrence it belongs to and the checkpoint row of the exact
    # sequence-3 SPAWN INTENT it binds; the proof that the bound
    # checkpoint is that intent is a same-transaction domain
    # validation, not a SQL constraint.
    "daily_review_sidecar_spawn_attempt_requests": (
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
        (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ),
    ),
    # A provider authorization must reference the registered sidecar
    # occurrence, the checkpoint row of the exact sequence-3 SPAWN
    # INTENT it binds, and the one durable c4b1 spawn-attempt request
    # row it consumes; each of those proofs that the bound row is the
    # exact predecessor is a same-transaction domain validation, not a
    # SQL constraint.
    "daily_review_sidecar_spawn_provider_attempts": (
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
        (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ),
        (
            "spawn_attempt_id",
            "daily_review_sidecar_spawn_attempt_requests",
            "attempt_id",
        ),
    ),
    # A provider outcome must reference the one immutable provider
    # authorization it evidences and the registered sidecar occurrence
    # it belongs to; every other predecessor binding is proven against
    # the referenced authorization row, never a second FK edge.
    "daily_review_sidecar_spawn_provider_outcomes": (
        (
            "authorization_id",
            "daily_review_sidecar_spawn_provider_attempts",
            "authorization_id",
        ),
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
    ),
    # A reconciliation observation must reference the exact c4b2
    # provider authorization it addresses and the one immutable c4b2
    # original outcome row it reconciles, plus the registered sidecar
    # occurrence it belongs to; every other embedded binding is proven
    # against those referenced rows in the repository transaction,
    # never a second FK edge.
    "daily_review_sidecar_spawn_provider_reconciliations": (
        (
            "authorization_id",
            "daily_review_sidecar_spawn_provider_attempts",
            "authorization_id",
        ),
        (
            "original_outcome_id",
            "daily_review_sidecar_spawn_provider_outcomes",
            "outcome_id",
        ),
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
    ),
    # A child-job binding must reference the registered sidecar
    # occurrence it belongs to, the checkpoint row of the exact
    # sequence-4 SPAWN COMPLETED completion it binds, and the persisted
    # child ``jobs`` projection it registered; the proofs that the
    # bound checkpoint is genuinely that completion row of the complete
    # valid chain and the parent lineage columns match the occurrence
    # are same-transaction domain validations of the future writer and
    # its strict decoder, not SQL constraints.
    "daily_review_sidecar_child_job_bindings": (
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
        (
            "source_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ),
        ("child_job_id", "jobs", "job_id"),
    ),
    # An evidence batch must reference the registered sidecar
    # occurrence it belongs to, the checkpoint row of the exact
    # sequence-1 prepare intent its manifest binds, and the exact
    # persisted manifest row it was committed atomically with; the
    # proofs that the bound manifest is that occurrence's one manifest
    # and the payload reconstructs are same-transaction domain
    # validations, not SQL constraints.
    "daily_review_sidecar_prepare_task_binding_evidence": (
        (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ),
        (
            "intent_checkpoint_id",
            "daily_review_sidecar_checkpoints",
            "checkpoint_id",
        ),
        (
            "manifest_id",
            "daily_review_sidecar_prepare_manifests",
            "manifest_id",
        ),
    ),
}


def _state_values() -> str:
    return ", ".join(f"'{state.value}'" for state in CandidateState)


def _enum_values(enum: type) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


def _job_ddl_statements() -> tuple[str, ...]:
    """The schema-v2 statements: one ``jobs`` projection table.

    Every column maps one ``DomainJob`` field; no JSON blob is the
    authority for identity, state, lease, deadline, counters, hashes,
    or classification. The CHECK constraints are the write-path half of
    the fail-closed guarantee (vocabularies, attempt bounds, lease and
    output pairing, per-status evidence shapes); reads revalidate the
    full immutable domain value through ``DomainJob`` construction.
    Only identity and bounded-lookup indexes are declared: job subject
    identity and status/deadline. No lane, priority, fairness, retry,
    capacity, provider, or scheduler policy is encoded.
    """
    statuses = _enum_values(JobStatus)
    subject_types = _enum_values(JobSubjectType)
    error_classes = _enum_values(ErrorClass)
    error_scopes = _enum_values(ErrorScope)
    return (
        f"""
        CREATE TABLE jobs (
          job_id TEXT PRIMARY KEY,
          job_type TEXT NOT NULL,
          subject_type TEXT NOT NULL CHECK (
            subject_type IN ({subject_types})
          ),
          subject_id TEXT NOT NULL,
          idempotency_key TEXT NOT NULL UNIQUE,
          status TEXT NOT NULL CHECK (status IN ({statuses})),
          scheduled_at TEXT NOT NULL,
          deadline_at TEXT NOT NULL,
          attempt_count INTEGER NOT NULL CHECK (
            typeof(attempt_count) = 'integer' AND attempt_count >= 0
          ),
          max_attempts INTEGER NOT NULL CHECK (
            typeof(max_attempts) = 'integer' AND max_attempts >= 1
          ),
          lease_owner TEXT,
          claim_token TEXT,
          lease_until TEXT,
          input_ref TEXT NOT NULL,
          input_hash TEXT NOT NULL,
          output_ref TEXT,
          output_hash TEXT,
          error_class TEXT CHECK (
            error_class IS NULL OR error_class IN ({error_classes})
          ),
          error_scope TEXT CHECK (
            error_scope IS NULL OR error_scope IN ({error_scopes})
          ),
          runtime_ref TEXT,
          created_at TEXT NOT NULL,
          started_at TEXT,
          completed_at TEXT,
          CHECK (attempt_count <= max_attempts),
          CHECK (
            (error_class IS NULL AND error_scope IS NULL)
            OR (error_class IS NOT NULL AND error_scope IS NOT NULL)
          ),
          CHECK (
            (lease_owner IS NULL AND claim_token IS NULL
               AND lease_until IS NULL)
            OR (lease_owner IS NOT NULL AND claim_token IS NOT NULL
               AND lease_until IS NOT NULL)
          ),
          CHECK ((output_ref IS NULL) = (output_hash IS NULL)),
          CHECK (
            (status = 'scheduled'
               AND lease_owner IS NULL AND started_at IS NULL
               AND completed_at IS NULL AND output_ref IS NULL
               AND error_class IS NULL)
            OR (status = 'claimed'
               AND lease_owner IS NOT NULL AND started_at IS NULL
               AND completed_at IS NULL AND output_ref IS NULL
               AND error_class IS NULL)
            OR (status = 'running'
               AND lease_owner IS NOT NULL AND started_at IS NOT NULL
               AND completed_at IS NULL AND output_ref IS NULL
               AND error_class IS NULL)
            OR (status = 'completed'
               AND lease_owner IS NULL AND completed_at IS NOT NULL
               AND output_ref IS NOT NULL AND error_class IS NULL)
            OR (status IN ('failed', 'expired')
               AND lease_owner IS NULL AND completed_at IS NOT NULL
               AND error_class IS NOT NULL)
          )
        )
        """,
        "CREATE INDEX idx_jobs_subject ON jobs(subject_type, subject_id)",
        "CREATE INDEX idx_jobs_status_deadline ON jobs(status, deadline_at)",
    )


def _job_transition_events_ddl_statements() -> tuple[str, ...]:
    """The schema-v3 statements: one append-only event ledger table.

    Every row freezes one applied transition: the positive event
    payload schema version, the job it advanced (foreign-keyed to the
    projection), the per-job sequence, the command idempotency key, the
    lowercase SHA-256 semantic fingerprint, the canonical complete
    prior-snapshot/command/result payload texts, the typed prior/result
    statuses and attempt counts, and the UTC recording timestamp. The
    two unique keys — per-job sequence and per-job command key — are
    respectively the exact event lookup edge and the replay idempotency
    edge. Payload content is validated strictly at read time by the C2
    codec, never normalized or repaired here.
    """
    statuses = _enum_values(JobStatus)
    return (
        f"""
        CREATE TABLE job_transition_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (
            typeof(schema_version) = 'integer' AND schema_version > 0
          ),
          job_id TEXT NOT NULL REFERENCES jobs(job_id),
          sequence INTEGER NOT NULL CHECK (
            typeof(sequence) = 'integer' AND sequence >= 1
          ),
          idempotency_key TEXT NOT NULL,
          fingerprint TEXT NOT NULL CHECK (
            length(fingerprint) = 64
            AND fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          prior_job_json TEXT NOT NULL,
          command_json TEXT NOT NULL,
          result_json TEXT NOT NULL,
          prior_status TEXT NOT NULL CHECK (
            prior_status IN ({statuses})
          ),
          result_status TEXT NOT NULL CHECK (
            result_status IN ({statuses})
          ),
          prior_attempt_count INTEGER NOT NULL CHECK (
            typeof(prior_attempt_count) = 'integer'
            AND prior_attempt_count >= 0
          ),
          result_attempt_count INTEGER NOT NULL CHECK (
            typeof(result_attempt_count) = 'integer'
            AND result_attempt_count >= 0
          ),
          recorded_at TEXT NOT NULL,
          UNIQUE (job_id, sequence),
          UNIQUE (job_id, idempotency_key)
        )
        """,
    )


def _job_due_selections_ddl_statements() -> tuple[str, ...]:
    """The schema-v6 statements: one append-only selection ledger table.

    Every row freezes one cross-row selection outcome: the globally
    unique selection idempotency key, the lowercase SHA-256 request
    fingerprint, the canonical complete request payload, the exact
    outcome, the unique nullable reference to the one transition event
    a non-empty outcome recorded, and the UTC recording timestamp. The
    CHECK constraints are the write-path half of the fail-closed
    guarantee: the outcome vocabulary and the exact outcome/reference
    pairing (``none`` references no event; ``claimed``/``expired``
    reference exactly one). Payload content is validated strictly at
    read time by the C3c codec, never normalized or repaired here.
    """
    return (
        """
        CREATE TABLE job_due_selections (
          id INTEGER PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          fingerprint TEXT NOT NULL CHECK (
            length(fingerprint) = 64
            AND fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          request_json TEXT NOT NULL,
          outcome TEXT NOT NULL CHECK (
            outcome IN ('none', 'claimed', 'expired')
          ),
          event_id INTEGER UNIQUE REFERENCES job_transition_events(id),
          recorded_at TEXT NOT NULL,
          CHECK (
            (outcome = 'none' AND event_id IS NULL)
            OR (outcome != 'none' AND event_id IS NOT NULL)
          )
        )
        """,
    )


def _agent_acceptance_receipts_ddl_statements() -> tuple[str, ...]:
    """The schema-v7 statements: one append-only receipt ledger table.

    Every row freezes one committed gateway acceptance: the opaque
    derived receipt id (exact primary key), the unique idempotency key
    that is the replay edge, the lowercase SHA-256 semantic
    fingerprint (not globally unique — distinct explicit keys may
    intentionally record the same semantics), the minimum lookup and
    audit columns, and the canonical complete payload text. The CHECK
    constraints are the write-path half of the fail-closed guarantee:
    strict lowercase digests and an exact positive integer schema
    version. Payload content is validated strictly at read time by the
    C2a codec, never normalized or repaired here. There is no foreign
    key to the Candidate or Job tables: the ledger is pre-cutover
    cognitive evidence, not domain state.
    """
    return (
        """
        CREATE TABLE agent_acceptance_receipts (
          receipt_id TEXT PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          semantic_fingerprint TEXT NOT NULL CHECK (
            length(semantic_fingerprint) = 64
            AND semantic_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          task_id TEXT NOT NULL,
          invocation_id TEXT NOT NULL,
          schema_name TEXT NOT NULL,
          schema_version INTEGER NOT NULL CHECK (
            typeof(schema_version) = 'integer' AND schema_version > 0
          ),
          schema_sha256 TEXT NOT NULL CHECK (
            length(schema_sha256) = 64
            AND schema_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          checked_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        """,
    )


def _agent_publications_ddl_statements() -> tuple[str, ...]:
    """The schema-v8 statements: the intent/commit publication pair.

    The intent ledger freezes one PREPARED immutable publication
    intent: the opaque derived publication id (exact primary key), the
    unique idempotency key that is the replay edge, the lowercase
    SHA-256 semantic fingerprint, the receipt binding (foreign-keyed
    to the C2a receipt ledger), the exact intent schema version, the
    selected output ref/hash, the case-folded canonical root identity,
    the exact resolved root binding plus the root directory's own
    filesystem identity (device and inode, stored as canonical
    bounded lowercase hex because Windows volume serials are unsigned
    64-bit values outside SQLite's signed INTEGER range — a same-path
    replacement directory can never complete another root's PREPARED
    intent), the globally unique canonical target identity, the 128-bit
    lowercase nonce, the exact UTC prepared time, and the canonical
    complete payload. The commit ledger is the append-only one-to-one
    completion row: publication state is derived by commit-row
    existence, never by an update that would overwrite PREPARED
    evidence. CHECK constraints are the write-path half of the
    fail-closed guarantee (exact versions, strict lowercase digests,
    nonnegative exact integers); payload content is revalidated
    strictly at read time by the C2b codec, never normalized or
    repaired here. Neither table references Candidate or Job.
    """
    return (
        """
        CREATE TABLE agent_publication_intents (
          publication_id TEXT PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          semantic_fingerprint TEXT NOT NULL CHECK (
            length(semantic_fingerprint) = 64
            AND semantic_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          receipt_id TEXT NOT NULL REFERENCES
            agent_acceptance_receipts(receipt_id),
          receipt_fingerprint TEXT NOT NULL CHECK (
            length(receipt_fingerprint) = 64
            AND receipt_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_schema_version INTEGER NOT NULL CHECK (
            typeof(intent_schema_version) = 'integer'
            AND intent_schema_version = 1
          ),
          selected_output_ref TEXT NOT NULL CHECK (
            length(selected_output_ref) > 0
            AND length(selected_output_ref) <= 256
          ),
          selected_output_sha256 TEXT NOT NULL CHECK (
            length(selected_output_sha256) = 64
            AND selected_output_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          root_identity TEXT NOT NULL,
          resolved_root TEXT NOT NULL,
          root_device TEXT NOT NULL CHECK (
            length(root_device) BETWEEN 1 AND 16
            AND root_device NOT GLOB '*[^0-9a-f]*'
          ),
          root_inode TEXT NOT NULL CHECK (
            length(root_inode) BETWEEN 1 AND 16
            AND root_inode NOT GLOB '*[^0-9a-f]*'
          ),
          target_identity TEXT NOT NULL UNIQUE,
          nonce TEXT NOT NULL CHECK (
            length(nonce) = 32
            AND nonce NOT GLOB '*[^0-9a-f]*'
          ),
          prepared_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          UNIQUE (receipt_id, selected_output_ref)
        )
        """,
        """
        CREATE TABLE agent_publication_commits (
          publication_id TEXT PRIMARY KEY REFERENCES
            agent_publication_intents(publication_id),
          commit_schema_version INTEGER NOT NULL CHECK (
            typeof(commit_schema_version) = 'integer'
            AND commit_schema_version = 1
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          receipt_id TEXT NOT NULL,
          receipt_fingerprint TEXT NOT NULL CHECK (
            length(receipt_fingerprint) = 64
            AND receipt_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          selected_output_ref TEXT NOT NULL CHECK (
            length(selected_output_ref) > 0
            AND length(selected_output_ref) <= 256
          ),
          selected_output_sha256 TEXT NOT NULL CHECK (
            length(selected_output_sha256) = 64
            AND selected_output_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          root_identity TEXT NOT NULL,
          target_identity TEXT NOT NULL,
          target_bytes INTEGER NOT NULL CHECK (
            typeof(target_bytes) = 'integer' AND target_bytes >= 0
          ),
          target_device TEXT NOT NULL CHECK (
            length(target_device) BETWEEN 1 AND 16
            AND target_device NOT GLOB '*[^0-9a-f]*'
          ),
          target_inode TEXT NOT NULL CHECK (
            length(target_inode) BETWEEN 1 AND 16
            AND target_inode NOT GLOB '*[^0-9a-f]*'
          ),
          committed_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        """,
    )


def _daily_review_sidecar_ddl_statements() -> tuple[str, ...]:
    """The schema-v9 statements: the sidecar occurrence/checkpoint pair.

    The registration table freezes one immutable occurrence row: the
    occurrence id (exact primary key), the exact occurrence schema
    version, the unique foreign-keyed parent job binding, the lowercase
    SHA-256 immutable parent-job fingerprint, and the UTC registration
    time. The checkpoint table is the append-only fixed sequence
    ledger: the opaque derived checkpoint id (exact primary key), the
    occurrence it extends (foreign-keyed to the registration), the
    exact checkpoint schema version, the phase/kind vocabularies, the
    1..8 sequence, the operation key, the lowercase SHA-256 semantic
    fingerprint, the positive authorized attempt count, the
    occurrence/recording times, the paired predecessor id/fingerprint
    link, and the canonical evidence JSON. The CHECK constraints are
    the write-path half of the fail-closed guarantee (exact versions,
    enums, positive/exact integers, paired predecessor fields, and
    lowercase digests); the fixed order, lineage, operation-key, and
    attempt rules are proven by domain reconstruction at read time,
    never normalized or repaired here.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_occurrences (
          occurrence_id TEXT PRIMARY KEY,
          occurrence_schema_version INTEGER NOT NULL CHECK (
            typeof(occurrence_schema_version) = 'integer'
            AND occurrence_schema_version = 1
          ),
          parent_job_id TEXT NOT NULL UNIQUE REFERENCES jobs(job_id),
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          registered_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE daily_review_sidecar_checkpoints (
          checkpoint_id TEXT PRIMARY KEY,
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          checkpoint_schema_version INTEGER NOT NULL CHECK (
            typeof(checkpoint_schema_version) = 'integer'
            AND checkpoint_schema_version = 1
          ),
          sequence INTEGER NOT NULL CHECK (
            typeof(sequence) = 'integer'
            AND sequence BETWEEN 1 AND 8
          ),
          phase TEXT NOT NULL CHECK (
            phase IN ('prepare', 'spawn', 'collect', 'finalize')
          ),
          kind TEXT NOT NULL CHECK (kind IN ('intent', 'completed')),
          idempotency_key TEXT NOT NULL,
          operation_key TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL CHECK (
            length(semantic_fingerprint) = 64
            AND semantic_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          authorized_attempt_count INTEGER NOT NULL CHECK (
            typeof(authorized_attempt_count) = 'integer'
            AND authorized_attempt_count >= 1
          ),
          occurred_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          predecessor_checkpoint_id TEXT,
          predecessor_fingerprint TEXT CHECK (
            predecessor_fingerprint IS NULL
            OR (
              length(predecessor_fingerprint) = 64
              AND predecessor_fingerprint NOT GLOB '*[^0-9a-f]*'
            )
          ),
          evidence_json TEXT NOT NULL,
          CHECK (
            (predecessor_checkpoint_id IS NULL
               AND predecessor_fingerprint IS NULL)
            OR (predecessor_checkpoint_id IS NOT NULL
               AND predecessor_fingerprint IS NOT NULL)
          ),
          CHECK (
            (sequence = 1 AND predecessor_checkpoint_id IS NULL)
            OR (sequence > 1 AND predecessor_checkpoint_id IS NOT NULL)
          ),
          UNIQUE (occurrence_id, sequence),
          UNIQUE (occurrence_id, phase, kind),
          UNIQUE (occurrence_id, idempotency_key)
        )
        """,
    )


def _sidecar_prepare_manifests_ddl_statements() -> tuple[str, ...]:
    """The schema-v10 statements: one immutable manifest table.

    Every row freezes exactly one accepted daily-review PREPARE
    manifest fact: the opaque derived manifest id (exact primary
    key), the unique occurrence binding (foreign-keyed to the sidecar
    registration), the unique foreign-keyed intent checkpoint binding,
    the exact manifest schema version, the closed producer contract
    and version, the deliberately redundant indexed lineage columns,
    the exact nonnegative counters, the positive authorized attempt
    count, the acceptance/recording times, and the canonical payload
    text that is the exact fingerprint preimage. The CHECK
    constraints are the write-path half of the fail-closed guarantee
    (exact versions and integers, strict lowercase digests); the
    write path computes every redundant column from the validated
    payload and the read path recomputes and compares each one, so
    domain reconstruction — not the constraint — is the final
    authority. The proof that the bound checkpoint is the exact
    sequence-1 prepare intent of that occurrence is a
    same-transaction domain validation, never a SQL constraint.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_prepare_manifests (
          manifest_id TEXT PRIMARY KEY,
          occurrence_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          manifest_schema_version INTEGER NOT NULL CHECK (
            typeof(manifest_schema_version) = 'integer'
            AND manifest_schema_version = 1
          ),
          producer_contract TEXT NOT NULL CHECK (
            producer_contract = 'daily_review.dual_judge.prepare'
          ),
          producer_contract_version INTEGER NOT NULL CHECK (
            typeof(producer_contract_version) = 'integer'
            AND producer_contract_version = 1
          ),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_checkpoint_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_operation_key TEXT NOT NULL,
          intent_idempotency_key TEXT NOT NULL,
          manifest_fingerprint TEXT NOT NULL CHECK (
            length(manifest_fingerprint) = 64
            AND manifest_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          work_plan_id TEXT NOT NULL,
          work_plan_sha256 TEXT NOT NULL CHECK (
            length(work_plan_sha256) = 64
            AND work_plan_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          input_count INTEGER NOT NULL CHECK (
            typeof(input_count) = 'integer' AND input_count >= 1
          ),
          work_item_count INTEGER NOT NULL CHECK (
            typeof(work_item_count) = 'integer' AND work_item_count >= 0
          ),
          task_count INTEGER NOT NULL CHECK (
            typeof(task_count) = 'integer' AND task_count >= 0
          ),
          output_expectation_count INTEGER NOT NULL CHECK (
            typeof(output_expectation_count) = 'integer'
            AND output_expectation_count >= 0
          ),
          authorized_attempt_count INTEGER NOT NULL CHECK (
            typeof(authorized_attempt_count) = 'integer'
            AND authorized_attempt_count >= 1
          ),
          accepted_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX idx_sidecar_prepare_manifests_parent_job
        ON daily_review_sidecar_prepare_manifests(parent_job_id)
        """,
    )


def _sidecar_spawn_attempt_requests_ddl_statements() -> tuple[str, ...]:
    """The schema-v11 statements: one immutable request table.

    Every row freezes exactly one durable one-unit ``REQUESTED``
    spawn-attempt request fact: the opaque derived attempt id (exact
    primary key), the globally unique idempotency key that is the
    replay edge, the exact receipt schema version, the state checked
    to ``requested``, the foreign-keyed occurrence and sequence-3
    intent bindings, the deliberately redundant indexed lineage
    columns (parent, intent, descriptor, selected unit, route,
    packet, counts, attempt, and times), and the canonical payload
    text that is the exact fingerprint preimage. The CHECK
    constraints are the write-path half of the fail-closed guarantee
    (exact versions, enums, positive/exact integers, lowercase
    digests, and the one-based ordinal inside the descriptor count);
    the write path computes every redundant column from the validated
    payload and the read path recomputes and compares each one, so
    domain reconstruction — not the constraint — is the final
    authority. There is intentionally no provider handle, child id,
    mutable status, update, delete, or outcome column.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_spawn_attempt_requests (
          attempt_id TEXT PRIMARY KEY,
          idempotency_key TEXT NOT NULL UNIQUE,
          receipt_schema_version INTEGER NOT NULL CHECK (
            typeof(receipt_schema_version) = 'integer'
            AND receipt_schema_version = 1
          ),
          state TEXT NOT NULL CHECK (state = 'requested'),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          intent_checkpoint_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_operation_key TEXT NOT NULL,
          intent_idempotency_key TEXT NOT NULL,
          descriptor_contract_version INTEGER NOT NULL CHECK (
            typeof(descriptor_contract_version) = 'integer'
            AND descriptor_contract_version = 1
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_unit_count INTEGER NOT NULL CHECK (
            typeof(descriptor_unit_count) = 'integer'
            AND descriptor_unit_count >= 0
          ),
          unit_ordinal INTEGER NOT NULL CHECK (
            typeof(unit_ordinal) = 'integer' AND unit_ordinal >= 1
          ),
          work_item_ordinal INTEGER NOT NULL CHECK (
            typeof(work_item_ordinal) = 'integer'
            AND work_item_ordinal >= 1
          ),
          task_ordinal INTEGER NOT NULL CHECK (
            typeof(task_ordinal) = 'integer' AND task_ordinal >= 1
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          work_item_id TEXT NOT NULL,
          work_item_semantic_sha256 TEXT NOT NULL CHECK (
            length(work_item_semantic_sha256) = 64
            AND work_item_semantic_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          task_id TEXT NOT NULL,
          task_spec_sha256 TEXT NOT NULL CHECK (
            length(task_spec_sha256) = 64
            AND task_spec_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          route_id TEXT NOT NULL,
          route_fingerprint TEXT NOT NULL CHECK (
            length(route_fingerprint) = 64
            AND route_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          blind_packet_id TEXT NOT NULL,
          blind_packet_sha256 TEXT NOT NULL CHECK (
            length(blind_packet_sha256) = 64
            AND blind_packet_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          output_count INTEGER NOT NULL CHECK (
            typeof(output_count) = 'integer' AND output_count >= 1
          ),
          authorized_attempt_count INTEGER NOT NULL CHECK (
            typeof(authorized_attempt_count) = 'integer'
            AND authorized_attempt_count >= 1
          ),
          attempt_ordinal INTEGER NOT NULL CHECK (
            typeof(attempt_ordinal) = 'integer' AND attempt_ordinal = 1
          ),
          requested_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          CHECK (unit_ordinal <= descriptor_unit_count),
          UNIQUE (intent_checkpoint_id, unit_id),
          UNIQUE (intent_checkpoint_id, unit_ordinal)
        )
        """,
    )


def _sidecar_spawn_provider_outcomes_ddl_statements() -> tuple[str, ...]:
    """The schema-v12 statements: the provider attempt/outcome pair.

    The authorization table freezes exactly one immutable pre-call
    authorization fact per provider attempt: the opaque derived
    authorization id (exact primary key), the globally unique provider
    idempotency key (the replay edge), the unique foreign-keyed c4b1
    spawn-attempt binding (the one-provider-attempt-per-request claim),
    the exact authorization schema version, the foreign-keyed occurrence
    and sequence-3 intent bindings, the deliberately redundant indexed
    binding columns (provider binding, parent, intent, descriptor,
    selected unit, route, packet, times), and the canonical payload
    text that is the exact fingerprint preimage. The outcome table
    freezes exactly one immutable evidence fact per authorization: the
    opaque derived outcome id (exact primary key), the unique
    foreign-keyed authorization binding (the at-most-one-outcome edge),
    the exact outcome schema version, the closed state and
    containment-reason vocabularies with the exact state/reason/handle
    pairing, the globally unique non-null external handle enforced by
    one partial unique index, the deliberately redundant indexed
    binding columns, and the canonical payload text. CHECK constraints
    are the write-path half of the fail-closed guarantee; the read path
    recomputes and compares every redundant column, so domain
    reconstruction — not the constraint — is the final authority.
    Neither table carries any mutable status, update, delete, retry, or
    reconciliation edge.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_spawn_provider_attempts (
          authorization_id TEXT PRIMARY KEY,
          provider_idempotency_key TEXT NOT NULL UNIQUE,
          spawn_attempt_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_spawn_attempt_requests(attempt_id),
          attempt_schema_version INTEGER NOT NULL CHECK (
            typeof(attempt_schema_version) = 'integer'
            AND attempt_schema_version = 1
          ),
          provider_binding_fingerprint TEXT NOT NULL CHECK (
            length(provider_binding_fingerprint) = 64
            AND provider_binding_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          provider_id TEXT NOT NULL CHECK (
            length(provider_id) > 0 AND length(provider_id) <= 256
          ),
          adapter_id TEXT NOT NULL CHECK (
            length(adapter_id) > 0 AND length(adapter_id) <= 256
          ),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          intent_checkpoint_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_ordinal INTEGER NOT NULL CHECK (
            typeof(unit_ordinal) = 'integer' AND unit_ordinal >= 1
          ),
          work_item_ordinal INTEGER NOT NULL CHECK (
            typeof(work_item_ordinal) = 'integer'
            AND work_item_ordinal >= 1
          ),
          task_ordinal INTEGER NOT NULL CHECK (
            typeof(task_ordinal) = 'integer' AND task_ordinal >= 1
          ),
          work_item_id TEXT NOT NULL,
          task_id TEXT NOT NULL,
          route_id TEXT NOT NULL,
          blind_packet_id TEXT NOT NULL,
          provider_request_id TEXT NOT NULL,
          dispatch_at TEXT NOT NULL,
          requested_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX idx_spawn_provider_attempts_occurrence
        ON daily_review_sidecar_spawn_provider_attempts(occurrence_id)
        """,
        """
        CREATE TABLE daily_review_sidecar_spawn_provider_outcomes (
          outcome_id TEXT PRIMARY KEY,
          authorization_id TEXT NOT NULL UNIQUE REFERENCES
            daily_review_sidecar_spawn_provider_attempts(authorization_id),
          outcome_schema_version INTEGER NOT NULL CHECK (
            typeof(outcome_schema_version) = 'integer'
            AND outcome_schema_version = 1
          ),
          state TEXT NOT NULL CHECK (
            state IN ('accepted', 'rejected', 'unknown')
          ),
          unknown_reason TEXT CHECK (
            unknown_reason IS NULL
            OR unknown_reason IN (
              'provider_unknown', 'provider_exception', 'provider_timeout',
              'provider_cancelled', 'provider_malformed',
              'restart_unresolved'
            )
          ),
          external_handle TEXT CHECK (
            external_handle IS NULL
            OR (
              length(external_handle) > 0
              AND length(external_handle) <= 256
            )
          ),
          spawn_attempt_id TEXT NOT NULL,
          spawn_attempt_fingerprint TEXT NOT NULL CHECK (
            length(spawn_attempt_fingerprint) = 64
            AND spawn_attempt_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          spawn_attempt_idempotency_key TEXT NOT NULL,
          provider_idempotency_key TEXT NOT NULL,
          provider_binding_fingerprint TEXT NOT NULL CHECK (
            length(provider_binding_fingerprint) = 64
            AND provider_binding_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_checkpoint_id TEXT NOT NULL,
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          provider_request_id TEXT NOT NULL,
          provider_request_fingerprint TEXT NOT NULL CHECK (
            length(provider_request_fingerprint) = 64
            AND provider_request_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          observed_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          CHECK (
            (state = 'accepted' AND external_handle IS NOT NULL
               AND unknown_reason IS NULL)
            OR (state = 'rejected' AND external_handle IS NULL
               AND unknown_reason IS NULL)
            OR (state = 'unknown' AND external_handle IS NULL
               AND unknown_reason IS NOT NULL)
          )
        )
        """,
        """
        CREATE UNIQUE INDEX
          idx_spawn_provider_outcomes_external_handle
        ON daily_review_sidecar_spawn_provider_outcomes(external_handle)
        WHERE external_handle IS NOT NULL
        """,
        """
        CREATE INDEX idx_spawn_provider_outcomes_occurrence
        ON daily_review_sidecar_spawn_provider_outcomes(occurrence_id)
        """,
    )


def _sidecar_spawn_provider_reconciliations_ddl_statements() -> (
    tuple[str, ...]
):
    """The schema-v13 statements: the reconciliation observation table.

    Every row freezes one immutable provider-neutral reconciliation
    observation of one c4b2 authorization and its one immutable original
    outcome: the opaque derived observation id (exact primary key), the
    foreign-keyed authorization and original-outcome bindings, the exact
    observation schema version, the closed state and containment-reason
    vocabularies with the exact state/reason/handle pairing, the
    globally unique non-null external handle enforced by one partial
    unique index, the deliberately redundant indexed binding columns
    (provider idempotency key, c4b1 attempt, reconciliation binding and
    lookup contract, occurrence, parent, intent, descriptor, selected
    unit, provider request, times), and the canonical payload text that
    is the exact fingerprint preimage. CHECK constraints are the
    write-path half of the fail-closed guarantee; the read path
    recomputes and compares every redundant column, and the one-terminal-
    observation and cross-table handle rules are repository-transaction
    proofs, so domain reconstruction — not the constraint — is the final
    authority. The table alters no c4b2 table and carries no mutable
    status, update, delete, retry, or repair edge.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_spawn_provider_reconciliations (
          observation_id TEXT PRIMARY KEY,
          authorization_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_spawn_provider_attempts(authorization_id),
          original_outcome_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_spawn_provider_outcomes(outcome_id),
          observation_schema_version INTEGER NOT NULL CHECK (
            typeof(observation_schema_version) = 'integer'
            AND observation_schema_version = 1
          ),
          state TEXT NOT NULL CHECK (
            state IN ('accepted', 'rejected', 'unknown')
          ),
          unknown_reason TEXT CHECK (
            unknown_reason IS NULL
            OR unknown_reason IN (
              'provider_unknown', 'provider_absent', 'provider_exception',
              'provider_timeout', 'provider_cancelled', 'provider_malformed'
            )
          ),
          external_handle TEXT CHECK (
            external_handle IS NULL
            OR (
              length(external_handle) > 0
              AND length(external_handle) <= 256
            )
          ),
          provider_idempotency_key TEXT NOT NULL,
          spawn_attempt_id TEXT NOT NULL,
          reconciliation_binding_fingerprint TEXT NOT NULL CHECK (
            length(reconciliation_binding_fingerprint) = 64
            AND reconciliation_binding_fingerprint
              NOT GLOB '*[^0-9a-f]*'
          ),
          lookup_contract TEXT NOT NULL CHECK (
            lookup_contract = 'provider_idempotency_key_v1'
          ),
          occurrence_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_occurrences(occurrence_id),
          intent_checkpoint_id TEXT NOT NULL,
          parent_job_id TEXT NOT NULL,
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_id TEXT NOT NULL,
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL,
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          provider_request_id TEXT NOT NULL,
          provider_observed_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          CHECK (
            (state = 'accepted' AND external_handle IS NOT NULL
               AND unknown_reason IS NULL)
            OR (state = 'rejected' AND external_handle IS NULL
               AND unknown_reason IS NULL)
            OR (state = 'unknown' AND external_handle IS NULL
               AND unknown_reason IS NOT NULL)
          )
        )
        """,
        """
        CREATE UNIQUE INDEX
          idx_spawn_provider_reconciliations_external_handle
        ON daily_review_sidecar_spawn_provider_reconciliations(
          external_handle
        )
        WHERE external_handle IS NOT NULL
        """,
        """
        CREATE INDEX idx_spawn_provider_reconciliations_authorization
        ON daily_review_sidecar_spawn_provider_reconciliations(
          authorization_id
        )
        """,
        """
        CREATE INDEX idx_spawn_provider_reconciliations_occurrence
        ON daily_review_sidecar_spawn_provider_reconciliations(
          occurrence_id
        )
        """,
    )


def _sidecar_child_job_bindings_ddl_statements() -> tuple[str, ...]:
    """The schema-v14 statements: the child-job binding table.

    Every row freezes one immutable per-unit child-job binding reserved
    for the future d2 registration contract: the opaque immutable
    binding id (exact primary key with an explicit NOT NULL plus
    exact-text nonempty CHECK fence, because SQLite otherwise permits
    NULL in a TEXT primary key; its derivation is frozen by the
    future writer PR, never here), the foreign-keyed occurrence, exact
    sequence-4 checkpoint and child ``jobs`` bindings, the redundant
    fenced sequence/phase/kind copies beside the checkpoint
    fingerprint, the parent lineage columns (proven against the
    occurrence row by the future strict decoder, never a second FK
    edge), the pinned descriptor/inventory/spec contract versions with
    their identities and lowercase SHA-256 fingerprints, the unit
    identity with its bounded one-based ordinal and fingerprint, the
    c4b3b proof identity/fingerprint, the accepted opaque external
    handle, the identical-on-every-row whole-batch source evidence
    (bounded unit count, canonical source payload bytes and digest), the
    complete chosen child job-envelope evidence (canonical envelope
    decision bytes and their fingerprint, the initial complete job
    snapshot bytes and fingerprint, the UTC scheduling instants, the
    positive max-attempt bound, the input ref/hash pair, the canonical
    input payload bytes and digest), and the registration time. The
    four unique keys are the per-occurrence unit and ordinal edges, the
    one-child-job edge, and the globally derived spec-identity edge.
    CHECK constraints are the write-path half of the fail-closed shape
    guarantee only: canonical encoding, byte digests, the genuine
    sequence-4 source row, the accepted-handle-inside-input-payload
    correlation, and cross-row batch completeness are future strict
    decoder proofs. The table owns no writer, reader, or repository
    seam in this generation, alters no earlier table, and carries no
    mutable status, update, delete, retry, or repair edge.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_child_job_bindings (
          binding_id TEXT NOT NULL PRIMARY KEY CHECK (
            typeof(binding_id) = 'text' AND binding_id <> ''
          ),
          binding_schema_version INTEGER NOT NULL CHECK (
            typeof(binding_schema_version) = 'integer'
            AND binding_schema_version = 1
          ),
          occurrence_id TEXT NOT NULL CHECK (
            typeof(occurrence_id) = 'text' AND occurrence_id <> ''
          ) REFERENCES daily_review_sidecar_occurrences(occurrence_id),
          source_checkpoint_id TEXT NOT NULL CHECK (
            typeof(source_checkpoint_id) = 'text'
            AND source_checkpoint_id <> ''
          ) REFERENCES daily_review_sidecar_checkpoints(checkpoint_id),
          source_checkpoint_sequence INTEGER NOT NULL CHECK (
            typeof(source_checkpoint_sequence) = 'integer'
            AND source_checkpoint_sequence = 4
          ),
          source_checkpoint_phase TEXT NOT NULL CHECK (
            source_checkpoint_phase = 'spawn'
          ),
          source_checkpoint_kind TEXT NOT NULL CHECK (
            source_checkpoint_kind = 'completed'
          ),
          source_checkpoint_fingerprint TEXT NOT NULL CHECK (
            length(source_checkpoint_fingerprint) = 64
            AND source_checkpoint_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          child_job_id TEXT NOT NULL CHECK (
            typeof(child_job_id) = 'text' AND child_job_id <> ''
          ) REFERENCES jobs(job_id),
          parent_job_id TEXT NOT NULL CHECK (
            typeof(parent_job_id) = 'text' AND parent_job_id <> ''
          ),
          parent_job_fingerprint TEXT NOT NULL CHECK (
            length(parent_job_fingerprint) = 64
            AND parent_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          descriptor_contract_version INTEGER NOT NULL CHECK (
            typeof(descriptor_contract_version) = 'integer'
            AND descriptor_contract_version = 1
          ),
          descriptor_id TEXT NOT NULL CHECK (
            typeof(descriptor_id) = 'text' AND descriptor_id <> ''
          ),
          descriptor_fingerprint TEXT NOT NULL CHECK (
            length(descriptor_fingerprint) = 64
            AND descriptor_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          inventory_contract_version INTEGER NOT NULL CHECK (
            typeof(inventory_contract_version) = 'integer'
            AND inventory_contract_version = 1
          ),
          inventory_id TEXT NOT NULL CHECK (
            typeof(inventory_id) = 'text' AND inventory_id <> ''
          ),
          inventory_fingerprint TEXT NOT NULL CHECK (
            length(inventory_fingerprint) = 64
            AND inventory_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          spec_contract_version INTEGER NOT NULL CHECK (
            typeof(spec_contract_version) = 'integer'
            AND spec_contract_version = 1
          ),
          spec_id TEXT NOT NULL CHECK (
            typeof(spec_id) = 'text' AND spec_id <> ''
          ),
          spec_fingerprint TEXT NOT NULL CHECK (
            length(spec_fingerprint) = 64
            AND spec_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          unit_id TEXT NOT NULL CHECK (
            typeof(unit_id) = 'text' AND unit_id <> ''
          ),
          unit_ordinal INTEGER NOT NULL CHECK (
            typeof(unit_ordinal) = 'integer'
            AND unit_ordinal BETWEEN 1 AND 64
          ),
          unit_fingerprint TEXT NOT NULL CHECK (
            length(unit_fingerprint) = 64
            AND unit_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          proof_id TEXT NOT NULL CHECK (
            typeof(proof_id) = 'text' AND proof_id <> ''
          ),
          proof_fingerprint TEXT NOT NULL CHECK (
            length(proof_fingerprint) = 64
            AND proof_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          accepted_external_handle TEXT NOT NULL CHECK (
            typeof(accepted_external_handle) = 'text'
            AND accepted_external_handle <> ''
          ),
          batch_unit_count INTEGER NOT NULL CHECK (
            typeof(batch_unit_count) = 'integer'
            AND batch_unit_count BETWEEN 1 AND 64
          ),
          source_payload BLOB NOT NULL CHECK (
            typeof(source_payload) = 'blob' AND length(source_payload) > 0
          ),
          source_payload_sha256 TEXT NOT NULL CHECK (
            length(source_payload_sha256) = 64
            AND source_payload_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          envelope_payload BLOB NOT NULL CHECK (
            typeof(envelope_payload) = 'blob' AND length(envelope_payload) > 0
          ),
          envelope_fingerprint TEXT NOT NULL CHECK (
            length(envelope_fingerprint) = 64
            AND envelope_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          child_job_snapshot BLOB NOT NULL CHECK (
            typeof(child_job_snapshot) = 'blob'
            AND length(child_job_snapshot) > 0
          ),
          child_job_fingerprint TEXT NOT NULL CHECK (
            length(child_job_fingerprint) = 64
            AND child_job_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          child_created_at TEXT NOT NULL,
          child_scheduled_at TEXT NOT NULL,
          child_deadline_at TEXT NOT NULL,
          child_max_attempts INTEGER NOT NULL CHECK (
            typeof(child_max_attempts) = 'integer'
            AND child_max_attempts >= 1
          ),
          child_input_ref TEXT NOT NULL CHECK (
            typeof(child_input_ref) = 'text' AND child_input_ref <> ''
          ),
          child_input_hash TEXT NOT NULL CHECK (
            length(child_input_hash) = 64
            AND child_input_hash NOT GLOB '*[^0-9a-f]*'
          ),
          child_input_payload BLOB NOT NULL CHECK (
            typeof(child_input_payload) = 'blob'
            AND length(child_input_payload) > 0
          ),
          child_input_payload_sha256 TEXT NOT NULL CHECK (
            length(child_input_payload_sha256) = 64
            AND child_input_payload_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          registered_at TEXT NOT NULL,
          UNIQUE (occurrence_id, unit_id),
          UNIQUE (child_job_id),
          UNIQUE (occurrence_id, unit_ordinal),
          UNIQUE (spec_id)
        )
        """,
        """
        CREATE INDEX idx_child_job_bindings_occurrence
        ON daily_review_sidecar_child_job_bindings(occurrence_id)
        """,
    )


def _sidecar_prepare_task_binding_evidence_ddl_statements() -> tuple[str, ...]:
    """The schema-v15 statements: the source-bound evidence table.

    Every row freezes exactly one immutable versioned source-bound
    task-binding evidence batch committed atomically with the first
    acceptance of one exact daily-review PREPARE manifest: the opaque
    derived evidence id (exact primary key), the unique foreign-keyed
    occurrence and exact manifest bindings, the exact evidence schema
    version, the unique foreign-keyed sequence-1 intent binding, the
    redundant indexed lineage columns (intent fingerprint, work-plan
    id/digest, manifest fingerprint, task count), the globally unique
    content-addressed batch fingerprint, the acceptance/recording
    times, and the canonical payload text that is the exact batch
    fingerprint preimage. The CHECK constraints are the write-path
    half of the fail-closed guarantee; the read path recomputes and
    compares every redundant column and the entire semantic batch
    through the strict codec, so domain reconstruction — not the
    constraint — is the final authority. A manifest accepted by the
    pre-evidence C1 path carries no evidence row in this or any later
    generation: the migration is additive and creates no evidence rows
    for old manifests, and no backfill path exists.
    """
    return (
        """
        CREATE TABLE daily_review_sidecar_prepare_task_binding_evidence (
          evidence_id TEXT NOT NULL PRIMARY KEY CHECK (
            typeof(evidence_id) = 'text' AND evidence_id <> ''
          ),
          occurrence_id TEXT NOT NULL CHECK (
            typeof(occurrence_id) = 'text' AND occurrence_id <> ''
          ) REFERENCES daily_review_sidecar_occurrences(occurrence_id),
          manifest_id TEXT NOT NULL CHECK (
            typeof(manifest_id) = 'text' AND manifest_id <> ''
          ) REFERENCES daily_review_sidecar_prepare_manifests(manifest_id),
          evidence_schema_version INTEGER NOT NULL CHECK (
            typeof(evidence_schema_version) = 'integer'
            AND evidence_schema_version = 1
          ),
          intent_checkpoint_id TEXT NOT NULL REFERENCES
            daily_review_sidecar_checkpoints(checkpoint_id),
          intent_fingerprint TEXT NOT NULL CHECK (
            length(intent_fingerprint) = 64
            AND intent_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          work_plan_id TEXT NOT NULL CHECK (
            typeof(work_plan_id) = 'text' AND work_plan_id <> ''
          ),
          work_plan_sha256 TEXT NOT NULL CHECK (
            length(work_plan_sha256) = 64
            AND work_plan_sha256 NOT GLOB '*[^0-9a-f]*'
          ),
          manifest_fingerprint TEXT NOT NULL CHECK (
            length(manifest_fingerprint) = 64
            AND manifest_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          task_count INTEGER NOT NULL CHECK (
            typeof(task_count) = 'integer' AND task_count >= 0
          ),
          evidence_fingerprint TEXT NOT NULL CHECK (
            length(evidence_fingerprint) = 64
            AND evidence_fingerprint NOT GLOB '*[^0-9a-f]*'
          ),
          accepted_at TEXT NOT NULL,
          recorded_at TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          UNIQUE (occurrence_id),
          UNIQUE (manifest_id),
          UNIQUE (evidence_fingerprint)
        )
        """,
        """
        CREATE INDEX idx_sidecar_prepare_task_binding_evidence_manifest
        ON daily_review_sidecar_prepare_task_binding_evidence(manifest_id)
        """,
    )


def _ddl_statements() -> tuple[str, ...]:
    states = _state_values()
    return (
        f"""
        CREATE TABLE {V3_LEDGER_TABLE} (
          version INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE candidates (
          candidate_id TEXT PRIMARY KEY,
          workflow_id TEXT NOT NULL,
          candidate_key TEXT NOT NULL,
          market_id TEXT NOT NULL,
          event_id TEXT,
          state TEXT NOT NULL CHECK (state IN ({states})),
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          version INTEGER NOT NULL CHECK (version >= 0),
          strategy_id TEXT,
          approval_fingerprint TEXT,
          origin_kind TEXT NOT NULL CHECK (
            origin_kind IN ('native', 'legacy_import')
          ),
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE (workflow_id, candidate_key)
        )
        """,
        "CREATE INDEX idx_candidates_market ON candidates(market_id)",
        f"""
        CREATE TABLE candidate_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL CHECK (schema_version > 0),
          candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id),
          prior_state TEXT NOT NULL CHECK (prior_state IN ({states})),
          result_state TEXT NOT NULL CHECK (result_state IN ({states})),
          prior_version INTEGER NOT NULL CHECK (prior_version >= 0),
          result_version INTEGER NOT NULL,
          idempotency_key TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          input_fingerprint TEXT NOT NULL,
          evidence_json TEXT NOT NULL,
          occurred_at TEXT NOT NULL,
          actor TEXT NOT NULL,
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          strategy_id TEXT,
          approval_fingerprint TEXT,
          originating_job_id TEXT,
          originating_attempt INTEGER,
          occurrence_id TEXT,
          recorded_at TEXT NOT NULL,
          UNIQUE (candidate_id, idempotency_key),
          UNIQUE (candidate_id, result_version),
          CHECK (result_version = prior_version + 1)
        )
        """,
        """
        CREATE INDEX idx_candidate_events_candidate
        ON candidate_events(candidate_id, result_version)
        """,
        """
        CREATE TABLE legacy_imports (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL UNIQUE,
          source_hash TEXT NOT NULL,
          status TEXT NOT NULL CHECK (
            status IN ('linked', 'legacy_unresolved')
          ),
          candidate_id TEXT REFERENCES candidates(candidate_id),
          snapshot_hash TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          record_json TEXT NOT NULL,
          reason TEXT,
          imported_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX idx_legacy_imports_candidate
        ON legacy_imports(candidate_id)
        """,
        """
        CREATE TABLE legacy_import_quarantine (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL,
          source_hash TEXT NOT NULL,
          reason TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          record_json TEXT NOT NULL,
          quarantined_at TEXT NOT NULL
        )
        """,
        *_job_ddl_statements(),
        *_job_transition_events_ddl_statements(),
        *_job_due_selections_ddl_statements(),
        *_agent_acceptance_receipts_ddl_statements(),
        *_agent_publications_ddl_statements(),
        *_daily_review_sidecar_ddl_statements(),
        *_sidecar_prepare_manifests_ddl_statements(),
        *_sidecar_spawn_attempt_requests_ddl_statements(),
        *_sidecar_spawn_provider_outcomes_ddl_statements(),
        *_sidecar_spawn_provider_reconciliations_ddl_statements(),
        *_sidecar_child_job_bindings_ddl_statements(),
        *_sidecar_prepare_task_binding_evidence_ddl_statements(),
    )


_DDL = _ddl_statements()

_ALL_TABLES = frozenset(REQUIRED_TABLE_COLUMNS)


def initialize_store(conn: sqlite3.Connection) -> None:
    """Create the cumulative V3 store schema, ledger, and marker.

    A fresh store initializes every generation through the current
    version — candidate tables, the ``jobs`` table, the
    ``job_transition_events`` and ``job_due_selections`` ledgers, the
    ``agent_acceptance_receipts`` ledger, the ``agent_publication_intents``
    and ``agent_publication_commits`` pair, the
    ``daily_review_sidecar_occurrences`` and
    ``daily_review_sidecar_checkpoints`` pair, the
    ``daily_review_sidecar_prepare_manifests`` table, the
    ``daily_review_sidecar_spawn_attempt_requests`` table, the
    ``daily_review_sidecar_spawn_provider_attempts`` and
    ``daily_review_sidecar_spawn_provider_outcomes`` pair, the
    ``daily_review_sidecar_spawn_provider_reconciliations`` table, the
    ``daily_review_sidecar_child_job_bindings`` table, and
    one ledger row per applied migration — inside one transaction.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _existing_tables(conn):
            # Another initializer won the race; validate what exists
            # instead of writing a second schema generation.
            conn.execute("ROLLBACK")
            validate_existing_store(conn)
            return
        conn.execute(f"PRAGMA application_id = {V3_APPLICATION_ID}")
        for statement in _DDL:
            conn.execute(statement)
        applied_at = format_utc(datetime.now(UTC))
        for version, name in V3_LEDGER_HISTORY:
            conn.execute(
                f"INSERT INTO {V3_LEDGER_TABLE}(version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (version, name, applied_at),
            )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def upgrade_store(conn: sqlite3.Connection) -> None:
    """Bring an exact older V3 store up to the current schema.

    Each registered generation upgrade runs as its own exact
    ``BEGIN IMMEDIATE`` transaction with the DDL and its ledger row
    committing together, so an exact v1 store walks v1 -> v2 -> v3 ->
    v4 -> v5 -> v6 -> v7 -> v8 -> v9 -> v10 -> v11 -> v12 -> v13 ->
    v14, an exact v2 store upgrades straight through to v14, an exact
    v3 store gains the v4/v5 capability-marker ledger rows and the v6
    through v14 ledgers, an exact v4 store gains v5 through v14, an
    exact v5 store gains v6 through v14, an exact v6 store gains the
    v7 through v14 ledgers, an exact v7 store gains the v8 publication
    pair and the v9 through v14 sidecar generations, an exact v8 store
    gains the v9 daily-review sidecar pair and the v10 through v14
    tables, an exact v9 store gains the v10 prepare-manifest table and
    the v11 through v14 tables, an exact v10 store gains the v11
    spawn-attempt-request table and the v12 through v14 tables, an
    exact v11 store gains the v12 provider pair and the v13/v14
    tables, an exact v12 store gains the v13 reconciliation
    observation table and the v14 child-binding table, and an exact
    v13 store gains only the v14 child-job binding table; existing
    candidate, event, import, job, receipt, publication, and sidecar
    rows are preserved byte-for-byte. Before any
    lower migration writes, the ledger prefix is preflighted against
    every later registered generation's tables: a store already
    carrying a table its ledger has not reached is rejected with the
    ledger and file unchanged (the v4 and v5 generations own no table,
    so their upgrades write the ledger row only). An exact
    current-version store validates
    as a no-op. Anything else — missing, gapped, duplicated, unknown,
    or newer ledger history, a partial generation shape, or a
    V2/foreign/mixed marker — fails closed; migration never repairs an
    ambiguous file by guessing.
    """
    tables = _existing_tables(conn)
    _validate_identity_markers(conn, tables)
    if V3_LEDGER_TABLE not in tables:
        raise V3StoreIdentityError(
            f"V3 store is missing required table {V3_LEDGER_TABLE!r}",
            reason="malformed_schema",
        )
    recorded = _ledger_rows(conn)
    if recorded == [V3_MIGRATION_V1]:
        _upgrade_v1_to_v2(conn)
        recorded = _ledger_rows(conn)
    if recorded == [V3_MIGRATION_V1, V3_MIGRATION_V2]:
        _upgrade_v2_to_v3(conn)
        recorded = _ledger_rows(conn)
    if recorded == [V3_MIGRATION_V1, V3_MIGRATION_V2, V3_MIGRATION_V3]:
        _upgrade_v3_to_v4(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
    ]:
        _upgrade_v4_to_v5(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
    ]:
        _upgrade_v5_to_v6(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
    ]:
        _upgrade_v6_to_v7(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
    ]:
        _upgrade_v7_to_v8(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
    ]:
        _upgrade_v8_to_v9(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
        V3_MIGRATION_V9,
    ]:
        _upgrade_v9_to_v10(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
        V3_MIGRATION_V9,
        V3_MIGRATION_V10,
    ]:
        _upgrade_v10_to_v11(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
        V3_MIGRATION_V9,
        V3_MIGRATION_V10,
        V3_MIGRATION_V11,
    ]:
        _upgrade_v11_to_v12(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
        V3_MIGRATION_V9,
        V3_MIGRATION_V10,
        V3_MIGRATION_V11,
        V3_MIGRATION_V12,
    ]:
        _upgrade_v12_to_v13(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
        V3_MIGRATION_V9,
        V3_MIGRATION_V10,
        V3_MIGRATION_V11,
        V3_MIGRATION_V12,
        V3_MIGRATION_V13,
    ]:
        _upgrade_v13_to_v14(conn)
        recorded = _ledger_rows(conn)
    if recorded == [
        V3_MIGRATION_V1,
        V3_MIGRATION_V2,
        V3_MIGRATION_V3,
        V3_MIGRATION_V4,
        V3_MIGRATION_V5,
        V3_MIGRATION_V6,
        V3_MIGRATION_V7,
        V3_MIGRATION_V8,
        V3_MIGRATION_V9,
        V3_MIGRATION_V10,
        V3_MIGRATION_V11,
        V3_MIGRATION_V12,
        V3_MIGRATION_V13,
        V3_MIGRATION_V14,
    ]:
        _upgrade_v14_to_v15(conn)
    # Whether migrations ran or the ledger was already current, only
    # an exact current-version store may remain standing.
    validate_existing_store(conn)


def _upgrade_v1_to_v2(conn: sqlite3.Connection) -> None:
    _apply_registered_migration(
        conn,
        prior_history=(V3_MIGRATION_V1,),
        validate_prior=_validate_v1_identity,
        ddl=_job_ddl_statements(),
        ledger_row=V3_MIGRATION_V2,
    )


def _upgrade_v2_to_v3(conn: sqlite3.Connection) -> None:
    _apply_registered_migration(
        conn,
        prior_history=(V3_MIGRATION_V1, V3_MIGRATION_V2),
        validate_prior=_validate_v2_identity,
        ddl=_job_transition_events_ddl_statements(),
        ledger_row=V3_MIGRATION_V3,
    )


def _upgrade_v3_to_v4(conn: sqlite3.Connection) -> None:
    # The capability-marker generation: no DDL, only the ledger row,
    # committed atomically exactly like every table-owning generation.
    _apply_registered_migration(
        conn,
        prior_history=(V3_MIGRATION_V1, V3_MIGRATION_V2, V3_MIGRATION_V3),
        validate_prior=_validate_v3_identity,
        ddl=(),
        ledger_row=V3_MIGRATION_V4,
    )


def _upgrade_v4_to_v5(conn: sqlite3.Connection) -> None:
    # The reclaim capability-marker generation: like v4, no DDL, only
    # the ledger row, committed atomically exactly like every
    # table-owning generation.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
        ),
        validate_prior=_validate_v4_identity,
        ddl=(),
        ledger_row=V3_MIGRATION_V5,
    )


def _upgrade_v5_to_v6(conn: sqlite3.Connection) -> None:
    # The V3-02C3c selection-ledger generation: one new append-only
    # table and the ledger row, committed atomically together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
        ),
        validate_prior=_validate_v5_identity,
        ddl=_job_due_selections_ddl_statements(),
        ledger_row=V3_MIGRATION_V6,
    )


def _upgrade_v6_to_v7(conn: sqlite3.Connection) -> None:
    # The V3-03C2a acceptance-receipt generation: one new append-only
    # table and the ledger row, committed atomically together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
        ),
        validate_prior=_validate_v6_identity,
        ddl=_agent_acceptance_receipts_ddl_statements(),
        ledger_row=V3_MIGRATION_V7,
    )


def _upgrade_v7_to_v8(conn: sqlite3.Connection) -> None:
    # The V3-03C2b immutable-publication generation: the two new
    # append-only tables and the ledger row, committed atomically
    # together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
        ),
        validate_prior=_validate_v7_identity,
        ddl=_agent_publications_ddl_statements(),
        ledger_row=V3_MIGRATION_V8,
    )


def _upgrade_v8_to_v9(conn: sqlite3.Connection) -> None:
    # The V3-04V1 daily-review sidecar generation: the two new tables
    # and the ledger row, committed atomically together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
        ),
        validate_prior=_validate_v8_identity,
        ddl=_daily_review_sidecar_ddl_statements(),
        ledger_row=V3_MIGRATION_V9,
    )


def _upgrade_v9_to_v10(conn: sqlite3.Connection) -> None:
    # The V3-04V3c1 prepare-manifest generation: the one new table
    # and the ledger row, committed atomically together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
            V3_MIGRATION_V9,
        ),
        validate_prior=_validate_v9_identity,
        ddl=_sidecar_prepare_manifests_ddl_statements(),
        ledger_row=V3_MIGRATION_V10,
    )


def _upgrade_v10_to_v11(conn: sqlite3.Connection) -> None:
    # The V3-04V3c4b1 spawn-attempt-request generation: the one new
    # table and the ledger row, committed atomically together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
            V3_MIGRATION_V9,
            V3_MIGRATION_V10,
        ),
        validate_prior=_validate_v10_identity,
        ddl=_sidecar_spawn_attempt_requests_ddl_statements(),
        ledger_row=V3_MIGRATION_V11,
    )


def _upgrade_v11_to_v12(conn: sqlite3.Connection) -> None:
    # The V3-04V3c4b2 provider attempt/outcome generation: the two new
    # tables and the ledger row, committed atomically together.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
            V3_MIGRATION_V9,
            V3_MIGRATION_V10,
            V3_MIGRATION_V11,
        ),
        validate_prior=_validate_v11_identity,
        ddl=_sidecar_spawn_provider_outcomes_ddl_statements(),
        ledger_row=V3_MIGRATION_V12,
    )


def _upgrade_v12_to_v13(conn: sqlite3.Connection) -> None:
    # The V3-04V3c4b3a reconciliation observation generation: the one
    # new isolated table and the ledger row, committed atomically
    # together. It does not alter either c4b2 table.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
            V3_MIGRATION_V9,
            V3_MIGRATION_V10,
            V3_MIGRATION_V11,
            V3_MIGRATION_V12,
        ),
        validate_prior=_validate_v12_identity,
        ddl=_sidecar_spawn_provider_reconciliations_ddl_statements(),
        ledger_row=V3_MIGRATION_V13,
    )


def _upgrade_v13_to_v14(conn: sqlite3.Connection) -> None:
    # The V3-04V3d3a child-job binding generation: the one new
    # isolated table and the ledger row, committed atomically
    # together. It owns no writer, reader, or repository seam, and it
    # does not alter any earlier table.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
            V3_MIGRATION_V9,
            V3_MIGRATION_V10,
            V3_MIGRATION_V11,
            V3_MIGRATION_V12,
            V3_MIGRATION_V13,
        ),
        validate_prior=_validate_v13_identity,
        ddl=_sidecar_child_job_bindings_ddl_statements(),
        ledger_row=V3_MIGRATION_V14,
    )


def _upgrade_v14_to_v15(conn: sqlite3.Connection) -> None:
    # The V3-04V3d4c5b source-bound task-binding evidence generation:
    # the one new isolated table and the ledger row, committed
    # atomically together. The migration is purely additive — it
    # creates no evidence row for any existing manifest and alters no
    # earlier table — and an exact v13 store reaches it only through
    # the unchanged v14 step above.
    _apply_registered_migration(
        conn,
        prior_history=(
            V3_MIGRATION_V1,
            V3_MIGRATION_V2,
            V3_MIGRATION_V3,
            V3_MIGRATION_V4,
            V3_MIGRATION_V5,
            V3_MIGRATION_V6,
            V3_MIGRATION_V7,
            V3_MIGRATION_V8,
            V3_MIGRATION_V9,
            V3_MIGRATION_V10,
            V3_MIGRATION_V11,
            V3_MIGRATION_V12,
            V3_MIGRATION_V13,
            V3_MIGRATION_V14,
        ),
        validate_prior=_validate_v14_identity,
        ddl=_sidecar_prepare_task_binding_evidence_ddl_statements(),
        ledger_row=V3_MIGRATION_V15,
    )


def _apply_registered_migration(
    conn: sqlite3.Connection,
    *,
    prior_history: tuple[tuple[int, str], ...],
    validate_prior,
    ddl: tuple[str, ...],
    ledger_row: tuple[int, str],
) -> None:
    """Apply one registered generation upgrade exactly and atomically.

    Pre-lock, the prior generation's full identity shape is validated
    so an invalid or ambiguous file is rejected before any DDL or
    ledger write. Under ``BEGIN IMMEDIATE`` the ledger is re-read: only
    the locked state decides. When the locked ledger is still exactly
    the prior generation, no table owned by any later registered
    generation may exist — a v1 store already carrying a v2 or v3
    table, or a v2 store carrying a v3 table, is an ambiguous partial
    or future generation rejected before any write, never repaired or
    re-applied (a ledger-only generation owns no table, so its own
    preflight set is empty and its upgrade writes the ledger row
    alone). A rival opener that already completed this exact step —
    possibly together with later steps — leaves a completed prefix and
    commits the empty transaction; any other history is ambiguous and
    never repaired.
    """
    validate_prior(conn, _existing_tables(conn))
    conn.execute("BEGIN IMMEDIATE")
    try:
        tables_now = _existing_tables(conn)
        recorded = _ledger_rows(conn)
        if tuple(recorded) == prior_history:
            prior_version = prior_history[-1][0]
            if _tables_after(prior_version) & tables_now:
                raise V3StoreIdentityError(
                    f"V3 store ledger is at schema {prior_version} but "
                    "tables owned by a later registered generation "
                    "already exist; a partial future generation is "
                    "never repaired or re-applied",
                    reason="malformed_schema",
                )
            # The shapes are re-proved under the lock against the
            # tables that exist now, never against the stale read.
            validate_prior(conn, tables_now)
            for statement in ddl:
                conn.execute(statement)
            conn.execute(
                f"INSERT INTO {V3_LEDGER_TABLE}(version, name, applied_at)"
                " VALUES (?, ?, ?)",
                (*ledger_row, format_utc(datetime.now(UTC))),
            )
        elif tuple(recorded[: len(prior_history) + 1]) != (*prior_history, ledger_row):
            raise V3StoreIdentityError(
                "V3 store ledger changed to an ambiguous history while "
                "the migration lock was held; it is never repaired",
                reason="malformed_schema",
            )
        # Otherwise another opener already completed the exact upgrade:
        # commit the empty transaction and validate as a no-op reopen.
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _validate_v1_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v1 store shape, the ledger table included."""
    v1_scope = _tables_through(1) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v1_scope)
    _validate_primary_keys(conn, scope=v1_scope)
    _validate_unique_indexes(conn, scope=v1_scope)
    _validate_foreign_keys(conn, scope=v1_scope)


def _validate_v2_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v2 store shape, the ledger table included."""
    v2_scope = _tables_through(2) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v2_scope)
    _validate_primary_keys(conn, scope=v2_scope)
    _validate_unique_indexes(conn, scope=v2_scope)
    _validate_lookup_indexes(conn, scope=v2_scope)
    _validate_foreign_keys(conn, scope=v2_scope)


def _validate_v3_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v3 store shape, the ledger table included.

    The v4 generation owns no table, so this is also the full shape a
    v4 store must carry; the marker-only upgrade re-proves it
    under the write lock before the ledger row commits.
    """
    v3_scope = _tables_through(3) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v3_scope)
    _validate_primary_keys(conn, scope=v3_scope)
    _validate_unique_indexes(conn, scope=v3_scope)
    _validate_lookup_indexes(conn, scope=v3_scope)
    _validate_foreign_keys(conn, scope=v3_scope)


def _validate_v4_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v4 store shape, the ledger table included.

    The v4 and v5 generations own no table, so this is also the full
    shape a v5 store must carry; the marker-only upgrade re-proves it
    under the write lock before the ledger row commits.
    """
    v4_scope = _tables_through(4) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v4_scope)
    _validate_primary_keys(conn, scope=v4_scope)
    _validate_unique_indexes(conn, scope=v4_scope)
    _validate_lookup_indexes(conn, scope=v4_scope)
    _validate_foreign_keys(conn, scope=v4_scope)


def _validate_v5_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v5 store shape, the ledger table included.

    The v5 generation owns no table, so its table scope is the v4 one;
    the v6 selection-ledger upgrade re-proves this exact shape under
    the write lock before the new table and ledger row commit.
    """
    v5_scope = _tables_through(5) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v5_scope)
    _validate_primary_keys(conn, scope=v5_scope)
    _validate_unique_indexes(conn, scope=v5_scope)
    _validate_lookup_indexes(conn, scope=v5_scope)
    _validate_foreign_keys(conn, scope=v5_scope)


def _validate_v6_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v6 store shape, the ledger table included.

    The v7 acceptance-receipt upgrade re-proves this exact shape under
    the write lock before the new table and ledger row commit.
    """
    v6_scope = _tables_through(6) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v6_scope)
    _validate_primary_keys(conn, scope=v6_scope)
    _validate_unique_indexes(conn, scope=v6_scope)
    _validate_lookup_indexes(conn, scope=v6_scope)
    _validate_foreign_keys(conn, scope=v6_scope)


def _validate_v7_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v7 store shape, the ledger table included.

    The v8 immutable-publication upgrade re-proves this exact shape
    under the write lock before the new tables and ledger row commit.
    """
    v7_scope = _tables_through(7) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v7_scope)
    _validate_primary_keys(conn, scope=v7_scope)
    _validate_unique_indexes(conn, scope=v7_scope)
    _validate_lookup_indexes(conn, scope=v7_scope)
    _validate_foreign_keys(conn, scope=v7_scope)


def _validate_v8_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v8 store shape, the ledger table included.

    The v9 daily-review sidecar upgrade re-proves this exact shape
    under the write lock before the new tables and ledger row commit.
    """
    v8_scope = _tables_through(8) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v8_scope)
    _validate_primary_keys(conn, scope=v8_scope)
    _validate_unique_indexes(conn, scope=v8_scope)
    _validate_lookup_indexes(conn, scope=v8_scope)
    _validate_foreign_keys(conn, scope=v8_scope)


def _validate_v9_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v9 store shape, the ledger table included.

    The v10 prepare-manifest upgrade re-proves this exact shape under
    the write lock before the new table and ledger row commit.
    """
    v9_scope = _tables_through(9) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v9_scope)
    _validate_primary_keys(conn, scope=v9_scope)
    _validate_unique_indexes(conn, scope=v9_scope)
    _validate_lookup_indexes(conn, scope=v9_scope)
    _validate_foreign_keys(conn, scope=v9_scope)


def _validate_v10_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v10 store shape, the ledger table included.

    The v11 spawn-attempt-request upgrade re-proves this exact shape
    under the write lock before the new table and ledger row commit.
    """
    v10_scope = _tables_through(10) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v10_scope)
    _validate_primary_keys(conn, scope=v10_scope)
    _validate_unique_indexes(conn, scope=v10_scope)
    _validate_lookup_indexes(conn, scope=v10_scope)
    _validate_foreign_keys(conn, scope=v10_scope)


def _validate_v11_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v11 store shape, the ledger table included.

    The v12 provider attempt/outcome upgrade re-proves this exact shape
    under the write lock before the new tables and ledger row commit.
    """
    v11_scope = _tables_through(11) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v11_scope)
    _validate_primary_keys(conn, scope=v11_scope)
    _validate_unique_indexes(conn, scope=v11_scope)
    _validate_lookup_indexes(conn, scope=v11_scope)
    _validate_foreign_keys(conn, scope=v11_scope)


def _validate_v12_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v12 store shape, the ledger table included.

    The v13 reconciliation observation upgrade re-proves this exact
    shape under the write lock before the new table and ledger row
    commit.
    """
    v12_scope = _tables_through(12) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v12_scope)
    _validate_primary_keys(conn, scope=v12_scope)
    _validate_unique_indexes(conn, scope=v12_scope)
    _validate_lookup_indexes(conn, scope=v12_scope)
    _validate_partial_unique_indexes(conn, scope=v12_scope)
    _validate_foreign_keys(conn, scope=v12_scope)


def _validate_v13_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v13 store shape, the ledger table included.

    The v14 child-job binding upgrade re-proves this exact shape under
    the write lock before the new table and ledger row commit.
    """
    v13_scope = _tables_through(13) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v13_scope)
    _validate_primary_keys(conn, scope=v13_scope)
    _validate_unique_indexes(conn, scope=v13_scope)
    _validate_lookup_indexes(conn, scope=v13_scope)
    _validate_partial_unique_indexes(conn, scope=v13_scope)
    _validate_foreign_keys(conn, scope=v13_scope)


def _validate_v14_identity(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Validate the exact v14 store shape, the ledger table included.

    The v15 task-binding evidence upgrade re-proves this exact shape
    under the write lock before the new table and ledger row commit.
    """
    v14_scope = _tables_through(14) | {V3_LEDGER_TABLE}
    _validate_table_shapes(conn, tables, scope=v14_scope)
    _validate_primary_keys(conn, scope=v14_scope)
    _validate_unique_indexes(conn, scope=v14_scope)
    _validate_lookup_indexes(conn, scope=v14_scope)
    _validate_partial_unique_indexes(conn, scope=v14_scope)
    _validate_foreign_keys(conn, scope=v14_scope)


def validate_existing_store(conn: sqlite3.Connection) -> None:
    """Fail closed unless the connection is a supported current V3 store."""
    tables = _existing_tables(conn)
    _validate_identity_markers(conn, tables)
    if V3_LEDGER_TABLE not in tables:
        raise V3StoreIdentityError(
            f"V3 store is missing required table {V3_LEDGER_TABLE!r}",
            reason="malformed_schema",
        )
    # The ledger is validated ahead of the table shapes so an exact
    # older store reports its version, not a misleading missing table.
    _validate_ledger(conn)
    _validate_table_shapes(conn, tables)
    _validate_primary_keys(conn)
    _validate_unique_indexes(conn)
    _validate_lookup_indexes(conn)
    _validate_partial_unique_indexes(conn)
    _validate_foreign_keys(conn)


def _validate_identity_markers(conn: sqlite3.Connection, tables: set[str]) -> None:
    app_id = _application_id(conn)
    if app_id != V3_APPLICATION_ID:
        if app_id == 0 and _V2_MARKER_TABLES & tables:
            raise V3StoreIdentityError(
                "refusing to open a V2-shaped trader.db as the isolated "
                "V3 candidate store; V3 persistence requires its own "
                "dedicated file",
                reason="v2_store",
            )
        raise V3StoreIdentityError(
            f"file has application_id {app_id} (expected "
            f"{V3_APPLICATION_ID:#x}); it is not the isolated V3 "
            "candidate store",
            reason="foreign_application_id",
        )
    if V2_LEDGER_TABLE in tables:
        raise V3StoreIdentityError(
            "V3-marked file also contains the V2 schema_migrations "
            "ledger; mixed V2/V3 stores are rejected",
            reason="mixed_marker",
        )


def _tables_through(version: int) -> frozenset[str]:
    accumulated: set[str] = set()
    for step in range(1, version + 1):
        accumulated |= V3_VERSION_TABLES[step]
    return frozenset(accumulated)


def _tables_after(version: int) -> frozenset[str]:
    """Tables owned by every registered generation after ``version``.

    A store whose ledger stops at ``version`` must carry none of them:
    any such table makes the file an ambiguous partial or future
    generation that no lower migration may touch.
    """
    accumulated: set[str] = set()
    for step in range(version + 1, V3_SCHEMA_VERSION + 1):
        accumulated |= V3_VERSION_TABLES[step]
    return frozenset(accumulated)


def _existing_tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _application_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA application_id").fetchone()
    return int(row[0])


def _validate_table_shapes(
    conn: sqlite3.Connection,
    tables: set[str],
    scope: frozenset[str] = _ALL_TABLES,
) -> None:
    for table, required_columns in REQUIRED_TABLE_COLUMNS.items():
        if table not in scope:
            continue
        if table not in tables:
            raise V3StoreIdentityError(
                f"V3 store is missing required table {table!r}",
                reason="malformed_schema",
            )
        columns = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}
        if columns != set(required_columns):
            raise V3StoreIdentityError(
                f"V3 table {table!r} does not have the required column "
                "shape for this schema version",
                reason="malformed_schema",
            )


def _validate_unique_indexes(
    conn: sqlite3.Connection, scope: frozenset[str] = _ALL_TABLES
) -> None:
    for table, required_indexes in REQUIRED_UNIQUE_INDEXES.items():
        if table not in scope:
            continue
        present = _unique_index_columns(conn, table)
        for required in required_indexes:
            if required not in present:
                raise V3StoreIdentityError(
                    f"V3 table {table!r} lacks the required unique key {required}",
                    reason="malformed_schema",
                )


def _unique_index_columns(conn: sqlite3.Connection, table: str) -> set[tuple[str, ...]]:
    indexes: set[tuple[str, ...]] = set()
    for row in conn.execute(f"PRAGMA index_list({table})").fetchall():
        if not row[2]:
            continue
        if len(row) > 4 and row[4]:
            # A partial unique index covers only rows matching its
            # WHERE clause; it does not enforce all-row uniqueness and
            # never satisfies a required key, exactly like the lookup
            # rule below.
            continue
        columns = tuple(
            str(item[2]) for item in conn.execute(f"PRAGMA index_info({row[1]})")
        )
        indexes.add(columns)
    return indexes


def _validate_partial_unique_indexes(
    conn: sqlite3.Connection, scope: frozenset[str] = _ALL_TABLES
) -> None:
    """Validate the required partial unique index shapes and predicates.

    A partial unique index enforces uniqueness only over the rows its
    WHERE clause matches, so it is validated by exact column shape
    through PRAGMA introspection with its partial flag set — never by
    matching DDL text — and never satisfies a required full unique or
    lookup key. Because the predicate decides which rows the edge
    actually protects, a column-shaped partial index whose predicate
    covers fewer rows than the required one (a constant handle, a
    filtered subset) is an ambiguous weakened shape and fails closed;
    that one predicate check reads the index's stored SQL and compares
    the canonicalized WHERE clause only.
    """
    for table, required_indexes in REQUIRED_PARTIAL_UNIQUE_INDEXES.items():
        if table not in scope:
            continue
        partials = _partial_unique_indexes(conn, table)
        required_predicates = REQUIRED_PARTIAL_INDEX_PREDICATES.get(
            table, {}
        )
        for required in required_indexes:
            candidates = [
                index_name
                for columns, index_name in partials
                if columns == required
            ]
            if not candidates:
                raise V3StoreIdentityError(
                    f"V3 table {table!r} lacks the required partial "
                    f"unique index over {required}",
                    reason="malformed_schema",
                )
            expected_predicate = required_predicates.get(required)
            if expected_predicate is None:
                continue
            if not any(
                _index_predicate(conn, index_name) == expected_predicate
                for index_name in candidates
            ):
                raise V3StoreIdentityError(
                    f"V3 table {table!r} carries a partial unique index "
                    f"over {required} whose WHERE clause does not enforce "
                    "the required uniqueness predicate",
                    reason="malformed_schema",
                )


def _partial_unique_index_columns(
    conn: sqlite3.Connection, table: str
) -> set[tuple[str, ...]]:
    return {columns for columns, _ in _partial_unique_indexes(conn, table)}


def _partial_unique_indexes(
    conn: sqlite3.Connection, table: str
) -> set[tuple[tuple[str, ...], str]]:
    """The column shape and name of every unique partial index."""

    indexes: set[tuple[tuple[str, ...], str]] = set()
    for row in conn.execute(f"PRAGMA index_list({table})").fetchall():
        if not row[2] or not (len(row) > 4 and row[4]):
            # Only unique indexes whose WHERE clause makes them
            # partial are in scope here.
            continue
        columns = tuple(
            str(item[2]) for item in conn.execute(f"PRAGMA index_info({row[1]})")
        )
        indexes.add((columns, str(row[1])))
    return indexes


def _index_predicate(conn: sqlite3.Connection, index_name: str) -> str | None:
    """The canonicalized WHERE clause of one stored index, or ``None``.

    Case-folded and whitespace-collapsed lowercase text after the one
    ``where`` keyword of the index's stored SQL, compared only against
    the frozen predicate spellings this module itself declares — never
    used to parse or match the statement as a whole. Fail-closed
    lexically first: SQL line/block comments and every quoting
    character are forms the supported DDL never produces, and a stored
    statement carrying them can hide a forged predicate spelling (in a
    comment, a string literal, or a quoted identifier) past any text
    scan, so such a statement is rejected outright rather than parsed.
    With those forms excluded, a bare token can never contain spaces,
    so the single standalone ``where`` keyword found on word boundaries
    is the actual clause introducer; more than one or none at all is
    equally rejected.
    """

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?",
        (index_name,),
    ).fetchone()
    if row is None or not isinstance(row[0], str):
        return None
    sql = str(row[0])
    if any(
        marker in sql
        for marker in ("--", "/*", "'", '"', "`", "[", "]")
    ):
        return None
    normalized = " ".join(sql.split()).lower()
    where_spans = list(re.finditer(r"\bwhere\b", normalized))
    if len(where_spans) != 1:
        return None
    return normalized[where_spans[0].end() :].strip()


def _validate_lookup_indexes(
    conn: sqlite3.Connection, scope: frozenset[str] = _ALL_TABLES
) -> None:
    for table, required_indexes in REQUIRED_LOOKUP_INDEXES.items():
        if table not in scope:
            continue
        present = _non_unique_index_columns(conn, table)
        for required in required_indexes:
            if required not in present:
                raise V3StoreIdentityError(
                    f"V3 table {table!r} lacks the required lookup index "
                    f"over {required}",
                    reason="malformed_schema",
                )


def _non_unique_index_columns(
    conn: sqlite3.Connection, table: str
) -> set[tuple[str, ...]]:
    indexes: set[tuple[str, ...]] = set()
    for row in conn.execute(f"PRAGMA index_list({table})").fetchall():
        if row[2]:
            continue
        if len(row) > 4 and row[4]:
            # A partial index covers only rows matching its WHERE
            # clause; it does not provide the declared full-table
            # lookup edge and never satisfies the requirement.
            continue
        columns = tuple(
            str(item[2]) for item in conn.execute(f"PRAGMA index_info({row[1]})")
        )
        indexes.add(columns)
    return indexes


def _validate_primary_keys(
    conn: sqlite3.Connection, scope: frozenset[str] = _ALL_TABLES
) -> None:
    for table, required in REQUIRED_PRIMARY_KEYS.items():
        if table not in scope:
            continue
        if _primary_key_columns(conn, table) != required:
            raise V3StoreIdentityError(
                f"V3 table {table!r} does not declare the required "
                f"PRIMARY KEY {required}",
                reason="malformed_schema",
            )


def _primary_key_columns(conn: sqlite3.Connection, table: str) -> tuple[str, ...]:
    parts = sorted(
        (int(row[5]), str(row[1]))
        for row in conn.execute(f"PRAGMA table_info({table})")
        if int(row[5]) > 0
    )
    return tuple(name for _, name in parts)


def _validate_foreign_keys(
    conn: sqlite3.Connection, scope: frozenset[str] = _ALL_TABLES
) -> None:
    for table, required in REQUIRED_FOREIGN_KEYS.items():
        if table not in scope:
            continue
        present = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in conn.execute(f"PRAGMA foreign_key_list({table})")
        }
        for edge in required:
            if edge not in present:
                raise V3StoreIdentityError(
                    f"V3 table {table!r} lacks the required foreign key "
                    f"{edge[0]!r} -> {edge[1]!r}.{edge[2]!r}",
                    reason="malformed_schema",
                )


def _ledger_rows(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    try:
        rows = conn.execute(
            f"SELECT version, name FROM {V3_LEDGER_TABLE} ORDER BY version"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        # The table exists but not with the required column shape; the
        # ledger is read ahead of the full shape validation.
        raise V3StoreIdentityError(
            f"V3 table {V3_LEDGER_TABLE!r} does not have the required "
            "column shape for this schema version",
            reason="malformed_schema",
        ) from exc
    return [(row[0], row[1]) for row in rows]


def _validate_ledger(conn: sqlite3.Connection) -> None:
    recorded = _ledger_rows(conn)
    if not recorded:
        raise V3StoreIdentityError(
            "V3 store has no recorded schema migrations",
            reason="malformed_schema",
        )
    if tuple(recorded) == V3_LEDGER_HISTORY:
        return
    versions = [row[0] for row in recorded]
    if any(
        isinstance(version, bool) or not isinstance(version, int)
        for version in versions
    ):
        raise V3StoreIdentityError(
            "V3 store ledger history is malformed and is never repaired",
            reason="malformed_schema",
        )
    if max(versions) > V3_SCHEMA_VERSION:
        raise V3StoreIdentityError(
            f"newer V3 store schema {max(versions)} is not supported by "
            f"schema version {V3_SCHEMA_VERSION}",
            reason="newer_schema",
        )
    for applied in range(1, len(V3_LEDGER_HISTORY)):
        if tuple(recorded) == V3_LEDGER_HISTORY[:applied]:
            # The registered upgrades run only through the store open
            # path; repository construction refuses older stores.
            raise V3StoreIdentityError(
                f"V3 store ledger is at older schema {applied}; open "
                "the store through CandidateStore.open to apply the "
                "registered migration before any repository use",
                reason="older_schema",
            )
    raise V3StoreIdentityError(
        "V3 store ledger history is gapped, duplicated, or unknown; "
        "migration never repairs an ambiguous ledger",
        reason="malformed_schema",
    )
