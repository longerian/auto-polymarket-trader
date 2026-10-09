# V3-04V3c4c1 descriptor-scoped terminal-proof inventory

Status: **FROZEN PLAN; implemented; Codex independent review PASS**
Date: 2026-10-08
Parent: #143; semantic-port ledger: #181
Base/target: `v3` at `8e6157798e8aa898b7a53bf64b4282cfcfb0800c`
Predecessor: V3-04V3c4b3b / PR #371
Plan and independent review: Codex (GPT-6)
Implementation: Claude Code, operator-configured model

## Decision and rejected-unit policy

Add one isolated read-only inventory verifier. Its input is one genuine c4a
COMMITTED result (therefore exactly one complete canonical descriptor and its
sequence-3 intent), and an exact bounded tuple containing one genuine c4b3b
terminal effect proof per descriptor unit. A caller's list, count, boolean,
descriptor reconstruction, or proof fingerprint alone establishes nothing.

The closed inventory classification is `all_accepted`, `rejected_units`, or
`empty`. Any REJECTED unit **blocks successful SPAWN completion eligibility**.
The verifier may still return the verified complete terminal inventory with
`rejected_units`; that classification preserves accepted units and their exact
handles alongside rejected units without handles. It must not call a mixed
inventory descriptor-wide no-spawn: some effects were accepted. An entirely
rejected inventory also remains `rejected_units`. No retries, compensation,
terminal parent transition, or failure checkpoint is inferred.

`empty` explicitly means the genuine committed bounded descriptor contains no
units and the proof tuple is empty. It is not vacuous accepted success or a
completion recommendation. A later append plan must decide its treatment.
`all_accepted` means only all exact descriptor units have accepted effect
truth. No classification appends sequence 4, grants dispatch, proves child
success, implies AgentResult validity, #260 global completeness/GREEN, or #229.
UNKNOWN never counts: a missing terminal proof rejects the whole inventory.

## Inputs, validation, and exact lineage

New module: `trader/application/sidecar_spawn_terminal_inventory.py`.
Public request: `VerifySidecarSpawnTerminalInventoryRequest` with only
`spawn_intent_result` and `proofs`. No scene, route, packet, output, unit-count,
policy, time, status, handle, fingerprint, or identifier override is exposed.

Request construction and verifier entry both:

1. Reject wrong/subclass/duck/container types before inspecting their values.
   Apply fixed cardinality limits before recursive predecessor validation:
   64 descriptor units, 64 proofs, 64 outputs per unit; history remains the
   predecessor's maximum of 8. Related c4a manifest work-item/task containers
   must also be bounded before replaying its constructor. Existing predecessor
   scalar/canonical-byte bounds remain in force. Inputs over these local
   limits reject, never truncate or split. These are verification bounds,
   not admission/capacity policy and do not change predecessor contracts.
2. Require exact c4a result class, COMMITTED, and rerun its complete constructor
   and object-bound capability checks. Revalidate exact descriptor, every unit,
   and nested output constructors, including fingerprints, ids, ordinals,
   route/packet derivation, ordered output contracts and schema digests.
3. Require exact tuple and one genuine c4b3b proof per unit. Use only its
   existing private `_validate_genuine_spawn_effect_proof` validation handoff;
   never import/reconstruct/reuse predecessor mint tokens or capabilities.
4. Independently compare every proof's authorization/provider-request scene
   to this c4a result: occurrence; all parent identity fields and fingerprint;
   sequence-3 checkpoint id/fingerprint/operation/idempotency; descriptor
   contract/id/fingerprint/count; global/work-item/task ordinals; unit
   id/fingerprint; work-item id/digest; task id/spec digest; route id/digest;
   blind-packet id/digest; and exact ordered output id/contract/schema tuple.
   The predecessor proof revalidation binds the remaining c4b1, c4b2, and
   c4b3a request/authorization/outcome/history/time semantics transitively.
5. Reject missing, extra, duplicate, foreign, conflicting, forged, copied,
   mutated or aliased proofs. Two equal genuine replay objects for one unit
   are still duplicates. Reject repeated accepted handles across units even
   when a fake read source supplies independently valid per-unit scenes.
6. Canonicalize input permutation to descriptor ordinal order after proving
   exact set equality; never silently deduplicate. Stable ordering applies
   equally to accepted/rejected subinventories and canonical identity.

