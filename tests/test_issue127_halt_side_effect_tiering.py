"""Issue #127: side-effect tiered Account Trust Gate (P0 + P1).

P0 — execution side-effect classification:
  * PreSubmissionFailure        — proven pre-POST, candidate-scoped, NO halt
  * RemoteSubmissionUnknown     — POST attempted, no trusted result, halt
  * RemoteConfirmedLocalFailure — remote confirmed, local write failed, halt
  * ExecutionRejected           — unchanged #94 pre-submit, NO halt

P1 — bounded-reconciliation auto-unhalt of the system-scope gate.
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from trader.approvals import ApprovalService
from trader.auto_execution import AutoExecutionService, evaluate_auto_policy
from trader.config import AppConfig, AutoTradingConfig, CompetitionConfig, RiskConfig
from trader.diagnostics import DiagnosticService
from trader.execution import (
    ExecutionRejected,
    ExecutionService,
    PreSubmissionFailure,
    RemoteConfirmedLocalFailure,
    RemoteSubmissionUnknown,
)
from trader.models import ExecutionMode, OrderDraft, Outcome
from trader.operations_models import DiagnosticSeverity
from trader.operations_storage import OperationsStorage
from trader.storage import Storage

NOW = datetime(2026, 8, 30, 12, tzinfo=UTC)


# ── shared fakes (mirrors tests/test_auto_execution.py) ─────────────────────


class FakeStorage:
    def __init__(self):
        self.daily = Decimal("0")
        self.unresolved = Decimal("0")
        self.orders = 0
        self.originated: list[dict] = []
        self.audits: list[tuple[str, dict, datetime]] = []
        self.conn = SimpleNamespace(execute=self._execute)

    def _execute(self, sql, params=()):
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    def risk_totals(self, _day):
        return self.daily, self.unresolved

    def auto_order_count(self, _day):
        return self.orders

    def record_audit(self, event_type, payload, now):
        self.audits.append((event_type, dict(payload), now))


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

    def prepare_snapshot(self, workflow_id, strategy_id, now, *, preflight_at=None):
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
        trading={"mode": ExecutionMode.AUTO, "strategy_mode": "conservative"},
        auto_trading=policy,
        competitions=CompetitionConfig(codes=("mex",)),
    )


def _snapshot(*, max_loss: str = "7"):
    from trader.approvals import ApprovalSnapshot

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
        preflight_at=NOW,
        funder_address="0xfunder",
        signature_type=1,
        execution_mode="auto",
    )


# ── P0 upper layer: AutoExecutionService consumes semantics ────────────────


@pytest.mark.parametrize(
    "exc,expect_halt",
    [
        (PreSubmissionFailure("pre-submission failure"), False),
        (RemoteSubmissionUnknown("outcome unknown"), True),
        (RemoteConfirmedLocalFailure("local ledger failed"), True),
        (RuntimeError("unclassified"), True),
    ],
)
@pytest.mark.v3_characterization
def test_i127_tiered_failures_gate_only_on_remote_side_effect(exc, expect_halt):
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=exc)
    service = AutoExecutionService(_config(), storage, operations, approval)

    with pytest.raises(type(exc)):
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)

    if expect_halt:
        assert operations.diagnostics[-1]["code"] == "auto_execution_halted"
        assert operations.diagnostics[-1]["scope_type"] == "system"
    else:
        assert operations.diagnostics == []  # no global halt
    assert storage.audits[-1][0] == "auto_execution_failed"


def test_i127_presubmission_failure_keeps_unrelated_candidates_eligible():
    """P0 acceptance 7: after a proven pre-POST failure, an unrelated
    candidate is not blocked (no system halt was opened)."""
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=PreSubmissionFailure("x"))
    service = AutoExecutionService(_config(), storage, operations, approval)

    with pytest.raises(PreSubmissionFailure):
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)

    assert operations.diagnostics == []
    # The policy re-evaluation for the next (unrelated) candidate has no
    # open halt diagnostic and is not HALTED.
    from trader.approvals import ApprovalSnapshot  # noqa: F401

    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(halted=False), NOW
    )
    assert decision.status.value != "halted"


def test_i127_remote_unknown_failure_halts_unrelated_candidates():
    """P0 acceptance 8: after a POST-boundary failure the gate is open, so
    unrelated candidates evaluate to HALTED."""
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(
        _snapshot(), error=RemoteSubmissionUnknown("timeout")
    )
    service = AutoExecutionService(_config(), storage, operations, approval)

    with pytest.raises(RemoteSubmissionUnknown):
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)

    assert operations.diagnostics[-1]["code"] == "auto_execution_halted"
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(halted=True), NOW
    )
    from trader.auto_execution import AutoDecisionStatus

    assert decision.status is AutoDecisionStatus.HALTED


def test_i127_halt_evidence_carries_failure_class_not_secret_detail():
    storage = FakeStorage()
    operations = FakeOperations()
    secret = "PRIVATE-KEY-SENTINEL"
    approval = FakeApproval(
        _snapshot(), error=RemoteSubmissionUnknown(f"{secret} leaked")
    )
    service = AutoExecutionService(_config(), storage, operations, approval)

    with pytest.raises(RemoteSubmissionUnknown):
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)

    evidence = operations.diagnostics[-1]["evidence"]
    assert evidence["failure_class"] == "remote_submission_unknown"
    assert secret not in repr(operations.diagnostics[-1])


# ── P0 boundary layer: ExecutionService classifies by phase ────────────────


class BoundaryStrategy:
    id = "s1"
    market_id = "m1"
    event_id = "event-1"
    league = "epl"
    status = "ready"
    valid_until = NOW + timedelta(hours=1)
    rules_verified = True
    mode = "balanced"
    covered_outcomes = (Outcome.HOME,)
    definition_lifecycle = "live"
    current_definition_lifecycle = "live"
    strategy_key = "football_1x2_bounded_loss"
    risk_budget_multiplier = Decimal("1")


class BoundaryStorage:
    def __init__(self):
        self.strategy = BoundaryStrategy()
        self.draft = OrderDraft(
            strategy_id="s1",
            token_id="token-1",
            side="BUY",
            price=Decimal("0.80"),
            size=Decimal("6.25"),
            max_loss=Decimal("5"),
            expires_at=NOW + timedelta(minutes=30),
        )
        self.snapshot_at = NOW
        self.balance = Decimal("10")
        self.allowance = Decimal("10")
        self.daily_remaining = Decimal("5")
        self.open_remaining = Decimal("5")
        self.submitted = set()
        self.unknown_messages: list[str] = []
        self.reserve_error: Exception | None = None
        self.prepared_error: Exception | None = None
        self.submitted_error: Exception | None = None
        self.prepared_calls: list[int] = []
        self.submitted_calls: list[int] = []

    def record_audit(self, kind, payload, created_at):
        pass

    def load_executable_strategy(self, strategy_id):
        return self.strategy, self.draft

    def latest_snapshot_at(self, market_id):
        return self.snapshot_at

    def reserve_submission(self, key, strategy_id, created_at):
        if self.reserve_error is not None:
            raise self.reserve_error
        self.submitted.add(strategy_id)
        return 1

    def reserve_and_prepare_submission(
        self, key, strategy_id, remote_order_id, draft, created_at
    ):
        # mirrors the real atomic Storage surface (issue #127 P0-2):
        # the reserve and the prepared write commit together or not at
        # all — a prepared failure leaves NO durable submission record.
        if self.reserve_error is not None:
            raise self.reserve_error
        if self.prepared_error is not None:
            raise self.prepared_error
        self.submitted.add(strategy_id)
        self.prepared_calls.append(1)
        return 1

    def has_active_submission(self, strategy_id):
        return strategy_id in self.submitted

    def mark_order_prepared(self, local_id, remote_order_id, draft, updated_at):
        if self.prepared_error is not None:
            raise self.prepared_error
        self.prepared_calls.append(local_id)

    def mark_order_submitted(self, local_id, remote, updated_at):
        if self.submitted_error is not None:
            raise self.submitted_error
        self.submitted_calls.append(local_id)

    def mark_order_unknown_remote(self, local_id, remote_order_id, message, updated_at):
        self.unknown_messages.append(message)

    def sync_remote_state(self, *args, **kwargs):
        return {}


class BoundaryGateway:
    """Gateway whose failure point is configurable per phase."""

    def __init__(self):
        self.prepare_error: Exception | None = None
        self.post_error: Exception | None = None
        self.post_count = 0
        self.fee_descriptor = SimpleNamespace(
            rate=Decimal("0"), exponent=0, taker_only=True
        )

    def prepare_gtd(self, draft):
        if self.prepare_error is not None:
            raise self.prepare_error
        return SimpleNamespace(
            order_id="order-123",
            signed_order={"signed": True},
            order_type="GTD",
        )

    def post_prepared_gtd(self, prepared):
        self.post_count += 1
        if self.post_error is not None:
            raise self.post_error
        return SimpleNamespace(
            order_id=prepared.order_id, status="live", raw={"id": prepared.order_id}
        )

    def open_orders(self):
        return []

    def order(self, order_id):
        return {"id": order_id, "status": "ORDER_STATUS_LIVE"}

    def trades(self):
        return []

    def positions(self):
        return []

    def account_state(self):
        return {
            "cash": Decimal("100"),
            "position_value": Decimal("0"),
            "equity": Decimal("100"),
            "open_risk": Decimal("0"),
            "collateral_allowance": Decimal("100"),
            "balance_matches_configured_order": True,
            "positions": [],
        }

    def platform_fee_descriptor(self, token_id):
        return self.fee_descriptor


class BoundaryPublic:
    def check_geoblock(self):
        return SimpleNamespace(blocked=False)

    def refresh_market(self, market_id, *, event_id=None, league=None):
        return SimpleNamespace(
            market_id=market_id,
            closed=False,
            quotes=[
                SimpleNamespace(
                    token_id="token-1",
                    no_token_id=None,
                    best_ask=Decimal("0.80"),
                    no_ask=None,
                    tick_size=Decimal("0.01"),
                    min_order_size=Decimal("0.50"),
                )
            ],
        )


def _boundary_service():
    storage = BoundaryStorage()
    gateway = BoundaryGateway()
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.AUTO),
        risk=SimpleNamespace(
            per_match_fraction=Decimal("0.01"),
            per_match_cap_usd=Decimal("5"),
            daily_fraction=Decimal("0.05"),
            daily_cap_usd=Decimal("25"),
            unresolved_fraction=Decimal("0.10"),
            unresolved_cap_usd=Decimal("50"),
        ),
    )
    service = ExecutionService(config, storage, BoundaryPublic(), gateway)
    return service, storage, gateway


def test_i127_preflight_api_exception_is_presubmission_no_unknown_marked():
    """P0 acceptance 1: prepare/preflight provider exception -> no halt
    semantics (PreSubmissionFailure) and no unknown_remote marking."""
    service, storage, gateway = _boundary_service()
    gateway.prepare_error = RuntimeError("PolyApiException: connect timeout")

    with pytest.raises(PreSubmissionFailure):
        service.execute("s1", approved=False, now=NOW)

    assert gateway.post_count == 0
    assert storage.unknown_messages == []


def test_i127_local_reserve_failure_before_post_is_presubmission():
    """P0 acceptance 2: reserve/prepared persistence failure before POST ->
    PreSubmissionFailure, no account halt semantics."""
    service, storage, gateway = _boundary_service()
    storage.reserve_error = sqlite3.OperationalError("database is locked")

    with pytest.raises(PreSubmissionFailure):
        service.execute("s1", approved=False, now=NOW)

    assert gateway.post_count == 0
    storage.reserve_error = None
    storage.prepared_error = RuntimeError("prepared write failed")
    with pytest.raises(PreSubmissionFailure):
        service.execute("s1", approved=False, now=NOW)
    assert gateway.post_count == 0


def test_i127_post_timeout_is_remote_submission_unknown():
    """P0 acceptance 3 + 9: a POST-boundary timeout (an OSError subclass!)
    is classified by PHASE, not by exception class: RemoteSubmissionUnknown,
    order marked unknown_remote, never downgraded to a retryable class."""
    service, storage, gateway = _boundary_service()
    gateway.post_error = TimeoutError("post timed out")

    with pytest.raises(RemoteSubmissionUnknown):
        service.execute("s1", approved=False, now=NOW)

    assert storage.unknown_messages  # entered the unknown_remote authority
    assert not isinstance(RemoteSubmissionUnknown("x"), PreSubmissionFailure)


def test_i127_post_success_then_submitted_ledger_failure_is_confirmed_local():
    """P0 acceptance 4: POST succeeded but mark_order_submitted failed ->
    RemoteConfirmedLocalFailure (halt tier)."""
    service, storage, gateway = _boundary_service()
    storage.submitted_error = RuntimeError("ledger write failed")

    with pytest.raises(RemoteConfirmedLocalFailure):
        service.execute("s1", approved=False, now=NOW)

    assert gateway.post_count == 1


def test_i127_execution_rejected_stays_presubmit_unhalted():
    """P0 acceptance 6: ExecutionRejected keeps #94 behavior (covered by
    the #94 suite); phase classification never wraps it."""
    service, storage, gateway = _boundary_service()
    storage.reserve_error = ExecutionRejected("unknown remote state")

    with pytest.raises(ExecutionRejected):
        service.execute("s1", approved=False, now=NOW)

    assert gateway.post_count == 0


