> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Complete Trade Lifecycle Design

**Date:** 2026-07-16

## 1. Goal

Complete the lightweight Codex-driven football trading workflow from the existing T-24 research and strategy generation through T-2 revalidation, explicit batch execution, remote order/fill reconciliation, market resolution, per-strategy results, and performance reporting.

The implementation remains a command-line workflow backed by SQLite. Codex performs research and writes auditable JSON files; deterministic Python code owns validation, sizing, risk limits, execution gates, reconciliation, settlement, and reporting.

## 2. Non-negotiable boundaries

- Scope remains 90-minute three-way football results only: home win, draw, away win.
- No Kelly sizing. Position sizing uses the existing fixed-loss-cap rules.
- No command in this implementation or its tests may submit or cancel a real order.
- A real order is possible only through an explicit execution command and the existing approval/live-mode gates.
- Auto mode removes the human approval flag only for an explicitly invoked command; it does not create a scheduler or unattended daemon.
- Public market scanning and resolution checks require no wallet credentials.
- All credentialed verification performed during development is read-only.
- The system fails closed when order ownership, fill attribution, market resolution, price freshness, minimum size, liquidity, balance, allowance, geoblock status, or strategy validity cannot be established.
- Decimal values remain strings at API/database boundaries and use `Decimal` in calculations.

## 3. Two separate result ledgers

The system must never mix hypothetical performance with cash performance.

### 3.1 Actual execution ledger

Actual profit and loss is calculated only from confirmed fills belonging to orders created by this project. For each strategy it records:

- confirmed executed shares;
- executed cost;
- exchange fee when an authoritative fee amount is available;
- settlement payout;
- realized profit or loss.

This is the only strategy result that contributes to realized account P&L. Wallet/account snapshots remain the authoritative equity curve.

If the exchange payload exposes a fee rate but not an authoritative charged fee amount, the system records the fee metadata and marks realized P&L as fee-incomplete instead of inventing an exact fee. Reporting must show this state explicitly.

### 3.2 Decision evaluation ledger

Every saved candidate strategy is evaluated after resolution, whether or not it was executed. It records:

- whether the covered outcome set contained the winner;
- a one-share theoretical return based on the saved target limit price;
- the saved research phase and risk mode;
- an explicit `not_cash_pnl` label.

For target cost `c`, theoretical one-share return is `1 - c` when the strategy hits and `-c` when it misses. This is a decision-quality metric, not account profit.

## 4. Persistent model

The existing tables remain compatible. New additive tables provide the missing strategy-level lifecycle.

### 4.1 `order_fills`

One row represents the portion of one remote trade attributable to one local order.

Required columns:

- local primary key;
- `remote_trade_id`;
- local `order_id`;
- normalized trade status;
- match timestamp;
- token id, side, price, size;
- liquidity role (`maker` or `taker`);
- fee rate metadata and authoritative fee amount when present;
- raw payload JSON;
- unique constraint on `(remote_trade_id, order_id)`.

This composite identity is required because one exchange trade can contain multiple maker-order components.

### 4.2 `market_resolutions`

One row per event market records the verified winning outcome, resolution time, source, and raw Gamma payload. It replaces the old market-level `settlements` table for new code. The legacy table remains untouched for database compatibility.

### 4.3 `strategy_results`

One row per strategy records both clearly separated result families:

- resolution and winning outcome;
- decision hit/miss and one-share theoretical return;
- execution status (`not_executed`, `executed`, or `fee_incomplete`);
- confirmed shares, cost, fee, payout, and realized P&L when exact;
- calculation metadata and source payload.

The primary key is `strategy_id`, allowing conservative, balanced, and aggressive strategies on the same match to be evaluated independently.

## 5. Remote order and fill reconciliation

### 5.1 Order status source

`sync` queries the single-order endpoint for every tracked remote order that is not already immutable and settled. The current open-order list is supplemental evidence only; absence from it never means filled or cancelled.

Order statuses are normalized by stripping `ORDER_STATUS_`, lowercasing, and mapping spelling variants. Open statuses include `pending_submit`, `live`, and `delayed`. Terminal order statuses include `matched`, `cancelled`, `expired`, and `failed`.

An order-level `matched` status does not remove market risk. Confirmed fills continue to count as unresolved exposure until the strategy settles.

### 5.2 Fill attribution

Only trades linked to a local remote order id are persisted:

- when the local id equals `taker_order_id`, use the trade-level size, price, token, and taker role;
- otherwise locate the matching item in `maker_orders` and use that component's `matched_amount`, price, token, and maker role;
- ignore wallet trades unrelated to this project;
- upsert by `(remote_trade_id, local_order_id)` so repeated sync is idempotent;
- only `CONFIRMED` fills count toward actual execution and risk; retrying, failed, or merely matched records remain visible but do not create cash P&L.

If a trade cannot be attributed unambiguously, sync records an audit error and fails closed for that order.

### 5.3 Sync result

`sync` continues to save raw wallet positions and account snapshots. It additionally reports counts of reconciled orders, confirmed fills, incomplete order lookups, and attribution errors. Partial remote failures never overwrite a known status with a guess.

## 6. Risk after partial or complete fills

