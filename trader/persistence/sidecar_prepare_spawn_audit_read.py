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
redundant columns, the complete occurrence-scoped
``daily_review_sidecar_spawn_attempt_requests`` batch, and — the
V3-04V3e1b extension — the complete c4b2 provider authorization,
original-outcome, and c4b3a reconciliation-observation batches, each
selected by the occurrence scope together with the same read view's
own bounded durable association keys and with every selected row's
redundant occurrence binding validated against the requested
occurrence, and — the V3-04V3e1c extension — the complete
occurrence-scoped frozen-v14 child-job binding batch, selected the
same two-arm way over this read view's own bounded checkpoint keys
with every selected row's redundant occurrence binding validated the
same way, and — the V3-04V3e1d extension — every referenced child's
current ``jobs`` projection and complete bounded
``job_transition_events`` ledger, read strictly after the complete
binding batch and its existing local structural checks in the same
one transaction, and returns the strictly decoded values as one plain
frozen scene container with a fixed redacted repr — nothing more. The
deferred read transaction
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
revalidation extracted verbatim for this seam, every spawn-attempt
row through the V3-04V3c4b1 codec's strict row decoder plus the
repository's own frozen no-transaction request binding revalidation
extracted verbatim for this seam, and — the e1b extension — every
occurrence-scoped c4b2 authorization row through the c4b2 codec's
strict row decoder plus the repository's own frozen no-transaction
provider-request/c4b1 binding predicate, every c4b2 original-outcome
row through the c4b2 outcome decoder plus the public c4b3a
outcome-binds-attempt predicate, and every c4b3a observation row
through the c4b3a codec's strict row decoder plus the public
request-binds-pair predicate over the same read view's own decoded
pair. The extracted validators and the binding predicate are imported
from ``trader.persistence.sidecar_repository`` — the one sanctioned
reuse edge of this slice, decided by origin: they own no transaction
and no SQL, their bodies moved verbatim into module-level functions
of their original module so behavior, typed categories, and fixed
texts are unchanged, and this seam re-raises every one of their
failures as its own fresh fixed-text corruption after the handler has
finished. The e1c extension's v14 binding rows are the one carried
set this seam does not decode through a persistence codec: the pure
d3b row codec lives in the application layer this module must not
import, and its complete validator demands a genuine c4c2 completion
this read view must never require, so every selected binding row is
copied instead as one exact untrusted 42-column structural mapping —
BLOB bytes preserved without coercion — after the same bounded scalar
cardinality/length/aggregate preflight, and the frozen scene contract
itself fences every copied row's exact column set, exact scalar
classes, unit-ordinal order, and occurrence binding before the
application audit ever compares a column.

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
occurrence is typed fixed-text duplicate corruption; the complete
spawn-attempt batch cardinality preflighted at the frozen 64-unit
batch bound with each payload length before one payload byte is
materialized — at most 65 scalar/length rows ordered by unit ordinal,
each payload at most the frozen c4b1 byte bound, all lengths together
at most the frozen aggregate bound; and — the e1b extension — the
complete provider batches preflighted the same way
at the frozen 64-authorization bound for the c4b2 attempts, the
implied 64-outcome bound, and the frozen c4b3a bound of at most 8
observations per authorization (at most 512 observation rows in the
complete batch, one overflow probe row per collection), each payload
at most the frozen predecessor byte bound and all lengths of one
collection together at most its frozen aggregate bound; and — the
e1c extension — the complete v14 binding batch preflighted the same
way at the frozen 64-row batch bound with each row's unit ordinal and
all four of its payload BLOB byte lengths — measured through
``length(CAST(... AS BLOB))`` — before one payload byte is
materialized, all lengths together at most the frozen binding
aggregate bound; and — the e1d extension — every referenced child's
event ledger fetched as at most
:data:`SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET` plus one
ordered rows, with at most
:data:`SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS` total child
event rows — overflow probes included — materialized across the whole
batch. Each provider
batch is scoped by the requested occurrence **or** the same read
view's own bounded durable association keys — the batch's own c4b1
attempt ids for the authorizations, its decoded authorization ids for
the outcomes and observations — because a row whose redundant
occurrence column was corrupted toward another registered occurrence
while its association key still binds this read view's chain would be
silently omitted by an occurrence-only scope, and every selected
row's redundant occurrence binding is validated against the requested
occurrence before decode — so an oversized, duplicated, or
cross-wired history is the typed
fixed-text no-proof/unsupported-history or corruption outcome, never
a truncated view and never a silently partial batch. Every bound is a
read resource ceiling only, never a job
retry, admission, claim, deadline, or scheduling rule. An
occurrence-scoped provider authorization without its c4b1 request
row in the same view, an outcome without its authorization, an
observation without its exact original outcome, a duplicated
authorization, outcome, or observation identity, a per-authorization
history beyond the frozen c4b3a row bound, or a provider row selected
through its durable association key whose redundant occurrence binding
names another occurrence is present orphan/duplicate/cross-wired
corruption — never silently deduplicated, never
returned as a partial batch, and never an absence. Missing, foreign,
duplicate, skipped, reordered, cross-wired, or malformed present rows
are strictly rejected. The e1c binding batch carries the same fences:
a row beyond the frozen batch bound, a malformed or oversized payload
length, an aggregate beyond the frozen binding ceiling, a repeated
unit ordinal or repeated binding/child/spec/unit identity, a row
whose redundant occurrence binding names another occurrence, or a
binding row over a checkpoint prefix shorter than the sequence-4
completion its every row binds is present corruption — never a
silently deduplicated, truncated, or absent batch. The binding rows
are copied as untrusted structural comparison targets only: this
seam proves no manifest-to-child binding semantics, runs no d3b
validator that would demand a genuine c4c2 completion, never reads
one child input publication byte, and leaves every downstream
question — child claim authority, execution, output, delivery, or
parent completion — unproven. The e1d extension reads, per selected
binding row and only after the complete batch has been fetched and
structurally fenced, exactly one current child ``jobs`` projection
and its complete bounded ordered event ledger — at most 64 events
per child with the 65th row as the overflow probe, and at most
``64 * 65 = 4,160`` total child event rows materialized across the
whole batch including the per-child probes — through the unchanged
V3-02C1 snapshot decoder, V3-02C2 event decoder, and pure anchored
chain validator, never an unbounded join or cross-product and always
inside the one read transaction; a missing child projection, an
oversized child history, or a malformed or head-drifted ledger is
typed fixed-text corruption, never absence. The decoded child scenes
are carried paired in exact binding-unit-ordinal order with the
complete binding rows as one frozen redacted structural view only:
the seam still proves no binding semantics and no downstream fact —
child currentness after the commit, schedulability, claim/lease
authority, execution, output validity, or delivery stays unproven.

Failures classify by **origin**, never by exception text, in three
fixed value-free categories with neither a ``__cause__`` nor a
``__context__`` carrying any value: a malformed request argument —
anything but an exact non-empty ``str`` — or an unregistered occurrence
is a typed rejection raised before or inside the transaction with no
repair; a present registration, projection, event ledger, checkpoint
chain, manifest row, spawn-attempt batch, or provider
authorization/outcome/observation batch that is missing,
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
the existing predecessor decoders and pure chain validators, the
frozen no-transaction binding validators and provider-request binding
predicate of the sidecar repository module, and the public c4b2/c4b3a
codec value/decoder/predicate contracts; it imports no application
module, no scheduler, no Agent, no Product Control, no CLI, no V2,
and no trading surface.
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
    _spawn_provider_request_bound,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_PAYLOAD_MAX_BYTES,
    SidecarSpawnAttemptRequestRecord,
    decode_sidecar_spawn_attempt_request_row,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderOutcomeRecord,
    decode_sidecar_spawn_provider_attempt_row,
    decode_sidecar_spawn_provider_outcome_row,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES,
    SidecarSpawnProviderReconciliationObservationRecord,
    decode_sidecar_spawn_provider_reconciliation_row,
    sidecar_spawn_provider_outcome_record_binds_attempt,
    sidecar_spawn_provider_reconciliation_request_binds_pair,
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

