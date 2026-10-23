# V3-04V3d4c7b CLAIMED-only pre-START child lease reclaim

- Status: **FROZEN CODEX ADR — reclaim exactly one registered child proven never STARTed**
- Date: 2026-10-23 (Asia/Shanghai)
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: isolated v3 at daaee12a753f46e40bab85f8f8acfeb800b42f6d (PR #461 / V3-04V3d4c7a)
- Feature branch: codex/v3-04v3d4c7b-prestart-claimed-reclaim
- Plan, module/safety boundaries, acceptance, and independent review: Codex
- Concrete code/tests and revisions: operator-configured Claude Code CLI, strictly within this ADR

## Verified handoff and scope

At the frozen base, c4c2 supplies the committed spawn completion; d4c2 registers one complete immutable child batch and commits every source-bound child-input publication; d4c3 claims one named child; d4c4 starts one named child; c5c/c6b can establish a STARTED-child binding observation; and c7a adds an isolated named-child lease renewal that composes the genuine source, complete registration/publication proofs, parent/checkpoint chain, and all anchored child chains. V3-02C3b already defines generic RECLAIM and its atomic event/CAS path. The latest #143/#181 handoff records #461 merged at the base above and explicitly leaves child reclaim unconsumed. GitHub has no other open PR in this slice's scope; the only open PR observed is unrelated #392. The only active Codex task in this repository for this identifier is this task.

The generic V3-02 kernel accepts both CLAIMED -> CLAIMED and RUNNING -> CLAIMED. This slice deliberately authorizes only the first case and adds no generic semantics. A current CLAIMED projection alone is insufficient: the transaction must validate the complete child event chain from the immutable registered SCHEDULED anchor and prove that no event in that chain is START. This rejects any child that started and later returned to CLAIMED through a generic reclaim, even if its current projection looks pre-start. The supported c6b surface is a read-only capability mint over a STARTED chain, has no consumer, and makes no Gateway, Agent, or provider invocation. The new entry likewise has no external call path. If inspection shows that the complete anchored history cannot be proven, or a supported remote invocation path can exist without a committed START event, stop and report the narrowest provable boundary; do not reclaim that child or widen authority.

## Decision and proof boundary

Add one isolated child-specific application operation that accepts only an already-open isolated V3 CandidateStore, an explicit initialized d4b2b1 child-input root, one genuine original or reconciled c4c2 COMMITTED completion, its exact durable parent DomainJob, the matching d4c1 policy result re-derived from those inputs, and a command naming exactly one registered child_job_id. The caller supplies no task, route, profile, proof result, source/batch projection, publication, event head, prior lease projection, or other caller-asserted authority.

Before SQL and before replay resolution, re-derive the exact canonical full d4c2 registration batch from the genuine source and active d4c1 policy, and independently verify every committed child-input publication in canonical unit order using the existing verifier and explicit isolated root. Do not accept caller-selected children, task/route/profile facts, lease facts, or copied proof objects as authority.

In one private BEGIN IMMEDIATE transaction, re-load and strictly re-prove the exact durable parent projection and event chain, source occurrence binding, c4c2 source checkpoint and complete checkpoint chain, complete persisted d4c2 registration batch, every child projection, and every child's complete transition chain anchored at its immutable registered snapshot. Resolve the requested id to exactly one member of this exact batch. Before any fresh mutation, prove the selected child is currently CLAIMED, has a positive current attempt below max_attempts, has a complete current lease, and has no START event anywhere in its validated anchored chain. Any missing, ambiguous, partial, divergent, corrupt, or unprovable batch/chain fails closed without writes. A current RUNNING job is always rejected, regardless of lease expiry or history.

A fresh command contains exactly child_job_id, per-job idempotency_key, expected_attempt_count, explicit UTC occurred_at, and the new lease_owner, claim_token, and lease_until required by V3-02 RECLAIM. It carries no old owner token, old lease projection, task/route/profile/proof, runtime reference, output, error, scheduler hint, or retry/backoff decision. Under the locked current snapshot, require the old lease to be expired (occurred_at >= current lease_until), the hard deadline not reached (occurred_at < deadline_at), an unconsumed attempt, a complete legal new lease ending after occurred_at and no later than the deadline, and a new claim token different from the expired token. Owner may equal the prior logical owner. Use only explicit command time for freshness; do not read a clock to make the reclaim decision or derive/clip a lease. Apply the unchanged V3-02 RECLAIM kernel to that exact CLAIMED snapshot. The one transaction writes exactly one RECLAIM event and one projection CAS for the named child, increments attempt count exactly once, keeps status CLAIMED, rotates the lease token, and changes no sibling, binding, parent, checkpoint, or schema row. The kernel's clear-start/runtime result shape remains in force.

Exact replay is read-only. It is allowed only for the exact recorded command key and semantic fingerprint after the complete current source, batch, publications, and anchored event history are strictly re-proven; the recorded event must itself prove RECLAIM from a CLAIMED prior snapshot with no earlier START in that prefix. A valid later child advancement does not make an identical historical replay a second reclaim. Same-key semantic drift conflicts. New commands after another writer wins reload the current head and fail or apply only if every fresh CLAIMED/no-START and V3-02 condition still holds. Lock, corruption, conflict, proven rollback, or uncertain commit uses fixed redacted outcomes; uncertain commit is never retried or inferred. Only a fresh strict read or the exact command replay may resolve it.

Reclaim rotates attempt and token and appends a new event head. Every pre-existing c6b observation is therefore stale; this entry never refreshes or consumes a capability and never calls Gateway/Agent/provider. The returned reclaim receipt proves only the one RECLAIM transition and is not a dispatch credential.

## Module and safety boundaries

Allowed:

- one isolated application module for the redacted exact-child RECLAIM command/receipt/entry;
- one private persistence seam for strict whole-batch and no-START child-chain revalidation, unchanged kernel application, one transition event insert, and fenced projection CAS in one transaction;
- only minimal private CandidateStore construction plumbing and lazy-package documentation needed to expose that seam internally;
- focused hermetic tests, fresh-process import/scope guards, and factual review/validation notes.

Forbidden: changes to generic V3-02 kernel, transition vocabulary, JobRepository, event codec, generic repository contract, schema/migrations, public store API, or generic due-selection semantics; changes to c4c2/d4c2/c4c3/c4c4/c5c/c6b/c7a semantics or public APIs; reclaim of any RUNNING child or any child whose complete history contains START; due selection, scheduler, dispatch, retry/backoff/fairness policy; Agent/Gateway/V2b/provider invocation, INTENT, C2a/C2b, result acceptance/publication, child completion, parent finalization; Product Control/Prefect/CLI/API/UI/cron; V2, master, data/, live DB, trading, strategy, risk, research, or approval changes. Do not merge or cherry-pick between master and v3.

Keep application and persistence imports lazy and isolated. No new public store accessor. Every SQLite database and publication tree in tests must live under tmp_path or an explicit isolated test root. Never inspect, move, delete, or replace data/ or data/trader.db.

If exact same-transaction proof of the full source, registration batch, publications, parent/checkpoint chain, all child chains, and the selected child's never-START history cannot be built using existing proof contracts without weakening a validator or widening generic semantics, stop and report the precise missing binding. Do not fall back to a status-only check or a broader RUNNING reclaim.

## Acceptance matrix

| Case | Required evidence | Result / writes |
|---|---|---|
| Valid named pre-START child | Genuine c4c2 source; fresh d4c1 policy; exact complete d4c2 batch; every committed publication; full parent/checkpoint chain and every child chain; selected child currently CLAIMED with no START in its anchored history; expired lease, live deadline, attempts remaining, valid rotated lease | Unchanged V3-02 RECLAIM kernel; exactly one event, one fenced child CAS, one commit; attempt +1, CLAIMED retained; all other rows unchanged |
| Missing/forged/stale source or policy; incomplete, extra, reordered or cross-wired batch/publication; absent/duplicate/non-member child | Re-derive complete canonical batch and verify every publication | Fixed rejection; zero writes |
| Parent/source/checkpoint/binding/sibling/selected chain corruption or head drift | Strictly decode and prove complete bounded scene and anchored chains inside transaction | Fixed corruption rejection; zero writes |
| Current RUNNING, scheduled, terminal, malformed, or exhausted child | Locked current projection and full history | Fixed rejection; zero writes; never call kernel on RUNNING |
| CLAIMED now but any START exists in anchored history (including START then generic reclaim) | Full transition chain and event semantics from registered anchor | Fixed rejection; zero writes |
| Lease not expired; occurrence at/after deadline; wrong attempt; exhausted attempts; malformed new lease; token not rotated | Compare under transaction and unchanged kernel boundaries | Fixed rejection; zero writes |
| Exact command replay, including after later advancement | Re-prove genuine source/batch/publications/current anchored chain and exact recorded RECLAIM fingerprint; no START in the recorded event prefix | Original result; read-only, no event or projection mutation |
| Same key with changed semantics | Strict proof plus stored fingerprint comparison | Fixed conflict; zero writes |
| Concurrent reclaim attempts | BEGIN IMMEDIATE, locked reload, current status/history/attempt/lease proof and CAS | At most one succeeds against a given expired lease; loser fails closed after reload |
| Insert, CAS, commit, lock, crash, or uncertain outcome | Single transaction and failure injection | Roll back when proven; fixed unknown result when uncertain; never retry automatically |
| c6b capability or remote-call boundary | Current event head changes on a successful reclaim; capability mint requires STARTED chain and has no consumer | Existing observations remain stale; no refresh, consumer, Gateway, Agent, provider, or external call |
| Import/data/public API guard | Fresh-process import/call-scope tests and isolated roots | No forbidden imports/calls, schema change, generic API widening, or live/V2 data access |

## Validation and review gate

Claude Code runs the focused new reclaim and predecessor c4c2/d4c2/claim/start/chain/renew tests, V3-02 transition/event/repository tests, all V3 tests, characterization, Ruff, compile/diff, packaging and fresh-process import/scope checks. Run the repository fixture trace smoke as required harness evidence only; this slice changes child lifecycle authority but does not add Agent behavior, routing, orchestration, or invocation. Do not claim fixture smoke proves production trajectory behavior.

The exact PR head must pass Linux focused-tests/v3-characterization/full-suite. Codex independently reviews the immutable exact PR head and the validation evidence, adversarially checking that the proof refuses every prior START and that no execution path can reach the generic RUNNING edge. Concrete findings return to the same Claude Code session; repeat until Codex explicitly records review PASS. Merge only this one PR to v3 after PASS and required checks are green, update #143/#181 consumed/unconsumed handoff, fast-forward the clean primary v3, and safely clean the feature branch/worktree without touching data/.

## CI-budget addendum (2026-10-23)

The 30-minute Linux `full-suite` job budget is insufficient for this exact-head suite. On the preceding PR #461, the full suite passed in 29m47s (run `39851469642`). On PR #462, run `39870399948` for head `0bce0ee0cc8c391eb3670256f88e4ce6d5bc973d` and run `39875016090` for head `e5e4931126666087a1134167045d67112e3a1409` both reached approximately 98% and were cancelled at the 30-minute job timeout; neither log recorded a pytest failure. On the latter exact head, `focused-tests` passed in 1m23s and `v3-characterization` passed in 51s.

The narrowly authorized validation-budget adjustment is to change only `.github/workflows/ci.yml`'s Linux `full-suite` job `timeout-minutes` from 30 to 35. This does not skip, remove, select, weaken, or otherwise change any test; nor does it alter the production timeout, runner routing, permissions, test command, or runtime behavior. The new commit becomes a new exact head and all three required Linux checks must pass there, with `full-suite` completing pytest successfully. If it still times out at 35 minutes, diagnose the specific slow point and report it; do not extend the limit again without a separate owner decision.