## Read-only source and freshness meaning

The injected Protocol exposes only the existing four strict read methods:
`get(occurrence_id)`, `get_spawn_provider_attempt(provider_idempotency_key)`,
`get_spawn_provider_outcome(authorization_id)`, and
`list_spawn_provider_reconciliations(authorization_id)`.

After complete prevalidation, read the occurrence exactly once. Require exact
constructor-valid occurrence/parent/checkpoint values; the current chain must
end at exactly sequence 3 and match the complete expected prefix, including
PREPARE intent, PREPARE completion, and the exact c4a SPAWN intent. Revalidate
nested records and the canonical continuation projection to reject malformed
chains. Absent, shorter, advanced, foreign, conflicting or corrupt state
rejects before proof reads. Compare immutable parent identity/fingerprint;
current parent status/attempt/lease is deliberately not execution authority.

Then, in descriptor order, invoke the unchanged c4b3b verifier once per proof
against this same source, using the carried exact expected attempt/outcome
pair. It performs its three strict reads, reruns terminal/history validation,
and returns a fresh genuine proof. Require complete semantic equality,
including content address and recorded times, with the supplied proof. Any
read failure, missing/different row, changed history, corruption, or reported
commit uncertainty rejects with no inventory and no retry. Use the freshly
verified proofs in the output. Empty inventory performs only the occurrence
read. No provider/query/mutation port is called.

Stale means a mismatched/advanced durable scene or evidence differing from
these strict reads. Immutable terminal evidence does not expire by age; there
is no clock, TTL, owner token, or invented age policy. These separate reads
are advisory observations, **not an atomic snapshot or current-parent fence**.
Concurrent advancement after the occurrence read is not preventable here.
An inventory retained after return is historical proof only. A future writer
must independently recheck current parent/chain and transactionally fence its
append; no inventory alone grants that authority.

## Result, identity, replay, and capability

`SidecarSpawnTerminalInventory` is an exact frozen service-minted value with
contract version, genuine c4a result, proofs in canonical descriptor order,
derived classification, inventory fingerprint/id, and a private object-bound
capability excluded from comparison/hash/repr. Counts or derived subset
properties, if exposed, are computed from verified proofs, never inputs.

Domain-separated versioned canonical JSON (sorted keys, compact separators,
UTF-8, no NaN) binds the full immutable occurrence/parent/intent/descriptor
scene and complete canonical ordered unit-to-proof relation, including proof
id/fingerprint/source/disposition/justified handle. Content addresses may
transitively bind predecessor payloads only after all constructors and
relations independently revalidate. Separate id and fingerprint domains are
mandatory. No repr/delimiter hashing, mutable parent projection, input tuple
order, capability identity, current time, or incidental read time participates.

Result constructor and a private validation-only handoff rederive the full
matrix, canonical ordering, classification and identities; an immutable seal
binds all public semantics to one exact original result object. No direct
construction, clone, replacement, subclass, copy/deepcopy, pickle/reduce,
serialized reconstruction, copied/reused capability, or reflective nested
mutation may pass that handoff. Do not weaken predecessor capabilities.
An unchanged replay may mint a different genuine result with equal content
address; this is repeatable read-only proof, never single-use write authority.

Every new public repr and rejection is fixed and value-free. Boundary errors
suppress source exception chaining and distinguish invalid input, inventory
mismatch, stale/absent scene, and unproven durable evidence as fixed categories.
No raw payload, key/id/digest, handle, route/packet/output, URL/path, SQL,
token, credential, or hostile value may be echoed. No parser/decoder is added.

## File and authority boundaries

Allowed: this ADR/review record; the one new application module and focused
`tests/test_v3_sidecar_spawn_terminal_inventory.py`; additive exports/docstring
in `trader/application/__init__.py`; narrow package/Product Control/AST/API/
test-set guard registrations needed to recognize that isolated module.

Imports: standard library; c4a public pure contracts; c4b3b public contracts,
verifier and its existing private validation-only handoff; existing public
pure job/projector and c4b2/c4b3a record contracts needed for source typing.
No other predecessor private functions or operations may be consumed.

All predecessor source files, repositories, codecs, schemas, migrations,
fixtures and semantic tests remain unchanged. No new database generation is
needed. No writes, raw SQL/connections, concrete repository import, provider
or reconciliation call, adapter, IO, retry, scheduler, Product Control,
Prefect, UI, CLI, V2, production, data directory, strategy, research regime,
risk, approval, live execution, settlement or trading behavior is authorized.

