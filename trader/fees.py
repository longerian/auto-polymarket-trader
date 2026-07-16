from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Any

USDC_QUANTUM = Decimal("0.000001")


class FeeDescriptorError(ValueError):
    pass


@dataclass(frozen=True)
class PlatformFeeDescriptor:
    rate: Decimal
    exponent: int
    taker_only: bool
    source: str = "clob-market-v2"


@dataclass(frozen=True)
class FeeInclusiveCost:
    principal: Decimal
    fee: Decimal
    maximum_cost: Decimal


def parse_platform_fee_descriptor(
    raw: Any, *, source: str = "clob-market-v2"
) -> PlatformFeeDescriptor:
    try:
        if not isinstance(raw, dict):
            raise ValueError
        if not {"r", "e", "to"}.issubset(raw):
            raise ValueError
        if isinstance(raw["r"], bool) or isinstance(raw["e"], bool):
            raise ValueError
        rate = Decimal(str(raw["r"]))
        exponent_value = Decimal(str(raw["e"]))
        taker_only = raw["to"]
        if not rate.is_finite() or not exponent_value.is_finite():
            raise ValueError
        if rate < 0 or exponent_value < 0:
            raise ValueError
        if exponent_value != exponent_value.to_integral_value():
            raise ValueError
        if not isinstance(taker_only, bool):
            raise ValueError
    except (InvalidOperation, TypeError, ValueError):
        raise FeeDescriptorError("invalid platform fee descriptor") from None

    return PlatformFeeDescriptor(
        rate=rate,
        exponent=int(exponent_value),
        taker_only=taker_only,
        source=source,
    )


def platform_fee(
    descriptor: PlatformFeeDescriptor,
    *,
    price: Decimal,
    shares: Decimal,
    liquidity_role: str,
) -> Decimal:
    if (
        not price.is_finite()
        or price <= 0
        or price >= 1
        or not shares.is_finite()
        or shares < 0
        or liquidity_role not in {"maker", "taker"}
    ):
        raise FeeDescriptorError("invalid platform fee calculation input")
    if liquidity_role == "maker" and descriptor.taker_only:
        return Decimal("0")

    raw_fee = shares * platform_fee_per_share(
        descriptor,
        price=price,
        liquidity_role=liquidity_role,
    )
    return raw_fee.quantize(USDC_QUANTUM, rounding=ROUND_CEILING)


def platform_fee_per_share(
    descriptor: PlatformFeeDescriptor,
    *,
    price: Decimal,
    liquidity_role: str,
) -> Decimal:
    if (
        not price.is_finite()
        or price <= 0
        or price >= 1
        or liquidity_role not in {"maker", "taker"}
    ):
        raise FeeDescriptorError("invalid platform fee calculation input")
    if liquidity_role == "maker" and descriptor.taker_only:
        return Decimal("0")
    probability_factor = (price * (Decimal("1") - price)) ** descriptor.exponent
    return descriptor.rate * probability_factor


def fee_inclusive_cost(
    descriptor: PlatformFeeDescriptor,
    *,
    price: Decimal,
    shares: Decimal,
) -> FeeInclusiveCost:
    principal = price * shares
    fee = platform_fee(
        descriptor,
        price=price,
        shares=shares,
        liquidity_role="taker",
    )
    return FeeInclusiveCost(
        principal=principal,
        fee=fee,
        maximum_cost=principal + fee,
    )
