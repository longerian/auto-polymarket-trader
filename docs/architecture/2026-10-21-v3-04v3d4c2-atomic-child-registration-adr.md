# V3-04V3d4c2 atomic all-unit child registration

- Status: **FROZEN CODEX ADR — registration contract only**
- Date: 2026-10-21
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `3ede45bce51990f2028bcc27a25c4268f30e890e` (PR #441)
- Plan, safety boundaries, acceptance, and independent review: Codex
- Concrete implementation and tests: operator-configured Claude Code session

## Context

PR #441 (V3-04V3d4c1) derives a pure, immutable child-envelope candidate for
each descriptor unit from one genuine committed c4c2 SPAWN completion and its
source-bound parent job. The candidate binds the full ordered source, policy
version, exact d3b input bytes/ref/hash, and initial V3-02 `DomainJob` snapshot;
it explicitly does not prove input publication or persist a child.

Earlier gates provide the d4b2b2b content-addressed child-input publisher and
its immutable intent/commit record protocol, plus the v14
`daily_review_sidecar_child_job_bindings` relation. The generic job repository
persists one job per transaction, so looping over it can leave a partial batch.
The binding table has shape only: its strict decoder and transaction writer do
not yet exist. This ADR closes only that gap for one complete source batch.
The frozen [d3d2 child-registration contract](2026-10-11-v3-04v3d2-child-registration-contract.md)
also governs new-write authorization and exact replay; d4c2 consumes that
contract and does not supersede it.

## Decision

Add one narrow registration operation that accepts exactly one genuine
original or reconciled c4c2 `COMMITTED` completion, the exact durable parent
`DomainJob` snapshot, the matching d4c1 policy result derived from those inputs,
an already-open isolated V3 store, and an explicit initialized d4b2b1 child
input root. A fresh-write authorization tuple carries the caller's exact
`claim_token`, expected attempt count, and UTC command `occurred_at`; these are
checked against the parent snapshot and complete checkpoint chain under the
same SQLite transaction. They are credentials for the existing parent claim,
not a request or authority to claim, renew, reclaim, or otherwise mutate a
lease. This tuple is required only if the transaction selects the new-write
path. Exact replay can be resolved without current claim credentials after
parent advancement because it creates no new fact. The claim token is never
persisted, returned, rendered, or logged. Re-derive and validate the policy
result; caller-constructed or modified values are not authority.

Before any database write, independently verify the source-bound d4b2b2b
publication for **every** unit in canonical descriptor order. Verification is
not satisfied by d4b1 content bytes alone, a ref/hash, a prior publisher return
enum, or a caller-supplied `COMMITTED` value. For each unit, rederive exact d3b
bytes/ref/digest and publication identity, then verify the exact canonical
intent and commit records and their relation, the source digest and ordinal,
the canonical content leaf's exact bytes/size/digest, and its regular,
private, single-link identity. Reuse the frozen d4b2b2b record codecs and
filesystem safety rules through a narrow read-only persistence verifier; do
not weaken or reuse C2b Agent-output publication. A failed or missing unit
publication rejects the entire batch before any SQL mutation.

After all file proofs pass, perform one `BEGIN IMMEDIATE` SQLite transaction
for the batch. In that transaction strictly reload and verify the exact
persisted parent job and its event chain, occurrence binding, c4c2 source
checkpoint and complete checkpoint chain, and all existing registration rows
for the occurrence. Resolve a complete exact persisted batch first; it may
return as read-only replay after the parent advances, is reclaimed, changes
lease, or the checkpoint head advances, as long as the current parent/event
chain and the original complete source, jobs, bindings, and publication
evidence all validate exactly. It does not require current claim credentials
or a current sequence-4 head and grants no new-write authority. A partial,
divergent, or corrupt set is a collision/corruption and is never repaired.

Only when no binding rows exist may the transaction consider a new write. It
must then enforce the frozen V3-04V3d2 fresh-registration fence, following the
same ownership and time checks as `DailyReviewSidecarRepository.append_checkpoint`:

- the persisted parent is currently `RUNNING`;
- the supplied claim token exactly matches the current parent claim token and
  the expected attempt count exactly matches the current parent attempt count;
- command `occurred_at` is at or after `scheduled_at`, strictly before both
  `lease_until` and `deadline_at` (`scheduled_at <= occurred_at < lease_until`
  and `occurred_at < deadline_at`), with equality at lease expiry or deadline
  rejected;
- the sequence-4 completion is the exact **current checkpoint head**. A
  historical sequence-4 row under sequence 5+ cannot authorize a new batch;
- the sequence-4 authorized attempt count and all occurrence, parent, event,
  and checkpoint-chain evidence pass the predecessor's strict validators.

The `BEGIN IMMEDIATE` transaction serializes these checks against parent
reclaim, terminal transition, checkpoint advancement, and a rival registration.
Pre-transaction proof is advisory only. These are read-only authorization
checks: this slice does not create/apply transitions, claim/renew/reclaim work,
append checkpoints, or perform due selection. After the fence passes, insert
every initially scheduled child `jobs` row and every corresponding immutable
v14 binding row before one commit. No child row or binding is visible without
its complete sibling set. Use the existing v14 schema; this ADR adds no column
or migration. The parent is an existing persisted fact and is verified/bound
in the same transaction; it is not rewritten or recreated.

The operation returns only a redacted immutable registration receipt with a
closed disposition (`REGISTERED` or `EXACT_REPLAY`) and the exact persisted
snapshots/bindings for the complete batch. That receipt proves registration
only. It grants no claim, lease, due-selection, execution, Agent, scheduling,
child-success, parent-finish, aggregate completion, GREEN, Product Control,
approval, or trading authority.

## Canonical batch and immutable persistence

Use the existing public pure c4d1 projector, d3b codecs and d4c1 policy proof;
use the v14 row codec contract established by the d3a schema plan. Do not
reimplement or loosen a predecessor's encoding. The registration batch is
exactly the full descriptor membership, in its canonical one-based ordinal
order, with one row per unit and no caller-selected subset, reordering, or
replacement.

For every binding row, persist the exact v14 evidence: source checkpoint and
parent lineage; descriptor, inventory, spec, unit and accepted-proof/handle
identities; identical canonical whole-batch source payload and digest; exact
d4c1 envelope decision bytes/fingerprint; exact initially scheduled child
snapshot bytes/fingerprint; exact UTC envelope fields; exact d3b ref/hash and
input payload bytes/digest; and the original registration timestamp. Store
the exact same initial `DomainJob` snapshot in `jobs` and in the binding's
`child_job_snapshot`; the strict writer and replay verifier prove byte and
decoded-value agreement. Preserve the original policy key/version and proof
inside the envelope evidence. No persisted value is updated in place.

The new writer is private to the narrow registration seam. Do not add a
generic batch API to `JobRepository.create`, export a writer through package
aggregates, or connect it to scheduler/runtime, Product Control, CLI, UI,
Agent, or Prefect surfaces.

## Replay, collisions, and policy upgrades

- A fresh registration is allowed only when the occurrence has no binding
  rows and the parent, source checkpoint, complete unit set, current policy
  proof, every committed input publication, and the full d3d2 current-claim /
  attempt / time / sequence-4-head fence pass inside the registration
  transaction. A stale token, stale attempt, reclaimed parent under the old
  token, expired lease/deadline, or advanced checkpoint head rejects without
  writes.
- Exact replay requires a complete existing set whose count, ordered unit
  membership, source payload bytes/digest, checkpoint and parent lineage,
  policy proof/version, envelope bytes, job snapshot bytes/fingerprints,
  input bytes/ref/hash, child-job projections, and all unique identities
  match the freshly re-derived request exactly. Return the originally stored
  rows and snapshots, including their original `registered_at`; do not write
  or refresh a timestamp.
- Any partial set, duplicate/extra row, mixed source or policy version,
  malformed row/event chain, job/binding disagreement, or any differing field
  is corruption or a fixed collision. Never finish, repair, normalize,
  replace, delete, or adopt part of a batch. A collision on any child job id,
  job idempotency key, binding id, unit, ordinal, spec, occurrence, or source
  checkpoint rolls back the entire attempted transaction.
- The active policy version is fixed by the implementation and is never a
  caller argument. A candidate from an older policy version is stale for a
  new registration and is rejected before mutation. If a future version is
  adopted, use a separately reviewed ADR and a new proof schema/domain
  separator. Existing registered snapshots remain immutable historical
  records; a new policy does not rewrite, promote, reauthorize, or silently
  replace them. A differently versioned attempt for an already registered
  occurrence is a collision, not an upgrade path. Historical access remains
  read-only and grants no lifecycle authority.
- Apply these rules to both new calls and replay calls: verify every unit's
  committed input evidence and strictly decode the persisted complete batch
  before returning `EXACT_REPLAY`.
- A complete exact replay may return read-only after parent lease or lifecycle
  advancement, including after sequence 5+, if the complete durable parent and
  checkpoint chains and exact immutable batch/source still validate. It needs
  no current claim token and does not inherit the fresh-registration fence.
  An advanced parent with no complete existing batch cannot begin registration.

All failures use fixed value-free typed outcomes/errors with suppressed
exception chaining. Do not expose source values, handles, payloads, refs,
hashes, paths, SQL, or hostile exception text through reprs, errors, or logs.

## Transaction and failure outcomes

Input publication verification is read-only and completes for all units before
the transaction begins. It creates no content, repairs no publication, and
cannot promote a byte-only observation into publication truth. The database
transaction performs no filesystem mutation. The V3 store connection is
already isolated and validated; every SQL write in this operation uses the
same connection and transaction.

Within `BEGIN IMMEDIATE`, reads precede writes. Any source, parent, event-chain,
checkpoint, collision, decode, constraint, or insert failure before commit
rolls back every child and binding row from this invocation. There is no
per-unit commit, nested `JobRepository.create` transaction, retry loop, or
fallback to an incomplete result. A proven rollback returns a fixed
non-commit rejection. If commit/rollback status is uncertain, return a fixed
`OUTCOME_UNKNOWN` failure, make no automatic retry, and resolve only by a
fresh strict read or exact replay call. If SQLite committed but the response
was lost, a later exact replay returns the original complete batch. If SQLite
did not commit, a later fresh call can register the complete batch after all
proofs are repeated.

The operation makes no cross-resource atomicity claim between immutable input
publication and SQLite: publication is a prerequisite durable fact, and the
single SQLite transaction records registration. Missing or invalid publication
never yields partial database registration. A later filesystem failure after
the read proof does not roll back already committed SQLite state; registration
snapshots preserve the verified exact input bytes and publication evidence
that were read at registration time.

## Scope boundary

Allowed in the implementation slice: one isolated application registration
entry/result; one private read-only verifier for the exact d4b2b2b input
publication record chain if existing private seams cannot prove it; one
private transaction writer/strict decoder over `jobs` and the existing v14
binding relation; narrow `CandidateStore` construction plumbing; focused
hermetic tests/fixtures; indispensable packaging and import-scope guards; and
factual validation/review notes.

Forbidden: schema changes unless the existing frozen v14 contract is proven
insufficient (stop and return to Codex for a new ADR); generic job batch-write
authority; claims/leases/due selections/retries/child transitions; sidecar
sequence 5 or later; Agent output, COLLECT, FINALIZE, parent completion,
global completeness/GREEN; Product Control, scheduler/runtime, Prefect,
adapters, CLI, UI, prompts, or production cron; V2 or live `data/` / `data/trader.db`;
strategy, research, risk, approval, execution, or trading behavior. Do not
inspect or modify `data/` or `data/trader.db` in implementation or tests.

## Acceptance criteria

1. Genuine original and reconciled c4c2 fixtures with multiple units derive
   the same complete ordered request only when exact source, parent and active
   d4c1 proof agree; forged, copied, reordered, partial, stale-version or
   modified candidates fail closed before writes.
2. Each unit's exact input bytes and d4b2b2b intent/commit/content chain is
   independently verified from the explicit isolated root. Exercise absent,
   partial, malformed, noncanonical, wrong-source/unit/ref/hash/size, foreign
   same-byte records, mismatched intent hash, symlink/hardlink, identity/path
   swap, permission/read, and record/content byte drift. No input is inferred
   committed from bytes alone or from an enum.
3. A fresh multi-unit registration persists all child jobs and bindings in
   one transaction, with strict one-to-one agreement among source order,
   policy candidate, stored job snapshot and binding row. Assert no observer
   can see a prefix and exact persisted BLOBs/fingerprints survive reopen.
4. Exact replay returns the original complete ordered set, including original
   `registered_at`, with zero writes. Cover concurrent duplicate calls and
   response-loss-after-commit resolution, and replay after parent lease/reclaim,
   terminal, or checkpoint-head advancement. Partial rows, extras, divergent
   siblings, any key collision and corrupt job/event/binding state fail
   closed, preserve preexisting facts, and never repair or complete a batch.
5. For a fresh batch, reject stale claim token/attempt after reclaim, a parent
   no longer `RUNNING`, lease/deadline boundary violations, and any checkpoint
   head other than the exact c4c2 sequence 4. These checks execute inside the
   same `BEGIN IMMEDIATE` as the all-unit inserts and perform no claim, lease,
   or checkpoint mutation.
6. Inject failures at every insert and commit boundary. A confirmed rollback
   leaves no newly inserted job or binding; uncertain outcome is explicit and
   safely resolvable only by strict reread/replay. No nested `create`, per-row
   transaction, best-effort success, or automatic retry is present.
7. Stale policy candidates cannot register. A future policy version cannot
   mutate or upgrade an existing batch; historical snapshots remain byte-
   identical and read-only.
8. Fixed, redacted errors/results have no leaked source data or exception
   chain. Fresh-process import guards prove no scheduler/runtime, Agent,
   Product Control, CLI/UI, V2, or trading module imports the new authority.
   All tests use `tmp_path` and isolated stores; no primary `data/` access.
9. Validate targeted registration/publication/predecessor suites, all-V3,
   characterization, package/scope, formatting/lint, compilation and diff
   checks; exact PR head must pass Linux `focused-tests`,
   `v3-characterization`, and `full-suite`. Codex reviews the exact final head
   independently; any findings return to the same Claude Code session. Merge
   only to `v3` after review PASS and required checks are green.

## Next gate remains unconsumed

Claim/lease, due selection, retry/error policy, child lifecycle, spawn/child
runtime orchestration, sequence 5+, Agent output, COLLECT/FINALIZE, parent
finish, completeness/GREEN, adapters, Product Control, Prefect, scheduler,
UI/runtime, V3-10 cutover, and all trading authority remain separately gated.
