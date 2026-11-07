import httpx
import sys
import types
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from trader.models import OrderDraft
from trader.polymarket_live import (
    MissingCredentials,
    PlatformFeeUnavailable,
    PyClobV2Gateway,
    RemoteOrder,
    build_live_gateway_from_env,
    normalize_order,
    normalize_trade,
)

SIGNER = "0x010cdf8cf8b80eca694b179a2be2ecfa4be55f86"
PROXY = "0x47a758abaae5f64acaece75090cc5bd9acb8a732"
OTHER = "0x363e000000000000000000000000000000004e93"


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

    def create_and_post_order(self, *, order_args, options, order_type):
        self.post_count += 1
        self.last_order = {
            "order_args": order_args,
            "options": options,
            "order_type": order_type,
        }
        return {"orderID": "order-123", "status": "live"}

    def cancel_all(self):
        return self.cancel_result

    def get_orders(self):
        return [{"id": "order-1", "status": "LIVE"}]

    def get_trades(self):
        return [{"id": "trade-1", "asset_id": "token"}]

    def get_positions(self):
        return [{"asset": "token", "size": "1"}]


class MissingOrderIdSdk(FakeSdk):
    def create_and_post_order(self, *, order_args, options, order_type):
        return {"status": "live"}


class CurrentReadOnlySdk:
    def __init__(self):
        self.cancel_result = {"canceled": [], "not_canceled": []}

    def cancel_all(self):
        return self.cancel_result

    def get_open_orders(self):
        return [{"id": "order-current", "status": "LIVE"}]

    def get_trades(self):
        return [{"id": "trade-current", "asset_id": "token"}]

    def get_order(self, order_id):
        return {"id": order_id, "status": "ORDER_STATUS_LIVE"}

    def get_address(self):
        return SIGNER


class InvalidApiKeyReadOnlySdk(CurrentReadOnlySdk):
    def __init__(self):
        super().__init__()
        self.creds_refreshes = 0
        self.open_order_calls = 0

    def get_open_orders(self):
        self.open_order_calls += 1
        if self.open_order_calls == 1:
            raise RuntimeError(
                "PolyApiException[status_code=401, "
                "error_message={'error': 'Unauthorized/Invalid api key'}]"
            )
        return [{"id": "order-after-refresh", "status": "LIVE"}]

    def derive_api_key(self):
        return {"api_key": "derived"}

    def set_api_creds(self, creds):
        assert creds == {"api_key": "derived"}
        self.creds_refreshes += 1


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


