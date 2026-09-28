# V3-04V3b2a deterministic collect phase-effect proof foundation

Status: **Implemented; Codex independent review PASS**

Date: 2026-09-28

Baseline: `7415975f745f42d7ac8eac5d20f6eb564b8e5cb9` (PR #334 merged to
`v3`; required self-hosted checks green)

Branch: `codex/v3-04v3b2a-phase-effect-proof`; one PR targeting **v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident context: #142, #226, #255, #260, and #322. Issue #229 remains later
fairness/capacity evidence only.

## 1. Feasibility ruling and sole authority boundary

The four sidecar phases do **not** currently share one trustworthy effect-proof
boundary. A generic phase-proof DTO would conceal materially different and, for
three phases, absent prerequisites. V3-04V3b2a therefore narrows the requested
boundary to the only phase whose effect can be proved from existing strict
durable facts without trusting a caller observation:

> For one already persisted **COLLECT INTENT**, one deterministic read-only
> verifier may mint one strict immutable content-addressed proof that every
> ordered C2a Agent acceptance receipt pre-bound by that exact INTENT has all of
> its ordered outputs represented by exact C2b `COMMITTED` immutable
> publications. The verifier consumes only the strictly reconstructed sidecar
> occurrence/checkpoint chain, same-authority C2a receipts, and their C2b
> publication records through one narrow read-only proof-source port.

This proves only the effect contract stated above: the exact receipt outputs
named by the persisted COLLECT INTENT have durable immutable publication facts.
It does not prove that the receipt set is the globally expected judge/spawn set,
that a run is complete or GREEN, that finalization occurred, that delivery is
authorized, or that a `COMPLETED` checkpoint was appended.

Behavior change: **yes (isolated V3 sidecar collect phase-effect proof
capability only)**. Production behavior change: **no**. V2 remains production
authority until V3-10.

## 2. Phase-by-phase durable-evidence audit

### 2.1 Prepare — blocked

The repository has no V3 durable prepare-plan/blind-packet manifest whose
canonical identity is bound to the sidecar occurrence, exact PREPARE INTENT,
operation key, ordered expected outputs, and accepted bytes. C2b cannot fill
that gap: it publishes an output already accepted from an Agent receipt and is
not the deterministic prepare-plan authority. A file, digest, process exit,
caller boolean, or free-text OpenClaw status would be observation, not proof.

Prerequisite for a later slice: a separately reviewed strict durable prepare
manifest/result contract, content-addressed and occurrence/INTENT/operation
bound, produced by the future deterministic prepare effect boundary.

### 2.2 Spawn — blocked

C2a proves a completed Gateway-accepted Agent invocation; it does not by itself
prove the expected spawn set, a spawn-only transition, or a binding to one
sidecar SPAWN INTENT. Route/profile proof authenticates how one invocation ran,
not whether the sidecar spawned every required judge. Treating one
`GatewayOutcome`, route acceptance, process status, or receipt as SPAWN phase
completion would consume #260 incorrectly.

Prerequisite for a later slice: a strict durable spawn manifest prepared before
the effect, binding the exact sidecar INTENT and operation to the complete
ordered expected task/invocation identities, followed by independently durable
per-invocation facts.

### 2.3 Collect — implementable in this slice

A C2a `AgentAcceptanceReceipt` is strict durable evidence for one accepted
result and carries the complete ordered output refs/digests. A C2b
`AgentPublicationRecord` in exact `COMMITTED` state is strict durable evidence
that one selected receipt output was immutably published under the reviewed
prepared-intent/commit protocol. Therefore a COLLECT INTENT can pre-bind an
ordered tuple of receipts as:

```text
SidecarEvidenceRef.ref    = C2a receipt_id
SidecarEvidenceRef.sha256 = C2a semantic_fingerprint
```

