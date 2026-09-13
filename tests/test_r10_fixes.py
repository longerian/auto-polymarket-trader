"""R11-R12 tests: candidate strategy conformance Eval producer.

Tests that:
1. Candidate parameters actually participate in decision generation
2. Conformance scoring (expected vs actual) is correct
3. Provenance is content-derived
4. Canonical pipeline wrapper works
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, UTC
from decimal import Decimal
from pathlib import Path

import pytest


def _make_fixture_db(
    db_path: Path,
    *,
    version: str = "1.2.0",
    params: dict[str, str] | None = None,
    lifecycle: str = "shadow",
    row_id: int = 2,
) -> None:
    """Create a strategy_definitions table for testing."""
    if params is None:
        params = {
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "2",
        }
    params_json = json.dumps(params)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS strategy_definitions (
            id INTEGER PRIMARY KEY,
            strategy_key TEXT NOT NULL,
            version TEXT NOT NULL,
            lifecycle TEXT NOT NULL DEFAULT 'live',
            payload_schema_version INTEGER DEFAULT 1,
            code_revision TEXT NOT NULL DEFAULT '',
            parameters_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z',
            UNIQUE(strategy_key, version)
        )"""
    )
    conn.execute(
        """INSERT OR REPLACE INTO strategy_definitions
           (id, strategy_key, version, lifecycle, code_revision, parameters_json)
           VALUES (?, 'football_1x2_bounded_loss', ?, ?, 'rev2', ?)""",
        (row_id, version, lifecycle, params_json),
    )
    conn.commit()
    conn.close()