class _MiniOperations:
    def __init__(self):
        self.invalidated = []
        self.consume_error: Exception | None = None

    def claim_approval(self, workflow_id, strategy_id, fingerprint, phrase, now):
        return 1

    def invalidate_approval(self, approval_id, reason, now):
        self.invalidated.append((approval_id, reason))

    def consume_approval(self, approval_id, order_id=None):
        if self.consume_error is not None:
            raise self.consume_error


def test_i127_approval_finalization_failure_is_confirmed_local():
    """P0 acceptance 5: POST success then approval consume/finalization
    failure -> RemoteConfirmedLocalFailure from the approval boundary."""
    class MiniExecution:
        config = SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.AUTO))
        storage = SimpleNamespace(
            local_order_id_for_remote_order=lambda rid: (_ for _ in ()).throw(
                LookupError("local order missing")
            )
        )
        def execute(self, strategy_id, *, approved, now, preflight_guard=None):
            return SimpleNamespace(order_id="remote-1", status="live")

    operations = _MiniOperations()
    service = ApprovalService(MiniExecution(), operations)
    from trader.approvals import ApprovalSnapshot  # noqa: F401

    shown = SimpleNamespace(fingerprint="fp", preflight_at=NOW)
    service._prepared[("wf-1", "strategy-1")] = shown

    with pytest.raises(RemoteConfirmedLocalFailure):
        service.execute_automatic("wf-1", "strategy-1", "fp", NOW)

    assert operations.invalidated  # approval invalidated, not consumed

    # consume-side variant
    operations2 = _MiniOperations()
    operations2.consume_error = RuntimeError("consume failed")

    class MiniExecution2(MiniExecution):
        storage = SimpleNamespace(
            local_order_id_for_remote_order=lambda rid: 17
        )

    service2 = ApprovalService(MiniExecution2(), operations2)
    service2._prepared[("wf-1", "strategy-1")] = shown

    with pytest.raises(RemoteConfirmedLocalFailure):
        service2.execute_automatic("wf-1", "strategy-1", "fp", NOW)


