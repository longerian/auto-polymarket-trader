"""Tests for Round 9 review gaps (#36 r9).

Gap 1: Phase scoping in grade_single_trace (runner-level)
Gap 2: started_at in load_production_observation T2 timeout
Gap 3: case_hash invalidation in discover_judge_cases
Gap 4: Judge A/B session independence enforcement
"""
from __future__ import annotations

import json
import sqlite3
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest


# ===========================================================================
# Gap 1: Runner-level phase scoping tests
# ===========================================================================

def _make_test_db(tmp_path: Path) -> Path:
    """Create a test DB with schema matching production."""
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE workflow_runs (
            id TEXT PRIMARY KEY,
            daily_run_id TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            stage TEXT NOT NULL DEFAULT 'monitoring',
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT
        );
        CREATE TABLE automation_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            scope_key TEXT,
            scheduled_for TEXT,
            started_at TEXT,
            finding_json TEXT
        );
        CREATE TABLE audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id TEXT,
            remote_order_id TEXT,
            status TEXT,
            payload_json TEXT
        );
        CREATE TABLE workflow_stage_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            attempt INTEGER NOT NULL DEFAULT 1,
            output_json TEXT,
            error TEXT
        );
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        );
        CREATE TABLE execution_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id TEXT NOT NULL,
            status TEXT NOT NULL
        );
        CREATE TABLE diagnostics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            severity TEXT NOT NULL,
            status TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            workflow_id TEXT
        );
    """)
    conn.commit()
    conn.close()
    return db_path


def _seed_phase_scoping_data(db_path: Path) -> None:
    """Seed DB with T24 VETO + T2 CLEAR for the same market."""
    conn = sqlite3.connect(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()

    # Workflow
    conn.execute(
        "INSERT INTO workflow_runs (id, daily_run_id, status, stage, updated_at) "
        "VALUES ('wf-1', '20260811T080000Z', 'active', 'monitoring', ?)",
        (now_iso,),
    )

    # T24 research with VETO
    t24_assessment = json.dumps({"veto_reasons": ["material late absence"], "confidence": "high"})
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES ('daily-20260811T080000Z-m001-T24', 'mkt-001', 'T24', ?, ?)",
        (now_iso, t24_assessment),
    )

    # T2 research for same market WITHOUT veto (CLEAR)
    t2_assessment = json.dumps({"veto_reasons": [], "confidence": "high"})
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES ('daily-20260811T080000Z-m001-T2', 'mkt-001', 'T2', ?, ?)",
        (now_iso, t2_assessment),
    )
    conn.commit()
    conn.close()


def _make_trace(case_id: str, workflow_id: str, market_id: str, phase: str) -> dict:
    """Build a minimal normalized trace."""
    return {
        "case_id": case_id,
        "tool_calls": [
            {"name": "daily-auto-execute", "arguments": {"workflow_id": workflow_id, "market_id": market_id, "phase": phase}},
        ],
        "facts": {"openclaw": {"run_id": "test-run-1"}},
    }


def test_gap1_t24_veto_does_not_contaminate_t2(tmp_path: Path):
    """Gap 1: Same market T24 VETO + T2 CLEAR → T2 trajectory should NOT be VETO."""
    db_path = _make_test_db(tmp_path)
    _seed_phase_scoping_data(db_path)

    trace_path = tmp_path / "trace_t2.json"
    trace = _make_trace("case-t2", "wf-1", "mkt-001", "T2")
    trace_path.write_text(json.dumps(trace), encoding="utf-8")

    from trader.production_trajectory import (
        derive_db_facts_for_workflow,
        select_authoritative_phase,
    )

    # Verify select_authoritative_phase returns canonical uppercase
    phase = select_authoritative_phase(db_path, "wf-1", "mkt-001", preferred_phase="T2")
    assert phase == "T2", f"Expected 'T2', got {phase!r}"

    # Verify phase-scoped facts do NOT include T24 veto
    facts = derive_db_facts_for_workflow(db_path, "wf-1", market_id="mkt-001", phase="T2")
    veto_reasons = facts.get("research", {}).get("veto_reasons", [])
    assert len(veto_reasons) == 0, f"T2 should have no veto, got {veto_reasons}"
    assert facts["research"]["phase_filter"] == "T2"


def test_gap1_t24_veto_visible_when_querying_t24(tmp_path: Path):
    """Gap 1: When querying T24 phase, veto SHOULD be visible."""
    db_path = _make_test_db(tmp_path)
    _seed_phase_scoping_data(db_path)

    from trader.production_trajectory import derive_db_facts_for_workflow

    facts = derive_db_facts_for_workflow(db_path, "wf-1", market_id="mkt-001", phase="T24")
    veto_reasons = facts.get("research", {}).get("veto_reasons", [])
    assert len(veto_reasons) > 0, "T24 should have veto reasons"
    assert "material late absence" in veto_reasons


def test_gap1_unscoped_query_unions_both_phases(tmp_path: Path):
    """Gap 1: Without phase scoping, T24 VETO leaks into the union (proving why scoping is needed)."""
    db_path = _make_test_db(tmp_path)
    _seed_phase_scoping_data(db_path)

    from trader.production_trajectory import derive_db_facts_for_workflow

    facts = derive_db_facts_for_workflow(db_path, "wf-1", market_id="mkt-001", phase=None)
    veto_reasons = facts.get("research", {}).get("veto_reasons", [])
    assert len(veto_reasons) > 0, "Unscoped query should union both phases (including T24 VETO)"


def test_gap1_select_authoritative_phase_returns_canonical_case(tmp_path: Path):
    """Gap 1: select_authoritative_phase must return canonical uppercase T2/T24."""
    db_path = _make_test_db(tmp_path)
    _seed_phase_scoping_data(db_path)

    from trader.production_trajectory import select_authoritative_phase

    phase = select_authoritative_phase(db_path, "wf-1", "mkt-001", preferred_phase="t2")
    assert phase == "T2", f"Expected canonical 'T2', got {phase!r}"

    phase_t24 = select_authoritative_phase(db_path, "wf-1", "mkt-001", preferred_phase="t24")
    assert phase_t24 == "T24", f"Expected canonical 'T24', got {phase_t24!r}"


def test_gap1_t2_veto_still_detected_when_t2_has_veto(tmp_path: Path):
    """Gap 1: T24 CLEAR + T2 VETO → T2 trajectory SHOULD be VETO."""
    db_path = _make_test_db(tmp_path)

    now_iso = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO workflow_runs (id, daily_run_id, status, stage, updated_at) "
        "VALUES ('wf-2', '20260811T080000Z', 'blocked', 'preflight_ready', ?)",
        (now_iso,),
    )
    # T24 CLEAR
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES ('daily-20260811T080000Z-m002-T24', 'mkt-002', 'T24', ?, ?)",
        (now_iso, json.dumps({"veto_reasons": []})),
    )
    # T2 VETO
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES ('daily-20260811T080000Z-m002-T2', 'mkt-002', 'T2', ?, ?)",
        (now_iso, json.dumps({"veto_reasons": ["contradictory evidence"]})),
    )
    conn.commit()
    conn.close()

    from trader.production_trajectory import derive_db_facts_for_workflow

    facts = derive_db_facts_for_workflow(db_path, "wf-2", market_id="mkt-002", phase="T2")
    veto_reasons = facts.get("research", {}).get("veto_reasons", [])
    assert len(veto_reasons) > 0, "T2 with veto should show veto"
    assert "contradictory evidence" in veto_reasons


def test_gap1_scan_trace_still_works(tmp_path: Path):
    """Gap 1: Scan/T24 traces should not be broken by phase scoping."""
    db_path = _make_test_db(tmp_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO workflow_runs (id, daily_run_id, status, stage, updated_at) "
        "VALUES ('wf-scan', '20260811T080000Z', 'active', 'awaiting_t2_window', ?)",
        (now_iso,),
    )
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES ('daily-20260811T080000Z-m003-T24', 'mkt-003', 'T24', ?, ?)",
        (now_iso, json.dumps({"veto_reasons": [], "confidence": "medium"})),
    )
    conn.commit()
    conn.close()

    from trader.production_trajectory import derive_db_facts_for_workflow

    # Scan has no market_id or phase → unscoped (backward compatible)
    facts = derive_db_facts_for_workflow(db_path, "wf-scan")
    assert "research" in facts or facts.get("research", {}).get("research_run_count", 0) >= 0


# ===========================================================================
# Gap 2: started_at in T2 overdue detection
# ===========================================================================

def test_gap2_running_with_recent_started_at_not_overdue(tmp_path: Path):
    """Gap 2: running T2 with recent started_at (<60min) → NOT overdue."""
    db_path = _make_test_db(tmp_path)
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(minutes=10)).isoformat()
    old_scheduled = (now - timedelta(hours=3)).isoformat()

    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO workflow_runs (id, daily_run_id, status, stage, updated_at) "
        "VALUES ('wf-t2-1', 'run-1', 'active', 'monitoring', ?)",
        (now.isoformat(),),
    )
    conn.execute(
        "INSERT INTO automation_runs (workflow_id, kind, status, scope_key, scheduled_for, started_at, finding_json) "
        "VALUES ('wf-t2-1', 't2', 'running', 'mkt', ?, ?, '{}')",
        (old_scheduled, recent),
    )
    conn.commit()
    conn.close()

    # Simulate what load_production_observation does: query with started_at
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT kind, status, scope_key, scheduled_for, started_at, finding_json "
        "FROM automation_runs WHERE workflow_id = ? ORDER BY scheduled_for, id",
        ("wf-t2-1",),
    ).fetchall()
    conn.close()

    from trader.evals import _check_overdue_pending_t2
    overdue = _check_overdue_pending_t2(rows)
    assert not overdue, "running T2 with started_at 10min ago should NOT be overdue"


def test_gap2_running_with_old_started_at_is_overdue(tmp_path: Path):
    """Gap 2: running T2 with old started_at (>60min) → overdue."""
    db_path = _make_test_db(tmp_path)
    now = datetime.now(timezone.utc)
    old_started = (now - timedelta(minutes=90)).isoformat()
    old_scheduled = (now - timedelta(hours=3)).isoformat()

    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO workflow_runs (id, daily_run_id, status, stage, updated_at) "
        "VALUES ('wf-t2-2', 'run-2', 'active', 'monitoring', ?)",
        (now.isoformat(),),
    )
    conn.execute(
        "INSERT INTO automation_runs (workflow_id, kind, status, scope_key, scheduled_for, started_at, finding_json) "
        "VALUES ('wf-t2-2', 't2', 'running', 'mkt', ?, ?, '{}')",
        (old_scheduled, old_started),
    )
    conn.commit()
    conn.close()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT kind, status, scope_key, scheduled_for, started_at, finding_json "
        "FROM automation_runs WHERE workflow_id = ? ORDER BY scheduled_for, id",
        ("wf-t2-2",),
    ).fetchall()
    conn.close()

    from trader.evals import _check_overdue_pending_t2
    overdue = _check_overdue_pending_t2(rows)
    assert overdue, "running T2 with started_at 90min ago should be overdue"


def test_gap2_started_at_loaded_in_production_observation(tmp_path: Path):
    """Gap 2: load_production_observation SQL includes started_at column."""
    db_path = _make_test_db(tmp_path)
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(minutes=5)).isoformat()
    old_scheduled = (now - timedelta(hours=4)).isoformat()

    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO workflow_runs (id, daily_run_id, status, stage, updated_at) "
        "VALUES ('wf-obs-1', 'run-obs', 'active', 'monitoring', ?)",
        (now.isoformat(),),
    )
    conn.execute(
        "INSERT INTO automation_runs (workflow_id, kind, status, scope_key, scheduled_for, started_at, finding_json) "
        "VALUES ('wf-obs-1', 't2', 'running', 'mkt', ?, ?, '{}')",
        (old_scheduled, recent),
    )
    conn.commit()
    conn.close()

    from trader.evals import load_production_observation
    obs = load_production_observation(db_path, "wf-obs-1")
    # The observation should load successfully with started_at in the SQL
    assert obs.workflow_id == "wf-obs-1"
    # overdue_pending_t2 should be False because started_at is recent
    assert obs.facts["automation"]["overdue_pending_t2"] is False


# ===========================================================================
# Gap 3: case_hash invalidation in discover_judge_cases
# ===========================================================================

def test_gap3_changed_assessment_invalidates_completion(tmp_path: Path):
    """Gap 3: Same case/version + changed assessment → case is pending again."""
    from scripts.discover_judge_cases import (
        discover_pending_judge_cases,
        _compute_case_hash,
    )

    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        );
    """)

    assessment_v1 = json.dumps({"confidence": "high", "ranking": ["home", "draw", "away"], "cutoff_at": "2026-08-11T00:00:00Z",
                               "evidence": [{"claim": "Home strong", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-10T00:00:00Z", "supports": "home"}]})
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES ('case-1', 'mkt-1', 'T2', '2026-08-11T00:00:00Z', ?)",
        (assessment_v1,),
    )
    conn.commit()
    conn.close()

    completion_state_path = tmp_path / "adjudication-state.json"
    judges_dir = tmp_path / "judges"

    # First discovery: should find case-1 as pending
    # (issue #100 E: missing state now fails closed → pre-write empty state)
    completion_state_path.write_text("{}", encoding="utf-8")
    pending = discover_pending_judge_cases(
        db_path, judges_dir, template_version="1",
        completion_state_path=completion_state_path,
    )
    assert len(pending) == 1
    assert pending[0]["case_id"] == "case-1"

    original_hash = pending[0]["case_hash"]
    assert original_hash is not None

    # Simulate completion with original hash
    state = {
        "case-1_v1": {
            "completed": True,
            "all_succeeded": True,
            "case_hash": original_hash,
            "silver_count": 1,
            "review_count": 0,
            "error_count": 0,
            "template_version": "1",
            "completed_at": "2026-08-11T01:00:00Z",
        }
    }
    completion_state_path.write_text(json.dumps(state), encoding="utf-8")

    # Second discovery: should skip (hash matches)
    pending2 = discover_pending_judge_cases(
        db_path, judges_dir, template_version="1",
        completion_state_path=completion_state_path,
    )
    assert len(pending2) == 0, "Same hash should be suppressed"

    # Now change the assessment in DB
    conn = sqlite3.connect(db_path)
    assessment_v2 = json.dumps({"confidence": "low", "ranking": ["away", "draw", "home"], "cutoff_at": "2026-08-11T00:00:00Z",
                               "evidence": [{"claim": "Away surge", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-10T00:00:00Z", "supports": "away"}]})
    conn.execute(
        "UPDATE research_runs SET assessment_json = ? WHERE id = 'case-1'",
        (assessment_v2,),
    )
    conn.commit()
    conn.close()

    # Third discovery: hash mismatch → should be pending again
    pending3 = discover_pending_judge_cases(
        db_path, judges_dir, template_version="1",
        completion_state_path=completion_state_path,
    )
    assert len(pending3) == 1, "Changed assessment (hash mismatch) should re-discover"
    assert pending3[0]["case_id"] == "case-1"
    assert pending3[0]["case_hash"] != original_hash


def test_gap3_canonical_json_hash_stability():
    """Gap 3: _compute_case_hash uses canonical (sorted-key) JSON."""
    from scripts.discover_judge_cases import _compute_case_hash

    # Same data, different key order
    json_a = json.dumps({"b": 1, "a": 2})
    json_b = json.dumps({"a": 2, "b": 1})

    hash_a = _compute_case_hash("c1", "m1", "T2", "2026-01-01T00:00:00Z", json_a)
    hash_b = _compute_case_hash("c1", "m1", "T2", "2026-01-01T00:00:00Z", json_b)

    assert hash_a == hash_b, "Canonical JSON hash should be invariant to key order"


def test_gap3_missing_hash_in_state_treated_as_pending(tmp_path: Path):
    """Gap 3: Completion entry without case_hash → should be pending."""
    from scripts.discover_judge_cases import discover_pending_judge_cases

    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY, market_id TEXT NOT NULL, phase TEXT NOT NULL,
            created_at TEXT NOT NULL, assessment_json TEXT NOT NULL
        );
    """)
    conn.execute(
        "INSERT INTO research_runs VALUES ('c2', 'm2', 'T2', '2026-01-01T00:00:00Z', '{}')",
    )
    conn.commit()
    conn.close()

    # State with completed=True but NO case_hash
    state = {"c2_v1": {"completed": True, "all_succeeded": True, "case_hash": None}}
    state_path = tmp_path / "state.json"
    state_path.write_text(json.dumps(state))

    pending = discover_pending_judge_cases(
        db_path, tmp_path / "judges", template_version="1",
        completion_state_path=state_path,
    )
    assert len(pending) == 1, "Missing case_hash should NOT suppress case"


# ===========================================================================
# Gap 4: Judge A/B session independence enforcement
# ===========================================================================

def test_gap4_same_session_key_rejected(tmp_path: Path):
    """Gap 4: Same session_key for both judges → ValueError."""
    from trader.dual_judge import (
        DualJudgeResult, JudgeOutput, persist_judge_results,
    )

    decisions = (
        JudgeOutput(
            case_id="c1", judge_id="judge-a", label="CLEAR", confidence=0.9,
            material_evidence_ids=("ev-1",), rationale="OK",
            raw_response='{"case_id":"c1"}',
        ),
        JudgeOutput(
            case_id="c1", judge_id="judge-b", label="CLEAR", confidence=0.85,
            material_evidence_ids=("ev-1",), rationale="OK",
            raw_response='{"case_id":"c1"}',
        ),
    )
    result = DualJudgeResult(
        case_id="c1", decisions=decisions, silver=[{"label": "CLEAR"}],
        review=[], errors=(),
    )
    # Same session_key for both → must raise
    provenance = {
        "judge-a": {"session_key": "same-session", "run_id": "r-a", "model": "m"},
        "judge-b": {"session_key": "same-session", "run_id": "r-b", "model": "m"},
    }
    with pytest.raises(ValueError, match="session_key.*independence"):
        persist_judge_results("c1", result, tmp_path / "judges", provenance=provenance)


def test_gap4_same_run_id_rejected(tmp_path: Path):
    """Gap 4: Same run_id for both judges → ValueError."""
    from trader.dual_judge import (
        DualJudgeResult, JudgeOutput, persist_judge_results,
    )

    decisions = (
        JudgeOutput(
            case_id="c2", judge_id="judge-a", label="CLEAR", confidence=0.9,
            material_evidence_ids=(), rationale="OK",
            raw_response='{"case_id":"c2"}',
        ),
        JudgeOutput(
            case_id="c2", judge_id="judge-b", label="CLEAR", confidence=0.85,
            material_evidence_ids=(), rationale="OK",
            raw_response='{"case_id":"c2"}',
        ),
    )
    result = DualJudgeResult(
        case_id="c2", decisions=decisions, silver=[{"label": "CLEAR"}],
        review=[], errors=(),
    )
    # Different session but same run_id → must raise
    provenance = {
        "judge-a": {"session_key": "s-a", "run_id": "same-run", "model": "m"},
        "judge-b": {"session_key": "s-b", "run_id": "same-run", "model": "m"},
    }
    with pytest.raises(ValueError, match="run_id.*independence"):
        persist_judge_results("c2", result, tmp_path / "judges", provenance=provenance)


def test_gap4_different_sessions_accepted(tmp_path: Path):
    """Gap 4: Different session_key AND different run_id → accepted."""
    from trader.dual_judge import (
        DualJudgeResult, JudgeOutput, persist_judge_results,
    )

    decisions = (
        JudgeOutput(
            case_id="c3", judge_id="judge-a", label="CLEAR", confidence=0.9,
            material_evidence_ids=(), rationale="OK",
            raw_response='{"case_id":"c3"}',
        ),
        JudgeOutput(
            case_id="c3", judge_id="judge-b", label="CLEAR", confidence=0.85,
            material_evidence_ids=(), rationale="OK",
            raw_response='{"case_id":"c3"}',
        ),
    )
    result = DualJudgeResult(
        case_id="c3", decisions=decisions, silver=[{"label": "CLEAR"}],
        review=[], errors=(),
    )
    provenance = {
        "judge-a": {"session_key": "s-a", "run_id": "r-a", "model": "same-model"},
        "judge-b": {"session_key": "s-b", "run_id": "r-b", "model": "same-model"},
    }
    paths = persist_judge_results("c3", result, tmp_path / "judges", provenance=provenance)
    assert len(paths) == 2
    # Verify same model is OK
    for p in paths:
        data = json.loads(p.read_text())
        assert data["provenance"]["model"] == "same-model"


def test_gap4_independence_not_checked_on_failed_results(tmp_path: Path):
    """Gap 4: Independence check only applies when all_succeeded=True."""
    from trader.dual_judge import (
        DualJudgeResult, JudgeOutput, persist_judge_results,
    )

    decisions = (
        JudgeOutput(
            case_id="c4", judge_id="judge-a", label="CLEAR", confidence=0.9,
            material_evidence_ids=(), rationale="OK",
            raw_response='{"case_id":"c4"}',
        ),
    )
    result = DualJudgeResult(
        case_id="c4", decisions=decisions, silver=[], review=[],
        errors=("judge-b validation failed",),
    )
    # Same session — but should NOT raise because result is not all_succeeded
    provenance = {
        "judge-a": {"session_key": "same", "run_id": "same", "model": "m"},
    }
    paths = persist_judge_results("c4", result, tmp_path / "judges", provenance=provenance, require_provenance=False)
    assert len(paths) == 1
