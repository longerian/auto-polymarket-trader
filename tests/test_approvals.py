from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from trader.approvals import ApprovalService, ApprovalSnapshot, approval_fingerprint
from trader.execution import (
    ExecutionRejected,
    PreSubmissionFailure,
    RemoteConfirmedLocalFailure,
    StrategyPreflightReport,
)
from trader.models import OrderDraft
from trader.polymarket_live import RemoteOrder

NOW = datetime(2026, 7, 13, 12, tzinfo=UTC)


@dataclass(frozen=True)
class FakeStrategy:
    id: str = "strategy-1"
    strategy_key: str = "football_1x2_coverage"
    strategy_version: str = "1.0.0"
    mode: str = "conservative"
    market_id: str = "market-1"
    event_id: str = "event-1"
    instrument_token_id: str = "token-home"
    covered_outcomes: tuple[str, ...] = ("home", "draw")
    research_id: str = "research-t2-1"
    market_snapshot_id: int = 42


class FakeStorage:
    def __init__(self) -> None:
        self.strategy = FakeStrategy()
        self.local_orders: dict[str, int] = {}
        self.lookup_error: Exception | None = None

    def load_executable_strategy(self, strategy_id: str):
        assert strategy_id == self.strategy.id
        return self.strategy, SimpleNamespace(token_id="token-home")

    def local_order_id_for_remote_order(self, remote_order_id: str) -> int:
        if self.lookup_error is not None:
            raise self.lookup_error
        return self.local_orders[remote_order_id]


class FakeOperations:
    def __init__(self) -> None:
        self.approvals: dict[int, dict[str, object]] = {}
        self.consume_error: Exception | None = None

    def save_approval(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
        approved_at: datetime,
    ) -> int:
        approval_id = len(self.approvals) + 1
        self.approvals[approval_id] = {
            "workflow_id": workflow_id,
            "strategy_id": strategy_id,
            "fingerprint": fingerprint,
            "phrase": phrase,
            "approved_at": approved_at,
            "status": "approved",
            "reason": None,
            "order_id": None,
        }
        return approval_id

    def claim_approval(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
        approved_at: datetime,
    ) -> int:
        existing = next(
            (
                approval
                for approval in self.approvals.values()
                if approval["workflow_id"] == workflow_id
                and approval["strategy_id"] == strategy_id
                and approval["fingerprint"] == fingerprint
            ),
            None,
        )
        if existing is not None:
            raise ValueError(f"approval fingerprint is already {existing['status']}")
        return self.save_approval(
            workflow_id,
            strategy_id,
            fingerprint,
            phrase,
            approved_at,
        )

    def invalidate_approval(
        self, approval_id: int, reason: str, invalidated_at: datetime
    ) -> None:
        self.approvals[approval_id]["status"] = "invalidated"
        self.approvals[approval_id]["reason"] = reason
        self.approvals[approval_id]["invalidated_at"] = invalidated_at

    def consume_approval(self, approval_id: int, order_id: int | None = None) -> None:
        if self.consume_error is not None:
            raise self.consume_error
        self.approvals[approval_id]["status"] = "consumed"
        self.approvals[approval_id]["order_id"] = order_id


