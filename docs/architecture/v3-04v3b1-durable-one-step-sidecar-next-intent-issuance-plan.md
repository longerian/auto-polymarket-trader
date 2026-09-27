# V3-04V3b1 durable one-step sidecar next-intent issuance

Status: **Codex-owned implementation contract / ADR; approved for implementation**

Date: 2026-09-27

Baseline: `d9fdafc362ce18bec313eedc984206aac497509a` (PR #330 merged to
`v3`; all required self-hosted checks green)

Codex implementation review record (2026-09-27): **PASS** at reviewed
implementation head `086fade9`. The first implementation was rejected on two
blocking findings: commit-uncertainty resolution inspected only a one-row
advance and could miss its proven intent after a later completion, and the
result DTO lacked occurrence identity so direct construction could attach a
same-boundary record from another occurrence. Codex amended the output contract
with the minimal explicit occurrence binding in `b3393896`; Claude Code fixed
both findings in `086fade9` and added adversarial tests across all four even
prefixes plus the cross-occurrence forgery. Codex independently reviewed the
exact implementation diff and reproduced: focused issuance 113 passed; all V3
3905 passed / 10 skipped; packaging 7 passed; Windows-compatible
characterization 15 passed; fixture-only Agent smoke 5/5; changed-file Ruff and
diff check clean. The Windows full suite reached 6343 passed / 15 skipped with
16 pre-existing platform-only failures (`fcntl`, path separators/temp-path
spelling, and CRLF-derived hashes), none in this PR's modules; the required
self-hosted Linux checks remain the merge authority. Fixture smoke is harness
evidence only, not production trajectory proof.

Branch: `codex/v3-04v3b1-sidecar-intent-issuance`; one PR targeting
**v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident fixtures: #142, #226, #255, and #322. Issue #260 remains a later
out-of-band completeness authority. Issue #229 remains later fairness/capacity
evidence only.

## 1. Decision and sole authority boundary

V3-04V3b1 owns exactly one new application authority boundary:

> One application-level service issues at most one durable, exact-next
> **INTENT** checkpoint for one strictly reconstructed daily-review sidecar
> occurrence. It may construct and submit that append only when the reviewed
> V3-04V3a projector says `append_exact_next_phase_intent` and the existing
> V3-04V1 repository transaction independently re-proves the current parent
> RUNNING ownership, attempt, claim token, lease/deadline window, occurrence,
> chain head, and exact next boundary at the persistence boundary.

The service never executes a phase and never appends a `COMPLETED` checkpoint.
Each invocation performs zero or one call to the repository append operation;
it never loops across phases or retries an append.

Behavior change: **yes (isolated V3 sidecar intent issuance capability only)**.
Production behavior change: **no**. V2 remains production authority until
V3-10.

## 2. Atomic-boundary ruling: reuse V3-04V1, add no second truth

No schema, migration, repository mutation API, or coordinator transaction is
needed. The existing V3-04V1 `append_checkpoint()` operation already opens one
`BEGIN IMMEDIATE` transaction and, before any insert:

1. reloads the named occurrence registration;
2. strictly reconstructs the complete parent `DomainJob` event chain and
   current projection;
3. strictly reconstructs the complete checkpoint chain;
4. proves the requested boundary is the exact next fixed boundary and binds
   the current predecessor;
5. proves the parent is currently `RUNNING`, the positive attempt count and
   secret claim token match, and `scheduled_at <= occurred_at < lease_until`
   and `< deadline_at`; and
6. inserts and commits exactly one checkpoint row, or returns no new record.

That transaction is the sole write-time authority. The application service's
initial `get()` plus V3-04V3a projection is an authorization-to-attempt step,
not a durable decision. A concurrent append, reclaim, requeue, terminal
transition, lease/deadline boundary, chain change, or corruption between the
projection and append is rejected by the existing transaction. The service may
then perform one read-only reconstruction to report the current typed outcome;
it must never issue a second append in the same invocation.

The implementation must inject a narrow port exposing only the existing strict
`get(occurrence_id)` and `append_checkpoint(command)` semantics. The concrete
isolated V3 sidecar repository satisfies that port without a wrapper store,
shadow ledger, transaction callback, or duplicate decoder. The service must not
reach into a SQLite connection or private repository internals.

## 3. Public request contract

The public request is one frozen/slotted strict value. Final Python names may
vary only for ordinary repository naming consistency; semantics may not.

```text
IssueSidecarNextIntentRequest
  occurrence_id: bounded non-empty exact str
  expected_attempt_count: exact positive int
  occurred_at: exact UTC-aware datetime
  claim_token: bounded non-empty exact str, repr=False
  evidence: exact non-empty tuple[SidecarEvidenceRef, ...]
```

