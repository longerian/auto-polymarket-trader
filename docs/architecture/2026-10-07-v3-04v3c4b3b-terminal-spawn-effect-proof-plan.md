# V3-04V3c4b3b terminal per-unit spawn-effect proof

Status: **FROZEN PLAN — implementation complete; Codex review PASS**
Date: 2026-10-07
Parent: #143
Semantic-port ledger: #181
Base / merge target: `v3` at `22fa7e4acd57824dfd1eaefeb0c90d1d73c97bfd`
Predecessor: V3-04V3c4b3a / PR #370
Owner and reviewer: Codex
Implementer: Claude Code using the operator-configured model

## 1. Decision

The next independent #143 slice is **V3-04V3c4b3b**. It adds only one
isolated read-only application verifier and one immutable content-addressed
per-unit spawn-effect proof.

The verifier independently strict-reads one exact durable c4b2 provider
authorization, its one exact original c4b2 outcome, and the complete bounded
c4b3a reconciliation history for that authorization. It may mint a proof only
from one of two terminal truth forms:

1. **terminal original** — the immutable original c4b2 outcome is
   `ACCEPTED` or `REJECTED`, and reconciliation history is exactly empty; or
2. **terminal reconciled** — the immutable original c4b2 outcome remains
   `UNKNOWN`, and the canonically ordered immutable c4b3a history ends in
   exactly one `ACCEPTED` or `REJECTED` observation after zero or more
   `UNKNOWN` observations.

`ACCEPTED` proves only that the exact provider request for the exact selected
spawn unit was accepted, with the exact external handle justified by the
terminal durable evidence. `REJECTED` is a distinct terminal proof that the
exact provider request for that unit was rejected and therefore carries no
external handle. `UNKNOWN`, absence, malformed, mismatched, aliased,
ambiguous, conflicting, unavailable, or commit-uncertain evidence never mints
a proof.

The verifier never trusts a c4b3a application result, a caller boolean, a
provider return, or a reconstructed history. It performs no provider query,
spawn call, mutation, append, retry, current-time read, external IO, or
sequence-4 transition.

## 2. Authority and safety boundary

### This slice owns

- one closed request carrying the exact expected c4b2 attempt/outcome pair;
- one narrow read-only source Protocol exposing exactly the existing strict
  c4b2 attempt read, c4b2 outcome read, and bounded c4b3a history read;
- independent reconstruction and validation of the complete c4b2 pair and
  the complete bounded c4b3a history;
- the closed distinction between `terminal_original` and
  `terminal_reconciled` proof source;
- the closed distinction between accepted spawn effect and rejected/no-spawn
  effect;
- canonical proof payload, fingerprint, id, and exact replay semantics;
- one module-private object-bound proof capability and one private validation
  handoff for a future separately reviewed sequence-4 slice; and
- fixed secret-safe rejection and representation behavior.

### This slice does not own

- a provider query, reconciliation query, spawn call, concrete provider or
  adapter, network/process/session/credential/environment/filesystem IO;
- any write, proof table, schema generation, migration, decoder, second
  ledger, repository mutation, retry, backoff, loop, or scheduling policy;
- a child `DomainJob`, Agent task/result, session, artifact, publication,
  output validation, task execution, task success, or semantic success;
- sequence-4 `SPAWN COMPLETED`, any checkpoint append, parent transition,
  run completion, health, GREEN, or Product Control truth;
