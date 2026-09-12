"""Issue #126 Phase D (first slice): FootballFeatureSnapshotV1 builder.

Hermetic, deterministic — no network, no provider keys, no live DB.

Default-OFF scope guard: this slice builds + persists the feature
snapshot append-only; it must NOT touch scheduler / trader decision
chains or any production input_ref (the regime-B switch is a separate
explicit user ruling).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trader.football.features import (
    RECENT_FORM_WINDOW,
    UnknownFixtureError,
    build_feature_snapshot_v1,
    feature_snapshot_hash,
    persist_feature_snapshot_v1,
)
from trader.football.snapshot import canonical_json
from trader.football.warehouse import (
    FOOTBALL_WAREHOUSE_SCHEMA_VERSION,
    FeatureSnapshotDriftError,
    FootballWarehouse,
)

NOW = "2026-03-14T12:00:00+00:00"
DECISION = "2026-03-15T12:00:00+00:00"
KICKOFF = "2026-03-16T15:00:00+00:00"
HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64
FX = "fx-eng-1-2026-27-arsenal-vs-chelsea-md29"
HOME, AWAY = "arsenal", "chelsea"


def _seed(tmp_path: Path) -> FootballWarehouse:
    wh = FootballWarehouse.open(tmp_path / "football.db")
    assert FOOTBALL_WAREHOUSE_SCHEMA_VERSION == 6  # v6 additive migration (provider_team_pending)
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    for team in (HOME, AWAY):
        wh.upsert_team(team, team.title(), "England", now=NOW)
    wh.upsert_fixture(
        FX, "eng.1", KICKOFF, HOME, AWAY,
        provider="football-data",
        provider_fixture_id="2026-03-16-ARS-CHE",
        provider_observed_at=NOW,
        now=NOW,
        season="2026-27",
        occurrence_key="md29",
    )
    return wh


def _obs(
    wh: FootballWarehouse, *,
    entity_type: str, entity_id: str, feature_key: str,
    observed_at: str, fetched_at: str | None = None,
    provider: str = "computed-elo", status: str = "fresh",
    value_json: str | None = None, raw_hash: str = HASH_A,
) -> None:
    wh.record_observation(
        entity_type=entity_type,
        entity_id=entity_id,
        feature_key=feature_key,
        observed_at=observed_at,
        provider=provider,
        provider_entity_id=entity_id,
        fetched_at=fetched_at or observed_at,
        provider_updated_at=None,
        source_status=status,
        raw_payload_hash=raw_hash,
        value_json=value_json,
    )


# --- 1. PIT correctness ----------------------------------------------------


def test_future_observation_never_enters_snapshot(tmp_path):
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-15T18:00:00+00:00",  # after decision
        value_json='{"elo": 1999.0}',
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    elo = payload["home"]["elo"]
    assert elo["value"] is None
    assert elo["reason"] == "no_elo_observation_visible_at_decision_at"
    assert elo["source_breakpoints"] == []
    wh.close()


def test_fetched_after_cutoff_is_invisible(tmp_path):
    """observed_at <= cutoff but fetched_at > cutoff: hindsight block."""
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-14T00:00:00+00:00",
        fetched_at="2026-03-15T13:00:00+00:00",  # after decision
        value_json='{"elo": 1900.0}',
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["home"]["elo"]["value"] is None
    wh.close()


def test_latest_visible_elo_wins(tmp_path):
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-10T00:00:00+00:00",
        value_json='{"elo": 1800.0}',
    )
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-14T00:00:00+00:00",
        value_json='{"elo": 1842.5}',
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["home"]["elo"]["value"] == 1842.5
    assert payload["home"]["elo"]["observed_at"] == (
        "2026-03-14T00:00:00+00:00"
    )
    wh.close()


def test_unknown_fixture_fails_closed(tmp_path):
    wh = _seed(tmp_path)
    with pytest.raises(UnknownFixtureError):
        build_feature_snapshot_v1(
            wh, fixture_id="fx-does-not-exist", decision_at=DECISION
        )
    wh.close()


# --- 2. elo source breakpoints (#126 P2-1) ----------------------------------


def test_elo_source_breakpoints_computed_to_clubelo(tmp_path):
    wh = _seed(tmp_path)
    stamps = [
        ("2026-03-01T00:00:00+00:00", "computed-elo", 1810.0),
        ("2026-03-05T00:00:00+00:00", "computed-elo", 1815.0),
        ("2026-03-09T00:00:00+00:00", "clubelo", 1820.0),  # switch up
        ("2026-03-12T00:00:00+00:00", "computed-elo", 1818.0),  # back
        ("2026-03-14T00:00:00+00:00", "computed-elo", 1825.0),
    ]
    for observed_at, provider, rating in stamps:
        _obs(
            wh, entity_type="team", entity_id=HOME, feature_key="elo",
            observed_at=observed_at, provider=provider,
            value_json=canonical_json({"elo": rating}),
        )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    elo = payload["home"]["elo"]
    assert elo["value"] == 1825.0
    assert elo["provider"] == "computed-elo"
    assert elo["source_breakpoints"] == [
        {
            "observed_at": "2026-03-09T00:00:00+00:00",
            "from": "computed-elo",
            "to": "clubelo",
        },
        {
            "observed_at": "2026-03-12T00:00:00+00:00",
            "from": "clubelo",
            "to": "computed-elo",
        },
    ]
    wh.close()


def test_elo_breakpoints_ignore_future_switch(tmp_path):
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-10T00:00:00+00:00",
        provider="computed-elo", value_json='{"elo": 1810.0}',
    )
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-15T20:00:00+00:00",  # after decision
        provider="clubelo", value_json='{"elo": 1820.0}',
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    elo = payload["home"]["elo"]
    assert elo["provider"] == "computed-elo"
    assert elo["source_breakpoints"] == []
    wh.close()


def test_elo_breakpoints_ignore_post_cutoff_fetch(tmp_path):
    """A pre-cutoff clubelo stamp fetched after the cutoff is invisible."""
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-10T00:00:00+00:00",
        provider="computed-elo", value_json='{"elo": 1810.0}',
    )
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-11T00:00:00+00:00",
        fetched_at="2026-03-16T00:00:00+00:00",
        provider="clubelo", value_json='{"elo": 1820.0}',
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["home"]["elo"]["source_breakpoints"] == []
    assert payload["home"]["elo"]["provider"] == "computed-elo"
    wh.close()


# --- 3. recent form aggregation + PIT window boundary -----------------------


def _prior_match(
    wh: FootballWarehouse, *, label: str, kickoff: str,
    home: str, away: str, home_goals: int, away_goals: int,
    observed_at: str, fetched_at: str | None = None,
) -> None:
    fx = f"fx-prior-{label}"
    wh.upsert_fixture(
        fx, "eng.1", kickoff, home, away,
        provider="football-data",
        provider_fixture_id=label,
        provider_observed_at=kickoff,
        now=NOW,
        season="2026-27",
        occurrence_key=label,
    )
    _obs(
        wh, entity_type="fixture", entity_id=fx,
        feature_key="final_score", observed_at=observed_at,
        fetched_at=fetched_at or observed_at,
        provider="football-data",
        value_json=canonical_json(
            {"home_goals": home_goals, "away_goals": away_goals}
        ),
    )


def test_recent_form_aggregates_last_ten(tmp_path):
    wh = _seed(tmp_path)
    # 12 completed matches; only the 10 most recent by kickoff count.
    for i in range(12):
        day = 28 - i  # 2026-02-28 .. 2026-02-17, newest first
        _prior_match(
            wh, label=f"m{i}", kickoff=f"2026-02-{day:02d}T15:00:00+00:00",
            home=HOME, away="spurs",
            home_goals=2, away_goals=1,
            observed_at=f"2026-02-{day:02d}T17:00:00+00:00",
        )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    form = payload["home"]["recent_form"]
    assert len(form["matches"]) == RECENT_FORM_WINDOW == 10
    assert form["wins"] == 10 and form["draws"] == 0 and form["losses"] == 0
    assert form["goals_for"] == 20 and form["goals_against"] == 10
    assert form["reason"] is None
    # newest-first deterministic ordering
    assert form["matches"][0]["kickoff_at"] == "2026-02-28T15:00:00+00:00"
    wh.close()


def test_recent_form_window_boundary_invisible_score_excluded(tmp_path):
    """A kicked-off match whose score became visible after the cutoff
    (observed or fetched later) is INVISIBLE — no hindsight."""
    wh = _seed(tmp_path)
    # visible match: W
    _prior_match(
        wh, label="visible", kickoff="2026-03-01T15:00:00+00:00",
        home=HOME, away="spurs", home_goals=3, away_goals=0,
        observed_at="2026-03-01T17:00:00+00:00",
    )
    # kicked off before decision, score fetched after — excluded
    _prior_match(
        wh, label="hindsight", kickoff="2026-03-14T20:00:00+00:00",
        home=HOME, away="spurs", home_goals=0, away_goals=5,
        observed_at="2026-03-14T22:00:00+00:00",
        fetched_at="2026-03-15T12:00:01+00:00",
    )
    # observed after decision entirely — excluded
    _prior_match(
        wh, label="future", kickoff="2026-03-14T20:00:00+00:00",
        home=HOME, away="spurs", home_goals=0, away_goals=9,
        observed_at="2026-03-15T12:00:01+00:00",
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    form = payload["home"]["recent_form"]
    assert len(form["matches"]) == 1
    assert form["wins"] == 1 and form["goals_against"] == 0
    wh.close()


def test_recent_form_boundary_observed_exactly_at_cutoff_included(tmp_path):
    wh = _seed(tmp_path)
    _prior_match(
        wh, label="edge", kickoff="2026-03-10T20:00:00+00:00",
        home=HOME, away="spurs", home_goals=1, away_goals=1,
        observed_at=DECISION,  # <= cutoff: visible
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["home"]["recent_form"]["draws"] == 1
    wh.close()


def test_recent_form_away_side_goals_swapped(tmp_path):
    wh = _seed(tmp_path)
    _prior_match(
        wh, label="awayside", kickoff="2026-03-05T15:00:00+00:00",
        home="spurs", away=AWAY, home_goals=1, away_goals=2,
        observed_at="2026-03-05T17:00:00+00:00",
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    form = payload["away"]["recent_form"]
    assert form["matches"][0]["result"] == "W"
    assert form["matches"][0]["goals_for"] == 2
    assert form["matches"][0]["goals_against"] == 1
    wh.close()


# --- 4. injuries + lineups ---------------------------------------------------


def test_injuries_counts_per_side(tmp_path):
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="injuries",
        observed_at="2026-03-15T10:00:00+00:00",
        provider="api-football",
        value_json=canonical_json(
            [
                {"player": "A", "team": "Arsenal"},
                {"player": "B", "team": "Arsenal"},
                {"player": "C", "team": "Chelsea"},
                {"player": "D", "team": "Elsewhere FC"},
            ]
        ),
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    injuries = payload["injuries"]
    assert injuries["home_count"] == 2
    assert injuries["away_count"] == 1
    assert injuries["unattributed_count"] == 1
    assert injuries["reason"] is None
    wh.close()


def test_injuries_unavailable_never_fabricates_zero(tmp_path):
    # Review P1: a degradation row (unavailable, value_json=None)
    # must yield nulls + explicit reason — never a fabricated 0/0/0.
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="injuries",
        observed_at="2026-03-15T10:00:00+00:00",
        provider="api-football", status="unavailable",
        value_json=None,
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    injuries = payload["injuries"]
    assert injuries["home_count"] is None
    assert injuries["away_count"] is None
    assert injuries["unattributed_count"] is None
    assert injuries["reason"] == (
        "injuries_observation_not_fresh_at_decision_at:unavailable"
    )
    wh.close()


def test_injuries_fresh_then_unavailable_does_not_rollback(tmp_path):
    # Review P1: a later degradation row must not overwrite earlier
    # fresh injury counts with fabricated zeros.
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="injuries",
        observed_at="2026-03-14T10:00:00+00:00",
        provider="api-football",
        value_json=canonical_json(
            [{"player": "A", "team": "Arsenal"}]
        ),
    )
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="injuries",
        observed_at="2026-03-15T10:00:00+00:00",
        provider="api-football", status="unavailable",
        value_json=None,
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    injuries = payload["injuries"]
    # latest visible row is the degradation row -> explicit nulls,
    # NOT home_count=0 pretending the injury vanished
    assert injuries["home_count"] is None
    assert injuries["reason"].startswith(
        "injuries_observation_not_fresh_at_decision_at:"
    )
    wh.close()


def test_injuries_missing_is_null_with_reason(tmp_path):
    wh = _seed(tmp_path)
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["injuries"]["home_count"] is None
    assert payload["injuries"]["reason"] == (
        "no_injuries_observation_visible_at_decision_at"
    )
    wh.close()


def test_lineups_fetch_failed_is_not_disguised_as_unpublished(tmp_path):
    # Review P2-1: a transport failure is not a "checked, not yet
    # published" probe — it must surface as nulls + explicit reason.
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="lineups",
        observed_at="2026-03-15T10:00:00+00:00",
        provider="api-football", status="fetch_failed",
        value_json=None,
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    lineups = payload["lineups"]
    assert lineups["home_published"] is None
    assert lineups["away_published"] is None
    assert lineups["reason"] == "lineups_fetch_failed_at_decision_at"
    wh.close()


def test_lineups_published_and_not(tmp_path):
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="lineups",
        observed_at="2026-03-16T14:30:00+00:00",  # after decision
        provider="api-football",
        value_json=canonical_json({"1": {"team": "Arsenal"}}),
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["lineups"]["home_published"] is None  # never checked

    # unavailable observation before the cutoff: checked, not published
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="lineups",
        observed_at="2026-03-15T10:00:00+00:00",
        provider="api-football", status="unavailable", value_json=None,
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["lineups"]["home_published"] is False
    assert payload["lineups"]["away_published"] is False

    # fresh lineups visible at the cutoff
    _obs(
        wh, entity_type="fixture", entity_id=FX, feature_key="lineups",
        observed_at="2026-03-15T11:00:00+00:00",
        provider="api-football",
        value_json=canonical_json(
            {"1": {"team": "Arsenal"}, "2": {"team": "Chelsea"}}
        ),
        raw_hash=HASH_B,
    )
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert payload["lineups"]["home_published"] is True
    assert payload["lineups"]["away_published"] is True
    wh.close()


# --- 5. determinism + persistence idempotency -------------------------------


def test_deterministic_rebuild_same_hash(tmp_path):
    wh = _seed(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-14T00:00:00+00:00",
        value_json='{"elo": 1842.5}',
    )
    _prior_match(
        wh, label="w1", kickoff="2026-03-07T15:00:00+00:00",
        home=HOME, away="spurs", home_goals=2, away_goals=0,
        observed_at="2026-03-07T17:00:00+00:00",
    )
    first = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    second = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    assert first["payload_hash"] == second["payload_hash"]
    assert canonical_json(first) == canonical_json(second)
    assert first["payload_hash"] == feature_snapshot_hash(
        {k: v for k, v in first.items() if k != "payload_hash"}
    )
    wh.close()


def test_persist_idempotent_zero_duplicates(tmp_path):
    wh = _seed(tmp_path)
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    persist_feature_snapshot_v1(wh, payload, now=NOW)
    persist_feature_snapshot_v1(wh, payload, now="2026-03-15T13:00:00Z")
    count = wh.conn.execute(
        "SELECT COUNT(*) FROM football_feature_snapshots"
    ).fetchone()[0]
    assert count == 1  # insert-or-verify: zero duplicates
    evidence = wh.feature_snapshot_evidence(FX, DECISION)
    assert evidence is not None
    assert evidence[0] == payload["payload_hash"]
    assert canonical_json(payload) == evidence[1]
    wh.close()


def test_persist_drift_fails_closed(tmp_path):
    wh = _seed(tmp_path)
    payload = build_feature_snapshot_v1(
        wh, fixture_id=FX, decision_at=DECISION
    )
    persist_feature_snapshot_v1(wh, payload, now=NOW)
    tampered = dict(payload)
    tampered["payload_hash"] = "sha256:" + "c" * 64
    with pytest.raises(FeatureSnapshotDriftError):
        persist_feature_snapshot_v1(wh, tampered, now=NOW)
    wh.close()


def test_schema_v5_migration_from_v4(tmp_path):
    """A pre-v5 DB migrates additively: table created, data intact."""
    db = tmp_path / "old.db"
    import sqlite3

    conn = sqlite3.connect(str(db))
    conn.executescript(
        "CREATE TABLE snapshots (x TEXT); "
        "PRAGMA user_version = 4;"
    )
    conn.execute("INSERT INTO snapshots VALUES ('kept')")
    conn.commit()
    conn.close()
    wh = FootballWarehouse.open(db)
    version = wh.conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == FOOTBALL_WAREHOUSE_SCHEMA_VERSION  # >= 6 after v6
    assert wh.conn.execute(
        "SELECT x FROM snapshots"
    ).fetchone()[0] == "kept"
    cols = {
        r[1] for r in wh.conn.execute(
            "PRAGMA table_info(football_feature_snapshots)"
        )
    }
    assert cols == {
        "fixture_id", "decision_at", "payload_hash", "payload_json",
        "created_at",
    }
    wh.close()
