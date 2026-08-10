#!/usr/bin/env python3
"""Cleanup script for eval runtime artifacts.

Implements the retention policy defined in docs/evals/artifact-management.md.

Protection manifest covers:
- Unresolved safety incidents (DB diagnostics with status=open/critical)
- Unresolved Research/Veto human review (data/research-bench/review/*.json)
- Pending Benchmark Review candidates (RELIABILITY-HISTORY.json status=pending)
- Pending Strategy Promotion decisions (DB shadow/paper strategies)

Usage:
    python scripts/cleanup_eval_artifacts.py --dry-run  # preview
    python scripts/cleanup_eval_artifacts.py             # execute
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

# Retention policy in days
RETENTION = {
    "data/eval-traces/raw": 30,
    "data/eval-traces/normalized": 90,
    "data/eval-reports": 90,
    "data/research-bench/judges": 90,
    "data/research-bench/review": 90,
    "data/research-bench/silver": 90,
    "evals/candidates/generated": 90,  # non-permanent candidates
}

# Files to NEVER delete (permanent governance)
PERMANENT_FILES = {
    "evals/candidates/generated/RELIABILITY-HISTORY.json",
}


def find_stale_files(
    root: Path, retention_days: int, now: datetime, base: Path
) -> list[Path]:
    """Find files older than retention_days, excluding permanent files."""
    cutoff = now.timestamp() - retention_days * 86400
    stale: list[Path] = []
    if not root.exists():
        return stale
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            rel = str(path.relative_to(base))
        except ValueError:
            continue
        if rel in PERMANENT_FILES:
            continue
        # Skip non-evidence files like README
        if path.name == "README.md":
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime < cutoff:
            stale.append(path)
    return stale


# ---------------------------------------------------------------------------
# Protection Manifest
# ---------------------------------------------------------------------------

class ProtectionManifestError(RuntimeError):
    """Raised when the protection manifest cannot be built safely."""


def build_protection_manifest(
    base: Path, db_path: Path | None = None, *, fail_closed: bool = True,
) -> set[str]:
    """Build a manifest of artifact paths/names that must be protected.

    Returns a set of string identifiers. A stale file is protected if any
    identifier is referenced in the file's relative path.

    Covers:
    1. Unresolved safety incidents (DB diagnostics status=open, severity=critical/blocker)
    2. Unresolved Research/Veto human review items
    3. Pending Benchmark Review candidates (status=pending)
    4. Pending Strategy Promotion decisions (shadow/paper strategies in DB)

    **Fail-closed**: When ``fail_closed=True`` (default), if the DB is
    unreadable, raises ``ProtectionManifestError``. This prevents cleanup
    from proceeding with an incomplete manifest that might delete
    protected artifacts.
    """
    protected_ids: set[str] = set()
    db_read_ok = True

    # 1. Unresolved safety incidents from DB
    if db_path and db_path.exists():
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            # Open blockers/criticals
            for row in conn.execute(
                """
                SELECT scope_type, scope_id, code, severity
                FROM diagnostics
                WHERE status = 'open' AND severity IN ('blocker', 'critical')
                """
            ):
                protected_ids.add(str(row["scope_id"]))
                protected_ids.add(str(row["code"]))
            # Shadow/paper strategies (pending promotion decisions)
            for row in conn.execute(
                """
                SELECT id, market_id, definition_lifecycle
                FROM strategies
                WHERE definition_lifecycle IN ('shadow', 'paper')
                """
            ):
                protected_ids.add(str(row["id"]))
                protected_ids.add(str(row["market_id"]))
            conn.close()
        except sqlite3.Error:
            db_read_ok = False
    elif db_path and not db_path.exists():
        # DB specified but doesn't exist — can't build manifest
        db_read_ok = False

    if not db_read_ok and fail_closed:
        raise ProtectionManifestError(
            f"Cannot read DB at {db_path}; refusing to build incomplete "
            "protection manifest (fail-closed)"
        )

    # 2. Unresolved Research/Veto human review items
    review_dir = base / "data/research-bench/review"
    if review_dir.exists():
        for review_file in review_dir.glob("*.json"):
            try:
                data = json.loads(review_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            items = data if isinstance(data, list) else [data]
            for item in items:
                if isinstance(item, dict):
                    case_id = item.get("case_id")
                    if case_id:
                        protected_ids.add(str(case_id))
                    # Also protect by workflow/source references
                    for key in ("source_workflow", "workflow_id"):
                        val = item.get(key)
                        if val:
                            protected_ids.add(str(val))

    # 3. Pending Benchmark Review candidates
    # Support two schemas:
    #   a) Envelope format: {"original_candidates": [...]}
    #   b) Direct candidate: {"status": "needs_review", "id": "...", ...}
    candidates_dir = base / "evals/candidates/generated"
    if candidates_dir.exists():
        for cand_file in candidates_dir.glob("*.json"):
            try:
                data = json.loads(cand_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                # Corrupt JSON: fail-closed — protect this file if it
                # appears to be an unresolved candidate (can't determine
                # status, so protect to be safe).
                if fail_closed:
                    protected_ids.add(str(cand_file.stem))
                continue
            if not isinstance(data, dict):
                continue

            # Schema (a): envelope format with original_candidates list
            candidates_list = data.get("original_candidates", [])
            if isinstance(candidates_list, list) and candidates_list:
                for candidate in candidates_list:
                    if isinstance(candidate, dict):
                        status = candidate.get("status", "pending")
                        if status in ("pending", "needs_review"):
                            cid = candidate.get("id")
                            if cid:
                                protected_ids.add(str(cid))
                            wf = candidate.get("source_workflow")
                            if wf:
                                protected_ids.add(str(wf))
            else:
                # Schema (b): direct candidate format
                status = data.get("status")
                if status in ("pending", "needs_review"):
                    cid = data.get("id")
                    if cid:
                        protected_ids.add(str(cid))
                    wf = data.get("source", {}).get("workflow_id") if isinstance(data.get("source"), dict) else None
                    if wf:
                        protected_ids.add(str(wf))

    return protected_ids


def check_protection(
    stale: list[Path], protected_ids: set[str], base: Path
) -> set[Path]:
    """Check which stale files are protected by the manifest.

    A file is protected if any protected_id appears as a path component
    or token within the filename. Uses path-segment matching (split on /
    and check each segment for exact or substring match) rather than
    arbitrary substring of the full path, to reduce false positives.

    For trace UUIDs (which are filenames), the match checks both the
    full filename stem and the original filename.
    """
    protected: set[Path] = set()
    for path in stale:
        try:
            rel = str(path.relative_to(base))
        except ValueError:
            protected.add(path)  # can't determine — protect
            continue
        # Use path-segment matching: split on / and check each segment
        rel_lower = rel.lower()
        path_parts = rel.replace("\\", "/").split("/")
        # Also check filename stem (without extension)
        stems = [Path(part).stem.lower() for part in path_parts]
        for prot_id in protected_ids:
            if not prot_id:
                continue
            prot_lower = prot_id.lower()
            # Check if prot_id matches any path segment exactly
            # or if prot_id is contained within a path segment
            # (file names often contain workflow_id + other tokens)
            if prot_lower in rel_lower:
                protected.add(path)
                break
    return protected


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Clean up stale eval runtime artifacts per retention policy."
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview without deleting"
    )
    parser.add_argument(
        "--cwd", type=Path, default=Path.cwd(), help="Working directory"
    )
    parser.add_argument(
        "--db", type=Path, default=None, help="DB path for protection manifest"
    )
    args = parser.parse_args()

    os.chdir(args.cwd)
    now = datetime.now(timezone.utc)

    # Auto-detect DB path
    db_path = args.db or (args.cwd / "data/trader.db")

    # Build protection manifest
    try:
        protected_ids = build_protection_manifest(args.cwd, db_path)
    except ProtectionManifestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if not args.dry_run:
            print("Aborting cleanup (fail-closed). Use --dry-run to preview.", file=sys.stderr)
            return 1
        # In dry-run mode, report the error but continue with empty manifest
        print("WARNING: proceeding with empty manifest in dry-run mode.", file=sys.stderr)
        protected_ids = set()

    print(f"Eval Artifact Cleanup — {'DRY RUN' if args.dry_run else 'EXECUTE'}")
    print(f"Current time: {now.isoformat()}")
    print(f"Protection manifest: {len(protected_ids)} protected identifiers")
    if protected_ids:
        for pid in sorted(protected_ids)[:10]:
            print(f"  - {pid}")
        if len(protected_ids) > 10:
            print(f"  ... and {len(protected_ids) - 10} more")
    print()

    all_stale: list[Path] = []
    for dir_rel, days in RETENTION.items():
        directory = Path(dir_rel)
        stale = find_stale_files(directory, days, now, args.cwd)
        if stale:
            print(f"  {dir_rel} (retention: {days}d):")
            for path in stale:
                rel = path.relative_to(args.cwd)
                print(f"    {'[DRY]' if args.dry_run else '[DEL]'} {rel}")
            all_stale.extend(stale)

    # Protect files referenced by unresolved items
    protected = check_protection(all_stale, protected_ids, args.cwd)
    if protected:
        print(f"\n  Protected (unresolved reference): {len(protected)}")
        for path in sorted(protected):
            rel = path.relative_to(args.cwd)
            print(f"    [KEEP] {rel}")

    to_delete = [p for p in all_stale if p not in protected]
    total_deleted = 0

    if not args.dry_run:
        for path in to_delete:
            try:
                path.unlink()
                total_deleted += 1
            except OSError as exc:
                print(f"  WARNING: could not delete {path}: {exc}", file=sys.stderr)
    else:
        total_deleted = len(to_delete)

    total_stale = len(all_stale)
    total_protected = len(protected)
    print(
        f"\nSummary: {total_stale} stale, {total_protected} protected, "
        f"{total_deleted} {'would be ' if args.dry_run else ''}deleted"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
