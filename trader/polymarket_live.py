import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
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
    def __init__(self, sdk: Any, sdk_types: Any | None = None):
        self.sdk = sdk
        self.sdk_types = sdk_types
        self._derived_api_creds = False

    def post_gtd(self, draft: OrderDraft) -> RemoteOrder:
        if draft.expires_at is None:
            raise ValueError("GTD order requires expires_at")
        if self.sdk_types is not None:
            response = self._post_gtd_v2(draft)
        else:
            response = self._post_gtd_legacy_fake(draft)
        order_id = response.get("orderID") or response.get("id")
        if order_id is None:
            raise ValueError("remote order response missing order id")
        return RemoteOrder(
            order_id=str(order_id),
            status=str(response.get("status", "")).lower(),
            raw=response,
        )

    def _post_gtd_v2(self, draft: OrderDraft) -> dict[str, Any]:
        expiration = int(draft.expires_at.timestamp())  # type: ignore[union-attr]
        side = getattr(self.sdk_types.Side, draft.side)
        order_args = self.sdk_types.OrderArgs(
            token_id=draft.token_id,
            price=draft.price,
            size=draft.size,
            side=side,
            expiration=expiration,
        )
        options = self.sdk_types.PartialCreateOrderOptions()
        return self.sdk.create_and_post_order(
            order_args=order_args,
            options=options,
            order_type=self.sdk_types.OrderType.GTD,
        )

    def _post_gtd_legacy_fake(self, draft: OrderDraft) -> dict[str, Any]:
        args = {
            "token_id": draft.token_id,
            "side": draft.side,
            "price": draft.price,
            "size": draft.size,
            "expiration": int(draft.expires_at.timestamp()),  # type: ignore[union-attr]
        }
        signed_order = self.sdk.create_order(args, {"order_type": "GTD"})
        return self.sdk.post_order(signed_order, "GTD")

    def cancel_all(self) -> dict[str, Any]:
        return self.sdk.cancel_all()

    def open_orders(self) -> list[dict[str, Any]]:
        return list(
            self._with_derived_api_creds_retry(
                lambda: _call_first(self.sdk, "get_open_orders", "get_orders")
            )
        )

    def trades(self) -> list[dict[str, Any]]:
        return list(self._with_derived_api_creds_retry(self.sdk.get_trades))

    def positions(self) -> list[dict[str, Any]]:
        get_positions = getattr(self.sdk, "get_positions", None)
        if get_positions is None:
            return []
        return list(get_positions())

    def _with_derived_api_creds_retry(self, operation):
        try:
            return operation()
        except Exception as exc:
            if self._derived_api_creds or not _is_invalid_api_key_error(exc):
                raise
            derive_api_key = getattr(self.sdk, "derive_api_key", None)
            set_api_creds = getattr(self.sdk, "set_api_creds", None)
            if derive_api_key is None or set_api_creds is None:
                raise
            set_api_creds(derive_api_key())
            self._derived_api_creds = True
            return operation()


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise MissingCredentials(f"missing required credential: {name}")
    return value


def load_local_env(path: Path | None = None) -> None:
    env_path = path or Path.cwd() / ".env.local"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped.removeprefix("export ").strip()
        name, separator, value = stripped.partition("=")
        if not separator:
            continue
        name = name.strip()
        if not name or name in os.environ:
            continue
        os.environ[name] = _unquote_env_value(value.strip())


def _unquote_env_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _call_first(target: Any, *method_names: str) -> Any:
    for method_name in method_names:
        method = getattr(target, method_name, None)
        if method is not None:
            return method()
    names = ", ".join(method_names)
    raise AttributeError(f"{type(target).__name__} has none of: {names}")


def _is_invalid_api_key_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    message = str(exc)
    return status_code == 401 or (
        "401" in message and "Invalid api key" in message
    )


def build_live_gateway_from_env() -> LiveGateway:
    load_local_env()
    private_key = required_env("POLYMARKET_PRIVATE_KEY")
    api_key = required_env("POLYMARKET_API_KEY")
    api_secret = required_env("POLYMARKET_API_SECRET")
    api_passphrase = required_env("POLYMARKET_API_PASSPHRASE")
    funder = required_env("POLYMARKET_FUNDER_ADDRESS")
    signature_type = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "3"))

    from py_clob_client_v2 import (
        ApiCreds,
        ClobClient,
        OrderArgs,
        OrderType,
        PartialCreateOrderOptions,
        Side,
    )

    sdk = ClobClient(
        "https://clob.polymarket.com",
        key=private_key,
        chain_id=POLYGON_CHAIN_ID,
        signature_type=signature_type,
        funder=funder,
    )
    sdk.set_api_creds(
        ApiCreds(
            api_key=api_key,
            api_secret=api_secret,
            api_passphrase=api_passphrase,
        )
    )
    sdk_types = type(
        "SdkTypes",
        (),
        {
            "OrderArgs": OrderArgs,
            "OrderType": OrderType,
            "PartialCreateOrderOptions": PartialCreateOrderOptions,
            "Side": Side,
        },
    )
    return PyClobV2Gateway(sdk, sdk_types)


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
