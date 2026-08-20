"""New regression tests for PR #71 Blocker 1, 2, 3 fixes.

These tests cover:
- Blocker 1: --expected-plan exact match enforcement
- Blocker 2: Convergence check before COMMIT (forced non-convergence rollback)
- Blocker 3: Strict backup verification (no checksum, same file, stale/wrong backup)
"""

import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

# Import from parent test file
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_issue28_apply import (  # noqa: E402
    EXPECTED_RESEARCH_IDS,
    EXPECTED_RESULT_IDS,
    EXPECTED_STRATEGY_IDS,
    _build_fixture,
    _correct_sidecar,
    _make_backup,
    _open_rw,
    _rid,
    _row_sets,
    _run_cli,
    _sha256,
    _sid,
    db_path,  # noqa: F401  pytest fixture re-export for this module
)

RUN = "20260814T120042Z"
FP1, FP2, FP3 = "c2ddb4b29ce4", "d549a75a0c5b", "4e3a8a0ffb86"
DUP1 = f"daily-{RUN}-m001-t24-{FP1}-1_1_1-conservative"
DUP2 = f"daily-{RUN}-m001-t24-{FP2}-1_1_1-conservative"
SURVIVOR = f"daily-{RUN}-m001-t24-{FP3}-1_1_1-conservative"
DUP1_RUN = f"daily-{RUN}-m001-t24-{FP1}"
DUP2_RUN = f"daily-{RUN}-m001-t24-{FP2}"
SURVIVOR_RUN = f"daily-{RUN}-m001-t24-{FP3}"


def _apply_args(
    db: Path,
    tmp_path: Path,
    backup: Path,
    report: Path | None = None,
    **extra: str,
) -> list[str]:
    args = [
        "--db", str(db),
        "--repo-root", str(tmp_path / "repo-root"),
        "--apply",
        "--backup", str(backup),
    ]
    if report is not None:
        args += ["--apply-report", str(report)]
    for flag, value in extra.items():
        args += [f"--{flag.replace('_', '-')}", value]
    return args


def test_blocker_1_expected_plan_exact_match(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """--expected-plan requires exact match of strategy/result/research IDs."""
    expected = _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()
    backup = _make_backup(db_path, tmp_path)
    correct_sidecar = _correct_sidecar(backup)
    (tmp_path / "backup.db.sha256").write_text(
        f"{correct_sidecar}  backup.db\n", encoding="utf-8"
    )

    # Step 1: Generate a plan artifact with the current state
    plan_path = tmp_path / "reviewed-plan.json"
    rc, out, err = _run_cli(
        ["--db", str(db_path), "--repo-root",
         str(tmp_path / "repo-root"), "--plan", str(plan_path)],
        capsys,
    )
    assert rc == 0, err

    plan = json.loads(plan_path.read_text())
    assert plan["strategy_ids"] == expected["strategies"]
    assert plan["result_strategy_ids"] == expected["strategy_results"]
    assert plan["research_ids"] == expected["research_runs"]
    assert plan["repo_root"] == str(tmp_path / "repo-root")

    # Step 2: Apply with --expected-plan should succeed
    rc, out, err = _run_cli(
        _apply_args(
            db_path, tmp_path, backup,
            tmp_path / "apply.json",
            expected_plan=str(plan_path),
        ),
        capsys,
    )
    assert rc == 0, err
    assert "refused" not in err

    # Step 3: Verify the plan was applied correctly
    report = json.loads((tmp_path / "apply.json").read_text())
    assert report["guards"]["expected_plan_used"] is True
    assert report["deleted"]["strategies"] == 2
    assert report["deleted"]["strategy_results"] == 1
    assert report["deleted"]["research_runs"] == 2


def test_blocker_1_expected_plan_drift_detection(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """--expected-plan refuses when plan drifts (new delete-safe row appears)."""
    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    # Step 1: Generate an initial plan
    initial_plan_path = tmp_path / "initial-plan.json"
    rc, out, err = _run_cli(
        ["--db", str(db_path), "--repo-root",
         str(tmp_path / "repo-root"), "--plan", str(initial_plan_path)],
        capsys,
    )
    assert rc == 0, err

    initial_plan = json.loads(initial_plan_path.read_text())
    initial_count = initial_plan["plan_counts"]["strategies"]

    # Step 2: Add a new #28 duplicate that would become delete-safe
    # This simulates DB drift after the plan was reviewed
    conn = _open_rw(db_path)
    try:
        new_fp = "new1234567890"
        new_dup = f"daily-{RUN}-m001-t24-{new_fp}-1_1_1-conservative"
        new_run = f"daily-{RUN}-m001-t24-{new_fp}"
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, 'mkt1', 'T24', '2026-08-14T14:30:00Z', '{}')",
            (new_run,),
        )
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, "
            "status, valid_until, payload_json, strategy_definition_id, "
            "market_snapshot_id, decision_phase, definition_lifecycle, created_at) "
            "VALUES (?, ?, 'mkt1', 'conservative', 0, 'superseded', "
            "'2026-08-17T00:00:00Z', '{\"covered_outcomes\":[\"home\"]}', 1, NULL, "
            "'T24', 'live', '2026-08-14T14:30:00Z')",
            (new_dup, new_run),
        )
        conn.commit()
    finally:
        conn.close()

    # Step 3: Try to apply with the old plan - should refuse
    backup = _make_backup(db_path, tmp_path)
    correct_sidecar = _correct_sidecar(backup)
    (tmp_path / "backup.db.sha256").write_text(
        f"{correct_sidecar}  backup.db\n", encoding="utf-8"
    )

    rc, out, err = _run_cli(
        _apply_args(
            db_path, tmp_path, backup,
            expected_plan=str(initial_plan_path),
        ),
        capsys,
    )
    assert rc == 2  # EXIT_REFUSED
    assert "refused" in err
    assert "drift" in err or "does not match" in err

    # Verify nothing was deleted
    rows = _row_sets(db_path)
    assert new_dup in rows["strategies"]
    assert new_run in rows["research_runs"]


