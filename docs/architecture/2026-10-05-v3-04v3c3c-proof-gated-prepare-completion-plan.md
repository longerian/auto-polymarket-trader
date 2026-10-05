# V3-04V3c3c proof-gated PREPARE COMPLETED checkpoint append

Status: **Implemented; Codex independent review PASS**

Date: 2026-10-05

Baseline: `a511592acf8aa61b9cbc0868a608712f479ac4db` (PR #361 merged to
`v3`; V3-04V3c3b exact-head review PASS and all required self-hosted checks
green)

Branch: `codex/v3-04v3c3c-prepare-completion`; one PR targeting **v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Structural precedent: V3-04V3b2b proof-gated sequence-6 COLLECT completion.
Direct prerequisites: V3-04V1/V3a/V3b1 and V3-04V3c1/c2a/c2b/c3a/c3b.

## 1. Decision and sole authority boundary

V3-04V3c3c owns exactly one new application authority boundary:

> One application-level, one-step service accepts only one exact genuine
> V3-04V3c3b `SidecarPrepareEffectProof` plus the caller's current ownership
> and time-fence capability. It independently reads the current occurrence,
> proves that the durable continuation scene is the exact sequence-1 PREPARE
> `INTENT` bound by the proof and its one committed C1 manifest, constructs the
> sole canonical sequence-2 PREPARE `COMPLETED` command, and submits at most one
> call to the existing V3-04V1 `append_checkpoint()` transaction boundary.

The service neither creates nor weakens the c3b proof. It performs no PREPARE
effect, does not call c3a/c2a/c2b/c3b operations, and does not append sequence 3
SPAWN `INTENT`. It never spawns work or calls an Agent, backend, Gateway,
runtime, provider, transport, scheduler, Product Control, Prefect, CLI, API,
Web, or UI surface. It does not finalize the parent, loop across phases, retry
an append, infer #260 global completeness, implement #229 fairness/capacity,
authorize delivery, or claim semantic GREEN.

Behavior change: **yes (isolated V3 proof-gated PREPARE completion capability
only)**. Production behavior change: **no**. V2 remains production authority
until the separately reviewed V3-10 cutover.

## 2. Reconstructed predecessor contract

This slice consumes the following exact landed authorities without replacing
or widening them:

- **V3-04V1** remains the sole occurrence/checkpoint truth and the sole atomic
  checkpoint writer. Its existing `append_checkpoint()` transaction re-reads
  the occurrence, parent event chain, checkpoint chain, predecessor, parent
  status, attempt, claim token, lease, and deadline before a row may commit.
- **V3-04V3a** remains the sole deterministic continuation projector. The only
  append-eligible cell is current RUNNING, prefix 1,
  `reconcile_or_prove_current_phase_effect`, PREPARE/`COMPLETED`, with no
  operational prerequisite.
- **V3-04V3b1** remains the sole `INTENT` issuance authority. This service mints
  no intent operation or idempotency identity.
- **V3-04V3b2b** is a structural precedent only. Its COLLECT module and public
  contracts remain unchanged and are not imported by this service.
- **V3-04V3c1** remains the sole durable PREPARE manifest value, acceptance,
  replay, and strict read authority. No second manifest truth is added.
- **V3-04V3c2a** remains the sole deterministic PREPARE assembly authority.
  This service does not accept a c2a result or replay assembly.
- **V3-04V3c2b** remains the sole PREPARE manifest persistence application.
  This service does not call `accept_prepare_manifest()` or c2b.
- **V3-04V3c3a** remains the sole validated fact producer. This service does
  not accept fact sets, captures, inventory, packets, or caller-produced
  evidence.
- **V3-04V3c3b** remains the sole PREPARE effect-proof authority. This service
  consumes only its exact genuine proof through the existing module-private
  handoff, which re-runs the complete proof, nested manifest, fingerprint/id,
  and one-object capability invariants.

