# V3 architecture implementation plan

Status: approved implementation plan; V3 development gate passed

Date: 2026-09-02

Integration branch: `v3`

Baseline commit: `cc5a5cd3a5198a9529f86d7e89cdbc4d22dc01cc`

Primary RFC: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

## 1. Decision and two-gate model

`master` remains the stable V2 architecture line. V3 work branches from and merges
back into `v3`; a V3 feature PR must not target `master`. Production
hotfixes made on `master` must be deliberately backported to `v3`
with their original tests and operational evidence. V3 changes do not flow back
to `master` merely because they have merged into the V3 integration branch.

The branch topology is deliberately simple:

```text
master                         # V2 production/stability line
└── v3                         # long-lived V3 integration line
    ├── codex/v3-00-architecture
    ├── codex/v3-01-candidate-state
    ├── codex/v3-02-domain-jobs
    ├── codex/v3-03-agent-gateway
    ├── codex/v3-04-control-api
    ├── codex/v3-05-prefect-sidecar
    ├── codex/v3-06-web-console
    ├── codex/v3-07-scheduler-migration
    ├── codex/v3-08-pydanticai-shadow
    ├── codex/v3-09-cutover-hardening
    └── codex/v3-10-explicit-cutover
```

Each work branch starts from the latest reviewed `v3` and its PR targets `v3`.
The reviewed V3-00 merge is the development baseline. Do not keep the architecture
lines synchronized with recurring bidirectional merges. A V2 P0/P1 correctness,
security, or data-safety fix is brought into `v3` deliberately, with the source
issue/PR, applicability analysis, and a decision to backport or reimplement
against the new authority boundary.

This document is V3-0: an implementation plan only. It changes no production
behavior, database schema, cron job, prompt, trading rule, strategy definition,
risk limit, or approval path.

The original single Start Gate is replaced by two independent gates.

### 1.1 V3 development gate — passed

V3-00 architecture foundation and characterization has been reviewed and merged
into the isolated `v3` integration branch. V3 implementation may proceed without
waiting for #142, #131, a quiet V2 P0/P1 observation window, or row-by-row V2/V3
runtime equivalence. Those V2 reliability issues remain independently owned by
`master`; only necessary correctness, security, fund-safety, or data-safety fixes
are deliberately backported or reimplemented in V3.

Development permission does not grant production cron, database, or live
execution authority. Before V3-10, V3 may consume only immutable read-only
production exports/snapshots for non-authoritative comparison. V3 code never
opens or writes the live V2 database, never registers/replaces/disables a V2
production cron, and persists all shadow evidence in an isolated V3/test data
root. Each phase remains isolated, hermetic, reviewed, and behavior-preserving at
the strategy/research/risk/approval/execution boundaries.

### 1.2 Production cutover gate — required for V3-10

Production remains on V2 until a separate Go/No-Go review proves:

1. candidate, job, control, agent, and runtime invariants through unit, property,
   characterization, migration, chaos, concurrency, and end-to-end tests;
2. exact-head Linux full-suite success and applicable Agent eval evidence;
3. no refactor-induced strategy, research regime, calibration, sizing, risk,
   approval, or live-execution semantic change;
4. the phase-defined paper/shadow or deterministic-equivalence observations,
   using recorded inputs or immutable read-only exports and an isolated V3 data
   root before cutover;
5. restorable production DB, memory, deployed cron, and prompt backups;
6. no unresolved remote ambiguity, account-trust halt, or financial
   reconciliation gap;
7. fail-closed behavior under runtime/backend outage, worker crash, duplicate
   delivery, DB lock, deadline, and capacity pressure; and
8. a rehearsed migration and rollback path retaining `master`/V2.

“No production behavior change” remains an acceptance criterion, not a
best-effort intention.

## 2. Inputs reviewed

The plan is based on the current code at the baseline commit, not only on the
target diagram in #143. The review covered:

- #143 and its Product Control API/Web Console amendment;
- failure and recovery history in #54, #55, #92, #94, #96, #99, #108, #112,
  #119, #120, #121, #127, #130, #131, #132, #135, #138, and #142;
- rollout and future-work context in #90, #107, #110, and #126;
- `README.md`, `DESIGN.md`, `docs/automation.md`, `docs/scheduling.md`,
  `docs/evals/*`, `docs/evolution/*`, `docs/TODO.md`, and the 2026-08-09
  OpenClaw takeover review;
- the current workflow, scheduler, retry, research, execution, approval,
  settlement, storage, migration, diagnostics, and reporting modules under
  `trader/`;
- the deployed-job mirror in `openclaw/cron/cron-manifest.yaml` and all current
  Polymarket prompts under `openclaw/prompts/`;
- the loopback Web Console server, Pydantic read models, SQLite projections,
  and static client under `trader/dashboard_*`.

The 2026-08-09 takeover review is useful history but is superseded where #143
assigns deterministic orchestration authority to Python/SQLite and limits
OpenClaw to northbound conversation and a southbound cognitive backend.

## 3. Architectural invariants

These rules hold before, during, and after migration:

> **It is forbidden to change strategy behavior, risk parameters, the research
> regime, or live execution semantics on the grounds of “refactoring.”**

Architecture work must not contain opportunistic predictor, calibration, lambda,
sizing, research-output, scheduling-policy, approval, or execution optimization.
If such a change is ever desired, it requires its own post-V3 issue, evidence,
review, and rollout; it is not part of #143.

1. Python owns deterministic transitions, validation, idempotency, deadlines,
   leases, retry classification, and execution gates.
2. `trader.db` is the business/domain source of truth. Prefect state, OpenClaw
   sessions, prompt transcripts, and filesystem artifacts are evidence or
   operational state, never competing business truth.
3. A candidate is the aggregate root. A daily workflow/occurrence groups work
   for audit and scheduling but never decides another candidate's state.
4. Live-capital authority remains human unless the already-configured narrow
   automatic policy applies. V3 does not expand that policy.
5. The exact approval snapshot, strategy definition/version, market snapshot,
   and execution idempotency key remain immutable and fail closed.
6. LLM output is untrusted typed input. An agent may decide what evidence to
   investigate, but cannot choose control flow, retry policy, file destination,
   state transition, shell command, or capital action.
7. Production isolation is enforced physically and in code. Tests never move,
   rename, replace, open, or mutate `data/trader.db`.
8. Migration is additive and reversible at the code-routing boundary. There is
   no destructive down migration and no indefinite dual source of truth.
9. The Web Console remains loopback-only and read-only until a separately
   reviewed command surface is implemented through the same typed application
   service used by the conversational console.
10. Strategy, sizing, risk, supported competitions, and 90-minute market scope
    are frozen throughout the architecture migration.

## 4. Target boundaries

```text
OpenClaw conversational console        Web Console
             |                              |
             +------ Product Control API ---+
                             |
                     Application services
            queries / commands / risk classification
                             |
       +---------------------+----------------------+
       |                     |                      |
Candidate aggregates    Durable jobs          Trading boundary
events + projection     leases + attempts     approval + execution
       |                     |                      |
       +---------------------+----------------------+
                             |
                    SQLite business SSOT

Prefect ---- operational adapter only: schedule, task runtime, timeout, logs
AgentGateway ---- typed cognitive boundary
                   +-- OpenClawBackend (production first)
                   +-- PydanticAIBackend (shadow/POC only, later)
```

### 4.1 Domain layer

Proposed package: `trader/domain/`.

- `candidate.py`: `Candidate`, `CandidateState`, immutable identity, current
  version, terminal reason, and transition methods.
- `candidate_events.py`: typed event payloads and event versioning.
- `transitions.py`: transition table, prerequisites, terminal-state rules, and
  candidate-local invariants.
- `candidate_actions.py`: pure candidate-local `required_action` projection
  onto the exact V2 vocabulary (V3-01C).
- `occurrence_projection.py`: pure read-only workflow occurrence audit
  roll-up delegating required actions candidate-locally (V3-01D).
- `errors.py`: `ErrorClass`, `ErrorScope`, and safe public error envelopes.
- Existing market, research, strategy, approval, order, settlement, and result
  models remain in place initially; they move only when a PR can preserve their
  serialized contracts exactly.

The candidate identity ADR must settle the stable key before schema work. The
default proposal is `(workflow_id, candidate_key)` for legacy rows plus a new
opaque `candidate_id` for V3 references. Market ID alone is insufficient because
one market can have multiple prepared lineages; strategy ID is too late because
no-trade candidates may never produce a strategy.

### 4.2 Application layer and Product Control API

