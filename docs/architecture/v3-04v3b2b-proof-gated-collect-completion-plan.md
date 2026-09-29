# V3-04V3b2b proof-gated COLLECT COMPLETED checkpoint append

Status: **Implemented; Codex independent review PASS**

Date: 2026-09-28

Baseline: `a7880660e11c8a78d38bc7fbd5f768885538aaf5` (PR #335 merged to
`v3`; all required self-hosted checks green)

Branch: `codex/v3-04v3b2b-collect-completed`; one PR targeting **v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident context: #142, #226, #255, #260, and #322. Issue #229 remains later
fairness/capacity evidence only.

## 1. Decision and sole authority boundary

V3-04V3b2b owns exactly one new application authority boundary:

> One application-level, one-step service accepts only an exact genuine
> V3-04V3b2a `SidecarPhaseEffectProof` for COLLECT plus the caller's current
> ownership capability. It independently reloads the occurrence, proves that
> the current durable prefix still ends at the exact sequence-5 COLLECT
> `INTENT` bound by the proof, deterministically constructs the sole matching
> sequence-6 COLLECT `COMPLETED` command, and submits at most one call to the
> existing V3-04V1 `append_checkpoint()` atomic boundary.

The service performs no phase effect and does not re-run the proof verifier. It
does not call Agent/Gateway/OpenClaw/backend/transport, finalize the parent,
append FINALIZE intent, loop across phases, retry an append, reconcile #260
global completeness, authorize delivery, or claim semantic GREEN.

Behavior change: **yes (isolated V3 proof-gated COLLECT completion capability
only)**. Production behavior change: **no**. V2 remains production authority
until V3-10.

## 2. Atomic-boundary ruling: reuse V3-04V1 unchanged

No schema, migration, repository API, checkpoint codec, or DomainJob lifecycle
change is required. Existing `append_checkpoint()` already opens one
`BEGIN IMMEDIATE` transaction and strictly re-proves, before a new row commits:

1. the named occurrence registration and immutable parent fingerprint;
2. the complete parent transition chain and current parent projection;
3. the complete checkpoint chain and exact sequence-5 predecessor;
4. the exact next sequence-6 COLLECT `COMPLETED` boundary;
5. the phase intent/completion operation-key equality rule;
6. current `RUNNING` status, exact positive attempt and claim token; and
7. `scheduled_at <= occurred_at < lease_until` and `< deadline_at`.

The application's initial strict read and proof comparison authorize only one
attempt. A concurrent completion, later FINALIZE intent, reclaim, requeue,
terminal transition, lease/deadline crossing, or corruption between read and
append is decided again by the repository transaction. After a failed append
the service may perform at most one strict read to classify durable truth. It
never makes a second append call.

## 3. Existing authorities reused, never replaced

- V3-04V1 remains the only occurrence/checkpoint truth and the only atomic
  checkpoint writer.
- V3-04V3a remains the only continuation projector. The service requires its
  exact prefix-5 COLLECT proof cell before attempting a completion.
- V3-04V3b1 remains the only next-`INTENT` issuance service. This slice cannot
  mint or append any `INTENT`.
- V3-04V3b2a remains the only COLLECT effect-proof minting authority. A proof
  is consumed, never reconstructed from caller mappings or re-minted here.
- V3-03 C2a/C2b and V3-04V2a/V2b remain the receipt/publication/route evidence
  authorities. They are not invoked by this service.

## 4. Genuine-proof handoff and request contract

The public request is one frozen/slotted strict value:

```text
CompleteSidecarCollectRequest
  proof: exact genuine SidecarPhaseEffectProof
  expected_attempt_count: exact positive int
  occurred_at: exact UTC-aware datetime
  claim_token: bounded non-empty exact str, repr=False
```

The proof module gains only the minimum private validation handoff needed by
this sibling application service. It re-runs the exact proof-class,
contract/verifier version, canonical fingerprint/id, private mint-capability,
and collect-phase checks over the supplied value. It creates no proof, source,
receipt, publication, or public alternate constructor. A subclass, direct
construction, copied/wrong capability, mapping, tuple, duck type, fake proof,
wrong verifier identity/version, Gateway outcome, process status, bare
`AgentResult`, or route-only observation cannot pass the handoff.

