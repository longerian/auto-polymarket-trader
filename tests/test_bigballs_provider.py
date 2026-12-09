"""Issue #597: BigBallsData provider contract tests (hermetic, no network)."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, ".")
from trader.football.providers import bigballs
from trader.football.warehouse import FootballWarehouse


def _warehouse(tmp_path):
    path = tmp_path / "wh.db"
    wh = FootballWarehouse.open(path)
    # open() auto-migrates

    return wh


MATCHES_PAYLOAD = {
    "data": [
        {
            "id": "m-1",
            "sport": "football",
            "league": "EPL",
            "home": {"id": "h1", "name": "Arsenal"},
            "away": {"id": "a1", "name": "Chelsea"},
            "kickoff_utc": "2026-11-29T16:30:00.000Z",
            "status": "finished",
            "score": {"home": 2, "away": 2},
        },
        {
            "id": "m-2",
            "home": {"id": "h2", "name": "Liverpool"},
            "away": {"id": "a2", "name": "Everton"},
            "kickoff_utc": "2027-01-02T15:00:00.000Z",
            "status": "scheduled",
            "score": None,
        },
    ]
}

STATS_PAYLOAD = {
    "data": {
        "home": {"team_name": "Arsenal", "total_shots": 13, "shots_on_target": 5, "ball_possession": 56},
        "away": {"team_name": "Chelsea", "total_shots": 15, "shots_on_target": 5, "ball_possession": 44},
    },
    "meta": {"available": True},
}

def _eleven(prefix, name):
    return [
        {
            "player_id": f"{prefix}{i}",
            "name": f"{name} P{i}",
            "position": "M",
            "jersey_number": i + 1,
            "starter": True,
        }
        for i in range(11)
    ]


LINEUPS_PAYLOAD = {
    # i603 P1-1: lineups must carry a full starting XI per side to be
    # recorded — partial lineups are refused (was 1 row per side, an
    # artifact of the old no-validation contract).
    "data": {
        "home": _eleven("h", "Arsenal"),
        "away": _eleven("a", "Chelsea"),
    },
    "meta": {"available": True},
}


def _fetch_stub(url, **kwargs):
    """Transport stub routing /matches, /statistics, /lineups."""
    if "/matches?" in url:
        return json.dumps(MATCHES_PAYLOAD).encode()
    if "/statistics" in url:
        return json.dumps(STATS_PAYLOAD).encode()
    if "/lineups" in url:
        return json.dumps(LINEUPS_PAYLOAD).encode()
    raise AssertionError(f"unexpected url {url}")


def test_parse_matches(tmp_path):
    events = bigballs._parse_matches(json.dumps(MATCHES_PAYLOAD))
    assert len(events) == 2
    assert events[0]["score"] == {"home_goals": 2, "away_goals": 2}
    assert events[1]["score"] is None


def test_ingest_day(tmp_path, monkeypatch):
    wh = _warehouse(tmp_path)
    payload = json.dumps(MATCHES_PAYLOAD).encode()
    # stub the enrichment fetchers (avoid network in tests)
    # monkeypatch (NOT direct assignment): a bare module-attribute
    # assignment leaks across tests and silently reroutes other
    # tests' transport injections (caught by the i603 merge test).
    monkeypatch.setattr(
        bigballs, "_fetch_stats",
        lambda mid, **kw: (STATS_PAYLOAD["data"]["home"], STATS_PAYLOAD["data"]["away"]),
    )
    monkeypatch.setattr(
        bigballs, "_fetch_lineups", lambda mid, **kw: LINEUPS_PAYLOAD["data"]
    )
    outcome = bigballs.ingest_bigballs_day(
        wh,
        payload,
        competition="eng.1",
        date="2026-11-29",
        api_key="test-key",
        fetched_at="2026-12-01T12:00:00+00:00",
        now="2026-12-01T12:00:00+00:00",
    )
    assert outcome.status == "fresh"
    assert outcome.fixtures_written == 2
    assert outcome.observations_recorded == 3  # final_score + team_stats + lineups
    rows = wh.conn.execute(
        "SELECT feature_key FROM feature_observations WHERE provider='bigballs-data' ORDER BY feature_key"
    ).fetchall()
    assert [r[0] for r in rows] == ["final_score", "lineups", "team_stats"]
    # unplayed fixture has NO observation (never fabricated)
    cnt = wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations WHERE provider_entity_id='m-2'"
    ).fetchone()[0]
    assert cnt == 0


def test_resolve_key_fail_closed():
    try:
        bigballs.resolve_api_key(env={})
        raise AssertionError("should have raised")
    except bigballs.BigBallsSecretMissingError:
        pass


def test_unknown_competition_fails():
    try:
        bigballs.BIGBALLS_COMPETITIONS["xxx.9"]
        raise AssertionError("should have raised")
    except KeyError:
        pass


def test_matches_url_requires_iso_date():
    """#597: BigBalls /v1/matches only accepts ISO YYYY-MM-DD (400 otherwise)."""
    url = bigballs.matches_url("EPL", "2026-12-03")
    assert "date=2026-12-03" in url
