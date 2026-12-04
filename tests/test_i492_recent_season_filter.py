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
