# V3-04V3c4b1 durable one-unit spawn-attempt request foundation

Status: implemented; Codex review PASS; ready for CI
Date: 2026-10-06
Parent: #143
Semantic-port ledger: #181
Predecessor: V3-04V3c4a / PR #365 / merge `765a71a190f2821b092d49cfad1ee80e265f2e2e`

## 1. Decision and refined slice name

The next independent #143 slice is **V3-04V3c4b1 durable one-unit
spawn-attempt request foundation**.

The provisional “spawn receipt” name is deliberately narrowed. The current
architecture has no provider call, backend result, child-task handle, or
unforgeable adapter observation from which it could honestly claim that an
external spawn was accepted or rejected. This slice therefore persists only
one immutable `REQUESTED` fact for one exact unit of the chain-ending
sequence-3 SPAWN `INTENT` produced by c4a.

`REQUESTED` means exactly:

> the deterministic kernel durably selected and fenced one exact spawn unit
> as the one request a later executor may consume.

It does **not** mean that a provider call began, returned, accepted, rejected,
created a child, or is safe to retry. On restart, a durable request with no
later provider outcome is unresolved. A future executor must reconcile it and
must not blindly issue a second provider call.

The slice adds:

1. one immutable, content-addressed one-unit request value and record;
2. one private-capability persistence command minted only after revalidating
   the exact genuine c4a committed result and selecting one unit from its exact
   ordered descriptor;
3. one narrow application service that records the command at most once and
   resolves an uncertain store commit with at most one strict read;
4. one additive isolated-V3 schema generation and append-only table; and
5. one strict repository write/read boundary sufficient for restart-safe
   idempotency and later provider-outcome proof.

It performs no external spawn and records no external result.

## 2. Why `REQUESTED` is the only honest state in this slice

The broader state vocabulary `REQUESTED | ACCEPTED | REJECTED | UNKNOWN` is a
useful future projection, but only `REQUESTED` is authorized here.

- `ACCEPTED` requires a trusted provider-neutral adapter observation that an
  exact request was accepted and, where the provider supplies one, an exact
  bounded child/task handle. No such adapter is called by this slice.
- `REJECTED` requires a trusted provider response tied to the exact request.
  No such response exists here.
- provider `UNKNOWN` requires evidence that an external call crossed an
  uncertainty boundary. This slice makes no external call.
- a SQLite exception at the commit boundary is **store commit uncertainty**,
  not provider `UNKNOWN`; it is resolved by one strict read or raised as a
  typed commit-unknown failure and is never persisted as a provider state.

The persisted enum is therefore closed to `REQUESTED` in schema version 1.
Unknown state spellings and future states fail closed. A later additive schema
and separately reviewed executor/outcome ledger may introduce external
`ACCEPTED`, `REJECTED`, and `UNKNOWN` facts without rewriting this row.

## 3. Authority and safety boundary

### This slice owns

- exact revalidation of one genuine c4a `SidecarSpawnIntentResult` whose
  disposition is `COMMITTED` and whose exact sequence-3 checkpoint is still
  represented by its one-object capability;
- selection of exactly one descriptor unit by its one-based global ordinal;
- an immutable request snapshot binding the exact occurrence, parent,
  sequence-3 intent, descriptor, selected unit, and current parent attempt/time
  authorization;
- deterministic domain-separated request fingerprint, request id, and
  idempotency key;
- one private-capability command proving that the selected unit was taken from
  that exact genuine c4a result rather than supplied independently;
- one append-only SQLite row per exact intent/unit request;
- exact replay, strict restart read, collision rejection, and corruption
  detection; and
- one-read/no-retry resolution of uncertain SQLite commit outcome.

### This slice does not own

- an AgentTask construction, dispatch, AgentGateway call, OpenClaw call,
  provider/transport/process/network invocation, subprocess, session, or
  child task;
- provider request bytes, provider response parsing, child/task/run/session
  handles, acceptance evidence, rejection evidence, or external unknown
  outcome;
- child `DomainJob` creation or transition;
- sequence-4 SPAWN `COMPLETED`, spawn effect proof, or phase completion;
- any claim that all descriptor units were requested, accepted, completed, or
  published;
- retries, attempt rotation, admission, batching, reservation, capacity,
  concurrency, fairness, deadlines policy, or scheduling;
