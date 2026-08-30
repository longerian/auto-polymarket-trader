import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from trader.execution import (
    ExecutionRejected,
    ExecutionService,
    PreSubmissionFailure,
    RemoteSubmissionUnknown,
)
from trader.fees import PlatformFeeDescriptor
from trader.models import (
    Confidence,
    ExecutionMode,
    FootballMarket,
    MarketConsistency,
    OrderDraft,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyMode,
)
from trader.operations_models import DiagnosticSeverity
from trader.operations_storage import OperationsStorage
from trader.polymarket_live import PlatformFeeUnavailable, RemoteOrder
from trader.storage import DuplicateSubmission, Storage

NOW = datetime(2026, 7, 13, 12, tzinfo=UTC)


@dataclass
class FakeStrategy:
    id: str = "s1"
    market_id: str = "m1"
    event_id: str = "event-1"
    league: str = "epl"
    status: str = "ready"
    valid_until: datetime = NOW + timedelta(hours=1)
    rules_verified: bool = True
    mode: str = "balanced"
    covered_outcomes: tuple[Outcome, ...] = (Outcome.HOME,)
    definition_lifecycle: str = "live"
    current_definition_lifecycle: str = "live"
    strategy_key: str = "football_1x2_bounded_loss"
    risk_budget_multiplier: Decimal = Decimal("1")


class FakeStorage:
    def __init__(self):
        self.strategy = FakeStrategy()
        self.draft = OrderDraft(
            strategy_id="s1",
            token_id="token-1",
            side="BUY",
            price=Decimal("0.80"),
            size=Decimal("6.25"),
            max_loss=Decimal("5.0000"),
            expires_at=NOW + timedelta(minutes=30),
        )
        self.snapshot_at = NOW
        self.balance = Decimal("10")
        self.allowance = Decimal("10")
        self.daily_remaining = Decimal("5")
        self.open_remaining = Decimal("5")
        self.submitted = set()
        self.failed_messages = []
        self.unknown_messages = []
        self.synced = False
        self.synced_account = None
        self.unknown_remote_state = False
        self.active_submission = False
        self.audits: list[tuple[str, dict, datetime]] = []

    def record_audit(self, kind, payload, created_at):
        self.audits.append((kind, dict(payload), created_at))

    def load_executable_strategy(self, strategy_id):
        assert strategy_id == self.strategy.id
        return self.strategy, self.draft

    def latest_snapshot_at(self, market_id):
        assert market_id == self.strategy.market_id
        return self.snapshot_at

    def reserve_submission(self, key, strategy_id, created_at):
        if self.unknown_remote_state:
            raise ExecutionRejected("unknown remote state")
        if strategy_id in self.submitted:
            raise ExecutionRejected("already submitted")
        self.submitted.add(strategy_id)
        return 1

    def has_active_submission(self, strategy_id):
        assert strategy_id == self.strategy.id
        return self.active_submission or strategy_id in self.submitted

    def mark_order_submitted(self, local_id, remote, updated_at):
        self.remote = remote

    def mark_order_prepared(self, local_id, remote_order_id, draft, updated_at):
        self.prepared = (local_id, remote_order_id, draft, updated_at)

    def mark_order_unknown_remote(
        self, local_id, remote_order_id, message, updated_at
    ):
        self.unknown_remote_state = True
        self.unknown_messages.append(message)

    def mark_order_failed(self, local_id, message, updated_at):
        self.failed_messages.append(message)

    def sync_remote_state(self, open_orders, trades, positions, now, account=None):
        self.synced = True
        self.synced_account = account
        return {
            "open": len(open_orders),
            "trades": len(trades),
            "positions": len(positions),
        }

    def age_latest_snapshot(self, seconds):
        self.snapshot_at = NOW - timedelta(seconds=seconds)

    def latest_remote_account_state(self):
        return self.synced_account


class FakePublic:
    def __init__(self):
        self.geo_blocked = False
        self.closed = False
        self.token_id = "token-1"
        self.no_token_id = None
        self.best_ask = Decimal("0.80")
        self.no_ask = None
        self.tick_size = Decimal("0.01")
        self.min_order_size = Decimal("0.50")
        self.refresh_error = None
        self.refresh_identity = None

    def check_geoblock(self):
        return SimpleNamespace(blocked=self.geo_blocked)

    def refresh_market(self, market_id, *, event_id=None, league=None):
        self.refresh_identity = (market_id, event_id, league)
        if self.refresh_error is not None:
            raise self.refresh_error
        return SimpleNamespace(
            market_id=market_id,
            closed=self.closed,
            quotes=[
                SimpleNamespace(
                    token_id=self.token_id,
                    no_token_id=self.no_token_id,
                    best_ask=self.best_ask,
                    no_ask=self.no_ask,
                    tick_size=self.tick_size,
                    min_order_size=self.min_order_size,
                )
            ],
        )


class FakeGateway:
    def __init__(self):
        self.post_count = 0
        self.raise_error = None
        self.cancel_result = {"canceled": ["o1"], "not_canceled": ["o2"]}
        self.collateral_allowance = Decimal("10")
        self.balance_matches_configured_order = True
        self.cash = Decimal("52.5536")
        self.position_value = Decimal("12.50")
        self.equity = Decimal("65.0536")
        self.cancel_count = 0
        self.last_draft = None
        self.fee_descriptor = PlatformFeeDescriptor(
            rate=Decimal("0"), exponent=0, taker_only=True
        )
        self.fee_error = None
        self.fee_calls = 0

    def post_gtd(self, draft):
        return self.post_prepared_gtd(self.prepare_gtd(draft))

    def prepare_gtd(self, draft):
        self.last_draft = draft
        return SimpleNamespace(
            order_id="order-123",
            signed_order={"signed": True},
            order_type="GTD",
        )

    def post_prepared_gtd(self, prepared):
        self.post_count += 1
        if self.raise_error is not None:
            raise self.raise_error
        return RemoteOrder(
            prepared.order_id, "live", {"id": prepared.order_id}
        )

    def cancel_all(self):
        self.cancel_count += 1
        return self.cancel_result

    def open_orders(self):
        return [{"id": "order-123"}]

    def order(self, order_id):
        return {"id": order_id, "status": "ORDER_STATUS_LIVE"}

    def trades(self):
        return [{"id": "trade-1"}]

    def positions(self):
        return [{"asset": "token-1"}]

    def account_state(self):
        return {
            "cash": self.cash,
            "position_value": self.position_value,
            "equity": self.equity,
            "open_risk": Decimal("0"),
            "collateral_allowance": self.collateral_allowance,
            "balance_matches_configured_order": (
                self.balance_matches_configured_order
            ),
            "positions": [{"asset": "token-1"}, {"asset": "token-2"}],
        }

    def platform_fee_descriptor(self, token_id):
        assert token_id in {"token-1", "no-away"}
        self.fee_calls += 1
        if self.fee_error is not None:
            raise self.fee_error
        return self.fee_descriptor


