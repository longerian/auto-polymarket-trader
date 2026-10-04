# V3-04V3c3b PREPARE effect-proof foundation

Status: **Implementation complete; Codex independent review PASS;
required self-hosted CI pending**

Date: 2026-10-03

Baseline: `4613f5f8a422c87fc7fbdfe799f0e73099ad2957` (`v3`; PR #358
merged with all required self-hosted checks green)

Branch: `codex/v3-04v3c3b-prepare-effect-proof`; one PR targeting
**v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Predecessors:

- V3-04V3b2a, `v3-04v3b2a-collect-phase-effect-proof-foundation-plan.md`
  (the effect-proof discipline this slice mirrors);
- V3-04V3c1, `2026-09-29-v3-04v3c1-durable-prepare-manifest-foundation-plan.md`;
- V3-04V3c2a, `2026-09-30-v3-04v3c2a-deterministic-prepare-assembler-plan.md`;
- V3-04V3c2b, `2026-09-30-v3-04v3c2b-prepare-persistence-application-plan.md`;
- V3-04V3c3a, `2026-10-02-v3-04v3c3a-validated-prepare-fact-producer-plan.md`;
- the unchanged V3-04V1 occurrence/checkpoint repository boundary and
  the V3-04V3a continuation projection only as already consumed by
  c2a.

Incident and semantic-port context: #142, #226, #255, #260, #322 and
L-001/L-008/L-010/L-012/L-013/L-015. Issue #260 remains a later
out-of-band completeness authority. Issue #229 remains later
fairness/capacity evidence only.

Plan-only scope note: this document is the sole deliverable of the
present planning phase. It changes no code, test, config, schema,
prompt, cron, database, runtime, or documentation file other than
itself. Every section below is normative and implementation-ready for
exactly one later implementation PR; no implementation, code, or test
may accompany the planning change.

## 1. Decision and sole authority boundary

V3-04V3c3b adds the smallest strict read-only proof authority for
exactly one durable sequence-1 PREPARE INTENT scene:

> One deterministic read-only verifier may mint one strict immutable
> content-addressed proof that the one committed V3-04V3c1
> `SidecarPrepareManifestRecord` of one exact daily-review sidecar
> occurrence — whose checkpoint prefix is exactly the one sequence-1
> PREPARE `INTENT` row under current `RUNNING` ownership — is exactly
> the V3-04V3c2a manifest reconstructed by replaying the genuine
> V3-04V3c3a fact producer over one strict bounded evidence bundle
> bound to that exact INTENT. The verifier independently reads exactly
> one current `DailyReviewSidecarOccurrence`, exactly one committed C1
> record, and exactly one bounded evidence bundle through one narrow
> injected read-only proof-source port, and every request field is an
> expectation checked against that loaded durable truth, never caller
> authority.