- COLLECT/FINALIZE composition, delivery, parent finalization, Product
  Control, Prefect, scheduler, CLI/API/Web/UI, V2, or production wiring;
- strategy, research regime, calibration, risk, approval, execution,
  settlement, or trading behavior.

The new row grants no runtime or trading authority. V2 remains production
authority until V3-10.

## 4. Predecessor facts consumed unchanged

V3-04V3c4a remains the sole authority for:

- the exact chain-ending sequence-3 SPAWN `INTENT` checkpoint;
- the exact operation and idempotency keys of that checkpoint;
- the canonical descriptor contract/version/id/fingerprint;
- the exact occurrence and immutable parent identity/fingerprint;
- the exact sequence-2 PREPARE completion predecessor;
- PREPARE proof/manifest/work-plan identity;
- the complete ordered, gap-free spawn-unit inventory; and
- every unit's work-item/task, route, blind-packet, and output-contract
  identity.

This slice does not modify c4a or any earlier c1/c2a/c2b/c3a/c3b/c3c module.
It calls the existing c4a result's complete constructor validation and
one-object capability checks at request construction and service entry. A
subclass, direct construction, clone, `dataclasses.replace`, shallow/deep copy,
pickle/reduce reconstruction, foreign capability, or reflectively mutated
result is rejected before any port call.

Route/profile/model/tool binding is exact but not expanded into a second
routing model. c4a already commits `task_spec_sha256` and the derived
`route_id`/`route_fingerprint`; the route fingerprint transitively commits the
central route/profile/model/fallback/tool/schema/prompt/eval identity selected
upstream. This slice copies those identities unchanged. It never reparses,
reselects, normalizes, or overrides route policy.

## 5. Immutable one-unit request semantics

The new persistence value is `SidecarSpawnAttemptRequestRecord` (the exact
implementation name may omit `Request` only if all docs and tests retain the
same semantics). Its semantic payload version is 1 and contains exactly:

- `$schema` and `receipt_schema_version`;
- `state = "requested"`;
- fixed `attempt_ordinal = 1`;
- `occurrence_id`;
- the complete parent `JobIdentity` and `parent_job_fingerprint`;
- sequence-3 intent checkpoint id, semantic fingerprint, operation key, and
  idempotency key;
- c4a descriptor contract version, descriptor id, descriptor fingerprint,
  and total unit count;
- selected unit global ordinal, work-item ordinal, task ordinal, unit id, and
  unit fingerprint;
- work-item id and semantic digest;
- task id and task-spec digest;
- route id and route fingerprint;
- blind-packet id and packet digest;
- the exact ordered non-empty output expectations, preserving every output
  id, output-contract name, and output-schema digest;
- the positive parent `authorized_attempt_count`; and
- exact UTC `requested_at`.

`recorded_at` is store-observed metadata and is excluded from the semantic
fingerprint. The claim token is transaction fencing input only and is never
persisted, fingerprinted, returned, or rendered.

The request payload intentionally snapshots only the selected c4a unit plus
the descriptor identity and total count. Membership is established by the
private-capability application command minted from the genuine c4a result;
the persistence repository accepts no bare caller-assembled command. The
stored unit snapshot then provides all exact identities required for restart,
audit, and a later executor without requiring serialization of c4a's
authority-bearing result.

## 6. Identity and content addressing

All hashes use UTF-8 canonical JSON with sorted keys, compact separators,
`ensure_ascii=False`, and `allow_nan=False`. No delimiter concatenation is
allowed. Separate domain tags and opaque fixed prefixes are required for:

- request semantic payload/fingerprint;
- request id; and
- request idempotency key.

The semantic fingerprint covers every field in section 5 except derived id,
derived idempotency key, and store-observed `recorded_at`.

The request id is derived from the exact occurrence id, sequence-3 intent
checkpoint id/fingerprint, descriptor id/fingerprint, selected unit
ordinal/id/fingerprint, fixed attempt ordinal, and semantic fingerprint.

The idempotency key is derived from the exact occurrence/parent binding,
sequence-3 intent checkpoint id/fingerprint/operation/idempotency key,
descriptor contract/id/fingerprint/unit count, selected unit
ordinal/id/fingerprint, and fixed attempt ordinal. It deliberately excludes
claim token, current owner, lease, requested time, and authorized parent
attempt so a replay addresses the same logical first request while changed
semantic timing/authorization under that key is a conflict, never a second
attempt.

