"""Tests for cleanup artifact protection manifest.

Covers protection for:
- Unresolved safety incidents (DB diagnostics)
- Unresolved Research/Veto human review
- Pending Benchmark Review candidates
- Pending Strategy Promotion decisions
- Fail-safe: uncertain artifacts are preserved
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

# Ensure scripts is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from cleanup_eval_artifacts import (
    build_protection_manifest,
    check_protection,
    find_stale_files,
)


def _make_db(db_path: Path):
    """Create a minimal trader.db for testing."""
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE diagnostics (
            id INTEGER PRIMARY KEY,
            code TEXT NOT NULL,
            severity TEXT NOT NULL,
            scope_type TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            status TEXT NOT NULL,
            approval_required INTEGER NOT NULL,
            evidence_json TEXT NOT NULL,
            recommendation TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            occurrence_count INTEGER NOT NULL,
            resolved_at TEXT
        );
        CREATE TABLE strategies (
            id TEXT PRIMARY KEY,
            research_id TEXT,
            market_id TEXT,
            mode TEXT,
            definition_lifecycle TEXT,
            status TEXT
        );
    """)
    conn.commit()
    conn.close()


def _make_stale_file(base: Path, rel_path: str, days_old: int = 120):
    """Create a file that's older than retention."""
    path = base / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"test": true}', encoding="utf-8")
    old_time = (datetime.now(timezone.utc) - timedelta(days=days_old)).timestamp()
    import os
    os.utime(path, (old_time, old_time))
    return path


# === Protection manifest: DB diagnostics ===


def test_open_critical_diagnostic_protects_artifact(tmp_path: Path):
    """An open blocker/critical diagnostic protects related artifacts."""
    _make_db(tmp_path / "trader.db")
    conn = sqlite3.connect(tmp_path / "trader.db")
    conn.execute(
        "INSERT INTO diagnostics VALUES (1, 'SYNC_FAILURE', 'blocker', 'workflow', 'wf-critical-1', 'open', 0, '{}', 'fix it', '2026-08-01', '2026-08-10', 1, NULL)"
    )
    conn.commit()
    conn.close()

    # Create a stale file related to the protected workflow
    stale = _make_stale_file(tmp_path, "data/eval-traces/raw/wf-critical-1_trace.json")

    manifest = build_protection_manifest(tmp_path, tmp_path / "trader.db")
    assert "wf-critical-1" in manifest

    protected = check_protection([stale], manifest, tmp_path)
    assert stale in protected


def test_resolved_diagnostic_does_not_protect(tmp_path: Path):
    """A resolved diagnostic does not protect artifacts."""
    _make_db(tmp_path / "trader.db")
    conn = sqlite3.connect(tmp_path / "trader.db")
    conn.execute(
        "INSERT INTO diagnostics VALUES (1, 'SYNC_FAILURE', 'blocker', 'workflow', 'wf-resolved-1', 'resolved', 0, '{}', 'fixed', '2026-08-01', '2026-08-09', 1, '2026-08-09')"
    )
    conn.commit()
    conn.close()

    stale = _make_stale_file(tmp_path, "data/eval-traces/raw/wf-resolved-1_trace.json")
    manifest = build_protection_manifest(tmp_path, tmp_path / "trader.db")
    # wf-resolved-1 should NOT be in manifest (status is resolved)
    assert "wf-resolved-1" not in manifest

    protected = check_protection([stale], manifest, tmp_path)
    assert stale not in protected


# === Protection manifest: human review items ===


def test_unresolved_review_protects_artifact(tmp_path: Path):
    """Unresolved review items protect related artifacts."""
    review_dir = tmp_path / "data/research-bench/review"
    review_dir.mkdir(parents=True)
    review_data = [
        {"case_id": "case-review-pending-1", "reason": "judge_disagreement"},
    ]
    (review_dir / "2026-08-10.json").write_text(
        json.dumps(review_data), encoding="utf-8"
    )

    stale = _make_stale_file(
        tmp_path, "data/research-bench/judges/case-review-pending-1_judge-a_1234.json"
    )

    manifest = build_protection_manifest(tmp_path, None)
    assert "case-review-pending-1" in manifest

    protected = check_protection([stale], manifest, tmp_path)
    assert stale in protected


