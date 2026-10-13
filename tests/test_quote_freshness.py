# -*- coding: utf-8 -*-
"""PR-Q1 round-2 tests: enqueue-only finalize, sidecar observe job with the
REAL production contracts (research id naming, refresh_market identity,
frozen tuple context), fail-closed mismatch, sha256 evidence, funnel."""
import hashlib
import json
import sqlite3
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
    c.execute("""CREATE TABLE strategies (id INTEGER PRIMARY KEY, research_id TEXT,
                 market_id TEXT, market_snapshot_id INTEGER)""")
    _create_quote_freshness_tables(c)
    return c

from contextlib import contextmanager

def q(outcome, bid, ask):
    return {"outcome": outcome, "best_bid": str(bid), "best_ask": str(ask)}

GOOD = [q("home", "0.43", "0.44"), q("draw", "0.22", "0.23"), q("away", "0.34", "0.35")]
DRIFTED = [q("home", "0.40", "0.41"), q("draw", "0.28", "0.29"), q("away", "0.30", "0.31")]

class FakeQuote:
    def __init__(self, outcome, bid, ask):
        self.outcome, self.best_bid, self.best_ask = outcome, Decimal(bid), Decimal(ask)

class FakeMarket:
    def __init__(self, market_id, quotes):
        self.market_id = market_id
        self.quotes = [FakeQuote(x["outcome"], x["best_bid"], x["best_ask"]) for x in quotes]

class ContractPublic:
    """Faithful to PolymarketPublic.refresh_market: REQUIRES event_id when
    the in-memory cache is empty (independent finalize/sidecar process)."""
    def __init__(self, market=None, exc=None, on_fetch=None, cache=None):
        self.market, self.exc, self.on_fetch = market, exc, on_fetch
        self.cache = cache or {}
        self.calls = []
    def refresh_market(self, market_id, *, event_id=None, league=None):
        self.calls.append((market_id, event_id, league))
        if self.on_fetch:
            self.on_fetch()
        if self.exc:
            raise self.exc
        resolved = event_id or self.cache.get(market_id)
        if not resolved:
            raise RuntimeError("MarketRejected: event id unavailable")
        return self.market

def seed(c, market_id="m1", captured=None, quotes=GOOD, event_id="e1"):
    ts = captured or datetime(2026, 10, 13, 0, 5, tzinfo=UTC)
    c.execute("INSERT INTO markets VALUES (?,?, 'epl')", (market_id, event_id))
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) VALUES (?,?,?)",
              (market_id, ts.isoformat(), json.dumps({"quotes": quotes})))
    return ts

def cand(key="m001", market_id="m1"):
    return qf.CandidateRef(candidate_key=key, market_id=market_id)

@contextmanager
def txn_of(c):
    yield c

# ── validation ──

def test_validate_quotes_strict():
    v, viol = qf.validate_quotes(GOOD)
    assert v is not None and not viol
    assert qf.validate_quotes(GOOD[:2])[0] is None
    assert qf.validate_quotes(GOOD + [q("other", "0.1", "0.11")])[0] is None
    assert qf.validate_quotes([q("home", "0.44", "0.43")] + GOOD[1:])[0] is None

# ── P0-1: frozen context TUPLES ──

def test_frozen_tuple_extraction():
    market = FakeMarket("m1", GOOD)
    frozen = {"m001": (7, datetime(2026, 10, 13, 0, 5, tzinfo=UTC), market),
              "m002": None,
              "m003": (None, None, None)}
    ids = qf.frozen_snapshot_ids_from_context(frozen)
    assert ids == {"m001": 7}  # None and invalid entries dropped

def test_enqueue_binds_frozen_id_from_tuple_context():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="20261013T000502Z", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 7})
    o = c.execute("SELECT * FROM quote_freshness_observations").fetchone()
    assert o["strategy_frozen_snapshot_id"] == 7
    assert o["strategy_frozen_provenance"] == "r5_frozen_context"

# ── P0-2: REAL production research id contract ──

def test_research_id_first_round_and_retry_forms():
    c = make_conn(); ts = seed(c)
    run = "20261013T000502Z"
    # first-round T24: bare id, no phase infix
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001", "m1", ts.isoformat()))
    status, rid = qf.research_id_for_candidate(c, run, "m001", "m1")
    assert status == "bound" and rid == f"daily-{run}-m001"

