# V3-04V3f1b2 C2b current-target read-only inspection

- Status: **FROZEN CODEX ADR — one isolated read-only observation capability**
- Date: 2026-10-24
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: isolated `v3` at `7d38c07a0ecb3b118a3786b2ec39e00cf1f7c14d` (PR #471 squash)
- Prerequisites: f1a exact `(receipt_id, selected_output_ref)` C2b lookup (PR #470); f1b1 optional trusted cumulative reader bound, passed only from decoded committed `target_bytes` on COMMITTED replay (PR #471)
- Prior f1b STOP ADR: commit `61d0673` is read-only reference; do not alter its branch/worktree
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete code/tests and findings revisions: operator-configured local Claude Code CLI

## Decision and public contract

Add one explicitly named pure-read repository method:

```python
inspect_current_target_by_receipt_output(
    receipt_id: str,
    selected_output_ref: str,
) -> bool
```

`True` is one fixed, value-free instantaneous observation: within one safe SQLite read snapshot the exact C2a receipt, C2b intent, root binding, and C2b commit were strictly reconstructed as `COMMITTED`; after that transaction closed, the repository's explicit root identity was revalidated; and the subsequently opened current target passed the existing shared no-follow, parent-pinned, stable identity/size/link-count/hash/path-recheck verifier using exactly the decoded commit's `target_bytes` as its cumulative read bound. `False` covers every non-positive state or failed proof. The return, repr, and any logs must contain no record, path, root, ref, digest, content, byte count, exception detail, cause, or context.

The method must build on the f1a exact-pair read contract and must not duplicate or weaken its strict row decoding, ordered receipt/output validation, root binding, commit-to-intent checks, or one-snapshot behavior. Filesystem work starts only after that snapshot is closed, and only for a strictly COMMITTED record with a decoded commit. Revalidate the bound root after the snapshot and immediately around the target proof as needed to fail closed on root replacement. Reuse `_verify_committed_target` and `_open_hash_regular_file(expected_size=commit.target_bytes)`; do not create a second verifier or call `publish`, `recover`, `_publication_transaction`, cleanup, Agent, or Gateway.

The SQLite snapshot and later filesystem read are not atomic. `True` says only that the strict committed record existed in that database snapshot and the subsequent bounded read matched the commit at that observation. The target or database may change after return. This result proves no child association, additional C2a acceptance provenance, Agent output quality/acceptance, delivery, GREEN, scheduling, execution, or trading authority.

## Module and safety boundaries

Allowed changes: this ADR; `trader/persistence/publication_repository.py`; focused isolated tests for the C2b publication reader. No schema/migration, public export expansion, write path, production caller, CLI/API/UI, Agent/Gateway/runtime-profile, child-to-receipt bridge, scheduler/Prefect, V2/master, or strategy/research/risk/approval/execution/trading behavior. If schema/write-path or production-caller work proves necessary, STOP and re-contract.

All test stores and roots are isolated `tmp_path` V3 fixtures. Never open, inspect, move, rename, delete, or replace `data/` or `data/trader.db`; never load real OpenClaw configuration or credentials. Windows validation may claim only the existing supported C2b read contract; do not invent POSIX fsync or writer guarantees.

## Acceptance matrix

1. Exact receipt/output selection: absent pair and PREPARED return `False`; a genuine matching COMMITTED record and unchanged target return `True`; foreign receipt/ref and root mismatch never return `True`. The existing `get_by_receipt_output`, `get`, `publish`, and `recover` contracts and fixed error behavior remain unchanged.
2. SQLite protocol: strict receipt, intent/root binding, and commit reconstruction occur in one read snapshot; the snapshot is closed before any filesystem operation; no writes, transactions for mutation, recovery, publication, cleanup, or output materialization occur. A deterministic interleaving test documents that database and later filesystem observations are non-atomic.
3. Root/target identity: root replacement or swap, target/parent swap, symlink/reparse substitution, same-byte different-inode replacement, foreign hardlink, missing target, corrupted bytes, permission/read/IO failure, and any ambiguous identity all return `False`. Legitimate stable publication hardlink state remains accepted when the existing verifier proves the exact committed inode.
4. Bounded stable read: pass only decoded `commit.target_bytes`; prove cumulative requested/read bytes never exceed it. Same-size valid target may return `True`; growth, shrink, or mutation during read, including metadata/link-count instability, returns `False`. An already wrong-sized target is rejected before reading.
5. Fixed result/error surface: every non-positive outcome returns only `False`, without paths, IDs, refs, hashes, output bytes, cause/context, exception repr, or value-bearing logging. Any unexpected/ambiguous repository or filesystem condition fails closed.
6. Tests use only isolated temporary V3 roots/stores and include error injection, same-byte foreign inode/hardlink cases, root/target swap, symlink/reparse, missing/corrupt target, read-time changes, bounded bytes, and DB/FS non-atomicity. No real data/config/credentials are touched.
7. Run focused C2b/publication tests, affected V3 characterization/packaging, Ruff, compile, and diff/scope checks locally. On the exact PR head, Linux `focused-tests`, `v3-characterization`, and `full-suite` must all pass within the existing 35-minute full-suite window; do not skip checks or increase the budget. Codex performs independent adversarial exact-head review and records PASS before merge, only to `v3`.
8. After merge, update #143/#181 with consumed and unconsumed semantics, exact-head review/CI evidence, fast-forward the clean primary `v3`, and clean only this slice's verified worktree and local/remote feature branch after checking absolute paths. Preserve the previous f1b worktree/branch and primary `data/` unchanged.

## Explicitly unconsumed work

This slice does not implement or imply the C6a child-to-receipt bridge, C6b runtime-profile/Gateway trust, d5d2 owner decision, child association, Agent invocation/acceptance, output delivery, GREEN, scheduling, Prefect, production integration/cutover, V2/master convergence, or any trading behavior.
