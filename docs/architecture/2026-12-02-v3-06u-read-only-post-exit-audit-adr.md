# V3-06U read-only post-exit PREPARE/SPAWN audit

Status: **IMPLEMENTED on base `10f4ad2cee10af1d369e6d741a7cecc17739797a` — primary Codex review findings addressed; independent exact-head Codex review PENDING**
Date: 2026-12-02
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `10f4ad2cee10af1d369e6d741a7cecc17739797a`
Plan, boundaries, acceptance criteria, and independent exact-head review: Codex
Concrete file/code/test implementation and revisions: Claude Code using the operator-configured GLM model

## Decision

Add the smallest isolated-V3-only read entry point needed to rerun the existing E1D/E1E2 full-batch audit against an already-existing, current-identity/current-schema V3 SQLite file after the 06N–T writer processes have naturally exited.

Keep the existing 06T in-writer audit and all its zero-write assertions unchanged. Keep the existing post-exit raw SQLite reader and its durable row checks. Extend the already-controlled independent readback so a fresh Python interpreter also opens the same isolated test database through the new constrained read-only opener, invokes the existing `audit_sidecar_prepare_spawn_evidence_full_batch` exactly once with only the occurrence id and this fixture's isolated POSIX publication root, and verifies the complete existing E1D/E1E2 classification. The process must emit only fixed classifications/counts and the minimum synthetic identifiers needed to check the two expected children (RUNNING and EXPIRED), sequence-4 head, and publication evidence. No second Prefect lifecycle is started.

This closes only the independent post-exit readback gap. It adds no recovery, crash-restart, authority, production behavior, or D2/dispatch behavior.

## Read-only opener contract

Provide one explicit-path context-managed factory dedicated to the existing PREPARE/SPAWN audit read repository. It must:

- accept only a caller-supplied filesystem path to an already-existing regular file; reject blank input, SQLite URI text, memory names, directories, missing paths, and unsupported aliases with fixed value-free error text;
- reuse the existing explicit-path and live-V2 refusal boundary without opening, reading, or probing a live V2 path in tests; all negative path tests use synthetic paths under `tmp_path`;
- canonicalize the path and use a percent-safe absolute `Path.as_uri() + "?mode=ro"` connection URI; never use `immutable=1`;
- never call initialization or migration; reuse only `schema.validate_existing_store` and the existing V3 identity/path validation;
- reject a non-SQLite file, foreign/V2 identity, old/future/malformed schema, or unsafe journal state with fixed value-free errors, never leaking path, raw SQLite, token, or credential text;
- enable and verify `PRAGMA query_only = ON` and `PRAGMA foreign_keys = ON`, then construct only `SidecarPrepareSpawnAuditReadRepository` with its existing private capability;
- yield only that narrow repository from a context manager. Do not expose a `CandidateStore`, connection, other repository, public capability token, generic path opener, or mutator; close the connection on normal exit and every failure path;
- never create a missing DB, journal, WAL, SHM, parent directory, or other file. Reject pre-existing `-journal`, `-wal`, and `-shm` siblings and unsupported journal modes before the audit. Keep the ordinary, closed-writer V3 state usable. Do not use any read-write fallback to repair or checkpoint a database.

The guarantee is intentionally bounded to a stable already-exited-writer fixture. Record that a concurrent same-identity writer or journal-mode transition is outside the opener's guarantee; do not claim zero sidecar writes under a race. A mode-ro/query-only open is not a DB/FS atomic snapshot. The composition retains E1E2's existing sequential DB then filesystem observation semantics.

## Implementation boundary

Codex owns this plan and the review. Claude Code (GLM) implements within the frozen plan. Scope is limited to:

- this ADR;
- one narrow persistence opener module (and only indispensable package/import wiring);
- the existing 06N–T characterization test / embedded post-exit reader needed to exercise the real composition after all writers have exited;
- focused opener, import/scope/transport, and compile guards.

Do not change the E1D/E1E2 audit/repository implementation, schema, migrations, CandidateStore writer behavior, Product Control adapter, fixture writer behavior, Prefect configuration, or any other product or safety semantics. Do not weaken the 06A–T guards. No V2/live DB/data/cron, credentials, provider/dispatch, seq5/collector, strategy/risk/research/approval/trading, master↔v3 merge, CI configuration, or global service changes.

## Acceptance

