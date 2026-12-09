"""i603 rt-supply item 3 tests: pre-match weather refresh window."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from rt_weather_window import (  # noqa: E402
    run_window,
    select_window_fixtures,
)
from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-12-09T19:30:00+00:00"
KICKOFF = "2026-12-09T20:30:00+00:00"
KICKOFF_FAR = "2026-12-12T20:00:00+00:00"

FORECAST = (
    '{"hourly": {"time": ["2026-12-09T19:00", "2026-12-09T20:00"], '
    '"temperature_2m": [5.0, 4.5], "precipitation": [0.2, 0.4]}}'
)


def _seed(tmp_path, home_name="Arsenal", away_name="Everton"):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    comp = canonical_competition_id(country="eng", tier=1)
    wh.upsert_competition(comp, "epl", kind="league", country="eng", tier=1, now=NOW)
    home = canonical_team_id(home_name)
    away = canonical_team_id(away_name)
    wh.upsert_team(home, home_name, "england", now=NOW)
    wh.upsert_team(away, away_name, "england", now=NOW)
    fid = canonical_fixture_id(
        comp, home, away, season="2026-2027", occurrence_key="league"
    )
    wh.upsert_fixture(
        fid, comp, KICKOFF, home, away,
        provider="bigballs-data",
        provider_fixture_id="m0",
        provider_observed_at="2026-12-09T10:00:00+00:00",
        now=NOW, season="2026-2027", occurrence_key="league",
    )
    return wh, fid


def test_window_selection(tmp_path):
    wh, fid = _seed(tmp_path)
    out = select_window_fixtures(wh, now_utc=NOW)
    assert out and out[0][0] == fid


def test_known_city_records_weather(tmp_path, monkeypatch):
    wh, fid = _seed(tmp_path)
    import rt_weather_window as rw

    monkeypatch.setattr(
        rw.open_meteo, "fetch_forecast_payload",
        lambda url, fetch=None: FORECAST,
    )
    s = run_window(wh, now=NOW)
    assert s["successful"] == 1, s
    row = wh.conn.execute(
        "SELECT source_status, fetched_at FROM feature_observations "
        "WHERE feature_key='weather' AND entity_id=?",
        (fid,),
    ).fetchone()
    assert row[0] == "fresh"
    assert row[1] == NOW


def test_dedup_skips_second_run(tmp_path, monkeypatch):
    wh, fid = _seed(tmp_path)
    import rt_weather_window as rw

    calls = {"n": 0}

    def fake_fetch(url, fetch=None):
        calls["n"] += 1
        return FORECAST

    monkeypatch.setattr(rw.open_meteo, "fetch_forecast_payload", fake_fetch)
    run_window(wh, now=NOW)
    run_window(wh, now=NOW)
    assert calls["n"] == 1


def test_unknown_city_skipped_no_fabrication(tmp_path):
    wh, fid = _seed(tmp_path, home_name="US Lecce", away_name="Cagliari")
    s = run_window(wh, now=NOW)
    assert s["skipped_no_city"] == 1
    assert s["successful"] == 0


def test_fetch_failure_isolated(tmp_path, monkeypatch):
    wh, fid = _seed(tmp_path)
    import rt_weather_window as rw
    from trader.football.providers.base import ProviderFetchError

    def boom(url, fetch=None):
        raise ProviderFetchError("net down")

    monkeypatch.setattr(rw.open_meteo, "fetch_forecast_payload", boom)
    s = run_window(wh, now=NOW)
    assert s["failed"] == 1
    assert s["status"] == "ok"
