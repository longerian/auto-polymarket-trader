"""i597-f + i596b: value-level observation dedup + old attribution formats."""
import json
import sys
from pathlib import Path

import pytest


def _wh(tmp_path):
    sys.path.insert(0, ".")
    from trader.football.warehouse import FootballWarehouse

    wh = FootballWarehouse.open(tmp_path / "wh.db")
    return wh


def test_record_observation_value_dedup(tmp_path):
    wh = _wh(tmp_path)
    kw = dict(
        entity_type="fixture",
        entity_id="fx-1",
        feature_key="final_score",
        observed_at="2026-11-29T18:00:00+00:00",
        provider="football-data",
        provider_entity_id="999",
        fetched_at="2026-12-01T01:35:00+00:00",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="hash-a",
        value_json='{"home_goals": 2}',
    )
    wh.record_observation(**kw)
    # second batch 15s later, different fetched_at + payload hash, SAME value
    kw2 = dict(kw)
    kw2["fetched_at"] = "2026-12-01T01:35:15+00:00"
    kw2["raw_payload_hash"] = "hash-b"
    wh.record_observation(**kw2)
    rows = wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations WHERE entity_id='fx-1'"
    ).fetchone()[0]
    assert rows == 1
    # a genuinely different value still appends
    kw3 = dict(kw)
    kw3["fetched_at"] = "2026-12-02T01:35:00+00:00"
    kw3["raw_payload_hash"] = "hash-c"
    kw3["value_json"] = '{"home_goals": 3}'
    wh.record_observation(**kw3)
    rows = wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations WHERE entity_id='fx-1'"
    ).fetchone()[0]
    assert rows == 2
    wh.close()


def test_hindsight_old_format_fallback(tmp_path):
    """i596b: old flat + oldest string match formats must yield score/outcome."""
    from trader.dashboard_server import _hindsight_parse_match

    # new format
    raw = {"match": {"fixture": "A vs B", "final_score": "2-1",
                     "winning_outcome": "home", "decision_ranking": ["home"], "kickoff_at": "x"}}
    m = _hindsight_parse_match(raw)
    assert m["final_score"] == "2-1" and m["winning_outcome"] == "home"
    # old flat format
    raw = {"final_score": "1-2", "winning_outcome": "away"}
    m = _hindsight_parse_match(raw)
    assert m["final_score"] == "1-2" and m["winning_outcome"] == "away"
    # oldest string format with decision dict
    raw = {"match": "Aston Villa vs Forest", "decision": {
        "ranking": ["home", "away"], "actual_winning_outcome": "away"}}
    m = _hindsight_parse_match(raw)
    assert m["fixture"] == "Aston Villa vs Forest"
    assert m["winning_outcome"] == "away"
    assert m["decision_ranking"] == ["home", "away"]
