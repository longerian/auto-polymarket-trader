# V3-04V3c1 durable PREPARE manifest foundation

Status: **Frozen — Codex-approved implementation contract / ADR**

Date: 2026-09-29

Baseline: `f081ac986d3ae01f5ad80575f52766221e72ba6f` (origin/v3; PR #340
merged with all required self-hosted checks green)

Branch: `codex/v3-04v3c1-prepare-manifest`; one PR targeting **v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident context: #142, #226, #255, #260, and #322. Issue #260 remains a
later out-of-band completeness authority. Issue #229 remains later
fairness/capacity evidence only.

Plan-only scope note: this document is the sole deliverable of the present
planning phase. It changes no code, test, config, schema, prompt, cron,
database, runtime, or documentation file other than itself; the planning
commit contains exactly this ADR and no implementation, code, test,
config, schema, or runtime change. Every section below is written to be
normative and implementation-ready for the one later implementation PR.

Codex review amendment R1 (2026-09-29, exact-head adversarial review of
the first implementation): the acceptance fence list of §8.1 step 4 is
clarified to carry one more **fail-closed consistency fence with no new
authority**. The acceptance transaction samples exactly one
store-observed `recorded_at = datetime.now(UTC)` inside the already
required locked path before the insert, a new acceptance additionally
requires `command.occurred_at <= recorded_at` — a command whose event
time is in the future relative to the store's own commit clock rejects
with typed `SidecarPrepareManifestRejection` before any row is written,
and the sampled value is the exact `recorded_at` stored in the row.
Without this fence, a future `occurred_at` that still satisfies every
scheduled/lease/deadline/intent fence could commit a row that the §8.3
read contract immediately classifies as corruption
(`recorded_at < accepted_at`), leaving an accepted-but-unreadable row.
Correspondingly, the public `SidecarPrepareManifestRecord` value and
the strict row codec enforce the same stable invariant
(`recorded_at >= accepted_at`), so direct invalid record construction
and corrupted rows fail closed. Equality (`occurred_at ==
recorded_at`) remains acceptable. This is a consistency fence only: it
grants no new authority and changes no replay rule, uniqueness rule,
derived identity, schema shape, or boundary ownership; every other
decision in this document is preserved unchanged.

## 1. Decision and sole authority boundary

V3-04V3c1 owns exactly one new authority boundary:

> The existing private `DailyReviewSidecarRepository` — the already
> reviewed V3-04V1 persistence authority — expands its exact public
> surface with `accept_prepare_manifest(command)` and
> `get_prepare_manifest(occurrence_id)`. Accept persists exactly one
> immutable, content-addressed daily-review PREPARE manifest fact, bound
> to one already registered sidecar occurrence, its immutable parent
> `JobIdentity`/fingerprint, and the exact persisted sequence-1
> **PREPARE INTENT** checkpoint. Read strictly reconstructs that one fact.

The stored manifest is the current phase's **effect-output registration**:
the durable record of what the (future) deterministic PREPARE producer
planned — ordered source-bound inputs, one content-addressed work plan,
ordered work items, tasks, route and blind-packet bindings, and ordered
expected outputs — accepted under current running ownership.

It is explicitly **not**:

- **effect proof**: nothing about the manifest proves any prepare work
  executed, any output content exists, or any blind packet was consumed;
- **PREPARE COMPLETED**: the manifest is not, carries, and authorizes no
  checkpoint; sequence 2 is not appended, inferred, or made eligible by
  this slice;
- a decision boundary: this slice MUST NOT append any checkpoint and
  MUST NOT make any SPAWN, Agent, backend/route, IO, filesystem,
  runtime, scheduler, delivery, Product Control, or trading decision.

Behavior change: **yes (isolated V3 durable PREPARE manifest capability
only)**. Production behavior change: **no**. V2 remains production
authority until V3-10.

## 2. Feasibility ruling and predecessor context

V3-04V3b2a section 2.1 audited why PREPARE effect proof was blocked: "The
repository has no V3 durable prepare-plan/blind-packet manifest whose
canonical identity is bound to the sidecar occurrence, exact PREPARE
INTENT, operation key, ordered expected outputs, and accepted bytes."
That missing durable fact is the prerequisite it named for any later
prepare proof/completion slice.

V3-04V3c1 delivers exactly that foundation and nothing above it:

1. the strict immutable value contract for the manifest content;
2. the closed, versioned producer contract that may register one;
3. the durable, content-addressed, lineage-bound persistence of exactly
   one accepted manifest per occurrence; and
4. schema generation 10 in the isolated V3 store.

The deterministic PREPARE producer itself — the adapter that discovers
candidate work, assembles inputs, and renders the work plan — is **not
implemented in this slice**. Nothing in V3-04V3c1 computes, derives, or
vouches for manifest content: the repository validates and registers
producer-supplied content, and the producer contract stays closed so no
unreviewed producer shape can register facts. This mirrors the V3-04V3b1
and V3-04V3b2a/b2b discipline of building one seam at a time.

## 3. Existing authorities reused, never replaced

