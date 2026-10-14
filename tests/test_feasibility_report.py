"""Q3-A3 (#394): execution-feasibility report framework tests.

Synthetic fixtures only. Contracts locked by review 2026-10-14:
same-opportunity-set denominators, fail-closed lineage (input 'verified'
never mints PIT-valid), fail-closed books (no token / invalid book ->
unknown with no numbers), cash as structural baseline excluded from
PIT-valid, alpha_claim constant 'none'.
"""
from __future__ import annotations

import pytest

from trader.feasibility_report import (
    ALPHA_CLAIM, ArmSelection, build_report, evaluate_arm,
)

LADDER = [
    {"price": "0.50", "size": "50"},
    {"price": "0.45", "size": "200"},
    {"price": "0.42", "size": "100"},
]


def _sel(arm, *, raw=True, lineage="UNKNOWN", asks=LADDER, token="tok-1"):
    return ArmSelection(arm=arm, token_id=token, asks=asks,
                        raw_book_valid=raw, attempt_lineage_verified=lineage)


def _full_market(v1=None, v2=None, fav=None, cash=None):
    return [
        v1 if v1 is not None else ArmSelection(arm="V1"),
        v2 if v2 is not None else ArmSelection(arm="V2"),
        fav if fav is not None else ArmSelection(arm="favorite"),
        cash if cash is not None else ArmSelection(arm="cash"),
    ]


# ---------- B1: same-opportunity-set denominators ----------

def test_every_market_exactly_four_rows_fixed_order():
    rep = build_report({"m1": [_sel("V1"), ArmSelection(arm="cash")]})
    rows = rep["opportunities"]["m1"]
    assert [r["arm"] for r in rows] == ["V1", "V2", "favorite", "cash"]
    # missing arms are explicit no_selection, not dropped
    assert rows[1]["selection_status"] == "no_selection"
    assert rows[2]["selection_status"] == "no_selection"
    # machine check: denominators equal N for every arm
    assert rep["opportunity_set_size"] == 1
    for arm, counts in rep["arm_evidence_counts"].items():
        assert sum(counts.values()) == 1


def test_cash_only_market_fills_strategy_arms_with_no_selection():
    rep = build_report({"m1": [ArmSelection(arm="cash")]})
    rows = rep["opportunities"]["m1"]
    assert all(r["arm"] != "cash" and r["budgets"][0]["status"] == "no_selection"
               for r in rows[:3])


def test_duplicate_arm_fails_closed():
    with pytest.raises(ValueError, match="duplicate"):
        build_report({"m1": [_sel("V1"), _sel("V1"), ArmSelection(arm="cash")]})


def test_illegal_arm_fails_closed():
    with pytest.raises(ValueError, match="illegal"):
        build_report({"m1": [ArmSelection(arm="V3"), ArmSelection(arm="cash")]})


def test_multi_market_denominators_conserve():
    opps = {
        "m1": _full_market(v1=_sel("V1"), fav=_sel("favorite")),
        "m2": _full_market(v2=_sel("V2")),
        "m3": _full_market(v1=_sel("V1"), v2=_sel("V2"), fav=_sel("favorite")),
    }
    rep = build_report(opps)
    assert rep["opportunity_set_size"] == 3
    for arm, counts in rep["arm_evidence_counts"].items():
        assert sum(counts.values()) == 3
    assert rep["arm_evidence_counts"]["V1"]["hypothetical"] == 2
    assert rep["arm_evidence_counts"]["V1"]["unknown"] == 1  # m2 no_selection
    assert rep["arm_evidence_counts"]["cash"]["cash_baseline"] == 3


# ---------- B2: fail-closed lineage ----------

def test_input_verified_lineage_never_mints_pit_valid():
    row = evaluate_arm(_sel("V1", lineage="verified"))
    assert row["evidence_class"] == "hypothetical"
    assert row.get("lineage_untrusted") is True


def test_pit_valid_counts_structural_zero_with_reason():
    rep = build_report({"m1": _full_market(
        v1=_sel("V1", lineage="verified"), v2=_sel("V2", lineage="verified"),
        fav=_sel("favorite", lineage="verified"),
    )})
    assert rep["pit_valid_counts"] == {"V1": 0, "V2": 0, "favorite": 0}
    assert "downgraded" in rep["pit_valid_zero_reason"]
    for arm in ("V1", "V2", "favorite"):
        assert rep["arm_evidence_counts"][arm]["simulated"] == 0


# ---------- B3: fail-closed books ----------

def test_no_token_never_invokes_simulator():
    row = evaluate_arm(_sel("V1", token=None))  # asks present but no token
    assert row["evidence_class"] == "unknown"
    assert row["selection_status"] == "no_selection"
    for b in row["budgets"]:
        assert b["status"] == "no_selection"
        assert "filled_shares" not in b


def test_invalid_book_forces_unknown_strips_numbers():
    bad_asks = [{"price": "NaN", "size": "10"}]  # raw_valid=True but malformed
    row = evaluate_arm(_sel("V1", asks=bad_asks))
    assert row["evidence_class"] == "unknown"
    for b in row["budgets"]:
        assert b["status"] == "unknown_invalid_book"
        assert "filled_shares" not in b and "total_cost" not in b


def test_evidence_source_is_unverified_input():
    row = evaluate_arm(_sel("V1"))
    assert row["evidence_source"] == "unverified_input"


# ---------- cash baseline + boundaries ----------

def test_cash_baseline_class_and_zero_spend():
    row = evaluate_arm(ArmSelection(arm="cash"))
    assert row["evidence_class"] == "cash_baseline"
    for b in row["budgets"]:
        assert b["status"] == "cash_baseline"
        assert b["filled_shares"] == "0" and b["total_cost"] == "0"


def test_cash_never_counted_as_simulated_or_pit_valid():
    rep = build_report({"m1": _full_market(v1=_sel("V1"))})
    c = rep["arm_evidence_counts"]["cash"]
    assert c == {"simulated": 0, "hypothetical": 0, "unknown": 0, "cash_baseline": 1}


def test_boundaries_are_code_contracts():
    rep = build_report({"m1": _full_market(v1=_sel("V1"))})
    assert rep["mode"] == "simulated_offline"
    assert rep["alpha_claim"] == "none" and ALPHA_CLAIM == "none"
    assert rep["boundaries"]["input_lineage_claims_downgraded_not_honored"] is True
    lim = " ".join(rep["limitations"])
    assert "no verified forward-PIT evidence attached" in lim
    for rows in rep["opportunities"].values():
        for row in rows:
            assert row["mode"] == "simulated_offline"
            assert row["alpha_claim"] == "none"


def test_hypothetical_fill_numbers_use_a2_semantics():
    row = evaluate_arm(_sel("V1"))
    fills = {b["budget"]: b for b in row["budgets"]}
    assert fills["10"]["best_ask"] == "0.42"  # descending walk, cheapest first
    assert fills["10"]["status"] == "fully_allocated"
    assert fills["10"]["fee_model"] == "flat_bps_assumption"
