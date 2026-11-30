import json
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, is_dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import Enum
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel

from trader.diag_log import log_operation_failure
from trader.automation import (
    automation_run_id,
    base_scheduled_for,
    build_base_directive,
    build_t2_directive,
    persist_future_t2_directives,
    record_automation_result,
    requeue_retryable_t2_occurrence,
    t2_directive_usable_until,
    t2_scheduled_for,
    t2_usable_until,
)
from trader.daily import (
    DailyCandidate,
    DailyFinalizeResult,
    DailyManifest,
    DailyPrepareResult,
    SCAN_RESEARCH_BATCH_LIMIT,
    T2FinalizeResult,
    T2PrepareResult,
    rank_research_candidates,
)
from trader.execution import SafeOperatorError, StrategyPreflightReport
from trader.operations_models import (
    AutomationDirective,
    AutomationKind,
    DiagnosticSeverity,
    StageAttempt,
    WorkflowRun,
    WorkflowSource,
    WorkflowStage,
    WorkflowStatus,
)
from trader.operations_storage import OperationsStorage
from trader.storage import StorageConflictError

RequiredAction = Literal[
    "research_t24",
    "wait_t2",
    "research_t2",
    "approve_trade",
    "investigate",
    "none",
]


class WorkflowActions(Protocol):
    def sync_and_settle(self, now: datetime) -> Mapping[str, Any]: ...

    def health(self, now: datetime) -> Mapping[str, Any]: ...

    def prepare_t24(
        self,
        hours: int,
        now: datetime,
        *,
        excluded_market_ids: tuple[str, ...] = (),
    ) -> DailyPrepareResult: ...

    def finalize_t24(self, run_id: str, now: datetime) -> DailyFinalizeResult: ...

    def prepare_t2(
        self,
        run_id: str,
        now: datetime,
        candidate_key: str | None = None,
        lineage: str | None = None,
    ) -> T2PrepareResult: ...

    def finalize_t2(
        self,
        run_id: str,
        now: datetime,
        candidate_key: str | None = None,
        lineage: str | None = None,
    ) -> T2FinalizeResult: ...

    def preflight(
        self, strategy_id: str, now: datetime
    ) -> StrategyPreflightReport: ...

    def report(self, now: datetime) -> Mapping[str, str]: ...


class HardenedBackgroundActions(WorkflowActions, Protocol):
    background_hardened: Literal[True]


class BackgroundActionFactory(Protocol):
    def for_background(self) -> HardenedBackgroundActions: ...


@dataclass(frozen=True)
class AdvanceResult:
    workflow_id: str
    source: WorkflowSource
    status: WorkflowStatus
    stage: WorkflowStage
    required_action: RequiredAction
    candidate_key: str | None = None
    artifacts: Mapping[str, str] | None = None
    blockers: tuple[str, ...] = ()
    automation_directives: tuple[AutomationDirective, ...] = ()
    preflight: Mapping[str, Any] | None = None
    approval_context: Mapping[str, Any] | None = None
    # Issue #120: explicit current-occurrence retry-later signal. True
    # ONLY when THIS occurrence's _perform() caught a new exception the
    # #49 classifier judged retry-later (including a real exhausted
    # _persist_retry_later_failure). A historical workflow_runs.last_error
    # alone NEVER sets this — it is diagnostic history, not a control
    # signal for the durable T-2 requeue decision.
    current_retry_later: bool = False
    # Issue #130/#132: explicit candidate-terminal no-trade signal. True
    # ONLY when THIS occurrence's candidate evidence chain finalized a
    # terminal no_trade decision (empty recommendations under the
    # current lineage, or the window-closed expired_no_trade path). The
    # durable T-2 automation row must terminalize immediately
    # (completed + terminal_no_trade reason) instead of looping back to
    # claimable ``scheduled`` work, and a candidate-scoped read at the
    # approval gate must report the candidate's own decision instead of
    # the workflow-level pending_action.
    candidate_terminal_no_trade: bool = False


class _LineageState(Enum):
    VALID = "valid"
    MISSING = "missing"
    INVALID = "invalid"


@dataclass(frozen=True)
class _T24LineageAssessment:
    state: _LineageState
    manifest: DailyManifest | None = None
    error: str | None = None
    evidence: Mapping[str, Any] | None = None
    run_id: str | None = None
    # Issue #53: per-candidate T24 research digests for every candidate
    # whose research file is present and readable. Missing siblings are
    # simply absent from this mapping instead of invalidating the batch.
    digests: Mapping[str, str] = field(default_factory=dict)


class _WaitingLineageState(Enum):
    CURRENT = "current"
    CHANGED = "changed"
    MISSING = "missing"
    INVALID = "invalid"


@dataclass(frozen=True)
class _WaitingLineageAssessment:
    state: _WaitingLineageState
    error: str | None = None
    evidence: Mapping[str, Any] | None = None


# ── Issue #57: deterministic workflow lifecycle closure ──

#: Documented retirement TTL for abandoned non-execution workflows
#: (issue #57 requirement D). A BLOCKED/FAILED workflow untouched for
#: this long is retired to COMPLETED with full audit evidence. History
#: (rows, stage attempts, diagnostics events) is never deleted; only
#: the live/active surface stops surfacing the row. Seven days is far
#: beyond every retry cadence in the system (#49 retry-later is driven
#: by the scheduler and refreshes ``updated_at`` on each attempt), so a
#: row this old is deterministically abandoned.
WORKFLOW_RETIREMENT_TTL = timedelta(days=7)

#: Freshness window for reusing an unfinished base automation workflow
#: in a no-explicit-id base occurrence (issue #57 R3): older rows are
#: left to lifecycle reconciliation instead of being resumed.
BASE_SELECTION_FRESHNESS = timedelta(hours=12)

#: Machine-readable terminal reasons recorded in the
#: ``workflow_lifecycle_closed`` audit event payload.
TERMINAL_REASON_ALL_CANDIDATES_EXPIRED = (
    "workflow_expired_all_candidates_terminal"
)
TERMINAL_REASON_APPROVAL_EXPIRED = "approval_expired_no_trade"
TERMINAL_REASON_RETIRED_TTL = "workflow_retired_abandoned_ttl"

# ── Issue #589: stale-with-evidence bulk retire ──

#: Execution-evidence approval statuses that PROVE a workflow reached
#: the execution path (issue #589): 'consumed' bound a real order and
#: 'invalidated' was deliberately withdrawn after finalization. A bare
#: 'approved' row may still be mid-submission and stays fail-closed
#: under the ordinary #57 reconcile path.
_STALE_EVIDENCE_APPROVAL_STATUSES = frozenset({"consumed", "invalidated"})

#: Hard activity guard for the #589 bulk retire pass: a workflow whose
#: ``updated_at`` falls inside this window is treated as possibly-live
#: and never bulk-retired, no matter its evidence. Documented policy
#: keeps it aligned with WORKFLOW_RETIREMENT_TTL (7 days) but the two
#: constants are separate so the policies can diverge.
STALE_EVIDENCE_ACTIVITY_GUARD = timedelta(days=7)

#: Machine-readable terminal reason for the #589 bulk retire pass; the
#: trailing ``_bulk`` marker makes audit events distinguishable from
#: case-by-case reconciliation.
TERMINAL_REASON_RETIRED_STALE_EVIDENCE = (
    "workflow_retired_stale_with_evidence_bulk"
)

#: Stages that precede any remote order submission: a workflow here has
#: no execution/monitoring obligation, so expiry is governed purely by
#: its candidates' usable trading windows.
_LIFECYCLE_PRE_TRADE_STAGES = frozenset(
    {
        WorkflowStage.CREATED,
        WorkflowStage.SYNCING,
        WorkflowStage.HEALTH_CHECKED,
        WorkflowStage.SCANNED,
        WorkflowStage.AWAITING_T24_RESEARCH,
        WorkflowStage.T24_FINALIZED,
        WorkflowStage.AWAITING_T2_WINDOW,
        WorkflowStage.AWAITING_T2_RESEARCH,
        WorkflowStage.T2_FINALIZED,
        WorkflowStage.PREFLIGHT_READY,
        WorkflowStage.AWAITING_TRADE_APPROVAL,
    }
)

#: Stages whose remote order state cannot be proven terminal from local
#: evidence — lifecycle GC must fail closed on them (issue #57 C).
_LIFECYCLE_REMOTE_OBLIGATION_STAGES = frozenset(
    {WorkflowStage.EXECUTING, WorkflowStage.MONITORING}
)


@dataclass(frozen=True)
class LifecycleProposal:
    """One deterministic lifecycle transition proposal (issue #57).

    ``terminal_reason`` is machine-readable and is persisted verbatim in
    the ``workflow_lifecycle_closed`` audit event together with the
    evidence that justified the transition."""

    workflow_id: str
    from_status: WorkflowStatus
    from_stage: WorkflowStage
    from_updated_at: datetime
    terminal_reason: str
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LifecycleSkip:
    """A workflow lifecycle reconciliation deliberately left alone.

    Skips are reported (never silently dropped) so operators can see
    exactly which rows fail closed and drive their explicit
    reconciliation path."""

    workflow_id: str
    reason: str
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LifecycleReconcileReport:
    """Result of one deterministic lifecycle reconcile pass (issue #57).
    In dry-run mode ``applied`` is empty and nothing was mutated; in
    apply mode ``applied`` contains exactly the proposals that were
    performed. Repeated apply over unchanged state proposes nothing
    (completed workflows are history).

    Issue #589: ``stats_impact`` carries the before/after non-terminal
    surface counts for the stale-with-evidence bulk retire mode so the
    operator can see the statistics denominator change without any
    statistics logic being modified here."""

    now: datetime
    mode: str
    proposals: tuple[LifecycleProposal, ...] = ()
    applied: tuple[LifecycleProposal, ...] = ()
    skipped: tuple[LifecycleSkip, ...] = ()
    stats_impact: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class ScanBatchView:
    """Issue #54: machine-readable base-scan research progress.

    A pure read-side projection of the durable T-24 checkpoint state
    (manifest + on-disk research files + usable windows) for one base
    workflow. ``batch_keys`` is the bounded unfinished occurrence batch
    in the deterministic :func:`rank_research_candidates` priority
    order (deadline tier first — a candidate whose kickoff−60s cutoff
    falls before the next scheduled base occurrence outranks
    stronger-leadership later-kickoff siblings — then market
    leadership); ``completed_keys`` lists the candidates whose research
    file is already durably persisted (never redo them); ``malformed_keys``
    and ``window_closed_keys`` fail closed to investigation / #53
    expiry semantics instead of being blindly re-researched. Selection
    is derived entirely from durable state, so repeated invocations
    and retries are idempotent and the next occurrence always resumes
    from the remaining unfinished set.
    """

    workflow_id: str
    manifest_run_id: str
    research_dir: str
    workflow_stage: str
    batch_limit: int = SCAN_RESEARCH_BATCH_LIMIT
    total_candidates: int = 0
    completed_keys: tuple[str, ...] = ()
    remaining_keys: tuple[str, ...] = ()
    batch_keys: tuple[str, ...] = ()
    window_closed_keys: tuple[str, ...] = ()
    malformed_keys: tuple[str, ...] = ()
    research_complete: bool = False

    def payload(self) -> dict[str, Any]:
        """Canonical JSON-ready progress block (completed / remaining /
        batch / blockers) consumed by the scan Agent prompt and the
        ``scan-progress`` observability command (issue #54)."""

        return {
            "workflow_id": self.workflow_id,
            "manifest_run_id": self.manifest_run_id,
            "research_dir": self.research_dir,
            "workflow_stage": self.workflow_stage,
            "batch_limit": self.batch_limit,
            "total_candidates": self.total_candidates,
            "completed": len(self.completed_keys),
            "completed_keys": list(self.completed_keys),
            "remaining": len(self.remaining_keys),
            "remaining_keys": list(self.remaining_keys),
            "batch_keys": list(self.batch_keys),
            "window_closed_keys": list(self.window_closed_keys),
            "malformed_keys": list(self.malformed_keys),
            "research_complete": self.research_complete,
        }


