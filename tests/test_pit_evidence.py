"""Q3-A1 (#394): PIT evidence verification tests — synthetic fixtures only.

No real captured books required; every fixture is constructed in-test.
UNKNOWN semantics: missing production lineage must yield UNKNOWN, never an
inferred timestamp (no lookahead).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from trader import pit_evidence
from trader.migrations import _create_pit_capture_table

NOW = datetime.now(timezone.utc)


def _books(token_offset: int = 0) -> list[dict]:
    out = []
    for i in range(6):
        out.append(
            {
                "asset_id": str(1000 + i + token_offset),
                "bids": [{"price": "0.40", "size": "100"}],
                "asks": [{"price": "0.44", "size": "80"}],
            }
        )
    return out


def _outcome_map() -> dict:
    return {
        "home": {"yes": "1000", "no": "1001"},
        "draw": {"yes": "1002", "no": "1003"},
        "away": {"yes": "1004", "no": "1005"},
    }


def _db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _create_pit_capture_table(conn)
    conn.execute(
        "CREATE TABLE strategies (id INTEGER PRIMARY KEY, market_id TEXT,"
        " created_at TEXT, decision_phase TEXT)"
    )
    return conn


def _insert_captured_row(
    conn,
    *,
    market_id="m1",
    window_kind="T2",
    books=None,
    outcome_map=None,
    decision_at=None,  # strategies row created_at (None => no lineage)
    capture_completed=None,
    tamper_sha=False,
    books_list=None,
):
    books = books if books is not None else _books()
    om = outcome_map if outcome_map is not None else _outcome_map()
    books_json = pit_evidence.canonical_json(books)
    sha = hashlib.sha256(b"tampered").hexdigest() if tamper_sha else (
        hashlib.sha256(books_json.encode()).hexdigest()
    )
    if books_list is not None:  # allow storing non-list payload
        books_json = pit_evidence.canonical_json(books_list)
        sha = hashlib.sha256(books_json.encode()).hexdigest()
    completed = capture_completed or (NOW - timedelta(hours=1))
    conn.execute(
        "INSERT INTO pit_book_snapshots (market_id, event_id, window_kind,"
        " kickoff_at, capture_day, decision_cutoff_at, capture_started_at,"
        " capture_completed_at, timing_class, status, outcome_map_json,"
        " books_json, books_sha256, attempts)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            market_id, "e1", window_kind,
            (NOW + timedelta(hours=2)).isoformat(),
            completed.date().isoformat(),
            (NOW - timedelta(hours=2)).isoformat(),
            (completed - timedelta(seconds=30)).isoformat(),
            completed.isoformat(),
            "pre_decision", "captured",
            pit_evidence.canonical_json(om), books_json, sha, 1,
        ),
    )
    if decision_at is not None:
        conn.execute(
            "INSERT INTO strategies (market_id, created_at, decision_phase)"
            " VALUES (?,?, 'T2')", (market_id, decision_at.isoformat()),
        )
    conn.commit()
    return conn.execute(
        "SELECT * FROM pit_book_snapshots WHERE market_id = ?", (market_id,)
    ).fetchone()


def test_fully_verified_before_decision():
    conn = _db()
    row = _insert_captured_row(
        conn, decision_at=NOW + timedelta(minutes=30),
        capture_completed=NOW - timedelta(hours=1),
    )
    rep = pit_evidence.verify_all(conn, "m1")
    c = rep["checks"][0]
    assert rep["fully_verified"] == 1
    assert c["capture_vs_decision"] == "before_decision"
    assert c["decision_ts_source"] == "strategies.created_at(phase=T2)"


def test_missing_decision_lineage_is_unknown_never_inferred():
    conn = _db()
    _insert_captured_row(conn, decision_at=None)
    rep = pit_evidence.verify_all(conn, "m1")
    c = rep["checks"][0]
    assert c["decision_ts"] == "UNKNOWN"
    assert c["capture_vs_decision"] == "no_decision_row"
    assert c["fully_verified"] is False
    assert rep["decision_lineage_unknown"] == 1


def test_capture_after_decision_flags_lookahead():
    conn = _db()
    _insert_captured_row(
        conn,
        decision_at=NOW - timedelta(hours=2),          # decision 2h ago
        capture_completed=NOW - timedelta(hours=1),    # captured AFTER
    )
    rep = pit_evidence.verify_all(conn, "m1")
    c = rep["checks"][0]
    assert c["capture_vs_decision"] == "after_decision"
    assert "captured_after_decision_lookahead_risk" in c["problems"]
    assert rep["lookahead_risk"] == 1


def test_tampered_sha256_detected():
    conn = _db()
    _insert_captured_row(conn, decision_at=NOW, tamper_sha=True)
    c = pit_evidence.verify_all(conn, "m1")["checks"][0]
    assert c["books_sha256_ok"] == "mismatch"


def test_missing_tokens_reported():
    conn = _db()
    books = _books()[:4]  # only 4 of 6
    om = _outcome_map()
    row = _insert_captured_row(conn, books=books, decision_at=NOW)
    c = pit_evidence.verify_all(conn, "m1")["checks"][0]
    assert c["books_complete"].startswith("missing_tokens:4/6")


def test_outcome_map_mismatch_detected():
    conn = _db()
    om = {
        "home": {"yes": "9999", "no": "1001"},  # 9999 not in books
        "draw": {"yes": "1002", "no": "1003"},
        "away": {"yes": "1004", "no": "1005"},
    }
    _insert_captured_row(conn, outcome_map=om, decision_at=NOW)
    c = pit_evidence.verify_all(conn, "m1")["checks"][0]
    assert c["outcome_map_ok"] == "outcome_map_tokens_not_in_books"


def test_out_of_band_price_in_stored_books_detected():
    conn = _db()
    books = _books()
    books[0] = {**books[0], "bids": [{"price": "1.30", "size": "5"}]}
    _insert_captured_row(conn, books=books, decision_at=NOW)
    c = pit_evidence.verify_all(conn, "m1")["checks"][0]
    assert c["books_structure_ok"] == "bids_price_out_of_band"


def test_non_captured_rows_skipped_entirely():
    conn = _db()
    conn.execute(
        "INSERT INTO pit_book_snapshots (market_id, window_kind, kickoff_at,"
        " capture_day, capture_started_at, capture_completed_at, status)"
        " VALUES ('mx','T2','k','d','a','b','data_unavailable')"
    )
    conn.commit()
    rep = pit_evidence.verify_all(conn)
    assert rep["checked"] == 0


def _insert_decision(conn, market_id, phase, created_at):
    conn.execute(
        "INSERT INTO strategies (market_id, created_at, decision_phase)"
        " VALUES (?,?,?)", (market_id, created_at.isoformat(), phase),
    )
    conn.commit()


def test_phase_mismatched_lineage_is_unknown():
    # T24 capture + only a T2 strategies row -> UNKNOWN, never cross-phase
    conn = _db()
    row = _insert_captured_row(conn, market_id="pm", window_kind="T24")
    _insert_decision(conn, "pm", "T2", NOW + timedelta(minutes=5))
    c = pit_evidence.verify_all(conn, "pm")["checks"][0]
    assert c["decision_ts"] == "UNKNOWN"
    assert c["capture_vs_decision"] == "no_decision_row"


def test_phase_matched_lineage_used_for_t2():
    conn = _db()
    _insert_captured_row(
        conn, market_id="pt", window_kind="T2",
        capture_completed=NOW - timedelta(hours=1),
    )
    # earlier T24 decision must NOT be used for the T2 capture
    _insert_decision(conn, "pt", "T24", NOW - timedelta(hours=20))
    _insert_decision(conn, "pt", "T2", NOW + timedelta(minutes=10))
    c = pit_evidence.verify_all(conn, "pt")["checks"][0]
    assert c["decision_ts_source"] == "strategies.created_at(phase=T2)"
    assert c["capture_vs_decision"] == "before_decision"
    assert c["fully_verified"] is True


def test_malformed_decision_ts_degrades_to_unknown():
    conn = _db()
    _insert_captured_row(conn, market_id="md", window_kind="T2")
    conn.execute(
        "INSERT INTO strategies (market_id, created_at, decision_phase)"
        " VALUES ('md','not-a-timestamp','T2')"
    )
    conn.commit()
    c = pit_evidence.verify_all(conn, "md")["checks"][0]
    assert c["decision_ts"] == "UNKNOWN"
    assert "decision_ts_unparseable" in c["problems"]


def test_out_of_window_capture_not_fully_verified():
    # #401 semantics: valid sample must be in-window, even if pre-decision
    conn = _db()
    completed = NOW - timedelta(hours=1)
    books = _books()
    om = _outcome_map()
    books_json = pit_evidence.canonical_json(books)
    conn.execute(
        "INSERT INTO pit_book_snapshots (market_id, event_id, window_kind,"
        " kickoff_at, capture_day, decision_cutoff_at, capture_started_at,"
        " capture_completed_at, timing_class, status, outcome_map_json,"
        " books_json, books_sha256, attempts)"
        " VALUES ('ow','e1','T2',?,?,?,?,?,'outside_window_early','captured',?,?,?,1)",
        ((NOW + timedelta(hours=2)).isoformat(), completed.date().isoformat(),
         (NOW - timedelta(hours=2)).isoformat(),
         (completed - timedelta(seconds=30)).isoformat(), completed.isoformat(),
         pit_evidence.canonical_json(om), books_json,
         hashlib.sha256(books_json.encode()).hexdigest()),
    )
    _insert_decision(conn, "ow", "T2", NOW + timedelta(minutes=10))
    conn.commit()
    c = pit_evidence.verify_all(conn, "ow")["checks"][0]
    assert c["capture_vs_decision"] == "before_decision"
    assert c["fully_verified"] is False  # outside_window_early excluded
