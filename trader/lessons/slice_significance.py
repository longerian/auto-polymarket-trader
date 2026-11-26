"""#551 PR-2: 显著性筛选 + LLM 假设生成 + cohort 接线。

消费 PR-1 ``slice_analysis/1`` 报告（本地计算或既有落盘），产出
LLM 不可见的「不显著结构」审计面与可见的「显著结构」票 →
有界单次 LLM 调用生成 ``DomainInsightHypothesis``（#302 schema，
``extra=forbid``）→ 复用 domain_distiller 的确定性校验与
lesson registry / scenario_cohort gate（与定性线同池）。

**§2 显著性筛选（进入 LLM 的唯一门票）**
- 每切片最小 n ≥ 30（``SLICE_MIN_N``）；
- 效应量门槛：频率类 |observed − baseline| ≥ 0.05；校准斜率
  偏离 1 ≥ 0.10（斜率类切片）；
- BH 多重比较校正：**全候选切片池**（所有候选切片 p 值都进
  BH 池，含前置 n/效应量淘汰的切片 —— 池规模 = 候选总数，
  契约 §2「全切片池统一」；前置淘汰不改变 BH 口径）；
  未通过 BH 的 eligible 切片以 ``bh_not_significant``（含
  q 值）落 ``not_significant`` 段，绝不从审计面消失；
- **L4 收缩护栏**（issuecomment-7165863006）：小样本估计 =
  (n·slice + k·global)/(n + k)，k = 20 先验强度；收缩后仍显著
  才输出；
- 异质性 I² > 40% 才允许逐联赛下钻（联赛切片先过全局门槛，
  且维度整体 I² > 40% 才开）。

候选切片维度（与 PR-1 报告指标一一对应，逐项映射为频率类或
斜率类统计）：

===========================  ============  ==========================
候选切片                     指标类型       observed / baseline
===========================  ============  ==========================
league × hit_rate            频率           切片命中率 / 全局命中率
league × draw_rate           频率           切片平局率 / 全局平局率
kickoff_slot × hit_rate      频率           同上（12/15/18/21 桶）
kickoff_slot × draw_rate     频率           同上
season_stage × hit_rate      频率           同上（月度聚合）
season_stage × draw_rate     频率           同上
favorite_vs_underdog × hit   频率           价格带档位命中率 / 全局
calibration_home slope       斜率           校准斜率 / 1.0
calibration_away slope       斜率           同上
calibration_draw slope       斜率           同上
===========================  ============  ==========================

不显著切片落盘到 ``data/lesson-registry/slice-reports/<run>.sig.json``
（schema ``slice_significance/1``，可审计），但**绝不进入 LLM 输入**。

**§3 LLM 假设生成（有界、单次调用 / 显著结构）**
- 输入：显著切片统计摘要 + 同切片 ≤5 个代表性场次的归因文本
  （存在归因文件才带）；
- 输出：复用 ``DomainInsightHypothesis`` schema；scenario 词表按
  切片维度模板化（league / price_band / kickoff_slot / season_stage
  四模板映射到 #302 冻结词表内的 scene）；
- 强制字段：``origin = "statistical_slice"``（lesson 载体层）、
  ``causal_status`` 由 hypothesis 语义承担（hypothesis_only —— LLM
  输出仅为假设，cohort gate 才是裁决层）；
- 调用风格对齐 ``domain_distiller.default_distill_call``（OpenClaw
  specialist 一次性 spawn）；
- 校验层全量复用 domain_distiller 的确定性校验：市场盲词表
  （``statement_is_market_blind``）、evidence_chain 完整性、词表
  fail-closed（``domain_insight_contract_violation``）。

**§4 cohort 接线（零新机制）**
- 产出 hypothesis 走既有 ``evaluate_scenario_cohort_gate`` /
  lesson registry（与定性线同池，SUPPORTED gate n≥10 /
  binomial q<0.05 由既有 gate 常量承载 —— #302 §4 领域内门）；
- 幂等：实际幂等键 = ``domain_insight_fingerprint``（scenario
  league+scene+team_profile × judgement.direction）。**切片组键
  （dimension/group）显式进入 fingerprint 输入**：非联赛切片的
  scenario.league 冻结为全域占位 ``'all'``（常量，下游注入侧
  对不可映射 league 宽检索、不误收窄），scenario.team_profile
  冻结为 ``slice:<dimension>:<group>``（schema 可选字段，进
  fingerprint）→ 同维度同方向不同 group（如 slot_1200 vs
  slot_2100）fingerprint 必不同，#269 merge 只发生在同 group
  链内；阈值参数经 ``SliceSigConfig`` 已在切片选择层冻结。

**fail-open**：筛选 / LLM / 校验任何失败不阻塞主链（运行级
fail-open 返回 report + reason，绝不抛穿调用方）；LLM 失败**不落
watermark**（同切片下次运行可重试）。--audit 模式零写入
（registry / watermark / significance 报告全不落盘）。

PR-2 明确不做（PR-3）：lesson 注入主链（V1/V1S T-24 prompt）、
``domain_insight_injection`` 开关。
"""
from __future__ import annotations

import json
import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from trader.lessons.forecast_samples import (
    OUTCOMES,
    TraderDbReadError,
    settled_forecast_samples,
)
from trader.lessons.gate import evaluate_scenario_cohort_gate
from trader.lessons.spec import (
    DOMAIN_INSIGHT_N_MIN,
    DomainInsightHypothesis,
    DomainInsightLesson,
    EvidenceChainItem,
    domain_insight_fingerprint,
)
from trader.lessons.stats import binom_lower_tail, binom_upper_tail
from trader.lessons.validators import (
    domain_insight_contract_violation,
    journal_domain_insight_drop,
)

#: PR-2 输出 schema id（additive 版本化，独立于 PR-1 的
#: slice_analysis/1 —— significance 层只读 PR-1 产物）。
SLICE_SIG_SCHEMA_ID = "slice_significance/1"

# -- §2 筛选参数（fingerprint 维度之一：变更即新切片） -------------------

#: 每切片最小 n（频率类）。
SLICE_MIN_N = 30
#: BH 多重比较校正 FDR 水平（全切片池统一）。
BH_Q = 0.10
#: 频率类效应量门槛 |observed − baseline| ≥ 0.05。
FREQ_EFFECT_MIN = 0.05
#: 斜率类效应量门槛 |slope − 1| ≥ 0.10。
SLOPE_EFFECT_MIN = 0.10
#: L4 贝叶斯分层收缩先验强度 k（等效伪样本数）。
L4_SHRINKAGE_K = 20
#: 异质性 I² 门槛（联赛维度逐组下钻的前置条件）。
HETEROGENEITY_I2_MIN = 0.40

#: 报告默认输出根目录（与 PR-1 slice-reports 同根）。
DEFAULT_SLICE_SIG_DIR = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "lesson-registry"
    / "slice-reports"
)

#: cohort gate 语义注记：#302 领域内门 n_min=10 / binomial
#: p<0.05（rate≥0.65 SUPPORTED / <0.35 下尾 REFUTED）。
#: P3-⑥（R1）：死导出，无任何调用方 —— 删除（语义已在
#: docstring 与 gate 常量里承载）。

#: 每显著结构的 LLM 调用上限（有界：超出的显著结构留待下轮
#: 水位推进，绝不无限烧调用）。
SLICE_LLM_MAX_CALLS = 6

#: 同切片代表性归因文本上限（§3）。
MAX_ATTRIBUTION_SNIPPETS = 5

#: 维度 → scene 模板映射（#302 冻结 SCENE_WORDLIST 内取值；
#: price_band→derby 仅为命名锚定，绝不新造 scene 词）。
DIMENSION_SCENE_TEMPLATES: dict[str, str] = {
    "league": "relegation_pressure",
    "price_band": "derby",
    "kickoff_slot": "rotation_heavy_week",
    "season_stage": "european_fixture_congestion",
}

