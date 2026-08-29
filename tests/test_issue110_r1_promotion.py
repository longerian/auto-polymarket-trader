"""R1 review (PR #118) regression: promotion metrics hindsight leakage.

P0-5: edge buckets used the FINAL winning outcome to compute
p[outcome] − q[outcome] (selecting the outcome after seeing the
result), and ``realized_alpha`` divided by the GLOBAL n instead of
the bucket n while being defined as a cumulative probability gap.

Fixed contract (pre-registered, decision-time):
- every sample carries a ``selected_outcome`` frozen BEFORE the
  result is known (the decision-time selected/traded outcome);
- bucket attribution = p_calibrated[selected] − q_mid[selected], and
  it can never change after the winning outcome is revealed;
- realized_alpha = per-stake realized return of the frozen selection
  at its decision-time price: mean((1 if selected won else 0) −
  q[selected]) over the samples IN that bucket (bucket-local
  denominator).
"""

from __future__ import annotations

from decimal import Decimal

from trader.promotion_metrics_v2 import (
    ForecastSample,
    brier_skill_report,
    promotion_report_v2,
)


def _sample(
    *,
    selected="home",
    winning="home",
    p_home="0.6", p_draw="0.3", p_away="0.1",
    q_home="0.5", q_draw="0.3", q_away="0.2",
    market="m-001",
):
    return ForecastSample(
        market_id=market,
        selected_outcome=selected,
        outcome=winning,
        p_home=Decimal(p_home), p_draw=Decimal(p_draw), p_away=Decimal(p_away),
        q_home=Decimal(q_home), q_draw=Decimal(q_draw), q_away=Decimal(q_away),
    )


def test_bucket_attribution_uses_decision_time_selected_outcome() -> None:
    # selected=home with edge p-q = 0.1 -> bucket "0.1-0.2", regardless
    # of who ends up winning
    for winning in ("home", "draw", "away"):
        report = brier_skill_report([_sample(selected="home", winning=winning)])
        assert set(report["buckets"]) == {"0.1-0.2"}, report["buckets"]


def test_winning_outcome_does_not_change_bucket_attribution() -> None:
    # Same decision-time data; only the revealed result differs.
    # Bucket attribution (and claimed edge) must be identical.
    a = brier_skill_report([_sample(selected="away", winning="home")])
    b = brier_skill_report([_sample(selected="away", winning="away")])
    assert set(a["buckets"]) == set(b["buckets"])
    for label in a["buckets"]:
        assert a["buckets"][label]["n"] == b["buckets"][label]["n"]
        assert a["buckets"][label]["claimed_edge"] == (
            b["buckets"][label]["claimed_edge"]
        )


def test_realized_alpha_uses_frozen_selection_execution_price() -> None:
    # selected=home at q=0.5; wins -> per-stake return 1-0.5=+0.5;
    # loses -> 0-0.5=-0.5. Two samples in the same bucket.
    samples = [
        _sample(selected="home", winning="home", market="m-1"),
        _sample(selected="home", winning="away", market="m-2"),
    ]
    report = brier_skill_report(samples)
    bucket = report["buckets"]["0.1-0.2"]
    assert bucket["n"] == 2
    assert Decimal(bucket["realized_alpha"]) == Decimal("0")


def test_realized_alpha_denominator_is_bucket_n_not_global_n() -> None:
    # one high-edge sample (bucket 0.1-0.2) + two low-edge samples
    # (bucket 0-0.05); bucket metrics must not be diluted by global n
    samples = [
        _sample(selected="home", winning="home",
                p_home="0.6", q_home="0.5", market="m-1"),
        _sample(selected="home", winning="home",
                p_home="0.52", q_home="0.5", market="m-2"),
        _sample(selected="home", winning="home",
                p_home="0.52", q_home="0.5", market="m-3"),
    ]
    report = brier_skill_report(samples)
    high = report["buckets"]["0.1-0.2"]
    assert high["n"] == 1
    # per-stake: won at q=0.5 -> +0.5 (not +0.5/3)
    assert Decimal(high["realized_alpha"]) == Decimal("0.5")


def test_promotion_report_exposes_preselected_outcome_skill() -> None:
    report = promotion_report_v2(
        [_sample(selected="away", winning="away")], []
    )
    buckets = report["market_relative_skill"]["edge_buckets"]
    assert buckets["0-0.05"]["n"] == 1  # away: p=0.1 q=0.2 -> -0.1
    # negative claimed edge still records the sample (shadow data)


def test_sample_requires_selected_outcome() -> None:
    import dataclasses

    fields = {f.name for f in dataclasses.fields(ForecastSample)}
    assert "selected_outcome" in fields
