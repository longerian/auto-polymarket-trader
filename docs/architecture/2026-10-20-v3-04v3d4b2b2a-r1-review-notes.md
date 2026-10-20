# V3-04V3d4b2b2a R1 review findings — resolutions and the bounded-inspection analysis

- Status: **FACTUAL REVIEW/VALIDATION NOTE — no protocol authority granted**
- Date: 2026-10-20
- Reviewed implementation HEAD (R1): `6fa9a56e7c91d2ea1972d5c5b0118ff35b6c0297`
- Reviewer: Codex (independent exact-head review, R1 CHANGES REQUIRED)

## Finding 1 — import boundary (P1): resolved by removal

Both package aggregators imported the new staging modules, so any
`trader.application.*` / `trader.persistence.*` import loaded a staging
surface transitively. The aggregator imports, exports, docstring
paragraphs, and the two Product Control import-allowlist additions are
reverted; the public API (entry, disposition, constants, typed
rejection) now lives only on its dedicated module paths, the new suite
imports only those paths, and a fresh-process regression proves
importing `trader.application.product_control_read` and
`trader.persistence.sidecar_child_binding_read` loads neither staging
module. The repository source-text fence allowlist entry stays (it is
a file-content fence over `trader/application/*.py`, not a Product
Control import set, and the module still exists).

## Finding 2 — identity encoding (P1): resolved to the frozen tuple array

`_derive_publication_id` now encodes the frozen tuple exactly as the
ADR words it: the ordered four-element tuple
`(identity_domain_marker, source_payload_sha256, unit_ordinal,
child_input_sha256)` as a canonical UTF-8 JSON **array** (compact
separators, non-escaped Unicode, no NaN/infinities), `v3cip_` plus
SHA-256 unchanged. A new fixed-vector test pins the encoding with an
independently computed expectation (literal array text plus a
hard-coded digest) that never calls the derivation to form it.

## Finding 3 — bounded inspection (P1): resolved by the Codex clarification

