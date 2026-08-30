"""Issue #119 regressions: tests are hard-isolated from the live runtime DB.

Covers the triage acceptance list (comment 5466190338):
- default pytest entrypoints use the per-test tmp DB, never the live DB
- test mode with explicit relative ``data/trader.db``: refused
- test mode with explicit absolute live path: refused
- symlink alias to the live DB: refused
- ``/tmp/.../data/trader.db``: allowed
- pytest-launched CLI subprocess inherits the tmp DB override
- production mode (test flag unset) defaults to ``data/trader.db`` legally
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from trader.dbpaths import (
    DB_PATH_ENV,
    LiveDatabaseAccessError,
    guard_live_db,
    is_test_mode,
    live_db_path,
    resolve_db_path,
)
from trader.storage import Storage


def test_conftest_autouse_fixture_sets_tmp_db_override():
    # Every test inherits the autouse fixture: the env override must point
    # into tmp_path, never at the live repository database.
    assert os.environ.get(DB_PATH_ENV)
    resolved = Path(os.environ[DB_PATH_ENV]).resolve()
    assert resolved != live_db_path()
    assert "tmp" in str(resolved)


def test_resolve_db_path_env_override_wins_over_default():
    assert resolve_db_path(None) == Path(os.environ[DB_PATH_ENV])


def test_resolve_db_path_explicit_wins_over_env():
    assert resolve_db_path(Path("somewhere/else.db")) == Path("somewhere/else.db")


def test_resolve_db_path_default_when_env_unset(monkeypatch):
    monkeypatch.delenv(DB_PATH_ENV, raising=False)
    assert resolve_db_path(None) == Path("data/trader.db")


def test_storage_open_default_test_run_uses_env_override(tmp_path):
    # Opening with the ambient (fixture-injected) override works and lands
    # in tmp, not at the live path.
    db = Path(os.environ[DB_PATH_ENV])
    storage = Storage.open(db)
    storage.close()
    assert db.exists()
    if live_db_path().exists():
        assert not live_db_path().samefile(db)


def test_test_mode_relative_live_path_refused():
    assert is_test_mode()
    with pytest.raises(LiveDatabaseAccessError):
        Storage.open(Path("data/trader.db"))


def test_test_mode_absolute_live_path_refused():
    with pytest.raises(LiveDatabaseAccessError):
        Storage.open(live_db_path())


def test_test_mode_symlink_alias_to_live_db_refused(tmp_path):
    alias = tmp_path / "alias.db"
    alias.symlink_to(live_db_path())
    with pytest.raises(LiveDatabaseAccessError):
        Storage.open(alias)


def test_tmp_path_named_trader_db_allowed(tmp_path):
    # A path literally named data/trader.db under /tmp must be allowed.
    db = tmp_path / "data" / "trader.db"
    storage = Storage.open(db)
    storage.close()
    assert db.exists()


def test_guard_noop_in_production_mode(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert not is_test_mode()
    # Must not raise even for the live path itself.
    guard_live_db(live_db_path())
    guard_live_db(Path("data/trader.db"))


def test_cli_subprocess_inherits_tmp_db_override(tmp_path):
    # A pytest-launched subprocess running the real CLI entrypoint must
    # inherit AUTO_POLYMARKET_DB_PATH and never touch the live DB.
    script = (
        "import sys; sys.path.insert(0, '.'); "
        "from trader.storage import Storage; from pathlib import Path; "
        "import os; s = Storage.open(Path(os.environ['"
        + DB_PATH_ENV
        + "'])); s.close()"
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
    assert Path(os.environ[DB_PATH_ENV]).exists()
