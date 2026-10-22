# V3-04V3d4c5d1 durable Agent dispatch INTENT foundation

- Status: **FROZEN CODEX ADR — implementation authorized within this boundary**
- Date: 2026-10-22
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `25b533f084b0f77b828f09c97a53cfaf3b33c029` (PR #452)
- Prerequisite: c5c read-only STARTED-child `RoutedAgentTask` projection and d5d0 authority characterization
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete file/code implementation and revisions: operator-configured local Claude Code CLI

## Decision

Add an isolated V3 durable, immutable, unique first-dispatch `INTENT` for exactly one genuine currently RUNNING/STARTED registered child and its original c5c task and route. This is a committed authorization record only. It is not a pre-call marker, transport invocation, provider outcome, retry decision, or accepted result. The slice adds no call site and does not call V2b or any Agent/runtime.

Implementation is conditional on a trusted profile evidence source being independently re-readable and validated at the intent transaction boundary, without caller override. If the current interfaces cannot establish that proof there, stop at the smallest read-only proof/contract and report the exact missing trusted binding; do not invent an API override or modify V2b. No partial intent row may be written when any binding is unavailable.

## Write authority and atomic revalidation

The only write entry must accept proof handles/authorized inputs, not a caller-built task, route/profile snapshot, fingerprint, profile override, arbitrary serialized payload, or claimed proof. Inside one transaction against an explicitly isolated V3 store/root, it must re-read and independently prove all of:

1. exactly one current `RUNNING` child projection and genuine c5c source lineage: immutable parent/batch source, complete registration batch, committed publication/source chain, c5b task-binding evidence, exact original task business values and recomputed `task_spec_sha256`;
2. the complete, gapless, immutable child transition chain from registered snapshot through `SCHEDULED → CLAIMED → STARTED`, with the verified event head equal to the current job projection;
3. exact live lease owner, attempt count, claim-token fence, and unexpired lease. Token may be compared in memory to establish the fence but must never be persisted, logged, repr'd, or included in errors; persist only a domain-separated digest if needed for exact fence matching;
4. the single current registered route and its role, route id/fingerprint, full route snapshot, and independent current policy proof;
5. the runtime profile id and authenticated current profile evidence fingerprint/source proof, independently validated against the current route/profile policy.

A persisted intent must be minimal, canonical, immutable, and redacted: deterministic unique key for the exact child attempt/fence; child and task-spec digest; route/profile ids and safe fingerprints; attempt/lease fence digest; event-head id/sequence/fingerprint; source/batch/publication/c5b binding digests; schema/version and creation time. Do not persist raw task inputs, claim tokens, secrets, credentials, prompts, provider payloads, or original sensitive evidence. Use a new isolated V3 schema version only if required and append-only constraints consistent with predecessor evidence.

The transaction must detect concurrent writers so that at most one intent exists for a given child attempt/fence and exactly one semantic intent exists for a child. There is no update/delete path. Any collision, unknown/legacy record, malformed row, failed decode, changed route/profile/task/event head, lease expiry, owner/attempt/token mismatch, incomplete or damaged evidence, or cross-root access fails closed. Never infer missing evidence.

## Replay and unknown local commit result

Exact replay is strictly read-only: re-run the same source and fence proofs, then compare the single stored record byte-for-byte/canonically to the newly derived intended semantics. Return the existing redacted record only if every binding is exact and current; perform no SQL mutation. Any alternate owner, attempt, token fence, task, route/profile, source/head, or stored payload is a conflict/blocker, not a second intent.

If the transaction commit result is unknown (for example connection loss around commit), do not retry blindly. Reopen the same isolated store/root and execute strict read-only exact lookup/revalidation. One exact valid row proves the intent committed. No row means the caller may re-enter the full transactional write path only after proving absence and all current fences again; malformed, duplicate, conflicting, or unreadable state is a hard stop requiring diagnosis. A process restart follows the same rule: committed intent is queryable and immutable; absence is not inferred from cached memory. This does not resolve whether an external call occurred, because this slice never calls one.

## Module and safety boundaries

Keep the new behavior in the V3 application/persistence boundary. Reuse c5c/c5b and V3-02 proof kernels; do not weaken or duplicate their authority. Query APIs are strictly read-only and return fixed redacted summaries. All tests use `tmp_path` or explicit isolated V3 roots; the live V2 `data/` and `data/trader.db` are untouched.

Forbidden in this slice: pre-call marker; `V2b.run`, transport, provider, backend, Gateway/Agent invocation; UNKNOWN/outcome reconciliation; result acceptance/publication; child completion or sequence 5+; parent completion/GREEN; scheduler/due/fairness/lease renewal/reclaim; Product Control, Prefect, UI, CLI, cron; V2/live DB; trading/research/strategy or production behavior changes; master merge or bidirectional merge.

## Acceptance evidence

- Tests establish one eligible child, full independent revalidation, committed immutable INTENT, strict redacted query, exact read-only replay, and unknown-commit/restart readback semantics.
- Fail-closed tests cover alternate owner/attempt/token fence, expired lease, modified event head, changed task digest/route/profile, damaged or duplicate/legacy rows, concurrent writers (one winner), and transaction rollback.
- Zero-call and import/scope guards prove no Agent/V2b/provider/transport/result/publication/child lifecycle or forbidden subsystem invocation/import.
- All test storage is isolated. No test opens V2 `data/` or `data/trader.db`.
- If trusted runtime-profile proof cannot be independently revalidated at the write boundary, no write capability is implemented; provide a minimal read-only proof/contract and report the blocker for a separately authorized slice.
- Run impacted unit/characterization tests and the required fixture smoke under the project Eval policy (harness-only evidence), Ruff and diff checks. Before merge, exact PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` must all be green. Codex reviews the exact PR head adversarially and explicitly records PASS; implementer cannot self-approve.

## Non-goals

No delivery guarantee beyond this immutable first-dispatch intent; no external side effect, safe resend, idempotency, reconciliation, acceptance, publication or completion authority. No production execution, runtime, V2/master, business strategy, risk, research, or trading changes. No V3-10 cutover or issue #229/fairness changes.