No caller supplies a request id, fingerprint, idempotency key, unit object,
route, packet, output list, or external handle. The service derives all of
them from the exact genuine c4a result and the one requested ordinal.

## 7. Application API and private command capability

The new application module exposes:

- `RequestSidecarSpawnAttempt` — exact genuine c4a committed result,
  one-based `unit_ordinal`, positive `expected_attempt_count`, exact UTC
  `requested_at`, and repr-excluded nonblank `claim_token`;
- `SidecarSpawnAttemptPersistencePort` — only
  `record_spawn_attempt(command)` and
  `get_spawn_attempt(occurrence_id, unit_id)`;
- `SidecarSpawnAttemptCommitUnknown` — fixed secret-safe unresolved store
  commit outcome; and
- `SidecarSpawnAttemptRequestService.request_spawn_attempt(request)` — the one
  bounded application operation returning only the exact strictly decoded
  durable record.

Request construction and service entry independently revalidate:

1. exact `SidecarSpawnIntentResult` class;
2. `COMMITTED` disposition;
3. its complete current `__post_init__` invariants and c4a one-object
   capability binding;
4. exact sequence-3 checkpoint/descriptor relation;
5. exact positive in-range unit ordinal; and
6. exact current c4a unit constructor invariants.

The service constructs one persistence command through a module-private mint
owned by the new persistence contract. The command capability binds the one
original command object and its complete semantic request. It is repr-excluded,
immutable, non-serializable, and rejects subclassing, exact-class clone,
`dataclasses.replace`, shallow/deep copy, capability reuse, reflective
mutation, or direct reconstruction. The concrete repository revalidates this
capability before any SQL.

The durable record is a pure immutable value, not a capability. Copying or
constructing an equal record does not create durable truth; only a strict
repository read or confirmed service return proves persistence. Tests must
make that distinction explicit.

## 8. Schema generation 11

Schema generation 11 is named
`daily-review-sidecar-spawn-attempt-requests-v1` and adds exactly one table:

`daily_review_sidecar_spawn_attempt_requests`.

The table is append-only and includes:

- `attempt_id` primary key;
- `idempotency_key` globally unique;
- exact receipt schema version and `state` checked to `requested`;
- occurrence id and sequence-3 intent checkpoint id foreign keys;
- redundant parent, intent, descriptor, selected-unit, route, packet, count,
  attempt, and time columns used for indexed lookup and corruption proof;
- lowercase SHA-256 checks and exact-integer checks;
- canonical complete `payload_json`; and
- `recorded_at`.

Required uniqueness edges:

- `(intent_checkpoint_id, unit_id)`;
- `(intent_checkpoint_id, unit_ordinal)`;
- request `idempotency_key`; and
- request `attempt_id`.

There is intentionally no provider handle, child id, mutable status, update,
delete, upsert, retry counter, or outcome column. A future outcome ledger must
be append-only and separately reviewed.

Fresh initialization creates cumulative v1..v11 schema and ledger history in
one transaction. Exact v10 stores migrate to v11 under the existing
`BEGIN IMMEDIATE` migration discipline. Exact older stores still advance one
registered generation at a time. Newer, missing-ledger, wrong-name,
wrong-column, wrong-PK, wrong-unique-index, wrong-FK, mixed V2/V3, and partial
v11 shapes fail closed. No V2 schema, `trader/schema.sql`, production DB, or
production data migration/backfill is touched.

## 9. Repository write contract

`record_spawn_attempt(command)` performs exactly one `BEGIN IMMEDIATE`
transaction and:

1. validates the exact private command capability before SQL;
2. strictly reloads the occurrence, immutable parent, complete parent event
   chain, and complete checkpoint chain through the existing decoders;
3. decides exact replay/collision before current-owner checks;
4. on a new row, requires the chain to end exactly at sequence 3 with SPAWN
   `INTENT` and requires every stored intent field to equal the request;
5. proves occurrence/parent/intent/descriptor/unit/route/packet/output identity
   equality and the exact one-based unit ordinal selected by the genuine c4a
   result;
6. requires parent `RUNNING`, exact current positive attempt count, exact claim
   token, and `scheduled_at <= requested_at < lease_until` plus
   `requested_at < deadline_at`;
