"""R5 (PR #118 P0-1): ONE deterministic canonical paper execution
adapter shared by the v1.1.1 Paper baseline and the EDGE_SIZED_V2
Paper challenger.

Both sides of the A/B rollout land the SAME canonical paper order +
confirmed paper fill semantics through this module:

- order row: status ``PAPER`` with a ``paper-`` remote order id
  (the issue #92 canonical paper identity), payload flag
  ``paper_trading=True`` and ``max_loss`` (the risk-authority field
  ``risk_v2`` reads);
- fill row: one CONFIRMED taker fill at the executable best ask
  observed on the FROZEN market snapshot, with the fee computed by
  the SHARED platform-fee model (``trader.fees.platform_fee``) from
  the config-declared descriptor — never a hand-assumed fee.

Because the fill is a canonical ``order_fills`` row, the EXISTING
paper settlement SSOT (SettlementService fills path /
scripts/paper_settle.py selector) settles both books with real net
P&L. Retry-safe: the idempotency key is deterministic per strategy;
a re-run finds the existing order and never duplicates the fill.

The A/B rollout is forced paper-only by construction: this adapter
records paper orders regardless of the global ``trading.paper_trading``
flag — the dual-paper run never depends on global config happening to
be paper.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from trader.fees import PlatformFeeDescriptor, platform_fee
from trader.models import FootballMarket, Outcome

#: Canonical fill rule (deterministic, same for both books): a taker
#: fill at the executable best ask frozen on the decision snapshot.
PAPER_FILL_RULE = "best_ask_taker"


@dataclass(frozen=True)
class PaperExecution:
    """Result of one canonical paper order + fill."""

    order_id: int
    remote_order_id: str
    strategy_id: str
    token_id: str
    outcome: str
    side: str
    size: Decimal
    fill_price: Decimal
    fee: Decimal


def paper_fee_descriptor(config: Any) -> PlatformFeeDescriptor:
    """The SHARED config-declared paper fee descriptor (both books)."""
    v2 = config.strategy_v2
    return PlatformFeeDescriptor(
        rate=v2.paper_fee_rate,
        exponent=v2.paper_fee_exponent,
        taker_only=v2.paper_fee_taker_only,
    )


def paper_fill_quote(
    market: FootballMarket, outcome: Outcome
) -> tuple[str, Decimal]:
    """Token id + deterministic taker fill price (frozen best ask)."""
    for quote in market.quotes:
        if quote.outcome == outcome:
            return quote.token_id, quote.best_ask
    raise LookupError(f"market {market.market_id} has no {outcome} quote")


def paper_order_idempotency_key(strategy_id: str) -> str:
    return f"paper-fill:{strategy_id}"


def paper_order_payload(
    *,
    strategy_id: str,
    token_id: str,
    outcome: str,
    size: Decimal,
    limit_price: Decimal,
    fill_price: Decimal,
    fee: Decimal,
    max_loss: Decimal,
    decision_ts: datetime,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "paper_trading": True,
        "execution": "paper",
        "strategy_id": strategy_id,
        "token_id": token_id,
        "outcome": outcome,
        "side": "BUY",
        "limit_price": str(limit_price),
        "size": str(size),
        "fill_price": str(fill_price),
        "fee": str(fee),
        "max_loss": str(max_loss),
        "fill_rule": PAPER_FILL_RULE,
        "fee_model": "platform_fee",
        "created_at": decision_ts.isoformat(),
    }
    if extra:
        payload.update(extra)
    return payload


def record_paper_order_and_fill(
    storage: Any,
    *,
    config: Any,
    strategy_id: str,
    market: FootballMarket,
    outcome: Outcome,
    size: Decimal,
    limit_price: Decimal,
    max_loss: Decimal,
    decision_ts: datetime,
    payload_extra: dict[str, Any] | None = None,
) -> PaperExecution:
    """Land the canonical paper order + confirmed paper fill (SSOT).

    Deterministic idempotency: the same strategy re-finalized finds
    the existing order and returns its identity — a retry never
    duplicates the order or the fill.
    """
    token_id, fill_price = paper_fill_quote(market, outcome)
    descriptor = paper_fee_descriptor(config)
    fee = platform_fee(
        descriptor, price=fill_price, shares=size, liquidity_role="taker"
    )
    key = paper_order_idempotency_key(strategy_id)
    existing = storage.conn.execute(
        "SELECT id, remote_order_id FROM orders WHERE idempotency_key = ?",
        (key,),
    ).fetchone()
    if existing is not None:
        return PaperExecution(
            order_id=int(existing["id"]),
            remote_order_id=existing["remote_order_id"],
            strategy_id=strategy_id,
            token_id=token_id,
            outcome=outcome.value,
            side="BUY",
            size=size,
            fill_price=fill_price,
            fee=fee,
        )
    remote_order_id = f"paper-{strategy_id}-{int(decision_ts.timestamp())}"
    payload = paper_order_payload(
        strategy_id=strategy_id,
        token_id=token_id,
        outcome=outcome.value,
        size=size,
        limit_price=limit_price,
        fill_price=fill_price,
        fee=fee,
        max_loss=max_loss,
        decision_ts=decision_ts,
        extra=payload_extra,
    )
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    local_id = storage.reserve_submission(
        key, strategy_id, decision_ts.isoformat()
    )
    storage.update_order(
        local_id,
        status="PAPER",
        remote_order_id=remote_order_id,
        payload_json=payload_json,
        updated_at=decision_ts,
    )
    fill = {
        "remote_trade_id": f"{remote_order_id}:fill:0",
        "status": "confirmed",
        "matched_at": decision_ts.isoformat(),
        "token_id": token_id,
        "side": "BUY",
        "price": str(fill_price),
        "size": str(size),
        "liquidity_role": "taker",
        "fee_rate": str(descriptor.rate),
        "fee_amount": str(fee),
        "raw": dict(payload),
    }
    storage.upsert_order_fill(local_id, fill, decision_ts)
    return PaperExecution(
        order_id=local_id,
        remote_order_id=remote_order_id,
        strategy_id=strategy_id,
        token_id=token_id,
        outcome=outcome.value,
        side="BUY",
        size=size,
        fill_price=fill_price,
        fee=fee,
    )