def test_missing_private_key_fails_without_echoing_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "super-secret")
    monkeypatch.delenv("POLYMARKET_PRIVATE_KEY", raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(MissingCredentials) as error:
        build_live_gateway_from_env()

    assert "POLYMARKET_PRIVATE_KEY" in str(error.value)
    assert "super-secret" not in str(error.value)


def test_post_gtd_maps_draft_without_logging_key(order_draft: OrderDraft):
    fake_sdk = FakeSdk()
    sdk_types = _fake_sdk_types()
    gateway = PyClobV2Gateway(fake_sdk, sdk_types)

    remote = gateway.post_gtd(order_draft)

    assert remote == RemoteOrder(order_id="order-123", status="live", raw=remote.raw)
    assert fake_sdk.last_order["order_args"].token_id == order_draft.token_id
    assert fake_sdk.last_order["order_args"].price == order_draft.price
    assert fake_sdk.last_order["order_args"].size == order_draft.size
    assert fake_sdk.last_order["order_args"].side == sdk_types.Side.BUY
    assert fake_sdk.last_order["order_args"].expiration == int(
        order_draft.expires_at.timestamp()
    )
    assert fake_sdk.last_order["options"].tick_size is None
    assert fake_sdk.last_order["order_type"] == sdk_types.OrderType.GTD


@pytest.mark.parametrize(("version", "neg_risk"), [(1, False), (2, True)])
def test_prepare_gtd_derives_authoritative_eip712_order_id_before_post(
    order_draft: OrderDraft, version: int, neg_risk: bool
):
    from py_clob_client_v2.config import get_contract_config
    from py_clob_client_v2.order_utils.exchange_order_builder_v1 import (
        ExchangeOrderBuilderV1,
    )
    from py_clob_client_v2.order_utils.exchange_order_builder_v2 import (
        ExchangeOrderBuilderV2,
    )
    from py_clob_client_v2.order_utils.model.order_data_v1 import SignedOrderV1
    from py_clob_client_v2.order_utils.model.order_data_v2 import SignedOrderV2
    from py_clob_client_v2.order_utils.model.side import Side
    from py_clob_client_v2.order_utils.model.signature_type_v1 import SignatureTypeV1
    from py_clob_client_v2.order_utils.model.signature_type_v2 import SignatureTypeV2

    class ChainSigner:
        def get_chain_id(self):
            return 137

    signer = ChainSigner()
    zero = "0x" + "00" * 32
    if version == 1:
        signed = SignedOrderV1(
            salt="123",
            maker=SIGNER,
            signer=SIGNER,
            taker="0x" + "00" * 20,
            tokenId="456",
            makerAmount="800000",
            takerAmount="1000000",
            expiration=str(int(order_draft.expires_at.timestamp())),
            nonce="0",
            feeRateBps="0",
            side=Side.BUY,
            signatureType=SignatureTypeV1.EOA,
            signature="0xsigned",
        )
        contract = get_contract_config(137)
        builder = ExchangeOrderBuilderV1(
            contract.neg_risk_exchange if neg_risk else contract.exchange,
            137,
            signer,
        )
    else:
        signed = SignedOrderV2(
            salt="123",
            maker=SIGNER,
            signer=SIGNER,
            tokenId="456",
            makerAmount="800000",
            takerAmount="1000000",
            side=Side.BUY,
            signatureType=SignatureTypeV2.EOA,
            timestamp="1783857600000",
            metadata=zero,
            builder=zero,
            expiration=str(int(order_draft.expires_at.timestamp())),
            signature="0xsigned",
        )
        contract = get_contract_config(137)
        builder = ExchangeOrderBuilderV2(
            contract.neg_risk_exchange_v2 if neg_risk else contract.exchange_v2,
            137,
            signer,
        )
    expected_id = builder.build_order_hash(builder.build_order_typed_data(signed))

    class HashingSdk:
        def __init__(self):
            self.signer = signer
            self.post_count = 0

        def get_neg_risk(self, token_id):
            assert token_id == order_draft.token_id
            return neg_risk

        def create_order(self, order_args, options):
            assert options.neg_risk is neg_risk
            return signed

        def post_order(self, prepared_order, order_type):
            assert prepared_order is signed
            self.post_count += 1
            return {"orderID": expected_id, "status": "live"}

    sdk = HashingSdk()
    gateway = PyClobV2Gateway(sdk, _fake_sdk_types())

    prepared = gateway.prepare_gtd(order_draft)

    assert prepared.order_id == expected_id
    assert sdk.post_count == 0
    remote = gateway.post_prepared_gtd(prepared)
    assert remote.order_id == expected_id
    assert sdk.post_count == 1


def test_build_live_gateway_from_env_uses_pinned_sdk_module(monkeypatch, tmp_path):
    fake_module = _install_fake_py_clob_client_v2(monkeypatch)
    monkeypatch.chdir(tmp_path)
    for name in (
        "POLYMARKET_API_KEY",
        "POLYMARKET_API_SECRET",
        "POLYMARKET_API_PASSPHRASE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "private-key-value")
    monkeypatch.setenv("POLYMARKET_FUNDER_ADDRESS", "0xfunder")
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "3")

    gateway = build_live_gateway_from_env()
    primary = fake_module.created_clients[0]
    candidate = gateway.sdk_factory(1, "0xcandidate")

    assert isinstance(gateway, PyClobV2Gateway)
    assert primary.chain_id == 137
    assert primary.derive_calls == 1
    assert primary.creds is fake_module.derived_creds
    assert candidate.derive_calls == 0
    assert candidate.creds is fake_module.derived_creds


def test_build_live_gateway_from_env_loads_local_env_file(monkeypatch, tmp_path):
    fake_module = _install_fake_py_clob_client_v2(monkeypatch)
    for name in (
        "POLYMARKET_PRIVATE_KEY",
        "POLYMARKET_API_KEY",
        "POLYMARKET_API_SECRET",
        "POLYMARKET_API_PASSPHRASE",
        "POLYMARKET_FUNDER_ADDRESS",
        "POLYMARKET_SIGNATURE_TYPE",
    ):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env.local").write_text(
        "\n".join(
            [
                "POLYMARKET_PRIVATE_KEY=local-private-key",
                "POLYMARKET_FUNDER_ADDRESS=0xlocal-funder",
                "POLYMARKET_SIGNATURE_TYPE=3",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    gateway = build_live_gateway_from_env()

    assert isinstance(gateway, PyClobV2Gateway)
    assert fake_module.created_clients[0].key == "local-private-key"
    assert fake_module.created_clients[0].funder == "0xlocal-funder"
    assert fake_module.created_clients[0].derive_calls == 1
    assert fake_module.created_clients[0].creds is fake_module.derived_creds


def test_build_live_gateway_from_env_sanitizes_credential_derivation_error(
    monkeypatch, tmp_path
):
    fake_module = _install_fake_py_clob_client_v2(monkeypatch)
    fake_module.derive_error = RuntimeError("response contains private material")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "private-key-value")
    monkeypatch.setenv("POLYMARKET_FUNDER_ADDRESS", "0xfunder")
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "3")

    with pytest.raises(RuntimeError) as error:
        build_live_gateway_from_env()

    assert type(error.value).__name__ == "CredentialInitializationError"
    assert str(error.value) == "unable to derive Polymarket CLOB API credentials after retries"
    assert "private material" not in str(error.value)
    assert error.value.__cause__ is None


def test_post_gtd_rejects_remote_response_without_order_id(order_draft: OrderDraft):
    gateway = PyClobV2Gateway(MissingOrderIdSdk(), _fake_sdk_types())

    with pytest.raises(ValueError, match="missing order id"):
        gateway.post_gtd(order_draft)


def test_gateway_passthrough_methods_return_sdk_results():
    gateway = PyClobV2Gateway(FakeSdk())

    assert gateway.cancel_all() == {"canceled": ["a"], "not_canceled": ["b"]}
    assert gateway.open_orders() == [{"id": "order-1", "status": "LIVE"}]
    assert gateway.trades() == [{"id": "trade-1", "asset_id": "token"}]
    assert gateway.positions() == [{"asset": "token", "size": "1"}]


def test_gateway_uses_current_sdk_read_methods_when_legacy_names_are_absent():
    gateway = PyClobV2Gateway(CurrentReadOnlySdk())

    assert gateway.open_orders() == [{"id": "order-current", "status": "LIVE"}]
    assert gateway.trades() == [{"id": "trade-current", "asset_id": "token"}]
    assert gateway.positions() == []


def test_gateway_reads_one_remote_order_by_id():
    gateway = PyClobV2Gateway(CurrentReadOnlySdk())

    assert gateway.order("remote-1") == {
        "id": "remote-1",
        "status": "ORDER_STATUS_LIVE",
    }


def test_gateway_derives_api_creds_once_when_read_request_rejects_api_key():
    sdk = InvalidApiKeyReadOnlySdk()
    gateway = PyClobV2Gateway(sdk)

    assert gateway.open_orders() == [{"id": "order-after-refresh", "status": "LIVE"}]
    assert sdk.creds_refreshes == 1
    assert sdk.open_order_calls == 2


def test_gateway_reads_authoritative_v2_platform_fee_descriptor():
    class FeeHttp:
        def __init__(self):
            self.calls = []

        def get(self, url, *, params, follow_redirects=False):
            self.calls.append((url, params))
            if url.endswith("/markets-by-token/token-1"):
                return FakeResponse({"condition_id": "condition-1"})
            if url.endswith("/clob-markets/condition-1"):
                return FakeResponse({"fd": {"r": 0.05, "e": 1, "to": True}})
            raise AssertionError(f"unexpected url: {url}")

    http = FeeHttp()
    gateway = PyClobV2Gateway(CurrentReadOnlySdk(), http_client=http)

    descriptor = gateway.platform_fee_descriptor("token-1")

    assert descriptor.rate == Decimal("0.05")
    assert descriptor.exponent == 1
    assert descriptor.taker_only is True
    assert http.calls == [
        (
            "https://clob.polymarket.com/markets-by-token/token-1",
            {},
        ),
        (
            "https://clob.polymarket.com/clob-markets/condition-1",
            {},
        ),
    ]


@pytest.mark.parametrize(
    ("token_payload", "market_payload"),
    [
        ({}, {"fd": {"r": 0.05, "e": 1, "to": True}}),
        ({"condition_id": "condition-1"}, {}),
        ({"condition_id": "condition-1"}, {"fd": {"r": -1, "e": 1, "to": True}}),
    ],
)
def test_gateway_fails_closed_when_platform_fee_is_unavailable(
    token_payload, market_payload
):
    class FeeHttp:
        def get(self, url, *, params, follow_redirects=False):
            if "/markets-by-token/" in url:
                return FakeResponse(token_payload)
            return FakeResponse(market_payload)

    gateway = PyClobV2Gateway(CurrentReadOnlySdk(), http_client=FeeHttp())

    with pytest.raises(
        PlatformFeeUnavailable,
        match="authoritative platform fee is unavailable",
    ) as error:
        gateway.platform_fee_descriptor("token-1")

    assert error.value.__cause__ is None


def test_gateway_account_state_resolves_proxy_positions_and_pusd_balance():
    sdk_types = _fake_sdk_types()
    balance_calls = []

    class BalanceSdk:
        def __init__(self, signature_type, funder):
            self.signature_type = signature_type
            self.funder = funder

        def get_balance_allowance(self, params):
            balance_calls.append((self.funder, self.signature_type, params.asset_type))
            if self.funder == PROXY and self.signature_type == 1:
                return {
                    "balance": "52553600",
                    "allowances": {"collateral": str(2**256 - 1)},
                }
            return {"balance": "0"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(signature_type, funder),
        http_client=FakePolymarketHttp(),
        configured_funder=OTHER,
        configured_signature_type=3,
    )

    account = gateway.account_state()

    assert account["signer_address"] == SIGNER
    assert account["profile_wallet"] == PROXY
    assert account["positions"] == [
        {"asset": "token-1", "size": "2", "currentValue": "12.50"}
    ]
    assert account["activities"] == []
    assert account["cash"] == Decimal("52.5536")
    assert account["position_value"] == Decimal("12.50")
    assert account["equity"] == Decimal("65.0536")
    assert account["collateral_allowance"] == (
        Decimal(2**256 - 1) / Decimal("1000000")
    )
    assert account["balance_source"] == "profile_wallet:1"
    assert account["balance_signature_type"] == 1
    assert account["balance_matches_configured_order"] is False
    assert account["account_identity_reason"] == "funder_proxy_mismatch"
    assert balance_calls == [
        (OTHER, 3, "COLLATERAL"),
        (PROXY, 3, "COLLATERAL"),
        (PROXY, 1, "COLLATERAL"),
    ]


def test_gateway_prefers_exact_configured_order_identity_for_balance():
    sdk_types = _fake_sdk_types()
    balance_calls = []

    class BalanceSdk:
        def __init__(self, signature_type, funder):
            self.signature_type = signature_type
            self.funder = funder

        def get_balance_allowance(self, params):
            balance_calls.append((self.funder, self.signature_type))
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(
            signature_type, funder
        ),
        http_client=FakePolymarketHttp(),
        configured_funder=PROXY,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["balance_source"] == "configured_funder:configured"
    assert account["balance_signature_type"] == 1
    assert account["balance_matches_configured_order"] is True
    assert account["account_identity_reason"] == "matched_proxy"
    assert balance_calls == [(PROXY, 1)]


def test_gateway_rejects_wrong_proxy_funder_even_when_balance_read_succeeds():
    sdk_types = _fake_sdk_types()

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=FakePolymarketHttp(),
        configured_funder=OTHER,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["cash"] == Decimal("2.5")
    assert account["balance_source"] == "configured_funder:configured"
    assert account["balance_matches_configured_order"] is False
    assert account["account_identity_reason"] == "funder_proxy_mismatch"


@pytest.mark.parametrize("signature_type", [1, 2, 3])
def test_gateway_accepts_profile_wallet_for_supported_proxy_types(signature_type):
    sdk_types = _fake_sdk_types()

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda candidate_type, funder: BalanceSdk(),
        http_client=FakePolymarketHttp(),
        configured_funder=PROXY,
        configured_signature_type=signature_type,
    )

    account = gateway.account_state()

    assert account["balance_matches_configured_order"] is True
    assert account["account_identity_reason"] == "matched_proxy"


