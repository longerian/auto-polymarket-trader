"""R10 tests: candidate Eval producer + eval_run_id/case_set_hash verification."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest


def _make_fixture_db(db_path: Path) -> None:
    """Create a minimal strategy_definitions table for testing."""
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
        """INSERT OR IGNORE INTO strategy_definitions
           (id, strategy_key, version, lifecycle, code_revision, parameters_json)
           VALUES (1, 'football_1x2_bounded_loss', '1.1.1', 'live', 'rev1',
                   '{"minimum_top_probability": "0.35"}')"""
    )
    conn.execute(
        """INSERT OR IGNORE INTO strategy_definitions
           (id, strategy_key, version, lifecycle, code_revision, parameters_json)
           VALUES (2, 'football_1x2_bounded_loss', '1.2.0', 'shadow', 'rev2',
                   '{"minimum_top_probability": "0.38"}')"""
    )
    conn.commit()
    conn.close()


class TestCandidateEvalProducer:
    """Test the deterministic candidate Eval producer."""

    def test_producer_computes_real_metrics(self, tmp_path: Path) -> None:
        """Producer runs eval suite and computes metrics from authoritative data."""
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        cases_path = Path("evals/datasets/smoke.json")
        traces_path = Path("evals/fixtures/smoke_traces.json")

        if not cases_path.exists() or not traces_path.exists():
            pytest.skip("eval datasets not available")

        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            cases_path=cases_path, traces_path=traces_path,
        )
        assert artifact is not None
        assert "passed" in artifact
        assert "pass_rate" in artifact
        assert "eval_run_id" in artifact
        assert "case_set_hash" in artifact
        assert len(artifact["eval_run_id"]) == 16
        assert len(artifact["case_set_hash"]) == 16
        assert artifact["strategy_definition_id"] == 2
        assert artifact["code_revision"] == "rev2"
        # case_results should have actual results
        assert len(artifact["case_results"]) > 0

    def test_producer_returns_none_for_missing_definition(self, tmp_path: Path) -> None:
        """Producer returns None if strategy definition not in DB."""
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        artifact = produce_candidate_eval_run(
            db_path, "nonexistent_strategy", "9.9.9",
        )
        assert artifact is None


class TestEvalRunIdVerification:
    """Test that verify_eval_lineage rejects artifacts without eval_run_id/case_set_hash."""

    def test_hand_written_json_without_eval_run_id_rejected(self, tmp_path: Path) -> None:
        """A hand-written JSON with all old lineage fields but no eval_run_id → rejected."""
        from scripts.generate_eval_artifacts import verify_eval_lineage

        params = '{"minimum_top_probability": "0.38"}'
        params_hash = hashlib.sha256(params.encode()).hexdigest()[:16]
        suite_hash = hashlib.sha256(
            (params + "rev2" + "paired_eval_v1").encode()
        ).hexdigest()[:16]

        # Forge an artifact with all OLD lineage fields + arbitrary good metrics
        # but NO eval_run_id or case_set_hash
        forged = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "strategy_definition_id": 2,
            "code_revision": "rev2",
            "parameters_hash": params_hash,
            "suite_hash": suite_hash,
            "passed": True,
            "pass_rate": 0.99,  # arbitrary good metrics
        }
        strategy_def = {
            "id": 2,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "parameters_json": params,
        }
        assert not verify_eval_lineage(forged, strategy_def)

    def test_hand_written_json_with_eval_run_id_accepted(self, tmp_path: Path) -> None:
        """A JSON with ALL lineage fields including eval_run_id → accepted."""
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
            "passed": True,
            "pass_rate": 0.94,
        }
        strategy_def = {
            "id": 2,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "parameters_json": params,
        }
        assert verify_eval_lineage(artifact, strategy_def)

    def test_empty_eval_run_id_rejected(self) -> None:
        """Empty string eval_run_id should be rejected."""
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
            "eval_run_id": "",  # empty!
            "case_set_hash": "0987654321fedcba",
        }
        strategy_def = {
            "id": 2,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "parameters_json": params,
        }
        assert not verify_eval_lineage(artifact, strategy_def)

    def test_empty_case_set_hash_rejected(self) -> None:
        """Empty string case_set_hash should be rejected."""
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
            "case_set_hash": "",  # empty!
        }
        strategy_def = {
            "id": 2,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "parameters_json": params,
        }
        assert not verify_eval_lineage(artifact, strategy_def)


class TestProduceCandidateEvalRejectsForged:
    """produce_candidate_eval() must reject hand-written JSON without eval_run_id."""

    def test_forged_json_without_run_id_rejected(self, tmp_path: Path) -> None:
        """produce_candidate_eval rejects JSON with old lineage but no eval_run_id."""
        from scripts.generate_eval_artifacts import produce_candidate_eval

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        params = '{"minimum_top_probability": "0.38"}'
        params_hash = hashlib.sha256(params.encode()).hexdigest()[:16]
        suite_hash = hashlib.sha256(
            (params + "rev2" + "paired_eval_v1").encode()
        ).hexdigest()[:16]

        # Forged: all old lineage fields correct, arbitrary good metrics, NO eval_run_id
        eval_path = tmp_path / "candidate.json"
        eval_path.write_text(json.dumps({
            "passed": True,
            "pass_rate": 0.99,
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "strategy_definition_id": 2,
            "code_revision": "rev2",
            "parameters_hash": params_hash,
            "suite_hash": suite_hash,
        }))

        result = produce_candidate_eval(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            candidate_eval_path=eval_path,
        )
        assert result is None  # rejected — no eval_run_id

    def test_real_producer_output_accepted(self, tmp_path: Path) -> None:
        """produce_candidate_eval accepts real producer output with eval_run_id."""
        from scripts.generate_eval_artifacts import produce_candidate_eval
        from scripts.run_candidate_eval import produce_candidate_eval_run

        db_path = tmp_path / "trader.db"
        _make_fixture_db(db_path)

        cases_path = Path("evals/datasets/smoke.json")
        traces_path = Path("evals/fixtures/smoke_traces.json")

        if not cases_path.exists() or not traces_path.exists():
            pytest.skip("eval datasets not available")

        # Produce real artifact
        artifact = produce_candidate_eval_run(
            db_path, "football_1x2_bounded_loss", "1.2.0",
            cases_path=cases_path, traces_path=traces_path,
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
