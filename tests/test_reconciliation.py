from decimal import Decimal

import pytest

from trader.reconciliation import (
    ReconciliationError,
    attribute_trade,
    normalize_order_status,
)


def test_normalize_order_status_strips_prefix_and_spelling_variants() -> None:
    assert normalize_order_status("ORDER_STATUS_LIVE") == "live"
    assert normalize_order_status("CANCELED") == "cancelled"
    assert normalize_order_status("ORDER_STATUS_DELAYED") == "delayed"


def test_attribute_trade_uses_top_level_values_for_taker_order() -> None:
    trade = {
        "id": "trade-1",
        "taker_order_id": "remote-1",
        "asset_id": "token-home",
        "side": "BUY",
        "price": "0.40",
        "size": "8",
        "status": "CONFIRMED",
        "match_time": "2026-07-12T00:01:00Z",
        "trader_side": "TAKER",
        "fee_rate_bps": "30",
        "maker_orders": [],
    }

    fill = attribute_trade(trade, "remote-1")

    assert fill is not None
    assert fill.remote_trade_id == "trade-1"
    assert fill.status == "confirmed"
    assert fill.token_id == "token-home"
    assert fill.side == "BUY"
    assert fill.price == Decimal("0.40")
    assert fill.size == Decimal("8")
    assert fill.liquidity_role == "taker"
    assert fill.fee_rate == Decimal("30")
    assert fill.fee_amount is None


def test_attribute_trade_uses_only_matching_maker_component() -> None:
    trade = {
        "id": "trade-2",
        "taker_order_id": "other-taker",
        "asset_id": "taker-token",
        "side": "SELL",
        "price": "0.45",
        "size": "20",
        "status": "CONFIRMED",
        "match_time": "2026-07-12T00:02:00Z",
        "maker_orders": [
            {
                "order_id": "remote-1",
                "asset_id": "token-home",
                "side": "BUY",
                "price": "0.40",
                "matched_amount": "5",
                "fee_rate_bps": "30",
            },
            {
                "order_id": "other-maker",
                "asset_id": "token-home",
                "side": "BUY",
                "price": "0.41",
                "matched_amount": "15",
            },
        ],
    }

    fill = attribute_trade(trade, "remote-1")

    assert fill is not None
    assert fill.token_id == "token-home"
    assert fill.side == "BUY"
    assert fill.price == Decimal("0.40")
    assert fill.size == Decimal("5")
    assert fill.liquidity_role == "maker"
    assert fill.fee_amount == Decimal("0")


def test_attribute_trade_ignores_unrelated_wallet_trade() -> None:
    trade = {
        "id": "trade-3",
        "taker_order_id": "other",
        "maker_orders": [{"order_id": "also-other"}],
    }

    assert attribute_trade(trade, "remote-1") is None


def test_attribute_trade_rejects_ambiguous_maker_components() -> None:
    trade = {
        "id": "trade-4",
        "taker_order_id": "other",
        "maker_orders": [
            {"order_id": "remote-1"},
            {"order_id": "remote-1"},
        ],
    }

    with pytest.raises(ReconciliationError, match="ambiguous"):
        attribute_trade(trade, "remote-1")


def test_attribute_trade_preserves_nonconfirmed_status() -> None:
    trade = {
        "id": "trade-5",
        "taker_order_id": "remote-1",
        "asset_id": "token-home",
        "side": "BUY",
        "price": "0.40",
        "size": "5",
        "status": "RETRYING",
        "match_time": "2026-07-12T00:02:00Z",
    }

    fill = attribute_trade(trade, "remote-1")

    assert fill is not None
    assert fill.status == "retrying"