The caller cannot supply or override occurrence/job/phase/kind/sequence,
predecessor, operation/idempotency key, checkpoint evidence, proof identity,
projection, checkpoint record, completion boolean, retry bit, repository,
clock, backend, path, or IO handle.

## 5. Independent strict current-state proof

The service receives a narrow injected port exposing only:

```text
get(occurrence_id) -> DailyReviewSidecarOccurrence | None
append_checkpoint(command) -> SidecarCheckpointRecord
```

The concrete existing V3 sidecar repository satisfies the port directly. The
service neither reaches into SQLite/private repository internals nor adds a
wrapper truth store.

On every call the service validates the genuine proof, loads the occurrence
using `proof.occurrence_id`, and independently proves all of the following:

- the exact occurrence id and complete parent `JobIdentity`/fingerprint equal
  the proof;
- sequence 5 exists and is the exact COLLECT `INTENT`;
- its checkpoint id/fingerprint, intent idempotency key, operation key, and
  ordered evidence equal the proof;
- the proof is exact contract version 1, collect verifier identity, verifier
  version 1, and exact `SidecarPhase.COLLECT`;
- the current durable prefix is exactly five before a new append attempt;
- the V3-04V3a projection is the prefix-5
  `reconcile_or_prove_current_phase_effect` COLLECT/`COMPLETED` cell; and
- its parent operational status/prerequisite is eligible only when currently
  `RUNNING` with no remaining projection prerequisite.

A proof can remain cryptographically genuine while becoming stale relative to
the current chain. Genuine does not mean current. Prefix, parent ownership,
lease, deadline, and proof binding are separately re-proven.

## 6. Deterministic completion identity and minimal evidence

The caller controls none of the `SidecarCheckpointCommand` semantic fields.
The service derives them from the strict occurrence, exact sequence-5 INTENT,
genuine proof, and ownership request.

V3-04V1 freezes an important invariant: a phase's `COMPLETED.operation_key`
must equal its persisted `INTENT.operation_key`. Therefore this slice must not
invent a new proof-derived command operation key. It deterministically selects
the exact stored COLLECT INTENT operation key; that value is caller-inaccessible
and already binds the occurrence, phase operation, predecessor, and INTENT
evidence.

The completion-specific identity is the tuple of:

- that exact persisted COLLECT operation key;
- one service-minted completion idempotency key; and
- one service-minted minimal checkpoint evidence tuple.

The idempotency key is an opaque prefix plus SHA-256 over domain-separated,
versioned canonical JSON binding at least:

- occurrence id and immutable parent identity/fingerprint;
- exact sequence-5 INTENT checkpoint id/fingerprint, intent idempotency key,
  operation key, occurred time, predecessor id/fingerprint, authorized attempt,
  and ordered INTENT evidence;
- exact proof contract/verifier identity/version, proof id/fingerprint;
- the complete ordered proof receipt/publication fact semantics; and
- target phase COLLECT, kind `COMPLETED`, sequence 6, and exact predecessor.

The minimal checkpoint evidence is exactly one `SidecarEvidenceRef`:

```text
ref    = proof.proof_id
sha256 = proof.proof_fingerprint
```

It contains no raw receipt/publication payload, path, credential, claim token,
or caller observation. The proof fingerprint already content-addresses every
strict proof fact; the idempotency derivation additionally binds the complete
proof semantics. The existing checkpoint semantic fingerprint then binds the
stored operation key, attempt/time authorization, predecessor, and minimal
proof evidence. Distinct domain separators are used for the completion
idempotency identity and every pre-existing proof/checkpoint identity; delimiter
concatenation and `repr` are forbidden.

Reclaim may change attempt/token/time but cannot change the completion
idempotency identity for the same exact INTENT and proof. If an earlier owner
actually committed sequence 6, a later invocation cannot claim that commit as
its own different command semantics; it reports durable advancement unless the
exact originally minted record is proven.

## 7. Typed outcomes and fail-closed errors

The frozen disposition vocabulary is:

