import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import trader.automation as automation
from trader.automation import (
    BASE_AUTOMATION_RRULE,
    BASE_AUTOMATION_TIMEZONE,
    BackgroundPolicy,
    build_t2_directive,
    one_shot_rrule,
    reconcile_t2_occurrences,
    record_automation_result,
    record_automation_result_in_transaction,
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


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (
            datetime(2026, 7, 20, 5, 59, 59, tzinfo=UTC),
            datetime(2026, 7, 20, 4, 0, tzinfo=UTC),
        ),
        (
            datetime(2026, 7, 20, 6, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 4, 0, tzinfo=UTC),
        ),
        (
            datetime(2026, 7, 20, 15, 59, 59, tzinfo=UTC),
            datetime(2026, 7, 20, 10, 0, tzinfo=UTC),
        ),
        (
            datetime(2026, 7, 20, 16, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 16, 0, tzinfo=UTC),
        ),
    ],
)
def test_base_scheduled_for_uses_current_beijing_six_hour_slot(
    instant, expected
):
    assert automation.base_scheduled_for(instant) == expected


def test_base_scheduled_for_handles_beijing_midnight_and_rejects_naive():
    beijing = ZoneInfo("Asia/Shanghai")

    assert automation.base_scheduled_for(
        datetime(2026, 7, 21, 0, 0, 0, tzinfo=beijing)
    ) == datetime(2026, 7, 20, 16, 0, tzinfo=UTC)
    assert automation.base_scheduled_for(
        datetime(2026, 7, 20, 23, 59, 59, tzinfo=beijing)
    ) == datetime(2026, 7, 20, 10, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="timezone-aware"):
        automation.base_scheduled_for(datetime(2026, 7, 21, 0, 0, 0))


def test_t2_directive_is_exactly_two_hours_before_kickoff():
    kickoff = datetime(2026, 7, 20, 19, 0, tzinfo=UTC)

    directive = build_t2_directive("wf-1", "market-1", kickoff)

    assert directive.kind is AutomationKind.T2
    assert directive.workflow_id == "wf-1"
    assert directive.market_id == "market-1"
    assert directive.scheduled_for == datetime(2026, 7, 20, 17, 0, tzinfo=UTC)
    assert directive.rrule == (
        "RRULE:FREQ=YEARLY;COUNT=1;BYMONTH=7;BYMONTHDAY=21;"
        "BYHOUR=1;BYMINUTE=0;BYSECOND=0"
    )


def test_one_shot_rrule_pins_local_month_day_and_time():
    assert one_shot_rrule(datetime(2026, 8, 2, 8, 30, tzinfo=UTC)) == (
        "RRULE:FREQ=YEARLY;COUNT=1;BYMONTH=8;BYMONTHDAY=2;"
        "BYHOUR=16;BYMINUTE=30;BYSECOND=0"
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        one_shot_rrule(datetime(2026, 8, 2, 16, 30))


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
    assert "--workflow wf-1 --market market-1" in prompt
    assert "批准当前策略" in prompt
    assert "this task" in prompt
    assert "Do not stop after preparing T-2 templates" in prompt
    assert "Continue until the result is approve_trade" in prompt
    assert "remote write" in prompt.lower()
    for action in ("submit", "cancel", "replace", "close", "reprice"):
        assert action in prompt.lower()


def test_auto_t2_directive_uses_only_dedicated_bounded_execution_command():
    directive = build_t2_directive(
        "wf-1",
        "market-1",
        datetime(2026, 7, 20, 19, 0, tzinfo=UTC),
        auto_execute=True,
    )

    prompt = directive.prompt
    assert (
        "daily-auto-execute --workflow wf-1 --market market-1 --json" in prompt
    )
    assert "Never call execute or daily-approve from automation" in prompt
    assert "For manual_review" in prompt
    assert "eligible and an order id" in prompt
    assert "research and preflight phase must remain read-only" in prompt.lower()
    assert "Only the dedicated daily-auto-execute command" in prompt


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


def test_reconcile_rearms_future_premature_t2_completion(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )
    stored_id = record_automation_result(
        operations,
        run_id="premature",
        directive=directive,
        status="completed",
        finding={"required_action": "wait_t2"},
        now=NOW,
    )

    repaired = reconcile_t2_occurrences(operations, now=NOW + timedelta(hours=1))

    row = operations.conn.execute(
        "SELECT status, started_at, completed_at FROM automation_runs WHERE id = ?",
        (stored_id,),
    ).fetchone()
    assert repaired == (stored_id,)
    assert tuple(row) == ("scheduled", None, None)
    assert operations.storage.scalar("SELECT COUNT(*) FROM diagnostics") == 0


def test_reconcile_marks_overdue_nonterminal_t2_as_missed(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )
    stored_id = record_automation_result(
        operations,
        run_id="premature",
        directive=directive,
        status="completed",
        finding={"required_action": "investigate", "blockers": ["network"]},
        now=NOW,
    )

    repaired = reconcile_t2_occurrences(
        operations,
        now=directive.scheduled_for + timedelta(minutes=31),
    )

    row = operations.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (stored_id,)
    ).fetchone()
    diagnostic = operations.conn.execute(
        "SELECT status FROM diagnostics WHERE code = 't2_recheck_missing'"
    ).fetchone()
    assert repaired == (stored_id,)
    assert row["status"] == "missed"
    assert diagnostic["status"] == "open"


