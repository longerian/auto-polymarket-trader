"""i603 P1-1 regression: backstop lineups readable by the consumer."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.features import build_feature_snapshot_v1
from trader.football.providers.bigballs import ingest_bigballs_day
from trader.football.warehouse import FootballWarehouse

NOW = "2026-12-09T22:00:00+00:00"
KICKOFF = "2026-12-09T20:00:00+00:00"
DECISION = "2026-12-10T08:00:00+00:00"  # post-kickoff consumer


def _players(prefix):
    return [
        {
            "player_id": f"{prefix}{i}",
            "name": f"Pl {i}",
            "position": "M",
            "jersey_number": i + 1,
            "starter": True,
        }
        for i in range(11)
    ]


def _make_fetch(home_players=None):
    home_players = _players("h") if home_players is None else home_players

    def fetch(url, headers):
        if url.endswith("/lineups"):
            return json.dumps(
                {"data": {"home": home_players, "away": _players("a")}}
            ).encode()
        return json.dumps(
            {"data": {"home": {"total_shots": 1}, "away": {"total_shots": 2}}}
        ).encode()

    return fetch


def _day_payload():
    return json.dumps(
        {
            "data": [
                {
                    "id": "m1",
                    "kickoff_utc": KICKOFF,
                    "home": {"name": "Home FC"},
                    "away": {"name": "Away FC"},
                    "status": "finished",
                    "score": {"home": 1, "away": 1},
                }
            ]
        }
    ).encode()


def test_backstop_row_reads_published_true(tmp_path):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    ingest_bigballs_day(
        wh,
        _day_payload(),
        competition="eng.1",
        date="2026-12-09",
        api_key="k",
        fetched_at=NOW,
        now=NOW,
        fetch=_make_fetch(),
    )
    row = wh.conn.execute(
        "SELECT canonical_fixture_id FROM fixture_aliases LIMIT 1"
    ).fetchone()
    fid = row[0]
    snap = build_feature_snapshot_v1(wh, fixture_id=fid, decision_at=DECISION)
    lu = snap["lineups"]
    # before P1-1 the raw list form was silently read as not-published
    assert lu["home_published"] is True, lu
    assert lu["away_published"] is True, lu
    assert lu["reason"] is None, lu


def test_partial_backstop_lineup_not_recorded(tmp_path):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    outcome = ingest_bigballs_day(
        wh,
        _day_payload(),
        competition="eng.1",
        date="2026-12-09",
        api_key="k",
        fetched_at=NOW,
        now=NOW,
        fetch=_make_fetch(home_players=_players("h")[:9]),
    )
    # final_score + team_stats recorded; partial lineups refused
    assert outcome.observations_recorded == 2
    cnt = wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations WHERE feature_key='lineups'"
    ).fetchone()[0]
    assert cnt == 0