- expected-versus-actual source/task/spawn/artifact/publication/delivery
  completeness (#260);
- fairness, capacity, admission, concurrency, rotation, reservation, or retry
  policy (#229);
- Prefect, scheduler, CLI/API/Web/UI, OpenClaw/Gateway runtime composition,
  V2, production, or live data access; or
- strategy, research, model routing, calibration, risk, approval, execution,
  settlement, or trading behavior.

Production behavior remains unchanged. V2 remains production authority.

## 3. Predecessor truth and non-overwrite ruling

c4b2 persists one immutable pre-call authorization and one immutable original
outcome for one exact c4b1 request and selected c4a unit. Its original outcome
is permanently one of `ACCEPTED`, `REJECTED`, or `UNKNOWN`. c4b3a never
rewrites that row. For an original `UNKNOWN`, c4b3a may append immutable
provider-neutral reconciliation observations, preserving every prior
`UNKNOWN` and allowing at most one terminal observation.

This slice preserves that separation:

- an original `ACCEPTED`/`REJECTED` is proof source
  `terminal_original`; the history must be empty and no reconciliation value
  is invented or attached;
- an original `UNKNOWN` remains visibly `UNKNOWN`; a later terminal
  observation is proof source `terminal_reconciled`, and the complete bounded
  history remains attached to the proof; and
- the final proof disposition never changes, replaces, or hides the original
  outcome or any earlier observation.

An application result returned by c4b3a carries no proof authority and is not
an allowed input. Only the durable values returned by the three strict source
reads may establish terminal truth.

## 4. Public request and source port

Add one new application module:

```text
trader/application/sidecar_spawn_effect_proof.py
```

The public request is:

```text
VerifySidecarSpawnEffectRequest
  attempt_record       # exact expected durable c4b2 authorization record
  outcome_record       # exact expected durable c4b2 original outcome record
```

Both values are pure expectations with zero authority. Request construction
and verifier entry independently require exact classes, rerun both complete
constructors, and re-prove the complete c4b2 pair binding. A direct equal
reconstruction of either record grants nothing unless all three source reads
prove the same durable scene.

The source Protocol exposes exactly:

```text
get_spawn_provider_attempt(provider_idempotency_key)
get_spawn_provider_outcome(authorization_id)
list_spawn_provider_reconciliations(authorization_id)
```

The verifier invokes each method exactly once and in that order. There is no
write, raw row, SQL, connection, generic lookup, handle lookup, provider port,
clock, or second store on the application surface. The existing isolated V3
sidecar repository already provides these strict decoding semantics; no
repository or schema change is required.

The c4b2/c4b3a codecs remain the sole hostile-byte boundary: duplicate JSON
keys at every depth, oversized bytes/depth/list/text/history, non-finite
values, invalid UTF-8/encoding, noncanonical JSON/time, unknown enums,
booleans-as-integers, missing/extra keys, redundant-column drift, and derived
identity drift remain typed corruption before values reach this verifier.
This slice adds no decoder or normalization path.

## 5. Independent durable pair validation

The verifier first reruns the request's complete invariants, then performs:

1. one attempt read using the expected outcome's provider idempotency key;
2. exact-class, complete-constructor, and exact-value equality against the
   expected attempt record;
3. one outcome read using the expected attempt's authorization id;
4. exact-class, complete-constructor, exact-value equality against the
   expected outcome record; and
5. the public c4b3a complete pair-binding predicate over the two durable
   values.

Absence, wrong type, different valid record, subclass, mapping/tuple/duck
value, reflective mutation, constructor failure, or any binding drift rejects
before history can authorize a proof.

The complete durable pair transitively binds, without caller override:

- occurrence id and complete parent `JobIdentity`/fingerprint;
- sequence-3 SPAWN INTENT checkpoint id/fingerprint, operation key, and
  idempotency key;
- c4a descriptor contract/id/fingerprint/unit count;
- selected unit global/work-item/task ordinals and unit id/fingerprint;
- work-item id/semantic digest, task id/spec digest, route id/fingerprint,
  blind-packet id/digest, and exact ordered output expectations;
- c4b1 attempt id/fingerprint/idempotency key/state/ordinal/authorized parent
  attempt and requested/recorded times;
- c4b2 provider binding, provider request id/fingerprint/idempotency key and
  dispatch time;
- c4b2 authorization id/fingerprint/recorded time; and
- original outcome schema/id/fingerprint/state/reason/handle/observed and
  recorded times.

## 6. Complete bounded history validation

The verifier always performs the one history read, including for a terminal
original outcome. The result must be an exact tuple within the frozen c4b3a
maximum history-row bound. Every item must be an exact
`SidecarSpawnProviderReconciliationObservationRecord`; its complete record,
observation, request, reconciliation binding, nested c4b2 binding, canonical
fingerprints/ids, state/reason/handle matrix, and time floors are revalidated.

For an original `UNKNOWN`, the verifier independently derives the one
canonical reconciliation binding and request from the durable c4b2 pair. Every
history row must carry exactly that request and pass the public complete
pair-binding predicate. The tuple must be in strict canonical
`(provider_observed_at, observation_id)` order, contain no duplicate id, and
contain at most one terminal observation. A terminal observation must be the
last row; any later `UNKNOWN` would contradict c4b3a's immutable terminal
fence and therefore rejects.

For an original `ACCEPTED` or `REJECTED`, history must be the exact empty
tuple. Any row is impossible under the c4b3a contract and rejects rather than
being ignored.

These rules reject cross-unit, cross-intent, cross-parent, cross-occurrence,
cross-attempt, foreign-binding, or pair-compatible-but-different-request
history. The existing c4b2/c4b3a repository transaction remains responsible
for global external-handle uniqueness across both tables. This proof accepts a
handle only from the exact terminal row of the exact strict-read scene and
fingerprint-binds it; substituting or copying another handle, row, unit, or
occurrence cannot revalidate or mint authority.

## 7. Terminal classification

The closed proof-source vocabulary is:

```text
SidecarSpawnEffectProofSource
  terminal_original
  terminal_reconciled
```

The closed final-effect vocabulary is:

```text
SidecarSpawnEffectDisposition
  accepted
  rejected
```

The exact matrix is:

| Original outcome | History | Proof source | Final effect | Handle |
|---|---|---|---|---|
| `ACCEPTED` | empty | terminal original | accepted | exact original handle |
| `REJECTED` | empty | terminal original | rejected | none |
| `UNKNOWN` | zero or more unknowns, then accepted | terminal reconciled | accepted | exact terminal observation handle |
| `UNKNOWN` | zero or more unknowns, then rejected | terminal reconciled | rejected | none |
| `UNKNOWN` | empty or unknown-only | none | none | none |

Every other combination is malformed or conflicting and rejects. In
particular, normal return, absence, `UNKNOWN`, a containment reason, a
reconciliation application disposition, or an external handle by itself is
never terminal evidence.

## 8. Immutable proof contract

The proof is an exact-class frozen value carrying at least:

```text
proof_contract_version
verifier_identity
verifier_version
proof_id
proof_fingerprint
attempt_record
outcome_record
reconciliation_history       # complete exact tuple, empty for original truth
proof_source                  # terminal_original | terminal_reconciled
effect_disposition            # accepted | rejected
terminal_observation_id       # present only for reconciled truth
terminal_observation_fingerprint
justified_external_handle     # present only for accepted truth
private object-bound capability
```

The proof constructor reruns the complete pair and complete-history validation
from one private single source of truth, re-derives the terminal source/effect/
terminal-observation/handle matrix, and rejects any caller-selected final
semantics. It also reruns every nested predecessor constructor so reflective
mutation cannot hide behind unchanged content-address strings.

The versioned domain-separated canonical fingerprint payload covers every
proof semantic except the derived proof id/fingerprint and private capability.
It covers the complete nested c4b2 authorization/provider-request/unit scene,
the complete original outcome, every complete c4b3a observation in canonical
order including store-recorded times, terminal source, final disposition,
terminal observation identity when present, and justified handle. No
delimiter concatenation, `repr`, caller serialization, or ambiguous omission
participates.

The proof id uses a distinct domain separator and binds at least the exact
authorization id, original outcome id, terminal source, terminal evidence id
(the original outcome id or terminal observation id), final disposition, and
proof fingerprint. Exact durable replay therefore produces the same semantic
proof, fingerprint, and id; any occurrence, unit, request, outcome, history,
source, disposition, or handle change produces a different or invalid proof.

## 9. Proof authority and anti-forgery

Direct construction of a usable proof is impossible. The exact proof class
requires one module-private capability snapshot bound to every public semantic
and to exactly one original proof object. The capability is excluded from
equality, hash, fingerprint, and repr. A private, non-exported
`_validate_genuine_spawn_effect_proof` handoff reruns the complete proof
constructor and object binding for a future separately reviewed sequence-4
slice; it mints nothing and performs no read or write.

Exact replay through a new verifier invocation may mint a new genuine proof
object with the same content address. That is read-only replay, not duplicate
spawn or checkpoint authority. A direct constructor, dataclass replacement,
subclass, mapping/tuple/duck type, shallow/deep copy, serialization/pickle/
reduce reconstruction, copied capability, capability reused against a second
equal object, or reflective nested mutation cannot pass the private handoff.

The proof's fixed repr contains no values. Every rejection uses fixed text and
suppressed exception chaining; no payload JSON, provider request content,
route/packet/output content, handle, id/fingerprint/idempotency key, source
exception text, SQL, path, URL, environment, credential, prompt, session,
claim token, or hostile value is rendered.

## 10. Exact application algorithm

`verify_spawn_effect(request)` performs exactly:

1. exact request, c4b2 records, and complete pair revalidation;
2. one strict c4b2 attempt read and exact equality/binding proof;
3. one strict c4b2 outcome read and exact equality/binding proof;
4. one strict bounded c4b3a history read;
5. complete history validation under section 6;
6. deterministic terminal classification under section 7;
7. rejection if terminal truth is absent or conflicting; and
8. canonical proof derivation, private capability mint, proof construction,
   and one final complete self-revalidation.

Every source exception, typed store unavailability/corruption, or unexpected
read failure becomes or remains a fixed secret-safe fail-closed error and
mints no proof. This read-only slice has no commit operation and therefore no
local commit-uncertainty recovery path. If an invoked source reports commit
uncertainty, nothing is inferred and no proof is minted. A later independent
invocation may prove only whatever exact durable rows the strict reads then
return; it never treats the earlier exception as terminal evidence.

There is no loop except bounded tuple validation, recursion, sleep, retry,
fallback, second read, provider query, append, spawn, or external mutation.

## 11. Allowed implementation surface

- this frozen ADR and a later factual review record;
- new `trader/application/sidecar_spawn_effect_proof.py`;
- additive public exports and package documentation in
  `trader/application/__init__.py` for the public contract/version constants,
  enums, request, proof, source Protocol, rejection, and verifier;
- one focused hermetic adversarial suite
  `tests/test_v3_sidecar_spawn_effect_proof.py`; and
- narrow existing package/Product-Control/manifest/AST/import/API/test-set
  guard updates required to recognize the additive isolated application
  module.

No c4a, c4b1, c4b2, or c4b3a source module may change. No persistence,
repository, schema, fixture, migration, runtime, composition, production, V2,
or trading module may change.

The new module may import only the standard library and public pure contracts
from `trader.persistence.sidecar_spawn_provider_outcome` and
`trader.persistence.sidecar_spawn_provider_reconciliation`. It must not import
the c4b3a application result/service, concrete repository, persistence schema,
Agent/OpenClaw/Gateway/backend/runtime/network/process/credential code,
scheduler, Prefect, Product Control, CLI/API/Web/UI, V2, strategy, research,
risk, approval, execution, settlement, or trading modules.

## 12. Acceptance and adversarial matrix

### Terminal truth and exact replay

1. Original accepted plus empty history mints terminal-original accepted proof
   with the exact original handle.
2. Original rejected plus empty history mints terminal-original rejected proof
   with no handle and preserves rejection as no-spawn-effect truth.
3. Original unknown plus canonical unknown-prefix and final accepted mints
   terminal-reconciled accepted proof with the exact reconciled handle and
   complete history.
4. Original unknown plus canonical unknown-prefix and final rejected mints
   terminal-reconciled rejected proof with no handle and complete history.
5. Exact verification replay produces the same proof id/fingerprint and equal
   public semantics without any write or external IO.
6. Original unknown with absent/empty/unknown-only history never mints.

### Reads, mismatch, conflict, and aliasing

7. Each source method is called exactly once, in order, for every invocation;
   a failure stops immediately with no later read.
8. Missing, wrong-type, subclass, different-valid, or reflectively mutated
   attempt/outcome rejects; the complete pair predicate must pass.
9. History must be an exact bounded tuple with exact-class constructor-valid
   rows, canonical strict ordering, unique ids, exact canonical request and
   pair binding, at most one terminal, and terminal only as the final row.
10. Nonempty history for an original terminal, multiple/opposing terminal
    rows, post-terminal unknown, foreign reconciliation binding,
    pair-compatible-but-different request, or state/reason/handle/time drift
    rejects.
11. Cross-unit, occurrence, parent, intent, descriptor, c4b1 request, c4b2
    request/authorization/outcome, or c4b3a evidence substitution rejects.
12. Accepted handle absence/drift/copy from another scene and every handle on
    rejected/unknown truth reject; rejected proof always carries no handle.

### Capability and secret safety

13. Direct construction, exact-class clone, replace, shallow/deep copy,
    pickle/reduce, subclass, mapping/tuple/duck substitution, copied/reused
    capability, and nested reflective mutation fail the private authority
    handoff.
14. Hostile sentinels never appear in proof repr, request repr, errors, or
    exception chains.
15. Store failure, corruption, and reported commit uncertainty stay distinct
    from absence and terminal truth and never mint.

### Scope and characterization

16. AST/import/API guards prove no provider/reconciliation query, spawn call,
    network/process/credential/filesystem/current-time IO, write, repository
    mutation, sequence-4 append, child job, AgentResult success, completeness,
    GREEN, scheduler/runtime/UI, V2, production, or trading authority.
17. c4a/c4b1/c4b2/c4b3a source/API characterization remains byte-for-byte
    unchanged; no proof can be forged or copy-reused as downstream authority.

## 13. Validation gate

Before Codex review PASS:

1. focused c4b3b proof/adversarial tests;
2. focused c4a+c4b1+c4b2+c4b3a predecessor suites;
3. all `test_v3*.py` tests;
4. the V3 characterization command used by CI;
5. Agent fixture smoke because this is an orchestration authority boundary
   (fixture evidence only, never production-trajectory proof);
6. the full repository suite with platform/environment baseline separated from
   new failures;
7. Ruff on changed Python;
8. `git diff --check`, public API/AST/import review, and exact-head adversarial
   Codex review; and
9. required PR checks `focused-tests`, `v3-characterization`, and `full-suite`
   green on the final exact head.

## 14. Semantic accounting

Consumed narrowly:

- **L-001 / #142 / #226 / #255 / #322:** only for one deterministic
  provider-neutral read-only terminal per-unit effect proof with exact replay
  and no repeated external effect;
- **L-008:** hermetic fake-source, malformed history, binding/alias,
  capability, and failure-injection evidence only;
- **L-012/L-013:** original terminal truth, reconciled terminal truth,
  unresolved/absent evidence, mismatch, conflict, corruption, store failure,
  and commit uncertainty remain distinct and fail closed; and
- **L-015:** original outcome, reconciliation observations, per-unit effect
  proof, checkpoint progress, child semantics, and run health remain separate.

Explicitly unconsumed:

- sequence-4 SPAWN completion and child `DomainJob` creation;
- AgentResult validation, child execution, output publication, or semantic
  success;
- #260 global completeness/GREEN and #229 fairness/capacity/retry;
- concrete OpenClaw/Gateway/network/process adapter or runtime composition;
- COLLECT/FINALIZE/Product Control/Prefect/scheduler/UI/V2/production; and
- every research-regime, strategy, risk, approval, execution, settlement, and
  trading semantic.

Behavior change: yes, isolated pre-cutover V3 proof authority only.
Production behavior change: no.

## 15. Immediate next slice, not started

Only a later separately planned and reviewed slice may decide whether and how
the exact set of genuine c4b3b per-unit proofs is sufficient to append a
sequence-4 SPAWN completion. That later boundary must define the rejected-unit
policy, exact descriptor-wide proof inventory, completeness relation, current
parent ownership/fences, checkpoint evidence, replay/commit-uncertainty
semantics, and whether child-job creation is separate. Nothing in c4b3b makes
that decision or grants sequence-4 authority.

## 16. Codex exact-head review record

Claude Code, using the operator-configured model, implemented the frozen plan
in commit `4d23beea67bb3efd6bf4f8a964a5b34a6ec7dd61`. Codex independently
reviewed that exact implementation head and records **PASS** with no blocking
finding.

The review confirmed:

- the verifier owns only the three frozen read semantics and invokes each at
  most once, in order, with no provider query, spawn, write, retry, clock, or
  external IO;
- original terminal truth is admitted only with empty reconciliation history,
  while reconciled terminal truth preserves the original `UNKNOWN` and binds
  the complete canonically ordered history;
- accepted and rejected proofs remain distinct, with an exact justified handle
  only for accepted truth;
- the proof content address transitively binds the complete c4a/c4b1/c4b2
  scene and every c4b3a row, while constructor replay and the private
  one-object capability reject direct construction, clone/copy/replacement,
  serialization, cross-scene substitution, and reflective mutation; and
- no predecessor source, persistence/repository/schema surface, runtime,
  production, V2, trading behavior, or `data/` path changed.

Independent local validation on Windows:

- c4b3b focused/adversarial suite: `37 passed`;
- complete c4a/c4b1/c4b2/c4b3a predecessor chain: `263 passed`;
- Product Control/package/repository guards: `147 passed, 1 skipped`;
- all `test_v3*.py`: `4694 passed, 10 skipped`;
- V3 characterization with the four known POSIX-only collection modules
  excluded: `15 passed, 7166 deselected`;
- Agent fixture smoke: `5/5 PASS` (fixture evidence only, not production
  trajectory proof);
- CI focused set: `466 passed`; its two remaining Windows-only failures are
  unchanged path-separator assertions in `tests/test_delegation.py`;
- full repository run with the four known `fcntl` collection modules excluded:
  `7149 passed, 15 skipped`, with 17 unchanged Windows-only failures from
  POSIX path/`fcntl`, locale, or temp-path assumptions in untouched code; and
- Ruff on every changed Python file, compile check, implementation diff check,
  package/API/AST/import review, and predecessor source-digest guards: PASS.

Required Linux PR checks `focused-tests`, `v3-characterization`, and
`full-suite` remain the merge gate for the final branch head.