@pytest.fixture
def service():
    storage = FakeStorage()
    public = FakePublic()
    gateway = FakeGateway()
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
        risk=SimpleNamespace(
            per_match_fraction=Decimal("0.01"),
            per_match_cap_usd=Decimal("5"),
            daily_fraction=Decimal("0.05"),
            daily_cap_usd=Decimal("25"),
            unresolved_fraction=Decimal("0.10"),
            unresolved_cap_usd=Decimal("50"),
        ),
    )
    return ExecutionService(config, storage, public, gateway), gateway


def test_strategy_preflight_builds_risk_capped_draft_without_side_effects(service):
    service, gateway = service

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert report.strategy_id == "s1"
    assert report.covered_outcomes == ("home",)
    assert report.limit_price == Decimal("0.80")
    assert report.current_ask == Decimal("0.80")
    assert report.min_order_size == Decimal("0.50")
    assert report.minimum_required_cost == Decimal("0.4000")
    assert report.risk_budget == Decimal("0.650536")
    assert report.target_size == Decimal("0.81")
    assert report.principal == Decimal("0.6480")
    assert report.worst_case_fee == Decimal("0.000000")
    assert report.maximum_cost == Decimal("0.648000")
    assert report.fee_rate == Decimal("0")
    assert report.fee_exponent == 0
    assert report.fee_source == "clob-market-v2"
    assert report.share_shortfall == Decimal("0")
    assert report.budget_shortfall == Decimal("0")
    assert report.max_loss == Decimal("0.648000")
    assert report.profit_if_hit == Decimal("0.162000")
    assert report.draft is not None
    assert report.draft.size == Decimal("0.81")
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0
    kind, payload, observed_at = service.storage.audits[-1]
    assert kind == "strategy_preflight_observed"
    assert observed_at == NOW
    assert payload["strategy_id"] == "s1"
    assert payload["ready"] is True
    assert payload["active_strategy"] is True
    assert payload["target_size"] == Decimal("0.81")
    assert payload["maximum_cost"] == Decimal("0.648000")
    assert payload["profit_if_hit"] == Decimal("0.162000")
    assert payload["remote_writes_allowed"] is False


def test_bounded_loss_preflight_reports_reusable_cash_reference(service):
    service, _ = service
    service.storage.strategy.max_loss_fraction = Decimal("0.20")

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert report.max_loss == Decimal("0.648000")
    assert report.max_loss_fraction == Decimal("0.20")
    assert report.reference_capital == Decimal("3.2400")
    assert report.cash_reserve == Decimal("2.592000")


def test_standard_signal_scales_per_match_risk_budget_to_half(service):
    service, _ = service
    service.storage.strategy.risk_budget_multiplier = Decimal("0.50")

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.risk_budget == Decimal("0.3252680")
    assert report.target_size == Decimal("0.40")
    assert report.maximum_cost == Decimal("0.320000")
    assert "risk-sized order is below market minimum" in report.blockers


def test_preflight_blocks_inactive_legacy_strategy(service):
    service, _ = service
    service.config.trading.active_strategy_key = "football_1x2_bounded_loss"
    service.storage.strategy.strategy_key = "football_1x2_coverage"

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert "strategy is not the active trading strategy" in report.blockers


def test_strategy_preflight_includes_observed_platform_fee_at_minimum_boundary(
    service,
):
    service, gateway = service
    service.storage.draft = service.storage.draft.model_copy(
        update={"price": Decimal("0.74")}
    )
    service.public.best_ask = Decimal("0.74")
    service.public.min_order_size = Decimal("5")
    gateway.equity = Decimal("374.81")
    gateway.fee_descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert report.risk_budget == Decimal("3.7481")
    assert report.target_size == Decimal("5.00")
    assert report.minimum_required_cost == Decimal("3.748100")
    assert report.principal == Decimal("3.7000")
    assert report.worst_case_fee == Decimal("0.048100")
    assert report.maximum_cost == Decimal("3.748100")
    assert report.max_loss == Decimal("3.748100")
    assert report.profit_if_hit == Decimal("1.251900")
    assert report.draft is not None
    assert report.draft.max_loss == Decimal("3.748100")


def test_strategy_preflight_blocks_five_share_minimum_with_principal_only_budget(
    service,
):
    service, gateway = service
    service.storage.draft = service.storage.draft.model_copy(
        update={"price": Decimal("0.74")}
    )
    service.public.best_ask = Decimal("0.74")
    service.public.min_order_size = Decimal("5")
    gateway.equity = Decimal("370")
    gateway.fee_descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.risk_budget == Decimal("3.70")
    assert report.target_size == Decimal("4.93")
    assert report.minimum_required_cost == Decimal("3.748100")
    assert report.maximum_cost == Decimal("3.695627")
    assert report.budget_shortfall == Decimal("0.048100")
    assert "risk-sized order is below market minimum" in report.blockers
    assert report.draft is None


def test_strategy_preflight_reduces_size_when_upward_fee_rounding_exceeds_budget(
    service,
):
    service, gateway = service
    service.storage.draft = service.storage.draft.model_copy(
        update={"price": Decimal("0.333")}
    )
    service.public.best_ask = Decimal("0.333")
    gateway.equity = Decimal("33.522111")
    gateway.fee_descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.01"), exponent=1, taker_only=True
    )

    report = service.preflight_strategy("s1", NOW)

    assert report.risk_budget == Decimal("0.33522111")
    assert report.target_size == Decimal("0.99")
    assert report.maximum_cost is not None
    assert report.maximum_cost <= report.risk_budget