No existing predecessor behavior, public API, version, schema, table,
migration, codec, key derivation, error taxonomy, or authority is changed.

## 3. Atomic-boundary ruling

No repository API, persistence adapter, schema, migration, or DomainJob
lifecycle change is required. The unchanged V3-04V1 checkpoint transaction
already proves, under one strict write boundary:

1. the registered occurrence and immutable parent identity/fingerprint;
2. the complete parent transition chain and current projection;
3. the complete checkpoint chain and exact sequence-1 predecessor;
4. the exact next sequence-2 PREPARE `COMPLETED` boundary;
5. PREPARE intent/completion operation-key equality;
6. current `RUNNING` status and the exact positive attempt/claim token; and
7. `scheduled_at <= occurred_at < lease_until` and `< deadline_at`.

The application read authorizes only one append attempt. Any reclaim, requeue,
new start, terminal transition, concurrent sequence-2 commit, lease/deadline
crossing, or chain corruption between read and write is decided again by that
transaction. The application never makes a second append call.

## 4. Public request and genuine-proof handoff

The public request is one frozen/slotted strict value:

```text
CompleteSidecarPrepareRequest
  proof: exact genuine SidecarPrepareEffectProof
  expected_attempt_count: exact positive int
  occurred_at: exact UTC-aware datetime
  claim_token: bounded non-empty exact str, repr=False
```

Request construction and service entry both call c3b's existing private
`_validate_genuine_prepare_effect_proof()` handoff. A direct or replaced proof,
exact-class clone, copied or reconstructed capability, subclass, mapping,
tuple, duck type, reflectively mutated top-level or nested value, wrong proof
contract/verifier identity/version, wrong phase, stale canonical fingerprint,
or foreign object rejects with c3b's fixed secret-safe typed rejection before
any port call.

The request carries no occurrence/job/manifest/work-plan/phase/kind/sequence,
predecessor, operation/idempotency key, evidence, checkpoint, projection,
completion boolean, retry flag, repository, source, clock, backend, path, or IO
handle. All command semantics except the current ownership/time capability are
derived by the service.

## 5. Narrow port and one initial current-state read

The service receives one injected structural Protocol:

```text
SidecarPrepareCompletionPort
  get(occurrence_id) -> DailyReviewSidecarOccurrence | None
  append_checkpoint(command) -> SidecarCheckpointRecord
```

The existing strict sidecar repository satisfies it directly. The service does
not reach into a connection, SQLite, a private repository member, the manifest
table, or a wrapper truth store.

Each invocation performs exactly one initial
`get(proof.occurrence_id)`. Absence, corruption, and read unavailability retain
their exact existing typed persistence categories. On the resulting immutable
occurrence, the service independently proves:

- exact occurrence id and complete parent `JobIdentity`/fingerprint equality;
- sequence 1 exists and is exactly PREPARE `INTENT`;
- the sequence-1 checkpoint id/fingerprint, intent idempotency key, operation
  key, predecessor pair, ordered evidence, phase, kind, and sequence equal the
  proof's binding;
- the proof's manifest is the exact c3b-proven committed C1 manifest and its
  occurrence, parent, intent, manifest id/fingerprint, work-plan id/ref/hash,
  work items, and every nested semantic still pass the c3b handoff;
- before a fresh append, the chain length is exactly one and the V3a projection
  is the current RUNNING PREPARE/`COMPLETED` proof cell with no prerequisite;
  and
- scheduled/claimed and terminal parent states never enter the append path.

A genuine proof may be stale relative to the current durable occurrence.
Genuineness, current chain position, durable binding, and current ownership/time
fences are separate fail-closed facts.

## 6. Canonical completion identity and evidence

The command operation key is exactly the persisted sequence-1 PREPARE INTENT
operation key, as required by V3-04V1. This slice invents no second operation
identity.

The service alone mints a completion idempotency key with a distinct schema and
opaque prefix:

