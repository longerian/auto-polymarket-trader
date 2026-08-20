> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Lightweight Local Operations Layer Design

**Date:** 2026-07-16

## 1. Goal

Add a lightweight local operations layer around the existing Codex-driven
Polymarket football trader. The operator should use ordinary Codex conversation
instead of memorizing CLI commands. A repository skill translates conversational
intent into deterministic commands, a resumable SQLite workflow owns durable
state, a narrowly scoped scheduled task performs unattended read-only work, and
a professional local dashboard exposes current decisions, performance, and
diagnostics.

This design adds three connected capabilities:

1. a Codex daily-operations skill and resumable workflow entry point;
2. recovery diagnostics for partial fills, expired orders, unavailable remote
   order details, and process restarts;
3. a read-only local dashboard with a match-day command board, performance
   analysis, and recovery diagnostics.

The existing execution, strategy-versioning, dual-ledger, funder-validation,
geography, fee, minimum-order, and fixed-loss-cap gates remain authoritative.

## 2. Chosen architecture

The selected approach is a lightweight local operations layer:

```text
Codex conversation
        |
        v
Repository skill (.agents/skills/run-polymarket-daily)
        |
        v
Deterministic Python workflow + SQLite state machine
        |
        +--> public/authenticated read-only Polymarket access
        +--> existing explicit live execution path
        +--> read-only localhost dashboard

Codex scheduled task (every six hours)
        |
        +--> invokes the same skill in background-read-only mode
        +--> creates event-specific T-2 one-shot rechecks
```

The CLI remains a stable internal API and operator fallback, but it is not the
normal user interface. Codex runs commands, performs web research, writes the
strict research artifacts, resumes the workflow, and explains results in the
conversation.

This is intentionally not a FastAPI/Celery/Redis platform, a continuously
running trading daemon, or an MCP/plugin product. The project stays a small
Python application backed by SQLite and local artifacts.

## 3. Conversational operations skill

### 3.1 Location and scope

The project gains a repository-scoped skill:

```text
.agents/skills/run-polymarket-daily/
|-- SKILL.md
|-- agents/openai.yaml
`-- references/
    |-- workflow.md
    |-- research-schema.md
    `-- safety-rules.md
```

The skill is project-specific and checked into the repository. `SKILL.md`
stays concise and routes detailed schemas and safety rules to the reference
files. It is initialized and validated with the standard skill-creator tools.

### 3.2 Supported conversational intents

The skill must recognize at least these user intents:

- run today's football trading workflow;
- scan target leagues for the next 24 or 48 hours;
- research one selected 90-minute three-way match;
- continue or show the current workflow;
- compare conservative, balanced, and aggressive strategies;
- run read-only preflight;
- synchronize balance, positions, orders, fills, and settlements;
- diagnose or recover an interrupted workflow;
- open the local operations dashboard;
- perform research and reporting only, with trading disabled;
- approve the exact strategy currently awaiting approval.

Natural-language variants may match implicitly. Live-trade approval is the
exception: casual acknowledgements such as `continue`, `okay`, or `confirmed`
must never be interpreted as execution authorization. The skill accepts only
the explicit approval phrase `批准当前策略` (or the exact English phrase
`approve the current strategy`), presents the snapshot again, and invokes the
existing approved execution path only after all fresh gates pass. Approval is
bound to that one displayed snapshot and cannot authorize another strategy.

### 3.3 Skill safety contract

The skill never:

- bypasses the deterministic workflow or calls an exchange endpoint directly;
- treats research text as a trade instruction;
- modifies strategy, price, size, or covered outcomes after approval;
- submits, cancels, replaces, chases, or closes a real order in a scheduled run;
- logs or exposes private keys, API secrets, passphrases, or full authenticated
  payloads;
- bypasses geography restrictions or a failed account/funder validation.

Codex web research does not require a Tavily, Brave Search, or separate LLM API
credential. Python remains free of an embedded model/search dependency.

## 4. Resumable daily workflow

### 4.1 Durable run model

The daily entry point becomes a persisted state machine rather than a long
shell sequence. One workflow run owns a UTC run id, current stage, attempt
count, timestamps, candidate/run artifact paths, pending user action, last
error, and the immutable input fingerprint for every completed stage.

Conceptual stages are:

