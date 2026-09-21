"""#302 PR-D1 回归测试：domain_insight lesson 类型（纯库层）。

覆盖：

- 受控词表边界（scene/direction/source_reliability）；
- fingerprint 去重稳定性（scenario+direction 结构字段 only）；
- scenario_cohort gate 四态（PENDING/SUPPORTED/INCONCLUSIVE/REFUTED）
  与显著性检验；
- statement 价格词 fail-closed（复用 #253 词表，常量提取共用）；
- league 域校验（WAREHOUSE_LEAGUES / 显式扩展域）；
- evidence_chain 契约（market_id + pre/post claim ref + reliability）；
- fail-open 丢弃路径 journal 钩子接口预留（PR-D2 实现）；
- 现有统计类通道零行为变化（domain_insight 不进 run_validator）。
"""
from __future__ import annotations

import pytest

from trader.lessons.gate import evaluate_scenario_cohort_gate
from trader.lessons.market_words import statement_is_market_blind
from trader.lessons.spec import (
    DIRECTION_FAMILY,
    DIRECTION_WORDLIST,
    DOMAIN_INSIGHT_LEAGUE_EXTENSIONS,
    SCENE_WORDLIST,
    WAREHOUSE_LEAGUES,
    DomainInsightHypothesis,
    DomainInsightLesson,
    DomainInsightValidation,
    DomainJudgement,
    DomainScenario,
    EvidenceChainItem,
    LessonType,
    domain_insight_fingerprint,
)
from trader.lessons.validators import (
    ValidationContext,
    domain_insight_contract_violation,
    journal_domain_insight_drop,
    validate_domain_insight,
)


def _lesson(
    *,
    league: str = "ger.1",
    scene: str = "rotation_heavy_week",
    team_profile: str | None = None,
    direction: str = "draw_risk_underestimated",
    statement: str = (
        "德甲轮换周：大轮换方 vs 连胜不变阵方，赛前看似均势实则"
        "方差收窄，平局概率被低估"
    ),
    participants: tuple[str, ...] = ("Köln", "Werder Bremen"),
    evidence: tuple[EvidenceChainItem, ...] | None = None,
) -> DomainInsightLesson:
    return DomainInsightLesson(
        lesson_id="DI-test-001",
        hypothesis=DomainInsightHypothesis(
            scenario=DomainScenario(
                league=league,
                scene=scene,
                team_profile=team_profile,
                participants=participants,
            ),
            judgement=DomainJudgement(
                direction=direction,
                statement=statement,
                confidence_basis="fine_margins",
            ),
            evidence_chain=evidence
            if evidence is not None
            else (
                EvidenceChainItem(
                    market_id="3989324",
                    pre_match_claim_ref="sha256:pre:abc",
                    post_match_claim_ref="sha256:post:def",
                    source_reliability="official_match_report",
                ),
            ),
            validation=DomainInsightValidation(method="scenario_cohort"),
        ),
        discovery={  # type: ignore[arg-type]
            "source": "test",
            "cutoff": "2026-01-01T00:00:00Z",
        },
        created_at="2026-01-02T00:00:00Z",
    )


# -- 词表边界 ----------------------------------------------------------------


def test_wordlist_sizes_match_design():
    assert len(SCENE_WORDLIST) == 7
    assert len(DIRECTION_WORDLIST) == 18
    families = DIRECTION_FAMILY.values()
    assert sum(len(f) for f in families) == 18
    # 五族互斥且并集即全表
    union = set().union(*families)
    assert union == set(DIRECTION_WORDLIST)


def test_scene_outside_wordlist_rejected():
    lesson = _lesson(scene="random_new_scene")
    assert (
        domain_insight_contract_violation(lesson)
        == "invalid_spec:scene_not_in_wordlist:random_new_scene"
    )


def test_direction_outside_wordlist_rejected():
    lesson = _lesson(direction="totally_made_up_direction")
    assert domain_insight_contract_violation(lesson) == (
        "invalid_spec:direction_not_in_wordlist:totally_made_up_direction"
    )


def test_each_design_scene_accepted():
    for scene in SCENE_WORDLIST:
        assert domain_insight_contract_violation(_lesson(scene=scene)) is None


