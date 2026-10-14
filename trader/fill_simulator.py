"""Q3-A2 (#394): deterministic offline fill simulator.

Pure functions over synthetic or stored full-depth order books. No network,
no randomness, no production writes.

Book order contract: Polymarket CLOB returns asks **descending (best ask
last)**; this module therefore NORMALIZES levels ascending internally —
callers never need to sort and wrong-order inputs cannot mis-walk the book.

Budget contract: ``budget`` is an **all-in USDC spending cap** — sized
level-by-level with the level's fee reserved, so ``total_cost <= budget``
always holds and ``unfillable_budget = budget - total_cost``.

Fee contract: flat bps is an EXPLICIT SCENARIO ASSUMPTION, reported on
every result (``fee_model=flat_bps_assumption``) — 0 included ("0 fee
assumption"). The venue's real schedule (price-dependent) must be matched
in Q3-B before any real conclusion.

Rejected fills (``below_min_order``) report ZERO actual fill/cost;
theoretical attempt values go to ``potential_*`` fields so downstream
summations can never count a rejected order as an execution.

Fail-closed inputs: malformed levels (non-finite, out-of-band price,
non-positive size, missing fields) or invalid parameters yield
``invalid_book`` / ``invalid_parameters`` with zeroed outputs — never a
plausible-looking "fillable" result built by silently skipping bad levels.

Every result carries ``mode=simulated_offline`` — never real Alpha.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from typing import Iterable, Sequence

MODE = "simulated_offline"
FEE_MODEL = "flat_bps_assumption"
DEFAULT_BUDGETS = (Decimal("10"), Decimal("50"), Decimal("100"))
Q8 = Decimal("0.00000001")
ZERO = Decimal("0")


def _dec(x) -> Decimal:
    return Decimal(str(x))


def _fmt(d: Decimal) -> str:
    return format(d.quantize(Q8, rounding=ROUND_DOWN), "f")


def _fmt_opt(d: Decimal | None) -> str | None:
    return _fmt(d) if d is not None else None


def _valid_level(level) -> Decimal | None:
    """Return the level's price if fully valid, else None (fail-closed)."""
    try:
        if not isinstance(level, dict):
            return None
        price = _dec(level["price"])
        size = _dec(level["size"])
    except (KeyError, InvalidOperation, ValueError, TypeError):
        return None
    if not price.is_finite() or not size.is_finite():
        return None
    if price <= 0 or price > 1 or size <= 0:
        return None
    return price


@dataclass(frozen=True)
class FillResult:
    budget: str
    status: str  # fully_allocated|insufficient_depth|below_min_order|empty_book|invalid_book|invalid_parameters
    filled_shares: str
    cash_used: str
    fees: str
    total_cost: str
    vwap: str | None
    best_ask: str | None
    slippage_bps: str | None
    unfillable_budget: str
    fee_model: str = FEE_MODEL
    fee_bps: str = "0"
    potential_shares: str | None = None   # theoretical attempt (rejected fills only)
    potential_cash_used: str | None = None
    mode: str = MODE
    note: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _zeroed(budget, status, note, best_ask=None, fee_bps="0") -> FillResult:
    return FillResult(
        budget=str(budget), status=status, filled_shares="0", cash_used="0",
        fees="0", total_cost="0", vwap=None, best_ask=best_ask,
        slippage_bps=None, unfillable_budget=str(budget), fee_bps=str(fee_bps),
        note=note,
    )