The verifier can then require every ordered output of every exact bound receipt
to have exactly one matching C2b COMMITTED record, with no missing, duplicate,
extra, reordered, cross-receipt, conflicting-target, or mismatched-hash fact.
Receipt `recorded_at` must be no later than the COLLECT INTENT `occurred_at`, and
each publication `committed_at` must be no earlier than that INTENT, so a later
receipt cannot be selected retroactively and a pre-existing publication cannot
be relabeled as the authorized collect effect.

This is intentionally narrower than #260. The verifier proves the complete
outputs of the receipts that the immutable INTENT actually names. It does not
decide whether those receipts are the globally expected judge set, whether a
caller omitted a judge before intent issuance, or whether artifacts or
deliveries outside the named set exist.

### 2.4 Finalize — blocked

The repository has no V3 durable finalization/adjudication outcome contract
bound to the exact FINALIZE INTENT and operation. C2a/C2b can prove accepted and
published Agent outputs, but neither establishes that deterministic grading,
adjudication, semantic outcome, expected coverage, or final report assembly ran
under the future finalize rules. Publication success is not semantic GREEN.

Prerequisite for a later slice: a separately reviewed canonical finalize result
or manifest with exact input-set lineage, deterministic outcome semantics, and
an independent strict durable acceptance boundary. Delivery remains later and
separate even after such a result exists.

## 3. Existing authorities reused, never replaced

- V3-04V1 remains the sole durable sidecar occurrence/checkpoint truth. The
  verifier loads the complete strict occurrence and identifies the exact stored
  COLLECT INTENT; it creates no occurrence, checkpoint, row, or alternate
  ledger.
- V3-04V3a remains the sole continuation interpretation. A proof is not a
  projection and cannot advance the prefix.
- V3-04V3b1 remains the sole one-step INTENT issuance authority. The verifier
  accepts no issuance request, claim token, attempt, or append command.
- V3-03B/C2a remains the sole Agent acceptance authority. A caller-provided
  `GatewayOutcome`, bundle, result, boolean, or reconstructed receipt is not an
  input.
- V3-03C2b remains the sole immutable publication authority. The verifier does
  not publish, recover, repair, re-read files, or treat PREPARED as success.
- V3-04V2a/V2b route/profile proof remains invocation evidence only. It may be
  transitively present in a C2a receipt's content-addressed execution evidence,
  but route acceptance alone cannot mint this proof.

## 4. Allowed implementation surface

- one pure/read-only application module under `trader/application/`;
- additive public exports from `trader.application` for the strict request,
  proof, derived evidence facts, closed verifier identity/version, rejection,
  narrow read-only source protocol, and verifier service;
- reuse of the existing public exact V3 sidecar, C2a receipt, and C2b
  publication value contracts;
- one focused hermetic adversarial test module and narrow existing import/API
  guard updates required to recognize the new own-package module;
- architecture status and semantic-accounting updates after implementation
  review.

The module may import only the standard library, public pure `trader.jobs`
sidecar contracts, and public C2a/C2b immutable persistence values. It must not
import a concrete repository, SQLite/store connection, private codec, Agent
Gateway/backend/route implementation, filesystem, runtime, scheduler, V2,
strategy, risk, approval, execution, CLI, Web, prompt, cron, or config module.

## 5. Explicitly forbidden surface

This PR must not:

- append a `COMPLETED` checkpoint or any checkpoint; V3-04V3b2b owns a future
  proof-gated completion append;
- execute prepare/spawn/collect/finalize, invoke Agent/Gateway/OpenClaw/backend/
  transport, publish/recover an artifact, write a file/database/network, or
  call an external runtime;
- add or change schema, migration, repository semantics, checkpoint codec,
  Candidate/DomainJob lifecycle, claim/lease/deadline/retry behavior, or a
  second persisted truth/ledger;
- accept caller booleans, self-reported success, process exit/status,
  `GatewayOutcome`, route-only evidence, free text, mappings, or duck-typed
  proof values as proof;
