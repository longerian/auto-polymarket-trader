> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Order and Settlement Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reconcile project-owned remote orders and confirmed fills, settle each saved strategy independently, and report cash results separately from hypothetical decision quality.

**Architecture:** Additive SQLite tables hold attributed order fills, strict market resolutions, and per-strategy results. `ExecutionService.sync()` owns remote reconciliation, a new settlement service owns verified resolution/accounting, and reporting reads the two ledgers without mixing them.

**Tech Stack:** Python 3.14, Pydantic 2, SQLite, pytest, Polymarket Gamma API, `py-clob-client-v2`.

## Global Constraints

- Scope is 90-minute home/draw/away only.
- Use `Decimal` for all money, prices, and shares.
- Count only confirmed project-owned fills as actual execution.
- Do not estimate an exact fee when the API has not supplied an authoritative fee amount.
- No implementation or verification step may submit or cancel a real order.
- Schema changes are additive and preserve existing databases.

---

### Task 1: Lifecycle schema and storage primitives

**Files:**
- Modify: `trader/schema.sql`
- Modify: `trader/storage.py`
- Modify: `tests/test_storage.py`

**Interfaces:**
- Produces: `Storage.tracked_orders() -> tuple[dict, ...]`
- Produces: `Storage.reconcile_remote_state(order_details, trades, positions, now, account) -> ReconciliationCounts`
- Produces: `Storage.save_market_resolution(...)`, `Storage.save_strategy_result(...)`
- Produces: `Storage.unresolved_markets(market_id=None)` and fill/result query helpers.

- [ ] **Step 1: Write failing schema/storage tests**

Add tests that initialize an existing database, assert the three new tables exist, save the same `(remote_trade_id, order_id)` twice, and verify one row remains with the newest status/payload.

```python
storage.upsert_order_fill(order_id, confirmed_fill, now)
storage.upsert_order_fill(order_id, confirmed_fill, now)
assert storage.order_fill_count(order_id) == 1
```

- [ ] **Step 2: Run the focused tests and confirm failure**

Run: `pytest tests/test_storage.py -q`

Expected: failure because lifecycle tables and methods do not exist.

- [ ] **Step 3: Add the tables and minimal typed storage API**

Create `order_fills` with `UNIQUE(remote_trade_id, order_id)`, `market_resolutions` keyed by market id, and `strategy_results` keyed by strategy id. Store decimals as text and raw remote records as JSON.

- [ ] **Step 4: Pass storage tests and commit**

Run: `pytest tests/test_storage.py -q`

Expected: all storage tests pass.

Commit: `feat: add lifecycle storage tables`

### Task 2: Remote order lookup and deterministic fill attribution

**Files:**
- Modify: `trader/polymarket_live.py`
- Create: `trader/reconciliation.py`
- Modify: `tests/test_polymarket_live.py`
- Create: `tests/test_reconciliation.py`

**Interfaces:**
- Produces: `PolymarketLiveGateway.order(order_id: str) -> dict`
- Produces: `normalize_order_status(value: str) -> str`
- Produces: `attribute_trade(trade: dict, remote_order_id: str) -> AttributedFill | None`

- [ ] **Step 1: Write failing normalization and attribution tests**

Cover `ORDER_STATUS_LIVE`, cancelled spelling variants, direct taker attribution, nested maker attribution, unrelated trades, ambiguous duplicate maker components, and non-confirmed trade status.

```python
fill = attribute_trade(taker_trade, "remote-1")
assert fill.remote_trade_id == "trade-1"
assert fill.liquidity_role == "taker"
assert fill.size == Decimal("8")
```

- [ ] **Step 2: Run tests and confirm failure**

Run: `pytest tests/test_reconciliation.py tests/test_polymarket_live.py -q`

Expected: missing module/method failures.

- [ ] **Step 3: Implement the pure reconciliation module and gateway lookup**

Use `client.get_order(order_id)` for the gateway method. `attribute_trade` returns `None` for unrelated trades, raises `ReconciliationError` for ambiguous ownership, and preserves raw payload/fee metadata.

- [ ] **Step 4: Pass focused tests and commit**

Run: `pytest tests/test_reconciliation.py tests/test_polymarket_live.py -q`

Expected: all focused tests pass.

Commit: `feat: attribute remote fills to local orders`

### Task 3: Sync remote order states and confirmed fills