## Acceptance and adversarial review

Hermetic real predecessor scenes plus fake strict-read wrappers must cover:

- multi-unit all accepted, all rejected, mixed, terminal original/reconciled
  combinations, and explicit genuine empty descriptor;
- missing/duplicate/extra proofs, count-only tricks, tuple permutations and
  stable canonical identity, equal replay objects duplicated in one input;
- every lineage field family above, cross-descriptor/cross-occurrence,
  self-consistent foreign records and handles, output order/schema drift;
- stale advanced/short prefix, bad parent/prefix/intent, absent store rows,
  wrong-valid rows, conflicting/post-terminal history, UNKNOWN, corrupt and
  failed reads, reported commit uncertainty, exact read counts/order and stop;
- cardinality boundaries, bool integers, exact-class/subclass/duck inputs,
  hostile sentinels, nested mutation, and result/predecessor capability attacks;
- same-content replay with separate genuine objects, no hidden consumable
  authority, and no change to checkpoint/provider-call/table counts;
- AST/import/API/no-production-call-site guards and predecessor digests.

Validation: focused inventory suite; complete c4a/c4b1/c4b2/c4b3a/c4b3b chain;
affected guards; all V3 tests; CI characterization selection; Agent fixture
smoke (fixture evidence only); full suite with known Windows baseline separated;
changed-file Ruff, compile and diff checks. Codex independently reviews exact
implementation head, returns blocking findings to the same Claude session, and
alone records PASS. Required final-head Linux `focused-tests`,
`v3-characterization`, `full-suite` must be green before one PR merges to `v3`.

## Semantic accounting and lifecycle

Consumed narrowly: L-001 deterministic descriptor-relative terminal inventory;
L-008 hermetic adversarial evidence; L-012/L-013 distinct absent/unresolved/
conflicting/stale/corrupt/unavailable truth; L-015 intent, original outcome,
reconciliation, unit proof, inventory, checkpoint and child success separation.
Unconsumed: sequence-4 append, child DomainJobs/AgentResult/output semantics,
#260 global completeness/GREEN, #229 fairness/capacity/retry, concrete adapters,
runtime/production and all trading/research/approval semantics.

Commit this plan before Claude implementation. Following PASS and green CI,
merge only to v3, update #143/#181 factually, fast-forward the clean primary v3
checkout, safely remove the merged feature branch and deregister only this
task worktree. Do not touch master or any data directory.

Next separate boundary: V3-04V3c4c2 current-parent-fenced sequence-4 append,
with exact inventory policy/evidence, replay and commit-uncertainty semantics.
It must preserve rejected-unit blocking and explicitly decide empty inventory
treatment; child-job creation remains separate.

## Codex review R1: changes required

Independent review of `4b91e540021ce016d3a595052f8b42d30ef1845e` found
blocking gaps despite all 49 focused tests passing:

1. A fake strict source can replace the authorized attempt count or occurrence
   time on any of the three checkpoint records while keeping its old digest
   and id; the verifier still mints `all_accepted`. Record constructors and
   the continuation projector do not recompute checkpoint hashes. Sequence-2
   and sequence-3 recorded-time substitution also passes instead of matching
   the exact carried predecessor records. The parent snapshot must likewise
   reconstruct its immutable fingerprint, not just repeat the expected string.
2. Nested descriptor outputs are not constructor-revalidated: changing an
   output schema digest to an equal-content string subclass still mints an
   inventory. The frozen exact-type/nested-constructor contract requires
   independent validation, not only inherited constructor calls. In addition,
   the proof tuple is traversed before its length limit is checked; relevant
   nested task/proof output/history containers need bounds before traversal.
3. A source whose `get` property raises a sentinel exception leaks that source
   text from verifier construction with unsuppressed chaining. All interface
   capture/validation and construction boundaries must preserve fixed errors.