# ── P1: bounded reconciliation + auto-unhalt ────────────────────────────────


def _seed_live_order(storage: Storage, order_id: int, remote_id: str) -> None:
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (?, ?, 'epl', 'Home v Away',
                      '2026-08-30T12:00:00Z', '90-minute rules', 1, 0, '{}')
            """,
            (f"market-{order_id}", f"event-{order_id}"),
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES (?, ?, 'T24', '2026-08-30T10:00:00Z', '{}')
            """,
            (f"research-{order_id}", f"market-{order_id}"),
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, status, valid_until,
                payload_json
            ) VALUES (?, ?, ?, 'balanced', 'candidate',
                      '2026-08-31T10:00:00Z', '{"estimated_max_loss":"2.00"}')
            """,
            (
                f"strategy-{order_id}",
                f"research-{order_id}",
                f"market-{order_id}",
            ),
        )
        conn.execute(
            """
            INSERT INTO orders(
                id, idempotency_key, strategy_id, remote_order_id, status,
                created_at, updated_at, payload_json
            ) VALUES (?, ?, ?, ?, 'unknown_remote',
                      '2026-08-30T11:00:00Z', '2026-08-30T11:00:00Z', '{}')
            """,
            (
                order_id,
                f"key-{order_id}",
                f"strategy-{order_id}",
                remote_id,
            ),
        )


@pytest.fixture
def live_storage(tmp_path: Path) -> Storage:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


def _open_halt(
    operations: OperationsStorage,
    *,
    workflow: str = "wf-1",
    auto_reconcilable: bool = True,
) -> None:
    evidence = {
        "workflow_id": workflow,
        "error_type": "RemoteSubmissionUnknown",
    }
    if auto_reconcilable:
        # the durable marker AutoExecutionService writes for the #127
        # auto-reconcilable failure classes (review P1-1)
        evidence["auto_reconcilable"] = True
    operations.upsert_diagnostic(
        code="auto_execution_halted",
        severity=DiagnosticSeverity.CRITICAL,
        scope_type="system",
        scope_id="auto-trading",
        approval_required=True,
        evidence=evidence,
        recommendation="Inspect the unknown order state.",
        now=NOW,
    )


class SyncGateway:
    """Gateway for sync-level reconciliation tests."""

    def __init__(self, orders: dict[str, dict[str, Any]]):
        self.orders = orders
        self.open_error: Exception | None = None

    def open_orders(self):
        if self.open_error is not None:
            raise self.open_error
        return []

    def order(self, order_id):
        entry = self.orders.get(order_id)
        if entry is None:
            raise LookupError(f"order {order_id} unavailable")
        return entry

    def trades(self):
        return []

    def positions(self):
        return []

    def account_state(self):
        return {
            "cash": Decimal("100"),
            "position_value": Decimal("0"),
            "equity": Decimal("100"),
            "open_risk": Decimal("0"),
            "collateral_allowance": Decimal("100"),
            "balance_matches_configured_order": True,
            "positions": [],
        }


def _sync_service(storage: Storage, gateway: SyncGateway) -> ExecutionService:
    config = SimpleNamespace(
        trading=SimpleNamespace(mode=ExecutionMode.AUTO),
        risk=SimpleNamespace(),
    )
    return ExecutionService(config, storage, SimpleNamespace(), gateway)


def _halt_open(storage: Storage) -> bool:
    row = storage.conn.execute(
        """
        SELECT 1 FROM diagnostics
        WHERE code = 'auto_execution_halted' AND status = 'open'
        """
    ).fetchone()
    return row is not None


def test_i127_p1_unknown_order_proven_not_live_then_auto_unhalt(live_storage):
    """P1 acceptance 1: reconcile classifies the unknown order against
    authoritative remote state, repairs local ledger, resolves the order
    diagnostic AND the system halt with durable evidence."""
    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    diagnostics.mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="detail timeout", now=NOW
    )
    _open_halt(operations)
    assert _halt_open(live_storage)

    gateway = SyncGateway({"remote-1": {"id": "remote-1", "status": "ORDER_STATUS_CANCELLED"}})
    service = _sync_service(live_storage, gateway)

    summary = service.sync(NOW + timedelta(minutes=5))

    assert summary.incomplete_orders == 0
    assert not _halt_open(live_storage)
    audit_kinds = [row[0] for row in live_storage.conn.execute(
        "SELECT DISTINCT kind FROM audit_events"
    ).fetchall()]
    assert not audit_kinds or "auto_execution_halt_auto_resolved" in audit_kinds
    # durable resolution evidence: the resolved diagnostic_event carries
    # the auto-unhalt proof (diagnostics row itself only flips status)
    event = live_storage.conn.execute(
        """
        SELECT de.evidence_json FROM diagnostic_events de
        JOIN diagnostics d ON d.id = de.diagnostic_id
        WHERE d.code = 'auto_execution_halted' AND de.event_type = 'resolved'
        ORDER BY de.id DESC LIMIT 1
        """
    ).fetchone()
    assert event is not None
    assert json.loads(event["evidence_json"])["auto_unhalt"] is True


def test_i127_p1_unknown_order_confirmed_live_fills_ingested_before_unhalt(
    live_storage,
):
    """P1 acceptance 2: reconcile confirms the order was submitted/live;
    local ledger updated from authoritative state; halt released only
    after the local book matches remote (no unknown obligations left)."""
    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    diagnostics.mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="detail timeout", now=NOW
    )
    _open_halt(operations)

    gateway = SyncGateway({"remote-1": {"id": "remote-1", "status": "ORDER_STATUS_LIVE"}})
    service = _sync_service(live_storage, gateway)

    service.sync(NOW + timedelta(minutes=5))

    order = live_storage.conn.execute(
        "SELECT status FROM orders WHERE id = 1"
    ).fetchone()
    assert order["status"] == "live"
    assert not _halt_open(live_storage)


def test_i127_p1_partial_repair_keeps_halt_open(live_storage):
    """P1 acceptance 3: two unknown obligations, only one reconciled ->
    aggregate obligation > 0 -> halt stays open."""
    _seed_live_order(live_storage, 1, "remote-1")
    _seed_live_order(live_storage, 2, "remote-2")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    diagnostics.mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="timeout", now=NOW
    )
    diagnostics.mark_remote_unknown(
        local_order_id=2, remote_order_id="remote-2", error="timeout", now=NOW
    )
    _open_halt(operations)

    # Only remote-1 is classifiable; remote-2 lookup still fails.
    gateway = SyncGateway({"remote-1": {"id": "remote-1", "status": "ORDER_STATUS_CANCELLED"}})
    service = _sync_service(live_storage, gateway)

    summary = service.sync(NOW + timedelta(minutes=5))

    assert summary.incomplete_orders == 1
    assert _halt_open(live_storage)


def test_i127_p1_remote_api_unavailable_fails_closed(live_storage):
    """P1 acceptance 4: remote/account API unavailable during the
    reconciliation pass -> fail closed, halt stays open."""
    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    diagnostics.mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="timeout", now=NOW
    )
    _open_halt(operations)

    gateway = SyncGateway({"remote-1": {"id": "remote-1", "status": "ORDER_STATUS_LIVE"}})
    gateway.open_error = RuntimeError("api unavailable")
    service = _sync_service(live_storage, gateway)

    with pytest.raises(RuntimeError, match="api unavailable"):
        service.sync(NOW + timedelta(minutes=5))

    assert _halt_open(live_storage)


def test_i127_p1_auto_unhalt_writes_durable_evidence(live_storage):
    """P1 acceptance 5: auto-unhalt resolves via the diagnostic event log
    and a dedicated audit record — never a silent delete."""
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    _open_halt(operations)

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=5))

    assert report["resolved"] is True
    assert not _halt_open(live_storage)
    events = live_storage.conn.execute(
        """
        SELECT event_type FROM diagnostic_events de
        JOIN diagnostics d ON d.id = de.diagnostic_id
        WHERE d.code = 'auto_execution_halted'
        """
    ).fetchall()
    assert any(row["event_type"] == "resolved" for row in events)
    audits = [
        row[0]
        for row in live_storage.conn.execute(
            "SELECT kind FROM audit_events WHERE kind = "
            "'auto_execution_halt_auto_resolved'"
        ).fetchall()
    ]
    assert audits == ["auto_execution_halt_auto_resolved"]


def test_i127_p1_try_auto_unhalt_skips_when_obligations_remain(live_storage):
    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    diagnostics.mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="timeout", now=NOW
    )
    _open_halt(operations)

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=5))

    assert report["resolved"] is False
    assert report["halt_open"] is True
    assert report["unknown_remote_orders"] == 1
    assert _halt_open(live_storage)


# ── R1 review P0-1: ApprovalService.claim_approval classification gap ──────


def test_i127_p0_claim_failure_is_presubmission_at_approval_boundary():
    """claim_approval happens strictly before ExecutionService.execute /
    post_prepared_gtd — a DB/network failure there is PROVEN pre-submit.
    The boundary owner must classify it PreSubmissionFailure so it can
    never fall into the generic halt branch."""
    import trader.approvals as approvals_module

    class ClaimFailOperations(_MiniOperations):
        def claim_approval(self, workflow_id, strategy_id, fingerprint, phrase, now):
            raise sqlite3.OperationalError("database is locked")

    class NoExecuteMini:
        config = SimpleNamespace(trading=SimpleNamespace(mode=ExecutionMode.AUTO))

        def execute(self, strategy_id, *, approved, now, preflight_guard=None):
            raise AssertionError("execute must never run after a claim failure")

    operations = ClaimFailOperations()
    service = ApprovalService(NoExecuteMini(), operations)
    shown = SimpleNamespace(fingerprint="fp", preflight_at=NOW)
    service._prepared[("wf-1", "strategy-1")] = shown

    with pytest.raises(PreSubmissionFailure) as caught:
        service.execute_automatic("wf-1", "strategy-1", "fp", NOW)

    # safe cause chain preserved
    assert isinstance(caught.value.__cause__, sqlite3.OperationalError)
    # claim-phase ExecutionRejected keeps the #94 semantics (re-raised as-is)
    class ClaimRejectOperations(ClaimFailOperations):
        def claim_approval(self, workflow_id, strategy_id, fingerprint, phrase, now):
            raise ExecutionRejected("approval state invalid")

    service2 = ApprovalService(NoExecuteMini(), ClaimRejectOperations())
    service2._prepared[("wf-1", "strategy-1")] = shown
    with pytest.raises(ExecutionRejected):
        service2.execute_automatic("wf-1", "strategy-1", "fp", NOW)
    assert approvals_module.PreSubmissionFailure is PreSubmissionFailure


def test_i127_p0_claim_failure_does_not_open_system_halt():
    """Upper-layer regression: the classified claim failure reaches
    AutoExecutionService as PreSubmissionFailure — no system halt opens
    and an unrelated candidate still enters the policy (not HALTED)."""
    from trader.auto_execution import AutoDecisionStatus

    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(
        _snapshot(), error=PreSubmissionFailure("approval claim failed")
    )
    service = AutoExecutionService(_config(), storage, operations, approval)

    with pytest.raises(PreSubmissionFailure):
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)

    assert operations.diagnostics == []  # no system auto_execution_halted
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(halted=False), NOW
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE


# ── R1 review P0-2: reserve/prepared atomicity + retry-safe residue ────────


def test_i127_p0_prepared_failure_leaves_no_residue_retry_posts_once():
    """Boundary regression: a prepared-persistence failure after a
    successful reserve is PreSubmissionFailure (no POST), the retry is
    not blocked by durable residue, and the remote POST happens exactly
    once across both attempts."""
    service, storage, gateway = _boundary_service()
    storage.prepared_error = RuntimeError("prepared persistence failed")

    with pytest.raises(PreSubmissionFailure):
        service.execute("s1", approved=False, now=NOW)
    assert gateway.post_count == 0

    # retry: the failure left no durable pending_submit residue
    # (atomic transaction), so the candidate is not "already submitted"
    storage.prepared_error = None
    remote = service.execute("s1", approved=False, now=NOW)

    assert gateway.post_count == 1  # remote POST at most once
    assert remote.order_id == "order-123"
    assert storage.prepared_calls == [1]


def test_i127_p0_real_storage_reserve_prepare_is_atomic(live_storage, monkeypatch):
    """REAL Storage regression (review P0-2): the prepared write failing
    after the reserve INSERT rolled back leaves ZERO durable residue —
    no pending_submit row, has_active_submission() stays false, the SAME
    idempotency key can be re-reserved by the next legitimate retry."""
    import trader.storage as storage_module

    calls = {"n": 0}
    original = storage_module._prepared_order_payload

    def flaky_prepared_payload(remote_order_id, draft):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("prepared persistence write failed")
        return original(remote_order_id, draft)

    monkeypatch.setattr(
        storage_module, "_prepared_order_payload", flaky_prepared_payload
    )

    # seed the FK chain for strategy-7 (reuse the P1 seeder.s market / research / strategy rows), then drop its own order row so the
    # unknown_remote seed cannot pollute the has_active_submission assert
    _seed_live_order(live_storage, 7, "remote-7")
    with live_storage.transaction() as conn:
        conn.execute("DELETE FROM orders WHERE id = 7")

    draft = OrderDraft(
        strategy_id="strategy-7",
        token_id="token-1",
        side="BUY",
        price=Decimal("0.80"),
        size=Decimal("6.25"),
        max_loss=Decimal("5"),
        expires_at=NOW + timedelta(minutes=30),
    )

    with pytest.raises(RuntimeError, match="prepared persistence"):
        live_storage.reserve_and_prepare_submission(
            "key-atomic", "strategy-7", "remote-x", draft, NOW.isoformat()
        )

    residue = live_storage.conn.execute(
        "SELECT COUNT(*) FROM orders "
        "WHERE strategy_id = 'strategy-7' "
        "AND idempotency_key = 'key-atomic'"
    ).fetchone()[0]
    assert residue == 0  # no half-reserved durable row
    assert not live_storage.has_active_submission("strategy-7")

    # the next legitimate retry re-reserves the SAME idempotency key
    local_id = live_storage.reserve_and_prepare_submission(
        "key-atomic", "strategy-7", "remote-x", draft, NOW.isoformat()
    )
    row = live_storage.conn.execute(
        "SELECT status, remote_order_id, payload_json FROM orders WHERE id = ?",
        (local_id,),
    ).fetchone()
    assert row["status"] == "pending_submit"
    assert row["remote_order_id"] == "remote-x"
    assert json.loads(row["payload_json"])["prepared_order_id"] == "remote-x"
    assert live_storage.conn.execute(
        "SELECT COUNT(*) FROM orders "
        "WHERE idempotency_key = 'key-atomic'"
    ).fetchone()[0] == 1  # exactly one durable row across both attempts


# ── R1 review P1-1: generic halt must stay manual fail-closed ──────────────


def test_i127_p1_generic_halt_never_auto_resolves_on_clean_sync(live_storage):
    """A halt opened by the generic fail-closed branch (no
    auto_reconcilable marker — e.g. RuntimeError("unclassified")) must
    survive a perfectly clean bounded reconciliation pass: only the
    #127 auto-reconcilable failure classes may auto-unhalt."""
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    _open_halt(operations, auto_reconcilable=False)  # generic/unclassified
    assert _halt_open(live_storage)

    gateway = SyncGateway({})  # clean sync: nothing to reconcile
    service = _sync_service(live_storage, gateway)

    summary = service.sync(NOW + timedelta(minutes=5))

    assert summary.incomplete_orders == 0
    assert summary.attribution_errors == 0
    assert _halt_open(live_storage)  # still manual fail-closed

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=10))
    assert report["resolved"] is False
    assert report["halt_open"] is True
    assert report["auto_reconcilable"] is False
    assert _halt_open(live_storage)
    resolved_audits = live_storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events "
        "WHERE kind = 'auto_execution_halt_auto_resolved'"
    ).fetchone()[0]
    assert resolved_audits == 0


