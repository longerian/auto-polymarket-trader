from trader.promotion_gate import (
    EvalEvidence,
    evaluate_promotion_gate,
    load_strategy_performance,
)
from trader.storage import Storage


def _db(tmp_path):
    # Issue #82 P1-2: load_strategy_performance reads through the
    # canonical phase projection, which needs the full schema
    # (research_runs / markets / lineage columns), not a bare ledger.
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    with db.transaction() as conn:
        for market_id in ("m-b0", "m-b1", "m-c0", "m-c1"):
            conn.execute(
                "INSERT INTO markets(market_id, event_id, league, title,"
                " starts_at, rules, rules_verified, neg_risk, payload_json)"
                " VALUES (?, ?, 'epl', 'm', '2026-08-01T00:00:00Z', 'r',"
                " 1, 0, '{}')",
                (market_id, f"event-{market_id}"),
            )
        conn.executemany(
            "INSERT INTO strategy_definitions(id, strategy_key, version,"
            " lifecycle, payload_schema_version, parameters_json,"
            " code_revision, created_at) VALUES (?,?,?,?,?,?,?,?)",
            [
                (101, "football_1x2_bounded_loss", "1.1.1", "live", 1,
                 "{}", "r1", "2026-08-01T00:00:00Z"),
                (102, "football_1x2_bounded_loss", "1.1.2", "shadow", 1,
                 "{}", "r1", "2026-08-01T00:00:00Z"),
            ],
        )
        for definition_id, prefix, lifecycle, rows in [
            (101, "b", "live", [(1, "10", "1"), (0, "10", "-1")]),
            (102, "c", "shadow", [(1, "10", "2"), (1, "10", "0")]),
        ]:
            for index, (hit, cost, pnl) in enumerate(rows):
                strategy_id = f"{prefix}{index}"
                market_id = f"m-{strategy_id}"
                research_id = f"research-{strategy_id}"
                conn.execute(
                    "INSERT INTO research_runs(id, market_id, phase,"
                    " created_at, assessment_json)"
                    " VALUES (?, ?, 'T24', '2026-08-01T00:00:00Z', '{}')",
                    (research_id, market_id),
                )
                conn.execute(
                    "INSERT INTO strategies(id, research_id, market_id, mode,"
                    " is_baseline, status, valid_until, payload_json,"
                    " strategy_definition_id, decision_phase,"
                    " payload_schema_version, definition_lifecycle, created_at)"
                    " VALUES (?, ?, ?, 'conservative', 0, 'candidate',"
                    " '2026-08-02T00:00:00Z', '{}', ?, 'T24', 1, ?,"
                    " '2026-08-01T00:00:00Z')",
                    (strategy_id, research_id, market_id, definition_id,
                     lifecycle),
                )
                conn.execute(
                    "INSERT INTO strategy_results(strategy_id, market_id,"
                    " resolved_at, winning_outcome, decision_hit,"
                    " decision_return_per_share, execution_status,"
                    " executed_cost, realized_pnl, payload_json)"
                    " VALUES (?, ?, ?, 'away', ?, '0.3', 'executed', ?, ?, '{}')",
                    (strategy_id, market_id,
                     f"2026-08-0{index + 1}T00:00:00Z", hit, cost, pnl),
                )
    db.conn.close()
    return tmp_path / "trader.db"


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
