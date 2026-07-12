import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from trader.models import ExecutionMode, StrategyMode

UnitFraction = Annotated[Decimal, Field(ge=0, le=1)]
PositiveDecimal = Annotated[Decimal, Field(gt=0)]
PositiveInt = Annotated[int, Field(gt=0)]
NonEmptyString = Annotated[str, Field(min_length=1)]
CompetitionCodes = Annotated[tuple[NonEmptyString, ...], Field(min_length=1)]


class RiskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_match_fraction: UnitFraction = Decimal("0.01")
    per_match_cap_usd: PositiveDecimal = Decimal("5")
    daily_fraction: UnitFraction = Decimal("0.05")
    daily_cap_usd: PositiveDecimal = Decimal("25")
    unresolved_fraction: UnitFraction = Decimal("0.10")
    unresolved_cap_usd: PositiveDecimal = Decimal("50")


class TradingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ExecutionMode = ExecutionMode.MANUAL
    strategy_mode: StrategyMode = StrategyMode.BALANCED
    balanced_single_threshold: UnitFraction = Decimal("0.60")
    t24_hours: PositiveInt = 24
    t2_hours: PositiveInt = 2


class CompetitionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codes: CompetitionCodes


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk: RiskConfig
    trading: TradingConfig
    competitions: CompetitionConfig


def load_config(path: str | Path = "config.toml") -> AppConfig:
    with Path(path).open("rb") as config_file:
        config_data = tomllib.load(config_file)
    return AppConfig.model_validate(config_data)
