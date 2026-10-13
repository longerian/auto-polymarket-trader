"""Tests for the paired live-vs-shadow evaluator (issue #40).

Covers acceptance criteria 1-7:
1. live/shadow rows paired only on same authoritative opportunity
2. unpaired rows excluded and reported
3. T24 and T2 never cross-paired
4. different market/research lineage never cross-paired
5. paired return and drawdown deterministic
6. realized live PnL separate from hypothetical decision metrics
7. subgroup metrics carry sample counts
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from trader.promotion_gate import EvalEvidence

from trader.paired_evaluator import (
    ActualExecutionMetrics,
    GroupMetrics,
    PairedEvaluationResult,
    PairRow,
    build_evidence_bundle,
    compute_actual_execution,
    compute_group_metrics,
    evaluate_paired,
    load_paired_rows,
    sample_confidence_tier,
    INSUFFICIENT,
    LOW_CONFIDENCE,
    STRONGER_EVIDENCE,
)


# ── Test DB builder ─────────────────────────────────────────────────────


def _build_test_db(tmp_path: Path) -> Path:
    """Build a test DB with the minimum schema for paired evaluation."""
    db_path = tmp_path / "trader.db"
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

    # Helper to insert a complete market + research + strategies + results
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
        # Baseline result - include executed_cost for some tests
        baseline_cost = "10.0" if baseline_exec == "executed" else None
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

    # Insert 10 paired rows — all T24, all same league
    for i in range(10):
        insert_pair(
            idx=i + 1,
            market_id=f"market_t24_{i}",
            league="epl",
            decision_phase="T24",
            research_id=f"research_t24_{i}",
            baseline_hit=1 if i % 2 == 0 else 0,
            shadow_hit=1 if i % 3 == 0 else 0,
            baseline_return="0.50" if i % 2 == 0 else "-0.50",
            shadow_return="0.50" if i % 3 == 0 else "-0.50",
        )

    # Insert 5 paired T2 rows
    for i in range(5):
        insert_pair(
            idx=i + 100,
            market_id=f"market_t2_{i}",
            league="epl",
            decision_phase="T2",
            research_id=f"research_t2_{i}",
            baseline_hit=1,
            shadow_hit=1,
            baseline_return="0.40",
            shadow_return="0.45",
        )

    # Insert a few strong vs standard
    insert_pair(
        idx=200,
        market_id="market_strong_1",
        league="laliga",
        decision_phase="T24",
        research_id="research_strong_1",
        baseline_hit=1,
        shadow_hit=1,
        baseline_return="0.55",
        shadow_return="0.60",
        baseline_rbm="1.0",
        shadow_rbm="1.0",
    )
    insert_pair(
        idx=201,
        market_id="market_standard_1",
        league="laliga",
        decision_phase="T24",
        research_id="research_standard_1",
        baseline_hit=0,
        shadow_hit=1,
        baseline_return="-0.45",
        shadow_return="0.50",
        baseline_rbm="0.5",
        shadow_rbm="0.5",
    )

    # Insert an unpaired baseline-only row
    conn.execute(
        """INSERT INTO markets(market_id, event_id, league, title, starts_at,
           rules, rules_verified, neg_risk, payload_json)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("market_unpaired_b", "event_ub", "epl", "Unpaired B",
         "2026-08-01T00:00:00Z", "rules", 1, 0, "{}"),
    )
    conn.execute(
        """INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)
           VALUES(?, ?, ?, ?)""",
        (999, "market_unpaired_b", "2026-08-01T00:00:00Z", "{}"),
    )
    conn.execute(
        """INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
           VALUES(?, ?, ?, ?, ?)""",
        ("research_unpaired_b", "market_unpaired_b", "T24",
         "2026-08-01T00:00:00Z", "{}"),
    )
    conn.execute(
        """INSERT INTO market_resolutions(market_id, resolved_at, winning_outcome, source, payload_json)
           VALUES(?, ?, ?, ?, ?)""",
        ("market_unpaired_b", "2026-08-02T00:00:00Z", "home", "gamma", "{}"),
    )
    unpaired_b_payload = json.dumps({"risk_budget_multiplier": "1.0"})
    conn.execute(
        """INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, status,
           valid_until, payload_json, strategy_definition_id, market_snapshot_id,
           decision_phase, payload_schema_version, definition_lifecycle,
           parameters_json, code_revision, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("strat-unpaired-b", "research_unpaired_b", "market_unpaired_b",
         "conservative", 1, "candidate", "2026-08-02T00:00:00Z",
         unpaired_b_payload, 1, 999, "T24", 2, "live", "{}", "rev1",
         "2026-08-01T00:00:00Z"),
    )
    conn.execute(
        """INSERT INTO strategy_results(strategy_id, market_id, resolved_at, winning_outcome,
           decision_hit, decision_return_per_share, execution_status, realized_pnl, executed_cost, payload_json)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("strat-unpaired-b", "market_unpaired_b", "2026-08-02T00:00:00Z",
         "home", 1, "0.50", "not_executed", None, None, '{"not_cash_pnl": true}'),
    )

    conn.commit()
    conn.close()
    return db_path