```text
SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA
  = v3.daily-review-sidecar.prepare-completion.idempotency.v1
SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX
  = drspcik_
```

The suffix is SHA-256 over sorted-key, compact, UTF-8 canonical JSON. Its
domain-separated payload binds at least:

- occurrence id and the complete immutable parent identity/fingerprint;
- every exact sequence-1 INTENT field: checkpoint id/fingerprint,
  idempotency/operation keys, occurred time, predecessor id/fingerprint,
  authorized attempt count, and ordered evidence;
- c3b proof contract/verifier identity/version, proof id/fingerprint, phase,
  durable acceptance metadata, fact/artifact-set fingerprints, source-effect
  facts, candidates/packets, and code revision;
- the complete exact committed C1 manifest semantics and content address;
- the exact work-plan id, ref, and digest; and
- target phase PREPARE, kind `COMPLETED`, sequence 2, and exact predecessor.

No delimiter concatenation or `repr` may participate. Claim token, current
owner, request time, and current attempt are deliberately absent from the
idempotency identity so a valid reclaim can address the same exact proof-bound
completion, while the stored checkpoint's own canonical semantics still bind
the actual authorized attempt and occurrence time.

The sequence-2 checkpoint evidence is one fixed tuple in this exact order:

```text
(
  SidecarEvidenceRef(ref=proof.proof_id,
                     sha256=proof.proof_fingerprint),
  SidecarEvidenceRef(ref=proof.manifest.manifest_id,
                     sha256=proof.manifest.manifest_fingerprint),
  SidecarEvidenceRef(ref=proof.manifest.work_plan.plan_id,
                     sha256=proof.manifest.work_plan.sha256),
)
```

Thus the checkpoint directly binds the genuine effect proof, the exact
committed PREPARE manifest, and the exact committed work-plan identity. The
proof/manifest fingerprints and the completion idempotency payload transitively
bind all nested semantics, including the work-plan ref. Caller override,
reordering, omission, duplication, and alternate same-shape evidence reject.

## 7. Typed results, dispositions, and commit uncertainty

The additive frozen disposition vocabulary is:

```text
SidecarPrepareCompletionDisposition
  committed
  proof_or_state_mismatch
  not_at_prepare_intent
  already_advanced
  running_ownership_required
  terminal_parent
  ownership_or_time_fence_rejected
  current_state_changed
```

`committed` means only that the exact canonical sequence-2 record for this
request is durably proven. It may describe a fresh append or an exact
repository replay at prefix 2; it never claims which transaction physically
inserted the row. A replay succeeds only when sequence 2 is PREPARE
`COMPLETED` and every canonical record semantic is exact: occurrence/parent,
slot, predecessor, checkpoint id/fingerprint, operation/idempotency keys,
authorized attempt, occurrence time, and the complete three-entry evidence
tuple. Phase/kind equality, the right proof alone, or a same-shape key is not
enough.

Later advancement is never silently collapsed into replay success. An initial
prefix greater than 2 returns `already_advanced`; an advancement first observed
after a proved-no-write append rejection/conflict returns
`current_state_changed`. Under an unknown store outcome, later advancement does
not prove this invocation's exact bounded outcome and therefore remains commit
unknown.

The frozen result carries the proof's exact occurrence id, genuine proof,
disposition, current/original V3a projection, and a checkpoint only for
`committed`. A module-private capability bound to the complete result semantics
is required for the committed result. Direct construction re-runs c3b proof
validation and the full disposition/record/projection matrix. A direct, copied,
replaced, subclassed, duck-typed, or reflectively mutated result/capability;
foreign occurrence/proof/projection/record; or wrong slot/key/evidence cannot
forge a committed outcome. The capability is repr/equality/hash excluded.

