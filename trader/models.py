from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
UnitPrice = Annotated[Decimal, Field(ge=0, le=1)]
PositiveDecimal = Annotated[Decimal, Field(gt=0)]
TickSize = Annotated[Decimal, Field(gt=0, le=1)]
PositiveInt = Annotated[int, Field(gt=0)]
OrderSide = Literal["BUY", "SELL"]


class Outcome(StrEnum):
    HOME = "home"
    DRAW = "draw"
    AWAY = "away"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class MarketConsistency(StrEnum):
    ALIGNED = "aligned"
    CONFLICT = "conflict"


class StrategyMode(StrEnum):
    CONSERVATIVE = "conservative"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"


class StrategyLifecycle(StrEnum):
    DRAFT = "draft"
    SHADOW = "shadow"
    PAPER = "paper"
    LIVE = "live"
    RETIRED = "retired"


class ExecutionMode(StrEnum):
    MANUAL = "manual"
    AUTO = "auto"


class Evidence(BaseModel):
    claim: NonEmptyString
    source_url: NonEmptyString
    source_name: NonEmptyString
    published_at: datetime | None = None
    supports: Outcome | None = None
    reliability_note: str | None = None


class ResearchAssessment(BaseModel):
    market_id: NonEmptyString
    researched_at: datetime
    ranking: tuple[Outcome, Outcome, Outcome]
    confidence: Confidence
    market_consistency: MarketConsistency
    evidence: tuple[Evidence, ...] = ()
    veto_reasons: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    contrary_case: NonEmptyString
    summary: NonEmptyString

    @model_validator(mode="after")
    def require_complete_unique_ranking(self) -> Self:
        if set(self.ranking) != set(Outcome):
            raise ValueError("ranking must contain exactly the three unique outcomes")
        return self


class OutcomeQuote(BaseModel):
    outcome: Outcome
    token_id: NonEmptyString
    no_token_id: NonEmptyString | None = None
    best_bid: UnitPrice | None = None
    best_ask: UnitPrice | None = None
    no_bid: UnitPrice | None = None
    no_ask: UnitPrice | None = None
    min_order_size: PositiveDecimal | None = None
    tick_size: TickSize | None = None


class FootballMarket(BaseModel):
    market_id: NonEmptyString
    event_id: NonEmptyString
    question: NonEmptyString
    competition: NonEmptyString
    home_team: NonEmptyString
    away_team: NonEmptyString
    kickoff_at: datetime
    rules: NonEmptyString
    rules_verified: bool = False
    quotes: tuple[OutcomeQuote, OutcomeQuote, OutcomeQuote]

    @model_validator(mode="after")
    def require_one_quote_per_outcome(self) -> Self:
        if {quote.outcome for quote in self.quotes} != set(Outcome):
            raise ValueError("quotes must contain exactly one quote for each outcome")
        return self


class MarketResolution(BaseModel):
    market_id: NonEmptyString
    resolved_at: datetime
    winning_outcome: Outcome
    source_payload: dict


class StrategyCandidate(BaseModel):
    market_id: NonEmptyString
    mode: StrategyMode
    covered_outcomes: Annotated[tuple[Outcome, ...], Field(min_length=1)]
    excluded_outcome: Outcome | None = None
    instrument_token_id: NonEmptyString
    side: OrderSide
    limit_price: UnitPrice
    estimated_max_loss: PositiveDecimal
    max_loss_fraction: Annotated[Decimal, Field(gt=0, le=1)] = Decimal("1")
    risk_budget_multiplier: Annotated[Decimal, Field(gt=0, le=1)] = Decimal("1")
    rationale: NonEmptyString


class OrderDraft(BaseModel):
    strategy_id: NonEmptyString | PositiveInt | None = None
    token_id: NonEmptyString
    side: OrderSide
    price: UnitPrice
    size: PositiveDecimal
    max_loss: PositiveDecimal | None = None
    expires_at: datetime | None = None
    execution_mode: ExecutionMode = ExecutionMode.MANUAL