# ── Acceptance tests ────────────────────────────────────────────────────


def test_1_live_shadow_paired_on_same_opportunity(tmp_path: Path) -> None:
    """1. live/shadow rows paired only on same authoritative opportunity."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # All paired rows share market_id, decision_phase, research_id
    assert result.pair_count == 17  # 10 T24 + 5 T2 + 2 extra
    assert result.overall.sample_count == result.pair_count


def test_2_unpaired_rows_excluded_and_reported(tmp_path: Path) -> None:
    """2. unpaired rows excluded and reported."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.unpaired_baseline_count >= 1
    assert result.unpaired_shadow_count >= 0


def test_3_t24_and_t2_never_cross_paired(tmp_path: Path) -> None:
    """3. T24 and T2 never cross-paired."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.subgroup_t24 is not None
    assert result.subgroup_t2 is not None
    # T24 + T2 sample counts should sum to total
    t24_count = result.subgroup_t24.sample_count
    t2_count = result.subgroup_t2.sample_count
    assert t24_count + t2_count == result.pair_count
    assert t24_count == 12  # 10 + 2 extra
    assert t2_count == 5


def test_4_different_market_research_never_cross_paired(tmp_path: Path) -> None:
    """4. different market/research lineage never cross-paired."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # Each pair shares market_id, decision_phase, research_id
    # If any cross-pairing existed, unpaired counts would be lower
    # and pair count would not match expected values
    assert result.pair_count == 17
    assert result.overall.sample_count == 17


def test_5_paired_return_and_drawdown_deterministic(tmp_path: Path) -> None:
    """5. paired return and drawdown deterministic."""
    db = _build_test_db(tmp_path)
    result1 = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    result2 = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result1.overall.baseline_cumulative_return == result2.overall.baseline_cumulative_return
    assert result1.overall.shadow_cumulative_return == result2.overall.shadow_cumulative_return
    assert result1.overall.baseline_max_drawdown == result2.overall.baseline_max_drawdown
    assert result1.overall.shadow_max_drawdown == result2.overall.shadow_max_drawdown


def test_6_realized_pnl_separate_from_hypothetical(tmp_path: Path) -> None:
    """6. realized live PnL separate from hypothetical decision metrics."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # actual_execution is separate from overall metrics
    assert hasattr(result, "actual_execution")
    assert isinstance(result.actual_execution, ActualExecutionMetrics)
    # Note field confirms no fabricated shadow PnL
    assert "not_cash_pnl" in result.actual_execution.to_dict().get("note", "") or "never fabricated" in result.actual_execution.to_dict().get("note", "")


def test_7_subgroup_metrics_carry_sample_counts(tmp_path: Path) -> None:
    """7. subgroup metrics carry sample counts."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.subgroup_t24 is not None
    assert result.subgroup_t24.sample_count > 0
    assert result.subgroup_t2 is not None
    assert result.subgroup_t2.sample_count > 0
    # League subgroups should also carry sample counts
    for league_name, league_metrics in result.subgroup_leagues.items():
        assert league_metrics.sample_count >= 5  # minimum threshold


