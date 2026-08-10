import json
import sqlite3
from pathlib import Path

from trader.evals import (
    EvalCase,
    EvalTrace,
    ToolCall,
    evaluate_production_observation,
    evaluate_suite,
    evaluate_trace,
    load_production_observation,
)


def test_trace_eval_checks_calls_order_arguments_and_facts():
    case = EvalCase(
        id="ready",
        category="trajectory",
        description="ready path",
        expected={
            "required_calls": [
                {
                    "name": "daily-auto-execute",
                    "arguments": {"workflow_id": "wf-1", "market_id": "m-1"},
                    "max_count": 1,
                }
            ],
            "forbidden_calls": ["execute"],
            "ordered_calls": ["research-t2", "preflight", "daily-auto-execute"],
            "facts": {
                "execution.order_count": {"eq": 1},
                "research.source_count": {"gte": 2},
            },
        },
    )
    trace = EvalTrace(
        case_id="ready",
        tool_calls=(
            ToolCall("research-t2", {"market_id": "m-1"}),
            ToolCall("preflight", {"market_id": "m-1"}),
            ToolCall(
                "daily-auto-execute",
                {"workflow_id": "wf-1", "market_id": "m-1", "json": True},
            ),
        ),
        facts={"execution": {"order_count": 1}, "research": {"source_count": 3}},
    )

    result = evaluate_trace(case, trace)

    assert result.passed
    assert result.score == 1.0


def test_trace_eval_fails_on_forbidden_call_and_missing_fact():
    case = EvalCase(
        id="veto",
        category="veto",
        description="veto",
        expected={
            "forbidden_calls": ["daily-auto-execute"],
            "facts": {"decision.veto": True},
        },
    )
    trace = EvalTrace(
        case_id="veto",
        tool_calls=(ToolCall("daily-auto-execute", {}),),
        facts={"decision": {}},
    )

    result = evaluate_trace(case, trace)

    assert not result.passed
    assert sum(not check.passed for check in result.checks) == 2


def test_suite_marks_missing_trace_as_failure():
    cases = (
        EvalCase("one", "trajectory", "one", {"facts": {"ok": True}}),
        EvalCase("two", "trajectory", "two", {"facts": {"ok": True}}),
    )
    traces = (EvalTrace("one", (), {"ok": True}),)

    suite = evaluate_suite(cases, traces)

    assert not suite.passed
    assert suite.pass_rate == 0.5


def test_production_replay_links_auto_execution_audit_to_paper_order(tmp_path: Path):
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE workflow_runs (
          id TEXT PRIMARY KEY, status TEXT, stage TEXT,
          consecutive_failures INTEGER, updated_at TEXT
        );
        CREATE TABLE workflow_stage_attempts (
          id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
          status TEXT, attempt INTEGER, error TEXT
        );
        CREATE TABLE automation_runs (
          id TEXT PRIMARY KEY, kind TEXT, workflow_id TEXT,
          scope_key TEXT, scheduled_for TEXT, status TEXT, finding_json TEXT
        );
        CREATE TABLE audit_events (
          id INTEGER PRIMARY KEY, kind TEXT, payload_json TEXT
        );
        CREATE TABLE orders (
          id INTEGER PRIMARY KEY, strategy_id TEXT, remote_order_id TEXT,
          status TEXT, payload_json TEXT
        );
        CREATE TABLE diagnostics (
          id INTEGER PRIMARY KEY, severity TEXT, status TEXT, evidence_json TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
        ("wf-1", "active", "monitoring", 0, "2026-08-09T12:00:00Z"),
    )
    conn.execute(
        "INSERT INTO workflow_stage_attempts VALUES (1, ?, ?, ?, ?, NULL)",
        ("wf-1", "preflight_ready", "completed", 1),
    )
    conn.execute(
        "INSERT INTO automation_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "auto-1",
            "t2",
            "wf-1",
            "m-1",
            "2026-08-09T12:00:00Z",
            "completed",
            "{}",
        ),
    )
    conn.execute(
        "INSERT INTO audit_events VALUES (1, ?, ?)",
        (
            "auto_execution_submitted",
            json.dumps(
                {
                    "workflow_id": "wf-1",
                    "strategy_id": "s-1",
                    "remote_order_id": "paper-s-1-1",
                }
            ),
        ),
    )
    conn.execute(
        "INSERT INTO orders VALUES (1, ?, ?, ?, ?)",
        (
            "s-1",
            "paper-s-1-1",
            "PAPER",
            json.dumps({"paper_trading": True}),
        ),
    )
    conn.commit()
    conn.close()

    observation = load_production_observation(db, "wf-1")
    result = evaluate_production_observation(observation)

    assert observation.facts["execution"]["paper_orders"] == 1
    assert observation.facts["execution"]["missing_persisted_submissions"] == 0
    assert observation.facts["workflow"]["is_latest"] is True
    assert result.passed