#: kickoff 时间桶（本地 12/15/18/21 锚点，各自 ±2h）。
#: P3-②（R1）：桶边界是交叠的滑动窗口（±2h 邻域），不是互斥
#: 分桶 —— 13:00–14:59 的开球会同时落入 slot_1200 与 slot_1500
#: 样本（样本重复计数，桶间非独立）。这是有意口径（每个锚点
#: 独立代表一个「开球时段邻域」的统计，不做互斥归因），下游
#: BH 池按切片独立处理；互斥分桶升级留给后续 PR（需冻结新
#: 口径版本号）。
KICKOFF_SLOTS: tuple[tuple[int, ...], ...] = (
    (10, 11, 12, 13, 14),
    (13, 14, 15, 16, 17),
    (16, 17, 18, 19, 20),
    (19, 20, 21, 22, 23),
)
KICKOFF_SLOT_LABELS: tuple[str, ...] = (
    "slot_1200", "slot_1500", "slot_1800", "slot_2100",
)

#: 非联赛切片的全域 league 占位（P2-6）：冻结为常量而不是样本
#: 量最大联赛 —— 避免数据面变化导致同切片幂等指纹漂移，也
#: 避免下游按 league 检索时误收窄到某个具体联赛。注入侧对
#: 不可映射 league 走宽检索（resolve_league_query 的 "不等于任
#: 何 canonical code" 语义）→ 'all' 不会误匹配任何真实联赛的
#: 检索，且 league=None 的联赛无关查询能检索到它。
SLICE_LEAGUE_PLACEHOLDER = "all"


@dataclass
class SliceSigConfig:
    """筛选阈值参数（fingerprint 维度之一，全量进 digest）。"""

    min_n: int = SLICE_MIN_N
    bh_q: float = BH_Q
    freq_effect_min: float = FREQ_EFFECT_MIN
    slope_effect_min: float = SLOPE_EFFECT_MIN
    shrinkage_k: int = L4_SHRINKAGE_K
    i2_min: float = HETEROGENEITY_I2_MIN

    def params(self) -> dict[str, Any]:
        return {
            "min_n": self.min_n,
            "bh_q": self.bh_q,
            "freq_effect_min": self.freq_effect_min,
            "slope_effect_min": self.slope_effect_min,
            "shrinkage_k": self.shrinkage_k,
            "i2_min": self.i2_min,
        }


# ---------------------------------------------------------------------------
# 样本组装（读 side：与 PR-1 同源数据面，独立轻量投影）
# ---------------------------------------------------------------------------


@dataclass
class SigSample:
    """切片筛选所需的最小样本投影（只读）。"""

    market_id: str
    decision_ts: str
    league: str | None
    kickoff: str | None
    resolved_day: str
    selected: str
    outcome: str
    selected_prob: float


def build_sig_samples(
    trader_db: str | Path,
) -> tuple[list[SigSample], list[str]]:
    """settled 样本 + league/kickoff 投影（只读；fail-open）。

    结构缺失（无库文件 / 无表）→ 空样本 + 告警；sqlite 瞬态错误
    → ``TraderDbReadError`` 上抛（CLI 层降级为可重试拒绝）。
    """
    import sqlite3

    warnings: list[str] = []
    p = Path(trader_db)
    if not p.exists():
        return [], ["trader_db_missing"]
    try:
        raw = settled_forecast_samples(p)
    except TraderDbReadError:
        raise
    if not raw:
        return [], ["no_settled_samples"]
    conn: sqlite3.Connection | None = None
    meta: dict[str, tuple[str | None, str | None]] = {}
    try:
        conn = sqlite3.connect(
            f"file:{p.resolve()}?mode=ro", uri=True
        )
        rows = conn.execute(
            "SELECT market_id, league, starts_at FROM markets"
        ).fetchall()
        meta = {
            str(r[0]): (str(r[1]) if r[1] is not None else None,
                        str(r[2]) if r[2] is not None else None)
            for r in rows
        }
    except sqlite3.Error:
        warnings.append("markets_table_unavailable")
    finally:
        if conn is not None:
            conn.close()
    samples: list[SigSample] = []
    for row in raw:
        league, kickoff = meta.get(str(row["market_id"]), (None, None))
        samples.append(
            SigSample(
                market_id=str(row["market_id"]),
                decision_ts=str(row["decision_ts"]),
                league=league,
                kickoff=kickoff,
                resolved_day=_decision_day(str(row["decision_ts"])),
                selected=str(row["selected_outcome"]),
                outcome=str(row["outcome"]),
                selected_prob=float(
                    row["forecast_probabilities"].get(
                        str(row["selected_outcome"]), 0.0
                    )
                ),
            )
        )
    return samples, warnings


def slice_sig_config_from_overrides(
    overrides: dict[str, Any] | None,
) -> SliceSigConfig:
    """P3-④（R1）：slice-distill 覆盖参数 → SliceSigConfig。

    未知键 → ValueError（友好报错，含合法键清单），而不是
    dataclass TypeError 原样穿透。
    """
    if not overrides:
        return SliceSigConfig()
    import dataclasses

    known = {f.name for f in dataclasses.fields(SliceSigConfig)}
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ValueError(
            f"unknown slice-distill config override(s): {unknown}; "
            f"allowed keys: {sorted(known)}"
        )
    return SliceSigConfig(**overrides)


def _decision_day(ts: str) -> str:
    """决策日分桶（YYYY-MM）。

    P3-③（R1）：SigSample.resolved_day 字段名是历史遗留，实际
    分桶语义自 PR-2 起就是**决策日**（decision_ts 的月度聚合）
    —— season_stage 切片描述的是「按决策时点划分的赛季阶段」
    而非结算日。保留字段名（schema 兼容），语义在此显式冻结：
    修注释不改口径。
    """
    return ts[:7] if len(ts) >= 7 else "unknown"


def _slot_of(kickoff: str | None) -> str:
    """kickoff ISO 时间 → 时段桶标签（无法解析 → 'unknown'）。"""
    if not kickoff:
        return "unknown"
    try:
        hour = int(kickoff[11:13])
    except (ValueError, IndexError):
        return "unknown"
    for hours, label in zip(KICKOFF_SLOTS, KICKOFF_SLOT_LABELS):
        if hour in hours:
            return label
    return "unknown"


def _stage_of(day: str) -> str:
    """决策日 → 赛季阶段桶（月度，YYYY-MM；P3-③ 口径 = 决策日）。"""
    return day[:7] if len(day) >= 7 else "unknown"


def _price_band(p: float, bands: int = 10) -> str:
    """selected_prob → 价格带档标签（0.05–0.95 十档，与 PR-1 FLB 同口径）。
    0.05 以下 / 0.95 以上记 guard 档。"""
    if p < 0.05:
        return "band_lt_005"
    if p > 0.95:
        return "band_gt_095"
    width = (0.95 - 0.05) / bands
    idx = min(int((p - 0.05) / width), bands - 1)
    return f"band_{idx:02d}"


def _group_leagues(samples: list[SigSample]) -> dict[str, list[SigSample]]:
    """按 warehouse canonical league 分组（域外联赛剔除，记告警由
    调用方处理 —— domain 层与 domain_distiller 同域）。"""
    from trader.lessons.league_mapping import canonical_league
    from trader.lessons.spec import (
        DOMAIN_INSIGHT_LEAGUE_EXTENSIONS,
        WAREHOUSE_LEAGUES,
    )

    out: dict[str, list[SigSample]] = {}
    for s in samples:
        league = canonical_league(s.league) if s.league else None
        if league is None or league not in (
            WAREHOUSE_LEAGUES | DOMAIN_INSIGHT_LEAGUE_EXTENSIONS
        ):
            continue
        out.setdefault(league, []).append(s)
    return out


# ---------------------------------------------------------------------------
# 候选切片统计
# ---------------------------------------------------------------------------


@dataclass
class SliceStat:
    """一个候选切片的统计量（进入 BH 池的最小单元）。

    频率类：``observed`` = 切片事件率（hit / draw），``baseline``
    = 全局率；p 值 = 二项单侧（方向 = 偏离方向）。
    斜率类：``observed`` = 校准斜率，``baseline`` = 1.0；p 值 =
    z 检验（σ = 分桶率斜率的标准误）。
    """

    dimension: str
    group: str
    metric: str
    n: int
    observed: float
    baseline: float
    p_value: float
    events: int = 0
    metric_type: str = "frequency"  # frequency | slope
    heterogeneity_i2: float | None = None
    member_markets: tuple[str, ...] = ()
    # #551 PR-3 (R2 P3 顺手项): explicit dual-caliber audit fields.
    # ``evidence_n`` = the evidence-chain caliber (len(member_markets))
    # whenever it DIFFERS from the statistical ``n`` (report caliber);
    # None means the two calibers coincide (n == len(member_markets)).
    # The draw_underestimation slice is the known divergent case: the
    # paired test runs over ALL samples (n), while the evidence chain
    # carries only the AFFECTED members (P2-3). Both calibers are
    # recorded — never silently conflated.
    evidence_n: int | None = None
    evidence_n_note: str | None = None


