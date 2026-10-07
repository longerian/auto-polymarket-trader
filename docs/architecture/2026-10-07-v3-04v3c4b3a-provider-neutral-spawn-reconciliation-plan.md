# V3-04V3c4b3a provider-neutral one-unit spawn reconciliation truth

Status: **IMPLEMENTED — Codex exact-head review PASS; PR/CI pending**
Date: 2026-10-07
Parent: #143
Semantic-port ledger: #181
Base / merge target: `v3` at `c916a24d331ce39945f6a7d78a2b295e9e4611cc`
Predecessor: V3-04V3c4b2 / PR #367
Owner and reviewer: Codex
Implementer: Claude Code using the operator-configured model

## 1. Decision and phase split

V3-04V3c4b3 is split into two separately reviewed authorities.

This PR is **V3-04V3c4b3a**. It owns only provider-neutral, append-only
reconciliation truth for one genuine c4b2 durable provider attempt/outcome.
It may make at most one read-only provider reconciliation query per application
invocation and may append at most one immutable reconciliation observation. It
never calls `spawn`, never retries an external effect, and never rewrites the
original c4b2 attempt or outcome.

The immediate next slice, **V3-04V3c4b3b**, will be a read-only effect-proof
authority over one independently revalidated terminal scene: either an original
c4b2 `ACCEPTED`/`REJECTED` outcome or a terminal c4b3a reconciliation
observation. It will decide and freeze that `REJECTED` is a terminal spawn-effect
proof distinct from `ACCEPTED`, while `UNKNOWN` can never mint a proof. No proof
is minted in this PR.

Combining persistence, provider query normalization, append-only conflict rules,
strict restart decoding, and a capability-bearing proof in one PR would cross
two core authority boundaries. The split keeps c4b3a reviewable and prevents an
unreviewed reconciliation value from becoming sequence-4 authority.

## 2. Exact meaning of reconciliation

Reconciliation asks only whether the exact provider/idempotency/request/unit
binding already authorized by c4b2 has a terminal provider disposition. It is
not a second spawn attempt and is not evidence that a child task ran or
succeeded.

The closed normalized dispositions are:

- `accepted`: the provider independently proves the exact request was accepted
  and returns one canonical external handle;
- `rejected`: the provider independently proves the exact request was rejected
  and returns no handle; and
- `unknown`: absence, provider-unknown, timeout, exception, cancellation,
  malformed response, mismatched evidence, or any ambiguity.

Original c4b2 `ACCEPTED` and `REJECTED` are already terminal provider evidence.
The service returns a typed `terminal_original` result with zero reconciliation
queries and zero writes. Only an original c4b2 `UNKNOWN` may reach the injected
reconciliation port.

An `accepted` reconciliation proves only the same remote spawn request was
accepted. A `rejected` reconciliation proves only that it was rejected. Neither
proves AgentResult validity, child execution, output publication, semantic
success, sequence-4 SPAWN completion, global completeness, or run GREEN.

## 3. Authority boundary

### This slice owns

- an additive provider-neutral reconciliation binding that wraps and exactly
  matches one c4b2 provider binding and explicitly declares the sole supported
  deterministic lookup contract;
- one immutable provider reconciliation request derived entirely from the exact
  durable c4b2 authorization/outcome scene;
- one injected read-only reconciliation port with one `reconcile(request)`
  method and no spawn/mutation method;
- typed provider reconciliation evidence and fixed fail-closed normalization;
- an immutable, canonical, content-addressed reconciliation observation;
- append-only reconciliation history with exact replay, terminal conflict, and
  handle-alias rejection;
- one bounded application service with zero-or-one provider queries, zero spawn
  calls, at most one observation append, and no loop/retry/backoff;
- schema generation 13 and strict previous-to-next migration only if required
  for that isolated history table; and
- fixed secret-safe errors, strict restart reads, and corruption checks.

### This slice does not own

- a concrete OpenClaw, Gateway, Agent, process, HTTP, socket, network, or
  credential adapter, or any production composition/call site;
- a spawn call, retry, fallback, cancel, replace, close, health check, or any
  other provider mutation;