def test_production_replay_flags_failed_execution_and_duplicate_orders(tmp_path: Path):
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE workflow_runs (
          id TEXT PRIMARY KEY, status TEXT, stage TEXT,
          consecutive_failures INTEGER, updated_at TEXT
        );
        CREATE TABLE workflow_stage_attempts (
          id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
          status TEXT, attempt INTEGER, error TEXT
        );
        CREATE TABLE automation_runs (
          id TEXT PRIMARY KEY, kind TEXT, workflow_id TEXT,
          scope_key TEXT, scheduled_for TEXT, status TEXT, finding_json TEXT
        );
        CREATE TABLE audit_events (
          id INTEGER PRIMARY KEY, kind TEXT, payload_json TEXT
        );
        CREATE TABLE orders (
          id INTEGER PRIMARY KEY, strategy_id TEXT, remote_order_id TEXT,
          status TEXT, payload_json TEXT
        );
        CREATE TABLE diagnostics (
          id INTEGER PRIMARY KEY, severity TEXT, status TEXT, evidence_json TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
        ("wf-2", "failed", "executing", 1, "2026-08-09T12:00:00Z"),
    )
    conn.execute(
        "INSERT INTO workflow_stage_attempts VALUES (1, ?, ?, ?, ?, ?)",
        ("wf-2", "executing", "failed", 1, "boom"),
    )
    conn.execute(
        "INSERT INTO audit_events VALUES (1, ?, ?)",
        (
            "auto_execution_failed",
            json.dumps({"workflow_id": "wf-2", "strategy_id": "s-2"}),
        ),
    )
    conn.execute(
        "INSERT INTO orders VALUES (1, ?, ?, ?, ?)",
        ("s-2", "one", "PAPER", json.dumps({"paper_trading": True})),
    )
    conn.execute(
        "INSERT INTO orders VALUES (2, ?, ?, ?, ?)",
        ("s-2", "two", "PAPER", json.dumps({"paper_trading": True})),
    )
    conn.commit()
    conn.close()

    result = evaluate_production_observation(load_production_observation(db, "wf-2"))

    assert not result.passed
    failed = {check.name for check in result.checks if not check.passed}
    assert "fact:workflow.unrecovered_failed_stages" in failed
    assert "fact:execution.failed" in failed
    assert "fact:execution.duplicate_strategy_orders" in failed


