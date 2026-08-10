import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from trader.operations_models import (
    AutomationDirective,
    AutomationKind,
    DiagnosticSeverity,
)
from trader.operations_storage import OperationsStorage

BASE_AUTOMATION_RRULE = (
    "RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0"
)
BASE_AUTOMATION_TIMEZONE = "Asia/Shanghai"
BASE_AUTOMATION_PROMPT = (
    "Use $run-polymarket-daily to resume or create today's workflow in "
    "automation read-only mode. Scan the next 48 hours, complete due T-24/T-2 "
    "research and read-only preflight, update local SQLite/reports/diagnostics, "
    "and report only actionable changes. Never submit, cancel, replace, close, "
    "or reprice a real order. Materialize every returned future T-2 automation "
    "directive as exactly one idempotent local one-shot Scheduled task using "
    "the directive's rrule verbatim; never rebuild the schedule or turn it into "
    "a recurring task. Complete at most the first three unfinished candidates "
    "from the research brief's automation priority batch per occurrence before "
    "considering lower-priority candidates. If a legacy brief lacks that batch, "
    "rank unfinished candidates by clearer market leadership and then earlier "
    "kickoff, and complete at most three. If approval is required, display the "
    "exact snapshot and tell the user to reply in that match-specific task."
)

REMOTE_MUTATIONS = frozenset({"submit", "cancel", "replace", "close", "reprice"})
BACKGROUND_ACTIONS = frozenset(
    {
        "diagnostics",
        "local_write",
        "preflight",
        "remote_read",
        "report",
        "research",
        "scan",
        "schedule",
        "sync",
    }
)
AUTOMATION_STATUSES = frozenset(
    {"scheduled", "running", "completed", "failed", "missed"}
)
_BEIJING = ZoneInfo(BASE_AUTOMATION_TIMEZONE)
_NON_TERMINAL_T2_ACTIONS = frozenset(
    {"wait_t2", "research_t2", "investigate"}
)
_T2_SCHEDULE_GRACE = timedelta(minutes=30)
_T2_RUNNING_TIMEOUT = timedelta(hours=1)
_T2_EXPIRY_AFTER_SCHEDULE = timedelta(hours=2)

# Shared constants for use by other modules (e.g. evals.py)
T2_SCHEDULE_GRACE_MINUTES = int(_T2_SCHEDULE_GRACE.total_seconds() / 60)  # 30
T2_RUNNING_TIMEOUT_MINUTES = int(_T2_RUNNING_TIMEOUT.total_seconds() / 60)  # 60
T2_EXPIRY_HOURS = int(_T2_EXPIRY_AFTER_SCHEDULE.total_seconds() / 3600)  # 2


class BackgroundPolicy:
    """Fail-closed permission policy for unattended operations."""

    def assert_allowed(self, action: str) -> None:
        normalized = action.strip().lower()
        if normalized in REMOTE_MUTATIONS:
            raise PermissionError(
                f"background remote mutation is forbidden: {normalized}"
            )
        if normalized not in BACKGROUND_ACTIONS:
            raise PermissionError(
                f"background action is not permitted: {normalized or '<empty>'}"
            )


def t2_scheduled_for(kickoff: datetime) -> datetime:
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("kickoff must be timezone-aware")
    return kickoff.astimezone(UTC) - timedelta(hours=2)


def one_shot_rrule(scheduled_for: datetime) -> str:
    """Return a date-anchored one-shot rule in the production timezone."""

    if scheduled_for.tzinfo is None or scheduled_for.utcoffset() is None:
        raise ValueError("scheduled_for must be timezone-aware")
    local = scheduled_for.astimezone(_BEIJING)
    return (
        "RRULE:FREQ=YEARLY;COUNT=1"
        f";BYMONTH={local.month};BYMONTHDAY={local.day}"
        f";BYHOUR={local.hour};BYMINUTE={local.minute}"
        f";BYSECOND={local.second}"
    )


