# V3-04V3d1 child-job specification foundation

Status: **FROZEN PLAN — implementation pending**
Date: 2026-10-11
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `8465b39b4fdc48c57863c7e87a033055e74ce29c` (#381)
Plan, acceptance, independent review: Codex
Concrete code/test implementation: local Claude Code, operator-configured model

## Decision and authority boundary

Add one pure, bounded projection from **one exact genuine c4c2 COMMITTED
result** to an ordered tuple of prospective child-job specifications, one per
canonical c4a descriptor unit. The c4c2 result must contain the exact genuine
c4c1 nonempty `ALL_ACCEPTED` inventory and its sequence-4 SPAWN COMPLETED
checkpoint. Every projected unit binds the corresponding genuine c4b3b
`ACCEPTED` proof's justified external handle. No caller supplies, filters,
reorders, or overrides units, proofs, handles, identity, or source checkpoint.

The output is **pure data, not authority to create a job**. No `DomainJob` is
constructed, written, claimed, scheduled, admitted, started, retried, or
completed. No child `AgentTask` or Agent result is constructed or validated.
The source c4c2 checkpoint says only that provider spawn was accepted for the
descriptor; it does not prove child execution, output validity, global
completeness, parent success, or run GREEN. An accepted external handle is an
opaque provider correlation value, not semantic success or a callable
capability.

This slice deliberately does **not** choose `scheduled_at`, `deadline_at`,
`max_attempts`, capacity/admission, retry, or child lifecycle. V3-02 requires
these before a `DomainJob` can exist. A later separate slice must decide how
to materialize a job and must re-prove this exact source; it cannot treat a
copied specification as a write authorization.

## Module and public contract

New isolated module `trader/application/sidecar_child_job_spec.py`; one focused
suite `tests/test_v3_sidecar_child_job_spec.py`; additive public exports in
`trader/application/__init__.py`; narrow guard registrations; this ADR and
later factual review record. No predecessor semantic source/test edits, no
schema or migration, no persistence or runtime composition.

The public entry is a single pure `project_sidecar_child_job_specs(completion)`
function. It returns an exact tuple of exact-class frozen/slots
`SidecarChildJobSpec` values in the descriptor's one-based ordinal order. A
spec carries:

- a versioned contract marker and canonical `spec_id`/`spec_fingerprint`;
- the **prospective** V3-02 `JobIdentity` for the child, using fixed
  `job_type = "daily_review.sidecar.child"`, `subject_type = OCCURRENCE`, and
  `subject_id = occurrence_id`; `job_id` and `idempotency_key` are separately
  domain-separated, versioned, content-addressed values derived by this module;
- exact occurrence/parent identity and immutable fingerprint, descriptor and
  inventory identities/fingerprints, and complete sequence-4 checkpoint
  identity/fingerprint (including the recorded checkpoint semantics in the
  spec fingerprint); no claim token or current parent lease state;
- the exact c4a unit descriptor (its ordinal, work-item/task, task-spec digest,
  route, blind-packet, and ordered output expectations) and exact c4b3b proof
  identity/fingerprint;
- the one exact justified accepted external handle from that proof.

The spec is a prospective identity/input-correlation value. It carries no
`DomainJob` schedule, deadline, attempts, lease, status, `input_ref`/`input_hash`
claim that an artifact is dereferenceable, output evidence, error classification,
or runtime reference. This avoids inventing a job envelope or pretending that
a c4a digest is a materialized job input. Future job creation must define its
own evidence mapping and verify it before persistence.

Canonical JSON uses explicit domain/version tags, sorted keys and fixed
encoding, never `repr`, delimiter concatenation, or Python object hash. The
identity/fingerprint input binds the exact occurrence/parent, c4a descriptor,
c4c1 inventory, c4c2 checkpoint, unit, proof, accepted handle, fixed job type,
and subject. Use distinct domains for `job_id`, `idempotency_key`,
`spec_fingerprint`, and `spec_id`. The checkpoint's semantic fields, including
attempt/time/evidence and `recorded_at`, are bound in the spec fingerprint even
if its own fingerprint/id already bind them; do not trust an unchanged digest
beside reflectively changed metadata. There is no clock, randomness, global
registry, provider lookup, or mutable counter. The same exact genuine source
reprojects byte-identical identities/specs; a different unit, handle, proof,
descriptor, inventory, checkpoint, or occurrence cannot alias it.

Constructors and entry recheck exact built-in types and complete nested
constructor invariants. Entry invokes c4c2's existing private validation-only
`_validate_genuine_spawn_completion_result` handoff, not a new mint or an
independently reconstructed capability. The spec constructor verifies its
own canonical identities and the V3-02 `JobIdentity` matrix, but makes **no
claim to prove source genuineness**: direct construction/copy remains harmless
pure data. Downstream code may use a spec only after independently validating
the original genuine c4c2 result and exact full projection equality.
Reject forged/subclass/copied/replaced/serialized/mutated c4c2 results before
projection, including a genuine zero-write result, a stripped or reused
capability, and nested c4a/c4c1/c4b3b/checkpoint changes. Exact bounded
inventory/descriptor cardinalities from c4c1 remain in force; no truncation.

All public `repr` and rejection text must be fixed and value-free. Do not render
claim tokens, task/packet/output material, provider handles, IDs/digests,
source exception strings, paths, credentials, or hostile sentinels. Suppress
exception chaining at the new boundary. No source/property exception should
partially return a tuple. The projector performs zero port calls and zero IO.

Allowed imports: standard library, public pure V3-02 `JobIdentity` and
`JobSubjectType`, public c4a descriptor/unit values, c4b3b proof disposition,
c4c1 classification/inventory values, c4c2 committed result/disposition plus
its existing private validation-only handoff, and pure checkpoint value
validation helpers needed to bind the complete record. No private predecessor
mint/capability helper, concrete repository, SQL, schema, Agent/Gateway,
adapter, network/process/filesystem/environment/current-time IO, Product
Control, Prefect, scheduler, UI, CLI, or V2 import.

## Acceptance matrix

| Family | Required proof |
| --- | --- |
| Valid projection | Multi-unit original and reconciled accepted proof scene yields exactly one spec per unit in canonical order; each handle/proof and sequence-4 source binds exactly |
| Identity | Exact replay stable; separate domains and versioning; changing any bound unit, handle, proof, descriptor, inventory, checkpoint metadata, parent, or occurrence changes/rejects identity; no accidental duplicate `job_id` or idempotency key |
| Input authority | Noncommitted/zero-write, empty/rejected inventory, forged/copy/replace/subclass/serialized/mutated c4c2 or nested predecessor cannot project |
| Pure value | Direct spec construction/copy grants no source authority; constructor rejects inconsistent `JobIdentity`, ordinals, nested values, hash/id, handle, and spec fields |
| Secret safety | Hostile values/exceptions/properties never appear in repr/error/rendered chain; no partial output |
| Scope | AST/import/API/source-digest guards prove no DomainJob creation/store/transition, admission/deadline/capacity/retry, Agent call/result/output validation, sequence 5+, parent finish, or IO |
| Regression | Focused new suite, predecessor c4a/c4b3b/c4c1/c4c2 and V3-02 tests, all V3, characterization, Agent fixture smoke (fixture evidence only), full suite, changed-file Ruff/compile/diff checks |

All tests are hermetic and use existing fixed fixtures or isolated `tmp_path`;
they never access `data/` or the live DB. Codex independently reviews the
exact implementation head and sends findings to the **same Claude session**
until Codex records PASS; implementer cannot self-approve. Only after PASS,
required local validation, and exact-final-head Linux CI `focused-tests`,
`v3-characterization`, and `full-suite` all green may this PR merge to `v3`.

## Explicitly unconsumed

Child `DomainJob` creation/persistence, scheduling/admission/deadline/capacity/
retry (#229), child Agent execution, `AgentResult`/output verification,
sequence 5+, COLLECT/FINALIZE, parent completion, #260 global completeness or
GREEN, concrete adapters, Product Control/Prefect/scheduler/UI/runtime,
production/V2/master/cutover, and every strategy/research-regime/calibration/
risk/approval/execution/settlement/trading semantic. No production behavior
change. Update #143/#181 with this narrow consumption and exact evidence after
merge; do not close either parent issue.

## Codex independent review R1 — CHANGES REQUIRED

Reviewed exact implementation head `7380795452b2eceb3bd28ae6c230cbc165dfe38f`.
Codex independently reproduced two constructor failures in hermetic genuine
c4c2 scenes; neither is covered by the initial focused suite:

1. `dataclasses.replace(spec, accepted_external_handle="\ud800")` raises raw
   `UnicodeEncodeError` during canonical UTF-8 hashing. The pure-value
   constructor must reject malformed Unicode with a fixed value-free error and
   suppressed chaining. Do not relax accepted genuine-handle binding or change
   predecessor encoding. Cover the direct constructor and any projector
   boundary where canonical serialization can fail.
2. Copy a genuine unit/output, reflectively set one output's
   `output_contract` to empty, recompute the unit/spec fingerprints and job
   identities, and construct a spec. The constructor accepts it because it
   reruns `SidecarSpawnUnitDescriptor.__post_init__` but never reruns each
   `SidecarPrepareOutputExpectation.__post_init__`. Require exact nested output
   classes and complete constructor validation before hashing; cover a
   self-consistently rehashed invalid nested value as well as stale-digest
   mutation.

These are corrections within the frozen new module/test surface. Claude Code
must implement and test them in the same session. Codex will re-review the
new exact head; the implementation is not approved yet.

## Codex independent review R2 — CHANGES REQUIRED

R1 corrections at `1a097c284402a267be7b2fe770e6f75c80b34f60` close both
original reproductions: malformed Unicode and a self-consistently rehashed
invalid nested output now reject with fixed value-free errors. A further
independent constructor probe found one internal binding gap: replace a valid
spec's `parent_job_identity` with a valid `JobIdentity` whose `job_type` is an
unrelated value and whose `subject_id` is a foreign occurrence, then recompute
the spec fingerprint, prospective job id/key and spec id. The constructor
accepts it because the checkpoint check binds only the parent `job_id`.

The pure spec need not prove source genuineness, but it must preserve its own
sidecar parent/occurrence matrix. Require the exact public
`DAILY_REVIEW_SIDECAR_JOB_TYPE`, `JobSubjectType.OCCURRENCE`, and
`parent_job_identity.subject_id == occurrence_id` inside the spec constructor,
before canonical hashing. Add a self-consistently rehashed foreign-parent
regression and keep the c4c2 genuine handoff unchanged. This correction stays
within the new module/test surface; no new job or persistence authority.

## Codex independent exact-implementation-head review — PASS

Reviewed implementation head `e7e1f6a` after R1/R2 corrections in the same
Claude Code session. Codex records **PASS** with no remaining blocking finding;
the implementer did not self-approve. The original R1 Unicode and
self-consistently rehashed invalid-output probes now produce fixed value-free
rejections with no exception chain. The R2 self-consistently rehashed foreign
parent probe now rejects each job-type, subject-type, and subject-id mismatch.

The exact diff adds only the pure c4d1 projector/value, additive package
exports, focused tests, narrow guard registrations, and this ADR. No
predecessor semantic source, V3 store/schema, V2/production path, `data/`,
DomainJob creation/transition, provider call, Agent call/result, scheduling,
capacity/retry, sequence 5+, parent finish, #260 GREEN, #229 policy, or
trading semantic changed. Codex independently ran every `test_v3*.py` test on
the reviewed implementation head: **4,972 passed, 10 skipped**. Changed-file
Ruff, compilation and diff checks passed. Claude Code's focused suite had
91 passed and its affected predecessor/jobs/guard selection had 664 passed,
8 skipped. Agent fixture smoke was 5/5 on the first implementation head;
it remains fixture evidence only. The Windows full-suite baseline run on the
first implementation head had 7,416 passed, 15 skipped and 17 platform
failures, all reproduced on exact predecessor `8465b39`; no green Windows
full-suite claim is made. Final PR-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` remain mandatory merge gates.
