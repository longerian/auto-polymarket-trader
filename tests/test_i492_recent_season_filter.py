"""Issue #492: pit_saturated.recent() season boundary filter.

PR #491 fixed the cross-season recent-form contamination only in the V1
channel (features.py::build_feature_snapshot_v1 SQL carries
``(? IS NULL OR f.season = ?)``). The V1S experiment line's
``pit_saturated._MatchIndex.recent()`` had NO season filter: a window=10
over a new season's opening weeks mixed last season's May fixtures into
"recent form" — a five-month-old match is not recent form (#457 root
cause, second consumer path).

Fix: ``recent()`` takes ``season``; matches from another season are
skipped; a short current season yields an honestly shorter window (no
cross-season padding). ``season=None`` keeps the legacy unfiltered
behaviour. The fixture-block builder passes the fixture's own season.
"""
from __future__ import annotations

from datetime import UTC, datetime

from trader.football.pit_saturated import _MatchIndex


def _mk(**over):
    m = {
        "home": "t-a",
        "away": "t-b",
        "kickoff": datetime(2026, 11, 1, 18, 0, tzinfo=UTC),
        "season": "2026-27",
        "comp": "esp.1",
        "hg": 1,
        "ag": 0,
        "hs": 10,
        "as_": 6,
        "hst": 4,
        "ast": 2,
        "result": "H",
    }
    m.update(over)
    return m


class _StubConn:
    """Minimal conn shim: _MatchIndex only needs row_factory + queries
    for cached matches; we bypass _matches_cached by pre-seeding."""


def _index_with(matches):
    idx = object.__new__(_MatchIndex)
    from collections import defaultdict

    idx.matches = matches
    idx.team_names = {}
    idx.by_team = defaultdict(list)
    for m in matches:
        idx.by_team[m["home"]].append(m)
        idx.by_team[m["away"]].append(m)
    idx._elo_timeline = []
    return idx


def test_recent_filters_cross_season_matches() -> None:
    # Old season May fixtures must NOT appear when season is given.
    idx = _index_with(
        [
            _mk(kickoff=datetime(2026, 5, 20, 18, 0, tzinfo=UTC), season="2025-26"),
            _mk(kickoff=datetime(2026, 10, 5, 18, 0, tzinfo=UTC), season="2026-27"),
            _mk(kickoff=datetime(2026, 10, 28, 18, 0, tzinfo=UTC), season="2026-27"),
        ]
    )
    deadline = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    out = idx.recent("t-a", deadline, season="2026-27")
    assert len(out) == 2
    assert all(row["played_at"].startswith("2026-10") for row in out)
    assert not any("2026-05" in row["played_at"] for row in out)


def test_recent_without_season_keeps_legacy_behaviour() -> None:
    # season=None: unfiltered (legacy callers), cross-season rows visible.
    idx = _index_with(
        [
            _mk(kickoff=datetime(2026, 5, 20, 18, 0, tzinfo=UTC), season="2025-26"),
            _mk(kickoff=datetime(2026, 10, 28, 18, 0, tzinfo=UTC), season="2026-27"),
        ]
    )
    deadline = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    out = idx.recent("t-a", deadline, season=None)
    assert len(out) == 2


def test_recent_season_short_window_is_honest() -> None:
    # New season opening weeks: only 1 same-season visible match ->
    # window is honestly 1, never padded with last season.
    idx = _index_with(
        [
            _mk(kickoff=datetime(2026, 5, 20, 18, 0, tzinfo=UTC), season="2025-26"),
            _mk(kickoff=datetime(2026, 8, 15, 18, 0, tzinfo=UTC), season="2026-27"),
        ]
    )
    deadline = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)
    out = idx.recent("t-a", deadline, n=10, season="2026-27")
    assert len(out) == 1


