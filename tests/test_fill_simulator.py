"""Q3-A2 (#394): deterministic offline fill simulator tests.

All books are synthetic. Exact-decimal math asserted. Regression groups
required by review 2026-10-14: (1) real-book descending order, (2) fee
conservation vs all-in budget, (3) rejected orders execute zero, (4)
malformed inputs degrade fail-closed.
"""
from __future__ import annotations

from decimal import Decimal

from trader import fill_simulator as fs

Q8 = Decimal("0.00000001")


def _q8(d) -> Decimal:
    return Decimal(d).quantize(Q8, rounding="ROUND_DOWN")


# Polymarket-style DESCENDING ladder (best ask LAST) — the real shape
LADDER_DESC = [
    {"price": "0.50", "size": "50"},
    {"price": "0.45", "size": "200"},
    {"price": "0.42", "size": "100"},
]
LADDER_ASC = list(reversed(LADDER_DESC))
LADDER_SHUFFLED = [LADDER_DESC[1], LADDER_DESC[2], LADDER_DESC[0]]


# ---------- group 1: input order must not matter ----------

def test_descending_book_walks_cheapest_first():
    r = fs.simulate_fill(LADDER_DESC, "10")
    # must buy at 0.42 (best), NOT at 0.50 (first element)
    assert r.status == "fully_allocated"
    assert r.best_ask == "0.42"
    assert Decimal(r.filled_shares) == _q8(Decimal("10") / Decimal("0.42"))
    assert r.vwap == "0.42000000"
    assert Decimal(r.slippage_bps) == 0


def test_all_input_orders_produce_identical_results():
    ref = fs.simulate_fill(LADDER_ASC, "100")
    for ladder in (LADDER_DESC, LADDER_SHUFFLED):
        other = fs.simulate_fill(ladder, "100")
        assert other == ref
    assert ref.best_ask == "0.42"
    assert Decimal(ref.slippage_bps) > 0  # crosses into 0.45 level


# ---------- group 2: all-in budget conservation with fees ----------

def test_fee_conservation_single_level():
    for fee_bps in ("0", "100", "250"):
        r = fs.simulate_fill(LADDER_DESC, "10", fee_bps=fee_bps)
        assert r.fee_bps == fee_bps and r.fee_model == "flat_bps_assumption"
        # all-in invariant
        assert Decimal(r.total_cost) <= Decimal("10")
        assert Decimal(r.total_cost) == _q8(Decimal("10") - Decimal(r.unfillable_budget))
        assert r.status == "fully_allocated", fee_bps
        # fee = cash * rate exactly
        rate = Decimal(fee_bps) / Decimal("10000")
        assert Decimal(r.fees) == _q8(Decimal(r.cash_used) * rate)
        # 8dp presentation rounding: parts may differ from total by < 2e-8
        assert abs(Decimal(r.cash_used) + Decimal(r.fees) - Decimal(r.total_cost)) < Decimal("1e-7")


def test_fee_conservation_crosses_levels_and_short_depth():
    for fee_bps in ("0", "100", "250"):
        r = fs.simulate_fill(LADDER_DESC, "100", fee_bps=fee_bps)
        assert Decimal(r.total_cost) <= Decimal("100")
        full = fs.simulate_fill(LADDER_DESC, "10000", fee_bps=fee_bps)
        assert full.status == "insufficient_depth"
        assert Decimal(full.total_cost) <= Decimal("10000")
        # whole-depth all-in cost with fees: (42+90+25) * (1+rate)
        rate = Decimal(fee_bps) / Decimal("10000")
        expected = (Decimal(42) + Decimal(90) + Decimal(25)) * (1 + rate)
        assert Decimal(full.total_cost) == _q8(expected)
        assert Decimal(full.unfillable_budget) == _q8(Decimal("10000") - expected)


def test_insufficient_depth_partial_fill_no_fees():
    r = fs.simulate_fill(LADDER_DESC, "10000")
    assert r.status == "insufficient_depth"
    assert Decimal(r.filled_shares) == Decimal(350)
    assert Decimal(r.cash_used) == Decimal(157)
    assert Decimal(r.unfillable_budget) == Decimal("10000") - Decimal(157)


# ---------- group 3: rejected orders execute zero ----------

