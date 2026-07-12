from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, Field, model_validator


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


class ExecutionMode(StrEnum):
    MANUAL = "manual"
    AUTO = "auto"


class Evidence(BaseModel):
    claim: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    source_name: str = Field(min_length=1)
    published_at: datetime | None = None
    supports: Outcome | None = None
    reliability_note: str | None = None


class ResearchAssessment(BaseModel):
    market_id: str
    researched_at: datetime
    ranking: tuple[Outcome, Outcome, Outcome]
    confidence: Confidence
    market_consistency: MarketConsistency
    evidence: tuple[Evidence, ...] = ()
    veto_reasons: tuple[str, ...] = ()
    summary: str

    @model_validator(mode="after")
    def require_complete_unique_ranking(self) -> Self:
        if set(self.ranking) != set(Outcome):
            raise ValueError("ranking must contain exactly the three unique outcomes")
        return self


class OutcomeQuote(BaseModel):
    outcome: Outcome
    token_id: str
    best_bid: Decimal | None = None
    best_ask: Decimal | None = None
    min_order_size: Decimal | None = None
    tick_size: Decimal | None = None


class FootballMarket(BaseModel):
    market_id: str
    event_id: str
    question: str
    competition: str
    home_team: str
    away_team: str
    kickoff_at: datetime
    rules: str
    quotes: tuple[OutcomeQuote, OutcomeQuote, OutcomeQuote]

    @model_validator(mode="after")
    def require_one_quote_per_outcome(self) -> Self:
        if {quote.outcome for quote in self.quotes} != set(Outcome):
            raise ValueError("quotes must contain exactly one quote for each outcome")
        return self


class StrategyCandidate(BaseModel):
    market_id: str
    mode: StrategyMode
    covered_outcomes: tuple[Outcome, ...]
    excluded_outcome: Outcome | None = None
    instrument_token_id: str
    side: str
    limit_price: Decimal
    estimated_max_loss: Decimal
    rationale: str


class OrderDraft(BaseModel):
    strategy_id: int | None = None
    token_id: str
    side: str
    price: Decimal
    size: Decimal
    execution_mode: ExecutionMode