```text
SidecarCollectCompletionDisposition
  committed                     # appended or exact repository replay
  proof_or_state_mismatch       # genuine proof does not equal durable binding
  not_at_collect_intent         # current prefix is before sequence 5 / other cell
  already_advanced              # sequence 6+ exists but exact minted row unproven
  running_ownership_required    # scheduled/claimed parent at exact prefix 5
  terminal_parent               # completed/failed/expired parent
  ownership_or_time_fence_rejected
  current_state_changed
```

`committed` deliberately covers both a fresh append and a proven exact replay:
the unchanged repository returns the same record for both and exposes no
insert-versus-replay flag. Claiming which physical transaction inserted it
would invent authority. The result instead proves the one exact minted
completion exists at sequence 6.

The frozen result carries the exact occurrence id, genuine proof, disposition,
the current/original V3-04V3a projection, and a checkpoint exactly for
`committed`. Direct construction re-runs the genuine-proof handoff and verifies
that a committed record is sequence 6 COLLECT `COMPLETED`, belongs to the same
occurrence/parent and exact sequence-5 predecessor, carries the persisted
operation key, service-derived idempotency/evidence identity, and the request's
authorized attempt/time semantics when the service returns it. A foreign
occurrence, phase, record, slot, predecessor, proof, key, or evidence cannot be
attached to a committed result. Every other disposition carries no checkpoint
and must match its projection/state matrix.

Invalid/fake input is a typed fixed-text input/proof rejection before any port
call. Durable corruption, store unavailability/read failure, and unresolved
commit uncertainty remain distinct typed fixed-text failures. In particular:

- occurrence/checkpoint corruption is never normalized or shortened;
- initial read absence/unavailability is never a state mismatch;
- after `SidecarStoreError`, one strict read may return `committed` only if the
  exact originally minted sequence-6 record is proven; otherwise the outcome is
  `commit_unknown`, never a guessed fence rejection or success; and
- if the resolution read itself is unavailable/corrupt, that exact category is
  propagated fail-closed.

No fixed failure or `repr` may include claim tokens, refs, hashes, proof facts,
SQLite text, source exception text, paths, or secret sentinels.

## 8. One-step algorithm

For one request the service performs exactly this bounded flow:

1. validate the exact request and genuine proof through the private proof
   handoff;
2. call `get(proof.occurrence_id)` exactly once and fail closed on absence,
   corruption, or unavailability;
3. prove the exact durable sequence-5 COLLECT INTENT and every proof binding;
4. if the chain already contains sequence 6 or later, inspect only the original
   sequence-6 slot: return `committed` only if it reconstructs the exact minted
   completion for this request; otherwise return `already_advanced` or
   `proof_or_state_mismatch` as dictated by the exact durable facts;
5. for prefix before 5 or a non-COLLECT intent cell, return
   `not_at_collect_intent`; for a genuine-proof/durable-binding disagreement,
   return `proof_or_state_mismatch`;
6. for exact prefix 5, map scheduled/claimed to
   `running_ownership_required` and terminal status to `terminal_parent` with
   zero appends;
7. only for exact prefix 5 plus current RUNNING/no-prerequisite projection,
   derive the command operation/idempotency/evidence/predecessor fields and
   call `append_checkpoint()` exactly once;
8. prove a returned record is the exact minted sequence-6 completion and return
   `committed`;
9. after rejection/conflict/store uncertainty, perform at most one strict
   `get()` and inspect the exact original sequence-6 slot even if sequence 7 was
   appended later; return the proven typed outcome or fixed failure.

There is no loop, recursion, sleep, backoff, automatic retry, reclaim, renew,
start, requeue, next-phase iteration, parent completion, or FINALIZE issuance.

## 9. TOCTOU, concurrency, reclaim, and boundary rulings

- Two connections/threads may both read prefix 5; V3-04V1 serialization and
  unique chain edges allow at most one sequence-6 fact. Equal commands resolve
  to the same proven record; different semantics leave one winner and one
  advanced/current-state outcome.
- A reclaim after proof minting does not invalidate the proof itself. The new
  RUNNING owner may complete the same exact INTENT using its new attempt/token
  and time while the deterministic completion identity remains proof-bound.