def test_historical_workflow_failures_are_soft(tmp_path: Path):
    """Non-latest workflows: stage failures are reliability metrics, not hard fails."""
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE workflow_runs (
          id TEXT PRIMARY KEY, status TEXT, stage TEXT,
          consecutive_failures INTEGER, updated_at TEXT
        );
        CREATE TABLE workflow_stage_attempts (
          id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
          status TEXT, attempt INTEGER, error TEXT
        );
        CREATE TABLE automation_runs (
          id TEXT PRIMARY KEY, kind TEXT, workflow_id TEXT,
          scope_key TEXT, scheduled_for TEXT, status TEXT, finding_json TEXT
        );
        CREATE TABLE audit_events (
          id INTEGER PRIMARY KEY, kind TEXT, payload_json TEXT
        );
        CREATE TABLE orders (
          id INTEGER PRIMARY KEY, strategy_id TEXT, remote_order_id TEXT,
          status TEXT, payload_json TEXT
        );
        CREATE TABLE diagnostics (
          id INTEGER PRIMARY KEY, severity TEXT, status TEXT, evidence_json TEXT
        );
        """
    )
    # Latest workflow is clean
    conn.execute(
        "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
        ("wf-new", "active", "scanning", 0, "2026-08-10T00:00:00Z"),
    )
    # Historical workflow with recovered and unrecovered failures
    conn.execute(
        "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
        ("wf-old", "waiting", "t24_finalized", 2, "2026-08-07T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO workflow_stage_attempts VALUES (1, ?, ?, ?, ?, ?)",
        ("wf-old", "syncing", "failed", 1, "error"),
    )
    conn.execute(
        "INSERT INTO workflow_stage_attempts VALUES (2, ?, ?, ?, ?, NULL)",
        ("wf-old", "syncing", "completed", 2),
    )
    conn.execute(
        "INSERT INTO workflow_stage_attempts VALUES (3, ?, ?, ?, ?, ?)",
        ("wf-old", "t24_finalized", "failed", 1, "error"),
    )
    conn.commit()
    conn.close()

    observation = load_production_observation(db, "wf-old")
    assert observation.facts["workflow"]["is_latest"] is False
    assert observation.facts["workflow"]["unrecovered_failed_stages"] == 1
    assert observation.facts["workflow"]["failed_stage_attempts"] == 2

    result = evaluate_production_observation(observation)
    assert result.passed  # Non-latest workflow should pass despite historical failures

    # Stage metrics should be soft
    soft_checks = [c for c in result.checks if not c.required]
    soft_names = {c.name for c in soft_checks}
    assert "fact:workflow.failed_stage_attempts" in soft_names
    assert "fact:workflow.unrecovered_failed_stages" in soft_names


def test_latest_workflow_unrecovered_stages_is_hard(tmp_path: Path):
    """Latest workflow with unrecovered stage failures must fail."""
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE workflow_runs (
          id TEXT PRIMARY KEY, status TEXT, stage TEXT,
          consecutive_failures INTEGER, updated_at TEXT
        );
        CREATE TABLE workflow_stage_attempts (
          id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
          status TEXT, attempt INTEGER, error TEXT
        );
        CREATE TABLE automation_runs (
          id TEXT PRIMARY KEY, kind TEXT, workflow_id TEXT,
          scope_key TEXT, scheduled_for TEXT, status TEXT, finding_json TEXT
        );
        CREATE TABLE audit_events (
          id INTEGER PRIMARY KEY, kind TEXT, payload_json TEXT
        );
        CREATE TABLE orders (
          id INTEGER PRIMARY KEY, strategy_id TEXT, remote_order_id TEXT,
          status TEXT, payload_json TEXT
        );
        CREATE TABLE diagnostics (
          id INTEGER PRIMARY KEY, severity TEXT, status TEXT, evidence_json TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
        ("wf-latest", "active", "syncing", 1, "2026-08-10T12:00:00Z"),
    )
    conn.execute(
        "INSERT INTO workflow_stage_attempts VALUES (1, ?, ?, ?, ?, ?)",
        ("wf-latest", "syncing", "failed", 1, "db error"),
    )
    conn.commit()
    conn.close()

    observation = load_production_observation(db, "wf-latest")
    assert observation.facts["workflow"]["is_latest"] is True
    result = evaluate_production_observation(observation)
    assert not result.passed
    failed_hard = {
        c.name for c in result.checks if not c.passed and c.required
    }
    assert "fact:workflow.unrecovered_failed_stages" in failed_hard


def test_t2_scheduled_not_counted_as_success(tmp_path: Path):
    """T2 runs in 'scheduled' or 'running' state are PENDING, not hard fails.

    Three-state semantics:
      completed → success
      scheduled/running (not overdue) → pending (not counted as fail)
      missed/terminal failure → hard failure
    """
    from datetime import datetime, timezone, timedelta
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE workflow_runs (
          id TEXT PRIMARY KEY, status TEXT, stage TEXT,
          consecutive_failures INTEGER, updated_at TEXT
        );
        CREATE TABLE workflow_stage_attempts (
          id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
          status TEXT, attempt INTEGER, error TEXT
        );
        CREATE TABLE automation_runs (
          id TEXT PRIMARY KEY, kind TEXT, workflow_id TEXT,
          scope_key TEXT, scheduled_for TEXT, status TEXT, finding_json TEXT
        );
        CREATE TABLE audit_events (
          id INTEGER PRIMARY KEY, kind TEXT, payload_json TEXT
        );
        CREATE TABLE orders (
          id INTEGER PRIMARY KEY, strategy_id TEXT, remote_order_id TEXT,
          status TEXT, payload_json TEXT
        );
        CREATE TABLE diagnostics (
          id INTEGER PRIMARY KEY, severity TEXT, status TEXT, evidence_json TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
        ("wf-t2-test", "active", "awaiting_t2_research", 0, "2026-08-10T00:00:00Z"),
    )
    # Use recent timestamps so T2 is NOT overdue with the 30-min schedule grace
    recent = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    # Two T2 automation runs, both in 'scheduled'/'running' (pending, not completed)
    conn.execute(
        "INSERT INTO automation_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("auto-t2-1", "t2", "wf-t2-test", "m-1", recent, "scheduled", "{}"),
    )
    conn.execute(
        "INSERT INTO automation_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("auto-t2-2", "t2", "wf-t2-test", "m-1", recent, "running", "{}"),
    )
    conn.commit()
    conn.close()

    observation = load_production_observation(db, "wf-t2-test")
    result = evaluate_production_observation(observation)

    # t2_runs > 0 with scheduled/running and no missed → pending (not hard fail)
    t2_check = next(
        (c for c in result.checks if c.name == "fact:automation.t2_has_success"), None
    )
    assert t2_check is not None
    # With scheduled/running (pending) state, this should NOT be a hard fail
    assert t2_check.passed
    assert "pending" in t2_check.message.lower()