The new unresolved-outcome exception is distinctly named
`SidecarPrepareCompletionCommitUnknown` so it cannot collide with c2b's
existing `SidecarPrepareCommitUnknown`. It has one fixed secret-safe message.
After `SidecarStoreError`, the service performs at most one strict read and
returns `committed` only if the current chain ends at sequence 2 and that exact
record reconstructs the originally minted command byte-for-byte in canonical
semantics. Absence, mismatch, unchanged prefix, foreign completion, or later
advancement raises commit unknown. A resolution read that itself fails or finds
corruption propagates that exact typed category. There is no retry.

After the repository's typed checkpoint rejection/conflict (a proved-no-write
outcome), at most one strict read classifies the exact durable state: exact
prefix-2 replay, mismatch, missing intent, current-state advancement,
scheduled/claimed, terminal, or unchanged RUNNING fence rejection. It never
attempts another append.

All fixed errors and public `repr` values exclude claim tokens, raw proof or
manifest facts, refs, hashes, packet/work-plan bytes, SQL text, source exception
text, paths, credentials, and secret sentinels. Exception chaining is
suppressed at fixed secret-safe boundaries.

## 8. One-step algorithm

For one request the service performs only this bounded flow:

1. validate the exact request and genuine c3b proof;
2. make one strict occurrence read by the proof's occurrence id;
3. independently prove occurrence, parent, sequence-1 intent, proof, manifest,
   and work-plan bindings;
4. if prefix is 0, return `not_at_prepare_intent`; if the sequence-1 or proof
   binding differs, return `proof_or_state_mismatch`;
5. if prefix is exactly 2, return `committed` only for the one exact minted
   sequence-2 record, otherwise `already_advanced`; if prefix is greater than
   2, return `already_advanced` without treating the old slot as replay;
6. at exact prefix 1, map scheduled/claimed to
   `running_ownership_required` and completed/failed/expired to
   `terminal_parent`;
7. only for the exact current RUNNING/no-prerequisite prefix-1 projection,
   derive the command and call `append_checkpoint()` once;
8. accept a returned record only when every minted command/record semantic is
   exact, then return the service-minted `committed` result;
9. after checkpoint rejection/conflict or store uncertainty, perform at most
   one strict read and apply section 7; and
10. stop. There is no next-intent append, phase loop, retry, reclaim, renewal,
    sleep, backoff, parent transition, or delivery.

## 9. TOCTOU and fence rulings

- Competing invocations can both read prefix 1, but V3-04V1 serialization and
  chain uniqueness permit at most one sequence-2 checkpoint.
- A reclaimed current owner may complete the same proof-bound PREPARE intent
  with its new attempt/token/time. A stale owner cannot claim or append it.
- Equality at `lease_until` or `deadline_at` rejects; there is no grace window.
- The repository re-proves the exact current claim token, attempt, status,
  lease, deadline, parent chain, checkpoint chain, and predecessor inside the
  append transaction.
- A returned checkpoint is not trusted merely because the port returned it;
  the service independently reconstructs the complete minted record.
- No race or uncertain outcome causes a second append.

## 10. Allowed implementation surface

- one new module `trader/application/sidecar_prepare_completion.py`;
- additive public exports from `trader.application` for the constants, request,
  result, disposition, port, service, and distinctly named commit-unknown
  exception;
- one focused hermetic adversarial module
  `tests/test_v3_sidecar_prepare_completion.py`;
- narrow own-package import/API/AST/test-set guard updates needed to recognize
  those additive symbols;
- this ADR's later implementation/review evidence update.

The new module may import only the standard library, public pure `trader.jobs`
contracts/projector, `SidecarPrepareEffectProof` plus c3b's private genuine
proof validator, and the public persistence error taxonomy. It may not import
c1/c2a/c2b/c3a operations, the c3b verifier/source, a concrete repository,
SQLite/schema/codec, COLLECT completion/proof, Agent/Gateway/backend/route,
runtime/Prefect/scheduler, Product Control, filesystem/path/environment,
network/subprocess, V2, strategy, risk, approval, execution, settlement,
delivery, CLI/Web, prompt/cron/config, fairness, or capacity modules.

