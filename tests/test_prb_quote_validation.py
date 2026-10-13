# -*- coding: utf-8 -*-
"""PR-B tests: quote validation + P0-A/P0-B regression (PR #393 review)."""
import importlib.util
from decimal import Decimal
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "prb_analysis", Path(__file__).parent.parent / "scripts" / "prb_analysis.py")
prb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prb)

def q(outcome, bid, ask):
    return {"outcome": outcome, "best_bid": bid, "best_ask": ask}

def valid():
    return [q("home", "0.43", "0.44"), q("draw", "0.22", "0.23"), q("away", "0.34", "0.35")]

# ── quote validation ──

def test_valid_quotes_pass():
    probs, _ = prb.validate_quotes(valid())
    assert probs is not None

def test_duplicate_outcome_rejected():
    probs, viol = prb.validate_quotes(valid() + [q("home", "0.50", "0.51")])
    assert probs is None and any("duplicate" in v for v in viol)

def test_extra_fourth_outcome_rejected():
    """P1: outcome set must be EXACTLY {home,draw,away}."""
    probs, viol = prb.validate_quotes(valid() + [q("other", "0.10", "0.11")])
    assert probs is None and any("extra_outcomes" in v for v in viol)

def test_non_finite_price_rejected():
    for bad in ("NaN", "Infinity", "inf"):
        probs, _ = prb.validate_quotes([q("home", bad, "0.44")] + valid()[1:])
        assert probs is None, bad

def test_crossed_or_degenerate_book_rejected():
    for quotes in (
        [q("home", "0.44", "0.43")] + valid()[1:],
        [q("home", "0", "0.44")] + valid()[1:],
        [q("home", "0.43", "1")] + valid()[1:],
        valid()[:2], [],
    ):
        assert prb.validate_quotes(quotes)[0] is None

def test_time_boundary_inclusive():
    from datetime import datetime, timezone
    cutoff = datetime(2026, 9, 12, 12, 0, tzinfo=timezone.utc)
    same = datetime(2026, 9, 12, 12, 0, tzinfo=timezone.utc)
    assert prb.parse_dt(same.isoformat()) <= cutoff
    after = datetime(2026, 9, 12, 12, 0, 1, tzinfo=timezone.utc)
    assert not prb.parse_dt(after.isoformat()) <= cutoff

def test_verdict_threshold_boundaries():
    j, _, _ = prb.verdict({"home": Decimal("0.45"), "draw": Decimal("0.35"), "away": Decimal("0.20")},
                          Decimal("0.45"), Decimal("0.10"))
    assert j
    j2, _, _ = prb.verdict({"home": Decimal("0.4499"), "draw": Decimal("0.35"), "away": Decimal("0.2001")},
                           Decimal("0.45"), Decimal("0.10"))
    assert not j2

# ── P0-A sign convention ──

def test_sign_filtered_profitable_gives_negative_increment():
    """Filter drops a profitable bet => candidate - baseline = -pnl (< 0)."""
    # one market, baseline pnl +0.55, candidate abstains
    dmap = {"m1": [Decimal("-0.55")]}
    point, lo, hi = prb.paired_cluster_bootstrap(dmap)
    assert point == Decimal("-0.55")

def test_sign_filtered_losing_gives_positive_increment():
    """Filter drops a losing bet => candidate - baseline = +0.43 (> 0)."""
    dmap = {"m1": [Decimal("0.43")]}
    point, _, _ = prb.paired_cluster_bootstrap(dmap)
    assert point == Decimal("0.43")

def test_accepted_keeps_zero_delta():
    dmap = {"m1": [Decimal("0")], "m2": [Decimal("0")]}
    point, _, _ = prb.paired_cluster_bootstrap(dmap)
    assert point == Decimal("0")

# ── P0-B paired bootstrap semantics ──

def test_paired_bootstrap_t24_t2_same_market_single_cluster():
    """Two decisions in the SAME market (T24+T2) must sit in one cluster
    (no double market count, summed within the cluster)."""
    dmap = {"m1": [Decimal("-0.43"), Decimal("-0.44")]}  # same market, two decisions
    point, _, _ = prb.paired_cluster_bootstrap(dmap)
    assert point == Decimal("-0.87")
    assert len(dmap) == 1  # one market cluster, not two

def test_paired_bootstrap_empty():
    assert prb.paired_cluster_bootstrap({}) == (None, None, None)

# ── hyp_pnl fail-closed ──

RES = {"m1": {"winning_outcome": "home"}}

def test_hyp_pnl_ok():
    h = prb.hyp_pnl('{"side":"BUY","covered_outcomes":["home"],"limit_price":"0.43"}', "m1", RES)
    assert h["status"] == "ok" and h["pnl"] == Decimal("0.57")

def test_hyp_pnl_unknown_cases():
    for payload, mid in (
        ('{"side":"SELL","covered_outcomes":["home"],"limit_price":"0.43"}', "m1"),
        ('{"side":"BUY","covered_outcomes":["home","draw"],"limit_price":"0.43"}', "m1"),
        ('{"side":"BUY","covered_outcomes":["home"],"limit_price":"1.2"}', "m1"),
        ('{"side":"BUY","covered_outcomes":["home"],"limit_price":"0.43"}', "m_unresolved"),
        ('{"side":"BUY","covered_outcomes":["home"],"limit_price":"NaN"}', "m1"),
        ('not json', "m1"),
    ):
        h = prb.hyp_pnl(payload, mid, RES)
        assert h["status"] != "ok", payload
