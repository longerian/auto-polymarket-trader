"""Issue #236 PR-B: consistent backup set + verify + isolated restore rehearsal.

R2 review revision (PR #242, review on HEAD 90d8d1e). Closes:

- P0 retention concurrency: one cross-process lock (flock) covers
  registry read-modify-write AND prune snapshot/preflight/delete;
  prune candidates capture (dev, ino) identity at FIRST enumeration
  and re-verify immediately before each anchored delete; backup-set
  named symlinks/abnormal nodes abort the whole prune.
- P1 GREEN semantics: required trees missing at build time fail the
  build; full mode requires copied=true; top-level skipped_symlinks
  must equal the union of per-tree lists; store size /
  sqlite_schema_version / user_version are re-verified against the
  actual snapshot; store backup_rel is unique and bound to the
  store's canonical file name.
- P1 source no-follow: a source tree root that is itself a symlink
  is never followed (recorded, degrades); SQLite store symlinks are
  rejected; per-file identity-before/after checks abort on drift.
- P1 build always final-verifies: every successful build return has
  passed strict verification of the published primary (and the
  second copy when configured).
- P2 durability/roles: manifest and registry writes are fsynced
  (file + parent dir); a second-copy instance verifying itself no
  longer treats itself as an external second copy.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

BACKUP_SET_SCHEMA_VERSION = "backup-set/v3"
BACKUP_SET_MANIFEST_NAME = "backup-set.json"

#: #249 R4 P1-1: every schema version a manifest may carry. v2 is
#: the pre-labels contract (historical REAL backups on disk and in
#: second-copy stores); v3 adds the mandatory ``data/.labels``
#: tree. Old v2 sets remain verifiable/restorable under their OWN
#: exact required-tree set — a schema NEVER retroactively changes
#: what an existing backup of that schema must contain.
BACKUP_SET_SCHEMA_VERSION_V2 = "backup-set/v2"
BACKUP_SET_SCHEMA_VERSIONS = (
    BACKUP_SET_SCHEMA_VERSION_V2,
    BACKUP_SET_SCHEMA_VERSION,
)
RETENTION_REGISTRY_NAME = "retention-registry.json"
RETENTION_LOCK_NAME = ".retention-registry.lock"

SQLITE_STORE_SPECS: tuple[str, ...] = (
    "trader.db",
    "strategy-v2/ledgers.db",
    "football/football.db",
)
REQUIRED_STORE_NAMES = frozenset(SQLITE_STORE_SPECS)

FILE_TREE_SPECS: tuple[str, ...] = (
    "data/football/raw",
    "data/replay-bundles",
    # #249 R3 P1-1: the settlement-label chains (.labels/<bundle_id>/
    # label-<n>.json) are replay evidence — WITHOUT this tree a
    # real backup→restore keeps the bundles but silently loses every
    # post-game label, breaking post-hoc scoring reproducibility.
    "data/.labels",
    "runs",
    "data/eval-traces",
    "data/eval-reports",
    "data/research-bench",
    "data/evolution",
    "data/hindsight-gaps",
)
REQUIRED_TREE_NAMES = frozenset(FILE_TREE_SPECS)

#: #249 R4 P1-1: v2's exact required tree set is the v3 set MINUS
#: the labels tree — frozen forever, because real v2 manifests
#: were generated before ``data/.labels`` existed and can never
#: contain it.
LABELS_TREE_NAME = "data/.labels"
REQUIRED_TREE_NAMES_V2 = frozenset(
    name for name in FILE_TREE_SPECS if name != LABELS_TREE_NAME
)


def required_tree_names_for(schema_version: str) -> frozenset[str]:
    """#249 R4 P1-1: exact required tree set BY SCHEMA VERSION.

    v2 → the historical set (no labels); v3 → labels mandatory
    (fail-closed when missing). Anything else is unsupported.
    """
    if schema_version == BACKUP_SET_SCHEMA_VERSION_V2:
        return REQUIRED_TREE_NAMES_V2
    if schema_version == BACKUP_SET_SCHEMA_VERSION:
        return REQUIRED_TREE_NAMES
    raise VerificationError(
        f"unsupported schema_version: {schema_version!r}"
    )

_BACKUP_SET_ID_RE = re.compile(r"^backup-set-\d{8}T\d{12}Z$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SKIP_NAMES = {".DS_Store", "__pycache__"}

_MANIFEST_TOP_KEYS = frozenset({
    "schema_version", "backup_set_id", "created_at", "mode",
    "stores", "file_trees", "second_copy", "skipped_symlinks",
    "limitations", "manifest_digest",
})
_STORE_KEYS = frozenset({
    "name", "source_rel", "backup_rel", "size_bytes", "sha256",
    "quick_check", "snapshot_at", "source_size_bytes", "source_mtime",
    "sqlite_schema_version", "sqlite_user_version",
})
_TREE_KEYS = frozenset({
    "name", "source_rel", "exists", "file_count", "total_bytes",
    "copied", "entries", "skipped_symlinks",
    "scan_started_at", "scan_finished_at",
})
_ENTRY_KEYS = frozenset({"rel_path", "size_bytes", "sha256"})
_SECOND_COPY_KEYS = frozenset({"dir", "manifest_sha256", "verified"})


class BackupSetError(RuntimeError):
    """Fail-closed base error for backup-set operations."""


class ManifestExistsError(BackupSetError):
    """The backup-set manifest already exists (write-once violation)."""


class VerificationError(BackupSetError):
    """Hash mismatch, quick_check failure or manifest inconsistency."""


class RestorePathError(BackupSetError):
    """Restore rehearsal target violates path isolation policy."""


class RetentionSafetyError(BackupSetError):
    """Prune would remove a protected/referenced backup set."""


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    if path.is_symlink():
        raise BackupSetError(f"refusing to hash symlink: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def compute_manifest_digest(manifest: dict) -> str:
    """Aggregate digest over the canonical manifest minus itself.

    The ``second_copy.manifest_sha256`` field is excluded from
    coverage to avoid a circular self-reference (it binds the digest
    value itself).
    """
    stripped = {k: v for k, v in manifest.items() if k != "manifest_digest"}
    second = stripped.get("second_copy")
    if isinstance(second, dict) and "manifest_sha256" in second:
        stripped = dict(stripped)
        stripped["second_copy"] = {**second, "manifest_sha256": None}
    return hashlib.sha256(canonical_json(stripped)).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_tree_durable(root: Path) -> None:
    """Durable staging commit: fsync ALL payload files first, then all
    directories bottom-up, BEFORE the manifest is written/published
    (R3 P1: manifest-durable-but-payload-lost must be impossible)."""
    files: list[Path] = []
    dirs: list[Path] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        dirs.append(Path(dirpath))
        for fn in filenames:
            files.append(Path(dirpath) / fn)
    for f in files:
        _fsync_file(f)
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        _fsync_dir(d)


def _write_new_file(path: Path, data: bytes, *, mode: int = 0o644) -> None:
    """Write-once publish: O_CREAT|O_EXCL|O_NOFOLLOW + fsync (file+dir)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        raise ManifestExistsError(f"refusing to overwrite: {path}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    _fsync_dir(path.parent)


def validate_backup_set_id(value: object) -> str:
    if not isinstance(value, str) or not _BACKUP_SET_ID_RE.match(value):
        raise VerificationError(f"invalid backup_set_id: {value!r}")
    return value


def validate_rel_path(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise VerificationError(f"invalid rel path: {value!r}")
    if "\\" in value or value.startswith("/"):
        raise VerificationError(f"non-canonical rel path: {value!r}")
    parts = PurePosixPath(value).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise VerificationError(f"non-canonical rel path: {value!r}")
    if PurePosixPath(value).as_posix() != value:
        raise VerificationError(f"non-canonical rel path: {value!r}")
    return value


def _path_has_symlink_component(path: Path, root: Path) -> bool:
    """True if any component between root and path is a symlink.

    Walks the ORIGINAL (non-resolved) components: resolve() would
    silently launder symlink components away.
    """
    rel = path.relative_to(root)
    current = root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _safe_walk_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    if root.is_file() and not root.is_symlink():
        return [root]
    found: list[Path] = []
    stack = [root]
    while stack:
        current = stack.pop()
        for entry in os.scandir(current):
            if entry.name in _SKIP_NAMES:
                continue
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                found.append(Path(entry.path))
    # sort by POSIX STRING order, not Path parts order (#244): a Path
    # tuple sort puts "a/b" before "a.txt" while the manifest contract
    # (and verify) uses as_posix string order ("a.txt" < "a/b"); the
    # two diverge whenever a file shares a name prefix with a directory
    found.sort(key=lambda p: p.as_posix())
    return found


def _walk_symlinks(root: Path) -> list[str]:
    found: list[str] = []
    if not root.exists():
        return found
    stack = [root]
    while stack:
        current = stack.pop()
        for entry in os.scandir(current):
            rel = Path(entry.path).relative_to(root).as_posix()
            if entry.is_symlink():
                found.append(rel)
            elif entry.is_dir(follow_symlinks=False):
                stack.append(Path(entry.path))
    found.sort()
    return found


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _overlaps(a: Path, b: Path) -> bool:
    return _is_within(a, b) or _is_within(b, a)


def _is_int(value: object) -> bool:
    """Strict int check: bool is an int subclass and must NOT pass."""
    return isinstance(value, int) and not isinstance(value, bool)


def _file_identity(path: Path) -> tuple[int, int, int, int]:
    """(dev, ino, size, mtime_ns) — drift detection for TOCTOU windows."""
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


# ---------------------------------------------------------------------------
# Backup set construction
# ---------------------------------------------------------------------------


@dataclass
class StoreBackupRecord:
    name: str
    source_rel: str
    backup_rel: str
    size_bytes: int
    sha256: str
    quick_check: str
    snapshot_at: str
    source_size_bytes: int
    source_mtime: float
    sqlite_schema_version: int
    sqlite_user_version: int


@dataclass
class TreeBackupRecord:
    name: str
    source_rel: str
    exists: bool
    file_count: int
    total_bytes: int
    copied: bool
    entries: list[dict[str, object]] = field(default_factory=list)
    skipped_symlinks: list[str] = field(default_factory=list)
    scan_started_at: str = ""
    scan_finished_at: str = ""


@dataclass
class BackupSetResult:
    backup_set_dir: Path
    second_copy_dir: Path | None
    manifest: dict
    stores: list[StoreBackupRecord]
    trees: list[TreeBackupRecord]
    verify_report: dict


def _validate_roots(
    repo_root: Path,
    backup_root: Path,
    second_copy_root: Path | None,
) -> None:
    protected: list[Path] = [repo_root]
    for rel in FILE_TREE_SPECS:
        protected.append(repo_root / rel)
    roots = (
        (backup_root, "backup_root"),
        (second_copy_root, "second_copy_root"),
    )
    for root, label in roots:
        if root is None:
            continue
        for p in protected:
            if _overlaps(root, p):
                raise BackupSetError(
                    f"{label} must not overlap the repo or any collected "
                    f"source tree: {root} vs {p}"
                )
    if second_copy_root is not None and _overlaps(backup_root, second_copy_root):
        raise BackupSetError(
            f"backup_root and second_copy_root must not overlap: "
            f"{backup_root} vs {second_copy_root}"
        )


def _assert_lexical_nofollow(base: Path, rel_parts: tuple[str, ...]) -> None:
    """Walk the ORIGINAL lexical path (never resolve): every component
    from base down must not be a symlink (R3 P1 — resolve() would
    launder repo-internal symlink components away)."""
    current = base
    for part in rel_parts:
        current = current / part
        if current.is_symlink():
            raise BackupSetError(f"symlink in source path: {current}")


def _backup_sqlite_store(source: Path, dest: Path) -> StoreBackupRecord:
    if source.is_symlink():
        raise BackupSetError(f"sqlite store is a symlink: {source}")
    if not source.is_file():
        raise BackupSetError(f"sqlite store missing: {source}")
    # SQLite identity: (dev, ino) ONLY. Normal WAL checkpointing may
    # legally change size/mtime during the online backup; that is NOT
    # source drift (R3 P1) — the backup API still yields a
    # transactionally consistent snapshot.
    _stat0 = source.stat()
    identity_before = (_stat0.st_dev, _stat0.st_ino)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() or dest.is_symlink():
        raise ManifestExistsError(f"refusing to overwrite: {dest}")
    src_conn = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    try:
        dst_conn = sqlite3.connect(str(dest))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    _stat1 = source.stat()
    if (_stat1.st_dev, _stat1.st_ino) != identity_before:
        raise VerificationError(f"source replaced during backup: {source}")
    # normalize the snapshot out of WAL mode: a WAL snapshot would grow
    # -wal/-shm sidecar files (breaking self-containment and the
    # undeclared-file check); DELETE mode keeps the archive standalone
    norm = sqlite3.connect(str(dest))
    try:
        norm.execute("PRAGMA journal_mode=DELETE")
        norm.commit()
    finally:
        norm.close()
    for sidecar in (f"{dest}-wal", f"{dest}-shm"):
        if Path(sidecar).exists():
            raise VerificationError(
                f"WAL sidecar persisted after normalization: {sidecar}"
            )
    check_conn = sqlite3.connect(f"file:{dest.resolve()}?mode=ro", uri=True)
    try:
        quick_check = str(check_conn.execute("PRAGMA quick_check").fetchone()[0])
        schema_version = int(check_conn.execute("PRAGMA schema_version").fetchone()[0])
        user_version = int(check_conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        check_conn.close()
    if quick_check != "ok":
        raise VerificationError(f"quick_check failed for {dest}: {quick_check}")
    return StoreBackupRecord(
        name="", source_rel="", backup_rel=dest.name,
        size_bytes=dest.stat().st_size, sha256=sha256_file(dest),
        quick_check=quick_check, snapshot_at=_utc_now(),
        source_size_bytes=source.stat().st_size,
        source_mtime=source.stat().st_mtime,
        sqlite_schema_version=schema_version,
        sqlite_user_version=user_version,
    )


def _collect_tree(
    source: Path, rel: str, dest_base: Path | None,
    max_tree_files: int = 200_000,
) -> TreeBackupRecord:
    record = TreeBackupRecord(
        name=rel, source_rel=rel, exists=source.exists(),
        file_count=0, total_bytes=0, copied=dest_base is not None,
        scan_started_at=_utc_now(),
    )
    if source.is_symlink():
        # source tree root itself is a symlink: NEVER follow it; the
        # whole tree is recorded as symlink-skipped (degrades the set)
        record.skipped_symlinks = ["."]
        return record
    if not source.exists():
        return record
    for f in _safe_walk_files(source):
        entry_rel = f.relative_to(source).as_posix()
        validate_rel_path(entry_rel)
        identity_before = _file_identity(f)
        size = f.stat().st_size
        digest = sha256_file(f)
        if _file_identity(f) != identity_before:
            raise VerificationError(f"source file drifted during read: {f}")
        if dest_base is not None:
            dest = dest_base / entry_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() or dest.is_symlink():
                raise ManifestExistsError(f"refusing to overwrite: {dest}")
            shutil.copyfile(f, dest)
            if _file_identity(f) != identity_before:
                raise VerificationError(f"source drifted during copy: {f}")
            if sha256_file(dest) != digest:
                raise VerificationError(f"copy hash mismatch for {f}")
        record.entries.append(
            {"rel_path": entry_rel, "size_bytes": size, "sha256": digest}
        )
        record.file_count += 1
        record.total_bytes += size
    record.skipped_symlinks = _walk_symlinks(source)
    if record.file_count > max_tree_files:
        raise BackupSetError(
            f"tree {rel} exceeded max_tree_files={max_tree_files} "
            f"during collection (found {record.file_count})"
        )
    record.scan_finished_at = _utc_now()
    return record


def build_backup_set(
    repo_root: Path | str,
    backup_root: Path | str,
    *,
    file_tree_specs: tuple[str, ...] = FILE_TREE_SPECS,
    second_copy_root: Path | str | None = None,
    copy_trees: bool = True,
    max_tree_files: int = 200_000,
) -> BackupSetResult:
    """Build one immutable backup set via a staging directory.

    Required trees must exist (fail-closed BEFORE any work); every
    successful return has passed strict verification of the published
    primary (and the second copy when configured).
    """
    repo_root = Path(repo_root).resolve()
    backup_root = Path(backup_root).resolve()
    second_copy_root = Path(second_copy_root).resolve() if second_copy_root else None
    _validate_roots(repo_root, backup_root, second_copy_root)
    data_root = repo_root / "data"

    # fail-closed required-asset precheck (R2 P1: absent authoritative
    # trees must never produce a publishable GREEN set)
    for rel in file_tree_specs:
        source = repo_root / rel
        _assert_lexical_nofollow(repo_root, tuple(rel.split("/")))
        if source.is_symlink() or not source.exists():
            raise BackupSetError(
                f"required tree missing or symlinked at build time: {rel}"
            )
        files = _safe_walk_files(source)
        if len(files) > max_tree_files:
            raise BackupSetError(
                f"tree {rel} exceeds max_tree_files={max_tree_files} "
                f"(found {len(files)}); refusing blind backup"
            )
    for rel in SQLITE_STORE_SPECS:
        source = data_root / rel
        _assert_lexical_nofollow(repo_root, ("data",) + tuple(rel.split("/")))
        if source.is_symlink() or not source.is_file():
            raise BackupSetError(f"sqlite store missing or symlinked: {rel}")

    stamp = _utc_now()
    backup_set_id = f"backup-set-{stamp}"
    staging = backup_root / f".staging-{stamp}"
    second_staging = (
        second_copy_root / f".staging-{stamp}" if second_copy_root else None
    )
    for d in (staging, second_staging):
        if d is not None and d.exists():
            raise ManifestExistsError(f"staging already exists: {d}")
    staging.mkdir(parents=True)

    published_second: Path | None = None
    try:
        (staging / "stores").mkdir()
        store_records: list[StoreBackupRecord] = []
        for rel in SQLITE_STORE_SPECS:
            record = _backup_sqlite_store(
                data_root / rel, staging / "stores" / Path(rel).name
            )
            record.name = rel
            record.source_rel = f"data/{rel}"
            store_records.append(record)

        tree_records: list[TreeBackupRecord] = []
        for rel in file_tree_specs:
            record = _collect_tree(
                repo_root / rel, rel,
                staging / "files" / rel if copy_trees else None,
                max_tree_files=max_tree_files,
            )
            tree_records.append(record)

        _verify_payload(staging, store_records, tree_records)
        # payload durable BEFORE manifest durable (R3 P1)
        _fsync_tree_durable(staging)

        if second_staging is not None:
            second_copy_root.mkdir(parents=True, exist_ok=True)  # type: ignore[union-attr]
            second_staging.mkdir(parents=True)
            shutil.copytree(staging, second_staging, dirs_exist_ok=True)
            _verify_payload(second_staging, store_records, tree_records)
            _fsync_tree_durable(second_staging)

        manifest: dict = {
            "schema_version": BACKUP_SET_SCHEMA_VERSION,
            "backup_set_id": backup_set_id,
            "created_at": stamp,
            "mode": "full" if copy_trees else "inventory_only",
            "stores": [r.__dict__ for r in store_records],
            "file_trees": [
                {
                    "name": t.name, "source_rel": t.source_rel,
                    "exists": t.exists, "file_count": t.file_count,
                    "total_bytes": t.total_bytes, "copied": t.copied,
                    "entries": t.entries,
                    "skipped_symlinks": t.skipped_symlinks,
                    "scan_started_at": t.scan_started_at,
                    "scan_finished_at": t.scan_finished_at,
                }
                for t in tree_records
            ],
            "second_copy": (
                {
                    "dir": str(second_copy_root / backup_set_id),
                    "manifest_sha256": None,  # filled below
                    "verified": True,
                }
                if second_staging is not None
                else None
            ),
            "skipped_symlinks": sorted(
                f"{t.name}/{s}" if s != "." else t.name
                for t in tree_records
                for s in t.skipped_symlinks
            ),
            "limitations": [
                "cross-store snapshot is NOT atomic; each store is "
                "individually transactionally consistent (SQLite backup "
                "API) with its own snapshot_at timestamp",
                "the aggregate manifest_digest provides integrity "
                "(tamper detection), NOT authenticity: an attacker with "
                "full write access to both copies can rewrite manifest "
                "and payload consistently; authenticity relies on the "
                "independent second copy location",
                "file-tree collection skips .DS_Store and __pycache__ "
                "entries without recording them in the manifest (unlike "
                "symlinks, which are always recorded)",
                "file-tree scans are fuzzy, non-atomic snapshots: files "
                "added/removed DURING a scan may be missed or partially "
                "collected; each tree records scan_started_at/"
                "scan_finished_at for auditing",
            ],
        }
        manifest["manifest_digest"] = compute_manifest_digest(manifest)
        if second_staging is not None:
            manifest["second_copy"]["manifest_sha256"] = manifest["manifest_digest"]

        _write_new_file(
            staging / BACKUP_SET_MANIFEST_NAME,
            canonical_json(manifest) + b"\n",
        )
        if second_staging is not None:
            _write_new_file(
                second_staging / BACKUP_SET_MANIFEST_NAME,
                canonical_json(manifest) + b"\n",
            )
            verify_backup_set(second_staging, check_second_copy=False)
            verify_backup_set(staging, _expected_second_dir=second_staging)

        # publish transaction: from the FIRST rename on, any failure
        # removes every published directory (R3 P1 — no orphan primary
        # when the secondary rename/fsync fails) and fsyncs both roots
        final_primary = backup_root / backup_set_id
        published: list[Path] = []
        try:
            # track BEFORE fsync (R4 P1): if the rename succeeded but the
            # root fsync fails, cleanup must already know the directory
            # is published — otherwise an orphan survives the error path
            os.rename(staging, final_primary)
            published.append(final_primary)
            _fsync_dir(backup_root)
            if second_staging is not None:
                final_second = second_copy_root / backup_set_id  # type: ignore[operator]
                os.rename(second_staging, final_second)
                published.append(final_second)
                published_second = final_second
                _fsync_dir(second_copy_root)  # type: ignore[arg-type]
            # ALWAYS strict-verify the published primary before returning
            report = verify_backup_set(final_primary)
        except BaseException:
            for p in published:
                shutil.rmtree(p, ignore_errors=True)
            _fsync_dir(backup_root)
            if second_copy_root is not None and second_copy_root.is_dir():
                _fsync_dir(second_copy_root)
            raise

        return BackupSetResult(
            backup_set_dir=final_primary,
            second_copy_dir=published_second,
            manifest=manifest,
            stores=store_records,
            trees=tree_records,
            verify_report=report,
        )
    except BaseException:
        for d in (staging, second_staging):
            if d is not None and d.exists() and ".staging-" in d.name:
                shutil.rmtree(d, ignore_errors=True)
        raise


# ---------------------------------------------------------------------------
# Verification (strict, fail-closed)
# ---------------------------------------------------------------------------


def _check_keys(obj: object, allowed: frozenset[str], label: str) -> dict:
    if not isinstance(obj, dict):
        raise VerificationError(f"{label}: not an object")
    keys = set(obj)
    unknown = keys - allowed
    if unknown:
        raise VerificationError(f"{label}: unknown keys {sorted(unknown)}")
    missing = allowed - keys
    if missing:
        raise VerificationError(f"{label}: missing keys {sorted(missing)}")
    return obj


def load_manifest(backup_set_dir: Path | str, *, strict: bool = True) -> dict:
    backup_set_dir = Path(backup_set_dir)
    manifest_path = backup_set_dir / BACKUP_SET_MANIFEST_NAME
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise VerificationError(f"missing or invalid manifest: {manifest_path}")
    try:
        data = json.loads(manifest_path.read_text())
    except json.JSONDecodeError as exc:
        raise VerificationError(f"corrupt manifest {manifest_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise VerificationError("manifest is not an object")
    if data.get("schema_version") not in BACKUP_SET_SCHEMA_VERSIONS:
        raise VerificationError(
            f"unsupported schema_version: {data.get('schema_version')!r}"
        )
    if strict:
        _check_keys(data, _MANIFEST_TOP_KEYS, "manifest")
        declared = data.get("manifest_digest")
        if not isinstance(declared, str) or not _SHA256_RE.match(declared):
            raise VerificationError("manifest_digest missing/invalid")
        if compute_manifest_digest(data) != declared:
            raise VerificationError("manifest_digest mismatch (tampered manifest)")
        validate_backup_set_id(data["backup_set_id"])
    return data


def _verify_payload(
    set_dir: Path,
    stores: list[StoreBackupRecord] | list[dict],
    trees: list[TreeBackupRecord] | list[dict],
) -> list[str]:
    """Content verification: hashes, quick_check AND recorded evidence."""
    problems: list[str] = []
    for store in stores:
        g = (
            (lambda k: store[k]) if isinstance(store, dict)
            else (lambda k: getattr(store, k))
        )
        rel = validate_rel_path(g("backup_rel"))
        path = set_dir / "stores" / rel
        if not path.is_file() or path.is_symlink():
            problems.append(f"missing store snapshot: {path}")
            continue
        if sha256_file(path) != g("sha256"):
            problems.append(f"store hash mismatch: {rel}")
        if path.stat().st_size != g("size_bytes"):
            problems.append(f"store size_bytes mismatch: {rel}")
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
        try:
            check = str(conn.execute("PRAGMA quick_check").fetchone()[0])
            schema_v = int(conn.execute("PRAGMA schema_version").fetchone()[0])
            user_v = int(conn.execute("PRAGMA user_version").fetchone()[0])
        finally:
            conn.close()
        if check != "ok":
            problems.append(f"store quick_check failed: {rel}: {check}")
        if (schema_v, user_v) != (g("sqlite_schema_version"), g("sqlite_user_version")):
            problems.append(
                f"store schema/user_version mismatch: {rel}: "
                f"recorded=({g('sqlite_schema_version')},"
                f"{g('sqlite_user_version')}) actual=({schema_v},{user_v})"
            )
    for tree in trees:
        g = (
            (lambda k: tree[k]) if isinstance(tree, dict)
            else (lambda k: getattr(tree, k))
        )
        if not g("copied"):
            continue
        base = set_dir / "files" / validate_rel_path(g("name"))
        for entry in g("entries"):
            rel = validate_rel_path(entry["rel_path"])
            path = base / rel
            if _path_has_symlink_component(path, set_dir):
                problems.append(f"symlink component in path: {path}")
                continue
            if not path.is_file():
                problems.append(f"missing file: {path}")
                continue
            if path.stat().st_size != entry["size_bytes"]:
                problems.append(f"file size mismatch: {rel}")
            if sha256_file(path) != entry["sha256"]:
                problems.append(f"file hash mismatch: {rel}")
    if problems:
        raise VerificationError(
            "backup set verification FAILED:\n- " + "\n- ".join(problems)
        )
    return problems


def _store_get(store: object, key: str):
    return store[key] if isinstance(store, dict) else getattr(store, key)


def verify_backup_set(
    backup_set_dir: Path | str,
    *,
    check_second_copy: bool = True,
    _expected_second_dir: Path | None = None,
) -> dict:
    """Strict fail-closed verification of a complete backup set."""
    backup_set_dir = Path(backup_set_dir).resolve()
    manifest = load_manifest(backup_set_dir)

    # --- top-level contract (R3 P2) -------------------------------------
    if manifest["mode"] not in ("full", "inventory_only"):
        raise VerificationError(f"invalid mode: {manifest['mode']!r}")
    _TS_RE = re.compile(r"^\d{8}T\d{12}Z$")
    if not _TS_RE.match(manifest["created_at"]):
        raise VerificationError("invalid created_at format")
    if manifest["backup_set_id"] != f"backup-set-{manifest['created_at']}":
        raise VerificationError("backup_set_id not bound to created_at")
    if not isinstance(manifest["skipped_symlinks"], list) or not all(
        isinstance(s, str) for s in manifest["skipped_symlinks"]
    ):
        raise VerificationError("skipped_symlinks must be a list of strings")

    # --- required store set: exact, unique, canonical mapping ---------
    stores = manifest["stores"]
    if not isinstance(stores, list) or not stores:
        raise VerificationError("manifest stores missing/empty")
    store_names = [s.get("name") for s in stores]
    if len(store_names) != len(set(store_names)):
        raise VerificationError("duplicate store entries")
    if set(store_names) != REQUIRED_STORE_NAMES:
        raise VerificationError(f"required store set mismatch: {sorted(store_names)}")
    backup_rels = [s.get("backup_rel") for s in stores]
    if len(backup_rels) != len(set(backup_rels)):
        raise VerificationError("duplicate store backup_rel (aliasing)")
    for store in stores:
        _check_keys(store, _STORE_KEYS, f"store {store.get('name')!r}")
        validate_rel_path(store["backup_rel"])
        # fixed name -> canonical snapshot file mapping
        if store["backup_rel"] != Path(store["name"]).name:
            raise VerificationError(
                f"store backup_rel not bound to canonical name: {store['name']}"
            )
        if not _SHA256_RE.match(str(store["sha256"])):
            raise VerificationError(f"invalid store sha256: {store['name']}")
        if store["quick_check"] != "ok":
            raise VerificationError(f"recorded quick_check not ok: {store['name']}")
        if store["source_rel"] != f"data/{store['name']}":
            raise VerificationError(
                f"store source_rel not canonically bound: {store['name']}"
            )
        if not _TS_RE.match(str(store["snapshot_at"])):
            raise VerificationError(f"invalid snapshot_at: {store['name']}")
        for num in ("size_bytes", "source_size_bytes"):
            if not _is_int(store[num]) or store[num] < 0:
                raise VerificationError(f"invalid {num}: {store['name']}")
        for ver in ("sqlite_schema_version", "sqlite_user_version"):
            if not _is_int(store[ver]) or store[ver] < 0:
                raise VerificationError(f"invalid {ver}: {store['name']}")

    # --- required tree set: exact, unique, present, copied -------------
    trees = manifest["file_trees"]
    if not isinstance(trees, list) or not trees:
        raise VerificationError("manifest file_trees missing/empty")
    tree_names = [t.get("name") for t in trees]
    if len(tree_names) != len(set(tree_names)):
        raise VerificationError("duplicate file_trees entries")
    # #249 R4 P1-1: version-aware EXACT required tree set — real
    # pre-labels v2 manifests stay verifiable under v2's frozen set;
    # v3 (current writer) mandates the labels tree.
    if set(tree_names) != required_tree_names_for(
        str(manifest["schema_version"])
    ):
        raise VerificationError(
            f"required tree set mismatch for schema "
            f"{manifest['schema_version']}: {sorted(tree_names)}"
        )
    declared_files: set[str] = set()
    per_tree_skipped: set[str] = set()
    for tree in trees:
        _check_keys(tree, _TREE_KEYS, f"tree {tree.get('name')!r}")
        validate_rel_path(tree["name"])
        if not isinstance(tree["exists"], bool) or not isinstance(tree["copied"], bool):
            raise VerificationError(f"tree flags not boolean: {tree['name']}")
        if tree["source_rel"] != tree["name"]:
            raise VerificationError(
                f"tree source_rel not canonically bound: {tree['name']}"
            )
        for ts_key in ("scan_started_at", "scan_finished_at"):
            if not _TS_RE.match(str(tree[ts_key])):
                raise VerificationError(f"invalid {ts_key}: {tree['name']}")
        if not tree["exists"]:
            # R2 P1: absent authoritative tree can never be GREEN
            raise VerificationError(
                f"required tree missing at build time: {tree['name']}"
            )
        if manifest["mode"] == "full" and not tree["copied"]:
            raise VerificationError(f"full mode requires copied=true: {tree['name']}")
        for num in ("file_count", "total_bytes"):
            if not _is_int(tree[num]) or tree[num] < 0:
                raise VerificationError(f"invalid {num}: {tree['name']}")
        entries = tree["entries"]
        if not isinstance(entries, list):
            raise VerificationError(f"tree {tree['name']}: entries not a list")
        if len(entries) != tree["file_count"]:
            raise VerificationError(f"tree {tree['name']}: file_count mismatch")
        total = 0
        for entry in entries:
            _check_keys(entry, _ENTRY_KEYS, f"tree {tree['name']} entry")
            rel = validate_rel_path(entry["rel_path"])
            key = f"{tree['name']}/{rel}"
            if key in declared_files:
                raise VerificationError(f"duplicate file entry: {key}")
            declared_files.add(key)
            if not _SHA256_RE.match(str(entry["sha256"])):
                raise VerificationError(f"invalid entry sha256: {key}")
            if not _is_int(entry["size_bytes"]) or entry["size_bytes"] < 0:
                raise VerificationError(f"invalid entry size: {key}")
            total += int(entry["size_bytes"])
        if total != tree["total_bytes"]:
            raise VerificationError(f"tree {tree['name']}: total_bytes mismatch")
        entry_paths = [e["rel_path"] for e in entries]
        if entry_paths != sorted(entry_paths):
            raise VerificationError(f"tree {tree['name']}: entries not sorted")
        per_tree_skipped.update(
            f"{tree['name']}/{s}" if s != "." else tree["name"]
            for s in tree["skipped_symlinks"]
        )
    # R2 P1: top-level skipped_symlinks must equal the per-tree union
    if set(manifest["skipped_symlinks"]) != per_tree_skipped:
        raise VerificationError(
            "top-level skipped_symlinks != union of per-tree lists"
        )

    # --- second-copy binding (with self-reference awareness) -----------
    second = manifest["second_copy"]
    if second is not None:
        second = _check_keys(second, _SECOND_COPY_KEYS, "second_copy")
        if not second["verified"]:
            raise VerificationError("second_copy not verified")
        if not _SHA256_RE.match(str(second["manifest_sha256"])):
            raise VerificationError("second_copy manifest_sha256 invalid")
        if second["manifest_sha256"] != manifest["manifest_digest"]:
            raise VerificationError("second_copy bound to a different manifest")
        declared_dir = Path(str(second["dir"]))
        self_referenced = declared_dir.resolve() == backup_set_dir
        if check_second_copy and not self_referenced:
            second_dir = (
                _expected_second_dir
                if _expected_second_dir is not None
                else declared_dir
            )
            if not second_dir.is_dir():
                raise VerificationError(f"second copy missing: {second_dir}")
            second_manifest = load_manifest(second_dir)
            if second_manifest["manifest_digest"] != manifest["manifest_digest"]:
                raise VerificationError(
                    "second copy manifest digest != primary manifest digest"
                )
            verify_backup_set(second_dir, check_second_copy=False)

    # --- symlink / stray detection ----------------------------------------
    symlinks = _walk_symlinks(backup_set_dir)
    if symlinks:
        raise VerificationError(f"symlinks present in backup set: {symlinks[:5]}")

    # --- payload content ----------------------------------------------------
    _verify_payload(
        backup_set_dir,
        [{k: store[k] for k in _STORE_KEYS} for store in stores],
        trees,
    )

    actual_files = {
        f.relative_to(backup_set_dir).as_posix()
        for f in _safe_walk_files(backup_set_dir)
    }
    allowed = {BACKUP_SET_MANIFEST_NAME}
    for store in stores:
        allowed.add(f"stores/{store['backup_rel']}")
    for tree in trees:
        if tree["copied"]:
            for entry in tree["entries"]:
                allowed.add(f"files/{tree['name']}/{entry['rel_path']}")
    stray = sorted(actual_files - allowed)
    if stray:
        raise VerificationError(
            f"undeclared files present: {stray[:5]}{'...' if len(stray) > 5 else ''}"
        )

    if manifest["mode"] != "full":
        return {
            "backup_set_id": manifest["backup_set_id"],
            "status": "inventory_only",
            "stores": len(stores),
            "files": 0,
        }
    status = "ok" if not manifest["skipped_symlinks"] else "degraded"
    return {
        "backup_set_id": manifest["backup_set_id"],
        "status": status,
        "stores": len(stores),
        "files": len(allowed) - 1,
    }


# ---------------------------------------------------------------------------
# Isolated restore rehearsal
# ---------------------------------------------------------------------------


def _assert_no_symlink_prefix(target: Path) -> None:
    current = Path("/")
    for part in target.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise RestorePathError(f"symlink component in target: {current}")


def restore_rehearsal(
    backup_set_dir: Path | str,
    target_dir: Path | str,
    *,
    repo_root: Path | str | None = None,
) -> dict:
    """Restore into an ISOLATED scratch dir and verify the restored copy."""
    backup_set_dir = Path(backup_set_dir).resolve()
    target_raw = Path(target_dir).absolute()
    _assert_no_symlink_prefix(target_raw)
    target = target_raw.resolve()
    if repo_root is not None:
        repo_root = Path(repo_root).resolve()
        if _is_within(target, repo_root):
            raise RestorePathError(
                f"restore target must be outside the repo root ({repo_root}); "
                f"got {target}"
            )
    if _overlaps(target, backup_set_dir):
        raise RestorePathError(
            f"restore target must not overlap the backup set: {target}"
        )
    if target.exists() and any(target.iterdir()):
        raise RestorePathError(f"restore target not empty: {target}")

    verify_backup_set(backup_set_dir)
    manifest = load_manifest(backup_set_dir)

    target.mkdir(parents=True, exist_ok=True)
    for store in manifest["stores"]:
        src = backup_set_dir / "stores" / store["backup_rel"]
        dst = target / "stores" / store["backup_rel"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    for tree in manifest["file_trees"]:
        if not tree["copied"]:
            continue
        for entry in tree["entries"]:
            src = backup_set_dir / "files" / tree["name"] / entry["rel_path"]
            dst = target / "files" / tree["name"] / entry["rel_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    shutil.copyfile(
        backup_set_dir / BACKUP_SET_MANIFEST_NAME,
        target / BACKUP_SET_MANIFEST_NAME,
    )
    report = verify_backup_set(target, check_second_copy=False)

    return {
        "backup_set_id": manifest["backup_set_id"],
        "target": str(target),
        "stores_restored": len(manifest["stores"]),
        "files_restored": report["files"] if report["status"] == "ok" else 0,
        "status": report["status"],
    }


# ---------------------------------------------------------------------------
# Retention / reference safety
# ---------------------------------------------------------------------------
#
# One cross-process lock (flock on a dedicated lock file) covers ALL
# registry mutations AND the whole prune snapshot/preflight/delete
# sequence (R2 P0): concurrent register_reference can never be lost
# to a prune that read a stale snapshot.


@contextmanager
def _retention_lock(backup_root: Path):
    backup_root.mkdir(parents=True, exist_ok=True)
    lock_path = backup_root / RETENTION_LOCK_NAME
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _read_registry_unlocked(backup_root: Path) -> dict:
    path = backup_root / RETENTION_REGISTRY_NAME
    if not path.exists():
        return {"references": [], "unprotected": []}
    if path.is_symlink():
        raise RetentionSafetyError(f"registry is a symlink: {path}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise RetentionSafetyError(f"corrupt registry: {exc}") from exc
    for key in ("references", "unprotected"):
        if not isinstance(data.get(key), list):
            raise RetentionSafetyError(f"registry missing list: {key}")
    return data


def _write_registry_atomic(backup_root: Path, registry: dict) -> None:
    """Atomic durable registry write: unique tmp + O_EXCL|O_NOFOLLOW +
    fsync + os.replace + dir fsync."""
    path = backup_root / RETENTION_REGISTRY_NAME
    tmp = backup_root / (
        f".{RETENTION_REGISTRY_NAME}.tmp-{os.getpid()}-{uuid.uuid4().hex}"
    )
    fd = os.open(
        tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644
    )
    try:
        os.write(fd, (json.dumps(registry, indent=2, sort_keys=True) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    _fsync_dir(backup_root)


def register_reference(backup_root: Path | str, backup_set_id: str) -> dict:
    """Register a reference; success guarantees the target EXISTS with a
    valid manifest bound to this id (no dangling references after a
    concurrent prune)."""
    validate_backup_set_id(backup_set_id)
    backup_root = Path(backup_root)
    with _retention_lock(backup_root):
        bs_dir = backup_root / backup_set_id
        manifest_path = bs_dir / BACKUP_SET_MANIFEST_NAME
        if (
            not bs_dir.is_dir()
            or bs_dir.is_symlink()
            or not manifest_path.is_file()
            or manifest_path.is_symlink()
        ):
            raise RetentionSafetyError(
                f"cannot register missing/invalid backup set: {backup_set_id}"
            )
        manifest = load_manifest(bs_dir)
        if manifest["backup_set_id"] != backup_set_id:
            raise RetentionSafetyError(
                f"manifest id mismatch for backup set: {backup_set_id}"
            )
        registry = _read_registry_unlocked(backup_root)
        if backup_set_id not in registry["references"]:
            registry["references"].append(backup_set_id)
            _write_registry_atomic(backup_root, registry)
        return registry


def unprotect_backup_set(backup_root: Path | str, backup_set_id: str) -> dict:
    """Operator action: mark a set deletable (recorded in the registry)."""
    validate_backup_set_id(backup_set_id)
    backup_root = Path(backup_root)
    with _retention_lock(backup_root):
        registry = _read_registry_unlocked(backup_root)
        if backup_set_id not in registry["unprotected"]:
            registry["unprotected"].append(backup_set_id)
            _write_registry_atomic(backup_root, registry)
        return registry


@dataclass
class _PruneCandidate:
    path: Path
    dev: int
    ino: int


def _enumerate_prune_candidates(
    backup_root: Path,
    referenced: set[str],
    unprotected: set[str],
    keep: set[str],
) -> list[_PruneCandidate]:
    """Enumerate deletable dirs, capturing identity at FIRST enumeration.

    Deletion targets come from directory enumeration only — manifest
    strings can never redirect the delete path. Backup-set-named
    symlinks or abnormal nodes abort the WHOLE prune (fail-closed).
    """
    candidates: list[_PruneCandidate] = []
    for child in sorted(backup_root.iterdir()):
        if not _BACKUP_SET_ID_RE.match(child.name):
            continue
        if child.is_symlink() or not child.is_dir():
            raise RetentionSafetyError(
                f"backup-set-named non-directory/symlink — refusing to "
                f"prune anything until resolved manually: {child}"
            )
        manifest_path = child / BACKUP_SET_MANIFEST_NAME
        if not manifest_path.is_file() or manifest_path.is_symlink():
            raise RetentionSafetyError(
                f"backup set without valid manifest (aborted run?) — "
                f"refusing to prune anything until resolved manually: {child}"
            )
        manifest = load_manifest(child)
        if manifest["backup_set_id"] != child.name:
            raise RetentionSafetyError(
                f"manifest backup_set_id {manifest['backup_set_id']!r} != "
                f"directory name {child.name!r} — refusing to prune"
            )
        canonical = child.resolve()
        if not _is_within(canonical, backup_root):
            raise RetentionSafetyError(
                f"candidate escapes backup root after resolve: {child}"
            )
        bsid = child.name
        if bsid in referenced or bsid in keep or bsid not in unprotected:
            continue
        # single stat sample: dev/ino must come from one instant
        _stat = canonical.stat()
        candidates.append(
            _PruneCandidate(path=canonical, dev=_stat.st_dev, ino=_stat.st_ino)
        )
    return candidates


def _quarantine_and_delete(backup_root: Path, candidate: _PruneCandidate) -> None:
    """Inode-anchored delete (R3 P0): atomically rename the candidate to a
    unique quarantine name inside backup_root, verify the MOVED node's
    identity equals the first-enumeration (dev, ino), and only then
    rmtree the quarantine path. A same-name replacement between check
    and delete can never be deleted: it would rename to quarantine with
    a different inode, which is detected and restored."""
    quarantine = backup_root / (
        f".quarantine-{candidate.path.name}-{uuid.uuid4().hex}"
    )
    os.rename(candidate.path, quarantine)
    stat = quarantine.stat()
    if (stat.st_dev, stat.st_ino) != (candidate.dev, candidate.ino):
        # moved node is NOT the verified one — restore it and abort
        os.rename(quarantine, candidate.path)
        _fsync_dir(backup_root)
        raise RetentionSafetyError(
            f"candidate identity mismatch after quarantine rename "
            f"(replacement survived, nothing deleted): {candidate.path}"
        )
    shutil.rmtree(quarantine)


def prune_backup_sets(
    backup_root: Path | str,
    *,
    keep_ids: tuple[str, ...] | None = None,
    dry_run: bool = True,
) -> dict:
    backup_root = Path(backup_root).resolve()
    keep = set(keep_ids or ())
    for bsid in keep:
        validate_backup_set_id(bsid)

    # the lock covers snapshot + enumeration + preflight + delete: a
    # concurrent register_reference either completes before our
    # snapshot (we see it) or waits until after our delete (its set
    # survives); a registered reference can never be lost in between
    with _retention_lock(backup_root):
        registry = _read_registry_unlocked(backup_root)
        referenced = set(registry["references"])
        unprotected = set(registry["unprotected"])
        candidates = _enumerate_prune_candidates(
            backup_root, referenced, unprotected, keep
        )
        if dry_run:
            return {
                "would_delete": [c.path.name for c in candidates],
                "deleted": [],
                "dry_run": True,
            }
        # fail-closed preflight: re-enumerate; every candidate must
        # still be a candidate AND keep its FIRST-enumeration identity
        recheck = _enumerate_prune_candidates(
            backup_root, referenced, unprotected, keep
        )
        if [c.path.name for c in recheck] != [c.path.name for c in candidates]:
            raise RetentionSafetyError("preflight drift detected; aborting prune")
        for candidate in candidates:
            # anchored identity re-verification immediately before delete:
            # a same-name replacement between enumeration and now aborts
            stat = candidate.path.stat()
            if (stat.st_dev, stat.st_ino) != (candidate.dev, candidate.ino):
                raise RetentionSafetyError(
                    f"candidate identity changed during prune: {candidate.path}"
                )
        deleted: list[str] = []
        for candidate in candidates:
            _quarantine_and_delete(backup_root, candidate)
            deleted.append(candidate.path.name)
        _fsync_dir(backup_root)
        return {"would_delete": [], "deleted": deleted, "dry_run": False}


# ---------------------------------------------------------------------------
# Scratch-dir convenience
# ---------------------------------------------------------------------------


def make_scratch_dir(base: Path | str | None = None) -> Path:
    base = Path(base) if base else Path(tempfile.gettempdir())
    d = tempfile.mkdtemp(prefix="prb-restore-rehearsal-", dir=str(base))
    return Path(d)
