"""Tests for generate_eval_artifacts (P0-6)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.generate_eval_artifacts import generate_eval_artifact, generate_and_write


class TestGenerateEvalArtifacts:
    def test_artifact_includes_strategy_key_and_version(self) -> None:
        """Artifact must include strategy_key and version for provenance check."""
        artifact = generate_eval_artifact(
            "football_1x2_bounded_loss",
            "1.1.1",
            production_eval={"passed": True, "pass_rate": 0.92},
        )
        assert artifact["strategy_key"] == "football_1x2_bounded_loss"
        assert artifact["version"] == "1.1.1"
        assert artifact["passed"] is True

    def test_artifact_includes_trajectory(self) -> None:
        """Artifact includes trajectory eval data when available."""
        artifact = generate_eval_artifact(
            "football_1x2_bounded_loss",
            "1.1.1",
            production_eval={"passed": True},
            trajectory_eval={"passed": True, "pass_rate": 0.88},
        )
        assert artifact["trajectory"]["passed"] is True

    def test_generate_and_write_creates_files(self, tmp_path: Path) -> None:
        """generate_and_write creates baseline and candidate artifact files."""
        output_dir = tmp_path / "eval-reports"
        result = generate_and_write(
            db_path=tmp_path / "trader.db",
            config_path="config.toml",
            strategy_key="football_1x2_bounded_loss",
            baseline_version="1.1.1",
            candidate_version="1.2.0",
            output_dir=output_dir,
        )
        assert "baseline_artifact" in result
        assert "candidate_artifact" in result

        # Load and verify
        baseline = json.loads(Path(result["baseline_artifact"]).read_text())
        candidate = json.loads(Path(result["candidate_artifact"]).read_text())

        assert baseline["strategy_key"] == "football_1x2_bounded_loss"
        assert baseline["version"] == "1.1.1"
        assert candidate["strategy_key"] == "football_1x2_bounded_loss"
        assert candidate["version"] == "1.2.0"

    def test_artifact_fail_closed_on_missing_production(self) -> None:
        """Missing production eval → artifact still written, but with defaults."""
        artifact = generate_eval_artifact(
            "football_1x2_bounded_loss",
            "1.1.1",
        )
        # No production eval data → artifact has strategy_key/version but no "passed"
        # The promotion gate will treat missing "passed" as fail-closed HOLD
        assert artifact["strategy_key"] == "football_1x2_bounded_loss"
        assert artifact["version"] == "1.1.1"

    def test_artifacts_version_bound_provenance(self, tmp_path: Path) -> None:
        """Generated artifacts pass _eval_version_matches check."""
        from trader.promotion_gate import load_eval_evidence
        from trader.paired_evaluator import _eval_version_matches

        output_dir = tmp_path / "eval-reports"
        result = generate_and_write(
            db_path=tmp_path / "trader.db",
            config_path="config.toml",
            strategy_key="football_1x2_bounded_loss",
            baseline_version="1.1.1",
            candidate_version="1.2.0",
            output_dir=output_dir,
        )

        baseline_eval = load_eval_evidence(result["baseline_artifact"])
        candidate_eval = load_eval_evidence(result["candidate_artifact"])

        assert _eval_version_matches(baseline_eval, "football_1x2_bounded_loss", "1.1.1")
        assert _eval_version_matches(candidate_eval, "football_1x2_bounded_loss", "1.2.0")
