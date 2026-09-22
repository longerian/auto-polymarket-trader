"""Issue #236 PR-B tests: backup set, verify, restore rehearsal, retention.

Hermetic: everything runs inside autouse tmp dirs; no live repo data
is touched; source DBs are created per-test. Includes adversarial
tests for the R1 review blockers (path injection, incomplete-set
GREEN, second-copy atomicity, restore isolation, root overlap).
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from trader.replay import backup as prb  # noqa: E402
from trader.replay.capture import (  # noqa: E402
    append_settlement_label,
    verify_settlement_labels,
)


def _make_db(path: Path, rows: int = 3) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.executemany(
            "INSERT INTO t (v) VALUES (?)", [(f"row-{i}",) for i in range(rows)]
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def _isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    data = repo / "data"
    _make_db(data / "trader.db")
    _make_db(data / "strategy-v2" / "ledgers.db")
    _make_db(data / "football" / "football.db")
    raw = data / "football" / "raw"
    (raw / "provider-a").mkdir(parents=True)
    (raw / "provider-a" / "p1.json").write_text('{"ok": true}')
    (raw / "provider-a" / "p2.json").write_text('{"ok": 2}')
    bundles = data / "replay-bundles"
    bundles.mkdir()
    (bundles / "b1.json").write_text("{}")
    # #249 R3 P1-1: settlement-label tree is a REQUIRED backup tree
    labels = data / ".labels"
    labels.mkdir()
    # all remaining required trees must exist (R2 P1: required absent = FAIL)
    for rel in ("runs", "data/eval-traces", "data/eval-reports",
                "data/research-bench", "data/evolution", "data/hindsight-gaps"):
        d = repo / rel
        d.mkdir(parents=True, exist_ok=True)
        (d / "keep.txt").write_text("x")
    return repo


@pytest.fixture
def backup_root(tmp_path: Path) -> Path:
    d = tmp_path / "backup-root"
    d.mkdir()
    return d


def _rewrite_manifest(bs_dir: Path, mutate) -> None:
    """Load, mutate, recompute digest, rewrite (test tamper helper)."""
    path = bs_dir / prb.BACKUP_SET_MANIFEST_NAME
    data = json.loads(path.read_text())
    mutate(data)
    data["manifest_digest"] = prb.compute_manifest_digest(data)
    if isinstance(data.get("second_copy"), dict):
        data["second_copy"]["manifest_sha256"] = data["manifest_digest"]
        data["manifest_digest"] = prb.compute_manifest_digest(data)
    path.write_text(json.dumps(data, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# Backup set construction
# ---------------------------------------------------------------------------


class TestBuildBackupSet:
    def test_three_stores_backed_up_with_quick_check_and_hash(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        assert len(result.stores) == 3
        for store in result.stores:
            assert store.quick_check == "ok"
            assert len(store.sha256) == 64
            assert store.sqlite_schema_version >= 0
            snap = result.backup_set_dir / "stores" / Path(store.source_rel).name
            conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
            try:
                assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
            finally:
                conn.close()

    def test_missing_store_fails_closed(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        (fake_repo / "data" / "strategy-v2" / "ledgers.db").unlink()
        with pytest.raises(prb.BackupSetError, match="sqlite store missing"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_backup_root_inside_repo_rejected(
        self, fake_repo: Path
    ) -> None:
        with pytest.raises(prb.BackupSetError, match="overlap the repo"):
            prb.build_backup_set(fake_repo, fake_repo / "backups")

    def test_backup_root_inside_collected_tree_rejected(
        self, fake_repo: Path, tmp_path: Path
    ) -> None:
        runs = fake_repo / "runs"  # fixture-created required tree
        with pytest.raises(prb.BackupSetError, match="overlap"):
            prb.build_backup_set(fake_repo, runs / "backups")

    def test_backup_root_containing_repo_rejected(
        self, fake_repo: Path, tmp_path: Path
    ) -> None:
        with pytest.raises(prb.BackupSetError, match="overlap"):
            prb.build_backup_set(fake_repo, fake_repo.parent)

    def test_manifest_is_write_once(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        manifest_path = result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME
        with pytest.raises(prb.ManifestExistsError):
            prb._write_new_file(manifest_path, b"tamper")

    def test_required_tree_missing_fails_build(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        import shutil as _sh

        _sh.rmtree(fake_repo / "runs")
        with pytest.raises(prb.BackupSetError, match="required tree missing"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_required_tree_symlink_root_fails_build(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        import shutil as _sh

        target = tmp_path / "external-tree"
        target.mkdir()
        (target / "outside.json").write_text("leak")
        runs = fake_repo / "runs"
        _sh.rmtree(runs)
        runs.symlink_to(target)
        with pytest.raises(prb.BackupSetError, match="symlink in source path"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_sqlite_store_symlink_rejected(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        real = tmp_path / "real.db"
        _make_db(real)
        trader = fake_repo / "data" / "trader.db"
        trader.unlink()
        trader.symlink_to(real)
        with pytest.raises(prb.BackupSetError, match="symlink"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_all_required_trees_present(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        by_name = {t.name: t for t in result.trees}
        assert len(by_name) == len(prb.FILE_TREE_SPECS)
        assert all(t.exists for t in result.trees)
        assert by_name["data/football/raw"].file_count == 2

    def test_file_tree_entries_hashed_and_copied(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        raw = (
            result.backup_set_dir
            / "files" / "data/football/raw" / "provider-a" / "p1.json"
        )
        assert raw.is_file()
        assert raw.read_text() == '{"ok": true}'

    def test_schema_version_in_manifest(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        assert (
            result.manifest["schema_version"] == prb.BACKUP_SET_SCHEMA_VERSION
        )

    def test_no_staging_left_behind_on_failure(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        (fake_repo / "data" / "football" / "football.db").unlink()
        with pytest.raises(prb.BackupSetError):
            prb.build_backup_set(fake_repo, backup_root)
        assert not any(
            c.name.startswith(".staging-") for c in backup_root.iterdir()
        )


# ---------------------------------------------------------------------------
# Second copy (R1 P1: atomic state, group GREEN)
# ---------------------------------------------------------------------------


class TestSecondCopy:
    def test_second_copy_created_and_bound(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        second = tmp_path / "second-copy"
        result = prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        assert result.second_copy_dir is not None
        copied = result.second_copy_dir
        assert copied.is_dir()
        binding = result.manifest["second_copy"]
        assert binding["verified"] is True
        assert binding["manifest_sha256"] == result.manifest["manifest_digest"]
        # persisted manifest binds the second copy (not the in-memory copy)
        persisted = json.loads(
            (result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME).read_text()
        )
        assert persisted["second_copy"]["dir"] == str(copied)

    def test_primary_verify_checks_second_copy(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        second = tmp_path / "second-copy"
        result = prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "ok"

    def test_missing_second_copy_fails_primary_verify(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        second = tmp_path / "second-copy"
        result = prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        import shutil as _sh

        _sh.rmtree(result.second_copy_dir)
        with pytest.raises(prb.VerificationError, match="second copy missing"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_tampered_second_copy_fails_primary_verify(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        second = tmp_path / "second-copy"
        result = prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        f = next(
            (result.second_copy_dir / "files" / "data/football/raw").rglob("*.json")
        )
        f.write_text("tampered")
        with pytest.raises(prb.VerificationError, match="hash mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_overlapping_roots_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        with pytest.raises(prb.BackupSetError, match="must not overlap"):
            prb.build_backup_set(
                fake_repo, backup_root, second_copy_root=backup_root
            )
        nested = backup_root / "nested"
        with pytest.raises(prb.BackupSetError, match="must not overlap"):
            prb.build_backup_set(
                fake_repo, backup_root, second_copy_root=nested
            )

    def test_second_copy_inside_repo_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        with pytest.raises(prb.BackupSetError, match="overlap"):
            prb.build_backup_set(
                fake_repo, backup_root, second_copy_root=fake_repo / "second"
            )


# ---------------------------------------------------------------------------
# Verification (strict, fail-closed)
# ---------------------------------------------------------------------------


class TestVerifyBackupSet:
    def test_verify_ok(self, fake_repo: Path, backup_root: Path) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "ok"
        assert report["stores"] == 3

    def test_tampered_store_detected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        snap = result.backup_set_dir / "stores" / "trader.db"
        snap.write_bytes(snap.read_bytes() + b"\x00tamper")
        with pytest.raises(
            prb.VerificationError, match="hash mismatch|quick_check"
        ):
            prb.verify_backup_set(result.backup_set_dir)

    def test_missing_file_detected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        f = (
            result.backup_set_dir
            / "files" / "data/football/raw" / "provider-a" / "p1.json"
        )
        f.unlink()
        with pytest.raises(prb.VerificationError, match="missing file"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_undeclared_stray_file_detected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        (result.backup_set_dir / "stores" / "stray.db").write_text("x")
        with pytest.raises(prb.VerificationError, match="undeclared files"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_missing_manifest_fails(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        (result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME).unlink()
        with pytest.raises(prb.VerificationError, match="manifest"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_manifest_field_tamper_detected_by_digest(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        path = result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME
        data = json.loads(path.read_text())
        data["stores"][0]["sha256"] = "0" * 64  # tamper WITHOUT digest fix
        path.write_text(json.dumps(data, sort_keys=True) + "\n")
        with pytest.raises(prb.VerificationError, match="manifest_digest mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_empty_stores_rejected_even_with_valid_digest(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(result.backup_set_dir, lambda d: d.__setitem__("stores", []))
        with pytest.raises(prb.VerificationError, match="stores missing/empty"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_removed_required_store_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["stores"].pop(0),
        )
        with pytest.raises(prb.VerificationError, match="required store set mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_removed_required_tree_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["file_trees"].pop(0),
        )
        with pytest.raises(prb.VerificationError, match="required tree set mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_rel_path_traversal_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["stores"][0].__setitem__(
                "backup_rel", "../../etc/passwd"
            ),
        )
        with pytest.raises(prb.VerificationError, match="non-canonical rel path"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_unknown_manifest_key_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d.__setitem__("evil", True),
        )
        with pytest.raises(prb.VerificationError, match="unknown keys"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_file_count_mismatch_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["file_trees"][0].__setitem__("file_count", 99),
        )
        with pytest.raises(prb.VerificationError, match="file_count mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_inventory_only_mode_never_green(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root, copy_trees=False)
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "inventory_only"
        assert not (result.backup_set_dir / "files").exists()

    def test_full_mode_copied_mismatch_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["file_trees"][0].__setitem__("copied", False),
        )
        with pytest.raises(prb.VerificationError, match="copied=true"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_skipped_symlinks_union_crosschecked(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        secret = tmp_path / "s"
        secret.write_text("x")
        (fake_repo / "runs" / "l").symlink_to(secret)
        result = prb.build_backup_set(fake_repo, backup_root)
        assert prb.verify_backup_set(result.backup_set_dir)["status"] == "degraded"
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d.__setitem__("skipped_symlinks", []),
        )
        with pytest.raises(prb.VerificationError, match="skipped_symlinks != union"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_store_evidence_reverified_against_actual_db(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        # swap in a different-but-valid DB, then fix manifest hashes so
        # ONLY the recorded evidence (user_version) can catch it
        other = fake_repo / "data" / "trader.db"
        conn = sqlite3.connect(str(other))
        conn.execute("PRAGMA user_version = 7")
        conn.commit()
        conn.close()
        import shutil as _sh

        snap = result.backup_set_dir / "stores" / "trader.db"
        _sh.copyfile(other, snap)
        got = prb.sha256_file(snap)
        stat = snap.stat()

        def fix(d):
            for s in d["stores"]:
                if s["name"] == "trader.db":
                    s["sha256"] = got
                    s["size_bytes"] = stat.st_size
                    s["quick_check"] = "ok"

        _rewrite_manifest(result.backup_set_dir, fix)
        with pytest.raises(
            prb.VerificationError, match="schema/user_version mismatch"
        ):
            prb.verify_backup_set(result.backup_set_dir)

    def test_store_backup_rel_aliasing_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["stores"][0].__setitem__(
                "backup_rel", d["stores"][1]["backup_rel"]
            ),
        )
        with pytest.raises(prb.VerificationError, match="aliasing|canonical name"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_symlink_inside_backup_set_detected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        (result.backup_set_dir / "stores" / "link.db").symlink_to("/etc/passwd")
        with pytest.raises(prb.VerificationError, match="symlinks present"):
            prb.verify_backup_set(result.backup_set_dir)


# ---------------------------------------------------------------------------
# Isolated restore rehearsal
# ---------------------------------------------------------------------------


class TestRestoreRehearsal:
    def test_rehearsal_roundtrip(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        target = tmp_path / "restore-target"
        report = prb.restore_rehearsal(
            result.backup_set_dir, target, repo_root=fake_repo
        )
        assert report["status"] == "ok"
        assert report["stores_restored"] == 3
        assert report["files_restored"] >= 3
        snap = target / "stores" / "trader.db"
        conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
        try:
            assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
        finally:
            conn.close()
        # the restored copy carries the manifest and verifies standalone
        assert (target / prb.BACKUP_SET_MANIFEST_NAME).is_file()

    def test_rehearsal_refuses_target_inside_repo(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        with pytest.raises(prb.RestorePathError, match="outside the repo root"):
            prb.restore_rehearsal(
                result.backup_set_dir, fake_repo / "restore-here", repo_root=fake_repo
            )

    def test_rehearsal_refuses_nonempty_target(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        target = tmp_path / "nonempty"
        target.mkdir()
        (target / "junk").write_text("x")
        with pytest.raises(prb.RestorePathError, match="not empty"):
            prb.restore_rehearsal(result.backup_set_dir, target, repo_root=fake_repo)

    def test_rehearsal_refuses_symlink_component_target(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        real = tmp_path / "real-dir"
        real.mkdir()
        link = tmp_path / "link-dir"
        link.symlink_to(real)
        with pytest.raises(prb.RestorePathError, match="symlink component"):
            prb.restore_rehearsal(
                result.backup_set_dir, link / "inner", repo_root=fake_repo
            )

    def test_rehearsal_refuses_target_overlapping_backup_set(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        with pytest.raises(prb.RestorePathError, match="overlap"):
            prb.restore_rehearsal(
                result.backup_set_dir,
                result.backup_set_dir / "inner",
                repo_root=fake_repo,
            )

    def test_rehearsal_verifies_before_any_write(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        f = (
            result.backup_set_dir
            / "files" / "data/football/raw" / "provider-a" / "p1.json"
        )
        f.write_text("tampered")
        target = tmp_path / "must-not-exist"
        with pytest.raises(prb.VerificationError):
            prb.restore_rehearsal(result.backup_set_dir, target, repo_root=fake_repo)
        assert not target.exists()


# ---------------------------------------------------------------------------
# Retention / reference safety (R1 P0)
# ---------------------------------------------------------------------------


class TestRetention:
    def test_default_protected_never_pruned(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        prb.build_backup_set(fake_repo, backup_root)
        report = prb.prune_backup_sets(backup_root, dry_run=False)
        assert report["deleted"] == []

    def test_unprotected_unreferenced_pruned_with_apply(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        prb.unprotect_backup_set(backup_root, result.manifest["backup_set_id"])
        report = prb.prune_backup_sets(backup_root, dry_run=False)
        assert not result.backup_set_dir.exists()
        assert report["deleted"] == [result.backup_set_dir.name]

    def test_referenced_set_never_pruned(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        bsid = result.manifest["backup_set_id"]
        prb.unprotect_backup_set(backup_root, bsid)
        prb.register_reference(backup_root, bsid)
        report = prb.prune_backup_sets(backup_root, dry_run=False)
        assert result.backup_set_dir.exists()
        assert report["deleted"] == []

    def test_keep_ids_protect(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        bsid = result.manifest["backup_set_id"]
        prb.unprotect_backup_set(backup_root, bsid)
        prb.prune_backup_sets(backup_root, keep_ids=(bsid,), dry_run=False)
        assert result.backup_set_dir.exists()

    def test_manifestless_dir_blocks_all_pruning(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        bsid = result.manifest["backup_set_id"]
        prb.unprotect_backup_set(backup_root, bsid)
        (result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME).unlink()
        with pytest.raises(prb.RetentionSafetyError, match="refusing to prune"):
            prb.prune_backup_sets(backup_root, dry_run=False)

    def test_manifest_id_dirname_mismatch_blocks_pruning(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        # directory A's manifest claims another (protected) set's id:
        # must abort, never delete B via A's manifest string
        result_a = prb.build_backup_set(fake_repo, backup_root)
        result_b = prb.build_backup_set(fake_repo, backup_root)
        bsid_b = result_b.manifest["backup_set_id"]
        prb.unprotect_backup_set(backup_root, result_a.manifest["backup_set_id"])
        _rewrite_manifest(
            result_a.backup_set_dir,
            lambda d: d.__setitem__("backup_set_id", bsid_b),
        )
        with pytest.raises(prb.RetentionSafetyError, match="!= *directory name"):
            prb.prune_backup_sets(backup_root, dry_run=False)
        assert result_b.backup_set_dir.exists()

    def test_dotdot_id_never_valid(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result_backup_set_dir(result, backup_root),
            lambda d: d.__setitem__("backup_set_id", ".."),
        )
        with pytest.raises(prb.VerificationError, match="invalid backup_set_id"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_prune_ignores_non_matching_names(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        # entries that don't match the strict backup-set id grammar are
        # ignored entirely (matching-name symlinks abort: see
        # TestR2Semantics.test_prune_aborts_on_backup_set_named_symlink)
        prb.build_backup_set(fake_repo, backup_root)
        victim = tmp_path / "victim"
        victim.mkdir()
        (backup_root / "backup-set-20260101T000000Z").symlink_to(victim)
        prb.prune_backup_sets(backup_root, dry_run=False)
        assert victim.exists()


def result_backup_set_dir(result, backup_root: Path) -> Path:
    return result.backup_set_dir


# ---------------------------------------------------------------------------
# Symlink handling in source trees
# ---------------------------------------------------------------------------


class TestSymlinkSafety:
    def test_source_symlink_recorded_and_degrades(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        secret = tmp_path / "secret.txt"
        secret.write_text("do-not-leak")
        raw = fake_repo / "data" / "football" / "raw" / "provider-a"
        (raw / "evil-link").symlink_to(secret)
        result = prb.build_backup_set(fake_repo, backup_root)
        copied_link = (
            result.backup_set_dir
            / "files" / "data/football/raw" / "provider-a" / "evil-link"
        )
        assert not copied_link.exists()
        by_name = {t.name: t for t in result.trees}
        entry_paths = {e["rel_path"] for e in by_name["data/football/raw"].entries}
        assert "evil-link" not in entry_paths
        # explicit recording + degraded (never silent, never GREEN)
        assert "provider-a/evil-link" in (
            by_name["data/football/raw"].skipped_symlinks
        )
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "degraded"

    def test_symlink_hash_refused(self, tmp_path: Path) -> None:
        target = tmp_path / "real"
        target.write_text("x")
        link = tmp_path / "link"
        link.symlink_to(target)
        with pytest.raises(prb.BackupSetError, match="symlink"):
            prb.sha256_file(link)


class TestR2Semantics:
    def test_second_copy_verifies_itself_ok(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        second = tmp_path / "second-copy"
        result = prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        # verifying the second-copy instance directly must not treat
        # itself as its own external second copy
        report = prb.verify_backup_set(result.second_copy_dir)
        assert report["status"] == "ok"

    def test_build_always_final_verifies(
        self, fake_repo: Path, backup_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[Path] = []
        real = prb.verify_backup_set

        def spy(backup_set_dir, *a, **kw):
            calls.append(Path(backup_set_dir))
            return real(backup_set_dir, *a, **kw)

        monkeypatch.setattr(prb, "verify_backup_set", spy)
        result = prb.build_backup_set(fake_repo, backup_root)
        assert result.backup_set_dir in calls  # published primary verified
        assert result.verify_report["status"] == "ok"

    def test_concurrent_register_reference_no_lost_update(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        import threading

        a = prb.build_backup_set(fake_repo, backup_root)
        b = prb.build_backup_set(fake_repo, backup_root)
        id_a = a.manifest["backup_set_id"]
        id_b = b.manifest["backup_set_id"]
        errors: list[Exception] = []

        def reg(bsid):
            try:
                prb.register_reference(backup_root, bsid)
            except (prb.BackupSetError, OSError) as exc:
                errors.append(exc)

        t1 = threading.Thread(target=reg, args=(id_a,))
        t2 = threading.Thread(target=reg, args=(id_b,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert not errors
        registry = prb._read_registry_unlocked(backup_root)
        assert id_a in registry["references"]
        assert id_b in registry["references"]

    def test_prune_aborts_on_backup_set_named_symlink(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        prb.build_backup_set(fake_repo, backup_root)
        victim = tmp_path / "victim"
        victim.mkdir()
        (backup_root / "backup-set-20990101T000000000000Z").symlink_to(victim)
        with pytest.raises(prb.RetentionSafetyError, match="non-directory/symlink"):
            prb.prune_backup_sets(backup_root, dry_run=False)
        assert victim.exists()


class TestSortContract:
    def test_file_vs_prefix_dir_ordering(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        """#244: 'a.txt' must sort before 'a/b' (string order), not after
        (Path parts order). Real data/football/raw triggered this."""
        raw = fake_repo / "data" / "football" / "raw"
        (raw / "x.txt").write_text("file")
        (raw / "x").mkdir()
        (raw / "x" / "y.json").write_text("{}")
        (raw / "zz.json").write_text("{}")
        result = prb.build_backup_set(fake_repo, backup_root)
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "ok"
        tree = next(
            tr for tr in result.trees if tr.name == "data/football/raw"
        )
        rels = [e["rel_path"] for e in tree.entries]
        assert rels == sorted(rels)
        assert rels.index("x.txt") < rels.index("x/y.json")


class TestR3Semantics:
    def test_prune_replacement_between_check_and_delete_survives(
        self, fake_repo: Path, backup_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Deterministic adversarial swap: a decoy directory is created at
        the candidate's ORIGINAL name at rmtree time; the quarantine-
        anchored delete must remove the verified inode and leave the
        decoy untouched."""
        result = prb.build_backup_set(fake_repo, backup_root)
        bsid = result.manifest["backup_set_id"]
        prb.unprotect_backup_set(backup_root, bsid)
        real_rmtree = prb.shutil.rmtree

        def swap_then_delete(path, *args, **kwargs):
            decoy = backup_root / bsid
            if not decoy.exists():
                decoy.mkdir()
                (decoy / "decoy.txt").write_text("keep me")
            real_rmtree(path, *args, **kwargs)

        monkeypatch.setattr(prb.shutil, "rmtree", swap_then_delete)
        report = prb.prune_backup_sets(backup_root, dry_run=False)
        assert report["deleted"] == [bsid]
        decoy = backup_root / bsid
        assert (decoy / "decoy.txt").read_text() == "keep me"

    def test_quarantine_identity_mismatch_aborts_and_restores(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        import shutil as _sh

        result = prb.build_backup_set(fake_repo, backup_root)
        bsid = result.manifest["backup_set_id"]
        prb.unprotect_backup_set(backup_root, bsid)
        candidates = prb._enumerate_prune_candidates(
            backup_root, set(), {bsid}, set()
        )
        assert len(candidates) == 1
        # replace the directory with a same-name NEW directory after
        # enumeration (new inode, valid manifest)
        away = backup_root / f"away-{bsid}"
        os.rename(backup_root / bsid, away)
        fresh = backup_root / bsid
        fresh.mkdir()
        _sh.copytree(away / "stores", fresh / "stores")
        (fresh / prb.BACKUP_SET_MANIFEST_NAME).write_bytes(
            (away / prb.BACKUP_SET_MANIFEST_NAME).read_bytes()
        )
        with pytest.raises(
            prb.RetentionSafetyError, match="identity mismatch"
        ):
            prb._quarantine_and_delete(backup_root, candidates[0])
        # replacement restored at its original name, untouched
        assert (fresh / prb.BACKUP_SET_MANIFEST_NAME).is_file()

    def test_register_reference_missing_set_fails(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        with pytest.raises(prb.RetentionSafetyError, match="missing/invalid"):
            prb.register_reference(
                backup_root, "backup-set-20990101T000000000000Z"
            )

    def test_store_parent_symlink_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        import shutil as _sh

        internal = fake_repo / "internal-store"
        internal.mkdir()
        _sh.move(
            str(fake_repo / "data" / "strategy-v2" / "ledgers.db"),
            str(internal / "ledgers.db"),
        )
        (fake_repo / "data" / "strategy-v2").rmdir()
        (fake_repo / "data" / "strategy-v2").symlink_to(internal)
        with pytest.raises(prb.BackupSetError, match="symlink in source path"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_tree_parent_symlink_rejected(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        import shutil as _sh

        internal = tmp_path / "internal-football"
        internal.mkdir()
        _sh.move(str(fake_repo / "data" / "football"), str(internal / "football"))
        (fake_repo / "data" / "football").symlink_to(internal / "football")
        with pytest.raises(prb.BackupSetError, match="symlink in source path"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_sqlite_concurrent_wal_write_backup_ok(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        """Legal WAL writes/checkpoints during the online backup must NOT
        be judged as source drift; snapshot stays consistent."""
        import threading
        import time

        trader = fake_repo / "data" / "trader.db"
        conn = sqlite3.connect(str(trader))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.commit()
        conn.close()

        stop = threading.Event()

        def writer():
            i = 0
            while not stop.is_set():
                c = sqlite3.connect(str(trader))
                c.execute(
                    "INSERT INTO t (v) VALUES (?)", (f"wal-{i}",)
                )
                c.commit()
                c.close()
                i += 1
                time.sleep(0.01)

        th = threading.Thread(target=writer)
        th.start()
        try:
            result = prb.build_backup_set(fake_repo, backup_root)
        finally:
            stop.set()
            th.join()
        assert result.verify_report["status"] == "ok"
        snap = result.backup_set_dir / "stores" / "trader.db"
        c = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
        try:
            n = c.execute("SELECT COUNT(*) FROM t").fetchone()[0]
        finally:
            c.close()
        assert n >= 3

    def test_payload_fsync_failure_fails_build(
        self, fake_repo: Path, backup_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(path, *args, **kwargs):
            raise OSError("injected fsync failure")

        monkeypatch.setattr(prb, "_fsync_file", boom)
        with pytest.raises(OSError, match="injected fsync failure"):
            prb.build_backup_set(fake_repo, backup_root)
        assert not any(
            c.name.startswith("backup-set-") for c in backup_root.iterdir()
        )

    def test_second_publish_failure_cleans_primary(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch
    ) -> None:
        second = tmp_path / "second-copy"
        real_rename = prb.os.rename

        def fail_second_rename(src, dst, *args, **kwargs):
            if str(dst).startswith(str(second)):
                raise OSError("injected second publish failure")
            return real_rename(src, dst, *args, **kwargs)

        monkeypatch.setattr(prb.os, "rename", fail_second_rename)
        with pytest.raises(OSError, match="injected second publish"):
            prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        # no orphan primary left behind
        assert not any(
            c.name.startswith("backup-set-") for c in backup_root.iterdir()
        )

    def test_primary_root_fsync_failure_cleans_published(
        self, fake_repo: Path, backup_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """fsync failure AFTER a successful primary rename must still
        clean the published directory (R4 P1 ordering fix)."""
        real_fsync = prb._fsync_dir

        def boom(path, *args, **kwargs):
            if Path(path) == backup_root:
                raise OSError("injected primary-root fsync failure")
            return real_fsync(path, *args, **kwargs)

        monkeypatch.setattr(prb, "_fsync_dir", boom)
        with pytest.raises(OSError, match="primary-root fsync"):
            prb.build_backup_set(fake_repo, backup_root)
        assert not any(
            c.name.startswith("backup-set-") for c in backup_root.iterdir()
        )

    def test_secondary_root_fsync_failure_cleans_published(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch
    ) -> None:
        second = tmp_path / "second-copy"
        real_fsync = prb._fsync_dir

        def boom(path, *args, **kwargs):
            if Path(path) == second:
                raise OSError("injected secondary-root fsync failure")
            return real_fsync(path, *args, **kwargs)

        monkeypatch.setattr(prb, "_fsync_dir", boom)
        with pytest.raises(OSError, match="secondary-root fsync"):
            prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        assert not any(
            c.name.startswith("backup-set-") for c in backup_root.iterdir()
        )
        assert not any(
            c.name.startswith("backup-set-") for c in second.iterdir()
        )

    def test_invalid_mode_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir, lambda d: d.__setitem__("mode", "full?")
        )
        with pytest.raises(prb.VerificationError, match="invalid mode"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_source_rel_binding_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d["stores"][0].__setitem__("source_rel", "evil/rel"),
        )
        with pytest.raises(prb.VerificationError, match="source_rel"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_created_at_binding_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: d.__setitem__(
                "created_at", "20990101T000000000000Z"
            ),
        )
        with pytest.raises(
            prb.VerificationError, match="not bound to created_at"
        ):
            prb.verify_backup_set(result.backup_set_dir)

    def test_unsorted_entries_rejected(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        raw = next(
            tr for tr in result.trees if tr.name == "data/football/raw"
        )
        if len(raw.entries) < 2:
            pytest.skip("need >= 2 entries")
        _rewrite_manifest(
            result.backup_set_dir,
            lambda d: next(
                tr for tr in d["file_trees"] if tr["name"] == "data/football/raw"
            )["entries"].reverse(),
        )
        with pytest.raises(prb.VerificationError, match="entries not sorted"):
            prb.verify_backup_set(result.backup_set_dir)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class TestCLI:
    def _script(self) -> str:
        return str(REPO_ROOT / "scripts" / "backup_replay_assets.py")

    def test_backup_verify_rehearsal_cli(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        import subprocess

        cli_backups = tmp_path / "cli-backups"
        proc = subprocess.run(
            [
                sys.executable, self._script(), "backup",
                "--repo-root", str(fake_repo),
                "--backup-root", str(cli_backups),
            ],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0, proc.stderr
        payload, _ = json.JSONDecoder().raw_decode(proc.stdout)
        assert payload["verify"]["status"] == "ok"
        bs_dir = Path(payload["backup_set_dir"])

        proc = subprocess.run(
            [sys.executable, self._script(), "verify", "--backup-set", str(bs_dir)],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["status"] == "ok"

        proc = subprocess.run(
            [
                sys.executable, self._script(), "restore-rehearsal",
                "--repo-root", str(fake_repo), "--backup-set", str(bs_dir),
                "--target", str(tmp_path / "cli-restore"),
            ],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["status"] == "ok"

    def test_verify_failure_exits_nonzero(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        import subprocess

        result = prb.build_backup_set(fake_repo, backup_root)
        snap = result.backup_set_dir / "stores" / "trader.db"
        snap.write_bytes(snap.read_bytes() + b"x")
        proc = subprocess.run(
            [
                sys.executable, self._script(), "verify",
                "--backup-set", str(result.backup_set_dir),
            ],
            capture_output=True, text=True,
        )
        assert proc.returncode == 1
        assert "FAIL-CLOSED" in proc.stderr

    def test_prune_dry_run_default(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        import subprocess

        prb.build_backup_set(fake_repo, backup_root)
        proc = subprocess.run(
            [
                sys.executable, self._script(),
                "prune", "--backup-root", str(backup_root),
            ],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0


# ===========================================================================
# Settlement-label tree in the backup contract (#249 R3 P1-1) and
# version-aware backup schema v2/v3 (#249 R4 P1-1), merged from the
# per-review regression modules. Reuses this module's fake_repo
# fixture, _rewrite_manifest tamper helper, and prb import.
# ===========================================================================


class TestLabelsInBackupContract:
    def test_labels_tree_is_required(self) -> None:
        assert "data/.labels" in prb.FILE_TREE_SPECS
        assert "data/.labels" in prb.REQUIRED_TREE_NAMES

    def test_backup_missing_labels_tree_fails_closed(
        self, tmp_path: Path, fake_repo: Path
    ) -> None:
        repo = fake_repo
        import shutil

        shutil.rmtree(repo / "data" / ".labels")
        with pytest.raises(prb.BackupSetError, match=r"data/\.labels"):
            prb.build_backup_set(repo, tmp_path / "backup-root")

    def test_real_backup_restore_round_trip_preserves_label_chain(
        self, tmp_path: Path, fake_repo: Path
    ) -> None:
        from test_replay_capture import _full_capture

        from trader.replay.contract import BundleStore

        repo = fake_repo
        data = repo / "data"

        # a REAL published bundle (stock full capture) + a REAL
        # 2-label hash chain
        store = BundleStore(data)
        cap = _full_capture(store)
        assert cap.safe_finalize().ok
        bid = cap.bundle_id
        append_settlement_label(
            data, bid,
            {"winning_outcome": "home",
             "settled_ids": {"forecast": [1], "counterfactual": [],
                             "executed": []}},
        )
        append_settlement_label(
            data, bid,
            {"winning_outcome": "home",
             "settled_ids": {"forecast": [1], "counterfactual": [2],
                             "executed": []}},
        )
        original = verify_settlement_labels(data, bid)
        assert len(original) == 2

        # REAL PR-B backup → second copy off-site → restore rehearsal
        result = prb.build_backup_set(
            repo, tmp_path / "backup-root",
            second_copy_root=tmp_path / "second-root",
        )
        by_name = {t["name"]: t for t in result.manifest["file_trees"]}
        assert by_name["data/.labels"]["file_count"] == 2
        report = prb.restore_rehearsal(
            result.backup_set_dir, tmp_path / "restore-target"
        )
        assert report["status"] == "ok"
        restored_labels_root = (
            tmp_path / "restore-target" / "files" / "data"
        )
        restored = verify_settlement_labels(restored_labels_root, bid)
        assert restored == original  # chain intact, hash-linked
        # byte-for-byte equality of every label file
        for i in (1, 2):
            src = data / ".labels" / bid / f"label-{i:04d}.json"
            dst = (
                tmp_path / "restore-target" / "files" / "data" / ".labels"
                / bid / f"label-{i:04d}.json"
            )
            assert dst.read_bytes() == src.read_bytes()


class TestBackupSchemaVersionAware:
    def test_current_writer_emits_v3(self, tmp_path: Path, fake_repo: Path) -> None:
        result = prb.build_backup_set(
            fake_repo, tmp_path / "backup-root"
        )
        assert result.manifest["schema_version"] == "backup-set/v3"
        assert prb.verify_backup_set(result.backup_set_dir)["status"] == "ok"

    def test_pre_labels_v2_fixture_verifies_and_restores(
        self, tmp_path: Path, fake_repo: Path
    ) -> None:
        """A REAL pre-labels v2 backup (v3 build back-ported to the
        historical v2 manifest shape: schema downgraded, labels tree
        removed, digest recomputed) still verifies AND restores
        under the new code."""
        repo = fake_repo
        result = prb.build_backup_set(repo, tmp_path / "backup-root")

        def _to_v2(manifest: dict) -> None:
            manifest["schema_version"] = "backup-set/v2"
            manifest["file_trees"] = [
                t for t in manifest["file_trees"]
                if t["name"] != "data/.labels"
            ]

        _rewrite_manifest(result.backup_set_dir, _to_v2)
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "ok"
        restore = prb.restore_rehearsal(
            result.backup_set_dir, tmp_path / "restore-target"
        )
        assert restore["status"] == "ok"
        assert prb.load_manifest(result.backup_set_dir)[
            "schema_version"
        ] == "backup-set/v2"

    def test_v3_missing_labels_tree_rejected(
        self, tmp_path: Path, fake_repo: Path
    ) -> None:
        """v3 manifests MUST carry the labels tree — removing it
        (digest honestly recomputed) is a required-tree-set mismatch."""
        result = prb.build_backup_set(
            fake_repo, tmp_path / "backup-root"
        )

        def _drop_labels(manifest: dict) -> None:
            manifest["file_trees"] = [
                t for t in manifest["file_trees"]
                if t["name"] != "data/.labels"
            ]

        _rewrite_manifest(result.backup_set_dir, _drop_labels)
        with pytest.raises(
            prb.VerificationError,
            match=r"required tree set mismatch.*backup-set/v3",
        ):
            prb.verify_backup_set(result.backup_set_dir)

    def test_v2_with_labels_tree_rejected(
        self, tmp_path: Path, fake_repo: Path
    ) -> None:
        """v2's required set is FROZEN — a v2 manifest that carries
        the labels tree is also a mismatch (exact-set semantics)."""
        result = prb.build_backup_set(
            fake_repo, tmp_path / "backup-root"
        )

        def _to_v2_keep_trees(manifest: dict) -> None:
            manifest["schema_version"] = "backup-set/v2"

        _rewrite_manifest(result.backup_set_dir, _to_v2_keep_trees)
        with pytest.raises(prb.VerificationError, match=r"tree set mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_unknown_schema_rejected(self, tmp_path: Path, fake_repo: Path) -> None:
        result = prb.build_backup_set(
            fake_repo, tmp_path / "backup-root"
        )
        _rewrite_manifest(
            result.backup_set_dir,
            lambda m: m.__setitem__("schema_version", "backup-set/v9"),
        )
        with pytest.raises(prb.VerificationError, match="unsupported"):
            prb.load_manifest(result.backup_set_dir)

    def test_bootstrap_labels_dir_exists_in_repo(self) -> None:
        """Deployment bootstrap: the repo carries an empty (gitkeep'd)
        ``data/.labels`` so the FIRST v3 backup does not fail-closed
        on a missing tree."""
        import trader.replay.pipeline_hooks as ph

        repo_root = Path(ph.__file__).resolve().parent.parent.parent
        labels = repo_root / "data" / ".labels"
        assert labels.is_dir()
        assert any(labels.iterdir()), "data/.labels must keep a .gitkeep"