- implement expected-vs-actual global spawn/artifact/delivery completeness,
  semantic GREEN/DEGRADED, source-set sufficiency, delivery authorization,
  manifest/gate/publisher, baseline advancement, or any #260 authority;
- implement Prefect, coordinator/execution loops, scheduler/reclaim/fairness/
  capacity/#229, Product Control, CLI/Web/HTTP, prompt/cron/config, or
  production composition;
- touch V2, production `data/`/`data/trader.db`, real providers/credentials,
  research regimes, Gold/Silver labels, judge thresholds, strategy, risk,
  approval, trading, or live execution semantics;
- refactor or optimize adjacent modules.

## 6. Strict request and phase-specific source contract

Final Python names may vary only for normal repository naming consistency;
semantics may not.

```text
SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION = 1
SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION = 1

SidecarPhaseEffectVerifierIdentity
  collect_c2a_c2b_publications = "collect.c2a-c2b-publications"

VerifySidecarCollectEffectRequest
  proof_contract_version
  verifier_identity / verifier_version
  occurrence_id
  parent_job_identity: exact JobIdentity
  parent_job_fingerprint
  intent_checkpoint_id / intent_fingerprint
  phase: exact SidecarPhase.COLLECT
  intent_idempotency_key / operation_key
  evidence: exact ordered non-empty tuple[SidecarEvidenceRef, ...]
```

Every request field is an expected binding, never authority by assertion. The
verifier independently reloads the occurrence and requires every value to equal
the exact persisted COLLECT INTENT at sequence 5. Wrong occurrence, parent job,
parent fingerprint, phase, checkpoint id/fingerprint, checkpoint kind,
operation/idempotency key, evidence order/content, contract identity, or version
rejects with fixed secret-safe text.

The narrow read-only proof-source protocol exposes only:

```text
get_occurrence(occurrence_id)
  -> DailyReviewSidecarOccurrence | None

get_acceptance_receipt(receipt_id)
  -> AgentAcceptanceReceipt | None

get_publications_for_receipt(receipt_id)
  -> exact tuple[AgentPublicationRecord, ...]
```

The source contract represents one trusted strict durable read boundary. It
returns exact existing immutable value classes, never mappings, booleans,
status strings, raw rows, arbitrary objects, or proof values. The verifier
requires an exact tuple and exact item classes and suppresses all source
exception text behind a fixed typed failure. This PR defines no concrete
database adapter or composition root; a later adapter must prove these reads
come from one validated isolated V3 store/snapshot without widening this API.

Test fakes implement the port only to supply hermetic equivalents of those
already strict facts. They are harness evidence, not a production source.

## 7. Deterministic verification algorithm

For one exact request the verifier performs this bounded read-only flow:

1. require the exact request class and the exact contract/verifier version;
2. read the occurrence once, require the exact
   `DailyReviewSidecarOccurrence`, and reject absence or a wrong type;
3. strictly identify sequence 5 and require it is the exact COLLECT INTENT,
   then compare every request binding to that record and parent occurrence;
4. for each intent evidence ref in its persisted order, load one exact C2a
   receipt by `receipt_id`, require its fingerprint equals the evidence digest,
   and require `receipt.recorded_at <= intent.occurred_at`;
5. load the exact tuple of C2b publication records for that receipt; require no
   absent, duplicate, extra, PREPARED, wrong-receipt/fingerprint, wrong complete
   ordered source set, selected-output/hash, target, or commit join;
6. require the publication tuple covers every receipt output exactly once;
   reorder the verified derived facts only into the receipt's already durable
   output order, never caller/source order, and require each exact COMMITTED
   timestamp is `>= intent.occurred_at`;
7. across the complete ordered receipt set, reject duplicate publication ids,
   repeated receipt/output claims, and conflicting target identities;
8. derive immutable evidence-fact records, the canonical proof fingerprint,
   and a separately domain-separated deterministic proof id; mint one proof
   with the module-private verifier capability and return it.

