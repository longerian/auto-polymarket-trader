"""Issue #110 Phase E: promotion dashboard metrics v2.

Promotion evaluation is upgraded from "30 samples + 60% hit-rate" to
an alpha proof (issue #110 §九):

- Forecast quality: Brier / Log Loss of the AI distribution.
- Market-relative skill: Brier Skill Score and log-loss improvement
  against the decision-time market q on the SAME samples, split into
  aligned / disagreement cohorts, plus realized alpha by forecast-edge
  bucket (do large claimed edges actually pay?).
- Trading quality: net P&L, ROI on staked risk, edge realization
  (realized per-stake return vs planned net edge) and max drawdown.
- 60% hit-rate is demoted to an auxiliary observation; sample
  thresholds gate statistical maturity only.
- History boundary (issue §十一): metrics consume ONLY v2 forecast
  samples that actually carry p_raw/p_calibrated — there is no legacy
  backfill path and historical p̂ is never fabricated.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal("0")
ONE = Decimal("1")
OUTCOMES = ("home", "draw", "away")

#: Forecast-edge bucket boundaries (p_top - q_top of the traded side).
_EDGE_BUCKETS: tuple[tuple[str, Decimal], ...] = (
    ("0.2+", Decimal("0.2")),
    ("0.1-0.2", Decimal("0.1")),
    ("0.05-0.1", Decimal("0.05")),
    ("0-0.05", ZERO),
)


@dataclass(frozen=True)
class ForecastSample:
    """One settled v2 forecast.

    R1 (PR #118 P0-5): ``selected_outcome`` is the DECISION-TIME
    pre-registered selection (frozen in the forecast ledger at Market
    Join, before the result is known). Edge-bucket attribution and
    realized alpha use it — never the ex-post winning outcome.
    """

    market_id: str
    selected_outcome: str
    outcome: str
    p_home: Decimal
    p_draw: Decimal
    p_away: Decimal
    q_home: Decimal
    q_draw: Decimal
    q_away: Decimal

    @property
    def p(self) -> dict[str, Decimal]:
        return {
            "home": self.p_home,
            "draw": self.p_draw,
            "away": self.p_away,
        }

    @property
    def q(self) -> dict[str, Decimal]:
        return {
            "home": self.q_home,
            "draw": self.q_draw,
            "away": self.q_away,
        }


@dataclass(frozen=True)
class TradingRecord:
    """One settled executed-ledger trade."""

    market_id: str
    realized_pnl: Decimal
    planned_net_edge: Decimal
    stake: Decimal


def _brier(probs: dict[str, Decimal], winning: str) -> Decimal:
    return sum(
        (
            (probs[o] - (ONE if o == winning else ZERO)) ** 2
            for o in OUTCOMES
        ),
        ZERO,
    )


def _log_loss(probs: dict[str, Decimal], winning: str) -> Decimal:
    p = max(probs[winning], Decimal("1e-12"))
    return -Decimal(str(math.log(float(p))))


def _dec(value: Decimal, places: str = "0.000001") -> Decimal:
    return value.quantize(Decimal(places))


def _top(probs: dict[str, Decimal]) -> str:
    return max(OUTCOMES, key=lambda o: probs[o])


def _bucket_label(edge: Decimal) -> str:
    return next(
        (name for name, floor in _EDGE_BUCKETS if edge >= floor), "0-0.05"
    )


def brier_skill_report(samples: Sequence[ForecastSample]) -> dict:
    """Forecast quality + market-relative skill + cohorts + buckets."""
    if not samples:
        return {
            "n": 0,
            "brier_ai": None,
            "brier_market": None,
            "brier_skill_score": None,
            "log_loss_ai": None,
            "log_loss_market": None,
            "log_loss_improvement": None,
            "cohorts": {},
            "buckets": {},
        }
    brier_ai = sum((_brier(s.p, s.outcome) for s in samples), ZERO)
    brier_mkt = sum((_brier(s.q, s.outcome) for s in samples), ZERO)
    ll_ai = sum((_log_loss(s.p, s.outcome) for s in samples), ZERO)
    ll_mkt = sum((_log_loss(s.q, s.outcome) for s in samples), ZERO)
    bss = (
        (brier_mkt - brier_ai) / brier_mkt if brier_mkt > ZERO else ZERO
    )
    cohorts: dict[str, dict] = {"aligned": {"n": 0}, "disagreement": {"n": 0}}
    for sample in samples:
        key = "aligned" if _top(sample.p) == _top(sample.q) else "disagreement"
        cohorts[key]["n"] += 1
        for field, value in (
            ("brier_ai", _brier(sample.p, sample.outcome)),
            ("brier_market", _brier(sample.q, sample.outcome)),
        ):
            cohorts[key][field] = cohorts[key].get(field, ZERO) + value
    buckets: dict[str, dict] = {}
    for sample in samples:
        # R1 (PR #118 P0-5): pre-registered, decision-time bucket
        # attribution. The claimed edge is p_calibrated[selected] −
        # q_mid[selected] where ``selected`` was frozen BEFORE the
        # result was known — the winning outcome can never influence
        # bucket membership.
        selected = sample.selected_outcome
        edge = sample.p[selected] - sample.q[selected]
        label = _bucket_label(edge)
        bucket = buckets.setdefault(
            label,
            {"n": 0, "realized_alpha": ZERO, "claimed_edge": ZERO,
             "brier_ai": ZERO},
        )
        bucket["n"] += 1
        bucket["claimed_edge"] += edge
        # realized alpha: per-stake realized return of the frozen
        # selection bought at its decision-time price q[selected]
        # (win -> 1 − q, lose -> −q); mean over the samples IN THIS
        # bucket (bucket-local denominator, risk-weighted per stake).
        payoff = ONE if selected == sample.outcome else ZERO
        bucket["realized_alpha"] += payoff - sample.q[selected]
        bucket["brier_ai"] += _brier(sample.p, sample.outcome)
    for bucket in buckets.values():
        bucket_n = bucket["n"]
        bucket["realized_alpha"] = str(_dec(bucket["realized_alpha"] / bucket_n))
        bucket["claimed_edge"] = str(_dec(bucket["claimed_edge"] / bucket_n))
        bucket["brier_ai"] = str(_dec(bucket["brier_ai"] / bucket_n))
    n = len(samples)
    return {
        "n": n,
        "brier_ai": str(_dec(brier_ai / n)),
        "brier_market": str(_dec(brier_mkt / n)),
        "brier_skill_score": str(_dec(bss)),
        "log_loss_ai": str(_dec(ll_ai / n)),
        "log_loss_market": str(_dec(ll_mkt / n)),
        "log_loss_improvement": str(_dec((ll_mkt - ll_ai) / n)),
        "cohorts": cohorts,
        "buckets": buckets,
    }


def trading_quality_report(records: Sequence[TradingRecord]) -> dict:
    """Net P&L / ROI / edge realization / drawdown."""
    if not records:
        return {
            "n": 0,
            "net_pnl": "0",
            "roi": None,
            "edge_realization": None,
            "max_drawdown": "0",
        }
    net = sum((r.realized_pnl for r in records), ZERO)
    stake = sum((r.stake for r in records), ZERO)
    roi = net / stake if stake > ZERO else ZERO
    running = ZERO
    peak = ZERO
    drawdown = ZERO
    for record in records:
        running += record.realized_pnl
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    realized_edge = sum(
        (r.realized_pnl / r.stake - r.planned_net_edge for r in records
         if r.stake > ZERO),
        ZERO,
    ) / len(records)
    return {
        "n": len(records),
        "net_pnl": str(_dec(net, "0.01")),
        "roi": str(_dec(roi)),
        "edge_realization": str(_dec(realized_edge)),
        "max_drawdown": str(_dec(drawdown, "0.01")),
    }


def promotion_report_v2(
    forecast_samples: Sequence[ForecastSample],
    trading_records: Sequence[TradingRecord],
    *,
    min_samples: int = 30,
) -> dict:
    """Promotion dashboard v2 (issue §9.4).

    Sample thresholds gate STATISTICAL MATURITY only — "30 samples"
    is never itself treated as a quality proof, and the 60% hit-rate
    is an auxiliary observation, not a gate.
    """
    skill = brier_skill_report(forecast_samples)
    trading = trading_quality_report(trading_records)
    # R2 (PR #118 P1-1): two clearly-named accuracy rates, never the
    # old ambiguous "is the selected outcome the AI top pick"
    # pseudo-hit-rate.
    n = len(forecast_samples)
    # top-1 FORECAST accuracy: does the model's most likely outcome
    # (deterministic stable tie-break) match the realized outcome?
    top1_hits = sum(1 for s in forecast_samples if _top(s.p) == s.outcome)
    # SELECTED trade hit rate: did the decision-time pre-registered
    # selection (frozen before the result) win?
    selected_hits = sum(
        1 for s in forecast_samples if s.selected_outcome == s.outcome
    )
    top1_rate = _dec(Decimal(top1_hits) / Decimal(n)) if n else None
    selected_rate = (
        _dec(Decimal(selected_hits) / Decimal(n)) if n else None
    )
    return {
        "forecast_quality": {
            "brier": skill["brier_ai"],
            "log_loss": skill["log_loss_ai"],
        },
        "market_relative_skill": {
            "brier_skill_score": skill["brier_skill_score"],
            "log_loss_improvement": skill["log_loss_improvement"],
            "cohorts": skill["cohorts"],
            "edge_buckets": skill["buckets"],
        },
        "trading_quality": trading,
        "maturity": {
            "samples": len(forecast_samples),
            "sufficient": len(forecast_samples) >= min_samples,
            "min_samples": min_samples,
        },
        # AUXILIARY observations only (issue §9.4: 60% 胜率降为辅助),
        # with the two definitions clearly separated (R2 P1-1)
        "top1_forecast_accuracy": {
            "rate": str(top1_rate) if top1_rate is not None else None,
            "n": n,
            "definition": "_top(p) == outcome",
        },
        "selected_trade_hit_rate": {
            "rate": str(selected_rate) if selected_rate is not None else None,
            "n": n,
            "definition": "selected_outcome == outcome",
        },
    }


_ = Iterable
