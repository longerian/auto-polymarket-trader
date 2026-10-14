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
    completed = capture_completed or (NOW - timedelta(minutes=15))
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
        capture_completed=NOW - timedelta(minutes=15),
    )
    rep = pit_evidence.verify_all(conn, "m1")
    c = rep["checks"][0]
    assert rep["raw_book_valid"] == 1
    assert c["capture_vs_decision"] == "before_decision"
    assert c["decision_ts_source"] == "strategies.created_at(phase=T2,necessary_screen_only)"


def test_missing_decision_lineage_is_unknown_never_inferred():
    conn = _db()
    _insert_captured_row(conn, decision_at=None)
    rep = pit_evidence.verify_all(conn, "m1")
    c = rep["checks"][0]
    assert c["decision_ts"] == "UNKNOWN"
    assert c["capture_vs_decision"] == "no_decision_row"
    assert c["preliminary_pit_candidate"] is False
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
        capture_completed=NOW - timedelta(minutes=15),
    )
    # earlier T24 decision must NOT be used for the T2 capture
    _insert_decision(conn, "pt", "T24", NOW - timedelta(hours=20))
    _insert_decision(conn, "pt", "T2", NOW + timedelta(minutes=10))
    c = pit_evidence.verify_all(conn, "pt")["checks"][0]
    assert c["decision_ts_source"] == "strategies.created_at(phase=T2,necessary_screen_only)"
    assert c["capture_vs_decision"] == "before_decision"
    # two-gate contract (R2 P0): raw valid + weak screen = preliminary ONLY;
    # attempt lineage stays UNKNOWN — never a verified PIT claim
    assert c["raw_book_valid"] is True
    assert c["preliminary_pit_candidate"] is True
    assert c["attempt_lineage_verified"] == "UNKNOWN"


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
    assert c["raw_book_valid"] is False  # outside_window_early excluded
    assert c["timing_class_recomputed"] == "outside_window_early"
    assert c["timing_class_stored"] == "outside_window_early"


def test_faked_pre_decision_stored_label_rejected():
    # BLOCKER 2: stored timing_class is claims; the window is recomputed.
    # completed 3h before kickoff (outside T2 band) but stored pre_decision.
    conn = _db()
    row = _insert_captured_row(
        conn, market_id="fk", window_kind="T2",
        capture_completed=NOW - timedelta(hours=1),  # 3h lead -> outside band
    )
    conn.execute(
        "UPDATE pit_book_snapshots SET timing_class='pre_decision'"
        " WHERE market_id='fk'"
    )
    _insert_decision(conn, "fk", "T2", NOW + timedelta(minutes=5))
    c = pit_evidence.verify_all(conn, "fk")["checks"][0]
    assert any(p.startswith("timing_class_mismatch") for p in c["problems"])
    assert c["timing_class_recomputed"] == "outside_window_early"
    assert c["timing_class_stored"] == "pre_decision"  # the faked label
    assert c["raw_book_valid"] is False
    assert c["preliminary_pit_candidate"] is False


def test_same_phase_two_attempts_is_ambiguous_unknown():
    # BLOCKER 1: book captured between two T24 attempts must not be
    # timestamped by the earliest attempt's decision.
    conn = _db()
    _insert_captured_row(
        conn, market_id="amb", window_kind="T24",
        capture_completed=NOW - timedelta(minutes=15),
    )
    _insert_decision(conn, "amb", "T24", NOW - timedelta(hours=2))   # attempt A
    _insert_decision(conn, "amb", "T24", NOW + timedelta(hours=2))   # attempt B
    c = pit_evidence.verify_all(conn, "amb")["checks"][0]
    assert c["decision_ts"] == "UNKNOWN"
    assert c["capture_vs_decision"] == "multiple_strategy_rows_without_attempt_proof"
    assert c["preliminary_pit_candidate"] is False


def test_t2_two_scoped_attempts_is_ambiguous_unknown():
    conn = _db()
    _insert_captured_row(
        conn, market_id="t2a", window_kind="T2",
        capture_completed=NOW - timedelta(minutes=15),
    )
    _insert_decision(conn, "t2a", "T2", NOW - timedelta(minutes=30))
    _insert_decision(conn, "t2a", "T2", NOW + timedelta(minutes=30))
    c = pit_evidence.verify_all(conn, "t2a")["checks"][0]
    assert c["capture_vs_decision"] == "multiple_strategy_rows_without_attempt_proof"


