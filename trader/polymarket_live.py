import logging
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

from trader.fees import (
    PlatformFeeDescriptor,
    parse_platform_fee_descriptor,
)
from trader.models import OrderDraft
from trader.polymarket_public import _assert_polymarket_host

POLYGON_CHAIN_ID = 137

logger = logging.getLogger(__name__)


class MissingCredentials(RuntimeError):
    pass


class CredentialInitializationError(RuntimeError):
    pass


class PlatformFeeUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class RemoteOrder:
    order_id: str
    status: str
    raw: dict[str, Any]


@dataclass(frozen=True)
class PreparedOrder:
    order_id: str
    signed_order: Any
    order_type: Any


class LiveGateway(Protocol):
    def prepare_gtd(self, draft: OrderDraft) -> PreparedOrder: ...
    def post_prepared_gtd(self, prepared: PreparedOrder) -> RemoteOrder: ...
    def post_gtd(self, draft: OrderDraft) -> RemoteOrder: ...
    def cancel_all(self) -> dict[str, Any]: ...
    def open_orders(self) -> list[dict[str, Any]]: ...
    def order(self, order_id: str) -> dict[str, Any]: ...
    def trades(self) -> list[dict[str, Any]]: ...
    def positions(self) -> list[dict[str, Any]]: ...
    def account_state(self) -> dict[str, Any]: ...
    def platform_fee_descriptor(self, token_id: str) -> PlatformFeeDescriptor: ...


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

    def prepare_gtd(self, draft: OrderDraft) -> PreparedOrder:
        if draft.expires_at is None:
            raise ValueError("GTD order requires expires_at")
        if self.sdk_types is None:
            raise TypeError("two-phase order preparation requires the pinned v2 SDK")
        expiration = int(draft.expires_at.timestamp())
        side = getattr(self.sdk_types.Side, draft.side)
        order_args = self.sdk_types.OrderArgs(
            token_id=draft.token_id,
            price=draft.price,
            size=draft.size,
            side=side,
            expiration=expiration,
        )
        neg_risk = bool(self.sdk.get_neg_risk(draft.token_id))
        options = self.sdk_types.PartialCreateOrderOptions(neg_risk=neg_risk)
        signed_order = self.sdk.create_order(order_args, options)
        order_id = _authoritative_order_id(
            self.sdk, signed_order, neg_risk=neg_risk
        )
        return PreparedOrder(
            order_id=order_id,
            signed_order=signed_order,
            order_type=self.sdk_types.OrderType.GTD,
        )

    def post_prepared_gtd(self, prepared: PreparedOrder) -> RemoteOrder:
        response = self.sdk.post_order(prepared.signed_order, prepared.order_type)
        response_id = response.get("orderID") or response.get("id")
        if response_id is None:
            raise ValueError("remote order response missing order id")
        if str(response_id).casefold() != prepared.order_id.casefold():
            raise ValueError(
                "remote order response identity does not match signed order"
            )
        return RemoteOrder(
            order_id=str(response_id),
            status=str(response.get("status", "")).lower(),
            raw=response,
        )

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

    def platform_fee_descriptor(self, token_id: str) -> PlatformFeeDescriptor:
        if self.http_client is None:
            raise PlatformFeeUnavailable(
                "authoritative platform fee is unavailable"
            )
        try:
            token_market = _json_get(
                self.http_client,
                f"https://clob.polymarket.com/markets-by-token/{token_id}",
                {},
            )
            condition_id = (
                token_market.get("condition_id")
                if isinstance(token_market, dict)
                else None
            )
            if not condition_id:
                raise ValueError
            market = _json_get(
                self.http_client,
                f"https://clob.polymarket.com/clob-markets/{condition_id}",
                {},
            )
            if not isinstance(market, dict) or "fd" not in market:
                raise ValueError
            return parse_platform_fee_descriptor(market["fd"])
        except Exception:
            raise PlatformFeeUnavailable(
                "authoritative platform fee is unavailable"
            ) from None

    def account_state(self) -> dict[str, Any]:
        if self.http_client is None:
            raise RuntimeError("account sync requires an HTTP client")
        signer_address = str(_call_first(self.sdk, "get_address"))
        profile_wallet = self._resolve_profile_wallet(signer_address)
        identity_matches, identity_reason = _validate_order_identity(
            configured_funder=self.configured_funder,
            signature_type=self.configured_signature_type,
            signer_address=signer_address,
            profile_wallet=profile_wallet,
        )
        data_wallet = profile_wallet or signer_address
        positions = self._data_api_positions(data_wallet)
        activities = self._data_api_activity(data_wallet)
        position_value = self._data_api_position_value(data_wallet, positions)
        (
            balance_response,
            balance_source,
            balance_signature_type,
        ) = self._collateral_balance(profile_wallet)
        if balance_response is None:
            raise RuntimeError("Polymarket collateral balance is unavailable")
        cash = _decimal_from_base_units(balance_response.get("balance", "0"), 6)
        collateral_allowance = _collateral_allowance(balance_response)
        return {
            "signer_address": signer_address,
            "profile_wallet": profile_wallet,
            "positions": positions,
            "activities": activities,
            "cash": cash,
            "position_value": position_value,
            "equity": cash + position_value,
            "open_risk": Decimal("0"),
            "collateral_allowance": collateral_allowance,
            "balance_source": balance_source,
            "balance_signature_type": balance_signature_type,
            "balance_matches_configured_order": identity_matches,
            "account_identity_reason": identity_reason,
            "balance_raw": balance_response,
            "source": "polymarket-official-apis",
        }

    def _resolve_profile_wallet(self, signer_address: str) -> str | None:
        """Resolve the Polymarket proxy (profile) wallet for the signer.

        Issue #522 fallback chain (gamma-api returned domain-wide 421
        Misdirected on 2026-11-07):
          1. gamma public-profile (source of truth when reachable) — now
             with redirects followed (10/21 301 incident root cure);
          2. data-api v2 profile — audited 2026-11-07: /v2/public-profile
             is 404, /public-profile is 410, and no profile/proxy-wallet
             endpoint exists on data-api v2 or CLOB, so this chain has no
             intermediate rung left;
          3. configured_funder — the POLYMARKET_FUNDER_ADDRESS from .env,
             which in production IS the proxy wallet. This keeps account
             sync working whenever gamma is unreachable.
        """
        # P2-1 (review #525): only an infrastructure ERROR justifies the
        # configured_funder fallback. A healthy gamma that answers 200 with
        # no proxyWallet for this signer is an authoritative "unknown
        # signer" verdict — falling back there would silently mask a
        # misconfigured signer key (fail-open). Keep that path fail-closed.
        state, profile = self._gamma_public_profile(signer_address)
        if state == "ok":
            return profile
        if state == "no_profile":
            logger.warning(
                "gamma public-profile answered 200 but has no proxyWallet "
                "for signer; treating signer as unknown and NOT falling "
                "back to configured funder (issue #522 review P2-1)"
            )
            return None
        candidate = _normalize_eth_address(self.configured_funder)
        if candidate is not None:
            logger.warning(
                "gamma public-profile unavailable; falling back to "
                "configured funder as proxy wallet (issue #522)"
            )
            return candidate
        logger.warning(
            "gamma public-profile unavailable and no configured funder; "
            "proxy wallet unresolved (issue #522)"
        )
        return None

    def _gamma_public_profile(
        self, signer_address: str
    ) -> tuple[str, str | None]:
        """Returns (state, wallet): state in {ok, no_profile, error}."""
        try:
            profile = _json_get(
                self.http_client,
                "https://gamma-api.polymarket.com/public-profile",
                {"address": signer_address},
            )
        except Exception as exc:
            logger.warning(
                "gamma public-profile request failed (%s); trying "
                "configured_funder fallback (issue #522)",
                exc,
            )
            return "error", None
        if isinstance(profile, dict):
            proxy_wallet = _first(profile, "proxyWallet", "proxy_wallet")
            if proxy_wallet:
                return "ok", str(proxy_wallet)
        return "no_profile", None

    @staticmethod
    def _unwrap_data(response: Any) -> Any:
        """Unwrap Data API v2 envelope (responses wrap payloads in a `data` list)."""
        if isinstance(response, dict) and "data" in response:
            return response["data"]
        return response

    def _data_api_positions(self, profile_wallet: str) -> list[dict[str, Any]]:
        positions = _json_get(
            self.http_client,
            "https://data-api.polymarket.com/v2/positions",
            {"user": profile_wallet, "sizeThreshold": 0},
        )
        positions = self._unwrap_data(positions)
        return list(positions or [])

    def _data_api_position_value(
        self, profile_wallet: str, positions: list[dict[str, Any]]
    ) -> Decimal:
        response = _json_get(
            self.http_client,
            "https://data-api.polymarket.com/v2/value",
            {"user": profile_wallet},
        )
        response = self._unwrap_data(response)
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

    def _data_api_activity(self, profile_wallet: str) -> list[dict[str, Any]]:
        """Fetch activity via Data API v2 cursor pagination.

        v2 removed the ``offset`` query param (400: "pages are
        cursor-only"); pagination follows ``pagination.next_cursor``
        from each response until exhausted or the hard row cap.
        """
        rows: list[dict[str, Any]] = []
        limit = 500
        hard_cap = 10_000
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"user": profile_wallet, "limit": limit}
            if cursor is not None:
                params["cursor"] = cursor
            response = _json_get(
                self.http_client,
                "https://data-api.polymarket.com/v2/activity",
                params,
            )
            envelope = response if isinstance(response, dict) else {}
            page = list(self._unwrap_data(response) or [])
            rows.extend(item for item in page if isinstance(item, dict))
            if len(rows) >= hard_cap:
                break
            pagination = envelope.get("pagination") or {}
            cursor = pagination.get("next_cursor")
            if not cursor or not pagination.get("has_more"):
                break
        return rows

    def _collateral_balance(
        self, profile_wallet: str | None
    ) -> tuple[dict[str, Any] | None, str | None, int | None]:
        if self.sdk_factory is None or self.sdk_types is None:
            return None, None, None
        first_success = None
        for source, funder, signature_type in self._balance_candidates(profile_wallet):
            client = self.sdk_factory(signature_type, funder)
            try:
                response = self._balance_allowance(client, signature_type)
            except Exception:
                continue
            if first_success is None:
                first_success = (
                    response,
                    source,
                    signature_type,
                )
            if _decimal_from_base_units(response.get("balance", "0"), 6) != 0:
                return response, source, signature_type
        if first_success is not None:
            return first_success
        return None, None, None

    def _balance_candidates(
        self, profile_wallet: str | None
    ) -> list[tuple[str, str, int]]:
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


