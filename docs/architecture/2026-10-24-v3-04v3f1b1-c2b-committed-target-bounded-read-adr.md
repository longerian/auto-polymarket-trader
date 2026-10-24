# V3-04V3f1b1 C2b committed-target cumulative read bound

- Status: **FROZEN CODEX ADR — bounded shared-reader prerequisite only**
- Date: 2026-10-24
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: isolated `v3` at `4e00db776bb6526b514c8af939fff82c28848ee7` (PR #470)
- Predecessor: [f1b characterization STOP](2026-10-24-v3-04v3f1b-c2b-current-target-read-stop-adr.md), commit `61d0673` (read-only reference; do not alter)
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete file/code implementation and findings revisions: operator-configured local Claude Code CLI

## Decision and exact slice

Implement only an optional, trusted expected-byte bound in the existing shared `_open_hash_regular_file` protocol, then supply the committed `target_bytes` from the existing `_verify_committed_target` replay path. This is a rejection-only hardening of C2b committed replay. It is not a current-target query/API and returns no new observation.

When a caller supplies the trusted expected byte count, the shared reader must reject invalid/oversized initial handle metadata before hashing, read no more than that count cumulatively, require exactly that many bytes, and retain the existing no-follow, regular/non-reparse, path-to-handle identity, expected device/inode, post-read stable metadata, and path recheck protocol. A file that grows, shrinks, changes metadata, is replaced, or produces an I/O error must yield the existing failure sentinel; the existing caller then maps it to its existing fixed error type/reason/stage. Do not expose values or exception causes.

The bound is opt-in. Source, temporary, pre-commit, and any other shared-reader callers must be enumerated and their current error mapping preserved. Where no trusted expected size already exists, leave read semantics unchanged; do not invent a configurable or arbitrary policy ceiling. In particular, do not change writer, recovery, cleanup, or POSIX/Windows support behavior. The pre-commit verifier may pass its already-proven snapshot size only if review of every call and existing tests shows this does not alter a valid publish/recover path; otherwise it remains unchanged and replay is the sole bounded caller.

### Hardlink semantics

Do not add a blanket `st_nlink == 1` rule. Publication intentionally uses a hard link for the target, and a committed replay may validly encounter the target while an owned snapshot link remains after failure-contained post-commit cleanup. Preserve the existing exact device/inode and metadata checks. A hardlink/path substitution to a different inode must fail the existing identity proof. Explicitly compare opened and post-read `st_nlink` as part of the shared helper's stability proof so link-count changes during a read fail closed on Windows as well as POSIX; do not claim that ctime alone proves this on Windows. A stable pre-existing legitimate hardlink count remains valid. If this stability check changes a valid writer/recover path, STOP and report the exact conflict; do not weaken identity checks.

## Module and safety boundaries

Allowed: `trader/persistence/publication_repository.py`, focused C2b publication tests, and this ADR. No production call sites, public exports, schema, migration, new API, CLI, UI, Agent/Gateway, child-to-receipt bridge, C6b runtime trust, d5d2 trust decision, Prefect/scheduling, V2/master, live `data/`, or trading/strategy/research/risk/approval/execution behavior.

Every test uses `tmp_path` and an explicit fake/isolated store/root. Never open, move, rename, delete, replace, or inspect `data/` or `data/trader.db`. Do not alter the predecessor f1b branch/worktree.

## Acceptance matrix

1. Before hashing, an existing committed target larger or smaller than committed `target_bytes` is rejected; the oversized case proves the read function is never called.
2. The bounded path's cumulative read requests/bytes never exceed the expected size, including under deterministic concurrent growth. A short read, growth/shrink during the read, hard-link-count change during the read, path replacement, symlink/reparse, wrong device/inode, metadata drift, and injected I/O error all fail closed.
3. Existing replay mapping remains the fixed `AgentPublicationCorruption(reason=TARGET, stage=REPLAY)` surface; messages/repr/context expose no path, ID, payload, exception cause, or private value.
4. The shared helper's unbounded callers are fully inventoried and retain existing behavior and strict failure mapping. No arbitrary cap is introduced for unknown-size sources/temporary files.
5. Existing valid publish, PREPARED recover, COMMITTED replay, and failure-contained cleanup behavior remain unchanged on supported Windows/POSIX paths. Any incompatibility is a STOP, not a behavior adjustment.
6. Focused C2b/publication tests, affected V3 characterization/packaging, Ruff, compile, and diff/scope checks pass locally. Exact PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` must all pass; full-suite stays within the existing 35-minute budget, with no skipped/softened tests or timeout increase.
7. Codex performs an independent adversarial exact-head review and records PASS only after the findings loop. Merge only to `v3`; then update #143/#181, fast-forward the clean primary `v3` checkout, and clean only this slice's verified worktree and local/remote feature branch. Preserve the older f1b worktree/branch.

## Explicit non-goals and stop conditions

No current-target public query, f1a lookup modification, child-to-receipt association, C6a/C6b/d5d2 trust work, output acceptance/delivery, child or parent completion, scheduler/runtime/cutover, or production behavior change is consumed. The future current-target API remains unimplemented.

STOP if the expected size is not strictly trusted from the decoded commit, if cumulative read enforcement cannot be guaranteed without reading beyond that limit, if source/temporary/pre-commit callers would require arbitrary policy limits, if existing failure types/stages or supported Windows/POSIX behavior would change, or if a required hardlink rejection conflicts with valid publication/recovery semantics. On STOP, retain the worktree and report the smallest unresolved seam; do not self-implement around the boundary.
