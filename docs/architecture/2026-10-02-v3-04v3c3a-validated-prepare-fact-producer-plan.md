# V3-04V3c3a validated PREPARE fact-producer foundation

Status: frozen implementation contract  
Owner/reviewer: Codex  
Implementer: Claude Code  
Target branch: `v3`  
Parent baseline: `abfa50e92e40e42632fa832a3de7de13ad80a619`

## 1. Decision

V3-04V3c3a adds the smallest pure typed boundary that can mint the exact,
genuine `DailyReviewPrepareFactSet` consumed by the existing V3-04V3c2a
assembler. It accepts only an explicitly injected immutable bounded source
inventory, the corresponding captured bytes, and one exact durable PREPARE
sequence-1 scene. It authenticates the captured bytes, derives
cutoff-filtered and hindsight-free decision-source bytes and fixed Judge A/B
blind-packet bytes, and mints one content-addressed closed fact set.

This slice does not read or write a filesystem, database, network, provider,
credential, prompt, scheduler, runtime, Agent backend, or production artifact.
It does not persist the fact set, assemble or accept a PREPARE manifest, append
a checkpoint, prove an effect, complete a phase, spawn work, finalize a parent,
or make any strategy, risk, approval, execution, settlement, or trading
decision.

Behavior change: yes, limited to the isolated pre-cutover V3 producer
capability and the structurally required private c3a-to-c2a handoff.

Production behavior change: no.

## 2. Why this boundary exists

V3-04V3c1 durably accepts an immutable PREPARE manifest. V3-04V3c2a can
deterministically assemble that manifest from a complete
`DailyReviewPrepareFactSet`, and V3-04V3c2b can apply the resulting exact C1
command. Before this slice, callers could directly construct a structurally
valid fact set and c2a had no proof that its source digests came from actual
captured bytes, that its candidates covered a declared bounded inventory, or
that its packet digests came from cutoff-safe content.

V3-04V3c3a closes only that gap. It proves bounded-input authenticity and
derivation. It does not claim that the caller discovered every real-world
source or candidate. Global completeness remains #260, and fairness/capacity
remains #229.

## 3. Reviewed fixtures and deliberate divergences

The producer preserves these reviewed V2 semantics as fixtures:

- stable deterministic candidate ordering;
- explicit `terminally_suppressed`, `unjudgeable_missing_cutoff`,
  `unjudgeable_invalid_cutoff`, `unjudgeable_no_evidence`, and
  `unjudgeable_no_pre_cutoff_evidence` outcomes;
- filtering against the decision cutoff, never kickoff or settlement time;
- evidence with missing, malformed, naive, non-UTC, or post-cutoff timestamps
  never becoming forward evidence;
- a ready candidate producing exactly two distinct packets in Judge A then
  Judge B order; and
- identical exact inputs producing byte-identical decision artifacts and
  equal content identities.

The following V2 behavior is intentionally not carried forward:

- no SQLite discovery, `runs/latest`, absolute path, directory scan, prompt,
  shell, cron, or workspace authority;
- no fallback from an unparseable captured JSON document to hashing an
  unstructured string;
- no date-only or naive timestamp being silently interpreted as UTC;
- no file-existence or completion-state inference;
- no raw research bytes being exposed to a forward task; and
- no stripping hindsight only at the final packet while a raw source input
  still contains post-cutoff or settlement material.

Recent `master` behavior is a semantic fixture only: deterministic source and
settlement truth, exact content addressing, and explicit missing-evidence
outcomes are preserved. Absolute paths, latest-file selection, sandbox scans,
live SQLite, and settlement/hindsight labels are not imported. Settlement and
resolution material is physically absent from every derived forward byte
artifact.

## 4. Module and public surface

Add `trader/application/sidecar_prepare_fact_producer.py`. Export the following
through `trader.application`:

- `DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION = 1`
- `DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA`
- `PrepareSourceInventoryEntry`
- `PrepareCapturedSource`
- `ProduceDailyReviewPrepareFactsRequest`
- `PrepareDecisionSourceArtifact`
- `PrepareBlindPacketArtifact`
- `PrepareFactProductionResult`
- `SidecarPrepareFactProductionRejection`
- `produce_daily_review_prepare_facts`

No public protocol, repository adapter, runtime service, or configuration
surface is added.

The existing c2a public fact value classes remain in
`sidecar_prepare_assembler.py`. `DailyReviewPrepareFactSet` gains only one
private, repr-excluded, compare-excluded `_capability` field. Direct
construction remains useful for structural validation, but a directly
constructed value is not genuine and c2a must reject it before routing or
minting a result.

## 5. Frozen request values

All request and nested values are frozen exact-class dataclasses. Subclasses,
mappings, iterables, bytearrays, memoryviews, coercible scalars, and duck types
are rejected.

