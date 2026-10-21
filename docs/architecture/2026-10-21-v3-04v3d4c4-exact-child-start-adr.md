# V3-04V3d4c4 exact registered-child START gate

- Status: **FROZEN CODEX ADR — one explicit child START only**
- Date: 2026-10-21
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `d55ca344d874c9db5ec0d08bec86ff6ae3d37fda` (merged PR #448)
- Plan, safety boundary, acceptance and independent review: Codex
- Concrete implementation and tests: operator-configured Claude Code session, strictly within this ADR

## Context and decision

V3-04V3d4c2 registers an immutable complete child batch, and V3-04V3d4c3 claims one explicitly named child. Both preserve the initial `SCHEDULED` snapshot and validate the child event chain from that anchor. V3-02 already defines the only `START` edge (`CLAIMED` → `RUNNING`) and its command/event/replay semantics. Add one isolated application operation that accepts the genuine source, exact complete registered batch proof, one exact `child_job_id`, and explicit V3-02 `START` inputs, then applies the unchanged `START` kernel to that child only.

Before SQL, derive the full canonical batch from the genuine original or reconciled d4c2 source and current registered policy, and independently verify every committed d4b2b2b child-input publication using existing proof paths and the explicit isolated root. In one `BEGIN IMMEDIATE`, revalidate the durable parent/source scene, the exact complete canonical registration batch, each binding and child projection, and every child’s complete transition chain anchored at its immutable registered snapshot. Resolve the requested id to exactly one binding. For a new command key, apply V3-02 `START` to that child’s current head and atomically persist one event plus one projection CAS. No sibling, binding, parent, or checkpoint row changes.

Use existing pure V3-02 `JobTransition` / `apply_job_transition` and the existing transition event codec, semantic fingerprint, chain validator, and projection CAS contract. A new START request carries only `child_job_id`, per-job idempotency key, exact `expected_attempt_count`, explicit UTC `occurred_at`, and current `claim_token`. It carries no lease, output, error, or runtime reference; no external runtime fact is asserted. The unchanged kernel requires the current child to be `CLAIMED`, the attempt count to match, `created_at <= scheduled_at <= occurred_at < deadline_at`, `occurred_at < lease_until`, and the exact current claim token. It leaves the attempt count and active lease unchanged and sets `started_at = occurred_at`.

## Replay, races, and unknown outcomes

Validate the complete current child chain before replay or mutation. An identical recorded per-job key and semantic fingerprint returns the originally recorded START result with zero writes, including after later child advancement. The same key with different semantics is a fixed conflict. A new key can only transition the current `CLAIMED` head; distinct-key races serialize under `BEGIN IMMEDIATE`, so at most one START commits and the loser reloads and rejects. Proven rollback returns a fixed non-commit failure. Uncertain commit/rollback returns a fixed `OUTCOME_UNKNOWN`; do not retry automatically. Resolve only by a fresh strict read or exact replay. Never expose the claim token, SQL, paths, source values, hashes, or hostile exception text in errors, reprs, or logs; suppress exception chaining.

The entry must require genuine source and exact current registered batch proof even for an exact replay. The requested child must be a unique member of that exact batch. Whole-batch or selected-child corruption, missing/partial/extra/divergent binding rows, publication failure, invalid source/policy, a stale current claim, invalid time/attempt, non-`CLAIMED` state, or V3-02 kernel rejection fails closed without writes. Do not infer a claim from a status alone: the anchored event chain must prove it.

## Module and safety boundaries

Allowed: one isolated application START command/receipt/entry; one narrow private transaction writer (or a minimal extension of the d4c3 private child repository) reusing strict batch and event proofs; narrow `CandidateStore` construction plumbing; focused hermetic tests and import-scope guards; factual validation/review notes.

Forbidden: schema/migration changes; changes to generic V3-02 `DomainJob`, transition kernel, `JobRepository`, event codec, or due-selection semantics; batch/due selection, fairness, scheduler, lease renewal/reclaim, retries/backoff, provider/Agent invocation, external runtime start, output acceptance, child completion, parent sequence 5+, Product Control/Prefect/runtime/CLI/UI/cron; V2/live DB or `data/`; strategy, research, risk, approval, execution, or trading behavior. #229 concerns dual-judge starvation and grants no child-scheduling authority. Do not inspect or modify `data/` or `data/trader.db`.

The new authority is reachable only from the dedicated application seam through isolated `CandidateStore` construction. Keep `trader.application` lazy: no scheduler/runtime, Agent, Product Control, CLI/UI, V2, or trading imports. No changes to existing generic job APIs or schema are authorized by this ADR. If the exact batch and selected-child proof cannot be established in the same transaction without weakening a validator or widening generic semantics, stop and return a concrete reason and smallest alternative to Codex.

## Acceptance criteria

1. Only genuine original/reconciled d4c2 source, the exact current d4c1 policy derivation, complete canonical batch, and every independently verified committed child-input publication authorize the operation. Forged, copied, modified, stale-policy, partial, reordered, or unregistered evidence fails before writes.
2. In one SQLite write transaction, strictly validate the durable parent/source chain, every exact v14 batch binding, every child projection, and each complete child event chain anchored at its immutable registered snapshot. The exact requested id resolves to one child only; corruption in any sibling or selected child prevents all writes.
3. Valid START uses the unchanged V3-02 kernel and exact command inputs, emits exactly one event and one CAS projection update for the selected child, leaves lease and attempt count unchanged, sets `started_at` to explicit `occurred_at`, and changes no other row.
4. Cover absent/not-in-batch/ambiguous child, non-CLAIMED status, wrong attempt/token, created/scheduled/deadline/lease boundaries, malformed command, current-chain corruption, stale claim, and kernel rejection; every rejection writes nothing and leaks no capability.
5. Exact duplicate replay returns the original result with zero writes even after later child advancement; same-key semantic drift conflicts; distinct-key and concurrent START races create at most one START; inject event, CAS, and commit failures to prove rollback or explicit unknown outcome without retry.
6. No schema or generic job semantic changes, due scan/selection, scheduling/fairness, lease renewal/reclaim, retry, runtime/provider/Agent invocation, output acceptance, child completion, parent advancement, V2/live DB or trading authority. Fresh-process import/scope guards prove the boundary. Use only `tmp_path` isolated stores.
7. Run focused exact-child START, registration/claim/chain, V3-02 transition/event, all-V3, characterization, Ruff, compile, diff, and package/scope validation. Exact PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` must pass. Agent eval/smoke is not applicable because no Agent behavior changes; if the boundary changes, stop for a revised ADR and follow the repository eval policy.
8. Codex independently reviews the exact final PR head; findings return to the same Claude Code session until Codex records PASS. Merge only to `v3` after PASS and all required checks are green. Then update #143/#181 semantic ledger, fast-forward the clean primary `v3`, and safely clean the branch/worktree without touching `data/`.

## Next gate remains unconsumed

This slice consumes only START for exactly one explicitly named, previously registered and validly claimed sidecar child. Due selection or scheduling, fairness/admission/capacity, lease renewal/reclaim, retry/error policy, provider/Agent invocation or results, output acceptance, child completion/sequence 5+, parent completion, global completeness/GREEN, Product Control/Prefect/runtime/UI, V3-10, and all V2/live/trading authority remain separately gated.
