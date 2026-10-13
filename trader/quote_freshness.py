# -*- coding: utf-8 -*-
"""Quote-freshness sidecar (Issue #394 PR-Q1, round-2 rework) — OBSERVATION ONLY.

Architecture (review P0-4): production finalize performs ZERO network I/O —
it only ENQUEUES observation requests (short write transaction). A separate
sidecar job (``python -m trader.quote_freshness observe --db ...``) performs
the bypass sampling under its own wall-clock budget, so finalize latency and
decision behavior are unchanged.

Lineage (P0-1/P0-2): strategy-frozen snapshot ids come from the R5 frozen
context TUPLES ``(id, captured_at, market)``; research ids are resolved with
the REAL production naming contract ``daily-{run_id}-{candidate_key}[infix]``
with strict market/phase validation — ambiguous or unresolvable lineage is
recorded as such, never guessed.

Bypass fetch (P0-3): reads ``markets.event_id``/``league`` (read-only) BEFORE
the network phase and passes them explicitly to ``refresh_market`` — an
independent process without the in-memory market cache still works; missing
identity is recorded as ``identity_unavailable``.

Evidence (P1): samples keep ``quotes_sha256`` over the canonical stored JSON;
market-id-mismatched quotes are fail-closed to ``price_valid=0`` and excluded
from any drift comparison.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time as _time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterator, Protocol

UTC = timezone.utc
NEED_OUTCOMES = {"home", "draw", "away"}
DEFAULT_MAX_SAMPLES = 20
DEFAULT_BUDGET_S = 30.0
STALE_PRIORITY_H = 6.0


def now_utc() -> datetime:
    return datetime.now(UTC)


def parse_ts(s: str) -> datetime:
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
    return [
        {
            "outcome": getattr(q, "outcome", None),
            "best_bid": str(getattr(q, "best_bid", "")),
            "best_ask": str(getattr(q, "best_ask", "")),
        }
        for q in quotes
    ]


# ── snapshot / lineage helpers ─────────────────────────────────────────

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


def baseline_thresholds(conn: sqlite3.Connection) -> tuple[Decimal, Decimal] | None:
    """Baseline (V1.1.1) min_top/min_gap for verdict-difference metrics."""
    try:
        row = conn.execute(
            "SELECT parameters_json FROM strategy_definitions "
            "WHERE strategy_key='football_1x2_bounded_loss' AND version='1.1.1'"
        ).fetchone()
        if row is None:
            return None
        params = json.loads(row["parameters_json"])
        return (Decimal(params["minimum_top_probability"]),
                Decimal(params["minimum_top_gap"]))
    except Exception:  # noqa: BLE001
        return None


def research_id_for_attempt(
    read_conn: sqlite3.Connection, run_id: str, candidate_key: str,
    market_id: str, attempt_key: str, research_infix: str | None = None,
) -> tuple[str, str | None]:
    """Deterministic binding from the attempt's REAL lineage (review r6):
    the FIRST T24 research is saved as the bare id
    ``daily-{run_id}-{candidate_key}`` (strategy_infix == "") and each
    re-research as ``daily-{run_id}-{candidate_key}-t24-{fingerprint[:12]}``.
    ``research_infix`` comes explicitly from finalize_daily_run — never
    inferred from attempt_key existence or market+time recency.

    Legacy rows (no recorded infix): try the suffixed id, then the bare id
    ONLY for the earliest observation row of the candidate (first attempt);
    later attempts must never steal the first attempt's bare research."""
    def lookup(rid: str) -> bool:
        row = read_conn.execute(
            "SELECT market_id FROM research_runs WHERE id=?", (rid,)).fetchone()
        return row is not None and row["market_id"] == market_id

    base = f"daily-{run_id}-{candidate_key}"
    if research_infix is not None:
        expected = f"{base}{research_infix}"
        return ("bound", expected) if lookup(expected) else ("not_found", None)
    suffixed = f"{base}-t24-{attempt_key[:12]}"
    if lookup(suffixed):
        return "bound", suffixed
    earliest = read_conn.execute(
        "SELECT MIN(id) m FROM quote_freshness_observations "
        "WHERE run_id=? AND candidate_key=?", (run_id, candidate_key)).fetchone()["m"]
    mine = read_conn.execute(
        "SELECT MIN(id) m FROM quote_freshness_observations "
        "WHERE run_id=? AND candidate_key=? AND attempt_key=?",
        (run_id, candidate_key, attempt_key)).fetchone()["m"]
    if earliest is not None and mine is not None and earliest == mine and lookup(base):
        return "bound", base
    return "not_found", None