def test_reconcile_resolves_missed_t2_after_kickoff(operations):
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )
    record_automation_result(
        operations,
        run_id="missed",
        directive=directive,
        status="missed",
        finding={"required_action": "research_t2"},
        now=directive.scheduled_for + timedelta(minutes=31),
    )

    reconcile_t2_occurrences(
        operations,
        now=directive.scheduled_for + timedelta(hours=2),
    )

    diagnostic = operations.conn.execute(
        "SELECT status, resolved_at FROM diagnostics "
        "WHERE code = 't2_recheck_missing'"
    ).fetchone()
    assert diagnostic["status"] == "resolved"
    assert diagnostic["resolved_at"] is not None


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


@pytest.mark.parametrize("non_success_status", ["missed", "failed"])
@pytest.mark.parametrize("completed_first", [True, False])
def test_concurrent_t2_terminal_transitions_are_atomic(
    tmp_path: Path,
    non_success_status: str,
    completed_first: bool,
):
    db_path = tmp_path / "concurrent.db"
    primary_storage = Storage.open(db_path)
    primary_storage.initialize()
    primary = OperationsStorage(primary_storage)
    primary.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    )
    worker_started = threading.Event()
    worker_errors: list[BaseException] = []

    first_status = "completed" if completed_first else non_success_status
    second_status = non_success_status if completed_first else "completed"

    def run_second_writer() -> None:
        secondary_storage = Storage.open(db_path)
        secondary = OperationsStorage(secondary_storage)
        worker_started.set()
        try:
            record_automation_result(
                secondary,
                run_id="second-writer",
                directive=directive,
                status=second_status,
                finding={"writer": "second", "status": second_status},
                now=NOW,
            )
        except BaseException as exc:  # surfaced in the parent assertion
            worker_errors.append(exc)
        finally:
            secondary_storage.close()

    thread = threading.Thread(target=run_second_writer)
    with primary_storage.transaction() as conn:
        record_automation_result_in_transaction(
            primary,
            conn,
            run_id="first-writer",
            directive=directive,
            status=first_status,
            finding={"writer": "first", "status": first_status},
            now=NOW,
        )
        thread.start()
        assert worker_started.wait(timeout=2)

    thread.join(timeout=5)
    assert not thread.is_alive()
    assert worker_errors == []

    occurrence = primary.conn.execute(
        "SELECT id, status, finding_json FROM automation_runs"
    ).fetchone()
    assert occurrence["id"] == "first-writer"
    assert occurrence["status"] == "completed"
    assert primary.storage.scalar("SELECT COUNT(*) FROM automation_runs") == 1
    assert (
        primary.storage.scalar(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing' AND status = 'open'"
        )
        == 0
    )

    events = primary.conn.execute(
        """
        SELECT de.event_type
        FROM diagnostic_events de
        JOIN diagnostics d ON d.id = de.diagnostic_id
        WHERE d.code = 't2_recheck_missing'
        ORDER BY de.id
        """
    ).fetchall()
    if completed_first:
        assert events == []
    else:
        assert [row["event_type"] for row in events] == ["opened", "resolved"]
        diagnostic = primary.conn.execute(
            "SELECT status, occurrence_count FROM diagnostics "
            "WHERE code = 't2_recheck_missing'"
        ).fetchone()
        assert diagnostic["status"] == "resolved"
        assert diagnostic["occurrence_count"] == 1
    primary_storage.close()
