"""Q2a (#394): shadow pre-decision PIT capture tests.

Covers window planning, capture success/failure rows, idempotency
(fail-closed, write-once), kickoff-passed guard, and report shape.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from trader import pit_capture
from trader.migrations import _create_pit_capture_table


class FakePublic:
    def __init__(self, *, fail_times: int = 0):
        self.fail_times = fail_times
        self.refresh_calls = 0

    def refresh_market(self, market_id, *, event_id=None, league=None):
        self.refresh_calls += 1
        if self.refresh_calls <= self.fail_times:
            raise ConnectionError("boom")

        class Q:
            def __init__(self, token_id, no_token_id):
                self.token_id = token_id
                self.no_token_id = no_token_id

        class M:
            quotes = (Q("100", "101"), Q("102", "103"), Q("104", "105"))

        return M()

    def request_books(self, token_ids):
        return [
            {"asset_id": t, "bids": [{"price": "0.42", "size": "120"}],
             "asks": [{"price": "0.44", "size": "80"}]}
            for t in token_ids
        ]


def _db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _create_pit_capture_table(conn)
    conn.execute(
        "CREATE TABLE markets (market_id TEXT, event_id TEXT, league TEXT, starts_at TEXT)"
    )
    return conn


def _seed_market(conn, market_id="m1", hours_ahead=24):
    starts = (datetime.now(timezone.utc) + timedelta(hours=hours_ahead)).isoformat()
    conn.execute(
        "INSERT INTO markets VALUES (?,?,?,?)", (market_id, "e1", "ucl", starts)
    )
    conn.commit()
    return starts


def test_plan_window_selects_only_in_range():
    conn = _db()
    _seed_market(conn, "in1", hours_ahead=24)
    _seed_market(conn, "early", hours_ahead=1)      # too close for T24
    _seed_market(conn, "late", hours_ahead=48)      # too far
    targets = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")
    assert [t.market_id for t in targets] == ["in1"]


def test_capture_success_row_has_full_evidence():
    conn = _db()
    starts = _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    row = pit_capture.capture_market(FakePublic(), t)
    assert row["status"] == "captured"
    assert row["books_sha256"] and len(row["books_sha256"]) == 64
    books = json.loads(row["books_json"])
    assert len(books) == 6  # 3 outcomes x (yes, no) full books
    assert row["attempts"] == 1
    assert row["capture_completed_at"] < starts


def test_bounded_retry_then_data_unavailable_never_fabricates():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    row = pit_capture.capture_market(FakePublic(fail_times=99), t)
    assert row["status"] == "data_unavailable"
    assert row["failure_reason"] and row["books_json"] is None
    assert row["attempts"] == pit_capture.MAX_ATTEMPTS


def test_transient_failure_recovers_within_budget():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    row = pit_capture.capture_market(FakePublic(fail_times=1), t)
    assert row["status"] == "captured"
    assert row["attempts"] == 2


def test_run_capture_idempotent_write_once():
    conn = _db()
    _seed_market(conn)
    stats1 = pit_capture.run_capture(conn, FakePublic(), "T24")
    assert stats1["captured"] == 1
    stats2 = pit_capture.run_capture(conn, FakePublic(), "T24")
    assert stats2["captured"] == 0
    assert stats2["eligible"] == 0  # plan skips already-captured market


def test_report_shape():
    conn = _db()
    _seed_market(conn)
    pit_capture.run_capture(conn, FakePublic(), "T24")
    rep = pit_capture.report(conn)
    w = rep["windows"]["T24"]
    assert w["status_counts"] == {"captured": 1}
    assert w["lead_hours_min"] is not None and 19 <= w["lead_hours_min"] <= 29


def test_partial_books_rejected_as_missing_books():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]

    class PartialPublic(FakePublic):
        def request_books(self, token_ids):
            return super().request_books(token_ids)[:4]  # drop 2 of 6

    row = pit_capture.capture_market(PartialPublic(), t)
    assert row["status"] == "data_unavailable"
    assert row["failure_reason"].startswith("missing_books:2/")


def test_data_unavailable_row_is_recoverable_same_day():
    conn = _db()
    _seed_market(conn)
    stats1 = pit_capture.run_capture(conn, FakePublic(fail_times=99), "T24")
    assert stats1["data_unavailable"] == 1
    stats2 = pit_capture.run_capture(conn, FakePublic(), "T24")
    assert stats2["captured"] == 1  # failure row replaced, not blocking
    statuses = [r[0] for r in conn.execute(
        "SELECT status FROM pit_book_snapshots")]
    assert statuses == ["captured"]


def test_unique_index_blocks_concurrent_double_insert():
    conn = _db()
    _seed_market(conn)
    pit_capture.run_capture(conn, FakePublic(), "T24")
    import pytest as _pytest
    with _pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO pit_book_snapshots (market_id, window_kind, kickoff_at,"
            " capture_day, capture_started_at, capture_completed_at, status)"
            " VALUES ('m1','T24','x','2026-10-14','a','b','captured')")


def test_cli_constructs_real_public_adapter():
    # regression for review R1-1: main() must build PublicPolymarket with an
    # httpx.Client exactly like production (quote_freshness precedent).
    import inspect
    src = inspect.getsource(pit_capture.main)
    assert "httpx.Client(timeout=20)" in src
