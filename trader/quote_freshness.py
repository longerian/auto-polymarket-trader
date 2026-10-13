# -*- coding: utf-8 -*-
"""Quote-freshness sidecar (Issue #394 PR-Q1) — OBSERVATION ONLY.

Bypass on-demand quote sampling + capture-gap alerting. This module NEVER:
- writes to production ``market_snapshots``
- alters frozen decision contexts (R5 snapshot freeze is untouched)
- filters or changes trading decisions (option C explicitly not approved)

All entry points are fail-open: observation failures must never block the
trading path.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Protocol

UTC = timezone.utc
NEED_OUTCOMES = {"home", "draw", "away"}
MAX_SAMPLES_PER_RUN = 20  # rate-limit guard per finalize call


class MarketClient(Protocol):
    def refresh_market(
        self, market_id: str, *, event_id: str | None = None,
        league: str | None = None) -> Any: ...


# ── strict quote validation (mirrors PR #393 caliber) ──────────────────

def validate_quotes(quotes: list[dict] | None) -> tuple[dict | None, list[str]]:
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
    return {o: v / tot for o, v in mids.items()}, []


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
            "outcome": getattr(q, "outcome", None) or q.get("outcome"),
            "best_bid": str(getattr(q, "best_bid", None)),
            "best_ask": str(getattr(q, "best_ask", None)),
            "no_bid": str(getattr(q, "no_bid", "")),
            "no_ask": str(getattr(q, "no_ask", "")),
            "tick_size": str(getattr(q, "tick_size", "")),
        })
    return out


# ── bypass sampling ────────────────────────────────────────────────────

def sample_market_quote(
    conn: sqlite3.Connection,
    public: MarketClient,
    market_id: str,
    now: datetime,
) -> int | None:
    """On-demand fetch via public.refresh_market; isolated write to
    quote_freshness_samples. Fail-open: returns sample id or None."""
    fetch_status = "ok"
    failed_reason: str | None = None
    quotes_json: str | None = None
    quotes_hash: str | None = None
    try:
        row = conn.execute(
            "SELECT event_id, league FROM markets WHERE market_id=?",
            (market_id,)).fetchone()
        event_id = row["event_id"] if row else None
        league = row["league"] if row else None
        market = public.refresh_market(market_id, event_id=event_id, league=league)
        quotes = _quotes_from_market(market)
        quotes_json = json.dumps(quotes, ensure_ascii=False)
        quotes_hash = hashlib.sha256(quotes_json.encode()).hexdigest()
    except Exception as exc:  # noqa: BLE001 — fail-open observation
        fetch_status = "failed"
        failed_reason = f"{type(exc).__name__}: {exc}"[:500]
    cur = conn.execute(
        """INSERT INTO quote_freshness_samples
           (market_id, fetched_at, fetch_status, failed_reason,
            quotes_json, quotes_sha256)
           VALUES (?,?,?,?,?,?)""",
        (market_id, now.isoformat(), fetch_status, failed_reason,
         quotes_json, quotes_hash),
    )
    return int(cur.lastrowid) if cur.lastrowid else None


# ── decision-context observation ───────────────────────────────────────

def observe_decision_freshness(
    conn: sqlite3.Connection,
    public: MarketClient | None,
    *,
    market_id: str,
    phase: str,
    decision_ts: datetime,
    kickoff: datetime | None = None,
    thresholds: tuple[Decimal, Decimal] | None = None,
) -> int | None:
    """Record research-input snapshot vs bypass sample drift. Idempotent per
    (market_id, phase, decision_ts). Never touches market_snapshots."""
    ts = decision_ts.astimezone(UTC).isoformat()
    dup = conn.execute(
        "SELECT id FROM quote_freshness_observations "
        "WHERE market_id=? AND phase=? AND decision_ts=?",
        (market_id, phase, ts)).fetchone()
    if dup:
        return None
    snap = conn.execute(
        "SELECT id, captured_at FROM market_snapshots "
        "WHERE market_id=? AND captured_at<=? ORDER BY captured_at DESC LIMIT 1",
        (market_id, ts)).fetchone()
    research_row = conn.execute(
        "SELECT created_at FROM research_runs "
        "WHERE market_id=? AND phase=? AND created_at<=? "
        "ORDER BY created_at DESC LIMIT 1",
        (market_id, phase, ts)).fetchone()
    research_created_at = research_row["created_at"] if research_row else None
    if snap is None:
        age_h = None
        snap_id = snap_captured = None
    else:
        snap_id, snap_captured = snap["id"], snap["captured_at"]
        age_h = round((decision_ts - datetime.fromisoformat(
            snap_captured.replace("Z", "+00:00"))).total_seconds() / 3600, 2)
    sample_id: int | None = None
    fetch_status = "skipped"
    failed_reason: str | None = None
    leader_flip = None
    max_drift = None
    verdict_diff = None
    if public is not None:
        sample_id = sample_market_quote(conn, public, market_id, decision_ts)
        srow = conn.execute(
            "SELECT fetch_status, failed_reason, quotes_json "
            "FROM quote_freshness_samples WHERE id=?", (sample_id,)).fetchone()
        fetch_status = srow["fetch_status"]
        failed_reason = srow["failed_reason"]
        if fetch_status == "ok" and snap is not None:
            old = conn.execute(
                "SELECT payload_json FROM market_snapshots WHERE id=?",
                (snap_id,)).fetchone()
            try:
                old_q = json.loads(old["payload_json"]).get("quotes") or []
                new_q = json.loads(srow["quotes_json"])
                p_old, v_old = validate_quotes(old_q)
                p_new, v_new = validate_quotes(new_q)
                if p_old and p_new:
                    l_old = _leader(p_old)
                    l_new = _leader(p_new)
                    leader_flip = l_old[0] != l_new[0]
                    max_drift = str(round(
                        max(abs(p_new[o] - p_old[o]) for o in NEED_OUTCOMES), 6))
                    if thresholds is not None:
                        mt, mg = thresholds
                        j_old = l_old[1] >= mt and l_old[2] >= mg
                        j_new = l_new[1] >= mt and l_new[2] >= mg
                        verdict_diff = j_old != j_new
                elif v_old or v_new:
                    failed_reason = failed_reason or (
                        "invalid_quotes:" + ";".join(v_old + v_new))
            except Exception as exc:  # noqa: BLE001
                failed_reason = f"compare_failed: {exc}"[:500]
    cur = conn.execute(
        """INSERT INTO quote_freshness_observations
           (market_id, phase, decision_ts, research_created_at,
            research_snapshot_id, research_snapshot_captured_at, age_h,
            kickoff, sample_id, fetch_status, failed_reason,
            leader_flip, max_price_drift, threshold_verdict_diff)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (market_id, phase, ts, research_created_at, snap_id, snap_captured,
         age_h, kickoff.isoformat() if kickoff else None, sample_id,
         fetch_status, failed_reason, leader_flip, max_drift, verdict_diff),
    )
    return int(cur.lastrowid) if cur.lastrowid else None


