"""Issue #236 PR-A §一/§三: read-only data-asset inventory.

Declares the authoritative data assets that long-term replay/backup
must cover and scans a data root *read-only* to report, per asset:

- existence, type, size, file count (for directories);
- the declared backup location and whether asset-matching backups
  were actually found (PR #237 review P2: a backup directory
  containing *any* file proves nothing — backups must match the
  asset's own naming format);
- the declared retention policy and its replay-safety;
- honest gaps (e.g. ``strategy-v2/ledgers.db`` has no independent
  backup path today; ``data/football/raw/`` is not covered by the
  football.db backup rotation).

Backup path resolution (PR #237 review P2): the ``trader.db``
backup CLI (``trader db-backup``) defaults to the *repo-root*
``backups/`` directory, not ``data/backups``. ``AssetSpec.backup_base``
records whether the backup path is resolved against the data root
or the repository root, so the scan never mis-resolves one into the
other.

The scanner is a pure function of a filesystem tree, so tests run it
against tmp fixtures (hermetic). It never writes anywhere.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True)
class AssetSpec:
    """Declarative description of one authoritative data asset."""

    name: str
    rel_path: str
    kind: str  # "sqlite" | "directory"
    backup_rel_path: str | None
    retention: str
    replay_safe_retention: bool
    notes: str
    #: Resolve ``backup_rel_path`` against the repo root instead of
    #: the data root (e.g. ``trader db-backup`` writes to
    #: repo-root ``backups/``).
    backup_base: Literal["data", "repo"] = "data"
    #: Glob that backup files of *this asset* must match — backup
    #: existence is only credited for matching files, never for
    #: arbitrary files in the directory (PR #237 review P2).
    backup_glob: str | None = None


#: Issue #236 §三 backup scope, as it stands today (PR-A baseline).
#: ``backup_rel_path=None`` means no independent backup path exists —
#: reported as a gap, never silently assumed safe.
DEFAULT_ASSET_SPECS: tuple[AssetSpec, ...] = (
    AssetSpec(
        name="trader.db",
        rel_path="trader.db",
        kind="sqlite",
        backup_rel_path="backups",
        backup_base="repo",  # `trader db-backup --dir backups` (cwd=repo root)
        backup_glob="trader-*.db",
        retention="local rolling, keep last 10",
        replay_safe_retention=False,
        notes="v1 execution authority + market snapshots + research runs; "
        "rolling window can drop replay evidence",
    ),
    AssetSpec(
        name="strategy-v2/ledgers.db",
        rel_path="strategy-v2/ledgers.db",
        kind="sqlite",
        backup_rel_path=None,
        retention="none observed",
        replay_safe_retention=False,
        notes="issue #236: no independent backup path found — GAP",
    ),
    AssetSpec(
        name="football/football.db",
        rel_path="football/football.db",
        kind="sqlite",
        backup_rel_path="football/backups",
        backup_base="data",
        backup_glob="football-*.db",
        retention="local rolling, 14 days",
        replay_safe_retention=False,
        notes="14-day rotation is short-term operational only; also holds "
        "football_feature_snapshots (PIT feature snapshots, Regime B "
        "evidence since 2026-09-12 — issue #126)",
    ),
    AssetSpec(
        name="football/raw/",
        rel_path="football/raw",
        kind="directory",
        backup_rel_path=None,
        retention="none (excluded from football.db backups)",
        replay_safe_retention=False,
        notes="immutable provider payloads; not covered by any backup — GAP",
    ),
    AssetSpec(
        name="replay-bundles/",
        rel_path="replay-bundles",
        kind="directory",
        backup_rel_path=None,
        retention="to be defined by PR-B (long-term replay archive)",
        replay_safe_retention=False,
        notes="ReplayBundleV1 store + content-addressed evidence blobs; "
        "decision-time capture arrives in PR-C",
    ),
    AssetSpec(
        name="runs/",
        rel_path="../runs",
        kind="directory",
        backup_rel_path=None,
        retention="none (git-ignored local files)",
        replay_safe_retention=False,
        notes="research outputs, envelopes, delegation receipts, "
        "frozen snapshots referenced by workflows/promotions",
    ),
    AssetSpec(
        name="eval-traces/",
        rel_path="eval-traces",
        kind="directory",
        backup_rel_path=None,
        retention="none observed",
        replay_safe_retention=False,
        notes="issue #236 §三.7 named asset; may not exist yet on this "
        "host — reported honestly as missing",
    ),
    AssetSpec(
        name="eval-reports/",
        rel_path="eval-reports",
        kind="directory",
        backup_rel_path=None,
        retention="none observed",
        replay_safe_retention=False,
        notes="eval runtime artifacts referenced by promotion evidence",
    ),
    AssetSpec(
        name="research-bench/",
        rel_path="research-bench",
        kind="directory",
        backup_rel_path=None,
        retention="none observed",
        replay_safe_retention=False,
        notes="research bench evidence",
    ),
    AssetSpec(
        name="evolution/",
        rel_path="evolution",
        kind="directory",
        backup_rel_path=None,
        retention="none observed",
        replay_safe_retention=False,
        notes="evolution/hindsight evidence referenced by reviews",
    ),
    AssetSpec(
        name="hindsight-gaps/",
        rel_path="hindsight-gaps",
        kind="directory",
        backup_rel_path=None,
        retention="none observed",
        replay_safe_retention=False,
        notes="recorded hindsight gaps",
    ),
)


@dataclass
class AssetReport:
    spec: AssetSpec
    exists: bool
    size_bytes: int
    file_count: int | None
    backup_files_found: int
    quick_check: str | None
    gaps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.spec.name,
            "rel_path": self.spec.rel_path,
            "kind": self.spec.kind,
            "exists": self.exists,
            "size_bytes": self.size_bytes,
            "file_count": self.file_count,
            "backup_rel_path": self.spec.backup_rel_path,
            "backup_base": self.spec.backup_base,
            "backup_glob": self.spec.backup_glob,
            "backup_files_found": self.backup_files_found,
            "retention": self.spec.retention,
            "replay_safe_retention": self.spec.replay_safe_retention,
            "quick_check": self.quick_check,
            "notes": self.spec.notes,
            "gaps": self.gaps,
        }


def _dir_stats(path: Path) -> tuple[int, int]:
    total, count = 0, 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                continue
            count += 1
    return total, count


def _sqlite_quick_check(path: Path) -> str | None:
    """Read-only integrity probe (issue #236 §3.1)."""
    uri = f"file:{path}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
            return str(row[0]) if row else "no-result"
        finally:
            conn.close()
    except sqlite3.Error as exc:  # pragma: no cover - degraded disk
        return f"error:{exc}"


def _count_backups(
    spec: AssetSpec, data_root: Path, repo_root: Path | None
) -> tuple[int, str | None]:
    """Count backup files that match *this* asset's format.

    Returns ``(matching_count, resolved_backup_dir_display)``. The
    display path is repo-relative when a repo root is known
    (PR #237 review P2: no absolute host paths in reports).
    """
    if spec.backup_rel_path is None:
        return 0, None
    base = repo_root if spec.backup_base == "repo" else data_root
    if base is None:
        base = data_root
    backup_dir = base / spec.backup_rel_path
    if not backup_dir.is_dir():
        return 0, _display(backup_dir, repo_root)
    pattern = spec.backup_glob or "*"
    count = sum(
        1
        for p in backup_dir.iterdir()
        if p.is_file() and p.match(pattern)
    )
    return count, _display(backup_dir, repo_root)


def _display(path: Path, repo_root: Path | None) -> str:
    if repo_root is not None:
        try:
            return str(path.resolve().relative_to(repo_root.resolve()))
        except ValueError:
            pass
    return str(path)


def scan_data_assets(
    data_root: str | Path,
    *,
    repo_root: str | Path | None = None,
    specs: tuple[AssetSpec, ...] = DEFAULT_ASSET_SPECS,
    quick_check: bool = True,
) -> dict[str, Any]:
    """Read-only inventory of *data_root* against *specs*.

    ``repo_root`` (optional) anchors repo-based backup paths and
    makes every reported path repo-relative instead of absolute.
    """
    data_root = Path(data_root)
    repo_root_p = Path(repo_root) if repo_root is not None else None
    reports: list[AssetReport] = []

    for spec in specs:
        path = (data_root / spec.rel_path).resolve()
        exists = path.exists()
        size = 0
        count: int | None = None
        check: str | None = None

        if exists and spec.kind == "sqlite" and path.is_file():
            size = path.stat().st_size
            count = 1
            if quick_check:
                check = _sqlite_quick_check(path)
        elif exists and path.is_dir():
            size, count = _dir_stats(path)
        elif exists:
            size = path.stat().st_size
            count = 1

        backup_files_found, backup_dir_display = _count_backups(
            spec, data_root, repo_root_p
        )

        gaps: list[str] = []
        if not exists:
            gaps.append("asset_missing")
        if spec.backup_rel_path is None:
            gaps.append("no_independent_backup_path")
        elif backup_files_found == 0 and exists:
            gaps.append("backup_path_empty_or_no_matching_files")
        if exists and not spec.replay_safe_retention:
            gaps.append("retention_not_replay_safe")
        if check is not None and check != "ok":
            gaps.append("sqlite_quick_check_not_ok")

        reports.append(
            AssetReport(
                spec=spec,
                exists=exists,
                size_bytes=size,
                file_count=count,
                backup_files_found=backup_files_found,
                quick_check=check,
                gaps=gaps,
            )
        )
        # attach display metadata without polluting the frozen spec
        reports[-1].__dict__.setdefault("_backup_dir_display", backup_dir_display)

    summary = {
        "total_assets": len(reports),
        "existing": sum(1 for r in reports if r.exists),
        "assets_with_gaps": sum(1 for r in reports if r.gaps),
        "replay_safe_retention": sum(
            1 for r in reports if r.spec.replay_safe_retention
        ),
    }
    return {
        "data_root": _display(data_root.resolve(), repo_root_p),
        "summary": summary,
        "assets": [
            {**r.to_dict(), "backup_dir": r.__dict__.get("_backup_dir_display")}
            for r in reports
        ],
    }


def dump_inventory_report(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
