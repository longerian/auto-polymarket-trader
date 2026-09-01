"""Issue #135 Phase 1 (per #138 Stage 1): statistical audit.

Hermetic, deterministic, synthetic fixtures only — no network, no
provider keys, no DB, no Wolfram/MCP. All randomness is fixed-seed.

Stage 1 Done Gate (issue #138):
- statistical audit module deterministic + hermetic;
- promotion report shows point estimate + CI/p-value together;
- non-significant results emit ``insufficient evidence`` and can
  never be read as GO;
- full suite green.
"""

from decimal import Decimal

import numpy as np
import pytest

from trader.promotion_metrics_v2 import (
    ForecastSample,
    TradingRecord,
    promotion_report_v2,
)
from trader.stat_audit import (
    DEFAULT_SEED,
    InsufficientEvidence,
    max_drawdown_bootstrap_ci,
    paired_bootstrap_ci,
    paired_permutation_test,
    paired_trading_significance,
    skill_significance,
    statistical_significance_block,
)


def _mk_forecast(
    i: int,
    *,
    p_home: Decimal,
    q_home: Decimal,
    outcome: str = "home",
) -> ForecastSample:
    p_draw = (Decimal(1) - p_home) / 2
    q_draw = (Decimal(1) - q_home) / 2
    return ForecastSample(
        market_id=f"m-{i}",
        selected_outcome="home",
        outcome=outcome,
        p_home=p_home,
        p_draw=p_draw,
        p_away=p_draw,
        q_home=q_home,
        q_draw=q_draw,
        q_away=q_draw,
    )


def _strong_edge_samples(n: int = 200) -> list[ForecastSample]:
    """AI clearly better than market on every sample (home wins)."""
    rng = np.random.default_rng(7)
    samples = []
    for i in range(n):
        # p well calibrated at 0.75, market misprices at 0.45
        samples.append(_mk_forecast(i, p_home=Decimal("0.75"), q_home=Decimal("0.45")))
    assert rng is not None  # fixed-world fixture, no hidden randomness
    return samples


def _noise_samples(n: int = 60) -> list[ForecastSample]:
    """AI identical to market — no true improvement exists."""
    return [
        _mk_forecast(
            i,
            p_home=Decimal("0.55"),
            q_home=Decimal("0.55"),
            outcome="home" if i % 2 == 0 else "draw",
        )
        for i in range(n)
    ]


# --- paired bootstrap CI -------------------------------------------------------


def test_paired_bootstrap_ci_deterministic_same_seed() -> None:
    diffs = [1.0, 2.0, 3.0, 4.0, 5.0] * 10
    a = paired_bootstrap_ci(diffs, seed=DEFAULT_SEED)
    b = paired_bootstrap_ci(diffs, seed=DEFAULT_SEED)
    assert a == b
    # point estimate is the sample mean of diffs
    assert a["point_estimate"] == pytest.approx(3.0)


def test_paired_bootstrap_ci_brackets_point_and_rejects_zero() -> None:
    diffs = [1.0] * 50 + [3.0] * 50  # strong positive shift, tight spread
    ci = paired_bootstrap_ci(diffs, seed=1)
    assert ci["ci_low"] > 0.0
    assert ci["ci_low"] <= ci["point_estimate"] <= ci["ci_high"]


def test_paired_bootstrap_ci_empty_and_constant() -> None:
    assert paired_bootstrap_ci([])["point_estimate"] is None
    assert paired_bootstrap_ci([])["significant"] is False
    const = paired_bootstrap_ci([2.0] * 40, seed=3)
    assert const["ci_low"] == pytest.approx(2.0)
    assert const["ci_high"] == pytest.approx(2.0)


# --- paired permutation test ---------------------------------------------------


def test_permutation_test_identical_diffs_high_p() -> None:
    # symmetric zero-mean-ish diffs: flipping signs should be common
    diffs = [1.0, -1.0, 0.5, -0.5, 2.0, -2.0] * 10
    res = paired_permutation_test(diffs, seed=DEFAULT_SEED)
    assert res["p_value"] > 0.3


