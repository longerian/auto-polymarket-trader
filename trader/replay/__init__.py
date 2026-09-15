"""Issue #236 PR-A: replay readiness SSOT, ReplayBundleV1 contract,
and data-asset inventory.

Submodules:

- :mod:`trader.replay.readiness` — readiness levels + reason codes
  (single source of truth) and the lineage classifier.
- :mod:`trader.replay.contract` — ReplayBundleV1 manifest schema and
  the write-once / content-addressed / idempotent / fail-closed
  bundle store.
- :mod:`trader.replay.inventory` — read-only data-asset inventory
  scanner (existence, backup paths, retention, gaps).

PR-A scope is contract + audit only. No decision-time capture wiring,
no backup execution, no replay execution (PR-B/C/D).
"""