def test_below_min_order_zero_actual_fill_with_potential_fields():
    r = fs.simulate_fill(LADDER_DESC, "0.50", min_order_size="5")
    assert r.status == "below_min_order"
    assert r.filled_shares == "0"
    assert r.cash_used == "0" and r.fees == "0" and r.total_cost == "0"
    assert r.potential_shares is not None and Decimal(r.potential_shares) > 0
    assert r.potential_cash_used is not None
    assert Decimal(r.unfillable_budget) == Decimal("0.50")
    assert "rejects" in r.note


def test_min_order_passes_when_filled_enough():
    r = fs.simulate_fill(LADDER_DESC, "10", min_order_size="5")
    assert r.status == "fully_allocated"
    assert Decimal(r.filled_shares) > Decimal("5")


# ---------- group 4: malformed inputs degrade fail-closed ----------

def test_malformed_level_rejects_whole_book():
    for bad in (
        [{"price": "0", "size": "10"}],                       # zero price
        [{"price": "-0.3", "size": "4"}],                     # negative price
        [{"price": "1.30", "size": "4"}],                     # out of band
        [{"price": "NaN", "size": "4"}],                      # non-finite
        [{"price": "Infinity", "size": "4"}],
        [{"size": "4"}],                                      # missing price
        [{"price": "0.42"}],                                  # missing size
        [{"price": "0.42", "size": "0"}],                     # zero size
        [{"price": "0.42", "size": "-5"}],                    # negative size
        ["not-a-dict"],
    ):
        r = fs.simulate_fill(bad, "10")
        assert r.status == "invalid_book", bad
        assert r.filled_shares == "0" and r.total_cost == "0"
        assert "fail-closed" in r.note


def test_valid_book_with_one_bad_level_still_rejects():
    # no silent skipping of dirty levels: a plausible fill built by
    # dropping the bad level must not appear
    dirty = LADDER_DESC + [{"price": "0.99", "size": "oops"}]
    r = fs.simulate_fill(dirty, "10")
    assert r.status == "invalid_book"


def test_invalid_parameters_fail_closed():
    for budget in ("0", "-5", "NaN", "abc"):
        r = fs.simulate_fill(LADDER_DESC, budget)
        assert r.status == "invalid_parameters", budget
        assert r.total_cost == "0"
    assert fs.simulate_fill(LADDER_DESC, "10", fee_bps="-1").status == "invalid_parameters"
    assert fs.simulate_fill(LADDER_DESC, "10", min_order_size="-2").status == "invalid_parameters"


def test_empty_book_is_unknown_executability():
    r = fs.simulate_fill([], "50")
    assert r.status == "empty_book"
    assert r.vwap is None and r.slippage_bps is None
    assert "UNKNOWN" in r.note


# ---------- basics preserved ----------

def test_determinism_same_inputs_identical_outputs():
    a = fs.simulate_fill(LADDER_DESC, "77.7", fee_bps="25", min_order_size="1")
    b = fs.simulate_fill(LADDER_DESC, "77.7", fee_bps="25", min_order_size="1")
    assert a == b


def test_budgets_wrapper_covers_default_levels():
    results = fs.simulate_budgets(LADDER_DESC, min_order_size="1")
    assert [x["budget"] for x in results] == ["10", "50", "100"]
    assert all(x["mode"] == "simulated_offline" for x in results)
    assert all(x["fee_model"] == "flat_bps_assumption" for x in results)


# ---------- P0 regression: rounding dust must not flip status ----------

def test_budget_status_conservation_matrix():
    # all default budgets x fee levels that exhaust depth exactly:
    # fully_allocated, unfillable exactly zero (no -0.00000000), all-in holds
    for budget in ("10", "50", "100"):
        for fee_bps in ("0", "100", "250"):
            r = fs.simulate_fill(LADDER_DESC, budget, fee_bps=fee_bps)
            assert r.status == "fully_allocated", (budget, fee_bps, r.status)
            assert r.unfillable_budget == "0.00000000", (budget, fee_bps, r.unfillable_budget)
            assert Decimal(r.total_cost) <= Decimal(budget)
            assert not r.unfillable_budget.startswith("-")


def test_insufficient_depth_still_reports_positive_remainder():
    r = fs.simulate_fill(LADDER_DESC, "10000", fee_bps="100")
    assert r.status == "insufficient_depth"
    assert Decimal(r.unfillable_budget) > 0
    assert Decimal(r.total_cost) <= Decimal("10000")
