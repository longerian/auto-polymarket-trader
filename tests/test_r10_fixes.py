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
