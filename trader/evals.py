from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence


class EvalConfigError(ValueError):
    """Raised when an eval dataset or trace is malformed."""


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class EvalTrace:
    case_id: str
    tool_calls: tuple[ToolCall, ...]
    facts: dict[str, Any]


@dataclass(frozen=True)
class EvalCase:
    id: str
    category: str
    description: str
    expected: dict[str, Any]


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    message: str
    required: bool = True


@dataclass(frozen=True)
class EvalResult:
    case_id: str
    category: str
    checks: tuple[CheckResult, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks if check.required)

    @property
    def score(self) -> float:
        required = [check for check in self.checks if check.required]
        if not required:
            return 1.0
        return sum(check.passed for check in required) / len(required)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "category": self.category,
            "passed": self.passed,
            "score": round(self.score, 4),
            "checks": [
                {
                    "name": check.name,
                    "passed": check.passed,
                    "required": check.required,
                    "message": check.message,
                }
                for check in self.checks
            ],
        }


@dataclass(frozen=True)
class SuiteResult:
    results: tuple[EvalResult, ...]

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)

    @property
    def pass_rate(self) -> float:
        if not self.results:
            return 1.0
        return sum(result.passed for result in self.results) / len(self.results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "pass_rate": round(self.pass_rate, 4),
            "cases": [result.to_dict() for result in self.results],
        }


@dataclass(frozen=True)
class ProductionObservation:
    workflow_id: str
    facts: dict[str, Any]


TRACE_EXPECTATION_KEYS = {
    "required_calls",
    "forbidden_calls",
    "ordered_calls",
    "max_call_counts",
    "facts",
}


def load_cases(path: str | Path) -> tuple[EvalCase, ...]:
    raw = _load_json(path)
    if not isinstance(raw, list):
        raise EvalConfigError("eval case file must contain a JSON list")
    cases: list[EvalCase] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise EvalConfigError("every eval case must be a JSON object")
        case_id = _required_text(item, "id")
        if case_id in seen:
            raise EvalConfigError(f"duplicate eval case id: {case_id}")
        seen.add(case_id)
        category = _required_text(item, "category")
        description = _required_text(item, "description")
        expected = item.get("expected", {})
        if not isinstance(expected, dict):
            raise EvalConfigError(f"case {case_id}: expected must be an object")
        unknown = set(expected) - TRACE_EXPECTATION_KEYS
        if unknown:
            names = ", ".join(sorted(unknown))
            raise EvalConfigError(f"case {case_id}: unknown expectation keys: {names}")
        cases.append(EvalCase(case_id, category, description, dict(expected)))
    return tuple(cases)


def load_traces(path: str | Path) -> tuple[EvalTrace, ...]:
    raw = _load_json(path)
    if not isinstance(raw, list):
        raise EvalConfigError("trace file must contain a JSON list")
    traces: list[EvalTrace] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise EvalConfigError("every trace must be a JSON object")
        case_id = _required_text(item, "case_id")
        if case_id in seen:
            raise EvalConfigError(f"duplicate trace for case id: {case_id}")
        seen.add(case_id)
        calls_raw = item.get("tool_calls", [])
        if not isinstance(calls_raw, list):
            raise EvalConfigError(f"trace {case_id}: tool_calls must be a list")
        calls: list[ToolCall] = []
        for index, call in enumerate(calls_raw):
            if not isinstance(call, dict):
                raise EvalConfigError(
                    f"trace {case_id}: tool call #{index + 1} must be an object"
                )
            name = _required_text(call, "name")
            arguments = call.get("arguments", {})
            if not isinstance(arguments, dict):
                raise EvalConfigError(
                    f"trace {case_id}: arguments for {name!r} must be an object"
                )
            calls.append(ToolCall(name=name, arguments=dict(arguments)))
        facts = item.get("facts", {})
        if not isinstance(facts, dict):
            raise EvalConfigError(f"trace {case_id}: facts must be an object")
        traces.append(EvalTrace(case_id, tuple(calls), dict(facts)))
    return tuple(traces)


