"""Issue #110 Phase E: promotion dashboard metrics v2.

Acceptance (issue #110 §9, §十二-10):

- Forecast quality: Brier, Log Loss (market-relative skill: Brier
  Skill Score vs market q, log-loss improvement, aligned/disagreement
  grouping, edge-bucket realized alpha).
- Trading quality: net P&L, ROI, edge realization, drawdown.
- 60% hit-rate demoted to an auxiliary observation; sample thresholds
  only gate statistical maturity, never "30 samples = proven".
- History boundary: no fabricated historical p̂ — metrics only ever
  consume v2 ledger samples that actually carry p_raw.
"""

from decimal import Decimal

import pytest

from trader.promotion_metrics_v2 import (
    ForecastSample,
    TradingRecord,
    brier_skill_report,
    promotion_report_v2,
    trading_quality_report,
)


def _sample(
    *,
    market_id="m-1",
    p=Decimal("0.6"),
    q=Decimal("0.5"),
    outcome="home",
) -> ForecastSample:
    # R1 (PR #118 P0-5): samples carry the decision-time frozen
    # selected_outcome; default fixture selects home pre-registration.
    return ForecastSample(
        market_id=market_id,
        selected_outcome="home",
        outcome=outcome,
        p_home=Decimal("0.6") if p is None else p,
        p_draw=Decimal("0.3"),
        p_away=Decimal("0.1"),
        q_home=q,
        q_draw=Decimal("0.3"),
        q_away=Decimal("0.2"),
    )


def _win(sample: ForecastSample) -> ForecastSample:
    return sample


# --- forecast skill vs market --------------------------------------------------


def test_brier_report_beats_market_when_p_closer() -> None:
    # p=(0.9,0.05,0.05), q=(0.5,0.3,0.2), home wins: p is better
    samples = [
        ForecastSample(
            market_id="m-1",
            selected_outcome="home",
            outcome="home",
            p_home=Decimal("0.9"),
            p_draw=Decimal("0.05"),
            p_away=Decimal("0.05"),
            q_home=Decimal("0.5"),
            q_draw=Decimal("0.3"),
            q_away=Decimal("0.2"),
        )
    ]
    report = brier_skill_report(samples)
    assert report["brier_ai"] < report["brier_market"]
    assert Decimal(report["brier_skill_score"]) > 0
    assert Decimal(report["log_loss_ai"]) < Decimal(report["log_loss_market"])
    assert Decimal(report["log_loss_improvement"]) > 0


def test_aligned_vs_disagreement_cohorts_are_split() -> None:
    aligned = _sample(p=Decimal("0.6"), q=Decimal("0.55"))  # both favor home
    disagree = _sample(
        market_id="m-2",
        p=Decimal("0.25"),  # market favors home; AI favors... see below
        q=Decimal("0.35"),
        outcome="away",
    )
    report = brier_skill_report([aligned, disagree])
    assert set(report["cohorts"]) == {"aligned", "disagreement"}
    assert report["cohorts"]["aligned"]["n"] == 1
    assert report["cohorts"]["disagreement"]["n"] == 1


def test_edge_bucket_alpha_separates_big_edges() -> None:
    samples = [
        # large positive forecast edge, and it wins
        ForecastSample(
            market_id="m-1",
            selected_outcome="home",
            outcome="home",
            p_home=Decimal("0.8"),
            p_draw=Decimal("0.1"),
            p_away=Decimal("0.1"),
            q_home=Decimal("0.4"),
            q_draw=Decimal("0.3"),
            q_away=Decimal("0.3"),
        ),
        # near-zero edge sample
        ForecastSample(
            market_id="m-2",
            # pre-registered: edge engine picked draw (top of a flat
            # p distribution is a tie, so the selection is recorded
            # explicitly at decision time rather than derived)
            selected_outcome="draw",
            outcome="draw",
            p_home=Decimal("0.34"),
            p_draw=Decimal("0.33"),
            p_away=Decimal("0.33"),
            q_home=Decimal("0.34"),
            q_draw=Decimal("0.33"),
            q_away=Decimal("0.33"),
        ),
    ]
    report = brier_skill_report(samples)
    assert "buckets" in report
    big = report["buckets"]["0.2+"]
    assert big["n"] == 1
    assert Decimal(big["realized_alpha"]) > 0


# --- trading quality --------------------------------------------------------------


