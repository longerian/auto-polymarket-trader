# ADR 0001: V3 authority and safety boundaries

Status: accepted by V3-00; amended by the two-gate development policy

Date: 2026-09-02

## Context

Production incidents collected by #143 show that deterministic orchestration
split across workflow-level state, candidate evidence, prompts, filesystem
conventions, scheduler rows, and backend sessions is difficult to reason about.
At the same time, the current execution, approval, strategy-versioning, and
fail-closed protections are valuable production behavior that V3 must preserve.

The product also has two required northbound interfaces: an OpenClaw
conversational console and the existing Web Console. They must explain and
control the same system without duplicating business rules.

## Decision

1. Python owns deterministic control flow and domain authority.
2. SQLite `trader.db` owns business/domain truth.
3. Candidate is the aggregate root; workflow/batch is an occurrence and audit
   projection.
4. Durable domain jobs own deadlines, leases, attempts, idempotency, and typed
   failure semantics. Order submission and remote ambiguity retain their
   specialized execution state machine.
5. Prefect may own operational scheduling, invocation, timeouts, runtime retry,
   and logs only after an isolated sidecar POC. Prefect state is never candidate
   or job business truth.
6. `AgentGateway` is the sole southbound cognitive boundary. OpenClaw is the
   first production-compatible backend; PydanticAI is later shadow-only until a
   separate evidence gate.
7. OpenClaw Console and Web Console are peer transports over one typed Product
   Control API with `READ_ONLY`, `OPERATIONAL`, `TRADING_POLICY`, and
   `LIVE_CAPITAL` risk classes.
8. Migration is additive, observable, candidate-scoped, and rollbackable at the
   routing boundary. It does not use a big-bang rewrite or long-lived dual truth.
9. Development, tests, runtime metadata, and production data are physically
   isolated. Prompt instructions are not treated as a security boundary.
10. Each #143 phase is implemented and reviewed as a separate PR targeting
    `v3`; an implementation task may not silently absorb a later phase.
11. V3 development does not wait for V2 to become indefinitely stable. V3-00
    satisfies the Development Gate; an independent Production Cutover Gate owns
    migration, observation, backup, reconciliation, and rollback readiness.
12. Before V3-10, migration and authority-switch machinery runs only in isolated
    V3 stores/runtimes. Observation may consume immutable read-only V2
    exports/snapshots, but cannot write the live V2 database or modify production
    cron. V3-10 performs the only production authority switch.

## Non-negotiable behavior freeze

Architecture work must not change strategy behavior, strategy versions, risk
parameters, research regime/output policy, calibration, lambda, sizing,
supported markets, approval semantics, or live execution semantics. “Cleanup,”
“refactoring,” “framework defaults,” and “simplification” are not exceptions.

## Consequences

- Some compatibility adapters and projections temporarily duplicate shapes.
  This is accepted when it makes authority, review, and rollback explicit.
- Prefect and agent frameworks are replaceable adapters rather than mandatory
  domain dependencies.
- The CLI and current dashboard remain supported while consumers move to the
  shared application contracts.
- Candidate and job migrations require shadow comparison and incident-derived
  regression evidence before their authority switches.
- V3 implementation is slower per phase but reviewable, reversible, and less
  likely to alter capital behavior accidentally.

## Rejected alternatives

- **One large #143 refactor:** rejected because it crosses database, scheduler,
  agent, product, and execution authority boundaries in one rollback unit.
- **Prompt-only hardening:** rejected because prompts are sampled behavior and
  do not provide a physical security or transactional boundary.
- **Prefect as business SSOT:** rejected because runtime state cannot determine
  candidate terminality, approval, risk, or remote order truth.
- **Immediate OpenClaw replacement:** rejected because the first goal is a
  stable backend boundary, not a runtime migration.
- **Generic job abstraction for execution:** rejected because remote order side
  effects and ambiguity require stricter specialized semantics.