class DailyOperationsService:
    def __init__(
        self,
        operations: OperationsStorage,
        actions: WorkflowActions,
        *,
        horizon_hours: int = 48,
        auto_execute: bool = False,
        no_trade_competitions: frozenset[str] = frozenset(),
    ):
        if horizon_hours <= 0:
            raise ValueError("horizon_hours must be positive")
        self.operations = operations
        self.actions = actions
        self.horizon_hours = horizon_hours
        self.auto_execute = auto_execute
        # Issue #63 P1-1: fused/no-trade leagues (from
        # [competitions].no_trade config) never create T-2 durable work.
        self.no_trade_competitions = frozenset(no_trade_competitions)
        # Issue #49: per-invocation auto-recovery budget. One resume()
        # occurrence may trigger at most one in-process auto recovery;
        # further 3-failure retry-later errors fall through to a
        # persisted BLOCKED state so control always returns to the
        # scheduler after a bounded number of action invocations.
        self._recovery_budget = 1
        # Issue #120: occurrence-local retry-later signal, reset at every
        # resume() entry together with the recovery budget. On every
        # exception caught by _perform() it is ASSIGNED that fresh
        # exception's #49 classification (retry-later → True,
        # deterministic → False); a successful same-stage bounded retry
        # clears it, and a real exhausted _persist_retry_later_failure
        # keeps it True.
        self._occurrence_retry_later = False
        self._handlers = {
            WorkflowStage.CREATED: self._sync,
            WorkflowStage.SYNCING: self._sync,
            WorkflowStage.HEALTH_CHECKED: self._health,
            WorkflowStage.SCANNED: self._prepare_t24,
            WorkflowStage.AWAITING_T24_RESEARCH: self._await_t24_research,
            WorkflowStage.T24_FINALIZED: self._await_t24_research,
            WorkflowStage.AWAITING_T2_WINDOW: self._advance_t2,
            WorkflowStage.AWAITING_T2_RESEARCH: self._advance_t2,
            WorkflowStage.T2_FINALIZED: self._advance_t2,
            WorkflowStage.PREFLIGHT_READY: self._advance_t2,
            WorkflowStage.AWAITING_TRADE_APPROVAL: self._advance_t2,
            WorkflowStage.REPORTING: self._report_and_complete,
        }

    def create(
        self,
        *,
        source: WorkflowSource,
        now: datetime,
        background: bool = False,
    ) -> AdvanceResult:
        now = _utc_datetime(now)
        workflow_id = f"wf-{now.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:12]}"
        self.operations.create_workflow(workflow_id, source, now)
        return self.resume(workflow_id, now=now, background=background)

    def resume(
        self,
        workflow_id: str,
        *,
        now: datetime,
        candidate_key: str | None = None,
        background: bool = False,
    ) -> AdvanceResult:
        if not background:
            return self._resume(
                workflow_id,
                now=now,
                candidate_key=candidate_key,
            )
        # Issue #57 R2 (review blocker 1): the background occurrence owns
        # one bounded lifecycle reconcile pass BEFORE any live workflow is
        # reused/advanced. This single deterministic owner (the entry point
        # for all base 8/20 point scans and T2 dispatcher candidate-scoped
        # occurrences) ensures eligible historical zombies leave the active
        # selectors without manual maintenance. Issue #57 R3 (review
        # 4943797761 blocker 1): base occurrences with NO explicit workflow
        # id additionally reconcile BEFORE the reusable workflow is even
        # selected (see select_base_occurrence_workflow); this in-resume
        # pass remains the owner for explicit-id occurrences and is an
        # idempotent bounded no-op for rows reconciled earlier in the same
        # invocation. The reconciler itself is fail-closed (never closes
        # workflows with open usable windows, executing/monitoring stages,
        # or execution_approvals evidence), so it can never interfere with
        # a candidate currently being processed.
        # See docs/scheduling.md for the documented integration contract.
        self.reconcile_workflow_lifecycle(_utc_datetime(now))
        background_actions = self._require_background_actions()
        background_service = DailyOperationsService(
            self.operations,
            background_actions,
            horizon_hours=self.horizon_hours,
            auto_execute=self.auto_execute,
        )
        result = background_service._resume(
            workflow_id,
            now=now,
            candidate_key=candidate_key,
        )
        return self._record_background_occurrence(result, _utc_datetime(now))

    def candidate_key_for_market(self, workflow_id: str, market_id: str) -> str:
        """Resolve one immutable T-24 candidate from its public market id."""
        if not market_id.strip():
            raise ValueError("market id must not be empty")
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            raise LookupError("T24 preparation output is missing")
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        matches = tuple(
            candidate.candidate_key
            for candidate in manifest.candidates
            if candidate.market_id == market_id
        )
        if not matches:
            raise LookupError(f"market {market_id} does not exist in workflow")
        if len(matches) != 1:
            raise ValueError(f"market {market_id} is ambiguous in workflow")
        return matches[0]

    def candidate_key_for_strategy(
        self, workflow_id: str, strategy_id: str
    ) -> str:
        """Resolve one immutable T-24 candidate from an approval strategy id.

        Issue #53 R3: the binding comes from this workflow's own completed
        stage evidence (candidate-scoped preflight/finalize_t2 outputs that
        record strategy_id/recommended_strategy_ids together with the
        candidate they belong to). The strategy-id string itself is never
        parsed for candidate identity, and a strategy that is unknown or
        ambiguously bound fails closed like ``candidate_key_for_market``.
        """
        if not strategy_id.strip():
            raise ValueError("strategy id must not be empty")
        rows = self.operations.conn.execute(
            "SELECT id FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND status = 'completed' "
            "ORDER BY id DESC",
            (workflow_id,),
        ).fetchall()
        matches: set[str] = set()
        for row in rows:
            output = (
                self.operations._load_stage_attempt(int(row["id"])).output
                or {}
            )
            operation = output.get("operation")
            bound = (
                operation == "preflight"
                and output.get("strategy_id") == strategy_id
            ) or (
                operation == "finalize_t2"
                and strategy_id
                in (output.get("recommended_strategy_ids") or ())
            )
            candidate = output.get("candidate_key")
            if bound and isinstance(candidate, str) and candidate:
                matches.add(candidate)
        if not matches:
            raise LookupError(
                f"strategy {strategy_id} is not bound to a candidate "
                "in workflow"
            )
        if len(matches) != 1:
            raise ValueError(
                f"strategy {strategy_id} is ambiguously bound to "
                "candidates in workflow"
            )
        return matches.pop()

    def pending_t2_directives(
        self, now: datetime, *, horizon_hours: int = 24
    ) -> tuple[AutomationDirective, ...]:
        """Return one current runnable-or-upcoming T-2 directive per market.

        Issue #55 R2 (review blocker 3): directives whose T-2 moment
        already passed stay listed while their usable trading window is
        still open (kickoff − 60s) — the same candidates the durable
        scheduler now persists as immediately claimable due-now rows —
        instead of being hidden from every surfaced view until expiry.
        """
        now = _utc_datetime(now)
        if horizon_hours <= 0:
            raise ValueError("horizon_hours must be positive")
        deadline = now + timedelta(hours=horizon_hours)
        by_market: dict[str, AutomationDirective] = {}
        for workflow in self.operations.active_workflows():
            for directive in self._directives(workflow.id):
                if directive.market_id is None:
                    continue
                due_now = directive.scheduled_for <= now
                if not (
                    (not due_now and directive.scheduled_for <= deadline)
                    or (due_now and now < t2_directive_usable_until(directive))
                ):
                    continue
                by_market[directive.market_id] = directive
        return tuple(
            sorted(
                by_market.values(),
                key=lambda item: (item.scheduled_for, item.market_id or ""),
            )
        )

    def _require_background_actions(self) -> HardenedBackgroundActions:
        factory = getattr(self.actions, "for_background", None)
        if not callable(factory):
            raise PermissionError(
                "hardened background workflow actions are required"
            )
        actions = factory()
        if getattr(actions, "background_hardened", False) is not True:
            raise PermissionError(
                "hardened background workflow actions are required"
            )
        return actions

    def _resume(
        self,
        workflow_id: str,
        *,
        now: datetime,
        candidate_key: str | None = None,
    ) -> AdvanceResult:
        now = _utc_datetime(now)
        # Issue #49: reset the per-invocation recovery budget at every
        # resume() entry point (interactive, background, and create()
        # all funnel through here) so one occurrence allows at most one
        # in-process auto recovery.
        self._recovery_budget = 1
        # Issue #120: reset the occurrence-local retry-later signal so
        # a historical persisted last_error from a previous occurrence
        # can never leak into this occurrence's control decisions.
        self._occurrence_retry_later = False
        run = self.operations.load_workflow(workflow_id)
        if run.status is WorkflowStatus.BLOCKED:
            if not self._recover_for_distinct_future_candidate(
                run, now, candidate_key
            ):
                return self._result(run, candidate_key=candidate_key)
            run = self.operations.load_workflow(workflow_id)
        if (
            candidate_key is not None
            and self._candidate_finalize_is_no_trade(workflow_id, candidate_key)
        ):
            # Issue #132 R2 (review P0-1): every candidate-scoped read of
            # a candidate whose current evidence chain finalized no_trade
            # returns THAT candidate's terminal action (none + explicit
            # candidate_terminal_no_trade signal) — never the
            # workflow-level advertisement a sibling left on the shared
            # row (approve_trade from a READY/recommended sibling, or
            # investigate from a preflight-blocked one). Workflow-level
            # maintenance stays with the occurrence paths; the view here
            # is purely candidate-scoped.
            return replace(
                self._result(
                    run,
                    candidate_key=candidate_key,
                    required_action="none",
                    automation_directives=(
                        ()
                        if run.status is WorkflowStatus.COMPLETED
                        else (self._t2_directive(workflow_id, candidate_key),)
                    ),
                ),
                candidate_terminal_no_trade=True,
                blockers=(
                    (
                        f"candidate {candidate_key} T-2 review "
                        "finalized no_trade; the candidate is terminal "
                        "for this workflow"
                    ),
                ),
            )
        if run.status is WorkflowStatus.COMPLETED:
            return self._result(run, candidate_key=candidate_key)
        if run.status is WorkflowStatus.WAITING:
            if run.stage is not WorkflowStage.AWAITING_TRADE_APPROVAL:
                return self._result(run, candidate_key=candidate_key)
            if candidate_key is not None:
                # Issue #53 R2 (review blocker 2): a candidate-scoped
                # resume at the approval gate evaluates that candidate's
                # own evidence chain first. A still-approvable candidate
                # stays approvable regardless of sibling state; only the
                # candidate's own malformed research fails the whole
                # chain closed here, exactly like the workflow-wide gate.
                own = self._assess_t24_lineage(
                    run.id, candidate_key=candidate_key
                )
                if own.state is _LineageState.INVALID:
                    return self._fail_t24_lineage(
                        run,
                        now,
                        candidate_key,
                        error=own.error or "T24 lineage is invalid",
                        evidence=own.evidence or {},
                    )
                derived, candidate_window_expired = (
                    self._candidate_scoped_approval_with_expiry(
                        run, candidate_key, now
                    )
                )
                if (
                    derived is not None
                    and (
                        derived.required_action == "approve_trade"
                        or candidate_window_expired
                        # Issue #132: a candidate whose own current
                        # evidence chain finalized no_trade is TERMINAL
                        # for that candidate — its scoped view must
                        # report the candidate's decision ("none"),
                        # never fall through to the workflow-level
                        # approve_trade advertisement a ready sibling
                        # left on the shared workflow row.
                        or derived.candidate_terminal_no_trade
                    )
                ):
                    # Issue #57 R2 (review blocker 2): a window-closed
                    # candidate returns a terminal "none" result (never
                    # approve_trade) instead of falling through to the
                    # workflow-wide gate. Every other derivation keeps the
                    # pre-R2 semantics: non-approval results fall through
                    # to the WAITING-lineage transitions (stale-lineage
                    # investigate, missing-research reopen, ...) exactly
                    # as before.
                    return derived
            lineage = self._waiting_lineage(run.id)
            if lineage.state is _WaitingLineageState.CURRENT:
                return self._result(run, candidate_key=candidate_key)
            if lineage.state is _WaitingLineageState.MISSING:
                self._update_run(
                    run.id,
                    status=WorkflowStatus.ACTIVE,
                    stage=WorkflowStage.AWAITING_T24_RESEARCH,
                    pending_action="research_t24",
                    now=now,
                )
                return self._result(
                    self.operations.load_workflow(run.id),
                    candidate_key=candidate_key,
                    required_action="research_t24",
                    automation_directives=(),
                )
            if lineage.state is _WaitingLineageState.INVALID:
                return self._fail_t24_lineage(
                    run,
                    now,
                    candidate_key,
                    error=lineage.error or "T24 lineage is invalid",
                    evidence=lineage.evidence or {},
                )
            if candidate_key is None:
                return self._result(
                    run,
                    required_action="investigate",
                    blockers=(
                        "T24 lineage changed; resume a candidate-scoped "
                        "T2 workflow before approving a trade",
                    ),
                    automation_directives=(),
                )
            # PR #105 (blocker 5438014001): this is the ONE place a
            # candidate-scoped resume deliberately reopens the shared
            # control state from the approval gate — the waiting lineage
            # is stale, so the gate itself is no longer authoritative.
            # The explicit rewind to the T-2 window keeps the reopen
            # semantics that previously fell out of complete_stage's
            # unconditional stage write, while storage-level stage
            # transitions stay non-regressing under concurrent lanes
            # (a sibling's late earlier-stage commit can no longer roll
            # a legitimate approval/executing gate back).
            self._update_run(
                run.id,
                status=WorkflowStatus.ACTIVE,
                stage=WorkflowStage.AWAITING_T2_WINDOW,
                pending_action=None,
                now=now,
            )
            run = self.operations.load_workflow(workflow_id)
        if run.status is WorkflowStatus.FAILED:
            if run.consecutive_failures >= 3:
                if self._recover_for_distinct_future_candidate(
                    run, now, candidate_key
                ):
                    run = self.operations.load_workflow(workflow_id)
                elif self._is_retry_later_failure(run):
                    # Issue #49 R2: an exhausted retry-later failure was
                    # persisted as FAILED (retryable-later). This later
                    # occurrence may retry the same stage once, bounded
                    # by the per-invocation budget reset above. The
                    # consecutive-failure counter and last_error persist,
                    # so a still-failing stage returns control after at
                    # most one budgeted recovery retry and stays FAILED —
                    # it never loops inside one invocation.
                    self._update_run(
                        run.id,
                        status=WorkflowStatus.ACTIVE,
                        stage=run.stage,
                        pending_action=None,
                        now=now,
                    )
                    run = self.operations.load_workflow(workflow_id)
                else:
                    return self._block_repeated_failure(run, now, candidate_key)
            else:
                self._update_run(
                    run.id,
                    status=WorkflowStatus.ACTIVE,
                    stage=run.stage,
                    pending_action=None,
                    now=now,
                )
                run = self.operations.load_workflow(workflow_id)
        if run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL:
            if candidate_key is None:
                return self._result(run, required_action="approve_trade")

        while run.status is WorkflowStatus.ACTIVE:
            handler = self._handlers.get(run.stage)
            if handler is None:
                return self._result(
                    run,
                    candidate_key=candidate_key,
                    required_action="investigate",
                    blockers=(f"unsupported workflow stage: {run.stage.value}",),
                )
            outcome = handler(run, now, candidate_key)
            if (
                outcome.required_action != "none"
                # Issue #132 R2 (P0-1): a candidate-terminal no_trade view
                # IS the terminal answer for that candidate — it must
                # exit the advance loop, not re-run the handler.
                or outcome.candidate_terminal_no_trade
            ):
                return outcome
            run = self.operations.load_workflow(workflow_id)
        return self._result(run, candidate_key=candidate_key)

    def _recover_for_distinct_future_candidate(
        self,
        run: WorkflowRun,
        now: datetime,
        candidate_key: str | None,
    ) -> bool:
        """Release a workflow-wide retry lock for a different future match.

        Consecutive transient failures remain blocked for the same candidate,
        but they must not consume later match-specific T-2 occurrences in the
        same immutable T-24 lineage.
        """

        if candidate_key is None:
            return False
        diagnostic = self.operations.conn.execute(
            """
            SELECT * FROM diagnostics
            WHERE code = 'workflow_stage_repeated_failure'
              AND scope_type = 'workflow' AND scope_id = ? AND status = 'open'
            """,
            (run.id,),
        ).fetchone()
        if diagnostic is None:
            return False
        try:
            evidence = json.loads(str(diagnostic["evidence_json"]))
        except (TypeError, ValueError):
            return False
        failed_candidate = evidence.get("candidate_key")
        if not failed_candidate or str(failed_candidate) == candidate_key:
            return False
        prepared = self._latest_attempt(
            run.id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return False
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        candidate = _candidate(manifest, candidate_key)
        if now >= candidate.kickoff_utc:
            return False
        timestamp = now.isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            conn.execute(
                """
                UPDATE workflow_runs
                SET status = 'active', consecutive_failures = 0,
                    last_error = NULL, pending_action = NULL, updated_at = ?
                WHERE id = ?
                """,
                (timestamp, run.id),
            )
            self.operations.resolve_diagnostic_in_transaction(
                conn,
                int(diagnostic["id"]),
                evidence={
                    "failed_candidate_key": str(failed_candidate),
                    "recovered_for_candidate_key": candidate_key,
                    "reason": "distinct future T-2 occurrence",
                },
                now=now,
            )
        return True

    def reconcile_workflow_lifecycle(
        self, now: datetime, *, dry_run: bool = False
    ) -> LifecycleReconcileReport:
        """Issue #57: one deterministic lifecycle closure pass.

        Regardless of *why* a workflow is stuck, stale ones get a unified,
        evidence-driven closure path instead of growing forever:

        * **Pre-trade expiry (A/B)** — an ACTIVE/WAITING workflow at a
          pre-trade stage whose manifest candidates are ALL past their
          real usable windows (kickoff − 60s, the exact #53/#55 boundary)
          can no longer produce or execute any strategy and no longer has
          a live execution/monitoring obligation: transition to
          COMPLETED (``workflow_expired_all_candidates_terminal``, or
          ``approval_expired_no_trade`` at the approval gate), clear the
          pending action, and append audit evidence. Every stage
          attempt, diagnostic, and artifact row is preserved.
        * **Retirement (D)** — a BLOCKED/FAILED workflow untouched for
          ``WORKFLOW_RETIREMENT_TTL`` (7 days, documented policy) is
          retired to COMPLETED with ``workflow_retired_abandoned_ttl``
          evidence. Deterministic failures (e.g. the credential-era
          ``MissingCredentials`` rows) stop being permanent investigate
          noise without deleting any history.
        * **Fail closed (C)** — any workflow with evidence of
          submitted/executing/open-order/monitoring state (stage in
          executing/monitoring, or any execution_approvals row: an
          unconsumed approval may be mid-submission, a consumed one has
          a live remote order) is NEVER auto-terminalized; it is reported
          as skipped for explicit reconciliation. Lifecycle GC is for
          obsolete pre-trade/abandoned workflows, not a shortcut around
          remote-order reconciliation.

        ``dry_run=True`` computes the exact deterministic proposals and
        mutates nothing; apply performs exactly the reported transitions
        and is idempotent (completed workflows are never reprocessed).
        """
        now = _utc_datetime(now)
        proposals: list[LifecycleProposal] = []
        skipped: list[LifecycleSkip] = []
        for workflow in self.operations.non_terminal_workflows():
            skip = self._lifecycle_fail_closed_skip(workflow)
            if skip is not None:
                skipped.append(skip)
                continue
            if workflow.status in {WorkflowStatus.ACTIVE, WorkflowStatus.WAITING}:
                proposal, expiry_skip = self._lifecycle_expiry_proposal(
                    workflow, now
                )
            else:
                proposal = self._lifecycle_retirement_proposal(workflow, now)
                expiry_skip = None
            if proposal is not None:
                proposals.append(proposal)
            elif expiry_skip is not None:
                # A pre-trade active/waiting workflow whose terminality
                # could not be proven from stored evidence: visible
                # fail-closed skip, never a silent completion. A workflow
                # merely still inside its usable window is live work and
                # is deliberately not reported as a skip.
                skipped.append(expiry_skip)
        applied: tuple[LifecycleProposal, ...] = ()
        if not dry_run:
            apply_results = [
                self._apply_lifecycle_proposal(proposal, now)
                for proposal in proposals
            ]
            applied = tuple(
                result
                for result in apply_results
                if isinstance(result, LifecycleProposal)
            )
            # Issue #57 R2 (review blocker 3): proposals superseded
            # between scan and apply are reported as skipped, never
            # silently lost.
            skipped.extend(
                result
                for result in apply_results
                if isinstance(result, LifecycleSkip)
            )
        return LifecycleReconcileReport(
            now=now,
            mode="dry-run" if dry_run else "apply",
            proposals=tuple(proposals),
            applied=applied,
            skipped=tuple(skipped),
        )

    def retire_stale_with_evidence(
        self, now: datetime, *, dry_run: bool = False
    ) -> LifecycleReconcileReport:
        """Issue #589: bulk retire stale-with-evidence workflows.

        Historical incident background: since 2026-08-28 the ordinary
        #57 reconcile pass fails closed on every workflow carrying
        ``execution_approvals`` evidence, so 60+ rows that HAD acted
        (approvals consumed / invalidated) but were left in a
        non-terminal status have accumulated in the live surface,
        polluting win-rate / settlement statistics denominators and
        inflating reconciliation cost.

        This is the explicit, operator-driven bulk closure path for
        exactly those rows:

        * **Evidence gate** — only workflows whose execution_approvals
          rows include 'consumed' or 'invalidated' (deterministic proof
          the execution path ran and finished; a bare 'approved' row
          may still be mid-submission and is NOT touched).
        * **TTL + hard activity guard** — the workflow must be past the
          documented ``WORKFLOW_RETIREMENT_TTL`` (7 days) AND past the
          ``STALE_EVIDENCE_ACTIVITY_GUARD`` (7 days) measured on its
          ``updated_at``; rows updated within the guard window are
          possibly-live and are reported as skipped, never closed.
        * **Remote-obligation guard** — executing/monitoring stages
          still fail closed (never a shortcut around remote-order
          reconciliation).

        Every closure lands as COMPLETED with the machine-readable
        ``workflow_retired_stale_with_evidence_bulk`` reason (the
        ``_bulk`` suffix keeps audit events distinguishable from
        case-by-case reconciliation), full audit evidence, and a
        ``bulk_retire`` marker in the payload for audit filtering.
        ``dry_run=True`` proposes and mutates nothing; apply is
        idempotent (completed workflows are never reprocessed). The
        report's ``stats_impact`` lists the non-terminal surface
        before/after — a report of the statistics denominator change
        only; no statistics logic is modified here.
        """
        now = _utc_datetime(now)
        non_terminal_before = len(self.operations.non_terminal_workflows())
        proposals: list[LifecycleProposal] = []
        skipped: list[LifecycleSkip] = []
        for workflow in self.operations.non_terminal_workflows():
            if workflow.stage in _LIFECYCLE_REMOTE_OBLIGATION_STAGES:
                skipped.append(
                    LifecycleSkip(
                        workflow.id,
                        "workflow_stage_has_remote_obligation",
                        {
                            "status": workflow.status.value,
                            "stage": workflow.stage.value,
                        },
                    )
                )
                continue
            approval_statuses = self._workflow_execution_evidence(
                workflow.id
            )
            evidence_statuses = tuple(
                status
                for status in approval_statuses
                if status in _STALE_EVIDENCE_APPROVAL_STATUSES
            )
            if not evidence_statuses:
                # No consumed/invalidated proof: possibly mid-submission
                # (bare 'approved') or no execution path at all. The
                # ordinary #57 reconcile path owns these rows.
                continue
            if (
                workflow.updated_at + STALE_EVIDENCE_ACTIVITY_GUARD
                > now
            ):
                # Hard guard: recently-updated row, possibly live.
                skipped.append(
                    LifecycleSkip(
                        workflow.id,
                        "workflow_recently_active",
                        {
                            "status": workflow.status.value,
                            "stage": workflow.stage.value,
                            "updated_at": workflow.updated_at.isoformat().replace(
                                "+00:00", "Z"
                            ),
                            "guard_seconds": int(
                                STALE_EVIDENCE_ACTIVITY_GUARD.total_seconds()
                            ),
                            "approval_statuses": list(approval_statuses),
                        },
                    )
                )
                continue
            evidence = {
                "updated_at": workflow.updated_at.isoformat().replace(
                    "+00:00", "Z"
                ),
                "stale_for_seconds": int(
                    (now - workflow.updated_at).total_seconds()
                ),
                "ttl_seconds": int(
                    WORKFLOW_RETIREMENT_TTL.total_seconds()
                ),
                "approval_statuses": list(approval_statuses),
                "execution_evidence_statuses": list(evidence_statuses),
                "bulk_marker": "issue589_stale_with_evidence_bulk",
                "last_error": workflow.last_error,
                "consecutive_failures": workflow.consecutive_failures,
            }
            proposals.append(
                LifecycleProposal(
                    workflow.id,
                    workflow.status,
                    workflow.stage,
                    workflow.updated_at,
                    TERMINAL_REASON_RETIRED_STALE_EVIDENCE,
                    evidence,
                )
            )
        applied: tuple[LifecycleProposal, ...] = ()
        if not dry_run:
            apply_results = [
                self._apply_stale_evidence_proposal(proposal, now)
                for proposal in proposals
            ]
            applied = tuple(
                result
                for result in apply_results
                if isinstance(result, LifecycleProposal)
            )
            skipped.extend(
                result
                for result in apply_results
                if isinstance(result, LifecycleSkip)
            )
        stats_impact = {
            "note": (
                "report-only statistics denominator impact; statistics "
                "logic is not modified by this pass"
            ),
            "non_terminal_before": non_terminal_before,
            "non_terminal_after": (
                non_terminal_before - len(applied)
                if not dry_run
                else non_terminal_before - len(proposals)
            ),
            "retired_count": len(applied) if not dry_run else len(proposals),
        }
        return LifecycleReconcileReport(
            now=now,
            mode="dry-run" if dry_run else "apply",
            proposals=tuple(proposals),
            applied=applied,
            skipped=tuple(skipped),
            stats_impact=stats_impact,
        )

    def _apply_stale_evidence_proposal(
        self, proposal: LifecycleProposal, now: datetime
    ) -> LifecycleProposal | LifecycleSkip:
        """Issue #589: guarded apply for one stale-with-evidence retire.

        Same atomic compare-and-set contract as
        ``_apply_lifecycle_proposal`` — the workflow row and its
        execution_approvals evidence are re-read inside one BEGIN
        IMMEDIATE write transaction immediately before the terminal
        UPDATE; the proposal must still match the observed
        status/stage/updated_at version. The #57 guard "any
        execution_approvals row makes it stale" is deliberately NOT
        applied here (evidence rows are the #589 precondition), but the
        version match still fails closed on any concurrent mutation.
        The terminal UPDATE and the ``workflow_lifecycle_closed``
        audit event (with the ``_bulk`` reason and ``bulk_retire``
        marker) commit in the SAME transaction.
        """
        workflow_id = proposal.workflow_id
        timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            try:
                current = self.operations.load_workflow(workflow_id)
            except LookupError:
                return LifecycleSkip(
                    workflow_id,
                    "lifecycle_workflow_disappeared",
                    {"terminal_reason": proposal.terminal_reason},
                )
            approval_rows = conn.execute(
                "SELECT status FROM execution_approvals "
                "WHERE workflow_id = ? ORDER BY id",
                (workflow_id,),
            ).fetchall()
            evidence_still_present = any(
                str(row["status"]) in _STALE_EVIDENCE_APPROVAL_STATUSES
                for row in approval_rows
            )
            stale = (
                current.status is not proposal.from_status
                or current.stage is not proposal.from_stage
                or current.updated_at != proposal.from_updated_at
                or not evidence_still_present
            )
            if stale:
                return LifecycleSkip(
                    workflow_id,
                    "lifecycle_proposal_superseded",
                    {
                        "terminal_reason": proposal.terminal_reason,
                        "from_status": proposal.from_status.value,
                        "from_stage": proposal.from_stage.value,
                        "current_status": current.status.value,
                        "current_stage": current.stage.value,
                        "execution_evidence_still_present": (
                            evidence_still_present
                        ),
                    },
                )
            conn.execute(
                "UPDATE workflow_runs SET status = ?, stage = ?, "
                "pending_action = NULL, updated_at = ? WHERE id = ?",
                (
                    WorkflowStatus.COMPLETED.value,
                    WorkflowStage.COMPLETED.value,
                    timestamp,
                    workflow_id,
                ),
            )
            self.operations.record_audit_in_transaction(
                conn,
                "workflow_lifecycle_closed",
                {
                    "workflow_id": workflow_id,
                    "terminal_reason": proposal.terminal_reason,
                    "from_status": proposal.from_status.value,
                    "from_stage": proposal.from_stage.value,
                    "bulk_retire": True,
                    "evidence": dict(proposal.evidence),
                },
                now,
            )
        # Workflow-scoped open diagnostics are provably obsolete once the
        # owning workflow is terminal (same #57 F semantics).
        self._resolve_lifecycle_diagnostics(
            workflow_id, terminal_reason=proposal.terminal_reason, now=now
        )
        return proposal

    def select_base_occurrence_workflow(
        self, now: datetime
    ) -> WorkflowRun | None:
        """Issue #57 R3 (review 4943797761 blocker 1): select the
        reusable base workflow for a base automation occurrence with NO
        explicit workflow id — AFTER one bounded lifecycle reconcile
        pass.

        Reconciliation owns the FIRST word of the occurrence: an
        eligible stale pre-T2 zombie (e.g. a historical
        ``waiting/t24_finalized`` row whose candidates all kicked off)
        is terminalized here, so the selection below can never return
        it and the caller continues on the correct fresh/live base
        workflow — or creates a new one — within the SAME single
        invocation. Previously the CLI selected first and reconciled
        only inside ``resume(background=True)``, so one scheduled
        base scan occurrence could be consumed entirely by returning
        the just-terminalized zombie with no new scan work.

        The reconcile pass is deterministic, bounded and idempotent,
        and fails closed on any workflow with remote-execution
        evidence, so it can never disturb a live candidate being
        processed. Occurrences WITH an explicit workflow id (the
        candidate-scoped T-2 dispatcher) never arrive here and keep
        ``resume(background=True)``'s own reconcile.
        """
        now = _utc_datetime(now)
        self.reconcile_workflow_lifecycle(now)
        select_base = getattr(
            self.operations, "latest_automation_pre_t2_workflow", None
        )
        if callable(select_base):
            return select_base(
                updated_after=now - BASE_SELECTION_FRESHNESS
            )
        return self.operations.latest_active_workflow()

    def scan_batch_view(
        self, workflow_id: str, *, now: datetime
    ) -> ScanBatchView | None:
        """Issue #54: project the durable base-scan research state.

        Pure read over the workflow's prepared T-24 manifest and the
        research files on disk — the exact artifacts the #53
        candidate-scoped lineage machinery already treats as the
        per-candidate checkpoint. Returns ``None`` when the workflow
        has no completed ``prepare_t24`` attempt (nothing scanned yet).

        Determinism and idempotency: the remaining set and the bounded
        batch are recomputed from durable state on every call, ordered
        by :func:`rank_research_candidates` (deadline tier first, then
        market leadership); nothing is selected from
        in-memory or session-local state, so a retry, a timeout, or a
        later occurrence all hand out the identical next batch until
        research files land, and never re-hand out a candidate whose
        research file already exists.
        """

        now = _utc_datetime(now)
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return None
        try:
            manifest = _load_manifest(
                Path(str(prepared.output["candidates_json"]))
            )
        except (KeyError, OSError, ValueError):
            return None
        research_dir = Path(str(prepared.output.get("research_dir", "")))
        run = self.operations.load_workflow(workflow_id)

        researched: list[str] = []
        malformed: list[str] = []
        for candidate in manifest.candidates:
            path = research_dir / f"{candidate.candidate_key}.json"
            if not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(payload, Mapping):
                    raise ValueError("research document must be a JSON object")
            except (OSError, UnicodeError, ValueError):
                # Issue #53 R2 semantics: a malformed file fails its own
                # candidate closed for investigation; it is neither
                # counted completed nor blindly re-researched.
                malformed.append(candidate.candidate_key)
                continue
            researched.append(candidate.candidate_key)

        researched_set = set(researched)
        malformed_set = set(malformed)
        ranked = rank_research_candidates(manifest, now=now)
        remaining = tuple(
            candidate.candidate_key
            for candidate in ranked
            if candidate.candidate_key not in researched_set
            and candidate.candidate_key not in malformed_set
            and not _candidate_window_closed(candidate, now)
        )
        window_closed = tuple(
            candidate.candidate_key
            for candidate in manifest.candidates
            if candidate.candidate_key not in researched_set
            and candidate.candidate_key not in malformed_set
            and _candidate_window_closed(candidate, now)
        )
        return ScanBatchView(
            workflow_id=workflow_id,
            manifest_run_id=str(prepared.output.get("run_id", "")),
            research_dir=str(research_dir),
            workflow_stage=run.stage.value,
            batch_limit=SCAN_RESEARCH_BATCH_LIMIT,
            total_candidates=len(manifest.candidates),
            completed_keys=tuple(researched),
            remaining_keys=remaining,
            batch_keys=remaining[:SCAN_RESEARCH_BATCH_LIMIT],
            window_closed_keys=window_closed,
            malformed_keys=tuple(malformed),
            research_complete=not remaining and not malformed,
        )

    def record_scan_research_marker(
        self,
        workflow_id: str,
        *,
        candidate_key: str,
        stage: str,
        now: datetime,
    ) -> dict[str, Any]:
        """Issue #54 R3 (review 4945041512, blocker 2): durable,
        local-only Agent-boundary research-progress marker.

        The expensive T-24 web research happens AFTER the base
        occurrence's first ``daily-run`` returns, inside the OpenClaw
        session — a gateway hard kill there never reaches a second
        ``_record_background_occurrence`` call, so the file-backed
        checkpoints alone cannot say WHICH candidate/stage was in
        flight at the kill point. The scan Agent records
        ``candidate_started`` immediately before researching one
        candidate and ``candidate_completed`` right after its research
        JSON lands; both are append-only ``scan_research_progress``
        audit rows keyed by workflow/run/candidate, carrying no
        scheduling authority (this is observability, not a scheduler)
        and never touching remote services.
        """

        now = _utc_datetime(now)
        if stage not in ("started", "completed"):
            raise ValueError("stage must be 'started' or 'completed'")
        if not candidate_key.strip():
            raise ValueError("candidate_key must not be empty")
        view = self.scan_batch_view(workflow_id, now=now)
        if view is None:
            raise LookupError("workflow has no prepared T24 manifest")
        known = set().union(
            view.completed_keys,
            view.remaining_keys,
            view.batch_keys,
            view.window_closed_keys,
            view.malformed_keys,
        )
        if candidate_key not in known:
            raise LookupError(
                "candidate is not part of this workflow's T24 manifest"
            )
        payload = {
            "workflow_id": workflow_id,
            "manifest_run_id": view.manifest_run_id,
            "research_dir": view.research_dir,
            "candidate_key": candidate_key,
            "phase": "research_t24",
            "stage": stage,
        }
        self.operations.storage.record_audit(
            "scan_research_progress",
            payload,
            now,
        )
        return payload

    def scan_in_flight(
        self, workflow_id: str, *, now: datetime
    ) -> tuple[dict[str, Any], ...]:
        """Issue #54 R3: candidates whose research was in flight at a
        hard kill, derived from durable marker + checkpoint state.

        A candidate is in flight when its LATEST marker is
        ``started`` and nothing durable has superseded it since: a
        landed research file (complete or malformed — the file is the
        durable authority) or terminal window closure (kickoff − 60s,
        #53 expiry). Ordered oldest first; ``scan-progress`` surfaces
        the last entry as the single most-recent in-flight
        candidate/stage for post-mortems.
        """

        view = self.scan_batch_view(workflow_id, now=now)
        if view is None:
            return ()
        # Issue #54 R4 (review 4945411142, blocker 2): a landed research
        # file (complete or malformed) OR terminal window closure
        # (kickoff − 60s passed, #53 expiry semantics stop all research
        # churn) supersedes a stale started marker — a window-closed
        # candidate can never still be "in flight", and old hard-kill
        # markers must not accumulate in in_flight_keys across later
        # occurrences.
        superseded = (
            set(view.completed_keys)
            | set(view.malformed_keys)
            | set(view.window_closed_keys)
        )
        rows = self.operations.storage.conn.execute(
            "SELECT created_at, payload_json FROM audit_events "
            "WHERE kind = 'scan_research_progress' "
            "ORDER BY created_at, rowid"
        ).fetchall()
        latest: dict[str, dict[str, Any]] = {}
        order: dict[str, tuple[str, int]] = {}
        for index, row in enumerate(rows):
            try:
                payload = json.loads(str(row["payload_json"]))
            except ValueError:
                continue
            if not isinstance(payload, Mapping):
                continue
            if str(payload.get("workflow_id")) != workflow_id:
                continue
            key = str(payload.get("candidate_key") or "")
            if not key:
                continue
            latest[key] = {
                "candidate_key": key,
                "phase": str(payload.get("phase") or "research_t24"),
                "stage": str(payload.get("stage") or ""),
                "marked_at": str(row["created_at"]),
            }
            order[key] = (str(row["created_at"]), index)
        in_flight = tuple(
            latest[key]
            for key in sorted(
                (k for k, v in latest.items() if v["stage"] == "started"),
                key=lambda k: order[k],
            )
            if key not in superseded
        )
        return in_flight

    def ensure_scan_completed_marker(
        self,
        workflow_id: str,
        *,
        candidate_key: str,
        now: datetime,
    ) -> bool:
        """Issue #96 R4 (review 5020558019 P1): idempotently ensure the
        #54 ``completed`` marker exists for a candidate whose T-24
        work is already terminally accounted.

        Normal success ordering is promote → terminal receipt →
        ``completed`` marker; a hard kill between the durable terminal
        row and the marker leaves the candidate's LATEST marker stuck
        at ``started`` forever, because ``dangling_spawned_tasks`` no
        longer reports it (any non-SPAWNED terminal row removes the
        candidate), so ``reconcile_terminal_accounting`` is never
        invoked for it. This helper heals that window independently
        of "dangling SPAWNED": it inspects the marker rows directly
        (NOT ``scan_in_flight`` — a landed research file already
        supersedes the started marker for in-flight purposes, which
        is exactly why the stale marker needs explicit closure). A
        write happens only when the candidate's LATEST marker is
        still ``started``. Returns True when a marker was written.
        """
        rows = self.operations.storage.conn.execute(
            "SELECT payload_json FROM audit_events "
            "WHERE kind = 'scan_research_progress' "
            "ORDER BY created_at, rowid"
        ).fetchall()
        latest_stage: str | None = None
        for row in rows:
            try:
                payload = json.loads(str(row["payload_json"]))
            except ValueError:
                continue
            if not isinstance(payload, Mapping):
                continue
            if str(payload.get("workflow_id")) != workflow_id:
                continue
            if str(payload.get("candidate_key") or "") != candidate_key:
                continue
            latest_stage = str(payload.get("stage") or "")
        if latest_stage != "started":
            return False
        self.record_scan_research_marker(
            workflow_id,
            candidate_key=candidate_key,
            stage="completed",
            now=now,
        )
        return True

    def _lifecycle_fail_closed_skip(
        self, run: WorkflowRun
    ) -> LifecycleSkip | None:
        """Issue #57 C: ambiguous remote state is never auto-completed."""
        if run.stage in _LIFECYCLE_REMOTE_OBLIGATION_STAGES:
            return LifecycleSkip(
                run.id,
                "workflow_stage_has_remote_obligation",
                {
                    "status": run.status.value,
                    "stage": run.stage.value,
                },
            )
        approval_statuses = self._workflow_execution_evidence(run.id)
        if approval_statuses:
            # Any execution_approvals row is local evidence of a possible
            # remote submission: 'approved' may be mid-flight, 'consumed'
            # has a live remote order, even 'invalidated' may have
            # reached the venue before the local failure. Fail closed.
            return LifecycleSkip(
                run.id,
                "workflow_has_execution_evidence",
                {
                    "status": run.status.value,
                    "stage": run.stage.value,
                    "approval_statuses": list(approval_statuses),
                },
            )
        return None

    def _workflow_execution_evidence(
        self, workflow_id: str
    ) -> tuple[str, ...]:
        rows = self.operations.conn.execute(
            "SELECT status FROM execution_approvals "
            "WHERE workflow_id = ? ORDER BY id",
            (workflow_id,),
        ).fetchall()
        return tuple(str(row["status"]) for row in rows)

    def _lifecycle_expiry_proposal(
        self, run: WorkflowRun, now: datetime
    ) -> tuple[LifecycleProposal | None, LifecycleSkip | None]:
        """Issue #57 A/B: pre-trade expiry over stored manifest evidence.

        The workflow's own prepared T24 manifest is the authority: when
        every candidate is past its usable trading window (kickoff −
        60s, identical to #53 kickoff-relative terminality and the #55
        durable scheduler cutoff) the workflow can no longer produce or
        execute any strategy, so it is terminally expired. Returns
        ``(None, None)`` for a live workflow still inside a usable
        window, ``(None, skip)`` when terminality cannot be proven from
        local evidence (fail closed), and a proposal otherwise."""
        if run.stage not in _LIFECYCLE_PRE_TRADE_STAGES:
            return None, None
        prepared = self._latest_attempt(
            run.id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return None, self._lifecycle_evidence_unavailable_skip(run)
        try:
            manifest = _load_manifest(
                Path(str(prepared.output["candidates_json"]))
            )
        except (OSError, ValueError):
            return None, self._lifecycle_evidence_unavailable_skip(run)
        cutoffs = {
            candidate.candidate_key: t2_usable_until(candidate.kickoff_utc)
            for candidate in manifest.candidates
        }
        if any(cutoff > now for cutoff in cutoffs.values()):
            # At least one candidate is still inside its usable window:
            # live workflow, lifecycle reconciliation must not touch it.
            return None, None
        terminal_reason = (
            TERMINAL_REASON_APPROVAL_EXPIRED
            if run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
            else TERMINAL_REASON_ALL_CANDIDATES_EXPIRED
        )
        from_updated_at = run.updated_at
        evidence = {
            "candidate_count": len(manifest.candidates),
            "expired_candidate_keys": sorted(cutoffs),
            "window_cutoffs": {
                key: cutoff.isoformat().replace("+00:00", "Z")
                for key, cutoff in cutoffs.items()
            },
            "now": now.isoformat().replace("+00:00", "Z"),
        }
        return (
            LifecycleProposal(
                run.id,
                run.status,
                run.stage,
                from_updated_at,
                terminal_reason,
                evidence,
            ),
            None,
        )

    @staticmethod
    def _lifecycle_evidence_unavailable_skip(run: WorkflowRun) -> LifecycleSkip:
        return LifecycleSkip(
            run.id,
            "lifecycle_evidence_unavailable",
            {"status": run.status.value, "stage": run.stage.value},
        )

    def _lifecycle_retirement_proposal(
        self, run: WorkflowRun, now: datetime
    ) -> LifecycleProposal | None:
        """Issue #57 D: retire abandoned BLOCKED/FAILED workflows after
        the documented TTL. Every scheduler-driven retry refreshes
        ``updated_at``, so a row this old is deterministically abandoned."""
        if run.updated_at + WORKFLOW_RETIREMENT_TTL > now:
            return None
        evidence = {
            "updated_at": run.updated_at.isoformat().replace("+00:00", "Z"),
            "abandoned_for_seconds": int(
                (now - run.updated_at).total_seconds()
            ),
            "ttl_seconds": int(WORKFLOW_RETIREMENT_TTL.total_seconds()),
            "last_error": run.last_error,
            "consecutive_failures": run.consecutive_failures,
        }
        return LifecycleProposal(
            run.id,
            run.status,
            run.stage,
            run.updated_at,
            TERMINAL_REASON_RETIRED_TTL,
            evidence,
        )

    def _apply_lifecycle_proposal(
        self, proposal: LifecycleProposal, now: datetime
    ) -> LifecycleProposal | LifecycleSkip:
        """Perform one proposed terminal transition with atomic recheck.

        Issue #57 R2 (review blocker 3): apply is guarded by a
        compare-and-set. Under one BEGIN IMMEDIATE write transaction the
        workflow row and its execution_approvals evidence are re-read
        immediately before the terminal UPDATE; the proposal must still
        match the observed status/stage/updated_at version and no
        remote-execution evidence may have appeared since the scan. Any
        mismatch fails closed as a reported skip and mutates nothing.

        Issue #57 R3 (review 4943797761 blocker 2): the guarded terminal
        UPDATE and its ``workflow_lifecycle_closed`` audit commit in ONE
        transaction (see ``record_audit_in_transaction``), so the row and
        its only machine-readable terminal reason are always durable
        together or not at all.

        The guarded update touches only status/stage/pending_action;
        stage attempts, diagnostics history, artifacts, ``last_error``
        and the failure counter are preserved as history."""
        workflow_id = proposal.workflow_id
        timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            try:
                # Deserialized through the production loader on the SAME
                # connection, i.e. inside this write transaction: the
                # re-read observes exactly the state the guarded UPDATE
                # below would act on.
                current = self.operations.load_workflow(workflow_id)
            except LookupError:
                return LifecycleSkip(
                    workflow_id,
                    "lifecycle_workflow_disappeared",
                    {"terminal_reason": proposal.terminal_reason},
                )
            approval_rows = conn.execute(
                "SELECT status FROM execution_approvals "
                "WHERE workflow_id = ? ORDER BY id",
                (workflow_id,),
            ).fetchall()
            stale = (
                current.status is not proposal.from_status
                or current.stage is not proposal.from_stage
                or current.updated_at != proposal.from_updated_at
                or bool(approval_rows)
            )
            if stale:
                return LifecycleSkip(
                    workflow_id,
                    "lifecycle_proposal_superseded",
                    {
                        "terminal_reason": proposal.terminal_reason,
                        "from_status": proposal.from_status.value,
                        "from_stage": proposal.from_stage.value,
                        "current_status": current.status.value,
                        "current_stage": current.stage.value,
                        "has_execution_approvals": bool(approval_rows),
                    },
                )
            conn.execute(
                "UPDATE workflow_runs SET status = ?, stage = ?, "
                "pending_action = NULL, updated_at = ? WHERE id = ?",
                (
                    WorkflowStatus.COMPLETED.value,
                    WorkflowStage.COMPLETED.value,
                    timestamp,
                    workflow_id,
                ),
            )
            # Issue #57 R3 (review 4943797761 blocker 2): the closure
            # audit is the ONLY machine-readable terminal reason (there
            # is deliberately no ARCHIVED/reason column), so it commits
            # in the SAME transaction as the guarded terminal UPDATE. If
            # this insert fails, the whole transaction rolls back and the
            # workflow is never left COMPLETED without its closure
            # reason — the crash window between two separate commits is
            # gone.
            self.operations.record_audit_in_transaction(
                conn,
                "workflow_lifecycle_closed",
                {
                    "workflow_id": workflow_id,
                    "terminal_reason": proposal.terminal_reason,
                    "from_status": proposal.from_status.value,
                    "from_stage": proposal.from_stage.value,
                    "evidence": dict(proposal.evidence),
                },
                now,
            )
        # Idempotent follow-up enrichment: per-candidate expired_no_trade
        # evidence and workflow-scoped diagnostic resolution run after the
        # atomic closure commit. A crash here can be repaired by a later
        # pass because the authoritative terminal state + reason are
        # already durable together; these never lose information.
        if proposal.terminal_reason in {
            TERMINAL_REASON_ALL_CANDIDATES_EXPIRED,
            TERMINAL_REASON_APPROVAL_EXPIRED,
        }:
            # Enrich with the idempotent per-candidate expired_no_trade
            # evidence (#53 semantics) for candidates that never
            # finalized under their current lineage.
            self._record_lifecycle_candidate_expiries(workflow_id, now)
        self._resolve_lifecycle_diagnostics(
            workflow_id, terminal_reason=proposal.terminal_reason, now=now
        )
        return proposal

    def _resolve_lifecycle_diagnostics(
        self,
        workflow_id: str,
        *,
        terminal_reason: str,
        now: datetime,
    ) -> tuple[int, ...]:
        """Issue #57 F: resolve ONLY diagnostics scoped to this exact
        workflow once it can provably no longer act.

        A terminalized workflow cannot act again, so any open diagnostic
        whose scope is exactly this workflow (scope_type='workflow',
        scope_id=<id>) is provably obsolete — e.g. the BLOCKED repeated-
        failure or T-2 lineage blocker whose recommendation says
        "investigate before resuming this workflow". Market/global-scoped
        or other-workflow diagnostics are never touched here: general
        stale-health policy is issue #56 and stays out of scope."""
        resolved: list[int] = []
        with self.operations.storage.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM diagnostics "
                "WHERE scope_type = 'workflow' AND scope_id = ? "
                "AND status = 'open' ORDER BY id",
                (workflow_id,),
            ).fetchall()
            for row in rows:
                self.operations.resolve_diagnostic_in_transaction(
                    conn,
                    int(row["id"]),
                    evidence={
                        "reason": terminal_reason,
                        "resolved_by": "workflow_lifecycle_reconcile",
                        "workflow_terminal": True,
                    },
                    now=now,
                )
                resolved.append(int(row["id"]))
        return tuple(resolved)

    def _record_lifecycle_candidate_expiries(
        self, workflow_id: str, now: datetime
    ) -> None:
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return
        try:
            manifest = _load_manifest(
                Path(str(prepared.output["candidates_json"]))
            )
        except (OSError, ValueError):
            return
        assessment = self._assess_t24_lineage(workflow_id)
        if (
            assessment.state is _LineageState.INVALID
            or assessment.manifest is None
        ):
            return
        self._record_closed_candidate_expiries(
            workflow_id, manifest, assessment, now
        )

    def _record_background_occurrence(
        self,
        result: AdvanceResult,
        now: datetime,
    ) -> AdvanceResult:
        visible = result
        if result.status is WorkflowStatus.ACTIVE:
            visible = replace(result, status=WorkflowStatus.WAITING)
        elif result.status is WorkflowStatus.FAILED:
            visible = replace(result, status=WorkflowStatus.BLOCKED)
        directive = (
            self._t2_directive(result.workflow_id, result.candidate_key)
            if result.candidate_key is not None
            else build_base_directive(result.workflow_id, base_scheduled_for(now))
        )
        if directive.kind is AutomationKind.BASE:
            # Issue #55: every base occurrence re-persists this workflow's
            # future T-2 directives (idempotent) so durable scheduled work
            # exists even for workflows prepared before this change and
            # regardless of whether the research phase later times out.
            persist_future_t2_directives(
                self.operations,
                self._directives(result.workflow_id),
                now=now,
                competition_by_market=self._competition_map(result.workflow_id),
                no_trade_competitions=self.no_trade_competitions,
            )
        scheduled_for = directive.scheduled_for
        finding = {
            "blockers": list(visible.blockers),
            "persisted_workflow_status": result.status.value,
            "required_action": visible.required_action,
            "workflow_stage": visible.stage.value,
            "workflow_status": visible.status.value,
        }
        retry_later_failure = False
        workflow_run: WorkflowRun | None = None
        # Issue #130: an explicit candidate-terminal no_trade outcome is
        # NOT a failure classification even though its scoped result
        # carries a human-facing blocker message — the row below records
        # a terminal completed(terminal_no_trade) outcome instead.
        # Issue #132: the decision is resolved from the candidate-scoped
        # finalize decision (current lineage, empty recommendations) —
        # the same derivation the read side uses — so a sibling-driven
        # workflow-level approve_trade advertisement on the result can
        # never leak into THIS candidate's durable row.
        terminal_no_trade = directive.kind is AutomationKind.T2 and (
            result.candidate_terminal_no_trade
            or (
                result.candidate_key is not None
                and self._candidate_finalize_is_no_trade(
                    result.workflow_id, result.candidate_key
                )
            )
        )
        if (
            not terminal_no_trade
            and (
                result.status is WorkflowStatus.FAILED
                or result.required_action == "investigate"
                or bool(result.blockers)
                or result.current_retry_later
            )
        ):
            # Issue #55 R2 (review blocker 1): classify the failure with
            # the real #49 classifier before mapping it to durable state.
            # Issue #120: the requeue DECISION now consumes only the
            # explicit current-occurrence signal on the result —
            # result.current_retry_later is set exclusively by this
            # occurrence's _perform() catching a NEW retry-later-classed
            # exception. The durable row's last_error is still read
            # below, but only as retry-reason text / diagnostic
            # evidence — a stale persisted last_error with no new
            # failure this tick can no longer masquerade as a fresh
            # transient failure and requeue/stop forever. Deterministic
            # / integrity failures (BLOCKED, a last_error outside the
            # retry-later class) stay terminal exactly as before.
            workflow_run = self.operations.load_workflow(result.workflow_id)
            # Issue #120 (review P0): the requeue DECISION consumes ONLY
            # the explicit current-occurrence signal on the result —
            # never a reclassification of workflow_runs.last_error.
            # Post-#105 sibling candidate lanes share this workflow row,
            # so reclassifying from workflow-level last_error could leak
            # another lane's historical error into this candidate's
            # outcome. last_error below is retry-reason text only.
            retry_later_failure = (
                directive.kind is AutomationKind.T2
                and result.current_retry_later
                and workflow_run.status
                in (WorkflowStatus.ACTIVE, WorkflowStatus.FAILED)
            )
            automation_status = "scheduled" if retry_later_failure else "failed"
        elif terminal_no_trade:
            # Issue #130: a candidate that finalized no_trade inside its
            # T-2 window is TERMINAL for its durable automation row: the
            # row completes immediately with an explicit terminal reason
            # and required_action "none" (NOT the visible wait_t2), so
            # reconcile never re-arms it as premature-completion work and
            # the dispatcher never reclaims it until a wrong missed mark.
            automation_status = "completed"
        elif (
            directive.kind is AutomationKind.T2
            and result.required_action == "wait_t2"
            and now < scheduled_for
        ):
            automation_status = "scheduled"
        elif (
            directive.kind is AutomationKind.T2
            and result.required_action == "approve_trade"
            and self.auto_execute
        ):
            # Issue #127 review P0-3: with auto-execute enabled, reaching
            # the approval gate is NOT a terminal outcome for the durable
            # T-2 row — the remote attempt (daily-auto-execute) has not
            # happened yet. The row stays non-terminal ``running`` (claim
            # lease/ownership unchanged) and the auto-execute tail owns
            # the terminal transition: success/deterministic terminal ->
            # completed/failed; PreSubmissionFailure -> the existing
            # retryable requeue (backoff + failure_count); remote-unknown /
            # remote-confirmed-local-incomplete -> fail closed with the
            # Account Trust Gate. Terminalizing here would strand the row
            # as completed before the attempt, silently losing the trade.
            automation_status = "running"
        elif (
            directive.kind is AutomationKind.T2
            and result.required_action in ("research_t2", "research_t24")
        ):
            # Issue #54 R3 (review 4945041512, blocker 1): a candidate
            # claimed by the durable T-2 dispatcher whose T-24 research
            # is still missing (deferred from a bounded base batch whose
            # T-2 window opened before the next base slot) is mid
            # in-candidate catch-up, NOT terminal: the claimed occurrence
            # row must stay non-terminal ``running`` exactly like the
            # research_t2 ladder steps, so the same dispatcher session
            # continues the same claimed row (rerun the candidate command
            # after writing the T-24 checkpoint) instead of the row being
            # falsely terminalized as ``completed`` with the scheduler
            # work silently consumed while neither T-24 nor T-2 research
            # actually finished.
            automation_status = "running"
        else:
            automation_status = "completed"
        occurrence_key = automation_run_id(directive)
        if retry_later_failure:
            # Issue #55 R2: re-queue the same durable row as retryable
            # scheduled work — lease released, bounded claim accounting
            # preserved — so the next dispatcher tick reclaims it.
            requeue_retryable_t2_occurrence(
                self.operations,
                run_id=occurrence_key,
                directive=directive,
                finding={
                    **finding,
                    "claim_released": True,
                    "last_error": (
                        None
                        if workflow_run is None
                        else workflow_run.last_error
                    ),
                    "retry_later": True,
                },
                now=now,
            )
        else:
            record_automation_result(
                self.operations,
                run_id=occurrence_key,
                directive=directive,
                status=automation_status,
                finding=(
                    # Issue #130: the terminal finding must carry a
                    # terminal required_action/reason pair — reconcile
                    # and t2_occurrence_outcome key off exactly these.
                    {
                        **finding,
                        "reason": "terminal_no_trade",
                        "required_action": "none",
                    }
                    if terminal_no_trade
                    else finding
                ),
                now=now,
            )
        if directive.kind is AutomationKind.BASE:
            # Issue #54: every base occurrence — success, bounded-batch
            # progress, or failure — leaves a durable machine-readable
            # progress snapshot in the audit trail, so a timed-out or
            # crashing scan can never silently strand multi-slot gaps:
            # the next occurrence (or an operator running scan-progress)
            # sees exactly how many candidates completed, how many
            # remain, and what blocked the run.
            view = self.scan_batch_view(result.workflow_id, now=now)
            if view is not None:
                self.operations.storage.record_audit(
                    "base_scan_batch_progress",
                    {
                        **view.payload(),
                        "required_action": visible.required_action,
                        "blockers": list(visible.blockers),
                        "workflow_status": visible.status.value,
                    },
                    now,
                )
        return visible

    def _t2_directive(
        self, workflow_id: str, candidate_key: str
    ) -> AutomationDirective:
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            raise LookupError("T24 preparation output is missing")
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        candidate = _candidate(manifest, candidate_key)
        return build_t2_directive(
            workflow_id,
            candidate.market_id,
            candidate.kickoff_utc,
            auto_execute=self.auto_execute,
        )

    def status(
        self,
        workflow_id: str,
        *,
        candidate_key: str | None = None,
        now: datetime | None = None,
    ) -> AdvanceResult:
        run = self.operations.load_workflow(workflow_id)
        if (
            candidate_key is not None
            and self._candidate_finalize_is_no_trade(workflow_id, candidate_key)
        ):
            # Issue #132 R2 (review P0-1): candidate-scoped status reads
            # mirror _resume() — a candidate whose current evidence
            # chain finalized no_trade reports its own terminal action,
            # never the sibling-driven workflow-level advertisement.
            return replace(
                self._result(
                    run,
                    candidate_key=candidate_key,
                    required_action="none",
                    automation_directives=(
                        ()
                        if run.status is WorkflowStatus.COMPLETED
                        else (self._t2_directive(workflow_id, candidate_key),)
                    ),
                ),
                candidate_terminal_no_trade=True,
                blockers=(
                    (
                        f"candidate {candidate_key} T-2 review "
                        "finalized no_trade; the candidate is terminal "
                        "for this workflow"
                    ),
                ),
            )
        if (
            run.status is WorkflowStatus.WAITING
            and run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
        ):
            if candidate_key is not None:
                # Issue #53 R2 (review blocker 2): a candidate-scoped
                # status at the approval gate evaluates that candidate's
                # own evidence chain first, so a changed/missing/
                # malformed sibling fails the sibling closed without
                # invalidating this candidate's unchanged approval. The
                # candidate's own malformed research still fails closed
                # exactly like the workflow-wide gate.
                own = self._assess_t24_lineage(
                    run.id, candidate_key=candidate_key
                )
                if own.state is _LineageState.INVALID:
                    return self._result(
                        run,
                        candidate_key=candidate_key,
                        stage=WorkflowStage.AWAITING_T24_RESEARCH,
                        required_action="investigate",
                        blockers=(own.error or "T24 lineage is invalid",),
                        automation_directives=(),
                    )
                derived, _window_expired = (
                    self._candidate_scoped_approval_with_expiry(
                        run, candidate_key, now
                    )
                )
                if derived is not None:
                    return derived
            lineage = self._waiting_lineage(run.id)
            if lineage.state is _WaitingLineageState.MISSING:
                return self._result(
                    run,
                    candidate_key=candidate_key,
                    stage=WorkflowStage.AWAITING_T24_RESEARCH,
                    required_action="research_t24",
                    automation_directives=(),
                )
            if lineage.state is _WaitingLineageState.INVALID:
                return self._result(
                    run,
                    candidate_key=candidate_key,
                    stage=WorkflowStage.AWAITING_T24_RESEARCH,
                    required_action="investigate",
                    blockers=(lineage.error or "T24 lineage is invalid",),
                    automation_directives=(),
                )
            if lineage.state is _WaitingLineageState.CHANGED:
                return self._result(
                    run,
                    candidate_key=candidate_key,
                    required_action="investigate",
                    blockers=(
                        "T24 lineage changed; resume the candidate-scoped "
                        "workflow before approving a trade",
                    ),
                    automation_directives=(),
                )
        if candidate_key is not None and run.status not in {
            WorkflowStatus.BLOCKED,
            WorkflowStatus.FAILED,
            WorkflowStatus.COMPLETED,
        }:
            # Issue #47: candidate-scoped approval/execution eligibility.
            # A candidate that finalized T-2 with a recommendation and a
            # ready preflight under the current lineage may approve/auto-
            # execute without waiting for later-kickoff candidates. Batch
            # workflow terminality/completion stays workflow-wide and is
            # still enforced by _all_candidates_terminal elsewhere.
            derived, _window_expired = (
                self._candidate_scoped_approval_with_expiry(
                    run, candidate_key, now
                )
            )
            if derived is not None:
                return derived
        return self._result(run, candidate_key=candidate_key)

    def _sync(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        fingerprint = _fingerprint(
            {"stage": "sync", "workflow_id": run.id, "now": now}
        )
        return self._perform(
            run,
            stage=WorkflowStage.SYNCING,
            fingerprint=fingerprint,
            action=lambda: self.actions.sync_and_settle(now),
            next_stage=WorkflowStage.HEALTH_CHECKED,
            now=now,
            operation="sync",
        )[1]

    def _health(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        sync = self._latest_attempt(run.id, WorkflowStage.SYNCING, "sync")
        fingerprint = _fingerprint(
            {
                "stage": "health",
                "workflow_id": run.id,
                "now": now,
                "sync": None if sync is None else sync.output,
            }
        )
        return self._perform(
            run,
            stage=WorkflowStage.HEALTH_CHECKED,
            fingerprint=fingerprint,
            action=lambda: self.actions.health(now),
            next_stage=WorkflowStage.SCANNED,
            now=now,
            operation="health",
        )[1]

    def _prepare_t24(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        excluded_market_ids = self._covered_market_ids(run.id, now)
        fingerprint = _fingerprint(
            {
                "stage": "prepare_t24",
                "workflow_id": run.id,
                "hours": self.horizon_hours,
                "now": now,
                "excluded_market_ids": excluded_market_ids,
            }
        )
        completed, outcome = self._perform(
            run,
            stage=WorkflowStage.SCANNED,
            fingerprint=fingerprint,
            action=lambda: self.actions.prepare_t24(
                self.horizon_hours,
                now,
                excluded_market_ids=excluded_market_ids,
            ),
            next_stage=WorkflowStage.AWAITING_T24_RESEARCH,
            now=now,
            operation="prepare_t24",
        )
        if outcome.required_action != "none":
            return outcome
        if completed is None or completed.output is None:
            return self._result(
                self.operations.load_workflow(run.id),
                required_action="investigate",
                blockers=("T24 preparation output is missing",),
            )
        self._bind_daily_run(
            run.id,
            run_id=str(completed.output["run_id"]),
            run_dir=str(completed.output["run_dir"]),
            now=now,
        )
        manifest = _load_manifest(Path(str(completed.output["candidates_json"])))
        # Issue #55: the manifest is the moment durable T-2 scheduling
        # state is born. Persist every future directive now — before any
        # research runs — so a later Agent timeout cannot lose the work.
        persist_future_t2_directives(
            self.operations,
            _t2_directives(
                run.id,
                manifest,
                auto_execute=self.auto_execute,
                no_trade_competitions=self.no_trade_competitions,
            ),
            now=now,
            competition_by_market=_competition_by_market(manifest),
            no_trade_competitions=self.no_trade_competitions,
        )
        if not manifest.candidates:
            return self._await_t24_research(
                self.operations.load_workflow(run.id), now, candidate_key
            )
        self._set_pending(run.id, "research_t24", now)
        return self._result(
            self.operations.load_workflow(run.id),
            required_action="research_t24",
        )

    def _covered_market_ids(
        self, workflow_id: str, now: datetime
    ) -> tuple[str, ...]:
        covered: set[str] = set()
        for other in self.operations.active_workflows(exclude_id=workflow_id):
            prepared = self._latest_attempt(
                other.id, WorkflowStage.SCANNED, "prepare_t24"
            )
            if prepared is None or prepared.output is None:
                continue
            manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
            covered.update(
                candidate.market_id
                for candidate in manifest.candidates
                if candidate.kickoff_utc > now
            )
        return tuple(sorted(covered))

    def _await_t24_research(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        prepared = self._latest_attempt(
            run.id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return self._result(
                run,
                required_action="investigate",
                blockers=("T24 preparation output is missing",),
            )
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        if not any(candidate.kickoff_utc > now for candidate in manifest.candidates):
            self._update_run(
                run.id,
                status=WorkflowStatus.COMPLETED,
                stage=WorkflowStage.COMPLETED,
                pending_action=None,
                now=now,
            )
            self.operations.storage.record_audit(
                "workflow_expired_no_future_candidates",
                {
                    "workflow_id": run.id,
                    "run_id": prepared.output.get("run_id"),
                    "candidate_count": len(manifest.candidates),
                },
                now,
            )
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="none",
                artifacts=_artifact_paths(prepared.output),
                automation_directives=(),
            )
        lineage = self._assess_t24_lineage(
            run.id, candidate_key=candidate_key
        )
        if lineage.state is _LineageState.INVALID:
            return self._fail_t24_lineage(
                run,
                now,
                candidate_key,
                error=lineage.error or "T24 lineage is invalid",
                evidence=lineage.evidence or {},
            )
        if lineage.state is not _LineageState.MISSING:
            # Issue #53: paper trail for kickoff-relative terminality —
            # record the terminal expired_no_trade outcome of every
            # window-closed candidate that never finalized T2 under its
            # current lineage (idempotent per workflow/candidate).
            self._record_closed_candidate_expiries(
                run.id, manifest, lineage, now
            )
        if lineage.state is _LineageState.MISSING:
            self._set_pending(run.id, "research_t24", now)
            # Issue #54 R3 (review 4945041512, blocker 1): keep the
            # candidate scope on this result — a claimed candidate whose
            # workflow still sits at awaiting_t24_research/t24_finalized
            # must update ITS OWN durable T-2 row (non-terminal running
            # catch-up), never fall through to the base directive.
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="research_t24",
                artifacts=_artifact_paths(prepared.output),
                automation_directives=(),
            )
        # Issue #53: candidate-progressive T24 gate. Any candidate whose
        # own research is present may be finalized now; siblings still
        # missing research keep research_t24 pending via _advance_t2's
        # batch view without blocking these candidates' own T-2 tracks.
        # Window-closed candidates are excluded entirely (churn stop:
        # late-arriving research for an expired candidate must not
        # trigger batch re-finalization).
        digests = self._active_research_digests(manifest, lineage, now)
        if not digests:
            self._set_pending(run.id, "research_t24", now)
            # Issue #54 R3: same candidate-scope preservation as the
            # MISSING path above (see review 4945041512 blocker 1).
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="research_t24",
                artifacts=_artifact_paths(prepared.output),
                automation_directives=(),
            )
        if self._finalize_covers_all(run.id, digests):
            # Issue #53 churn stop: every active candidate's current
            # research is already covered by a completed batch finalize
            # (e.g. a sibling merely aged out of its window, or a restart
            # after finalize) — advance without re-running finalize_t24.
            self._update_run(
                run.id,
                status=WorkflowStatus.ACTIVE,
                stage=WorkflowStage.AWAITING_T2_WINDOW,
                pending_action=None,
                now=now,
            )
            return self._result(
                self.operations.load_workflow(run.id),
                required_action="none",
            )
        fingerprint = _t24_finalize_fingerprint(
            run.id,
            str(prepared.output["run_id"]),
            Path(str(prepared.output["candidates_json"])),
            digests,
        )
        _, outcome = self._perform(
            run,
            stage=WorkflowStage.T24_FINALIZED,
            fingerprint=fingerprint,
            action=lambda: self.actions.finalize_t24(
                str(prepared.output["run_id"]), now
            ),
            next_stage=WorkflowStage.AWAITING_T2_WINDOW,
            now=now,
            operation="finalize_t24",
            # Issue #54 R5 (review 4945518927, P0): preserve the candidate
            # scope through the catch-up finalization too. Without it a
            # finalize_t24 failure returned a BASE-scoped result, so the
            # claimed T-2 row kept its live lease instead of being
            # requeued scheduled (#49 retry-later) or terminally failed,
            # and the base occurrence row absorbed the candidate failure.
            # The batch finalize readers (_finalize_covers_digest,
            # _latest_attempt with no candidate filter, fingerprints)
            # never filter on this output field, so recording the
            # triggering candidate on the attempt is safe.
            candidate_key=candidate_key,
            extra_output={
                "research_fingerprint": fingerprint,
                "research_digests": digests,
            },
        )
        return outcome

    def _advance_t2(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        prepared = self._latest_attempt(
            run.id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return self._result(
                run,
                required_action="investigate",
                blockers=("T24 preparation output is missing",),
            )
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        if not manifest.candidates:
            return self._report_and_complete(run, now, None)
        directives = _t2_directives(
            run.id, manifest, auto_execute=self.auto_execute
        )
        # Issue #53 R2 (review blocker 2): a candidate-scoped T-2 track
        # assesses only its own research chain: a malformed sibling file
        # must fail that sibling closed, never this candidate's path.
        assessment = self._assess_t24_lineage(
            run.id, candidate_key=candidate_key
        )
        if assessment.state is _LineageState.INVALID:
            return self._fail_t24_lineage(
                run,
                now,
                candidate_key,
                error=assessment.error or "T24 lineage is invalid",
                evidence=assessment.evidence or {},
            )
        digests = dict(assessment.digests)

        if candidate_key is None:
            # Issue #53: batch-wide view. Siblings still missing their own
            # T24 research (and still inside their usable window) keep
            # research_t24 pending, but that no longer gates candidates
            # whose research is already complete: their per-market T-2
            # tracks advance independently below.
            pending_research = tuple(
                candidate.candidate_key
                for candidate in manifest.candidates
                if candidate.candidate_key not in digests
                and not _candidate_window_closed(candidate, now)
            )
            if pending_research:
                self._set_pending(run.id, "research_t24", now)
                return self._result(
                    self.operations.load_workflow(run.id),
                    required_action="research_t24",
                    automation_directives=directives,
                )
            finalize_digests = self._active_research_digests(
                manifest, assessment, now
            )
            if not self._finalize_covers_all(run.id, finalize_digests):
                return self._await_t24_research(run, now, candidate_key)
            # Issue #53 R2 (review blocker 1): the base occurrence — not a
            # second per-candidate occurrence the scheduler may never run —
            # reconciles candidates whose usable window has closed: it
            # records the idempotent expired_no_trade outcome and then
            # evaluates workflow-wide terminality, driving the batch to
            # approval (ready sibling exists) or report/completion (none)
            # instead of returning wait_t2 forever.
            self._record_closed_candidate_expiries(
                run.id, manifest, assessment, now
            )
            if self._all_candidates_terminal(
                run.id, manifest, now=now, assessment=assessment
            ):
                return self._finish_without_recommendation(
                    run.id, now, None, directives
                )
            self._set_pending(run.id, "wait_t2", now)
            return self._result(
                self.operations.load_workflow(run.id),
                required_action="wait_t2",
                automation_directives=directives,
            )

        candidate = _candidate(manifest, candidate_key)
        scheduled_for = t2_scheduled_for(candidate.kickoff_utc)
        if now < scheduled_for:
            return self._result(
                run,
                candidate_key=candidate_key,
                required_action="wait_t2",
                automation_directives=directives,
            )

        if _candidate_window_closed(candidate, now):
            # Issue #53: kickoff-relative terminality. Past the usable
            # trading window (kickoff − 60s, matching the T2 strategy
            # expiry) the candidate can no longer produce or execute any
            # strategy: it becomes terminally expired_no_trade and all
            # research/finalize churn for it stops (requirements 5/6).
            lineages = self._candidate_lineages(run.id, manifest, assessment)
            lineage = lineages.get(candidate_key)
            finalized = (
                None
                if lineage is None
                else self._latest_attempt(
                    run.id,
                    WorkflowStage.T2_FINALIZED,
                    "finalize_t2",
                    candidate_key,
                    lineage=lineage,
                )
            )
            if finalized is None or finalized.output is None:
                self._record_expired_no_trade(run.id, candidate, now)
            # Issue #130: a window-closed candidate is terminally
            # untradeable (expired_no_trade even when an older finalize
            # exists) — the durable T-2 row must terminalize now, not
            # loop back to claimable wait_t2 work.
            return self._finish_without_recommendation(
                run.id,
                now,
                candidate_key,
                directives,
                candidate_terminal_no_trade=True,
            )

        research_digest = digests.get(candidate_key)
        if research_digest is None:
            # Issue #53: only this candidate's own missing T24 research
            # blocks its own T-2 track (fail closed); its siblings'
            # tracks are unaffected.
            self._set_pending(run.id, "research_t24", now)
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="research_t24",
                automation_directives=directives,
            )
        # Issue #53: candidate-scoped T24 lineage. The fingerprint chains
        # this candidate's T2 track to its own T24 research digest only:
        # sibling research arriving or changing later never invalidates
        # this candidate's completed T2/preflight evidence, while any
        # change to this candidate's own research changes the lineage and
        # fails its downstream chain closed.
        current_t24_fingerprint = _candidate_t24_lineage(
            run.id, str(prepared.output["run_id"]), candidate, research_digest
        )
        if not self._finalize_covers_digest(
            run.id, candidate_key, research_digest
        ):
            # A completed batch finalize_t24 must cover this candidate's
            # current research before its T-2 track may chain onto it;
            # otherwise finalize now (idempotent per input fingerprint).
            return self._await_t24_research(run, now, candidate_key)

        prepare_fingerprint = _fingerprint(
            {
                "stage": "prepare_t2",
                "workflow_id": run.id,
                "run_id": prepared.output["run_id"],
                "candidate_key": candidate_key,
                "candidate": candidate,
                "t24_fingerprint": current_t24_fingerprint,
            }
        )
        t2_prepared = self._latest_attempt(
            run.id,
            WorkflowStage.AWAITING_T2_RESEARCH,
            "prepare_t2",
            candidate_key,
            fingerprint=prepare_fingerprint,
        )
        if t2_prepared is None:
            t2_prepared, outcome = self._perform(
                run,
                stage=WorkflowStage.AWAITING_T2_RESEARCH,
                fingerprint=prepare_fingerprint,
                action=lambda: self.actions.prepare_t2(
                    str(prepared.output["run_id"]),
                    now,
                    candidate_key=candidate_key,
                    lineage=current_t24_fingerprint,
                ),
                next_stage=WorkflowStage.AWAITING_T2_WINDOW,
                now=now,
                operation="prepare_t2",
                candidate_key=candidate_key,
                extra_output={"t24_fingerprint": current_t24_fingerprint},
            )
            if outcome.required_action != "none":
                return outcome
        if t2_prepared is None or t2_prepared.output is None:
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=("T2 preparation output is missing",),
            )

        t2_manifest_path = Path(str(t2_prepared.output["candidates_json"]))
        t2_research_dir = Path(str(t2_prepared.output["research_dir"]))
        t2_research = _research_inputs(t2_manifest_path, t2_research_dir)
        if t2_research is None:
            self._set_pending(run.id, "research_t2", now)
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="research_t2",
                artifacts=_artifact_paths(t2_prepared.output),
                automation_directives=directives,
            )

        finalize_fingerprint = _fingerprint(
            {
                "stage": "finalize_t2",
                "workflow_id": run.id,
                "candidate_key": candidate_key,
                "t24_fingerprint": current_t24_fingerprint,
                "research": t2_research,
            }
        )
        finalized, outcome = self._perform(
            self.operations.load_workflow(run.id),
            stage=WorkflowStage.T2_FINALIZED,
            fingerprint=finalize_fingerprint,
            action=lambda: self.actions.finalize_t2(
                str(prepared.output["run_id"]),
                now,
                candidate_key=candidate_key,
                lineage=current_t24_fingerprint,
            ),
            next_stage=WorkflowStage.AWAITING_T2_WINDOW,
            now=now,
            operation="finalize_t2",
            candidate_key=candidate_key,
            extra_output={
                "research_fingerprint": finalize_fingerprint,
                "t24_fingerprint": current_t24_fingerprint,
            },
        )
        if outcome.required_action != "none":
            return outcome
        if finalized is None or finalized.output is None:
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=("T2 finalization output is missing",),
            )

        strategy_ids = tuple(
            str(value)
            for value in finalized.output.get("recommended_strategy_ids", [])
        )
        if not strategy_ids:
            # Issue #130: finalize completed inside the window with a
            # no_trade decision — terminal for this candidate.
            return self._finish_without_recommendation(
                run.id,
                now,
                candidate_key,
                directives,
                candidate_terminal_no_trade=True,
            )
        strategy_id = strategy_ids[0]
        plan_path = Path(str(finalized.output["plan_json"]))
        preflight_fingerprint = _fingerprint(
            {
                "stage": "preflight",
                "workflow_id": run.id,
                "candidate_key": candidate_key,
                "strategy_id": strategy_id,
                "t24_fingerprint": current_t24_fingerprint,
                "plan": _file_digest(plan_path),
                "now": now,
            }
        )
        next_stage = (
            WorkflowStage.AWAITING_TRADE_APPROVAL
            if self._all_candidates_terminal(
                run.id,
                manifest,
                assessment=assessment,
                completing_candidate=candidate_key,
            )
            else WorkflowStage.AWAITING_T2_WINDOW
        )
        preflight_attempt, outcome = self._perform(
            self.operations.load_workflow(run.id),
            stage=WorkflowStage.PREFLIGHT_READY,
            fingerprint=preflight_fingerprint,
            action=lambda: self.actions.preflight(strategy_id, now),
            next_stage=next_stage,
            now=now,
            operation="preflight",
            candidate_key=candidate_key,
            extra_output={
                "t24_fingerprint": current_t24_fingerprint,
                "t2_finalize_fingerprint": finalize_fingerprint,
                "plan_digest": _file_digest(plan_path),
            },
        )
        if outcome.required_action != "none":
            return outcome
        if preflight_attempt is None or preflight_attempt.output is None:
            return self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=("preflight output is missing",),
            )
        preflight = preflight_attempt.output
        ready = preflight.get("ready") is True
        blockers = tuple(str(value) for value in preflight.get("blockers", []))
        action: RequiredAction = "approve_trade" if ready else "investigate"
        self._set_pending(run.id, action, now)
        return self._result(
            self.operations.load_workflow(run.id),
            candidate_key=candidate_key,
            required_action=action,
            blockers=blockers,
            artifacts=_artifact_paths(finalized.output),
            automation_directives=directives,
            preflight=preflight,
        )

    def _finish_without_recommendation(
        self,
        workflow_id: str,
        now: datetime,
        candidate_key: str,
        directives: tuple[AutomationDirective, ...],
        *,
        candidate_terminal_no_trade: bool = False,
    ) -> AdvanceResult:
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        all_terminal = self._all_candidates_terminal(
            workflow_id, manifest, now=now
        )
        has_recommended = self._has_recommended_candidate(
            workflow_id, manifest
        )
        if candidate_terminal_no_trade:
            # Issue #132 R2 (review P0-1): the workflow-level aggregate
            # checks below would let sibling state decide THIS
            # candidate's return view — a READY/recommended sibling
            # advertising approve_trade, or a preflight-blocked sibling
            # advertising investigate. The candidate's own terminal
            # no_trade decision must win the view instead: run the
            # workflow-level maintenance (advertisement rollback /
            # fail-closed investigate persistence / batch report), but
            # always return the candidate-scoped terminal action.
            run_row = self.operations.load_workflow(workflow_id)
            if all_terminal and has_recommended:
                # Workflow-level maintenance: the READY/recommended
                # sibling keeps the shared approval gate advertised —
                # but only on the workflow row, never in THIS
                # candidate's return view.
                self._update_run(
                    workflow_id,
                    status=WorkflowStatus.WAITING,
                    stage=WorkflowStage.AWAITING_TRADE_APPROVAL,
                    pending_action="approve_trade",
                    now=now,
                )
            elif all_terminal and not has_recommended:
                preflight_blockers = self._preflight_blockers(
                    workflow_id, manifest
                )
                if preflight_blockers:
                    error = "; ".join(preflight_blockers)
                    timestamp = now.astimezone(UTC).isoformat().replace(
                        "+00:00", "Z"
                    )
                    with self.operations.storage.transaction() as conn:
                        conn.execute(
                            "UPDATE workflow_runs SET status = ?, stage = ?, "
                            "pending_action = 'investigate', last_error = ?, "
                            "updated_at = ? WHERE id = ?",
                            (
                                WorkflowStatus.FAILED.value,
                                WorkflowStage.AWAITING_TRADE_APPROVAL.value,
                                error,
                                timestamp,
                                workflow_id,
                            ),
                        )
                else:
                    self._report_and_complete(run_row, now, candidate_key)
            elif (
                run_row.status is WorkflowStatus.WAITING
                and run_row.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
                and not has_recommended
            ):
                # Issue #132: the workflow-level approve_trade
                # advertisement must not survive a candidate's own
                # no_trade finalize when no other candidate justifies
                # the approval gate. If the shared row still sits at
                # AWAITING_TRADE_APPROVAL with a pending approve_trade
                # and no current-lineage recommended candidate exists,
                # roll the stale advertisement back to the T-2 wait
                # state (siblings still open keep it accurate).
                self._update_run(
                    workflow_id,
                    status=WorkflowStatus.ACTIVE,
                    stage=WorkflowStage.AWAITING_T2_WINDOW,
                    pending_action="wait_t2",
                    now=now,
                )
            final_row = self.operations.load_workflow(workflow_id)
            # Issue #130/#132 R2: the candidate-scoped view is the
            # candidate's own terminal decision — required_action none
            # plus the explicit candidate_terminal_no_trade signal —
            # never the sibling-driven workflow advertisement.
            return replace(
                self._result(
                    final_row,
                    candidate_key=candidate_key,
                    required_action="none",
                    automation_directives=(
                        ()
                        if final_row.status is WorkflowStatus.COMPLETED
                        else directives
                    ),
                ),
                candidate_terminal_no_trade=True,
                blockers=(
                    (
                        f"candidate {candidate_key} T-2 review "
                        "finalized no_trade; the candidate is terminal "
                        "for this workflow"
                    ),
                ),
            )
        if all_terminal:
            if has_recommended:
                self._update_run(
                    workflow_id,
                    status=WorkflowStatus.WAITING,
                    stage=WorkflowStage.AWAITING_TRADE_APPROVAL,
                    pending_action="approve_trade",
                    now=now,
                )
                return self._result(
                    self.operations.load_workflow(workflow_id),
                    candidate_key=candidate_key,
                    required_action="approve_trade",
                    automation_directives=directives,
                )
            preflight_blockers = self._preflight_blockers(
                workflow_id, manifest
            )
            if preflight_blockers:
                error = "; ".join(preflight_blockers)
                timestamp = now.astimezone(UTC).isoformat().replace(
                    "+00:00", "Z"
                )
                with self.operations.storage.transaction() as conn:
                    conn.execute(
                        "UPDATE workflow_runs SET status = ?, stage = ?, "
                        "pending_action = 'investigate', last_error = ?, "
                        "updated_at = ? WHERE id = ?",
                        (
                            WorkflowStatus.FAILED.value,
                            WorkflowStage.AWAITING_TRADE_APPROVAL.value,
                            error,
                            timestamp,
                            workflow_id,
                        ),
                    )
                return self._result(
                    self.operations.load_workflow(workflow_id),
                    candidate_key=candidate_key,
                    required_action="investigate",
                    blockers=preflight_blockers,
                    artifacts={},
                    automation_directives=(),
                )
            return self._report_and_complete(
                self.operations.load_workflow(workflow_id), now, candidate_key
            )
        return self._result(
            self.operations.load_workflow(workflow_id),
            candidate_key=candidate_key,
            required_action="wait_t2",
            automation_directives=directives,
        )

    def _report_and_complete(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        fingerprint = _fingerprint(
            {"stage": "report", "workflow_id": run.id, "now": now}
        )
        _, outcome = self._perform(
            run,
            stage=WorkflowStage.REPORTING,
            fingerprint=fingerprint,
            action=lambda: self.actions.report(now),
            next_stage=WorkflowStage.COMPLETED,
            now=now,
            operation="report",
            candidate_key=candidate_key,
        )
        return outcome

    def _perform(
        self,
        run: WorkflowRun,
        *,
        stage: WorkflowStage,
        fingerprint: str,
        action,
        next_stage: WorkflowStage,
        now: datetime,
        operation: str,
        candidate_key: str | None = None,
        extra_output: Mapping[str, Any] | None = None,
    ) -> tuple[StageAttempt | None, AdvanceResult]:
        # PR #105 (blocker 5438014001): attribute the attempt to its
        # candidate lane so the storage layer's concurrent-lane guards
        # can distinguish sibling evidence from this lane's own.
        attempt = self.operations.begin_stage(
            run.id, stage, fingerprint, now, candidate_key=candidate_key
        )
        if attempt.status == "completed":
            return attempt, self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="none",
            )
        try:
            value = action()
            output = _action_output(value)
            output["operation"] = operation
            if candidate_key is not None:
                output["candidate_key"] = candidate_key
            if extra_output:
                output.update(_json_ready(dict(extra_output)))
            if operation in {"finalize_t24", "finalize_t2"}:
                output["recommended_strategy_ids"] = _recommended_strategy_ids(value)
            completed = self.operations.complete_stage(
                attempt.id, output, next_stage, now
            )
            # Issue #120 (review P0): a retry-later exception caught
            # earlier in this same occurrence was RESOLVED by this
            # successful bounded retry — complete_stage cleared the
            # lane's last_error and failure counter, so the occurrence
            # retry-later obligation is discharged too. A recovered
            # transient must not survive as a terminal signal into
            # _record_background_occurrence().
            self._occurrence_retry_later = False
            # Issue #49 R3: when this successful completion is the later
            # occurrence that recovers a previously persisted retry-later
            # failure, also resolve the open repeated-failure diagnostic
            # it left behind (complete_stage only clears the counter).
            self._resolve_recovered_retry_later_diagnostic(
                run.id, stage, now
            )
            self._set_pending(run.id, None, now)
            return completed, self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="none",
            )
        except Exception as exc:
            # Diagnostic logging: the sanitized durable message masks the
            # real cause by contract (#35/#80); full traceback goes to the
            # local logs/operation-failures.log for root-cause triage.
            log_operation_failure(exc, run.id)
            error = _safe_operation_error(exc)
            self.operations.fail_stage(attempt.id, error, now)
            failed = self.operations.load_workflow(run.id)
            # Issue #120 (review P0): model the signal as the CURRENT
            # unresolved failure outcome of this occurrence — assign the
            # #49 classification of THIS fresh exception, don't just
            # OR-in True. A retry-later exception sets True; a
            # deterministic exception sets False (fail-closed path); a
            # later successful bounded retry of the same stage clears
            # it in the success branch above.
            self._occurrence_retry_later = self._is_retry_later_failure(
                failed
            )
            if failed.consecutive_failures >= 3:
                if (
                    self._recovery_budget > 0
                    and self._is_retry_later_failure(failed)
                ):
                    # Issue #49: retryable-later ≠ retry-immediately.
                    # Consume the bounded per-invocation recovery budget
                    # once; after it is exhausted, persist the state and
                    # return to the caller instead of looping forever in
                    # this process.
                    self._recovery_budget -= 1
                    self._auto_recover_workflow(failed, now, candidate_key)
                    return None, self._result(
                        self.operations.load_workflow(run.id),
                        candidate_key=candidate_key,
                        required_action="none",
                    )
                if self._is_retry_later_failure(failed):
                    # Issue #49 R2: an exhausted retry-later failure is
                    # terminal for THIS occurrence but must stay retryable
                    # by a later scheduler occurrence: persist FAILED (not
                    # BLOCKED) so the next resume() entry flips it back to
                    # ACTIVE for one more bounded retry.
                    return None, self._persist_retry_later_failure(
                        failed, now, candidate_key
                    )
                return None, self._block_repeated_failure(
                    failed, now, candidate_key
                )
            # Issue #35 R3 (review P0-1): For Base/background work (candidate_key is None),
            # persist the durable base_scan retry row on FIRST transient failure,
            # not waiting for the third failure. Candidate-scoped T-2 work remains
            # on its own #55 requeue path.
            if candidate_key is None and self._is_retry_later_failure(failed):
                # Persist retry row but keep the workflow state as-is (ACTIVE with
                # pending_action='investigate') to preserve #49's consecutive_failures
                # semantics. The retry row enables recovery_dispatcher to retry
                # before the next normal Base scan.
                with self.operations.storage.transaction() as conn:
                    persist_base_scan_retry_later(
                        conn,
                        workflow_id=run.id,
                        retry_reason=str(failed.last_error or "transient_network_failure"),
                        now=now,
                        hours=self.horizon_hours,
                    )
            self._set_pending(run.id, "investigate", now)
            return None, self._result(
                self.operations.load_workflow(run.id),
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=(error,),
            )

    # Issue #49: conservative retry-later classification (see the
    # module-level classifier below). Only clearly transient
    # infrastructure/network/public-data errors qualify for a later
    # retry; deterministic file-state/integrity failures and broad string
    # matches (e.g. "ValueError: operation failed") escalate to a
    # persisted BLOCKED state instead of creating a recovery loop.
    def _is_retry_later_failure(self, run: WorkflowRun) -> bool:
        """Classify the repeated failure as transient infrastructure
        trouble that a *later* scheduler occurrence may retry. This never
        authorizes an unlimited in-process retry loop; see
        ``_recovery_budget``.

        Delegates to the module-level classifier so the Base recovery
        outcome classification (issue #35 R3 P0-4) and this #49 service
        method can never drift apart.
        """
        return is_retry_later_error(run.last_error)

    def _auto_recover_workflow(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> None:
        """Reset a workflow stuck on transient failures back to ACTIVE for
        one bounded in-process retry (Issue #49).

        Deliberately **preserves** ``consecutive_failures`` and
        ``last_error``: clearing the counter is what enabled the
        ``3 failures → reset → 3 failures → reset`` loop across scheduler
        occurrences. Keeping the count means the next 3-failure arrival
        (in this or a later invocation, once the per-invocation budget is
        spent) escalates to BLOCKED instead of looping forever. Only a
        distinct future candidate's recovery (or explicit repair) resets
        the counter."""
        timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            # Resolve open diagnostics for this workflow
            rows = conn.execute(
                """SELECT id FROM diagnostics
                   WHERE scope_type='workflow' AND scope_id=? AND status='open'""",
                (run.id,),
            ).fetchall()
            for row in rows:
                self.operations.resolve_diagnostic_in_transaction(
                    conn,
                    int(row["id"]),
                    evidence={
                        "auto_recovered": True,
                        "last_error": run.last_error,
                    },
                    now=now,
                )
            # Return the workflow to ACTIVE so the next advance retries the
            # same stage once under the per-invocation recovery budget; the
            # failure counter and last_error intentionally persist.
            conn.execute(
                "UPDATE workflow_runs SET status = ?, stage = ?, "
                "pending_action = NULL, updated_at = ? WHERE id = ?",
                (WorkflowStatus.ACTIVE.value, run.stage.value, timestamp, run.id),
            )

    def _persist_retry_later_failure(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        """Persist an exhausted retry-later failure as FAILED (Issue #49 R2).

        FAILED here means *terminal for the current occurrence, retryable
        by a later scheduler occurrence*: the next ``resume()`` entry
        flips the run back to ACTIVE for one more bounded retry without
        resetting ``consecutive_failures``. BLOCKED stays reserved for
        deterministic failures that need human investigation; a transient
        outage must not permanently lock the workflow. The background
        layer already maps persisted FAILED to a visible blocked state for
        operators.

        Issue #35 R3 (review P0-2): For Base/background work, the FAILED
        transition and retry row persistence must be atomic in a single
        BEGIN IMMEDIATE transaction to avoid leaving a durably FAILED
        workflow with no recovery row after a crash."""
        # Issue #120: this is a REAL exhausted retry-later failure from
        # this occurrence — the explicit current-occurrence signal must
        # be true so the background layer requeues from real failure
        # evidence, never from stale persisted diagnostics.
        self._occurrence_retry_later = True
        self.operations.upsert_diagnostic(
            code="workflow_stage_repeated_failure",
            severity=DiagnosticSeverity.WARNING,
            scope_type="workflow",
            scope_id=run.id,
            approval_required=False,
            evidence={
                "stage": run.stage.value,
                "consecutive_failures": run.consecutive_failures,
                "last_error": run.last_error,
                "candidate_key": candidate_key,
                "retry_later": True,
                "exhausted": True,
                "recoveries_used": 1 - self._recovery_budget,
            },
            recommendation=(
                "Transient failure exhausted the per-run recovery "
                "budget; a later scheduled occurrence may retry."
            ),
            now=now,
        )
        if candidate_key is None:
            # Issue #35 R3 (review P0-1 + P0-2): the Base/background exhaustion
            # point persists both the FAILED state and the durable ``base_scan``
            # network retry row in a single BEGIN IMMEDIATE transaction, so the
            # recovery dispatcher has a due row to resume and the bounded
            # Retry-After (embedded in last_error) sets ``next_retry_at``.
            # Candidate-scoped T-2 work never lands here: its durable retry path
            # is the #55 requeue (``requeue_retryable_t2_occurrence``), which owns
            # the ``t2_candidate`` sidecar gate.
            with self.operations.storage.transaction() as conn:
                timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
                conn.execute(
                    "UPDATE workflow_runs SET status = ?, stage = ?, "
                    "pending_action = ?, updated_at = ? WHERE id = ?",
                    (
                        WorkflowStatus.FAILED.value,
                        run.stage.value,
                        "investigate",
                        timestamp,
                        run.id,
                    ),
                )
                persist_base_scan_retry_later(
                    conn,
                    workflow_id=run.id,
                    retry_reason=str(run.last_error or "transient_network_failure"),
                    now=now,
                    hours=self.horizon_hours,
                )
        else:
            # Candidate-scoped work: just update the run state (no retry row).
            self._update_run(
                run.id,
                status=WorkflowStatus.FAILED,
                stage=run.stage,
                pending_action="investigate",
                now=now,
            )
        # required_action="none" lets the caller's advance loop observe
        # the persisted FAILED state and return control to the scheduler.
        return self._result(
            self.operations.load_workflow(run.id),
            candidate_key=candidate_key,
            required_action="none",
        )

    def _resolve_recovered_retry_later_diagnostic(
        self,
        workflow_id: str,
        completed_stage: WorkflowStage,
        now: datetime,
    ) -> None:
        """Resolve the open retry-later repeated-failure diagnostic after
        the stage actually succeeds (Issue #49 R3).

        ``_persist_retry_later_failure`` leaves a WARNING diagnostic open
        while the FAILED run waits for a later scheduled occurrence. When
        that occurrence retries the stage and it succeeds, the diagnostic
        must be resolved with recovery evidence — otherwise the control
        plane keeps reporting an active repeated failure after recovery.
        Invariants: only the transient/retry-later variant for the very
        stage that just completed is resolved; deterministic BLOCKED
        diagnostics (``retry_later`` absent/False) stay open until their
        explicit repair path resolves them; unrelated workflow
        diagnostics are never touched."""
        with self.operations.storage.transaction() as conn:
            row = conn.execute(
                """
                SELECT id, evidence_json FROM diagnostics
                WHERE code = 'workflow_stage_repeated_failure'
                  AND scope_type = 'workflow' AND scope_id = ?
                  AND status = 'open'
                """,
                (workflow_id,),
            ).fetchone()
            if row is None:
                return
            evidence = json.loads(str(row["evidence_json"]))
            if evidence.get("retry_later") is not True:
                return
            if evidence.get("stage") != completed_stage.value:
                return
            self.operations.resolve_diagnostic_in_transaction(
                conn,
                int(row["id"]),
                evidence={
                    "auto_recovered": True,
                    "reason": (
                        "later scheduled occurrence recovered the stage"
                    ),
                    "stage": completed_stage.value,
                    "last_error": evidence.get("last_error"),
                },
                now=now,
            )

    def _block_repeated_failure(
        self, run: WorkflowRun, now: datetime, candidate_key: str | None
    ) -> AdvanceResult:
        self.operations.upsert_diagnostic(
            code="workflow_stage_repeated_failure",
            severity=DiagnosticSeverity.BLOCKER,
            scope_type="workflow",
            scope_id=run.id,
            approval_required=False,
            evidence={
                "stage": run.stage.value,
                "consecutive_failures": run.consecutive_failures,
                "last_error": run.last_error,
                "candidate_key": candidate_key,
                "retry_later": self._is_retry_later_failure(run),
                "recoveries_used": 1 - self._recovery_budget,
            },
            recommendation=(
                "Investigate the failed stage before resuming."
                if not self._is_retry_later_failure(run)
                else (
                    "Transient failure exhausted the per-run recovery "
                    "budget; a later scheduled occurrence may retry."
                )
            ),
            now=now,
        )
        self._update_run(
            run.id,
            status=WorkflowStatus.BLOCKED,
            stage=run.stage,
            pending_action="investigate",
            now=now,
        )
        return self._result(
            self.operations.load_workflow(run.id),
            candidate_key=candidate_key,
            required_action="investigate",
        )

    def _fail_t24_lineage(
        self,
        run: WorkflowRun,
        now: datetime,
        candidate_key: str | None,
        *,
        error: str,
        evidence: Mapping[str, Any],
    ) -> AdvanceResult:
        self.operations.upsert_diagnostic(
            code="workflow_t24_lineage_invalid",
            severity=DiagnosticSeverity.BLOCKER,
            scope_type="workflow",
            scope_id=run.id,
            approval_required=False,
            evidence={
                **dict(evidence),
                "candidate_key": candidate_key,
                "stage": run.stage.value,
                "error": error,
            },
            recommendation=(
                "Repair or restore the T24 manifest and research artifacts "
                "before resuming this workflow."
            ),
            now=now,
        )
        timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            conn.execute(
                "UPDATE workflow_runs SET status = ?, stage = ?, "
                "pending_action = 'investigate', "
                "consecutive_failures = consecutive_failures + 1, "
                "last_error = ?, "
                "updated_at = ? WHERE id = ?",
                (
                    WorkflowStatus.FAILED.value,
                    WorkflowStage.AWAITING_T24_RESEARCH.value,
                    error,
                    timestamp,
                    run.id,
                ),
            )
        failed = self.operations.load_workflow(run.id)
        if failed.consecutive_failures >= 3:
            return self._block_repeated_failure(failed, now, candidate_key)
        return self._result(
            failed,
            candidate_key=candidate_key,
            required_action="investigate",
            blockers=(error,),
            automation_directives=(),
        )

    def _all_candidates_terminal(
        self,
        workflow_id: str,
        manifest: DailyManifest,
        *,
        now: datetime | None = None,
        assessment: _T24LineageAssessment | None = None,
        completing_candidate: str | None = None,
    ) -> bool:
        """Issue #53: batch terminality under candidate-scoped lineages.

        Each candidate is checked against its own current T24 lineage
        fingerprint, so sibling research changes neither complete nor
        un-complete another candidate's evidence chain. A candidate past
        its usable trading window without a current-lineage T2 finalize
        is terminally expired_no_trade (kickoff-relative terminality,
        requirement 5), so the batch can never wait on it forever.
        """
        if assessment is None:
            assessment = self._assess_t24_lineage(workflow_id)
        if assessment.state is _LineageState.INVALID:
            return False
        lineages = self._candidate_lineages(
            workflow_id, manifest, assessment
        )
        for candidate in manifest.candidates:
            key = candidate.candidate_key
            lineage = lineages.get(key)
            finalized = (
                None
                if lineage is None
                else self._latest_attempt(
                    workflow_id,
                    WorkflowStage.T2_FINALIZED,
                    "finalize_t2",
                    key,
                    lineage=lineage,
                )
            )
            if finalized is None or finalized.output is None:
                if now is not None and _candidate_window_closed(
                    candidate, now
                ):
                    # Issue #53: expired_no_trade terminal.
                    continue
                return False
            recommendations = finalized.output.get(
                "recommended_strategy_ids", []
            )
            if not recommendations:
                continue
            if key == completing_candidate:
                continue
            preflight = self._latest_attempt(
                workflow_id,
                WorkflowStage.PREFLIGHT_READY,
                "preflight",
                key,
                lineage=lineage,
            )
            if preflight is None:
                if now is not None and _candidate_window_closed(
                    candidate, now
                ):
                    # Recommended but past the usable window: terminal;
                    # _preflight_blockers reports the failure.
                    continue
                return False
        return True

    def _active_research_digests(
        self,
        manifest: DailyManifest,
        assessment: _T24LineageAssessment,
        now: datetime,
    ) -> dict[str, str]:
        """Issue #53: research digests of candidates still inside their
        usable trading window. Window-closed candidates are excluded so
        late-arriving research for them cannot trigger batch
        re-finalization (churn stop, requirement 6)."""
        closed = {
            candidate.candidate_key
            for candidate in manifest.candidates
            if _candidate_window_closed(candidate, now)
        }
        return {
            key: digest
            for key, digest in assessment.digests.items()
            if key not in closed
        }

    def _record_expired_no_trade(
        self,
        workflow_id: str,
        candidate: DailyCandidate,
        now: datetime,
    ) -> None:
        """Record the terminal expired_no_trade outcome for a candidate
        that passed its usable trading window without a current T2
        finalization (Issue #53). Idempotent per workflow/candidate."""
        payload = {
            "workflow_id": workflow_id,
            "candidate_key": candidate.candidate_key,
            "market_id": candidate.market_id,
            "kickoff_utc": candidate.kickoff_utc.isoformat().replace(
                "+00:00", "Z"
            ),
            "reason": (
                "usable trading window closed before T2 finalization"
            ),
        }
        existing = self.operations.conn.execute(
            "SELECT 1 FROM audit_events "
            "WHERE kind = 'candidate_expired_no_trade' "
            "AND json_extract(payload_json, '$.workflow_id') = ? "
            "AND json_extract(payload_json, '$.candidate_key') = ? "
            "LIMIT 1",
            (workflow_id, candidate.candidate_key),
        ).fetchone()
        if existing is not None:
            return
        self.operations.storage.record_audit(
            "candidate_expired_no_trade", payload, now
        )

    def _candidate_lineages(
        self,
        workflow_id: str,
        manifest: DailyManifest,
        assessment: _T24LineageAssessment,
    ) -> dict[str, str]:
        """Map each candidate to its current candidate-scoped T24 lineage
        (Issue #53); candidates whose own research is missing map to no
        lineage and therefore have no valid downstream evidence."""
        if assessment.run_id is None:
            return {}
        return {
            candidate.candidate_key: _candidate_t24_lineage(
                workflow_id,
                assessment.run_id,
                candidate,
                assessment.digests[candidate.candidate_key],
            )
            for candidate in manifest.candidates
            if candidate.candidate_key in assessment.digests
        }

    def _has_recommended_candidate(
        self,
        workflow_id: str,
        manifest: DailyManifest,
        *,
        now: datetime | None = None,
        assessment: _T24LineageAssessment | None = None,
    ) -> bool:
        if assessment is None:
            assessment = self._assess_t24_lineage(workflow_id)
        if assessment.state is _LineageState.INVALID:
            return False
        lineages = self._candidate_lineages(
            workflow_id, manifest, assessment
        )
        for candidate in manifest.candidates:
            key = candidate.candidate_key
            lineage = lineages.get(key)
            if lineage is None:
                continue
            finalized = self._latest_attempt(
                workflow_id,
                WorkflowStage.T2_FINALIZED,
                "finalize_t2",
                key,
                lineage=lineage,
            )
            if finalized is None or finalized.output is None:
                continue
            if not finalized.output.get("recommended_strategy_ids"):
                continue
            preflight = self._latest_attempt(
                workflow_id,
                WorkflowStage.PREFLIGHT_READY,
                "preflight",
                key,
                lineage=lineage,
            )
            if (
                preflight is not None
                and preflight.output is not None
                and preflight.output.get("ready") is True
            ):
                return True
        return False

    def _preflight_blockers(
        self,
        workflow_id: str,
        manifest: DailyManifest,
        *,
        now: datetime | None = None,
        assessment: _T24LineageAssessment | None = None,
    ) -> tuple[str, ...]:
        if assessment is None:
            assessment = self._assess_t24_lineage(workflow_id)
        if assessment.state is _LineageState.INVALID:
            return ()
        lineages = self._candidate_lineages(
            workflow_id, manifest, assessment
        )
        blockers: list[str] = []
        for candidate in manifest.candidates:
            key = candidate.candidate_key
            lineage = lineages.get(key)
            if lineage is None:
                continue
            finalized = self._latest_attempt(
                workflow_id,
                WorkflowStage.T2_FINALIZED,
                "finalize_t2",
                key,
                lineage=lineage,
            )
            if finalized is None or finalized.output is None:
                continue
            if not finalized.output.get("recommended_strategy_ids"):
                continue
            preflight = self._latest_attempt(
                workflow_id,
                WorkflowStage.PREFLIGHT_READY,
                "preflight",
                key,
                lineage=lineage,
            )
            if preflight is None or preflight.output is None:
                blockers.append(
                    f"candidate {candidate.candidate_key} preflight is missing"
                )
                continue
            if preflight.output.get("ready") is True:
                continue
            values = preflight.output.get("blockers")
            if isinstance(values, (list, tuple)) and values:
                blockers.extend(str(value) for value in values)
            else:
                blockers.append(
                    f"candidate {candidate.candidate_key} preflight is not ready"
                )
        return tuple(dict.fromkeys(blockers))

    def _latest_attempt(
        self,
        workflow_id: str,
        stage: WorkflowStage,
        operation: str,
        candidate_key: str | None = None,
        *,
        fingerprint: str | None = None,
        lineage: str | None = None,
    ) -> StageAttempt | None:
        rows = self.operations.conn.execute(
            "SELECT id FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND stage = ? AND status = 'completed' "
            "ORDER BY attempt DESC",
            (workflow_id, stage.value),
        ).fetchall()
        for row in rows:
            attempt = self.operations._load_stage_attempt(int(row["id"]))
            output = attempt.output or {}
            if fingerprint is not None and attempt.input_fingerprint != fingerprint:
                continue
            if lineage is not None and output.get("t24_fingerprint") != lineage:
                continue
            if output.get("operation") != operation:
                continue
            if (
                candidate_key is not None
                and output.get("candidate_key") != candidate_key
            ):
                continue
            return attempt
        return None

    def _set_pending(
        self, workflow_id: str, pending_action: str | None, now: datetime
    ) -> None:
        run = self.operations.load_workflow(workflow_id)
        self._update_run(
            workflow_id,
            status=run.status,
            stage=run.stage,
            pending_action=pending_action,
            now=now,
        )

    def _bind_daily_run(
        self,
        workflow_id: str,
        *,
        run_id: str,
        run_dir: str,
        now: datetime,
    ) -> None:
        timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            conn.execute(
                "UPDATE workflow_runs SET daily_run_id = ?, run_dir = ?, "
                "updated_at = ? WHERE id = ?",
                (run_id, run_dir, timestamp, workflow_id),
            )

    def _update_run(
        self,
        workflow_id: str,
        *,
        status: WorkflowStatus,
        stage: WorkflowStage,
        pending_action: str | None,
        now: datetime,
    ) -> None:
        timestamp = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
        with self.operations.storage.transaction() as conn:
            conn.execute(
                "UPDATE workflow_runs SET status = ?, stage = ?, "
                "pending_action = ?, updated_at = ? WHERE id = ?",
                (
                    status.value,
                    stage.value,
                    pending_action,
                    timestamp,
                    workflow_id,
                ),
            )

    def _result(
        self,
        run: WorkflowRun,
        *,
        candidate_key: str | None = None,
        stage: WorkflowStage | None = None,
        required_action: RequiredAction | None = None,
        artifacts: Mapping[str, str] | None = None,
        blockers: tuple[str, ...] | None = None,
        automation_directives: tuple[AutomationDirective, ...] | None = None,
        preflight: Mapping[str, Any] | None = None,
    ) -> AdvanceResult:
        if required_action is None:
            required_action = _required_action(run)
        if blockers is None:
            # Issue #120: blockers describe the CURRENT result only. A
            # historical workflow_runs.last_error is diagnostic history
            # (#49 keeps it deliberately), never an automatic blocker
            # for healthy handoffs (research_t24 / research_t2 / wait_t2
            # / approve_trade / normal "none"). Only an investigate
            # action or a persisted FAILED/BLOCKED terminal state still
            # surfaces last_error when the caller passed none — and the
            # DB row itself is never wiped here.
            surface_history = (
                required_action == "investigate"
                or run.status
                in (WorkflowStatus.BLOCKED, WorkflowStatus.FAILED)
            )
            blockers = (
                ()
                if not surface_history or run.last_error is None
                else (run.last_error,)
            )
        if artifacts is None:
            artifacts = self._artifacts(run.id, candidate_key)
        if automation_directives is None:
            # Issue #53: directives come from the prepared manifest alone,
            # but a terminal workflow must not advertise new T-2 work.
            automation_directives = (
                ()
                if run.status is WorkflowStatus.COMPLETED
                else self._directives(run.id)
            )
        approval_context = (
            self._approval_context(run.id, candidate_key)
            if required_action == "approve_trade"
            else None
        )
        if preflight is None and candidate_key is not None:
            lineage = self._current_candidate_lineage(run.id, candidate_key)
            attempt = (
                None
                if lineage is None
                else self._latest_attempt(
                    run.id,
                    WorkflowStage.PREFLIGHT_READY,
                    "preflight",
                    candidate_key,
                    lineage=lineage,
                )
            )
            preflight = (
                None
                if attempt is None
                or attempt.output is None
                or attempt.output.get("ready") is not True
                else attempt.output
            )
        if preflight is None and approval_context is not None:
            attempt = self.operations._load_stage_attempt(
                int(approval_context["preflight_attempt_id"])
            )
            preflight = attempt.output
        return AdvanceResult(
            workflow_id=run.id,
            source=run.source,
            status=run.status,
            stage=run.stage if stage is None else stage,
            required_action=required_action,
            candidate_key=candidate_key,
            artifacts=artifacts,
            blockers=blockers,
            automation_directives=automation_directives,
            preflight=preflight,
            approval_context=approval_context,
            current_retry_later=self._occurrence_retry_later,
        )

    def _approval_context(
        self, workflow_id: str, candidate_key: str | None
    ) -> Mapping[str, Any] | None:
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return None
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        # Issue #53 R2: candidate-scoped approval context ignores a
        # malformed sibling's research (that sibling fails closed on its
        # own); the workflow-wide context keeps the strict gate.
        assessment = self._assess_t24_lineage(
            workflow_id, candidate_key=candidate_key
        )
        if assessment.state is _LineageState.INVALID:
            return None
        lineages = self._candidate_lineages(
            workflow_id, manifest, assessment
        )
        candidate_keys = (
            (candidate_key,)
            if candidate_key is not None
            else tuple(candidate.candidate_key for candidate in manifest.candidates)
        )
        for key in candidate_keys:
            lineage = lineages.get(key)
            if lineage is None:
                continue
            finalized = self._latest_attempt(
                workflow_id,
                WorkflowStage.T2_FINALIZED,
                "finalize_t2",
                key,
                lineage=lineage,
            )
            if finalized is None or finalized.output is None:
                continue
            recommendations = finalized.output.get("recommended_strategy_ids")
            if not isinstance(recommendations, list) or not recommendations:
                continue
            preflight = self._latest_attempt(
                workflow_id,
                WorkflowStage.PREFLIGHT_READY,
                "preflight",
                key,
                lineage=lineage,
            )
            if (
                preflight is None
                or preflight.output is None
                or preflight.output.get("ready") is not True
                or preflight.completed_at is None
            ):
                continue
            strategy_id = preflight.output.get("strategy_id")
            if not isinstance(strategy_id, str) or strategy_id not in recommendations:
                continue
            return {
                "candidate_key": key,
                "strategy_id": strategy_id,
                "t24_fingerprint": lineage,
                "preflight_attempt_id": preflight.id,
                "preflight_at": preflight.completed_at,
            }
        return None


    def _candidate_finalize_is_no_trade(
        self, workflow_id: str, candidate_key: str
    ) -> bool:
        """Issue #130/#132: whether the candidate's CURRENT evidence
        chain finalized a terminal no_trade decision (a completed
        current-lineage finalize_t2 with no recommended strategies).

        Reuses the #47/#53 candidate-scoped derivation
        (:meth:`_candidate_scoped_status`) so the durable-row decision
        and the read-side required_action can never diverge.
        """
        run = self.operations.load_workflow(workflow_id)
        derived = self._candidate_scoped_status(run, candidate_key)
        return derived is not None and derived.candidate_terminal_no_trade

    def _candidate_scoped_status(
        self, run: WorkflowRun, candidate_key: str
    ) -> AdvanceResult | None:
        # Issue #47 R2: bind the read-side derivation to the exact
        # current candidate evidence chain that _advance_t2() would
        # accept — current candidate-scoped T24 lineage (Issue #53: the
        # candidate's own research digest, decoupled from the batch),
        # the candidate's scoped T2 manifest/research, the finalize
        # input fingerprint recomputed from that state, and a preflight
        # bound to that finalize.
        lineage = self._current_candidate_lineage(run.id, candidate_key)
        if lineage is None:
            return None

        def _stale_lineage_result() -> AdvanceResult:
            return self._result(
                run,
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=(
                    "T24/T2 lineage changed after this candidate's T2 "
                    "finalization; candidate approval is invalidated "
                    "until the scoped workflow is resumed",
                ),
            )

        # A historical completed finalize (any lineage/fingerprint): if
        # the current evidence chain below does not match it exactly,
        # the candidate must fail closed instead of looking wait_t2.
        any_finalized = self._latest_attempt(
            run.id,
            WorkflowStage.T2_FINALIZED,
            "finalize_t2",
            candidate_key,
        )

        t2_prepared = self._latest_attempt(
            run.id,
            WorkflowStage.AWAITING_T2_RESEARCH,
            "prepare_t2",
            candidate_key,
            lineage=lineage,
        )
        if t2_prepared is None or t2_prepared.output is None:
            if any_finalized is not None and any_finalized.output is not None:
                return _stale_lineage_result()
            return None
        t2_research = _research_inputs(
            Path(str(t2_prepared.output["candidates_json"])),
            Path(str(t2_prepared.output["research_dir"])),
        )
        if t2_research is None:
            if any_finalized is not None and any_finalized.output is not None:
                return _stale_lineage_result()
            # Scoped T2 research files are missing before any finalize:
            # fail closed to the research stage instead of trusting
            # historical attempts.
            return self._result(
                run,
                candidate_key=candidate_key,
                required_action="research_t2",
            )
        expected_finalize = _fingerprint(
            {
                "stage": "finalize_t2",
                "workflow_id": run.id,
                "candidate_key": candidate_key,
                "t24_fingerprint": lineage,
                "research": t2_research,
            }
        )
        finalized = self._latest_attempt(
            run.id,
            WorkflowStage.T2_FINALIZED,
            "finalize_t2",
            candidate_key,
            fingerprint=expected_finalize,
        )
        if finalized is None or finalized.output is None:
            if any_finalized is not None and any_finalized.output is not None:
                return _stale_lineage_result()
            # Candidate has not finalized under the current evidence; the
            # workflow-wide answer (wait_t2/research_t2) already applies.
            return None
        recommendations = finalized.output.get("recommended_strategy_ids")
        if not isinstance(recommendations, list) or not recommendations:
            # Issue #130/#132: a current-lineage finalize with no
            # recommendation is a TERMINAL no_trade decision for this
            # candidate. The result carries the explicit
            # candidate_terminal_no_trade signal so the caller keeps the
            # candidate view terminal (no workflow-level approve_trade
            # leak, no claimable durable row).
            return replace(
                self._result(
                    run,
                    candidate_key=candidate_key,
                    required_action="none",
                ),
                candidate_terminal_no_trade=True,
            )
        preflight = self._latest_attempt(
            run.id,
            WorkflowStage.PREFLIGHT_READY,
            "preflight",
            candidate_key,
            lineage=lineage,
        )
        if preflight is None or preflight.output is None:
            return None
        if (
            preflight.output.get("t2_finalize_fingerprint")
            != finalized.input_fingerprint
        ):
            # The completed preflight predates the current T2 finalize
            # (e.g. newer research finalized after it); it must not be
            # reused to approve the candidate.
            return self._result(
                run,
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=(
                    "preflight predates the current T2 finalization; "
                    "resume the candidate workflow to re-run preflight",
                ),
            )
        bound_plan_digest = preflight.output.get("plan_digest")
        plan_json = finalized.output.get("plan_json")
        current_plan_digest: str | None
        try:
            current_plan_digest = _file_digest(Path(str(plan_json)))
        except (OSError, ValueError, TypeError):
            # Missing/unreadable plan file must fail closed, never
            # silently reuse the READY preflight against unknown state.
            current_plan_digest = None
        if (
            not isinstance(bound_plan_digest, str)
            or not bound_plan_digest
            or current_plan_digest != bound_plan_digest
        ):
            return self._result(
                run,
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=(
                    "plan file changed or is unreadable since the "
                    "preflight ran; resume the candidate workflow to "
                    "re-run preflight",
                ),
            )
        ready = preflight.output.get("ready")
        blockers = preflight.output.get("blockers")
        if ready is True and not blockers:
            strategy_id = preflight.output.get("strategy_id")
            if isinstance(strategy_id, str) and strategy_id in recommendations:
                return self._result(
                    run,
                    candidate_key=candidate_key,
                    required_action="approve_trade",
                    preflight=preflight.output,
                )
        if ready is False or blockers:
            return self._result(
                run,
                candidate_key=candidate_key,
                required_action="investigate",
                blockers=tuple(blockers) if blockers else ("preflight blocked",),
            )
        return None

    def _candidate_scoped_approval_with_expiry(
        self, run: WorkflowRun, candidate_key: str, now: datetime | None
    ) -> tuple[AdvanceResult | None, bool]:
        """Issue #57 R2 (review blocker 2): wall-clock expiry gates the
        approve_trade ADVERTISEMENT only.

        The #47/#53 evidence-chain derivation keeps its exact pre-R2
        semantics for every non-approval outcome (stale-lineage
        investigate, missing-research reopen, workflow-wide fallthrough),
        so WAITING-lineage transitions for live work are untouched. Only
        when the candidate's current evidence chain WOULD advertise
        approve_trade does its own usable window (kickoff − 60s) get
        checked: past that boundary the candidate-scoped view becomes a
        terminal expired_no_trade result (approval advertising stops at
        the candidate's own cutoff) and the returned flag tells callers
        that this terminal view must short-circuit resume like the
        approval it replaces.
        """
        derived = self._candidate_scoped_status(run, candidate_key)
        if derived is None or derived.required_action != "approve_trade":
            return derived, False
        window_expired = self._candidate_scoped_window_expired(
            run.id, candidate_key, now
        )
        if window_expired is not None:
            return window_expired, True
        return derived, False

    def _candidate_scoped_window_expired(
        self, workflow_id: str, candidate_key: str, now: datetime | None
    ) -> AdvanceResult | None:
        """Return a terminal result if the candidate's window closed.

        Issue #57 R2 (review blocker 2): a candidate past its usable
        window (kickoff-60s) is terminally expired_no_trade for
        candidate-scoped approval purposes. Returns None if the window is
        still open, the candidate cannot be resolved, or now is None
        (legacy read-only path).
        """
        if now is None:
            return None
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return None
        try:
            manifest = _load_manifest(
                Path(str(prepared.output["candidates_json"]))
            )
            candidate = _candidate(manifest, candidate_key)
        except (OSError, ValueError, LookupError):
            return None
        if not _candidate_window_closed(candidate, now):
            return None
        run = self.operations.load_workflow(workflow_id)
        return self._result(
            run,
            candidate_key=candidate_key,
            required_action="none",
            blockers=(
                f"candidate {candidate_key} passed its usable trading "
                f"window (kickoff {candidate.kickoff_utc.isoformat()}); "
                f"approval is expired (expired_no_trade)",
            ),
            automation_directives=(),
        )

    def _artifacts(
        self, workflow_id: str, candidate_key: str | None
    ) -> Mapping[str, str]:
        artifacts: dict[str, str] = {}
        attempt = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24", None
        )
        if attempt is not None and attempt.output is not None:
            artifacts.update(_artifact_paths(attempt.output))
        assessment = self._assess_t24_lineage(
            workflow_id, candidate_key=candidate_key
        )
        candidate_lineage = (
            None
            if candidate_key is None
            else self._current_candidate_lineage(workflow_id, candidate_key)
        )
        # Issue #53: artifacts follow the candidate-scoped lineage and
        # fail closed when it cannot be computed (own research missing or
        # malformed) — mirroring the former batch-fingerprint gating.
        if assessment.state is _LineageState.VALID and (
            candidate_key is None or candidate_lineage is not None
        ):
            finalized = self._latest_attempt(
                workflow_id,
                WorkflowStage.T24_FINALIZED,
                "finalize_t24",
                None,
            )
            if finalized is not None and finalized.output is not None:
                artifacts.update(_artifact_paths(finalized.output))
        if candidate_key is not None and candidate_lineage is not None:
            for stage, operation in (
                (WorkflowStage.AWAITING_T2_RESEARCH, "prepare_t2"),
                (WorkflowStage.T2_FINALIZED, "finalize_t2"),
            ):
                attempt = self._latest_attempt(
                    workflow_id,
                    stage,
                    operation,
                    candidate_key,
                    lineage=candidate_lineage,
                )
                if attempt is None or attempt.output is None:
                    continue
                artifacts.update(_artifact_paths(attempt.output))
        return artifacts

    def _directives(self, workflow_id: str) -> tuple[AutomationDirective, ...]:
        # Issue #53: T2 directives are derived from the prepared T24
        # manifest alone; they no longer require a completed batch
        # finalize_t24 first (ChatGPT review, acceptance requirement 4).
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return ()
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        return _t2_directives(
            workflow_id,
            manifest,
            auto_execute=self.auto_execute,
            no_trade_competitions=self.no_trade_competitions,
        )

    def _competition_map(self, workflow_id: str) -> dict[str, str]:
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return {}
        manifest = _load_manifest(Path(str(prepared.output["candidates_json"])))
        return _competition_by_market(manifest)

    def _current_candidate_lineage(
        self, workflow_id: str, candidate_key: str
    ) -> str | None:
        """Current candidate-scoped T24 lineage for one candidate
        (Issue #53), or None when the candidate's own T24 research is
        missing or the workflow preparation is unavailable."""
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return None
        path = Path(str(prepared.output["research_dir"])) / (
            f"{candidate_key}.json"
        )
        if not path.is_file():
            return None
        try:
            manifest = _load_manifest(
                Path(str(prepared.output["candidates_json"]))
            )
            candidate = _candidate(manifest, candidate_key)
        except (OSError, ValueError, LookupError):
            return None
        return _candidate_t24_lineage(
            workflow_id,
            str(prepared.output["run_id"]),
            candidate,
            _file_digest(path),
        )

    def _finalize_covers_all(
        self, workflow_id: str, digests: Mapping[str, str]
    ) -> bool:
        """Whether every given candidate's current research digest is
        already covered by some completed finalize_t24 attempt (Issue #53
        churn stop). Coverage is per candidate, so an unrelated sibling
        aging out of its window — or a restart after finalize — never
        triggers a redundant batch re-finalization."""
        return all(
            self._finalize_covers_digest(workflow_id, key, digest)
            for key, digest in digests.items()
        )

    def _record_closed_candidate_expiries(
        self,
        workflow_id: str,
        manifest: DailyManifest,
        assessment: _T24LineageAssessment,
        now: datetime,
    ) -> None:
        lineages = self._candidate_lineages(workflow_id, manifest, assessment)
        for candidate in manifest.candidates:
            if not _candidate_window_closed(candidate, now):
                continue
            lineage = lineages.get(candidate.candidate_key)
            finalized = (
                None
                if lineage is None
                else self._latest_attempt(
                    workflow_id,
                    WorkflowStage.T2_FINALIZED,
                    "finalize_t2",
                    candidate.candidate_key,
                    lineage=lineage,
                )
            )
            if finalized is None or finalized.output is None:
                self._record_expired_no_trade(workflow_id, candidate, now)

    def _finalize_covers_digest(
        self, workflow_id: str, candidate_key: str, research_digest: str
    ) -> bool:
        """Whether any completed finalize_t24 attempt already covered this
        candidate's current research digest (Issue #53). Sibling digest
        changes after that attempt are irrelevant to this candidate."""
        rows = self.operations.conn.execute(
            "SELECT id FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND stage = ? AND status = 'completed' "
            "ORDER BY attempt DESC",
            (workflow_id, WorkflowStage.T24_FINALIZED.value),
        ).fetchall()
        for row in rows:
            attempt = self.operations._load_stage_attempt(int(row["id"]))
            output = attempt.output or {}
            if output.get("operation") != "finalize_t24":
                continue
            digests = output.get("research_digests")
            if (
                isinstance(digests, Mapping)
                and digests.get(candidate_key) == research_digest
            ):
                return True
        return False

    def _assess_t24_lineage(
        self, workflow_id: str, *, candidate_key: str | None = None
    ) -> _T24LineageAssessment:
        """Issue #53: per-candidate T24 research assessment.

        Classifies each candidate's own T24 research file independently
        instead of requiring the whole batch: ``digests`` maps every
        candidate whose research file is present and readable to its
        content digest; missing siblings are simply absent from the
        mapping. The assessment is VALID as soon as one candidate has
        research (that candidate can finalize and enter its own T-2
        track) and MISSING only when no candidate has research yet.

        Issue #53 R2 (review blocker 2): pass ``candidate_key`` to scope
        the malformed-research classification to that candidate's own
        path. A malformed file of a *different* candidate is treated
        like missing research for it (absent from ``digests``, recorded
        in evidence) and must never invalidate this candidate's chain;
        the named candidate's own malformed research still fails the
        assessment closed (INVALID), exactly as before.
        """
        prepared = self._latest_attempt(
            workflow_id, WorkflowStage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return _T24LineageAssessment(
                state=_LineageState.INVALID,
                error="T24 preparation output is missing",
                evidence={"operation": "prepare_t24"},
            )
        manifest_path = Path(str(prepared.output.get("candidates_json", "")))
        research_dir = Path(str(prepared.output.get("research_dir", "")))
        try:
            manifest = _load_manifest(manifest_path)
        except (OSError, ValueError) as exc:
            return _T24LineageAssessment(
                state=_LineageState.INVALID,
                error=(
                    "T24 manifest is invalid or unreadable: "
                    f"{type(exc).__name__}"
                ),
                evidence={
                    "path": str(manifest_path),
                    "error_type": type(exc).__name__,
                },
            )
        research_files: dict[str, str] = {}
        missing: list[str] = []
        malformed: list[str] = []
        evidence: dict[str, Any] = {}
        for candidate in manifest.candidates:
            path = research_dir / f"{candidate.candidate_key}.json"
            if not path.is_file():
                missing.append(str(path))
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(payload, Mapping):
                    raise ValueError("research document must be a JSON object")
                research_files[candidate.candidate_key] = _file_digest(path)
            except FileNotFoundError:
                missing.append(str(path))
            except (OSError, UnicodeError, ValueError) as exc:
                if (
                    candidate_key is None
                    or candidate.candidate_key == candidate_key
                ):
                    return _T24LineageAssessment(
                        state=_LineageState.INVALID,
                        error=(
                            "T24 research is malformed or unreadable: "
                            f"{path}: {type(exc).__name__}"
                        ),
                        evidence={
                            "path": str(path),
                            "error_type": type(exc).__name__,
                        },
                    )
                # Issue #53 R2: a malformed sibling's research fails that
                # sibling closed (absent from digests, like missing
                # research) without invalidating the requested
                # candidate's own path.
                malformed.append(str(path))
        run_id = str(prepared.output["run_id"])
        if missing:
            evidence["missing_research"] = missing
        if malformed:
            evidence["malformed_research"] = malformed
        if not research_files:
            return _T24LineageAssessment(
                state=_LineageState.MISSING,
                manifest=manifest,
                run_id=run_id,
                evidence=dict(evidence),
                digests={},
            )
        return _T24LineageAssessment(
            state=_LineageState.VALID,
            manifest=manifest,
            run_id=run_id,
            evidence=dict(evidence),
            digests=research_files,
        )

    def _waiting_lineage(
        self, workflow_id: str
    ) -> _WaitingLineageAssessment:
        current = self._assess_t24_lineage(workflow_id)
        if current.state is _LineageState.INVALID:
            return _WaitingLineageAssessment(
                state=_WaitingLineageState.INVALID,
                error=current.error,
                evidence=current.evidence,
            )
        if current.manifest is None:
            return _WaitingLineageAssessment(
                state=_WaitingLineageState.INVALID,
                error="valid T24 lineage assessment is incomplete",
                evidence={"workflow_id": workflow_id},
            )
        manifest = current.manifest
        # Issue #53: a candidate whose own research file vanished while
        # the workflow waits at trade approval must fall back to
        # research_t24 (fail closed for that candidate's chain), exactly
        # like the former batch-level MISSING detection did — but a
        # sibling that never had research does not invalidate anyone.
        for candidate in manifest.candidates:
            key = candidate.candidate_key
            if key in current.digests:
                continue
            finalized_any = self._latest_attempt(
                workflow_id,
                WorkflowStage.T2_FINALIZED,
                "finalize_t2",
                key,
            )
            if finalized_any is not None:
                return _WaitingLineageAssessment(
                    state=_WaitingLineageState.MISSING,
                    evidence={"missing_candidate": key},
                )
        # Note: the approval-freshness gate deliberately does NOT apply
        # kickoff-relative terminality — it asks only "has the recorded
        # evidence changed". Expiry-based terminality runs in the advance
        # paths, which own the caller's clock (Issue #53).
        if not self._all_candidates_terminal(
            workflow_id,
            manifest,
            now=None,
            assessment=current,
        ):
            return _WaitingLineageAssessment(
                state=_WaitingLineageState.CHANGED,
                evidence={"reason": "candidate evidence changed"},
            )
        if not self._has_recommended_candidate(
            workflow_id, manifest, assessment=current
        ):
            blockers = self._preflight_blockers(
                workflow_id, manifest, assessment=current
            )
            return _WaitingLineageAssessment(
                state=_WaitingLineageState.INVALID,
                error=(
                    "; ".join(blockers)
                    if blockers
                    else "trade approval has no ready current-lineage preflight"
                ),
                evidence={"reason": "no ready preflight under current lineages"},
            )
        return _WaitingLineageAssessment(
            state=_WaitingLineageState.CURRENT,
            evidence={"reason": "all candidate lineages current"},
        )


def _required_action(run: WorkflowRun) -> RequiredAction:
    if run.status in {WorkflowStatus.BLOCKED, WorkflowStatus.FAILED}:
        return "investigate"
    if run.stage is WorkflowStage.AWAITING_T24_RESEARCH:
        return "research_t24"
    if run.stage is WorkflowStage.AWAITING_T2_WINDOW:
        return "wait_t2"
    if run.stage is WorkflowStage.AWAITING_T2_RESEARCH:
        return "research_t2"
    if run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL:
        return "approve_trade"
    pending = run.pending_action
    if pending in {
        "research_t24",
        "wait_t2",
        "research_t2",
        "approve_trade",
        "investigate",
        "none",
    }:
        return pending
    return "none"


def _action_output(value: Any) -> dict[str, Any]:
    ready = _json_ready(value)
    if isinstance(ready, dict):
        return ready
    return {"value": ready}


def _recommended_strategy_ids(value: Any) -> list[str]:
    plan = getattr(value, "plan", None)
    candidates = getattr(plan, "candidates", ())
    return [
        str(candidate.recommended_strategy_id)
        for candidate in candidates
        if getattr(candidate, "recommended_strategy_id", None) is not None
    ]


# Issue #80 R1: an IntegrityError's str() is untrusted input under the
# sanitization contract — a CHECK constraint, for example, embeds the
# constraint expression, which operators can seed with anything. Only
# messages whose full shape is known-safe (a table.column name list)
# may be echoed into the durable error row; everything else is masked.
_INTEGRITY_DETAIL_ALLOWED = re.compile(
    r"(?:UNIQUE|NOT NULL) constraint failed: "
    r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*"
    r"(?:, [A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)*"
)


def _safe_operation_error(exc: Exception) -> str:
    if isinstance(exc, SafeOperatorError):
        return f"{exc.code}: {exc.public_message}"
    if isinstance(exc, StorageConflictError):
        # Issue #80 R1: the message is built from table/column names and
        # the colliding deterministic id only — safe by construction.
        return f"StorageConflictError: {exc.public_message}"
    if isinstance(exc, sqlite3.IntegrityError):
        # Issue #80: the constraint detail is the only way to tell which
        # write collided from the durable error row, but it is echoed
        # only when the message shape is on the allowlist above. The FK
        # message is a fixed string with no table detail.
        message = str(exc)
        if message == "FOREIGN KEY constraint failed" or (
            _INTEGRITY_DETAIL_ALLOWED.fullmatch(message)
        ):
            return f"IntegrityError: {message}"
        return "IntegrityError: operation failed"
    retry_after = getattr(exc, "retry_after_seconds", None)
    if retry_after is not None:
        # Issue #35 R3 (P0-1): a bounded venue Retry-After captured by the
        # safe-read exhaustion is carried through the sanitized message so
        # the durable base retry row can derive next_retry_at from it
        # (extract_retry_after_seconds). The exception's other details
        # stay masked exactly as before.
        return (
            f"{type(exc).__name__}: operation failed "
            f"(retry_after={float(retry_after):g})"
        )
    return f"{type(exc).__name__}: operation failed"


def _candidate_window_closed(candidate: DailyCandidate, now: datetime) -> bool:
    """Issue #53: kickoff-relative usable-window boundary.

    Matches the T2 strategy expiry (kickoff − 60s): past this moment no
    strategy can be persisted for the candidate (it would be born-expired)
    or executed, so the candidate is terminally untradeable
    (expired_no_trade) and must stop consuming research/finalize work.
    Issue #55 R2: the durable T-2 scheduler fails closed at the exact
    same boundary (``trader.automation.t2_usable_until``), so lateness
    alone never consumes a still-tradable candidate.
    """
    return now >= t2_usable_until(candidate.kickoff_utc)


def _candidate_t24_lineage(
    workflow_id: str,
    run_id: str,
    candidate: DailyCandidate,
    research_digest: str,
) -> str:
    """Issue #53: candidate-scoped T24 lineage fingerprint.

    Anchors only this candidate's immutable identity and its own T24
    research digest. Sibling candidates' research — arriving or changing
    later — never alters this value, so their evidence cannot invalidate
    this candidate's downstream T2/preflight chain, while any change to
    this candidate's own research produces a new lineage and fails its
    downstream chain closed (same direction as PR #50's candidate-scoped
    approval status).
    """
    return _fingerprint(
        {
            "stage": "finalize_t24",
            "workflow_id": workflow_id,
            "run_id": run_id,
            "candidate_key": candidate.candidate_key,
            "candidate": candidate,
            "research": research_digest,
        }
    )


def _t24_finalize_fingerprint(
    workflow_id: str,
    run_id: str,
    manifest_path: Path,
    digests: Mapping[str, str],
) -> str:
    """Issue #53: idempotency fingerprint for the batch finalize_t24
    container action over the candidates whose research is currently
    present. New sibling research changes this fingerprint (a new batch
    finalize covers it) without touching any candidate-scoped lineage."""
    return _fingerprint(
        {
            "stage": "finalize_t24",
            "workflow_id": workflow_id,
            "run_id": run_id,
            "research": {
                "manifest": _file_digest(manifest_path),
                "digests": dict(digests),
            },
        }
    )


def _research_inputs(
    manifest_path: Path, research_dir: Path
) -> Mapping[str, Any] | None:
    manifest = _load_manifest(manifest_path)
    files = {}
    for candidate in manifest.candidates:
        path = research_dir / f"{candidate.candidate_key}.json"
        if not path.is_file():
            return None
        files[candidate.candidate_key] = _file_digest(path)
    return {
        "manifest": _file_digest(manifest_path),
        "research": files,
    }


def _file_digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _load_manifest(path: Path) -> DailyManifest:
    return DailyManifest.model_validate_json(path.read_text(encoding="utf-8"))


def _candidate(manifest: DailyManifest, candidate_key: str):
    if not re.fullmatch(r"m\d{3}", candidate_key):
        raise ValueError("invalid candidate key")
    for candidate in manifest.candidates:
        if candidate.candidate_key == candidate_key:
            return candidate
    raise LookupError(f"candidate {candidate_key} does not exist")


def _t2_directives(
    workflow_id: str,
    manifest: DailyManifest,
    *,
    auto_execute: bool = False,
    no_trade_competitions: frozenset[str] = frozenset(),
) -> tuple[AutomationDirective, ...]:
    return tuple(
        build_t2_directive(
            workflow_id,
            candidate.market_id,
            candidate.kickoff_utc,
            auto_execute=auto_execute,
        )
        for candidate in manifest.candidates
        # Issue #63 P1-1: fused leagues never create T-2 durable work.
        if candidate.competition.strip().lower() not in no_trade_competitions
    )


def _competition_by_market(manifest: DailyManifest) -> dict[str, str]:
    """Issue #63 P1-1: market_id -> competition mapping for durable
    T-2 persistence (rows store their league so a later fuse can
    short-circuit them terminally in reconcile)."""
    return {
        candidate.market_id: candidate.competition
        for candidate in manifest.candidates
    }


def _artifact_paths(output: Mapping[str, Any]) -> Mapping[str, str]:
    return {
        key: str(value)
        for key, value in output.items()
        if key
        in {
            "run_dir",
            "candidates_json",
            "candidates_markdown",
            "research_brief",
            "research_dir",
            "plan_json",
            "plan_markdown",
        }
        and value is not None
    }


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(
        _json_ready(value), sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return f"sha256:{sha256(encoded).hexdigest()}"


def _json_ready(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _json_ready(value.model_dump(mode="json"))
    if is_dataclass(value) and not isinstance(value, type):
        return _json_ready(asdict(value))
    if isinstance(value, datetime):
        return _utc_datetime(value).isoformat().replace("+00:00", "Z")
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_ready(item) for item in value]
    return value


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return value.astimezone(UTC)


# ---------- Issue #35/#49 shared retry-later classifier & helpers ----------

# Issue #35 R3 (review P0/P1-4): DeterministicPublicDataError is explicitly
# NOT classified as retry-later. Non-retryable 4xx (401, 403, 404, 422, etc.)
# fail immediately and do NOT cross the workflow boundary as retry-later.
# This prevents deterministic failures from entering durable network recovery.
_RETRY_LATER_ERROR_PREFIXES = (
    "PublicDataUnavailable",
    "TimeoutException",
    "httpx.TimeoutException",
    "httpx.ConnectTimeout",
    "httpx.ReadTimeout",
    "httpx.WriteTimeout",
    "httpx.PoolTimeout",
    "httpx.RemoteProtocolError",
    "ConnectionError",
    "ConnectionResetError",
    "ConnectionRefusedError",
)

_DETERMINISTIC_ERROR_PREFIXES = (
    "DeterministicPublicDataError",  # Non-retryable 4xx, not retry-later
)


def is_retry_later_error(last_error: str | None) -> bool:
    """Module-level #49 retry-later classifier.

    Determines whether a workflow failure from last_error is transient
    infrastructure/network/public-data trouble that a later
    scheduler occurrence may retry. Used by the Base recovery outcome
    classifier (issue #35 R3 P0-4) and the service method.

    Issue #35 R3 (review P0/P1-4): Explicitly excludes
    DeterministicPublicDataError (non-retryable 4xx) from retry-later
    classification, so deterministic failures do NOT enter durable
    network recovery.
    """
    if not last_error:
        return False
    # Exclude deterministic errors first
    for p in _DETERMINISTIC_ERROR_PREFIXES:
        if last_error.startswith(p) or p in last_error:
            return False
    # Then check if it matches retry-later patterns
    return any(
        last_error.startswith(p) or p in last_error for p in _RETRY_LATER_ERROR_PREFIXES
    )


def extract_retry_after_seconds(last_error: str | None) -> float | None:
    """Extract the server-provided Retry-After value from last_error.

    Issue #35 R3 P0-1: PublicDataUnavailable retries capture the
    bounded Retry-After header and embed it into the exception message as
    "(retry_after=NNN)". The base retry persistence path must consume
    this to set the next_retry_at. Returns None if not found.
    """
    if not last_error:
        return None
    m = re.search(r"\(retry_after=(\d+(?:\.\d+)?)\)", last_error)
    if not m:
        return None
    try:
        val = float(m.group(1))
        if val < 0:
            return None
        return val
    except ValueError:
        return None


def persist_base_scan_retry_later(
    conn: sqlite3.Connection,
    *,
    workflow_id: str,
    retry_reason: str,
    now: datetime,
    hours: int | None = None,
) -> None:
    """Persist/advance the durable ``base_scan`` network retry row.

    Issue #35 R3 (review P0-1): this is the production exhaustion path —
    a Base/background workflow whose safe-read retries exhausted with a
    retry-later-classified failure. Must be called inside the caller's
    write transaction (the same one persisting the FAILED workflow
    state) so the workflow row and the durable retry row commit
    atomically.

    The scope key is the owning workflow id: stable across retries, so
    a continuing outage advances one row's cross-occurrence backoff
    (5m → 15m → 30m → 60m cap) instead of duplicating rows per
    occurrence. A bounded server ``Retry-After`` embedded in the failure
    message (``(retry_after=NNN)``, capped) wins over the schedule.
    Recovery of the same workflow later clears the row
    (:func:`trader.net_recovery.clear_network_retry`).

    Issue #35 R5 (review P0-1): ``hours`` records the ORIGINAL Base
    occurrence horizon (the service's ``horizon_hours``) in the row's
    payload so recovery-dispatch resumes with the same candidate
    universe instead of deriving a horizon from trading config —
    resuming a 48h Base workflow with ``trading.t2_hours`` (2) would
    silently shrink prepare_t24's universe to the T-2 window.
    """
    from trader.net_recovery import (
        FAILURE_DOMAIN_PROXY,
        RETRY_KIND_BASE_SCAN,
        persist_retry_later,
    )

    persist_retry_later(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_BASE_SCAN,
        scope_key=workflow_id,
        retry_reason=retry_reason,
        now=now,
        workflow_id=workflow_id,
        retry_after_seconds=extract_retry_after_seconds(retry_reason),
        payload={"hours": int(hours)} if hours is not None else None,
    )
