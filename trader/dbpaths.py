"""Database path resolution and live-DB protection (issue #119).

Two layers of defense keep tests and AI development operations away from the
live runtime database ``<repo>/data/trader.db``:

1. Path resolution — a single environment variable ``AUTO_POLYMARKET_DB_PATH``
   overrides every default DB path (app default, CLI ``--db`` default). The
   pytest conftest autouse fixture sets it per-test to a ``tmp_path`` location,
   and pytest-spawned subprocesses inherit it through ``os.environ``.
2. Fail-closed guard — in test mode (``PYTEST_CURRENT_TEST`` present), opening
   a DB whose canonical path resolves to the repository live
   ``data/trader.db`` raises :class:`LiveDatabaseAccessError` *before* the
   file is opened or initialized. Relative paths, absolute paths, and symlink
   aliases are all resolved to their canonical form first. Production
   (test flag unset) keeps defaulting to ``data/trader.db`` unchanged.
"""

from __future__ import annotations

import os
from pathlib import Path

DB_PATH_ENV = "AUTO_POLYMARKET_DB_PATH"
DEFAULT_DB_PATH = "data/trader.db"


class LiveDatabaseAccessError(RuntimeError):
    """Raised when test mode attempts to open the live runtime database."""


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def live_db_path() -> Path:
    """Canonical absolute path of the live runtime DB in this checkout."""
    return repo_root() / "data" / "trader.db"


def is_test_mode() -> bool:
    # PYTEST_CURRENT_TEST is only set inside a running pytest test
    # (including pytest-launched subprocesses when inherited via env).
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


def resolve_db_path(explicit: str | Path | None = None) -> Path:
    """Resolve the effective DB path: explicit argument wins, then the
    ``AUTO_POLYMARKET_DB_PATH`` environment override, then the production
    default ``data/trader.db``."""
    if explicit:
        return Path(explicit)
    env_value = os.environ.get(DB_PATH_ENV)
    if env_value:
        return Path(env_value)
    return Path(DEFAULT_DB_PATH)


def guard_live_db(path: str | Path) -> Path:
    """Fail-closed check before opening a DB (issue #119).

    In test mode, refuse any path whose canonical (resolved, symlink-followed)
    location is the live repository ``data/trader.db``. Anywhere else
    (including ``/tmp/.../data/trader.db``) is allowed. Non-test mode is a
    no-op so production cron/runtime behavior is unchanged.
    """
    candidate = Path(path)
    try:
        canonical = candidate.resolve()
    except OSError:
        canonical = Path(os.path.abspath(str(candidate)))
    if is_test_mode() and canonical == live_db_path():
        raise LiveDatabaseAccessError(
            "refusing to open the live runtime database "
            f"{live_db_path()} in test mode (issue #119); use a tmp_path "
            f"or the {DB_PATH_ENV} environment override instead"
        )
    return candidate
