# -*- coding: utf-8 -*-
"""PR-B prerequisite P0c: quote-validation boundary tests (Gate 0 v3.1 approval)."""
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

def test_valid_quotes_pass():
    probs, viol = prb.validate_quotes(valid())
    assert probs is not None and not viol
    assert abs(float(probs["home"]) - 0.4328) < 0.001

def test_duplicate_outcome_rejected():
    quotes = valid() + [q("home", "0.50", "0.51")]
    probs, viol = prb.validate_quotes(quotes)
    assert probs is None and any("duplicate_outcome" in v for v in viol)

def test_non_finite_price_rejected():
    for bad in ("NaN", "Infinity", "-Infinity", "nan", "inf"):
        probs, viol = prb.validate_quotes([q("home", bad, "0.44")] + valid()[1:])
        assert probs is None, bad
        assert any("non_finite" in v or "unparseable" in v for v in viol), bad

def test_crossed_or_degenerate_book_rejected():
    for quotes in (
        [q("home", "0.44", "0.43")] + valid()[1:],      # bid >= ask
        [q("home", "0", "0.44")] + valid()[1:],         # bid <= 0
        [q("home", "0.43", "1")] + valid()[1:],         # ask >= 1
        valid()[:2],                                     # missing outcome
        [],                                              # empty
    ):
        probs, viol = prb.validate_quotes(quotes)
        assert probs is None

def test_time_boundary_inclusive():
    """Snapshot captured exactly at cutoff must be eligible (<=)."""
    from datetime import datetime, timezone
    cutoff = datetime(2026, 9, 12, 12, 0, tzinfo=timezone.utc)
    snap_t = datetime(2026, 9, 12, 12, 0, tzinfo=timezone.utc)
    assert prb.parse_dt(snap_t.isoformat()) <= cutoff
    after = datetime(2026, 9, 12, 12, 0, 1, tzinfo=timezone.utc)
    assert not (prb.parse_dt(after.isoformat()) <= cutoff)

def test_verdict_threshold_boundaries():
    probs = {"home": Decimal("0.45"), "draw": Decimal("0.35"), "away": Decimal("0.20")}
    j, _, _ = prb.verdict(probs, Decimal("0.45"), Decimal("0.10"))
    assert j  # exactly at both thresholds -> accept
    probs2 = {"home": Decimal("0.4499"), "draw": Decimal("0.35"), "away": Decimal("0.2001")}
    j2, _, _ = prb.verdict(probs2, Decimal("0.45"), Decimal("0.10"))
    assert not j2  # epsilon below -> reject