def test_strategy_preflight_fails_closed_when_platform_fee_is_unavailable(service):
    service, gateway = service
    gateway.fee_error = PlatformFeeUnavailable(
        "authoritative platform fee is unavailable"
    )

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.draft is None
    assert report.principal is None
    assert report.worst_case_fee is None
    assert report.maximum_cost is None
    assert report.blockers[-1] == "authoritative platform fee is unavailable"
    assert gateway.post_count == 0


def test_strategy_preflight_reports_fee_inclusive_minimum_with_zero_risk_budget(
    service,
):
    service, gateway = service
    service.storage.draft = service.storage.draft.model_copy(
        update={"price": Decimal("0.74")}
    )
    service.public.best_ask = Decimal("0.74")
    service.public.min_order_size = Decimal("5")
    service.storage.daily_remaining = Decimal("0")
    gateway.fee_descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.risk_budget == Decimal("0")
    assert report.minimum_required_cost == Decimal("3.748100")
    assert report.budget_shortfall == Decimal("3.748100")
    assert report.target_size is None
    assert report.draft is None


def test_execute_refreshes_fee_after_an_earlier_preview(service):
    service, gateway = service

    preview = service.preflight_strategy("s1", NOW)
    gateway.fee_error = PlatformFeeUnavailable(
        "authoritative platform fee is unavailable"
    )

    assert preview.ready is True
    with pytest.raises(ExecutionRejected, match="platform fee"):
        service.execute("s1", approved=True, now=NOW)

    assert gateway.fee_calls == 2
    assert gateway.post_count == 0


def test_strategy_preflight_blocks_shadow_definition(service):
    service, gateway = service
    service.storage.strategy.definition_lifecycle = "shadow"
    service.storage.strategy.current_definition_lifecycle = "shadow"

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert "strategy definition is not live" in report.blockers
    assert gateway.post_count == 0
    assert report.draft is None


def test_strategy_preflight_never_rounds_up_to_market_minimum(service):
    service, gateway = service
    service.public.min_order_size = Decimal("5")

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.target_size == Decimal("0.81")
    assert report.minimum_required_cost == Decimal("4.00")
    assert report.share_shortfall == Decimal("4.19")
    assert report.budget_shortfall == Decimal("3.349464")
    assert report.draft is None
    assert "risk-sized order is below market minimum" in report.blockers
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


def test_strategy_preflight_accepts_target_exactly_at_market_minimum(service):
    service, gateway = service
    gateway.equity = Decimal("80")
    service.public.min_order_size = Decimal("1.00")

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert report.risk_budget == Decimal("0.80")
    assert report.target_size == Decimal("1.00")
    assert report.minimum_required_cost == Decimal("0.8000")
    assert report.share_shortfall == Decimal("0")
    assert report.budget_shortfall == Decimal("0")
    assert report.draft is not None
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


def test_strategy_preflight_blocks_when_downward_rounding_misses_minimum(service):
    service, gateway = service
    gateway.equity = Decimal("79.999")
    service.public.min_order_size = Decimal("1.00")

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.risk_budget == Decimal("0.79999")
    assert report.target_size == Decimal("0.99")
    assert report.minimum_required_cost == Decimal("0.8000")
    assert report.share_shortfall == Decimal("0.01")
    assert report.budget_shortfall == Decimal("0.00001")
    assert report.draft is None
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


def test_conservative_no_strategy_checks_the_selected_no_token_minimum(service):
    service, gateway = service
    service.storage.strategy.mode = "conservative"
    service.storage.strategy.covered_outcomes = (Outcome.HOME, Outcome.DRAW)
    service.storage.draft = service.storage.draft.model_copy(
        update={"token_id": "no-away"}
    )
    service.public.no_token_id = "no-away"
    service.public.no_ask = Decimal("0.80")

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert report.covered_outcomes == ("home", "draw")
    assert report.min_order_size == Decimal("0.50")
    assert report.minimum_required_cost == Decimal("0.4000")
    assert report.draft is not None
    assert report.draft.token_id == "no-away"
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


@pytest.mark.parametrize("invalid_minimum", [Decimal("0"), Decimal("-1")])
def test_strategy_preflight_rejects_non_positive_market_minimum(
    service, invalid_minimum
):
    service, gateway = service
    service.public.min_order_size = invalid_minimum

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert report.draft is None
    assert "minimum order size is unavailable or invalid" in report.blockers
    assert report.minimum_required_cost is None
    assert report.share_shortfall is None
    assert report.budget_shortfall is None
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("expired", "strategy expired"),
        ("unverified_rules", "90-minute rules not verified"),
        ("closed", "market is not open"),
        ("missing_ask", "current ask is unavailable"),
        ("price_up", "approved maximum price exceeded"),
        ("invalid_tick", "price does not align with tick size"),
        ("missing_minimum", "minimum order size is unavailable"),
        ("geo_blocked", "geographic restriction blocks trading"),
        ("identity_mismatch", "funder or signature type"),
        ("zero_cash", "collateral balance is unavailable or zero"),
        ("zero_allowance", "collateral allowance is unavailable or zero"),
        ("daily_limit", "daily risk capacity"),
        ("open_limit", "open risk capacity"),
        ("active_submission", "already submitted"),
    ],
)
def test_strategy_preflight_reports_all_fail_closed_blockers(
    service, mutation, message
):
    service, gateway = service
    if mutation == "expired":
        service.storage.strategy.valid_until = NOW
    elif mutation == "unverified_rules":
        service.storage.strategy.rules_verified = False
    elif mutation == "closed":
        service.public.closed = True
    elif mutation == "missing_ask":
        service.public.best_ask = None
    elif mutation == "price_up":
        service.public.best_ask = Decimal("0.81")
    elif mutation == "invalid_tick":
        service.public.tick_size = Decimal("0.03")
    elif mutation == "missing_minimum":
        service.public.min_order_size = None
    elif mutation == "geo_blocked":
        service.public.geo_blocked = True
    elif mutation == "identity_mismatch":
        gateway.balance_matches_configured_order = False
    elif mutation == "zero_cash":
        gateway.cash = Decimal("0")
    elif mutation == "zero_allowance":
        gateway.collateral_allowance = Decimal("0")
    elif mutation == "daily_limit":
        service.storage.daily_remaining = Decimal("0")
    elif mutation == "open_limit":
        service.storage.open_remaining = Decimal("0")
    elif mutation == "active_submission":
        service.storage.active_submission = True

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is False
    assert any(message in blocker for blocker in report.blockers)
    assert report.draft is None
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