class TestConformanceScoring:
    """Test that conformance scoring uses expected vs actual."""

    def test_producer_computes_metrics_from_real_decisions(self, tmp_path: Path) -> None:
        """Producer runs actual strategy functions and computes metrics."""
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact is not None
        # conformance metrics
        assert "passed" in artifact
        assert "pass_rate" in artifact
        assert "eval_run_id" in artifact
        assert "output_hash" in artifact
        assert "artifact_hash" in artifact
        assert "runner_revision" in artifact
        # Each case has conformance_passed
        for cr in artifact["case_results"]:
            assert "conformance_passed" in cr
            assert "expected_decision" in cr
            assert "actual_outcome" in cr

    def test_expected_blocked_counts_as_conformant(self, tmp_path: Path) -> None:
        """A case that is expected to block and actually blocks → conformance_passed=True."""
        from scripts.run_candidate_eval import (
            produce_candidate_eval_run,
            ConformanceCase,
        )
        from trader.models import Outcome

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        # Create a case expected to block (hard veto)
        veto_case = ConformanceCase(
            case_id="test-veto",
            category="veto",
            description="Hard veto blocks.",
            home_bid=Decimal("0.50"), home_ask=Decimal("0.55"),
            draw_bid=Decimal("0.25"), draw_ask=Decimal("0.30"),
            away_bid=Decimal("0.12"), away_ask=Decimal("0.15"),
            ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
            veto_reasons=("Injury crisis",),
            expected_decision="blocked",
        )
        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            cases=(veto_case,),
        )
        assert artifact is not None
        result = artifact["case_results"][0]
        assert result["expected_decision"] == "blocked"
        assert result["actual_outcome"] == "blocked"
        assert result["conformance_passed"] is True
        assert artifact["passed"] is True  # conformance suite passes

    def test_producer_returns_none_for_missing_params(self, tmp_path: Path) -> None:
        """Producer fails closed when required params are missing."""
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        # Missing required params
        _make_fixture_db(db_path, params={"minimum_top_probability": "0.38"})

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
        )
        assert artifact is None  # fail closed

    def test_corrupt_db_row_not_masked_by_registered_config_version(
        self, tmp_path: Path
    ) -> None:
        """Regression (9467b02): a DB row with corrupt/missing params must
        NOT fall back to a same-version definition registered in config.toml.
        The config fallback is only for candidates absent from the DB;
        a present-but-unusable DB row must fail closed — otherwise the
        registered shadow parameters silently replace the candidate's own."""
        import sqlite3

        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)  # valid table shell…
        # …then corrupt the 1.2.0 row's parameters_json
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE strategy_definitions SET parameters_json='{not-json' "
            "WHERE version='1.2.0'"
        )
        conn.commit()
        conn.close()

        # config.toml registers shadow v1.2.0 (evo-20260912-001) — the
        # producer must still refuse instead of substituting those params.
        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact is None  # fail closed — config must not mask DB row

    def test_config_fallback_still_used_when_db_row_absent(
        self, tmp_path: Path
    ) -> None:
        """The fallback remains legitimate when the DB has NO row at all:
        a version registered only in config.toml still evaluates."""
        from trader.config import load_config
        from scripts.run_candidate_eval import produce_candidate_eval_run

        repo_config = load_config("config.toml")
        if not any(
            d.key == "football_1x2_bounded_loss" and d.version == "1.2.0"
            for d in repo_config.strategies
        ):
            pytest.skip("repo config no longer registers bounded_loss v1.2.0")

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path, version="0.9.9")  # different version row

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact is not None  # 1.2.0 from config, row absent from DB

    def test_different_parameters_produce_different_outputs(
        self, tmp_path: Path
    ) -> None:
        """A/B: same boundary case produces different decisions for different params.

        Both definitions should conformance-pass (each obeys its own contract),
        but the actual outcome differs for the boundary case.
        """
        from scripts.run_candidate_eval import (
            produce_candidate_eval_run,
            ConformanceCase,
        )
        from trader.models import Outcome

        # Two DBs with different params
        db_a = tmp_path / "db_a.db"
        db_b = tmp_path / "db_b.db"
        base_params_a = {
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.06",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "2",
        }
        base_params_b = dict(base_params_a)
        base_params_b["minimum_top_probability"] = "0.38"
        _make_fixture_db(db_a, params=base_params_a)
        _make_fixture_db(db_b, params=base_params_b)

        # Boundary case: leader prob ≈ 0.4074
        boundary_case = ConformanceCase(
            case_id="ab-boundary",
            category="threshold",
            description="Boundary — parameter-sensitive.",
            home_bid=Decimal("0.21"), home_ask=Decimal("0.23"),
            draw_bid=Decimal("0.16"), draw_ask=Decimal("0.18"),
            away_bid=Decimal("0.14"), away_ask=Decimal("0.16"),
            ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
            expected_decision="blocked",  # oracle overrides for specific defs
        )

        artifact_a = produce_candidate_eval_run(
            db_a, "football_1x2_bounded_loss", "1.2.0",
            cases=(boundary_case,),
        )
        artifact_b = produce_candidate_eval_run(
            db_b, "football_1x2_bounded_loss", "1.2.0",
            cases=(boundary_case,),
        )
        assert artifact_a is not None
        assert artifact_b is not None

        result_a = artifact_a["case_results"][0]
        result_b = artifact_b["case_results"][0]
        # Actual outcomes must differ (params drive different decisions)
        assert result_a["actual_outcome"] != result_b["actual_outcome"]
        # Both should conformance-pass (oracle adapts expected_decision)
        assert result_a["conformance_passed"] is True, (
            f"A should conformance-pass: expected={result_a['expected_decision']} "
            f"actual={result_a['actual_outcome']}"
        )
        assert result_b["conformance_passed"] is True, (
            f"B should conformance-pass: expected={result_b['expected_decision']} "
            f"actual={result_b['actual_outcome']}"
        )
        # output_hash must differ
        assert artifact_a["output_hash"] != artifact_b["output_hash"]


class TestProvenanceVerification:
    """Test provenance verification."""

    def test_output_hash_and_artifact_hash_required(self) -> None:
        """verify_eval_lineage requires output_hash + artifact_hash."""
        from scripts.generate_eval_artifacts import verify_eval_lineage

        params = '{"minimum_top_probability": "0.38"}'
        params_hash = hashlib.sha256(params.encode()).hexdigest()[:16]
        suite_hash = hashlib.sha256(
            (params + "rev2" + "paired_eval_v1").encode()
        ).hexdigest()[:16]

        # Missing output_hash + artifact_hash
        forged = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "strategy_definition_id": 2,
            "code_revision": "rev2",
            "parameters_hash": params_hash,
            "suite_hash": suite_hash,
            "eval_run_id": "fake_run_id_12345",
            "case_set_hash": "fake_case_hash_",
        }
        strategy_def = {
            "id": 2,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "parameters_json": params,
        }
        assert not verify_eval_lineage(forged, strategy_def)

    def test_complete_provenance_accepted(self) -> None:
        """All provenance fields present → accepted."""
        from scripts.generate_eval_artifacts import verify_eval_lineage

        params = '{"minimum_top_probability": "0.38"}'
        params_hash = hashlib.sha256(params.encode()).hexdigest()[:16]
        suite_hash = hashlib.sha256(
            (params + "rev2" + "paired_eval_v1").encode()
        ).hexdigest()[:16]

        artifact = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "strategy_definition_id": 2,
            "code_revision": "rev2",
            "parameters_hash": params_hash,
            "suite_hash": suite_hash,
            "eval_run_id": "abcdef1234567890",
            "case_set_hash": "0987654321fedcba",
            "output_hash": "output12345abcdef",
            "artifact_hash": "artifact0987654321",
        }
        strategy_def = {
            "id": 2,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "parameters_json": params,
        }
        assert verify_eval_lineage(artifact, strategy_def)