- the c4b3b per-unit spawn-effect proof or any capability consumable by a later
  phase;
- AgentResult validation, child DomainJobs, child execution, outputs, or
  sequence-4 SPAWN `COMPLETED`;
- batch/global reconciliation or #260 expected-vs-actual completeness/run GREEN;
- #229 fairness/capacity/admission/reservation/concurrency/rotation/retry;
- COLLECT/FINALIZE composition, Product Control, Prefect, scheduler, CLI, API,
  Web/UI, OpenClaw prompt/cron, V2, or production cutover; or
- research regime, strategy, calibration, risk, approval, execution,
  settlement, or trading behavior.

All c4a, c4b1, and c4b2 public contracts and durable rows remain unchanged.

## 4. Required predecessor scene

One invocation consumes exactly one genuine pair:

1. `SidecarSpawnProviderAttemptRecord`; and
2. `SidecarSpawnProviderOutcomeRecord` whose complete authorization, c4b1
   request, occurrence, immutable parent, sequence-3 intent, c4a descriptor,
   selected unit, route, blind packet, ordered outputs, provider binding,
   provider request, idempotency key, and original outcome bindings reconstruct
   against that attempt.

The request object carries the pair as pure input, but the service independently
strict-reads both from the injected persistence port and requires exact equality.
Absence, wrong-valid rows, corruption, or store unavailability remain distinct
typed failures. No caller may supply or override a provider id, lookup key,
request, occurrence, unit, handle, outcome, or evidence binding.

Direct construction, subclassing, mapping/tuple/duck substitution, shallow or
deep copies, serialization reconstruction, reflective nested mutation, or a
self-consistent clone of an authority-bearing application request must not grant
a provider query. The implementation may use a private one-object request
capability minted only after exact construction from the genuine pair. Pure
durable records remain copyable data and confer no authority without strict
repository reads.

## 5. Additive reconciliation binding and read-only port

Do not change `SidecarSpawnProviderBinding`. Add a new exact frozen value in the
c4b3a application module:

```text
SidecarSpawnProviderReconciliationBinding
  contract_version
  spawn_provider_binding              # exact c4b2 binding
  lookup_contract                     # fixed enum member: provider_idempotency_key_v1
  binding_fingerprint
```

The new binding is the explicit declaration required before reconciliation is
permitted. Its fingerprint covers the complete embedded c4b2 binding and the
closed lookup contract. No generic URL, endpoint, query template, credential,
metadata bag, or arbitrary provider capability is allowed.

The injected port is exactly:

```text
class SidecarSpawnProviderReconciliationPort(Protocol):
    @property
    def binding(self) -> SidecarSpawnProviderReconciliationBinding: ...
    def reconcile(
        self, request: SidecarSpawnProviderReconciliationRequest
    ) -> SidecarSpawnProviderReconciliationEvidence: ...
```

The binding property is read exactly once when the service is constructed and
is revalidated before use. The port has no `spawn` method and no second lookup,
mutation, retry, cancel, or lifecycle method. No concrete implementation is
registered in this slice.

## 6. Canonical reconciliation request

`SidecarSpawnProviderReconciliationRequest` is derived only from the exact
durable c4b2 pair and the frozen reconciliation binding. It contains at least:

```text
request_contract_version
reconciliation_binding
authorization_id / authorization_fingerprint
original_outcome_id / original_outcome_fingerprint / original_state
c4b1 spawn_attempt_id / fingerprint / idempotency_key
occurrence_id
complete parent identity / parent fingerprint
sequence-3 intent id / fingerprint / operation key / idempotency key
c4a descriptor id / fingerprint
complete selected-unit identity and semantics
route id / fingerprint
blind-packet id / digest
ordered output expectations
c4b2 provider request id / fingerprint / provider_idempotency_key
request_fingerprint / request_id
```

The original state must be exactly `unknown`; accepted/rejected originals never
produce a reconciliation request. The sole lookup value is the already-frozen
c4b2 `provider_idempotency_key`; an absent original external handle is expected.
The canonical payload, fingerprint, and id use separate versioned domain
separators and cover every field. No caller time participates in lookup identity.

