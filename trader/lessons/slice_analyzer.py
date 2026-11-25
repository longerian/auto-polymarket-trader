"""#551 PR-1: 确定性多维分析引擎（slice_analyzer）。

对存量 V1/V1L/V1S 结算样本做纯统计切片分析（零 LLM）：

**L1 预测质量分解**
- Brier 三分量分解（Murphy：reliability / resolution /
  uncertainty），按臂×切片维度分组；
- 10 桶校准曲线（每桶预测均值 vs 实际频率）；
- 三分类混淆矩阵（home/draw/away，预测 argmax × 实际结局）。

**L2 博彩市场经典偏差检验**
- Favorite-Longshot Bias：价格带十档（0.05–0.95）实际胜率 vs
  隐含概率，逐档 binomial 单侧检验；
- 平局低估专项：预测 draw 概率均值 vs 实际平局率（配对检验）；
- Elo 差 vs 实际胜率 isotonic 单调性（预期近线性）。

**L3 换点 + SPC + 统计冻结告警**
- 逐日命中率/Brier 的 CUSUM 换点检测（阈值 σ 参数化）；
- EWMA ±3σ SPC 控制限；
- 连续 N=5 天零新增 resolved 且窗口内有比赛 →
  ``frozen_statistics`` 告警（#548 P2 的工程化落点）。

安全模型（与 ``forecast_samples`` 一致）：

- **只读**：所有数据库 ``file:…?mode=ro`` URI 连接；
- **fail-open**：任何数据源缺失/读取失败 → 降级为
  ``warnings`` 列表中的告警条目，对应指标记 ``null``，绝不抛
  异常阻塞复盘/研究主链（#551 §7 验收）；
- **fail-closed（瞬态）**：sqlite busy/locked/IO 抛
  ``TraderDbReadError``；本层捕获后转 fail-open 告警（分析是
  副产品，不是主链 —— 与 forecast_samples 的 drop 语义不同，
  见类 docstring）。

**输出**：``data/lesson-registry/slice-reports/<run>.json``，schema
id ``slice_analysis/1``（additive 版本化：后续 PR 只加字段不改
已有字段）。幂等：报告 fingerprint = config × sorted(market_ids)
× as_of × n_samples 的 sha256（P1-1：不同样本集/不同分析时点
不会被误 skip）；同 fingerprint 已存在的报告（不管 run 名）
直接 skip。写盘用 O_EXCL 原子创建防 TOCTOU（P3-④）。

CLI 语义（P1-2，review）：``--now``/``as_of`` 是**分析时点**，
仅用于报告时间戳与冻结告警窗口锚点；Elo/xG 的 PIT 截止独立
计算：每市场 ``cutoff = min(kickoff, decision_ts)``，开球后
观测的 Elo/xG 不会泄漏进分析。kickoff 缺失的市场 Elo 侧
剔除并告警（不猜）。

PR-1 明确不做（留给 PR-2/PR-3）：BH 显著性筛选、L4 收缩、
LLM 假设生成、cohort 接线、lesson registry 写入。
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from trader.dbpaths import repo_root
from trader.lessons.forecast_samples import (
    OUTCOMES,
    TraderDbReadError,
    settled_forecast_samples,
)

#: schema id（additive 版本化：PR-2/PR-3 只加字段）。
SLICE_SCHEMA_ID = "slice_analysis/1"

#: L1：校准曲线桶数。
CALIBRATION_BUCKETS = 10

#: L2：FLB 价格带边界与档数（0.05–0.95 十档）。
FLB_MIN_PROB = 0.05
FLB_MAX_PROB = 0.95
FLB_BANDS = 10

#: L2：isotonic 回归的 Elo 差分档数（线性分箱后再单调化）。
ELO_DIFF_BINS = 10

#: L3：CUSUM 漂移阈值（k，σ 倍数）与告警跨度（h，σ 倍数）。
CUSUM_K_SIGMA = 0.5
CUSUM_H_SIGMA = 5.0

#: L3：EWMA 控制图 λ 与控制限倍数。
EWMA_LAMBDA = 0.2
EWMA_CONTROL_SIGMA = 3.0

#: L3：统计冻结判定 —— 连续 N 天零新增 resolved 且窗口内有比赛。
FROZEN_CONSECUTIVE_DAYS = 5

#: L1 最小样本数（单组分解指标的护栏；不足时输出 n 但不解读）。
L1_MIN_GROUP_N = 10

#: L3：逐日聚合进入 CUSUM/SPC 的最小样本数（小值护栏；
#: 低于该值的日不参与换点/控制限估计，减少小样本噪声，
#: 报告 ``l3.daily_min_n`` 注明）。
DAILY_MIN_N = 2

#: 报告默认输出根目录（锚定仓库根，与其它 DB 默认路径的
#: 解析方式对齐 —— 不随 CWD 漂移）。
DEFAULT_SLICE_REPORTS_DIR = (
    repo_root() / "data" / "lesson-registry" / "slice-reports"
)


# ---------------------------------------------------------------------------
# 数据读取（全部只读、fail-open）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SliceMarketMeta:
    """market_resolutions × markets 的只读投影（结算切片维度源）。"""

    market_id: str
    league: str | None
    kickoff: str | None  # markets.starts_at
    resolved_at: str
    winning_outcome: str


def _connect_ro(path: str | Path) -> sqlite3.Connection:
    return sqlite3.connect(
        f"file:{Path(path).resolve()}?mode=ro", uri=True
    )


def _is_missing_table(exc: sqlite3.Error) -> bool:
    return "no such table" in str(exc).lower()


def load_market_meta(trader_db: str | Path) -> list[SliceMarketMeta]:
    """market_resolutions ⋈ markets 只读投影。

    结构缺失（表/库文件不存在）→ 空列表（fail-open：调用方记
    告警）；瞬态 sqlite 错误 → ``TraderDbReadError``。
    """
    p = Path(trader_db)
    if not p.exists():
        return []
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_ro(p)
        rows = conn.execute(
            """
            SELECT r.market_id, m.league, m.starts_at,
                   r.resolved_at, r.winning_outcome
            FROM market_resolutions r
            LEFT JOIN markets m ON m.market_id = r.market_id
            ORDER BY r.resolved_at, r.market_id
            """
        ).fetchall()
    except sqlite3.Error as exc:
        if _is_missing_table(exc):
            return []
        raise TraderDbReadError(str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()
    return [
        SliceMarketMeta(
            market_id=str(row[0]),
            league=(str(row[1]) if row[1] is not None else None),
            kickoff=(str(row[2]) if row[2] is not None else None),
            resolved_at=str(row[3]),
            winning_outcome=str(row[4]),
        )
        for row in rows
    ]


def load_feature_observations(
    football_db: str | Path,
    *,
    feature_key: str,
    entity_type: str,
    entity_ids: list[str],
    cutoffs: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """PIT 截断的赛前最近观测（Elo/xG），复用 warehouse 语义。

    每个实体的截止时刻由调用方逐市场给出
    （``cutoff = min(kickoff, decision_ts)``，见 build_samples ——
    防止开球后观测的 Elo/xG 泄漏进赛前特征）。只读直连
    feature_observations（observed_at <= cutoff AND
    fetched_at <= cutoff，取最近一条）；文件/表缺失 → 空映射
    （fail-open）；瞬态错误 → ``TraderDbReadError``。
    """
    p = Path(football_db)
    if not p.exists():
        return {}
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_ro(p)
        out: dict[str, dict[str, Any]] = {}
        for entity_id in entity_ids:
            cutoff = cutoffs.get(entity_id)
            if cutoff is None:
                continue
            row = conn.execute(
                """
                SELECT observed_at, provider, value_json
                FROM feature_observations
                WHERE entity_type = ? AND entity_id = ?
                  AND feature_key = ?
                  AND observed_at <= ? AND fetched_at <= ?
                ORDER BY observed_at DESC, fetched_at DESC, id DESC
                LIMIT 1
                """,
                (entity_type, entity_id, feature_key, cutoff, cutoff),
            ).fetchone()
            if row is None:
                continue
            out[entity_id] = {
                "observed_at": str(row[0]),
                "provider": str(row[1]),
                "value_json": row[2],
            }
        return out
    except sqlite3.Error as exc:
        if _is_missing_table(exc):
            return {}
        raise TraderDbReadError(str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


# ---------------------------------------------------------------------------
# 样本组装
# ---------------------------------------------------------------------------


@dataclass
class SliceSample:
    """一个结算预测样本 + 全部切片维度投影。"""

    market_id: str
    decision_ts: str
    league: str | None
    kickoff: str | None
    resolved_day: str
    probs: dict[str, float]
    outcome: str
    selected: str
    brier: float
    elo_diff: float | None = None
    xg_diff: float | None = None


def _norm_cdf(x: float) -> float:
    """标准正态 CDF（erf，免 scipy 依赖）。"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_sf(x: float) -> float:
    return 0.5 * math.erfc(x / math.sqrt(2.0))


