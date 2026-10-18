# V3-04V3d4b2b child-input durable publication and recovery protocol

- Status: **FROZEN CODEX ADR — filesystem writer blocked on trust-anchor decision**
- Date: 2026-10-18
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `81a2618304c7d63f79c7aeb1b42ed61cb4b5e645` (PR #431)
- Plan, threat model, acceptance, and independent review: Codex
- Concrete code and tests: local Claude Code, operator-configured model

## Decision and boundary

This ADR freezes the proposed byte format, no-replace protocol, durability
boundary, and crash classifications so the missing authority is concrete. It
does **not** yet authorize filesystem mutation or a `COMMITTED` result. A
critical trust-anchor decision remains open: d4b1 accepts an explicitly
selected existing root but establishes neither exclusive ownership of that
root nor an authenticated durable writer identity. Any actor able to write the
root can pre-seed a structurally valid intent and commit record, choose a
nonce, and create matching content/file identities. Re-reading those values,
even with a genuine c4c2 source and exact bytes, cannot prove that this
publication protocol created them. A random nonce prevents guessing a nonce
after a real claim, but does not authenticate a complete forged first claim.
File identity proves continuity only after the ownership record itself is
trusted. The existing sources and #143/#181 handoffs cited by d4b1/d4b2a do not
grant that root trust or provide a separate protected ledger/key. Therefore the
implementation must stop at a source-bound value/codec or characterization
slice until the trust anchor is explicitly chosen; it must not implement the
filesystem writer, recovery, or `COMMITTED` status by treating record presence
as authority.

Potential trust anchors have different semantics and are not interchangeable:
an initialized protocol-exclusive root with an enforceable ownership boundary;
a separate protected durable authority ledger/key; or no cross-process recovery
and no replayed `COMMITTED` result. This ADR does not select among them.

This slice adds the first durable write protocol for one immutable child-input
object. It consumes one exact genuine c4c2 `COMMITTED` result, revalidates it
through the existing c4d1/d3b source derivation, and writes only the resulting
exact d3b bytes into the already-selected isolated V3 content root from d4b1.
The operation is per unit; there is no multi-unit transaction or batch-success
claim. A successful return means one exact content object and its protocol
commit record crossed the durability boundary defined below. It does not create
or register a child job or binding, approve an envelope, claim/schedule work,
run a phase, or establish child/parent success.

The d4b1 resolver remains read-only and unchanged. A byte read, matching digest,
canonical path, pre-seeded content, temporary file, ownership intent alone, or
atomic rename alone is never `COMMITTED`. The new writer must prove the exact
genuine source at its entry and persist its own versioned ownership/commit
records. The d4b2a finding remains binding: no pre-existing content is silently
adopted, even when its bytes match. A foreign intent or commit record is also a
conflict unless it is the exact record for the same deterministic publication
identity and the ownership nonce and target file identity prove protocol
continuity. C2b is a separate Agent-output authority. Do not import its receipt,
request, repository, record, validation, or publication authority, or wire this
writer through it.

This ADR deliberately chooses no `created_at`, `scheduled_at`, deadline,
`max_attempts`, child envelope/policy version, `DomainJob` registration, or
retry/claim policy. The publication result is content-store evidence only.
Those decisions remain a later independently frozen gate. The source binding is
the genuine c4c2 completion's complete d3b source payload and selected unit;
the c4c2 result is not a current-parent read or a child-execution capability.

## Authority and public operation

Add one narrow application entry accepting exactly: the genuine c4c2 completion
object, an exact built-in integer unit ordinal, and an explicit absolute root.
The application entry derives the expected `SidecarChildInputContent` by calling
the unchanged d4b1 derivation. It takes no caller-supplied bytes, digest, ref,
spec, accepted handle, source fingerprint, nonce, time, or destination path.
Before any filesystem mutation, the d4b1 genuine-result handoff and complete
c4d1 projection must pass, the selected ordinal must exist exactly once, and
the d3b payload/ref/digest must be freshly derived. Preserve the existing
lexical and filesystem rejection of the live `data/` tree and aliases.

The persistence writer accepts only that internally derived value through a
private application-to-persistence call. It validates the exact content class
and reruns its invariants; it is not a public byte/path publication API. The
writer performs no SQLite/DB access, network/process/environment/clock read,
Agent/Prefect/Gateway call, provider operation, child-job/binding write, or
trading operation. It must not be imported or called by scheduler, runtime,
Product Control, V2, CLI/UI, or production workflow code. It reads no live DB or
live runtime data.

The operation's deterministic identity is
`v3cip_` plus SHA-256 over canonical UTF-8 JSON for the tuple of the fixed
identity domain marker `v3.sidecar-child-input-publication-identity.v1`, the
complete d3b source-payload SHA-256, the exact unit ordinal, and the exact
child-input SHA-256. The tuple is encoded as JSON, never delimiter-concatenated.
The filesystem's first-claim nonce is 128 bits from the OS CSPRNG, lowercase
hex, and is not part of this semantic identity. It is generated only after
source validation and before the first file creation; it is persisted in the
intent and commit records and reused only when recovering that exact intent.

## Root, names, and versioned bytes

Use the one d4b1-derived content path unchanged:
`child-inputs/sha256/<first-two-hex>/<full-64-hex>.json`.
All protocol records and temporary files for one content digest are siblings
inside that already-existing shard directory; never create a missing root,
subtree, or shard. Require the existing d4b1 root/path checks, ordinary local
filesystem, pinned directory identity, no symlink/junction/reparse traversal,
and no-follow regular-file access. Do not accept caller-controlled path text.

The one ownership intent name is
`.<full-digest>.publication-intent.v1.json`; the one commit record name is
`.<full-digest>.publication-commit.v1.json`. Temporary leaves are
`.<full-digest>.<nonce>.payload.tmp` and
`.<full-digest>.<nonce>.record.tmp`. The exact naming grammar is internal and
fixed. Any other leaf is foreign and is never cleaned up or adopted.

The intent file's exact canonical bytes are UTF-8 JSON with sorted keys,
compact separators, `ensure_ascii=False`, `allow_nan=False`, no BOM, duplicate
keys, trailing bytes, noncanonical whitespace, or unpaired surrogates; decoding
must be strict and byte-identical re-encoding is mandatory. Its exact key set
is:

```json
{"$schema":"v3.sidecar-child-input-publication-intent.v1","publication_id":"v3cip_<64 lowercase hex>","source_payload_sha256":"<64 lowercase hex>","unit_ordinal":1,"child_input_ref":"v3://child-inputs/sha256:<64 lowercase hex>","child_input_sha256":"<64 lowercase hex>","payload_size":1,"nonce":"<32 lowercase hex>","staged_file_identity":{"kind":"posix-dev-ino-v1","device":"<1-16 lowercase hex>","file":"<1-16 lowercase hex>"}}
```

The example's ordinal and size illustrate types only; runtime values come from
the genuine source bytes. On another supported platform the identity uses the
fixed `windows-volume-fileindex-v1` kind with the same lowercase-hex word
format. Identity values are exact OS file identities obtained from handles;
path spelling, timestamps, size, and hash are not identity substitutes.

The commit record uses the same canonical JSON byte profile and exact key set:

```json
{"$schema":"v3.sidecar-child-input-publication-commit.v1","publication_id":"v3cip_<64 lowercase hex>","intent_sha256":"<64 lowercase hex>","source_payload_sha256":"<64 lowercase hex>","unit_ordinal":1,"child_input_ref":"v3://child-inputs/sha256:<64 lowercase hex>","child_input_sha256":"<64 lowercase hex>","payload_size":1,"nonce":"<32 lowercase hex>","target_file_identity":{"kind":"posix-dev-ino-v1","device":"<1-16 lowercase hex>","file":"<1-16 lowercase hex>"}}
```

The commit record contains no timestamp or envelope policy. Its SHA-256 is the
digest of those exact canonical bytes. Both decoders require exact built-in
types, fixed schema/version and exact keys, recompute the deterministic
publication identity, and cross-check every source/ref/digest/size/nonce/file
identity field against the freshly derived content, the exact intent bytes, and
the currently opened target. Never accept an unknown version or normalize.
The write ceiling is exactly the unchanged d3b maximum payload size; each
intent/commit record is capped at exactly 4,096 bytes before parse and after
canonical encoding.

## No-replace, ownership, conflicts, and commit point

The writer stages the exact d3b bytes using exclusive creation of the
nonce-named temporary payload, writes them without decoding/re-encoding,
flushes the file, reopens it no-follow, and verifies exact bytes, length, SHA-256
and file identity. It constructs and canonicalizes the intent from this staged
file identity. It publishes the intent with atomic same-directory no-replace
hard-link creation from a fully written, fsynced record temporary file; then
unlinks only that nonce-named record temp after verifying it is the same exact
record, then fsyncs the shard directory. `rename`, `replace`, overwrite, copy
fallback, and check-then-create are forbidden. If an exclusive create or no-replace link
finds any existing leaf, read it under the strict no-follow bounded rules and
classify it; never overwrite, delete, quarantine, repair, or silently claim it.

After the durable intent exists, publish the staged payload to the canonical
content leaf with a same-directory no-replace hard link. The target's opened
file identity must equal the intent's staged identity and its bytes must equal
the freshly derived d3b bytes. Then unlink only this invocation's nonce-named
staging payload after re-proving its identity equals the intent, fsync the
directory, and verify the target is now single-linked. If any check fails, stop
with a fixed typed conflict/uncertain result and preserve all remaining files.

Only after the target is exact, identity-bound, single-linked and its directory
entry has been fsynced may the writer build the commit record. Write and fsync a
nonce-named record temp, reopen and compare its exact bytes, then publish it to
the fixed commit-record leaf by same-directory no-replace hard link. Unlink only
that nonce-named record temp after verifying it is the same exact commit record,
then fsync the shard directory. Reopen the commit record and content target no-follow, compare exact canonical record
bytes, exact input bytes, size, digest, intent digest, all source fields and
file identity, and fsync the shard directory again. Return `COMMITTED` only
after that final directory fsync succeeds and the verification still holds.
The commit record is the state discriminator only in combination with its
exact valid matching intent and exact identity-bound content; a digest or
record in isolation is never enough.

An existing content leaf with no intent is `FOREIGN_CONTENT_CONFLICT`, even if
its bytes equal the expected payload. Existing intent with different source,
unit, digest, size, nonce relation, or schema is `FOREIGN_INTENT_CONFLICT`.
Existing target with an intent but a different file identity is
`FOREIGN_TARGET_CONFLICT`, including exact-byte equality. A matching, fully
validated intent and matching target identity without a commit record is
`INCOMPLETE_OWNED_PUBLICATION`; the writer may continue only the recovery
transitions in the crash table below. A present commit record with any mismatch
is `COMMIT_RECORD_CONFLICT`, never success. Exact validated commit replay is
`COMMITTED` only after it repeats the full exact-byte and identity checks and
the directory fsync. No arbitrary file is “adopted” on the basis of content.

Errors are fixed typed categories and value-free. Suppress both cause and
context, including filesystem names, source exception text and hostile values.
No raw OS exception, path, ref, nonce, digest, handle or input bytes enters a
public exception, repr, return value or log. A failure after durable intent is
preserved as owned/incomplete or uncertain state; it is never retried in a
loop. Caller may make one later invocation, which independently revalidates
the genuine source and exact durable record chain.

## File and directory durability; platform contract

Before a file can be linked to an authoritative name, flush its file handle
with `fsync` and verify through a fresh no-follow handle. After every change to
the shard's directory entries that is part of the protocol — intent link,
content link, staging unlink, commit link — flush the pinned shard directory
handle. File and directory handles must be identity-checked against the pinned
root/shard before and after use; a path swap cannot redirect a durability
flush. Do not claim success if a required flush fails. A failure after any
authoritative link but before its directory fsync is commit-uncertain for that
phase and must be resolved from the exact on-disk state on a later call.

`COMMITTED` requires the platform to provide: no-follow handle opens; stable
file identity that survives hard-linking and reopening; atomic same-filesystem
hard-link creation that fails if the target exists; file `fsync`; and directory
`fsync`. The POSIX implementation supports only local filesystems for which
these operations succeed. Network, virtual, or filesystems rejecting any
required operation fail closed. On Windows, keep d4b1 reads available, but the
writer returns a fixed `DURABILITY_UNSUPPORTED` result before its first
mutation because the standard Windows directory-flush contract is not
available to this protocol. Do not downgrade `COMMITTED` to visibility-only or
best-effort durability. A future Windows durable implementation requires a
separate OS-specific review and ADR amendment before changing this rule.

## Crash and recovery classification

Recovery is one bounded state inspection and at most the next safe transition;
no search, globbing, cleanup sweep, time-based expiry, or retry loop is allowed.
Inspect only the exact digest-derived content, intent and commit leaves and the
nonce named in a strictly validated intent. The exact source is freshly
rederived from a genuine c4c2 result on every call.

| Crash/error position | Durable state that may be observed | Classification and allowed next action |
| --- | --- | --- |
| Before first temp create | No protocol files | `NOT_STARTED`; a new invocation may begin after revalidating source. |
| During temp payload write or before payload fsync | Partial nonce temp only | `UNOWNED_TEMP`; do not read as authority or delete it; stop as conflict. |
| After payload fsync, before intent link | Exact nonce temp; no intent | `UNOWNED_TEMP`; do not adopt or clean it; stop. |
| Intent linked, before intent directory fsync | Intent may survive or disappear; exact staged temp may remain | `INTENT_COMMIT_UNCERTAIN`; if an exact valid intent and its nonce temp are present, re-fsync the file and directory then continue; if intent is absent, preserve temp and stop. |
| Intent and shard fsync complete, before content link | Exact intent and exact staged payload, no target | `OWNED_NOT_PUBLISHED`; verify nonce, identity and exact bytes, then perform only the no-replace content link. |
| Content link performed, before directory fsync | Intent, target, and staged payload may exist; target and staged file must be the same identity | `CONTENT_COMMIT_UNCERTAIN`; exact-check all three and re-fsync the shard directory; mismatch or absence is conflict/unknown, never adopt. |
| Content directory fsync complete, before staging unlink | Intent plus target and staging hard links to same identity | `OWNED_LINKED`; verify and unlink only the intent-bound nonce temp, then fsync directory. |
| Staging unlink performed, before directory fsync | Intent plus single target; deletion may roll back across crash | `STAGING_UNLINK_UNCERTAIN`; require target identity/bytes exact, then re-fsync directory; remove a remaining temp only when its identity matches intent. |
| Content single-link durable, before commit-record temp | Intent and exact single-link target | `OWNED_CONTENT_NO_COMMIT`; verify then create/flush the canonical commit record temp. |
| During commit-record temp write or before its file fsync | Partial record temp only, with durable content+intent | `COMMIT_TEMP_INCOMPLETE`; no authority from temp; preserve it and stop. |
| Commit link performed, before final directory fsync | Commit may survive/disappear; exact content and intent are already durable | `COMMIT_UNCERTAIN`; if exact commit, intent and target all verify, re-fsync directory and exact-read all bytes before `COMMITTED`; otherwise preserve state and report incomplete/unknown. |
| Final directory fsync complete, before response | Exact commit, intent and target durable | `COMMITTED` replay after full exact-byte and identity verification and a fresh directory fsync. |
| Any unexpected/foreign leaf, identity drift, symlink, hard link, partial/bad record, read error, or failed fsync | State may not prove writer ownership or durability | Fixed conflict/unknown; no overwrite, repair, deletion, or inferred success. |

Every `COMMITTED` path, including replay/recovery, rederives and byte-compares
the d3b payload, strict-decodes and byte-reencodes each record, verifies
SHA-256 over the actual bytes, checks intent/commit/source/unit/ref/digest/size
relations, compares stable file identities, verifies regular single-linked
content, and fsyncs the pinned shard directory before returning. Hash equality
alone is insufficient. Exact bytes are never decoded and rewritten for the
content leaf.

## Allowed changes and acceptance

Until the trust-anchor decision is supplied, allowed changes are this ADR and
hermetic pure characterization only. No public or private filesystem writer,
mutation, recovery, persisted commit interpretation, or `COMMITTED` result is
authorized. After the trust anchor is separately frozen, a later ADR may
authorize one isolated application publication service and private filesystem
writer seam, additive exports only if indispensable, one focused hermetic test
module, and minimal packaging/scope-guard allowlists. No schema/migration,
SQLite table, child binding writer, `DomainJob` creation/transition, envelope policy, scheduling/claim,
Agent/Gateway/Prefect/Product Control/CLI/UI/runtime wiring, V2/live/production
path, or trading/research/risk/approval semantic change. Do not modify d4b1's
read-only contract. All tests use `tmp_path` or an isolated worktree; never
open, move, rename, copy, clean or otherwise inspect main-checkout `data/`.

Focused tests must use genuine original and reconciled c4c2 results, complete
c4d1 projection, and exact d3b payloads. Cover first publication, exact
committed replay, exact pre-seeded content conflict, differing pre-seeded
content, stale/malformed/cross-wired intent and commit records, each crash
boundary via narrow injected filesystem-operation faults, concurrent no-replace
claim/content/commit races, mutation and identity replacement, strict format
and bounds, exact byte/newline preservation, hard links/symlinks/path swap,
fsync failures at file and directory boundaries, and fixed secret-safe errors
with empty cause/context. Verify fixtures remain unchanged for conflict paths
and no cleanup/adoption occurs. On Windows, assert `DURABILITY_UNSUPPORTED`
before the first filesystem mutation. Do not use fixture Agent smoke: this
slice touches no orchestration.

Run the d4b2b/d4b2a/d4b1/d3b/c4d1/c4c2 focused suites, packaging/scope guards,
all V3 suites, V3 characterization, changed-file Ruff/compile/diff checks, and
the local full suite where supported. Codex independently adversarially reviews
the exact implementation head and validation evidence, sends concrete findings
to the same Claude Code session, and alone records PASS. The exact final PR
head requires Linux `focused-tests`, `v3-characterization`, and `full-suite`
all green before merge only to `v3`.

After merge, update #143/#181 with the narrow consumed and still-unconsumed
authority, fast-forward the clean primary `v3`, safely delete the merged feature
branch, and archive only this managed worktree after confirming no protected
content. If GitHub or the primary checkout is unavailable, report the exact
remaining handoff/cleanup instead of claiming completion.

Still outside this ADR: child-envelope `created_at`, `scheduled_at`, deadline,
`max_attempts`, policy version, input-ref policy beyond the existing d4b1
content ref, `DomainJob`/binding registration, all-unit atomicity, scheduling,
claim/lease, phase execution, child Agent output, COLLECT/FINALIZE, parent
finish, #260/global audit/GREEN, production adapters and every V2/live/trading
surface. No decision here changes these gates.
