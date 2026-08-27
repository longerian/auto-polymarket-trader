from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trader.operations_models import (
    AutomationDirective,
    AutomationKind,
    DiagnosticSeverity,
    DiagnosticStatus,
    WorkflowSource,
    WorkflowStage,
    WorkflowStatus,
)
from trader.operations_storage import OperationsStorage
from trader.storage import Storage

NOW = datetime(2026, 7, 16, 8, 30, tzinfo=UTC)


@pytest.fixture
def storage(tmp_path):
    value = Storage.open(tmp_path / "trader.db")
    value.initialize()
    try:
        yield value
    finally:
        value.close()


def test_operations_schema_migration_is_additive_and_idempotent(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    storage.initialize()
    tables = {
        row[0]
        for row in storage.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert {
        "workflow_runs",
        "workflow_stage_attempts",
        "automation_runs",
        "diagnostics",
        "diagnostic_events",
        "execution_approvals",
    } <= tables
    assert storage.scalar("SELECT MAX(version) FROM schema_migrations") == 5


def test_workflow_stage_values_are_stable():
    assert WorkflowStage.AWAITING_T2_RESEARCH.value == "awaiting_t2_research"
    assert WorkflowStage.AWAITING_TRADE_APPROVAL.value == "awaiting_trade_approval"
    assert WorkflowStatus.BLOCKED.value == "blocked"


def test_operations_value_objects_reject_non_utc_timestamps():
    with pytest.raises(ValueError, match="UTC-aware"):
        AutomationDirective(
            kind=AutomationKind.T2,
            workflow_id="wf-1",
            scheduled_for=datetime(2026, 7, 20, 17),
            market_id="market-1",
            prompt="Run the T-2 recheck.",
        )


def test_stage_completion_is_atomic_and_same_fingerprint_is_idempotent(storage):
    ops = OperationsStorage(storage)
    run = ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    first = ops.begin_stage(run.id, WorkflowStage.SYNCING, "sha256:one", NOW)
    ops.complete_stage(first.id, {"synced": True}, WorkflowStage.HEALTH_CHECKED, NOW)
    repeated = ops.begin_stage(run.id, WorkflowStage.SYNCING, "sha256:one", NOW)
    assert repeated.id == first.id
    assert repeated.status == "completed"


def test_failed_stage_increments_consecutive_failures_and_keeps_error(storage):
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    attempt = ops.begin_stage("wf-1", WorkflowStage.SYNCING, "sha256:x", NOW)
    ops.fail_stage(attempt.id, "remote unavailable", NOW)
    run = ops.load_workflow("wf-1")
    assert run.consecutive_failures == 1
    assert run.last_error == "remote unavailable"


def test_stage_transition_rolls_back_when_attempt_is_missing(storage):
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)

    with pytest.raises(LookupError, match="stage attempt 999 does not exist"):
        ops.complete_stage(999, {"synced": True}, WorkflowStage.HEALTH_CHECKED, NOW)

    assert ops.load_workflow("wf-1").stage is WorkflowStage.CREATED


def test_latest_active_workflow_returns_most_recent_nonterminal_run(storage):
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    latest = ops.create_workflow(
        "wf-2", WorkflowSource.AUTOMATION, NOW.replace(minute=31)
    )

    assert ops.latest_active_workflow() == latest


def test_latest_automation_pre_t2_workflow_ignores_interactive_and_t2_runs(storage):
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-interactive", WorkflowSource.INTERACTIVE, NOW)
    selected = ops.create_workflow(
        "wf-base", WorkflowSource.AUTOMATION, NOW.replace(minute=1)
    )
    ops.create_workflow("wf-t2", WorkflowSource.AUTOMATION, NOW.replace(minute=2))
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET stage = 'awaiting_t2_window' WHERE id = 'wf-t2'"
        )

    assert ops.latest_automation_pre_t2_workflow() == selected
    assert (
        ops.latest_automation_pre_t2_workflow(
            updated_after=NOW.replace(minute=2)
        )
        is None
    )


def test_repeated_diagnostic_increments_count_and_resolution_appends_event(storage):
    ops = OperationsStorage(storage)
    first = ops.upsert_diagnostic(
        code="remote_detail_unavailable",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id="17",
        approval_required=True,
        evidence={"price": Decimal("0.70"), "error": "timeout"},
        recommendation="Synchronize again.",
        now=NOW,
    )
    repeated = ops.upsert_diagnostic(
        code="remote_detail_unavailable",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id="17",
        approval_required=True,
        evidence={"error": "still unavailable"},
        recommendation="Synchronize again.",
        now=NOW.replace(minute=31),
    )
    resolved = ops.resolve_diagnostic(
        first.id,
        evidence={"remote_status": "filled"},
        now=NOW.replace(minute=32),
    )

    assert repeated.id == first.id
    assert repeated.occurrence_count == 2
    assert resolved.status is DiagnosticStatus.RESOLVED
    assert (
        storage.scalar(
            "SELECT COUNT(*) FROM diagnostic_events WHERE diagnostic_id = ?",
            (first.id,),
        )
        == 3
    )
    assert (
        storage.scalar(
            "SELECT evidence_json FROM diagnostic_events WHERE diagnostic_id = ? "
            "ORDER BY id LIMIT 1",
            (first.id,),
        )
        == '{"error":"timeout","price":"0.70"}'
    )