#: The frozen maximum cardinality of one occurrence's complete
#: c4b2 provider-authorization batch, mirroring the frozen descriptor
#: unit bound (one authorization per c4b1 request per unit). The bound
#: is a read resource ceiling only; a batch beyond it is typed
#: fixed-text corruption, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS = 64

#: One row beyond the frozen authorization batch bound detects
#: overflow, so each ordered provider-attempt read fetches at most 65
#: rows and never materializes an unbounded result.
_PROVIDER_ATTEMPT_READ_LIMIT = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS + 1
)

#: The frozen maximum aggregate of the c4b2 authorization payload
#: lengths across one occurrence-scoped batch — the frozen batch bound
#: times the frozen c4b2 per-payload byte bound — a proof resource
#: ceiling checked in the same bounded scalar preflight before any
#: payload byte is materialized.
SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_ATTEMPT_AGGREGATE_MAX_BYTES = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS
    * SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES
)

#: The frozen maximum cardinality of one occurrence's complete c4b2
#: original-outcome batch — one immutable outcome per authorization,
#: so the frozen authorization bound implies it. The bound is a read
#: resource ceiling only; a batch beyond it is typed fixed-text
#: corruption, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES = 64

#: One row beyond the frozen outcome batch bound detects overflow, so
#: each ordered outcome read fetches at most 65 rows and never
#: materializes an unbounded result.
_PROVIDER_OUTCOME_READ_LIMIT = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES + 1
)

#: The frozen maximum aggregate of the c4b2 outcome payload lengths
#: across one occurrence-scoped batch — the frozen batch bound times
#: the frozen c4b2 per-payload byte bound — a proof resource ceiling
#: checked in the bounded scalar preflight before any payload byte is
#: materialized.
SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_OUTCOME_AGGREGATE_MAX_BYTES = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES
    * SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES
)

#: The frozen maximum cardinality of one occurrence's complete c4b3a
#: reconciliation-observation batch — the frozen authorization batch
#: bound times the frozen c4b3a per-authorization history bound of 8.
#: The bound is a read resource ceiling only; a batch beyond it is
#: typed fixed-text corruption, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS
    * SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
)

#: One row beyond the frozen observation batch bound detects overflow,
#: so each ordered observation read fetches at most 513 rows and never
#: materializes an unbounded result.
_PROVIDER_RECONCILIATION_READ_LIMIT = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS + 1
)

#: The frozen maximum aggregate of the c4b3a observation payload
#: lengths across one occurrence-scoped batch — the frozen batch bound
#: times the frozen c4b3a per-payload byte bound — a proof resource
#: ceiling checked in the bounded scalar preflight before any payload
#: byte is materialized.
SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_RECONCILIATION_AGGREGATE_MAX_BYTES = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS
    * SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
)

#: The frozen maximum cardinality of one occurrence's complete v14
#: child-job binding batch, mirroring the frozen d3a batch bound. The
#: bound is a read resource ceiling only; a batch beyond it is typed
#: fixed-text corruption, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS = 64

#: One row beyond the frozen binding batch bound detects overflow, so
#: each ordered binding read fetches at most 65 rows and never
#: materializes an unbounded result.
_CHILD_BINDING_READ_LIMIT = SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS + 1

#: The frozen maximum size of any one persisted binding payload BLOB,
#: mirroring the pure d3b codec's payload bound (restated here because
#: a persistence module must not import the application codec); the
#: one bound covers each row's four payload columns.
SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES = 1_048_576

#: The frozen maximum aggregate of the binding payload lengths across
#: one occurrence-scoped batch — the frozen batch bound times the four
#: payload columns of one row times the per-payload byte bound — a
#: proof resource ceiling checked in the same bounded scalar preflight
#: before any payload byte is materialized, and never an admission,
#: retry, deadline, or scheduler rule.
SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_AGGREGATE_MAX_BYTES = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS
    * SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES
    * 4
)

#: The documented finite per-child event proof budget of one read view
#: (V3-04V3e1d), mirroring the frozen d3c3/d3c4a per-child ceiling. The
#: bound is a read resource ceiling over one referenced child's
#: complete transition-event ledger and never a job retry, admission,
#: claim, deadline, or scheduling rule: a child history beyond the
#: budget is the typed fixed-text no-proof unsupported-history
#: outcome, never a truncated view.
SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET = 64

#: One row beyond the per-child proof budget detects overflow, so each
#: referenced child's single ordered event read fetches at most 65 rows
#: and never materializes an unbounded result.
_CHILD_EVENT_READ_LIMIT = (
    SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET + 1
)