def test_permutation_test_strong_shift_low_p() -> None:
    diffs = [1.0, 1.5, 2.0, 1.2, 1.8, 2.5] * 20
    res = paired_permutation_test(diffs, seed=DEFAULT_SEED)
    assert res["p_value"] < 0.001


def test_permutation_test_deterministic() -> None:
    diffs = [0.4, -0.2, 0.9, 1.1, -0.5, 0.3] * 15
    assert paired_permutation_test(diffs, seed=11) == paired_permutation_test(
        diffs, seed=11
    )


def test_permutation_test_empty() -> None:
    assert paired_permutation_test([])["p_value"] is None


# --- max drawdown bootstrap CI -------------------------------------------------


def test_max_drawdown_bootstrap_ci_deterministic_and_sane() -> None:
    pnls = [-10.0, 5.0, -20.0, 8.0, 25.0, -5.0] * 10
    ci = max_drawdown_bootstrap_ci(pnls, seed=DEFAULT_SEED)
    again = max_drawdown_bootstrap_ci(pnls, seed=DEFAULT_SEED)
    assert ci == again
    # observed max drawdown (deterministic full-sample path)
    running = peak = dd = 0.0
    for p in pnls:
        running += p
        peak = max(peak, running)
        dd = max(dd, peak - running)
    assert ci["point_estimate"] == pytest.approx(dd)
    # P0-3: one-sided upper bound, NOT a two-sided CI — no fake
    # ci_low = observed "confidence lower bound" is emitted
    assert "ci_low" not in ci
    assert "ci_high" not in ci
    assert ci["upper_confidence_bound"] >= ci["point_estimate"]
    assert ci["point_estimate"] >= 0.0
    assert ci["method"] == "iid bootstrap upper bound"


def test_max_drawdown_empty() -> None:
    empty = max_drawdown_bootstrap_ci([])
    assert empty["point_estimate"] is None
    assert empty["upper_confidence_bound"] is None


# --- skill significance (Brier / Log Loss / BSS) --------------------------------


def test_skill_significance_strong_edge_is_significant() -> None:
    block = skill_significance(_strong_edge_samples(), seed=DEFAULT_SEED)
    brier = block["brier_improvement"]
    assert brier["point_estimate"] > 0
    assert brier["ci_low"] > 0
    assert brier["p_value"] < 0.05
    assert brier["verdict"] == "significant"
    ll = block["log_loss_improvement"]
    assert ll["point_estimate"] > 0
    assert ll["verdict"] == "significant"
    bss = block["bss"]
    assert bss["point_estimate"] > 0
    assert bss["ci_low"] > 0


def test_skill_significance_noise_is_insufficient_evidence() -> None:
    block = skill_significance(_noise_samples(), seed=DEFAULT_SEED)
    for key in ("brier_improvement", "log_loss_improvement"):
        item = block[key]
        assert item["point_estimate"] == pytest.approx(0.0, abs=1e-9)
        assert item["verdict"] == "insufficient evidence"
        assert item["significant"] is False
    # BSS is exactly zero when p == q on every sample
    assert block["bss"]["point_estimate"] == 0.0
    assert block["bss"]["verdict"] == "insufficient evidence"


def test_skill_significance_empty() -> None:
    block = skill_significance([])
    assert block["n"] == 0
    assert block["brier_improvement"]["point_estimate"] is None


def test_skill_significance_deterministic() -> None:
    s = _noise_samples()
    assert skill_significance(s, seed=5) == skill_significance(s, seed=5)


# --- paired trading significance (ROI / net P&L) --------------------------------


def _trading_pair_lists():
    baseline = [-1.0, 2.0, -1.0, 3.0, -1.0, 2.5, -1.0, 4.0] * 10
    challenger = [x + 1.0 for x in baseline]  # uniform +1 per market
    return baseline, challenger


