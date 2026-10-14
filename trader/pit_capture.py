"""Q2a (#394): shadow pre-decision PIT orderbook capture.

Observation-only sidecar. Captures FULL raw CLOB books (all depth levels,
not just top-of-book) for upcoming football markets shortly BEFORE the
production decision cutoffs (T24 / T2), with real wall-clock timestamps,
canonical-JSON sha256 evidence, and a bounded retry contract. Failures are
recorded as ``data_unavailable`` — never proxied from bookmaker odds, never
backfilled after the fact.

Hard boundaries (mirror Q1 quote_freshness):
- zero writes to production tables (only its own ``pit_book_snapshots``);
- zero influence on decisions, orders, or the freeze contract;
- same public data source as production (``PublicPolymarket``), shadow-run
  in a separate process.

CLI:
    python -m trader.pit_capture capture --db <trader.db> --window T24|T2
    python -m trader.pit_capture report  --db <trader.db>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import time
from typing import Any, Protocol

WINDOWS: dict[str, dict[str, Any]] = {
    # decision happens roughly this long before kickoff; capture window
    # brackets the cutoff so the freshest book precedes the decision.
    "T24": {"center": timedelta(hours=24), "half_width": timedelta(hours=4)},
    "T2": {"center": timedelta(hours=2), "half_width": timedelta(minutes=45)},
}
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 2.0

# decision cutoff semantics: production decides roughly `center` before
# kickoff; a T-window capture is only PRE-DECISION evidence if it completes
# before that cutoff. `half_width` brackets the usable capture band.


@dataclass(frozen=True)
class CaptureTarget:
    market_id: str
    event_id: str | None
    league: str
    starts_at: datetime


class _PublicLike(Protocol):
    def refresh_market(
        self, market_id: str, *, event_id: str | None = None, league: str | None = None
    ) -> Any: ...

    def request_books(self, token_ids: list[str]) -> Any: ...


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def plan_window(
    conn: sqlite3.Connection, now: datetime, window_kind: str
) -> list[CaptureTarget]:
    """Eligible = markets whose kickoff falls inside the decision window
    and which do not yet have a ``captured`` row for that window."""
    spec = WINDOWS[window_kind]
    lo = now + spec["center"] - spec["half_width"]
    hi = now + spec["center"] + spec["half_width"]
    # Only an IN-WINDOW capture satisfies the window. Out-of-window rows
    # (e.g. an early canary) must never block or substitute for the real
    # sample (review 2026-10-14).
    done = {
        row[0]
        for row in conn.execute(
            "SELECT market_id FROM pit_book_snapshots "
            "WHERE window_kind = ? AND status = 'captured' "
            "AND timing_class IN ('pre_decision','post_cutoff')",
            (window_kind,),
        )
    }
    targets: list[CaptureTarget] = []
    for market_id, event_id, league, starts_at in conn.execute(
        "SELECT market_id, event_id, league, starts_at FROM markets "
        "ORDER BY starts_at"
    ):
        if market_id in done:
            continue
        try:
            kickoff = _parse_ts(starts_at)
        except ValueError:
            continue
        if lo <= kickoff <= hi:
            targets.append(CaptureTarget(market_id, event_id, league, kickoff))
    return targets


def _timing_class(completed: datetime, cutoff: datetime, window_kind: str) -> str:
    """Classify by ACTUAL capture completion time vs the nominal cutoff and
    the usable band. 'outside_window' rows are kept as evidence but flagged:
    they are neither pre-decision nor in-band samples."""
    half = WINDOWS[window_kind]["half_width"]
    if completed <= cutoff:
        return "pre_decision" if completed >= cutoff - half else "outside_window_early"
    return "post_cutoff" if completed <= cutoff + half else "outside_window_late"


def _validate_book_structure(books: list) -> str | None:
    """Return a failure reason for malformed books, else None.
    Each book must carry parseable bids/asks lists whose levels have
    positive Decimal price and size."""
    for b in books:
        if not isinstance(b, dict):
            return "not_dict"
        for side in ("bids", "asks"):
            levels = b.get(side)
            if not isinstance(levels, list):
                return f"{side}_not_list"
            for lvl in levels:
                try:
                    price = Decimal(str(lvl.get("price")))
                    size = Decimal(str(lvl.get("size")))
                    if not price.is_finite() or not size.is_finite():
                        return f"{side}_non_finite"
                    if price <= 0 or price > 1:
                        return f"{side}_price_out_of_band"
                    if size <= 0:
                        return f"{side}_nonpositive_size"
                except Exception:
                    return f"{side}_unparseable"
    return None


def capture_market(
    public: _PublicLike, target: CaptureTarget, window_kind: str
) -> dict[str, Any]:
    """One bounded capture attempt set for a single market.

    Returns a row payload (status captured/data_unavailable) WITHOUT any
    knowledge of persistence; caller owns the transaction.
    """
    started = _utcnow()
    attempts = 0
    failure: str | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempts = attempt
        try:
            market = public.refresh_market(
                target.market_id,
                event_id=target.event_id,
                league=target.league,
            )
            token_ids = [
                token
                for quote in market.quotes
                for token in (quote.token_id, quote.no_token_id)
                if token
            ]
            books = public.request_books(token_ids)
            completed = _utcnow()
            cutoff = target.starts_at - WINDOWS[window_kind]["center"]
            if completed > target.starts_at:
                failure = "kickoff_passed_before_completion"
                break
            # completeness contract: all 6 expected token books (3 outcomes
            # x yes/no) must be present, structurally valid, non-duplicated;
            # partial or malformed books are never 'captured'.
            returned_ids = [
                str(b.get("asset_id")) for b in books if isinstance(b, dict)
            ]
            missing = [t for t in token_ids if t not in returned_ids]
            if missing:
                failure = f"missing_books:{len(missing)}/{len(token_ids)}"
                continue
            if len(set(returned_ids)) != len(returned_ids):
                failure = "duplicate_asset_ids"
                continue
            bad = _validate_book_structure(books)
            if bad:
                failure = f"malformed_book:{bad}"
                continue
            # immutable outcome -> token direction mapping (evidence for Q3)
            outcome_map = {
                str(q.outcome): {"yes": str(q.token_id), "no": str(q.no_token_id)}
                for q in market.quotes
            }
            books_json = canonical_json(books)
            return {
                "market_id": target.market_id,
                "event_id": target.event_id,
                "window_kind": None,  # set by caller
                "kickoff_at": target.starts_at.isoformat(),
                "decision_cutoff_at": cutoff.isoformat(),
                "capture_started_at": started.isoformat(),
                "capture_completed_at": completed.isoformat(),
                "timing_class": _timing_class(
                    completed, cutoff, window_kind
                ),
                "decision_cutoff_source": "nominal",
                "status": "captured",
                "failure_reason": None,
                "outcome_map_json": canonical_json(outcome_map),
                "books_json": books_json,
                "books_sha256": hashlib.sha256(books_json.encode()).hexdigest(),
                "attempts": attempts,
            }
        except Exception as exc:  # bounded retry, classified by caller
            failure = f"{type(exc).__name__}: {exc}"[:500]
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_SECONDS * attempt)  # real backoff
    return {
        "market_id": target.market_id,
        "event_id": target.event_id,
        "window_kind": None,
        "kickoff_at": target.starts_at.isoformat(),
        "decision_cutoff_at": (
            target.starts_at - WINDOWS[window_kind]["center"]
        ).isoformat(),
        "capture_started_at": started.isoformat(),
        "capture_completed_at": _utcnow().isoformat(),
        "timing_class": None,
        "decision_cutoff_source": "nominal",
        "status": "data_unavailable",
        "failure_reason": failure,
        "outcome_map_json": None,
        "books_json": None,
        "books_sha256": None,
        "attempts": attempts,
    }


def run_capture(
    conn: sqlite3.Connection, public: _PublicLike, window_kind: str
) -> dict[str, int]:
    if window_kind not in WINDOWS:
        raise ValueError(f"unknown window {window_kind!r}")
    now = _utcnow()
    targets = plan_window(conn, now, window_kind)
    stats = {"eligible": len(targets), "captured": 0, "data_unavailable": 0, "skipped_existing": 0}
    for target in targets:
        try:
            row = capture_market(public, target, window_kind)
            row["window_kind"] = window_kind
            capture_day = row["capture_started_at"][:10]
            # Atomic write (review R2-1): single short transaction per market;
            # concurrent duplicate insertion loses cleanly via IntegrityError
            # instead of crashing the whole sidecar run.
            stats = _persist_row(conn, row, capture_day, stats)
        except sqlite3.IntegrityError:
            # concurrent run won the race — keep its row, count and continue
            stats["skipped_existing"] += 1
        except Exception as exc:  # per-market isolation: one bad market never kills the run
            stats.setdefault("errors", 0)
            stats["errors"] += 1
            stats.setdefault("error_detail", []).append(
                {"market_id": target.market_id, "reason": f"{type(exc).__name__}: {exc}"[:200]}
            )
        time.sleep(RETRY_BACKOFF_SECONDS)
    return stats


def _row_id(row: Any) -> int:
    return row["id"] if isinstance(row, sqlite3.Row) else row[0]


def _row_status(row: Any) -> str:
    """Work with both sqlite3.Row and plain tuple connections (R3 P0-1:
    real CLI file DBs may lack a Row factory)."""
    return row["status"] if isinstance(row, sqlite3.Row) else row[1]


def _persist_row(
    conn: sqlite3.Connection, row: dict[str, Any], capture_day: str, stats: dict[str, int]
) -> dict[str, int]:
    # Retry/recovery semantics (review R1-3): a prior 'captured' row is
    # immutable evidence (skip); a prior 'data_unavailable' row is a
    # mutable placeholder — a later successful capture REPLACES it.
    # The UNIQUE(market_id, window_kind, capture_day) index guarantees
    # concurrent runs cannot double-insert.
    try:
        conn.execute("BEGIN IMMEDIATE")  # atomic: read + delete + insert as one txn
        existing = conn.execute(
            "SELECT id, status FROM pit_book_snapshots "
            "WHERE market_id = ? AND window_kind = ? AND capture_day = ?",
            (row["market_id"], row["window_kind"], capture_day),
        ).fetchone()
        status = _row_status(existing) if existing is not None else None
        if status == "captured":
            cur = conn.execute(
                "SELECT timing_class FROM pit_book_snapshots WHERE id = ?",
                (_row_id(existing),),
            ).fetchone()
            tc = cur[0] if cur is not None else None
            if tc in ("pre_decision", "post_cutoff"):
                # in-window evidence is immutable
                conn.rollback()
                stats["skipped_existing"] += 1
                return stats
            # out-of-window captured: upgrade ONLY to an in-window captured
            # sample; failures or other out-of-window rows must NEVER
            # downgrade/destroy existing book evidence (review #401 R1).
            new_in_window = (
                row["status"] == "captured"
                and row["timing_class"] in ("pre_decision", "post_cutoff")
            )
            if not new_in_window:
                conn.rollback()
                stats["skipped_existing"] += 1
                return stats
        if existing is not None:
            conn.execute(
                "DELETE FROM pit_book_snapshots WHERE id = ?", (_row_id(existing),)
            )
        conn.execute(
            """
            INSERT INTO pit_book_snapshots (
              market_id, event_id, window_kind, kickoff_at, capture_day,
              decision_cutoff_at, capture_started_at, capture_completed_at,
              timing_class, status, failure_reason, outcome_map_json,
              books_json, books_sha256, attempts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["market_id"], row["event_id"], row["window_kind"],
                row["kickoff_at"], capture_day, row["decision_cutoff_at"],
                row["capture_started_at"], row["capture_completed_at"],
                row["timing_class"], row["status"], row["failure_reason"],
                row["outcome_map_json"], row["books_json"], row["books_sha256"],
                row["attempts"],
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    stats[row["status"]] += 1
    return stats


def report(conn: sqlite3.Connection) -> dict[str, Any]:
    out: dict[str, Any] = {"windows": {}}
    for window_kind in WINDOWS:
        rows = conn.execute(
            """
            SELECT status, count(*) FROM pit_book_snapshots
            WHERE window_kind = ? GROUP BY status
            """,
            (window_kind,),
        ).fetchall()
        ages = [
            (_parse_ts(ko) - _parse_ts(cap)).total_seconds() / 3600.0
            for ko, cap in conn.execute(
                "SELECT kickoff_at, capture_completed_at FROM pit_book_snapshots "
                "WHERE window_kind = ? AND status = 'captured'",
                (window_kind,),
            )
        ]
        out["windows"][window_kind] = {
            "status_counts": {status: n for status, n in rows},
            "lead_hours_min": round(min(ages), 2) if ages else None,
            "lead_hours_max": round(max(ages), 2) if ages else None,
        }
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pit_capture")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture", help="shadow pre-decision book capture")
    c.add_argument("--db", required=True)
    c.add_argument("--window", required=True, choices=sorted(WINDOWS))
    r = sub.add_parser("report", help="coverage / freshness report")
    r.add_argument("--db", required=True)
    a = p.parse_args(argv)

    conn = sqlite3.connect(a.db)
    conn.row_factory = sqlite3.Row
    if a.cmd == "report":
        print(json.dumps(report(conn), indent=2, ensure_ascii=False))
        return 0
    import httpx

    from trader.polymarket_public import PublicPolymarket

    public = PublicPolymarket(httpx.Client(timeout=20))
    stats = run_capture(conn, public, a.window)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
