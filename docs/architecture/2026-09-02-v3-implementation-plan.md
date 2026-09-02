# V3 architecture implementation plan

Status: proposed implementation baseline

Date: 2026-09-02

Integration branch: `codex/v3-stable`

Baseline commit: `cc5a5cd3a5198a9529f86d7e89cdbc4d22dc01cc`

Primary RFC: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

## 1. Decision and start gate

`master` remains the stable V2 architecture line. V3 work branches from and merges
back into `codex/v3-stable`; a V3 feature PR must not target `master`. Production
hotfixes made on `master` must be deliberately backported to `codex/v3-stable`
with their original tests and operational evidence. V3 changes do not flow back
to `master` merely because they have merged into the V3 integration branch.

This document is V3-0: an implementation plan only. It changes no production
behavior, database schema, cron job, prompt, trading rule, strategy definition,
risk limit, or approval path.

Implementation beyond contracts and documentation is blocked until every start
condition from #143 is recorded as satisfied:

1. #142 has separated the authoritative daily review/delivery core from the eval
   and evolution sidecar, and the split has passed a natural production run.
2. #131's deterministic capacity fix is merged and a natural dense T-2 cohort
   has shown that eligible candidates do not starve.
3. There are no unexplained P0/P1 incidents in the observation window.
4. The #90 K3 rollout and #110 V2 comparison evidence are frozen as reproducible
   baselines instead of being changed during the V3 migration.
5. The exact V3 starting head passes the full test suite and required agent evals.
6. The production database, memory, deployed cron configuration, and prompt
   configuration have current, restorable backups.

Until that gate is green, allowed V3 work is limited to contracts, ADRs, fixtures,
read-only projections, and hermetic tests. “No production behavior change” is an
acceptance criterion, not a best-effort intention.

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
| `trader/storage.py`, `trader/schema.sql`, `trader/migrations.py` | SQLite domain store; current schema version 5; additive migrations and live DB guard | Add repositories/tables through numbered migrations; retain immutable strategy and execution tables. |
| `trader/cli.py` | Composition root plus very large command/application facade | Shrink to transport/composition adapter. Preserve command names, JSON envelopes, and exit behavior during compatibility window. |
| `trader/dashboard_read.py`, `dashboard_models.py` | Hand-written read projections over current tables | Move behind Product Control API query handlers/read models; retain existing response shapes until versioned replacement exists. |
| `trader/dashboard_server.py` | Loopback-only GET server; non-GET returns 405 | Retain unchanged through read-only V3 console phases. Add commands only in a separately secured transport PR. |
| `trader/dashboard_static/*` | Three read-only views: match day, assets/performance, diagnostics/recovery | Evolve to #143's seven product views using shared API DTOs and `DESIGN.md`; no duplicated state logic in JavaScript. |
| `openclaw/prompts/scan-12h.md` | Prompt currently branches and loops over deterministic work | Reduce to typed console invocation once Python flow owns branching/checkpointing. |
| `openclaw/prompts/t2-dispatch.md` | Prompt interprets required actions and continues a session loop | Replace with thin worker trigger only after durable job migration; T-2 is last. |
| `openclaw/prompts/recovery-dispatch.md` | Thin but still interprets dispatcher output | Replace after recovery job adapter is proven. |
| `openclaw/prompts/daily-review.md` | Cognition, mechanics, delivery, eval, judging, evolution, SQL and backup coupled in one sampled program | #142 split is prerequisite; deterministic mechanics move to Python, cognitive steps become AgentTasks. |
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

### 6.2 Expand, backfill, compare, switch, contract

1. **Expand:** add tables/indexes with `CREATE ... IF NOT EXISTS`; increment
   `CURRENT_SCHEMA_VERSION`; reject binaries older than the database as today.
2. **Backfill:** deterministically project legacy candidates from manifests,
   `workflow_stage_attempts.candidate_key`, strategies, approvals, orders,
   settlements, and terminal evidence. Never infer a favorable state from a
   shared workflow stage alone.
3. **Quarantine ambiguity:** rows with conflicting/missing lineage become
   `legacy_unresolved` import records and fail closed. They are not silently
   promoted to `TRADE_ELIGIBLE`.