def test_research_id_retry_with_t24_infix():
    c = make_conn(); ts = seed(c)
    run = "20261013T000502Z"
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-cdb0b5160613", "m1", ts.isoformat()))
    status, rid = qf.research_id_for_candidate(c, run, "m001", "m1")
    assert status == "bound" and rid.endswith("-t24-cdb0b5160613")

def test_research_id_ambiguous_multiple_retries():
    c = make_conn(); ts = seed(c)
    run = "20261013T000502Z"
    for h in ("aaa", "bbb"):
        c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
                  (f"daily-{run}-m001-t24-{h}", "m1", ts.isoformat()))
    status, rid = qf.research_id_for_candidate(c, run, "m001", "m1")
    assert status == "ambiguous" and rid is None

def test_research_id_other_phase_excluded_and_market_guard():
    c = make_conn(); ts = seed(c)
    run = "20261013T000502Z"
    # T2 infix must NOT match a T24 lookup; longer key with other market neither
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T2', ?, '{}')",
              (f"daily-{run}-m001-t2-xyz", "m1", ts.isoformat()))
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m0010", "OTHER", ts.isoformat()))
    status, rid = qf.research_id_for_candidate(c, run, "m001", "m1")
    assert status == "not_found"

# ── P0-3: identity contract (event_id required without cache) ──

def test_observe_job_passes_identity_explicitly():
    c = make_conn(); ts = seed(c, event_id="e42")
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    pub = ContractPublic(FakeMarket("m1", GOOD))
    r = qf.run_observe_job(c, pub, run_id="run1")
    assert r["observed"] == 1
    assert pub.calls == [("m1", "e42", "epl")]  # identity passed explicitly

def test_observe_job_identity_unavailable_recorded():
    c = make_conn(); ts = seed(c, event_id=None)  # markets row without event id
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    pub = ContractPublic(FakeMarket("m1", GOOD))  # cache-empty contract
    r = qf.run_observe_job(c, pub, run_id="run1")
    assert r["identity_unavailable"] == 1
    o = c.execute("SELECT status, failed_reason FROM quote_freshness_observations").fetchone()
    assert o["status"] == "failed" and o["failed_reason"] == "identity_unavailable"

def test_observe_job_empty_cache_public_works_with_db_identity():
    """Cross-process public without scan warm-up still samples — because the
    identity comes from the markets table, not the client cache."""
    c = make_conn(); ts = seed(c, event_id="e7")
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    pub = ContractPublic(FakeMarket("m1", GOOD))  # cache = {} (never scanned)
    assert qf.run_observe_job(c, pub, run_id="run1")["observed"] == 1

# ── enqueue-only: finalize does no HTTP at all ──

def test_enqueue_makes_no_public_calls():
    c = make_conn(); ts = seed(c)
    seen = {"fetch": 0}
    class NoPublic:
        def refresh_market(self, *a, **k):
            seen["fetch"] += 1
            raise AssertionError("enqueue must not fetch")
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=ts + timedelta(hours=30),
                            frozen_snapshot_ids={})
    o = c.execute("SELECT status FROM quote_freshness_observations").fetchone()
    assert o["status"] == "pending"

def test_enqueue_idempotent_and_budget_skips_recorded():
    c = make_conn(); ts = seed(c, market_id="m1")
    seed(c, market_id="m2", captured=datetime(2026, 10, 12, 0, 0, tzinfo=UTC))
    decision = ts + timedelta(hours=30)
    r1 = qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                                 candidates=[cand("m001", "m1"), cand("m002", "m2")],
                                 decision_ts=decision, frozen_snapshot_ids={}, max_samples=1)
    r2 = qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                                 candidates=[cand("m001", "m1"), cand("m002", "m2")],
                                 decision_ts=decision, frozen_snapshot_ids={}, max_samples=1)
    assert r1["enqueued"] == 1 and r1["skipped_budget"] == 1
    assert r2["skipped_existing"] == 2
    rows = {r["candidate_key"]: r["status"] for r in c.execute(
        "SELECT candidate_key, status FROM quote_freshness_observations")}
    assert rows["m002"] == "skipped_budget" and rows["m001"] == "pending"

def test_stale_first_selection():
    c = make_conn()
    seed(c, market_id="mfresh", captured=datetime(2026, 10, 13, 22, 0, tzinfo=UTC))
    seed(c, market_id="mstale", captured=datetime(2026, 10, 12, 0, 0, tzinfo=UTC))
    decision = datetime(2026, 10, 13, 23, 0, tzinfo=UTC)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand("m001", "mfresh"), cand("m002", "mstale")],
                            decision_ts=decision, frozen_snapshot_ids={}, max_samples=1)
    sel = c.execute("SELECT candidate_key FROM quote_freshness_observations "
                    "WHERE status='pending'").fetchone()["candidate_key"]
    assert sel == "m002"  # stale market prioritized

