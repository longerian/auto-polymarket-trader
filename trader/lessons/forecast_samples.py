"""#446: 统一 settled-forecast 样本读取层（V1/V1L 域）。

域内经验提炼器（#302 domain_distiller）的样本源原本是 V2
forecast-ledger（``hindsight_v2._settled_v2_samples``）。V2 管线已于
2026-10-16 退休（#415/#418），新结算市场永远不会再有 V2 样本，提炼器
结构性饿死（drop reason ``resolved_but_no_v2_sample`` 100% 命中）。

本模块把样本域切换到仍活跃生产的数据面 —— 只读 ``trader.db``：

- ``research_runs``（v1.1.1 live 与 v1l-shadow 的研究产出都在这里），
  取 ``assessment_json`` 携带完整 ``forecast_probabilities``
  （home/draw/away）的记录；
- ``market_resolutions``（市场终局）join 计算结算字段。

字段口径对齐 V2 的 ``forecast_ledger`` settled 行（market_id /
decision_ts / selected_outcome / outcome / brier_score / provenance），
brier 沿用 ``trader.ledgers._brier`` 的定义（三结局 (p - actual)^2 之和）。

安全模型（与 domain_distiller 既有契约一致）：

- **只读**：``file:…?mode=ro`` URI 连接，绝不写入 trader.db；
- **fail-closed（瞬态）**：sqlite busy/locked/IO 错误抛
  ``TraderDbReadError``，由调用方降级为可重试 drop —— 绝不把一次
  瞬态故障误判成"没有样本"；
- **fail-closed（结构）**：表不存在（hermetic/空库）返回空集，绝不
  凭不可读证据宣称某个市场已结算或已采样；
- **PIT**：样本仅用于赛后归因（post-hoc attribution）与 lesson
  statement 提炼；lesson statement 的 market-blind 契约（#253）不
  受本层影响 —— 本层只提供 outcome/brier/decision_hit 等结算字段。
"""
from __future__ import annotations

import json
import math
import sqlite3
from hashlib import sha256
from pathlib import Path
from typing import Any

#: 三结局口径与 ``trader.ledgers.OUTCOMES`` 一致（本地常量，避免
#: 引入 LedgerStore 的连接副作用）。
OUTCOMES = ("home", "draw", "away")

#: 水位/消费记录里不再出现的旧 drop reason（#446 前的口径）。
LEGACY_RESOLVED_NO_SAMPLE_OUTCOME = (
    "dropped_permanent:resolved_but_no_v2_sample"
)


class TraderDbReadError(RuntimeError):
    """Transient trader.db read failure (sqlite busy / locked / I/O).

    Distinguishes a retryable outage from a permanent "no sample"
    verdict — same contract as the league-lookup precedent (#376).
    """


def _connect_ro(trader_db: str | Path) -> sqlite3.Connection:
    return sqlite3.connect(
        f"file:{Path(trader_db).resolve()}?mode=ro", uri=True
    )


def _is_missing_table(exc: sqlite3.Error) -> bool:
    """``no such table`` → structural absence (empty set), not outage.

    Note (P3-2, review): a future ``no such column`` schema drift is
    deliberately NOT treated as structural — it stays a transient
    ``TraderDbReadError`` (fail-safe: retries forever rather than
    silently claiming an empty domain). An ops-visible escalation
    belongs to the caller's monitoring, not this layer.
    """
    return "no such table" in str(exc).lower()


def _parse_probs(raw: Any) -> dict[str, float] | None:
    """assessment.forecast_probabilities → {home,draw,away} floats.

    Any missing key / non-finite value (NaN / inf — Python json
    parses bare ``NaN``/``Infinity`` literals) → None (not a usable
    sample — deterministic exclusion, never a guessed probability).
    """
    if not isinstance(raw, dict):
        return None
    probs: dict[str, float] = {}
    for outcome in OUTCOMES:
        value = raw.get(outcome)
        try:
            p = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(p):
            return None
        probs[outcome] = p
    return probs


