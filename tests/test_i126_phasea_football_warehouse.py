"""Issue #126 Phase A (per #138 Stage 2): warehouse / identity tests.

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
    backup_football_database,
    default_football_db_path,
    resolve_football_db_path,
)

NOW = "2026-03-14T12:00:00+00:00"
CUTOFF = "2026-03-15T12:00:00+00:00"
KICKOFF = "2026-03-16T15:00:00+00:00"
FX = canonical_fixture_id("eng.1", "arsenal", "chelsea")


@pytest.fixture()
def repo_git_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _wh(tmp_path: Path) -> FootballWarehouse:
    return FootballWarehouse.open(tmp_path / "football.db")


def _seeded(tmp_path: Path) -> FootballWarehouse:
    wh = _wh(tmp_path)
    wh.upsert_competition("eng.1", "Premier League", "England", 1, now=NOW)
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
    )
    return wh


# --- identity --------------------------------------------------------------


def test_normalize_and_canonical_ids() -> None:
    assert normalize_name("Manchester  Ünited") == "manchester-united"
    assert canonical_competition_id("ENG", 1) == "eng.1"
    assert canonical_team_id("Arsenal FC") == "arsenal-fc"
    # P0-3: kickoff is NOT part of the canonical fixture identity —
    # reschedules never mint a new id.
    assert (
        canonical_fixture_id("eng.1", "arsenal", "chelsea")
        == "fx-eng-1-arsenal-vs-chelsea"
    )
    assert "20260316" not in canonical_fixture_id(
        "eng.1", "arsenal", "chelsea"
    )
    with pytest.raises(ValueError):
        canonical_competition_id("eng", 0)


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
        )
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