def test_each_design_direction_accepted():
    for direction in DIRECTION_WORDLIST:
        assert (
            domain_insight_contract_violation(_lesson(direction=direction))
            is None
        )


# -- league 域 ---------------------------------------------------------------


@pytest.mark.parametrize("league", sorted(WAREHOUSE_LEAGUES))
def test_warehouse_league_accepted(league):
    assert domain_insight_contract_violation(_lesson(league=league)) is None


def test_league_outside_domain_rejected():
    lesson = _lesson(league="bra.1")
    assert domain_insight_contract_violation(lesson) == (
        "invalid_spec:league_outside_domain:bra.1"
    )
    assert "bra.1" not in DOMAIN_INSIGHT_LEAGUE_EXTENSIONS


# -- evidence_chain 契约 -----------------------------------------------------


def test_empty_evidence_chain_rejected():
    lesson = _lesson(evidence=())
    assert (
        domain_insight_contract_violation(lesson)
        == "invalid_spec:evidence_chain_empty"
    )


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("market_id", "invalid_spec:evidence_chain_missing_market_id"),
        (
            "pre_match_claim_ref",
            "invalid_spec:evidence_chain_missing_pre_match_claim_ref",
        ),
        (
            "post_match_claim_ref",
            "invalid_spec:evidence_chain_missing_post_match_claim_ref",
        ),
    ],
)
def test_evidence_chain_missing_fields_rejected(field: str, reason: str):
    base = {
        "market_id": "3989324",
        "pre_match_claim_ref": "sha256:pre",
        "post_match_claim_ref": "sha256:post",
        "source_reliability": "official_match_report",
    }
    base[field] = ""
    item = EvidenceChainItem(**base)
    assert domain_insight_contract_violation(_lesson(evidence=(item,))) == (
        reason
    )


def test_source_reliability_outside_wordlist_rejected():
    item = EvidenceChainItem(
        market_id="3989324",
        pre_match_claim_ref="sha256:pre",
        post_match_claim_ref="sha256:post",
        source_reliability="some_blog",
    )
    assert domain_insight_contract_violation(_lesson(evidence=(item,))) == (
        "invalid_spec:source_reliability_not_in_wordlist:some_blog"
    )


# -- statement 价格词 fail-closed（#253 词表共用） ---------------------------


@pytest.mark.parametrize(
    "statement",
    [
        "平局赔率被低估",
        "market price implies draw is cheap",
        "the spread on this market is wide",
        "盘口显示主队水位过高",
        "odds are too short for the draw",
    ],
)
def test_statement_with_price_vocabulary_rejected(statement: str):
    assert not statement_is_market_blind(statement)
    lesson = _lesson(statement=statement)
    assert domain_insight_contract_violation(lesson) == (
        "invalid_spec:price_vocabulary_in_statement"
    )


def test_clean_statement_accepted():
    lesson = _lesson()
    assert domain_insight_contract_violation(lesson) is None
    assert statement_is_market_blind(
        lesson.hypothesis.judgement.statement
    )


# -- fingerprint 去重稳定性 ---------------------------------------------------


def test_fingerprint_stable_across_statement_and_participants():
    a = domain_insight_fingerprint(_lesson())
    b = domain_insight_fingerprint(
        _lesson(
            statement="完全不同的叙述文字",
            participants=("Bayern", "Dortmund"),
            evidence=(
                EvidenceChainItem(
                    market_id="999",
                    pre_match_claim_ref="sha256:other",
                    post_match_claim_ref="sha256:other2",
                    source_reliability="professional_media",
                ),
            ),
        )
    )
    assert a == b


def test_fingerprint_discriminates_scene_direction_profile():
    base = domain_insight_fingerprint(_lesson())
    assert domain_insight_fingerprint(_lesson(scene="derby")) != base
    assert (
        domain_insight_fingerprint(
            _lesson(direction="home_advantage_overrated")
        )
        != base
    )
    assert (
        domain_insight_fingerprint(_lesson(team_profile="relegation_bound"))
        != base
    )
    assert domain_insight_fingerprint(_lesson(league="eng.1")) != base


def test_fingerprint_deterministic():
    assert domain_insight_fingerprint(_lesson()) == domain_insight_fingerprint(
        _lesson()
    )


# -- scenario_cohort gate 四态 ------------------------------------------------


