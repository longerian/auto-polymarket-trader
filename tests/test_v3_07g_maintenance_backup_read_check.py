"""Read-only backup inspection over independent synthetic SQLite inputs."""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest
from fixtures.v3_07g_maintenance_backup_fixture import (
    EXPECTED_BINDING,
    OTHER_BINDING,
    BackupReadConclusion,
    BackupReadError,
    create_backup_fixtures,
    inspect_backup,
)

_INPUT_NAMES = {"source.db", "scratch.db", "invalid.db", "other.db", "wrong-schema.db"}
_SUCCESS = BackupReadConclusion(
    sqlite_quick_check_ok=True, fixture_binding_verified=True
)


def _snapshot(root: Path) -> dict[str, str]:
    entries = {entry.name: entry for entry in root.iterdir()}
    if entries.keys() != _INPUT_NAMES or not all(
        entry.is_file() for entry in entries.values()
    ):
        raise AssertionError("unexpected fixture file inventory")
    return {
        name: hashlib.sha256(path.read_bytes()).hexdigest()
        for name, path in entries.items()
    }


@pytest.mark.parametrize(
    ("filename", "binding", "failure"),
    [
        ("source.db", EXPECTED_BINDING, None),
        ("scratch.db", EXPECTED_BINDING, None),
        ("invalid.db", EXPECTED_BINDING, "invalid_sqlite"),
        ("other.db", EXPECTED_BINDING, "fixture_binding_mismatch"),
        ("other.db", OTHER_BINDING, None),
        ("wrong-schema.db", EXPECTED_BINDING, "fixture_binding_mismatch"),
        (
            "scratch.db",
            replace(EXPECTED_BINDING, work_rows=EXPECTED_BINDING.work_rows[:1]),
            "fixture_binding_mismatch",
        ),
        (
            "scratch.db",
            replace(
                EXPECTED_BINDING,
                work_rows=(("work-01", "completed", 1), ("work-02", "completed", 2)),
            ),
            "fixture_binding_mismatch",
        ),
    ],
    ids=[
        "committed-source",
        "online-backup",
        "invalid-format",
        "wrong-fixture-id",
        "complete-alternate-fixture",
        "same-values-wrong-schema",
        "wrong-row-count",
        "wrong-row-content",
    ],
)
def test_maintenance_backup_read_check(tmp_path, filename, binding, failure):
    root = tmp_path / "maintenance backup #07g %"
    root.mkdir()
    create_backup_fixtures(root)
    before = _snapshot(root)
    try:
        if failure is None:
            assert inspect_backup(root / filename, binding) == _SUCCESS
        else:
            with pytest.raises(BackupReadError) as rejected:
                inspect_backup(root / filename, binding)
            error = rejected.value
            if error.args != (failure,) or error.__cause__ or error.__context__:
                raise AssertionError("unexpected backup read failure details")
    finally:
        if _snapshot(root) != before:
            raise AssertionError("backup inspection changed fixture bytes")
