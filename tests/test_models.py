from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from trader.models import (
    Confidence,
    Evidence,
    ExecutionMode,
    FootballMarket,
    MarketConsistency,
    OrderDraft,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyMode,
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
        contrary_case="The away side could punish an aggressive home setup.",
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


@pytest.mark.parametrize("contrary_case", ["", "   "])
def test_research_assessment_requires_non_empty_contrary_case(
    contrary_case: str,
) -> None:
    data = make_assessment(
        (Outcome.HOME, Outcome.DRAW, Outcome.AWAY)
    ).model_dump()
    data["contrary_case"] = contrary_case

    with pytest.raises(ValidationError):
        ResearchAssessment.model_validate(data)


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


@pytest.mark.parametrize("field", ["claim", "source_url", "source_name"])
@pytest.mark.parametrize("invalid_text", ["", "   "])
def test_evidence_rejects_empty_required_text(
    field: str,
    invalid_text: str,
) -> None:
    data = {
        "claim": "Strong home form",
        "source_url": "https://example.com/report",
        "source_name": "Example",
    }
    data[field] = invalid_text

    with pytest.raises(ValidationError):
        Evidence.model_validate(data)


@pytest.mark.parametrize("field", ["market_id", "summary"])
@pytest.mark.parametrize("invalid_text", ["", "   "])
def test_research_assessment_rejects_empty_operational_text(
    field: str,
    invalid_text: str,
) -> None:
    data = make_assessment((Outcome.HOME, Outcome.DRAW, Outcome.AWAY)).model_dump()
    data[field] = invalid_text

    with pytest.raises(ValidationError):
        ResearchAssessment.model_validate(data)


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("token_id", ""),
        ("best_bid", Decimal("-0.01")),
        ("best_bid", Decimal("1.01")),
        ("best_ask", Decimal("-0.01")),
        ("best_ask", Decimal("1.01")),
        ("min_order_size", Decimal("0")),
        ("tick_size", Decimal("0")),
        ("tick_size", Decimal("2")),
    ],
)
def test_outcome_quote_rejects_unsafe_values(
    field: str,
    invalid_value: str | Decimal,
) -> None:
    data: dict[str, object] = {"outcome": Outcome.HOME, "token_id": "home"}
    data[field] = invalid_value

    with pytest.raises(ValidationError):
        OutcomeQuote.model_validate(data)


def test_outcome_quote_rejects_whitespace_only_token_id() -> None:
    with pytest.raises(ValidationError):
        OutcomeQuote(outcome=Outcome.HOME, token_id=" \t ")


def valid_market_data() -> dict[str, object]:
    return {
        "market_id": "market-1",
        "event_id": "event-1",
        "question": "Who will win?",
        "competition": "epl",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "kickoff_at": datetime(2026, 7, 13, tzinfo=UTC),
        "rules": "Standard three-way result.",
        "quotes": tuple(
            OutcomeQuote(outcome=outcome, token_id=f"token-{outcome}")
            for outcome in Outcome
        ),
    }


@pytest.mark.parametrize(
    "field",
    [
        "market_id",
        "event_id",
        "question",
        "competition",
        "home_team",
        "away_team",
        "rules",
    ],
)
@pytest.mark.parametrize("invalid_text", ["", "   "])
def test_football_market_rejects_empty_operational_text(
    field: str,
    invalid_text: str,
) -> None:
    data = valid_market_data()
    data[field] = invalid_text

    with pytest.raises(ValidationError):
        FootballMarket.model_validate(data)


def valid_strategy_data() -> dict[str, object]:
    return {
        "market_id": "market-1",
        "mode": StrategyMode.BALANCED,
        "covered_outcomes": (Outcome.HOME,),
        "instrument_token_id": "token-home",
        "side": "BUY",
        "limit_price": Decimal("0.50"),
        "estimated_max_loss": Decimal("5"),
        "rationale": "Strong evidence supports the home side.",
    }


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("market_id", ""),
        ("covered_outcomes", ()),
        ("instrument_token_id", ""),
        ("side", "HOLD"),
        ("limit_price", Decimal("-0.01")),
        ("limit_price", Decimal("1.01")),
        ("estimated_max_loss", Decimal("0")),
        ("rationale", ""),
    ],
)
def test_strategy_candidate_rejects_unsafe_values(
    field: str,
    invalid_value: object,
) -> None:
    data = valid_strategy_data()
    data[field] = invalid_value

    with pytest.raises(ValidationError):
        StrategyCandidate.model_validate(data)


@pytest.mark.parametrize(
    "field",
    ["market_id", "instrument_token_id", "rationale"],
)
def test_strategy_candidate_rejects_whitespace_only_text(field: str) -> None:
    data = valid_strategy_data()
    data[field] = "   "

    with pytest.raises(ValidationError):
        StrategyCandidate.model_validate(data)


def valid_order_data() -> dict[str, object]:
    return {
        "strategy_id": 1,
        "token_id": "token-home",
        "side": "SELL",
        "price": Decimal("0.50"),
        "size": Decimal("10"),
        "execution_mode": ExecutionMode.MANUAL,
    }


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("strategy_id", 0),
        ("token_id", ""),
        ("side", "HOLD"),
        ("price", Decimal("-0.01")),
        ("price", Decimal("1.01")),
        ("size", Decimal("0")),
    ],
)
def test_order_draft_rejects_unsafe_values(
    field: str,
    invalid_value: object,
) -> None:
    data = valid_order_data()
    data[field] = invalid_value

    with pytest.raises(ValidationError):
        OrderDraft.model_validate(data)


def test_order_draft_rejects_whitespace_only_token_id() -> None:
    data = valid_order_data()
    data["token_id"] = "   "

    with pytest.raises(ValidationError):
        OrderDraft.model_validate(data)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
@pytest.mark.parametrize("price", [Decimal("0"), Decimal("1")])
def test_order_draft_accepts_supported_sides_and_boundary_prices(
    side: str,
    price: Decimal,
) -> None:
    data = valid_order_data()
    data.update(side=side, price=price)

    order = OrderDraft.model_validate(data)

    assert order.side == side
    assert order.price == price
