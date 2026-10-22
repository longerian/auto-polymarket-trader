# V3-04V3d4c7a exact registered-child lease renewal

- Status: **FROZEN CODEX ADR — one explicitly named child RENEW only**
- Date: 2026-10-23 (Asia/Shanghai)
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: isolated `v3` at `bc80d3ad368148146d9ef1d3d823c7248d2ff85c` (PR #460 / V3-04V3d4c6b)
- Feature branch: `codex/v3-04v3d4c7a-child-lease-renewal`
- Plan, module/safety boundaries, acceptance, and independent review: Codex
- Concrete code/tests and revisions: operator-configured Claude Code CLI, strictly within this ADR

## Findings and overlap ruling

At the frozen base, d4c2 registers the complete immutable child batch, d4c3 claims one explicit child, d4c4 starts one explicit child, and d4c6b mints a read-only STARTED-child binding capability over c5c's source/batch/publication/task/route proof and the verified event head. V3-02C3a already defines the only owned-lease `RENEW` transition and the shared event/CAS contract. This slice adds the missing child-scoped application/persistence entry; it does not change the generic kernel, generic repository, schema, or predecessor APIs.

Current owner ledger: #460 is merged at the base above. #181 records c5d1 durable `INTENT` as blocked until an owner-approved runtime-profile trust source exists; c5d2 leaves that trust-anchor choice to the owner. #455/c6a records that there is no trusted child-to-C2a acceptance bridge, and #460/c6b does not add one. This ADR consumes none of those blocked capabilities and does not rely on a caller-supplied runtime profile.

The bounded RENEW edge necessarily changes only the named job's `lease_until`, which may defer that job's future eligibility for the separately defined reclaim operation. It does not perform or authorize reclaim: reclaim remains its own explicit V3-02C3b transition, and no dispatcher, due scan, or selection API is introduced here. Renewal cannot mint a claim, change owner/token, advance attempt count, start work, refresh/consume a c6b capability, or invoke Gateway. The returned renewal receipt is not a dispatch credential. A c6b event-head observation predating a committed renewal is stale by construction; no automatic re-mint or downstream call may follow.

## Decision and proof boundary

Add one isolated entry, `renew_sidecar_child_job(store, root, completion, parent_job, policy, command)`, accepting only the genuine c4c2 completion, its exact durable parent, the current d4c1 policy derivation, an already-open isolated V3 `CandidateStore`, the explicit initialized child-input root, and one explicit command naming one registered child.

Before SQL, use the existing c4c2/d4c2 derivation and publication-verification paths to reconstruct the complete canonical registered batch and independently verify every child's committed d4b2b2b publication in canonical unit order. Do not accept caller-selected task, batch, publication, policy, route, event head, or lease projection as authority.

In one private `BEGIN IMMEDIATE` transaction, strictly reload and revalidate the durable parent projection and event chain, exact c4c2 source checkpoint and complete checkpoint chain, full persisted registration batch, all child projections, and every complete child event chain anchored at its immutable registered snapshot. Resolve the named child to exactly one binding. A fresh command must match that child’s current status accepted by V3-02C3a (`CLAIMED` or `RUNNING`), exact attempt, lease owner, claim token and current lease expiry; the explicit UTC occurrence time must be before both the current lease expiry and hard deadline, and the requested new expiry must strictly extend the current expiry without exceeding the deadline. Apply unchanged V3-02 `RENEW`, then persist exactly one canonical event and one lease-fenced projection CAS for that child before the single commit. Status, attempt, owner, token, started/runtime/output/error facts, siblings, registrations, parent, and checkpoints remain unchanged.

The command carries exactly: `child_job_id`, per-job `idempotency_key`, `expected_attempt_count`, explicit UTC `occurred_at`, current `lease_owner`, current `claim_token`, and requested `lease_until`. It carries no runtime reference, output, error, route/profile override, or scheduler hint. Freshness uses only the explicit command time; the existing V3-02 `recorded_at` event field remains persistence metadata and is not an authority input. The token may be compared in memory and appears only in the existing V3-02 event evidence required by the kernel; it must never enter logs, new persisted fields, errors, or reprs.

Exact replay is read-only and returns the original matching RENEW result only after the genuine source, complete batch/publications, and current complete child chain have been strictly re-proven. A key with different semantics conflicts. For a new key, the current lease must still be live at `occurred_at` and the complete current lease triple must match. Conflicts, stale authority, damaged or incomplete evidence, lock failures, proven rollback, commit uncertainty, and crashes fail closed using fixed redacted outcomes; unknown commit is never retried or inferred. Resolution is a fresh strict read or exact replay only.

## Module and safety boundaries

Allowed:

- one new isolated application module for the redacted RENEW command/receipt and exact named-child entry;
- one private persistence transaction seam for whole-batch/current-chain proof, kernel application, event insert, and fenced CAS;
- only the minimum private `CandidateStore` construction plumbing and lazy-package documentation needed to expose that seam internally;
- hermetic tests, import/scope guards, ADR and factual validation notes.

Forbidden: changes to V3-02 kernels, transition vocabulary, generic `JobRepository`, generic due selection, event codec or schema/migrations; edits to c4c2/c4c3/c4c4/c5c/c6b semantics or public APIs; reclaim, claim, retry, backoff, selection, dispatch, Gateway/C2a/C2b, INTENT, runtime-profile source, Agent/backend/provider invocation, c6b refresh/use, result acceptance/publication, child/parent completion, scheduling/fairness, Prefect, CLI/API/UI/cron; V2/master/`data/`/live DB; strategy, risk, research, approval, execution, trading or production behavior. Do not merge or cherry-pick between `master` and `v3`.

Keep the application and persistence imports lazy and isolated. No new public store accessor. Every test database and publication tree must be under `tmp_path` or an explicit isolated test root. Never inspect or modify `data/` or `data/trader.db`.

If strict current source, full batch/publication, parent/child chain and lease fencing cannot be re-proved atomically without widening the allowed authority, stop and report the exact missing binding; do not ship a partial capability.

## Acceptance matrix

| Case | Required evidence | Result / writes |
|---|---|---|
| Valid named registered child | Genuine c4c2 source; fresh d4c1 policy; exact complete batch; every publication; full parent and child chains; exact current owner/token/attempt/lease; V3-02C3a-valid time window | One unchanged-kernel RENEW, one child event, one CAS, one commit; every other row unchanged |
| Missing, forged, stale, partial, extra, reordered or cross-wired source/batch/publication; absent, duplicate or non-member child | Re-derive and compare the complete canonical batch; prove every publication and binding | Fixed rejection; zero SQL writes |
| Parent/source/checkpoint/binding/sibling/selected child corruption or event-chain/head drift | Strict complete bounded decode and anchored-chain validation | Fixed corruption rejection; zero writes |
| Wrong owner/token/attempt/lease; expired lease; CLAIMED/RUNNING mismatch; invalid UTC/boundary; non-extension or beyond-deadline expiry | Compare against current locked projection; apply unchanged kernel | Fixed rejection/conflict; zero writes |
| Exact command replay, including later valid child advancement | Re-prove genuine source/batch/publications and current complete chain; exact key and semantic fingerprint | Original result; read-only, no event or projection mutation |
| Same key, semantic drift | Same strict proof plus stored fingerprint comparison | Fixed conflict; zero writes |
| Concurrent distinct renewals | `BEGIN IMMEDIATE`, reload current head, exact prior owner/token/attempt/lease CAS | At most serialized valid extensions; loser re-evaluates and fails or applies only against the newly proven lease |
| SQL lock, insert/CAS/commit fault, crash or uncertain outcome | Single transaction; prove rollback when possible | Fixed fail-closed result; uncertain outcome remains unknown; never blind retry |
| Downstream capability observation | Existing c6b head predates renewal event | Stale observation only; no refresh, Gateway, C2a/C2b or Agent call |
| Scope/import/data guard | Fresh-process import checks and isolated roots | No forbidden imports/call graph, generic API or live/V2 DB access |

## Validation and review gate

Claude Code runs the focused child-renewal and predecessor registration/claim/start/chain tests, V3-02 transition/event tests, all-V3 tests, characterization, Ruff, compile/diff and fresh-process scope checks. Because this slice mutates an Agent child lease but adds no Agent behavior, routing, orchestration, or invocation, run the repository-required fixture trace smoke as harness evidence only; do not claim production trajectory proof. All added cases remain nonterminal and no Agent/backend/provider call occurs.

The exact PR head must have Linux `focused-tests`, `v3-characterization`, and `full-suite` all green. Codex independently adversarially reviews that exact immutable head and sends concrete findings back to the same Claude Code implementation session. Repeat until Codex records review PASS. Only then merge this one PR to `v3`, update #143/#181 consumed/unconsumed semantics, fast-forward the clean primary `v3`, and clean the feature branch/worktree without touching `data/`.