def test_i127_p1_tiered_halt_marker_resolves_clean_sync(live_storage):
    """Counterpart: the same clean sync DOES resolve a halt carrying the
    durable auto_reconcilable marker (the #127 failure classes)."""
    operations = OperationsStorage(live_storage)
    _open_halt(operations, auto_reconcilable=True)
    assert _halt_open(live_storage)

    service = _sync_service(live_storage, SyncGateway({}))
    service.sync(NOW + timedelta(minutes=5))

    assert not _halt_open(live_storage)


# ── R1 review P1-2: durable unknown residue is the safety authority ────────


def test_i127_p1_unknown_residue_blocks_policy_without_system_halt(
    live_storage,
):
    """Crash window regression: mark_remote_unknown made the unknown
    obligation durable, but the process died BEFORE the AutoExecutionService
    system-halt upsert ran. The residue itself must fail-close the policy:
    no unrelated candidate can be ELIGIBLE regardless of the system
    diagnostic write ordering."""
    from trader.auto_execution import AutoDecisionStatus

    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    DiagnosticService(operations).mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="timeout", now=NOW
    )

    # crash BEFORE the system-halt upsert: no auto_execution_halted row
    assert not _halt_open(live_storage)

    decision = evaluate_auto_policy(
        _config(), _snapshot(), live_storage, operations, NOW
    )

    assert decision.status is AutoDecisionStatus.HALTED
    assert decision.reasons == (
        "automatic trading is halted by an open diagnostic",
    )


