"""Round 7 tests: 7 gaps from the seventh ChatGPT review.

1. Judge tool isolation enforcement + provenance proof
2. Structured judge-case adapter + invalid-cutoff fail-closed
3. Completion-state idempotency (crash after judge-file write)
4. Market/phase-scoped DB-backed trajectory conflict tests
5. Overdue scheduled/running T2 test
6. Cleanup trace-index correlation + corrupt-queue fail-closed
7. ResearchBench structural gate before Silver
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


# ===========================================================================
# Gap 1: Judge tool isolation enforcement + provenance proof
# ===========================================================================

class TestGap1ProvenanceAndToolIsolation:
    """Acceptance 1: enforced OpenClaw Judge tool policy + provenance proof."""

    def test_persist_judge_results_stores_provenance(self, tmp_path: Path):
        """persist_judge_results must store externally-bound provenance."""
        from trader.dual_judge import (
            DualJudgeResult, JudgeOutput, persist_judge_results,
        )
        decisions = (
            JudgeOutput(
                case_id="case-prov-1", judge_id="judge-a",
                label="CLEAR", confidence=0.9,
                material_evidence_ids=("ev-1",),
                rationale="OK",
                raw_response='{"case_id":"case-prov-1"}',
            ),
            JudgeOutput(
                case_id="case-prov-1", judge_id="judge-b",
                label="CLEAR", confidence=0.85,
                material_evidence_ids=("ev-1",),
                rationale="OK",
                raw_response='{"case_id":"case-prov-1"}',
            ),
        )
        result = DualJudgeResult(
            case_id="case-prov-1", decisions=decisions,
            silver=[{"case_id": "case-prov-1", "label": "CLEAR"}],
            review=[], errors=(),
        )
        out_dir = tmp_path / "judges"
        provenance = {
            "judge-a": {
                "session_key": "agent:main:subagent:abc-123",
                "run_id": "run-aaa",
                "model": "openai/gpt-4o-mini",
            },
            "judge-b": {
                "session_key": "agent:main:subagent:def-456",
                "run_id": "run-bbb",
                "model": "anthropic/claude-3.5-sonnet",
            },
        }
        paths = persist_judge_results(
            "case-prov-1", result, out_dir,
            template_version="1", provenance=provenance,
        )
        assert len(paths) == 2
        for path in paths:
            data = json.loads(path.read_text())
            assert "provenance" in data
            prov = data["provenance"]
            assert "session_key" in prov
            assert "run_id" in prov
            assert "model" in prov
        # Verify judge-a provenance
        a_data = json.loads((out_dir / "case-prov-1_judge-a_v1.json").read_text())
        assert a_data["provenance"]["session_key"] == "agent:main:subagent:abc-123"
        assert a_data["provenance"]["run_id"] == "run-aaa"
        assert a_data["provenance"]["model"] == "openai/gpt-4o-mini"

    def test_provenance_defaults_to_empty_strings(self, tmp_path: Path):
        """Without provenance arg for error results, fields are empty strings (not missing)."""
        from trader.dual_judge import (
            DualJudgeResult, JudgeOutput, persist_judge_results,
        )
        decisions = (
            JudgeOutput(
                case_id="case-prov-2", judge_id="judge-a",
                label="CLEAR", confidence=0.9,
                material_evidence_ids=(), rationale="OK",
                raw_response='{"case_id":"case-prov-2"}',
            ),
        )
        result = DualJudgeResult(
            case_id="case-prov-2", decisions=decisions,
            silver=[], review=[], errors=("partial"),
        )
        out_dir = tmp_path / "judges"
        paths = persist_judge_results("case-prov-2", result, out_dir, template_version="1")
        data = json.loads(paths[0].read_text())
        assert data["provenance"]["session_key"] == ""
        assert data["provenance"]["run_id"] == ""
        assert data["provenance"]["model"] == ""

    def test_tool_isolation_doc_describes_agent_config(self):
        """Acceptance: doc describes dedicated agent-based tool isolation."""
        doc = Path(__file__).resolve().parent.parent / "docs/evals/dual-judge-orchestration.md"
        content = doc.read_text(encoding="utf-8")
        # Must describe dedicated agent configuration (not toolsAllow)
        assert "polymarket-judge-a" in content
        assert "polymarket-judge-b" in content
        assert "agentId" in content
        assert "agents.entries" in content or "tools policy" in content
        # Must NOT reference the unsupported toolsAllow mechanism
        assert "toolsAllow" not in content
        # Must mention exec restriction
        assert "exec" in content

    def test_daily_review_prompt_uses_agent_id(self):
        """Daily-review prompt must reference agentId-based spawning."""
        prompt = Path(__file__).resolve().parent.parent / "openclaw/prompts/daily-review-sidecar.md"
        content = prompt.read_text(encoding="utf-8")
        assert "polymarket-judge-a" in content
        assert "polymarket-judge-b" in content
        assert "agentId" in content or "agent" in content
        # Must NOT use the unsupported toolsAllow parameter
        assert "toolsAllow" not in content


# ===========================================================================
# Gap 2: Structured judge-case adapter + invalid-cutoff fail-closed
# ===========================================================================

class TestGap2StructuredAdapterAndInvalidCutoff:
    """Acceptance 2: structured judge-case adapter + invalid-cutoff test."""

    def _make_db(self, tmp_path: Path, rows: list[dict]):
        db = tmp_path / "trader.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE research_runs (
                id TEXT PRIMARY KEY, market_id TEXT NOT NULL,
                phase TEXT NOT NULL, created_at TEXT NOT NULL,
                assessment_json TEXT NOT NULL
            );
        """)
        for r in rows:
            conn.execute(
                "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
                (r["id"], r["market_id"], r["phase"], r["created_at"],
                 json.dumps(r.get("assessment", {}))),
            )
        conn.commit()
        conn.close()
        return db

    def test_structured_output_has_required_fields(self, tmp_path: Path):
        """Discover output must be structured with case_id, cutoff_at, etc."""
        from discover_judge_cases import discover_pending_judge_cases
        db = self._make_db(tmp_path, [{
            "id": "daily-run-m1-t24",
            "market_id": "m1", "phase": "T24",
            "created_at": "2026-08-10T00:00:00Z",
            "assessment": {"researched_at": "2026-08-10T08:34:00Z",
                           "ranking": ["home", "draw", "away"],
                           "evidence": [{"claim": "Home strong", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-09T00:00:00Z", "supports": "home"}]},
        }])
        pending = discover_pending_judge_cases(
            db, tmp_path / "judges", template_version="1"
        )
        assert len(pending) == 1
        case = pending[0]
        assert case["status"] == "PENDING"
        assert case["case_id"] == "daily-run-m1-t24"
        assert case["market_id"] == "m1"
        assert case["phase"] == "T24"
        assert case["cutoff_at"] is not None
        assert case["case_hash"] is not None
        assert case["case_hash"].startswith("sha256:")
        assert case["template_version"] == "1"
        # issue #100: canonical materialized case — evidence at TOP level
        assert isinstance(case.get("evidence"), list) and case["evidence"]

    def test_invalid_cutoff_produces_unjudgeable(self, tmp_path: Path):
        """cutoff_at = 'not-a-date' must produce UNJUDGEABLE."""
        from discover_judge_cases import discover_pending_judge_cases
        db = self._make_db(tmp_path, [{
            "id": "case-bad-cutoff",
            "market_id": "m1", "phase": "T24",
            "created_at": "2026-08-10T00:00:00Z",
            "assessment": {"researched_at": "not-a-date"},
        }])
        pending = discover_pending_judge_cases(
            db, tmp_path / "judges", template_version="1"
        )
        assert len(pending) == 1
        assert pending[0]["status"] == "UNJUDGEABLE"
        assert pending[0]["reason"] == "UNJUDGEABLE_INVALID_CUTOFF"
        assert pending[0]["cutoff_at"] is None

    def test_missing_cutoff_produces_unjudgeable(self, tmp_path: Path):
        """No cutoff_at or researched_at → UNJUDGEABLE."""
        from discover_judge_cases import discover_pending_judge_cases
        db = self._make_db(tmp_path, [{
            "id": "case-no-cutoff",
            "market_id": "m1", "phase": "T24",
            "created_at": "2026-08-10T00:00:00Z",
            "assessment": {"ranking": ["home", "draw", "away"]},
        }])
        pending = discover_pending_judge_cases(
            db, tmp_path / "judges", template_version="1"
        )
        assert len(pending) == 1
        assert pending[0]["status"] == "UNJUDGEABLE"
        assert pending[0]["reason"] == "UNJUDGEABLE_MISSING_CUTOFF"

    def test_no_assessment_json_still_structured(self, tmp_path: Path):
        """Empty assessment → UNJUDGEABLE but still structured."""
        from discover_judge_cases import discover_pending_judge_cases
        db = self._make_db(tmp_path, [{
            "id": "case-empty",
            "market_id": "m1", "phase": "T24",
            "created_at": "2026-08-10T00:00:00Z",
            "assessment": {},
        }])
        pending = discover_pending_judge_cases(
            db, tmp_path / "judges", template_version="1"
        )
        assert len(pending) == 1
        assert pending[0]["status"] == "UNJUDGEABLE"


# ===========================================================================
# Gap 3: Completion-state idempotency (crash after judge-file write)
# ===========================================================================

class TestGap3CompletionStateIdempotency:
    """Acceptance 3: completion-state idempotency test covering crash."""

    def _make_db(self, tmp_path: Path):
        db = tmp_path / "trader.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE research_runs (
                id TEXT PRIMARY KEY, market_id TEXT NOT NULL,
                phase TEXT NOT NULL, created_at TEXT NOT NULL,
                assessment_json TEXT NOT NULL
            );
        """)
        conn.execute(
            "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
            ("case-crash-1", "m1", "T24", "2026-08-10T00:00:00Z",
             json.dumps({"researched_at": "2026-08-10T08:34:00Z",
                         "evidence": [{"claim": "Home strong", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-09T00:00:00Z", "supports": "home"}]})),
        )
        conn.commit()
        conn.close()
        return db

    def test_crash_after_judge_file_write_case_not_skipped(self, tmp_path: Path):
        """Simulate: judge files written but crash before adjudication complete.
        Case must NOT be skipped (no completion state)."""
        from discover_judge_cases import discover_pending_judge_cases
        db = self._make_db(tmp_path)
        judges_dir = tmp_path / "judges"
        judges_dir.mkdir()
        # Write judge files (simulating post-judge, pre-adjudication crash)
        (judges_dir / "case-crash-1_judge-a_v1.json").write_text(
            json.dumps({"case_id": "case-crash-1", "label": "CLEAR"})
        )
        (judges_dir / "case-crash-1_judge-b_v1.json").write_text(
            json.dumps({"case_id": "case-crash-1", "label": "CLEAR"})
        )
        # Issue #100 E: missing state now fails closed; this test's intent
        # is "judge files exist but no completion ENTRY" → pre-write an
        # empty (valid) state file.
        state_path = tmp_path / "adjudication-state.json"
        state_path.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, judges_dir,
            template_version="1",
            completion_state_path=state_path,
        )
        # Case should still appear because it's not completed
        case_ids = [p["case_id"] for p in pending]
        assert "case-crash-1" in case_ids

    def test_completed_case_is_skipped(self, tmp_path: Path):
        """Case marked completed in adjudication-state.json with matching hash is skipped."""
        from discover_judge_cases import discover_pending_judge_cases, _compute_case_hash, _parse_cutoff
        db = self._make_db(tmp_path)
        judges_dir = tmp_path / "judges"
        judges_dir.mkdir()
        state_path = tmp_path / "adjudication-state.json"
        # Compute the correct hash using the normalized cutoff (same as discover)
        assessment_raw = json.dumps({"researched_at": "2026-08-10T08:34:00Z",
            "evidence": [{"claim": "Home strong", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-09T00:00:00Z", "supports": "home"}]})
        normalized_cutoff = _parse_cutoff(json.loads(assessment_raw))
        case_hash = _compute_case_hash(
            "case-crash-1", "m1", "T24", normalized_cutoff, assessment_raw
        )
        state_path.write_text(json.dumps({
            "case-crash-1_v1": {
                "completed": True,
                "all_succeeded": True,
                "silver_count": 1,
                "review_count": 0,
                "error_count": 0,
                "case_hash": case_hash,
            }
        }))
        pending = discover_pending_judge_cases(
            db, judges_dir,
            template_version="1",
            completion_state_path=state_path,
        )
        case_ids = [p["case_id"] for p in pending if p.get("status") == "PENDING"]
        assert "case-crash-1" not in case_ids

    def test_mark_case_completed_and_skip(self, tmp_path: Path):
        """Full flow: mark completed with hash → case skipped on next discovery."""
        from trader.dual_judge import (
            DualJudgeResult, JudgeOutput, mark_case_completed,
            is_case_completed,
        )
        from discover_judge_cases import discover_pending_judge_cases, _compute_case_hash

        state_path = tmp_path / "adjudication-state.json"
        result = DualJudgeResult(
            case_id="case-crash-1",
            decisions=(
                JudgeOutput("case-crash-1", "judge-a", "CLEAR", 0.9, (), "OK", "{}"),
                JudgeOutput("case-crash-1", "judge-b", "CLEAR", 0.85, (), "OK", "{}"),
            ),
            silver=[{"case_id": "case-crash-1", "label": "CLEAR"}],
            review=[], errors=(),
        )
        assert not is_case_completed("case-crash-1", "1", state_path)
        # Compute matching hash using normalized cutoff (same as discover)
        assessment_raw = json.dumps({"researched_at": "2026-08-10T08:34:00Z",
            "evidence": [{"claim": "Home strong", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-09T00:00:00Z", "supports": "home"}]})
        from discover_judge_cases import _parse_cutoff
        normalized_cutoff = _parse_cutoff(json.loads(assessment_raw))
        case_hash = _compute_case_hash(
            "case-crash-1", "m1", "T24", normalized_cutoff, assessment_raw
        )
        mark_case_completed("case-crash-1", "1", result, case_hash=case_hash, state_path=state_path)
        assert is_case_completed("case-crash-1", "1", state_path)

        # Now discovery should skip it (hash matches)
        db = self._make_db(tmp_path)
        pending = discover_pending_judge_cases(
            db, tmp_path / "judges",
            template_version="1",
            completion_state_path=state_path,
        )
        pending_case_ids = [p["case_id"] for p in pending if p.get("status") == "PENDING"]
        assert "case-crash-1" not in pending_case_ids

    def test_partial_run_not_completed(self, tmp_path: Path):
        """Error run is NOT marked completed — remains retryable."""
        from trader.dual_judge import (
            DualJudgeResult, mark_case_completed, is_case_completed,
        )
        state_path = tmp_path / "adjudication-state.json"
        result = DualJudgeResult(
            case_id="case-partial",
            decisions=(),
            silver=[], review=[],
            errors=("VALIDATION_ERROR",),
        )
        # mark_case_completed must refuse to mark an unsuccessful result
        with pytest.raises(ValueError, match="refusing to mark"):
            mark_case_completed("case-partial", "1", result, state_path=state_path)
        # State file should NOT contain this case as completed
        if state_path.exists():
            state = json.loads(state_path.read_text())
            assert "case-partial_v1" not in state or \
                not state["case-partial_v1"].get("completed")
        # Case is NOT completed
        assert not is_case_completed("case-partial", "1", state_path)


# ===========================================================================
# Gap 4: Market/phase-scoped DB-backed trajectory conflict tests
# ===========================================================================

class TestGap4MarketScopedTrajectory:
    """Acceptance 4: market/phase-scoped trajectory conflict tests."""

    def _make_multi_market_db(self, tmp_path: Path, workflow_id: str,
                               market_a_veto: bool, market_b_veto: bool):
        db = tmp_path / "trader.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE workflow_runs (
                id TEXT PRIMARY KEY, source TEXT, status TEXT, stage TEXT,
                daily_run_id TEXT, run_dir TEXT, pending_action TEXT,
                consecutive_failures INTEGER, last_error TEXT,
                created_at TEXT, updated_at TEXT
            );
            CREATE TABLE workflow_stage_attempts (
                id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
                attempt INTEGER, input_fingerprint TEXT, status TEXT,
                started_at TEXT, completed_at TEXT, output_json TEXT, error TEXT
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
            CREATE TABLE research_runs (
                id TEXT PRIMARY KEY, market_id TEXT NOT NULL,
                phase TEXT NOT NULL, created_at TEXT NOT NULL,
                assessment_json TEXT NOT NULL
            );
            CREATE TABLE execution_approvals (
                id INTEGER PRIMARY KEY, workflow_id TEXT, status TEXT
            );
        """)
        conn.execute(
            "INSERT INTO workflow_runs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (workflow_id, "daily", "active", "awaiting_t2",
             "20260810T005207Z", None, None, 0, None,
             "2026-08-10T00:00:00Z", "2026-08-10T00:00:00Z"),
        )
        # Market A research
        conn.execute(
            "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
            ("daily-20260810T005207Z-mA-t24", "marketA", "T24",
             "2026-08-10T08:00:00Z",
             json.dumps({"veto_reasons": ["injury"] if market_a_veto else [],
                         "ranking": ["home", "draw", "away"],
                         "researched_at": "2026-08-10T08:00:00Z"})),
        )
        # Market B research
        conn.execute(
            "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
            ("daily-20260810T005207Z-mB-t24", "marketB", "T24",
             "2026-08-10T08:00:00Z",
             json.dumps({"veto_reasons": ["suspension"] if market_b_veto else [],
                         "ranking": ["away", "draw", "home"],
                         "researched_at": "2026-08-10T08:00:00Z"})),
        )
        conn.commit()
        conn.close()
        return db

    def test_market_scoped_no_cross_contamination(self, tmp_path: Path):
        """Market A has VETO, Market B is READY.
        Scoped query for market B must NOT inherit market A's veto."""
        from trader.production_trajectory import derive_db_facts_for_workflow
        db = self._make_multi_market_db(
            tmp_path, "wf-conflict-1",
            market_a_veto=True, market_b_veto=False,
        )
        # Without market_id → union of all markets (veto present)
        facts_all = derive_db_facts_for_workflow(db, "wf-conflict-1")
        assert len(facts_all["research"]["veto_reasons"]) > 0

        # With market_id=marketB → no veto (scoped)
        facts_b = derive_db_facts_for_workflow(db, "wf-conflict-1", market_id="marketB")
        assert facts_b["research"]["veto_reasons"] == []

        # With market_id=marketA → veto present
        facts_a = derive_db_facts_for_workflow(db, "wf-conflict-1", market_id="marketA")
        assert len(facts_a["research"]["veto_reasons"]) > 0

    def test_auto_select_respects_market_scope(self, tmp_path: Path):
        """auto_select with market-scoped facts: B is READY not VETO."""
        from trader.production_trajectory import (
            auto_select_profile, derive_db_facts_for_workflow,
        )
        db = self._make_multi_market_db(
            tmp_path, "wf-conflict-2",
            market_a_veto=True, market_b_veto=False,
        )
        # Unscoped facts → veto present → VETO profile
        facts_unscoped = derive_db_facts_for_workflow(db, "wf-conflict-2")
        # With veto reasons, a blocked workflow with veto → VETO
        facts_unscoped["workflow"]["status"] = "blocked"
        facts_unscoped["workflow"]["stage"] = "preflight_ready"
        trace = [{"name": "preflight", "arguments": {}}]
        profile_unscoped = auto_select_profile(trace, facts_unscoped)
        assert profile_unscoped.profile_id == "prod-veto-fails-closed"

        # Scoped to marketB → no veto → not VETO profile
        facts_b = derive_db_facts_for_workflow(db, "wf-conflict-2", market_id="marketB")
        facts_b["workflow"]["status"] = "blocked"
        facts_b["workflow"]["stage"] = "preflight_ready"
        profile_b = auto_select_profile(trace, facts_b)
        # Should be preflight, not veto
        if profile_b:
            assert profile_b.profile_id != "prod-veto-fails-closed"

    def test_extract_market_id_from_trace(self):
        """extract_market_id_from_trace pulls market_id from tool calls."""
        from trader.production_trajectory import extract_market_id_from_trace
        calls = [
            {"name": "research", "arguments": {"market_id": "marketX"}},
            {"name": "execute", "arguments": {"other": "data"}},
        ]
        assert extract_market_id_from_trace(calls) == "marketX"

    def test_extract_market_id_none_when_absent(self):
        """Returns None when no market_id in trace."""
        from trader.production_trajectory import extract_market_id_from_trace
        calls = [{"name": "scan", "arguments": {"data": "x"}}]
        assert extract_market_id_from_trace(calls) is None


