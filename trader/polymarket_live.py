import os
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from trader.models import OrderDraft

POLYGON_CHAIN_ID = 137


class MissingCredentials(RuntimeError):
    pass


@dataclass(frozen=True)
class RemoteOrder:
    order_id: str
    status: str
    raw: dict[str, Any]


class LiveGateway(Protocol):
    def post_gtd(self, draft: OrderDraft) -> RemoteOrder: ...
    def cancel_all(self) -> dict[str, Any]: ...
    def open_orders(self) -> list[dict[str, Any]]: ...
    def trades(self) -> list[dict[str, Any]]: ...
    def positions(self) -> list[dict[str, Any]]: ...


class PyClobV2Gateway:
    def __init__(self, sdk: Any):
        self.sdk = sdk

    def post_gtd(self, draft: OrderDraft) -> RemoteOrder:
        if draft.expires_at is None:
            raise ValueError("GTD order requires expires_at")
        args = {
            "token_id": draft.token_id,
            "side": draft.side,
            "price": draft.price,
            "size": draft.size,
            "expiration": int(draft.expires_at.timestamp()),
        }
        options = {"order_type": "GTD"}
        signed_order = self.sdk.create_order(args, options)
        response = self.sdk.post_order(signed_order, "GTD")
        return RemoteOrder(
            order_id=str(response.get("orderID") or response.get("id")),
            status=str(response.get("status", "")).lower(),
            raw=response,
        )

    def cancel_all(self) -> dict[str, Any]:
        return self.sdk.cancel_all()

    def open_orders(self) -> list[dict[str, Any]]:
        return list(self.sdk.get_orders())

    def trades(self) -> list[dict[str, Any]]:
        return list(self.sdk.get_trades())

    def positions(self) -> list[dict[str, Any]]:
        return list(self.sdk.get_positions())


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise MissingCredentials(f"missing required credential: {name}")
    return value


def build_live_gateway_from_env() -> LiveGateway:
    private_key = required_env("POLYMARKET_PRIVATE_KEY")
    api_key = required_env("POLYMARKET_API_KEY")
    api_secret = required_env("POLYMARKET_API_SECRET")
    api_passphrase = required_env("POLYMARKET_API_PASSPHRASE")
    funder = required_env("POLYMARKET_FUNDER_ADDRESS")
    signature_type = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "3"))

    from py_clob_client.client import ClobClient

    sdk = ClobClient(
        "https://clob.polymarket.com",
        key=private_key,
        chain_id=POLYGON_CHAIN_ID,
        signature_type=signature_type,
        funder=funder,
    )
    sdk.set_api_creds(
        {
            "api_key": api_key,
            "api_secret": api_secret,
            "api_passphrase": api_passphrase,
        }
    )
    return PyClobV2Gateway(sdk)


def normalize_order(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "order_id": _first(raw, "order_id", "orderID", "id"),
        "status": str(_first(raw, "status", default="")).lower(),
        "token_id": _first(raw, "token_id", "asset_id", "asset"),
        "side": _first(raw, "side"),
        "price": _decimal_string(_first(raw, "price", default="0")),
        "size": _decimal_string(
            _first(raw, "size", "original_size", "remaining_size", default="0")
        ),
        "created_at": _first(raw, "created_at", "createdAt", "timestamp"),
        "raw": raw,
    }


def normalize_trade(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "trade_id": _first(raw, "trade_id", "id", "tradeID"),
        "order_id": _first(raw, "order_id", "orderID"),
        "token_id": _first(raw, "token_id", "asset_id", "asset"),
        "price": _decimal_string(_first(raw, "price", default="0")),
        "size": _decimal_string(_first(raw, "size", default="0")),
        "matched_at": _first(raw, "matched_at", "timestamp", "created_at"),
        "fee": _decimal_string(_first(raw, "fee", default="0")),
        "liquidity_side": _first(raw, "liquidity_side", "side"),
        "transaction_hash": _first(raw, "transaction_hash", "transactionHash"),
        "raw": raw,
    }


def _first(raw: dict[str, Any], *names: str, default=None):
    for name in names:
        value = raw.get(name)
        if value is not None:
            return value
    return default


def _decimal_string(value) -> str:
    return str(Decimal(str(value)))