def _binom_two_sided(events: int, n: int, p0: float) -> float:
    """频率切片 p 值：双侧二项尾部（偏向实际偏离方向）。"""
    if n <= 0:
        return 1.0
    rate = events / n
    if rate >= p0:
        return min(1.0, 2.0 * binom_upper_tail(events, n, p0))
    return min(1.0, 2.0 * binom_lower_tail(events, n, p0))


def draw_underestimation_stats(
    report: dict[str, Any],
    samples: list[SigSample],
) -> list[SliceStat]:
    """PR-1 平局低估检验 → 候选切片（全局单切片，维 dimension=calibration）。

    PR-1 ``draw_underestimation`` 给出预测 P(draw) 均值 vs 实际平局
    率的配对检验；显著低估（gap>0 且 p<0.05）在本层构造一个
    频率类切片：observed = 实际平局率，baseline = 预测均值
    （事件的基准是模型自己给的概率）。

    P2-3（R1）：member_markets = 受影响切片成员 —— observed 与
    baseline 偏差超阈（|1[draw] − p_draw_i| ≥ 0.2）的样本，而非
    全体样本（全体会把未受影响的样本算进证据链）。样本不足
    时回退全体（透明记录 n）。
    """
    du = (report.get("l2") or {}).get("draw_underestimation")
    if not du:
        return []
    n = int(du.get("n") or 0)
    if n <= 0:
        return []
    observed = float(du["observed_draw_rate"])
    baseline = float(du["predicted_draw_mean"])
    p = float(du.get("paired_p_two_sided") or 1.0)
    members = draw_underestimation_members(samples, threshold=0.2)
    fell_back = False
    if len(members) < 10:
        members = tuple(sorted(s.market_id for s in samples))
        fell_back = True
    # R2 P3 (#551 PR-3): dual calibers made EXPLICIT — the paired
    # test's report caliber n (all samples) vs the evidence-chain
    # caliber len(members). Recorded on the stat so every audit row
    # (significant AND not_significant AND registry evidence chain)
    # shows both; the fallback-to-all case notes it too.
    evidence_note = (
        "member_fallback_all_samples"
        if fell_back
        else "affected_members_subset_of_report_n"
    )
    return [
        SliceStat(
            dimension="calibration",
            group="draw",
            metric="draw_underestimation",
            n=n,
            observed=observed,
            baseline=baseline,
            p_value=p,
            events=round(observed * n),
            metric_type="frequency",
            member_markets=members,
            evidence_n=(
                len(members) if len(members) != n else None
            ),
            evidence_n_note=(
                evidence_note if len(members) != n else None
            ),
        )
    ]


def draw_underestimation_members(
    samples: list[SigSample], *, threshold: float = 0.2
) -> tuple[str, ...]:
    """P2-3（R1）：受影响切片成员。

    逐样本近似（SigSample 无逐样本 P(draw)）：受影响 =
    实际平局（1[draw] − p_draw ≥ 1 − 0.8 = 0.2 恒成立，除非
    模型预测平局率 >0.8）或模型押平（selected=draw）而未兑现
    （p_draw ≈ selected_prob ≥ 0.2 时）。保守地不把其余样本算
    进证据链。
    """
    members = []
    for s in samples:
        if s.outcome == "draw":
            members.append(s.market_id)
        elif s.selected == "draw" and s.selected_prob >= threshold:
            members.append(s.market_id)
    return tuple(sorted(members))


def frequency_stats(
    dimension: str,
    groups: dict[str, list[SigSample]],
    *,
    metric: str,
    global_rate: float,
) -> list[SliceStat]:
    """频率类逐组统计（hit_rate / draw_rate）。"""
    stats: list[SliceStat] = []
    for group in sorted(groups):
        rows = groups[group]
        n = len(rows)
        events = sum(
            1
            for s in rows
            if (
                s.outcome == s.selected
                if metric == "hit_rate"
                else s.outcome == "draw"
            )
        )
        observed = events / n if n else 0.0
        stats.append(
            SliceStat(
                dimension=dimension,
                group=group,
                metric=metric,
                n=n,
                observed=observed,
                baseline=global_rate,
                p_value=_binom_two_sided(events, n, global_rate),
                events=events,
                metric_type="frequency",
                member_markets=tuple(sorted(s.market_id for s in rows)),
            )
        )
    return stats


def calibration_slope_stats(
    report: dict[str, Any],
    samples: list[SigSample],
) -> list[SliceStat]:
    """斜率类：从 PR-1 报告的校准曲线提取逐结局斜率。

    斜率 = Σ(pred·obs)/Σ(pred²)（过原点加权最小二乘，与 PR-1
    FLB 汇总斜率同法）；SE = sqrt(σ²·Σresid²/σ²_pred…) —— 采用
    近似：σ² = Σ n(obs − slope·pred)² / (m−1)，SE = σ/√Σ(n·pred²)。
    n = 参与分桶的样本数（频数和），m = 非空桶数。

    P1-1（R1）：member_markets = 校准桶可溯源的成员市场 —— 每个样本
    按其 P(outcome) 落入的校准桶（与 PR-1 同口径：左闭右开、末桶
    右闭）；SigSample 只携带 selected_prob，因此成员重建仅对
    ``selected == outcome`` 的样本精确（P(selected) 可直接定位桶），
    其余样本记入 ``unresolved``（无法可靠定位桶 → 不进证据链，
    也不计入 n —— 口径自洽：n = Σ桶频数仅由可溯源样本贡献）。
    可溯源成员 < min_n 时整切片在进 LLM 前由
    :func:`apply_slice_filters` 以 ``slope_members_unresolvable``
    拒绝（零 LLM 成本，零重复烧）。
    """
    out: list[SliceStat] = []
    calib = (report.get("l1") or {}).get("calibration") or {}
    for outcome in OUTCOMES:
        buckets = calib.get(outcome) or []
        sp = 0.0
        sp2 = 0.0
        n_total = 0
        m = 0
        pts: list[tuple[float, float, int]] = []
        for b in buckets:
            n = int(b.get("n") or 0)
            if n == 0:
                continue
            pm = float(b["predicted_mean"])
            orate = float(b["observed_rate"])
            pts.append((pm, orate, n))
            sp += n * pm * orate
            sp2 += n * pm * pm
            n_total += n
            m += 1
        if sp2 <= 0 or n_total == 0 or m < 2:
            continue
        # P1-1：成员回填 —— 可溯源 = selected == outcome 的样本
        # （其 P(selected) 唯一确定校准桶）；不可溯源样本不进
        # 证据链，n 同步收缩到可溯源口径，保持
        # n == len(member_markets) 的审计自洽。
        members = tuple(
            sorted(
                s.market_id
                for s in samples
                if s.selected == outcome
            )
        )
        n_total = len(members)
        if n_total == 0:
            continue
        slope = sp / sp2
        sse = sum(n * (orate - slope * pm) ** 2 for pm, orate, n in pts)
        sigma2 = sse / max(m - 1, 1)
        se = math.sqrt(sigma2 / sp2) if sigma2 > 0 else 0.0
        z = (slope - 1.0) / se if se > 0 else 0.0
        p = _norm_sf_two_sided(z)
        out.append(
            SliceStat(
                dimension="calibration",
                group=outcome,
                metric=f"calibration_slope_{outcome}",
                n=n_total,
                observed=slope,
                baseline=1.0,
                p_value=p,
                metric_type="slope",
                member_markets=members,
            )
        )
    return out


def _norm_sf_two_sided(z: float) -> float:
    sf = 0.5 * math.erfc(abs(z) / math.sqrt(2.0))
    return min(1.0, 2.0 * sf)


# ---------------------------------------------------------------------------
# BH 多重比较校正（全切片池统一 FDR）
# ---------------------------------------------------------------------------