def _day(ts: str) -> str:
    return (ts or "")[:10]


def build_samples(
    trader_db: str | Path,
    football_db: str | Path | None,
    *,
    as_of: str,
) -> tuple[list[SliceSample], list[dict[str, Any]]]:
    """组装切片样本集（只读，fail-open）。

    返回 (samples, warnings)。瞬态 sqlite 错误（两个库任一）→
    TraderDbReadError 原样上抛，由顶层 CLI 决定重试语义；结构
    缺失 → 空样本 + 告警。
    """
    warnings: list[dict[str, Any]] = []
    try:
        raw = settled_forecast_samples(trader_db)
    except TraderDbReadError:
        raise
    if not raw:
        warnings.append(
            {
                "code": "forecast_samples_empty",
                "detail": "no settled forecast samples in trader.db",
            }
        )
    try:
        meta = load_market_meta(trader_db)
    except TraderDbReadError:
        raise
    if not meta:
        warnings.append(
            {"code": "market_meta_empty", "detail": "no market_resolutions"}
        )

    # Elo/xG：household PIT 观测按 market_id 取 —— 没有 fixture
    # alias 时无法精确关联，退化为整库最近观测并记告警
    # （fail-open，L2 Elo 指标记 degraded）。
    elo_by_id: dict[str, dict[str, Any]] = {}
    xg_by_id: dict[str, dict[str, Any]] = {}
    market_ids = [r["market_id"] for r in raw]
    meta_by_id: dict[str, SliceMarketMeta] = {m.market_id: m for m in meta}
    # P1-2（review）：PIT 截止 = min(kickoff, decision_ts)，逐市场；
    # kickoff 缺失的市场 Elo 侧剔除并告警（不猜 cutoff）。
    cutoffs: dict[str, str] = {}
    kickoff_missing: list[str] = []
    for r in raw:
        mid = r["market_id"]
        m = meta_by_id.get(mid)
        if m is None or not m.kickoff:
            kickoff_missing.append(mid)
            continue
        cutoffs[mid] = min(str(m.kickoff), str(r["decision_ts"]))
    if kickoff_missing:
        warnings.append(
            {
                "code": "elo_kickoff_missing",
                "detail": (
                    "kickoff missing for markets; elo/xg excluded "
                    "for those samples (no PIT cutoff guessed): "
                    + ",".join(sorted(kickoff_missing))
                ),
            }
        )
    if football_db is not None and Path(football_db).exists() and cutoffs:
        try:
            # 直接尝试 fixture-alias 精确关联
            elo_by_id = load_feature_observations(
                football_db,
                feature_key="elo",
                entity_type="fixture",
                entity_ids=market_ids,
                cutoffs=cutoffs,
            )
            xg_by_id = load_feature_observations(
                football_db,
                feature_key="xg",
                entity_type="fixture",
                entity_ids=market_ids,
                cutoffs=cutoffs,
            )
        except TraderDbReadError:
            raise
    # feature_observations 的 entity_id 是 canonical fixture id，
    # market_id 不匹配时结果为空 —— 这是结构缺失（fixture_aliases
    # 未覆盖），按 fail-open 告警降级。
    if market_ids and not elo_by_id:
        warnings.append(
            {
                "code": "elo_observations_unlinked",
                "detail": (
                    "no PIT elo observations resolvable for the settled "
                    "sample market_ids (fixture alias coverage gap); "
                    "elo metrics degraded"
                ),
            }
        )

    def _elo_diff(payload: dict[str, Any] | None) -> float | None:
        if payload is None or payload.get("value_json") is None:
            return None
        try:
            value = json.loads(payload["value_json"])
        except (TypeError, json.JSONDecodeError):
            return None
        # fixture-entity elo payload: {"home_elo": .., "away_elo": ..}
        # → diff；team-entity payload 只有单值，无法成对。
        if isinstance(value, dict) and "home_elo" in value and "away_elo" in value:
            try:
                return float(value["home_elo"]) - float(value["away_elo"])
            except (TypeError, ValueError):
                return None
        return None

    def _xg_diff(payload: dict[str, Any] | None) -> float | None:
        if payload is None or payload.get("value_json") is None:
            return None
        try:
            value = json.loads(payload["value_json"])
        except (TypeError, json.JSONDecodeError):
            return None
        if isinstance(value, dict) and "home_xg" in value and "away_xg" in value:
            try:
                return float(value["home_xg"]) - float(value["away_xg"])
            except (TypeError, ValueError):
                return None
        return None

    samples: list[SliceSample] = []
    for row in raw:
        m = meta_by_id.get(row["market_id"])
        resolved_day = _day(m.resolved_at) if m else _day(row["decision_ts"])
        samples.append(
            SliceSample(
                market_id=row["market_id"],
                decision_ts=str(row["decision_ts"]),
                league=(m.league if m else None),
                kickoff=(m.kickoff if m else None),
                resolved_day=resolved_day,
                probs=row["forecast_probabilities"],
                outcome=str(row["outcome"]),
                selected=str(row["selected_outcome"]),
                brier=float(row["brier_score"]),
                elo_diff=_elo_diff(elo_by_id.get(row["market_id"])),
                xg_diff=_xg_diff(xg_by_id.get(row["market_id"])),
            )
        )
    return samples, warnings