def simulate_fill(
    asks: Sequence[dict],
    budget,
    *,
    fee_bps: str | Decimal = "0",
    min_order_size: str | Decimal | None = None,
) -> FillResult:
    """Walk the asks ladder (any input order) with an all-in cash cap.
    Deterministic: same inputs -> identical outputs."""
    # --- parameter validation (fail-closed) ---
    try:
        budget_d = _dec(budget)
        fee_rate_bps = _dec(fee_bps)
        min_size = _dec(min_order_size) if min_order_size is not None else None
    except (InvalidOperation, ValueError, TypeError):
        return _zeroed(budget, "invalid_parameters", "unparseable parameter")
    if not budget_d.is_finite() or budget_d <= 0:
        return _zeroed(budget, "invalid_parameters", "budget must be finite > 0", fee_bps=str(fee_bps))
    if not fee_rate_bps.is_finite() or fee_rate_bps < 0:
        return _zeroed(budget, "invalid_parameters", "fee_bps must be finite >= 0", fee_bps=str(fee_bps))
    if min_size is not None and (not min_size.is_finite() or min_size < 0):
        return _zeroed(budget, "invalid_parameters", "min_order_size must be finite >= 0", fee_bps=str(fee_bps))

    # --- book normalization (fail-closed; ascending best-first) ---
    levels: list[tuple[Decimal, dict]] = []
    for level in asks:
        price = _valid_level(level)
        if price is None:
            return _zeroed(
                budget, "invalid_book",
                "malformed ask level (non-finite/out-of-band/missing); "
                "fail-closed — no silent skipping", fee_bps=str(fee_bps),
            )
        levels.append((price, level))
    if not levels:
        return _zeroed(budget, "empty_book",
                       "no asks available; nothing fillable — UNKNOWN executability",
                       fee_bps=str(fee_bps))
    levels.sort(key=lambda t: t[0])  # ascending: cheapest first, input order irrelevant
    best_ask = levels[0][0]

    fee_rate = fee_rate_bps / Decimal("10000")
    remaining = budget_d
    shares = ZERO
    cash = ZERO
    fees_total = ZERO
    for price, level in levels:
        if remaining <= 0:
            break
        size = _dec(level["size"])
        effective = price * (1 + fee_rate)  # all-in cost per share at this level
        affordable = remaining / effective
        take = min(size, affordable)
        if take <= 0:
            continue
        cost = take * price
        fee = cost * fee_rate
        shares += take
        cash += cost
        fees_total += fee
        remaining -= cost + fee

    if shares <= 0:
        return _zeroed(budget, "empty_book", "nothing affordable",
                       best_ask=str(best_ask), fee_bps=str(fee_bps))

    # --- venue minimum: rejection means ZERO actual execution ---
    if min_size is not None and shares < min_size:
        return FillResult(
            budget=str(budget_d), status="below_min_order",
            filled_shares="0", cash_used="0", fees="0", total_cost="0",
            vwap=None, best_ask=str(best_ask), slippage_bps=None,
            unfillable_budget=str(budget_d), fee_bps=str(fee_bps),
            potential_shares=_fmt(shares), potential_cash_used=_fmt(cash),
            note=f"venue rejects: theoretical {shares} < min_order_size {min_size}",
        )

    vwap = cash / shares
    slip = (vwap - best_ask) / best_ask * Decimal("10000")
    total_cost = cash + fees_total
    # Decimal division at finite precision leaves rounding dust (|residual|
    # can be ~1e-26): anything at or below the 8dp reporting quantum is
    # budget exhaustion, NOT leftover budget — and negative dust must never
    # surface as "-0.00000000" or flip the status to insufficient_depth.
    if abs(remaining) <= Q8:
        remaining = ZERO
    elif remaining < 0:  # beyond dust: clamp defensively, never report negative
        remaining = ZERO
    status = "fully_allocated" if remaining == 0 else "insufficient_depth"
    return FillResult(
        budget=str(budget_d), status=status, filled_shares=_fmt(shares),
        cash_used=_fmt(cash), fees=_fmt(fees_total), total_cost=_fmt(total_cost),
        vwap=_fmt(vwap), best_ask=str(best_ask), slippage_bps=_fmt(slip),
        unfillable_budget=_fmt(remaining), fee_bps=str(fee_bps),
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
                   help="JSON file containing an asks ladder (any order)")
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
