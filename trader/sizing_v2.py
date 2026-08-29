"""Issue #110 Phase C: config-driven fractional-Kelly sizing.

Rules (issue #110 §七):

- ``net_edge = p_trade - entry_cost <= 0`` → size = 0. No forced
  exploration bets: the counterfactual ledger already buys the data.
- ``kelly_fraction = (p_trade - entry_cost) / (1 - entry_cost)``
  (YES share, payout 1), then ``sized_fraction = kelly_fraction *
  kelly_discount`` — raw LLM probabilities can never reach a full
  Kelly stake.
- Every parameter (kelly_discount, min_net_edge, max_loss_fraction)
  is deterministic config, backtestable, and can never be changed by
  the model at decision time; the portfolio risk caps truncate again
  afterwards (Phase D).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, Field

ZERO = Decimal("0")
ONE = Decimal("1")


class SizingConfigV2(BaseModel):
    """All sizing knobs: deterministic config only (issue §7)."""

    model_config = ConfigDict(extra="forbid")

    kelly_discount: Decimal = Field(default=Decimal("0.25"), gt=0, le=1)
    min_net_edge: Decimal = Field(default=Decimal("0.02"), gt=0, le=1)
    max_loss_fraction: Decimal = Field(default=Decimal("0.01"), gt=0, le=1)


@dataclass(frozen=True)
class SizedOrderV2:
    """Outcome of v2 sizing: shares, entry cost and worst-case loss."""

    size: Decimal
    entry_cost: Decimal
    max_loss: Decimal
    loss_fraction: Decimal


def fractional_kelly_fraction(
    *,
    p_trade: Decimal,
    entry_cost: Decimal,
    config: SizingConfigV2,
) -> Decimal:
    """Sized fraction of equity for a YES share (payout 1), else 0."""
    net_edge = p_trade - entry_cost
    if net_edge <= ZERO:
        return ZERO
    if net_edge < config.min_net_edge:
        return ZERO
    if entry_cost >= ONE:
        return ZERO
    kelly_fraction = net_edge / (ONE - entry_cost)
    return kelly_fraction * config.kelly_discount


def equity_budget(fraction: Decimal, equity: Decimal) -> Decimal:
    return fraction * equity


def size_order_v2(
    *,
    p_trade: Decimal,
    entry_cost: Decimal,
    equity: Decimal,
    config: SizingConfigV2,
    min_size: Decimal,
    tick_size: Decimal,
) -> SizedOrderV2 | None:
    """Size one v2 BUY-YES order, truncated by the config risk cap.

    Returns ``None`` (not an exception) when no economically valid
    size exists: zero edge or below market minimum. The per-market /
    daily / portfolio caps of Phase D truncate this further upstream.
    """
    _ = tick_size
    fraction = fractional_kelly_fraction(
        p_trade=p_trade, entry_cost=entry_cost, config=config
    )
    if fraction <= ZERO or equity <= ZERO:
        return None
    budget = min(
        equity_budget(fraction, equity),
        equity_budget(config.max_loss_fraction, equity),
    )
    if budget <= ZERO:
        return None
    shares = (budget / entry_cost).quantize(Decimal("1"), rounding=ROUND_DOWN)
    if shares < min_size:
        return None
    loss = (shares * entry_cost).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return SizedOrderV2(
        size=shares,
        entry_cost=entry_cost,
        max_loss=loss,
        loss_fraction=(loss / equity).quantize(Decimal("0.0001")),
    )


_ = NamedTuple
