"""Regression: football_ingest auto-backup wiring (issue #126).

Every successful ingest run must leave a timestamped backup next to the
DB (default <db parent>/backups), mirroring trader.db local-backup-only
policy, unless --no-backup is passed.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts import football_ingest  # noqa: E402


@dataclass
class _FakeReport:
    outcomes: list = field(default_factory=list)

    def summary(self) -> str:
        return "fake ingest summary"


def _run_main(tmp_path: Path, *extra: str) -> int:
    db = tmp_path / "football.db"

    def _fake_ingest(*args, **kwargs):
        return _FakeReport()

    original = football_ingest.ingest_free_providers
    football_ingest.ingest_free_providers = _fake_ingest
    try:
        return football_ingest.main(
            [
                "--db",
                str(db),
                "--skip-football-data",
                "--skip-clubelo",
                # #474: feed defaults ON — keep this backup-wiring test
                # hermetic (no real fixtures.csv fetch)
                "--no-fixtures-feed",
                *extra,
            ]
        )
    finally:
        football_ingest.ingest_free_providers = original


def test_main_creates_backup_by_default(tmp_path):
    rc = _run_main(tmp_path)
    assert rc == 0
    backups = list((tmp_path / "backups").glob("football-*.db"))
    assert len(backups) == 1, "expected exactly one timestamped backup"


def test_main_backup_respects_custom_dir(tmp_path):
    backup_dir = tmp_path / "custom-backups"
    rc = _run_main(tmp_path, "--backup-dir", str(backup_dir))
    assert rc == 0
    assert len(list(backup_dir.glob("football-*.db"))) == 1


def test_main_no_backup_flag_skips_backup(tmp_path):
    rc = _run_main(tmp_path, "--no-backup")
    assert rc == 0
    backups_dir = tmp_path / "backups"
    assert not backups_dir.exists() or not list(
        backups_dir.glob("football-*.db")
    )
