import json
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trader.operations_models import (
    AutomationDirective,
    DiagnosticRecord,
    DiagnosticSeverity,
    DiagnosticStatus,
    NON_TERMINAL_T2_REQUIRED_ACTIONS,
    StageAttempt,
    WorkflowRun,
    WorkflowSource,
    WorkflowStage,
    WorkflowStatus,
)
from trader.storage import Storage


# PR #105 (review blocker 5438014001): control-flow progress rank of
# every workflow stage over the shared workflow_runs.stage column.
#
# workflow_runs.stage is the control-flow authority _resume() dispatches
# on, so with concurrent candidate lanes of ONE workflow it must never
# REGRESS below a rank some lane has already legitimately reached. The
# candidate-scoped T-2 ladder intentionally loops inside one rank-7
# region (awaiting_t2_window -> prepare/finalize/preflight -> back to
# awaiting_t2_window): every stage in that region dispatches to the same
# handler (_advance_t2), which re-derives each candidate's true position
# from its own stage-attempt evidence, so intra-region churn is safe
# while inter-region regression (e.g. an in-flight candidate-scoped
# T24 catch-up finalize writing 't24_finalized' over a lane already in
# the T-2 region, or a straggler clobbering the approval gate) is not.
_STAGE_PROGRESS_RANK: dict[WorkflowStage, int] = {
    WorkflowStage.CREATED: 1,
    WorkflowStage.SYNCING: 2,
    WorkflowStage.HEALTH_CHECKED: 3,
    WorkflowStage.SCANNED: 4,
    WorkflowStage.AWAITING_T24_RESEARCH: 5,
    WorkflowStage.T24_FINALIZED: 6,
    WorkflowStage.AWAITING_T2_WINDOW: 7,
    WorkflowStage.AWAITING_T2_RESEARCH: 7,
    WorkflowStage.T2_FINALIZED: 7,
    WorkflowStage.PREFLIGHT_READY: 7,
    WorkflowStage.AWAITING_TRADE_APPROVAL: 8,
    WorkflowStage.EXECUTING: 9,
    WorkflowStage.MONITORING: 9,
    WorkflowStage.REPORTING: 9,
    WorkflowStage.COMPLETED: 10,
}


def _progress_rank(value: str) -> int:
    try:
        return _STAGE_PROGRESS_RANK[WorkflowStage(value)]
    except ValueError:
        # Unknown/legacy stage value: never block the write (old behavior).
        return 0


# PR #105 (blocker 5438014001): a candidate lane whose MOST RECENT
# attempt failed still owes a durable retry; its failure evidence
# (consecutive_failures / last_error / FAILED authority) must survive a
# sibling lane's success. A later COMPLETED attempt of the same
# candidate closes its own failure (single-lane #49 semantics stay
# intact); a later running attempt keeps it open (a retry in flight has
# not recovered anything yet).
_SIBLING_OPEN_FAILURE_SQL = """
SELECT 1 FROM workflow_stage_attempts AS a
WHERE a.workflow_id = ?
  AND a.status = 'failed'
  AND a.candidate_key IS NOT ?
  AND NOT EXISTS (
    SELECT 1 FROM workflow_stage_attempts AS b
    WHERE b.workflow_id = a.workflow_id
      AND b.candidate_key IS a.candidate_key
      AND b.id > a.id
      AND b.status = 'completed'
  )
LIMIT 1
"""


