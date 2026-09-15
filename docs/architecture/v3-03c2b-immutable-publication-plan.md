# V3-03C2b immutable filesystem publication and crash recovery

Status: Codex-owned implementation contract

Date: 2026-09-14

Baseline: `f97b83ef3a966b99aac949152227482fbd222062` (PR #217)

Branch: `codex/v3-03c2b-immutable-publication`; one PR targeting **v3 only**

Umbrella: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

## 1. Boundary, behavior and non-authority

This PR owns exactly one new authority boundary: one output already proven by a
committed V3-03C2a `AgentAcceptanceReceipt` may be published once from an
explicit isolated staging root to an explicit isolated publication root, with a
durable intent committed before filesystem mutation and a separate durable
commit receipt written only after immutable, hash-bound filesystem publication
is proven.

Behavior change: **yes** — additive isolated V3 publication persistence and
filesystem API. Production behavior change: **no**. V2 remains the only
production authority until V3-10. A committed C2b publication is pre-cutover
cognitive artifact evidence only. It does not advance a Candidate or DomainJob,
make research eligible, choose retry/backoff/terminality, schedule work, approve
a strategy, or grant execution/capital authority.

SQLite and a filesystem are not one ACID transaction. The only truthful state
machine is therefore:

```text
ABSENT
  -- SQLite transaction commits immutable intent --> PREPARED
PREPARED
  -- exact source-set verification
  -- owned temporary byte snapshot
  -- no-replace publication
  -- target/ownership verification
  -- separate SQLite transaction commits evidence --> COMMITTED
```

`PREPARED` is not success. A visible target is not success. Only a strictly
decoded commit row joined to its strictly decoded intent and C2a receipt is
`COMMITTED`. No API calls the SQLite/filesystem sequence atomic.

## 2. Allowed implementation surface

- new publication request/value/codec/repository modules under
  `trader/persistence/`;
- additive `CandidateStore.publication_repository(root)` construction from the
  same validated isolated V3 connection;
- additive typed persistence errors and public immutable handoff values;
- isolated V3 schema generation 8 and a genuine frozen v7 fixture;
- focused hermetic tests and these architecture documents.

Standard library and existing isolated V3 modules only. There is no real
OpenClaw transport or subprocess/network/composition root; no C1 wire change;
no V2 `k3_dispatch`/`delegation` consumer; no production prompt, cron, config,
CLI, API or UI; no scheduler/runtime/Prefect/daily-review vertical; no Candidate
or DomainJob transition; no research schema/input/features/model-policy/regime,
strategy, risk, sizing, approval, execution or PydanticAI change.

## 3. The sole input authority

The public mutation surface accepts an exact frozen
`AgentPublicationRequestV1`. It contains only:

- a bounded canonical publication idempotency key;
- the committed C2a `receipt_id`;
- the selected output ref;
- a tuple of source bindings, in the exact order of every receipt output;
- one canonical target-relative path.

Each source binding contains the output ref and one canonical source-relative
path. The repository reloads the receipt by `receipt_id` from the same validated
store, strictly decodes and revalidates it, and requires the binding tuple to
equal the receipt's complete ordered `(ref, sha256)` output tuple. The selected
ref must identify exactly one member. A fresh `GatewayOutcome`,
`ValidatedBundle`, `AgentResult`, backend-declared `VALID`, caller boolean,
digest-only assertion, or separately constructed receipt is never accepted.

One intent publishes one selected output. This is deliberate: a multi-target
intent would create a second partial-bundle state machine. The intent still
binds and every attempt revalidates the complete ordered receipt output/source
set, so selecting one output cannot erase or reorder its accepted bundle
context. `(receipt_id, selected_output_ref)` is unique: another key cannot
redirect one accepted output to another target. Canonical target identity is
also unique: two intents cannot claim one target.

`publish(request)` is the prepare-plus-attempt entry point.
`recover(publication_id)` accepts no task, result, bundle, receipt value, source
mapping, target or caller proof; it uses only the committed receipt, persisted
intent, configured root and current filesystem facts. Read-only lookup returns
the reconstructed publication record. There is no update, replace, adopt,
repair, quarantine or delete API.

## 4. Canonical intent and commit evidence

The intent schema is exact version 1. A frozen/slotted intent binds:

- opaque deterministic `publication_id`;
- idempotency key and lowercase semantic fingerprint;
- C2a receipt id and receipt semantic fingerprint;
- complete ordered source bindings with receipt output ref/hash;
- selected output index, ref and hash;
- canonical root identity and source/target relative paths;
- canonical temporary owner-marker and byte-snapshot relative paths;
- a cryptographically random 128-bit lowercase nonce allocated before the
  prepare transaction and included in the semantic intent payload;
- exact UTC `prepared_at`.

The semantic fingerprint is SHA-256 over a domain-separated, versioned canonical
payload containing every semantic field except derived publication id,
idempotency key, nonce and operational timestamps. The nonce is retained on
same-semantic replay but cannot make the request semantic differ. The
publication id is derived from a separate domain-separated canonical tuple of
key and fingerprint. Delimiter concatenation is forbidden.

The commit schema is exact version 1 and binds the publication id, intent
fingerprint, receipt id/fingerprint, selected ref/hash, root/target identity,
target byte count, exact filesystem identity observed after publication, and
UTC `committed_at`. The commit is an append-only one-to-one row, not an update
that overwrites PREPARED evidence. Publication state is derived by commit-row
existence.

One canonical JSON codec is the serialization authority for both rows: UTF-8,
sorted keys, compact separators, `ensure_ascii=False`, no NaN/Infinity, exact
key sets, exact integers (never bool), canonical UTC, closed versions and
byte-identical decode/re-encode. Every read verifies duplicated lookup columns,
fingerprints, derived ids, receipt binding, target/stat evidence and canonical
payload bytes. Corruption is a typed fixed-text failure; nothing is normalized,
inferred or repaired.

## 5. Root, path and file ownership model

`CandidateStore.publication_repository(root)` requires an explicit absolute,
strictly resolved, existing ordinary directory. The repository never consults
cwd, home, environment variables, V2 `data/`, or a default root. The root and
all ancestors/components used by the protocol must be ordinary directories,
not symlinks, junctions or Windows reparse points.

The root has three pre-existing controlled subtrees:

```text
<root>/staging/      # read-only inputs for C2b
<root>/published/    # immutable protocol targets
<root>/.publication-tmp/ # protocol-owned owner markers/snapshots only
```

C2b creates no source/target parent directories. Every component must already
exist as an ordinary non-reparse directory. Relative paths use `/`, lowercase
ASCII canonical components and a bounded grammar; empty/dot/dot-dot components,
absolute/UNC/drive paths, backslashes, colons, control characters, trailing
dots/spaces, alternate data streams, non-ASCII text and reserved Windows device
names are rejected. Canonical case-folded path identities are persisted and
compared so Linux cannot create a pair that aliases on Windows. Source and
target bindings must be distinct and cannot name either temporary path.

Before use, each source is opened no-follow where supported, then `fstat`-checked
as a regular file. Its lstat/reparse identity, size and stable pre/post-read
metadata must agree with the open handle. Symlinks, reparse points, directories,
sockets/devices/FIFOs, hard-link aliases (`st_nlink != 1`), path swaps and root
escapes fail closed. All bytes are streamed and SHA-256 verified in receipt
order on every publication/recovery attempt. The selected output's exact bytes
are simultaneously copied into the protocol temporary snapshot; C2a receipt
existence never substitutes for current staging bytes.

The PREPARED intent contains a random nonce and exact protocol-owned temporary
names. After PREPARED commits, an exact zero-byte owner marker is created with
exclusive create inside `.publication-tmp`; that marker plus the matching
intent/nonce is the ownership proof for the adjacent byte snapshot. A missing,
non-regular, non-zero, reparse, wrong-name or conflicting marker proves nothing.
Only a matching marker permits removal/recreation of that intent's partial byte
snapshot. No other file is ever removed.

After the selected snapshot is fully written, hash-checked and `fsync`ed, C2b
publishes with an atomic same-filesystem hard link from snapshot to target.
Hard-link creation is the portable no-replace primitive: it fails if the target
already exists, unlike POSIX rename/replace. The snapshot stays present until
COMMITTED, so recovery can prove the visible target and snapshot are the same
filesystem object (`samefile` plus exact stat identity) rather than merely equal
bytes. C2b reopens and hashes the target before commit. It never chmods,
rewrites, truncates, replaces, renames away, quarantines or deletes a target.

On POSIX, the snapshot file and target parent directory are fsynced before the
commit row. On Windows, CPython has no portable directory-fsync contract; the
required process-crash proof is successful exclusive hard-link creation followed
by reopening, same-file/stat verification and full target hash verification
after the already-fsynced snapshot. Tests exercise both branches explicitly.
Power-loss guarantees beyond the host/filesystem's documented flushed-file and
directory-entry semantics are not claimed.

Post-COMMITTED cleanup may remove only the matching owned snapshot and zero-byte
owner marker. It is best-effort, happens after durable success, cannot change the
committed result and cannot replace or conceal a publication failure. A leftover
owned temporary pair is harmless and may be cleaned on exact replay; no target
or source is cleanup-eligible.

## 6. Transactions, replay and concurrency

Preparation builds and validates request semantics and reloads the receipt, then
uses one `BEGIN IMMEDIATE` transaction:

1. re-read and strictly validate the C2a receipt;
2. resolve the idempotency key, output-claim and target-claim unique edges;
3. absent semantics insert one immutable intent and commit;
4. same key/same full semantics commits the empty transaction and reuses the
   original intent, including nonce and `prepared_at`;
5. same key/different semantics or another intent claiming the output/target
   rolls back with typed fixed-text conflict;
6. lock/write/commit uncertainty returns no success and is resolved only by
   exact replay/read.

After a PREPARED row exists, publication/recovery acquires a new
`BEGIN IMMEDIATE` transaction and holds that SQLite single-writer lock across
the bounded filesystem proof and commit-row insert. This is serialization, not
cross-resource atomicity. It ensures at most one repository connection can act
as the publisher/recoverer at a time. A DB lock before this transaction causes
no filesystem mutation. A process death rolls the transaction back while the
durable intent and owned filesystem facts remain recoverable.

If a valid commit row already exists, exact replay verifies the current target
against its committed identity/hash and returns the original record without any
rewrite. A missing/changed/replaced/non-regular target after COMMITTED is durable
corruption, not permission to restore it from source or temporary bytes.

## 7. Complete crash and failure matrix

| Window / failure | Durable facts | Required result |
|---|---|---|
| Before PREPARED commit | no intent; no protocol file | no success; exact retry may prepare |
| PREPARED commit returns uncertain | row may exist; no protocol file required | typed store-unknown; lookup/replay decides, never guess |
| PREPARED after commit, before owner marker | intent only | recovery creates exact owner marker, then republishes from receipt + source facts |
| Owner marker created, before/during snapshot write | intent + owned marker + absent/partial snapshot | target must be absent; recovery revalidates all sources, removes only owned partial snapshot, rewrites it |
| Source missing/changed/reordered/aliased at any attempt | intent may remain PREPARED | typed source failure; no COMMIT and no target mutation |
| Snapshot fsync/create/write failure | PREPARED plus owned temp facts | no false success; retain diagnosable facts; only owned partial may be retried/cleaned |
| Target exists before link, even exact hash | PREPARED plus unowned target | target conflict; no adopt/overwrite/repair/delete/quarantine/rename-away |
| Link succeeds, target visible, before commit | intent + owned marker/snapshot + target | recover only if all sources revalidate, target hash is exact, and target is same file/stat as the owned snapshot; then COMMIT |
| Target exact but owned marker/snapshot absent or conflicting | PREPARED + target | remain fail-closed target conflict; hash equality alone is never ownership |
| Target/file or directory fsync/reopen/stat/hash failure | PREPARED, target may be visible | no COMMIT; subsequent recovery must prove the complete facts again |
| COMMITTED insert/commit returns uncertain | target + owned temp; commit row may exist | no returned success; replay returns original commit if present, otherwise proves and commits |
| Same key, same semantics, concurrent/restart | one intent/commit | all successful callers return the original record; no duplicate write |
| Same key, different semantics | at most original intent | typed conflict, no filesystem mutation by loser |
| Different key, same output or target | one unique claimant | typed conflict before filesystem mutation by loser |
| DB lock at prepare/publication | prior durable state only | typed store failure; no new filesystem mutation |
| COMMITTED target later changes/disappears | immutable commit row + bad current fact | typed corruption; never self-heal |
| Cleanup failure | COMMITTED plus owned temp residue | committed result remains truthful; no unrelated file is touched |

All ordinary and `BaseException` paths roll back best-effort only when this
connection owns a transaction. Rollback/cleanup failures never replace the
primary error and no exception/SQLite/OS text, path, ref, key, hash or content is
echoed. Repository errors expose only closed reason/stage enums and fixed text.
The repository records facts; it does not choose retries, delays or domain
terminality.

## 8. Schema generation 8, compatibility and rollback

The isolated ledger advances exactly to:

```text
(8, "agent-artifact-publications-v1")
```

Generation 8 owns an append-only `agent_publication_intents` table and an
append-only one-to-one `agent_publication_commits` table. Intents reference the
C2a receipt, commits reference intents, and neither references Candidate/Job.
Unique edges cover idempotency key, `(receipt_id, selected_output_ref)`, canonical
target identity and one commit per publication. CHECK constraints fence exact
versions, hashes and nonnegative exact integers. Canonical payloads are strictly
revalidated on every read.

Required migration evidence uses a genuine frozen `v3_schema_v7.sql` fixture
copied from exact baseline `f97b83e`, not a v8 schema with rows removed:

- fresh v8 initialize and exact-current no-op reopen;
- real frozen v7 -> v8 upgrade with representative candidate, candidate-event,
  legacy-import, job, job-event, due-selection and C2a receipt rows preserved;
- migration failure atomically rolls back both new tables and ledger row;
- concurrent exact-v7 open yields one exact v8 generation and valid connections;
- partial v8 table(s) with v7 ledger, gapped/duplicated/unknown history and newer
  ledger all fail closed without repair/lower migration;
- older-binary v7 view fences v8;
- V2-shaped, mixed-marker, foreign application id, live V2 path and symlink alias
  refusal remain green.

C2a receipt/schema v1, 03A contracts, 03B gateway reasons and C1 wire remain
unchanged. There is no V2 DB migration, production backfill, prompt/config
migration or production observation. Rollback is code routing back to C2a while
retaining the v8 isolated store and publication root read-only; a retained v7
snapshot may be opened with the prior code. There is no destructive down
migration and already published targets are never deleted or overwritten.

## 9. Acceptance and adversarial matrix

1. Only a same-store committed, strictly decoded C2a receipt can prepare; fresh
   gateway/result/bundle/receipt objects and caller proofs are absent from the
   API and fail static/runtime boundary tests.
2. Every receipt/source/output/root/target semantic changes the fingerprint;
   key, nonce and timestamps follow their specified excluded/operational roles.
3. Full ordered sources are re-opened and hash-verified on every attempt;
   missing, changed, reordered, duplicate, alias, hard-linked or unstable sources
   never publish or commit.
4. Same-key replay/restart returns original PREPARED/COMMITTED values; different
   semantics conflict; output and target unique edges fence alternate keys.
5. Genuine separate-connection races prove at most one publisher and exact
   same/different-semantics outcomes.
6. Path traversal, absolute/UNC/drive paths, slash variants, case/Unicode aliases,
   reserved Windows names, symlink/junction/reparse/root escape, non-regular
   files, parent swaps and uncontrolled directories fail closed on Windows and
   Linux (native tests plus explicit platform-branch fakes where required).
7. Pre-existing targets of different or identical bytes, target/source aliases,
   and target mutation after commit never trigger overwrite, adoption or repair.
8. Failure injection covers every row of the crash matrix, including commit
   uncertainty, DB lock, owner/temp creation, partial write, file fsync, hard
   link, directory fsync, reopen/stat/hash and cleanup. Recovery never invokes
   backend/gateway.
9. Corrupt every intent/commit canonical payload and duplicated lookup/stat
   column; reads fail closed without normalization, repair or leaked values.
10. AST/import tests prove no V2, OpenClaw/subprocess/network, production data,
    Candidate/Job, scheduler, strategy/risk/approval/execution or other production
    consumer. COMMITTED grants no downstream authority.
11. Focused publication/acceptance/migration tests, all V3 + packaging,
    Windows-compatible characterization, changed-file Ruff/diff checks and Agent
    fixture smoke run locally. Exact PR-head GitHub `focused-tests`,
    `v3-characterization` and Linux `full-suite` must be green. Fixture smoke is
    harness evidence only.

## 10. Semantic port and review gate

This is a semantic port only; no `master` merge/cherry-pick:

- #96: intent precedes publication-side accounting and success is immutable;
- #99: staging/final ambiguity never authorizes overwrite/adoption; provenance
  and ownership are required for recovery;
- #108: the complete ordered schema/output contract and exact bytes are
  revalidated; semantic invalidity is not confused with I/O;
- #112: invocation/output/route truth comes only through the committed C2a
  receipt; no missing identity is fabricated;
- #181 L-001: consumes the durable hash/idempotency/persist/finalize edge for
  artifact publication; daily-review sidecar isolation/delivery truth/runtime
  wiring remains pending;
- #181 L-008: applies hermetic storage/filesystem tests and a real frozen v7
  migration fixture.

Claude Code implements only after this contract is committed and posted to
#143. Codex independently reviews the exact-head diff, schema, path boundary,
concurrency/crash recovery and validation evidence. Findings return to Claude
until Codex records PASS. The PR targets only `v3`; merge requires local gates
and all required CI checks green.
