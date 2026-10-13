# V3-04V3d3a child-job binding schema/migration foundation plan

Status: **IMPLEMENTED — Codex independent implementation review PASS; final-head Linux CI pending**
Date: 2026-10-13
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `c69efc3` (#387)
Plan, acceptance and independent review: Codex
Concrete code/test implementation: Claude Code, operator-configured model

## Decision and present boundary

This slice adds exactly one additive schema generation to the isolated V3
store: version 13 -> 14, introducing the single immutable per-unit
child-job binding relation the frozen d2 contract minimally requires. It
is DDL, shape validation, and migration registration only. No writer
exists after this PR: no repository method, no `JobRepository.create`
change, no application command, no reader/resolver, no scheduler, Agent,
Gateway, Prefect, Product Control, CLI, API, or UI surface, and no V2,
production, `data/`, or trading behavior changes. Because zero code
paths write to or read the new table, the schema grants no authority and
fabricates no fact; the safe one-table contract below is specifiable
without a future writer, so no narrower ADR-only alternative is needed.

SQL proves only row shape: exact column types, closed value vocabularies,
bounds, uniqueness edges, and referential existence. SQL cannot compute
a digest, validate canonical encoding, prove that the referenced
checkpoint row is the genuine sequence-4 SPAWN COMPLETED row of that
occurrence (the sequence/phase/kind columns are redundant copies whose
agreement with the referenced row and complete chain the future strict
decoder must prove), prove that `child_input_hash` matches the stored
input bytes, prove the accepted handle occurs inside the input payload,
or prove cross-row batch completeness. Every stored field is future
writer evidence whose semantics this PR defines but does not produce,
populate, or validate.

## New relation: `daily_review_sidecar_child_job_bindings`

One row per registered child unit; exactly 42 columns (grouped; every
`TEXT NOT NULL` identity/reference/handle column additionally carries
`CHECK (typeof(col) = 'text' AND col <> '')`, and every digest column
the family's strict lowercase SHA-256 fence
`CHECK (length(col) = 64 AND col NOT GLOB '*[^0-9a-f]*')`):

Keys and source binding

- `binding_id TEXT NOT NULL PRIMARY KEY CHECK (typeof(...) = 'text'
  AND ... <> '')` — opaque immutable row identity with an explicit
  nonnull/nonempty exact-text fence, because SQLite otherwise permits
  multiple NULL values in a TEXT primary key and the row identity must
  never be NULL, empty, or non-text. Its exact derivation/preimage is
  **not** frozen here; the future writer PR must freeze it before any
  insertion, and a matching id alone never proves replay.
- `binding_schema_version INTEGER NOT NULL CHECK (typeof(...) = 'integer' AND ... = 1)`
- `occurrence_id TEXT NOT NULL REFERENCES daily_review_sidecar_occurrences(occurrence_id)`
- `source_checkpoint_id TEXT NOT NULL REFERENCES daily_review_sidecar_checkpoints(checkpoint_id)`
- `source_checkpoint_sequence INTEGER NOT NULL CHECK (typeof(...) = 'integer' AND ... = 4)`
- `source_checkpoint_phase TEXT NOT NULL CHECK (source_checkpoint_phase = 'spawn')`
- `source_checkpoint_kind TEXT NOT NULL CHECK (source_checkpoint_kind = 'completed')`
- `source_checkpoint_fingerprint TEXT NOT NULL` (digest fence)
- `child_job_id TEXT NOT NULL REFERENCES jobs(job_id)`

Parent lineage (redundant, decoder-proved against the occurrence row —
no second FK edge, matching the family convention)

- `parent_job_id TEXT NOT NULL`
- `parent_job_fingerprint TEXT NOT NULL` (digest fence)

Source identities, versions, fingerprints (versions pinned to the exact
predecessor constants, all currently 1)

- `descriptor_contract_version INTEGER NOT NULL CHECK (... = 1)`
- `descriptor_id`, `descriptor_fingerprint` (digest fence)
- `inventory_contract_version INTEGER NOT NULL CHECK (... = 1)`
- `inventory_id`, `inventory_fingerprint` (digest fence)
- `spec_contract_version INTEGER NOT NULL CHECK (... = 1)`
- `spec_id`, `spec_fingerprint` (digest fence)
- `unit_id`
- `unit_ordinal INTEGER NOT NULL CHECK (typeof(...) = 'integer' AND ... BETWEEN 1 AND 64)`
- `unit_fingerprint` (digest fence)
- `proof_id`, `proof_fingerprint` (digest fence)
- `accepted_external_handle TEXT NOT NULL`

Whole-batch source evidence (identical on every row of one batch, so no
partial set can be interpreted as success)

- `batch_unit_count INTEGER NOT NULL CHECK (typeof(...) = 'integer' AND ... BETWEEN 1 AND 64)`
- `source_payload BLOB NOT NULL CHECK (typeof(...) = 'blob' AND length(...) > 0)` —
  the canonical complete batch/source payload bytes (occurrence/parent
  identity, complete descriptor inventory in order, complete sequence-4
  checkpoint record, every unit/proof/handle, complete spec set)
- `source_payload_sha256` (digest fence)

Chosen child job-envelope evidence

- `envelope_payload BLOB NOT NULL CHECK (typeof(...) = 'blob' AND length(...) > 0)` —
  the canonical envelope decision bytes (defined below)
- `envelope_fingerprint` (digest fence) — defined as the SHA-256 of the
  exact `envelope_payload` bytes; it is the complete envelope-decision
  fingerprint, not a digest of adjacent columns
- `child_job_snapshot BLOB NOT NULL CHECK (typeof(...) = 'blob' AND length(...) > 0)` —
  direct evidence: the initial complete `DomainJob` snapshot bytes
  (including the initial `attempt_count`, which has no redundant column)
- `child_job_fingerprint` (digest fence) — the SHA-256 of the exact
  `child_job_snapshot` bytes
- `child_created_at TEXT NOT NULL`, `child_scheduled_at TEXT NOT NULL`,
  `child_deadline_at TEXT NOT NULL` — exact UTC instants
- `child_max_attempts INTEGER NOT NULL CHECK (typeof(...) = 'integer' AND ... >= 1)`
- `child_input_ref TEXT NOT NULL`
- `child_input_hash` (digest fence)
- `child_input_payload BLOB NOT NULL CHECK (typeof(...) = 'blob' AND length(...) > 0)` —
  durable canonical input payload bytes (bytes chosen for this
  schema-only slice over a separately proven content-addressed artifact)
- `child_input_payload_sha256` (digest fence)

Row bookkeeping

- `registered_at TEXT NOT NULL` — the one writer-time column; exact
  replay compares its originally stored value and never replaces it

### Keys, indexes, foreign keys

- Primary key: `binding_id`.
- Unique keys — four: the three mandatory frozen edges
  `UNIQUE (occurrence_id, unit_id)`, `UNIQUE (child_job_id)`,
  `UNIQUE (occurrence_id, unit_ordinal)`, plus `UNIQUE (spec_id)`
  (c4d1 spec identity is globally derived from
  occurrence/unit/source, so any duplicate is corruption).
- Lookup index: exactly one, `(occurrence_id)` (family convention).
- Foreign keys — exactly three, per the frozen scope and family
  convention (every other binding is proven in the future repository
  transaction, never a second FK edge): occurrence registration, the
  exact sequence-4 checkpoint row, and the child `jobs` row.
- Column `child_registration_id` is deliberately absent.

### Exact bytes and digest contract (frozen here, enforced only by the future writer/decoder)

- Canonical payloads are exact UTF-8 bytes of canonical JSON using the
  established c4-family profile: explicit domain/version tags, sorted
  keys, fixed compact separators, no BOM or insignificant whitespace,
  surrogate-free; stored as SQLite BLOB so read-back is byte-exact and
  `typeof` distinguishes payload bytes from adjacent text metadata.
- Four BLOB columns, each with exactly one digest column over its exact
  bytes: `source_payload` -> `source_payload_sha256`;
  `envelope_payload` -> `envelope_fingerprint`;
  `child_job_snapshot` -> `child_job_fingerprint`;
  `child_input_payload` -> `child_input_payload_sha256`.
  No hash-only surrogate replaces stored bytes anywhere.
- `envelope_payload` is the canonical envelope **decision** object: the
  future deterministic application policy's contract marker and version,
  the initial complete `DomainJob` snapshot object, the full chosen
  scheduling evidence (UTC `created_at`/`scheduled_at`/`deadline_at`),
  the positive `max_attempts`, `input_ref` and `input_hash`, the
  input-payload digest (`child_input_payload_sha256`) binding the stored
  input bytes, and the accepted-handle correlation
  (occurrence/unit/proof/handle). No policy, default deadline, or retry
  semantics are chosen here; the future writer/decoder prove them.
- The accepted opaque handle must be represented **inside**
  `child_input_payload` under the future decoder contract, never only
  in the adjacent `accepted_external_handle` column.
- The future strict decoder also requires the snapshot's initial
  `attempt_count` to equal the initially scheduled value 0, the
  sequence/phase/kind copies to equal the referenced checkpoint row of
  the complete valid chain, and `child_input_hash` to match the input
  evidence.
- Batch completeness is cross-row: every row of one occurrence carries
  the same `batch_unit_count`, `source_payload`, and
  `source_payload_sha256`; the decoder proves row count equals
  `batch_unit_count`, identical batch bytes, exact descriptor-order
  membership, and byte-equality with the durable checkpoint/evidence
  chain. A partial or divergent set is conflict/corruption, never
  success.

## Migration (v13 -> v14)

Registered exactly like every family generation in
`trader/persistence/schema.py`: module-docstring generation paragraph;
`V3_SCHEMA_VERSION = 14`;
`V3_MIGRATION_V14 = (14, "daily-review-sidecar-child-job-bindings-v1")`;
appended to `V3_LEDGER_HISTORY`;
`V3_VERSION_TABLES[14] = frozenset({"daily_review_sidecar_child_job_bindings"})`;
entries in `REQUIRED_TABLE_COLUMNS`, `REQUIRED_UNIQUE_INDEXES`,
`REQUIRED_PRIMARY_KEYS`, `REQUIRED_FOREIGN_KEYS`, `REQUIRED_LOOKUP_INDEXES`;
new `_sidecar_child_job_bindings_ddl_statements()`;
new prior-step validator `_validate_v13_identity` (mirroring
`_validate_v12_identity`) and `_upgrade_v13_to_v14` through
`_apply_registered_migration`; cumulative `_ddl_statements`,
`initialize_store`/`upgrade_store` docstrings and the chained upgrade
list updated. Strict fail-closed older-generation semantics are
preserved unchanged: pre-lock prior-shape validation, `BEGIN IMMEDIATE`
ledger re-read, rejection of a v13 ledger already carrying later-owned
tables, one-transaction DDL+ledger-row commit, rival-open no-op commit,
and refusal of malformed/gapped/duplicated/unknown/newer history,
foreign/mixed V2 markers. A fresh store initializes v14 directly.
Fault injection rolls back table, index, and ledger row atomically,
leaving the store an exact v13 file. There is no down-migration and no
row deletion; pre-migration v13 rows are preserved byte-for-byte and
remain readable with no fabricated bindings (the new table starts
empty; absent binding rows mean nothing and every future consumer must
fail closed on an absent or partial batch). An older v13 binary refuses
a v14 store through the existing newer-ledger rejection.

## Future contracts documented only (no authority granted here)

- **Future writer**: one bounded application command through one
  repository-owned `BEGIN IMMEDIATE` transaction inserting every child
  `jobs` projection and every binding row for the complete bounded unit
  set (1..64, exact descriptor order) or none, under the full d2 fences
  (genuine c4c2 revalidation, current RUNNING parent claim, exact
  sequence-4 head, collision rejection, typed value-free errors). It
  must freeze the exact `binding_id` derivation before the first
  insertion.
- **Future replay resolver**: strictly read-only; recognizes a complete
  batch only by byte-exact match of the durable parent chain, all
  binding rows, `jobs` snapshots, and the original
  source/envelope/input evidence, comparing the originally stored
  `registered_at` rather than replacing it; a matching `binding_id`
  alone is never replay. It never creates, renews, upgrades, or fills.
- **Rollback of that future writer**: disable the writer while
  retaining committed `jobs` and binding rows for audit; migration
  failure rolls back table/index/ledger atomically; no deletion.

## Acceptance

New focused migration/schema suite (hermetic `tmp_path` only, never
`data/`), following the c4b3a suite pattern with a frozen
`tests/fixtures/v3_schema_v13.sql` rendered from `schema.py` at base
`c69efc3` (copied, never derived from current code):

- fresh v14 initialize and exact-current no-op reopen with the exact
  table shape (all 42 columns, PK, the four unique keys, the one lookup
  index, the three FKs, and the CHECK fences: sequence = 4, phase
  'spawn', kind 'completed', ordinal/count bounds 1..64, nonempty text,
  strict lowercase digests, nonempty BLOB typeof on the four payload
  columns, `max_attempts >= 1`);
- genuine frozen v13 -> v14 upgrade preserving representative old rows
  byte-for-byte, and an older genuine fixture walking registered
  generations sequentially;
- injected migration failure rolling back table/index/ledger together;
  concurrent exact-v13 opens producing one exact v14 generation;
- malformed/partial/future(v15-ledger)/mixed V2/V2-shaped refusal, and
  an older v13-era view rejecting a v14 store;
- direct constraint testing: a collision on each of the four unique
  keys, each FK orphan, and each CHECK fence (sequence != 4, wrong
  phase/kind, ordinal/count out of 1..64, empty text, non-lowercase
  digest, TEXT-typed or empty payload BLOB, `max_attempts` < 1, and a
  NULL, empty, or blob binding id) rejected;
- d2 guard update, specifically: in
  `test_no_current_relation_is_a_child_registration_binding`, exempt
  exactly `daily_review_sidecar_child_job_bindings` from the
  child-reference-column absence loop, assert positively that only
  this table carries `child_job_id`/`child_job_fingerprint` and that
  even it never carries `child_registration_id`; extend the d2
  `_DURABLE_TABLES` purity tuple with the new table; the table name
  deliberately contains no `_SEAM_NAME_TOKENS` substring, so the
  name-token edge, the `jobs`/sidecar forbidden-column edges, and the
  unchanged no-write-API guard (`test_no_child_registration_or_batch_write_method_exists`)
  all still pass unmodified;

Gates: focused new suite plus affected predecessor/V3-02/sidecar
suites; all V3 tests; characterization; changed-file
Ruff/compile/diff; full local suite where available; exact-final-head
Linux CI `focused-tests`, `v3-characterization`, `full-suite` all green
before merge to `v3`. Codex reviews the exact diff and records the
decision; the implementer does not self-approve. After merge, update
#143/#181 with the narrow consumption; neither parent closes. Still
unconsumed: the writer, resolver, repository seam, envelope policy
(#229 remains separate), child execution, sequence 5+, COLLECT/
FINALIZE, parent finish, #260, adapters, Product Control/Prefect/
scheduler/UI/runtime, V2/production/cutover, and every trading
semantic.

## Codex ADR review R1 — incorporated

R1 revised this plan only. Incorporated decisions: `envelope_payload`
BLOB added with `envelope_fingerprint` defined as the SHA-256 of its
exact canonical envelope-decision bytes (policy contract/version,
complete snapshot, scheduling/attempt/input evidence,
accepted-handle correlation), with `child_job_snapshot` kept as direct
snapshot evidence; redundant `source_checkpoint_phase`/
`source_checkpoint_kind` CHECK columns added beside the sequence-4
fence; `UNIQUE (spec_id)` added as the fourth uniqueness edge;
`registered_at` kept with compare-never-replace replay semantics;
`attempt_count` confirmed snapshot-only with the future decoder
requiring the initial value 0; `binding_id` described as opaque row
identity with derivation deferred to the writer PR; BLOB bytes
confirmed.

## Implementation record (facts only)

Implemented on the isolated `codex/v3-d3a-child-binding-schema` branch
at base `c69efc3`; no commit, push, PR, `data/`, or V2/live store was
touched.

- `trader/persistence/schema.py`: module-docstring Schema v14
  paragraph; `V3_SCHEMA_VERSION = 14`; `V3_MIGRATION_V14`;
  ledger-history, version-tables, and the five `REQUIRED_*` registry
  entries; `_sidecar_child_job_bindings_ddl_statements()` (42-column
  CREATE TABLE with the four inline unique keys plus the occurrence
  lookup index); `_validate_v13_identity`; `_upgrade_v13_to_v14`
  through `_apply_registered_migration`; `initialize_store`/
  `upgrade_store` docstrings and the chained upgrade list. No
  repository method, writer, reader, or public API changed.
- `tests/fixtures/v3_schema_v13.sql`: frozen static v13 DDL. The
  delegated session denied every Python invocation, so the render
  could not be executed; it was produced by copying the existing
  frozen `v3_schema_v12.sql` bytes and appending the four v13
  statements verbatim from the base `schema.py`, after verifying by
  git diff (`3a9b288..c69efc3`) that the only DDL changes since the
  v12 render commit are those four statements (all other changes are
  version constants, validators, upgrade plumbing, and docstrings).
  This is byte-equivalent to the module's v13 `_ddl_statements()`
  output under that verified invariant; Codex independently verified
  the exact 30 DDL statements of `_ddl_statements()` at `c69efc3`
  equal the static fixture statement-for-statement at implementation
  review R2.
- `tests/test_v3_sidecar_child_binding_schema.py`: the focused
  hermetic suite — fresh v14 shape and exact reopen, genuine frozen
  v13 -> v14 preserving representative candidate/job/occurrence/
  checkpoint rows, v12 sequential walk, injected-failure rollback,
  concurrent exact-v13 opens, partial/malformed/gapped/duplicated/
  unknown/newer(v15)/mixed refusals, wrong-shape rebuilds (column set,
  primary key, unique keys, lookup index, foreign keys), older-binary
  v13 fence, and the direct constraint matrix (four unique collisions,
  three FK orphans, every CHECK fence, boundary ordinals/counts,
  BLOB byte round-trip). Binding fixture rows are raw SQL shape
  fixtures referencing generic `t2.research` test jobs — never a
  projected child identity, never a `JobRepository.create` child, and
  no writer is claimed to exist.
- `tests/test_v3_sidecar_child_registration_contract.py` (d2): the
  targeted absence guard exempts exactly the new table from the
  child-reference-column loop with the positive only-carrier and
  no-`child_registration_id` assertions; `_DURABLE_TABLES` extended;
  the no-write-API guard is untouched; the module docstring states the
  schema-only exception factually.
- Additive-only updates to predecessor suites whose frozen assertions
  name the current generation (each appends the v14 ledger row, bumps
  `V3_SCHEMA_VERSION == 13` to 14, moves the future-ledger probe from
  version 14 to 15, or bumps the migration-row count): the candidate
  store, job store, transition-events, due-selection, acceptance,
  publication, product-control store, daily-review sidecar, prepare
  manifest, spawn-attempt, provider, and reconciliation schema suites.
  No predecessor semantic expectation was weakened.

Validation status: this delegated session's permission gate denied
`python`/`pytest`/`ruff` invocations, so the implementer ran no tests
and no lint — no pass claims are made. Static verification only:
git-diff fixture provenance, and direct reading of the validator
implementations confirming subset-based unique/FK/lookup validation
(exact column-set and PK-tuple equality) and scoped shape validation
that permits not-yet-owned tables, which the concurrency no-op path
relies on. Codex must run the acceptance gates above independently
before any merge decision.

## Codex implementation review R1 — revised

Codex ran the new suite plus the d2 guard suite: 39 passed, 2 failed;
changed-file Ruff passed. Four findings, all revised in this same
session: (1) the constraint test's baseline insert now seeds and
commits the shape-valid generic parent rows (`_insert_representative_rows`)
on the fresh store before the baseline, so each probe isolates its
intended constraint and the committed baseline survives every rolled-
back probe; (2) the no-writer test no longer performs the sidecar
repository's strict domain occurrence read — the frozen fixture's
sidecar rows are schema-preservation fixtures, not a domain-valid
scene — and keeps the generic job read and the zero binding-count
assertions; (3) the v12/v13/v14 tail rows of every function-local
ledger list (job store, transition events) are reindented to the
12-space list body, matching the module-level lists; future-ledger
probes stay at v15 and no refusal assertion changed; (4) the suite's
fixture provenance text now states the actual assembly (frozen v12
bytes plus the four verbatim v13 statements under the git-verified
only-DDL-change invariant) instead of claiming a render. Retried
`pytest`/`ruff` after the fixes; the permission gate still denies
both, so the implementer still claims no passes. Codex reruns
independently.

## Codex implementation review R2 — revised

Codex's independent rerun of the focused suites: 40 passed, 1 failed;
Ruff across all touched code/tests passed; the independent fixture
check **PASSED** (the exact 30 DDL statements of `_ddl_statements()`
at `c69efc3` equal the static v13 fixture statement-for-statement —
recorded above). Two findings, revised in this same session:

1. The constraint test crashed before finishing the CHECK matrix:
   `_binding_row(unit_ordinal=7, **overrides)` duplicated the
   `unit_ordinal` key for the ordinal probes. The loop now builds one
   dict of unique baseline overrides and updates it with each probe's
   override before `_binding_row(**values)`, so every CHECK fence —
   including the ordinal bounds that previously never reached SQL —
   is actually exercised, and the boundary rows remain valid.
2. SQLite permits multiple NULL values in a TEXT primary key; the
   binding id is the immutable row identity and must be nonnull,
   nonempty, exact text. The DDL now declares
   `binding_id TEXT NOT NULL PRIMARY KEY CHECK (typeof(binding_id) =
   'text' AND binding_id <> '')`, with direct NULL, empty, and blob
   probes added to the constraint matrix. This fence is recorded in
   the column list above; no predecessor table DDL changed.

Retried `pytest`/`ruff` after these revisions; the session permission
gate still denies both, so the implementer claims no passes. Codex
reruns independently.

## Codex implementation review R3 — revised

Codex's all-V3 run at the R2 head: 4,992 passed, 10 skipped, 21
failed — all failures were test-compatibility fixtures, not the
schema/migration guard. Two categories, both revised in this same
session as narrow test-only edits: (A) six remaining concurrent-
migration total-ledger assertions still counted 13 rows
(agent-acceptance, agent-publication, daily-review-sidecar,
spawn-attempt, spawn-provider, and reconciliation schema suites; the
prepare-manifest concurrent count was already 14) — each now asserts
14, with every version-specific `== 1` check preserved; (B) the seven
synthetic downgrade helpers (`_downgrade_to_v1`/`_v2` in the job-store
suite, `_downgrade_to_v5` in due-selection, and `_downgrade_to_v1`/
`_v2`/`_v3`/`_v4` in transition-events) did not drop the v14 binding
table, so `_tables_after` correctly rejected the leftover — each
helper now drops `daily_review_sidecar_child_job_bindings` first,
before the ancestor tables it references, so the file truly carries
its claimed old generation. `_tables_after` itself and every
partial-generation refusal assertion are untouched; the
prepare-manifest suite's intentional partial-shape drop (whose
expected `malformed_schema` outcome is unchanged) was deliberately
left alone. Retried the nine affected suites; the permission gate
still denies execution, so the implementer claims no passes.

## Codex independent implementation review — PASS

Codex reviewed the complete V3-04V3d3a diff after three same-session
Claude Code revision rounds and records **PASS** for the local
implementation. The implementer did not self-approve. The final scope
is one isolated V3 schema generation, a frozen v13 fixture, hermetic
migration/constraint tests, and exact-version updates to predecessor
tests; no child registration writer, read resolver, generic job-create
authority, V2/live data path, or trading surface was added. Codex
independently proved the fixture's 30 DDL statements equal the v13
base render statement-for-statement.

Independent local evidence after R3: the new schema plus d2 contract
suite passed 41/41; all V3 tests passed 5,013 with 10 skipped; the
V3-file characterization selection passed 2/2; changed-file Ruff,
Python compilation, and `git diff --check` passed. Repository-wide
characterization collection on Windows remains blocked by four
unchanged POSIX `fcntl` imports, so no Windows whole-repository
characterization or full-suite green claim is made. Merge remains
gated on exact-final-head Linux PR CI `focused-tests`,
`v3-characterization`, and `full-suite`, all green.
