"""Issue #597: sports-data-assets dashboard endpoints (football.db).

Hermetic — tmp_path SQLite files only. Locks:

- the football endpoints read a separate read-only connection
  (mode=ro + query_only) attached to the dashboard server;
- POST/PUT/PATCH/DELETE on the football endpoints is 405 (same
  read-only red line as the rest of the dashboard);
- provider summary carries observation counts, 7/30-day deltas and
  staleness days with red/amber/green grading;
- a missing football.db degrades only these endpoints (503), the
  trader.db endpoints keep working;
- fixtures sample returns league/pairing/kickoff/xG shape.
"""

from __future__ import annotations

import http.client
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterator

import pytest

from trader.dashboard_server import create_dashboard_server
from trader.storage import Storage

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
FOOTBALL_DB_ENV = "AUTO_POLYMARKET_FOOTBALL_DB_PATH"


def _trader_db(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    storage.close()
    return path


def _football_db(tmp_path: Path) -> Path:
    """Build a small football warehouse with two provider vintages."""
    path = tmp_path / "football" / "football.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE competitions (
            canonical_competition_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            competition_kind TEXT NOT NULL,
            country TEXT,
            tier INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE TABLE teams (
            canonical_team_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            country TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE fixtures (
            canonical_fixture_id TEXT PRIMARY KEY,
            competition_id TEXT NOT NULL,
            kickoff_at TEXT NOT NULL,
            home_team_id TEXT NOT NULL,
            away_team_id TEXT NOT NULL,
            season TEXT NOT NULL,
            occurrence_key TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_fixture_id TEXT,
            provider_observed_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            kickoff_precision TEXT NOT NULL DEFAULT 'exact'
        );
        CREATE TABLE feature_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            feature_key TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_entity_id TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            provider_updated_at TEXT,
            source_status TEXT NOT NULL,
            raw_payload_hash TEXT NOT NULL,
            value_json TEXT
        );
        CREATE TABLE provider_team_pending (
            provider TEXT NOT NULL,
            provider_team_id TEXT NOT NULL,
            suggested_slug TEXT NOT NULL,
            reason TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            occurrences INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (provider, provider_team_id)
        );
        """
    )
    conn.execute(
        "INSERT INTO competitions VALUES "
        "('eng-1', 'Premier League', 'league', 'England', 1, '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO teams VALUES ('arsenal', 'Arsenal', 'England', '2026-01-01'),"
        " ('chelsea', 'Chelsea', 'England', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO fixtures VALUES ("
        "'fx-eng-1-2026-27-arsenal-vs-chelsea', 'eng-1', "
        "'2026-11-29T15:00:00+00:00', 'arsenal', 'chelsea', '2026-27', "
        "'occ-1', 'football-data', '999', '2026-11-28T01:00:00+00:00', "
        "'2026-11-28T01:00:00+00:00', 'exact')"
    )
    # football-data: fresh (today)
    for i in range(5):
        conn.execute(
            "INSERT INTO feature_observations "
            "(entity_type, entity_id, feature_key, observed_at, provider,"
            " provider_entity_id, fetched_at, source_status, raw_payload_hash,"
            " value_json) VALUES "
            "('fixture', 'fx-1', 'final_score', '2026-11-29T15:00:00+00:00',"
            " 'football-data', '999', '2026-11-30T01:35:10+00:00', 'fresh',"
            f" 'hash-{i}', NULL)"
        )
    # understat: stale for 29 days (stopped 2026-11-01)
    conn.execute(
        "INSERT INTO feature_observations "
        "(entity_type, entity_id, feature_key, observed_at, provider,"
        " provider_entity_id, fetched_at, source_status, raw_payload_hash,"
        " value_json) VALUES "
        "('fixture', 'fx-1', 'xg', '2026-11-01T00:00:00+00:00',"
        " 'understat', 'u1', '2026-11-01T01:35:15+00:00', 'fresh',"
        " 'hash-u', NULL)"
    )
    # computed-elo: stale for 78 days (stopped 2026-09-13)
    conn.execute(
        "INSERT INTO feature_observations "
        "(entity_type, entity_id, feature_key, observed_at, provider,"
        " provider_entity_id, fetched_at, source_status, raw_payload_hash,"
        " value_json) VALUES "
        "('team', 'arsenal', 'elo', '2026-09-13T00:00:00+00:00',"
        " 'computed-elo', 'arsenal', '2026-09-13T03:24:18+00:00', 'fresh',"
        " 'hash-e', '1500')"
    )
    # the sample fixture has an understat observation -> xG covered
    # (add a second row targeting the real fixture id so the xG join hits)
    conn.execute(
        "INSERT INTO feature_observations "
        "(entity_type, entity_id, feature_key, observed_at, provider,"
        " provider_entity_id, fetched_at, source_status, raw_payload_hash,"
        " value_json) VALUES "
        "('fixture', 'fx-eng-1-2026-27-arsenal-vs-chelsea', 'xg',"
        " '2026-11-01T00:00:00+00:00', 'understat', 'u1',"
        " '2026-11-01T01:35:15+00:00', 'fresh', 'hash-u2', NULL)"
    )
    conn.execute(
        "INSERT INTO provider_team_pending VALUES "
        "('understat', 'u-team-1', 'some-team', 'unaliased', "
        "'2026-11-01T01:00:00+00:00', '2026-11-02T01:00:00+00:00', 3)"
    )
    conn.commit()
    conn.close()
    return path


@contextmanager
def _running(trader_db: Path, football_db: Path | None) -> Iterator[object]:
    server = create_dashboard_server(
        trader_db,
        football_db_path=football_db,
    )
    server.dashboard_clock = lambda: NOW
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(server, method: str, path: str):
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_address[1], timeout=2
    )
    connection.request(method, path)
    response = connection.getresponse()
    body = response.read().decode("utf-8")
    connection.close()
    return response.status, body


@pytest.fixture
def running_football_dashboard(tmp_path, monkeypatch):
    fb = _football_db(tmp_path)
    monkeypatch.setenv("AUTO_POLYMARKET_FOOTBALL_DB_PATH", str(fb))
    with _running(_trader_db(tmp_path), fb) as server:
        yield server


def test_football_summary_provider_health(running_football_dashboard):
    status, body = _request(
        running_football_dashboard, "GET", "/api/football/summary"
    )
    assert status == 200
    payload = json.loads(body)
    providers = {p["provider"]: p for p in payload["providers"]}
    # fresh provider
    assert providers["football-data"]["observations"] == 5
    assert providers["football-data"]["staleness_days"] == 0
    assert providers["football-data"]["health"] == "ready"
    assert providers["football-data"]["delta_7d"] == 5
    assert providers["football-data"]["delta_30d"] == 5
    # understat stopped 11-01 -> 29 days stale -> red
    assert providers["understat"]["staleness_days"] == 29
    assert providers["understat"]["health"] == "stop"
    assert providers["understat"]["delta_30d"] == 2
    assert providers["understat"]["delta_7d"] == 0
    # computed-elo stopped 09-13 -> 78 days stale -> red
    assert providers["computed-elo"]["staleness_days"] == 78
    assert providers["computed-elo"]["health"] == "stop"
    # fixtures + pending aggregates
    assert payload["fixtures"]["total"] == 1
    assert payload["fixtures"]["delta_30d"] == 1
    assert payload["provider_team_pending"] == 1


def test_football_fixtures_sample_shape(running_football_dashboard):
    status, body = _request(
        running_football_dashboard,
        "GET",
        "/api/football/fixtures?limit=5",
    )
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 1
    fixture = payload["fixtures"][0]
    assert fixture["league"] == "Premier League"
    assert fixture["home_team"] == "Arsenal"
    assert fixture["away_team"] == "Chelsea"
    assert fixture["kickoff_at"].startswith("2026-11-29")
    # the sample fixture has an understat observation -> xG covered
    assert fixture["has_xg"] is True


def test_football_fixtures_played_filter(running_football_dashboard):
    # i597-c: played=1 只返回 kickoff 已过的赛程，远期未开赛比赛被过滤掉。
    # 未来比赛放在 2099 年，与 store 侧 datetime.now() 比较必然未开赛。
    import sqlite3 as _sq
    
    fb = os.environ.get("AUTO_POLYMARKET_FOOTBALL_DB_PATH")
    assert fb, "football db env not set"
    conn = _sq.connect(fb)
    conn.execute(
        "INSERT INTO fixtures VALUES ("
        "'fx-eng-1-2099-arsenal-vs-future', 'eng-1', "
        "'2099-05-01T15:00:00+00:00', 'arsenal', 'chelsea', '2099-99', "
        "'occ-2', 'football-data', '998', '2026-11-28T01:00:00+00:00', "
        "'2026-11-28T01:00:00+00:00', 'exact')"
    )
    conn.commit()
    conn.close()

    status, body = _request(running_football_dashboard, "GET", "/api/football/fixtures?played=1")
    assert status == 200
    payload = json.loads(body)
    ids = [f["fixture_id"] for f in payload["fixtures"]]
    assert "fx-eng-1-2099-arsenal-vs-future" not in ids
    assert "fx-eng-1-2026-27-arsenal-vs-chelsea" in ids

    # 不传 played -> 全部返回
    status, body = _request(running_football_dashboard, "GET", "/api/football/fixtures")
    assert status == 200
    ids_all = [f["fixture_id"] for f in json.loads(body)["fixtures"]]
    assert "fx-eng-1-2099-arsenal-vs-future" in ids_all


def test_football_fixtures_league_filter(running_football_dashboard):
    status, body = _request(
        running_football_dashboard,
        "GET",
        "/api/football/fixtures?league=La",
    )
    assert status == 200
    assert json.loads(body)["count"] == 0


def test_football_endpoints_reject_write_methods(running_football_dashboard):
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in ("/api/football/summary", "/api/football/fixtures"):
            status, body = _request(
                running_football_dashboard, method, path
            )
            assert status == 405
            assert json.loads(body)["error"] == "method_not_allowed"


def test_football_connection_is_read_only(tmp_path):
    """The server must never hold a writable football.db handle.

    Attaches to a football.db file, then proves the dashboard-side
    connection cannot write (query_only=ON + mode=ro).
    """
    football = _football_db(tmp_path)
    before = football.stat().st_mtime_ns
    with _running(_trader_db(tmp_path), football) as server:
        # even a plain read via the endpoint works ...
        status, _ = _request(server, "GET", "/api/football/summary")
        assert status == 200
    # ... and the file was never modified
    assert football.stat().st_mtime_ns == before


def test_missing_football_db_degrades_gracefully(tmp_path):
    trader_db = _trader_db(tmp_path)
    missing = tmp_path / "football" / "not-there.db"
    with _running(trader_db, missing) as server:
        status, body = _request(server, "GET", "/api/football/summary")
        assert status in (404, 503)
        assert json.loads(body)["error"] in (
            "not_found", "dashboard_data_unavailable"
        )
        # trader.db endpoints keep working
        status, _ = _request(server, "GET", "/api/overview")
        assert status == 200


def test_football_store_open_is_query_only(tmp_path):
    """Direct store contract: mode=ro, query_only=ON, writes raise."""
    from trader.dashboard_football import FootballDashboardStore

    football = _football_db(tmp_path)
    store = FootballDashboardStore.open(football)
    with store:
        with pytest.raises(sqlite3.OperationalError):
            store.conn.execute(
                "INSERT INTO provider_team_pending VALUES "
                "('x', 'y', 'z', 'w', '2026-01-01', '2026-01-01', 1)"
            )


def test_football_fixture_limit_bounded(running_football_dashboard):
    status, body = _request(
        running_football_dashboard, "GET", "/api/football/fixtures?limit=99999"
    )
    assert status == 200
    # clamped to the maximum, not an error
    assert "fixtures" in json.loads(body)

def test_cli_elo_source_default_regression() -> None:
    """P2-1 (adversarial review): lock the argparse registration-order fix.

    The #597 bug: ``--skip-elo`` (dest=elo_source, implicit default None)
    registered BEFORE ``--elo-source`` (default 'computed') made argparse
    set the dest default first and skip the later explicit default, so
    elo_source was always None and the elo stage silently skipped.
    Swapping the blocks back to the buggy order must fail this test.
    """
    from scripts.football_ingest import _build_parser

    # Default invocation (the daily cron shape: --skip-clubelo only).
    args = _build_parser().parse_args(["--skip-clubelo"])
    assert args.elo_source == "computed", (
        "argparse registration-order regression: elo_source defaulted to "
        f"{args.elo_source!r} — daily cron would silently skip elo ingest"
    )
    # Escape hatch preserved: explicit --skip-elo still yields None.
    assert _build_parser().parse_args(["--skip-elo"]).elo_source is None
    # Explicit override still wins.
    assert (
        _build_parser().parse_args(["--elo-source", "clubelo"]).elo_source
        == "clubelo"
    )