## 7. Typed evidence and normalization

The port may return only an exact
`SidecarSpawnProviderReconciliationEvidence` carrying the complete request echo,
an actual closed decision member, exact UTC `observed_at`, and an optional
external handle under this matrix:

- `ACCEPTED`: canonical non-empty bounded handle required;
- `REJECTED`: no handle; and
- `UNKNOWN`: no handle.

Evidence observation time must not precede the original c4b2 authorization or
outcome observation time. Complete request echo equality is mandatory.

The application maps these cases to an immutable `UNKNOWN` observation with one
closed reason and no handle:

- provider returns typed `UNKNOWN` -> `provider_unknown`;
- absence -> `provider_absent`;
- exception -> `provider_exception`;
- typed timeout -> `provider_timeout`;
- typed cancellation -> `provider_cancelled`;
- wrong type, constructor/capability tamper, malformed fields, mismatched echo,
  time drift, or any ambiguous response -> `provider_malformed`.

No source exception text or hostile return value is persisted or rendered.
Normal return alone never means accepted. Only exact evidence that revalidates
the complete echoed request may become terminal.

## 8. Immutable reconciliation observation and history

Add one persistence value/codec module owning
`SidecarSpawnProviderReconciliationObservation` and its sealed append command.
The observation contains at least:

```text
observation_schema_version
complete reconciliation request
state                         # accepted / rejected / unknown
unknown_reason                # closed and present only for unknown
external_handle               # present only for accepted
provider_observed_at
observation_fingerprint
observation_id
recorded_at                   # store time, outside semantic fingerprint
```

The fingerprint covers the complete request and normalized evidence semantics.
The id has a separate domain and includes the fingerprint. Exact same evidence
is exact replay. Every row is immutable; c4b2 rows and prior c4b3a rows are never
updated or deleted.

Multiple nonterminal `UNKNOWN` observations may exist for the same original
outcome because a future caller may invoke the bounded service again. This PR
defines no schedule, retry policy, backoff, or automatic loop. Once a terminal
observation exists, the service returns it with zero provider queries and the
repository rejects every different later observation. An exact terminal replay
is allowed. Opposing terminal decisions, terminal handle drift, or any attempt
to append after terminal truth is a typed conflict.

External handles are globally unique across both original c4b2 outcome rows and
c4b3a reconciliation observations. Same-observation replay is allowed;
cross-attempt, cross-unit, cross-intent, cross-parent, cross-occurrence, or
original-outcome-to-reconciliation aliasing is rejected inside one immediate
transaction. A partial unique index enforces uniqueness within the new table;
the repository transaction enforces the cross-table rule.

History reads are deterministic, strict, and bounded per invocation. The
repository returns the complete history for one authorization/outcome in
canonical `(provider_observed_at, observation_id)` order, subject to a frozen
maximum history-row bound. Exceeding that bound is typed corruption/fail-closed,
not truncation. Every row is fully decoded and rebound to the exact c4b2 pair.

## 9. Persistence port and schema generation 13

The application persistence Protocol exposes only:

```text
get_spawn_provider_attempt(provider_idempotency_key)
get_spawn_provider_outcome(authorization_id)
list_spawn_provider_reconciliations(authorization_id)
append_spawn_provider_reconciliation(command)
get_spawn_provider_reconciliation(observation_id)
```

The existing isolated V3 sidecar repository implements these semantics. There
is no connection, SQL, generic query, update, delete, or second ledger in the
application surface.

Schema generation 13, named
`daily-review-sidecar-spawn-provider-reconciliations-v1`, adds exactly one
isolated table. It has unique observation id, redundant indexed bindings to the
exact authorization/original outcome/occurrence/parent/intent/descriptor/unit/
provider request, nullable external handle with the exact partial unique index,
canonical complete `payload_json`, exact integer/hash checks, and foreign keys
to the exact c4b2 attempt and outcome. It does not alter either c4b2 table.

