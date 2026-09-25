# V3 contracts

Status: V3 implementation contract. The Candidate portion is executable in
`trader/domain/`, V3-01B adds an isolated Candidate persistence rehearsal
store in `trader/persistence/` (dedicated SQLite file, no production
authority), V3-01C adds the pure candidate required-action projection in
`trader/domain/candidate_actions.py`, V3-01D adds the pure workflow
occurrence audit projection in `trader/domain/occurrence_projection.py`,
V3-01E1 adds the pure legacy V2 candidate-export parser in
`trader/compat/`, V3-01E2a extracts the shared legacy identity/state
proof single source of truth (behavior-preserving), V3-01E2b1 adds the
frozen V2 comparison result contracts, and V3-01E2b2 adds the
deterministic comparison engine `compare_v2_export_with_candidates` in
`trader/compat/`. V3-02A adds the pure error-taxonomy contracts
(`ErrorClass`, `ErrorScope`, `ErrorClassification`) in the isolated
`trader/jobs/` package, V3-02B1 adds the immutable DomainJob
snapshot contracts (`JobStatus`, `JobSubjectType`, `JobIdentity`,
`DomainJob`) in the same package, and V3-02B2 adds the pure lifecycle
transition kernel over those snapshots (`JobTransitionKind`,
`JobTransition`, `JobTransitionResult`, `apply_job_transition`, and
the typed secret-safe rejection classes) in
`trader/jobs/job_transitions.py`. V3-02C1 adds the isolated scheduled-job
snapshot store: the store's schema v2 (`jobs` current-projection table
plus the exact `(2, "job-store-v1")` ledger entry) with an additive,
transactional v1 -> v2 migration and the narrow create/read
`JobRepository`, exposed only through `CandidateStore.job_repository()`.
V3-02C2 adds the atomic transition/event authority (schema v3),
V3-02C3a the owned-lease renewal edge (schema v4 marker), V3-02C3b the
exact-job expired-lease reclaim edge (schema v5 marker), and V3-02C3c
the deadline/due read scan and idempotent cross-row atomic selection
with the `job_due_selections` ledger (schema v6), each in its own
section below. V3-03A adds the immutable, versioned cognitive
request/result evidence contracts (`AgentTask`, `AgentResult`, their
nested frozen records, and the `AgentBackend` Protocol) in the
isolated `trader/agents/` package, in its own section below.
Legacy V2 database reads and runtime routing stay pending and isolated
from production.

The 2026-09-18 plan alignment adds planning-only sections for V3-04V
(deterministic daily-review-sidecar mechanics), L-015 (operational versus
semantic outcome duality), and L-014 (decision evidence and replay). They
state contracts for later slices; none of them is implemented, and none of
them modifies any completed contract in this document.

These shapes define boundary ownership. Field names and serialization versions
are finalized in their implementation phase. They do not authorize schema or
runtime changes in V3-00.

## Candidate

```text
Candidate
  candidate_id: opaque stable id
  workflow_id: legacy occurrence lineage
  candidate_key: legacy per-run key
  market_id / event_id
  state: CandidateState
  terminal_reason: optional typed reason
  version: monotonic integer
  strategy_id: optional
  approval_fingerprint: optional
  created_at / updated_at
```

Legacy import identity defaults to `(workflow_id, candidate_key)` and assigns a
new opaque `candidate_id`. Market ID cannot be the aggregate key because one
market may have multiple immutable lineages; strategy ID is unavailable for
normal no-trade candidates.

Candidate transitions use expected-version optimistic concurrency inside a
SQLite transaction. Each transition records an immutable event schema version,
idempotency key, input fingerprint, evidence/artifact hashes, originating
job/attempt, prior/result state, and safe error metadata. Same key/same semantic
input is replay-safe; same key/different input is a conflict.

The main lifecycle is the one approved in #143:

```text
DISCOVERED → T24_RESEARCH_PENDING → T24_RESEARCH_VALID → T24_FINALIZED
→ T2_SCHEDULED → T2_RESEARCH_PENDING → T2_FINALIZED
→ NO_TRADE | TRADE_ELIGIBLE → EXECUTION_PENDING
→ EXECUTED | REJECTED | REMOTE_UNKNOWN → SETTLED → REVIEWED
```

Terminal capital outcomes may still acquire settlement/review evidence. They do
not become trade-eligible again without a new immutable lineage and approved
transition contract.

The executable transition table also makes the fail-closed branches explicit:

- any research/finalization state may become `NO_TRADE` with a typed reason;
  `TRADE_ELIGIBLE` may also fail closed to `NO_TRADE` when the immutable
  candidate becomes invalid before submission (for example stale price,
  failed preflight, or invalidated approval), and then only `REVIEWED`;
- `TRADE_ELIGIBLE` requires an immutable strategy ID;
- `EXECUTION_PENDING` requires the strategy ID and exact approval fingerprint;
- `REJECTED` can only advance to `REVIEWED`;
- `REMOTE_UNKNOWN` cannot return to `EXECUTION_PENDING`; reconciliation may
  resolve it to `EXECUTED` or `REJECTED`, without a second submission;
- `EXECUTED` advances through `SETTLED` to `REVIEWED`.

The V3-01A implementation is a pure domain package. It is not imported by the
V2 CLI, storage, automation, risk, approval, or execution paths. Repository
compare-and-swap and idempotent replay are introduced in the isolated V3 store
phase; production authority remains V2 until V3-10.

## Isolated Candidate store (V3-01B)

V3-01B implements Candidate truth persistence in `trader/persistence/` as a
completely isolated V3-only SQLite store. It is pre-cutover rehearsal
infrastructure, not production routing, and holds no production authority:
production truth remains V2 until V3-10.

Store isolation is physical and fail-closed in every mode, not only pytest:

- the store opens only an explicit caller-supplied path — there is no default
  production path and no `AUTO_POLYMARKET_DB_PATH` fallback;
- the canonical live V2 `data/trader.db` path, including symlink aliases, is
  refused before the file is opened or written;
- V2-shaped, foreign-application, mixed-marker, malformed, and newer-schema
  files are rejected on open;
- the file carries a dedicated `PRAGMA application_id` (`0x56334331`, ASCII
  `"V3C1"`) and its own `v3_schema_migrations` ledger, fully separate from
  `trader/schema.sql`, `trader/migrations.py`, `CURRENT_SCHEMA_VERSION`, and
  the existing V2 `Storage`, which are untouched;
- a valid V3 `application_id` never classifies a file by a generic table name
  alone: future V3 financial tables are permitted, and open validates the
  required candidate table/column/unique-key shapes and the ledger version.

Repository semantics: `candidates` is the current projection (immutable
identity, unique `(workflow_id, candidate_key)`, state, terminal reason,
version, strategy/approval fields, origin kind, timestamps); the immutable
`candidate_events` log records the event schema version, prior/result
state+version, idempotency key, full semantic command fingerprint, input
fingerprint, content-addressed evidence, actor/time/job/attempt/occurrence,
and terminal/strategy/approval data under unique
`(candidate_id, idempotency_key)` and `(candidate_id, result_version)` keys.
Every transition runs in `BEGIN IMMEDIATE`, re-reads the current state inside
the transaction, applies the `trader.domain` transition rules,
compare-and-swaps the expected version, and appends the event atomically.
Same candidate/idempotency key with the same semantic input returns the
originally recorded `TransitionResult` even when actor, time, attempt, or
expected_version differ on retry or the aggregate has since advanced; the
same key with different semantic input raises a typed conflict; a distinct
stale command raises `CandidateVersionConflict` and leaves the projection
and event log unchanged.

Legacy import never opens or reads a V2 database. It accepts only a typed
record representing one content-addressed immutable export row and persists
source ref/hash plus canonical record JSON and semantic fingerprint for
audit. Stable candidate ids are derived deterministically from a
collision-safe canonical serialization of `(workflow_id, candidate_key)`,
never delimiter concatenation. Imports with incomplete identity/state proof,
an invalid snapshot, conflicting lineage, or a `TRADE_ELIGIBLE`/
`EXECUTION_PENDING` claim become `legacy_unresolved` without creating an
authoritative candidate. Exact source replay is safe; the same source ref
with a changed hash or semantic record is a typed conflict whose export is
quarantined; multiple different exports proving the same snapshot link to
one candidate. A resolved imported candidate may support audit/progression,
remote reconciliation, settlement, and review, but the repository permanently
forbids it from transitioning into `TRADE_ELIGIBLE` or
`EXECUTION_PENDING` — a fresh native lineage is required.

## Candidate required-action projection (V3-01C)

V3-01C adds `project_candidate_required_action(candidate)` in
`trader/domain/candidate_actions.py`: a pure, candidate-local projection from
a V3 `Candidate` aggregate onto the candidate's next required action, using
the exact existing V2 `required_action` vocabulary (`research_t24`,
`wait_t2`, `research_t2`, `approve_trade`, `investigate`, `none`) exposed as
the `CandidateRequiredAction` enum.

The mapping is an explicit table keyed by every `CandidateState`, asserted
exhaustive at import time and by tests:

```text
DISCOVERED           -> research_t24
T24_RESEARCH_PENDING -> research_t24
T24_RESEARCH_VALID   -> research_t24 (compat entry re-runs the T24 command so
                                      deterministic finalization can continue;
                                      it must not imply more research evidence
                                      is fabricated)
T24_FINALIZED        -> wait_t2
T2_SCHEDULED         -> wait_t2
T2_RESEARCH_PENDING  -> research_t2
T2_FINALIZED         -> research_t2  (compat entry re-runs the T2 command so
                                      deterministic preflight/eligibility can
                                      continue; never approve early)
NO_TRADE             -> none
TRADE_ELIGIBLE       -> approve_trade
EXECUTION_PENDING    -> none
EXECUTED             -> none
REJECTED             -> none
REMOTE_UNKNOWN       -> investigate
SETTLED              -> none
REVIEWED             -> none
```

Only `TRADE_ELIGIBLE` projects `approve_trade`, and `NO_TRADE` stays `none`
even when an unrelated sibling is trade-eligible, because the function's only
input is the `Candidate` itself — no workflow/sibling view, clock,
filesystem, database, config, or service. A non-Candidate argument, including
duck-typed V2 workflow rows, fails closed with `TypeError`.

V3-01C is isolated and read-only. The projection is exported from
`trader/domain/__init__.py` and is not imported by any V2 production module
(`trader/operations.py`, CLI, automation, storage, risk, approval, execution,
dashboard). Nothing is wired, routed, or persisted in this phase; the
workflow occurrence projection (V3-01D, below) and legacy V2 reads remain
later V3-01 work.

## Workflow occurrence projection (V3-01D)

V3-01D adds `project_workflow_occurrence(workflow_id, candidates)` in
`trader/domain/occurrence_projection.py`: a pure, immutable audit projection
of one workflow occurrence's candidate snapshot. The only inputs are the
workflow id and the candidate iterable, so clocks, the filesystem, the
database, config, and services cannot influence the result; the iterable is
materialized exactly once (single-pass generators are supported).

The projection is deterministic and evidence-preserving:

- each candidate becomes a frozen `OccurrenceCandidateView` and the views are
  sorted by `(candidate_key, candidate_id)`, copying identity, state,
  version, timestamps, terminal reason, strategy id, and approval
  fingerprint exactly;
