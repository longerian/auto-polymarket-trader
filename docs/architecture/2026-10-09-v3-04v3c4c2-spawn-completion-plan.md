# V3-04V3c4c2 current-parent-fenced SPAWN completion

Status: **FROZEN PLAN — implemented; Codex independent review PASS**
Date: 2026-10-09
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3`, `af99334ababb5a52740d21ac9ee00d70cb4f63af` (#372)
Plan, acceptance and independent review: Codex
Concrete code/test implementation: local Claude Code, operator-configured model

## Decision

Add one isolated application service consuming an exact genuine c4c1 terminal
inventory and current parent ownership inputs. It may append exactly one
sequence-4 SPAWN COMPLETED checkpoint through the unchanged V3-04V1 writer.
This completes only the descriptor-relative acceptance boundary: it never proves
child execution, AgentResult/output validity, global completeness, or run GREEN.

Policy is closed: only NONEMPTY `all_accepted` inventories are eligible. Any
`rejected_units` inventory returns `rejected_units_blocked` with no append;
accepted effects remain represented and are not relabeled no-spawn. `empty`
returns `empty_inventory_blocked` with no append. Empty therefore remains
explicit and is not vacuous success. A future no-work/skip transition needs its
own contract; this slice neither advances nor finalizes that parent.

## Authority and module mapping

New module: `trader/application/sidecar_spawn_completion.py`.
New focused suite: `tests/test_v3_sidecar_spawn_completion.py`.
Additive exports/docstring in `trader/application/__init__.py`; narrow existing
package/Product Control/AST/API/test-set guard registrations are allowed.
This ADR and a later factual Codex review record are allowed. No other semantic
implementation changes are permitted.

c4a stays the descriptor/sequence-3 authority; c4b3b stays the sole terminal
per-unit proof verifier; c4c1 stays the sole descriptor inventory authority.
The existing occurrence repository remains the sole atomic checkpoint writer.
All predecessor application/persistence/jobs source, schemas, codecs,
migrations and semantic tests remain byte-for-byte unchanged, except strictly
additive allowlist registrations in guard tests. No new persistence generation.

Allowed imports: standard library; c4c1 public inventory/classification and its
existing private validation-only handoff; c4b3b public proof verifier/request;
public pure jobs values/projector; public pure checkpoint identity/chain helpers;
public persistence error taxonomy and record contracts needed for Protocol types.
No predecessor mint/capability or other private helper imports. No concrete
repository, connection, SQL, adapter, filesystem/network/process/environment,
provider query, dispatch, runtime, scheduler, Product Control, UI or CLI imports.

## Public contract and bounded genuine-input validation

`CompleteSidecarSpawnRequest` carries only `inventory`, positive exact-int
`expected_attempt_count`, exact UTC `occurred_at`, and nonempty bounded exact-str
`claim_token` (repr excluded). No caller-selected identity, key, evidence,
checkpoint, policy, phase, time source or retry bit. Fixed value-free repr.
Constructor and service entry both rerun all request invariants and the existing
`_validate_genuine_spawn_terminal_inventory` handoff. That handoff supplies the
bounded exact-class/canonical/lineage/capability checks from c4c1; do not weaken
or reconstruct its capability. Direct, copied, replaced, serialized, subclass,
duck, forged and nested-mutated inventories reject before port IO.

One injected Protocol exposes exactly the existing strict methods `get`,
`get_spawn_provider_attempt`, `get_spawn_provider_outcome`,
`list_spawn_provider_reconciliations`, and `append_checkpoint`. Capture/check
interfaces under fixed exception boundaries (including raising properties).
No separate read/write stores can be supplied. No lookup by arbitrary caller id.

## Durable scene and evidence

For eligible inventory, read its occurrence once. Require exact constructor-valid
occurrence, parent identity and parent value, bounded exact checkpoint tuple
(at most the existing fixed chain length), exact nested evidence/record values,
full chain validation and projector. Independently recompute parent immutable
fingerprint and each checkpoint semantic fingerprint/id using public helpers.
Do not trust a repeated digest beside changed metadata.

Bind the complete expected sequence-1/2/3 prefix as c4c1 does: sequence 1 matches
the carried PREPARE proof's id/fingerprint/keys/evidence and recomputed semantics;
its unavailable recorded time is not falsely treated as an anchored expectation.
Sequence 2 and 3 equal the complete carried records, including recorded times.
Occurrence and all immutable parent identity/fingerprint fields must match.
Current parent status/attempt/token/lease is checked independently.

At exact prefix 3 or candidate replay prefix 4, rerun unchanged c4b3b verification
once per canonical inventory proof against this same port, and require complete
equality to that genuine proof, including durable recorded times/history.
Each unit reads attempt, outcome, history once, in order; failure stops. No
inventory verifier operation is called here: c4c1 deliberately only accepts
prefix 3, whereas this writer must independently support exact prefix-4 replay.
No age/TTL, probabilistic evidence, or provider call is introduced.

Evidence reads are not an atomic database snapshot. They are safe dependencies
only because unchanged predecessor stores make authorization/original outcome
immutable and terminal reconciliation final. The actual append transaction
rechecks current parent and exact next chain cell. Do not claim that arbitrary
external database tampering between reads is prevented by an application port.

## Canonical command and persistent binding

Only at exact prefix 3 with current RUNNING parent is a new command attempted.
Target is SPAWN/COMPLETED, sequence 4, predecessor exact sequence-3 id/fingerprint.
Operation key MUST equal sequence-3 operation key (unchanged phase-pair rule).
New versioned domain-separated canonical JSON idempotency identity binds:
inventory contract/verifier version, id/fingerprint and classification; exact
occurrence/immutable parent; complete carried sequence-3 record; descriptor
contract/id/fingerprint; target phase/kind/sequence/predecessor; fixed evidence.
Validated inventory fingerprint transitively binds full canonical ordered
unit/proof/handle relation and PREPARE lineage. No delimiter or repr hashing.
Owner/token/current attempt/current occurred_at are absent from stable key.
Actual authorized attempt/time are still bound by the checkpoint fingerprint.

Fixed ordered evidence (exactly three entries):
1. inventory id / inventory fingerprint;
2. descriptor id / descriptor fingerprint;
3. sequence-3 checkpoint id / semantic fingerprint.

Every return from append must independently reconstruct all command fields,
exact record class/schema/slot/parent/predecessor/keys/evidence/attempt/time,
semantic fingerprint and id. Validate nested constructors and recorded_at.
Never accept a superficially matching opaque digest or partial record.

## State, replay and ownership matrix

Closed dispositions: `committed`, `rejected_units_blocked`,
`empty_inventory_blocked`, `inventory_or_state_mismatch`,
`not_at_spawn_intent`, `spawn_completion_conflict`, `already_advanced`,
`running_ownership_required`, `terminal_parent`,
`ownership_or_time_fence_rejected`, `current_state_changed`.
Malformed/unavailable/corrupt input is an error, not a state disposition.

Policy blockers precede IO. Missing occurrence is typed absence rejection.
Short valid prefix is not-at-intent; differing complete prefix/parent is
mismatch. Initial prefix 5+ is advancement, NEVER replay of old slot 4.
At head 4, only exact reconstruction using request's original attempt/time plus
fresh durable proof verification returns committed; different head 4 is conflict.
Replay authorizes no new write, and needs no currently valid lease, matching
existing repository semantics. Changed attempt/time cannot alias exact replay.
At prefix 3, scheduled/claimed require running ownership; completed/failed/
expired are terminal. New append uses request token/attempt/time and the unchanged
transaction requires RUNNING, exact attempt/token, scheduled_at <= occurred_at,
occurred_at < lease_until and deadline_at (equality rejects), monotonic attempt
and exact predecessor. A final authorized attempt remains valid.

Stable key permits a valid reclaim to complete the same inventory under fresh
ownership, but only its actual new attempt/time can replay the resulting row.
Initial reads are advisory; races/reclaim/expiry/advancement are fenced in the
single append transaction. At most one append call per invocation, one row total.

On typed proved-no-write checkpoint rejection/conflict: exactly one strict
resolution occurrence read, no further proof read, no second append. Exact
head-4 reconstruction may return committed (proofs were already reverified).
Otherwise return mismatch/short/conflict/status/fence/current-state-changed as
appropriate; head 5+ is current-state-changed, never historical replay.

On `SidecarStoreError` from append: exactly one strict resolution read. Only
the exact originally minted head-4 record and full prefix proves committed.
Every other successful read (including absence, unchanged prefix 3, conflicting
4, advanced 5+) raises fixed `SidecarSpawnCompletionCommitUnknown`. A failed or
corrupt resolution read remains its own typed error, never guessed success,
fence, absence, or retry. Unexpected append failure must also fail closed and
never leak raw text or trigger retries. Persistence errors are normalized to
fixed safe messages within their distinct categories; no source text/chaining.

## Result authority

Frozen result carries inventory, disposition, and checkpoint only for committed
(optional occurrence id must be derived and validated). Avoid an unnecessary
mutable parent projection in the result. Noncommitted carries no checkpoint or
mint. Committed requires one private capability bound to one original object
and a canonical immutable snapshot of all result semantics, including complete
checkpoint metadata/recorded time and validated inventory content address.
Result constructor and private validation-only handoff revalidate full matrix,
inventory and complete checkpoint. Copy/deepcopy/reduce/replace/clone, reused
capability, and reflective nested mutation cannot create usable authority.
No public mint. Fixed value-free errors/repr throughout, including hostile
source exceptions/properties. Claim is never persisted, hashed, or evidence.

## Acceptance matrix (mandatory)

| Family | Required evidence |
| --- | --- |
| Success | Nonempty multi-unit original/reconciled accepted inventory; exactly one sequence 4; unchanged provider/child/table counts |
| Policy | Mixed/all rejected and genuine empty: explicit blockers, zero reads/writes; UNKNOWN cannot produce input |
| Genuine input | Constructor and entry reject forged/copy/replace/subclass/serialization/oversized/nested mutation; zero port calls |
| Durable truth | Each attempt/outcome/history disappearance, valid foreign replacement, metadata drift, corruption/failure/uncertainty rejects before append |
| Prefix | 0-2 short, foreign 1/2/3, recorded-time drift, changed digest/id, conflicting 4, exact 4, and 5+ historical slot refusal |
| Fence | Wrong token/attempt; scheduled/claimed/terminal; lease/deadline equality; preschedule; valid reclaim/final attempt; after-read ownership/chain drift |
| Atomicity | Same/different request two-connection races; one row; one append max; no provider/query calls |
| Failure | Known rejection/conflict vs unknown commit; exact one-read resolution; before/after commit; absent/conflicting/advanced/unavailable/corrupt resolution |
| Returned row | Wrong type/slot/evidence/order/key/predecessor/attempt/time/id/hash and nested invalid records cannot mint |
| Result | Complete seal incl recorded time; object-bound authority, copy/replace/serialization/capability attacks |
| Secrecy | Hostile input/source/property/append sentinels absent from public repr/errors/rendered chains |
| Scope | Exact API/AST/import allowlist, predecessor source digests, no production call sites, no new schema |

Tests use only hermetic fake ports and isolated tmp_path stores. Required local
validation: new focused suite; predecessor chain and affected guards; all V3;
CI characterization selection; Agent fixture smoke (fixture proof only); full
suite with Windows baseline explicitly separated; changed-file Ruff/compile,
diff check. Codex independently reviews exact head, sends concrete findings to
the SAME Claude session, and alone records PASS. Implementer never self-approves.
Final exact-head Linux CI `focused-tests`, `v3-characterization`, `full-suite`
must all pass before merge to v3.

## Non-goals and lifecycle

No child DomainJobs, AgentResult/output validation, sequence 5+, parent finish,
compensation, retries, provider adapter, runtime/production call site, V2/master,
data/DB access, #260 global completeness/GREEN, #229 fairness/capacity/retry, or
strategy/research regime/calibration/risk/approval/execution/settlement change.
No production behavior change. Narrow semantic consumption: L-001 deterministic
inventory-to-checkpoint handoff; L-008 hermetic evidence; L-010 claim fencing;
L-012/L-013 distinct fail-closed categories; L-015 checkpoint/child/run separation.
Commit this ADR before implementation. After PASS/green CI merge only to v3,
update #143/#181 with consumed/unconsumed semantics and exact evidence, fast-forward
clean primary v3, delete merged feature branch, safely clean only this worktree.
If cleanup is protected, record the limitation without bypassing protection.

## Codex independent review R1 — CHANGES REQUIRED

Reviewed exact implementation `5a9daf3d8ec29559b993d968deab9945e06ba172`.
Independent focused run: 79 passed. Independent hostile-port probes reproduced
the following contract failures; implementation is not approved:

1. `_read_occurrence` converts `SidecarStoreError`,
   `SidecarOccurrenceCorruption` and `SidecarCheckpointCorruption` alike into
   `SidecarSpawnCompletionRejection`. Append also converts occurrence corruption
   into checkpoint corruption. This violates distinct typed unavailable/corrupt
   resolution and the frozen no-normalization-of-category contract. Preserve
   these exact known categories with fresh fixed messages and suppressed chaining
   at initial reads, resolution reads, and append. Malformed returned occurrence
   structures must likewise have an explicit corruption category. Unexpected
   source errors remain fixed application rejection. This correction concerns
   this module's own occurrence/append boundaries; c4b3b's unchanged public proof
   rejection remains unproven evidence and its internals must not be changed or
   introspected. Update the misleading existing 'keeps its own typed error'
   assertions (currently expecting generic rejection) and prove all read stages.
2. The durable parent `JobIdentity` constructor is not rerun. Mutating a fresh
   port-returned occurrence's `parent_job.identity.subject_id` to an equal-content
   `str` subclass is accepted and the service returns `committed`. Validate exact
   nested parent identity values using existing public pure constructors, and
   inspect other parent nested value contracts for the same omission. Prove
   equal-content scalar impostors reject before append at initial and resolution
   reads; keep every predecessor file unchanged.
3. `_validate_genuine_spawn_completion_result` accepts a caller-constructed
   zero-write `SidecarSpawnCompletionResult` with no capability at all. The
   handoff promises an exact genuine committed result. Require COMMITTED plus
   the original bound capability, and reject every noncommitted disposition,
   including a genuine zero-write service result. Pure zero-write construction
   remains allowed, but never passes this authority handoff. Include a stripped
   committed-result mutation and no-capability/clone regressions.

These are corrections inside the frozen module/file boundaries, not new
authority. Claude Code must revise in the same session and commit code/tests;
Codex will independently re-review. Also correct validation terminology:
`test_v3_agent_contracts.py` is not the five-case Agent fixture smoke command;
run the actual `scripts/run_agent_evals.py trace --cases
evals/datasets/smoke.json --traces evals/fixtures/smoke_traces.json` separately.

## Codex R1 concurrency addendum — bounded final-head confirmation

An additional independent probe against `5a9daf3` reproduced a real repository
race: initial prefix 3, a rival appends the EXACT same command then sequence 5,
then this invocation calls unchanged `append_checkpoint(command)`. Repository
replay intentionally returns the old slot 4 under head 5. The service currently
returns committed after only one occurrence read, violating this slice's strict
head-4 contract. Existing foreign-head-4 race tests do not exercise this case.

The plan's assumption that the unchanged writer also fences historical replay
was incorrect. The following narrowly supersedes the successful-return read
budget above, with no predecessor/port/schema change:

- A normal append return must first reconstruct the exact command as before,
  then make exactly one final strict occurrence read. A candidate initial-head-4
  replay must also make that final read after its per-unit proof reverification.
- Validate this final occurrence with the same complete structural and expected
  prefix checks. Only head 4 whose full record equals the candidate record
  (including recorded metadata) can mint committed. This proves head 4 at the
  last strict observation; it does not promise the head can never advance after
  return. Initial occurrence reads and append receipts alone are insufficient.
- A valid head 5+ returns `current_state_changed`, never historical success.
  Differing head 4 is completion conflict; a foreign/short valid scene returns
  the corresponding mismatch/short classification. Returned absence after a
  proven append/replay candidate cannot infer noncommit: raise commit unknown.
  Corrupt/unavailable final reads preserve their fixed distinct categories.
- Known-rejection and unknown-commit paths already have their one final strict
  resolution read; do not add another read or any additional proof read there.
  No path exceeds two occurrence reads or one append. No retry or phase loop.
- Cover exact rival command + later advancement with real second connection,
  advancement during initial replay's proof reads, changed final recorded_at,
  absent/unavailable/corrupt confirmation, unchanged normal append/replay, and
  existing uncertainty paths. Verify exact read counts/order on every branch.

Also strengthen returned-row mutation tests: the initial suite builds a record
in another independently minted scene, so even its unmodified control is foreign.
Use this SAME scene/request's real committed record, prove its unmodified control
passes, then substitute one field at a time. A test that rejects an already
foreign control is not evidence that the selected mutation is detected.

## Codex independent review R2 — one residual nested-value correction

Re-review of `1f8e789d5dda1a223dd295f92c108d058571d714` confirms the
original R1 reproductions and exact-command/head-5 race are corrected. The race
now returns current-state-changed with two occurrence reads and one append.
One residual instance of R1's complete nested-parent contract remains blocking:

After genuine completion, fail the parent through the real job repository, then
take its strict occurrence snapshot and mutate ONLY
`parent_job.error_classification.error_class` to `"not-an-error-enum"`. An injected
port returning that snapshot still obtains COMMITTED on exact replay.
`DomainJob.__post_init__` checks the ErrorClassification object's class but does
not rerun its constructor, so the new validator still admits malformed nested
durable truth. Require the exact optional public `ErrorClassification` value and
rerun its public constructor inside occurrence-corruption normalization; both
error_class and error_scope must remain their real enum values. Keep valid
terminal-parent replay working. Add same-scene regressions for initial,
confirmation and resolution reads with malformed nested error values and a
passing valid terminal control. No predecessor change or new authority is needed.

Codex review remains CHANGES REQUIRED until this narrow residual is corrected
by the same Claude session and independently rechecked.

R2 category audit addendum: the unchanged real occurrence reader also propagates
`JobSnapshotCorruption` and `JobEventCorruption` from `_prove_job_row`; they do
not inherit the sidecar corruption classes. An isolated real-store probe with
an invalid parent `jobs.input_hash` produces JobSnapshotCorruption directly but
is still relabeled SidecarSpawnCompletionRejection by c4c2. Preserve these two
known parent corruption categories with fresh fixed messages at own occurrence
reads and append, including resolution/final confirmation. They are durable
corruption, not unexpected runtime failures or commit-uncertainty evidence.
Use explicit known classes, not arbitrary exception subclass reconstruction.
Add genuine parent-corruption coverage and per-class error/read-count checks;
this finishes R1's existing category contract without changing predecessor code.

## Codex final independent review — PASS (2026-10-10)

Codex independently reviewed exact implementation head
`528f6700c3c1b549666bb2cef610c47f6405a49b` and records **PASS**.
Claude Code used the operator-configured model in the same session for the
initial implementation and every correction. The implementer did not self-approve.
Implementation commits: `5a9daf3`, `826a1c8`, `1f8e789`, `ff9ee08`, `528f670`.

All R1/R2 findings and both audit addenda are closed. Independent probes confirm
that known read/append corruption categories remain distinct and secret-safe;
malformed nested parent identity/error values reject; only the original genuine
committed result passes its authority handoff; and an exact rival completion
followed by sequence 5 cannot return historical success. Normal append and
initial replay require the final strict head-4 observation and complete record
equality; failure resolution still performs only its one read. Each invocation
has at most two occurrence reads and one append, with no retry. Genuine valid
terminal-parent replay still succeeds and rejected/empty inventory still blocks.

Independent validation:

- Final-head focused/adversarial suite: **117 passed**.
- Final-head separate review probes reproducing R1/R2/race findings: **12 PASS**.
- Final-head all V3 suites: **4881 passed, 10 skipped**.
- Final-head Windows-compatible characterization: **15 passed**.
- Final-head actual Agent fixture smoke: **5/5 PASS**, fixture evidence only.
- Changed-Python Ruff, compile, diff check and file/import/API boundary review:
  PASS. Predecessor digest guards PASS; no predecessor source/schema changes.
- Windows-executable full review run (started on `1f8e789`, before the R2
  corrections): **7319 passed, 15 skipped, 18 failed**; four known POSIX-only
  collection modules excluded. Every one of the 18 failed test ids was then
  independently reproduced on an isolated Git archive of the exact `af99334`
  baseline under the same host settings. These are existing Windows path,
  newline/hash, locale, temporary-path or fcntl limitations, not a green Windows
  full-suite claim. Final-head focused and all-V3 runs above validate R2.

Reviewed final source blobs: application
`f8817cfe41979a1aac5234d2bdbe0ee4454b94a8`, focused tests
`e0919c8a574a4a4d334520efbb3e8a4ca458483c`.
This review-record change is documentation only. Final PR-head Linux
`focused-tests`, `v3-characterization` and `full-suite` must all pass before
merge to v3; no production/V2/trading, child-job/output, #260 or #229 authority
is included in this PASS.
