# V3-04V3c2b PREPARE persistence application

Status: **Frozen — Codex-approved implementation contract / ADR**

Date: 2026-09-30

Baseline: `3d5afe0ea4318e6fb112a9fa98b42e3476da32c9` (`v3`; PR #346
merged with all required self-hosted checks green)

Branch: `codex/v3-04v3c2b-prepare-persistence`; one PR targeting **v3
only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Predecessors:

- V3-04V3c1, `2026-09-29-v3-04v3c1-durable-prepare-manifest-foundation-plan.md`;
- V3-04V3c2a, `2026-09-30-v3-04v3c2a-deterministic-prepare-assembler-plan.md`;
- the unchanged V3-04V1 occurrence/checkpoint repository boundary; and
- the V3-04V3a continuation projection only as already consumed by c2a.

Incident and semantic-port context: #142, #226, #255, #260, #322 and
L-001/L-008/L-010/L-012/L-013/L-015. Issue #260 remains a future
out-of-band completeness authority. Issue #229 remains future
fairness/capacity evidence only.

## 1. Decision and sole authority boundary

V3-04V3c2b owns exactly one new application boundary:

> One narrow application service accepts only an exact genuine
> V3-04V3c2a `SidecarPrepareAssemblyResult`, revalidates that genuine
> handoff, performs one strict read of the named occurrence, and submits
> the result's **exact existing**
> `AcceptSidecarPrepareManifestCommand` at most once to the unchanged
> V3-04V3c1 `accept_prepare_manifest()` transaction. It returns only the
> exact strictly reconstructed C1 `SidecarPrepareManifestRecord`. If the
> accept call has an unknown store outcome, it performs at most one strict
> C1 manifest read and returns success only when that read proves the exact
> c2a manifest; otherwise it fails closed as unresolved commit uncertainty.

The service does not build, copy, normalize, reinterpret, or mutate any c2a
fact, work-plan byte string, digest, manifest, acceptance command, or identity.
It owns no second persistence truth and introduces no new row, table, schema,
manifest, command, receipt, checkpoint, or persisted disposition.

Behavior change: **yes (isolated V3 PREPARE persistence application
capability only)**. Production behavior change: **no**. V2 remains production
authority until V3-10.

## 2. Why this slice is separate and narrow

V3-04V3c2a deliberately stopped at a genuine in-memory assembly result. It
owns semantic assembly but imports no persistence. V3-04V3c1 already owns all
durable acceptance semantics:

- one `BEGIN IMMEDIATE` transaction;
- strict occurrence, parent-job/event-chain, and checkpoint-chain reload;
- replay-first behavior;
- occurrence/parent/sequence-1 PREPARE INTENT binding;
- current ownership, attempt, claim-token, lease, deadline, intent-time, and
  store-clock fences for a new row;
- immutable content-addressed insertion;
- exact replay versus semantic conflict;
- strict read/corruption classification; and
- commit/store failure taxonomy.

Reimplementing any of those decisions in an application adapter would create
a second persistence authority. Conversely, allowing arbitrary callers to
extract the c2a command and call the repository would discard the private
c2a genuine-result handoff. This slice closes only that missing application
seam.

The service's initial occurrence read is a deterministic source-health and
presence check, not an acceptance decision. In particular it must not reject
an exact replay merely because ownership rotated, the parent became terminal,
or the checkpoint prefix advanced after the original registration. C1's
replay-first transaction remains the sole authority for that distinction.

## 3. Existing authorities reused, never replaced

- **V3-04V3c2a** remains the sole assembly authority. c2b accepts only its
  exact genuine result and consumes the already-minted command by object
  identity. c2b derives no replacement command or semantic field.
- **V3-04V3c1** remains the sole manifest value, codec, acceptance, replay,
  conflict, corruption, and durable-read authority. Its repository methods
  and schema generation 10 remain byte/behavior unchanged.
