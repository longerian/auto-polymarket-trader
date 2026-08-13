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
           VALUES (2, 'football_1x2_bounded_loss', ?, 'shadow', 'rev2', ?)""",
        (version, params_json),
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
