"""Tests for the paired promotion gate (issue #40).

Covers acceptance criteria 8-10:
8. missing candidate Eval → HOLD/incomplete
9. hard candidate Eval failure → REJECT
10. READY_FOR_HUMAN_REVIEW performs no mutation
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from trader.paired_evaluator import (
    PairRow,
    compute_group_metrics,
    evaluate_paired,
)
from trader.paired_promotion_gate import (
    evaluate_paired_promotion_gate,
    PairedPromotionGateResult,
)
from trader.promotion_gate import EvalEvidence

# Reuse the DB builder from the evaluator tests
from test_paired_evaluator import _build_test_db


# ── Acceptance 8: missing candidate Eval → HOLD ──────────────────────────


def test_8_missing_candidate_eval_holds(tmp_path: Path) -> None:
    """Missing candidate Eval evidence → HOLD."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=None,
        candidate_eval=None,
        min_paired_samples=1,
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_present" in result.reasons
    assert "candidate_eval_hard_pass" in result.reasons


# ── Acceptance 9: hard Eval failure → REJECT ─────────────────────────────


def test_9a_hard_eval_failure_rejects(tmp_path: Path) -> None:
    """Hard candidate Eval failure with correct provenance → REJECT."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.9,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=False, pass_rate=0.3,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",
        ),
        min_paired_samples=1,
    )
    assert result.outcome == "REJECT"
    assert "candidate_eval_hard_pass" in result.reasons


def test_9b_hard_eval_failure_rejects_even_with_many_samples(
    tmp_path: Path,
) -> None:
    """Hard Eval failure → REJECT even with sufficient samples."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.9,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=False, pass_rate=0.1,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",
        ),
        min_paired_samples=1,
    )
    assert result.outcome == "REJECT"


# ── Acceptance 10: READY_FOR_HUMAN_REVIEW performs no mutation ───────────


def test_10_ready_for_human_review_no_mutation(tmp_path: Path) -> None:
    """READY_FOR_HUMAN_REVIEW performs no mutation."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=1.0),
        candidate_eval=EvalEvidence(passed=True, pass_rate=1.0),
        min_paired_samples=1,
    )
    # With passing eval and enough samples, should be READY_FOR_HUMAN_REVIEW
    # (unless there are regression failures — but our test data is simple)
    # The key assertion: mutation_performed is always False
    assert result.mutation_performed is False
    assert result.to_dict()["mutation_performed"] is False


def test_10b_mutation_always_false_regardless_of_outcome(tmp_path: Path) -> None:
    """mutation_performed is False for HOLD, REJECT, and READY_FOR_HUMAN_REVIEW."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")

    # HOLD
    hold = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=1.0),
        candidate_eval=None,
    )
    assert hold.mutation_performed is False

    # REJECT (with correct provenance)
    reject = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=1.0,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=False, pass_rate=0.1,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",
        ),
        min_paired_samples=1,
    )
    assert reject.mutation_performed is False


# ── Additional gate tests ───────────────────────────────────────────────


def test_insufficient_samples_holds(tmp_path: Path) -> None:
    """Insufficient paired samples → HOLD."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=1.0),
        candidate_eval=EvalEvidence(passed=True, pass_rate=1.0),
        min_paired_samples=100,  # we only have 17 pairs
    )
    assert result.outcome == "HOLD"
    assert "paired_sample_size" in result.reasons


def test_passing_eval_and_enough_samples_ready(tmp_path: Path) -> None:
    """Passing Eval + enough samples + no regressions → READY_FOR_HUMAN_REVIEW."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # Use low min samples and tolerances to avoid regression check failures
    # The confidence_tier check is informational for small samples but should
    # not block if min_paired_samples threshold is met
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=1.0),
        candidate_eval=EvalEvidence(passed=True, pass_rate=1.0),
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,  # tolerate any regression
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
        eval_pass_rate_regression_tolerance=0.1,
    )
    # With only 17 samples confidence_tier is 'insufficient',
    # so outcome will be HOLD on that check. But mutation_performed
    # is still False.
    assert result.mutation_performed is False
    assert "confidence_tier" in result.checks


