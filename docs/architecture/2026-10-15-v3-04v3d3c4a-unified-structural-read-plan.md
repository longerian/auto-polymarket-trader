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