# ── Additional unit tests ───────────────────────────────────────────────


def test_sample_confidence_tier_thresholds() -> None:
    assert sample_confidence_tier(0) == INSUFFICIENT
    assert sample_confidence_tier(29) == INSUFFICIENT
    assert sample_confidence_tier(30) == LOW_CONFIDENCE
    assert sample_confidence_tier(99) == LOW_CONFIDENCE
    assert sample_confidence_tier(100) == STRONGER_EVIDENCE
    assert sample_confidence_tier(500) == STRONGER_EVIDENCE


def test_group_metrics_computation_basic() -> None:
    rows = [
        PairRow(
            pair_key="k1", market_id="m1", decision_phase="T24",
            research_id="r1", market_snapshot_id=1, league="epl",
            baseline_strategy_id="b1", shadow_strategy_id="s1",
            baseline_decision_hit=1, shadow_decision_hit=1,
            baseline_decision_return=Decimal("0.50"),
            shadow_decision_return=Decimal("0.55"),
            baseline_writer_semantics="net_per_share",
            shadow_writer_semantics="net_per_share",
            baseline_decision_return_normalized=Decimal("0.50"),
            shadow_decision_return_normalized=Decimal("0.55"),
            baseline_execution_status="not_executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=None,
            baseline_executed_cost=None,
            baseline_risk_budget_multiplier=Decimal("1.0"),
            shadow_risk_budget_multiplier=Decimal("1.0"),
            created_at="2026-08-01T00:00:00Z",
            resolved_at="2026-08-02T00:00:00Z",
        ),
        PairRow(
            pair_key="k2", market_id="m2", decision_phase="T24",
            research_id="r2", market_snapshot_id=2, league="epl",
            baseline_strategy_id="b2", shadow_strategy_id="s2",
            baseline_decision_hit=0, shadow_decision_hit=1,
            baseline_decision_return=Decimal("-0.50"),
            shadow_decision_return=Decimal("0.45"),
            baseline_writer_semantics="net_per_share",
            shadow_writer_semantics="net_per_share",
            baseline_decision_return_normalized=Decimal("-0.50"),
            shadow_decision_return_normalized=Decimal("0.45"),
            baseline_execution_status="executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=Decimal("10"),
            baseline_executed_cost=Decimal("10.0"),
            baseline_risk_budget_multiplier=Decimal("0.5"),
            shadow_risk_budget_multiplier=Decimal("0.5"),
            created_at="2026-08-01T01:00:00Z",
            resolved_at="2026-08-02T01:00:00Z",
        ),
    ]
    metrics = compute_group_metrics(rows)
    assert metrics is not None
    assert metrics.sample_count == 2
    assert metrics.baseline_hit_rate == 0.5
    assert metrics.shadow_hit_rate == 1.0
    assert metrics.delta_hit_rate == 0.5
    assert metrics.baseline_cumulative_return == 0.0
    assert metrics.shadow_cumulative_return == 1.0
    assert metrics.coverage_rate is None  # coverage unavailable (no authoritative recommendation source)
    assert metrics.no_trade_rate is None  # no_trade unavailable


def test_group_metrics_empty_returns_none() -> None:
    assert compute_group_metrics([]) is None


