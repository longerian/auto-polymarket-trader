# V3-04V3c4b2 provider-neutral one-unit spawn executor/outcome adapter

Status: frozen plan; implementation not started
Date: 2026-10-06
Parent: #143
Semantic-port ledger: #181
Predecessor: V3-04V3c4b1 / PR #366 / merge `2337b90bca24e532a4d06b08332c37d27f175ec0`

## 1. Decision and exact slice

The next independent #143 slice is **V3-04V3c4b2 provider-neutral one-unit
spawn executor/outcome adapter**.

It consumes exactly one strict durable c4b1 `REQUESTED` record, constructs one
deterministic bounded provider-neutral request from that record, durably crosses
a pre-call authorization boundary, invokes one injected provider port at most
once only when this invocation owns the freshly inserted authorization, and
appends one immutable `ACCEPTED`, `REJECTED`, or `UNKNOWN` outcome fact.

This is the first V3-04V3c4 slice permitted to invoke a provider-shaped port.
Only hermetic fakes are supplied here. There is no OpenClaw, Gateway, Agent
backend, process, network, session, credential, environment, filesystem, CLI,
API, scheduler, Prefect, Product Control, or production composition.

The slice does not claim exactly-once external effects. SQLite and an external
provider do not share one atomic transaction. The only honest cross-boundary
contract is:

> a durable fresh pre-call authorization grants one application invocation the
> one provider call; every replay, crash gap, transport ambiguity, or unresolved
> persistence result fails closed without another provider call.

`UNKNOWN` is therefore a successful containment fact, not a retry decision and
not evidence of acceptance or rejection.

## 2. Why a durable pre-call boundary is mandatory

Calling the provider before durable authorization permits a crash after an
external effect but before SQLite evidence; restart would then blindly call
again. Holding an SQLite transaction open during the provider call is not a
solution: a process crash can roll back the local transaction after the remote
effect occurred. Recording only the final provider result has the same gap.

The slice therefore writes one immutable provider-attempt authorization before
the call. The repository distinguishes a fresh insert from exact replay and
mints a private one-object dispatch capability only for the fresh insert. A
replayed row never carries that capability and can never call the provider.

This creates an unavoidable conservative ambiguity window:

- crash after authorization but before the call;
- crash while the call is in flight;
- crash after provider return but before outcome persistence; or
- unknown outcome-store commit.

On restart, all four are indistinguishable from the durable facts available in
this slice. A replay reads an existing exact outcome when present; otherwise it
appends `UNKNOWN` with `restart_unresolved` and makes zero provider calls. A
later separately reviewed reconciliation/effect-proof slice may query a
concrete provider using the persisted provider idempotency key or external
handle and append new reconciliation evidence. This slice never invents that
capability and never rewrites its immutable outcome.

## 3. Authority boundary

### This slice owns

- strict one-read proof that one exact c4b1 `REQUESTED` record is durable;
- independent revalidation of its complete c4a occurrence, immutable parent,
  sequence-3 intent, descriptor, selected-unit, route, packet, task, work item,
  and ordered output bindings;
- one deterministic provider-neutral request built only from those committed
  values and one injected port's immutable provider binding;
- one immutable pre-call provider-attempt authorization row;
- one private, identity-bound dispatch capability minted only after a fresh
  authorization insert;
- at most one call to the injected provider port in one application call;
- typed interpretation of exact provider evidence into `ACCEPTED`, `REJECTED`,
  or `UNKNOWN`;
- immutable durable outcome evidence, strict replay/read, content addressing,
  corruption detection, and global non-empty external-handle uniqueness; and
- one-read/no-retry resolution of uncertain authorization and outcome commits.

### This slice does not own

- a concrete OpenClaw/Gateway/backend/provider/network/process/credential
  adapter or a production provider selection call site;
