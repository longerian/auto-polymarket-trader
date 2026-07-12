from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from trader.models import (
    Confidence,
    FootballMarket,
    MarketConsistency,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
)


def make_assessment(
    ranking: tuple[Outcome, Outcome, Outcome],
) -> ResearchAssessment:
    return ResearchAssessment(
        market_id="market-1",
        researched_at=datetime(2026, 7, 12, tzinfo=UTC),
        ranking=ranking,
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        summary="Home side has the strongest evidence.",
    )


def test_research_assessment_accepts_unique_three_outcome_ranking() -> None:
    ranking = (Outcome.HOME, Outcome.DRAW, Outcome.AWAY)

    assessment = make_assessment(ranking)

    assert assessment.ranking == ranking


def test_research_assessment_rejects_duplicate_outcomes_in_ranking() -> None:
    ranking = (Outcome.HOME, Outcome.HOME, Outcome.AWAY)

    with pytest.raises(ValidationError, match="exactly the three unique outcomes"):
        make_assessment(ranking)


def test_football_market_accepts_one_quote_for_each_outcome() -> None:
    quotes = tuple(
        OutcomeQuote(outcome=outcome, token_id=f"token-{outcome}")
        for outcome in Outcome
    )

    market = FootballMarket(
        market_id="market-1",
        event_id="event-1",
        question="Who will win?",
        competition="epl",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_at=datetime(2026, 7, 13, tzinfo=UTC),
        rules="Standard three-way result.",
        quotes=quotes,
    )

    assert market.quotes == quotes


def test_football_market_rejects_duplicate_quote_outcomes() -> None:
    quotes = (
        OutcomeQuote(outcome=Outcome.HOME, token_id="home-1"),
        OutcomeQuote(outcome=Outcome.HOME, token_id="home-2"),
        OutcomeQuote(outcome=Outcome.AWAY, token_id="away"),
    )

    with pytest.raises(ValidationError, match="exactly one quote for each outcome"):
        FootballMarket(
            market_id="market-1",
            event_id="event-1",
            question="Who will win?",
            competition="epl",
            home_team="Home FC",
            away_team="Away FC",
            kickoff_at=datetime(2026, 7, 13, tzinfo=UTC),
            rules="Standard three-way result.",
            quotes=quotes,
        )