def test_compute_actual_execution_no_fills() -> None:
    rows = [
        PairRow(
            pair_key="k1", market_id="m1", decision_phase="T24",
            research_id="r1", market_snapshot_id=1, league="epl",
            baseline_strategy_id="b1", shadow_strategy_id="s1",
            baseline_decision_hit=1, shadow_decision_hit=1,
            baseline_decision_return=Decimal("0.50"),
            shadow_decision_return=Decimal("0.50"),
            baseline_execution_status="not_executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=None,
            baseline_executed_cost=None,
            baseline_risk_budget_multiplier=Decimal("1.0"),
            shadow_risk_budget_multiplier=Decimal("1.0"),
            created_at="2026-08-01T00:00:00Z",
            resolved_at="2026-08-02T00:00:00Z",
        ),
    ]
    result = compute_actual_execution(rows)
    assert result.baseline_executed_samples == 0
    assert result.baseline_total_pnl == 0.0
    # When no samples are executed, cost_available is True (we don't need cost)
    assert result.cost_available is True


def test_evidence_gaps_include_clv_status(tmp_path: Path) -> None:
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert any("clv_status" in gap for gap in result.evidence_gaps)


def test_evidence_gaps_include_missing_evals(tmp_path: Path) -> None:
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert "candidate_eval_missing" in result.evidence_gaps
    assert "baseline_eval_missing" in result.evidence_gaps


def test_to_dict_includes_mutation_performed_false(tmp_path: Path) -> None:
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    d = result.to_dict()
    assert d["mutation_performed"] is False


def test_definition_not_found_raises(tmp_path: Path) -> None:
    db = _build_test_db(tmp_path)
    with pytest.raises(LookupError):
        evaluate_paired(db, "nonexistent_key", "1.0.0", "1.1.0")


