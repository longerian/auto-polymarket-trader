from decimal import Decimal

from trader.models import (
    FootballMarket,
    Outcome,
    ResearchAssessment,
    StrategyCandidate,
    StrategyMode,
)

ONE = Decimal("1")
ZERO = Decimal("0")


def build_bounded_loss_candidate(
    market: FootballMarket,
    research: ResearchAssessment,
    max_loss_fraction: Decimal,
) -> StrategyCandidate:
    """Build a cash-floor plus first-ranked directional YES candidate."""
    if not market.rules_verified:
        raise ValueError("90-minute rules not verified")
    if market.market_id != research.market_id:
        raise ValueError("research market_id does not match market")
    if not (ZERO < max_loss_fraction < ONE):
        raise ValueError("max_loss_fraction must be between zero and one")

    selected = research.ranking[0]
    quote = _quote_for(market, selected)
    token_id = quote.token_id
    cost = quote.best_ask
    if token_id is None or cost is None:
        raise ValueError("required order book side is unavailable")
    if not (ZERO < cost < ONE):
        raise ValueError("unit cost must be between zero and one")

    return StrategyCandidate(
        market_id=market.market_id,
        mode=StrategyMode.CONSERVATIVE,
        covered_outcomes=(selected,),
        excluded_outcome=None,
        instrument_token_id=token_id,
        side="BUY",
        limit_price=cost,
        estimated_max_loss=cost,
        max_loss_fraction=max_loss_fraction,
        rationale=(
            "bounded-loss directional strategy: keep "
            f"{(ONE - max_loss_fraction) * Decimal('100')}% cash and buy "
            f"{selected.value} YES with at most "
            f"{max_loss_fraction * Decimal('100')}% of reference capital"
        ),
    )


def _quote_for(market: FootballMarket, outcome: Outcome):
    for quote in market.quotes:
        if quote.outcome is outcome:
            return quote
    raise ValueError(f"missing quote for {outcome.value}")