def test_gateway_accepts_signer_as_eoa_funder():
    sdk_types = _fake_sdk_types()

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=FakePolymarketHttp(),
        configured_funder=SIGNER,
        configured_signature_type=0,
    )

    account = gateway.account_state()

    assert account["balance_matches_configured_order"] is True
    assert account["account_identity_reason"] == "matched_eoa"


def test_gateway_rejects_unsupported_signature_type():
    sdk_types = _fake_sdk_types()

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=FakePolymarketHttp(),
        configured_funder=PROXY,
        configured_signature_type=9,
    )

    account = gateway.account_state()

    assert account["balance_matches_configured_order"] is False
    assert account["account_identity_reason"] == "unsupported_signature_type"


def test_gateway_falls_back_to_configured_funder_when_profile_unresolved():
    sdk_types = _fake_sdk_types()

    class GammaDownHttp:
        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                # Issue #522 infra failure (421/timeout class): funder
                # fallback is authorized for THIS state only.
                raise RuntimeError("gamma 421 misdirected")
            if url == "https://data-api.polymarket.com/v2/positions":
                assert params == {"user": PROXY, "sizeThreshold": 0}
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/value":
                assert params == {"user": PROXY}
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/activity":
                assert params == {"user": PROXY, "limit": 500}
                return FakeResponse({"data": [], "pagination": {"has_more": False, "next_cursor": None}})
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=GammaDownHttp(),
        configured_funder=PROXY,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    # Issue #522: gamma infra failure must not break account sync when
    # the configured funder (production proxy wallet) is available.
    assert account["profile_wallet"] == PROXY