Narrow plan clarification, frozen before the correction invocation: the new
module may additionally import existing **public pure** checkpoint helpers
`daily_review_sidecar_parent_fingerprint`,
`sidecar_checkpoint_semantic_fingerprint`, `derive_sidecar_checkpoint_id`, and
`validate_sidecar_checkpoint_chain` from
`trader.persistence.sidecar_checkpoint`, and public pure predecessor value
classes strictly needed for exact-class nested revalidation. No decoder,
repository, SQL, schema, private mint, or predecessor operation is allowed.
This avoids duplicating the existing canonical identity algorithms. Compare
the complete available sequence-2/3 records (including recorded times), and
recompute sequence-1 semantics/id plus its existing proof-bound fields;
sequence-1 recorded time is not carried by c3b and is not falsely claimed as
an anchored expectation. Current mutable ownership remains outside authority.

Claude Code must correct these findings in the same implementation session,
add adversarial regressions, and return the exact correction head to Codex.
Review is **CHANGES REQUIRED**, not PASS.

## Codex review R2: remaining corrections

Independent re-review of `cc0041814e89ce600503878eba2a066c3234ce4c`
confirms rejection of all eight previously unbound checkpoint substitutions
(all three attempt/occurrence-time changes and sequence-2/3 recorded-time
changes), and confirms fixed source-property errors. Two residual findings
still require correction:

- After a genuine inventory is minted, mutating either carried sequence-2/3
  `recorded_at` by one microsecond still passes the inventory's private
  validation handoff. Its capability stores aliased predecessor objects and
  its canonical payload omits this immutable metadata. Bind the complete
  available sequence-2/3 records in the inventory canonical snapshot, including
  recorded times, and validate their exact nested constructors at the handoff.
  This is persisted metadata, not an incidental read time or current-owner
  policy. Do not add sequence-1 metadata that the predecessor does not carry.
- A carried proof with 65 provider-request outputs reaches the delegated
  c4b3b handoff before a local bound check. Check the proof's nested provider
  request and history-request output tuples before delegation, using exact
  value types and the existing local output bound, then rerun nested output
  constructors. Bound the occurrence checkpoint tuple before traversing it.
  Oversized inputs must fail before a spy predecessor validator is invoked.

These are corrections to the existing frozen immutable/bounded contract;
no new authority, file surface, persistence, or predecessor change is allowed.
All R1 regressions remain mandatory. Codex review remains **CHANGES REQUIRED**.

## Codex final independent review: PASS (2026-10-09)

Codex (GPT-6) independently reviewed implementation head
`3ba061cfe4179fe32521dc5d994db5ae64bc032d` and records **PASS**.
Claude Code, using the operator-configured model, implemented the initial
slice in `4b91e54` and corrected both review rounds in `cc00418` and `3ba061c`.
The implementer did not self-approve.

Independent adversarial probes confirmed all eight checkpoint substitutions
now reject, both carried checkpoint recorded-time mutations fail the inventory
handoff, oversized nested proof outputs reject before predecessor delegation,
and source-property failures remain fixed and secret-safe. Genuine replay and
input permutation retain the same content address. Code review confirms exact
descriptor-wide membership and lineage, accepted/rejected separation, rejected
completion blocking, explicit empty semantics, canonical record/proof binding,
and object-bound capability validation. No remaining blocking finding exists.

Validation evidence on the final implementation:

- Independent focused inventory/adversarial suite: **70 passed**.
- Implementer predecessor chain plus affected guards: **480 passed, 1 skipped**.
- Implementer all V3 tests: **4764 passed, 10 skipped**.
- Independent Windows-compatible V3 characterization: **15 passed**.
- Independent Agent fixture smoke: **5/5 PASS**, fixture evidence only.
- Independent full Windows-executable suite: **7219 passed, 15 skipped,
  17 failed**. The failures match the documented unchanged Windows
  path/locale/POSIX baseline; four known `fcntl` collection modules were
  excluded on this host. This is not claimed as a fully green Windows run.
- Independent Ruff and compile on every changed Python file, diff check,
  public API/import/scope review, and predecessor digest guards: PASS.
- The independently tested module/test blobs exactly match the final commit:
  `419170cca6dda4bf088486d34e01beea9849d336` and
  `cc1ac66a4488bc488d5b5018691fe30ed741f3a1` respectively.

This documentation-only review record does not change the reviewed code.
Required Linux checks `focused-tests`, `v3-characterization`, and `full-suite`
must all pass on the final PR head before merge to `v3`. Sequence-4 append,
child jobs, #260/#229, production/V2 and every trading semantic remain outside
this PASS and outside the delivered authority.
