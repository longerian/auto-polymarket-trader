"""#427: saturated point-in-time snapshot builder (satdata-lab port).

Production port of ``wt-satdata-lab/satdata-lab/build_pit_snapshot.py``
(branch ``agent/satdata-lab``, commits 399073a/df59698) — the
#422-backtested saturated data block (Brier 0.4935 vs A 0.5259,
paired p=0.0015, n=92) behind the V1S shadow arm.

Per fixture, strictly as-of ``kickoff − 24h`` from the football
warehouse ``final_score`` base (deduped per fixture, latest fetched
observation wins — the lab fixed the 42,871-rows/9,205-fixtures
duplication):

- standings (competition + season, recomputed from visible matches);
- standings window (rank ±2 rows around the fixture's sides);
- each side's last 10 matches with score/shots/SOT;
- H2H last 5 meetings;
- Elo self-computed over the FULL finished-match history (season-start
  2/3 regression toward 1500, K=20·goal-difference multiplier, home
  advantage +65);
- injuries/suspensions/expected_lineups: ``"unavailable"`` (honest
  unknown, never fabricated — #427 constraint).

⛔ Leakage law (fail-closed, preserved verbatim from the lab): every
underlying match must be fully finished AND reported strictly before
``as_of`` (kickoff + 2h visibility buffer < as_of). The snapshot must
not contain the target fixture's own result or any later match.
:func:`leak_scan_snapshot` re-checks the four violation classes —
time out-of-bounds, target-fixture duplication, standings recount
mismatch, Elo inconsistency vs. the visible-set recompute — and
:func:`build_pit_saturated_snapshot` REFUSES to return
a payload on any violation (:class:`PitLeakageViolation`).

Deterministic: same warehouse contents + same fixture ⇒ byte-equal
canonical JSON (sorted keys, no clocks, no RNG).
"""

from __future__ import annotations

import bisect
import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

#: as-of horizon: kickoff minus this many hours (T-24 research slot).
AS_OF_HOURS = 24

#: Recent-form window (matches per side).
RECENT_N = 10

#: Head-to-head window (meetings).
H2H_N = 5

#: Elo constants (lab-calibrated, #422 backtest input — do not retune
#: inside this module; a retune is a new experiment arm).
ELO_HOME_ADVANTAGE = 65.0
ELO_K = 20.0

#: A match is "visible" (finished + reported) at kickoff + buffer.
VISIBILITY_BUFFER = timedelta(hours=2)

#: Standings window half-width (rank ±2 around the fixture's sides).
STANDINGS_WINDOW_RANK = 2

#: Payload contract version.
PIT_SATURATED_VERSION = 1

#: Input-ref type for the #427 saturated block (distinct from the
#: #126 ``football_feature_snapshot_v1`` thin snapshot).
PIT_SATURATED_INPUT_REF_TYPE = "football_pit_saturated_v1"


class PitLeakageViolation(Exception):
    """Fail-closed leakage-scan violation (#427, lab law preserved)."""