def test_gateway_does_not_fund_fallback_when_gamma_says_no_profile():
    """Review #525 P2-1: gamma 200 + no proxyWallet is an authoritative
    'unknown signer' verdict — configured_funder must NOT backfill it
    (that would silently mask a misconfigured signer key)."""
    sdk_types = _fake_sdk_types()

    class NoProfileHttp:
        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                return FakeResponse({})
            if url == "https://data-api.polymarket.com/v2/positions":
                assert params == {"user": SIGNER, "sizeThreshold": 0}
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/value":
                assert params == {"user": SIGNER}
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/activity":
                assert params == {"user": SIGNER, "limit": 500}
                return FakeResponse({"data": [], "pagination": {"has_more": False, "next_cursor": None}})
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=NoProfileHttp(),
        configured_funder=PROXY,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    # Fail-closed: no funder backfill on an authoritative no-profile.
    assert account["profile_wallet"] is None
    assert account["account_identity_reason"] == "proxy_unresolved"


def test_gateway_rejects_proxy_type_when_profile_wallet_is_unresolved():
    sdk_types = _fake_sdk_types()

    class NoProxyHttp:
        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                return FakeResponse({})
            if url == "https://data-api.polymarket.com/v2/positions":
                assert params == {"user": SIGNER, "sizeThreshold": 0}
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/value":
                assert params == {"user": SIGNER}
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/activity":
                assert params == {"user": SIGNER, "limit": 500}
                return FakeResponse({"data": [], "pagination": {"has_more": False, "next_cursor": None}})
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=NoProxyHttp(),
        # issue #522: with a valid funder, gamma unreachability now
        # backfills profile_wallet from configured_funder, so true
        # proxy-unresolution requires a malformed funder too.
        configured_funder="not-an-address",
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["profile_wallet"] is None
    assert account["balance_matches_configured_order"] is False
    assert account["account_identity_reason"] == "invalid_account_address"