def observe_finalize_batch(
    conn: sqlite3.Connection,
    public: MarketClient | None,
    *,
    candidates: list[dict],
    decision_ts: datetime,
    thresholds: tuple[Decimal, Decimal] | None = None,
) -> int:
    """Fail-open batch hook for finalize: observe up to MAX_SAMPLES_PER_RUN
    candidates (rate-limit guard). Returns count of observations written."""
    n = 0
    for c in candidates[:MAX_SAMPLES_PER_RUN]:
        try:
            kickoff = c.get("kickoff")
            if isinstance(kickoff, str):
                kickoff = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
            rid = observe_decision_freshness(
                conn, public,
                market_id=c["market_id"], phase=c.get("phase", "T24"),
                decision_ts=decision_ts,
                kickoff=kickoff, thresholds=thresholds)
            if rid:
                n += 1
        except Exception:  # noqa: BLE001 — observation never blocks finalize
            continue
    return n


# ── D: capture-gap alerts (expected vs actual, planned-pause aware) ─────

@dataclass(frozen=True)
class PlannedPause:
    start: datetime
    end: datetime

def audit_capture_gaps(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    expected_daily_scan: bool = True,
    planned_pauses: tuple[PlannedPause, ...] = (),
    max_scan_age_hours: float = 30.0,
) -> list[int]:
    """Detect missing captures vs expectation. Quiet periods with no
    scheduled task are NOT anomalies (planned pauses suppress alerts);
    alerts dedup by kind+day. Returns new alert row ids."""
    alerts: list[int] = []
    if expected_daily_scan:
        last = conn.execute(
            "SELECT MAX(captured_at) t FROM market_snapshots").fetchone()["t"]
        if last is not None:
            last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
            gap_h = (now - last_dt).total_seconds() / 3600
            paused = any(p.start <= now <= p.end for p in planned_pauses)
            if gap_h > max_scan_age_hours and not paused:
                day = now.astimezone(UTC).strftime("%Y-%m-%d")
                dup = conn.execute(
                    "SELECT id FROM quote_freshness_alerts WHERE kind=? AND detail LIKE ?",
                    ("scan_gap", f"%{day}%")).fetchone()
                if not dup:
                    cur = conn.execute(
                        "INSERT INTO quote_freshness_alerts(kind, raised_at, detail) "
                        "VALUES (?,?,?)",
                        ("scan_gap", now.isoformat(),
                         f"no snapshot capture for {round(gap_h,1)}h "
                         f"(>{max_scan_age_hours}h) as of {day}; "
                         "not in planned pause"),
                    )
                    if cur.lastrowid:
                        alerts.append(int(cur.lastrowid))
    # consecutive API failure aggregation (denoised)
    recent = conn.execute(
        "SELECT fetch_status FROM quote_freshness_samples "
        "ORDER BY id DESC LIMIT 5").fetchall()
    if len(recent) >= 3 and all(r["fetch_status"] == "failed" for r in recent):
        dup = conn.execute(
            "SELECT id FROM quote_freshness_alerts WHERE kind='api_failures' "
            "AND status='open'").fetchone()
        if not dup:
            cur = conn.execute(
                "INSERT INTO quote_freshness_alerts(kind, raised_at, detail) "
                "VALUES (?,?,?)",
                ("api_failures", now.isoformat(),
                 f"{len(recent)} consecutive bypass-sample API failures"),
            )
            if cur.lastrowid:
                alerts.append(int(cur.lastrowid))
    return alerts


# ── metrics report (no post-hoc results, no backfill) ──────────────────

def freshness_report(conn: sqlite3.Connection) -> dict[str, Any]:
    total = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations").fetchone()["n"]
    if not total:
        return {"observations": 0}
    stale = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations WHERE age_h>6").fetchone()["n"]
    flips = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE leader_flip=1").fetchone()["n"]
    vdiff = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE threshold_verdict_diff=1").fetchone()["n"]
    ok = conn.execute(
        "SELECT COUNT(*) n, AVG(age_h) avg_age FROM quote_freshness_observations "
        "WHERE fetch_status='ok'").fetchone()
    return {
        "observations": total,
        "stale_gt_6h": stale, "stale_rate": round(stale / total, 4),
        "leader_flips": flips,
        "threshold_verdict_diffs": vdiff,
        "samples_ok": ok["n"],
        "avg_research_snapshot_age_h": round(ok["avg_age"], 2) if ok["avg_age"] is not None else None,
    }
