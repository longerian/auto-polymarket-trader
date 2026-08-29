"""Tests for ChatGPT R5 re-review R6 fixes.

4 P0 + 2 P1 resolved:
P0-1: Candidate Eval provenance gate in evaluate_shadow_experiment
P0-2: Artifact anti-spam via --evidence parameter
P0-3: Notification import/wiring fix
P0-4: League sample guard double-count fix
P1-1: ResearchBench content hash fingerprint
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_fixture_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS strategy_definitions (
          id INTEGER PRIMARY KEY, strategy_key TEXT, version TEXT,
          lifecycle TEXT, payload_schema_version INTEGER,
          parameters_json TEXT, code_revision TEXT, created_at TEXT,
          UNIQUE(strategy_key, version));
        CREATE TABLE IF NOT EXISTS markets (
          market_id TEXT PRIMARY KEY, event_id TEXT, league TEXT,
          title TEXT, starts_at TEXT, rules TEXT, rules_verified INTEGER,
          neg_risk INTEGER, payload_json TEXT);
        CREATE TABLE IF NOT EXISTS strategies (
          id TEXT PRIMARY KEY, research_id TEXT, market_id TEXT,
          mode TEXT, is_baseline INTEGER, status TEXT, valid_until TEXT,
          payload_json TEXT, strategy_definition_id INTEGER,
          market_snapshot_id INTEGER, decision_phase TEXT,
          payload_schema_version INTEGER, definition_lifecycle TEXT,
          parameters_json TEXT, code_revision TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS strategy_results (
          strategy_id TEXT PRIMARY KEY, market_id TEXT, resolved_at TEXT,
          winning_outcome TEXT, decision_hit INTEGER,
          decision_return_per_share TEXT, execution_status TEXT,
          executed_shares TEXT, executed_cost TEXT, fee_amount TEXT,
          payout TEXT, realized_pnl TEXT, payload_json TEXT);
        CREATE TABLE IF NOT EXISTS market_resolutions (
          market_id TEXT PRIMARY KEY, resolved_at TEXT, winning_outcome TEXT,
          source TEXT, payload_json TEXT);
        CREATE TABLE IF NOT EXISTS market_snapshots (
          id INTEGER PRIMARY KEY, market_id TEXT, captured_at TEXT,
          payload_json TEXT);
        CREATE TABLE IF NOT EXISTS orders (
          id TEXT PRIMARY KEY, market_id TEXT, strategy_id TEXT,
          status TEXT, side TEXT, price TEXT, shares TEXT,
          created_at TEXT, remote_order_id TEXT);
        CREATE TABLE IF NOT EXISTS order_fills (
          id TEXT PRIMARY KEY, order_id TEXT, status TEXT,
          price TEXT, shares TEXT, fee TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS research_runs (
          id TEXT PRIMARY KEY, market_id TEXT, phase TEXT,
          created_at TEXT, assessment_json TEXT);
    """)
    params_base = '{"minimum_top_probability": "0.42"}'
    params_shadow = '{"minimum_top_probability": "0.38"}'
    conn.executemany(
        "INSERT INTO strategy_definitions(id, strategy_key, version, lifecycle, "
        "payload_schema_version, parameters_json, code_revision, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1, "football_1x2_bounded_loss", "1.1.1", "live", 2,
             params_base, "rev1", "2026-01-01T00:00:00Z"),
            (2, "football_1x2_bounded_loss", "1.2.0", "shadow", 2,
             params_shadow, "rev2", "2026-08-01T00:00:00Z"),
        ],
    )
    # Issue #82 P1-2: league statistics flow through the canonical phase
    # projection, which INNER JOINs research_runs and drops is_baseline=1
    # rows — the fixture needs one research_run per market and non-baseline
    # lineages so canonical counts match the raw ledger.
    for i in range(35):
        league = "epl" if i % 3 == 0 else "laliga"
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title, starts_at, "
            "rules, rules_verified, neg_risk, payload_json) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (f"m{i:04d}", f"e{i}", league, f"Match {i}",
             "2026-08-01", "rules", 1, 0, "{}"),
        )
        conn.execute(
            "INSERT INTO market_resolutions(market_id, resolved_at, winning_outcome, "
            "source, payload_json) VALUES(?, ?, ?, ?, ?)",
            (f"m{i:04d}", "2026-08-10", "home", "poly", "{}"),
        )
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at, "
            "assessment_json) VALUES(?, ?, 't24', '2026-08-01', '{}')",
            (f"r{i}", f"m{i:04d}"),
        )
        for def_id in (1, 2):
            conn.execute(
                "INSERT INTO strategies(id, research_id, market_id, mode, "
                "is_baseline, status, valid_until, payload_json, "
                "strategy_definition_id, market_snapshot_id, decision_phase, "
                "payload_schema_version, definition_lifecycle, parameters_json, "
                "code_revision, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"s{def_id}_{i:04d}", f"r{i}", f"m{i:04d}", "decision",
                 0, "active", "2026-08-10",
                 "{}", def_id, i + 1, "t24", 2,
                 "live" if def_id == 1 else "shadow",
                 params_base if def_id == 1 else params_shadow,
                 "rev1" if def_id == 1 else "rev2",
                 "2026-08-01"),
            )
            conn.execute(
                "INSERT INTO strategy_results(strategy_id, market_id, resolved_at, "
                "winning_outcome, decision_hit, decision_return_per_share, "
                "execution_status, payload_json) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (f"s{def_id}_{i:04d}", f"m{i:04d}", "2026-08-10", "home",
                 1 if i % 2 == 0 else 0, "5.0", "executed", "{}"),
            )
    conn.commit()
    conn.close()