def test_live_preflight_is_read_only_and_reports_current_capacity(service):
    service, gateway = service

    report = service.preflight_live(NOW)

    assert report.ready is True
    assert report.cash == Decimal("52.5536")
    assert report.collateral_allowance == Decimal("10")
    assert report.account_config_matches is True
    assert report.open_orders == 1
    assert report.positions == 2
    assert report.next_trade_budget == Decimal("0.650536")
    assert report.blockers == ()
    assert gateway.post_count == 0


def test_live_preflight_records_observation_audit_for_dashboard(service):
    service, gateway = service

    service.preflight_live(NOW)

    matches = [a for a in service.storage.audits if a[0] == "preflight_live_observed"]
    assert len(matches) == 1
    _, payload, observed_at = matches[0]
    assert observed_at == NOW
    assert payload["account_config_matches"] is True
    assert payload["geo_blocked"] is False
    assert "geo_country" in payload
    assert payload["ready"] is True


def test_strategy_preflight_refreshes_persisted_event_identity(service):
    service, gateway = service

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert service.public.refresh_identity == ("m1", "event-1", "epl")
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0


def test_live_preflight_blocks_mismatched_order_identity(service):
    service, gateway = service
    gateway.balance_matches_configured_order = False

    report = service.preflight_live(NOW)

    assert report.ready is False
    assert report.account_config_matches is False
    assert report.blockers == (
        "configured funder or signature type does not match funded account",
    )
    assert gateway.post_count == 0


def test_live_preflight_reports_geo_and_allowance_blockers(service):
    service, gateway = service
    service.public.geo_blocked = True
    gateway.collateral_allowance = Decimal("0")

    report = service.preflight_live(NOW)

    assert report.ready is False
    assert report.blockers == (
        "geographic restriction blocks trading",
        "collateral allowance is unavailable or zero",
    )
    assert gateway.post_count == 0


def test_manual_mode_requires_explicit_approval(service):
    service, _ = service

    with pytest.raises(ExecutionRejected, match="explicit approval"):
        service.execute("s1", approved=False, now=NOW)


def test_execution_preflight_guard_blocks_before_remote_post(service):
    service, gateway = service

    def reject_changed_snapshot(preflight):
        assert preflight.draft is not None
        raise ExecutionRejected("approval snapshot changed")

    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        service.execute(
            "s1",
            approved=True,
            now=NOW,
            preflight_guard=reject_changed_snapshot,
        )

    assert gateway.post_count == 0
    assert service.storage.submitted == set()


def test_execute_uses_the_exact_strategy_preflight_draft(service):
    service, gateway = service

    service.execute("s1", approved=True, now=NOW)

    assert gateway.post_count == 1
    assert gateway.last_draft.size == Decimal("0.81")
    assert gateway.last_draft.max_loss == Decimal("0.6480")


def test_execute_rejects_market_minimum_without_rounding_risk_up(service):
    service, gateway = service
    service.public.min_order_size = Decimal("5")

    with pytest.raises(ExecutionRejected, match="below market minimum"):
        service.execute("s1", approved=True, now=NOW)

    assert gateway.post_count == 0


def test_live_refresh_supersedes_an_old_saved_snapshot(service):
    service, gateway = service
    service.storage.age_latest_snapshot(seconds=31)

    service.execute("s1", approved=True, now=NOW)

    assert gateway.post_count == 1


def test_duplicate_strategy_does_not_post_twice(service):
    service, gateway = service

    service.execute("s1", approved=True, now=NOW)
    with pytest.raises(ExecutionRejected, match="already submitted"):
        service.execute("s1", approved=True, now=NOW)

    assert gateway.post_count == 1


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("geo_blocked", "geographic restriction"),
        ("closed", "market is not open"),
        ("price_up", "approved maximum"),
        ("invalid_tick", "tick size"),
        ("zero_cash", "balance"),
        ("zero_allowance", "allowance"),
        ("identity_mismatch", "funder or signature type"),
        ("daily_limit", "daily risk"),
        ("open_limit", "open risk"),
        ("unknown_remote_state", "unknown remote state"),
    ],
)
def test_preflight_rejections(service, mutation, message):
    service, gateway = service
    if mutation == "geo_blocked":
        service.public.geo_blocked = True
    elif mutation == "closed":
        service.public.closed = True
    elif mutation == "price_up":
        service.public.best_ask = Decimal("0.81")
    elif mutation == "invalid_tick":
        service.public.tick_size = Decimal("0.03")
    elif mutation == "zero_cash":
        gateway.cash = Decimal("0")
    elif mutation == "zero_allowance":
        gateway.collateral_allowance = Decimal("0")
    elif mutation == "identity_mismatch":
        gateway.balance_matches_configured_order = False
    elif mutation == "daily_limit":
        service.storage.daily_remaining = Decimal("0")
    elif mutation == "open_limit":
        service.storage.open_remaining = Decimal("0")
    elif mutation == "unknown_remote_state":
        service.storage.unknown_remote_state = True

    with pytest.raises(ExecutionRejected, match=message):
        service.execute("s1", approved=True, now=NOW)

    assert gateway.post_count == 0


def test_auto_mode_skips_only_manual_approval(service):
    service, gateway = service
    service.config.trading.mode = ExecutionMode.AUTO

    service.execute("s1", approved=False, now=NOW)

    assert gateway.post_count == 1
    assert gateway.last_draft.execution_mode is ExecutionMode.AUTO


def test_ambiguous_post_errors_are_sanitized_and_marked_unknown(service):
    service, gateway = service
    gateway.raise_error = RuntimeError("private-key-value exploded")

    with pytest.raises(RuntimeError):
        service.execute("s1", approved=True, now=NOW)

    assert service.storage.unknown_messages == [
        "RuntimeError: <redacted> exploded"
    ]