### 5.1 `PrepareSourceInventoryEntry`

Fields:

- `source_id: str` — non-empty, trimmed, at most 256 characters;
- `captured_sha256: str` — exact lower-case 64-hex SHA-256 of the supplied
  capture bytes.

### 5.2 `PrepareCapturedSource`

Fields:

- `source_id: str` — same validation as the inventory identity;
- `content_bytes: bytes` — exact immutable non-empty bytes, `repr=False`.

### 5.3 `ProduceDailyReviewPrepareFactsRequest`

Fields:

- `producer_contract_version: int` — exact integer `1`, never `bool`;
- `occurrence: DailyReviewSidecarOccurrence` — exact class;
- `source_inventory: tuple[PrepareSourceInventoryEntry, ...]` — non-empty;
- `captures: tuple[PrepareCapturedSource, ...]` — non-empty.

The occurrence must name an exact durable sidecar occurrence whose checkpoint
tuple is exactly one valid sequence-1 PREPARE `INTENT`. The parent,
occurrence, checkpoint, and intent fingerprints are treated as injected
durable facts; this boundary does not read or advance them. Ownership and
acceptance-time fences remain c2a/C1 responsibilities.

The inventory is a bounded caller assertion, not a claim of real-world
completeness. Inventory order and capture order are non-semantic. The producer
sorts by `source_id` and requires:

- unique inventory source ids and capture source ids;
- unique expected capture digests;
- exactly one capture for every inventory entry;
- no capture absent from the inventory; and
- `sha256(content_bytes) == captured_sha256` for every entry.

Missing, extra, duplicate, digest-conflicting, or tampered inputs reject the
whole request. No partial fact set is minted.

## 6. Frozen captured-byte envelope

Each capture is UTF-8 JSON with duplicate object keys rejected. It must have
exactly these top-level keys:

```json
{
  "$schema": "v3.daily-review-sidecar.prepare-captured-source.v1",
  "source_id": "...",
  "occurrence_id": "...",
  "parent_job_fingerprint": "...",
  "intent_checkpoint_id": "...",
  "intent_fingerprint": "...",
  "candidate": null
}
```

or `candidate` is an object with exactly:

```json
{
  "ordinal": 0,
  "candidate_id": "...",
  "terminally_suppressed": false,
  "decision_cutoff": "2026-10-02T12:00:00Z",
  "deadline": "2026-10-02T14:00:00Z",
  "research": {}
}
```

The envelope `source_id`, occurrence, parent fingerprint, intent checkpoint,
and intent fingerprint must exactly equal the request inventory/scene. This
prevents captured bytes from being rebound across a source, candidate scene,
occurrence, parent, or sequence-1 intent.

Candidate ordinals are exact non-negative integers and candidate ids use the
same bounded identity rule. Candidate-bearing envelopes must collectively
have unique candidate ids and contiguous ordinals `0..n-1`. Candidate order is
ordinal order, independent of capture order. More than one source may have
`candidate: null`; those sources remain authenticated source facts, allowing a
deterministic explicit zero-candidate fact set.

`terminally_suppressed` is an exact boolean. When true, `decision_cutoff` and
`deadline` must be null and `research` must still be an exact object; the
producer emits `TERMINALLY_SUPPRESSED` and no packets.

For a non-suppressed candidate, `decision_cutoff` is null or a string.
Null/empty means `UNJUDGEABLE_MISSING_CUTOFF`; malformed, date-only, naive, or
non-UTC text means `UNJUDGEABLE_INVALID_CUTOFF`. A valid cutoff must be an
ISO-8601 timezone-aware UTC instant. Equivalent `Z` and `+00:00` forms are
canonicalized to the repository's UTC form in derived bytes.

`deadline` is null or a UTC timestamp string. It is parsed only for a candidate
that would otherwise be ready. Ready requires a valid deadline, cutoff not
after deadline, and deadline strictly after the durable intent time. An absent
or malformed ready deadline is a typed production rejection, not a new
disposition invented by this slice.

## 7. Research and evidence kernel

The producer contains one small deterministic, reviewable kernel. It does not
import V2 discovery/materialization or `research_bench`.

`research` permits only these fields:

- `ranking`
- `confidence`
- `market_consistency`
- `contrary_case`
- `summary`
- `evidence`
- `veto_reasons`
- `limitations`
- `ranking_rationale`
- `source_count`
- `timestamp`

Unknown research keys reject. The producer recursively rejects the following
key names anywhere in the captured JSON before derivation:

- `final_score`
- `realized_pnl`
- `closing_price`
- `result`
- `outcome`
- `actual_result`
- `settlement`
- `resolution`
- `winning_outcome`
- `realized_return`

This is a structural leakage fence. A capture containing hindsight does not
become safe merely because a later serializer could omit it.