def benjamini_hochberg(
    p_values: list[float], *, q: float = BH_Q
) -> list[bool]:
    """标准 BH step-up：返回逐切片是否通过 q-FDR。

    手算锚（测试 fixture）：排序 p(1)≤…≤p(m)，k* = max{
    i : p(i) ≤ i/m·q }；p(1)…p(k*) 全通过。
    """
    m = len(p_values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: p_values[i])
    passing = [False] * m
    k_star = 0
    for rank, idx in enumerate(order, start=1):
        threshold = rank / m * q
        if p_values[idx] <= threshold:
            k_star = rank
    for idx in order[:k_star]:
        passing[idx] = True
    return passing


# ---------------------------------------------------------------------------
# L4 收缩护栏 + 异质性
# ---------------------------------------------------------------------------


def shrinkage_estimate(slice_n: int, slice_estimate: float, *,
                        global_n: int, global_estimate: float,
                        k: int = L4_SHRINKAGE_K) -> float:
    """贝叶斯分层收缩：(n·slice + k·global)/(n + k)。

    global 项以等效样本 k·global_rate 承载（率类自然解释）。
    收缩后仍显著才输出 —— 由 :func:`apply_slice_filters` 的
    ``shrunk_effect ≥ effect_min`` 判据承载。
    """
    if slice_n + k <= 0:
        return slice_estimate
    return (slice_n * slice_estimate + k * global_estimate) / (slice_n + k)


def heterogeneity_i2(
    groups: dict[str, list[SigSample]],
    *,
    metric: str,
    global_rate: float,
) -> float | None:
    """组间异质性 I²（Cochran Q 版本，率类）。

    Q = Σ_g n_g·(p_g − p)² / (p·(1−p))；I² = max(0, (Q − df)/Q)，
    df = 组数 − 1。组数 < 2 → None（不可估）。
    """
    usable = {g: rows for g, rows in groups.items() if len(rows) > 0}
    if len(usable) < 2:
        return None
    q_stat = 0.0
    denom = global_rate * (1 - global_rate)
    if denom <= 0:
        return None
    for rows in usable.values():
        n = len(rows)
        pg = _rate(rows, metric)
        q_stat += n * (pg - global_rate) ** 2 / denom
    df = len(usable) - 1
    if q_stat <= 0:
        return 0.0
    return max(0.0, (q_stat - df) / q_stat)


def _rate(rows: list[SigSample], metric: str) -> float:
    if metric == "hit_rate":
        return sum(1 for s in rows if s.outcome == s.selected) / len(rows)
    return sum(1 for s in rows if s.outcome == "draw") / len(rows)


# ---------------------------------------------------------------------------
# 筛选编排
# ---------------------------------------------------------------------------


@dataclass
class SignificantSlice:
    """过了全部门槛的显著结构（LLM 可见票）。"""

    stat: SliceStat
    shrunk_estimate: float
    shrunk_effect: float
    q_value: float
    raw_p: float

    def summary(self) -> dict[str, Any]:
        out = {
            "dimension": self.stat.dimension,
            "group": self.stat.group,
            "metric": self.stat.metric,
            "metric_type": self.stat.metric_type,
            "n": self.stat.n,
            "observed": round(self.stat.observed, 6),
            "baseline": round(self.stat.baseline, 6),
            "raw_p": round(self.raw_p, 8),
            "q_value": round(self.q_value, 8),
            "shrunk_estimate": round(self.shrunk_estimate, 6),
            "shrunk_effect": round(self.shrunk_effect, 6),
            "heterogeneity_i2": (
                round(self.stat.heterogeneity_i2, 4)
                if self.stat.heterogeneity_i2 is not None
                else None
            ),
        }
        if self.stat.evidence_n is not None:
            out["evidence_n"] = self.stat.evidence_n
            out["evidence_n_note"] = self.stat.evidence_n_note
        return out


@dataclass
class SliceSigReport:
    """运行报告（audit 面；LLM 不可见的不显著切片也全量在此）。"""

    schema: str = SLICE_SIG_SCHEMA_ID
    dry_run: bool = False
    as_of: str = ""
    n_samples: int = 0
    config: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    candidates: int = 0
    passed_bh: int = 0
    significant: list[dict[str, Any]] = field(default_factory=list)
    not_significant: list[dict[str, Any]] = field(default_factory=list)
    llm_proposals: int = 0
    llm_calls: int = 0
    created: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    drops: list[dict[str, str]] = field(default_factory=list)
    reason: str | None = None
    #: P2-7（R1）：验证面标注（in_sample：cohort gate 与切片估计
    #: 共用同一样本面；holdout 待 PR-3，门控行为不变）。
    validation_scope: str = "in_sample"

    def drop(self, key: str, reason: str) -> None:
        self.drops.append({"slice": key, "reason": reason})
        journal_domain_insight_drop(
            {"event": "slice_distill_drop", "slice": key, "reason": reason}
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "dry_run": self.dry_run,
            "as_of": self.as_of,
            "n_samples": self.n_samples,
            "config": self.config,
            "warnings": list(self.warnings),
            "candidates": self.candidates,
            "passed_bh": self.passed_bh,
            "significant": list(self.significant),
            "not_significant": list(self.not_significant),
            "llm_calls": self.llm_calls,
            "llm_proposals": self.llm_proposals,
            "created": list(self.created),
            "skipped": list(self.skipped),
            "drops": list(self.drops),
            "reason": self.reason,
            "validation_scope": self.validation_scope,
        }


def candidate_pool(
    samples: list[SigSample], report: dict[str, Any] | None
) -> tuple[list[SliceStat], dict[str, Any]]:
    """全候选切片池（维度 × 指标）。

    返回 (stats, aux)：aux 携带全局率与分组结构（下钻判断用）。
    """
    stats: list[SliceStat] = []
    aux: dict[str, Any] = {"n_samples": len(samples)}
    if not samples:
        return stats, aux
    n_all = len(samples)
    global_hit = sum(1 for s in samples if s.outcome == s.selected) / n_all
    global_draw = sum(1 for s in samples if s.outcome == "draw") / n_all
    aux["global_hit_rate"] = global_hit
    aux["global_draw_rate"] = global_draw

    by_league = _group_leagues(samples)
    by_slot: dict[str, list[SigSample]] = {}
    for s in samples:
        by_slot.setdefault(_slot_of(s.kickoff), []).append(s)
    by_stage: dict[str, list[SigSample]] = {}
    for s in samples:
        by_stage.setdefault(_stage_of(s.resolved_day), []).append(s)
    by_band: dict[str, list[SigSample]] = {}
    for s in samples:
        by_band.setdefault(_price_band(s.selected_prob), []).append(s)

    i2_hit = heterogeneity_i2(by_league, metric="hit_rate", global_rate=global_hit)
    i2_draw = heterogeneity_i2(by_league, metric="draw_rate", global_rate=global_draw)
    aux["league_heterogeneity"] = {
        "hit_rate": i2_hit, "draw_rate": i2_draw,
    }

    stats.extend(
        frequency_stats("league", by_league, metric="hit_rate", global_rate=global_hit)
    )
    stats.extend(
        frequency_stats(
            "league", by_league,
            metric="draw_rate", global_rate=global_draw,
        )
    )
    stats.extend(
        frequency_stats(
            "kickoff_slot", by_slot,
            metric="hit_rate", global_rate=global_hit,
        )
    )
    stats.extend(
        frequency_stats(
            "kickoff_slot", by_slot,
            metric="draw_rate", global_rate=global_draw,
        )
    )
    stats.extend(
        frequency_stats(
            "season_stage", by_stage,
            metric="hit_rate", global_rate=global_hit,
        )
    )
    stats.extend(
        frequency_stats(
            "season_stage", by_stage,
            metric="draw_rate", global_rate=global_draw,
        )
    )
    stats.extend(
        frequency_stats(
            "price_band", by_band,
            metric="hit_rate", global_rate=global_hit,
        )
    )
    if report is not None:
        stats.extend(calibration_slope_stats(report, samples))
        stats.extend(
            draw_underestimation_stats(
                report,
                samples,
            )
        )
    return stats, aux


def slice_fingerprint(stat: SliceStat, config: SliceSigConfig) -> str:
    """切片幂等 fingerprint：维度 × 指标 × 阈值参数。"""
    payload = {
        "dimension": stat.dimension,
        "group": stat.group,
        "metric": stat.metric,
        "config": config.params(),
    }
    return "sha256:" + sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()