# Keys in .env.local that should override the global environment (both upper
# and lower case variants) so the trader can fix proxy scheme issues without
# touching system env.  httpx on Linux reads the lower-case variant first.
_FORCE_OVERRIDE_KEYS = frozenset({
    "ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY",
    "all_proxy", "http_proxy", "https_proxy",
})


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
        if not name or (name in os.environ and name not in _FORCE_OVERRIDE_KEYS):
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
    response = http_client.get(url, params=params, follow_redirects=True)
    _assert_polymarket_host(response, url)
    response.raise_for_status()
    return response.json()


def _validate_order_identity(
    *,
    configured_funder: str | None,
    signature_type: int | None,
    signer_address: str | None,
    profile_wallet: str | None,
) -> tuple[bool, str]:
    funder = _normalize_eth_address(configured_funder)
    signer = _normalize_eth_address(signer_address)
    profile = _normalize_eth_address(profile_wallet)
    if funder is None or signer is None:
        return False, "invalid_account_address"
    if signature_type == 0:
        if funder == signer:
            return True, "matched_eoa"
        return False, "funder_signer_mismatch"
    if signature_type in {1, 2, 3}:
        if profile is None:
            return False, "proxy_unresolved"
        if funder == profile:
            return True, "matched_proxy"
        return False, "funder_proxy_mismatch"
    return False, "unsupported_signature_type"