- **V3-04V1** remains the sole durable sidecar occurrence/checkpoint
  truth and the sole checkpoint append authority. The manifest binds the
  exact sequence-1 PREPARE INTENT record; it never creates, mutates, or
  appends checkpoint or occurrence rows.
- `DailyReviewSidecarRepository` remains the one persistence authority:
  the new methods join `register`/`get`/`get_by_job_id`/
  `append_checkpoint` on the same private-capability repository
  constructed only through `CandidateStore.sidecar_repository()`. There
  is **no second repository**, no wrapper store, and no duplicate
  occurrence truth. The new methods reuse the repository's canonical
  occurrence, job, event-chain, and checkpoint decoders and its
  one-transaction lineage validation.
- **V3-04V3a** remains the sole continuation projector; accepting a
  manifest is not a projection and does not change any prefix
  interpretation.
- **V3-04V3b1** remains the sole INTENT issuance authority; this slice
  mints no keys and appends no INTENT.
- **V3-04V3b2a/b2b** remain the sole COLLECT proof/completion
  authorities and are untouched.
- **V3-04V2a/V2b** own routing. The manifest carries route identity as
  an opaque content-addressed `(route_id, route_fingerprint)` pair. This
  slice imports no `trader.agents` module, performs no route resolution,
  activation, or profile check, and treats the fingerprint as
  producer-supplied content addressing only.

## 4. Closed, versioned producer contract

The supported producer contract is frozen at:

```text
DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT = "daily_review.dual_judge.prepare"
DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION = 1
```

- Only this exact contract string and this exact version may construct or
  register a manifest. An unknown contract identifier, an unknown or
  future version (including `0`, `2`, negatives, and `bool`), a raw
  string where the version integer belongs, or any coercion path rejects
  with fixed secret-safe text.
- The pair is a wire/store value frozen at schema version 1. Changing
  either requires a new manifest schema version, a new schema generation,
  and a separately reviewed ADR; this slice implements no forward or
  versioned-multi acceptance, no "latest" resolution, and no tolerance
  for unknown future contracts.
- The future deterministic producer adapter is a separately reviewed
  prerequisite slice (section 15); it will be the only reviewed caller
  entitled to build these values, and it does not exist yet. Until then
  only hermetic tests construct manifests.

## 5. Pure domain contract

Final Python names may vary only for ordinary repository naming
consistency; wire/store values and semantics may not. The value half
lives in one pure module under `trader/jobs/`
(`daily_review_sidecar_prepare.py`) and is exported from `trader.jobs`;
the canonical codec lives under `trader/persistence/`
(`sidecar_prepare_manifest.py`), mirroring the V3-04V1 split.

```text
DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION = 1

SidecarPrepareInputRef
  input_id / ref / sha256

SidecarPrepareWorkPlanRef
  plan_id / ref / sha256

SidecarPrepareRouteRef
  route_id / route_fingerprint

SidecarPrepareBlindPacketRef
  blind_packet_id / sha256

SidecarPrepareOutputExpectation
  output_id
  output_contract
  output_schema_sha256

SidecarPrepareTask
  task_id
  task_spec_sha256
  route: SidecarPrepareRouteRef
  blind_packet: SidecarPrepareBlindPacketRef
  outputs: ordered non-empty tuple[SidecarPrepareOutputExpectation, ...]

SidecarPrepareWorkItem
  work_item_id
  semantic_sha256
  tasks: ordered non-empty tuple[SidecarPrepareTask, ...]

DailyReviewSidecarPrepareManifest
  manifest_schema_version
  producer_contract / producer_contract_version
  occurrence_id
  parent_job_identity: exact JobIdentity
  parent_job_fingerprint
  intent_checkpoint_id / intent_fingerprint
  intent_operation_key / intent_idempotency_key
  intent_evidence: exact ordered non-empty tuple[SidecarEvidenceRef, ...]
  inputs: exact ordered non-empty tuple[SidecarPrepareInputRef, ...]
  work_plan: SidecarPrepareWorkPlanRef
  work_items: exact ordered tuple[SidecarPrepareWorkItem, ...]  # may be ()
  manifest_fingerprint
  manifest_id

AcceptSidecarPrepareManifestCommand
  occurrence_id: bounded non-empty exact str
  expected_attempt_count: exact positive int
  occurred_at: exact UTC-aware datetime
  claim_token: bounded non-empty exact str, repr=False
  manifest: exact DailyReviewSidecarPrepareManifest

SidecarPrepareManifestRecord
  manifest: exact DailyReviewSidecarPrepareManifest
  authorized_attempt_count: exact positive int
  accepted_at: exact UTC datetime        # the command's occurred_at
  recorded_at: exact UTC datetime        # store-observed commit time
```

All values are frozen/slotted/hashable, strict, and non-coercing:

- exact classes only, including every nested ref/expectation/task/item;
  subclasses, duck types, mappings, and tuples-as-records reject;
- exact built-in `str`/`int`/`tuple`; `bool`, lists, and scalar
  subclasses reject; enums are absent here because the closed vocabularies
  are the frozen constants above;
- identifiers and refs are bounded non-blank text (the existing
  `SIDECAR_IDENTIFIER_MAX_LENGTH` discipline); every digest/fingerprint
  is exactly 64 lowercase hex digits;