The caller supplies only current ownership capability/evidence and the opaque
input evidence to bind into the intent. It cannot supply:

- phase, checkpoint kind, sequence, predecessor, progress, continuation action,
  idempotency key, operation key, or repository result;
- a completion boolean, retry/respawn bit, semantic-health claim, expected
  spawn count, actual transcript/artifact count, `GatewayOutcome`, route proof,
  accepted Agent result, delivery result, or any phase-effect proof;
- a `DomainJob`, occurrence snapshot, projector output, repository/connection,
  clock override, backend, runtime, command, shell, filesystem path, or network
  handle.

The service receives its port at construction and invokes the reviewed projector
directly on the exact `DailyReviewSidecarOccurrence` returned by the port.
Subclass, duck-type, mapping, coerced enum/int/time, and secret-bearing malformed
inputs fail with fixed text and suppressed value-bearing chains.

## 4. Minted intent identity

Only the service mints the intent's `operation_key` and `idempotency_key`. Both
are bounded opaque values derived with SHA-256 over domain-separated,
versioned canonical JSON; delimiter concatenation is forbidden.

The derivation binds at least:

- occurrence id and immutable parent-job identity/fingerprint;
- projector-selected exact target phase and `INTENT` kind;
- the current checkpoint count and current predecessor id/fingerprint, including
  an explicit null anchor for prefix zero; and
- the complete ordered evidence refs and hashes.

The operation identity deliberately excludes owner, claim token, attempt,
lease, deadline, and `occurred_at`: reclaim must not silently mint a different
phase operation for the same durable prefix and evidence. The append command
still carries the current attempt, claim token, and occurrence time, and the
repository's existing checkpoint semantic fingerprint continues to bind those
write-time authorization facts.

The two derived keys must use distinct domain separators. No secret or raw
evidence content appears in either key, `repr`, exception, or outcome.

## 5. Typed result contract

The result is one frozen/slotted strict value with a closed disposition enum.
It exposes the current V3-04V3a projection and, only for a proven committed
append, the exact `SidecarCheckpointRecord`.

```text
SidecarIntentIssuanceDisposition
  appended
  reconciliation_required
  chain_complete
  running_ownership_required
  terminal_incomplete
  current_state_changed
  ownership_or_time_fence_rejected

SidecarIntentIssuanceResult
  occurrence_id: bounded non-empty exact str
  disposition
  projection
  checkpoint: SidecarCheckpointRecord | None
```

The record is present exactly for `appended`. All other dispositions are
zero-write outcomes and carry no checkpoint. Direct construction must validate
this relationship and the relevant projector action/prerequisite matrix; a
caller cannot forge an appended result, downgrade reconciliation into issuance,
or attach a record from another occurrence/phase/kind. `occurrence_id` is the
result's explicit identity binding: for `appended`, the record must carry that
exact occurrence id; the service always copies it from the strict request and
the strictly reconstructed occurrence. This additive identity field corrects
an otherwise impossible validation gap because the reused V3-04V3a projection
intentionally contains no occurrence identity.

Mapping before any append:

| Projected state | Disposition | Append calls |
|---|---|---:|
| even prefix 0/2/4/6, parent `RUNNING`, action `append_exact_next_phase_intent` | attempt the one append | at most 1 |
| intent-only prefix 1/3/5/7 | `reconciliation_required` | 0 |
| prefix 8 | `chain_complete` | 0 |
| even incomplete prefix with `SCHEDULED`/`CLAIMED` | `running_ownership_required` | 0 |
| even incomplete prefix with terminal parent | `terminal_incomplete` | 0 |

If the repository rejects/conflicts because durable facts changed after the
projection, the service performs one strict read-only reconstruction and
projects again:

- a now intent-only prefix returns `reconciliation_required`;
- a now complete chain returns `chain_complete`;
- a now non-running or terminal parent returns the corresponding typed outcome;
- an unchanged append-eligible prefix means the supplied attempt/token or time
  fence is stale/expired and returns `ownership_or_time_fence_rejected`;
- another valid but different current prefix/status combination returns
  `current_state_changed`.

Corruption, unavailable store, unknown commit outcome that cannot be resolved by
the one strict read, or an absent occurrence remains a typed fixed-text failure;
it is never converted to absence, success, or a shorter prefix. Exact durable
facts win over exception classification when the post-failure read proves that
the service's minted intent committed; in that case the service may return the
exact committed record as `appended`, even if later durable checkpoints were
appended before the resolution read. Resolution therefore inspects the exact
next slot selected by the original projection whenever the current chain has
advanced by one or more rows; it does not require the minted intent to remain
the chain head. It must compare the complete minted identity/semantics available
in the record and never infer success merely from the phase/kind slot being
occupied.