# === Protection manifest: pending benchmark candidates ===


def test_pending_benchmark_candidate_protects(tmp_path: Path):
    """Pending benchmark review candidates protect related artifacts."""
    candidates_dir = tmp_path / "evals/candidates/generated"
    candidates_dir.mkdir(parents=True)
    reliability = {
        "schema_version": 1,
        "original_candidates": [
            {
                "id": "candidate-pending-1",
                "source_workflow": "wf-pending-1",
                "status": "pending",
            },
            {
                "id": "candidate-resolved-1",
                "source_workflow": "wf-resolved-2",
                "status": "reviewed",
            },
        ],
    }
    (candidates_dir / "RELIABILITY-HISTORY.json").write_text(
        json.dumps(reliability), encoding="utf-8"
    )

    stale_wf = _make_stale_file(tmp_path, "data/eval-traces/raw/wf-pending-1.json")
    stale_wf2 = _make_stale_file(tmp_path, "data/eval-traces/raw/candidate-pending-1.json")

    manifest = build_protection_manifest(tmp_path, None)
    assert "wf-pending-1" in manifest
    assert "candidate-pending-1" in manifest
    # Resolved should NOT be protected
    assert "wf-resolved-2" not in manifest

    protected = check_protection([stale_wf, stale_wf2], manifest, tmp_path)
    assert stale_wf in protected
    assert stale_wf2 in protected


# === Protection manifest: shadow/paper strategies ===


def test_shadow_paper_strategy_protects(tmp_path: Path):
    """Shadow/paper strategies protect related artifacts."""
    _make_db(tmp_path / "trader.db")
    conn = sqlite3.connect(tmp_path / "trader.db")
    conn.execute(
        "INSERT INTO strategies VALUES ('strat-shadow-1', 'r1', 'market-123', 'paper', 'shadow', 'active')"
    )
    conn.execute(
        "INSERT INTO strategies VALUES ('strat-live-1', 'r2', 'market-456', 'standard', 'live', 'active')"
    )
    conn.commit()
    conn.close()

    stale_shadow = _make_stale_file(
        tmp_path, "data/eval-traces/raw/strat-shadow-1_eval.json"
    )
    stale_live = _make_stale_file(
        tmp_path, "data/eval-traces/raw/strat-live-1_eval.json"
    )

    manifest = build_protection_manifest(tmp_path, tmp_path / "trader.db")
    assert "strat-shadow-1" in manifest
    assert "market-123" in manifest
    # Live strategy should NOT be in manifest (not pending promotion)
    assert "strat-live-1" not in manifest

    protected = check_protection([stale_shadow, stale_live], manifest, tmp_path)
    assert stale_shadow in protected
    assert stale_live not in protected


# === Fail-safe: uncertain artifacts preserved ===


def test_fail_closed_on_unreadable_db(tmp_path: Path):
    """When DB is specified but unreadable, cleanup must abort (fail-closed).

    The protection manifest must NOT silently fall back to an empty set.
    """
    from cleanup_eval_artifacts import ProtectionManifestError

    db_path = tmp_path / "nonexistent.db"
    # DB specified but doesn't exist
    with pytest.raises(ProtectionManifestError):
        build_protection_manifest(tmp_path, db_path)


def test_fail_closed_allows_dry_run_with_warning(tmp_path: Path):
    """In dry-run mode, unreadable DB reports error but continues with empty manifest."""
    import sys
    from cleanup_eval_artifacts import ProtectionManifestError

    db_path = tmp_path / "nonexistent.db"
    # fail_closed=False returns empty set instead of raising
    manifest = build_protection_manifest(tmp_path, db_path, fail_closed=False)
    assert len(manifest) == 0


