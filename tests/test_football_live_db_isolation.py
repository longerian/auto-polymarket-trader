"""PR #140 P0-4 regressions: football.db pytest isolation parity with
trader.db (issue #119 double-layer pattern, review comment 5491169663).

Covers:
- conftest autouse env override is set and never equals the live DB;
- default ``FootballWarehouse.open()`` under pytest really creates the
  per-test tmp football DB;
- explicit live relative / absolute / symlink paths fail closed;
- a tmp-path football DB is allowed;
- pytest-launched subprocesses inherit the football DB override;
- production mode (no ``PYTEST_CURRENT_TEST``) keeps the live default
  legal.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from trader.football.warehouse import (
    FOOTBALL_DB_ENV,
    FootballWarehouse,
    LiveFootballDatabaseAccessError,
    default_football_db_path,
    guard_live_football_db,
    resolve_football_db_path,
)


def test_conftest_autouse_fixture_sets_tmp_football_db_override():
    assert os.environ.get(FOOTBALL_DB_ENV)
    resolved = Path(os.environ[FOOTBALL_DB_ENV]).resolve()
    assert resolved != default_football_db_path()
    assert resolved.name == "football.db"
    assert "tmp" in str(resolved)


def test_resolve_football_db_path_env_override_wins():
    assert resolve_football_db_path(None) == Path(os.environ[FOOTBALL_DB_ENV])


def test_default_open_in_pytest_creates_tmp_football_db():
    # No explicit path: must land in the per-test tmp override, never
    # in the live repository DB.
    wh = FootballWarehouse.open()
    try:
        created = Path(
            wh.conn.execute("PRAGMA database_list").fetchone()[2]
        )
        assert created == Path(os.environ[FOOTBALL_DB_ENV]).resolve()
        assert created.exists()
        assert created != default_football_db_path()
    finally:
        wh.close()


def test_test_mode_relative_live_path_refused(monkeypatch):
    monkeypatch.delenv(FOOTBALL_DB_ENV, raising=False)
    with pytest.raises(LiveFootballDatabaseAccessError):
        FootballWarehouse.open(Path("data/football/football.db"))


def test_test_mode_absolute_live_path_refused(monkeypatch):
    monkeypatch.delenv(FOOTBALL_DB_ENV, raising=False)
    with pytest.raises(LiveFootballDatabaseAccessError):
        FootballWarehouse.open(default_football_db_path())


def test_test_mode_symlink_alias_to_live_football_db_refused(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(FOOTBALL_DB_ENV, raising=False)
    alias = tmp_path / "sneaky-football.db"
    alias.symlink_to(default_football_db_path())
    with pytest.raises(LiveFootballDatabaseAccessError):
        FootballWarehouse.open(alias)


def test_tmp_path_named_football_db_allowed(tmp_path):
    db = tmp_path / "data" / "football" / "football.db"
    wh = FootballWarehouse.open(db)
    wh.close()
    assert db.exists()


def test_no_public_guard_bypass_parameter():
    # P0-4 item 4: the production accessor must not expose a bypass.
    import inspect

    signature = inspect.signature(FootballWarehouse.open)
    assert "_for_tests_bypass_guard" not in signature.parameters


def test_pytest_subprocess_inherits_football_db_override(tmp_path):
    """A pytest-launched subprocess (no explicit path) must open the
    inherited tmp football DB — the Phase B adapter/CLI guarantee."""
    script = (
        "import sys, os\n"
        "sys.path.insert(0, '.')\n"
        "from trader.football.warehouse import FootballWarehouse\n"
        "wh = FootballWarehouse.open()\n"
        "dbfile = wh.conn.execute('PRAGMA database_list').fetchone()[2]\n"
        "wh.close()\n"
        "print('FDB=' + dbfile)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    line = [ln for ln in result.stdout.splitlines() if ln.startswith("FDB=")]
    assert line, result.stdout + result.stderr
    opened = Path(line[0][len("FDB="):]).resolve()
    assert opened == Path(os.environ[FOOTBALL_DB_ENV]).resolve()
    assert opened != default_football_db_path()


def test_guard_noop_in_production_mode(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv(FOOTBALL_DB_ENV, raising=False)
    # Live default stays legal when not running under pytest; we only
    # exercise the guard/resolver, never actually open the live file.
    guard_live_football_db(default_football_db_path())
    guard_live_football_db(Path("data/football/football.db"))
    assert resolve_football_db_path(None) == Path(
        "data/football/football.db"
    )