#: The frozen maximum total of child transition-event rows one read
#: view may materialize across the whole binding batch — the frozen
#: batch bound times the per-child fetch limit (64 * 65 = 4,160),
#: per-child overflow probes included. The bound is a read resource
#: ceiling enforced across the batch while every child read stays
#: inside the one transaction; it is never an admission, retry,
#: deadline, or scheduler rule.
SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS = (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS * _CHILD_EVENT_READ_LIMIT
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

#: The fixed checkpoint sequence every v14 binding row's source
#: checkpoint binds through (the d3a write contract requires the exact
#: sequence-4 SPAWN COMPLETED record), so a binding batch over a
#: shorter prefix is present inconsistent history, never an
#: observation and never registration evidence.
_CHILD_BINDING_SEQUENCE = 4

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

_PROVIDER_ATTEMPT_BATCH_OVERSIZED_TEXT = (
    "the persisted spawn-provider authorization rows of one occurrence "
    "are beyond the frozen audit provider batch bound; corrupt rows are "
    "never truncated or repaired"
)

_PROVIDER_ATTEMPT_PAYLOAD_OVERSIZED_TEXT = (
    "a persisted spawn-provider authorization payload length of one "
    "occurrence is malformed or beyond the frozen c4b2 payload bound; "
    "corrupt rows are never truncated or repaired"
)

_PROVIDER_ATTEMPT_AGGREGATE_OVERSIZED_TEXT = (
    "the persisted spawn-provider authorization payload lengths of one "
    "occurrence are together beyond the frozen audit aggregate bound; "
    "the bound is a proof resource ceiling and corrupt rows are never "
    "truncated or repaired"
)

_PROVIDER_ATTEMPT_CORRUPT_TEXT = (
    "a persisted spawn-provider authorization row of one occurrence "
    "does not reconstruct as its canonical frozen semantics or does "
    "not bind the exact durable c4b1 request record, sequence-3 SPAWN "
    "INTENT, or scene-bound unit identity of its occurrence; corrupt "
    "rows are never normalized or repaired"
)

_PROVIDER_ATTEMPT_DUPLICATE_TEXT = (
    "the persisted spawn-provider authorization rows of one occurrence "
    "repeat one authorization, provider idempotency key, or c4b1 "
    "request; corrupt rows are never deduplicated or repaired"
)

_PROVIDER_OUTCOME_BATCH_OVERSIZED_TEXT = (
    "the persisted spawn-provider outcome rows of one occurrence are "
    "beyond the frozen audit provider batch bound; corrupt rows are "
    "never truncated or repaired"
)

_PROVIDER_OUTCOME_PAYLOAD_OVERSIZED_TEXT = (
    "a persisted spawn-provider outcome payload length of one "
    "occurrence is malformed or beyond the frozen c4b2 payload bound; "
    "corrupt rows are never truncated or repaired"
)

_PROVIDER_OUTCOME_AGGREGATE_OVERSIZED_TEXT = (
    "the persisted spawn-provider outcome payload lengths of one "
    "occurrence are together beyond the frozen audit aggregate bound; "
    "the bound is a proof resource ceiling and corrupt rows are never "
    "truncated or repaired"
)

_PROVIDER_OUTCOME_CORRUPT_TEXT = (
    "a persisted spawn-provider outcome row of one occurrence does not "
    "reconstruct as its canonical frozen semantics or does not bind "
    "the exact durable c4b2 authorization of its occurrence; corrupt "
    "rows are never normalized or repaired"
)

_PROVIDER_OUTCOME_DUPLICATE_TEXT = (
    "the persisted spawn-provider outcome rows of one occurrence "
    "repeat one outcome or authorization; corrupt rows are never "
    "deduplicated or repaired"
)

_PROVIDER_RECONCILIATION_BATCH_OVERSIZED_TEXT = (
    "the persisted spawn-provider reconciliation observation rows of "
    "one occurrence are beyond the frozen audit provider batch bound; "
    "corrupt rows are never truncated or repaired"
)

_PROVIDER_RECONCILIATION_PAYLOAD_OVERSIZED_TEXT = (
    "a persisted spawn-provider reconciliation observation payload "
    "length of one occurrence is malformed or beyond the frozen c4b3a "
    "payload bound; corrupt rows are never truncated or repaired"
)

_PROVIDER_RECONCILIATION_AGGREGATE_OVERSIZED_TEXT = (
    "the persisted spawn-provider reconciliation observation payload "
    "lengths of one occurrence are together beyond the frozen audit "
    "aggregate bound; the bound is a proof resource ceiling and corrupt "
    "rows are never truncated or repaired"
)

_PROVIDER_RECONCILIATION_CORRUPT_TEXT = (
    "a persisted spawn-provider reconciliation observation row of one "
    "occurrence does not reconstruct as its canonical frozen semantics "
    "or does not bind the exact durable c4b2 authorization/outcome pair "
    "of its occurrence; corrupt rows are never normalized or repaired"
)

_PROVIDER_RECONCILIATION_DUPLICATE_TEXT = (
    "the persisted spawn-provider reconciliation observation rows of "
    "one occurrence repeat one observation identity or carry a "
    "per-authorization history beyond the frozen c4b3a row bound; "
    "corrupt rows are never deduplicated or repaired"
)

_CHILD_BINDING_BATCH_OVERSIZED_TEXT = (
    "the persisted child-job binding rows of one occurrence are "
    "beyond the frozen audit batch bound; corrupt rows are never "
    "truncated or repaired"
)

_CHILD_BINDING_PAYLOAD_OVERSIZED_TEXT = (
    "a persisted child-job binding payload length of one occurrence "
    "is malformed or beyond the frozen binding payload bound; corrupt "
    "rows are never truncated or repaired"
)

_CHILD_BINDING_AGGREGATE_OVERSIZED_TEXT = (
    "the persisted child-job binding payload lengths of one "
    "occurrence are together beyond the frozen audit aggregate bound; "
    "the bound is a proof resource ceiling and corrupt rows are never "
    "truncated or repaired"
)

_CHILD_BINDING_CORRUPT_TEXT = (
    "a persisted child-job binding row of one occurrence does not "
    "carry the exact parent identity of its occurrence registration "
    "or the frozen v14 binding row shape of its unit; corrupt rows "
    "are never normalized or repaired"
)

_CHILD_BINDING_DUPLICATE_TEXT = (
    "the persisted child-job binding rows of one occurrence repeat "
    "one unit ordinal, binding identity, child job, spec, or unit; "
    "corrupt rows are never deduplicated or repaired"
)

_CHILD_JOB_MISSING_TEXT = (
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
    "finite per-child or total prepare/spawn audit proof budget; an "
    "oversized history is a typed no-proof unsupported-history "
    "outcome, never a truncated view"
)

_CHILD_LEDGER_CORRUPT_TEXT = (
    "the persisted child transition-event ledger does not reconstruct "
    "as the complete anchored chain of kernel-accepted transitions "
    "whose head equals the current projection; corrupt rows are never "
    "normalized or repaired"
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
    "manifest record bound to the occurrence, one bounded exact "
    "tuple of occurrence-bound spawn-attempt records with unique unit "
    "ordinals, the bounded occurrence-bound c4b2 authorization, "
    "c4b2 original-outcome, and c4b3a observation batches whose every "
    "row binds this occurrence, whose authorizations bind the batch's "
    "own c4b1 requests, whose outcomes bind their authorization, and "
    "whose observations bind their exact original outcome with unique "
    "identities and at most the frozen c4b3a rows per authorization, "
    "and the bounded occurrence-bound v14 child-job binding batch "
    "whose every row carries exactly the frozen binding column set "
    "with exact scalar classes, a strictly ascending unique unit "
    "ordinal, and this occurrence, and whose presence requires the "
    "sequence-4 chain its every row binds, plus one bounded parallel "
    "tuple of per-child projection-and-ledger scenes in binding "
    "unit-ordinal order, each carrying exactly the child job id of "
    "its paired binding row"
)

#: The exact 42 frozen-v14 columns of one child-job binding row,
#: restated from the d3a relation (the d3c1 structural read restates
#: the same set) because a persistence module must not import the
#: application codec that owns the semantic validator.
_CHILD_BINDING_COLUMNS: tuple[str, ...] = (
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

#: The binding columns that must be exact bounded non-empty text.
_CHILD_BINDING_TEXT_COLUMNS: frozenset[str] = frozenset(
    {
        "binding_id",
        "occurrence_id",
        "source_checkpoint_id",
        "source_checkpoint_phase",
        "source_checkpoint_kind",
        "child_job_id",
        "parent_job_id",
        "descriptor_id",
        "inventory_id",
        "spec_id",
        "unit_id",
        "proof_id",
        "accepted_external_handle",
        "child_created_at",
        "child_scheduled_at",
        "child_deadline_at",
        "child_input_ref",
        "registered_at",
    }
)

#: The binding columns that must be exact lowercase SHA-256 digests.
_CHILD_BINDING_DIGEST_COLUMNS: frozenset[str] = frozenset(
    {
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
    }
)

#: The binding columns that must be exact integers.
_CHILD_BINDING_INT_COLUMNS: frozenset[str] = frozenset(
    {
        "binding_schema_version",
        "source_checkpoint_sequence",
        "descriptor_contract_version",
        "inventory_contract_version",
        "spec_contract_version",
        "unit_ordinal",
        "batch_unit_count",
        "child_max_attempts",
    }
)

#: The binding columns that must be exact non-empty bounded bytes.
_CHILD_BINDING_BLOB_COLUMNS: frozenset[str] = frozenset(
    {
        "source_payload",
        "envelope_payload",
        "child_job_snapshot",
        "child_input_payload",
    }
)

#: The frozen identifier-length ceiling of every binding text column,
#: restated from the pure d3b codec's bound (every column the writer
#: persists — ids, handles, timestamps, and the canonical registration
#: spelling — is at most this long).
_CHILD_BINDING_TEXT_MAX_LENGTH = 256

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
class SidecarPrepareSpawnAuditChildScene:
    """One referenced child's strictly decoded durable read view.

    Carries the child job id, the current strictly decoded ``jobs``
    projection, and the complete bounded strictly decoded
    ``job_transition_events`` ledger of that child inside the one
    completed audit read view — the e1d extension of the scene,
    decoded through the unchanged V3-02C1/V3-02C2 codecs and the pure
    anchored chain validator inside the same ``BEGIN``/``COMMIT``
    transaction that read the complete binding batch. The plain
    frozen container is restated here — not imported from the sibling
    d3c3/d3c4a read modules, whose frozen import fences forbid any
    other persistence file from mentioning them — over exactly the
    same shape those seams froze; no decoder or validator is
    duplicated. It is untrusted input to the application audit's
    per-child current-chain proof: it is never a capability, never
    write authority, never a schedulability or child success claim,
    and never a registration or replay verdict. Constructing one
    directly is a pure shape fence only; a self-consistent value
    proves nothing about any durable store.
    """

    child_job_id: str
    current_projection: DomainJob
    transition_events: tuple[JobTransitionEventRecord, ...]

    _REPR_TEXT = "<durable prepare/spawn audit child read scene>"

    def __post_init__(self) -> None:
        if type(self.child_job_id) is not str or not self.child_job_id.strip():
            raise ValueError(_SCENE_SHAPE_TEXT)
        if type(self.current_projection) is not DomainJob:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if self.current_projection.identity.job_id != self.child_job_id:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.transition_events) is not tuple
            or len(self.transition_events)
            > SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET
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
    and the valid sequence-1 prefix — the complete occurrence-
    scoped spawn-attempt request batch, each row strictly decoded and
    binding-validated against the same occurrence, with unique unit
    ordinals and its sequence-3 chain, and — the e1b extension — the
    complete occurrence-scoped c4b2 provider-authorization, c4b2
    original-outcome, and c4b3a reconciliation-observation batches of
    the same read view, each row strictly decoded through its
    predecessor codec and binding-validated against the batch's own
    c4b1 requests and its own authorization/outcome pair chain, with
    unique identities and at most the frozen c4b3a observation rows
    per authorization, and — the e1c extension — the complete
    occurrence-scoped frozen-v14 child-job binding batch of the same
    read view as one bounded tuple of plain untrusted 42-column
    row mappings in unit-ordinal order, every row fenced by the scene
    contract to the exact frozen column set with exact scalar
    classes, a strictly ascending unique unit ordinal, and this
    occurrence, and the whole batch requiring the sequence-4 chain
    its every row binds. The binding rows are carried as untrusted
    structural comparison targets only: this container proves no
    manifest-to-child binding semantics, no child currency, claim,
    execution, output, delivery, or parent completion. The e1d
    extension additionally carries one strictly decoded child scene
    per binding row — the referenced child's current ``jobs``
    projection and complete bounded ordered event ledger of the same
    read view — paired in exact binding-unit-ordinal order, each
    decoded through the unchanged V3-02 codecs and the pure anchored
    chain validator inside the same transaction; the child scenes
    stay untrusted structural comparison targets too, and the empty
    batch pairs with the empty child-scene tuple. The container is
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
    provider_attempts: tuple[SidecarSpawnProviderAttemptRecord, ...]
    provider_outcomes: tuple[SidecarSpawnProviderOutcomeRecord, ...]
    provider_reconciliations: tuple[
        SidecarSpawnProviderReconciliationObservationRecord, ...
    ]
    child_bindings: tuple[dict, ...]
    child_scenes: tuple[SidecarPrepareSpawnAuditChildScene, ...]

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
        # The e1b provider batches: every occurrence-scoped c4b2
        # authorization, c4b2 original outcome, and c4b3a observation
        # row of the same read view, each strictly decoded through its
        # predecessor codec and binding-validated against the batch's
        # own c4b1 requests and its own pair chain. A provider
        # authorization presupposes the batch's own c4b1 request row —
        # and through it the sequence-3 SPAWN INTENT chain — an
        # outcome presupposes its authorization, and an observation
        # presupposes its exact original outcome; every identity is
        # unique and every per-authorization history stays within the
        # frozen c4b3a row bound.
        if (
            type(self.provider_attempts) is not tuple
            or len(self.provider_attempts)
            > SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        if self.provider_attempts and len(self.checkpoints) < (
            _SPAWN_INTENT_SEQUENCE
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        attempt_ids: set[str] = set()
        authorization_ids: set[str] = set()
        provider_keys: set[str] = set()
        for record in self.provider_attempts:
            if type(record) is not SidecarSpawnProviderAttemptRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            request = record.authorization.provider_request
            if request.occurrence_id != self.occurrence_id:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if (
                request.spawn_attempt_id in attempt_ids
                or record.authorization.authorization_id
                in authorization_ids
                or request.provider_idempotency_key in provider_keys
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
            attempt_ids.add(request.spawn_attempt_id)
            authorization_ids.add(record.authorization.authorization_id)
            provider_keys.add(request.provider_idempotency_key)
        if not attempt_ids <= {
            record.request.attempt_id for record in self.spawn_attempts
        }:
            raise ValueError(_SCENE_SHAPE_TEXT)
        if (
            type(self.provider_outcomes) is not tuple
            or len(self.provider_outcomes)
            > SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        outcome_ids: set[str] = set()
        outcome_authorizations: set[str] = set()
        for record in self.provider_outcomes:
            if type(record) is not SidecarSpawnProviderOutcomeRecord:
                raise ValueError(_SCENE_SHAPE_TEXT)
            outcome = record.outcome
            if (
                outcome.occurrence_id != self.occurrence_id
                or outcome.authorization_id not in authorization_ids
                or outcome.outcome_id in outcome_ids
                or outcome.authorization_id in outcome_authorizations
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
            outcome_ids.add(outcome.outcome_id)
            outcome_authorizations.add(outcome.authorization_id)
        if (
            type(self.provider_reconciliations) is not tuple
            or len(self.provider_reconciliations)
            > SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        observation_ids: set[str] = set()
        history_counts: dict[str, int] = {}
        for record in self.provider_reconciliations:
            if type(record) is not (
                SidecarSpawnProviderReconciliationObservationRecord
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
            observation = record.observation
            authorization_id = observation.request.authorization_id
            if (
                observation.request.occurrence_id != self.occurrence_id
                or authorization_id not in outcome_authorizations
                or observation.observation_id in observation_ids
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
            observation_ids.add(observation.observation_id)
            history_counts[authorization_id] = (
                history_counts.get(authorization_id, 0) + 1
            )
            if (
                history_counts[authorization_id]
                > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
        # The e1c binding batch: the complete occurrence-scoped v14
        # child-job binding rows of the same read view as one bounded
        # tuple of plain untrusted 42-column mappings in unit-ordinal
        # order. A binding row presupposes the sequence-4 SPAWN
        # COMPLETED checkpoint its source columns bind, every row
        # carries exactly the frozen column set with exact scalar
        # classes and this occurrence, and no unit ordinal, binding,
        # child, spec, or unit identity repeats across the batch. The
        # rows stay untrusted structural comparison targets: no
        # semantic binding proof runs here.
        if (
            type(self.child_bindings) is not tuple
            or len(self.child_bindings)
            > SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        if self.child_bindings and len(self.checkpoints) < (
            _CHILD_BINDING_SEQUENCE
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        expected_binding_columns = frozenset(_CHILD_BINDING_COLUMNS)
        binding_ordinals: set[int] = set()
        binding_ids: set[str] = set()
        binding_child_ids: set[str] = set()
        binding_spec_ids: set[str] = set()
        binding_unit_ids: set[str] = set()
        previous_binding_ordinal = 0
        for row in self.child_bindings:
            if (
                type(row) is not dict
                or len(row) != len(_CHILD_BINDING_COLUMNS)
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
            for key in row:
                if type(key) is not str:
                    raise ValueError(_SCENE_SHAPE_TEXT)
            if set(row) != expected_binding_columns:
                raise ValueError(_SCENE_SHAPE_TEXT)
            for column in _CHILD_BINDING_TEXT_COLUMNS:
                value = row[column]
                if (
                    type(value) is not str
                    or not value.strip()
                    or len(value) > _CHILD_BINDING_TEXT_MAX_LENGTH
                ):
                    raise ValueError(_SCENE_SHAPE_TEXT)
            for column in _CHILD_BINDING_DIGEST_COLUMNS:
                value = row[column]
                if (
                    type(value) is not str
                    or len(value) != 64
                    or any(char not in _HEX_DIGITS for char in value)
                ):
                    raise ValueError(_SCENE_SHAPE_TEXT)
            for column in _CHILD_BINDING_INT_COLUMNS:
                if type(row[column]) is not int:
                    raise ValueError(_SCENE_SHAPE_TEXT)
            for column in _CHILD_BINDING_BLOB_COLUMNS:
                value = row[column]
                if (
                    type(value) is not bytes
                    or not value
                    or len(value)
                    > SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES
                ):
                    raise ValueError(_SCENE_SHAPE_TEXT)
            if (
                row["occurrence_id"] != self.occurrence_id
                or not 1 <= row["unit_ordinal"]
                <= SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS
                or row["unit_ordinal"] <= previous_binding_ordinal
                or row["unit_ordinal"] in binding_ordinals
                or row["binding_id"] in binding_ids
                or row["child_job_id"] in binding_child_ids
                or row["spec_id"] in binding_spec_ids
                or row["unit_id"] in binding_unit_ids
            ):
                raise ValueError(_SCENE_SHAPE_TEXT)
            previous_binding_ordinal = row["unit_ordinal"]
            binding_ordinals.add(row["unit_ordinal"])
            binding_ids.add(row["binding_id"])
            binding_child_ids.add(row["child_job_id"])
            binding_spec_ids.add(row["spec_id"])
            binding_unit_ids.add(row["unit_id"])
        # The e1d child scenes: one strictly decoded per-child
        # projection-and-ledger view per binding row, paired in exact
        # binding-unit-ordinal order. The pairing fence runs only after
        # the row fence above has proven the exact bounded tuple of
        # plain row mappings, so the zip is bounded and every row
        # lookup is a plain dict access; a scrambled, short, extra, or
        # cross-wired child-scene tuple never reaches the application
        # audit's comparisons.
        if (
            type(self.child_scenes) is not tuple
            or len(self.child_scenes) != len(self.child_bindings)
        ):
            raise ValueError(_SCENE_SHAPE_TEXT)
        for row, child in zip(self.child_bindings, self.child_scenes):
            if type(child) is not SidecarPrepareSpawnAuditChildScene:
                raise ValueError(_SCENE_SHAPE_TEXT)
            if child.child_job_id != row["child_job_id"]:
                raise ValueError(_SCENE_SHAPE_TEXT)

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
        row after the bounded scalar duplicate/length preflight, the
        complete occurrence-scoped spawn-attempt batch after its
        own bounded scalar cardinality/length preflight, and — the
        e1b extension — the complete c4b2 provider
        authorization, c4b2 original-outcome, and c4b3a observation
        batches after their own bounded scalar cardinality/length/
        aggregate preflights, each batch scoped by the occurrence or
        the same read view's own bounded durable association keys
        with every selected row's redundant occurrence binding
        validated against the requested occurrence, so a cross-wired
        related row is typed corruption, never a silently omitted
        row, and — the e1c extension — the complete occurrence-scoped
        v14 child-job binding batch after the same bounded scalar
        cardinality/length/aggregate preflight over each row's unit
        ordinal and four payload BLOB byte lengths, scoped the same
        two-arm way over this read view's own checkpoint keys, copied
        as exact untrusted 42-column structural mappings, and — the
        V3-04V3e1d extension — every referenced child's current
        ``jobs`` projection and complete bounded event ledger, read
        only after the complete binding batch and its local structural
        checks, decoded through the unchanged V3-02 codecs and the
        pure anchored chain validator, with a missing child
        projection and an over-budget child history typed present
        corruption, all inside the same one read transaction and never
        one child input publication byte; the deferred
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
        # The e1b provider batches: the complete occurrence-scoped c4b2
        # authorization, c4b2 original-outcome, and c4b3a observation
        # rows of this same read view, each strictly decoded through
        # its predecessor codec and binding-validated against the
        # batch's own c4b1 requests and its own authorization/outcome
        # pair chain, after the same bounded scalar cardinality/length/
        # aggregate preflight before any payload byte is materialized.
        c4b1_by_attempt_id = {
            record.request.attempt_id: record for record in attempts
        }
        provider_attempts = self._provider_attempt_batch(
            occurrence_id, c4b1_by_attempt_id
        )
        provider_outcomes = self._provider_outcome_batch(
            occurrence_id, provider_attempts
        )
        provider_observations = self._provider_reconciliation_batch(
            occurrence_id, provider_attempts, provider_outcomes
        )
        child_bindings = self._child_binding_batch(occurrence_id, checkpoints)
        # The e1d extension: the referenced child projections and
        # ledgers are read only after the complete binding batch has
        # been fetched and structurally fenced, strictly inside the
        # same read transaction, in deterministic binding-unit-ordinal
        # order.
        child_scenes = self._child_chain_scenes(child_bindings)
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
                provider_attempts=provider_attempts,
                provider_outcomes=provider_outcomes,
                provider_reconciliations=provider_observations,
                child_bindings=child_bindings,
                child_scenes=child_scenes,
            ),
            _SCENE_CONTRACT_TEXT,
        )

    # -- the e1b provider batch reads -------------------------------------------

    def _provider_attempt_batch(
        self,
        occurrence_id: str,
        c4b1_by_attempt_id: dict,
    ) -> tuple[SidecarSpawnProviderAttemptRecord, ...]:
        """The one ordered c4b2 authorization batch of this read view.

        The bounded scalar preflight proves the batch cardinality and
        every payload's UTF-8 byte length — at most 65 byte-length rows
        ordered by unit ordinal, each at most the frozen c4b2 payload
        byte bound, all together at most the frozen aggregate byte
        bound, with ``length(CAST(payload_json AS BLOB))`` measuring
        the encoded bytes SQLite ``length`` would otherwise count as
        Unicode characters — before one payload byte is materialized.
        The batch scope is the requested
        occurrence together with the same read view's own bounded
        durable c4b1 attempt keys, so a row whose redundant occurrence
        column was corrupted toward another registered occurrence while
        its ``spawn_attempt_id`` still binds this view's c4b1 batch is
        selected and rejected, never silently omitted. Every selected
        row's redundant occurrence binding is validated against the
        requested occurrence before decode — a cross-wired row is typed
        fixed-text corruption — and every fetched row is strictly
        decoded through the c4b2 codec's row decoder and then re-proven
        against the same read view's own durable c4b1 request record
        through the repository's frozen verbatim binding predicate, so
        an orphan authorization or an authorization whose embedded c4b1
        semantics drift from its durable request row is present
        corruption, never an observation.
        """

        where, parameters = _occurrence_or_keys_scope(
            occurrence_id, tuple(c4b1_by_attempt_id), "spawn_attempt_id"
        )
        lengths = self._rows(
            "SELECT length(CAST(payload_json AS BLOB)) "
            "FROM daily_review_sidecar_spawn_provider_attempts "
            f"{where} ORDER BY unit_ordinal LIMIT ?",
            parameters + (_PROVIDER_ATTEMPT_READ_LIMIT,),
            limit=_PROVIDER_ATTEMPT_READ_LIMIT,
        )
        if len(lengths) >= _PROVIDER_ATTEMPT_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_ATTEMPT_BATCH_OVERSIZED_TEXT
            )
        aggregate = 0
        for length_row in lengths:
            length = _cell(length_row, 0)
            if (
                type(length) is not int
                or length <= 0
                or length > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES
            ):
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _PROVIDER_ATTEMPT_PAYLOAD_OVERSIZED_TEXT
                )
            aggregate += length
        if aggregate > (
            SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_ATTEMPT_AGGREGATE_MAX_BYTES
        ):
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_ATTEMPT_AGGREGATE_OVERSIZED_TEXT
            )
        if not lengths:
            return ()
        rows = self._rows(
            "SELECT * FROM daily_review_sidecar_spawn_provider_attempts "
            f"{where} ORDER BY unit_ordinal LIMIT ?",
            parameters + (_PROVIDER_ATTEMPT_READ_LIMIT,),
            limit=_PROVIDER_ATTEMPT_READ_LIMIT,
        )
        if len(rows) >= _PROVIDER_ATTEMPT_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_ATTEMPT_BATCH_OVERSIZED_TEXT
            )
        records: list = []
        for row in rows:
            _require_selected_row_occurrence(
                row, occurrence_id, _PROVIDER_ATTEMPT_CORRUPT_TEXT
            )
            record = _strictly(
                lambda value=row: (
                    decode_sidecar_spawn_provider_attempt_row(value)
                ),
                _PROVIDER_ATTEMPT_CORRUPT_TEXT,
            )

            def _bind(
                value: SidecarSpawnProviderAttemptRecord = record,
                attempt: SidecarSpawnAttemptRequestRecord | None = (
                    c4b1_by_attempt_id.get(
                        record.authorization.provider_request.spawn_attempt_id
                    )
                ),
            ) -> None:
                # The frozen repository binding revalidation, verbatim:
                # the authorization must consume the exact durable c4b1
                # request row of this same read view.
                if attempt is None:
                    raise ValueError("orphan provider authorization")
                if not _spawn_provider_request_bound(
                    value.authorization.provider_request, attempt
                ):
                    raise ValueError("unbound provider authorization")

            _strictly(_bind, _PROVIDER_ATTEMPT_CORRUPT_TEXT)
            records.append(record)
        _strictly(
            lambda: _require_unique_provider_attempts(records),
            _PROVIDER_ATTEMPT_DUPLICATE_TEXT,
        )
        return tuple(records)

    def _provider_outcome_batch(
        self,
        occurrence_id: str,
        attempt_records: tuple[SidecarSpawnProviderAttemptRecord, ...],
    ) -> tuple[SidecarSpawnProviderOutcomeRecord, ...]:
        """The one ordered c4b2 original-outcome batch of this view.

        The same bounded scalar preflight over the batch's rows — at
        most 65 byte-length rows ordered by observation time then
        outcome id, each measuring the payload's UTF-8 bytes through
        ``length(CAST(payload_json AS BLOB))`` — where the batch scope
        is the requested occurrence together
        with the same read view's own bounded durable c4b2 authorization
        keys, so a row whose redundant occurrence column was corrupted
        toward another registered occurrence while its
        ``authorization_id`` still binds this view's authorizations is
        selected and rejected, never silently omitted. Every selected
        row's redundant occurrence binding is validated against the
        requested occurrence before decode, then every fetched row is
        strictly decoded through the c4b2 outcome decoder and re-proven
        against the same read view's own decoded authorization record
        through the public c4b3a outcome-binds-attempt predicate, so an
        outcome without its authorization or with drifted copied
        bindings is present corruption, never an observation.
        """

        attempts_by_authorization = {
            record.authorization.authorization_id: record
            for record in attempt_records
        }
        where, parameters = _occurrence_or_keys_scope(
            occurrence_id,
            tuple(attempts_by_authorization),
            "authorization_id",
        )
        lengths = self._rows(
            "SELECT length(CAST(payload_json AS BLOB)) "
            "FROM daily_review_sidecar_spawn_provider_outcomes "
            f"{where} ORDER BY observed_at, outcome_id "
            "LIMIT ?",
            parameters + (_PROVIDER_OUTCOME_READ_LIMIT,),
            limit=_PROVIDER_OUTCOME_READ_LIMIT,
        )
        if len(lengths) >= _PROVIDER_OUTCOME_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_OUTCOME_BATCH_OVERSIZED_TEXT
            )
        aggregate = 0
        for length_row in lengths:
            length = _cell(length_row, 0)
            if (
                type(length) is not int
                or length <= 0
                or length > SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES
            ):
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _PROVIDER_OUTCOME_PAYLOAD_OVERSIZED_TEXT
                )
            aggregate += length
        if aggregate > (
            SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_OUTCOME_AGGREGATE_MAX_BYTES
        ):
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_OUTCOME_AGGREGATE_OVERSIZED_TEXT
            )
        if not lengths:
            return ()
        rows = self._rows(
            "SELECT * FROM daily_review_sidecar_spawn_provider_outcomes "
            f"{where} ORDER BY observed_at, outcome_id "
            "LIMIT ?",
            parameters + (_PROVIDER_OUTCOME_READ_LIMIT,),
            limit=_PROVIDER_OUTCOME_READ_LIMIT,
        )
        if len(rows) >= _PROVIDER_OUTCOME_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_OUTCOME_BATCH_OVERSIZED_TEXT
            )
        records: list = []
        for row in rows:
            _require_selected_row_occurrence(
                row, occurrence_id, _PROVIDER_OUTCOME_CORRUPT_TEXT
            )
            record = _strictly(
                lambda value=row: (
                    decode_sidecar_spawn_provider_outcome_row(value)
                ),
                _PROVIDER_OUTCOME_CORRUPT_TEXT,
            )

            def _bind(
                value: SidecarSpawnProviderOutcomeRecord = record,
                attempt: SidecarSpawnProviderAttemptRecord | None = (
                    attempts_by_authorization.get(
                        record.outcome.authorization_id
                    )
                ),
            ) -> None:
                # The public c4b3a pair-binding predicate over this same
                # read view's own decoded authorization: an orphan
                # outcome or a drifted copied binding rejects.
                if attempt is None:
                    raise ValueError("orphan provider outcome")
                if not sidecar_spawn_provider_outcome_record_binds_attempt(
                    value, attempt
                ):
                    raise ValueError("unbound provider outcome")

            _strictly(_bind, _PROVIDER_OUTCOME_CORRUPT_TEXT)
            records.append(record)
        _strictly(
            lambda: _require_unique_provider_outcomes(records),
            _PROVIDER_OUTCOME_DUPLICATE_TEXT,
        )
        return tuple(records)

    def _provider_reconciliation_batch(
        self,
        occurrence_id: str,
        attempt_records: tuple[SidecarSpawnProviderAttemptRecord, ...],
        outcome_records: tuple[SidecarSpawnProviderOutcomeRecord, ...],
    ) -> tuple[SidecarSpawnProviderReconciliationObservationRecord, ...]:
        """The one ordered c4b3a observation batch of this read view.

        The same bounded scalar preflight over the batch's rows — at
        most 513 byte-length rows in canonical ``(authorization_id,
        provider_observed_at, observation_id)`` order so every
        per-authorization subsequence is already in the frozen c4b3a
        canonical order, each row measuring the payload's UTF-8 bytes
        through ``length(CAST(payload_json AS BLOB))`` — where the
        batch scope is the requested
        occurrence together with the same read view's own bounded
        durable c4b2 authorization keys, so a row whose redundant
        occurrence column was corrupted toward another registered
        occurrence while its ``authorization_id`` still binds this
        view's authorizations is selected and rejected, never silently
        omitted. Every selected row's redundant occurrence binding is
        validated against the requested occurrence before decode, then
        every fetched row is strictly decoded through the c4b3a codec's
        row decoder and re-proven against the same read view's own
        decoded c4b2 pair through the public request-binds-pair
        predicate, so an observation without its exact
        authorization/outcome pair, a cross-wired original outcome, a
        cross-wired redundant occurrence binding, a repeated observation
        identity, or a per-authorization history beyond the frozen c4b3a
        row bound is present corruption, never an observation and never
        a truncated history.
        """

        attempts_by_authorization = {
            record.authorization.authorization_id: record
            for record in attempt_records
        }
        outcomes_by_authorization = {
            record.outcome.authorization_id: record
            for record in outcome_records
        }
        where, parameters = _occurrence_or_keys_scope(
            occurrence_id,
            tuple(attempts_by_authorization),
            "authorization_id",
        )
        lengths = self._rows(
            "SELECT length(CAST(payload_json AS BLOB)) "
            "FROM daily_review_sidecar_spawn_provider_reconciliations "
            f"{where} "
            "ORDER BY authorization_id, provider_observed_at, "
            "observation_id LIMIT ?",
            parameters + (_PROVIDER_RECONCILIATION_READ_LIMIT,),
            limit=_PROVIDER_RECONCILIATION_READ_LIMIT,
        )
        if len(lengths) >= _PROVIDER_RECONCILIATION_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_RECONCILIATION_BATCH_OVERSIZED_TEXT
            )
        aggregate = 0
        for length_row in lengths:
            length = _cell(length_row, 0)
            if (
                type(length) is not int
                or length <= 0
                or length
                > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
            ):
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _PROVIDER_RECONCILIATION_PAYLOAD_OVERSIZED_TEXT
                )
            aggregate += length
        if aggregate > (
            SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_RECONCILIATION_AGGREGATE_MAX_BYTES
        ):
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_RECONCILIATION_AGGREGATE_OVERSIZED_TEXT
            )
        if not lengths:
            return ()
        rows = self._rows(
            "SELECT * FROM "
            "daily_review_sidecar_spawn_provider_reconciliations "
            f"{where} "
            "ORDER BY authorization_id, provider_observed_at, "
            "observation_id LIMIT ?",
            parameters + (_PROVIDER_RECONCILIATION_READ_LIMIT,),
            limit=_PROVIDER_RECONCILIATION_READ_LIMIT,
        )
        if len(rows) >= _PROVIDER_RECONCILIATION_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _PROVIDER_RECONCILIATION_BATCH_OVERSIZED_TEXT
            )
        records: list = []
        for row in rows:
            _require_selected_row_occurrence(
                row, occurrence_id, _PROVIDER_RECONCILIATION_CORRUPT_TEXT
            )
            record = _strictly(
                lambda value=row: (
                    decode_sidecar_spawn_provider_reconciliation_row(value)
                ),
                _PROVIDER_RECONCILIATION_CORRUPT_TEXT,
            )

            def _bind(
                value: SidecarSpawnProviderReconciliationObservationRecord = record,
                attempt: SidecarSpawnProviderAttemptRecord | None = (
                    attempts_by_authorization.get(
                        record.observation.request.authorization_id
                    )
                ),
                outcome: SidecarSpawnProviderOutcomeRecord | None = (
                    outcomes_by_authorization.get(
                        record.observation.request.authorization_id
                    )
                ),
            ) -> None:
                # The public c4b3a pair-binding predicate over this same
                # read view's own decoded c4b2 pair: an orphan
                # observation, a foreign original outcome, or a drifted
                # copied binding rejects.
                if attempt is None or outcome is None:
                    raise ValueError("orphan provider observation")
                if not (
                    sidecar_spawn_provider_reconciliation_request_binds_pair(
                        value.observation.request, attempt, outcome
                    )
                ):
                    raise ValueError("unbound provider observation")

            _strictly(_bind, _PROVIDER_RECONCILIATION_CORRUPT_TEXT)
            records.append(record)
        _strictly(
            lambda: _require_unique_provider_reconciliations(records),
            _PROVIDER_RECONCILIATION_DUPLICATE_TEXT,
        )
        return tuple(records)

    # -- the e1c child binding batch read ---------------------------------------

    def _child_binding_batch(
        self,
        occurrence_id: str,
        checkpoints: tuple[SidecarCheckpointRecord, ...],
    ) -> tuple[dict, ...]:
        """The one ordered v14 child-job binding batch of this read view.

        The bounded scalar preflight proves the batch cardinality,
        every row's unit ordinal, and all four of every row's payload
        BLOB UTF-8 byte lengths — measured through ``length(CAST(... AS
        BLOB))`` — at most 65 scalar rows ordered by unit ordinal, each
        length within the frozen binding byte bound and all lengths
        together within the frozen binding aggregate bound — before one
        payload byte is materialized. The batch scope is the requested
        occurrence together with the same read view's own bounded
        checkpoint keys, so a row whose redundant occurrence column was
        corrupted toward another registered occurrence while its
        ``source_checkpoint_id`` still binds this view's checkpoint
        chain is selected and rejected, never silently omitted. Every
        selected row's redundant occurrence binding is validated
        against the requested occurrence before it is copied, the
        exact 42-column values are materialized cell by cell under the
        SQL origin fence, and the copied batch is fenced for exact
        scalar classes, ordinal order, and identity uniqueness by the
        frozen scene contract — untrusted structural comparison
        targets only. No child ``jobs`` projection or event-chain row
        and no child input publication byte is ever read here, and no
        semantic binding proof runs.
        """

        where, parameters = _occurrence_or_keys_scope(
            occurrence_id,
            tuple(record.checkpoint_id for record in checkpoints),
            "source_checkpoint_id",
        )
        lengths = self._rows(
            "SELECT unit_ordinal, length(CAST(source_payload AS BLOB)), "
            "length(CAST(envelope_payload AS BLOB)), "
            "length(CAST(child_job_snapshot AS BLOB)), "
            "length(CAST(child_input_payload AS BLOB)) "
            "FROM daily_review_sidecar_child_job_bindings "
            f"{where} ORDER BY unit_ordinal LIMIT ?",
            parameters + (_CHILD_BINDING_READ_LIMIT,),
            limit=_CHILD_BINDING_READ_LIMIT,
        )
        if len(lengths) >= _CHILD_BINDING_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _CHILD_BINDING_BATCH_OVERSIZED_TEXT
            )
        aggregate = 0
        for length_row in lengths:
            ordinal = _cell(length_row, 0)
            if (
                type(ordinal) is not int
                or not 1
                <= ordinal
                <= SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS
            ):
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _CHILD_BINDING_CORRUPT_TEXT
                )
            for index in range(1, 5):
                length = _cell(length_row, index)
                if (
                    type(length) is not int
                    or length <= 0
                    or length
                    > SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES
                ):
                    raise SidecarPrepareSpawnAuditReadCorruption(
                        _CHILD_BINDING_PAYLOAD_OVERSIZED_TEXT
                    )
                aggregate += length
        if aggregate > (
            SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_AGGREGATE_MAX_BYTES
        ):
            raise SidecarPrepareSpawnAuditReadCorruption(
                _CHILD_BINDING_AGGREGATE_OVERSIZED_TEXT
            )
        if not lengths:
            return ()
        rows = self._rows(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            f"{where} ORDER BY unit_ordinal LIMIT ?",
            parameters + (_CHILD_BINDING_READ_LIMIT,),
            limit=_CHILD_BINDING_READ_LIMIT,
        )
        if len(rows) >= _CHILD_BINDING_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _CHILD_BINDING_BATCH_OVERSIZED_TEXT
            )
        copied: list = []
        for row in rows:
            _require_selected_row_occurrence(
                row, occurrence_id, _CHILD_BINDING_CORRUPT_TEXT
            )
            copied.append(
                _compare(
                    lambda value=row: {
                        column: _cell(value, column)
                        for column in _CHILD_BINDING_COLUMNS
                    }
                )
            )
        _strictly(
            lambda: _require_unique_child_bindings(copied),
            _CHILD_BINDING_DUPLICATE_TEXT,
        )
        return tuple(copied)

    # -- the e1d child current-chain reads ---------------------------------------

    def _child_chain_scenes(
        self,
        child_bindings: tuple[dict, ...],
    ) -> tuple[SidecarPrepareSpawnAuditChildScene, ...]:
        """The referenced children's decoded scenes, in binding order.

        Reads exactly one current ``jobs`` projection and one complete
        bounded ordered event ledger per selected binding row — never
        an unbounded join or cross-product, all values bound, only
        fixed SQL identifiers and clauses interpolated — strictly
        inside the same read transaction, in deterministic
        binding-unit-ordinal order, and only after the caller's
        complete binding batch has been fetched and structurally
        fenced. The frozen total child-event ceiling — overflow probes
        included — is enforced across the whole batch while every
        child read stays inside the one transaction.
        """

        scenes: list = []
        total_event_rows = 0
        for row in child_bindings:
            scene, fetched = self._child_scene(row["child_job_id"])
            scenes.append(scene)
            total_event_rows += fetched
            if total_event_rows > SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS:
                raise SidecarPrepareSpawnAuditReadCorruption(
                    _CHILD_LEDGER_OVERSIZED_TEXT
                )
        return tuple(scenes)

    def _child_scene(
        self,
        child_job_id: str,
    ) -> tuple[SidecarPrepareSpawnAuditChildScene, int]:
        """One referenced child's decoded scene and fetched row count.

        The projection decodes through the unchanged V3-02C1 snapshot
        decoder and the ledger through the unchanged V3-02C2 event
        decoder plus the pure anchored chain validator proving anchor,
        adjacency, identity, continuity, and head-projection agreement
        — never a weaker duplicate codec. A missing child projection
        is typed present corruption, never absence; the per-child
        fetch is bounded at the frozen event budget plus one row, so
        the 65th row is itself the overflow probe and an oversized
        child history is the typed no-proof unsupported-history
        outcome, never a truncated view.
        """

        job_row = self._row(
            "SELECT * FROM jobs WHERE job_id = ?", (child_job_id,)
        )
        if job_row is None:
            raise SidecarPrepareSpawnAuditReadCorruption(_CHILD_JOB_MISSING_TEXT)
        projection = _strictly(
            lambda: decode_job_snapshot(job_row),
            _CHILD_SNAPSHOT_CORRUPT_TEXT,
        )
        event_rows = self._rows(
            "SELECT * FROM job_transition_events WHERE job_id = ? "
            "ORDER BY sequence LIMIT ?",
            (child_job_id, _CHILD_EVENT_READ_LIMIT),
            limit=_CHILD_EVENT_READ_LIMIT,
        )
        if len(event_rows) >= _CHILD_EVENT_READ_LIMIT:
            raise SidecarPrepareSpawnAuditReadCorruption(
                _CHILD_LEDGER_OVERSIZED_TEXT
            )
        records = _strictly(
            lambda: [decode_job_transition_event(row) for row in event_rows],
            _CHILD_LEDGER_CORRUPT_TEXT,
        )
        _strictly(
            lambda: validate_transition_chain(
                child_job_id, records, projection
            ),
            _CHILD_LEDGER_CORRUPT_TEXT,
        )
        scene = _strictly(
            lambda: SidecarPrepareSpawnAuditChildScene(
                child_job_id=child_job_id,
                current_projection=projection,
                transition_events=tuple(records),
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


def _require_unique_provider_attempts(attempts: list) -> None:
    """Fence the authorization batch's uniqueness; raise on any repeat.

    Pure comparison over already-decoded records only: every
    authorization id, provider idempotency key, and c4b1 attempt id
    must be unique across the whole bounded batch.
    """

    authorization_ids: set[str] = set()
    provider_keys: set[str] = set()
    attempt_ids: set[str] = set()
    for record in attempts:
        request = record.authorization.provider_request
        if (
            record.authorization.authorization_id in authorization_ids
            or request.provider_idempotency_key in provider_keys
            or request.spawn_attempt_id in attempt_ids
        ):
            raise ValueError("repeated provider authorization identity")
        authorization_ids.add(record.authorization.authorization_id)
        provider_keys.add(request.provider_idempotency_key)
        attempt_ids.add(request.spawn_attempt_id)


def _require_unique_provider_outcomes(outcomes: list) -> None:
    """Fence the outcome batch's uniqueness; raise on any repeat.

    Pure comparison over already-decoded records only: every outcome id
    is unique and every authorization carries at most its one immutable
    original outcome.
    """

    outcome_ids: set[str] = set()
    authorization_ids: set[str] = set()
    for record in outcomes:
        outcome = record.outcome
        if (
            outcome.outcome_id in outcome_ids
            or outcome.authorization_id in authorization_ids
        ):
            raise ValueError("repeated provider outcome identity")
        outcome_ids.add(outcome.outcome_id)
        authorization_ids.add(outcome.authorization_id)


def _require_unique_provider_reconciliations(observations: list) -> None:
    """Fence the observation batch's structure; raise on any repeat.

    Pure comparison over already-decoded records only: every
    observation id is unique across the whole bounded batch and every
    authorization's observation count stays within the frozen c4b3a
    per-authorization history bound.
    """

    observation_ids: set[str] = set()
    history_counts: dict[str, int] = {}
    for record in observations:
        observation = record.observation
        authorization_id = observation.request.authorization_id
        if observation.observation_id in observation_ids:
            raise ValueError("repeated provider observation identity")
        observation_ids.add(observation.observation_id)
        history_counts[authorization_id] = (
            history_counts.get(authorization_id, 0) + 1
        )
        if (
            history_counts[authorization_id]
            > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
        ):
            raise ValueError("provider history beyond the frozen bound")


def _require_unique_child_bindings(rows: list) -> None:
    """Fence the binding batch's structure; raise on any repeat.

    Pure comparison over already-copied row mappings only: every unit
    ordinal stays strictly ascending, and every binding id, child job,
    spec, and unit identity is unique across the whole bounded batch.
    """

    previous_ordinal = 0
    binding_ids: set[str] = set()
    child_job_ids: set[str] = set()
    spec_ids: set[str] = set()
    unit_ids: set[str] = set()
    for row in rows:
        ordinal = row["unit_ordinal"]
        if (
            ordinal <= previous_ordinal
            or row["binding_id"] in binding_ids
            or row["child_job_id"] in child_job_ids
            or row["spec_id"] in spec_ids
            or row["unit_id"] in unit_ids
        ):
            raise ValueError("repeated child binding identity")
        previous_ordinal = ordinal
        binding_ids.add(row["binding_id"])
        child_job_ids.add(row["child_job_id"])
        spec_ids.add(row["spec_id"])
        unit_ids.add(row["unit_id"])


def _occurrence_or_keys_scope(
    occurrence_id: str, keys: tuple[str, ...], column: str
) -> tuple[str, tuple]:
    """Build one provider batch scope: the occurrence or its keys.

    The frozen two-arm scope of each provider batch read: the requested
    occurrence **or** any of the same read view's own bounded durable
    association keys — the c4b1 attempt ids for the authorization
    batch, the authorization ids for the outcome and observation
    batches — because a row whose redundant occurrence column was
    corrupted toward another registered occurrence while its
    association key still binds this read view's chain would be
    silently omitted by an occurrence-only scope, and the loaded
    history would silently exclude a related durable fact. The keys are
    already strictly decoded values of this same read view, bounded by
    the frozen batch bounds; the clause interpolates only the fixed
    column name and one ``?`` placeholder per key, never a value, and
    the empty-key shape degenerates to the occurrence-only scope.
    """

    if not keys:
        return "WHERE occurrence_id = ?", (occurrence_id,)
    placeholders = ",".join("?" for _ in keys)
    return (
        f"WHERE occurrence_id = ? OR {column} IN ({placeholders})",
        (occurrence_id, *keys),
    )


def _require_selected_row_occurrence(
    row, occurrence_id: str, text: str
) -> None:
    """Validate one selected provider row's redundant occurrence binding.

    Every row selected by the two-arm batch scope — a row selected
    through the association-key arm included — must carry the requested
    occurrence in its redundant occurrence column, so a cross-wired row
    whose durable association key still binds this read view's chain is
    typed fixed-text corruption before it is decoded, never a silently
    omitted row and never a partial batch. The read-channel column
    access and comparison run under the SQL origin fence, so a hostile
    row object whose access or comparison raises becomes the one typed
    read-unavailable failure instead of a leaked class or text.
    """

    if _compare(lambda: _cell(row, "occurrence_id")) != occurrence_id:
        raise SidecarPrepareSpawnAuditReadCorruption(text)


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