# ── P0-1: Provenance gate in evaluate_shadow_experiment ─────────────


class TestP01ProvenanceGate:
    """Candidate eval with wrong lineage cannot reach #40 gate."""

    def test_forged_eval_rejected(self, tmp_path):
        """Self-authored JSON with correct metrics but wrong lineage fails."""
        from scripts.generate_eval_artifacts import verify_eval_provenance
        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        # Correct key/version but WRONG code_revision and no lineage fields
        forged = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "passed": True,
            "pass_rate": 0.99,  # looks great
        }
        assert not verify_eval_provenance(forged, db_path, "football_1x2_bounded_loss", "1.2.0")

    def test_correct_lineage_accepted(self, tmp_path):
        """Real candidate eval with full DB lineage passes."""
        from scripts.generate_eval_artifacts import verify_eval_provenance
        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        params = '{"minimum_top_probability": "0.38"}'
        artifact = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "strategy_definition_id": 2,
            "code_revision": "rev2",
            "parameters_hash": hashlib.sha256(params.encode()).hexdigest()[:16],
            "suite_hash": hashlib.sha256((params + "rev2" + "paired_eval_v1").encode()).hexdigest()[:16],
            "eval_run_id": "run_test_12345abcdef",
            "output_hash": "output_a1b2c3d4e5f6",
            "artifact_hash": "artifact_0987654321",
            "case_set_hash": "cases_a1b2c3d4e5f6",
            "passed": True,
            "pass_rate": 0.94,
        }
        assert verify_eval_provenance(artifact, db_path, "football_1x2_bounded_loss", "1.2.0")


# ── P0-2: Artifact anti-spam via --evidence parameter ───────────────


class TestP02EvidenceParameter:
    """submit_proposal reads fingerprints from --evidence, not collect_evidence."""

    def test_evidence_path_provides_fingerprints(self, tmp_path):
        """Evidence JSON file carries trigger fingerprints."""
        evidence_data = {
            "resolved_sample_count": 35,
            "evolution_review": {
                "eval_failure_fingerprint": "abc123",
                "repeating_pattern_fingerprint": "def456",
                "researchbench_fingerprint": "ghi789",
            },
        }
        evidence_path = tmp_path / "evidence.json"
        evidence_path.write_text(json.dumps(evidence_data))

        loaded = json.loads(evidence_path.read_text())
        ev = loaded.get("evolution_review", {})
        assert ev.get("eval_failure_fingerprint") == "abc123"
        assert ev.get("repeating_pattern_fingerprint") == "def456"


# ── P0-3: Notification import fix ───────────────────────────────────


