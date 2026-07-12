import tomllib
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel

from trader.models import ExecutionMode, StrategyMode


class RiskConfig(BaseModel):
    per_match_fraction: Decimal = Decimal("0.01")
    per_match_cap_usd: Decimal = Decimal("5")
    daily_fraction: Decimal = Decimal("0.05")
    daily_cap_usd: Decimal = Decimal("25")
    unresolved_fraction: Decimal = Decimal("0.10")
    unresolved_cap_usd: Decimal = Decimal("50")


class TradingConfig(BaseModel):
    mode: ExecutionMode = ExecutionMode.MANUAL
    strategy_mode: StrategyMode = StrategyMode.BALANCED
    balanced_single_threshold: Decimal = Decimal("0.60")
    t24_hours: int = 24
    t2_hours: int = 2


class CompetitionConfig(BaseModel):
    codes: tuple[str, ...]


class AppConfig(BaseModel):
    risk: RiskConfig
    trading: TradingConfig
    competitions: CompetitionConfig


def load_config(path: str | Path = "config.toml") -> AppConfig:
    with Path(path).open("rb") as config_file:
        config_data = tomllib.load(config_file)
    return AppConfig.model_validate(config_data)