def _brier(probs: dict[str, float], winning: str) -> float:
    """Multi-class Brier over the three outcomes (ledgers 口径).

    Rounded to 12 decimals — the ledgers writer stores Decimal; a raw
    float repr would leak ``0.0757999999999999``-style artifacts into
    the TEXT column (P3-1, review).
    """
    return round(
        sum(
            (probs[o] - (1.0 if o == winning else 0.0)) ** 2
            for o in OUTCOMES
        ),
        12,
    )


def _select_outcome(probs: dict[str, float]) -> str:
    """argmax（概率并列时按 home/draw/away 顺序取先者，确定性）."""
    return max(OUTCOMES, key=lambda o: probs[o])


def settled_forecast_samples(trader_db: str | Path) -> list[dict[str, Any]]:
    """Settled V1/V1L forecast rows from trader.db (read-only).

    Join ``research_runs`` (assessment carrying full
    ``forecast_probabilities``) with ``market_resolutions``; emit rows
    shaped like settled V2 ``forecast_ledger`` records:

    - ``market_id`` / ``decision_ts``（assessment 的 ``researched_at``
      优先，回退行 ``created_at``）；
    - ``selected_outcome``（forecast_probabilities argmax）；
    - ``outcome``（market_resolutions.winning_outcome）；
    - ``brier_score``（str，对齐 ledgers 的 TEXT 存储）；
    - ``decision_hit``（selected_outcome == outcome）；
    - ``provenance`` = {research_run_id, assessment_sha256} ——
      供 ``compute_pre_match_claim_ref`` 的哈希重算链路使用。

    Raises ``TraderDbReadError`` on transient sqlite failures.
    """
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_ro(trader_db)
        rows = conn.execute(
            """
            SELECT r.id, r.market_id, r.created_at, r.assessment_json,
                   m.winning_outcome
            FROM research_runs r
            JOIN market_resolutions m ON m.market_id = r.market_id
            ORDER BY r.market_id, r.id
            """
        ).fetchall()
    except sqlite3.Error as exc:
        if _is_missing_table(exc):
            return []
        raise TraderDbReadError(str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()

    samples: list[dict[str, Any]] = []
    for run_id, market_id, created_at, assessment_json, winning in rows:
        if winning not in OUTCOMES:
            continue
        try:
            assessment = json.loads(assessment_json)
        except (TypeError, json.JSONDecodeError):
            continue
        probs = _parse_probs(assessment.get("forecast_probabilities"))
        if probs is None:
            continue
        decision_ts = str(assessment.get("researched_at") or created_at)
        selected = _select_outcome(probs)
        samples.append(
            {
                "market_id": str(market_id),
                "decision_ts": decision_ts,
                "selected_outcome": selected,
                "outcome": str(winning),
                "brier_score": str(_brier(probs, str(winning))),
                "decision_hit": selected == str(winning),
                "forecast_probabilities": probs,
                "provenance": {
                    "research_run_id": str(run_id),
                    "assessment_sha256": (
                        "sha256:"
                        + sha256(str(assessment_json).encode()).hexdigest()
                    ),
                },
            }
        )
    return samples


def resolved_market_ids(trader_db: str | Path) -> set[str]:
    """Every market_id present in ``market_resolutions`` (read-only).

    Backs the #374/#446 drop-reason split: resolved upstream vs
    genuinely unresolved. Missing table → empty set (fail closed to
    ``not_settled``); transient sqlite failure → ``TraderDbReadError``.
    """
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_ro(trader_db)
        rows = conn.execute(
            "SELECT market_id FROM market_resolutions"
        ).fetchall()
    except sqlite3.Error as exc:
        if _is_missing_table(exc):
            return set()
        raise TraderDbReadError(str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()
    return {str(row[0]) for row in rows}


__all__ = [
    "OUTCOMES",
    "TraderDbReadError",
    "LEGACY_RESOLVED_NO_SAMPLE_OUTCOME",
    "settled_forecast_samples",
    "resolved_market_ids",
]
