# V3-03C2a durable Agent acceptance and replay fencing — Codex contract

Baseline: `80647eb077da41d14ea775b48c665296980fe633` (#203).
Branch: `codex/v3-03c2-agent-acceptance`; one PR targeting **v3 only**.
Owner: Codex plans and independently reviews; local Claude Code implements.

## Boundary decision and C2 split

This PR owns exactly one new authority boundary: an accepted result produced by
the trusted V3-03B `AgentGateway` may be committed once as a versioned, canonical,
durable acceptance receipt in the already-isolated V3 SQLite store. The receipt
is pre-cutover evidence only. It cannot publish an authoritative filesystem
artifact, advance a Candidate or DomainJob, grant research/trade eligibility,
schedule/retry work, or execute capital.

Behavior change: **yes**, additive isolated V3 persistence and API. Production
behavior change: **no**. V2 remains the production authority until V3-10.

C2 is deliberately split:

- **C2a (this PR):** gateway-source proof, canonical full-bundle receipt,
  migration generation 7, same-key replay and conflict fencing.
- **C2b (later PR):** filesystem promotion using only a C2a receipt, with a
  durable `PREPARED -> immutable publish -> COMMITTED` protocol and explicit
  crash recovery.

SQLite commit and filesystem publication cannot be one ACID transaction. A
single PR that wrote a success receipt before publication could record false
success; one that published before recording an intent could leave an
unattributable authoritative artifact. C2a therefore performs **no filesystem
operation** and never calls its output "promoted". C2b must first durably bind
the exact target identity, then publish exact hash-bound bytes without overwrite,
then commit success; it may not guess, repair, overwrite, delete, quarantine, or
adopt an unbound target.

## Allowed implementation surface

- `trader/agents/gateway.py` and additive `trader.agents` exports solely for an
  unforgeable-by-supported-API gateway acceptance marker;
- new agent-receipt codec/value/repository modules under `trader/persistence/`;
- additive `CandidateStore.acceptance_repository()` access to the same validated
  V3 connection and new typed persistence errors/exports;
- V3 schema generation 7 and focused hermetic tests;
- architecture documents.

Standard library and existing isolated V3 modules only. No V2 Storage/database,
`trader.delegation`, `trader.k3_dispatch`, production data path, real OpenClaw,
subprocess/network/session/tool/file I/O, filesystem staging/promotion, scheduler,
runtime/Prefect, daily-review wiring, CLI/API/UI, prompts/cron/config, Candidate or
DomainJob transition, research schema/input/features/model policy/regime, strategy,
risk, sizing, approval, execution, PydanticAI, or production composition root.

## One authority path: Gateway acceptance capability

`ValidatedBundle` remains an immutable structural value and can still be
constructed for tests. Structural validity is not proof that the trusted gateway
ran. Therefore the persistence surface must not accept a bare
`ValidatedBundle`, `AgentResult`, backend-declared `VALID`, or caller-provided
boolean.

`AgentGateway.run(task)` is enhanced so an accepted `GatewayOutcome` carries a
module-private identity capability created only on the gateway's success path,
after every existing schema/artifact/evidence/validator/clock check. Rejected
outcomes carry none. The accepted-outcome public shape and equality remain
compatible; the marker is non-serializable, excluded from repr/equality/hash,
immutable through ordinary supported Python operations, and has no public
constructor/factory/export. As elsewhere in this codebase, this
is a supported-Python-API authority boundary, not a security sandbox against
reflection or `object.__setattr__`.

`AgentAcceptanceRepository.accept(idempotency_key, outcome)` requires:

1. the exact `GatewayOutcome` class;
2. `reason == accepted`, an exact `ValidatedBundle`, and the private gateway
   capability;
3. the bundle's existing invariants to revalidate at call time;
4. a bounded canonical nonblank idempotency key.

No other public route inserts a receipt. Repository construction remains guarded
by the validated-store capability, so an arbitrary SQLite connection cannot
become a second writer.

The receipt value is exported from `trader.persistence` as the stable read-only
handoff type. The repository also exposes exactly two non-mutating lookups:
`get(receipt_id)` and `get_by_idempotency_key(idempotency_key)`, each returning
the fully decoded/revalidated receipt or `None`. They never accept a bundle or
create/update a row. This lets restart/audit and future C2b consume the committed
receipt itself; C2b must never require a fresh gateway submission to rediscover
durable acceptance.

## Receipt v1 and canonical semantic fingerprint

`AgentAcceptanceReceipt` is a frozen/slotted exact value. Receipt schema version
is an explicit field equal to exact integer `1`. It exposes only bounded
identifiers, enums, exact UTC
timestamps, nonnegative exact integers, immutable tuples, and SHA-256 digests:

- opaque deterministic `receipt_id`;
- caller-supplied `idempotency_key`;
- lowercase `semantic_fingerprint`;
- the complete immutable `AgentTask` snapshot;
- the complete immutable `AgentResult` snapshot;
- exact output schema identity and digest-bound schema bytes hash;
- ordered output `ArtifactRef` identities and hashes;
- gateway `checked_at`;
- store `recorded_at`.

The persisted canonical payload contains the complete task and result contract,
including contract/schema versions, task/type/subject, ordered inputs, requested
primary and allowed fallbacks, cutoff/deadline/tool policy, prompt/code/invocation
provenance, result status, exact attempt interval, requested/effective/fallback
evidence, execution evidence, ordered output refs/hashes, usage, validation state,
errors, schema identity/hash, and checked time. It stores no output/schema bytes,
prompt text, transcript, exception text, credential, path, URL permission, or
free-form error. The existing contract's opaque refs are retained as evidence,
not resolved or treated as path authority.

One codec is the sole serialization authority. It uses UTF-8 JSON, sorted keys,
compact separators, `ensure_ascii=False`, no NaN/Infinity, exact key sets at every
level, canonical UTC text, exact integers (never bool), raw closed enum values,
and ordered arrays. Decoding rejects duplicate keys, unknown/missing keys,
noncanonical JSON/timestamps, wrong types/enums/versions, duplicate/conflicting
refs, and any reconstructed contract inconsistency. Re-encoding a decoded row
must be byte-identical to stored payload text.

The semantic fingerprint is SHA-256 over a domain-separated/versioned canonical
payload containing every receipt semantic above **except** `receipt_id`,
`idempotency_key`, `semantic_fingerprint`, and store-observed `recorded_at`.
Operational replay time never changes semantics. The deterministic receipt id is
derived from a separate domain-separated canonical tuple of idempotency key and
semantic fingerprint, with an opaque fixed prefix; delimiter concatenation is
forbidden.

The store duplicates only the minimum lookup/audit columns beside the canonical
payload: receipt id, unique idempotency key, fingerprint, task id, invocation id,
schema name/version/hash, checked_at, recorded_at. Every read re-decodes the full
payload and verifies each duplicated column, fingerprint, derived receipt id, and
canonical re-encoding. Corrupt or noncanonical rows raise a typed, fixed,
secret-safe corruption error; nothing is normalized, inferred, or repaired.

## Atomic acceptance, replay, conflicts, and failures

Acceptance executes on the existing V3 store connection under one
`BEGIN IMMEDIATE` transaction:

1. validate the gateway capability and build the exact canonical payload before
   opening a transaction;
2. acquire the write lock;
3. read the unique idempotency-key row;
4. if absent, insert exactly one receipt and commit;
5. if present and the fully revalidated stored semantic fingerprint/payload
   equals the incoming semantics, commit the empty transaction and return the
   originally stored receipt, including its original `recorded_at`;
6. if present with different semantics, roll back and raise typed
   `AgentAcceptanceConflict` with fixed text that echoes no key/ref/hash/value;
7. any lock, SQLite write, commit, decode, or unexpected repository failure
   returns no receipt from this call; roll back when the connection owns a live
   transaction and raise a typed secret-safe persistence failure or corruption.

The unique idempotency key plus `BEGIN IMMEDIATE` gives concurrent calls at most
one inserted winner. A loser observes and returns that exact row only for
identical semantics. There is no update/delete/upsert/replace API and no success
status separate from the committed row, so a failed call cannot leave a false
success receipt. Reopen/restart replay follows the same path.

This receipt is the only future C2b input. C2b may not accept a new bundle to
"repair" or replace its semantics. A C2a receipt does not itself prove current
staging bytes still exist; C2b must re-bind the exact immutable bytes and hashes
before publication under its separately reviewed protocol.

## Schema generation 7 and migration contract

The isolated V3 ledger advances exactly from generation 6 to generation 7:

`(7, "agent-acceptance-receipts-v1")` owns only
`agent_acceptance_receipts`. Fresh initialization writes the cumulative v1..v7
schema and ledger atomically. Exact v6 upgrades create the table and v7 ledger
row together under the existing registered `BEGIN IMMEDIATE` algorithm.

The table has an exact primary key on `receipt_id`, unique keys on
`idempotency_key` (replay edge) and `semantic_fingerprint` is **not** globally
unique (distinct explicit keys may intentionally record the same semantics),
strict digest/integer checks, and no foreign key to Candidate/Job tables. It is
pre-cutover cognitive evidence, not domain state.

Required migration evidence:

- genuine frozen previous-version synthetic v6 DB built directly from the v6
  schema/ledger definition (not by initializing v7 and deleting v7 state), with
  representative candidate,
  candidate-event, legacy-import, job, job-event and due-selection rows;
- v6 -> v7 upgrade with exact row preservation;
- migration failure rolls back both DDL and ledger;
- fresh initialization and exact-current no-op reopen;
- concurrent exact-v6 open leaves one exact v7 generation and both opens valid;
- partial v7 table with v6 ledger, gapped/duplicated/unknown history, and newer
  ledger all fail closed without lower migration or repair;
- older-binary v6 view fences a v7 store;
- V2-shaped, mixed-marker, foreign application id, live V2 path, and symlink
  alias refusal remain green.

All tests use `tmp_path` or explicit isolated paths. They must not inspect,
depend on, move, rename, replace, or mutate local `data/`, `data/trader.db`, or a
production corpus.

## Acceptance and adversarial matrix

1. Primary/fallback, VALID/UNVALIDATED gateway successes persist complete exact
   receipts; backend self-report, bare result/bundle, rejected outcome, forged
   outcome, wrong/subclass values and mutated private marker fail before DB write.
2. Every task/result/invocation/schema/output/checked-at field changes the
   fingerprint; operational `recorded_at` and idempotency key do not.
3. Same key/same semantics returns the original receipt without a second row;
   same key/different semantics raises typed conflict; distinct keys may store
   equal semantics; restart replay is identical.
4. Genuine concurrent same-key/same-semantic and same-key/different-semantic
   races on separate connections produce at most one insert and deterministic
   replay/conflict results.
5. Corrupt each payload field, duplicated lookup column, digest, receipt id,
   JSON key/container/enum/int/timestamp/version/canonical form and prove reads
   fail closed without repair or leaked value.
6. Inject failure before insert, after insert before commit, at commit, and DB
   lock; no callable success receipt exists unless the row committed. BaseException
   propagates after rollback where applicable.
7. No filesystem/network/subprocess/OpenClaw/V2/production-data access; AST/import
   tests prove no production consumer and no Candidate/Job/strategy/execution
   authority. No receipt is called promoted or authoritative research output.
8. Focused Agent + acceptance + migration tests, all V3/packaging,
   Windows-compatible characterization, changed-file Ruff/diff checks, and the
   project Agent fixture smoke run locally. Exact PR-head `focused-tests`,
   `v3-characterization`, and Linux `full-suite` CI must be green. Fixture smoke
   is harness evidence only, never production trajectory proof.

## Compatibility, rollback, and lesson consumption

03A envelope v1, 03B gateway validation reasons, and C1 transport wire v1 remain
unchanged. The private success marker is additive to the existing gateway result
surface and has no wire representation. Store generation 7 is isolated V3-only;
there is no V2 DB migration, conversion, backfill, or production observation.

Rollback before any C2b consumer is code rollback to the prior V3 commit plus
discarding the isolated pre-cutover test/dev v7 store, or opening a retained v6
snapshot with the prior code. There is no destructive down migration and no
production data rollback. Once a future C2b references receipts, rollback must
retain the v7 store read-only and is owned by C2b's plan.

Semantic port only; no `master` merge/cherry-pick:

- #96/#99/#108/#112: full invocation/schema/output provenance, deterministic
  validator source, immutable success accounting, and replay conflict become
  durable; filesystem staging/promotion/quarantine/reconciliation remain C2b.
- #181 L-001: **partially consumed further** for durable hash/idempotency/persist
  acceptance. Daily-review prepare/finalize, sidecar isolation/delivery truth and
  runtime vertical wiring remain pending.
- #181 L-008: consumed for this slice through hermetic tests and a genuine v6
  synthetic upgrade with migration-order/concurrency/partial-ledger fixtures.

No other lesson is claimed consumed.