Existing c1/c2a/c2b/c3a/c3b and V3-04V1/V3a/V3b1/V3b2a/V3b2b code and public
contracts remain unchanged.

## 11. Explicitly forbidden surface

This slice must not:

- mint, reconstruct, copy, loosen, or publicly expose the c3b genuine-proof
  capability or private handoff;
- call the c3b verifier/source, c3a producer, c2a assembler, c2b persistence,
  C1 manifest acceptance, or any PREPARE execution effect;
- append sequence-3 SPAWN `INTENT`, run or spawn a task, append another
  `COMPLETED`, finalize the parent, or loop to another phase;
- add a table, migration, schema generation, repository method, second ledger,
  concrete adapter, or change V3-04V1 transaction semantics;
- implement #260 expected-vs-actual real-world source/candidate/task/artifact/
  delivery completeness, source sufficiency, semantic health, baseline
  advancement, or #229 fairness/capacity/admission/rotation/retry policy;
- add Product Control, Prefect, scheduler, CLI/API/Web/UI, Agent/backend/runtime
  composition, prompts, cron, config, V2, or production wiring;
- change strategy, research regime, model routing, calibration, risk, sizing,
  approval, execution, settlement, trading, or production-cutover authority;
- touch `data/`, `data/trader.db`, production files/artifacts, credentials,
  providers, or network; or
- refactor or optimize adjacent modules beyond the narrow additive guards and
  exports above.

## 12. Acceptance and adversarial matrix

1. One genuine current c3b proof plus exact current RUNNING ownership appends
   one and only one sequence-2 PREPARE `COMPLETED` checkpoint.
2. Direct/clone/replaced/subclass/mapping/tuple/duck proofs, copied or foreign
   capabilities, and copied/rebound completion result capabilities reject
   before authority is granted; request and service entry both revalidate.
3. Reflective mutation of any proof field or nested manifest input, work item,
   task, route, blind packet, output, work-plan, source fact, candidate, or
   packet rejects with the fixed c3b secret-safe error before any port call.
4. Wrong candidate/occurrence/parent identity or fingerprint, intent checkpoint
   id/fingerprint, phase/kind/sequence, operation/idempotency key, predecessor,
   intent evidence, manifest id/fingerprint, work-plan id/ref/hash, proof id/
   fingerprint, durable metadata, code revision, or source/candidate fact fails
   closed.
5. Prefix 0 returns `not_at_prepare_intent`; wrong sequence-1 binding returns
   `proof_or_state_mismatch`; exact prefix 2 replays only the byte-for-byte
   canonical completion; conflicting sequence 2 and prefix 3+ return
   `already_advanced` with zero writes.
6. Scheduled/claimed parents require running ownership; completed/failed/
   expired parents are terminal. Wrong/stale token or attempt, reclaim, requeue,
   new start, lease equality/expiry, deadline equality/expiry, pre-scheduled
   time, and after-read ownership/time drift cannot append.
7. Repeated calls and exact repository replay never duplicate sequence 2.
   Same/different-request two-connection races leave at most one valid row and
   each invocation makes at most one append attempt.
8. Store rejection/conflict performs at most one resolution read, no retry, and
   returns only the exact replay or a strict non-commit disposition. Store
   exception/unknown commit performs at most one read and returns success only
   for the exact chain-ending sequence-2 record; otherwise the fixed
   `SidecarPrepareCompletionCommitUnknown` is raised.
9. Absent, unavailable, corrupt, conflicting, rejected, changed-state, and
   commit-unknown outcomes remain distinct. No exception source text or secret
   data leaks through `str`, `repr`, context, or cause.
10. The completion idempotency key and exact three-entry evidence tuple are
    deterministic, canonical, domain-separated, proof/intent/manifest/work-plan
    bound, stable across a valid reclaim, and distinct when any covered fact
    changes. Caller override and non-canonical ordering are impossible.