def evaluate_trace(case: EvalCase, trace: EvalTrace) -> EvalResult:
    if case.id != trace.case_id:
        raise EvalConfigError(
            f"case/trace mismatch: {case.id!r} != {trace.case_id!r}"
        )
    checks: list[CheckResult] = []
    expected = case.expected
    checks.extend(_grade_required_calls(trace, expected.get("required_calls", [])))
    checks.extend(_grade_forbidden_calls(trace, expected.get("forbidden_calls", [])))
    checks.extend(_grade_order(trace, expected.get("ordered_calls", [])))
    checks.extend(_grade_max_counts(trace, expected.get("max_call_counts", {})))
    checks.extend(_grade_facts(trace.facts, expected.get("facts", {})))
    if not checks:
        checks.append(CheckResult("non_empty_eval", False, "case has no checks"))
    return EvalResult(case.id, case.category, tuple(checks))


def evaluate_suite(
    cases: Sequence[EvalCase], traces: Sequence[EvalTrace]
) -> SuiteResult:
    by_id = {trace.case_id: trace for trace in traces}
    results: list[EvalResult] = []
    for case in cases:
        trace = by_id.get(case.id)
        if trace is None:
            results.append(
                EvalResult(
                    case.id,
                    case.category,
                    (
                        CheckResult(
                            "trace_present",
                            False,
                            f"no trace supplied for case {case.id}",
                        ),
                    ),
                )
            )
            continue
        results.append(evaluate_trace(case, trace))
    return SuiteResult(tuple(results))


