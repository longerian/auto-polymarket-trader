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
) -> AutomationDirective:
    if not workflow_id.strip():
        raise ValueError("workflow_id must not be empty")
    if not market_id.strip():
        raise ValueError("market_id must not be empty")
    scheduled_for = t2_scheduled_for(kickoff)
    return AutomationDirective(
        kind=AutomationKind.T2,
        workflow_id=workflow_id,
        scheduled_for=scheduled_for,
        market_id=market_id,
        prompt=(
            f"Invoke $run-polymarket-daily for workflow {workflow_id} and "
            f"market {market_id} in background-read-only mode. Remote reads "
            "and local project writes are permitted. Never perform any remote "
            "write: do not submit, cancel, replace, close, or reprice an order. "
            "Run `python trader.py daily-run "
            f"--workflow {workflow_id} --market {market_id} "
            "--source automation --read-only --hours 48 --json`. Do not stop "
            "after preparing T-2 templates. If required_action is research_t2, "
            "read the returned candidate, brief, and template; complete the "
            "local-language source ladder; write the exact research JSON; and "
            "rerun the same command. Continue until the result is approve_trade, "
            "a terminal no_trade/none result, or a blocker. If an exact approval "
            "snapshot is produced, display it and tell the user to reply "
            "`批准当前策略` in this task; this scheduled turn must never approve "
            "or execute it."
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