def _trade(pnl: str, edge="0.05") -> TradingRecord:
    return TradingRecord(
        market_id="m",
        realized_pnl=Decimal(pnl),
        planned_net_edge=Decimal(edge),
        stake=Decimal("10"),
    )


def test_trading_quality_net_pnl_roi_drawdown() -> None:
    records = [_trade("5"), _trade("-2"), _trade("1")]
    report = trading_quality_report(records)
    assert Decimal(report["net_pnl"]) == Decimal("4")
    assert Decimal(report["roi"]) == pytest.approx(
        Decimal("4") / Decimal("30"), abs=Decimal("0.000001")
    )
    # drawdown from the running pnl series 5 -> 3 -> 4
    assert Decimal(report["max_drawdown"]) == Decimal("2")


def test_trading_quality_edge_realization() -> None:
    records = [_trade("1.00", edge="0.10")]
    report = trading_quality_report(records)
    # realized edge per stake vs planned edge
    assert Decimal(report["edge_realization"]) == pytest.approx(
        Decimal("1.00") / Decimal("10") - Decimal("0.10"),
        abs=Decimal("0.000001"),
    )


# --- promotion report --------------------------------------------------------------


def test_promotion_report_hits_all_required_dimensions() -> None:
    samples = [
        _sample(),
        _sample(market_id="m-2", outcome="draw"),
    ]
    trades = [_trade("3"), _trade("-1")]
    report = promotion_report_v2(samples, trades, min_samples=2)
    for key in (
        "forecast_quality",
        "market_relative_skill",
        "trading_quality",
        "maturity",
        "top1_forecast_accuracy",
        "selected_trade_hit_rate",
    ):
        assert key in report
    # 60% hit-rate is AUXILIARY, not a gate; R2 (PR #118 P1-1): the
    # ambiguous "hit_rate" key is GONE — two clearly-defined rates
    assert "hit_rate" not in report
    for key in ("top1_forecast_accuracy", "selected_trade_hit_rate"):
        assert "gate" not in report[key] or report[key]["gate"] is None
    # sample threshold only marks statistical maturity
    assert report["maturity"]["samples"] == 2
    assert report["maturity"]["sufficient"] is True


def test_r2_hit_rates_use_correct_definitions() -> None:
    # R2 (PR #118 P1-1): top-1 forecast accuracy is _top(p)==outcome;
    # selected trade hit rate is selected_outcome==outcome. Fixture:
    # p_top=home; sample 1 selected home and home won (both hit);
    # sample 2 selected home but draw won (top-1 miss AND trade miss).
    samples = [
        _sample(),
        _sample(market_id="m-2", outcome="draw"),
    ]
    report = promotion_report_v2(samples, [])
    assert report["top1_forecast_accuracy"]["rate"] == "0.500000"
    assert report["selected_trade_hit_rate"]["rate"] == "0.500000"

    # divergence case: model top is home, the PRE-REGISTERED selection
    # is away (best net edge), home wins -> top-1 hit, trade miss.
    diverged = ForecastSample(
        market_id="m-3",
        selected_outcome="away",
        outcome="home",
        p_home=Decimal("0.6"),
        p_draw=Decimal("0.3"),
        p_away=Decimal("0.1"),
        q_home=Decimal("0.5"),
        q_draw=Decimal("0.3"),
        q_away=Decimal("0.2"),
    )
    report = promotion_report_v2([diverged], [])
    assert report["top1_forecast_accuracy"]["rate"] == "1.000000"
    assert report["selected_trade_hit_rate"]["rate"] == "0.000000"


def test_promotion_report_flags_insufficient_maturity_without_failing_skill() -> None:
    report = promotion_report_v2([_sample()], [], min_samples=30)
    assert report["maturity"]["sufficient"] is False
    assert report["maturity"]["samples"] == 1
    # still computes skill metrics — measurement never blocked
    assert "brier_skill_score" in report["market_relative_skill"]


def test_no_fabricated_history_is_required_or_implied() -> None:
    from trader import promotion_metrics_v2

    # no legacy ingestion/backfill entry point exists on the module
    public = [n for n in dir(promotion_metrics_v2) if not n.startswith("_")]
    assert not any(
        "legacy" in n or "historical" in n or "backfill" in n for n in public
    )
    # inputs are strictly v2 sample dataclasses carrying real p values
    import inspect

    sig = inspect.signature(promotion_metrics_v2.promotion_report_v2)
    assert "forecast_samples" in sig.parameters