def test_gateway_rejects_malformed_configured_funder():
    sdk_types = _fake_sdk_types()

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=FakePolymarketHttp(),
        configured_funder="not-an-address",
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["balance_matches_configured_order"] is False
    assert account["account_identity_reason"] == "invalid_account_address"


def test_gateway_account_state_accepts_singular_allowance_response():
    sdk_types = _fake_sdk_types()

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=FakePolymarketHttp(),
        configured_funder=OTHER,
        configured_signature_type=3,
    )

    account = gateway.account_state()

    assert account["cash"] == Decimal("2.5")
    assert account["collateral_allowance"] == Decimal("7.5")


def test_gateway_account_state_derives_api_key_when_balance_read_rejects_it():
    sdk_types = _fake_sdk_types()
    created_clients = []

    class BalanceSdk:
        def __init__(self, signature_type, funder):
            self.signature_type = signature_type
            self.funder = funder
            self.creds_refreshes = 0
            self.balance_calls = 0
            created_clients.append(self)

        def get_balance_allowance(self, params):
            self.balance_calls += 1
            if self.creds_refreshes == 0:
                raise RuntimeError(
                    "PolyApiException[status_code=401, "
                    "error_message={'error': 'Unauthorized/Invalid api key'}]"
                )
            return {"balance": "1000000"}

        def derive_api_key(self):
            return {"api_key": "derived"}

        def set_api_creds(self, creds):
            assert creds == {"api_key": "derived"}
            self.creds_refreshes += 1

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(signature_type, funder),
        http_client=FakePolymarketHttp(),
        configured_funder=OTHER,
        configured_signature_type=3,
    )

    account = gateway.account_state()

    assert account["cash"] == Decimal("1")
    assert created_clients[0].creds_refreshes == 1
    assert created_clients[0].balance_calls == 2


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


