# V3-04V3d4c7c EXPIRE one registered child proven never STARTed

- Status: **FROZEN CODEX ADR — explicitly expire exactly one named, never-STARTed registered child at/after its hard deadline**
- Date: 2026-10-23 (Asia/Shanghai)
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: isolated `v3` at `cf2460328071489f3da109d859bcfaec2307fed6` (PR #462 / V3-04V3d4c7b)
- Feature branch: `codex/v3-04v3d4c7c-expire-never-started-child`
- Plan, module/safety boundaries, acceptance, and independent review: Codex
- Concrete implementation/tests and findings revisions: operator-configured Claude Code CLI, strictly within this ADR

## Handoff and feasibility decision

Latest #143/#181 handoff is PR #462, merged at this base. It adds only exact named-child pre-START RECLAIM. #461/c7a adds exact named-child RENEW. No open PR targets `v3`; the only open repository PR observed is unrelated #392. The only active repository task for c7c is this task. The c7b semantic ledger explicitly leaves expiration unconsumed.

The frozen source proof is adequate for this isolated transition: c4c2 supplies the genuine committed source; d4c2 derives the complete immutable registered batch and publishes every child input; c7b's private writer re-proves the durable parent and event chain, source occurrence, complete checkpoint chain, full registration batch and every child projection/event chain anchored at the immutable registered `SCHEDULED` snapshot under one `BEGIN IMMEDIATE`. The unchanged V3-02 event-chain validator proves each chain is complete from that anchor. Therefore a child currently `SCHEDULED` or `CLAIMED` can be shown never to have STARTed by rejecting any `START` event anywhere in its complete anchored chain. A child that once STARTed and later returned to either allowed status remains rejected. No external invocation capability is introduced by this isolated seam.

V3-02 already defines `EXPIRE` from `SCHEDULED`, `CLAIMED`, and `RUNNING` to `EXPIRED`; it requires explicit command time at or after `deadline_at` and a `DEADLINE_EXPIRED` classification, and its result clears active lease fields. This ADR narrows use to current `SCHEDULED` or `CLAIMED`, complete anchored history with no `START`, exact `DEADLINE_EXPIRED + TASK`, and one named registered child. No owner-level ErrorScope or generic-kernel change is needed. If exact complete-chain proof or the isolated transaction cannot be implemented using existing validators and unchanged kernel semantics, stop and report the specific missing evidence; do not widen scope.

## Decision and command contract

Add one isolated application operation accepting only an already-open isolated V3 `CandidateStore`, explicit initialized d4b2b1 child-input root, one genuine original or reconciled c4c2 `COMMITTED` completion, its exact durable parent `DomainJob`, the matching d4c1 policy result freshly re-derived from those inputs, and one command naming exactly one `child_job_id`.

The public command contains exactly three fields: `child_job_id`, per-job `idempotency_key`, and explicit UTC `occurred_at`. It carries no attempt override, lease owner/until, claim token, old lease projection, task, route, profile, proof/source/batch/publication override, runtime reference, output, scheduler hint, or retry decision. Inside the locked transaction, derive the V3-02 `EXPIRE` command from the strictly decoded current child's attempt count, the exact named key/time, and the fixed `ErrorClassification(DEADLINE_EXPIRED, TASK)`. The caller controls neither classification nor any transition input besides those three fields.

Before SQL and before replay resolution, re-derive the genuine c4c2 source and exact canonical full d4c2 registration batch, then independently verify every committed child-input publication in canonical order using the existing verifier and explicit isolated root. Never trust caller-selected children, copied proof objects, supplied route/task/profile facts, or publication claims.

In one private `BEGIN IMMEDIATE` transaction, reload and strictly re-prove the exact durable parent projection and complete event chain, occurrence/source binding, c4c2 source checkpoint and complete checkpoint chain, complete persisted d4c2 registration batch, every binding/publication identity, and every child's current projection plus complete anchored transition chain. Resolve the requested ID to exactly one child in that exact batch. Any missing, ambiguous, partial, divergent, corrupt, cross-wired, or unprovable scene fails closed before mutation.

For a new key, only the named child currently `SCHEDULED` or `CLAIMED` with a complete valid anchored chain containing no `START` may continue. Reject `RUNNING`, every terminal state, all other states, and any child ever STARTed (including one that later returned to `SCHEDULED` or `CLAIMED`). Require `occurred_at >= current.deadline_at`; do not write before the hard deadline. Apply the unchanged V3-02 `EXPIRE` kernel to exactly the locked current snapshot. One SQL transaction writes exactly one `EXPIRE` event and one fenced projection CAS for that child, then commits once. The result is `EXPIRED`, uses fixed `DEADLINE_EXPIRED + TASK`, and clears active lease fields as the kernel defines. Keep identity, attempt count, source/input binding, all other child facts, siblings, registration rows, parent and checkpoints unchanged. This operation does not select due work or expire any other row.

An exact replay is read-only and is allowed only after re-proving the genuine source, whole batch/publications and current complete anchored scene. The recorded event must match the exact three-field command fingerprint, be an `EXPIRE` from a prior `SCHEDULED` or `CLAIMED` snapshot, carry exactly `DEADLINE_EXPIRED + TASK`, have `occurred_at >= deadline_at`, and have no `START` in its anchored prefix. Return the original result even after later state advancement, with no second event. Same-key semantic drift, malformed historical evidence, damaged chain, or unknown commit fails closed. A competing writer is serialized; after reload it either finds an exact replay or rejects against the updated state. Never retry an unknown commit; resolution is a fresh strict read or exact replay only.

## Module and safety boundaries

Allowed:

- one isolated application module with the redacted three-field EXPIRE command, receipt, and named-child operation;
- one private persistence transaction seam reusing c7b whole-batch/anchored-chain verification structure, existing codecs and the unchanged V3-02 event insert/CAS contract;
- only minimal private `CandidateStore` construction plumbing and lazy-package documentation needed to expose the seam internally;
- hermetic tests, fresh-process import/scope guards, and factual review/validation notes.

Forbidden: changes to the generic V3-02 kernel, transition vocabulary, `JobRepository`, event codec, schema/migrations, generic repository contract, generic due-selection, or predecessor c4c2/d4c2/c4c3/c4c4/c5c/c6b/c7a/c7b semantics or public APIs; any expiry of a current RUNNING child or a child with any prior START; due selection, scheduler, dispatch, automatic retry/backoff/fairness; Agent/Gateway/provider/V2b/C2a/C2b invocation, INTENT, result acceptance/publication, child completion, parent finalization; Product Control/Prefect/CLI/API/UI/cron; V2/master/`data/`/live DB; trading, strategy, risk, research, or approval changes. Do not merge or cherry-pick between `master` and `v3`.

Keep application and persistence imports lazy and isolated. Add no public store accessor. Every test database and publication tree must live under `tmp_path` or an explicit isolated test root. Never inspect, move, delete, or replace `data/` or `data/trader.db`.

## Acceptance matrix

| Case | Required evidence | Result / writes |
|---|---|---|
| Valid named never-STARTed child at deadline | Genuine c4c2 source; fresh d4c1 policy; complete canonical d4c2 batch; each committed publication; full parent/checkpoint and every child chain; selected child is `SCHEDULED` or `CLAIMED`, anchored history has no `START`; exact three-field command at/after deadline | Unchanged V3-02 `EXPIRE`; fixed `DEADLINE_EXPIRED + TASK`; exactly one event, one fenced child CAS, one commit; lease cleared; all other identities/rows unchanged |
| Before deadline | Same proof and valid otherwise command with `occurred_at < deadline_at` | Rejection; zero writes |
| Missing/forged/stale source or policy; incomplete/extra/reordered/cross-wired batch or publication; absent/duplicate/non-member child | Re-derive complete batch and verify every publication | Fixed rejection; zero writes |
| Parent/source/checkpoint/binding/sibling/selected-chain corruption or head drift | Strictly prove full bounded scene inside transaction | Fixed corruption rejection; zero writes |
| `RUNNING`, terminal, invalid status, or any `START` anywhere in anchored history | Validate complete chain from registered initial snapshot | Fixed rejection before kernel; zero writes |
| Exact replay, including later state advancement | Re-prove full scene and recorded EXPIRE semantics/prefix; exact fingerprint | Original result; read-only; no new event/CAS |
| Same key with semantic drift | Strict proof plus semantic fingerprint comparison | Fixed conflict; zero writes |
| Concurrent expiry attempts | `BEGIN IMMEDIATE`, strict reload, current state/history gate and CAS | At most one EXPIRE commits; loser exact-replays or fails closed |
| Event insert/CAS/commit/lock/crash/unknown outcome | One transaction and failure injection | Proven rollback leaves no change; uncertain result stays unknown; never retried |
| Capability and external-call boundary | Any pre-existing c6b observation is not consumed/refreshed; no invocation call graph | No Gateway, Agent, provider, result/publication, or lifecycle follow-up |
| Import/data/API guard | Fresh-process scope checks and isolated roots | No forbidden imports/calls, schema changes, public API widening, V2/live DB access |

## Validation and review gate

Claude Code runs the new expiry tests and predecessor c4c2/d4c2/claim/start/chain/renew/reclaim tests; V3-02 transition/event/repository tests; focused and full V3 regression; characterization; Ruff; diff/compile/package and fresh-process import/scope checks. Run `python scripts/run_agent_evals.py trace --cases evals/datasets/smoke.json --traces evals/fixtures/smoke_traces.json` as required fixture-harness evidence only; it is not production trajectory proof. Tests stay isolated under `tmp_path` or explicit isolated roots.

The exact PR head must pass Linux `focused-tests`, `v3-characterization`, and `full-suite`; the current documented full-suite budget is 35 minutes. Do not extend it or skip tests. If it still times out, diagnose and report the slow point. Codex independently reviews the exact final head and evidence for the complete no-START proof, strict deadline boundary, exact three-field command, unchanged kernel, and absence of any execution path into the RUNNING edge. Concrete findings return to the same Claude Code session until Codex explicitly records review PASS. Merge only this one PR to `v3` after PASS and required checks are green, update #143/#181 with consumed and unconsumed semantics, fast-forward the clean primary `v3`, and safely clean only this feature branch/worktree without touching `data/`.