## 6. One-step algorithm

For one request, the service performs exactly this bounded flow:

1. strict request validation;
2. `get(occurrence_id)` and fail closed on absence/corruption/unavailability;
3. call the V3-04V3a projector on that exact reconstructed occurrence;
4. for reconciliation, complete-chain, missing-ownership, or terminal outcomes,
   return the exact typed zero-write result;
5. only for `append_exact_next_phase_intent` with no prerequisite, derive the
   exact phase, predecessor, evidence-bound operation/idempotency keys and build
   one `SidecarCheckpointCommand` with kind `INTENT`;
6. call `append_checkpoint()` exactly once;
7. on committed return, prove the record matches the minted request and return
   `appended`;
8. on a typed rejection/conflict or unknown store outcome, perform at most one
   strict `get()` plus projector call to resolve current durable state, then
   return a typed outcome or propagate a fixed-text typed failure.

There is no loop, sleep, backoff, automatic reclaim/renew/start/requeue, parent
finalization, next-phase iteration, or recursive service call.

## 7. Intent-only and completed-boundary rulings

Prefixes 1/3/5/7 are immutable safety boundaries for this slice. They always
return `reconciliation_required`, across every parent status. They perform zero
append calls and zero Agent/backend/runtime/transport calls. An intent is never
interpreted as permission to rerun, respawn, recollect, refinalize, retry, or
construct a completion row.

This service has no API that can append `COMPLETED`. Completion requires future
V3-04V3b2 external-effect proof/reconciliation with its own separately reviewed
authority contract. Caller booleans, self-reports, route/Gateway acceptance,
process exit, and transport success cannot cross that boundary.

## 8. Prefix 8, parent status, reclaim, and TOCTOU rulings

- Prefix 8 never appends. It returns `chain_complete` regardless of parent
  status and preserves the projector's separate operational facts. It does not
  finalize the parent or claim semantic GREEN.
- `SCHEDULED` and `CLAIMED` never append. The service does not acquire/start
  ownership.
- `COMPLETED`, `FAILED`, and `EXPIRED` never append, including contradictory
  terminal-incomplete occurrences.
- An old token or attempt after reclaim cannot append. The repository transaction
  re-proves current ownership; the post-rejection read reports typed current
  state without retry.
- Equality at lease expiry and equality at the hard deadline reject. No grace,
  time coercion, renewal, or caller clock is introduced.
- If another connection appends or advances the parent between projection and
  append, the old predecessor/attempt/token/status facts fail at the existing
  atomic boundary. At most one intent row can win.

## 9. Allowed implementation surface

- one application service module under `trader/application/`;
- additive public request/result/disposition/port/service exports from
  `trader.application`;
- reuse of existing public V3 jobs/checkpoint/projector contracts and existing
  persistence errors;
- one focused hermetic test module and test-only helpers/fixtures;
- this ADR plus status/accounting updates after review.

The application module may import the standard library, existing pure
`trader.jobs` contracts/projector, and the public persistence error taxonomy.
It must not import the private repository implementation, SQLite, store schema,
Agent/Gateway/backend/route modules, filesystem, network, subprocess,
environment/config, runtime/Prefect, scheduler, Product Control transport,
V2, strategy, risk, approval, execution, CLI, Web, prompt, cron, fairness, or
capacity modules.

## 10. Explicitly forbidden surface

This PR must not:

- implement prepare/spawn/collect/finalize ports or any phase effect;
- call Agent Gateway, OpenClaw, a backend/profile/transport, provider, network,
  filesystem, shell, runtime, scheduler, or delivery surface;
- construct or append `COMPLETED`, accept completion proof, or treat
  `GatewayOutcome`/route acceptance as completion;
- implement #260 expected-vs-actual completeness, semantic GREEN/DEGRADED
  health, manifest/gate/publisher, or baseline advancement;
- implement Prefect, Product Control, CLI/Web/HTTP, prompt/cron/config, production
  composition, fairness/capacity, retry policy, or #229;
- change schema, migration, repository transaction semantics, checkpoint codec,
  DomainJob lifecycle, V2, production DB/data, strategy, research/eval regime,
  judge threshold, risk, approval, trading, or live execution;
- read, move, rename, replace, or mutate `data/` or `data/trader.db`.

## 11. Acceptance and adversarial matrix

