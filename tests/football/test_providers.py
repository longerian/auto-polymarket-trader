"""Canonical football free-provider ingestion tests (#126 Phases B/C).

Hermetic — NO network, NO real agent-browser subprocess, NO real key:
every adapter takes an injectable ``fetch`` transport (understat an
injectable ``runner``); warehouses are tmp_path SQLite. Merged from the
per-issue files ``test_i126_phaseb_providers.py`` and
``test_i126_phaseb_understat.py`` (all scenarios preserved).

Locked contracts (per adapter group below):

- football_data / clubelo / open_meteo / understat adapters: parsing,
  identity aliasing, PIT observation stamping, idempotent re-ingest;
- freshness / failure semantics observable
  (fresh / unavailable / fetch_failed as explicit states);
- provider failure never blocks the remaining providers or callers;
- natural production samples form a durable snapshot archive
  (deterministic rebuild + immutable artifacts + audit rows);
- understat: unresolved team titles park in ``provider_team_pending`` —
  never fuzzy-guessed, never silently dropped.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from scripts.football_ingest import resolve_raw_root
from trader.football.identity import (
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers import (
    FOOTBALL_DATA_DIVISIONS,
    ProviderDataError,
    ProviderFetchError,
    RawArtifactConflictError,
    archive_upcoming_fixture_snapshots,
    build_and_persist_snapshot,
    ingest_clubelo_ratings,
    ingest_football_data_season,
    ingest_free_providers,
    ingest_understat_league,
    ingest_weather_forecast,
    parse_clubelo_csv,
    parse_football_data_csv,
    parse_understat_dates_data,
    persist_raw_artifact,
    record_weather_fetch_failure,
    season_code,
    weather_at_kickoff,
)
from trader.football.providers.base import raw_payload_hash
from trader.football.providers.clubelo import clubelo_url
from trader.football.providers.football_data import (
    _parse_date,
    football_data_csv_url,
)
from trader.football.providers.open_meteo import (
    MODEL_RUN_AVAILABILITY_LAG_HOURS,
    WEATHER_MODEL,
    build_forecast_url,
    build_pit_forecast_url,
    forecast_date_window,
    latest_available_model_run_instant,
    parse_forecast_payload,
    previous_model_run_instant,
    run_initialised_at,
)
from trader.football.providers.understat import (
    PROVIDER,
    fetch_understat_dates_data,
    season_label_for,
    understat_league_url,
)
from trader.football.snapshot import load_football_snapshot
from trader.football.warehouse import (
    FOOTBALL_WAREHOUSE_SCHEMA_VERSION,
    FootballWarehouse,
    SnapshotAuditDriftError,
)

NOW = "2026-03-14T12:00:00+00:00"
UNDERSTAT_NOW = "2026-09-12T12:00:00+00:00"

FD_CSV = "\n".join(
    [
        "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST,"
        "B365H,B365D,B365A,AvgH,AvgD,AvgA",
        "E0,17/08/2025,15:00,Arsenal,Chelsea,2,1,H,15,8,7,3,1.45,4.6,6.5,1.5,4.5,6.2",
        "E0,17/08/2025,,Liverpool,Everton,0,0,D,9,10,2,4,2.4,3.1,3.2,2.35,3.05,3.15",
        "E0,24/08/2025,15:00,Chelsea,Arsenal,1,3,A,11,17,4,9,4.8,4.2,1.7,4.75,4.15,1.68",
        "",
    ]
) + "\n"

CLUBELO_CSV = "\n".join(
    [
        "Rank,Club,Country,Level,From,To,Elo",
        "1,Arsenal,ENG,1,2026-02-01,2026-03-14,1950",
        "2,Man City,ENG,1,2026-02-08,2026-03-14,1912",
        "3,Real Madrid,ESP,1,2026-02-01,2026-03-14,1890",
        "",
    ]
) + "\n"

KICKOFF = "2026-03-15T15:00:00+00:00"


def _weather_payload(
    times: list[str],
    temperature: list[float | None] | None = None,
) -> str:
    n = len(times)
    temperature = temperature or [11.5] * n
    return json.dumps(
        {
            "hourly": {
                "time": times,
                "temperature_2m": temperature,
                "precipitation": [0.0] * n,
                "wind_speed_10m": [14.2] * n,
                "relative_humidity_2m": [70] * n,
                "cloud_cover": [55] * n,
            }
        }
    )


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    yield warehouse
    warehouse.close()


@pytest.fixture()
def wh_fd_universe(tmp_path: Path) -> FootballWarehouse:
    """Warehouse seeded like a real one after a season-CSV ingest.

    The understat provider resolves teams by exact match against the
    sibling football-data alias universe first.
    """
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    for name, team_id, country in (
        ("Arsenal", "arsenal", "eng"),
        ("Chelsea", "chelsea", "eng"),
        ("Liverpool", "liverpool", "eng"),
        ("Everton", "everton", "eng"),
    ):
        warehouse.upsert_team(team_id, name, country, now=UNDERSTAT_NOW)
        warehouse.alias_team("football-data", name, team_id)
    yield warehouse
    warehouse.close()


def _fetch_ok(mapping: dict[str, str]):
    def fetch(url: str) -> str:
        if url not in mapping:
            raise ProviderFetchError(f"GET {url} failed: no route")
        return mapping[url]

    return fetch


# -- Football-Data.co.uk ----------------------------------------------------


class TestFootballData:
    def test_season_code_and_url(self):
        assert season_code("2025-26") == "2526"
        assert football_data_csv_url("E0", "2025-26") == (
            "https://www.football-data.co.uk/mmz4281/2526/E0.csv"
        )
        with pytest.raises(ValueError):
            football_data_csv_url("XX9", "2025-26")

    def test_parse_requires_header_shape(self):
        with pytest.raises(ProviderFetchError):
            parse_football_data_csv("Div,Date\nE0,17/08/2025\n")

    def test_ingest_identity_alias_and_observation(self, wh, tmp_path):
        outcome = ingest_football_data_season(
            wh,
            FD_CSV,
            division="E0",
            season_label="2025-26",
            fetched_at=NOW,
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        assert outcome.fixtures_written == 3
        assert outcome.observations_recorded == 3
        assert outcome.raw_artifact and Path(outcome.raw_artifact).exists()

        comp = wh.get_competition("eng.1")
        assert comp["competition_kind"] == "league"
        assert comp["country"] == "eng" and comp["tier"] == 1
        assert wh.resolve_competition("football-data", "E0") == "eng.1"
        assert wh.resolve_team("football-data", "Arsenal") == "arsenal"

        fx = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        fixture = wh.get_fixture(fx)
        assert fixture is not None
        assert fixture["season"] == "2025-26"
        # reversed pairing is a distinct canonical fixture
        fx_reverse = canonical_fixture_id(
            "eng.1", "chelsea", "arsenal",
            season="2025-26", occurrence_key="league",
        )
        assert fx_reverse != fx
        assert wh.get_fixture(fx_reverse) is not None
        # different season -> different id (no cross-edition merge)
        assert fx != canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2026-27", occurrence_key="league",
        )
        assert wh.resolve_fixture(
            "football-data", "E0:2526:arsenal:chelsea"
        ) == fx

        obs = wh.observation_as_of(
            entity_type="fixture",
            entity_id=fx,
            feature_key="final_score",
            cutoff_at="2026-03-20T00:00:00+00:00",
        )
        assert obs is not None
        assert obs["source_status"] == "fresh"
        value = json.loads(obs["value_json"])
        assert value["home_goals"] == 2 and value["away_goals"] == 1
        assert value["result"] == "H"
        assert value["hs"] == 15 and value["ast"] == 3
        # observed at full time: kickoff 15:00 LOCAL (BST=UTC+1 in
        # August) -> 14:00Z kickoff (PR #141 P0-1 DST fix) + 2h = 16:00Z
        assert obs["observed_at"] == "2025-08-17T16:00:00+00:00"
        assert obs["fetched_at"] == "2026-03-14T12:00:00+00:00"

    def test_odds_columns_never_persisted(self, wh, tmp_path):
        """Bookmaker odds are benchmark-lane only (#126 Lane A/B)."""
        ingest_football_data_season(
            wh, FD_CSV, division="E0", season_label="2025-26",
            fetched_at=NOW, now=NOW, raw_root=tmp_path / "raw",
        )
        rows = wh.conn.execute(
            "SELECT value_json FROM feature_observations "
            "WHERE feature_key = 'final_score'"
        ).fetchall()
        assert rows
        banned = ("b365", "odds", "avgh", "avgd", "avga", "bookmaker")
        for (value_json,) in rows:
            lowered = (value_json or "").lower()
            for token in banned:
                assert token not in lowered

    def test_idempotent_reingest(self, wh, tmp_path):
        for _ in range(2):
            ingest_football_data_season(
                wh, FD_CSV, division="E0", season_label="2025-26",
                fetched_at=NOW, now=NOW, raw_root=tmp_path / "raw",
            )
        counts = {
            t: wh.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("fixtures", "feature_observations", "teams")
        }
        ingest_football_data_season(
            wh, FD_CSV, division="E0", season_label="2025-26",
            fetched_at=NOW, now=NOW, raw_root=tmp_path / "raw",
        )
        for t, n in counts.items():
            assert wh.conn.execute(
                f"SELECT COUNT(*) FROM {t}"
            ).fetchone()[0] == n

    def test_default_kickoff_when_no_time_column(self, wh, tmp_path):
        """Date-only row: flagged anchor, never a precise kickoff."""
        ingest_football_data_season(
            wh, FD_CSV, division="E0", season_label="2025-26",
            fetched_at=NOW, now=NOW, raw_root=tmp_path / "raw",
        )
        fx = canonical_fixture_id(
            "eng.1", "liverpool", "everton",
            season="2025-26", occurrence_key="league",
        )
        fixture = wh.get_fixture(fx)
        # 15:00 local BST anchor -> 14:00Z, explicitly NOT exact
        assert fixture["kickoff_at"] == "2025-08-17T14:00:00+00:00"
        assert wh.kickoff_precision(fx) == "date_only"


    def test_bom_and_unplayed_fixtures(self, wh, tmp_path):
        """BOM stripped; blank-score rows become schedule identity only."""
        csv_text = "\ufeff" + "\n".join(
            [
                "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR",
                "E0,02/05/2026,15:00,Arsenal,Chelsea,,",
                "",
            ]
        ) + "\n"
        outcome = ingest_football_data_season(
            wh, csv_text, division="E0", season_label="2025-26",
            fetched_at=NOW, now=NOW, raw_root=tmp_path / "raw",
        )
        assert outcome.fixtures_written == 1
        assert outcome.observations_recorded == 0  # no fabricated result
        fx = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        assert wh.get_fixture(fx) is not None
        assert wh.conn.execute(
            "SELECT COUNT(*) FROM feature_observations"
        ).fetchone()[0] == 0


# -- ClubElo ----------------------------------------------------------------


class TestClubElo:
    def test_url_shapes(self):
        assert clubelo_url() == "http://api.clubelo.com/"
        assert clubelo_url("2026-03-01") == (
            "http://api.clubelo.com/2026-03-01"
        )

    def test_current_ingest(self, wh, tmp_path):
        outcome = ingest_clubelo_ratings(
            wh, CLUBELO_CSV, fetched_at=NOW, now=NOW,
            raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        assert outcome.teams_written == 3
        assert outcome.observations_recorded == 3
        obs = wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=NOW,
        )
        assert obs is not None
        assert obs["observed_at"] == NOW  # current = knowable at fetch
        assert json.loads(obs["value_json"])["elo"] == 1950
        assert wh.resolve_team("clubelo", "Arsenal") == "arsenal"

    def test_historical_point_in_time_replay(self, wh, tmp_path):
        """A March-1 table acquired March-2 is visible at later March
        cutoffs, invisible before its as-of date (P0-1 hard boundary).
        Note: a historical date fetched TODAY would be invisible at
        pre-fetch cutoffs — dated replays must be acquired before the
        cutoffs they serve, which is what continuous accumulation does.
        """
        ingest_clubelo_ratings(
            wh, CLUBELO_CSV, fetched_at="2026-03-02T12:00:00+00:00",
            now=NOW, as_of_date="2026-03-01",
            raw_root=tmp_path / "raw",
        )
        obs = wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo",
            cutoff_at="2026-03-05T00:00:00+00:00",
        )
        assert obs is not None
        assert obs["observed_at"] == "2026-03-01T00:00:00+00:00"
        assert obs["fetched_at"] == "2026-03-02T12:00:00+00:00"
        # invisible before the as-of date (no hindsight backfill)
        assert wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at="2026-02-28T23:59:59+00:00",
        ) is None
        # also invisible before the acquisition instant (P0-1)
        assert wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at="2026-03-01T12:00:00+00:00",
        ) is None

    def test_parse_requires_columns(self):
        with pytest.raises(ProviderFetchError):
            parse_clubelo_csv("Club,Elo\nArsenal,1900\n")


