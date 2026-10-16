#!/usr/bin/env python3
"""#429 review P1-1: old-vs-new Elo impact comparison (one-off).

Compares, over every warehouse fixture with a final_score observation
(the #422 saturated-block input base), the pre-fix Elo timeline keys
(bare kickoff, bisect at as_of) against the fixed keys
(kickoff + VISIBILITY_BUFFER), at as_of = kickoff - 24h per fixture.

The difference is exactly the set of matches still IN PLAY at as_of
(kickoff ∈ [as_of - 2h, as_of)) whose live scores the old bisect let
into the rating. Reports the fraction of fixtures affected and the
rating deltas, with a worst-case Brier-impact bound via the Elo→win-
prob sensitivity dp/dR = p(1-p)·ln(10)/400 (≈0.00144/pt at p=0.5).
"""

from __future__ import annotations

import bisect
import json
import sqlite3
import statistics
from datetime import timedelta
from pathlib import Path

from trader.football.pit_saturated import (
    AS_OF_HOURS,
    VISIBILITY_BUFFER,
    _elo_walk,
    load_finished_matches,
)

# the #422/#427 football warehouse (production main checkout;
# the worktree's own data/football/football.db has no final_score
# observations yet — cold-start copy)
DB = Path(
    "/home/longerian/Documents/auto-polymarket-trader"
    "/data/football/football.db"
)


def timeline(matches, *, buffered: bool) -> list[tuple, dict]:
    out = []
    rating: dict[str, float] = {}
    last_season: dict[str, str] = {}
    ELO_HOME_ADVANTAGE, ELO_K = 65.0, 20.0
    for match in matches:
        for team in (match["home"], match["away"]):
            prev = last_season.get(team)
            if prev is not None and prev != match["season"]:
                rating[team] = rating.get(team, 1500.0) * 2 / 3 + 1500.0 / 3
            last_season[team] = match["season"]
            rating.setdefault(team, 1500.0)
        home_rating, away_rating = rating[match["home"]], rating[match["away"]]
        expected_home = 1.0 / (
            1.0 + 10 ** ((away_rating - (home_rating + ELO_HOME_ADVANTAGE)) / 400.0)
        )
        actual_home = {"H": 1.0, "D": 0.5}.get(match["result"], 0.0)
        k = ELO_K * min(3.0, 1.0 + abs(match["hg"] - match["ag"]) * 0.5)
        rating[match["home"]] = home_rating + k * (actual_home - expected_home)
        rating[match["away"]] = away_rating + k * (
            (1 - actual_home) - (1 - expected_home)
        )
        key = match["kickoff"] + (VISIBILITY_BUFFER if buffered else timedelta())
        out.append((key, dict(rating)))
    return out


def elo_at(tl, as_of):
    keys = [k for k, _ in tl]
    i = bisect.bisect_right(keys, as_of) - 1
    return tl[i][1] if i >= 0 else {}


def main() -> None:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    matches = load_finished_matches(conn)
    old_tl = timeline(matches, buffered=False)
    new_tl = list(_elo_walk(matches))  # fixed implementation (SSOT)
    # sanity: new_tl matches the buffered reimplementation exactly
    assert [(k, v) for k, v in timeline(matches, buffered=True)] == new_tl

    deltas = []
    n_affected = 0
    for match in matches:
        as_of = match["kickoff"] - timedelta(hours=AS_OF_HOURS)
        old, new = elo_at(old_tl, as_of), elo_at(new_tl, as_of)
        for team in (match["home"], match["away"]):
            d = old.get(team, 1500.0) - new.get(team, 1500.0)
            if abs(d) > 1e-9:
                n_affected += 1
                deltas.append(abs(d))

    n_sides = 2 * len(matches)
    report = {
        "fixtures": len(matches),
        "sides_compared": n_sides,
        "sides_with_elo_delta": n_affected,
        "affected_fraction": round(n_affected / n_sides, 6),
        "max_abs_delta_elo": round(max(deltas), 3) if deltas else 0.0,
        "mean_abs_delta_elo_affected": (
            round(statistics.fmean(deltas), 3) if deltas else 0.0
        ),
        "brier_impact_worst_case_bound": (
            # |ΔBrier| ≤ 2·|Δp| per side; Δp ≤ 0.00144/elo-pt (p=0.5)
            round(2 * 0.00144 * (max(deltas) if deltas else 0.0), 6)
        ),
        "interpretation": (
            "only fixtures with a prior match still in play at as_of "
            "(kickoff in [as_of-2h, as_of)) differ; the old keys let "
            "those live scores into the rating"
        ),
    }
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
