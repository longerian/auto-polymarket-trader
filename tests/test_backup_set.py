"""Issue #236 PR-B tests: backup set, verify, restore rehearsal, retention.

Hermetic: everything runs inside autouse tmp dirs; no live repo data
is touched; source DBs are created per-test.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from trader.replay import backup as prb  # noqa: E402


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
    # Belt and braces: refuse to operate on the real repo from tests.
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
    return repo


@pytest.fixture
def backup_root(tmp_path: Path) -> Path:
    d = tmp_path / "backup-root"
    d.mkdir()
    return d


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
            snap = result.backup_set_dir / "stores" / Path(store.source_rel).name
            assert snap.is_file()
            assert snap.stat().st_size > 0
            # snapshot is a real, queryable SQLite db
            conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
            try:
                n = conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]
                assert n == 3
            finally:
                conn.close()

    def test_missing_store_fails_closed(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        (fake_repo / "data" / "strategy-v2" / "ledgers.db").unlink()
        with pytest.raises(prb.BackupSetError, match="sqlite store missing"):
            prb.build_backup_set(fake_repo, backup_root)

    def test_backup_root_inside_data_root_rejected(
        self, fake_repo: Path
    ) -> None:
        with pytest.raises(prb.BackupSetError, match="outside the live data root"):
            prb.build_backup_set(fake_repo, fake_repo / "data" / "backups")

    def test_manifest_is_write_once(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        manifest_path = result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME
        with pytest.raises(prb.ManifestExistsError):
            prb._write_new_file(manifest_path, b"tamper")

    def test_manifest_records_absent_trees_honestly(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        # runs/ and eval dirs do not exist in the fake repo
        result = prb.build_backup_set(fake_repo, backup_root)
        by_name = {t.name: t for t in result.trees}
        assert by_name["runs"].exists is False
        assert by_name["runs"].file_count == 0
        assert by_name["data/football/raw"].exists is True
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

    def test_second_copy_created_and_verified(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        second = tmp_path / "second-copy"
        result = prb.build_backup_set(fake_repo, backup_root, second_copy_root=second)
        assert result.manifest["second_copy"] is not None
        copied = Path(result.manifest["second_copy"])
        report = prb.verify_backup_set(copied)
        assert report["status"] == "ok"

    def test_schema_version_in_manifest(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        assert result.manifest["schema_version"] == prb.BACKUP_SET_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# Verification (fail-closed)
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
        with pytest.raises(prb.VerificationError, match="hash mismatch|quick_check"):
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
        with pytest.raises(prb.VerificationError, match="missing manifest"):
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
        # restored DB is queryable
        snap = target / "stores" / "trader.db"
        conn = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
        try:
            assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
        finally:
            conn.close()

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

    def test_rehearsal_detects_tampered_source(
        self, fake_repo: Path, backup_root: Path, tmp_path: Path
    ) -> None:
        result = prb.build_backup_set(fake_repo, backup_root)
        f = (
            result.backup_set_dir
            / "files" / "data/football/raw" / "provider-a" / "p1.json"
        )
        f.write_text("tampered")
        with pytest.raises(prb.VerificationError, match="hash mismatch"):
            prb.restore_rehearsal(
                result.backup_set_dir, tmp_path / "t", repo_root=fake_repo
            )


# ---------------------------------------------------------------------------
# Retention / reference safety
# ---------------------------------------------------------------------------


class TestRetention:
    def _unprotected(self, fake_repo: Path, backup_root: Path) -> Path:
        # build, then flip protected off in the manifest (operator action)
        result = prb.build_backup_set(fake_repo, backup_root)
        manifest_path = result.backup_set_dir / prb.BACKUP_SET_MANIFEST_NAME
        data = json.loads(manifest_path.read_text())
        data["retention"]["protected"] = False
        manifest_path.write_text(json.dumps(data, sort_keys=True) + "\n")
        return result.backup_set_dir

    def test_protected_set_never_pruned(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        prb.build_backup_set(fake_repo, backup_root)  # protected by default
        report = prb.prune_backup_sets(backup_root)
        assert report["would_delete"] == []

    def test_unprotected_unreferenced_pruned_with_apply(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        bs_dir = self._unprotected(fake_repo, backup_root)
        report = prb.prune_backup_sets(backup_root, dry_run=False)
        assert not bs_dir.exists()
        assert report["deleted"] == [bs_dir.name]

    def test_referenced_set_never_pruned(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        bs_dir = self._unprotected(fake_repo, backup_root)
        prb.register_reference(backup_root, bs_dir.name)
        report = prb.prune_backup_sets(backup_root, dry_run=False)
        assert bs_dir.exists()
        assert report["deleted"] == []

    def test_keep_ids_protect(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        bs_dir = self._unprotected(fake_repo, backup_root)
        prb.prune_backup_sets(
            backup_root, keep_ids=(bs_dir.name,), dry_run=False
        )
        assert bs_dir.exists()

    def test_manifestless_dir_blocks_all_pruning(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        bs_dir = self._unprotected(fake_repo, backup_root)
        (bs_dir / prb.BACKUP_SET_MANIFEST_NAME).unlink()
        with pytest.raises(prb.RetentionSafetyError, match="refusing to prune"):
            prb.prune_backup_sets(backup_root, dry_run=False)


# ---------------------------------------------------------------------------
# Symlink safety
# ---------------------------------------------------------------------------


class TestSymlinkSafety:
    def test_symlink_in_tree_skipped_not_followed(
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

    def test_symlink_hash_refused(self, tmp_path: Path) -> None:  # noqa: E501
        target = tmp_path / "real"
        target.write_text("x")
        link = tmp_path / "link"
        link.symlink_to(target)
        with pytest.raises(prb.BackupSetError, match="symlink"):
            prb.sha256_file(link)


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

        env_backup_root = tmp_path / "cli-backups"
        proc = subprocess.run(
            [sys.executable, self._script(), "backup",
             "--repo-root", str(fake_repo), "--backup-root", str(env_backup_root)],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0, proc.stderr
        payload, _ = json.JSONDecoder().raw_decode(proc.stdout)
        bs_dir = Path(payload["backup_set_dir"])

        proc = subprocess.run(
            [sys.executable, self._script(), "verify", "--backup-set", str(bs_dir)],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["status"] == "ok"

        proc = subprocess.run(
            [sys.executable, self._script(), "restore-rehearsal",
             "--repo-root", str(fake_repo), "--backup-set", str(bs_dir),
             "--target", str(tmp_path / "cli-restore")],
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
            [sys.executable, self._script(), "verify",
             "--backup-set", str(result.backup_set_dir)],
            capture_output=True, text=True,
        )
        assert proc.returncode == 1
        assert "FAIL-CLOSED" in proc.stderr

    def test_prune_dry_run_default(
        self, fake_repo: Path, backup_root: Path
    ) -> None:
        import subprocess

        prb.build_backup_set(fake_repo, backup_root)  # protected
        proc = subprocess.run(
            [
                sys.executable, self._script(),
                "prune", "--backup-root", str(backup_root),
            ],
            capture_output=True, text=True,
        )
        assert proc.returncode == 0
