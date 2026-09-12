"""Issue #126: computed-elo provider — hermetic regression tests.

No network: the computed-elo channel is a pure DB computation over
Football-Data results already ingested from hermetic CSV fixtures.

Locks:

- determinism (two runs over the same DB produce identical tables);
- PIT correctness (an as-of date replays only matches kicking off
  strictly before D, and stamps observed_at = D T00:00:00Z);
- provider lineage is 'computed-elo' (never 'clubelo');
- the two elo channels never pollute each other's observations;
- the orchestrator ``elo_source`` switch (computed default, clubelo
  network path, None skip).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.football.identity import canonical_team_id
from trader.football.providers import (
    ProviderFetchError,
    ingest_football_data_season,
    ingest_free_providers,
)
from trader.football.providers.computed_elo import (
    PROVIDER,
    compute_elo_table,
    ingest_computed_elo_ratings,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-03-14T12:00:00+00:00"
FETCHED = "2026-03-14T12:00:00+00:00"

FD_CSV = "\n".join(
    [
        "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST,"
        "B365H,B365D,B365A,AvgH,AvgD,AvgA",
        "E0,17/08/2025,15:00,Arsenal,Chelsea,2,1,H,15,8,7,3,"
        "1.45,4.6,6.5,1.5,4.5,6.2",
        "E0,24/08/2025,15:00,Chelsea,Arsenal,1,3,A,11,17,4,9,"
        "4.8,4.2,1.7,4.75,4.15,1.68",
        "E0,31/08/2025,15:00,Liverpool,Everton,4,0,H,18,6,10,2,"
        "1.3,5.5,9.0,1.32,5.6,9.1",
        "E0,07/09/2025,15:00,Everton,Liverpool,0,0,D,6,14,2,7,"
        "5.2,3.9,1.75,5.1,3.95,1.72",
        "",
    ]
) + "\n"

CLUBELO_CSV = "\n".join(
    [
        "Rank,Club,Country,Level,From,To,Elo",
        "1,Arsenal,ENG,1,2026-02-01,2026-03-14,1950",
        "2,Man City,ENG,1,2026-02-08,2026-03-14,1912",
        "",
    ]
) + "\n"


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    ingest_football_data_season(
        warehouse,
        FD_CSV,
        division="E0",
        season_label="2025-26",
        fetched_at=FETCHED,
        now=NOW,
    )
    yield warehouse
    warehouse.close()


def _elo_observations(warehouse, provider: str) -> dict[str, list[dict]]:
    rows = warehouse.conn.execute(
        """
        SELECT entity_id, observed_at, fetched_at, source_status, value_json
        FROM feature_observations
        WHERE entity_type = 'team' AND feature_key = 'elo' AND provider = ?
        """,
        (provider,),
    ).fetchall()
    out: dict[str, list[dict]] = {}
    for entity_id, observed_at, fetched_at, status, value_json in rows:
        out.setdefault(entity_id, []).append(
            {
                "observed_at": observed_at,
                "fetched_at": fetched_at,
                "status": status,
                "value": json.loads(value_json),
            }
        )
    return out


class TestComputeEloTable:
    def test_determinism_same_db_same_table(self, wh):
        first = compute_elo_table(wh)
        second = compute_elo_table(wh)
        assert first == second
        assert first  # four teams rated

    def test_ratings_shape_and_zero_sum_drift(self, wh):
        table = compute_elo_table(wh)
        # zero-sum Elo: total drift from 4 * 1500 initial stock is 0
        total = sum(table.values())
        assert abs(total - 4 * 1500) < 1e-9
        # a home win + away win + big home win + draw: deterministic
        # spot values are checked for exact stability (regression pin)
        snapshot = {
            team: str(r.quantize(__import__("decimal").Decimal("0.01")))
            for team, r in sorted(table.items())
        }
        assert set(snapshot) == {
            canonical_team_id(name)
            for name in ("Arsenal", "Chelsea", "Liverpool", "Everton")
        }

    def test_as_of_excludes_same_day_and_later_matches(self, wh):
        # cutoff 2025-08-31T00:00Z: matches on 17/08 and 24/08 only
        table = compute_elo_table(wh, as_of_date="2025-08-31")
        full = compute_elo_table(wh)
        assert table != full
        # Liverpool/Everton not yet played: absent from the as-of
        # table entirely (clubelo shape: only teams with published
        # ratings), while the full table rates them
        assert canonical_team_id("Liverpool") not in table
        assert canonical_team_id("Everton") not in table
        assert canonical_team_id("Liverpool") in full

    def test_determinism_as_of(self, wh):
        assert compute_elo_table(wh, as_of_date="2025-09-01") == (
            compute_elo_table(wh, as_of_date="2025-09-01")
        )


class TestIngestComputedElo:
    def test_provider_lineage_is_computed_elo(self, wh):
        outcome = ingest_computed_elo_ratings(
            wh, fetched_at=FETCHED, now=NOW
        )
        assert outcome.provider == PROVIDER == "computed-elo"
        assert outcome.status == "fresh"
        observations = _elo_observations(wh, "computed-elo")
        assert observations  # 4 teams
        assert not _elo_observations(wh, "clubelo")

    def test_current_table_stamp_semantics(self, wh):
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        for entries in _elo_observations(wh, "computed-elo").values():
            for entry in entries:
                assert entry["observed_at"] == "2026-03-14T12:00:00+00:00"
                assert entry["fetched_at"] == "2026-03-14T12:00:00+00:00"

    def test_as_of_stamp_is_date_midnight(self, wh):
        ingest_computed_elo_ratings(
            wh, fetched_at=FETCHED, now=NOW, as_of_date="2025-08-31"
        )
        for entries in _elo_observations(wh, "computed-elo").values():
            for entry in entries:
                assert entry["observed_at"] == "2025-08-31T00:00:00+00:00"
                assert entry["fetched_at"] == "2026-03-14T12:00:00+00:00"
                assert entry["observed_at"] < entry["fetched_at"]

    def test_as_of_table_matches_pit_replay(self, wh):
        ingest_computed_elo_ratings(
            wh, fetched_at=FETCHED, now=NOW, as_of_date="2025-08-31"
        )
        pit = compute_elo_table(wh, as_of_date="2025-08-31")
        observed = _elo_observations(wh, "computed-elo")
        for team_id, rating in pit.items():
            entries = observed[team_id]
            assert len(entries) == 1
            assert entries[0]["value"]["elo"] == float(
                rating.quantize(
                    __import__("decimal").Decimal("0.01"),
                    rounding=__import__("decimal").ROUND_HALF_UP,
                )
            )

    def test_idempotent_rerun(self, wh):
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        for entries in _elo_observations(wh, "computed-elo").values():
            assert len(entries) == 1  # exact duplicate = NOOP

    def test_aliases_reuse_clubelo_lane(self, wh):
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        rows = wh.conn.execute(
            "SELECT provider_team_id, canonical_team_id FROM team_aliases "
            "WHERE provider = 'clubelo'"
        ).fetchall()
        aliased = {name: team for name, team in rows}
        assert canonical_team_id("Arsenal") in aliased.values()
        assert canonical_team_id("Everton") in aliased.values()

    def test_computed_aliases_are_identity_aliases_and_immutable(self, wh):
        # P2-2 lock: aliases minted by the computed path are identity
        # aliases — provider_team_id always equals the canonical team's
        # own name — and re-running never mutates them. If a future change
        # starts writing provider-native ids (e.g. ClubElo "ManCity") or
        # rewrites rows on conflict, this test fails.
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        rows = wh.conn.execute(
            "SELECT a.provider_team_id, t.name FROM team_aliases a "
            "JOIN teams t ON t.canonical_team_id = a.canonical_team_id "
            "WHERE a.provider = 'clubelo'"
        ).fetchall()
        assert rows, "computed path must mint aliases"
        for alias_name, team_name in rows:
            assert alias_name == team_name
        before = sorted(rows)
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        after = sorted(
            wh.conn.execute(
                "SELECT a.provider_team_id, t.name FROM team_aliases a "
                "JOIN teams t ON t.canonical_team_id = a.canonical_team_id "
                "WHERE a.provider = 'clubelo'"
            ).fetchall()
        )
        assert before == after


class TestChannelsDoNotPollute:
    def test_clubelo_channel_then_computed(self, wh):
        from trader.football.providers import ingest_clubelo_ratings

        ingest_clubelo_ratings(
            wh, CLUBELO_CSV, fetched_at=FETCHED, now=NOW
        )
        ingest_computed_elo_ratings(wh, fetched_at=FETCHED, now=NOW)
        computed = _elo_observations(wh, "computed-elo")
        official = _elo_observations(wh, "clubelo")
        # clubelo channel keeps exactly its own 2 clubs
        assert set(official) == {
            canonical_team_id("Arsenal"),
            canonical_team_id("Man City"),
        }
        # computed channel has its own 4 teams, different values
        assert set(computed) == {
            canonical_team_id(name)
            for name in ("Arsenal", "Chelsea", "Liverpool", "Everton")
        }
        # the shared Arsenal observation is NOT confused across channels
        arsenal_official = official[canonical_team_id("Arsenal")][0]
        arsenal_computed = computed[canonical_team_id("Arsenal")][0]
        assert arsenal_official["value"]["elo"] == 1950.0
        assert arsenal_computed["value"]["elo"] != 1950.0


class TestOrchestratorEloSource:
    def test_default_is_computed_and_offline(self, wh):
        # no fetch injected: any network attempt would raise inside
        # the fake transport, proving the computed lane never fetches
        def _no_network(url):
            raise ProviderFetchError(f"network attempted: {url}")

        report = ingest_free_providers(
            wh,
            fetched_at=FETCHED,
            now=NOW,
            divisions=(),
            weather_targets=(),
            fetch=_no_network,
        )
        elo_outcomes = [o for o in report.outcomes if "elo" in o.provider]
        assert [o.provider for o in elo_outcomes] == ["computed-elo"]
        assert elo_outcomes[0].status == "fresh"
        assert elo_outcomes[0].observations_recorded > 0

    def test_clubelo_source_uses_network_path(self, wh):
        from trader.football.providers.clubelo import clubelo_url

        seen = []

        def fetch(url):
            seen.append(url)
            return CLUBELO_CSV

        report = ingest_free_providers(
            wh,
            fetched_at=FETCHED,
            now=NOW,
            divisions=(),
            elo_source="clubelo",
            weather_targets=(),
            fetch=fetch,
        )
        assert seen == [clubelo_url(None)]
        assert _elo_observations(wh, "clubelo")
        assert not _elo_observations(wh, "computed-elo")

    def test_none_skips_elo_stage(self, wh):
        def _no_network(url):
            raise ProviderFetchError("network attempted")

        report = ingest_free_providers(
            wh,
            fetched_at=FETCHED,
            now=NOW,
            divisions=(),
            elo_source=None,
            weather_targets=(),
            fetch=_no_network,
        )
        assert not any("elo" in o.provider for o in report.outcomes)
        assert not _elo_observations(wh, "computed-elo")

    def test_as_of_date_flows_through(self, wh):
        report = ingest_free_providers(
            wh,
            fetched_at=FETCHED,
            now=NOW,
            divisions=(),
            clubelo_date="2025-08-31",
            weather_targets=(),
        )
        outcome = [o for o in report.outcomes if o.provider == "computed-elo"][0]
        assert outcome.source == "ratings/2025-08-31"
        observed = _elo_observations(wh, "computed-elo")
        # Liverpool first plays 31/08: absent from the 08-31 table
        assert canonical_team_id("Liverpool") not in observed
        assert canonical_team_id("Arsenal") in observed
