"""Frozen hypothesis specs for lessons (#215 §1, §2).

A lesson is NOT free-form text: before it can enter validation its
hypothesis is frozen into a structured, executable spec. The
deterministic :func:`hypothesis_fingerprint` (structural fields only —
never an LLM) supports dedup of synonymous lessons.

Five lesson types (each with its own validator, #215 §2):

- ``rate_comparison``     — e.g. league draw rate vs peer leagues
- ``conditional_rate``    — e.g. conditional subpopulation rate vs
                            league baseline
- ``model_calibration``   — forecast bucket calibration error +
                            economics (NOT raw hit rate vs 0.5)
- ``trading_edge``        — bucket ROI / realized edge / P&L
- ``process_invariant``   — deterministic contract checks

Data-source boundary (#215 §10): populations not covered by the
football warehouse (E0/E1/D1/SP1/I1/F1 → eng.1/eng.2/ger.1/esp.1/
ita.1/fra.1) or the strategy ledgers honestly validate to
INCONCLUSIVE with ``reason=source_not_available``.
"""
from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Canonical competition ids present in the football-data warehouse.
WAREHOUSE_LEAGUES: frozenset[str] = frozenset(
    {"eng.1", "eng.2", "ger.1", "esp.1", "ita.1", "fra.1"}
)


class LessonType(StrEnum):
    RATE_COMPARISON = "rate_comparison"
    CONDITIONAL_RATE = "conditional_rate"
    MODEL_CALIBRATION = "model_calibration"
    TRADING_EDGE = "trading_edge"
    PROCESS_INVARIANT = "process_invariant"
    #: #302 域内经验通道（PR-D1 纯库层）：六类，走独立
    #: ``DomainInsightLesson`` 结构（不进统计类 LESSON_TYPE_CONTRACTS
    #: / ``run_validator``，二者对该类型保持 fail-closed 拒绝）。
    DOMAIN_INSIGHT = "domain_insight"


class SupportStatus(StrEnum):
    """#215 §6: support is one orthogonal dimension."""

    RAW = "raw"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"


class FreshnessStatus(StrEnum):
    """#215 §6: freshness is the other orthogonal dimension."""

    FRESH = "fresh"
    STALE = "stale"


class Gate(StrEnum):
    """Three-state validation verdict (#215 §3)."""

    SUPPORTED = "SUPPORTED"
    REFUTED = "REFUTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class Population(BaseModel):
    model_config = ConfigDict(extra="forbid")

    league: str | None = None
    peer_leagues: tuple[str, ...] = ()
    probability_bucket: tuple[float, float] | None = None


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["both_teams_prior_draw_rate_gt"]
    threshold: float = Field(ge=0.0, le=1.0)


class Comparator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["peer_leagues", "constant", "same_league_complement"]
    value: float | None = Field(default=None, ge=0.0, le=1.0)


# P2-1 (convergence review): same_league_complement — the comparator
# for "conditional subset vs the SAME league's non-conditional
# population" hypotheses (e.g. L006). Statistically cleaner than
# subset vs an unconditional baseline that CONTAINS the subset, and
# distinct from peer_leagues ("vs European peers"): statement /
# fingerprint / validator must answer the SAME question.


class Discovery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    #: Everything at/after this cutoff is holdout-territory and MUST
    #: NOT feed discovery-side estimation (#215 §5 anti self-验证).
    cutoff: str
    #: P2-7 (review): time range [start, end) of the OBSERVATION
    #: samples that produced the hypothesis. Validators assert that
    #: the validation window does not intersect it — discovery data
    #: must never self-certify the hypothesis it suggested.
    discovery_window: tuple[str, str] | None = None


class Actionability(BaseModel):
    """Intervention-surface hint for a supported lesson (追加裁定 §2).

    This is a **search-space hint**, never an execution command:

    - ``candidate_parameters`` carries parameter NAMES only — exact
      values are always proposed by the proposal itself and gated by
      the mutation budget, shadow evaluation and promotion gates;
    - ``expected_direction`` may only say ``increase``/``decrease``.

    A supported lesson with empty/absent actionability remains valid
    research/evolution evidence; it simply does not force a proposal.
    """

    model_config = ConfigDict(extra="forbid")

    strategy_keys: tuple[str, ...] = ()
    candidate_parameters: tuple[str, ...] = ()
    expected_direction: dict[str, Literal["increase", "decrease"]] = (
        Field(default_factory=dict)
    )

    @model_validator(mode="after")
    def direction_keys_within_candidates(self) -> Actionability:
        unknown = set(self.expected_direction) - set(self.candidate_parameters)
        if unknown:
            raise ValueError(
                f"expected_direction keys not in candidate_parameters: "
                f"{sorted(unknown)}"
            )
        return self


class HypothesisSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    population: Population
    condition: Condition | None = None
    metric: str
    comparator: Comparator
    direction: Literal["greater", "less"]
    #: Minimum meaningful effect (absolute, e.g. +3pp draw lift).
    min_effect: float = Field(gt=0.0, le=1.0)
    #: Sample floor below which the lesson can never leave INCONCLUSIVE.
    n_min: int = Field(default=30, ge=1)
    #: Re-validation period (#215 §6 freshness / T1 decay).
    revalidate_every_days: int = Field(default=365, ge=1)
    #: Validator-specific extras (e.g. invariant name, economics flag).
    params: dict[str, Any] = Field(default_factory=dict)


class Lesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    statement: str
    lesson_type: LessonType
    hypothesis: HypothesisSpec
    discovery: Discovery
    origin: str = "lessons-learned.md"
    created_at: str
    #: Intervention-surface hint (追加裁定 §2). Optional: lessons that
    #: cannot map onto tunable parameters may omit it.
    actionability: Actionability | None = None
    #: #269 version-chain link, frozen at creation: the lesson this
    #: one supersedes (same population/metric, materially moved
    #: evidence). Audit SSOT is the ``lesson_superseded`` EVENT in
    #: the registry log; this field records the creation-time intent
    #: and must agree with it.
    supersedes: str | None = None
    #: #269: discovery-side observed statistics that motivated the
    #: lesson (e.g. the hindsight calibration snapshot). Advisory
    #: metadata only — NOT part of :func:`hypothesis_fingerprint`
    #: (which stays structural) and NOT projected into research
    #: prompts (the #253 injection whitelist drops it).
    observed_stats: dict[str, Any] | None = None


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def hypothesis_fingerprint(lesson: Lesson) -> str:
    """Deterministic fingerprint over structural fields only (#215 §1).

    ``lesson_type + population + condition + metric + comparator +
    direction + min_effect`` — deliberately excludes narrative
    ``statement`` so structurally identical lessons dedup even when
    worded differently. LLM similarity may only *suggest* duplicates;
    it can never auto-declare synonymy.
    """
    h = lesson.hypothesis
    payload = {
        "lesson_type": lesson.lesson_type.value,
        "population": h.population.model_dump(),
        "condition": h.condition.model_dump() if h.condition else None,
        "metric": h.metric,
        "comparator": h.comparator.model_dump(),
        "direction": h.direction,
        "min_effect": h.min_effect,
        # N-3 (review round 2): params discriminate otherwise-equal
        # hypotheses (e.g. different process_invariant names) so
        # distinct invariants are not misjudged as duplicates.
        "params": h.params,
    }
    return "sha256:" + hashlib.sha256(_canonical(payload).encode()).hexdigest()


def is_warehouse_league(league: str) -> bool:
    """True when the league is inside the football-data coverage set."""
    return league in WAREHOUSE_LEAGUES


# -- #302 domain_insight: 受控词表 + 结构 -----------------------------------

#: #302 §3.2: scene 受控词表（v1 七个，先窄后宽；扩词表须 bump）。
SCENE_WORDLIST: frozenset[str] = frozenset(
    {
        "rotation_heavy_week",
        "unchanged_xi_streak",
        "derby",
        "european_fixture_congestion",
        "relegation_pressure",
        "manager_change",
        "squad_injury_crisis",
    }
)

#: #302 §3.2.1: direction 受控词表（v2 十八个，分五族）。
DIRECTION_FAMILY_OUTCOME = frozenset(
    {
        "draw_risk_underestimated",
        "home_advantage_overrated",
        "away_strength_underestimated",
        "variance_narrower_than_priced",
        "variance_wider_than_priced",
    }
)
DIRECTION_FAMILY_SQUAD = frozenset(
    {
        "rotation_impact_underestimated",
        "key_player_absence_underestimated",
        "key_player_return_overestimated",
        "injury_crisis_depth_mismatch",
    }
)
DIRECTION_FAMILY_TACTICS = frozenset(
    {
        "tactical_mismatch_decisive",
        "set_piece_decisive",
        "pressing_fatigue_second_half",
        "defensive_line_vulnerability",
    }
)
DIRECTION_FAMILY_PLAYER = frozenset(
    {
        "clinical_finishing_gap",
        "goalkeeper_overperformance",
        "penalty_fine_margins",
        "emerging_talent_breakout",
    }
)
DIRECTION_FAMILY_MOTIVATION = frozenset({"motivation_gap_decisive"})