def _elo_walk(
    matches: list[dict[str, Any]],
):
    """Elo timeline generator: yields ``(visible_at, ratings)`` after
    each match, where ``visible_at = kickoff + VISIBILITY_BUFFER``.

    Lab rating algorithm verbatim (season-start 2/3 regression toward
    1500, K=20·goal-difference multiplier, home advantage +65); the
    timeline KEY carries the visibility buffer (#429 review P1-1):
    a match contributes to ``elo_at(as_of)`` only once fully visible,
    so a fixture kicking off within the buffer before ``as_of`` —
    still in play at ``as_of`` — can never leak its live score into
    the rating. Recomputing :func:`_elo_walk` over the visible set is
    exactly what the leak-scan Elo consistency guard relies on.
    """
    rating: dict[str, float] = {}
    last_season: dict[str, str] = {}
    for match in matches:
        for team in (match["home"], match["away"]):
            prev = last_season.get(team)
            if prev is not None and prev != match["season"]:
                rating[team] = rating.get(team, 1500.0) * 2 / 3 + 1500.0 / 3
            last_season[team] = match["season"]
            rating.setdefault(team, 1500.0)
        home_rating = rating[match["home"]]
        away_rating = rating[match["away"]]
        expected_home = 1.0 / (
            1.0
            + 10 ** ((away_rating - (home_rating + ELO_HOME_ADVANTAGE)) / 400.0)
        )
        if match["result"] == "H":
            actual_home = 1.0
        elif match["result"] == "D":
            actual_home = 0.5
        else:
            actual_home = 0.0
        goal_diff = abs(match["hg"] - match["ag"])
        k = ELO_K * min(3.0, 1.0 + goal_diff * 0.5)
        rating[match["home"]] = home_rating + k * (actual_home - expected_home)
        rating[match["away"]] = away_rating + k * (
            (1 - actual_home) - (1 - expected_home)
        )
        yield match["kickoff"] + VISIBILITY_BUFFER, dict(rating)


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def load_finished_matches(conn) -> list[dict[str, Any]]:
    """Deduped finished-match base from ``final_score`` observations.

    Multiple observation rows per fixture (42,871 rows / 9,205
    fixtures in the lab warehouse) collapse to the latest-``fetched``
    row per canonical fixture — the lab dedupe, byte-for-byte.
    Ordered by kickoff (Elo timeline input).
    """
    _ensure_row_factory(conn)
    seen: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
        """
        SELECT f.canonical_fixture_id AS fx, f.competition_id AS comp,
               f.season AS season, f.kickoff_at AS kickoff,
               f.home_team_id AS home, f.away_team_id AS away,
               o.fetched_at AS fetched, o.value_json AS score
        FROM fixtures f JOIN feature_observations o
          ON o.entity_type = 'fixture'
         AND o.entity_id = f.canonical_fixture_id
        WHERE o.feature_key = 'final_score'
        """
    ):
        try:
            score = json.loads(row["score"])
        except (json.JSONDecodeError, TypeError):
            continue
        if not {"home_goals", "away_goals", "result"} <= score.keys():
            continue
        seen[row["fx"]] = {
            "fx": row["fx"],
            "comp": row["comp"],
            "season": row["season"],
            "kickoff": _parse_ts(row["kickoff"]),
            "home": row["home"],
            "away": row["away"],
            "hg": score["home_goals"],
            "ag": score["away_goals"],
            "result": score["result"],
            "hs": score.get("hs"),
            "as_": score.get("as"),
            "hst": score.get("hst"),
            "ast": score.get("ast"),
            "_fetched": row["fetched"],
        }
    matches = sorted(
        seen.values(),
        key=lambda m: (m["kickoff"], m["_fetched"]),
    )
    for index, match in enumerate(matches):
        match["idx"] = index
    return matches


def _ensure_row_factory(conn) -> None:
    """Named-column access for raw sqlite connections (no-op when the
    caller — e.g. FootballWarehouse — already configured one)."""
    if getattr(conn, "row_factory", None) is None:
        import sqlite3

        conn.row_factory = sqlite3.Row


def _conn_token(conn) -> tuple:
    """Cache validity token: database identity + observation size —
    a mutated warehouse (or a different database reusing a recycled
    connection id) invalidates the cached match base."""
    db_list = tuple(
        row[0:3] for row in conn.execute("PRAGMA database_list").fetchall()
    )
    row = conn.execute(
        "SELECT COUNT(*), COALESCE(MAX(id), 0) FROM feature_observations "
        "WHERE feature_key = 'final_score'"
    ).fetchone()
    return (db_list, row[0], row[1])


def _matches_cached(conn) -> list[dict[str, Any]]:
    """Per-connection match base with a validity token so a mutated
    warehouse invalidates the cache."""
    token = _conn_token(conn)
    cache = getattr(_matches_cached, "_cache", None)
    if cache is None:
        cache = {}
        _matches_cached._cache = cache  # type: ignore[attr-defined]
    key = id(conn)
    hit = cache.get(key)
    if hit is not None and hit[0] == token:
        return hit[1]
    matches = load_finished_matches(conn)
    cache[key] = (token, matches)
    return matches


