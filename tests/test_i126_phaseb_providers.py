"""Issue #126 Phase B (per #138 Stage 3): free provider ingestion tests.

Hermetic — NO network: every adapter takes an injectable ``fetch``
transport; these tests only use fakes and tmp_path SQLite warehouses.
Real-fetch usability is proven by a one-off manual smoke recorded in
the PR body (not CI).

Locks the #138 Stage 3 Done Gate:

- provider adapters have fixture tests (this module);
- freshness / failure semantics observable
  (fresh / unavailable / fetch_failed as explicit states);
- provider failure never blocks the remaining providers or callers;
- natural production samples form a durable snapshot archive
  (deterministic rebuild + immutable artifacts + audit rows).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.football.identity import canonical_fixture_id
from trader.football.providers import (
    FOOTBALL_DATA_DIVISIONS,
    ProviderFetchError,
    RawArtifactConflictError,
    archive_upcoming_fixture_snapshots,
    build_and_persist_snapshot,
    ingest_clubelo_ratings,
    ingest_football_data_season,
    ingest_free_providers,
    ingest_weather_forecast,
    parse_clubelo_csv,
    parse_football_data_csv,
    persist_raw_artifact,
    record_weather_fetch_failure,
    season_code,
    weather_at_kickoff,
)
from trader.football.providers.base import raw_payload_hash
from trader.football.providers.clubelo import clubelo_url
from trader.football.providers.football_data import (
    football_data_csv_url,
)
from trader.football.providers.open_meteo import (
    build_forecast_url,
    parse_forecast_payload,
)
from trader.football.snapshot import load_football_snapshot
from trader.football.warehouse import FootballWarehouse

NOW = "2026-03-14T12:00:00+00:00"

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


# -- ClubElo ----------------------------------------------------------------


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