def test_i127_p1_open_order_unknown_diagnostic_blocks_policy(live_storage):
    """Same fail-closed authority via the open order-scope
    remote_order_detail_unavailable diagnostic alone."""
    from trader.auto_execution import AutoDecisionStatus

    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    DiagnosticService(operations).mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="timeout", now=NOW
    )
    # reconcile the order status away from unknown_remote but leave the
    # open remote-detail diagnostic: the diagnostic residue still blocks
    live_storage.conn.execute(
        "UPDATE orders SET status = 'live' WHERE id = 1"
    )

    decision = evaluate_auto_policy(
        _config(), _snapshot(), live_storage, operations, NOW
    )
    assert decision.status is AutoDecisionStatus.HALTED


def test_i127_p1_clean_book_keeps_policy_eligible(live_storage):
    """No residue, no halt -> the residue checks do not over-block."""
    from trader.auto_execution import AutoDecisionStatus

    operations = OperationsStorage(live_storage)
    decision = evaluate_auto_policy(
        _config(), _snapshot(), live_storage, operations, NOW
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE


def test_i127_p1_auto_unhalt_recheck_is_transactional_marker_and_aggregate(
    live_storage,
):
    """The in-transaction authority: a marker halt with a live unknown
    obligation cannot resolve (aggregate > 0 re-checked inside the
    resolve transaction); once reconciliation clears the obligation the
    same durable authority resolves the halt."""
    _seed_live_order(live_storage, 1, "remote-1")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    diagnostics.mark_remote_unknown(
        local_order_id=1, remote_order_id="remote-1", error="timeout", now=NOW
    )
    _open_halt(operations, auto_reconcilable=True)

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=5))
    assert report["resolved"] is False
    assert report["halt_open"] is True
    assert report["aggregate_obligations"] == 2  # order + open diagnostic

    # reconciliation proves the order cancelled and repairs local state
    with live_storage.transaction() as conn:
        conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = 1")
        conn.execute(
            "UPDATE diagnostics SET status = 'resolved' "
            "WHERE code = 'remote_order_detail_unavailable'"
        )

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=10))
    assert report["resolved"] is True
    assert not _halt_open(live_storage)


