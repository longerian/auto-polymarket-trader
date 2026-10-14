"""Q3-A3 (#394): execution-feasibility report framework tests.

Synthetic fixtures only. The three hard boundaries are asserted as code
contracts: simulated_offline everywhere, hypothetical excluded from
PIT-valid, alpha_claim constant 'none'.
"""
from __future__ import annotations

from decimal import Decimal

from trader.feasibility_report import (
    ALPHA_CLAIM, ArmSelection, build_report, evaluate_arm,
)

LADDER = [
    {"price": "0.50", "size": "50"},
    {"price": "0.45", "size": "200"},
    {"price": "0.42", "size": "100"},
]


def _sel(arm, *, raw=True, lineage="UNKNOWN", asks=LADDER, token="t1"):
    return ArmSelection(arm=arm, token_id=token, asks=asks,
                        raw_book_valid=raw, attempt_lineage_verified=lineage)


def test_evidence_classes():
    # verified lineage (future path) -> simulated
    assert evaluate_arm(_sel("V1", lineage="verified"))["evidence_class"] == "simulated"
    # lineage UNKNOWN -> hypothetical (book valid but not PIT-proven)
    assert evaluate_arm(_sel("V2"))["evidence_class"] == "hypothetical"
    # invalid/missing book -> unknown
    assert evaluate_arm(_sel("favorite", raw=False))["evidence_class"] == "unknown"
    assert evaluate_arm(_sel("V1", asks=[]))["evidence_class"] == "unknown"
    # cash baseline needs no book
    assert evaluate_arm(ArmSelection(arm="cash"))["evidence_class"] == "simulated"


def test_boundaries_are_code_contracts():
    rep = build_report({"m1": [_sel("V1"), _sel("V2"), _sel("favorite"), ArmSelection(arm="cash")]})
    assert rep["mode"] == "simulated_offline"
    assert rep["alpha_claim"] == "none"
    assert ALPHA_CLAIM == "none"
    assert rep["boundaries"]["executable_alpha_requires_real_fee_and_order_evidence"] is True
    for rows in rep["opportunities"].values():
        for row in rows:
            assert row["mode"] == "simulated_offline"
            assert row["alpha_claim"] == "none"


def test_hypothetical_excluded_from_pit_valid_tally():
    rep = build_report({"m1": [_sel("V1"), _sel("V2"), _sel("favorite"), ArmSelection(arm="cash")]})
    c = rep["arm_evidence_counts"]
    assert c["V1"] == {"simulated": 0, "hypothetical": 1, "unknown": 0}
    assert c["V2"] == {"simulated": 0, "hypothetical": 1, "unknown": 0}
    assert c["favorite"] == {"simulated": 0, "hypothetical": 1, "unknown": 0}
    assert c["cash"] == {"simulated": 1, "hypothetical": 0, "unknown": 0}
    assert "EXCLUDED" in rep["pit_valid_subset_note"]


def test_simulated_arm_uses_fill_simulator_semantics():
    row = evaluate_arm(_sel("V1", lineage="verified"))
    fills = {b["budget"]: b for b in row["budgets"]}
    # descending ladder walked cheapest-first: best 0.42
    assert fills["10"]["best_ask"] == "0.42"
    assert fills["10"]["status"] == "fully_allocated"
    assert fills["10"]["fee_model"] == "flat_bps_assumption"
    # rejected fills stay zero-execution (A2 contract passes through)
    row2 = evaluate_arm(_sel("V1", lineage="verified", asks=[{"price": "0.42", "size": "1"}]),
                        min_order_size="50")
    assert row2["budgets"][0]["status"] in ("below_min_order", "insufficient_depth")


def test_unknown_arm_no_fill_numbers():
    row = evaluate_arm(_sel("V1", raw=False))
    assert row["evidence_class"] == "unknown"
    for b in row["budgets"]:
        assert b["status"] == "unknown_no_valid_book"
        assert "filled_shares" not in b


def test_cash_baseline_spends_nothing():
    row = evaluate_arm(ArmSelection(arm="cash"))
    for b in row["budgets"]:
        assert b["status"] == "cash_baseline"
        assert b["filled_shares"] == "0" and b["total_cost"] == "0"


def test_multi_market_counts_and_conservation():
    opps = {
        "m1": [_sel("V1"), ArmSelection(arm="cash")],
        "m2": [_sel("V1", raw=False), _sel("favorite")],
        "m3": [_sel("V2", lineage="verified"), _sel("favorite")],
    }
    rep = build_report(opps)
    c = rep["arm_evidence_counts"]
    assert c["V1"] == {"simulated": 0, "hypothetical": 1, "unknown": 1}
    assert c["V2"] == {"simulated": 1, "hypothetical": 0, "unknown": 0}
    assert c["favorite"] == {"simulated": 0, "hypothetical": 2, "unknown": 0}
    assert c["cash"] == {"simulated": 1, "hypothetical": 0, "unknown": 0}
    # totals conserve across arms
    total = sum(sum(v.values()) for v in c.values())
    assert total == sum(len(s) for s in opps.values())