11. Returned-record validation covers every canonical checkpoint semantic,
    including authorized attempt and occurrence time. A port-returned foreign,
    partial, same-shape, wrong-slot, wrong-proof, wrong-manifest, or wrong-plan
    record cannot mint `committed`.
12. Direct construction, `dataclasses.replace`, subclassing, exact-class clone,
    copied mint, and reflective mutation cannot forge a committed result. All
    zero-write dispositions enforce their exact projection/state matrix.
13. Exact-class/AST/import/API guards prove no c3b minting/verification, c1/c2a/
    c2b/c3a behavior change, SPAWN intent, task spawn, phase loop, Agent/runtime,
    Product Control, Prefect, scheduler, IO, V2, #260, #229, delivery, strategy,
    risk, approval, execution, settlement, trading, or production authority.
14. The predecessor c1 manifest/codec/repository/schema, c2a assembler, c2b
    persistence, c3a producer, c3b proof, occurrence/checkpoint/continuation/
    issuance, COLLECT proof/completion, routing/Gateway/C2a/C2b, Product
    Control, packaging, and characterization suites remain unchanged and green.
15. All tests are hermetic: in-memory fakes or `tmp_path`/
    `AUTO_POLYMARKET_DB_PATH` isolated stores only. They never read, move,
    rename, replace, or mutate `data/` or `data/trader.db` and contact no real
    provider, runtime, network, credential, or production artifact.

## 13. Required validation and review gate

The implementation must run and record:

1. the focused new PREPARE completion suite;
2. complete c3b, c3a, c2a, c2b, and C1 manifest suites;
3. affected sidecar occurrence/repository/continuation/issuance and COLLECT
   completion regression suites;
4. package, Product Control, AST/import/API, and characterization guards;
5. all `test_v3*.py` tests;
6. the Windows-compatible characterization selection;
7. the full suite, with environment-only failures reproduced on the exact
   baseline rather than waived;
8. changed-file Ruff and `git diff --check`; and
9. the project Agent fixture smoke because this is orchestration behavior;
   fixture smoke proves harness wiring only, never a production trajectory.

Codex owns this ADR, boundaries, acceptance criteria, and review decision. Only
after this plan-only commit may Claude Code, using the operator-configured
model, perform concrete code/test/export edits. Claude returns only a concise
summary, changed-file list, and validation conclusions. Codex independently
reviews the exact implementation head adversarially and sends every concrete
finding back to Claude Code until Codex explicitly records **PASS**.

The PR targets **v3 only**. Merge requires exact-head review PASS plus green
self-hosted `focused-tests`, `v3-characterization`, and `full-suite`. After
merge, #143 and #181 must record the exact consumed and unconsumed semantics.
The primary `v3` checkout may be safely fast-forwarded; `master` and production
remain untouched. The feature branch/worktree must then be cleaned up.

## 14. Compatibility, rollback, and semantic accounting

This is an additive, pre-cutover application API over unchanged V3-04V1 and
V3-04V3c3b contracts. No production call site or adapter is installed. Rollback
is a code revert only; no data, manifest, checkpoint in production, artifact,
prompt, config, cron, provider, or credential action exists to undo.

Semantic accounting:

- **#142/#226/#255/#322 / L-001:** consumed only for one bounded deterministic
  proof-gated PREPARE completion append. Prompt/session/process/self-report
  observations grant no authority.
- **L-008:** exercised by hermetic race/failure/tamper tests only; live data is
  never touched.
- **L-010:** the current claim token is repr-excluded fencing input only and is
  never fingerprinted, persisted as evidence, or exposed.
- **L-012/L-013:** absence, invalid input, mismatch, conflict, corruption,
  store failure, changed state, and commit uncertainty remain distinct and
  fail closed.
- **L-015:** the exact c3b proof plus completion row proves only this bounded
  PREPARE step, not global completeness, health, next-phase success, or
  delivery.
- **#260:** explicitly **not consumed**. The c3b proof remains complete only
  relative to its bounded inventory and committed manifest.