There is no loop other than bounded traversal of the already persisted evidence
tuples, no retry/backoff, no mutation, no current clock, and no filesystem
inspection. Source order cannot change semantics; request/INTENT evidence order
does.

## 8. Immutable proof and derived evidence facts

```text
SidecarCollectPublicationFact
  publication_id / publication_intent_fingerprint
  receipt_id / receipt_fingerprint
  output_ref / output_sha256
  target_identity
  prepared_at / committed_at
  publication_commit_digest

SidecarCollectReceiptFact
  receipt_id / receipt_fingerprint / recorded_at
  publications: exact ordered tuple[SidecarCollectPublicationFact, ...]

SidecarPhaseEffectProof
  proof_contract_version
  verifier_identity / verifier_version
  proof_id / proof_fingerprint
  occurrence_id
  parent_job_identity / parent_job_fingerprint
  intent_checkpoint_id / intent_fingerprint
  phase: collect
  intent_idempotency_key / operation_key
  evidence: exact ordered tuple[SidecarEvidenceRef, ...]
  receipt_facts: exact ordered tuple[SidecarCollectReceiptFact, ...]
  private verifier capability (repr/equality/hash excluded)
```

All public values are frozen/slotted/hashable, strict, and non-coercing:

- exact classes only, including nested facts; subclasses and duck types reject;
- exact built-in strings, integers, and tuples; `bool`, lists, mappings, and
  scalar subclasses reject;
- exact UTC datetimes and lowercase SHA-256 digests;
- no duplicate evidence refs, receipt ids, publication ids, output claims, or
  target identities;
- fixed secret-safe failures with value-bearing exception chains suppressed;
- no claim token, credential, raw payload, path, free text, backend/runtime
  object, result bytes, or caller success flag in the proof or its `repr`.

The publication commit digest is SHA-256 over domain-separated canonical JSON
covering every strict public C2b commit field, including schema version,
publication/intent/receipt bindings, selected output, root/target identities,
byte count, filesystem identity, and committed time. It is a deterministic
projection of the existing commit fact, not a new persisted authority.

The proof fingerprint is SHA-256 over domain-separated, versioned canonical
JSON covering every proof semantic except the proof id/fingerprint and private
capability. It preserves the exact INTENT evidence/receipt/output order. The
proof id is derived with a separate domain separator from the exact intent
checkpoint id plus proof fingerprint. Delimiter concatenation, `repr`, ambient
time, source iteration order, filesystem metadata reads, environment, and
caller mapping order are forbidden.

Direct construction cannot mint a usable proof. The exact proof class requires
the module-private capability bound to the complete proof semantics; wrong,
missing, reconstructed, subclass, or duck-typed capabilities reject. As with
the existing Gateway/routing authorities, this is a supported-Python-API
boundary, not a sandbox against reflection or `object.__setattr__`.

## 9. Exact non-authority semantics

A valid proof means only:

> For this exact occurrence, parent identity, persisted COLLECT INTENT,
> operation/idempotency identity, ordered receipt evidence set, verifier
> contract/version, and derived C2a/C2b facts, every output of every named
> receipt has an exact immutable C2b COMMITTED publication fact.

It does **not** mean:

