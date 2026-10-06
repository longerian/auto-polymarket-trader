# V3-04V3c4a durable sequence-3 SPAWN INTENT foundation

Status: **FROZEN PLAN — implementation requires Claude Code; Codex review PASS**  
Date: 2026-10-05  
Parent: #143  
Semantic-port ledger: #181  
Base / merge target: `v3` at `7b5be83470d797e5d9f323bdd8f13af26397e08c`  
Predecessor: V3-04V3c3c / PR #362  
Owner and reviewer: Codex  
Implementer: Claude Code using the operator-configured model

## 1. Decision

The next independent #143 slice is **V3-04V3c4a**. It introduces only:

1. one immutable, canonical, content-addressed **SPAWN intent descriptor**
   derived from the already-authoritative V3-04V3c3c PREPARE completion and
   its exact committed PREPARE manifest; and
2. one bounded application service that may append at most one durable
   sequence-3 `SPAWN INTENT` checkpoint through the unchanged V3-04V1
   occurrence/checkpoint transaction.

The descriptor is a pure value with zero execution authority. It flattens the
exact ordered manifest work-item/task inventory into canonical spawn units. It
does not create child `DomainJob` rows, call an Agent/backend/process, execute a
task, allocate capacity, or prove that any spawn happened. The durable
sequence-3 checkpoint records only the intent to spawn exactly that bounded
inventory in a future separately reviewed slice.

This is the smallest safe foundation after sequence-2 PREPARE completion. It
does not widen V3-04V3b1's generic next-intent contract: that older service
accepts caller evidence and intentionally resolves a committed intent even
after later advancement, while this slice must derive its evidence from the
genuine PREPARE completion and allow replay only when the identical sequence-3
row is still the chain head.

## 2. Authority and safety boundary

### This slice owns

- the closed descriptor contract/version and canonical JSON encoding;
- deterministic flattening of the committed PREPARE manifest's ordered work
  items and tasks into an ordered tuple of spawn-unit descriptors;
- deterministic descriptor fingerprint and descriptor id;
- the closed sequence-3 SPAWN intent operation/idempotency identities;
- the fixed evidence tuple binding the predecessor completion, PREPARE proof,
  manifest, work plan, and spawn descriptor;
- one exact-prefix application flow with zero or one
  `append_checkpoint()` call;
- exact chain-head replay, conflict/advancement/fence dispositions, and one-read
  commit-uncertainty resolution; and
- a private one-object capability for the service-minted committed result, not
  for the pure descriptor.

### This slice does not own

- task execution, Agent/backend/Gateway invocation, process/session creation,
  output production, publication, collection, reconciliation, or delivery;
