# V3-04V3d4c6b genuine STARTED-child binding capability foundation

- Status: **FROZEN CODEX ADR — read-only capability mint only**
- Date: 2026-10-22
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `8cdda9546861ef86581bd573a7504e35f1bcc32d` (PR #455); one independent PR, no `master`/V2 merge
- Prerequisites: c5b task-binding evidence; c5c STARTED-child routed task projection; d4c4 exact child START; d5d0 characterization; d5d1 dispatch-intent foundation; d5d2 runtime-profile trust decision; c6a accepted-output association stop
- Plan, proof boundary, acceptance, and independent review: Codex
- Concrete code/tests and revisions: operator-configured local Claude Code CLI, strictly within this ADR

## Decision

Add one isolated, read-only application capability mint that calls the unchanged c5c projection with its genuine source inputs, receives exactly one inert V2a `RoutedAgentTask`, and issues one module-private child-binding capability only after c5c has re-proved the complete source/batch/publication/c5b/task/route lineage and the anchored `SCHEDULED → CLAIMED → STARTED` child chain.

The capability immutably binds the exact child id; original task id/type/subject and task-spec digest; V2a route role/id/fingerprint; a domain-separated source/batch proof fingerprint; and a mint-time event-head observation (event count plus fingerprint of the exact verified final event record and its resulting head snapshot). The event-head fingerprint is emitted by the existing read-only child-chain proof from the already decoded, kernel-validated event chain; it covers the event schema/job identity, sequence, per-event idempotency key, semantic fingerprint, recorded time, and canonical resulting head snapshot digest, and is not synthesized from caller fields. The source/batch fingerprint is derived inside c5c from its verified manifest/evidence identities and fingerprints, the complete batch's committed child-input publication identities/ref/hash bindings, and the selected registration/task-binding identity and route. It is an audit binding over c5c's verified observations, not a self-authenticating proof. Authenticity comes only from the private mint path after the existing c5c proof succeeds.

The capability and returned value use fixed redacted representations. Supported public construction, dataclass replacement, copying, deep-copying, and serialization cannot create an equivalent capability. As with the existing V2a/c5b/c5c capabilities, this is a supported-Python-API boundary, not protection against reflection or `object.__setattr__`.

The capability records an observation from one completed c5c read. The child, lease, or event head can change immediately after minting. The capability is not a current authorization, dispatch credential, C2a/Gateway call credential, result-acceptance proof, or receipt/publication association. This PR provides no capability consumer, validator, persistence, external call, or acceptance path. Any separately authorized future consumer must independently re-read and re-prove all required source, child, lease, and event-head facts at its own boundary/transaction and compare the exact capability binding; it may not treat this old value as current authority.

This foundation does not satisfy the c6a missing trusted bridge through Gateway success into C2a acceptance, does not implement durable INTENT, and does not choose, depend on, or bypass the d5d2 runtime-profile trust anchor. d5d1 remains blocked pending the owner trust-source decision.

## Proof and API contract

The one public mint entry accepts only the same proof inputs c5c requires: an already-open isolated V3 `CandidateStore`, the explicit initialized private child-input root, the exact genuine c4c2 completion, its exact durable parent `DomainJob`, the exact current d4c1 policy result, and one bounded exact child id. It accepts no caller-supplied `AgentTask`, `RoutedAgentTask`, capability fields, receipt mapping, task/route identity, task content, source/batch digest, event head, route snapshot, policy, backend, runtime, or caller-selected proof result.

It delegates the complete proof and task construction to c5c exactly once. c5c remains the only routing policy/factory. The capability is minted from the exact successful c5c result and a verified event-head fingerprint carried out of the same child-chain proof view. No task-content copy, public projection constructor, caller-provided child→receipt mapping, digest self-consistency, or second route table can mint it.

The source/batch fingerprint binds the verified PREPARE manifest/evidence lineage, complete canonical registered batch and durable publication evidence, selected c5b task binding, and exact selected child/route identity using domain-separated canonical hashing. It is an opaque comparison value only; it must never be described as authentication by itself. Raw source values, refs, claim/lease tokens, paths, payloads, SQL, hashes, and exception text stay out of `repr` and fixed errors.

## Minimum event-head proof extension

The current d3c3/c5c observation exposes only the child status, attempt count, lease pair, and transition-event count. That is not an event-head binding. Add one read-only `event_head_fingerprint` scalar to the child-chain observation, computed inside the existing chain-proof module from the verified last event record's schema/job identity, sequence, idempotency key, semantic fingerprint, recording time, and canonical resulting `DomainJob` head digest. For a valid empty chain, use an explicit domain-separated initial-snapshot head form; c5c itself still requires at least the two STARTED events. Re-run the existing strict chain validation before returning the fingerprint. No schema, event codec, writer, transaction, or transition semantics change.

The c5c projection result also carries one read-only source/batch proof fingerprint derived inside the c5c module only after its complete proofs succeed. Its inputs are the verified c5b manifest/evidence IDs and fingerprints, the complete registered batch's per-unit child-input publication IDs/refs/content digests, and the selected registration/task-binding/route identity. The capability module binds that returned value; it must not relabel a digest over only child/task/route observations as a source/batch proof fingerprint.

If this field cannot be derived from the verified scene without weakening or duplicating an existing proof contract, stop and report the smallest missing read-only seam. Do not substitute an event count or a hash of caller-supplied task values.

## Module and safety boundaries

Allowed:

- one narrow V3 application module containing the private capability and its read-only mint entry;
- the minimal additive event-head observation on the existing child-chain proof result and c5c projection result;
- focused hermetic tests, fresh-process lazy-import and module-scope guards, and factual review notes;
- this ADR.

Forbidden: any public capability constructor/factory or export; any capability consumer/authorization/verification API; receipt/publication/child→receipt mapping; C2a accept or C2b publish; schema/migration, persistence writes, scheduler/fairness, lease/retry, child completion, parent sequence/finish, Product Control/Prefect/UI/CLI/cron; Gateway, V2b, Agent, backend, provider, transport, or runtime invocation; runtime-profile trust source or durable INTENT; V2/master, live DB, `data/`, strategy/risk/research/trading/production behavior; any second routing strategy or changes to predecessor proof meaning.

All filesystem and database scenes use only `tmp_path` and the established fake c5c harness. Never inspect, copy, move, rename, replace, or mutate live `data/` or `data/trader.db`. No test creates a receipt/publication, performs an external call, or completes a child. A temporary child projection may only be mutated into a fail-closed inconsistent fixture to show that a fresh c5c mint rejects.

## Acceptance criteria

1. Both Judge A and Judge B yield one capability bound to their exact genuine child/task/route and one inert c5c `RoutedAgentTask`; there is no duplicate route policy.
2. A forged/caller-constructed c5c result, copied task content, copied capability fields, altered source/batch evidence, mismatched child/task/route, duplicate/ambiguous child, stale or corrupt event head, and a changed child head fail closed or cannot create a supported-API equivalent capability.
3. The capability records the exact mint-time event-head observation. Re-mint after a changed/corrupt head either produces a distinct observation after full proof or rejects. No code path treats an already minted value as current authorization; there is no consume/authorize surface.
4. Fixed redacted `repr`/errors; capability construction/copy/serialization fences; exact import/public surface; `trader.application` remains lazy; no runtime, scheduler, Gateway, Agent, Product Control, V2, CLI/UI, strategy/risk/trading imports or call sites.
5. Zero writes and zero Agent/Gateway/V2b/provider/transport/C2a accept/C2b publish calls; no receipt, publication, result, child completion, or live data access.
6. All added/changed scenes remain non-terminal: no new test completes or fails a child; use a kernel-valid lease renewal to demonstrate a changed RUNNING head. Run focused capability/c5c/c5b/child-chain tests, relevant run-polymarket-daily fixture smoke (harness wiring evidence only), V3 and packaging tests, characterization, Ruff and diff checks. Fixture smoke is not real trajectory evidence.
7. Exact PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` checks are green; Codex adversarial exact-head review explicitly records PASS. Only then merge this independent PR to `v3`, update #143/#181 semantic ledger/handoff, fast-forward the clean primary v3 checkout, and clean the feature worktree. No `master`/V2 merge.

## Non-goals

No trusted runtime-profile source choice; no durable INTENT; no Gateway bridge or acceptance association; no receipt/publication lookup; no output judgement; no scheduler, runtime, or production vertical wiring; no V3-10 cutover and no issue #229/fairness change.