- An old token/attempt after reclaim, requeue, or new start cannot append.
- Equality at `lease_until` or `deadline_at` rejects. There is no grace window.
- A scheduled/claimed/terminal transition between read and append is re-proven
  atomically and reported from one strict post-failure read.
- Commit uncertainty is resolved only from the exact originally selected
  sequence-6 slot and the complete minted semantics. A later sequence-7 row
  cannot hide a committed sequence-6 record, and phase/kind equality alone can
  never prove success.

## 10. Allowed implementation surface

- one application service module under `trader/application/`;
- the minimum private genuine-proof validation handoff in
  `sidecar_collect_effect_proof.py`, with no new public proof constructor;
- additive public request/result/disposition/typed-failure/port/service exports
  from `trader.application`;
- reuse of existing public V3 sidecar/projection/proof contracts and persistence
  errors;
- one focused hermetic adversarial test module plus narrow existing import/API
  guard updates required to recognize the own-package module;
- this ADR and later status/semantic-accounting updates.

The new module may import only the standard library, existing public pure
`trader.jobs` contracts/projector, the genuine proof value/private validator,
and the public persistence error taxonomy. It must not import the concrete
repository, SQLite/store schema, Agent/Gateway/backend/route, filesystem,
network, subprocess, environment/config, runtime/Prefect, scheduler, Product
Control transport, V2, strategy, risk, approval, execution, CLI, Web, prompt,
cron, fairness, or capacity modules.

## 11. Explicitly forbidden surface

This PR must not:

- run or call COLLECT or any other phase effect, proof source, Agent, Gateway,
  OpenClaw, backend, transport, provider, runtime, scheduler, or delivery path;
- re-mint or re-verify the external publication facts behind an already genuine
  proof;
- append PREPARE/SPAWN/FINALIZE `COMPLETED`, append any `INTENT`, or add their
  missing manifests/proof prerequisites;
- implement #260 expected judge/spawn/source/artifact/delivery completeness,
  source-set sufficiency, semantic GREEN/DEGRADED, or baseline advancement;
- finalize/transition the parent DomainJob, append FINALIZE intent, or loop to a
  next phase;
- add delivery manifest/gate/publisher, Prefect/runtime composition, scheduler,
  reclaim/retry/fairness/capacity policy, #229, Product Control, CLI/Web/HTTP,
  prompt/cron/config, or production composition;
- change schema, migration, repository semantics, checkpoint codec, DomainJob
  lifecycle, V2, production `data/`/`data/trader.db`, provider/network/
  credential behavior, strategy, research regime, Gold/Silver, judge threshold,
  risk, approval, trading, or live execution semantics;
- refactor adjacent code.

## 12. Acceptance and adversarial matrix

1. One valid genuine current proof under exact RUNNING ownership appends the
   unique sequence-6 COLLECT `COMPLETED` record and nothing else.
2. Fake/direct/subclass/mapping/tuple/duck proofs, copied/wrong mint capability,
   wrong verifier identity/version, Gateway/process/bare-result/route-only
   observations reject before any port call.
3. Wrong occurrence/job identity/parent fingerprint, intent id/fingerprint,
   phase/kind/sequence, operation/idempotency key, ordered evidence, proof id/
   fingerprint, or proof fact semantics cannot complete.
4. Prefixes 0..4 and non-COLLECT cells return `not_at_collect_intent`; proof
   binding drift returns `proof_or_state_mismatch`; prefix 6+ returns
   `already_advanced` unless the exact service-minted slot-6 record proves
   `committed`.
5. Repeated calls, repository exact replay, and commit uncertainty return only
   the one exact committed record and never duplicate sequence 6.
6. Two-connection/thread races with equal and conflicting requests leave at
   most one valid sequence-6 record, no gap, and no second append attempt per
   invocation.
7. Old token, stale attempt, reclaim/requeue/start, scheduled/claimed/terminal
   parent, final authorized RUNNING attempt, lease equality/expiry, deadline
   equality/expiry, and after-read TOCTOU transitions preserve existing fences.
8. Unknown commit resolution proves the exact original slot even after another
   owner appended sequence 7; a foreign sequence-6 completion plus sequence 7
   is never guessed successful from phase/kind.