def test_ambiguous_post_errors_redact_sensitive_environment_values(
    service, monkeypatch
):
    service, gateway = service
    monkeypatch.setenv("POLYMARKET_API_SECRET", "real-secret-value")
    gateway.raise_error = RuntimeError("real-secret-value exploded")

    with pytest.raises(RuntimeError):
        service.execute("s1", approved=True, now=NOW)

    assert service.storage.unknown_messages == [
        "RuntimeError: <redacted> exploded"
    ]


def test_idempotency_key_includes_order_side(service):
    from trader.execution import idempotency_key

    service, _ = service
    buy = service.storage.draft
    sell = buy.model_copy(update={"side": "SELL"})

    assert idempotency_key(buy) != idempotency_key(sell)


def test_real_storage_loads_executable_strategy_and_active_submission(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    market = FootballMarket(
        market_id="m1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(days=1),
        rules="90-minute rules",
        rules_verified=True,
        quotes=(
            OutcomeQuote(outcome=Outcome.HOME, token_id="yes-home"),
            OutcomeQuote(outcome=Outcome.DRAW, token_id="yes-draw"),
            OutcomeQuote(outcome=Outcome.AWAY, token_id="yes-away"),
        ),
    )
    db.save_market_snapshot(market, NOW)
    assessment = ResearchAssessment(
        market_id="m1",
        researched_at=NOW,
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        contrary_case="Away transitions remain the main threat.",
        summary="Home first.",
    )
    db.save_research("research-1", "T24", assessment, NOW)
    candidate = StrategyCandidate(
        market_id="m1",
        mode=StrategyMode.CONSERVATIVE,
        covered_outcomes=(Outcome.HOME, Outcome.DRAW),
        excluded_outcome=Outcome.AWAY,
        instrument_token_id="no-away",
        side="BUY",
        limit_price=Decimal("0.80"),
        estimated_max_loss=Decimal("5.0000"),
        rationale="conservative",
    )
    db.save_strategy("strategy-1", "research-1", candidate, NOW + timedelta(hours=1))

    strategy, draft = db.load_executable_strategy("strategy-1")
    assert strategy.rules_verified is True
    assert strategy.event_id == "event-1"
    assert strategy.league == "epl"
    assert strategy.mode == "conservative"
    assert strategy.covered_outcomes == (Outcome.HOME, Outcome.DRAW)
    assert draft.token_id == "no-away"
    assert draft.price == Decimal("0.80")
    assert draft.size == Decimal("6.25")
    assert db.has_active_submission("strategy-1") is False

    db.reserve_submission("key-1", "strategy-1", NOW.isoformat())
    assert db.has_active_submission("strategy-1") is True


def test_real_storage_execution_fails_closed_without_allowance_status(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (NOW.isoformat().replace("+00:00", "Z"), "10", "0", "10", "0"),
        )
    public = FakePublic()
    gateway = FakeGateway()
    gateway.collateral_allowance = None
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
        risk=SimpleNamespace(
            per_match_fraction=Decimal("0.01"),
            per_match_cap_usd=Decimal("5"),
            daily_fraction=Decimal("0.05"),
            daily_cap_usd=Decimal("25"),
            unresolved_fraction=Decimal("0.10"),
            unresolved_cap_usd=Decimal("50"),
        ),
    )
    service = ExecutionService(config, db, public, gateway)

    with pytest.raises(ExecutionRejected, match="allowance"):
        service.execute("strategy-1", approved=True, now=NOW)

    assert gateway.post_count == 0


def test_real_storage_execution_refreshes_live_balance_and_allowance(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    public = FakePublic()
    gateway = FakeGateway()
    gateway.account_state = lambda: {
        "cash": Decimal("100"),
        "position_value": Decimal("0"),
        "equity": Decimal("100"),
        "open_risk": Decimal("0"),
        "collateral_allowance": Decimal("100"),
        "balance_matches_configured_order": True,
        "positions": [],
    }
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
        risk=SimpleNamespace(
            per_match_fraction=Decimal("0.01"),
            per_match_cap_usd=Decimal("5"),
            daily_fraction=Decimal("0.05"),
            daily_cap_usd=Decimal("25"),
            unresolved_fraction=Decimal("0.10"),
            unresolved_cap_usd=Decimal("50"),
        ),
    )
    service = ExecutionService(config, db, public, gateway)

    remote = service.execute("strategy-1", approved=True, now=NOW)

    assert remote.order_id == "order-123"
    assert gateway.post_count == 1
    assert db.latest_remote_account_state()["collateral_allowance"] == "100"


def test_cancel_all_calls_remote_then_sync(service):
    service, _ = service

    summary = service.cancel_all(NOW)

    assert summary.canceled == ("o1",)
    assert summary.not_canceled == ("o2",)
    assert service.storage.synced is True


def test_sync_persists_precise_account_state_when_gateway_supports_it(service):
    service, _ = service

    summary = service.sync(NOW)

    assert summary.open_orders == 1
    assert summary.trades == 1
    assert summary.positions == 2
    assert summary.cash == Decimal("52.5536")
    assert summary.position_value == Decimal("12.50")
    assert summary.equity == Decimal("65.0536")
    assert summary.reconciled_orders == 0
    assert summary.confirmed_fills == 0
    assert summary.incomplete_orders == 0
    assert summary.attribution_errors == 0
    assert service.storage.synced_account == {
        "cash": Decimal("52.5536"),
        "position_value": Decimal("12.50"),
        "equity": Decimal("65.0536"),
        "open_risk": Decimal("0"),
        "collateral_allowance": Decimal("10"),
        "balance_matches_configured_order": True,
        "positions": [{"asset": "token-1"}, {"asset": "token-2"}],
    }


