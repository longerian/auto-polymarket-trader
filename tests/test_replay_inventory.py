# Hermetic tests for the data-asset inventory scanner (issue #236 PR-A §一).

import sqlite3

from trader.replay.inventory import (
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


def _spec(name, rel, kind="sqlite", backup=None, retention="x", replay_safe=False):
    return AssetSpec(
        name=name,
        rel_path=rel,
        kind=kind,
        backup_rel_path=backup,
        retention=retention,
        replay_safe_retention=replay_safe,
        notes="test",
    )


def test_existing_assets_reported_with_quick_check(tmp_path):
    _make_sqlite(tmp_path / "trader.db")
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / "b1.db").write_bytes(b"x")
    report = scan_data_assets(
        tmp_path, specs=(_spec("trader.db", "trader.db", backup="backups"),)
    )
    (asset,) = report["assets"]
    assert asset["exists"] is True
    assert asset["quick_check"] == "ok"
    assert asset["backup_files_found"] == 1
    assert "retention_not_replay_safe" in asset["gaps"]


def test_missing_asset_flagged(tmp_path):
    report = scan_data_assets(
        tmp_path, specs=(_spec("ledgers.db", "strategy-v2/ledgers.db", backup=None),)
    )
    (asset,) = report["assets"]
    assert asset["exists"] is False
    assert "asset_missing" in asset["gaps"]
    assert "no_independent_backup_path" in asset["gaps"]


def test_directory_assets_counted(tmp_path):
    raw = tmp_path / "football" / "raw" / "understat"
    raw.mkdir(parents=True)
    (raw / "a.json").write_bytes(b"12345")
    (raw / "b.json").write_bytes(b"123")
    report = scan_data_assets(
        tmp_path,
        specs=(_spec("football/raw/", "football/raw", kind="directory"),),
        quick_check=False,
    )
    (asset,) = report["assets"]
    assert asset["exists"] is True
    assert asset["file_count"] == 2
    assert asset["size_bytes"] == 8
    assert "no_independent_backup_path" in asset["gaps"]


def test_empty_backup_dir_flagged(tmp_path):
    _make_sqlite(tmp_path / "football.db")
    (tmp_path / "football" / "backups").mkdir(parents=True)
    report = scan_data_assets(
        tmp_path,
        specs=(
            _spec("football.db", "football.db", backup="football/backups"),
        ),
    )
    (asset,) = report["assets"]
    assert "backup_path_empty" in asset["gaps"]


def test_corrupt_sqlite_flags_quick_check(tmp_path):
    (tmp_path / "bad.db").write_bytes(b"this is not sqlite at all")
    report = scan_data_assets(
        tmp_path, specs=(_spec("bad.db", "bad.db"),)
    )
    (asset,) = report["assets"]
    assert asset["quick_check"] != "ok"
    assert "sqlite_quick_check_not_ok" in asset["gaps"]


def test_summary_and_json_dump(tmp_path):
    _make_sqlite(tmp_path / "a.db")
    report = scan_data_assets(
        tmp_path,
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