class TestRealProducerOutput:
    """Real producer output passes all verification."""

    def test_real_producer_output_accepted(self, tmp_path: Path) -> None:
        from scripts.generate_eval_artifacts import produce_candidate_eval
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact is not None

        eval_path = tmp_path / "candidate.json"
        eval_path.write_text(json.dumps(artifact))

        result = produce_candidate_eval(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            candidate_eval_path=eval_path,
        )
        assert result is not None
        assert result["eval_run_id"] == artifact["eval_run_id"]
        assert result["output_hash"] == artifact["output_hash"]


class TestEvidenceThresholdScaling:
    """R14 regression: minimum_evidence_sources scaling.

    When a candidate definition requires 3 (or more) evidence sources,
    the fixture research must supply enough evidence so that PASS-capable
    cases are not falsely blocked.
    """

    def test_three_evidence_sources_suite_passes(self, tmp_path: Path) -> None:
        """Definition with minimum_evidence_sources=3 should still pass the
        full default conformance suite (evidence fixtures scale up)."""
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        params = {
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "3",
        }
        _make_fixture_db(db_path, params=params)

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact is not None
        # The evidence-threshold-pass case must pass (not falsely blocked)
        evidence_case = [
            cr for cr in artifact["case_results"]
            if cr["case_id"] == "evidence-threshold-pass"
        ][0]
        assert evidence_case["actual_outcome"] == "pass", (
            f"Expected pass but got {evidence_case['actual_outcome']} "
            f"(error: {evidence_case['error']})"
        )
        assert evidence_case["conformance_passed"] is True
        # Overall suite should pass (all cases conform)
        assert artifact["passed"] is True, (
            f"Suite failed with minimum_evidence_sources=3: "
            f"{[cr for cr in artifact['case_results'] if not cr['conformance_passed']]}"
        )

    def test_evidence_threshold_block_with_insufficient_sources(
        self, tmp_path: Path
    ) -> None:
        """When research supplies fewer sources than required, it must BLOCK."""
        from scripts.run_candidate_eval import (
            produce_candidate_eval_run,
            ConformanceCase,
        )
        from trader.models import Evidence, Outcome

        db_path = tmp_path / "trader.db"
        params = {
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "3",
        }
        _make_fixture_db(db_path, params=params)

        # Override _build_research by creating a case with only 2 evidence
        # sources in-line — we test the blocker path directly
        from scripts.run_candidate_eval import _build_market
        from trader.models import ResearchAssessment, Confidence, MarketConsistency
        from trader.strategy_versions import research_blockers_for_definition
        from scripts.run_candidate_eval import _load_definition_from_db
        from datetime import datetime, UTC

        definition = _load_definition_from_db(db_path, "football_1x2_bounded_loss", "1.2.0")
        assert definition is not None

        case = ConformanceCase(
            case_id="insufficient-evidence",
            category="evidence",
            description="Only 2 sources but definition requires 3.",
            home_bid=Decimal("0.55"), home_ask=Decimal("0.60"),
            draw_bid=Decimal("0.18"), draw_ask=Decimal("0.22"),
            away_bid=Decimal("0.08"), away_ask=Decimal("0.10"),
            ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
            expected_decision="blocked",
        )
        market = _build_market(case)
        research = ResearchAssessment(
            market_id=f"market-{case.case_id}",
            researched_at=datetime(2026, 7, 31, tzinfo=UTC),
            ranking=case.ranking,
            confidence=Confidence.HIGH,
            market_consistency=MarketConsistency.ALIGNED,
            evidence=(
                Evidence(
                    claim="Home is strong.",
                    source_url="https://example.com/home",
                    source_name="home-official",
                ),
                Evidence(
                    claim="Away is weak.",
                    source_url="https://example.org/away",
                    source_name="away-official",
                ),
            ),
            veto_reasons=(),
            limitations=(),
            contrary_case="None.",
            summary="Test.",
        )
        blockers = research_blockers_for_definition(definition, market, research)
        assert any("independent publishers" in b for b in blockers), (
            f"Expected evidence source blocker, got: {blockers}"
        )

    def test_two_vs_three_sources_different_behavior(self, tmp_path: Path) -> None:
        """A/B: same PASS-capable market, but one definition needs 2 sources
        and the other needs 3. Both should conformance-pass because _build_research
        scales evidence to match the definition."""
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_2 = tmp_path / "db_2.db"
        db_3 = tmp_path / "db_3.db"

        params_2 = {
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "2",
        }
        params_3 = dict(params_2)
        params_3["minimum_evidence_sources"] = "3"
        _make_fixture_db(db_2, params=params_2)
        _make_fixture_db(db_3, params=params_3)

        artifact_2 = produce_candidate_eval_run(
            db_2, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        artifact_3 = produce_candidate_eval_run(
            db_3, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact_2 is not None
        assert artifact_3 is not None
        # Both suites should fully pass — evidence scales with definition
        assert artifact_2["passed"] is True
        assert artifact_3["passed"] is True

    def test_six_evidence_sources_suite_passes(self, tmp_path: Path) -> None:
        """Regression: N=6 must not be silently capped at 5.

        The evidence generator must produce 6 distinct sources so the
        suite remains self-consistent for definitions that require 6.
        """
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        params = {
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "6",
        }
        _make_fixture_db(db_path, params=params)

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact is not None
        # All PASS-capable cases must pass (evidence scaled to 6)
        assert artifact["passed"] is True, (
            f"Suite failed with minimum_evidence_sources=6: "
            f"{[cr for cr in artifact['case_results'] if not cr['conformance_passed']]}"
        )

    def test_n1_vs_n2_evidence_boundary(self, tmp_path: Path) -> None:
        """N=1 boundary: _generate_evidence(1) returns exactly 1 source.

        A/B: same strong market, definition A requires 1 source, B requires 2.
        Both should conformance-pass (evidence scales exactly to definition).
        _generate_evidence(1) must NOT silently return 2.
        """
        from scripts.run_candidate_eval import _generate_evidence, produce_candidate_eval_run

        # Unit: _generate_evidence(1) returns exactly 1
        evidence_1 = _generate_evidence(1)
        assert len(evidence_1) == 1, (
            f"Expected exactly 1 evidence, got {len(evidence_1)}"
        )

        db_1 = tmp_path / "db_n1.db"
        db_2 = tmp_path / "db_n2.db"
        base_params = {
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
        }
        params_1 = dict(base_params)
        params_1["minimum_evidence_sources"] = "1"
        params_2 = dict(base_params)
        params_2["minimum_evidence_sources"] = "2"
        _make_fixture_db(db_1, params=params_1)
        _make_fixture_db(db_2, params=params_2)

        artifact_1 = produce_candidate_eval_run(
            db_1, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        artifact_2 = produce_candidate_eval_run(
            db_2, "football_1x2_bounded_loss", "1.2.0",
            config_path="config.toml",
        )
        assert artifact_1 is not None
        assert artifact_2 is not None
        # Both suites should fully pass
        assert artifact_1["passed"] is True
        assert artifact_2["passed"] is True


class TestConformancePipelineE2E:
    """R15 E2E: exercise run_conformance_pipeline.py end-to-end.

    Verifies the canonical wrapper wires baseline + candidate conformance
    artifacts into the real #40 paired evaluator, producing version-bound
    outputs without any lifecycle/config/live mutation.
    """

    @staticmethod
    def _build_full_fixture_db(db_path: Path) -> None:
        """Build a fixture DB with all tables needed by #40 paired evaluator."""
        import random
        conn = sqlite3.connect(db_path)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS strategy_definitions (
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
            CREATE TABLE IF NOT EXISTS markets (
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
            CREATE TABLE IF NOT EXISTS market_snapshots (
              id INTEGER PRIMARY KEY,
              market_id TEXT NOT NULL,
              captured_at TEXT NOT NULL,
              payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS research_runs (
              id TEXT PRIMARY KEY,
              market_id TEXT NOT NULL,
              phase TEXT NOT NULL,
              created_at TEXT NOT NULL,
              assessment_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS strategies (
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
            CREATE TABLE IF NOT EXISTS strategy_results (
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
            CREATE TABLE IF NOT EXISTS market_resolutions (
              market_id TEXT PRIMARY KEY,
              resolved_at TEXT NOT NULL,
              winning_outcome TEXT NOT NULL,
              source TEXT NOT NULL,
              payload_json TEXT NOT NULL
            );
            """
        )
        # Strategy definitions
        baseline_params = json.dumps({
            "minimum_top_probability": "0.38",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "2",
        })
        candidate_params = json.dumps({
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.08",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.20",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "0.80",
            "max_loss_fraction": "0.05",
            "minimum_evidence_sources": "2",
        })
        conn.executemany(
            """INSERT INTO strategy_definitions
               (id, strategy_key, version, lifecycle, payload_schema_version,
                parameters_json, code_revision, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (1, "football_1x2_bounded_loss", "1.1.1", "live", 2,
                 baseline_params, "rev1", "2026-01-01T00:00:00Z"),
                (2, "football_1x2_bounded_loss", "1.2.0", "shadow", 2,
                 candidate_params, "rev2", "2026-08-01T00:00:00Z"),
            ],
        )
        # 35 paired samples
        random.seed(42)
        for i in range(35):
            market_id = f"market_{i:04d}"
            research_id = f"research_{i:04d}"
            conn.execute(
                """INSERT INTO markets(market_id, event_id, league, title, starts_at,
                   rules, rules_verified, neg_risk, payload_json)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (market_id, f"event_{i}", "epl", f"Match {i}",
                 "2026-08-01T00:00:00Z", "rules", 1, 0, "{}"),
            )
            conn.execute(
                """INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)
                   VALUES(?, ?, ?, ?)""",
                (i + 1, market_id, "2026-08-01T00:00:00Z", "{}"),
            )
            conn.execute(
                """INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
                   VALUES(?, ?, ?, ?, ?)""",
                (research_id, market_id, "T24", "2026-08-01T00:00:00Z", "{}"),
            )
            conn.execute(
                """INSERT INTO market_resolutions(market_id, resolved_at, winning_outcome, source, payload_json)
                   VALUES(?, ?, ?, ?, ?)""",
                (market_id, "2026-08-10T12:00:00Z", "home_win", "polymarket", "{}"),
            )
            base_hit = 1 if (i + int(random.random() * 2)) % 2 == 0 else 0
            shadow_hit = 1 if i % 5 != 0 else 0
            for strat_id, def_id, hit, is_baseline in [
                (f"strat_base_{i:04d}", 1, base_hit, 1),
                (f"strat_shadow_{i:04d}", 2, shadow_hit, 0),
            ]:
                payload = json.dumps({"risk_budget_multiplier": "0.5"})
                conn.execute(
                    """INSERT INTO strategies(
                        id, research_id, market_id, mode, is_baseline, status, valid_until,
                        payload_json, strategy_definition_id, market_snapshot_id, decision_phase,
                        payload_schema_version, definition_lifecycle, parameters_json,
                        code_revision, created_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        strat_id, research_id, market_id, "decision", is_baseline,
                        "active", "2026-08-10T00:00:00Z", payload,
                        def_id, i + 1, "t24",
                        2, "live" if is_baseline else "shadow", "{}",
                        "rev1" if is_baseline else "rev2",
                        "2026-08-01T00:00:00Z",
                    ),
                )
                ret_per_share = "8.5" if hit else "-10.0"
                conn.execute(
                    """INSERT INTO strategy_results(
                        strategy_id, market_id, resolved_at, winning_outcome,
                        decision_hit, decision_return_per_share, execution_status,
                        executed_shares, executed_cost, fee_amount, payout, realized_pnl,
                        payload_json
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        strat_id, market_id, "2026-08-10T12:00:00Z", "home_win",
                        hit, ret_per_share, "executed",
                        "10", "10.0", "0.5", "18.5" if hit else "0",
                        "8.5" if hit else "-10.5",
                        "{}",
                    ),
                )
        conn.commit()
        conn.close()

    def test_pipeline_produces_version_bound_artifacts(self, tmp_path: Path) -> None:
        """run_conformance_pipeline.py produces a #40 report with RB evidence (R7 P0-1).

        R7 P0-1 changed the pipeline to use a shared canonical report producer.
        The pipeline no longer outputs separate baseline/candidate artifact files;
        instead it produces a single paired-eval-latest.json containing the
        full #40 report with baseline/candidate Eval evidence and ResearchBench/VetoBench
        metrics bound to the candidate version."""
        import subprocess
        import sys

        db_path = tmp_path / "trader.db"
        self._build_full_fixture_db(db_path)

        output_dir = tmp_path / "evolution" / "test-experiment"

        result = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parent.parent / "scripts" / "run_conformance_pipeline.py"),
                "--db", str(db_path),
                "--strategy-key", "football_1x2_bounded_loss",
                "--baseline-version", "1.1.1",
                "--candidate-version", "1.2.0",
                "--experiment-id", "test-exp-001",
                "--output-dir", str(output_dir),
            ],
            cwd=str(Path(__file__).resolve().parent.parent),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode in (0, 1), (
            f"Pipeline failed unexpectedly: stdout={result.stdout}, stderr={result.stderr}"
        )

        # 1. paired-eval-latest.json is produced by the shared canonical producer
        paired_path = output_dir / "paired-eval-latest.json"
        assert paired_path.exists(), f"Missing {paired_path}"
        paired_report = json.loads(paired_path.read_text())
        assert "evidence_bundle" in paired_report, (
            f"Missing evidence_bundle: {list(paired_report.keys())}"
        )
        assert "promotion_gate" in paired_report, (
            f"Missing promotion_gate: {list(paired_report.keys())}"
        )

        # 2. Baseline and candidate Eval evidence are included and version-bound
        bundle = paired_report["evidence_bundle"]
        assert bundle["baseline_strategy_version"] == "1.1.1"
        assert bundle["candidate_strategy_version"] == "1.2.0"
        assert "baseline_eval" in bundle
        assert "candidate_eval" in bundle
        
        baseline_eval = bundle["baseline_eval"]
        candidate_eval = bundle["candidate_eval"]
        if baseline_eval is not None:
            assert baseline_eval["strategy_key"] == "football_1x2_bounded_loss"
            assert baseline_eval["version"] == "1.1.1"
            # EvalEvidence contains: passed, pass_rate, veto_precision, veto_recall, false_veto_rate
            assert "passed" in baseline_eval
            assert "pass_rate" in baseline_eval
        if candidate_eval is not None:
            assert candidate_eval["strategy_key"] == "football_1x2_bounded_loss"
            assert candidate_eval["version"] == "1.2.0"
            assert "passed" in candidate_eval
            assert "pass_rate" in candidate_eval

        # 3. ResearchBench/VetoBench metrics provenance (R7 P0-2,
        # updated for the R8 P0 contract): RB artifacts are GLOBAL
        # research evidence, not per-strategy-version. When the local
        # research-bench corpus exists, the metrics must carry the
        # explicit ``_global: True`` marker (honest global evidence,
        # no fake version binding). When not global, the R7 P0-2
        # version-bound assertions still apply.
        researchbench_metrics = bundle.get("researchbench_metrics")
        if researchbench_metrics is not None:
            if researchbench_metrics.get("_global"):
                # R8 P0: global safety evidence — recognized by
                # _researchbench_provenance_ok; must NOT fabricate
                # strategy_key/version binding.
                assert researchbench_metrics["_global"] is True
            else:
                assert "strategy_key" in researchbench_metrics, (
                    f"RB metrics missing strategy_key: "
                    f"{list(researchbench_metrics.keys())}"
                )
                assert "version" in researchbench_metrics, (
                    f"RB metrics missing version: "
                    f"{list(researchbench_metrics.keys())}"
                )
                assert researchbench_metrics["strategy_key"] == (
                    "football_1x2_bounded_loss"
                )
                assert researchbench_metrics["version"] == "1.2.0"

        # 5. No lifecycle/config/live mutation — DB definitions unchanged
        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT version, lifecycle FROM strategy_definitions ORDER BY version"
        ).fetchall()
        conn.close()
        versions = {row[0]: row[1] for row in rows}
        assert versions.get("1.1.1") == "live"
        assert versions.get("1.2.0") == "shadow"
