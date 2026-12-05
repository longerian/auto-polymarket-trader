"""Verify the frozen manifest for two closed, test-owned SQLite copies."""

import hashlib
import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from fixtures.v3_07g_maintenance_backup_fixture import (
    EXPECTED_BINDING,
    BackupReadConclusion,
    BackupReadError,
    create_backup_fixtures,
)
from fixtures.v3_07j_backup_second_copy_fixture import (
    COPY_PATHS,
    PRIMARY_PATH,
    SECOND_PATH,
    BackupEntry,
    BackupManifest,
    verify_backup_pair,
)

_SOURCE_DIR = "source-fixtures"
_INVENTORY = {
    _SOURCE_DIR,
    f"{_SOURCE_DIR}/source.db",
    f"{_SOURCE_DIR}/scratch.db",
    f"{_SOURCE_DIR}/invalid.db",
    f"{_SOURCE_DIR}/other.db",
    f"{_SOURCE_DIR}/wrong-schema.db",
    "primary",
    "second",
    PRIMARY_PATH,
    SECOND_PATH,
}
_SUCCESS = BackupReadConclusion(
    sqlite_quick_check_ok=True, fixture_binding_verified=True
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def backup_pair(tmp_path: Path) -> tuple[Path, BackupManifest]:
    root = tmp_path / "maintenance copies #07j %"
    source_root = root / _SOURCE_DIR
    source_root.mkdir(parents=True)
    create_backup_fixtures(source_root)
    # Derive expected bytes from the closed 07G backup, before either copy exists.
    backup = source_root / "scratch.db"
    digest = _sha256(backup)
    manifest = BackupManifest(
        version=1,
        fixture_id=EXPECTED_BINDING.fixture_id,
        entries=tuple(BackupEntry(relative, digest) for relative in COPY_PATHS),
    )
    for relative in COPY_PATHS:
        copy = root / relative
        copy.parent.mkdir()
        shutil.copyfile(backup, copy)
    return root, manifest


def _snapshot(
    root: Path, expected_inventory: set[str]
) -> dict[str, tuple[str, ...]]:
    paths = {path.relative_to(root).as_posix(): path for path in root.rglob("*")}
    assert paths.keys() == expected_inventory, "unexpected fixture file inventory"
    snapshot = {}
    for name, path in paths.items():
        if path.is_symlink():
            snapshot[name] = ("symlink", os.readlink(path), _sha256(path))
        elif path.is_dir():
            snapshot[name] = ("directory",)
        else:
            assert path.is_file(), "unexpected fixture file type"
            snapshot[name] = ("file", _sha256(path))
    return snapshot


def _assert_verification(
    root: Path,
    manifest: BackupManifest,
    failure: str | None = None,
    *,
    missing: frozenset[str] = frozenset(),
) -> None:
    before = _snapshot(root, _INVENTORY - missing)
    try:
        if failure is None:
            assert verify_backup_pair(root, manifest) == (_SUCCESS, _SUCCESS)
        else:
            with pytest.raises(BackupReadError) as rejected:
                verify_backup_pair(root, manifest)
            error = rejected.value
            assert error.args == (failure,)
            assert error.__cause__ is None and error.__context__ is None
    finally:
        assert _snapshot(root, _INVENTORY - missing) == before, (
            "backup verification changed fixture bytes"
        )


def test_two_independent_backup_copies_match_manifest(backup_pair):
    root, manifest = backup_pair
    assert not (root / PRIMARY_PATH).samefile(root / SECOND_PATH)
    _assert_verification(root, manifest)


def test_missing_second_backup_is_refused(backup_pair):
    root, manifest = backup_pair
    (root / SECOND_PATH).unlink()
    _assert_verification(
        root, manifest, "backup_copy_unavailable", missing=frozenset({SECOND_PATH})
    )


@pytest.mark.parametrize(
    ("source", "destination", "index", "failure"),
    [
        ("other.db", PRIMARY_PATH, 0, "fixture_binding_mismatch"),
        ("other.db", SECOND_PATH, 1, "fixture_binding_mismatch"),
        ("invalid.db", SECOND_PATH, 1, "invalid_sqlite"),
        ("wrong-schema.db", SECOND_PATH, 1, "fixture_binding_mismatch"),
    ],
    ids=["primary-id", "second-id", "second-format", "second-schema"],
)
def test_matching_hash_does_not_bypass_sqlite_checks(
    backup_pair, source, destination, index, failure
):
    root, manifest = backup_pair
    alternate = root / _SOURCE_DIR / source
    entries = list(manifest.entries)
    entries[index] = replace(entries[index], sha256=_sha256(alternate))
    manifest = replace(manifest, entries=tuple(entries))
    shutil.copyfile(alternate, root / destination)
    _assert_verification(root, manifest, failure)


@pytest.mark.parametrize(
    "case",
    [
        "version",
        "identity",
        "missing-entry",
        "duplicate",
        "unexpected-path",
        "traversal",
        "digest",
    ],
)
def test_malformed_manifest_is_refused(backup_pair, case):
    root, manifest = backup_pair
    primary, second = manifest.entries
    match case:
        case "version":
            manifest = replace(manifest, version=2)
        case "identity":
            manifest = replace(manifest, fixture_id="other-fixture")
        case "missing-entry":
            manifest = replace(manifest, entries=(primary,))
        case "duplicate":
            manifest = replace(manifest, entries=(primary, primary))
        case "unexpected-path":
            second = replace(second, relative_path="second/unknown.db")
            manifest = replace(manifest, entries=(primary, second))
        case "traversal":
            second = replace(second, relative_path="second/../primary/backup.db")
            manifest = replace(manifest, entries=(primary, second))
        case "digest":
            manifest = replace(manifest, entries=(primary, replace(second, sha256="x")))
    _assert_verification(root, manifest, "invalid_manifest")


def test_well_formed_but_wrong_manifest_digest_is_refused(backup_pair):
    root, manifest = backup_pair
    primary, second = manifest.entries
    wrong = _sha256(root / _SOURCE_DIR / "other.db")
    manifest = replace(manifest, entries=(primary, replace(second, sha256=wrong)))
    _assert_verification(root, manifest, "backup_hash_mismatch")


@pytest.mark.parametrize("relative", COPY_PATHS)
def test_copy_changed_after_manifest_was_frozen_is_refused(backup_pair, relative):
    root, manifest = backup_pair
    shutil.copyfile(root / _SOURCE_DIR / "other.db", root / relative)
    _assert_verification(root, manifest, "backup_hash_mismatch")


def test_hard_link_to_primary_is_not_an_independent_copy(backup_pair):
    root, manifest = backup_pair
    second = root / SECOND_PATH
    second.unlink()
    second.hardlink_to(root / PRIMARY_PATH)
    assert second.samefile(root / PRIMARY_PATH)
    _assert_verification(root, manifest, "backup_copies_not_independent")


@pytest.mark.skipif(os.name == "nt", reason="symlinks require Windows privileges")
def test_symbolic_link_to_primary_is_not_an_independent_copy(backup_pair):
    root, manifest = backup_pair
    second = root / SECOND_PATH
    second.unlink()
    second.symlink_to(root / PRIMARY_PATH)
    assert second.samefile(root / PRIMARY_PATH)
    _assert_verification(root, manifest, "backup_path_invalid")