- times require the exact UTC `datetime` shape used by the sibling
  contracts; `intent_evidence` reuses the existing `SidecarEvidenceRef`;
- the command's `occurrence_id` must equal `manifest.occurrence_id`, and
  the manifest's parent binding must be internally consistent
  (`parent_job_identity.subject_id == occurrence_id`);
- `claim_token` is `repr=False` and is never persisted, fingerprinted,
  logged, or exposed by any read value or error;
- rejections use fixed secret-safe text with value-bearing exception
  chains suppressed, exactly like the V3-04V1 domain contracts.

The manifest value is strict **data**, not a capability: direct
construction is legal (the producer must be able to build one) but
content-addressing is enforced structurally — `__post_init__` recomputes
`manifest_fingerprint` and `manifest_id` from the semantic fields and
rejects any mismatch, so a forged identity/fingerprint pair cannot
construct. The repository transaction remains the sole acceptance
authority; no private mint capability is needed or added.

## 6. Manifest semantics, uniqueness, and the empty work set

The manifest must directly and unambiguously cover, with no free-text
escape hatch:

1. **ordered non-empty input references with digests** — the source-bound
   input set the PREPARE result was computed from (`inputs`);
2. **one content-addressed work-plan reference/digest** (`work_plan`);
3. **ordered work items**, each with its identity and full semantic
   digest (`work_items[].work_item_id` / `semantic_sha256`);
4. **ordered tasks** within each work item, each with its identity, full
   task-spec digest, content-addressed route identity/digest, blind-packet
   identity/digest, and ordered output expectations;
5. **ordered output expectations** that identify the future output and
   bind an expected output contract plus that contract's schema digest.

An output expectation deliberately has **no output-content digest field**:
the future output does not exist at PREPARE time, so a "digest" of it is
structurally unrepresentable, not merely discouraged. This is the exact
ruling that keeps expectations honest (decision text: "not a nonexistent
future output-content digest").

### 6.1 Identity namespaces and uniqueness rules

| Namespace | Rule |
|---|---|
| `inputs[].input_id` | unique within `inputs` |
| `inputs[].ref` | unique within `inputs`; duplicates reject even when byte-identical |
| `work_plan` | exactly one; `plan_id` is derived from `work_plan.sha256` |
| `work_items[].work_item_id` | unique within `work_items` |
| `tasks[].task_id` | unique across the **entire** manifest (global task namespace) |
| `tasks[].task_spec_sha256` | unique across the entire manifest; equal task-spec digests are duplicate work |
| `tasks[].route` | `route_id` is derived from `route_fingerprint`; the same route may serve multiple tasks; an id/fingerprint inconsistency rejects |
| `tasks[].blind_packet` | `blind_packet_id` is derived from `blind_packet_sha256`; unique per task across the entire manifest |
| `outputs[].output_id` | unique across the **entire** manifest |
| `(output_contract, output_schema_sha256)` | consistency pair: one contract name never appears with two different schema digests; multiple outputs may share a contract |
| manifest | exactly one fact per occurrence and per bound intent (schema-enforced, section 9) |

Derived identities (`plan_id`, `route_id`, `blind_packet_id`) use their
own domain separators and opaque prefixes (section 7), so an id can never
alias another content's digest. Producer-assigned identities
(`input_id`, `work_item_id`, `task_id`, `output_id`) are bounded opaque
text validated only for shape and namespace uniqueness — their content
truth is the digests beside them.

### 6.2 The empty work set is legitimate

An ordered **empty** `work_items` tuple is a valid manifest and
represents the deterministic **zero-ready/no-work PREPARE result**. It
still requires:

- non-empty ordered input references, and
- the one content-addressed work-plan reference/digest,

so the empty result remains source-bound and content-addressed — an
auditable "prepare ran over exactly these inputs and this plan, and found
no ready work" fact, not an unanchored `[]`. It carries zero tasks, zero
blind packets, and zero output expectations by construction.

The empty work set does **not** prove source-set sufficiency, does not
establish any semantic GREEN/health claim, and does not resolve or
consume issue #260 in any direction (an under-discovering producer would
also emit an empty set; detecting that is future reconciliation work).

## 7. Deterministic fingerprints and manifest identity

Domain separators follow the V3-04V1 codec pattern:

```text
SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA =
    "v3.daily-review-sidecar.prepare-manifest.semantic.v1"
SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA =
    "v3.daily-review-sidecar.prepare-manifest.identity.v1"
SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA =
    "v3.daily-review-sidecar.prepare-manifest.work-plan-identity.v1"
SIDECAR_PREPARE_ROUTE_ID_SCHEMA =
    "v3.daily-review-sidecar.prepare-manifest.route-identity.v1"
SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA =
    "v3.daily-review-sidecar.prepare-manifest.blind-packet-identity.v1"

SIDECAR_PREPARE_MANIFEST_ID_PREFIX  = "drspm_"
SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX = "drspmw_"
SIDECAR_PREPARE_ROUTE_ID_PREFIX     = "drspmr_"
SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX = "drspmp_"
```