7. requires `requested_at >= sequence3.occurred_at` and
   `requested_at <=` the one store clock sampled inside the transaction;
8. inserts one canonical immutable row; and
9. commits before returning the strict decoded record.

Exact replay returns the original row and original `recorded_at` even after
claim rotation, parent terminality, or later checkpoint advancement, because
it creates no new external effect. Same-key/different-semantics, occupied unit
ordinal under another unit, occupied unit id under another ordinal, request-id
collision, and any partially agreeing collision are typed conflicts. Missing
occurrence/intent, wrong chain head for a new row, stale owner, terminal parent,
expired/equal lease, expired/equal deadline, pre-intent time, future time, or
unit mismatch are typed rejections. Corruption and store failures remain
distinct.

Every invocation performs zero or one insert attempt. There is no `UPDATE`,
`DELETE`, `INSERT OR REPLACE`, `ON CONFLICT DO UPDATE`, retry, sleep, loop,
reclaim, renewal, or external call.

## 10. Strict read and restart truth

`get_spawn_attempt(occurrence_id, unit_id)` performs one read transaction and
returns `None` only when no row exists for that exact pair. A present row must:

- strictly reconstruct the occurrence, immutable parent, and complete
  checkpoint chain;
- find the exact referenced sequence-3 SPAWN `INTENT` checkpoint in that chain
  even if later checkpoints exist;
- decode bounded canonical JSON with duplicate-key rejection, exact key sets,
  exact built-in types, canonical UTC, finite-number policy, and canonical
  re-encoding equality;
- reconstruct and revalidate the complete selected-unit snapshot;
- recompute request fingerprint, idempotency key, and id;
- compare every redundant row column to the payload; and
- re-prove the exact occurrence/parent/intent/descriptor identity binding.

Present-but-invalid data is typed corruption, never absence, normalization,
repair, truncation, or a shorter prefix.

A returned `REQUESTED` record is restart truth that the unit has crossed the
durable request boundary. It does not answer whether an external call occurred.
The later executor must treat it as unresolved until provider-neutral outcome
evidence exists. No code in this slice may interpret `REQUESTED` as safe to
call, accepted, rejected, complete, or retryable.

## 11. Application commit-uncertainty algorithm

One `request_spawn_attempt` invocation performs:

1. request and genuine-c4a validation;
2. derivation of the selected unit and complete request semantics;
3. private command mint;
4. at most one `record_spawn_attempt(command)` call;
5. exact-class and exact-semantic proof of a returned record; and
6. only if the store reports an unknown commit outcome, at most one
   `get_spawn_attempt(occurrence_id, unit_id)` read.

The resolution read returns success only for the exact original request,
including id, fingerprint, idempotency key, intent, descriptor, unit, state,
authorized attempt, and requested time. `None`, a different valid row, a wrong
type, or a partial row raises fixed `SidecarSpawnAttemptCommitUnknown`. A
resolution read's own typed corruption/store failure propagates unchanged.
There is no blind write retry and no second record call.

Store commit uncertainty and future provider uncertainty are separate types
and must never be collapsed.

## 12. Canonical decoding and bounds

The persistence codec owns one canonical encoder and decoder. It must:

- reject payload text beyond one documented fixed byte bound before JSON
  decoding;
- reject invalid UTF-8 where bytes are accepted, duplicate keys, unknown or
  missing keys, wrong nesting, arrays where objects are required, objects
  where arrays are required, booleans as integers, non-finite numbers,
  noncanonical timestamps, wrong enum/version/schema values, blank or
  overlength identifiers, uppercase/short digests, duplicate outputs, and
  noncanonical JSON spelling;
- handle parser `RecursionError` and ordinary parser/constructor failures as
  one fixed typed corruption with exception chaining suppressed; and
- re-encode the reconstructed request byte-for-byte to the stored payload.

The fixed payload-size bound also bounds the variable output-expectation list;
the payload shape has fixed nesting depth. No general recursive normalization,
coercion, repair, or permissive decoder exists.

## 13. Secret safety and representation

All fixed errors and every public `repr` exclude:

- claim tokens;
- raw canonical payload JSON;
- task, packet, route, output, or schema content;
- ids, refs, fingerprints, and idempotency keys where an error path could echo
  hostile persisted data;
