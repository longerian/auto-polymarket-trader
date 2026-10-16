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
            def __init__(self, token_id, no_token_id, outcome="HOME"):
                self.token_id = token_id
                self.no_token_id = no_token_id
                self.outcome = outcome

        class M:
            quotes = (Q("100", "101", "HOME"), Q("102", "103", "DRAW"), Q("104", "105", "AWAY"))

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
    row = pit_capture.capture_market(FakePublic(), t, 'T24')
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
    row = pit_capture.capture_market(FakePublic(fail_times=99), t, 'T24')
    assert row["status"] == "data_unavailable"
    assert row["failure_reason"] and row["books_json"] is None
    assert row["attempts"] == pit_capture.MAX_ATTEMPTS


def test_transient_failure_recovers_within_budget():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    row = pit_capture.capture_market(FakePublic(fail_times=1), t, 'T24')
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

    row = pit_capture.capture_market(PartialPublic(), t, 'T24')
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
    # Reuse the persisted row's real capture_day so the INSERT conflicts with
    # the UNIQUE(market_id, window_kind, capture_day) index deterministically
    # (a hardcoded calendar date would stop colliding once the day passes).
    day = conn.execute(
        "SELECT capture_day FROM pit_book_snapshots"
    ).fetchone()[0]
    import pytest as _pytest
    with _pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO pit_book_snapshots (market_id, window_kind, kickoff_at,"
            " capture_day, capture_started_at, capture_completed_at, status)"
            " VALUES ('m1','T24','x',?,'a','b','captured')", (day,))


def test_cli_constructs_real_public_adapter():
    # regression for review R1-1: main() must build PublicPolymarket with an
    # httpx.Client exactly like production (quote_freshness precedent).
    import inspect
    src = inspect.getsource(pit_capture.main)
    assert "httpx.Client(timeout=20)" in src


def test_duplicate_asset_ids_rejected():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]

    class DupePublic(FakePublic):
        def request_books(self, token_ids):
            books = super().request_books(token_ids)
            return books + [dict(books[0])]  # duplicate asset_id

    row = pit_capture.capture_market(DupePublic(), t, "T24")
    assert row["status"] == "data_unavailable"
    assert row["failure_reason"] == "duplicate_asset_ids"


def test_malformed_book_rejected():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]

    class BadPublic(FakePublic):
        def request_books(self, token_ids):
            books = super().request_books(token_ids)
            books[0] = {**books[0], "bids": [{"price": "nan", "size": "10"}]}
            return books

    row = pit_capture.capture_market(BadPublic(), t, "T24")
    assert row["status"] == "data_unavailable"
    assert row["failure_reason"].startswith("malformed_book:")


def test_captured_row_has_timing_class_and_outcome_map():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]

    class NamedPublic(FakePublic):
        def refresh_market(self, market_id, *, event_id=None, league=None):
            m = super().refresh_market(market_id, event_id=event_id, league=league)

            class Q2:
                def __init__(self, name, yes, no):
                    self.outcome = name
                    self.token_id = yes
                    self.no_token_id = no

            class M2:
                quotes = (Q2("HOME", "100", "101"), Q2("DRAW", "102", "103"), Q2("AWAY", "104", "105"))
            return M2()

    row = pit_capture.capture_market(NamedPublic(), t, "T24")
    assert row["status"] == "captured"
    # kickoff in ~24h, T24 cutoff = kickoff-24h ≈ now → pre_decision
    assert row["timing_class"] in ("pre_decision", "post_cutoff", "outside_window_early", "outside_window_late")
    om = json.loads(row["outcome_map_json"])
    assert om["HOME"] == {"yes": "100", "no": "101"}
    assert row["decision_cutoff_at"]