class OperationsStorage:
    def __init__(self, storage: Storage):
        self.storage = storage
        self.conn = storage.conn

    def create_workflow(
        self,
        workflow_id: str,
        source: WorkflowSource,
        created_at: datetime,
        *,
        daily_run_id: str | None = None,
        run_dir: str | None = None,
        pending_action: str | None = None,
    ) -> WorkflowRun:
        timestamp = _normalize_timestamp(created_at)
        with self.storage.transaction() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs(
                    id, source, status, stage, daily_run_id, run_dir,
                    pending_action, consecutive_failures, last_error,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?)
                """,
                (
                    workflow_id,
                    source.value,
                    WorkflowStatus.ACTIVE.value,
                    WorkflowStage.CREATED.value,
                    daily_run_id,
                    run_dir,
                    pending_action,
                    timestamp,
                    timestamp,
                ),
            )
        return self.load_workflow(workflow_id)

    def load_workflow(self, workflow_id: str) -> WorkflowRun:
        row = self.conn.execute(
            "SELECT * FROM workflow_runs WHERE id = ?", (workflow_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"workflow {workflow_id!r} does not exist")
        return _workflow_run(row)

    def latest_active_workflow(self) -> WorkflowRun | None:
        row = self.conn.execute(
            """
            SELECT * FROM workflow_runs
            WHERE status IN ('active', 'waiting', 'blocked')
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """
        ).fetchone()
        return None if row is None else _workflow_run(row)

    def latest_automation_pre_t2_workflow(
        self, *, updated_after: datetime | None = None
    ) -> WorkflowRun | None:
        """Return an unfinished base run that still needs T-24 completion.

        Issue #54 R2 (review 4943983201, blocker 1): after the first
        bounded batch is finalized, the base workflow sits at
        ``awaiting_t2_window`` while it still owns durable unfinished
        T-24 research (``pending_action = 'research_t24'`` — the exact
        state ``_advance_t2`` persists for unfinished siblings). The
        canonical base selector must keep owning that checkpoint owner,
        so the next real no-workflow ``daily-run --source automation``
        occurrence resumes the next batch instead of creating a second
        base workflow whose scan would exclude — and strand — the
        remaining still-future candidates.

        Safety: an ``awaiting_t2_window`` workflow WITHOUT pending T-24
        research (e.g. a pure T-2 window wait) is still not base
        selection work, and one whose candidates all expired is
        terminalized by the #57 lifecycle reconcile that every
        no-workflow base selection runs first
        (``select_base_occurrence_workflow``), so this selector never
        resurrects a dead workflow.
        """
        freshness = ""
        parameters: tuple[object, ...] = ()
        if updated_after is not None:
            freshness = " AND updated_at >= ?"
            parameters = (_normalize_timestamp(updated_after),)
        row = self.conn.execute(
            f"""
            SELECT * FROM workflow_runs
            WHERE source = 'automation'
              AND status IN ('active', 'waiting', 'failed')
              AND (
                  stage IN (
                      'created', 'syncing', 'health_checked', 'scanned',
                      'awaiting_t24_research', 't24_finalized'
                  )
                  OR (
                      stage = 'awaiting_t2_window'
                      AND pending_action = 'research_t24'
                  )
              )
              {freshness}
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """,
            parameters,
        ).fetchone()
        return None if row is None else _workflow_run(row)

    def active_workflows(
        self, *, exclude_id: str | None = None
    ) -> tuple[WorkflowRun, ...]:
        parameters: tuple[object, ...] = ()
        exclusion = ""
        if exclude_id is not None:
            exclusion = " AND id != ?"
            parameters = (exclude_id,)
        rows = self.conn.execute(
            "SELECT * FROM workflow_runs "
            "WHERE status IN ('active', 'waiting')"
            f"{exclusion} ORDER BY created_at, id",
            parameters,
        ).fetchall()
        return tuple(_workflow_run(row) for row in rows)

    def non_terminal_workflows(self) -> tuple[WorkflowRun, ...]:
        """Issue #57: every workflow that has not reached a terminal state.

        Lifecycle reconciliation is the single generic closure path over
        these rows; completed workflows are immutable history and are
        never reprocessed (retirement never deletes anything).
        """
        rows = self.conn.execute(
            "SELECT * FROM workflow_runs WHERE status != 'completed' "
            "ORDER BY created_at, id"
        ).fetchall()
        return tuple(_workflow_run(row) for row in rows)

    def begin_stage(
        self,
        workflow_id: str,
        stage: WorkflowStage,
        input_fingerprint: str,
        started_at: datetime,
        candidate_key: str | None = None,
    ) -> StageAttempt:
        """Open one stage attempt and take the workflow to ACTIVE.

        PR #105 (blocker 5438014001): ``candidate_key`` attributes the
        attempt to one T-2 lane (NULL = base/workflow-wide work), and the
        shared ``workflow_runs.stage`` control column is only moved when
        the new stage does not REGRESS the control-flow progress rank a
        sibling lane already reached — a straggler earlier-stage begin
        must never repoint the control authority at an earlier handler.
        """
        timestamp = _normalize_timestamp(started_at)
        with self.storage.transaction() as conn:
            existing = conn.execute(
                """
                SELECT * FROM workflow_stage_attempts
                WHERE workflow_id = ? AND stage = ? AND input_fingerprint = ?
                ORDER BY attempt DESC LIMIT 1
                """,
                (workflow_id, stage.value, input_fingerprint),
            ).fetchone()
            if existing is not None and existing["status"] == "completed":
                return _stage_attempt(existing)
            workflow = conn.execute(
                "SELECT stage FROM workflow_runs WHERE id = ?", (workflow_id,)
            ).fetchone()
            if workflow is None:
                raise LookupError(f"workflow {workflow_id!r} does not exist")
            latest = conn.execute(
                """
                SELECT COALESCE(MAX(attempt), 0) AS attempt
                FROM workflow_stage_attempts
                WHERE workflow_id = ? AND stage = ?
                """,
                (workflow_id, stage.value),
            ).fetchone()
            cursor = conn.execute(
                """
                INSERT INTO workflow_stage_attempts(
                    workflow_id, stage, attempt, input_fingerprint, status,
                    started_at, completed_at, output_json, error, candidate_key
                ) VALUES (?, ?, ?, ?, 'running', ?, NULL, NULL, NULL, ?)
                """,
                (
                    workflow_id,
                    stage.value,
                    int(latest["attempt"]) + 1,
                    input_fingerprint,
                    timestamp,
                    candidate_key,
                ),
            )
            if _progress_rank(stage.value) >= _progress_rank(
                str(workflow["stage"])
            ):
                conn.execute(
                    """
                    UPDATE workflow_runs
                    SET status = ?, stage = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        WorkflowStatus.ACTIVE.value,
                        stage.value,
                        timestamp,
                        workflow_id,
                    ),
                )
            else:
                # Non-regressing control write: keep the sibling-advanced
                # control stage; only the ACTIVE liveness flag moves.
                conn.execute(
                    """
                    UPDATE workflow_runs
                    SET status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (WorkflowStatus.ACTIVE.value, timestamp, workflow_id),
                )
            attempt_id = int(cursor.lastrowid)
        return self._load_stage_attempt(attempt_id)

    def complete_stage(
        self,
        attempt_id: int,
        output: dict[str, object],
        next_stage: WorkflowStage,
        completed_at: datetime,
    ) -> StageAttempt:
        """Complete one running stage attempt.

        PR #105 (blocker 5438014001) — aggregate-aware transition, all
        inside the same BEGIN IMMEDIATE transaction:

        * the shared ``workflow_runs.stage`` control column only moves
          when ``next_stage`` does not regress the progress rank a
          sibling lane already reached (an earlier-stage lane that
          commits late must not roll the control authority back);
        * ``consecutive_failures``/``last_error`` are only cleared when
          NO other candidate lane of this workflow has an open
          (most-recent-attempt) failure — a sibling's success must not
          silently zero a failed lane's durable retry obligation. A
          lane's own success still clears its own failure exactly as
          before (#49 single-lane semantics are unchanged);
        * a workflow left FAILED by a sibling's open failure stays
          FAILED instead of being flipped back to ACTIVE.
        """
        timestamp = _normalize_timestamp(completed_at)
        output_json = _canonical_json(output)
        with self.storage.transaction() as conn:
            attempt = conn.execute(
                "SELECT * FROM workflow_stage_attempts WHERE id = ?",
                (attempt_id,),
            ).fetchone()
            if attempt is None:
                raise LookupError(f"stage attempt {attempt_id} does not exist")
            if attempt["status"] != "running":
                raise ValueError("only a running stage attempt can be completed")
            conn.execute(
                """
                UPDATE workflow_stage_attempts
                SET status = 'completed', completed_at = ?, output_json = ?,
                    error = NULL
                WHERE id = ?
                """,
                (timestamp, output_json, attempt_id),
            )
            workflow = conn.execute(
                "SELECT status, stage FROM workflow_runs WHERE id = ?",
                (attempt["workflow_id"],),
            ).fetchone()
            sibling_open_failure = (
                conn.execute(
                    _SIBLING_OPEN_FAILURE_SQL,
                    (attempt["workflow_id"], attempt["candidate_key"]),
                ).fetchone()
                is not None
            )
            if next_stage is WorkflowStage.COMPLETED:
                status = WorkflowStatus.COMPLETED
            elif (
                sibling_open_failure
                and workflow["status"] == WorkflowStatus.FAILED.value
            ):
                status = WorkflowStatus.FAILED
            else:
                status = WorkflowStatus.ACTIVE
            assignments = ["status = ?", "updated_at = ?"]
            parameters: list[object] = [status.value, timestamp]
            if (
                _progress_rank(next_stage.value)
                >= _progress_rank(str(workflow["stage"]))
            ):
                assignments.append("stage = ?")
                parameters.append(next_stage.value)
            if not sibling_open_failure:
                assignments.append("consecutive_failures = 0")
                assignments.append("last_error = NULL")
            conn.execute(
                f"UPDATE workflow_runs SET {', '.join(assignments)} "
                "WHERE id = ?",
                (*parameters, attempt["workflow_id"]),
            )
        return self._load_stage_attempt(attempt_id)

    def fail_stage(
        self, attempt_id: int, error: str, failed_at: datetime
    ) -> StageAttempt:
        timestamp = _normalize_timestamp(failed_at)
        with self.storage.transaction() as conn:
            attempt = conn.execute(
                "SELECT * FROM workflow_stage_attempts WHERE id = ?",
                (attempt_id,),
            ).fetchone()
            if attempt is None:
                raise LookupError(f"stage attempt {attempt_id} does not exist")
            if attempt["status"] != "running":
                raise ValueError("only a running stage attempt can be failed")
            conn.execute(
                """
                UPDATE workflow_stage_attempts
                SET status = 'failed', completed_at = ?, error = ?
                WHERE id = ?
                """,
                (timestamp, error, attempt_id),
            )
            conn.execute(
                """
                UPDATE workflow_runs
                SET status = ?, consecutive_failures = consecutive_failures + 1,
                    last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    WorkflowStatus.FAILED.value,
                    error,
                    timestamp,
                    attempt["workflow_id"],
                ),
            )
        return self._load_stage_attempt(attempt_id)

    def upsert_diagnostic(
        self,
        *,
        code: str,
        severity: DiagnosticSeverity,
        scope_type: str,
        scope_id: str,
        approval_required: bool,
        evidence: dict[str, object],
        recommendation: str,
        now: datetime,
    ) -> DiagnosticRecord:
        with self.storage.transaction() as conn:
            return self.upsert_diagnostic_in_transaction(
                conn,
                code=code,
                severity=severity,
                scope_type=scope_type,
                scope_id=scope_id,
                approval_required=approval_required,
                evidence=evidence,
                recommendation=recommendation,
                now=now,
            )

    def upsert_diagnostic_in_transaction(
        self,
        conn: sqlite3.Connection,
        *,
        code: str,
        severity: DiagnosticSeverity,
        scope_type: str,
        scope_id: str,
        approval_required: bool,
        evidence: dict[str, object],
        recommendation: str,
        now: datetime,
    ) -> DiagnosticRecord:
        self._require_transaction(conn)
        timestamp = _normalize_timestamp(now)
        existing = conn.execute(
            """
            SELECT * FROM diagnostics
            WHERE code = ? AND scope_type = ? AND scope_id = ?
            """,
            (code, scope_type, scope_id),
        ).fetchone()
        # Issue #127 review P1-4: ``auto_reconcilable`` is a MONOTONIC
        # conservative latch on an OPEN incident. A generic/unclassified
        # halt (evidence without the marker) must never be "upgraded" to
        # auto-resolvable by a repeated tiered occurrence upserting the
        # same (code, scope_type, scope_id) row — repeated upserts replace
        # evidence_json, so the merge here is the only durable defense.
        # Only a NEW incident (no existing row, or one already resolved —
        # the next genuinely new open) may carry auto_reconcilable=True.
        if (
            evidence.get("auto_reconcilable") is True
            and existing is not None
            and str(existing["status"]) == "open"
        ):
            try:
                prior_evidence = json.loads(existing["evidence_json"] or "{}")
            except (TypeError, ValueError):
                prior_evidence = {}
            if not isinstance(prior_evidence, dict):
                prior_evidence = {}
            if prior_evidence.get("auto_reconcilable") is not True:
                evidence = {
                    **evidence,
                    "auto_reconcilable": False,
                    "auto_reconcilable_downgraded": (
                        "open incident already carries a non-auto-reconcilable "
                        "(generic/manual) occurrence; the marker is monotonic "
                        "fail-closed until this incident is manually resolved"
                    ),
                }
        evidence_json = _canonical_json(evidence)
        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO diagnostics(
                    code, severity, scope_type, scope_id, status,
                    approval_required, evidence_json, recommendation,
                    first_seen_at, last_seen_at, occurrence_count, resolved_at
                ) VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, 1, NULL)
                """,
                (
                    code,
                    severity.value,
                    scope_type,
                    scope_id,
                    int(approval_required),
                    evidence_json,
                    recommendation,
                    timestamp,
                    timestamp,
                ),
            )
            diagnostic_id = int(cursor.lastrowid)
            event_type = "opened"
            prior_state_json = None
        else:
            diagnostic_id = int(existing["id"])
            event_type = "repeated" if existing["status"] == "open" else "opened"
            prior_state_json = _diagnostic_state_json(existing)
            conn.execute(
                """
                UPDATE diagnostics
                SET severity = ?, status = 'open', approval_required = ?,
                    evidence_json = ?, recommendation = ?, last_seen_at = ?,
                    occurrence_count = occurrence_count + 1,
                    resolved_at = NULL
                WHERE id = ?
                """,
                (
                    severity.value,
                    int(approval_required),
                    evidence_json,
                    recommendation,
                    timestamp,
                    diagnostic_id,
                ),
            )
        current = conn.execute(
            "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
        ).fetchone()
        conn.execute(
            """
            INSERT INTO diagnostic_events(
                diagnostic_id, occurred_at, event_type, prior_state_json,
                evidence_json, new_state_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                diagnostic_id,
                timestamp,
                event_type,
                prior_state_json,
                evidence_json,
                _diagnostic_state_json(current),
            ),
        )
        return _diagnostic_record(current)

    def resolve_diagnostic(
        self,
        diagnostic_id: int,
        *,
        evidence: dict[str, object],
        now: datetime,
    ) -> DiagnosticRecord:
        with self.storage.transaction() as conn:
            return self.resolve_diagnostic_in_transaction(
                conn,
                diagnostic_id,
                evidence=evidence,
                now=now,
            )

    def resolve_diagnostic_in_transaction(
        self,
        conn: sqlite3.Connection,
        diagnostic_id: int,
        *,
        evidence: dict[str, object],
        now: datetime,
    ) -> DiagnosticRecord:
        self._require_transaction(conn)
        timestamp = _normalize_timestamp(now)
        evidence_json = _canonical_json(evidence)
        existing = conn.execute(
            "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
        ).fetchone()
        if existing is None:
            raise LookupError(f"diagnostic {diagnostic_id} does not exist")
        if existing["status"] == DiagnosticStatus.RESOLVED.value:
            return _diagnostic_record(existing)
        conn.execute(
            """
            UPDATE diagnostics
            SET status = 'resolved', last_seen_at = ?, resolved_at = ?
            WHERE id = ?
            """,
            (timestamp, timestamp, diagnostic_id),
        )
        current = conn.execute(
            "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
        ).fetchone()
        conn.execute(
            """
            INSERT INTO diagnostic_events(
                diagnostic_id, occurred_at, event_type, prior_state_json,
                evidence_json, new_state_json
            ) VALUES (?, ?, 'resolved', ?, ?, ?)
            """,
            (
                diagnostic_id,
                timestamp,
                _diagnostic_state_json(existing),
                evidence_json,
                _diagnostic_state_json(current),
            ),
        )
        return _diagnostic_record(current)

    def record_repair_event_in_transaction(
        self,
        conn: sqlite3.Connection,
        diagnostic_id: int,
        *,
        evidence: dict[str, object],
        now: datetime,
    ) -> None:
        self._require_transaction(conn)
        row = conn.execute(
            "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"diagnostic {diagnostic_id} does not exist")
        conn.execute(
            """
            INSERT INTO diagnostic_events(
                diagnostic_id, occurred_at, event_type, prior_state_json,
                evidence_json, new_state_json
            ) VALUES (?, ?, 'repaired', ?, ?, ?)
            """,
            (
                diagnostic_id,
                _normalize_timestamp(now),
                _diagnostic_state_json(row),
                _canonical_json(evidence),
                _diagnostic_state_json(row),
            ),
        )

    def _require_transaction(self, conn: sqlite3.Connection) -> None:
        if conn is not self.conn or not conn.in_transaction:
            raise RuntimeError("an active operations transaction is required")

    def record_audit_in_transaction(
        self,
        conn: sqlite3.Connection,
        kind: str,
        payload: dict[str, Any],
        created_at: datetime,
    ) -> None:
        """Issue #57 R3 (review 4943797761 blocker 2): append one audit
        event on an ALREADY-OPEN write transaction.

        The ``workflow_lifecycle_closed`` audit is the only
        machine-readable terminal reason for a reconciled workflow (the
        design deliberately has no ARCHIVED/reason column), so it must
        commit atomically with the guarded terminal workflow UPDATE —
        never in a follow-up transaction where a crash could strand a
        COMPLETED workflow without its closure reason.
        """
        self._require_transaction(conn)
        conn.execute(
            """
            INSERT INTO audit_events(created_at, kind, payload_json)
            VALUES (?, ?, ?)
            """,
            (
                _normalize_timestamp(created_at),
                kind,
                json.dumps(_json_ready(payload)),
            ),
        )

    def record_automation_run(
        self,
        run_id: str,
        directive: AutomationDirective,
        *,
        scope_key: str,
        status: str,
        finding: dict[str, object] | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> str:
        with self.storage.transaction() as conn:
            stored_id, _ = self.record_automation_run_in_transaction(
                conn,
                run_id,
                directive,
                scope_key=scope_key,
                status=status,
                finding=finding,
                started_at=started_at,
                completed_at=completed_at,
            )
        return stored_id

    def record_automation_run_in_transaction(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        directive: AutomationDirective,
        *,
        scope_key: str,
        status: str,
        finding: dict[str, object] | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> tuple[str, str]:
        self._require_transaction(conn)
        scheduled_for = _normalize_timestamp(directive.scheduled_for)
        normalized_started_at = (
            None if started_at is None else _normalize_timestamp(started_at)
        )
        normalized_completed_at = (
            None if completed_at is None else _normalize_timestamp(completed_at)
        )
        finding_json = _canonical_json(
            finding
            if finding is not None
            else {"market_id": directive.market_id, "prompt": directive.prompt}
        )
        existing = conn.execute(
            """
            SELECT id, status, finding_json FROM automation_runs
            WHERE kind = ? AND workflow_id = ? AND scope_key = ?
              AND scheduled_for = ?
            """,
            (
                directive.kind.value,
                directive.workflow_id,
                scope_key,
                scheduled_for,
            ),
        ).fetchone()
        if existing is not None:
            stored_id = str(existing["id"])
            existing_finding = _automation_finding(existing["finding_json"])
            # Issue #54 R4 (review 4945411142, blocker 1): use the ONE
            # shared non-terminal predicate (operations_models) — a
            # completed row whose finding still carries research_t24 /
            # research_t2 / wait_t2 / investigate was falsely
            # terminalized and is repairable, so a later non-completed
            # transition is allowed instead of being refused here.
            existing_is_terminal = existing_finding.get("required_action") not in (
                NON_TERMINAL_T2_REQUIRED_ACTIONS
            )
            if (
                existing["status"] == "completed"
                and existing_is_terminal
                and status != "completed"
            ):
                return stored_id, "completed"
            if finding is not None:
                # Issue #55: an occurrence updating a durably persisted
                # scheduler row keeps the durable scheduler payload keys
                # (kickoff/prompt/rrule/source) so a later dispatcher claim
                # or reconciliation still sees them.
                preserved = {
                    key: existing_finding[key]
                    for key in ("kickoff", "prompt", "rrule", "source")
                    if key in existing_finding and key not in finding
                }
                if preserved:
                    finding_json = _canonical_json({**preserved, **finding})
            conn.execute(
                """
                UPDATE automation_runs
                SET started_at = COALESCE(?, started_at),
                    completed_at = COALESCE(?, completed_at),
                    status = ?, finding_json = ?
                WHERE id = ?
                """,
                (
                    normalized_started_at,
                    normalized_completed_at,
                    status,
                    finding_json,
                    stored_id,
                ),
            )
        else:
            stored_id = run_id
            conn.execute(
                """
                INSERT INTO automation_runs(
                    id, kind, workflow_id, scope_key, scheduled_for,
                    started_at, completed_at, status, finding_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    directive.kind.value,
                    directive.workflow_id,
                    scope_key,
                    scheduled_for,
                    normalized_started_at,
                    normalized_completed_at,
                    status,
                    finding_json,
                ),
            )
        return stored_id, status

    def save_approval(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
        approved_at: datetime,
    ) -> int:
        timestamp = _normalize_timestamp(approved_at)
        with self.storage.transaction() as conn:
            existing = conn.execute(
                """
                SELECT id FROM execution_approvals
                WHERE workflow_id = ? AND strategy_id = ? AND fingerprint = ?
                """,
                (workflow_id, strategy_id, fingerprint),
            ).fetchone()
            if existing is not None:
                return int(existing["id"])
            cursor = conn.execute(
                """
                INSERT INTO execution_approvals(
                    workflow_id, strategy_id, fingerprint, phrase, status,
                    approved_at, invalidated_at, invalidation_reason, order_id
                ) VALUES (?, ?, ?, ?, 'approved', ?, NULL, NULL, NULL)
                """,
                (workflow_id, strategy_id, fingerprint, phrase, timestamp),
            )
            approval_id = int(cursor.lastrowid)
        return approval_id

    def claim_approval(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
        approved_at: datetime,
    ) -> int:
        timestamp = _normalize_timestamp(approved_at)
        with self.storage.transaction() as conn:
            existing = conn.execute(
                """
                SELECT status FROM execution_approvals
                WHERE workflow_id = ? AND strategy_id = ? AND fingerprint = ?
                """,
                (workflow_id, strategy_id, fingerprint),
            ).fetchone()
            if existing is not None:
                raise ValueError(
                    f"approval fingerprint is already {existing['status']}"
                )
            cursor = conn.execute(
                """
                INSERT INTO execution_approvals(
                    workflow_id, strategy_id, fingerprint, phrase, status,
                    approved_at, invalidated_at, invalidation_reason, order_id
                ) VALUES (?, ?, ?, ?, 'approved', ?, NULL, NULL, NULL)
                """,
                (workflow_id, strategy_id, fingerprint, phrase, timestamp),
            )
            return int(cursor.lastrowid)

    def invalidate_approval(
        self, approval_id: int, reason: str, invalidated_at: datetime
    ) -> None:
        timestamp = _normalize_timestamp(invalidated_at)
        with self.storage.transaction() as conn:
            approval = conn.execute(
                "SELECT status FROM execution_approvals WHERE id = ?",
                (approval_id,),
            ).fetchone()
            if approval is None:
                raise LookupError(f"approval {approval_id} does not exist")
            if approval["status"] == "invalidated":
                return
            if approval["status"] != "approved":
                raise ValueError("approval is not approved")
            conn.execute(
                """
                UPDATE execution_approvals
                SET status = 'invalidated', invalidated_at = ?,
                    invalidation_reason = ?
                WHERE id = ?
                """,
                (timestamp, reason, approval_id),
            )

    def consume_approval(self, approval_id: int, order_id: int | None = None) -> None:
        with self.storage.transaction() as conn:
            approval = conn.execute(
                "SELECT status FROM execution_approvals WHERE id = ?",
                (approval_id,),
            ).fetchone()
            if approval is None:
                raise LookupError(f"approval {approval_id} does not exist")
            if approval["status"] != "approved":
                raise ValueError("approval is not approved")
            conn.execute(
                """
                UPDATE execution_approvals
                SET status = 'consumed', order_id = ?
                WHERE id = ?
                """,
                (order_id, approval_id),
            )

    def _load_stage_attempt(self, attempt_id: int) -> StageAttempt:
        row = self.conn.execute(
            "SELECT * FROM workflow_stage_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"stage attempt {attempt_id} does not exist")
        return _stage_attempt(row)

    def _load_diagnostic(self, diagnostic_id: int) -> DiagnosticRecord:
        row = self.conn.execute(
            "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"diagnostic {diagnostic_id} does not exist")
        return _diagnostic_record(row)


def _workflow_run(row: sqlite3.Row) -> WorkflowRun:
    return WorkflowRun(
        id=str(row["id"]),
        source=WorkflowSource(row["source"]),
        status=WorkflowStatus(row["status"]),
        stage=WorkflowStage(row["stage"]),
        daily_run_id=row["daily_run_id"],
        run_dir=row["run_dir"],
        pending_action=row["pending_action"],
        consecutive_failures=int(row["consecutive_failures"]),
        last_error=row["last_error"],
        created_at=_parse_timestamp(row["created_at"]),
        updated_at=_parse_timestamp(row["updated_at"]),
    )


def _stage_attempt(row: sqlite3.Row) -> StageAttempt:
    return StageAttempt(
        id=int(row["id"]),
        workflow_id=str(row["workflow_id"]),
        stage=WorkflowStage(row["stage"]),
        attempt=int(row["attempt"]),
        input_fingerprint=str(row["input_fingerprint"]),
        status=str(row["status"]),
        started_at=_parse_timestamp(row["started_at"]),
        completed_at=(
            None
            if row["completed_at"] is None
            else _parse_timestamp(row["completed_at"])
        ),
        output=(None if row["output_json"] is None else json.loads(row["output_json"])),
        error=row["error"],
        candidate_key=row["candidate_key"],
    )


def _diagnostic_record(row: sqlite3.Row) -> DiagnosticRecord:
    return DiagnosticRecord(
        id=int(row["id"]),
        code=str(row["code"]),
        severity=DiagnosticSeverity(row["severity"]),
        scope_type=str(row["scope_type"]),
        scope_id=str(row["scope_id"]),
        status=DiagnosticStatus(row["status"]),
        approval_required=bool(row["approval_required"]),
        evidence=json.loads(row["evidence_json"]),
        recommendation=str(row["recommendation"]),
        first_seen_at=_parse_timestamp(row["first_seen_at"]),
        last_seen_at=_parse_timestamp(row["last_seen_at"]),
        occurrence_count=int(row["occurrence_count"]),
        resolved_at=(
            None if row["resolved_at"] is None else _parse_timestamp(row["resolved_at"])
        ),
    )


def _diagnostic_state_json(row: sqlite3.Row) -> str:
    return _canonical_json(
        {
            "approval_required": bool(row["approval_required"]),
            "occurrence_count": int(row["occurrence_count"]),
            "recommendation": row["recommendation"],
            "resolved_at": row["resolved_at"],
            "severity": row["severity"],
            "status": row["status"],
        }
    )


def _normalize_timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _canonical_json(value: Any) -> str:
    return json.dumps(_json_ready(value), sort_keys=True, separators=(",", ":"))


def _automation_finding(raw: object) -> dict[str, object]:
    try:
        value = json.loads(str(raw))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _json_ready(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value
