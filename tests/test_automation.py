import json
from decimal import Decimal
from types import SimpleNamespace
import builtins
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import trader.automation as automation
from trader.automation import (
    requeue_budget_deferred_t2_occurrence,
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


def test_base_schedule_is_twelve_hour_beijing_cadence():
    """Issue #75: exactly ONE cadence contract — the automation RRULE,
    the deadline-tier slot interval, and the production cron expression
    (`0 8,20 * * *` Asia/Shanghai in openclaw/cron/cron-manifest.yaml)
    must all describe the same 12-hour base grid at Beijing 08:00/20:00."""
    from trader.daily import BASE_SCAN_SLOT_INTERVAL

    assert BASE_AUTOMATION_RRULE == (
        "RRULE:FREQ=DAILY;BYHOUR=8,20;BYMINUTE=0;BYSECOND=0"
    )
    assert BASE_AUTOMATION_TIMEZONE == "Asia/Shanghai"
    assert BASE_SCAN_SLOT_INTERVAL == timedelta(hours=12)
    manifest_text = (
        Path(__file__)
        .resolve()
        .parents[1]
        .joinpath("openclaw/cron/cron-manifest.yaml")
        .read_text(encoding="utf-8")
    )
    scan_job = manifest_text.split('- name: "Polymarket 每日扫描', 1)[1]
    scan_job = scan_job.split("- name:", 1)[0]
    assert 'expr: "0 8,20 * * *"' in scan_job
    assert 'expr: "0 */6 * * *"' not in scan_job


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        # Beijing 09:59:59 (day slot) -> 08:00 Beijing occurrence
        (
            datetime(2026, 7, 20, 1, 59, 59, tzinfo=UTC),
            datetime(2026, 7, 20, 0, 0, tzinfo=UTC),
        ),
        # Beijing 10:00 -> still the 08:00 occurrence
        (
            datetime(2026, 7, 20, 2, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 0, 0, tzinfo=UTC),
        ),
        # Beijing 19:59:59 -> last instant of the 08:00 occurrence
        (
            datetime(2026, 7, 20, 11, 59, 59, tzinfo=UTC),
            datetime(2026, 7, 20, 0, 0, tzinfo=UTC),
        ),
        # Beijing 20:00:00 -> the 20:00 occurrence begins
        (
            datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 12, 0, tzinfo=UTC),
        ),
        # Beijing next-day 01:00 -> still the previous 20:00 occurrence
        (
            datetime(2026, 7, 20, 17, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 12, 0, tzinfo=UTC),
        ),
        # Beijing 07:59:59 -> previous day's 20:00 occurrence
        (
            datetime(2026, 7, 20, 23, 59, 59, tzinfo=UTC),
            datetime(2026, 7, 20, 12, 0, tzinfo=UTC),
        ),
    ],
)
def test_base_scheduled_for_uses_current_beijing_twelve_hour_slot(
    instant, expected
):
    assert automation.base_scheduled_for(instant) == expected


def test_base_scheduled_for_handles_beijing_midnight_and_rejects_naive():
    beijing = ZoneInfo("Asia/Shanghai")

    # Beijing 00:00 belongs to the previous day's 20:00 occurrence
    assert automation.base_scheduled_for(
        datetime(2026, 7, 21, 0, 0, 0, tzinfo=beijing)
    ) == datetime(2026, 7, 20, 12, 0, tzinfo=UTC)
    # Beijing 23:59:59 is still the same day's 20:00 occurrence
    assert automation.base_scheduled_for(
        datetime(2026, 7, 20, 23, 59, 59, tzinfo=beijing)
    ) == datetime(2026, 7, 20, 12, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="timezone-aware"):
        automation.base_scheduled_for(datetime(2026, 7, 21, 0, 0, 0))


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        # Issue #75 (PR #78 R1 review 4989904014 blocker 1): the true
        # next 08:00/20:00 grid point, never a rolling 12h window.
        # Beijing 19:50 (a retry inside the 08:00 occurrence) -> 20:00,
        # ten minutes away — NOT next-day 07:50.
        (
            datetime(2026, 7, 20, 11, 50, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC),
        ),
        # Beijing 20:01 -> the next-day 08:00 occurrence.
        (
            datetime(2026, 7, 20, 12, 1, 0, tzinfo=UTC),
            datetime(2026, 7, 21, 0, 0, 0, tzinfo=UTC),
        ),
        # Beijing 07:59 (inside the previous 20:00 occurrence) -> 08:00.
        (
            datetime(2026, 7, 20, 23, 59, 0, tzinfo=UTC),
            datetime(2026, 7, 21, 0, 0, 0, tzinfo=UTC),
        ),
        # Beijing 08:00 sharp -> the same-day 20:00 occurrence.
        (
            datetime(2026, 7, 20, 0, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC),
        ),
        # Beijing 20:00 sharp -> the next-day 08:00 occurrence.
        (
            datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC),
            datetime(2026, 7, 21, 0, 0, 0, tzinfo=UTC),
        ),
    ],
)
def test_next_base_occurrence_is_true_fixed_grid_point(instant, expected):
    assert automation.next_base_occurrence(instant) == expected


def test_next_base_occurrence_rejects_naive_and_is_strictly_after_now():
    with pytest.raises(ValueError, match="timezone-aware"):
        automation.next_base_occurrence(datetime(2026, 7, 21, 0, 0, 0))
    # The boundary is always strictly after `now` — a retry at 19:59:59
    # still sees 20:00, never the slot it is already inside.
    assert automation.next_base_occurrence(
        datetime(2026, 7, 20, 11, 59, 59, tzinfo=UTC)
    ) == datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)


def _read_repo_text(relative: str) -> str:
    return (
        Path(__file__).resolve().parents[1].joinpath(relative).read_text(
            encoding="utf-8"
        )
    )


def test_issue61_empty_tick_requires_exact_no_reply_contract():
    """Issue #61 (ChatGPT comment 5306677269): the proven 2026-08-15
    runtime hotfix — a genuinely empty dispatcher tick ends with the
    literal final response NO_REPLY (gateway structural suppression,
    delivered=false) — is the repo source of truth. Every durable
    contract mirror must state the literal protocol, and none may keep
    the old natural-language "silent tick" wording that caused the
    Agent to announce its own silence."""
    prompt = _read_repo_text("openclaw/prompts/t2-dispatch.md")
    manifest = _read_repo_text("openclaw/cron/cron-manifest.yaml")
    docs = _read_repo_text("docs/automation.md")
    skill_ref = _read_repo_text(
        ".agents/skills/run-polymarket-daily/references/automation.md"
    )

    mirrors = {"prompt": prompt, "manifest": manifest, "docs": docs,
               "skill": skill_ref}

    # 1. Every durable mirror carries the literal NO_REPLY protocol.
    for name, text in mirrors.items():
        assert "NO_REPLY" in text, f"{name} mirror missing NO_REPLY rule"

    # 2. The authoritative prompt states the full conjunctive predicate:
    #    claimed == [] AND missed == [] AND no candidate processed
    #    earlier in this session (missed does NOT participate in
    #    session_action — a missed-only tick also returns
    #    continue_dispatch == false, so the predicate must be explicit,
    #    not merely the later exception prose).
    assert "claimed == [] AND missed == []" in prompt
    assert "missed 不参与判定" in prompt
    assert "delivered=false" in prompt
    assert "不是 t2-dispatch CLI 的 stdout" in prompt
    # two non-empty exceptions (exception list header + ① post-work
    # empty queue + ② missed/diagnostics always report)
    assert "两个非空例外" in prompt
    assert "照常报告已做的工作" in prompt
    assert "永远正常 actionable 报告" in prompt
    assert "绝不 NO_REPLY" in prompt

    # NO_REPLY is 8 ASCII characters; no mirror may enshrine the wrong
    # character-count prose (remove the count entirely).
    for name, text in mirrors.items():
        assert "七个字符" not in text, f"{name} mirror has wrong char-count prose"
        assert "seven characters" not in text, (
            f"{name} mirror has wrong char-count prose"
        )

    # 3. No mirror still tells the Agent to be "silent" without the
    #    literal protocol (the exact regression root cause from 8/15).
    forbidden = (
        "静默结束，不发报告",
        "无 claimed 则静默",
        "report nothing",
    )
    for name, text in mirrors.items():
        for phrase in forbidden:
            assert phrase not in text, (
                f"{name} mirror still has retired wording {phrase!r}"
            )

    # 4. The manifest dispatcher description pins the same conditional
    #    rule (empty FIRST tick only) instead of blanket silence.
    dispatcher_block = manifest.split("T-2 dispatcher", 1)[1]
    dispatcher_block = dispatcher_block.split("每6小时", 1)[0]
    assert "字面 NO_REPLY" in dispatcher_block
    assert "未处理过任何候选" in dispatcher_block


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

    # Issue #55 R2: a premature completion is only terminally missed once
    # the real usable T-2 window (kickoff − 60s) has passed.
    repaired = reconcile_t2_occurrences(
        operations,
        now=directive.scheduled_for + timedelta(hours=1, minutes=59, seconds=30),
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


# ── Issue #55: durable T-2 scheduler state + fixed recurring dispatcher ──

from trader.automation import (  # noqa: E402
    T2_DISPATCH_DEFAULT_BATCH,
    T2_DISPATCH_LEASE_MINUTES,
    T2_DISPATCH_MAX_CLAIMS,
    T2_DISPATCH_MAX_FAILURES,
    T2_SESSION_CONTINUE_STATUSES,
    automation_run_id,
    claim_due_t2_work,
    dispatch_due_t2_work,
    inspect_t2_dispatch_state,
    persist_future_t2_directives,
    requeue_retryable_t2_occurrence,
    t2_dispatcher_session_action,
    t2_occurrence_session_action,
)


def _persist_scheduled_market(
    operations, market_id: str, kickoff: datetime, *, now: datetime = NOW
) -> str:
    directive = build_t2_directive("wf-1", market_id, kickoff)
    persisted = persist_future_t2_directives(operations, (directive,), now=now)
    assert len(persisted) == 1
    return persisted[0]


def test_issue55_persist_is_idempotent_and_never_downgrades_state(operations):
    kickoff = NOW + timedelta(hours=6)
    directive = build_t2_directive("wf-1", "market-1", kickoff)

    first = persist_future_t2_directives(operations, (directive,), now=NOW)
    second = persist_future_t2_directives(operations, (directive,), now=NOW)

    assert first == (automation_run_id(directive),)
    assert second == ()
    row = operations.conn.execute(
        "SELECT status, started_at, completed_at, claim_count, finding_json "
        "FROM automation_runs"
    ).fetchone()
    assert row["status"] == "scheduled"
    assert row["started_at"] is None
    assert row["completed_at"] is None
    assert row["claim_count"] == 0
    finding = json.loads(row["finding_json"])
    assert finding["required_action"] == "wait_t2"
    assert finding["market_id"] == "market-1"
    assert finding["kickoff"] == kickoff.isoformat().replace("+00:00", "Z")

    # A claimed (running) row must never be downgraded by re-persisting.
    claim_due_t2_work(operations, now=kickoff - timedelta(hours=2))
    third = persist_future_t2_directives(operations, (directive,), now=NOW)
    assert third == ()
    status = operations.conn.execute(
        "SELECT status FROM automation_runs"
    ).fetchone()["status"]
    assert status == "running"


def test_issue55_persist_skips_directives_past_the_usable_window(operations):
    """Issue #55 R2 (review blocker 3): a directive first discovered after
    its T-2 moment is persisted as immediately claimable due-now durable
    work while its usable window is open; only directives past the real
    usable cutoff (kickoff − 60s, #53 alignment) are omitted."""
    # Due now (scheduled_for = NOW − 61 min) but still ~58 minutes inside
    # its usable trading window: must become durable, claimable work.
    due_now = build_t2_directive(
        "wf-1", "market-due", NOW + timedelta(minutes=59)
    )
    # Already past the true usable cutoff (kickoff − 60s has passed):
    # omitted — the #53 expired_no_trade path owns this candidate.
    past_cutoff = build_t2_directive(
        "wf-1", "market-expired", NOW + timedelta(seconds=30)
    )

    persisted = persist_future_t2_directives(
        operations, (due_now, past_cutoff), now=NOW
    )

    assert persisted == (automation_run_id(due_now),)
    rows = operations.conn.execute(
        "SELECT scope_key, status, claim_count, scheduled_for "
        "FROM automation_runs ORDER BY scope_key"
    ).fetchall()
    assert [row["scope_key"] for row in rows] == ["market-due"]
    assert rows[0]["status"] == "scheduled"
    assert int(rows[0]["claim_count"]) == 0

    # The due-now row is immediately claimable by the next dispatcher tick.
    claim = claim_due_t2_work(operations, now=NOW)
    assert [job.market_id for job in claim.claimed] == ["market-due"]
    assert claim.claimed[0].claim_count == 1
    assert claim.claimed[0].command.startswith(
        "python trader.py daily-run --workflow wf-1 --market market-due "
        "--source automation --read-only --hours 48 --json --claim-token "
    )


def test_issue55_dispatch_before_due_time_performs_no_t2_work(operations):
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)

    result = dispatch_due_t2_work(
        operations, now=kickoff - timedelta(hours=2, minutes=5)
    )

    assert result.claimed == ()
    assert result.missed == ()
    assert result.reconciled == ()
    row = operations.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, claim_count "
        "FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None
    assert row["lease_expires_at"] is None
    assert row["claim_count"] == 0