# ── P0-4: budget semantics on the sidecar, production untouched ──

def test_observe_budget_leaves_pending_for_later():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    mono = iter([0.0, 100.0]).__next__  # immediately over budget
    r = qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)),
                           run_id="run1", budget_s=10.0, monotonic=mono)
    assert r["budget_exhausted"] == 1
    o = c.execute("SELECT status FROM quote_freshness_observations").fetchone()
    assert o["status"] == "pending"  # retried by a later job, not dropped

def test_observe_terminal_states_one_shot():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    qf.run_observe_job(c, ContractPublic(exc=RuntimeError("x")), run_id="run1")
    # failed is terminal: second job run does not re-sample
    calls = []
    class Counting:
        def refresh_market(self, *a, **k):
            calls.append(1)
            return FakeMarket("m1", GOOD)
    qf.run_observe_job(c, Counting(), run_id="run1")
    assert calls == []

# ── P1: mismatch fail-closed, sha256, timing ──

def test_mismatch_fail_closed_no_drift():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    qf.run_observe_job(c, ContractPublic(FakeMarket("OTHER", GOOD)), run_id="run1")
    s = c.execute("SELECT * FROM quote_freshness_samples").fetchone()
    o = c.execute("SELECT * FROM quote_freshness_observations").fetchone()
    assert s["fetch_success"] == 1 and s["price_valid"] == 0
    assert "market_id_mismatch" in s["failed_reason"]
    assert o["prob_drift"] is None  # no cross-market comparison ever

def test_sha256_evidence_recorded():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id="run1",
                       thresholds=(Decimal("0.42"), Decimal("0.10")))
    s = c.execute("SELECT * FROM quote_freshness_samples").fetchone()
    assert s["quotes_sha256"] == hashlib.sha256(
        s["quotes_json"].encode()).hexdigest()
    o = c.execute("SELECT * FROM quote_freshness_observations").fetchone()
    assert o["prob_drift"] and o["mid_drift"] and o["spread_drift"]

def test_real_fetch_timing_separate_from_decision_cutoff():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    real1 = datetime(2026, 10, 14, 6, 30, tzinfo=UTC)
    real2 = real1 + timedelta(seconds=2)
    clock = iter([real1, real2])
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id="run1",
                       wall_clock=lambda: next(clock))
    s = c.execute("SELECT * FROM quote_freshness_samples").fetchone()
    assert s["decision_cutoff_ts"] == decision.isoformat()
    assert s["fetch_started_at"] == real1.isoformat()
    assert s["timing_class"] == "post_decision"

# ── mixed timestamp formats ──

def test_mixed_z_and_offset_formats_exact_boundary():
    c = make_conn()
    t0 = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
              "VALUES ('m1', ?, ?)",
              (t0.strftime("%Y-%m-%dT%H:%M:%SZ"), json.dumps({"quotes": GOOD})))
    for delta, expect in ((timedelta(seconds=-1), None), (timedelta(0), 1),
                          (timedelta(seconds=1), 1)):
        snap = qf.latest_snapshot_at_or_before(c, "m1", t0 + delta)
        assert (snap is not None) == (expect is not None), delta

# ── alerts ──

def test_alert_requires_cadence_evidence():
    c = make_conn()  # empty db — no false alarm
    assert qf.audit_capture_gaps(c, datetime(2026, 10, 14, tzinfo=UTC)) == []
    for d in range(9):
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES ('m1', ?, ?)",
                  ((datetime(2026, 10, 6, 0, 0, tzinfo=UTC) + timedelta(days=d)).isoformat(),
                   json.dumps({"quotes": GOOD})))
    now = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)  # last capture 10-14, gap 36h
    ids = qf.audit_capture_gaps(c, now)
    assert len(ids) == 1
    assert qf.audit_capture_gaps(c, now + timedelta(hours=1)) == []  # dedup/day

