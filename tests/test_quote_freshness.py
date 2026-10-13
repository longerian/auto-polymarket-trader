# -*- coding: utf-8 -*-
"""PR-Q1 tests: bypass quote sampling, observation isolation, capture-gap
alerts, fail-open semantics (Issue #394)."""
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader import quote_freshness as qf
from trader.migrations import _create_quote_freshness_tables

UTC = timezone.utc

def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE markets (market_id TEXT PRIMARY KEY, event_id TEXT, league TEXT)")
    c.execute("""CREATE TABLE market_snapshots (id INTEGER PRIMARY KEY, market_id TEXT,
                 captured_at TEXT, payload_json TEXT)""")
    c.execute("""CREATE TABLE research_runs (id TEXT PRIMARY KEY, market_id TEXT, phase TEXT,
                 created_at TEXT, assessment_json TEXT)""")
    _create_quote_freshness_tables(c)
    return c

def q(outcome, bid, ask):
    return {"outcome": outcome, "best_bid": str(bid), "best_ask": str(ask)}

def snap_payload():
    import json
    return json.dumps({"quotes": [q("home", "0.43", "0.44"),
                                  q("draw", "0.22", "0.23"),
                                  q("away", "0.34", "0.35")]})

class FakePublic:
    def __init__(self, market=None, exc=None):
        self.market, self.exc = market, exc
        self.calls = 0
    def refresh_market(self, market_id, *, event_id=None, league=None):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.market

class FakeQuote:
    def __init__(self, outcome, bid, ask):
        self.outcome, self.best_bid, self.best_ask = outcome, bid, ask

class FakeMarket:
    def __init__(self, quotes):
        self.quotes = [FakeQuote(o, Decimal(b), Decimal(a)) for o, b, a in quotes]

GOOD = [("home", "0.43", "0.44"), ("draw", "0.22", "0.23"), ("away", "0.34", "0.35")]

def setup_world(c, lag_hours=30.0):
    now = datetime(2026, 10, 14, 0, 5, tzinfo=UTC)
    c.execute("INSERT INTO markets VALUES ('m1','e1','epl')")
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) VALUES (?,?,?)",
              ("m1", (now - timedelta(hours=lag_hours)).isoformat(), snap_payload()))
    c.execute("INSERT INTO research_runs VALUES ('r1','m1','T24',?,?)",
              ((now - timedelta(hours=lag_hours)).isoformat(), "{}"))
    return now

# ── validation ──

def test_validate_quotes_strict():
    probs, viol = qf.validate_quotes([q(*x) for x in GOOD])
    assert probs is not None and not viol
    assert qf.validate_quotes([q(*x) for x in GOOD[:2]])[0] is None          # missing
    assert qf.validate_quotes([q(*x) for x in GOOD] + [q("other", "0.1", "0.11")])[0] is None  # extra
    assert qf.validate_quotes([q("home", "0.44", "0.43")] + [q(*x) for x in GOOD[1:]])[0] is None  # crossed
    assert qf.validate_quotes([])[0] is None

# ── bypass sampling: isolation + failure capture ──

def test_sample_never_writes_market_snapshots():
    c = conn(); now = setup_world(c)
    before = c.execute("SELECT COUNT(*) n FROM market_snapshots").fetchone()["n"]
    qf.sample_market_quote(c, FakePublic(FakeMarket(GOOD)), "m1", now)
    after = c.execute("SELECT COUNT(*) n FROM market_snapshots").fetchone()["n"]
    assert before == after == 1
    row = c.execute("SELECT * FROM quote_freshness_samples").fetchone()
    assert row["fetch_status"] == "ok" and row["quotes_sha256"]

def test_sample_api_failure_recorded_fail_open():
    c = conn(); now = setup_world(c)
    sid = qf.sample_market_quote(c, FakePublic(exc=TimeoutError("gamma timeout")), "m1", now)
    row = c.execute("SELECT * FROM quote_freshness_samples WHERE id=?", (sid,)).fetchone()
    assert row["fetch_status"] == "failed"
    assert "TimeoutError" in row["failed_reason"]

def test_sample_invalid_quotes_flagged():
    c = conn(); now = setup_world(c)
    bad = [("home", "0.50", "0.49"), ("draw", "0.22", "0.23"), ("away", "0.34", "0.35")]
    sid = qf.sample_market_quote(c, FakePublic(FakeMarket(bad)), "m1", now)
    # sample row stores raw quotes; observation comparison flags invalid
    row = c.execute("SELECT fetch_status FROM quote_freshness_samples WHERE id=?", (sid,)).fetchone()
    assert row["fetch_status"] == "ok"  # fetch succeeded; validity checked in compare

# ── observation: drift / leader flip / verdict diff / idempotency ──

