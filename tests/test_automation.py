import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from trader.automation import (
    BASE_AUTOMATION_RRULE,
    BASE_AUTOMATION_TIMEZONE,
    BackgroundPolicy,
    build_t2_directive,
    record_automation_result,
    t2_scheduled_for,
)
from trader.operations_models import AutomationKind, WorkflowSource
from trader.operations_storage import OperationsStorage
from trader.storage import Storage

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def operations(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    result = OperationsStorage(storage)
    result.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    try:
        yield result
    finally:
        storage.close()


def test_base_schedule_is_six_hour_beijing_cadence():
    assert BASE_AUTOMATION_RRULE == (
        "RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0"
    )
    assert BASE_AUTOMATION_TIMEZONE == "Asia/Shanghai"


def test_t2_directive_is_exactly_two_hours_before_kickoff():
    kickoff = datetime(2026, 7, 20, 19, 0, tzinfo=UTC)

    directive = build_t2_directive("wf-1", "market-1", kickoff)

    assert directive.kind is AutomationKind.T2
    assert directive.workflow_id == "wf-1"
    assert directive.market_id == "market-1"
    assert directive.scheduled_for == datetime(2026, 7, 20, 17, 0, tzinfo=UTC)


def test_t2_schedule_converts_aware_local_kickoff_to_utc_before_subtraction():
    kickoff = datetime(
        2026, 7, 21, 3, 0, tzinfo=ZoneInfo("Asia/Shanghai")
    )

    assert t2_scheduled_for(kickoff) == datetime(
        2026, 7, 20, 17, 0, tzinfo=UTC
    )


def test_t2_schedule_rejects_naive_kickoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        t2_scheduled_for(datetime(2026, 7, 20, 19, 0))


def test_t2_directive_names_scope_skill_and_read_only_boundary():
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )

    prompt = directive.prompt
    assert "wf-1" in prompt
    assert "market-1" in prompt
    assert "$run-polymarket-daily" in prompt
    assert "background-read-only" in prompt
    assert "remote write" in prompt.lower()
    for action in ("submit", "cancel", "replace", "close", "reprice"):
        assert action in prompt.lower()


@pytest.mark.parametrize(
    "action", ["submit", "cancel", "replace", "close", "reprice"]
)
def test_background_policy_rejects_remote_mutation(action):
    with pytest.raises(PermissionError, match="background remote mutation"):
        BackgroundPolicy().assert_allowed(action)


def test_background_policy_allows_only_declared_read_and_local_write_actions():
    policy = BackgroundPolicy()

    for action in ("remote_read", "local_write", "research", "preflight"):
        assert policy.assert_allowed(action) is None

    with pytest.raises(PermissionError, match="not permitted"):
        policy.assert_allowed("future_unknown_action")


def test_repeated_t2_result_updates_one_scheduled_occurrence(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )

    first = record_automation_result(
        operations,
        run_id="automation-first",
        directive=directive,
        status="completed",
        finding={"result": "ready"},
        now=NOW,
    )
    repeated = record_automation_result(
        operations,
        run_id="automation-retry",
        directive=directive,
        status="completed",
        finding={"result": "ready"},
        now=NOW,
    )

    assert repeated == first
    assert operations.storage.scalar("SELECT COUNT(*) FROM automation_runs") == 1


def test_missing_t2_result_opens_diagnostic_and_completion_resolves_it(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )

    first = record_automation_result(
        operations,
        run_id="automation-missed",
        directive=directive,
        status="missed",
        finding={"error": "scheduled task did not report completion"},
        now=NOW,
    )
    repeated = record_automation_result(
        operations,
        run_id="automation-retry",
        directive=directive,
        status="missed",
        finding={"error": "scheduled task did not report completion"},
        now=NOW,
    )

    assert repeated == first
    diagnostic = operations.conn.execute(
        "SELECT id, status, occurrence_count FROM diagnostics "
        "WHERE code = 't2_recheck_missing'"
    ).fetchone()
    assert diagnostic["status"] == "open"
    assert diagnostic["occurrence_count"] == 2

    completed = record_automation_result(
        operations,
        run_id="automation-completed",
        directive=directive,
        status="completed",
        finding={"result": "ready"},
        now=NOW,
    )

    assert completed == first
    resolved = operations.conn.execute(
        "SELECT status, resolved_at FROM diagnostics WHERE id = ?",
        (diagnostic["id"],),
    ).fetchone()
    assert resolved["status"] == "resolved"
    assert resolved["resolved_at"] is not None
    assert operations.storage.scalar("SELECT COUNT(*) FROM automation_runs") == 1


def test_base_results_are_idempotent_without_t2_diagnostic(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )
    base = type(directive)(
        kind=AutomationKind.BASE,
        workflow_id=directive.workflow_id,
        scheduled_for=directive.scheduled_for,
        market_id=None,
        prompt="Run base automation in background-read-only mode.",
    )

    first = record_automation_result(
        operations,
        run_id="base-first",
        directive=base,
        status="completed",
        finding={"result": "healthy"},
        now=NOW,
    )
    repeated = record_automation_result(
        operations,
        run_id="base-second",
        directive=base,
        status="completed",
        finding={"result": "healthy"},
        now=NOW,
    )

    assert repeated == first
    assert operations.storage.scalar("SELECT COUNT(*) FROM automation_runs") == 1
    assert operations.storage.scalar("SELECT COUNT(*) FROM diagnostics") == 0


def test_t2_diagnostic_is_isolated_to_exact_scheduled_occurrence(operations):
    operations.create_workflow("wf-2", WorkflowSource.AUTOMATION, NOW)
    kickoff = datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    first = build_t2_directive("wf-1", "market-1", kickoff)
    second = build_t2_directive("wf-2", "market-1", kickoff)

    record_automation_result(
        operations,
        run_id="first-occurrence",
        directive=first,
        status="missed",
        finding={"error": "missing"},
        now=NOW,
    )
    record_automation_result(
        operations,
        run_id="second-occurrence",
        directive=second,
        status="missed",
        finding={"error": "missing"},
        now=NOW,
    )
    record_automation_result(
        operations,
        run_id="first-retry",
        directive=first,
        status="completed",
        finding={"result": "ready"},
        now=NOW,
    )

    rows = operations.conn.execute(
        "SELECT status, evidence_json FROM diagnostics "
        "WHERE code = 't2_recheck_missing' ORDER BY id"
    ).fetchall()
    statuses = {
        json.loads(row["evidence_json"])["workflow_id"]: row["status"]
        for row in rows
    }
    assert statuses == {"wf-1": "resolved", "wf-2": "open"}


def test_completed_occurrence_cannot_regress_to_missing(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )
    record_automation_result(
        operations,
        run_id="successful-occurrence",
        directive=directive,
        status="completed",
        finding={"result": "ready"},
        now=NOW,
    )

    stored_id = record_automation_result(
        operations,
        run_id="late-missing-report",
        directive=directive,
        status="missed",
        finding={"error": "late watchdog"},
        now=NOW,
    )

    row = operations.conn.execute(
        "SELECT id, status, finding_json FROM automation_runs"
    ).fetchone()
    assert stored_id == row["id"] == "successful-occurrence"
    assert row["status"] == "completed"
    assert json.loads(row["finding_json"]) == {"result": "ready"}
    assert operations.storage.scalar("SELECT COUNT(*) FROM diagnostics") == 0