def test_sync_reconciles_exact_remote_order_and_confirmed_project_fill(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )

    gateway = FakeGateway()
    gateway.fee_descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_MATCHED",
        "original_size": "5",
        "size_matched": "5",
    }
    gateway.trades = lambda: [
        {
            "id": "trade-1",
            "taker_order_id": "remote-1",
            "asset_id": "token-1",
            "side": "BUY",
            "price": "0.80",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-13T12:00:01Z",
            "fee_rate_bps": "0",
        },
        {
            "id": "unrelated",
            "taker_order_id": "someone-else",
            "maker_orders": [],
        },
    ]
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
        risk=SimpleNamespace(),
    )
    service = ExecutionService(config, db, FakePublic(), gateway)

    first = service.sync(NOW)
    second = service.sync(NOW + timedelta(minutes=1))

    order = db.conn.execute("SELECT * FROM orders WHERE id = ?", (local_id,)).fetchone()
    fills = db.conn.execute("SELECT * FROM order_fills").fetchall()
    assert order["status"] == "matched"
    assert len(fills) == 1
    assert fills[0]["remote_trade_id"] == "trade-1"
    assert fills[0]["status"] == "confirmed"
    assert fills[0]["fee_amount"] == "0.040000"
    assert first.reconciled_orders == 1
    assert first.confirmed_fills == 1
    assert first.incomplete_orders == 0
    assert first.attribution_errors == 0
    assert second.confirmed_fills == 1


def test_sync_ingests_external_trades_not_from_local_orders(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-ext", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )

    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_MATCHED",
        "original_size": "5",
        "size_matched": "5",
    }
    gateway.trades = lambda: [
        {
            "id": "trade-project",
            "taker_order_id": "remote-1",
            "asset_id": "token-1",
            "side": "BUY",
            "price": "0.80",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-13T12:00:01Z",
            "fee_rate_bps": "0",
        },
        {
            # placed directly on Polymarket; no local order references it
            "id": "trade-external",
            "taker_order_id": "0xnottracked",
            "asset_id": "token-other",
            "side": "SELL",
            "price": "0.33",
            "size": "20",
            "status": "CONFIRMED",
            "match_time": "2026-07-13T13:00:00Z",
            "fee_rate_bps": "0",
        },
    ]
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
        risk=SimpleNamespace(),
    )
    service = ExecutionService(config, db, FakePublic(), gateway)

    first = service.sync(NOW)
    second = service.sync(NOW + timedelta(minutes=1))

    # project fill attributed to the local order
    project_fills = db.conn.execute("SELECT * FROM order_fills").fetchall()
    assert len(project_fills) == 1
    assert project_fills[0]["remote_trade_id"] == "trade-project"

    # external trade recorded separately, idempotent across syncs
    assert first.external_fills == 1
    assert second.external_fills == 1
    externals = db.external_fills()
    assert len(externals) == 1
    assert externals[0]["remote_trade_id"] == "trade-external"
    assert externals[0]["side"] == "SELL"
    assert externals[0]["price"] == "0.33"


def test_sync_keeps_unavailable_taker_fee_unknown_and_audits(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_MATCHED",
    }
    gateway.trades = lambda: [
        {
            "id": "trade-unknown-fee",
            "taker_order_id": "remote-1",
            "asset_id": "token-1",
            "side": "BUY",
            "price": "0.80",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-13T12:00:01Z",
            "fee_amount": "0",
        }
    ]
    gateway.fee_error = PlatformFeeUnavailable(
        "authoritative platform fee is unavailable"
    )
    service = ExecutionService(
        SimpleNamespace(
            trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
            risk=SimpleNamespace(),
        ),
        db,
        FakePublic(),
        gateway,
    )

    summary = service.sync(NOW)

    fill = db.conn.execute("SELECT * FROM order_fills").fetchone()
    audit = db.conn.execute(
        "SELECT kind FROM audit_events ORDER BY id DESC LIMIT 1"
    ).fetchone()
    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("fill_fee_reconstruction_incomplete", str(local_id)),
    ).fetchone()
    assert summary.confirmed_fills == 1
    assert fill["fee_amount"] is None
    assert audit["kind"] == "fill_fee_reconstruction_incomplete"
    assert diagnostic["status"] == "open"
    assert json.loads(diagnostic["evidence_json"])["remote_trade_ids"] == [
        "trade-unknown-fee"
    ]


def test_sync_opens_attribution_diagnostic_separate_from_fee_diagnostic(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.trades = lambda: [
        {
            "id": "ambiguous-trade",
            "taker_order_id": "other",
            "maker_orders": [
                {"order_id": "remote-1"},
                {"order_id": "remote-1"},
            ],
        }
    ]
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )

    summary = service.sync(NOW)

    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE status = 'open'"
    ).fetchone()
    assert summary.attribution_errors == 1
    assert diagnostic["code"] == "fill_attribution_error"
    assert json.loads(diagnostic["evidence_json"])["remote_trade_ids"] == [
        "ambiguous-trade"
    ]


def test_sync_opens_partial_fill_diagnostic_under_its_own_code(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_LIVE",
        "original_size": "5",
        "size_matched": "2",
    }
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )

    service.sync(NOW)

    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("partial_fill", str(local_id)),
    ).fetchone()
    assert diagnostic is not None
    assert diagnostic["status"] == "open"
    assert diagnostic["severity"] == "warning"


def test_sync_resolves_partial_fill_after_authoritative_full_match(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_LIVE",
        "original_size": "5",
        "size_matched": "2",
    }
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )
    service.sync(NOW)
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_MATCHED",
        "original_size": "5",
        "size_matched": "5",
    }

    service.sync(NOW + timedelta(minutes=1))

    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("partial_fill", str(local_id)),
    ).fetchone()
    event = db.conn.execute(
        "SELECT evidence_json FROM diagnostic_events "
        "WHERE diagnostic_id = ? AND event_type = 'resolved' ORDER BY id DESC",
        (diagnostic["id"],),
    ).fetchone()
    evidence = json.loads(event["evidence_json"])
    assert diagnostic["status"] == "resolved"
    assert evidence["remote_order_id"] == "remote-1"
    assert evidence["authoritative_status"] == "matched"
    assert evidence["matched_size"] == "5"


def test_sync_ignores_malformed_optional_partial_fill_sizes(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_LIVE",
        "original_size": "invalid",
        "size_matched": "2",
    }
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )

    summary = service.sync(NOW)

    assert summary.reconciled_orders == 1
    assert summary.incomplete_orders == 0
    assert db.scalar("SELECT COUNT(*) FROM diagnostics") == 0


