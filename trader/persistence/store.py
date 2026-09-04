"""Connection and fail-closed open guards for the isolated V3 store.

This is pre-cutover rehearsal infrastructure, not production routing.
The store:

- requires an explicit caller-supplied path — there is no default
  production path and no ``AUTO_POLYMARKET_DB_PATH`` fallback;
- refuses the canonical live V2 ``data/trader.db`` path, including
  symlink aliases, before the file is opened or written, in every mode
  (not only under pytest);
- rejects V2-shaped, foreign-application, mixed-marker, malformed, and
  newer-schema files through :mod:`trader.persistence.schema`.

The package stays disconnected from the V2 CLI, automation, Storage,
risk, approval, and execution composition roots.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Self

from trader.dbpaths import live_db_path
from trader.persistence import schema
from trader.persistence.errors import V3StoreIdentityError, V3StorePathError
from trader.persistence.repository import (
    _REPOSITORY_CAPABILITY,
    CandidateRepository,
)


class CandidateStore:
    """Owns one SQLite connection to an isolated V3 candidate store."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        path: Path,
        repository: CandidateRepository,
    ) -> None:
        self.conn = conn
        self.path = path
        self._repository = repository

    @classmethod
    def open(cls, path: str | Path) -> CandidateStore:
        """Open (or initialize) the isolated V3 candidate store.

        ``path`` is required and caller-supplied. Reusing the live V2
        database is impossible by construction: the canonical live path
        and its symlink aliases are refused before anything is opened.
        """
        store_path = _require_explicit_path(path)
        _reject_live_v2_path(store_path)
        fresh = not store_path.exists() or store_path.stat().st_size == 0
        store_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(store_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            if fresh:
                schema.initialize_store(conn)
            else:
                _validate_readable_store(conn, store_path)
            # Set only after identity validation so a non-SQLite file can
            # never surface as a raw sqlite3 error from this pragma.
            conn.execute("PRAGMA foreign_keys = ON")
        except BaseException:
            conn.close()
            raise
        repository = CandidateRepository(conn, _REPOSITORY_CAPABILITY)
        return cls(conn, store_path, repository)

    def repository(self) -> CandidateRepository:
        return self._repository

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _require_explicit_path(path: str | Path) -> Path:
    if isinstance(path, str):
        if not path.strip():
            raise V3StorePathError(
                "an explicit non-empty store path is required; the "
                "isolated V3 store has no default path"
            )
        return Path(path)
    if not isinstance(path, Path) or not str(path).strip():
        raise V3StorePathError(
            "an explicit non-empty store path is required; the "
            "isolated V3 store has no default path"
        )
    return path


def _reject_live_v2_path(path: Path) -> None:
    """Refuse the canonical live V2 DB path in every mode.

    Resolution follows symlink aliases first, so an alias can never
    smuggle the live V2 store into V3 persistence. Unlike the V2
    issue #119 guard, this check is unconditional: the V3 store has no
    production authority and no reason to ever touch the live file.
    """
    try:
        canonical = path.resolve()
    except OSError:
        canonical = Path(os.path.abspath(str(path)))
    live = live_db_path()
    if _same_path(canonical, live):
        raise V3StorePathError(
            "refusing to open the live V2 runtime database "
            f"{live} as the isolated V3 candidate store; pass an "
            "explicit non-live path (this store never reads or writes "
            "the V2 database in any mode)"
        )


def _validate_readable_store(
    conn: sqlite3.Connection, store_path: Path
) -> None:
    try:
        schema.validate_existing_store(conn)
    except sqlite3.DatabaseError as exc:
        raise V3StoreIdentityError(
            f"file at {store_path} is not a readable SQLite database: "
            f"{exc}",
            reason="not_sqlite",
        ) from exc


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left)) == os.path.normcase(str(right))