9. Corrupt/conflicting occurrence registration, parent event chain, checkpoint
   chain, predecessor, replay key, proof binding, and returned record fail
   closed; unavailable versus corrupt versus unresolved-unknown remain distinct.
10. Completion key/evidence derivation is deterministic, canonical,
    domain-separated, exact-INTENT/proof/fact-bound, stable across reclaim, and
    distinct across occurrences/proofs; caller override is impossible.
11. Fixed failures and all public `repr` values are secret-safe. Result direct
    construction cannot attach a foreign occurrence/phase/record/proof or forge
    a committed disposition.
12. API/import/AST guards prove no phase effect, proof source, Agent/IO/V2,
    #260/delivery, parent-finalization, next-intent, loop/retry, Product Control,
    Prefect/runtime, strategy/risk/approval/execution, or production authority.
13. Existing V3 DomainJob, V3-04V1 repository/checkpoint, V3-04V3a projector,
    V3-04V3b1 issuance, V3-04V3b2a proof, Agent/Gateway/C2a/C2b/routing,
    Product Control, packaging, and characterization contracts remain unchanged.
14. Run targeted completion tests; affected sidecar/jobs/application/C2a/C2b/
    Agent tests; all V3 tests; packaging; characterization; full suite;
    changed-file Ruff; `git diff --check`; and fixture-only Agent smoke. Smoke
    proves harness wiring only and is not production trajectory proof.
15. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic and use only exact in-memory values or explicit temporary
isolated V3 stores. They never read, move, rename, replace, or mutate production
`data/` or `data/trader.db`, and contact no real provider/runtime/network/
credential/production artifact.

## 13. Compatibility, observation, and rollback

This is an additive pre-cutover application API over unchanged V3-04V1 and
V3-04V3b2a contracts. It changes no existing row/wire format, schema, migration,
repository transaction, DomainJob transition, Agent/publication contract, V2
composition, or production behavior. Rollback is code revert only; any isolated
test/rehearsal sequence-6 row remains a valid V3-04V1 fact and needs no data
rollback.

Local and CI evidence is hermetic contract evidence. Fixture-only Agent smoke
proves only Eval Harness wiring. This PR makes no production trajectory,
publication-root, global-completeness, or sidecar-run observation claim.

## 14. Semantic-port accounting

- **V3-04V1:** reused unchanged as the sole atomic append and durable chain
  authority.
- **V3-04V3a/L-015:** reused as the current-state interpretation; parent
  operational state, proof, checkpoint append, global completeness, semantic
  health, and delivery remain separate facts.
- **V3-04V3b1:** unchanged; no new INTENT authority is added.
- **V3-04V3b2a:** consumed only as the genuine/current proof capability gating
  one COLLECT completion append. The proof's narrow meaning is not widened.
- **V3-03 C2a/C2b and V3-04V2a/V2b:** reused as transitive proof facts, never
  invoked or reinterpreted.
- **#142/#226/#255/#322 / L-001:** consumed only for one durable proof-gated
  COLLECT completion step with strict restart/race/uncertainty resolution.
- **L-012/L-013:** absence, mismatch, corruption, unavailable state, and
  unresolved unknown outcome remain distinct fail-closed categories.
- **#260:** explicitly **not consumed**. The proof/completion covers only the
  receipt outputs already named by the immutable COLLECT INTENT; it proves no
  globally expected set, source sufficiency, artifact/delivery completeness,
  or run GREEN/DEGRADED.
- **#229:** explicitly **not consumed**. No fairness, capacity, queue, admission,
  rotation, retry, or scheduling policy is added.
- **Prepare/spawn/finalize proof/completion, phase execution, parent
  finalization, delivery, Prefect/Product Control, production composition, and
  V3-10 cutover:** all remain unimplemented.
- **Research Regime Promotion Gate:** unchanged. No production route, prompt,
  model, evaluator, research input, threshold, or forward cohort is activated.

## 15. Implementation and independent review gate