def _authoritative_order_id(
    sdk: Any, signed_order: Any, *, neg_risk: bool
) -> str:
    from py_clob_client_v2.config import get_contract_config
    from py_clob_client_v2.order_utils.exchange_order_builder_v1 import (
        ExchangeOrderBuilderV1,
    )
    from py_clob_client_v2.order_utils.exchange_order_builder_v2 import (
        ExchangeOrderBuilderV2,
    )
    from py_clob_client_v2.order_utils.model.order_data_v1 import SignedOrderV1
    from py_clob_client_v2.order_utils.model.order_data_v2 import SignedOrderV2

    signer = getattr(sdk, "signer", None)
    if signer is None:
        raise TypeError("SDK signer is unavailable for order identity derivation")
    chain_id = int(signer.get_chain_id())
    contracts = get_contract_config(chain_id)
    if isinstance(signed_order, SignedOrderV1):
        contract = (
            contracts.neg_risk_exchange if neg_risk else contracts.exchange
        )
        builder = ExchangeOrderBuilderV1(contract, chain_id, signer)
    elif isinstance(signed_order, SignedOrderV2):
        contract = (
            contracts.neg_risk_exchange_v2 if neg_risk else contracts.exchange_v2
        )
        builder = ExchangeOrderBuilderV2(contract, chain_id, signer)
    else:
        raise TypeError("unsupported signed order type")
    typed_data = builder.build_order_typed_data(signed_order)
    return str(builder.build_order_hash(typed_data))


def _normalize_eth_address(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip().lower()
    if re.fullmatch(r"0x[0-9a-f]{40}", normalized) is None:
        return None
    return normalized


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
    creds = None
    for _attempt in range(4):
        try:
            creds = sdk.derive_api_key()
            break
        except Exception:
            import time as _time
            _time.sleep(2)
    if creds is None:
        raise CredentialInitializationError(
            "unable to derive Polymarket CLOB API credentials after retries"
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
