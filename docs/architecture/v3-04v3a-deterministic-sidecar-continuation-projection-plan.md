# V3-04V3a deterministic daily-review sidecar continuation projection

Status: **Codex-owned implementation contract / ADR; approved for implementation**

Date: 2026-09-26

Baseline: `dca0908d45ef4ad0d21943ae4ebf14f05604776e` (PR #329 merged to
`v3`; all required self-hosted checks green)

Branch: `codex/v3-04v3a-sidecar-continuation`; one PR targeting **v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident fixtures: #142, #226, #255, and #322. Issue #260 remains a later
out-of-band completeness authority. Issue #229 remains later fairness/capacity
evidence only.

## 1. Decision and sole authority boundary

V3-04V3a owns exactly one new authority boundary:

> One pure, side-effect-free and deterministic continuation projector accepts
> one already strictly reconstructed `DailyReviewSidecarOccurrence` — the
> current parent `DomainJob` plus the complete durable checkpoint prefix — and
> projects the one next safe application action, its operational prerequisite,
> and the separate operational/checkpoint progress facts.

The projector interprets existing durable truth only. It does not execute a
phase, construct or append a `SidecarCheckpointCommand`, persist or read a row,
call an Agent, acquire or renew ownership, choose retry/fairness/capacity, run a
scheduler, complete a parent job, reconcile external side effects, authorize
delivery, or claim semantic success.

Behavior change: **yes (isolated V3 continuation projection capability only)**.
Production behavior change: **no**. V2 remains production authority until
V3-10.

## 2. Why this is a separate slice

V3-04V1 durably records the one parent job and the exact eight checkpoint
boundaries. V3-04V2a/V2b own route policy and route-aware invocation proof.
Neither boundary answers what a caller may safely attempt after reconstructing
an occurrence. Putting that interpretation in a coordinator, repository,
runtime adapter, prompt, or backend would duplicate or blur those authorities.

V3-04V3a therefore adds only the pure interpretation seam required before a
later coordinator can exist. Phase ports, actual execution, external-effect
reconciliation, and checkpoint append remain separate future slices.

## 3. Input authority and trust model

The sole public projection operation is conceptually:

```text
project_daily_review_sidecar_continuation(
    occurrence: DailyReviewSidecarOccurrence,
) -> DailyReviewSidecarContinuationProjection
```

The input must be the exact `DailyReviewSidecarOccurrence` class. Subclasses,
duck types, mappings, tuples, repository objects, job ids, claim tokens, route
outcomes, caller observations, clocks, and optional overrides are rejected or
structurally absent. The occurrence is assumed to have been strictly rebuilt by
the reviewed V3-04V1 boundary; this slice does not create a second persistence
decoder, fingerprint verifier, or provenance capability.

No caller-supplied observation is accepted. In particular, a caller cannot
assert that a spawn, collect, finalize, delivery, or Agent invocation happened.
If a later slice needs external-effect observation, it must introduce a
separate immutable, hash/evidence-bound reconciler contract; it cannot widen
this projector.

## 4. Exact pure output contract

The implementation lives in one pure module under `trader/jobs/` and exports
strict frozen/slotted/hashable values from `trader.jobs`. Final Python names may
vary only for ordinary repository naming consistency; wire values and semantics
may not.

```text
SidecarCheckpointProgress
  no_checkpoints
  prepare_intent_committed
  prepare_completed
  spawn_intent_committed
  spawn_completed
  collect_intent_committed
  collect_completed
  finalize_intent_committed
  checkpoint_chain_complete

SidecarContinuationAction
  append_exact_next_phase_intent
  reconcile_or_prove_current_phase_effect
  checkpoint_chain_complete_pending_parent_finalization
  terminal_incomplete_fail_closed
  fully_terminal_no_further_continuation

SidecarOperationalPrerequisite
  none
  running_ownership_required
  parent_finalization_required
  terminal_parent_fail_closed

SidecarContinuationReason
  next_intent_ready
  next_intent_requires_running_ownership
  intent_effect_proof_required
  intent_effect_proof_requires_running_ownership
  intent_effect_proof_blocked_by_terminal_parent
  terminal_parent_before_next_intent
  chain_complete_parent_running
  chain_complete_requires_running_ownership
  chain_complete_parent_terminal

DailyReviewSidecarContinuationProjection
  parent_status: JobStatus
  checkpoint_count: exact int in 0..8
  progress: SidecarCheckpointProgress
  action: SidecarContinuationAction
  phase: SidecarPhase | None
  target_checkpoint_kind: SidecarCheckpointKind | None
  operational_prerequisite: SidecarOperationalPrerequisite
  reason: SidecarContinuationReason
```