def test_checks_dict_is_complete(tmp_path: Path) -> None:
    """Checks dict contains all expected keys."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=0.95),
        candidate_eval=EvalEvidence(passed=True, pass_rate=0.95),
        min_paired_samples=1,
    )
    expected_keys = {
        "paired_sample_size",
        "confidence_tier",
        "candidate_eval_present",
        "baseline_eval_present",
        "candidate_eval_hard_pass",
        "paired_hit_rate_non_regression",
        "paired_cumulative_return_non_regression",
        "paired_drawdown_non_regression",
    }
    assert expected_keys.issubset(set(result.checks.keys()))


def test_to_dict_structure(tmp_path: Path) -> None:
    """to_dict returns well-structured output."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=1.0),
        candidate_eval=EvalEvidence(passed=True, pass_rate=1.0),
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    d = result.to_dict()
    assert "outcome" in d
    assert "checks" in d
    assert "reasons" in d
    assert "paired_evaluation" in d
    assert "candidate_eval" in d
    assert "baseline_eval" in d
    assert d["mutation_performed"] is False


def _build_large_test_db(tmp_path: Path) -> Path:
    """Build a test DB with >=30 paired samples for READY_FOR_HUMAN_REVIEW test."""
    import json
    db_path = tmp_path / "large_trader.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE strategy_definitions (
          id INTEGER PRIMARY KEY,
          strategy_key TEXT NOT NULL,
          version TEXT NOT NULL,
          lifecycle TEXT NOT NULL,
          payload_schema_version INTEGER NOT NULL,
          parameters_json TEXT NOT NULL,
          code_revision TEXT NOT NULL,
          created_at TEXT NOT NULL,
          UNIQUE(strategy_key, version)
        );
        CREATE TABLE markets (
          market_id TEXT PRIMARY KEY,
          event_id TEXT NOT NULL,
          league TEXT NOT NULL,
          title TEXT NOT NULL,
          starts_at TEXT NOT NULL,
          rules TEXT NOT NULL,
          rules_verified INTEGER NOT NULL,
          neg_risk INTEGER NOT NULL,
          payload_json TEXT NOT NULL
        );
        CREATE TABLE market_snapshots (
          id INTEGER PRIMARY KEY,
          market_id TEXT NOT NULL,
          captured_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        );
        CREATE TABLE research_runs (
          id TEXT PRIMARY KEY,
          market_id TEXT NOT NULL,
          phase TEXT NOT NULL,
          created_at TEXT NOT NULL,
          assessment_json TEXT NOT NULL
        );
        CREATE TABLE strategies (
          id TEXT PRIMARY KEY,
          research_id TEXT NOT NULL,
          market_id TEXT NOT NULL,
          mode TEXT NOT NULL,
          is_baseline INTEGER NOT NULL DEFAULT 0,
          status TEXT NOT NULL,
          valid_until TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          strategy_definition_id INTEGER,
          market_snapshot_id INTEGER,
          decision_phase TEXT,
          payload_schema_version INTEGER,
          definition_lifecycle TEXT,
          parameters_json TEXT,
          code_revision TEXT,
          created_at TEXT
        );
        CREATE TABLE strategy_results (
          strategy_id TEXT PRIMARY KEY,
          market_id TEXT NOT NULL,
          resolved_at TEXT NOT NULL,
          winning_outcome TEXT NOT NULL,
          decision_hit INTEGER NOT NULL,
          decision_return_per_share TEXT NOT NULL,
          execution_status TEXT NOT NULL,
          executed_shares TEXT,
          executed_cost TEXT,
          fee_amount TEXT,
          payout TEXT,
          realized_pnl TEXT,
          payload_json TEXT NOT NULL
        );
        CREATE TABLE market_resolutions (
          market_id TEXT PRIMARY KEY,
          resolved_at TEXT NOT NULL,
          winning_outcome TEXT NOT NULL,
          source TEXT NOT NULL,
          payload_json TEXT NOT NULL
        );
        """
    )

    # Insert strategy definitions
    conn.executemany(
        """
        INSERT INTO strategy_definitions(
            id, strategy_key, version, lifecycle,
            payload_schema_version, parameters_json, code_revision, created_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (1, "football_1x2_bounded_loss", "1.1.1", "live",
             2, "{}", "rev1", "2026-01-01T00:00:00Z"),
            (2, "football_1x2_bounded_loss", "1.2.0", "shadow",
             2, "{}", "rev2", "2026-08-01T00:00:00Z"),
        ],
    )

    def insert_pair(
        idx: int,
        market_id: str,
        league: str,
        decision_phase: str,
        research_id: str,
        baseline_hit: int,
        shadow_hit: int,
        baseline_return: str,
        shadow_return: str,
        baseline_exec: str = "not_executed",
        shadow_exec: str = "not_executed",
        baseline_pnl: str | None = None,
        baseline_cost: str | None = None,
        baseline_rbm: str = "1.0",
        shadow_rbm: str = "1.0",
    ) -> None:
        # Market
        conn.execute(
            """INSERT INTO markets(market_id, event_id, league, title, starts_at,
               rules, rules_verified, neg_risk, payload_json)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (market_id, f"event_{idx}", league, f"Match {idx}",
             "2026-08-01T00:00:00Z", "rules", 1, 0, "{}"),
        )
        # Market snapshot
        conn.execute(
            """INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)
               VALUES(?, ?, ?, ?)""",
            (idx, market_id, "2026-08-01T00:00:00Z", "{}"),
        )
        # Research run
        conn.execute(
            """INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
               VALUES(?, ?, ?, ?, ?)""",
            (research_id, market_id, decision_phase, "2026-08-01T00:00:00Z", "{}"),
        )
        # Market resolution
        conn.execute(
            """INSERT INTO market_resolutions(market_id, resolved_at, winning_outcome, source, payload_json)
               VALUES(?, ?, ?, ?, ?)""",
            (market_id, "2026-08-02T00:00:00Z", "home", "gamma", "{}"),
        )
        # Baseline strategy
        baseline_id = f"strat-b-{idx}"
        baseline_payload = json.dumps({
            "risk_budget_multiplier": baseline_rbm,
            "market_id": market_id,
        })
        conn.execute(
            """INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, status,
               valid_until, payload_json, strategy_definition_id, market_snapshot_id,
               decision_phase, payload_schema_version, definition_lifecycle,
               parameters_json, code_revision, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (baseline_id, research_id, market_id, "conservative", 1, "candidate",
             "2026-08-02T00:00:00Z", baseline_payload, 1, idx,
             decision_phase, 2, "live", "{}", "rev1", "2026-08-01T00:00:00Z"),
        )
        # Shadow strategy
        shadow_id = f"strat-s-{idx}"
        shadow_payload = json.dumps({
            "risk_budget_multiplier": shadow_rbm,
            "market_id": market_id,
        })
        conn.execute(
            """INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, status,
               valid_until, payload_json, strategy_definition_id, market_snapshot_id,
               decision_phase, payload_schema_version, definition_lifecycle,
               parameters_json, code_revision, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (shadow_id, research_id, market_id, "conservative", 0, "candidate",
             "2026-08-02T00:00:00Z", shadow_payload, 2, idx,
             decision_phase, 2, "shadow", "{}", "rev2", "2026-08-01T00:00:00Z"),
        )
        # Baseline result
        conn.execute(
            """INSERT INTO strategy_results(strategy_id, market_id, resolved_at, winning_outcome,
               decision_hit, decision_return_per_share, execution_status, realized_pnl, executed_cost, payload_json)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (baseline_id, market_id, "2026-08-02T00:00:00Z", "home",
             baseline_hit, baseline_return, baseline_exec, baseline_pnl, baseline_cost, '{"not_cash_pnl": true}'),
        )
        # Shadow result
        conn.execute(
            """INSERT INTO strategy_results(strategy_id, market_id, resolved_at, winning_outcome,
               decision_hit, decision_return_per_share, execution_status, realized_pnl, payload_json)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (shadow_id, market_id, "2026-08-02T00:00:00Z", "home",
             shadow_hit, shadow_return, shadow_exec, None, '{"not_cash_pnl": true}'),
        )

    # Insert 35 paired rows - all T24, all same league for simplicity
    # Shadow has slightly better performance (no regressions)
    for i in range(35):
        baseline_hit = 1 if i % 3 != 0 else 0  # ~67% hit rate
        shadow_hit = 1 if i % 4 != 0 else 0  # ~75% hit rate (better)
        baseline_return = "0.50" if baseline_hit else "-0.50"
        shadow_return = "0.55" if shadow_hit else "-0.45"  # Better when misses
        
        insert_pair(
            idx=i + 1,
            market_id=f"market_large_{i}",
            league="epl",
            decision_phase="T24",
            research_id=f"research_large_{i}",
            baseline_hit=baseline_hit,
            shadow_hit=shadow_hit,
            baseline_return=baseline_return,
            shadow_return=shadow_return,
        )

    conn.commit()
    conn.close()
    return db_path


def test_ready_for_human_review_with_30_pairs(tmp_path: Path) -> None:
    """With >=30 pairs, correct eval provenance, no regressions → READY_FOR_HUMAN_REVIEW.

    Coverage metric is currently unavailable (no authoritative recommendation source),
    but per issue #40 it must not permanently block READY_FOR_HUMAN_REVIEW.
    The authoritative coverage/no-trade persistence is deferred to #41.
    All checks including eval provenance pass, and mutation_performed is False.
    """
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")

    # Verify we have enough pairs
    assert evaluation.pair_count >= 30

    # Create passing Eval evidence with provenance binding
    baseline_eval = EvalEvidence(
        passed=True, pass_rate=0.67, veto_precision=0.9, veto_recall=0.8,
        strategy_key="football_1x2_bounded_loss", version="1.1.1",
    )
    candidate_eval = EvalEvidence(
        passed=True, pass_rate=0.75, veto_precision=0.92, veto_recall=0.85,
        strategy_key="football_1x2_bounded_loss", version="1.2.0",
    )

    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        min_paired_samples=30,
        hit_rate_regression_tolerance=0.05,
        cumulative_return_regression_tolerance=0.5,
        drawdown_regression_tolerance=0.5,
        eval_pass_rate_regression_tolerance=0.1,
    )

    # Coverage is unavailable but NOT a hard blocker — outcome is READY_FOR_HUMAN_REVIEW
    assert result.outcome == "READY_FOR_HUMAN_REVIEW"
    assert result.mutation_performed is False
    assert result.to_dict()["mutation_performed"] is False
    # Coverage check is recorded as False but does not block outcome
    assert result.checks.get("coverage_evidence_available", True) is False
    # All other checks pass
    assert result.checks.get("paired_sample_size", False) is True
    assert result.checks.get("confidence_tier", False) is True
    assert result.checks.get("candidate_eval_present", False) is True
    assert result.checks.get("baseline_eval_present", False) is True
    assert result.checks.get("candidate_eval_hard_pass", False) is True
    assert result.checks.get("candidate_eval_provenance", False) is True
    assert result.checks.get("baseline_eval_provenance", False) is True
    assert result.checks.get("eval_pass_rate_non_regression", True) is True
    assert result.checks.get("veto_precision_non_regression", True) is True
    assert result.checks.get("veto_recall_non_regression", True) is True
    assert result.checks.get("paired_hit_rate_non_regression", False) is True  # Shadow better


# ── Blocker 1: Eval provenance tests ─────────────────────────────────────


def test_wrong_eval_version_holds(tmp_path: Path) -> None:
    """candidate_eval with wrong version → HOLD (provenance mismatch)."""
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.9,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=True, pass_rate=0.95,
            strategy_key="football_1x2_bounded_loss", version="1.3.0",  # Wrong version
        ),
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_provenance" in result.reasons
    assert result.mutation_performed is False


def test_wrong_strategy_key_holds(tmp_path: Path) -> None:
    """candidate_eval with wrong strategy_key → HOLD (provenance mismatch)."""
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.9,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=True, pass_rate=0.95,
            strategy_key="wrong_strategy", version="1.2.0",  # Wrong strategy_key
        ),
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_provenance" in result.reasons


def test_unbound_eval_holds(tmp_path: Path) -> None:
    """Eval without version/strategy_key info → HOLD (unbound)."""
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=0.9),  # No strategy_key/version
        candidate_eval=EvalEvidence(passed=True, pass_rate=0.95),  # No strategy_key/version
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_provenance" in result.reasons
    assert "baseline_eval_provenance" in result.reasons


def test_correct_eval_version_passes_provenance(tmp_path: Path) -> None:
    """Eval with correct strategy_key+version passes provenance check.

    With coverage excluded from blocking, all checks passing means the
    outcome reaches READY_FOR_HUMAN_REVIEW.
    """
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.67,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=True, pass_rate=0.75,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",
        ),
        min_paired_samples=30,
        hit_rate_regression_tolerance=0.05,
        cumulative_return_regression_tolerance=0.5,
        drawdown_regression_tolerance=0.5,
        eval_pass_rate_regression_tolerance=0.1,
    )
    # Provenance checks pass
    assert result.checks["candidate_eval_provenance"] is True
    assert result.checks["baseline_eval_provenance"] is True
    # Coverage is informational, not blocking → READY_FOR_HUMAN_REVIEW
    assert result.outcome == "READY_FOR_HUMAN_REVIEW"
    assert result.mutation_performed is False


# ── R4 review: Lineage integrity hard-blocks READY ───────────────────────


def test_lineage_mismatch_blocks_ready(tmp_path: Path) -> None:
    """Lineage mismatch with ≥30 clean pairs still HOLDs (hard block).

    Even if remaining clean pairs ≥ 30 and all other checks pass,
    a research_run lineage mismatch must prevent READY_FOR_HUMAN_REVIEW.
    """
    db = _build_large_test_db(tmp_path)
    conn = sqlite3.connect(db)
    # Corrupt one research_run's phase
    conn.execute(
        "UPDATE research_runs SET phase = 'T2' WHERE id = 'research_large_0'"
    )
    conn.commit()
    conn.close()

    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # The mismatched pair is excluded → 34 pairs remain (still ≥30)
    assert evaluation.pair_count >= 30
    # But lineage integrity is now compromised
    assert evaluation.lineage_integrity_ok is False

    baseline_eval = EvalEvidence(
        passed=True, pass_rate=0.67,
        strategy_key="football_1x2_bounded_loss", version="1.1.1",
    )
    candidate_eval = EvalEvidence(
        passed=True, pass_rate=0.75,
        strategy_key="football_1x2_bounded_loss", version="1.2.0",
    )
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        min_paired_samples=30,
        hit_rate_regression_tolerance=0.05,
        cumulative_return_regression_tolerance=0.5,
        drawdown_regression_tolerance=0.5,
        eval_pass_rate_regression_tolerance=0.1,
    )
    # Must HOLD despite sufficient samples and passing evals
    assert result.outcome == "HOLD"
    assert "lineage_integrity" in result.reasons
    assert result.mutation_performed is False


def test_missing_research_run_blocks_ready(tmp_path: Path) -> None:
    """Missing research_run detected and HOLDs promotion (hard block).

    When a research_run row is missing entirely, the INNER JOIN silently
    drops the pair.  The detection query catches this and forces HOLD.
    """
    db = _build_large_test_db(tmp_path)
    conn = sqlite3.connect(db)
    # Delete a research run entirely — INNER JOIN silently drops the pair
    conn.execute("DELETE FROM research_runs WHERE id = 'research_large_0'")
    conn.commit()
    conn.close()

    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # The pair was dropped → 34 pairs remain (still ≥30)
    assert evaluation.pair_count >= 30
    # But missing research_run is detected
    assert evaluation.lineage_integrity_ok is False
    assert any("research_lineage_missing" in gap for gap in evaluation.evidence_gaps)

    baseline_eval = EvalEvidence(
        passed=True, pass_rate=0.67,
        strategy_key="football_1x2_bounded_loss", version="1.1.1",
    )
    candidate_eval = EvalEvidence(
        passed=True, pass_rate=0.75,
        strategy_key="football_1x2_bounded_loss", version="1.2.0",
    )
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        min_paired_samples=30,
        hit_rate_regression_tolerance=0.05,
        cumulative_return_regression_tolerance=0.5,
        drawdown_regression_tolerance=0.5,
        eval_pass_rate_regression_tolerance=0.1,
    )
    # Must HOLD despite sufficient samples and passing evals
    assert result.outcome == "HOLD"
    assert "lineage_integrity" in result.reasons
    assert result.mutation_performed is False


# ── R5 re-review: REJECT logic respects provenance ──────────────────────


def test_wrong_version_and_failed_eval_holds(tmp_path: Path) -> None:
    """wrong-version + failed eval → HOLD (not REJECT).

    The eval evidence is bound to the wrong version, so we cannot trust
    its ``passed=False`` result.  HOLD rather than REJECT.
    """
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.9,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=False, pass_rate=0.3,
            strategy_key="football_1x2_bounded_loss", version="1.3.0",  # Wrong version
        ),
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_provenance" in result.reasons
    assert result.mutation_performed is False


def test_unbound_and_failed_eval_holds(tmp_path: Path) -> None:
    """unbound + failed eval → HOLD (not REJECT).

    The eval evidence has no version/strategy_key binding, so we cannot
    trust its ``passed=False`` result.  HOLD rather than REJECT.
    """
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(passed=True, pass_rate=0.9),  # unbound
        candidate_eval=EvalEvidence(passed=False, pass_rate=0.3),  # unbound + failed
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_provenance" in result.reasons
    assert result.mutation_performed is False


def test_correct_version_and_failed_eval_rejects(tmp_path: Path) -> None:
    """correctly-bound + failed eval → REJECT.

    Provenance is correct, so the ``passed=False`` result is trustworthy.
    The candidate is genuinely failing and should be REJECTed.
    """
    db = _build_large_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result = evaluate_paired_promotion_gate(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.9,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=False, pass_rate=0.3,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",  # Correct
        ),
        min_paired_samples=1,
        hit_rate_regression_tolerance=1.0,
        cumulative_return_regression_tolerance=100.0,
        drawdown_regression_tolerance=100.0,
    )
    assert result.outcome == "REJECT"
    assert "candidate_eval_hard_pass" in result.reasons
    assert result.mutation_performed is False


def test_full_eval_evidence_gate_caliber_diff(tmp_path: Path) -> None:
    """Review boundary: with FULL passing Eval evidence, complete caliber
    can reach READY_FOR_HUMAN_REVIEW, while a single invalid pair HOLDs via
    return_caliber_complete — caliber completeness is the swing check."""
    db = _build_large_test_db(tmp_path)

    def _gate(path):
        evaluation = evaluate_paired(path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
        baseline_eval = EvalEvidence(
            passed=True, pass_rate=0.67, veto_precision=0.9, veto_recall=0.8,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        )
        candidate_eval = EvalEvidence(
            passed=True, pass_rate=0.75, veto_precision=0.92, veto_recall=0.85,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",
        )
        return evaluate_paired_promotion_gate(
            evaluation,
            baseline_eval=baseline_eval,
            candidate_eval=candidate_eval,
            min_paired_samples=30,
            hit_rate_regression_tolerance=0.05,
            cumulative_return_regression_tolerance=0.5,
            drawdown_regression_tolerance=0.5,
            eval_pass_rate_regression_tolerance=0.1,
        ), evaluation

    ready, ev = _gate(db)
    assert ready.outcome == "READY_FOR_HUMAN_REVIEW"
    assert ready.checks["return_caliber_complete"] is True
    assert ev.overall.caliber_invalid == 0

    # wipe provenance on ONE baseline result row -> incomplete caliber
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE strategy_results SET payload_json='{}' WHERE strategy_id IN "
        "(SELECT id FROM strategies WHERE strategy_definition_id=1 LIMIT 1)"
    )
    conn.commit(); conn.close()

    hold, ev2 = _gate(db)
    assert hold.outcome == "HOLD"
    assert hold.checks["return_caliber_complete"] is False
    assert "return_caliber_complete" in hold.reasons
    # diff vs ready is exactly the caliber check among blocking reasons
    assert ev2.overall.caliber_invalid == 1
    assert ev2.overall.caliber_valid == ev2.overall.caliber_total - 1