- a `COMPLETED` checkpoint exists or may be appended by this PR;
- the parent DomainJob is complete, successful, or terminal;
- prepare, spawn, or finalize succeeded;
- the named receipt set equals the globally expected judge/spawn set (#260);
- the run is complete, GREEN, non-degraded, delivered, or authorized to
  deliver;
- a Candidate, strategy, approval, order, or trading action may advance;
- a baseline, Gold/Silver decision, research regime, or production route may
  change.

Future V3-04V3b2b must accept only an exact genuine proof, independently reload
and re-prove the current occurrence/INTENT/ownership/checkpoint boundary in the
existing V3-04V1 append transaction, and append at most the matching COLLECT
`COMPLETED` row. That later slice must not reinterpret this proof as #260
global completeness or semantic health.

## 10. Acceptance and adversarial matrix

1. Positive cases cover one receipt/one output, one receipt/multiple ordered
   outputs, and multiple ordered receipts, with every output backed by exactly
   one C2b COMMITTED publication and exact C2a joins.
2. Exact request-to-durable-INTENT binding rejects wrong occurrence, parent job
   identity/fingerprint, phase, checkpoint id/fingerprint, kind/sequence,
   operation key, intent idempotency key, evidence ref/digest/order, proof
   contract, verifier identity, and verifier version.
3. Evidence failures cover absent receipt/publication, wrong type/subclass,
   PREPARED-only publication, duplicate/extra/missing/reordered/conflicting
   publication, cross-receipt record, wrong receipt fingerprint, wrong selected
   output/hash, incomplete/reordered source set, duplicate publication/output/
   target claim, receipt recorded after INTENT, and publication committed before
   INTENT.
4. Deterministic repetition returns equal proof ids/fingerprints; each covered
   field changes the fingerprint; evidence/receipt/output order is preserved;
   canonical JSON and proof-id derivation use separate domain separators.
5. Direct proof construction, copied capability, subclass, mapping, tuple,
   duck-typed object, caller boolean, free text, process/OpenClaw status,
   `GatewayOutcome`, route-only evidence, bare `AgentResult`, or a C2a receipt
   outside the proof source cannot mint or masquerade as a proof.
6. Source absence, exception, wrong return container/item, and inconsistent
   strict facts fail closed with fixed secret-safe errors and no source value,
   ref/hash/path, payload, exception text, or secret sentinel in error/repr.
7. API/import/source guards prove no checkpoint append or `COMPLETED`
   construction, no concrete repository/SQLite/schema/migration, no Agent or
   runtime invocation, no filesystem/network/subprocess/environment/V2, no
   completeness/GREEN/delivery/Product Control/coordinator/Prefect/CLI/Web,
   and no strategy/risk/approval/execution authority.
8. Existing V3 DomainJob, V3-04V1 checkpoint/repository, V3-04V3a projection,
   V3-04V3b1 intent issuance, V3-04V2 route binding, Gateway/C2a/C2b,
   Product Control, packaging, and characterization contracts remain unchanged.
9. Run targeted proof tests; affected sidecar/jobs/application/C2a/C2b/Agent
   tests; all V3 tests; packaging; characterization; full suite; changed-file
   Ruff; `git diff --check`; and fixture-only Agent smoke. Smoke proves harness
   wiring only and is not production trajectory proof.
10. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic. They use exact in-memory/test values or explicit
temporary isolated V3 stores only. They never read, move, rename, replace, or
mutate production `data/` or `data/trader.db`, and contact no real provider,
runtime, network, credential, or production artifact.

## 11. Compatibility, observation, and rollback

This is an additive pre-cutover read-only proof API. It changes no existing wire
format, row, schema, migration, repository, checkpoint, job, Agent, publication,
Product Control, V2, or production contract. No concrete proof-source adapter or
production composition is installed. Rollback is code revert only; there is no
data, artifact, prompt, config, cron, provider, or production action to undo.

Local and CI evidence is hermetic contract evidence. Fixture-only Agent smoke
proves only Eval Harness wiring. This PR makes no production trajectory,
publication-root, or sidecar-run observation claim.

## 12. Semantic-port accounting

- **V3-04V1:** reused as the sole occurrence/checkpoint truth. The exact COLLECT
  INTENT identity, fingerprint, operation, evidence and parent binding are the
  proof anchor.
- **V3-04V3a:** unchanged. A proof is not a continuation projection and cannot
  advance or reinterpret the prefix.
- **V3-04V3b1:** reused as the sole INTENT mint/append authority. No intent or
  key is minted here.
- **V3-03B/C2a/C2b and V3-04V2a/V2b:** reused as strict durable acceptance,
  immutable publication, and route-aware invocation evidence. This slice adds
  no second acceptance/publication truth.
- **#142/#226/#255/#322 / L-001:** consumed only for the independent read-only
  proof seam over a persisted COLLECT INTENT. No session yield, prompt-loop
  continuation, self-report, process status, or shell result is trusted.
- **L-012/L-013:** applied: absence, source failure, semantic rejection, and
  corrupt/inconsistent facts remain distinct fail-closed outcomes; no repair,
  truncation, fallback, or normalization exists.
- **L-015:** preserved: phase-effect proof is separate from parent operational
  status, checkpoint append, global completeness, semantic health, and delivery.
- **#260:** explicitly **not consumed**. The proof verifies the exact immutable
  receipt set named by the INTENT, not expected-vs-actual global
  spawn/artifact/delivery completeness and not source-set sufficiency.
- **#229:** explicitly **not consumed**. No queue, admission, retry, rotation,
  fairness, capacity, or scheduling policy exists.
- **Prepare/spawn/finalize proof and V3-04V3b2b:** still pending prerequisites
  and separate reviewed authority boundaries. `COMPLETED` append, phase
  execution, delivery, Product Control, Prefect, and production cutover remain
  unimplemented.
- **Research Regime Promotion Gate:** unchanged. No production route, prompt,
  model, evaluator, research input, threshold, or forward cohort is activated.

## 13. Implementation and independent review gate

Codex owns this contract, the phase-feasibility decision, module/safety
boundary, acceptance criteria, and final review decision. Local Claude Code,
using the operator-configured model, performs every concrete code/test/export
edit strictly within this frozen contract and returns only a concise summary,
changed-file list, and test conclusions rather than complete files or logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must
state exactly:

```text
Behavior change: yes (isolated V3 sidecar phase-effect proof capability only)
Production behavior change: no
```

Only after exact-head local evidence and all three required self-hosted checks
are green may Codex update #143/#181, merge the one PR into `v3`, and clean the
feature branch/worktree.

## 14. Implementation and review record

Implementation commit `f7e1a17f0094880738126d146297c38688308ceb` was produced
by local Claude Code under this frozen Codex-owned contract. Codex's first
adversarial review found missing public fact exports, four lint findings, and
insufficient explicit rejection coverage for Gateway/process/bare-result/route
observations; those findings were returned to Claude Code and corrected before
this record was written.

Codex independently reviewed the corrected implementation and records
**REVIEW PASS**. The exact implementation head preserves the approved boundary:
only an exact persisted sequence-5 COLLECT INTENT plus strict C2a receipts and
strict C2b COMMITTED publications may mint the private-capability proof. Direct,
mapping/duck, subclass, Gateway outcome, process-status, bare Agent result, and
route-only observations cannot mint it. No production adapter, effect, append,
schema, V2 path, or broader completeness claim was added.

Local validation on that implementation head:

- targeted collect-effect proof tests: 44 passed;
- affected sidecar/C2a/C2b/Agent/Gateway/routing/Product Control/packaging
  suite: 2,351 passed, 3 skipped;
- all V3 plus packaging: 3,938 passed, 10 skipped;
- Windows-compatible characterization: 15 passed, 6,403 deselected;
- fixture-only Agent smoke: 5/5 passed (harness wiring only);
- changed-file Ruff and `git diff --check`: passed;
- full Windows suite: 6,386 passed, 15 skipped, with 17 known baseline-identical
  platform failures (path separators, locale/newline behavior, and unavailable
  POSIX `fcntl`). The same 17 node IDs fail on unmodified baseline
  `7415975f745f42d7ac8eac5d20f6eb564b8e5cb9`.

Merge remains contingent on exact PR-head self-hosted `v3-characterization`,
`focused-tests`, and `full-suite` checks all succeeding.
