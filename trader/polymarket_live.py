import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from trader.models import OrderDraft

POLYGON_CHAIN_ID = 137


class MissingCredentials(RuntimeError):
    pass


class CredentialInitializationError(RuntimeError):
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
    def order(self, order_id: str) -> dict[str, Any]: ...
    def trades(self) -> list[dict[str, Any]]: ...
    def positions(self) -> list[dict[str, Any]]: ...
    def account_state(self) -> dict[str, Any]: ...


class PyClobV2Gateway:
    def __init__(
        self,
        sdk: Any,
        sdk_types: Any | None = None,
        *,
        sdk_factory: Any | None = None,
        http_client: Any | None = None,
        configured_funder: str | None = None,
        configured_signature_type: int | None = None,
    ):
        self.sdk = sdk
        self.sdk_types = sdk_types
        self.sdk_factory = sdk_factory
        self.http_client = http_client
        self.configured_funder = configured_funder
        self.configured_signature_type = configured_signature_type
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

    def order(self, order_id: str) -> dict[str, Any]:
        return dict(
            self._with_derived_api_creds_retry(
                lambda: self.sdk.get_order(order_id)
            )
        )

    def trades(self) -> list[dict[str, Any]]:
        return list(self._with_derived_api_creds_retry(self.sdk.get_trades))

    def positions(self) -> list[dict[str, Any]]:
        get_positions = getattr(self.sdk, "get_positions", None)
        if get_positions is None:
            return []
        return list(get_positions())

    def account_state(self) -> dict[str, Any]:
        if self.http_client is None:
            raise RuntimeError("account sync requires an HTTP client")
        profile_wallet = self._resolve_profile_wallet()
        positions = self._data_api_positions(profile_wallet)
        position_value = self._data_api_position_value(profile_wallet, positions)
        (
            balance_response,
            balance_source,
            balance_signature_type,
            balance_matches_configured_order,
        ) = self._collateral_balance(profile_wallet)
        if balance_response is None:
            raise RuntimeError("Polymarket collateral balance is unavailable")
        cash = _decimal_from_base_units(balance_response.get("balance", "0"), 6)
        collateral_allowance = _collateral_allowance(balance_response)
        return {
            "profile_wallet": profile_wallet,
            "positions": positions,
            "cash": cash,
            "position_value": position_value,
            "equity": cash + position_value,
            "open_risk": Decimal("0"),
            "collateral_allowance": collateral_allowance,
            "balance_source": balance_source,
            "balance_signature_type": balance_signature_type,
            "balance_matches_configured_order": balance_matches_configured_order,
            "balance_raw": balance_response,
            "source": "polymarket-official-apis",
        }

    def _resolve_profile_wallet(self) -> str:
        signer_address = _call_first(self.sdk, "get_address")
        profile = _json_get(
            self.http_client,
            "https://gamma-api.polymarket.com/public-profile",
            {"address": signer_address},
        )
        if isinstance(profile, dict):
            proxy_wallet = _first(profile, "proxyWallet", "proxy_wallet")
            if proxy_wallet:
                return str(proxy_wallet)
        if self.configured_funder:
            return self.configured_funder
        return str(signer_address)

    def _data_api_positions(self, profile_wallet: str) -> list[dict[str, Any]]:
        positions = _json_get(
            self.http_client,
            "https://data-api.polymarket.com/positions",
            {"user": profile_wallet, "sizeThreshold": 0},
        )
        return list(positions or [])

    def _data_api_position_value(
        self, profile_wallet: str, positions: list[dict[str, Any]]
    ) -> Decimal:
        response = _json_get(
            self.http_client,
            "https://data-api.polymarket.com/value",
            {"user": profile_wallet},
        )
        if isinstance(response, list) and response:
            value = response[0].get("value")
            if value is not None:
                return Decimal(str(value))
        if isinstance(response, dict) and response.get("value") is not None:
            return Decimal(str(response["value"]))
        return sum(
            (Decimal(str(position.get("currentValue", "0"))) for position in positions),
            Decimal("0"),
        )

    def _collateral_balance(
        self, profile_wallet: str
    ) -> tuple[dict[str, Any] | None, str | None, int | None, bool | None]:
        if self.sdk_factory is None or self.sdk_types is None:
            return None, None, None, None
        first_success = None
        for source, funder, signature_type in self._balance_candidates(profile_wallet):
            client = self.sdk_factory(signature_type, funder)
            try:
                response = self._balance_allowance(client, signature_type)
            except Exception:
                continue
            matches_configured = self._matches_configured_order_identity(
                funder, signature_type
            )
            if first_success is None:
                first_success = (
                    response,
                    source,
                    signature_type,
                    matches_configured,
                )
            if _decimal_from_base_units(response.get("balance", "0"), 6) != 0:
                return response, source, signature_type, matches_configured
        if first_success is not None:
            return first_success
        return None, None, None, None

    def _balance_candidates(self, profile_wallet: str) -> list[tuple[str, str, int]]:
        configured_signature_type = self.configured_signature_type
        configured_funder = self.configured_funder
        candidates: list[tuple[str, str, int]] = []

        def add(source: str, funder: str | None, signature_type: int | None) -> None:
            if funder is None or signature_type is None:
                return
            candidate = (source, funder, int(signature_type))
            if candidate not in candidates:
                candidates.append(candidate)

        add(
            "configured_funder:configured",
            configured_funder,
            configured_signature_type,
        )
        add("profile_wallet:configured", profile_wallet, configured_signature_type)
        add("profile_wallet:1", profile_wallet, 1)
        add("profile_wallet:2", profile_wallet, 2)
        add("profile_wallet:0", profile_wallet, 0)
        return candidates

    def _matches_configured_order_identity(
        self, funder: str, signature_type: int
    ) -> bool:
        if self.configured_funder is None or self.configured_signature_type is None:
            return False
        return (
            funder.lower() == self.configured_funder.lower()
            and signature_type == self.configured_signature_type
        )

    def _balance_allowance(self, client: Any, signature_type: int) -> dict[str, Any]:
        params = self.sdk_types.BalanceAllowanceParams(
            asset_type=self.sdk_types.AssetType.COLLATERAL,
            signature_type=signature_type,
        )
        return dict(
            _with_derived_api_creds_retry_on(
                client, lambda: client.get_balance_allowance(params)
            )
        )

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
    return status_code == 401 or ("401" in message and "Invalid api key" in message)


