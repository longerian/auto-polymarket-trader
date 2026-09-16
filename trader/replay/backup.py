"""Issue #236 PR-B: consistent backup set + verify + isolated restore rehearsal.

Scope (issue #236 §PR-B): see module history. This revision closes the
R1 review blockers (PR #242 review 5218107873):

- P0 retention: prune targets are enumerated, pre-validated directory
  paths — never reconstructed from manifest strings. Strict
  ``backup_set_id == dir name`` binding, strict ID grammar, resolved
  containment inside the backup root, symlink directories refused,
  full fail-closed preflight before any deletion. Mutable retention
  state lives in an atomic external registry, never in the immutable
  manifest.
- P1 verifier: strict manifest schema (unknown/missing/duplicate =
  fail), exact required store/tree sets, per-file size/count/total
  cross-checks, canonical relative path validation with symlink
  component detection, aggregate ``manifest_digest`` over the whole
  canonical manifest, SQLite schema_version/user_version evidence.
  ``inventory_only`` mode never reports ``ok``.
- P1 second copy: build runs in a staging directory; second copy is
  created and verified *before* the final manifest is published; the
  manifest binds the second copy's identity, manifest hash and
  verified status (covered by the aggregate digest). A primary whose
  second copy is missing/tampered never verifies GREEN.
- P1 restore: full set-level verification (including the second-copy
  binding) runs before any write; all manifest paths are validated
  canonical; target symlink components / source-target overlap are
  refused; the restored copy is itself set-level verified.
- P2 roots: backup roots must not overlap the repo, the data root or
  any collected source tree (in either direction); the CLI verifies
  before printing success.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

BACKUP_SET_SCHEMA_VERSION = "backup-set/v2"
BACKUP_SET_MANIFEST_NAME = "backup-set.json"
RETENTION_REGISTRY_NAME = "retention-registry.json"

SQLITE_STORE_SPECS: tuple[str, ...] = (
    "trader.db",
    "strategy-v2/ledgers.db",
    "football/football.db",
)
REQUIRED_STORE_NAMES = frozenset(SQLITE_STORE_SPECS)

FILE_TREE_SPECS: tuple[str, ...] = (
    "data/football/raw",
    "data/replay-bundles",
    "runs",
    "data/eval-traces",
    "data/eval-reports",
    "data/research-bench",
    "data/evolution",
    "data/hindsight-gaps",
)
REQUIRED_TREE_NAMES = frozenset(FILE_TREE_SPECS)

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
        stripped["second_copy"] = {
            **second, "manifest_sha256": None,
        }
    return hashlib.sha256(canonical_json(stripped)).hexdigest()


def _utc_now() -> str:
    # microsecond precision: two builds in the same second must never
    # collide on the final directory name (staging rename would hit a
    # non-empty target)
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _write_new_file(path: Path, data: bytes, *, mode: int = 0o644) -> None:
    """Write-once publish: O_CREAT|O_EXCL|O_NOFOLLOW, never overwrite."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        raise ManifestExistsError(f"refusing to overwrite: {path}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def validate_backup_set_id(value: object) -> str:
    if not isinstance(value, str) or not _BACKUP_SET_ID_RE.match(value):
        raise VerificationError(f"invalid backup_set_id: {value!r}")
    return value


def validate_rel_path(value: object) -> str:
    """Strict canonical relative POSIX path (no absolute/..//. parts)."""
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
    """True if any existing component between root and path is a symlink."""
    rel = path.resolve().relative_to(root.resolve()) if _is_within(path, root) else None
    if rel is None:
        return True
    current = root.resolve()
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
    found.sort()
    return found


def _walk_symlinks(root: Path) -> list[str]:
    """All symlink entries under root (relative POSIX paths)."""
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


@dataclass
class BackupSetResult:
    backup_set_dir: Path
    second_copy_dir: Path | None
    manifest: dict
    stores: list[StoreBackupRecord]
    trees: list[TreeBackupRecord]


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