def test_issue55_dispatch_claims_each_due_candidate_at_most_once(operations):
    kickoff = NOW + timedelta(hours=6)
    scheduled_for = kickoff - timedelta(hours=2)
    _persist_scheduled_market(operations, "market-1", kickoff)

    claim = claim_due_t2_work(operations, now=scheduled_for + timedelta(minutes=5))

    assert len(claim.claimed) == 1
    job = claim.claimed[0]
    assert job.market_id == "market-1"
    assert job.workflow_id == "wf-1"
    assert job.scheduled_for == scheduled_for
    assert job.kickoff == kickoff
    assert job.claim_count == 1
    assert (
        job.lease_expires_at - (scheduled_for + timedelta(minutes=5))
    ).total_seconds() == T2_DISPATCH_LEASE_MINUTES * 60
    assert job.command.startswith(
        "python trader.py daily-run --workflow wf-1 --market market-1 "
        "--source automation --read-only --hours 48 --json --claim-token "
    )
    assert job.prompt.startswith(
        "Invoke $run-polymarket-daily for workflow wf-1 and market market-1"
    )
    row = operations.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, claim_count "
        "FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row["status"] == "running"
    assert row["claimed_at"] is not None
    assert int(row["claim_count"]) == 1

    replay = claim_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=6)
    )
    assert replay.claimed == ()


def test_issue55_claim_is_ordered_by_kickoff_and_bounded(operations):
    _persist_scheduled_market(
        operations, "market-late", NOW + timedelta(hours=10)
    )
    _persist_scheduled_market(
        operations, "market-early", NOW + timedelta(hours=4)
    )
    _persist_scheduled_market(
        operations, "market-mid", NOW + timedelta(hours=5)
    )

    claim = claim_due_t2_work(
        operations,
        now=NOW + timedelta(hours=3, minutes=5),
        batch_size=2,
    )

    assert [job.market_id for job in claim.claimed] == [
        "market-early",
        "market-mid",
    ]
    # market-late is not due yet (scheduled_for = NOW+8h).
    assert (
        claim_due_t2_work(
            operations, now=NOW + timedelta(hours=4), batch_size=2
        ).claimed
        == ()
    )
    late = claim_due_t2_work(
        operations, now=NOW + timedelta(hours=8, minutes=2), batch_size=2
    )
    assert [job.market_id for job in late.claimed] == ["market-late"]


def test_pr259_r3_p1_capture_hook_import_failure_still_returns_claims(
    operations, monkeypatch, caplog
):
    """PR #259 final-review R3 P1: the T2 dispatch-capture hook import
    must be fail-open — if ``trader.replay.pipeline_hooks`` fails to
    import, ``claim_due_t2_work`` still returns ALL claimed jobs (the
    leases have been granted); no exception may escape the claim path."""
    _persist_scheduled_market(operations, "market-1", NOW + timedelta(hours=6))
    _persist_scheduled_market(operations, "market-2", NOW + timedelta(hours=7))

    real_import = builtins.__import__

    def poisoned_import(name, *args, **kwargs):
        if name == "trader.replay.pipeline_hooks":
            raise ImportError("simulated broken capture hook module")
        return real_import(name, *args, **kwargs)

    import logging

    monkeypatch.setattr(builtins, "__import__", poisoned_import)
    with caplog.at_level(logging.ERROR, logger="trader.automation"):
        claim = claim_due_t2_work(
            operations, now=NOW + timedelta(hours=5, minutes=5), batch_size=2
        )

    # Both leases were granted and MUST be returned to the caller.
    assert [job.market_id for job in claim.claimed] == [
        "market-1",
        "market-2",
    ]
    assert all(job.claim_count == 1 for job in claim.claimed)
    # The import failure is logged (fail-open diagnostics), and no
    # exception escaped.
    assert any(
        "capture hook import failed" in record.message
        for record in caplog.records
    )
    # Capture was skipped: no sidecar directories were written.
    rows = operations.conn.execute(
        "SELECT status, claim_count FROM automation_runs"
    ).fetchall()
    assert all(row["status"] == "running" for row in rows)


def test_issue55_overlapping_dispatcher_ticks_cannot_double_claim(tmp_path):
    db_path = tmp_path / "overlap.db"
    primary_storage = Storage.open(db_path)
    primary_storage.initialize()
    primary = OperationsStorage(primary_storage)
    primary.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    kickoff = NOW + timedelta(hours=6)
    directive = build_t2_directive("wf-1", "market-1", kickoff)
    persist_future_t2_directives(primary, (directive,), now=NOW)
    due = kickoff - timedelta(hours=2)
    worker_started = threading.Event()
    worker_errors: list[BaseException] = []

    def second_tick() -> None:
        secondary_storage = Storage.open(db_path)
        secondary = OperationsStorage(secondary_storage)
        worker_started.set()
        try:
            claim_due_t2_work(secondary, now=due + timedelta(seconds=1))
        except BaseException as exc:  # surfaced in the parent assertion
            worker_errors.append(exc)
        finally:
            secondary_storage.close()

    thread = threading.Thread(target=second_tick)
    thread.start()
    assert worker_started.wait(timeout=2)
    claim_due_t2_work(primary, now=due)
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert worker_errors == []

    row = primary.conn.execute(
        "SELECT status, claim_count FROM automation_runs"
    ).fetchone()
    assert row["status"] == "running"
    assert int(row["claim_count"]) == 1
    primary_storage.close()