`evidence` must be a JSON list when present. Each retained item must be an
object containing only `claim`, `source_url`, `source_name`, `published_at`,
and `supports`. Missing/non-list evidence is treated as empty research
evidence. An item is retained only when `published_at` is a valid aware UTC
instant and `published_at <= decision_cutoff`. Missing, malformed, date-only,
naive, non-UTC, and post-cutoff items are excluded. Equality at the cutoff is
retained.

The original evidence order is preserved. Each retained item receives the
deterministic id `evidence-{original_index}-{source_slug}`, with the V2 slug
rule (`[a-z0-9]`, collapsed hyphens, `unknown` fallback). Evidence is never
reordered by URL, publisher, or timestamp.

Disposition order is fixed:

1. explicit terminal suppression;
2. missing cutoff;
3. invalid cutoff;
4. missing/empty raw evidence;
5. non-empty raw evidence with zero retained pre-cutoff items;
6. ready.

No confidence, ranking, market-consistency, strategy, calibration, or risk
policy is decided here.

## 8. Derived content-addressed artifacts

Captured bytes are never handed to c2a. For every inventory source, the
producer emits one canonical compact UTF-8 decision-source artifact containing
only:

- a frozen decision-source schema tag;
- the captured source SHA-256;
- exact occurrence/parent/intent lineage;
- source id;
- null candidate or the candidate ordinal/id;
- the explicit disposition;
- canonical cutoff/deadline values allowed by that disposition; and
- the allowed research fields with only retained evidence.

The decision-source digest is `sha256(content_bytes)` and becomes the
`PrepareSourceFact.source_sha256`. Therefore the source ref passed by c2a
addresses cutoff-safe forward bytes, not the raw capture.

For each ready candidate, the producer emits exactly two canonical blind
packet artifacts in Judge A then Judge B order. Each packet covers:

- a frozen packet schema tag;
- exact occurrence/parent/intent lineage;
- candidate ordinal/id;
- role;
- canonical decision cutoff;
- the derived decision-source digest; and
- the same allowed cutoff-filtered research payload.

The role is inside the packet bytes, so A and B have distinct digests even
when their research content is equal. These digests become the two
`PrepareBlindPacketFact` values. Non-ready candidates produce no packet
artifacts.

`PrepareDecisionSourceArtifact` fields are `source_id`, `content_bytes`
(`repr=False`), and `sha256`. `PrepareBlindPacketArtifact` fields are
`candidate_id`, `role`, `source_sha256`, `decision_cutoff`, `content_bytes`
(`repr=False`), and `sha256`. Constructors recompute and verify their hashes.

## 9. Genuine fact-set handoff

`produce_daily_review_prepare_facts` returns a frozen
`PrepareFactProductionResult` containing:

- `producer_contract_version`;
- `fact_set`;
- ordered `decision_sources`;
- ordered `blind_packets`; and
- a canonical `artifact_set_fingerprint` covering the inventory capture
  digests, derived source digests, packet digests, and fact-set fingerprint.

The result is deterministic and equal across replay. Byte fields are not shown
in repr.

The producer privately mints a capability bound to exactly one original
`DailyReviewPrepareFactSet` object and its complete immutable semantics. The
capability is excluded from equality, hashing, repr, and all fingerprints. A
module-private validator:

- requires the exact fact-set class;
- requires the exact private capability class and token;
- requires identity with the one object to which the capability was bound;
- rechecks every field and fingerprint against the capability snapshot; and
- rejects reflective mutation, copied capabilities, subclasses, direct
  construction, `dataclasses.replace`, and exact-class clone/smuggle attempts.

C2a calls this private validator at the start of
`assemble_sidecar_prepare_manifest`, before occurrence fences, routing, or
result minting. The validator is not exported from `trader.application`.

This private handoff is the only c2a change allowed in this slice. C2a's work
plan, route selection, manifest assembly, result capability, and persistence
command semantics remain byte-for-byte unchanged for the same genuine fact
semantics.

## 10. Errors and secret safety

`SidecarPrepareFactProductionRejection` is the one public typed operational
rejection. Structural dataclass errors may remain `TypeError`/`ValueError`.
Messages are fixed categories and never interpolate source bytes, JSON,
digests, ids, refs, paths, exception text, tokens, or secret sentinels.
Exception chains are suppressed at the public operation boundary.

No raw capture, derived bytes, claim token, credential, path, or source
exception appears in repr, an error string, or a canonical artifact except the
explicit non-secret semantic fields frozen above. Claim tokens are not request
fields.

## 11. Determinism and replay

The implementation uses canonical JSON with sorted keys, compact separators,
UTF-8, and no ambient clock. All derived timestamps use canonical UTC text.
The exact same occurrence, inventory, and capture bytes produce equal result
values, equal decision-source/packet bytes, equal fact-set fingerprints, and
an equal artifact-set fingerprint across repeated calls and a fresh
interpreter.