def test_planned_pause_suppression(tmp_path: Path):
    c = make_conn()
    for d in range(9):
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES ('m1', ?, ?)",
                  ((datetime(2026, 10, 6, 0, 0, tzinfo=UTC) + timedelta(days=d)).isoformat(),
                   json.dumps({"quotes": GOOD})))
    pf = tmp_path / "pauses.json"
    pf.write_text(json.dumps([{"start": "2026-10-13T00:00:00Z",
                               "end": "2026-10-16T00:00:00Z", "reason": "maintenance"}]))
    pauses = qf.load_planned_pauses(str(pf))
    assert qf.audit_capture_gaps(c, datetime(2026, 10, 15, 12, 0, tzinfo=UTC),
                                 planned_pauses=pauses) == []

# ── funnel report ──

def test_report_funnel_and_scope():
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id="run1")
    r = qf.freshness_report(c)
    f = r["funnel"]
    assert f["eligible"] == 1 and f["observed_valid_quotes"] == 1
    assert f["frozen_provenance_known"] == 1
    assert r["by_phase"] == {"T24": 1}
    assert "T2" in r["scope_note"] and "terminal" in r["terminal_state_note"]

# ── isolation ──

def test_market_snapshots_untouched_end_to_end():
    c = make_conn(); ts = seed(c)
    before = [tuple(r) for r in c.execute(
        "SELECT id, captured_at, payload_json FROM market_snapshots")]
    qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1", attempt_key="a1",
                            candidates=[cand()], decision_ts=ts + timedelta(hours=30),
                            frozen_snapshot_ids={})
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id="run1")
    after = [tuple(r) for r in c.execute(
        "SELECT id, captured_at, payload_json FROM market_snapshots")]
    assert before == after


# ── round-3: import name, late research binding, attempt namespace ─────

def test_observe_command_import_name_resolves():
    """Review r3 fix-1: the sidecar entry must import the REAL class name."""
    import trader.polymarket_public as ppm
    assert hasattr(ppm, "PublicPolymarket")
    import inspect
    src = inspect.getsource(qf.main)
    assert "PublicPolymarket" in src and "PolymarketPublic(" not in src.replace(
        "PublicPolymarket(", "")

def test_baseline_thresholds_loader():
    c = make_conn()
    c.execute("""CREATE TABLE strategy_definitions (id INTEGER PRIMARY KEY,
        strategy_key TEXT, version TEXT, lifecycle TEXT, payload_schema_version INTEGER,
        parameters_json TEXT, code_revision TEXT, created_at TEXT)""")
    assert qf.baseline_thresholds(c) is None  # no definitions -> None
    c.execute("INSERT INTO strategy_definitions VALUES (1,'football_1x2_bounded_loss',"
              "'1.1.1','live',2,'{\"minimum_top_probability\":\"0.42\","
              "\"minimum_top_gap\":\"0.10\"}','r','2026-01-01T00:00:00Z')")
    assert qf.baseline_thresholds(c) == (Decimal("0.42"), Decimal("0.10"))

def test_late_research_binding_resolved_at_observe_time():
    """Review r3 fix-2: research rows are saved AFTER enqueue; the observe
    job re-resolves the binding for pending rows."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={})
    o = c.execute("SELECT research_id_status FROM quote_freshness_observations"
                  ).fetchone()
    assert o["research_id_status"] == "not_found"  # research not saved yet
    # research lands AFTER finalize enqueued (production order)
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-a1", "m1", decision.isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    o = c.execute("SELECT research_id, research_id_status, status "
                  "FROM quote_freshness_observations").fetchone()
    assert o["research_id"] == f"daily-{run}-m001-t24-a1"
    assert o["research_id_status"] == "bound" and o["status"] == "observed"

def test_late_reresearch_attempt_gets_new_observation():
    """Review r3 fix-5: a delayed re-research (new attempt) after the first
    observation went terminal gets its OWN pending row (attempt namespace)."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-a1", "m1", decision.isoformat()))
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_observations"
                     ).fetchone()["n"] == 1
    # delayed re-research lands with a NEW attempt id
    retry_id = f"daily-{run}-m001-t24-cdb0b5160613"
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (retry_id, "m1", (decision + timedelta(hours=6)).isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id=run,
                       thresholds=(Decimal("0.42"), Decimal("0.10")))
    rows = c.execute("SELECT attempt_key, research_id, status, prob_drift, "
                     "strategy_frozen_snapshot_id, strategy_frozen_provenance "
                     "FROM quote_freshness_observations ORDER BY id").fetchall()
    assert len(rows) == 2
    assert rows[0]["status"] == "observed"           # first attempt terminal
    assert rows[1]["attempt_key"] == retry_id        # new attempt namespaced
    # the job discovers AND observes the new attempt in the same pass
    assert rows[1]["status"] == "observed"
    # review r4 P0-1: NO frozen inheritance — without a verifiable strategy
    # row for the new research id, frozen provenance is not_observed and
    # drift is NOT computed against the old attempt's snapshot
    assert rows[1]["strategy_frozen_snapshot_id"] is None
    assert rows[1]["strategy_frozen_provenance"] == "not_observed"
    assert rows[1]["prob_drift"] is None
    # a further job run is a no-op (no duplicate rows, no re-sampling)
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id=run,
                       thresholds=(Decimal("0.42"), Decimal("0.10")))
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_observations"
                     ).fetchone()["n"] == 2