# -- Open-Meteo ---------------------------------------------------------------


class TestOpenMeteo:
    def test_url_shape(self):
        assert build_forecast_url(
            51.5, -0.12, start_date="2026-03-14", end_date="2026-03-16"
        ) == (
            "https://api.open-meteo.com/v1/forecast"
            "?latitude=51.5&longitude=-0.12"
            "&hourly=temperature_2m%2Cprecipitation%2Cwind_speed_10m"
            "%2Crelative_humidity_2m%2Ccloud_cover&timezone=UTC"
            "&start_date=2026-03-14&end_date=2026-03-16"
        )

    def test_weather_at_kickoff_picks_containing_hour(self):
        payload = parse_forecast_payload(
            _weather_payload(
                ["2026-03-15T14:00", "2026-03-15T15:00", "2026-03-15T16:00"],
                temperature=[10.0, 11.5, 12.0],
            )
        )
        record = weather_at_kickoff(payload, "2026-03-15T15:37:00+00:00")
        assert record is not None
        assert record["forecast_hour_utc"] == "2026-03-15T15:00"
        assert record["temperature_2m"] == 11.5

    def test_ingest_fresh(self, wh, tmp_path):
        payload = _weather_payload(["2026-03-15T15:00"])
        outcome = ingest_weather_forecast(
            wh, payload,
            fixture_id="fx-eng-1-2025-26-arsenal-vs-chelsea-league",
            kickoff_at=KICKOFF, fetched_at=NOW,
            source_url="https://api.open-meteo.com/v1/forecast?x",
            now=NOW, raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        obs = wh.observation_as_of(
            entity_type="fixture",
            entity_id="fx-eng-1-2025-26-arsenal-vs-chelsea-league",
            feature_key="weather", cutoff_at=NOW,
        )
        assert obs is not None
        value = json.loads(obs["value_json"])
        assert value["temperature_2m"] == 11.5
        assert obs["raw_payload_hash"] == raw_payload_hash(payload)

    def test_ingest_unavailable_when_kickoff_not_covered(self, wh):
        payload = _weather_payload(["2026-03-14T15:00"])  # wrong day
        outcome = ingest_weather_forecast(
            wh, payload,
            fixture_id="fx", kickoff_at=KICKOFF, fetched_at=NOW,
            source_url="https://example/forecast",
        )
        assert outcome.status == "unavailable"
        obs = wh.observation_as_of(
            entity_type="fixture", entity_id="fx",
            feature_key="weather", cutoff_at=NOW,
        )
        assert obs is not None
        assert obs["source_status"] == "unavailable"
        assert obs["value_json"] is None

    def test_fetch_failed_records_explicit_state(self, wh):
        outcome = record_weather_fetch_failure(
            wh, fixture_id="fx", kickoff_at=KICKOFF, fetched_at=NOW,
            source_url="https://example/forecast",
            error="GET ... failed: connect timeout",
        )
        assert outcome.status == "fetch_failed"
        assert "connect timeout" in outcome.error
        obs = wh.observation_as_of(
            entity_type="fixture", entity_id="fx",
            feature_key="weather", cutoff_at=NOW,
        )
        assert obs is not None
        assert obs["source_status"] == "fetch_failed"
        assert obs["value_json"] is None  # never a fabricated value

    def test_bad_payload_fails_closed(self):
        with pytest.raises(ProviderFetchError):
            parse_forecast_payload("{not json")
        with pytest.raises(ProviderFetchError):
            parse_forecast_payload('{"daily": {}}')


# -- orchestration: failures never block (#138 Stage 3 gate) ------------------


class TestOrchestration:
    def test_provider_failure_isolated(self, wh, tmp_path):
        """FD down, ClubElo up: ClubElo data still lands, FD observable."""
        fetch = _fetch_ok({"http://api.clubelo.com/": CLUBELO_CSV})
        report = ingest_free_providers(
            wh, fetched_at=NOW, now=NOW,
            divisions=("E0",), season_label="2025-26",
            elo_source="clubelo",
            raw_root=tmp_path / "raw", fetch=fetch,
        )
        assert report.any_fetch_failed
        fd = report.outcomes[0]
        assert fd.provider == "football-data" and fd.status == "fetch_failed"
        assert fd.error and "no route" in fd.error
        elo = report.outcomes[1]
        assert elo.provider == "clubelo" and elo.status == "fresh"
        assert elo.observations_recorded == 3
        # clubelo rows landed despite the FD outage
        assert wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=NOW,
        ) is not None

    def test_clubelo_failure_records_per_team_state(self, wh, tmp_path):
        ingest_clubelo_ratings(
            wh, CLUBELO_CSV, fetched_at="2026-03-01T00:00:00+00:00",
            now=NOW,
        )
        fetch = _fetch_ok(
            {football_data_csv_url("E0", "2025-26"): FD_CSV}
        )
        report = ingest_free_providers(
            wh, fetched_at=NOW, now=NOW,
            divisions=("E0",), season_label="2025-26",
            elo_source="clubelo",
            raw_root=tmp_path / "raw", fetch=fetch,
        )
        elo_outcome = report.outcomes[1]
        assert elo_outcome.provider == "clubelo"
        assert elo_outcome.status == "fetch_failed"
        assert elo_outcome.observations_recorded == 3  # aliased teams
        obs = wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=NOW,
        )
        assert obs["source_status"] == "fetch_failed"
        assert obs["value_json"] is None

    def test_weather_failure_never_blocks(self, wh, tmp_path):
        fetch = _fetch_ok({"http://api.clubelo.com/": CLUBELO_CSV})
        report = ingest_free_providers(
            wh, fetched_at=NOW, now=NOW,
            divisions=("E0",), season_label="2025-25",
            weather_targets=[("fx", KICKOFF, 51.5, -0.12)],
            raw_root=tmp_path / "raw", fetch=fetch,
        )
        weather = report.outcomes[-1]
        assert weather.provider == "open-meteo"
        assert weather.status == "fetch_failed"
        # clubelo outcome unaffected
        assert report.outcomes[1].status == "fresh"

    def test_full_green_path(self, wh, tmp_path):
        fetch = _fetch_ok(
            {
                football_data_csv_url("E0", "2025-26"): FD_CSV,
                "http://api.clubelo.com/": CLUBELO_CSV,
                build_forecast_url(
                    51.5, -0.12,
                    start_date="2026-03-14", end_date="2026-03-16",
                ): _weather_payload(["2026-03-15T15:00"]),
            }
        )
        report = ingest_free_providers(
            wh, fetched_at=NOW, now=NOW,
            divisions=("E0",), season_label="2025-26",
            weather_targets=[("fx", KICKOFF, 51.5, -0.12)],
            raw_root=tmp_path / "raw", fetch=fetch,
        )
        assert not report.any_fetch_failed
        assert all(o.status == "fresh" for o in report.outcomes)
        assert "raw=" in report.summary()


# -- snapshot archive (natural production samples) ---------------------------


def _seed_upcoming(warehouse: FootballWarehouse, *, kickoff: str) -> str:
    warehouse.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="eng", tier=1, now=NOW,
    )
    warehouse.upsert_team("arsenal", "Arsenal", "eng", now=NOW)
    warehouse.upsert_team("chelsea", "Chelsea", "eng", now=NOW)
    fx = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea",
        season="2025-26", occurrence_key="league",
    )
    warehouse.upsert_fixture(
        fx, "eng.1", kickoff, "arsenal", "chelsea",
        provider="football-data", provider_fixture_id="2526:arsenal:chelsea",
        provider_observed_at="2026-03-13T12:00:00+00:00", now=NOW,
        season="2025-26", occurrence_key="league",
    )
    return fx