```text
created
  -> syncing
  -> health_checked
  -> scanned
  -> awaiting_t24_research
  -> t24_finalized
  -> awaiting_t2_window
  -> awaiting_t2_research
  -> t2_finalized
  -> preflight_ready
  -> awaiting_trade_approval
  -> executing
  -> monitoring
  -> reporting
  -> completed

Any stage may also become blocked or failed.
```

Each transition is atomic: write generated artifacts first, validate them, then
commit the SQLite transition. Re-running a completed stage with the same input
fingerprint is a no-op. Changed market/research/account inputs create a new
stage attempt and supersede the previous recommendation without deleting its
audit history.

### 4.2 Daily progression

The workflow proceeds in this order:

1. synchronize project-owned remote orders/fills, positions, balance, and due
   settlements;
2. run local database, configuration, authenticated-read, funder, geography,
   and public-market health checks;
3. scan configured competitions for verified 90-minute 1X2 markets;
4. prepare T-24 research artifacts;
5. let Codex research and write strict JSON assessments;
6. finalize T-24 research and compare all three strategy modes;
7. wait until the event-specific T-2 window;
8. refresh the market and prepare/finalize T-2 research;
9. run a fresh, strategy-aware, read-only preflight;
10. present the exact strategy snapshot and pause for explicit approval;
11. after approval, revalidate the snapshot fingerprint and invoke the guarded
    live execution path;
12. synchronize order/fill state and generate reports.

The preferred mode remains conservative. A failed conservative candidate never
falls back automatically to a riskier mode.

### 4.3 Approval fingerprint

The approval fingerprint covers at least:

- workflow run and strategy ids;
- strategy definition/version and risk mode;
- market/event/token ids and covered outcomes;
- target shares, limit price, maximum fee-inclusive cost, and maximum loss;
- latest T-2 research and market-snapshot ids;
- current balance/risk snapshot and preflight timestamp;
- funder address, signature type, and environment mode, without secrets.

Any material change invalidates approval. After conversational approval, the
executor refreshes the market and account once more. If the fingerprint or any
hard gate changes, it returns to `awaiting_trade_approval` with a new snapshot
instead of submitting.

## 5. Lightweight automation

### 5.1 Base schedule

The first version creates one Codex desktop scheduled task bound to the real
local project directory. It runs every six hours at approximately 00:00,
06:00, 12:00, and 18:00 Asia/Shanghai time.

Each scheduled run explicitly invokes the repository skill in background
read-only mode. It may:

- synchronize remote state through read-only endpoints;
- scan the next 48 hours;
- prepare and complete due research using Codex web access;
- compare strategies and run read-only preflight;
- update SQLite workflow state, local run artifacts, reports, and diagnostics;
- surface a concise finding in the Scheduled inbox.

It may not invoke an order submit, cancel, replace, or position-changing path.

### 5.2 Event-aware T-2 recheck

A six-hour base cadence can miss the T-2 window. When the T-24 stage accepts a
candidate, the workflow therefore creates an event-specific one-shot scheduled
task at kickoff minus two hours. The one-shot task uses the same skill and the
same read-only restrictions, runs the T-2 refresh/research/preflight, reports
its result, and then completes.

If the one-shot task cannot be created or does not complete successfully, the
strategy is marked `t2_recheck_missing`. Missing or stale T-2 verification is a
hard execution blocker; the operator may ask Codex to run it manually before
kickoff.

### 5.3 Runtime and notification behavior

- The computer must be powered on, the Codex desktop app must be running, and
  the selected local project must remain available.
- The scheduled task runs in the actual project directory, not an isolated Git
  worktree, because SQLite, local run state, and environment configuration must
  be shared with interactive runs.
- Development may test against the feature worktree, but the production task is
  bound to the primary checkout after integration.
- Unchanged healthy runs update heartbeat state without producing noisy alerts.
- A recommendation, approval request, missing T-2 check, blocked workflow, data
  mismatch, or repeated failure produces a Scheduled finding.
- A transient failure is retried on the next base run. Three consecutive
  failures for the same stage create a persistent diagnostic and stop automatic
  progression for that run.

## 6. Recovery and reconciliation

### 6.1 Order lifecycle

The local recovery model distinguishes:

```text
awaiting_approval
  -> preflighted
  -> submitting
  -> open
  -> partially_filled
  -> filled

open/partially_filled
  -> cancelled | expired | failed | unknown_remote
```

