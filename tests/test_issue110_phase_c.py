"""Issue #110 Phase C: calibration provenance, conservative blending,
config-driven fractional-Kelly sizing.

Acceptance (issue #110 §三/§七):

- Every forecast records provenance: model, prompt_hash,
  config_revision, research schema version, calibration_version,
  p_raw and p_calibrated (identity/absent must be explicit, never
  silently faked).
- Early-stage conservative blend:
  ``p_trade = λ * p_calibrated + (1 - λ) * q_mid`` with λ a
  deterministic config, never model-decided.
- Raw LLM probabilities never drive full Kelly; fractional Kelly:
  ``kelly_fraction = (p_trade - entry_cost) / (1 - entry_cost)``,
  ``sized_fraction = kelly_fraction * kelly_discount``;
  ``net_edge <= 0 -> size = 0``; all parameters config-driven.
"""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from trader.calibration import (
    ForecastProvenance,
    IdentityCalibrator,
    blend_p_trade,
)
from trader.sizing_v2 import SizingConfigV2, fractional_kelly_fraction, size_order_v2

# --- provenance ---------------------------------------------------------------


def test_forecast_provenance_is_complete_and_explicit() -> None:
    provenance = ForecastProvenance(
        model="zai/glm-5.2",
        prompt_hash="sha256:aa",
        config_revision="fcb3f3b",
        research_schema_version=2,
        calibration_version="identity-v0",
    )
    payload = provenance.to_payload()
    assert payload == {
        "model": "zai/glm-5.2",
        "prompt_hash": "sha256:aa",
        "config_revision": "fcb3f3b",
        "research_schema_version": 2,
        "calibration_version": "identity-v0",
        # R4 dispatch-lineage / snapshot-identity fields (optional)
        "requested_model": None,
        "dispatch_id": None,
        "attempt": None,
        "fallback_used": False,
        "market_snapshot_id": None,
        # R5 (PR #118 P1-4): repo code revision kept as its OWN field
        # (config_revision is the strategy_v2 config hash)
        "code_revision": None,
        # #236 P2-3: truthful research regime from the delegation receipt
        "research_regime": None,
    }


def test_forecast_provenance_requires_all_fields() -> None:
    with pytest.raises(ValidationError):
        ForecastProvenance(
            model="m",
            prompt_hash="h",
            config_revision="c",
            research_schema_version=2,
            calibration_version="",  # empty = not explicit
        )


def test_identity_calibrator_is_explicit_not_fake() -> None:
    calibrator = IdentityCalibrator()
    assert calibrator.version == "identity-v0"
    p = {"home": Decimal("0.5"), "draw": Decimal("0.3"), "away": Decimal("0.2")}
    calibrated = calibrator.calibrate(p)
    assert calibrated == p
    assert calibrator.description  # explicit marker string


# --- conservative blending ------------------------------------------------------


def test_blend_p_trade_is_deterministic_lambda_blend() -> None:
    p_cal = Decimal("0.6")
    q_mid = Decimal("0.5")
    lam = Decimal("0.25")
    blended = blend_p_trade(p_cal, q_mid, lam)
    assert blended == pytest.approx(
        Decimal("0.25") * Decimal("0.6") + Decimal("0.75") * Decimal("0.5"),
        abs=Decimal("0.000001"),
    )


def test_blend_lambda_must_be_unit_fraction() -> None:
    with pytest.raises(ValueError):
        blend_p_trade(Decimal("0.6"), Decimal("0.5"), Decimal("1.5"))
    with pytest.raises(ValueError):
        blend_p_trade(Decimal("0.6"), Decimal("0.5"), Decimal("-0.1"))


def test_blend_result_stays_in_unit_interval() -> None:
    assert blend_p_trade(Decimal("1"), Decimal("0"), Decimal("0.5")) == Decimal("0.5")
    assert blend_p_trade(Decimal("0"), Decimal("1"), Decimal("0.5")) == Decimal("0.5")


# --- fractional Kelly sizing ------------------------------------------------------