# ── R2 review P1-3: pending_submit residue is an account-trust obligation ──


def test_i127_p1_pending_submit_residue_blocks_policy_without_system_halt(
    live_storage,
):
    """Crash-window regression (R2 P1-3): reserve_and_prepare_submission
    committed a live pending_submit row with a known prepared remote order
    id; post_prepared_gtd confirmed the remote side effect; the local
    mark_order_submitted write failed (or the process crashed before the
    halt upsert). The durable pending_submit row ALONE must fail-close the
    policy — no system halt row required."""
    from trader.auto_execution import AutoDecisionStatus

    _seed_live_order(live_storage, 9, "remote-9")
    with live_storage.transaction() as conn:
        # the durable residue of the crash: still pending_submit, remote
        # order id already bound, NO unknown_remote, NO system halt
        conn.execute("UPDATE orders SET status = 'pending_submit' WHERE id = 9")
    assert not _halt_open(live_storage)

    operations = OperationsStorage(live_storage)
    decision = evaluate_auto_policy(
        _config(), _snapshot(), live_storage, operations, NOW
    )
    assert decision.status is AutoDecisionStatus.HALTED
    assert decision.reasons == (
        "automatic trading is halted by an open diagnostic",
    )


def test_i127_p1_pending_submit_blocks_auto_unhalt_until_authoritative(
    live_storage,
):
    """The same residue is an aggregate obligation: a marker halt cannot
    auto-unhalt while the pending_submit order is unproven; only once
    sync/reconcile moves it to an authoritative terminal/live state does
    the gate release."""
    _seed_live_order(live_storage, 9, "remote-9")
    with live_storage.transaction() as conn:
        conn.execute("UPDATE orders SET status = 'pending_submit' WHERE id = 9")
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    _open_halt(operations, auto_reconcilable=True)

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=5))
    assert report["resolved"] is False
    assert report["halt_open"] is True
    assert report["pending_submit_orders"] == 1
    assert report["aggregate_obligations"] >= 1
    assert _halt_open(live_storage)

    # sync/reconcile writes the authoritative terminal state for the order
    with live_storage.transaction() as conn:
        conn.execute("UPDATE orders SET status = 'submitted' WHERE id = 9")

    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=10))
    assert report["resolved"] is True
    assert not _halt_open(live_storage)