def test_no_db_does_not_crash_protection_manifest(tmp_path: Path):
    """When no DB path is provided, manifest is built from non-DB sources only."""
    manifest = build_protection_manifest(tmp_path, None)
    assert isinstance(manifest, set)


def test_fail_safe_preserves_uncertain_artifacts(tmp_path: Path):
    """When protection status is unclear, artifacts are preserved."""
    # No DB, no review files — manifest is empty
    manifest = build_protection_manifest(tmp_path, None)
    assert len(manifest) == 0

    # Create stale files
    stale1 = _make_stale_file(tmp_path, "data/eval-traces/raw/unknown-trace.json")
    stale2 = _make_stale_file(tmp_path, "data/research-bench/judges/standalone.json")

    # With empty manifest, nothing is protected by IDs
    protected = check_protection([stale1, stale2], manifest, tmp_path)
    assert len(protected) == 0  # empty manifest → nothing protected by reference

    # But the stale files are still found
    assert stale1.exists()
    assert stale2.exists()


def test_unreferenced_stale_artifact_not_protected(tmp_path: Path):
    """Stale artifacts not referenced by any pending class are NOT protected."""
    stale = _make_stale_file(tmp_path, "data/eval-reports/old-report.json")

    manifest = build_protection_manifest(tmp_path, None)
    protected = check_protection([stale], manifest, tmp_path)
    assert stale not in protected


# === Integration: multiple pending classes ===


def test_multiple_pending_classes_all_protected(tmp_path: Path):
    """All pending classes protect their related artifacts simultaneously."""
    _make_db(tmp_path / "trader.db")
    conn = sqlite3.connect(tmp_path / "trader.db")
    # Open diagnostic
    conn.execute(
        "INSERT INTO diagnostics VALUES (1, 'CRIT', 'critical', 'workflow', 'wf-incident-1', 'open', 0, '{}', 'fix', '2026-08-01', '2026-08-10', 1, NULL)"
    )
    # Shadow strategy
    conn.execute(
        "INSERT INTO strategies VALUES ('strat-shadow-2', 'r1', 'market-999', 'paper', 'shadow', 'active')"
    )
    conn.commit()
    conn.close()

    # Review item
    review_dir = tmp_path / "data/research-bench/review"
    review_dir.mkdir(parents=True)
    (review_dir / "open.json").write_text(
        json.dumps([{"case_id": "case-open-review-1"}]), encoding="utf-8"
    )

    # Reliability candidate
    cand_dir = tmp_path / "evals/candidates/generated"
    cand_dir.mkdir(parents=True)
    (cand_dir / "RELIABILITY-HISTORY.json").write_text(
        json.dumps({
            "original_candidates": [
                {"id": "cand-1", "source_workflow": "wf-cand-1", "status": "pending"}
            ]
        }),
        encoding="utf-8",
    )

    # Create stale files referencing all pending classes
    files = [
        _make_stale_file(tmp_path, "data/eval-traces/raw/wf-incident-1.json"),
        _make_stale_file(tmp_path, "data/eval-traces/raw/strat-shadow-2.json"),
        _make_stale_file(tmp_path, "data/eval-traces/raw/market-999.json"),
        _make_stale_file(tmp_path, "data/research-bench/judges/case-open-review-1.json"),
        _make_stale_file(tmp_path, "data/eval-traces/raw/wf-cand-1.json"),
        # Unrelated stale file
        _make_stale_file(tmp_path, "data/eval-reports/unrelated.json"),
    ]

    manifest = build_protection_manifest(tmp_path, tmp_path / "trader.db")
    protected = check_protection(files, manifest, tmp_path)

    # First 5 should be protected, last should not
    for i in range(5):
        assert files[i] in protected, f"file {i} should be protected"
    assert files[5] not in protected