Fresh initialization creates cumulative v1..v13 schema and ledger history in
one transaction. Exact v12 stores migrate to v13 under `BEGIN IMMEDIATE`.
Older registered stores advance sequentially. Newer, missing-ledger,
wrong-name/column/PK/index/predicate/FK, mixed V2/V3, or partial-v13 shapes fail
closed. Tests use only `tmp_path` or in-memory SQLite and never `data/`.

Strict decoding uses bounded canonical UTF-8 JSON with duplicate-key rejection
at every depth, exact key sets and built-in types, maximum byte/depth/list/text
and history-row bounds, non-finite rejection, canonical UTC, and canonical
re-encoding equality. Every derived identity and redundant column is recomputed.
Present-invalid data is corruption, never absence or normalization.

## 10. Exact application algorithm

`reconcile_one(request)` performs this bounded flow:

1. revalidate the exact authority-bearing request and embedded c4b2 pair;
2. strict-read the c4b2 authorization once and require complete equality;
3. strict-read the c4b2 outcome once and require complete equality/binding;
4. if the original is `ACCEPTED` or `REJECTED`, return `terminal_original` with
   zero reconciliation queries and zero writes;
5. strict-read the bounded reconciliation history once; if an exact terminal
   observation exists, return `terminal_reconciled` with zero queries/writes;
6. reject corrupt, mismatched, aliased, or conflicting history;
7. derive and independently revalidate the canonical request;
8. consume the private one-object query capability and call
   `port.reconcile(request)` exactly once;
9. normalize exact typed evidence or a fail-closed unknown reason;
10. append the immutable observation at most once; and
11. only if append persistence reports commit uncertainty, strict-read the exact
    observation id once and return it only on complete semantic equality;
    absence/difference raises fixed commit-unknown with no write or query retry.

Typed rejection, conflict, corruption, and non-uncertain store failure
propagate without retry. A resolution read's corruption/store failure
propagates. There is no loop, recursion, sleep, backoff, fallback, second query,
second append, spawn call, or external mutation.

## 11. Result and capability ruling

`SidecarSpawnProviderReconciliationResult` carries only the exact c4b2 pair,
closed disposition, original terminal outcome or appended/replayed observation,
and the canonical reconciliation request when one was needed.

It carries **no effect-proof capability**. It cannot be consumed by sequence-4
or any other phase transition. Construction revalidates the complete result
matrix and every nested canonical invariant so reflective mutation fails. Its
repr and every exception are fixed and secret-safe.

The immediate c4b3b proof slice must independently strict-read and revalidate
the original c4b2 pair and the optional terminal c4b3a evidence. It may not
trust this application result or reuse its private query capability.

## 12. Failure, race, and replay rulings

- Missing/mismatched original rows: typed failure; zero query/write.
- Original terminal outcome: return it; zero query/write.
- Unknown original plus existing terminal reconciliation: return it; zero query/write.
- Unknown original plus only unresolved history: one query maximum.
- Provider absence/unknown/exception/timeout/cancel/malformed/mismatch: append
  one `UNKNOWN`; never infer terminal truth.
- Two callers may both observe no terminal row and each query once; the
  repository serializes appends. Same evidence replays; conflicting terminal
  evidence rejects; an unresolved loser after terminal truth rejects rather
  than weakening terminal truth.
- A store rejection or exception never causes a second append or query.
- Commit uncertainty permits one exact strict read and no blind retry.
- A c4b2 accepted handle or c4b3a accepted handle cannot alias another scene.
- A later terminal observation does not rewrite or hide earlier unknown
  observations; history remains auditable.

## 13. Object-integrity and secret-safety requirements

Authority-bearing request/capability/command values are exact-class,
non-subclassable where practical, non-copyable, non-deepcopyable,
non-pickleable/non-reducible, direct-construction resistant, object-identity
bound, one-use, and reflectively mutation checked before authority. A copied or
reconstructed durable record remains pure data only.

Fixed errors and reprs exclude claim tokens, payload JSON, provider request
content, routes, packet/output content, handles, ids/fingerprints/idempotency
keys, source exception text, SQL, paths, URLs, environment, credentials,
prompts, sessions, and hostile values. Boundary exceptions suppress chaining.