def test_i127_p1_paper_pending_submit_is_not_account_trust_residue(
    live_storage,
):
    """Paper orders have no remote side effect: a paper pending_submit row
    never gates the account (fail-closed scope is non-paper only)."""
    from trader.auto_execution import AutoDecisionStatus

    _seed_live_order(live_storage, 9, "paper-x")
    with live_storage.transaction() as conn:
        conn.execute("UPDATE orders SET status = 'pending_submit' WHERE id = 9")

    operations = OperationsStorage(live_storage)
    decision = evaluate_auto_policy(
        _config(), _snapshot(), live_storage, operations, NOW
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE
    obligations = DiagnosticService(
        operations
    ).account_unknown_obligations()
    assert obligations["pending_submit_orders"] == 0


# ── R2 review P1-4: auto_reconcilable is a monotonic fail-closed latch ─────


def test_i127_p1_generic_halt_not_upgraded_by_repeated_tiered_halt(
    live_storage,
):
    """Dual-lane regression (R2 P1-4): candidate A's generic failure opened
    the system halt WITHOUT the auto_reconcilable marker; candidate B's
    in-flight RemoteSubmissionUnknown repeated-upserts the same open halt
    row carrying auto_reconcilable=true. The marker merge must stay
    conservative: the OPEN incident is downgraded to non-auto-reconcilable
    and a fully clean reconciliation still cannot auto-unhalt it."""
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    _open_halt(operations, auto_reconcilable=False)  # generic/manual

    # candidate B's tiered occurrence — the exact upsert shape
    # AutoExecutionService performs for RemoteSubmissionUnknown
    operations.upsert_diagnostic(
        code="auto_execution_halted",
        severity=DiagnosticSeverity.CRITICAL,
        scope_type="system",
        scope_id="auto-trading",
        approval_required=True,
        evidence={
            "workflow_id": "wf-b",
            "strategy_id": "strategy-b",
            "error_type": "RemoteSubmissionUnknown",
            "failure_class": "remote_submission_unknown",
            "auto_reconcilable": True,
        },
        recommendation="Inspect the unknown order state.",
        now=NOW,
    )

    evidence = json.loads(
        live_storage.conn.execute(
            "SELECT evidence_json FROM diagnostics "
            "WHERE code = 'auto_execution_halted' AND status = 'open'"
        ).fetchone()[0]
    )
    assert evidence["auto_reconcilable"] is not True

    # obligations fully clean — the halt STILL must not auto-resolve
    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=5))
    assert report["resolved"] is False
    assert report["halt_open"] is True
    assert report["auto_reconcilable"] is False
    assert _halt_open(live_storage)