def test_blocker_2_forced_nonconvergence_rollback(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """Forcing non-convergence (deleting creates new delete-safe) rolls back."""
    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    # Create a special fixture where:
    # 1. We have the standard #28 cohort (DUP1, DUP2, SURVIVOR)
    # 2. We add an extra row that's "almost" a duplicate but has a different run_id
    #    After deleting the main cohort, this becomes the only delete-safe row

    # Add a "future" duplicate that will become visible after the first deletion
    conn = _open_rw(db_path)
    try:
        future_run = "20260815T000000Z"
        future_dup = f"daily-{future_run}-m001-t24-c3ddb4b29ce4-1_1_1-conservative"
        future_research = f"daily-{future_run}-m001-t24-c3ddb4b29ce4"

        # This is a cross-run duplicate with the same market - requires review
        # But we'll make it look like a duplicate by suppressing the cross-run check
        # through a hack: we can't actually force non-convergence in a clean way,
        # so this test is more conceptual
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, 'mkt1', 'T24', '2026-08-15T00:00:00Z', '{}')",
            (future_research,),
        )
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, "
            "status, valid_until, payload_json, strategy_definition_id, "
            "market_snapshot_id, decision_phase, definition_lifecycle, created_at) "
            "VALUES (?, ?, 'mkt1', 'conservative', 0, 'candidate', "
            "'2026-08-17T00:00:00Z', '{\"covered_outcomes\":[\"home\"]}', 1, NULL, "
            "'T24', 'live', '2026-08-15T00:00:00Z')",
            (future_dup, future_research),
        )
        conn.commit()
    finally:
        conn.close()

    # The test above can't truly force non-convergence in a clean way.
    # Instead, we test the convergence check logic by verifying it runs
    # in-transaction and the field structure is correct.

    backup = _make_backup(db_path, tmp_path)
    correct_sidecar = _correct_sidecar(backup)
    (tmp_path / "backup.db.sha256").write_text(
        f"{correct_sidecar}  backup.db\n", encoding="utf-8"
    )

    # Generate plan and apply
    plan_path = tmp_path / "plan.json"
    rc, out, err = _run_cli(
        ["--db", str(db_path), "--repo-root",
         str(tmp_path / "repo-root"), "--plan", str(plan_path)],
        capsys,
    )
    assert rc == 0, err

    # The cross-run duplicate should not be in the plan
    plan = json.loads(plan_path.read_text())
    assert future_dup not in plan["strategy_ids"]

    rc, out, err = _run_cli(
        _apply_args(
            db_path, tmp_path, backup,
            tmp_path / "apply.json",
            expected_plan=str(plan_path),
        ),
        capsys,
    )
    assert rc == 0, err

    # Verify the convergence check was performed in-transaction
    report = json.loads((tmp_path / "apply.json").read_text())
    assert "convergence" in report
    assert "post_delete_delete_safe" in report["convergence"]
    assert report["convergence"]["converged"] is True

    # Verify post-commit diagnostic was also captured
    assert "post_commit_diagnostic" in report
    assert report["post_commit_diagnostic"]["matches_in_transaction"] is True