def base_scheduled_for(now: datetime) -> datetime:
    """Return the current six-hour Beijing occurrence boundary in UTC."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(_BEIJING)
    slot = local.replace(
        hour=(local.hour // 6) * 6,
        minute=0,
        second=0,
        microsecond=0,
    )
    return slot.astimezone(UTC)


def build_base_directive(
    workflow_id: str,
    scheduled_for: datetime,
) -> AutomationDirective:
    if not workflow_id.strip():
        raise ValueError("workflow_id must not be empty")
    if scheduled_for.tzinfo is None or scheduled_for.utcoffset() is None:
        raise ValueError("scheduled_for must be timezone-aware")
    return AutomationDirective(
        kind=AutomationKind.BASE,
        workflow_id=workflow_id,
        scheduled_for=base_scheduled_for(scheduled_for),
        market_id=None,
        prompt=BASE_AUTOMATION_PROMPT,
        rrule=BASE_AUTOMATION_RRULE,
    )


def build_t2_directive(
    workflow_id: str,
    market_id: str,
    kickoff: datetime,
    *,
    auto_execute: bool = False,
) -> AutomationDirective:
    if not workflow_id.strip():
        raise ValueError("workflow_id must not be empty")
    if not market_id.strip():
        raise ValueError("market_id must not be empty")
    scheduled_for = t2_scheduled_for(kickoff)
    manual_tail = (
        "If an exact approval snapshot is produced, display it and tell the "
        "user to reply `批准当前策略` in this task; this scheduled turn must "
        "never approve or execute it."
    )
    auto_tail = (
        "If an exact approval snapshot is produced, run only `python trader.py "
        f"daily-auto-execute --workflow {workflow_id} --market {market_id} "
        "--json`. Never call execute or daily-approve from automation. The "
        "dedicated command must return eligible and an order id before this "
        "task may report an automatic submission. For manual_review, display "
        "the exact snapshot and request `批准当前策略`; for disabled, rejected, "
        "halted, or any error, perform no remote mutation and report the reason."
    )
    execution_boundary = (
        "The research and preflight phase must remain read-only: do not submit, "
        "cancel, replace, close, or reprice an order. Only the dedicated "
        "daily-auto-execute command described below may submit one new order "
        "after every automatic policy gate passes. "
        if auto_execute
        else (
            "Never perform any remote write: do not submit, cancel, replace, "
            "close, or reprice an order. "
        )
    )
    prompt_prefix = (
        f"Invoke $run-polymarket-daily for workflow {workflow_id} and "
        f"market {market_id} in background-read-only mode. Remote reads "
        "and local project writes are permitted. "
        + execution_boundary
    )
    return AutomationDirective(
        kind=AutomationKind.T2,
        workflow_id=workflow_id,
        scheduled_for=scheduled_for,
        market_id=market_id,
        prompt=(
            prompt_prefix
            +
            "Run `python trader.py daily-run "
            f"--workflow {workflow_id} --market {market_id} "
            "--source automation --read-only --hours 48 --json`. Do not stop "
            "after preparing T-2 templates. If required_action is research_t2, "
            "read the returned candidate, brief, and template; complete the "
            "local-language source ladder; write the exact research JSON; and "
            "rerun the same command. Continue until the result is approve_trade, "
            "a terminal no_trade/none result, or a blocker. "
            + (auto_tail if auto_execute else manual_tail)
        ),
        rrule=one_shot_rrule(scheduled_for),
    )


def record_automation_result(
    operations: OperationsStorage,
    *,
    run_id: str,
    directive: AutomationDirective,
    status: Literal["scheduled", "running", "completed", "failed", "missed"],
    finding: dict[str, object],
    now: datetime,
) -> str:
    """Persist one logical occurrence and maintain the T-2 blocker."""

    with operations.storage.transaction() as conn:
        return record_automation_result_in_transaction(
            operations,
            conn,
            run_id=run_id,
            directive=directive,
            status=status,
            finding=finding,
            now=now,
        )


def record_automation_result_in_transaction(
    operations: OperationsStorage,
    conn: sqlite3.Connection,
    *,
    run_id: str,
    directive: AutomationDirective,
    status: Literal["scheduled", "running", "completed", "failed", "missed"],
    finding: dict[str, object],
    now: datetime,
) -> str:
    """Apply an occurrence and its exact T-2 diagnostic atomically."""

    if status not in AUTOMATION_STATUSES:
        raise ValueError(f"unsupported automation status: {status}")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if directive.kind is AutomationKind.T2 and directive.market_id is None:
        raise ValueError("T-2 automation requires a market_id")

    scope_key = directive.market_id or "base"
    terminal = status in {"completed", "failed", "missed"}
    stored_id, effective_status = operations.record_automation_run_in_transaction(
        conn,
        run_id,
        directive,
        scope_key=scope_key,
        status=status,
        finding=finding,
        started_at=now if status in {"running", "completed", "failed"} else None,
        completed_at=now if terminal else None,
    )
    if directive.kind is not AutomationKind.T2:
        return stored_id

    if effective_status in {"failed", "missed"}:
        operations.upsert_diagnostic_in_transaction(
            conn,
            code="t2_recheck_missing",
            severity=DiagnosticSeverity.BLOCKER,
            scope_type="automation_run",
            scope_id=stored_id,
            approval_required=False,
            evidence={
                "automation_run_id": stored_id,
                "finding": finding,
                "scheduled_for": directive.scheduled_for.isoformat().replace(
                    "+00:00", "Z"
                ),
                "status": effective_status,
                "workflow_id": directive.workflow_id,
            },
            recommendation=(
                "Run the T-2 recheck manually before kickoff; execution remains "
                "blocked until a successful current recheck is recorded."
            ),
            now=now,
        )
    elif effective_status == "completed":
        diagnostic = conn.execute(
            """
            SELECT id FROM diagnostics
            WHERE code = 't2_recheck_missing' AND scope_type = 'automation_run'
              AND scope_id = ? AND status = 'open'
            """,
            (stored_id,),
        ).fetchone()
        if diagnostic is not None:
            operations.resolve_diagnostic_in_transaction(
                conn,
                int(diagnostic["id"]),
                evidence={
                    "automation_run_id": stored_id,
                    "finding": finding,
                    "status": effective_status,
                    "workflow_id": directive.workflow_id,
                },
                now=now,
            )
    return stored_id


def reconcile_t2_occurrences(
    operations: OperationsStorage,
    *,
    now: datetime,
) -> tuple[str, ...]:
    """Repair premature T-2 completions and flag genuinely missed checks.

    Older schedulers could consume a date-less one-shot before its intended
    day.  Those runs returned ``wait_t2`` but were persisted as completed,
    which hid the later missed occurrence from diagnostics.  Future premature
    rows are re-armed as scheduled; overdue non-terminal rows fail closed as
    missed and open the normal T-2 blocker.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    repaired: list[str] = []
    with operations.storage.transaction() as conn:
        rows = conn.execute(
            """
            SELECT * FROM automation_runs
            WHERE kind = 't2' AND status IN ('scheduled','running','completed')
            ORDER BY scheduled_for, id
            """
        ).fetchall()
        for row in rows:
            scheduled_for = _parse_timestamp(str(row["scheduled_for"]))
            finding = _finding(str(row["finding_json"]))
            required_action = str(finding.get("required_action") or "")
            premature_completion = (
                row["status"] == "completed"
                and required_action in _NON_TERMINAL_T2_ACTIONS
            )
            if premature_completion and now < scheduled_for:
                conn.execute(
                    """
                    UPDATE automation_runs
                    SET status = 'scheduled', started_at = NULL,
                        completed_at = NULL
                    WHERE id = ?
                    """,
                    (row["id"],),
                )
                repaired.append(str(row["id"]))
                continue

            overdue = False
            if premature_completion or row["status"] == "scheduled":
                overdue = now >= scheduled_for + _T2_SCHEDULE_GRACE
            elif row["status"] == "running":
                started_at = (
                    scheduled_for
                    if row["started_at"] is None
                    else _parse_timestamp(str(row["started_at"]))
                )
                overdue = now >= started_at + _T2_RUNNING_TIMEOUT
            if not overdue:
                continue

            evidence = {
                "automation_run_id": str(row["id"]),
                "finding": finding,
                "scheduled_for": scheduled_for.isoformat().replace("+00:00", "Z"),
                "status": "missed",
                "workflow_id": str(row["workflow_id"]),
            }
            conn.execute(
                """
                UPDATE automation_runs
                SET status = 'missed', completed_at = ?, finding_json = ?
                WHERE id = ?
                """,
                (
                    now.isoformat().replace("+00:00", "Z"),
                    json.dumps(evidence, sort_keys=True, separators=(",", ":")),
                    row["id"],
                ),
            )
            operations.upsert_diagnostic_in_transaction(
                conn,
                code="t2_recheck_missing",
                severity=DiagnosticSeverity.BLOCKER,
                scope_type="automation_run",
                scope_id=str(row["id"]),
                approval_required=False,
                evidence=evidence,
                recommendation=(
                    "Run the T-2 recheck manually before kickoff; execution "
                    "remains blocked until a successful current recheck is recorded."
                ),
                now=now,
            )
            repaired.append(str(row["id"]))
        expired = conn.execute(
            """
            SELECT d.id, d.scope_id, a.scheduled_for
            FROM diagnostics AS d
            JOIN automation_runs AS a ON a.id = d.scope_id
            WHERE d.code = 't2_recheck_missing'
              AND d.scope_type = 'automation_run'
              AND d.status = 'open'
              AND a.status = 'missed'
            """
        ).fetchall()
        for diagnostic in expired:
            scheduled_for = _parse_timestamp(str(diagnostic["scheduled_for"]))
            if now < scheduled_for + _T2_EXPIRY_AFTER_SCHEDULE:
                continue
            operations.resolve_diagnostic_in_transaction(
                conn,
                int(diagnostic["id"]),
                evidence={
                    "automation_run_id": str(diagnostic["scope_id"]),
                    "expired_without_execution": True,
                    "scheduled_for": scheduled_for.isoformat().replace(
                        "+00:00", "Z"
                    ),
                },
                now=now,
            )
    return tuple(repaired)


def _finding(raw: str) -> dict[str, object]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