class _MatchIndex:
    """Deterministic derived index over the finished-match base."""

    def __init__(self, conn, team_names: dict[str, str]):
        _ensure_row_factory(conn)
        self.conn = conn
        self.matches = _matches_cached(conn)
        self.team_names = team_names
        self.by_team: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for match in self.matches:
            self.by_team[match["home"]].append(match)
            self.by_team[match["away"]].append(match)
        self._elo_timeline: list[tuple[datetime, dict[str, float]]] = []
        self._compute_elo()

    # ---- Elo (lab algorithm; timeline keys carry the visibility
    # buffer — #429 review P1-1: a match only enters Elo once fully
    # visible at kickoff + VISIBILITY_BUFFER, so an in-play score can
    # never leak into an as_of rating) ----
    def _compute_elo(self) -> None:
        self._elo_timeline = list(_elo_walk(self.matches))

    def elo_at(self, as_of: datetime) -> dict[str, float]:
        keys = [visible_at for visible_at, _ in self._elo_timeline]
        i = bisect.bisect_right(keys, as_of) - 1
        if i < 0:
            return {}
        return self._elo_timeline[i][1]

    # ---- visibility ----
    def visible_matches(self, as_of: datetime) -> list[dict[str, Any]]:
        return [
            m
            for m in self.matches
            if m["kickoff"] + VISIBILITY_BUFFER < as_of
        ]

    # ---- blocks ----
    def standings(
        self,
        competition_id: str,
        season: str,
        visible: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        stats: dict[str, dict[str, int]] = defaultdict(
            lambda: {"P": 0, "W": 0, "D": 0, "L": 0, "GF": 0, "GA": 0}
        )
        for match in visible:
            if match["comp"] != competition_id or match["season"] != season:
                continue
            for team, gf, ga, res in (
                (match["home"], match["hg"], match["ag"], match["result"]),
                (
                    match["away"],
                    match["ag"],
                    match["hg"],
                    {"H": "A", "A": "H", "D": "D"}[match["result"]],
                ),
            ):
                s = stats[team]
                s["P"] += 1
                s["GF"] += gf
                s["GA"] += ga
                s["W" if res == "H" else "L" if res == "A" else "D"] += 1
        rows: list[dict[str, Any]] = []
        for team, s in stats.items():
            rows.append(
                {
                    "team": self.team_names.get(team, team),
                    "team_id": team,
                    "P": s["P"],
                    "W": s["W"],
                    "D": s["D"],
                    "L": s["L"],
                    "GF": s["GF"],
                    "GA": s["GA"],
                    "Pts": s["W"] * 3 + s["D"],
                    "GD": s["GF"] - s["GA"],
                }
            )
        rows.sort(key=lambda r: (-r["Pts"], -r["GD"], -r["GF"], r["team"]))
        for i, row in enumerate(rows, 1):
            row["rank"] = i
        return rows

    def recent(
        self,
        team: str,
        visible_deadline: datetime,
        n: int = RECENT_N,
        season: str | None = None,
    ) -> list[dict[str, Any]]:
        # Issue #492: season boundary for recent form, aligned with the
        # V1 channel fix in features.py (PR #491 / #457 freshness fix).
        # Without it, a window=10 over a new season's opening weeks mixes
        # last season's May fixtures into "recent form" — a five-month-old
        # match is not recent form. When ``season`` is given, only matches
        # from the SAME season count; a short current season yields an
        # honestly shorter window (no cross-season padding). ``season=None``
        # keeps the legacy unfiltered behaviour for callers without a
        # season context (mirrors the V1 SQL ``(? IS NULL OR f.season = ?)``).
        out: list[dict[str, Any]] = []
        for match in reversed(self.by_team.get(team, [])):
            if match["kickoff"] + VISIBILITY_BUFFER >= visible_deadline:
                continue
            if season is not None and match["season"] != season:
                continue
            home = match["home"] == team
            out.append(
                {
                    "played_at": match["kickoff"].isoformat(),
                    "date": match["kickoff"].date().isoformat(),
                    "competition": match["comp"],
                    "opponent": self.team_names.get(
                        match["away"] if home else match["home"], "?"
                    ),
                    "venue": "H" if home else "A",
                    "goals_for": match["hg"] if home else match["ag"],
                    "goals_against": match["ag"] if home else match["hg"],
                    "shots_for": match["hs"] if home else match["as_"],
                    "shots_against": match["as_"] if home else match["hs"],
                    "sot_for": match["hst"] if home else match["ast"],
                    "sot_against": match["ast"] if home else match["hst"],
                    "result": (
                        match["result"]
                        if home
                        else {"H": "A", "A": "H", "D": "D"}[match["result"]]
                    ),
                }
            )
            if len(out) >= n:
                break
        return out

    def h2h(
        self,
        a: str,
        b: str,
        visible_deadline: datetime,
        n: int = H2H_N,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for match in reversed(self.matches):
            if {match["home"], match["away"]} != {a, b}:
                continue
            if match["kickoff"] + VISIBILITY_BUFFER >= visible_deadline:
                continue
            out.append(
                {
                    "played_at": match["kickoff"].isoformat(),
                    "date": match["kickoff"].date().isoformat(),
                    "competition": match["comp"],
                    "home_team": self.team_names.get(match["home"], match["home"]),
                    "away_team": self.team_names.get(match["away"], match["away"]),
                    "score": f"{match['hg']}-{match['ag']}",
                }
            )
            if len(out) >= n:
                break
        return out


def leak_scan_snapshot(
    snapshot: dict[str, Any],
    index: _MatchIndex,
    *,
    fixture_id: str,
) -> list[str]:
    """Fail-closed leakage scan (lab :func:`leak_scan` verbatim law).

    Violation classes (any ⇒ non-empty list ⇒ the builder refuses):

    1. time out-of-bounds — a recent/H2H match not fully visible
       strictly before ``as_of``;
    2. target-fixture duplication — the target fixture id appears in
       the payload more than the single header reference (its own
       result/row leaked into the data blocks);
    3. standings recount mismatch — a standings-window row's played
       count differs from the recount over the visible set;
    4. Elo inconsistency (#429 review P1-1) — the snapshot's home/
       away Elo does not equal the rating recomputed over the
       strictly-visible match set (e.g. an in-play score leaked into
       the rating through the timeline keys).
    """
    violations: list[str] = []
    as_of = _parse_ts(snapshot["as_of"])
    visible = index.visible_matches(as_of)
    for side in ("home", "away"):
        for match in snapshot[side]["recent"]:
            if _parse_ts(match["played_at"]) + VISIBILITY_BUFFER >= as_of:
                violations.append(
                    f"recent leak {side} {match['played_at']} not fully "
                    "visible before as_of"
                )
    for match in snapshot["h2h_last5"]:
        if _parse_ts(match["played_at"]) + VISIBILITY_BUFFER >= as_of:
            violations.append(
                f"h2h leak {match['played_at']} not fully visible before as_of"
            )
    if _count_value(snapshot, fixture_id) > 1:
        violations.append("target fixture id appears more than once")
    target = next(
        (m for m in index.matches if m["fx"] == fixture_id), None
    )
    if target is not None and target["kickoff"] + VISIBILITY_BUFFER < as_of:
        violations.append(
            "target fixture already finished before as_of "
            "(kickoff anchor mismatch)"
        )
    # standings recount guard (visible recomputed once, above)
    played: dict[str, int] = defaultdict(int)
    for match in visible:
        if (
            match["comp"] == snapshot["_competition_id"]
            and match["season"] == snapshot["season"]
        ):
            played[match["home"]] += 1
            played[match["away"]] += 1
    for row in snapshot["standings_window"]:
        team_id = row.get("team_id")
        if team_id is not None and row["P"] != played.get(team_id, 0):
            violations.append(
                f"standings P mismatch for {row['team']}: "
                f"{row['P']} != {played.get(team_id, 0)}"
            )
    # Elo consistency guard (#429 review P1-1): the snapshot's Elo
    # must equal the rating recomputed over the strictly-visible set
    # (visible matches are filtered by kickoff + VISIBILITY_BUFFER <
    # as_of, and _elo_walk timeline keys carry the same buffer, so
    # the last yielded state is exactly elo_at(as_of)).
    expected_elo: dict[str, float] = {}
    for _visible_at, ratings in _elo_walk(visible):
        expected_elo = ratings
    for side in ("home", "away"):
        team_id = snapshot[side]["team_id"]
        want = round(expected_elo.get(team_id, 1500.0), 1)
        if snapshot[side]["elo"] != want:
            violations.append(
                f"elo mismatch for {side} {team_id}: "
                f"{snapshot[side]['elo']} != {want} (visible-set recompute)"
            )
    return violations


def _count_value(node: Any, needle: str) -> int:
    """Structured occurrence count of an exact value in a JSON-like
    tree (#429 review P3-3) — replaces the blob.count substring scan
    (a substring collision like 'fx-1' matching 'fx-10' could both
    false-positive and, for ids never serialized verbatim,
    false-negative)."""
    if isinstance(node, dict):
        return sum(_count_value(v, needle) for v in node.values())
    if isinstance(node, list):
        return sum(_count_value(v, needle) for v in node)
    return 1 if node == needle else 0


def build_pit_saturated_snapshot(
    conn,
    *,
    fixture_id: str,
    competition_id: str,
    season: str,
    kickoff: str | datetime,
    home_team_id: str,
    away_team_id: str,
    as_of_hours: int = AS_OF_HOURS,
) -> dict[str, Any]:
    """Build the saturated PIT snapshot; REFUSE on leakage.

    Raises :class:`PitLeakageViolation` (fail-closed) on any scan
    violation — the caller never receives a leaky payload.
    """
    _ensure_row_factory(conn)
    kickoff_dt = (
        kickoff if isinstance(kickoff, datetime) else _parse_ts(kickoff)
    )
    as_of = kickoff_dt - timedelta(hours=as_of_hours)
    team_names = {
        str(row["canonical_team_id"]): str(row["name"])
        for row in conn.execute(
            "SELECT canonical_team_id, name FROM teams"
        )
    }
    index = _MatchIndex(conn, team_names)
    visible = index.visible_matches(as_of)
    table = index.standings(competition_id, season, visible)
    home_row = next((r for r in table if r["team_id"] == home_team_id), None)
    away_row = next((r for r in table if r["team_id"] == away_team_id), None)
    around: list[dict[str, Any]] = []
    if home_row is not None or away_row is not None:
        anchor = (
            home_row["rank"] if home_row is not None else away_row["rank"]
        )
        around = [
            dict(r)
            for r in table
            if abs(r["rank"] - anchor) <= STANDINGS_WINDOW_RANK
        ]
    elo = index.elo_at(as_of)
    comp_row = conn.execute(
        "SELECT name FROM competitions WHERE canonical_competition_id = ?",
        (competition_id,),
    ).fetchone()
    snapshot: dict[str, Any] = {
        "schema": f"pit_saturated/{PIT_SATURATED_VERSION}",
        "fixture": fixture_id,
        "as_of": as_of.isoformat(),
        "kickoff": kickoff_dt.isoformat(),
        "competition": (
            str(comp_row["name"]) if comp_row is not None else competition_id
        ),
        "season": season,
        "home": {
            "name": team_names.get(home_team_id, home_team_id),
            "team_id": home_team_id,
            "elo": round(elo.get(home_team_id, 1500.0), 1),
            "standing": home_row,
            "recent": index.recent(
                home_team_id, as_of, season=season
            ),
        },
        "away": {
            "name": team_names.get(away_team_id, away_team_id),
            "team_id": away_team_id,
            "elo": round(elo.get(away_team_id, 1500.0), 1),
            "standing": away_row,
            "recent": index.recent(
                away_team_id, as_of, season=season
            ),
        },
        "h2h_last5": index.h2h(home_team_id, away_team_id, as_of),
        "standings_window": around,
        "injuries": "unavailable",
        "suspensions": "unavailable",
        "expected_lineups": "unavailable",
        "_competition_id": competition_id,
        "_meta": {
            "as_of_hours": as_of_hours,
            "visible_matches_used": len(visible),
            "warehouse_total_matches": len(index.matches),
        },
    }
    violations = leak_scan_snapshot(
        snapshot, index, fixture_id=fixture_id
    )
    if violations:
        raise PitLeakageViolation(
            "PIT leakage scan failed (fail-closed): "
            + "; ".join(violations)
        )
    return snapshot


def canonical_snapshot_json(snapshot: dict[str, Any]) -> str:
    """Deterministic canonical serialization (hash input)."""
    return json.dumps(snapshot, sort_keys=True, ensure_ascii=False)


__all__ = [
    "AS_OF_HOURS",
    "H2H_N",
    "PIT_SATURATED_INPUT_REF_TYPE",
    "PIT_SATURATED_VERSION",
    "PitLeakageViolation",
    "RECENT_N",
    "VISIBILITY_BUFFER",
    "build_pit_saturated_snapshot",
    "canonical_snapshot_json",
    "leak_scan_snapshot",
    "load_finished_matches",
]