Proposed package: `trader/application/`.

- `candidate_service.py`: candidate commands and transition orchestration.
- `job_service.py`: create, claim, renew, finish, retry, and expire durable jobs.
- `control_api.py`: transport-neutral query/command facade.
- `queries.py` and `commands.py`: frozen Pydantic request/response contracts.
- `risk.py`: `READ_ONLY`, `OPERATIONAL`, `TRADING_POLICY`, and `LIVE_CAPITAL`
  classification plus authorization requirements.
- `audit.py`: actor, transport, request ID, risk class, target, result, and
  evidence reference for every command.

Required queries from #143:

- `system_status`
- `list_candidates`, `get_candidate`, `explain_candidate`
- `list_jobs`, `get_runtime_health`, `list_failures`
- `get_performance`, `get_daily_report`

Required command families, introduced only in later PRs:

- operational: pause/resume, safe-job retry, refresh research, acknowledge alert;
- policy: set runtime policy;
- live capital: approve the exact current action.

The API is initially an in-process Python interface. HTTP is a transport adapter,
not the domain boundary. This avoids making URL handlers or OpenClaw prompts the
new orchestration layer.

### 4.3 Candidate aggregate

The canonical state vocabulary is:

```text
DISCOVERED
T24_RESEARCH_PENDING
T24_RESEARCH_VALID
T24_FINALIZED
T2_SCHEDULED
T2_RESEARCH_PENDING
T2_FINALIZED
NO_TRADE | TRADE_ELIGIBLE
EXECUTION_PENDING
EXECUTED | REJECTED | REMOTE_UNKNOWN
SETTLED
REVIEWED
```

Not every candidate reaches every state. `NO_TRADE` and `REJECTED` are terminal
for capital action but may still advance through result/review bookkeeping when
the required evidence exists. `REMOTE_UNKNOWN` is a fail-closed trust state, not
a retry invitation. Expiry and deterministic invalidity are recorded as typed
terminal reasons rather than invented strategies or workflow-wide failure.

Each transition must atomically persist:

- expected prior state and aggregate version;
- event type and schema version;
- input fingerprint and idempotency key;
- evidence/artifact references and their hashes;
- originating job/attempt and occurrence IDs;
- error class/scope when applicable;
- actor/producer and timestamps;
- resulting state, terminal reason, and aggregate version.

A transition uses optimistic version checking inside `BEGIN IMMEDIATE`. Replaying
the same idempotency key returns the recorded result; the same key with different
semantic input is a storage conflict.

V3-01C implements the candidate-local `required_action` portion of this phase
as a pure projection in `trader/domain/candidate_actions.py`:
`project_candidate_required_action(candidate)` maps every `CandidateState`
onto the exact V2 `required_action` vocabulary through an exhaustive
state-keyed table, fails closed on non-Candidate input, and only
`TRADE_ELIGIBLE` can project `approve_trade`; `NO_TRADE` stays `none` even
when an unrelated sibling is trade-eligible, because the projection accepts
no workflow/sibling, clock, filesystem, database, config, or service input.
`T24_RESEARCH_VALID` and `T2_FINALIZED` re-run their deterministic command as
compat entries without fabricating research evidence or approving early. The
projection is not wired into `trader/operations.py`, the CLI, automation,
persistence, or the dashboard, and no V2 production module imports it; the
workflow occurrence projection (V3-01D, below) and legacy V2 reads remain
later V3-01 work.

V3-01D implements the workflow occurrence portion of this phase as
`project_workflow_occurrence(workflow_id, candidates)` in
`trader/domain/occurrence_projection.py`: a pure, immutable audit projection
that materializes the candidate snapshot exactly once and returns
deterministic `OccurrenceCandidateView` records sorted by
`(candidate_key, candidate_id)`, each copying the candidate's evidence
exactly and carrying a `required_action` delegated to
`project_candidate_required_action` for that candidate only. Exhaustive
immutable `CandidateStateCount`/`CandidateActionCount` buckets (declaration
order, zeros included) total the occurrence, and the frozen records fail
closed on direct construction: count fields must be real non-negative
integers (`bool` and non-integer numerics are rejected) and every state and
action bucket must exactly match the candidate views, so a forged record
cannot redistribute counts behind a correct total. There is deliberately no
workflow-level `required_action`, pending action, stage, or candidate
selector — #130/#132 proved a shared workflow advertisement leaks one
sibling's decision onto another (a terminal `NO_TRADE` candidate was
advertised as `approve_trade`). The projection performs no legacy V2 reads,
persistence, or wiring (deferred to V3-01E), no V2 production module imports
it, and production authority remains V2 until V3-10.

V3-01E1 implements the export-parsing half of the legacy V2 read path as
`parse_v2_candidate_export(payload, expected_sha256)` in a new isolated
`trader/compat/` package: a pure bytes-in/DTO-out parser with no path,
file, database, environment, config, artifact, or service access. It
requires real bytes and the exact caller-supplied lowercase SHA-256
digest, rejects malformed UTF-8/JSON, duplicate JSON object keys,
unknown/missing keys at every structured level, wrong `$schema`
constants, and noncanonical envelope UTC timestamps, rebuilds each
`legacy` record as the existing `LegacyCandidateExport`, verifies
`snapshot_hash` against `legacy_semantic_fingerprint` (an invariant each
`V2CandidateObservation` also enforces on direct construction),
preserves the exact verified payload digest as immutable
`payload_sha256` provenance on the parsed export so the V3-01E2b
comparison can bind its evidence to the exact export bytes, and rejects
duplicate `source_ref` and duplicate proven nonblank
`(workflow_id, candidate_key)` pairs. Known-valid states, terminal
reasons, and canonical timestamps become existing domain types while
nullable or invalid scalar evidence is preserved verbatim for later
`legacy_unresolved` classification — nothing is inferred or repaired —
and `observed_required_action` is carried as a string or null without
interpretation. The parser's only trader imports are the exact
`trader.domain.candidate`, `trader.persistence.legacy_import`, and
`trader.persistence.serialization` modules — no repository, store, or
other persistence module. The deterministic V2/V3 comparison (below)
and any repository import wiring stayed pending at this phase: this
phase performs no database read/write, routing, or authority change,
and no V2 production module imports `trader/compat`.

V3-01E2a is the behavior-preserving prerequisite for that comparison,
split out because implementation review found a correct comparison must
reuse the exact legacy identity/state proof rules or malformed legacy
snapshots could be reported as matches. The `Candidate` snapshot
invariant body is extracted into the pure `validate_candidate_snapshot`
validator that `Candidate.__post_init__` delegates to (unchanged check
order and messages); the pure `legacy_identity_problem` and
`legacy_state_problem` proofs in `trader.persistence.legacy_import`
become the single legacy-proof source of truth, the state proof reusing
the shared validator without constructing any aggregate; and the
isolated V3 repository import classification delegates to them with
unchanged precedence — trade authority, snapshot hash, identity, state —
and reason strings. No comparator, routing, database schema, authority,
strategy, research, risk, approval, execution, scheduler, API, or
production V2 behavior changes in this phase. E2a passed review, local
validation, and CI and merged in #153; the comparison was then split
once more into the V3-01E2b1 result contracts (below) and the
V3-01E2b2 engine (also below).