## 14. Allowed implementation surface

- this frozen ADR and later factual review record;
- new `trader/application/sidecar_spawn_provider_reconciliation.py`;
- new `trader/persistence/sidecar_spawn_provider_reconciliation.py`;
- additive c4b3a methods/imports/docstrings in the isolated V3 sidecar
  repository and persistence/application package exports;
- schema generation 13 and its exact validator/migration registration;
- focused hermetic application/repository/schema/adversarial tests; and
- narrow existing package/Product-Control/manifest/AST/import/API/test-set guard
  updates needed to recognize the additive isolated surface.

The new modules may import only standard library, public pure job/c4a/c4b1/c4b2
contracts, and the existing isolated V3 persistence error taxonomy. They must
not import concrete Agent/OpenClaw/Gateway/backend/runtime/network/process/
credential code, scheduler, Prefect, Product Control, CLI/API/Web/UI, V2,
strategy, research, risk, approval, execution, settlement, or trading modules.

No predecessor source module should change. The only permitted c4b2-adjacent
changes are additive repository/package/schema registrations; c4a/c4b1/c4b2
value/application semantics and public APIs must remain byte-for-byte unchanged.

## 15. Acceptance and adversarial matrix

### Terminal and unresolved truth

1. Genuine original c4b2 accepted/rejected returns `terminal_original`, zero
   reconcile queries, zero spawn calls, and zero writes.
2. Genuine c4b2 unknown plus exact typed accepted evidence appends accepted with
   one unique handle.
3. Genuine c4b2 unknown plus exact typed rejected evidence appends rejected
   without a handle.
4. Typed unknown, absence, exception, timeout, cancellation, wrong type,
   malformed value, request echo mismatch, binding drift, time drift, and
   ambiguous response append the exact `UNKNOWN` reason.
5. `UNKNOWN` never becomes terminal and never grants a capability.
6. Every invocation makes zero or one reconcile calls and exactly zero spawn or
   other provider-mutation calls.

### Replay, conflict, race, aliasing

7. Existing terminal reconciliation returns by strict read with zero query.
8. Exact evidence replay returns the original row and recorded time.
9. Conflicting accepted/rejected evidence, accepted handle drift, post-terminal
   unknown, and mismatched terminal replay reject.
10. Multiple unresolved observations remain immutable and canonically ordered.
11. Duplicate handles across c4b2 and c4b3a exact replay only for the same
    scene; cross-unit/intent/parent/occurrence/attempt aliases reject.
12. Hermetic races prove no row rewrite, no contradictory terminal winners, at
    most one append per invocation, and no extra provider query.

### Complete binding drift

13. Every occurrence, parent, sequence-3 intent, c4a descriptor/unit/work-item/
    task/route/packet/output, c4b1 request, c4b2 authorization/provider binding/
    request/idempotency/original outcome, reconciliation binding/request/
    evidence/time/handle identity or fingerprint drift rejects before terminal
    authority.

### Store and restart

14. Storage rejection, conflict, exception, corruption, and uncertain commit
    are distinct and fail closed.
15. Commit uncertainty receives one strict exact-id read and never a blind
    append or provider-query retry.
16. Restart strict reads reconstruct the full c4b2 pair and complete bounded
    history; wrong-valid rows and corrupt rows never become absence.
17. Schema v12->v13 migration, fresh v13, cumulative ledger, roundtrip,
    constraints, FKs, indexes, partial-index predicate, and malformed/partial
    schema rejection are covered hermetically.
18. Duplicate keys at every JSON depth, oversized bytes/depth/list/text/history,
    non-finite values, invalid UTF-8/encoding, noncanonical time/JSON, unknown
    enums, booleans-as-integers, and missing/extra keys are corruption.

### Capability and scope guards

19. Exact-class clone, constructor bypass, replace, shallow/deep copy, pickle,
    reduce, copied/reused capability, nested reflective mutation, subclass,
    mapping/tuple/duck substitution all reject before query/SQL authority.
20. Hostile sentinels never appear in repr, errors, stored reason text, or
    exception chaining.
