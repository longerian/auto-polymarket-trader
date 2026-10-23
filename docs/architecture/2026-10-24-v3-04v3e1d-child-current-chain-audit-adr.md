# V3-04V3e1d same-view child current-chain audit

Status: **FROZEN CODEX PLAN — implementation pending**
Date: 2026-10-24
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `33dd8ebdaebf9c931df39262a719a1cdeae4f179` (PR #466)
Plan, boundaries, acceptance criteria, and independent exact-head review: Codex
Concrete file/code/test implementation and revisions: Claude Code, operator-configured model

## Decision

Extend the existing V3-04V3e1c occurrence-scoped, read-only PREPARE/SPAWN
audit by reading the current child `jobs` projection and each child's complete
bounded `job_transition_events` chain in the **same SQLite `BEGIN`/`COMMIT`
read transaction** that reads and independently validates the complete e1c
binding batch. A positive classification means only that, in this one
completed snapshot, every child in the independently re-derived complete
binding batch has a structurally valid current projection and chain anchored
at the binding's exact initial `SCHEDULED` snapshot.

The existing e1c public audit already has the right independent source: its
occurrence argument selects scope only; the application rebuilds the child
binding batch from validated PREPARE/SPAWN/provider/checkpoint facts and does
not trust a caller-supplied c4c2 completion. Preserve that arrangement. Do
not route this audit through the old d3c3 or d3c4a public entry points: d3c3
requires a genuine c4c2 completion, and d3c4a's caller-supplied completion is
not a trust anchor for this audit. Reuse their existing strict pure codecs,
shape fences, canonical event/kernel checks, and anchor/continuity/head
validation only after the e1c scene has independently derived the bindings.

The result is **one-snapshot child current-chain structural evidence only**.
It does not prove child-input publication bytes/content root, currentness
after commit, schedulability, claim/lease authority, Agent invocation,
provider activity, output validity or acceptance, delivery, child success,
parent completion, occurrence/global completeness, GREEN, or permission to
continue work. A writer may commit before or after the snapshot. The
runtime-profile trust anchor remains undecided and fail-closed. This slice
creates no production caller or operational response.

If the exact d3c3/d3c4a pure V3-02C1/C2 contracts cannot be reused without
using either predecessor's completion object as trust, weakening a decoder,
or duplicating a codec/validator, stop after committing this ADR and a
redacted characterization of the capability boundary. Do not manufacture a
positive proof.

## Read design and transaction boundary

- Extend only the existing private
  `SidecarPrepareSpawnAuditReadRepository.read_durable_prepare_spawn_audit_scene`
  and its frozen scene representation. The first occurrence-scoped SELECT
  starts the one read snapshot. Keep occurrence registration, parent
  projection and full bounded event ledger, checkpoints, manifest, spawn and
  provider evidence, binding scalar/BLOB preflight and complete binding rows,
  plus every referenced child projection and complete bounded child event
  ledger inside that one transaction through COMMIT.
- Read child rows only after the complete binding batch has been fetched and
  the repository has performed its existing local structural checks. For
  each selected binding child id, read exactly one current `jobs` projection
  and its ordered event rows; reject a missing projection. Do not use an
  unbounded join/cross-product. Keep read order deterministic by binding unit
  ordinal and child event sequence. Bind all values; interpolate only fixed
  SQL identifiers and clauses.
- The persistence scene carries immutable, fixed-repr decoded child scenes
  paired in exact order with the complete binding rows. Reuse V3-02C1's
  `decode_job_snapshot`, V3-02C2's `decode_job_transition_event`, and
  `validate_transition_chain`; no weaker persistence codec. In the
  application composition, after e1c has independently reconstructed and
  compared the full binding batch, correlate each child scene to that
  verified binding and reuse d3c3's strict initial-snapshot decoder,
  exact nested scalar/class fence, canonical event fingerprint and
  transition-kernel replay, plus its anchored chain/head checks. A valid
  empty event ledger is allowed only when the current projection equals the
  exact initial `SCHEDULED` `DomainJob` decoded from that binding.
- The application must validate the *whole* verified batch before any
  child-chain positive classification. Missing/partial binding batches retain
  e1c's missing-registration observation and read no child jobs. Once a
  binding row exists, a missing child projection, malformed/present corruption,
  cross-wire, over-limit history, or application comparison failure is
  fail-visible corruption; never return a partial observation.
- The reader and application composition remain private/additive except for
  the existing e1 audit's result classification and exported observation.
  No predecessor public reader is composed. No nested or separate read
  transaction may be described as one snapshot. No second query after
  commit may refresh or repair any returned view.

## Closed result and error vocabulary

Retain all existing e1a/e1b/e1c classifications and append one fixed
classification for a complete batch whose child projections and all child
chains pass the exact structural checks, named
`CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN`. It carries only bounded
child observations derived from the verified binding ordinals and that one
read view: current status, attempt count, lease pair, transition-event count,
and, only if using the already frozen d3c3 calculation unchanged, the
event-head fingerprint. It must not add a success/complete/GREEN field or
interpret state semantics.

The existing fixed-text error categories remain authoritative:

- malformed request or unregistered occurrence: typed rejection;
- missing binding batch: existing e1c missing-registration observation;
- missing child projection, malformed or inconsistent present binding/job/
  event data, unsupported schema, identity mismatch, invalid canonical event
  or kernel transition, non-contiguous ledger, head drift, or bounded-history
  overflow: fixed-text corruption / unsupported-history; and
- BEGIN, SQL/fetch, COMMIT, rollback uncertainty, hostile SQL/cursor access,
  or transaction uncertainty: fixed-text read unavailable.

Every error/result/repr is value-free apart from the existing requested
occurrence scope and bounded structural observations. The pre-existing frozen
fields of the e1a–e1c result — the requested occurrence id and the
manifest-derived expected task count/ids, beside the bounded parent,
checkpoint-head, and spawn-unit observations — remain exposed exactly as
those frozen contracts define them; the e1d child observations expose no
child-job identifier and no other new identifier-bearing field, carrying only
bounded structural facts and the already frozen d3c3 event-head fingerprints,
and no secret, path, hostile text, or other value ever reaches an error,
result, or repr. Never echo ids beyond those frozen fields, paths, payloads,
hashes, SQL text, host exceptions, tokens, or input bytes. Preserve the
origin-based SQL/cursor error fence; a failed rollback supersedes any
previous category with read-unavailable. Hostile port and SQL wrapper
failures must not turn into positive proof or value-bearing cause/context.

## Resource and concurrency bounds

Reuse the predecessor limits without widening them: at most 64 bindings;
the binding batch's existing 65th-row overflow probe and existing BLOB
preflights; at most 64 events in any one child ledger, with row 65 as the
overflow probe; and at most `64 * 65 = 4,160` total child event rows
materialized across the batch, including per-child overflow probes. The
65th row itself detects overflow. A hostile iterable must be consumed only
through the exact documented cap. Document these as read-resource ceilings,
not admission/retry/scheduling policy. Do not change the parent's existing
event/checkpoint/provider limits.

The first scoped read establishes the SQLite snapshot. Characterize a writer
committing before the first read and after snapshot acquisition; every result
must describe one complete snapshot only. No locks are retried. Any
BEGIN/SELECT/fetch/COMMIT/rollback ambiguity is unavailable, never absence or
corruption. No V2 store or `data/trader.db` access is allowed; all fixtures use
isolated V3 `tmp_path` stores and raw SQL for child projections/events where
the test requires corrupt historical rows.

## Frozen module and safety boundaries

Allowed changes are limited to this ADR, the e1c audit application and private
persistence reader/scene, additive error/result exports needed by that audit,
focused e1d tests, and an indispensable scope guard. Preserve the established
application/persistence dependency direction and package initialization
guards. No schema/write path, scheduler/Prefect, production caller,
API/UI/CLI, Gateway/Agent/provider/runtime-profile, credentials/OpenClaw
configuration, V2/master/production DB, strategy/risk/research/approval/trade/
execution behavior, or master↔v3 merge.

Do not modify old d3c3/d3c4a contracts, V3-02C1/C2 codecs, writer semantics,
or existing e1c classifications. New validation helpers may not introduce a
second decoder, transition kernel, canonicalization profile, or snapshot
codec. The public positive result is not a trusted capability and must have no
writer consumer. The runtime-profile trust gap remains untouched and
fail-closed.

## Acceptance matrix

1. **Positive genuine snapshot:** isolated raw-SQL fixtures produce a valid
   e1c occurrence with one and multiple complete child bindings. Both
   sequence-zero children and valid post-claim / other kernel-accepted heads
   are observed only when anchored at the binding's initial SCHEDULED snapshot;
   returned ordinals and count exactly match the complete derived batch.
2. **Binding/child membership:** missing binding retains existing e1c
   absence semantics; partial/extra/duplicate binding rows fail. A present
   complete batch with a missing child job, mismatched job id, duplicated or
   cross-wired child scene, or missing/foreign event row fails closed.
3. **Chain semantics:** exact initial anchor, empty-ledger projection equality,
   exact sequences 1..n, per-event canonical digest, strict record/command/
   result and nested snapshot scalar classes, unchanged V3-02 kernel result,
   snapshot continuity, and head/current-projection equality are each pinned.
   Re-fingerprinted but kernel-false events and equal-content hostile scalar
   subclasses in all nested fields cannot prove.
4. **Bounds:** 65 bindings and 65 events for any one child stop at their exact
   finite probes. Across the 64-child maximum, assert no more than 4,160 event
   rows (including per-child probes) can be consumed. Test a hostile finite
   iterable and assert no item beyond the documented cap is consumed.
5. **Single-snapshot behavior:** instrument SQL/connection to verify one
   `BEGIN`/`COMMIT` and same-transaction child reads; cover a writer before
   snapshot acquisition and a concurrent commit after it. Never combine a
   child read from a different transaction with the e1c view.
6. **Failure privacy:** BEGIN, each SQL/fetch site, COMMIT, rollback,
   transaction uncertainty, hostile row/scalar/port errors, and missing
   projection receive the frozen category, fresh fixed text, no exception
   cause/context, and no id/path/secret/hostile text in error or repr. No
   injected failure can produce a positive result.
7. **Scope:** assert no writer/schema mutation, no child-input publication
   bytes/content-root read, no V2/live DB path, no provider/Agent/clock/network,
   and no scheduler, CLI/API/UI, production caller, or runtime integration.
   Keep all package/scope guards green.

## Validation, review, and completion gate

Claude Code implements only after this ADR is frozen, then provides a concise
handoff with changed files, focused tests, validation commands/results, and
commit SHA; do not paste full logs or files into Codex. Run affected focused
tests, V3 regression, Ruff/format, compile, diff, and scope checks only against
isolated V3 temporary stores. Codex independently reviews the exact final
head and sends concrete findings back to the same Claude session until
Codex records **review PASS**. No implementer self-approval.

Open a PR only to `v3`. The exact PR head must have Linux `focused-tests`,
`v3-characterization`, and `full-suite` green within the existing 35-minute
full-suite budget; do not skip tests, widen that budget, or merge a stale
reviewed head. Merge only after local validation, exact-head Codex PASS, and
required CI. If the all-in-one view or safe pure validation proves infeasible,
stop at the safe ADR/characterization boundary and report no positive proof.
After merge, update #143/#181 with consumed and unconsumed semantics and
evidence, fast-forward only the clean primary `v3` checkout, and remove only
this feature worktree/branch after verifying its absolute target and that no
`data/` or protected content is involved. Never touch the primary checkout's
`data/`.

## Still unconsumed

Input publication bytes/content root; lifecycle/currentness beyond the
completed read view; claims/leases and write fences; Agent/Gateway/provider
invocation and runtime-profile trust; accepted output/result association,
publication or delivery; child success or parent completion; occurrence or
global completeness/GREEN; scheduling, dispatch, retries, Prefect, cutover,
V2/production, and every strategy/research/risk/approval/trading/execution
semantic.
