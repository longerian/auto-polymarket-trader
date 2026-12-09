"""i603: post-match lineups skip-when-window-captured merge rule."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.providers.bigballs import (
    PROVIDER,
    ingest_bigballs_day,
)


def _day_payload(match_id="9001", score=None):
    ev = {
        "id": match_id,
        "kickoff_utc": "2026-12-09T20:00:00+00:00",
        "home": {"name": "Home FC"},
        "away": {"name": "Away FC"},
        "status": "finished",
    }
    if score is not None:
        ev["score"] = {"home": score[0], "away": score[1]}
    return json.dumps({"data": [ev]}).encode()


PLAYERS = [
    {
        "player_id": f"p{i}",
        "name": f"P{i}",
        "jersey_number": i + 1,
        "position": "M",
        "starter": True,
    }
    for i in range(11)
]


def _seed_window_lineup(wh, fixture_id):
    from trader.football.snapshot import canonical_json
    from trader.football.timeutil import canonical_utc

    now = "2026-12-09T19:20:00+00:00"
    wh.record_observation(
        entity_type="fixture",
        entity_id=fixture_id,
        feature_key="lineups",
        observed_at=canonical_utc(now),
        provider=PROVIDER,
        provider_entity_id="9001",
        fetched_at=canonical_utc(now),
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:seed",
        value_json=canonical_json(
            {
                "home": {"team": "Home FC", "starters": PLAYERS},
                "away": {"team": "Away FC", "starters": PLAYERS},
            }
        ),
    )


def test_post_match_skips_lineups_when_window_captured(tmp_path, monkeypatch):
    from trader.football.warehouse import FootballWarehouse

    wh = FootballWarehouse.open(tmp_path / "fb.db")
    # first: run a finished day WITHOUT score-ful lineups capture path
    # (seed window capture happens on the fixture the day-ingest itself
    # resolves) — easiest: run day ingest once (captures fixture), then
    # seed, then run again counting detail fetches.
    calls = {"lineups": 0, "stats": 0}

    def fetch(url, headers):
        if url.endswith("/lineups"):
            calls["lineups"] += 1
            return json.dumps({"data": {"home": PLAYERS, "away": PLAYERS}}).encode()
        calls["stats"] += 1
        return json.dumps(
            {"data": {"home": {}, "away": {}}}
        ).encode()

    out1 = ingest_bigballs_day(
        wh, _day_payload(score=(1, 1)), competition="eng.1",
        date="2026-12-09", api_key="k",
        fetched_at="2026-12-09T22:00:00+00:00",
        now="2026-12-09T22:00:00+00:00", fetch=fetch,
    )
    assert calls["lineups"] == 1  # no window capture yet -> backstop ran

    # resolve the canonical fixture the day ingest created
    row = wh.conn.execute(
        "SELECT canonical_fixture_id FROM fixture_aliases WHERE provider=?",
        (PROVIDER,),
    ).fetchone()
    fixture_id = row[0]
    _seed_window_lineup(wh, fixture_id)

    calls["lineups"] = 0
    out2 = ingest_bigballs_day(
        wh, _day_payload(score=(1, 1)), competition="eng.1",
        date="2026-12-09", api_key="k",
        fetched_at="2026-12-09T22:30:00+00:00",
        now="2026-12-09T22:30:00+00:00", fetch=fetch,
    )
    assert calls["lineups"] == 0  # window capture present -> skipped
    # stats still fetched (different evidence)
    assert calls["stats"] >= 1
