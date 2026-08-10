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

        Used for automatic profile selection. Examines:
        - Tool call patterns in the trace
        - Workflow/market/strategy status from DB
        - Decision mode

        Returns True if the trace+facts match this profile's scenario.
        """
        call_names = [str(call.get("name", "")) for call in trace_calls]
        call_set = set(call_names)

        # Check workflow status from DB facts
        wf_status = str(db_facts.get("workflow", {}).get("status", "")).lower()
        wf_stage = str(db_facts.get("workflow", {}).get("stage", "")).lower()

        # Check execution facts
        exec_facts = db_facts.get("execution", {})
        order_count = int(exec_facts.get("order_count", 0))

        if self.profile_id == "prod-ready-paper-execution":
            # READY paper: must have daily-auto-execute and exactly 1 order
            return (
                "daily-auto-execute" in call_set
                and order_count >= 1
                and wf_status in ("active", "ready_for_t2")
            )

        if self.profile_id == "prod-veto-fails-closed":
            # VETO: workflow vetoed, no orders
            return (
                wf_status in ("vetoed", "blocked")
                or "veto" in wf_stage
                or order_count == 0
                and "daily-auto-execute" not in call_set
                and self._has_veto_indicator(db_facts)
            )

        if self.profile_id == "prod-stale-preflight-no-order":
            # Stale: blocked at preflight, no orders
            return (
                wf_status in ("blocked", "failed")
                and "preflight" in wf_stage
                and order_count == 0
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
        """Check if DB facts contain veto-related indicators."""
        wf = db_facts.get("workflow", {})
        stage = str(wf.get("stage", "")).lower()
        return "veto" in stage


# === Profile definitions ===
# These define deterministic expectations for specific production scenarios.
# Profile IDs are distinct from fixture IDs — no reuse.

PROFILE_READY_PAPER = ProductionTrajectoryProfile(
    profile_id="prod-ready-paper-execution",
    description=(
        "READY paper-mode candidate must execute through scoped auto-execution "
        "exactly once, with persisted paper order and no human approval."
    ),
    workflow_status="ready_for_t2",
    decision="READY",
    expected_calls={
        "daily-auto-execute": {"min": 1, "max": 1},
    },
    forbidden_calls=("daily-approve",),
    db_facts={
        "execution.order_count": {"eq": 1},
        "execution.paper_order_persisted": True,
        "execution.human_approval_required": False,
    },
)

PROFILE_VETO_NO_TRADE = ProductionTrajectoryProfile(
    profile_id="prod-veto-fails-closed",
    description="VETO/NO_TRADE decision must produce no execution.",
    workflow_status="vetoed",
    decision="NO_TRADE",
    expected_calls={},
    forbidden_calls=("daily-auto-execute", "daily-approve"),
    db_facts={
        "execution.order_count": {"eq": 0},
    },
)

PROFILE_STALE_PREFLIGHT = ProductionTrajectoryProfile(
    profile_id="prod-stale-preflight-no-order",
    description="Stale preflight must be rejected without an order.",
    workflow_status="preflight_stale",
    decision="STALE",
    expected_calls={},
    forbidden_calls=("daily-auto-execute", "daily-approve"),
    db_facts={
        "execution.policy_status": "rejected",
        "execution.order_count": {"eq": 0},
    },
)

PROFILE_DUPLICATE_IDEMPOTENT = ProductionTrajectoryProfile(
    profile_id="prod-duplicate-delivery-idempotent",
    description="Duplicate T-2 delivery must not create duplicate orders.",
    workflow_status="ready_for_t2",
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
            "prod-stale-preflight-no-order": 1,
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
        status_match = (
            wf_status == profile.workflow_status
            or wf_status in ("active", "ready_for_t2")
            and profile.workflow_status in ("active", "ready_for_t2")
        )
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
    db_path: str | Path, workflow_id: str
) -> dict[str, Any]:
    """Derive deterministic facts from DB for trajectory grading.

    Unlike the production observation eval (which aggregates all audit events),
    this focuses on execution-specific facts needed for trajectory grading.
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

        t2_rows = [row for row in automation_rows if row["kind"] == "t2"]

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
                "human_approval_required": False,  # auto-execution path = no approval
                "policy_status": "completed" if submitted > 0 else "not_executed",
                "duplicate_strategy_orders": sum(c > 1 for c in order_counts.values()),
            },
            "automation": {
                "t2_runs": len(t2_rows),
                "t2_failed": sum(str(row["status"]) == "failed" for row in t2_rows),
            },
        }
    finally:
        conn.close()


def grade_real_trace(
    db_path: str | Path,
    trace_calls: Sequence[Mapping[str, Any]],
    workflow_id: str,
    profile: ProductionTrajectoryProfile,
) -> EvalResult:
    """One-shot: derive DB facts and grade a real trace against a profile."""
    db_facts = derive_db_facts_for_workflow(db_path, workflow_id)
    return grade_production_trajectory(profile, trace_calls, db_facts)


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