Every enum requires its exact member class. Integers reject `bool` and
subclasses. Nested values require exact classes. The projection record validates
that all fields equal the frozen deterministic matrix for its exact
`(parent_status, checkpoint_count)` pair; direct construction cannot forge a
different action, phase, target boundary, prerequisite, progress, or reason.
Rejections use fixed secret-safe text and suppress value-bearing exception
chains.

There is no free-text message, success boolean, retry bit, execution command,
claim token, attempt number, lease/deadline timestamp, route or Gateway value,
artifact/evidence content, Product Control status, or public
GREEN/DEGRADED vocabulary in the output.

## 5. Complete checkpoint-prefix matrix

There are eight checkpoint boundaries and **nine valid prefix lengths, 0 through
8 inclusive**. The projection for each prefix is unique before parent status is
applied:

| Prefix | Progress | Phase | Target kind | Continuation action |
|---:|---|---|---|---|
| 0 | `no_checkpoints` | prepare | intent | append exact next phase intent |
| 1 | `prepare_intent_committed` | prepare | completed | reconcile/prove current phase effect |
| 2 | `prepare_completed` | spawn | intent | append exact next phase intent |
| 3 | `spawn_intent_committed` | spawn | completed | reconcile/prove current phase effect |
| 4 | `spawn_completed` | collect | intent | append exact next phase intent |
| 5 | `collect_intent_committed` | collect | completed | reconcile/prove current phase effect |
| 6 | `collect_completed` | finalize | intent | append exact next phase intent |
| 7 | `finalize_intent_committed` | finalize | completed | reconcile/prove current phase effect |
| 8 | `checkpoint_chain_complete` | none | none | checkpoint chain complete |

Completed phase boundaries advance only to the next phase **intent**. Every
intent-only prefix stays on the same phase and projects only
`reconcile_or_prove_current_phase_effect`; it can never project run, spawn,
respawn, retry, recollect, or refinalize. The projector does not decide whether
the effect occurred. It says that proof/reconciliation is the only safe semantic
continuation.

Prefix 8 means only that the durable checkpoint chain is complete. It does not
mean semantic GREEN, delivery complete, Agent success, runtime success, source
coverage, or Product Control success.

## 6. Parent operational status is a separate dimension (L-015)

The projector never collapses `DomainJob.status` and checkpoint progress.
`parent_status` and `progress` are always separately present, while action,
prerequisite, and reason expose inconsistent combinations fail-closed.

### 6.1 Nonterminal parent with incomplete chain

- `RUNNING`: the prefix action is eligible at the projection layer with
  prerequisite `none`.
- `SCHEDULED` or `CLAIMED`: the prefix action remains semantically exact, but
  prerequisite is `running_ownership_required`. For an intent-only prefix the
  action remains reconciliation/proof — ownership absence never changes it to
  run/respawn/retry.

The projector never claims, starts, reclaims, renews, requeues, or checks a
lease. It reports the prerequisite only. Attempt count, owner, token, lease,
deadline, retry budget, fairness, and capacity stay wholly owned by DomainJob
and its repository/application services.

### 6.2 Terminal parent with incomplete chain

`COMPLETED`, `FAILED`, or `EXPIRED` with prefix 0..7 is visibly terminal and
incomplete, with prerequisite `terminal_parent_fail_closed`.

- When the prefix ends in an intent (1/3/5/7), the semantic action remains
  `reconcile_or_prove_current_phase_effect`, the reason is
  `intent_effect_proof_blocked_by_terminal_parent`, and the terminal
  prerequisite blocks continuation. This preserves the non-respawn invariant
  without pretending a terminal parent may append.
- When the prefix ends before a next intent (0/2/4/6), the action is
  `terminal_incomplete_fail_closed` and the reason is
  `terminal_parent_before_next_intent`.

No terminal parent is repaired, restarted, or made successful by projection.
A `COMPLETED` parent with missing checkpoints is as fail-closed as `FAILED` or
`EXPIRED`; the exact parent status remains visible.