class FakeExecution:
    def __init__(self) -> None:
        self.storage = FakeStorage()
        self.live = SimpleNamespace(
            configured_funder="0xABCDEF",
            configured_signature_type=2,
        )
        self.current_ask = Decimal("0.40")
        self.target_size = Decimal("2.50")
        self.maximum_cost = Decimal("1.00")
        self.max_loss = Decimal("1.00")
        self.cash = Decimal("10")
        self.equity = Decimal("10")
        self.collateral_allowance = Decimal("10")
        self.open_orders = 0
        self.positions = 0
        self.risk_budget = Decimal("1.00")
        self.worst_case_fee = Decimal("0.01")
        self.fee_rate = Decimal("0.02")
        self.fee_exponent = 1
        self.fee_source = "test"
        self.side = "BUY"
        self.expires_at = NOW + timedelta(minutes=30)
        self.post_count = 0
        self.execute_error: Exception | None = None
        self.execute_calls: list[tuple[str, bool, datetime]] = []
        self.mutate_before_post = False
        self.pre_post_mutation: tuple[str, object] | None = None

    def preflight_strategy(
        self, strategy_id: str, now: datetime
    ) -> StrategyPreflightReport:
        draft = OrderDraft(
            strategy_id=strategy_id,
            token_id="token-home",
            side=self.side,
            price=Decimal("0.40"),
            size=self.target_size,
            max_loss=self.max_loss,
            expires_at=self.expires_at,
        )
        return StrategyPreflightReport(
            ready=True,
            strategy_id=strategy_id,
            mode="conservative",
            covered_outcomes=("home", "draw"),
            execution_mode="manual",
            geo_blocked=False,
            account_config_matches=True,
            cash=self.cash,
            equity=self.equity,
            collateral_allowance=self.collateral_allowance,
            open_orders=self.open_orders,
            positions=self.positions,
            limit_price=Decimal("0.40"),
            current_ask=self.current_ask,
            tick_size=Decimal("0.01"),
            min_order_size=Decimal("0.50"),
            minimum_required_cost=Decimal("0.20"),
            risk_budget=self.risk_budget,
            target_size=self.target_size,
            principal=self.maximum_cost,
            worst_case_fee=self.worst_case_fee,
            maximum_cost=self.maximum_cost,
            fee_rate=self.fee_rate,
            fee_exponent=self.fee_exponent,
            fee_source=self.fee_source,
            share_shortfall=Decimal("0"),
            budget_shortfall=Decimal("0"),
            max_loss=self.max_loss,
            profit_if_hit=Decimal("1.50"),
            blockers=(),
            draft=draft,
        )

    def execute(
        self,
        strategy_id: str,
        *,
        approved: bool,
        now: datetime,
        preflight_guard=None,
    ):
        self.execute_calls.append((strategy_id, approved, now))
        if self.execute_error is not None:
            raise self.execute_error
        if self.mutate_before_post:
            self.target_size += Decimal("0.01")
        if self.pre_post_mutation is not None:
            field, changed = self.pre_post_mutation
            setattr(self, field, changed)
        preflight = self.preflight_strategy(strategy_id, now)
        if preflight_guard is not None:
            preflight_guard(preflight)
        self.post_count += 1
        remote = RemoteOrder("remote-1", "live", {"id": "remote-1"})
        self.storage.local_orders[remote.order_id] = 17
        return remote


@pytest.fixture
def fake_execution() -> FakeExecution:
    return FakeExecution()


@pytest.fixture
def fake_operations() -> FakeOperations:
    return FakeOperations()


@pytest.fixture
def approval_service(
    fake_execution: FakeExecution, fake_operations: FakeOperations
) -> ApprovalService:
    return ApprovalService(fake_execution, fake_operations)


