from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from trader.config import RiskConfig
from trader.models import OrderDraft, StrategyCandidate

ZERO = Decimal("0")


@dataclass(frozen=True)
class RiskState:
    equity: Decimal
    daily_used: Decimal
    open_used: Decimal
    match_used: Decimal = ZERO


def match_budget(config: RiskConfig, state: RiskState) -> Decimal:
    match_remaining = _remaining(
        min(state.equity * config.per_match_fraction, config.per_match_cap_usd),
        state.match_used,
    )
    daily_remaining = _remaining(
        min(state.equity * config.daily_fraction, config.daily_cap_usd),
        state.daily_used,
    )
    open_remaining = _remaining(
        min(state.equity * config.unresolved_fraction, config.unresolved_cap_usd),
        state.open_used,
    )
    return min(match_remaining, daily_remaining, open_remaining)


def strategy_expiry(starts_at: datetime, phase: str) -> datetime:
    if phase == "T24":
        return starts_at - timedelta(hours=2)
    if phase == "T2":
        return starts_at - timedelta(seconds=60)
    raise ValueError("phase must be T24 or T2")


def size_order(
    strategy_id: str,
    candidate: StrategyCandidate,
    budget: Decimal,
    min_size: Decimal,
    tick_size: Decimal,
    expires_at: datetime,
) -> OrderDraft:
    if budget <= ZERO:
        raise ValueError("risk budget exhausted")

    price = candidate.limit_price.quantize(tick_size, rounding=ROUND_DOWN)
    shares = (budget / price).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    if shares < min_size:
        raise ValueError("sized order is below market minimum")

    return OrderDraft(
        strategy_id=strategy_id,
        token_id=candidate.instrument_token_id,
        side=candidate.side,
        price=price,
        size=shares,
        max_loss=price * shares,
        expires_at=expires_at,
    )


def _remaining(limit: Decimal, used: Decimal) -> Decimal:
    return max(ZERO, limit - used)
