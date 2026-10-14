# V3-04V3d3c1 persisted child-binding structural read foundation

Status: **IMPLEMENTED — CODEX INDEPENDENT REVIEW PASS (2026-10-14)**
Date: 2026-10-13
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3`; initially `0897a01b8e358530d40228ba08e7a463b3d6583d` (PR #396), rebased onto `24728fd306887d1126d9172a168bda572ac10ca4` (PR #397)
Plan, acceptance, and independent review: Codex
Concrete code and test implementation: local Claude Code, operator-configured model

## Decision and scope

Add one narrow read-only seam for the v14 `daily_review_sidecar_child_job_bindings`
relation. A caller with one genuine c4c2 committed completion may request a
bounded persisted row snapshot and use the existing d3b pure codec to compare
all four canonical BLOB/digest pairs, every redundant d3a column, and the full
ordered c4d1 occurrence/unit/spec membership. The result is **UNTRUSTED /
STRUCTURAL evidence of one consistent read view only**. It is not a durable
registration verdict, exact replay resolver, current-head/claim/lease proof,
authorized policy, admission, schedulability, child success, parent success, or
run GREEN claim. It has no capability or write method and cannot be handed to a
writer as authorization. A later strict durable resolver must independently
prove the complete parent job-event and checkpoint chains and the exact current
job rows; this slice must not imply those proofs.

The actual #229 concerns dual-judge `--max-batch` retryable-head starvation;
the actual #260 concerns a dual-judge expected-versus-actual transcript-count
audit cron. Neither authorizes V3 child scheduling or V3 global GREEN. Future
child deadline, `max_attempts`, `input_ref`, admission, capacity, fairness and
retry policy needs a separate decision. This plan corrects forward references
without rewriting historical ADRs or issues.

## Implementation boundary

1. Keep the d3b codec pure and outside persistence. Add a narrow repository
   read over the store-owned, identity-validated connection, plus a small
   application composition that first validates the genuine c4c2 source by
   the existing c4d1/d3b handoff, then reads by its derived occurrence id,
   then invokes `validate_sidecar_child_binding_evidence_rows`. No caller-
   supplied occurrence, count, copied spec, subset, row, or source payload may
   override that genuine source. A complete structural result may reuse the
   existing plain d3b structure; a present but incomplete/invalid set is never
   returned as `None` or a shorter prefix. Public names/docs must state
   `structural` / `untrusted`, not `resolve`, `registered`, or `replay`.
2. The repository uses one SQLite `BEGIN` read transaction through `COMMIT`
   for the occurrence presence check, scoped binding rows, and per-row local
   foreign-key existence/correlation checks. It reads at most 65 rows ordered
   by ordinal, so a 65th row is typed corruption and no unbounded result is
   materialized. Zero rows is `None` only after a successful read of an
   existing occurrence; 1..64 rows are copied as exact 42-column values,
   preserving BLOB bytes without coercion. No second read after commit may be
   used to repair an incomplete snapshot. Concurrent writer changes before or
   after the read do not turn this snapshot into current durable truth.
3. Check the three v14 foreign-key targets exist for each present row within
   that read view, and reject local occurrence/checkpoint identity drift. This
   is referential/row-shape checking only: do not decode or assert the entire
   parent transition or checkpoint chain, current head, exact persisted child
   `DomainJob` event chain, claim, lease, or schedule policy. The d3b validator
   checks every BLOB independently under its canonical UTF-8 JSON profile,
   recomputes the four SHA-256 digests, validates the embedded accepted handle,
   exact initial snapshot/envelope agreement and complete 1..64 canonical
   membership against the genuine completion. Reuse that validator rather
   than a weaker duplicate decoder.
4. Classify malformed request/genuine-source failure separately from present
   structural corruption. Duplicate, partial, oversized, cross-wired, bad
   canonical bytes/digest, local FK drift, or malformed present rows are typed
   fixed-text corruption. SQLite read, transaction begin/commit, or rollback
   failure is typed read-unavailable/uncertain, never absence or corruption.
   Suppress value-bearing exception chaining and never expose ids, handles,
   input bytes, refs, tokens, paths, digests, SQL text, or hostile exception
   text in messages or repr. No retry, repair, cleanup, row write, claim,
   provider call, clock or network access follows any failure.
5. No schema migration, binding/job write API, batch registration transaction,
   child `DomainJob` creation, parent transition/lease change, envelope or
   input-ref policy, Agent/Prefect/scheduler/Product Control/CLI/UI/runtime
   connection, V2/production/`data/` access, or trading semantic change.
   Keep the existing d2 no-writer guard meaningful; if a read-only method
   triggers its name-based assertion, narrow that assertion to writes rather
   than hiding the read method or weakening the absence of a write seam.

## Acceptance and rollback

Hermetic `tmp_path` V3-store tests use a genuine predecessor scene, including
original and reconciled accepted proofs, and test-only SQL fixture rows. They
must demonstrate exact complete reads, zero-row absence, one consistent read
view under a competing connection, and rejection of 65 rows, missing/extra/
duplicate/cross-wired units, partial batches, every BLOB or digest drift,
noncanonical bytes, corrupt d3a scalar, local FK drift, and injected read/
commit failures. Keep a probe that a coherent caller-chosen policy marker,
times, attempts and `input_ref` remains merely structural data. Tests may
seed hypothetical rows directly in isolated fixtures; the implementation
must expose no binding/job writer and must not create or dispatch a child.
No test may touch live `data/` or claim production trajectory evidence.

Codex reviews the exact Claude implementation diff independently and returns
concrete findings to the same Claude session until Codex records PASS. Run the
new focused tests and affected c4c2/d3a/d3b/V3-02/repository tests, all V3,
the V3 characterization selection, changed-file Ruff/compile/diff/scope
checks, and local full suite where supported. The final PR head must pass
Linux `focused-tests`, `v3-characterization`, and `full-suite` before merge.
Rollback removes only this read seam, tests and ADR; no migration or produced
runtime data depends on it. After merge, update #143/#181 narrowly, fast-forward
the clean primary `v3`, delete local/remote feature branches, and remove only
this task's worktree if doing so cannot touch `data/` or protected contents.

Still unconsumed: atomic all-unit writer, strict durable parent/checkpoint/
job-event chain proof and replay resolver, policy-authorized envelope and
input materialization, actual child lifecycle, sequence 5+, AgentResult/
output, COLLECT/FINALIZE, parent finish, #260 global audit/GREEN, concrete
adapters, Product Control/Prefect/scheduler/UI/runtime, V2/live/cutover and
all strategy/research/risk/approval/execution semantics. Both parent issues
remain open.

## Independent implementation review — 2026-10-14

Claude Code, using the operator-configured model in one resumed local session,
implemented the code and tests strictly within the frozen boundary. Codex
reviewed each diff and returned five rounds of concrete findings to that same
session. R1 fixed a cross-wired test fixture, malformed-request normalization,
rollback error handling, and unbounded BLOB materialization. R2 bounded the
scalar precheck, removed exception-context leakage, strengthened the concurrent
read-view probe, and corrected documentation and formatting. R3 fixed the
existing Product Control no-read guard for the new application module, hostile
snapshot keys, and malformed length classification. R4 resolved the remaining
test-file formatting difference. R5 added the representative end-to-end
composition test to the V3 characterization selection. Codex independently
inspected the resulting scope and validation evidence. **Review PASS.**

The focused new test module passed (70 tests after R5); the all-V3 selection
passed before the marker-only R5 change (5216 passed, 10 skipped). The Windows
characterization selection excluding four pre-existing POSIX-only import
modules passed (19 passed, 7684 deselected). Changed-file Ruff check and
format check, compile checks, and diff whitespace check passed. The unfiltered
Windows characterization collection cannot import `fcntl`; the required
Linux PR checks are the final merge gate. No test used live `data/`, and no
runtime binding/job writer was added.