def test_record_automation_run_is_unique_for_schedule_identity(storage):
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    directive = AutomationDirective(
        kind=AutomationKind.T2,
        workflow_id="wf-1",
        scheduled_for=NOW,
        market_id="market-1",
        prompt="Run the T-2 recheck.",
    )

    first = ops.record_automation_run(
        "auto-1", directive, scope_key="market-1", status="scheduled"
    )
    repeated = ops.record_automation_run(
        "auto-2", directive, scope_key="market-1", status="scheduled"
    )

    assert repeated == first
    assert storage.scalar("SELECT COUNT(*) FROM automation_runs") == 1


def test_approval_fingerprint_is_unique_and_invalidated_approval_cannot_be_consumed(
    storage,
):
    _insert_strategy(storage)
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)

    first = ops.save_approval(
        "wf-1", "strategy-1", "sha256:approval", "批准当前策略", NOW
    )
    repeated = ops.save_approval(
        "wf-1", "strategy-1", "sha256:approval", "批准当前策略", NOW
    )
    ops.invalidate_approval(first, "market snapshot changed", NOW)

    assert repeated == first
    assert storage.scalar("SELECT COUNT(*) FROM execution_approvals") == 1
    with pytest.raises(ValueError, match="approval is not approved"):
        ops.consume_approval(first)


def test_approved_fingerprint_can_be_consumed_once(storage):
    _insert_strategy(storage)
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    approval_id = ops.save_approval(
        "wf-1",
        "strategy-1",
        "sha256:approval",
        "approve the current strategy",
        NOW,
    )

    ops.consume_approval(approval_id)

    assert (
        storage.scalar(
            "SELECT status FROM execution_approvals WHERE id = ?", (approval_id,)
        )
        == "consumed"
    )
    with pytest.raises(ValueError, match="approval is not approved"):
        ops.consume_approval(approval_id)


@pytest.mark.parametrize("terminal_status", ["invalidated", "consumed"])
def test_terminal_approval_fingerprint_cannot_be_claimed_again(
    storage, terminal_status
):
    _insert_strategy(storage)
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    approval_id = ops.claim_approval(
        "wf-1",
        "strategy-1",
        "sha256:terminal",
        "approve the current strategy",
        NOW,
    )
    if terminal_status == "invalidated":
        ops.invalidate_approval(approval_id, "snapshot changed", NOW)
    else:
        ops.consume_approval(approval_id)

    with pytest.raises(ValueError, match=f"already {terminal_status}"):
        ops.claim_approval(
            "wf-1",
            "strategy-1",
            "sha256:terminal",
            "approve the current strategy",
            NOW,
        )

    assert storage.scalar("SELECT COUNT(*) FROM execution_approvals") == 1


def _insert_strategy(storage):
    storage.conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES ('market-1', 'event-1', 'EPL', 'Match', ?, '90 minutes', 1, 0, '{}')
        """,
        (NOW.isoformat(),),
    )
    storage.conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES ('research-1', 'market-1', 'T2', ?, '{}')
        """,
        (NOW.isoformat(),),
    )
    storage.conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, status, valid_until, payload_json
        ) VALUES (
            'strategy-1', 'research-1', 'market-1', 'conservative', 'ready', ?, '{}'
        )
        """,
        (NOW.isoformat(),),
    )
    storage.conn.commit()


def test_latest_automation_pre_t2_workflow_keeps_owning_t24_checkpoint(storage):
    """Issue #54 R2 (review 4943983201 blocker 1): after a partial batch
    finalize the base workflow sits at `awaiting_t2_window` with
    `pending_action='research_t24'` — the canonical base selector keeps
    owning that durable checkpoint, while a pure T-2-window wait (no
    pending T-24 research) stays invisible to base selection."""
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-checkpoint", WorkflowSource.AUTOMATION, NOW)
    ops.create_workflow(
        "wf-t2-wait", WorkflowSource.AUTOMATION, NOW + timedelta(minutes=5)
    )
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET stage = 'awaiting_t2_window', "
            "pending_action = 'research_t24' "
            "WHERE id = 'wf-checkpoint'"
        )
        conn.execute(
            "UPDATE workflow_runs SET stage = 'awaiting_t2_window', "
            "pending_action = 'wait_t2' WHERE id = 'wf-t2-wait'"
        )

    # The newer awaiting_t2_window row (pure T-2 wait) is skipped; the
    # checkpoint owner is selected even though it is older.
    assert ops.latest_automation_pre_t2_workflow() == ops.load_workflow(
        "wf-checkpoint"
    )
    assert ops.latest_active_workflow().id == "wf-t2-wait"
