"""Tests for evolution evidence collector (issue #41)."""

from __future__ import annotations

import json
import sqlite3
import textwrap
from pathlib import Path

import pytest

from trader.evolution_evidence import collect_evidence


@pytest.fixture()
def tmp_db(tmp_path: Path) -> Path:
    """Create a minimal DB with strategy_definitions and results."""
    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(
        """
        CREATE TABLE strategy_definitions (
            id INTEGER PRIMARY KEY,
            strategy_key TEXT NOT NULL,
            version TEXT NOT NULL,
            lifecycle TEXT NOT NULL DEFAULT 'live'
        );
        CREATE TABLE strategies (
            id INTEGER PRIMARY KEY,
            market_id TEXT NOT NULL,
            decision_phase TEXT,
            research_id TEXT,
            market_snapshot_id INTEGER DEFAULT 0,
            strategy_definition_id INTEGER NOT NULL,
            payload_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT ''
        );
        CREATE TABLE strategy_results (
            strategy_id INTEGER PRIMARY KEY,
            decision_hit INTEGER DEFAULT 0,
            decision_return_per_share REAL DEFAULT 0,
            execution_status TEXT DEFAULT 'not_executed',
            realized_pnl REAL,
            executed_cost REAL,
            resolved_at TEXT,
            winning_outcome TEXT
        );
        CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY,
            winning_outcome TEXT
        );
        CREATE TABLE markets (
            market_id TEXT PRIMARY KEY,
            league TEXT DEFAULT 'unknown'
        );
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY,
            market_id TEXT,
            phase TEXT
        );
        """
    )
    # Insert a live strategy definition
    conn.execute(
        "INSERT INTO strategy_definitions (id, strategy_key, version, lifecycle) "
        "VALUES (1, 'football_1x2_bounded_loss', '1.1.1', 'live')"
    )
    # Insert some strategies with results
    for i in range(5):
        conn.execute(
            "INSERT INTO strategies (id, market_id, decision_phase, research_id, "
            "strategy_definition_id) VALUES (?, ?, 'T24', ?, 1)",
            (i + 1, f"market_{i}", f"research_{i}"),
        )
        conn.execute(
            "INSERT INTO strategy_results (strategy_id, decision_hit, "
            "execution_status, resolved_at) VALUES (?, ?, 'not_executed', '')",
            (i + 1, 1 if i < 3 else 0),
        )
        conn.execute(
            "INSERT INTO market_resolutions (market_id, winning_outcome) "
            "VALUES (?, 'home')",
            (f"market_{i}",),
        )
        conn.execute(
            "INSERT INTO markets (market_id, league) VALUES (?, 'brasileirao')",
            (f"market_{i}",),
        )
        conn.execute(
            "INSERT INTO research_runs (id, market_id, phase) VALUES (?, ?, 'T24')",
            (f"research_{i}", f"market_{i}"),
        )
    conn.commit()
    conn.close()
    return db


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