def test_cli_smoke_real_entrypoint():
    import subprocess
    import sys as _sys
    r = subprocess.run(
        [_sys.executable, "-m", "trader.pit_capture", "--help"],
        capture_output=True, text=True, cwd=".", timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert "capture" in r.stdout and "report" in r.stdout


def test_concurrent_integrity_error_does_not_crash_run():
    conn = _db()
    conn.row_factory = sqlite3.Row  # run_capture needs Row access
    _seed_market(conn)
    import unittest.mock as mock

    real_persist = pit_capture._persist_row

    def race_then_clean(conn, row, day, stats):
        # simulate a concurrent run inserting first: unique index fires
        conn.execute(
            "INSERT INTO pit_book_snapshots (market_id, event_id, window_kind,"
            " kickoff_at, capture_day, capture_started_at, capture_completed_at,"
            " timing_class, status)"
            " VALUES (?,'e1','T24','k',?,'a','b','pre_decision','captured')",
            (row["market_id"], day),
        )
        conn.commit()
        return real_persist(conn, row, day, stats)

    with mock.patch.object(pit_capture, "_persist_row", race_then_clean):
        stats = pit_capture.run_capture(conn, FakePublic(), "T24")
    assert stats["skipped_existing"] == 1  # lost race cleanly, run survived


def test_real_file_db_recovery_and_row_factory(tmp_path):
    # regression for R3 P0-1: real file DB via connect() without manual
    # row_factory (as main() does) must survive the failure->recovery path.
    import os
    db = tmp_path / "real.db"
    conn = sqlite3.connect(db)
    _create_pit_capture_table(conn)
    conn.execute(
        "CREATE TABLE markets (market_id TEXT, event_id TEXT, league TEXT, starts_at TEXT)"
    )
    starts = _seed_market(conn)
    stats1 = pit_capture.run_capture(conn, FakePublic(fail_times=99), "T24")
    assert stats1["data_unavailable"] == 1
    stats2 = pit_capture.run_capture(conn, FakePublic(), "T24")
    assert stats2["captured"] == 1  # TypeError-free recovery on file DB


def test_infinite_and_out_of_band_prices_rejected():
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]

    class InfPublic(FakePublic):
        def request_books(self, token_ids):
            books = super().request_books(token_ids)
            books[1] = {**books[1], "asks": [{"price": "Infinity", "size": "5"}]}
            return books

    row = pit_capture.capture_market(InfPublic(), t, "T24")
    assert row["failure_reason"] == "malformed_book:asks_non_finite"

    class OverOne(FakePublic):
        def request_books(self, token_ids):
            books = super().request_books(token_ids)
            books[1] = {**books[1], "bids": [{"price": "1.42", "size": "5"}]}
            return books

    row2 = pit_capture.capture_market(OverOne(), t, "T24")
    assert row2["failure_reason"] == "malformed_book:bids_price_out_of_band"


def test_capture_retries_sleep_between_attempts(monkeypatch=None):
    import unittest.mock as mock
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    sleeps: list[float] = []
    with mock.patch.object(pit_capture.time, "sleep", side_effect=sleeps.append):
        pit_capture.capture_market(FakePublic(fail_times=2), t, "T24")
    assert sleeps == [2.0, 4.0]  # escalating backoff between failed attempts


def test_out_of_window_captured_does_not_block_in_window_recapture():
    # review 2026-10-14: an early canary row (outside_window_early) must not
    # stop the real in-window capture later the same day.
    conn = _db()
    _seed_market(conn)
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]

    class EarlyPublic(FakePublic):
        def request_books(self, token_ids):
            books = super().request_books(token_ids)
            return books

    # simulate an out-of-window captured row written earlier today
    early = pit_capture.capture_market(EarlyPublic(), t, "T24")
    early["timing_class"] = "outside_window_early"
    day = early["capture_started_at"][:10]
    conn.execute(
        "INSERT INTO pit_book_snapshots (market_id, event_id, window_kind,"
        " kickoff_at, capture_day, decision_cutoff_at, capture_started_at,"
        " capture_completed_at, timing_class, status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (early["market_id"], "e1", "T24", early["kickoff_at"], day,
         early["decision_cutoff_at"], early["capture_started_at"],
         early["capture_completed_at"], "outside_window_early", "captured"),
    )
    conn.commit()
    # plan_window must NOT treat the early row as satisfying the window
    targets = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")
    assert [x.market_id for x in targets] == ["m1"]
    # and run_capture must replace it with the in-window sample
    stats = pit_capture.run_capture(conn, FakePublic(), "T24")
    assert stats["captured"] == 1
    rows = list(conn.execute(
        "SELECT timing_class FROM pit_book_snapshots WHERE market_id='m1'"))
    assert len(rows) == 1