The proof proves only that narrow replay-equivalence contract. It does
not prove that the bounded inventory discovered every real-world
source or candidate (#260), any fairness/capacity property (#229),
that a `COMPLETED` checkpoint exists or may be appended, that any
spawned work ran, that the parent job is complete or healthy, or that
delivery is authorized.

Behavior change: **yes (isolated V3 sidecar PREPARE effect-proof
capability only)**. Production behavior change: **no**. V2 remains
production authority until V3-10.

## 2. Why this boundary exists and what it does not prove

V3-04V3b2a section 2.1 ruled PREPARE effect proof blocked until a
durable, content-addressed, occurrence/INTENT/operation-bound prepare
manifest existed. V3-04V3c1 delivered that durable fact;
V3-04V3c2a delivered its deterministic assembly; V3-04V3c2b delivered
the one-step persistence application; V3-04V3c3a delivered the genuine
validated fact producer whose fact set c2a consumes. What still does
not exist is any authority that proves a *committed* C1 manifest is
the exact deterministic result of the reviewed producers over one
authenticated bounded evidence set for the current durable scene.

A stored manifest alone is registration, not proof: it says nothing
about which bytes were captured, whether the declared inputs came from
cutoff-safe derived artifacts, or whether the committed plan still
reconstructs under the currently approved route policy and code
revision. Conversely, a caller-supplied fact set, a bare c2a result, a
digest, a file, a process status, or a boolean would be observation,
not proof. V3-04V3c3b closes exactly that gap by replaying the
authoritative producers inside one read-only verifier and requiring
byte/semantic identity with the committed durable fact.

Explicitly not proven:

- that the bounded inventory is the globally complete real-world
  source/candidate set (#260), or that source selection was fair and
  within capacity (#229);
- that any Judge A/B task spawned, executed, or produced an output;
- that a sequence-2 PREPARE `COMPLETED` checkpoint exists, is
  eligible, or may be appended (a separately contracted later slice
  owns that proof-gated append);
- semantic GREEN/DEGRADED, parent operational completion, run health,
  Product Control, baseline advancement, or delivery authorization.

## 3. Existing authorities reused, never replaced

- **V3-04V1** remains the sole durable sidecar occurrence/checkpoint
  truth. The verifier loads the complete strict occurrence through the
  proof source, identifies the exact stored sequence-1 PREPARE INTENT,
  and creates no occurrence, checkpoint, row, or alternate ledger.
- **V3-04V3a** remains the sole continuation interpretation. The
  verifier requires the prefix-1 PREPARE reconciliation cell to be the
  current `RUNNING` cell exactly as c2a does; a proof is not a
  projection and cannot advance the prefix.
- **V3-04V3b1** remains the sole INTENT issuance authority. The
  verifier mints no key and appends no INTENT.
- **V3-04V3c1** remains the sole manifest value, codec, acceptance,
  replay, conflict, corruption, and durable-read authority. The
  verifier reads its record through the port and writes nothing; the
  schema-10 row, transaction, replay, and read semantics are
  untouched and uncalled for mutation.
- **V3-04V3c2a** remains the sole assembly authority. The verifier
  calls the unchanged public `assemble_sidecar_prepare_manifest`
  exactly once and trusts only its genuine result object minted
  inside the verifier; it never accepts a caller-supplied result and
  never calls `accept_prepare_manifest`.
- **V3-04V3c2b** remains the sole persistence application. This slice
  does not call it, import it, or widen its port.
- **V3-04V3c3a** remains the sole validated fact-producer authority.
  The verifier calls the unchanged public
  `produce_daily_review_prepare_facts` exactly once over the loaded
  occurrence and the exact bundle inventory/captures; its private
  genuine-fact-set handoff keeps the replayed fact set genuine.
- **V3-04V2a/V2b** remain route/backend authorities. Route policy
  enters only through the unchanged c2a factory calls; a route-policy
  change that alters any route fingerprint changes the reconstructed
  manifest and fails the proof closed.
- **V3-04V3b2a/b2b** remain the COLLECT proof/completion authorities.
  This slice defines its own prepare verifier identity, versions, and
  proof class and changes no collect contract.

## 4. Strict request contract

Final Python names may vary only for ordinary repository naming
consistency; semantics and wire values may not.

```text
SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION = 1
SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION = 1

SidecarPrepareEffectVerifierIdentity
  prepare_c3a_c2a_c1_replay = "prepare.c3a-c2a-c1-replay"

VerifySidecarPrepareEffectRequest
  proof_contract_version
  verifier_identity / verifier_version
  occurrence_id
  parent_job_identity: exact JobIdentity
  parent_job_fingerprint
  intent_checkpoint_id / intent_fingerprint
  phase: exact SidecarPhase.PREPARE
  intent_idempotency_key / operation_key
  evidence: exact ordered non-empty tuple[SidecarEvidenceRef, ...]
  expected_manifest_id / expected_manifest_fingerprint
```

The request mirrors the V3-04V3b2a `VerifySidecarCollectEffectRequest`
discipline. Every field is an expected binding, never authority by
assertion: the verifier independently reloads the occurrence and
requires every value to equal the exact persisted sequence-1 PREPARE
INTENT, its parent occurrence, and the one committed C1 manifest.
Wrong occurrence, parent job identity/fingerprint, phase, checkpoint
id/fingerprint, checkpoint kind/sequence, operation or idempotency
key, evidence order/content, expected manifest id/fingerprint,
contract identity, or version rejects with fixed secret-safe text.
There is no field through which a fact set, assembly result, manifest
value, capture bytes, digest to trust, mapping, boolean, path, free
text, gateway/process/runtime object, or success flag can enter.

All request values are frozen/slotted/hashable, exact-class, and
non-coercing: exact built-in `str`/`int`/`tuple`, exact enum members,
an exact `JobIdentity`, exact `SidecarEvidenceRef` items with unique
refs, bounded non-blank identifiers, and 64-lowercase-hex digests;
`bool`, subclasses, lists, mappings, duck types, and inexact versions
reject.

## 5. Read-only proof-source protocol and the bounded evidence bundle

One narrow trusted read boundary, mirroring the b2a
`SidecarPhaseEffectProofSource` discipline:

```text
SidecarPrepareEffectProofSource
  get_occurrence(occurrence_id)
    -> DailyReviewSidecarOccurrence | None
  get_prepare_manifests(occurrence_id)
    -> exact tuple[SidecarPrepareManifestRecord, ...]
  get_prepare_effect_evidence(intent_checkpoint_id)
    -> SidecarPrepareEffectEvidence | None

SidecarPrepareEffectEvidence
  source_inventory: exact ordered tuple[PrepareSourceInventoryEntry, ...]
  captures: exact ordered tuple[PrepareCapturedSource, ...]
  code_revision: exact lowercase 40-hex Git identity
```

The current contracts support exactly this preferred shape — the
occurrence and the C1 record are already keyed by `occurrence_id`, the
schema-10 row's `intent_checkpoint_id` is unique, and the bundle is
the original c3a production input set of that one intent — so nothing
forces a smaller or wider API. `get_prepare_manifests` deliberately
returns an exact tuple (not a single record or `None`) so multiplicity
is visible: zero records is absence, two or more are duplicate or
conflicting durable facts, and both reject rather than being hidden
behind a collapsed read. The bundle is one frozen strict value: the
original c3a `source_inventory` tuple, the `captures` tuple (whose
`content_bytes` stay `repr=False`), and the exact 40-hex
`code_revision` the original assembly carried. The bundle enforces
only exact-class/shape rules (non-empty tuples, exact item classes,
unique source ids, bounded identities, lowercase hex digests, exact
40-hex revision); inventory/capture coverage and digest authentication
are proven by the genuine c3a replay, never by the source or the
bundle constructor.

This PR defines no concrete database adapter or composition root; a
later adapter must prove these reads come from one validated isolated
V3 store/snapshot without widening this API. Test fakes implement the
port only to supply hermetic equivalents of those already strict
facts; they are harness evidence, not a production source.

## 6. Deterministic verification algorithm

`SidecarPrepareEffectVerifier(source).verify_prepare_effect(request)`
performs exactly this bounded read-only flow:

1. Require the exact request class; its constructor has already
   enforced the closed contract/verifier versions, the exact prepare
   verifier identity, the exact `PREPARE` phase, and every field
   shape.
2. Read the occurrence once through `get_occurrence`. Absence, a
   wrong return class, or a source exception is the one typed
   fail-closed rejection. Require the exact
   `DailyReviewSidecarOccurrence` whose checkpoint prefix is exactly
   the one sequence-1 PREPARE `INTENT` row (sequence 1, PREPARE,
   INTENT kind; an empty chain, a longer chain, or any other boundary
   rejects — no late proof after the chain advanced) and whose V3-04V3a
   prefix-1 projection is the current `RUNNING` continuation cell.
3. Compare every request binding against that durable truth:
   occurrence id, exact parent `JobIdentity` and fingerprint, intent
   checkpoint id and fingerprint, phase, kind, operation key,
   idempotency key, and the exact ordered intent evidence. Any drift
   rejects; the durable facts win.
4. Read the manifest tuple once through `get_prepare_manifests`.
   Require the exact tuple class and exactly one exact
   `SidecarPrepareManifestRecord` item: an empty tuple is absence, two
   or more items are duplicate/conflicting durable facts, and a wrong
   item class is an inexact source — all reject.
5. Require the record, its manifest, and its durable record metadata
   — exactly `authorized_attempt_count`, `accepted_at`, and the
   store-observed `recorded_at` — to bind the same scene and remain
   within the existing current ownership/time fences, re-expressed
   against the loaded current parent: the manifest binds the same
   occurrence, parent identity/fingerprint, and every sequence-1
   intent binding (checkpoint id/fingerprint, operation/idempotency
   keys, ordered evidence); the parent is currently `RUNNING`;
   `record.authorized_attempt_count == parent.attempt_count` (the
   current attempt); `parent.scheduled_at <= record.accepted_at <
   parent.lease_until`; `record.accepted_at < parent.deadline_at`;
   `record.accepted_at >= intent.occurred_at`; and
   `record.recorded_at >= record.accepted_at` (`recorded_at` is
   store-observed record metadata, non-authoritative for manifest
   semantics). The request's `expected_manifest_id`/
   `expected_manifest_fingerprint` must equal the committed
   manifest's exact identity.
6. Read the bounded evidence bundle once through
   `get_prepare_effect_evidence(intent.checkpoint_id)`. Absence, a
   wrong class, or a source exception rejects; the exact bundle shape
   is validated.
7. Call the genuine unchanged public c3a producer exactly once over
   the loaded occurrence and the bundle's exact `source_inventory` and
   `captures`. Every envelope lineage, digest authentication, bounded
   inventory completeness, hindsight fence, disposition, and
   ordinal/cutoff/deadline decision is re-made by the producer; any
   production rejection is normalized to the one typed verifier
   rejection with no cause or context.
8. Call the unchanged public c2a assembler exactly once over that
   genuine fact set, passing the loaded current occurrence, the loaded
   parent's current claim token (read once, passed only into the c2a
   request whose field is `repr=False`, never recorded in the proof or
   echoed in any error or repr), `record.authorized_attempt_count`,
   `record.accepted_at`, and `bundle.code_revision`. Require the
   reconstructed exact C2a manifest to equal the committed C1 manifest
   in full — including `manifest_id`, `manifest_fingerprint`, the
   work-plan `plan_id`/`ref`/`sha256`, ordered inputs, and every
   ordered work item/task/route/blind-packet/output expectation — and
   require the exact C2a work-plan digest and the manifest/command
   identities to agree with the committed record (the command binds
   exactly the reconstructed manifest, this occurrence, that attempt
   count, and that accepted time). Any assembly rejection or any
   inequality is normalized to the one typed verifier rejection.

   This step replays the authoritative producers. It must not and
   cannot trust caller-provided facts, a bare c2a result, mappings,
   booleans, paths, process status, or derived observations: the only
   c2a result in existence here is minted inside the verifier from
   durable reads. Current-state drift (advanced prefix, rotated
   attempt/claim, expired lease/deadline), route-policy drift (a
   changed approved route fingerprint changes the reconstructed
   manifest), and code-revision drift (a bundle revision different
   from the committed plan's revision changes the work-plan digest)
   all fail closed.
9. Derive the ordered source effect facts (section 7) one-to-one with
   the committed manifest's ordered inputs, carry the genuine replayed
   fact set's ordered candidate facts, compute the canonical proof
   fingerprint and the separately domain-separated proof id, and mint
   exactly one proof through the module-private capability bound to
   that one proof object.

The verifier never calls V3-04V3c2b persistence, never writes, never
appends, never reads a clock, filesystem, environment, or network, and
has no loop beyond the bounded traversal of the already-persisted
tuples and the two authoritative producer calls.

## 7. Immutable proof and derived effect facts

```text
SidecarPrepareSourceEffectFact
  source_id / captured_sha256 / decision_source_sha256
  manifest_input_id / manifest_input_ref / manifest_input_sha256

SidecarPrepareEffectProof
  proof_contract_version
  verifier_identity / verifier_version
  proof_id / proof_fingerprint
  occurrence_id
  parent_job_identity / parent_job_fingerprint
  intent_checkpoint_id / intent_fingerprint
  phase: prepare
  intent_idempotency_key / operation_key
  evidence: exact ordered tuple[SidecarEvidenceRef, ...]
  manifest: exact DailyReviewSidecarPrepareManifest
  authorized_attempt_count / accepted_at / recorded_at
  fact_set_fingerprint / artifact_set_fingerprint
  source_effect_facts: exact ordered tuple[SidecarPrepareSourceEffectFact, ...]
  candidates: exact ordered tuple[PrepareCandidateFact, ...]
  code_revision
  private verifier capability (repr/equality/hash excluded)
```

All public values are frozen/slotted/hashable, strict, and
non-coercing, exactly per the predecessor discipline: exact classes
including nested facts, exact built-in strings/integers/tuples, exact
UTC datetimes, lowercase SHA-256 digests, bounded non-blank
identifiers, unique source ids and manifest input identities, no
`bool`-as-int, no subclasses, lists, mappings, or duck types.

The proof deliberately reuses the existing exact c2a fact classes for
candidates and packets — `PrepareCandidateFact` with its nested
`PrepareBlindPacketFact` values already binds the ordinal,
candidate/source identity, typed disposition, cutoff/deadline, and the
role-bound A-then-B packet digests, and enforces the zero/non-ready/
ready shapes at construction — so candidate/packet truth stays
single-sourced. `SidecarPrepareSourceEffectFact` is the one new
derived record because no existing value binds, for one source, the
original captured digest, the derived cutoff-safe decision-source
digest (which equals `manifest_input_sha256`), and the committed
manifest input identity/ref. One fact exists per inventory source in
the c3a canonical sorted-source order, which is exactly the committed
manifest's ordered input order.

The exact committed `DailyReviewSidecarPrepareManifest` value is
carried as the single source of truth for the c2a work-plan
digest/identity and the complete manifest task/output set — its
`work_plan` (`plan_id`/`ref`/`sha256`) and ordered work items, tasks,
routes, blind-packet refs, and output expectations. The manifest class
already re-derives and rejects any forged `manifest_fingerprint` /
`manifest_id` at construction, so the value binding is exact without a
second serialization. Raw capture bytes, derived decision-source or
packet bytes, work-plan bytes, the claim token, paths, credentials,
free text, and every runtime/process object are structurally absent
from the proof and from its `repr`.

The three durable record metadata values (`authorized_attempt_count`,
`accepted_at`, and `recorded_at`) bind the exact committed C1 record
itself: `recorded_at` is the store-observed record time, carried as
an exact UTC datetime and never an input to manifest semantics — the
replayed c2a assembly continues to receive only the attempt count and
accepted time — and the existing `recorded_at >= accepted_at`
invariant is preserved.

The proof fingerprint is SHA-256 over domain-separated, versioned
canonical JSON (sorted keys, compact separators, `ensure_ascii=False`,
explicit arrays preserving tuple order) covering every proof semantic
except the proof id/fingerprint and private capability: the verifier
contract/version/identity, the complete occurrence/parent/INTENT
binding, the ordered intent evidence, the committed manifest's exact
content address (`manifest_id` and `manifest_fingerprint`, which
transitively cover the complete ordered manifest semantics) plus the
explicit work-plan digest, the durable record metadata
(`authorized_attempt_count`, `accepted_at`, and the store-observed
`recorded_at`), both c3a fingerprints
(`fact_set_fingerprint`, `artifact_set_fingerprint`), every ordered
source effect fact, every ordered candidate fact with its nested
packet facts, and the code revision. The proof id is derived with a
separate domain separator from the exact intent checkpoint id plus
the proof fingerprint and carries its own opaque prefix:

```text
SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA =
    "v3.daily-review-sidecar.prepare-effect-proof.fingerprint.v1"
SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA =
    "v3.daily-review-sidecar.prepare-effect-proof.identity.v1"
SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX = "drspepp_"
```

Delimiter concatenation, `repr`, ambient time, source iteration
order, filesystem metadata, environment, and caller mapping order are
forbidden everywhere. Deterministic replay of the same durable scene
produces equal proof ids and fingerprints; each covered semantic
change changes the fingerprint.

The proof is minted only by a module-private capability bound by
object identity to exactly one original proof object and to its
complete semantics, mirroring the c2a/c3a capability pattern: direct
construction, a copied or reconstructed capability,
`dataclasses.replace`, an exact-class clone replaying the genuine
capability, a subclass (which never claims the binding), and
reflective mutation all reject. Like the existing Gateway/routing
authorities this is a supported-Python-API boundary, not a sandbox
against reflection.

## 8. Module-private genuine-proof handoff

The module provides exactly one module-private sibling handoff for the
future separately contracted completion slice:

```text
_validate_genuine_prepare_effect_proof(proof) -> None
```

It is not exported from `trader.application` and is not a second
constructor. It requires the exact `SidecarPrepareEffectProof` class —
never a subclass, tuple, mapping, or duck type — re-runs the proof
class's complete frozen `__post_init__` invariants from their single
source of truth over the supplied value's current fields (every field
shape, the canonical fingerprint re-derivation, the separately
domain-separated proof-id re-derivation, and the private capability
bound to exactly those semantics and exactly that one object), and
normalizes every failure — including a reflectively tampered field —
to the one typed fixed-secret-safe rejection with suppressed cause and
context. It mints nothing. No completion behavior is added in this
slice.

## 9. Exact-set completeness semantics

Exact set completeness is proven **only relative to the injected
bounded inventory and the one committed manifest**:

- every inventory entry has exactly one digest-authenticated capture,
  exactly one derived decision-source artifact, exactly one source
  fact, and exactly one committed manifest input, all one-to-one in
  the canonical sorted-source order — no missing, extra, duplicate, or
  conflicting entry in either direction;
- every evaluated candidate appears exactly once with a contiguous
  ordinal and its exact typed disposition; zero candidates is the
  explicit legitimate zero-candidate fact set; every non-ready
  candidate is represented with its exact disposition and no
  packets/deadline; every ready candidate has exactly two role-bound
  packets in the fixed Judge A then Judge B order and exactly one
  committed work item, whose two tasks and output expectations
  correspond one-to-one in that order;
- the reconstructed and committed manifests are equal in full, so the
  complete ordered work-item/task/output sets correspond exactly, with
  no missing, extra, duplicate, or conflicting task/output identity.

This is **not** #260 global real-world completeness — the verifier
does not prove the inventory discovered every real-world source or
candidate, and an under-discovering inventory still proves closed —
and **not** #229 fairness/capacity evidence.

## 10. Errors, secret safety, and determinism

`SidecarPrepareEffectProofRejection` is the one typed fixed-secret-safe
operational rejection. Its fixed message text names only the failure
category: a rejected source value, ref, hash, path, payload, claim
token, or source exception text is never echoed, and raise sites
suppress exception chains (`from None`) so no value-bearing failure
travels into any traceback or log rendering. Source exceptions and
unknown source outcomes — including a source raising instead of
returning — are suppressed to the one typed source-failure text with
no cause, context, or secret-bearing value. The typed c3a production
rejection and the typed c2a assembly rejection raised inside the
replay are likewise caught and normalized to this boundary's one typed
rejection. Structural constructor errors of the new public value
classes may remain `ValueError`/`TypeError`, consistent with the
predecessors. There is no retry, backoff, clock read, or side effect.

The implementation uses canonical JSON with sorted keys, compact
separators, UTF-8, and no ambient clock. Identical durable scene and
bundle produce equal proof values across repeated calls and a fresh
interpreter. Reordering the bundle's inventory or captures entries
does not change the proof (c3a canonicalizes); changing any captured
byte, lineage value, candidate field, cutoff, deadline, route
fingerprint, code revision, or durable record metadata (authorized
attempt count, accepted time, recorded time) changes the
corresponding derived identity and the proof fingerprint.

## 11. Allowed implementation surface

- one new pure/read-only application module,
  `trader/application/sidecar_prepare_effect_proof.py`;
- additive public exports from `trader.application` for the frozen
  versions/identity, request, evidence bundle, source protocol, source
  effect fact, proof, typed rejection, and verifier service (never the
  private handoff);
- one focused hermetic adversarial test module,
  `tests/test_v3_sidecar_prepare_effect_proof.py`;
- narrow existing import/API/packaging/test-set guard updates required
  to recognize the new own-package module and public symbols;
- this ADR's status/review record updates after exact-head review.

Only the module-private genuine-proof handoff of section 8 may be
provided for the future completion contract. The module may import
only the standard library, public pure `trader.jobs` sidecar/C1 values
(including `SidecarPrepareManifestRecord` and the C1 manifest), and
the sibling public application modules
`sidecar_prepare_fact_producer` and `sidecar_prepare_assembler` with
their public operations and fact classes. It must not import
persistence, SQLite/store/schema/codec, `sidecar_prepare_persistence`
(c2b), the collect proof/completion modules, a concrete repository,
Agent gateway/backend/transport, V2 code, filesystem/path/environment,
runtime/Prefect/scheduler, Product Control, CLI/Web, prompt/cron/
config, strategy, risk, approval, execution, settlement, fairness,
capacity, or delivery modules.

Existing c1/c2a/c2b/c3a behavior and public contracts remain
unchanged.

## 12. Explicitly forbidden surface

This PR must not:

- append any checkpoint (INTENT or `COMPLETED`), construct or
  authorize a sequence-2 PREPARE COMPLETED record, advance the
  checkpoint prefix or continuation projection, or start the
  proof-gated sequence-2 completion slice in any form;
- write or persist anything: no `accept_prepare_manifest`, no c2b
  service call, no new DB schema/table/migration/row, no repository
  method change, no second persisted truth or ledger;
- change producer/assembler/persistence behavior: no c3a production,
  c2a assembly/route selection/identity derivation, C1 codec/
  transaction/replay/read, or c2b application semantics change;
- execute prepare/spawn/collect/finalize, invoke Agent/Gateway/
  OpenClaw/backend/transport, publish or read an artifact, or add
  Agent/backend/runtime composition;
- accept caller-provided facts, a bare c2a result, a fact set,
  manifest values, mappings, booleans, paths, process status,
  `GatewayOutcome`, free text, or derived observations as proof
  inputs;
- implement Product Control, Prefect, scheduler/reclaim/fairness/
  capacity (#229), CLI/API/Web/UI, V2, prompt/cron/config, or
  production composition/cutover;
- implement #260 expected-vs-actual global completeness or
  source-set sufficiency, semantic GREEN/DEGRADED, baseline
  advancement, delivery, or any strategy/research-regime/risk/
  approval/execution/settlement/trading authority;
- touch production `data/` or `data/trader.db`, credentials, providers,
  network, or production artifacts; or
- refactor or optimize adjacent modules beyond the narrow additive
  surface above.

## 13. Acceptance and adversarial matrix

1. **Canonical happy paths**: one ready candidate (both judge
   packets), multiple ready candidates in ordinal order, non-ready
   dispositions mixed with ready ones, and the explicit zero-candidate
   scene each mint exactly one proof whose replayed facts equal the
   committed manifest and whose derived facts bind every source/
   candidate/packet/input identity.
2. **Manifest tuple multiplicity**: absent record, empty tuple, two or
   more records (duplicate and conflicting semantics), a non-tuple
   container, and a wrong item class all reject with distinct
   fail-closed fixed text; nothing is collapsed or hidden.
3. **Bounded-inventory set discipline**: missing, extra, duplicate,
   and digest-conflicting inventory entries or captures; a capture
   outside the inventory; incomplete coverage; and any mismatch
   between inventory, captures, derived decision sources, source
   effect facts, and the committed manifest's ordered inputs rejects.
4. **Task/output set discipline**: a missing, extra, duplicate, or
   reordered work item/task/output expectation relative to the
   replayed candidates rejects via the full manifest inequality;
   ready-candidate ↔ work-item/task/output correspondence is
   one-to-one in canonical order.
5. **Digest tamper**: tampering the manifest fingerprint/id, a
   manifest input digest, an artifact-set or fact-set fingerprint, a
   captured or decision-source or packet digest, or the work-plan
   digest in any supplied value fails closed with no partial proof.
6. **Wrong-binding attacks**: wrong occurrence, parent
   identity/fingerprint, phase, checkpoint id/fingerprint, kind,
   sequence, operation key, idempotency key, intent evidence
   order/content, candidate id/ordinal, expected manifest id/
   fingerprint, contract version, verifier identity, or verifier
   version each rejects.
7. **Current-state drift**: an advanced checkpoint prefix, non-RUNNING
   or terminal parent, rotated attempt/claim (record attempt ≠
   current attempt), lease or deadline equality/expiry, accepted time
   before the intent or before `scheduled_at`, recorded-before-accepted
   metadata, route-policy drift behind the c2a factory, and
   code-revision drift between the bundle and the committed plan all
   fail closed.
8. **Disposition coverage**: zero candidates, each distinct non-ready
   disposition (terminally suppressed and the four unjudgeable
   families) with no packets, and multiple ready candidates with
   distinct role-bound A/B packet digests are all provable and
   distinct; a non-ready candidate carrying packets or a deadline, or
   a ready candidate without exactly A then B, cannot construct or
   prove.
9. **Ordering**: canonical sorted-source order and manifest input
   order are preserved end-to-end; reordering the bundle's inventory
   or captures entries yields the equal proof; ordinal/candidate order
   changes change the fingerprint.
10. **Determinism**: repeated verification returns equal proof ids/
    fingerprints and equal values; a fresh interpreter reproduces
    them; each covered field change changes the fingerprint,
    including a committed record differing only in `recorded_at`;
    the fingerprint and proof-id derivations use separate domain
    separators.
11. **Source failures**: source absence, a raised source exception, an
    unknown outcome, a wrong return class, and a wrong container fail
    closed with fixed secret-safe text and no cause, context, source
    value, ref, hash, path, payload, or secret sentinel in the error
    or any `repr`.
12. **Proof genuineness**: direct proof construction, a copied or
    reconstructed capability, `dataclasses.replace`, an exact-class
    clone replaying the genuine capability, a subclass, a duck type,
    and reflective mutation of any proof or fact field cannot mint or
    masquerade; a copied capability cannot prove a second object.
13. **Secret safety**: the claim token, raw capture bytes, derived
    decision-source/packet/work-plan bytes, and every forbidden
    sentinel never appear in the proof, any `repr`, any error text, or
    any canonical payload; claim-token material is never persisted.
14. **AST/import/API guards**: the module imports nothing outside the
    allowed set; there is no persistence write, no
    `accept_prepare_manifest`/c2b call, no checkpoint append or
    `COMPLETED` construction, no Agent/runtime/IO/V2 invocation, no
    concrete adapter, and no #260/#229/delivery/Product Control/
    Prefect/CLI/Web/trading authority; the private handoff is not
    publicly exported.
15. **Predecessor stability**: all existing c1 manifest/codec/
    repository/schema-10, c2a assembler, c2b persistence-application,
    c3a producer, occurrence/checkpoint/continuation/issuance,
    COLLECT proof/completion, routing/Gateway/C2a/C2b, Product
    Control, packaging, and characterization tests remain unchanged
    and green.
16. **Run** the focused new tests; the complete c1/c2a/c2b/c3a
    focused suites; all affected sidecar/jobs/application tests; all
    V3 tests; the Windows-compatible characterization selection; the
    full suite; changed-file Ruff; and `git diff --check`.

All tests are hermetic and use exact in-memory fakes or explicit
temporary isolated V3 stores (`tmp_path`/`AUTO_POLYMARKET_DB_PATH`)
only where unchanged predecessor fixtures require them. They never
read, move, rename, replace, or mutate `data/` or `data/trader.db`,
and contact no real provider, runtime, network, credential, or
production artifact.

## 14. Required local validation, review, and merge process

The implementation PR must run and record:

1. the focused `test_v3_sidecar_prepare_effect_proof.py` suite;
2. the complete c3a producer, c2a assembler, c2b persistence, and C1
   manifest/repository/schema suites;
3. all affected sidecar/jobs/application and packaging/import-boundary
   tests;
4. all V3 tests;
5. the Windows-compatible characterization selection;
6. the full suite, with any environment-only baseline failures
   reproduced on the unmodified exact baseline rather than silently
   waived;
7. changed-file Ruff and `git diff --check`.

Codex owns this contract, the module/safety boundary, acceptance
criteria, and the final review decision. Only after this ADR is
committed may local Claude Code, using the operator-configured model,
perform the concrete code/test/export edits strictly within this
frozen plan, returning only a concise summary, changed-file list, and
test conclusions. Codex reviews the exact head adversarially; every
finding goes back to Claude Code for correction until Codex records
explicit **PASS**. The PR body must state exactly:

```text
Behavior change: yes (isolated V3 sidecar PREPARE effect-proof capability only)
Production behavior change: no
```

The PR targets **v3 only**. Merge is permitted only after Codex
exact-head review PASS and all three required self-hosted checks
(`focused-tests`, `v3-characterization`, `full-suite`) are green on
the exact reviewed head. After merge, #143 and #181 must record
precisely that c3b consumed the read-only PREPARE effect-proof
authority and the module-private genuine-proof handoff, while #260,
#229, the proof-gated sequence-2 completion, Agent/runtime
composition, later phases, and all production/trading behavior remain
unconsumed. No master or production change is permitted.

## 15. Compatibility, observation, and rollback

This is an additive pre-cutover read-only proof API. It changes no
existing row, schema, migration, repository transaction, checkpoint,
DomainJob transition, producer/assembler/persistence semantic, Agent
invocation, V2 composition, or production behavior. No concrete
proof-source adapter or production composition is installed. Rollback
is code revert only; there is no data, artifact, prompt, config, cron,
provider, or production action to undo. Local and CI evidence is
hermetic contract evidence only; this PR makes no production
trajectory, route, or sidecar-run observation claim.

## 16. Explicitly unimplemented future work

- **the next separate slice — proof-gated sequence-2 PREPARE
  completion**: a separately reviewed boundary that accepts only an
  exact genuine `SidecarPrepareEffectProof` through the private
  handoff, independently reloads and re-proves the current durable
  scene in the existing V3-04V1 append transaction, and appends at
  most the matching sequence-2 PREPARE `COMPLETED` row. **Starting it
  in this slice is explicitly prohibited**; this slice delivers the
  proof and the private handoff only;
- the concrete read-only proof-source adapter over one validated
  isolated V3 store;
- SPAWN/COLLECT/FINALIZE additions beyond the landed boundaries,
  #260 completeness reconciliation, #229 fairness/capacity evidence,
  semantic health, baseline advancement, and delivery;
- Agent/backend execution, Prefect/runtime/scheduler composition,
  Product Control, CLI/API/Web/UI, prompts/cron, production
  composition, and the V3-10 cutover.

None of these receives an implied API from this slice.

## 17. Semantic-port accounting

- **V3-04V1:** reused as the sole occurrence/checkpoint truth; the
  exact sequence-1 PREPARE INTENT identity, fingerprint, operation,
  evidence, and parent binding are the proof anchor. No second truth
  store is added.
- **V3-04V3a:** unchanged; the proof requires the current RUNNING
  prefix-1 cell but is not a projection and advances nothing.
- **V3-04V3b1:** unchanged; no intent or key is minted here.
- **V3-04V3b2a/b2b:** their effect-proof/completion discipline is
  mirrored, not widened; the collect contracts are untouched.
- **V3-04V3c1:** consumed unchanged as the sole durable manifest/read
  authority; the committed record and its durable metadata
  (`authorized_attempt_count`, `accepted_at`, `recorded_at`) are the
  proof's durable counterpart.
- **V3-04V3c2a:** consumed unchanged as the sole assembly authority;
  replayed inside the verifier, never trusted from a caller.
- **V3-04V3c2b:** unconsumed here; persistence is neither called nor
  widened.
- **V3-04V3c3a:** consumed unchanged as the sole validated fact
  producer; replayed inside the verifier over the bounded bundle.
- **#142/#226/#255/#322 / L-001:** consumed only for the independent
  read-only proof seam: no session yield, prompt-loop continuation,
  self-report, process status, shell result, or caller observation is
  trusted.
- **L-008:** applied through hermetic isolated-store/fake evidence and
  tamper injection; live runtime data remains physically untouched.
- **L-010:** the current claim token is fencing-only input to the
  replayed c2a request, `repr`-excluded, never persisted,
  fingerprinted, recorded, or exposed.
- **L-012/L-013:** absence, source failure, inexact source value,
  semantic rejection, and corrupt/inconsistent facts remain distinct
  fail-closed outcomes; no repair, truncation, fallback, or
  normalization exists.
- **L-015:** preserved: the proof is separate from parent operational
  status, checkpoint append, global completeness, semantic health, and
  delivery.
- **#260:** explicitly **not consumed**. Completeness is relative to
  the injected bounded inventory and the one committed manifest only.
- **#229:** explicitly **not consumed**. No queue, admission, retry,
  rotation, fairness, capacity, or scheduling policy exists.
- **Research Regime Promotion Gate:** unchanged. No production route,
  prompt, model, evaluator, research input, threshold, or forward
  cohort is activated.

## 18. Codex review record

Review PASS. Codex adversarially reviewed the V3-04V3c3b
implementation head `97b8f87` after Claude Code corrected the one
blocking finding from the first review round. Initial review found
one blocking R1: reflective nested mutation of the committed
manifest — a tampered manifest input `ref`, and equivalently deeper
task/route/blind-packet/output fields — could still pass the private
genuine-proof handoff, because the module-private capability
snapshot shared the manifest object and the proof fingerprint
covered the manifest only through its content address
(id/fingerprint plus the work-plan digest). Claude Code corrected it
by re-running
`DailyReviewSidecarPrepareManifest.__post_init__` as the
single-source canonical manifest invariant inside proof construction
and private revalidation, without duplicating the manifest codec
formula, with nested-manifest-mutation regression coverage and the
fixed typed secret-safe rejection with suppressed cause and context.
Codex independently reran the exact exploit against the corrected
head; the tampered proof now rejects at the private handoff. The
resulting code and test changes stay inside the authority boundary
frozen above; no persistence, runtime, later-phase, production, or
trading authority was added, and the sequence-2 proof-gated
completion slice remains unimplemented.

Local evidence recorded on implementation head `97b8f87`: the
focused new suite plus the complete c1/c2a/c2b/c3a suites — 305
passed; the package/product-control/repository guard modules — 154
passed, 1 skipped; the explicit all-`test_v3*.py` selection — 4312
passed, 10 skipped; the Windows-compatible characterization
selection — 15 passed, 159 deselected; and changed-file Ruff plus
`git diff --check` — clean. The native Windows full suite remains
collection-blocked by four unchanged V2-era imports of `fcntl`
(`test_promotion_decision`, `test_shadow_materializer`,
`test_shadow_review_gaps`, `test_submit_proposal`); that is not a
green full-suite result, and the Linux self-hosted full-suite check
remains the authoritative pending gate. The required self-hosted PR
checks (`focused-tests`, `v3-characterization`, `full-suite`) must
be green on the exact reviewed head before merge.
