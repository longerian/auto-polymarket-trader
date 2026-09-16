# Hermetic tests for the data-asset inventory scanner (issue #236 PR-A
# §一, PR #237 review P2 backup-path/matching fixes).

import sqlite3

from trader.replay.inventory import (
    DEFAULT_ASSET_SPECS,
    AssetSpec,
    dump_inventory_report,
    scan_data_assets,
)


def _make_sqlite(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.commit()
    conn.close()


def _spec(name, rel, kind="sqlite", backup=None, retention="x", replay_safe=False,
          backup_base="data", backup_glob=None):
    return AssetSpec(
        name=name,
        rel_path=rel,
        kind=kind,
        backup_rel_path=backup,
        backup_base=backup_base,
        backup_glob=backup_glob,
        retention=retention,
        replay_safe_retention=replay_safe,
        notes="test",
    )


def test_existing_assets_reported_with_quick_check(tmp_path):
    _make_sqlite(tmp_path / "data" / "trader.db")
    (tmp_path / "data" / "backups").mkdir(parents=True)
    (tmp_path / "data" / "backups" / "b1.db").write_bytes(b"x")
    report = scan_data_assets(
        tmp_path / "data", repo_root=tmp_path,
        specs=(_spec("trader.db", "trader.db", backup="backups"),),
    )
    (asset,) = report["assets"]
    assert asset["exists"] is True
    assert asset["quick_check"] == "ok"
    assert asset["backup_files_found"] == 1
    assert "retention_not_replay_safe" in asset["gaps"]


def test_repo_root_backup_dir_resolved_against_repo_root(tmp_path):
    """trader.db backups live in repo-root backups/, not data/backups
    (PR #237 review P2 — the old scan mis-resolved to data/backups)."""
    _make_sqlite(tmp_path / "data" / "trader.db")
    repo_backups = tmp_path / "backups"
    repo_backups.mkdir()
    (repo_backups / "trader-20260915T000000Z.db").write_bytes(b"bak")
    # decoy: a data/backups dir with unrelated files must NOT count
    (tmp_path / "data" / "backups").mkdir(parents=True)
    (tmp_path / "data" / "backups" / "unrelated.txt").write_bytes(b"x")

    report = scan_data_assets(
        tmp_path / "data",
        repo_root=tmp_path,
        specs=(
            _spec("trader.db", "trader.db", backup="backups",
                  backup_base="repo", backup_glob="trader-*.db"),
        ),
    )
    (asset,) = report["assets"]
    assert asset["backup_files_found"] == 1
    assert "backup_path_empty_or_no_matching_files" not in asset["gaps"]
    assert report["assets"][0]["backup_dir"] == "backups"


def test_backup_existence_requires_asset_matching_files(tmp_path):
    """A backup dir containing arbitrary files proves nothing."""
    _make_sqlite(tmp_path / "data" / "trader.db")
    repo_backups = tmp_path / "backups"
    repo_backups.mkdir()
    (repo_backups / "pre-merge-restore.db").write_bytes(b"bak")
    (repo_backups / "notes.txt").write_bytes(b"notes")

    report = scan_data_assets(
        tmp_path / "data",
        repo_root=tmp_path,
        specs=(
            _spec("trader.db", "trader.db", backup="backups",
                  backup_base="repo", backup_glob="trader-*.db"),
        ),
    )
    (asset,) = report["assets"]
    assert asset["backup_files_found"] == 0
    assert "backup_path_empty_or_no_matching_files" in asset["gaps"]


def test_missing_asset_flagged(tmp_path):
    report = scan_data_assets(
        tmp_path / "data", repo_root=tmp_path,
        specs=(_spec("ledgers.db", "strategy-v2/ledgers.db", backup=None),),
    )
    (asset,) = report["assets"]
    assert asset["exists"] is False
    assert "asset_missing" in asset["gaps"]
    assert "no_independent_backup_path" in asset["gaps"]


def test_directory_assets_counted(tmp_path):
    raw = tmp_path / "data" / "football" / "raw" / "understat"
    raw.mkdir(parents=True)
    (raw / "a.json").write_bytes(b"12345")
    (raw / "b.json").write_bytes(b"123")
    report = scan_data_assets(
        tmp_path / "data",
        repo_root=tmp_path,
        specs=(_spec("football/raw/", "football/raw", kind="directory"),),
        quick_check=False,
    )
    (asset,) = report["assets"]
    assert asset["exists"] is True
    assert asset["file_count"] == 2
    assert asset["size_bytes"] == 8
    assert "no_independent_backup_path" in asset["gaps"]


def test_empty_backup_dir_flagged(tmp_path):
    _make_sqlite(tmp_path / "data" / "football.db")
    (tmp_path / "data" / "football" / "backups").mkdir(parents=True)
    report = scan_data_assets(
        tmp_path / "data",
        repo_root=tmp_path,
        specs=(
            _spec("football.db", "football.db", backup="football/backups"),
        ),
    )
    (asset,) = report["assets"]
    assert "backup_path_empty_or_no_matching_files" in asset["gaps"]


def test_corrupt_sqlite_flags_quick_check(tmp_path):
    (tmp_path / "data").mkdir(parents=True)
    (tmp_path / "data" / "bad.db").write_bytes(b"this is not sqlite at all")
    report = scan_data_assets(
        tmp_path / "data", repo_root=tmp_path,
        specs=(_spec("bad.db", "bad.db"),),
    )
    (asset,) = report["assets"]
    assert asset["quick_check"] != "ok"
    assert "sqlite_quick_check_not_ok" in asset["gaps"]


def test_issue_236_asset_roster_complete():
    """The declared roster covers every asset named in issue #236 §三
    (PR #237 review P2: eval-traces was missing)."""
    names = {s.name for s in DEFAULT_ASSET_SPECS}
    for required in (
        "trader.db",
        "strategy-v2/ledgers.db",
        "football/football.db",
        "football/raw/",
        "replay-bundles/",
        "runs/",
        "eval-traces/",
        "eval-reports/",
        "research-bench/",
        "evolution/",
        "hindsight-gaps/",
    ):
        assert required in names, f"missing issue #236 asset: {required}"
    # trader.db backup must be repo-root based with a matching glob
    trader = next(s for s in DEFAULT_ASSET_SPECS if s.name == "trader.db")
    assert trader.backup_base == "repo"
    assert trader.backup_glob == "trader-*.db"


def test_report_uses_repo_relative_paths(tmp_path):
    _make_sqlite(tmp_path / "data" / "trader.db")
    report = scan_data_assets(
        tmp_path / "data", repo_root=tmp_path,
        specs=(_spec("trader.db", "trader.db"),),
        quick_check=False,
    )
    assert report["data_root"] == "data"
    assert str(tmp_path) not in dump_inventory_report(report)


def test_summary_and_json_dump(tmp_path):
    _make_sqlite(tmp_path / "data" / "a.db")
    report = scan_data_assets(
        tmp_path / "data",
        repo_root=tmp_path,
        specs=(
            _spec("a.db", "a.db", replay_safe=True),
            _spec("b.db", "b.db"),
        ),
        quick_check=False,
    )
    assert report["summary"] == {
        "total_assets": 2,
        "existing": 1,
        "assets_with_gaps": 2,
        "replay_safe_retention": 1,
    }
    text = dump_inventory_report(report)
    assert '"exists": true' in text