# ---------------------------------------------------------------------------
# L1: Brier 三分量分解 + 校准曲线 + 混淆矩阵
# ---------------------------------------------------------------------------


def brier_decomposition(samples: list[SliceSample]) -> dict[str, Any] | None:
    """Murphy 三分量分解（多类扩展）。

    两种分组口径同时输出（P2-3，review）：

    - ``rel_predvalue``/``res_predvalue``：按**去重预测值**分组
      （Murphy 经典口径）。注意：当预测值几乎唯一时，该口径
      的 RES 趋近「组间结果方差」、恒等式平凡真 —— 主要作为
      数学校验参考，不应单独用于解读模型判别力；
    - ``rel_binned``/``res_binned``：按 **10 桶分箱分组**（桶口径
      与校准曲线一致，首桶含左端点，末桶右闭），这是推荐的
      判别力/校准解读口径。

    对每个结局 o 独立做二分 Murphy 分解（p_o vs indicator(o)）：

    - REL = Σ_g (n_g/n)·(p_g − ō_g)²     （组内预测均值 vs 实际频率）
    - RES = Σ_g (n_g/n)·(ō_g − ō)²       （组实际频率 vs 全局频率）
    - UNC = E[(o − ō)²]

    恒等式 E[(p−o)²] = REL − RES + UNC 在两种口径下都严格成立
    （分组是预测值的函数，交叉项为零；测试手算验证）。
    ``identity_verified`` 用**未舍入**分量计算（P3-②，review），
    输出的舍入值仅供展示。三分量为三个结局的平均（多类 Brier
    的逐类平均口径）。报告字段 ``decomposition_grouping`` 注明
    两种口径语义，防下游误读。
    """
    if not samples:
        return None
    groups: dict[str, list[SliceSample]] = {}
    for s in samples:
        groups.setdefault(s.league or "unknown", []).append(s)

    # 逐结局的分解（两种分组口径：去重预测值 + 10 桶分箱）
    rel_total = 0.0
    res_total = 0.0
    unc_total = 0.0
    rel_binned_total = 0.0
    res_binned_total = 0.0
    per_outcome: dict[str, dict[str, Any]] = {}
    identity_ok = True
    n_all = len(samples)
    for outcome in OUTCOMES:
        pairs = [
            (s.probs.get(outcome, 0.0), 1.0 if s.outcome == outcome else 0.0)
            for s in samples
        ]
        total_o = sum((p - o) ** 2 for p, o in pairs) / n_all
        o_bar = sum(o for _, o in pairs) / n_all

        def _decompose(group_key):
            # group_key: float → 组键。返回未舍入
            # (rel, res, unc, within_eff)，其中 within_eff =
            # Σ_g E_g[(p−p_g)²] + 2Σ_g E_g[(p−p_g)(o−o_g)]
            # （组内预测噪声 + 组内预测×结局交叉项）。去重预测值
            # 口径下 p≡p_g，within_eff 恒为 0；分箱口径下把它
            # 加回 REL，使恒等式 E[(p−o)²] = REL − RES + UNC 在
            # 两种口径下都**严格**成立（分组是预测值的函数，
            # 组内项全部计入 REL 侧；测试手算验证）。
            by_g: dict[Any, list[tuple[float, float]]] = {}
            for p, o in pairs:
                by_g.setdefault(group_key(p), []).append((p, o))
            rel = 0.0
            res = 0.0
            within = 0.0
            for g in sorted(by_g, key=lambda g: (g is None, g)):
                obs_g = by_g[g]
                n_g = len(obs_g)
                p_g = sum(p for p, _ in obs_g) / n_g
                o_bar_g = sum(o for _, o in obs_g) / n_g
                rel += n_g * (p_g - o_bar_g) ** 2
                res += n_g * (o_bar_g - o_bar) ** 2
                for p, o in obs_g:
                    within += (p - p_g) ** 2 + 2.0 * (p - p_g) * (o_bar_g - o)
            rel /= n_all
            res /= n_all
            within /= n_all
            unc = sum((o - o_bar) ** 2 for _, o in pairs) / n_all
            return rel + within, res, unc, within

        # P2-3：口径 1 —— 去重预测值分组（原 Murphy 经典口径）
        rel_o, res_o, unc_o, _ = _decompose(lambda p: p)
        # P2-3：口径 2 —— 10 桶分箱（与校准曲线同口径；首桶含
        # 左端点，末桶右闭含 p==1.0）
        width = 1.0 / CALIBRATION_BUCKETS

        def _bucket(p: float) -> int:
            # 与 calibration_curve 相同的区间口径（对 0.1 类
            # 不精确宽度稳健）：lo <= p < hi，末桶右闭。
            for i in range(CALIBRATION_BUCKETS - 1):
                if i * width <= p < (i + 1) * width:
                    return i
            return CALIBRATION_BUCKETS - 1

        # 分箱口径的组内预测噪声计入 REL（见 docstring：恒等式
        # 在「组均值预测」语义下严格成立）
        rel_b, res_b, unc_b, _within_b = _decompose(_bucket)
        # identity 恒等式验证（两种口径，未舍入分量，P3-②）
        if abs(rel_o - res_o + unc_o - total_o) > 1e-9:
            identity_ok = False
        if abs(rel_b - res_b + unc_b - total_o) > 1e-9:
            identity_ok = False
        per_outcome[outcome] = {
            "reliability": round(rel_o, 6),
            "resolution": round(res_o, 6),
            "uncertainty": round(unc_o, 6),
            "base_rate": round(o_bar, 6),
            "rel_predvalue": round(rel_o, 6),
            "res_predvalue": round(res_o, 6),
            "rel_binned": round(rel_b, 6),
            "res_binned": round(res_b, 6),
        }
        rel_total += rel_o
        res_total += res_o
        unc_total += unc_o
        rel_binned_total += rel_b
        res_binned_total += res_b
    k = len(OUTCOMES)
    brier_mean = sum(s.brier for s in samples) / len(samples)
    return {
        "n": n_all,
        "groups": {g: len(v) for g, v in sorted(groups.items())},
        "reliability": round(rel_total / k, 6),
        "resolution": round(res_total / k, 6),
        "uncertainty": round(unc_total / k, 6),
        "rel_predvalue": round(rel_total / k, 6),
        "res_predvalue": round(res_total / k, 6),
        "rel_binned": round(rel_binned_total / k, 6),
        "res_binned": round(res_binned_total / k, 6),
        "brier_mean": round(brier_mean, 6),
        "decomposition_check": round(
            rel_total / k - res_total / k + unc_total / k, 6
        ),
        "decomposition_grouping": (
            "rel_predvalue/res_predvalue group by distinct predicted "
            "values (classic Murphy; near-unique predictions make RES "
            'degenerate toward "between-group outcome variance" — '
            "reference only). rel_binned/res_binned group by the same "
            "10 probability buckets as the calibration curve (last "
            "bucket right-closed) — the recommended interpretation "
            "basis. identity_verified checks both groupings on "
            "unrounded components."
        ),
        "identity_verified": identity_ok,
        "per_outcome": per_outcome,
    }


