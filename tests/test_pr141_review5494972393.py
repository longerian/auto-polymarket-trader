"""PR #141 re-review 5494972393 — regression tests for the 3 remaining
contract gaps + 1 ClubElo residual.

Hermetic (no network): all transports injected, all DBs tmp_path.

- P0-1 kickoff_precision is versioned on fixture_kickoff_revisions and
  read point-in-time: a date-only -> exact provider upgrade can never
  fabricate a historical precise T-offset cutoff.
- P0-1b the schema SSOT is really v4: fresh DB user_version == 4,
  v3 -> v4 migration lands the revision-level precision contract and
  reopens idempotently.
- P0-2 Open-Meteo PIT selection proves PUBLIC AVAILABILITY
  (init + documented distribution lag <= decision cutoff), not mere
  initialisation <= cutoff; run-initialisation helpers are named for
  what they actually are.
- P0-3 residual: ClubElo literal "None" Rank/Level rows (provider's
  real missing-value format) are treated as missing, not malformed.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trader.football.identity import canonical_fixture_id
from trader.football.providers import (
    ProviderDataError,
    archive_upcoming_fixture_snapshots,
    ingest_clubelo_ratings,
    ingest_football_data_season,
    ingest_weather_forecast,
)
from trader.football.providers.open_meteo import (
    build_pit_forecast_url,
    latest_available_model_run_instant,
    run_initialised_at,
)
from trader.football.warehouse import (
    FOOTBALL_WAREHOUSE_SCHEMA_VERSION,
    FootballWarehouse,
)

NOW = "2026-09-01T12:00:00+00:00"

FX = canonical_fixture_id(
    "eng.1", "arsenal", "chelsea",
    season="2025-26", occurrence_key="league",
)


def _fd_csv(rows: list[tuple[str, str, str, str]]) -> str:
    """rows: (date, time, home, away) — no scores (unplayed)."""
    lines = [
        "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST"
    ]
    lines += [f"E0,{d},{t},{h},{a},,,,,,," for d, t, h, a in rows]
    return "\n".join(lines) + "\n"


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


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    yield warehouse
    warehouse.close()


# == P0-1: kickoff_precision must be PIT-versioned ==========================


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
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        ingest_football_data_season(
            warehouse,
            _fd_csv([("15/03/2026", "15:00", "Arsenal", "Chelsea")]),
            division="E0",
            season_label="2025-26",
            fetched_at=self.T2_FETCH,
            now=NOW,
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
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        assert (
            wh.kickoff_precision_as_of(FX, "2026-03-02T00:00:00+00:00")
            == "date_only"
        )

    def test_t2_exact_upgrade_is_pit_scoped(self, wh, tmp_path):
        """Regression points 2-4: precision follows the cutoff-visible
        revision, never today's latest projection."""
        self._ingest_t1_then_t2(wh, tmp_path)
        # (2) T2 lands as an exact revision visible from T2 on
        assert (
            wh.kickoff_precision_as_of(FX, "2026-03-14T19:00:00+00:00")
            == "exact"
        )
        # (4) cutoff after T2 uses exact
        assert (
            wh.kickoff_precision_as_of(FX, "2026-03-15T14:00:00+00:00")
            == "exact"
        )
        # (3) historical cutoff between T1/T2 is STILL date_only even
        # though the latest projection (fixtures row) is exact now
        assert wh.kickoff_precision(FX) == "exact"  # latest projection
        assert (
            wh.kickoff_precision_as_of(FX, "2026-03-05T12:00:00+00:00")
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
            now=NOW,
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
            now=NOW,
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
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        report = archive_upcoming_fixture_snapshots(
            wh,
            cutoff_at="2026-03-15T14:00:00+00:00",
            runs_dir=tmp_path / "runs",
            run_id="r1",
            now=NOW,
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
            (FX,),
        ).fetchall()
        assert [r[1] for r in rows] == ["date_only", "exact"]


# == P0-1b: schema SSOT must actually be v4 =================================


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
            FX, "eng.1", "2026-03-15T15:00:00+00:00",
            "arsenal", "chelsea",
            provider="football-data",
            provider_fixture_id=None,
            provider_observed_at="2026-03-01T12:00:00+00:00",
            now=NOW, season="2025-26", occurrence_key="league",
            kickoff_precision="exact",
        )
        assert (
            warehouse.kickoff_precision_as_of(
                FX, "2026-03-02T00:00:00+00:00"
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


# == P0-2: Open-Meteo availability-time semantics ===========================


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
                fetched_at=NOW,
                source_url="https://single-runs-api.example/run",
                now=NOW,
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
            fetched_at=NOW,
            source_url="https://single-runs-api.example/run",
            now=NOW,
            raw_root=tmp_path / "raw",
            decision_cutoff_at="2026-03-14T15:00:00+00:00",
            run_init="2026-03-14T06:00",
        )
        assert outcome.status == "fresh"
        obs = wh.observation_as_of(
            entity_type="fixture", entity_id="fx-ok",
            feature_key="weather", cutoff_at=NOW,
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


# == P0-3 residual: ClubElo literal "None" Rank/Level =======================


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
            fetched_at=NOW, now=NOW,
            raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        assert outcome.teams_written == 2
        obs = wh.observation_as_of(
            entity_type="team",
            entity_id="arsenal",
            feature_key="elo",
            cutoff_at=NOW,
        )
        value = json.loads(obs["value_json"])
        assert value["elo"] == 1950.37
        assert "rank" not in value
        assert "level" not in value
        chelsea = json.loads(
            wh.observation_as_of(
                entity_type="team", entity_id="chelsea",
                feature_key="elo", cutoff_at=NOW,
            )["value_json"]
        )
        assert chelsea["rank"] == 1
        assert chelsea["level"] == 1