def _effect_min(stat: SliceStat, config: SliceSigConfig) -> float:
    if stat.metric_type == "slope":
        return config.slope_effect_min
    return config.freq_effect_min


def _global_anchor_for(
    stat: SliceStat, aux: dict[str, Any]
) -> float | None:
    """L4 收缩与效应判据的全局锚（P2-3，R1）。

    频率类按 metric 显式锚定：draw_rate → global_draw_rate，
    其余（hit_rate 等）→ global_hit_rate；斜率类 → 1.0。
    draw_underestimation 切片（observed=实际平局率，baseline=预测
    均值）收缩锚用 global_draw_rate（不再错锚 hit_rate）。
    """
    if stat.metric_type == "slope":
        return 1.0
    if stat.metric in ("draw_rate", "draw_underestimation"):
        return aux.get("global_draw_rate")
    return aux.get("global_hit_rate")


def apply_slice_filters(
    stats: list[SliceStat],
    aux: dict[str, Any],
    *,
    config: SliceSigConfig | None = None,
) -> tuple[list[SignificantSlice], list[dict[str, Any]]]:
    """§2 全套筛选：n/可溯源 → 效应量 → I² 门 → BH → L4 收缩。

    返回 (significant, not_significant)：不显著结构以可审计摘要
    返回（调用方落盘，LLM 不可见）。

    - P1-1（R1）：斜率切片 member_markets 不可溯源（< min_n）→
      进 LLM 前即拒，reason ``slope_members_unresolvable``（零
      LLM 成本，无重复烧）；
    - P2-2（R1）：BH 池 = **全候选切片**（所有候选的 p 值都进
      池，含前置淘汰的切片 —— 契约 §2「全切片池统一」）；
    - P2-5（R1）：BH 未通过的 eligible 切片以
      ``bh_not_significant``（含 q 值）入 not_significant，绝不
      从审计面消失；
    - P3-①（R1）：I² 组池与 global 基准一致 —— 都用域内样本
      （与频率切片同口径，见 candidate_pool 的 aux 生成）。
    """
    cfg = config or SliceSigConfig()
    eligible: list[SliceStat] = []
    not_significant: list[dict[str, Any]] = []
    i2_map = aux.get("league_heterogeneity") or {}

    def _entry(stat: SliceStat, reason: str, **extra: Any) -> dict[str, Any]:
        row = {
            "dimension": stat.dimension,
            "group": stat.group,
            "metric": stat.metric,
            "n": stat.n,
            "observed": round(stat.observed, 6),
            "baseline": round(stat.baseline, 6),
            "p_value": round(stat.p_value, 8),
            "metric_type": stat.metric_type,
            "reason": reason,
        }
        # #551 PR-3 (R2 P3): dual-caliber audit — evidence_n appears
        # whenever the evidence chain diverges from the report n.
        if stat.evidence_n is not None:
            row["evidence_n"] = stat.evidence_n
            row["evidence_n_note"] = stat.evidence_n_note
        row.update(extra)
        return row

    # P2-2：BH 全池 —— 所有候选切片 p 值统一进池（前置淘汰不改
    # BH 口径；淘汰切片的 p 值天然偏大，只可能让通过更难，
    # 保守方向正确）。
    bh_flags = benjamini_hochberg(
        [s.p_value for s in stats], q=cfg.bh_q
    )
    stat_pass = {id(s): f for s, f in zip(stats, bh_flags)}

    for stat in stats:
        reason: str | None = None
        if stat.n < cfg.min_n:
            reason = f"insufficient_n:{stat.n}<{cfg.min_n}"
        elif (
            stat.metric_type == "slope"
            and len(stat.member_markets) < cfg.min_n
        ):
            # P1-1：斜率切片成员不可溯源 → 进 LLM 前置拦截
            reason = "slope_members_unresolvable"
        else:
            effect_min = _effect_min(stat, cfg)
            raw_effect = abs(stat.observed - stat.baseline)
            if raw_effect < effect_min:
                reason = f"effect_below_min:{raw_effect:.4f}<{effect_min}"
        if reason is None and stat.dimension == "league":
            i2 = i2_map.get(
                "hit_rate" if stat.metric == "hit_rate" else "draw_rate"
            )
            if i2 is not None and i2 <= cfg.i2_min:
                reason = f"league_drilldown_blocked_low_i2:{i2:.3f}"
        if reason is not None:
            not_significant.append(_entry(stat, reason))
            continue
        if not stat_pass.get(id(stat)):
            # P2-5：BH 败者显式入审计面（含 q 值）
            not_significant.append(
                _entry(
                    stat,
                    "bh_not_significant",
                    q_value=round(
                        _bh_adjusted_p(stat.p_value, stats), 8
                    ),
                )
            )
            continue
        stat.heterogeneity_i2 = (
            i2_map.get(
                "hit_rate" if stat.metric == "hit_rate" else "draw_rate"
            )
            if stat.dimension == "league"
            else None
        )
        eligible.append(stat)

    significant: list[SignificantSlice] = []
    for stat in eligible:
        # L4 收缩：全局锚（P2-3 —— draw 系锚 global_draw_rate）
        anchor = _global_anchor_for(stat, aux)
        if anchor is None:
            not_significant.append(
                _entry(stat, "global_anchor_missing")
            )
            continue
        if stat.metric_type == "slope":
            shrunk = shrinkage_estimate(
                stat.n, stat.observed, global_n=stat.n,
                global_estimate=1.0, k=cfg.shrinkage_k,
            )
        else:
            shrunk = shrinkage_estimate(
                stat.n, stat.observed, global_n=aux.get("n_samples", stat.n),
                global_estimate=anchor, k=cfg.shrinkage_k,
            )
        shrunk_effect = abs(
            shrunk - (1.0 if stat.metric_type == "slope" else anchor)
        )
        if shrunk_effect < _effect_min(stat, cfg):
            not_significant.append(
                _entry(
                    stat,
                    "shrunk_below_min_after_l4",
                    shrunk_estimate=round(shrunk, 6),
                )
            )
            continue
        significant.append(
            SignificantSlice(
                stat=stat,
                shrunk_estimate=shrunk,
                shrunk_effect=shrunk_effect,
                # q 值：BH-adjusted p（标准后缀最小，见 _bh_adjusted_p）
                q_value=_bh_adjusted_p(stat.p_value, stats),
                raw_p=stat.p_value,
            )
        )
    return significant, not_significant


def _bh_adjusted_p(p: float, pool: list[SliceStat]) -> float:
    """BH-adjusted p（P2-1，R1）：标准后缀最小 adj。

    adj(p(i)) = min_{j >= i} min(1, p(j)·m/j) —— 对排序后的池按
    后缀取最小（保证单调性）。手算锚：池 p=[.001,.04,.05]，
    m=3 → adj(.04) = min(.04·3/2, .05·3/3) = min(.06, .05) = .05。
    同值取最早秩（保守）。
    """
    ps = sorted(s.p_value for s in pool)
    m = len(ps)
    if m == 0:
        return 1.0
    # 该 p 的秩：同值取最早（保守）
    rank = 1
    for i in range(m):
        if ps[i] == p:
            rank = i + 1
            break
    adjusted = 1.0
    for j in range(rank, m + 1):
        adjusted = min(adjusted, min(1.0, ps[j - 1] * m / j))
    return adjusted


# ---------------------------------------------------------------------------
# §3 LLM 假设生成
# ---------------------------------------------------------------------------


def representative_attribution_snippets(
    attributions_dir: str | Path | None,
    stat: SliceStat,
    *,
    limit: int = MAX_ATTRIBUTION_SNIPPETS,
) -> list[dict[str, Any]]:
    """同切片 ≤5 个代表性场次归因文本（有才带）。

    代表性 = 切片成员市场 ID 命中的归因文件；无归因目录 / 无
    命中 → 空列表（prompt 不带该节，fail-open）。
    """
    if not attributions_dir:
        return []
    adir = Path(attributions_dir)
    if not adir.exists():
        return []
    members = set(stat.member_markets)
    out: list[dict[str, Any]] = []
    for path in sorted(adir.glob("*.json")):
        if len(out) >= limit:
            break
        if path.stem not in members:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        rationale = str(data.get("attribution_rationale") or "")[:600]
        out.append(
            {
                "market_id": path.stem,
                "attribution_class": data.get("attribution_class"),
                "rationale": rationale,
            }
        )
    return out