The **canonical payload** is `canonical_json` (sorted keys, compact
separators, `ensure_ascii=False`, explicit arrays preserving tuple order)
of a `$schema`-tagged object covering the manifest schema version, the
producer contract/version, `occurrence_id`, the complete parent
`JobIdentity` fields plus `parent_job_fingerprint`, the complete intent
binding (`intent_checkpoint_id`, `intent_fingerprint`,
`intent_operation_key`, `intent_idempotency_key`, the ordered intent
evidence), the ordered inputs, the work-plan binding, and every ordered
work item/task/route/blind-packet/output field. The stored `payload_json`
column is exactly this canonical text, and:

```text
manifest_fingerprint = sha256_hex(payload_json)
manifest_id = "drspm_" + sha256_hex(canonical_json({
    "$schema": SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA,
    "intent_checkpoint_id": <exact sequence-1 intent id>,
    "manifest_fingerprint": <manifest_fingerprint>,
}))
```

The manifest id therefore uses a separate domain separator over the
intent checkpoint id plus the manifest fingerprint, exactly as frozen.
Delimiter concatenation, `repr`, ambient clocks, environment, config,
filesystem metadata, and caller mapping order are forbidden everywhere.

**Reordering is semantic.** Input order, work-item order, task order, and
output-expectation order all participate in the payload; any reordering
changes the fingerprint and is a different manifest.

**Ownership and time are excluded.** The fingerprint deliberately
excludes `authorized_attempt_count`, `accepted_at`, `recorded_at`, and
the claim token, so the identical manifest accepted by a replacement
owner after reclaim remains byte/semantically identical and replays
(section 8.2). This is a deliberate divergence from the checkpoint
fingerprint (which binds write-time authorization facts) and is required
by the frozen replay rule.

## 8. Repository contract: accept, replay, read

### 8.1 Accept transaction

`accept_prepare_manifest(command)` opens one `BEGIN IMMEDIATE`
transaction and, in that same transaction, strictly reloads and validates
the occurrence registration, the complete parent `DomainJob` projection
and transition chain, and the complete checkpoint chain — reusing the
existing V3-04V1 decoders and lineage proofs, never a second decoder.
Then, in order:

1. **Replay first**: look up an existing manifest row for
   `command.occurrence_id` before any ownership or prefix requirement
   (section 8.2).
2. **Exact intent binding**: the manifest must equal durable truth on
   `parent_job_identity`, `parent_job_fingerprint` (the stored
   registration fingerprint), `intent_checkpoint_id`,
   `intent_fingerprint`, `intent_operation_key`,
   `intent_idempotency_key`, and the ordered intent evidence of the
   stored sequence-1 record. Any drift is a typed conflict/rejection,
   never an adoption.
3. **Exact current prefix**: the checkpoint chain must be exactly the
   one-row sequence-1 PREPARE INTENT prefix. An empty chain (no intent)
   rejects; a chain of two or more rows rejects — **no late
   repair/backfill once the chain has advanced**.
4. **Current ownership**: the parent job must be currently `RUNNING`
   with the command's exact current positive attempt count and exact
   current claim token, `scheduled_at <= occurred_at < lease_until`, and
   `occurred_at < deadline_at`. Equality at lease expiry or at the
   deadline rejects. `occurred_at >= intent.occurred_at` — the
   acceptance cannot predate the intent it binds. A parent already
   `RUNNING` on its final authorized attempt
   (`attempt_count == max_attempts`) remains valid acceptance authority,
   exactly as V3-04V1 amendment R1(c) fenced attempt *consumption*.
5. **Insert and commit** exactly one immutable row (canonical payload
   plus redundant lineage columns, section 9) and return the record only
   after commit. Lock, decode, write, or commit failure returns no
   record; best-effort rollback never replaces the primary fixed-text
   failure.

The repository records facts. It never decides whether the prepare work
was correct, whether to spawn, retry, append, complete, finalize, or
deliver, and it never calls an Agent, backend, runtime, or IO surface.

### 8.2 Replay rules

- At most **one manifest fact exists per occurrence** and therefore per
  bound intent; there is no API that could create a second.
- An existing row is strictly decoded (full lineage revalidation,
  section 8.3) before any ownership/prefix check.
- **Byte/semantic-identical replay** — the incoming manifest
  reconstructs the stored `manifest_fingerprint` and `manifest_id` and
  names the same occurrence — returns the **original record**, including
  its original `accepted_at`/`authorized_attempt_count`, **even after
  reclaim or checkpoint-chain advancement**. No current lease, attempt,
  or prefix is required: replay grants no new write or side effect.
- **Any changed manifest semantics** under the same occurrence/intent is
  a typed `SidecarPrepareManifestConflict`. Nothing is adopted,
  overwritten, quarantined, or repaired.

### 8.3 Read contract

`get_prepare_manifest(occurrence_id)` uses one strict read transaction
and returns the record, or `None` **only when no row exists**. A present
row must fully revalidate:

- the occurrence registration, complete parent job/event chain, and
  immutable parent fingerprint (existing V3-04V1 proofs);
- the exact sequence-1 PREPARE INTENT checkpoint and every manifest
  intent binding against it;
- the canonical payload: strict JSON parse with duplicate-key and
  exact-key-set rejection at every level, and re-encoding equality with
  the stored text;
