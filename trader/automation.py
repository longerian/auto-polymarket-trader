from datetime import UTC, datetime, timedelta
from typing import Literal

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


def build_t2_directive(
    workflow_id: str,
    market_id: str,
    kickoff: datetime,
) -> AutomationDirective:
    if not workflow_id.strip():
        raise ValueError("workflow_id must not be empty")
    if not market_id.strip():
        raise ValueError("market_id must not be empty")
    return AutomationDirective(
        kind=AutomationKind.T2,
        workflow_id=workflow_id,
        scheduled_for=t2_scheduled_for(kickoff),
        market_id=market_id,
        prompt=(
            f"Invoke $run-polymarket-daily for workflow {workflow_id} and "
            f"market {market_id} in background-read-only mode. Remote reads "
            "and local project writes are permitted. Never perform any remote "
            "write: do not submit, cancel, replace, close, or reprice an order."
        ),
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

    if status not in AUTOMATION_STATUSES:
        raise ValueError(f"unsupported automation status: {status}")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if directive.kind is AutomationKind.T2 and directive.market_id is None:
        raise ValueError("T-2 automation requires a market_id")

    scope_key = directive.market_id or "base"
    existing = operations.conn.execute(
        """
        SELECT id, status FROM automation_runs
        WHERE kind = ? AND workflow_id = ? AND scope_key = ?
          AND scheduled_for = ?
        """,
        (
            directive.kind.value,
            directive.workflow_id,
            scope_key,
            directive.scheduled_for.isoformat().replace("+00:00", "Z"),
        ),
    ).fetchone()
    if (
        existing is not None
        and existing["status"] == "completed"
        and status != "completed"
    ):
        return str(existing["id"])

    terminal = status in {"completed", "failed", "missed"}
    stored_id = operations.record_automation_run(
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

    if status in {"failed", "missed"}:
        operations.upsert_diagnostic(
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
                "status": status,
                "workflow_id": directive.workflow_id,
            },
            recommendation=(
                "Run the T-2 recheck manually before kickoff; execution remains "
                "blocked until a successful current recheck is recorded."
            ),
            now=now,
        )
    elif status == "completed":
        diagnostic = operations.conn.execute(
            """
            SELECT id FROM diagnostics
            WHERE code = 't2_recheck_missing' AND scope_type = 'automation_run'
              AND scope_id = ? AND status = 'open'
            """,
            (stored_id,),
        ).fetchone()
        if diagnostic is not None:
            operations.resolve_diagnostic(
                int(diagnostic["id"]),
                evidence={
                    "automation_run_id": stored_id,
                    "finding": finding,
                    "status": status,
                    "workflow_id": directive.workflow_id,
                },
                now=now,
            )
    return stored_id