def test_sizing_config_defaults_are_conservative() -> None:
    config = SizingConfigV2()
    assert 0 < config.kelly_discount <= 1
    assert config.min_net_edge > 0


def test_zero_size_when_net_edge_nonpositive() -> None:
    config = SizingConfigV2(kelly_discount=Decimal("0.25"))
    assert fractional_kelly_fraction(
        p_trade=Decimal("0.50"), entry_cost=Decimal("0.50"), config=config
    ) == Decimal("0")
    assert fractional_kelly_fraction(
        p_trade=Decimal("0.40"), entry_cost=Decimal("0.50"), config=config
    ) == Decimal("0")


def test_fractional_kelly_formula() -> None:
    config = SizingConfigV2(
        kelly_discount=Decimal("0.25"), min_net_edge=Decimal("0.01")
    )
    p_trade = Decimal("0.60")
    entry_cost = Decimal("0.52")
    fraction = fractional_kelly_fraction(
        p_trade=p_trade, entry_cost=entry_cost, config=config
    )
    expected = (p_trade - entry_cost) / (1 - entry_cost) * Decimal("0.25")
    assert fraction == pytest.approx(expected, abs=Decimal("0.000001"))


def test_full_kelly_is_never_reachable_raw_probabilities_only() -> None:
    # even a perfect raw-looking p=0.99 with cheap ask stays discounted
    config = SizingConfigV2(kelly_discount=Decimal("0.25"))
    fraction = fractional_kelly_fraction(
        p_trade=Decimal("0.99"), entry_cost=Decimal("0.10"), config=config
    )
    assert fraction < Decimal("1")
    assert fraction == pytest.approx(
        (Decimal("0.99") - Decimal("0.10")) / Decimal("0.90") * Decimal("0.25"),
        abs=Decimal("0.000001"),
    )


def test_size_order_v2_respects_risk_caps_and_min_size() -> None:
    config = SizingConfigV2(
        kelly_discount=Decimal("0.25"),
        min_net_edge=Decimal("0.01"),
        max_loss_fraction=Decimal("0.01"),
    )
    order = size_order_v2(
        p_trade=Decimal("0.60"),
        entry_cost=Decimal("0.52"),
        equity=Decimal("1000"),
        config=config,
        min_size=Decimal("1"),
        tick_size=Decimal("0.01"),
    )
    assert order is not None
    fraction = (Decimal("0.60") - Decimal("0.52")) / Decimal("0.48") * Decimal("0.25")
    max_loss = min(fraction, config.max_loss_fraction)
    # effective loss fraction must not exceed the cap
    assert order.max_loss <= equity_budget(max_loss, Decimal("1000"))
    assert order.size >= Decimal("1")


def equity_budget(fraction: Decimal, equity: Decimal) -> Decimal:
    return fraction * equity


def test_size_order_v2_returns_none_when_below_min_size() -> None:
    config = SizingConfigV2(
        kelly_discount=Decimal("0.25"), min_net_edge=Decimal("0.01")
    )
    order = size_order_v2(
        p_trade=Decimal("0.55"),
        entry_cost=Decimal("0.52"),
        equity=Decimal("10"),
        config=config,
        min_size=Decimal("1000000"),
        tick_size=Decimal("0.01"),
    )
    assert order is None


# --- config integration -------------------------------------------------------


def test_app_config_has_conservative_strategy_v2_defaults() -> None:
    from trader.config import AppConfig, CompetitionConfig, RiskConfig, StrategyV2Config

    config = AppConfig(
        risk=RiskConfig(),
        trading={"mode": "manual", "strategy_mode": "conservative"},
        competitions=CompetitionConfig(codes=("epl",)),
    )
    v2 = config.strategy_v2
    assert isinstance(v2, StrategyV2Config)
    # conservative blend: mostly market prior until skill is proven
    assert v2.blend_lambda < Decimal("0.5")
    # fractional Kelly discount < 1: raw LLM probabilities never full Kelly
    assert v2.kelly_discount < Decimal("1")
    # initial daily originated budget not larger than legacy daily cap
    assert v2.daily_originated_cap_usd <= Decimal("40")