- the recomputed `manifest_fingerprint`, `manifest_id`, and every
  derived `plan_id`/`route_id`/`blind_packet_id`;
- every redundant column against its payload-derived value
  (`parent_job_id`, `parent_job_fingerprint`, `intent_checkpoint_id`,
  `intent_fingerprint`, `intent_operation_key`, `intent_idempotency_key`,
  `work_plan_id`, `work_plan_sha256`, `manifest_fingerprint`, and the
  `input_count`/`work_item_count`/`task_count`/
  `output_expectation_count` counters);
- the closed producer contract/version and schema version; and
- the uniqueness and consistency rules of section 6.1.

Present-but-invalid data raises typed fixed-text corruption. It never
becomes absence, `None`, a partial value, a normalization, or a repair.

### 8.4 Typed error names

Stable names, added to `trader/persistence/errors.py` alongside the
existing sidecar taxonomy:

```text
SidecarPrepareManifestRejection    # request/prefix/ownership/time outside
                                   # the acceptance contract; nothing written
SidecarPrepareManifestConflict     # same occurrence/intent with changed
                                   # manifest semantics; nothing adopted
SidecarPrepareManifestCorruption   # a persisted row, payload, redundant
                                   # column, or lineage binding does not
                                   # reconstruct canonically
SidecarStoreError                  # reused unchanged: unknown commit/read
                                   # outcome; resolve only by exact replay
                                   # or read
```

All four categories are distinct fail-closed outcomes (L-012/L-013
discipline). Every fixed message and public `repr` is secret-safe: no
claim token, ref, digest, payload, path, SQLite text, or source exception
text is ever echoed.

## 9. Schema generation 10 and migration evidence

A migration is **proven necessary**: no current table stores an immutable
prepare manifest fact, and overloading `daily_review_sidecar_checkpoints`
would corrupt the frozen eight-boundary chain contract. The isolated V3
store advances exactly to:

```text
(10, "daily-review-sidecar-prepare-manifests-v1")
```

Generation 10 owns one table:

```text
daily_review_sidecar_prepare_manifests
  manifest_id            TEXT PRIMARY KEY
  occurrence_id          TEXT NOT NULL UNIQUE REFERENCES
                           daily_review_sidecar_occurrences(occurrence_id)
  manifest_schema_version INTEGER NOT NULL  -- CHECK typeof integer AND = 1
  producer_contract      TEXT NOT NULL      -- CHECK = 'daily_review.dual_judge.prepare'
  producer_contract_version INTEGER NOT NULL -- CHECK typeof integer AND = 1
  parent_job_id          TEXT NOT NULL      -- redundant indexed lineage
  parent_job_fingerprint TEXT NOT NULL      -- CHECK 64 lowercase hex
  intent_checkpoint_id   TEXT NOT NULL UNIQUE REFERENCES
                           daily_review_sidecar_checkpoints(checkpoint_id)
  intent_fingerprint     TEXT NOT NULL      -- CHECK 64 lowercase hex
  intent_operation_key   TEXT NOT NULL
  intent_idempotency_key TEXT NOT NULL
  manifest_fingerprint   TEXT NOT NULL      -- CHECK 64 lowercase hex
  work_plan_id           TEXT NOT NULL
  work_plan_sha256       TEXT NOT NULL      -- CHECK 64 lowercase hex
  input_count            INTEGER NOT NULL   -- CHECK typeof integer AND >= 1
  work_item_count        INTEGER NOT NULL   -- CHECK typeof integer AND >= 0
  task_count             INTEGER NOT NULL   -- CHECK typeof integer AND >= 0
  output_expectation_count INTEGER NOT NULL -- CHECK typeof integer AND >= 0
  authorized_attempt_count INTEGER NOT NULL -- CHECK typeof integer AND >= 1
  accepted_at            TEXT NOT NULL      -- canonical UTC
  recorded_at            TEXT NOT NULL      -- canonical UTC
  payload_json           TEXT NOT NULL      -- the exact fingerprint preimage
  -- index: idx_..._parent_job ON (parent_job_id)
```

The canonical payload plus these deliberately redundant indexed lineage
columns are cross-validated strictly: the write path computes every
redundant column from the validated payload, and the read path recomputes
and compares each one (section 8.3) — CHECK/UNIQUE/FK constraints are the
write-path half of the fence, and domain reconstruction remains the final
authority. Unique edges: `manifest_id` (primary key), one
`occurrence_id`, one `intent_checkpoint_id`. The foreign key to the
intent checkpoint row makes the lineage physically referenceable; the
proof that it is the exact sequence-1 PREPARE INTENT of that occurrence
is a same-transaction domain validation, not a SQL constraint.

Migration acceptance requires:

- fresh v10 initialization (cumulative v1..v10 DDL and every ledger row
  in one transaction) and exact-current no-op reopen;
- a **genuine frozen v9 fixture** `tests/fixtures/v3_schema_v9.sql`
  generated from the exact `f081ac98` baseline DDL/state (the baseline
  code initializes v9), never current-v10 DDL with v10 objects deleted
  or ledger rows removed;