- **V3-04V1** remains the sole occurrence/checkpoint truth. c2b appends no
  checkpoint and does not alter the fixed eight-boundary chain.
- **V3-04V3a** remains the sole continuation projector. c2b does not call it,
  add a continuation state, or interpret a stored manifest as progress.
- **V3-04V3b1** remains the sole INTENT issuance authority. c2b mints no
  operation or idempotency key.
- **V3-04V3b2a/b2b** remain the COLLECT proof/completion authorities and are
  untouched.
- **V3-04V2a/V2b** remain route/backend authorities. c2b does not inspect,
  resolve, or execute the routed tasks carried by the manifest.

## 4. Genuine c2a handoff

The c2a module adds one module-private sibling handoff:

```text
_validate_genuine_prepare_assembly_result(result) -> None
```

It is not exported from `trader.application` and is not a second constructor.
It must:

1. require the exact `SidecarPrepareAssemblyResult` class, never a subclass,
   tuple, mapping, duck type, manifest, command, or lookalike;
2. rerun the result class's complete frozen `__post_init__` invariants over
   its current fields from their existing single source of truth;
3. thereby re-prove the closed assembler version, exact work-plan bytes and
   digest, fact-set fingerprint shape, exact C1 manifest and command classes,
   command-to-manifest identity binding, manifest-to-plan digest binding,
   occurrence binding, and the private assembler capability bound to those
   exact objects and semantics; and
4. normalize every failure to one fixed secret-safe
   `SidecarPrepareAssemblyRejection` with suppressed cause/context.

It mints nothing and changes no public c2a constructor or error taxonomy. The
c2b service invokes it before any port method. A fake or reflectively tampered
result therefore performs zero durable reads and zero accept calls.

Genuine means "minted by and still equal to c2a's complete assembly
semantics"; it does not mean current, persisted, effective, completed, or
globally complete.

## 5. Narrow persistence port and public service

The new module is expected at
`trader/application/sidecar_prepare_persistence.py` and exposes:

```text
class SidecarPreparePersistencePort(Protocol):
    get(occurrence_id) -> DailyReviewSidecarOccurrence | None
    accept_prepare_manifest(command) -> SidecarPrepareManifestRecord
    get_prepare_manifest(occurrence_id) -> SidecarPrepareManifestRecord | None

class SidecarPrepareCommitUnknown(Exception): ...

class SidecarPreparePersistenceService:
    persist_prepare(result: SidecarPrepareAssemblyResult)
        -> SidecarPrepareManifestRecord
```

Final Python names may vary only for ordinary repository naming consistency;
the surface and semantics may not.

The concrete private-capability `DailyReviewSidecarRepository` satisfies the
Protocol structurally. There is no wrapper repository, adapter store, second
connection owner, callback, transaction handle, or generic command port. The
service constructor requires the three exact callable operations above and
exposes no repository interior.

The successful return value is the existing exact C1
`SidecarPrepareManifestRecord`; c2b defines no success/result dataclass,
disposition enum, registration mirror, or persistence receipt. The record is
the one durable truth.

`SidecarPrepareCommitUnknown` is a fixed-text, secret-safe application failure
only. It carries no command, record, token, path, digest, payload, SQL text,
or source exception. It is raised only after C1 reported `SidecarStoreError`
and the one permitted strict resolution read failed to prove the exact c2a
manifest. It is not persisted and grants no retry authority.

## 6. Exact bounded algorithm

One `persist_prepare(result)` invocation performs exactly:

1. Require the exact `SidecarPrepareAssemblyResult` class and invoke the
   module-private genuine-result validator before any port call.
2. Read the occurrence once through `port.get(result.manifest.occurrence_id)`.
   `None` raises the existing typed C1
   `SidecarPrepareManifestRejection`; strict store/corruption failures
   propagate unchanged. The read is not used to decide current ownership,
   prefix eligibility, or replay.