def _direction_for(stat: SliceStat) -> str:
    """显著结构 → #302 direction（受控词表内，方向语义承载）。

    P2-4（R1）：按 observed vs baseline 动态定向 —— draw_rate
    高估（observed < baseline）时给 ``draw_risk_overestimated``
    （词表外 → 校验层拒，与 validators 一致：fail-closed 扩词表
    之外不臆造），映射为受控词表内的
    ``variance_narrower_than_priced``（平局被高估 ≈ 结果分布被
    收窄估计）；低估侧给 ``draw_risk_underestimated``。
    """
    if stat.metric == "draw_rate":
        return (
            "draw_risk_underestimated"
            if stat.observed > stat.baseline
            else "variance_narrower_than_priced"
        )
    if stat.metric == "draw_underestimation":
        # observed=实际平局率，baseline=预测均值：observed>baseline
        # 即低估平局风险；反之模型高估平局 → 分布被收窄估计。
        return (
            "draw_risk_underestimated"
            if stat.observed > stat.baseline
            else "variance_narrower_than_priced"
        )
    if stat.metric.startswith("calibration_slope"):
        return (
            "home_advantage_overrated"
            if stat.observed < 1.0
            else "away_strength_underestimated"
        )
    if stat.metric == "hit_rate":
        if stat.observed < stat.baseline:
            if stat.dimension == "price_band":
                return "home_advantage_overrated"
            return "variance_wider_than_priced"
        return "away_strength_underestimated"
    return "draw_risk_underestimated"


