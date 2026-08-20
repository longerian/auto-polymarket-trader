> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Minimum Order Hard Gate Design

## Scope

This change makes the existing exchange minimum-size check explicit,
diagnosable, and boundary-safe. It applies to the exact token selected by a
saved 90-minute football strategy. It does not change strategy selection,
research ranking, risk limits, or execution approval.

## Relationship to Strategy

The minimum order rule is an execution feasibility gate, not a risk mode.

- A conservative strategy covers the first two ranked outcomes by buying `NO`
  on the excluded third outcome.
- An aggressive strategy buys `YES` on the first ranked outcome.
- A balanced strategy buys the first-ranked `YES` when its normalized market
  midpoint is at least the configured threshold; otherwise it uses the same
  two-outcome `NO` structure as conservative mode.

Each structure can select a different token and price. Therefore the exchange
minimum can affect strategies differently, but it must never cause the system
to switch modes, replace the selected token, or increase risk.

## Authoritative Inputs

At strategy preflight, the system refreshes the selected market and reads the
minimum order size from the live order book entry for the strategy token. The
minimum is interpreted as contract shares. The saved strategy limit price is
the maximum execution price and is used for conservative exposure sizing.

The available risk budget remains the minimum of the configured per-match
limit, daily remaining capacity, unresolved-position remaining capacity,
available collateral cash, and collateral allowance.

If the live minimum is missing or invalid, preflight fails closed.

## Calculations

All calculations use `Decimal` values.

```text
target_shares = floor_to_0.01(risk_budget / limit_price)
minimum_required_cost = min_order_size * limit_price
share_shortfall = max(0, min_order_size - target_shares)
budget_shortfall = max(0, minimum_required_cost - risk_budget)
```

The order is eligible for this gate only when:

```text
target_shares >= min_order_size
```

Equality is eligible. A value below the minimum is `NO TRADE`.

## Required Behavior

When the risk-sized order is below the exchange minimum:

- return a blocked strategy preflight report;
- do not create an executable order draft;
- do not submit or cancel any remote order;
- do not round the target up;
- do not increase any risk limit;
- do not switch to a different token, coverage structure, or strategy mode.

The CLI report shows the live minimum shares, minimum required cost, target
shares, share shortfall, risk budget, and budget shortfall. The execution path
continues to consume the exact same preflight result, so a blocked preview
cannot be bypassed by `execute`.

## Boundary and Safety Tests

Tests cover:

- target shares below, exactly equal to, and above the minimum;
- two-outcome strategies that trade an excluded outcome's `NO` token;
- fractional values and downward rounding at the minimum boundary;
- missing minimum-size data;
- zero remote order and cancellation side effects on rejection;
- CLI diagnostics for both eligible and `NO TRADE` reports;
- execution reuse of the preflight draft without recomputing or rounding up.

## Non-Goals

This change does not add automatic strategy fallback, Kelly sizing, minimum
notional overrides, liquidity-depth sizing, market orders, automatic approval,
or geographic-restriction workarounds.