- each view's `required_action` is delegated to
  `project_candidate_required_action` for that candidate only — sibling
  state never bleeds (#130/#132);
- `state_counts` and `action_counts` are exhaustive immutable
  `CandidateStateCount`/`CandidateActionCount` buckets in declaration order,
  zeros included.

Every frozen record fails closed on direct construction: count fields must
be real non-negative integers (`bool` and non-integer numerics are rejected,
so `True` can never pose as `1`), and every state bucket and every action
bucket must exactly match the candidate views — a forged record cannot
redistribute per-state/per-action counts behind a correct grand total.
Non-`Candidate` items (including duck-typed V2 workflow rows), candidates of
another workflow, and duplicate `candidate_id`/`candidate_key` values fail
closed; an empty occurrence is valid.

There is deliberately no workflow-level `required_action`, pending action,
stage, or candidate selector: an occurrence groups candidates for audit and
scheduling only and never decides another candidate's state or action.
V3-01D performs no legacy V2 reads, persistence, or wiring — those follow in
V3-01E — and no V2 production module imports the projection. Production
authority remains V2 until V3-10.

## Legacy V2 export parser (V3-01E1)

V3-01E1 adds `parse_v2_candidate_export(payload, expected_sha256)` in the
isolated `trader/compat/` package: a pure bytes-in/DTO-out boundary that
turns one content-addressed legacy V2 candidate export into frozen
observation records. The parser performs no path, file, database,
environment, config, artifact, or service access, imports no V2
production module, and is imported by no V2 production module; under
`trader.persistence` it imports only the exact `legacy_import` and
`serialization` modules — never repository, store, or database siblings.
Production authority remains V2 until V3-10.

Every structured level is exact and fail-closed: the payload must be
`bytes` whose exact SHA-256 equals the caller-supplied lowercase digest;
the UTF-8 JSON must be well formed with no duplicate object keys; the
envelope carries exactly `$schema` (the versioned
`v3.compat.v2-candidate-export.v1` constant), a nonblank `export_id`, a
canonical UTC `exported_at`, and a `records` list; each record carries
exactly `legacy` and `observed_required_action`; and `legacy` must carry
the exact field set emitted by `legacy_record_json`, rebuild as the
existing `LegacyCandidateExport`, and carry a `snapshot_hash` equal to
the recomputed `legacy_semantic_fingerprint`. Duplicate `source_ref`
values and duplicate proven nonblank `(workflow_id, candidate_key)`
pairs are rejected.

The parsed export carries the exact verified payload digest as immutable
`payload_sha256` provenance — a lowercase SHA-256 hex value validated on
construction — so comparison evidence can be bound to the exact export
bytes. Each `V2CandidateObservation` enforces the snapshot invariant
itself on construction: direct construction with a legacy record whose
`snapshot_hash` diverges from its recomputed
`legacy_semantic_fingerprint` fails closed, not only the parser path.

Known-valid `CandidateState`, `TerminalReason`, and canonical UTC
timestamps become the existing domain types; nullable or invalid scalar
identity/state/version/time evidence stays preserved verbatim — never
inferred or repaired — so the later repository import can classify it as
`legacy_unresolved`; structural invalidity fails closed.
`observed_required_action` is carried as a string or null and is not
interpreted in E1. The deterministic V2/V3 comparison that consumes these
observations (V3-01E2b) binds its evidence to the exact export bytes
through `payload_sha256`; neither phase changes any database
read/write, routing, or authority.

## Shared legacy proof single source of truth (V3-01E2a)

V3-01E2a is the behavior-preserving prerequisite for the pending
V3-01E2b comparison: a correct comparison must reuse the exact legacy
identity/state proof rules, or a malformed legacy snapshot could be
reported as a match. The `Candidate` snapshot invariant body is
extracted into the pure `validate_candidate_snapshot` validator in
`trader/domain/candidate.py`, and `Candidate.__post_init__` delegates to
it with unchanged check order and error messages. The pure
`legacy_identity_problem`/`legacy_state_problem` proofs in
`trader/persistence/legacy_import.py` become the single source of truth
for legacy proof — the state proof reuses the shared validator without
constructing a `Candidate` or any other aggregate, so a snapshot can
never be proven for import yet rejected by the constructor — and the
isolated V3 repository import classification delegates to them with
unchanged precedence (trade authority, snapshot hash, identity, state)
and reason strings. No comparator, routing, database schema, authority,
strategy, research, risk, approval, execution, scheduler, API, or
production V2 behavior changes in this phase; the comparison result
contracts follow in V3-01E2b1 and the deterministic engine in
V3-01E2b2 (both below).

## V2 comparison contracts and deterministic engine (V3-01E2b1/b2)

V3-01E2b1 adds the result half of the comparison contract in
`trader/compat/v2_comparison.py`, exported from the package `__init__`:
the typed `V2ComparisonStatus` (`match`/`mismatch`/`unresolved`) and
`V2ComparisonReason` enums and the frozen/slots `V2ComparisonEntry`,
`V2ComparisonStatusCount`, and `V2ComparisonResult` records. b1
deliberately shipped no engine: no pairing, no candidate iterable
materialization, no export traversal, and no classification run — only
the result shapes the deterministic engine validates.

V3-01E2b2 adds the engine half on top:
`compare_v2_export_with_candidates(export, candidates)`, a pure
observation boundary comparing one already-parsed `V2CandidateExport`
against an independent iterable of V3 `Candidate` snapshots
(materialized exactly once) and classifying every V2 observation and
every V3 candidate. It performs no path, file, database, environment,
config, artifact, or service access; it never constructs, imports, or
transitions a `Candidate` — including transitively: the shared state
proof it reuses validates a snapshot through the same pure
`validate_candidate_snapshot` validator the `Candidate` constructor
delegates to, without instantiating any aggregate; it never mutates its
inputs; and no V2 production module imports it. Repository import
wiring for the classification stays pending; production authority
remains V2 until V3-10.

Validation fails closed and never infers or repairs: the export must be
an actual `V2CandidateExport`, the candidates must be an iterable of
actual `Candidate` items (text and non-iterables are rejected), and
duplicate `candidate_id` or duplicate exact
`(workflow_id, candidate_key)` values are rejected. Pairing is
proven-and-exact only: a V2 record pairs with a V3 candidate when its
identity is proven by the shared V3-01B rules — the pure
`legacy_identity_problem`/`legacy_state_problem` validators in
`trader.persistence.legacy_import`, to which the repository import also
delegates, never a comparator-local copy — and both legacy coordinates
are exactly equal to the candidate's `(workflow_id, candidate_key)` —
never trimmed, inferred, repaired, or fallen back.

Classification is deterministic with a fixed precedence: identity proof,
then counterpart existence, then V2 state proof, then V2 action proof,
then the field comparison. A pair matches only when the V2 legacy state
is proven by the same shared full-snapshot rules — a superficial
`CandidateState` enum value is not state proof; the version, timestamps,
terminal reason, strategy, and approval fields must form a snapshot a
`Candidate` could actually carry, proven by the one shared snapshot
validator rather than by constructing the aggregate — and that state
equals the V3 state, and the V2 `observed_required_action` is an exact
`CandidateRequiredAction` value equal to the candidate's
`project_candidate_required_action` — the same candidate-local projector
reused, never a second mapping copy. Valid differences classify as
state, action, or both mismatch. Unproven V2 identity, state, or action,
a missing V3 counterpart, and a V3 candidate without a V2 observation
are unresolved: every unproven V2 record remains a distinct
`source_ref`-attributed entry and every unpaired V3 candidate a distinct
`candidate_id`-attributed entry.

`V2ComparisonResult` carries the export provenance exactly
(`export_id`, canonical UTC `exported_at`, and the verified
`payload_sha256` of the exact export bytes), the per-entry evidence as
a tuple sorted by `(source_ref, candidate_id)` with unique `source_ref`
and `candidate_id` attributions and an exact `entry_count`, and
exhaustive zero-inclusive `V2ComparisonStatusCount` buckets in
`V2ComparisonStatus` declaration order that must match the entries
exactly — not merely total them. Each entry attributes V2 evidence
through `source_ref`, V3 evidence through `candidate_id`, keeps
`observed_required_action` as the raw exported string — preserved
verbatim, never interpreted — and carries only the typed
`v2_state`/`v3_state`/`projected_required_action` claims a
fixed-precedence classification actually establishes.

Direct construction fails closed. Every reason belongs to exactly one
status, every evidence field is required exactly where the fixed
classification precedence establishes it and forbidden where it does
not (an identity-unproven record never carries a proven legacy key or a
V3 counterpart; a V3-only row never carries V2 evidence), every
match/mismatch reason must match its stored compared evidence, and
every stored `v3_state`/`projected_required_action` pair is revalidated
against the same immutable `CANDIDATE_REQUIRED_ACTIONS` mapping the
V3-01C projector reads — so a forged terminal `NO_TRADE` entry claiming
`approve_trade` fails closed while only `TRADE_ELIGIBLE` can ever carry
it (#130/#132: a terminal `NO_TRADE` record wrongly observed
`approve_trade` classifies as an action mismatch against the
independent V3 `NO_TRADE` candidate while a `TRADE_ELIGIBLE` +
`approve_trade` sibling may match). There is deliberately no singular
workflow action, stage, pending action, or candidate selector on any
contract record.

## DomainJob

V3-02B1 implements the immutable snapshot half of this contract in the
isolated `trader/jobs/` package.

```text
JobStatus = scheduled | claimed | running | completed | failed | expired
JobSubjectType = candidate | occurrence | provider | system

JobIdentity
  job_id / job_type (opaque non-empty text) / subject_type / subject_id
  idempotency_key

DomainJob
  identity / status
  scheduled_at / deadline_at
  attempt_count / max_attempts
  lease_owner / claim_token / lease_until
  input_ref / input_hash            (required, immutable input evidence)
  output_ref / output_hash          (optional, paired)
  error_classification              (optional ErrorClassification evidence)
  runtime_ref                       (optional operational provenance)
  created_at / started_at / completed_at
```

Construction is strict, non-coercing, and fail-closed: enum fields
require actual members, text identifiers/refs require non-empty text,
counters require real ints (`bool` is rejected) with
`max_attempts >= 1` and `0 <= attempt_count <= max_attempts`, hashes
are lowercase 64-character SHA-256 hex digests, all datetimes are
UTC-aware with `deadline_at >= scheduled_at`, no timestamp precedes
`created_at`, and `completed_at` cannot precede `started_at` when both
exist. Lease fields are all present or all absent (present values are
non-empty/UTC-aware); input ref/hash are required while output
ref/hash are both present or both absent. Each status admits exactly
its own evidence shape: `scheduled` carries no lease, start,
completion, output, or error evidence; `claimed` adds an active
lease; `running` adds `started_at`; terminal states drop the lease and
require `completed_at` — `completed` requires output evidence and
forbids error evidence, while `failed`/`expired` require terminal
`ErrorClassification` evidence and non-terminal states never carry
error evidence. `runtime_ref` is optional operational provenance, not
status-gated evidence: no status requires or forbids it. `job_type`
deliberately remains opaque non-empty text until the later
Base/T-2/recovery/eval mapping PRs prove a vocabulary.
Validation errors are fixed safe messages that never echo the rejected
value.

`DomainJob` is a data snapshot, not an order-submission abstraction and
not a lifecycle: V3-02B1 defines no transition, no constructor that
advances state, no claim/reclaim/lease-extension, no deadline
evaluation, no retry/halt/backoff/capacity/fairness policy, and no
scheduler or execution command. The package imports only the standard
library plus its own modules and no V2 production module imports it.
The pure lifecycle transition kernel is V3-02B2 (below); the domain
repository then owns claim fencing, deadline semantics and
terminality (V3-02C). Prefect may invoke a safe attempt, but its
retry/run state is operational evidence only. Order submission is not
a generic DomainJob.

### Pure lifecycle transition kernel (V3-02B2)

V3-02B2 implements the lifecycle half of this contract in
`trader/jobs/job_transitions.py`: the exact `JobTransitionKind`
StrEnum (`claim`/`start`/`requeue`/`complete`/`fail`/`expire`), the
frozen/slots `JobTransition` command, the frozen/slots
`JobTransitionResult` evidence record, the one pure
`apply_job_transition(job, command)` function, and the typed
secret-safe domain rejections `StaleAttemptRejection`,
`IllegalEdgeRejection`, and `TransitionInvariantRejection` (sharing the
`JobTransitionRejection` base). A command carries the kind, a
non-empty per-command `idempotency_key` distinct from
`JobIdentity.idempotency_key`, the exact current
`expected_attempt_count`, the UTC `occurred_at`, and only the
kind-specific lease/output/error/runtime evidence. A result carries
the new immutable `DomainJob` snapshot plus the prior/result status,
prior/result attempt count, command idempotency key, occurrence time,
and the explicit output/error/runtime evidence; no event persistence
is included.

Only these edges exist; every other kind/status pair, every same-state
transition, and every transition out of a terminal status fails closed
with `IllegalEdgeRejection`:

```text
claim    scheduled                     -> claimed
start    claimed                       -> running
requeue  claimed | running             -> scheduled
complete running                       -> completed
fail     claimed | running             -> failed
expire   scheduled | claimed | running -> expired
```

No edge is ever chosen from an exception class, elapsed time, attempt
count, Prefect state, scheduler state, or historical error.
`expected_attempt_count` must exactly equal the input snapshot's count
(a pure stale-command guard, not a repository compare-and-swap). Only
`claim` increments `attempt_count`, exactly once, and it requires an
unconsumed attempt plus a complete new
`lease_owner`/`claim_token`/`lease_until` triple ending strictly after
`occurred_at` and no later than `deadline_at`. Because `claim` is also
the sole entrance into `claimed`/`running` and increments the counter
first, a claimed/running source snapshot at attempt zero is
unreachable lifecycle evidence: every declared edge from it fails
closed on apply and on direct result construction alike (scheduled
attempt zero, including `scheduled -> expire`, and
scheduled-after-requeue counts stay valid). `start`, `requeue`,
`complete`, and `fail` are attempt-owned: they carry the current claim
token explicitly, it must match the input snapshot (a pure snapshot
precondition only), and their `occurred_at` must precede the active
`lease_until`. `start` preserves the active lease, sets
`started_at = occurred_at`, and may attach one optional non-empty
`runtime_ref`. `requeue` is an explicit caller decision that clears
the lease and all current-attempt snapshot evidence (`started_at`,
`runtime_ref`, output, terminal error/completion), preserves the
consumed attempt count, and is rejected when no future attempt
remains; any error classification it carries is audit evidence on the
result only and is never copied into the scheduled snapshot (#120).
`complete` clears the lease, preserves started/runtime provenance,
sets `completed_at = occurred_at`, requires a paired output ref/hash,
and forbids error evidence. `fail` clears the lease, preserves any
started/runtime provenance, sets `completed_at = occurred_at`,
requires caller-supplied `ErrorClassification`, and may carry paired
partial-output evidence already permitted by B1. `expire` clears any
lease, preserves any started/runtime provenance, sets
`completed_at = occurred_at`, requires no attempt-owner token (the
later repository/deadline authority may expire unclaimed or abandoned
work atomically), and requires caller-supplied classification whose
class is exactly `DEADLINE_EXPIRED` — its scope stays explicit and is
never inferred. Identity, job type/subject, job-level idempotency
key, scheduled/deadline/created times, max attempts, and the input
ref/hash are immutable across every transition, and every result
snapshot is revalidated by the B1 constructor invariants. The result
record is itself fail-closed on direct construction: it proves the
occurrence-time evidence it carries — the created/scheduled floors,
the hard deadline boundary, the claim lease window, `start`'s exact
`started_at` binding with the lease still live at the occurrence
time, the terminal kinds' exact `completed_at` binding, and requeue's
remaining-attempt budget — plus the reachability evidence of the
declared edge itself (a claim/requeue snapshot cannot retain the
runtime provenance those transformations clear, a terminal snapshot's
`started_at` presence must match whether the declared prior status was
running, and a declared prior `claimed`/`running` status requires
`prior_attempt_count >= 1`) — with the same typed fixed-text rejections.

The timestamp boundary is deterministic and clock-free: command and
lease datetimes are actual UTC-aware datetimes (booleans/coercion stay
rejected), no transition may occur before `scheduled_at` or
`created_at`, `claim`/`start`/`requeue`/`complete`/`fail` require
`occurred_at < deadline_at` while `expire` requires
`occurred_at >= deadline_at`, and completion time never precedes a
preserved `started_at`. Every time is an explicit command input. The
idempotency boundary is equally explicit: B2 validates and carries the
per-command idempotency key but performs no lookup, replay,
deduplication, semantic-fingerprint conflict check, transaction,
compare-and-swap, or event write; calling the pure function twice
against the same original snapshot deterministically yields equal
results, and applying the same command to the returned snapshot is
rejected by status/attempt preconditions. Error classification stays
descriptive evidence only — the kernel has no classifier and no
`retryable`/`should_retry`/backoff/`should_halt`/capacity/fairness
property (#120/#127/#131), never selects siblings, lanes, priority,
fairness, capacity, catch-up, or scaling, and never submits or retries
an order.

V3-02C owns the atomic remainder and has been decomposed into three
sequentially reviewable slices: V3-02C1 delivers the isolated job
snapshot store (below), V3-02C2 owns atomic transition/event
persistence — same-key/same-command replay and same-key/different-
command conflict behavior, immutable transition events, projection/
event atomicity, and repository ownership fencing — and V3-02C3 owns
lease extension, expired-lease reclaim, and deadline-atomic concurrency
authority. None of that exists in B2. The kernel's module keeps the
package boundary: stdlib plus `trader.jobs` modules only, imported by
no V2 production module.

Codex adversarial review of the V3-02B2 implementation records LOCAL
REVIEW PASS. Three review blocker families were fixed by Claude before
PASS: forged `JobTransitionResult` occurrence timestamps, result-shape
runtime/started provenance reachability, and impossible claimed/running
`attempt_count=0` sources/results — all now fail-closed by the
result-record occurrence-time and reachability proofs above. Local
validation at PASS: focused jobs 657 passed / 7 skipped; all V3 1353
passed / 7 skipped; Windows characterization 15 passed with the four
known fcntl collection blockers excluded; changed-file Ruff and
`git diff --check` clean. No production authority or behavior changed.
B2 was subsequently accepted and merged in #159 (`06807ae`), and V3-02C
was decomposed into C1/C2/C3 as above.

### Isolated job snapshot store (V3-02C1)

V3-02C1 extends the existing isolated V3 store in
`trader/persistence/` — the same explicit-path,
`PRAGMA application_id = 0x56334331` store introduced by V3-01B — with
scheduled-job create/read persistence. There is no second database and
no V2 schema or runtime change; `trader/schema.sql`,
`trader/migrations.py`, `CURRENT_SCHEMA_VERSION`, and the V2 `Storage`
stay untouched, and the unconditional live-V2/symlink rejection before
open/write is unchanged.

The isolated `V3_SCHEMA_VERSION` moves from 1 to 2 with the exact
ledger entry `(2, "job-store-v1")`. One `jobs` current-projection
table carries every `DomainJob` field as typed/indexable columns: job
identity and the job-level idempotency key; job type and subject;
status; schedule/deadline; attempt/max attempts; lease owner/token/
until; the immutable input ref/hash and the optional paired output
ref/hash; error class/scope; runtime ref; and the created/started/
completed timestamps. `job_id` is the primary key and the job-level
idempotency key is a separate globally unique key. Status, subject
type, error class/scope, integer/attempt bounds, lease triples, paired
output fields, and terminal/non-terminal evidence shapes are
constrained fail-closed in schema CHECKs and revalidated through
`DomainJob` on reads; no JSON blob is the authority for identity,
state, lease, deadline, counters, hashes, or classification. Only
identity and bounded-lookup indexes exist (job subject identity and
status/deadline); no lane, priority, fairness, retry, capacity,
provider, or scheduler policy is encoded. There is no
`job_transition_events` table in C1 — its schema and write path belong
to C2 together with semantic replay/conflict and atomic projection/
event behavior.

Migration is exact and additive: a fresh store initializes the
cumulative v1 candidate schema plus the v2 job schema and both exact
ledger rows in one transaction; an exact valid v1 store upgrades to v2
under `BEGIN IMMEDIATE` with the DDL and ledger insertion committing
together while existing candidate, candidate-event, and legacy-import
rows are preserved field-for-field; an exact v2 reopen is a no-op.
Missing, gapped, duplicated, or unknown ledger history, a partial v2
shape, a newer schema, disabled required integrity, or any
V2/foreign/mixed marker fails closed — migration never repairs an
ambiguous file by guessing.

The `JobRepository` follows the private-capability/foreign-key-enabled
construction pattern and is exposed only through
`CandidateStore.job_repository()`; one isolated store/connection
authority remains. Its C1 API is exactly:

- `create(job: DomainJob) -> DomainJob` for an initially reachable job
  only — actual `scheduled` status, `attempt_count == 0`, and no
  lease/start/completion/output/error/runtime evidence. It inserts the
  supplied immutable snapshot verbatim, without deriving timestamps,
  ids, hashes, policy, or transitions. Exact replay of the same
  complete persisted snapshot returns the stored snapshot without a
  second row; a collision on either `job_id` or the idempotency key
  with any different persisted field raises a typed
  creation/idempotency conflict whose fixed message never echoes job
  ids, idempotency keys, refs, tokens, hashes, arbitrary values, or
  SQLite text.
- `get(job_id) -> DomainJob | None` and
  `get_by_idempotency_key(key) -> DomainJob | None` reconstruct and
  revalidate the exact immutable domain value; direct SQL corruption
  fails closed during decoding and is never normalized or silently
  repaired.

There is no update, transition application, event append/read API,
claim/reclaim, lease extension, deadline scan/expiry, compare-and-swap,
command-level replay, scheduler query, delete, or import/backfill in
C1. Behavior change: yes — isolated pre-cutover V3 storage gains
scheduled-job create/read persistence. Production behavior change: no;
no V2 production module imports or calls the job repository, and
production authority remains V2 until V3-10.

Codex adversarial review of the V3-02C1 implementation records LOCAL
REVIEW PASS. Two review rounds found seven blocker families, all fixed
by Claude Code and re-verified: a malformed v1 ledger file was mutated
before rejection, two concurrent exact-v1 opens raced the migration,
stored non-UTC offsets were silently normalized, SQLite INTEGER
affinity admitted non-integer counters, dropped/reshaped/partial
lookup indexes were accepted on reopen, a repository-construction
rejection leaked the open connection, and corrupt stored values leaked
through the chained decoder exception in tracebacks. Final local
evidence at PASS: job-store 35 passed; focused jobs/persistence +
packaging 750 passed / 7 skipped; the `tests/test_v3*.py` set 1388
passed / 7 skipped, and that set plus `tests/test_packaging.py` 1395
passed / 7 skipped; Windows characterization 15 passed with the four
known
fcntl collection blockers excluded; changed-file Ruff and
`git diff --check` clean. Merge and GitHub CI remain explicitly
pending until Codex records them after the GitHub checks run.
V3-02C2 must start as a new single-PR Codex task from the latest
reviewed `v3` and own only the atomic transition/event persistence
boundary: transactional application of the accepted B2 commands,
immutable transition events with the semantic fingerprint and
replayable result evidence, same-command replay vs semantic conflict,
projection/event atomicity, and repository ownership fencing.

### Isolated job transition event store (V3-02C2)

V3-02C2 extends the same isolated V3 store with the atomic
transition/event authority over the accepted B2 kernel. The isolated
`V3_SCHEMA_VERSION` moves from 2 to 3 with the exact ledger entry
`(3, "job-transition-events-v1")` and one new append-only
`job_transition_events` ledger table: an integer primary key, a foreign
key to `jobs(job_id)`, a positive event schema version, the per-job
`sequence` starting at 1, the command `idempotency_key`, the lowercase
SHA-256 semantic `fingerprint`, the three canonical complete payload
texts (the complete prior `DomainJob` snapshot, the complete
`JobTransition` command, and the complete `JobTransitionResult`), the
typed `prior_status`/`result_status` and `prior_attempt_count`/
`result_attempt_count` columns, and the UTC `recorded_at`. `UNIQUE
(job_id, sequence)` is also the exact event lookup edge and `UNIQUE
(job_id, idempotency_key)` is the replay idempotency edge; the table,
column, primary-key, unique-index, and foreign-key shapes are validated
on open through PRAGMA introspection exactly like the C1 shapes, and a
partial unique index — one carrying a WHERE clause — never satisfies a
required key, exactly like the C1 lookup rule.

Migration stays exact and additive: a fresh store initializes the
cumulative v1/v2/v3 schema and all three ledger rows in one
transaction; an exact v2 store upgrades to v3 under `BEGIN IMMEDIATE`
with the prior generation's full identity shape validated before any
write, the ledger re-read under the lock (a rival that already
completed the step — possibly together with later steps — commits the
empty transaction), and the DDL and ledger row committing together
while every existing candidate, event, import, and job row is
preserved byte-for-byte; an exact v1 store walks v1 -> v2 -> v3 the
same way; an exact current reopen is a no-op. Before any lower
migration writes, the exact ledger prefix is preflighted against every
later registered generation's tables: a store already carrying a table
its ledger has not reached — a v1 store with a v2- or v3-owned table,
or a v2 store with a v3-owned table — is rejected with the ledger and
file unchanged. Partial v3 shapes,
missing/gapped/duplicated/unknown ledger history, and newer schemas
fail closed, and every C1 live-path/identity guard (explicit path,
live-V2/symlink refusal before open, application-id marker, mixed-V2
rejection, foreign-key-enabled private construction) is unchanged.

The semantic fingerprint is canonical and schema-tagged and covers
every command field except the idempotency key: the kind, the exact
expected attempt count, the UTC `occurred_at`, the lease owner/token/
until triple, the runtime ref, the paired output ref/hash, and the
error class/scope pair — so the same key replayed with any semantic
difference is a conflict, and the same command semantics under a
different key or on a different job is not.

The private `JobRepository` (still only through
`CandidateStore.job_repository()`) gains exactly two methods:

- `apply_transition(job_id, command) -> JobTransitionResult`: opens
  `BEGIN IMMEDIATE`, reloads and strictly decodes the exact job
  projection, and proves the full ordered event chain and the current
  head projection before any replay or conflict decision — a mutated
  head or an undecodable current row fails closed on replay too and
  never returns a stale recorded result. A recorded command key for
  this job is then replay: when the validated stored record's
  fingerprint matches the command's semantics, the originally
  recorded result is returned with no write, even after the job has
  since advanced; different semantics under the same key raises a
  typed fixed secret-safe conflict. A new key applies the pure
  `apply_job_transition` kernel and persists the event row and
  the compare-and-swapped projection in the one commit. The SQL CAS
  matches the job id, the prior status, the exact prior attempt count,
  and the null-safe prior claim token (`IS`), and any rowcount other
  than one is a typed conflict that rolls the whole transaction —
  event row included — back.
- `events(job_id) -> tuple[JobTransitionEventRecord, ...]`: the
  deterministic immutable typed read of the complete ordered ledger.
  Strict canonical decode refuses anything the encoder would not have
  produced: unknown or missing payload fields, non-integral or boolean
  counters, non-UTC or malformed timestamps, malformed hashes, unknown
  schema tags or versions, duplicate keys, unsorted keys, whitespace,
  and escaped unicode (the reconstructed domain values must re-encode
  to the exact stored text). The stored fingerprint is recomputed from
  the frozen command, the pure kernel must reproduce the frozen result
  exactly, and the chain must agree with itself and the projection —
  the first event anchored on the initially reachable scheduled
  snapshot `create` accepts, sequences exactly 1..n, each event's
  prior snapshot equal to the previous result snapshot (which proves
  the immutable fields never changed), and the current projection equal
  to the head. Failures are typed secret-safe not-found/CAS/corruption
  errors with value-bearing exception chaining suppressed, so neither
  `__cause__` nor `__context__` can leak a rejected stored value into
  any traceback or log rendering.

B2 fencing stays exactly the kernel's: attempt-owned kinds require the
exact current claim token and attempt count, `claim` requires the
complete new lease triple, and `expire` is tokenless with status/
attempt/CAS enforcement only. Cross-job command-key reuse is allowed;
the two unique keys are per-job. There is no lease renewal/reclaim,
due/deadline scan, retry/halt/capacity policy, adapter, runtime, CLI,
API, UI, V2 surface, or order semantics in C2 — those belong to
V3-02C3 and later. Behavior change: yes — the isolated pre-cutover V3
store gains atomic transition/event persistence. Production behavior
change: no; no V2 production module imports the repository or the
job-event codec, and production authority remains V2 until V3-10.

Codex adversarial review of the V3-02C2 implementation records LOCAL
REVIEW PASS after two implementation/review rounds. Three blocker
families were found and fixed by Claude Code and re-verified: replay
bypassed the ordered chain/head/projection corruption validation, a
v1 store carrying partial v3 state was mutated to v2 before
rejection, and partial unique indexes satisfied the authority
uniqueness validation. Final independent local evidence at the
current tree: focused transition/job/candidate set 480 passed; the
`tests/test_v3*.py` set plus `tests/test_packaging.py` 1442 passed /
7 skipped; Windows-compatible characterization 15 passed with the
four known Unix fcntl collection blockers excluded; changed-file
Ruff and `git diff --check` clean. No V2 or live production wiring
or behavior changed, and production authority remains V2 until
V3-10. PR, CI, and merge remain pending until Codex handles them.
The next slice is V3-02C3, which remains separately contracted; its
implementation contract is not defined here beyond the existing
exclusions above.

### Owned-lease renewal (V3-02C3a)

V3-02C3a implements owned lease renewal only, as the first separately
contracted V3-02C3 slice, in the same isolated packages:
`trader/jobs/job_transitions.py` gains the `renew` command and the two
owned-lease same-status edges, and `trader/persistence/` persists them
through the unchanged C2 authority with one capability-marker ledger
generation.

The pure kernel extension is exact. `JobTransitionKind` gains exactly
`RENEW = "renew"`, and the closed table gains exactly
`renew claimed -> claimed` and `renew running -> running` — the sole
same-status edges; every other kind/status pair, every other
same-state transition, and every transition out of a terminal status
still fails closed. A renew command carries exactly the existing
command fields — the per-command `idempotency_key`, the exact
`expected_attempt_count`, the UTC `occurred_at`, and the
`lease_owner`/`claim_token`/`lease_until` triple — and no other
evidence: no `runtime_ref`, no output evidence, no error
classification. It requires the exact current lease owner, claim
token, and attempt count; `occurred_at` strictly before both the
current `lease_until` and the hard `deadline_at`; and the new
`lease_until` strictly greater than the current `lease_until` and no
later than `deadline_at`. The equality boundaries are exact:
`occurred_at` equal to the current lease expiry rejects,
`occurred_at` equal to the deadline rejects, a new lease equal to the
current lease rejects, and a new lease exactly at the deadline is
allowed. Renewal is attempt-neutral — it neither consumes nor checks
attempt budget — and success changes exactly `lease_until`: status,
attempt count, owner, token, started/completion timestamps, runtime
provenance, output, and error evidence pass through untouched, the
result record attaches no output/error/runtime evidence, and no retry
or any other policy is ever inferred from an `ErrorClass` or history
(#120/#127/#131). Direct `JobTransitionResult` construction proves
the same occurrence-time evidence: the renewed lease must still be
live at the occurrence time and within the deadline (the prior lease
it exceeded is proven by the persisted chain, not by the record), and
the shared started-provenance proof binds `started_at` presence to
the declared prior status exactly as for the terminal kinds.

Persistence stays the C2 path verbatim: `apply_transition` records
one full prior-snapshot/command/result event and swaps the projection
in the same atomic `BEGIN IMMEDIATE` commit, with the same
canonical payloads (structural event schema stays v1 — no payload or
column shape changes), the same semantic fingerprint over every
command field except the key, and the same exact replay (validated
original result returned with no write, even after later advancement)
and same-key different-semantics conflict behavior.

The SQL compare-and-swap is strengthened to bind the exact prior
status, attempt count, null-safe lease owner, claim token, and lease
expiry (`IS` comparisons). Concurrent renewals do not race this swap:
`BEGIN IMMEDIATE` serializes writers, so a later distinct-key renewal
opens its write transaction only after the earlier one commits,
reloads the committed head, and must strictly extend that current
lease. The strengthened owner/token/expiry binding is defense-in-depth
for any unexpected projection mutation between the validated read and
the swap: a renewal changes neither status, attempt, nor token, so
those columns alone could not detect it, while the exact owner and
expiry can — and any rowcount other than one rolls the whole
transaction, event row included, back through the typed projection
conflict.

The store ledger moves to v4 with exactly `(4, "job-lease-renewal-v1")`
as an atomic capability-marker migration: the generation owns no
table and performs no DDL shape change, because the renewed lease
lives in the existing `jobs` and `job_transition_events` columns and
payloads exactly as before. A fresh store initializes the cumulative
v1/v2/v3/v4 ledger in one transaction; an exact v3 store upgrades
under `BEGIN IMMEDIATE` with the prior v3 shape re-proven pre-lock
and under the lock and only the ledger row committed, preserving
every candidate, event, import, job, and transition-event row
byte-for-byte; an exact v4 reopen is a no-op; concurrent exact-v3
opens leave exactly one marker row; a partial, gapped, duplicated,
unknown, or newer ledger still fails closed, so an older binary is
fenced by a v4 store (reason `newer_schema`) exactly as this binary
is fenced by any future ledger. Every C1/C2 isolation and corruption
guard — explicit path, live-V2/symlink refusal, application-id
marker, mixed-V2 rejection, private foreign-key-enabled construction,
strict canonical decode, chain/anchor/head validation, and
secret-safe failure text — is unchanged.

The slice adds no reclaim or expired-lease recovery, no due/deadline
scan or selection, no scheduler/runtime/Prefect/OpenClaw wiring, no
adapter, no CLI/API/UI, no worker priority/lanes/fairness/capacity/
catch-up policy, no order/remote-side-effect/account-halt semantics,
and no strategy/research/risk/approval/cron/config/live-execution
surface; those remain separately contracted C3+ slices. No V2
production module imports the kernel extension, the repository, or
the codec. Behavior change: yes — the isolated pre-cutover V3 store
gains owned-lease renewal. Production behavior change: no; production
authority remains V2 until V3-10.

### Expired-lease reclaim (V3-02C3b)

V3-02C3b implements atomically reclaiming one explicitly identified
expired-lease job, as the second separately contracted V3-02C3 slice,
in the same isolated packages: `trader/jobs/job_transitions.py` gains
the `reclaim` command and its two edges, and `trader/persistence/`
persists them through the unchanged C2 authority with one
capability-marker ledger generation. The slice owns exactly one new
authority: reclaiming one `claimed` or `running` job after its lease
has expired, creating a fresh fenced attempt. It does not
discover/select a row and does not decide deadline terminality; that
cross-row deadline/due selection is the separate C3c slice.

The pure kernel extension is exact. `JobTransitionKind` gains exactly
`RECLAIM = "reclaim"`, and the closed table gains exactly
`reclaim claimed -> claimed` and `reclaim running -> claimed` —
reclaim always returns to `claimed`; a replacement worker must issue
the existing `start` command separately before work is `running`.
Every other kind/status pair, every other same-state transition, and
every transition out of a terminal status still fails closed. A
reclaim command carries exactly the existing explicit fields — the
per-command `idempotency_key`, the exact `expected_attempt_count`, the
UTC `occurred_at`, and the new `lease_owner`/`claim_token`/
`lease_until` triple — and no prior-owner credential, runtime/output
evidence, or error classification: reclaim is recovery authority
after lease loss, not an action authorized by the expired owner and
not a retry decision inferred from an error class or history. The
kernel stays clock-free: `occurred_at` and the new `lease_until` are
caller inputs and persistence `recorded_at` remains receipt/audit
time only.

Reclaim requires an exact current `claimed`/`running` snapshot with a
positive attempt count; `expected_attempt_count` equal to that count;
an unconsumed attempt (`attempt_count < max_attempts`);
`occurred_at >=` the current `lease_until`; and `occurred_at <`
`deadline_at`. The new lease triple must be complete, its
`lease_until` strictly after `occurred_at` and no later than
`deadline_at`. The new claim token must differ from the expired
token; the owner field is replaced by the caller-supplied new owner
but may compare equal to the prior owner, so one stable logical
worker identity can recover after process restart — the rotated token
plus incremented attempt is the stale-process fence. The equality
boundaries are exact: `occurred_at == lease_until` is reclaimable and
one microsecond before is not; `occurred_at == deadline_at` is too
late; a new `lease_until == occurred_at` rejects and one exactly at
the deadline is allowed; an exhausted attempt budget rejects. Success
increments `attempt_count` exactly once, replaces the lease
owner/token/until triple, sets status to `claimed`, and clears the
prior attempt's `started_at` and `runtime_ref`; identity, job
type/subject, job-level idempotency key, schedule/deadline/created
times, max attempts, and input evidence remain exact, and no
output/error/completion evidence is created. `scheduled` stays
claimable only through the existing `claim` edge; terminal states and
every other reclaim source stay illegal; the existing `renew`,
owned completion/failure/requeue, and tokenless exact-job `expire`
semantics are unchanged. Old-owner commands are fenced twice after a
reclaim (their expected attempt is stale and their expired token is
no longer current), and reusing the prior token for a reclaim is
itself rejected. Direct `JobTransitionResult` construction proves the
same evidence: the fresh lease window mirrors `claim`'s, the
claimed-result shape forbids residual `started_at`/`runtime_ref`
provenance, and the prior-lease expiry plus token rotation are proven
by reapplying the pure kernel to the complete prior snapshot +
command frozen in the event chain.

Persistence stays the C2 path verbatim: one successful reclaim
writes one complete prior-snapshot/command/result event and the new
projection in the same `BEGIN IMMEDIATE` transaction; there is no
reclaim scan/list/query API. The existing semantic fingerprint
already covers every reclaim field except the command key, so exact
same `(job_id, key)` semantics return the originally stored fully
decoded result before or after later advancement with no write, and
any field difference is the existing typed conflict; keys stay
job-scoped. The existing projection CAS binds the exact prior
status, attempt, null-safe owner, token, and lease-until. Competing
connections serialize: two same-time distinct-key reclaim attempts
cannot both win; the loser reloads the fresh active lease/new attempt
and fails closed. A genuinely later command may reclaim only after
that newer lease also expires and another attempt remains. Failure
before either persistence side commits, injected failure on either
side, SQLite/CAS/decode failure, or process crash leaves event and
projection unchanged; the existing full chain/head validation still
precedes replay and mutation; and corrupt, noncanonical, or forged
evidence is rejected without normalization or repair.

The store ledger moves to v5 with exactly
`(5, "job-expired-lease-reclaim-v1")` as an atomic capability-marker
migration: the generation owns no table and performs no DDL shape
change — existing job/event columns and canonical payload field sets
are sufficient and the event structural schema stays v1. A fresh
store initializes the cumulative v1..v5 ledger in one transaction; an
exact v4 store upgrades under `BEGIN IMMEDIATE` with the prior v4
shape re-proven pre-lock and under the lock and only the ledger row
committed, preserving every candidate, event, import, job, and
transition-event row byte-for-byte; an exact v5 reopen is a no-op;
concurrent exact-v4 opens leave exactly one marker row; a partial,
gapped, duplicated, unknown, or newer ledger still fails closed, so
an older binary is fenced by a v5 store (reason `newer_schema`)
exactly as this binary is fenced by any future ledger. Every
C1/C2/C3a isolation and corruption guard — explicit path,
live-V2/symlink refusal, application-id marker, mixed-V2 rejection,
private foreign-key-enabled construction, strict canonical decode,
chain/anchor/head validation, and secret-safe failure text — is
unchanged, and production V2 storage is untouched.

The slice adds no C3c deadline/due scan or cross-row atomic
selection, no scheduler/runtime/Prefect/OpenClaw wiring, no adapter
or V2 mapping, no CLI/API/UI, no worker priority/lanes/fairness/
capacity/backoff/catch-up policy, no generic retry policy, no
order/remote-side-effect/account-halt semantics, and no
strategy/research/risk/approval/cron/config/live-execution surface.
No V2 production module imports the kernel extension, the repository,
or the codec. Behavior change: yes — the isolated pre-cutover V3
store gains exact-job expired-lease reclaim. Production behavior
change: no; production authority remains V2 until V3-10.

### Deadline/due scan and cross-row atomic selection (V3-02C3c)

V3-02C3c implements the third separately contracted V3-02C3 slice —
the deadline/due read scan and the idempotent cross-row atomic
selection — in the same isolated packages: `trader/persistence/` gains
the strict frozen selection request, the canonical request codec, and
the two store/repository-only APIs `due_jobs`/`select_due`, persisted
under one new schema generation. The slice owns exactly one new
authority: the isolated V3 durable-job repository may discover
eligible work across job rows and atomically choose one deterministic
winner. The same transaction either records a hard-deadline `expire`,
records a due scheduled-job `claim`, or records that the scan was
empty. It does not run work, and it adds no scheduler/runtime, no
lane/batch/capacity/fairness/retry/backoff policy, and no production
wiring. `DomainJob`, the `JobTransitionKind` vocabulary, and every
C3a/C3b edge stay unchanged: C3c reuses only the existing pure
`expire` and `claim` kernels.

The request is strict and frozen and carries only: a global selection
idempotency key, the exact UTC `occurred_at`, the explicit claim
`lease_owner`/`claim_token`/`lease_until` triple, and an explicit
`ErrorClassification` whose class is exactly `DEADLINE_EXPIRED` (the
scope is caller evidence and is never inferred). The request's lease
must be strictly after `occurred_at`; whether it also fits the
selected job's immutable deadline is decided by the pure kernel
against the selected snapshot, and is never clipped, shortened,
normalized, or inferred — if the earliest winner cannot accept the
exact requested claim evidence, the entire operation fails closed and
a later row is never substituted. The request carries no job id,
filter, limit, lane, priority, capacity, retry, runtime, output, or
execution evidence.

`due_jobs(occurred_at)` is a read-only snapshot scan returning exactly
the currently eligible nonterminal jobs in the deterministic total
order `(deadline_at, scheduled_at, job_id)`. Every persisted job row
is strictly reconstructed before eligibility is decided — a corrupt
status, timestamp, or counter cannot disappear from the authority scan
through a SQL predicate — eligibility is decided in Python over
decoded UTC datetimes (never SQLite text ordering), the chains of
every returned row are validated, and the scan mutates nothing and
grants no ownership. Inside one exact snapshot, eligibility is only:
(1) deadline-expired — status `scheduled`, `claimed`, or `running`
with `deadline_at <= occurred_at`; or (2) due-to-claim — status
`scheduled` with `scheduled_at <= occurred_at < deadline_at` and
`attempt_count < max_attempts`. The equality boundaries are exact:
`occurred_at == deadline_at` selects `expire`, never `claim`;
`occurred_at == scheduled_at` is due and one microsecond before is
not; `claimed`/`running` jobs before their deadline are never selected
even when their lease is expired (exact-job reclaim remains the sole
recovery authority); a scheduled row with an exhausted attempt budget
is not claimable and remains untouched until its deadline, when it
becomes expiration-eligible. Because every expired deadline is at or
before `occurred_at` and every claimable deadline is after it,
hard-deadline terminalization necessarily outranks claiming; the tie
breakers are structural and deterministic only, with no job-type
priority, lane, fairness, capacity, caller-order, or random choice.

`select_due(request)` is one `BEGIN IMMEDIATE` cross-row selection
returning the one recorded claim/expire result, or `None` for an
exact empty scan; it never selects more than one job per new selection
key. A new key strictly decodes the cross-row snapshot, derives the
eligible set and total order, and validates the selected job's
complete event chain/head before any mutation; then it builds exactly
one existing command from the selected snapshot's exact current
attempt count and the request key as the per-job command key — a
tokenless `expire` with the request's explicit deadline classification
for an overdue winner, or a `claim` with the request's exact lease
triple for a due scheduled winner — applies only `apply_job_transition`,
inserts the existing complete transition event, compare-and-swaps the
exact projection with the unchanged C2/C3a/C3b fence, and appends the
selection outcome in the same transaction. Event, projection, and
non-empty selection outcome commit together or none do; an empty
outcome is equally durable and atomic; a failure in decode, chain
validation, pure-domain validation, event insert, projection CAS,
selection insert, SQLite, or process execution rolls back every side.
Cross-connection distinct selection keys serialize under `BEGIN
IMMEDIATE`: the first chooses the deterministic head, the next reloads
committed truth and can choose only the next currently eligible row,
and no two successful selections can claim or expire the same prior
snapshot. Deadline expiration stays tokenless exactly as B2 defined
it, so stale owners cannot complete, renew, or reclaim after the
committed expiry.

Cross-row selection carries its own durable replay edge, because
job-scoped command keys alone cannot prove which row an operation
selected and an empty scan has no transition event: the minimal
append-only `job_due_selections` ledger. The selection idempotency key
is globally unique for this operation surface, and its schema-tagged
canonical request fingerprint covers every semantic request field
except the key. Same key plus same complete request returns the
originally recorded result — including the original `None` — before or
after later job creation or advancement, with no write and without
selecting another row; same key plus any semantic difference raises a
new typed fixed secret-safe selection conflict and changes nothing. A
non-empty selection row references exactly one existing transition
event through its unique nullable foreign key and declares `claimed`
or `expired`; an empty row declares `none` and references no event,
with the exact outcome/reference pairing enforced by a CHECK and by
the decoder. Replay of a non-empty outcome strictly decodes the
request and the referenced event, recomputes both fingerprints,
validates the selected job's full chain and current head, and proves
the referenced event's kind, result status, and command evidence
match the declared outcome and the frozen request — it never returns
stale unvalidated evidence. Missing or extra fields, wrong types,
bool-as-int, noncanonical JSON, timestamps, hashes, or enums, broken
event references, forged outcome-kind/result bindings, duplicate
keys, or projection/chain drift raise typed secret-safe corruption;
nothing is normalized or repaired, and value-bearing exception
chaining is suppressed so no rejected stored value can leak into any
traceback or log rendering. Cross-job command-key reuse remains valid
outside the global selection-key surface.

The isolated store ledger moves to v6 with exactly
`(6, "job-deadline-due-selection-v1")`: one new append-only table
(`job_due_selections`: integer primary key, the globally unique
selection key, the lowercase SHA-256 request fingerprint, the
canonical complete request payload, the exact outcome, the unique
nullable foreign key to `job_transition_events(id)` with the exact
outcome/reference pairing CHECK, and the UTC `recorded_at`) with the
table/column/primary-key/unique-index/foreign-key shapes validated on
every open through PRAGMA introspection. A fresh store initializes the
cumulative v1..v6 ledger in one transaction; an exact v5 store
upgrades under `BEGIN IMMEDIATE` with the prior v5 shape re-proven
pre-lock and under the lock, the ledger preflighted against every
later registered generation's tables, and the DDL and ledger row
committing together while every existing candidate, import, job, and
transition-event row is preserved byte-for-byte; an exact v6 reopen is
a no-op; concurrent exact-v5 opens converge on one generation; a
partial, malformed, gapped, unknown, or newer ledger or table shape
fails closed without repair, so an older binary is fenced by a v6
store exactly as this binary is fenced by any future ledger. Rollback
is code revert plus discard/restore of the isolated v6 rehearsal DB;
production V2 storage is untouched.

The slice adds no scheduler/runtime/Prefect/OpenClaw wiring, no
adapter or V2 mapping, no CLI/API/UI, no batch size, lookahead, lane,
priority beyond the deadline total order, fairness, capacity
prediction, overload diagnostics, catch-up, retry, or backoff policy,
no order/remote-side-effect/account-halt semantics, and no
strategy/research/risk/approval/cron/config/live-execution surface;
#158 capacity mechanisms remain later scheduler/application work —
this slice supplies only the generic deadline-ordered repository
primitive. No V2 production module imports the selection codec, the
request, or the repository's selection APIs. Behavior change: yes —
the isolated pre-cutover V3 store gains deterministic deadline/due
scanning and idempotent cross-row atomic selection. Production
behavior change: no; production authority remains V2 until V3-10.

## Error classification

V3-02A implements this contract in the isolated `trader/jobs/` package.

```text
ErrorClass = transient | deterministic | invalid_output |
             deadline_expired | remote_state_unknown |
             auth | quota | internal_invariant

ErrorScope = task | candidate | occurrence | provider | system

ErrorClassification
  error_class: ErrorClass
  error_scope: ErrorScope
```

`ErrorClass`/`ErrorScope` are exact StrEnums with the lower-case values
above; `ErrorClassification` is the minimal frozen/slots value object
pairing one actual member of each. Direct construction fails closed on
anything else — raw strings are never coerced — and both fields are
required. There is no error message/detail/`last_error` field in this
phase.

The pair is descriptive evidence only: no retry/halt/backoff/terminal
property, scheduler action, exception or text classifier, or execution
command. No class/scope combination is forbidden —
`REMOTE_STATE_UNKNOWN` + `SYSTEM` is representable #127 evidence — and
the taxonomy itself can never open or close the account-trust halt.
Classification considers side-effect certainty and recovery ownership:
only the protected execution boundary may establish remote-side-effect
certainty and account trust (#127), historical `last_error` text is
never a current retry signal (#120), and capacity/fairness/deadline
scheduling is never inferred from an error class (#131). Recovery and
transition policy belong to later deterministic owners.

The package imports only the standard library and no V2 production
module imports it. The immutable DomainJob snapshot contracts (V3-02B1,
above) extend the same package; the pure lifecycle transition kernel is
V3-02B2 (DomainJob section, above), then the isolated job snapshot
store (V3-02C1, DomainJob section, above) with atomic transition/event
persistence (V3-02C2) and lease/deadline concurrency (V3-02C3) to
follow; production authority remains V2 until V3-10.

## AgentTask and AgentResult

```text
AgentTask
  task_id / task_type / subject_id
  requested_model_or_capability
  immutable input_refs + hashes
  decision_cutoff / deadline
  tool_policy
  output_schema_name / version / hash
  expected provenance

AgentResult
  task_id / status
  effective_provider / effective_model
  fallback layer + reason
  typed output / artifact refs + hashes
  provenance
  usage / latency
  validation status + safe errors
```

Backends cannot write authoritative artifacts, mutate domain state, schedule
work, or decide retry/terminality. The kernel validates and promotes results.

### V3-03A implementation (trader/agents/)

V3-03A implements the contract half of this boundary — the immutable,
versioned, in-memory cognitive request/result evidence with strict
structural validation — as the exact data contract in the approved
`docs/architecture/v3-03a-agent-contract-plan.md` (the authoritative
wording; this section maps it to code only):

- `trader/agents/contracts.py`: the `ToolCapability`
  (read_input/web_search/web_fetch), `FallbackLayer` (none/
  native_provider/semantic_retry), `FallbackReason`, `ResultStatus`
  (completed/failed/timed_out/cancelled), `ValidationState`
  (unvalidated/valid/invalid), and `SafeErrorCode` StrEnums; the
  frozen/slots `SchemaIdentity`, `ArtifactRef`, `ModelIdentity`,
  `ModelRequest`, `ToolPolicy`, `TaskIdentity`, `ExpectedProvenance`,
  `FallbackEvidence`, `ResultProvenance`, `OutputArtifact`, and
  `Usage` records; and the `AgentTask`/`AgentResult` envelopes over
  envelope contract version 1 (`AGENT_CONTRACT_VERSION`), with
  `task_id`/`latency`/`total_tokens` as read-only derived projections.
  Construction is strict, non-coercing, and fail-closed: every scalar,
  container, nested-contract, and enum field accepts only its exact
  declared type (exact `str`/`int`/`tuple`, the exact `datetime`
  class with an immutable `datetime.timezone` instance at exact zero
  offset — datetime subclasses and custom or mutable tzinfo are
  rejected, never normalized or copied; `timezone(timedelta(0))` and
  `timezone.utc` are accepted), and exact-type checks never call an
  attacker-controlled `repr`/`str`/`format`/`utcoffset`. Every
  rejection site routes through one central fixed-message helper
  raising secret-safe `ValueError` text `from None`, so a rejection
  inside an active payload-bearing exception handler still renders
  clean. All sequences are immutable tuples
  (lists/dicts/iterators are rejected); identifiers are bounded
  canonical tokens (`IDENTIFIER_MAX_LENGTH`); and the plan's
  task/result status-shape, provenance
  echo, effective/fallback model, output-schema, usage, and error-code
  invariants are enforced exactly. Every `AgentResult` carries exactly
  one explicit `FallbackEvidence` — a required field whose layer is
  always declared (`NONE` when no fallback occurred; `None` or an
  omitted field is rejected), closing the #112 omission ambiguity.
- `trader/agents/backend.py`: the `AgentBackend` Protocol with exactly
  `run(self, task: AgentTask) -> AgentResult` — no concrete backend,
  default execution, or submit/poll/cancel/retry method.

The package imports only the standard library (plus its own modules),
no V2 production module imports it, and no concrete backend
implementation, serialization/transport codec, session, network, tool
invocation, file IO, staging/promotion, persistence, scheduler,
runtime, CLI/API/UI, config, prompt, or cron surface exists in this
phase. Behavior change: yes — a new isolated Python contract API.
Production behavior change: no; production authority remains V2 until
V3-10.

### V3-03B implementation (trader/agents/gateway.py)

V3-03B implements the deterministic acceptance half of the boundary —
one authority only: deterministic acceptance of one cognitive
invocation's untrusted result into an immutable in-memory validated
bundle — as the exact contract in the approved
`docs/architecture/v3-03b-agent-validation-plan.md` (the authoritative
wording; this section maps it to code only):

- `trader/agents/gateway.py` `AgentGateway(backend, artifacts,
  schemas, evidence, validator, clock).run(task) -> GatewayOutcome`:
  six explicitly injected dependencies — no defaults, discovery, or
  backend-specific branches — executing the closed sequence: a fixed
  safe `ValueError` `from None` on a non-exact `AgentTask` before any
  dependency call; a clock read before dispatch (`not_started`
  strictly before `created_at`, `deadline_expired` at/after
  `deadline`, both with zero backend calls); exactly one
  `backend.run(task)` invocation (`TimeoutError` → `backend_timeout`,
  other `Exception` → `backend_error`, `BaseException` propagating
  with no bundle, no retry/fallback execution/queue/dedup/scheduling);
  a clock read after return where deadline equality-or-later and
  bad/backward reads reject regardless of a timely backend
  self-report; exact-`AgentResult` type, full frozen task snapshot
  equality (not only `task_id`), and observed-interval
  (`dispatch_time <= started_at <= finished_at <= observed return`)
  checks mapping to `invalid_result`/`task_mismatch`/
  `invalid_timing`; non-completed statuses → `backend_failed`/
  `backend_timeout`/`backend_cancelled` and backend-declared INVALID →
  `invalid_output`, all without output reads or validation, while
  VALID and UNVALIDATED take the identical independent route; schema
  bytes then execution/fallback/output artifact bytes snapshotted
  once per exact ref with conflicting digests for one opaque ref
  across roles rejected (`artifact_ref_conflict`) and kernel-computed
  SHA-256 matching (`artifact_error`/`artifact_hash_mismatch`,
  `schema_error`/`schema_hash_mismatch`); a clock check after every
  external port call where expiry or a backward read prevents any
  further call and discards any partial output, and after-call clock
  failure/expiry outranks that call's exception or invalid return;
  then execution-evidence authentication
  (`evidence_error`/`evidence_rejected`) and complete-output
  validation (`validation_error`), with the post-validator clock read
  serving as the final check before acceptance. The returned bundle
  carries the same exact immutable bytes that were hashed and passed
  to the validator, the original result, the pinned schema bytes, and
  `checked_at`; no failure returns a result, payload, or bundle —
  only the closed reason, and no exception string, payload text, or
  traceback ever enters an outcome.
- The five trusted, read-only, deterministic ports (`ArtifactSource`,
  `SchemaSource`, `ExecutionEvidenceVerifier`, `OutputValidator`,
  `GatewayClock`) are typing contracts, not a sandbox, and their
  responsibilities and limits belong to the composition root: the
  sources resolve exactly the requested identity to immutable bytes
  and the schema source must additionally bind name and version as
  well as hash to its trusted registry (a version-blind source
  serving digest-matching bytes for a wrong identity is a
  trusted-port failure the kernel cannot detect); the verifier must
  independently authenticate task/invocation/prompt/code identity,
  requested and effective models, the explicit fallback layer/reason
  including NONE, attempt times, and the binding of every output
  reference and digest to this invocation, rejecting missing,
  ambiguous, cross-session, or merely model-authored assertions —
  hash equality is not authentication; the validator owns the
  authoritative schema/subject/input decision and the inclusive
  `decision_cutoff` evidence boundary (retrospective cutoffs
  supported; no new research policy) with no backend VALID flag
  bypassing it; and the clock returns exact UTC datetimes with reads
  that never move backwards. Port booleans require `is True`, never
  truthiness; exceptions and wrong types fail closed; ports decide no
  acceptance, retry, scheduling, promotion, or domain terminality —
  the kernel chooses acceptance only after all checks pass.
- `GatewayReason` is the closed 20-value vocabulary (`accepted`,
  `not_started`, `deadline_expired`, `clock_error`, `backend_timeout`,
  `backend_error`, `invalid_result`, `task_mismatch`, `invalid_timing`,
  `backend_failed`, `backend_cancelled`, `invalid_output`,
  `artifact_error`, `artifact_hash_mismatch`, `artifact_ref_conflict`,
  `schema_error`, `schema_hash_mismatch`, `evidence_error`,
  `evidence_rejected`, `validation_error`) whose precedence follows
  the sequence above.
- `ArtifactContent` (an `ArtifactRef` plus exact bytes with the
  digest checked on construction), `ValidatedBundle` (the `AgentResult`,
  schema bytes, the exact full `ArtifactContent` tuple in result
  output order, and `checked_at`, with completed/non-invalid, exact
  schema digest, exact output-tuple, and `finished_at <= checked_at <
  deadline` constructor checks), and `GatewayOutcome` (reason
  `accepted` if and only if a bundle is present) are strict
  frozen/slots records in the same exact-type, fixed-message,
  secret-safe construction discipline as the 03A contracts. Public
  records prove structural consistency, not cryptographic
  authorization: direct construction cannot substitute for running
  trusted validation, and no API in this phase consumes a bundle as a
  promotion capability.

There is deliberately no promotion port: durable promotion, filesystem
staging, receipt persistence, atomic writes, and replay fencing are a
second authority deferred to a separately contracted 03B2/03C slice,
an accepted bundle is evidence at a point in time and never permission
to write a path, advance a job or candidate, or trade, and each caller
still allocates a fresh invocation id per physical invocation (durable
reuse fencing is later work). The module imports only the standard
library plus its own package, and no V2 production module imports it.
Behavior change: yes — a new isolated application API. Production
behavior change: no; production authority remains V2 until V3-10. The
concrete backend transport (03C) remains pending.

### V3-03C1 OpenClaw backend transport adapter

V3-03C1 adds the isolated `trader/agents/backends/` package. Its concrete
`OpenClawBackend(transport, clock)` implements the unchanged one-method
`AgentBackend.run(task) -> AgentResult` boundary. It deterministically renders
the full immutable task as bounded canonical
`v3.agent.openclaw-request.v1` bytes, derives a fresh bounded session key from
the task identity plus caller-allocated invocation id, calls the exact typed
`OpenClawTransport.run(OpenClawTransportRequest) -> bytes` signature once, and
strictly decodes `v3.agent.openclaw-response.v1` into the existing 03A result.

The response binds the exact task/invocation/session/requested model and may
carry only explicit primary or proven native-provider fallback identity,
execution/fallback evidence refs, ordered unique transport-staged output refs,
usage/timing, validation declaration, and closed errors. Missing/conflicting or
unknown identity, forged effective model/fallback, cross-session evidence,
malformed/oversized/noncanonical responses, and stale/conflicting staging refs
fail closed without inference. The backend never initiates semantic retry,
reads artifact bytes, validates research, writes or promotes a path, persists a
receipt, schedules work, advances domain state, or decides terminality. 03B
continues to independently read/hash/authenticate/validate the referenced bytes
before it may form an in-memory `ValidatedBundle`; backend-declared `VALID`
never bypasses it.

Accepted receipt timing is evidence rather than decoration: the exact canonical
claimed interval is preserved in `AgentResult` only when it lies wholly inside
the backend's trusted pre/post transport-call observations and is not reversed.
Malformed receipt timing maps to the same output-free internal failure as other
codec defects, using the observed attempt interval. Raising or malformed clock
reads become fixed secret-safe `ValueError` values. Likewise, only the exact
`OpenClawTransportError` class still carrying an exact closed code receives
typed classification; subclasses or mutated/missing codes map to internal
without exception-controlled lookup or rendering.

The injected transport is a future southbound I/O boundary, not implemented in
C1; hermetic fakes supply all transport/session/staging evidence for executable
normal/error/default-signature and gateway vertical tests. This is the semantic
port of #96/#99/#108/#112 and partial consumption of #181 L-001, with L-009's
single canonical signature and L-008 hermeticity explicit. It is not a Git port
from `master`. The authoritative detailed contract, response shapes, acceptance
matrix, compatibility, exclusions, and rollback are in
`v3-03c1-openclaw-backend-plan.md`. Behavior change: yes, additive isolated API;
production behavior change: no. A real transport/composition root, durable
promotion/persistence/replay, runtime/Prefect, daily-review wiring, and
PydanticAI remain later separately reviewed work.

### V3-03C2a durable acceptance boundary

V3-03C2 is split because SQLite receipt commit and filesystem publication cannot
form one ACID transaction. C2a adds only the isolated durable acceptance receipt
and replay fence; C2b will separately own prepared intent, immutable filesystem
publication and crash recovery. The detailed C2a authority, canonical receipt,
migration, adversarial and rollback contract is
`v3-03c2a-agent-acceptance-plan.md`.

A C2a receipt may be created only from the private success capability carried by
an outcome actually accepted by `AgentGateway`; a bare or separately constructed
`ValidatedBundle`, `AgentResult`, or backend `VALID` assertion is not accepted.
The receipt binds the complete task/result/invocation/schema/output evidence and
gateway check time under one semantic fingerprint and one unique replay key in
the isolated V3 SQLite store. It is pre-cutover evidence only: it performs no
filesystem operation, publishes no authoritative research artifact, and grants
no Candidate, DomainJob, scheduling, retry, research/trade eligibility, approval,
execution, or capital authority.

### V3-03C2b immutable filesystem publication boundary

V3-03C2b consumes only a same-store committed C2a receipt and adds the separate
filesystem authority that C2a intentionally omitted. One immutable intent binds
the complete ordered receipt output/source set, one selected output, one
controlled-root target and exact replay semantics. SQLite commits that PREPARED
intent before any protocol file is created. The repository then reopens and
hashes every current staging source, writes and fsyncs an intent-owned temporary
snapshot, publishes it through a no-replace same-filesystem hard link, proves
the target is the exact same filesystem object and bytes, and only then appends
a separate COMMITTED row.

Recovery uses only the committed C2a receipt, persisted intent and current
filesystem facts. A target is recoverable before COMMITTED only when the
intent-owned marker/snapshot proves ownership and the complete source set and
target still match; equal bytes without ownership are never adopted. Targets
are never overwritten, repaired, deleted, quarantined or renamed away. Source,
target and temporary paths are confined to an explicit isolated root with
portable canonical path rules and symlink/junction/reparse/non-regular-file
fencing. SQLite/filesystem ACID is never claimed.

The authoritative contract, crash matrix, generation-8 migration, compatibility,
rollback and acceptance tests are in
`v3-03c2b-immutable-publication-plan.md`. COMMITTED remains pre-cutover cognitive
artifact evidence only and grants no Candidate, DomainJob, research/trade,
scheduling, approval, execution or capital authority.

## Product Control API

Queries include system status, candidate list/detail/explanation, jobs, runtime
health, recent failures, performance and daily reports. Commands include bounded
pause/resume/retry/refresh/acknowledgement and, only behind existing strongest
gates, policy or exact live approval actions.

Sequencing (2026-09-18): the horizontal remainder of this boundary — system
status, runtime health, recent failures, performance, daily-report reads, the
northbound transports, and the command families — is deferred behind the
V3-04V vertical bridge (implementation plan section 4.6.1) until that bridge
establishes the semantic/runtime truth these reads must report. The completed
V3-04A/B/C read contracts are final and unchanged. When the deferred reads
return as separately contracted slices, they must — per L-015 — expose
operational completion and semantic health as separate dimensions rather
than collapse them into one bit.

Every command carries actor, transport, request/idempotency key, risk class,
target and expected version, authorization/confirmation evidence, and audit
metadata. Risk classes are:

```text
READ_ONLY < OPERATIONAL < TRADING_POLICY < LIVE_CAPITAL
```

Natural-language intent or a browser button never bypasses the application's
authorization, approval snapshot, risk, preflight, or execution checks.

### V3-04A product control read boundary

V3-04A adds the first slice of this boundary: one transport-neutral,
read-only, in-process application contract in
`trader/application/product_control_read.py`. One explicitly injected
`ProductControlReadPort` returns a single cross-resource immutable snapshot
of the exact authoritative Candidate, DomainJob, `AgentAcceptanceReceipt`,
and `AgentPublicationRecord` values; one deterministic
`ProductControlReadFacade` serves candidate, job, and
accepted-agent-activity list/get reads with fixed orderings, bounded
deterministic pagination, a typed snapshot-pinning continuation cursor, and
typed fail-closed secret-safe failures that never fall back on corruption
(L-012). Every public response and read model carries the exact V1 contract
version — including responses that report an unsupported request version;
the candidate read model self-verifies its action against the authoritative
projection; snapshots bind each publication to the exact receipt id and
semantic fingerprint; and a list response's continuation cursor must bind
the response version, resource, snapshot id, and a genuinely advancing
offset. It exposes no job idempotency/claim capability, no
acceptance/publication idempotency key, nonce, resolved-root/filesystem
identity, or protocol-internal path, and derives no policy beyond the
authoritative candidate action projector. There is no store adapter here:
the real V3-store snapshot adapter is separately reviewable V3-04B. The
authoritative contract, ordering/cursor/failure semantics, and acceptance
matrix are in `v3-04a-product-control-read-plan.md`. Behavior change: yes,
additive isolated application package; production behavior change: no.

### V3-04B product control store snapshot adapter

V3-04B supplies the store adapter 04A deliberately omitted:
`ProductControlStoreSnapshotAdapter` in
`trader/application/product_control_store.py`, the concrete read-only
`ProductControlReadPort` over one exact, explicitly supplied,
already-open, already-validated isolated V3 `CandidateStore` — never a
caller path, environment default, or V2 source. The adapter opens only
its own private connection on the store's derived ordinary file (a
`mode=ro` URI plus `PRAGMA query_only`), probes the supplied store's
connection exactly once, never writes, initializes, or migrates, and
guards connection, cache, and generation behind exactly one
adapter-owned lock. `load(None)` is one atomic full-row cross-resource
capture inside a single deferred read transaction: re-prove the bound
file and current V3 identity/ledger/table shapes (which pins the read
snapshot), require a clean `foreign_key_check`, then read every row of
the authoritative tables in deterministic primary-key order — no policy
filter or future table — strictly reconstructed through the existing
shared codecs and validators: every Candidate with its complete
event-ordering, adjacency, head, and native/imported-origin lineage
proof; every DomainJob with its full transition chain and head; every
due selection's exact event/outcome link; every receipt; and every
publication derived from its exact intent/commit join with receipt id
and semantic-fingerprint binding. Corruption is surfaced, never
filtered away (L-012).

Identity is deterministic: the raw source digest and the minted
`pcv1-<lowercase SHA-256>` snapshot id both hash canonical JSON tagged
with the public `v3.product-control.store-snapshot.v1` schema.
Unchanged truth returns the exact same cached snapshot object — the
injected clock is not called and capacity is not consumed — while
changed truth mints a fresh id over exactly schema, source digest,
`captured_at`, and generation. Pinned reads are cache-only against the
bounded retained-snapshot FIFO: `load(exact_id)` returns the exact
retained object or `None`, never a reread, reconstruction, or
rebinding. Failures carry fixed secret-safe text with no `__cause__`
or `__context__`: readable sources failing an identity, foreign-key,
decode, lineage, chain, link, or publication proof are
`ProductControlSourceCorrupt`; missing, locked, replaced, or closed
sources are `ProductControlSourceUnavailable`. The adapter mutates
nothing, decides no policy, and is imported by no production module;
production authority remains V2 until V3-10. The authoritative
contract and acceptance matrix are in
`v3-04b-product-control-store-snapshot-plan.md`. Behavior change: yes,
additive isolated application adapter; production behavior change: no.

### V3-04C product control candidate explanation

V3-04C adds the candidate explanation query to the 04A read boundary:
`ProductControlReadFacade.explain_candidate` serves one candidate's
exact current `CandidateRead`, typed lineage origin (`native` /
`legacy_import`, anchored to the recorded persistence origin
constants), exact lineage anchor `Candidate`, total complete event
count, and one bounded page of ordered safe event reads — sliced from
typed timeline evidence the 04B adapter now derives inside its
existing one-transaction strict capture, reusing the already decoded
projection, origin, imported-anchor proof, ordered event records,
semantic fingerprints, and recording times with no second decode,
query, connection, transaction, or policy. Typed event identity is
the `(candidate_id, result_version)` pair — never a delimiter string
and never the SQLite row id — complete history order is ascending
`result_version` with exact prior/result state and version adjacency
from one exact anchor to the current head, zero-event timelines are
valid, and the native anchor is the exact discovered version-0
snapshot (proven at timeline construction through the domain value
contract) while an imported anchor may legitimately start later under
the capture's linked-export proof. The
`ProductControlSnapshot` gains the trailing default-empty
`candidate_timelines` tuple: existing V1 callers, constructors, and
list/get semantics are unchanged, timelines present are proven (no
orphans, no duplicates, exact agreement with the mechanically
projected head `Candidate` — the exact anchor for zero events, else
the anchor's identity and `created_at` with the final event's state,
version, attachments, and `occurred_at`), and explaining a
present candidate without exactly one complete matching timeline —
including a legacy default-empty snapshot — fails closed as
`SOURCE_CORRUPT`, never as absence (L-012). The safe event projection
exposes only schema version, prior/result state and version,
occurrence/recording times, input fingerprint, ordered evidence
SHA-256 digests (never raw refs), semantic fingerprint, typed
terminal reason, strategy id, approval fingerprint, originating job
id/attempt, and occurrence id — structurally omitting the command
idempotency key, actor, raw evidence refs, and row id — and adds no
prose, summary, inferred reason, retry/action/eligibility field, or
per-event required action; the current action is only the
authoritative projection of the exact current candidate. The
contract version stays 1, the request pins `snapshot_id` or a
`candidate_explanation`-bound cursor (never both) with a
candidate-id-only query fingerprint, page size stays bounded 1..200,
a success carries exactly one `CandidateExplanationRead` whose
present continuation cursor binds that exact fingerprint, a nonempty
returned page, and an offset strictly below the total event count,
the complete history is validated before any page is sliced, and the
fixed failure precedence (TypeError, unsupported version, request/
binding invalidity, one load, load failures over absence, corruption
for a present candidate without a complete timeline, success only on
exact linkage) never falls back on corruption. Snapshot identity is
unchanged: timelines are deterministic projections of the same raw
rows and never alter the content-addressed source digest or the
`pcv1-` envelope, and unchanged-truth reuse, cache-only pinned
replay, retention/eviction, and restart behavior remain exact. The
authoritative contract and acceptance matrix are in
`v3-04c-product-control-candidate-explanation-plan.md`. Behavior
change: yes, additive isolated application query/read models and
snapshot timeline evidence; production behavior change: no.

## Daily-review sidecar deterministic mechanics (V3-04V, planned)

This section states the contract the V3-04V vertical bridge will deliver
before the V3-05 Prefect POC. It is planning only: no part of it is
implemented, and it grants no production authority, production cron
registration/replacement, trading, or T-2 reach. It runs against recorded
inputs and fixtures and writes only to the isolated V3 data root.

- **Continuation is durable and job-owned.** The sidecar occurrence is
  represented by one or more DomainJobs plus durable checkpoint/evidence
  state in the isolated V3 store; every continuation boundary across
  prepare/spawn/collect/finalize is durable and runtime/job-owned, and the
  exact one-job-versus-multiple-job decomposition is decided by the V3-04V
  implementation contract/ADR. V3-04V1 has frozen that decomposition as one
  occurrence-scoped parent `DomainJob` plus the exact ordered
  `intent`/`completed` checkpoint chain specified in
  `v3-04v1-daily-review-sidecar-foundation-plan.md`, and delivered that
  foundation: the pure sidecar occurrence/checkpoint contracts in
  `trader/jobs/daily_review_sidecar.py`, the canonical checkpoint
  codec and the private `DailyReviewSidecarRepository`
  (`register`/`get`/`get_by_job_id`/`append_checkpoint`, reachable only
  through `CandidateStore.sidecar_repository()`) in
  `trader/persistence/`, and isolated schema generation 9
  (`daily-review-sidecar-checkpoints-v1`) with its two append-only
  tables and the frozen genuine-v8 migration. Every append/replay
  decision is scoped inside the occurrence the command's
  `occurrence_id` binds (the pair-scoped replay edge), a new append
  strictly revalidates the stored registration fingerprint against the
  current immutable parent projection, and a parent already running on
  its final authorized attempt remains valid checkpoint authority. This
  foundation records
  facts only — it executes no phase, calls no Agent backend, reconciles
  no completeness, authorizes no delivery, selects no routing, and
  exposes no Product Control surface; the later V3-04V sub-slices own
  those boundaries. Continuation across process exit, session
  loss, or agent restart resumes from durable job/checkpoint state or
  fails closed — it is never an OpenClaw `sessions_yield`, an in-memory
  Agent wakeup, or a prompt-loop promise (L-001 amendment; #142/#226
  zero-spawn and non-finalize).
- **Completeness is out-of-band and deterministic.** An independent
  reconciler reconstructs expected versus actual side-effect completeness
  (spawned judges, produced artifacts, deliveries) from durable evidence
  alone; the in-band self-check cannot cover runtime non-execution and is
  never the completeness authority.
- **Delivery authorization happens at the actual publish boundary.** A
  manifest covering every delivery path, with content digests verified at
  publish time, is the only delivery authorization; verification of one of
  several paths authorizes nothing (#255/#260).
- **Routing/fallback policy is centrally owned.** Call sites select among
  approved routing/fallback options at most; their parameters cannot bypass
  the approved policy (#238). V3-04V2a has delivered the pure half of this
  boundary as `trader/agents/routing.py` per the authoritative
  `v3-04v2a-central-agent-routing-policy-plan.md`: a versioned immutable
  module-owned registry (route policy contract version 1; one active route
  per role, validated once at import, no registration/mutation API) is the
  sole authority that turns an approved `AgentRouteSelection` plus
  `AgentTaskBusinessInputs` — the entire caller-controlled boundary, which
  contains no task type, backend, profile, model, fallback, tool, schema,
  prompt, policy, or fingerprint field — into an `AgentTask` through the
  single public central factory `route_agent_task`. The approved registry
  and its active-identity view are module-private constants, and the
  factory path validates and constructs only through frozen private
  bindings, so reassigning any public module or package name can neither
  swap the approved policy nor alter a routed output (the #238
  central-policy bypass closure); registry construction requires exact
  `AgentRole` coverage with contiguous per-role 1..N versions, no
  duplicate version, the active route being the highest registered
  version, and route keys reused only across versions of one role's
  family, never across roles. The registry version 1
  pins the two daily-review judge routes: Judge A on dedicated profile
  `polymarket-judge-a` with primary `kimi/k3` and the one native fallback
  `zai/glm-5.2`, Judge B on dedicated profile `polymarket-judge-b` with
  primary `zai/glm-5.2` and no fallback, both `read_input`-only, both
  bound to the same dual-judge output schema identity and the same
  versioned judge prompt plus project eval policy digest literals (the
  eval policy being the daily-operator skill's eval policy reference
  pinned by its exact baseline digest; never read at runtime). Every
  covered policy dimension is proven by a deterministic
  lowercase-SHA-256 route fingerprint over
  domain-separated canonical JSON; the snapshot re-proves it, and the
  returned `RoutedAgentTask` carries a module-private capability minted
  only by the central factory and bound to that exact snapshot/task pair,
  so a constructed lookalike rejects. Unknown role/key/version, stale
  versions, duplicate/reused/conflicting registry entries, corrupt
  fingerprints, and business-input defects fail closed with fixed
  secret-safe text; a pure upgrade validator enforces append-only route
  versioning while old selections stay stale. The slice constructs
  immutable in-memory values only: it invokes no `AgentGateway.run`, calls
  no backend, binds no transport/profile, and changes no production or V2
  routing — binding the accepted handoff to a route-aware backend that
  proves the configured runtime profile matches the approved snapshot
  (never the fixed `polymarket-specialist` backend, never an explicit
  spawn model argument) is the separately contracted V3-04V2b boundary,
  and a routed task stays inert until that facade binds it. Behavior
  change: yes — a new isolated V3
  routing-policy contract API; production behavior change: no.

  V3-04V2b has delivered that binding boundary as
  `trader/agents/backends/openclaw_route.py` per the authoritative
  `v3-04v2b-route-aware-openclaw-backend-binding-plan.md`: the
  `RouteAwareOpenClawFacade` holds only injected ports, its one public
  invocation accepts exactly one genuine current `RoutedAgentTask`
  (re-proven before any port call through the V2a module-private
  `_validate_routed_agent_task_for_binding` handoff over the
  strengthened mint-time capability fingerprints), reads the strict
  frozen read-only `OpenClawRuntimeProfileEvidence` exactly once
  through the injected source and requires exact profile/primary/
  ordered-fallback/ordered-tool equality with the approved snapshot,
  a validity window covering the one trusted clock read, and the
  verifier's exact boolean `True` — every missing, stale, future,
  conflicting, wrong, corrupt, or unprovable evidence value fails
  closed with fixed secret-safe text before the transport is called,
  with no profile or route fallback; freshness is additionally
  re-proven against the backend dispatch clock read immediately
  before request construction, so evidence expiring between the
  binding proof and the dispatch rejects with zero transport calls.
  The outbound `OpenClawRouteBoundTransportRequest` is
  capability-gated: the module-private invocation-local binding is
  the sole construction authority and every field must be exactly
  the binding's own proven value, so no caller can supply, rebuild,
  or replace any profile, route, or profile-proof value. It carries
  the transport contract version, the approved profile id, the
  deterministic session key, the task and its canonical envelope,
  the route/profile-evidence fingerprints, and — as complete
  audit/proof material derived solely from the binding, never as
  overrides — the exact complete `AgentRouteSnapshot` and the exact
  complete accepted profile evidence, so the southbound transport
  renders the complete route-binding execution proof from the request
  alone. No model, provider, fallback, tool, schema, or task-type
  override field exists, so the historical explicit call-site model
  spawn of #238 is structurally unrepresentable and the envelope's
  model facts stay audit metadata only. The facade's southbound port
  is the distinct `OpenClawRouteBoundTransport` (one `run` of the
  exact route-bound request) — separate from the reviewed V3-03C1
  `OpenClawTransport` fixed-profile port, with neither public port
  redefined or widened. The
  invocation-local bound backend reuses the exact OpenClaw
  clock/deadline/one-call/exception/decode/result semantics through
  one shared private dispatch helper in the C1 adapter (public
  fixed-profile behavior unchanged), and the invocation-local
  verifier decorator re-proves the complete route snapshot, profile
  evidence, route fingerprint, and approved profile id from the
  digest-checked execution bytes before delegating the unchanged
  bytes to the existing execution-evidence verifier — so the
  unchanged `AgentGateway` acceptance, C2a receipt semantic
  fingerprint, and C2b publication binding carry an authenticated
  content-addressed link to the complete route/profile proof with no
  schema change. The facade holds no mutable route/profile/evidence/
  session state: every call re-proves and rebinds, routes A and B may
  run concurrently or repeatedly through one facade, each physical
  invocation still requires a fresh business-input invocation id, and
  effective-model/fallback authority stays entirely with the existing
  `AgentResult`/gateway rules. The capability is pre-cutover,
  uncomposed, and hermetic: no concrete production profile source or
  verifier exists, no V2 or production runtime, profile, prompt,
  cron, config, database, strategy, research regime, risk, approval,
  or execution behavior changes, and `#229` fairness/capacity policy
  is not consumed. Behavior change: yes — an isolated V3 route-aware
  backend binding capability only; production behavior change: no.

The V3-05 Prefect POC schedules these mechanics and never redefines them.

## Operational versus semantic outcome (L-015, planned)

Operational/runtime completion is orthogonal to semantic/domain health. A
process exit 0 or a Prefect `COMPLETED` state is operational evidence only
and is never sufficient for a GREEN semantic outcome. A GREEN claim
requires machine-readable semantic outcome evidence, independently
verified, with the expected source/provider/candidate coverage actually
met. Outcomes must distinguish truthfully among success, degraded,
partial, no-op, and unknown; the exact public type names are a later
contract (ADR 10), not these words. Stale or missing evidence resolves to
unknown and fails closed, and an evaluation/reference baseline advances
only after an independently verified GREEN outcome. This duality is an
invariant of the plan (invariant 11), not an implemented contract: the
future Product Control status/runtime/failure reads must expose both
dimensions, and the outcome vocabulary will be frozen in its own
separately contracted slice.

## Decision evidence and replay (L-014, planned)

This section states the L-014 decision evidence/replay architecture as a
later-phase contract (V3-09A/V3-09B slices); it is not implemented, and it
is explicitly not part of the V3-04V vertical bridge.

- **Capture at the consumption point.** Decision-time inputs are captured
  where consumed: repository/code revision as an identity (the repo SHA /
  code revision), while configuration, prompt, schema, and the
  producer/retrieval inputs are captured as exact bytes plus hashes as
  applicable — together with the requested/effective model and fallback
  path, session/delegation evidence, market snapshot, feature snapshot,
  retrieval/web evidence bytes, raw producer output, validated output,
  strategy definition/config/calibration identity, and the
  gate/risk/sizing/account state actually used, each as applicable to the
  decision kind. Missing decision-time inputs may not later be
  reconstructed and presented as exact.
- **Capture failure downgrades, never rewrites.** A capture failure may
  only truthfully downgrade readiness to PARTIAL or NON_REPLAYABLE as
  appropriate; it must not change the original trading/decision outcome.
- **Two replay modes.** Deterministic strategy replay (frozen inputs, no
  LLM, no network) and frozen-context research replay (full
  producer-visible context re-runnable offline against a new model) are
  distinct capabilities with distinct completeness requirements and are
  never conflated; the exact V3 enum/type names that encode the
  distinction are deferred to V3-09A.
- **Verifier-derived readiness.** Replay readiness is computed by an
  independent verifier from bound observable facts, never a producer
  self-report. The plan-level readiness vocabulary is exactly
  FULL/PARTIAL/NON_REPLAYABLE; exact V3 enum/type names are deferred to
  V3-09A.
- **Hindsight exclusion.** Settlement/hindsight labels are append-only and
  physically excluded from replay inputs; suspected leakage downgrades
  readiness rather than being repaired away.
- **Write-once, content-addressed, exact lineage.** Evidence is stored
  write-once and content-addressed; the same identity with different
  content is a conflict that poisons the identity — the conflicting
  evidence is quarantined, never silently replaced or repaired.
- **Backup acceptance.** Online-consistent backup, a manifest with content
  hashes, independent second-copy verification, scratch restore plus
  `quick_check`, and reference-safe retention; backups are
  manifest-referenced evidence, never an authority that can shadow live
  truth.

The V2 #236 PR-A implementation on `master` (replay-readiness SSOT,
`ReplayBundleV1`, audit CLI) is semantic precedent and a fixture source,
not vocabulary or implementation authority: no current V2 path, cron, Feishu
delivery, or pipeline glue becomes V3 authority by relabeling.

## Compatibility projection

Existing CLI command names/JSON envelopes, run artifacts, dashboard GET routes,
strategy snapshots, approval fingerprints and order idempotency keys remain
stable during migration. Before an authority switch, V3 projections are
read-only comparisons. After a switch, legacy workflow fields are derived
one-way from V3 truth and contain no independent decision logic.

## Data continuity tiers

V3 is not required to reproduce every V2 workflow, session, or runtime row.
Financial and audit facts—orders, fills, remote IDs, settlements,
reconciliations, immutable strategy snapshots, historical approvals, audit
events, diagnostics, and remote-ambiguity evidence—must be migrated or remain
permanently queryable in a read-only V2 archive.

Candidate, workflow, automation, research, performance, and eval lineage is
imported when its identity and evidence can be proven. Ambiguous imports become
`legacy_unresolved` and can never imply `TRADE_ELIGIBLE`. Prefect history,
unexecuted temporary jobs/leases/retries, Agent sessions/cache, and rebuildable
UI projections may restart at cutover.

A fresh V3 store never means deleting, moving, renaming, or overwriting the V2
live database. The V2 database remains a read-only historical source and the V3
cutover records an explicit timestamp and import manifest.

Decision-time evidence (L-014, planned V3-09A/V3-09B) joins these tiers:
exact decision-time bytes captured at the consumption point, with
verifier-derived replay readiness, are continuity facts — gaps are
classified honestly (PARTIAL/NON_REPLAYABLE), never back-filled — and
backup acceptance requires online-consistent backup, manifest/hash,
independent second-copy verification, scratch restore plus `quick_check`,
and reference-safe retention as described in the L-014 section above.
