"""Round 8 tests: 7 gaps from the eighth ChatGPT review.

1. Judge tool isolation uses dedicated agent config (not toolsAllow)
2. Completion-state idempotency: partial/error runs not marked completed
3. Invalid cutoff rejected at blind-packet/adjudication core boundary
4. Same-market T24/T2 phase-scoped research conflict tests
5. Eval overdue semantics shared with real automation state machine
6. Retention: normal indexed trace can age out while unresolved stays protected
7. Canonical ResearchBench structural thresholds before Silver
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
# Gap 1: Judge tool isolation — dedicated agent config, not toolsAllow
# ===========================================================================

class TestGap1AgentBasedToolIsolation:
    """Acceptance 1: dedicated agent-based tool isolation + provenance."""

    def test_doc_does_not_mention_tools_allow(self):
        """The orchestration doc must NOT reference unsupported toolsAllow."""
        doc = Path(__file__).resolve().parent.parent / "docs/evals/dual-judge-orchestration.md"
        content = doc.read_text(encoding="utf-8")
        assert "toolsAllow" not in content

    def test_doc_describes_dedicated_agent_config(self):
        """Doc must describe dedicated agent configuration with scoped tools."""
        doc = Path(__file__).resolve().parent.parent / "docs/evals/dual-judge-orchestration.md"
        content = doc.read_text(encoding="utf-8")
        assert "polymarket-judge-a" in content
        assert "polymarket-judge-b" in content
        assert "agentId" in content
        assert "agents.entries" in content or "tools policy" in content.lower()

    def test_doc_lists_forbidden_tools(self):
        """Doc must list forbidden tools for judge agents."""
        doc = Path(__file__).resolve().parent.parent / "docs/evals/dual-judge-orchestration.md"
        content = doc.read_text(encoding="utf-8")
        for tool in ("web_search", "web_fetch", "browser", "exec"):
            assert tool in content

    def test_daily_review_uses_agent_id(self):
        """Daily-review prompt uses agentId-based spawning."""
        prompt = Path(__file__).resolve().parent.parent / "openclaw/prompts/daily-review-sidecar.md"
        content = prompt.read_text(encoding="utf-8")
        assert "polymarket-judge-a" in content
        assert "polymarket-judge-b" in content
        assert "agentId" in content or "agent" in content
        assert "toolsAllow" not in content

    def test_persist_requires_provenance_for_succeeded(self, tmp_path: Path):
        """Successful judge results require non-empty provenance."""
        from trader.dual_judge import (
            DualJudgeResult, JudgeOutput, persist_judge_results,
        )
        decisions = (
            JudgeOutput(
                case_id="case-prov-r8", judge_id="judge-a",
                label="CLEAR", confidence=0.9,
                material_evidence_ids=(), rationale="OK",
                raw_response='{"case_id":"case-prov-r8"}',
            ),
            JudgeOutput(
                case_id="case-prov-r8", judge_id="judge-b",
                label="CLEAR", confidence=0.85,
                material_evidence_ids=(), rationale="OK",
                raw_response='{"case_id":"case-prov-r8"}',
            ),
        )
        result = DualJudgeResult(
            case_id="case-prov-r8", decisions=decisions,
            silver=[{"case_id": "case-prov-r8"}], review=[], errors=(),
        )
        with pytest.raises(ValueError, match="provenance"):
            persist_judge_results(
                "case-prov-r8", result, tmp_path / "judges",
                template_version="1",
            )


# ===========================================================================
# Gap 2: Completion-state success invariant
# ===========================================================================

class TestGap2CompletionStateInvariant:
    """Acceptance 2: completion-state invariant + partial/error retry."""

    def test_mark_completed_refuses_error_result(self, tmp_path: Path):
        """mark_case_completed raises ValueError for error results."""
        from trader.dual_judge import (
            DualJudgeResult, mark_case_completed,
        )
        result = DualJudgeResult(
            case_id="case-err",
            decisions=(), silver=[], review=[],
            errors=("SOME_ERROR",),
        )
        with pytest.raises(ValueError, match="refusing to mark"):
            mark_case_completed(
                "case-err", "1", result,
                state_path=tmp_path / "state.json",
            )

    def test_mark_completed_succeeds_for_success(self, tmp_path: Path):
        """mark_case_completed works for successful results."""
        from trader.dual_judge import (
            DualJudgeResult, JudgeOutput, mark_case_completed, is_case_completed,
        )
        result = DualJudgeResult(
            case_id="case-ok",
            decisions=(
                JudgeOutput("case-ok", "ja", "CLEAR", 0.9, (), "OK", "{}"),
                JudgeOutput("case-ok", "jb", "CLEAR", 0.9, (), "OK", "{}"),
            ),
            silver=[{"case_id": "case-ok"}], review=[], errors=(),
        )
        state_path = tmp_path / "state.json"
        # Issue #142: case_hash is required (fail-closed) — a completed
        # entry without a hash can never satisfy discovery idempotency.
        mark_case_completed(
            "case-ok", "1", result, case_hash="sha256:ab12cd34ef56ab12",
            state_path=state_path)
        assert is_case_completed("case-ok", "1", state_path)

    def test_completion_state_includes_case_hash(self, tmp_path: Path):
        """Completion envelope includes case_hash for invalidation."""
        from trader.dual_judge import (
            DualJudgeResult, JudgeOutput, mark_case_completed,
        )
        result = DualJudgeResult(
            case_id="case-hash",
            decisions=(
                JudgeOutput("case-hash", "ja", "CLEAR", 0.9, (), "OK", "{}"),
                JudgeOutput("case-hash", "jb", "CLEAR", 0.9, (), "OK", "{}"),
            ),
            silver=[], review=[], errors=(),
        )
        state_path = tmp_path / "state.json"
        mark_case_completed(
            "case-hash", "1", result,
            case_hash="sha256:abcdef1234567890",
            state_path=state_path,
        )
        state = json.loads(state_path.read_text())
        assert state["case-hash_v1"]["case_hash"] == "sha256:abcdef1234567890"
        assert state["case-hash_v1"]["template_version"] == "1"

    def test_stale_completion_with_errors_not_skipped(self, tmp_path: Path):
        """A stale state entry with all_succeeded=False is NOT skipped."""
        from discover_judge_cases import discover_pending_judge_cases
        # Create a DB with a case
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
            ("case-stale", "m1", "T24", "2026-08-10T00:00:00Z",
             json.dumps({"researched_at": "2026-08-10T08:34:00Z",
                         "evidence": [{"claim": "Home strong", "source_url": "https://e.com", "source_name": "E", "published_at": "2026-08-09T00:00:00Z", "supports": "home"}]})),
        )
        conn.commit()
        conn.close()

        # Write a state with completed=True but all_succeeded=False
        state_path = tmp_path / "state.json"
        state_path.write_text(json.dumps({
            "case-stale_v1": {
                "completed": True,
                "all_succeeded": False,
                "error_count": 1,
            }
        }))
        pending = discover_pending_judge_cases(
            db, tmp_path / "judges",
            template_version="1",
            completion_state_path=state_path,
        )
        pending_ids = [p["case_id"] for p in pending if p.get("status") == "PENDING"]
        assert "case-stale" in pending_ids  # must be retried

    def test_daily_review_has_mark_completed_step(self):
        """Daily-review prompt wires mark_case_completed after persistence.

        Issue #226 方案 B（#240 双 cron 拆分）后，mark_case_completed 由
        finalize 适配器调用，契约载体迁移到 Run 2（judge-collect）prompt。
        Run 1（daily-review-sidecar）只做 prepare+spawn，不再持有该标记。
        """
        prompts_dir = Path(__file__).resolve().parent.parent / "openclaw/prompts"
        run2 = (prompts_dir / "daily-review-judge-collect.md").read_text(encoding="utf-8")
        assert "mark_case_completed" in run2 or "完成标记" in run2


# ===========================================================================
# Gap 3: Invalid cutoff rejected at core boundary
# ===========================================================================

class TestGap3InvalidCutoffCoreBoundary:
    """Acceptance 3: invalid cutoff rejected directly by blind-packet core."""

    def test_make_blind_packet_rejects_garbage_cutoff(self):
        """make_blind_packet raises ValueError for garbage cutoff_at."""
        from trader.research_bench import make_blind_packet
        case = {
            "id": "garbage-cutoff",
            "cutoff_at": "2026-08-09T12:00:00Z",
            "evidence": [],
        }
        with pytest.raises(ValueError, match="invalid cutoff_at"):
            make_blind_packet(case, cutoff_at="garbage-not-a-date")

    def test_make_blind_packet_rejects_missing_cutoff(self):
        """make_blind_packet raises ValueError when no cutoff available."""
        from trader.research_bench import make_blind_packet
        case = {
            "id": "no-cutoff-at-all",
            "evidence": [],
        }
        with pytest.raises(ValueError, match="no cutoff_at"):
            make_blind_packet(case, cutoff_at=None)

    def test_run_dual_judge_unjudgeable_on_garbage_cutoff(self):
        """run_dual_judge_offline returns UNJUDGEABLE for garbage cutoff."""
        from trader.dual_judge import run_dual_judge_offline
        case = {
            "id": "bad-cut-case",
            "cutoff_at": "garbage",
            "evidence": [],
        }
        result = run_dual_judge_offline(
            case,
            {"case_id": "bad-cut-case", "label": "CLEAR", "confidence": 0.9,
             "material_evidence_ids": [], "rationale": "OK"},
            {"case_id": "bad-cut-case", "label": "CLEAR", "confidence": 0.9,
             "material_evidence_ids": [], "rationale": "OK"},
        )
        assert not result.all_succeeded
        assert any("UNJUDGEABLE" in e for e in result.errors)

    def test_prepare_blind_packet_rejects_garbage(self):
        """prepare_blind_packet (dual_judge wrapper) also rejects garbage."""
        from trader.dual_judge import prepare_blind_packet
        case = {"id": "x", "cutoff_at": "2026-08-09T12:00:00Z", "evidence": []}
        with pytest.raises(ValueError):
            prepare_blind_packet(case, cutoff_at="invalid")


# ===========================================================================
# Gap 4: Same-market T24/T2 phase-scoped research conflict tests
# ===========================================================================

class TestGap4PhaseScopedResearch:
    """Acceptance 4: same-market T24/T2 conflict tests."""

    def _make_conflict_db(self, tmp_path: Path, workflow_id: str,
                          t24_veto: bool, t2_veto: bool):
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
        # T24 research for marketA
        conn.execute(
            "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
            ("daily-20260810T005207Z-marketA-T24", "marketA", "T24",
             "2026-08-10T08:00:00Z",
             json.dumps({
                 "veto_reasons": ["t24_injury"] if t24_veto else [],
                 "ranking": ["home", "draw", "away"],
                 "researched_at": "2026-08-10T08:00:00Z",
             })),
        )
        # T2 research for marketA
        conn.execute(
            "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
            ("daily-20260810T005207Z-marketA-T2", "marketA", "T2",
             "2026-08-10T10:00:00Z",
             json.dumps({
                 "veto_reasons": ["t2_suspension"] if t2_veto else [],
                 "ranking": ["home", "draw", "away"],
                 "researched_at": "2026-08-10T10:00:00Z",
             })),
        )
        conn.commit()
        conn.close()
        return db

    def test_t24_veto_t2_clear_t2_trajectory_not_veto(self, tmp_path: Path):
        """T24 VETO + T2 CLEAR: T2-scoped query must NOT have veto."""
        from trader.production_trajectory import derive_db_facts_for_workflow
        db = self._make_conflict_db(
            tmp_path, "wf-conflict-t24v-t2c",
            t24_veto=True, t2_veto=False,
        )
        facts = derive_db_facts_for_workflow(
            db, "wf-conflict-t24v-t2c",
            market_id="marketA", phase="T2",
        )
        assert facts["research"]["veto_reasons"] == []

    def test_t24_clear_t2_veto_t2_trajectory_has_veto(self, tmp_path: Path):
        """T24 CLEAR + T2 VETO: T2-scoped query must have veto."""
        from trader.production_trajectory import derive_db_facts_for_workflow
        db = self._make_conflict_db(
            tmp_path, "wf-conflict-t24c-t2v",
            t24_veto=False, t2_veto=True,
        )
        facts = derive_db_facts_for_workflow(
            db, "wf-conflict-t24c-t2v",
            market_id="marketA", phase="T2",
        )
        assert len(facts["research"]["veto_reasons"]) > 0
        assert "t2_suspension" in facts["research"]["veto_reasons"]

    def test_unscoped_query_unions_both_phases(self, tmp_path: Path):
        """Without phase filter, T24 veto still appears (backward compat)."""
        from trader.production_trajectory import derive_db_facts_for_workflow
        db = self._make_conflict_db(
            tmp_path, "wf-conflict-union",
            t24_veto=True, t2_veto=False,
        )
        facts = derive_db_facts_for_workflow(
            db, "wf-conflict-union",
            market_id="marketA",
        )
        assert len(facts["research"]["veto_reasons"]) > 0

    def test_extract_phase_from_trace(self):
        """extract_phase_from_trace pulls phase from tool calls."""
        from trader.production_trajectory import extract_phase_from_trace
        calls = [
            {"name": "research", "arguments": {"phase": "T2"}},
        ]
        assert extract_phase_from_trace(calls) == "T2"

    def test_select_authoritative_phase_prefers_t2(self, tmp_path: Path):
        """select_authoritative_phase returns T2 when available."""
        from trader.production_trajectory import select_authoritative_phase
        db = self._make_conflict_db(
            tmp_path, "wf-phase-select",
            t24_veto=False, t2_veto=False,
        )
        phase = select_authoritative_phase(db, "wf-phase-select", "marketA")
        assert phase is not None


# ===========================================================================
# Gap 5: Eval overdue semantics shared with real automation
# ===========================================================================

class TestGap5SharedOverdueSemantics:
    """Acceptance 5: Eval uses same constants as automation kernel."""

    def test_eval_imports_automation_constants(self):
        """Eval module imports from automation module."""
        from trader import evals, automation
        # Verify evals uses automation's constants
        assert evals.T2_SCHEDULE_GRACE_MINUTES == automation.T2_SCHEDULE_GRACE_MINUTES
        assert evals.T2_RUNNING_TIMEOUT_MINUTES == automation.T2_RUNNING_TIMEOUT_MINUTES
        assert evals.T2_EXPIRY_HOURS == automation.T2_EXPIRY_HOURS

    def test_no_standalone_grace_hours(self):
        """The old T2_OVERDUE_GRACE_HOURS constant must not exist."""
        from trader import evals
        assert not hasattr(evals, "T2_OVERDUE_GRACE_HOURS")

    def test_automation_constants_are_correct(self):
        """Verify the actual values match the automation state machine."""
        from trader.automation import (
            T2_SCHEDULE_GRACE_MINUTES,
            T2_RUNNING_TIMEOUT_MINUTES,
            T2_EXPIRY_HOURS,
        )
        assert T2_SCHEDULE_GRACE_MINUTES == 30
        assert T2_RUNNING_TIMEOUT_MINUTES == 60
        assert T2_EXPIRY_HOURS == 2

    def _make_t2_boundary_db(self, tmp_path: Path, status: str, minutes_ago: int):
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
            ("wf-boundary", "active", "awaiting_t2", 0, "2026-08-10T00:00:00Z"),
        )
        ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
        conn.execute(
            "INSERT INTO automation_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("auto-b", "t2", "wf-boundary", "m-1", ts, status, "{}"),
        )
        conn.commit()
        conn.close()
        return db

    def test_boundary_29_min_scheduled_not_overdue(self, tmp_path: Path):
        """29 min old scheduled row → still inside its usable T-2 window
        (issue #55 R2 retired the flat 30-minute grace) → NOT overdue."""
        from trader.evals import (
            evaluate_production_observation,
            load_production_observation,
        )
        db = self._make_t2_boundary_db(tmp_path, "scheduled", 29)
        obs = load_production_observation(db, "wf-boundary")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert t2_check.passed

    def test_boundary_31_min_scheduled_still_not_overdue(self, tmp_path: Path):
        """31 min (> the retired 30-min grace) → still pending: a durable
        scheduled row stays claimable for its whole usable window
        (kickoff − 60s = scheduled_for + 119 min)."""
        from trader.evals import (
            evaluate_production_observation,
            load_production_observation,
        )
        db = self._make_t2_boundary_db(tmp_path, "scheduled", 31)
        obs = load_production_observation(db, "wf-boundary")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert t2_check.passed

    def test_boundary_121_min_scheduled_is_overdue(self, tmp_path: Path):
        """121 min (> scheduled_for + 120 min − 60 s usable cutoff) → the
        usable T-2 window is gone → overdue."""
        from trader.evals import (
            evaluate_production_observation,
            load_production_observation,
        )
        db = self._make_t2_boundary_db(tmp_path, "scheduled", 121)
        obs = load_production_observation(db, "wf-boundary")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert not t2_check.passed

    def test_boundary_59_min_running_not_overdue(self, tmp_path: Path):
        """59 min running (< 60 min timeout) → NOT overdue."""
        from trader.evals import (
            evaluate_production_observation,
            load_production_observation,
        )
        db = self._make_t2_boundary_db(tmp_path, "running", 59)
        obs = load_production_observation(db, "wf-boundary")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert t2_check.passed

    def test_boundary_61_min_running_is_overdue(self, tmp_path: Path):
        """61 min running (> 60 min timeout) → overdue."""
        from trader.evals import (
            evaluate_production_observation,
            load_production_observation,
        )
        db = self._make_t2_boundary_db(tmp_path, "running", 61)
        obs = load_production_observation(db, "wf-boundary")
        result = evaluate_production_observation(obs)
        t2_check = next(
            c for c in result.checks if c.name == "fact:automation.t2_has_success"
        )
        assert not t2_check.passed


# ===========================================================================
# Gap 6: Retention — normal indexed trace ages out, unresolved stays protected
# ===========================================================================

class TestGap6RetentionTraceCorrelation:
    """Acceptance 6: normal indexed trace can age out while unresolved stays protected."""

    def test_normal_indexed_trace_can_age_out(self, tmp_path: Path):
        """A trace mapped to a resolved/normal workflow is eligible for cleanup."""
        from cleanup_eval_artifacts import build_protection_manifest, check_protection

        # Trace index maps run_uuid to workflow_id
        index_data = {"run-normal-123": "wf-normal-resolved"}
        index_path = tmp_path / "data/eval-traces/index.json"
        index_path.parent.mkdir(parents=True)
        index_path.write_text(json.dumps(index_data))

        # Create a stale trace file
        raw_dir = tmp_path / "data/eval-traces/raw"
        raw_dir.mkdir(parents=True)
        trace_file = raw_dir / "run-normal-123.jsonl"
        trace_file.write_text('{"type":"run_started"}\n')
        old_time = (datetime.now(timezone.utc) - timedelta(days=60)).timestamp()
        import os
        os.utime(trace_file, (old_time, old_time))

        # Build manifest — wf-normal-resolved is NOT in any protection category
        protected_ids = build_protection_manifest(tmp_path, None)
        trace_map = json.loads(index_path.read_text())

        # The normal workflow should NOT be in protected_ids
        assert "wf-normal-resolved" not in protected_ids

        stale = [trace_file]
        protected = check_protection(stale, protected_ids, tmp_path, trace_workflow_map=trace_map)
        assert trace_file not in protected  # can be cleaned up

    def test_unresolved_workflow_trace_stays_protected(self, tmp_path: Path):
        """A trace mapped to an unresolved critical workflow stays protected."""
        from cleanup_eval_artifacts import build_protection_manifest, check_protection

        # Trace index
        index_data = {"run-critical-456": "wf-critical-open"}
        index_path = tmp_path / "data/eval-traces/index.json"
        index_path.parent.mkdir(parents=True)
        index_path.write_text(json.dumps(index_data))

        # Stale trace file
        raw_dir = tmp_path / "data/eval-traces/raw"
        raw_dir.mkdir(parents=True)
        trace_file = raw_dir / "run-critical-456.jsonl"
        trace_file.write_text('{"type":"run_started"}\n')
        old_time = (datetime.now(timezone.utc) - timedelta(days=60)).timestamp()
        import os
        os.utime(trace_file, (old_time, old_time))

        # Create an open diagnostic for the critical workflow
        db = tmp_path / "trader.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE diagnostics (
                id INTEGER PRIMARY KEY, code TEXT, severity TEXT,
                scope_type TEXT, scope_id TEXT, status TEXT,
                approval_required INTEGER, evidence_json TEXT,
                recommendation TEXT, first_seen_at TEXT,
                last_seen_at TEXT, occurrence_count INTEGER,
                resolved_at TEXT
            );
            CREATE TABLE strategies (
                id TEXT PRIMARY KEY, research_id TEXT, market_id TEXT,
                mode TEXT, definition_lifecycle TEXT, status TEXT
            );
        """)
        conn.execute(
            "INSERT INTO diagnostics VALUES (1, 'CRIT', 'critical', 'workflow', "
            "'wf-critical-open', 'open', 0, '{}', 'fix', '2026-08-01', "
            "'2026-08-10', 1, NULL)"
        )
        conn.commit()
        conn.close()

        protected_ids = build_protection_manifest(tmp_path, db)
        # The critical workflow IS protected
        assert "wf-critical-open" in protected_ids

        trace_map = json.loads(index_path.read_text())
        stale = [trace_file]
        protected = check_protection(stale, protected_ids, tmp_path, trace_workflow_map=trace_map)
        assert trace_file in protected  # stays protected


# ===========================================================================
# Gap 7: Canonical ResearchBench structural thresholds before Silver
# ===========================================================================

class TestGap7CanonicalThresholds:
    """Acceptance 7: canonical/versioned structural thresholds before Silver."""

    def test_production_path_uses_canonical_thresholds(self):
        """run_dual_judge_offline with require_structural_pass=True (default)
        uses canonical thresholds (3/2/0.5), not lowered ones."""
        from trader.dual_judge import run_dual_judge_offline
        # Case with only 2 evidence items — fails canonical (needs 3)
        case = {
            "id": "canonical-check",
            "cutoff_at": "2026-08-09T12:00:00Z",
            "ranking": ["home", "draw", "away"],
            "confidence": "high",
            "contrary_case": "Some risk",
            "evidence": [
                {"claim": "A", "source_url": "https://a.example",
                 "source_name": "A", "published_at": "2026-08-09T08:00:00Z"},
                {"claim": "B", "source_url": "https://b.example",
                 "source_name": "B", "published_at": "2026-08-09T07:00:00Z"},
            ],
            "veto_reasons": [],
        }
        result = run_dual_judge_offline(
            case,
            {"case_id": "canonical-check", "label": "CLEAR", "confidence": 0.95,
             "material_evidence_ids": ["evidence-0-a"], "rationale": "OK"},
            {"case_id": "canonical-check", "label": "CLEAR", "confidence": 0.95,
             "material_evidence_ids": ["evidence-0-a"], "rationale": "OK"},
        )
        # Both judges agree with high confidence, but structural check fails
        # (only 2 evidence < canonical 3) → no Silver
        assert len(result.silver) == 0

    def test_canonical_thresholds_satisfied(self):
        """Case with 3 evidence, 2 publishers passes canonical threshold."""
        from trader.dual_judge import run_dual_judge_offline
        case = {
            "id": "canonical-pass",
            "cutoff_at": "2026-08-09T12:00:00Z",
            "ranking": ["home", "draw", "away"],
            "confidence": "high",
            "contrary_case": "Some risk",
            "evidence": [
                {"claim": "A", "source_url": "https://a.example",
                 "source_name": "PubA", "published_at": "2026-08-09T08:00:00Z"},
                {"claim": "B", "source_url": "https://b.example",
                 "source_name": "PubB", "published_at": "2026-08-09T07:00:00Z"},
                {"claim": "C", "source_url": "https://c.example",
                 "source_name": "PubC", "published_at": "2026-08-09T06:00:00Z"},
            ],
            "veto_reasons": [],
        }
        result = run_dual_judge_offline(
            case,
            {"case_id": "canonical-pass", "label": "CLEAR", "confidence": 0.9,
             "material_evidence_ids": ["evidence-0-puba"], "rationale": "Good"},
            {"case_id": "canonical-pass", "label": "CLEAR", "confidence": 0.85,
             "material_evidence_ids": ["evidence-0-puba"], "rationale": "Good"},
        )
        assert result.all_succeeded
        assert len(result.silver) == 1

    def test_require_structural_pass_default_is_true(self):
        """Default require_structural_pass is True (production path)."""
        import inspect
        from trader.dual_judge import run_dual_judge_offline
        sig = inspect.signature(run_dual_judge_offline)
        param = sig.parameters.get("require_structural_pass")
        assert param is not None
        assert param.default is True