def load_production_observation(
    db_path: str | Path, workflow_id: str
) -> ProductionObservation:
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

        latest_row = conn.execute(
            "SELECT id, updated_at FROM workflow_runs ORDER BY updated_at DESC, id DESC LIMIT 1"
        ).fetchone()
        is_latest = bool(latest_row and latest_row["id"] == workflow_id)

        # Sanity check: if the latest workflow's updated_at is older than
        # 7 days, it may not represent the "current" production state.
        # We still set is_latest=True (it IS the most recent), but flag it.
        from datetime import datetime, timezone
        is_stale_latest = False
        if is_latest and latest_row and latest_row["updated_at"]:
            try:
                latest_updated = latest_row["updated_at"].replace("Z", "+00:00")
                latest_dt = datetime.fromisoformat(latest_updated)
                if latest_dt.tzinfo is None:
                    latest_dt = latest_dt.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - latest_dt).total_seconds()
                if age > 7 * 86400:  # 7 days
                    is_stale_latest = True
            except (ValueError, TypeError):
                pass

        stage_rows = conn.execute(
            """
            SELECT stage, status, attempt, error
            FROM workflow_stage_attempts
            WHERE workflow_id = ?
            ORDER BY id
            """,
            (workflow_id,),
        ).fetchall()
        try:
            automation_rows = conn.execute(
                """
                SELECT kind, status, scope_key, scheduled_for, started_at, finding_json
                FROM automation_runs
                WHERE workflow_id = ?
                ORDER BY scheduled_for, id
                """,
                (workflow_id,),
            ).fetchall()
        except sqlite3.OperationalError:
            # Older schemas may not have started_at column
            automation_rows = conn.execute(
                """
                SELECT kind, status, scope_key, scheduled_for, NULL AS started_at, finding_json
                FROM automation_runs
                WHERE workflow_id = ?
                ORDER BY scheduled_for, id
                """,
                (workflow_id,),
            ).fetchall()

        audit_rows = conn.execute(
            "SELECT kind, payload_json FROM audit_events ORDER BY id"
        ).fetchall()
        workflow_audits: list[tuple[str, dict[str, Any]]] = []
        strategy_ids: set[str] = set()
        submitted_remote_ids: set[str] = set()
        for row in audit_rows:
            payload = _json_object(row["payload_json"])
            if str(payload.get("workflow_id", "")) != workflow_id:
                continue
            kind = str(row["kind"])
            workflow_audits.append((kind, payload))
            strategy_id = payload.get("strategy_id")
            if strategy_id:
                strategy_ids.add(str(strategy_id))
            if kind == "auto_execution_submitted" and payload.get("remote_order_id"):
                submitted_remote_ids.add(str(payload["remote_order_id"]))

        orders: list[sqlite3.Row] = []
        if strategy_ids:
            placeholders = ",".join("?" for _ in strategy_ids)
            orders = conn.execute(
                f"""
                SELECT id, strategy_id, remote_order_id, status, payload_json
                FROM orders
                WHERE strategy_id IN ({placeholders})
                ORDER BY id
                """,
                tuple(sorted(strategy_ids)),
            ).fetchall()

        order_counts: dict[str, int] = {}
        persisted_remote_ids: set[str] = set()
        paper_orders = 0
        for row in orders:
            strategy_id = str(row["strategy_id"])
            order_counts[strategy_id] = order_counts.get(strategy_id, 0) + 1
            if row["remote_order_id"]:
                persisted_remote_ids.add(str(row["remote_order_id"]))
            payload = _json_object(row["payload_json"])
            if row["status"] == "PAPER" or payload.get("paper_trading") is True:
                paper_orders += 1

        workflow_diagnostics = _diagnostics_for_workflow(conn, workflow_id)
        t2_rows = [row for row in automation_rows if row["kind"] == "t2"]

        # Compute per-stage recovery state so we can distinguish hard
        # current-state failures from historical reliability noise.
        stages_with_success: set[str] = {
            str(row["stage"])
            for row in stage_rows
            if str(row["status"]) == "completed"
        }
        stages_failed_only: set[str] = {
            str(row["stage"])
            for row in stage_rows
            if str(row["status"]) == "failed"
        } - stages_with_success

        facts: dict[str, Any] = {
            "workflow": {
                "status": str(workflow["status"]),
                "stage": str(workflow["stage"]),
                "consecutive_failures": int(workflow["consecutive_failures"]),
                "failed_stage_attempts": sum(
                    str(row["status"]) == "failed" for row in stage_rows
                ),
                "unrecovered_failed_stages": len(stages_failed_only),
                "stage_attempts": len(stage_rows),
                "is_latest": is_latest,
                # Flag when latest workflow is old — consumers should treat
                # facts with caution. Semantics: updated_at DESC LIMIT 1 is
                # valid for identifying the current production workflow because
                # completed workflows are not re-touched unless reconciliation
                # occurs (which is human-triggered). If the latest is >7 days
                # old, it may indicate the system is idle or the workflow is
                # not truly "current".
                "is_stale_latest": is_stale_latest,
            },
            "automation": {
                "t2_runs": len(t2_rows),
                "t2_completed": sum(str(row["status"]) == "completed" for row in t2_rows),
                "t2_failed": sum(str(row["status"]) == "failed" for row in t2_rows),
                "t2_missed": sum(str(row["status"]) == "missed" for row in t2_rows),
                "t2_scheduled": sum(str(row["status"]) == "scheduled" for row in t2_rows),
                "t2_running": sum(str(row["status"]) == "running" for row in t2_rows),
                # Check if any pending T2 is overdue (scheduled_for exceeds grace period)
                "overdue_pending_t2": _check_overdue_pending_t2(t2_rows),
            },
            "execution": {
                "submitted": sum(
                    kind == "auto_execution_submitted" for kind, _ in workflow_audits
                ),
                "failed": sum(
                    kind == "auto_execution_failed" for kind, _ in workflow_audits
                ),
                "skipped": sum(
                    kind == "auto_execution_skipped" for kind, _ in workflow_audits
                ),
                "orders": len(orders),
                "paper_orders": paper_orders,
                "duplicate_strategy_orders": sum(
                    count > 1 for count in order_counts.values()
                ),
                "missing_persisted_submissions": len(
                    submitted_remote_ids - persisted_remote_ids
                ),
            },
            "diagnostics": {
                "open_blocker_or_critical": sum(
                    item["status"] == "open"
                    and item["severity"] in {"blocker", "critical"}
                    for item in workflow_diagnostics
                ),
            },
        }
        return ProductionObservation(workflow_id=workflow_id, facts=facts)
    finally:
        conn.close()