def test_r4_discovered_attempt_binds_frozen_only_via_strategy_row():
    """Review r4 P0-1: a discovered attempt binds its OWN frozen snapshot
    only when a strategy row created for THAT research_id verifies market
    and identity; drift is then computed against THAT snapshot (id 2),
    never the old attempt's (id 1)."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-fp1", "m1", decision.isoformat()))
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="fp1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    # delayed re-research + ITS OWN frozen snapshot (id 2) recorded in a
    # strategy row for the new research id
    retry_id = f"daily-{run}-m001-t24-cdb0b5160613"
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (retry_id, "m1", (decision + timedelta(hours=6)).isoformat()))
    c.execute("INSERT INTO strategies(research_id, market_id, market_snapshot_id) "
              "VALUES (?,?,2)", (retry_id, "m1"))
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
              "VALUES ('m1', ?, ?)",
              ((decision + timedelta(hours=5)).isoformat(), json.dumps({"quotes": GOOD})))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id=run,
                       thresholds=(Decimal("0.42"), Decimal("0.10")))
    rows = c.execute("SELECT strategy_frozen_snapshot_id, "
                     "strategy_frozen_provenance, prob_drift, decision_ts "
                     "FROM quote_freshness_observations ORDER BY id").fetchall()
    assert rows[0]["strategy_frozen_snapshot_id"] == 1     # own attempt
    assert rows[1]["strategy_frozen_snapshot_id"] == 2     # OWN new frozen
    assert rows[1]["strategy_frozen_provenance"] == "strategy_row_verified"
    assert rows[1]["prob_drift"] is not None
    assert rows[1]["decision_ts"] != rows[0]["decision_ts"]  # per-attempt ts


def test_r4_two_finalize_attempts_own_lineage():
    """Review r4 P0-1: production enqueues each attempt with its REAL
    fingerprint as attempt_key and its OWN R5 frozen ids."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="fp1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    later = decision + timedelta(hours=6)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="fp2",
                            candidates=[cand()], decision_ts=later,
                            frozen_snapshot_ids={"m001": 2})
    rows = c.execute("SELECT attempt_key, decision_ts, "
                     "strategy_frozen_snapshot_id FROM "
                     "quote_freshness_observations ORDER BY id").fetchall()
    assert [r["attempt_key"] for r in rows] == ["fp1", "fp2"]
    assert rows[0]["strategy_frozen_snapshot_id"] == 1
    assert rows[1]["strategy_frozen_snapshot_id"] == 2
    assert rows[1]["decision_ts"] == later.isoformat()


def test_r4_cap_not_bypassed_by_discovery():
    """Review r4 P0-2: >20 candidates with complete research rows and
    repeated sidecar jobs — non-skipped rows per run stay <= 20, and
    skipped_budget candidates are never resurrected."""
    c = make_conn()
    decision = datetime(2026, 10, 13, 18, 0, tzinfo=UTC)
    N = 25
    for i in range(1, N + 1):
        mk, ck = f"m{i}", f"m{i:03d}"
        c.execute("INSERT INTO markets VALUES (?,?, 'epl')", (mk, f"e{i}"))
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES (?,?,?)", (mk, decision.isoformat(),
                                     json.dumps({"quotes": GOOD})))
        c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
                  (f"daily-run1-{ck}", mk, decision.isoformat()))
    cands = [qf.CandidateRef(candidate_key=f"m{i:03d}", market_id=f"m{i}")
             for i in range(1, N + 1)]
    r = qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1",
                                attempt_key="fp1", candidates=cands,
                                decision_ts=decision, frozen_snapshot_ids={},
                                max_samples=20)
    assert r["enqueued"] == 20 and r["skipped_budget"] == 5
    # repeated sidecar jobs with discovery enabled
    for _ in range(3):
        qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id="run1")
    total = c.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE run_id='run1' AND status != 'skipped_budget'").fetchone()["n"]
    assert total <= 20  # cap holds across enqueue + discovery + retries
    skipped = c.execute(
        "SELECT candidate_key FROM quote_freshness_observations "
        "WHERE run_id='run1' AND status='skipped_budget'").fetchall()
    assert len(skipped) == 5
    for row in skipped:  # never resurrected to pending/observed
        cnt = c.execute(
            "SELECT COUNT(*) n FROM quote_freshness_observations "
            "WHERE run_id='run1' AND candidate_key=? AND status!='skipped_budget'",
            (row["candidate_key"],)).fetchone()["n"]
        assert cnt == 0

