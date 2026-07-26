from datetime import UTC, datetime
from decimal import Decimal

import pytest

from trader.bounded_loss_strategy import build_bounded_loss_candidate
from trader.models import (
    Confidence,
    FootballMarket,
    MarketConsistency,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyMode,
)
from trader.strategy import build_candidate, normalized_probabilities


def _quote(
    outcome: Outcome,
    yes: str,
    no: str | None = None,
    *,
    yes_bid: str | None = None,
    yes_ask: str | None = None,
    no_ask: str | None = None,
) -> OutcomeQuote:
    return OutcomeQuote(
        outcome=outcome,
        token_id=f"yes-{outcome.value}",
        no_token_id=f"no-{outcome.value}",
        best_bid=Decimal(yes if yes_bid is None else yes_bid),
        best_ask=Decimal(yes if yes_ask is None else yes_ask),
        no_ask=Decimal(no if no_ask is None else no),
        min_order_size=Decimal("5"),
        tick_size=Decimal("0.01"),
    )


def _market(*quotes: OutcomeQuote, rules_verified: bool = True) -> FootballMarket:
    return FootballMarket(
        market_id="m1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=datetime(2026, 8, 2, 15, tzinfo=UTC),
        rules=(
            "Regulation time including stoppage time; "
            "extra time and penalties do not count."
        ),
        rules_verified=rules_verified,
        quotes=quotes,
    )


@pytest.fixture
def market_51_29_20() -> FootballMarket:
    return _market(
        _quote(Outcome.HOME, "0.51", "0.49"),
        _quote(Outcome.DRAW, "0.29", "0.71"),
        _quote(Outcome.AWAY, "0.20", "0.80"),
    )


@pytest.fixture
def research_home_draw_away() -> ResearchAssessment:
    return ResearchAssessment(
        market_id="m1",
        researched_at=datetime(2026, 8, 1, 15, tzinfo=UTC),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        contrary_case="Away transitions remain the main threat.",
        summary="Home is ranked first, draw second.",
    )