def test_issue55_agent_failure_recovery_is_bounded_by_claim_budget(operations):
    kickoff = NOW + timedelta(hours=12)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    # First claim happens within the 30-minute grace window.
    moment = scheduled_for + timedelta(minutes=5)
    first = claim_due_t2_work(operations, now=moment)
    assert len(first.claimed) == 1
    assert first.claimed[0].run_id == run_id
    assert first.claimed[0].claim_count == 1

    # The Agent process dies without recording any result; the lease
    # expires and a later dispatcher tick recovers the same work once.
    moment += timedelta(minutes=T2_DISPATCH_LEASE_MINUTES + 5)
    recovered = dispatch_due_t2_work(operations, now=moment)
    assert len(recovered.claimed) == 1
    assert recovered.claimed[0].run_id == run_id
    assert recovered.claimed[0].claim_count == 2

    # The second lease expires after kickoff: the window is gone, the row
    # fails closed as missed with the normal blocker, and no later tick
    # ever reclaims it (bounded recovery, no infinite loop).
    moment += timedelta(minutes=T2_DISPATCH_LEASE_MINUTES + 5)
    exhausted = dispatch_due_t2_work(operations, now=moment)
    assert exhausted.claimed == ()
    row = operations.conn.execute(
        "SELECT status, claim_count, completed_at, finding_json "
        "FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "missed"
    assert int(row["claim_count"]) == 2
    assert row["completed_at"] is not None
    assert json.loads(row["finding_json"])["reason"] == "t2_window_passed"
    assert (
        operations.storage.scalar(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing' AND status = 'open'"
        )
        == 1
    )
    later = dispatch_due_t2_work(
        operations, now=moment + timedelta(hours=1)
    )
    assert later.claimed == ()  # no infinite loop


def test_issue55_exhausted_claim_budget_fails_closed_as_missed(operations):
    # Safety net: a due row that somehow reaches the hard claim budget is
    # marked missed instead of being claimed a fourth time.
    kickoff = NOW + timedelta(hours=12)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    # #102 P0-B: exhaustion is keyed on durable failure_count (true
    # failures), not claim_count (audit). Seed both to mirror a task
    # that exhausted its true-failure budget.
    with operations.storage.transaction() as conn:
        conn.execute(
            "UPDATE automation_runs SET claim_count = ?, failure_count = ? WHERE id = ?",
            (T2_DISPATCH_MAX_CLAIMS, T2_DISPATCH_MAX_FAILURES, run_id),
        )

    claim = claim_due_t2_work(
        operations, now=kickoff - timedelta(hours=1)
    )

    assert claim.claimed == ()
    assert claim.missed == (run_id,)
    row = operations.conn.execute(
        "SELECT status, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "missed"
    assert json.loads(row["finding_json"])["reason"] == "t2_failures_exhausted"


def test_issue55_late_first_tick_still_claims_inside_usable_window(operations):
    """Issue #55 R2 (review blocker 2): a dispatcher outage must not
    terminally consume still-usable work. The first tick at
    scheduled_for + 31 minutes — 89 minutes before kickoff − 60s — still
    claims the row; lateness alone never marks a tradable candidate
    missed."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    # Dispatcher down past the retired 30-minute grace; first tick now.
    result = dispatch_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=31)
    )

    assert result.missed == ()
    assert result.reconciled == ()
    assert len(result.claimed) == 1
    assert result.claimed[0].run_id == run_id
    assert result.claimed[0].claim_count == 1
    row = operations.conn.execute(
        "SELECT status, claim_count FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "running"
    assert int(row["claim_count"]) == 1


def test_issue55_first_tick_after_usable_cutoff_fails_closed_missed(operations):
    """Issue #55 R2: only past the real usable cutoff (kickoff − 60s,
    issue #53 alignment) does a never-claimed row fail closed as missed
    with the normal blocker, and the blocker later resolves as
    expired-without-execution instead of silently pending forever."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    # First tick arrives after kickoff − 60s: the window is gone.
    result = dispatch_due_t2_work(
        operations, now=kickoff - timedelta(seconds=30)
    )

    assert result.claimed == ()
    assert result.reconciled == (run_id,)
    row = operations.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    diagnostic = operations.conn.execute(
        "SELECT status, evidence_json FROM diagnostics "
        "WHERE code = 't2_recheck_missing'"
    ).fetchone()
    assert row["status"] == "missed"
    assert diagnostic["status"] == "open"
    assert json.loads(diagnostic["evidence_json"])["reason"] == (
        "t2_window_passed"
    )

    # After scheduled_for + 2h (= kickoff) the blocker resolves as
    # expired-without-execution: never silently pending forever.
    dispatch_due_t2_work(
        operations, now=scheduled_for + timedelta(hours=2, minutes=1)
    )
    resolved = operations.conn.execute(
        "SELECT status, resolved_at FROM diagnostics "
        "WHERE code = 't2_recheck_missing'"
    ).fetchone()
    assert resolved["status"] == "resolved"
    assert resolved["resolved_at"] is not None
    resolution = operations.conn.execute(
        """
        SELECT de.evidence_json
        FROM diagnostic_events de
        JOIN diagnostics d ON d.id = de.diagnostic_id
        WHERE d.code = 't2_recheck_missing' AND de.event_type = 'resolved'
        """
    ).fetchone()
    assert (
        json.loads(resolution["evidence_json"])["expired_without_execution"]
        is True
    )


def test_issue55_claim_marks_window_passed_candidate_missed(operations):
    # Safety net for rows that reach a claim with kickoff already past
    # (e.g. hand-repaired state): fail closed instead of running late work.
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)

    claim = claim_due_t2_work(operations, now=kickoff + timedelta(minutes=1))

    assert claim.claimed == ()
    assert claim.missed == (run_id,)
    row = operations.conn.execute(
        "SELECT status, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "missed"
    assert json.loads(row["finding_json"])["reason"] == "t2_window_passed"
    assert (
        operations.storage.scalar(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing' AND status = 'open'"
        )
        == 1
    )


def test_issue55_running_occurrence_keeps_updating_the_durable_row(operations):
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)
    directive = build_t2_directive("wf-1", "market-1", kickoff)

    claim = claim_due_t2_work(operations, now=scheduled_for + timedelta(minutes=5))
    assert claim.claimed[0].run_id == run_id

    # The Agent research loop records its occurrence on the same durable row
    # (same deterministic run id), and the scheduler payload survives.
    recorded = record_automation_result(
        operations,
        run_id=run_id,
        directive=directive,
        status="running",
        finding={"required_action": "research_t2"},
        now=scheduled_for + timedelta(minutes=10),
    )
    assert recorded == run_id
    row = operations.conn.execute(
        "SELECT status, claim_count, finding_json FROM automation_runs "
        "WHERE id = ?",
        (run_id,),
    ).fetchone()
    finding = json.loads(row["finding_json"])
    assert row["status"] == "running"
    assert int(row["claim_count"]) == 1
    assert finding["required_action"] == "research_t2"
    assert finding["prompt"].startswith("Invoke $run-polymarket-daily")
    assert finding["kickoff"] == kickoff.isoformat().replace("+00:00", "Z")

    record_automation_result(
        operations,
        run_id=run_id,
        directive=directive,
        status="completed",
        finding={"required_action": "none"},
        now=scheduled_for + timedelta(minutes=25),
    )
    row = operations.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "completed"


def test_issue55_inspect_reports_read_only_scheduler_state(operations):
    kickoff = NOW + timedelta(hours=6)
    _persist_scheduled_market(operations, "market-1", kickoff)
    _persist_scheduled_market(
        operations, "market-2", NOW + timedelta(hours=30)
    )

    state = inspect_t2_dispatch_state(
        operations, now=kickoff - timedelta(hours=1, minutes=55)
    )

    assert state["status_counts"] == {"scheduled": 2}
    assert state["due_now"] == 1
    assert [job["market_id"] for job in state["jobs"]] == [
        "market-1",
        "market-2",
    ]
    assert state["jobs"][0]["due_now"] is True
    assert state["jobs"][1]["due_now"] is False
    assert state["jobs"][0]["max_claims"] == T2_DISPATCH_MAX_CLAIMS
    assert operations.storage.scalar("SELECT COUNT(*) FROM automation_runs") == 2


def test_issue55_batch_size_is_validated_and_bounded(operations):
    with pytest.raises(ValueError, match="batch_size"):
        claim_due_t2_work(operations, now=NOW, batch_size=0)
    with pytest.raises(ValueError, match="batch_size"):
        claim_due_t2_work(operations, now=NOW, batch_size=99)
    # R3 production contract: the production default claims ONE candidate;
    # a larger batch is only an explicit diagnostics/manual opt-in.
    assert T2_DISPATCH_DEFAULT_BATCH == 1
    assert T2_DISPATCH_LEASE_MINUTES == 60


def test_issue55_production_default_leases_only_one_candidate(operations):
    """R3 regression: one dispatcher tick leases only the earliest candidate.

    Three candidates are simultaneously due and still usable near their
    cutoff. With production semantics (default batch) the tick claims only
    the first; the untouched siblings stay ``scheduled`` with no lease, so
    when the worker dies mid-job the next 15-minute tick claims each
    remaining sibling immediately instead of finding them leased-but-
    never-worked until the kickoff-60s cutoff.
    """
    kickoff_a = NOW + timedelta(hours=12)
    _persist_scheduled_market(operations, "market-a", kickoff_a)
    _persist_scheduled_market(
        operations, "market-b", kickoff_a + timedelta(minutes=2)
    )
    _persist_scheduled_market(
        operations, "market-c", kickoff_a + timedelta(minutes=4)
    )

    def scheduler_row(market_id: str):
        return operations.conn.execute(
            "SELECT status, claimed_at, lease_expires_at, claim_count "
            "FROM automation_runs WHERE scope_key = ?",
            (market_id,),
        ).fetchone()

    # Tick 1: all three due and tradable, minutes from the usable cutoff.
    tick_1 = kickoff_a - timedelta(minutes=15)
    result_1 = dispatch_due_t2_work(operations, now=tick_1)

    assert [job.market_id for job in result_1.claimed] == ["market-a"]
    assert result_1.claimed[0].claim_count == 1
    for market_id in ("market-b", "market-c"):
        sibling = scheduler_row(market_id)
        assert sibling["status"] == "scheduled"
        assert sibling["claimed_at"] is None
        assert sibling["lease_expires_at"] is None
        assert int(sibling["claim_count"]) == 0

    # The worker dies before processing market-a: nothing completes, its
    # 60-minute lease never expires inside this scenario — and that must
    # not block the siblings it never touched.

    tick_2 = tick_1 + timedelta(minutes=5)
    result_2 = dispatch_due_t2_work(operations, now=tick_2)

    assert [job.market_id for job in result_2.claimed] == ["market-b"]
    assert result_2.claimed[0].claim_count == 1
    assert scheduler_row("market-a")["status"] == "running"
    third = scheduler_row("market-c")
    assert third["status"] == "scheduled"
    assert third["claimed_at"] is None

    tick_3 = tick_2 + timedelta(minutes=5)
    result_3 = dispatch_due_t2_work(operations, now=tick_3)

    assert [job.market_id for job in result_3.claimed] == ["market-c"]
    assert result_3.claimed[0].claim_count == 1
    assert scheduler_row("market-a")["status"] == "running"
    assert scheduler_row("market-b")["status"] == "running"

    # Loop-until-empty: once every due candidate holds its own lease, a
    # further production tick claims nothing new.
    assert (
        dispatch_due_t2_work(operations, now=tick_3 + timedelta(minutes=1)).claimed
        == ()
    )


def test_issue55_explicit_larger_batch_remains_diagnostics_opt_in(operations):
    """R3: an explicit --batch-size > 1 still works for diagnostics only."""
    kickoff = NOW + timedelta(hours=6)
    for index, market_id in enumerate(("market-a", "market-b", "market-c")):
        _persist_scheduled_market(
            operations, market_id, kickoff + timedelta(minutes=2 * index)
        )

    claim = claim_due_t2_work(
        operations,
        now=kickoff - timedelta(minutes=90),
        batch_size=3,
    )

    assert [job.market_id for job in claim.claimed] == [
        "market-a",
        "market-b",
        "market-c",
    ]
    assert all(job.claim_count == 1 for job in claim.claimed)


def test_issue55_no_cron_write_or_one_shot_materialization_remains():
    """Criterion 2: no code path needs OpenClaw cron-write permission."""
    from conftest import PROJECT_ROOT

    base_prompt = automation.BASE_AUTOMATION_PROMPT
    assert "Scheduled task" not in base_prompt
    assert "one-shot Scheduled" not in base_prompt
    assert "cron or one-shot task" in base_prompt  # the prohibition itself
    for forbidden in (
        "sessiontarget",
        "cron add",
        "add_cron",
        "create_cron",
        "createcron",
        "croncreate",
        "openclaw cron",
    ):
        for path in (PROJECT_ROOT / "trader").glob("*.py"):
            source = path.read_text(encoding="utf-8").lower()
            assert forbidden not in source, (
                f"{path.name} must not attempt platform cron creation "
                f"({forbidden!r})"
            )
    skill = (
        PROJECT_ROOT
        / ".agents"
        / "skills"
        / "run-polymarket-daily"
        / "references"
        / "automation.md"
    ).read_text(encoding="utf-8")
    assert "cron add" not in skill
    assert "Materialize" not in skill
    assert "Scheduled task" not in skill


def test_issue55_dispatch_preserves_execution_safety_boundaries(operations):
    kickoff = NOW + timedelta(hours=6)
    _persist_scheduled_market(operations, "market-1", kickoff)

    claim = claim_due_t2_work(operations, now=kickoff - timedelta(hours=2))

    for job in claim.claimed:
        assert "--read-only" in job.command
        assert "daily-auto-execute" not in job.command
        assert "execute --strategy" not in job.command
        assert "Never perform any remote write" in job.prompt
    policy = BackgroundPolicy()
    for action in ("submit", "cancel", "replace", "close", "reprice"):
        with pytest.raises(PermissionError):
            policy.assert_allowed(action)


def test_issue55_session_action_maps_durable_row_outcomes():
    """R4: the loop decision is derived from the durable status enum only.

    Only clearly successful durable outcomes (completed, or running while
    the research ladder is still in progress) keep a dispatcher session
    looping. A retry-later requeue back to scheduled, terminal failed,
    and fail-closed missed all stop the session so the next fixed
    15-minute tick owns any reclaim.
    """
    assert T2_SESSION_CONTINUE_STATUSES == frozenset({"completed", "running"})
    assert t2_dispatcher_session_action("completed") == "continue"
    assert t2_dispatcher_session_action("running") == "continue"
    assert t2_dispatcher_session_action("scheduled") == "stop"
    assert t2_dispatcher_session_action("failed") == "stop"
    assert t2_dispatcher_session_action("missed") == "stop"


def test_issue55_dispatch_tick_reports_state_driven_session_action(operations):
    """R4: the t2-dispatch tick output carries the loop signal."""
    kickoff = NOW + timedelta(hours=6)
    _persist_scheduled_market(operations, "market-1", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    # A tick with claimable work says continue (the session processes it).
    busy = dispatch_due_t2_work(operations, now=scheduled_for + timedelta(minutes=5))
    assert busy.session_action == "continue"
    assert len(busy.claimed) == 1

    # Nothing further is claimable: the tick itself says stop, so the
    # production loop ends instead of spinning on re-invocations.
    idle = dispatch_due_t2_work(operations, now=scheduled_for + timedelta(minutes=6))
    assert idle.claimed == ()
    assert idle.session_action == "stop"


def test_issue55_occurrence_session_action_follows_durable_row(operations):
    """R4: the candidate processing signal reads the durable row state."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    directive = build_t2_directive("wf-1", "market-1", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    # A missing row fails conservative.
    assert (
        t2_occurrence_session_action(
            operations, workflow_id="wf-1", market_id="no-such-market"
        )
        == "stop"
    )

    claim_due_t2_work(operations, now=scheduled_for)
    row = operations.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "running"
    assert (
        t2_occurrence_session_action(
            operations, workflow_id="wf-1", market_id="market-1"
        )
        == "continue"
    )  # research ladder in progress: keep processing this candidate

    # Issue #63 P1-2: a SUCCESSFUL terminal outcome for THIS candidate
    # stops the session with an explicit machine-readable reason — the
    # Agent never reruns daily-run on a finished candidate through the
    # batch-level wait_t2 view; any due sibling is owned by the next
    # fixed 15-minute tick.
    record_automation_result(
        operations,
        run_id=run_id,
        directive=directive,
        status="completed",
        finding={"required_action": "none"},
        now=scheduled_for + timedelta(minutes=10),
    )
    from trader.automation import t2_occurrence_outcome

    action, reason = t2_occurrence_outcome(
        operations, workflow_id="wf-1", market_id="market-1"
    )
    assert action == "stop"
    assert reason  # explicit terminal reason, never empty

    # Retry-later requeue (the #49 path, from a fresh claim): the session
    # must stop — a later 15-minute tick, not this session, owns the
    # reclaim. The requeue preserves the bounded claim accounting.
    second = _persist_scheduled_market(operations, "market-2", kickoff)
    claim = claim_due_t2_work(operations, now=scheduled_for + timedelta(minutes=20))
    assert [job.run_id for job in claim.claimed] == [second]
    requeue_retryable_t2_occurrence(
        operations,
        run_id=second,
        directive=build_t2_directive("wf-1", "market-2", kickoff),
        finding={"retry_later": True, "required_action": "investigate"},
        now=scheduled_for + timedelta(minutes=25),
    )
    row = operations.conn.execute(
        "SELECT status, claim_count FROM automation_runs WHERE id = ?",
        (second,),
    ).fetchone()
    assert row["status"] == "scheduled"
    assert int(row["claim_count"]) == 1  # requeue preserves claim accounting
    assert (
        t2_occurrence_session_action(
            operations, workflow_id="wf-1", market_id="market-2"
        )
        == "stop"
    )

    # Deterministic terminal failure also stops (conservative).
    record_automation_result(
        operations,
        run_id=second,
        directive=build_t2_directive("wf-1", "market-2", kickoff),
        status="failed",
        finding={"required_action": "investigate"},
        now=scheduled_for + timedelta(minutes=30),
    )
    assert (
        t2_occurrence_session_action(
            operations, workflow_id="wf-1", market_id="market-2"
        )
        == "stop"
    )


# ── Issue #63 P1-1: fused leagues never enter or burn the T-2 dispatcher ──


def test_issue63_p1_fused_league_never_creates_durable_t2_work(operations):
    """P1-1 (creation filter): persist_future_t2_directives drops T-2
    directives for fused/no-trade leagues — no row, no claim budget, no
    research burn. Non-fused siblings persist normally and carry their
    competition in the durable finding so a later fuse can short-circuit
    them in reconcile."""
    kickoff = NOW + timedelta(hours=6)
    fused = build_t2_directive("wf-1", "m022", kickoff)
    healthy = build_t2_directive("wf-1", "m023", kickoff)

    persisted = persist_future_t2_directives(
        operations,
        (fused, healthy),
        now=NOW,
        competition_by_market={"m022": "kor", "m023": "epl"},
        no_trade_competitions=frozenset({"kor"}),
    )

    assert persisted == (automation_run_id(healthy),)
    rows = operations.conn.execute(
        "SELECT scope_key, finding_json FROM automation_runs"
    ).fetchall()
    assert [row["scope_key"] for row in rows] == ["m023"]
    finding = json.loads(str(rows[0]["finding_json"]))
    assert finding["competition"] == "epl"


def _forge_scanned_manifest_stage(operations, tmp_manifest_path, market_id, competition):
    """Insert a real completed `scanned` stage attempt whose output points
    at a candidates manifest file — the exact durable shape the service
    writes, so legacy-row classification exercises the real lookup."""
    operations.conn.execute(
        """
        INSERT INTO workflow_stage_attempts(
          workflow_id, stage, attempt, input_fingerprint, status,
          started_at, completed_at, output_json, error
        ) VALUES ('wf-1', 'scanned', 1, 'fg-test', 'completed', ?, ?, ?, NULL)
        """,
        (
            NOW.isoformat(),
            NOW.isoformat(),
            json.dumps({"candidates_json": str(tmp_manifest_path)}),
        ),
    )
    operations.conn.commit()


def test_issue63_p1_fused_after_persist_short_circuits_before_claim(
    operations, tmp_path
):
    """P1-1 (reconcile short-circuit, R2 review P1-4 legacy shape): a
    durable row persisted BEFORE this PR (no `competition` field in its
    finding) for a league that has since fused is classified via the
    workflow's real scanned candidates manifest, backfilled, and
    terminally skipped by the dispatcher tick — completed with an
    explicit league_no_trade_skip reason, BEFORE any claim/lease/research:
    no claim budget consumed, no zombie row left, idempotent."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "m021", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)
    manifest = tmp_path / "candidates.json"
    manifest.write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate_key": "m021",
                        "market_id": "m021",
                        "competition": "kor",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    _forge_scanned_manifest_stage(operations, manifest, "m021", "kor")

    result = dispatch_due_t2_work(
        operations,
        now=scheduled_for + timedelta(minutes=5),
        no_trade_competitions=frozenset({"kor"}),
    )

    assert result.claimed == ()  # no claim, no research
    assert result.missed == ()
    assert run_id in result.reconciled  # terminally reconciled
    row = operations.conn.execute(
        "SELECT status, claim_count, started_at, lease_expires_at, "
        "completed_at, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "completed"
    assert int(row["claim_count"]) == 0  # no claim budget consumed
    assert row["started_at"] is None
    assert row["lease_expires_at"] is None
    assert row["completed_at"] is not None
    finding = json.loads(str(row["finding_json"]))
    assert finding["reason"] == "league_no_trade_skip"
    assert finding["competition"] == "kor"  # backfilled durably

    # Idempotent: a second tick re-skips nothing and still claims nothing.
    second = dispatch_due_t2_work(
        operations,
        now=scheduled_for + timedelta(minutes=20),
        no_trade_competitions=frozenset({"kor"}),
    )
    assert second.claimed == ()
    assert second.reconciled == ()


def test_issue63_p1_legacy_row_without_manifest_stays_claimable(operations):
    """R2 review P1-4: a legacy row with NO competition field and NO
    resolvable manifest is never silently vetoed — it stays claimable
    (conservative for throughput; the fuse only applies to rows it can
    positively classify)."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "m024", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    claim = claim_due_t2_work(
        operations,
        now=scheduled_for + timedelta(minutes=5),
        no_trade_competitions=frozenset({"kor"}),
    )
    assert [job.run_id for job in claim.claimed] == [run_id]


def test_issue63_p1_standalone_claim_passes_over_fused_row(operations):
    """P1-1 (claim-side belt-and-braces): a row persisted WITH its
    competition (post-PR shape) for a fused league is filtered out of
    the claim query in SQL — never claimed, never occupying a batch
    slot; a non-fused sibling in the same table is still claimable."""
    kickoff = NOW + timedelta(hours=6)
    scheduled_for = kickoff - timedelta(hours=2)
    fused = build_t2_directive("wf-1", "m022", kickoff)
    healthy = build_t2_directive("wf-1", "m023", kickoff)
    persist_future_t2_directives(
        operations,
        (fused, healthy),
        now=NOW,
        competition_by_market={"m022": "kor", "m023": "epl"},
    )

    claim = claim_due_t2_work(
        operations,
        now=scheduled_for + timedelta(minutes=5),
        no_trade_competitions=frozenset({"kor"}),
    )
    assert [job.market_id for job in claim.claimed] == ["m023"]

    row = operations.conn.execute(
        "SELECT status, claim_count FROM automation_runs "
        "WHERE scope_key = 'm022'"
    ).fetchone()
    assert row["status"] == "scheduled"
    assert int(row["claim_count"]) == 0


# ── Issue #63 P1-2: a terminal candidate stops the session with a reason ──


def test_issue63_p1_terminal_candidate_stops_with_explicit_reason(operations):
    """P1-2: the candidate-scoped daily-run signal (what the t2-dispatch
    Agent consumes from the daily-run payload) returns stop + terminal
    reason for EVERY terminal outcome of the CURRENT candidate — even
    while sibling candidates are still pending (the batch-level wait_t2
    view must never cause a rerun of a finished candidate). Only a
    running ladder continues."""
    from trader.automation import t2_occurrence_outcome

    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "market-1", kickoff)
    directive = build_t2_directive("wf-1", "market-1", kickoff)

    def outcome():
        return t2_occurrence_outcome(
            operations, workflow_id="wf-1", market_id="market-1"
        )

    # Missing row fails conservative.
    assert t2_occurrence_outcome(
        operations, workflow_id="wf-1", market_id="no-such-market"
    ) == ("stop", "automation_row_missing")

    # Running ladder: the candidate itself still has a legal next step.
    claim_due_t2_work(operations, now=kickoff - timedelta(hours=2))
    assert outcome() == ("continue", "candidate_ladder_in_progress")

    # The sibling stays pending throughout (same workflow, later row):
    # market-1's terminal signal must not depend on the batch view.
    _persist_scheduled_market(operations, "market-2", kickoff)

    # NO_TRADE-style successful terminal: stop + explicit reason, even
    # though sibling market-2 is still scheduled.
    record_automation_result(
        operations,
        run_id=run_id,
        directive=directive,
        status="completed",
        finding={"required_action": "none", "reason": "no_trade"},
        now=kickoff - timedelta(hours=1, minutes=30),
    )
    assert outcome() == ("stop", "no_trade")

    # Fail-closed missed: stop + STATUS-DERIVED terminal reason — a
    # stale non-terminal required_action (wait_t2) must never be echoed
    # for a terminal row (R2 review P1-3).
    missed = _persist_scheduled_market(operations, "market-3", kickoff)
    record_automation_result(
        operations,
        run_id=missed,
        directive=build_t2_directive("wf-1", "market-3", kickoff),
        status="missed",
        finding={"required_action": "wait_t2"},
        now=kickoff - timedelta(minutes=30),
    )
    assert t2_occurrence_outcome(
        operations, workflow_id="wf-1", market_id="market-3"
    ) == ("stop", "terminal_missed")

    # Deterministic failed: stop + status-derived reason.
    failed = _persist_scheduled_market(operations, "market-4", kickoff)
    record_automation_result(
        operations,
        run_id=failed,
        directive=build_t2_directive("wf-1", "market-4", kickoff),
        status="failed",
        finding={},
        now=kickoff - timedelta(minutes=25),
    )
    assert t2_occurrence_outcome(
        operations, workflow_id="wf-1", market_id="market-4"
    ) == ("stop", "terminal_failed")


# ── Issue #63 R2 (review 4967409331): P0-2 live-lease + P0-1 authority ──


def test_issue63_r2_fuse_reconcile_never_steals_live_running_lease(operations):
    """R2 review P0-2: a fused-league policy change while the durable row
    is `running` under ANOTHER WORKER's unexpired dispatcher lease must
    NOT be terminalized by reconcile — the row, its lease, and its claim
    accounting stay untouched (#55 lease ownership semantics)."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "m021", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)
    # Simulate another worker's live claim: running + future lease.
    operations.conn.execute(
        """
        UPDATE automation_runs
        SET status = 'running', claim_count = 1, claimed_at = ?,
            lease_expires_at = ?, started_at = ?
        WHERE id = ?
        """,
        (
            scheduled_for.isoformat(),
            (scheduled_for + timedelta(minutes=60)).isoformat(),
            scheduled_for.isoformat(),
            run_id,
        ),
    )
    operations.conn.commit()

    reconciled = reconcile_t2_occurrences(
        operations,
        now=scheduled_for + timedelta(minutes=5),
        no_trade_competitions=frozenset({"kor"}),
    )

    assert reconciled == ()  # not touched, not fuse-skipped
    row = operations.conn.execute(
        "SELECT status, claim_count, lease_expires_at FROM automation_runs "
        "WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "running"
    assert int(row["claim_count"]) == 1
    assert row["lease_expires_at"] is not None


def test_issue63_r2_fuse_authority_has_expiry_semantics(tmp_path):
    """R2 review P0-1: the fuse policy is derived from the authoritative
    AUTO_TUNING_RULES fuse table WITH expiry — before the 熔断到期 date
    the league is fused, after it the league is automatically tradeable
    again (no manual config edit), and a future fuse edit in the file is
    observed by the next invocation without any second copy."""
    from trader.fuse import load_fused_competitions

    rules = tmp_path / "AUTO_TUNING_RULES.md"
    rules.write_text(
        "# 规则\n\n## 🚫 联赛熔断（自动 veto）\n\n"
        "| 联赛 | 状态 | 连续错误 | 熔断到期 | 触发原因 |\n"
        "|---|---|---|---|---|\n"
        "| K联赛 | 🔴 熔断中 | 3 | 2026-08-20 | 连续3场错误 |\n"
        "| 巴甲 | 正常 | 0 | - | - |\n",
        encoding="utf-8",
    )
    before = datetime(2026, 8, 19, 12, tzinfo=UTC)
    after = datetime(2026, 8, 21, 12, tzinfo=UTC)

    # Before expiry (inclusive of the expiry day, Beijing): fused.
    assert load_fused_competitions(rules, now=before) == frozenset({"kor"})
    # On the expiry day itself (UTC morning = Beijing same day): fused.
    assert load_fused_competitions(
        rules, now=datetime(2026, 8, 20, 4, tzinfo=UTC)
    ) == frozenset({"kor"})
    # After expiry: automatically tradeable again, no manual edit.
    assert load_fused_competitions(rules, now=after) == frozenset()

    # A future fuse edit by the review cron is observed on the next
    # invocation — no second hand-maintained copy anywhere.
    rules.write_text(
        "# 规则\n\n## 🚫 联赛熔断（自动 veto）\n\n"
        "| 联赛 | 状态 | 连续错误 | 熔断到期 | 触发原因 |\n"
        "|---|---|---|---|---|\n"
        "| K联赛 | 🔴 熔断中 | 3 | 2026-09-20 | 连续3场错误 |\n"
        "| 巴甲 | 🔴 熔断中 | 3 | 2026-09-01 | 连续3场错误 |\n",
        encoding="utf-8",
    )
    assert load_fused_competitions(rules, now=after) == frozenset(
        {"kor", "bra"}
    )


def test_issue63_r2_fuse_missing_rules_file_fails_open(tmp_path):
    """A missing/unreadable rules file yields an empty fuse set — the
    pre-#63 dispatcher behaviour, never a hard failure."""
    from trader.fuse import load_fused_competitions

    assert (
        load_fused_competitions(
            tmp_path / "no-such-file.md", now=datetime(2026, 8, 19, tzinfo=UTC)
        )
        == frozenset()
    )


def test_issue63_r2_repo_authority_file_parses(tmp_path):
    """The repository's REAL AUTO_TUNING_RULES.md parses through the
    authority path with fixed clocks.

    CI-fix (PR #106 / issue #63 R2 follow-up): the original test also
    hard-asserted the LIVE file still carried the 2026-08-20 K-league
    fuse row — but the daily tuning loop legitimately rewrites that
    file (2026-08-26 K-league fuse RELEASE flipped the row to
    "正常（已解除）"), turning every CI run red without any code
    change. Content semantics (fused during expiry window / not
    after) now live on a controlled fixture copy; the real-file check
    is downgraded to "parses deterministically, never raises".
    """
    from trader.fuse import DEFAULT_FUSE_RULES_PATH, load_fused_competitions

    # The REAL authority file must parse through the authority path
    # without error for fixed clocks (parse sanity, state-agnostic).
    load_fused_competitions(
        DEFAULT_FUSE_RULES_PATH, now=datetime(2026, 8, 19, tzinfo=UTC)
    )

    # Historical during/after semantics on a controlled fixture copy
    # (mirrors the 2026-08-13 → 2026-08-20 K-league fuse row).
    fixture = tmp_path / "AUTO_TUNING_RULES.md"
    fixture.write_text(
        "# AUTO_TUNING_RULES\n\n"
        "## 🚫 联赛熔断（自动 veto）\n\n"
        "| 联赛 | 状态 | 连续错误 | 熔断到期 | 触发原因 |\n"
        "|---|---|---|---|---|\n"
        "| K联赛 | 熔断中 | 3 | 2026-08-20 | 连续3错 |\n",
        encoding="utf-8",
    )
    fused_during = load_fused_competitions(
        fixture, now=datetime(2026, 8, 19, tzinfo=UTC)
    )
    assert "kor" in fused_during
    after = load_fused_competitions(
        fixture, now=datetime(2026, 8, 21, tzinfo=UTC)
    )
    assert "kor" not in after


# ── Issue #63 R2 review 4967585970: expired-lease legacy + auto-execute ──


def test_issue63_r3_legacy_expired_lease_fused_row_not_reclaimed_same_tick(
    operations, tmp_path
):
    """R2 review P1-2: a REAL pre-PR legacy row (no `competition` field)
    in `running` with an EXPIRED lease whose league is fused must be
    fuse-skipped terminally by the reconcile inside dispatch_due_t2_work
    — the SAME tick's claim pass must NOT re-claim it (claim_count does
    not increase, no research burn), and the row ends in the fused
    terminal state."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist_scheduled_market(operations, "m021", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)
    # Forge the legacy expired-lease running shape (pre-PR: no
    # competition in finding).
    operations.conn.execute(
        """
        UPDATE automation_runs
        SET status = 'running', claim_count = 1, claimed_at = ?,
            lease_expires_at = ?, started_at = ?
        WHERE id = ?
        """,
        (
            (scheduled_for - timedelta(minutes=60)).isoformat(),
            (scheduled_for - timedelta(minutes=30)).isoformat(),
            (scheduled_for - timedelta(minutes=60)).isoformat(),
            run_id,
        ),
    )
    operations.conn.commit()
    manifest = tmp_path / "candidates.json"
    manifest.write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate_key": "m021",
                        "market_id": "m021",
                        "competition": "kor",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    _forge_scanned_manifest_stage(operations, manifest, "m021", "kor")

    result = dispatch_due_t2_work(
        operations,
        now=scheduled_for,
        no_trade_competitions=frozenset({"kor"}),
    )

    assert result.claimed == ()  # never re-claimed in the same tick
    assert run_id in result.reconciled
    row = operations.conn.execute(
        "SELECT status, claim_count, finding_json FROM automation_runs "
        "WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "completed"  # fused terminal state
    assert int(row["claim_count"]) == 1  # NOT bumped by a re-claim
    finding = json.loads(str(row["finding_json"]))
    assert finding["reason"] == "league_no_trade_skip"
    assert finding["competition"] == "kor"


def _hermetic_live():
    """#377: hermetic live-gateway builder.

    The harnesses below patch ``cli.AutoExecutionService`` with fakes, but
    ``app.daily_auto_execute`` still evaluates ``self._approval_service()``
    which builds an ``ExecutionService(..., app.live)`` — evaluating the
    ``live`` property calls the REAL ``build_live_gateway_from_env()`` and
    derives CLOB credentials over the network. On a CI runner without
    outbound access to Polymarket that raises
    ``CredentialInitializationError``. A trivial object keeps these
    automation-contract tests network-free; the faked execution services
    never touch it.
    """
    return SimpleNamespace()


def test_issue63_r3_auto_execute_clean_terminal_stops_session(
    tmp_path, monkeypatch
):
    # Hermetic (issue #87): the auto-execute path builds the live
    # gateway eagerly; inject FAKE credentials so this test never
    # depends on a real environment (same pattern as test_polymarket_live).
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "11" * 32)  # valid-hex fake key
    monkeypatch.setenv("POLYMARKET_FUNDER_ADDRESS", "0x0000000000000000000000000000000000000001")
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "0")
    """R2 review P1-1: in a REAL auto-enabled flow with a sibling
    pending, after a clean auto execution (submitted + synchronized) the
    current occurrence's output must STOP the session —
    session_action=stop, continue_dispatch=false, terminal reason — and
    the sibling's claim_count must remain untouched until the next
    fixed tick. The durable sibling state comes from a real dispatcher
    workflow driven through HardenedFakeActions; the auto execution
    path is exercised through the real CodexTraderApp layer with the
    execution service faked at its seam (same pattern as
    test_end_to_end)."""
    from types import SimpleNamespace

    import trader.cli as cli
    from test_operations import (
        DailyOperationsService,
        HardenedFakeActions,
        _write_research,
    )
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.automation import dispatch_due_t2_work
    from trader.cli import CodexTraderApp
    from trader.models import ExecutionMode

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", kickoff),
            ("m002", "market-2", kickoff + timedelta(minutes=30)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(workflow_id, now=NOW)

    # Claim + drive market-1 to its approve_trade snapshot (the exact
    # gate daily-auto-execute requires), via the real resume ladder.
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    candidate_key = service.candidate_key_for_market(workflow_id, "market-1")
    gated = None
    for _ in range(5):
        gated = service.resume(
            workflow_id,
            now=scheduled_for,
            candidate_key=candidate_key,
            background=True,
        )
        if gated.required_action != "research_t2":
            break
        _write_research(actions, candidate_key, phase="T2")
    assert gated is not None and gated.required_action == "approve_trade"

    # Real app, auto mode: fake only the execution service seam; the
    # CLI session-signal layer under test is fully real.
    app = CodexTraderApp(
        config_path=_auto_enabled_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: scheduled_for,
        live_builder=_hermetic_live,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class FakeAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            assert now.tzinfo is not None
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-1",
                remote_status="live",
            )

    monkeypatch.setattr(cli, "AutoExecutionService", FakeAutoExecutionService)
    # The app has no live/public adapters in this harness; the real
    # app.sync() path is covered by test_end_to_end — stub the seam.
    monkeypatch.setattr(app, "sync", lambda: "synced open_orders=0")
    # Issue #127 R3 review P0-4: the tail inherits the ORIGINAL claim
    # token from the dispatched candidate command.
    from trader.automation import automation_run_id

    directive = service._t2_directive(workflow_id, candidate_key)
    run_id = automation_run_id(directive)
    claimed_row = storage.conn.execute(
        "SELECT claimed_at FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    payload = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id="market-1",
        claim_token=f"{run_id}:{claimed_row['claimed_at']}",
    )

    # The clean submitted+synchronized terminal STOPS the session (#63
    # candidate-scoped contract) — same-session sibling chaining retired.
    assert payload["session_action"] == "stop"
    assert payload["continue_dispatch"] is False
    clean = (
        payload.get("status") != "submitted_unverified"
        and payload.get("remote_order_id") is not None
    )
    assert clean
    assert payload["session_reason"] == "terminal_completed"

    # The pending sibling was never touched in this session.
    sibling = storage.conn.execute(
        "SELECT status, claim_count FROM automation_runs "
        "WHERE scope_key = 'market-2'"
    ).fetchone()
    assert sibling["status"] == "scheduled"
    assert int(sibling["claim_count"]) == 0
    storage.close()


def _auto_enabled_config(tmp_path):
    path = tmp_path / "auto-config.toml"
    path.write_text(
        """
        [risk]
        per_match_fraction = "0.02"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "auto"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    return path


def test_issue63_p2_tick_elapsed_seconds_field_exists(tmp_path):
    """P2-1: t2-dispatch CLI output includes a REAL tick_elapsed_seconds
    derived from the claimed row's authoritative claimed_at (R1 review
    P0-1) — not a constant placeholder."""
    from trader.cli import CodexTraderApp
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    # Claim at t0; verify the claimed job carries claimed_at = t0.
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert tick.claimed and tick.claimed[0].claimed_at == scheduled_for
    app = CodexTraderApp(
        config_path=_auto_config_for_p2(tmp_path),
        db_path=tmp_path / "trader.db",
        wall_clock=lambda: scheduled_for + timedelta(seconds=30),
    )
    payload = app.t2_dispatch(now_tick=True, inspect_only=False, now=scheduled_for)
    # Empty claim pass this tick (already claimed above): elapsed 0.0;
    # the REAL elapsed surface is the claimed job + daily-run gate,
    # covered by the defer/sufficient regressions below.
    assert payload["tick_elapsed_seconds"] == 0.0
    storage.close()


def test_issue63_p2_budget_defer_requeues_and_next_tick_reclaims(tmp_path):
    """P2-1 R1 review P0-3 production-path regression: claim -> advance
    clock beyond the heavy-research start threshold (elapsed > 180s, i.e.
    remaining < 720s) -> candidate's next step is heavy research
    (research_t2) -> daily-run defers WITHOUT starting research: the
    durable row is requeued scheduled with lease cleared, claim_count
    preserved, session_reason=budget_deferred; the research checkpoint
    stays intact; the NEXT fixed tick reclaims the same candidate."""
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)

    # Claim at t0: claim_count -> 1, running with a live lease.
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    token = _claim_token_of(tick)

    # Advance past the threshold: 900 - 720 = 180s. At elapsed=200s the
    # remaining budget (700s) cannot fit one heavy research step.
    beyond = scheduled_for + timedelta(seconds=200)
    app = CodexTraderApp(
        config_path=_auto_config_for_p2(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: beyond,
    )
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    # Budget defer: machine-readable stop, no heavy research started.
    assert payload["session_action"] == "stop"
    assert payload["continue_dispatch"] is False
    assert payload["session_reason"] == "budget_deferred"
    assert payload["tick_elapsed_seconds"] == 200.0
    assert payload["tick_budget_remaining_seconds"] == 700.0

    row = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, claim_count, finding_json "
        "FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None
    assert row["lease_expires_at"] is None
    assert int(row["claim_count"]) == 1  # preserved, not reset
    assert json.loads(row["finding_json"])["reason"] == "budget_deferred"
    # The T-24 research checkpoint from the earlier ladder stays intact.
    assert _write_research_checkpoint_intact(actions, "m001")

    # NEXT fixed 15-minute tick reclaims the same candidate (still
    # inside the usable window: kickoff - 60s >> scheduled_for + 900s).
    next_tick = dispatch_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=15)
    )
    assert [job.market_id for job in next_tick.claimed] == ["market-1"]
    row2 = storage.conn.execute(
        "SELECT status, claim_count FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row2["status"] == "running"
    assert int(row2["claim_count"]) == 2
    storage.close()


def test_issue63_p2_budget_sufficient_proceeds_normally(tmp_path):
    """P2-1 threshold semantics (R1 review P0-2): with enough remaining
    budget (elapsed=60s -> remaining=840s >= 720s) the heavy research
    step proceeds normally — session continues the ladder, no defer."""
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    token = _claim_token_of(tick)

    within = scheduled_for + timedelta(seconds=60)
    app = CodexTraderApp(
        config_path=_auto_config_for_p2(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: within,
    )
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    # Enough budget: the ladder continues (research next step).
    assert payload["session_action"] == "continue"
    assert payload["session_reason"] == "candidate_ladder_in_progress"
    assert payload["tick_budget_remaining_seconds"] == 840.0
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row["status"] == "running"
    storage.close()


def _auto_config_for_p2(tmp_path):
    from test_end_to_end import _daily_config

    return _daily_config(tmp_path)


def _claim_token_of(tick):
    """Extract the handoff claim token embedded in a claimed job's
    command (R4: tests replay the REAL production command)."""
    return tick.claimed[0].command.split("--claim-token ", 1)[1].split()[0]


def _write_research_checkpoint_intact(actions, candidate_key) -> bool:
    folder = actions.run_dir / "research"
    return (folder / f"{candidate_key}.json").exists()

def test_issue63_p2_boundary_just_enough_budget_starts_research(tmp_path):
    """R2 review P1-2 boundary: remaining == 720 + 120 (finalize
    reserve) is JUST ENOUGH — the heavy step starts, ladder continues."""
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=(("m001", "market-1", kickoff),)
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    token = _claim_token_of(tick)

    # elapsed=60s -> remaining=840 == 720+120: start boundary inclusive.
    within = scheduled_for + timedelta(seconds=60)
    app = CodexTraderApp(
        config_path=_auto_config_for_p2(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: within,
    )
    payload = app.daily_run(
        workflow_id=created.workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert payload["session_action"] == "continue"
    assert payload["tick_budget_remaining_seconds"] == 840.0
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row["status"] == "running"
    storage.close()


def test_issue63_p2_boundary_just_insufficient_budget_defers(tmp_path):
    """R2 review P1-2 boundary: remaining one second BELOW the
    threshold (839s < 720+120) defers — the finalize reserve is part of
    the start decision, not optional slack."""
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=(("m001", "market-1", kickoff),)
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    token = _claim_token_of(tick)

    # elapsed=61s -> remaining=839 < 840: defer.
    just_under = scheduled_for + timedelta(seconds=61)
    app = CodexTraderApp(
        config_path=_auto_config_for_p2(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: just_under,
    )
    payload = app.daily_run(
        workflow_id=created.workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert payload["session_action"] == "stop"
    assert payload["session_reason"] == "budget_deferred"
    row = storage.conn.execute(
        "SELECT status, claimed_at FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None
    storage.close()


def test_issue63_p2_stale_worker_cannot_release_newer_lease(tmp_path):
    """R2 review P0-1 regression: claim A -> A's lease expires -> row is
    rearmed and RECLAIMED by a newer tick as claim B -> stale A tries
    budget-defer with its OLD claim identity -> CAS misses, B remains
    running with B's own lease/claim_count untouched, and the stale
    worker's payload derives the authoritative outcome instead of
    reporting budget_deferred."""
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=(("m001", "market-1", kickoff),)
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)

    # Claim A at t0.
    tick_a = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick_a.claimed] == ["market-1"]
    claim_a_row = storage.conn.execute(
        "SELECT id, claimed_at FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()

    # A's 60-minute lease expires; reconcile rearms the row; a later
    # tick reclaims it as claim B with a NEW claimed_at.
    later = scheduled_for + timedelta(minutes=75)
    reconcile_t2_occurrences(operations, now=later)
    tick_b = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick_b.claimed] == ["market-1"]
    claim_b_row = storage.conn.execute(
        "SELECT id, status, claimed_at, claim_count FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert claim_b_row["status"] == "running"
    assert claim_b_row["claimed_at"] != claim_a_row["claimed_at"]
    assert int(claim_b_row["claim_count"]) == 2

    # Stale worker A (still holding its OLD claim identity) attempts a
    # budget-defer: the ownership CAS must miss.
    stale = requeue_budget_deferred_t2_occurrence(
        operations,
        workflow_id=workflow_id,
        market_id="market-1",
        now=later + timedelta(seconds=200),
        run_id=str(claim_a_row["id"]),
        claimed_at=str(claim_a_row["claimed_at"]),
    )
    assert stale is None
    after = storage.conn.execute(
        "SELECT status, claimed_at, claim_count FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert after["status"] == "running"  # B's claim survives untouched
    assert after["claimed_at"] == claim_b_row["claimed_at"]
    assert int(after["claim_count"]) == 2
    storage.close()

def test_issue63_p2_stale_replayed_command_cannot_defer_newer_claim(tmp_path):
    """R3 review P0 production-path regression: the claim token is bound
    at t2-dispatch handoff and carried by the ORIGINAL candidate
    command. A stale worker A replays its original command (with A's
    token) after B reclaimed the row; the budget gate must CAS against
    A's token, MISS, and leave B's live lease untouched — never adopt
    B's identity rediscovered from the live row."""
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=(("m001", "market-1", kickoff),)
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)

    # Claim A: its command embeds A's claim token (run_id:claimed_at).
    tick_a = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick_a.claimed] == ["market-1"]
    command_a = tick_a.claimed[0].command
    token_a = command_a.split("--claim-token ", 1)[1].split()[0]
    assert token_a.startswith("t2-") and ":" in token_a

    # A stalls past its 60-minute lease; reconcile rearms; B reclaims.
    later = scheduled_for + timedelta(minutes=75)
    reconcile_t2_occurrences(operations, now=later)
    tick_b = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick_b.claimed] == ["market-1"]
    before = storage.conn.execute(
        "SELECT status, claimed_at, claim_count FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert before["status"] == "running"
    assert int(before["claim_count"]) == 2

    # Stale A replays its ORIGINAL command (A's token) at a moment when
    # the budget gate WOULD fire (elapsed past the 840s threshold
    # measured from B's claimed_at).
    replay_at = later + timedelta(seconds=200)
    app = CodexTraderApp(
        config_path=_auto_config_for_p2(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: replay_at,
    )
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token_a,
    )
    # R4: ownership is rejected BEFORE any resume — stale A stops with
    # claim_ownership_lost and never touched the candidate workflow.
    assert payload["session_action"] == "stop"
    assert payload["continue_dispatch"] is False
    assert payload["session_reason"] == "claim_ownership_lost"
    after = storage.conn.execute(
        "SELECT status, claimed_at, claim_count FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert after["status"] == "running"  # B's live lease survives
    assert after["claimed_at"] == before["claimed_at"]
    assert int(after["claim_count"]) == 2
    storage.close()

def test_issue63_p2_stale_token_rejected_while_row_requeued_scheduled(tmp_path):
    """R4 boundary: after budget-defer/requeue (or a #49 retry-later),
    the row sits ``scheduled`` with the lease cleared while awaiting a
    NEWER worker's claim. A stale worker replaying its old token must be
    rejected (claim_ownership_lost) — the reclaim belongs to the next
    fixed tick, never to the stale session."""
    from trader.automation import validate_t2_claim_token
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=(("m001", "market-1", kickoff),)
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    token = _claim_token_of(tick)

    # Simulate the durable requeue (budget-defer or retry-later): the
    # row returns to scheduled with the lease cleared.
    storage.conn.execute(
        "UPDATE automation_runs SET status = 'scheduled', claimed_at = NULL, "
        "lease_expires_at = NULL WHERE scope_key = 'market-1'"
    )
    storage.conn.commit()

    assert not validate_t2_claim_token(
        operations,
        workflow_id=created.workflow_id,
        market_id="market-1",
        claim_token=token,
    )
    storage.close()

def test_i127_p03_presubmission_failure_returns_to_durable_t2_retry(
    tmp_path, monkeypatch
):
    """Issue #127 R2 review P0-3 — REAL automation_runs integration.

    approve_trade (auto-enabled) must NOT terminalize the durable T-2 row;
    a daily-auto-execute PreSubmissionFailure must requeue the SAME row
    back to reclaimable scheduled work (#55 backoff/failure_count), and
    the next dispatcher tick must reclaim it; a later successful retry
    terminalizes the row completed."""
    from types import SimpleNamespace

    import trader.cli as cli
    from test_operations import (
        DailyOperationsService,
        HardenedFakeActions,
        _write_research,
    )
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.automation import automation_run_id, dispatch_due_t2_work
    from trader.cli import CodexTraderApp
    from trader.execution import PreSubmissionFailure
    from trader.models import ExecutionMode

    # Hermetic (issue #87): the auto-execute path builds the live gateway
    # eagerly; inject FAKE credentials (same pattern as the #63 test).
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "11" * 32)
    monkeypatch.setenv(
        "POLYMARKET_FUNDER_ADDRESS",
        "0x0000000000000000000000000000000000000001",
    )
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "0")

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions, auto_execute=True)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)

    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    candidate_key = service.candidate_key_for_market(workflow_id, "market-1")
    gated = None
    for _ in range(5):
        gated = service.resume(
            workflow_id,
            now=scheduled_for,
            candidate_key=candidate_key,
            background=True,
        )
        if gated.required_action != "research_t2":
            break
        _write_research(actions, candidate_key, phase="T2")
    assert gated is not None and gated.required_action == "approve_trade"

    # P0-3 core assertion 1: the auto-enabled approval gate leaves the
    # durable T-2 row NON-terminal — the auto-execute tail owns it.
    directive = service._t2_directive(workflow_id, candidate_key)
    run_id = automation_run_id(directive)
    row = storage.conn.execute(
        "SELECT status, claimed_at FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "running"
    # R3 P0-4: the auto-execute tail inherits the ORIGINAL claim token
    # from the dispatched candidate command (run_id:claimed_at).
    claim_token = f"{run_id}:{row['claimed_at']}"

    app = CodexTraderApp(
        config_path=_auto_enabled_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: scheduled_for,
        live_builder=_hermetic_live,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class FailingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            raise PreSubmissionFailure(
                "pre-submission failure: post_prepared_gtd was not attempted"
            )

    monkeypatch.setattr(
        cli, "AutoExecutionService", FailingAutoExecutionService
    )
    with pytest.raises(PreSubmissionFailure):
        app.daily_auto_execute(
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=claim_token,
        )

    # P0-3 core assertion 2: the SAME durable row is requeued as
    # reclaimable scheduled work (claim released, failure_count bumped,
    # retry-not-before gate armed) — not terminalized, not lost.
    row = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, failure_count, "
        "finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None
    assert row["lease_expires_at"] is None
    assert int(row["failure_count"]) >= 1
    assert json.loads(row["finding_json"]).get("auto_execute_pre_submit_retry")

    # P0-3 core assertion 3: the next dispatcher tick (past the minimal
    # same-tick backoff) RECLAIMS the same logical occurrence — the
    # trade is not silently lost; the T-2 durable retry authority owns it.
    later = scheduled_for + timedelta(minutes=15)
    tick = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    gated = service.resume(
        workflow_id, now=later, candidate_key=candidate_key, background=True
    )
    assert gated.required_action == "approve_trade"
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "running"

    # P0-3 core assertion 4: a later successful retry terminalizes the
    # tail completed on the same row.
    class SucceedingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-1",
                remote_status="live",
            )

    monkeypatch.setattr(
        app, "sync", lambda: "synced open_orders=0"
    )
    monkeypatch.setattr(
        cli, "AutoExecutionService", SucceedingAutoExecutionService
    )
    # R3 P0-4: worker B reclaimed the row after the requeue — the retry
    # must present B's OWN token (the new claim stamp), never A's stale
    # token from the pre-requeue claim.
    retry_row = storage.conn.execute(
        "SELECT claimed_at FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    payload = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id="market-1",
        claim_token=f"{run_id}:{retry_row['claimed_at']}",
    )
    assert payload["remote_order_id"] == "remote-1"
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "completed"
    storage.close()


def _i127_r3_drive_to_approval(tmp_path, monkeypatch, auto_execute=True):
    """Issue #127 R3 test harness: drive a real dispatcher workflow to
    its approve_trade gate and return the handles both P0-4 and P0-5
    regressions assert against (same ladder as the P0-3 test)."""
    from types import SimpleNamespace

    import trader.cli as cli  # noqa: F401  (seam for callers to patch)
    from test_operations import (
        DailyOperationsService,
        HardenedFakeActions,
        _write_research,
    )
    from trader.automation import automation_run_id, dispatch_due_t2_work
    from trader.cli import CodexTraderApp
    from trader.models import ExecutionMode

    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "11" * 32)
    monkeypatch.setenv(
        "POLYMARKET_FUNDER_ADDRESS",
        "0x0000000000000000000000000000000000000001",
    )
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "0")

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions, auto_execute=auto_execute)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)

    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    candidate_key = service.candidate_key_for_market(workflow_id, "market-1")
    gated = None
    for _ in range(5):
        gated = service.resume(
            workflow_id,
            now=scheduled_for,
            candidate_key=candidate_key,
            background=True,
        )
        if gated.required_action != "research_t2":
            break
        _write_research(actions, candidate_key, phase="T2")
    assert gated is not None and gated.required_action == "approve_trade"

    directive = service._t2_directive(workflow_id, candidate_key)
    run_id = automation_run_id(directive)
    row = storage.conn.execute(
        "SELECT status, claimed_at FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "running"

    app = CodexTraderApp(
        config_path=_auto_enabled_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: scheduled_for,
        live_builder=_hermetic_live,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True
    return {
        "storage": storage,
        "operations": operations,
        "service": service,
        "actions": actions,
        "app": app,
        "workflow_id": workflow_id,
        "run_id": run_id,
        "claim_token": f"{run_id}:{row['claimed_at']}",
        "scheduled_for": scheduled_for,
        "candidate_key": candidate_key,
    }


def test_i127_r3_p04_stale_worker_token_never_mutates_new_owner(tmp_path, monkeypatch):
    """R3 review P0-4: worker A's lease expires, the dispatcher requeues
    and worker B reclaims the occurrence. A's replayed call with its OLD
    token must (a) perform zero remote mutation (execute never runs),
    (b) leave B's row exactly as-is — claimed_at, lease, status, and no
    retry-gate (network_retries) side effects — and (c) still let B's
    own token drive the tail to completion."""
    from types import SimpleNamespace

    import trader.cli as cli
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.automation import dispatch_due_t2_work

    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    operations = harness["operations"]
    service = harness["service"]
    app = harness["app"]
    workflow_id = harness["workflow_id"]
    run_id = harness["run_id"]
    stale_token = harness["claim_token"]
    candidate_key = harness["candidate_key"]
    scheduled_for = harness["scheduled_for"]

    # Worker A's lease (60min, T2_DISPATCH_LEASE_MINUTES) expires and
    # the next dispatcher tick reclaims the occurrence for worker B
    # with a NEW claim stamp (still inside the kickoff-60s usable
    # window: kickoff is scheduled_for + 2h).
    later = scheduled_for + timedelta(minutes=90)
    tick = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    b_row = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at FROM automation_runs "
        "WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert b_row["status"] == "running"
    b_stamp = b_row["claimed_at"]
    assert b_stamp is not None and f"{run_id}:{b_stamp}" != stale_token

    execute_calls = []

    class CountingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            execute_calls.append(workflow_id)
            raise AssertionError("stale token must never reach execute()")

    monkeypatch.setattr(cli, "AutoExecutionService", CountingAutoExecutionService)
    retries_before = storage.conn.execute(
        "SELECT COUNT(*) AS n FROM network_retries WHERE scope_key = ?",
        (run_id,),
    ).fetchone()["n"]

    payload = app.daily_auto_execute(
        workflow_id=workflow_id, market_id="market-1", claim_token=stale_token
    )

    assert payload["session_reason"] == "claim_ownership_lost"
    assert payload["remote_writes_allowed"] is False
    assert payload["session_action"] == "stop"
    assert execute_calls == []
    after = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at FROM automation_runs "
        "WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert after["status"] == "running"
    assert after["claimed_at"] == b_stamp
    assert after["lease_expires_at"] == b_row["lease_expires_at"]
    retries_after = storage.conn.execute(
        "SELECT COUNT(*) AS n FROM network_retries WHERE scope_key = ?",
        (run_id,),
    ).fetchone()["n"]
    assert retries_after == retries_before

    # Worker B's OWN token still drives the tail to completion.
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class SucceedingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            execute_calls.append(workflow_id)
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-b",
                remote_status="live",
            )

    monkeypatch.setattr(app, "sync", lambda: "synced open_orders=0")
    monkeypatch.setattr(cli, "AutoExecutionService", SucceedingAutoExecutionService)
    payload = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id="market-1",
        claim_token=f"{run_id}:{b_stamp}",
    )
    assert payload["remote_order_id"] == "remote-b"
    assert execute_calls == [workflow_id]
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "completed"
    storage.close()


@pytest.mark.parametrize(
    "status,expected_terminal",
    [
        ("MANUAL_REVIEW", "completed"),
        ("DISABLED", "failed"),
        ("REJECTED", "failed"),
        ("HALTED", "failed"),
    ],
)
def test_i127_r3_p05_no_submit_policy_outcome_is_terminal_not_zombie(
    tmp_path, monkeypatch, status, expected_terminal
):
    """R3 review P0-5: the tail's outcome table is TOTAL. A manual_review
    / disabled / rejected / halted policy result (no submission) must
    leave the durable row in a deterministic terminal state — never a
    `running` lease zombie after the session stopped."""
    from types import SimpleNamespace

    import trader.cli as cli
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )

    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    app = harness["app"]
    run_id = harness["run_id"]

    decision = AutoPolicyDecision(
        status=getattr(AutoDecisionStatus, status),
        reasons=("policy reason",),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class PolicyAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(
                    fingerprint="f" * 64, value={"fingerprint": "f" * 64}
                ),
                remote_order_id=None,
                remote_status=None,
            )

    monkeypatch.setattr(app, "sync", lambda: "synced open_orders=0")
    monkeypatch.setattr(cli, "AutoExecutionService", PolicyAutoExecutionService)
    payload = app.daily_auto_execute(
        workflow_id=harness["workflow_id"],
        market_id="market-1",
        claim_token=harness["claim_token"],
    )
    assert payload["remote_order_id"] is None
    assert payload["session_action"] == "stop"
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == expected_terminal
    assert row["status"] != "running"
    finding = json.loads(
        storage.conn.execute(
            "SELECT finding_json FROM automation_runs WHERE id = ?", (run_id,)
        ).fetchone()["finding_json"]
    )
    if expected_terminal == "failed":
        assert finding.get("auto_execute_terminal") == "no_submit_policy"
    else:
        assert finding.get("auto_execute_terminal") == "manual_review"
    storage.close()


def test_i127_r3_p05_unclassified_exception_never_leaves_running_zombie(
    tmp_path, monkeypatch
):
    """R3 review P0-5: an unclassified exception from the tail must also
    leave a deterministic durable state (fail-closed terminal) instead
    of stranding a `running` lease for lease-timeout reconcile."""
    import trader.cli as cli

    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    app = harness["app"]
    run_id = harness["run_id"]

    class ExplodingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            raise RuntimeError("unclassified tail failure")

    monkeypatch.setattr(cli, "AutoExecutionService", ExplodingAutoExecutionService)
    with pytest.raises(RuntimeError):
        app.daily_auto_execute(
            workflow_id=harness["workflow_id"],
            market_id="market-1",
            claim_token=harness["claim_token"],
        )
    row = storage.conn.execute(
        "SELECT status, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "failed"
    finding = json.loads(row["finding_json"])
    assert finding.get("auto_execute_terminal") == "unclassified_fail_closed"
    storage.close()


def test_i127_r4_p06_scheduled_row_rejects_tokenless_remote_execute(
    tmp_path, monkeypatch
):
    """R4 review P0-6: a requeued ``scheduled`` durable occurrence is NOT
    a tokenless authority. After claim A fails pre-submission and the row
    requeues, a tokenless daily-auto-execute (stale prompt / manual
    misfire / automation that dropped the token) must perform ZERO
    remote mutation, leave the scheduled row untouched, and only the
    next dispatcher claim B + B's own token may execute."""
    from types import SimpleNamespace

    import trader.cli as cli
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.automation import dispatch_due_t2_work
    from trader.execution import PreSubmissionFailure
    from test_operations import _write_research

    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    operations = harness["operations"]
    service = harness["service"]
    actions = harness["actions"]
    app = harness["app"]
    workflow_id = harness["workflow_id"]
    run_id = harness["run_id"]
    token_a = harness["claim_token"]
    candidate_key = harness["candidate_key"]
    scheduled_for = harness["scheduled_for"]

    class FailingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            raise PreSubmissionFailure("requeue trigger")

    monkeypatch.setattr(cli, "AutoExecutionService", FailingAutoExecutionService)
    with pytest.raises(PreSubmissionFailure):
        app.daily_auto_execute(
            workflow_id=workflow_id, market_id="market-1", claim_token=token_a
        )
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "scheduled"

    # P0-6 core: tokenless call against the scheduled occurrence is
    # rejected BEFORE any service mutation / remote write.
    execute_calls = []

    class CountingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            execute_calls.append(workflow_id)
            raise AssertionError("tokenless scheduled row must never reach execute()")

    monkeypatch.setattr(cli, "AutoExecutionService", CountingAutoExecutionService)
    retries_before = storage.conn.execute(
        "SELECT COUNT(*) AS n FROM network_retries WHERE scope_key = ?",
        (run_id,),
    ).fetchone()["n"]
    payload = app.daily_auto_execute(
        workflow_id=workflow_id, market_id="market-1", claim_token=None
    )
    assert payload["session_reason"] == "claim_ownership_lost"
    assert payload["remote_writes_allowed"] is False
    assert execute_calls == []
    after = storage.conn.execute(
        "SELECT status, claimed_at FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert after["status"] == "scheduled"
    assert after["claimed_at"] is None
    retries_after = storage.conn.execute(
        "SELECT COUNT(*) AS n FROM network_retries WHERE scope_key = ?",
        (run_id,),
    ).fetchone()["n"]
    assert retries_after == retries_before

    # The dispatcher claim B + B's own token still executes to completion.
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class SucceedingAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            execute_calls.append(workflow_id)
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(
                    fingerprint="f" * 64, value={"fingerprint": "f" * 64}
                ),
                remote_order_id="remote-b",
                remote_status="live",
            )

    monkeypatch.setattr(app, "sync", lambda: "synced open_orders=0")
    monkeypatch.setattr(cli, "AutoExecutionService", SucceedingAutoExecutionService)
    later = scheduled_for + timedelta(minutes=90)
    tick = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    b_stamp = storage.conn.execute(
        "SELECT claimed_at FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()["claimed_at"]
    for _ in range(5):
        gated = service.resume(
            workflow_id, now=later, candidate_key=candidate_key, background=True
        )
        if gated.required_action != "research_t2":
            break
        _write_research(actions, candidate_key, phase="T2")
    assert gated.required_action == "approve_trade"
    payload = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id="market-1",
        claim_token=f"{run_id}:{b_stamp}",
    )
    assert payload["remote_order_id"] == "remote-b"
    assert execute_calls == [workflow_id]
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "completed"
    storage.close()


def test_i127_r4_p07_config_disabled_finalizes_owned_tail(tmp_path, monkeypatch):
    """R4 review P0-7: the config-disabled exit runs inside the
    tail-owner scope — an owned running tail is terminalized failed
    (no_submit_policy), never left running for lease-timeout reconcile."""
    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    app = harness["app"]
    run_id = harness["run_id"]

    app.config.auto_trading.enabled = False
    payload = app.daily_auto_execute(
        workflow_id=harness["workflow_id"],
        market_id="market-1",
        claim_token=harness["claim_token"],
    )
    assert payload["session_reason"] == "auto_trading_disabled"
    assert payload["remote_writes_allowed"] is False
    row = storage.conn.execute(
        "SELECT status, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "failed"
    finding = json.loads(row["finding_json"])
    assert finding.get("auto_execute_terminal") == "no_submit_policy"
    assert finding.get("config_disabled") is True
    storage.close()


def test_i127_r4_p07_not_at_approval_gate_finalizes_owned_tail(
    tmp_path, monkeypatch
):
    """R4 review P0-7 + R5 review P0-8: a claimed running tail whose
    workflow has moved off the approval gate to a NON-TERMINAL action
    (research_t2) gets a cooperative requeue — running -> scheduled,
    lease released, failure_count preserved, no retry gate, zero remote
    mutation — and the next dispatcher tick reclaims it without needing
    the premature_completion repair path."""
    from types import SimpleNamespace

    from trader.automation import dispatch_due_t2_work, reconcile_t2_occurrences

    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    service = harness["service"]
    operations = harness["operations"]
    app = harness["app"]
    run_id = harness["run_id"]
    scheduled_for = harness["scheduled_for"]

    def fake_status(*_args, **_kwargs):
        return SimpleNamespace(
            required_action="research_t2",
            blockers=["moved on"],
            status=SimpleNamespace(value="running"),
            stage=SimpleNamespace(value="t2_research"),
        )

    monkeypatch.setattr(service, "status", fake_status)
    retries_before = storage.conn.execute(
        "SELECT COUNT(*) AS n FROM network_retries WHERE scope_key = ?",
        (run_id,),
    ).fetchone()["n"]
    payload = app.daily_auto_execute(
        workflow_id=harness["workflow_id"],
        market_id="market-1",
        claim_token=harness["claim_token"],
    )
    assert payload["session_reason"] == "not_at_approval_gate"
    assert payload["remote_writes_allowed"] is False
    assert payload["session_action"] == "stop"
    row = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, failure_count, "
        "finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    # R5 P0-8: cooperative requeue — non-terminal reclaimable state,
    # NOT completed/failed, no lease, budget untouched, no retry gate.
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None
    assert row["lease_expires_at"] is None
    assert int(row["failure_count"]) == 0
    finding = json.loads(row["finding_json"])
    assert finding.get("auto_execute_terminal") == "cooperative_requeue"
    assert finding.get("cooperative_requeue") is True
    retries_after = storage.conn.execute(
        "SELECT COUNT(*) AS n FROM network_retries WHERE scope_key = ?",
        (run_id,),
    ).fetchone()["n"]
    assert retries_after == retries_before

    # The normal flow needs NO premature_completion repair: reconcile
    # at the same instant finds nothing to re-arm.
    repaired = reconcile_t2_occurrences(operations, now=scheduled_for)
    assert run_id not in repaired

    # The next dispatcher tick reclaims the SAME occurrence.
    later = scheduled_for + timedelta(minutes=90)
    tick = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    reclaimed = storage.conn.execute(
        "SELECT status, claimed_at FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert reclaimed["status"] == "running"
    assert reclaimed["claimed_at"] is not None
    storage.close()


def test_i127_r4_p07_snapshot_missing_finalizes_owned_tail(tmp_path, monkeypatch):
    """R4 review P0-7: an unavailable approval snapshot is a
    deterministic fail-closed terminal for the owned running tail."""
    import trader.cli as cli
    from trader.execution import SafeOperatorError

    harness = _i127_r3_drive_to_approval(tmp_path, monkeypatch)
    storage = harness["storage"]
    app = harness["app"]
    run_id = harness["run_id"]

    monkeypatch.setattr(cli, "_validated_approval_context", lambda _workflow: None)
    with pytest.raises(SafeOperatorError):
        app.daily_auto_execute(
            workflow_id=harness["workflow_id"],
            market_id="market-1",
            claim_token=harness["claim_token"],
        )
    row = storage.conn.execute(
        "SELECT status, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    assert row["status"] == "failed"
    finding = json.loads(row["finding_json"])
    assert finding.get("auto_execute_terminal") == "auto_snapshot_unavailable"
    storage.close()


def test_pr259_t2_capture_isolated_per_job(operations, monkeypatch, tmp_path):
    """PR #259 P2: the T2 dispatch-capture loop must isolate EACH job —
    a poisoned/conflicting sidecar for the FIRST claimed job must never
    silently skip the capture of the remaining jobs in the same batch
    (the old whole-loop try/except let one DispatchCaptureConflictError
    abort every later job's capture). The failure is journaled per job."""
    import trader.replay.pipeline_hooks as ph

    calls: list[str] = []

    def _fake_capture(**kwargs):
        calls.append(kwargs["run_id"])
        if len(calls) == 1:
            raise ph.DispatchCaptureConflictError("poisoned first job")
        return tmp_path / "sidecars" / kwargs["run_id"]

    monkeypatch.setattr(ph, "persist_t2_dispatch_capture", _fake_capture)
    monkeypatch.setattr(ph, "_default_runs_dir", lambda: tmp_path / "runs")

    kickoff = NOW + timedelta(hours=6)
    _persist_scheduled_market(operations, "market-1", kickoff)
    _persist_scheduled_market(operations, "market-2", kickoff)
    claim = claim_due_t2_work(
        operations, now=NOW + timedelta(hours=4), batch_size=2
    )
    assert sorted(job.market_id for job in claim.claimed) == [
        "market-1",
        "market-2",
    ]
    # BOTH jobs were handed to the capture hook despite the first raise
    assert calls == [claim.claimed[0].run_id, claim.claimed[1].run_id]
    # the first job's failure is durably journaled (per job)
    failures = ph.read_capture_failures(
        tmp_path / "runs", claim.claimed[0].run_id
    )
    assert any(
        f["reason_code"] == "capture_hook_exception" for f in failures
    )
