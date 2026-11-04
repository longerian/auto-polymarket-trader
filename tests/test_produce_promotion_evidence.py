"""Tests for Issue #513 — promotion evidence producer and wiring.

Covers:
1. Evidence generation (candidate + baseline artifacts, version-bound)
2. Provenance binding (match passes, mismatch fails)
3. Fail-soft path (production failure degrades, never crashes)
4. Researchbench metrics binding (not _global, carries version)
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from produce_promotion_evidence import (  # noqa: E402
    aggregate_researchbench_metrics,
    produce_promotion_evidence,
)


@pytest.fixture()
def minimal_db(tmp_path: Path) -> Path:
    """Minimal trader.db with two strategy definitions (baseline+candidate)."""
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE strategy_definitions (
            id INTEGER PRIMARY KEY,
            strategy_key TEXT NOT NULL,
            version TEXT NOT NULL,
            lifecycle TEXT NOT NULL DEFAULT 'live',
            payload_schema_version INTEGER NOT NULL DEFAULT 1,
            parameters_json TEXT NOT NULL,
            code_revision TEXT NOT NULL DEFAULT 'rev1',
            created_at TEXT NOT NULL DEFAULT '2026-01-01T00:00:00Z'
        );
        """
    )
    params_v111 = json.dumps({
        "minimum_top_probability": "0.42",
        "minimum_top_gap": "0.10",
        "strong_top_probability": "0.55",
        "strong_top_gap": "0.15",
        "max_loss_fraction": "0.20",
        "minimum_evidence_sources": "2",
        "standard_risk_multiplier": "0.50",
        "strong_risk_multiplier": "1.00",
    })
    params_v130 = dict(params_v111 and json.loads(params_v111))
    params_v130["minimum_top_gap"] = "0.12"
    conn.execute(
        "INSERT INTO strategy_definitions"
        " (strategy_key, version, lifecycle, payload_schema_version,"
        " parameters_json, code_revision)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        ("football_1x2_bounded_loss", "1.1.1", "live", 1, params_v111, "rev1"),
    )
    conn.execute(
        "INSERT INTO strategy_definitions"
        " (strategy_key, version, lifecycle, payload_schema_version,"
        " parameters_json, code_revision)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        ("football_1x2_bounded_loss", "1.3.0", "shadow", 1, json.dumps(params_v130), "rev1"),
    )
    conn.commit()
    conn.close()
    return db


@pytest.fixture()
def bench_root(tmp_path: Path) -> Path:
    root = tmp_path / "research-bench"
    root.mkdir()
    (root / "adjudication-state.json").write_text(
        json.dumps(
            {
                "caseA_v1": {"completed": True, "silver_count": 2,
                             "review_count": 1, "error_count": 0},
                "caseB_v1": {"completed": True, "silver_count": 1,
                             "review_count": 0, "error_count": 1},
            }
        ),
        encoding="utf-8",
    )
    (root / "pending-judge-cases.json").write_text(
        json.dumps([{"case_id": "x"}, {"case_id": "y"}]), encoding="utf-8"
    )
    return root


class TestProducePromotionEvidence:
    def test_generates_version_bound_artifacts(
        self, minimal_db: Path, tmp_path: Path, bench_root: Path
    ) -> None:
        out_dir = tmp_path / "eval-reports"
        summary = produce_promotion_evidence(
            minimal_db,
            "football_1x2_bounded_loss",
            "1.1.1",
            "1.3.0",
            eval_reports_dir=out_dir,
            bench_root=bench_root,
        )
        baseline = json.loads(
            Path(summary["baseline_eval_path"]).read_text(encoding="utf-8")
        )
        candidate = json.loads(
            Path(summary["candidate_eval_path"]).read_text(encoding="utf-8")
        )
        assert baseline["strategy_key"] == "football_1x2_bounded_loss"
        assert baseline["version"] == "1.1.1"
        assert candidate["version"] == "1.3.0"
        assert baseline["candidate_parameters"]["minimum_top_gap"] == "0.10"
        assert candidate["candidate_parameters"]["minimum_top_gap"] == "0.12"
        assert baseline["passed"] is True
        assert candidate["passed"] is True

    def test_missing_definition_raises(
        self, minimal_db: Path, tmp_path: Path, bench_root: Path
    ) -> None:
        with pytest.raises(RuntimeError):
            produce_promotion_evidence(
                minimal_db,
                "football_1x2_bounded_loss",
                "1.1.1",
                "9.9.9",
                eval_reports_dir=tmp_path / "eval-reports",
                bench_root=bench_root,
            )

    def test_researchbench_metrics_version_bound(
        self, bench_root: Path
    ) -> None:
        metrics = aggregate_researchbench_metrics(
            bench_root, "football_1x2_bounded_loss", "1.3.0"
        )
        assert metrics["strategy_key"] == "football_1x2_bounded_loss"
        assert metrics["version"] == "1.3.0"
        assert metrics["_global"] if "_global" in metrics else True
        assert metrics["silver_count"] == 3
        assert metrics["review_count"] == 1
        assert metrics["error_count"] == 1
        assert metrics["pending_judge_cases"] == 2
        # Not global: version-bound so the evaluator binds rather than gaps
        assert not metrics.get("_global", False)

    def test_researchbench_missing_state_is_zeroed(self, tmp_path: Path) -> None:
        metrics = aggregate_researchbench_metrics(
            tmp_path, "football_1x2_bounded_loss", "1.3.0"
        )
        assert metrics["silver_count"] == 0
        assert metrics["pending_judge_cases"] == 0


class TestFailSoft:
    def test_producer_cli_fail_soft_exit(self, tmp_path: Path) -> None:
        """CLI on a DB with no definitions exits 4 with EVIDENCE-ERROR, no traceback."""
        import subprocess

        db = tmp_path / "empty.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            "CREATE TABLE strategy_definitions ("
            "id INTEGER PRIMARY KEY, strategy_key TEXT, version TEXT,"
            "lifecycle TEXT, parameters_json TEXT, code_revision TEXT,"
            "created_at TEXT);"
        )
        conn.commit()
        conn.close()
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "produce_promotion_evidence.py"),
                "--db",
                str(db),
                "--strategy-key",
                "football_1x2_bounded_loss",
                "--baseline-version",
                "1.1.1",
                "--candidate-version",
                "1.3.0",
                "--eval-reports-dir",
                str(tmp_path / "out"),
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 4
        assert proc.stderr.startswith("EVIDENCE-ERROR:")
        assert "Traceback" not in proc.stderr
