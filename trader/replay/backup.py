"""Issue #236 PR-B: consistent backup set + verify + isolated restore rehearsal.

Scope (issue #236 §PR-B, lines 288-294):

- trader.db / strategy-v2/ledgers.db / football.db consistent SQLite
  backups with ``PRAGMA quick_check`` + sha256 recorded in a
  write-once ``backup-set.json`` manifest;
- file-level manifest for football raw payloads, replay bundles and
  run/eval artifact trees;
- configurable second-copy filesystem target;
- retention / reference safety (fail-closed: never delete a backup
  set that is referenced or protected);
- verification (hash recompute + quick_check) and an *isolated*
  restore rehearsal that writes only to a scratch directory.

Honesty rules (mirroring PR-A):

- per-store snapshots are transactionally consistent (SQLite backup
  API); cross-store consistency is NOT atomic and the manifest says
  so explicitly (``limitations``) instead of pretending otherwise;
- missing asset trees are recorded as absent in the manifest — never
  silently skipped;
- verify/restore fail closed: any hash mismatch, quick_check failure
  or path-policy violation raises (CLI exits non-zero).

Production safety:

- source SQLite stores are opened read-only (URI ``mode=ro``);
- restore rehearsal refuses targets inside the live repo data root
  or equal to any source path;
- the manifest is published write-once (``O_CREAT|O_EXCL|O_NOFOLLOW``)
  and can never be overwritten in place.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

BACKUP_SET_SCHEMA_VERSION = "backup-set/v1"
BACKUP_SET_MANIFEST_NAME = "backup-set.json"
RETENTION_REGISTRY_NAME = "retention-registry.json"

#: SQLite stores (relative to the repo *data* root) that MUST be in
#: every backup set (issue #236 §三 / PR-A ``DEFAULT_ASSET_SPECS``).
SQLITE_STORE_SPECS: tuple[str, ...] = (
    "trader.db",
    "strategy-v2/ledgers.db",
    "football/football.db",
)

#: File trees included in the file-level manifest. Paths relative to
#: the repo root. Trees that do not exist are recorded as absent —
#: honest reporting, never a silent skip.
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

#: Suffixes never followed or included from file trees (defense in
#: depth against symlinked escapes when walking trees).
_SKIP_NAMES = {".DS_Store", "__pycache__"}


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
# Low-level helpers (no symlink following, write-once publish)
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    """Streaming sha256 of a regular file (rejects symlinks)."""
    if path.is_symlink():
        raise BackupSetError(f"refusing to hash symlink: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _write_new_file(path: Path, data: bytes, *, mode: int = 0o644) -> None:
    """Write-once file publish: O_CREAT|O_EXCL|O_NOFOLLOW, no overwrite."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise ManifestExistsError(f"refusing to overwrite: {path}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _safe_walk(root: Path) -> list[Path]:
    """Walk a tree collecting regular files, never following symlinks."""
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
                # Record but never traverse: hash the link target path
                # string is meaningless — record nothing, note in manifest
                # is handled by the tree recorder.
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                found.append(Path(entry.path))
    found.sort()
    return found


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Backup set construction
# ---------------------------------------------------------------------------


@dataclass
class StoreBackupRecord:
    name: str
    source_rel: str  # relative to repo root
    backup_rel: str  # relative to backup-set dir
    size_bytes: int
    sha256: str
    quick_check: str
    snapshot_at: str
    source_size_bytes: int


@dataclass
class TreeBackupRecord:
    name: str
    source_rel: str
    exists: bool
    file_count: int
    total_bytes: int
    copied: bool
    entries: list[dict[str, object]] = field(default_factory=list)


@dataclass
class BackupSetResult:
    backup_set_dir: Path
    manifest: dict
    stores: list[StoreBackupRecord]
    trees: list[TreeBackupRecord]


