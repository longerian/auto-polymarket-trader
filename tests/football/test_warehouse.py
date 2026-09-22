"""Canonical football warehouse / identity tests (#126 Phase A, per #138 Stage 2).

Merged from the per-issue file ``test_i126_phasea_football_warehouse.py``
(all scenarios preserved).

Hermetic — tmp_path SQLite files only, no network, no live DB, no
trader.db access. Locks:

- football.db isolated from trader.db authority (path env + fail-closed
  live guard, #119 pattern);
- canonical identity + provider alias mapping (immutable aliases);
- point-in-time observation selection with deterministic ordering;
- local 14-day rolling backup policy; football.db never in Git.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
    normalize_name,
)
from trader.football.warehouse import (
    FOOTBALL_BACKUP_KEEP_DAYS,
    FOOTBALL_DB_ENV,
    FOOTBALL_WAREHOUSE_SCHEMA_VERSION,
    FootballWarehouse,
    KickoffRevisionDriftError,
    LiveFootballDatabaseAccessError,
    SnapshotAuditDriftError,
    FixtureIdentityDriftError,
    CompetitionIdentityDriftError,
    backup_football_database,
    default_football_db_path,
    resolve_football_db_path,
)

NOW = "2026-03-14T12:00:00+00:00"
CUTOFF = "2026-03-15T12:00:00+00:00"
KICKOFF = "2026-03-16T15:00:00+00:00"
# P0-7: occurrence_key is now REQUIRED (fail-closed) — every
# canonical fixture carries a stable provider-neutral occurrence
# discriminator (round/stage/leg/ordinal), never kickoff-derived.
FX = canonical_fixture_id(
    "eng.1", "arsenal", "chelsea", season="2026-27",
    occurrence_key="md-29",
)


@pytest.fixture()
def repo_git_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _wh(tmp_path: Path) -> FootballWarehouse:
    return FootballWarehouse.open(tmp_path / "football.db")


def _seeded(tmp_path: Path) -> FootballWarehouse:
    wh = _wh(tmp_path)
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    wh.upsert_team("arsenal", "Arsenal", "England", now=NOW)
    wh.upsert_team("chelsea", "Chelsea", "England", now=NOW)
    wh.alias_team("football-data", "33", "arsenal")
    wh.alias_team("api-football", "42", "arsenal")
    wh.upsert_fixture(
        FX,
        "eng.1",
        KICKOFF,
        "arsenal",
        "chelsea",
        provider="football-data",
        provider_fixture_id="m1",
        provider_observed_at=NOW,
        now=NOW,
        season="2026-27",
        occurrence_key="md-29",
    )
    return wh


# --- identity --------------------------------------------------------------


def test_normalize_and_canonical_ids() -> None:
    assert normalize_name("Manchester  Ünited") == "manchester-united"
    assert canonical_competition_id("ENG", 1) == "eng.1"
    assert canonical_team_id("Arsenal FC") == "arsenal-fc"
    # P0-3: kickoff is NOT part of the canonical fixture identity —
    # reschedules never mint a new id.
    # P0-5: the occurrence discriminator (season + a stable
    # fixture-instance key) IS part of the identity.
    # P0-7: occurrence_key is REQUIRED (fail-closed) and the
    # competition namespace covers non-league competitions
    # (ucl / uel / fifa), not just country.tier.
    assert (
        canonical_fixture_id(
            "eng.1", "arsenal", "chelsea", season="2026-27",
            occurrence_key="md-29",
        )
        == "fx-eng-1-2026-27-arsenal-vs-chelsea-md-29"
    )
    id_no_ko = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="md-29",
    )
    assert "20260316" not in id_no_ko
    # occurrence discriminator round+leg (stable across reschedules)
    assert (
        canonical_fixture_id(
            "eng.1",
            "arsenal",
            "chelsea",
            season="2026-27",
            occurrence_key="md-7",
        )
        == "fx-eng-1-2026-27-arsenal-vs-chelsea-md-7"
    )
    # non-league competition namespace (P0-7)
    assert canonical_competition_id(key="UCL") == "ucl"
    assert canonical_competition_id(key="UEL") == "uel"
    assert canonical_competition_id(key="FIFA") == "fifa"
    with pytest.raises(ValueError):
        canonical_competition_id("eng", 0)
    with pytest.raises(ValueError):
        canonical_competition_id()  # neither league nor key form
    with pytest.raises(ValueError):
        canonical_competition_id("eng", 1, key="ucl")  # ambiguous
    with pytest.raises(ValueError):
        canonical_competition_id("eng")  # country without tier
    # blank occurrence_key is fail-closed, not silently dropped
    with pytest.raises(ValueError):
        canonical_fixture_id(
            "eng.1", "arsenal", "chelsea", season="2026-27",
            occurrence_key="  ",
        )


def test_same_match_different_providers_one_identity(tmp_path) -> None:
    wh = _seeded(tmp_path)
    assert wh.resolve_team("football-data", "33") == "arsenal"
    assert wh.resolve_team("api-football", "42") == "arsenal"
    assert wh.resolve_team("unknown", "33") is None
    wh.close()


def test_alias_rebinding_rejected(tmp_path) -> None:
    wh = _seeded(tmp_path)
    with pytest.raises(ValueError, match="refusing re-alias"):
        wh.alias_team("football-data", "33", "chelsea")
    wh.close()


# --- warehouse isolation (#138: trader.db authority unchanged) -------------


def test_default_path_separate_from_trader_db() -> None:
    assert default_football_db_path().name == "football.db"
    assert default_football_db_path().parent.name == "football"
    assert "trader.db" not in str(default_football_db_path())


def test_env_override_wins(tmp_path, monkeypatch) -> None:
    override = tmp_path / "alt" / "football.db"
    monkeypatch.setenv(FOOTBALL_DB_ENV, str(override))
    assert resolve_football_db_path() == override
    # explicit argument beats env
    assert resolve_football_db_path(tmp_path / "x.db") == tmp_path / "x.db"
    monkeypatch.delenv(FOOTBALL_DB_ENV)
    assert resolve_football_db_path().name == "football.db"


def test_live_db_guard_fails_closed(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test::live_guard")
    monkeypatch.delenv(FOOTBALL_DB_ENV, raising=False)
    with pytest.raises(LiveFootballDatabaseAccessError):
        FootballWarehouse.open()  # would resolve to repo live path
    # symlink alias resolved before the guard
    sneaky = tmp_path / "sneaky.db"
    sneaky.symlink_to(default_football_db_path())
    with pytest.raises(LiveFootballDatabaseAccessError):
        FootballWarehouse.open(sneaky)


def test_no_trader_db_table_leakage(tmp_path) -> None:
    """football.db must not create any trader.db-shaped tables."""
    wh = _seeded(tmp_path)
    names = {
        r[0]
        for r in wh.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    trader_ish = {
        "executions",
        "forecasts",
        "markets",
        "research",
        "risk",
        "settlements",
        "workflow",
    }
    assert names.isdisjoint(trader_ish)
    assert "feature_observations" in names
    assert "team_aliases" in names
    version = wh.conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == FOOTBALL_WAREHOUSE_SCHEMA_VERSION
    wh.close()


# --- point-in-time observation semantics ------------------------------------


def test_observation_as_of_cutoff_semantics(tmp_path) -> None:
    wh = _seeded(tmp_path)
    for stamp, val in (
        ("2026-03-14T06:00:00+00:00", "1830"),
        ("2026-03-15T06:00:00+00:00", "1842"),
        ("2026-03-15T18:00:00+00:00", "1850"),  # after cutoff: hidden
    ):
        wh.record_observation(
            entity_type="team",
            entity_id="arsenal",
            feature_key="elo",
            observed_at=stamp,
            provider="clubelo",
            provider_entity_id="ARS",
            fetched_at=stamp,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash="sha256:" + stamp[-1] * 64,
            value_json=val,
        )
    obs = wh.observation_as_of(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        cutoff_at=CUTOFF,
    )
    assert obs is not None and obs["value_json"] == "1842"
    earlier = wh.observation_as_of(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        cutoff_at="2026-03-14T12:00:00+00:00",
    )
    assert earlier is not None and earlier["value_json"] == "1830"
    never = wh.observation_as_of(
        entity_type="team",
        entity_id="chelsea",
        feature_key="elo",
        cutoff_at=CUTOFF,
    )
    assert never is None
    wh.close()


def test_observation_bad_status_rejected(tmp_path) -> None:
    wh = _seeded(tmp_path)
    with pytest.raises(ValueError, match="source_status"):
        wh.record_observation(
            entity_type="team",
            entity_id="arsenal",
            feature_key="elo",
            observed_at=NOW,
            provider="clubelo",
            provider_entity_id="ARS",
            fetched_at=NOW,
            provider_updated_at=None,
            source_status="guessed",
            raw_payload_hash="sha256:" + "a" * 64,
            value_json=None,
        )
    with pytest.raises(ValueError, match="entity_type"):
        wh.record_observation(
            entity_type="league",
            entity_id="x",
            feature_key="elo",
            observed_at=NOW,
            provider="clubelo",
            provider_entity_id="ARS",
            fetched_at=NOW,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash="sha256:" + "a" * 64,
            value_json=None,
        )
    wh.close()


def test_snapshot_audit_idempotent(tmp_path) -> None:
    wh = _seeded(tmp_path)
    wh.record_snapshot(
        canonical_fixture_id=FX,
        decision_cutoff_at=CUTOFF,
        snapshot_hash="sha256:" + "e" * 64,
        artifact_path="runs/r1/context/x.json",
        now=NOW,
    )
    assert (
        wh.snapshot_hash_for(FX, CUTOFF) == "sha256:" + "e" * 64
    )
    assert wh.snapshot_hash_for(FX, NOW) is None
    wh.close()


# --- PR #140 review regressions (P0-1 / P0-2 / P0-3 / P1) ---------------


def test_fetched_after_cutoff_invisible(tmp_path) -> None:
    """P0-1: provider stamped the fact early, system fetched it late.

    observed_at 06:00 <= cutoff 12:00, but fetched_at 13:00 > cutoff —
    the fact did not exist for the system at decision time and must be
    invisible to the historical replay.
    """
    wh = _seeded(tmp_path)
    wh.record_observation(
        entity_type="team",
        entity_id="chelsea",
        feature_key="elo",
        observed_at="2026-03-15T06:00:00+00:00",
        provider="clubelo",
        provider_entity_id="CHE",
        fetched_at="2026-03-15T13:00:00+00:00",  # after cutoff
        provider_updated_at="2026-03-15T06:00:00+00:00",
        source_status="fresh",
        raw_payload_hash="sha256:" + "f" * 64,
        value_json="1775",
    )
    assert (
        wh.observation_as_of(
            entity_type="team",
            entity_id="chelsea",
            feature_key="elo",
            cutoff_at=CUTOFF,
        )
        is None
    )
    # a later cutoff DOES see it (it is not deleted, just not yet known)
    assert (
        wh.observation_as_of(
            entity_type="team",
            entity_id="chelsea",
            feature_key="elo",
            cutoff_at="2026-03-15T14:00:00+00:00",
        )["value_json"]
        == "1775"
    )
    wh.close()


def test_nonzero_utc_offset_cannot_bypass_pit(tmp_path) -> None:
    """P0-1: mixed-offset ISO lexicographic order != real UTC order.

    - ``14:00+03:00`` (= 11:00 UTC, before cutoff) sorts AFTER the
      cutoff string lexicographically -> naive compare would hide it;
    - ``09:00-05:00`` (= 14:00 UTC, after cutoff) sorts BEFORE the
      cutoff string -> naive compare would leak it.
    Both must be classified by their true UTC instants.
    """
    wh = _seeded(tmp_path)
    wh.record_observation(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        observed_at="2026-03-15T14:00:00+03:00",  # 11:00 UTC <= cutoff
        fetched_at="2026-03-15T14:00:00+03:00",
        provider="clubelo",
        provider_entity_id="ARS",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "1" * 64,
        value_json="1844",
    )
    wh.record_observation(
        entity_type="team",
        entity_id="chelsea",
        feature_key="elo",
        observed_at="2026-03-15T09:00:00-05:00",  # 14:00 UTC > cutoff
        fetched_at="2026-03-15T09:00:00-05:00",
        provider="clubelo",
        provider_entity_id="CHE",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "2" * 64,
        value_json="1777",
    )
    visible = wh.observation_as_of(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        cutoff_at=CUTOFF,
    )
    assert visible is not None and visible["value_json"] == "1844"
    assert (
        wh.observation_as_of(
            entity_type="team",
            entity_id="chelsea",
            feature_key="elo",
            cutoff_at=CUTOFF,
        )
        is None
    )
    # canonical-UTC storage: mixed offsets never reach the tables raw
    assert visible["observed_at"] == "2026-03-15T11:00:00+00:00"
    wh.close()


def test_naive_timestamp_rejected(tmp_path) -> None:
    """P0-1: timezone-naive instants have no PIT meaning -> rejected."""
    wh = _seeded(tmp_path)
    with pytest.raises(ValueError, match="timezone-aware"):
        wh.record_observation(
            entity_type="team",
            entity_id="arsenal",
            feature_key="elo",
            observed_at="2026-03-15T06:00:00",  # naive
            provider="clubelo",
            provider_entity_id="ARS",
            fetched_at="2026-03-15T06:00:05",
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash="sha256:" + "a" * 64,
            value_json=None,
        )
    wh.close()


def test_snapshot_audit_drift_rejected(tmp_path) -> None:
    """P0-2: same (fixture, cutoff) must always map to the same hash.

    Identical re-record is an idempotent NOOP; any hash or path drift
    raises instead of silently rewriting audit evidence.
    """
    wh = _seeded(tmp_path)
    kwargs = dict(
        canonical_fixture_id=FX,
        decision_cutoff_at=CUTOFF,
        snapshot_hash="sha256:" + "e" * 64,
        artifact_path="runs/r1/context/x.json",
        now=NOW,
    )
    wh.record_snapshot(**kwargs)
    wh.record_snapshot(**kwargs)  # idempotent NOOP
    assert wh.snapshot_hash_for(FX, CUTOFF) == "sha256:" + "e" * 64
    with pytest.raises(SnapshotAuditDriftError, match="drift"):
        wh.record_snapshot(
            **kwargs | {"snapshot_hash": "sha256:" + "9" * 64}
        )
    with pytest.raises(SnapshotAuditDriftError, match="drift"):
        wh.record_snapshot(
            **kwargs | {"artifact_path": "runs/r2/context/x.json"}
        )
    # the original audit row survived untouched
    assert wh.snapshot_hash_for(FX, CUTOFF) == "sha256:" + "e" * 64
    wh.close()


def test_fixture_alias_immutable_and_resolvable(tmp_path) -> None:
    """P0-3: provider fixture alias binding (same rules as teams)."""
    wh = _seeded(tmp_path)
    wh.alias_fixture("football-data", "m1", FX)
    wh.alias_fixture("api-football", "9001", FX)
    assert wh.resolve_fixture("football-data", "m1") == FX
    assert wh.resolve_fixture("api-football", "9001") == FX
    assert wh.resolve_fixture("unknown", "m1") is None
    with pytest.raises(ValueError, match="refusing re-alias"):
        wh.alias_fixture("football-data", "m1", "fx-eng-1-chelsea-vs-arsenal")
    wh.close()


def test_competition_alias_accessors(tmp_path) -> None:
    """P1-3: competition alias claim closed with accessor + immutability."""
    wh = _seeded(tmp_path)
    wh.alias_competition("football-data", "PL", "eng.1")
    wh.alias_competition("api-football", "39", "eng.1")
    assert wh.resolve_competition("football-data", "PL") == "eng.1"
    assert wh.resolve_competition("api-football", "39") == "eng.1"
    assert wh.resolve_competition("football-data", "unknown") is None
    with pytest.raises(ValueError, match="refusing re-alias"):
        wh.alias_competition("football-data", "PL", "esp.1")
    wh.close()


# --- competition metadata contract (PR #140 review 5492152952) -------------


def test_league_competition_metadata_roundtrip(tmp_path) -> None:
    """Regression 1: EPL persisted/ read as league + England + tier 1."""
    wh = _wh(tmp_path)
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    got = wh.get_competition("eng.1")
    assert got == {
        "canonical_competition_id": "eng.1",
        "name": "Premier League",
        "competition_kind": "league",
        "country": "England",
        "tier": 1,
    }
    # identical identity metadata re-write is an idempotent NOOP
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    assert wh.get_competition("eng.1")["tier"] == 1
    wh.close()


def test_non_league_no_pseudo_country_tier(tmp_path) -> None:
    """Regression 2: UCL/UEL/FIFA never persist placeholder country/tier."""
    wh = _wh(tmp_path)
    wh.upsert_competition(
        "ucl", "UEFA Champions League", kind="cup", now=NOW
    )
    wh.upsert_competition(
        "uel", "UEFA Europa League", kind="cup", now=NOW
    )
    wh.upsert_competition(
        "fifa", "FIFA World Cup", kind="international", now=NOW
    )
    for cid, kind in (
        ("ucl", "cup"), ("uel", "cup"), ("fifa", "international"),
    ):
        got = wh.get_competition(cid)
        assert got["competition_kind"] == kind
        assert got["country"] is None and got["tier"] is None
    # raw storage check: NULLs persisted, not "Europe"/1 placeholders
    row = wh.conn.execute(
        "SELECT country, tier FROM competitions "
        "WHERE canonical_competition_id = 'ucl'"
    ).fetchone()
    assert row == (None, None)
    # placeholder values on non-league competitions fail closed
    with pytest.raises(ValueError, match="pseudo"):
        wh.upsert_competition(
            "ucl", "UEFA Champions League",
            kind="cup", country="Europe", now=NOW,
        )
    with pytest.raises(ValueError, match="pseudo"):
        wh.upsert_competition(
            "fifa", "FIFA World Cup",
            kind="international", tier=1, now=NOW,
        )
    # league competitions REQUIRE country + tier
    with pytest.raises(ValueError, match="league"):
        wh.upsert_competition(
            "eng.1", "Premier League",
            kind="league", country="England", now=NOW,
        )
    with pytest.raises(ValueError, match="league"):
        wh.upsert_competition(
            "eng.1", "Premier League", kind="league", now=NOW
        )
    with pytest.raises(ValueError):
        wh.upsert_competition(
            "eng.1", "Premier League",
            kind="league", country="England", tier=0, now=NOW,
        )
    with pytest.raises(ValueError):
        wh.upsert_competition("x.1", "X", kind="tournament", now=NOW)
    wh.close()


def test_competition_identity_drift_fail_closed(tmp_path) -> None:
    """Regression 3: static kind/country/tier drift on one id rejected."""
    wh = _wh(tmp_path)
    wh.upsert_competition(
        "ucl", "UEFA Champions League", kind="cup", now=NOW
    )
    # kind flip cup -> international
    with pytest.raises(CompetitionIdentityDriftError):
        wh.upsert_competition(
            "ucl", "UEFA Champions League",
            kind="international", now=NOW,
        )
    # kind flip cup -> league (with legacy placeholder values)
    with pytest.raises(CompetitionIdentityDriftError):
        wh.upsert_competition(
            "ucl", "UEFA Champions League",
            kind="league", country="Europe", tier=1, now=NOW,
        )
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    with pytest.raises(CompetitionIdentityDriftError):
        wh.upsert_competition(
            "eng.1", "Premier League",
            kind="league", country="Spain", tier=1, now=NOW,
        )
    with pytest.raises(CompetitionIdentityDriftError):
        wh.upsert_competition(
            "eng.1", "Premier League",
            kind="league", country="England", tier=2, now=NOW,
        )
    # display-name refresh remains allowed (name is not identity)
    wh.upsert_competition(
        "eng.1", "Premier League (EPL)", kind="league",
        country="England", tier=1, now=NOW,
    )
    assert wh.get_competition("eng.1")["name"] == "Premier League (EPL)"
    wh.close()


# legacy league-shaped competitions contract (schema v1/v2), used to
# prove the additive v3 migration below
_LEGACY_COMPETITIONS = """
CREATE TABLE competitions (
    canonical_competition_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    tier INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""

_LEGACY_FIXTURES_V1 = """
CREATE TABLE fixtures (
    canonical_fixture_id TEXT PRIMARY KEY,
    competition_id TEXT NOT NULL,
    kickoff_at TEXT NOT NULL,
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_fixture_id TEXT,
    provider_observed_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _legacy_row(cid: str, name: str, country: str, tier: int) -> str:
    return (
        f"INSERT INTO competitions VALUES ('{cid}', '{name}', "
        f"'{country}', {tier}, '2026-01-01T00:00:00+00:00')"
    )


def test_v2_to_v3_competition_migration(tmp_path) -> None:
    """Regression 4a: v2 rows readable after v3 migration, version set."""
    db = tmp_path / "football.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(_LEGACY_COMPETITIONS)
    conn.execute(_legacy_row("eng.1", "Premier League", "England", 1))
    # the exact pseudo-semantics the review flagged: UCL as Europe/1
    conn.execute(_legacy_row("ucl", "UEFA Champions League", "Europe", 1))
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()
    wh = FootballWarehouse.open(db)
    version = wh.conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == FOOTBALL_WAREHOUSE_SCHEMA_VERSION
    assert FOOTBALL_WAREHOUSE_SCHEMA_VERSION >= 3
    epl = wh.get_competition("eng.1")
    assert (
        epl["competition_kind"], epl["country"], epl["tier"]
    ) == ("league", "England", 1)
    ucl = wh.get_competition("ucl")
    assert (
        ucl["competition_kind"], ucl["country"], ucl["tier"]
    ) == ("cup", None, None)
    # migrated rows fall under the new drift guard immediately
    with pytest.raises(CompetitionIdentityDriftError):
        wh.upsert_competition(
            "ucl", "UEFA Champions League",
            kind="league", country="Europe", tier=1, now=NOW,
        )
    wh.close()


def test_v1_to_v3_competition_migration(tmp_path) -> None:
    """Regression 4b: v1 rows (incl. fixtures) survive the full chain."""
    db = tmp_path / "football.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(_LEGACY_COMPETITIONS)
    conn.executescript(_LEGACY_FIXTURES_V1)
    conn.execute(_legacy_row("eng.1", "Premier League", "England", 1))
    conn.execute(
        "INSERT INTO fixtures VALUES ("
        "'fx-legacy', 'eng.1', '2026-03-16T15:00:00+00:00', "
        "'arsenal', 'chelsea', 'football-data', 'm1', "
        "'2026-03-14T12:00:00+00:00', '2026-03-14T12:00:00+00:00')"
    )
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()
    wh = FootballWarehouse.open(db)
    assert wh.conn.execute("PRAGMA user_version").fetchone()[0] == (
        FOOTBALL_WAREHOUSE_SCHEMA_VERSION
    )
    epl = wh.get_competition("eng.1")
    assert (
        epl["competition_kind"], epl["country"], epl["tier"]
    ) == ("league", "England", 1)
    fixture = wh.get_fixture("fx-legacy")
    assert fixture is not None
    assert fixture["home_team_id"] == "arsenal"  # row still readable
    assert fixture["season"] == ""  # v2 backfill marker preserved
    wh.close()


def test_kickoff_point_in_time_rebuild_across_reschedule(tmp_path) -> None:
    """P0-3: reschedule keeps identity, kickoff is a versioned PIT fact.

    One provider fixture, kickoff moved across days. The canonical id
    never changes; an old-cutoff rebuild sees the OLD kickoff, a
    post-reschedule cutoff sees the NEW one — hermetic, no snapshot
    rebuild ever reads today's latest kickoff for a historical cutoff.
    """
    wh = _seeded(tmp_path)
    wh.alias_fixture("football-data", "m1", FX)
    NEW_KICKOFF = "2026-03-18T15:00:00+00:00"
    OLD_CUTOFF = CUTOFF  # 2026-03-15T12:00Z, before the reschedule
    RESCHEDULE_SEEN_AT = "2026-03-15T13:00:00+00:00"
    NEW_CUTOFF = "2026-03-16T12:00:00+00:00"

    # pre-reschedule: old cutoff sees the original kickoff
    assert wh.kickoff_as_of(FX, OLD_CUTOFF) == KICKOFF

    # the same provider fixture is rescheduled across days
    wh.upsert_fixture(
        FX,
        "eng.1",
        NEW_KICKOFF,
        "arsenal",
        "chelsea",
        provider="football-data",
        provider_fixture_id="m1",
        provider_observed_at=RESCHEDULE_SEEN_AT,
        now=RESCHEDULE_SEEN_AT,
        season="2026-27",
        occurrence_key="md-29",
    )
    # identity stable, latest operational value updated
    assert wh.get_fixture(FX)["kickoff_at"] == NEW_KICKOFF
    # historical cutoff still rebuilds the pre-reschedule world
    assert wh.kickoff_as_of(FX, OLD_CUTOFF) == KICKOFF
    # post-reschedule cutoff sees the new kickoff
    assert wh.kickoff_as_of(FX, NEW_CUTOFF) == NEW_KICKOFF
    # the provider alias still resolves to the same canonical id
    assert wh.resolve_fixture("football-data", "m1") == FX
    wh.close()


def test_kickoff_revision_drift_rejected(tmp_path) -> None:
    """P0-3: same acquisition instant cannot claim two kickoffs."""
    wh = _seeded(tmp_path)
    with pytest.raises(KickoffRevisionDriftError):
        wh.upsert_fixture(
            FX,
            "eng.1",
            "2026-03-17T15:00:00+00:00",  # different kickoff...
            "arsenal",
            "chelsea",
            provider="football-data",
            provider_fixture_id="m1",
            provider_observed_at=NOW,  # ...at the same observed instant
            now=NOW,
            season="2026-27",
            occurrence_key="md-29",
        )
    wh.close()


# --- PR #140 R3 final review regressions (P0-5 / P0-6 / P1) --------------


def test_fixture_occurrence_identity_discriminators() -> None:
    """P0-5: canonical id carries an occurrence discriminator.

    1. same competition + same pairing + different season/edition
       -> different ids (no permanent cross-season merge);
    2. same occurrence across a cross-day reschedule -> same id
       (mutable kickoff never mints identity);
    3. same edition, repeated pairing (two league meetings) with a
       stable fixture-instance occurrence_key -> different ids;
    4. two providers' fixture aliases for the same occurrence resolve
       onto exactly one canonical id.
    """
    # 1. different editions of the same pairing never merge
    id_2627 = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="md-7",
    )
    id_2728 = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2027-28",
        occurrence_key="md-7",
    )
    assert id_2627 != id_2728

    # 2. identity is kickoff-free: a cross-day reschedule keeps the id
    assert "20260316" not in id_2627 and "20260318" not in id_2627

    # 3. same edition, repeated pairing -> distinct occurrence ids
    first = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="md-7",
    )
    second = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="md-24",
    )
    assert first != second != id_2627


def test_fixture_occurrence_two_providers_one_identity(tmp_path) -> None:
    """P0-5 case 4: provider aliases bind the same occurrence.

    football-data "m1" and api-football "9001" are the SAME match
    occurrence (same edition + pairing); both aliases must resolve to
    exactly one canonical id, and re-aliasing stays immutable.
    """
    wh = _seeded(tmp_path)
    wh.alias_fixture("football-data", "m1", FX)
    wh.alias_fixture("api-football", "9001", FX)
    ids = {
        wh.resolve_fixture("football-data", "m1"),
        wh.resolve_fixture("api-football", "9001"),
    }
    assert ids == {FX}
    # a different occurrence (next season's edition) is a DIFFERENT id
    other = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2027-28",
        occurrence_key="md-7",
    )
    assert other != FX
    with pytest.raises(ValueError, match="refusing re-alias"):
        wh.alias_fixture("api-football", "9001", other)
    wh.close()


# --- PR #140 final review 5492028248 regressions (P0-7) ------------------


def test_ucl_uel_do_not_share_identity() -> None:
    """P0-7 regression 1: UCL vs UEL (same edition + same pairing) are
    DIFFERENT competitions and therefore can never share a canonical
    fixture id, even when every other identity field coincides.
    """
    ucl = canonical_competition_id(key="ucl")
    uel = canonical_competition_id(key="uel")
    assert ucl != uel
    fx_ucl = canonical_fixture_id(
        ucl, "arsenal", "real-madrid", season="2026-27",
        occurrence_key="group-stage-md-5",
    )
    fx_uel = canonical_fixture_id(
        uel, "arsenal", "real-madrid", season="2026-27",
        occurrence_key="group-stage-md-5",
    )
    assert fx_ucl != fx_uel


def test_ucl_group_vs_knockout_distinct_fixture_ids() -> None:
    """P0-7 regression 2: same UCL edition, same home/away pairing,
    group stage vs knockout-stage occurrence -> different fixture ids
    (an optional discriminator used to silently merge these).
    """
    group = canonical_fixture_id(
        "ucl", "arsenal", "real-madrid", season="2026-27",
        occurrence_key="group-a-md-6",
    )
    knockout = canonical_fixture_id(
        "ucl", "arsenal", "real-madrid", season="2026-27",
        occurrence_key="r16-leg1",
    )
    assert group != knockout


def test_occurrence_reschedule_keeps_id(tmp_path) -> None:
    """P0-7 regression 3: any occurrence rescheduled (kickoff moved)
    keeps its canonical id — occurrence_key is never kickoff-derived.
    """
    fx = canonical_fixture_id(
        "ucl", "arsenal", "real-madrid", season="2026-27",
        occurrence_key="r16-leg1",
    )
    assert "20260316" not in fx and "20260318" not in fx
    wh = _wh(tmp_path)
    wh.upsert_competition(
        "ucl", "UEFA Champions League", kind="cup", now=NOW
    )
    wh.upsert_team("arsenal", "Arsenal", "England", now=NOW)
    wh.upsert_team("real-madrid", "Real Madrid", "Spain", now=NOW)
    for kickoff, observed in (
        ("2026-03-16T20:00:00+00:00", NOW),
        ("2026-03-18T20:00:00+00:00", "2026-03-15T13:00:00+00:00"),
    ):
        wh.upsert_fixture(
            fx,
            "ucl",
            kickoff,
            "arsenal",
            "real-madrid",
            provider="football-data",
            provider_fixture_id="u1",
            provider_observed_at=observed,
            now=observed,
            season="2026-27",
            occurrence_key="r16-leg1",
        )
    got = wh.get_fixture(fx)
    assert got is not None
    assert got["canonical_fixture_id"] == fx
    assert got["kickoff_at"] == "2026-03-18T20:00:00+00:00"
    wh.close()


def test_missing_occurrence_discriminator_fails_closed() -> None:
    """P0-7 regression 4: an adapter that cannot resolve a stable
    occurrence discriminator cannot mint a fixture id at all —
    identity stays unresolved instead of silently merging two real
    matches onto one id.
    """
    # omitted occurrence_key: required parameter -> TypeError
    with pytest.raises(TypeError):
        canonical_fixture_id(
            "ucl", "arsenal", "real-madrid", season="2026-27"
        )
    # explicit None: fail-closed, not silently dropped
    with pytest.raises(ValueError):
        canonical_fixture_id(
            "ucl", "arsenal", "real-madrid", season="2026-27",
            occurrence_key=None,
        )
    # blank/whitespace: no alphanumeric content -> rejected
    with pytest.raises(ValueError):
        canonical_fixture_id(
            "ucl", "arsenal", "real-madrid", season="2026-27",
            occurrence_key="--",
        )


def test_observation_append_only_acquisition_events(tmp_path) -> None:
    """P0-6: acquisition evidence is immutable; re-fetch appends.

    1. write pre-cutoff observation A;
    2. later re-fetch of the SAME provider fact (same observed_at,
       later fetched_at, different payload) inserts a NEW row;
    3. exact duplicate replay is an idempotent NOOP (row count and
       stored bytes unchanged, no semantic drift);
    4. the historical as-of never sees B; a later cutoff
       deterministically does.
    """
    wh = _seeded(tmp_path)
    a = dict(
        entity_type="team",
        entity_id="chelsea",
        feature_key="elo",
        observed_at="2026-03-15T06:00:00+00:00",
        provider="clubelo",
        provider_entity_id="CHE",
        fetched_at="2026-03-15T06:00:05+00:00",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "a" * 64,
        value_json="1775",
    )
    wh.record_observation(**a)  # 1. acquisition A
    count_a = wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations"
    ).fetchone()[0]

    wh.record_observation(**a)  # 3. exact replay: NOOP
    assert wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations"
    ).fetchone()[0] == count_a

    # 2. same provider + same observed_at, later fetch, new payload
    b = a | {
        "fetched_at": "2026-03-15T13:00:00+00:00",
        "raw_payload_hash": "sha256:" + "b" * 64,
        "value_json": "1781",
    }
    wh.record_observation(**b)  # appends, never updates A
    rows = wh.conn.execute(
        """
        SELECT fetched_at, raw_payload_hash, value_json
        FROM feature_observations ORDER BY fetched_at
        """
    ).fetchall()
    assert rows == [
        ("2026-03-15T06:00:05+00:00", "sha256:" + "a" * 64, "1775"),
        ("2026-03-15T13:00:00+00:00", "sha256:" + "b" * 64, "1781"),
    ]

    # 4. deterministic as-of selection over immutable rows
    old = wh.observation_as_of(
        entity_type="team", entity_id="chelsea", feature_key="elo",
        cutoff_at=CUTOFF,
    )
    assert old is not None and old["value_json"] == "1775"
    new = wh.observation_as_of(
        entity_type="team", entity_id="chelsea", feature_key="elo",
        cutoff_at="2026-03-15T14:00:00+00:00",
    )
    assert new is not None and new["value_json"] == "1781"
    wh.close()


def test_fixture_latest_projection_monotonic(tmp_path) -> None:
    """P1-1: out-of-order (older) acquisition never rolls back latest.

    A newer provider_observed_at carrying an OLDER kickoff (late
    provider echo of a stale value) must not overwrite the newest
    kickoff projection.
    """
    wh = _seeded(tmp_path)
    wh.upsert_fixture(
        FX,
        "eng.1",
        "2026-03-18T15:00:00+00:00",  # newest kickoff
        "arsenal",
        "chelsea",
        provider="football-data",
        provider_fixture_id="m1",
        provider_observed_at="2026-03-15T13:00:00+00:00",
        now="2026-03-15T13:00:00+00:00",
        season="2026-27",
        occurrence_key="md-29",
    )
    assert wh.get_fixture(FX)["kickoff_at"] == "2026-03-18T15:00:00+00:00"
    # an out-of-order acquisition with an OLD observed_at + OLD kickoff
    wh.upsert_fixture(
        FX,
        "eng.1",
        KICKOFF,
        "arsenal",
        "chelsea",
        provider="football-data",
        provider_fixture_id="m1",
        provider_observed_at="2026-03-14T09:00:00+00:00",  # older
        now="2026-03-16T00:00:00+00:00",
        season="2026-27",
        occurrence_key="md-29",
    )
    snap = wh.get_fixture(FX)
    assert snap["kickoff_at"] == "2026-03-18T15:00:00+00:00"
    assert (
        snap["kickoff_at"] != snap.get("provider_observed_at")
    )  # no new-timestamp + old-kickoff contradiction
    assert wh.kickoff_as_of(FX, "2026-03-14T10:00:00+00:00") == KICKOFF
    wh.close()


def test_fixture_static_identity_drift_rejected(tmp_path) -> None:
    """P1-2 + P0-7: the full persisted static identity of an existing
    canonical fixture id (competition_key, season/edition,
    occurrence_key, home, away) never changes — any drift is rejected.
    """
    wh = _seeded(tmp_path)
    with pytest.raises(FixtureIdentityDriftError, match="static identity"):
        wh.upsert_fixture(
            FX,
            "esp.1",  # different competition for the SAME canonical id
            KICKOFF,
            "arsenal",
            "chelsea",
            provider="football-data",
            provider_fixture_id="m1",
            provider_observed_at=NOW,
            now=NOW,
            season="2026-27",
            occurrence_key="md-29",
        )
    with pytest.raises(FixtureIdentityDriftError, match="static identity"):
        wh.upsert_fixture(
            FX,
            "eng.1",
            KICKOFF,
            "tottenham",  # different home team for the SAME id
            "chelsea",
            provider="football-data",
            provider_fixture_id="m1",
            provider_observed_at=NOW,
            now=NOW,
            season="2026-27",
            occurrence_key="md-29",
        )
    # P0-7: season/edition is part of the audited static identity
    with pytest.raises(FixtureIdentityDriftError, match="static identity"):
        wh.upsert_fixture(
            FX,
            "eng.1",
            KICKOFF,
            "arsenal",
            "chelsea",
            provider="football-data",
            provider_fixture_id="m1",
            provider_observed_at=NOW,
            now=NOW,
            season="2027-28",  # edition drift for the SAME id
            occurrence_key="md-29",
        )
    # P0-7: occurrence_key is part of the audited static identity
    with pytest.raises(FixtureIdentityDriftError, match="static identity"):
        wh.upsert_fixture(
            FX,
            "eng.1",
            KICKOFF,
            "arsenal",
            "chelsea",
            provider="football-data",
            provider_fixture_id="m1",
            provider_observed_at=NOW,
            now=NOW,
            season="2026-27",
            occurrence_key="md-30",  # occurrence drift for the SAME id
        )
    # the original identity survived untouched
    fx = wh.get_fixture(FX)
    assert fx["competition_id"] == "eng.1"
    assert fx["home_team_id"] == "arsenal"
    assert fx["away_team_id"] == "chelsea"
    assert fx["season"] == "2026-27"
    assert fx["occurrence_key"] == "md-29"
    wh.close()


# --- backup policy: local-only, 14-day rolling ------------------------------


def test_backup_creates_and_prunes(tmp_path) -> None:
    db = tmp_path / "football.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    conn.close()
    backup_dir = tmp_path / "backups"

    now = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc)
    summary = backup_football_database(db, backup_dir, now=now)
    assert summary.bytes_copied > 0 and summary.pruned == 0
    assert summary.destination.parent == backup_dir

    # a 15-day-old backup falls outside the 14-day window and is pruned
    old_name = "football-" + (
        now - timedelta(days=15)
    ).strftime("%Y%m%dT%H%M%SZ") + ".db"
    stale = backup_dir / old_name
    stale.write_bytes(b"old")
    summary2 = backup_football_database(db, backup_dir, now=now)
    assert summary2.pruned == 1
    assert not stale.exists()
    # non-matching files are never pruned
    keeper = backup_dir / "football-notes.txt"
    keeper.write_text("keep")
    backup_football_database(db, backup_dir, now=now)
    assert keeper.exists()


def test_backup_keep_days_floor(tmp_path) -> None:
    db = tmp_path / "football.db"
    db.write_bytes(b"x")
    with pytest.raises(ValueError):
        backup_football_database(db, tmp_path / "b", keep_days=0)
    with pytest.raises(FileNotFoundError):
        backup_football_database(tmp_path / "missing.db", tmp_path / "b")


def test_backup_policy_defaults() -> None:
    assert FOOTBALL_BACKUP_KEEP_DAYS == 14


def test_football_db_not_in_git(repo_git_root: Path) -> None:
    """football.db is covered by the repo-wide *.db gitignore rule."""
    import subprocess

    res = subprocess.run(
        ["git", "check-ignore", "-v", "data/football/football.db"],
        cwd=repo_git_root,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, (
        "data/football/football.db not gitignored: " + res.stdout + res.stderr
    )