def test_recent_deadline_visibility_untouched() -> None:
    # The visibility filter still applies BEFORE season: matches not yet
    # fully visible are skipped even in the same season.
    idx = _index_with(
        [
            _mk(kickoff=datetime(2026, 8, 15, 18, 0, tzinfo=UTC), season="2026-27"),
            _mk(kickoff=datetime(2026, 8, 20, 17, 0, tzinfo=UTC), season="2026-27"),
        ]
    )
    deadline = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)
    # second match kickoff 17:00 + 2h buffer = 19:00 > 18:00 deadline -> not visible
    out = idx.recent("t-a", deadline, season="2026-27")
    assert len(out) == 1
    assert out[0]["played_at"].startswith("2026-08-15")


# --- PR #636 review P2: builder-level integration (season=season wiring) ---


def test_builder_passes_fixture_season_to_recent(tmp_path) -> None:
    """The actual fix line: build_pit_saturated_snapshot must pass the
    fixture's own season into recent() — removing the season=season
    argument at the call sites must turn this test red (the unit tests
    above alone would stay green)."""
    import json
    import sqlite3

    from trader.football.pit_saturated import build_pit_saturated_snapshot

    conn = sqlite3.connect(tmp_path / "wh.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE teams (canonical_team_id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE competitions (
            canonical_competition_id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE fixtures (
            canonical_fixture_id TEXT PRIMARY KEY,
            competition_id TEXT, season TEXT, kickoff_at TEXT,
            home_team_id TEXT, away_team_id TEXT,
            occurrence_key TEXT, kickoff_precision TEXT);
        CREATE TABLE feature_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT, entity_id TEXT, feature_key TEXT,
            observed_at TEXT, provider TEXT, provider_entity_id TEXT,
            fetched_at TEXT, provider_updated_at TEXT,
            source_status TEXT, raw_payload_hash TEXT, value_json TEXT);
        """
    )
    conn.execute("INSERT INTO teams VALUES ('t-a', 'Team A')")
    conn.execute("INSERT INTO teams VALUES ('t-b', 'Team B')")
    conn.execute("INSERT INTO competitions VALUES ('esp.1', 'La Liga')")

    def _add(fx, season, kickoff_iso, hg, ag):
        conn.execute(
            "INSERT INTO fixtures VALUES (?, 'esp.1', ?, ?, 't-a', 't-b', '1', 'day')",
            (fx, season, kickoff_iso),
        )
        conn.execute(
            "INSERT INTO feature_observations "
            "(entity_type, entity_id, feature_key, observed_at, provider, "
            " fetched_at, value_json) "
            "VALUES ('fixture', ?, 'final_score', ?, 'fd', ?, ?)",
            (
                fx,
                kickoff_iso,
                kickoff_iso,
                json.dumps(
                    {
                        "home_goals": hg,
                        "away_goals": ag,
                        "result": "H" if hg > ag else ("A" if hg < ag else "D"),
                        "hs": 12,
                        "as": 8,
                        "hst": 5,
                        "ast": 3,
                    }
                ),
            ),
        )

    _add("fx-old", "2025-26", "2026-05-20T18:00:00+00:00", 2, 0)
    _add("fx-new", "2026-27", "2026-10-28T18:00:00+00:00", 1, 1)
    conn.execute(
        "INSERT INTO fixtures VALUES "
        "('fx-target', 'esp.1', '2026-27', '2026-10-30T18:00:00+00:00', "
        "'t-a', 't-b', '1', 'day')"
    )
    conn.commit()

    snapshot = build_pit_saturated_snapshot(
        conn,
        fixture_id="fx-target",
        competition_id="esp.1",
        season="2026-27",
        kickoff="2026-10-30T18:00:00+00:00",
        home_team_id="t-a",
        away_team_id="t-b",
    )
    recent_home = snapshot["home"]["recent"]
    # the May fixture must NOT leak into recent form
    assert not any("2026-05-20" in row["played_at"] for row in recent_home)
    # the current-season fixture DOES count
    assert any("2026-10-28" in row["played_at"] for row in recent_home)
    conn.close()