V3-01E2b1 implements the contract half of the comparison on top of
reviewed E2a: the typed `V2ComparisonStatus`
(`match`/`mismatch`/`unresolved`) and `V2ComparisonReason` enums and the
frozen/slots `V2ComparisonEntry`, `V2ComparisonStatusCount`, and
`V2ComparisonResult` records in `trader/compat/v2_comparison.py`,
exported from the package `__init__`. The result carries the exact
export provenance (`export_id`, canonical UTC `exported_at`, verified
`payload_sha256`), per-entry evidence sorted by
`(source_ref, candidate_id)` with unique attributions and an exact
`entry_count`, and exhaustive zero-inclusive status counts in
declaration order; each entry keeps `observed_required_action` as the
raw exported string and carries only the typed claims a
fixed-precedence classification establishes. Direct construction fails
closed: every reason belongs to exactly one status, evidence is
required exactly where that precedence establishes it and forbidden
where it does not, match/mismatch reasons must match their stored
compared evidence, and every `v3_state`/`projected_required_action`
pair is revalidated against the immutable `CANDIDATE_REQUIRED_ACTIONS`
mapping — so a forged `NO_TRADE` entry claiming `approve_trade` fails
closed while only `TRADE_ELIGIBLE` can carry it (#130/#132) — and there
is no singular workflow action, stage, pending action, or candidate
selector. The phase shipped no engine: no pairing, candidate iterable
materialization, export traversal, or classification run, and no
`Candidate` import or construction. b1 passed review, local validation,
and CI and merged in #154.

V3-01E2b2 implements the comparison engine half on top of reviewed b1:
`compare_v2_export_with_candidates(export, candidates)` in
`trader/compat/v2_comparison.py`, exported from the package `__init__`,
a pure observation-only comparison of one already-parsed
`V2CandidateExport` against an independent iterable of V3 `Candidate`
snapshots, materialized exactly once. It touches no path, file,
database, environment, config, artifact, or service; it never
constructs, imports, or transitions a `Candidate` — including
transitively: the shared state proof it reuses validates through the
same pure `validate_candidate_snapshot` validator the `Candidate`
constructor delegates to, without instantiating any aggregate — and
never mutates its inputs. It rejects a wrong export type,
non-iterable/text candidates, non-`Candidate` items, duplicate
`candidate_id`, and duplicate exact `(workflow_id, candidate_key)`
values. Pairing is proven-and-exact only — identity proven by the
shared V3-01B rules (the pure `legacy_identity_problem`/
`legacy_state_problem` validators in `trader.persistence.legacy_import`,
to which the repository import also delegates; never a comparator-local
copy) with both legacy coordinates exactly equal to the candidate's
key, never trimmed, inferred, repaired, or fallen back. Classification
uses typed `match`/`mismatch`/`unresolved` statuses with typed
deterministic reasons and a fixed precedence (identity proof,
counterpart existence, V2 state proof, V2 action proof, then the field
comparison): a pair matches only when the V2 legacy state is proven by
the same shared full-snapshot rules — a superficial `CandidateState`
enum value is not state proof — and equals the V3 state, and the V2
`observed_required_action` is an exact `CandidateRequiredAction` value
equal to the candidate's reused `project_candidate_required_action`
projection; valid differences classify as state/action/both mismatch;
unproven V2 identity, state, or action, a missing V3 counterpart, and a
V3 candidate without a V2 observation are unresolved, with every
unproven V2 record kept as a distinct `source_ref`-attributed entry and
every unpaired V3 candidate a distinct `candidate_id`-attributed one
(#130/#132). The module's trader imports are its own
`trader.compat.v2_export`, `trader.domain.candidate`,
`trader.domain.candidate_actions`, and the pure
`trader.persistence.legacy_import`/`serialization` modules. Repository
import wiring stays pending: this phase performs no database
read/write, routing, or authority change, and no V2 production module
imports `trader/compat`.

### 4.4 Durable jobs and failures

Proposed package: `trader/jobs/`.

`DurableJob` is candidate-scoped unless its declared subject is an occurrence,
provider, or system. Its minimum contract is:

- `job_id`, `job_type`, `subject_type`, `subject_id`;
- `scheduled_at`, `deadline_at`, `status`;
- `attempt_count`, `max_attempts`, lease owner/claim token/expiry;
- input/output hashes and idempotency key;
- `ErrorClass` and `ErrorScope`;
- created/started/completed timestamps and runtime reference.

Error classes: `TRANSIENT`, `DETERMINISTIC`, `INVALID_OUTPUT`,
`DEADLINE_EXPIRED`, `REMOTE_STATE_UNKNOWN`, `AUTH`, `QUOTA`, and
`INTERNAL_INVARIANT`.

Error scopes: `TASK`, `CANDIDATE`, `OCCURRENCE`, `PROVIDER`, and `SYSTEM`.

The classification is based on known side effects and recovery authority, not
only on Python exception class. The execution taxonomy from #127 remains the
hard boundary: pre-submission deterministic failure cannot open a system halt;
ambiguous remote submission or remote-confirmed/local-failed persistence can.

V3-02A implements the taxonomy half of this phase as the isolated
`trader/jobs/` package: the exact typed `ErrorClass`/`ErrorScope`
StrEnums with the lower-case values above and the minimal frozen/slots
`ErrorClassification` value object pairing one actual member of each.
Direct construction fails closed on non-members (raw strings are never
coerced, both fields are required) and there is no error
message/detail/`last_error` field in this phase. The pair is
descriptive evidence only — no retry/halt/backoff/terminal property,
scheduler action, exception or text classifier, or execution command —
and no class/scope combination is forbidden:
`REMOTE_STATE_UNKNOWN` + `SYSTEM` is representable #127 evidence, yet
the taxonomy itself can never open or close the account-trust halt.
The historical boundaries hold: persisted error text is never a retry
control signal (#120), only the protected execution boundary
establishes remote-side-effect certainty and account trust (#127),
and capacity/fairness/deadline scheduling is never inferred from an
error class (#131). The package imports only the standard library, is
imported by no V2 production module, and changes no production
behavior; the pure DomainJob aggregate/lifecycle remains pending
(V3-02B), then isolated job persistence (V3-02C, decomposed into the
C1 job-store substrate, C2 atomic transition/event persistence, and C3
lease/deadline authority), before any read-only V2 Base/T-2/recovery
mapping slice.

V3-02B1 implements the immutable snapshot half of V3-02B in the same
isolated `trader/jobs/` package: the exact `JobStatus`
(scheduled/claimed/running/completed/failed/expired) and
`JobSubjectType` (candidate/occurrence/provider/system) StrEnums, the
frozen/slots `JobIdentity` (`job_id`, opaque non-empty `job_type`,
`subject_type`, `subject_id`, `idempotency_key`), and the frozen/slots
`DomainJob` snapshot with UTC `scheduled_at`/`deadline_at`,
`attempt_count`/`max_attempts`, the current lease owner/claim
token/expiry, the required immutable `input_ref`/`input_hash`, the
paired optional `output_ref`/`output_hash`, optional
`ErrorClassification` evidence, an optional `runtime_ref` (operational
provenance, not status-gated evidence), and the UTC
`created_at`/`started_at`/`completed_at` timestamps. Construction is
strict and non-coercing (actual enum members, non-empty text, real
ints with `bool` rejected, lowercase 64-character SHA-256 hex digests,
UTC-aware datetimes, `deadline_at >= scheduled_at`, no timestamp
preceding `created_at`, `completed_at` not preceding `started_at`),
lease fields and output fields are each all-present-or-all-absent, and
each status admits exactly its own evidence shape — `scheduled`
carries no lease/start/completion/output/error evidence, `claimed`
adds an active lease, `running` adds `started_at`, and terminal
`completed`/`failed`/`expired` drop the lease and require
`completed_at`, with `completed` requiring output evidence and
forbidding error evidence while `failed`/`expired` require terminal
error evidence. `runtime_ref` is optional operational provenance that
no status requires or forbids. `job_type` deliberately stays opaque
non-empty text
until the later mapping PRs prove a vocabulary; rejection messages are
fixed safe text that never echoes the rejected value. B1 adds no
transition, state-advancing constructor, persistence, claim/reclaim,
deadline evaluation, retry/halt/capacity/fairness policy, scheduler
action, or execution command: the pure lifecycle transition kernel is
V3-02B2 (below), then the isolated job snapshot store (V3-02C1) with
atomic transition/event persistence (V3-02C2) and lease/deadline
concurrency (V3-02C3) to follow. The package stays stdlib-only, imports
no V2 production
module, is imported by none, and changes no production behavior.

V3-02B2 implements the pure lifecycle transition kernel half in the
same isolated `trader/jobs/` package (`job_transitions.py`): the
exact `JobTransitionKind` StrEnum
(claim/start/requeue/complete/fail/expire), the frozen/slots
`JobTransition` command (kind, non-empty per-command
`idempotency_key` distinct from the job-level
`JobIdentity.idempotency_key`, the exact current
`expected_attempt_count` stale guard, the UTC `occurred_at`, and only
the kind-specific lease/output/error/runtime evidence), the
frozen/slots `JobTransitionResult` evidence record (the new immutable
`DomainJob` snapshot plus prior/result status, prior/result attempt
count, command idempotency key, occurrence time, and explicit
output/error/runtime evidence; no event persistence), the one pure
`apply_job_transition(job, command)` function, and the typed
secret-safe domain rejections for stale attempt
(`StaleAttemptRejection`), illegal edge (`IllegalEdgeRejection`), and
invariant/evidence violations (`TransitionInvariantRejection`). The
closed transition table is exactly claim scheduled→claimed, start
claimed→running, requeue claimed|running→scheduled, complete
running→completed, fail claimed|running→failed, expire
scheduled|claimed|running→expired; every other kind/status pair,
every same-state transition, and every transition out of a terminal
status fails closed, and no edge is ever chosen from an exception
class, elapsed time, attempt count, Prefect state, scheduler state,
or historical error. Only `claim` increments `attempt_count`, exactly
once, requiring an unconsumed attempt and a complete new
lease/token/expiry triple ending strictly after `occurred_at` and no
later than `deadline_at`; because claim is also the sole entrance to
claimed/running, a claimed/running source at attempt zero is
unreachable lifecycle evidence and fails closed on apply and on direct
result construction alike (scheduled attempt zero, including
scheduled->expire, and scheduled-after-requeue counts stay valid);
start/requeue/complete/fail are
attempt-owned commands that must carry the exact current claim token
(a pure snapshot precondition) with `occurred_at` before the active
`lease_until`; `start` preserves the lease, sets
`started_at = occurred_at`, and may attach one optional `runtime_ref`;
`requeue` is an explicit caller decision clearing the lease and all
current-attempt evidence while preserving the consumed attempt count
and failing closed when no future attempt remains (its optional
classification is audit evidence on the result only, never a current
retry signal, #120); `complete` requires paired output evidence and
forbids error evidence; `fail` requires caller-supplied
`ErrorClassification` and may carry paired partial-output evidence;
`expire` needs no attempt-owner token and requires a classification
whose class is exactly `DEADLINE_EXPIRED`. Identity, job type/subject,
job-level idempotency key, scheduled/deadline/created times, max
attempts, and input ref/hash are immutable across every transition.
The timestamp boundary is clock-free and deterministic (no transition
before `scheduled_at`/`created_at`; non-expire kinds strictly before
`deadline_at`, `expire` at or after it; completion never precedes a
preserved `started_at`), and the idempotency boundary carries the
per-command key with deterministic equality but performs no lookup,
replay, deduplication, conflict check, transaction, compare-and-swap,
or event write — V3-02C owns same-key replay and conflict behavior,
atomic claim/reclaim, lease extension, repository fencing,
deadline-enforcement authority, and the isolated job
persistence/event store. Error evidence stays descriptive only, with
no retry/halt/capacity/fairness property and no
sibling/lane/priority/capacity selection (#127/#131). The module
stays stdlib + own-package only, is imported by no V2 production
module, and changes no production behavior.

Codex adversarial review of the V3-02B2 implementation records LOCAL
REVIEW PASS. Three review blocker families were fixed by Claude before
PASS: forged `JobTransitionResult` occurrence timestamps, result-shape
runtime/started provenance reachability, and impossible claimed/running
`attempt_count=0` sources/results, now fail-closed by the B2
result-record occurrence-time and reachability proofs. Local
validation at PASS: focused jobs 657 passed / 7 skipped; all V3 1353
passed / 7 skipped; Windows characterization 15 passed with the four
known fcntl collection blockers excluded; changed-file Ruff and
`git diff --check` clean. The phase changes no production authority or
behavior; B2 was accepted and merged in #159 (`06807ae`), and V3-02C
was decomposed into the three sequentially reviewable slices C1/C2/C3
before implementation began.

V3-02C1 implements the isolated job snapshot store substrate in
`trader/persistence/`: the isolated store's schema moves to v2 with the
exact `(2, "job-store-v1")` ledger entry and one `jobs`
current-projection table carrying every `DomainJob` field as
typed/indexable columns (`job_id` primary key, globally unique
job-level idempotency key, fail-closed CHECK constraints on status/
subject/error vocabularies, attempt bounds, lease and output pairing,
and per-status evidence shapes, plus only subject-identity and
status/deadline indexes). Fresh stores initialize the cumulative
schema and both ledger rows in one transaction; an exact v1 store
upgrades to v2 additively under `BEGIN IMMEDIATE` with DDL and ledger
committing together and existing candidate/event/import rows preserved
field-for-field; exact v2 reopen is a no-op; missing, gapped,
duplicated, unknown, newer, partial, or foreign/mixed ledger or shape
history fails closed without repair. The narrow `JobRepository` is
exposed only through `CandidateStore.job_repository()` behind the
private-capability/foreign-key-enabled construction pattern, and its
C1 API is exactly `create` (initially reachable scheduled snapshots
only — actual `scheduled` status, `attempt_count == 0`, no
lease/start/completion/output/error/runtime evidence — inserting the
supplied immutable snapshot verbatim with exact replay returning the
stored snapshot and typed secret-safe conflicts on either collision
key) plus `get`/`get_by_idempotency_key` reconstructing the exact
immutable domain value fail-closed on corruption. No update,
transition application, event persistence, claim/reclaim, lease
extension, deadline operation, compare-and-swap, command-level replay,
scheduler query, delete, or import/backfill exists in C1, and no V2
production module imports or calls the repository. Behavior change:
yes — isolated pre-cutover V3 storage gains scheduled-job create/read
persistence; production behavior change: no.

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

V3-02C2 implements that slice in the same isolated store
(`trader/persistence/`): schema v3
(`job-transition-events-v1`) adds the append-only
`job_transition_events` ledger — integer primary key, foreign key to
`jobs`, positive event schema version, per-job sequence from 1,
command idempotency key, lowercase SHA-256 semantic fingerprint,
canonical complete prior-snapshot/command/result payloads, typed
prior/result statuses and attempt counts, and UTC `recorded_at`, with
`UNIQUE (job_id, sequence)` as the exact lookup edge and
`UNIQUE (job_id, idempotency_key)` as the replay edge, all validated on
open — plus a fresh cumulative v1/v2/v3 initialization, an exact
transactional concurrent-safe v2 -> v3 migration preserving every row,
a ledger-prefix preflight that rejects a store already carrying any
later-generation table before a lower migration writes anything, a
no-op current reopen, and fail-closed partial/newer/malformed
rejection with every C1 live-path/identity guard kept. The private
`JobRepository` gains `apply_transition(job_id, command)` —
`BEGIN IMMEDIATE`, exact reload/decode and full ordered event
chain/head validation before any replay or conflict decision, same-key
replay returning the validated original result with no write
(different semantics is a typed fixed secret-safe conflict), the pure
kernel, and one atomic event-plus-
projection commit compare-and-swapped on the job id, prior status,
exact attempt count, and null-safe prior claim token with rowcount one
— and `events(job_id)` for deterministic immutable typed reads whose
strict canonical decode recomputes the fingerprint, re-runs the kernel
over prior+command, and proves anchors/identity/adjacency/immutable
fields/head agreement, with typed secret-safe not-found/CAS/corruption
failures and suppressed value-bearing exception chaining. The
fingerprint is schema-tagged canonical JSON over every command field
except the idempotency key; B2 fencing is unchanged and cross-job key
reuse is allowed. No renewal/reclaim, due scan, policy, adapter,
runtime, CLI, API, UI, V2 surface, or order semantics is added. The
full contract and the recorded review evidence live in
`docs/architecture/v3-contracts.md` (V3-02C2 section).

V3-02C3a implements the first separately contracted V3-02C3 slice —
owned lease renewal only — across the same isolated packages:
`trader/jobs/job_transitions.py` gains exactly the `renew` kind and
the two owned-lease same-status edges (claimed -> claimed, running ->
running, the sole same-state transitions in the closed table), with a
command carrying exactly the existing idempotency key, exact expected
attempt count, occurrence time, and owner/token/expiry triple and no
other evidence; requiring the exact current owner, token, and
attempt, occurrence strictly before the current lease expiry and the
hard deadline, a new lease strictly beyond the current one and no
later than the deadline (occurrence at either boundary rejects, an
equal new lease rejects, a new lease exactly at the deadline is
allowed), changing exactly `lease_until` on success, proving the same
occurrence-time and provenance evidence on direct result
construction, and never inferring any retry from an error class or
history. Persistence flows through the unchanged C2
`apply_transition`/event authority — one full prior/command/result
event plus the projection swap atomically, structural event schema
stayed at v1, exact replay/conflict semantics unchanged — while the
SQL compare-and-swap is strengthened to bind the exact prior status,
attempt count, null-safe owner, token, and lease expiry: `BEGIN
IMMEDIATE` serialization keeps a later distinct-key renewal reloading
the committed head and strictly extending the current lease, and the
strengthened binding is defense-in-depth that fails closed and rolls
back atomically on any unexpected projection mutation between the
validated read and the swap. The isolated store ledger
bumps to exactly `(4, "job-lease-renewal-v1")` as an atomic
capability-marker migration owning no table and changing no DDL
shape: fresh cumulative v1-v4 initialization, exact transactional
v3 -> v4 upgrade preserving every row, no-op v4 reopen, concurrent
upgrade safety, and newer-ledger fencing of older binaries, with all
C1/C2 isolation and corruption guards kept. The full contract lives
in `docs/architecture/v3-contracts.md` (V3-02C3a section); no
reclaim, expired-lease recovery, due/deadline scan or selection,
scheduler/runtime, adapter, CLI/API/UI, worker policy, order or
execution semantics, or V2 surface is added.

V3-02C3b implements the second separately contracted V3-02C3 slice —
atomically reclaiming one explicitly identified expired-lease job —
across the same isolated packages: `trader/jobs/job_transitions.py`
gains exactly the `reclaim` kind and its two edges (claimed ->
claimed, running -> claimed, always returning to `claimed` so a
replacement worker issues the existing `start` separately), with a
command carrying exactly the existing idempotency key, exact expected
attempt count, occurrence time, and the complete new
owner/token/expiry triple — and no prior-owner credential,
runtime/output evidence, or error classification. The kernel
requires the exact current claimed/running snapshot with a positive
attempt count and an unconsumed attempt, `occurred_at` at or after
the expired `lease_until` and strictly before the hard `deadline_at`,
a new lease strictly after the occurrence and no later than the
deadline, and a rotated claim token while the owner may stay the
same logical worker (the rotated token plus incremented attempt is
the stale-process fence); success increments the attempt exactly
once, replaces the lease triple, sets status to `claimed`, and
clears the prior attempt's `started_at`/`runtime_ref`, with no
output/error/completion evidence created and recovery never an
action authorized by the expired owner or inferred from an error
class or history. Old-owner commands are fenced twice after a
reclaim (stale expected attempt plus superseded token), and reusing
the prior token for a reclaim is itself rejected. Persistence flows
through the unchanged C2 `apply_transition`/event authority — one
full prior/command/result event plus the projection swap atomically,
structural event schema stayed at v1, exact replay/conflict semantics
unchanged, no reclaim scan/list/query API — while the existing
projection CAS binds the exact prior status, attempt, null-safe
owner, token, and lease-until: two same-time distinct-key competing
reclaims cannot both win (the loser reloads the fresh active lease
and new attempt and fails closed; a genuinely later command reclaims
only after that newer lease also expires and another attempt
remains), and the prior-lease expiry plus token rotation are proven
by reapplying the pure kernel to the frozen prior snapshot + command
in the event chain. The isolated store ledger
bumps to exactly `(5, "job-expired-lease-reclaim-v1")` as an atomic
capability-marker migration owning no table and changing no DDL
shape: fresh cumulative v1-v5 initialization, exact transactional
v4 -> v5 upgrade preserving every row byte-for-byte, no-op v5 reopen,
concurrent upgrade safety, and newer-ledger fencing of older binaries
(a v5 store fences a pre-C3b binary), with all C1/C2/C3a isolation
and corruption guards kept and production V2 storage untouched. The
full contract lives
in `docs/architecture/v3-contracts.md` (V3-02C3b section); no C3c
deadline/due scan or cross-row atomic selection, scheduler/runtime,
adapter, CLI/API/UI, worker policy, generic retry policy, order or
execution semantics, or V2 surface is added.

V3-02C3c implements the third separately contracted V3-02C3 slice —
the deadline/due read scan and idempotent cross-row atomic selection —
in the same isolated packages: `trader/persistence/` adds the strict
frozen `JobDueSelectionRequest` (a global selection key, the exact UTC
`occurred_at`, the explicit claim lease triple, and an explicit
classification whose class is exactly `DEADLINE_EXPIRED`), the
canonical request codec with its schema-tagged semantic fingerprint,
the pure eligibility predicate and `(deadline_at, scheduled_at,
job_id)` total order over decoded Python UTC datetimes, and two
store/repository-only APIs: read-only `due_jobs(occurred_at)` (every
persisted row strictly reconstructed before eligibility — no SQL time
predicate can hide a corrupt row — chains of every returned row
validated, no mutation, no ownership) and one-`BEGIN IMMEDIATE`
`select_due(request)` (an overdue winner applies the existing
tokenless `expire`, a due scheduled winner the existing `claim`, both
built with the request key as the per-job command key and the selected
snapshot's current attempt count; event, projection, and selection
outcome commit atomically together, or one durable `none` outcome
commits for an exact empty scan; an earliest-winner lease mismatch
fails closed without substituting a later row; `DomainJob`, the
transition vocabulary, and every C3a/C3b edge stay unchanged). The
selection idempotency key is globally unique with same-key/same-request
replay returning the originally recorded result — including the
original `None`, before or after later advancement — and any semantic
difference a typed secret-safe conflict; a non-empty outcome references
exactly one existing transition event and replay strictly re-proves
the request, both fingerprints, the selected job's full chain/head,
and the outcome/event binding, while corruption, forged bindings,
noncanonical payloads, and drift fail closed without repair. The
isolated store ledger bumps to exactly `(6, "job-deadline-due-selection-v1")`
with the minimal append-only `job_due_selections` ledger (globally
unique selection key, request fingerprint, canonical request payload,
exact outcome, unique nullable event foreign key with the outcome/
reference pairing CHECK, UTC `recorded_at`): fresh cumulative v1-v6
initialization, exact transactional v5 -> v6 upgrade preserving every
row byte-for-byte, no-op v6 reopen, concurrent upgrade safety, and
newer-ledger fencing of older binaries (a v6 store fences a pre-C3c
binary), with all C1/C2/C3a/C3b isolation and corruption guards kept
and production V2 storage untouched. The full contract lives in
`docs/architecture/v3-contracts.md` (V3-02C3c section); no
scheduler/runtime/Prefect/OpenClaw wiring, adapter, V2 mapping,
CLI/API/UI, lane/batch/capacity/fairness/retry/backoff policy (#158
capacity mechanisms remain later scheduler/application work — this
slice supplies only the generic deadline-ordered repository
primitive), order or execution semantics, or V2 surface is added.

### 4.5 Agent boundary

Proposed package: `trader/agents/`.

- `contracts.py`: versioned `AgentTask`, `AgentResult`, artifact references,
  provenance, tool policy, cutoff, deadline, and schema identity.
- `gateway.py`: submit/poll/cancel semantics and typed validation.
- `backends/openclaw.py`: the first production adapter, built from current K3
  dispatch/session/provenance logic.
- `backends/pydantic_ai.py`: later shadow-only adapter; never a prerequisite for
  T-2 or live execution.

`AgentTask` includes task type, subject, requested model/capability, immutable
input references and hashes, knowledge cutoff, deadline, tool policy, output
schema name/version/hash, and provenance requirements. `AgentResult` includes
effective provider/model, fallback path, status, validated output, artifact
references, usage/latency, and validation errors.

The northbound OpenClaw conversational console and southbound
`OpenClawBackend` are different principals with separate permissions. The
console may call Product Control API operations allowed to the operator. The
backend can only fulfill a typed cognitive task and cannot call control commands.

V3-03A implements the contract half of this boundary as the isolated
`trader/agents/` package — exactly `contracts.py` (the immutable,
versioned `AgentTask`/`AgentResult` envelopes plus their nested frozen
records and typed vocabularies over envelope contract version 1, with
strict non-coercing fail-closed construction and fixed secret-safe
rejection text) and `backend.py` (the one-method `AgentBackend`
Protocol; no concrete backend, submit/poll/cancel/retry surface) —
per the Codex-approved exact data contract in
`docs/architecture/v3-03a-agent-contract-plan.md`, with the code
mapping recorded in the V3-03A section of `v3-contracts.md`. Standard
library only, no V2 imports/wiring, no gateway/backend implementation,
codec, session, network, tool, file, persistence, scheduler, or CLI
surface: behavior change is the new isolated contract API alone, and
production behavior is unchanged.

V3-03B implements the deterministic acceptance kernel of this boundary
as `trader/agents/gateway.py` — `AgentGateway` over six explicitly
injected dependencies (the backend plus the trusted `ArtifactSource`,
`SchemaSource`, `ExecutionEvidenceVerifier`, `OutputValidator`, and
`GatewayClock` ports), the closed `GatewayReason` vocabulary, and the
strict frozen `ArtifactContent`/`ValidatedBundle`/`GatewayOutcome`
records — per the Codex-approved contract in
`docs/architecture/v3-03b-agent-validation-plan.md`, with the code
mapping recorded in the V3-03B section of `v3-contracts.md`. The
kernel is deterministic and in-memory only: it accepts one
invocation's untrusted result into an immutable validated bundle and
never promotes, stages, persists, schedules, retries, or trades. The
`gateway.py: submit/poll/cancel` sketch above predates the approved
contract; there is deliberately no submit/poll/cancel surface, no
promotion port, and no concrete transport — those stay separately
contracted (03B2/03C, then 03C's OpenClaw adapter). Standard library
only, no V2 imports/wiring: behavior change is the new isolated
application API alone, and production behavior is unchanged.

V3-03C1 implements the first concrete backend adapter while preserving that
kernel boundary: `trader/agents/backends/openclaw.py` renders an immutable
`AgentTask` into a versioned bounded canonical OpenClaw request, invokes one
exact injected typed transport/session-runner port exactly once, and strictly
decodes its untrusted response into the existing `AgentResult`. It returns only
opaque transport-staged output/evidence references; it performs no artifact
read/write/move/promotion, persistence, replay, retry, scheduling, domain
transition, or trading action. The real CLI/network/session/filesystem
transport and production composition root remain absent; hermetic fakes prove
the minimal `AgentTask -> OpenClawBackend -> AgentGateway` accepted/rejected
vertical. The exact contract and incident/L-001/L-008/L-009 mapping live in
`v3-03c1-openclaw-backend-plan.md`. Behavior change is additive isolated API;
production behavior remains unchanged before V3-10.

### 4.6 Runtime adapter

Proposed package: `trader/runtime/` with `prefect_adapter.py` and flow modules.

Prefect owns operational schedule, task execution, timeout, retry invocation,
and logs. It does not store candidate truth, choose transitions, classify live
risk, or replace SQLite leases/idempotency. `trader.db` stores only opaque
Prefect deployment/flow/task references needed for audit.

Prefect has a separate database and credentials from production business state.
Its first POC is the post-delivery daily-review sidecar from #142. Migration
order after acceptance is sidecar, core daily review, recovery dispatcher, base
scan, and T-2 last. T-2 cannot migrate until dense-cohort, duplicate-invocation,
deadline, lease-loss, and restart tests are green.

## 5. Current-to-target code map

| Current code or artifact | Current authority/problem | V3 owner and disposition |
|---|---|---|
| `trader/operations.py` | Large workflow service; shared stage dispatch plus candidate-specific repairs | Split transition logic into candidate application service. Retain a compatibility facade until all callers move. |
| `trader/operations_models.py` | Workflow-wide stage/status vocabulary | Keep occurrence/audit DTOs; candidate next-action truth moves to candidate aggregate. |
| `trader/operations_storage.py` | Stage attempts and shared-row progress/error repair | Becomes legacy projector/adapter; candidate events and versions become transition authority. |
| `trader/automation.py` | Durable T-2 rows, leases, capacity, claim fencing, reconciliation | Preserve proven algorithms; generalize behind job repository without changing T-2 policy. Migrate T-2 last. |
| `trader/net_recovery.py`, `trader/recovery_dispatch.py` | Separate durable network retry authority; base owns claims while T-2 uses passive gates | Map rows to typed jobs/errors after candidate/job core is proven; preserve ownership split. |
| `trader/daily.py` | Deterministic run directories, manifests, fingerprints, research briefs, finalization, strategy artifacts | Keep as deterministic domain services; replace filesystem control decisions with explicit command results and event references. |
| `trader/k3_dispatch.py`, delegation ledger/context modules | Deterministic OpenClaw spawn, staging, validation, promotion, provenance and fallback evidence | Extract versioned AgentGateway/OpenClawBackend contracts while preserving staging and effective-model checks from #99/#108/#112. |
| `trader/execution.py` | Preflight, remote submission, reconciliation, side-effect-aware failure taxonomy | Remains a protected trading boundary behind application commands; no generic job retry may call execution. |
| `trader/approvals.py`, `trader/auto_execution.py` | Exact snapshot approval, narrow auto policy, halt semantics | Remain authoritative. Product Control API delegates; it never duplicates approval logic. |
| `trader/storage.py`, `trader/schema.sql`, `trader/migrations.py` | SQLite domain store; current schema version 5; additive migrations and live DB guard | Add repositories/tables through numbered migrations; retain immutable strategy and execution tables. V3 candidate truth rehearses in the isolated `trader/persistence/` store (V3-01B: own SQLite file, `application_id`, and migration ledger, never `trader.db`) until the V3-10 cutover; this row's V2 machinery stays untouched before that. |
| `trader/cli.py` | Composition root plus very large command/application facade | Shrink to transport/composition adapter. Preserve command names, JSON envelopes, and exit behavior during compatibility window. |
| `trader/dashboard_read.py`, `dashboard_models.py` | Hand-written read projections over current tables | Move behind Product Control API query handlers/read models; retain existing response shapes until versioned replacement exists. |
| `trader/dashboard_server.py` | Loopback-only GET server; non-GET returns 405 | Retain unchanged through read-only V3 console phases. Add commands only in a separately secured transport PR. |
| `trader/dashboard_static/*` | Three read-only views: match day, assets/performance, diagnostics/recovery | Evolve to #143's seven product views using shared API DTOs and `DESIGN.md`; no duplicated state logic in JavaScript. |
| `openclaw/prompts/scan-12h.md` | Prompt currently branches and loops over deterministic work | Reduce to typed console invocation once Python flow owns branching/checkpointing. |
| `openclaw/prompts/t2-dispatch.md` | Prompt interprets required actions and continues a session loop | Replace with thin worker trigger only after durable job migration; T-2 is last. |
| `openclaw/prompts/recovery-dispatch.md` | Thin but still interprets dispatcher output | Replace after recovery job adapter is proven. |
| `openclaw/prompts/daily-review.md` | Cognition, mechanics, delivery, eval, judging, evolution, SQL and backup coupled in one sampled program | #142 defines the core/sidecar boundary this decomposition follows, but its production convergence does not block development. Deterministic mechanics move to Python and cognitive steps become AgentTasks; production prompt replacement stays behind V3-10. |
| `openclaw/cron/cron-manifest.yaml` | Repository mirror of deployed schedules, not runtime truth | Initially unchanged. Later generated/validated deployment manifest; deployed runtime remains explicitly observable. |

## 6. Database migration strategy

### 6.1 Additive V3 schema

Exact names are finalized by ADR and migration review, but the proposed tables
are:

- `candidates`: current projection, identity, occurrence/market references,
  state, terminal reason, version, and timestamps;
- `candidate_events`: immutable transition log with schema version,
  idempotency key, evidence hashes, job/attempt reference, and prior/resulting
  versions;
- `durable_jobs`: generic scheduling, lease, deadline, subject, status, and
  latest error fields;
- `job_attempts`: immutable attempt history and runtime references;
- `agent_tasks`, `agent_attempts`, and `agent_results`: typed cognitive work and
  provenance without using prompt/session state as truth;
- `control_command_audit`: northbound actor, risk class, request fingerprint,
  authorization evidence, outcome, and target version;
- optional `runtime_refs`: opaque Prefect identifiers only.

Foreign keys point to existing market, workflow, strategy, approval, and order
rows where those entities exist. JSON is reserved for versioned payloads and
external evidence; state, identity, deadlines, leases, hashes, and classifications
remain indexed columns.

V3-01B implements the Candidate portion of this strategy in an isolated store:
`trader/persistence/` owns a dedicated V3-only SQLite file with its own
`PRAGMA application_id` (`0x56334331`) and `v3_schema_migrations` ledger,
opened only through an explicit caller-supplied path (no production default,
no `AUTO_POLYMARKET_DB_PATH` fallback) with fail-closed rejection of the live
V2 database — including symlink aliases — in every mode, and of V2-shaped,
foreign-application, mixed-marker, malformed, or newer-schema files. It is
pre-cutover rehearsal infrastructure: `trader/schema.sql`,
`trader/migrations.py`, `CURRENT_SCHEMA_VERSION`, and the existing V2
`Storage` are unchanged, and no production routing or authority changes.

### 6.2 Expand, backfill, compare, switch, contract

Steps 1–6 are implemented and rehearsed before V3-10 only against isolated V3
stores, copied fixtures, or immutable V2 exports. They do not expand or write the
live V2 database and do not route production commands. V3-10 repeats the
rehearsed import into the new production V3 store and performs the only production
authority switch.

1. **Expand:** add tables/indexes with `CREATE ... IF NOT EXISTS`; increment
   `CURRENT_SCHEMA_VERSION`; reject binaries older than the database as today.
2. **Backfill:** deterministically project legacy candidates from manifests,
   `workflow_stage_attempts.candidate_key`, strategies, approvals, orders,
   settlements, and terminal evidence. Never infer a favorable state from a
   shared workflow stage alone.
3. **Quarantine ambiguity:** rows with conflicting/missing lineage become
   `legacy_unresolved` import records and fail closed. They are not silently
   promoted to `TRADE_ELIGIBLE`.
4. **Shadow compare:** recorded V2 operations remain the reference while the V3
   projector independently computes state/next action in an isolated store.
   Comparison results are persisted outside V2 production authority and require
   zero unexplained mismatches over fixtures and the defined observation window.
5. **Switch authority in the isolated V3 runtime:** one reviewed routing flag
   changes V3 candidate commands to the V3 repository. In the same PR, legacy
   workflow fields become compatibility projections written from committed
   candidate events, not a second decision engine. This machinery is not enabled
   for production until V3-10.
6. **Contract later:** remove obsolete workflow decision branches only after all
   CLI, cron, console, recovery, and reporting consumers use the new service and
   rollback evidence has expired. Historical tables and events are retained.

There is no open-ended semantic dual write. In pre-cutover rehearsal, recorded V2
state is the reference and V3 is an isolated shadow; after the isolated V3 switch,
V3 is truth only inside that isolated runtime and legacy fields are one-way
compatibility projections. Production V2 remains sole authority until V3-10.

### 6.3 Backup and rollback

- Run a WAL-consistent backup and restore drill before the V3-10 production
  import/authority switch. No pre-V3-10 phase expands the live V2 schema.
- Run migration/backfill against a copied fixture or a DB selected through
  `AUTO_POLYMARKET_DB_PATH`; never relocate `data/` to isolate a test.
- A pre-switch rollback is a code rollback because new tables are additive.
- A post-switch rollback uses a compatibility build that reads the V3 tables and
  maintains the old CLI/API shapes. It never deletes V3 rows or runs a destructive
  down migration.
- If a transition is remotely ambiguous, rollback cannot clear the account trust
  gate. Normal reconciliation and explicit operator resolution remain required.

## 7. Compatibility layer

Compatibility is explicit and time-bounded:

- `DailyOperationsService` keeps its public methods while delegating to the new
  application services one command at a time.
- Existing CLI command names, required flags, JSON top-level envelopes,
  `required_action` values, and process exit semantics remain stable until a
  versioned CLI contract is announced.
- Current run-directory names, research staging/authoritative paths, manifest
  schemas, hashes, and strategy-plan artifacts remain readable and writable.
- Existing `/api/meta`, `/api/overview`, `/api/performance`,
  `/api/diagnostics`, workflow, and order-timeline GET endpoints remain available
  during the console migration.
- Existing OpenClaw cron prompts may invoke the compatibility CLI, but new
  branching/retry logic cannot be added to prompts after the deterministic
  Python equivalent exists.
- Existing strategy definitions, payload snapshots, approval fingerprints,
  order idempotency keys, risk limits, and settlement records are not rewritten.

Every compatibility adapter has an owner, metrics, and a deletion PR. It cannot
contain independent business rules; it translates shapes and delegates.

## 8. Web Console plan

The existing console is retained. Its current safety posture—loopback-only,
SQLite read-only connection, GET-only routes, no credential loading, and no
mutation controls—remains until command authorization is separately delivered.

The views evolve in this order:

1. overview/system status using Product Control API read models;
2. candidate board and candidate explanation/event timeline;
3. jobs/scheduler with attempts, leases, deadlines, and error scope;
4. agent activity with requested/effective model and validation provenance;
5. trading/execution with existing exact approval and reconciliation evidence;
6. performance/review with cash P&L kept distinct from decision evaluation;
7. operations commands, only after risk classification, authentication,
   authorization, CSRF/origin protection, idempotency, and command audit exist.

All UI work follows `DESIGN.md`: warm-cream surfaces, the single `#e60023`
accent only where permitted, documented semantic colors, 16/32/pill radii, no
decorative shadows or external assets, documented type hierarchy, keyboard
focus, and accessible status text. JavaScript renders API decisions; it does not
derive candidate state or action eligibility.

## 9. PR sequence

Every PR below is based on and targets `v3`. #143 is the architecture umbrella,
not an implementation PR. The default Codex task unit is exactly one phase PR.
If a phase still crosses more than one authority boundary or cannot be reviewed
and reverted independently, split it into sequential sub-PRs without pulling
later-phase scope forward.

| PR | Scope | Dependency and exit gate |
|---|---|---|
| V3-00 | Architecture foundation and characterization: ADRs, module/dependency map, typed contract drafts, current-behavior characterization tests, compatibility/migration/rollback plan, and SSOT boundaries | No schema authority, cron, research output, risk, or execution change. Architecture review is the gate for V3-01. |
| V3-01 | Candidate-scoped domain truth: aggregate/lifecycle, candidate `required_action`, workflow occurrence projection, legacy V2 reads, and #130/#132 fixtures | Do not rewrite scheduler or add Prefect. Execution semantics remain equivalent. Shadow/backfill/authority-switch machinery may be sequential sub-PRs but runs only in isolated V3 stores; production routing remains V2 until V3-10. |
| V3-02 | Durable DomainJob and error taxonomy: claim, lease, deadline, idempotency, `ErrorClass`/`ErrorScope`, and Base/T-2/recovery/eval adapters | Generic jobs must not absorb order submission or remote-ambiguity semantics. No execution-authority change. |
| V3-03 | Agent Gateway and `OpenClawBackend`: `AgentBackend`, typed `AgentTask`/`AgentResult`, requested/effective model, fallback, provenance, validation, staging, and deterministic promotion | Production-compatible OpenClaw backend first. No PydanticAI production path and no agent scheduler/domain authority. |
| V3-03C2a | Durable Agent acceptance receipt and replay fencing | Split from filesystem promotion: only a proven `AgentGateway` success can enter the isolated V3 SQLite receipt ledger; complete semantics are canonical and replay/conflict fenced. No filesystem publication or domain/trading authority. See `v3-03c2a-agent-acceptance-plan.md`. |
| V3-03C2b | Prepared intent, immutable filesystem publication and crash recovery | Must consume only a C2a receipt and close the SQLite/filesystem crash windows without overwrite, repair, guessing, or false success. Separate reviewed PR. |
| V3-04A | Product Control read boundary: one typed transport-neutral read-only in-process application contract — injected `ProductControlReadPort` snapshot plus deterministic `ProductControlReadFacade` for candidate/job/accepted-agent-activity list/get reads with typed cursors and fail-closed failures | Split from V3-04: no store/repository adapter (the real V3-store snapshot adapter is separately reviewable 04B), no commands, authorization, idempotency or audit plane, and no HTTP/Web UI/CLI/OpenClaw change. |
| V3-04B | Real read-only Product Control V3-store snapshot adapter implementing the 04A port with one atomic cross-resource SQLite snapshot, deterministic snapshot ids, and bounded in-process exact-replay cache | Explicit already-validated isolated CandidateStore only; strict all-row/domain reconstruction and corrupt/unavailable/snapshot-unavailable mapping; no schema migration, durable snapshot authority, transport, production composition, mutation, policy, or V2 behavior. |
| V3-04C | Product Control candidate explanation read: the additive `explain_candidate` query over the same 04A contract and 04B snapshot — typed timeline evidence derived in the existing one-transaction capture plus strict origin/timeline/safe-event read models with bounded event pagination | Contract version stays 1 and every existing 04A/04B request, response, ordering, cursor, and snapshot identity semantic is unchanged; complete strictly validated history before any page is sliced, safe event projection omits idempotency key/actor/evidence refs/row id, present-candidate-without-complete-timeline is corruption, and no action/transition policy is duplicated. No schema/migration, repository/domain, durable snapshot, transport, production composition, or V2 change. |
| V3-04 | Product Control API: one typed northbound boundary for OpenClaw Console and Web Console, command risk classes, authorization, idempotency, and audit | UI/LLM cannot bypass Kernel authority. Start read-only; privileged commands remain behind existing gates. |
| V3-05 | Isolated Prefect POC for `daily-review-sidecar` only | May be developed independently of #142 production convergence. Prove schedule, retry, timeout, crash/restart, history, observability, separate runtime store, and failure isolation. POC can be removed without changing Kernel design; production takeover remains gated. |
| V3-06 | Web Console V3 read models and UI: candidate, job, agent, runtime, risk/execution, review/eval/performance views | Preserve existing console and `DESIGN.md`. Prefer read-only; any safe operation uses V3-04 and a separate authorization review. |
| V3-07 | Operational scheduler adapters and migration rehearsal: sidecar, maintenance/backup/settlement helper, recovery, base, then T-2 last | One flow per sub-PR in an isolated runtime with recorded inputs or read-only exports, deterministic equivalence, observation, and rollback. It never registers, replaces, disables, or retires production cron; that happens only in V3-10. T-2 requires deadline/capacity evidence. |
| V3-08 | `PydanticAIBackend` shadow A/B on a non-critical cognitive task | Never replaces critical production research without a separate evidence gate. Compare validity, quality, latency, cost, provenance, and failure recovery. |
| V3-09 | Production hardening and cutover preparation: physical isolation, backup/restore and DB migration rehearsals, failure injection, unavailable-runtime fail-closed behavior, paper shadow, console consistency, and rollback runbook | Preparation only. It does not switch production cron, DB authority, or live execution. |
| V3-10 | Explicit production cutover | Separate Go/No-Go decision after required observation. Freeze V2 baseline, back up state, explicitly migrate runtime, and preserve the `master`/V2 rollback path. Never automatic. |

PR numbers are sequencing gates, not permission to merge concurrently. A phase
may use suffixes such as V3-01A/01B/01C when needed, but each sub-PR still changes at
most one core authority boundary. A PR that mixes schema migration, scheduler
migration, agent backend, and UI is invalid by construction. Temporary adapter
duplication is preferable to a big-bang DRY rewrite when it improves review and
rollback.

### 9.1 Codex execution protocol

Before starting any V3 phase, Codex must:

1. read the latest #143 body and owner amendments;
2. synchronize the latest reviewed `v3` and verify the work branch base;
3. verify the phase predecessor and V3 Development Gate; no phase before V3-10
   may take over production cron, database authority, or live execution.
   Pre-cutover observation consumes only immutable read-only exports/snapshots,
   writes evidence only to isolated V3/test storage, and cannot register,
   replace, disable, or retire V2 cron. V3-10 verifies the complete Production
   Cutover Gate and performs the only production switch;
4. submit a phase-level implementation plan naming touched modules, tests,
   migration impact, compatibility behavior, observation, and rollback;
5. implement only that phase and stop after its PR is ready.

Every V3 PR body must state `Behavior change: yes/no`. “Yes” is allowed only for
the architecture behavior explicitly approved for that phase; it never permits
strategy, predictor, research regime, calibration, lambda, sizing, risk,
approval, or live-execution changes. Each PR requires unit plus
characterization/regression coverage and an exact-head full-suite result.

## 10. Test strategy

### 10.1 Test layers

1. **Domain unit tests:** every legal and illegal candidate transition, terminal
   state, error class/scope, and version conflict.
2. **Property/state-machine tests:** arbitrary duplicate delivery, reordering,
   retry, lease expiry, and restart sequences never cause state regression,
   sibling interference, duplicate execution, or approval reuse.
3. **Migration golden tests:** empty DB, each historical schema version, realistic
   copied/anonymized row shapes, interrupted backfill, rerun, newer-schema reject,
   and ambiguous lineage quarantine.
4. **Compatibility contract tests:** frozen CLI JSON, artifacts, dashboard JSON,
   prompts' expected command envelopes, and strategy/approval fingerprints.
5. **Repository concurrency tests:** two claimers, lost leases, stale claim tokens,
   database lock, worker crash before/after commit, and idempotent replay.
6. **Agent contract tests:** timeout, invalid JSON/schema, partial artifact,
   unauthorized path, requested/effective model mismatch, quota/auth failure,
   fallback provenance, and duplicate callback.
7. **Runtime adapter tests:** Prefect restart, task replay, timeout and duplicate
   invocation with SQLite truth unchanged; no real credentials or live database.
8. **Web tests:** read-model snapshots, route/method safety, content-security
   headers, keyboard/focus/accessibility, stale/unavailable evidence, and no
   client-side business-rule derivation.
9. **Execution safety tests:** pre-submit rejection, remote unknown,
   remote-confirmed/local-failed, auto halt reconciliation, exact approval
   invalidation, minimum size, stale price, geography, balance, allowance, daily
   caps, and idempotency.
10. **Agent evals:** for any prompt/agent change, run targeted unit tests and
    `python scripts/run_agent_evals.py trace --cases evals/datasets/smoke.json --traces evals/fixtures/smoke_traces.json`.
    Fixture smoke proves harness wiring only; production trajectory evidence is
    collected separately and never blocks the T-2 critical path.
11. **Canary/observation:** shadow reads first, then one flow at a time; compare
    candidate state, next action, artifacts, delivery, scheduling, and execution
    gates before increasing scope.

All tests use `tmp_path` or `AUTO_POLYMARKET_DB_PATH`. Subprocesses inherit the
override. Tests fail immediately if the resolved path is the live DB, including
through canonical aliases or symlinks. Prefect tests use an independent ephemeral
store and fake workers/providers.

### 10.2 Historical incident acceptance matrix

| Incident family | Required regression proof |
|---|---|
| #142 | Sidecar/eval failure cannot suppress or delay the one authoritative daily report; delivery verification is deterministic. |
| #130/#132 | Candidate terminal no-trade is never reclaimed and stale workflow rows cannot reintroduce approval. |
| #131 | More eligible T-2 candidates than worker lanes are served fairly before cutoff or receive truthful capacity outcomes. |
| #120/#121 | Historical errors do not request current retry; sanctioned producers can recover old incomplete artifacts without relaxing validation. |
| #96/#99/#108/#112 | Delegation is deterministic, writes staging only, validates the complete schema, and proves effective provider/model/fallback. |
| #92/#94 | Paper orders never reconcile as live remote orders; deterministic rejection never opens the global halt. |
| #127 | Side-effect-aware execution outcomes, claim-token fencing, and account trust halt/unhalt remain exact. |
| #119 | No test or dev path can touch, relocate, or replace the live database. |
| #54/#55 | Bounded T-24 batches and fixed durable T-2 dispatch survive timeout/restart without dynamic one-shot jobs. |

### 10.3 Merge and rollout gates

Each implementation PR requires:

- targeted tests and full-suite result on the exact head;
- schema/contract diff reviewed explicitly;
- production-behavior comparison or a reason it is structurally impossible to
  affect production;
- migration backup/restore evidence when schema changes;
- compatibility snapshot results;
- failure-injection result appropriate to the changed boundary;
- rollback instructions and an owner;
- no unexplained P0/P1 diagnostics.

Runtime-changing PRs additionally require an observation plan with a fixed
duration/sample requirement. T-2 and execution changes require explicit operator
approval and fail closed when evidence is incomplete.

## 11. ADRs required before implementation

V3-0 should record the following decisions before their dependent PR begins:

1. Candidate identity and legacy lineage import.
2. Event log plus current projection versus current-row-only persistence.
   Recommended: immutable transition events plus transactional current projection,
   not full generic event sourcing.
3. DurableJob relationship to `automation_runs` and `network_retries`.
   Recommended: shadow/import first, then one-way compatibility projections.
4. Product Control API transport and versioning. Recommended: in-process typed
   facade first; HTTP only as a console adapter.
5. Northbound operator and southbound agent permission model.
6. Prefect deployment/storage topology and production isolation.
7. Read-model versioning and Web Console compatibility lifetime.
8. Command authentication/threat model before any console mutation.

## 12. Completion criteria

V3 is architecture-stable only when:

- candidate truth is candidate-scoped and no shared workflow field controls a
  sibling candidate;
- all scheduled work has typed job, attempt, lease, deadline, and error evidence;
- prompts contain cognition contracts rather than workflow programs;
- Prefect can be unavailable or replay a task without corrupting business truth;
- both OpenClaw console and Web Console use the same typed application service;
- OpenClawBackend can be replaced in shadow without changing orchestration;
- CLI/artifact/dashboard compatibility is either preserved or deliberately
  versioned and migrated;
- the historical incident matrix, chaos suite, full tests, evals, migration
  restore drill, and production canaries are green;
- live execution, approval, strategy, risk, and 90-minute market behavior are
  demonstrably unchanged;
- obsolete compatibility writers and prompt control flow are removed only after
  their consumers and rollback windows are exhausted.

Until all of these are true, `v3` is the V3 integration line, not a
replacement production line.