3. Invoke
   `port.accept_prepare_manifest(result.accept_command)` **at most once**,
   passing the exact command object by identity. No copied/rebuilt command,
   manifest, or field is permitted.
4. On a returned record, require the exact
   `SidecarPrepareManifestRecord` class and prove its manifest is exactly
   semantically equal to the c2a result's manifest, including the same
   manifest id and fingerprint. Then return that record unchanged. The
   original acceptance metadata may differ from the incoming command on a
   legitimate C1 replay after reclaim; c2b must not rewrite or reject it.
5. Existing typed `SidecarPrepareManifestRejection`,
   `SidecarPrepareManifestConflict`,
   `SidecarPrepareManifestCorruption`, and non-accept read failures propagate
   unchanged. There is no fallback, coercion, normalization, or retry.
6. Only when the accept call raises `SidecarStoreError`, call
   `port.get_prepare_manifest(result.manifest.occurrence_id)` at most once.
   A returned exact C1 record whose manifest exactly equals the c2a manifest
   proves the original command committed and is returned unchanged. `None`, a
   different valid manifest, or a wrong return type does not prove the command
   and raises `SidecarPrepareCommitUnknown`. A resolution read's own typed
   store or corruption failure propagates unchanged rather than being masked.

There is no loop, automatic retry, sleep, backoff, second accept call,
reassembly, result mint, checkpoint append, parent transition, phase
execution, clock read, or external IO.

## 7. Replay, races, transactionality, and provenance

### 7.1 Replay remains C1-owned

The adapter always submits the exact c2a command to C1. C1 decides:

- a new authorized row under the exact sequence-1 prefix and current running
  ownership;
- an exact replay returning the original record even after reclaim, terminal
  parent state, or checkpoint advancement; or
- a changed-semantic conflict.

c2b must not pre-classify these cases. Repeated calls with the same genuine
result remain deterministic and idempotent because C1 owns the one-row
uniqueness and replay rule.

### 7.2 Concurrent calls

Two application services using separate validated V3-store connections may
race. They still each call C1 at most once. C1's `BEGIN IMMEDIATE`, unique
edges, and replay/conflict logic produce one row:

- equal genuine c2a results return equal original C1 records;
- conflicting genuine results produce one winner and one existing typed C1
  conflict; and
- no c2b lock, mutex, ledger, or winner selection exists.

### 7.3 Commit uncertainty

The resolution read is evidence, not a retry. It proves success only by the
exact content-addressed manifest. Every other successful read result remains
unresolved for this invocation, matching the fail-closed precedent of the
one-step COLLECT completion service. A later caller may explicitly re-invoke
c2b with a genuine c2a result; C1 replay then resolves the durable truth. c2b
itself never recursively invokes or silently retries.

### 7.4 Provenance is preserved, not re-derived

Occurrence, immutable parent fingerprint, sequence-1 PREPARE INTENT id,
fingerprint, operation/idempotency keys, ordered evidence, source inputs,
work-plan bytes/digest, tasks, route and packet bindings, expected outputs,
and manifest identity remain the exact c2a/C1 values. c2b neither opens the
work-plan bytes nor calculates a replacement digest. The genuine handoff and
C1's independent atomic reload together close the producer-to-store boundary.

## 8. Allowed implementation surface

- this ADR and a narrow progress/accounting update in the root V3 plan;
- one new application module,
  `trader/application/sidecar_prepare_persistence.py`;
- one module-private genuine-result validator in
  `trader/application/sidecar_prepare_assembler.py`;
- additive public exports/docstring updates in `trader.application` for the
  port, service, and commit-unknown failure (not the private validator);
- one focused hermetic adversarial test module;
- narrow existing API/import/packaging/test-set guard updates required to
  recognize the new own-package module and symbols; and
- implementation/review outcome notes in this ADR after exact-head review.

