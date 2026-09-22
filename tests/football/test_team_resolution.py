"""Canonical football T-24 candidate team-name resolution tests (#126).

Merged from the per-issue file ``test_i126_t24_team_name_resolution.py``
(all scenarios preserved).

The 2026-09-12 20:00 T-24 run went 8/8 ``fixture_unresolved``
because ``resolve_fixture_for_candidate`` naive-slugged Polymarket
display names ("RC Celta de Vigo" → ``rc-celta-de-vigo``) while the
warehouse stores Football-Data-style canonical ids (``celta``).

These tests pin the fix: real candidate display names (from that
night's 14 candidates) must resolve to the right
``canonical_fixture_id`` against a temporary warehouse, and an
UNKNOWN team must stay fail-closed (``fixture_unresolved`` /
``LookupError`` — never a fuzzy guess).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trader.football.research_wiring import (
    BUILD_FAILED_PREFIX,
    build_candidate_feature_snapshot,
    resolve_fixture_for_candidate,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-09-12T12:00:00+00:00"

#: (competition_id, comp name, country, tier, home_id, home_name,
#:  away_id, away_name, display home, display away, kickoff UTC,
#:  expected canonical_fixture_id) — mirrors the 2026-09-13 fixtures
#:  from that night's candidate list.
REAL_PAIRS = [
    ("esp.1", "La Liga", "Spain", 1,
     "celta", "Celta", "malaga", "Malaga",
     "RC Celta de Vigo", "Málaga CF",
     "2026-09-13T11:00:00+00:00",
     "fx-esp-1-2026-27-celta-vs-malaga-league"),
    ("eng.1", "Premier League", "England", 1,
     "man-united", "Man United", "man-city", "Man City",
     "Manchester United FC", "Manchester City FC",
     "2026-09-13T15:30:00+00:00",
     "fx-eng-1-2026-27-man-united-vs-man-city-league"),
    ("ger.1", "Bundesliga", "Germany", 1,
     "elversberg", "Elversberg", "bayern-munich", "Bayern Munich",
     "SV 07 Elversberg", "FC Bayern München",
     "2026-09-13T14:30:00+00:00",
     "fx-ger-1-2026-27-elversberg-vs-bayern-munich-league"),
    ("fra.1", "Ligue 1", "France", 1,
     "brest", "Brest", "paris-sg", "Paris SG",
     "Stade Brestois 29", "Paris Saint-Germain FC",
     "2026-09-13T17:45:00+00:00",
     "fx-fra-1-2026-27-brest-vs-paris-sg-league"),
]


def _seed_warehouse(tmp_path: Path) -> FootballWarehouse:
    wh = FootballWarehouse.open(tmp_path / "football.db")
    for comp_id, comp_name, country, tier, *_rest in REAL_PAIRS:
        wh.upsert_competition(
            comp_id, comp_name, kind="league",
            country=country, tier=tier, now=NOW,
        )
    for comp_id, _cn, _c, _t, hid, hname, aid, aname, *_r in REAL_PAIRS:
        wh.upsert_team(hid, hname, "EU", now=NOW)
        wh.upsert_team(aid, aname, "EU", now=NOW)
    for (comp_id, _cn, _c, _t, hid, _hn, aid, _an, _dh, _da,
         kickoff, fixture_id) in REAL_PAIRS:
        wh.upsert_fixture(
            fixture_id, comp_id, kickoff, hid, aid,
            provider="football-data",
            provider_fixture_id=f"{kickoff[:10]}-{hid}-{aid}",
            provider_observed_at=NOW,
            now=NOW,
            season="2026-27",
            occurrence_key="league",
        )
    return wh


def _candidate(home: str, away: str, kickoff: str):
    class _C:  # minimal candidate shape used by the resolver
        pass

    c = _C()
    c.home_team = home
    c.away_team = away
    c.kickoff_utc = datetime.fromisoformat(kickoff)
    return c


class TestRealCandidateNamesResolve:
    @pytest.mark.parametrize(
        "pair", REAL_PAIRS,
        ids=["celta-malaga", "man-united-man-city",
             "elversberg-bayern", "brest-psg"],
    )
    def test_display_names_resolve_to_canonical_fixture(
        self, tmp_path, pair
    ):
        (comp_id, _cn, _c, _t, hid, _hn, aid, _an,
         dhome, daway, kickoff, fixture_id) = pair
        wh = _seed_warehouse(tmp_path)
        try:
            got = resolve_fixture_for_candidate(
                wh, _candidate(dhome, daway, kickoff)
            )
            assert got == fixture_id
            assert hid in got and aid in got
        finally:
            wh.close()

    def test_naive_slug_path_still_works(self, tmp_path):
        # display names that ARE warehouse names ("Celta") keep the
        # legacy direct-slug resolution
        wh = _seed_warehouse(tmp_path)
        try:
            got = resolve_fixture_for_candidate(
                wh,
                _candidate("Celta", "Malaga",
                           "2026-09-13T11:00:00+00:00"),
            )
            assert got == "fx-esp-1-2026-27-celta-vs-malaga-league"
        finally:
            wh.close()


class TestFailClosed:
    def test_unknown_team_fails_closed_lookuperror(self, tmp_path):
        wh = _seed_warehouse(tmp_path)
        try:
            with pytest.raises(LookupError, match="team_unresolved|fixture_unresolved"):
                resolve_fixture_for_candidate(
                    wh,
                    _candidate("Real Madrid Castilla", "Celta",
                               "2026-09-13T11:00:00+00:00"),
                )
        finally:
            wh.close()

    def test_unknown_team_build_status_is_fixture_unresolved(
        self, tmp_path
    ):
        wh = _seed_warehouse(tmp_path)
        try:
            wiring = build_candidate_feature_snapshot(
                wh,
                _candidate("Real Madrid Castilla", "Celta",
                           "2026-09-13T11:00:00+00:00"),
                now=datetime(2026, 9, 12, 12, 0,
                             tzinfo=timezone.utc),
            )
            assert wiring["input_ref"] is None
            assert wiring["feature_snapshot"] is None
            # the precise reason (team_unresolved vs
            # fixture_unresolved) may evolve; the CONTRACT is
            # fail-closed: build_failed:*unresolved, no snapshot
            assert wiring["status"].startswith(BUILD_FAILED_PREFIX)
            assert wiring["status"].endswith("unresolved")
        finally:
            wh.close()

    def test_ambiguous_pairing_fails_closed_valueerror(
            self, tmp_path):
        # two distinct fixtures for the SAME pairing inside the
        # 36h window (e.g. league + cup double header) must raise
        # ValueError(fixture_ambiguous) — never silently pick one
        wh = _seed_warehouse(tmp_path)
        try:
            wh.upsert_fixture(
                "fx-esp-1-2026-27-celta-vs-malaga-cup",
                "esp.1", "2026-09-13T11:00:00+00:00",
                "celta", "malaga",
                provider="football-data",
                provider_fixture_id=(
                    "2026-09-13-celta-malaga-cup"),
                provider_observed_at=NOW,
                now=NOW,
                season="2026-27",
                occurrence_key="cup",
            )
            with pytest.raises(ValueError, match="fixture_ambiguous"):
                resolve_fixture_for_candidate(
                    wh,
                    _candidate("RC Celta de Vigo", "Málaga CF",
                               "2026-09-13T11:00:00+00:00"),
                )
        finally:
            wh.close()

    def test_kickoff_outside_window_still_unresolved(self, tmp_path):
        wh = _seed_warehouse(tmp_path)
        try:
            far = datetime.fromisoformat(
                "2026-09-13T11:00:00+00:00"
            ) + timedelta(days=10)
            with pytest.raises(LookupError, match="fixture_unresolved"):
                resolve_fixture_for_candidate(
                    wh,
                    _candidate("RC Celta de Vigo", "Málaga CF",
                               far.isoformat()),
                )
        finally:
            wh.close()