- provider/session/process handles (none exist here);
- source exception or SQLite text;
- paths, credentials, environment, prompt text, and secret sentinels.

Typed persistence errors use fixed messages and suppress value-bearing
exception chaining. The application commit-unknown error is also fixed and
chaining-free. Claim tokens are `repr=False` and never persisted.

## 14. Allowed implementation surface

The implementation may add or modify only:

- this ADR's later review-record section;
- one new application module for the c4b1 service;
- one new persistence value/codec module;
- the existing private daily-review sidecar repository to add the two narrow
  methods;
- the isolated V3 schema/migration definition;
- narrow package exports/docstrings;
- focused c4b1 tests;
- isolated V3 schema/repository/application/API/import/characterization tests;
  and
- a frozen exact v10 schema fixture only if required to prove v10 -> v11
  migration.

No earlier c1/c2a/c2b/c3a/c3b/c3c/c4a implementation or test file may be
edited. No V2 source, runtime composition root, CLI, prompt, config, cron,
dashboard, Product Control, Agent/backend, execution, strategy, or trading file
may change.

## 15. Explicitly forbidden implementation

- actual spawn, AgentTask dispatch, AgentGateway/backend/OpenClaw/provider/
  process/network/session call;
- child DomainJob create/claim/start/transition;
- accepted/rejected/provider-unknown outcome or child handle;
- treating function return as durable provider acceptance;
- sequence-4 append or proof;
- batch loop, “record every unit” helper, global reconciliation, or GREEN;
- retry, fairness, capacity, admission, concurrency, rotation, or reservation;
- mutable row/status, update, delete, replacement, repair, backfill, or
  normalization;
- swallowing corruption/store errors or turning them into absence;
- second write after unknown commit;
- serialization of authority-bearing c4a results or private commands;
- production path fallback, `data/`, `data/trader.db`, V2 schema, or V2
  migration;
- Product Control, Prefect, scheduler, CLI/API/Web/UI, COLLECT/FINALIZE,
  delivery, strategy, risk, approval, execution, settlement, or trading code.

## 16. Acceptance and adversarial matrix

### Exact construction and predecessor binding

1. A genuine c4a committed result plus every valid unit ordinal constructs the
   exact deterministic request snapshot.
2. Zero-unit descriptor rejects every request before any port call.
3. Ordinal zero, bool, negative, gap, or above-unit-count rejects.
4. Subclass/direct/duck/tuple/mapping/clone/replaced/copied/pickled/mutated c4a
   result rejects before any port call.
5. Occurrence, parent job identity/idempotency/fingerprint, sequence-3 intent
   id/fingerprint/operation/idempotency, descriptor version/id/fingerprint/unit
   count, unit ordinal/id/fingerprint, work-item/task identity, task spec,
   route id/fingerprint, blind-packet id/digest, output order/id/contract/schema,
   authorized attempt, requested time, or state drift rejects.
6. Profile/model/tool identity drift is detected transitively through exact
   task-spec and route identity drift; no route is reselected.

### Replay, collision, and restart

7. First request commits one row and strict read reconstructs it after closing
   and reopening the isolated store.
8. Exact replay returns the original row/recorded time before and after claim
   rotation, parent terminality, or later checkpoint advancement.
9. Same key with changed semantics conflicts; same unit id at another ordinal,
   same ordinal with another unit id, same request id with another payload, and
   cross-occurrence/cross-parent/cross-intent/cross-descriptor/cross-unit alias
   all fail closed.
10. Separate-connection same-request and different-request races leave at most
    one row and deterministic replay/conflict results.
11. A restart read of `REQUESTED` never calls a provider and is asserted not to
    mean accepted, rejected, complete, or safe-to-retry.
12. Duplicate external handles are impossible by construction: no public
    value, command, column, payload key, or service parameter accepts a child,
    provider, run, session, or task handle. Hostile payload keys for any such
    handle reject as corruption. A later handle-bearing outcome table must add
    its own uniqueness contract.

### Store failure and uncertain commit

13. Typed rejection/conflict/corruption propagates without retry or resolution
    write.
14. Store exception before insert, after insert/before commit, and after commit
    performs at most one strict read and never a second write.
15. The one read returns success only for the exact original row; absence,
    partial/wrong type, or a different valid row raises commit-unknown.