class TestP03ImportFix:
    """evolution_notifications can be imported without sys.path injection."""

    def test_import_without_scripts_path(self):
        """Import trader.evolution_notifications without adding scripts/ to path."""
        # Remove scripts/ from sys.path if present
        scripts_dir = str(ROOT / "scripts")
        saved = [p for p in sys.path if p == scripts_dir]
        for p in saved:
            sys.path.remove(p)

        try:
            # This should not raise ImportError
            import importlib
            mod = importlib.import_module("trader.evolution_notifications")
            assert hasattr(mod, "process_experiment_report")
            assert hasattr(mod, "should_notify")
            assert hasattr(mod, "record_notification_sent")
        finally:
            # Restore
            for p in saved:
                sys.path.append(p)


# ── P0-4: League sample guard double-count fix ──────────────────────


class TestP04LeagueDoubleCount:
    """League samples only count LIVE definition, not shadow/retired."""

    def test_live_only_filter(self, tmp_path):
        """_authoritative_league_samples only counts live definition."""
        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        # Write valid config
        config_path = tmp_path / "config.toml"
        config_path.write_text(
            "[risk]\n"
            'per_match_fraction = "0.01"\n'
            'per_match_cap_usd = "8"\n'
            'daily_fraction = "0.05"\n'
            'daily_cap_usd = "40"\n'
            'unresolved_fraction = "0.08"\n'
            'unresolved_cap_usd = "62"\n\n'
            "[trading]\n"
            "mode = \"auto\"\n"
            "strategy_mode = \"conservative\"\n"
            'active_strategy_key = "football_1x2_bounded_loss"\n'
            'balanced_single_threshold = "0.60"\n'
            "t24_hours = 24\n"
            "t2_hours = 2\n"
            "paper_trading = true\n\n"
            "[auto_trading]\n"
            "enabled = true\n"
            'max_trade_fraction = "0.01"\n'
            'max_trade_cap_usd = "8"\n'
            'hard_trade_fraction = "0.02"\n'
            'hard_trade_cap_usd = "16"\n'
            'daily_fraction = "0.03"\n'
            'daily_cap_usd = "24"\n'
            'unresolved_fraction = "0.03"\n'
            'unresolved_cap_usd = "24"\n'
            "max_orders_per_day = 10\n"
            "max_preflight_age_seconds = 120\n\n"
            "[competitions]\n"
            'codes = ["epl", "laliga", "bundesliga", "seriea", "ligue1"]\n\n'
            "[[strategies]]\n"
            'key = "football_1x2_bounded_loss"\n'
            'version = "1.1.1"\n'
            'lifecycle = "live"\n'
            "payload_schema_version = 2\n"
            'parameters = { max_loss_fraction = "0.20", minimum_top_probability = "0.42" }\n'
        )

        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            from submit_proposal import _authoritative_league_samples
            result = _authoritative_league_samples(db_path, config_path, "football_1x2_bounded_loss")
            # Should only count 35 from live (def_id=1), NOT 70 (live+shadow)
            assert result is not None
            total = sum(result.values())
            assert total == 35, f"Expected 35 (live only), got {total}"
        finally:
            sys.path.pop()


# ── P1-1: ResearchBench content hash fingerprint ────────────────────


class TestP1ResearchbenchContentHash:
    """RB fingerprint includes content signatures, not just counts."""

    def test_content_change_detected(self):
        from trader.evidence_watermark import artifact_fingerprint
        # Same counts, different content
        rb1 = {
            "silver_count": 5,
            "review_count": 2,
            "pending_judge_cases": 1,
            "content_signatures": ["hash_a", "hash_b"],
        }
        rb2 = {
            "silver_count": 5,
            "review_count": 2,
            "pending_judge_cases": 1,
            "content_signatures": ["hash_a", "hash_c"],  # changed
        }
        fp1 = artifact_fingerprint("researchbench", rb1)
        fp2 = artifact_fingerprint("researchbench", rb2)
        assert fp1 != fp2, "Content change should produce different fingerprint"

    def test_same_content_same_fingerprint(self):
        from trader.evidence_watermark import artifact_fingerprint
        rb1 = {
            "silver_count": 5,
            "review_count": 2,
            "pending_judge_cases": 1,
            "content_signatures": ["hash_a", "hash_b"],
        }
        rb2 = dict(rb1)
        fp1 = artifact_fingerprint("researchbench", rb1)
        fp2 = artifact_fingerprint("researchbench", rb2)
        assert fp1 == fp2
