"""Q3-A2 (#394): deterministic offline fill simulator tests.

All books are synthetic. Exact-decimal math is asserted (no floats).
Every result must carry mode=simulated_offline (never a real-Alpha claim).
"""
from __future__ import annotations

from decimal import Decimal

from trader import fill_simulator as fs

# three-level asks ladder: 0.42x100, 0.45x200, 0.50x50
LADDER = [
    {"price": "0.42", "size": "100"},
    {"price": "0.45", "size": "200"},
    {"price": "0.50", "size": "50"},
]


Q8 = Decimal("0.00000001")


def _q8(d):
    return d.quantize(Q8, rounding="ROUND_DOWN")


def test_small_budget_single_level_full_allocation():
    r = fs.simulate_fill(LADDER, "10")
    assert r.status == "fully_allocated"
    # $10 / 0.42 = 23.809523... shares, all at best level
    assert Decimal(r.filled_shares) == _q8(Decimal("10") / Decimal("0.42"))
    assert Decimal(r.vwap) == Decimal("0.42")
    assert r.slippage_bps == "0.00000000"
    assert Decimal(r.unfillable_budget) == 0
    assert r.mode == "simulated_offline"


def test_budget_crosses_levels_partial_of_third():
    r = fs.simulate_fill(LADDER, "100")
    # level1: 100*0.42 = 42; level2: 200*0.45 = 90 -> cumulative 132 > 100
    # level1 full: shares 100, cash 42; remaining 58 -> 58/0.45 = 128.888.. shares
    shares = Decimal(100) + Decimal(58) / Decimal("0.45")
    assert r.status == "fully_allocated"
    assert Decimal(r.filled_shares) == _q8(shares)
    cash = Decimal(42) + Decimal(58)
    assert Decimal(r.cash_used) == cash
    # vwap over quantized shares differs from exact division only at 8dp
    assert abs(Decimal(r.vwap) - cash / shares) < Decimal("1e-7")
    # slippage positive: vwap above best ask
    assert Decimal(r.slippage_bps) > 0


def test_insufficient_depth_partial_fill():
    r = fs.simulate_fill(LADDER, "10000")
    assert r.status == "insufficient_depth"
    # all depth: 100@0.42 + 200@0.45 + 50@0.50 = 42+90+25 = 157 cash
    assert Decimal(r.cash_used) == Decimal(157)
    assert Decimal(r.filled_shares) == Decimal(350)
    assert Decimal(r.unfillable_budget) == Decimal("10000") - Decimal(157)


def test_empty_book_is_unknown_executability():
    r = fs.simulate_fill([], "50")
    assert r.status == "empty_book"
    assert r.vwap is None and r.slippage_bps is None
    assert Decimal(r.unfillable_budget) == Decimal("50")
    assert "UNKNOWN" in r.note


def test_below_min_order_rejected_not_rounded():
    r = fs.simulate_fill(LADDER, "0.50", min_order_size="5")
    assert r.status == "below_min_order"
    assert Decimal(r.filled_shares) < Decimal("5")
    assert "reject" in r.note


def test_min_order_passes_when_filled_enough():
    r = fs.simulate_fill(LADDER, "10", min_order_size="5")
    assert r.status == "fully_allocated"
    assert Decimal(r.filled_shares) > Decimal("5")


def test_fees_applied_to_cash_used():
    r = fs.simulate_fill(LADDER, "10", fee_bps="100")  # 1%
    assert Decimal(r.fees) == Decimal(r.cash_used) * Decimal("0.01")
    assert Decimal(r.total_cost) == Decimal(r.cash_used) + Decimal(r.fees)


def test_malformed_levels_skipped_deterministically():
    dirty = [{"price": "0", "size": "10"}, {"price": "-0.3", "size": "4"}] + LADDER
    clean = fs.simulate_fill(LADDER, "100")
    dirty_r = fs.simulate_fill(dirty, "100")
    assert dirty_r.filled_shares == clean.filled_shares
    assert dirty_r.vwap == clean.vwap


def test_determinism_same_inputs_identical_outputs():
    a = fs.simulate_fill(LADDER, "77.7", fee_bps="25", min_order_size="1")
    b = fs.simulate_fill(LADDER, "77.7", fee_bps="25", min_order_size="1")
    assert a == b


def test_budgets_wrapper_covers_default_levels():
    results = fs.simulate_budgets(LADDER, min_order_size="1")
    assert [x["budget"] for x in results] == ["10", "50", "100"]
    assert all(x["mode"] == "simulated_offline" for x in results)
