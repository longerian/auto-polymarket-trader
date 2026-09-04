# V3 architecture foundation

Status: V3-00 architecture contract

Umbrella: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

Implementation plan: [2026-09-02-v3-implementation-plan.md](2026-09-02-v3-implementation-plan.md)

## Safety contract

> **It is forbidden to change strategy behavior, risk parameters, the research
> regime, or live execution semantics on the grounds of “refactoring.”**

V3 changes control boundaries, not trading policy. Predictor changes,
calibration, lambda, sizing, supported markets, research policy, approval
semantics, and live execution behavior are outside #143. They require separate
post-V3 issues and evidence.

V3-00 contains architecture records and characterization tests only. It does not
change production Python modules, the database schema, cron payloads, OpenClaw
prompts, runtime configuration, or any remote behavior.

## Sources of truth

| Concern | Authority | Non-authoritative evidence/projection |
|---|---|---|
| Candidate lifecycle and next action | Python domain rules persisted in `trader.db` | Workflow rows, UI state, prompt/session state |
| Domain job state, deadline, lease and retry classification | Python job rules persisted in `trader.db` | Prefect task/flow state, OpenClaw cron state |
| Strategy, risk, approval and execution | Existing deterministic Python services and immutable SQLite evidence | UI or conversational interpretation |
| Operational invocation, timeout and logs | Prefect after its separately gated POC | Domain candidate/job outcome |
| Cognitive work | `AgentGateway` typed task/result contracts | Backend-specific prompt/session details |
| Operator product control | Shared typed Product Control API | OpenClaw Console and Web Console transports |

Prefect operational state and `trader.db` business state are deliberately
different. Neither OpenClaw nor Prefect may become a second business source of
truth.

## Product and runtime shape

```text
Operator
  ├── OpenClaw Conversational Console
  └── Web Console
             |
      Product Control API
             |
  Python deterministic kernel
  ├── Candidate aggregate
  ├── Domain jobs
  ├── strategy/risk/approval/execution
  └── SQLite business SSOT
             |
      AgentGateway ── OpenClawBackend
                   └─ PydanticAIBackend (later shadow only)

Prefect invokes application services and records operational runs. It does not
decide domain transitions.
```

Northbound OpenClaw is an operator console. Southbound `OpenClawBackend` is a
bounded cognitive worker. Even if one runtime initially hosts both, their typed
interfaces, tools, and permissions are separate.

## Target dependency rules

1. Transports (`trader.py`, Web, OpenClaw Console) depend on application
   contracts, never storage internals.
2. Application services depend on domain contracts and repository protocols.
3. Domain contracts do not import CLI, HTTP, Prefect, OpenClaw, or backend SDKs.
4. SQLite repositories implement domain persistence and idempotency.
5. Prefect flows invoke application services through adapters; application and
   domain packages never depend on Prefect.
6. Agent backends implement `AgentBackend`; the kernel never branches on a
   backend's prompt/session implementation.
7. Product clients render returned decisions. They do not reconstruct
   `required_action`, approval eligibility, retry safety, or execution policy.

The proposed packages and their mapping from current modules are documented in
[v2-module-map.md](v2-module-map.md). Draft typed contracts are in
[v3-contracts.md](v3-contracts.md).

## Migration discipline

Migration follows expand → deterministic backfill → shadow comparison → explicit
authority switch → compatibility retirement. Before the switch, V2 is the only
writer and V3 is a read-only shadow. After the switch, V3 is the only decision
authority and legacy workflow fields are one-way compatibility projections.
There is no indefinite dual business truth and no destructive down migration.

Each phase is a separate PR based on and targeting `v3`. #143 is never the scope
of a single implementation PR. The mandatory order is V3-00 architecture,
V3-01 candidate truth, V3-02 domain jobs, V3-03 Agent Gateway, V3-04 Product
Control API, V3-05 Prefect sidecar POC, V3-06 Web Console, V3-07 scheduler
migration, V3-08 PydanticAI shadow, V3-09 cutover hardening, and V3-10 explicit
Go/No-Go cutover.

## Review gates

Every V3 PR states `Behavior change: yes/no`, identifies its one authority
boundary, lists compatibility and migration impact, and provides exact-head test
evidence plus rollback instructions. V3-00 has passed the Development Gate, so
V3-01 may start without waiting for V2 reliability convergence. Production cron,
database, and live execution remain blocked until the independent V3-10
Production Cutover Gate passes. Before V3-10, observations may consume immutable
read-only V2 exports/snapshots, but V3 writes only to isolated V3/test storage and
cannot register, replace, disable, or retire V2 production cron.

The curated V2 behavioral baseline and how to run it are documented in
[v3-characterization-suite.md](v3-characterization-suite.md).