def test_confirmed_example_builds_conservative_home_or_draw(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    candidate = build_candidate(
        market_51_29_20,
        research_home_draw_away,
        StrategyMode.CONSERVATIVE,
        Decimal("0.60"),
    )

    assert candidate.covered_outcomes == (Outcome.HOME, Outcome.DRAW)
    assert candidate.excluded_outcome is Outcome.AWAY
    assert candidate.instrument_token_id == "no-away"
    assert candidate.side == "BUY"
    assert candidate.limit_price == Decimal("0.80")
    assert candidate.estimated_max_loss == Decimal("0.80")


def test_bounded_loss_strategy_selects_rank_one_yes_and_keeps_loss_fraction(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    candidate = build_bounded_loss_candidate(
        market_51_29_20,
        research_home_draw_away,
        Decimal("0.20"),
    )

    assert candidate.mode is StrategyMode.CONSERVATIVE
    assert candidate.covered_outcomes == (Outcome.HOME,)
    assert candidate.instrument_token_id == "yes-home"
    assert candidate.limit_price == Decimal("0.51")
    assert candidate.max_loss_fraction == Decimal("0.20")


@pytest.mark.parametrize("fraction", [Decimal("0"), Decimal("1")])
def test_bounded_loss_strategy_rejects_non_bounded_fraction(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
    fraction: Decimal,
) -> None:
    with pytest.raises(ValueError, match="max_loss_fraction"):
        build_bounded_loss_candidate(
            market_51_29_20,
            research_home_draw_away,
            fraction,
        )


def test_balanced_uses_two_results_below_sixty_percent(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    candidate = build_candidate(
        market_51_29_20,
        research_home_draw_away,
        StrategyMode.BALANCED,
        Decimal("0.60"),
    )

    assert candidate.covered_outcomes == (Outcome.HOME, Outcome.DRAW)


def test_aggressive_uses_first_ranked_result(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    candidate = build_candidate(
        market_51_29_20,
        research_home_draw_away,
        StrategyMode.AGGRESSIVE,
        Decimal("0.60"),
    )

    assert candidate.covered_outcomes == (Outcome.HOME,)
    assert candidate.excluded_outcome is None
    assert candidate.instrument_token_id == "yes-home"
    assert candidate.limit_price == Decimal("0.51")


def test_normalization_handles_overround() -> None:
    market = _market(
        _quote(Outcome.HOME, "0.52", "0.48"),
        _quote(Outcome.DRAW, "0.30", "0.70"),
        _quote(Outcome.AWAY, "0.21", "0.79"),
    )

    probabilities = normalized_probabilities(market)

    assert probabilities[Outcome.HOME] == Decimal("0.52") / Decimal("1.03")
    assert sum(probabilities.values(), Decimal("0")) == Decimal("1")


def test_balanced_uses_single_result_at_threshold(
    research_home_draw_away: ResearchAssessment,
) -> None:
    market = _market(
        _quote(Outcome.HOME, "0.60", "0.40"),
        _quote(Outcome.DRAW, "0.25", "0.75"),
        _quote(Outcome.AWAY, "0.15", "0.85"),
    )

    candidate = build_candidate(
        market, research_home_draw_away, StrategyMode.BALANCED, Decimal("0.60")
    )

    assert candidate.covered_outcomes == (Outcome.HOME,)
    assert candidate.instrument_token_id == "yes-home"


def test_ranked_away_favorite_uses_away_yes_token(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    research = research_home_draw_away.model_copy(
        update={"ranking": (Outcome.AWAY, Outcome.HOME, Outcome.DRAW)}
    )

    candidate = build_candidate(
        market_51_29_20, research, StrategyMode.AGGRESSIVE, Decimal("0.60")
    )

    assert candidate.covered_outcomes == (Outcome.AWAY,)
    assert candidate.instrument_token_id == "yes-away"


def test_unavailable_no_book_is_rejected(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    quotes = tuple(
        quote.model_copy(update={"no_ask": None})
        if quote.outcome is Outcome.AWAY
        else quote
        for quote in market_51_29_20.quotes
    )

    with pytest.raises(ValueError, match="required order book side is unavailable"):
        build_candidate(
            market_51_29_20.model_copy(update={"quotes": quotes}),
            research_home_draw_away,
            StrategyMode.CONSERVATIVE,
            Decimal("0.60"),
        )


def test_unavailable_yes_ask_is_rejected(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    quotes = tuple(
        quote.model_copy(update={"best_ask": None})
        if quote.outcome is Outcome.HOME
        else quote
        for quote in market_51_29_20.quotes
    )

    with pytest.raises(ValueError, match="required order book side is unavailable"):
        build_candidate(
            market_51_29_20.model_copy(update={"quotes": quotes}),
            research_home_draw_away,
            StrategyMode.AGGRESSIVE,
            Decimal("0.60"),
        )


@pytest.mark.parametrize("cost", [Decimal("0"), Decimal("1")])
def test_invalid_unit_cost_is_rejected(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
    cost: Decimal,
) -> None:
    quotes = tuple(
        quote.model_copy(update={"no_ask": cost})
        if quote.outcome is Outcome.AWAY
        else quote
        for quote in market_51_29_20.quotes
    )

    with pytest.raises(ValueError, match="unit cost must be between zero and one"):
        build_candidate(
            market_51_29_20.model_copy(update={"quotes": quotes}),
            research_home_draw_away,
            StrategyMode.CONSERVATIVE,
            Decimal("0.60"),
        )


def test_unverified_rules_are_rejected(
    market_51_29_20: FootballMarket,
    research_home_draw_away: ResearchAssessment,
) -> None:
    with pytest.raises(ValueError, match="90-minute rules not verified"):
        build_candidate(
            market_51_29_20.model_copy(update={"rules_verified": False}),
            research_home_draw_away,
            StrategyMode.CONSERVATIVE,
            Decimal("0.60"),
        )