def research_id_for_candidate(
    read_conn: sqlite3.Connection, run_id: str, candidate_key: str,
    market_id: str, phase: str = "T24",
) -> tuple[str, str | None]:
    """Resolve the research run for THIS run/candidate using the REAL
    production contract ``daily-{run_id}-{candidate_key}{infix}`` where
    infix is '' (first T24) or '-t24-<fingerprint>' (re-research).
    Returns (status, research_id): bound / ambiguous / not_found.
    Never guesses from market+time."""
    prefix = f"daily-{run_id}-{candidate_key}"
    rows = read_conn.execute(
        "SELECT id, market_id FROM research_runs WHERE id LIKE ?", (prefix + "%",)
    ).fetchall()
    matched: list[str] = []
    for r in rows:
        if r["market_id"] != market_id:
            continue  # longer candidate keys (m001 vs m0010) excluded by market
        rid = r["id"]
        remainder = rid[len(prefix):]
        if remainder == "" or remainder.startswith(f"-{phase.lower()}-"):
            matched.append(rid)
        # other-phase infixes excluded
    uniq = sorted(set(matched))
    if len(uniq) == 1:
        return "bound", uniq[0]
    if len(uniq) > 1:
        return "ambiguous", None
    return "not_found", None


# ── Phase 1 (production finalize): ENQUEUE ONLY, zero network ──────────

@dataclass
class CandidateRef:
    candidate_key: str
    market_id: str
    kickoff: datetime | None = None


def frozen_snapshot_ids_from_context(
    frozen_snapshots: dict[str, Any] | None,
) -> dict[str, int]:
    """Extract {candidate_key: snapshot_id} from the R5 frozen context whose
    values are TUPLES (id, captured_at, market) or None (review P0-1)."""
    out: dict[str, int] = {}
    for key, snap in (frozen_snapshots or {}).items():
        if snap is None:
            continue
        if isinstance(snap, tuple) and isinstance(snap[0], int):
            out[key] = snap[0]
        elif (sid := getattr(snap, "id", None)) is not None:
            out[key] = int(sid)
    return out