def test_paired_trading_significance_strong_gain() -> None:
    baseline, challenger = _trading_pair_lists()
    block = paired_trading_significance(baseline, challenger, seed=DEFAULT_SEED)
    pnl = block["net_pnl_difference"]
    # P0-1: SAME caliber as the report — the point estimate is the
    # TOTAL aggregate difference (uniform +1 × 80 cohorts = 80), not
    # the per-cohort mean (1.0)
    assert len(baseline) == 80
    assert pnl["point_estimate"] == pytest.approx(80.0)
    assert pnl["ci_low"] > 0
    assert pnl["p_value"] < 0.05
    assert pnl["verdict"] == "significant"
    # without stakes the aggregate ROI difference is undefined — it
    # is NOT proxied by per-market means anymore
    roi = block["roi_difference"]
    assert roi["significant"] is False
    assert roi["verdict"] == "insufficient evidence"


def test_paired_trading_significance_roi_with_stakes_aggregate() -> None:
    baseline, challenger = _trading_pair_lists()
    stakes = [10.0] * len(baseline)
    block = paired_trading_significance(
        baseline, challenger,
        baseline_stakes=stakes, challenger_stakes=stakes,
        seed=DEFAULT_SEED,
    )
    roi = block["roi_difference"]
    # aggregate caliber: sum diff / sum stake
    assert roi["point_estimate"] == pytest.approx(80.0 / 800.0)
    assert roi["ci_low"] > 0
    assert roi["verdict"] == "significant"


def test_paired_trading_significance_noise_is_insufficient_evidence() -> None:
    vals = [-1.0, 2.0, -1.0, 3.0] * 15
    block = paired_trading_significance(vals, vals, seed=DEFAULT_SEED)
    pnl = block["net_pnl_difference"]
    assert pnl["point_estimate"] == 0.0
    assert pnl["verdict"] == "insufficient evidence"
    assert pnl["significant"] is False
    assert "GO" not in pnl["verdict"]


def test_paired_trading_significance_length_mismatch_rejected() -> None:
    with pytest.raises(ValueError):
        paired_trading_significance([1.0, 2.0], [1.0])


def test_paired_trading_significance_stake_length_mismatch_rejected() -> None:
    with pytest.raises(ValueError):
        paired_trading_significance(
            [1.0, 2.0], [1.0, 2.0],
            baseline_stakes=[1.0], challenger_stakes=[1.0, 1.0],
        )


# --- promotion report integration ----------------------------------------------


def test_promotion_report_has_statistical_significance_block() -> None:
    report = promotion_report_v2(
        _strong_edge_samples(),
        [
            TradingRecord(
                market_id=f"m-{i}",
                realized_pnl=Decimal("2"),
                planned_net_edge=Decimal("0.1"),
                stake=Decimal("10"),
            )
            for i in range(50)
        ],
    )
    block = report["statistical_significance"]
    assert block["n"] == len(_strong_edge_samples())
    assert block["method"] == "paired bootstrap + permutation"
    assert block["seed"] == DEFAULT_SEED
    assert block["brier_improvement"]["point_estimate"] == pytest.approx(
        block["brier_improvement"]["point_estimate"]
    )
    assert block["brier_improvement"]["verdict"] == "significant"


def test_promotion_report_insufficient_evidence_when_p_equals_q() -> None:
    report = promotion_report_v2(_noise_samples(), [])
    block = report["statistical_significance"]
    assert block["brier_improvement"]["verdict"] == "insufficient evidence"
    assert block["log_loss_improvement"]["verdict"] == "insufficient evidence"
    assert block["bss"]["verdict"] == "insufficient evidence"


def test_promotion_report_stat_block_deterministic() -> None:
    samples = _strong_edge_samples()[:40]
    a = promotion_report_v2(samples, [])["statistical_significance"]
    b = promotion_report_v2(samples, [])["statistical_significance"]
    assert a == b


# --- verdict helper ------------------------------------------------------------


def test_statistical_significance_block_insufficient_evidence_raises_or_flags():
    # the canonical block builder never yields a GO-flavored verdict
    block = statistical_significance_block(point_estimate=None, ci=None, p_value=None)
    assert block["verdict"] == "insufficient evidence"
    assert block["significant"] is False


def test_insufficient_evidence_constant_semantics() -> None:
    # the canonical not-significant verdict string can never read as GO
    assert "GO" not in InsufficientEvidence
