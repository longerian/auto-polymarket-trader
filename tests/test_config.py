from decimal import Decimal

from conftest import PROJECT_ROOT

from trader.config import load_config


def test_load_config_uses_default_risk_limits() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")

    assert config.risk.per_match_fraction == Decimal("0.01")
    assert config.risk.per_match_cap_usd == Decimal("5")
    assert config.risk.daily_fraction == Decimal("0.05")
    assert config.risk.daily_cap_usd == Decimal("25")
    assert config.risk.unresolved_fraction == Decimal("0.10")
    assert config.risk.unresolved_cap_usd == Decimal("50")