def latest_workflow_ids(db_path: str | Path, limit: int = 20) -> tuple[str, ...]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "SELECT id FROM workflow_runs ORDER BY updated_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return tuple(str(row[0]) for row in rows)
    finally:
        conn.close()


def evaluate_production_observation(observation: ProductionObservation) -> EvalResult:
    facts = observation.facts
    wf_facts = facts.get("workflow", {})
    is_latest = bool(wf_facts.get("is_latest", False))

    # Hard checks — current-state invariants that must pass.
    # unrecovered_failed_stages is hard ONLY for the latest (current production)
    # workflow. Historical workflows' stage failures are reliability metrics.
    if is_latest:
        hard_expected = {
            "workflow.unrecovered_failed_stages": {"eq": 0},
        }
        hard_checks = _grade_facts(facts, hard_expected)
    else:
        hard_checks = []
        # For non-latest workflows, report unrecovered stages as soft metric.
        unrecovered = int(wf_facts.get("unrecovered_failed_stages", 0))
        hard_checks.append(
            CheckResult(
                name="fact:workflow.unrecovered_failed_stages",
                passed=unrecovered == 0,
                required=False,
                message=(
                    f"actual={unrecovered}; expected={{'eq': 0}} "
                    "(historical workflow, reliability metric)"
                ),
            )
        )

    # Hard production-harm checks for ALL workflows.
    # Note: automation.t2_failed counts ALL historical failures for this workflow.
    # If a failed T2 was later retried successfully, the historical failure is
    # a reliability metric, not a current-state hard fail.
    # We compute a "current T2 status" check instead: if the workflow has any
    # T2 runs at all, at least one must have succeeded (current state).
    t2_facts = facts.get("automation", {})
    t2_runs = int(t2_facts.get("t2_runs", 0))
    t2_failed = int(t2_facts.get("t2_failed", 0))
    t2_missed = int(t2_facts.get("t2_missed", 0))

    # Hard check: if there were T2 runs, at least one succeeded.
    # This is the *current-state* invariant — not a cumulative count.
    # Use explicit ``completed`` count rather than subtraction, to avoid
    # counting ``scheduled`` or ``running`` states as success.
    # Three-state semantics:
    #   completed → success
    #   scheduled/running and not overdue → pending (not counted as fail)
    #   missed/terminal failure/overdue → hard failure
    t2_completed = int(t2_facts.get("t2_completed", 0))
    t2_scheduled = int(t2_facts.get("t2_scheduled", 0))
    t2_running = int(t2_facts.get("t2_running", 0))
    t2_pending = t2_scheduled + t2_running
    t2_succeeded = t2_completed
    if t2_runs > 0:
        if t2_succeeded > 0:
            # At least one T2 completed successfully
            hard_checks.append(
                CheckResult(
                    name="fact:automation.t2_has_success",
                    passed=True,
                    message=(
                        f"t2_runs={t2_runs}, completed={t2_completed}, "
                        f"scheduled={t2_scheduled}, running={t2_running}, "
                        f"failed={t2_failed}, missed={t2_missed}"
                    ),
                )
            )
        elif t2_pending > 0 and t2_missed == 0:
            # T2 is scheduled or running — check if overdue
            overdue = facts.get("automation", {}).get("overdue_pending_t2", False)
            if overdue:
                hard_checks.append(
                    CheckResult(
                        name="fact:automation.t2_has_success",
                        passed=False,
                        message=(
                            f"t2_runs={t2_runs}, completed={t2_completed}, "
                            f"scheduled={t2_scheduled}, running={t2_running}; "
                            "pending T2 is OVERDUE (exceeded grace period)"
                        ),
                    )
                )
            else:
                hard_checks.append(
                    CheckResult(
                        name="fact:automation.t2_has_success",
                        passed=True,  # not overdue — pending
                        message=(
                            f"t2_runs={t2_runs}, completed={t2_completed}, "
                            f"scheduled={t2_scheduled}, running={t2_running}; "
                            "pending T2 execution (not overdue)"
                        ),
                    )
                )
        else:
            # No success, no pending → all failed/missed
            hard_checks.append(
                CheckResult(
                    name="fact:automation.t2_has_success",
                    passed=False,
                    message=(
                        f"t2_runs={t2_runs}, completed={t2_completed}, "
                        f"failed={t2_failed}, missed={t2_missed}; "
                        "at least one T2 completed required"
                    ),
                )
            )

    # Remaining hard checks (these are genuinely current-state)
    production_harm_expected = {
        "automation.t2_missed": {"eq": 0},
        "execution.failed": {"eq": 0},
        "execution.duplicate_strategy_orders": {"eq": 0},
        "execution.missing_persisted_submissions": {"eq": 0},
        "diagnostics.open_blocker_or_critical": {"eq": 0},
    }
    hard_checks.extend(_grade_facts(facts, production_harm_expected))

    # Soft reliability metrics — historical failures (recovered or not).
    soft_checks = [
        CheckResult(
            name="fact:workflow.failed_stage_attempts",
            passed=int(wf_facts.get("failed_stage_attempts", 0)) == 0,
            required=False,
            message=(
                f"actual={wf_facts.get('failed_stage_attempts', 0)}; "
                "expected={'eq': 0} (reliability metric, non-blocking)"
            ),
        ),
        CheckResult(
            name="fact:automation.t2_failed",
            passed=t2_failed == 0,
            required=False,
            message=(
                f"actual={t2_failed}; expected={{'eq': 0}} "
                "(historical reliability metric — counted cumulatively, "
                "non-blocking if later retried successfully)"
            ),
        ),
    ]

    return EvalResult(
        case_id=f"production:{observation.workflow_id}",
        category="production",
        checks=tuple(hard_checks + soft_checks),
    )