16. A resolution read's own typed store/corruption failure propagates its own
    category.

### Codec, schema, and corruption

17. Canonical JSON roundtrip is byte-identical under delimiter-like Unicode and
    hostile text values.
18. Oversize input, excessive nesting/recursion, malformed JSON, duplicate
    keys, unknown/missing keys, non-finite values, bool integers, wrong types,
    noncanonical UTC/JSON, invalid enum/version/schema, duplicate/reordered
    outputs, bad digest/id/key, and every redundant-column mismatch raise fixed
    corruption.
19. Fresh v11 schema, exact v10 -> v11 migration, older-generation sequential
    migration, idempotent reopen, transaction rollback, wrong ledger/name/
    column/PK/unique/FK/check shape, partial migration, future version, mixed
    V2/V3 marker, and concurrent migration are covered.
20. No test reads, moves, renames, deletes, replaces, or writes `data/` or
    `data/trader.db`; all stores use `tmp_path` or in-memory fakes.

### Capability, mutation, secret, and scope guards

21. Private command direct construction, subclass, exact-class clone,
    `dataclasses.replace`, shallow/deep copy, pickle/reduce, capability reuse,
    and reflective mutation reject before SQL.
22. Pure durable records may be copied as data but cannot pass the private
    command boundary or prove persistence without a strict read.
23. Request, command, record, errors, nested reprs, and chained exceptions do
    not reveal claim tokens, hostile sentinels, payloads, SQLite text, paths,
    refs, or credentials.
24. Exact-class, AST, import, and public-API guards prove no backend/Gateway/
    AgentTask/provider/process/network/runtime/child-job/sequence-4/batch/
    Product-Control/Prefect/scheduler/CLI/V2/trading surface and no mutable SQL.
25. Git guards prove every predecessor implementation/test file is unchanged.
26. c1/c2a/c2b/c3a/c3b/c3c/c4a, occurrence/repository/continuation, generic
    issuance, COLLECT proof/completion, package, Product Control, and V3
    characterization suites remain green.

## 17. Validation and review gate

Claude Code must run and report:

1. the focused c4b1 application/codec/repository/schema suite;
2. the complete c4a and c3c/c3b/c3a/c2a/c2b/C1 PREPARE regressions;
3. occurrence/repository/continuation/generic issuance and COLLECT
   proof/completion regressions;
4. package, Product Control, exact-class/AST/import/API, and schema migration
   guards;
5. all `test_v3*.py` tests;
6. the Windows-compatible characterization selection;
7. the full suite, with any environment-only failure reproduced against the
   exact plan baseline rather than waived;
8. changed-file Ruff and `git diff --check`; and
9. the project Agent fixture smoke because this changes orchestration behavior;
   it proves harness wiring only, not a production trajectory.

This plan-only ADR must be committed before Claude Code is invoked. Claude Code
performs every concrete implementation/test/export edit and returns only a
concise summary, changed-file list, and validation conclusions. Codex
independently reviews the exact implementation head and sends concrete blocking
findings back to the same Claude session until Codex records explicit
**REVIEW PASS**.

The PR is one small PR targeting `v3`. Merge requires exact-head Codex PASS and
green self-hosted `focused-tests`, `v3-characterization`, and `full-suite`.
After merge, #143 and #181 receive exact consumed/unconsumed semantic
accounting. The clean primary `v3` checkout is fast-forwarded, the local and
remote feature branch are removed, and only this exact task worktree is
deregistered. `master` is never touched.

## 18. Compatibility, rollback, and semantic accounting

This is additive pre-cutover V3 code. No runtime call site is installed.
Rollback is a code/schema-generation revert only for isolated development
stores; there is no production row, provider call, prompt/config/cron change,
credential, order, or trade action to undo.

Consumed by this slice:

- **L-001 / #142 / #226 / #255 / #322:** only the deterministic transition
  from exact sequence-3 intent to one durable one-unit request fact and strict
  restart read; process/session/LLM observation remains non-authoritative.
- **L-008:** hermetic schema, concurrency, corruption, replay, and failure-
  injection coverage only.
- **L-010:** current claim token is repr-excluded transaction fencing input
  only and is never persisted, fingerprinted, or evidence.
