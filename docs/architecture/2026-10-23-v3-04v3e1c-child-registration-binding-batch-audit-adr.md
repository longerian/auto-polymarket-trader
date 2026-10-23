# V3-04V3e1c child registration and binding batch audit

Status: **FROZEN CODEX PLAN — implementation complete; Codex review in progress**
Date: 2026-10-23
Parent / semantic ledger: #143 / #181; follow-up context #260
Predecessor: V3-04V3e1b / PR #465 merged to isolated `v3` at
`f15360ef628e09bd0dee8b7fe62c4cfd39fc0416`
Base and sole merge target: `v3` at that exact commit
Plan, safety boundary, acceptance criteria, and independent review: Codex
Concrete code/tests and review fixes: Claude Code, operator-configured model

## Decision and feasibility

**GO.** Extend the existing e1b read-only audit to observe the complete
occurrence-scoped child registration/binding batch in its existing single
SQLite read transaction, and independently derive the expected complete batch
from the same scene's validated manifest, checkpoint chain, provider source
facts, verified c4c1 inventory pair, and immutable parent snapshot.

The expected batch can be rebuilt without trusting a caller-supplied genuine
c4c2 completion, copied stored batch, row count, stored source payload, or
stored fingerprint. The scene already contains the complete bounded provider
attempt/outcome/reconciliation source used by e1b to rederive the terminal
proofs and inventory, plus the validated manifest, sequence-4 checkpoint, and
parent snapshot. From those facts, the audit can rederive the c4a descriptor,
the ordered per-unit accepted proof/handle relationships, deterministic c4d1
child-job specifications, d3b canonical child input payloads, d4c1 policy
candidate/envelope, initial scheduled child `DomainJob` snapshots, complete
binding source payload, and every deterministic binding row field. It then
compares those freshly derived values with the complete persisted rows.

`registered_at` is the one writer-time field with no deterministic source in
the e1b scene. Treat it only as bounded, canonical UTC batch metadata: require
one identical timestamp across the complete batch, but never use it to derive
any child identity, source truth, or positive evidence. This does not block
reconstruction of the semantic binding batch. Binding IDs are deterministic
from the source occurrence/checkpoint and derived unit/child identity and must
be independently recomputed. No additional persistent field is needed.

The e1b sequence-4 inventory-pair verification is a prerequisite. A supplied
c4c2 result may not enter as trust; any transient internal source values must
be freshly reconstructed from the decoded rows of this exact read view and
remain local to this audit. Persisted binding rows, source payloads, copied
fingerprints, child job rows, and the row count are comparison targets only.

## Closed observations

Preserve the e1a/e1b vocabulary and add only these downstream observations:

- `SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_ABSENT_DOWNSTREAM_UNPROVEN`:
  sequence-4 terminal inventory pair is independently verified and the
  occurrence has no child binding rows. This reports missing registration
  evidence; it does not claim whether a registration call was attempted.
- `SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_VERIFIED_DOWNSTREAM_UNPROVEN`:
  the complete unique binding batch exactly matches the independently derived
  expected batch. This proves registration/binding structure only.
- A sequence-4 inventory pair that has not been verified retains the existing
  e1a/e1b non-positive observation. No child batch is interpreted as verified
  before the inventory pair is verified.

No observation means child input publication bytes were read or verified,
children are current, started, claimed, executed, successful, or complete, or
that Agent output, parent completion, global completeness, delivery, report,
or notification is proven. In particular, the audit does not read child
current projections or event chains and does not infer lifecycle from the
initial snapshot embedded in a binding row.

## Frozen read and derivation boundary

- Extend only the existing e1b scene read seam and its plain scene contract,
  under the same `BEGIN`/`COMMIT` snapshot, with the occurrence-scoped complete
  binding-row batch from the existing v14 schema. Preserve all e1a/e1b reads
  and validations.
- Read rows with a fixed `LIMIT` and bounded cursor iteration, including one
  overflow probe. Preflight every payload length and aggregate byte limit
  before materializing payload bytes. Never use an unbounded join, cross
  product, `fetchall`, or silent truncation.