1. Prefixes 0/2/4/6 under valid current RUNNING ownership mint and append exactly
   one unique next-phase `INTENT`, with the exact phase/kind/predecessor and no
   second append.
2. Prefixes 1/3/5/7 return typed reconciliation required with zero writes and
   zero external calls for all parent statuses.
3. Prefix 8 returns typed chain complete with zero writes for every parent
   status; no parent finalization or semantic success is claimed.
4. Every parent status is covered: only RUNNING plus an even incomplete prefix
   may attempt append; scheduled/claimed require ownership and terminal parents
   fail closed.
5. Repeated calls after success are typed idempotent/current-state
   reconciliation outcomes and never duplicate the intent. Exact store replay
   and commit-uncertainty resolution return only a proven exact record.
6. Genuine two-connection and threaded races prove at most one row commits, the
   loser performs no second append, and no gap/duplicate/wrong intent appears.
7. Old claim token, stale attempt, reclaim, requeue, terminal transition, lease
   equality/expiry, deadline equality/expiry, and final authorized running
   attempt cover the existing exact fences without weakening them.
8. Deterministic hooks/barriers change the chain or parent after projection but
   before append. Every TOCTOU shape either returns the proven current typed
   state or a fixed failure; it never appends the stale command.
9. Corrupt/conflicting registration, parent event chain, checkpoint row/chain,
   replay key, predecessor, and evidence fail closed. Fixed errors and `repr`
   never expose secret sentinel claim tokens, malformed refs, hashes, payloads,
   or SQLite text.
10. Key derivation is deterministic, domain-separated, canonical, evidence- and
    predecessor-bound, stable across reclaim for the same durable input, and
    distinct across occurrences/phases/evidence; caller override is impossible.
11. API/source/import guards prove no COMPLETED path, boolean/self-report/
    GatewayOutcome input, Agent/backend/network/filesystem/subprocess/runtime/V2
    import, private repository/SQLite access, coordinator loop, retry,
    completeness, delivery, fairness, capacity, Product Control, or production
    authority.
12. Existing V3 DomainJob, sidecar repository/checkpoint/domain/projector,
    Agent routing/backend/acceptance/publication, Product Control, packaging,
    and characterization contracts remain unchanged.
13. Run targeted issuance tests; affected sidecar/jobs/Agent tests; all V3 tests;
    packaging; characterization; full suite; changed-file Ruff;
    `git diff --check`; and fixture-only Agent smoke. Smoke is harness evidence
    only, never production trajectory proof.
14. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic and use only explicit isolated temporary V3 stores. They
must not contact a real provider/runtime/network or touch live data.

## 12. Compatibility and rollback

This is an additive pre-cutover application API over existing V3-04V1 and
V3-04V3a contracts. It changes no wire format, row, schema, migration,
checkpoint decoder, DomainJob transition, Agent contract, V2 composition, or
production behavior. Rollback is code revert only; already written test/rehearsal
intent rows remain valid V3-04V1 facts and need no data rollback.

## 13. Semantic-port accounting

- **V3-04V1:** reused as the sole occurrence/checkpoint truth and atomic append
  authority. No second decoder, ledger, transaction, or truth store is added.
- **V3-04V3a / L-015:** consumed as the sole next-action interpretation. Parent
  operational status and checkpoint progress remain separate; the issuance
  service cannot redefine the matrix.
- **L-001 / #142/#226/#255/#322:** consumed only for durable one-step intent
  issuance and stale-owner/concurrency fencing. No session yield, in-memory
  wakeup, prompt loop, or phase effect exists.
- **V3-04V2a/V2b:** unchanged. Route/Gateway proof is neither input nor phase
  completion/intent truth in this service.
- **#260:** not consumed. Expected-vs-actual spawn/artifact/delivery
  reconciliation and semantic health remain later authority.
- **#229:** not consumed. No admission, batching, rotation, retry, fairness, or
  capacity policy exists here.
- **Future V3-04V3b2:** owns independently proven external-effect
  reconciliation and any `COMPLETED` append; this PR grants it no implied API.
- **Research Regime Promotion Gate:** unchanged. No production route, prompt,
  model, evaluator, research input, or forward cohort is activated.

## 14. Implementation and independent review gate

Codex owns this contract, module/safety boundary, acceptance criteria, and final
review decision. Local Claude Code, using the operator-configured model,
performs every concrete implementation/code/test edit strictly within this
contract and returns only a concise summary, changed-file list, and test
conclusions — not complete files or logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must
state exactly:

```text
Behavior change: yes (isolated V3 sidecar intent issuance capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted checks
are green may Codex update #143/#181, merge the one PR into `v3`, and clean the
feature branch/worktree.