The new application module may import only the standard library, the exact
c2a result/private validator, public pure `trader.jobs` occurrence/manifest
record contracts, and the existing public C1 persistence error taxonomy. It
must not import the concrete repository/store/SQLite/schema/codec module,
Agent/Gateway/backend/route/transport, V2 code, filesystem/path/environment,
runtime/Prefect/scheduler, Product Control, CLI/Web, prompt/cron/config,
strategy/risk/approval/execution/trading, proof/completion, fairness/capacity,
or delivery modules.

## 9. Explicitly forbidden surface

This PR must not:

- modify `accept_prepare_manifest`, `get_prepare_manifest`, C1 codecs,
  repository transaction/replay/read semantics, schema generation 10, DDL,
  migrations, or persisted rows;
- construct, copy, replace, normalize, or mutate the c2a work-plan bytes,
  digest, fact-set fingerprint, manifest, or acceptance command;
- add a second persistence result, receipt, table, repository, store, ledger,
  transaction, idempotency key, manifest schema, or durable status;
- infer PREPARE effect, append or authorize PREPARE COMPLETED, append any
  checkpoint, advance continuation, or transition/finalize the parent job;
- produce/authenticate upstream facts or packet bytes, discover candidates,
  decide source sufficiency, parse V2 research artifacts, or inspect files;
- invoke Agent/Gateway/OpenClaw/backend/transport/provider/session, execute
  tasks, create SPAWN/COLLECT/FINALIZE behavior, or add runtime composition;
- implement #260 expected-vs-actual/source/spawn/artifact/delivery
  completeness, semantic GREEN/DEGRADED, baseline advancement, or #229
  fairness/capacity/admission/rotation/retry policy;
- add Product Control, Prefect, scheduler, CLI/API/Web/UI, prompt, cron,
  config, or production composition/cutover;
- change V2, production `data/`/`data/trader.db`, research regime, provider,
  strategy, calibration, sizing, risk, approval, trading, or live execution;
  or
- refactor adjacent code beyond the private genuine-result handoff and narrow
  additive application surface required by this boundary.

## 10. Acceptance and adversarial matrix

1. A genuine c2a result over a fresh exact sequence-1 occurrence persists
   through one exact C1 command call and returns the exact C1 record; one row
   exists after close/reopen.
2. The service passes the exact `result.accept_command` object by identity and
   never constructs a command or accesses/modifies semantic fields to build a
   replacement.
3. A repeated identical invocation returns the original C1 record and metadata
   with one accept call per invocation and one total durable row.
4. Exact replay still succeeds after ownership reclaim, parent advancement,
   and checkpoint-chain growth; the initial c2b read never shadows C1's
   replay-first rule.
5. Two-thread/two-connection equal-result races return equal records and one
   row; conflicting genuine-result races produce one winner and one C1
   conflict with no duplicate/partial row.
6. Direct construction, subclassing, mapping/tuple/duck-type lookalikes,
   copied capability, wrong capability, and reflective mutation of every
   c2a result field fail through the private genuine-result validator before
   any port call.
7. An absent occurrence rejects before accept; strict occurrence corruption
   or store unavailability propagates unchanged and is never converted to
   absence or success.
8. Stale attempt/token, reclaim/requeue, non-running/terminal parent, advanced
   prefix for a new write, lease/deadline equality or expiry, pre-intent time,
   future store-clock time, cross-occurrence/parent/INTENT drift, and TOCTOU
   changes between initial read and accept remain exact C1 outcomes.
9. A returned wrong type, foreign manifest, changed manifest id/fingerprint,
   or same-shape forged record fails closed; no value from it is persisted or
   normalized.
10. Failure injection before insert, after insert/before commit, at commit,
    during rollback, and under lock proves: accept is called at most once; the
    one strict resolution read returns success only for the exact c2a
    manifest; absence/different record yields
    `SidecarPrepareCommitUnknown`; resolution corruption/store failure
    propagates its own typed category.
11. Unknown-outcome re-invocation with the same genuine semantics resolves by
    unchanged C1 replay and never writes a second row.