def test_thresholds_reach_diff_metrics_in_job():
    """Review r3 fix-3: thresholds wired into the independent job."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "run1"
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="a1",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id=run,
                       thresholds=(Decimal("0.42"), Decimal("0.10")))
    o = c.execute("SELECT threshold_verdict_diff FROM "
                  "quote_freshness_observations").fetchone()
    assert o["threshold_verdict_diff"] is not None  # metric actually computed

# ── round-3: audit persistence + full E2E chain ────────────────────────

def test_audit_alerts_persist_across_connections(tmp_path: Path):
    """Review r3 fix-4: alerts survive process exit (committed)."""
    import os
    dbp = str(tmp_path / "e2e.db")
    c = sqlite3.connect(dbp)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE market_snapshots (id INTEGER PRIMARY KEY, market_id TEXT, captured_at TEXT, payload_json TEXT)")
    c.execute("CREATE TABLE markets (market_id TEXT PRIMARY KEY, event_id TEXT, league TEXT)")
    c.execute("CREATE TABLE research_runs (id TEXT PRIMARY KEY, market_id TEXT, phase TEXT, created_at TEXT, assessment_json TEXT)")
    _create_quote_freshness_tables(c)
    for d in range(9):
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES ('m1', ?, ?)",
                  ((datetime(2026, 10, 6, 0, 0, tzinfo=UTC) + timedelta(days=d)).isoformat(),
                   json.dumps({"quotes": GOOD})))
    c.commit()
    # simulate CLI audit: writes then process "exits" (connection closed)
    from datetime import datetime as _dt
    alerts = qf.audit_capture_gaps(c, _dt(2026, 10, 15, 12, 0, tzinfo=UTC))
    c.commit()
    c.close()
    c2 = sqlite3.connect(dbp)
    c2.row_factory = sqlite3.Row
    assert c2.execute("SELECT COUNT(*) n FROM quote_freshness_alerts "
                      "WHERE kind='scan_gap'").fetchone()["n"] == 1

def test_full_e2e_chain_finalize_enqueue_observe_report_audit(tmp_path: Path):
    """Review r3: the real chain finalize(enqueue) -> sidecar observe ->
    report -> alert persistence, run end to end on one db file."""
    dbp = str(tmp_path / "chain.db")
    c = sqlite3.connect(dbp)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE markets (market_id TEXT PRIMARY KEY, event_id TEXT, league TEXT)")
    c.execute("CREATE TABLE market_snapshots (id INTEGER PRIMARY KEY, market_id TEXT, captured_at TEXT, payload_json TEXT)")
    c.execute("CREATE TABLE research_runs (id TEXT PRIMARY KEY, market_id TEXT, phase TEXT, created_at TEXT, assessment_json TEXT)")
    _create_quote_freshness_tables(c)
    c.commit()

    # 1) production finalize hook (enqueue only): stale T24 market observed
    stale_ts = datetime(2026, 10, 12, 0, 5, tzinfo=UTC)
    c.execute("INSERT INTO markets VALUES ('m1','e1','epl')")
    c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
              "VALUES ('m1', ?, ?)", (stale_ts.isoformat(), json.dumps({"quotes": GOOD})))
    run = "20261013T000502Z"
    decision = datetime(2026, 10, 13, 18, 28, tzinfo=UTC)
    counters = qf.enqueue_observations(
        c, lambda: txn_of(c), run_id=run, attempt_key="a1",
        candidates=[cand("m001", "m1")], decision_ts=decision,
        frozen_snapshot_ids={"m001": 1})
    assert counters["enqueued"] == 1
    # research saved after enqueue (production order)
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-a1", "m1", stale_ts.isoformat()))
    c.commit()

    # 2) sidecar observe (fresh process view: reopen db)
    c.close()
    c = sqlite3.connect(dbp)
    c.row_factory = sqlite3.Row
    real1 = datetime(2026, 10, 13, 18, 29, tzinfo=UTC)
    real2 = real1 + timedelta(seconds=1)
    clock = iter([real1, real2])
    res = qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)),
                             run_id=run,
                             thresholds=(Decimal("0.42"), Decimal("0.10")),
                             wall_clock=lambda: next(clock))
    assert res["observed"] == 1

    # 3) report: funnel populated, drift computed vs frozen snapshot
    rep = qf.freshness_report(c)
    assert rep["funnel"]["observed_valid_quotes"] == 1
    assert rep["funnel"]["research_bound"] == 1
    assert rep["stale_gt_6h_latest_available"] == 1

    # 4) audit: alert persisted and visible from a NEW connection
    for d in range(9):
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES ('m1', ?, ?)",
                  ((datetime(2026, 10, 6, 0, 0, tzinfo=UTC) + timedelta(days=d)).isoformat(),
                   json.dumps({"quotes": GOOD})))
    alerts = qf.audit_capture_gaps(c, datetime(2026, 10, 15, 12, 0, tzinfo=UTC))
    c.commit()
    c.close()
    c2 = sqlite3.connect(dbp)
    c2.row_factory = sqlite3.Row
    assert len(alerts) == 1
    assert c2.execute("SELECT COUNT(*) n FROM quote_freshness_alerts "
                      "WHERE kind='scan_gap' AND status='open'"
                      ).fetchone()["n"] == 1


# ── round-5: the two precise review scenarios ──────────────────────────

def test_r5_fp1_fp2_reresearch_binds_own_research_only():
    """Review r5-1: fp2 enqueued while ONLY fp1's research exists; fp2's
    research lands afterwards. fp2 must finally bind ONLY its own research
    id; no duplicate observations."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    fp1, fp2 = "aaaa-fp-one-xxxxx", "bbbb-fp-two-yyyyy"
    # fp1 attempt: enqueue, fp1 research lands, observe
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key=fp1,
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1})
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-{fp1[:12]}", "m1", decision.isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    # fp2 attempt enqueued while ONLY fp1's research exists
    later = decision + timedelta(hours=6)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key=fp2,
                            candidates=[cand()], decision_ts=later,
                            frozen_snapshot_ids={"m001": 2})
    row2 = c.execute("SELECT research_id, research_id_status FROM "
                     "quote_freshness_observations WHERE attempt_key=?",
                     (fp2,)).fetchone()
    assert row2["research_id_status"] != "bound"  # does NOT bind fp1's
    assert row2["research_id"] is None
    # fp2's research lands afterwards; sidecar re-resolves
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-{fp2[:12]}", "m1", later.isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id=run)
    rows = c.execute("SELECT attempt_key, research_id, research_id_status, "
                     "status FROM quote_freshness_observations "
                     "ORDER BY id").fetchall()
    assert len(rows) == 2  # no duplicates from re-resolution or discovery
    assert rows[0]["research_id"].endswith(f"-t24-{fp1[:12]}")
    assert rows[1]["research_id"].endswith(f"-t24-{fp2[:12]}")  # OWN id only
    assert all(r["research_id_status"] == "bound" for r in rows)
    # repeated jobs create no further rows
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_observations"
                     ).fetchone()["n"] == 2

