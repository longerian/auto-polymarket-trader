from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from enum import StrEnum


class WorkflowSource(StrEnum):
    INTERACTIVE = "interactive"
    AUTOMATION = "automation"


class WorkflowStatus(StrEnum):
    ACTIVE = "active"
    WAITING = "waiting"
    BLOCKED = "blocked"
    FAILED = "failed"
    COMPLETED = "completed"


class WorkflowStage(StrEnum):
    CREATED = "created"
    SYNCING = "syncing"
    HEALTH_CHECKED = "health_checked"
    SCANNED = "scanned"
    AWAITING_T24_RESEARCH = "awaiting_t24_research"
    T24_FINALIZED = "t24_finalized"
    AWAITING_T2_WINDOW = "awaiting_t2_window"
    AWAITING_T2_RESEARCH = "awaiting_t2_research"
    T2_FINALIZED = "t2_finalized"
    PREFLIGHT_READY = "preflight_ready"
    AWAITING_TRADE_APPROVAL = "awaiting_trade_approval"
    EXECUTING = "executing"
    MONITORING = "monitoring"
    REPORTING = "reporting"
    COMPLETED = "completed"


class DiagnosticSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKER = "blocker"
    CRITICAL = "critical"


class DiagnosticStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class AutomationKind(StrEnum):
    BASE = "base"
    T2 = "t2"


# Issue #54 R4 (review 4945411142, blocker 1): the ONE shared
# non-terminal required-action set for durable T-2 occurrence rows.
# A completed row whose recorded finding carries one of these actions
# was falsely terminalized (the pre-R3 recorder bug or the legacy
# premature-completion shape) and must be repairable: the storage layer
# uses this to allow a later transition back to non-terminal states,
# and the reconciler uses it to re-arm such rows as claimable scheduled
# work while still inside their usable T-2 window. Keep every consumer
# on this single definition — never duplicate the list.
NON_TERMINAL_T2_REQUIRED_ACTIONS = frozenset(
    {"wait_t2", "research_t2", "research_t24", "investigate"}
)


class ApprovalStatus(StrEnum):
    APPROVED = "approved"
    INVALIDATED = "invalidated"
    CONSUMED = "consumed"


class _UTCDateTimes:
    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if not isinstance(value, datetime):
                continue
            offset = value.utcoffset() if value.tzinfo is not None else None
            if offset != timedelta(0):
                raise ValueError(f"{field.name} must be a UTC-aware datetime")


@dataclass(frozen=True)
class WorkflowRun(_UTCDateTimes):
    id: str
    source: WorkflowSource
    status: WorkflowStatus
    stage: WorkflowStage
    daily_run_id: str | None
    run_dir: str | None
    pending_action: str | None
    consecutive_failures: int
    last_error: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StageAttempt(_UTCDateTimes):
    id: int
    workflow_id: str
    stage: WorkflowStage
    attempt: int
    input_fingerprint: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    output: dict[str, object] | None
    error: str | None
    # PR #105 (blocker 5438014001): durable candidate attribution for
    # stage attempts. NULL means base/workflow-wide work. The storage
    # layer uses it to keep concurrent candidate lanes of one workflow
    # from erasing each other's shared control/failure state.
    candidate_key: str | None = None


@dataclass(frozen=True)
class DiagnosticRecord(_UTCDateTimes):
    id: int
    code: str
    severity: DiagnosticSeverity
    scope_type: str
    scope_id: str
    status: DiagnosticStatus
    approval_required: bool
    evidence: dict[str, object]
    recommendation: str
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    resolved_at: datetime | None


@dataclass(frozen=True)
class AutomationDirective(_UTCDateTimes):
    kind: AutomationKind
    workflow_id: str
    scheduled_for: datetime
    market_id: str | None
    prompt: str
    rrule: str | None = None
