from datetime import datetime

import pytest

from trader.operations_models import (
    AutomationDirective,
    AutomationKind,
    WorkflowStage,
    WorkflowStatus,
)
from trader.storage import Storage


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
    assert storage.scalar("SELECT MAX(version) FROM schema_migrations") == 2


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