- construction or semantic validation of `AgentResult`;
- child `DomainJob`, task, output, artifact, session, or runtime rows;
- sequence-4 SPAWN proof or `COMPLETED` checkpoint;
- batch execution or iteration over more than one spawn unit;
- provider reconciliation after an immutable `UNKNOWN` fact;
- retry, rotation, admission, reservation, capacity, concurrency, fairness,
  batching, or deadline-service policy (#229);
- global expected-versus-actual source/task/spawn/artifact/publication/delivery
  completeness or run GREEN (#260);
- COLLECT/FINALIZE composition, parent transition/finalization, delivery,
  Product Control, Prefect, scheduler, CLI/API/Web/UI, V2, production runtime,
  or V3-10 cutover; or
- strategy, research regime, calibration, risk, approval, execution,
  settlement, or trading behavior.

V2 remains production authority. No production call site is added.

## 4. Predecessor truth consumed unchanged

V3-04V3c4a remains the sole authority for the chain-ending sequence-3 SPAWN
`INTENT` and its canonical ordered descriptor. V3-04V3c4b1 remains the sole
authority for the immutable one-unit `REQUESTED` fact.

The application request carries one exact `SidecarSpawnAttemptRequestRecord`,
but that pure value alone grants no authority. At construction and service
entry its exact class and complete constructor invariants are rerun. Before any
attempt write or provider call, the service performs exactly one strict
`get_spawn_attempt(occurrence_id, unit_id)` read and requires exact equality to
the supplied record, including store-observed `recorded_at`. Absence, wrong
type, a different valid record, corruption, or store failure fails closed.

The concrete attempt repository then independently reloads and strictly decodes
the occurrence, immutable parent, complete checkpoint chain, and c4b1 request.
It re-proves every occurrence/parent/intent/descriptor/unit/route/packet/task/
work-item/output binding against the c4b1 row and the current c4a predecessor.
No application-supplied equality shortcut replaces that repository proof.

No c4a or c4b1 module, public contract, schema row, or behavior is modified.

## 5. Application request and forbidden overrides

`ExecuteSidecarSpawnAttempt` contains exactly:

- one exact c4b1 `SidecarSpawnAttemptRequestRecord`;
- the exact positive current parent `expected_attempt_count`;
- exact UTC `dispatch_at`; and
- one bounded nonblank `claim_token`, excluded from `repr`.

The caller cannot supply or override:

- provider id, provider contract version, provider binding fingerprint;
- provider request id, fingerprint, or idempotency key;
- occurrence, parent, intent, descriptor, unit, work item, task, route, model,
  profile, fallback, tool policy, packet, output, prompt, or schema binding;
- external handle, outcome, reason, provider evidence, or retry behavior.

The route fingerprint already transitively commits the centrally selected
route/profile/model/fallback/tool/schema/prompt/eval identity under the c4a
contract. This slice copies that opaque identity unchanged; it does not expand,
reparse, resolve, reselect, or override route policy. The task, packet, and
output content-addresses are copied unchanged from c4b1. The provider-neutral
port receives only committed identities/content-addresses, never caller-provided
replacement content.

The provider binding is an immutable property of the injected port, validated
once by the service. Selecting/injecting that port is composition authority for
a future slice; there is no per-call provider selector in this API.

## 6. Provider-neutral binding and request

`SidecarSpawnProviderBinding` is a frozen pure value containing:

- fixed provider-contract version 1;
- bounded canonical `provider_id`;
- bounded canonical `adapter_id`; and
- a domain-separated fingerprint over the complete binding.

The binding identifies a provider-shaped capability without naming any concrete
runtime. This slice defines no registered production binding.

`SidecarSpawnProviderRequest` is a frozen pure value containing:

- fixed request-contract version 1;
- provider binding and binding fingerprint;
- exact c4b1 attempt id, request fingerprint, idempotency key, state, attempt
  ordinal, authorized parent attempt, request/record times;
- exact occurrence and immutable parent identity/fingerprint;
- exact sequence-3 intent id/fingerprint/operation/idempotency key;
- exact descriptor contract/id/fingerprint/unit count;
- complete selected-unit ordinals/id/fingerprint;
- exact work-item id/digest and task id/spec digest;
- exact route id/fingerprint and packet id/digest;
- exact ordered non-empty output expectations;
- exact UTC `dispatch_at`;
- derived provider-request fingerprint, request id, and provider idempotency
  key.

All identities use distinct domain tags, UTF-8 canonical JSON with sorted keys,
compact separators, `ensure_ascii=False`, and `allow_nan=False`. Derived values
are opaque fixed-prefix plus lowercase SHA-256. The provider idempotency key
binds provider, c4b1 request, unit, and fixed provider-attempt ordinal 1; it
excludes claim token and mutable lease ownership so every replay addresses the
same possible remote effect.

## 7. Provider port and typed evidence

`SidecarSpawnProviderPort` exposes exactly:

- immutable `binding`; and
- `spawn(request) -> SidecarSpawnProviderEvidence`.

One service invocation calls `spawn` zero or one times. There is no second
method, retry, status lookup, cancel, replace, close, health check, sleep,
backoff, loop, or fallback call.

`SidecarSpawnProviderEvidence` is an exact frozen pure value. It contains the
complete exact provider-request echo, one actual `SidecarSpawnProviderDecision`
member (`ACCEPTED`, `REJECTED`, `UNKNOWN`), exact UTC `observed_at`, and an
optional bounded external handle under the following closed matrix:

- `ACCEPTED`: exact typed accepted evidence and one non-empty bounded external
  handle are required;
- `REJECTED`: exact typed rejection evidence and no external handle;
- `UNKNOWN`: exact typed provider-unknown evidence and no external handle.

The provider contract intentionally has no arbitrary message, exception,
payload, transcript, path, URL, credential, or metadata bag. An accepted state
is never inferred from a normal Python return. Only an exact-class evidence
value whose constructor invariants and complete request echo pass can produce
`ACCEPTED`.

The application maps these events to `UNKNOWN` without an external handle:

- provider exception;
- typed timeout;
- typed cancellation;
- wrong return type;
- exact-class evidence with malformed or mismatched fields;
- evidence-constructor/capability tamper; and
- any other ambiguous provider return.

Fixed `SidecarSpawnUnknownReason` values distinguish
`provider_unknown`, `provider_exception`, `provider_timeout`,
`provider_cancelled`, `provider_malformed`, and `restart_unresolved`.
No source exception text or rejected value is persisted or rendered.

## 8. Immutable authorization and dispatch capability

Before the provider call the service mints one private persistence command and
calls `begin_spawn_provider_attempt(command)` at most once. The repository uses
one `BEGIN IMMEDIATE` transaction. On a new row it requires:

- the exact strict c4b1 record and chain bindings from sections 4–6;
- parent `RUNNING`;
- exact positive current attempt count and exact claim token;
- `scheduled_at <= dispatch_at < lease_until`;
- `dispatch_at < deadline_at`;
- `dispatch_at >= requested_at`; and
- `dispatch_at <=` the single store clock sampled in the transaction.

A fresh insert returns one exact authority-bearing result with a module-private
one-object dispatch capability bound by identity to that result and the exact
provider request. Only this result permits the application to call the port.

Exact replay returns the original immutable authorization without a dispatch
capability, even if ownership rotated, the parent became terminal, the lease or
deadline passed, or checkpoints advanced. Replay never grants a second call.
Same-key/different-semantics and partial collisions are typed conflicts.

The command and fresh-result capabilities are immutable, repr-safe,
non-serializable, non-copyable, subclass-resistant, object-identity bound, and
reject direct construction, `dataclasses.replace`, shallow/deep copy, pickle,
reduce reconstruction, capability reuse, and reflective semantic mutation.
Capabilities are not persisted.

## 9. Durable outcome semantics

`SidecarSpawnProviderOutcomeRecord` contains:

- fixed outcome schema version 1;
- immutable provider-attempt authorization id/fingerprint;
- exact c4b1 request id/fingerprint/idempotency key;
- exact occurrence/parent/intent/descriptor/unit/provider bindings;
- exact provider-request id/fingerprint/idempotency key;
- state `accepted`, `rejected`, or `unknown`;
- closed reason value;
- optional external handle only for `accepted`;
- exact UTC provider observation time for typed provider evidence, or exact UTC
  local observation time for synthesized unknown containment;
- derived outcome fingerprint and id; and
- store-observed `recorded_at` outside the semantic fingerprint.

The outcome fingerprint covers the complete immutable semantics. One provider
attempt has at most one c4b2 outcome row. Exact replay returns the original row;
different evidence for an occupied provider attempt is a conflict, never an
update or winner selection.

Every non-empty external handle is globally unique across the table. Reuse by
another attempt, occurrence, parent, intent, descriptor, or unit is a typed
conflict. A same-row exact replay is allowed. Empty, whitespace, oversized,
non-printable, or otherwise noncanonical handles reject before SQL.

An immutable c4b2 `UNKNOWN` outcome is not later rewritten. Concrete active
reconciliation must be a new append-only evidence contract in a later slice.

## 10. Schema generation 12

Schema generation 12 is named
`daily-review-sidecar-spawn-provider-outcomes-v1` and adds exactly two isolated
V3 tables:

1. `daily_review_sidecar_spawn_provider_attempts` — the immutable pre-call
   authorization and canonical provider-request payload;
2. `daily_review_sidecar_spawn_provider_outcomes` — the immutable one-outcome
   evidence fact.

The authorization table requires unique attempt id, unique provider
idempotency key, and unique c4b1 spawn-attempt id. The outcome table requires a
unique outcome id, unique authorization id, and a partial global unique index
over non-null external handles. Both tables carry redundant indexed binding
columns, exact-integer and lowercase-hash checks, canonical complete
`payload_json`, and foreign keys to their exact predecessors.

Fresh initialization creates cumulative v1..v12 schema and ledger history in
one transaction. Exact v11 stores migrate to v12 under `BEGIN IMMEDIATE`.
Exact older stores advance through registered generations. Newer,
missing-ledger, wrong-name, wrong-column, wrong-PK, wrong-unique-index,
wrong-partial-index, wrong-FK, mixed V2/V3, and partial-v12 shapes fail closed.
No V2 schema, `trader/schema.sql`, production DB, data directory, or backfill is
touched.

Strict decoders use bounded canonical JSON with duplicate-key rejection at
every level, exact key sets, exact built-in types, maximum bytes/depth/list
bounds, UTF-8/canonical encoding, non-finite rejection, canonical UTC, and
canonical re-encoding equality. They reconstruct every nested value, recompute
every fingerprint/id/idempotency key, compare every redundant column, and
re-prove the complete predecessor relationship. Present-invalid data is typed
corruption, never absence or normalization.

## 11. Exact application algorithm

`execute_one(request)` performs this bounded flow:

1. revalidate the exact request and supplied c4b1 record;
2. read the exact c4b1 record once and prove complete equality;
3. read and validate the injected port's immutable binding without external IO;
4. deterministically build the one provider request;
5. call `begin_spawn_provider_attempt` at most once;
6. if the begin call reports store uncertainty, read the authorization at most
   once; an exact row proves only that authorization may have committed and
   therefore grants no dispatch capability; absence/difference raises fixed
   `SidecarSpawnProviderAttemptCommitUnknown` and makes zero provider calls;
7. if authorization is replayed or resolution-read, read the exact outcome at
   most once; return an exact outcome when present, otherwise append one
   `UNKNOWN/restart_unresolved` fact with zero provider calls;
8. only for the fresh authorization result, consume its private dispatch
   capability and call `provider.spawn(provider_request)` exactly once;
9. convert only exact valid typed provider evidence to accepted/rejected/
   provider-unknown; convert exception/timeout/cancellation/malformed evidence
   to the corresponding synthesized `UNKNOWN`;
10. append that immutable outcome at most once; and
11. if outcome persistence reports store uncertainty, read the outcome at most
    once and return only an exact semantic match; absence/difference raises
    fixed `SidecarSpawnProviderOutcomeCommitUnknown` with no write or provider
    retry.

Typed rejection, conflict, corruption, and non-uncertain store failures
propagate without retry. A resolution read's own corruption/store failure
propagates. The service has no loop, recursive call, second provider call,
second begin call, second outcome append, sleep, backoff, or fallback.

## 12. Crash and failure matrix

| Boundary | Durable fact | Restart behavior | Provider calls on restart |
|---|---|---|---:|
| before authorization call | c4b1 `REQUESTED` only | caller may start one new c4b2 invocation under a current fence | at most one after fresh authorization |
| authorization insert rejected | no c4b2 row | typed rejection/conflict | 0 |
| authorization commit uncertain, exact row read | authorization exists, provenance of inserter unknown | no dispatch capability; exact outcome read or `UNKNOWN/restart_unresolved` | 0 |
| authorization commit uncertain, no exact row proven | local commit unknown | raise begin-commit-unknown | 0 |
| crash after authorization, before provider call | authorization only | append `UNKNOWN/restart_unresolved` | 0 |
| crash during provider call | authorization only | append `UNKNOWN/restart_unresolved` | 0 |
| typed accepted evidence | authorization + accepted outcome | exact replay | 0 |
| typed rejected evidence | authorization + rejected outcome | exact replay | 0 |
| typed provider unknown | authorization + unknown outcome | exact replay | 0 |
| exception/timeout/cancel/malformed | authorization + synthesized unknown | exact replay | 0 |
| crash after provider return, before outcome append | authorization only | append `UNKNOWN/restart_unresolved` | 0 |
| outcome commit uncertain, exact row read | authorization + exact outcome | return exact row | 0 |
| outcome commit uncertain, no exact row proven | authorization; outcome unknown | raise outcome-commit-unknown | 0 |
| store read corruption/unavailable | unchanged durable state | typed failure, no inference | 0 |

Concurrent calls are not a fairness/capacity implementation. SQLite uniqueness
permits only one fresh authorization. Every loser receives replay/conflict and
makes zero provider calls. If a replay observes an authorization while the fresh
caller is still in flight, conservative `UNKNOWN` may win the one immutable
c4b2 outcome slot; the fresh caller then receives a typed conflict instead of
overwriting it. This is safe containment, not effect reconciliation. The later
reconciliation slice must resolve such a case from concrete provider evidence.

## 13. Secret safety and object integrity

All fixed exceptions and `repr` output exclude claim tokens, canonical payload
JSON, provider request content, routes, task/packet/output content, external
handles, ids, fingerprints, idempotency keys, source exception text, SQL text,
paths, URLs, environment, credentials, prompts, sessions, and hostile values.
Boundary raises suppress exception chaining.

Every authority-bearing request, command, fresh authorization result, and
dispatch capability is exact-class checked and protected against subclass,
clone, replace, shallow/deep copy, pickle/reduce, direct reconstruction,
capability reuse, and reflective mutation. Pure durable records may be copied,
but copies grant no dispatch authority and cannot prove persistence without the
strict repository read.

## 14. File and dependency boundary

Expected implementation surface:

- one new pure/provider-neutral application module;
- one new persistence value/codec/capability module;
- additive methods on the existing isolated V3 sidecar repository;
- additive schema generation 12 and v11 fixture migration coverage;
- exports/docstrings limited to the new public pure contracts; and
- focused c4b2 application/repository/schema/adversarial tests.

The new application and persistence modules may import c4b1 pure values and
existing isolated V3 job/persistence contracts. They must not import
`trader.agents.backends`, OpenClaw, Gateway facades, subprocess, socket, HTTP,
requests, environment/config credential loaders, V2 runtime, scheduler,
Prefect, CLI, API, web, trading, strategy, risk, execution, or settlement
modules. AST/import guards enforce this boundary and prove predecessor source
files are byte-for-byte unchanged.

## 15. Acceptance and adversarial matrix

### Outcome truth

1. Exact typed accepted evidence with a unique handle persists `ACCEPTED`.
2. Exact typed rejected evidence persists `REJECTED` without a handle.
3. Exact typed provider-unknown evidence persists `UNKNOWN`.
4. Normal return alone never means accepted.
5. Exception, timeout, cancellation, wrong type, malformed evidence, request
   echo drift, provider drift, or time drift persists the exact synthesized
   `UNKNOWN` reason.
6. Each application invocation makes zero or one provider call.
7. Only a freshly inserted authorization can make the one call.

### Persistence and restart

8. Every crash/failure boundary in section 12 is injected and asserted.
9. Begin rejection/exception/uncertain commit never calls the provider without
   a fresh capability.
10. Outcome rejection/exception/uncertain commit never retries the provider.
11. Exact restart reads replay the original authorization/outcome and original
    recorded times.
12. Restart with authorization/no outcome makes zero provider calls and records
    `UNKNOWN/restart_unresolved`.
13. Wrong valid rows, absence, corruption, and store unavailability remain
    distinct typed outcomes.

### Binding and collision

14. Every occurrence/parent/intent/descriptor/unit/work-item/task/route/packet/
    output/c4b1-request/provider/idempotency/time/attempt drift rejects.
15. Duplicate non-empty external handle exact replay succeeds only for the same
    outcome; cross-unit, cross-intent, cross-parent, and cross-occurrence aliasing
    reject.
16. Request, authorization, and outcome ids/fingerprints are content-addressed,
    domain-separated, and canonical.
17. Caller signatures expose no route/model/profile/tool/task/packet/output/
    provider/outcome/handle override.

### Integrity and hostile data

18. Exact-class clones, copied/reused capabilities, replace, shallow/deep copy,
    pickle/reduce, direct construction, and reflective mutation reject before
    provider/SQL authority.
19. Duplicate JSON keys at every depth, oversized bytes/depth/list/text,
    non-finite numbers, invalid UTF-8/encoding, noncanonical time/JSON, unknown
    enums, booleans-as-integers, missing/extra keys, and redundant-column drift
    are corruption.
20. Schema v11→v12 migration, fresh v12, cumulative ledger, exact roundtrip,
    partial/malformed schema, constraints, FKs, and unique/partial indexes are
    tested using only `tmp_path` or in-memory SQLite.
21. Error strings, `repr`, records exposed on failures, and traceback chaining
    are secret-safe under hostile sentinels.

### Scope guards

22. Exact-class/AST/import/API tests prove no concrete transport/runtime import,
    no network/process/credential adapter, no production call site, no batch,
    no child job, no sequence-4 checkpoint, and no AgentResult semantic success.
23. c4a/c4b1 and all predecessor source modules remain unchanged.
24. V2/production runtime, strategy/research/risk/approval/execution/settlement/
    trading behavior remains unchanged.

## 16. Validation gate

Before Codex review PASS:

1. focused c4b2 application/repository/schema/adversarial tests;
2. focused c4a+c4b1 predecessor suites;
3. all `test_v3*.py` tests;
4. V3 characterization command used by CI;
5. repository Agent fixture smoke because this changes Agent orchestration
   boundaries (harness wiring only, never claimed as production trajectory);
6. full repository suite with known baseline failures separated from new
   failures;
7. Ruff on changed Python; and
8. `git diff --check` and exact-head review.

Required PR checks are `focused-tests`, `v3-characterization`, and `full-suite`
on the final exact head.

## 17. Semantic accounting

Consumed:

- **L-001 / #142 / #226 / #255 / #322:** only for one durable pre-call
  authorization, one provider call maximum, restart containment, and immutable
  provider outcome evidence;
- **L-008:** hermetic fake-provider, schema, concurrency, corruption, replay,
  and failure-injection coverage only;
- **L-010:** current claim token is repr-excluded authorization fencing input
  only and is never persisted, fingerprinted, sent to the provider, or evidence;
- **L-012/L-013:** absence, rejection, conflict, corruption, store failure,
  provider unknown, and commit uncertainty remain distinct and fail closed;
- **L-015:** c4b1 `REQUESTED`, provider authorization, provider outcome, parent
  state, checkpoint progress, and semantic success are separate dimensions.

Explicitly unconsumed:

- concrete provider reconciliation/effect proof after `UNKNOWN`;
- AgentResult validation/promotion or child task execution semantics;
- sequence-4 SPAWN proof/completion and child DomainJobs;
- #260 global completeness/run GREEN;
- #229 fairness/capacity/admission/reservation/concurrency/rotation/retry;
- COLLECT/FINALIZE/runtime/UI/V2/production/cutover; and
- every research-regime, strategy, risk, approval, execution, settlement, and
  trading semantic.

Behavior change: yes, isolated V3 provider-neutral port invocation and durable
outcome truth only.

Production behavior change: no.

## 18. Explicit next slice, not started

The next separate slice is likely **V3-04V3c4b3 provider outcome
reconciliation/effect proof and sequence-4 completion prerequisite**. It must
define a concrete provider reconciliation contract capable of querying by the
persisted provider idempotency key/external handle, append immutable later
evidence without rewriting c4b2 facts, determine whether the exact selected
unit's spawn effect is proven, and only then consider a separately reviewed
sequence-4 SPAWN `COMPLETED` append.

That later slice must not equate c4b2 `ACCEPTED` with child semantic success,
must not infer #260 global completeness, and must not start inside this PR.

## 19. Codex exact-head review record

Codex reviewed the implementation on its exact implementation head
`006bc1b37593b78064cb5a2d3218ae12a459023d` after two required correction
rounds. The implementation history under review was:

- `6b23169`: initial Claude Code implementation;
- `48856ee`: corrected command-seal attempt binding, dispatch-capability object
  identity, replay binding, observation time ordering, one-time provider
  binding capture, partial-index validation, and structured-JSON bounds; and
- `006bc1b`: closed the remaining partial-index predicate lexical bypass for
  comments, quoted identifiers, and misleading later `where` text.

Codex independently reproduced the predicate bypass before the final fix and
confirmed that the same malformed schema is rejected as `malformed_schema` on
the exact implementation head. Exact-head independent validation recorded:

- focused c4b2 outcome/schema: `63 passed`;
- all V3 tests: `4592 passed, 10 skipped`;
- V3 characterization on Windows with the four known POSIX-only `fcntl`
  collection modules explicitly excluded: `15 passed, 7064 deselected`;
- Agent fixture smoke: `5/5 PASS` (fixture/harness evidence only, not
  production-trajectory proof);
- Ruff on changed Python: clean; and
- full Windows-executable repository suite: `7047 passed, 15 skipped,
  17 failed`, with the 17 failures matching the pre-existing environment and
  platform baseline (Windows path separators, locale decoding, and POSIX
  `fcntl` availability), and no new failure attributable to this slice.

The unmodified exact V3 characterization command cannot collect four
POSIX-only modules on this Windows host because `fcntl` is unavailable. The
required protected CI checks on the repository's supported runner remain the
authoritative cross-platform merge gate.

**Codex review decision: PASS** for implementation head
`006bc1b37593b78064cb5a2d3218ae12a459023d`. This PASS covers only the c4b2
boundaries and explicitly unconsumed semantics frozen above. It grants no
production-call-site, AgentResult, child-execution, reconciliation, sequence-4,
or trading authority.