def _with_derived_api_creds_retry_on(target: Any, operation):
    try:
        return operation()
    except Exception as exc:
        if not _is_invalid_api_key_error(exc):
            raise
        derive_api_key = getattr(target, "derive_api_key", None)
        set_api_creds = getattr(target, "set_api_creds", None)
        if derive_api_key is None or set_api_creds is None:
            raise
        set_api_creds(derive_api_key())
        return operation()


def _json_get(http_client: Any, url: str, params: dict[str, Any]) -> Any:
    response = http_client.get(url, params=params)
    response.raise_for_status()
    return response.json()


def _decimal_from_base_units(value: Any, decimals: int) -> Decimal:
    quant = Decimal(10) ** decimals
    return Decimal(str(value)) / quant


def _collateral_allowance(response: dict[str, Any]) -> Decimal | None:
    raw = response.get("allowance")
    if raw is None:
        raw = response.get("allowances")
    if isinstance(raw, dict):
        values = [Decimal(str(value)) for value in raw.values()]
        if not values:
            return None
        raw_value = min(values)
    elif raw is None:
        return None
    else:
        raw_value = Decimal(str(raw))
    return _decimal_from_base_units(raw_value, 6)


def build_live_gateway_from_env() -> LiveGateway:
    load_local_env()
    private_key = required_env("POLYMARKET_PRIVATE_KEY")
    funder = required_env("POLYMARKET_FUNDER_ADDRESS")
    signature_type = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "3"))

    from py_clob_client_v2 import (
        AssetType,
        BalanceAllowanceParams,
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
    try:
        creds = sdk.derive_api_key()
    except Exception:
        raise CredentialInitializationError(
            "unable to derive Polymarket CLOB API credentials"
        ) from None
    sdk.set_api_creds(creds)

    def sdk_factory(candidate_signature_type: int, candidate_funder: str):
        client = ClobClient(
            "https://clob.polymarket.com",
            key=private_key,
            chain_id=POLYGON_CHAIN_ID,
            signature_type=candidate_signature_type,
            funder=candidate_funder,
        )
        client.set_api_creds(creds)
        return client

    sdk_types = type(
        "SdkTypes",
        (),
        {
            "AssetType": AssetType,
            "BalanceAllowanceParams": BalanceAllowanceParams,
            "OrderArgs": OrderArgs,
            "OrderType": OrderType,
            "PartialCreateOrderOptions": PartialCreateOrderOptions,
            "Side": Side,
        },
    )
    import httpx

    return PyClobV2Gateway(
        sdk,
        sdk_types,
        sdk_factory=sdk_factory,
        http_client=httpx.Client(timeout=20),
        configured_funder=funder,
        configured_signature_type=signature_type,
    )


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
