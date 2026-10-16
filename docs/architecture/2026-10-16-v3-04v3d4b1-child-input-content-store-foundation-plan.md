# V3-04V3d4b1 isolated child-input content store foundation

- Status: **FROZEN CODEX ADR — narrow read-only foundation**
- Date: 2026-10-16
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `42aebc370fd4e480b236df70412ff650ddf6f1d5` (PR #414)
- Plan, acceptance, and independent review: Codex
- Concrete code and tests: local Claude Code, operator-configured model

## Decision

This slice defines a single canonical child-input content namespace and a
strict **read-only** resolver for bytes already present in an explicitly
selected isolated V3 root. It does not publish, commit, adopt, repair, or
register anything. The resolver derives its expected bytes exclusively from
one genuine c4c2 `COMMITTED` completion via the complete c4d1 projection and
d3b `encode_sidecar_child_input_payload`; it never trusts a supplied digest,
copied spec, caller-supplied bytes, pathname, or a root as source authority.
The returned exact bytes prove only a verified read at that instant. They do
not prove a durable child-input publication or authorize an envelope/job.

The d4a ADR proved that a hash-shaped ref is structurally admissible even
when no artifact exists. C2b's immutable Agent-output protocol has a
different C2a receipt authority and cannot be imported as child-input write
authority. A safe writable content store would need its own pre-publication
authority, ownership marker, no-replace publication, fsync boundary, and
crash/commit-uncertainty recovery. These decisions are outside this small PR.
In particular, an existing file with matching bytes is not silently adopted
as a **committed** publication. A later ADR must define that state machine.

## Namespace and pure derivation

The exact version-1 reference grammar is
`v3://child-inputs/sha256:<64 lowercase ASCII hex>`; its logical store path
is exactly `child-inputs/sha256/<first-two-hex>/<full-64-hex>.json`. This is
one fixed relative path derived internally from the digest, not a filesystem
path supplied by a caller. Uppercase, truncated/extended digest, extra
separator/query/fragment, drive/UNC/backslash, percent encoding, Unicode,
NUL/control, dot segments, and any alternate spelling are rejected rather
than normalized. The digest alone is never an authorization to read bytes.

The public derivation accepts only a genuine original or reconciled c4c2
completion plus an exact built-in integer unit ordinal in its complete
descriptor inventory. It reprojects all units through c4d1, selects exactly
one matching ordinal, encodes its exact d3b child input bytes, and returns a
frozen, value-free-repr value with the canonical ref, digest, and immutable
bytes. No caller may provide or override a spec, handle, source member, hash,
or payload. Repeating the same genuine source yields byte-identical values;
altering a bound source or handle changes the digest or fails genuine-source
validation. This is still pure data, not a publication permission.

## Read-only resolver and filesystem boundary

The resolver accepts an explicit absolute existing ordinary root, the genuine
completion, exact unit ordinal, and the exact canonical ref to be checked.
The root is a storage location, not policy authorization. Reject a root in
the repository's live `data/` tree and reject symbolic-link, junction, or
reparse aliases and non-directory ancestors. The exact `child-inputs/sha256`
subtree and the two-hex shard directory must already exist; the resolver
creates nothing. It never follows a symlink/reparse point in any component,
never opens a directory/special file as content, and refuses hard-linked
content (`st_nlink != 1`). It pins and compares root, directory, and file
identity before/after the bounded read; use no-follow descriptor operations
where available and fail closed if a platform cannot establish a safe read.
Do not rely on `Path.resolve()` alone. Read at most the d3b payload ceiling
plus one byte (1,048,577); reject missing, empty, oversized, truncated,
changed, or unreadable files. Compare the exact bytes, size, and SHA-256
against the freshly derived canonical payload. Do not return unverified bytes
or treat a matching digest alone as success. Any filesystem or hostile-value
failure is a fixed, value-free typed rejection with suppressed exception
chaining; no path, ref, content, source exception, handle, or secret leaks.

The resolver is read-only. Even a successful read establishes no durable
`COMMITTED` marker, persistence replay truth, or enduring immutability if a
privileged external actor later mutates the file. Existing files in hermetic
tests are fixtures, not claimed product publications. The future writable
protocol must reverify the exact bytes and supply its own ownership/commit
proof before a registration policy can use the ref.

## Module, safety, and tests

Add one isolated module under `trader/application/` for pure namespace/source
derivation and a narrow `trader/persistence/` read-only filesystem resolver
only if the two boundaries remain explicit. Add public exports only as needed,
one focused hermetic test module, and minimal packaging/scope guard additions.
No schema/migration, `CandidateStore` mutation API, child/binding writer,
DomainJob creation or transition, Agent/Gateway/Prefect/scheduler/Product
Control/CLI/UI/runtime wiring, V2/live DB/data access, production OpenClaw,
or strategy/research/risk/approval/trading/execution behavior may change.

Tests use `tmp_path` on Windows and WSL/Linux, genuine multi-unit original
and reconciled c4c2 sources, and exact d3b byte vectors. Cover source/handle
drift, ordinal and ref grammar, a supplied ref for the wrong genuine unit,
same-byte repeat reads, different bytes at the same path, SHA collision
simulation where feasible, absent/empty/truncated/oversized/tampered bytes,
nonregular files, hostile path components and root aliases, symlinks/reparse
points, hard links, path replacement/concurrent mutation, permission errors,
and value-free exceptions. Verify no file creation/repair and no SQLite row
change. A future publisher must separately test same/different content
replay, no-replace, partial write, fsync/link/commit uncertainty, and recovery;
this read-only PR must not claim those guarantees.

Run focused predecessor and new tests, all V3, Windows-compatible
characterization, Ruff, compile, packaging/scope guards, and diff checks.
Codex reviews the exact Claude diff independently, returns findings to the
same Claude Code session until review PASS, and alone records PASS. The final
PR head must pass Linux `focused-tests`, `v3-characterization`, and
`full-suite` before merge only to `v3`.

Rollback removes these isolated modules, exports, tests, and ADR; there is no
schema or product artifact to migrate or delete. After merge, update #143 and
#181, fast-forward the clean primary `v3`, and remove only the merged branch
and worktree if they contain no `data/` or protected contents.

Still unconsumed: durable immutable publication/commit/recovery, root
ownership policy, authorized `created_at`/`scheduled_at`/deadline/attempts,
policy version/fingerprint and replay invalidation, all-unit registration,
claim/lease fence, admission/retry, sequence 5+, child Agent output,
COLLECT/FINALIZE, parent finish, #260 global audit/GREEN, adapters/runtime,
V3-10 cutover, and all trading authority.

## Codex independent implementation review R1 — CHANGES REQUIRED

Reviewed exact Claude implementation `8d21899`; the implementer did not
self-approve. Three independent, isolated probes reproduced gaps within the
frozen read-only contract:

1. The exported `read_verified_sidecar_child_input_content` seam accepts a
   canonical store path carrying digest A with payload/hash B. A tmp-path file
   named for A but containing B returned B successfully. Require the path's
   embedded digest to equal the expected digest and keep the source-derived
   application resolver as the only public entry that can be mistaken for
   genuine child-input resolution. Direct low-level bytes/hash/path arguments
   must not be presented as source authority.
2. `_LIVE_V2_DATA_DIRECTORY` resolves to **this task worktree's** `data/`,
   while the integrated primary checkout's real `data/` is elsewhere. A
   read-only predicate probe of the primary path returned not refused. Deny
   any `data/` component conservatively before `realpath`, `stat`, or open,
   and recheck the resolved spelling; also reject symlink/reparse aliases
   before following them. Never probe the real tree while fixing this.
3. `_verified_read` asks `os.read` for a full 1 MiB again after already
   consuming 1 MiB. A controlled read oracle returned 2 MiB before rejection,
   violating the ADR's at-most-1,048,577-byte bound. Cap each request to the
   remaining allowance (including the one-byte overflow probe), then reject
   on overflow. Add the exact reproduced regression.

Correct these in the same Claude Code session and add focused tests. Preserve
the no-write scope and the existing positive controls. Codex will re-review
the revised exact head; no PASS is recorded.

## Codex independent re-review R2 — CHANGES REQUIRED

The same-session Claude correction `c6b1374` closes all three R1 probes:
path/payload digest mismatch rejects, the primary checkout's `data/` is
refused before access, and a changing file's read requests are exactly
`[1_048_576, 1]`. The low-level seam is no longer a package export.

One public-root-input error boundary still leaks caller text. Passing a
`str` subclass whose `strip()` raises `RuntimeError("HOSTILE_ROOT_SECRET")`
to `_resolve_root` returns that raw exception and secret. An absolute string
containing NUL yields raw `ValueError` from `lstat`. The composed public
resolver passes its root directly to this function after genuine-source
derivation, so both are reachable through that entry. Normalize malformed
root type/method behavior and filesystem `ValueError` to one fresh fixed
value-free typed root rejection, with no cause/context. Prefer exact built-in
root input types or a safe conversion boundary; preserve valid `Path` and
`str` controls and the lexical-before-IO `data/` refusal. Add reproducing
tests without touching any real `data/` path. Codex will re-review; no PASS.

## Codex independent re-review R3 — CHANGES REQUIRED

The same-session Claude correction `78d1498` closes both R2 root probes:
hostile `str` subclasses and embedded NUL paths now yield fresh fixed root
rejections with no cause or context. The repeated module failure was also
correctly traced to a test fixture that created the same two-hex shard twice;
the fixture now permits the existing shard.

One filesystem-error edge still violates this ADR's value-free error
contract. A missing leaf in a hermetic tmp root returns the fixed public
`SidecarChildInputContentReadRejection`, but its `__context__` is the original
`FileNotFoundError` with the exact filesystem filename attached. The low-level
reader calls `_reject()` from inside `except OSError`; `raise ... from None`
hides the context in the default traceback but does not remove it from the
exception object. This is reachable through the composed public resolver
after genuine-source derivation. Normalize OS failures outside active
handlers, as R2 did for roots, across the new resolver's absent-subtree,
open/read/stat and permission paths. Assert fresh fixed value-free exception
text with both `__cause__` and `__context__` `None` for missing file,
permission denial and another injected filesystem failure, alongside valid
controls. Do not echo a filename or raw OS exception in any returned error,
and retain no-write/no-retry behavior. Codex will re-review; no PASS.

## Codex independent re-review R4 — cross-platform test correction required

Claude's same-session `e831b3c` closes the R3 missing-leaf and injected-read
probes: each now has fixed text and `__cause__ is __context__ is None`.
Changed-file Ruff/compile/diff checks also pass. Independent WSL/Linux
focused tests report **180 passed, 1 skipped, 1 failed**. The sole failure is
`test_symlinked_leaf_rejects`: the test requires content-mismatch text, but
POSIX `O_NOFOLLOW` rejects the leaf at `os.open` and returns the fixed
content-unreadable text. Windows fallback reaches the later lstat mismatch.
Both are valid fail-closed outcomes under the ADR; the test must assert the
correct platform/branch outcome (or accept exactly these two fixed categories)
while still verifying no bytes, no cause/context, and no write. No resolver
semantics should change just to satisfy the test. Revise the focused test in
the same Claude Code session and rerun it on both Windows and WSL/Linux.
Codex will review the revised exact head; no PASS is recorded yet.

## Codex final independent implementation review — PASS

Codex independently re-reviewed exact Claude implementation/test head
`2484739` after same-session R1–R4 corrections and records **review PASS**.
The implementer did not self-approve. The source-derived public resolver
requires one genuine c4c2 result, complete c4d1 reprojection, exact d3b
bytes, exact unit ordinal and canonical reference; the private reader checks
the fixed path/digest/bytes relation and an existing ordinary isolated file
with bounded no-follow/identity-checked access. It returns an instantaneous
byte observation only. There is no publication, durable commit, ownership,
registration, envelope policy, scheduling, runtime caller, or trading action.

Codex reran the R1 path/payload mismatch, real-primary-`data/` lexical
refusal, and growth-read-bound probes; each now rejects, with read requests
`[1_048_576, 1]`. R2 hostile root subclass and NUL probes now yield fixed
fresh typed errors with no cause/context. R3 missing-leaf and injected-read
probes now likewise have no value-bearing exception context. R4 POSIX
`O_NOFOLLOW` symlink refusal and Windows identity-fallback refusal are both
tested as exact fixed categories. Independent exact-implementation-head
Windows focused new/d4a/packaging tests: **55 passed, 1 skipped**;
independent WSL/Linux new module: **36 passed, 1 skipped**; Claude's same-head
WSL new+d4a+d3b selection: **181 passed, 1 skipped**. Claude's local Windows
all-V3 batches before the final test-only R4 correction reported
**3,775 passed / 10 skipped** plus **1,394 passed**; the final test-only
module ran clean on both platforms. Changed-file Ruff, compilation,
`git diff --check`, clean-worktree and scope inspection pass. This is local
review evidence, not a claim of Linux full-suite CI.

The final PR head still requires Linux `focused-tests`,
`v3-characterization`, and `full-suite` green before merge only to `v3`.