DIRECTION_WORDLIST: frozenset[str] = (
    DIRECTION_FAMILY_OUTCOME
    | DIRECTION_FAMILY_SQUAD
    | DIRECTION_FAMILY_TACTICS
    | DIRECTION_FAMILY_PLAYER
    | DIRECTION_FAMILY_MOTIVATION
)

#: direction 五族映射（gate 验证按 scene+direction 精确匹配；族级
#: 聚合只用于观察长尾 direction 的族级命中趋势，不参与 gate）。
DIRECTION_FAMILY: dict[str, frozenset[str]] = {
    "outcome": DIRECTION_FAMILY_OUTCOME,
    "squad": DIRECTION_FAMILY_SQUAD,
    "tactics": DIRECTION_FAMILY_TACTICS,
    "player": DIRECTION_FAMILY_PLAYER,
    "motivation": DIRECTION_FAMILY_MOTIVATION,
}

#: evidence_chain.source_reliability 受控词表（#302 §4 证据层：
#: official_match_report / professional_media 可单独支撑，
#: match_data 仅旁证）。
EVIDENCE_SOURCE_RELIABILITY_WORDLIST: frozenset[str] = frozenset(
    {"official_match_report", "professional_media", "match_data"}
)

#: #302: league 须在 WAREHOUSE_LEAGUES 或显式扩展域内（默认空，
#: 扩展须显式 bump 此常量，绝不静默放行仓库外联赛）。
#: #551 PR-2 R1（P2-6）：'all' = 统计切片线的全域占位（非联赛
#: 切片的 scenario.league 冻结常量 —— 不是真实联赛；注入侧对
#: 不可映射 league 宽检索，不误收窄）。
DOMAIN_INSIGHT_LEAGUE_EXTENSIONS: frozenset[str] = frozenset(
    {"all"}
)

#: #302 §4: 场景层 cohort 样本下限（统计类 30 → 域内 10，理由：
#: 每条 evidence_chain 保留完整可审计链路，人工抽检可补统计强度）。
DOMAIN_INSIGHT_N_MIN = 10

#: #302 §4 时效层：默认 180 天；team_profile 非空时更短（90 天）。
DOMAIN_INSIGHT_REVALIDATE_EVERY_DAYS = 180
DOMAIN_INSIGHT_PROFILE_REVALIDATE_EVERY_DAYS = 90


class DomainScenario(BaseModel):
    """#302 §3.1 scenario：结构化场景（fingerprint 匹配键）。"""

    model_config = ConfigDict(extra="forbid")

    league: str
    scene: str
    #: 可选画像（如 "unchanged_xi_on_win_streak"）；进 fingerprint。
    team_profile: str | None = None
    #: 仅记录，不作为匹配键（避免过拟合单队）；不进 fingerprint。
    participants: tuple[str, ...] = ()


class DomainJudgement(BaseModel):
    """#302 §3.1 judgement：判断方向 + 自然语言陈述。"""

    model_config = ConfigDict(extra="forbid")

    direction: str
    #: 自由文本，但必须过市场词 fail-closed 校验（见 validators）。
    statement: str
    #: 赛后证据的归因质量分类（如 "fine_margins"）。
    confidence_basis: str


class EvidenceChainItem(BaseModel):
    """#302 §3.1 evidence_chain 单条：单场可审计证据链。"""

    model_config = ConfigDict(extra="forbid")

    market_id: str
    #: 赛前研究 evidence claim 摘要（hash 引用）。
    pre_match_claim_ref: str
    #: 赛后 attribution claim（hash 引用）。
    post_match_claim_ref: str
    source_reliability: str


class DomainInsightValidation(BaseModel):
    """#302 §3.1 validation：scenario_cohort 验证参数（冻结）。"""

    model_config = ConfigDict(extra="forbid")

    method: Literal["scenario_cohort"]
    n_min: int = Field(default=DOMAIN_INSIGHT_N_MIN, ge=1)
    revalidate_every_days: int = Field(
        default=DOMAIN_INSIGHT_REVALIDATE_EVERY_DAYS, ge=1
    )


