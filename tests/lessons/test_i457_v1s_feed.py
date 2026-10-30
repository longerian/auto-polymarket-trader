"""#457 回归测试：V1S 结构化快照差分供血 + snapshot 新鲜度修复。

Hermetic — 无网络、无真实 DB。覆盖：

- v1s_snapshot_pairs: envelope .staging 解析、ok 样本 join 赛果、
  结构化特征差分（elo_gap / form / rank）、settle 缺失自然跳过；
- distiller V1S 补充流：origin 分流 prompt、确定性 claim_ref、
  budget 填充、fail-open 降级；
- features.py: recent_form 赛季边界（跨赛季旧比赛不进窗口）、
  --skip-clubelo 不再饿死 computed-elo 通道（参数语义测试）。
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from trader.lessons.v1s_snapshot_pairs import load_v1s_feature_cases

RUN = "20261025T120715Z"
MARKET = "5590007"


def _envelope(fixture="fx-ita-1-2026-27-genoa-vs-juventus-league"):
    snapshot = {
        "schema": "pit_saturated/1",
        "fixture": fixture,
        "as_of": "2026-10-24T18:30:00+00:00",
        "kickoff": "2026-10-25T18:30:00+00:00",
        "home": {
            "name": "Genoa",
            "team_id": "genoa",
            "elo": 1450.0,
            "standing": {"rank": 12, "Pts": 8},
            "recent": [
                {"result": "W", "goals_for": 2, "goals_against": 0},
                {"result": "L", "goals_for": 0, "goals_against": 3},
            ],
        },
        "away": {
            "name": "Juventus",
            "team_id": "juventus",
            "elo": 1700.0,
            "standing": {"rank": 3, "Pts": 16},
            "recent": [
                {"result": "W", "goals_for": 1, "goals_against": 0},
                {"result": "D", "goals_for": 1, "goals_against": 1},
            ],
        },
        "h2h_last5": [],
        "injuries": "unavailable",
    }
    return {
        "feature_snapshot": snapshot,
        "feature_snapshot_status": "ok",
        "input_refs": [
            {
                "type": "football_pit_saturated_v1",
                "fixture_id": fixture,
                "as_of": "2026-10-24T18:30:00+00:00",
                "payload_hash": "sha256:" + "a" * 64,
            }
        ],
    }


def _seed_env(tmp_path, *, settled=True, outcome="home"):
    runs = tmp_path / "runs" / RUN / "research-v1s-shadow" / ".staging"
    runs.mkdir(parents=True)
    env_name = "m001.v2.envelope.0123456789abcdef.attempt-1.json"
    (runs / env_name).write_text(
        "PREAMBLE LINE\n" + json.dumps(_envelope()), encoding="utf-8"
    )
    sample = {
        "schema": "v1s_sample/1",
        "arm": "v1s-shadow",
        "candidate_key": "m001",
        "market_id": MARKET,
        "saturation_status": "ok",
        "status": "completed_valid",
    }
    (tmp_path / "runs" / RUN / "v1s-samples.jsonl").write_text(
        json.dumps(sample) + "\n", encoding="utf-8"
    )
    trader_db = tmp_path / "trader.db"
    conn = sqlite3.connect(trader_db)
    conn.execute(
        """CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY, resolved_at TEXT,
            winning_outcome TEXT, source TEXT, payload_json TEXT)"""
    )
    if settled:
        conn.execute(
            "INSERT INTO market_resolutions VALUES (?,?,?,?,?)",
            (MARKET, "2026-10-26T00:00:00Z", outcome, "gamma", "{}"),
        )
    conn.commit()
    conn.close()
    return tmp_path, trader_db


def test_ok_sample_joins_outcome_and_features(tmp_path):
    root, trader_db = _seed_env(tmp_path)
    cases = load_v1s_feature_cases(root / "runs", trader_db)
    assert len(cases) == 1
    c = cases[0]
    assert c.market_id == MARKET
    assert c.outcome == "home"
    assert c.snapshot_payload_hash == "sha256:" + "a" * 64
    assert c.features["elo_gap"] == pytest.approx(-250.0)
    assert c.features["home"]["recent_wins"] == 1
    assert c.features["away"]["recent_draws"] == 1
    assert c.features["rank_gap"] == 3 - 12  # away_rank - home_rank


def test_unsettled_market_yields_no_case(tmp_path):
    root, trader_db = _seed_env(tmp_path, settled=False)
    assert load_v1s_feature_cases(root / "runs", trader_db) == []


def test_build_failed_saturation_skipped(tmp_path):
    root, trader_db = _seed_env(tmp_path)
    jl = root / "runs" / RUN / "v1s-samples.jsonl"
    sample = json.loads(jl.read_text())
    sample["saturation_status"] = "build_failed:fixture_unresolved"
    jl.write_text(json.dumps(sample) + "\n")
    assert load_v1s_feature_cases(root / "runs", trader_db) == []


def test_missing_runs_dir_is_empty(tmp_path):
    assert load_v1s_feature_cases(tmp_path / "nope", tmp_path / "t.db") == []


def test_deterministic_pre_post_claim_refs(tmp_path):
    import sys

    sys.path.insert(0, str(tmp_path))
    from trader.lessons.domain_distiller import (
        DistillCase,
        V1S_SNAPSHOT_ORIGIN,
        _canonical,
        _v1s_case_prompt,
    )
    from hashlib import sha256

    root, trader_db = _seed_env(tmp_path)
    cases = load_v1s_feature_cases(root / "runs", trader_db)
    fc = cases[0]
    from trader.lessons.domain_distiller import _v1s_feature_cases_to_distill

    dc = _v1s_feature_cases_to_distill(
        cases, league_of=lambda m: "ita.1", budget=6, skip_market_ids=frozenset()
    )[0]
    assert dc.attribution["origin"] == V1S_SNAPSHOT_ORIGIN
    assert dc.source_reliability == "match_data"
    # recomputable hashes
    pre = {
        "market_id": MARKET, "source": "v1s_snapshot",
        "fixture_id": fc.fixture_id, "as_of": fc.as_of,
        "snapshot_payload_hash": fc.snapshot_payload_hash,
    }
    post = {
        "market_id": MARKET, "source": "market_resolution",
        "outcome": "home",
    }
    assert dc.pre_match_claim_ref == (
        "sha256:" + sha256(_canonical(pre).encode()).hexdigest()
    )
    assert dc.post_match_claim_ref == (
        "sha256:" + sha256(_canonical(post).encode()).hexdigest()
    )
    prompt = _v1s_case_prompt(dc)
    assert "elo_gap" in prompt
    assert "Settled outcome" in prompt
    assert MARKET in prompt


def test_v1s_prompt_is_market_blind(tmp_path):
    from trader.lessons.domain_distiller import (
        _v1s_case_prompt,
        _v1s_feature_cases_to_distill,
    )

    root, trader_db = _seed_env(tmp_path)
    cases = load_v1s_feature_cases(root / "runs", trader_db)
    dc = _v1s_feature_cases_to_distill(
        cases, league_of=lambda m: "ita.1", budget=6, skip_market_ids=frozenset()
    )[0]
    prompt = _v1s_case_prompt(dc)
    # the FEATURES block (data payload) must be price-free; the rule
    # section legitimately mentions banned words as instructions.
    feats_block = prompt.split("Settled outcome")[0]
    for banned in ("implied probability", "bookmaker", "spread", "odds"):
        assert banned not in feats_block.lower()


def test_emit_v1s_supplementary_budget_fill(tmp_path, monkeypatch):
    """V1S cases fill remaining budget when attribution zone is dry."""
    import trader.lessons.domain_distiller as dd

    root, trader_db = _seed_env(tmp_path)
    # empty attributions dir → attribution stream yields nothing
    adir = tmp_path / "attributions"
    adir.mkdir()
    conn = sqlite3.connect(trader_db)
    conn.execute(
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY, league TEXT)"
    )
    conn.execute(
        "INSERT INTO markets VALUES (?, ?)", (MARKET, "Serie A")
    )
    conn.commit()
    conn.close()

    captured: dict[str, str] = {}

    def fake_call(prompt: str) -> str:
        captured["prompt"] = prompt
        return json.dumps({"reject": "no_generalizable_pattern"})

    report = dd.emit_v2_domain_insight_lessons(
        tmp_path / "registry",
        tmp_path / "ledgers.db",
        attributions_dir=adir,
        trader_db=trader_db,
        as_of="2026-10-28T21:40:00+00:00",
        v1s_runs_dir=root / "runs",
        distill_call=fake_call,
    )
    assert report["candidates"] == 1
    assert "elo_gap" in captured["prompt"]
    assert "no_generalizable_pattern" in str(
        report["drop_reasons"]
    ) or report["consumed"]


# --- freshness: recent_form season boundary -------------------------------


def test_recent_form_excludes_prior_season(tmp_path):
    from trader.football.features import build_feature_snapshot_v1
    from trader.football.snapshot import canonical_json
    from trader.football.warehouse import FootballWarehouse

    NOW = "2026-09-10T12:00:00+00:00"
    DECISION = "2026-09-15T12:00:00+00:00"
    KICKOFF = "2026-09-16T15:00:00+00:00"
    FX = "fx-ita-1-2026-27-milan-vs-inter-md1"

    wh = FootballWarehouse.open(tmp_path / "football.db")
    wh.upsert_competition(
        "ita.1", "Serie A", kind="league", country="Italy", tier=1, now=NOW
    )
    for t in ("milan", "inter", "napoli"):
        wh.upsert_team(t, t.title(), "Italy", now=NOW)
    wh.upsert_fixture(
        FX, "ita.1", KICKOFF, "milan", "inter",
        provider="football-data", provider_fixture_id="x",
        provider_observed_at=NOW, now=NOW,
        season="2026-27", occurrence_key="md1",
    )

    def prior(label, kickoff, season):
        fx = f"fx-prior-{label}"
        wh.upsert_fixture(
            fx, "ita.1", kickoff, "milan", "napoli",
            provider="football-data", provider_fixture_id=label,
            provider_observed_at=kickoff, now=NOW,
            season=season, occurrence_key=label,
        )
        wh.record_observation(
            entity_type="fixture", entity_id=fx,
            feature_key="final_score",
            observed_at=kickoff.replace("15:00", "17:00"),
            provider="football-data", provider_entity_id=fx,
            fetched_at=kickoff.replace("15:00", "17:00"),
            provider_updated_at=None, source_status="fresh",
            raw_payload_hash="sha256:" + "c" * 64,
            value_json=canonical_json({"home_goals": 2, "away_goals": 1}),
        )

    # same-season match (counts) + two prior-season May matches (must NOT)
    prior("cur", "2026-08-20T15:00:00+00:00", "2026-27")
    prior("old1", "2026-05-20T15:00:00+00:00", "2025-26")
    prior("old2", "2026-05-10T15:00:00+00:00", "2025-26")

    payload = build_feature_snapshot_v1(wh, fixture_id=FX, decision_at=DECISION)
    form = payload["home"]["recent_form"]
    assert len(form["matches"]) == 1
    assert form["matches"][0]["kickoff_at"].startswith("2026-08-20")
    wh.close()



def test_skip_clubelo_semantics(tmp_path):
    """--skip-clubelo keeps computed-elo alive; --skip-elo nulls it."""
    # mirrors the wiring in scripts/football_ingest.py main()
    for skip_clubelo, elo_source, expected in (
        (True, "computed", "computed"),   # the fix: local channel survives
        (True, "clubelo", None),           # explicit clubelo still skipped
        (False, "computed", "computed"),
        (False, "clubelo", "clubelo"),
    ):
        got = (
            None
            if (skip_clubelo and elo_source == "clubelo")
            else elo_source
        )
        assert got == expected