- a real v9 -> v10 upgrade preserving representative rows from **every
  pre-v10 surface** byte-for-byte — candidates/events/imports, jobs and
  transition events, due selections, C2a receipts, a committed C2b
  publication, and a v9 sidecar occurrence with its checkpoint chain;
- injected migration failure rolling back the table and the ledger row
  together;
- concurrent exact-v9 opens producing exactly one v10 generation;
- future (v11) ledger, gapped/duplicated/unknown/malformed history, a
  v9 ledger plus either/both v10 objects (ledger-prefix preflight), and
  partial v10 shapes all failing closed unchanged;
- an older binary (v9 view) rejecting a v10 store rather than partially
  opening it; and
- the live V2 path/symlink alias, V2-shaped, mixed-marker, foreign
  application id, and disabled integrity checks remaining rejected.

Tests never touch `data/` or `data/trader.db`; all stores use
`tmp_path`/explicit isolated paths or the `AUTO_POLYMARKET_DB_PATH`
override. Necessary mechanical current-schema expectation updates in
existing V3 tests are allowed; their prior phase semantics must remain
unchanged.

## 10. Allowed implementation surface

- one pure value module under `trader/jobs/`
  (`daily_review_sidecar_prepare.py`) plus additive `trader.jobs`
  exports;
- one canonical codec module under `trader/persistence/`
  (`sidecar_prepare_manifest.py`): payload encode, strict decode,
  fingerprint/id/derived-id derivations, redundant-column
  cross-validation helpers;
- the two new public methods on `DailyReviewSidecarRepository`, reusing
  its existing decoders, capability construction, and transaction
  discipline;
- three new typed error classes in `trader/persistence/errors.py`
  (`SidecarStoreError` reused unchanged);
- schema generation 10 in `trader/persistence/schema.py` (constants,
  DDL, migration, identity/table-shape validation) and the package
  docstring/status updates in `trader/persistence/__init__.py`;
- the frozen v9 schema fixture under `tests/fixtures/`;
- one focused hermetic adversarial test module plus narrow existing
  import/API guard updates required to recognize the new own-package
  modules;
- a minimal additive update to the root V3 implementation plan
  (`2026-09-02-v3-implementation-plan.md`, section 4.6.1 progress
  narrative) recording this slice and its boundaries;
- this ADR plus status/accounting updates after implementation review.

The new modules may import only the standard library and existing pure
`trader.jobs` contracts, existing `trader.persistence` codecs/errors, and
the public serialization helpers. They must not import `trader.agents`
(including routing), application/Product Control modules, runtime,
scheduler, V2, config, prompt, CLI, or Web modules.

## 11. Explicitly forbidden surface

This PR must not:

- append, construct, or authorize any checkpoint (INTENT or COMPLETED),
  advance the checkpoint prefix, or treat a manifest as PREPARE
  COMPLETED/effect proof;
- implement the deterministic PREPARE producer/adapter, candidate
  discovery, source-set sufficiency, or any decision over manifest
  content;
- call or import Agent/Gateway/OpenClaw/backend/transport/route modules,
  invoke IO (filesystem, network, subprocess, environment), or perform
  packet/plan bytes verification beyond the supplied digests;
- implement #260 expected-vs-actual completeness or accounting, semantic
  GREEN/DEGRADED vocabulary, delivery manifest/gate/publisher, or
  baseline advancement;
