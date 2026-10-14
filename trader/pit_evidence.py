"""Q3-A1 (#394): PIT book evidence verification + actual decision lineage.

Read-only research infrastructure for Q3. Operates on the Q2a shadow
capture table (``pit_book_snapshots``) plus the production ``strategies``
lineage. Every check that cannot be answered from stored facts returns
``UNKNOWN`` — nothing is inferred from kickoff times, bookmaker odds, or
post-hoc knowledge, and no data captured after the decision timestamp ever
enters an evaluation set (no lookahead).

Boundaries (unchanged from Q2a): zero production writes, no new network
capture, no order/strategy/freeze/paper-ledger changes, and simulated or
verified numbers are never presented as real Alpha.

CLI:
    python -m trader.pit_evidence verify --db <trader.db> [--market-id ID]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

UNKNOWN = "UNKNOWN"
EXPECTED_TOKENS = 6  # 3 outcomes x (yes, no)


def _parse_ts(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass
class EvidenceCheck:
    market_id: str
    row_id: int
    books_sha256_ok: str  # "ok" | "mismatch" | UNKNOWN
    books_complete: str  # "ok" | "missing_tokens:n/6" | UNKNOWN
    books_structure_ok: str  # "ok" | reason | UNKNOWN
    outcome_map_ok: str  # "ok" | reason | UNKNOWN
    timestamps_ok: str  # "ok" | reason | UNKNOWN
    decision_ts: str  # ISO or UNKNOWN
    decision_ts_source: str  # "strategies.created_at" | UNKNOWN
    capture_vs_decision: str  # "before_decision" | "after_decision" | "no_decision_row" | UNKNOWN
    timing_class: str = UNKNOWN
    problems: list[str] = field(default_factory=list)

    @property
    def raw_book_valid(self) -> bool:
        """Gate 1: the stored book evidence is internally valid and lies in
        the Q2a capture window (recomputed). Says NOTHING about which
        decision attempt (if any) actually consumed it."""
        return (
            self.books_sha256_ok == "ok"
            and self.books_complete == "ok"
            and self.books_structure_ok == "ok"
            and self.outcome_map_ok == "ok"
            and self.timestamps_ok == "ok"
            and self.timing_class in ("pre_decision", "post_cutoff")
            and not any(p.startswith("timing_class_mismatch") for p in self.problems)
        )

    # Gate 2: positive attempt->capture lineage (run/attempt/research/frozen
    # identity reconciliation). No evidence path exists yet, so this is
    # UNKNOWN for every row — by design, never guessed from row counts.
    attempt_lineage_verified: str = UNKNOWN

    @property
    def preliminary_pit_candidate(self) -> bool:
        """raw_book_valid AND captured before the (unique) recorded strategy
        timestamp. A WEAK necessary screen only — consumers (A3) must NOT
        treat this as verified PIT; that requires attempt_lineage_verified,
        which is a separate, not-yet-implemented evidence gate."""
        return self.raw_book_valid and self.capture_vs_decision == "before_decision"


def _check_structure(books: list) -> str:
    seen: set[str] = set()
    for b in books:
        if not isinstance(b, dict):
            return "not_dict"
        aid = b.get("asset_id")
        if aid is None:
            return "missing_asset_id"
        if str(aid) in seen:
            return "duplicate_asset_id"
        seen.add(str(aid))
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
    return "ok"


def _check_outcome_map(outcome_map: dict, books: list) -> str:
    if not isinstance(outcome_map, dict) or set(outcome_map) != {"home", "draw", "away"}:
        return "outcome_map_keys_invalid"
    expected = set()
    for yes_no in outcome_map.values():
        if not isinstance(yes_no, dict) or set(yes_no) != {"yes", "no"}:
            return "outcome_map_shape_invalid"
        expected.add(str(yes_no["yes"]))
        expected.add(str(yes_no["no"]))
    if len(expected) != EXPECTED_TOKENS:
        return "outcome_map_token_overlap"
    book_ids = {str(b.get("asset_id")) for b in books if isinstance(b, dict)}
    if not expected <= book_ids:
        return "outcome_map_tokens_not_in_books"
    return "ok"


def resolve_decision_ts(
    conn: sqlite3.Connection, market_id: str, window_kind: str | None = None
) -> tuple[str, str]:
    """Actual production decision lineage: earliest strategies row for the
    market **within the matching decision phase** (T24/T2). A T24 decision
    must never timestamp a T2 capture. Missing or phase-mismatched rows are
    UNKNOWN — never inferred from kickoff."""
    if window_kind is None:
        return UNKNOWN, UNKNOWN
    rows = conn.execute(
        "SELECT created_at FROM strategies "
        "WHERE market_id = ? AND decision_phase = ? ORDER BY created_at",
        (market_id, window_kind),
    ).fetchall()
    if not rows or not rows[0][0]:
        return UNKNOWN, UNKNOWN
    if len(rows) > 1:
        # NOTE: >1 strategy rows is not proof of >1 attempts (one research
        # can emit definition x mode rows); the honest statement is that no
        # attempt identity can be proven from row counts alone.
        return UNKNOWN, "multiple_strategy_rows_without_attempt_proof"
    # a single row is still only a NECESSARY time screen, never positive
    # proof that this book belongs to that attempt's decision
    return str(rows[0][0]), "strategies.created_at(phase=%s,necessary_screen_only)" % window_kind


def verify_row(conn: sqlite3.Connection, row: sqlite3.Row) -> EvidenceCheck:
    chk = EvidenceCheck(
        market_id=row["market_id"],
        row_id=row["id"],
        books_sha256_ok=UNKNOWN,
        books_complete=UNKNOWN,
        books_structure_ok=UNKNOWN,
        outcome_map_ok=UNKNOWN,
        timestamps_ok=UNKNOWN,
        decision_ts=UNKNOWN,
        decision_ts_source=UNKNOWN,
        capture_vs_decision=UNKNOWN,
    )
    if row["status"] != "captured":
        chk.problems.append("row_not_captured")
        return chk

    # 1. hash chain: recompute canonical sha256 over stored books_json
    if not row["books_json"] or not row["books_sha256"]:
        chk.problems.append("books_evidence_missing")
        return chk
    recomputed = hashlib.sha256(row["books_json"].encode()).hexdigest()
    # stored json may be non-canonical whitespace-wise; canonicalize before hashing
    try:
        parsed = json.loads(row["books_json"])
    except Exception:
        chk.books_sha256_ok = "mismatch"
        chk.problems.append("books_json_unparseable")
        return chk
    recomputed_canonical = hashlib.sha256(canonical_json(parsed).encode()).hexdigest()
    chk.books_sha256_ok = (
        "ok"
        if row["books_sha256"] in (recomputed, recomputed_canonical)
        else "mismatch"
    )
    if chk.books_sha256_ok != "ok":
        chk.problems.append("books_sha256_mismatch")

    # 2. completeness + structure
    if not isinstance(parsed, list):
        chk.books_complete = UNKNOWN
        chk.problems.append("books_not_list")
        return chk
    ids = {str(b.get("asset_id")) for b in parsed if isinstance(b, dict)}
    chk.books_complete = (
        "ok" if len(ids) == EXPECTED_TOKENS else f"missing_tokens:{len(ids)}/6"
    )
    if chk.books_complete != "ok":
        chk.problems.append(chk.books_complete)
    chk.books_structure_ok = _check_structure(parsed)
    if chk.books_structure_ok != "ok":
        chk.problems.append(chk.books_structure_ok)

    # 3. outcome/token mapping
    try:
        outcome_map = json.loads(row["outcome_map_json"]) if row["outcome_map_json"] else None
    except Exception:
        outcome_map = None
    chk.outcome_map_ok = (
        _check_outcome_map(outcome_map, parsed) if outcome_map else UNKNOWN
    )
    if chk.outcome_map_ok not in ("ok", UNKNOWN):
        chk.problems.append(chk.outcome_map_ok)

    # 4. timestamps sane — failure stops all time-dependent comparisons
    # (review BLOCKER 3: no assert, no UnboundLocalError, row continues
    # through the report as UNKNOWN rather than crashing the run)
    completed: datetime | None = None
    try:
        started = _parse_ts(row["capture_started_at"])
        completed = _parse_ts(row["capture_completed_at"])
        kickoff = _parse_ts(row["kickoff_at"])
        if not (started <= completed <= kickoff):
            raise ValueError("ordering")
        chk.timestamps_ok = "ok"
    except Exception:
        chk.timestamps_ok = "invalid_timestamps"
        chk.capture_vs_decision = "invalid_capture_timestamps"
        chk.problems.append(chk.timestamps_ok)
        return chk

    # 4b. independently recompute the in-window status from actual times
    # (review BLOCKER 2: stored timing_class is claims, not proof)
    from trader.pit_capture import WINDOWS as _Q2A_WINDOWS, _timing_class as _q2a_tc

    cutoff = kickoff - _Q2A_WINDOWS[row["window_kind"]]["center"]
    recomputed = _q2a_tc(completed, cutoff, row["window_kind"])
    stored = row["timing_class"] or UNKNOWN
    chk.timing_class = recomputed
    if stored != recomputed:
        chk.problems.append(
            f"timing_class_mismatch:stored={stored},recomputed={recomputed}"
        )
    decision_ts, source = resolve_decision_ts(
        conn, row["market_id"], row["window_kind"]
    )
    chk.decision_ts = decision_ts
    chk.decision_ts_source = source
    if decision_ts == UNKNOWN:
        multi = conn.execute(
            "SELECT count(*) FROM strategies WHERE market_id = ? "
            "AND decision_phase = ?",
            (row["market_id"], row["window_kind"]),
        ).fetchone()[0] > 1
        chk.capture_vs_decision = (
            "multiple_strategy_rows_without_attempt_proof" if multi else "no_decision_row"
        )
        chk.problems.append("decision_lineage_unknown")
    else:
        # no-lookahead rule: only books captured BEFORE the actual decision
        # may ever enter an evaluation set; malformed lineage -> UNKNOWN
        try:
            decision_dt = _parse_ts(decision_ts)
        except Exception:
            chk.decision_ts = UNKNOWN
            chk.decision_ts_source = UNKNOWN
            chk.capture_vs_decision = "decision_ts_unparseable"
            chk.problems.append("decision_ts_unparseable")
            return chk
        chk.capture_vs_decision = (
            "before_decision"
            if completed <= decision_dt
            else "after_decision"
        )
        if chk.capture_vs_decision == "after_decision":
            chk.problems.append("captured_after_decision_lookahead_risk")
    return chk


def verify_all(
    conn: sqlite3.Connection, market_id: str | None = None
) -> dict[str, Any]:
    q = (
        "SELECT * FROM pit_book_snapshots "
        "WHERE status = 'captured'"
        + (" AND market_id = ?" if market_id else "")
        + " ORDER BY id"
    )
    rows = conn.execute(q, (market_id,) if market_id else ()).fetchall()
    checks = []
    for row in rows:
        c = verify_row(conn, row)
        checks.append(
            {
                "market_id": c.market_id,
                "row_id": c.row_id,
                "window_kind": row["window_kind"],
                "timing_class_stored": row["timing_class"],
                "timing_class_recomputed": c.timing_class,
                "books_sha256_ok": c.books_sha256_ok,
                "books_complete": c.books_complete,
                "books_structure_ok": c.books_structure_ok,
                "outcome_map_ok": c.outcome_map_ok,
                "timestamps_ok": c.timestamps_ok,
                "decision_ts": c.decision_ts,
                "decision_ts_source": c.decision_ts_source,
                "capture_vs_decision": c.capture_vs_decision,
                "raw_book_valid": c.raw_book_valid,
                "attempt_lineage_verified": c.attempt_lineage_verified,
                "preliminary_pit_candidate": c.preliminary_pit_candidate,
                "problems": c.problems,
            }
        )
    n = len(checks)
    return {
        "checked": n,
        "raw_book_valid": sum(1 for c in checks if c["raw_book_valid"]),
        "attempt_lineage_verified_count": 0,  # no positive evidence path yet
        "lookahead_risk": sum(
            1 for c in checks if c["capture_vs_decision"] == "after_decision"
        ),
        "decision_lineage_unknown": sum(
            1 for c in checks if c["capture_vs_decision"] in (
                "no_decision_row",
                "multiple_strategy_rows_without_attempt_proof",
                "decision_ts_unparseable",
                "invalid_capture_timestamps",
                UNKNOWN,
            )
        ),
        "unknown_reasons": {
            "no_decision_row": sum(
                1 for c in checks if c["capture_vs_decision"] == "no_decision_row"
            ),
            "multiple_strategy_rows": sum(
                1 for c in checks
                if c["capture_vs_decision"] == "multiple_strategy_rows_without_attempt_proof"
            ),
            "decision_ts_unparseable": sum(
                1 for c in checks if c["capture_vs_decision"] == "decision_ts_unparseable"
            ),
            "invalid_capture_timestamps": sum(
                1 for c in checks
                if c["capture_vs_decision"] == "invalid_capture_timestamps"
            ),
            "other_unknown": sum(
                1 for c in checks
                if c["capture_vs_decision"] == UNKNOWN
            ),
        },
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pit_evidence")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="verify PIT book evidence + decision lineage")
    v.add_argument("--db", required=True)
    v.add_argument("--market-id", default=None)
    a = p.parse_args(argv)
    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    print(json.dumps(verify_all(conn, a.market_id), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
