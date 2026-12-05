"""Read-only verification for the two fixed V3-07J fixture copies."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from fixtures.v3_07g_maintenance_backup_fixture import (
    EXPECTED_BINDING,
    BackupReadConclusion,
    BackupReadError,
    inspect_backup,
)

PRIMARY_PATH = "primary/backup.db"
SECOND_PATH = "second/backup.db"
COPY_PATHS = (PRIMARY_PATH, SECOND_PATH)


@dataclass(frozen=True, slots=True)
class BackupEntry:
    relative_path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class BackupManifest:
    version: int
    fixture_id: str
    entries: tuple[BackupEntry, ...]


def _require_manifest(manifest: BackupManifest) -> None:
    if (
        not isinstance(manifest, BackupManifest)
        or type(manifest.version) is not int
        or manifest.version != 1
        or manifest.fixture_id != EXPECTED_BINDING.fixture_id
        or not isinstance(manifest.entries, tuple)
        or len(manifest.entries) != len(COPY_PATHS)
    ):
        raise BackupReadError("invalid_manifest")
    for entry, expected_path in zip(manifest.entries, COPY_PATHS, strict=True):
        if (
            not isinstance(entry, BackupEntry)
            or entry.relative_path != expected_path
            or not isinstance(entry.sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", entry.sha256) is None
        ):
            raise BackupReadError("invalid_manifest")


def verify_backup_pair(
    root: Path, manifest: BackupManifest
) -> tuple[BackupReadConclusion, BackupReadConclusion]:
    """Check two closed files in a stable directory owned by the test."""
    _require_manifest(manifest)
    try:
        root = root.resolve(strict=True)
        primary, second = (root / relative for relative in COPY_PATHS)
        for path in (primary, second):
            if path.resolve(strict=True) != path:
                raise BackupReadError("backup_path_invalid")
            if not path.is_file():
                raise BackupReadError("backup_copy_unavailable")
        if primary.samefile(second):
            raise BackupReadError("backup_copies_not_independent")
        for path, entry in zip((primary, second), manifest.entries, strict=True):
            with path.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            if digest != entry.sha256:
                raise BackupReadError("backup_hash_mismatch")
    except (OSError, RuntimeError, ValueError):
        # Surface only the fixture's fixed category, without raw IO details.
        pass
    else:
        return (
            inspect_backup(primary, EXPECTED_BINDING),
            inspect_backup(second, EXPECTED_BINDING),
        )
    raise BackupReadError("backup_copy_unavailable")