class TestSnapshotArchive:
    def test_deterministic_rebuild_and_audit(self, wh, tmp_path):
        fx = _seed_upcoming(wh, kickoff=KICKOFF)
        ingest_clubelo_ratings(
            wh, CLUBELO_CSV,
            fetched_at="2026-03-14T10:00:00+00:00", now=NOW,
        )
        cutoff = "2026-03-14T12:00:00+00:00"  # T-27h
        first = build_and_persist_snapshot(
            wh, fx, cutoff,
            runs_dir=tmp_path / "runs", run_id="r1",
        )
        second = build_and_persist_snapshot(
            wh, fx, cutoff,
            runs_dir=tmp_path / "runs", run_id="r1",
        )
        assert first.snapshot_hash == second.snapshot_hash
        assert first.artifact_path == second.artifact_path
        assert wh.snapshot_hash_for(fx, cutoff) == first.snapshot_hash
        # kickoff at the cutoff is the cutoff-visible revision
        loaded = load_football_snapshot(Path(first.artifact_path))
        assert loaded.home.elo is not None
        assert loaded.home.elo.value["elo"] == 1950

    def test_fetch_failed_weather_becomes_explicit_null_feature(
        self, wh, tmp_path
    ):
        fx = _seed_upcoming(wh, kickoff=KICKOFF)
        record_weather_fetch_failure(
            wh, fixture_id=fx, kickoff_at=KICKOFF,
            fetched_at="2026-03-14T10:30:00+00:00",
            source_url="https://example/f", error="down",
        )
        snapshot = build_and_persist_snapshot(
            wh, fx, "2026-03-14T12:00:00+00:00",
            runs_dir=tmp_path / "runs", run_id="r2",
        )
        loaded = load_football_snapshot(Path(snapshot.artifact_path))
        assert loaded.weather is not None
        assert loaded.weather.status == "fetch_failed"
        assert loaded.weather.value is None

    def test_upcoming_archive_respects_t_offsets(self, wh, tmp_path):
        """Fixture ~20h out: T-24h matured, T-2h not yet."""
        fetched = "2026-03-14T12:00:00+00:00"
        kickoff = "2026-03-15T08:00:00+00:00"  # +20h
        fx = _seed_upcoming(wh, kickoff=kickoff)
        ingest_clubelo_ratings(
            wh, CLUBELO_CSV, fetched_at="2026-03-14T06:00:00+00:00",
            now=fetched,
        )
        report = archive_upcoming_fixture_snapshots(
            wh, cutoff_at=fetched, horizon_hours=48.0,
            runs_dir=tmp_path / "runs", run_id="r3", now=fetched,
        )
        assert {r.fixture_id for r in report.written} == {fx}
        cutoffs = {r.decision_cutoff_at for r in report.written}
        # T-24h matured (kickoff known since 03-13) + acquisition
        # capture at the cutoff itself; T-2h not yet matured
        assert cutoffs == {
            "2026-03-14T08:00:00+00:00",
            "2026-03-14T12:00:00+00:00",
        }
        loaded = load_football_snapshot(
            Path(next(r.artifact_path for r in report.written
                      if r.decision_cutoff_at
                      == "2026-03-14T08:00:00+00:00"))
        )
        assert loaded.home.elo is not None  # fetched 06:00 < cutoff 08:00

        # once the fixture is inside 2h, the T-2h snapshot appears too
        later = "2026-03-15T07:00:00+00:00"
        report2 = archive_upcoming_fixture_snapshots(
            wh, cutoff_at=later, horizon_hours=48.0,
            runs_dir=tmp_path / "runs", run_id="r3", now=later,
        )
        cutoffs = {
            r.decision_cutoff_at
            for r in report2.written if r.fixture_id == fx
        }
        assert cutoffs == {
            "2026-03-14T08:00:00+00:00",
            "2026-03-15T06:00:00+00:00",
            "2026-03-15T07:00:00+00:00",
        }

    def test_past_fixture_not_archived(self, wh, tmp_path):
        _seed_upcoming(wh, kickoff="2026-03-01T15:00:00+00:00")
        report = archive_upcoming_fixture_snapshots(
            wh, cutoff_at=NOW, horizon_hours=48.0,
            runs_dir=tmp_path / "runs", run_id="r4", now=NOW,
        )
        assert report.written == []


# -- raw artifact immutability ------------------------------------------------


class TestRawArtifacts:
    def test_write_once_idempotent_then_conflict(self, tmp_path):
        text = "hello"
        path = persist_raw_artifact(tmp_path, "clubelo", text, name="a.csv")
        assert persist_raw_artifact(
            tmp_path, "clubelo", text, name="a.csv"
        ) == path
        with pytest.raises(RawArtifactConflictError):
            persist_raw_artifact(
                tmp_path, "clubelo", "different", name="a.csv"
            )


# -- provider scope registry ---------------------------------------------------


def test_divisions_registry_shape():
    for division, (country, tier) in FOOTBALL_DATA_DIVISIONS.items():
        assert 2 <= len(division) <= 3 and division[0].isalpha()
        assert division[-1].isdigit()
        assert tier >= 1


# ===========================================================================
# PR #141 review regressions (reviews 5493798191 / 5494972393 /
# 5495549623), merged from per-review files: Football-Data DST &
# date-only kickoff precision, Open-Meteo PIT availability semantics,
# ClubElo normalization, snapshot-archive cross-run_id idempotence,
# and raw-artifact byte-exact provenance.
# ===========================================================================

PR141_NOW = "2026-09-01T12:00:00+00:00"


def _fd_csv(rows: list[tuple[str, str, str, str]]) -> str:
    """rows: (date, time, home, away) — no scores (unplayed)."""
    lines = [
        "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST"
    ]
    lines += [f"E0,{d},{t},{h},{a},,,,,,," for d, t, h, a in rows]
    return "\n".join(lines) + "\n"



def _pit_two_point_payload(
    run_init: str, kickoff_hour: str, temperature=11.5
) -> str:
    return json.dumps(
        {
            "hourly": {
                "time": [run_init, kickoff_hour],
                "temperature_2m": [temperature, temperature],
                "precipitation": [0.0, 0.0],
                "wind_speed_10m": [10.0, 10.0],
                "relative_humidity_2m": [70, 70],
                "cloud_cover": [40, 40],
            }
        }
    )



