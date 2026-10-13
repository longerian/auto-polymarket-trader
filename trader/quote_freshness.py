# -*- coding: utf-8 -*-
"""Quote-freshness sidecar (Issue #394 PR-Q1, rework per review) — OBSERVATION ONLY.

Guarantees (review P0-A/B/C/D):
- NO network I/O inside any SQLite write transaction: samples are fetched
  OUTSIDE transactions under a wall-clock budget, then persisted in one SHORT
  transaction.
- Real fetch timing: ``decision_cutoff_ts`` (frozen R9 decision time) is kept
  SEPARATE from ``fetch_started_at`` / ``fetch_completed_at`` (wall clock at
  fetch); timing class labels the sample as ``post_decision`` etc. Bypass
  samples are drift evidence only, NEVER "tradable PIT quotes".
- Lineage binding: records run_id / candidate_key / phase / research_id; the
  strategy-frozen snapshot id (R5, when available) and the research-consumed
  snapshot are bound only from provable sources — otherwise ``not_observed``
  (never inferred from "latest snapshot" queries).
- Q1 scope: T24 only (T2 integration explicitly out of scope; no claims).
- Alerts have a runnable entry point: ``python -m trader.quote_freshness
  audit --db ...`` (cron/scheduler wiring is deployment config; pauses come
  from a JSON authority file).

Never: writes to market_snapshots, mutation of frozen contexts, decision
changes, trades.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterator, Protocol

UTC = timezone.utc
NEED_OUTCOMES = {"home", "draw", "away"}
DEFAULT_MAX_SAMPLES = 20
DEFAULT_BUDGET_S = 10.0
STALE_PRIORITY_H = 6.0


def now_utc() -> datetime:
    return datetime.now(UTC)


def parse_ts(s: str) -> datetime:
    """Parse ISO strings in either Z or +00:00 suffix form (review P1-3)."""
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class MarketClient(Protocol):
    def refresh_market(
        self, market_id: str, *, event_id: str | None = None,
        league: str | None = None) -> Any: ...


# ── strict quote validation ────────────────────────────────────────────

@dataclass(frozen=True)
class ValidatedQuotes:
    probs: dict[str, Decimal]
    mids: dict[str, Decimal]
    spreads: dict[str, Decimal]


def validate_quotes(quotes: list[dict] | None) -> tuple[ValidatedQuotes | None, list[str]]:
    seen: dict[str, tuple[Decimal, Decimal]] = {}
    viol: list[str] = []
    for q in quotes or []:
        o = q.get("outcome")
        if o in seen:
            viol.append(f"{o}:duplicate_outcome")
        try:
            bid = Decimal(str(q.get("best_bid")))
            ask = Decimal(str(q.get("best_ask")))
        except (InvalidOperation, TypeError):
            viol.append(f"{o}:unparseable_price")
            continue
        if not bid.is_finite() or not ask.is_finite():
            viol.append(f"{o}:non_finite_price")
            continue
        if bid <= 0:
            viol.append(f"{o}:bid_le_0")
        if ask >= 1:
            viol.append(f"{o}:ask_ge_1")
        if bid >= ask:
            viol.append(f"{o}:bid_ge_ask")
        seen[o] = (bid, ask)
    extra = set(seen) - NEED_OUTCOMES
    if extra:
        viol.append("extra_outcomes:" + ",".join(sorted(extra)))
    missing = NEED_OUTCOMES - set(seen)
    if missing:
        viol.append("missing_outcomes:" + ",".join(sorted(missing)))
    if viol:
        return None, viol
    mids = {o: (b + a) / 2 for o, (b, a) in seen.items()}
    tot = sum(mids.values(), Decimal(0))
    if tot <= 0:
        return None, ["mid_sum_le_0"]
    return ValidatedQuotes(probs={o: v / tot for o, v in mids.items()},
                           mids=mids,
                           spreads={o: a - b for o, (b, a) in seen.items()}), []


def _leader(probs: dict[str, Decimal]) -> tuple[str, Decimal, Decimal]:
    ordered = sorted(probs, key=lambda k: probs[k], reverse=True)
    return ordered[0], probs[ordered[0]], probs[ordered[0]] - probs[ordered[1]]


def _quotes_from_market(market: Any) -> list[dict] | None:
    quotes = getattr(market, "quotes", None)
    if quotes is None:
        return None
    out = []
    for q in quotes:
        out.append({
            "outcome": getattr(q, "outcome", None),
            "best_bid": str(getattr(q, "best_bid", "")),
            "best_ask": str(getattr(q, "best_ask", "")),
        })
    return out


# ── snapshot helpers (datetime-strict comparisons, never TEXT compare) ──

def latest_snapshot_at_or_before(
    read_conn: sqlite3.Connection, market_id: str, ts: datetime
) -> sqlite3.Row | None:
    rows = read_conn.execute(
        "SELECT id, captured_at FROM market_snapshots WHERE market_id=?",
        (market_id,)).fetchall()
    best = None
    for r in rows:
        try:
            ct = parse_ts(r["captured_at"])
        except (ValueError, TypeError):
            continue
        if ct <= ts and (best is None or ct > parse_ts(best["captured_at"])):
            best = r
    return best


def research_id_for_candidate(
    read_conn: sqlite3.Connection, run_id: str, candidate_key: str, phase: str
) -> str | None:
    """Bind the research run created for THIS run/candidate (deterministic id
    prefix); never infer research inputs from market+time alone."""
    prefix = f"{run_id}-{candidate_key}-{phase.lower()}-"
    row = read_conn.execute(
        "SELECT id FROM research_runs WHERE id LIKE ?", (prefix + "%",
    )).fetchone()
    return row["id"] if row else None


# ── observation batch: fetch OUTSIDE transactions, short write after ────

@dataclass
class CandidateRef:
    candidate_key: str
    market_id: str
    kickoff: datetime | None = None


def _timing_class(fetch_at: datetime, decision_ts: datetime) -> str:
    if fetch_at < decision_ts:
        return "pre_decision"
    if fetch_at - decision_ts <= timedelta(seconds=1):
        return "at_decision"
    return "post_decision"


def _diff_metrics(
    frozen_quotes_json: str | None, sample_quotes_json: str | None,
    thresholds: tuple[Decimal, Decimal] | None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"leader_flip": None, "prob_drift": None,
                           "mid_drift": None, "spread_drift": None,
                           "threshold_verdict_diff": None}
    if not frozen_quotes_json or not sample_quotes_json:
        return out
    try:
        fq = json.loads(frozen_quotes_json).get("quotes")
        sq = json.loads(sample_quotes_json)
        v_old, e1 = validate_quotes(fq)
        v_new, e2 = validate_quotes(sq)
        if v_old is None or v_new is None:
            out["compare_invalid_quotes"] = ";".join(e1 + e2)[:300]
            return out
        lo = _leader(v_old.probs)
        ln = _leader(v_new.probs)
        out["leader_flip"] = int(lo[0] != ln[0])
        out["prob_drift"] = str(round(
            max(abs(v_new.probs[o] - v_old.probs[o]) for o in NEED_OUTCOMES), 6))
        out["mid_drift"] = str(round(
            max(abs(v_new.mids[o] - v_old.mids[o]) for o in NEED_OUTCOMES), 6))
        out["spread_drift"] = str(round(
            max(abs(v_new.spreads[o] - v_old.spreads[o]) for o in NEED_OUTCOMES), 6))
        if thresholds is not None:
            mt, mg = thresholds
            j_old = lo[1] >= mt and lo[2] >= mg
            j_new = ln[1] >= mt and ln[2] >= mg
            out["threshold_verdict_diff"] = int(j_old != j_new)
    except Exception as exc:  # noqa: BLE001
        out["compare_failed"] = f"{type(exc).__name__}: {exc}"[:300]
    return out


def observe_finalize_batch(
    read_conn: sqlite3.Connection,
    write_txn: Callable[[], Iterator[sqlite3.Connection]],
    public: MarketClient | None,
    *,
    run_id: str,
    candidates: list[CandidateRef],
    decision_ts: datetime,
    frozen_snapshot_ids: dict[str, int] | None = None,
    thresholds: tuple[Decimal, Decimal] | None = None,
    max_samples: int = DEFAULT_MAX_SAMPLES,
    budget_s: float = DEFAULT_BUDGET_S,
    wall_clock: Callable[[], datetime] = now_utc,
    monotonic: Callable[[], float] | None = None,
) -> dict[str, int]:
    """Phase 1 (NO transaction): selection + fetch under wall-clock budget.
    Phase 2 (SHORT transaction): persist samples/observations/skips.
    Idempotent per (run_id, candidate_key). Returns counters."""
    import time as _time
    mono = monotonic or _time.monotonic
    frozen_snapshot_ids = frozen_snapshot_ids or {}
    counters = {"observed": 0, "failed": 0, "skipped_existing": 0,
                "skipped_budget": 0}

    # idempotency pre-check (read)
    existing = {
        r["candidate_key"] for r in read_conn.execute(
            "SELECT candidate_key FROM quote_freshness_observations WHERE run_id=?",
            (run_id,))}
    todo = [c for c in candidates if c.candidate_key not in existing]
    counters["skipped_existing"] = len(candidates) - len(todo)

    # selection: stale-first priority, deterministic (review P1-1)
    def stale_rank(c: CandidateRef) -> tuple[float, int]:
        snap = latest_snapshot_at_or_before(read_conn, c.market_id, decision_ts)
        age = ((decision_ts - parse_ts(snap["captured_at"])).total_seconds() / 3600
               if snap else 1e9)
        return (-min(age, STALE_PRIORITY_H + 1), 0)  # stale (>=6h) first

    ranked = sorted(todo, key=lambda c: (stale_rank(c), c.candidate_key))
    selected = ranked[:max_samples]
    skip_records: list[dict] = []
    for c in ranked[max_samples:]:
        counters["skipped_budget"] += 1
        skip_records.append({"c": c, "status": "skipped_budget"})

    results: list[dict] = list(skip_records)
    t0 = mono()
    for c in selected:
        if mono() - t0 > budget_s:
            counters["skipped_budget"] += 1
            results.append({"c": c, "status": "skipped_budget"})
            continue
        snap = latest_snapshot_at_or_before(read_conn, c.market_id, decision_ts)
        age_h = (round((decision_ts - parse_ts(snap["captured_at"])).total_seconds() / 3600, 2)
                 if snap else None)
        frozen_id = frozen_snapshot_ids.get(c.candidate_key)
        rid = research_id_for_candidate(read_conn, run_id, c.candidate_key, "T24")
        rec: dict[str, Any] = {
            "c": c, "status": "observed", "sample": None,
            "snap": snap, "age_h": age_h, "research_id": rid,
            "frozen_id": frozen_id,
        }
        if public is not None:
            started = wall_clock()
            fetch_success = False
            price_valid = False
            failed_reason = None
            quotes_json = None
            market_mismatch = None
            try:
                market = public.refresh_market(c.market_id)
                if getattr(market, "market_id", c.market_id) != c.market_id:
                    market_mismatch = str(getattr(market, "market_id", "?"))
                quotes = _quotes_from_market(market)
                quotes_json = json.dumps(quotes, ensure_ascii=False)
                fetch_success = True
                v, viol = validate_quotes(quotes)
                price_valid = v is not None
                if not price_valid:
                    failed_reason = "invalid_quotes:" + ";".join(viol)[:300]
            except Exception as exc:  # noqa: BLE001
                failed_reason = f"{type(exc).__name__}: {exc}"[:500]
            completed = wall_clock()
            rec["sample"] = {
                "market_id": c.market_id,
                "decision_cutoff_ts": decision_ts.isoformat(),
                "fetch_started_at": started.isoformat(),
                "fetch_completed_at": completed.isoformat(),
                "timing_class": _timing_class(completed, decision_ts),
                "fetch_success": int(fetch_success),
                "price_valid": int(price_valid),
                "failed_reason": failed_reason,
                "market_id_mismatch": market_mismatch,
                "quotes_json": quotes_json,
            }
            if not fetch_success:
                rec["status"] = "failed"
                counters["failed"] += 1
            else:
                counters["observed"] += 1
            # diff vs STRATEGY FROZEN snapshot when provable (primary);
            # the "latest snapshot" is recorded as auxiliary only.
            frozen_q = None
            if frozen_id is not None:
                row = read_conn.execute(
                    "SELECT payload_json FROM market_snapshots WHERE id=?",
                    (frozen_id,)).fetchone()
                frozen_q = row["payload_json"] if row else None
            rec["diff_frozen"] = _diff_metrics(frozen_q, quotes_json, thresholds)
        else:
            counters["observed"] += 1
        results.append(rec)

    # Phase 2: SHORT write transaction (no network inside — see review P0-A)
    try:
        with write_txn() as wconn:
            for rec in results:
                c = rec["c"]
                sample_id = None
                if rec.get("sample"):
                    s = rec["sample"]
                    cur = wconn.execute(
                        """INSERT INTO quote_freshness_samples
                           (market_id, decision_cutoff_ts, fetch_started_at,
                            fetch_completed_at, timing_class, fetch_success,
                            price_valid, failed_reason, market_id_mismatch,
                            quotes_json)
                           VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (s["market_id"], s["decision_cutoff_ts"],
                         s["fetch_started_at"], s["fetch_completed_at"],
                         s["timing_class"], s["fetch_success"],
                         s["price_valid"], s["failed_reason"],
                         s["market_id_mismatch"], s["quotes_json"]))
                    sample_id = int(cur.lastrowid) if cur.lastrowid else None
                d = rec.get("diff_frozen") or {}
                snap = rec.get("snap")
                wconn.execute(
                    """INSERT INTO quote_freshness_observations
                       (run_id, candidate_key, market_id, phase, decision_ts,
                        research_id, research_snapshot_id,
                        research_snapshot_provenance,
                        strategy_frozen_snapshot_id,
                        strategy_frozen_provenance,
                        latest_snapshot_id, latest_snapshot_captured_at,
                        latest_snapshot_age_h, kickoff, sample_id, status,
                        fetch_success, price_valid, failed_reason,
                        leader_flip, prob_drift, mid_drift, spread_drift,
                        threshold_verdict_diff)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(run_id, candidate_key) DO NOTHING""",
                    (run_id, c.candidate_key, c.market_id, "T24",
                     decision_ts.isoformat(), rec.get("research_id"),
                     None, "not_observed",
                     rec.get("frozen_id"),
                     "r5_frozen_context" if rec.get("frozen_id") is not None
                     else "not_observed",
                     snap["id"] if snap else None,
                     snap["captured_at"] if snap else None,
                     rec.get("age_h"),
                     c.kickoff.isoformat() if c.kickoff else None,
                     sample_id, rec["status"],
                     int(bool(rec.get("sample", {}) .get("fetch_success"))),
                     int(bool(rec.get("sample", {}).get("price_valid"))),
                     (rec.get("sample") or {}).get("failed_reason"),
                     d.get("leader_flip"), d.get("prob_drift"),
                     d.get("mid_drift"), d.get("spread_drift"),
                     d.get("threshold_verdict_diff")))
    except sqlite3.IntegrityError:
        pass  # concurrent writer already recorded this run — fine
    return counters