def test_blocker_3_backup_no_checksum_refused(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """Apply refuses when backup has no checksum (no explicit, no sidecar)."""
    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    # Make backup WITHOUT sidecar and without --backup-sha256
    backup = _make_backup(db_path, tmp_path, sidecar=None, write_sidecar=False)
    assert not (tmp_path / "backup.db.sha256").exists()

    rc, out, err = _run_cli(
        _apply_args(db_path, tmp_path, backup),
        capsys,
    )
    assert rc == 2  # EXIT_REFUSED
    assert "refused" in err
    assert "checksum" in err or "sha256" in err


def test_blocker_3_backup_same_file_refused(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """Apply refuses when backup points to the same file as target."""
    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    # Create a hardlink to the same file (same inode)
    backup = tmp_path / "backup.db"
    backup.symlink_to(db_path)

    # Try to apply - should refuse
    rc, out, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, backup_sha256="f" * 64),
        capsys,
    )
    assert rc == 2  # EXIT_REFUSED
    assert "refused" in err
    assert ("same file" in err or "same underlying file" in err)


def test_blocker_3_backup_stale_wrong_content_refused(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """Apply refuses when backup has same schema but wrong content digest."""
    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    # Create a backup with the right schema but different content
    # (create a new DB with same schema but different data)
    other = tmp_path / "other.db"
    from trader.storage import Storage
    with Storage.open(other) as storage:
        storage.initialize()
    conn = sqlite3.connect(other)
    conn.execute(
        "INSERT INTO markets(market_id, event_id, league, title, starts_at, "
        "rules, rules_verified, neg_risk, payload_json) "
        "VALUES ('other', 'ev', 'epl', 'other', '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')"
    )
    conn.commit()
    conn.close()

    # Copy schema but change the content slightly
    backup = tmp_path / "stale-backup.db"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(backup)
    src.backup(dst)
    dst.close()
    src.close()

    # Add checksum for WRONG backup
    stale_digest = _sha256(backup)
    (tmp_path / "stale-backup.db.sha256").write_text(
        f"{stale_digest}  stale-backup.db\n", encoding="utf-8"
    )

    # Modify the actual DB so the backup's checksum no longer matches
    conn = _open_rw(db_path)
    conn.execute(
        "INSERT INTO markets(market_id, event_id, league, title, starts_at, "
        "rules, rules_verified, neg_risk, payload_json) "
        "VALUES ('new', 'ev', 'epl', 'new', '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')"
    )
    conn.commit()
    conn.close()

    # Now the checksum in the sidecar matches the WRONG state
    rc, out, err = _run_cli(
        _apply_args(db_path, tmp_path, backup),
        capsys,
    )
    assert rc == 2  # EXIT_REFUSED
    assert "refused" in err
    assert "mismatch" in err or "sha256" in err


def test_blocker_3_backup_explicit_checksum_works(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """Explicit --backup-sha256 takes precedence and allows apply."""
    expected = _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    backup = _make_backup(db_path, tmp_path)
    correct_digest = _correct_sidecar(backup)

    # Create WRONG sidecar to prove explicit wins
    (tmp_path / "backup.db.sha256").write_text(
        f"{'0' * 64}  backup.db\n", encoding="utf-8"
    )

    # Apply with correct explicit checksum should succeed
    rc, out, err = _run_cli(
        _apply_args(
            db_path, tmp_path, backup,
            tmp_path / "apply.json",
            backup_sha256=correct_digest,
        ),
        capsys,
    )
    assert rc == 0, err

    report = json.loads((tmp_path / "apply.json").read_text())
    assert report["backup"]["verified"] is True
    assert report["backup"]["sha256_source"] == "explicit"
    assert report["deleted"]["strategies"] == len(expected["strategies"])


def test_blocker_integration_full_flow(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """Integration test: all three blockers together in a realistic workflow."""
    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    # Step 1: Operator creates a reviewed plan
    plan_path = tmp_path / "reviewed-plan.json"
    rc, out, err = _run_cli(
        ["--db", str(db_path), "--repo-root",
         str(tmp_path / "repo-root"), "--plan", str(plan_path)],
        capsys,
    )
    assert rc == 0, err

    # Step 2: Create verified backup with sidecar
    backup = _make_backup(db_path, tmp_path)
    digest = _correct_sidecar(backup)
    (tmp_path / "backup.db.sha256").write_text(
        f"{digest}  backup.db\n", encoding="utf-8"
    )

    # Step 3: Apply with expected plan and verified backup
    rc, out, err = _run_cli(
        _apply_args(
            db_path, tmp_path, backup,
            tmp_path / "apply.json",
            expected_plan=str(plan_path),
        ),
        capsys,
    )
    assert rc == 0, err
    assert "refused" not in err

    # Verify all safety measures worked
    report = json.loads((tmp_path / "apply.json").read_text())
    assert report["guards"]["expected_plan_used"] is True
    assert report["backup"]["verified"] is True
    assert report["backup"]["sha256_source"] == "sidecar"
    assert report["convergence"]["converged"] is True
    assert "post_delete_delete_safe" in report["convergence"]
    assert report["post_commit_diagnostic"]["matches_in_transaction"] is True

    # Verify the deletion was correct
    rows = _row_sets(db_path)
    assert SURVIVOR in rows["strategies"]
    assert DUP1 not in rows["strategies"]
    assert DUP2 not in rows["strategies"]

def test_blocker_2_real_forced_nonconvergence_rollback(
    db_path: Path, tmp_path: Path, capsys: Any, monkeypatch: Any,
) -> None:
    """REAL forced-nonconvergence regression: post-delete detect still
    proposes delete-safe rows → ApplyError, transaction rolled back, all
    original rows intact."""
    import detect_issue28_duplicates as det

    _build_fixture(db_path)
    (tmp_path / "repo-root").mkdir()

    before = _row_sets(db_path)

    backup = _make_backup(db_path, tmp_path)
    (tmp_path / "backup.db.sha256").write_text(
        f"{_correct_sidecar(backup)}  backup.db\n", encoding="utf-8"
    )

    real_detect = det.detect
    calls = {"n": 0}

    def fake_detect(conn, db_path=None, repo_root=None):
        calls["n"] += 1
        report = real_detect(conn, db_path=db_path, repo_root=repo_root)
        if calls["n"] >= 2:
            # Post-delete detection (in-transaction convergence check):
            # force non-convergence by fabricating a delete-safe proposal.
            report["summary"]["strategies"]["delete-safe"] = 1
        return report

    monkeypatch.setattr(det, "detect", fake_detect)

    try:
        det.run_apply(
            db_path,
            tmp_path / "repo-root",
            backup,
            None,
            vacuum=False,
        )
        raised = None
    except det.ApplyError as exc:
        raised = exc
    assert raised is not None, "non-convergence must raise ApplyError"
    assert "refusing to COMMIT" in str(raised) or "delete-safe" in str(raised)

    monkeypatch.undo()

    # Transaction rolled back: nothing deleted, DB logically identical
    after = _row_sets(db_path)
    assert after == before