def test_normalize_trade_keeps_delayed_trade_timestamp():
    trade = normalize_trade(
        {
            "id": "trade-late",
            "asset_id": "token-1",
            "created_at": "2026-07-12T12:30:00Z",
        }
    )

    assert trade["matched_at"] == "2026-07-12T12:30:00Z"


def test_duplicate_trade_ids_can_be_deduplicated_by_caller_key():
    first = normalize_trade({"id": "trade-1", "asset_id": "a"})
    duplicate = normalize_trade({"id": "trade-1", "asset_id": "a"})

    assert {first["trade_id"], duplicate["trade_id"]} == {"trade-1"}


def _fake_sdk_types():
    class OrderArgs:
        def __init__(self, *, token_id, price, size, side, expiration):
            self.token_id = token_id
            self.price = price
            self.size = size
            self.side = side
            self.expiration = expiration

    class PartialCreateOrderOptions:
        def __init__(self, *, tick_size=None, neg_risk=False):
            self.tick_size = tick_size
            self.neg_risk = neg_risk

    class OrderType:
        GTD = "GTD"

    class Side:
        BUY = "BUY"
        SELL = "SELL"

    class AssetType:
        COLLATERAL = "COLLATERAL"
        CONDITIONAL = "CONDITIONAL"

    class BalanceAllowanceParams:
        def __init__(self, *, asset_type=None, token_id=None, signature_type=-1):
            self.asset_type = asset_type
            self.token_id = token_id
            self.signature_type = signature_type

    return types.SimpleNamespace(
        OrderArgs=OrderArgs,
        PartialCreateOrderOptions=PartialCreateOrderOptions,
        OrderType=OrderType,
        Side=Side,
        AssetType=AssetType,
        BalanceAllowanceParams=BalanceAllowanceParams,
    )


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakePolymarketHttp:
    def get(self, url, *, params, follow_redirects=False):
        if url == "https://gamma-api.polymarket.com/public-profile":
            assert params == {"address": SIGNER}
            return FakeResponse({"proxyWallet": PROXY})
        if url == "https://data-api.polymarket.com/v2/positions":
            assert params == {"user": PROXY, "sizeThreshold": 0}
            return FakeResponse(
                {"data": [{"asset": "token-1", "size": "2", "currentValue": "12.50"}]}
            )
        if url == "https://data-api.polymarket.com/v2/value":
            assert params == {"user": PROXY}
            return FakeResponse({"data": [{"user": PROXY, "value": "12.50"}]})
        if url == "https://data-api.polymarket.com/v2/activity":
            assert params == {"user": PROXY, "limit": 500}
            return FakeResponse({"data": [], "pagination": {"has_more": False, "next_cursor": None}})
        raise AssertionError(f"unexpected url: {url}")


