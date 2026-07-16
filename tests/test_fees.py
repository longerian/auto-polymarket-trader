from decimal import Decimal

import pytest

from trader.fees import (
    FeeDescriptorError,
    PlatformFeeDescriptor,
    fee_inclusive_cost,
    parse_platform_fee_descriptor,
    platform_fee,
)


def test_parse_observed_v2_platform_fee_descriptor() -> None:
    descriptor = parse_platform_fee_descriptor(
        {"r": 0.05, "e": 1, "to": True}
    )

    assert descriptor == PlatformFeeDescriptor(
        rate=Decimal("0.05"),
        exponent=1,
        taker_only=True,
        source="clob-market-v2",
    )


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"r": 0.05, "e": 1},
        {"r": True, "e": 1, "to": True},
        {"r": "NaN", "e": 1, "to": True},
        {"r": -0.01, "e": 1, "to": True},
        {"r": 0.05, "e": -1, "to": True},
        {"r": 0.05, "e": 1.5, "to": True},
        {"r": 0.05, "e": 1, "to": "true"},
    ],
)
def test_parse_rejects_missing_or_unsupported_descriptor(raw) -> None:
    with pytest.raises(FeeDescriptorError, match="invalid platform fee descriptor"):
        parse_platform_fee_descriptor(raw)


def test_platform_fee_matches_observed_five_share_trade() -> None:
    descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )

    fee = platform_fee(
        descriptor,
        price=Decimal("0.74"),
        shares=Decimal("5"),
        liquidity_role="taker",
    )
    cost = fee_inclusive_cost(
        descriptor,
        price=Decimal("0.74"),
        shares=Decimal("5"),
    )

    assert fee == Decimal("0.048100")
    assert cost.principal == Decimal("3.70")
    assert cost.fee == Decimal("0.048100")
    assert cost.maximum_cost == Decimal("3.748100")


def test_platform_fee_rounds_up_to_usdc_precision() -> None:
    descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.01"), exponent=1, taker_only=True
    )

    fee = platform_fee(
        descriptor,
        price=Decimal("0.333"),
        shares=Decimal("0.01"),
        liquidity_role="taker",
    )

    assert fee == Decimal("0.000023")


def test_taker_only_descriptor_charges_no_maker_fee() -> None:
    descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )

    assert platform_fee(
        descriptor,
        price=Decimal("0.74"),
        shares=Decimal("5"),
        liquidity_role="maker",
    ) == Decimal("0")


def test_non_taker_only_descriptor_charges_maker_fee() -> None:
    descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=False
    )

    assert platform_fee(
        descriptor,
        price=Decimal("0.74"),
        shares=Decimal("5"),
        liquidity_role="maker",
    ) == Decimal("0.048100")


@pytest.mark.parametrize(
    ("price", "shares", "role"),
    [
        (Decimal("0"), Decimal("1"), "taker"),
        (Decimal("1"), Decimal("1"), "taker"),
        (Decimal("0.5"), Decimal("-1"), "taker"),
        (Decimal("0.5"), Decimal("1"), "unknown"),
    ],
)
def test_platform_fee_rejects_invalid_inputs(price, shares, role) -> None:
    descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )

    with pytest.raises(FeeDescriptorError):
        platform_fee(
            descriptor,
            price=price,
            shares=shares,
            liquidity_role=role,
        )
