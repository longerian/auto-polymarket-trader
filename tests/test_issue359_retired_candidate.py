"""Issue #359: retired candidate must not break evolution review.

Covers three layers:
1. Tracker reconciliation helpers (find/close stale active experiments).
2. Evidence collector filters retired-candidate experiments from
   ``active_experiments`` and reports them in ``skipped_inactive_experiments``.
3. ``evaluate_shadow_experiment.py`` SKIPs gracefully (exit 3) instead of
   raising ``ValueError`` on a retired candidate.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from trader.evolution_evidence import collect_evidence
from trader.experiment_tracker import (
    ACTIVE_STATUSES,
    PROMOTED,
    RETIRED,
    ExperimentRecord,
    close_stale_active_experiments,
    find_stale_active_experiments,
    save_experiment,
)
from trader.storage import Storage

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def tmp_db(tmp_path: Path) -> Path:
    db = Storage.open(tmp_path / "test.db")
    db.initialize()
    with db.transaction() as conn:
        for row_id, key, version, lifecycle in (
            (9001, "k_retired", "1.2.0", "retired"),
            (9002, "k_live", "1.2.0", "live"),
            (9003, "k_shadow", "1.2.0", "shadow"),
            (9004, "k_paper", "1.2.0", "paper"),
        ):
            conn.execute(
                "INSERT INTO strategy_definitions(id, strategy_key, version,"
                " lifecycle, payload_schema_version, parameters_json,"
                " code_revision, created_at) VALUES (?, ?, ?, ?, 1, '{}',"
                " 'r1', '2026-09-01T00:00:00Z')",
                (row_id, key, version, lifecycle),
            )
    db.conn.close()
    return tmp_path / "test.db"


@pytest.fixture()
def tracker_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tracker"
    d.mkdir()
    return d


def _record(experiment_id: str, key: str, status: str = "hold") -> ExperimentRecord:
    return ExperimentRecord(
        experiment_id=experiment_id,
        proposal_id=f"prop-{experiment_id}",
        proposal_fingerprint=f"fp-{experiment_id}",
        strategy_key=key,
        base_version="1.1.1",
        shadow_version="1.2.0",
        hypothesis="h",
        falsification="f",
        parameter_changes={},
        created_at="2026-09-01T00:00:00Z",
        status=status,
    )


def _populate(tracker_dir: Path) -> None:
    save_experiment(_record("exp-retired", "k_retired"), tracker_dir)
    save_experiment(_record("exp-shadow", "k_shadow"), tracker_dir)
    save_experiment(_record("exp-paper", "k_paper"), tracker_dir)
    # Unknown candidate definition — must never be auto-closed.
    save_experiment(_record("exp-unknown", "k_missing"), tracker_dir)
    # Already terminal — untouched.
    save_experiment(_record("exp-closed", "k_retired", status="retired"), tracker_dir)
    # Candidate promoted to live via CLI — must close as promoted, not retired.
    save_experiment(_record("exp-live", "k_live"), tracker_dir)


# ── 1. Tracker reconciliation ───────────────────────────────────────────


def test_find_stale_active_experiments(tmp_db: Path, tracker_dir: Path):
    _populate(tracker_dir)
    stale, unverifiable = find_stale_active_experiments(tmp_db, tracker_dir)
    assert sorted(r.experiment_id for r in stale) == ["exp-live", "exp-retired"]
    assert [r.experiment_id for r in unverifiable] == ["exp-unknown"]


def test_close_stale_active_experiments_is_idempotent(
    tmp_db: Path, tracker_dir: Path
):
    _populate(tracker_dir)
    report = close_stale_active_experiments(tmp_db, tracker_dir)
    assert report["closed"] == ["exp-retired"]
    assert report["promoted"] == ["exp-live"]
    assert report["unverifiable"] == ["exp-unknown"]

    import trader.experiment_tracker as et

    records = {r.experiment_id: r for r in et.list_experiments(tracker_dir)}
    assert records["exp-retired"].status == RETIRED
    assert records["exp-live"].status == PROMOTED
    assert records["exp-shadow"].status in ACTIVE_STATUSES
    assert records["exp-paper"].status in ACTIVE_STATUSES
    assert records["exp-unknown"].status in ACTIVE_STATUSES
    assert records["exp-closed"].status == RETIRED

    # Second run closes nothing (idempotent).
    report2 = close_stale_active_experiments(tmp_db, tracker_dir)
    assert report2["closed"] == []
    assert report2["promoted"] == []
    assert report2["unverifiable"] == ["exp-unknown"]


# ── 2. Evidence collector filter ────────────────────────────────────────


def test_collect_evidence_excludes_retired_candidate(
    tmp_db: Path, tracker_dir: Path, tmp_path: Path
):
    _populate(tracker_dir)
    experiments_dir = tracker_dir.parent
    evidence = collect_evidence(tmp_db, experiments_dir=experiments_dir)
    active_ids = {e["experiment_id"] for e in evidence["active_experiments"]}
    assert "exp-retired" not in active_ids
    assert "exp-live" not in active_ids
    assert {"exp-shadow", "exp-paper", "exp-unknown"} <= active_ids
    skipped = {
        s["experiment_id"] for s in evidence["skipped_inactive_experiments"]
    }
    assert skipped == {"exp-live", "exp-retired"}
    reason = evidence["skipped_inactive_experiments"][0]["reason"]
    assert "terminal" in reason


# ── 3. Evaluate script graceful SKIP ────────────────────────────────────


def test_evaluate_script_skips_retired_candidate(
    tmp_db: Path, tmp_path: Path
):
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "evaluate_shadow_experiment.py"),
            "--db",
            str(tmp_db),
            "--strategy-key",
            "k_retired",
            "--baseline-version",
            "1.1.1",
            "--candidate-version",
            "1.2.0",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 3, result.stderr
    assert "SKIP" in result.stderr
    assert "retired" in result.stderr