1. Opener positive test uses an already-initialized isolated current V3 database and confirms the yielded repository reads through the existing strict E1D/E1E2 port. Query-only and foreign-key settings are both exactly enabled; the public surface has no connection or mutator.
2. Negative path/identity/schema/journal cases include URI and memory names, absent/empty paths, directories, non-SQLite content, wrong identity, old schema, future/malformed schema, and each unsafe sidecar state. Every case returns fixed value-free errors and leaves the complete relevant database/sidecar file set byte-for-byte unchanged; missing inputs remain absent. No test reads or probes a real live path.
3. Failure after opening closes the SQLite connection. No write-capable connection, fallback, initialization, migration, repair, or checkpoint call exists in the opener.
4. Preserve all existing E1D/E1E2 API and regression cases and 06T's original in-writer audit and zero-write proof.
5. After all writers exit in the existing combined 06N–T lifecycle fixture, one new independent interpreter uses the opener and the existing full-batch composition once for the same synthetic occurrence and private publication root. It independently reconstructs both original chains, confirms the exact two expected child classifications (RUNNING / EXPIRED), sequence-4 head and file evidence, retains the separate post-exit SQLite row reader evidence, and performs no writes, extra Prefect launch, provider call, or GREEN/authority claim. Transport contains only fixed classifications/counts and the minimum synthetic identifiers.
6. Focused Linux validation covers opener positives/negatives and zero-change evidence, E1D/E1E2 regression, the actual post-exit combined scenario, import/scope/transport guards, embedded program compilation, Ruff, and diff. Do not run a broader local suite or add a validation lane.
7. After implementation, stop for Codex review of the exact commit SHA. Claude Code does not self-approve. Merge requires independent exact-head Codex review PASS and green exact-head `focused-tests`, `v3-characterization`, and `full-suite` CI. No CI config or timeout changes.

## Implementation and review

- Initial implementation author: Claude Code, using the
  operator-configured GLM model, from the working tree at the exact
  base above on `codex/v3-06u-read-only-durable-sidecar-audit`; the
  work is left uncommitted and the isolated working-tree diff is the
  review target.
- Changed paths (and nothing else):
  - `trader/persistence/sidecar_prepare_spawn_audit_read_open.py`
    (new — the one narrow explicit-path read-only opener);
  - `tests/test_v3_sidecar_prepare_spawn_audit_read_open.py` (new —
    the focused opener positive/negative/zero-change/surface/import
    guards);
  - `tests/test_v3_sidecar_prefect_poc.py` (the existing combined
    06N–T characterization test gains the one additive post-exit
    fresh-interpreter full-batch audit step and its embedded-program
    helper; the 06T same-process pre-exit audit and the separate
    post-exit raw SQLite row reader stay unchanged);
  - `tests/test_v3_sidecar_prepare_spawn_audit.py` (the frozen
    production-import guard's sanctioned persistence import sites
    gain exactly the one new opener module — the one indispensable
    import wiring; the ban still applies to every other file);
  - this ADR.
- Primary Codex review: **PASS** on the complete isolated working-tree
  diff based on `10f4ad2cee10af1d369e6d741a7cecc17739797a`, after
  seven concrete findings were implemented and re-reviewed: value-
  free live-V2 refusal, fixed guard-pragma SQLite failures, dangling-
  symlink sidecar rejection, byte-digest DB/sidecar evidence, fixed
  construction-stage SQLite failures, a real-boundary live-V2
  symlink-alias proof using only a synthetic live-path locator, and
  fixed value-free rejection of `Path.resolve()` symlink-loop
  ``RuntimeError`` at both resolution boundaries. The Linux-only
  loop test exercises each boundary separately, proves no connection
  attempt and no filesystem change, and does not construct or probe
  the real live path. Claude Code (GLM) did not self-approve.
- Independent exact-head Codex review: **PENDING**. Merge remains
  gated on that review's PASS plus green exact-head
  `focused-tests`, `v3-characterization`, and `full-suite` CI; no CI
  configuration or timeout was changed.

## Validation

Local Linux validation used the isolated Ubuntu 24.04 WSL distribution
(Python 3.12.3), a persistent task-specific virtual environment
(`~/.venvs/v3-06u`, the pinned `dev` + `v3-prefect-poc` extras), and
this exact clone as the working tree with the test temp roots
redirected to the distro's native `/tmp`. Bytecode output was disabled
and pytest's cache provider was disabled.

- `python -m py_compile` over all four changed Python files — passed.
- Ruff over all four changed Python files — passed.
- Consolidated focused `pytest -q -p no:cacheprovider -rs` — the
  focused opener suite, the E1D/E1E2 audit contract regression suite,
  the one combined 06N–T lifecycle with the additive post-exit step,
  and the four frozen fixture import/scope/honesty/stdin guards —
  **226 passed, 2 skipped in 141.04 seconds** (the skips are the two
  platform-scoped Windows durability refusal cases of the audit
  contract suite).
- `git diff --check` — passed.

No full local suite, no CI lane, no other WSL distribution
(`auto-polymarket-v3-ci` untouched), and no other checkout was used.

## Still unconsumed

This fixture does not prove crash recovery, concurrent-writer safety, DB/filesystem atomicity, currentness after the observations, production reopening, authority, authorization, recovery, scheduling, claim/lease, dispatch, provider execution, seq5, collector behavior, D2 trusted-source selection, or production takeover.
