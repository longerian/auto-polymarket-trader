# V3-04V3d4c5d0 agent dispatch authority characterization

- Status: **FROZEN CODEX ADR — implementation authorized within this boundary**
- Date: 2026-10-22
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `3955d3a369181b582a68d515b43076d6c33d007b` (PR #451); one independent PR, no master/V2 merge
- Prerequisite: [c5c read-only STARTED-child RoutedAgentTask projection](2026-10-22-v3-04v3d4c5c-started-child-routed-agent-task-projection-adr.md)
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete file/code implementation and revisions: operator-configured local Claude Code CLI

## Decision

This slice changes no production surface, schema, prompt, cron, data, or
runtime. It adds exactly one deterministic characterization suite plus this
ADR. Together they pin, as tested fact, the current dispatch-authority
boundary: **no existing V3 surface provides a durable, child-bound,
lease-fenced, restart-safe first-dispatch authorization**. V2b alone can
trigger a transport call from a genuine routed task — its `run` performs
the synchronous transport invocation — but it requires and consumes no
durable child intent, binds no child lease/fence, and has no durable
exactly-once or unknown-outcome handling; nothing here implies V2b
enforces any absence-of-intent precondition, because it does not. The
exact bindings a future durable-intent slice must prove are recorded here
as review input only — their implementation is a separately reviewed
future slice, not this PR.

## Characterized contract

1. **c5c projection** (`trader.application.sidecar_child_routed_task_projection`)
   is a read-only, source-bound projection of one STARTED registered child
   into one inert V2a `RoutedAgentTask` plus a fixed redacted proof summary.
   Its entry takes only proof inputs and handles; its result carries exactly
   `routed_task`, `child_job_id`, `occurrence_id`, `unit_ordinal`,
   `batch_unit_count`, `transition_event_count`, `task_spec_sha256` — no
   durable intent, attempt, `AgentResult`, output, receipt, publication, or
   transport field. A stale START receipt or status field alone never
   projects; the anchored `SCHEDULED → CLAIMED → STARTED` chain and current
   `RUNNING` head are required (pinned by the existing c5c stale-start
   tests, referenced below).
2. **V2a routing** (`trader.agents.routing`) proves the current policy route
   and mints the task only: `route_agent_task` is the sole factory, a
   `RoutedAgentTask`/`AgentRouteSnapshot` is inert data with no callable
   dispatch surface, and a route snapshot carries no child, lease, claim,
   attempt, or token field — it cannot substitute for the child/lease fence.
3. **V2b facade** (`trader.agents.backends.openclaw_route.RouteAwareOpenClawFacade`)
   revalidates the genuine current routed task, binds current injected
   runtime-profile evidence, synchronously invokes the injected transport
   once per facade invocation, and delegates acceptance to `AgentGateway`.
   Its stateless API is exactly `run(routed: RoutedAgentTask) ->
   GatewayOutcome` over eight injected ports; it holds no durable one-shot
   intent, restart reconciliation, provider idempotency, or durable
   unknown-outcome handling, and its import graph contains no persistence,
   jobs, or application seam. Restart therefore cannot infer whether the
   transport was called — not even from a route snapshot. V2b alone can
   therefore trigger a transport call once a caller holds a genuine
   current routed task: it requires and consumes no durable child
   intent, binds no child lease/fence, and its `run` signature carries
   no intent, receipt, or store parameter at all — absence of the
   parameter is a characterized gap, not a protection. Acceptance is
   delegated to the equally stateless V3-03B kernel
   (`trader.agents.gateway.AgentGateway`): six injected in-memory ports,
   one `run(task: AgentTask) -> GatewayOutcome`, no persistence, jobs,
   or application import, no internal retry or dedup store, and no
   durable intent, idempotency, or unknown-outcome state. The facade +
   gateway composition is therefore fully in-memory: it has no durable
   exactly-once and no durable unknown-outcome semantics, and an
   accepted bundle is evidence at a point in time only.
4. **C2a** (`trader.persistence.agent_receipt.AgentAcceptanceReceipt`)
   persists one Gateway-accepted result receipt: its fields are the accepted
   task/result snapshots and acceptance times of an already accepted
   invocation. **C2b**
   (`trader.persistence.agent_publication.AgentPublicationRequestV1`)
   immutably publishes one committed receipt's output; its request carries
   only a committed receipt id, output binding, and paths, and the module
   imports no `trader.agents` module at all. Both are strictly downstream
   of invocation: neither can authorize a first dispatch nor resolve an
   ambiguous transport outcome.
5. **V3-02** (`trader.jobs.job.DomainJob`) holds the child identity,
   status, attempt count, lease owner, claim token, and lease expiry;
   START is `CLAIMED → RUNNING`. The anchored transition events and
   their head live in the separately persisted job-transition event
   ledger, not on the job snapshot: the c5c chain proof validates that
   ledger — anchored at the immutable registered snapshot, gapless,
   its head equal to the current projection — against the current
   `DomainJob` projection. That lease-fenced current job state plus
   the proven ledger is a **necessary fence** a future intent must
   revalidate — it is not, by itself, authority for external dispatch,
   and no existing surface converts it into a durable, child-bound,
   lease-fenced, restart-safe dispatch authorization. Only a separately
   committed durable intent transaction that revalidates that state
   transactionally against isolated V3 state can become the future
   dispatch authority. The c5c projection is read-only and is no such
   transaction, so a stale START or result receipt grants no current
   dispatch authority.

## Evidence gates

`tests/test_v3_agent_dispatch_authority_characterization.py` (pytest marker
`v3_characterization`, CI group `v3-characterization`) proves, fully
deterministically and store-free:

- (a) the c5c entry signature and the closed result field set, the
  `RoutedAgentTask`-typed handoff, the fixed redacted `repr`, and the
  absence of intent/attempt/result/output/receipt/publication fields and of
  any `AgentResult`/gateway/transport name in the module;
- (b) projection-only activity makes zero transport calls: the central
  factory mint, the c5c projection value, and constructing a facade over
  a counting fake transport leave the counter at exactly zero. The suite
  deliberately never invokes `run` and builds no gateway; this is **not**
  evidence that a direct V2b invocation without intent is blocked —
  nothing blocks it, which is exactly the gap recorded below;
- (c) the V2b `run` signature and facade field set (ports only), the one
  public method, the absence of any durable-intent parameter on `run`
  (nothing is required, consumed, or even accepted at the API boundary),
  and — statically via the module's AST import set and public names —
  the absence of any durable intent/reconciliation store; the same
  static characterization covers the stateless `AgentGateway` itself
  (exact six-field injected in-memory shape, the one
  `run(task) -> GatewayOutcome` API, no persistence/jobs/application
  import, and no durable intent/reconciliation/idempotency/unknown-
  outcome name), proving the V2b facade + stateless gateway composition
  has no durable exactly-once and no durable unknown-outcome semantics;
- (d) C2a/C2b field sets, type hints, and import sets showing they are
  downstream receipt/publication values, never dispatch inputs — no
  operation, repository, or codec call is made;
- (e) stale START and route-snapshot insufficiency: the existing c5c
  stale-start guards (`test_absent_child_id_rejects`,
  `test_unstarted_child_rejects`, `test_claimed_not_started_child_rejects`,
  `test_status_only_running_without_chain_rejects`) are referenced by name
  in their suite, the pure frozen judge-route table rejects stale/unknown/
  cross-role fingerprints, and neither the route snapshot nor the
  projection result carries any field of the V3-02 lease fence.

The suite imports only the characterized pure modules, touches no DB,
filesystem publication, live data, network, provider, OpenClaw transport
surface, or runtime dependency, and runs on every platform including
Windows (the POSIX-only c5c store scenes are referenced, not executed).

## Future trusted dispatch-intent bindings (review input, not implemented)

The exact bindings a future slice must revalidate transactionally against
isolated V3 state before issuing any first-dispatch intent:

- the unique child id;
- the immutable original task-spec digest and all original business values;
- role, route id, route fingerprint, and the full current route snapshot;
- profile id plus the authenticated runtime-profile evidence fingerprint
  and its validity;
- the current lease owner, attempt/fence and claim-token binding —
  persisting a safe digest/private fence only, never logging the token —
  plus the lease expiry and the current anchored event-head
  id/sequence/fingerprint, taken from the separately persisted, proven
  job-transition event ledger together with the current job projection
  and transactionally re-read at intent issuance.

A route/profile snapshot can never substitute for the child/lease fence,
and the fence itself is necessary but never sufficient: the revalidated
job/lease state authorizes nothing on its own — authority arises only
from the committed durable intent transaction that revalidates it.

## Future intent semantics (hard requirements recorded now)

- one deterministic unique identity/idempotency key per exact child
  attempt/fence;
- the durable intent is committed before the external call;
- one durable call-start marker committed immediately before the transport
  call: a restart observing it must treat the outcome as
  `MAY_HAVE_BEEN_SENT`/`UNKNOWN` unless authoritative provider
  reconciliation resolves that exact request — never a blind resend;
- the exact request binding and the typed external outcome are persisted
  separately;
- the provider adapter needs a contractual stable idempotency key plus
  lookup/reconciliation for that same request/outcome before any safe
  repeat or recovery; without provider support, `UNKNOWN` is a hard stop
  for diagnosis/operator resolution;
- time elapsed, a missing receipt, a route snapshot, a START event, a
  local exception, or inferred absence never permits a resend.

## Stop line

Characterization only. No production module, schema, store, call site,
prompt, cron, runtime, or data change; no task, strategy, research, risk,
lifecycle, or trading authority change; issue #229 fairness untouched. The
tests never call any real or fake Agent, Gateway invocation, backend,
provider, OpenClaw transport, network, or execution surface — the counting
fake transport is wired and then provably never invoked. This slice does
not gate, wrap, or restrict `RouteAwareOpenClawFacade.run` in any way:
V2b remains directly callable from a genuine routed task with no durable
child intent consumed. The required dispatcher/integration — consuming a
fresh c5c projection plus a committed durable intent before any V2b run —
and the next actual durable-intent implementation are separately reviewed
future slices; this PR grants no authority toward them.

## Tests and review

One new test file under `tests/`, this ADR, and nothing else. Exact PR-head
Linux `v3-characterization`, `focused-tests`, and `full-suite` must be
green; Codex performs the adversarial exact-head review and explicitly
records PASS; the implementer does not self-approve. Merge only to `v3`.

## Known characterization gaps

1. The c5c stale-start and anchored-chain scenes are POSIX-only store
   scenes; this slice references them (suite file and test names) and
   re-characterizes the pure fail-closed route-table path instead of
   re-executing them. Behavioral coverage remains in the c5c suite.
2. V2b's "no durable intent/reconciliation" — and, identically, the
   stateless `AgentGateway`'s lack of durable intent/idempotency/
   unknown-outcome state and the facade + gateway composition's lack of
   durable exactly-once/unknown-outcome semantics — is proven
   statically: exact facade/gateway field sets, `run` signatures, AST
   import fences, and public-name scans, never behaviorally;
   reflection-level tampering stays out of scope per those modules' own
   contracts.
3. No assertion here can bind a future implementation: the intent-binding
   and resend-prohibition requirements above become enforceable only when
   the separately reviewed durable-intent slice lands.
4. **Direct V2b invocation without any durable intent is not blocked and
   is not tested to be blocked.** `RouteAwareOpenClawFacade.run(routed)`
   synchronously calls the injected transport for a valid genuine routed
   task; any caller holding one may call it directly. The zero-call test
   covers projection and facade-construction activity only — it is not a
   transport guard. A separately reviewed future slice must add the
   dispatcher/integration that consumes a fresh c5c projection plus a
   committed durable intent — child-bound, lease-fenced, restart-safe —
   before any V2b `run`.

## Non-goals

No V3-10 cutover movement, no master/V2 merge, no new production surface of
any kind, and no weakening of any predecessor proof, fence, or guard.