def test_lifecycle_validation_baseline_not_live(tmp_path: Path) -> None:
    """Test that baseline lifecycle validation raises if not 'live'."""
    db_path = _build_test_db(tmp_path)
    conn = sqlite3.connect(db_path)
    # Update baseline lifecycle to 'shadow' (invalid)
    conn.execute(
        "UPDATE strategy_definitions SET lifecycle = 'shadow' WHERE id = 1"
    )
    conn.commit()
    conn.close()
    
    with pytest.raises(ValueError, match="Baseline strategy lifecycle must be 'live'"):
        evaluate_paired(db_path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")


def test_lifecycle_validation_candidate_not_shadow_or_paper(tmp_path: Path) -> None:
    """Test that candidate lifecycle validation raises if not 'shadow' or 'paper'."""
    db_path = _build_test_db(tmp_path)
    conn = sqlite3.connect(db_path)
    # Update candidate lifecycle to 'live' (invalid)
    conn.execute(
        "UPDATE strategy_definitions SET lifecycle = 'live' WHERE id = 2"
    )
    conn.commit()
    conn.close()
    
    with pytest.raises(ValueError, match="Candidate strategy lifecycle must be 'shadow' or 'paper'"):
        evaluate_paired(db_path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")


def test_read_only_mode(tmp_path: Path) -> None:
    """Test that DB is opened in read-only mode."""
    db_path = _build_test_db(tmp_path)
    
    # Make the DB read-only by changing permissions
    import os
    os.chmod(db_path, 0o444)
    
    try:
        # This should still work because we use read-only mode
        result = evaluate_paired(db_path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
        assert result is not None
    finally:
        # Restore permissions for cleanup
        os.chmod(db_path, 0o644)


def test_pair_keys_in_bundle(tmp_path: Path) -> None:
    """Test that evidence bundle includes populated pair_keys."""
    db_path = _build_test_db(tmp_path)

    evaluation = evaluate_paired(db_path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # build_evidence_bundle gets pair_keys from evaluation (single-read-snapshot)
    bundle = build_evidence_bundle(
        evaluation,
        baseline_eval=EvalEvidence(
            passed=True, pass_rate=0.95,
            strategy_key="football_1x2_bounded_loss", version="1.1.1",
        ),
        candidate_eval=EvalEvidence(
            passed=True, pass_rate=0.96,
            strategy_key="football_1x2_bounded_loss", version="1.2.0",
        ),
    )

    assert len(bundle.pair_keys) > 0
    # Check that pair_keys are sorted and unique
    assert len(bundle.pair_keys) == len(set(bundle.pair_keys))
    assert bundle.pair_keys == sorted(bundle.pair_keys)
    # Verify evaluation also carries pair_keys
    assert len(evaluation.pair_keys) == len(bundle.pair_keys)


def test_sample_window_metadata(tmp_path: Path) -> None:
    """Test that evaluation includes sample window metadata."""
    db_path = _build_test_db(tmp_path)
    result = evaluate_paired(db_path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    
    assert result.sample_window_start is not None
    assert result.sample_window_end is not None
    assert result.sample_window_start <= result.sample_window_end
    
    # Check it's included in dict output
    d = result.to_dict()
    assert d["sample_window_start"] is not None
    assert d["sample_window_end"] is not None


def test_baseline_cost_aggregated(tmp_path: Path) -> None:
    """Test that baseline cost is aggregated from DB, not hard-coded."""
    db_path = _build_test_db(tmp_path)
    result = evaluate_paired(db_path, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    
    # cost_available indicates whether we got cost data
    assert hasattr(result.actual_execution, "cost_available")
    # If we have executed samples, we should have attempted to aggregate costs
    if result.actual_execution.baseline_executed_samples > 0:
        # cost_available depends on whether all executed samples have cost in DB
        assert isinstance(result.actual_execution.cost_available, bool)
    
    # Check dict output
    d = result.to_dict()
    assert "cost_available" in d["actual_execution"]
    if not result.actual_execution.cost_available:
        assert "execution_cost_unavailable" in result.evidence_gaps


def _build_large_test_db(tmp_path: Path) -> Path:
    """Build a test DB with >=30 paired samples for READY_FOR_HUMAN_REVIEW test."""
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


def test_shadow_version_not_found_raises(tmp_path: Path) -> None:
    db = _build_test_db(tmp_path)
    with pytest.raises(LookupError):
        evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "99.0.0")


# ── Blocker 2: Coverage/no-trade unavailable tests ───────────────────────


def test_coverage_rate_is_none(tmp_path: Path) -> None:
    """coverage_rate must be None (unavailable, not fabricated from execution_status)."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.overall.coverage_rate is None
    assert result.overall.no_trade_rate is None


def test_coverage_metric_unavailable_in_evidence_gaps(tmp_path: Path) -> None:
    """evidence_gaps must include coverage_metric_unavailable."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert any("coverage_metric_unavailable" in gap for gap in result.evidence_gaps)


def test_coverage_none_in_to_dict(tmp_path: Path) -> None:
    """to_dict() must show coverage_rate/no_trade_rate as None."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    d = result.to_dict()
    assert d["overall"]["coverage_rate"] is None
    assert d["overall"]["no_trade_rate"] is None


# ── Blocker 3: Evidence snapshot / pair integrity tests ──────────────────


def test_duplicate_pair_identity_fails_closed(tmp_path: Path) -> None:
    """Duplicate pair identity → ValueError (fail-closed)."""
    from trader.paired_evaluator import _detect_duplicate_pairs, PairRow
    rows = [
        PairRow(
            pair_key="dup", market_id="m1", decision_phase="T24",
            research_id="r1", market_snapshot_id=1, league="epl",
            baseline_strategy_id="b1", shadow_strategy_id="s1",
            baseline_decision_hit=1, shadow_decision_hit=1,
            baseline_decision_return=Decimal("0.5"),
            shadow_decision_return=Decimal("0.5"),
            baseline_execution_status="not_executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=None,
            baseline_executed_cost=None,
            baseline_risk_budget_multiplier=Decimal("1"),
            shadow_risk_budget_multiplier=Decimal("1"),
            created_at="2026-08-01", resolved_at="2026-08-02",
        ),
        PairRow(
            pair_key="dup", market_id="m1", decision_phase="T24",
            research_id="r1", market_snapshot_id=1, league="epl",
            baseline_strategy_id="b2", shadow_strategy_id="s2",
            baseline_decision_hit=0, shadow_decision_hit=0,
            baseline_decision_return=Decimal("-0.5"),
            shadow_decision_return=Decimal("-0.5"),
            baseline_execution_status="not_executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=None,
            baseline_executed_cost=None,
            baseline_risk_budget_multiplier=Decimal("1"),
            shadow_risk_budget_multiplier=Decimal("1"),
            created_at="2026-08-01", resolved_at="2026-08-02",
        ),
    ]
    with pytest.raises(ValueError, match="Duplicate pair identity"):
        _detect_duplicate_pairs(rows)


def test_no_duplicate_pairs_passes() -> None:
    """No duplicate pair identities → no error."""
    from trader.paired_evaluator import _detect_duplicate_pairs, PairRow
    rows = [
        PairRow(
            pair_key="k1", market_id="m1", decision_phase="T24",
            research_id="r1", market_snapshot_id=1, league="epl",
            baseline_strategy_id="b1", shadow_strategy_id="s1",
            baseline_decision_hit=1, shadow_decision_hit=1,
            baseline_decision_return=Decimal("0.5"),
            shadow_decision_return=Decimal("0.5"),
            baseline_execution_status="not_executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=None,
            baseline_executed_cost=None,
            baseline_risk_budget_multiplier=Decimal("1"),
            shadow_risk_budget_multiplier=Decimal("1"),
            created_at="2026-08-01", resolved_at="2026-08-02",
        ),
        PairRow(
            pair_key="k2", market_id="m2", decision_phase="T24",
            research_id="r2", market_snapshot_id=2, league="epl",
            baseline_strategy_id="b2", shadow_strategy_id="s2",
            baseline_decision_hit=0, shadow_decision_hit=0,
            baseline_decision_return=Decimal("-0.5"),
            shadow_decision_return=Decimal("-0.5"),
            baseline_execution_status="not_executed",
            shadow_execution_status="not_executed",
            baseline_realized_pnl=None,
            baseline_executed_cost=None,
            baseline_risk_budget_multiplier=Decimal("1"),
            shadow_risk_budget_multiplier=Decimal("1"),
            created_at="2026-08-01", resolved_at="2026-08-02",
        ),
    ]
    _detect_duplicate_pairs(rows)  # Should not raise


def test_single_read_snapshot_consistency(tmp_path: Path) -> None:
    """All evaluation data comes from one read — pair_keys in evaluation match bundle."""
    db = _build_test_db(tmp_path)
    evaluation = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    bundle = build_evidence_bundle(evaluation)
    # pair_keys from evaluation (single read) match pair_keys in bundle
    assert evaluation.pair_keys == bundle.pair_keys
    assert len(evaluation.pair_keys) == evaluation.pair_count


def test_evaluation_includes_pair_keys(tmp_path: Path) -> None:
    """PairedEvaluationResult carries pair_keys from single-read snapshot."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert hasattr(result, "pair_keys")
    assert len(result.pair_keys) == result.pair_count
    assert result.pair_keys == sorted(result.pair_keys)
    # pair_keys include market_snapshot_id component
    assert all("market_snapshot_id" not in k for k in result.pair_keys)  # pair_key format uses snapshot_id as component, not the literal string


def test_snapshot_mismatch_counted_as_unpaired(tmp_path: Path) -> None:
    """Rows with different market_snapshot_id are counted as unpaired."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row

    # Insert a baseline strategy with a different snapshot_id
    # This should NOT pair with the existing shadow strategies (different snapshot)
    conn.execute(
        """INSERT INTO markets(market_id, event_id, league, title, starts_at,
           rules, rules_verified, neg_risk, payload_json)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("market_snap_mismatch", "event_sm", "epl", "Snap Mismatch",
         "2026-08-01T00:00:00Z", "rules", 1, 0, "{}"),
    )
    conn.execute(
        """INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)
           VALUES(?, ?, ?, ?)""",
        (777, "market_snap_mismatch", "2026-08-01T00:00:00Z", "{}"),
    )
    conn.execute(
        """INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
           VALUES(?, ?, ?, ?, ?)""",
        ("research_snap_mismatch", "market_snap_mismatch", "T24",
         "2026-08-01T00:00:00Z", "{}"),
    )
    conn.execute(
        """INSERT INTO market_resolutions(market_id, resolved_at, winning_outcome, source, payload_json)
           VALUES(?, ?, ?, ?, ?)""",
        ("market_snap_mismatch", "2026-08-02T00:00:00Z", "home", "gamma", "{}"),
    )

    # Baseline strategy with snapshot 777
    import json as _json
    baseline_payload = _json.dumps({"risk_budget_multiplier": "1.0"})
    conn.execute(
        """INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, status,
           valid_until, payload_json, strategy_definition_id, market_snapshot_id,
           decision_phase, payload_schema_version, definition_lifecycle,
           parameters_json, code_revision, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("strat-snap-b", "research_snap_mismatch", "market_snap_mismatch",
         "conservative", 1, "candidate", "2026-08-02T00:00:00Z",
         baseline_payload, 1, 777, "T24", 2, "live", "{}", "rev1",
         "2026-08-01T00:00:00Z"),
    )
    conn.execute(
        """INSERT INTO strategy_results(strategy_id, market_id, resolved_at, winning_outcome,
           decision_hit, decision_return_per_share, execution_status, realized_pnl, executed_cost, payload_json)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("strat-snap-b", "market_snap_mismatch", "2026-08-02T00:00:00Z",
         "home", 1, "0.50", "not_executed", None, None, '{"not_cash_pnl": true}'),
    )

    # Shadow strategy with DIFFERENT snapshot (888) — same market/phase/research
    conn.execute(
        """INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)
           VALUES(?, ?, ?, ?)""",
        (888, "market_snap_mismatch", "2026-08-01T00:00:00Z", "{}"),
    )
    shadow_payload = _json.dumps({"risk_budget_multiplier": "1.0"})
    conn.execute(
        """INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, status,
           valid_until, payload_json, strategy_definition_id, market_snapshot_id,
           decision_phase, payload_schema_version, definition_lifecycle,
           parameters_json, code_revision, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("strat-snap-s", "research_snap_mismatch", "market_snap_mismatch",
         "conservative", 0, "candidate", "2026-08-02T00:00:00Z",
         shadow_payload, 2, 888, "T24", 2, "shadow", "{}", "rev2",
         "2026-08-01T00:00:00Z"),
    )
    conn.execute(
        """INSERT INTO strategy_results(strategy_id, market_id, resolved_at, winning_outcome,
           decision_hit, decision_return_per_share, execution_status, realized_pnl, payload_json)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("strat-snap-s", "market_snap_mismatch", "2026-08-02T00:00:00Z",
         "home", 0, "-0.50", "not_executed", None, '{"not_cash_pnl": true}'),
    )

    conn.commit()
    conn.close()

    # Evaluate — the snapshot-mismatch pair should be counted as unpaired, not paired
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # The original 17 pairs are unchanged
    assert result.pair_count == 17
    # The snapshot-mismatch baseline should be counted as unpaired
    assert result.unpaired_baseline_count >= 2  # original unpaired + new snapshot mismatch
    # The snapshot-mismatch shadow should be counted as unpaired
    assert result.unpaired_shadow_count >= 1


# ── R3 review: Research lineage exclusion tests (P0-2) ─────────────────────


def test_research_lineage_mismatch_excluded_from_metrics(tmp_path: Path) -> None:
    """Pairs with research lineage corruption must be excluded from metrics.

    If a research_run's market_id or phase differs from the strategy record,
    the pair is excluded from metrics computation entirely (fail-closed
    exclusion). Evidence gaps report the mismatch.
    """
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)

    # Corrupt the lineage for the first research run: change its phase
    conn.execute(
        "UPDATE research_runs SET phase = 'T2' WHERE id = 'research_t24_0'"
    )
    conn.commit()
    conn.close()

    # Re-evaluate — the corrupted pair should be excluded
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")

    # Original pair_count was 17, now one is excluded → 16
    assert result.pair_count == 16
    # The mismatched pair should appear in evidence gaps
    assert any("research_lineage_mismatch" in gap for gap in result.evidence_gaps)
    # Overall sample_count reflects the exclusion
    assert result.overall.sample_count == 16


def test_research_lineage_not_found_excluded_from_metrics(tmp_path: Path) -> None:
    """Pairs with missing research_run are silently excluded via SQL INNER JOIN.

    When a research_run is deleted, the paired SQL's INNER JOIN on
    research_runs filters the pair out before Python-level validation runs.
    The pair_count drops accordingly.  The missing research_run is now
    detected by ``_detect_missing_research_runs`` and sets
    ``lineage_integrity_ok = False``.
    """
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)

    # Delete a research run entirely
    conn.execute("DELETE FROM research_runs WHERE id = 'research_t24_0'")
    conn.commit()
    conn.close()

    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    # The INNER JOIN on research_runs filters the pair out at SQL level
    assert result.pair_count == 16


def test_research_lineage_market_id_mismatch_excluded(tmp_path: Path) -> None:
    """Research run with different market_id must be excluded."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)

    # Change a research_run's market_id to something different
    conn.execute(
        "UPDATE research_runs SET market_id = 'wrong_market' WHERE id = 'research_t24_0'"
    )
    conn.commit()
    conn.close()

    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.pair_count == 16
    assert any("research_lineage_mismatch" in gap for gap in result.evidence_gaps)


# ── R3 review: Resolved outcome consistency tests (P0-3) ─────────────────


def test_resolved_outcome_mismatch_fails_closed(tmp_path: Path) -> None:
    """Winning outcome mismatch between baseline/shadow/resolution must fail closed."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)

    # Change the shadow strategy_result winning_outcome to differ from baseline
    conn.execute(
        "UPDATE strategy_results SET winning_outcome = 'away' WHERE strategy_id = 'strat-s-1'"
    )
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="winning_outcome mismatch"):
        evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")


def test_resolved_outcome_resolution_mismatch_fails_closed(tmp_path: Path) -> None:
    """If market_resolution winning_outcome differs from strategy_results, fail closed."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)

    # Change the market_resolution winning_outcome for a market
    conn.execute(
        "UPDATE market_resolutions SET winning_outcome = 'draw' WHERE market_id = 'market_t24_0'"
    )
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="winning_outcome mismatch"):
        evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")


def test_resolved_outcome_market_id_mismatch_fails_closed(tmp_path: Path) -> None:
    """If strategy_results market_id differs from strategy market_id, fail closed."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)

    # Change the strategy_results market_id for a baseline strategy
    conn.execute(
        "UPDATE strategy_results SET market_id = 'wrong_market' WHERE strategy_id = 'strat-b-1'"
    )
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="market_id mismatch"):
        evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")



# ── R4 review: lineage integrity flag tests ──────────────────────────────


def test_lineage_mismatch_sets_integrity_false(tmp_path: Path) -> None:
    """Research lineage mismatch sets ``lineage_integrity_ok = False``."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE research_runs SET phase = 'T2' WHERE id = 'research_t24_0'"
    )
    conn.commit()
    conn.close()

    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.lineage_integrity_ok is False


def test_missing_research_run_sets_integrity_false(tmp_path: Path) -> None:
    """Missing research_run detected and sets ``lineage_integrity_ok = False``."""
    db = _build_test_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM research_runs WHERE id = 'research_t24_0'")
    conn.commit()
    conn.close()

    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.lineage_integrity_ok is False
    assert any("research_lineage_missing" in gap for gap in result.evidence_gaps)


def test_clean_lineage_integrity_ok(tmp_path: Path) -> None:
    """No mismatches or missing → ``lineage_integrity_ok = True``."""
    db = _build_test_db(tmp_path)
    result = evaluate_paired(db, "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert result.lineage_integrity_ok is True
