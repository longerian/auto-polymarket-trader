from decimal import Decimal

from trader.models import (
    FootballMarket,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyMode,
)

ONE = Decimal("1")
ZERO = Decimal("0")


def normalized_probabilities(market: FootballMarket) -> dict[Outcome, Decimal]:
    mids: dict[Outcome, Decimal] = {}
    for quote in market.quotes:
        if quote.best_bid is None or quote.best_ask is None:
            raise ValueError("market midpoint requires bid and ask")
        mids[quote.outcome] = (quote.best_bid + quote.best_ask) / Decimal("2")

    total = sum(mids.values(), ZERO)
    if total <= ZERO:
        raise ValueError("market midpoint total must be positive")
    return {outcome: value / total for outcome, value in mids.items()}


def build_candidate(
    market: FootballMarket,
    research: ResearchAssessment,
    mode: StrategyMode,
    balanced_threshold: Decimal,
) -> StrategyCandidate:
    if not market.rules_verified:
        raise ValueError("90-minute rules not verified")
    if market.market_id != research.market_id:
        raise ValueError("research market_id does not match market")

    first, second, third = research.ranking
    if mode is StrategyMode.CONSERVATIVE:
        cover_two = True
    elif mode is StrategyMode.AGGRESSIVE:
        cover_two = False
    else:
        probabilities = normalized_probabilities(market)
        cover_two = probabilities[first] < balanced_threshold

    if cover_two:
        covered = (first, second)
        excluded = third
        quote = _quote_for(market, excluded)
        token_id = quote.no_token_id
        cost = quote.no_ask
    else:
        covered = (first,)
        excluded = None
        quote = _quote_for(market, first)
        token_id = quote.token_id
        cost = quote.best_ask

    if token_id is None or cost is None:
        raise ValueError("required order book side is unavailable")
    if not (ZERO < cost < ONE):
        raise ValueError("unit cost must be between zero and one")

    return StrategyCandidate(
        market_id=market.market_id,
        mode=mode,
        covered_outcomes=covered,
        excluded_outcome=excluded,
        instrument_token_id=token_id,
        side="BUY",
        limit_price=cost,
        estimated_max_loss=cost,
        rationale=_rationale(mode, covered),
    )


def _quote_for(market: FootballMarket, outcome: Outcome) -> OutcomeQuote:
    for quote in market.quotes:
        if quote.outcome is outcome:
            return quote
    raise ValueError(f"missing quote for {outcome.value}")


def _rationale(mode: StrategyMode, covered: tuple[Outcome, ...]) -> str:
    outcomes = ", ".join(outcome.value for outcome in covered)
    return f"{mode.value} strategy covering {outcomes}"
