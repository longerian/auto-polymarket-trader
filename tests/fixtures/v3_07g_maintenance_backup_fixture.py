"""Test-owned producer and inspector for closed synthetic SQLite fixtures."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True, slots=True)
class FixtureBinding:
    fixture_id: str
    work_rows: tuple[tuple[str, str, int], ...]


EXPECTED_BINDING = FixtureBinding(
    fixture_id="v3-07g-maintenance",
    work_rows=(("work-01", "pending", 1), ("work-02", "completed", 2)),
)
OTHER_BINDING = replace(EXPECTED_BINDING, fixture_id="v3-07g-other")


@dataclass(frozen=True, slots=True)
class BackupReadConclusion:
    sqlite_quick_check_ok: bool
    fixture_binding_verified: bool


class BackupReadError(Exception):
    """Fixed failure category for a refused fixture read."""


def _require_closed_rollback_file(path: Path) -> None:
    if not path.is_file():
        raise OSError
    # SQLite mode=ro can still create WAL/SHM files. Fence off WAL-format
    # databases and existing sidecars before handing the path to SQLite.
    with path.open("rb") as handle:
        header = handle.read(20)
    if not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01":
        raise OSError
    for suffix in ("-journal", "-wal", "-shm"):
        sibling = path.with_name(path.name + suffix)
        try:
            sibling.lstat()
        except FileNotFoundError:
            continue
        raise OSError


def _connect_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def _matches_fixture_schema(connection: sqlite3.Connection) -> bool:
    tables = connection.execute(
        """SELECT name, type FROM sqlite_schema
           WHERE type IN ('table', 'view') AND name NOT GLOB 'sqlite_*'
           ORDER BY name LIMIT 3"""
    ).fetchall()
    binding_columns = connection.execute("PRAGMA table_xinfo('fixture_binding')")
    work_columns = connection.execute("PRAGMA table_xinfo('fixture_work')")
    return (
        tables == [("fixture_binding", "table"), ("fixture_work", "table")]
        and tuple(row[1] for row in binding_columns) == ("fixture_id",)
        and tuple(row[1] for row in work_columns) == ("work_id", "state", "position")
    )


def inspect_backup(path: Path, expected: FixtureBinding) -> BackupReadConclusion:
    """Read one closed synthetic artifact and report its fixed conclusions."""
    try:
        path = path.resolve(strict=True)
        _require_closed_rollback_file(path)
        with closing(_connect_read_only(path)) as connection:
            quick_check = connection.execute("PRAGMA quick_check").fetchall()
            if quick_check != [("ok",)]:
                raise sqlite3.DatabaseError
            if not _matches_fixture_schema(connection):
                raise BackupReadError("fixture_binding_mismatch")
            id_rows = connection.execute(
                "SELECT * FROM fixture_binding LIMIT 2"
            ).fetchall()
            work_rows = connection.execute(
                "SELECT * FROM fixture_work ORDER BY work_id LIMIT ?",
                (len(expected.work_rows) + 1,),
            ).fetchall()
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        # Raise after the handler so no raw filesystem or SQLite error is chained.
        pass
    else:
        if id_rows != [(expected.fixture_id,)] or work_rows != list(expected.work_rows):
            raise BackupReadError("fixture_binding_mismatch")
        return BackupReadConclusion(
            sqlite_quick_check_ok=True, fixture_binding_verified=True
        )
    raise BackupReadError("invalid_sqlite")


def _write_fixture(path: Path, binding: FixtureBinding) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE fixture_binding (fixture_id TEXT NOT NULL)")
        connection.execute(
            """CREATE TABLE fixture_work (
                work_id TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                position INTEGER NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO fixture_binding VALUES (?)", (binding.fixture_id,)
        )
        connection.executemany(
            "INSERT INTO fixture_work VALUES (?, ?, ?)", binding.work_rows
        )


def create_backup_fixtures(root: Path) -> None:
    """Generate committed test data and an online backup inside a fresh test root."""
    source = root / "source.db"
    _write_fixture(source, EXPECTED_BINDING)
    with (
        closing(_connect_read_only(source)) as reader,
        closing(sqlite3.connect(root / "scratch.db")) as writer,
    ):
        reader.backup(writer)
    (root / "invalid.db").write_bytes(b"v3-07g invalid sqlite fixture\n")
    _write_fixture(root / "other.db", OTHER_BINDING)
    wrong_schema = root / "wrong-schema.db"
    _write_fixture(wrong_schema, EXPECTED_BINDING)
    with closing(sqlite3.connect(wrong_schema)) as connection, connection:
        connection.execute(
            "ALTER TABLE fixture_binding RENAME COLUMN fixture_id TO other_id"
        )
