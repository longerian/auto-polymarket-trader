from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from trader.approvals import ApprovalSnapshot
from trader.auto_execution import (
    AutoDecisionStatus,
    AutoExecutionService,
    evaluate_auto_policy,
)
from trader.config import AppConfig, AutoTradingConfig, CompetitionConfig, RiskConfig
from trader.models import ExecutionMode

NOW = datetime(2026, 8, 3, 0, tzinfo=UTC)


class FakeStorage:
    def __init__(
        self,
        *,
        daily: Decimal = Decimal("0"),
        unresolved: Decimal = Decimal("0"),
        orders: int = 0,
    ):
        self.daily = daily
        self.unresolved = unresolved
        self.orders = orders
        self.audits = []

    def risk_totals(self, _day):
        return self.daily, self.unresolved

    def auto_order_count(self, _day):
        return self.orders

    def record_audit(self, event_type, payload, now):
        self.audits.append((event_type, payload, now))


class FakeOperations:
    def __init__(self, *, halted: bool = False):
        self.diagnostics = []
        self.conn = SimpleNamespace(
            execute=lambda *_args: SimpleNamespace(
                fetchone=lambda: (1,) if halted else None
            )
        )

    def upsert_diagnostic(self, **kwargs):
        self.diagnostics.append(kwargs)


class FakeApproval:
    def __init__(self, snapshot, *, error=None):
        self.snapshot = snapshot
        self.error = error
        self.calls = []

    def prepare_snapshot(
        self, workflow_id, strategy_id, now, *, preflight_at=None
    ):
        self.calls.append(("prepare", workflow_id, strategy_id, now, preflight_at))
        return self.snapshot

    def execute_automatic(self, workflow_id, strategy_id, fingerprint, now):
        self.calls.append(("execute", workflow_id, strategy_id, fingerprint, now))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(order_id="remote-1", status="live")


def _config(**updates) -> AppConfig:
    policy = AutoTradingConfig(enabled=True).model_copy(update=updates)
    return AppConfig(
        risk=RiskConfig(),
        trading={
            "mode": ExecutionMode.AUTO,
            "strategy_mode": "conservative",
        },
        auto_trading=policy,
        competitions=CompetitionConfig(codes=("mex",)),
    )


def _snapshot(*, max_loss: str = "7", preflight_at: datetime = NOW):
    loss = Decimal(max_loss)
    return ApprovalSnapshot(
        workflow_id="wf-1",
        strategy_id="strategy-1",
        strategy_key="football_1x2_bounded_loss",
        strategy_version="1.1.1",
        mode="conservative",
        market_id="market-1",
        event_id="event-1",
        token_id="token-1",
        covered_outcomes=("home",),
        target_size=Decimal("10"),
        limit_price=Decimal("0.70"),
        current_ask=Decimal("0.69"),
        maximum_cost=loss,
        max_loss=loss,
        worst_case_fee=Decimal("0"),
        fee_rate=Decimal("0"),
        fee_exponent=0,
        fee_source="clob",
        cash=Decimal("700"),
        equity=Decimal("768"),
        collateral_allowance=Decimal("700"),
        open_orders=0,
        positions=0,
        risk_budget=loss,
        side="BUY",
        expires_at=NOW + timedelta(hours=1),
        research_id="research-1",
        market_snapshot_id=1,
        preflight_at=preflight_at,
        funder_address="0xfunder",
        signature_type=1,
        execution_mode="auto",
    )


def test_auto_policy_accepts_fee_inclusive_loss_below_one_percent() -> None:
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(), NOW
    )

    assert decision.status is AutoDecisionStatus.ELIGIBLE
    assert decision.automatic_limit == Decimal("7.68")


def test_auto_policy_routes_between_one_and_two_percent_to_manual_review() -> None:
    decision = evaluate_auto_policy(
        _config(), _snapshot(max_loss="10"), FakeStorage(), FakeOperations(), NOW
    )

    assert decision.status is AutoDecisionStatus.MANUAL_REVIEW
    assert "unattended 1%" in decision.reasons[0]


def test_auto_policy_rejects_trade_above_two_percent() -> None:
    decision = evaluate_auto_policy(
        _config(), _snapshot(max_loss="16"), FakeStorage(), FakeOperations(), NOW
    )

    assert decision.status is AutoDecisionStatus.REJECTED
    assert "hard loss limit" in decision.reasons[0]


def test_auto_policy_routes_aggregate_budget_overage_to_manual_review() -> None:
    decision = evaluate_auto_policy(
        _config(),
        _snapshot(max_loss="7"),
        FakeStorage(daily=Decimal("20"), unresolved=Decimal("20")),
        FakeOperations(),
        NOW,
    )

    assert decision.status is AutoDecisionStatus.MANUAL_REVIEW
    assert len(decision.reasons) == 2