def _install_fake_py_clob_client_v2(monkeypatch):
    sdk_types = _fake_sdk_types()

    class ApiCreds:
        def __init__(self, *, api_key, api_secret, api_passphrase):
            self.api_key = api_key
            self.api_secret = api_secret
            self.api_passphrase = api_passphrase

    class ClobClient:
        def __init__(self, host, *, key, chain_id, signature_type, funder):
            self.host = host
            self.key = key
            self.chain_id = chain_id
            self.signature_type = signature_type
            self.funder = funder
            self.creds = None
            self.derive_calls = 0
            fake_module.created_clients.append(self)

        def derive_api_key(self):
            self.derive_calls += 1
            if fake_module.derive_error is not None:
                raise fake_module.derive_error
            return fake_module.derived_creds

        def set_api_creds(self, creds):
            self.creds = creds

    derived_creds = ApiCreds(
        api_key="derived-api-key",
        api_secret="derived-api-secret",
        api_passphrase="derived-passphrase",
    )
    fake_module = types.SimpleNamespace(
        ApiCreds=ApiCreds,
        ClobClient=ClobClient,
        OrderArgs=sdk_types.OrderArgs,
        OrderType=sdk_types.OrderType,
        PartialCreateOrderOptions=sdk_types.PartialCreateOrderOptions,
        Side=sdk_types.Side,
        AssetType=sdk_types.AssetType,
        BalanceAllowanceParams=sdk_types.BalanceAllowanceParams,
        created_clients=[],
        derived_creds=derived_creds,
        derive_error=None,
    )
    monkeypatch.setitem(sys.modules, "py_clob_client_v2", fake_module)
    return fake_module


def test_data_api_v2_envelope_unwrapped_for_positions_value_activity():
    """Data API v2 wraps payloads in a `data` envelope; gateway must unwrap it."""
    sdk_types = _fake_sdk_types()

    class V2Http:
        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                return FakeResponse({"proxyWallet": PROXY})
            if url == "https://data-api.polymarket.com/v2/positions":
                assert params == {"user": PROXY, "sizeThreshold": 0}
                return FakeResponse(
                    {"data": [{"asset": "tok", "size": "1", "currentValue": "3.00"}]}
                )
            if url == "https://data-api.polymarket.com/v2/value":
                assert params == {"user": PROXY}
                return FakeResponse({"data": [{"user": PROXY, "value": "3.00"}]})
            if url == "https://data-api.polymarket.com/v2/activity":
                assert params == {"user": PROXY, "limit": 500}
                return FakeResponse(
                    {"data": [{"type": "TRADE", "size": "1.0", "usdcSize": "0.5"}],
                     "pagination": {"has_more": False, "next_cursor": None}}
                )
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "1000000", "allowance": "1000000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=V2Http(),
        configured_funder=PROXY,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["profile_wallet"] == PROXY
    assert account["positions"] == [
        {"asset": "tok", "size": "1", "currentValue": "3.00"}
    ]
    assert account["position_value"] == Decimal("3.00")
    assert account["activities"] == [
        {"type": "TRADE", "size": "1.0", "usdcSize": "0.5"}
    ]


