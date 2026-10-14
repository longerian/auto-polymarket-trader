"""Q3-A2 (#394): deterministic offline fill simulator.

Pure functions over synthetic or stored full-depth order books. No network,
no randomness, no production writes. Given an asks ladder (ascending) and a
cash budget, walks the book level by level and reports what could
hypothetically be filled: shares, VWAP, cash used, fees, slippage vs best
ask, and unfillable remainder. Every result is labeled ``simulated_offline``
— none of it is real or promised Alpha; it is an execution-feasibility
study input for Q3/A3.

Model assumptions (explicit, all configurable per call):
- BUY side only (decision studies buy an outcome token).
- Asks are walked best-first; each level fills ``min(level_size,
  remaining_cash / price)`` — partial fills are native.
- ``fee_bps`` applies to cash used (default 0 = no fee assumption; the
  venue's current fee schedule must be confirmed before any real
  conclusion — recorded as a limitation, not silently assumed).
- ``min_order_size`` (venue minimum): if total filled shares fall below it,
  the fill is REJECTED (``below_min_order``) rather than rounded up.
- Tick-size rounding is NOT applied; documented limitation for A3 to note.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Iterable, Sequence

MODE = "simulated_offline"  # every result carries this; never drop it
DEFAULT_BUDGETS = (Decimal("10"), Decimal("50"), Decimal("100"))
ZERO = Decimal("0")


@dataclass(frozen=True)
class FillResult:
    budget: str
    status: str  # fully_allocated | insufficient_depth | below_min_order | empty_book
    filled_shares: str
    cash_used: str          # shares * price, before fees
    fees: str
    total_cost: str         # cash_used + fees
    vwap: str | None        # None when nothing filled
    best_ask: str | None
    slippage_bps: str | None  # (vwap-best)/best * 10000; None when nothing filled
    unfillable_budget: str   # budget - cash_used (fees excluded for clarity)
    mode: str = MODE
    note: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _dec(x) -> Decimal:
    return Decimal(str(x))


def _fmt(d: Decimal) -> str:
    return format(d.quantize(Decimal("0.00000001"), rounding=ROUND_DOWN), "f")


def simulate_fill(
    asks: Sequence[dict],
    budget,
    *,
    fee_bps: str | Decimal = "0",
    min_order_size: str | Decimal | None = None,
) -> FillResult:
    """Walk an asks ladder (already ordered best-first ascending) with a
    fixed cash budget. Deterministic: same inputs -> identical outputs."""
    budget_d = _dec(budget)
    fee_rate = _dec(fee_bps) / Decimal("10000")
    min_size = _dec(min_order_size) if min_order_size is not None else None

    if not asks:
        return FillResult(
            budget=str(budget_d), status="empty_book", filled_shares="0",
            cash_used="0", fees="0", total_cost="0", vwap=None, best_ask=None,
            slippage_bps=None, unfillable_budget=str(budget_d),
            note="no asks available; nothing fillable — UNKNOWN executability",
        )

    best_ask = _dec(asks[0]["price"])
    remaining = budget_d
    shares = ZERO
    cash = ZERO
    for level in asks:
        if remaining <= 0:
            break
        price = _dec(level["price"])
        size = _dec(level["size"])
        if price <= 0 or size <= 0:
            continue  # malformed level skipped deterministically
        affordable = remaining / price
        take = min(size, affordable)
        if take <= 0:
            continue
        shares += take
        cost = take * price
        cash += cost
        remaining -= cost

    if shares <= 0:
        return FillResult(
            budget=str(budget_d), status="empty_book", filled_shares="0",
            cash_used="0", fees="0", total_cost="0", vwap=None,
            best_ask=str(best_ask), slippage_bps=None,
            unfillable_budget=str(budget_d), note="nothing affordable",
        )

    if min_size is not None and shares < min_size:
        return FillResult(
            budget=str(budget_d), status="below_min_order",
            filled_shares=_fmt(shares), cash_used=_fmt(cash), fees=_fmt(cash * fee_rate),
            total_cost=_fmt(cash * (1 + fee_rate)), vwap=_fmt(cash / shares),
            best_ask=str(best_ask), slippage_bps=None,
            unfillable_budget=_fmt(remaining),
            note=f"filled {shares} < min_order_size {min_size}: venue would reject",
        )

    fees = cash * fee_rate
    vwap = cash / shares
    slip = (vwap - best_ask) / best_ask * Decimal("10000") if best_ask > 0 else None
    status = "fully_allocated" if remaining == 0 else "insufficient_depth"
    return FillResult(
        budget=str(budget_d), status=status, filled_shares=_fmt(shares),
        cash_used=_fmt(cash), fees=_fmt(fees), total_cost=_fmt(cash + fees),
        vwap=_fmt(vwap), best_ask=str(best_ask),
        slippage_bps=_fmt(slip) if slip is not None else None,
        unfillable_budget=_fmt(remaining),
    )


def simulate_budgets(
    asks: Sequence[dict],
    budgets: Iterable = DEFAULT_BUDGETS,
    *,
    fee_bps: str | Decimal = "0",
    min_order_size: str | Decimal | None = None,
) -> list[dict]:
    return [
        simulate_fill(asks, b, fee_bps=fee_bps, min_order_size=min_order_size).as_dict()
        for b in budgets
    ]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fill_simulator")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("simulate", help="offline fill simulation over a books JSON file")
    s.add_argument("--books-json", required=True,
                   help="JSON file containing an asks ladder (list of {price,size})")
    s.add_argument("--budgets", default="10,50,100")
    s.add_argument("--fee-bps", default="0")
    s.add_argument("--min-order-size", default=None)
    a = p.parse_args(argv)
    asks = json.loads(open(a.books_json).read())
    budgets = [Decimal(x) for x in a.budgets.split(",")]
    results = simulate_budgets(
        asks, budgets, fee_bps=a.fee_bps, min_order_size=a.min_order_size
    )
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