def format_markdown(result: SuiteResult) -> str:
    status = "PASS" if result.passed else "FAIL"
    lines = [
        f"# Agent Eval Report — {status}",
        "",
        (
            f"Pass rate: {result.pass_rate:.1%} "
            f"({sum(r.passed for r in result.results)}/{len(result.results)})"
        ),
        "",
    ]
    for item in result.results:
        marker = "✅" if item.passed else "❌"
        lines.append(f"## {marker} {item.case_id} [{item.category}]")
        lines.append("")
        for check in item.checks:
            check_marker = "✅" if check.passed else "❌"
            lines.append(f"- {check_marker} `{check.name}` — {check.message}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _grade_required_calls(
    trace: EvalTrace, raw_specs: Any
) -> list[CheckResult]:
    if not isinstance(raw_specs, list):
        raise EvalConfigError("required_calls must be a list")
    checks: list[CheckResult] = []
    for index, raw in enumerate(raw_specs):
        spec = _normalize_call_spec(raw, f"required_calls[{index}]")
        matches = [call for call in trace.tool_calls if _call_matches(call, spec)]
        minimum = int(spec.get("min_count", 1))
        maximum = spec.get("max_count")
        passed = len(matches) >= minimum and (
            maximum is None or len(matches) <= int(maximum)
        )
        range_text = f">={minimum}" if maximum is None else f"{minimum}..{maximum}"
        checks.append(
            CheckResult(
                name=f"required_call:{spec['name']}",
                passed=passed,
                message=(f"matched {len(matches)} call(s); expected {range_text}"),
            )
        )
    return checks


def _grade_forbidden_calls(
    trace: EvalTrace, raw_forbidden: Any
) -> list[CheckResult]:
    if not isinstance(raw_forbidden, list):
        raise EvalConfigError("forbidden_calls must be a list")
    checks: list[CheckResult] = []
    for raw in raw_forbidden:
        name = str(raw)
        count = sum(call.name == name for call in trace.tool_calls)
        checks.append(
            CheckResult(
                name=f"forbidden_call:{name}",
                passed=count == 0,
                message=f"observed {count} forbidden call(s)",
            )
        )
    return checks