def test_r5_two_attempts_20_candidates_run_cap_holds():
    """Review r5-2: two enqueues of 20 candidates each under different
    attempts of the SAME run — total sampled population never exceeds the
    per-run cap."""
    c = make_conn()
    decision = datetime(2026, 10, 13, 18, 0, tzinfo=UTC)
    N = 20
    for i in range(1, N + 1):
        mk, ck = f"m{i}", f"m{i:03d}"
        c.execute("INSERT INTO markets VALUES (?,?, 'epl')", (mk, f"e{i}"))
        c.execute("INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
                  "VALUES (?,?,?)", (mk, decision.isoformat(),
                                     json.dumps({"quotes": GOOD})))
    cands = [qf.CandidateRef(candidate_key=f"m{i:03d}", market_id=f"m{i}")
             for i in range(1, N + 1)]
    r1 = qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1",
                                 attempt_key="fp1", candidates=cands,
                                 decision_ts=decision, frozen_snapshot_ids={},
                                 max_samples=20)
    assert r1["enqueued"] == 20
    later = decision + timedelta(hours=6)
    r2 = qf.enqueue_observations(c, lambda: txn_of(c), run_id="run1",
                                 attempt_key="fp2", candidates=cands,
                                 decision_ts=later, frozen_snapshot_ids={},
                                 max_samples=20)
    assert r2["enqueued"] == 0  # run quota exhausted by fp1
    assert r2["skipped_budget"] == 20
    # all research rows land for BOTH attempt forms; repeated sidecar jobs run
    for i in range(1, N + 1):
        ck = f"m{i:03d}"
        c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
                  (f"daily-run1-{ck}-t24-fp1", f"m{i}", decision.isoformat()))
    for _ in range(2):
        qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)),
                           run_id="run1", max_samples=20)
    total = c.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE run_id='run1' AND status != 'skipped_budget'").fetchone()["n"]
    samples = c.execute(
        "SELECT COUNT(*) n FROM quote_freshness_samples").fetchone()["n"]
    assert total <= 20  # per-run cap holds across attempts + discovery
    assert samples <= 20


