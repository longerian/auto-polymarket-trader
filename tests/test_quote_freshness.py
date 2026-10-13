# -*- coding: utf-8 -*-
"""PR-Q1 rework tests: transaction-free fetch, real fetch timing, lineage
binding, mixed timestamp formats, alert wiring via CLI (Issue #394 review)."""
import json
import sqlite3
import sys
import types
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from trader import quote_freshness as qf
from trader.migrations import _create_quote_freshness_tables

UTC = timezone.utc

def make_conn():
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

def snap_json(quotes):
    return json.dumps({"quotes": quotes})

GOOD = [q("home", "0.43", "0.44"), q("draw", "0.22", "0.23"), q("away", "0.34", "0.35")]
DRIFTED = [q("home", "0.40", "0.41"), q("draw", "0.28", "0.29"), q("away", "0.30", "0.31")]

class FakeQuote:
    def __init__(self, outcome, bid, ask):
        self.outcome, self.best_bid, self.best_ask = outcome, Decimal(bid), Decimal(ask)

class FakeMarket:
    def __init__(self, market_id, quotes):
        self.market_id = market_id
        self.quotes = [
            FakeQuote(x["outcome"], x["best_bid"], x["best_ask"])
            if isinstance(x, dict) else FakeQuote(*x)
            for x in quotes
        ]

class FakePublic:
    def __init__(self, market=None, exc=None, on_fetch=None):
        self.market, self.exc, self.on_fetch = market, exc, on_fetch
    def refresh_market(self, market_id, *, event_id=None, league=None):
        if self.on_fetch:
            self.on_fetch()
        if self.exc:
            raise self.exc
        return self.market

def seed(c, market_id="m1", captured=None, quotes=GOOD, research=True):
    ts = captured or datetime(2026, 10, 13, 0, 5, tzinfo=UTC)
    c.execute("INSERT INTO markets VALUES (?,'e1','epl')", (market_id,))
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) VALUES (?,?,?)",
              (market_id, ts.isoformat(), snap_json(quotes)))
    if research:
        c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
                  (f"daily-run1-ck1-t24-abc123-{market_id}", market_id, ts.isoformat()))
    return ts

def cand(key="ck1", market_id="m1"):
    return qf.CandidateRef(candidate_key=key, market_id=market_id)

# ── validation ──

def test_validate_quotes_strict():
    v, viol = qf.validate_quotes(GOOD)
    assert v is not None and not viol
    total = sum(v.mids.values(), Decimal(0))
    assert v.probs["home"] == v.mids["home"] / total
    assert qf.validate_quotes(GOOD[:2])[0] is None
    assert qf.validate_quotes(GOOD + [q("other", "0.1", "0.11")])[0] is None
    assert qf.validate_quotes([q("home", "0.44", "0.43")] + GOOD[1:])[0] is None
    assert qf.validate_quotes([q("home", "NaN", "0.44")] + GOOD[1:])[0] is None

# ── P0-A: no network I/O inside write transactions ──

def test_no_fetch_inside_write_transaction():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    events = []
    @contextmanager
    def txn():
        events.append("txn_begin")
        yield c
        events.append("txn_end")
    pub = FakePublic(FakeMarket("m1", GOOD), on_fetch=lambda: events.append("fetch"))
    qf.observe_finalize_batch(c, txn, pub, run_id="daily-run1",
                              candidates=[cand()], decision_ts=decision)
    # every fetch strictly outside txn_begin..txn_end
    inside = False
    for e in events:
        if e == "txn_begin":
            inside = True
        elif e == "txn_end":
            inside = False
        elif e == "fetch":
            assert not inside, "network call inside write transaction"
    assert "fetch" in events and "txn_begin" in events

def test_write_txn_short_single_phase():
    c = make_conn(); ts = seed(c)
    events = []
    @contextmanager
    def txn():
        events.append("b")
        yield c
        events.append("e")
    qf.observe_finalize_batch(c, txn, FakePublic(FakeMarket("m1", GOOD)),
                              run_id="daily-run1", candidates=[cand()],
                              decision_ts=ts + timedelta(hours=30))
    assert events.count("b") == 1  # single short write transaction

# ── P0-B: real fetch timing, decision cutoff separate ──

def test_real_fetch_times_and_timing_class():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    real1 = datetime(2026, 10, 14, 6, 30, tzinfo=UTC)
    real2 = real1 + timedelta(seconds=2)
    clock = iter([real1, real2])
    qf.observe_finalize_batch(c, lambda: _null_txn(c),
                              FakePublic(FakeMarket("m1", GOOD)),
                              run_id="daily-run1", candidates=[cand()],
                              decision_ts=decision, wall_clock=lambda: next(clock))
    s = c.execute("SELECT * FROM quote_freshness_samples").fetchone()
    assert s["decision_cutoff_ts"] == decision.isoformat()
    assert s["fetch_started_at"] == real1.isoformat()
    assert s["fetch_completed_at"] == real2.isoformat()
    assert s["timing_class"] == "post_decision"  # honest label, never fake PIT

