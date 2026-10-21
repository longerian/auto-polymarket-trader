# V3-04V3d4c1 source-bound child-envelope policy

- Status: **FROZEN CODEX ADR — pure candidate policy only**
- Date: 2026-10-21
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `36ae0ac9bd6c4d8bee599c235a021954e2380709` (PR #440)
- Plan, safety boundaries, acceptance, and independent review: Codex
- Concrete implementation and tests: Claude Code, operator-configured model

## Decision

Implement one deterministic application policy that derives an immutable
candidate envelope for each unit in one genuine c4c2 committed SPAWN completion.
It returns pure candidate evidence only. It does not register a DomainJob or
binding, claim or lease work, publish/read files, execute a phase, call an Agent,
or grant scheduling, child-success, parent-finish, GREEN, approval, or execution
authority.

The policy has one fixed version, `daily-review-sidecar-child-envelope.v1`.
Callers provide the genuine completion and the exact parent `DomainJob`
snapshot whose identity/fingerprint are already bound by that completion's
descriptor. The policy reruns the public parent fingerprint derivation and
requires exact equality with the source-bound parent identity/fingerprint
before using its deadline; a caller cannot choose a different parent or
deadline. Callers cannot provide a clock, unit set, child deadline, attempt
count, input ref/hash, route/profile, version, or policy text. The
implementation revalidates the genuine completion, reprojects the complete
c4d1 inventory, and derives all child values from those bound inputs.

### Creation and schedule

Set `created_at` and `scheduled_at` to the exact c4c2 sequence-4 SPAWN
completion checkpoint's store-observed `recorded_at`, normalized to UTC. This is
the time the accepted spawn became durable source truth, so the child is neither
backdated to provider `occurred_at` nor shifted by an ambient policy-run clock.
They are equal; no queue delay is introduced by this policy.

If that recorded time is at or after the parent DomainJob deadline, reject the
source as outside the parent's remaining lifetime. The policy has no ambient
clock and makes no wall-clock-lateness claim.

### Child deadline

The sidecar is the post-delivery daily-review workstream. The deployed base
occurrence has a documented 12-hour cadence at Beijing 08:00/20:00
([`docs/scheduling.md`](../scheduling.md), current cadence contract). Give each
child until the next boundary on that same cadence grid, computed from
`recorded_at` in UTC (`00:00`/`12:00` UTC). The next boundary is strictly later
than `recorded_at`; a timestamp exactly on a boundary receives the following
boundary, 12 hours later. This gives the child the remainder of the current
review interval without an arbitrary duration or timezone database dependency.

Cap that child-specific boundary at the parent deadline so child work cannot
outlive its owning sidecar occurrence. The result is
`min(next_12_hour_boundary(recorded_at), parent.deadline_at)`. The parent
deadline participates only as a bound on the independently derived child
window; the child deadline is never copied from the parent by default. If the
cap is not strictly later than `scheduled_at`, reject the source as expired. V3-02's
deadline is exclusive for work transitions: an operation at equality is
expired. Handle date rollover in UTC and reject any datetime overflow; never
wrap, clamp, or consult current time.

### Attempts and repeat meaning

Set `attempt_count = 0` and the fixed `max_attempts = 3`. This is three child
work claim opportunities: one initial claim plus two bounded recovery/retry
opportunities. V3-02 transitions increment the count on claim and reclaim;
requeue does not increment and is rejected once the count reaches the maximum.
An accepted provider spawn is not a child work attempt: it establishes the
prospective external child and its input, but no child DomainJob claim or work
has begun. Repeating work means another claim of the same child identity with
the same committed-source-derived immutable input; it never creates a new
provider spawn, changes the input, or changes policy. This ADR does not add
automatic retry, backoff, error-to-retry mapping, claim, or execution logic.

Three opportunities balance recovery from transient worker/backend disruption
with a finite bound for a post-delivery sidecar; it remains well inside the
V3 SQLite integer range. Existing transition validation remains authoritative
for consuming those opportunities.

### Input reference and publication boundary

Derive each unit's exact d3b input bytes, canonical d4b1 ref, and SHA-256 from
the genuine completion. Include the exact bytes (as their canonical UTF-8 JSON
text), ref, and digest in the policy proof. No caller may substitute any of
them. The policy result explicitly labels publication as **unverified**: this
pure operation does not infer a durable input publication from a ref, a hash, a
filename, or a caller-supplied `COMMITTED` enum.

The merged d4b2b2b writer proves source-bound durable publication when invoked,
but its public disposition is a value-only enum and has no source-bound
read/replay verifier for a separate pure caller. Therefore this slice does not
claim that the derived input is currently committed. A later registration
transaction must independently prove the exact input bytes and durable
publication record for every unit before inserting any child or binding.

### Policy proof, fingerprint, replay, and upgrade

Use a closed exact canonical JSON payload with schema
`v3.daily-review-sidecar.child-envelope-policy-proof.v1`. Encode UTF-8 with
sorted keys, compact separators, and no non-finite numbers. Hash
`b"v3.daily-review-sidecar.child-envelope-policy-proof.v1\\0" + payload`
with SHA-256; the schema prefix is a domain separator. The proof binds:

- the exact genuine original or reconciled c4c2 completion identity and
  checkpoint, preserving provenance;
- the complete ordered c4d1 unit/spec/proof/accepted-handle set;
- every unit's exact d3b input bytes, canonical ref, and digest;
- every exact initial V3-02 DomainJob snapshot and its encoded fingerprint;
- every canonical envelope byte vector/fingerprint; and
- the fixed policy key/version and all derived time/attempt fields.

The public value is frozen and redacted in `repr`; malformed values fail with
fixed value-free errors and suppressed exception chaining. Repeating the policy
on the same genuine source under version 1 returns byte-identical candidate
proofs. No version/profile parameter is exposed to callers.

A future policy version must use a new schema/domain separator and a separately
reviewed ADR. Candidate evidence produced under an older version is stale for
new registration and must be regenerated under the active version. Existing
persisted snapshots remain immutable historical facts with their original
policy proof; an upgrade never rewrites, promotes, or silently reauthorizes
them. Registration/lifecycle work must define how an already registered old
version is resumed, and must preserve the exact old snapshot rather than
mutating it.

## Scope and non-goals

Allowed: one isolated `trader/application/` pure policy module, one focused
hermetic characterization module using genuine original/reconciled c4c2
fixtures and `tmp_path` only, indispensable minimal packaging/scope guards, and
this ADR plus factual review notes.

Forbidden: child DomainJob or binding registration, any SQLite or filesystem
read/write (including the content store), claim/lease, phase execution, Agent,
Prefect, Product Control, scheduler, CLI, UI, runtime, V2/live data, production
prompts, strategy/research/risk/approval/live execution semantics, or any
change to predecessor contracts. The policy module must not be imported by a
runtime, scheduler, Product Control, CLI, UI, V2, or trading module. Tests may
inspect table counts only in the existing hermetic fixture DB owned by the
fixture; never access the primary checkout's `data/`.

## Acceptance

- A single genuine original or reconciled c4c2 source yields one candidate per
  complete ordered descriptor unit; copied, forged, partial, reordered,
  subclassed, reflectively changed, non-COMMITTED, or reused-capability inputs
  fail closed before returning any candidate.
- A supplied parent snapshot is reconstructed and fingerprint-compared to the
  exact source-bound parent identity/fingerprint before its deadline is used;
  a modified deadline or any other changed parent field rejects.
- No caller-supplied choice can affect source membership, times, policy key or
  version, attempts, input ref/hash/bytes, route, or profile.
- Creation/schedule use exact source `recorded_at`; test UTC 00:00/12:00
  equality, just-before/after boundaries, parent cap, expired cap, calendar
  rollover, and overflow refusal.
- Every child has `attempt_count=0` and `max_attempts=3`; accepted spawn does
  not consume a child attempt. Existing V3-02 validation confirms that 3 is
  positive, bounded, and representable.
- Exact derived d3b bytes/ref/hash bind to each unit; changed source, handle,
  spec, unit order, or input bytes changes the proof or rejects. The proof
  never claims publication is committed and exposes no registration authority.
- Same source/version replays byte-identically; version 1 is constant and not
  caller-selectable. Characterization documents old-candidate invalidation and
  immutable persisted snapshots without adding a persistence path.
- The versioned proof uses the exact canonical JSON/domain-separated digest
  contract above and binds every required source, input, snapshot, envelope,
  and policy field. Hostile/invalid values never leak through `repr` or errors.
- No DomainJob, child binding, database row, file, scheduler, Agent, or runtime
  action is created. Preserve all prior strategy, risk, research, approval,
  and execution semantics.

Run the focused policy and predecessor c4d1/d3b/c4c2/V3-02 suites, all-V3 and
packaging/scope checks, Windows-compatible characterization, changed-file Ruff,
compile, and diff checks. Exact PR head must pass Linux `focused-tests`,
`v3-characterization`, and `full-suite`. Codex independently reviews the exact
head; findings return to the same Claude Code session until Codex records
review PASS. Merge only to `v3` after all required checks are green.

## Still unconsumed

Durable all-unit registration and exact replay, committed-input verification at
the registration boundary, claim/lease policy, retry classification/backoff,
child lifecycle, sequence 5+, Agent output, COLLECT/FINALIZE, parent finish,
global completeness/GREEN, adapters, Product Control, Prefect, scheduler,
UI/runtime, V3-10 cutover, and all trading authority.

## Codex independent implementation review — PASS

Codex independently reviewed the exact implementation head
`89c9e5273da1659cbfeb5e027b98147c9b8d4733` after same-session R1–R3
corrections. R1 removed the policy from the general `trader.application`
exports and added a fresh-process import-boundary guard. R2 made each result
constructor prove its canonical policy proof belongs to its exact candidate
batch. R3 bound the complete parent, descriptor, inventory, and checkpoint
provenance plus every unit/proof/spec object to the same exact input bytes,
with closed top-level and unit proof key sets and digest-recomputed forgery
regressions. Source authenticity remains at the derivation boundary. The
implementation creates no registration, publication, scheduling, runtime, or
trading authority.

Codex independently ran the focused policy and package/import-boundary checks:
**26 passed**. The complete local V3 suite passed: **5,614 passed, 113
skipped**. Changed-file Ruff check and format, compilation, and
`git diff --check` also passed; the worktree is clean. This is local review
evidence, not a claim of Linux CI.

The exact PR head still requires Linux `focused-tests`,
`v3-characterization`, and `full-suite` green before merge only to `v3`.