- implement SPAWN/collect/finalize manifests, proofs, or completions,
  parent finalization, coordinator/execution loops, retry/reclaim/renew
  policy, fairness/capacity (#229), Prefect/runtime, Product Control,
  CLI/Web/HTTP, prompt/cron/config, or production composition;
- create a second repository, wrapper store, shadow ledger, or duplicate
  occurrence/checkpoint truth; change V3-04V1 repository/codec semantics
  for the existing four methods; change DomainJob lifecycle or
  claim/lease/deadline rules;
- change V2, production `data/`/`data/trader.db`, provider/credential
  behavior, strategy, research/eval regime, Gold/Silver labels, judge
  thresholds, calibration, sizing, risk, approval, trading, or
  live-execution semantics;
- refactor or optimize adjacent code outside the files this one boundary
  requires.

## 12. Acceptance and adversarial matrix

1. **Canonical happy paths**: a multi-work-item manifest with ordered
   items/tasks/outputs, a single-task manifest, and the empty work set
   each accept once under valid RUNNING ownership, persist exactly one
   row, and reconstruct byte-exactly after close/reopen.
2. **Exact-class/non-coercion**: every public value rejects subclasses,
   duck types, mappings, `bool`-as-int, non-UTC or subclass datetimes,
   non-tuple sequences, nested subclass substitution, non-hex/uppercase
   digests, unbounded/blank identifiers, and a claim token absent from
   `repr`; failures are fixed secret-safe text with suppressed chains.
3. **Closed contract**: the exact producer contract/version constructs;
   unknown identifiers, versions `0/2/negative`, `bool`, and raw-string
   coercions reject before any transaction.
4. **Reference discipline**: missing/duplicate/reordered/conflicting
   refs across inputs, work plan, tasks, outputs, route, and blind
   packet reject per the section 6.1 table; derived-id/digest aliasing
   attempts reject.
5. **Lineage attacks**: a manifest bound to another occurrence, another
   parent job/identity/fingerprint, another checkpoint, a stale or
   foreign intent fingerprint/operation/idempotency key, or edited
   intent evidence cannot register.
6. **Replay**: byte/semantic-identical re-acceptance returns the
   original record with original acceptance metadata — including after
   reclaim, parent advancement, and checkpoint-chain growth; any changed
   manifest semantics conflicts; no second row ever exists for an
   occurrence or intent.
7. **Races**: genuine two-connection and two-thread acceptance with
   equal manifests yields one row and equal records for both callers;
   conflicting manifests yield one winner and one typed conflict; no
   partial or duplicate rows.
8. **Ownership fences**: stale attempt, stale/rotated token,
   scheduled/claimed (non-running) parent, terminal parent,
   requeue/reclaim-then-old-owner, lease equality/expiry, deadline
   equality/expiry, `occurred_at` before the intent's own `occurred_at`,
   and the final authorized running attempt all behave exactly as
   section 8.1 specifies.
9. **Prefix fences**: no intent (empty chain) rejects; chain length >= 2
   rejects new acceptance (no late backfill) while identical replay
   still succeeds.
10. **TOCTOU**: deterministic hooks that advance the chain or parent
    between an external read and the accept call land in the
    same-transaction revalidation and reject; the stale command never
    commits.
11. **Commit uncertainty/read-after**: injected failure before insert,
    after insert/before commit, at commit, on lock, and on rollback
    surface `SidecarStoreError` with no record returned; the follow-up
    strict read resolves the durable truth exactly.
12. **Corruption**: every column, the canonical payload (malformed,
    noncanonical, duplicate-key, wrong key sets), each digest/identity,
    each redundant counter, and each lineage binding is tampered in
    isolation; reads reject the whole fact without repair, truncation,
    normalization, fallback, or leaked values.
13. **Secret safety**: fixed errors and all public `repr` values never
    contain the claim token, refs, digests, payloads, paths, or SQLite
    text; persisted rows provably contain no claim-token material.
14. **AST/import/API guards**: the new modules import nothing outside
    the allowed set; there is no proof/completion authority (no
    `SidecarPhaseEffectProof` import, no `SidecarCheckpointCommand`
    construction, no append path), no Agent/IO/V2 import, and no
    #260/delivery/trading effect; the repository's prior four-method
    behavior is byte/behavior unchanged.
15. Existing DomainJob, sidecar occurrence/checkpoint/repository,
    continuation projector, intent issuance, collect proof/completion,
    Agent routing/binding, acceptance/publication, Product Control,
    packaging, and characterization contracts remain unchanged apart
    from mechanical schema-10 awareness.

All tests are hermetic. They use exact in-memory values or explicit
temporary isolated V3 stores, never read/move/rename/replace/mutate
`data/` or `data/trader.db`, and contact no real provider, runtime,
network, credential, or production artifact.

## 13. Required local validation

The implementation PR must run and record:

1. the new focused manifest tests;
2. all prior sidecar regression tests (occurrence/checkpoint,
   continuation projection, intent issuance, collect proof, collect
   completion);
3. the schema/migration tests including the new fixture matrix;
4. the Windows-compatible characterization selection;
5. packaging/import-boundary checks;
6. the full test suite;
7. changed-file Ruff and `git diff --check`; and
8. the fixture-only Agent smoke (`scripts/run_agent_evals.py trace`
   smoke) as harness wiring evidence only — never as production
   trajectory proof.

Exact-head adversarial review, the self-hosted `v3-characterization`,
`focused-tests`, and `full-suite` checks, issue updates, merge, and CI
remain later Codex responsibilities per section 17.

## 14. Compatibility and rollback

The existing V3-04V1 `register`/`get`/`get_by_job_id`/
`append_checkpoint` semantics, checkpoint codec, DomainJob lifecycle,
V3-04V3a/b1/b2a/b2b application contracts, and V3-04V2 route contracts
remain byte/behavior compatible. Product Control does not read the new
table. There is no V2 migration, backfill, production observation, or
production composition.

Schema 10 is isolated V3-only. Before any later consumer, rollback is
code rollback plus opening a retained v9 snapshot with the prior binary,
or discarding a disposable isolated v10 dev/test store; a prior binary
must reject — not partially open — a v10 store. There is no destructive
down migration. Once a later slice references these rows, rollback
retains the v10 store read-only and is owned by that slice's ADR.

## 15. Explicitly unimplemented future work

- the **deterministic PREPARE producer/adapter** — candidate discovery,
  source-set sufficiency, work-plan assembly, blind-packet construction
  — remains prerequisite and separately reviewed;
- **PREPARE effect proof** (the verifier that consumes this manifest
  plus durable downstream facts) and **PREPARE completion** (the
  sequence-2 append gated on that proof);
- **SPAWN** manifest/effect-proof/completion (the manifest's tasks,
  routes, packets, and output expectations become the expected-set
  anchor for that future boundary);
- the remaining **COLLECT and FINALIZE downstream pieces** beyond the
  landed b2a/b2b proof and completion;
- **#260** semantic completeness: expected-vs-actual spawn/artifact/
  delivery accounting and source-sufficiency reconciliation;
- **#229** fairness/capacity evidence;
- production composition, runtime, CLI, Agent, and IO wiring, and the
  V3-10 cutover.

None of these receives an implied API from this slice.

## 16. Semantic-port accounting

- **V3-04V1:** reused as the sole occurrence/checkpoint truth; the
  manifest binds its exact sequence-1 PREPARE INTENT and immutable
  parent fingerprint. No second truth store is added.
- **V3-04V3a / L-015:** unchanged. Manifest acceptance is not a
  projection; parent operational status, durable registration, effect
  proof, and semantic health remain separate dimensions. A stored
  manifest is never operational completion or semantic GREEN.
- **V3-04V3b1:** unchanged; no intent or key is minted here.
- **V3-04V3b2a:** its section 2.1 prepare prerequisite is partially
  delivered — the durable, content-addressed, occurrence/INTENT-bound
  manifest fact now exists. The producer that creates it and the proof
  that consumes it remain future slices; the manifest itself proves
  nothing.
- **#142/#226/#255/#322 / L-001:** consumed only for durable
  effect-output registration: the prepare plan no longer lives solely in
  process memory or a transcript. Crash/restart now resumes from a
  durable, replayable fact; completion still requires later proof.
- **L-008:** consumed through hermetic isolated-store tests, the frozen
  v9 migration fixture, concurrency, corruption, and crash injection.
- **L-010:** claim-token ownership capability is fencing-only, `repr`
  hidden, and never persisted or exposed by reads.
- **L-012/L-013:** rejection, conflict, corruption, and
  store-unavailable remain distinct fail-closed categories; absence is
  never fabricated or normalized.
- **#260:** explicitly **not consumed**. The manifest records the
  producer's declared expectations; expected-vs-actual accounting,
  source-set sufficiency, and empty-set adequacy remain future
  reconciliation authority.
- **#229:** explicitly **not consumed**.
- **Research Regime Promotion Gate:** unchanged. No production route,
  prompt, model, evaluator, research input, or forward cohort is
  activated.

## 17. Implementation and independent review gate

Codex owns this contract, module/safety boundary, acceptance criteria,
and final review decision. Local Claude Code, using the
operator-configured model, performs every concrete code/test/export edit
strictly within this frozen contract and returns only a concise summary,
changed-file list, and test conclusions — not complete files or logs.

Codex reviews the exact head adversarially. Every finding goes back to
Claude Code for correction until Codex records explicit **PASS**. The PR
body must state exactly:

```text
Behavior change: yes (isolated V3 durable PREPARE manifest capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted
checks (`v3-characterization`, `focused-tests`, `full-suite`) are green
may Codex update #143/#181, merge the one PR into `v3`, and clean the
feature branch/worktree.

## 18. Implementation and review outcome (2026-09-30)

Implementation is complete on branch `codex/v3-04v3c1-prepare-manifest`
from the exact v3 baseline `f081ac986d3ae01f5ad80575f52766221e72ba6f`.
Codex exact-head independent adversarial review records **PASS**, with
two findings fixed before the PASS:

- **R1**: a future `occurred_at` that still satisfied every
  scheduled/lease/deadline/intent fence could commit a row that the
  section 8.3 read contract immediately classifies as corruption
  (`recorded_at < accepted_at`) — a self-corrupting time pair. Fixed by
  the fail-closed consistency fence recorded as review amendment R1
  above.
- **R2**: embedded legacy `JobIdentity` scalar subclasses and unbounded
  text could enter the new manifest contract. Fixed by enforcing the
  section 5 exact-type and identifier-bound rules on the embedded
  identity, so no legacy scalar subclass or unbounded text can
  construct, accept, or reconstruct a manifest fact.

Exact-head local validation evidence:

1. focused manifest tests: 65 passed;
2. sidecar/schema/taxonomy: 455 passed;
3. modified regression set: 336 passed, 3 skipped;
4. packaging/import: 71 passed;
5. fixture-only Agent smoke: 5/5 with `PYTHONIOENCODING=utf-8`, as
   harness wiring evidence only — never production trajectory proof;
6. Windows characterization selection: 15 passed, with the 4 known
   Unix-only `fcntl` pytest collection errors;
7. exact-head full suite: 6527 passed, 15 skipped, 17 failed, and 4
   collection errors in 636.70 s; all 17 failing node IDs and all 4
   collection errors were independently reproduced on the exact
   unmodified baseline `f081ac9`, so no new regression;
8. changed-file Ruff and `git diff --check`: passed; and
9. frozen v9 fixture `tests/fixtures/v3_schema_v9.sql` SHA256
   `f1faeec9387d3cdea5076affc51220242549af3994d7d8dc7927ca4befe21ddf`
   exactly matches the baseline v9 DDL bytes.

No `data/` or `data/trader.db` path was touched. Production, V2,
runtime, Agent, IO, and trading behavior remains structurally
unreachable from the new surface. Local PASS does not claim remote CI:
the merge gate remains pending the required self-hosted
`v3-characterization`, `focused-tests`, and `full-suite` checks
(section 17); issue updates, merge, and cleanup remain later Codex
responsibilities.
