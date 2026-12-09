"""#603 tests: BigBallsData pre-match lineups window (rt-supply)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from bigballs_lineups_window import (  # noqa: E402
    TIER_LIMIT,
    bigballs_match_id_for,
    has_fresh_bigballs_lineups_today,
    run_window,
    select_window_targets,
)
from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers.bigballs import PROVIDER
from trader.football.warehouse import FootballWarehouse

NOW = "2026-12-09T19:30:00+00:00"  # 27.5h before kickoff
KICKOFF_SOON = "2026-12-09T20:30:00+00:00"  # 60min after NOW
KICKOFF_FAR = "2026-12-12T20:00:00+00:00"


def _players(starter_count=11, bench=2):
    players = []
    for i in range(starter_count):
        players.append(
            {
                "player_id": f"p{i}",
                "name": f"P{i}",
                "jersey_number": i + 1,
                "position": "M",
                "starter": True,
            }
        )
    for i in range(bench):
        players.append({"player_id": f"b{i}", "name": f"B{i}", "starter": False})
    return players


LINEUPS_OK = {"home": _players(), "away": _players()}


def _seed_warehouse(tmp_path, kickoffs=(KICKOFF_SOON, KICKOFF_FAR)):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    comp = canonical_competition_id(country="eng", tier=1)
    wh.upsert_competition(comp, "epl", kind="league", country="eng", tier=1, now=NOW)
    fixtures = []
    for idx, kickoff in enumerate(kickoffs):
        home = canonical_team_id(f"Home{idx} FC")
        away = canonical_team_id(f"Away{idx} FC")
        wh.upsert_team(home, f"Home{idx} FC", "england", now=NOW)
        wh.upsert_team(away, f"Away{idx} FC", "england", now=NOW)
        fid = canonical_fixture_id(
            comp, home, away, season="2026-2027", occurrence_key="league"
        )
        wh.upsert_fixture(
            fid, comp, kickoff, home, away,
            provider="bigballs-data",
            provider_fixture_id=f"m{idx}",
            provider_observed_at=NOW,
            now=NOW, season="2026-2027", occurrence_key="league",
        )
        fixtures.append(fid)
    return wh, fixtures


def test_targets_only_inside_window(tmp_path):
    wh, fixtures = _seed_warehouse(tmp_path)
    targets = select_window_targets(wh, now_utc=NOW)
    assert targets == [fixtures[0]]


def test_no_alias_is_skipped(tmp_path):
    wh, fixtures = _seed_warehouse(tmp_path)
    summary = run_window(wh, now=NOW, api_key="k")
    assert summary["skipped_no_alias"] == 1
    assert summary["attempted"] == 0


def test_happy_path_records_pit_observation(tmp_path, monkeypatch):
    wh, fixtures = _seed_warehouse(tmp_path)
    wh.alias_fixture(PROVIDER, "m0", fixtures[0])

    import bigballs_lineups_window as blw

    def fake_fetch(match_id, *, api_key, fetch=None):
        assert match_id == "m0"
        return LINEUPS_OK

    monkeypatch.setattr(blw, "_fetch_lineups", fake_fetch)
    summary = run_window(wh, now=NOW, api_key="k")
    assert summary["successful"] == 1
    row = wh.conn.execute(
        """SELECT observed_at, fetched_at, source_status, value_json
        FROM feature_observations
        WHERE feature_key='lineups' AND entity_id=?""",
        (fixtures[0],),
    ).fetchone()
    assert row[0] == NOW  # PIT-honest: fetch time, not kickoff
    assert row[1] == NOW
    assert row[2] == "fresh"
    value = json.loads(row[3])
    assert value["home"]["team"] == "Home0 FC"
    assert value["away"]["team"] == "Away0 FC"
    assert value["home"]["starters"][0]["player"] == "P0"
    assert len(value["home"]["starters"]) == 11


def test_dedup_skips_second_run(tmp_path, monkeypatch):
    wh, fixtures = _seed_warehouse(tmp_path)
    wh.alias_fixture(PROVIDER, "m0", fixtures[0])

    calls = {"n": 0}
    import bigballs_lineups_window as blw

    def fake_fetch(match_id, *, api_key, fetch=None):
        calls["n"] += 1
        return LINEUPS_OK

    monkeypatch.setattr(blw, "_fetch_lineups", fake_fetch)
    run_window(wh, now=NOW, api_key="k")
    run_window(wh, now=NOW, api_key="k")
    assert calls["n"] == 1


def test_not_published_records_unavailable_and_retries(tmp_path, monkeypatch):
    wh, fixtures = _seed_warehouse(tmp_path)
    wh.alias_fixture(PROVIDER, "m0", fixtures[0])
    import bigballs_lineups_window as blw

    monkeypatch.setattr(
        blw, "_fetch_lineups", lambda mid, *, api_key, fetch=None: None
    )
    s1 = run_window(wh, now=NOW, api_key="k")
    assert s1["successful"] == 0
    row = wh.conn.execute(
        """SELECT source_status FROM feature_observations
        WHERE feature_key='lineups' AND entity_id=?""",
        (fixtures[0],),
    ).fetchone()
    assert row[0] == "unavailable"
    # unavailable does NOT dedup: a later tick retries (call again)
    monkeypatch.setattr(
        blw, "_fetch_lineups", lambda mid, *, api_key, fetch=None: LINEUPS_OK
    )
    s2 = run_window(wh, now=NOW, api_key="k")
    assert s2["successful"] == 1


def test_partial_lineup_refused(tmp_path, monkeypatch):
    wh, fixtures = _seed_warehouse(tmp_path)
    wh.alias_fixture(PROVIDER, "m0", fixtures[0])
    partial = {"home": _players(starter_count=9), "away": _players()}
    import bigballs_lineups_window as blw

    monkeypatch.setattr(
        blw, "_fetch_lineups", lambda mid, *, api_key, fetch=None: partial
    )
    summary = run_window(wh, now=NOW, api_key="k")
    assert summary["failed"] == 1
    assert summary["successful"] == 0
    assert has_fresh_bigballs_lineups_today(wh, fixtures[0], NOW) is False


def test_missing_key_records_unavailable(tmp_path):
    wh, fixtures = _seed_warehouse(tmp_path)
    wh.alias_fixture(PROVIDER, "m0", fixtures[0])
    summary = run_window(wh, now=NOW, api_key=None)
    assert "unavailable" in summary["status"]
    row = wh.conn.execute(
        """SELECT source_status FROM feature_observations
        WHERE feature_key='lineups' AND entity_id=?""",
        (fixtures[0],),
    ).fetchone()
    assert row[0] == "unavailable"


def test_fetch_exception_isolated(tmp_path, monkeypatch):
    wh, fixtures = _seed_warehouse(tmp_path)
    wh.alias_fixture(PROVIDER, "m0", fixtures[0])
    import bigballs_lineups_window as blw

    def boom(mid, *, api_key, fetch=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(blw, "_fetch_lineups", boom)
    summary = run_window(wh, now=NOW, api_key="k")
    assert summary["failed"] == 1
    assert summary["status"] == "ok"  # never aborts


def test_tier_limit_bounds_spend(tmp_path, monkeypatch):
    kickoffs = tuple(
        (datetime.fromisoformat(NOW) + timedelta(minutes=30 + i * 5)).isoformat()
        for i in range(10)
    )
    wh, fixtures = _seed_warehouse(tmp_path, kickoffs=kickoffs)
    for i, fid in enumerate(fixtures):
        wh.alias_fixture(PROVIDER, f"m{i}", fid)

    import bigballs_lineups_window as blw

    monkeypatch.setattr(
        blw, "_fetch_lineups", lambda mid, *, api_key, fetch=None: LINEUPS_OK
    )
    summary = run_window(wh, now=NOW, api_key="k", tier_limit=3)
    assert summary["attempted"] == 3
    assert summary["skipped_budget"] == 7