def _backup_sqlite_store(source: Path, dest: Path) -> StoreBackupRecord:
    """Snapshot a SQLite DB via the online backup API (source read-only)."""
    if not source.is_file():
        raise BackupSetError(f"sqlite store missing: {source}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise ManifestExistsError(f"refusing to overwrite: {dest}")
    src_uri = f"file:{source.resolve()}?mode=ro"
    src_conn = sqlite3.connect(src_uri, uri=True)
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
        row = check_conn.execute("PRAGMA quick_check").fetchone()
        quick_check = str(row[0]) if row else "no-result"
    finally:
        check_conn.close()
    if quick_check != "ok":
        raise VerificationError(
            f"quick_check failed for {dest}: {quick_check}"
        )
    snapshot_at = _utc_now()
    return StoreBackupRecord(
        name=source.name if source.parent.name != "football" else "football.db",
        source_rel=str(source),
        backup_rel=str(dest.name),
        size_bytes=dest.stat().st_size,
        sha256=sha256_file(dest),
        quick_check=quick_check,
        snapshot_at=snapshot_at,
        source_size_bytes=source.stat().st_size,
    )


def build_backup_set(
    repo_root: Path | str,
    backup_root: Path | str,
    *,
    file_tree_specs: tuple[str, ...] = FILE_TREE_SPECS,
    second_copy_root: Path | str | None = None,
    copy_trees: bool = True,
    max_tree_files: int = 200_000,
) -> BackupSetResult:
    """Build one immutable backup set under ``backup_root``.

    Layout::

        <backup_root>/backup-set-<UTCts>/
            backup-set.json          (write-once manifest)
            stores/                  (SQLite snapshots)
            files/<tree-spec>/...    (file trees, when copy_trees)

    The manifest is written last; a backup-set dir without a manifest
    is an aborted run and must be pruned manually (fail-closed, never
    silently repaired).
    """
    repo_root = Path(repo_root).resolve()
    backup_root = Path(backup_root).resolve()
    data_root = repo_root / "data"
    if _is_within(backup_root, data_root):
        raise BackupSetError(
            "backup_root must live outside the live data root "
            f"({data_root}); got {backup_root}"
        )

    backup_set_id = f"backup-set-{_utc_now()}"
    bs_dir = backup_root / backup_set_id
    if bs_dir.exists():
        raise ManifestExistsError(f"backup set already exists: {bs_dir}")
    bs_dir.mkdir(parents=True)
    (bs_dir / "stores").mkdir()

    store_records: list[StoreBackupRecord] = []
    for rel in SQLITE_STORE_SPECS:
        source = data_root / rel
        record = _backup_sqlite_store(source, bs_dir / "stores" / Path(rel).name)
        record.source_rel = f"data/{rel}"
        record.name = rel
        store_records.append(record)

    tree_records: list[TreeBackupRecord] = []
    for rel in file_tree_specs:
        source = repo_root / rel
        record = TreeBackupRecord(
            name=rel, source_rel=rel, exists=source.exists(),
            file_count=0, total_bytes=0, copied=False,
        )
        if source.exists():
            files = _safe_walk(source)
            if len(files) > max_tree_files:
                raise BackupSetError(
                    f"tree {rel} exceeds max_tree_files={max_tree_files} "
                    f"(found {len(files)}); refusing blind backup"
                )
            dest_base = bs_dir / "files" / rel
            for f in files:
                entry_rel = f.relative_to(source).as_posix()
                size = f.stat().st_size
                digest = sha256_file(f)
                if copy_trees:
                    dest = dest_base / entry_rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists():
                        raise ManifestExistsError(f"refusing to overwrite: {dest}")
                    shutil.copyfile(f, dest)
                    got = sha256_file(dest)
                    if got != digest:
                        raise VerificationError(
                            f"copy hash mismatch for {f}: {got} != {digest}"
                        )
                record.entries.append({
                    "rel_path": entry_rel,
                    "size_bytes": size,
                    "sha256": digest,
                })
                record.file_count += 1
                record.total_bytes += size
            record.copied = copy_trees
        tree_records.append(record)

    manifest = {
        "schema_version": BACKUP_SET_SCHEMA_VERSION,
        "backup_set_id": backup_set_id,
        "created_at": _utc_now(),
        "repo_root_display": ".",
        "stores": [
            r.__dict__ | {"source_rel": r.source_rel, "name": r.name}
            for r in store_records
        ],
        "file_trees": [
            {
                "name": t.name,
                "source_rel": t.source_rel,
                "exists": t.exists,
                "file_count": t.file_count,
                "total_bytes": t.total_bytes,
                "copied": t.copied,
                "entries": t.entries,
            }
            for t in tree_records
        ],
        "second_copy": None,
        "limitations": [
            "cross-store snapshot is NOT atomic; each store is "
            "individually transactionally consistent (SQLite backup API) "
            "with its own snapshot_at timestamp",
            "symlink entries inside file trees are skipped and not "
            "recorded in the manifest",
        ],
        "retention": {"policy": "manual", "protected": True},
    }
    manifest_path = bs_dir / BACKUP_SET_MANIFEST_NAME
    _write_new_file(manifest_path, canonical_json(manifest) + b"\n")

    if second_copy_root is not None:
        second_copy_root = Path(second_copy_root).resolve()
        if _is_within(second_copy_root, data_root):
            raise BackupSetError(
                "second_copy_root must live outside the live data root"
            )
        second_copy_root.mkdir(parents=True, exist_ok=True)
        dest = second_copy_root / backup_set_id
        if dest.exists():
            raise ManifestExistsError(f"second copy already exists: {dest}")
        shutil.copytree(bs_dir, dest)
        manifest["second_copy"] = str(dest)
        # verify the second copy independently before declaring success
        verify_backup_set(dest)

    return BackupSetResult(
        backup_set_dir=bs_dir,
        manifest=manifest,
        stores=store_records,
        trees=tree_records,
    )


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def load_manifest(backup_set_dir: Path | str) -> dict:
    backup_set_dir = Path(backup_set_dir)
    manifest_path = backup_set_dir / BACKUP_SET_MANIFEST_NAME
    if not manifest_path.is_file():
        raise VerificationError(f"missing manifest: {manifest_path}")
    try:
        data = json.loads(manifest_path.read_text())
    except json.JSONDecodeError as exc:
        raise VerificationError(f"corrupt manifest {manifest_path}: {exc}") from exc
    if data.get("schema_version") != BACKUP_SET_SCHEMA_VERSION:
        raise VerificationError(
            f"unsupported schema_version: {data.get('schema_version')!r}"
        )
    return data


def verify_backup_set(backup_set_dir: Path | str) -> dict:
    """Fail-closed verification: hashes + quick_check + manifest coverage."""
    backup_set_dir = Path(backup_set_dir).resolve()
    manifest = load_manifest(backup_set_dir)
    problems: list[str] = []

    declared_files: set[str] = set()
    for store in manifest.get("stores", []):
        rel = store["backup_rel"]
        path = backup_set_dir / "stores" / rel
        declared_files.add(f"stores/{rel}")
        if not path.is_file():
            problems.append(f"missing store snapshot: {path}")
            continue
        got = sha256_file(path)
        if got != store["sha256"]:
            problems.append(f"store hash mismatch {rel}: {got} != {store['sha256']}")
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
            check = str(row[0]) if row else "no-result"
        finally:
            conn.close()
        if check != "ok":
            problems.append(f"store quick_check failed {rel}: {check}")

    if manifest.get("file_trees"):
        for tree in manifest["file_trees"]:
            if not tree.get("copied"):
                continue
            for entry in tree.get("entries", []):
                rel = f"files/{tree['name']}/{entry['rel_path']}"
                declared_files.add(rel)
                path = backup_set_dir / rel
                if not path.is_file():
                    problems.append(f"missing file: {path}")
                    continue
                got = sha256_file(path)
                if got != entry["sha256"]:
                    problems.append(
                        f"file hash mismatch {rel}: {got} != {entry['sha256']}"
                    )

    # Undeclared payload files are also a verification failure (tamper
    # or partial repair) — only the manifest itself may be undeclared.
    actual_files: set[str] = set()
    for f in _safe_walk(backup_set_dir):
        actual_files.add(f.relative_to(backup_set_dir).as_posix())
    allowed = declared_files | {BACKUP_SET_MANIFEST_NAME}
    stray = sorted(actual_files - allowed)
    if stray:
        problems.append(
            f"undeclared files present: "
            f"{stray[:5]}{'...' if len(stray) > 5 else ''}"
        )

    if problems:
        raise VerificationError(
            "backup set verification FAILED:\n- " + "\n- ".join(problems)
        )
    return {
        "backup_set_id": manifest["backup_set_id"],
        "stores": len(manifest.get("stores", [])),
        "files": len(declared_files),
        "status": "ok",
    }


# ---------------------------------------------------------------------------
# Isolated restore rehearsal
# ---------------------------------------------------------------------------


def restore_rehearsal(
    backup_set_dir: Path | str,
    target_dir: Path | str,
    *,
    repo_root: Path | str | None = None,
) -> dict:
    """Restore into an ISOLATED scratch dir and verify there.

    Path policy (fail-closed):
    - target must not be inside the repo root (when given);
    - target must not be an existing non-empty directory;
    - verification runs on the restored copy before success.
    """
    backup_set_dir = Path(backup_set_dir).resolve()
    target = Path(target_dir).resolve()
    if repo_root is not None:
        repo_root = Path(repo_root).resolve()
        if _is_within(target, repo_root):
            raise RestorePathError(
                f"restore target must be outside the repo root "
                f"({repo_root}); got {target}"
            )
    if target.exists() and any(target.iterdir()):
        raise RestorePathError(f"restore target not empty: {target}")

    manifest = load_manifest(backup_set_dir)
    target.mkdir(parents=True, exist_ok=True)

    for store in manifest.get("stores", []):
        src = backup_set_dir / "stores" / store["backup_rel"]
        dst = target / "stores" / store["backup_rel"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if sha256_file(dst) != store["sha256"]:
            raise VerificationError(f"restored store hash mismatch: {dst}")
        conn = sqlite3.connect(f"file:{dst.resolve()}?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
            check = str(row[0]) if row else "no-result"
        finally:
            conn.close()
        if check != "ok":
            raise VerificationError(f"restored store quick_check failed: {dst}")

    restored_files = 0
    for tree in manifest.get("file_trees", []):
        if not tree.get("copied"):
            continue
        for entry in tree.get("entries", []):
            src = backup_set_dir / "files" / tree["name"] / entry["rel_path"]
            dst = target / "files" / tree["name"] / entry["rel_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            if sha256_file(dst) != entry["sha256"]:
                raise VerificationError(f"restored file hash mismatch: {dst}")
            restored_files += 1

    return {
        "backup_set_id": manifest["backup_set_id"],
        "target": str(target),
        "stores_restored": len(manifest.get("stores", [])),
        "files_restored": restored_files,
        "status": "ok",
    }


# ---------------------------------------------------------------------------
# Retention / reference safety
# ---------------------------------------------------------------------------


def _registry_path(backup_root: Path) -> Path:
    return backup_root / RETENTION_REGISTRY_NAME


def register_reference(backup_root: Path | str, backup_set_id: str) -> dict:
    """Record that a backup set is referenced (protects from pruning)."""
    backup_root = Path(backup_root)
    path = _registry_path(backup_root)
    registry: dict = {"references": []}
    if path.exists():
        registry = json.loads(path.read_text())
    if backup_set_id not in registry["references"]:
        registry["references"].append(backup_set_id)
        path.write_text(json.dumps(registry, indent=2, sort_keys=True) + "\n")
    return registry


def prune_backup_sets(
    backup_root: Path | str,
    *,
    keep_ids: tuple[str, ...] | None = None,
    dry_run: bool = True,
) -> dict:
    """Delete unreferenced, unprotected backup sets. Fail-closed.

    A backup set is deletable only when ALL of:
    - its manifest loads and parses (corrupt sets are never deleted);
    - manifest retention.protected is false;
    - its id is not in the retention registry references;
    - its id is not in ``keep_ids`` (e.g. the running system's latest).

    Anything ambiguous raises RetentionSafetyError and deletes nothing.
    """
    backup_root = Path(backup_root)
    registry_path = _registry_path(backup_root)
    referenced: set[str] = set()
    if registry_path.exists():
        referenced = set(json.loads(registry_path.read_text()).get("references", []))
    keep = set(keep_ids or ())

    candidates: list[str] = []
    for child in sorted(backup_root.iterdir()):
        if not child.is_dir() or not child.name.startswith("backup-set-"):
            continue
        manifest_path = child / BACKUP_SET_MANIFEST_NAME
        if not manifest_path.is_file():
            raise RetentionSafetyError(
                f"backup set without manifest (aborted run?) — refusing to "
                f"prune anything until resolved manually: {child}"
            )
        try:
            manifest = load_manifest(child)
        except VerificationError as exc:
            raise RetentionSafetyError(
                f"unreadable manifest — refusing to prune: {child} ({exc})"
            ) from exc
        bsid = manifest["backup_set_id"]
        if manifest.get("retention", {}).get("protected"):
            continue
        if bsid in referenced or bsid in keep:
            continue
        candidates.append(bsid)

    if dry_run:
        return {"would_delete": candidates, "deleted": [], "dry_run": True}

    deleted: list[str] = []
    for bsid in candidates:
        shutil.rmtree(backup_root / bsid)
        deleted.append(bsid)
    return {"would_delete": [], "deleted": deleted, "dry_run": False}


# ---------------------------------------------------------------------------
# Scratch-dir convenience used by tests and the CLI rehearsal default
# ---------------------------------------------------------------------------


def make_scratch_dir(base: Path | str | None = None) -> Path:
    base = Path(base) if base else Path(tempfile.gettempdir())
    d = tempfile.mkdtemp(prefix="prb-restore-rehearsal-", dir=str(base))
    return Path(d)
