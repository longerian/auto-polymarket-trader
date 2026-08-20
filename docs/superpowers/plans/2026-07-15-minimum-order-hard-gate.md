> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Minimum Order Hard Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a strategy that cannot reach the live exchange minimum an explicit, fully diagnosed `NO TRADE` without changing its strategy or increasing risk.

**Architecture:** Extend the immutable strategy preflight report with minimum-cost and shortfall values calculated from the already refreshed token quote, saved limit price, and risk-capped target size. Keep preflight as the single source of truth and let both the CLI preview and `execute` consume that same result.

**Tech Stack:** Python 3.14, `Decimal`, dataclasses, pytest, Ruff, argparse.

## Global Constraints

- Only 90-minute football win/draw/loss strategies are supported.
- `min_order_size` is a number of contract shares for the exact strategy token.
- A target below the live minimum is `NO TRADE`.
- Equality with the live minimum is eligible.
- Never round up, increase risk, switch strategy mode, or choose another token.
- Missing or non-positive live minimum-size data fails closed.
- No implementation or test step may submit or cancel a remote order.

---

### Task 1: Calculate and enforce minimum-order diagnostics

**Files:**
- Modify: `tests/test_execution.py`
- Modify: `trader/execution.py`

**Interfaces:**
- Consumes: `ExecutionService.preflight_strategy(strategy_id: str, now: datetime)` and the selected quote's `min_order_size`.
- Produces: `StrategyPreflightReport.minimum_required_cost`, `share_shortfall`, and `budget_shortfall`, each `Decimal | None`.

- [x] **Step 1: Write failing boundary and diagnostic tests**

Add focused tests that assert the existing `0.80` price, `0.650536` budget,
and `5`-share minimum produce:

```python
assert report.minimum_required_cost == Decimal("4.00")
assert report.share_shortfall == Decimal("4.19")
assert report.budget_shortfall == Decimal("3.349464")
assert report.ready is False
assert report.draft is None
```

Add an equality test using a `0.80` risk budget and `1.00` minimum:

```python
assert report.target_size == Decimal("1.00")
assert report.share_shortfall == Decimal("0")
assert report.budget_shortfall == Decimal("0")
assert report.ready is True
```

In the existing above-minimum ready test (`0.81` target versus `0.50` minimum),
assert `minimum_required_cost == Decimal("0.4000")` and both shortfalls are
zero. Add a fractional-boundary test where downward rounding yields `0.99` against a
`1.00` minimum and therefore blocks. Add a conservative-strategy test whose
selected token is `no-away`, proving the minimum is checked on that exact token.
Add a non-positive minimum test proving fail-closed behavior and zero post/cancel
side effects.

- [x] **Step 2: Run focused tests and verify RED**

Run:

```powershell
python -m pytest tests/test_execution.py -k "minimum or conservative_no" -q
```

Expected: failures because the three diagnostic report attributes do not exist
and a zero minimum is not yet rejected.

- [x] **Step 3: Add diagnostic fields and minimal calculations**

Extend the report:

```python
minimum_required_cost: Decimal | None
share_shortfall: Decimal | None
budget_shortfall: Decimal | None
```

In `preflight_strategy`, initialize all three to `None`. After validating a
strictly positive minimum and calculating `target_size`, calculate:

```python
minimum_required_cost = min_order_size * base_draft.price
share_shortfall = max(Decimal("0"), min_order_size - target_size)
budget_shortfall = max(Decimal("0"), minimum_required_cost - risk_budget)
```

Use `target_size < min_order_size` as the only minimum-size blocker. Return the
three values in `StrategyPreflightReport`. A missing or non-positive value adds
`"minimum order size is unavailable or invalid"`.

- [x] **Step 4: Run execution tests and verify GREEN**

Run:

```powershell
python -m pytest tests/test_execution.py -q
```

Expected: all execution tests pass with no external order/cancel calls in the
new rejection cases.

- [x] **Step 5: Commit Task 1**

```powershell
git add tests/test_execution.py trader/execution.py
git commit -m "feat: diagnose minimum-order eligibility"
```

### Task 2: Expose diagnostics in the CLI and operator documentation

**Files:**
- Modify: `tests/test_cli.py`
- Modify: `trader/cli.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `docs/superpowers/plans/2026-07-15-minimum-order-hard-gate.md`

**Interfaces:**
- Consumes: the three new `StrategyPreflightReport` diagnostic fields from Task 1.
- Produces: stable `preflight-strategy` output containing minimum cost and both shortfalls.

- [x] **Step 1: Write a failing CLI diagnostic test**

Extend the fake report with:

```python
minimum_required_cost=Decimal("4.00"),
share_shortfall=Decimal("4.15"),
budget_shortfall=Decimal("3.315"),
```

Assert the formatter includes:

```python
assert "minimum_required_cost=4.00" in output
assert "share_shortfall=4.15" in output
assert "budget_shortfall=3.315" in output
```

- [x] **Step 2: Run the CLI test and verify RED**

Run:

```powershell
python -m pytest tests/test_cli.py::test_strategy_preflight_formatter_is_explicitly_read_only -q
```

Expected: failure because the formatter does not print the new fields.

- [x] **Step 3: Print diagnostics and update operator rules**

Add a CLI line:

```python
(
    f"minimum_required_cost={report.minimum_required_cost} "
    f"share_shortfall={report.share_shortfall} "
    f"budget_shortfall={report.budget_shortfall}"
),
```

Document in `README.md` that the minimum is shares and show the formula
`minimum_required_cost = min_order_size * limit_price`. Update `AGENTS.md` to
require the exact-token live minimum and fail closed for missing/non-positive
values. Mark every completed plan checkbox `[x]`.

- [x] **Step 4: Run focused and full verification**

Run:

```powershell
python -m pytest tests/test_cli.py tests/test_execution.py -q
python -m ruff check .
python -m pytest
python trader.py --help
git diff --check
```

Expected: all commands exit `0`; the full suite reports zero failed tests; help
lists `preflight-strategy`.

- [x] **Step 5: Commit and push Task 2**

```powershell
git add AGENTS.md README.md docs/superpowers/plans/2026-07-15-minimum-order-hard-gate.md tests/test_cli.py trader/cli.py
git commit -m "docs: explain minimum-order no-trade gate"
git push origin codex/implement-mvp
```
