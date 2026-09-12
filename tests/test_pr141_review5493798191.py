"""PR #141 review 5493798191 — regression tests for the 4 P0 + 2 P1 fixes.

Hermetic (no network): all transports injected, all DBs tmp_path.

- P0-1 Football-Data DST/timezone correctness (E0 BST vs GMT, CEST
  league), dd/mm/yy parse, and the date-only no-fabricated-cutoff rule.
- P0-2 Open-Meteo decision-time PIT: Single Runs selection with
  issuance verified <= decision cutoff; stitched-series rejection.
- P0-3 ClubElo: decimal Elo / optional Rank, provider-scoped
  fail-closed malformed payload (FD + Open-Meteo still land).
- P0-4 snapshot archive cross-run_id idempotence (same audit row,
  same hash, no path drift, no duplicate artifacts).
- P1-1 raw_payload_hash / persist over exact response bytes.
- P1-2 football_ingest --raw-dir default derived from the DB.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from trader.football.identity import canonical_fixture_id
from trader.football.providers import (
    ProviderDataError,
    ProviderFetchError,
    archive_upcoming_fixture_snapshots,
    build_and_persist_snapshot,
    ingest_clubelo_ratings,
    ingest_football_data_season,
    ingest_free_providers,
    ingest_weather_forecast,
    persist_raw_artifact,
)
from trader.football.providers.base import raw_payload_hash
from trader.football.providers.clubelo import clubelo_url
from trader.football.providers.football_data import (
    football_data_csv_url,
)
from trader.football.providers.open_meteo import (
    build_forecast_url,
    build_pit_forecast_url,
    previous_model_run_instant,
)
from trader.football.warehouse import FootballWarehouse
from trader.football.warehouse import SnapshotAuditDriftError

NOW = "2026-09-01T12:00:00+00:00"


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    yield warehouse
    warehouse.close()


def _fd_csv(rows: list[tuple[str, str, str, str]]) -> str:
    """rows: (date, time, home, away) — no scores (unplayed)."""
    lines = [
        "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST"
    ]
    lines += [f"E0,{d},{t},{h},{a},,,,,,," for d, t, h, a in rows]
    return "\n".join(lines) + "\n"


def _fetch_ok(mapping: dict[str, str]):
    def fetch(url: str) -> str:
        if url not in mapping:
            raise ProviderFetchError(f"GET {url} failed: no route")
        return mapping[url]

    return fetch


# == P0-1: Football-Data timezones / DST ====================================


class TestP01Timezones:
    def _kickoff(self, warehouse, tmp_path, *, division, date, time):
        ingest_football_data_season(
            warehouse,
            _fd_csv([(date, time, "Arsenal", "Chelsea")]),
            division=division,
            season_label="2025-26",
            fetched_at=NOW,
            now=NOW,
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
            fetched_at=NOW,
            now=NOW,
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
            fetched_at=NOW,
            now=NOW,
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
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        fx = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season="2025-26", occurrence_key="league",
        )
        assert wh.kickoff_precision(fx) == "date_only"
        report = archive_upcoming_fixture_snapshots(
            wh, cutoff_at="2026-03-14T12:00:00+00:00",
            runs_dir=tmp_path / "runs", run_id="r1", now=NOW,
        )
        assert report.written == []
        assert any(
            "kickoff_precision" in s for s in report.skipped
        ), report.skipped

    def test_parse_date_two_digit_year(self):
        from trader.football.providers.football_data import (
            _parse_date,
        )

        assert _parse_date("17/08/25") == (2025, 8, 17)
        assert _parse_date("17/08/2025") == (2025, 8, 17)
        assert _parse_date("01/02/99") == (1999, 2, 1)
        with pytest.raises(ProviderDataError):
            _parse_date("17/08/005")  # 3-digit year: rejected


# == P0-2: Open-Meteo decision-time PIT (Single Runs) ========================


def _single_run_payload(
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
        payload = _single_run_payload(
            "2026-03-14T06:00", "2026-03-15T15:00"
        )
        outcome = ingest_weather_forecast(
            wh, payload,
            fixture_id="fx-pit",
            kickoff_at=self.KICKOFF,
            fetched_at=NOW,
            source_url=url,
            now=NOW,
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
            feature_key="weather", cutoff_at=NOW,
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
        payload = _single_run_payload(
            "2026-03-14T00:00", "2026-03-15T15:00"
        )  # horizon starts at a different run -> not a single run
        with pytest.raises(ProviderDataError, match="not at the requested"):
            ingest_weather_forecast(
                wh, payload,
                fixture_id="fx-bad",
                kickoff_at=self.KICKOFF,
                fetched_at=NOW,
                source_url=url,
                now=NOW,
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
        payload = _single_run_payload(
            "2026-03-14T18:00", "2026-03-15T15:00"
        )
        with pytest.raises(ProviderDataError, match="AFTER"):
            ingest_weather_forecast(
                wh, payload,
                fixture_id="fx-future",
                kickoff_at=self.KICKOFF,
                fetched_at=NOW,
                source_url=url,
                now=NOW,
                raw_root=tmp_path / "raw",
                decision_cutoff_at=self.CUTOFF,
                run_init="2026-03-14T18:00",  # claims > cutoff
            )


# == P0-3: ClubElo normalization + provider-scoped fail-closed ===============


class TestP03ClubElo:
    def test_decimal_elo_and_blank_rank(self, wh, tmp_path):
        csv_text = (
            "Rank,Club,Country,Level,From,To,Elo\n"
            ",Arsenal,ENG,1,2026-02-01,2026-03-14,1950.37\n"
            "1,Man City,ENG,,2026-02-08,2026-03-14,1912\n"
        )
        ingest_clubelo_ratings(
            wh, csv_text, fetched_at=NOW, now=NOW,
            raw_root=tmp_path / "raw",
        )
        obs = wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=NOW,
        )
        value = json.loads(obs["value_json"])
        assert value["elo"] == 1950.37  # float, not truncated
        assert "rank" not in value  # blank Rank tolerated
        obs_mc = wh.observation_as_of(
            entity_type="team", entity_id="man-city",
            feature_key="elo", cutoff_at=NOW,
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
                wh, csv_text, fetched_at=NOW, now=NOW,
                raw_root=tmp_path / "raw",
            )
        # validate-then-write: NOTHING from the batch landed
        assert wh.observation_as_of(
            entity_type="team", entity_id="arsenal",
            feature_key="elo", cutoff_at=NOW,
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
        weather = _single_run_payload(
            "2026-09-01T12:00", "2026-09-01T15:00"
        )
        from trader.football.providers.open_meteo import (
            forecast_date_window,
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
            wh, fetched_at=NOW, now=NOW,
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
            feature_key="weather", cutoff_at=NOW,
        )
        assert obs is not None and obs["source_status"] == "fresh"


# == P0-4: snapshot archive cross-run_id idempotence =========================


class TestP04ArchiveCrossRunId:
    def _seed(self, warehouse, kickoff="2026-03-15T15:00:00+00:00"):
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
            provider="football-data",
            provider_fixture_id="2526:arsenal:chelsea",
            provider_observed_at="2026-03-13T12:00:00+00:00",
            now=NOW, season="2025-26", occurrence_key="league",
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
        first = build_and_persist_snapshot(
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


# == P1-1: byte-exact raw payload provenance =================================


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


# == P1-2: --raw-dir derived from the DB =====================================


class TestP12RawDirDefault:
    def test_explicit_flag_wins(self):
        from scripts.football_ingest import resolve_raw_root

        assert (
            resolve_raw_root("/tmp/x/football.db", "/custom/raw")
            == "/custom/raw"
        )

    def test_default_derived_from_db_parent(self):
        from scripts.football_ingest import resolve_raw_root

        assert (
            resolve_raw_root("/tmp/smoke/football.db")
            == "/tmp/smoke/raw"
        )
        # canonical DB keeps the canonical default location
        assert (
            resolve_raw_root("data/football/football.db")
            == "data/football/raw"
        )