@contextmanager
def _null_txn(c):
    yield c

# ── P0-C: lineage binding ──

def test_lineage_bound_not_inferred():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
              "VALUES ('m1', ?, ?)", ((decision - timedelta(hours=1)).isoformat(), snap_json(GOOD)))
    qf.observe_finalize_batch(c, lambda: _null_txn(c), FakePublic(FakeMarket("m1", GOOD)),
                              run_id="daily-run1", candidates=[cand()],
                              decision_ts=decision,
                              frozen_snapshot_ids={"ck1": 1})
    o = c.execute("SELECT * FROM quote_freshness_observations").fetchone()
    assert o["run_id"] == "daily-run1" and o["candidate_key"] == "ck1"
    assert o["research_id"] == "daily-run1-ck1-t24-abc123-m1"  # bound to THIS run
    assert o["strategy_frozen_snapshot_id"] == 1
    assert o["strategy_frozen_provenance"] == "r5_frozen_context"
    assert o["research_snapshot_provenance"] == "not_observed"  # never inferred
    assert o["latest_snapshot_id"] == 2  # auxiliary, clearly labeled

def test_diff_vs_frozen_snapshot_drift_metrics():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.observe_finalize_batch(c, lambda: _null_txn(c), FakePublic(FakeMarket("m1", DRIFTED)),
                              run_id="daily-run1", candidates=[cand()],
                              decision_ts=decision,
                              frozen_snapshot_ids={"ck1": 1},
                              thresholds=(Decimal("0.42"), Decimal("0.10")))
    o = c.execute("SELECT * FROM quote_freshness_observations").fetchone()
    assert o["leader_flip"] in (0, 1)
    assert o["prob_drift"] and o["mid_drift"] and o["spread_drift"]
    assert o["threshold_verdict_diff"] in (0, 1)

# ── P1: fetch_success vs price_valid, mismatch, failure audit ──

def test_fetch_success_vs_price_valid_and_mismatch():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    crossed = [("home", "0.44", "0.43"), ("draw", "0.22", "0.23"), ("away", "0.34", "0.35")]
    qf.observe_finalize_batch(c, lambda: _null_txn(c), FakePublic(FakeMarket("m1", crossed)),
                              run_id="r", candidates=[cand()],
                              decision_ts=decision)
    s = c.execute("SELECT * FROM quote_freshness_samples").fetchone()
    assert s["fetch_success"] == 1 and s["price_valid"] == 0
    assert "invalid_quotes" in s["failed_reason"]
    # wrong market id returned
    c2 = make_conn(); ts2 = seed(c2)
    qf.observe_finalize_batch(c2, lambda: _null_txn(c2), FakePublic(FakeMarket("OTHER", GOOD)),
                              run_id="r", candidates=[cand()],
                              decision_ts=ts2 + timedelta(hours=30))
    s2 = c2.execute("SELECT market_id_mismatch FROM quote_freshness_samples").fetchone()
    assert s2["market_id_mismatch"] == "OTHER"

def test_api_failure_still_writes_observation_audit_row():
    c = make_conn(); ts = seed(c)
    qf.observe_finalize_batch(c, lambda: _null_txn(c), FakePublic(exc=TimeoutError("t")),
                              run_id="r", candidates=[cand()],
                              decision_ts=ts + timedelta(hours=30))
    o = c.execute("SELECT * FROM quote_freshness_observations").fetchone()
    assert o["status"] == "failed" and "TimeoutError" in o["failed_reason"]
    assert o["fetch_success"] == 0

# ── P1: idempotency, selection, budget, skips ──

def test_idempotent_per_run_candidate_and_skip_reasons():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    pub = FakePublic(FakeMarket("m1", GOOD))
    r1 = qf.observe_finalize_batch(c, lambda: _null_txn(c), pub, run_id="run1",
                                   candidates=[cand()], decision_ts=decision)
    r2 = qf.observe_finalize_batch(c, lambda: _null_txn(c), pub, run_id="run1",
                                   candidates=[cand()], decision_ts=decision)
    assert r1["observed"] == 1 and r2["skipped_existing"] == 1
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_observations").fetchone()["n"] == 1

def test_stale_first_selection_and_budget_skips_recorded():
    c = make_conn()
    fresh_ts = seed(c, market_id="mfresh", captured=datetime(2026, 10, 13, 22, 0, tzinfo=UTC))
    old_ts = seed(c, market_id="mstale", captured=datetime(2026, 10, 12, 0, 0, tzinfo=UTC))
    c.execute("INSERT INTO research_runs VALUES ('daily-run1-ckS-t24-x','mstale','T24',?,'{}')",
              (old_ts.isoformat(),))
    decision = datetime(2026, 10, 13, 23, 0, tzinfo=UTC)
    r = qf.observe_finalize_batch(
        c, lambda: _null_txn(c), FakePublic(FakeMarket("mstale", GOOD)),
        run_id="run1",
        candidates=[cand(key="ckF", market_id="mfresh"), cand(key="ckS", market_id="mstale")],
        decision_ts=decision, max_samples=1)
    o = c.execute("SELECT candidate_key, status FROM quote_freshness_observations "
                  "ORDER BY id").fetchall()
    keys = {row["candidate_key"]: row["status"] for row in o}
    assert keys.get("ckS") == "observed"        # stale selected first
    assert keys.get("ckF") == "skipped_budget"  # reason recorded