21. AST/import/API guards prove no concrete transport, no network/process/
    credential access, no production call site, no batch/global reconciler, no
    spawn call, no child job, no proof/capability, and no sequence-4 append.
22. Predecessor source/API guards prove c4a/c4b1/c4b2 semantics are unchanged.

## 16. Validation gate

Before Codex review PASS:

1. focused c4b3a application/repository/schema/adversarial tests;
2. focused c4a+c4b1+c4b2 predecessor suites;
3. all `test_v3*.py` tests;
4. the V3 characterization command used by CI;
5. Agent fixture smoke because this changes an orchestration boundary (fixture
   harness evidence only, never production-trajectory proof);
6. the full repository suite with platform/environment baseline separated from
   new failures;
7. Ruff on changed Python;
8. `git diff --check`, public API/AST/import review, and exact-head adversarial
   Codex review; and
9. required PR checks `focused-tests`, `v3-characterization`, and `full-suite`
   green on the final exact head.

## 17. Semantic accounting

Consumed:

- **L-001 / #142 / #226 / #255 / #322:** only for a deterministic one-unit
  read-only reconciliation query, append-only normalized observation, exact
  replay, and no-repeat-external-effect containment;
- **L-008:** hermetic fake-port, schema, corruption, replay, race, and failure
  injection only;
- **L-012/L-013:** absence, unresolved evidence, conflict, corruption, store
  failure, and commit uncertainty remain distinct and fail closed; and
- **L-015:** original provider outcome, reconciliation observation, spawn-effect
  proof, checkpoint progress, child semantics, and run health remain separate.

Explicitly unconsumed:

- c4b3b accepted/rejected per-unit effect proof and any proof capability;
- sequence-4 SPAWN completion and child DomainJobs;
- AgentResult validation, child execution, output publication, or semantic
  success;
- #260 global completeness/GREEN and #229 fairness/capacity/retry;
- COLLECT/FINALIZE/runtime/Product Control/Prefect/scheduler/UI/V2/production;
  and
- every research-regime, strategy, risk, approval, execution, settlement, and
  trading semantic.

Behavior change: yes, isolated pre-cutover V3 reconciliation truth only.
Production behavior change: no.

## 18. Immediate next slice, not started

V3-04V3c4b3b will independently read one genuine c4b2 scene and optional c4b3a
terminal evidence and mint one immutable per-unit spawn-effect proof only for
terminal `ACCEPTED` or `REJECTED`. `REJECTED` will be a terminal proof of no
spawn effect, distinct from accepted-effect proof; `UNKNOWN` will never mint.
The proof must bind the complete occurrence/parent/intent/c4a/c4b1/c4b2 scene,
the reconciliation evidence when present, final disposition, justified handle,
and canonical identities. It still will not append sequence 4 or infer child
success, #260 completeness, or run GREEN.

## 19. Codex exact-head review record

Claude Code committed the initial implementation as `5d86cf4`. Codex rejected
that exact head after independently reproducing three blocking defects:

1. a structurally injected, genuine but foreign-binding nonterminal history
   record could authorize one provider query and a terminal append;
2. one minted application request could be reused across invocations and grant
   a second external query; and
3. non-original result construction did not require the exact observation
   request.

Claude Code corrected the findings in `99b2e8f` without changing the schema or
widening the slice. Codex reviewed that exact head and recorded **PASS** after
independent validation:

- reconciliation application/schema: `65 passed`;
- review-round reproduction probes: `10 passed`;
- complete c4a/c4b1/c4b2/c4b3a spawn chain: `263 passed`;
- all `test_v3_*.py`: `4657 passed, 10 skipped`;
- Ruff on the changed implementation and tests: PASS; and
- `git diff --check`: PASS after removing Markdown-only trailing spaces from
  this ADR.

The review confirms that c4b3a remains an isolated provider-neutral truth
capability. It adds no concrete provider adapter, production call site,
effect-proof capability, sequence-4 writer, V2 authority, or trading behavior.
PR CI and merge evidence remain to be appended after the required self-hosted
checks complete.
