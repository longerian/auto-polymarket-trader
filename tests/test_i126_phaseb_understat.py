"""Issue #126 Phase B: Understat xG provider tests.

Hermetic — NO network, NO real agent-browser subprocess: every fetch
goes through an injected fake ``runner``; warehouses are tmp_path
SQLite. Locks the sibling Phase B contract:

- normal ingest: fixtures + xg/forecast observations + immutable
  aliases + raw artifact archive;
- re-ingest of identical bytes is a full idempotent NOOP;
- missing page variable / agent-browser outage / malformed JSON all
  fail closed (:class:`ProviderFetchError`) without partial writes;
- unresolved team titles park in ``provider_team_pending`` — never
  fuzzy-guessed, never silently dropped;
- orchestrator isolation: an understat failure records
  ``fetch_failed`` and never blocks the remaining providers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.football.identity import (
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers import (
    ProviderFetchError,
    ingest_free_providers,
    ingest_understat_league,
    parse_understat_dates_data,
)
from trader.football.providers.understat import (
    PROVIDER,
    fetch_understat_dates_data,
    season_label_for,
    understat_league_url,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-09-12T12:00:00+00:00"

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
    xg: "tuple[str, str] | None" = None,
    goals: "tuple[int, int] | None" = None,
    forecast: "tuple[str, str, str] | None" = ("0.61", "0.22", "0.17"),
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
        kickoff_utc="2025-08-15 19:00:00",  # already UTC (see _kickoff_utc)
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


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    # The provider resolves teams by exact match against the sibling
    # football-data alias universe first — seed it like the real
    # warehouse would be after a season-CSV ingest.
    for name, team_id, country in (
        ("Arsenal", "arsenal", "eng"),
        ("Chelsea", "chelsea", "eng"),
        ("Liverpool", "liverpool", "eng"),
        ("Everton", "everton", "eng"),
    ):
        warehouse.upsert_team(team_id, name, country, now=NOW)
        warehouse.alias_team("football-data", name, team_id)
    yield warehouse
    warehouse.close()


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
    def test_normal_ingest(self, wh, tmp_path):
        raw_root = tmp_path / "raw"
        outcome = ingest_understat_league(
            wh,
            DATES_DATA_JSON,
            league="EPL",
            season_year=SEASON_YEAR,
            fetched_at=NOW,
            now=NOW,
            raw_root=raw_root,
        )
        assert outcome.status == "fresh"
        assert outcome.fixtures_written == 2
        assert outcome.observations_recorded == 3  # 1 xg + 2 forecast
        assert outcome.raw_artifact and Path(outcome.raw_artifact).exists()

        # kickoff: the page's naive datetime is ALREADY UTC (raw-
        # snapshot evidence vs football-data, 2026-09-14 incident) —
        # canonicalized, never zone-shifted
        fixture = wh.get_fixture(FIXTURE_ARSENAL_CHELSEA)
        assert fixture["kickoff_at"] == "2025-08-15T19:00:00+00:00"

        # immutable provider alias on the Understat match id
        assert (
            wh.resolve_fixture(PROVIDER, f"EPL:{SEASON_YEAR}:26748")
            == FIXTURE_ARSENAL_CHELSEA
        )

        # xg observation: knowable at full time (kickoff + 2h)
        xg_rows = _observations(wh, FIXTURE_ARSENAL_CHELSEA, "xg")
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
        fc_rows = _observations(wh, FIXTURE_ARSENAL_CHELSEA, "forecast")
        assert len(fc_rows) == 1
        assert json.loads(fc_rows[0]["value_json"]) == {
            "home_win": pytest.approx(0.61),
            "draw": pytest.approx(0.22),
            "away_win": pytest.approx(0.17),
        }
        assert fc_rows[0]["observed_at"] == NOW

        # unplayed match: schedule identity only, NEVER a fabricated xg
        fixture_liv = canonical_fixture_id(
            "eng.1",
            "liverpool",
            "everton",
            season=SEASON_LABEL,
            occurrence_key="league",
        )
        assert wh.get_fixture(fixture_liv) is not None
        assert _observations(wh, fixture_liv, "xg") == []
        assert len(_observations(wh, fixture_liv, "forecast")) == 1

    def test_reingest_identical_bytes_is_idempotent(self, wh, tmp_path):
        raw_root = tmp_path / "raw"
        args = dict(
            league="EPL",
            season_year=SEASON_YEAR,
            fetched_at=NOW,
            now=NOW,
            raw_root=raw_root,
        )
        first = ingest_understat_league(wh, DATES_DATA_JSON, **args)
        second = ingest_understat_league(wh, DATES_DATA_JSON, **args)
        assert second.status == "fresh"
        assert second.fixtures_written == first.fixtures_written
        # append-only observations: exact duplicates are NOOPs
        total = wh.conn.execute(
            "SELECT COUNT(*) FROM feature_observations WHERE provider = ?",
            (PROVIDER,),
        ).fetchone()[0]
        assert total == 3

    def test_malformed_xg_fails_closed_atomically(self, wh, tmp_path):
        bad = json.loads(DATES_DATA_JSON)
        bad[0]["xG"] = {"h": "not-a-number", "a": "0.5"}
        with pytest.raises(ProviderFetchError, match="malformed"):
            ingest_understat_league(
                wh,
                json.dumps(bad),
                league="EPL",
                season_year=SEASON_YEAR,
                fetched_at=NOW,
                now=NOW,
                raw_root=tmp_path / "raw",
            )
        # two-pass (P0-3): the batch failed BEFORE any warehouse write
        assert (
            wh.conn.execute(
                "SELECT COUNT(*) FROM feature_observations "
                "WHERE provider = ?",
                (PROVIDER,),
            ).fetchone()[0]
            == 0
        )
        assert (
            wh.conn.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0] == 0
        )

    def test_unresolved_team_parks_pending_not_dropped(self, wh, tmp_path):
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
            wh,
            payload,
            league="EPL",
            season_year=SEASON_YEAR,
            fetched_at=NOW,
            now=NOW,
        )
        assert outcome.fixtures_written == 0
        pending = wh.conn.execute(
            "SELECT provider_team_id, suggested_slug FROM provider_team_pending"
        ).fetchall()
        assert pending == [("Manchester United", "manchester-united")]
        assert any("unresolved" in n for n in outcome.notes)
        # nothing fabricated: no observation for the skipped match
        assert (
            wh.conn.execute(
                "SELECT COUNT(*) FROM feature_observations WHERE provider = ?",
                (PROVIDER,),
            ).fetchone()[0]
            == 0
        )


# -- orchestrator isolation ------------------------------------------------


class TestOrchestratorIsolation:
    def test_understat_failure_never_blocks_free_pass(self, wh, tmp_path):
        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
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

    def test_unknown_league_slug_isolated_not_fatal(self, wh, tmp_path):
        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
            season_label=SEASON_LABEL,
            divisions=(),
            elo_source=None,
            understat_leagues=("Eredivisie",),
            raw_root=tmp_path / "raw",
        )
        (outcome,) = [o for o in report.outcomes if o.provider == PROVIDER]
        assert outcome.status == "fetch_failed"
        assert "unknown understat league" in (outcome.error or "")


# -- kickoff semantics regression (2026-09-14 drift incident) ---------------
#
# Evidence chain (raw snapshots, append-only):
#   data/football/raw/understat/EPL-2025-*.json  match 28778:
#     Liverpool vs Bournemouth   datetime "2025-08-15 19:00:00"
#   data/football/raw/understat/EPL-2026-*.json  match 31180:
#     Arsenal vs Coventry        datetime "2026-08-21 19:00:00"
#   data/football/raw/football-data/E0-2526-*.csv (UK wall time):
#     Liverpool vs Bournemouth   15/08/2025 20:00  -> 19:00Z (BST)
#   data/football/raw/football-data/E0-2627-*.csv:
#     Arsenal vs Coventry        21/08/2026 20:00  -> 19:00Z (BST)
# The page's naive datetime EQUALS the football-data UTC kickoff, so
# understat datesData datetimes are UTC already — the old
# stadium-local assumption was off by one hour for every BST/DST
# window fixture (KickoffRevisionDriftError at 2026-09-14 09:35).


REAL_RAW_MATCHES = [
    # (match_id, home, away, raw datetime, canonical UTC kickoff)
    ("28778", "Liverpool", "Bournemouth", "2025-08-15 19:00:00",
     "2025-08-15T19:00:00+00:00"),
    ("31180", "Arsenal", "Coventry", "2026-08-21 19:00:00",
     "2026-08-21T19:00:00+00:00"),
    ("31557", "Liverpool", "Bournemouth", "2027-05-30 15:00:00",
     "2027-05-30T15:00:00+00:00"),
]


class TestKickoffIsAlreadyUtc:
    """datesData naive datetimes canonicalize as UTC, never shifted."""

    @pytest.mark.parametrize(
        "match_id,home,away,raw,expected_utc",
        REAL_RAW_MATCHES,
    )
    def test_real_raw_payload_kickoff_is_utc_verbatim(
        self, wh, tmp_path, match_id, home, away, raw, expected_utc
    ):
        for name in {home, away}:
            team_id = canonical_team_id(name)
            wh.upsert_team(team_id, name, "eng", now=NOW)
            wh.alias_team("football-data", name, team_id)
        payload = json.dumps(
            [_match(match_id, home, away, is_result=False, kickoff_utc=raw)]
        )
        ingest_understat_league(
            wh,
            payload,
            league="EPL",
            season_year=2025,
            fetched_at=NOW,
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        fid = canonical_fixture_id(
            "eng.1",
            canonical_team_id(home),
            canonical_team_id(away),
            season=SEASON_LABEL,
            occurrence_key="league",
        )
        fixture = wh.get_fixture(fid)
        assert fixture is not None
        assert fixture["kickoff_at"] == expected_utc

    def test_bst_window_no_longer_shifts_one_hour(self, wh, tmp_path):
        """The exact incident class: a 19:00 BST-window datetime used
        to become 18:00Z and collide with football-data's 19:00Z."""
        from trader.football.providers.understat import _kickoff_utc

        assert _kickoff_utc({"id": "31180", "datetime": "2026-08-21 19:00:00"}, "EPL") \
            == "2026-08-21T19:00:00+00:00"