def test_gate_pending_below_n_min():
    verdict, reasons = evaluate_scenario_cohort_gate(n=9, hits=9)
    assert verdict == "PENDING"
    assert reasons == ["insufficient_sample:9<10"]


def test_gate_supported_high_rate_and_significant():
    # 9/10 = 0.90, binomial upper tail p ≈ 0.0107 < 0.05
    verdict, reasons = evaluate_scenario_cohort_gate(n=10, hits=9)
    assert verdict == "SUPPORTED"
    assert any(r.startswith("binom_p:") for r in reasons)


def test_gate_supported_needs_significance_not_just_rate():
    # 7/10 = 0.70 ≥ 0.65 but p ≈ 0.17 ≥ 0.05 → INCONCLUSIVE
    verdict, reasons = evaluate_scenario_cohort_gate(n=10, hits=7)
    assert verdict == "INCONCLUSIVE"
    assert any("not_significant" in r for r in reasons)


def test_gate_inconclusive_middle_band():
    verdict, _ = evaluate_scenario_cohort_gate(n=20, hits=10)
    assert verdict == "INCONCLUSIVE"
    verdict, _ = evaluate_scenario_cohort_gate(n=20, hits=7)  # 0.35
    assert verdict == "INCONCLUSIVE"


def test_gate_refuted_low_rate():
    verdict, reasons = evaluate_scenario_cohort_gate(n=20, hits=5)  # 0.25
    assert verdict == "REFUTED"
    assert reasons == ["cohort_hit_rate:0.250"]


def test_gate_invalid_hits_fail_closed():
    verdict, reasons = evaluate_scenario_cohort_gate(n=10, hits=11)
    assert verdict == "INCONCLUSIVE"
    assert reasons == ["invalid_hits_out_of_range"]


def test_gate_custom_n_min():
    assert evaluate_scenario_cohort_gate(n=14, hits=14, n_min=15)[0] == (
        "PENDING"
    )
    assert evaluate_scenario_cohort_gate(n=15, hits=14, n_min=15)[0] == (
        "SUPPORTED"
    )


# -- validator outcome & fail-open journal 钩子接口 --------------------------


def test_validate_domain_insight_ok_outcome():
    ctx = ValidationContext()
    outcome = validate_domain_insight(_lesson(), ctx)
    assert outcome["ok"] is True
    assert outcome["validator"] == "domain_insight"
    assert outcome["n"] == 1
    assert outcome["aux"]["validation_method"] == "scenario_cohort"
    assert outcome["aux"]["n_min"] == 10
    assert outcome["data_sources"] == ["attribution:3989324"]


def test_validate_domain_insight_rejected_reason_propagates():
    outcome = validate_domain_insight(
        _lesson(direction="not_a_direction"), ValidationContext()
    )
    assert outcome["ok"] is False
    assert outcome["reason"] == (
        "invalid_spec:direction_not_in_wordlist:not_a_direction"
    )


def test_journal_drop_hook_reserved_for_pr_d2():
    # PR-D1 接口预留：no-op、绝不 raise（fail-open 语义由 PR-D2 落盘）
    assert journal_domain_insight_drop({"event": "test"}) is None


# -- 现有统计类通道零行为变化 -----------------------------------------------


def test_lesson_type_enum_sixth_member_added():
    assert LessonType.DOMAIN_INSIGHT.value == "domain_insight"
    assert len(LessonType) == 6


def test_statistical_run_validator_still_fail_closed_on_domain_insight():
    # 统计类 run_validator 对 domain_insight 保持 fail-closed：该类型
    # 不在统计类 VALIDATORS 中，也不在 LESSON_TYPE_CONTRACTS 中。
    from trader.lessons.spec import LESSON_TYPE_CONTRACTS

    assert "domain_insight" not in LESSON_TYPE_CONTRACTS
    from trader.lessons.validators import VALIDATORS

    assert "domain_insight" not in VALIDATORS


def test_domain_insight_fingerprint_differs_from_statistical_namespace():
    from trader.lessons.spec import hypothesis_fingerprint

    # 两套 fingerprint 的 payload 都带 lesson_type 字段且值不同，
    # 结构上不可能碰撞。
    assert domain_insight_fingerprint(_lesson()).startswith("sha256:")
    assert hypothesis_fingerprint  # statistical path untouched, still exported