`submitting` is persisted before the network request with an idempotency key.
On restart, the system reconciles the key and remote evidence before it may
attempt another submission. Absence from the open-order list is never proof of
fill or cancellation.

### 6.2 Automatic local-only repairs

The recovery engine may automatically:

- upsert project-owned remote fills missing locally;
- recompute local order state, confirmed position cost, risk, and exact P&L
  from authoritative remote evidence;
- mark an unsubmitted local intent expired;
- resume an interrupted research, preflight, settlement, or report stage;
- deduplicate repeated synchronization events;
- repair derived local summaries and dashboard projections.

Every repair writes an audit event containing the rule, prior state, evidence,
new state, and timestamp. Raw historical evidence is never deleted.

### 6.3 Approval-required remote actions

The system may recommend but never automatically perform:

- cancellation of an open remote order;
- replacement or repricing after partial fill or expiry;
- resubmission when remote state was temporarily unavailable;
- topping up a partially filled strategy;
- closing or reducing a real position;
- submitting another strategy on the same match.

If remote ownership or state cannot be established, the order becomes
`unknown_remote`. New execution on the same match is frozen until a later sync
proves a safe terminal state or the operator approves a diagnosed recovery
action.

### 6.4 Diagnostics model

Diagnostics have a stable severity (`info`, `warning`, `blocker`, `critical`),
code, workflow/order/market scope, evidence payload, recommended action,
approval requirement, first/last occurrence, occurrence count, and resolution
record. Expected codes include partial fill, stale open order, remote detail
unavailable, local/remote status mismatch, unattributed fill, missing T-2
recheck, stale price, insufficient balance/allowance, geoblock, and scheduled
run failure.

## 7. Read-only local dashboard

### 7.1 Security and process boundary

The dashboard is a separate read-only local process:

- bind only to `127.0.0.1`;
- open SQLite with read-only URI mode;
- do not load the private key, CLOB credentials, or an authenticated trade
  gateway;
- expose GET endpoints only;
- serve no order, cancel, repair, approval, or configuration mutation control;
- show data timestamps and stale-data badges on all market/account sections;
- refresh the visible page every 30 seconds and support manual refresh.

The skill starts the process and opens the page when the user asks Codex to
open the operations dashboard. The internal dashboard command remains available
as a fallback but need not be memorized.

### 7.2 Page A: Match-day command board

The professional home page is decision-first rather than chart-first. It shows:

- account balance, available capital, total exposure, realized P&L, and
  unrealized P&L;
- upcoming eligible matches with Beijing kickoff time and T-24/T-2 timeline;
- each workflow's current stage, last update, and next required action;
- conservative, balanced, and aggressive comparison for selected matches;
- approval requests, stale data, risk blockers, and critical diagnostics;
- recent synchronization and next automation time.

The visual hierarchy uses a restrained dark operations-console aesthetic,
compact typography, clear risk colors, consistent spacing, and progressive
disclosure. It avoids generic card grids, decorative gradients, excessive
charts, and crowded controls.

### 7.3 Page B: Assets and performance

The performance page keeps actual cash results separate from non-cash decision
evaluation. It shows:

- account-equity and cumulative realized-P&L series;
- realized versus unrealized result and maximum drawdown;
- transaction-level return distribution;
- actual count, win rate, average win/loss, and fee completeness;
- breakdown by league, strategy definition/version, risk mode, research phase,
  and single- versus dual-result coverage;
- separate decision-evaluation hit rate and one-share theoretical return with
  an explicit `not cash P&L` label.

Small samples are labeled using the existing thresholds. Empty or insufficient
data renders a truthful empty state rather than a fabricated trend.

### 7.4 Page C: Diagnostics and recovery

The diagnostics page shows:

- public and authenticated API health, balance/position sync, database health,
  funder/signature validation, and geography status;
- recent and next base automation runs plus per-match T-2 one-shot status;
- local versus remote order/fill reconciliation;
- partial fills, expiries, unknown remote state, attribution failures, and
  unresolved settlements;
- diagnostic evidence, impact, recommended action, approval requirement, and
  audit history.

The page contains no action buttons. The operator returns to Codex conversation
and refers to the diagnostic; Codex refreshes evidence and follows the normal
approval boundary.

### 7.5 Read model

The dashboard API builds immutable view models from SQLite, with conceptual
read routes:

- `/api/overview`;
- `/api/workflows` and `/api/workflows/{id}`;
- `/api/performance`;
- `/api/diagnostics`;
- `/api/orders/{id}/timeline`;
- `/api/meta` for schema version and freshness.

