from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trader.config import RiskConfig
from trader.models import Outcome, StrategyCandidate, StrategyMode
from trader.risk import RiskState, match_budget, size_order, strategy_expiry

EXPIRES_AT = datetime(2026, 7, 12, 12, tzinfo=UTC)


@pytest.fixture
def risk_config() -> RiskConfig:
    return RiskConfig()


@pytest.fixture
def candidate_home_draw() -> StrategyCandidate:
    return StrategyCandidate(
        market_id="m1",
        mode=StrategyMode.CONSERVATIVE,
        covered_outcomes=(Outcome.HOME, Outcome.DRAW),
        excluded_outcome=Outcome.AWAY,
        instrument_token_id="no-away",
        side="BUY",
        limit_price=Decimal("0.80"),
        estimated_max_loss=Decimal("0.80"),
        rationale="conservative strategy covering home, draw",
    )


def test_budget_applies_percentage_and_dollar_caps(risk_config: RiskConfig) -> None:
    state = RiskState(
        equity=Decimal("1000"),
        daily_used=Decimal("22"),
        open_used=Decimal("49"),
    )

    assert match_budget(risk_config, state) == Decimal("1")


def test_five_dollar_conservative_example_buys_6_25_shares(
    candidate_home_draw: StrategyCandidate,
) -> None:
    draft = size_order(
        "s1",
        candidate_home_draw,
        Decimal("5"),
        Decimal("5"),
        Decimal("0.01"),
        EXPIRES_AT,
    )

    assert draft.strategy_id == "s1"
    assert draft.token_id == "no-away"
    assert draft.side == "BUY"
    assert draft.price == Decimal("0.80")
    assert draft.size == Decimal("6.25")
    assert draft.max_loss == Decimal("5.0000")
    assert draft.expires_at == EXPIRES_AT


def test_strategy_expiries_are_before_known_catalysts() -> None:
    kickoff = datetime(2026, 7, 12, 20, tzinfo=UTC)

    assert strategy_expiry(kickoff, "T24") == kickoff - timedelta(hours=2)
    assert strategy_expiry(kickoff, "T2") == kickoff - timedelta(seconds=60)


@pytest.mark.parametrize(
    "state",
    [
        RiskState(Decimal("0"), Decimal("0"), Decimal("0")),
        RiskState(Decimal("1000"), Decimal("25"), Decimal("0")),
        RiskState(Decimal("1000"), Decimal("0"), Decimal("50")),
    ],
)
def test_exhausted_budget_is_zero(
    risk_config: RiskConfig, state: RiskState
) -> None:
    assert match_budget(risk_config, state) == Decimal("0")


def test_match_used_reduces_remaining_match_budget(risk_config: RiskConfig) -> None:
    state = RiskState(
        Decimal("1000"),
        Decimal("0"),
        Decimal("0"),
        match_used=Decimal("4"),
    )

    assert match_budget(risk_config, state) == Decimal("1")


def test_zero_budget_is_rejected(candidate_home_draw: StrategyCandidate) -> None:
    with pytest.raises(ValueError, match="risk budget exhausted"):
        size_order(
            "s",
            candidate_home_draw,
            Decimal("0"),
            Decimal("5"),
            Decimal("0.01"),
            EXPIRES_AT,
        )


def test_minimum_size_never_rounds_risk_up(
    candidate_home_draw: StrategyCandidate,
) -> None:
    with pytest.raises(ValueError, match="below market minimum"):
        size_order(
            "s",
            candidate_home_draw,
            Decimal("3"),
            Decimal("5"),
            Decimal("0.01"),
            EXPIRES_AT,
        )


def test_off_tick_candidate_price_is_preserved_for_sizing(
    candidate_home_draw: StrategyCandidate,
) -> None:
    candidate = candidate_home_draw.model_copy(update={"limit_price": Decimal("0.805")})

    draft = size_order(
        "s",
        candidate,
        Decimal("5"),
        Decimal("5"),
        Decimal("0.01"),
        EXPIRES_AT,
    )

    assert draft.price == Decimal("0.805")
    assert draft.size == Decimal("6.21")
    assert draft.max_loss == Decimal("4.99905")


def test_integer_strategy_id_is_preserved(
    candidate_home_draw: StrategyCandidate,
) -> None:
    draft = size_order(
        1,
        candidate_home_draw,
        Decimal("5"),
        Decimal("5"),
        Decimal("0.01"),
        EXPIRES_AT,
    )

    assert draft.strategy_id == 1


def test_invalid_phase_is_rejected() -> None:
    with pytest.raises(ValueError, match="phase must be T24 or T2"):
        strategy_expiry(datetime(2026, 7, 12, 20, tzinfo=UTC), "T1")