@pytest.mark.parametrize("phrase", ["可以", "确认", "继续", "approved", "批准"])
def test_approval_rejects_ambiguous_language(
    phrase: str,
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    with pytest.raises(ExecutionRejected, match="exact approval phrase"):
        approval_service.approve_and_execute("wf-1", "strategy-1", "fp", phrase, NOW)

    assert fake_execution.post_count == 0
    assert fake_operations.approvals == {}


def test_price_change_invalidates_approval(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.current_ask = shown.current_ask + Decimal("0.01")

    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    assert fake_execution.post_count == 0
    assert tuple(fake_operations.approvals.values())[0]["status"] == "invalidated"


def test_size_change_invalidates_approval(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.target_size += Decimal("0.01")

    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "approve the current strategy",
            NOW + timedelta(seconds=5),
        )

    assert fake_execution.post_count == 0


@pytest.mark.parametrize(
    ("field", "changed"),
    [
        ("cash", Decimal("9.99")),
        ("equity", Decimal("9.99")),
        ("collateral_allowance", Decimal("9.99")),
        ("open_orders", 1),
        ("positions", 1),
        ("risk_budget", Decimal("0.99")),
        ("side", "SELL"),
        ("expires_at", NOW + timedelta(minutes=29)),
    ],
)
def test_account_risk_or_order_change_invalidates_approval(
    field: str,
    changed: object,
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    setattr(fake_execution, field, changed)

    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    assert fake_execution.post_count == 0


def test_execute_time_preflight_change_is_checked_before_remote_post(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.mutate_before_post = True

    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    assert fake_execution.post_count == 0


@pytest.mark.parametrize(
    ("field", "changed"),
    [
        ("worst_case_fee", Decimal("0.02")),
        ("fee_rate", Decimal("0.03")),
        ("fee_exponent", 2),
        ("fee_source", "changed-source"),
    ],
)
def test_execute_time_fee_change_is_checked_before_remote_post(
    field: str,
    changed: object,
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.pre_post_mutation = (field, changed)

    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    assert fake_execution.post_count == 0


@pytest.mark.parametrize("phrase", ["批准当前策略", "approve the current strategy"])
def test_exact_phrase_executes_once_and_consumes_approval(
    phrase: str,
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)

    remote = approval_service.approve_and_execute(
        "wf-1",
        "strategy-1",
        shown.fingerprint,
        phrase,
        NOW + timedelta(seconds=5),
    )

    assert remote.order_id == "remote-1"
    assert fake_execution.execute_calls == [
        ("strategy-1", True, NOW + timedelta(seconds=5))
    ]
    approval = tuple(fake_operations.approvals.values())[0]
    assert approval["status"] == "consumed"
    assert approval["order_id"] == 17


def test_auto_policy_execution_uses_same_snapshot_guard_and_audit_row(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    from types import SimpleNamespace

    from trader.models import ExecutionMode

    fake_execution.config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.AUTO)
    )
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)

    remote = approval_service.execute_automatic(
        "wf-1", "strategy-1", shown.fingerprint, NOW
    )

    assert remote.order_id == "remote-1"
    assert fake_execution.execute_calls[-1][1] is False
    approval = tuple(fake_operations.approvals.values())[0]
    assert approval["phrase"] == "auto-policy:pilot-v1"
    assert approval["status"] == "consumed"


def test_execution_rejection_invalidates_persisted_approval(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.execute_error = ExecutionRejected("already submitted")

    with pytest.raises(ExecutionRejected, match="already submitted"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    approval = tuple(fake_operations.approvals.values())[0]
    assert approval["status"] == "invalidated"
    # Issue #94 contract: whitelisted blocker messages persist; unknown
    # content collapses to the sanitized generic form.
    assert approval["reason"] == "ExecutionRejected: already submitted"


def test_submitted_snapshot_cannot_be_replayed_when_local_lookup_fails(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.storage.lookup_error = LookupError("local order missing")

    with pytest.raises(
        RemoteConfirmedLocalFailure, match="approval finalization failed"
    ):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )
    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=6),
        )

    assert fake_execution.post_count == 1
    approval = tuple(fake_operations.approvals.values())[0]
    assert approval["status"] == "invalidated"
    assert "remote submission finalization failed" in str(approval["reason"])


def test_remote_success_then_consume_failure_is_terminal(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_operations.consume_error = RuntimeError("consume failed")

    with pytest.raises(
        RemoteConfirmedLocalFailure, match="approval finalization failed"
    ):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    approval = tuple(fake_operations.approvals.values())[0]
    assert approval["status"] == "invalidated"
    assert "remote submission finalization failed" in str(approval["reason"])
    assert fake_execution.post_count == 1


@pytest.mark.parametrize(
    "error_type", [RuntimeError, ValueError, LookupError, ExecutionRejected]
)
def test_untrusted_execution_failure_does_not_persist_secret(
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
    error_type,
) -> None:
    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.execute_error = error_type(sentinel)

    with pytest.raises(error_type, match=sentinel):
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "approve the current strategy",
            NOW + timedelta(seconds=5),
        )

    approval = tuple(fake_operations.approvals.values())[0]
    assert approval["status"] == "invalidated"
    assert sentinel not in str(approval["reason"])
    assert approval["reason"] == f"{error_type.__name__}: operation failed"


@pytest.mark.parametrize("terminal_status", ["invalidated", "consumed"])
def test_existing_terminal_fingerprint_cannot_post_again(
    terminal_status: str,
    approval_service: ApprovalService,
    fake_execution: FakeExecution,
    fake_operations: FakeOperations,
) -> None:
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    approval_id = fake_operations.save_approval(
        "wf-1",
        "strategy-1",
        shown.fingerprint,
        "批准当前策略",
        NOW,
    )
    fake_operations.approvals[approval_id]["status"] = terminal_status

    # Issue #127 P0-1: claim-phase failures are now classified by the
    # boundary owner as PreSubmissionFailure (proven pre-POST, no system
    # halt); the underlying duplicate-approval cause chain is preserved.
    with pytest.raises(PreSubmissionFailure) as caught:
        approval_service.approve_and_execute(
            "wf-1",
            "strategy-1",
            shown.fingerprint,
            "批准当前策略",
            NOW + timedelta(seconds=5),
        )

    assert isinstance(caught.value.__cause__, ValueError)
    assert f"already {terminal_status}" in str(caught.value.__cause__)

    assert fake_execution.post_count == 0


def test_snapshot_fingerprint_is_canonical_and_keeps_decimal_strings(
    approval_service: ApprovalService,
) -> None:
    snapshot = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)

    assert snapshot.funder_address == "0xabcdef"
    assert snapshot.preflight_at == NOW
    assert snapshot.model_dump(mode="json")["target_size"] == "2.50"
    assert snapshot.model_dump(mode="json")["cash"] == "10"
    assert snapshot.side == "BUY"
    assert snapshot.expires_at == NOW + timedelta(minutes=30)
    assert snapshot.fingerprint == approval_fingerprint(snapshot)
    assert snapshot.fingerprint == approval_fingerprint(
        ApprovalSnapshot(**snapshot.model_dump())
    )


@pytest.mark.parametrize(
    ("field", "expected", "changed"),
    [
        ("worst_case_fee", Decimal("0.01"), Decimal("0.02")),
        ("fee_rate", Decimal("0.02"), Decimal("0.03")),
        ("fee_exponent", 1, 2),
        ("fee_source", "test", "changed-source"),
    ],
)
def test_snapshot_fingerprint_includes_fee_material(
    field: str,
    expected: object,
    changed: object,
    approval_service: ApprovalService,
) -> None:
    snapshot = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)

    assert getattr(snapshot, field) == expected
    changed_snapshot = snapshot.model_copy(update={field: changed})
    assert approval_fingerprint(changed_snapshot) != snapshot.fingerprint


@pytest.mark.parametrize(
    "preflight_at",
    [
        datetime(2026, 7, 13, 12),
        datetime(
            2026,
            7,
            13,
            20,
            tzinfo=timezone(timedelta(hours=8)),
        ),
    ],
)
def test_snapshot_requires_aware_utc_preflight_timestamp(
    approval_service: ApprovalService, preflight_at: datetime
) -> None:
    snapshot = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)

    with pytest.raises(ValidationError, match="aware UTC"):
        ApprovalSnapshot(**(snapshot.model_dump() | {"preflight_at": preflight_at}))


def test_prepare_snapshot_accepts_stable_persisted_preflight_timestamp(
    approval_service: ApprovalService,
) -> None:
    persisted_at = NOW - timedelta(minutes=5)

    first = approval_service.prepare_snapshot(
        "wf-1", "strategy-1", NOW, preflight_at=persisted_at
    )
    second = approval_service.prepare_snapshot(
        "wf-1",
        "strategy-1",
        NOW + timedelta(seconds=30),
        preflight_at=persisted_at,
    )

    assert first.preflight_at == persisted_at
    assert second.preflight_at == persisted_at
    assert first.fingerprint == second.fingerprint