class TestP01Timezones:
    def _kickoff(self, warehouse, tmp_path, *, division, date, time):
        ingest_football_data_season(
            warehouse,
            _fd_csv([(date, time, "Arsenal", "Chelsea")]),
            division=division,
            season_label="2025-26",
            fetched_at=PR141_NOW,
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        comp = {
            "E0": "eng.1", "D1": "ger.1",
        }[division]
        fx = canonical_fixture_id(
            comp, "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        return fx, warehouse.get_fixture(fx)

    def test_e0_summer_bst(self, wh, tmp_path):
        """09 Aug (BST=UTC+1): 20:00 local -> 19:00Z."""
        fx, fixture = self._kickoff(
            wh, tmp_path, division="E0",
            date="09/08/2025", time="20:00",
        )
        assert fixture["kickoff_at"] == "2025-08-09T19:00:00+00:00"
        assert fixture["kickoff_precision"] == "exact"

    def test_e0_winter_gmt(self, wh, tmp_path):
        """15 Nov (GMT=UTC+0): 20:00 local -> 20:00Z."""
        fx, fixture = self._kickoff(
            wh, tmp_path, division="E0",
            date="15/11/2025", time="20:00",
        )
        assert fixture["kickoff_at"] == "2025-11-15T20:00:00+00:00"

    def test_d1_summer_cest(self, wh, tmp_path):
        """Bundesliga August (CEST=UTC+2): 20:00 local -> 18:00Z."""
        ingest_football_data_season(
            wh,
            _fd_csv([("09/08/2025", "20:00", "Bayern Munich", "Dortmund")]),
            division="D1",
            season_label="2025-26",
            fetched_at=PR141_NOW,
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        fx = canonical_fixture_id(
            "ger.1", "bayern-munich", "dortmund",
            season="2025-26", occurrence_key="league",
        )
        fixture = wh.get_fixture(fx)
        assert fixture["kickoff_at"] == "2025-08-09T18:00:00+00:00"
        assert fixture["kickoff_precision"] == "exact"

    def test_d1_winter_cet(self, wh, tmp_path):
        """Bundesliga November (CET=UTC+1): 20:00 local -> 19:00Z."""
        ingest_football_data_season(
            wh,
            _fd_csv([("15/11/2025", "20:00", "Bayern Munich", "Dortmund")]),
            division="D1",
            season_label="2025-26",
            fetched_at=PR141_NOW,
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        fx = canonical_fixture_id(
            "ger.1", "bayern-munich", "dortmund",
            season="2025-26", occurrence_key="league",
        )
        assert (
            wh.get_fixture(fx)["kickoff_at"]
            == "2025-11-15T19:00:00+00:00"
        )

    def test_date_only_never_fabricates_cutoff(self, wh, tmp_path):
        """Missing Time: flagged anchor; archive derives NO cutoff."""
        ingest_football_data_season(
            wh,
            _fd_csv([("15/03/2026", "", "Arsenal", "Chelsea")]),
            division="E0",
            season_label="2025-26",
            fetched_at="2026-03-01T12:00:00+00:00",
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        fx = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        assert wh.kickoff_precision(fx) == "date_only"
        report = archive_upcoming_fixture_snapshots(
            wh, cutoff_at="2026-03-14T12:00:00+00:00",
            runs_dir=tmp_path / "runs", run_id="r1", now=PR141_NOW,
        )
        assert report.written == []
        assert any(
            "kickoff_precision" in s for s in report.skipped
        ), report.skipped

    def test_parse_date_two_digit_year(self):

        assert _parse_date("17/08/25") == (2025, 8, 17)
        assert _parse_date("17/08/2025") == (2025, 8, 17)
        assert _parse_date("01/02/99") == (1999, 2, 1)
        with pytest.raises(ProviderDataError):
            _parse_date("17/08/005")  # 3-digit year: rejected


class TestP02PitWeather:
    KICKOFF = "2026-03-15T15:00:00+00:00"
    CUTOFF = "2026-03-14T15:00:00+00:00"  # T-24h

    def test_previous_model_run_instant(self):
        assert (
            previous_model_run_instant("2026-03-14T15:00:00+00:00")
            == "2026-03-14T12:00"
        )
        # before 06:00 of its day -> the same day's 00Z run
        assert (
            previous_model_run_instant("2026-03-14T03:10:00+00:00")
            == "2026-03-14T00:00"
        )
        # exactly on a canonical init hour -> that run itself
        assert (
            previous_model_run_instant("2026-03-14T06:00:00+00:00")
            == "2026-03-14T06:00"
        )

    def test_historical_forecast_api_unreachable(self):
        with pytest.raises(ValueError, match="hindsight"):
            build_forecast_url(
                51.5, -0.12, start_date="2026-03-14", historical=True
            )

    def test_pit_url_carries_run_anchor(self):
        url, run_init = build_pit_forecast_url(
            51.5, -0.12,
            kickoff_at=self.KICKOFF, decision_cutoff_at=self.CUTOFF,
        )
        assert "single-runs-api.open-meteo.com" in url
        # re-review 5494972393 P0-2: at a 15:00Z cutoff the 12Z run is
        # not yet publicly available (documented lag) — 06Z is the
        # newest available run and the URL carries it.
        assert "run=2026-03-14T06%3A00" in url
        assert run_init <= "2026-03-14T15:00"

    def test_pit_ingest_initialisation_at_or_before_cutoff(self, wh, tmp_path):
        """T-24 replay: the selected run's initialisation is at/before
        the decision cutoff AND the run is publicly available there."""
        url, run_init = build_pit_forecast_url(
            51.5, -0.12,
            kickoff_at=self.KICKOFF, decision_cutoff_at=self.CUTOFF,
        )
        assert run_init == "2026-03-14T06:00"
        payload = _pit_two_point_payload(
            "2026-03-14T06:00", "2026-03-15T15:00"
        )
        outcome = ingest_weather_forecast(
            wh, payload,
            fixture_id="fx-pit",
            kickoff_at=self.KICKOFF,
            fetched_at=PR141_NOW,
            source_url=url,
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
            decision_cutoff_at=self.CUTOFF,
            run_init=run_init,
        )
        assert outcome.status == "fresh"
        # Phase A P0-1 acquisition boundary: backfilled PIT forecasts
        # are invisible at cutoffs before their fetched_at — assert
        # against a post-fetch cutoff (the honest replay view).
        obs = wh.observation_as_of(
            entity_type="fixture", entity_id="fx-pit",
            feature_key="weather", cutoff_at=PR141_NOW,
        )
        # observed_at is the model run initialisation, which is
        # <= cutoff and available there
        assert obs["observed_at"] == "2026-03-14T06:00:00+00:00"
        assert obs["observed_at"] <= self.CUTOFF
        value = json.loads(obs["value_json"])
        assert value["model_run_initialised_at"] == (
            "2026-03-14T06:00:00+00:00"
        )

    def test_pit_rejects_mismatched_run(self, wh, tmp_path):
        """Stitched series (no run anchor) can't masquerade as PIT."""
        url, run_init = build_pit_forecast_url(
            51.5, -0.12,
            kickoff_at=self.KICKOFF, decision_cutoff_at=self.CUTOFF,
        )
        payload = _pit_two_point_payload(
            "2026-03-14T00:00", "2026-03-15T15:00"
        )  # horizon starts at a different run -> not a single run
        with pytest.raises(ProviderDataError, match="not at the requested"):
            ingest_weather_forecast(
                wh, payload,
                fixture_id="fx-bad",
                kickoff_at=self.KICKOFF,
                fetched_at=PR141_NOW,
                source_url=url,
                now=PR141_NOW,
                raw_root=tmp_path / "raw",
                decision_cutoff_at=self.CUTOFF,
                run_init=run_init,
            )

    def test_pit_rejects_future_issuance(self, wh, tmp_path):
        """Issuance after the decision cutoff is hindsight: rejected."""
        url, _ = build_pit_forecast_url(
            51.5, -0.12,
            kickoff_at=self.KICKOFF, decision_cutoff_at=self.CUTOFF,
        )
        payload = _pit_two_point_payload(
            "2026-03-14T18:00", "2026-03-15T15:00"
        )
        with pytest.raises(ProviderDataError, match="AFTER"):
            ingest_weather_forecast(
                wh, payload,
                fixture_id="fx-future",
                kickoff_at=self.KICKOFF,
                fetched_at=PR141_NOW,
                source_url=url,
                now=PR141_NOW,
                raw_root=tmp_path / "raw",
                decision_cutoff_at=self.CUTOFF,
                run_init="2026-03-14T18:00",  # claims > cutoff
            )


class TestP03ClubElo:
    def test_decimal_elo_and_blank_rank(self, wh, tmp_path):
        csv_text = (
            "Rank,Club,Country,Level,From,To,Elo\n"
            ",Arsenal,ENG,1,2026-02-01,2026-03-14,1950.37\n"
            "1,Man City,ENG,,2026-02-08,2026-03-14,1912\n"
        )
        ingest_clubelo_ratings(
            wh, csv_text, fetched_at=PR141_NOW, now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        obs = wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=PR141_NOW,
        )
        value = json.loads(obs["value_json"])
        assert value["elo"] == 1950.37  # float, not truncated
        assert "rank" not in value  # blank Rank tolerated
        obs_mc = wh.observation_as_of(
            entity_type="team", entity_id="man-city",
            feature_key="elo", cutoff_at=PR141_NOW,
        )
        value_mc = json.loads(obs_mc["value_json"])
        assert value_mc["rank"] == 1 and "level" not in value_mc

    def test_malformed_payload_fails_whole_provider_atomically(
        self, wh, tmp_path
    ):
        csv_text = (
            "Rank,Club,Country,Level,From,To,Elo\n"
            "1,Arsenal,ENG,1,2026-02-01,2026-03-14,1950\n"
            "2,Man City,ENG,1,2026-02-08,2026-03-14,nineteen\n"
        )
        with pytest.raises(ProviderDataError):
            ingest_clubelo_ratings(
                wh, csv_text, fetched_at=PR141_NOW, now=PR141_NOW,
                raw_root=tmp_path / "raw",
            )
        # validate-then-write: NOTHING from the batch landed
        assert wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=PR141_NOW,
        ) is None

    def test_malformed_clubelo_does_not_block_others(self, wh, tmp_path):
        """ClubElo garbage: only clubelo fails; FD + weather land."""
        fd_csv = _fd_csv(
            [("17/08/2025", "15:00", "Arsenal", "Chelsea")]
        )
        bad_clubelo = (
            "Rank,Club,Country,Level,From,To,Elo\n"
            "1,Arsenal,ENG,1,2026-02-01,2026-03-14,oops\n"
        )
        weather = _pit_two_point_payload(
            "2026-09-01T12:00", "2026-09-01T15:00"
        )
        start, end = forecast_date_window("2026-09-01T15:00:00+00:00")
        fetch = _fetch_ok(
            {
                football_data_csv_url("E0", "2025-26"): fd_csv,
                clubelo_url(): bad_clubelo,
                build_forecast_url(
                    51.5, -0.12,
                    start_date=start, end_date=end,
                ): weather,
            }
        )
        report = ingest_free_providers(
            wh, fetched_at=PR141_NOW, now=PR141_NOW,
            divisions=("E0",), season_label="2025-26",
            elo_source="clubelo",
            weather_targets=[("fx-ok", "2026-09-01T15:00:00+00:00", 51.5, -0.12)],
            raw_root=tmp_path / "raw", fetch=fetch,
        )
        by_provider = {o.provider: o for o in report.outcomes}
        assert by_provider["clubelo"].status == "fetch_failed"
        assert by_provider["football-data"].status == "fresh"
        # FD data landed
        fx = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        assert wh.get_fixture(fx) is not None
        # weather still landed despite the clubelo data defect
        obs = wh.observation_as_of(
            entity_type="fixture", entity_id="fx-ok",
            feature_key="weather", cutoff_at=PR141_NOW,
        )
        assert obs is not None and obs["source_status"] == "fresh"


class TestP04ArchiveCrossRunId:
    def _seed(self, warehouse, kickoff="2026-03-15T15:00:00+00:00"):
        warehouse.upsert_competition(
            "eng.1", "Premier League", kind="league",
            country="eng", tier=1, now=PR141_NOW,
        )
        warehouse.upsert_team("arsenal", "Arsenal", "eng", now=PR141_NOW)
        warehouse.upsert_team("chelsea", "Chelsea", "eng", now=PR141_NOW)
        fx = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        warehouse.upsert_fixture(
            fx, "eng.1", kickoff, "arsenal", "chelsea",
            provider="football-data",
            provider_fixture_id="2526:arsenal:chelsea",
            provider_observed_at="2026-03-13T12:00:00+00:00",
            now=PR141_NOW, season="2025-26", occurrence_key="league",
        )
        return fx

    def test_two_run_ids_one_audit_row_no_path_drift(self, wh, tmp_path):
        fx = self._seed(wh)
        cutoff = "2026-03-14T12:00:00+00:00"
        first = build_and_persist_snapshot(
            wh, fx, cutoff,
            runs_dir=tmp_path / "runs", run_id="run-alpha",
        )
        second = build_and_persist_snapshot(
            wh, fx, cutoff,
            runs_dir=tmp_path / "runs", run_id="run-beta",
        )
        # no exception; SAME audit row, SAME hash, no path drift
        assert second.snapshot_hash == first.snapshot_hash
        assert second.artifact_path == first.artifact_path
        rows = wh.conn.execute(
            "SELECT snapshot_hash, artifact_path FROM snapshots "
            "WHERE canonical_fixture_id = ? AND decision_cutoff_at = ?",
            (fx, cutoff),
        ).fetchall()
        assert len(rows) == 1  # exactly one audit row
        assert rows[0][0] == first.snapshot_hash
        # and exactly one artifact file on disk under the original path
        artifacts = list((tmp_path / "runs").rglob("*.json"))
        assert len(artifacts) == 1
        assert artifacts[0] == Path(first.artifact_path)

    def test_drift_under_immutable_audit_key_fails_closed(self, wh, tmp_path):
        fx = self._seed(wh)
        cutoff = "2026-03-14T12:00:00+00:00"
        build_and_persist_snapshot(
            wh, fx, cutoff,
            runs_dir=tmp_path / "runs", run_id="run-alpha",
        )
        # warehouse contents visible at the cutoff change under the
        # immutable audit key -> real drift -> fail closed
        wh.conn.execute(
            "UPDATE snapshots SET snapshot_hash = 'sha256:0' || "
            "substr(snapshot_hash, 10) WHERE canonical_fixture_id = ?",
            (fx,),
        )
        wh.conn.commit()
        with pytest.raises(SnapshotAuditDriftError):
            build_and_persist_snapshot(
                wh, fx, cutoff,
                runs_dir=tmp_path / "runs", run_id="run-beta",
            )


class TestP11ByteExactHash:
    def test_hash_covers_exact_response_bytes(self):
        raw = "café".encode("latin-1")  # b'caf\xe9'
        assert raw_payload_hash(raw) == (
            "sha256:" + hashlib.sha256(raw).hexdigest()
        )
        # bytes and the same-bytes-as-utf8-str hash identically
        assert raw_payload_hash(b"abc") == raw_payload_hash("abc")
        # latin-1 bytes vs the equivalent str (which utf-8-encodes
        # differently) are DISTINCT provenance — no lossy round trip
        assert raw_payload_hash(raw) != raw_payload_hash("café")

    def test_persist_raw_artifact_accepts_bytes(self, tmp_path):
        payload = "café".encode("latin-1")
        path = persist_raw_artifact(
            tmp_path, "clubelo", payload, name="2026-08-31.csv"
        )
        assert path.read_bytes() == payload
        # idempotent re-persist of identical bytes
        assert persist_raw_artifact(
            tmp_path, "clubelo", payload, name="2026-08-31.csv"
        ) == path
        # different bytes at the same path -> conflict
        with pytest.raises(Exception):
            persist_raw_artifact(
                tmp_path, "clubelo", b"other", name="2026-08-31.csv"
            )


class TestP12RawDirDefault:
    def test_explicit_flag_wins(self):

        assert (
            resolve_raw_root("/tmp/x/football.db", "/custom/raw")
            == "/custom/raw"
        )

    def test_default_derived_from_db_parent(self):

        assert (
            resolve_raw_root("/tmp/smoke/football.db")
            == "/tmp/smoke/raw"
        )
        # canonical DB keeps the canonical default location
        assert (
            resolve_raw_root("data/football/football.db")
            == "data/football/raw"
        )



PR141_FX = canonical_fixture_id(
    "eng.1", "arsenal", "chelsea",
    season="2025-26", occurrence_key="league",
)


def _single_run_payload(run_init: str, kickoff_hour: str) -> str:
    """Minimal Single Runs hourly payload starting exactly at run_init."""
    from datetime import datetime, timedelta

    start = datetime.fromisoformat(run_init)
    times, temps, precs = [], [], []
    stamp = start
    end = datetime.fromisoformat(kickoff_hour) + timedelta(hours=2)
    while stamp <= end:
        times.append(stamp.strftime("%Y-%m-%dT%H:%M"))
        temps.append(11.5)
        precs.append(0.0)
        stamp += timedelta(hours=1)
    return json.dumps(
        {
            "hourly": {
                "time": times,
                "temperature_2m": temps,
                "precipitation": precs,
                "wind_speed_10m": [10.0] * len(times),
                "relative_humidity_2m": [80.0] * len(times),
                "cloud_cover": [50.0] * len(times),
            }
        }
    )


class TestP01PitKickoffPrecision:
    """T1 date-only revision -> T2 exact revision sequence."""

    KICKOFF = "2026-03-15T15:00:00+00:00"
    T1_FETCH = "2026-03-01T12:00:00+00:00"   # date-only knowledge
    T2_FETCH = "2026-03-14T18:00:00+00:00"   # exact time published

    def _ingest_t1_then_t2(self, warehouse, tmp_path):
        ingest_football_data_season(
            warehouse,
            _fd_csv([("15/03/2026", "", "Arsenal", "Chelsea")]),
            division="E0",
            season_label="2025-26",
            fetched_at=self.T1_FETCH,
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        ingest_football_data_season(
            warehouse,
            _fd_csv([("15/03/2026", "15:00", "Arsenal", "Chelsea")]),
            division="E0",
            season_label="2025-26",
            fetched_at=self.T2_FETCH,
            now=PR141_NOW,
            raw_root=tmp_path / "raw2",
        )

    def test_t1_date_only_revision_recorded(self, wh, tmp_path):
        """Regression point 1: T1 lands as a date_only revision."""
        ingest_football_data_season(
            wh,
            _fd_csv([("15/03/2026", "", "Arsenal", "Chelsea")]),
            division="E0",
            season_label="2025-26",
            fetched_at=self.T1_FETCH,
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        assert (
            wh.kickoff_precision_as_of(PR141_FX, "2026-03-02T00:00:00+00:00")
            == "date_only"
        )

    def test_t2_exact_upgrade_is_pit_scoped(self, wh, tmp_path):
        """Regression points 2-4: precision follows the cutoff-visible
        revision, never today's latest projection."""
        self._ingest_t1_then_t2(wh, tmp_path)
        # (2) T2 lands as an exact revision visible from T2 on
        assert (
            wh.kickoff_precision_as_of(PR141_FX, "2026-03-14T19:00:00+00:00")
            == "exact"
        )
        # (4) cutoff after T2 uses exact
        assert (
            wh.kickoff_precision_as_of(PR141_FX, "2026-03-15T14:00:00+00:00")
            == "exact"
        )
        # (3) historical cutoff between T1/T2 is STILL date_only even
        # though the latest projection (fixtures row) is exact now
        assert wh.kickoff_precision(PR141_FX) == "exact"  # latest projection
        assert (
            wh.kickoff_precision_as_of(PR141_FX, "2026-03-05T12:00:00+00:00")
            == "date_only"
        )

    def test_no_fabricated_cutoff_between_t1_and_t2(self, wh, tmp_path):
        """Regression point 3: an archive run whose cutoff lies between
        T1/T2 cannot mint any precise T-offset snapshot."""
        self._ingest_t1_then_t2(wh, tmp_path)
        report = archive_upcoming_fixture_snapshots(
            wh,
            cutoff_at="2026-03-05T12:00:00+00:00",
            runs_dir=tmp_path / "runs",
            run_id="r1",
            now=PR141_NOW,
        )
        assert report.written == []
        assert any(
            "kickoff_precision" in s for s in report.skipped
        ), report.skipped

    def test_t_offset_straddling_the_upgrade_is_split(self, wh, tmp_path):
        """The decisive hindsight case: archive runs AFTER T2, kickoff
        is exact today, but T-24 itself falls between T1/T2 — the
        T-24 cutoff-visible revision is date_only, so T-24 must be
        skipped while T-2 (after T2) is honestly minted."""
        self._ingest_t1_then_t2(wh, tmp_path)
        report = archive_upcoming_fixture_snapshots(
            wh,
            cutoff_at="2026-03-15T14:00:00+00:00",  # T-1h
            runs_dir=tmp_path / "runs",
            run_id="r1",
            now=PR141_NOW,
        )
        written_cutoffs = sorted(r.decision_cutoff_at for r in report.written)
        # T-24 = 2026-03-14T15:00 lies between T1 and T2 -> skipped
        assert "2026-03-14T15:00:00+00:00" not in written_cutoffs
        assert any(
            "kickoff_precision" in s and "T-cutoff" in s
            for s in report.skipped
        ), report.skipped
        # T-2 = 2026-03-15T13:00 is after T2 -> exact, minted
        assert "2026-03-15T13:00:00+00:00" in written_cutoffs

    def test_cutoff_after_t2_mints_t_offsets(self, wh, tmp_path):
        """Regression point 4: with only exact knowledge at every
        involved cutoff, T-offsets are derived normally."""
        ingest_football_data_season(
            wh,
            _fd_csv([("15/03/2026", "15:00", "Arsenal", "Chelsea")]),
            division="E0",
            season_label="2025-26",
            fetched_at="2026-03-13T18:00:00+00:00",
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        report = archive_upcoming_fixture_snapshots(
            wh,
            cutoff_at="2026-03-15T14:00:00+00:00",
            runs_dir=tmp_path / "runs",
            run_id="r1",
            now=PR141_NOW,
        )
        written_cutoffs = sorted(r.decision_cutoff_at for r in report.written)
        assert "2026-03-14T15:00:00+00:00" in written_cutoffs  # T-24
        assert "2026-03-15T13:00:00+00:00" in written_cutoffs  # T-2

    def test_revision_row_carries_precision(self, wh, tmp_path):
        """The revision-level representation itself: each revision row
        stores its own precision flag."""
        self._ingest_t1_then_t2(wh, tmp_path)
        rows = wh.conn.execute(
            "SELECT kickoff_at, kickoff_precision FROM "
            "fixture_kickoff_revisions WHERE canonical_fixture_id = ? "
            "ORDER BY observed_at",
            (PR141_FX,),
        ).fetchall()
        assert [r[1] for r in rows] == ["date_only", "exact"]


class TestP01bSchemaVersion:
    def test_fresh_db_is_user_version_4(self, tmp_path):
        # v4 semantics preserved; later ADDITIVE migrations may bump
        # the constant (v5: football_feature_snapshots, #126 Phase D)
        # so pin to the live SSOT constant instead of a literal.
        db = tmp_path / "fresh.db"
        warehouse = FootballWarehouse.open(db)
        version = warehouse.conn.execute(
            "PRAGMA user_version"
        ).fetchone()[0]
        assert version == FOOTBALL_WAREHOUSE_SCHEMA_VERSION >= 4
        rev_cols = {
            r[1] for r in warehouse.conn.execute(
                "PRAGMA table_info(fixture_kickoff_revisions)"
            )
        }
        assert "kickoff_precision" in rev_cols
        warehouse.close()
        # reopen is idempotent: no re-entry into the <4 branch, no
        # rejection of a true v4 DB
        reopened = FootballWarehouse.open(db)
        assert reopened.conn.execute(
            "PRAGMA user_version"
        ).fetchone()[0] == FOOTBALL_WAREHOUSE_SCHEMA_VERSION
        reopened.close()

    def test_v3_db_migrates_to_v4(self, tmp_path):
        db = tmp_path / "v3.db"
        conn = sqlite3.connect(str(db))
        conn.executescript(
            """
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
            CREATE TABLE fixture_kickoff_revisions (
                canonical_fixture_id TEXT NOT NULL,
                kickoff_at TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                provider TEXT NOT NULL,
                PRIMARY KEY (canonical_fixture_id, observed_at)
            );
            PRAGMA user_version = 3;
            """
        )
        conn.commit()
        conn.close()
        warehouse = FootballWarehouse.open(db)
        assert warehouse.conn.execute(
            "PRAGMA user_version"
        ).fetchone()[0] == FOOTBALL_WAREHOUSE_SCHEMA_VERSION
        rev_cols = {
            r[1] for r in warehouse.conn.execute(
                "PRAGMA table_info(fixture_kickoff_revisions)"
            )
        }
        assert "kickoff_precision" in rev_cols
        # kickoff revision precision contract present (functional):
        # a v3-era revision row reads as 'exact' after migration
        warehouse.upsert_fixture(
            PR141_FX, "eng.1", "2026-03-15T15:00:00+00:00",
            "arsenal", "chelsea",
            provider="football-data",
            provider_fixture_id=None,
            provider_observed_at="2026-03-01T12:00:00+00:00",
            now=PR141_NOW, season="2025-26", occurrence_key="league",
            kickoff_precision="exact",
        )
        assert (
            warehouse.kickoff_precision_as_of(
                PR141_FX, "2026-03-02T00:00:00+00:00"
            )
            == "exact"
        )
        warehouse.close()
        # reopen idempotent after migration
        reopened = FootballWarehouse.open(db)
        assert reopened.conn.execute(
            "PRAGMA user_version"
        ).fetchone()[0] == FOOTBALL_WAREHOUSE_SCHEMA_VERSION
        reopened.close()


class TestP02AvailabilityTime:
    KICKOFF = "2026-03-15T15:00:00+00:00"

    def test_not_yet_available_run_is_rejected(self):
        """Review counterexample: cutoff 15:00Z vs the 12Z global run.
        12:00 <= 15:00 only proves initialisation; with the documented
        4-6h computation/distribution lag the 12Z run is NOT publicly
        available at 15:00 — the selector must fall back to 06Z."""
        assert (
            latest_available_model_run_instant(
                "2026-03-14T15:00:00+00:00"
            )
            == "2026-03-14T06:00"
        )

    def test_cutoff_shortly_after_init_rejects_fresh_run(self):
        """A cutoff 30 minutes after a 12Z init still cannot see the
        12Z run (or even, conservatively, nothing newer than 06Z)."""
        assert (
            latest_available_model_run_instant(
                "2026-03-14T12:30:00+00:00"
            )
            == "2026-03-14T06:00"
        )

    def test_run_becomes_selectable_after_lag(self):
        """12Z init + documented lag is available from 18:00Z on."""
        assert (
            latest_available_model_run_instant(
                "2026-03-14T18:00:00+00:00"
            )
            == "2026-03-14T12:00"
        )

    def test_pit_url_pins_model_and_available_run(self):
        url, run_init = build_pit_forecast_url(
            51.5, -0.12,
            kickoff_at=self.KICKOFF,
            decision_cutoff_at="2026-03-14T15:00:00+00:00",
        )
        assert run_init == "2026-03-14T06:00"  # NOT the 12Z run
        assert "models=" in url  # explicit model pin, not a blend

    def test_pit_ingest_rejects_not_yet_available_run(self, wh, tmp_path):
        """Fail-closed: a caller that forces the 12Z single run at a
        15:00Z cutoff is rejected — initialisation time is not public
        availability time."""
        payload = _single_run_payload(
            "2026-03-14T12:00", "2026-03-15T15:00"
        )
        with pytest.raises(ProviderDataError, match="availab"):
            ingest_weather_forecast(
                wh, payload,
                fixture_id="fx-na",
                kickoff_at=self.KICKOFF,
                fetched_at=PR141_NOW,
                source_url="https://single-runs-api.example/run",
                now=PR141_NOW,
                raw_root=tmp_path / "raw",
                decision_cutoff_at="2026-03-14T15:00:00+00:00",
                run_init="2026-03-14T12:00",
            )

    def test_pit_ingest_accepts_available_run(self, wh, tmp_path):
        """The 06Z run is available by 15:00Z (06+6h <= 15h) and is a
        legal PIT replay; the value stamps the run INITIALISATION
        under its honest name."""
        payload = _single_run_payload(
            "2026-03-14T06:00", "2026-03-15T15:00"
        )
        outcome = ingest_weather_forecast(
            wh, payload,
            fixture_id="fx-ok",
            kickoff_at=self.KICKOFF,
            fetched_at=PR141_NOW,
            source_url="https://single-runs-api.example/run",
            now=PR141_NOW,
            raw_root=tmp_path / "raw",
            decision_cutoff_at="2026-03-14T15:00:00+00:00",
            run_init="2026-03-14T06:00",
        )
        assert outcome.status == "fresh"
        obs = wh.observation_as_of(
            entity_type="fixture", entity_id="fx-ok",
            feature_key="weather", cutoff_at=PR141_NOW,
        )
        value = json.loads(obs["value_json"])
        assert value["model_run_initialised_at"] == (
            "2026-03-14T06:00:00+00:00"
        )

    def test_run_initialised_at_names_what_it_is(self):
        """run_initialised_at is the horizon-start (initialisation)
        reader; no public-availability claim is attached to it."""
        payload = json.loads(
            _single_run_payload("2026-03-14T06:00", "2026-03-15T15:00")
        )
        assert run_initialised_at(payload) == "2026-03-14T06:00:00+00:00"


class TestP03ClubEloLiteralNone:
    def test_literal_none_rank_level_is_missing(self, wh, tmp_path):
        """The provider's real missing-value format is the literal
        string "None" (soccerdata maps it to NaN before casting); a
        row with Rank=None and Level=None must ingest without rank/
        level — never reject the batch."""
        csv_text = (
            "Rank,Club,Country,Level,From,To,Elo\n"
            "None,Arsenal,ENG,None,2026-01-01,2026-05-01,1950.37\n"
            "1,Chelsea,ENG,1,2026-01-01,2026-05-01,1900.12\n"
        )
        outcome = ingest_clubelo_ratings(
            wh, csv_text,
            fetched_at=PR141_NOW, now=PR141_NOW,
            raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        assert outcome.teams_written == 2
        obs = wh.observation_as_of(
            entity_type="team",
            entity_id="arsenal",
            feature_key="elo",
            cutoff_at=PR141_NOW,
        )
        value = json.loads(obs["value_json"])
        assert value["elo"] == 1950.37
        assert "rank" not in value
        assert "level" not in value
        chelsea = json.loads(
            wh.observation_as_of(
                entity_type="team", entity_id="chelsea",
                feature_key="elo", cutoff_at=PR141_NOW,
            )["value_json"]
        )
        assert chelsea["rank"] == 1
        assert chelsea["level"] == 1



class TestReview5495549623CrossUtcDateBoundary:
    """Boundary regressions at the 00Z/06Z seam, review-provided cases.

    All four use the pinned model's documented availability lag, so each
    expected run satisfies ``init + lag <= cutoff`` (the availability
    invariant the selector must preserve).
    """

    def test_cutoff_03z_selects_previous_day_18z(self):
        # 18:00 + 6h = 00:00 <= 03:00 -> previous-day 18Z is available;
        # same-day 00Z (00:00 + 6h = 06:00 > 03:00) is not.
        assert (
            latest_available_model_run_instant("2026-03-15T03:00:00+00:00")
            == "2026-03-14T18:00"
        )

    def test_cutoff_00z_selects_previous_day_18z(self):
        # Exactly the boundary: previous-day 18Z + 6h == 00:00Z cutoff.
        assert (
            latest_available_model_run_instant("2026-03-15T00:00:00+00:00")
            == "2026-03-14T18:00"
        )

    def test_cutoff_0559z_selects_previous_day_18z(self):
        # One minute before same-day 00Z becomes available.
        assert (
            latest_available_model_run_instant("2026-03-15T05:59:00+00:00")
            == "2026-03-14T18:00"
        )

    def test_cutoff_06z_selects_same_day_00z(self):
        # 00Z + 6h == 06:00Z cutoff -> the seam flips to same-day 00Z.
        assert (
            latest_available_model_run_instant("2026-03-15T06:00:00+00:00")
            == "2026-03-15T00:00"
        )

    def test_pinned_model_lag_unchanged(self):
        # Guard the arithmetic above against silent lag/model changes.
        assert WEATHER_MODEL == "gfs_seamless"
        assert MODEL_RUN_AVAILABILITY_LAG_HOURS == 6.0
# ===========================================================================
# Understat (xG provider) — merged from test_i126_phaseb_understat.py
# ===========================================================================

SEASON_YEAR = 2025
SEASON_LABEL = "2025-26"

FIXTURE_ARSENAL_CHELSEA = canonical_fixture_id(
    "eng.1",
    "arsenal",
    "chelsea",
    season=SEASON_LABEL,
    occurrence_key="league",
)


def _match(
    match_id: str,
    home: str,
    away: str,
    *,
    is_result: bool,
    kickoff_utc: str = "2025-08-15 19:00:00",
    xg: tuple[str, str] | None = None,
    goals: tuple[int, int] | None = None,
    forecast: tuple[str, str, str] | None = ("0.61", "0.22", "0.17"),
) -> dict:
    item: dict = {
        "id": match_id,
        "isResult": is_result,
        "h": {"id": "89", "title": home, "short_title": home[:3].upper()},
        "a": {"id": "90", "title": away, "short_title": away[:3].upper()},
        "datetime": kickoff_utc,
        "forecast": (
            None
            if forecast is None
            else {"w": forecast[0], "d": forecast[1], "l": forecast[2]}
        ),
        "numbers": {},
    }
    if is_result:
        item["goals"] = {"h": goals[0], "a": goals[1]}
        item["xG"] = {"h": xg[0], "a": xg[1]}
    else:
        item["goals"] = {"h": 0, "a": 0}
        item["xG"] = {"h": "0", "a": "0"}
    return item


DATES_DATA = [
    _match(
        "26748",
        "Arsenal",
        "Chelsea",
        is_result=True,
        # stadium-local standard time (see _kickoff_utc)
        kickoff_utc="2025-08-15 19:00:00",
        xg=("2.14", "0.87"),
        goals=(2, 1),
    ),
    _match(
        "26749",
        "Liverpool",
        "Everton",
        is_result=False,
        kickoff_utc="2026-04-11 15:00:00",
    ),
]

DATES_DATA_JSON = json.dumps(DATES_DATA)


def _observations(warehouse, fixture_id: str, feature_key: str) -> list[dict]:
    cursor = warehouse.conn.execute(
        """
        SELECT observed_at, fetched_at, value_json, raw_payload_hash,
               source_status, provider_entity_id
        FROM feature_observations
        WHERE entity_type = 'fixture' AND entity_id = ?
          AND feature_key = ? AND provider = ?
        ORDER BY id
        """,
        (fixture_id, feature_key, PROVIDER),
    )
    columns = [d[0] for d in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


# -- helpers -------------------------------------------------------------


class TestHelpers:
    def test_season_label_roundtrip(self):
        assert season_label_for(2025) == "2025-26"
        assert understat_league_url("EPL", 2025) == (
            "https://understat.com/league/EPL/2025"
        )

    def test_unknown_league_fails_closed(self):
        from trader.football.providers.understat import UNDERSTAT_LEAGUES

        with pytest.raises(ValueError, match="not in the Phase B scope"):
            understat_league_url("Eredivisie", 2025)
        assert "EPL" in UNDERSTAT_LEAGUES

    def test_parse_rejects_non_list(self):
        with pytest.raises(ProviderFetchError, match="non-list"):
            parse_understat_dates_data(json.dumps({"h": []}))


# -- fetch (agent-browser transport) --------------------------------------


class _FakeRunner:
    """Records argv; returns canned stdout per argv prefix."""

    def __init__(self, *, open_output: str = "", eval_output: str = ""):
        self.calls: list[list[str]] = []
        self.open_output = open_output
        self.eval_output = eval_output

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(list(argv))
        if argv and argv[0] == "eval":
            if self.eval_output is None:
                raise RuntimeError("boom: browser died")
            return self.eval_output
        if self.open_output is None:
            raise RuntimeError("boom: browser died")
        return self.open_output


class TestFetchUnderstat:
    def test_happy_path(self):
        runner = _FakeRunner(eval_output=DATES_DATA_JSON)
        payload = fetch_understat_dates_data("EPL", SEASON_YEAR, runner=runner)
        assert json.loads(payload)[0]["id"] == "26748"
        assert runner.calls[0][:2] == ["open", "https://understat.com/league/EPL/2025"]
        assert runner.calls[1][:1] == ["eval"]

    def test_quoted_eval_output_unwrapped(self):
        runner = _FakeRunner(
            eval_output=json.dumps(DATES_DATA_JSON)  # JS string literal
        )
        payload = fetch_understat_dates_data("EPL", SEASON_YEAR, runner=runner)
        assert json.loads(payload) == DATES_DATA

    def test_missing_variable_fails_closed(self):
        runner = _FakeRunner(eval_output="undefined")
        with pytest.raises(ProviderFetchError, match="datesData"):
            fetch_understat_dates_data("EPL", SEASON_YEAR, runner=runner)

    def test_malformed_json_fails_closed(self):
        runner = _FakeRunner(eval_output="{not json at all")
        with pytest.raises(ProviderFetchError, match="not parsable JSON"):
            fetch_understat_dates_data("EPL", SEASON_YEAR, runner=runner)

    def test_runner_outage_fails_closed(self):
        runner = _FakeRunner(open_output=None)
        with pytest.raises(ProviderFetchError, match="agent-browser"):
            fetch_understat_dates_data("EPL", SEASON_YEAR, runner=runner)


# -- ingest ---------------------------------------------------------------


class TestIngestUnderstat:
    def test_normal_ingest(self, wh_fd_universe, tmp_path):
        raw_root = tmp_path / "raw"
        outcome = ingest_understat_league(
            wh_fd_universe,
            DATES_DATA_JSON,
            league="EPL",
            season_year=SEASON_YEAR,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            raw_root=raw_root,
        )
        assert outcome.status == "fresh"
        assert outcome.fixtures_written == 2
        assert outcome.observations_recorded == 3  # 1 xg + 2 forecast
        assert outcome.raw_artifact and Path(outcome.raw_artifact).exists()

        # kickoff: the page's naive datetime is ALREADY UTC (raw-
        # snapshot evidence vs football-data, 2026-09-14 incident) —
        # canonicalized, never zone-shifted
        fixture = wh_fd_universe.get_fixture(FIXTURE_ARSENAL_CHELSEA)
        assert fixture["kickoff_at"] == "2025-08-15T19:00:00+00:00"

        # immutable provider alias on the Understat match id
        assert (
            wh_fd_universe.resolve_fixture(PROVIDER, f"EPL:{SEASON_YEAR}:26748")
            == FIXTURE_ARSENAL_CHELSEA
        )

        # xg observation: knowable at full time (kickoff + 2h)
        xg_rows = _observations(wh_fd_universe, FIXTURE_ARSENAL_CHELSEA, "xg")
        assert len(xg_rows) == 1
        value = json.loads(xg_rows[0]["value_json"])
        assert value == {
            "home_goals": 2,
            "away_goals": 1,
            "home_xg": pytest.approx(2.14),
            "away_xg": pytest.approx(0.87),
        }
        assert xg_rows[0]["observed_at"] == "2025-08-15T21:00:00+00:00"
        assert xg_rows[0]["fetched_at"] == "2026-09-12T12:00:00+00:00"

        # forecast observation: observed at the honest acquisition
        # instant (observed_at == fetched_at), for EVERY match
        fc_rows = _observations(wh_fd_universe, FIXTURE_ARSENAL_CHELSEA, "forecast")
        assert len(fc_rows) == 1
        assert json.loads(fc_rows[0]["value_json"]) == {
            "home_win": pytest.approx(0.61),
            "draw": pytest.approx(0.22),
            "away_win": pytest.approx(0.17),
        }
        assert fc_rows[0]["observed_at"] == UNDERSTAT_NOW

        # unplayed match: schedule identity only, NEVER a fabricated xg
        fixture_liv = canonical_fixture_id(
            "eng.1",
            "liverpool",
            "everton",
            season=SEASON_LABEL,
            occurrence_key="league",
        )
        assert wh_fd_universe.get_fixture(fixture_liv) is not None
        assert _observations(wh_fd_universe, fixture_liv, "xg") == []
        assert len(_observations(wh_fd_universe, fixture_liv, "forecast")) == 1

    def test_reingest_identical_bytes_is_idempotent(self, wh_fd_universe, tmp_path):
        raw_root = tmp_path / "raw"
        args = dict(
            league="EPL",
            season_year=SEASON_YEAR,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            raw_root=raw_root,
        )
        first = ingest_understat_league(wh_fd_universe, DATES_DATA_JSON, **args)
        second = ingest_understat_league(wh_fd_universe, DATES_DATA_JSON, **args)
        assert second.status == "fresh"
        assert second.fixtures_written == first.fixtures_written
        # append-only observations: exact duplicates are NOOPs
        total = wh_fd_universe.conn.execute(
            "SELECT COUNT(*) FROM feature_observations WHERE provider = ?",
            (PROVIDER,),
        ).fetchone()[0]
        assert total == 3

    def test_malformed_xg_fails_closed_atomically(self, wh_fd_universe, tmp_path):
        bad = json.loads(DATES_DATA_JSON)
        bad[0]["xG"] = {"h": "not-a-number", "a": "0.5"}
        with pytest.raises(ProviderFetchError, match="malformed"):
            ingest_understat_league(
                wh_fd_universe,
                json.dumps(bad),
                league="EPL",
                season_year=SEASON_YEAR,
                fetched_at=UNDERSTAT_NOW,
                now=UNDERSTAT_NOW,
                raw_root=tmp_path / "raw",
            )
        # two-pass (P0-3): the batch failed BEFORE any warehouse write
        assert (
            wh_fd_universe.conn.execute(
                "SELECT COUNT(*) FROM feature_observations "
                "WHERE provider = ?",
                (PROVIDER,),
            ).fetchone()[0]
            == 0
        )
        assert (
            wh_fd_universe.conn.execute(
                "SELECT COUNT(*) FROM fixtures"
            ).fetchone()[0] == 0
        )

    def test_unresolved_team_parks_pending_not_dropped(self, wh_fd_universe, tmp_path):
        payload = json.dumps(
            [
                _match(
                    "26999",
                    "Manchester United",
                    "Chelsea",
                    is_result=True,
                    xg=("1.5", "1.0"),
                    goals=(1, 1),
                )
            ]
        )
        outcome = ingest_understat_league(
            wh_fd_universe,
            payload,
            league="EPL",
            season_year=SEASON_YEAR,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
        )
        assert outcome.fixtures_written == 0
        pending = wh_fd_universe.conn.execute(
            "SELECT provider_team_id, suggested_slug FROM provider_team_pending"
        ).fetchall()
        assert pending == [("Manchester United", "manchester-united")]
        assert any("unresolved" in n for n in outcome.notes)
        # nothing fabricated: no observation for the skipped match
        assert (
            wh_fd_universe.conn.execute(
                "SELECT COUNT(*) FROM feature_observations WHERE provider = ?",
                (PROVIDER,),
            ).fetchone()[0]
            == 0
        )


# -- orchestrator isolation ------------------------------------------------


class TestOrchestratorIsolation:
    def test_understat_failure_never_blocks_free_pass(self, wh_fd_universe, tmp_path):
        report = ingest_free_providers(
            wh_fd_universe,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            season_label=SEASON_LABEL,
            divisions=(),  # skip football-data network fetch
            elo_source=None,
            understat_leagues=("EPL",),
            understat_season_year=SEASON_YEAR,
            understat_runner=_FakeRunner(eval_output="undefined"),
            raw_root=tmp_path / "raw",
        )
        assert report.any_fetch_failed
        understat_outcomes = [o for o in report.outcomes if o.provider == PROVIDER]
        assert len(understat_outcomes) == 1
        assert understat_outcomes[0].status == "fetch_failed"
        assert "datesData" in (understat_outcomes[0].error or "")

    def test_unknown_league_slug_isolated_not_fatal(self, wh_fd_universe, tmp_path):
        report = ingest_free_providers(
            wh_fd_universe,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            season_label=SEASON_LABEL,
            divisions=(),
            elo_source=None,
            understat_leagues=("Eredivisie",),
            raw_root=tmp_path / "raw",
        )
        (outcome,) = [o for o in report.outcomes if o.provider == PROVIDER]
        assert outcome.status == "fetch_failed"
        assert "unknown understat league" in (outcome.error or "")


# -- kickoff semantics regression (2026-09-14 drift incident + R1) --------
#
# Root cause (R1 review, raw snapshots, append-only): understat
# datesData naive datetimes are STADIUM-LOCAL STANDARD TIME (DST
# never applied), not UTC:
#   * EPL looks "already UTC" only because England's standard time
#     (GMT) equals UTC — a coincidence.
#     EPL-2025-*.json match 28778 Liverpool vs Bournemouth
#       naive "2025-08-15 19:00:00"; E0-2526 CSV 20:00 BST = 19:00Z
#     EPL-2026-*.json match 31180 Arsenal vs Coventry
#       naive "2026-08-21 19:00:00"; E0-2627 CSV 20:00 BST = 19:00Z
#   * The continental leagues (CET standard, GMT+1) expose it:
#     La_liga  30770 Alaves vs Getafe     naive 17:30; SP1 15/08/2026
#       18:30 CEST wall = 16:30Z
#     Bundesliga 32247 Bayern vs Stuttgart naive 18:30; D1 28/08/2026
#       19:30 CEST wall = 17:30Z
#     Serie_A  31560 Inter vs Monza       naive 16:30; I1 22/08/2026
#       17:30 CEST wall = 15:30Z
#     Ligue_1  31941 Lens vs Auxerre      naive 15:15; F1 22/08/2026
#       16:15 CEST wall = 14:15Z
# Fix: fixed per-country standard offset (eng +0; esp/ger/ita/fra
# +1) subtracted from the naive stamp — no DST zone rules (the
# pre-#220 bug) and no blanket "already-UTC" assumption (the
# original #220 misdiagnosis, contradicted by all four continental
# fixtures).


REAL_RAW_MATCHES = [
    # (match_id, home, away, league, division, country,
    #  raw naive datetime, canonical UTC kickoff)
    ("28778", "Liverpool", "Bournemouth", "EPL", "eng.1", "eng",
     "2025-08-15 19:00:00", "2025-08-15T19:00:00+00:00"),
    ("31180", "Arsenal", "Coventry", "EPL", "eng.1", "eng",
     "2026-08-21 19:00:00", "2026-08-21T19:00:00+00:00"),
    ("31557", "Liverpool", "Bournemouth", "EPL", "eng.1", "eng",
     "2027-05-30 15:00:00", "2027-05-30T15:00:00+00:00"),
    ("30770", "Alaves", "Getafe", "La_liga", "esp.1", "esp",
     "2026-08-15 17:30:00", "2026-08-15T16:30:00+00:00"),
    ("32247", "Bayern Munich", "VfB Stuttgart", "Bundesliga",
     "ger.1", "ger",
     "2026-08-28 18:30:00", "2026-08-28T17:30:00+00:00"),
    ("31560", "Inter", "Monza", "Serie_A", "ita.1", "ita",
     "2026-08-22 16:30:00", "2026-08-22T15:30:00+00:00"),
    ("31941", "Lens", "Auxerre", "Ligue_1", "fra.1", "fra",
     "2026-08-22 15:15:00", "2026-08-22T14:15:00+00:00"),
]


class TestKickoffStandardTimeSemantics:
    """datesData naive datetimes are stadium-local STANDARD time;
    a fixed per-country offset canonicalizes them to UTC and the
    result agrees with football-data's kickoff (duplicate-NOOP)."""

    @pytest.mark.parametrize(
        "match_id,home,away,league,division,country,raw,expected_utc",
        REAL_RAW_MATCHES,
    )
    def test_real_raw_payload_aligns_with_football_data(
        self, wh_fd_universe, tmp_path, match_id, home, away, league, division,
        country, raw, expected_utc,
    ):
        for name in {home, away}:
            team_id = canonical_team_id(name)
            wh_fd_universe.upsert_team(team_id, name, country, now=UNDERSTAT_NOW)
            wh_fd_universe.alias_team("football-data", name, team_id)
        payload = json.dumps(
            [_match(match_id, home, away, is_result=False, kickoff_utc=raw)]
        )
        fid = canonical_fixture_id(
            division,
            canonical_team_id(home),
            canonical_team_id(away),
            season=SEASON_LABEL,
            occurrence_key="league",
        )
        # football-data wrote the (correct) UTC kickoff first, at the
        # same acquisition instant the understat pass will reuse.
        wh_fd_universe.upsert_fixture(
            fid,
            division,
            expected_utc,
            canonical_team_id(home),
            canonical_team_id(away),
            provider="football-data",
            provider_fixture_id=f"csv:{match_id}",
            provider_observed_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            season=SEASON_LABEL,
            occurrence_key="league",
        )
        ingest_understat_league(
            wh_fd_universe,
            payload,
            league=league,
            season_year=2025,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            raw_root=tmp_path / "raw",
        )
        fixture = wh_fd_universe.get_fixture(fid)
        assert fixture is not None
        assert fixture["kickoff_at"] == expected_utc
        # duplicate-NOOP: the AGREEING understat kickoff at the same
        # acquisition instant collapses into the football-data row
        # (same drift-free semantics as
        # test_fixed_parser_aligns_and_stays_fresh).
        rows = wh_fd_universe.conn.execute(
            "SELECT kickoff_at, provider FROM fixture_kickoff_revisions "
            "WHERE canonical_fixture_id = ?",
            (fid,),
        ).fetchall()
        assert rows == [(expected_utc, "football-data")]

    def test_bst_window_no_longer_shifts_one_hour(self, wh_fd_universe, tmp_path):
        """The exact incident class: a 19:00 BST-window datetime used
        to become 18:00Z and collide with football-data's 19:00Z."""
        from trader.football.providers.understat import _kickoff_utc

        assert _kickoff_utc({"id": "31180", "datetime": "2026-08-21 19:00:00"}, "EPL") \
            == "2026-08-21T19:00:00+00:00"

    def test_continental_standard_offset_no_dst(self):
        """CET leagues lose exactly one hour (standard offset), even
        for CEST-window fixtures where wall time is two hours ahead
        of UTC."""
        from trader.football.providers.understat import _kickoff_utc

        assert _kickoff_utc(
            {"id": "32247", "datetime": "2026-08-28 18:30:00"}, "Bundesliga"
        ) == "2026-08-28T17:30:00+00:00"
        assert _kickoff_utc(
            {"id": "31941", "datetime": "2026-08-22 15:15:00"}, "Ligue_1"
        ) == "2026-08-22T14:15:00+00:00"


class TestKickoffDriftIsolation:
    """Orchestrator isolates drift per source; the run survives."""

    def _seed_football_data_kickoff(self, warehouse, fixture_id, kickoff_utc):
        for name in ("Arsenal", "Coventry"):
            warehouse.upsert_team(
            canonical_team_id(name), name, "eng", now=UNDERSTAT_NOW
        )
        warehouse.alias_team("football-data", "Coventry", "coventry")
        # football-data wrote the (correct) kickoff first, at the
        # same acquisition instant the understat pass will reuse.
        warehouse.upsert_fixture(
            fixture_id,
            "eng.1",
            kickoff_utc,
            "arsenal",
            "coventry",
            provider="football-data",
            provider_fixture_id="E0:2026-27:3",
            provider_observed_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            season="2026-27",
            occurrence_key="league",
        )

    def test_drift_conflict_degrades_source_not_run(self, wh_fd_universe, tmp_path):
        fid = canonical_fixture_id(
            "eng.1", "arsenal", "coventry",
            season="2026-27", occurrence_key="league",
        )
        self._seed_football_data_kickoff(
            wh_fd_universe, fid, "2026-08-21T19:00:00+00:00"
        )
        # understat payload claiming 18:00 for the same fixture at
        # the same instant = the pre-fix parser output = drift.
        payload = json.dumps(
            [_match(
                "31180", "Arsenal", "Coventry",
                is_result=False, kickoff_utc="2026-08-21 18:00:00",
            )]
        )
        report = ingest_free_providers(
            wh_fd_universe,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            season_label=SEASON_LABEL,
            divisions=(),
            elo_source=None,
            understat_leagues=("EPL",),
            understat_season_year=2026,
            understat_runner=_FakeRunner(eval_output=payload),
            raw_root=tmp_path / "raw",
        )
        # the run COMPLETED: the drift degraded only this source
        assert report.any_fetch_failed
        (outcome,) = [o for o in report.outcomes if o.provider == PROVIDER]
        assert outcome.status == "fetch_failed"
        assert "KickoffRevisionDriftError" in (outcome.error or "")

    def test_fixed_parser_aligns_and_stays_fresh(self, wh_fd_universe, tmp_path):
        fid = canonical_fixture_id(
            "eng.1", "arsenal", "coventry",
            season="2026-27", occurrence_key="league",
        )
        self._seed_football_data_kickoff(
            wh_fd_universe, fid, "2026-08-21T19:00:00+00:00"
        )
        payload = json.dumps(
            [_match(
                "31180", "Arsenal", "Coventry",
                is_result=False, kickoff_utc="2026-08-21 19:00:00",
            )]
        )
        report = ingest_free_providers(
            wh_fd_universe,
            fetched_at=UNDERSTAT_NOW,
            now=UNDERSTAT_NOW,
            season_label=SEASON_LABEL,
            divisions=(),
            elo_source=None,
            understat_leagues=("EPL",),
            understat_season_year=2026,
            understat_runner=_FakeRunner(eval_output=payload),
            raw_root=tmp_path / "raw",
        )
        assert not report.any_fetch_failed
        (outcome,) = [o for o in report.outcomes if o.provider == PROVIDER]
        assert outcome.status == "fresh"
        # duplicate-NOOP semantics: the revision PK is (fixture,
        # observed_at) with no provider component, so an AGREEING
        # understat kickoff at the same acquisition instant collapses
        # into the football-data row instead of double-writing —
        # history stays append-only and contradiction-free.
        rows = wh_fd_universe.conn.execute(
            "SELECT kickoff_at, provider FROM fixture_kickoff_revisions "
            "WHERE canonical_fixture_id = ?",
            (fid,),
        ).fetchall()
        assert rows == [("2026-08-21T19:00:00+00:00", "football-data")]

    def test_direct_ingest_drift_still_fails_closed(self, wh_fd_universe, tmp_path):
        args = dict(league="EPL", season_year=SEASON_YEAR, fetched_at=UNDERSTAT_NOW,
                    now=UNDERSTAT_NOW, raw_root=tmp_path / "raw")
        ingest_understat_league(wh_fd_universe, DATES_DATA_JSON, **args)
        shifted = json.dumps(
            [_match("26748", "Arsenal", "Chelsea", is_result=True,
                    kickoff_utc="2025-08-15 20:00:00",
                    xg=("2.14", "0.87"), goals=(2, 1))]
        )
        # PR #494 (issue #493): the append-only defense is NOT relaxed,
        # but a contradictory kickoff at the same acquisition instant
        # is now caught per fixture inside the ingest — the drifting
        # fixture is skipped fail-closed and, because the league wrote
        # zero fixtures, the PR #494 review P1 guard rails degrade the
        # outcome (it must never surface as a silent 'fresh').
        outcome = ingest_understat_league(wh_fd_universe, shifted, **args)
        assert outcome.fixtures_written == 0
        assert outcome.status == "fetch_failed"
        assert "KickoffRevisionDriftError" in (outcome.error or "")