- **L-012/L-013:** absence, rejection, conflict, corruption, store failure, and
  commit uncertainty remain distinct and fail closed.
- **L-015:** parent operational state, checkpoint progress, spawn intent, and
  per-unit request are separate dimensions; `REQUESTED` is not provider
  acceptance, execution, completion, health, delivery, or semantic GREEN.

Explicitly unconsumed:

- external spawn authority and provider-neutral adapter/executor behavior;
- `ACCEPTED`, `REJECTED`, and provider-`UNKNOWN` outcome evidence, child/task
  handles, and handle uniqueness;
- sequence-4 SPAWN proof/completion and child DomainJobs;
- **#260** global expected-versus-actual source/task/spawn/artifact/
  publication/delivery completeness, reconciliation, and run GREEN;
- **#229** fairness, capacity, admission, batching, reservation, concurrency,
  rotation, retry, and deadline-service policy;
- COLLECT/FINALIZE composition, delivery, parent finalization, Product Control,
  Prefect, scheduler, CLI/API/Web/UI, V2 replacement, production composition,
  and V3-10 cutover; and
- the Research Regime Promotion Gate: no production prompt, route, model,
  research input, evaluator, threshold, strategy, or cohort changes.

Behavior change: yes (isolated V3 durable one-unit request truth only).
Production behavior change: no.

## 19. Explicit next slice, not started

The next separate slice is likely **V3-04V3c4b2 provider-neutral one-unit spawn
executor/outcome adapter**. It may consume one strict c4b1 `REQUESTED` record,
construct the exact bounded provider request, perform at most one real external
call under an explicit idempotency/reconciliation contract, and append one
immutable `ACCEPTED`, `REJECTED`, or provider-`UNKNOWN` outcome with a bounded
unique external handle only where provider evidence justifies it.

That future slice must define crash points before/during/after the call,
provider idempotency, handle uniqueness, reconciliation, unknown-outcome
containment, and restart behavior. It must not infer acceptance merely because
a request returned. It is not started or authorized by this ADR.

## 20. Codex review record

**REVIEW PASS** on implementation head
`8242509362bbd4eb38f445d32055ca9e6e9e36ba`.

Claude Code implemented the frozen plan in commit
`4cee5243b56e73572a1b7135e8c2b8bd47c71751`. Codex then performed the
independent review required by this repository and returned two blocking
findings to the same Claude Code session:

1. An exact-class command clone could reuse value-sealed command fields without
   being the original authorized command object. Commit
   `6ab0181c983a3d3f06b522e0fe8420c09ae1557a` introduced a private capability
   bound by object identity and added clone/capability-reuse rejection tests.
2. Restart reads accepted a self-consistent stored selected-unit fingerprint
   without independently recomputing the c4a descriptor identity and
   scene-bound unit identifier. Commit
   `8242509362bbd4eb38f445d32055ca9e6e9e36ba` now recomputes both relations
   from the durable predecessor and rejects drift on new writes, replay, and
   strict reads, with adversarial rebuilt-row tests.

Codex re-reviewed the exact corrected head and found no remaining blocking
finding. The implementation remains confined to one immutable one-unit
`REQUESTED` fact, schema version 11, strict c4a predecessor/scene/route/packet/
output binding, current-claim fencing, and exact replay/restart uncertainty
resolution. It does not add a provider call, external handle, outcome state,
child DomainJob, sequence-4 proof, global completeness, fairness/capacity,
runtime/UI/V2/trading behavior, or research-regime change.

Independent validation on that implementation head:

- focused c4b1 plus predecessor suites: **861 passed**;
- every `test_v3*.py`: **4529 passed, 10 skipped**;
- V3 characterization on Windows with the four known POSIX-only collection
  modules excluded: **15 passed, 7001 deselected**;
- real Agent trace fixture smoke: **5/5 passed** using UTF-8 mode;
- repository-wide Windows suite with the same four known POSIX-only collection
  modules excluded: **6984 passed, 15 skipped, 17 failed**. All 17 failures
  reproduce the frozen-plan baseline exactly and are pre-existing Windows
  path/encoding or `fcntl` compatibility failures; this slice introduces no
  new repository-wide failure; and
- Ruff passed for every changed Python implementation/test file.

The later documentation-only review-record commit does not change the reviewed
implementation. Required self-hosted CI remains the merge gate.
