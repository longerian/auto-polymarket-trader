# V3-04V3d3c4a unified parent, binding, and child structural read

Status: **FROZEN CODEX PLAN — implementation pending**  
Date: 2026-10-15  
Parent / semantic ledger: #143 / #181  
Base and sole merge target: `v3` at `d5dcbad07d0fa16e76f06d7f610a469f76ae96f1` (PR #406)  
Plan, acceptance, and independent review: Codex  
Concrete code and tests: local Claude Code, operator-configured model

## Decision and trust boundary

Add one narrowly scoped, read-only structural proof of a **single completed
SQLite read view** containing the registered occurrence, its full bounded
parent job projection/transition/checkpoint chains, the entire v14 child
binding batch, and every bound child's current projection/full bounded
transition ledger. Validate the genuine c4c2 COMMITTED completion through the
existing c4d1 handoff before any store access. Derive the occurrence, parent,
sequence-4 source, and complete ordered child spec set exclusively from that
source. A copied spec, caller-chosen occurrence, subset, row, identity,
checkpoint, envelope, or policy override is not a request authority.

The repository owns exactly one plain `BEGIN`/`COMMIT` read transaction on the
already validated isolated V3 connection. Its first occurrence-scoped read
starts the SQLite snapshot. Every parent, checkpoint, binding, and child query
must run before that same commit. Never call d3c1, d3c2, or d3c3 **public**
readers in sequence and combine their separately committed results. Reuse
their strict V3-02 and sidecar decoders, pure chain validators, d3b canonical
complete-batch validator, and c1/c2/c3 source/initial-snapshot checks; a
private no-transaction query or pure validation extraction is allowed if it
preserves each existing public API and its error behavior. Do not duplicate a
weaker codec or trust a shape-valid injected port scene without rerunning its
complete strict semantics.

One to 64 binding rows must prove the whole c4d1 ordered membership, all four
canonical BLOB/digest pairs, redundant columns, c4d1 identities, exact
sequence-4 checkpoint and carried predecessor metadata, bound initial
SCHEDULED child snapshot, every event's exact scalar/enum/class shape,
canonical fingerprint and accepted kernel transition, chain continuity, and
current projection equality. The parent registration fingerprint, exact job
type/subject, complete parent event ledger and checkpoint prefix/head must
likewise agree with the genuine source. A historical sequence-4 source under
a valid head 5–8 must be reported distinctly from head exactly 4. Later
parent/child status, attempt and lease values are observations only.

The result is plain immutable fixed-repr **UNTRUSTED STRUCTURAL evidence of
one completed read view**. It has no capability or writer. It does not prove
durable all-unit registration, exact replay after restart, current ownership,
a claim/lease write fence, envelope/input/deadline/max-attempts policy,
admission or schedulability, child success, parent finish, or run GREEN. A
historical sequence-4 source never mints new-write permission. A completed
read view provides no fence against a writer committing afterward.

## Module and resource boundary

Prefer one new private persistence seam constructed additively by
`CandidateStore` and one small application composition, plus focused tests,
errors/exports, and minimal additive scope-guard registrations. Existing
public readers and predecessor semantics remain unchanged. Repository input
is only the occurrence id derived from the genuine source. Its returned scene
is plain data; the application independently compares the entire scene to
that source and rejects any internally inconsistent injected scene.

Bound the read before materializing payloads: at most 65 binding scalar/length
rows to detect a 65th; each of the four binding BLOBs at most 1 MiB; at most
16 MiB **aggregate** binding BLOB bytes; at most 65 parent events, 65 per
child and 4,160 child events in total including overflow probes; and at most
nine checkpoint rows for the fixed eight-cell chain. The aggregate BLOB limit
is a proof resource ceiling, never an admission, retry, deadline, or scheduler
rule. A bound exceeded is typed no-proof corruption/unsupported-history,
never a truncated or partial result. Avoid unbounded joins and pre-materialize
no child payload until batch cardinality and aggregate lengths pass.

Reject malformed or non-genuine requests before port IO; reject an absent
registered occurrence distinctly; return `None` for zero binding rows only
after one successful registered-occurrence read; present partial, oversized,
cross-wired or corrupt evidence is corruption. Missing/duplicate/gapped,
foreign, forged or noncanonical events/checkpoints; initial snapshot or
current projection drift; source-byte/metadata mismatch; and parent/child
cross-occurrence identity drift all fail closed. `BEGIN`, SQL, `COMMIT`, or
rollback uncertainty is read-unavailable, never absence or proof. Normalize
hostile port values and errors to fresh fixed value-free typed errors with no
exception cause/context; never echo IDs, handles, refs, tokens, paths,
digests, SQL, payloads, or hostile exception text. No retry, repair, clock,
network, file, provider, or writer action follows a failure.

No schema migration, binding/job writer, atomic registration, replay resolver,
policy, Agent/Prefect/scheduler/Product Control/CLI/UI/runtime caller, V2/live
`data/` or production access, or strategy/research/risk/approval/trading/
execution change belongs to this PR. #229 actually tracks dual-judge
`--max-batch` retryable-head starvation; #260 tracks expected-versus-actual
dual-judge transcripts. Neither grants V3 scheduling or GREEN authority.

## Acceptance, review, and rollback

Use `tmp_path` V3 stores with genuine c4c2 source and test-only raw SQL
fixtures. Cover head 4 and valid historical head 5+, zero/complete/partial/
overlarge binding batches, exact source bytes and predecessor metadata,
initial/current projection drift, missing/duplicate/gapped/forged event and
checkpoint records, cross-occurrence/child wiring, malformed canonical data,
and the aggregate/per-ledger resource ceilings. Demonstrate one coherent
parent/binding/child view against a competing connection changing rows around
the first scoped read, and demonstrate that combining existing separate
public readers cannot serve this API. Inject SQL/commit/rollback uncertainty
and hostile port errors/data; all failures must remain fixed-text and fail
closed. No test touches live `data/` or creates a production child writer.

Run focused affected tests, all V3, Windows-compatible characterization,
changed-file Ruff check/format, compilation, diff/scope checks, and local full
suite where supported. Codex independently reviews the exact Claude diff,
returns concrete findings to the **same Claude Code session** until PASS, and
alone records PASS. The final PR head must pass Linux `focused-tests`,
`v3-characterization`, and `full-suite` before merge only to `v3`.

If the full bounded one-view proof is not safe in one small PR, stop at this
ADR plus characterization or a smaller no-transaction pure seam; do not grow
into a writer or resolver. Rollback removes only this read seam, composition,
tests, exports, and ADR. After merge, record narrow consumed/unconsumed facts
on #143/#181, fast-forward the clean primary `v3`, remove the merged local and
remote feature branch, and remove this task's worktree only if it has no
`data/` or protected content; never force-delete such a worktree.

Still unconsumed: atomic all-unit registration writer, true exact replay
resolver, authorized envelope/input/deadline/max-attempts policy, claim/lease
write fence, sequence 5+ execution meaning, AgentResult/output,
COLLECT/FINALIZE, parent finish, #260 global audit/GREEN, adapters and
runtime, V2/production/cutover, and every trading-related semantic.

## Codex independent implementation review R1 — CHANGES REQUIRED

Reviewed exact Claude implementation `0284afa`. The implementer did not
self-approve. Two independent injected-connection probes against the new
repository reproduce one fixed-error/failure-classification defect:

1. After a genuine complete scene, a connection wrapper that raises
   `SidecarUnifiedReadCorruption("HOSTILE-SQL-SECRET")` from the first scoped
   `SELECT` is propagated by the repository's broad `except PersistenceError:
   raise` branch. SQL/read failure must be fresh fixed-text **unavailable**,
   never caller-supplied corruption text or category.
2. After one present binding row is corrupted, a connection wrapper that
   raises `RuntimeError("HOSTILE-ROLLBACK-SECRET")` from `ROLLBACK` escapes
   `_rollback`, carrying both the hostile text and prior corruption context.
   A failed cleanup must supersede the prior category as fresh fixed-text
   **unavailable** with no cause/context.

Correct only the new unified repository's transaction/error boundary and add
the two reproduced hostile-connection regressions. Preserve its single read
transaction, existing public predecessor readers, data validation and narrow
scope; no writer, policy or runtime change. Return a committed revision and
validation evidence from the **same Claude Code session**. Codex alone will
review the next exact head; **no PASS** is recorded.

## Codex independent re-review R2 — CHANGES REQUIRED

Reviewed exact Claude revision `63fdb5c`. The two original hostile-text
probes now normalize, but the new whitelist still infers **error origin from
error text**. An independent isolated scene probe wraps the first scoped
`SELECT` and raises
`SidecarUnifiedReadCorruption(_OVERSIZED_BATCH_TEXT)` from the connection.
The new repository returns that fresh **corruption** category even though no
batch query ran and the only event was a SQL/read failure. The revision's new
whitelisted-text test explicitly accepts this false category. A hostile
connection can spoof any known fixed text; exact wording cannot prove that
the repository itself classified persisted data.

Distinguish the **source** of failure: errors emerging from `BEGIN`, every
SQL execute/fetch, `COMMIT`, and rollback uncertainty must be fresh fixed
`SidecarUnifiedReadUnavailable` regardless of their class or wording;
repository-owned pure/data validation may keep its distinct fixed rejection
or corruption category. A narrow private SQL/fetch wrapper or equivalent
internal sentinel is acceptable. Preserve the one read transaction and
predecessor API behavior; do not broaden into writer/policy/runtime work.
Replace the whitelisted-text edge test with this reproduced spoofed-known-text
SQL regression and cover the same issue at another query or commit if useful.
Return a committed same-session revision with focused validation. Codex alone
reviews the next exact head; **no PASS** is recorded.

## Codex independent re-review R3 — CHANGES REQUIRED

Reviewed exact Claude revision `f11a9be8e97b9d780550276735db87689afe09fb`.
The R2 first-SELECT and commit typed-spoof probes now yield fixed
read-unavailable, and the original R1 probes stay closed. One remaining
independent hostile-cursor probe still leaks value-bearing text **after a
successful fetch**: a wrapper returns `[EvilRow()]` for the bounded full
binding-row query, where `EvilRow.__getitem__` raises
`SidecarUnifiedReadCorruption("HOSTILE-ROW-SECRET")`. The private `_rows`
wrapper successfully returns the list; `_structural_row` accesses a field
outside its SQL/fetch fence, and the transaction handler treats the injected
exception as its own corruption. The public read raises `ReadCorruption` with
the hostile text. A similar hostile row in the scalar length preflight must
also fail fixed-text, never leak.

Fence the **shape/source of rows returned by the SQL wrappers before any
field access**, or safely normalize every post-fetch field access, while
preserving strict decoder results for genuine `sqlite3.Row` values and the
existing present-corruption versus read-unavailable separation. Add the
reproduced full-binding-row regression and a scalar-preflight hostile-row
regression. Keep the one transaction, resource limits and read-only scope;
do not change predecessor public readers, schema, writer, policy or runtime.
Return a committed same-session revision and focused evidence. Codex alone
reviews the next exact head; **no PASS** is recorded.

## Codex independent re-review R4 — CHANGES REQUIRED

Reviewed exact Claude revision `f10b4bf`. The R3 field-access probes now
normalize, but `_cell` only fences `row[key]`, not the **returned scalar**.
An independent genuine isolated scene probe serves one fetched binding-row
object whose `__getitem__` returns `EvilScalar`; its `__ne__` raises
`SidecarUnifiedReadCorruption("HOSTILE-COMPARE-SECRET")`. The first parent
identity comparison in `_structural_row` leaks this text as a public
`ReadCorruption`. The row is supplied by the cursor, not a genuine
`sqlite3.Row`, and no internal corruption finding can be inferred from its
exception. A hostile scalar returned by a preflight slice or checkpoint-row
access must likewise not escape during later comparison/iteration.

Also, the new `_rows()` calls `list(fetchall())` on a cursor-supplied
container without a limit. A hostile cursor can return an arbitrarily long or
nonterminating iterable despite the SQL `LIMIT`, defeating the frozen whole
view resource ceiling. A real SQLite `fetchall()` already returns a bounded
list because of the query; do not consume arbitrary cursor iterables without
an explicit cap.

Fence the exact fetched row/container/value contract, or keep **all**
post-fetch access, comparison and iteration inside a source-aware fixed-error
boundary, while preserving genuine `sqlite3.Row` corruption classifications.
Add the reproduced scalar-comparison regression and a finite over-limit
cursor iterable regression that proves only the documented bound is consumed.
Keep the one read transaction, predecessors and narrow read-only scope.
Return a committed same-session revision and focused evidence. Codex alone
reviews the next exact head; **no PASS** is recorded.

## Codex independent re-review R5 — CHANGES REQUIRED

Reviewed exact Claude revision `d689a62`. The R4 scalar-comparison leak now
normalizes, but its new bounded iterator consumes **66** rows when called
with `_READ_ROW_LIMIT = 65`; the new test asserts 66. The frozen ADR and
repository contract specify **at most 65 binding scalar/length rows**, with
the **65th itself** detecting overflow. The same off-by-one applies to the
65-row event and nine-row checkpoint read budgets. A hostile cursor cannot be
allowed one extra row simply because it ignores SQL `LIMIT`.

Make the private multi-row helper require its explicit finite limit and stop
after consuming **at most that limit**, then let the existing `len >= limit`
classification detect overflow. Change the hostile iterable regression to
assert exactly 65 of 10,000 binding rows consumed, and cover at least one
event or checkpoint budget similarly. Preserve genuine `sqlite3.Row`
classification, one transaction, and the R1–R4 fixed-text corrections. This
is a narrow resource-bound correction only. Return a committed same-session
revision and focused evidence. Codex alone reviews the next exact head;
**no PASS** is recorded.

## Codex independent re-review R6 — PASS

Codex independently reviewed exact Claude implementation
`d8a203f95149367a46d4023e306e4d999fc2fcae` after R1–R5 corrections in
the same local Claude Code session. The implementer did not self-approve.
The one repository-owned `BEGIN` read view covers occurrence registration,
the full bounded parent event/checkpoint chains, the complete binding batch,
and every referenced child projection/full bounded event ledger. The
application revalidates the genuine c4c2/c4d1 source, d3b canonical complete
batch, exact carried sequence-1/2/3 metadata and sequence-4 record, each
bound initial SCHEDULED snapshot, and strict parent/child event semantics.
Head exactly 4 is distinguished from a valid historical head 5–8. The
result remains **UNTRUSTED structural evidence of one completed read view**;
no registration, replay, claim/lease, policy, scheduling, child-success,
parent-finish, GREEN or trading authority is conferred.

Independent isolated V3 probes on this exact code head re-exercised SQL
fixed-text spoofing, hostile fetched-row scalar comparison, and failed
rollback: all yield fresh fixed value-free `ReadUnavailable` with no cause or
context. A hostile 10,000-row iterable was consumed for exactly 65 binding
rows and nine checkpoint rows, including each frozen overflow probe. The
earlier R1–R5 findings are closed; the new repository never composes the
predecessor public readers. **Codex review PASS** applies to this exact
implementation and this factual ADR review record only.

Independent local Windows validation: all V3 tests **5,510 passed / 10
skipped**; Windows-compatible `v3_characterization` **22 passed**; changed
Python Ruff check, new-file Ruff format, compilation and diff whitespace
checks passed. Full Windows characterization collection is blocked by four
unchanged POSIX `fcntl` imports; this is not a Windows full-suite claim.
The **exact final PR head** still requires Linux `focused-tests`,
`v3-characterization`, and `full-suite` green before merge only to `v3`.