Codex owns this contract, module/safety boundary, acceptance criteria, and final
review decision. Local Claude Code, using the operator-configured model,
performs every concrete implementation/code/test/export edit strictly within
this frozen contract and returns only a concise summary, changed-file list, and
test conclusions rather than complete files or logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must
state exactly:

```text
Behavior change: yes (isolated V3 proof-gated COLLECT completion capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted checks
are green may Codex update #143/#181, merge the one PR to `v3`, and clean the
feature branch/worktree.

## 16. Implementation and review record

Implementation commit `9107c270601af3302b3f0a303d9047d2a3bd0bdd` was produced
by local Claude Code under this frozen Codex-owned contract. Codex's
adversarial review ran three rounds before this record was written:

1. The first round found a committed-result forgery gap — a caller could
   replace a valid record's idempotency key with any other well-shaped
   completion-prefixed key (the record value class does not re-derive the
   persistence fingerprint/id) and directly construct a committed result, and
   zero-write results did not universally bind the proof's occurrence id —
   plus a request invariant gap: the request validated only the exact proof
   type instead of genuine proofness. Corrections: direct construction now
   requires the module-private committed-result capability bound to the
   complete result semantics (the exact minted completion identity, not just
   its shape), every disposition binds the proof's exact occurrence id, and
   request construction re-runs the private genuine-proof handoff, with the
   service re-validating at entry as defense in depth.
2. The second round found that the private genuine-proof handoff could leak
   raw `TypeError`/`AttributeError` from reflectively tampered malformed
   fields, and that equal-valued subclasses of nested proof fields could
   preserve the canonical digest and mint binding while skipping the exact
   value-shape invariants. Correction: the handoff re-runs the proof value
   source of truth (the proof class's own construction invariants, including
   the canonical fingerprint/proof-id derivations and the exact private mint
   binding) and normalizes every failure to the one typed fixed-secret-safe
   rejection; no public constructor validation taxonomy changed.
3. The third round found one protocol classification edge: after a
   `SidecarStoreError`, a successful resolution read returning `None` was
   classified as the ordinary absence rejection instead of the unresolved
   commit outcome. Correction: only the unknown-outcome resolution path now
   classifies a successful `None` read as `SidecarCollectCommitUnknown`;
   initial-read absence and proved-no-write rejection/conflict resolution
   behavior are unchanged.

Codex independently reviewed the corrected implementation and records
**REVIEW PASS**. The exact implementation head preserves the approved
boundary: one application-level, one-step proof-gated sequence-6 COLLECT
`COMPLETED` append only, authorized solely by an exact genuine current
sequence-5 COLLECT INTENT proof plus current running ownership, through the
unchanged V3-04V1 atomic boundary with at most one append call, one
post-failure strict read, typed distinct mismatch/not-at-collect/advanced/
ownership/terminal/fence/changed/commit-unknown outcomes, and the exact
original slot proven under commit uncertainty even after a later sequence-7
row. No INTENT append, phase effect, external publication re-verification,
parent finalization, next-phase iteration, retry/reclaim policy, or broader
authority was added. The semantic accounting and explicit exclusions of
section 14 stand unchanged: #260 and #229 are not consumed;
prepare/spawn/finalize proof and completion, phase execution, parent
finalization, delivery, Prefect/Product Control composition, and the V3-10
production cutover all remain unimplemented, and V2 remains production
authority.

Local validation on that implementation head:

- focused completion tests: 75 passed;
- affected sidecar/proof/issuance/C2a/C2b/Agent/routing/application/
  packaging suite: 3,438 passed, 10 skipped;
- Windows-compatible characterization: 15 passed, 6,478 deselected (after
  excluding the four pre-existing Linux-only `fcntl` collection modules);
- fixture-only Agent smoke: 5/5 passed (harness wiring only, not a
  production trajectory proof);
- changed-file Ruff and `git diff --check`: passed;
- CI-focused local run: 466 passed, 2 failed solely on Windows
  path-separator assertions; those exact two failures reproduce on the
  unmodified baseline `a7880660e11c8a78d38bc7fbd5f768885538aaf5`.

Merge remains contingent on the exact PR-head self-hosted
`v3-characterization`, `focused-tests`, and `full-suite` checks all
succeeding. No CI run or merge is claimed by this record.