def calibration_curve(
    samples: list[SliceSample],
    *,
    outcome: str,
    buckets: int = CALIBRATION_BUCKETS,
) -> list[dict[str, Any]] | None:
    """10 桶校准曲线（预测均值 vs 实际频率）。桶口径：左闭右开，
    末桶无条件右闭（含 p==1.0；P2-1，review —— 不再依赖空桶
    回退）。"""
    if not samples:
        return None
    width = 1.0 / buckets
    rows: list[dict[str, Any]] = []
    for i in range(buckets):
        lo = i * width
        hi = lo + width
        in_bucket = [
            s
            for s in samples
            if lo <= s.probs.get(outcome, 0.0) < hi
            or (i == buckets - 1 and s.probs.get(outcome, 0.0) == hi)
        ]
        n = len(in_bucket)
        if n == 0:
            rows.append(
                {"bucket": i, "range": [round(lo, 2), round(hi, 2)],
                 "n": 0, "predicted_mean": None, "observed_rate": None}
            )
            continue
        p_mean = sum(s.probs.get(outcome, 0.0) for s in in_bucket) / n
        o_rate = sum(1 for s in in_bucket if s.outcome == outcome) / n
        rows.append(
            {
                "bucket": i,
                "range": [round(lo, 2), round(hi, 2)],
                "n": n,
                "predicted_mean": round(p_mean, 6),
                "observed_rate": round(o_rate, 6),
            }
        )
    return rows


def confusion_matrix(samples: list[SliceSample]) -> dict[str, Any] | None:
    """三分类混淆矩阵（预测 argmax × 实际结局）。"""
    if not samples:
        return None
    matrix: dict[str, dict[str, int]] = {
        pred: {actual: 0 for actual in OUTCOMES} for pred in OUTCOMES
    }
    for s in samples:
        matrix[s.selected][s.outcome] += 1
    return {
        "labels": list(OUTCOMES),
        "matrix": matrix,
        "draw_predicted_n": matrix["draw"]["home"]
        + matrix["draw"]["draw"]
        + matrix["draw"]["away"],
        "draw_actual_n": matrix["home"]["draw"]
        + matrix["away"]["draw"]
        + matrix["draw"]["draw"],
    }


# ---------------------------------------------------------------------------
# L2: 偏差检验
# ---------------------------------------------------------------------------