def test_profile_wallet_falls_back_to_configured_funder_when_gamma_421():
    """Issue #522: gamma 421 Misdirected must not break account sync.

    Fallback chain: gamma public-profile → (no data-api/CLOB equivalent
    exists, audited 2026-11-07) → configured_funder, which in production is
    the proxy wallet itself.
    """
    sdk_types = _fake_sdk_types()

    class Gamma421Http:
        def __init__(self):
            self.gamma_calls = 0

        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                self.gamma_calls += 1
                return Fake421Response()
            if url == "https://data-api.polymarket.com/v2/positions":
                assert params["user"] == PROXY
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/value":
                assert params["user"] == PROXY
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/activity":
                assert params["user"] == PROXY
                return FakeResponse(
                    {"data": [], "pagination": {"has_more": False, "next_cursor": None}}
                )
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "2500000", "allowance": "7500000"}

    http = Gamma421Http()
    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=http,
        configured_funder=PROXY,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert http.gamma_calls == 1
    assert account["profile_wallet"] == PROXY
    assert account["balance_matches_configured_order"] is True
    assert account["account_identity_reason"] == "matched_proxy"


def test_profile_wallet_falls_back_to_configured_funder_when_gamma_errors():
    """Issue #522: transport errors (not just 421) also take the fallback."""
    sdk_types = _fake_sdk_types()

    class GammaDeadHttp:
        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                raise RuntimeError("connection reset")
            if url.startswith("https://data-api.polymarket.com/"):
                return FakeResponse(
                    {"data": [], "pagination": {"has_more": False, "next_cursor": None}}
                )
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "1000000", "allowance": "1000000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=GammaDeadHttp(),
        configured_funder=PROXY,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["profile_wallet"] == PROXY
    assert account["cash"] == Decimal("1")
    assert account["balance_matches_configured_order"] is True


def test_profile_wallet_prefers_gamma_when_healthy():
    """Issue #522: gamma stays the source of truth when reachable."""
    sdk_types = _fake_sdk_types()

    class HealthyGammaHttp:
        def get(self, url, *, params, follow_redirects=False):
            if url == "https://gamma-api.polymarket.com/public-profile":
                return FakeResponse({"proxyWallet": PROXY})
            if url == "https://data-api.polymarket.com/v2/positions":
                assert params["user"] == PROXY
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/value":
                assert params["user"] == PROXY
                return FakeResponse({"data": []})
            if url == "https://data-api.polymarket.com/v2/activity":
                assert params["user"] == PROXY
                return FakeResponse(
                    {"data": [], "pagination": {"has_more": False, "next_cursor": None}}
                )
            raise AssertionError(f"unexpected url: {url}")

    class BalanceSdk:
        def get_balance_allowance(self, params):
            return {"balance": "1000000", "allowance": "1000000"}

    gateway = PyClobV2Gateway(
        CurrentReadOnlySdk(),
        sdk_types,
        sdk_factory=lambda signature_type, funder: BalanceSdk(),
        http_client=HealthyGammaHttp(),
        configured_funder=OTHER,
        configured_signature_type=1,
    )

    account = gateway.account_state()

    assert account["profile_wallet"] == PROXY
    assert account["balance_matches_configured_order"] is False
    assert account["account_identity_reason"] == "funder_proxy_mismatch"


class Fake421Response:
    """httpx-like 421 Misdirected response."""

    def __init__(self):
        self.status_code = 421
        self.reason_phrase = "Misdirected"
        request = types.SimpleNamespace()
        self.request = request

    def raise_for_status(self):
        raise httpx.HTTPStatusError(
            "HTTP 421",
            request=self.request,
            response=httpx.Response(421, request=self.request),
        )

    def json(self):
        return {}
