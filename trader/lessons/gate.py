"""Three-state validation gate (#215 §3, recommended final gate).

``SUPPORTED`` iff:

1. ``n >= n_min`` (sample floor)
2. ``effect_estimate >= min_effect`` (meaningful effect, not just
   statistical significance)
3. uncertainty/posterior support the effect (CI lower bound > 0 AND
   posterior probability ``P(effect > min_effect | data) >= 0.90``)
4. batch-exploratory lessons additionally need BH ``q < 0.05``
5. temporal holdout / independent replication same direction without
   obvious effect collapse (#215 §5)
6. provenance complete (validation windows + discovery_cutoff
   recorded; artifacts persisted by the registry)

``REFUTED`` iff: high confidence of null/opposite effect — posterior
``P(effect > min_effect) <= 0.05`` AND CI upper bound below
``min_effect`` (or CI entirely at/below zero).

Everything else is ``INCONCLUSIVE`` (which includes
``insufficient_data`` — more data may still resolve it).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any

from trader.lessons.stats import binom_lower_tail, binom_upper_tail

POSTERIOR_SUPPORT_THRESHOLD = 0.90
POSTERIOR_REFUTE_THRESHOLD = 0.05
Q_THRESHOLD = 0.05

# -- #302 domain_insight: scenario_cohort gate ------------------------------

#: #302 §4 场景层阈值：同 scenario（league+scene+direction）cohort
#: n≥10 后判定「判断方向与赛果一致」的比率。
SCENARIO_COHORT_N_MIN = 10
SCENARIO_COHORT_SUPPORT_RATE = 0.65
SCENARIO_COHORT_REFUTE_RATE = 0.35
SCENARIO_COHORT_ALPHA = 0.05

#: n < n_min 不判（四态中的 PENDING：等待聚合，非 INCONCLUSIVE —
#: 二者语义不同，PENDING 的 cohort 未来可能判出任何一态）。


class ScenarioCohortGate(StrEnum):
    """#302 PR-D1 review P3-2：scenario_cohort 四态常量（StrEnum，
    与字符串字面量相等可比，消费方零改动）。"""

    PENDING = "PENDING"
    SUPPORTED = "SUPPORTED"
    INCONCLUSIVE = "INCONCLUSIVE"
    REFUTED = "REFUTED"


SCENARIO_COHORT_PENDING = ScenarioCohortGate.PENDING


def evaluate_scenario_cohort_gate(
    *,
    n: int,
    hits: int,
    n_min: int = SCENARIO_COHORT_N_MIN,
) -> tuple[ScenarioCohortGate, list[str]]:
    """#302 §4 scenario_cohort 四态门控。

    输入为同 scenario（league+scene+direction）cohort 中「判断方向
    与赛果一致」的命中数 ``hits`` / 样本数 ``n``：

    - ``PENDING``    — n < n_min（默认 10），不判；
    - ``SUPPORTED``  — 命中率 ≥0.65 且二项检验 p<0.05（对 0.5）；
    - ``INCONCLUSIVE`` — 命中率在 [0.35, 0.65)，或 ≥0.65 但未过
      显著性检验；
    - ``REFUTED``    — 命中率 <0.35 且下尾二项检验 p<0.05（对 0.5）。
      未过下尾检验的低命中率降为 ``INCONCLUSIVE``（继续积累样本，
      噪声不判死 —— P3-1 对称性裁定）；

    调用契约违规（review P3-3）：``n < 0`` / ``hits < 0`` /
    ``hits > n`` 属于程序性错误而非数据不足，与统计量越界同路径
    直接 ``ValueError``（fail-closed，绝不静默降级为 INCONCLUSIVE）。
    """
    if n < 0:
        raise ValueError(f"invalid_n_negative:{n}")
    if hits < 0 or hits > n:
        raise ValueError(f"invalid_hits_out_of_range:{hits}/{n}")
    if n < n_min:
        return SCENARIO_COHORT_PENDING, [f"insufficient_sample:{n}<{n_min}"]
    rate = hits / n
    if rate >= SCENARIO_COHORT_SUPPORT_RATE:
        p_value = binom_upper_tail(hits, n, 0.5)
        if p_value < SCENARIO_COHORT_ALPHA:
            return ScenarioCohortGate.SUPPORTED, [
                f"cohort_hit_rate:{rate:.3f}",
                f"binom_p:{p_value:.4f}",
            ]
        return ScenarioCohortGate.INCONCLUSIVE, [
            f"cohort_hit_rate:{rate:.3f}",
            f"binom_p_not_significant:{p_value:.4f}",
        ]
    if rate < SCENARIO_COHORT_REFUTE_RATE:
        # P3-1（用户裁定 2026-09-21）：REFUTED 对称加下尾显著性检验
        # （对 0.5）——n 小时低命中率可能只是运气差，而 REFUTED 意味着
        # 永不注入，代价不对称，不允许噪声判死；未过检验降为
        # INCONCLUSIVE 继续积累样本。
        p_value = binom_lower_tail(hits, n, 0.5)
        if p_value < SCENARIO_COHORT_ALPHA:
            return ScenarioCohortGate.REFUTED, [
                f"cohort_hit_rate:{rate:.3f}",
                f"binom_p:{p_value:.4f}",
            ]
        return ScenarioCohortGate.INCONCLUSIVE, [
            f"cohort_hit_rate:{rate:.3f}",
            f"binom_p_not_significant:{p_value:.4f}",
        ]
    return ScenarioCohortGate.INCONCLUSIVE, [f"cohort_hit_rate:{rate:.3f}"]


def evaluate_gate(
    outcome: dict[str, Any],
    *,
    n_min: int,
    q_value: float | None,
) -> tuple[str, list[str]]:
    """Return ``(gate, reasons)`` for one validator outcome."""
    if not outcome.get("ok"):
        return "INCONCLUSIVE", [outcome.get("reason") or "source_not_available"]

    # process_invariant: deterministic check, no probability machinery
    if outcome["validator"] == "process_invariant":
        violations = int(outcome.get("aux", {}).get("violations", 0))
        n = int(outcome["n"])
        # P2-2 (convergence review): n == 0 is NO EVIDENCE, not a
        # refuted contract — an empty observation table must never
        # produce REFUTED(invariant_violations:0).
        if n == 0:
            return "INCONCLUSIVE", ["insufficient_sample:0"]
        if violations == 0:
            return "SUPPORTED", ["invariant_holds"]
        return "REFUTED", [f"invariant_violations:{violations}"]

    n = outcome["n"]
    effect = outcome["effect_estimate"]
    min_effect = outcome["min_effect"]
    ci_lo, ci_hi = outcome["ci_95"]
    posterior = outcome["posterior_probability_effect_gt_min"]
    reasons: list[str] = []

    if n < n_min:
        return "INCONCLUSIVE", [f"insufficient_sample:{n}<{n_min}"]
    if effect is None or posterior is None:
        return "INCONCLUSIVE", ["missing_statistics"]

    # REFUTED: confident null / opposite direction
    if ci_hi <= 0:
        return "REFUTED", ["ci_excludes_any_positive_effect"]
    if posterior <= POSTERIOR_REFUTE_THRESHOLD and ci_hi < min_effect:
        return "REFUTED", ["confident_no_meaningful_effect"]

    # SUPPORTED requirements
    if effect < min_effect:
        reasons.append(f"effect_below_min:{effect:.4f}<{min_effect}")
    if ci_lo <= 0:
        reasons.append("ci_lower_bound_not_positive")
    if posterior < POSTERIOR_SUPPORT_THRESHOLD:
        reasons.append(f"posterior_below_threshold:{posterior:.3f}")
    if q_value is not None and q_value >= Q_THRESHOLD:
        reasons.append(f"q_value_not_significant:{q_value:.3f}")
    holdout = outcome.get("holdout")
    if holdout is None:
        reasons.append("no_holdout")
    elif holdout.get("insufficient"):
        reasons.append("holdout_insufficient")
    elif not holdout.get("same_direction"):
        reasons.append("holdout_direction_mismatch")
    elif holdout.get("collapse"):
        reasons.append("holdout_effect_collapse")
    if reasons:
        return "INCONCLUSIVE", reasons
    return "SUPPORTED", ["all_gates_passed"]