def favorite_longshot_bias(
    samples: list[SliceSample],
    *,
    bands: int = FLB_BANDS,
    min_prob: float = FLB_MIN_PROB,
    max_prob: float = FLB_MAX_PROB,
) -> dict[str, Any] | None:
    """FLB：价格带十档 binomial 单侧检验。

    逐档：该档内样本（以最大概率结局为「被押结局」）实际命中率
    vs 隐含（=**模型预测概率**均值，非市场隐含价格），检验
    hit-rate < implied（高估）。价格带口径：左闭右开，末带右闭
    （含 p==max_prob 端点；P3-①，review）。
    汇总回归斜率 = Σ(pred·obs)/Σ(pred²)（过原点最小二乘）。
    """
    if not samples:
        return None
    width = (max_prob - min_prob) / bands
    bands_out: list[dict[str, Any]] = []
    sp = 0.0
    sp2 = 0.0
    for i in range(bands):
        lo = min_prob + i * width
        hi = lo + width
        in_band = [
            s
            for s in samples
            if lo <= s.probs.get(s.selected, 0.0) < hi
            or (
                i == bands - 1
                and s.probs.get(s.selected, 0.0) == hi
            )
        ]
        n = len(in_band)
        if n == 0:
            bands_out.append(
                {"band": i, "range": [round(lo, 4), round(hi, 4)],
                 "n": 0, "implied_mean": None, "observed_rate": None,
                 "binomial_p": None}
            )
            continue
        implied = sum(s.probs[s.selected] for s in in_band) / n
        hits = sum(1 for s in in_band if s.outcome == s.selected)
        rate = hits / n
        # 单侧 binomial 检验（正态近似 + 连续校正，免 scipy）
        se = math.sqrt(max(implied * (1 - implied), 1e-12) / n)
        z = (rate - implied + (0.5 / n if rate < implied else -0.5 / n)) / se
        p = _norm_sf(z) if rate < implied else _norm_cdf(-z)
        bands_out.append(
            {
                "band": i,
                "range": [round(lo, 4), round(hi, 4)],
                "n": n,
                "implied_mean": round(implied, 6),
                "observed_rate": round(rate, 6),
                "binomial_p": round(p, 6),
            }
        )
        sp += implied * rate * n
        sp2 += implied * implied * n
    slope = (sp / sp2) if sp2 > 0 else None
    return {
        "n": len(samples),
        "bands": bands_out,
        "regression_slope": round(slope, 6) if slope is not None else None,
        "flb_indicated": bool(slope is not None and slope < 1.0),
    }


def draw_underestimation(samples: list[SliceSample]) -> dict[str, Any] | None:
    """平局低估：预测 P(draw) 均值 vs 实际平局率（配对检验）。"""
    if not samples:
        return None
    n = len(samples)
    p_draw = sum(s.probs.get("draw", 0.0) for s in samples) / n
    o_draw = sum(1 for s in samples if s.outcome == "draw") / n
    # 配对（逐样本差）检验：d_i = 1[draw] − p_draw_i，均值 t 检验
    diffs = [
        (1.0 if s.outcome == "draw" else 0.0) - s.probs.get("draw", 0.0)
        for s in samples
    ]
    mean_d = sum(diffs) / n
    var_d = sum((d - mean_d) ** 2 for d in diffs) / max(n - 1, 1)
    se = math.sqrt(var_d / n) if var_d > 0 else 0.0
    if se > 0:
        z = mean_d / se
        p = _norm_sf(abs(z)) * 2  # 双侧
        p_one_sided_under = _norm_sf(z)  # P(draw 实际 > 预测)
    else:
        z = 0.0
        p = 1.0
        p_one_sided_under = 0.5
    return {
        "n": n,
        "predicted_draw_mean": round(p_draw, 6),
        "observed_draw_rate": round(o_draw, 6),
        "gap": round(o_draw - p_draw, 6),
        "paired_z": round(z, 6),
        "paired_p_two_sided": round(p, 6),
        "p_underprediction": round(p_one_sided_under, 6),
        "underprediction_indicated": bool(
            o_draw > p_draw and p_one_sided_under < 0.05
        ),
    }


def _isotonic_fit(
    xs: list[float], ys: list[float]
) -> list[tuple[float, float]]:
    """PAVA isotonic 递增拟合 → (x, fitted y) 阶梯点列。

    输入是分箱聚合点 (x_rep, y)；违反单调的相邻块向后合并
    （块均值为拟合值，块代表 x 为首个样本的 x）。
    """
    blocks: list[list[float]] = []  # [y_sum, n, x_rep]
    for x, y in zip(xs, ys):
        blocks.append([y, 1, x])
        while (
            len(blocks) > 1
            and blocks[-1][0] / blocks[-1][1]
            < blocks[-2][0] / blocks[-2][1]
        ):
            b = blocks.pop()
            blocks[-1][0] += b[0]
            blocks[-1][1] += b[1]
    return [(b[2], b[0] / b[1]) for b in blocks]


def elo_isotonic(samples: list[SliceSample]) -> dict[str, Any] | None:
    """Elo 差 vs 实际主胜率 isotonic 单调性。

    有 elo_diff 的样本分箱（ELO_DIFF_BINS 线性分箱，按分位
    边界）后对「实际主胜率」做 PAVA 递增拟合；输出阶梯曲线
    与逐箱计数。缺失 Elo 观测 → None（调用方记告警）。
    """
    usable = [s for s in samples if s.elo_diff is not None]
    if not usable:
        return None
    usable.sort(key=lambda s: (s.elo_diff, s.market_id))
    n = len(usable)
    n_bins = min(ELO_DIFF_BINS, n)
    # 分位边界（去重后单箱）
    edges = sorted(
        {
            usable[
                min(n - 1, round(i * n / n_bins))
            ].elo_diff  # type: ignore[index]
            for i in range(n_bins + 1)
        }
    )
    if len(edges) < 2:
        edges = [usable[0].elo_diff, usable[-1].elo_diff]  # type: ignore[index]
    bin_points: list[tuple[float, float, int]] = []  # (x_rep, y, n)
    for i, (lo, hi) in enumerate(zip(edges[:-1], edges[1:])):
        # P2-2（review）：左闭右开、末桶右闭，无回退 —— 去重后的
        # 相邻边界不会重叠计数（sum(bins.n) == n 严格成立）。
        in_bin = [
            s
            for s in usable
            if lo <= s.elo_diff < hi  # type: ignore[operator]
            or (
                i == len(edges) - 2
                and s.elo_diff == hi  # type: ignore[operator]
            )
        ]
        if not in_bin:
            continue
        y = sum(1 for s in in_bin if s.outcome == "home") / len(in_bin)
        x = sum(s.elo_diff for s in in_bin) / len(in_bin)  # type: ignore[arg-type]
        bin_points.append((x, y, len(in_bin)))
    if not bin_points:
        return None
    steps = _isotonic_fit(
        [p[0] for p in bin_points], [p[1] for p in bin_points]
    )
    return {
        "n": n,
        "bins": [
            {"elo_diff_mean": round(x, 4), "home_win_rate": round(y, 6),
             "n": c}
            for x, y, c in bin_points
        ],
        "isotonic_steps": [
            {"elo_diff": round(x, 4), "fitted_home_win_rate": round(y, 6)}
            for x, y in steps
        ],
        "monotone_nonparametric": True,  # PAVA 输出天然非降
    }