class TestKickoffDriftIsolation:
    """Orchestrator isolates drift per source; the run survives."""

    def _seed_football_data_kickoff(self, warehouse, fixture_id, kickoff_utc):
        for name in ("Arsenal", "Coventry"):
            warehouse.upsert_team(canonical_team_id(name), name, "eng", now=NOW)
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
            provider_observed_at=NOW,
            now=NOW,
            season="2026-27",
            occurrence_key="league",
        )

    def test_drift_conflict_degrades_source_not_run(self, wh, tmp_path):
        fid = canonical_fixture_id(
            "eng.1", "arsenal", "coventry",
            season="2026-27", occurrence_key="league",
        )
        self._seed_football_data_kickoff(wh, fid, "2026-08-21T19:00:00+00:00")
        # understat payload claiming 18:00 for the same fixture at
        # the same instant = the pre-fix parser output = drift.
        payload = json.dumps(
            [_match(
                "31180", "Arsenal", "Coventry",
                is_result=False, kickoff_utc="2026-08-21 18:00:00",
            )]
        )
        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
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

    def test_fixed_parser_aligns_and_stays_fresh(self, wh, tmp_path):
        fid = canonical_fixture_id(
            "eng.1", "arsenal", "coventry",
            season="2026-27", occurrence_key="league",
        )
        self._seed_football_data_kickoff(wh, fid, "2026-08-21T19:00:00+00:00")
        payload = json.dumps(
            [_match(
                "31180", "Arsenal", "Coventry",
                is_result=False, kickoff_utc="2026-08-21 19:00:00",
            )]
        )
        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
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
        rows = wh.conn.execute(
            "SELECT kickoff_at, provider FROM fixture_kickoff_revisions "
            "WHERE canonical_fixture_id = ?",
            (fid,),
        ).fetchall()
        assert rows == [("2026-08-21T19:00:00+00:00", "football-data")]

    def test_direct_ingest_drift_still_fails_closed(self, wh, tmp_path):
        from trader.football.warehouse import KickoffRevisionDriftError

        fid = canonical_fixture_id(
            "eng.1", "arsenal", "chelsea",
            season=SEASON_LABEL, occurrence_key="league",
        )
        args = dict(league="EPL", season_year=SEASON_YEAR, fetched_at=NOW,
                    now=NOW, raw_root=tmp_path / "raw")
        ingest_understat_league(wh, DATES_DATA_JSON, **args)
        shifted = json.dumps(
            [_match("26748", "Arsenal", "Chelsea", is_result=True,
                    kickoff_utc="2025-08-15 20:00:00",
                    xg=("2.14", "0.87"), goals=(2, 1))]
        )
        # the append-only defense itself is NOT relaxed: a
        # contradictory kickoff at the same acquisition instant
        # still raises from the direct ingest path.
        with pytest.raises(KickoffRevisionDriftError):
            ingest_understat_league(wh, shifted, **args)