### 6.3 Complete chain

- Prefix 8 plus `RUNNING` projects
  `checkpoint_chain_complete_pending_parent_finalization`, prerequisite
  `parent_finalization_required`, reason `chain_complete_parent_running`.
- Prefix 8 plus `SCHEDULED` or `CLAIMED` projects the same action with
  prerequisite `running_ownership_required` and reason
  `chain_complete_requires_running_ownership`. The operational inconsistency is
  visible; the projector does not acquire ownership or finalize the job.
- Prefix 8 plus `COMPLETED`, `FAILED`, or `EXPIRED` projects
  `fully_terminal_no_further_continuation`, prerequisite `none`, reason
  `chain_complete_parent_terminal`.

“Fully terminal” means only “terminal parent plus eight durable checkpoints, no
further continuation from this projector.” It does not distinguish semantic
success from failure and does not authorize delivery or baseline advancement.

## 7. Reclaim, route outcome, and incident rulings

- A higher parent attempt after reclaim does not change the safe projection for
  the same parent status and persisted prefix. Attempt count and claim token are
  deliberately absent from both the input decision key and output.
- A V3-04V2b `GatewayOutcome`, route proof, accepted result, receipt, or
  publication is not an input. None can turn spawn/collect/finalize intent into
  a completed checkpoint. Only a later independently durable checkpoint fact
  changes the prefix.
- #226/#255 zero-spawn (`prepare completed`, `spawn intent`) projects spawn
  reconciliation/proof, never success or respawn.
- #142 spawn-completed then executor exit projects the collect intent as the
  next boundary; it does not assume a session wakeup.
- #142/#226 missing collect/finalize remains visibly incomplete and projects
  exactly the missing intent or effect proof.
- #322 timeout or ad-hoc shell failure changes only parent operational status;
  it cannot manufacture checkpoint progress. Terminal plus incomplete facts
  fail closed as specified above.
- #260 remains unconsumed: this slice does not compare expected judge spawns to
  transcripts, inspect artifacts, or become the out-of-band completeness
  reconciler.
- #229 remains unconsumed: no queue, batch, admission, retry, rotation,
  starvation, fairness, or capacity rule exists here.

## 8. Allowed implementation surface

- one pure projection module under `trader/jobs/`;
- additive public immutable DTO/enum/function exports from `trader.jobs`;
- one focused hermetic test module and, if useful, one test-owned incident
  fixture catalog containing no production artifact or secret;
- architecture document status/accounting updates, including correcting the
  V3-04V2b plan header to record that PR #329 merged at
  `dca0908d45ef4ad0d21943ae4ebf14f05604776e` after all three required checks
  passed.

The projection module may import only the standard library and existing pure
`trader.jobs` contracts. It must not import persistence, Agent, backend,
application/Product Control, V2, config, prompts, runtime, strategy, risk,
approval, execution, scheduler, CLI, Web, or transport modules.

## 9. Explicitly forbidden surface

This PR must not:

- construct, append, or persist `SidecarCheckpointCommand` or any other row;
- change schema, migration, repository, checkpoint codec, DomainJob lifecycle,
  claim/reclaim/lease/deadline/transition rules, or production data;
- call or import `RouteAwareOpenClawFacade`, `AgentGateway`, any backend or
  transport, or treat route/Gateway evidence as phase completion;
- implement prepare/spawn/collect/finalize ports, an actual coordinator, an
  out-of-band completeness reconciler, a delivery manifest/gate/publisher,
  Prefect, Product Control, CLI, Web, HTTP, prompts, cron, or config;
- touch V2, `data/`, `data/trader.db`, a real provider, network, credentials,
  filesystem artifacts, or production composition;
- change research/eval regime, Gold/Silver labels, judge thresholds, strategy,
  calibration, sizing, risk, approval, trading, or live-execution semantics;
- implement #229 fairness/capacity or mark #260 consumed;
- refactor or optimize adjacent code.

## 10. Acceptance and adversarial matrix

1. Prefix lengths 0..8 produce the exact nine unique progress/phase/target/
   action rows in section 5; repeated calls return equal values and never modify
   the occurrence or nested values.
