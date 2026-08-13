"""Tests for generate_eval_artifacts (P0-1).

P0-1 fix: Candidate-specific Eval must come from a real candidate/version-specific
producer — never copied+relabeled from the production Eval.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from scripts.generate_eval_artifacts import (
    CANDIDATE_UNAVAILABLE,
    generate_eval_artifact,
    generate_and_write,
)




def _make_fixture_db(db_path: Path, strategy_key: str = "football_1x2_bounded_loss") -> None:
    """Create a minimal DB with strategy_definitions for lineage verification."""
    conn = sqlite3.connect(db_path)
    conn.executescript("""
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
    """)
    conn.executemany(
        "INSERT INTO strategy_definitions(id, strategy_key, version, lifecycle, payload_schema_version, parameters_json, code_revision, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1, strategy_key, "1.1.1", "live", 2, '{"minimum_top_probability": "0.42"}', "rev1", "2026-01-01T00:00:00Z"),
            (2, strategy_key, "1.2.0", "shadow", 2, '{"minimum_top_probability": "0.38"}', "rev2", "2026-08-01T00:00:00Z"),
        ],
    )
    conn.commit()
    conn.close()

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
        """With a real candidate Eval file and DB lineage, candidate artifact is written."""
        import hashlib
        output_dir = tmp_path / "eval-reports"
        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        # Write a real candidate Eval with full lineage metadata
        candidate_eval_dir = tmp_path / "candidate-evals"
        candidate_eval_dir.mkdir()
        candidate_eval_path = candidate_eval_dir / "candidate-1.2.0.json"
        params = '{"minimum_top_probability": "0.38"}'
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
            "strategy_definition_id": 2,
            "code_revision": "rev2",
            "parameters_hash": hashlib.sha256(params.encode()).hexdigest()[:16],
            "suite_hash": hashlib.sha256((params + "rev2" + "paired_eval_v1").encode()).hexdigest()[:16],
            "eval_run_id": "run_test_12345abcdef",
            "output_hash": "output_a1b2c3d4e5f6",
            "artifact_hash": "artifact_0987654321",
            "case_set_hash": "cases_a1b2c3d4e5f6",
        }))

        result = generate_and_write(
            db_path=db_path,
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
        assert "suite_hash" in candidate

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

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)
        output_dir = tmp_path / "eval-reports"
        result = generate_and_write(
            db_path=db_path,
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