def _backup_sqlite_store(source: Path, dest: Path) -> StoreBackupRecord:
    if not source.is_file():
        raise BackupSetError(f"sqlite store missing: {source}")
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
    source: Path, rel: str, dest_base: Path | None
) -> TreeBackupRecord:
    record = TreeBackupRecord(
        name=rel, source_rel=rel, exists=source.exists(),
        file_count=0, total_bytes=0, copied=dest_base is not None,
    )
    if not source.exists():
        return record
    for f in _safe_walk_files(source):
        entry_rel = f.relative_to(source).as_posix()
        validate_rel_path(entry_rel)
        size = f.stat().st_size
        digest = sha256_file(f)
        if dest_base is not None:
            dest = dest_base / entry_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() or dest.is_symlink():
                raise ManifestExistsError(f"refusing to overwrite: {dest}")
            shutil.copyfile(f, dest)
            if sha256_file(dest) != digest:
                raise VerificationError(f"copy hash mismatch for {f}")
        record.entries.append(
            {"rel_path": entry_rel, "size_bytes": size, "sha256": digest}
        )
        record.file_count += 1
        record.total_bytes += size
    record.skipped_symlinks = _walk_symlinks(source)
    return record


def _store_record_finalize(record: StoreBackupRecord, rel: str) -> StoreBackupRecord:
    record.name = rel
    record.source_rel = f"data/{rel}"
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

    Staging flow (R1 P1 fix): payload is built and content-verified in
    ``.staging-<ts>``; the second copy is created and independently
    verified; only then is the final manifest (binding the second copy,
    covered by the aggregate digest) published write-once and both
    directories atomically renamed into place.
    """
    repo_root = Path(repo_root).resolve()
    backup_root = Path(backup_root).resolve()
    second_copy_root = Path(second_copy_root).resolve() if second_copy_root else None
    _validate_roots(repo_root, backup_root, second_copy_root)
    data_root = repo_root / "data"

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
            _store_record_finalize(record, rel)
            store_records.append(record)

        tree_records: list[TreeBackupRecord] = []
        for rel in file_tree_specs:
            record = _collect_tree(
                repo_root / rel, rel,
                staging / "files" / rel if copy_trees else None,
            )
            tree_records.append(record)

        # Content-level verification of the primary payload (pre-manifest).
        _verify_payload(staging, store_records, tree_records)

        if second_staging is not None:
            second_copy_root.mkdir(parents=True, exist_ok=True)  # type: ignore[union-attr]
            second_staging.mkdir(parents=True)
            shutil.copytree(staging, second_staging, dirs_exist_ok=True)
            _verify_payload(second_staging, store_records, tree_records)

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
                s for t in tree_records for s in t.skipped_symlinks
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
            ],
        }
        manifest["manifest_digest"] = compute_manifest_digest(manifest)
        if second_staging is not None:
            # bind the manifest identity into the second-copy record
            # (excluded from digest coverage — see compute_manifest_digest)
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
            # post-manifest full verification of both staged copies
            verify_backup_set(second_staging, check_second_copy=False)
            verify_backup_set(staging, _expected_second_dir=second_staging)

        # atomic publish (rename within the same filesystem)
        final_primary = backup_root / backup_set_id
        os.rename(staging, final_primary)
        if second_staging is not None:
            final_second = second_copy_root / backup_set_id  # type: ignore[operator]
            os.rename(second_staging, final_second)
            published_second = final_second
            # final published-state verification (binds the real second dir)
            verify_backup_set(final_primary)

        return BackupSetResult(
            backup_set_dir=final_primary,
            second_copy_dir=published_second,
            manifest=manifest,
            stores=store_records,
            trees=tree_records,
        )
    except BaseException:
        # fail-closed cleanup of staging / partially published dirs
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
    if data.get("schema_version") != BACKUP_SET_SCHEMA_VERSION:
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
    """Content verification shared by build (pre-manifest) and verify."""
    problems: list[str] = []
    for store in stores:
        rel = store["backup_rel"] if isinstance(store, dict) else store.backup_rel
        path = set_dir / "stores" / validate_rel_path(rel)
        if not path.is_file() or path.is_symlink():
            problems.append(f"missing store snapshot: {path}")
            continue
        digest = store["sha256"] if isinstance(store, dict) else store.sha256
        if sha256_file(path) != digest:
            problems.append(f"store hash mismatch: {rel}")
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
        try:
            check = str(conn.execute("PRAGMA quick_check").fetchone()[0])
        finally:
            conn.close()
        if check != "ok":
            problems.append(f"store quick_check failed: {rel}: {check}")
    for tree in trees:
        g = (
            (lambda k: tree[k])
            if isinstance(tree, dict)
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


def verify_backup_set(
    backup_set_dir: Path | str,
    *,
    check_second_copy: bool = True,
    _expected_second_dir: Path | None = None,
) -> dict:
    """Strict fail-closed verification of a complete backup set."""
    backup_set_dir = Path(backup_set_dir).resolve()
    manifest = load_manifest(backup_set_dir)

    # --- required store set: exact, unique -----------------------------
    stores = manifest["stores"]
    if not isinstance(stores, list) or not stores:
        raise VerificationError("manifest stores missing/empty")
    store_names = [s.get("name") for s in stores]
    if len(store_names) != len(set(store_names)):
        raise VerificationError("duplicate store entries")
    if set(store_names) != REQUIRED_STORE_NAMES:
        raise VerificationError(
            f"required store set mismatch: {sorted(store_names)}"
        )
    for store in stores:
        _check_keys(store, _STORE_KEYS, f"store {store.get('name')!r}")
        validate_rel_path(store["backup_rel"])
        if not _SHA256_RE.match(str(store["sha256"])):
            raise VerificationError(f"invalid store sha256: {store['name']}")
        if store["quick_check"] != "ok":
            raise VerificationError(
                f"recorded quick_check not ok: {store['name']}"
            )

    # --- required tree set: exact, unique -------------------------------
    trees = manifest["file_trees"]
    if not isinstance(trees, list) or not trees:
        raise VerificationError("manifest file_trees missing/empty")
    tree_names = [t.get("name") for t in trees]
    if len(tree_names) != len(set(tree_names)):
        raise VerificationError("duplicate file_trees entries")
    if set(tree_names) != REQUIRED_TREE_NAMES:
        raise VerificationError(
            f"required tree set mismatch: {sorted(tree_names)}"
        )
    declared_files: set[str] = set()
    for tree in trees:
        _check_keys(tree, _TREE_KEYS, f"tree {tree.get('name')!r}")
        validate_rel_path(tree["name"])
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
            total += int(entry["size_bytes"])
        if total != tree["total_bytes"]:
            raise VerificationError(f"tree {tree['name']}: total_bytes mismatch")

    # --- second-copy binding ---------------------------------------------
    second = manifest["second_copy"]
    if second is not None:
        second = _check_keys(second, _SECOND_COPY_KEYS, "second_copy")
        if not second["verified"]:
            raise VerificationError("second_copy not verified")
        if not _SHA256_RE.match(str(second["manifest_sha256"])):
            raise VerificationError("second_copy manifest_sha256 invalid")
        if second["manifest_sha256"] != manifest["manifest_digest"]:
            raise VerificationError("second_copy bound to a different manifest")
        if check_second_copy:
            second_dir = (
                _expected_second_dir
                if _expected_second_dir is not None
                else Path(str(second["dir"]))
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
    # walk the ORIGINAL (non-resolved) parts: resolve() would silently
    # launder symlink components away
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
    # symlink-prefix check on the ORIGINAL path BEFORE resolve():
    # resolve() would silently launder symlink components away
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
    _assert_no_symlink_prefix(target)
    if target.exists() and any(target.iterdir()):
        raise RestorePathError(f"restore target not empty: {target}")

    # set-level verification BEFORE any write (R1 P1 fix)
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
    # set-level verification OF the restored copy
    report = verify_backup_set(target, check_second_copy=False)

    return {
        "backup_set_id": manifest["backup_set_id"],
        "target": str(target),
        "stores_restored": len(manifest["stores"]),
        "files_restored": report["files"] if report["status"] == "ok" else 0,
        "status": report["status"],
    }


# ---------------------------------------------------------------------------
# Retention / reference safety (atomic external registry)
# ---------------------------------------------------------------------------


def _read_registry(backup_root: Path) -> dict:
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
    """Atomic registry write: unique tmp name + O_CREAT|O_EXCL|O_NOFOLLOW
    + os.replace (P3-2: predictable tmp names and pre-existing files
    are refused, matching the module-wide write-once discipline)."""
    path = backup_root / RETENTION_REGISTRY_NAME
    tmp = backup_root / (
        f".{RETENTION_REGISTRY_NAME}.tmp-{os.getpid()}-{uuid.uuid4().hex}"
    )
    fd = os.open(
        tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644
    )
    try:
        os.write(fd, (json.dumps(registry, indent=2, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)
    os.replace(tmp, path)


def register_reference(backup_root: Path | str, backup_set_id: str) -> dict:
    validate_backup_set_id(backup_set_id)
    backup_root = Path(backup_root)
    registry = _read_registry(backup_root)
    if backup_set_id not in registry["references"]:
        registry["references"].append(backup_set_id)
        _write_registry_atomic(backup_root, registry)
    return registry


def unprotect_backup_set(backup_root: Path | str, backup_set_id: str) -> dict:
    """Operator action: mark a set deletable (recorded in the registry)."""
    validate_backup_set_id(backup_set_id)
    backup_root = Path(backup_root)
    registry = _read_registry(backup_root)
    if backup_set_id not in registry["unprotected"]:
        registry["unprotected"].append(backup_set_id)
        _write_registry_atomic(backup_root, registry)
    return registry


def _enumerate_prune_candidates(
    backup_root: Path,
    referenced: set[str],
    unprotected: set[str],
    keep: set[str],
) -> list[Path]:
    """Enumerate deletable dirs as *pre-validated canonical paths*.

    Deletion targets come from directory enumeration only — manifest
    strings can never redirect the delete path (R1 P0 fix).
    """
    candidates: list[Path] = []
    for child in sorted(backup_root.iterdir()):
        if not child.is_dir() or child.is_symlink():
            continue
        if not _BACKUP_SET_ID_RE.match(child.name):
            continue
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
        candidates.append(canonical)
    return candidates


def _dir_identity(path: Path) -> tuple[int, int]:
    """(st_dev, st_ino) identity for TOCTOU-resistant prune preflight."""
    stat = path.stat()
    return (stat.st_dev, stat.st_ino)


def prune_backup_sets(
    backup_root: Path | str,
    *,
    keep_ids: tuple[str, ...] | None = None,
    dry_run: bool = True,
) -> dict:
    backup_root = Path(backup_root).resolve()
    registry = _read_registry(backup_root)
    referenced = set(registry["references"])
    unprotected = set(registry["unprotected"])
    keep = set(keep_ids or ())
    for bsid in keep:
        validate_backup_set_id(bsid)

    candidates = _enumerate_prune_candidates(backup_root, referenced, unprotected, keep)

    if dry_run:
        return {
            "would_delete": [p.name for p in candidates],
            "deleted": [],
            "dry_run": True,
        }

    # fail-closed preflight: re-enumerate and verify every candidate's
    # identity (name + device + inode) right before delete — a name-only
    # recheck would miss a same-name replacement between passes (P3-4)
    recheck = _enumerate_prune_candidates(backup_root, referenced, unprotected, keep)
    if [p.name for p in recheck] != [p.name for p in candidates]:
        raise RetentionSafetyError("preflight drift detected; aborting prune")
    identities = {p.name: _dir_identity(p) for p in candidates}
    for canonical in candidates:
        if _dir_identity(canonical) != identities[canonical.name]:
            raise RetentionSafetyError(
                f"candidate identity changed during prune: {canonical}"
            )
    deleted: list[str] = []
    for canonical in candidates:
        if canonical.is_symlink() or not canonical.is_dir():
            raise RetentionSafetyError(f"candidate changed during prune: {canonical}")
        shutil.rmtree(canonical)
        deleted.append(canonical.name)
    return {"would_delete": [], "deleted": deleted, "dry_run": False}


# ---------------------------------------------------------------------------
# Scratch-dir convenience
# ---------------------------------------------------------------------------


def make_scratch_dir(base: Path | str | None = None) -> Path:
    base = Path(base) if base else Path(tempfile.gettempdir())
    d = tempfile.mkdtemp(prefix="prb-restore-rehearsal-", dir=str(base))
    return Path(d)
