# V3-04V3c2a deterministic PREPARE assembler over validated facts

Status: **Frozen — Codex-approved implementation contract / ADR**

Date: 2026-09-30

Baseline: `084e36af114810915b185926b09640658871b8a9` (`origin/v3`, PR
#342 merged with all required self-hosted checks green)

Branch: `codex/v3-04v3c2a-prepare-assembler`; one PR targeting **v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident context: #142, #226, #255, #260, and #322. Issue #260 remains a
later out-of-band completeness/source-set audit authority. Issue #229 remains
later fairness/capacity evidence only.

## 1. Audit result and sole authority boundary

The requested phrase “discovery + source sufficiency + packet construction +
plan assembly + persistence” crosses multiple existing or missing authority
boundaries:

1. production candidate discovery/idempotency currently reads V2 SQLite and
   adjudication-state paths;
2. source/cutoff classification and blind-packet construction currently use
   dict-shaped V2 research artifacts;
3. V3-04V2a owns route, profile, model/fallback, tool, schema, prompt, and
   eval-policy truth;
4. V3-04V3c1 owns manifest value/persistence truth; and
5. the C1 repository transaction owns acceptance, replay, ownership fencing,
   and the schema-10 row.

Combining these in one PR would either import production paths/SQLite into the
isolated V3 application layer, duplicate the reviewed V2 algorithms with
ad-hoc mappings, or combine deterministic assembly with storage authority.
All three are forbidden.

V3-04V3c2a therefore owns exactly one independently verifiable boundary:

> One pure deterministic assembler accepts one exact V3-04V1 occurrence whose
> durable chain ends at sequence-1 PREPARE INTENT, one closed-version strict
> content-addressed prepare fact set, and the current ownership/time inputs.
> It consumes the V3-04V2a central route factory for the fixed Judge A/B roles
> and deterministically mints one genuine assembly result containing the exact
> V3-04V3c1 manifest, the exact C1 acceptance command, and canonical in-memory
> work-plan bytes. It performs no persistence or external effect.

The assembler is the first real producer sub-slice, not the whole PREPARE
producer. It does not claim to discover candidates, judge source sufficiency,
or build blind-packet content. Those upstream facts must already be strict,
cutoff-bound, and content-addressed under the input contract in section 4.

Behavior change: **yes (isolated V3 deterministic PREPARE assembly capability
only)**. Production behavior change: **no**. V2 remains production authority
until V3-10.

## 2. Why persistence is excluded

V3-04V3c1 deliberately made `accept_prepare_manifest()` a separate repository
authority. Calling it here would combine two permissions:

- deciding the unique semantic manifest/command; and
- owning `BEGIN IMMEDIATE`, replay/conflict, current lease/deadline fencing,
  commit uncertainty, and the schema-10 row.

This PR stops at a genuine module-owned `AcceptSidecarPrepareManifestCommand`.
It does **not** call `accept_prepare_manifest()`, import the concrete repository,
open SQLite, or expose a repository port. A later V3-04V3c2b persistence
application service may accept only a genuine c2a result, independently reload
current durable truth, and call the unchanged C1 transaction at most once.

The c2a prechecks are deterministic fail-fast consistency checks, never a
replacement for the C1 transaction. Reclaim, requeue, checkpoint advancement,
lease/deadline movement, corruption, and concurrent acceptance are still
decided only at the C1 persistence boundary.

## 3. Existing authorities reused, never replaced

- **V3-04V1** remains the sole occurrence/checkpoint truth. The assembler
  accepts the exact `DailyReviewSidecarOccurrence` class, requires exactly the
  sequence-1 PREPARE INTENT prefix, and copies the occurrence, immutable parent,
  intent, operation, idempotency, and ordered intent-evidence bindings.
- **V3-04V3a** remains the continuation interpretation. The assembler may
  require the exact prefix-1 PREPARE reconciliation cell but does not add a new
  continuation matrix or advance it.
- **V3-04V3b1** remains the sole INTENT issuer. c2a mints no checkpoint key and
  appends no INTENT.
- **V3-04V2a** remains the sole route authority. c2a calls
  `route_agent_task()` for the module-frozen Judge A and Judge B selections.
  No caller route/model/profile/backend/fallback/tool/schema/prompt/policy value
  exists.
- **V3-04V3c1** remains the sole manifest value and persistence contract. c2a
  constructs the exact C1 values and acceptance command; it does not add a
  second manifest schema, codec, repository, or identity algorithm.
- The current V2 deterministic prepare implementation on `origin/master`
  (`discover_judge_cases.py`, `judge_materialization.py`,
  `research_bench.make_blind_packet`, and `prepare_dual_judge.py`) is semantic
  precedent and fixture material only. Its SQLite/path/prompt/dict/JSON glue is
  not imported, copied, or made V3 authority.

## 4. Closed validated-fact input contract

The new module lives under `trader/application/` and freezes these versions:

```text
DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION = 1
DAILY_REVIEW_PREPARE_FACT_SET_VERSION = 1
DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION = 1
```

Final Python names may vary only for normal repository consistency; semantics
and wire values may not.

```text
PrepareCandidateDisposition
  ready
  terminally_suppressed
  unjudgeable_missing_cutoff
  unjudgeable_invalid_cutoff
  unjudgeable_no_evidence
  unjudgeable_no_pre_cutoff_evidence

PrepareSourceFact
  source_id                 # bounded canonical identity, never a path
  source_sha256             # complete content digest

PrepareBlindPacketFact
  role: exact AgentRole judge_a or judge_b
  packet_sha256
  decision_cutoff: exact UTC datetime
  source_sha256             # exact candidate/source fact it was derived from

PrepareCandidateFact
  ordinal: exact nonnegative int
  candidate_id
  source_sha256
  disposition
  decision_cutoff: exact UTC datetime | None
  deadline: exact UTC datetime | None
  blind_packets: exact tuple[PrepareBlindPacketFact, ...]

DailyReviewPrepareFactSet
  contract_version
  occurrence_id              # exact sidecar occurrence binding
  parent_job_fingerprint     # exact immutable parent binding
  intent_checkpoint_id       # exact sequence-1 PREPARE INTENT binding
  intent_fingerprint         # exact durable INTENT semantics binding
  source_facts: ordered non-empty tuple[PrepareSourceFact, ...]
  evaluated_candidate_count: exact nonnegative int
  candidates: ordered tuple[PrepareCandidateFact, ...]
  fact_set_fingerprint

AssembleSidecarPrepareManifestRequest
  assembler_contract_version
  occurrence: exact DailyReviewSidecarOccurrence
  facts: exact DailyReviewPrepareFactSet
  expected_attempt_count: exact positive int
  occurred_at: exact UTC datetime
  claim_token: bounded non-empty exact str, repr=False
  code_revision: exact lowercase 40-hex Git identity
```

Every value is frozen/slotted/hashable, exact-class, and non-coercing. Exact
built-in `str`/`int`/`tuple` and exact zero-UTC `datetime` values are required;
`bool`, subclasses, lists, mappings, duck types, naive/non-UTC datetimes,
uppercase/short digests, blank/unbounded identifiers, and unknown versions or
enum values reject with fixed secret-safe text and suppressed value-bearing
exception chains.

There is no dict, filesystem path, path-existence bit, free-text reason, caller
success boolean, plan JSON, prompt text, raw blind-packet bytes, judge output,
`GatewayOutcome`, backend result, repository, callback, custom registry, or
arbitrary artifact location in the public input.

### 4.1 Candidate/discovery completeness semantics

`DailyReviewPrepareFactSet` is the complete already-validated discovery result
for this assembler invocation, not a partial page:

- its occurrence id, parent-job fingerprint, intent-checkpoint id, and intent
  fingerprint must equal the exact durable occurrence/sequence-1 PREPARE INTENT
  supplied to the assembler; facts produced for another occurrence, parent, or
  intent reject rather than being rebound by the assembler;
- `evaluated_candidate_count == len(candidates)` exactly;
- candidate ordinals must be the contiguous tuple order `0..N-1`;
- candidate ids and source digests are unique;
- every candidate `source_sha256` names exactly one `source_facts` digest;
- one source id cannot name two digests and one digest cannot be aliased by two
  source ids;
- `ready` requires an exact cutoff, an exact deadline strictly after the
  assembler-created task time, and exactly two packet facts in the fixed
  Judge A then Judge B order;
- the two packets must bind the candidate source digest and exact decision
  cutoff, and their digests must be distinct;
- every non-ready disposition requires no deadline and an empty packet tuple;
  an unjudgeable or terminally suppressed candidate can never produce work;
- missing/invalid cutoff and missing/zero-retained pre-cutoff evidence stay
  distinct typed dispositions matching the reviewed production semantics; and
- the domain-separated canonical `fact_set_fingerprint` covers the version,
  exact occurrence/parent/intent bindings, ordered sources, declared count, and
  every ordered candidate field.

There is no `complete=True` or `success=True` bit. Completeness is the closed
fact-set shape and count/ordinal/source proof. c2a does not authenticate that an
external producer found every real-world source or candidate; that is the
future fact-producer and #260 boundary. It only refuses partial, internally
inconsistent, or unbound input.

### 4.2 Structural hindsight and cross-judge isolation

The assembler accepts only packet facts containing role, digest, cutoff, and
source binding. It has no field through which final score, realized PnL,
closing price, post-cutoff evidence, result/resolution/settlement content,
another judge output, rationale, transcript, prompt, or arbitrary text/bytes
can enter. Attempts to pass any mapping, raw packet, `AgentResult`,
`GatewayOutcome`, or output object reject at the exact-class boundary.

This structural exclusion does not claim c2a validated packet bytes. The next
upstream fact-producer slice must consume the reviewed cutoff/hindsight-stripping
kernel (or extract its smallest pure typed core), authenticate packet bytes, and
mint these facts. c2a never turns a caller assertion into a packet-safety claim.

## 5. Authority map from inputs to C1 fields

| C1 field | Sole c2a source |
|---|---|
| producer contract/version/schema | exact C1 frozen constants |
| occurrence, parent identity/fingerprint | exact V3-04V1 occurrence |
| intent id/fingerprint/operation/idempotency/evidence | exact stored sequence-1 PREPARE INTENT |
| ordered manifest inputs | module-derived refs/ids from ordered `source_facts`; caller supplies only source identity + digest |
| work plan ref/digest | canonical plan bytes assembled by c2a, with a module-derived opaque ref |
| work-item id/semantic digest | domain-separated canonical digest of the exact candidate fact plus both generated task summaries |
| task id/spec digest | module-derived identity and domain-separated digest over exact business inputs plus the genuine V2a route fingerprint |
| route id/fingerprint | `RoutedAgentTask.snapshot.route_fingerprint` from the current V2a factory; C1 route id derived by the C1 helper |
| blind-packet id/digest | exact role-bound packet fact; C1 packet id derived by the C1 helper |
| output id | module-derived from occurrence/intent/candidate/role/task identity |
| output contract/schema digest | returned V2a route snapshot output-schema identity, never caller data |
| acceptance attempt/time/token | exact request fields, prechecked against the reconstructed parent and copied to the C1 command |

No field is copied from a prompt, shell command, arbitrary JSON, filename,
ambient cwd, environment, file metadata, caller model/profile string, or
caller-provided output path.

## 6. Fixed A/B task assembly

For every `ready` candidate, c2a creates exactly two inert routed tasks in this
order:

```text
1. daily_review.judge_a -> current approved Judge A route
2. daily_review.judge_b -> current approved Judge B route
```

The assembler keeps private frozen references to the two approved V2a route
identities and invokes the public `route_agent_task()` factory. If either
identity is stale or no longer current, assembly fails closed; it never chooses
“latest”, copies registry fields, uses the specialist profile, or degrades to a
caller route. A route-policy change therefore requires an explicit assembler
contract review/version decision.

The `AgentTaskBusinessInputs` are deterministic:

- `task_id`, `invocation_id`, and subject identity are derived with distinct
  domain separators from occurrence, sequence-1 intent, candidate, role, and
  packet digest;
- input refs are module-derived content-addressed refs for the exact packet and
  candidate source fact;
- `created_at` is the durable PREPARE INTENT `occurred_at` (never an ambient
  clock or acceptance/reclaim time);
- `decision_cutoff` and deadline come from the validated candidate fact;
- `code_revision` is the exact request identity; and
- task type, backend, profile, model/fallbacks, tools, schema, prompt, and
  eval policy come only from V2a.

`task_spec_sha256` is the hash of a c2a-owned, domain-separated canonical
payload containing the complete task business inputs plus the genuine route
fingerprint. It does not duplicate V2a policy serialization: all policy-owned
dimensions are represented by the V2a fingerprint, while every caller-varying
business dimension is represented directly. Any route/schema/prompt/policy or
packet/task/business-input change therefore changes the task-spec digest.

c2a does not call `AgentGateway`, a backend, transport, provider, session,
filesystem, or runtime. A routed task is in-memory policy evidence only and is
not returned as authorization to spawn.

## 7. Canonical work plan and identities

c2a renders one canonical UTF-8 JSON byte string using sorted keys, compact
separators, `ensure_ascii=False`, and explicit arrays preserving semantic
tuple order. Its domain-separated versioned payload covers:

- occurrence/parent/sequence-1 INTENT identity;
- fact-set version, exact occurrence/parent/intent bindings, and fingerprint;
- every ordered source fact;
- every ordered candidate, including non-ready dispositions;
- for every ready candidate, both generated tasks in fixed A/B order, route
  fingerprints, packet digests/cutoffs/source bindings, task-spec digests, and
  output expectations; and
- code revision.

The work-plan digest is SHA-256 of these exact bytes. The work-plan ref is a
module-derived opaque bounded identifier containing no path. The C1
`SidecarPrepareWorkPlanRef.plan_id` is derived with the existing C1 helper.

Every c2a-owned identity/fingerprint uses canonical JSON with a distinct
domain-separation tag. Delimiter concatenation, `repr`, dataclass-as-dict,
ambient time, source iteration outside the frozen tuples, mapping order,
filesystem metadata, and random values are forbidden.

Reordering `source_facts` or candidates is semantic. Candidate tuple order must
remain consistent with its contiguous ordinals; blindly reordering without the
ordinals rejects, while a deliberate ordinal/order change changes the fact-set,
plan, work-item/task/output, and manifest identities as applicable.

### 7.1 Minimal C1 builder extraction

C1 currently exposes the canonical payload and identity helpers but has no
producer factory; tests simulate one by manually rebuilding the payload. c2a
must not copy that test mapping. The implementation may make one minimal pure
refactor in `trader.jobs.daily_review_sidecar_prepare`:

```text
build_daily_review_sidecar_prepare_manifest(<exact semantic fields>)
    -> DailyReviewSidecarPrepareManifest
```

The helper must single-source the existing C1 payload builder, fingerprint,
and manifest-id derivation, and the returned constructor must re-prove them.
Characterization must show the helper returns byte-identical manifest payloads,
fingerprints, and ids for the existing single-task, multi-item, and empty-set
fixtures. No C1 value, codec, persistence, replay, or schema semantics may
change. No generic dict builder or mapping API is allowed.

## 8. Empty work-set ruling

The C1 empty `work_items` tuple remains legitimate, but c2a narrows how it can
be produced:

1. a complete valid fact set is mandatory, including non-empty ordered source
   facts and a valid fact-set fingerprint;
2. `evaluated_candidate_count` must equal the exact candidate tuple length;
3. zero ready candidates yields empty manifest work items;
4. zero discovered candidates is a legitimate no-work plan and is explicitly
   represented in the work-plan bytes;
5. source/cutoff insufficiency is **not erased**: every evaluated insufficient
   candidate must remain in the work-plan bytes with its exact typed
   unjudgeable disposition, even though it yields no task; and
6. a partial/missing candidate, mismatched count/ordinal, `ready` candidate
   without both safe packet facts, or caller-supplied empty success assertion
   rejects instead of becoming `work_items=()`.

Thus an empty manifest means “this complete content-addressed fact set contains
zero ready candidates,” not “the caller supplied an empty list.” It still does
not prove the upstream producer discovered the globally complete real-world set
or satisfy #260.

## 9. Genuine assembly result and one-step algorithm

The result is a strict private-capability value:

```text
SidecarPrepareAssemblyResult
  assembler_contract_version
  fact_set_fingerprint
  work_plan_bytes: exact bytes
  work_plan_sha256
  manifest: exact DailyReviewSidecarPrepareManifest
  accept_command: exact AcceptSidecarPrepareManifestCommand
  private assembler capability (repr/equality/hash excluded)
```

Direct construction, subclassing, duck typing, copying public fields, or a
lookalike manifest/command pair cannot create a genuine result. The capability
is bound to the complete result semantics, including exact bytes, digest,
manifest, command, and fact-set fingerprint. This is a supported-Python-API
authority marker, not a sandbox against reflection.

For one request the assembler performs this bounded pure flow:

1. validate the exact request/fact classes and all closed versions;
2. validate the exact occurrence, parent identity/fingerprint, and sole
   sequence-1 PREPARE INTENT prefix;
3. require the V3-04V3a prefix-1 PREPARE reconciliation projection and current
   parent `RUNNING` ownership; compare exact attempt/token and deterministic
   scheduled/intent/lease/deadline time fences as fail-fast checks;
4. require the fact set's exact occurrence/parent/sequence-1 INTENT bindings,
   then re-prove the complete fact-set fingerprint and all source/candidate/
   packet invariants;
5. derive ordered C1 input refs;
6. for every ready candidate, call the V2a route factory exactly once for A and
   once for B, then derive tasks, output expectations, and one work item;
7. render the canonical complete work-plan bytes and digest;
8. build the exact C1 manifest through the single-sourced C1 factory;
9. build the exact C1 acceptance command from the request ownership facts; and
10. mint and return one genuine result.

There is no write, read-after-write, loop beyond bounded tuple assembly, retry,
sleep, clock read, checkpoint append, phase execution, Agent invocation, or
parent transition.

## 10. Allowed implementation surface

- this ADR and the narrow progress/accounting update in the root V3 plan;
- one pure application module, expected
  `trader/application/sidecar_prepare_assembler.py`;
- additive exports from `trader.application` for the strict facts, request,
  result, typed fixed failure, and assembler function;
- the minimal C1 typed builder extraction described in section 7.1 plus its
  additive `trader.jobs` export;
- one focused hermetic adversarial test module;
- narrow existing import/API/packaging/test-set guards required to recognize
  the new own-package module and public symbols; and
- test-owned immutable fixtures characterizing the reviewed V2 prepare
  semantics without importing V2 production paths or making them V3 truth.

The application module may import only the standard library, public pure
`trader.jobs` sidecar/C1 values and projector, and public pure
`trader.agents` contracts/routing factory. It must not import persistence,
SQLite/store/schema, concrete Agent gateway/backend/transport, V2 scripts or
storage, filesystem/path, environment/config, runtime/Prefect, scheduler,
Product Control transport, strategy, risk, approval, execution, CLI, Web,
prompt, cron, delivery, fairness, or capacity modules.

## 11. Explicitly forbidden surface

This PR must not:

- call `accept_prepare_manifest`, construct a repository/store/SQLite adapter,
  change schema generation 10, or persist/read any row or artifact;
- append or authorize PREPARE COMPLETED or any checkpoint;
- discover candidates from SQLite/files, read adjudication state, decide actual
  source sufficiency, parse research dicts, construct/filter blind-packet
  content, or copy the V2 plan/prompt/path mapping;
- accept arbitrary dict/JSON/path/free-text/boolean success inputs or an
  unversioned generic adapter/DTO;
- invoke Agent/Gateway/OpenClaw/backend/transport/provider/network/filesystem/
  subprocess/environment/runtime/scheduler or expose a spawn call;
- permit caller override of role, route, backend, profile, model, fallback,
  tools, schema, prompt, eval policy, task type, output contract, or output
  schema;
- implement PREPARE effect proof/completion, SPAWN manifest/effect/completion,
  COLLECT/FINALIZE additions, parent finalization, semantic GREEN/DEGRADED,
  baseline advancement, delivery, or Product Control;
- consume #260 expected-vs-actual global completeness/source-set/delivery
  audit or #229 queue/fairness/capacity authority;
- change V2, production `data/`/`data/trader.db`, prompts, cron, config,
  research regime, Gold/Silver, judge thresholds, strategy, calibration,
  sizing, risk, approval, trading, or live execution; or
- refactor or optimize adjacent code beyond the single-sourced C1 factory
  extraction required to avoid duplicated manifest serialization.

## 12. Acceptance and adversarial matrix

1. Identical exact occurrence/request/fact inputs produce equal fact-set,
   work-plan, task/work/output, manifest fingerprints/ids, canonical bytes, and
   acceptance commands across repeated calls.
2. Each semantic change to ordered sources, candidate disposition/order,
   cutoff, deadline, code revision, packet digest/source binding, route policy,
   schema, prompt, eval policy, task business input, output expectation, or
   work-plan content changes the corresponding identity and every downstream
   identity that covers it.
3. Reordering sources or candidates is semantic; ordinal/order drift rejects or
   produces the deliberate changed identities, never silently normalizes.
4. Wrong occurrence, parent identity/fingerprint, missing/extra/reordered
   checkpoint, non-sequence-1 or non-PREPARE INTENT, changed intent operation/
   idempotency/evidence binding, cross-occurrence facts, or advanced prefix
   rejects before a result is minted.
5. Scheduled/claimed/terminal parent, stale attempt/token, reclaim/requeue,
   occurrence time before scheduled/intent, lease/deadline equality or expiry,
   and invalid request versions fail closed. The C1 transaction remains the
   later authoritative recheck.
6. Raw research mappings, filesystem paths, free text, packet bytes, hindsight
   fields, final score/PnL/closing-price/result values, post-cutoff evidence,
   another judge output, `AgentResult`, `GatewayOutcome`, and caller success
   booleans are unrepresentable or exact-class rejected.
7. Missing/duplicate/conflicting source ids/digests, candidate ids/ordinals,
   packet roles/digests/source bindings/cutoffs, task/output identities, and
   unknown versions/subclasses/duck types/mappings reject with fixed secret-safe
   errors.
8. A ready candidate without exactly A then B cutoff-safe packet facts rejects.
   Non-ready candidates with packet/deadline facts reject. No caller can omit B,
   add a third role, or replace A/B route policy.
9. Empty discovery, all-terminal, and all-unjudgeable fact sets generate exact
   distinct source-bound empty manifests/plans. An evaluated-count mismatch,
   partial fact set, hidden unjudgeable candidate, or source-insufficient
   candidate represented as a bare empty list rejects.
10. A/B tasks obtain route/profile/model/fallback/tool/schema/prompt/policy only
    through V2a. A stale approved identity, monkeypatched caller parameter,
    explicit model/profile override, specialist fallback, or swapped A/B
    packet rejects or is structurally absent.
11. The C1 builder extraction is byte-identical to the frozen C1 fixture
    manifests for empty/single/multi cases; all existing C1 codec/repository/
    schema-10/replay/corruption tests remain unchanged and green.
12. Direct result construction, copied capability, subclass, or mismatched
    bytes/digest/manifest/command/fact fingerprint cannot masquerade as a
    genuine assembler result. Claim token and secret sentinels never appear in
    result/error repr or canonical bytes.
13. API/import/AST tests prove no persistence/IO/V2/Agent invocation/runtime/
    proof/completion/checkpoint/#260/#229/delivery/Product Control/trading
    authority. The result proves only deterministic assembly, not PREPARE
    effect, completion, SPAWN completeness, parent completion, run GREEN, or
    delivery authorization.
14. Existing DomainJob, sidecar occurrence/checkpoint/continuation/issuance,
    collect proof/completion, routing/backend/Gateway/C2a/C2b, Product Control,
    schema-10, packaging, and characterization contracts remain unchanged.
15. Run focused assembler tests; existing C1 manifest/repository/schema tests;
    affected sidecar/jobs/routing/Agent tests; all V3 tests; packaging;
    characterization; full suite; changed-file Ruff; `git diff --check`; and
    fixture-only Agent smoke. Smoke proves harness wiring only and never a
    production trajectory.
16. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic. They use exact in-memory values and explicit temporary
isolated V3 stores only where unchanged C1 regression tests require them. They
never read, move, rename, replace, or mutate `data/` or `data/trader.db`, and
contact no real provider/runtime/network/credential/production artifact.

## 13. V2 characterization and non-port ruling

The implementation tests must freeze the following reviewed production
semantics as test-owned fixtures, not imports or runtime dependencies:

- stable created-order/ordinal candidate handoff;
- the exact ready versus terminally suppressed versus four UNJUDGEABLE families;
- zero retained pre-cutoff evidence never creates work;
- a no-candidate run is deterministic no-work;
- source-insufficient candidates remain explicitly represented in plan truth;
- two tasks exist per ready case in A then B order;
- packet identity differs per judge task and is cutoff-bound;
- hindsight/private case content never appears in the orchestrator-facing plan;
  and
- identical input truth produces byte-identical plan content.

No test imports `scripts.prepare_dual_judge`, opens the V2 DB, writes the V2
plan/private-case paths, or treats V2 filenames/prompt prose/agent IDs as V3
authority. The fixtures prove semantic continuity only.

## 14. Compatibility, observation, and rollback

This is an additive pre-cutover in-memory API. It changes no existing row,
schema, migration, repository transaction, checkpoint, DomainJob transition,
Agent invocation, V2 composition, or production behavior. The C1 builder
extraction is a pure single-source refactor with byte-identical
characterization.

Rollback is code revert only. No persisted row, file, prompt, config, cron,
provider, or production action exists to undo. Local and CI evidence is
hermetic contract evidence. Fixture-only Agent smoke proves Eval Harness wiring
only and makes no production trajectory or sidecar-run claim.

## 15. Next interfaces and semantic-port accounting

- **V3-04V3c2a (this PR):** genuine deterministic assembly over validated
  content-addressed facts; no persistence.
- **Future upstream fact producer:** must consume the reviewed deterministic
  discovery/materialization/blind-packet behavior or extract its smallest pure
  typed kernel. It owns authenticating source bytes, cutoff filtering,
  hindsight stripping, candidate completeness/idempotency, and minting the c2a
  fact set. It may not import production paths/SQLite into c2a.
- **Future V3-04V3c2b:** accepts only a genuine c2a result and calls unchanged
  C1 acceptance under independently reloaded current ownership; it adds no new
  manifest semantics.
- **Future PREPARE proof/completion:** proves durable effect facts and gates
  sequence-2 PREPARE COMPLETED. A c2a result or stored manifest is not proof.
- **SPAWN/FINALIZE, parent finalization, delivery, Prefect, Product Control,
  and production cutover:** remain separate future boundaries.
- **#142/#226/#255/#322 / L-001:** consumed here only for deterministic,
  no-prompt/no-shell assembly and exact durable lineage binding.
- **V3-04V2a/#238:** consumed as the sole non-overridable A/B route truth.
- **V3-04V3c1:** consumed as the sole manifest/command contract; persistence
  stays unchanged and uncalled.
- **L-015:** preserved. Assembly, registration, phase effect proof, checkpoint
  completion, parent operational completion, global semantic health, and
  delivery remain separate facts.
- **#260:** explicitly not consumed. The fact set and work plan declare the
  producer's bounded inputs/results; they do not prove globally complete
  candidate/source/spawn/artifact/delivery coverage.
- **#229:** explicitly not consumed. No admission, queue, retry, rotation,
  fairness, capacity, or scheduler policy exists.
- **Research Regime Promotion Gate:** unchanged. No production prompt, route,
  model, source, evaluator, threshold, or forward cohort is activated.

## 16. Implementation and independent review gate

Codex owns this contract, authority split, module/safety boundary, acceptance
criteria, and final review decision. Only after this ADR is committed may local
Claude Code, using the operator-configured model, perform the concrete
code/test/export edits strictly within this frozen plan. Claude returns only a
concise summary, changed-file list, and test conclusions, not complete files or
logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must
state exactly:

```text
Behavior change: yes (isolated V3 deterministic PREPARE assembly capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted checks
(`v3-characterization`, `focused-tests`, `full-suite`) are green may Codex
update #143/#181, merge the one PR into `v3`, and clean the feature branch and
worktree.