def test_sync_opens_stale_open_order_diagnostic_under_its_own_code(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_LIVE",
        "expiration": str(int((NOW - timedelta(minutes=1)).timestamp())),
    }
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )

    service.sync(NOW)

    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("stale_open_order", str(local_id)),
    ).fetchone()
    order = db.conn.execute(
        "SELECT status FROM orders WHERE id = ?", (local_id,)
    ).fetchone()
    assert diagnostic is not None
    assert diagnostic["status"] == "open"
    assert order["status"] == "live"


def test_sync_resolves_stale_order_after_authoritative_future_expiration(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_LIVE",
        "expiration": str(int((NOW - timedelta(minutes=1)).timestamp())),
    }
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )
    service.sync(NOW)
    future = NOW + timedelta(hours=1)
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_LIVE",
        "expiration": str(int(future.timestamp())),
    }

    service.sync(NOW + timedelta(minutes=1))

    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("stale_open_order", str(local_id)),
    ).fetchone()
    event = db.conn.execute(
        "SELECT evidence_json FROM diagnostic_events "
        "WHERE diagnostic_id = ? AND event_type = 'resolved' ORDER BY id DESC",
        (diagnostic["id"],),
    ).fetchone()
    evidence = json.loads(event["evidence_json"])
    assert diagnostic["status"] == "resolved"
    assert evidence["remote_order_id"] == "remote-1"
    assert evidence["authoritative_status"] == "live"
    assert evidence["expiration"] == future.isoformat().replace("+00:00", "Z")


def test_sync_does_not_guess_status_when_exact_order_lookup_fails(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-1",
        payload_json='{"known":true}',
        updated_at=NOW,
    )
    gateway = FakeGateway()
    gateway.fee_descriptor = PlatformFeeDescriptor(
        rate=Decimal("0.05"), exponent=1, taker_only=True
    )
    gateway.trades = lambda: [
        {
            "id": "trade-after-order-expiry",
            "taker_order_id": "remote-1",
            "asset_id": "token-1",
            "side": "BUY",
            "price": "0.80",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-13T12:00:01Z",
            "fee_amount": "0",
        }
    ]

    def fail_lookup(order_id):
        raise RuntimeError("temporary remote error")

    gateway.order = fail_lookup
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )

    summary = service.sync(NOW + timedelta(minutes=1))

    row = db.conn.execute("SELECT * FROM orders WHERE id = ?", (local_id,)).fetchone()
    assert row["status"] == "unknown_remote"
    assert row["payload_json"] == '{"known":true}'
    assert summary.reconciled_orders == 0
    assert summary.incomplete_orders == 1
    assert summary.confirmed_fills == 1
    fill = db.conn.execute("SELECT * FROM order_fills").fetchone()
    assert fill["fee_amount"] == "0.040000"
    diagnostic = db.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("remote_order_detail_unavailable", str(local_id)),
    ).fetchone()
    assert diagnostic is not None
    assert diagnostic["status"] == "open"
    assert db.has_open_order_for_market("m1") is True


def test_later_authoritative_sync_resolves_unknown_remote_without_resubmission(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)
    local_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-13T12:00:00Z"
    )
    db.update_order(
        local_id,
        status="unknown_remote",
        remote_order_id="remote-1",
        payload_json='{"known":true}',
        updated_at=NOW,
    )
    operations = OperationsStorage(db)
    operations.upsert_diagnostic(
        code="remote_order_detail_unavailable",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id=str(local_id),
        approval_required=True,
        evidence={"remote_order_id": "remote-1", "error": "timeout"},
        recommendation="Synchronize again.",
        now=NOW,
    )
    gateway = FakeGateway()
    gateway.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_CANCELLED",
    }
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        db,
        FakePublic(),
        gateway,
    )

    summary = service.sync(NOW + timedelta(minutes=1))

    order = db.conn.execute(
        "SELECT status FROM orders WHERE id = ?", (local_id,)
    ).fetchone()
    diagnostic = db.conn.execute(
        "SELECT status FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("remote_order_detail_unavailable", str(local_id)),
    ).fetchone()
    assert order["status"] == "cancelled"
    assert diagnostic["status"] == "resolved"
    assert summary.reconciled_orders == 1
    assert gateway.post_count == 0


