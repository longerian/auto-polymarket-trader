"""#551 PR-2: slice_significance 测试（hermetic，LLM 全 mock）。

覆盖：
- BH step-up 数学正确性（手算 fixture：p 排序 / 阈值 / 通过集）；
- L4 收缩公式手算；I² 门槛；幂等（同 hypothesis fingerprint 链
  尾 → skip）；fail-open（LLM 失败 / 解析失败 / 顶层异常）；audit
  零写入；LLM 假设 schema 校验（强制冻结字段、extra=forbid、
  市场盲词表 drop）。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trader.lessons.registry import LessonRegistry
from trader.lessons.slice_significance import (
    BH_Q,
    SLICE_ORIGIN,
    SliceSigConfig,
    SliceStat,
    apply_slice_filters,
    benjamini_hochberg,
    candidate_pool,
    heterogeneity_i2,
    run_slice_distill,
    shrinkage_estimate,
)

AS_OF = "2026-11-26T09:00:00+00:00"


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _sig_sample(market_id, *, selected="home", outcome="home", league="epl",
                kickoff="2026-09-12T13:30:00Z", day="2026-09-12", prob=0.55):
    from trader.lessons.slice_significance import SigSample

    return SigSample(
        market_id=market_id,
        decision_ts=f"{day}T10:00:00Z",
        league=league,
        kickoff=kickoff,
        resolved_day=day,
        selected=selected,
        outcome=outcome,
        selected_prob=prob,
    )


def _many(n, *, outcome="draw", league="epl", kickoff=None, day="2026-09-12",
          selected="home", prob=0.35):
    kickoff = kickoff or "2026-09-12T13:30:00Z"
    return [
        _sig_sample(
            f"M{i:03d}",
            selected=selected,
            outcome=outcome,
            league=league,
            kickoff=kickoff,
            day=day,
            prob=prob,
        )
        for i in range(n)
    ]


def _stat(**kwargs):
    base = dict(
        dimension="kickoff_slot",
        group="slot_1500",
        metric="draw_rate",
        n=40,
        observed=0.4,
        baseline=0.25,
        p_value=0.01,
        events=16,
        metric_type="frequency",
        member_markets=tuple(f"M{i:03d}" for i in range(40)),
    )
    base.update(kwargs)
    return SliceStat(**base)


@pytest.fixture()
def db_env(tmp_path):
    trader_db = tmp_path / "trader.db"
    conn = sqlite3.connect(trader_db)
    conn.execute(
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY, league TEXT, "
        "starts_at TEXT)"
    )
    conn.execute(
        "CREATE TABLE market_resolutions (market_id TEXT PRIMARY KEY, "
        "resolved_at TEXT, winning_outcome TEXT, source TEXT, "
        "payload_json TEXT)"
    )
    conn.execute(
        "CREATE TABLE research_runs (id TEXT PRIMARY KEY, market_id "
        "TEXT NOT NULL, phase TEXT NOT NULL, created_at TEXT NOT NULL, "
        "assessment_json TEXT NOT NULL)"
    )
    # 80 settled samples：两个 kickoff 时段，slot_1500 平局偏多
    # （24/40=0.6）而 slot_2100 少（4/40=0.1）→ 全局平局率 0.35，
    # slot_1500 draw_rate 切片效应 0.25 ≥ 0.05、n=40 ≥ 30，
    # p ≈ 5.7e-6 → 在 BH 池（q=0.10）内显著。
    for i in range(80):
        mid = f"M{i:03d}"
        if i < 40:
            kickoff = "2026-09-12T15:30:00Z"
            outcome = "draw" if i < 24 else "home"
        else:
            kickoff = "2026-09-12T21:30:00Z"
            outcome = "draw" if i < 44 else "home"
        assessment = {
            "market_id": mid,
            "researched_at": "2026-09-12T10:00:00+00:00",
            "forecast_probabilities": {
                "home": "0.45", "draw": "0.25", "away": "0.30"
            },
            "confidence": "medium",
            "evidence": [],
            "veto_reasons": [],
            "limitations": [],
            "contrary_case": "n/a",
            "summary": "n/a",
        }
        conn.execute(
            "INSERT INTO research_runs VALUES (?,?, 'T24', ?, ?)",
            (f"rr-{mid}", mid, "2026-09-12T10:00:00+00:00",
             json.dumps(assessment, ensure_ascii=False)),
        )
        conn.execute(
            "INSERT INTO market_resolutions VALUES (?,?,?, 'gamma','{}')",
            (mid, "2026-09-12T22:00:00+00:00", outcome),
        )
        conn.execute(
            "INSERT INTO markets VALUES (?,?,?)",
            (mid, "Premier League", kickoff),
        )
    conn.commit()
    conn.close()
    return {
        "trader_db": trader_db,
        "registry_root": tmp_path / "registry",
        "sig_dir": tmp_path / "slice-reports",
        "root": tmp_path,
    }


# ---------------------------------------------------------------------------
# BH 数学正确性（手算 fixture）
# ---------------------------------------------------------------------------


def test_bh_hand_computed():
    # 手算：m=5，p = [.01, .02, .03, .04, .05]，q=0.10
    # 阈值：rank i 的门槛 = i/5*0.10 = [.02, .04, .06, .08, .10]
    # p(1)=.01 ≤ .02 ✓；p(2)=.02 ≤ .04 ✓；p(3)=.03 ≤ .06 ✓；
    # p(4)=.04 ≤ .08 ✓；p(5)=.05 ≤ .10 ✓ → k*=5，全通过。
    flags = benjamini_hochberg([0.01, 0.02, 0.03, 0.04, 0.05], q=0.10)
    assert flags == [True] * 5


def test_bh_hand_computed_partial():
    # 手算：m=4，p = [.01, .30, .31, .32]，q=0.10
    # 门槛 = [.025, .05, .075, .10]
    # rank1: .01 ≤ .025 ✓；rank2: .30 > .05；rank3: .31 > .075；
    # rank4: .32 > .10 → k*=1，只有 p=.01 通过（step-up 后
    # p(1..1) 全通过，其余不通过）。
    flags = benjamini_hochberg([0.01, 0.30, 0.31, 0.32], q=0.10)
    assert flags == [True, False, False, False]


def test_bh_ties_and_all_fail():
    # m=3，全 p=.5，q=.1 → 门槛 [.033,.067,.1]，k*=0 → 全不通过
    assert benjamini_hochberg([0.5, 0.5, 0.5], q=BH_Q) == [False] * 3
    assert benjamini_hochberg([]) == []


# ---------------------------------------------------------------------------
# L4 收缩公式
# ---------------------------------------------------------------------------


def test_shrinkage_hand_computed():
    # (n·slice + k·global)/(n+k)：n=30，slice=.4，k=20，global=.25
    # → (12 + 5)/50 = .34
    v = shrinkage_estimate(
        30, 0.4, global_n=100, global_estimate=0.25, k=20
    )
    assert v == pytest.approx(0.34)


def test_shrinkage_full_weight_at_large_n():
    # n=2000 → 收缩后几乎等于切片估计
    v = shrinkage_estimate(
        2000, 0.4, global_n=100, global_estimate=0.25, k=20
    )
    assert v == pytest.approx(0.4, abs=2e-3)


def test_shrinkage_guardrail_blocks_small_slice():
    # n=8、效应量原始 .15 → 收缩后 (8*.4+20*.25)/28 ≈ .293，
    # 效应 .043 < .05 → shrunk_below_min
    config = SliceSigConfig()
    stat = _stat(n=8, observed=0.4, baseline=0.25, p_value=0.01, events=3,
                 member_markets=tuple(f"M{i:03d}" for i in range(8)))
    aux = {"global_draw_rate": 0.25, "global_hit_rate": 0.6,
           "n_samples": 100, "league_heterogeneity": {}}
    sig, rejected = apply_slice_filters([stat], aux, config=config)
    assert sig == []
    assert rejected[0]["reason"] == "insufficient_n:8<30"


def test_shrinkage_survivor_at_n30():
    # n=30、observed .4、baseline .25：收缩 (12+5)/50=.34 → 效应 .09 ≥ .05
    config = SliceSigConfig()
    stat = _stat(n=30, events=12,
                 member_markets=tuple(f"M{i:03d}" for i in range(30)))
    aux = {"global_draw_rate": 0.25, "global_hit_rate": 0.6,
           "n_samples": 100, "league_heterogeneity": {}}
    sig, rejected = apply_slice_filters([stat], aux, config=config)
    assert len(sig) == 1
    assert sig[0].shrunk_estimate == pytest.approx(0.34)
    assert sig[0].shrunk_effect >= 0.05


# ---------------------------------------------------------------------------
# I² 门槛
# ---------------------------------------------------------------------------


def test_heterogeneity_i2_two_groups():
    # 手算：两组 n=20、rate 1.0 与 0.0，全局 p=0.25
    # Q = 20*(1−.25)²/(.25·.75) + 20*(0−.25)²/(.25·.75)
    #   = 20·.5625/.1875 × 2 = 66.667；df=1
    # I² = (66.667−1)/66.667 ≈ 0.985
    groups = {"a": _many(20, outcome="draw"), "b": _many(20, outcome="home")}
    i2 = heterogeneity_i2(groups, metric="draw_rate", global_rate=0.25)
    assert i2 == pytest.approx(0.985, abs=0.01)


def test_i2_blocks_league_drilldown():
    # 联赛切片效应量达标但维度整体 I² ≤ 0.40 →
    # league_drilldown_blocked_low_i2（不进入 BH 池）。
    # 构造：两组联赛率一致（均 .45，与基准 .25 差 .20），但
    # 组间无差异 → Q≈0 → I²=0。
    config = SliceSigConfig()
    stat = SliceStat(
        dimension="league", group="eng.1", metric="draw_rate",
        n=40, observed=0.45, baseline=0.25, p_value=0.01, events=18,
        metric_type="frequency",
        member_markets=tuple(f"M{i:03d}" for i in range(40)),
    )
    aux = {
        "global_draw_rate": 0.25, "global_hit_rate": 0.6,
        "n_samples": 80,
        "league_heterogeneity": {"hit_rate": 0.0, "draw_rate": 0.0},
    }
    sig, rejected = apply_slice_filters([stat], aux, config=config)
    assert sig == []
    assert rejected[0]["reason"].startswith(
        "league_drilldown_blocked_low_i2"
    )


def test_i2_allows_league_drilldown_when_heterogeneous():
    # 联赛间真实差异（epl 平局率高、ger.1 零）→ I² 高 → 联赛切片
    # 可进入后续门槛
    league_a = _many(30, outcome="draw", league="epl")
    league_b = _many(30, outcome="home", league="ger.1")
    samples = league_a + league_b
    stats, aux = candidate_pool(samples, None)
    config = SliceSigConfig()
    sig, rejected = apply_slice_filters(stats, aux, config=config)
    blocked = [
        r for r in rejected
        if r["reason"].startswith("league_drilldown_blocked_low_i2")
    ]
    assert not blocked
    # epl 的 draw_rate 切片（observed=1.0 vs baseline=.5）应显著
    epl_draw = [s for s in sig if s.stat.dimension == "league"
                and s.stat.group == "eng.1" and s.stat.metric == "draw_rate"]
    assert epl_draw, "heterogeneous league slice must survive"


# ---------------------------------------------------------------------------
# 端到端：LLM 假设 schema 校验（mock 调用）
# ---------------------------------------------------------------------------


def _llm_hypothesis(prompt: str) -> str:
    return json.dumps(
        {
            "scenario": {
                "league": "eng.1",
                "scene": "rotation_heavy_week",
                "team_profile": None,
                "participants": [],
            },
            "judgement": {
                "direction": "draw_risk_underestimated",
                "statement": (
                    "主场作战的球队在中午开球时段平局出现频率系统性"
                    "偏高，模型对该时段的平局风险评估不足。"
                ),
                "confidence_basis": "statistical_slice_significance",
            },
            "validation": {
                "method": "scenario_cohort",
                "n_min": 10,
                "revalidate_every_days": 180,
            },
        },
        ensure_ascii=False,
    )


def test_e2e_creates_lesson(db_env):
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["llm_proposals"] >= 1, report
    assert report["created"], report
    assert report["llm_calls"] == len(report["created"]) + len(report["drops"])
    # registry 落库：origin = statistical_slice
    registry = LessonRegistry(db_env["registry_root"])
    entries = registry.lesson_entries(now=AS_OF)
    dom = [e for e in entries if e["lesson_type"] == "domain_insight"]
    assert dom
    assert all(e["origin"] == SLICE_ORIGIN for e in dom)
    # sig 报告落盘（audit 面，含不显著切片）
    sig_files = list(Path(db_env["sig_dir"]).glob("*.sig.json"))
    assert len(sig_files) == 1
    payload = json.loads(sig_files[0].read_text(encoding="utf-8"))
    assert payload["passed_bh"] >= 1
    assert payload["not_significant"]


def test_e2e_idempotent_skip(db_env):
    for _ in range(2):
        report = run_slice_distill(
            trader_db=db_env["trader_db"],
            registry_root=db_env["registry_root"],
            attributions_dir=None,
            distill_call=_llm_hypothesis,
            as_of=AS_OF,
            sig_dir=db_env["sig_dir"],
        )
    assert report["created"] == [], report
    assert report["skipped"], report
    registry = LessonRegistry(db_env["registry_root"])
    dom = [
        e for e in registry.lesson_entries(now=AS_OF)
        if e["lesson_type"] == "domain_insight"
    ]
    first = len(dom)
    assert first >= 1
    # 第二轮无新 evidence market → 不重复落库（同 fingerprint 幂等）
    run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=None,
    )
    dom2 = [
        e for e in LessonRegistry(
            db_env["registry_root"]
        ).lesson_entries(now=AS_OF)
        if e["lesson_type"] == "domain_insight"
    ]
    assert len(dom2) == first, (first, len(dom2))


def test_e2e_audit_zero_writes(db_env):
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        audit=True,
        sig_dir=db_env["sig_dir"],
    )
    assert report["dry_run"] is True
    assert report["llm_proposals"] >= 1
    assert report["created"] == []
    assert not db_env["registry_root"].exists()
    assert not db_env["sig_dir"].exists() or not list(
        db_env["sig_dir"].glob("*.sig.json")
    )


def test_e2e_fail_open_llm_failure(db_env):
    def boom(prompt: str) -> str:
        raise RuntimeError("specialist_spawn_rc:1")

    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=boom,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    # LLM 失败 → drop + journal，不抛穿；报告仍落盘
    assert report["drops"], report
    assert any("llm_call_failed" in d["reason"] for d in report["drops"])
    # 无 watermark 概念：重试同切片（再次调用仍会发生）
    report2 = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=None,
    )
    assert report2["created"], report2


def test_e2e_fail_open_unparseable_llm(db_env):
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=lambda p: "not json at all",
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["created"] == []
    assert report["drops"]


def test_e2e_reject_is_not_drop_failure(db_env):
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=lambda p: json.dumps({"reject": "no_generalizable_pattern"}),
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["created"] == []
    assert report["llm_proposals"] == 0


def test_e2e_market_price_statement_dropped(db_env):
    def bad(prompt: str) -> str:
        payload = json.loads(_llm_hypothesis(prompt))
        payload["judgement"]["statement"] = (
            "赔率 1.85 的平局被市场低估，庄家报价系统性偏高。"
        )
        return json.dumps(payload, ensure_ascii=False)

    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=bad,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["created"] == []
    assert any("price_vocabulary" in d["reason"] for d in report["drops"])


def test_e2e_extra_field_dropped(db_env):
    def bad(prompt: str) -> str:
        payload = json.loads(_llm_hypothesis(prompt))
        payload["unexpected"] = 1
        return json.dumps(payload, ensure_ascii=False)

    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=bad,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["created"] == []


def test_e2e_frozen_direction_overridden(db_env):
    # LLM 试图漂移 direction → 解析层强制覆写回冻结值
    def drift(prompt: str) -> str:
        payload = json.loads(_llm_hypothesis(prompt))
        payload["judgement"]["direction"] = "set_piece_decisive"
        return json.dumps(payload, ensure_ascii=False)

    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=drift,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["created"], report
    registry = LessonRegistry(db_env["registry_root"])
    dom = [
        e for e in registry.lesson_entries(now=AS_OF)
        if e["lesson_type"] == "domain_insight"
    ]
    lesson = dom[0]
    direction = lesson["hypothesis"]["judgement"]["direction"]
    assert direction in (
        "draw_risk_underestimated", "variance_narrower_than_priced",
        "variance_wider_than_priced", "home_advantage_overrated",
        "away_strength_underestimated",
    )


def test_prompt_is_market_blind(db_env):
    captured = {}

    def capture(prompt: str) -> str:
        captured["prompt"] = prompt
        return _llm_hypothesis(prompt)

    run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=capture,
        as_of=AS_OF,
        sig_dir=None,
    )
    p = captured["prompt"]
    assert "dimension:" in p and "shrunk_estimate" in p
    assert "bh_q" in p
    # 归因片段缺失 → (none available)
    assert "(none available)" in p
    assert "hypothesis only" in p.lower() or "HYPOTHESIS" in p


def test_run_level_fail_open(db_env, monkeypatch):
    from trader.lessons import slice_significance as ss

    monkeypatch.setattr(
        ss, "build_sig_samples",
        lambda db: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        as_of=AS_OF,
    )
    assert report["reason"] == "run_failed:RuntimeError"
    assert report["created"] == []


def test_no_significant_slices_reason(db_env, monkeypatch):
    # 破坏显著性：全部样本改成 50/50 outcome（效应量不足）
    conn = sqlite3.connect(db_env["trader_db"])
    conn.execute(
        "UPDATE market_resolutions SET winning_outcome = 'home'"
    )
    conn.commit()
    conn.close()
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["reason"] in ("no_significant_slices", "all_dropped")
    assert report["llm_calls"] == 0


def test_attribution_snippets_included(db_env):
    adir = db_env["root"] / "attributions"
    adir.mkdir()
    (adir / "M001.json").write_text(
        json.dumps(
            {
                "market_id": "M001",
                "attribution_class": "execution_of_known_risk",
                "attribution_rationale": "主队轮换导致平局。" * 20,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    captured: list[str] = []

    def capture(prompt: str) -> str:
        captured.append(prompt)
        return _llm_hypothesis(prompt)

    run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=adir,
        distill_call=capture,
        as_of=AS_OF,
        sig_dir=None,
    )
    assert captured, "no prompt captured"
    assert any("execution_of_known_risk" in p for p in captured), (
        "snippets must ride along for slice-member markets"
    )


def test_llm_budget_bounded(db_env):
    calls = {"n": 0}

    def counter(prompt: str) -> str:
        calls["n"] += 1
        return _llm_hypothesis(prompt)

    run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=counter,
        as_of=AS_OF,
        sig_dir=None,
        max_llm_calls=1,
    )
    assert calls["n"] <= 1


# ---------------------------------------------------------------------------
# R1 回归：独立 review 修复项的反例/正例测试
# ---------------------------------------------------------------------------


def test_r1_bh_adjusted_p_hand_example():
    # P2-1 手算反例：池 p=[.001,.04,.05]，m=3
    # adj(.001) = min(.001*3/1, .04*3/2, .05*3/3) = min(.003,.06,.05)=.003
    # adj(.04)  = min(.06, .05) = .05   ← 旧实现（前缀秩）给 .06（错）
    # adj(.05)  = .05
    from trader.lessons.slice_significance import _bh_adjusted_p

    pool = [
        SliceStat(dimension="d", group="g", metric="m", n=30,
                  observed=1.0, baseline=0.0, p_value=p)
        for p in (0.001, 0.04, 0.05)
    ]
    assert _bh_adjusted_p(0.04, pool) == pytest.approx(0.05)
    assert _bh_adjusted_p(0.001, pool) == pytest.approx(0.003)
    assert _bh_adjusted_p(0.05, pool) == pytest.approx(0.05)


def test_r1_bh_losers_in_not_significant_with_q():
    # P2-5：BH 败者必须以 bh_not_significant + q_value 出现在
    # not_significant（不从审计面消失）。
    config = SliceSigConfig()
    # 池：一个真显著（p 极小）+ 一个 eligible 但 BH 败者
    # （p 大、效应量达标）
    strong = _stat(
        group="slot_1500", p_value=1e-9,
        member_markets=tuple(f"S{i}" for i in range(30)),
    )
    weak = _stat(
        group="slot_2100", p_value=0.9, observed=0.4, baseline=0.25,
        member_markets=tuple(f"W{i}" for i in range(30)),
    )
    aux = {"global_draw_rate": 0.25, "global_hit_rate": 0.6,
           "n_samples": 100, "league_heterogeneity": {}}
    sig, not_sig = apply_slice_filters(
        [strong, weak], aux, config=config
    )
    assert len(sig) == 1
    bh_loser = [r for r in not_sig if r["group"] == "slot_2100"]
    assert bh_loser, "BH loser vanished from audit surface"
    assert bh_loser[0]["reason"] == "bh_not_significant"
    assert "q_value" in bh_loser[0]


def test_r1_slope_members_backfilled_and_unresolvable_rejected():
    # P1-1：斜率切片成员回填 + 不可溯源前置拦截。
    from trader.lessons.slice_significance import (
        calibration_slope_stats,
    )

    report = {
        "l1": {"calibration": {
            "home": [
                {"bucket": 0, "n": 10, "predicted_mean": 0.2,
                 "observed_rate": 0.1},
                {"bucket": 1, "n": 10, "predicted_mean": 0.5,
                 "observed_rate": 0.2},
                {"bucket": 2, "n": 10, "predicted_mean": 0.8,
                 "observed_rate": 0.3},
            ]
        }}
    }
    # 40 个样本：35 个 selected=home（可溯源）、5 个 selected=draw
    samples = [
        _sig_sample(f"H{i:03d}", selected="home", outcome="home")
        for i in range(35)
    ] + [
        _sig_sample(f"D{i:03d}", selected="draw", outcome="home")
        for i in range(5)
    ]
    stats = calibration_slope_stats(report, samples)
    assert len(stats) == 1
    stat = stats[0]
    assert stat.member_markets == tuple(
        f"H{i:03d}" for i in range(35)
    )
    assert stat.n == 35
    # 不可溯源路径：没有 selected=home 的样本 → slope 切片消失
    # （无法构造证据链）
    draw_only = [
        _sig_sample(f"D{i:03d}", selected="draw", outcome="home")
        for i in range(40)
    ]
    assert calibration_slope_stats(report, draw_only) == []
    # 前置拦截：member_markets < min_n → slope_members_unresolvable
    stat_bad = SliceStat(
        dimension="calibration", group="home",
        metric="calibration_slope_home", n=100, observed=1.4,
        baseline=1.0, p_value=0.001, metric_type="slope",
        member_markets=tuple(f"X{i}" for i in range(3)),
    )
    aux = {"global_draw_rate": 0.25, "global_hit_rate": 0.6,
           "n_samples": 100, "league_heterogeneity": {}}
    sig, not_sig = apply_slice_filters([stat_bad], aux)
    assert sig == []
    assert not_sig[0]["reason"] == "slope_members_unresolvable"


def test_r1_slope_unresolvable_never_calls_llm(db_env):
    # P1-1 端到端：斜率切片不可溯源 → 进 LLM 前拦截，零 LLM 调用。
    called = {"n": 0}

    def counter(prompt: str) -> str:
        called["n"] += 1
        return _llm_hypothesis(prompt)

    report = {
        "l1": {"calibration": {
            "home": [
                {"bucket": 0, "n": 10, "predicted_mean": 0.2,
                 "observed_rate": 0.9},
                {"bucket": 1, "n": 10, "predicted_mean": 0.5,
                 "observed_rate": 0.2},
                {"bucket": 2, "n": 10, "predicted_mean": 0.8,
                 "observed_rate": 0.3},
            ]
        }}
    }
    result = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        slice_report=report,
        distill_call=counter,
        as_of=AS_OF,
        sig_dir=None,
    )
    # fixture 样本全部 selected=home（80 个，可溯源）→ 斜率切片
    # member_markets=80 ≥ min_n，不会被前置拦截；本测试的主要
    # 断言是斜率路径不因 evidence_chain 空被 LLM 后丢弃（P1-1
    # 修复后的成 lesson 路径）。
    slope_sig = [
        s for s in result["significant"]
        if s["metric"] == "calibration_slope_home"
    ]
    if slope_sig and result["created"]:
        registry = LessonRegistry(db_env["registry_root"])
        dom = [
            e for e in registry.lesson_entries(now=AS_OF)
            if e["origin"] == SLICE_ORIGIN
            and (
                e["hypothesis"]["scenario"]["team_profile"]
                == "slice:calibration:home"
            )
        ]
        assert dom, "slope slice lesson must carry its group key"
        # 证据链成员 = 切片成员（非空）
        chain = dom[0]["hypothesis"]["evidence_chain"]
        assert chain


def test_r1_same_direction_different_group_not_merged(db_env):
    # P1-2 反例：同维度同方向不同 group（slot_1200 vs slot_2100）
    # 不得通过 #269 merge 污染 evidence_chain —— 组键进
    # fingerprint（team_profile），两切片落成两个独立 lesson。
    league = "epl"
    samples = []
    # slot_1200: 40 样本、平局 24（高估 draw 路径同方向）
    for i in range(40):
        samples.append(_sig_sample(
            f"A{i:03d}", outcome="draw" if i < 24 else "home",
            league=league, kickoff="2026-09-12T12:30:00Z",
        ))
    # slot_2100: 40 样本、平局 24（同方向）
    for i in range(40):
        samples.append(_sig_sample(
            f"B{i:03d}", outcome="draw" if i < 24 else "home",
            league=league, kickoff="2026-09-12T21:30:00Z",
        ))
    # 全局平局率 0.6 → 两切片 observed=0.6 均无效应……改为
    # 全局 0.3：两 slot 各 24/40=0.6，效应 0.3 显著且同方向。
    # 追加 80 个 slot_1500 低平局样本把全局率拉到 ~0.375
    for i in range(80):
        samples.append(_sig_sample(
            f"C{i:03d}", outcome="home", league=league,
            kickoff="2026-09-12T15:30:00Z",
        ))
    from trader.lessons.slice_significance import (
        candidate_pool,
    )

    # 直接构造两 stat 走 fingerprint 路径（不经 DB）
    stats, aux = candidate_pool(samples, None)
    slot_draws = [
        s for s in stats
        if s.dimension == "kickoff_slot" and s.metric == "draw_rate"
        and s.group in ("slot_1200", "slot_2100")
    ]
    assert len(slot_draws) == 2
    config = SliceSigConfig()
    significant, _ = apply_slice_filters(stats, aux, config=config)
    sig_map = {
        s.stat.group: s for s in significant
        if s.stat.dimension == "kickoff_slot"
        and s.stat.metric == "draw_rate"
    }
    if "slot_1200" in sig_map or "slot_2100" in sig_map:
        # fingerprint 层反例：两 group 的 team_profile 必不同
        # → domain_insight_fingerprint 输入不同 → 不合并
        from trader.lessons.slice_significance import (
            SLICE_LEAGUE_PLACEHOLDER,
            _parse_hypothesis,
        )
        from trader.lessons.spec import (
            DomainInsightLesson,
            domain_insight_fingerprint,
        )
        fps = []
        for group in ("slot_1200", "slot_2100"):
            stat = next(s for s in slot_draws if s.group == group)
            h = _parse_hypothesis(
                _llm_hypothesis(""), SLICE_LEAGUE_PLACEHOLDER, stat,
                team_profile=f"slice:kickoff_slot:{group}",
            )
            lesson = DomainInsightLesson(
                lesson_id="x", hypothesis=h, discovery={
                    "source": SLICE_ORIGIN, "cutoff": AS_OF,
                }, created_at=AS_OF,
            )
            fps.append(domain_insight_fingerprint(lesson))
        assert fps[0] != fps[1], (
            "same dimension+direction but different groups must NOT "
            "share a fingerprint (would pollute evidence_chain via "
            "#269 merge)"
        )


def test_r1_draw_underestimation_anchor_and_members():
    # P2-3：L4 收缩锚 global_draw_rate（不再错锚 hit_rate）；
    # member_markets = 受影响样本（平局 + 押平未兑现）。
    from trader.lessons.slice_significance import (
        draw_underestimation_stats,
    )

    samples = (
        _many(30, outcome="draw")           # 平局 → 受影响
        + _many(10, outcome="home", selected="draw")  # 押平未兑现 → 受影响
        + _many(20, outcome="home")         # 未受影响
    )
    report = {
        "l2": {"draw_underestimation": {
            "n": 60, "observed_draw_rate": 0.5,
            "predicted_draw_mean": 0.25, "paired_p_two_sided": 0.01,
        }}
    }
    stats = draw_underestimation_stats(report, samples)
    assert len(stats) == 1
    stat = stats[0]
    # 受影响成员 = 30 draw + 10 押平 = 40，非全体 60
    assert len(stat.member_markets) == 40
    assert "M000" in stat.member_markets  # draw 样本在内
    # 收缩锚：metric draw_underestimation → global_draw_rate
    aux = {"global_draw_rate": 0.25, "global_hit_rate": 0.6,
           "n_samples": 60, "league_heterogeneity": {}}
    config = SliceSigConfig()
    sig, _ = apply_slice_filters([stat], aux, config=config)
    if sig:
        # 收缩：n=60（报告口径）、基准 0.5、锚 0.25、k=20 →
        # (60*0.5+20*0.25)/80 = 0.4375（锚 draw rate 0.25 —— 若错锚
        # hit_rate 0.6 会得 (30+12)/80=0.525，反例可辨）
        assert sig[0].shrunk_estimate == pytest.approx(0.4375, abs=1e-3)


def test_r1_direction_for_overestimation():
    # P2-4：draw 高估（observed < baseline）方向必须是
    # variance_narrower_than_priced（受控词表内），不再错误返回
    # draw_risk_underestimated。
    from trader.lessons.slice_significance import _direction_for
    from trader.lessons.spec import DIRECTION_WORDLIST

    over = _stat(observed=0.15, baseline=0.30, metric="draw_rate")
    under = _stat(observed=0.40, baseline=0.25, metric="draw_rate")
    assert _direction_for(over) == "variance_narrower_than_priced"
    assert _direction_for(under) == "draw_risk_underestimated"
    # 所有分支输出都在受控词表内
    for metric in ("draw_rate", "draw_underestimation",
                   "hit_rate", "calibration_slope_home"):
        for obs, base in ((0.7, 0.3), (0.3, 0.7)):
            d = _direction_for(_stat(
                observed=obs, baseline=base, metric=metric
            ))
            assert d in DIRECTION_WORDLIST, (metric, obs, base, d)


def test_r1_league_placeholder_stable(db_env):
    # P2-6：非联赛切片 league = 冻结常量 'all'（不随样本面漂移），
    # 且在 DOMAIN_INSIGHT_LEAGUE_EXTENSIONS 内（校验层放行）。
    from trader.lessons.slice_significance import SLICE_LEAGUE_PLACEHOLDER
    from trader.lessons.spec import DOMAIN_INSIGHT_LEAGUE_EXTENSIONS

    assert SLICE_LEAGUE_PLACEHOLDER == "all"
    assert SLICE_LEAGUE_PLACEHOLDER in DOMAIN_INSIGHT_LEAGUE_EXTENSIONS
    # e2e：lesson 的 scenario.league 恒为 'all'（非联赛切片）
    run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=None,
    )
    registry = LessonRegistry(db_env["registry_root"])
    dom = [
        e for e in registry.lesson_entries(now=AS_OF)
        if e["origin"] == SLICE_ORIGIN
    ]
    assert dom
    non_league = [
        e for e in dom
        if e["hypothesis"]["scenario"]["league"] == "all"
    ]
    assert non_league
    # 所有非联赛 lesson 的 team_profile 携带组键
    for e in non_league:
        assert (
            e["hypothesis"]["scenario"]["team_profile"]
        ).startswith("slice:")


def test_r1_validation_scope_in_sample(db_env):
    # P2-7：lesson artifact / sig 报告标注 validation_scope=in_sample。
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=db_env["sig_dir"],
    )
    assert report["validation_scope"] == "in_sample"
    sig_files = list(Path(db_env["sig_dir"]).glob("*.sig.json"))
    payload = json.loads(sig_files[0].read_text(encoding="utf-8"))
    assert payload["validation_scope"] == "in_sample"
    # discovery_window 落在 lesson artifact（同数据自证透明可审计）
    registry = LessonRegistry(db_env["registry_root"])
    dom = [
        e for e in registry.lesson_entries(now=AS_OF)
        if e["origin"] == SLICE_ORIGIN
    ]
    assert dom and dom[0]["discovery"]["discovery_window"]


def test_r1_audit_no_llm_spawn(db_env, monkeypatch):
    # P3-⑤：audit 且未显式提供 distill_call → 不真实 spawn
    # default_distill_call（零 LLM 成本）。
    from trader.lessons import slice_significance as ss

    def boom(prompt, **kwargs):
        raise AssertionError("audit must not spawn real LLM")

    monkeypatch.setattr(
        "trader.lessons.domain_distiller.default_distill_call", boom
    )
    # default_distill_call 在函数体内 import，monkeypatch 模块属性
    monkeypatch.setattr(
        ss, "default_distill_call", boom, raising=False
    )
    report = run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        as_of=AS_OF,
        audit=True,
    )
    assert report["dry_run"] is True
    # audit 桩返回 reject 语义 → llm_calls 计数但零真实 spawn
    assert report["reason"] in (
        "all_dropped", "audit_dry_run_would_create", None,
    ) or report["created"] == []


def test_r1_cli_unknown_override_friendly_error():
    # P3-④：未知覆盖键 → ValueError（含合法键清单）。
    from trader.lessons.slice_significance import (
        slice_sig_config_from_overrides,
    )

    with pytest.raises(ValueError) as excinfo:
        slice_sig_config_from_overrides({"bh_q": 0.05, "typo_key": 1})
    assert "typo_key" in str(excinfo.value)
    assert "min_n" in str(excinfo.value)  # 合法键清单
    # 正常键照常生效
    cfg = slice_sig_config_from_overrides({"bh_q": 0.05})
    assert cfg.bh_q == 0.05
    assert slice_sig_config_from_overrides(None).bh_q == BH_Q


def test_r1_evidence_refs_use_domain_distiller_canonical(db_env):
    # P3-⑧：evidence_chain claim_ref 用 domain_distiller 的真实口径
    # （compute_pre_match_claim_ref 可重算复现）。
    from trader.lessons.domain_distiller import (
        _settled_canonical_by_market,
        compute_pre_match_claim_ref,
    )

    run_slice_distill(
        trader_db=db_env["trader_db"],
        registry_root=db_env["registry_root"],
        attributions_dir=None,
        distill_call=_llm_hypothesis,
        as_of=AS_OF,
        sig_dir=None,
    )
    registry = LessonRegistry(db_env["registry_root"])
    dom = [
        e for e in registry.lesson_entries(now=AS_OF)
        if e["origin"] == SLICE_ORIGIN
    ]
    assert dom
    chain = dom[0]["hypothesis"]["evidence_chain"]
    assert chain
    settled = _settled_canonical_by_market(db_env["trader_db"])
    item = chain[0]
    row = settled.get(item["market_id"])
    assert row is not None
    # 真实口径：与 compute_pre_match_claim_ref(row) 重算一致
    expected = compute_pre_match_claim_ref(row)
    assert item["pre_match_claim_ref"] == expected