def test_i127_p1_latch_resets_only_after_manual_resolve(live_storage):
    """The latch is per-incident: once a human resolves the mixed
    incident, the NEXT genuinely new tiered occurrence may open a fresh
    auto-reconcilable halt (bounded recovery is not permanently dead)."""
    operations = OperationsStorage(live_storage)
    diagnostics = DiagnosticService(operations)
    _open_halt(operations, auto_reconcilable=False)
    # repeated tiered occurrence is downgraded
    operations.upsert_diagnostic(
        code="auto_execution_halted",
        severity=DiagnosticSeverity.CRITICAL,
        scope_type="system",
        scope_id="auto-trading",
        approval_required=True,
        evidence={"workflow_id": "wf-b", "auto_reconcilable": True},
        recommendation="Inspect the unknown order state.",
        now=NOW,
    )
    row = live_storage.conn.execute(
        "SELECT id, evidence_json FROM diagnostics "
        "WHERE code = 'auto_execution_halted' AND status = 'open'"
    ).fetchone()
    assert json.loads(row["evidence_json"])["auto_reconcilable"] is False

    # a human resolves the mixed incident
    operations.resolve_diagnostic(
        int(row["id"]), evidence={"manual_resolve": True}, now=NOW
    )

    # a NEW tiered incident opens fresh — marker allowed again
    operations.upsert_diagnostic(
        code="auto_execution_halted",
        severity=DiagnosticSeverity.CRITICAL,
        scope_type="system",
        scope_id="auto-trading",
        approval_required=True,
        evidence={
            "workflow_id": "wf-c",
            "error_type": "RemoteSubmissionUnknown",
            "auto_reconcilable": True,
        },
        recommendation="Inspect the unknown order state.",
        now=NOW + timedelta(minutes=5),
    )
    evidence = json.loads(
        live_storage.conn.execute(
            "SELECT evidence_json FROM diagnostics "
            "WHERE code = 'auto_execution_halted' AND status = 'open'"
        ).fetchone()[0]
    )
    assert evidence["auto_reconcilable"] is True
    report = diagnostics.try_auto_unhalt(now=NOW + timedelta(minutes=10))
    assert report["resolved"] is True