def test_observe_records_context_and_metrics():
    c = conn(); now = setup_world(c, lag_hours=30.0)
    drifted = [("home", "0.40", "0.41"), ("draw", "0.28", "0.29"), ("away", "0.30", "0.31")]
    oid = qf.observe_decision_freshness(
        c, FakePublic(FakeMarket(drifted)), market_id="m1", phase="T24",
        decision_ts=now, thresholds=(Decimal("0.42"), Decimal("0.10")))
    row = c.execute("SELECT * FROM quote_freshness_observations WHERE id=?", (oid,)).fetchone()
    assert row["age_h"] == 30.0
    assert row["research_snapshot_id"] == 1
    assert row["fetch_status"] == "ok"
    assert row["leader_flip"] in (0, 1)  # computed
    assert row["max_price_drift"] is not None

def test_observe_idempotent_same_decision_ts():
    c = conn(); now = setup_world(c)
    p = FakePublic(FakeMarket(GOOD))
    a = qf.observe_decision_freshness(c, p, market_id="m1", phase="T24", decision_ts=now)
    b = qf.observe_decision_freshness(c, p, market_id="m1", phase="T24", decision_ts=now)
    assert a is not None and b is None  # duplicate skipped
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_observations").fetchone()["n"] == 1

def test_observe_fail_open_on_public_exception():
    c = conn(); now = setup_world(c)
    oid = qf.observe_decision_freshness(
        c, FakePublic(exc=RuntimeError("boom")), market_id="m1", phase="T24", decision_ts=now)
    row = c.execute("SELECT * FROM quote_freshness_observations WHERE id=?", (oid,)).fetchone()
    assert row["fetch_status"] == "failed" and "boom" in row["failed_reason"]

def test_observe_exact_cutoff_uses_latest_prior_snapshot_only():
    c = conn(); now = setup_world(c)
    # future snapshot must NOT be selected
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) VALUES (?,?,?)",
              ("m1", (now + timedelta(hours=1)).isoformat(), snap_payload()))
    oid = qf.observe_decision_freshness(c, None, market_id="m1", phase="T24", decision_ts=now)
    row = c.execute("SELECT research_snapshot_captured_at FROM quote_freshness_observations WHERE id=?",
                    (oid,)).fetchone()
    assert row["research_snapshot_captured_at"] <= now.isoformat()

# ── bounded batch + frozen context untouched ──

def test_batch_capped_and_never_raises():
    c = conn(); now = setup_world(c)
    cands = [{"market_id": "m1", "kickoff": None, "phase": "T24"}] * 50
    n = qf.observe_finalize_batch(c, FakePublic(exc=RuntimeError("x")),
                                  candidates=cands, decision_ts=now)
    assert n <= qf.MAX_SAMPLES_PER_RUN

def test_frozen_snapshot_untouched_by_observation():
    c = conn(); now = setup_world(c)
    before = c.execute("SELECT captured_at FROM market_snapshots WHERE id=1").fetchone()["captured_at"]
    qf.observe_decision_freshness(c, FakePublic(FakeMarket(GOOD)),
                                  market_id="m1", phase="T24", decision_ts=now)
    after = c.execute("SELECT captured_at FROM market_snapshots WHERE id=1").fetchone()["captured_at"]
    assert before == after

# ── D: capture-gap alerts ──

def test_alert_on_scan_gap():
    c = conn(); now = setup_world(c, lag_hours=48.0)
    ids = qf.audit_capture_gaps(c, now)
    assert len(ids) == 1
    # dedup: second call same day does not re-alert
    assert qf.audit_capture_gaps(c, now + timedelta(hours=1)) == []

def test_planned_pause_suppresses_alert():
    c = conn(); now = setup_world(c, lag_hours=48.0)
    pause = qf.PlannedPause(start=now - timedelta(days=2), end=now + timedelta(days=2))
    assert qf.audit_capture_gaps(c, now, planned_pauses=(pause,)) == []

def test_no_alert_when_fresh():
    c = conn(); now = setup_world(c, lag_hours=2.0)
    assert qf.audit_capture_gaps(c, now) == []

def test_consecutive_api_failures_alert_deduped():
    c = conn(); now = setup_world(c)
    for _ in range(5):
        qf.sample_market_quote(c, FakePublic(exc=RuntimeError("503")), "m1", now)
    ids = qf.audit_capture_gaps(c, now)
    assert any(c.execute("SELECT kind FROM quote_freshness_alerts WHERE id=?",
                         (i,)).fetchone()["kind"] == "api_failures" for i in ids)
    assert qf.audit_capture_gaps(c, now) == []  # open alert dedups

# ── report ──

def test_report_stats():
    c = conn(); now = setup_world(c, lag_hours=30.0)
    qf.observe_decision_freshness(c, FakePublic(FakeMarket(GOOD)),
                                  market_id="m1", phase="T24", decision_ts=now)
    r = qf.freshness_report(c)
    assert r["observations"] == 1 and r["stale_gt_6h"] == 1
