"""Tests for evolution evidence collector (issue #41)."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest

from trader.evolution_evidence import collect_evidence
from trader.storage import Storage


@pytest.fixture()
def tmp_db(tmp_path: Path) -> Path:
    """Full-schema DB with lineage-complete strategy results.

    Issue #82 P1-2: collect_evidence reads through the canonical phase
    projection (trader.performance_query), which JOINs research_runs /
    markets / strategy_definitions lineage columns. A bare ledger fixture
    drops every strategy from the projection, so all statistics read 0.
    """
    db = Storage.open(tmp_path / "test.db")
    db.initialize()
    with db.transaction() as conn:
        for i in range(5):
            market_id = f"market_{i}"
            conn.execute(
                "INSERT INTO markets(market_id, event_id, league, title,"
                " starts_at, rules, rules_verified, neg_risk, payload_json)"
                " VALUES (?, ?, 'brasileirao', 'm',"
                " '2026-08-01T00:00:00Z', 'r', 1, 0, '{}')",
                (market_id, f"event-{market_id}"),
            )
        # id 101: avoid the strategy_definitions rows migrations preseed
        conn.execute(
            "INSERT INTO strategy_definitions(id, strategy_key, version,"
            " lifecycle, payload_schema_version, parameters_json,"
            " code_revision, created_at) VALUES (101,"
            " 'football_1x2_bounded_loss', '1.1.1', 'live', 1, '{}',"
            " 'r1', '2026-08-01T00:00:00Z')",
        )
        # 5 canonical phase observations: one lineage per market, hits 1-3
        for i in range(5):
            strategy_id = f"s{i}"
            market_id = f"market_{i}"
            research_id = f"research_{i}"
            conn.execute(
                "INSERT INTO research_runs(id, market_id, phase, created_at,"
                " assessment_json) VALUES (?, ?, 'T24',"
                " '2026-08-01T00:00:00Z', '{}')",
                (research_id, market_id),
            )
            conn.execute(
                "INSERT INTO strategies(id, research_id, market_id, mode,"
                " is_baseline, status, valid_until, payload_json,"
                " strategy_definition_id, decision_phase,"
                " payload_schema_version, definition_lifecycle, created_at)"
                " VALUES (?, ?, ?, 'conservative', 0, 'candidate',"
                " '2026-08-02T00:00:00Z', '{}', 101, 'T24', 1, 'live',"
                " '2026-08-01T00:00:00Z')",
                (strategy_id, research_id, market_id),
            )
            conn.execute(
                "INSERT INTO strategy_results(strategy_id, market_id,"
                " resolved_at, winning_outcome, decision_hit,"
                " decision_return_per_share, execution_status, payload_json)"
                " VALUES (?, ?, '2026-08-01T12:00:00Z', 'home', ?, '0',"
                " 'not_executed', '{}')",
                (strategy_id, market_id, 1 if i < 3 else 0),
            )
    db.conn.close()
    return tmp_path / "test.db"


@pytest.fixture()
def tmp_config(tmp_path: Path) -> Path:
    config_text = textwrap.dedent("""
        [risk]
        per_match_fraction = "0.01"
        per_match_cap_usd = "8"
        daily_fraction = "0.05"
        daily_cap_usd = "40"
        unresolved_fraction = "0.08"
        unresolved_cap_usd = "62"

        [trading]
        mode = "manual"
        strategy_mode = "conservative"
        active_strategy_key = "football_1x2_bounded_loss"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["serie_a"]

        [[strategies]]
        key = "football_1x2_bounded_loss"
        version = "1.1.1"
        lifecycle = "live"
        payload_schema_version = 2
        parameters = { max_loss_fraction = "0.20", minimum_top_probability = "0.42", minimum_top_gap = "0.10", strong_top_probability = "0.55", strong_top_gap = "0.15", standard_risk_multiplier = "0.50", strong_risk_multiplier = "1.00", minimum_evidence_sources = "2" }
    """)
    config_path = tmp_path / "config.toml"
    config_path.write_text(config_text)
    return config_path


def test_collect_evidence_basic(tmp_db: Path, tmp_config: Path, tmp_path: Path):
    """Evidence collection returns structured data with expected keys."""
    evidence = collect_evidence(
        tmp_db,
        tmp_config,
        experiments_dir=tmp_path / "exp",
        evals_dir=tmp_path / "evals",
        receipts_dir=tmp_path / "receipts",
        lessons_path=tmp_path / "lessons.md",
    )
    assert "strategy_performance" in evidence
    assert "paired_evaluations" in evidence
    assert "active_experiments" in evidence
    assert "eval_results" in evidence
    assert "lessons_learned" in evidence
    assert "resolved_sample_count" in evidence
    assert "config_summary" in evidence


def test_resolved_sample_count(tmp_db: Path, tmp_config: Path, tmp_path: Path):
    """Resolved sample count reflects DB data."""
    evidence = collect_evidence(
        tmp_db,
        tmp_config,
        experiments_dir=tmp_path / "exp",
        evals_dir=tmp_path / "evals",
        receipts_dir=tmp_path / "receipts",
        lessons_path=tmp_path / "lessons.md",
    )
    assert evidence["resolved_sample_count"] == 5


def test_strategy_performance(tmp_db: Path, tmp_config: Path, tmp_path: Path):
    """Strategy performance includes the live strategy version."""
    evidence = collect_evidence(
        tmp_db,
        tmp_config,
        experiments_dir=tmp_path / "exp",
        evals_dir=tmp_path / "evals",
        receipts_dir=tmp_path / "receipts",
        lessons_path=tmp_path / "lessons.md",
    )
    perfs = evidence["strategy_performance"]
    assert len(perfs) >= 1
    live_perf = next(
        p for p in perfs if p["version"] == "1.1.1"
    )
    assert live_perf["samples"] == 5
    assert live_perf["hits"] == 3
    assert live_perf["hit_rate"] == 0.6


def test_empty_db_returns_empty_performance(tmp_config: Path, tmp_path: Path):
    """Missing DB returns empty strategy performance."""
    evidence = collect_evidence(
        tmp_path / "nonexistent.db",
        tmp_config,
        experiments_dir=tmp_path / "exp",
        evals_dir=tmp_path / "evals",
        receipts_dir=tmp_path / "receipts",
        lessons_path=tmp_path / "lessons.md",
    )
    assert evidence["strategy_performance"] == []
    assert evidence["resolved_sample_count"] == 0


def test_collects_paired_evaluations(tmp_db: Path, tmp_config: Path, tmp_path: Path):
    """Paired evaluation JSONs are collected from experiments dir."""
    exp_dir = tmp_path / "exp"
    eval_dir = exp_dir / "exp-test001"
    eval_dir.mkdir(parents=True)
    eval_data = {"strategy_key": "football_1x2_bounded_loss", "pair_count": 35}
    (eval_dir / "paired-eval.json").write_text(
        json.dumps(eval_data), encoding="utf-8"
    )

    evidence = collect_evidence(
        tmp_db,
        tmp_config,
        experiments_dir=exp_dir,
        evals_dir=tmp_path / "evals",
        receipts_dir=tmp_path / "receipts",
        lessons_path=tmp_path / "lessons.md",
    )
    assert len(evidence["paired_evaluations"]) == 1
    assert evidence["paired_evaluations"][0]["pair_count"] == 35


def test_collects_receipts(tmp_db: Path, tmp_config: Path, tmp_path: Path):
    """Materializer receipts are collected."""
    rec_dir = tmp_path / "receipts"
    rec_dir.mkdir(parents=True)
    receipt = {"proposal_id": "evo-001", "status": "active_shadow"}
    (rec_dir / "abc123_20260811.json").write_text(
        json.dumps(receipt), encoding="utf-8"
    )

    evidence = collect_evidence(
        tmp_db,
        tmp_config,
        experiments_dir=tmp_path / "exp",
        evals_dir=tmp_path / "evals",
        receipts_dir=rec_dir,
        lessons_path=tmp_path / "lessons.md",
    )
    assert len(evidence["materializer_receipts"]) == 1
    assert evidence["materializer_receipts"][0]["proposal_id"] == "evo-001"


def test_config_summary(tmp_db: Path, tmp_config: Path, tmp_path: Path):
    """Config summary includes live definitions."""
    evidence = collect_evidence(
        tmp_db,
        tmp_config,
        experiments_dir=tmp_path / "exp",
        evals_dir=tmp_path / "evals",
        receipts_dir=tmp_path / "receipts",
        lessons_path=tmp_path / "lessons.md",
    )
    summary = evidence["config_summary"]
    assert summary["active_strategy_key"] == "football_1x2_bounded_loss"
    assert len(summary["live_definitions"]) == 1
    assert summary["live_definitions"][0]["version"] == "1.1.1"