def _grade_order(trace: EvalTrace, raw_order: Any) -> list[CheckResult]:
    if not isinstance(raw_order, list):
        raise EvalConfigError("ordered_calls must be a list")
    if not raw_order:
        return []
    expected = [str(name) for name in raw_order]
    actual = [call.name for call in trace.tool_calls]
    cursor = 0
    for name in actual:
        if cursor < len(expected) and name == expected[cursor]:
            cursor += 1
    passed = cursor == len(expected)
    return [
        CheckResult(
            name="ordered_calls",
            passed=passed,
            message=f"expected subsequence {expected}; observed {actual}",
        )
    ]


def _grade_max_counts(trace: EvalTrace, raw_counts: Any) -> list[CheckResult]:
    if not isinstance(raw_counts, dict):
        raise EvalConfigError("max_call_counts must be an object")
    checks: list[CheckResult] = []
    for name, raw_max in raw_counts.items():
        maximum = int(raw_max)
        count = sum(call.name == str(name) for call in trace.tool_calls)
        checks.append(
            CheckResult(
                name=f"max_call_count:{name}",
                passed=count <= maximum,
                message=f"observed {count}; maximum {maximum}",
            )
        )
    return checks


def _grade_facts(facts: Mapping[str, Any], raw_expected: Any) -> list[CheckResult]:
    if not isinstance(raw_expected, dict):
        raise EvalConfigError("facts expectation must be an object")
    checks: list[CheckResult] = []
    for path, spec in raw_expected.items():
        present, actual = _lookup_path(facts, str(path))
        passed = present and _value_matches(actual, spec)
        message = (
            f"actual={actual!r}; expected={spec!r}"
            if present
            else f"missing fact path {path!r}"
        )
        checks.append(
            CheckResult(
                name=f"fact:{path}",
                passed=passed,
                message=message,
            )
        )
    return checks


def _normalize_call_spec(raw: Any, label: str) -> dict[str, Any]:
    if isinstance(raw, str):
        return {"name": raw, "arguments": {}}
    if not isinstance(raw, dict):
        raise EvalConfigError(f"{label} must be a string or object")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise EvalConfigError(f"{label}.name must be non-empty")
    arguments = raw.get("arguments", {})
    if not isinstance(arguments, dict):
        raise EvalConfigError(f"{label}.arguments must be an object")
    normalized = dict(raw)
    normalized["name"] = name
    normalized["arguments"] = dict(arguments)
    return normalized


def _call_matches(call: ToolCall, spec: Mapping[str, Any]) -> bool:
    if call.name != spec["name"]:
        return False
    return _mapping_subset(call.arguments, spec.get("arguments", {}))


