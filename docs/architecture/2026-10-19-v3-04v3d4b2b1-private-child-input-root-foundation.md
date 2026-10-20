# V3-04V3d4b2b1 privately initialized child-input root foundation

- Status: **FROZEN CODEX ADR — d4b2b1 private-root foundation authorized; content writer is a later gate**
- Date: 2026-10-19
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `81a2618304c7d63f79c7aeb1b42ed61cb4b5e645` (PR #431)
- Plan, threat model, acceptance, and independent review: Codex
- Concrete code and tests: local Claude Code, operator-configured model

## Decision and boundary

This ADR freezes the private-root trust anchor selected by the operator,
alongside the exact byte format, no-replace protocol, durability boundary, and
crash classifications. d4b1's read-only resolver remains available for its
existing explicitly selected roots; the new writer accepts only a root that
has been initialized by the new protocol. The trust boundary is a newly created
POSIX directory owned by the current effective uid, mode `0700`, with every
store directory mode `0700` and every protocol regular file mode `0600`. The
root contains a strict versioned identity record bound to its device/inode.
The writer rechecks ownership, modes, identities, file types and no-follow
status on every call. The security model trusts processes running as that same
uid; other users cannot write, replace or remove the root or its contents.
Windows remains read-only for d4b1 and returns `DURABILITY_UNSUPPORTED` before
writer mutation because this ADR requires POSIX directory fsync and does not
define a Windows ACL/flush implementation.

An absent root is created with exclusive `mkdir(0700)`; its parent must exist,
must not be a symlink/reparse point, and every ancestor must be non-writable by
group/other or be a sticky shared directory (such as `/tmp`). Existing roots
are accepted only when the exact root record, owner, permissions and directory
identity validate. An existing root without that record, a malformed record,
wrong owner/mode, or any foreign object is a fixed rejection. Initialization
never adopts or repairs existing trees. If a crash leaves a newly made root
without a complete durable root record, it is `ROOT_INITIALIZATION_INCOMPLETE`
and remains unusable; do not repair or clean it automatically. A fresh unused
path is required. This makes the directory permission boundary—not a matching
content file or marker alone—the provenance anchor. Same-uid processes are
within the operator's trust boundary; defense against a malicious same-uid
writer is not claimed.

The full protocol below is the frozen design boundary for d4b2b. Because root
bootstrap and crash-safe content publication are independently testable and
the latter is a substantially larger filesystem state machine, this PR is
bounded to **d4b2b1: private-root initialization and verification**. It creates
only a fresh private root, its versioned root record, and fixed namespace
directories. It does not write any child-input payload, publication intent, or
commit record; it cannot return publication `COMMITTED`, recover a content
publication, or claim ownership of any content leaf. The per-unit content
writer specified below is a later independently reviewed gate.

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

For d4b2b1, expose exactly `initialize_sidecar_child_input_content_root(root)`
and `verify_sidecar_child_input_content_root(root)`. Both accept only an
explicit absolute path and reject caller-supplied source, bytes, digest, ref,
spec, handle, nonce, time, or destination leaf. Initialization creates only a
missing private root and its fixed namespace, or verifies/replays an already
initialized root. Preserve the existing lexical and filesystem rejection of
the live `data/` tree and aliases.
The later content-writer gate will accept exactly the genuine c4c2 completion,
an exact built-in integer unit ordinal, and this initialized root; it will
derive expected `SidecarChildInputContent` through unchanged d4b1 and accept no
caller-supplied payload or publication fields.

The d4b2b1 root initializer/reader performs no SQLite/DB access,
network/process/environment/clock read, Agent/Prefect/Gateway call, provider
operation, child-job/binding write, or trading operation. It must not be
imported or called by scheduler, runtime, Product Control, V2, CLI/UI, or
production workflow code. It reads no live DB or live runtime data. Later, the
content persistence writer may accept only an internally derived exact content
value through a private application-to-persistence call.

## Full content-writer follow-up contract (not part of d4b2b1)

All writer identity, intent/commit, no-replace, durability, and content crash
rules below are frozen requirements for a later d4b2b implementation gate.
They describe the later per-unit operation and do not grant d4b2b1 any content
write or publication-result authority.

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
The root initializer creates `child-inputs/sha256` as private directories;
the writer creates a missing two-hex shard by exclusive `mkdir(0700)` and
fsyncs the containing directory before creating any protocol file. All records
and temporary files for one digest are siblings inside that shard. Require the
existing d4b1 root/path checks, the new private-root proof, ordinary local
filesystem, pinned directory identity, no symlink/junction/reparse traversal,
and no-follow regular-file access. Do not accept caller-controlled path text.

The root record name is `.child-input-store-root.v1.json`. Its exact canonical
UTF-8 JSON format follows the same strict codec profile as the publication
records and has exactly these fields:

```json
{"$schema":"v3.sidecar-child-input-store-root.v1","store_id":"<32 lowercase hex>","owner_uid":"<1-16 lowercase hex>","root_identity":{"kind":"posix-dev-ino-v1","device":"<1-16 lowercase hex>","file":"<1-16 lowercase hex>"}}
```

`store_id` is 128 random bits from the OS CSPRNG. Create the marker exclusively
as mode `0600`, flush the file, reopen and verify exact bytes/owner/mode, then
fsync the root directory. Create each initial subtree directory at mode `0700`
and fsync its parent before proceeding. The root record is capped at 1,024
bytes. The initial root contains only this marker and the fixed `child-inputs`
directory; that directory contains only `sha256`; shard traversal is bounded
to the exact digest-derived shard the later writer needs. Initialization is
idempotent only for an already valid private root record; it rejects every
existing unmarked root or unexpected entry at a checked directory level.
`verify_sidecar_child_input_content_root` returns a frozen, value-only root
identity with fixed redacted `repr`; it is not a capability or publication
result. Later writers must reopen and independently revalidate all root facts.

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

## No-replace, ownership, conflicts, and commit point — follow-up gate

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

## File and directory durability; platform contract — follow-up gate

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

## Crash and recovery classification — follow-up gate

Recovery is one bounded state inspection and at most the next safe transition;
no search, globbing, cleanup sweep, time-based expiry, or retry loop is allowed.
Inspect only the exact digest-derived content, intent and commit leaves and the
nonce named in a strictly validated intent. The exact source is freshly
rederived from a genuine c4c2 result on every call.

### Codex clarification — bounded shard-name classification (2026-10-20)

The exact-leaf rule above limits which files may be opened, read, adopted,
unlinked, or treated as protocol authority. It does not prohibit observing
directory-entry names in the one pinned digest-derived shard: that bounded
name observation is required to make the crash table's `UNOWNED_TEMP` and
unknown/foreign-leaf classifications possible when a temporary's nonce is
unknown. This clarification resolves the wording for the d4b2b2a staging
boundary and does not grant authority from a filename.

Each invocation may make exactly one single-level, name-only observation of
its pinned shard, capped at 4096 entries; if more entries exist or the bounded
observation fails, return the fixed conflict/unknown result without mutation.
Classify each observed name against the fixed protocol grammar. Grammar-valid
entries for other full digests sharing the two-hex shard are co-tenants and
are ignored for this invocation. An orphan temporary for this invocation is
classified as `UNOWNED_TEMP`, preserved, and never opened. Any unrecognized
name is a fixed conflict and is preserved. The only leaf access allowed is
the current digest's exact target, intent, and commit names, plus temporary
names from a strictly validated matching intent. After a transition, prove
the required final state through those exact names and their file identities;
do not enumerate the shard a second time. The entry cap makes name
classification bounded; reaching the cap fails closed. Before a fresh staging
transition, require at least three free entry slots under this cap for the
payload temp, record temp, and intent leaf that can coexist at a crash boundary.
If that headroom is unavailable, refuse before mutation so this writer cannot
create a state that its next bounded recovery cannot inspect.
To keep that capacity decision valid across concurrent calls, acquire an
exclusive nonblocking advisory lock on the pinned fixed `sha256` namespace
directory before shard creation, observation, or protocol mutation, and hold
it through final descriptor revalidation. Contention is a fixed conflict with
no mutation; unavailable or failed locking is the fixed durability refusal.
The kernel lock adds no protocol leaf and is released when the pinned
descriptor closes, including process termination.

For clarity, `UNOWNED_TEMP` is the result when this digest has one or more
temporary names but no exact intent leaf governing this publication. If an
exact, canonical, durable intent is present and validates against the fresh
source and its nonce-bound staged payload, temporary names for other nonces
are preserved and ignored; recovery opens or unlinks only the names bound by
that validated intent. Such extra names never establish ownership and never
change the disposition of the independently validated intent state. A
malformed/foreign intent or any mismatch at the intent-bound names remains a
fixed conflict.

Root initialization is a prerequisite and has its own conservative boundary:

| Crash/error position | Durable state that may be observed | Classification and allowed next action |
| --- | --- | --- |
| Before exclusive root `mkdir` | Selected root absent | `NOT_INITIALIZED`; a new call may initialize it. |
| After root `mkdir`, before complete root marker | Private empty/partial root, possibly a partial fixed marker | `ROOT_INITIALIZATION_INCOMPLETE`; refuse this root permanently; do not repair, remove, or adopt it. Choose a fresh absent path. |
| Root marker file fsynced, before root directory fsync | Marker may survive or be absent after crash | If absent or malformed, `ROOT_INITIALIZATION_INCOMPLETE`; if exact marker is present, verify root identity/uid/mode and fsync the root directory, then continue initialization. |
| Root marker and root directory fsync complete, before subtree creation | Valid private root record; subtrees absent | `ROOT_READY_SUBTREES_PENDING`; create only the fixed missing subtrees with exclusive `mkdir(0700)` and fsync each parent. Any unexpected entry is conflict. |
| Subtree created, before parent directory fsync | Subtree may exist or disappear after crash | Revalidate exact directory identity/type/uid/mode; fsync its parent before use. A mismatch is conflict. |
| Root marker and fixed subtrees durable | Valid private root | `ROOT_READY`; proceed to source-bound publication. |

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

For d4b2b1, allowed changes are limited to one isolated application root
initializer/verifier, its private POSIX root-record filesystem seam, additive
exports only if indispensable, one focused hermetic test module, minimal
packaging/scope-guard allowlists, this ADR and a factual Codex review record.
The later content writer must not be implemented in this PR. No schema/migration,
SQLite table, child binding writer, `DomainJob` creation/transition, envelope policy, scheduling/claim,
Agent/Gateway/Prefect/Product Control/CLI/UI/runtime wiring, V2/live/production
path, or trading/research/risk/approval semantic change. Do not modify d4b1's
read-only contract. All tests use `tmp_path` or an isolated worktree; never
open, move, rename, copy, clean or otherwise inspect main-checkout `data/`.

For d4b2b1, focused tests use only `tmp_path` roots. Cover fresh exclusive
initialization, exact replay of a valid private root, source-independent fixed
root-record bytes/schema, strict decode/re-encode, malformed and pre-existing
unmarked roots, wrong uid/mode, symlink/reparse and writable/shared ancestors,
root or marker identity replacement, every initialization crash point,
secret-safe errors with empty cause/context, and no adoption/repair/cleanup.
Verify root and fixed directory modes, file mode, owner and fsync order on
supported POSIX. On Windows, assert `DURABILITY_UNSUPPORTED` before the first
filesystem mutation. Prove this API writes no content/intent/commit leaf and
returns no `COMMITTED` disposition. Do not use fixture Agent smoke: this slice
touches no orchestration.

The later writer gate must add the c4c2 original/reconciled scenes and all
content publication, replay, crash-matrix, no-replace, exact-byte, race, and
fsync tests listed above; it is independently required before any content
`COMMITTED` result exists.

Run the d4b2b1/d4b2a/d4b1 focused suites, packaging/scope guards, all V3 suites,
V3 characterization, changed-file Ruff/compile/diff checks, and the local full
suite where supported. Codex independently adversarially reviews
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