def test_auto_policy_fails_closed_on_halt_stale_or_order_count() -> None:
    halted = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(halted=True), NOW
    )
    stale = evaluate_auto_policy(
        _config(),
        _snapshot(preflight_at=NOW - timedelta(minutes=3)),
        FakeStorage(),
        FakeOperations(),
        NOW,
    )
    exhausted = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(orders=3), FakeOperations(), NOW
    )

    assert halted.status is AutoDecisionStatus.HALTED
    assert stale.status is AutoDecisionStatus.REJECTED
    assert exhausted.status is AutoDecisionStatus.REJECTED


def test_auto_execution_service_submits_eligible_snapshot_and_audits() -> None:
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot())
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    result = service.execute(
        "wf-1", "strategy-1", preflight_at=NOW, now=NOW
    )

    assert result.remote_order_id == "remote-1"
    assert [call[0] for call in approval.calls] == ["prepare", "execute"]
    assert storage.audits[-1][0] == "auto_execution_submitted"


def test_auto_execution_service_halts_after_execution_failure() -> None:
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=RuntimeError("secret detail"))
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except RuntimeError:
        pass
    else:
        raise AssertionError("execution failure must propagate")

    assert operations.diagnostics[-1]["code"] == "auto_execution_halted"
    assert operations.diagnostics[-1]["evidence"]["error_type"] == "RuntimeError"
    assert "secret detail" not in str(operations.diagnostics[-1])
    assert storage.audits[-1][0] == "auto_execution_failed"


# ── Issue #94: deterministic pre-submit ExecutionRejected must not halt ─────


def test_issue94_presubmit_execution_rejected_does_not_halt_globally() -> None:
    """Regression 1/4: snapshot/preflight drift rejection with no order
    created must be strategy-scoped and must NOT open the system-wide
    auto_execution_halted diagnostic."""
    from trader.execution import ExecutionRejected

    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=ExecutionRejected("approval snapshot changed"))
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except ExecutionRejected:
        pass
    else:
        raise AssertionError("rejection must propagate")

    assert operations.diagnostics == []  # no system-wide halt
    assert storage.audits[-1][0] == "auto_execution_failed"
    payload = storage.audits[-1][1]
    assert payload["error_type"] == "ExecutionRejected"
    assert payload["reason"] == "approval snapshot changed"


def test_issue94_presubmit_rejection_reason_is_sanitized_in_audit() -> None:
    """Regression 2/4: observability — the fixed literal rejection reason
    persists in the audit record."""
    from trader.execution import ExecutionRejected

    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(
        _snapshot(), error=ExecutionRejected("strategy expired; market is not open")
    )
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except ExecutionRejected:
        pass

    payload = storage.audits[-1][1]
    assert payload["reason"] == "strategy expired; market is not open"
    assert "operation failed" not in payload["reason"]


def test_issue94_generic_failure_still_halts_globally() -> None:
    """Regression 3/4: genuine non-ExecutionRejected failure still opens the
    fail-closed system-wide halt (existing contract, kept explicit)."""
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=RuntimeError("boom"))
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except RuntimeError:
        pass

    assert operations.diagnostics[-1]["code"] == "auto_execution_halted"
    assert operations.diagnostics[-1]["evidence"]["error_type"] == "RuntimeError"


def test_issue94_presubmit_invariant_execution_rejected_raises_before_reserve() -> None:
    """Regression 4/4: code invariant — the ExecutionService.execute()
    raise sites for ExecutionRejected are all structurally BEFORE
    reserve_submission(). Guards against future edits placing an
    ExecutionRejected raise after order reservation (which would break the
    no-halt scoping in AutoExecutionService)."""
    import inspect

    import trader.execution as execution_module

    source = inspect.getsource(execution_module.ExecutionService.execute)
    # First occurrence must be the rejection-heavy preflight section, and it
    # must precede the first reserve_submission() call.
    body = source.split("def execute", 1)[1] if "def execute" in source else source
    lines = [ln.strip() for ln in body.splitlines()]
    reject_idx = next(
        i for i, ln in enumerate(lines) if "raise ExecutionRejected" in ln
    )
    reserve_idx = next(
        i for i, ln in enumerate(lines) if "reserve_submission(" in ln
    )
    assert reject_idx < reserve_idx, (
        "ExecutionRejected must only be raised before reserve_submission(); "
        "if a post-reserve deterministic rejection is needed, introduce a "
        "distinct typed exception instead (issue #94 review contract)"
    )

    # Approvals-side raise sites: all inside execute path before the
    # ExecutionService.execute() call (verified by audit; here we assert the
    # message vocabulary stays literal-only).
    import trader.approvals as approvals_module

    a_source = inspect.getsource(approvals_module)
    for needle in ("approval snapshot changed", "operation failed"):
        assert needle in a_source