# ── P1-3: mixed Z / +00:00 timestamp formats, exact boundary ──

def test_mixed_timestamp_formats_exact_boundary():
    c = make_conn()
    t0 = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
              "VALUES ('m1', ?, ?)", (t0.strftime("%Y-%m-%dT%H:%M:%SZ"), snap_json(GOOD)))
    for delta, expect in ((timedelta(seconds=-1), None), (timedelta(0), 1),
                          (timedelta(seconds=1), 1)):
        snap = qf.latest_snapshot_at_or_before(c, "m1", t0 + delta)
        assert (snap is not None) == (expect is not None), delta

# ── P0-D: alerts with cadence evidence + planned pause + CLI entry ──

def test_alert_requires_cadence_evidence_or_flag():
    c = make_conn()  # empty DB: no expectation evidence -> no alert
    now = datetime(2026, 10, 14, 0, 0, tzinfo=UTC)
    assert qf.audit_capture_gaps(c, now) == []
    ts = seed(c, captured=datetime(2026, 10, 14, 0, 0, tzinfo=UTC))
    now2 = ts + timedelta(hours=48)
    assert qf.audit_capture_gaps(c, now2) == []  # single capture: no cadence evidence
    for d in range(8):  # build 8-day daily cadence
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES ('m1', ?, ?)",
                  ((datetime(2026, 10, 6, 0, 0, tzinfo=UTC) + timedelta(days=d)).isoformat(),
                   snap_json(GOOD)))
    now3 = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)  # last capture 10-14 00:00 +36h
    ids = qf.audit_capture_gaps(c, now3)
    assert len(ids) == 1
    assert qf.audit_capture_gaps(c, now3 + timedelta(hours=1)) == []  # dedup/day

def test_planned_pause_suppression_from_file(tmp_path: Path):
    c = make_conn()
    for d in range(8):
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES ('m1', ?, ?)",
                  ((datetime(2026, 10, 6, 0, 0, tzinfo=UTC) + timedelta(days=d)).isoformat(),
                   snap_json(GOOD)))
    now = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
    pf = tmp_path / "pauses.json"
    pf.write_text(json.dumps([
        {"start": "2026-10-13T00:00:00Z", "end": "2026-10-16T00:00:00Z",
         "reason": "planned maintenance"}]))
    pauses = qf.load_planned_pauses(str(pf))
    assert qf.audit_capture_gaps(c, now, planned_pauses=pauses) == []

def test_cli_audit_and_report(tmp_path: Path):
    dbp = tmp_path / "t.db"
    c = sqlite3.connect(dbp)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE market_snapshots (id INTEGER PRIMARY KEY, market_id TEXT, captured_at TEXT, payload_json TEXT)")
    c.execute("CREATE TABLE markets (market_id TEXT PRIMARY KEY, event_id TEXT, league TEXT)")
    c.execute("CREATE TABLE research_runs (id TEXT PRIMARY KEY, market_id TEXT, phase TEXT, created_at TEXT, assessment_json TEXT)")
    from trader.migrations import _create_quote_freshness_tables as _m
    _m(c)
    c.commit(); c.close()
    rc = qf.main(["report", "--db", str(dbp)])
    assert rc == 0
    rc = qf.main(["audit", "--db", str(dbp)])
    assert rc == 0  # empty db: no false alert, but entry point runnable

# ── isolation invariants ──

def test_market_snapshots_and_frozen_payload_untouched():
    c = make_conn(); ts = seed(c)
    before = c.execute(
        "SELECT id, captured_at, payload_json FROM market_snapshots").fetchall()
    qf.observe_finalize_batch(c, lambda: _null_txn(c), FakePublic(FakeMarket("m1", GOOD)),
                              run_id="r", candidates=[cand()],
                              decision_ts=ts + timedelta(hours=30),
                              frozen_snapshot_ids={"ck1": 1})
    after = c.execute("SELECT id, captured_at, payload_json FROM market_snapshots").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]

def test_scope_is_t24_only():
    c = make_conn(); ts = seed(c)
    qf.observe_finalize_batch(c, lambda: _null_txn(c), FakePublic(FakeMarket("m1", GOOD)),
                              run_id="r", candidates=[cand()],
                              decision_ts=ts + timedelta(hours=30))
    r = qf.freshness_report(c)
    assert r["by_phase"] == {"T24": 1}
    assert "T2" in r["scope_note"]
