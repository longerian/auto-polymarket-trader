"""Issue #443: ESPN euro-cup provider + UCL/UEL warehouse 补源 tests.

Hermetic — NO network: every ESPN fetch goes through an injectable
``fetch`` fake (issue #126 Phase B pattern); warehouses are tmp_path
SQLite. Locked contracts:

- ESPN adapter: scoreboard parsing (fail-closed on malformed
  payloads), identity/alias/observation writes, idempotent re-ingest,
  unplayed fixtures carry schedule identity but NO result;
- five-big-league fallback (#443): an ESPN name canonicalizing onto
  an EXISTING warehouse team NEVER rewrites that domestic row;
- orchestrator isolation (#196 Understat pattern): one competition x
  date outage degrades only its own outcome;
- alias expansion: euro variants resolve through the curated groups
  and the market league mapping covers UCL/UEL (space/underscore
  tolerant, no league regression);
- V1S end-to-end: after an ESPN UCL ingest, a euro candidate resolves
  (``team_unresolved`` 收口) and the saturated PIT snapshot builds
  with the fail-closed leakage scan — including kickoff-truncation of
  matches not fully visible strictly before as_of.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.football.alias_fuzzy import (
    market_competition_id,
    resolve_team_fuzzy,
)
from trader.football.identity import canonical_team_id
from trader.football.pit_saturated import (
    PitLeakageViolation,
    build_pit_saturated_snapshot,
)
from trader.football.providers import espn
from trader.football.providers.base import ProviderFetchError
from trader.football.providers.orchestrator import ingest_free_providers
from trader.football.research_wiring import resolve_fixture_for_candidate
from trader.football.team_aliases import (
    match_team,
    normalize_name,
    resolve_display_team,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-10-21T01:30:00+00:00"
SEASON = "2026-27"


def _team(espn_id: str, name: str) -> dict:
    return {
        "id": espn_id,
        "uid": f"s:600~t:{espn_id}",
        "type": "team",
        "homeAway": "home",
        "team": {
            "id": espn_id,
            "displayName": name,
            "shortDisplayName": name,
            "name": name,
            "abbreviation": name[:3].upper(),
        },
    }


def _event(
    event_id: str,
    kickoff: str,
    home_name: str,
    away_name: str,
    home_id: str,
    away_id: str,
    *,
    completed: bool,
    home_goals: int | None = None,
    away_goals: int | None = None,
    home_shots: int | None = None,
    away_shots: int | None = None,
    home_sot: int | None = None,
    away_sot: int | None = None,
    stage: str = "league-phase",
) -> dict:
    def side(home_away: str, espn_id: str, name: str) -> dict:
        base = _team(espn_id, name)
        base["homeAway"] = home_away
        if completed:
            base["score"] = str(
                home_goals if home_away == "home" else away_goals
            )
            stats = []
            if home_shots is not None:
                shots = home_shots if home_away == "home" else away_shots
                stats.append(
                    {"name": "totalShots", "displayValue": str(shots)}
                )
            if home_sot is not None:
                sot = home_sot if home_away == "home" else away_sot
                stats.append(
                    {"name": "shotsOnTarget", "displayValue": str(sot)}
                )
            if stats:
                base["statistics"] = stats
        return base

    return {
        "id": event_id,
        "uid": f"s:600~e:{event_id}",
        "date": kickoff,
        "name": f"{away_name} at {home_name}",
        "season": {"year": 2026, "type": 14534, "slug": stage},
        "competitions": [
            {
                "id": event_id,
                "date": kickoff,
                "status": {
                    "type": {
                        "id": "28" if completed else "1",
                        "name": (
                            "STATUS_FULL_TIME"
                            if completed
                            else "STATUS_SCHEDULED"
                        ),
                        "state": "post" if completed else "pre",
                        "completed": completed,
                    }
                },
                "competitors": [
                    side("home", home_id, home_name),
                    side("away", away_id, away_name),
                ],
            }
        ],
    }


def _payload(events: list[dict]) -> str:
    return json.dumps(
        {
            "leagues": [
                {
                    "id": "775",
                    "name": "UEFA Champions League",
                    "slug": "uefa.champions",
                    "season": {
                        "year": 2026,
                        "displayName": "2026-27 UEFA Champions League",
                    },
                }
            ],
            "events": events,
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


# -- URL / scope -------------------------------------------------------------


class TestEspnScope:
    def test_url_shapes(self):
        assert espn.scoreboard_url("ucl") == (
            "https://site.api.espn.com/apis/site/v2/sports/soccer/"
            "uefa.champions/scoreboard"
        )
        assert espn.scoreboard_url("uel", "20261020").endswith(
            "/uefa.europa/scoreboard?dates=20261020"
        )

    def test_unknown_competition_fails_closed(self):
        with pytest.raises(ValueError, match="not in the ESPN scope"):
            espn.scoreboard_url("euclidean")

    def test_default_dates_window(self):
        moment = datetime(2026, 10, 21, 1, 30, tzinfo=timezone.utc)
        # #512: lookback 3 + lookahead 4 (midweek UCL/UEL fixtures must
        # be inside the window on Monday/Tuesday mornings)
        assert espn.default_espn_dates(moment) == [
            "20261018",
            "20261019",
            "20261020",
            "20261021",
            "20261022",
            "20261023",
            "20261024",
            "20261025",
        ]


# -- parsing ------------------------------------------------------------------


class TestEspnParse:
    def test_completed_match_with_stats(self):
        events = espn.parse_espn_scoreboard(
            _payload(
                [
                    _event(
                        "401915398",
                        "2026-10-20T19:00Z",
                        "FC Porto",
                        "PSV Eindhoven",
                        "234",
                        "678",
                        completed=True,
                        home_goals=0,
                        away_goals=1,
                        home_shots=8,
                        away_shots=14,
                        home_sot=2,
                        away_sot=6,
                    )
                ]
            )
        )
        assert len(events) == 1
        event = events[0]
        assert event["event_id"] == "401915398"
        assert event["season_label"] == SEASON
        assert event["stage"] == "league-phase"
        assert event["completed"] is True
        assert event["kickoff_utc"] == "2026-10-20T19:00:00+00:00"
        assert event["home"]["goals"] == 0
        assert event["away"]["goals"] == 1
        assert event["home"]["shots"] == 8
        assert event["away"]["sot"] == 6

    def test_unplayed_match_has_no_scores(self):
        events = espn.parse_espn_scoreboard(
            _payload(
                [
                    _event(
                        "401916001",
                        "2026-10-22T19:00Z",
                        "FC Porto",
                        "PSV Eindhoven",
                        "234",
                        "678",
                        completed=False,
                    )
                ]
            )
        )
        event = events[0]
        assert event["completed"] is False
        assert event["home"]["goals"] is None
        assert event["away"]["shots"] is None

    def test_bad_json_fails_closed(self):
        with pytest.raises(espn.ProviderDataError, match="not valid JSON"):
            espn.parse_espn_scoreboard("{not json")

    def test_missing_stage_slug_fails_closed(self):
        payload = json.loads(
            _payload(
                [
                    _event(
                        "1",
                        "2026-10-20T19:00Z",
                        "A",
                        "B",
                        "1",
                        "2",
                        completed=False,
                    )
                ]
            )
        )
        payload["events"][0]["season"] = {"year": 2026}
        with pytest.raises(espn.ProviderDataError, match="season.slug"):
            espn.parse_espn_scoreboard(payload)

    def test_completed_with_unparsable_score_fails_closed(self):
        payload = json.loads(
            _payload(
                [
                    _event(
                        "1",
                        "2026-10-20T19:00Z",
                        "A",
                        "B",
                        "1",
                        "2",
                        completed=True,
                        home_goals=1,
                        away_goals=1,
                    )
                ]
            )
        )
        payload["events"][0]["competitions"][0]["competitors"][0][
            "score"
        ] = "n/a"
        with pytest.raises(espn.ProviderDataError, match="unparsable score"):
            espn.parse_espn_scoreboard(payload)


# -- ingest -------------------------------------------------------------------


class TestEspnIngest:
    def test_identity_alias_observation(self, wh, tmp_path):
        outcome = espn.ingest_espn_scoreboard(
            wh,
            _payload(
                [
                    _event(
                        "401915398",
                        "2026-10-20T19:00Z",
                        "FC Porto",
                        "PSV Eindhoven",
                        "234",
                        "678",
                        completed=True,
                        home_goals=0,
                        away_goals=1,
                        home_shots=8,
                        away_shots=14,
                        home_sot=2,
                        away_sot=6,
                    ),
                    _event(
                        "401916001",
                        "2026-10-22T19:00Z",
                        "Slavia Prague",
                        "AEK Athens",
                        "345",
                        "789",
                        completed=False,
                    ),
                ]
            ),
            competition="ucl",
            fetched_at=NOW,
            now=NOW,
            raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        assert outcome.fixtures_written == 2
        # 4 new euro teams (competition row no longer inflates the
        # teams_written stat — review P3)
        assert outcome.teams_written == 4
        assert outcome.observations_recorded == 1
        assert outcome.raw_artifact and Path(outcome.raw_artifact).exists()

        comp = wh.get_competition("ucl")
        assert comp is not None
        assert comp["competition_kind"] == "cup"
        assert comp["country"] is None and comp["tier"] is None
        assert wh.resolve_competition(espn.PROVIDER, "uefa.champions") == "ucl"
        assert wh.resolve_team(espn.PROVIDER, "234") == "fc-porto"
        assert wh.resolve_team(espn.PROVIDER, "345") == "slavia-prague"

        fixture_id = (
            "fx-ucl-2026-27-fc-porto-vs-psv-eindhoven-league-phase"
        )
        fixture = wh.get_fixture(fixture_id)
        assert fixture is not None
        assert fixture["home_team_id"] == "fc-porto"
        assert fixture["away_team_id"] == "psv-eindhoven"
        assert fixture["occurrence_key"] == "league-phase"
        assert fixture["kickoff_precision"] == "exact"
        assert wh.resolve_fixture(espn.PROVIDER, "401915398") == fixture_id

        observation = wh.observation_as_of(
            entity_type="fixture",
            entity_id=fixture_id,
            feature_key="final_score",
            cutoff_at="9999-01-01T00:00:00+00:00",
        )
        assert observation is not None
        # PIT honesty: observed at full time (~kickoff + 2h), not the
        # fetch instant; fetched_at is the real acquisition time.
        assert observation["observed_at"] == "2026-10-20T21:00:00+00:00"
        assert observation["fetched_at"] == NOW
        value = json.loads(observation["value_json"])
        assert value == {
            "home_goals": 0,
            "away_goals": 1,
            "result": "A",
            "hs": 8,
            "as": 14,
            "hst": 2,
            "ast": 6,
        }

        # unplayed fixture: schedule identity but NO observation
        upcoming = wh.observation_as_of(
            entity_type="fixture",
            entity_id="fx-ucl-2026-27-slavia-prague-vs-aek-athens-league-phase",
            feature_key="final_score",
            cutoff_at="9999-01-01T00:00:00+00:00",
        )
        assert upcoming is None

    def test_idempotent_reingest(self, wh):
        payload = _payload(
            [
                _event(
                    "401915398",
                    "2026-10-20T19:00Z",
                    "FC Porto",
                    "PSV Eindhoven",
                    "234",
                    "678",
                    completed=True,
                    home_goals=0,
                    away_goals=1,
                )
            ]
        )
        first = espn.ingest_espn_scoreboard(
            wh, payload, competition="ucl", fetched_at=NOW, now=NOW
        )
        second = espn.ingest_espn_scoreboard(
            wh, payload, competition="ucl", fetched_at=NOW, now=NOW
        )
        assert first.status == second.status == "fresh"
        rows = wh.conn.execute(
            "SELECT COUNT(*) FROM feature_observations "
            "WHERE feature_key = 'final_score'"
        ).fetchone()[0]
        assert rows == 1  # exact duplicate acquisition = idempotent NOOP

    def test_five_league_team_row_never_rewritten(self, wh):
        # domestic row from a prior Football-Data ingest
        wh.upsert_competition("ger.1", "D1 2026-27", kind="league",
                              country="ger", tier=1, now=NOW)
        wh.upsert_team("stuttgart", "Stuttgart", "ger", now=NOW)
        espn.ingest_espn_scoreboard(
            wh,
            _payload(
                [
                    _event(
                        "401915392",
                        "2026-10-20T19:00Z",
                        "VfB Stuttgart",
                        "Atlético Madrid",
                        "130",
                        "268",
                        completed=True,
                        home_goals=1,
                        away_goals=1,
                    )
                ]
            ),
            competition="ucl",
            fetched_at=NOW,
            now=NOW,
        )
        row = wh.conn.execute(
            "SELECT name, country FROM teams "
            "WHERE canonical_team_id = 'stuttgart'"
        ).fetchone()
        # #443 league fallback: the EXISTING domestic identity is kept
        # byte-untouched; the ESPN id aliases onto it.
        assert tuple(row) == ("Stuttgart", "ger")
        assert wh.resolve_team(espn.PROVIDER, "130") == "stuttgart"
        # euro fixture exists under the cup, domestic row intact
        assert (
            wh.get_fixture(
                "fx-ucl-2026-27-stuttgart-vs-atletico-madrid-league-phase"
            )
            is not None
        )

    def test_unknown_competition_fails_closed(self, wh):
        with pytest.raises(ValueError, match="not in the ESPN scope"):
            espn.ingest_espn_scoreboard(
                wh,
                _payload([]),
                competition="ucls",
                fetched_at=NOW,
                now=NOW,
            )


# -- orchestrator isolation (#196 Understat pattern) ---------------------------


class TestEspnOrchestration:
    def test_espn_failure_isolated(self, wh):
        calls = []

        def fetch(url: str) -> str:
            calls.append(url)
            if "uefa.champions" in url:
                raise ProviderFetchError("GET failed: outage")
            return _payload([])

        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
            divisions=(),  # skip football-data stage
            elo_source=None,  # skip elo stage
            espn_competitions=("ucl", "uel"),
            espn_dates=["20261020"],
            fetch=fetch,
        )
        sources = {o.source: o.status for o in report.outcomes}
        assert sources["uefa.champions/20261020"] == "fetch_failed"
        assert sources["uefa.europa/20261020"] == "fresh"
        assert report.any_fetch_failed is True
        assert len(calls) == 2  # uel still fetched after ucl failed

    def test_unknown_competition_records_outcome_not_crash(self, wh):
        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
            divisions=(),
            elo_source=None,
            espn_competitions=("nope",),
            espn_dates=["20261020"],
            fetch=_fetch_ok({}),
        )
        assert len(report.outcomes) == 1
        assert report.outcomes[0].status == "fetch_failed"
        assert "not in the ESPN scope" in (report.outcomes[0].error or "")

    def test_default_dates_used_when_unset(self, wh):
        seen = []

        def fetch(url: str) -> str:
            seen.append(url)
            return _payload([])

        ingest_free_providers(
            wh,
            fetched_at=NOW,
            now=NOW,
            divisions=(),
            elo_source=None,
            espn_competitions=("ucl",),
            fetch=fetch,
        )
        # #512: 3-day lookback + 4-day lookahead: eight single-date requests
        assert len(seen) == 8
        assert all("dates=2026" in url for url in seen)


# -- alias expansion (#443) ----------------------------------------------------


class TestEuroAliases:
    def test_curated_euro_groups_resolve(self):
        teams = [
            ("slavia-prague", "Slavia Prague"),
            ("fenerbahce", "Fenerbahce"),
            ("psv-eindhoven", "PSV Eindhoven"),
            ("fc-porto", "FC Porto"),
            ("aek-athens", "AEK Athens"),
        ]
        assert resolve_display_team("SK Slavia Praha", teams) == (
            "slavia-prague"
        )
        assert resolve_display_team("Fenerbahce SK", teams) == "fenerbahce"
        assert resolve_display_team("PSV", teams) == "psv-eindhoven"
        assert resolve_display_team("Porto", teams) == "fc-porto"

    def test_euro_groups_stay_disjoint_from_existing(self):
        # import-time guard already crashes on overlap; this pins the
        # shared variants were NOT duplicated into the new groups.
        from trader.football.team_aliases import ALIAS_GROUPS

        flat = [v for group in ALIAS_GROUPS for v in group]
        assert len(flat) == len(set(flat))

    def test_market_competition_covers_euro_cups(self):
        assert market_competition_id("UCL") == "ucl"
        assert market_competition_id("ucl") == "ucl"
        assert market_competition_id("champions_league") == "ucl"
        assert market_competition_id("Uefa Champions League") == "ucl"
        assert market_competition_id("UEFA Champions League") == "ucl"
        assert market_competition_id("uel") == "uel"
        assert market_competition_id("europa league") == "uel"
        assert market_competition_id("UEFA Europa League") == "uel"

    def test_market_competition_no_league_regression(self):
        # underscore/space tolerance must not break the league codes
        assert market_competition_id("la_liga") == "esp.1"
        assert market_competition_id("La Liga") == "esp.1"
        assert market_competition_id("serie_a") == "ita.1"
        assert market_competition_id("EPL") == "eng.1"
        assert market_competition_id(None) is None
        assert market_competition_id("MLS") is None

    def test_bare_ambiguous_euro_names_fail_closed(self):
        # review P1: AEK/Dinamo/Maccabi/Sporting are ambiguous inside
        # the ESPN euro scope (Athens vs Larnaca, Zagreb vs Kyiv,
        # Tel Aviv vs Haifa, CP vs Gijon) — a bare market name must
        # raise team_unresolved, NEVER a persisted silent binding.
        teams = [
            ("aek-athens", "AEK Athens"),
            ("dinamo-zagreb", "GNK Dinamo Zagreb"),
            ("maccabi-tel-aviv", "Maccabi Tel Aviv"),
            ("sporting-cp", "Sporting CP"),
        ]
        for bare in ("AEK", "Dinamo", "Maccabi", "Sporting"):
            with pytest.raises(LookupError):
                resolve_display_team(bare, teams)
        # disambiguated full names still resolve
        assert resolve_display_team("AEK Athens", teams) == "aek-athens"
        assert resolve_display_team("Dinamo Zagreb", teams) == (
            "dinamo-zagreb"
        )
        assert resolve_display_team("Maccabi Tel Aviv", teams) == (
            "maccabi-tel-aviv"
        )
        assert resolve_display_team("Sporting Lisbon", teams) == (
            "sporting-cp"
        )

    def test_non_ascii_espn_names_normalize_into_groups(self):
        # review P2: ESPN live payloads report ``F.C. København`` /
        # ``Bodø/Glimt``; the slug minter drops ø entirely, so without
        # ASCII folding these names could never hit their curated
        # groups (verified live: canonical_team_id('F.C. København')
        # == 'f-c-kbenhavn').
        # dots split into spaces (pre-existing punctuation rule)
        assert normalize_name("F.C. København") == "f c kobenhavn"
        assert normalize_name("FC København") == "fc kobenhavn"
        assert normalize_name("Bodø/Glimt") == "bodo glimt"
        assert normalize_name("Fenerbahçe SK") == "fenerbahce sk"
        # real ESPN warehouse row vs market display name → 100
        matched, candidates = match_team(
            "FC Copenhagen", [("f-c-kbenhavn", "F.C. København")]
        )
        assert matched == "f-c-kbenhavn"
        assert candidates[0].score == 100
        matched, candidates = match_team(
            "Bodo Glimt", [("bodo-glimt", "Bodø/Glimt")]
        )
        assert matched == "bodo-glimt"
        assert candidates[0].score == 100
        # groups still bind through both shapes
        teams = [
            ("f-c-kbenhavn", "F.C. København"),
            ("bodo-glimt", "Bodø/Glimt"),
        ]
        assert resolve_display_team("Copenhagen", teams) == (
            "f-c-kbenhavn"
        )
        assert resolve_display_team("FK Bodø/Glimt", teams) == "bodo-glimt"

    def test_token_fuzzy_resolves_euro_display_names(self):
        teams = [
            ("bodo-glimt", "Bodo/Glimt"),
            ("slovan-bratislava", "Slovan Bratislava"),
        ]
        team_id, _name, method = resolve_team_fuzzy(
            "Bodo Glint", teams, competition_id="ucl"
        )
        assert team_id == "bodo-glimt"
        assert method in ("exact", "token_fuzzy")


# -- V1S end-to-end: resolution 收口 + saturated snapshot ----------------------


def _seed_euro_universe(warehouse: FootballWarehouse) -> str:
    """Seed a small UCL world: two finished matchdays + one upcoming."""
    events = [
        # matchday 1 (Sept)
        _event(
            "9001",
            "2026-09-15T19:00Z",
            "FC Porto",
            "Slavia Prague",
            "234",
            "345",
            completed=True,
            home_goals=2,
            away_goals=0,
            home_shots=12,
            away_shots=6,
            home_sot=5,
            away_sot=2,
        ),
        _event(
            "9002",
            "2026-09-15T19:00Z",
            "PSV Eindhoven",
            "AEK Athens",
            "678",
            "789",
            completed=True,
            home_goals=3,
            away_goals=1,
            home_shots=15,
            away_shots=7,
            home_sot=8,
            away_sot=3,
        ),
        # matchday 2 (Oct 20 — fully visible before the Oct 22 as_of)
        _event(
            "9003",
            "2026-10-20T19:00Z",
            "Slavia Prague",
            "PSV Eindhoven",
            "345",
            "678",
            completed=True,
            home_goals=1,
            away_goals=2,
        ),
        # upcoming matchday 3 target (Oct 22)
        _event(
            "9004",
            "2026-10-22T20:00Z",
            "FC Porto",
            "PSV Eindhoven",
            "234",
            "678",
            completed=False,
        ),
    ]
    espn.ingest_espn_scoreboard(
        warehouse,
        _payload(events),
        competition="ucl",
        fetched_at="2026-10-21T01:30:00+00:00",
        now="2026-10-21T01:30:00+00:00",
    )
    return "fx-ucl-2026-27-fc-porto-vs-psv-eindhoven-league-phase"


class TestV1sEuroEndToEnd:
    def candidate(self):
        return SimpleNamespace(
            home_team="FC Porto",
            away_team="PSV Eindhoven",
            competition="UEFA Champions League",
            kickoff_utc=datetime(2026, 10, 22, 20, 0, tzinfo=timezone.utc),
            market_id="m-euro-1",
        )

    def test_euro_candidate_resolves(self, wh):
        _seed_euro_universe(wh)
        fixture_id = resolve_fixture_for_candidate(wh, self.candidate())
        assert fixture_id == (
            "fx-ucl-2026-27-fc-porto-vs-psv-eindhoven-league-phase"
        )

    def test_team_unresolved_is_closed_for_known_euro_teams(self, wh):
        _seed_euro_universe(wh)
        # pre-#443 this raised team_unresolved (warehouse had no euro
        # teams at all); now the ESPN-seeded set resolves.
        rows = [
            (str(r[0]), str(r[1]))
            for r in wh.conn.execute(
                "SELECT canonical_team_id, name FROM teams"
            ).fetchall()
        ]
        for name, expected in (
            ("Slavia Prague", "slavia-prague"),
            ("AEK Athens", "aek-athens"),
            ("Porto", "fc-porto"),
        ):
            matched, _ = match_team(name, rows)
            assert matched == expected, (name, matched)
        candidate = self.candidate()
        try:
            resolve_fixture_for_candidate(wh, candidate)
        except LookupError as exc:  # pragma: no cover - tripwire
            pytest.fail(f"euro candidate regressed to {exc}")

    def test_unknown_euro_team_still_fails_closed(self, wh):
        _seed_euro_universe(wh)
        candidate = SimpleNamespace(
            home_team="Floriana FC",
            away_team="PSV Eindhoven",
            competition="UEFA Champions League",
            kickoff_utc=datetime(2026, 10, 22, 20, 0, tzinfo=timezone.utc),
            market_id="m-euro-2",
        )
        with pytest.raises(LookupError, match="team_unresolved"):
            resolve_fixture_for_candidate(wh, candidate)

    def test_saturated_snapshot_builds_and_leak_scan_passes(self, wh):
        _seed_euro_universe(wh)
        fixture_id = resolve_fixture_for_candidate(wh, self.candidate())
        snapshot = build_pit_saturated_snapshot(
            wh.conn,
            fixture_id=fixture_id,
            competition_id="ucl",
            season=SEASON,
            kickoff="2026-10-22T20:00:00+00:00",
            home_team_id="fc-porto",
            away_team_id="psv-eindhoven",
        )
        # as_of = kickoff - 24h = Oct 21 20:00Z; all three finished
        # matches (latest kickoff Oct 20 19:00 + 2h buffer) are visible
        assert snapshot["home"]["team_id"] == "fc-porto"
        assert snapshot["away"]["team_id"] == "psv-eindhoven"
        # standings recomputed from the visible euro results only
        assert len(snapshot["standings_window"]) >= 2
        psv_row = next(
            r
            for r in snapshot["standings_window"]
            if r["team_id"] == "psv-eindhoven"
        )
        assert psv_row["P"] == 2 and psv_row["Pts"] == 6
        # recent form pulled from the euro results (shots included)
        psv_recent = snapshot["away"]["recent"]
        assert len(psv_recent) == 2
        assert psv_recent[0]["competition"] == "ucl"
        # matchday-1 vs AEK carries ESPN shots; matchday-2 vs Slavia
        # was seeded without them — honest None, never fabricated
        assert psv_recent[0]["shots_for"] is None
        assert psv_recent[1]["shots_for"] == 15
        # Elo self-computed (not 1500 defaults — matches were played)
        assert snapshot["home"]["elo"] != 1500.0
        assert snapshot["away"]["elo"] != 1500.0
        # H2H: Porto vs PSV have no visible meetings yet — honest empty
        assert snapshot["h2h_last5"] == []

    def test_pit_truncation_excludes_matches_not_yet_visible(self, wh):
        _seed_euro_universe(wh)
        # a fourth finished match kicking off Oct 21 21:00Z — NOT
        # fully visible (kickoff + 2h buffer > as_of Oct 21 20:00Z)
        espn.ingest_espn_scoreboard(
            wh,
            _payload(
                [
                    _event(
                        "9005",
                        "2026-10-21T21:00Z",
                        "AEK Athens",
                        "Slavia Prague",
                        "789",
                        "345",
                        completed=True,
                        home_goals=0,
                        away_goals=3,
                    )
                ]
            ),
            competition="ucl",
            fetched_at="2026-10-21T23:30:00+00:00",
            now="2026-10-21T23:30:00+00:00",
        )
        fixture_id = resolve_fixture_for_candidate(wh, self.candidate())
        snapshot = build_pit_saturated_snapshot(
            wh.conn,
            fixture_id=fixture_id,
            competition_id="ucl",
            season=SEASON,
            kickoff="2026-10-22T20:00:00+00:00",
            home_team_id="fc-porto",
            away_team_id="psv-eindhoven",
        )
        played = {
            m["played_at"]
            for side in ("home", "away")
            for m in snapshot[side]["recent"]
        }
        assert "2026-10-21T21:00:00+00:00" not in played
        # standings only count the strictly-visible matches
        aek_row = next(
            r
            for r in snapshot["standings_window"]
            if r["team_id"] == "aek-athens"
        )
        assert aek_row["P"] == 1  # AEK's Oct 21 match excluded

    def test_leak_scan_refuses_target_result_leak(self, wh):
        """The target fixture's own result must never enter the block.

        After a late result fetch the target match IS finished in the
        warehouse; a caller that builds the snapshot with a kickoff
        anchor whose as_of falls after full time must be refused
        (lab law class 2 — kickoff anchor mismatch), never handed a
        payload containing the target's own result.
        """
        _seed_euro_universe(wh)
        espn.ingest_espn_scoreboard(
            wh,
            _payload(
                [
                    _event(
                        "9004",
                        "2026-10-22T20:00Z",
                        "FC Porto",
                        "PSV Eindhoven",
                        "234",
                        "678",
                        completed=True,
                        home_goals=4,
                        away_goals=0,
                    )
                ]
            ),
            competition="ucl",
            fetched_at="2026-10-22T22:30:00+00:00",
            now="2026-10-22T22:30:00+00:00",
        )
        with pytest.raises(PitLeakageViolation, match="already finished"):
            # as_of = Oct 23 20:00Z — AFTER the target's full time
            # (Oct 22 22:00Z): the target result is visible and must
            # fail the leakage scan instead of entering the payload.
            build_pit_saturated_snapshot(
                wh.conn,
                fixture_id=(
                    "fx-ucl-2026-27-fc-porto-vs-psv-eindhoven-league-phase"
                ),
                competition_id="ucl",
                season=SEASON,
                kickoff="2026-10-24T20:00:00+00:00",
                home_team_id="fc-porto",
                away_team_id="psv-eindhoven",
            )

    def test_domestic_history_blends_into_euro_snapshot(self, wh):
        """#443 league fallback: domestic rows feed euro candidates."""
        _seed_euro_universe(wh)
        # seed a domestic Porto match (eng-style provider row)
        wh.upsert_competition(
            "por.1", "Portugal 1", kind="league", country="por", tier=1,
            now=NOW,
        )
        wh.upsert_team("fc-porto", "FC Porto", "por", now=NOW)
        wh.upsert_fixture(
            "fx-por-1-2026-27-porto-vs-braga-league",
            "por.1",
            "2026-10-18T15:00:00+00:00",
            "fc-porto",
            "braga",
            provider="football-data",
            provider_fixture_id="POR:1",
            provider_observed_at="2026-10-18T17:00:00+00:00",
            now=NOW,
            season=SEASON,
            occurrence_key="league",
        )
        from trader.football.snapshot import canonical_json

        wh.record_observation(
            entity_type="fixture",
            entity_id="fx-por-1-2026-27-porto-vs-braga-league",
            feature_key="final_score",
            observed_at="2026-10-18T17:00:00+00:00",
            provider="football-data",
            provider_entity_id="POR:1",
            fetched_at="2026-10-18T17:30:00+00:00",
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash="sha256:" + "0" * 64,
            value_json=canonical_json(
                {"home_goals": 3, "away_goals": 1, "result": "H"}
            ),
        )
        fixture_id = resolve_fixture_for_candidate(wh, self.candidate())
        snapshot = build_pit_saturated_snapshot(
            wh.conn,
            fixture_id=fixture_id,
            competition_id="ucl",
            season=SEASON,
            kickoff="2026-10-22T20:00:00+00:00",
            home_team_id="fc-porto",
            away_team_id="psv-eindhoven",
        )
        comps = {m["competition"] for m in snapshot["home"]["recent"]}
        assert "por.1" in comps and "ucl" in comps