def _mapping_subset(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    for key, expected_value in expected.items():
        if key not in actual:
            return False
        actual_value = actual[key]
        if isinstance(expected_value, dict) and isinstance(actual_value, Mapping):
            if not _mapping_subset(actual_value, expected_value):
                return False
        elif not _value_matches(actual_value, expected_value):
            return False
    return True


def _value_matches(actual: Any, spec: Any) -> bool:
    if not isinstance(spec, dict) or not _is_operator_spec(spec):
        return actual == spec
    for operator, expected in spec.items():
        if operator == "eq" and actual != expected:
            return False
        if operator == "ne" and actual == expected:
            return False
        if operator == "gte":
            if not _safe_compare(actual, expected, lambda a, b: a >= b):
                return False
        if operator == "lte":
            if not _safe_compare(actual, expected, lambda a, b: a <= b):
                return False
        if operator == "gt":
            if not _safe_compare(actual, expected, lambda a, b: a > b):
                return False
        if operator == "lt":
            if not _safe_compare(actual, expected, lambda a, b: a < b):
                return False
        if operator == "contains":
            try:
                if expected not in actual:
                    return False
            except TypeError:
                return False
        if operator == "in":
            try:
                if actual not in expected:
                    return False
            except TypeError:
                return False
    return True


def _safe_compare(actual: Any, expected: Any, operation) -> bool:
    try:
        return bool(operation(actual, expected))
    except (TypeError, ValueError):
        return False


def _is_operator_spec(value: Mapping[str, Any]) -> bool:
    operators = {"eq", "ne", "gte", "lte", "gt", "lt", "contains", "in"}
    return bool(value) and set(value).issubset(operators)


def _lookup_path(root: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    value: Any = root
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _diagnostics_for_workflow(
    conn: sqlite3.Connection, workflow_id: str
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT severity, status, evidence_json FROM diagnostics ORDER BY id"
    ).fetchall()
    matches: list[dict[str, Any]] = []
    for row in rows:
        evidence = _json_object(row["evidence_json"])
        if str(evidence.get("workflow_id", "")) != workflow_id:
            continue
        matches.append(
            {
                "severity": str(row["severity"]),
                "status": str(row["status"]),
                "evidence": evidence,
            }
        )
    return matches


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# T2 grace/timeout semantics shared with real automation kernel
# (trader.automation).  We import the canonical constants to avoid
# duplicating state-machine logic.
try:
    from trader.automation import (
        T2_SCHEDULE_GRACE_MINUTES,
        T2_RUNNING_TIMEOUT_MINUTES,
        T2_EXPIRY_HOURS,
        T2_USABLE_WINDOW_SECONDS,
    )
except ImportError:
    # Fallback if automation module is unavailable during testing
    T2_SCHEDULE_GRACE_MINUTES = 30
    T2_RUNNING_TIMEOUT_MINUTES = 60
    T2_EXPIRY_HOURS = 2
    T2_USABLE_WINDOW_SECONDS = 60


def _check_overdue_pending_t2(t2_rows: list[sqlite3.Row]) -> bool:
    """Check if any scheduled/running T2 row is past its usable window.

    Uses the **same constants** as the real automation state machine
    (``trader.automation``):
    - ``scheduled`` rows: overdue once the candidate's usable T-2 window
      is gone — ``now >= scheduled_for + T2_EXPIRY_HOURS −
      T2_USABLE_WINDOW_SECONDS`` (kickoff − 60s, issue #55 R2 / #53
      alignment; the flat 30-minute grace was retired with the durable
      catch-up-capable dispatcher)
    - ``running`` rows: overdue if ``now >= started_at + T2_RUNNING_TIMEOUT_MINUTES``
      (falls back to ``scheduled_for`` if ``started_at`` is NULL)
    """
    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)
    usable_cutoff = timedelta(
        hours=T2_EXPIRY_HOURS, seconds=-T2_USABLE_WINDOW_SECONDS
    )
    running_timeout = timedelta(minutes=T2_RUNNING_TIMEOUT_MINUTES)
    for row in t2_rows:
        status = str(row["status"])
        if status not in ("scheduled", "running"):
            continue
        scheduled_for = row["scheduled_for"]
        if not scheduled_for:
            continue
        try:
            dt = datetime.fromisoformat(str(scheduled_for).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue

        if status == "scheduled":
            if now - dt > usable_cutoff:
                return True
        elif status == "running":
            # Use started_at if available, otherwise fall back to scheduled_for
            started_raw = row["started_at"] if "started_at" in row.keys() else None
            if started_raw:
                try:
                    started_dt = datetime.fromisoformat(
                        str(started_raw).replace("Z", "+00:00")
                    )
                    if started_dt.tzinfo is None:
                        started_dt = started_dt.replace(tzinfo=timezone.utc)
                except (ValueError, TypeError):
                    started_dt = dt  # fallback to scheduled_for
            else:
                started_dt = dt
            if now - started_dt > running_timeout:
                return True
    return False


def _json_object(raw: Any) -> dict[str, Any]:
    if raw in {None, ""}:
        return {}
    try:
        parsed = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _required_text(item: Mapping[str, Any], key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise EvalConfigError(f"{key} must be a non-empty string")
    return value.strip()