def enqueue_observations(
    read_conn: sqlite3.Connection,
    write_txn: Callable[[], Iterator[sqlite3.Connection]],
    *,
    run_id: str,
    attempt_key: str,
    candidates: list[CandidateRef],
    decision_ts: datetime,
    frozen_snapshot_ids: dict[str, int],
    research_infix: str | None = None,
    max_samples: int = DEFAULT_MAX_SAMPLES,
) -> dict[str, int]:
    """attempt_key is the REAL attempt lineage id (production:
    _t24_input_fingerprint). Same attempt crash/retry is idempotent;
    different attempts are separate rows with their OWN frozen ids."""
    """Production finalize hook: SELECT + ENQUEUE in one short write
    transaction. NO network, NO HTTP — finalize latency unchanged."""
    existing = {
        r["candidate_key"] for r in read_conn.execute(
            "SELECT candidate_key FROM quote_freshness_observations "
            "WHERE run_id=? AND attempt_key=?",
            (run_id, attempt_key))}
    todo = [c for c in candidates if c.candidate_key not in existing]
    counters = {"enqueued": 0, "skipped_existing": len(candidates) - len(todo),
                "skipped_budget": 0}
    # Review r5-2: per-RUN quota across attempts — a second attempt's
    # enqueue cannot push the run's sampled population past max_samples.
    run_used = read_conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE run_id=? AND status != 'skipped_budget'", (run_id,)).fetchone()["n"]
    capacity = max(0, max_samples - run_used)

    def stale_rank(c: CandidateRef) -> tuple:
        snap = latest_snapshot_at_or_before(read_conn, c.market_id, decision_ts)
        age = ((decision_ts - parse_ts(snap["captured_at"])).total_seconds() / 3600
               if snap else 1e9)
        return (-min(age, STALE_PRIORITY_H + 1), c.candidate_key)

    ranked = sorted(todo, key=stale_rank)
    selected = ranked[:capacity]
    with write_txn() as wconn:
        for c in selected:
            snap = latest_snapshot_at_or_before(wconn, c.market_id, decision_ts)
            age_h = (round((decision_ts - parse_ts(snap["captured_at"])).total_seconds() / 3600, 2)
                     if snap else None)
            rid_status, rid = research_id_for_attempt(
                wconn, run_id, c.candidate_key, c.market_id, attempt_key,
                research_infix)
            frozen_id = frozen_snapshot_ids.get(c.candidate_key)
            wconn.execute(
                """INSERT INTO quote_freshness_observations
                   (run_id, candidate_key, attempt_key, market_id, phase,
                    decision_ts, research_id, research_id_status,
                    research_infix, research_snapshot_provenance,
                    strategy_frozen_snapshot_id, strategy_frozen_provenance,
                    latest_snapshot_id, latest_snapshot_captured_at,
                    latest_snapshot_age_h, kickoff, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(run_id, candidate_key, attempt_key) DO NOTHING""",
                (run_id, c.candidate_key, attempt_key, c.market_id,
                 "T24", decision_ts.isoformat(), rid, rid_status,
                 research_infix, "not_observed",
                 frozen_id,
                 "r5_frozen_context" if frozen_id is not None else "not_observed",
                 snap["id"] if snap else None,
                 snap["captured_at"] if snap else None, age_h,
                 c.kickoff.isoformat() if c.kickoff else None, "pending"))
            counters["enqueued"] += 1
        for c in ranked[capacity:]:
            wconn.execute(
                """INSERT INTO quote_freshness_observations
                   (run_id, candidate_key, attempt_key, market_id, phase,
                    decision_ts, research_id, research_id_status,
                    research_snapshot_provenance,
                    strategy_frozen_snapshot_id, strategy_frozen_provenance,
                    kickoff, status, failed_reason)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(run_id, candidate_key, attempt_key) DO NOTHING""",
                (run_id, c.candidate_key, attempt_key, c.market_id,
                 "T24", decision_ts.isoformat(), None, "not_resolved_skipped",
                 "not_observed",
                 frozen_snapshot_ids.get(c.candidate_key),
                 "r5_frozen_context" if frozen_snapshot_ids.get(c.candidate_key) is not None
                 else "not_observed",
                 c.kickoff.isoformat() if c.kickoff else None,
                 "skipped_budget", "beyond max_samples per run"))
            counters["skipped_budget"] += 1
    return counters


# ── Phase 2 (sidecar job): bypass sampling with identity + budget ──────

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


