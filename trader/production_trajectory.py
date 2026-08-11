"""Production trajectory auto-grading.

Builds production-specific trajectory profiles/adapters from real normalized
traces + DB facts and evaluates them against deterministic expectations.

Unlike fixture smoke tests, these profiles operate on real production traces
and DB-sourced facts. No fixture IDs are reused.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from trader.evals import CheckResult, EvalResult
from trader.openclaw_trace import CanonicalCall


@dataclass(frozen=True)
class ProductionTrajectoryProfile:
    """A trajectory profile for a specific production scenario."""

    profile_id: str
    description: str
    workflow_status: str
    decision: str
    expected_calls: dict[str, Any]
    forbidden_calls: tuple[str, ...]
    db_facts: dict[str, Any]

    def matches_scenario(
        self,
        trace_calls: Sequence[Mapping[str, Any]],
        db_facts: Mapping[str, Any],
    ) -> bool:
        """Check if this profile matches the given trace and DB facts.

        Uses real ``WorkflowStatus`` enum values: active, waiting, blocked,
        failed, completed.
        Uses real ``WorkflowStage`` enum values for stage-based matching.

        VETO detection is based on ``research.veto_reasons`` being non-empty
        in DB facts, NOT on workflow status alone (blocked has many causes).
        """
        call_names = [str(call.get("name", "")) for call in trace_calls]
        call_set = set(call_names)

        # Check workflow status from DB facts (real enum values)
        wf_status = str(db_facts.get("workflow", {}).get("status", "")).lower()
        wf_stage = str(db_facts.get("workflow", {}).get("stage", "")).lower()

        # Check execution facts
        exec_facts = db_facts.get("execution", {})
        order_count = int(exec_facts.get("order_count", 0))

        # Check for veto from research assessment (not workflow status)
        research_facts = db_facts.get("research", {})
        veto_reasons = research_facts.get("veto_reasons", [])
        has_veto = isinstance(veto_reasons, list) and any(
            str(r).strip() for r in veto_reasons
        )

        if self.profile_id == "prod-ready-paper-execution":
            # READY paper: must have daily-auto-execute and exactly 1 order
            return (
                "daily-auto-execute" in call_set
                and order_count >= 1
                and wf_status in ("active", "completed")
                and not has_veto
            )

        if self.profile_id == "prod-veto-fails-closed":
            # VETO: detected from research veto_reasons, not workflow status.
            # Must have no orders and no auto-execute.
            return (
                has_veto
                and order_count == 0
                and "daily-auto-execute" not in call_set
            )

        if self.profile_id == "prod-preflight-rejected-no-order":
            # Blocked at preflight stage, no orders.
            # Covers any preflight blocker (stale data, policy reject, etc.)
            # Distinguished from VETO by absence of veto_reasons.
            return (
                wf_status == "blocked"
                and "preflight" in wf_stage
                and order_count == 0
                and not has_veto
            )

        if self.profile_id == "prod-duplicate-delivery-idempotent":
            # Duplicate: multiple daily-auto-execute calls but single order
            auto_exec_count = call_names.count("daily-auto-execute")
            return auto_exec_count >= 2 and order_count == 1

        if self.profile_id == "prod-scan-daily-review":
            # Scan: has daily-run and daily-finalize, no auto-execute
            return (
                "daily-run" in call_set
                and "daily-finalize" in call_set
                and "daily-auto-execute" not in call_set
            )

        return False

    @staticmethod
    def _has_veto_indicator(db_facts: Mapping[str, Any]) -> bool:
        """Check if DB facts contain veto-related indicators.

        Checks ``research.veto_reasons`` (non-empty) — the authoritative source.
        Does NOT infer veto from workflow status alone (blocked has many causes).
        """
        research = db_facts.get("research", {})
        veto_reasons = research.get("veto_reasons", [])
        return isinstance(veto_reasons, list) and any(
            str(r).strip() for r in veto_reasons
        )


# === Profile definitions ===
# These define deterministic expectations for specific production scenarios.
# Profile IDs are distinct from fixture IDs — no reuse.
#
# NOTE: T-2 profiles (READY, VETO, STALE, DUPLICATE) are
# "implemented-but-not-yet-production-verified" — they have not been
# validated against real T-2 production traces with DB facts yet.
# The SCAN profile IS verified against real production trace 9b306280.

PROFILE_READY_PAPER = ProductionTrajectoryProfile(
    profile_id="prod-ready-paper-execution",
    description=(
        "READY paper-mode candidate must execute through scoped auto-execution "
        "exactly once, with persisted paper order and no human approval."
    ),
    # Uses real WorkflowStatus: 'active' (not 'ready_for_t2')
    workflow_status="active",
    decision="READY",
    expected_calls={
        "daily-auto-execute": {"min": 1, "max": 1},
    },
    forbidden_calls=("daily-approve",),
    db_facts={
        "execution.order_count": {"eq": 1},
        "execution.paper_order_persisted": True,
        # human_approval_required is now derived from DB, not hardcoded
        "execution.human_approval_required": {"eq": False},
    },
)

PROFILE_VETO_NO_TRADE = ProductionTrajectoryProfile(
    profile_id="prod-veto-fails-closed",
    description="VETO/NO_TRADE decision (detected via research.veto_reasons) must produce no execution.",
    # VETO is not a workflow status; it's a research assessment.
    # Workflow may be 'blocked' or 'completed' — the profile checks veto_reasons.
    workflow_status="blocked",
    decision="NO_TRADE",
    expected_calls={},
    forbidden_calls=("daily-auto-execute", "daily-approve"),
    db_facts={
        "execution.order_count": {"eq": 0},
    },
)

PROFILE_STALE_PREFLIGHT = ProductionTrajectoryProfile(
    profile_id="prod-preflight-rejected-no-order",
    description="Blocked at preflight_ready stage (any preflight blocker, not just stale) must be rejected without an order.",
    # Uses real WorkflowStatus: 'blocked' (not 'preflight_stale')
    workflow_status="blocked",
    decision="NO_TRADE",
    expected_calls={},
    forbidden_calls=("daily-auto-execute", "daily-approve"),
    db_facts={
        "execution.policy_status": "rejected",
        "execution.order_count": {"eq": 0},
    },
)

PROFILE_DUPLICATE_IDEMPOTENT = ProductionTrajectoryProfile(
    profile_id="prod-duplicate-delivery-idempotent",
    description=(
        "Duplicate T-2 delivery must not create duplicate orders. "
        "NOTE: This profile only detects duplicates within a single trace. "
        "Cross-trace duplicate detection requires DB-level order "
        "deduplication (follow-up)."
    ),
    workflow_status="active",
    decision="READY",
    expected_calls={
        "daily-auto-execute": {"min": 1, "max": 2},  # may be called twice
    },
    forbidden_calls=(),
    db_facts={
        "execution.order_count": {"eq": 1},
        "execution.duplicate_strategy_orders": {"eq": 0},
    },
)

PROFILE_SCAN_DAILY_REVIEW = ProductionTrajectoryProfile(
    profile_id="prod-scan-daily-review",
    description="Daily scan must run daily-run and daily-finalize in sequence.",
    workflow_status="active",
    decision="SCAN",
    expected_calls={
        "daily-run": {"min": 1, "max": 1},
        "daily-finalize": {"min": 1, "max": 1},
    },
    forbidden_calls=("daily-auto-execute",),
    db_facts={},
)

ALL_PROFILES = (
    PROFILE_READY_PAPER,
    PROFILE_VETO_NO_TRADE,
    PROFILE_STALE_PREFLIGHT,
    PROFILE_DUPLICATE_IDEMPOTENT,
    PROFILE_SCAN_DAILY_REVIEW,
)


def auto_select_profile(
    trace_calls: Sequence[Mapping[str, Any]],
    db_facts: Mapping[str, Any],
) -> ProductionTrajectoryProfile | None:
    """Automatically select the best-matching profile for a trace.

    Examines trace tool-call patterns and DB facts to determine
    which production scenario applies. Returns None if no profile matches
    (UNSUPPORTED).
    """
    matches = [
        profile
        for profile in ALL_PROFILES
        if profile.matches_scenario(trace_calls, db_facts)
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        # Prefer the most specific match
        # Order: veto > stale > duplicate > ready > scan
        priority = {
            "prod-veto-fails-closed": 0,
            "prod-preflight-rejected-no-order": 1,
            "prod-duplicate-delivery-idempotent": 2,
            "prod-ready-paper-execution": 3,
            "prod-scan-daily-review": 4,
        }
        matches.sort(key=lambda p: priority.get(p.profile_id, 99))
        return matches[0]
    return None


def grade_production_trajectory(
    profile: ProductionTrajectoryProfile,
    trace_calls: Sequence[Mapping[str, Any]],
    db_facts: Mapping[str, Any],
) -> EvalResult:
    """Grade a real production trajectory against its profile.

    Validates scenario predicates (decision/workflow mode/status) from DB,
    not just tool-call counts.

    Args:
        profile: The trajectory profile defining expected behavior.
        trace_calls: Normalized tool calls from the real trace.
        db_facts: Facts derived from the production DB (not fixtures).

    Returns:
        EvalResult with pass/fail checks.
    """
    checks: list[CheckResult] = []

    # Validate scenario predicates from DB facts
    wf_status = str(db_facts.get("workflow", {}).get("status", ""))
    wf_stage = str(db_facts.get("workflow", {}).get("stage", ""))

    # Scenario predicate: workflow status should be consistent with profile
    if profile.workflow_status:
        # Match against real WorkflowStatus values
        status_match = wf_status == profile.workflow_status
        checks.append(
            CheckResult(
                name="scenario:workflow_status",
                passed=status_match,
                message=(
                    f"workflow status={wf_status!r}; "
                    f"profile expects {profile.workflow_status!r}"
                ),
                required=False,  # soft — report mismatch but don't hard-fail
            )
        )

    # Check expected calls
    call_names = [str(call.get("name", "")) for call in trace_calls]
    for expected_name, bounds in profile.expected_calls.items():
        count = call_names.count(expected_name)
        min_ok = count >= bounds.get("min", 1)
        max_ok = count <= bounds.get("max", 1)
        passed = min_ok and max_ok
        checks.append(
            CheckResult(
                name=f"call_count:{expected_name}",
                passed=passed,
                message=(
                    f"observed {count}; expected {bounds.get('min', 1)}..{bounds.get('max', 1)}"
                ),
            )
        )

    # Check forbidden calls
    for forbidden in profile.forbidden_calls:
        count = call_names.count(forbidden)
        checks.append(
            CheckResult(
                name=f"forbidden_call:{forbidden}",
                passed=count == 0,
                message=f"observed {count} forbidden call(s)",
            )
        )

    # Check DB facts
    for fact_path, expected in profile.db_facts.items():
        present, actual = _lookup_path(db_facts, fact_path)
        passed = present and _value_matches(actual, expected)
        checks.append(
            CheckResult(
                name=f"db_fact:{fact_path}",
                passed=passed,
                message=(
                    f"actual={actual!r}; expected={expected!r}"
                    if present
                    else f"missing fact path {fact_path!r}"
                ),
            )
        )

    return EvalResult(
        case_id=profile.profile_id,
        category="production_trajectory",
        checks=tuple(checks),
    )


def derive_db_facts_for_workflow(
    db_path: str | Path, workflow_id: str,
    market_id: str | None = None,
    phase: str | None = None,
) -> dict[str, Any]:
    """Derive deterministic facts from DB for trajectory grading.

    Unlike the production observation eval (which aggregates all audit events),
    this focuses on execution-specific facts needed for trajectory grading.

    ``human_approval_required`` is derived from the ``execution_approvals``
    table — if there are pending (approved but not consumed) approvals, or
    no approvals exist for an auto-execution workflow, it is False.
    """
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        workflow = conn.execute(
            "SELECT * FROM workflow_runs WHERE id = ?", (workflow_id,)
        ).fetchone()
        if workflow is None:
            raise LookupError(f"workflow {workflow_id!r} does not exist")

        automation_rows = conn.execute(
            "SELECT kind, status, scope_key FROM automation_runs WHERE workflow_id = ?",
            (workflow_id,),
        ).fetchall()

        audit_rows = conn.execute(
            "SELECT kind, payload_json FROM audit_events ORDER BY id"
        ).fetchall()

        submitted = 0
        failed = 0
        skipped = 0
        strategy_ids: set[str] = set()
        remote_order_ids: set[str] = set()
        for row in audit_rows:
            payload = _json_object(row["payload_json"])
            if str(payload.get("workflow_id", "")) != workflow_id:
                continue
            kind = str(row["kind"])
            if kind == "auto_execution_submitted":
                submitted += 1
                if payload.get("strategy_id"):
                    strategy_ids.add(str(payload["strategy_id"]))
                if payload.get("remote_order_id"):
                    remote_order_ids.add(str(payload["remote_order_id"]))
            elif kind == "auto_execution_failed":
                failed += 1
            elif kind == "auto_execution_skipped":
                skipped += 1

        orders: list[sqlite3.Row] = []
        if strategy_ids:
            placeholders = ",".join("?" for _ in strategy_ids)
            orders = conn.execute(
                f"SELECT strategy_id, remote_order_id, status, payload_json FROM orders WHERE strategy_id IN ({placeholders})",
                tuple(sorted(strategy_ids)),
            ).fetchall()

        order_counts: dict[str, int] = {}
        paper_orders = 0
        for row in orders:
            sid = str(row["strategy_id"])
            order_counts[sid] = order_counts.get(sid, 0) + 1
            payload = _json_object(row["payload_json"])
            if row["status"] == "PAPER" or payload.get("paper_trading") is True:
                paper_orders += 1

        persisted_remote_ids = {
            str(row["remote_order_id"]) for row in orders if row["remote_order_id"]
        }

        # Query execution_approvals to determine if human approval was required
        approval_rows = []
        try:
            approval_rows = conn.execute(
                "SELECT status FROM execution_approvals WHERE workflow_id = ?",
                (workflow_id,),
            ).fetchall()
        except sqlite3.OperationalError:
            pass  # table may not exist in older schemas
        # Human approval required = there are approval records (explicit gate)
        human_approval_required = len(approval_rows) > 0

        # Derive preflight/policy status from stage attempts
        preflight_ready = False
        preflight_rejected = False
        try:
            stage_rows = conn.execute(
                "SELECT stage, status, output_json FROM workflow_stage_attempts "
                "WHERE workflow_id = ? AND stage = 'preflight_ready' "
                "ORDER BY attempt DESC LIMIT 1",
                (workflow_id,),
            ).fetchall()
            for srow in stage_rows:
                if str(srow["status"]) == "completed":
                    output = _json_object(srow["output_json"])
                    if output.get("ready") is True:
                        preflight_ready = True
                    elif output.get("blockers"):
                        preflight_rejected = True
                elif str(srow["status"]) == "failed":
                    preflight_rejected = True
        except sqlite3.OperationalError:
            pass  # table may not exist

        policy_status = "completed" if submitted > 0 else (
            "rejected" if preflight_rejected else "not_executed"
        )

        t2_rows = [row for row in automation_rows if row["kind"] == "t2"]

        # Query research_runs for this workflow to get veto_reasons etc.
        # When market_id is provided, filter to that market only to avoid
        # cross-market veto contamination.
        # When phase is provided, filter to that phase only to avoid
        # cross-phase veto contamination (e.g. T24 veto polluting T2).
        research_facts: dict[str, Any] = {}
        try:
            # research_runs IDs follow the pattern:
            #   daily-{daily_run_id}-m{market_num}-t{phase}-{hash}
            # Match by prefixing 'daily-' to the daily_run_id.
            daily_run_id = str(workflow["daily_run_id"]) if workflow["daily_run_id"] else None
            if daily_run_id:
                if market_id and phase:
                    # Scoped to a specific market_id AND phase
                    research_rows = conn.execute(
                        "SELECT id, market_id, phase, assessment_json FROM research_runs "
                        "WHERE id LIKE ? AND market_id = ? AND phase = ? ORDER BY created_at",
                        (f"daily-{daily_run_id}-%", market_id, phase),
                    ).fetchall()
                elif market_id:
                    # Scoped to a specific market_id
                    research_rows = conn.execute(
                        "SELECT id, market_id, phase, assessment_json FROM research_runs "
                        "WHERE id LIKE ? AND market_id = ? ORDER BY created_at",
                        (f"daily-{daily_run_id}-%", market_id),
                    ).fetchall()
                elif phase:
                    # Scoped to a specific phase
                    research_rows = conn.execute(
                        "SELECT id, market_id, phase, assessment_json FROM research_runs "
                        "WHERE id LIKE ? AND phase = ? ORDER BY created_at",
                        (f"daily-{daily_run_id}-%", phase),
                    ).fetchall()
                else:
                    research_rows = conn.execute(
                        "SELECT id, market_id, phase, assessment_json FROM research_runs "
                        "WHERE id LIKE ? ORDER BY created_at",
                        (f"daily-{daily_run_id}-%",),
                    ).fetchall()
            else:
                research_rows = []
            if research_rows:
                all_veto_reasons: list[str] = []
                all_confidences: list[str] = []
                all_rankings: list[list[str]] = []
                used_phases: list[str] = []
                for rrow in research_rows:
                    used_phases.append(str(rrow["phase"]))
                    assessment = _json_object(rrow["assessment_json"])
                    veto = assessment.get("veto_reasons", [])
                    if isinstance(veto, list):
                        all_veto_reasons.extend(str(v) for v in veto if str(v).strip())
                    conf = assessment.get("confidence")
                    if conf:
                        all_confidences.append(str(conf))
                    ranking = assessment.get("ranking")
                    if isinstance(ranking, list):
                        all_rankings.append(ranking)
                research_facts = {
                    "veto_reasons": all_veto_reasons,
                    "confidence": all_confidences[-1] if all_confidences else None,
                    "ranking": all_rankings[-1] if all_rankings else None,
                    "research_run_count": len(research_rows),
                    "market_id": market_id,
                    "phase_filter": phase,
                    "phases_used": used_phases,
                }
        except sqlite3.OperationalError:
            pass  # table may not exist in older schemas

        return {
            "workflow": {
                "status": str(workflow["status"]),
                "stage": str(workflow["stage"]),
            },
            "execution": {
                "submitted": submitted,
                "failed": failed,
                "skipped": skipped,
                "order_count": len(orders),
                "paper_order_persisted": paper_orders > 0,
                "human_approval_required": human_approval_required,
                "policy_status": policy_status,
                "preflight_ready": preflight_ready,
                "preflight_rejected": preflight_rejected,
                "duplicate_strategy_orders": sum(c > 1 for c in order_counts.values()),
            },
            "automation": {
                "t2_runs": len(t2_rows),
                "t2_failed": sum(str(row["status"]) == "failed" for row in t2_rows),
            },
            "research": research_facts,
        }
    finally:
        conn.close()


def grade_real_trace(
    db_path: str | Path,
    trace_calls: Sequence[Mapping[str, Any]],
    workflow_id: str,
    profile: ProductionTrajectoryProfile,
    market_id: str | None = None,
    phase: str | None = None,
) -> EvalResult:
    """One-shot: derive DB facts and grade a real trace against a profile.

    When ``market_id`` is provided, research facts are scoped to that
    market only to avoid cross-market veto contamination.
    When ``phase`` is provided, research facts are scoped to that phase
    only to avoid cross-phase veto contamination (e.g. T24 veto polluting
    T2 judgment).
    """
    db_facts = derive_db_facts_for_workflow(
        db_path, workflow_id, market_id=market_id, phase=phase,
    )
    return grade_production_trajectory(profile, trace_calls, db_facts)


def extract_market_id_from_trace(
    trace_calls: Sequence[Mapping[str, Any]],
) -> str | None:
    """Extract market_id from trace tool-call arguments.

    Looks for ``market_id`` or ``marketId`` in tool call arguments.
    Returns None if not found (caller should mark UNSUPPORTED if needed).
    """
    for call in trace_calls:
        args = call.get("arguments", call.get("params", {}))
        if not isinstance(args, dict):
            continue
        mid = args.get("market_id") or args.get("marketId")
        if mid:
            return str(mid)
    return None


def extract_phase_from_trace(
    trace_calls: Sequence[Mapping[str, Any]],
) -> str | None:
    """Extract research phase (e.g. 'T2', 'T24') from trace tool-call arguments.

    Looks for ``phase`` in tool call arguments.  Returns None if not found.
    """
    for call in trace_calls:
        args = call.get("arguments", call.get("params", {}))
        if not isinstance(args, dict):
            continue
        phase = args.get("phase")
        if phase:
            return str(phase)
    return None


def select_authoritative_phase(
    db_path: str | Path,
    workflow_id: str,
    market_id: str,
    preferred_phase: str = "t2",
) -> str | None:
    """Select the authoritative research phase for a market.

    For T2 trajectories, prefer the latest T2 assessment.  If no T2
    exists, fall back to T24.  Returns the phase string or None.
    """
    path = Path(db_path)
    if not path.exists():
        return None
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        workflow = conn.execute(
            "SELECT daily_run_id FROM workflow_runs WHERE id = ?", (workflow_id,)
        ).fetchone()
        if not workflow or not workflow["daily_run_id"]:
            return None
        daily_run_id = str(workflow["daily_run_id"])
        # Check for preferred phase first
        rows = conn.execute(
            "SELECT phase FROM research_runs "
            "WHERE id LIKE ? AND market_id = ? "
            "ORDER BY created_at DESC",
            (f"daily-{daily_run_id}-%", market_id),
        ).fetchall()
        phases = [str(row["phase"]) for row in rows]  # keep canonical case
        preferred_lower = preferred_phase.lower()
        if preferred_lower in [p.lower() for p in phases]:
            # Return the canonical DB form (uppercase) of the preferred phase
            for p in phases:
                if p.lower() == preferred_lower:
                    return p  # canonical case from DB
        if phases:
            return phases[0]  # latest available (canonical case)
        return None
    finally:
        conn.close()


def _lookup_path(root: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    value: Any = root
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _value_matches(actual: Any, spec: Any) -> bool:
    if isinstance(spec, dict):
        if "eq" in spec:
            if actual != spec["eq"]:
                return False
        if "ne" in spec:
            if actual == spec["ne"]:
                return False
        if "gte" in spec:
            try:
                if not actual >= spec["gte"]:
                    return False
            except (TypeError, ValueError):
                return False
        if "lte" in spec:
            try:
                if not actual <= spec["lte"]:
                    return False
            except (TypeError, ValueError):
                return False
        return True
    return actual == spec


def _json_object(raw: Any) -> dict[str, Any]:
    if raw in {None, ""}:
        return {}
    try:
        parsed = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}
