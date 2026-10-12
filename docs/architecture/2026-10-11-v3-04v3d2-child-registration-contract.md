# V3-04V3d2 future child DomainJob registration contract

Status: **FROZEN PLAN — characterization implementation pending**
Date: 2026-10-11
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `0349a0818fe75e9e94effc4c3b198e3187cc3e68` (PR #382)
Plan, acceptance and independent review: Codex
Characterization implementation: Claude Code, operator-configured model

## Decision and present boundary

This slice freezes the transaction, data, replay and failure contract for a
**future** durable registration of the child jobs projected by V3-04V3d1. It
adds only hermetic characterization and interim scope guards for existing
behavior. It does not register or create a child `DomainJob`, change a schema,
add a write API, or alter production behavior. The future registration is a
separate reviewed PR and remains unauthorized here.

The genuine c4c2 `COMMITTED` result means exactly one current-parent-fenced
sequence-4 SPAWN COMPLETED checkpoint for a nonempty c4c1 `ALL_ACCEPTED`
inventory. Each c4b3b proof establishes accepted spawn effect for one canonical
c4a descriptor unit and its exact justified opaque external handle. c4d1
projects one stable prospective `JobIdentity` and specification per unit. These
facts do not mean that an agent ran, an output exists, a child job was scheduled,
the parent finished, or the run is GREEN. A c4d1 spec is copyable pure data and
never write authority. A future registration must revalidate the original
genuine c4c2 object, reproject the **complete** ordered set, and prove its
equality to the proposed set. A caller may not supply a subset or override a
unit, handle, identity or source checkpoint.

## Future atomic registration boundary

The future authority must be one bounded application command through one
repository-owned `BEGIN IMMEDIATE` transaction on the isolated V3 store. Its
new-write entry will carry the genuine completion, a complete materialized
input evidence set and a separately authorized job-envelope policy decision;
it must not accept a bare c4d1 spec as authority. A separate strict read-only
resolver may recover a previously committed batch after a restart. Exact API
names and implementation stay for the later PR, but these invariants are fixed:

1. Bound before any write: at most the predecessor c4c1 64 units; exact
   descriptor-order membership; one distinct spec, identity, proof and handle
   per unit; complete canonical source and input evidence. Reprove the genuine
   c4c2/c4c1/c4b3b relation, not just hashes or caller assertions.
2. Under the same transaction, strictly decode the registered occurrence,
   immutable parent identity and complete job-event/checkpoint chains. For a
   **new** registration, require the parent to be currently RUNNING under the
   exact claim token and attempt at the command time, with the same strict
   schedule/lease/deadline fences as the sequence-4 append. Require the current
   checkpoint head to be the exact c4c2 sequence 4; a historical slot 4 beneath
   sequence 5+ cannot authorize new children. The transaction must serialize
   against parent reclaim, terminal transition, checkpoint advancement and a
   rival registration. Pre-transaction read-only proof is advisory only.
3. Insert every child `jobs` projection and every immutable binding row in one
   transaction; commit all units or none. No child is claimable between rows.
   Unique job id, job idempotency key, occurrence/unit and source binding must
   reject collisions. The exact persisted `DomainJob` snapshot and binding
   rows are the replay truth; a matching id alone is insufficient.
4. A complete exact replay is read-only and may be recognized after the parent
   advances or its lease changes, provided the current durable parent chain
   and all child/binding rows still validate and the original complete source,
   envelope and input evidence match byte for byte. If the caller still has
   the original genuine completion, it may be compared directly. After a
   restart under a head beyond sequence 4, c4c2 cannot mint a new genuine
   result from that historical slot; the resolver must instead prove the
   persisted source and complete batch against immutable durable evidence, or
   fail closed. That resolver grants no new-write authority. Replay never
   creates a missing row, renews a lease, or upgrades a child state. A
   different request or a partly present batch is conflict/corruption, never
   an opportunity to fill holes. An initially advanced parent with no
   complete recorded batch cannot start one.
5. Return success only after the commit is known or an exact complete replay is
   proven. If commit outcome is unknown, perform one bounded strict read of the
   whole batch and parent lineage. Exact full match proves committed; absence,
   partial rows, conflict, corruption, advancement without matching rows, or
   unavailable read remains unknown/fail closed. No blind retry, cleanup,
   replacement, or provider call follows an uncertain commit.

The existing `CandidateStore` exposes both repositories on one connection, but
`JobRepository.create` and `DailyReviewSidecarRepository.append_checkpoint`
each own `BEGIN IMMEDIATE` and `COMMIT`. Sequential calls cannot implement an
all-unit transaction or atomically fence parent and children. `jobs` has only
generic identity, status, scheduling, input and lifecycle columns; it has no
parent/checkpoint/unit/proof/handle relation. The c4d1 values carry no
`scheduled_at`, `deadline_at`, `max_attempts`, `created_at`, dereferenceable
`input_ref` or `input_hash`. Current APIs therefore cannot honestly implement
registration. Calling `JobRepository.create` in a loop would leave partial
children after a later failure, even though each individual create is atomic.

## Minimum future seam and data contract

A later schema migration and repository method must provide one transaction
owner that can strictly read the parent and c4 evidence, validate the current
fence, insert the complete batch and resolve exact replay. Existing public
`create` and `append_checkpoint` must not be nested or composed to pretend this
seam exists. The minimal additive persistent relation is an immutable per-unit
registration binding with unique `(occurrence_id, unit_id)` and unique
`child_job_id`, references to the parent occurrence, exact sequence-4
checkpoint and child `jobs` row, and stored contract/version plus descriptor,
inventory, spec, proof and accepted-handle evidence. The binding must also
persist the complete chosen job-envelope fingerprint and the exact immutable
input evidence (`input_ref`, SHA-256 `input_hash`, and a durable canonical
payload or a separately proven immutable content-addressed artifact). It must
bind the accepted handle *in the input evidence*, not merely in an adjacent
metadata field. A digest without bytes or a proven immutable resolver is not
dereferenceable input. The `jobs` snapshot and binding must compare exactly on
replay, including `created_at` and every envelope field. A batch marker is
optional only if exact descriptor membership and full set completeness can be
proved from immutable rows under the same transaction; no partial batch may be
interpreted as success. The migration must declare indexes, foreign keys,
shape/version checks, strict decoding and an upgrade path before any writer is
exposed. No current table or generation supplies this relation.

The envelope decision belongs to a later **deterministic application policy**,
not c4d1, the provider, Prefect, a scheduler, a copied spec, or the generic
`JobRepository`. That policy must choose and persist explicit UTC
`created_at`, `scheduled_at`, `deadline_at`, positive `max_attempts`, and input
materialization from the exact accepted handle and unit/output contract. It
must satisfy V3-02 `DomainJob` constraints and a defined child deadline, without
borrowing the parent deadline or inventing retries by default. Admission,
capacity, fairness, defer/rotation and retry/backoff remain separate #229
decisions; no numeric values or queue precedence are chosen here. A valid
registration does not imply admission or immediate claim.

## Error, migration and rollback semantics

Input forgery, missing/UNKNOWN/rejected unit, mixed or empty inventory,
unmaterialized input, invalid envelope and stale parent/sequence-4/ownership
are typed no-write rejections. Same identity with different content and
partly present registrations are typed conflicts/corruption. Known SQL rollback
with no commit is distinct from reported commit uncertainty; unavailable or
corrupt resolution is never collapsed into absence. No failure mints a child
success fact or a SYSTEM trading halt. Future error classification must keep
task/occurrence/provider/store scope separate and use fixed value-free messages:
no token, handle, payload, path or hostile exception text may leak.

V3-04V3d2 itself has no migration and rolls back by reverting its ADR/tests.
For the future writer, additive isolated-store migration must preserve old
rows, refuse malformed/foreign/V2 stores, and make pre-migration V3 rows
readable without fabricating child bindings. If a future writer must be rolled
back, disable that writer while retaining committed `jobs` and binding rows for
audit; do not delete or reinterpret them. No V2/live DB or `data/` move, rename,
replacement or backfill is authorized. V3-10 alone decides production cutover.

## Characterization and acceptance for this PR

Claude Code may add one narrow hermetic test module and only indispensable
test-local helpers. Tests should prove the current c4d1 projection is pure and
complete, its specs lack job-envelope/input fields, `DomainJob` cannot be
constructed without those fields, generic `JobRepository.create` commits one
job at a time and a subsequent collision does not roll back a prior create,
and current sidecar/job schemas and public APIs have no child binding or batch
registration seam. Use only generic scheduled test jobs in `tmp_path` V3 stores
when demonstrating repository behavior; **do not create a child job**, call
providers, run an Agent or access `data/`. Prefer behavior checks over copying
implementation text; a narrow AST/schema guard may freeze the absent write
surface until the later migration PR deliberately updates it. Never use a fake
spec as a registration command. Existing c4 predecessor and V3-02 behavior
must remain unchanged.

Codex reviews the exact diff and independent local evidence. Findings return
to the same Claude Code session until Codex records PASS. Required checks:
focused new test plus affected predecessor/V3-02 suites, all V3 tests,
characterization, changed-file Ruff/compile/diff and full suite where locally
available. Exact-final-head Linux CI `focused-tests`, `v3-characterization`
and `full-suite` must all be green before merge to `v3`. Only then update
#143/#181 with the narrow semantic ledger and evidence, fast-forward the clean
primary `v3`, delete this feature branch, and safely dispose of this task
worktree if protection and `data/` constraints permit. Do not touch older
`bd0e`, `ff1a` or `3b5e` worktrees.

Still unconsumed: actual child `DomainJob` creation/persistence/transition;
AgentTask/AgentResult, output validation, sequence 5+, COLLECT/FINALIZE, parent
finish, #260 global completeness/GREEN, #229 admission/fairness/capacity/retry,
all concrete adapters, Product Control/Prefect/scheduler/UI/runtime,
V2/production/cutover, and every trading/research/risk/approval/execution
semantic. Neither parent issue closes from this characterization.

## Codex independent implementation review — PASS

Reviewed exact implementation commit `b4b19ea8601950862bfd72af523d4cf7c2ac8997`
after one same-session Claude Code revision. The initial guard overconstrained
unrelated future tables and public methods; R1 narrowed it to the specific
child-registration seam and placed two behavior checks in the V3
characterization marker. Codex independently inspected the final test file and
diff and records **PASS**. Claude Code implemented the test file and did not
self-approve. Its permission gate denied local test/commit commands, so Codex
ran validation and committed the supplied implementation.

Independent local evidence at the reviewed implementation: new suite 29 passed;
affected c4d1/c4c2/c4c1/c4b3b and V3-02/sidecar selection 739 passed, 7
skipped; all V3 files 5,001 passed, 10 skipped; the two marked new
characterization checks passed. Changed-file Ruff, compilation and diff/scope
checks passed. The Windows run of the CI focused selection had 466 passed and
two path-separator failures in unchanged `tests/test_delegation.py`; the general
characterization collection on Windows also cannot import four unchanged
POSIX-only modules requiring `fcntl`. These are not green Windows full-suite
claims. Exact-final-head Linux PR CI for `focused-tests`,
`v3-characterization` and `full-suite` remains mandatory before merge.
