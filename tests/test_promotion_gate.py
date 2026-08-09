import sqlite3

from trader.promotion_gate import (
    EvalEvidence,
    evaluate_promotion_gate,
    load_strategy_performance,
)


def _db(tmp_path):
    path = tmp_path / "trader.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE strategy_definitions (
          id INTEGER PRIMARY KEY, strategy_key TEXT, version TEXT, lifecycle TEXT
        );
        CREATE TABLE strategies (
          id TEXT PRIMARY KEY, strategy_definition_id INTEGER
        );
        CREATE TABLE strategy_results (
          strategy_id TEXT PRIMARY KEY, resolved_at TEXT, decision_hit INTEGER,
          executed_cost TEXT, realized_pnl TEXT
        );
        """
    )
    conn.executemany(
        "INSERT INTO strategy_definitions("
        "id,strategy_key,version,lifecycle"
        ") VALUES(?,?,?,?)",
        [
            (1, "football_1x2_bounded_loss", "1.1.1", "live"),
            (2, "football_1x2_bounded_loss", "1.1.2", "shadow"),
        ],
    )
    for definition_id, prefix, rows in [
        (1, "b", [(1, "10", "1"), (0, "10", "-1")]),
        (2, "c", [(1, "10", "2"), (1, "10", "0")]),
    ]:
        for index, (hit, cost, pnl) in enumerate(rows):
            strategy_id = f"{prefix}{index}"
            conn.execute(
                "INSERT INTO strategies(id,strategy_definition_id) VALUES(?,?)",
                (strategy_id, definition_id),
            )
            conn.execute(
                "INSERT INTO strategy_results("
                "strategy_id,resolved_at,decision_hit,executed_cost,realized_pnl"
                ") VALUES(?,?,?,?,?)",
                (strategy_id, f"2026-08-0{index+1}T00:00:00Z", hit, cost, pnl),
            )
    conn.commit()
    conn.close()
    return path


def test_ready_for_human_review_when_candidate_passes(tmp_path):
    path = _db(tmp_path)
    baseline = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.1")
    candidate = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.2")
    result = evaluate_promotion_gate(
        baseline,
        candidate,
        baseline_eval=EvalEvidence(True, 1.0),
        candidate_eval=EvalEvidence(True, 1.0),
        min_candidate_samples=2,
    )
    assert result.outcome == "READY_FOR_HUMAN_REVIEW"
    assert result.to_dict()["mutation_performed"] is False


def test_insufficient_samples_hold(tmp_path):
    path = _db(tmp_path)
    baseline = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.1")
    candidate = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.2")
    result = evaluate_promotion_gate(baseline, candidate, min_candidate_samples=30)
    assert result.outcome == "HOLD"
    assert "candidate_sample_size" in result.reasons


def test_failed_candidate_eval_rejects(tmp_path):
    path = _db(tmp_path)
    baseline = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.1")
    candidate = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.2")
    result = evaluate_promotion_gate(
        baseline,
        candidate,
        candidate_eval=EvalEvidence(False, 0.9),
        min_candidate_samples=2,
    )
    assert result.outcome == "REJECT"
    assert "candidate_eval_hard_pass" in result.reasons


def test_missing_candidate_eval_holds_even_with_enough_samples(tmp_path):
    path = _db(tmp_path)
    baseline = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.1")
    candidate = load_strategy_performance(path, "football_1x2_bounded_loss", "1.1.2")
    result = evaluate_promotion_gate(
        baseline, candidate, min_candidate_samples=2
    )
    assert result.outcome == "HOLD"
    assert "candidate_eval_present" in result.reasons
