# V3-04V3d4b2b2a source-bound child-input owned staging

- Status: **FROZEN CODEX IMPLEMENTATION PLAN — durable owned staging only**
- Date: 2026-10-20
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `a0dbfff233f1cdb8c02ac79038953b7b288fd150` (PR #437)
- Plan, threat model, acceptance, and independent review: Codex
- Concrete code and tests: local Claude Code, operator-configured model

## Decision and slice split

The full d4b2b per-unit writer is too large for one reviewable change: it
combines source authority, private-root revalidation, exact-byte staging,
durable ownership intent, canonical content publication, commit publication,
and recovery across every filesystem boundary. Split it into two sequential
PRs without weakening the frozen d4b2b1 contract:

1. **This PR, d4b2b2a:** prove one genuine source/unit, stage its exact d3b
   bytes, and durably publish the exact ownership intent with no-replace
   semantics. Recovery may establish only `OWNED_NOT_PUBLISHED`. It does not
   link the canonical content leaf, create a commit record, or return
   `COMMITTED`.
2. **Follow-up d4b2b2b:** add canonical content no-replace publication,
   staging unlink, durable commit record, complete commit replay/recovery,
   and the sole `COMMITTED` result. It requires its own exact-head review.

This split is an implementation boundary only. The d4b2b1 ADR remains the
binding protocol source for publication identity, record bytes, OS nonce,
ownership, no-replace, durability, and crash classifications. Nothing in this
plan grants consumer authority to staged bytes or an ownership intent.

## Threat review and source authority

The d4b2a characterization establishes that d4b1's exact-byte resolver cannot
distinguish pre-seeding, rename, or a modeled crash. Therefore no pre-existing
content or temporary file may be adopted, even when its bytes or hash match.
The d4b1 resolver remains read-only and unchanged. d4b2b1 supplies only the
private root trust anchor; every writer call must re-open and independently
revalidate its root, marker, namespace, and derived shard through a private
filesystem seam. A copied root identity value is not a capability.

The application entry must accept exactly a genuine original or reconciled
c4c2 completion, an exact built-in integer unit ordinal, and an explicit
initialized root path. It must freshly re-project the complete c4d1 inventory
and derive the selected immutable d3b content through the unchanged d4b1
deriver. No bytes, digest, ref, nonce, intent, destination, handle, time, or
identity may be caller-supplied. Reconciled c4c2 sources are not promoted to
current-parent reads or execution capabilities. C2b Agent-output authority,
receipts, codecs, repository, and publication seams are unrelated and
forbidden.

The deterministic identity is the frozen d4b2b1 tuple identity, encoded as
canonical JSON (never delimiter concatenation). Generate the 128-bit OS CSPRNG
nonce only after genuine-source validation and before the first protocol-file
creation. The nonce belongs to the first durable intent and is reusable only
when recovering that exact valid intent.

## d4b2b2a state machine and authority ceiling

This slice may create only the fixed digest-derived shard, its nonce-named
payload and record temporaries, and the exact versioned ownership-intent leaf
defined by the d4b2b1 ADR. It may use the frozen byte ceilings, private modes,
strict canonical codec, same-directory hard-link no-replace publication,
stable file identity checks, file fsync, and pinned shard-directory fsync.
`rename`, replace, overwrite, check-then-create, copy fallback, globbing,
cleanup sweeps, repair, quarantine, and adopting an unowned file are forbidden.

The only normal result is a fixed value-only `OWNED_NOT_PUBLISHED` disposition,
and only after the exact matching intent is durable, its nonce-bound staged
payload is re-opened no-follow and proven exact by bytes, size, digest, and
stable identity, and the shard directory has been fsynced. It returns no
payload bytes, ref, digest, nonce, path, or reusable capability. This state
means the intent owns a staged payload under this protocol; it does not mean a
child input exists at the canonical path, is readable through d4b1, is
registered, or is executable.

No canonical content leaf is opened for writing, linked, removed, repaired, or
adopted by this slice. No commit leaf is read or written. Presence of exact
bytes, a valid intent, a matching hash, or a returned `OWNED_NOT_PUBLISHED`
must never be translated to `COMMITTED`. The public application module and
package exports must not expose a persistence-level writer or any result
constructible by a caller that could be confused for committed content.

Recovery makes exactly one bounded, single-level, name-only observation of
the pinned digest-derived shard, capped at 4096 entries; overflow or an
observation error is a fixed conflict with no mutation. It classifies names
against the fixed protocol grammar so it can preserve and report an orphan
temp as `UNOWNED_TEMP` and refuse an unknown leaf. Grammar-valid entries for
other full digests sharing the shard are co-tenants and are ignored. The
observation grants no authority from names: open/read/unlink only this
publication's exact deterministic target, intent, or commit names and
temporary names named by a strictly validated matching intent. After the one
observation and at most the next safe staging/intent transition, final
revalidation uses only those exact names and their file identities; do not
enumerate the shard a second time. Before a fresh staging transition, require
three free entry slots under the cap for the payload temp, record temp, and
intent leaf that can coexist at a crash boundary; if that headroom is
unavailable, refuse before mutation. This prevents staging from creating a
state its next bounded recovery cannot inspect. Acquire an exclusive
nonblocking advisory lock on the pinned fixed `sha256` namespace directory
before shard creation, observation, or protocol mutation, and hold it through
final descriptor revalidation so concurrent calls cannot both spend the same
headroom. Lock contention is a fixed conflict before mutation; an unavailable
or failed locking primitive is the fixed durability refusal. The kernel lock
adds no protocol leaf and is released when the pinned descriptor closes,
including process termination. These rules are the Codex
clarification recorded in the 2026-10-20 amendment to the d4b2b1 ADR.

`UNOWNED_TEMP` applies when one or more temporary names for this digest are
present without an exact intent leaf governing the publication. If an exact,
canonical, durable intent validates against the fresh source and its
nonce-bound staged payload, temporary names for other nonces are preserved
and ignored; recovery opens or unlinks only names bound by that validated
intent. Those extra names never establish ownership or change the disposition
of the independently validated intent. A malformed/foreign intent or any
mismatch at the intent-bound names is a fixed conflict. A pre-existing target,
commit, foreign intent,
unknown leaf, bad identity, hard link, symlink, malformed record, unexpected
schema, or directory drift is a fixed value-free conflict; no file is adopted
or cleaned. Intent-link-before-directory-fsync ambiguity may be resolved only
when the exact canonical intent, staged inode, freshly derived source fields,
and nonce relation all validate; then re-fsync and re-check before continuing.

Windows must reject with fixed `DURABILITY_UNSUPPORTED` before the first
filesystem mutation. There is no best-effort path. If the POSIX platform or
filesystem cannot provide no-follow handles, stable identity, exclusive
creation, atomic same-filesystem no-replace hard links, file fsync, and
directory fsync, stop with a fixed error. All public errors suppress cause and
context; filesystem names and hostile values never enter exceptions, reprs,
returns, or logs.

## Allowed modules and explicit non-scope

Allowed: one isolated source-bound application entry/value, one private
POSIX persistence writer seam, a focused hermetic test module (or tightly
scoped extension of the d4b2b1 module), minimal package/scope-guard allowlists,
this plan, and factual review/validation notes.

Forbidden: canonical content publication, commit-record publication or
replay, any `COMMITTED` result, schema/migration/SQLite/database access,
DomainJob or child-binding registration, envelope clocks/deadline/attempts or
policy version, scheduling/claim/lease, Agent/Prefect/Product Control/CLI/UI/
runtime/V2/production wiring, and all strategy/research/risk/approval/live
execution changes. No test or command may read or alter the primary checkout's
`data/`; tests use `tmp_path` only and this isolated worktree.

## Acceptance

Tests must use genuine multi-unit original and reconciled c4c2 completion
fixtures and exact d3b bytes. Cover exact source and ordinal binding, invalid
and forged/copy/replaced source inputs, deterministic identity, nonce
uniqueness/grammar, strict intent codec/key/type/canonical-byte checks, root
and shard revalidation, the 4096-entry bound, overflow refusal, fresh-stage
headroom refusal without mutation, concurrent-call serialization and lock
contention refusal, exclusive private staging, regular-file/no-follow/
identity checks, single-link requirements, no-replace collisions, no adoption
of exact pre-seeded target/temp/intent, and every crash boundary through
durable intent. Inject short writes, file and directory fsync failures,
link collisions, path swaps, symlinks, hard links, malformed/oversized files,
and hostile exception text; assert fixed errors with no cause or context and
preservation of unowned/foreign files. Prove the canonical content path and
commit record remain absent and no API or module can produce a `COMMITTED`
publication result. On Windows prove rejection precedes every mutation.

Run focused new and predecessor d4b2b1/d4b2a/d4b1/d3b/c4d1/c4c2 suites,
packaging/scope guards, all V3 suites, V3 characterization, relevant
Windows/WSL coverage, changed-file Ruff/format, Python compilation, and diff
checks. Do not run fixture Agent smoke because orchestration is not touched.
The exact Linux PR head must pass `focused-tests`, `v3-characterization`, and
`full-suite` before merge to `v3`.

Codex independently reviews the exact diff and head. Findings go back to the
same Claude Code session; repeat until Codex records PASS. After exact-head CI
is green, Codex may merge only this PR to `v3`, update #143/#181 with the
consumed staging/intent authority and the still-unconsumed canonical-content/
commit authority, fast-forward the clean primary `v3`, and safely clean only
this merged feature branch/worktree after checking for protected contents.

## Next separate boundary

d4b2b2b remains explicitly unconsumed after this slice: source-bound canonical
content publication; target identity/single-link proof and staging unlink;
commit bytes and publication; complete replay including intent/target/commit
cross-checks; all later crash transitions and final directory-fsync proof;
and the only `COMMITTED` authority. The next Codex task must read the exact
merged d4b2b2a result and existing issue state before freezing that follow-up.
