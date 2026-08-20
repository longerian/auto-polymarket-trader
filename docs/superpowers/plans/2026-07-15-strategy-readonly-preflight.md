> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Strategy Read-Only Preflight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a strategy-specific, read-only command that calculates the exact risk-capped order preview, explains every blocker, and is reused by live execution before any order submission.

**Architecture:** `ExecutionService.preflight_strategy()` is the single source of truth for strategy, market, account, allowance, risk, price, tick-size, and minimum-size checks. It returns an immutable report and a sized `OrderDraft` only when every gate passes; the CLI formats that report, while `execute()` requires the same report to be ready before calling `post_gtd`.

**Tech Stack:** Python 3.12+, Decimal, argparse, SQLite, Pydantic, pytest, Ruff.

## Global Constraints

- The command is read-only: it may call public APIs and authenticated GET methods, but never post or cancel an order.
- It supports only verified football 90-minute win/draw/loss strategies already saved in SQLite.
- It never increases a risk budget to satisfy the exchange minimum order size.
- Geography, funded-account identity, balance, allowance, and risk remain fail-closed gates.
- `execute()` must consume the exact same preflight result instead of maintaining a second validation path.
- Secrets, full API credentials, and private keys never appear in output or SQLite.

---

### Task 1: Strategy Preflight Report and Shared Execution Gate

**Files:**
- Modify: `trader/execution.py`
- Modify: `trader/storage.py`
- Test: `tests/test_execution.py`

**Interfaces:**
- Consumes: `Storage.load_executable_strategy`, `PublicPolymarket.refresh_market`, `LiveGateway.account_state`, risk configuration, and current token quote fields.
- Produces: `StrategyPreflightReport` and `ExecutionService.preflight_strategy(strategy_id, now)`.

- [x] **Step 1: Write failing READY and no-side-effect tests**

Add a test that calls `preflight_strategy("s1", NOW)`, asserts a risk-capped `OrderDraft`, and verifies `gateway.post_count == 0`.

- [x] **Step 2: Run the focused test and verify RED**

Run: `python -m pytest tests/test_execution.py -q -k strategy_preflight`

Expected: FAIL because `ExecutionService.preflight_strategy` does not exist.

- [x] **Step 3: Write failing blocker tests**

Cover expired strategy, unverified rules, closed market, missing ask, ask above approved price, invalid tick, missing minimum size, budget below minimum size, geo block, account mismatch, insufficient balance/allowance, exhausted daily/open risk, and active submission. Every case must assert `post_count == 0`.

- [x] **Step 4: Implement the immutable report and Decimal-only sizing**

The report contains strategy ID, readiness, covered outcomes, limit/current prices, tick and minimum size, risk budget, target size, maximum loss, profit if hit, account/geo summary, blockers, and an optional `OrderDraft`. Target size is rounded down to two decimals; if it is smaller than `min_order_size`, return `NO TRADE` without rounding up.

- [x] **Step 5: Make `execute()` consume the shared report**

Keep manual approval as the first gate. Then call `preflight_strategy`; if blocked, raise `ExecutionRejected` with all blockers. If ready, reserve idempotency using `report.draft`, submit it once, and persist the response.

- [x] **Step 6: Run execution tests and verify GREEN**

Run: `python -m pytest tests/test_execution.py -q`

Expected: all execution tests PASS.

---

### Task 2: CLI, Operator Output, and Documentation

**Files:**
- Modify: `trader/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `README.md`
- Modify: `AGENTS.md`

**Interfaces:**
- Produces: `python trader.py preflight-strategy --strategy STRATEGY_ID`.

- [x] **Step 1: Write failing CLI dispatch and help tests**

Assert the command dispatches without `--approve`, appears in `--help`, and prints either `strategy preflight: READY` or `strategy preflight: NO TRADE`.

- [x] **Step 2: Run CLI tests and verify RED**

Run: `python -m pytest tests/test_cli.py -q`

Expected: FAIL because the command is not registered.

- [x] **Step 3: Implement CLI formatting and exit behavior**

READY returns exit code `0`. NO TRADE prints the complete report to stderr and returns exit code `2`. Both outputs state `side_effects=none` and distinguish account-level gates from strategy-specific gates.

- [x] **Step 4: Document the command and minimum-size rule**

Document that a positive risk budget can still produce NO TRADE when exchange minimum size exceeds the risk-capped number of shares, and that the program never rounds risk upward.

- [x] **Step 5: Run complete verification**

Run: `python -m ruff check .`

Run: `python -m pytest`

Run: `python trader.py --help`

Run: `git diff --check`

Expected: zero diagnostics, all tests PASS, help lists `preflight-strategy`, and diff check is clean.