12. Claim tokens, refs, hashes, payloads, paths, SQLite/source exception text,
    and secret sentinels never appear in the service, port, exception, result
    `repr`, or fixed failure text; claim tokens remain unpersisted.
13. AST/import/API guards prove the module has no concrete repository/store,
    SQLite/schema/codec, IO, Agent, runtime, checkpoint/proof/completion,
    #260/#229, delivery, Product Control, V2, or trading authority. The
    private genuine validator is not publicly exported.
14. Existing c2a deterministic bytes/digests/manifest/command tests and all C1
    acceptance/replay/concurrency/corruption/migration tests remain unchanged
    and green; no C1 semantic or schema expectation changes.
15. Existing DomainJob, sidecar occurrence/checkpoint/continuation/issuance,
    COLLECT proof/completion, routing/backend/Gateway/C2a/C2b, Product Control,
    packaging, and characterization contracts remain unchanged.

All tests are hermetic and use exact in-memory fakes or explicit temporary
isolated V3 stores. They never read, move, rename, replace, or mutate `data/`
or `data/trader.db`, and contact no provider, credential, runtime, network, or
production artifact.

## 11. Required local validation

The implementation PR must run and record:

1. the new focused c2b persistence-application tests;
2. the complete c2a assembler and C1 prepare-manifest suites;
3. all prior sidecar occurrence/checkpoint, continuation, issuance, COLLECT
   proof, and COLLECT completion regression tests;
4. affected job/persistence/routing/Agent, packaging, and import-boundary
   tests;
5. all V3 tests;
6. the Windows-compatible characterization selection;
7. the full suite, with any environment-only baseline failures reproduced on
   the unmodified exact baseline rather than silently waived;
8. changed-file Ruff and `git diff --check`; and
9. fixture-only Agent smoke only if required by the repository's current V3
   check set; it remains harness wiring evidence, never production trajectory
   proof.

The exact PR head must receive Codex adversarial review **PASS** and all three
required self-hosted checks (`v3-characterization`, `focused-tests`,
`full-suite`) must be green before merge.

## 12. Compatibility and rollback

This is an additive pre-cutover application API. It changes no database,
schema, row, repository method, c2a semantic value, checkpoint, DomainJob,
Agent invocation, V2 composition, or production behavior. The concrete C1
repository already structurally satisfies the new Protocol.

Rollback is code revert only. Rows that may have been accepted in isolated V3
dev/test stores are valid pre-existing C1 rows and remain readable/replayable
by the prior C1 code; there is no down migration, cleanup, repair, or data
rollback. No production observation or cutover is claimed.

## 13. Semantic-port accounting

- **L-001 / #142/#226/#255/#322:** consumed only for one deterministic,
  restart/replay-safe application of the already assembled PREPARE manifest.
  No prompt/session continuation, shell orchestration, Agent spawn, phase loop,
  or runtime completion is added.
- **L-008:** applied through temporary-store concurrency, failure injection,
  replay, corruption, and baseline-preserving tests. Live runtime data remains
  physically untouched.
- **L-010:** applied by preserving the exact c2a ownership capability in the
  unchanged C1 command and relying on C1's atomic fresh owner/lease/deadline
  fences. c2b never adopts or reconstructs another owner's token.
- **L-012/L-013:** absence, rejection, conflict, corruption, store
  unavailability, exact committed evidence, and unresolved commit outcome stay
  distinct. Present corruption never falls back; the returned C1 record is
  retained rather than reconstructed into a second projection.
- **L-015:** preserved. A persisted manifest is effect-output registration
  only, not PREPARE effect proof, checkpoint completion, parent operational
  completion, semantic GREEN, completeness, or delivery authorization.
- **V3-04V3c1:** consumed unchanged as the sole durable acceptance/replay/read
  authority.
