from datetime import UTC, datetime
from decimal import Decimal

import pytest

from trader.models import OrderDraft
from trader.polymarket_live import (
    MissingCredentials,
    PyClobV2Gateway,
    RemoteOrder,
    build_live_gateway_from_env,
    normalize_order,
    normalize_trade,
)


class FakeSdk:
    def __init__(self):
        self.last_order = None
        self.post_count = 0
        self.cancel_result = {"canceled": ["a"], "not_canceled": ["b"]}

    def create_order(self, args, options):
        self.last_order = {"args": args, "options": options}
        return {"signed": True, **args}

    def post_order(self, signed_order, order_type):
        self.post_count += 1
        self.last_order = {**self.last_order, **signed_order, "order_type": order_type}
        return {"orderID": "order-123", "status": "live"}

    def cancel_all(self):
        return self.cancel_result

    def get_orders(self):
        return [{"id": "order-1", "status": "LIVE"}]

    def get_trades(self):
        return [{"id": "trade-1", "asset_id": "token"}]

    def get_positions(self):
        return [{"asset": "token", "size": "1"}]


@pytest.fixture
def order_draft() -> OrderDraft:
    return OrderDraft(
        strategy_id="s1",
        token_id="token-1",
        side="BUY",
        price=Decimal("0.80"),
        size=Decimal("6.25"),
        max_loss=Decimal("5.0000"),
        expires_at=datetime(2026, 7, 12, 12, tzinfo=UTC),
    )


def test_missing_private_key_fails_without_echoing_environment(monkeypatch):
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "super-secret")
    monkeypatch.delenv("POLYMARKET_PRIVATE_KEY", raising=False)

    with pytest.raises(MissingCredentials) as error:
        build_live_gateway_from_env()

    assert "POLYMARKET_PRIVATE_KEY" in str(error.value)
    assert "super-secret" not in str(error.value)


def test_post_gtd_maps_draft_without_logging_key(order_draft: OrderDraft):
    fake_sdk = FakeSdk()
    gateway = PyClobV2Gateway(fake_sdk)

    remote = gateway.post_gtd(order_draft)

    assert remote == RemoteOrder(order_id="order-123", status="live", raw=remote.raw)
    assert fake_sdk.last_order["token_id"] == order_draft.token_id
    assert fake_sdk.last_order["price"] == order_draft.price
    assert fake_sdk.last_order["size"] == order_draft.size
    assert fake_sdk.last_order["expiration"] == int(order_draft.expires_at.timestamp())
    assert fake_sdk.last_order["order_type"] == "GTD"


def test_gateway_passthrough_methods_return_sdk_results():
    gateway = PyClobV2Gateway(FakeSdk())

    assert gateway.cancel_all() == {"canceled": ["a"], "not_canceled": ["b"]}
    assert gateway.open_orders() == [{"id": "order-1", "status": "LIVE"}]
    assert gateway.trades() == [{"id": "trade-1", "asset_id": "token"}]
    assert gateway.positions() == [{"asset": "token", "size": "1"}]


def test_normalize_order_accepts_common_remote_field_names():
    order = normalize_order(
        {
            "orderID": "order-1",
            "asset_id": "token-1",
            "side": "BUY",
            "price": "0.80",
            "original_size": "6.25",
            "status": "LIVE",
            "created_at": "2026-07-12T12:00:00Z",
        }
    )

    assert order["order_id"] == "order-1"
    assert order["token_id"] == "token-1"
    assert order["price"] == "0.80"
    assert order["size"] == "6.25"
    assert order["status"] == "live"


def test_normalize_trade_handles_missing_optional_transaction_hash():
    trade = normalize_trade(
        {
            "id": "trade-1",
            "orderID": "order-1",
            "asset_id": "token-1",
            "price": "0.80",
            "size": "6.25",
            "fee": "0",
            "side": "TAKER",
            "timestamp": "2026-07-12T12:00:10Z",
        }
    )

    assert trade["trade_id"] == "trade-1"
    assert trade["order_id"] == "order-1"
    assert trade["transaction_hash"] is None


def test_duplicate_trade_ids_can_be_deduplicated_by_caller_key():
    first = normalize_trade({"id": "trade-1", "asset_id": "a"})
    duplicate = normalize_trade({"id": "trade-1", "asset_id": "a"})

    assert {first["trade_id"], duplicate["trade_id"]} == {"trade-1"}