# ---------------------------------------------------------------------------
# L3: CUSUM + SPC + 冻结告警
# ---------------------------------------------------------------------------


def daily_series(
    samples: list[SliceSample],
    *,
    min_n: int = DAILY_MIN_N,
) -> list[dict[str, Any]]:
    """逐日（resolved_day）命中率和 Brier 序列（按日升序）。

    P3-⑥（review）：低于 ``min_n`` 样本的日仍输出统计（透明），
    但下游 CUSUM/SPC 会跳过它们（见 cusum_changepoints /
    spc_control_limits 的 n 过滤）；报告 ``l3.daily_min_n`` 注明。
    """
    by_day: dict[str, list[SliceSample]] = {}
    for s in samples:
        by_day.setdefault(s.resolved_day, []).append(s)
    return [
        {
            "day": day,
            "n": len(rows),
            "below_min_n": len(rows) < min_n,
            "hit_rate": sum(1 for s in rows if s.outcome == s.selected)
            / len(rows),
            "brier_mean": sum(s.brier for s in rows) / len(rows),
        }
        for day, rows in sorted(by_day.items())
    ]


def cusum_changepoints(
    series: list[dict[str, Any]],
    metric: str,
    *,
    k_sigma: float = CUSUM_K_SIGMA,
    h_sigma: float = CUSUM_H_SIGMA,
    min_n: int = DAILY_MIN_N,
) -> dict[str, Any] | None:
    """双侧 CUSUM 换点检测（日级聚合序列）。

    注意（P3-③，review）：in-control 参数（mean/σ）由**全序列**
    估计 —— 若序列内存在真实漂移，均值被拉偏、σ 被放大，检测
    因此偏**保守**（换点检出偏晚/偏少）；这是有意权衡（避免
    把噪声当漂移），解读时结合 EWMA 控制限交叉看。
    低于 ``min_n`` 样本的日不参与估计与检测（P3-⑥）。
    """
    values = [row[metric] for row in series if row["n"] >= min_n]
    if len(values) < 3:
        return None
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    sigma = math.sqrt(var) if var > 0 else 0.0
    if sigma == 0:
        return {"metric": metric, "mean": round(mean, 6), "sigma": 0.0,
                "changepoints": []}
    k = k_sigma * sigma
    h = h_sigma * sigma
    cp_high: float = 0.0
    cp_low: float = 0.0
    changepoints: list[dict[str, Any]] = []
    for row in series:
        if row["n"] < min_n:
            continue
        v = row[metric]
        cp_high = max(0.0, cp_high + (v - mean) - k)
        cp_low = max(0.0, cp_low + (mean - v) - k)
        if cp_high >= h:
            changepoints.append(
                {"day": row["day"], "direction": "up", "value": round(v, 6)}
            )
            cp_high = 0.0
        elif cp_low >= h:
            changepoints.append(
                {"day": row["day"], "direction": "down", "value": round(v, 6)}
            )
            cp_low = 0.0
    return {
        "metric": metric,
        "mean": round(mean, 6),
        "sigma": round(sigma, 6),
        "k": round(k, 6),
        "h": round(h, 6),
        "changepoints": changepoints,
    }


def spc_control_limits(
    series: list[dict[str, Any]],
    metric: str,
    *,
    lam: float = EWMA_LAMBDA,
    control_sigma: float = EWMA_CONTROL_SIGMA,
    min_n: int = DAILY_MIN_N,
) -> dict[str, Any] | None:
    """EWMA ±3σ 控制图（live 逐日 Brier 的 SPC 控制限）。

    低于 ``min_n`` 样本的日不参与估计与监控（P3-⑥，review）。
    """
    values = [row[metric] for row in series if row["n"] >= min_n]
    if len(values) < 2:
        return None
    # 中心线：全序列均值（长期水平）；σ：逐次差分估计
    # （von Szily/MSSD：σ² = mean(diff²)/2）——对慢漂移稳健，
    # 漂移本身进入换点检测而不是被当作正常波动。平坦序列
    # （σ=0）时控制限退化为中心线本身（任何偏离都是告警）。
    m = sum(values) / len(values)
    if len(values) > 1:
        diffs_sq = [
            (values[i + 1] - values[i]) ** 2
            for i in range(len(values) - 1)
        ]
        sigma = math.sqrt(sum(diffs_sq) / len(diffs_sq) / 2)
    else:
        sigma = 0.0
    ewma = values[0]
    ewma_series: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    t = 0
    for row in series:
        if row["n"] < min_n:
            continue
        ewma = lam * row[metric] + (1 - lam) * ewma
        t += 1
        # EWMA 渐近方差：σ²·λ/(2−λ)·(1−(1−λ)²ᵗ)（意即 t 小时收紧）
        var_e = (
            sigma**2
            * lam
            / (2 - lam)
            * (1 - (1 - lam) ** (2 * t))
        )
        sigma_ewma_t = math.sqrt(var_e) if var_e > 0 else 0.0
        ucl_t = m + control_sigma * sigma_ewma_t
        lcl_t = m - control_sigma * sigma_ewma_t
        entry = {
            "day": row["day"],
            "ewma": round(ewma, 6),
            "ucl": round(ucl_t, 6),
            "lcl": round(lcl_t, 6),
        }
        ewma_series.append(entry)
        if ewma > ucl_t or ewma < lcl_t:
            violations.append(entry)
    sigma_ewma = sigma * math.sqrt(lam / (2 - lam))
    ucl = m + control_sigma * sigma_ewma
    lcl = m - control_sigma * sigma_ewma
    return {
        "metric": metric,
        "lambda": lam,
        "center_line": round(m, 6),
        "ucl": round(ucl, 6),
        "lcl": round(lcl, 6),
        "sigma": round(sigma, 6),
        "sigma_ewma": round(sigma_ewma, 6),
        "ewma_series": ewma_series,
        "violations": violations,
    }


