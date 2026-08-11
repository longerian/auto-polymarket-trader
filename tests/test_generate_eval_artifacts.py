"""Tests for generate_eval_artifacts (P0-1).

P0-1 fix: Candidate-specific Eval must come from a real candidate/version-specific
producer — never copied+relabeled from the production Eval.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.generate_eval_artifacts import (
    CANDIDATE_UNAVAILABLE,
    generate_eval_artifact,
    generate_and_write,
)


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

    def test_generate_and_write_baseline_only_no_candidate(self, tmp_path: Path) -> None:
        """Without candidate_eval_path, candidate is CANDIDATE_UNAVAILABLE."""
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
        assert result["candidate_artifact"] == CANDIDATE_UNAVAILABLE

        # Baseline should exist and be valid
        baseline = json.loads(Path(result["baseline_artifact"]).read_text())
        assert baseline["strategy_key"] == "football_1x2_bounded_loss"
        assert baseline["version"] == "1.1.1"

    def test_generate_and_write_with_real_candidate(self, tmp_path: Path) -> None:
        """With a real candidate Eval file, candidate artifact is written."""
        output_dir = tmp_path / "eval-reports"
        # Write a real candidate Eval
        candidate_eval_dir = tmp_path / "candidate-evals"
        candidate_eval_dir.mkdir()
        candidate_eval_path = candidate_eval_dir / "candidate-1.2.0.json"
        candidate_eval_path.write_text(json.dumps({
            "passed": True,
            "pass_rate": 0.94,
            "veto_metrics": {
                "veto_precision": 0.88,
                "veto_recall": 0.75,
                "false_veto_rate": 0.12,
            },
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
        }))

        result = generate_and_write(
            db_path=tmp_path / "trader.db",
            config_path="config.toml",
            strategy_key="football_1x2_bounded_loss",
            baseline_version="1.1.1",
            candidate_version="1.2.0",
            output_dir=output_dir,
            candidate_eval_path=candidate_eval_path,
        )
        assert result["candidate_artifact"] != CANDIDATE_UNAVAILABLE
        candidate = json.loads(Path(result["candidate_artifact"]).read_text())
        assert candidate["strategy_key"] == "football_1x2_bounded_loss"
        assert candidate["version"] == "1.2.0"
        assert candidate["pass_rate"] == 0.94

    def test_candidate_rejected_on_version_mismatch(self, tmp_path: Path) -> None:
        """Candidate Eval with wrong version → CANDIDATE_UNAVAILABLE."""
        output_dir = tmp_path / "eval-reports"
        candidate_eval_dir = tmp_path / "candidate-evals"
        candidate_eval_dir.mkdir()
        candidate_eval_path = candidate_eval_dir / "candidate-wrong.json"
        candidate_eval_path.write_text(json.dumps({
            "passed": True,
            "pass_rate": 0.94,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "9.9.9",  # wrong version
        }))

        result = generate_and_write(
            db_path=tmp_path / "trader.db",
            config_path="config.toml",
            strategy_key="football_1x2_bounded_loss",
            baseline_version="1.1.1",
            candidate_version="1.2.0",
            output_dir=output_dir,
            candidate_eval_path=candidate_eval_path,
        )
        assert result["candidate_artifact"] == CANDIDATE_UNAVAILABLE

    def test_candidate_rejected_on_strategy_mismatch(self, tmp_path: Path) -> None:
        """Candidate Eval with wrong strategy_key → CANDIDATE_UNAVAILABLE."""
        output_dir = tmp_path / "eval-reports"
        candidate_eval_dir = tmp_path / "candidate-evals"
        candidate_eval_dir.mkdir()
        candidate_eval_path = candidate_eval_dir / "candidate-wrong-strat.json"
        candidate_eval_path.write_text(json.dumps({
            "passed": True,
            "pass_rate": 0.94,
            "strategy_key": "wrong_strategy",
            "version": "1.2.0",
        }))

        result = generate_and_write(
            db_path=tmp_path / "trader.db",
            config_path="config.toml",
            strategy_key="football_1x2_bounded_loss",
            baseline_version="1.1.1",
            candidate_version="1.2.0",
            output_dir=output_dir,
            candidate_eval_path=candidate_eval_path,
        )
        assert result["candidate_artifact"] == CANDIDATE_UNAVAILABLE

    def test_artifact_fail_closed_on_missing_production(self) -> None:
        """Missing production eval → artifact still written, but with defaults."""
        artifact = generate_eval_artifact(
            "football_1x2_bounded_loss",
            "1.1.1",
        )
        assert artifact["strategy_key"] == "football_1x2_bounded_loss"
        assert artifact["version"] == "1.1.1"

    def test_baseline_artifact_version_bound_provenance(self, tmp_path: Path) -> None:
        """Generated baseline artifact passes _eval_version_matches check."""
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
        assert _eval_version_matches(baseline_eval, "football_1x2_bounded_loss", "1.1.1")

    def test_no_relabeling_generic_production_eval(self, tmp_path: Path) -> None:
        """P0-1: Must not copy+relabel production Eval as candidate.

        The old code copied the same production Eval to both baseline and
        candidate files, only changing the version field. This test verifies
        that this relabeling does not happen.
        """
        output_dir = tmp_path / "eval-reports"
        result = generate_and_write(
            db_path=tmp_path / "trader.db",
            config_path="config.toml",
            strategy_key="football_1x2_bounded_loss",
            baseline_version="1.1.1",
            candidate_version="1.2.0",
            output_dir=output_dir,
            # No candidate_eval_path → should be CANDIDATE_UNAVAILABLE
        )
        # Candidate must be unavailable, not a relabeled copy
        assert result["candidate_artifact"] == CANDIDATE_UNAVAILABLE