def run_observe_job(
    conn: sqlite3.Connection,
    public: MarketClient,
    *,
    run_id: str | None = None,
    thresholds: tuple[Decimal, Decimal] | None = None,
    max_samples: int = DEFAULT_MAX_SAMPLES,
    budget_s: float = DEFAULT_BUDGET_S,
    wall_clock: Callable[[], datetime] = now_utc,
    monotonic: Callable[[], float] = _time.monotonic,
) -> dict[str, int]:
    """Sidecar bypass sampling: for each pending observation, read the
    market identity (event_id/league) BEFORE the network phase, fetch with
    explicit identity, then compute drift vs the R5 frozen snapshot.
    Terminal states (observed/failed) are one-shot and never retried."""
    where = "WHERE status='pending'" + (" AND run_id=?" if run_id else "")
    params: tuple = (run_id,) if run_id else ()
    pendings = conn.execute(
        f"SELECT * FROM quote_freshness_observations {where}", params).fetchall()
    # Review r3 fix-2: research rows are saved AFTER finalize enqueues, so
    # binding is (re-)resolved here at observe time for pending rows.
    for o in pendings:
        if o["research_id_status"] != "bound":
            st, rid = research_id_for_attempt(
                conn, o["run_id"], o["candidate_key"], o["market_id"],
                o["attempt_key"], o["research_infix"])
            if st == "bound":
                conn.execute(
                    "UPDATE quote_freshness_observations SET research_id=?, "
                    "research_id_status='bound' WHERE id=?", (rid, o["id"]))
                conn.commit()
    pendings = conn.execute(
        f"SELECT * FROM quote_freshness_observations {where}", params).fetchall()
    # Review r4: late re-research discovery. Rules (P0-1/P0-2):
    # - NEVER inherit an old attempt's frozen snapshot. A discovered attempt
    #   binds a frozen id ONLY when verifiable from a strategy row created
    #   for THAT research_id (market verified); otherwise not_observed.
    # - skipped_budget candidates can NEVER be resurrected here (cap holds).
    # - per-run sample quota enforced; one observation per research_id.
    skipped = {
        (r["run_id"], r["candidate_key"]) for r in conn.execute(
            "SELECT run_id, candidate_key FROM quote_freshness_observations "
            "WHERE status='skipped_budget'"
            + (" AND run_id=?" if run_id else ""), params).fetchall()}
    seen_rids: dict[tuple, set] = {}
    for o in conn.execute(
            "SELECT run_id, candidate_key, research_id, research_infix, "
            "attempt_key FROM quote_freshness_observations"
            + (" WHERE run_id=?" if run_id else ""), params).fetchall():
        claimed = set()
        if o["research_id"]:
            claimed.add(o["research_id"])
        base = f"daily-{o['run_id']}-{o['candidate_key']}"
        if o["research_infix"] is not None:
            claimed.add(f"{base}{o['research_infix']}")  # expected id (r6)
        else:
            claimed.add(base)  # possible bare first id
            claimed.add(f"{base}-t24-{o['attempt_key'][:12]}")
        seen_rids.setdefault((o["run_id"], o["candidate_key"]), set()).update(claimed)
    quota_used = conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_observations "
        "WHERE status != 'skipped_budget'"
        + (" AND run_id=?" if run_id else ""), params).fetchone()["n"]
    quota_left = max(0, max_samples - quota_used)
    for o in conn.execute(
            "SELECT DISTINCT run_id, candidate_key, market_id FROM "
            "quote_freshness_observations"
            + (" WHERE run_id=?" if run_id else ""), params).fetchall():
        if (o["run_id"], o["candidate_key"]) in skipped:
            continue  # budget-capped candidate: discovery must not bypass
        prefix = f"daily-{o['run_id']}-{o['candidate_key']}"
        for r in conn.execute(
                "SELECT id, created_at FROM research_runs WHERE id LIKE ? "
                "AND market_id=?",
                (prefix + "%", o["market_id"])).fetchall():
            rid = r["id"]
            remainder = rid[len(prefix):]
            if not (remainder == "" or remainder.startswith("-t24-")):
                continue
            if rid in seen_rids.get((o["run_id"], o["candidate_key"]), set()):
                continue  # already observed under some attempt row
            if quota_left <= 0:
                break
            # verifiable frozen binding ONLY via a strategy row for THIS
            # research id (market verified)
            ver = conn.execute(
                "SELECT s.market_snapshot_id, s.market_id FROM strategies s "
                "WHERE s.research_id=? LIMIT 1", (rid,)).fetchone()
            if ver is not None and ver["market_id"] == o["market_id"]                     and ver["market_snapshot_id"] is not None:
                frozen_id = ver["market_snapshot_id"]
                frozen_prov = "strategy_row_verified"
            else:
                frozen_id = None
                frozen_prov = "not_observed"
            conn.execute(
                """INSERT INTO quote_freshness_observations
                   (run_id, candidate_key, attempt_key, market_id, phase,
                    decision_ts, research_id, research_id_status,
                    research_snapshot_provenance,
                    strategy_frozen_snapshot_id, strategy_frozen_provenance,
                    status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(run_id, candidate_key, attempt_key) DO NOTHING""",
                (o["run_id"], o["candidate_key"], rid, o["market_id"],
                 "T24", r["created_at"], rid, "bound",
                 "not_observed", frozen_id, frozen_prov, "pending"))
            conn.commit()
            quota_left -= 1
    pendings = conn.execute(
        f"SELECT * FROM quote_freshness_observations {where}", params).fetchall()
    counters = {"observed": 0, "failed": 0, "budget_exhausted": 0,
                "identity_unavailable": 0}
    t0 = monotonic()
    for o in pendings:
        if monotonic() - t0 > budget_s:
            counters["budget_exhausted"] += 1
            continue  # remains pending for a later job run
        started = wall_clock()
        fetch_success = price_valid = False
        failed_reason: str | None = None
        mismatch: str | None = None
        quotes_json: str | None = None
        ident = conn.execute(
            "SELECT event_id, league FROM markets WHERE market_id=?",
            (o["market_id"],)).fetchone()
        if ident is None or not ident["event_id"]:
            failed_reason = "identity_unavailable"
            counters["identity_unavailable"] += 1
        else:
            try:
                market = public.refresh_market(
                    o["market_id"], event_id=ident["event_id"],
                    league=ident["league"])
                if getattr(market, "market_id", o["market_id"]) != o["market_id"]:
                    mismatch = str(getattr(market, "market_id", "?"))
                quotes = _quotes_from_market(market)
                quotes_json = json.dumps(quotes, ensure_ascii=False)
                fetch_success = True
                v, viol = validate_quotes(quotes)
                price_valid = (v is not None) and mismatch is None  # fail-closed
                if not price_valid:
                    failed_reason = (
                        f"market_id_mismatch:{mismatch}; " if mismatch else "") + (
                        "invalid_quotes:" + ";".join(viol) if viol else "mismatch")
            except Exception as exc:  # noqa: BLE001
                failed_reason = f"{type(exc).__name__}: {exc}"[:500]
        completed = wall_clock()
        status = "observed" if (fetch_success and price_valid) else "failed"
        if status == "observed":
            counters["observed"] += 1
        else:
            counters["failed"] += 1
        frozen_q = None
        if o["strategy_frozen_snapshot_id"] is not None:
            row = conn.execute(
                "SELECT payload_json FROM market_snapshots WHERE id=?",
                (o["strategy_frozen_snapshot_id"],)).fetchone()
            frozen_q = row["payload_json"] if row else None
        d = _diff_metrics(frozen_q, quotes_json if price_valid else None, thresholds)
        sample_id = None
        if quotes_json is not None or fetch_success or failed_reason:
            sha = hashlib.sha256(
                (quotes_json or "").encode()).hexdigest() if quotes_json else None
            cur = conn.execute(
                """INSERT INTO quote_freshness_samples
                   (market_id, decision_cutoff_ts, fetch_started_at,
                    fetch_completed_at, timing_class, fetch_success,
                    price_valid, failed_reason, market_id_mismatch,
                    quotes_json, quotes_sha256)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (o["market_id"], o["decision_ts"], started.isoformat(),
                 completed.isoformat(),
                 _timing_class(completed, parse_ts(o["decision_ts"])),
                 int(fetch_success), int(price_valid), failed_reason, mismatch,
                 quotes_json, sha))
            sample_id = int(cur.lastrowid) if cur.lastrowid else None
        conn.execute(
            """UPDATE quote_freshness_observations SET
               sample_id=?, status=?, fetch_success=?, price_valid=?,
               failed_reason=?, leader_flip=?, prob_drift=?, mid_drift=?,
               spread_drift=?, threshold_verdict_diff=?
               WHERE id=?""",
            (sample_id, status, int(fetch_success), int(price_valid),
             failed_reason, d.get("leader_flip"), d.get("prob_drift"),
             d.get("mid_drift"), d.get("spread_drift"),
             d.get("threshold_verdict_diff"), o["id"]))
        conn.commit()
    return counters


# ── D: capture-gap alerts (unchanged semantics) ────────────────────────

@dataclass(frozen=True)
class PlannedPause:
    start: datetime
    end: datetime
    reason: str = ""


def load_planned_pauses(path: str) -> tuple[PlannedPause, ...]:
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
    """Cadence-evidence-gated alerts. NOTE (review P1): MAX(captured_at)
    cannot distinguish a missed base scan masked by a T2 refresh — full
    expected-vs-actual requires workflow/automation-run binding, deferred."""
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
                 f"with cadence evidence ({cadence}d/{recent_cadence_days}d) "
                 f"as of {day}; not in planned pause; "
                 "caveat: T2 refresh may mask a missed base scan"))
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


# ── report with funnel ─────────────────────────────────────────────────

def freshness_report(conn: sqlite3.Connection) -> dict[str, Any]:
    def one(sql: str, *p) -> int:
        return conn.execute(sql, p).fetchone()["n"]
    total = one("SELECT COUNT(*) n FROM quote_freshness_observations")
    if not total:
        return {"observations": 0}
    avg = conn.execute(
        "SELECT AVG(latest_snapshot_age_h) a FROM quote_freshness_observations "
        "WHERE latest_snapshot_age_h IS NOT NULL").fetchone()["a"]
    return {
        "observations": total,
        "by_phase": {r["phase"]: r["n"] for r in conn.execute(
            "SELECT phase, COUNT(*) n FROM quote_freshness_observations GROUP BY phase")},
        "scope_note": "Q1 covers T24 only; T2 integration out of scope; "
                      "latest_snapshot_age_h is the LATEST AVAILABLE snapshot age, "
                      "not the verified research-consumed snapshot age",
        "funnel": {
            "eligible": total,
            "selected": one("SELECT COUNT(*) n FROM quote_freshness_observations "
                            "WHERE status != 'skipped_budget'"),
            "skipped_budget": one("SELECT COUNT(*) n FROM quote_freshness_observations "
                                  "WHERE status='skipped_budget'"),
            "pending": one("SELECT COUNT(*) n FROM quote_freshness_observations "
                           "WHERE status='pending'"),
            "fetch_failed": one("SELECT COUNT(*) n FROM quote_freshness_observations "
                                "WHERE status='failed'"),
            "observed_valid_quotes": one(
                "SELECT COUNT(*) n FROM quote_freshness_observations "
                "WHERE status='observed' AND price_valid=1"),
            "frozen_provenance_known": one(
                "SELECT COUNT(*) n FROM quote_freshness_observations "
                "WHERE strategy_frozen_provenance='r5_frozen_context'"),
            "research_bound": one(
                "SELECT COUNT(*) n FROM quote_freshness_observations "
                "WHERE research_id_status='bound'"),
        },
        "leader_flips": one("SELECT COUNT(*) n FROM quote_freshness_observations "
                            "WHERE leader_flip=1"),
        "threshold_verdict_diffs": one(
            "SELECT COUNT(*) n FROM quote_freshness_observations "
            "WHERE threshold_verdict_diff=1"),
        "stale_gt_6h_latest_available": one(
            "SELECT COUNT(*) n FROM quote_freshness_observations "
            "WHERE latest_snapshot_age_h>6"),
        "avg_latest_available_age_h": round(avg, 2) if avg is not None else None,
        "terminal_state_note": "observed/failed are one-shot terminal states; "
                               "pending rows are retried by later observe jobs",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quote_freshness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("observe", help="sidecar bypass sampling (pending rows)")
    o.add_argument("--db", required=True)
    o.add_argument("--run-id", default=None)
    o.add_argument("--budget-s", type=float, default=DEFAULT_BUDGET_S)
    a = sub.add_parser("audit", help="capture-gap audit + alerts")
    a.add_argument("--db", required=True)
    a.add_argument("--expected-scan", action="store_true")
    a.add_argument("--planned-pauses", default=None)
    r = sub.add_parser("report", help="freshness metrics report")
    r.add_argument("--db", required=True)
    args = ap.parse_args(argv)
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    if args.cmd == "report":
        print(json.dumps(freshness_report(conn), indent=1))
        return 0
    if args.cmd == "audit":
        pauses = load_planned_pauses(args.planned_pauses) if args.planned_pauses else ()
        alerts = audit_capture_gaps(conn, now_utc(),
                                    expected_daily_scan=args.expected_scan,
                                    planned_pauses=pauses)
        conn.commit()  # review r3 fix-4: alerts must survive process exit
        print(json.dumps({"new_alerts": alerts,
                          "open_alerts": [dict(r) for r in conn.execute(
                              "SELECT kind, raised_at, detail FROM "
                              "quote_freshness_alerts WHERE status='open'")]},
                         indent=1, ensure_ascii=False))
        return 0
    # observe: needs a real market client
    from trader.polymarket_public import PublicPolymarket  # deferred import
    import httpx
    public = PublicPolymarket(httpx.Client(timeout=10))
    try:
        counts = run_observe_job(conn, public, run_id=args.run_id,
                                 thresholds=baseline_thresholds(conn),
                                 budget_s=args.budget_s)
        print(json.dumps(counts, indent=1))
    finally:
        public.http.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