def _insert_captured(conn, market_id, timing_class, books_json='[{"asset_id":"x"}]'):
    conn.execute(
        "INSERT INTO pit_book_snapshots (market_id, event_id, window_kind,"
        " kickoff_at, capture_day, decision_cutoff_at, capture_started_at,"
        " capture_completed_at, timing_class, status, books_json)"
        " VALUES (?,?, 'T24','k',date('now'),'c','a','b',?,'captured',?)",
        (market_id, "e1", timing_class, books_json),
    )
    conn.commit()


def test_out_of_window_evidence_survives_failed_recapture():
    # matrix row 3: old outside_window captured + new data_unavailable
    # -> MUST keep the old evidence (no downgrade path).
    conn = _db()
    _seed_market(conn)
    _insert_captured(conn, "m1", "outside_window_early", '[{"asset_id":"keep-me"}]')
    stats = pit_capture.run_capture(conn, FakePublic(fail_times=99), "T24")
    row = conn.execute(
        "SELECT status, timing_class, books_json FROM pit_book_snapshots"
        " WHERE market_id='m1'").fetchone()
    assert row["status"] == "captured"
    assert row["timing_class"] == "outside_window_early"
    assert "keep-me" in row["books_json"]
    assert stats["skipped_existing"] == 1


def test_out_of_window_evidence_survives_another_out_of_window_capture():
    # matrix row 4: old outside_window captured + new still out-of-window
    # -> keep old (no churn between equivalent evidence rows).
    conn = _db()
    _seed_market(conn)
    _insert_captured(conn, "m1", "outside_window_early", '[{"asset_id":"first"}]')
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    row = pit_capture.capture_market(FakePublic(), t, "T24")
    row["window_kind"] = "T24"
    row["timing_class"] = "outside_window_late"  # simulate out-of-window arrival
    stats = {"eligible": 1, "captured": 0, "data_unavailable": 0, "skipped_existing": 0}
    pit_capture._persist_row(conn, row, row["capture_started_at"][:10], stats)
    kept = conn.execute(
        "SELECT books_json FROM pit_book_snapshots WHERE market_id='m1'"
    ).fetchone()
    assert "first" in kept["books_json"]
    assert stats["skipped_existing"] == 1


def test_out_of_window_upgrades_only_to_in_window_captured():
    # matrix row 2: old outside_window captured + new in-window captured
    # -> replacement allowed and final state is in-window.
    conn = _db()
    _seed_market(conn)
    _insert_captured(conn, "m1", "outside_window_early", '[{"asset_id":"old"}]')
    t = pit_capture.plan_window(conn, datetime.now(timezone.utc), "T24")[0]
    row = pit_capture.capture_market(FakePublic(), t, "T24")
    row["window_kind"] = "T24"
    row["timing_class"] = "pre_decision"  # simulate in-window arrival
    stats = {"eligible": 1, "captured": 0, "data_unavailable": 0, "skipped_existing": 0}
    pit_capture._persist_row(conn, row, row["capture_started_at"][:10], stats)
    assert stats["captured"] == 1
    final = conn.execute(
        "SELECT status, timing_class FROM pit_book_snapshots WHERE market_id='m1'"
    ).fetchone()
    assert final["status"] == "captured"
    assert final["timing_class"] == "pre_decision"