**Files:**
- Modify: `trader/execution.py`
- Modify: `trader/storage.py`
- Modify: `trader/cli.py`
- Modify: `tests/test_execution.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Extends: `SyncSummary` with `reconciled_orders`, `confirmed_fills`, `incomplete_orders`, and `attribution_errors`.
- Consumes: `Storage.tracked_orders()` and `attribute_trade(...)`.

- [ ] **Step 1: Write failing sync tests**

Test exact order lookups, status updates, confirmed fill persistence, unrelated wallet-trade rejection, lookup failure without guessed status, and idempotent repeated sync.

- [ ] **Step 2: Confirm the failures**

Run: `pytest tests/test_execution.py tests/test_cli.py -q`

Expected: assertions fail because sync only saves raw snapshots.

- [ ] **Step 3: Implement reconciliation in `ExecutionService.sync()`**

Fetch wallet data once, query each tracked remote order individually, reconcile successful lookups, retain errors in the summary/audit log, and continue saving raw account/position snapshots.

- [ ] **Step 4: Pass focused tests and commit**

Run: `pytest tests/test_execution.py tests/test_cli.py -q`

Expected: all focused tests pass.

Commit: `feat: reconcile orders and fills during sync`

### Task 4: Fill-aware unresolved risk

**Files:**
- Modify: `trader/storage.py`
- Modify: `tests/test_storage.py`
- Modify: `tests/test_risk.py`

**Interfaces:**
- Changes: `Storage.risk_totals(day)` reserves planned loss for open orders and confirmed cost for filled-but-unresolved strategies.

- [ ] **Step 1: Write failing risk-state tests**

Cover live unfilled, matched awaiting fill confirmation, fully matched and
confirmed, partially filled then cancelled, cancelled unfilled, and settled
strategies. Assert a strategy is counted once and cannot be resubmitted while a
matched fill is still confirming.

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_storage.py tests/test_risk.py -q`

Expected: matched/cancelled partial fills are currently omitted.

- [ ] **Step 3: Implement the per-strategy risk query**

Use open-order status first, otherwise sum confirmed BUY cost plus authoritative fees, and exclude strategies with a result row.

- [ ] **Step 4: Pass tests and commit**

Run: `pytest tests/test_storage.py tests/test_risk.py -q`

Expected: all focused tests pass.

Commit: `fix: retain risk for unresolved confirmed fills`

### Task 5: Strict public market resolution

**Files:**
- Modify: `trader/models.py`
- Modify: `trader/polymarket_public.py`
- Create: `tests/fixtures/gamma_soccer_event_resolved.json`
- Modify: `tests/test_polymarket_public.py`

**Interfaces:**
- Produces: `MarketResolution(market_id, resolved_at, winning_outcome, source_payload)`.
- Produces: `PolymarketPublicClient.resolve_market(market_id, event_id, league) -> MarketResolution | None`.

- [ ] **Step 1: Capture a sanitized resolved Gamma fixture and write failing tests**

Tests require exactly three mapped closed moneyline legs and exactly one YES value of one. Add failure cases for missing leg, two winners, non-binary prices, and ambiguous mapping.

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_polymarket_public.py -q`

Expected: missing resolution interface.

- [ ] **Step 3: Implement resolution parsing without order books**

Reuse team/outcome mapping but do not call CLOB book endpoints. Return `None` for open/unresolved data and raise a typed validation error for contradictory final data.

- [ ] **Step 4: Pass tests and commit**

Run: `pytest tests/test_polymarket_public.py -q`

Expected: all public client tests pass.

Commit: `feat: verify three-way market resolutions`

### Task 6: Per-strategy settlement and two-ledger accounting

**Files:**
- Create: `trader/settlement.py`
- Modify: `trader/storage.py`
- Modify: `trader/cli.py`
- Create: `tests/test_settlement.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Produces: `SettlementService.settle(now, market_id=None) -> SettlementSummary`.
- Produces: CLI `settle [--market-id ID]`.

- [ ] **Step 1: Write failing accounting tests**

Cover an executed hit, executed miss, unexecuted hit/miss, two strategies on one market, repeated settlement, no authoritative fee, unexpected SELL fill, and unresolved market.

```python
assert result.decision_return_per_share == Decimal("0.27")
assert result.execution_status == "not_executed"
assert result.realized_pnl is None
```

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_settlement.py tests/test_cli.py -q`

Expected: missing service/command.

- [ ] **Step 3: Implement settlement and idempotent result writes**

Calculate decision evaluation for every saved strategy. Calculate actual P&L only for confirmed BUY fills and only when all fees are authoritative; otherwise persist `fee_incomplete` with null exact P&L.

- [ ] **Step 4: Pass tests and commit**

Run: `pytest tests/test_settlement.py tests/test_cli.py -q`

Expected: all settlement/CLI tests pass.

Commit: `feat: settle strategies with separate ledgers`

### Task 7: Reporting separation and regression verification

**Files:**
- Modify: `trader/reporting.py`
- Modify: `tests/test_reporting.py`
- Modify: `README.md`

**Interfaces:**
- Changes: report payload/CSV exposes `actual` and `decision_evaluation` sections with no combined total.

- [ ] **Step 1: Write failing report tests**

Assert exact realized P&L excludes `not_executed` and `fee_incomplete`, while decision counts/hit rate/theoretical return include all evaluated strategies and are labeled non-cash.

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_reporting.py -q`

Expected: current reporting reads legacy market-level settlements.

- [ ] **Step 3: Implement separated reporting and command documentation**

Read `strategy_results`, keep account snapshots as the equity source, and add the `sync`/`settle` lifecycle to README without claiming profitability.

- [ ] **Step 4: Run lifecycle and full tests, then commit**

Run: `pytest tests/test_storage.py tests/test_reconciliation.py tests/test_execution.py tests/test_polymarket_public.py tests/test_settlement.py tests/test_reporting.py tests/test_cli.py -q`

Run: `pytest -q`

Expected: all tests pass.

Commit: `feat: report actual and decision results separately`