def test_restart_recovery_blocks_duplicate_until_authoritative_cancelled_evidence(
    tmp_path,
) -> None:
    database_path = tmp_path / "trader.db"
    initial = Storage.open(database_path)
    initial.initialize()
    _seed_real_storage_strategy(initial)

    class InterruptedAfterRemoteAcceptance(FakeGateway):
        def prepare_gtd(self, draft):
            self.last_draft = draft
            return SimpleNamespace(
                order_id="remote-before-restart",
                signed_order={"signed": True},
                order_type="GTD",
            )

        def post_prepared_gtd(self, prepared):
            assert prepared.order_id == "remote-before-restart"
            self.post_count += 1
            raise RuntimeError("connection dropped after remote acceptance")

        def post_gtd(self, draft):
            raise AssertionError("execute must use the two-phase gateway")

    interrupted = InterruptedAfterRemoteAcceptance()
    interrupted.account_state = lambda: {
        "cash": Decimal("100"),
        "position_value": Decimal("0"),
        "equity": Decimal("100"),
        "open_risk": Decimal("0"),
        "collateral_allowance": Decimal("100"),
        "balance_matches_configured_order": True,
        "positions": [],
    }
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
        risk=SimpleNamespace(
            per_match_fraction=Decimal("0.01"),
            per_match_cap_usd=Decimal("5"),
            daily_fraction=Decimal("0.05"),
            daily_cap_usd=Decimal("25"),
            unresolved_fraction=Decimal("0.10"),
            unresolved_cap_usd=Decimal("50"),
        ),
    )
    interrupted_service = ExecutionService(
        config, initial, FakePublic(), interrupted
    )

    # Issue #127: POST-boundary ambiguity is now the structured
    # RemoteSubmissionUnknown class (still a RuntimeError).
    with pytest.raises(RemoteSubmissionUnknown):
        interrupted_service.execute("strategy-1", approved=True, now=NOW)

    submitted = initial.conn.execute("SELECT * FROM orders").fetchone()
    local_id = int(submitted["id"])
    restart_key = str(submitted["idempotency_key"])
    assert submitted["status"] == "unknown_remote"
    assert submitted["remote_order_id"] == "remote-before-restart"
    assert json.loads(submitted["payload_json"])["max_loss"] == "1.000000"
    assert initial.risk_totals(NOW.date()) == (
        Decimal("1.000000"),
        Decimal("1.000000"),
    )
    assert interrupted.post_count == 1
    assert interrupted.cancel_count == 0
    initial.close()

    reopened = Storage.open(database_path)
    reopened.initialize()
    unavailable = FakeGateway()
    unavailable.open_orders = lambda: []
    unavailable.trades = lambda: []
    unavailable.positions = lambda: []

    def fail_lookup(order_id):
        assert order_id == "remote-before-restart"
        raise RuntimeError("temporary remote detail failure")

    unavailable.order = fail_lookup
    service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        reopened,
        FakePublic(),
        unavailable,
    )

    first = service.sync(NOW + timedelta(minutes=1))

    order = reopened.conn.execute(
        "SELECT status FROM orders WHERE id = ?", (local_id,)
    ).fetchone()
    diagnostic = reopened.conn.execute(
        "SELECT status FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("remote_order_detail_unavailable", str(local_id)),
    ).fetchone()
    assert first.incomplete_orders == 1
    assert order["status"] == "unknown_remote"
    assert diagnostic["status"] == "open"
    assert reopened.has_active_submission("strategy-1") is True
    assert reopened.has_open_order_for_market("m1") is True
    assert reopened.risk_totals(NOW.date()) == (
        Decimal("1.000000"),
        Decimal("1.000000"),
    )
    with pytest.raises(DuplicateSubmission):
        reopened.reserve_submission(
            restart_key, "strategy-1", "2026-07-13T12:01:01Z"
        )
    assert unavailable.post_count == 0
    assert unavailable.cancel_count == 0

    authoritative = FakeGateway()
    authoritative.open_orders = lambda: []
    authoritative.trades = lambda: []
    authoritative.positions = lambda: []
    authoritative.order = lambda order_id: {
        "id": order_id,
        "status": "ORDER_STATUS_CANCELLED",
    }
    recovered_service = ExecutionService(
        SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.MANUAL)),
        reopened,
        FakePublic(),
        authoritative,
    )

    second = recovered_service.sync(NOW + timedelta(minutes=2))

    order = reopened.conn.execute(
        "SELECT status FROM orders WHERE id = ?", (local_id,)
    ).fetchone()
    diagnostic = reopened.conn.execute(
        "SELECT status FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("remote_order_detail_unavailable", str(local_id)),
    ).fetchone()
    assert second.reconciled_orders == 1
    assert order["status"] == "cancelled"
    assert diagnostic["status"] == "resolved"
    assert reopened.has_active_submission("strategy-1") is False
    assert reopened.has_open_order_for_market("m1") is False
    assert reopened.risk_totals(NOW.date()) == (Decimal("0"), Decimal("0"))
    with pytest.raises(DuplicateSubmission):
        reopened.reserve_submission(
            restart_key, "strategy-1", "2026-07-13T12:02:01Z"
        )
    assert authoritative.post_count == 0
    assert authoritative.cancel_count == 0
    reopened.close()


def test_definite_prepare_error_does_not_reserve_submission(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_real_storage_strategy(db)

    class InvalidBeforeSubmission(FakeGateway):
        def prepare_gtd(self, draft):
            self.last_draft = draft
            raise ValueError("invalid order before submission")

        def post_prepared_gtd(self, prepared):
            raise AssertionError("invalid prepared order must not be posted")

        def post_gtd(self, draft):
            raise AssertionError("execute must use the two-phase gateway")

    gateway = InvalidBeforeSubmission()
    gateway.account_state = lambda: {
        "cash": Decimal("100"),
        "position_value": Decimal("0"),
        "equity": Decimal("100"),
        "open_risk": Decimal("0"),
        "collateral_allowance": Decimal("100"),
        "balance_matches_configured_order": True,
        "positions": [],
    }
    service = ExecutionService(
        SimpleNamespace(
            trading=SimpleNamespace(mode=ExecutionMode.MANUAL),
            risk=SimpleNamespace(
                per_match_fraction=Decimal("0.01"),
                per_match_cap_usd=Decimal("5"),
                daily_fraction=Decimal("0.05"),
                daily_cap_usd=Decimal("25"),
                unresolved_fraction=Decimal("0.10"),
                unresolved_cap_usd=Decimal("50"),
            ),
        ),
        db,
        FakePublic(),
        gateway,
    )

    # Issue #127: a definite pre-POST prepare error is classified
    # PreSubmissionFailure (remote side effect proven zero).
    with pytest.raises(PreSubmissionFailure):
        service.execute("strategy-1", approved=True, now=NOW)

    assert db.scalar("SELECT COUNT(*) FROM orders") == 0
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0
    db.close()


def _seed_real_storage_strategy(db: Storage) -> None:
    market = FootballMarket(
        market_id="m1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(days=1),
        rules="90-minute rules",
        rules_verified=True,
        quotes=(
            OutcomeQuote(
                outcome=Outcome.HOME,
                token_id="token-1",
                best_ask=Decimal("0.80"),
                tick_size=Decimal("0.01"),
            ),
            OutcomeQuote(outcome=Outcome.DRAW, token_id="yes-draw"),
            OutcomeQuote(outcome=Outcome.AWAY, token_id="yes-away"),
        ),
    )
    db.save_market_snapshot(market, NOW)
    assessment = ResearchAssessment(
        market_id="m1",
        researched_at=NOW,
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        contrary_case="Away transitions remain the main threat.",
        summary="Home first.",
    )
    db.save_research("research-1", "T24", assessment, NOW)
    candidate = StrategyCandidate(
        market_id="m1",
        mode=StrategyMode.CONSERVATIVE,
        covered_outcomes=(Outcome.HOME, Outcome.DRAW),
        excluded_outcome=Outcome.AWAY,
        instrument_token_id="token-1",
        side="BUY",
        limit_price=Decimal("0.80"),
        estimated_max_loss=Decimal("5.0000"),
        rationale="conservative",
    )
    db.save_strategy("strategy-1", "research-1", candidate, NOW + timedelta(hours=1))