def test_single_attempt_retry_consistent():
    # one decision row: the same book verifies deterministically twice
    conn = _db()
    _insert_captured_row(
        conn, market_id="one", window_kind="T2",
        capture_completed=NOW - timedelta(minutes=15),
    )
    _insert_decision(conn, "one", "T2", NOW + timedelta(minutes=5))
    r1 = pit_evidence.verify_all(conn, "one")["checks"][0]
    r2 = pit_evidence.verify_all(conn, "one")["checks"][0]
    assert r1 == r2 and r1["preliminary_pit_candidate"] is True
    assert r1["attempt_lineage_verified"] == "UNKNOWN"


def test_bad_capture_ts_with_good_strategy_no_crash():
    # BLOCKER 3: unparseable capture timestamps must not raise; the row
    # degrades to UNKNOWN and other rows still verify in the same run.
    conn = _db()
    _insert_captured_row(conn, market_id="bad", window_kind="T2")
    conn.execute(
        "UPDATE pit_book_snapshots SET capture_completed_at='garbage'"
        " WHERE market_id='bad'"
    )
    _insert_captured_row(
        conn, market_id="good", window_kind="T2",
        capture_completed=NOW - timedelta(minutes=15),
    )
    _insert_decision(conn, "bad", "T2", NOW + timedelta(minutes=5))
    _insert_decision(conn, "good", "T2", NOW + timedelta(minutes=5))
    conn.commit()
    rep = pit_evidence.verify_all(conn)
    by_m = {c["market_id"]: c for c in rep["checks"]}
    assert by_m["bad"]["timestamps_ok"] == "invalid_timestamps"
    assert by_m["bad"]["capture_vs_decision"] == "invalid_capture_timestamps"
    assert by_m["good"]["raw_book_valid"] is True


def test_outcome_map_wrong_keys_rejected():
    # lightweight: foo/bar/baz keys with valid token coverage must fail
    conn = _db()
    om = {
        "foo": {"yes": "1000", "no": "1001"},
        "bar": {"yes": "1002", "no": "1003"},
        "baz": {"yes": "1004", "no": "1005"},
    }
    _insert_captured_row(conn, market_id="wm", outcome_map=om, decision_at=NOW)
    c = pit_evidence.verify_all(conn, "wm")["checks"][0]
    assert c["outcome_map_ok"] == "outcome_map_keys_invalid"


def test_unknown_reason_buckets_reconcile():
    # lightweight: unknown_reasons sub-buckets must sum to the total
    conn = _db()
    _insert_captured_row(conn, market_id="u1", decision_at=None)     # no row
    _insert_captured_row(conn, market_id="u2")                        # single row
    _insert_decision(conn, "u2", "T2", NOW + timedelta(minutes=5))
    _insert_captured_row(conn, market_id="u3")                        # multi rows
    _insert_decision(conn, "u3", "T2", NOW - timedelta(minutes=5))
    _insert_decision(conn, "u3", "T2", NOW + timedelta(minutes=5))
    _insert_captured_row(conn, market_id="u4")                        # bad ts
    conn.execute(
        "UPDATE pit_book_snapshots SET capture_completed_at='xx'"
        " WHERE market_id='u4'"
    )
    _insert_decision(conn, "u4", "T2", NOW)
    conn.commit()
    rep = pit_evidence.verify_all(conn)
    buckets = rep["unknown_reasons"]
    assert sum(buckets.values()) == rep["decision_lineage_unknown"]
    assert buckets["no_decision_row"] == 1
    assert buckets["multiple_strategy_rows"] == 1
    assert buckets["invalid_capture_timestamps"] == 1


def test_unparseable_books_json_counts_in_other_unknown():
    # P2: captured row with corrupt books_json must land in a bucket so
    # sum(unknown_reasons) == decision_lineage_unknown still holds.
    import hashlib as _h
    conn = _db()
    books = _books()
    books_json = pit_evidence.canonical_json(books)
    conn.execute(
        "INSERT INTO pit_book_snapshots (market_id, event_id, window_kind,"
        " kickoff_at, capture_day, decision_cutoff_at, capture_started_at,"
        " capture_completed_at, timing_class, status, outcome_map_json,"
        " books_json, books_sha256, attempts)"
        " VALUES ('corrupt','e1','T2',?,?,?,?,?,'pre_decision','captured',?,?,?,1)",
        ((NOW + timedelta(hours=2)).isoformat(), NOW.date().isoformat(),
         (NOW - timedelta(hours=2)).isoformat(), NOW.isoformat(), NOW.isoformat(),
         pit_evidence.canonical_json(_outcome_map()),
         "{not-valid-json", _h.sha256(b"x").hexdigest()),
    )
    conn.commit()
    rep = pit_evidence.verify_all(conn, "corrupt")
    assert sum(rep["unknown_reasons"].values()) == rep["decision_lineage_unknown"]
    assert rep["unknown_reasons"]["other_unknown"] == 1
    assert rep["checks"][0]["books_sha256_ok"] == "mismatch"