class DomainInsightHypothesis(BaseModel):
    """#302 §3.1 domain_insight 冻结假设（hypothesis 冻结，同 §1 契约）。"""

    model_config = ConfigDict(extra="forbid")

    scenario: DomainScenario
    judgement: DomainJudgement
    evidence_chain: tuple[EvidenceChainItem, ...] = ()
    validation: DomainInsightValidation = Field(
        default_factory=lambda: DomainInsightValidation(
            method="scenario_cohort"
        )
    )


class DomainInsightLesson(BaseModel):
    """#302 domain_insight lesson 载体：复用 registry 的
    register/fingerprint/supersede/lifecycle 机制所需的顶层字段。
    与统计类 ``Lesson`` 平行（后者假设必须是 ``HypothesisSpec``），
    验证走 ``validate_domain_insight`` + scenario_cohort gate。"""

    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    lesson_type: Literal[LessonType.DOMAIN_INSIGHT] = LessonType.DOMAIN_INSIGHT
    hypothesis: DomainInsightHypothesis
    discovery: Discovery
    origin: str = "hindsight-attribution"
    created_at: str
    supersedes: str | None = None


def domain_insight_fingerprint(lesson: DomainInsightLesson) -> str:
    """#302 §3.1：对 scenario（league+scene+team_profile）+
    judgement.direction 结构字段哈希 — 与统计类
    :func:`hypothesis_fingerprint` 同源机制（结构字段 only，叙述性
    statement / participants / evidence_chain 一律排除），同场景同
    方向自动去重合并（增量 evidence_chain 追加走 #269 supersede 链）。
    """
    h = lesson.hypothesis
    payload = {
        "lesson_type": LessonType.DOMAIN_INSIGHT.value,
        "league": h.scenario.league,
        "scene": h.scenario.scene,
        "team_profile": h.scenario.team_profile,
        "direction": h.judgement.direction,
    }
    return "sha256:" + hashlib.sha256(_canonical(payload).encode()).hexdigest()


#: P2-2 (final review): strict per-LessonType metric/comparator
#: contract. A frozen hypothesis whose (metric, comparator) pair is
#: not listed here does not match its validator's semantics and is
#: ``invalid_spec`` (fail-closed) — validators never silently test
#: something other than what was frozen.
LESSON_TYPE_CONTRACTS: dict[str, dict[str, frozenset[str]]] = {
    "rate_comparison": {
        "metrics": frozenset({"draw_rate"}),
        "comparators": frozenset({"peer_leagues", "constant"}),
    },
    "conditional_rate": {
        "metrics": frozenset({"draw_rate"}),
        "comparators": frozenset(
            {"peer_leagues", "constant", "same_league_complement"}
        ),
    },
    "model_calibration": {
        "metrics": frozenset({"calibration_error"}),
        "comparators": frozenset({"constant"}),
    },
    "trading_edge": {
        "metrics": frozenset({"roi"}),
        "comparators": frozenset({"constant"}),
    },
    "process_invariant": {
        "metrics": frozenset({"pit_provenance"}),
        "comparators": frozenset({"constant"}),
    },
}


def spec_contract_violation(lesson: Lesson) -> str | None:
    """Return a machine-readable contract reason, or None if valid."""
    h = lesson.hypothesis
    contract = LESSON_TYPE_CONTRACTS.get(lesson.lesson_type.value)
    if contract is None:
        return f"invalid_spec:unknown_lesson_type:{lesson.lesson_type.value}"
    if h.metric not in contract["metrics"]:
        return f"invalid_spec:metric_not_allowed_for_type:{h.metric}"
    if h.comparator.type not in contract["comparators"]:
        return f"invalid_spec:comparator_not_allowed_for_type:{h.comparator.type}"
    if lesson.lesson_type.value == "conditional_rate" and h.condition is None:
        return "invalid_spec:conditional_rate_requires_condition"
    if (
        lesson.lesson_type.value == "process_invariant"
        and not isinstance(h.params.get("invariant"), str)
    ):
        return "invalid_spec:process_invariant_requires_invariant_param"
    if h.comparator.type == "constant" and h.comparator.value is None:
        return "invalid_spec:constant_comparator_requires_value"
    return None