Risk totals are calculated per strategy without double counting:

- with any open order, reserve the strategy's planned maximum loss;
- with a remote `matched` order but no confirmed fill yet, keep the planned
  maximum loss reserved and block resubmission until confirmation or failure;
- with no open order but confirmed unresolved fills, reserve confirmed acquisition cost plus authoritative fees;
- after verified settlement, reserve zero;
- for partially filled then cancelled orders, reserve only the confirmed unresolved filled cost;
- a failed or cancelled unfilled order reserves zero.

Daily exposure uses the same amount for strategies first submitted or first filled on that UTC day. The existing portfolio and daily hard caps continue to apply.

## 7. Market resolution and settlement

The public client adds a resolution lookup that does not require an open order book. Resolution is accepted only when:

- the saved Gamma event can be fetched;
- all three mapped 90-minute moneyline legs are closed/final;
- exactly one leg's YES outcome is resolved to 1 and the other two to 0;
- the home/draw/away mapping remains exact;
- no leg is void, ambiguous, or missing.

Otherwise the market remains unresolved and no result is written.

The `settle` command checks unresolved saved markets, stores verified resolutions idempotently, and calculates every saved strategy result. Repeated settlement produces the same rows and no duplicate fills or P&L.

Actual result calculation supports the current executor's BUY-only strategy orders. Unexpected confirmed SELL fills make the strategy result `fee_incomplete`/non-final and emit an audit blocker rather than applying an unreviewed accounting rule.

## 8. T-2 revalidation workflow

T-24 research remains the broad candidate discovery phase. A two-step T-2 workflow preserves Codex research auditability.

### 8.1 `daily-recheck-prepare`

Given an existing run directory, the command:

- selects matches inside the configured T-2 window;
- refreshes the public market, order books, and kickoff time;
- rejects changed or no-longer-three-way mappings;
- writes `t2-candidates.json`, `t2-research-brief.md`, and per-match templates under `research-t2/`;
- never accesses the wallet and never executes or cancels orders.

Codex researches late injuries, confirmed/likely lineups, travel/weather changes, and material news, then writes the strict T-2 JSON schema.

### 8.2 `daily-recheck-finalize`

After the T-2 research files exist, the command:

- validates and persists the new research phase;
- rebuilds all strategy modes from fresh books;
- runs exact read-only preflight for the recommended strategy;
- writes `t2-strategy-plan.json` and a readable Markdown summary;
- marks earlier strategy recommendations as superseded for selection purposes without deleting their audit history.

If an earlier project order is still open, finalization reports an explicit blocker. It does not cancel that order automatically.

## 9. Explicit batch execution

`daily-execute --run <run-dir>` consumes only a non-expired T-2 strategy plan. It never executes directly from the T-24 plan.

For each recommended row it requires:

- decision `recommend`;
- the exact recommended strategy id and supported risk mode;
- valid T-2 research and plan timestamps;
- no unresolved stale project order for the same match;
- a fresh strategy-aware read-only preflight immediately before submission.

Manual mode requires the explicit approval flag. Auto mode may omit that flag but still requires an explicit command invocation and all other hard gates. Orders are submitted sequentially. The batch stops on the first failure and writes an audit/result file showing which strategies, if any, were submitted before the stop.

## 10. Reporting

Reports expose separate sections and columns:

### Actual

- confirmed executed strategies;
- exact realized P&L only when fees are authoritative;
- fee-incomplete count and amount requiring reconciliation;
- account equity snapshots and drawdown.

### Decision evaluation

- evaluated strategy count;
- hit rate by risk mode and research phase;
- cumulative one-share theoretical return;
- explicit `not cash P&L` labeling.

No total, chart, or CSV column may add the decision-evaluation result to actual account P&L.

## 11. CLI additions

- `trader.py daily-recheck-prepare --run <path> [--hours-before 2]`
- `trader.py daily-recheck-finalize --run <path>`
- `trader.py daily-execute --run <path> [--approve]`
- `trader.py settle [--market-id <id>]`

The existing `sync` output gains reconciliation details. Existing commands remain backward compatible.

## 12. Test and verification strategy

- Unit tests cover status normalization, taker and maker attribution, unrelated trade rejection, idempotent upserts, confirmed-only accounting, fee-incomplete behavior, strategy-level settlement, theoretical evaluation, and post-fill risk.
- Public-client fixture tests cover an exactly resolved three-way event and every ambiguous/void/missing failure mode.
- Workflow tests cover T-2 prepare/finalize artifacts and batch execution gates using fake gateways only.
- CLI tests verify argument parsing and no side effects in prepare/finalize/settlement read-only paths.
- The complete existing test suite must pass.
- Final live verification is limited to public scanning plus credentialed read-only `sync`/preflight. No real submit/cancel endpoint is invoked.

## 13. Delivery sequence

1. Add lifecycle schema and storage primitives.
2. Reconcile remote order states and project-owned fills.
3. Make risk fill-aware.
4. Add strict public resolution lookup and strategy-level settlement.
5. Separate actual and decision-evaluation reporting.
6. Add T-2 prepare/finalize workflow.
7. Add explicitly invoked guarded batch execution.
8. Run full tests and read-only end-to-end verification, then commit and push.