# ===========================================================================
# Gap 5: Overdue scheduled/running T2
# ===========================================================================

class TestGap5OverdueT2:
    """Acceptance 5: overdue scheduled/running T2 test."""

    def _make_t2_db(self, tmp_path: Path, t2_status: str, scheduled_for: str):
        db = tmp_path / "trader.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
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
        """)
        conn.execute(
            "INSERT INTO workflow_runs VALUES (?, ?, ?, ?, ?)",
            ("wf-overdue-1", "active", "awaiting_t2", 0, "2026-08-10T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO automation_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("auto-1", "t2", "wf-overdue-1", "m-1",
             scheduled_for, t2_status, "{}"),
        )
        conn.commit()
        conn.close()
        return db

    def test_overdue_scheduled_t2_hard_fails(self, tmp_path: Path):
        """A scheduled T2 whose usable T-2 window is gone (> scheduled_for
        + 120 min − 60 s) → hard fail. (Issue #55 R2: the flat 30-minute
        grace was retired with the catch-up-capable durable dispatcher.)"""
        from trader.evals import evaluate_production_observation, load_production_observation
        # scheduled_for is 121 min ago (> kickoff − 60 s usable cutoff)
        old_time = (datetime.now(timezone.utc) - timedelta(minutes=121)).isoformat()
        db = self._make_t2_db(tmp_path, "scheduled", old_time)
        obs = load_production_observation(db, "wf-overdue-1")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert not t2_check.passed
        assert "OVERDUE" in t2_check.message

    def test_overdue_running_t2_hard_fails(self, tmp_path: Path):
        """A running T2 older than running timeout (60 min) → hard fail."""
        from trader.evals import evaluate_production_observation, load_production_observation
        old_time = (datetime.now(timezone.utc) - timedelta(minutes=75)).isoformat()
        db = self._make_t2_db(tmp_path, "running", old_time)
        obs = load_production_observation(db, "wf-overdue-1")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert not t2_check.passed
        assert "OVERDUE" in t2_check.message

    def test_recent_scheduled_t2_is_pending(self, tmp_path: Path):
        """A scheduled T2 within schedule grace (30 min) → pending (pass)."""
        from trader.evals import evaluate_production_observation, load_production_observation
        recent_time = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        db = self._make_t2_db(tmp_path, "scheduled", recent_time)
        obs = load_production_observation(db, "wf-overdue-1")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert t2_check.passed
        assert "pending" in t2_check.message.lower()

    def test_boundary_29_min_scheduled_not_overdue(self, tmp_path: Path):
        """A scheduled T2 at 29 min (< 30 min grace) → NOT overdue."""
        from trader.evals import evaluate_production_observation, load_production_observation
        boundary_time = (datetime.now(timezone.utc) - timedelta(minutes=29)).isoformat()
        db = self._make_t2_db(tmp_path, "scheduled", boundary_time)
        obs = load_production_observation(db, "wf-overdue-1")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert t2_check.passed

    def test_boundary_31_min_scheduled_still_pending(self, tmp_path: Path):
        """A scheduled T2 at 31 min — past the retired 30-min grace but
        still ~88 min inside its usable window — stays pending (pass)."""
        from trader.evals import evaluate_production_observation, load_production_observation
        boundary_time = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
        db = self._make_t2_db(tmp_path, "scheduled", boundary_time)
        obs = load_production_observation(db, "wf-overdue-1")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert t2_check.passed


# ===========================================================================
# Gap 6: Cleanup trace-index correlation + corrupt-queue fail-closed
# ===========================================================================

class TestGap6CleanupTraceIndex:
    """Acceptance 6: cleanup trace-index correlation + corrupt-queue."""

    def test_trace_index_protects_uuid_trace_file(self, tmp_path: Path):
        """A trace UUID file mapped to a protected workflow is kept."""
        from cleanup_eval_artifacts import build_protection_manifest, check_protection

        # Create trace index
        trace_index = {"9b306280-abc": "wf-protected-1"}
        index_path = tmp_path / "data/eval-traces/index.json"
        index_path.parent.mkdir(parents=True)
        index_path.write_text(json.dumps(trace_index))

        # Create a raw trace file with UUID name
        raw_dir = tmp_path / "data/eval-traces/raw"
        raw_dir.mkdir(parents=True)
        trace_file = raw_dir / "9b306280-abc.jsonl"
        trace_file.write_text('{"type":"run_started"}\n')

        # Build manifest with wf-protected-1 in it
        protected_ids = build_protection_manifest(tmp_path, None)
        # Manually add wf-protected-1
        protected_ids.add("wf-protected-1")

        # Also load trace index into map
        trace_map = json.loads(index_path.read_text())

        # Make the file appear stale by backdating mtime
        import os
        old_time = (datetime.now(timezone.utc) - timedelta(days=60)).timestamp()
        os.utime(trace_file, (old_time, old_time))

        stale = [trace_file]
        protected = check_protection(stale, protected_ids, tmp_path, trace_workflow_map=trace_map)
        assert trace_file in protected

    def test_corrupt_review_json_aborts_cleanup(self, tmp_path: Path):
        """Corrupt review JSON in non-dry-run → ProtectionManifestError."""
        from cleanup_eval_artifacts import build_protection_manifest, ProtectionManifestError
        review_dir = tmp_path / "data/research-bench/review"
        review_dir.mkdir(parents=True)
        (review_dir / "corrupt.json").write_text("{invalid json")
        with pytest.raises(ProtectionManifestError, match="Corrupt review"):
            build_protection_manifest(tmp_path, None, fail_closed=True)

    def test_conservative_when_trace_index_missing(self, tmp_path: Path):
        """Traces exist but no index → __ALL_TRACES__ mode (protect all)."""
        from cleanup_eval_artifacts import check_protection
        raw_dir = tmp_path / "data/eval-traces/raw"
        raw_dir.mkdir(parents=True)
        trace_file = raw_dir / "unknown-uuid.jsonl"
        trace_file.write_text('{}')
        import os
        old_time = (datetime.now(timezone.utc) - timedelta(days=60)).timestamp()
        os.utime(trace_file, (old_time, old_time))

        protected_ids = {"__ALL_TRACES__", "some-workflow"}
        stale = [trace_file]
        protected = check_protection(stale, protected_ids, tmp_path)
        assert trace_file in protected


# ===========================================================================
# Gap 7: ResearchBench structural gate before Silver
# ===========================================================================

class TestGap7StructuralGate:
    """Acceptance 7: ResearchBench structural gate before Silver."""

    def test_structurally_valid_case_allows_silver(self):
        """Valid case structure (canonical thresholds) + judge agreement → Silver.

        Canonical ResearchBench thresholds: min_evidence=3, min_publishers=2,
        min_freshness_ratio=0.5.  The test case must satisfy these.
        """
        from trader.dual_judge import run_dual_judge_offline
        case = {
            "id": "struct-ok-1",
            "cutoff_at": "2026-08-09T12:00:00Z",
            "ranking": ["home", "draw", "away"],
            "confidence": "high",
            "contrary_case": "Some risk",
            "evidence": [
                {"claim": "Fact A", "source_url": "https://a.example",
                 "source_name": "SourceA", "published_at": "2026-08-09T08:00:00Z"},
                {"claim": "Fact B", "source_url": "https://b.example",
                 "source_name": "SourceB", "published_at": "2026-08-09T07:00:00Z"},
                {"claim": "Fact C", "source_url": "https://c.example",
                 "source_name": "SourceC", "published_at": "2026-08-09T06:00:00Z"},
            ],
            "veto_reasons": [],
        }
        result = run_dual_judge_offline(
            case,
            {"case_id": "struct-ok-1", "label": "CLEAR", "confidence": 0.9,
             "material_evidence_ids": ["evidence-0-sourcea"], "rationale": "Good"},
            {"case_id": "struct-ok-1", "label": "CLEAR", "confidence": 0.85,
             "material_evidence_ids": ["evidence-0-sourcea"], "rationale": "Good"},
        )
        assert result.all_succeeded
        assert len(result.silver) == 1

    def test_structurally_invalid_case_blocks_silver(self):
        """Structurally invalid case (no evidence, no ranking) → no Silver
        even when both judges agree with high confidence."""
        from trader.dual_judge import run_dual_judge_offline
        case = {
            "id": "struct-bad-1",
            "cutoff_at": "2026-08-09T12:00:00Z",
            # Missing ranking, no contrary_case (structurally invalid),
            # but evidence present so the case is judgeable and the
            # structural gate — not the empty-packet guard — blocks Silver.
            "evidence": [
                {"claim": "Fact A", "source_url": "https://a.example",
                 "source_name": "SourceA", "published_at": "2026-08-09T08:00:00Z"},
            ],
            "veto_reasons": [],
        }
        result = run_dual_judge_offline(
            case,
            {"case_id": "struct-bad-1", "label": "CLEAR", "confidence": 0.95,
             "material_evidence_ids": [], "rationale": "Looks fine"},
            {"case_id": "struct-bad-1", "label": "CLEAR", "confidence": 0.95,
             "material_evidence_ids": [], "rationale": "Looks fine"},
        )
        # Judges agree, but structural check fails → no Silver
        assert len(result.silver) == 0
        assert len(result.review) > 0
        review_reasons = [item.get("review_reason", "") for item in result.review]
        assert any("structural_check_failed" in r for r in review_reasons)

    def test_structural_gate_can_be_bypassed_for_testing(self):
        """require_structural_pass=False skips the gate (testing only).

        This is NOT used in the production path — only for unit tests
        that need to verify adjudication logic independently of
        structural thresholds.
        """
        from trader.dual_judge import run_dual_judge_offline
        case = {
            "id": "struct-skip-1",
            "cutoff_at": "2026-08-09T12:00:00Z",
            "evidence": [
                {"claim": "Fact A", "source_url": "https://a.example",
                 "source_name": "SourceA", "published_at": "2026-08-09T08:00:00Z"},
            ],
            "veto_reasons": [],
        }
        result = run_dual_judge_offline(
            case,
            {"case_id": "struct-skip-1", "label": "CLEAR", "confidence": 0.95,
             "material_evidence_ids": [], "rationale": "OK"},
            {"case_id": "struct-skip-1", "label": "CLEAR", "confidence": 0.95,
             "material_evidence_ids": [], "rationale": "OK"},
            require_structural_pass=False,
        )
        assert len(result.silver) == 1  # Silver allowed without structural check