# ── D: capture-gap alerts ──────────────────────────────────────────────

@dataclass(frozen=True)
class PlannedPause:
    start: datetime
    end: datetime
    reason: str = ""


def load_planned_pauses(path: str) -> tuple[PlannedPause, ...]:
    """Planned-pause authority: JSON file of {start,end,reason} entries."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return tuple(
        PlannedPause(parse_ts(d["start"]), parse_ts(d["end"]), d.get("reason", ""))
        for d in data)


def audit_capture_gaps(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    expected_daily_scan: bool = False,
    planned_pauses: tuple[PlannedPause, ...] = (),
    max_scan_age_hours: float = 30.0,
    recent_cadence_days: int = 7,
) -> list[int]:
    """Alert only when there is EVIDENCE of expectation: either an explicit
    --expected-scan run, or historical daily cadence in the recent window.
    Empty DB / quiet pre-launch periods are NOT anomalies. Dedup per day."""
    alerts: list[int] = []
    last_row = conn.execute(
        "SELECT MAX(captured_at) t FROM market_snapshots").fetchone()
    if last_row["t"] is None:
        return alerts
    last_dt = parse_ts(last_row["t"])
    gap_h = (now - last_dt).total_seconds() / 3600
    cadence = conn.execute(
        "SELECT COUNT(DISTINCT substr(captured_at,1,10)) n FROM market_snapshots "
        "WHERE captured_at >= ?",
        ((now - timedelta(days=recent_cadence_days)).isoformat(),)).fetchone()["n"]
    expectation_evidence = expected_daily_scan or cadence >= recent_cadence_days - 1
    paused = any(p.start <= now <= p.end for p in planned_pauses)
    if expectation_evidence and gap_h > max_scan_age_hours and not paused:
        day = now.astimezone(UTC).strftime("%Y-%m-%d")
        dup = conn.execute(
            "SELECT id FROM quote_freshness_alerts WHERE kind='scan_gap' "
            "AND substr(raised_at, 1, 10) = ?", (day,)).fetchone()
        if not dup:
            cur = conn.execute(
                "INSERT INTO quote_freshness_alerts(kind, raised_at, detail) "
                "VALUES ('scan_gap', ?, ?)",
                (now.isoformat(),
                 f"no capture for {round(gap_h,1)}h (>{max_scan_age_hours}h) "
                 f"with daily cadence evidence ({cadence}d/"
                 f"{recent_cadence_days}d) as of {day}; not in planned pause"))
            if cur.lastrowid:
                alerts.append(int(cur.lastrowid))
    recent = conn.execute(
        "SELECT fetch_success FROM quote_freshness_samples "
        "ORDER BY id DESC LIMIT 5").fetchall()
    if (len(recent) >= 3 and all(r["fetch_success"] == 0 for r in recent)):
        dup = conn.execute(
            "SELECT id FROM quote_freshness_alerts WHERE kind='api_failures' "
            "AND status='open'").fetchone()
        if not dup:
            cur = conn.execute(
                "INSERT INTO quote_freshness_alerts(kind, raised_at, detail) "
                "VALUES ('api_failures', ?, ?)",
                (now.isoformat(),
                 f"{len(recent)} consecutive bypass-sample API failures"))
            if cur.lastrowid:
                alerts.append(int(cur.lastrowid))
    return alerts


def freshness_report(conn: sqlite3.Connection) -> dict[str, Any]:
    total = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations").fetchone()["n"]
    if not total:
        return {"observations": 0}
    stale = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE latest_snapshot_age_h>6").fetchone()["n"]
    flips = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE leader_flip=1").fetchone()["n"]
    vdiff = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE threshold_verdict_diff=1").fetchone()["n"]
    avg = conn.execute(
        "SELECT AVG(latest_snapshot_age_h) a FROM quote_freshness_observations "
        "WHERE latest_snapshot_age_h IS NOT NULL").fetchone()["a"]
    scope = conn.execute(
        "SELECT phase, COUNT(*) n FROM quote_freshness_observations "
        "GROUP BY phase").fetchall()
    return {
        "observations": total,
        "by_phase": {r["phase"]: r["n"] for r in scope},
        "scope_note": "Q1 covers T24 only; T2 integration is out of scope",
        "stale_gt_6h": stale, "stale_rate": round(stale / total, 4),
        "leader_flips": flips, "threshold_verdict_diffs": vdiff,
        "avg_latest_snapshot_age_h": round(avg, 2) if avg is not None else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quote_freshness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="expected-vs-actual capture audit + alerts")
    a.add_argument("--db", required=True)
    a.add_argument("--expected-scan", action="store_true",
                   help="this run EXPECTED a daily scan (scheduler flag)")
    a.add_argument("--planned-pauses", default=None,
                   help="JSON file [{start,end,reason}] planned-pause authority")
    r = sub.add_parser("report", help="freshness metrics report")
    r.add_argument("--db", required=True)
    args = ap.parse_args(argv)
    conn = sqlite3.connect(f"file:{args.db}?mode=ro" if args.cmd == "report"
                           else args.db, uri=True)
    conn.row_factory = sqlite3.Row
    if args.cmd == "report":
        print(json.dumps(freshness_report(conn), indent=1))
        return 0
    pauses = load_planned_pauses(args.planned_pauses) if args.planned_pauses else ()
    alerts = audit_capture_gaps(conn, now_utc(),
                                expected_daily_scan=args.expected_scan,
                                planned_pauses=pauses)
    print(json.dumps({"new_alerts": alerts,
                      "open_alerts": [dict(r) for r in conn.execute(
                          "SELECT kind, raised_at, detail FROM "
                          "quote_freshness_alerts WHERE status='open'")]},
                     indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
