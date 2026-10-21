# V3-04V3d4c3 exact registered-child claim gate

- Status: **FROZEN CODEX ADR — one explicit child claim only**
- Date: 2026-10-21
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `869f8b3fa88510cd64bd06c2d139faec0b7d0832` (merged PR #444)
- Plan, safety boundary, acceptance and independent review: Codex
- Concrete implementation and tests: operator-configured Claude Code session, strictly within this ADR

## Context and decision

V3-04V3d4c2 durably registers a complete immutable child batch in one transaction and binds each child job to its source evidence. It intentionally grants no child claim, lease, due selection, or execution authority. V3-02 already owns the pure claim transition and `JobRepository.apply_transition` owns its single-job transactional replay, event-chain, and projection-CAS semantics. The d3d2 contract makes queue selection, fairness, admission, retry, and scheduling separate decisions.

Add one application command that accepts the genuine source and exact complete d4c2 registration batch, an exact registered `child_job_id`, and the explicit V3-02 claim inputs. Verify all publication/source/policy evidence before SQL using existing proof paths. Then, under one `BEGIN IMMEDIATE` on the isolated V3 store, strictly prove the currently persisted complete registration and child batch, resolve the requested ID to exactly one canonical binding and its exact initial child snapshot, validate the selected child's complete transition chain and current projection, apply the existing V3-02 `claim` kernel, and atomically persist that one claim event/projection. No sibling changes.

The claim gate may reuse/refactor d4c2's strict durable scene, binding decoder, batch replay validator, and V3-02 event codecs/kernel. It must not call a nested transaction-owning public repository method. If the implementation cannot establish the whole-batch and selected-child proof inside the same transaction without weakening an existing validator or widening generic job semantics, stop and return to Codex; do not substitute the read-only d4c3 scene as current write authorization.

The request names exactly one child; there is no scan, pick, ordering, `due_jobs`, `select_due`, batch claim, or fallback to a sibling. Claiming requires current `SCHEDULED` status, exact `expected_attempt_count`, remaining attempt budget, `scheduled_at <= occurred_at < deadline_at`, and a complete lease owner/token/until triple with `occurred_at < lease_until <= deadline_at`, as enforced by the existing V3-02 transition kernel. Freshness is evaluated from the explicit command time; do not read a clock to decide claim eligibility or derive/clip a lease. The existing V3-02 event `recorded_at` field retains its unchanged persistence metadata semantics.

## Transaction and duplicate behavior

The registered batch and binding rows are immutable. Inside one write transaction, validate the exact complete canonical batch, all children and bindings, the requested child's identity/snapshot, and its current event chain before the claim. Any corrupt, missing, partial, extra, divergent, or cross-wired sibling or selected-child record fails closed before mutation. A stale/early/expired/exhausted/non-scheduled child, wrong attempt, malformed claim, or claim-kernel rejection writes nothing.

Use V3-02's per-job command idempotency key and semantic fingerprint rules unchanged. An identical duplicate claim key and semantics returns the original validated claim result without a second event, even after later child advancement; same key with different semantics is a fixed conflict. A different key after the first claim cannot claim the now-claimed child. Competing distinct-key claims serialize: one may commit and the loser reloads and rejects; no second attempt is created. Proven rollback returns a fixed rejection/conflict; uncertain commit/rollback returns a fixed outcome-unknown result and triggers no retry. A fresh exact read/duplicate request is the only resolution path.

The claim token is an ownership capability: never persist it outside the existing V3-02 job/event evidence, log it, render it, or expose it in new errors/reprs. Use fixed value-free typed outcomes with suppressed exception chaining. Do not mint an execution/provider/Agent result or infer retry.

## Module and safety boundaries

Allowed: one isolated application claim request/result/entry; one private claim writer/strict batch verifier over the existing `jobs`, event, and v14 binding tables; narrow `CandidateStore` construction plumbing; focused hermetic tests and import-scope guards; factual evidence notes.

Forbidden: schema or migration changes; changes to generic `JobRepository` create/transition/due-selection semantics or the V3-02 pure kernel; batch selection, queue/fairness/capacity/admission policy, scheduling, lease renewal/reclaim, retry/backoff, provider/Agent invocation, output acceptance, child completion, parent sequence 5+, Product Control/Prefect/runtime/CLI/UI/cron; V2 or live DB; research/strategy/risk/approval/trading behavior. Do not inspect or modify `data/` or `data/trader.db`.

The new writer is reachable only from the dedicated application seam through isolated `CandidateStore` construction. It imports only existing pure domain/codec/proof contracts and persistence support; no scheduler/runtime, Agent, Product Control, CLI/UI, V2, or trading imports. Existing read-only d4c3 structural/chain views remain read-only and are not writer credentials.

## Acceptance criteria

1. Genuine original and reconciled c4c2 source plus exact complete current d4c2 batch are required. Re-derive source, policy and every committed input publication proof before SQL; modified, copied, stale-policy, partial, reordered, or unregistered batch fails closed.
2. In one `BEGIN IMMEDIATE`, strictly validate full persisted batch membership/identity and every binding/job snapshot, then bind the named child id to exactly one row and prove that child's complete event chain/current head. Any sibling or selected-child corruption prevents all writes.
3. Only the named due scheduled child can be claimed. Cover before-scheduled, equality/after-deadline, exhausted attempts, wrong attempt, non-scheduled state, malformed lease triple, lease boundary equality, and selected ID not in the exact batch. Assert no other child changes.
4. A valid claim uses unchanged V3-02 semantics and writes exactly one event and one projection update atomically. Exact duplicate, same-key semantic conflict, distinct-key duplicate, concurrent race, injected insert/update/commit failure, proven rollback, and uncertain outcome are deterministic and leak no capability or hostile exception text.
5. No schema/generic job changes, due scan/selection, scheduling, fairness, renewal/reclaim, retry, execution, Agent, Product Control, V2/live DB or trading authority. Fresh-process import/scope guard proves this boundary.
6. Tests use only `tmp_path` isolated V3 stores. Run focused child-claim and affected registration/chain/V3-02 tests, all V3, characterization, targeted/Ruff/compile/diff/packaging checks; exact PR head Linux `focused-tests`, `v3-characterization`, and `full-suite` are mandatory. Agent eval/fixture smoke is not applicable because no Agent behavior changes; if that boundary changes, stop for a revised ADR and apply the project eval policy.
7. Codex reviews the exact final PR head independently. Findings return to the same Claude Code session until Codex explicitly records PASS. Merge only to `v3` after PASS and all required CI green. Then update #143/#181 consumed/unconsumed semantic ledger, fast-forward the clean primary `v3`, and safely clean branch/worktree without touching `data/`.

## Next gate remains unconsumed

Claiming one explicitly named registered child only is consumed by this slice. Batch due selection, scheduling, fairness, admission, lease renewal/reclaim, retry/error policy, provider/Agent execution, output acceptance, child completion/lifecycle beyond the initial claim, parent sequence 5+, COLLECT/FINALIZE, parent completion, global completeness/GREEN, Product Control/Prefect/runtime, V3-10, and all V2/live/trading authority remain separately gated.
