import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from trader.models import ExecutionMode, StrategyMode

UnitFraction = Annotated[Decimal, Field(ge=0, le=1)]
PositiveDecimal = Annotated[Decimal, Field(gt=0)]
PositiveInt = Annotated[int, Field(gt=0)]
NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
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
    strategy_mode: StrategyMode = StrategyMode.CONSERVATIVE
    balanced_single_threshold: UnitFraction = Decimal("0.60")
    t24_hours: PositiveInt = 24
    t2_hours: PositiveInt = 2

    @model_validator(mode="after")
    def require_t24_after_t2(self) -> Self:
        if self.t24_hours <= self.t2_hours:
            raise ValueError("t24_hours must be greater than t2_hours")
        return self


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