Reordering inventory entries or capture entries does not change output.
Changing any raw capture byte changes its authenticated digest and every
derived identity that covers it, even when the parsed JSON meaning is equal.
Changing lineage, candidate identity/ordinal, cutoff, deadline, evidence
content/order/timestamp, source id, or role changes the corresponding and
downstream identities. There is no cache, retry loop, write, or side effect.

## 12. Required adversarial validation

Add a focused hermetic test module covering at least:

1. happy-path single/multi/zero-candidate production and exact c3a-to-c2a
   assembly;
2. byte-identical replay, fresh-interpreter determinism, inventory/capture
   order variance, and stable ordinal ordering;
3. captured-byte/digest tamper, invalid UTF-8/JSON, duplicate JSON keys, and
   same parsed JSON with changed bytes;
4. future, missing, malformed, date-only, naive, and non-UTC evidence times;
5. cutoff equality retained and post-cutoff evidence excluded;
6. every explicit missing-evidence and cutoff disposition;
7. top-level and nested hindsight/settlement leakage rejection, plus proof
   that no forbidden key/value occurs in any derived bytes or c2a work-plan
   bytes;
8. cross-source, cross-candidate, cross-occurrence, cross-parent,
   cross-intent, and ordinal reuse/rebinding;
9. missing, extra, duplicate, digest-conflicting, and incomplete bounded
   source inventories;
10. malformed ids, fingerprints, ordinals, cutoffs, deadlines, and exact-class
    violations;
11. direct fact-set construction, duck types, subclasses, copied/wrong
    capability, `replace`, exact-class clone, and reflective mutation failing
    before c2a routing;
12. fixed A/B packet order, distinct role-bound packet digests, and non-ready
    candidates producing no packets;
13. exception/repr/secret safety with suppressed chains;
14. AST/import/API guards proving no persistence, filesystem, network,
    provider, V2 runtime, Agent invocation, scheduler, CLI/API/Web/UI, proof,
    completion, SPAWN/COLLECT/FINALIZE, #260/#229, strategy, risk, approval,
    execution, settlement, or trading authority; and
15. all existing c1/c2a/c2b focused tests updated to use genuine producer
    facts where assembly is intended, while retaining direct-construction
    structural tests and unchanged C1/C2b semantics.

All tests use in-memory values or `tmp_path`. They must not read, move, rename,
replace, or mutate `data/` or `data/trader.db`.

## 13. Acceptance and review gate

Codex will review the exact implementation head against this ADR. PASS
requires:

- the public surface and data shapes above are exact and closed;
- captured digest authentication and bounded-inventory completeness are
  proven before a fact set exists;
- every c2a-consumed source digest addresses derived cutoff-safe,
  hindsight-free bytes rather than raw capture bytes;
- exact lineage and candidate binding prevent reuse;
- the fact set is genuine and the private handoff rejects direct construction
  or copying before routing;
- deterministic ordering/replay and all explicit unjudgeable outcomes hold;
- no later-phase or production authority is introduced;
- focused c3a plus c1/c2a/c2b tests pass;
- the full local suite required by repository policy passes; and
- self-hosted CI `focused-tests`, `v3-characterization`, and `full-suite` are
  green on the exact reviewed head.

Merge is permitted only after Codex records exact-head review PASS. The PR
must state `Behavior change: yes` and `Production behavior change: no`. After
merge, #143 and #181 must record precisely that c3a consumed authenticated
bounded-input fact production and the private c3a-to-c2a handoff, while #260,
#229, PREPARE proof/sequence-2 completion, Agent/runtime composition, later
phases, and all production/trading behavior remain unconsumed.

## 14. Codex review record

Review PASS. Codex adversarially reviewed implementation head
`52cdf06b817938b9465a433361c584804132a6e3` after Claude Code corrected the
five blocking findings from the first review: untrimmed identities,
non-finite JSON values, unsupported zero-offset timestamp spellings, raw
depth/size-hostile decode failures, and broad exception assertions at the
private capability handoff. The resulting code and test changes stay inside
the authority boundary frozen above; no persistence, runtime, later-phase,
production, or trading authority was added.

Independent validation on the reviewed implementation tree recorded 260
passing c3a/c2a/c2b/c1 tests, 260 passing adjacent repository/product-control
tests with one skip, 101 passing c3a tests under Linux Python 3.12, 15 passing
V3 characterization tests, and 468 passing focused CI-equivalent tests.
Self-hosted PR #358 checks were also green on that tree: `focused-tests`,
`v3-characterization`, and `full-suite`. This review-record-only change does
not alter the reviewed implementation tree; the required checks must still be
green on the final PR head before merge.
