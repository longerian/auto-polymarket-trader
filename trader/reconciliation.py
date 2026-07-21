from dataclasses import asdict, dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from trader.fees import PlatformFeeDescriptor, platform_fee


class ReconciliationError(ValueError):
    """A remote record belongs to a local order but cannot be parsed safely."""


@dataclass(frozen=True)
class AttributedFill:
    remote_trade_id: str
    status: str
    matched_at: str
    token_id: str
    side: str
    price: Decimal
    size: Decimal
    liquidity_role: str
    fee_rate: Decimal | None
    fee_amount: Decimal | None
    raw: dict[str, Any]

    def as_storage_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_order_status(value: Any) -> str:
    status = str(value or "").strip().lower()
    if status.startswith("order_status_"):
        status = status.removeprefix("order_status_")
    return {"canceled": "cancelled"}.get(status, status)


def attribute_trade(
    trade: dict[str, Any], remote_order_id: str
) -> AttributedFill | None:
    if str(trade.get("taker_order_id") or "") == remote_order_id:
        return _fill_from_record(trade, trade, "taker")

    maker_orders = trade.get("maker_orders") or []
    matches = [
        item
        for item in maker_orders
        if isinstance(item, dict)
        and str(item.get("order_id") or item.get("orderID") or "")
        == remote_order_id
    ]
    if not matches:
        return None
    if len(matches) != 1:
        raise ReconciliationError(
            f"ambiguous maker components for order {remote_order_id}"
        )
    return _fill_from_record(trade, matches[0], "maker")


def external_fill_from_trade(trade: dict[str, Any]) -> AttributedFill | None:
    """Normalize a platform trade that is not attributable to a local order.

    Uses the trade's own taker-level fields (id, asset_id, side, price, size,
    match_time) so trades placed directly on Polymarket - never submitted by
    this system - are recorded with the same shape as attributed fills, minus
    any strategy/order link. Returns ``None`` when the trade lacks the fields
    needed for a trustworthy normalized fill.
    """
    try:
        return _fill_from_record(trade, trade, "taker")
    except (ReconciliationError, InvalidOperation, TypeError):
        return None


def reconstruct_platform_fee(
    fill: AttributedFill, descriptor: PlatformFeeDescriptor
) -> AttributedFill:
    if fill.fee_amount is not None and fill.fee_amount > 0:
        return fill
    amount = platform_fee(
        descriptor,
        price=fill.price,
        shares=fill.size,
        liquidity_role=fill.liquidity_role,
    )
    return replace(fill, fee_amount=amount)


def _fill_from_record(
    trade: dict[str, Any], component: dict[str, Any], liquidity_role: str
) -> AttributedFill:
    trade_id = _required(trade, "id", "trade_id", "tradeID")
    token_id = _required(component, "asset_id", "token_id", "asset")
    side = str(_required(component, "side")).upper()
    price = _decimal(_required(component, "price"), "price")
    if liquidity_role == "maker":
        size_value = _required(component, "matched_amount", "size")
    else:
        size_value = _required(component, "size", "matched_amount")
    size = _decimal(size_value, "size")
    matched_at = _required(
        trade, "match_time", "matched_at", "timestamp", "created_at"
    )
    fee_rate_value = _optional(component, "fee_rate_bps")
    if fee_rate_value is None:
        fee_rate_value = _optional(trade, "fee_rate_bps")
    fee_amount_value = _optional(component, "fee_amount", "fee")
    if fee_amount_value is None:
        fee_amount_value = _optional(trade, "fee_amount", "fee")
    fee_amount = _optional_decimal(fee_amount_value, "fee_amount")
    if fee_amount is None and liquidity_role == "maker":
        fee_amount = Decimal("0")
    return AttributedFill(
        remote_trade_id=str(trade_id),
        status=normalize_order_status(trade.get("status")),
        matched_at=str(matched_at),
        token_id=str(token_id),
        side=side,
        price=price,
        size=size,
        liquidity_role=liquidity_role,
        fee_rate=_optional_decimal(fee_rate_value, "fee_rate"),
        fee_amount=fee_amount,
        raw=trade,
    )


def _required(raw: dict[str, Any], *names: str) -> Any:
    value = _optional(raw, *names)
    if value is None or value == "":
        raise ReconciliationError(f"attributed trade is missing {names[0]}")
    return value


def _optional(raw: dict[str, Any], *names: str) -> Any:
    for name in names:
        value = raw.get(name)
        if value is not None:
            return value
    return None


def _decimal(value: Any, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ReconciliationError(f"invalid {field}") from exc
    if result < 0:
        raise ReconciliationError(f"invalid {field}")
    return result


def _optional_decimal(value: Any, field: str) -> Decimal | None:
    return None if value is None else _decimal(value, field)