Codex asked first whether a safe implementation can honor both the
d4b2b1 exact-leaf rule ("Inspect only the exact digest-derived
content, intent and commit leaves and the nonce named in a strictly
validated intent ... no search, globbing, cleanup sweep") and the
d4b2b2a classifications the same documents mandate (orphan temporary
→ `UNOWNED_TEMP`; unknown leaf and directory drift → fixed conflict).
Under opens-only-at-the-four-names the mandated classifications are
unimplementable — the temp namespace embeds an unknowable 128-bit
nonce without a validated intent, and an unknown leaf at an arbitrary
name is invisible — so the analysis concluded a bounded name-only
shard observation was required, flagged the reading for Codex, and
made no silent reinterpretation.

Codex has now resolved the boundary in the Codex-owned documents: the
dated clarification "Codex clarification — bounded shard-name
classification (2026-10-20)" appended to the d4b2b1 ADR
(`2026-10-19-v3-04v3d4b2b1-private-child-input-root-foundation.md`)
and the rewritten recovery paragraph of the d4b2b2a plan
(`2026-10-20-v3-04v3d4b2b2a-child-input-owned-staging-plan.md`). The
exact-leaf rule limits which files may be opened, read, adopted,
unlinked, or treated as protocol authority; it does not prohibit
observing directory-entry names in the one pinned digest-derived
shard, and each invocation may make exactly one single-level,
name-only observation of that shard, capped at 4096 entries, with
overflow or observation failure the fixed conflict and no mutation.

The seam implements that clarification exactly:

- `_bounded_shard_names` performs the one observation with a lazy
  directory iterator (`os.scandir` over the pinned descriptor, which
  does not consume it) that **stops at the cap plus the one overflow
  entry** — never an unbounded `os.listdir` whole-directory
  materialization; overflow or any observation failure normalizes to
  the fixed conflict before any mutation.
- Names are classified against the fixed protocol grammar; only this
  digest's own protocol names inform the transition, grammar-valid
  sibling-digest names are ignored co-tenants, an unrecognized name
  is the fixed conflict preserved, and an orphan temporary without a
  governing intent is `UNOWNED_TEMP`, preserved and never opened.
- **No leaf is ever opened, read, unlinked, or adopted other than**
  this digest's exact target/intent/commit names and the nonce-named
  temporaries of a strictly validated matching intent.
- The R1 second enumeration in the post-transition revalidation is
  removed: the final state is proven through the exact deterministic
  names and their file identities alone (no-follow stat for target
  and commit absence, exact reload for the intent and staged
  payload); the shard is never enumerated a second time.
- Regressions pin: exactly one bounded observation per invocation
  across fresh staging and recovery with the unbounded listing never
  applied to the shard; and sibling-digest protocol leaves never
  blocking or being touched.

### R2 addendum — fresh-stage headroom (Codex P1 on `1814894`)

Codex's re-review found that R1's cap regression staged successfully
at exactly 4096 sibling names, so the writer's own intent and staged
payload pushed the shard past the cap and the next bounded recovery
overflowed into a permanent conflict — a crash-recoverability
violation on state this writer created. The Codex-owned ADR and plan
amendments now freeze the admission rule: before a fresh staging
transition, at least three free entry slots under the 4096-name cap
are required — for the payload temporary, record temporary, and
intent leaf that can coexist at a crash boundary — and if that
headroom is unavailable the fixed conflict refuses before mutation,
so this writer can never create a state its own next bounded
recovery cannot inspect.

The seam implements the admission exactly once, between the
classification and `_stage_fresh`: `len(names) + 3 > 4096` refuses.
Revised regressions pin the boundaries: 4093 initial co-tenant
entries stage and the next invocation recovers through the frozen
continuation; 4094 entries (one slot short) refuse with the tree
byte-identical and this digest owning nothing; 4097 entries overflow
the single bounded observation itself and refuse before mutation.
The exactly-one-observation regression is unchanged and still
passes.

### R3 addendum — exclusive namespace lock (Codex P1 on `a38f643`)

Codex's re-review found a residual race in the headroom admission:
two different digests sharing one two-hex shard namespace can
concurrently make the same near-cap observation, both pass
`len(names) + 3 <= 4096`, and jointly exceed the cap — again stranding
writer-created intents. The Codex-owned ADR and plan amendments now
require an exclusive nonblocking advisory lock on the pinned fixed
`sha256` namespace directory, acquired before shard creation,
observation, and every protocol mutation, and held through the final
descriptor revalidation; contention is a fixed conflict before
mutation, an unavailable or failed locking primitive is the fixed
durability refusal, the kernel lock adds no protocol leaf, and
closing the pinned descriptor releases it.

The seam implements the amendment exactly: `_lock_namespace_or_refuse`
takes `flock(LOCK_EX | LOCK_NB)` on the pinned `sha256` descriptor
immediately after the pinned chain opens and before `_ensure_shard`,
the platform gate now requires the locking primitive (so Windows and
any lockless platform still refuse with the fixed durability
rejection before the first filesystem access), `BlockingIOError`
normalizes to the fixed contention conflict and every other lock
failure to the fixed durability refusal, and the lock's lifetime is
the pinned descriptor's — the existing `finally` close both ends the
invocation and releases the lock after the final revalidation. The
regression holds the lock on a separately opened descriptor, invokes
staging, asserts the fixed contention conflict with a byte-identical
root and no shard created, then proves staging proceeds once the
holder closes its descriptor; the headroom and one-observation
regressions are unchanged and still pass.

### R4 addendum — durability text and lock-primitive failure (Codex R4)

Codex's exact-head review required two small corrections. First, the
fixed durability text now enumerates the exclusive advisory lock the
protocol requires — a failed or missing lock primitive returns that
one category — with the fixed value-free behavior unchanged and every
assertion still binding to the single constant. Second, a regression
monkeypatches ``flock`` to raise ``OSError`` and proves staging
returns the fixed durability rejection before any mutation: the
initialized root stays byte-identical and no shard is created; the
contention regression is unchanged. Both new modules' dependency
claims now say the seam performs no *subprocess* access — the
advisory namespace lock is an in-process kernel call and never
launches or signals another process.

## Codex final review — PASS (2026-10-20)

Codex independently reviewed the implementation through `408c5e2` and
the governing ADR/plan clarification at `25db6db`. Findings R1–R4 were
resolved in the implementation and regression tests above. The exact
reviewed tree passed the focused WSL suite (601 passed, 4 skipped), the
focused Windows suite (159 passed, 33 skipped), Ruff, compileall, diff
checks, and the complete V3 WSL suite (5635 passed, 13 skipped). The
implementation remains limited to source-bound durable owned staging;
it cannot create content/commit leaves or return `COMMITTED`.

This records Codex's local implementation review PASS. The PR-head
`focused-tests`, `v3-characterization`, and `full-suite` checks remain
required and must be green before merge.