Decimal amounts remain strings at the boundary. UTC timestamps are canonical;
the UI renders Asia/Shanghai time. The server returns explicit `fresh`,
`stale`, `unknown`, or `unavailable` status rather than silently substituting
zeros.

## 8. Persistence additions

Additive migrations introduce:

- `workflow_runs`: run identity, stage, status, source, candidate/run paths,
  pending action, attempts, timestamps, and last error;
- `workflow_stage_attempts`: immutable stage input/output fingerprints,
  artifact references, result, and timing;
- `automation_runs`: base or T-2 task identity, scheduled/actual time, result,
  heartbeat/finding, and workflow reference;
- `diagnostics`: scoped current diagnostic state and resolution metadata;
- `diagnostic_events`: immutable occurrence, evidence, repair, and audit history;
- approval snapshot fields or a dedicated `execution_approvals` table containing
  the non-secret fingerprint, approval time, expiry/invalidation, and execution
  link.

Existing market, strategy, order, fill, position, settlement, account snapshot,
and result tables remain the authoritative domain ledgers. New workflow and
dashboard tables coordinate operations; they do not duplicate cash accounting.

## 9. Error handling and fail-closed rules

- A corrupt or newer unsupported database schema blocks workflow mutation and
  leaves the dashboard in diagnostic-only mode.
- A failed or invalid research artifact blocks only its candidate and records a
  diagnostic.
- Missing credentials permit public scanning/research but block account
  preflight and execution.
- Unavailable remote order detail never becomes a guessed terminal status.
- A stale or failed T-2 stage blocks execution.
- A changed strategy approval fingerprint blocks execution.
- Dashboard failure does not stop the deterministic workflow; workflow failure
  remains visible after the dashboard restarts.
- Automation never broadens filesystem/network permissions or invokes a remote
  write path.
- No recovery path bypasses minimum order, fee-inclusive cost, funder,
  signature, allowance, balance, geography, liquidity, risk, or live-mode gates.

## 10. Verification strategy

Implementation follows test-driven development. Tests must prove:

- conversational intents map to safe workflow operations and ambiguous approval
  language cannot execute;
- stage transitions and retries are atomic, idempotent, and resumable after
  process failure;
- changed input fingerprints invalidate prior stages and approvals;
- six-hour background mode can perform only permitted read/local-write actions;
- T-24 acceptance creates a correct T-2 one-shot request and missing T-2 blocks
  execution;
- remote-state recovery handles open, partial, filled, expired, cancelled,
  failed, and unavailable-detail cases without duplicate orders or fills;
- local automatic repairs are audited and remote mutations require approval;
- dashboard SQLite connections are read-only and the server has no mutation
  routes or credential dependency;
- overview, performance, and diagnostics view models preserve Decimal strings,
  UTC timestamps, freshness, and actual-versus-decision ledger separation;
- empty, stale, unavailable, and corrupt-data UI states render correctly;
- the full existing test suite remains green.

Final verification includes a public live scan, credentialed read-only sync and
preflight, a simulated partial-fill/restart recovery, dashboard visual review at
desktop and narrow widths, and a scheduled-task dry run. It must not submit,
cancel, replace, or close a real order.

## 11. Delivery sequence

1. Add workflow/diagnostic/approval persistence and resumable state-machine
   primitives.
2. Add the internal daily-run/status/resume entry points and approval
   fingerprint validation.
3. Add reconciliation diagnostics and audited local-only recovery.
4. Create and validate the repository `run-polymarket-daily` skill.
5. Implement and dry-run the six-hour base schedule plus event-specific T-2
   one-shot scheduling.
6. Implement the read-only dashboard server and three-page professional UI.
7. Integrate conversational dashboard/diagnostic operations through the skill.
8. Run the full local/read-only verification suite and update operator docs.

## 12. Explicitly deferred work

- fully unattended real trading;
- automatic remote cancel, replace, repricing, position close, or recovery;
- a public/LAN-hosted dashboard or remote authentication system;
- dashboard mutation controls or browser-based trade approval;
- an external LLM/search API client embedded in Python;
- Redis, Celery, FastAPI service orchestration, or a permanent daemon;
- non-football markets, non-90-minute settlement, totals, scorers, and props;
- automatic strategy-version promotion based on short-run performance.