4. **Shadow compare:** current operations remain the only writer while the V3
   projector independently computes state/next action. Store comparison results
   and require zero unexplained mismatches over fixtures and the observation
   window.
5. **Switch authority:** one reviewed routing flag changes candidate commands to
   the V3 repository. In the same PR, legacy workflow fields become compatibility
   projections written from committed candidate events, not a second decision
   engine.
6. **Contract later:** remove obsolete workflow decision branches only after all
   CLI, cron, console, recovery, and reporting consumers use the new service and
   rollback evidence has expired. Historical tables and events are retained.

There is no open-ended semantic dual write. Before the switch, legacy is truth
and V3 is a read-only shadow. After the switch, V3 is truth and legacy fields are
one-way compatibility projections.

### 6.3 Backup and rollback

- Run a WAL-consistent backup and restore drill before every production schema
  expansion or authority switch.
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

Every PR below is based on and targets `codex/v3-stable`. A PR is small enough to
revert independently and includes its own migration/compatibility evidence.

| PR | Scope | Dependency and exit gate |
|---|---|---|
| V3-0 | This plan plus ADR templates and frozen baseline manifest | Docs only; no production diff. #142/#131 may still be open. |
| V3-0A | Physical production/test/runtime isolation hardening | Hermetic tests prove canonical, symlink, subprocess, backup, and Prefect-store separation. No path change for production. |
| V3-1A | Candidate contracts, transition table, error enums, fixtures | Pure domain tests; no writer or schema change. Resolve candidate identity/event-version ADR. |
| V3-1B | Additive candidate/event schema and deterministic legacy backfill | Golden-copy migration and rollback tests; ambiguous legacy rows fail closed. Production remains legacy authority. |
| V3-1C | Shadow projector and mismatch report | Zero unexplained mismatches across issue fixtures and observation window. Read-only in production. |
| V3-1D | Candidate authority switch plus legacy projection adapter | #143 start gate green; transactional/idempotency/rollback proof; no CLI or behavior drift. |
| V3-2A | DurableJob/job-attempt schema, repository, error classification | Lease, fencing, deadline, duplicate, restart, and scope tests. No T-2 migration. |
| V3-2B | Recovery then base-scan adapter | #120/#121 fixtures and network backoff tests; existing cron/CLI contract preserved. |
| V3-3A | Product Control API read queries and shared read models | Contract snapshots match current dashboard/CLI; remains read-only. |
| V3-3B | Web Console candidate/jobs/agent read views | `DESIGN.md`, accessibility, API, and browser tests green; no mutations. |
| V3-4A | AgentTask/Result and AgentGateway contracts | Schema/hash/provenance/invalid-output/fallback tests. |
| V3-4B | OpenClawBackend extraction from K3 path | #96/#99/#108/#112 fixtures green; effective model and staging validation unchanged. |
| V3-4C | Move scan/research prompt control flow into Python | Deterministic replay proves equivalent outputs; prompts become thin cognitive contracts. |
| V3-5 | Prefect daily-review-sidecar POC | #142 core already proven; sidecar failure cannot delay or alter authoritative delivery; separate runtime DB. |
| V3-6A | Prefect core daily-review and recovery/base flows | Restart/duplicate/timeout comparison green; SQLite remains business truth. |
| V3-6B | T-2 job/runtime migration | Last migration; dense cohort, cutoff, claim fencing, duplicate worker, crash, and auto-tail tests plus canary green. |
| V3-7 | PydanticAI backend shadow POC | Non-critical task only; no production dependency or authority. Compare quality, provenance, cost, and latency. |
| V3-8A | Authenticated operational Product Control commands | No live-capital command; command audit/idempotency/permissions complete. |
| V3-8B | Exact live-approval transport, if still desired | Separate threat model and operator sign-off; delegates unchanged approval service. |
| V3-9 | Remove expired compatibility code and reduce prompts/cron mirror | Consumer inventory empty, rollback window complete, full evidence archived. |

PR numbers are work packages, not permission to merge concurrently. In
particular, V3-1D and all runtime migrations wait for the start gate; V3-6B waits
for every earlier runtime adapter to be proven.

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

Until all of these are true, `codex/v3-stable` is the V3 integration line, not a
replacement production line.
