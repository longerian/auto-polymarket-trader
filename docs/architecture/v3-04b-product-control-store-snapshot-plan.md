# V3-04B Product Control store snapshot adapter (read-only)

Status: Codex-owned implementation contract; published before any 04B
implementation begins

Date: 2026-09-16

Baseline: `1a039e4` (PR #241, the reviewed V3-04A head)

Branch: `codex/v3-04b-product-control-store-snapshot`; one PR targeting **v3 only**

Umbrella: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

## 1. Boundary and immutable contract

V3-04A defined the transport-neutral Product Control read contract and
deliberately shipped no store adapter: the existing isolated V3
repositories expose no one atomic cross-resource list snapshot. This PR
owns exactly that missing authority boundary. One new
`trader/application/product_control_store.py` module defines
`ProductControlStoreSnapshotAdapter` — the concrete read-only
implementation of the 04A `ProductControlReadPort` Protocol — publicly
exported from `trader.application`. The adapter turns one explicitly
supplied, already-open, already-validated isolated V3 `CandidateStore`
into the pinned `ProductControlSnapshot` values the 04A facade reads,
and nothing more.

Behavior change: **yes** — one additive isolated application adapter
plus its package export. Production behavior change: **no** — no
production module imports or composes it; production authority remains
V2 until V3-10.

The constructor accepts exactly three inputs and nothing else:

- the **exact explicitly supplied store**: `type(store) is
  CandidateStore`, opened and validated by its caller through
  `CandidateStore.open`; the adapter never accepts, reopens,
  initializes, or upgrades a source by caller-supplied path, never
  derives a path from an environment variable, default location, V2
  `Storage`, or `data/trader.db`, and opens only its own derived
  private read-only connection bound to that supplied store
  (section 3);
- **bounded retention**: an exact integer (bool rejected) defaulting to
  16 and valid only in 2..256 inclusive;
- an **injectable UTC clock**: the adapter's sole time source; it
  contains no ambient clock of its own.

The adapter is a read-only projection authority only. It mutates
nothing, migrates nothing, decides no overdue/lease/retry/eligibility
policy, computes no `required_action`, filters nothing, and grants no
Candidate, DomainJob, scheduling, approval, or capital capability.
Every 04A semantic — request/response/read/cursor shapes, orderings,
pagination, failure codes — is consumed exactly as published and never
redefined here.

## 2. Allowed implementation surface

- new `trader/application/product_control_store.py`;
- the additive export of the adapter (and its public envelope-schema
  constant) from the existing `trader/application/__init__.py`;
- minimal read-list additions to the isolated V3 repositories **only if
  strictly necessary** — preferred none — each read-only, additive, and
  behavior-preserving;
- focused hermetic tests `tests/test_v3_product_control_store.py` plus
  extensions of the existing isolated-package import-guard tests;
- this plan document now, plus — with the implementation PR that
  completes the phase — one V3-04B section in `v3-contracts.md` and
  one V3-04B phase row/status in the V3 implementation plan's PR
  sequence, because a completed phase must update the repository
  contract status; this documentation pass edits only this plan.

Standard library, `trader.application.product_control_read`, the pure
`trader.domain`/`trader.jobs`/`trader.agents.contracts` values, and the
isolated `trader.persistence` codecs/validators only. The 04A module
itself keeps its unchanged import prohibition (no `CandidateStore`, no
`sqlite3`); the package `__init__` may now transitively import
`trader.persistence` through this module, and no production module
imports the package. No V2 Storage/schema/migrations, dashboard,
operations, CLI, HTTP, Prefect, OpenClaw, or strategy/risk/execution
module is imported anywhere in this boundary.

## 3. Source binding and private connection

The adapter derives one canonical ordinary filesystem file — and only
that — from the supplied store's own validated path. Special,
URI-shaped, in-memory, empty, or non-file paths are rejected at
construction with fixed secret-safe text. On that path the adapter
opens its own private SQLite connection through a `mode=ro` URI and
applies `PRAGMA query_only = ON`, `PRAGMA foreign_keys = ON`,
`row_factory = sqlite3.Row`, and `check_same_thread = False`. The
supplied store's connection is probed once at construction to require
it currently open and is never used again — never from another thread.
The private connection, the cache, and the generation counter are
guarded by exactly one adapter-owned `threading.RLock`.

The adapter never initializes, upgrades, writes, checkpoints, or
vacuums: it cannot create a missing file and cannot migrate an older
one. The binding is established at construction (private read-only
open plus full current-identity proof) and re-proven as the first act
of every capture, with the same mapping at both sites: a source that is
no longer the bound file — closed, missing, unreadable, locked, or
replaced by a different file — fails closed as unavailability, while a
source that opens and reads but fails the current V3
application/schema/ledger proof fails closed as corruption.

## 4. Atomic current capture and isolation

`load(None)` performs one complete current capture under the lock:

1. open one deferred `BEGIN` read transaction on the private connection;
2. the first reads re-prove the source binding — current V3
   `application_id`, the exact `v3_schema_migrations` ledger, and the
   registered table shapes — which also pins the SQLite read snapshot
   every later read of this transaction observes;
3. `PRAGMA foreign_key_check` must return zero rows;
4. read every row of the authoritative tables in deterministic
   primary-key order with no policy or filter `WHERE` clauses:
   `v3_schema_migrations`, `candidates`, `candidate_events`, all
   `legacy_imports` rows — every row strictly checked for canonical
   audit/link consistency, while only rows linked to a present
   candidate anchor that candidate's imported origin — `jobs`,
   `job_transition_events`, `job_due_selections`,
   `agent_acceptance_receipts`, `agent_publication_intents`, and
   `agent_publication_commits`. Unknown future tables are not inputs —
   the authority set is exactly the registered tables of the current
   generation, and a newer ledger fences this binary closed as
   corruption;
5. strictly reconstruct every value through the existing
   repository/domain codecs and validators — never a copied or second
   decoder: every `Candidate` plus its complete lineage proof (event
   ordering, adjacency, head equals projection, native/imported origin
   evidence); every `DomainJob` plus its full transition chain and
   head; every due selection plus its exact event/outcome binding;
   every acceptance receipt with fingerprint and derived-id
   revalidation; every publication intent/commit with exact
   PREPARED/COMMITTED pairing; and every publication's receipt id plus
   semantic-fingerprint link;
6. only after every validation passes, build one
   `ProductControlSnapshot` whose tuples carry the reconstructed
   values in ID order (candidate, job, receipt, publication ids); all
   display filtering and ordering remain 04A facade responsibilities;
7. COMMIT the read transaction on success; ROLLBACK on any failure.

Because every row is read inside the one pinned read transaction,
concurrent writer commits on other connections can interleave between
captures but never inside one: no snapshot can mix pre-commit and
post-commit resource states. `query_only` makes an accidental write
impossible. No SQL predicate may hide a malformed row from capture —
corruption is surfaced, never filtered away (L-012) — and the adapter
duplicates no policy or required-action logic anywhere.

## 5. Deterministic snapshot identity

The canonical source envelope is schema-tagged
`v3.product-control.store-snapshot.v1` and hashes the exact
transaction-scoped authoritative row values in fixed
table/column/row order (canonical JSON: sorted keys, compact
separators, `ensure_ascii=False`, UTF-8). The digest is identity only,
never a second decoder: full strict reconstruction always runs, and no
row is ever trusted because it hashed.

Unchanged truth — a freshly captured digest equal to the current cached
digest — returns the exact same cached snapshot object: the clock is
not called, no capacity is consumed, and nothing is appended or
evicted. Changed truth calls the injected clock exactly once, requires
an exact UTC-aware `datetime` return (naive, non-UTC, mistyped, or
raising clocks are corruption), increments the adapter-local
generation, and mints the snapshot id `pcv1-<lowercase SHA-256>` over
the canonical JSON of exactly `{schema, source_digest, captured_at,
generation}` — 69 bounded printable characters within the 04A snapshot
id contract. Digest comparison is against the current (most recently
captured) digest only, never an older retained snapshot: truth that
returns to a previous value still mints a fresh snapshot with a fresh
capture time and generation.

## 6. Bounded retained-snapshot cache

Retention is an in-memory FIFO of the most recently minted snapshots,
bounded by the constructor's 2..256 (default 16) value. Only
changed-truth captures append; when capacity is exceeded the oldest
retained snapshot is evicted. A pinned read — `load(exact_id)` hitting
a retained entry — does not refresh, reorder, or extend that entry.
There is no durable cache: no table, no file, and no snapshot
persistence anywhere in this boundary.

`load(exact_id)` is cache-only: it returns the exact retained object or
`None` — never a SQLite reread, never a reconstruction, never a
fallback to current truth, and never a different snapshot object for
the requested id (that would be 04A corruption, not rebinding).
Eviction, adapter restart, and a new adapter therefore make old ids
unavailable: a fresh adapter first receiving an old pinned id answers
`None` from its empty cache without touching SQLite at all — it does
not reconstruct anything while answering that miss — and only a later
`load(None)` may independently mint a new id, which equals an old one
only when the entire documented envelope — schema, source digest,
`captured_at`, and generation — is identical, as a fixed injected
clock can prove deterministically in tests.

`close()` is idempotent: it closes only the private connection (never
the supplied store's), clears the cache, and makes every later load —
current or pinned — raise source unavailability. The adapter is also a
context manager.

## 7. Error mapping and secrecy

- `ProductControlSourceCorrupt` (the fixed 04A text, reused exactly):
  invalid application/schema/ledger identity, a newer-generation
  ledger, a dirty `foreign_key_check`, malformed canonical payloads,
  candidate lineage/ordering/adjacency/head/origin failures, job
  chain/head failures, due-selection event/outcome binding failures,
  publication PREPARED/COMMITTED pairing failures,
  publication/receipt id-plus-fingerprint link failures, an invalid
  clock return, and any `ProductControlSnapshot` invariant rejection.
- `ProductControlSourceUnavailable`: SQLite open/read/transaction/lock/
  I/O failures, a closed supplied store, a closed adapter, and a
  missing or replaced source file.
- `None` exactly when an exact requested snapshot id is not retained;
  04A maps that to `SNAPSHOT_UNAVAILABLE`.

Every public failure carries only the fixed secret-safe text, raised
with no active exception context: the adapter fully handles each
value-bearing decoder, codec, or SQLite exception inside its handler,
exits the handler, and only then raises the fixed `ProductControl`
exception — so both `__cause__` and `__context__` are actually absent
from the raised object. `raise ... from None` alone is not the
discipline: it suppresses rendering but still leaves `__context__` set.
No value, path, id, key, token, nonce, ref, hash, payload, or raw
SQLite text can reach any traceback or log rendering, exactly like the
V3-02C2 decoder discipline, and the tests assert both `__cause__` and
`__context__` are `None` on every raised failure.

## 8. Compatibility and rollback

Additive only. No schema or V2 migration — the isolated ledger stays at
its current generation and this boundary never writes a ledger row. No
04A request/response/read/cursor/facade change. No repository or domain
behavior change; any repository addition is strictly read-only,
additive, and isolated. No production composition, wiring, or
observation. The only touched existing files are the
`trader/application` package export and, if strictly necessary, minimal
isolated repository read capabilities plus import-guard test
extensions. Rollback is code revert plus deletion of the new
module/tests/export; no data or schema state exists to roll back.

## 9. Acceptance matrix

1. Constructor strictness: exact `CandidateStore` type, closed-store
   and special/in-memory path rejection, retention bounds (1, 257,
   bool, non-int rejected; 2 and 256 accepted, default 16), and clock
   injection — all hermetic `tmp_path` stores, explicit store only,
   with live-V2/symlink refusal preserved and no default path or env
   fallback anywhere.
2. Read-only proof: the private connection is `query_only` over a
   `mode=ro` URI and rejects mutation attempts; captures on an
   otherwise quiescent temp store cause no adapter-attributable
   logical mutation — identical rows, schema shapes, ledger rows, and
   data facts before and after — and no initialization or migration is
   ever performed. File-byte identity is explicitly not the proof:
   journaling/WAL/header metadata and concurrent writers can change
   bytes without any adapter write.
3. All four resource values populate the snapshot from a representative
   store: candidates (native and imported-origin with legacy links),
   jobs with transition chains and due selections, receipts, and both
   PREPARED and COMMITTED publications.
4. Candidate action parity: facade reads over the real adapter yield
   exactly `project_candidate_required_action` for every state — no
   second action table exists in this boundary.
5. Deterministic identity: unchanged truth returns the exact same
   object (`is`), with the clock uncalled and capacity unconsumed;
   changed truth mints the documented `pcv1-` id over the canonical
   envelope, and a fixed clock reproduces ids deterministically.
6. Atomicity: writer commits concurrent with captures never produce a
   mixed-resource snapshot; each capture is internally consistent.
7. Exact retained replay: `load(exact_id)` of a retained id returns the
   exact same object carrying that exact id.
8. FIFO eviction: capacity-bound retention evicts the oldest snapshot,
   pinned reads do not refresh, and an evicted id returns `None`.
9. Restart/cache miss: a fresh adapter first receives an old pinned id
   and returns `None` without touching SQLite; only a subsequent
   `load(None)` independently mints a fresh id, equal to an old one
   only when the entire documented envelope is identical.
10. No SQL filtering hides malformed rows: a corrupted row that a
    policy `WHERE` clause would exclude still fails the capture closed.
11. Identity/ledger/foreign-key fencing: wrong application id, a
    gapped/duplicated/unknown/newer ledger, a dirty
    `foreign_key_check`, and any malformed or missing required
    registered table, shape, key, or foreign key fail closed as
    corruption. Unknown extra tables beyond the registered generation
    are ignored — they are never Product Control inputs — as long as
    the application id, the current exact ledger, and the required
    registered table shapes remain valid, exactly as section 4 fixes.
12. Candidate lineage corruption (event gaps, broken adjacency, head
    drift, missing imported-origin proof) fails closed as corruption.
13. Job chain/head corruption (sequence gaps, adjacency breaks,
    projection drift) fails closed as corruption.
14. Due-selection link corruption (outcome/event mismatch, dangling
    event reference) fails closed as corruption.
15. Publication reconstruction over all intent/commit rows: every
    intent row decodes strictly; each intent's at-most-one commit row
    decodes strictly and is bound to it by foreign key with the exact
    publication binding; every commit row has exactly one intent;
    intent-only derives PREPARED and intent-plus-valid-commit derives
    COMMITTED (state is derived from commit existence, never stored
    beside it); orphan commits, dangling references, mismatched
    bindings, canonical corruption, and receipt id/fingerprint
    mismatch or an absent receipt fail closed as corruption.
16. Typed secret-safe failures: fixed public text with no
    `__cause__`/`__context__` and no value, path, id, key, token,
    nonce, ref, hash, payload, or raw SQLite text in any rendering.
17. Multi-thread safety: concurrent current and pinned loads serialize
    under the one adapter lock; the supplied store's connection is
    never used cross-thread.
18. `close()`: idempotent, closes only the private connection (the
    supplied store remains usable), clears the cache, makes later loads
    source-unavailable, and works as a context manager.
19. Production isolation and no-migration guards (AST allowlist plus a
    clean-interpreter probe): no forbidden layers, no production
    importer, no live-database contact, no ledger/schema write.
20. Regressions: the focused 04A suite, the V3 boundary/import-guard
    tests, the V3 characterization suite, and the full pytest suite on
    the exact head.

## 10. Out of scope

No production composition root, transport, HTTP/Web UI, CLI, or
OpenClaw surface; no mutation, command, authorization, audit plane,
scheduler, Prefect, policy, risk, approval, or trading authority; no
publication or recovery filesystem access; no schema migration; no
durable snapshot persistence or cross-process snapshot sharing; and no
V2 database read or write of any kind. System status, runtime health,
recent failures, performance, and daily-report reads, the candidate
explanation read, and the northbound transports of #143 remain later,
separately contracted 04 slices.

## 11. Implementation and review gate

This contract is published and agreed before implementation: V3-04B
code must not begin until this document is the accepted normative base,
and any deviation requires a Codex-recorded contract amendment first.

Claude Code performs every file/code edit under this contract; Codex
reviews the exact-head diff and validation evidence and returns
concrete findings until it records PASS. Required local validation on
the exact head: changed-file Ruff; the focused 04A and 04B suites; the
V3 boundary/import-guard tests; the V3 characterization suite; and the
full pytest suite (Windows-local runs exclude the four known Unix-only
fcntl collection blockers). The PR targets only `v3` and merges only
after Codex review PASS, the required local validation, and the
required Linux CI checks (`focused-tests`, `v3-characterization`,
`full-suite`) are green.