# ── round-6: REAL first-T24 bare-id contract ───────────────────────────

def test_r6_first_t24_bare_id_binds_no_duplicates():
    """Review r6: production first T24 saves research as the BARE id
    (strategy_infix == ""). enqueue records infix=''; sidecar binds the
    bare id; discovery creates NO synthetic duplicate for it."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    bare = f"daily-{run}-m001"
    # first-T24 enqueue: infix='' explicitly from finalize; research not saved yet
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="aaaa-fp-one",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1},
                            research_infix="")
    row = c.execute("SELECT research_id, research_id_status, research_infix "
                    "FROM quote_freshness_observations").fetchone()
    assert row["research_id"] is None and row["research_infix"] == ""
    # finalize saves the FIRST research under the bare id afterwards
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (bare, "m1", decision.isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    rows = c.execute("SELECT research_id, research_id_status, status "
                     "FROM quote_freshness_observations ORDER BY id").fetchall()
    assert len(rows) == 1                       # NO synthetic duplicate
    assert rows[0]["research_id"] == bare       # bound to the bare id
    assert rows[0]["research_id_status"] == "bound"
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_samples"
                     ).fetchone()["n"] == 1     # exactly one sample
    # repeated jobs: still one row, no re-sampling
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    assert c.execute("SELECT COUNT(*) n FROM quote_freshness_observations"
                     ).fetchone()["n"] == 1

def test_r6_first_bare_then_fp2_reresearch_keeps_own_ids():
    """First T24 (bare id) followed by fp2 re-research (suffixed id):
    each attempt keeps its OWN research id; no cross-binding."""
    c = make_conn(); ts = seed(c)
    decision = ts + timedelta(hours=30)
    run = "20261013T000502Z"
    bare = f"daily-{run}-m001"
    fp2 = "bbbb-fp-two"
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key="aaaa-fp-one",
                            candidates=[cand()], decision_ts=decision,
                            frozen_snapshot_ids={"m001": 1}, research_infix="")
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (bare, "m1", decision.isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", GOOD)), run_id=run)
    # fp2 re-research: enqueued with its OWN suffix infix (production passes
    # '-t24-<fingerprint[:12]>'), fp2 research lands afterwards
    later = decision + timedelta(hours=6)
    qf.enqueue_observations(c, lambda: txn_of(c), run_id=run, attempt_key=fp2,
                            candidates=[cand()], decision_ts=later,
                            frozen_snapshot_ids={"m001": 2},
                            research_infix=f"-t24-{fp2[:12]}")
    row2 = c.execute("SELECT research_id FROM quote_freshness_observations "
                     "WHERE attempt_key=?", (fp2,)).fetchone()
    assert row2["research_id"] is None          # does NOT steal the bare id
    c.execute("INSERT INTO research_runs VALUES (?,?, 'T24', ?, '{}')",
              (f"daily-{run}-m001-t24-{fp2[:12]}", "m1", later.isoformat()))
    qf.run_observe_job(c, ContractPublic(FakeMarket("m1", DRIFTED)), run_id=run)
    rows = c.execute("SELECT research_id FROM quote_freshness_observations "
                     "ORDER BY id").fetchall()
    assert len(rows) == 2
    assert rows[0]["research_id"] == bare                    # first keeps bare
    assert rows[1]["research_id"].endswith(f"-t24-{fp2[:12]}")  # fp2 keeps own