- Reconstruct expected batch semantics solely from this scene's validated
  facts. Reuse unchanged c4a/c4b3b/c4c1/d3b/c4d1/d4c1 builders and strict row
  codecs/validators where possible. Do not weaken those contracts or use a
  copied genuine c4c2 completion or a d3b structural validator that requires
  one as the trust anchor.
- Compare descriptor-ordered one-to-one membership and every persisted
  binding semantic: occurrence, source checkpoint/parent, descriptor,
  inventory, spec, unit/ordinal, accepted proof/handle, batch payload/digest,
  policy envelope bytes/fingerprint, initial child snapshot/fingerprint,
  UTC schedule/deadline/attempt fields, input ref/hash/payload/digest, and
  deterministic binding id. Require the initial snapshot to equal the freshly
  derived policy snapshot exactly. Validate `registered_at` as described above.
- Partial, extra, duplicate, repeated identity/fingerprint, misordered,
  wrong-source, cross-occurrence, cross-unit, inconsistent timestamp,
  malformed, unknown-version, malformed initial snapshot, over-limit, or
  otherwise inconsistent present rows are fixed-text visible corruption.
  Never classify such rows as absence, never return a prefix, and never produce
  the verified-batch observation.
- Empty child rows are absence only after the sequence-4 inventory pair has
  independently verified. Rows without that prerequisite are corruption or
  remain within the existing non-positive classification as dictated by the
  exact scene contract; they never count as evidence.
- Normalize SQL/transaction uncertainty to the existing read-unavailable
  class, with fixed value-free errors and no exception cause/context. Do not
  expose identifiers, payloads, handles, refs, digests, SQL, paths, or hostile
  exception text.

## Explicit non-goals and safety boundary

This PR is read-only characterization only. It does not validate child input
publication bytes or content-root state; read child current projections or
event chains; create, claim, start, renew, reclaim, expire, dispatch, execute,
or complete a child; validate Agent output; prove child/parent completion,
global completeness, delivery, or reporting; or add any response to an audit
finding.

No schema/write path, production caller, Agent/Gateway/provider, scheduler/
Prefect, CLI/API/UI/cron/alert/notification, V2/master/live data or DB,
trading/strategy/risk/research/approval behavior, or master↔v3 merge is in
scope. Tests use `tmp_path` and isolated V3 roots only.

## Acceptance matrix

1. Existing e1a/e1b classifications remain unchanged when sequence 4 is not
   verified; no binding rows can create a positive result.
2. A verified sequence-4 pair plus no binding rows yields the precise missing
   batch observation, with no inferred task count as trust and no statement
   that the provider call or registration did not occur.
3. A complete canonical batch independently derived from scene facts and
   exactly matching all rows yields only the verified batch observation.
4. Partial, extra, duplicate, reordered, repeated-identity/fingerprint,
   wrong-source, wrong-order, cross-occurrence, cross-unit, stale-source,
   inconsistent-timestamp, malformed, unknown-version, over-limit, and
   initial-snapshot mismatch rows all produce fixed-text corruption. None
   becomes absence, prefix, or verified.
5. The audit detects self-consistent re-fingerprinting of changed rows,
   copied/stored source payloads, count-only/caller-supplied completion, and
   forged batch identities because each expected semantic value is rebuilt
   from the same verified source facts.
6. Competing-writer tests prove parent, checkpoint, provider rows, and binding
   rows come from one SQLite snapshot. BEGIN/query/iteration/COMMIT/rollback
   uncertainty is read-unavailable. Bounds and overflow probes are pinned
   before nested payload materialization.
7. No child `jobs` projection or event-chain query is added. Surface guards
   prove no write, schema, production, Agent/provider/runtime, scheduler,
   Prefect, CLI/API/UI, or V2/master dependency.
8. Focused audit/codec/registration characterization, V3 regressions, Ruff,
   packaging/import guards, and `git diff --check` pass. Exact PR-head Linux
   `focused-tests`, `v3-characterization`, and `full-suite` all pass within the
   existing 35-minute full-suite budget. Do not extend the budget or weaken
   tests. If a full-suite run is cancelled, retry that exact job once only and
   report the outcome.

Codex reviews the exact final head and alone records review PASS. Merge only
that PR into isolated `v3`; then update #143/#181 with consumed and
unconsumed semantics, fast-forward the clean primary `v3`, and safely clean up
the feature branch/worktree.