def frozen_statistics_check(
    market_meta: list[SliceMarketMeta],
    *,
    as_of: str,
    window_days: int = 7,
    consecutive_days: int = FROZEN_CONSECUTIVE_DAYS,
    series: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """#548 P2 统计冻结告警。

    判定：以 as_of 为锚，回看 window_days 窗口内有比赛
    （kickoff 落在窗口内），但最近 consecutive_days 天
    resolved_at 零新增 → frozen_statistics 告警。
    """
    as_of_day = _day(as_of)
    resolved_days = sorted({_day(m.resolved_at) for m in market_meta})
    kickoff_days = sorted(
        {(m.kickoff or "")[:10] for m in market_meta} - {""}
    )
    # 最近有比赛日（kickoff <= as_of）
    past_kickoffs = [d for d in kickoff_days if d <= as_of_day]
    last_match_day = past_kickoffs[-1] if past_kickoffs else None
    last_resolved_day = resolved_days[-1] if resolved_days else None

    # 连续 N 天零新增 resolved：as_of 起（含）往前数
    # consecutive_days 天内没有任何 resolved day
    from datetime import datetime, timedelta

    anchor = datetime.strptime(as_of_day, "%Y-%m-%d")
    window_start = (anchor - timedelta(days=window_days)).strftime("%Y-%m-%d")
    frozen_start = (anchor - timedelta(days=consecutive_days - 1)).strftime(
        "%Y-%m-%d"
    )
    recent_resolved = [d for d in resolved_days if d >= frozen_start]
    matches_in_window = [
        d for d in kickoff_days if window_start <= d <= as_of_day
    ]
    frozen = bool(
        matches_in_window and not recent_resolved
    )
    return {
        "as_of": as_of_day,
        "frozen_statistics": frozen,
        "last_match_day": last_match_day,
        "last_resolved_day": last_resolved_day,
        "window_days": window_days,
        "consecutive_days_checked": consecutive_days,
        "matches_in_window": len(matches_in_window),
        "detail": (
            "zero new resolutions while matches exist in window (#548 P2)"
            if frozen
            else None
        ),
    }


# ---------------------------------------------------------------------------
# 引擎编排
# ---------------------------------------------------------------------------


@dataclass
class SliceAnalyzerConfig:
    """全部阈值参数集中于此（CLI 可覆盖，#551 设计要求）。"""

    calibration_buckets: int = CALIBRATION_BUCKETS
    flb_min_prob: float = FLB_MIN_PROB
    flb_max_prob: float = FLB_MAX_PROB
    flb_bands: int = FLB_BANDS
    elo_bins: int = ELO_DIFF_BINS
    cusum_k_sigma: float = CUSUM_K_SIGMA
    cusum_h_sigma: float = CUSUM_H_SIGMA
    ewma_lambda: float = EWMA_LAMBDA
    ewma_control_sigma: float = EWMA_CONTROL_SIGMA
    frozen_consecutive_days: int = FROZEN_CONSECUTIVE_DAYS
    frozen_window_days: int = 7

    def fingerprint_extra(self) -> dict[str, Any]:
        return {
            "calibration_buckets": self.calibration_buckets,
            "flb_min_prob": self.flb_min_prob,
            "flb_max_prob": self.flb_max_prob,
            "flb_bands": self.flb_bands,
            "elo_bins": self.elo_bins,
            "cusum_k_sigma": self.cusum_k_sigma,
            "cusum_h_sigma": self.cusum_h_sigma,
            "ewma_lambda": self.ewma_lambda,
            "ewma_control_sigma": self.ewma_control_sigma,
            "frozen_consecutive_days": self.frozen_consecutive_days,
            "frozen_window_days": self.frozen_window_days,
        }


def _warn(code: str, detail: str) -> dict[str, Any]:
    return {"code": code, "detail": detail}


def analyze(
    *,
    trader_db: str | Path,
    football_db: str | Path | None,
    as_of: str,
    config: SliceAnalyzerConfig | None = None,
) -> dict[str, Any]:
    """运行全套 L1/L2/L3 分析（只读、fail-open、零 LLM）。

    瞬态 sqlite 错误 → ``TraderDbReadError`` 上抛（CLI 层降级为
    非零退出码 / retryable）；结构缺失 → 指标 null + warnings。
    """
    cfg = config or SliceAnalyzerConfig()
    warnings: list[dict[str, Any]] = []
    samples, load_warnings = build_samples(trader_db, football_db, as_of=as_of)
    warnings.extend(load_warnings)
    try:
        market_meta = load_market_meta(trader_db)
    except TraderDbReadError:
        raise
    if not market_meta:
        warnings.append(_warn("market_meta_empty", "no market_resolutions"))

    l1_grouped = brier_decomposition(samples)
    if l1_grouped is None:
        warnings.append(_warn("l1_insufficient_samples", "no samples"))
    l1 = {
        "brier_decomposition": l1_grouped,
        "calibration": {
            outcome: calibration_curve(
                samples, outcome=outcome, buckets=cfg.calibration_buckets
            )
            for outcome in OUTCOMES
        },
        "confusion_matrix": confusion_matrix(samples),
    }

    flb = favorite_longshot_bias(
        samples,
        bands=cfg.flb_bands,
        min_prob=cfg.flb_min_prob,
        max_prob=cfg.flb_max_prob,
    )
    draw = draw_underestimation(samples)
    elo = elo_isotonic(samples)
    if elo is None:
        warnings.append(
            _warn(
                "elo_missing",
                "no PIT elo observations linked to samples; "
                "elo isotonic degraded",
            )
        )
    l2 = {
        "favorite_longshot_bias": flb,
        "draw_underestimation": draw,
        "elo_isotonic": elo,
    }

    series = daily_series(samples)
    l3 = {
        "daily_series": series,
        "cusum": {
            metric: cusum_changepoints(
                series,
                metric,
                k_sigma=cfg.cusum_k_sigma,
                h_sigma=cfg.cusum_h_sigma,
            )
            for metric in ("hit_rate", "brier_mean")
        },
        "spc": {
            "brier_mean": spc_control_limits(
                series,
                "brier_mean",
                lam=cfg.ewma_lambda,
                control_sigma=cfg.ewma_control_sigma,
            )
        },
        "frozen_statistics": frozen_statistics_check(
            market_meta,
            as_of=as_of,
            window_days=cfg.frozen_window_days,
            consecutive_days=cfg.frozen_consecutive_days,
        ),
    }

    return {
        "schema_id": SLICE_SCHEMA_ID,
        "as_of": as_of,
        "n_samples": len(samples),
        "market_ids": sorted(s.market_id for s in samples),
        "config": cfg.fingerprint_extra(),
        "warnings": warnings,
        "l1": l1,
        "l2": l2,
        "l3": {**l3, "daily_min_n": DAILY_MIN_N},
    }


def report_fingerprint(report: dict[str, Any]) -> str:
    """切片 fingerprint（幂等 skip 依据）。

    P1-1（review）：对 **config + sorted(market_ids) + as_of +
    n_samples** 联合哈希 —— 同参数不同样本集/不同分析时点的
    报告不再被误 skip，同数据面同时点的重复运行仍真幂等。
    """
    payload = {
        "config": report.get("config", {}),
        "market_ids": report.get("market_ids", []),
        "as_of": report.get("as_of"),
        "n_samples": report.get("n_samples"),
    }
    digest = sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()
    return f"sha256:{digest}"


def write_report(
    report: dict[str, Any],
    *,
    reports_dir: str | Path = DEFAULT_SLICE_REPORTS_DIR,
    run_id: str | None = None,
) -> dict[str, Any]:
    """落盘 slice-reports/<run>.json（幂等）。

    同 fingerprint 的既有报告（任意 run 名）→ idempotent skip
    （返回 skip 标记，不重写）。目录不存在则创建。写文件用
    O_EXCL 原子创建（P3-④，review：防 TOCTOU —— 创建即独占，
    重名 run 直接失败而不是覆盖/覆盖竞态）。
    """
    root = Path(reports_dir)
    root.mkdir(parents=True, exist_ok=True)
    fp = report_fingerprint(report)
    # 幂等：扫全目录既有报告的 fingerprint
    for existing_path in sorted(root.glob("*.json")):
        try:
            existing = json.loads(existing_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if existing.get("fingerprint") == fp and existing.get(
            "n_samples"
        ) == report.get("n_samples"):
            return {
                "written": False,
                "idempotent_skip": True,
                "path": str(existing_path),
                "fingerprint": fp,
            }
    if run_id is None:
        run_id = report.get("as_of", "run").replace(":", "").replace("-", "")
    report_out = dict(report)
    report_out["fingerprint"] = fp
    path = root / f"{run_id}.json"
    # P3-④：O_EXCL 原子创建（写临时 fd 后 rename 亦可，但独占
    # 创建直接拒绝重名 run，语义更简单）。
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o644)
    with os.fdopen(fd, "w") as fh:
        fh.write(
            json.dumps(
                report_out, indent=2, sort_keys=True, ensure_ascii=False
            )
            + "\n"
        )
    return {"written": True, "idempotent_skip": False, "path": str(path),
            "fingerprint": fp}


def run_slice_analyzer(
    *,
    trader_db: str | Path,
    football_db: str | Path | None,
    as_of: str,
    config: SliceAnalyzerConfig | None = None,
    reports_dir: str | Path = DEFAULT_SLICE_REPORTS_DIR,
    run_id: str | None = None,
    audit: bool = False,
) -> dict[str, Any]:
    """CLI 入口：analyze + 落盘（audit=True 时零落盘）。"""
    report = analyze(
        trader_db=trader_db, football_db=football_db, as_of=as_of,
        config=config,
    )
    if audit:
        return {
            "audit": True,
            "report": report,
            "write_result": None,
        }
    write = write_report(
        report, reports_dir=reports_dir, run_id=run_id
    )
    return {"audit": False, "report": report, "write_result": write}


__all__ = [
    "SLICE_SCHEMA_ID",
    "CALIBRATION_BUCKETS",
    "FLB_MIN_PROB",
    "FLB_MAX_PROB",
    "FLB_BANDS",
    "ELO_DIFF_BINS",
    "CUSUM_K_SIGMA",
    "CUSUM_H_SIGMA",
    "EWMA_LAMBDA",
    "EWMA_CONTROL_SIGMA",
    "FROZEN_CONSECUTIVE_DAYS",
    "L1_MIN_GROUP_N",
    "DAILY_MIN_N",
    "DEFAULT_SLICE_REPORTS_DIR",
    "TraderDbReadError",
    "SliceAnalyzerConfig",
    "SliceMarketMeta",
    "SliceSample",
    "analyze",
    "build_samples",
    "load_market_meta",
    "load_feature_observations",
    "brier_decomposition",
    "calibration_curve",
    "confusion_matrix",
    "favorite_longshot_bias",
    "draw_underestimation",
    "elo_isotonic",
    "daily_series",
    "cusum_changepoints",
    "spc_control_limits",
    "frozen_statistics_check",
    "report_fingerprint",
    "write_report",
    "run_slice_analyzer",
]