- sequence-4 `SPAWN COMPLETED` or any later checkpoint;
- child `DomainJob` creation or any scheduler/runtime representation;
- expected-versus-actual source, task, spawn, artifact, publication, or
  delivery completeness (#260);
- fairness, capacity, admission, batching, concurrency, rotation, reservation,
  or retry policy (#229);
- parent-job transition/finalization, run GREEN, semantic success, or Product
  Control truth;
- a table, schema generation, migration, repository method, decoder, second
  ledger, or persistence adapter;
- Prefect, scheduler, CLI/API/Web/UI, OpenClaw runtime/prompt/cron, V2, or
  production composition; or
- strategy, research-regime, model-routing, calibration, risk, approval,
  execution, settlement, or trading behavior.

The existing occurrence/checkpoint repository remains the sole writer and
transactional fence. Production behavior remains unchanged.

## 3. Predecessor facts and why they are sufficient

V3-04V3c3c returns one genuine, one-object-bound
`SidecarPrepareCompletionResult` only after proving:

- the exact occurrence and immutable parent identity/fingerprint;
- the genuine V3-04V3c3b PREPARE effect proof;
- the exact committed C1 manifest and content-addressed work plan;
- the exact sequence-1 PREPARE INTENT; and
- the canonical sequence-2 PREPARE COMPLETED record.

Its completion record carries the fixed evidence tuple:

```text
PREPARE proof id/fingerprint
PREPARE manifest id/fingerprint
PREPARE work-plan id/digest
```

V3-04V3c4a consumes that result without reconstructing, copying, weakening, or
publicly exposing its capability. Request construction and service entry must
both revalidate the exact original completion object through c3c's existing
constructor/one-object invariants. A direct result, clone, replacement,
shallow/deep copy, serialized reconstruction, subclass, mapping, tuple, duck
type, copied capability, or reflectively mutated nested proof/manifest value
cannot enter the issuance boundary.

No predecessor module changes are allowed. In particular, c1, c2a, c2b, c3a,
c3b, c3c, V3-04V1, V3-04V3a, V3-04V3b1, and the COLLECT proof/completion chain
remain byte-for-byte unchanged.

## 4. Pure spawn descriptor contract

Add one new application module:

```text
trader/application/sidecar_spawn_intent.py
```

It defines two immutable exact-class pure values.

### `SidecarSpawnUnitDescriptor`

One flattened task unit, in manifest order, carrying at least:

```text
ordinal                         # positive global ordinal
work_item_ordinal               # positive manifest work-item ordinal
task_ordinal                    # positive ordinal within the work item
work_item_id
work_item_semantic_sha256
task_id
task_spec_sha256
route_id
route_fingerprint
blind_packet_id
blind_packet_sha256
outputs                         # exact ordered non-empty expectations
unit_fingerprint
unit_id
```

Each output preserves exactly the committed manifest's `output_id`,
`output_contract`, and `output_schema_sha256`. The unit fingerprint is SHA-256
of versioned, domain-separated canonical JSON covering every preceding field
except the derived fingerprint/id. The unit id is a separately
domain-separated digest over the unit fingerprint plus the exact parent
descriptor scene. No delimiter concatenation or `repr` participates.

### `SidecarSpawnIntentDescriptor`

The one bounded intent inventory, carrying at least:

```text
descriptor_contract_version
occurrence_id
parent_job_identity             # complete exact JobIdentity fields
parent_job_fingerprint
prepare_completion_checkpoint_id
prepare_completion_fingerprint
prepare_completion_operation_key
prepare_completion_idempotency_key
prepare_proof_id
prepare_proof_fingerprint
prepare_manifest_id
prepare_manifest_fingerprint
prepare_work_plan_id
prepare_work_plan_ref
prepare_work_plan_sha256
spawn_units                     # exact ordered tuple, empty permitted
descriptor_fingerprint
descriptor_id
```

The descriptor's canonical payload covers every field above except its derived
fingerprint/id and covers every complete nested spawn-unit payload in order.
The descriptor id is derived under a separate identity schema from the exact
occurrence, sequence-2 checkpoint id, and descriptor fingerprint. The canonical
UTF-8 bytes, fingerprint, and id must be single-sourced so construction,
service revalidation, and tests cannot drift.

The descriptor is derived only by a pure builder from the genuine completion
result. Callers cannot provide, reorder, omit, or override units. Flattening is
work-item order then task order; global, work-item, and task ordinals are
one-based and gap-free. The builder copies semantic scalar values into new
exact-class descriptor values and does not retain a mutable container supplied
by a caller.

An empty manifest `work_items` tuple yields one explicit descriptor with an
empty `spawn_units` tuple. This means “the exact committed bounded plan contains
zero spawn units”; it is not a claim of global source/task completeness, no-op
success, run GREEN, or #260 reconciliation.

Direct construction and copying of a valid descriptor are allowed because it
is pure data and carries zero authority. All constructors and the issuance
service independently re-run exact-class, exact built-in type, bounded text,
lowercase SHA-256, positive/gap-free ordinal, ordering, uniqueness, canonical
fingerprint, derived-id, and complete scene-binding checks. Reflective nested
mutation therefore fails before any port call. Fixed rejection text never
renders the rejected value.

No decoder or external byte parser is introduced. If implementation adds one
despite this ruling, it is out of scope and must stop for a new ADR rather than
silently broaden hostile/oversized/deep-input behavior.

## 5. Issuance request

The frozen public request is:

```text
IssueSidecarSpawnIntentRequest
  prepare_completion
  expected_attempt_count
  occurred_at
  claim_token                  # repr=False
```

Only the current ownership/time capability is caller-controlled. The request
has no occurrence, parent, proof, manifest, plan, descriptor, task, phase,
kind, sequence, predecessor, operation key, idempotency key, evidence,
projection, checkpoint, retry, repository, clock, backend, path, or IO field.

The exact genuine c3c completion object determines the occurrence, parent,
proof, manifest, work plan, predecessor, and task inventory. The service derives
the descriptor and every sequence-3 command semantic. Request construction and
service entry both revalidate the completion and ownership/time shapes with
fixed secret-safe errors.

## 6. Canonical sequence-3 command

The service derives exactly one `SidecarCheckpointCommand`:

```text
occurrence_id                  = completion.occurrence_id
phase                          = SPAWN
kind                           = INTENT
predecessor_checkpoint_id      = exact sequence-2 completion checkpoint id
expected_attempt_count         = request.expected_attempt_count
occurred_at                    = request.occurred_at
claim_token                    = request.claim_token
evidence                       = fixed tuple below
```

The operation and idempotency keys use distinct versioned domain separators and
fixed prefixes. Both canonical payloads cover byte-for-byte:

- complete occurrence and immutable parent identity/fingerprint;
- exact target sequence `3`, phase `spawn`, and kind `intent`;
- exact sequence-2 predecessor id and semantic fingerprint;
- exact sequence-2 operation/idempotency keys;
- PREPARE proof id/fingerprint;
- PREPARE manifest id/fingerprint;
- PREPARE work-plan id/ref/digest;
- spawn descriptor contract version/id/fingerprint; and
- the descriptor's complete canonical payload (or its canonical UTF-8 bytes
  represented unambiguously in the key preimage).

The claim token, owner, current attempt, lease, deadline, and occurrence time
are deliberately absent from the stable identities so a valid reclaim can
address the same exact sequence-3 intent. The checkpoint record still binds the
actual authorized attempt and occurrence time.

The fixed evidence tuple is exactly:

```text
(
  SidecarEvidenceRef(ref=completion.checkpoint.checkpoint_id,
                     sha256=completion.checkpoint.semantic_fingerprint),
  SidecarEvidenceRef(ref=proof.proof_id,
                     sha256=proof.proof_fingerprint),
  SidecarEvidenceRef(ref=manifest.manifest_id,
                     sha256=manifest.manifest_fingerprint),
  SidecarEvidenceRef(ref=manifest.work_plan.plan_id,
                     sha256=manifest.work_plan.sha256),
  SidecarEvidenceRef(ref=descriptor.descriptor_id,
                     sha256=descriptor.descriptor_fingerprint),
)
```

This tuple and the key payload transitively bind every source, candidate,
packet, route, task, and output expectation already frozen by PREPARE without
claiming any real-world completeness beyond that committed bounded plan.

## 7. Service and port

`SidecarSpawnIntentIssuancePort` exposes only the unchanged strict methods:

```text
get(occurrence_id) -> DailyReviewSidecarOccurrence | None
append_checkpoint(command) -> SidecarCheckpointRecord
```

`SidecarSpawnIntentIssuanceService.issue_spawn_intent(request)` performs:

1. exact request and genuine c3c completion revalidation;
2. pure descriptor derivation and independent canonical revalidation;
3. one strict occurrence read;
4. exact occurrence, parent, sequence-1 INTENT, and sequence-2 completion
   binding comparison against the completion/proof/manifest/work plan;
5. strict prefix/status classification;
6. at exact prefix 2 with RUNNING/no-prerequisite ownership, one command mint
   and at most one `append_checkpoint()` call;
7. full returned-record reconstruction against the minted command; and
8. only after a typed proved-no-write failure or store uncertainty, at most one
   strict resolution read and no retry.

The service never calls V3-04V3b1, c1/c2a/c2b/c3a/c3b/c3c operations, a
concrete repository, SQLite, a manifest table, a connection, or a second truth
store. It consumes the completion result's already-proven values and the
current occurrence/checkpoint read only.

## 8. Dispositions and exact replay

The closed additive disposition vocabulary is:

```text
SidecarSpawnIntentDisposition
  committed
  prepare_completion_mismatch
  not_at_prepare_completion
  spawn_intent_conflict
  already_advanced
  running_ownership_required
  terminal_parent
  ownership_or_time_fence_rejected
  current_state_changed
```

`committed` means only that the exact canonical sequence-3 SPAWN INTENT is
durably proven and is the current chain head. It does not distinguish fresh
insert from exact repository replay and grants no spawn/execution authority.

- prefix 0/1: `not_at_prepare_completion`;
- sequence-1/2 scene or completion mismatch: `prepare_completion_mismatch`;
- exact prefix 2 with scheduled/claimed parent: `running_ownership_required`;
- exact prefix 2 with completed/failed/expired parent: `terminal_parent`;
- exact chain-ending prefix 3: `committed` only when every sequence-3 record
  semantic reconstructs the originally minted command;
- conflicting chain-ending sequence 3: `spawn_intent_conflict`;
- prefix 4+: `already_advanced` on the initial read, never replay success;
- unchanged exact prefix 2 after proved-no-write rejection/conflict:
  `ownership_or_time_fence_rejected`;
- another valid state reached after proved-no-write rejection/conflict:
  `current_state_changed` unless a narrower mismatch/conflict/ownership/
  terminal classification applies.

The new fixed exception is `SidecarSpawnIntentCommitUnknown`. After a
`SidecarStoreError`, exactly one strict read may return `committed` only when the
chain ends at sequence 3 and that row is the exact minted command. Absence,
unchanged prefix 2, conflicting sequence 3, prefix 4+, or any mismatch raises
commit unknown. A resolution read's typed unavailability/corruption propagates.
There is no second append.

## 9. Result authority

`SidecarSpawnIntentResult` carries:

```text
occurrence_id
prepare_completion
descriptor
disposition
projection
checkpoint | None
private mint | None
```

Only `committed` carries the exact sequence-3 checkpoint and a module-private
one-object capability bound to the complete result fingerprint. Construction
revalidates the genuine c3c completion, canonical descriptor, occurrence,
projection/disposition matrix, exact sequence-3 record, keys, predecessor,
attempt/time semantics where available, evidence, and private mint. Direct,
clone, replacement, subclass, duck, copied-capability, shallow/deep-copy, and
serialization attempts cannot forge or duplicate a committed result. Harmless
zero-write results remain immutable pure values and carry no capability.

The module may expose one private validation handoff for a future separately
reviewed SPAWN executor, but it must not expose the mint or grant execution in
this slice. If no future handoff is necessary for this PR's tests, omit it.

## 10. TOCTOU and ownership rulings

- The initial read is advisory; V3-04V1 re-proves parent RUNNING status, exact
  attempt, claim token, lease, deadline, parent identity, full checkpoint
  prefix, predecessor, keys, and evidence inside `BEGIN IMMEDIATE`.
- Equality at `lease_until` or `deadline_at` rejects. There is no grace period.
- A valid reclaim may issue the same descriptor-bound intent with a new
  attempt/token/time; stable command identities remain unchanged while the
  committed record carries the new authorization facts.
- A stale/wrong/missing token, old attempt, requeue/start drift, parent
  transition, lease/deadline expiry, or chain advancement cannot append.
- Two racing invocations may both observe prefix 2, but uniqueness and the
  repository transaction allow at most one sequence-3 row.
- A record returned by a port is not trusted; every field must reconstruct the
  minted command before `committed` is minted.
- No race, failure, or uncertain outcome causes a second append.

## 11. Allowed file surface

- this frozen ADR and later factual review record;
- new `trader/application/sidecar_spawn_intent.py`;
- additive exports in `trader/application/__init__.py` for the public schemas,
  values, request, result, disposition, port, service, and commit-unknown
  exception;
- one focused hermetic adversarial suite
  `tests/test_v3_sidecar_spawn_intent.py`; and
- the narrow package/Product-Control/AST/import/API/test-set guard recognition
  needed for those additive symbols.

The new module may import only the standard library, public pure `trader.jobs`
contracts/projector/manifest values, the public c3c completion result and
disposition needed to consume that predecessor, and the public persistence
error taxonomy. It may not import a concrete store/repository, schema/codec,
c1/c2a/c2b/c3a/c3b operations or sources, generic intent issuance, Agent/
Gateway/backend/runtime/Prefect/scheduler, Product Control, filesystem/path/
environment/network/subprocess, V2, strategy, risk, approval, execution,
settlement, delivery, CLI/Web, prompt/cron/config, fairness, or capacity code.

## 12. Explicitly forbidden implementation

Claude Code must not:

- modify any predecessor module or public predecessor contract;
- reconstruct, copy, expose, or weaken c3c/c3b private capabilities;
- accept a caller-supplied descriptor, task inventory, evidence tuple, phase,
  key, predecessor, or occurrence identity;
- call any Agent/backend/process/session or execute/materialize a task;
- create a child `DomainJob`, task row, spawn row, output row, or new table;
- append sequence 4 or loop/continue to another phase;
- treat zero units or a durable intent as execution, completion, no-op success,
  semantic GREEN, delivery, or global completeness;
- add retry/sleep/backoff/reclaim/renewal/requeue/parent transition logic;
- implement #260 or #229;
- add Product Control, Prefect, scheduler, CLI/API/Web/UI, OpenClaw, V2,
  production, strategy, research, risk, approval, execution, settlement, or
  trading wiring; or
- read, move, rename, replace, or mutate `data/` or `data/trader.db`.

If existing contracts make this impossible without a schema/table/migration or
predecessor modification, implementation stops and reports the blocker. It
must not broaden the slice.

## 13. Acceptance and adversarial matrix

1. A genuine c3c completion at the exact sequence-2 prefix derives one
   canonical descriptor and appends exactly one sequence-3 SPAWN INTENT.
2. Descriptor bytes/fingerprint/id and every flattened unit/ordinal are
   deterministic across replay and independent of process hash/randomness.
3. Descriptor ordering is exact work-item then task order; outputs retain exact
   order; zero-work manifests produce the explicit empty descriptor.
4. Any candidate/parent/occurrence/checkpoint/proof/manifest/work-plan/task/
   route/packet/output identity, fingerprint, ref, ordinal, or ordering drift
   rejects or returns the exact mismatch disposition before write.
5. Direct/clone/replaced/subclass/mapping/tuple/duck, copied, serialized, or
   reflectively mutated completion/capability values reject before authority;
   descriptor copies remain pure data but any mutation/canonical drift rejects
   before a port call.
6. Exact prefix-2 is the only append cell. Prefix 0/1, conflicting completion,
   conflicting sequence 3, and prefix 4+ are distinct fail-closed outcomes.
7. Exact replay succeeds only when the byte-identical sequence-3 row is still
   the chain head. The same row followed by sequence 4 is advancement, not
   replay success.
8. Candidate/parent/occurrence/checkpoint/operation/idempotency mismatches and
   wrong predecessor id/fingerprint or evidence order/content cannot mint a
   committed result.
9. Scheduled/claimed parents require RUNNING ownership; completed/failed/
   expired parents are terminal. Non-RUNNING/terminal parents never append.
10. Missing/wrong/stale claim, wrong attempt, reclaim drift, new-start/requeue,
    lease equality/expiry, deadline equality/expiry, pre-scheduled time, and
    accepted-time/after-read drift fail closed under the repository fence.
11. Same-request/different-request and two-connection races leave at most one
    sequence-3 row; every invocation calls append at most once.
12. Repository rejection/conflict receives at most one strict read and no
    retry. It returns only exact replay or a strict explicit non-commit
    disposition.
13. Repository exception/unknown commit receives at most one strict read and
    returns committed only for the exact chain-ending sequence-3 row;
    otherwise fixed `SidecarSpawnIntentCommitUnknown` is raised.
14. Absent occurrence, corruption, rejection, conflict, store failure,
    descriptor mismatch, fence rejection, advancement, and commit uncertainty
    remain distinct. No repair, coercion, truncation, fallback, or normalization
    exists.
15. A port-returned partial/foreign/same-shape/wrong-slot/wrong-attempt/
    wrong-time/wrong-evidence record cannot mint committed.
16. Committed-result direct construction, `dataclasses.replace`, subclassing,
    exact-class clone, copied mint, shallow/deep copy, serialization, and
    reflective mutation cannot forge a second authority-bearing result.
17. Fixed errors and every public `repr` exclude claim tokens, raw descriptor
    bytes, proof/manifest facts, task/input/packet/output content, source
    exception/SQL text, paths, credentials, and secret sentinels; exception
    chaining is suppressed at fixed boundaries.
18. No decoder exists. Exact-class/AST/import/API guards prove no hostile-input
    parser, Agent/backend/process/task execution, sequence-4 append, phase loop,
    child DomainJob, schema/migration, Product Control, Prefect, scheduler, IO,
    V2, #260, #229, delivery, strategy, risk, approval, execution, settlement,
    trading, or production authority.
19. Hash/canonicalization tests use adversarial delimiter-like Unicode/text and
    prove domain separation of unit, descriptor, operation, and idempotency
    identities without rendering source values in errors.
20. c1/c2a/c2b/c3a/c3b/c3c, V3-04V1/V3a/V3b1, COLLECT proof/completion,
    occurrence/repository, Product Control, packaging, and characterization
    suites remain unchanged and green.
21. All tests use in-memory fakes or `tmp_path`/
    `AUTO_POLYMARKET_DB_PATH` isolated stores. No test reads or mutates live
    data or contacts a runtime, provider, network, credential, or production
    artifact.

## 14. Validation and review gate

Claude Code must run and report:

1. the focused SPAWN intent suite;
2. complete c3c/c3b/c3a/c2a/c2b/C1 PREPARE regression suites;
3. sidecar occurrence/repository/continuation/generic issuance and COLLECT
   proof/completion suites;
4. package, Product Control, AST/import/API, and characterization guards;
5. all `test_v3*.py` tests;
6. the Windows-compatible characterization selection;
7. the full suite, with any environment-only failure reproduced against the
   exact plan baseline rather than waived;
8. changed-file Ruff and `git diff --check`; and
9. the project Agent fixture smoke because this changes orchestration behavior;
   it proves harness wiring only, not a production trajectory.

This plan-only ADR must be committed before Claude Code is invoked. Claude Code
performs every concrete code/test/export edit and returns only a concise
summary, changed-file list, and validation conclusions. Codex independently
reviews the exact implementation head and sends concrete findings back to the
same Claude session until Codex records explicit **REVIEW PASS**.

The PR is small and targets `v3` only. Merge requires exact-head Codex PASS and
green self-hosted `focused-tests`, `v3-characterization`, and `full-suite`.
After merge, #143 and #181 receive exact consumed/unconsumed semantic
accounting. The clean primary `v3` checkout is fast-forwarded, the local and
remote feature branch are removed, and this exact isolated worktree is
deregistered. `master` is never touched.

## 15. Compatibility, rollback, and semantic accounting

This is additive pre-cutover code over the unchanged V3-04V1 writer and c3c
completion authority. No runtime call site is installed. Rollback is a code
revert only; there is no production data, schema, artifact, prompt, config,
cron, provider, credential, or trade action to undo.

Consumed by this slice:

- **L-001 / #142 / #226 / #255 / #322:** only the deterministic handoff from
  exact PREPARE completion to one durable SPAWN intent; an LLM/process/session
  observation remains non-authoritative.
- **L-008:** hermetic race, failure, canonicalization, mutation, and commit-
  uncertainty tests only.
- **L-010:** the current claim token is repr-excluded fencing input only and is
  never persisted, fingerprinted, or evidence.
- **L-012/L-013:** absence, mismatch, conflict, corruption, store failure,
  advancement, fence rejection, and commit uncertainty remain typed and fail
  closed.
- **L-015:** operational parent status, checkpoint progress, PREPARE proof, and
  SPAWN intent remain separate dimensions; intent is not semantic success.

Explicitly unconsumed:

- **#260:** global expected-versus-actual source/task/spawn/artifact/
  publication/delivery completeness, reconciliation, and run GREEN;
- **#229:** fairness, capacity, admission, batching, reservation, rotation,
  concurrency, retry, and deadline-service policy;
- actual spawn execution, Agent/backend/runtime invocation, child jobs,
  sequence-4 proof/completion, COLLECT/FINALIZE composition, delivery, parent
  finalization, Product Control, Prefect, scheduler, CLI/API/Web/UI;
- V2 replacement, production data/runtime, V3-10 cutover; and
- the Research Regime Promotion Gate: no production prompt, route, model,
  evaluator, research input, threshold, or cohort changes.

Behavior change: yes (isolated V3 SPAWN intent value/issuance capability only).  
Production behavior change: no.

## 16. Explicit next slice, not started

A later separately contracted slice may consume the chain-ending sequence-3
intent to perform or reconcile actual bounded task spawns and eventually prove
sequence-4 completion. That future work must define execution authority,
durable receipts, restart behavior, #260-relative versus global completeness,
and any child-job/runtime representation. None of it is designed, implied, or
authorized here.

## 17. Codex review record

Codex independently reviewed the exact corrected implementation head
`ce9bde3b835a8b18828f6fc70ac02cfe0b0ae3e4` and records **REVIEW PASS**.

Claude Code's initial implementation landed in
`c8416696c63a8acbfe8c2af2007bba7932906508`. Codex R1 found one blocking
invariant family in the otherwise bounded service: callers could directly
rebuild pure descriptor values with self-consistent outer fingerprints and ids
while violating embedded predecessor relations. The missing checks were the
exact `daily_review.sidecar` occurrence-parent binding, the derived work-plan,
route, and blind-packet identities, and the one-output-contract/one-schema-
digest rule inherited from the committed PREPARE manifest.

Claude Code corrected R1 in the reviewed head `ce9bde3`: the values now reuse
the existing public pure identity helpers, enforce the exact parent contract,
and preserve the complete output-contract schema matrix. New adversarial tests
recompute every outer fingerprint/id around each bad relation and prove the
invalid value still rejects with fixed secret-safe text; a valid rebuilt control
continues to construct. No predecessor module, schema, runtime, or production
surface changed.

Claude Code's exact-head evidence is: focused SPAWN suite 84 passed; affected
predecessor/guard suites 236 passed with one pre-existing skip; all
`test_v3*.py` tests 4,479 passed with 10 skipped; changed-file Ruff and
`git diff --check` clean. Its earlier full-suite run reported 6,930 passed and
15 skipped with 17 Windows-environment V2 failures reproduced identically on
the exact plan baseline; the four known Unix-only `fcntl` collection errors are
also baseline environment limits. Codex independently reran the complete new
suite plus the c1/c2a/c2b/c3a/c3b/c3c, generic issuance, COLLECT,
occurrence/repository, and Product Control guards: 850 passed with one existing
skip. Codex also reran the Windows-compatible characterization selection (15
passed), fixture Agent smoke (5/5), changed-file Ruff, and `git diff --check`;
all passed.

The reviewed implementation remains inside the frozen boundary: one pure
content-addressed bounded descriptor and one at-most-once sequence-3 SPAWN
INTENT issuance service over the unchanged V3-04V1 writer. It creates no child
job, spawns or executes no task, appends no sequence 4, adds no schema/table,
and consumes neither #260 global completeness nor #229 fairness/capacity.
Exact-head self-hosted `focused-tests`, `v3-characterization`, and `full-suite`
must still be green on the final PR head before merge.