- **#229:** explicitly **not consumed**. No queue, admission, rotation,
  fairness, capacity, retry, or scheduling policy is added.
- **Research Regime Promotion Gate:** unchanged. No production input, prompt,
  route, model, evaluator, threshold, or cohort is activated.

## 15. Explicit next slice, not started here

After c3c merges, the likely next independently contracted slice is the
sequence-3 SPAWN `INTENT` foundation/application boundary. It must receive its
own Codex-owned ADR and review gate. This task does not design, mint, append, or
execute that boundary and grants it no implied API or authority.

## 16. Codex review record

Codex independently reviewed the exact implementation head
`5bbf323892747f409f49fb349b3a5a17522cff18` after two correction rounds and
records **REVIEW PASS**.

The initial Claude Code implementation was committed as
`dd5b2474532dea2b2ca1ee93193d525d319dd9e0`. R1 found two blocking defects:

1. the initial and post-rejection replay paths inspected the old sequence-2
   slot under prefixes greater than 2 and could return `committed`, violating
   the frozen later-advancement ruling; and
2. the committed-result capability was bound only to equal semantics, so an
   exact-class clone or `dataclasses.replace` value could reuse the original
   capability and masquerade as a second committed result.

Claude Code corrected R1 in
`ced8d197c7512bbbbd86818bd68842418ddd91dc`: committed replay now requires the
chain to end at sequence 2 in the initial, proved-no-write, result-matrix, and
commit-unknown paths; prefix 3+ maps only to the specified advancement outcome;
and the result capability gained a c3b-style one-object bind. New tests prove
that the service's own exact sequence-2 record followed by sequence-3 SPAWN
intent is never replay success, including when an equal concurrent command and
sequence 3 land before a typed conflict.

R2 then found that `copy.copy()` could bypass dataclass construction and create
a second committed result carrying the original bound capability; optional
manual revalidation was insufficient. Claude Code corrected R2 in the reviewed
head `5bbf323892747f409f49fb349b3a5a17522cff18`: committed-result shallow/deep
copy and reduce/pickle reconstruction now reject immediately with fixed
secret-safe errors, capability copying rejects, and harmless zero-write values
remain copyable. Direct clone, replacement, copied capability, shallow/deep
copy, pickle, replay-after-advancement, concurrent advancement, and original
object revalidation regressions cover the repaired boundaries.

The reviewed implementation stays inside the approved surface: one new
application service and focused test module, additive package exports, and
narrow package/Product-Control/repository guard recognition. V3-04V1 and
c1/c2a/c2b/c3a/c3b remain unchanged. There is no schema/migration, sequence-3
SPAWN issuance, task spawn, Agent/backend/runtime composition, Product Control,
Prefect, scheduler, CLI/API/Web/UI, V2, production data/IO, #260 completeness,
#229 fairness/capacity, strategy, research-regime, risk, approval, execution,
settlement, or trading authority.

Claude Code's exact-head local evidence: focused c3c suite 82 passed; affected
c1/c2a/c2b/c3a/c3b/COLLECT/issuance/sidecar/Product-Control/packaging suites 804
passed, 1 skipped; all `test_v3*.py` 4,394 passed, 10 skipped;
Windows-compatible characterization 15 passed, 6,866 deselected; fixture-only
Agent smoke 5/5; changed-file Ruff and `git diff --check` clean. Its earlier
full-suite run reported 6,846 passed, 15 skipped, with 17 Windows-environment
failures reproduced identically on the unmodified plan baseline; the known four
Unix-only `fcntl` collection errors also remain pre-existing. Codex independently
reran the c3c/c3b/COLLECT suites (202 passed), the complete c1/c2a/c2b/c3a
suites (260 passed), changed-file Ruff, and `git diff --check`; all passed.

The required self-hosted `focused-tests`, `v3-characterization`, and
`full-suite` checks must still be green on the final PR head before merge.