2. Every `JobStatus` across key prefixes proves L-015 duality: running vs
   scheduled/claimed ownership prerequisite, each terminal status with an
   incomplete chain, completed-parent/missing-checkpoint contradiction,
   full-chain running, full-chain scheduled/claimed, and full-chain terminal.
3. Reclaim with a higher attempt and changed owner/token/lease — while keeping
   parent status and checkpoint prefix equal — produces the exact same
   projection.
4. Intent-only prefixes 1/3/5/7 never produce execute, run, spawn, respawn,
   retry, recollect, refinalize, or append-next-intent. Terminal intent-only
   states remain reconciliation/proof semantics with a terminal fail-closed
   prerequisite.
5. #142/#226/#255/#322 fixtures project exact incomplete/reconcile/block
   outcomes; none reports semantic or runtime success. Tests explicitly record
   #260 as unconsumed and prove no completeness/audit authority was added.
6. `GatewayOutcome`/route proof cannot be passed to or represented in the API;
   source/API/import tests prove no Agent/backend dependency and no path by
   which invocation acceptance advances a checkpoint.
7. Public values are frozen/slotted/hashable and exact-class/non-coercing.
   Cover subclass, enum, `bool`/int, tuple/list, nested value, datetime/tzinfo
   through the exact occurrence contracts, fixed messages, and secret
   sentinels absent from failures/repr.
8. Direct projection construction with any mismatched parent status, count,
   progress, action, phase, target kind, prerequisite, or reason fails closed;
   every valid matrix row constructs exactly.
9. AST/import/API guards prove the module has no persistence/repository,
   Agent/backend/transport, application/Product Control, runtime/Prefect,
   V2/production, filesystem/database/network/subprocess/environment,
   strategy/risk/approval/execution, CLI/Web, prompt/cron/config, retry,
   fairness, or capacity authority.
10. Existing DomainJob, sidecar occurrence/checkpoint/repository,
    route-aware Agent, Agent acceptance/publication, Product Control,
    packaging, and characterization contracts remain unchanged.
11. Run targeted projection tests; affected sidecar/jobs/Agent routing and
    route-binding tests; all V3 tests; packaging; characterization; the full
    suite; changed-file Ruff; `git diff --check`; and the fixture-only Agent
    smoke. Smoke proves fixture harness wiring only and is not production
    trajectory proof.
12. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic. No test reads, moves, renames, replaces, or mutates
`data/` or `data/trader.db`, or contacts a real runtime/provider/network.

## 11. Compatibility and rollback

This is a pure additive API. Existing V3-02 DomainJob, V3-04V1 checkpoint and
repository, V3-04V2 route/backend, Product Control, and V2 contracts remain
byte/behavior compatible. There is no schema, migration, persistence, backfill,
production wiring, or runtime state. Rollback is code revert only; no data,
prompt, config, cron, provider, or production action exists to roll back.

## 12. Semantic-port accounting

- **#142/#226/#255/#322 / L-001:** consumed for the pure continuation
  interpretation seam only. Durable prefixes deterministically choose the next
  safe intent/reconciliation/block action; no session yield or prompt-loop
  continuation exists.
- **L-015:** consumed for this projection slice by exposing parent operational
  status and checkpoint progress separately and making every mismatch visible.
  The future public semantic-health/GREEN vocabulary remains unimplemented.
- **V3-04V1:** reused as the sole durable occurrence/checkpoint truth; no second
  validation or persistence authority is added.
- **V3-04V2a/V2b:** unchanged and deliberately insufficient for checkpoint
  completion; route/Gateway proof is not continuation truth.
- **#260:** not consumed; out-of-band completeness reconciliation remains a
  later authority boundary.
- **#229:** not consumed; fairness/capacity remains later evidence.
- **Research Regime Promotion Gate:** unchanged. This isolated pure projection
  activates no production route, model, prompt, evaluator, or forward cohort.

## 13. Implementation and independent review gate

Codex owns this contract, authority boundary, acceptance criteria, and final
review decision. Local Claude Code, using the operator-configured model,
performs every concrete implementation/code edit strictly within this contract
and returns only a concise summary, changed-file list, and test conclusions —
not complete files or logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must
state exactly:

```text
Behavior change: yes (isolated V3 continuation projection capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted checks
are green may Codex update #143/#181, merge the one PR into `v3`, and clean the
feature branch/worktree.