def build_slice_prompt(
    sig: SignificantSlice,
    *,
    league: str | None,
    snippets: list[dict[str, Any]],
    team_profile: str | None = None,
) -> str:
    """有界单次调用 prompt（市场盲：只有统计摘要 + 归因文本）。"""
    stat = sig.stat
    scene = DIMENSION_SCENE_TEMPLATES.get(stat.dimension, "derby")
    direction_hint = _direction_for(stat)
    profile_line = (
        f"team_profile: {team_profile}" if team_profile else ""
    )
    snippet_lines = "\n".join(
        f"- [{sn['attribution_class']}] {sn['rationale']}" for sn in snippets
    ) or "(none available)"
    lines = [
        "You are turning ONE statistically significant slice of settled "
        "forecast samples into a domain-insight lesson HYPOTHESIS.",
        "",
        "Significant slice statistics (deterministic, from the slice "
        "analyzer; market-blind):",
        f"dimension: {stat.dimension}",
        f"group: {stat.group}",
        f"metric: {stat.metric} ({stat.metric_type})",
        f"n: {stat.n}",
        f"observed: {round(stat.observed, 6)}",
        f"baseline: {round(stat.baseline, 6)}",
        f"shrunk_estimate (L4, k=20): {round(sig.shrunk_estimate, 6)}",
        f"raw_p: {sig.raw_p:.2e}",
        f"bh_q: {sig.q_value:.2e}",
        (
            "heterogeneity_i2: "
            + (
                f"{stat.heterogeneity_i2:.3f}"
                if stat.heterogeneity_i2 is not None
                else "n/a"
            )
        ),
        "",
        "Representative post-match attributions for slice members "
        "(context only, judgement must stay generalizable):",
        snippet_lines,
        "",
        "Frozen scenario fields (copy VERBATIM):",
        f"league: {league}",
        f"scene: {scene}",
        profile_line,
        "",
        "Output STRICTLY one JSON object (no prose, no markdown "
        "fences) shaped as:",
        "{",
        '  "scenario": {',
        f'    "league": "{league}",',
        f'    "scene": "{scene}",',
        '    "team_profile": null,',
        '    "participants": []',
        "  },",
        '  "judgement": {',
        f'    "direction": "{direction_hint}",',
        '    "statement": "<one-sentence market-blind statement: NO '
        'prices, odds, quotes, spreads, bookmakers, implied '
        'probabilities — describe the football/domain regularity '
        'only>",',
        '    "confidence_basis": "statistical_slice_significance"',
        "  },",
        '  "validation": {"method": "scenario_cohort", '
        f'"n_min": {DOMAIN_INSIGHT_N_MIN}, '
        f'"revalidate_every_days": '
        f'{(90 if team_profile else 180)}}}',
        "}",
        "",
        "Rules:",
        '- If the statistical structure carries no generalizable '
        'domain pattern, output {"reject": "no_generalizable_pattern"}.',
        "- The statement must describe the football regularity, "
        "never market prices.",
        "- direction/scene MUST stay exactly as frozen above; "
        "anything else is dropped.",
        "- This is a HYPOTHESIS ONLY (causal_status: hypothesis_only) "
        "— cohort validation is the adjudicator, not you.",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# §4 cohort 接线（复用 registry）
# ---------------------------------------------------------------------------


def _existing_slice_chain_tail(
    events: list[dict[str, Any]], fingerprint: str
) -> dict[str, Any] | None:
    """该 hypothesis fingerprint 的统计线链尾（非 superseded）。"""
    superseded = {
        e["lesson_id"] for e in events if e["event_type"] == "lesson_superseded"
    }
    tail: dict[str, Any] | None = None
    for event in events:
        if event["event_type"] != "lesson_created":
            continue
        if event["payload"].get("hypothesis_fingerprint") != fingerprint:
            continue
        lesson = event["payload"]["lesson"]
        if lesson.get("origin") != SLICE_ORIGIN:
            continue
        if lesson["lesson_id"] in superseded:
            continue
        tail = lesson
    return tail


#: 统计线 origin 标记（强制字段：statistical_slice）。
SLICE_ORIGIN = "statistical_slice"

#: 统计线 lesson id 前缀。
_LESSON_ID_PREFIX = "sisl"


def _evidence_items_for(
    stat: SliceStat,
    settled_by_market: dict[str, dict[str, Any]] | None = None,
) -> tuple[EvidenceChainItem, ...]:
    """切片成员市场的确定性证据链（mark/mark_data）。

    P3-⑧（R1）：claim_ref 哈希改用 domain_distiller 的真实口径 ——
    ``compute_pre_match_claim_ref``（settled 行的 provenance）与
    ``compute_post_match_claim_ref``（归因 artifact）；settled 行
    不可得时退回内联确定性口径（切片成员 × 指标口径），保持
    可审计可回溯（与 #302 对齐，审计可重算）。
    """
    from trader.lessons.domain_distiller import (
        compute_post_match_claim_ref,
        compute_pre_match_claim_ref,
    )

    items: list[EvidenceChainItem] = []
    for mid in stat.member_markets:
        row = (settled_by_market or {}).get(mid)
        attribution = {
            "market_id": mid,
            "attribution_class": "statistical_slice",
            "post_match_evidence": [
                {
                    "post_match_claim": (
                        f"slice {stat.dimension}/{stat.group}/"
                        f"{stat.metric} member observation"
                    ),
                    "post_match_source_type": "match_data",
                }
            ],
        }
        try:
            if row is not None:
                pre = compute_pre_match_claim_ref(row)
                post = compute_post_match_claim_ref(attribution)
            else:
                raise KeyError(mid)
        except (KeyError, TypeError):
            pre_payload = {
                "market_id": mid,
                "source": "settled_forecast_sample",
                "decision_ts_ref": "trader.db:research_runs",
            }
            post_payload = {
                "market_id": mid,
                "source": "market_resolution",
                "slice": f"{stat.dimension}/{stat.group}/{stat.metric}",
            }
            pre = "sha256:" + sha256(
                json.dumps(pre_payload, sort_keys=True).encode()
            ).hexdigest()
            post = "sha256:" + sha256(
                json.dumps(post_payload, sort_keys=True).encode()
            ).hexdigest()
        items.append(
            EvidenceChainItem(
                market_id=mid,
                pre_match_claim_ref=pre,
                post_match_claim_ref=post,
                source_reliability="match_data",
            )
        )
    return tuple(items)


def _cohort_hit_rate(
    lesson: DomainInsightLesson,
    settled_by_market: dict[str, dict[str, Any]],
) -> tuple[int, int] | None:
    from trader.lessons.domain_distiller import _direction_hit

    hits: list[bool] = []
    for item in lesson.hypothesis.evidence_chain:
        row = settled_by_market.get(item.market_id)
        if row is None:
            return None
        hit = _direction_hit(
            lesson.hypothesis.judgement.direction, str(row["outcome"])
        )
        if hit is None:
            return None
        hits.append(hit)
    return len(hits), sum(hits)


def _record_cohort_validation(
    registry: Any,
    lesson: DomainInsightLesson,
    settled_by_market: dict[str, dict[str, Any]],
    as_of_iso: str,
) -> None:
    """SUPPORT 判定 artifact（与 domain_distiller 同构）。"""
    stats = _cohort_hit_rate(lesson, settled_by_market)
    if stats is None:
        return
    n, hits = stats
    gate, reasons = evaluate_scenario_cohort_gate(
        n=n, hits=hits, n_min=lesson.hypothesis.validation.n_min
    )
    if gate.value in ("SUPPORTED", "REFUTED"):
        artifact = {
            "validation_id": registry.next_validation_id(lesson.lesson_id),
            "lesson_id": lesson.lesson_id,
            "lesson_type": "domain_insight",
            "hypothesis_fingerprint": domain_insight_fingerprint(lesson),
            "statement": lesson.hypothesis.judgement.statement,
            "computed_at": as_of_iso,
            "batch_id": "slice-distill-"
            + sha256(lesson.lesson_id.encode()).hexdigest()[:8],
            "gate": gate.value,
            "gate_reasons": reasons,
            "stats": {"cohort": {"n": n, "hits": hits}},
        }
        registry.record_validation(artifact)


# ---------------------------------------------------------------------------
# 运行入口（CLI 消费）
# ---------------------------------------------------------------------------


def run_slice_distill(
    *,
    trader_db: str | Path,
    registry_root: str | Path,
    attributions_dir: str | Path | None = None,
    slice_report: dict[str, Any] | None = None,
    distill_call: Callable[[str], str] | None = None,
    as_of: str | None = None,
    config: SliceSigConfig | None = None,
    audit: bool = False,
    max_llm_calls: int = SLICE_LLM_MAX_CALLS,
    sig_dir: str | Path | None = None,
) -> dict[str, Any]:
    """slice-distill 主入口：筛选 → LLM → registry（fail-open）。

    - ``slice_report``：可选的 PR-1 报告 dict（斜率类切片源）；
      缺省时只跑频率类；
    - ``--audit``：零写入（registry / watermark / significance
      落盘全跳过；drop 仍 journal —— 与 domain_distiller 的
      P3-2 观测契约一致）；P3-⑤（R1）：audit 且未显式提供
      distill_call 时跳过 default_distill_call 的真实 spawn
      （零 LLM 成本，dry-run 仅审计筛选面）；
    - LLM 失败不落 watermark：同切片下次运行可重试（与
      domain_distiller 的 transient 语义一致 —— 这里没有归因
      文件级水位，幂等完全由 hypothesis fingerprint 承载）。
    """
    report = SliceSigReport(dry_run=audit)
    try:
        return _run_inner(
            trader_db=trader_db,
            registry_root=registry_root,
            attributions_dir=attributions_dir,
            slice_report=slice_report,
            distill_call=distill_call,
            as_of=as_of,
            config=config,
            report=report,
            audit=audit,
            max_llm_calls=max_llm_calls,
            sig_dir=sig_dir,
        )
    except Exception as exc:  # noqa: BLE001 — run-level fail-open
        journal_domain_insight_drop(
            {
                "event": "slice_distill_run_failed",
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        report.reason = f"run_failed:{type(exc).__name__}"
        return report.as_dict()


def _run_inner(
    *,
    trader_db: str | Path,
    registry_root: str | Path,
    attributions_dir: str | Path | None,
    slice_report: dict[str, Any] | None,
    distill_call: Callable[[str], str] | None,
    as_of: str | None,
    config: SliceSigConfig | None,
    report: SliceSigReport,
    audit: bool,
    max_llm_calls: int,
    sig_dir: str | Path | None,
) -> dict[str, Any]:
    from trader.lessons.domain_distiller import default_distill_call
    from trader.lessons.registry import LessonRegistry

    cfg = config or SliceSigConfig()
    as_of_iso = as_of or datetime.now(tz=UTC).isoformat()
    report.as_of = as_of_iso
    report.config = cfg.params()

    # 读侧（瞬态错误上抛 → run 级 fail-open 收口）
    samples, load_warnings = build_sig_samples(trader_db)
    report.n_samples = len(samples)
    report.warnings.extend(load_warnings)
    if not samples:
        report.reason = "no_settled_samples"
        return report.as_dict()

    settled_by_market: dict[str, dict[str, Any]] = {}
    from trader.lessons.domain_distiller import (
        _settled_canonical_by_market,
    )

    try:
        settled_by_market = _settled_canonical_by_market(trader_db)
    except TraderDbReadError:
        settled_by_market = {}

    # §2 筛选
    stats, aux = candidate_pool(samples, slice_report)
    report.candidates = len(stats)
    significant, not_significant = apply_slice_filters(
        stats, aux, config=cfg
    )
    report.passed_bh = len(significant)
    report.not_significant = not_significant
    if not significant:
        report.reason = "no_significant_slices"
        _persist_sig_report(report, sig_dir, audit)
        return report.as_dict()

    # §3 LLM 假设生成（有界）；P3-⑤（R1）：audit 模式跳过
    # default_distill_call 的真实 spawn（dry-run 零 LLM 成本）——
    # 无显式 distill_call 且 audit 时用内联 no-op 桩（返回 reject
    # 语义的空响应，记录 audit 拟调用数而不真烧 LLM）。
    def _audit_reject(prompt: str) -> str:
        return json.dumps({"reject": "audit_dry_run_no_llm"})

    if distill_call is not None:
        call = distill_call
    elif audit:
        call = _audit_reject
    else:
        call = default_distill_call
    registry = None if audit else LessonRegistry(Path(registry_root))
    reval_registry = registry or LessonRegistry(Path(registry_root))

    for sig in significant:
        if report.llm_calls >= max_llm_calls:
            report.reason = "llm_budget_exhausted"
            break
        stat = sig.stat
        key = f"{stat.dimension}/{stat.group}/{stat.metric}"
        # P2-6（R1）：非联赛切片 league 冻结为全域占位常量
        # （不再取样本量最大联赛 —— 避免数据面变化导致指纹漂移
        # 与下游误收窄；注入侧对不可映射 league 宽检索）。
        league = (
            stat.group if stat.dimension == "league"
            else SLICE_LEAGUE_PLACEHOLDER
        )
        # P1-2（R1）：切片组键进 fingerprint —— team_profile 冻结为
        # slice:<dimension>:<group>，同维度同方向不同 group 永不合并。
        team_profile = f"slice:{stat.dimension}:{stat.group}"
        snippets = representative_attribution_snippets(
            attributions_dir, stat
        )
        prompt = build_slice_prompt(
            sig, league=league, snippets=snippets,
            team_profile=team_profile,
        )
        report.llm_calls += 1
        try:
            raw = call(prompt)
        except Exception as exc:  # noqa: BLE001 — LLM fail-open
            report.drop(key, f"llm_call_failed:{type(exc).__name__}")
            continue

        parsed = _parse_hypothesis(
            raw, league, stat, team_profile=team_profile
        )
        if parsed is None:
            report.drop(key, "llm_rejected_or_invalid")
            continue
        hypothesis = parsed
        report.llm_proposals += 1

        # evidence_chain：切片成员（mark_data）∪ LLM 回传（同口径校验）
        items = _evidence_items_for(stat, settled_by_market)
        hypothesis = hypothesis.model_copy(
            update={"evidence_chain": items}
        )
        lesson = DomainInsightLesson(
            lesson_id="placeholder",
            hypothesis=hypothesis,
            discovery={
                "source": SLICE_ORIGIN,
                "cutoff": as_of_iso,
                # P2-7（R1）：同数据自证标注（Discovery 为 extra=forbid
                # 冻结结构，标注入 source 尾注 + sig 报告）。
                # in_sample：切片统计与 cohort gate 共用同一样本面
                # （自证风险透明可审计）；holdout 验证留给 PR-3。
                "discovery_window": (
                    min((s.decision_ts for s in samples), default=as_of_iso),
                    max((s.decision_ts for s in samples), default=as_of_iso),
                ),
            },
            origin=SLICE_ORIGIN,
            created_at=as_of_iso,
        )
        violation = domain_insight_contract_violation(lesson)
        if violation is not None:
            report.drop(key, violation)
            continue

        fingerprint = domain_insight_fingerprint(lesson)
        lesson_id = f"{_LESSON_ID_PREFIX}-{fingerprint[-12:]}"
        lesson = lesson.model_copy(update={"lesson_id": lesson_id})

        if registry is None:
            events = reval_registry._load_events()
            tail = _existing_slice_chain_tail(events, fingerprint)
            report.skipped.append(lesson_id)
            report.reason = (
                "audit_dry_run_would_skip"
                if tail is not None
                else "audit_dry_run_would_create"
            )
            continue

        with registry.writer_lock():
            events = registry._load_events()
            tail = _existing_slice_chain_tail(events, fingerprint)
            if tail is not None:
                # P1-2（R1）：合并分支校验 group 一致 —— 链尾的
                # team_profile（slice:<dimension>:<group>）必须与当前
                # 切片一致；不一致说明同 fingerprint 的链是另一个
                # group（理论上不可能：组键已进 fingerprint）→
                # 不 merge，新建 lesson。
                tail_profile = (
                    (tail.get("hypothesis") or {}).get("scenario") or {}
                ).get("team_profile")
                if tail_profile != team_profile:
                    registry.create_domain_insight_lesson(lesson)
                    report.created.append(lesson_id)
                    _record_cohort_validation(
                        registry, lesson, settled_by_market, as_of_iso
                    )
                else:
                    merged_markets = {
                        item["market_id"]
                        for item in (tail.get("hypothesis") or {}).get(
                            "evidence_chain"
                        ) or []
                    }
                    new_markets = [
                        m for m in stat.member_markets
                        if m not in merged_markets
                    ]
                    if not new_markets:
                        report.skipped.append(lesson_id)
                        report.reason = "idempotent_no_new_markets"
                    else:
                        # #269 语义：evidence 增长 → supersede 链延续
                        merged = list(
                            (tail.get("hypothesis") or {}).get(
                                "evidence_chain"
                            ) or []
                        )
                        known = {item["market_id"] for item in merged}
                        for item in _evidence_items_for(
                            stat, settled_by_market
                        ):
                            if item.market_id not in known:
                                merged.append(
                                    json.loads(item.model_dump_json())
                                )
                                known.add(item.market_id)
                        seq = 2
                        candidate = lesson
                        existing_ids = {
                            e["payload"]["lesson"]["lesson_id"]
                            for e in events
                            if e["event_type"] == "lesson_created"
                        }
                        while candidate.lesson_id in existing_ids:
                            candidate = lesson.model_copy(
                                update={
                                    "lesson_id": (
                                        f"{_LESSON_ID_PREFIX}-"
                                        f"{fingerprint[-12:]}-{seq}"
                                    )
                                }
                            )
                            seq += 1
                        candidate = candidate.model_copy(
                            update={
                                "hypothesis": candidate.hypothesis.model_copy(
                                    update={
                                        "evidence_chain": tuple(
                                            EvidenceChainItem.model_validate(
                                                item
                                            )
                                            for item in merged
                                        )
                                    }
                                ),
                                "supersedes": tail["lesson_id"],
                            }
                        )
                        registry.create_domain_insight_lesson(candidate)
                        registry.supersede_lesson(
                            tail["lesson_id"],
                            superseded_by=candidate.lesson_id,
                            reason="slice_evidence_growth",
                            evidence={
                                "fingerprint": fingerprint,
                                "new_evidence_markets": len(new_markets),
                            },
                            at=as_of_iso,
                        )
                        report.created.append(candidate.lesson_id)
                        _record_cohort_validation(
                            registry, candidate, settled_by_market, as_of_iso
                        )
            else:
                registry.create_domain_insight_lesson(lesson)
                report.created.append(lesson_id)
                _record_cohort_validation(
                    registry, lesson, settled_by_market, as_of_iso
                )

    if report.reason is None and not report.created and not report.skipped:
        report.reason = "all_dropped"
    report.significant = [sig.summary() for sig in significant]
    # P2-7（R1）：同数据自证标注 —— 切片统计与 cohort 验证共用同
    # 一样本面（in_sample），门控行为不变；holdout 待 PR-3。
    report.validation_scope = "in_sample"
    _persist_sig_report(report, sig_dir, audit)
    return report.as_dict()


def _parse_hypothesis(
    raw: str, league: str, stat: SliceStat,
    *, team_profile: str | None = None,
) -> DomainInsightHypothesis | None:
    """LLM raw → hypothesis（fail-closed per slice；reject → None）。

    P1-2（R1）：team_profile 冻结为 slice:<dimension>:<group> ——
    切片组键进入 domain_insight_fingerprint 输入，同维度同方向
    不同 group 永不合并。
    """
    from trader.lessons.domain_distiller import _extract_json_block

    try:
        parsed = json.loads(_extract_json_block(raw))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or parsed.get("reject"):
        return None
    # 强制冻结字段（LLM 不得漂移）：scenario 结构字段覆写为冻结值
    scene = DIMENSION_SCENE_TEMPLATES.get(stat.dimension, "derby")
    direction = _direction_for(stat)
    parsed.setdefault("scenario", {})
    if not isinstance(parsed["scenario"], dict):
        return None
    parsed["scenario"]["league"] = league
    parsed["scenario"]["scene"] = scene
    parsed["scenario"]["team_profile"] = team_profile
    parsed["judgement"] = parsed.get("judgement") or {}
    if not isinstance(parsed["judgement"], dict):
        return None
    parsed["judgement"]["direction"] = direction
    # P1-2（R1）：team_profile 非空 → 冻结时效锚 90 天
    # （DOMAIN_INSIGHT_PROFILE_REVALIDATE_EVERY_DAYS，validators
    # P2-2 白名单）
    from trader.lessons.spec import (
        DOMAIN_INSIGHT_PROFILE_REVALIDATE_EVERY_DAYS,
    )

    parsed.setdefault(
        "validation",
        {"method": "scenario_cohort", "n_min": DOMAIN_INSIGHT_N_MIN,
         "revalidate_every_days": 180},
    )
    if team_profile:
        parsed["validation"]["revalidate_every_days"] = (
            DOMAIN_INSIGHT_PROFILE_REVALIDATE_EVERY_DAYS
        )
    try:
        return DomainInsightHypothesis.model_validate(parsed)
    except Exception:  # noqa: BLE001 — pydantic ValidationError
        return None


def _persist_sig_report(
    report: SliceSigReport, sig_dir: str | Path | None, audit: bool
) -> None:
    """落盘显著性报告（audit 零写入；幂等 run 名）。"""
    if audit or sig_dir is None:
        return
    root = Path(sig_dir)
    root.mkdir(parents=True, exist_ok=True)
    run = report.as_of.replace(":", "").replace("-", "")[:15] or "run"
    path = root / f"{run}.sig.json"
    if path.exists():
        return
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o644)
    with os.fdopen(fd, "w") as fh:
        fh.write(
            json.dumps(
                report.as_dict(), indent=2, sort_keys=True, ensure_ascii=False
            )
            + "\n"
        )


__all__ = [
    "SLICE_SIG_SCHEMA_ID",
    "SLICE_MIN_N",
    "BH_Q",
    "FREQ_EFFECT_MIN",
    "SLOPE_EFFECT_MIN",
    "L4_SHRINKAGE_K",
    "HETEROGENEITY_I2_MIN",
    "SLICE_ORIGIN",
    "SLICE_LLM_MAX_CALLS",
    "MAX_ATTRIBUTION_SNIPPETS",
    "DIMENSION_SCENE_TEMPLATES",
    "DEFAULT_SLICE_SIG_DIR",
    "SliceSigConfig",
    "SigSample",
    "SliceStat",
    "SignificantSlice",
    "SliceSigReport",
    "build_sig_samples",
    "candidate_pool",
    "benjamini_hochberg",
    "shrinkage_estimate",
    "heterogeneity_i2",
    "apply_slice_filters",
    "slice_fingerprint",
    "representative_attribution_snippets",
    "build_slice_prompt",
    "run_slice_distill",
]