- **V3-04V3c2a:** consumed unchanged as the sole manifest/command assembly
  authority; its exact output is validated and applied, never re-derived.
- **#260:** explicitly **not consumed**. No source-set, spawn, artifact,
  transcript, or delivery completeness audit is implemented.
- **#229:** explicitly **not consumed**. No fairness, capacity, batching,
  admission, rotation, or retry policy exists.
- **Research Regime Promotion Gate:** unchanged. No production source, prompt,
  route, model, evaluator, threshold, strategy, or forward cohort is changed.

## 14. Explicitly unimplemented future work

- upstream validated-fact production, exact source-byte authentication,
  cutoff filtering, hindsight stripping, and packet-byte authentication;
- PREPARE effect proof and proof-gated sequence-2 PREPARE completion;
- SPAWN manifest/effect/completion and #260 independent completeness audit;
- FINALIZE, parent finalization, delivery, semantic health, and baseline
  advancement;
- #229 fairness/capacity/admission policy;
- Agent/backend execution, Prefect/runtime/scheduler composition, Product
  Control, CLI/API/Web/UI, prompts/cron, production composition, and V3-10
  cutover.

None of these receives implied authority or an implied API from this slice.

## 15. Implementation and independent review gate

Codex owns this contract, module/safety boundary, acceptance criteria, and
final review decision. Only after this ADR is committed may local Claude Code,
using the operator-configured model, perform every concrete code/test/export
edit strictly within this frozen plan. Claude returns only a concise summary,
changed-file list, and test conclusions — never complete files or full logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must
state exactly:

```text
Behavior change: yes (isolated V3 PREPARE persistence application capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted
checks are green may Codex update #143/#181, merge the one PR into `v3`, and
clean the feature branch/worktree. This task stops after V3-04V3c2b and must
not begin the next slice.

## 16. Implementation and review outcome (2026-10-02)

Implementation is complete on branch `codex/v3-04v3c2b-prepare-persistence`
from the exact v3 baseline `3d5afe0ea4318e6fb112a9fa98b42e3476da32c9`:
plan-only commit `e609a5cf411d5587f816562c5ef706a304092020`,
implementation commit `121d7e5814c56d9d999c56c49f19aae6aeb2b4b3`, and
correction commit `38ad2170f026f0b4233d47da332328527aead0fc` — the exact
reviewed implementation head. Codex exact-head independent adversarial
review records **PASS** with exactly one blocking finding, corrected
before the PASS:

- **R1**: an exact-class clone of a genuine assembly result could reuse
  the genuine module-private assembler capability and persist. Fixed by
  binding the capability once to its one original result object, with
  direct clone, `dataclasses.replace`, and `__init__`-bypass
  regressions. No other findings were recorded.

Exact-head local validation evidence:

1. focused C1/c2a/c2b tests: 158 passed;
2. complete V3 plus packaging/import-boundary selection: 4172 passed,
   10 skipped;
3. Windows-compatible v3 characterization selection: 15 passed,
   6637 deselected;
4. CI focused selection: 466 passed, with the same 2 Windows
   path-separator failures already independently reproduced on the exact
   unmodified baseline `e609a5c`; and
5. changed-file Ruff and `git diff --check`: passed.

Prior implementing-session full-suite evidence at the pre-correction head
`121d7e5`: 6618 passed, 15 skipped, 17 failed versus the exact unmodified
baseline `e609a5c` at 6582 passed, 15 skipped, and the same exact 17
failing node IDs; the +36 differential was the original new c2b module.
The correction commit `38ad217` is covered by the later focused and
V3+packaging passes above. The required Linux self-hosted
`focused-tests`, `v3-characterization`, and `full-suite` checks remain
pending and are the merge gate.

No `data/` or `data/trader.db` path was touched. Behavior change: **yes
(isolated V3 PREPARE persistence application capability only)**.
Production behavior change: **no**. Every unconsumed scope in sections
13 and 14 remains unchanged and unimplemented.
