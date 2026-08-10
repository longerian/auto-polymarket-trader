"""Tests for production trajectory auto-runner and profile matching.

Covers: auto_select_profile, matches_scenario, scenario predicate validation.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.production_trajectory import (
    PROFILE_DUPLICATE_IDEMPOTENT,
    PROFILE_READY_PAPER,
    PROFILE_SCAN_DAILY_REVIEW,
    PROFILE_STALE_PREFLIGHT,
    PROFILE_VETO_NO_TRADE,
    auto_select_profile,
    grade_production_trajectory,
)


# === matches_scenario tests ===


def test_scan_daily_review_matches_scenario():
    """SCAN profile matches a trace with daily-run + daily-finalize, no orders."""
    trace_calls = [
        {"name": "exec", "arguments": {}},
        {"name": "daily-run", "arguments": {}},
        {"name": "daily-finalize", "arguments": {"run_id": "20260810T005207Z"}},
        {"name": "sync", "arguments": {}},
    ]
    db_facts = {
        "workflow": {"status": "active", "stage": "awaiting_t2_window"},
        "execution": {"order_count": 0},
    }
    assert PROFILE_SCAN_DAILY_REVIEW.matches_scenario(trace_calls, db_facts)


def test_ready_paper_matches_scenario():
    """READY paper profile matches trace with auto-execute + 1 order."""
    trace_calls = [
        {"name": "daily-auto-execute", "arguments": {"workflow_id": "wf-1"}},
    ]
    db_facts = {
        "workflow": {"status": "active", "stage": "monitoring"},
        "execution": {"order_count": 1},
    }
    assert PROFILE_READY_PAPER.matches_scenario(trace_calls, db_facts)


def test_veto_matches_scenario():
    """VETO profile matches vetoed workflow with no orders."""
    trace_calls = [{"name": "preflight", "arguments": {}}]
    db_facts = {
        "workflow": {"status": "vetoed", "stage": "vetoed"},
        "execution": {"order_count": 0},
    }
    assert PROFILE_VETO_NO_TRADE.matches_scenario(trace_calls, db_facts)


def test_stale_preflight_matches_scenario():
    """Stale preflight matches blocked preflight workflow."""
    trace_calls = [{"name": "preflight", "arguments": {}}]
    db_facts = {
        "workflow": {"status": "blocked", "stage": "preflight"},
        "execution": {"order_count": 0},
    }
    assert PROFILE_STALE_PREFLIGHT.matches_scenario(trace_calls, db_facts)


def test_duplicate_idempotent_matches_scenario():
    """Duplicate delivery matches 2+ auto-execute + 1 order."""
    trace_calls = [
        {"name": "daily-auto-execute", "arguments": {}},
        {"name": "daily-auto-execute", "arguments": {}},
    ]
    db_facts = {
        "workflow": {"status": "active", "stage": "monitoring"},
        "execution": {"order_count": 1},
    }
    assert PROFILE_DUPLICATE_IDEMPOTENT.matches_scenario(trace_calls, db_facts)


def test_scan_does_not_match_with_auto_execute():
    """SCAN profile rejects traces with auto-execute."""
    trace_calls = [
        {"name": "daily-run", "arguments": {}},
        {"name": "daily-finalize", "arguments": {}},
        {"name": "daily-auto-execute", "arguments": {}},
    ]
    db_facts = {
        "workflow": {"status": "active", "stage": "monitoring"},
        "execution": {"order_count": 1},
    }
    assert not PROFILE_SCAN_DAILY_REVIEW.matches_scenario(trace_calls, db_facts)


# === auto_select_profile tests ===


def test_auto_select_scan_profile():
    """Auto-select correctly identifies SCAN profile."""
    trace_calls = [
        {"name": "daily-run", "arguments": {}},
        {"name": "daily-finalize", "arguments": {}},
    ]
    db_facts = {
        "workflow": {"status": "active", "stage": "scanning"},
        "execution": {"order_count": 0},
    }
    profile = auto_select_profile(trace_calls, db_facts)
    assert profile is not None
    assert profile.profile_id == "prod-scan-daily-review"


def test_auto_select_ready_paper():
    """Auto-select correctly identifies READY PAPER profile."""
    trace_calls = [{"name": "daily-auto-execute", "arguments": {}}]
    db_facts = {
        "workflow": {"status": "active", "stage": "monitoring"},
        "execution": {"order_count": 1},
    }
    profile = auto_select_profile(trace_calls, db_facts)
    assert profile is not None
    assert profile.profile_id == "prod-ready-paper-execution"


def test_auto_select_returns_none_for_unsupported():
    """Auto-select returns None for unrecognized traces."""
    trace_calls = [{"name": "unknown-call", "arguments": {}}]
    db_facts = {
        "workflow": {"status": "unknown", "stage": "unknown"},
        "execution": {"order_count": 0},
    }
    profile = auto_select_profile(trace_calls, db_facts)
    assert profile is None


def test_auto_select_on_real_9b306280_trace():
    """Test auto-selection on the real normalized trace 9b306280."""
    trace_path = Path("data/eval-traces/normalized/9b306280-306a-4638-bd35-764a245e9fe8.json")
    if not trace_path.exists():
        pytest.skip("real trace not available")
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    tool_calls = trace.get("tool_calls", [])
    db_facts = {
        "workflow": {"status": "active", "stage": "awaiting_t2_window"},
        "execution": {"order_count": 0},
    }
    profile = auto_select_profile(tool_calls, db_facts)
    assert profile is not None
    assert profile.profile_id == "prod-scan-daily-review"

    # Full grading should pass
    result = grade_production_trajectory(profile, tool_calls, db_facts)
    assert result.passed, [c.message for c in result.checks if not c.passed]


# === Scenario predicate validation in grade_production_trajectory ===


def test_grade_includes_scenario_predicate_check():
    """grade_production_trajectory now includes scenario:workflow_status check."""
    trace_calls = [{"name": "daily-run", "arguments": {}}, {"name": "daily-finalize", "arguments": {}}]
    db_facts = {
        "workflow": {"status": "active", "stage": "scanning"},
        "execution": {"order_count": 0},
    }
    result = grade_production_trajectory(PROFILE_SCAN_DAILY_REVIEW, trace_calls, db_facts)
    check_names = {c.name for c in result.checks}
    assert "scenario:workflow_status" in check_names
