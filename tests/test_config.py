from decimal import Decimal

import pytest
from conftest import PROJECT_ROOT
from pydantic import ValidationError

from trader.config import (
    AppConfig,
    AutoTradingConfig,
    CompetitionConfig,
    RiskConfig,
    StrategyDefinitionConfig,
    TradingConfig,
    load_config,
)
from trader.models import ExecutionMode, StrategyLifecycle, StrategyMode


def test_load_config_uses_default_risk_limits() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")

    assert config.risk.per_match_fraction == Decimal("0.01")
    assert config.risk.per_match_cap_usd == Decimal("8")
    assert config.risk.daily_fraction == Decimal("0.05")
    assert config.risk.daily_cap_usd == Decimal("40")
    assert config.risk.unresolved_fraction == Decimal("0.08")
    assert config.risk.unresolved_cap_usd == Decimal("62")


def test_trading_config_defaults_to_conservative() -> None:
    assert TradingConfig().strategy_mode is StrategyMode.CONSERVATIVE
    assert TradingConfig().active_strategy_key == "football_1x2_bounded_loss"


def test_auto_trading_defaults_to_disabled_one_percent_policy() -> None:
    policy = AutoTradingConfig()

    assert policy.enabled is False
    assert policy.max_trade_fraction == Decimal("0.01")
    assert policy.daily_fraction == Decimal("0.03")
    assert policy.unresolved_fraction == Decimal("0.03")
    assert policy.max_orders_per_day == 3


def test_production_config_enables_bounded_auto_pilot() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")

    assert config.trading.mode is ExecutionMode.AUTO
    assert config.auto_trading.enabled is True
    assert config.auto_trading.max_trade_fraction == Decimal("0.01")
    assert config.auto_trading.hard_trade_fraction == Decimal("0.02")
    assert config.auto_trading.daily_fraction == Decimal("0.03")
    assert config.auto_trading.unresolved_fraction == Decimal("0.03")
    assert config.auto_trading.max_orders_per_day == 10  # paper mode


def test_auto_trading_rejects_inverted_trade_limits() -> None:
    with pytest.raises(ValidationError, match="must not exceed"):
        AutoTradingConfig(
            max_trade_fraction=Decimal("0.03"),
            hard_trade_fraction=Decimal("0.02"),
        )


def test_default_config_has_one_live_strategy_version() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")

    assert [
        (definition.key, definition.version, definition.lifecycle)
        for definition in config.strategies
    ] == [
        (
            "football_1x2_coverage",
            "1.0.0",
            StrategyLifecycle.LIVE,
        ),
        (
            "football_1x2_bounded_loss",
            "1.0.0",
            StrategyLifecycle.RETIRED,
        ),
        (
            "football_1x2_bounded_loss",
            "1.1.0",
            StrategyLifecycle.RETIRED,
        ),
        (
            "football_1x2_bounded_loss",
            "1.1.1",
            StrategyLifecycle.LIVE,
        ),
    ]


def test_app_config_rejects_two_live_versions_for_same_strategy_key() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")
    data = config.model_dump()
    data["strategies"] = [
        {
            "key": "football_1x2_coverage",
            "version": version,
            "lifecycle": "live",
            "payload_schema_version": 1,
            "parameters": {"balanced_single_threshold": "0.60"},
        }
        for version in ("1.0.0", "1.1.0")
    ]

    with pytest.raises(ValidationError, match="one live version"):
        AppConfig.model_validate(data)


def test_strategy_definition_requires_semantic_version() -> None:
    with pytest.raises(ValidationError):
        StrategyDefinitionConfig(
            key="football_1x2_coverage",
            version="v1",
            lifecycle=StrategyLifecycle.SHADOW,
            parameters={"balanced_single_threshold": "0.60"},
        )


@pytest.mark.parametrize(
    ("config_type", "valid_data"),
    [
        (RiskConfig, {}),
        (TradingConfig, {}),
        (AutoTradingConfig, {}),
        (CompetitionConfig, {"codes": ["epl"]}),
        (
            StrategyDefinitionConfig,
            {
                "key": "football_1x2_coverage",
                "version": "1.0.0",
                "lifecycle": "live",
                "parameters": {"balanced_single_threshold": "0.60"},
            },
        ),
    ],
)
def test_nested_config_models_reject_unknown_keys(
    config_type: type[RiskConfig | TradingConfig | CompetitionConfig],
    valid_data: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        config_type.model_validate({**valid_data, "unknown": True})


def test_app_config_rejects_unknown_top_level_keys() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")
    config_data = config.model_dump()
    config_data["unknown"] = True

    with pytest.raises(ValidationError, match="extra_forbidden"):
        AppConfig.model_validate(config_data)


@pytest.mark.parametrize(
    "field",
    ["per_match_fraction", "daily_fraction", "unresolved_fraction"],
)
@pytest.mark.parametrize("invalid_value", [Decimal("-0.01"), Decimal("1.01")])
def test_risk_config_rejects_fractions_outside_unit_interval(
    field: str,
    invalid_value: Decimal,
) -> None:
    with pytest.raises(ValidationError):
        RiskConfig.model_validate({field: invalid_value})


@pytest.mark.parametrize(
    "field",
    ["per_match_cap_usd", "daily_cap_usd", "unresolved_cap_usd"],
)
def test_risk_config_rejects_non_positive_caps(field: str) -> None:
    with pytest.raises(ValidationError):
        RiskConfig.model_validate({field: Decimal("0")})


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("balanced_single_threshold", Decimal("-0.01")),
        ("balanced_single_threshold", Decimal("1.01")),
        ("t24_hours", 0),
        ("t2_hours", 0),
    ],
)
def test_trading_config_rejects_unsafe_values(
    field: str,
    invalid_value: Decimal | int,
) -> None:
    with pytest.raises(ValidationError):
        TradingConfig.model_validate({field: invalid_value})


@pytest.mark.parametrize("codes", [(), ("",), ("   ",)])
def test_competition_config_rejects_empty_codes(codes: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError):
        CompetitionConfig(codes=codes)


@pytest.mark.parametrize(
    ("t24_hours", "t2_hours"),
    [(1, 99), (2, 2)],
)
def test_trading_config_requires_t24_after_t2(
    t24_hours: int,
    t2_hours: int,
) -> None:
    with pytest.raises(ValidationError, match="t24_hours must be greater"):
        TradingConfig(t24_hours=t24_hours, t2_hours=t2_hours)


def test_competition_config_strips_code_whitespace() -> None:
    config = CompetitionConfig(codes=(" epl ",))

    assert config.codes == ("epl",)
