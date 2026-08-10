#!/usr/bin/env python3
"""Cleanup script for eval runtime artifacts.

Implements the retention policy defined in docs/evals/artifact-management.md.

Usage:
    python scripts/cleanup_eval_artifacts.py --dry-run  # preview
    python scripts/cleanup_eval_artifacts.py             # execute
"""
from __future__ import annotations

import argparse
import json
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


def find_stale_files(root: Path, retention_days: int, now: datetime, base: Path) -> list[Path]:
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


def check_unresolved_references(stale: list[Path]) -> set[Path]:
    """Check that stale files are not referenced by unresolved review items."""
    # For now, we check data/research-bench/review/ for json files
    # that might reference other artifacts. If the review file itself
    # is stale, it can be cleaned. If it's not stale but references
    # stale files, we preserve those.
    review_dir = Path("data/research-bench/review")
    if not review_dir.exists():
        return set()
    protected: set[Path] = set()
    for review_file in review_dir.glob("*.json"):
        try:
            data = json.loads(review_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        # Check if review item is unresolved
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and "case_id" in item:
                    # Protect any stale file that matches a case_id
                    case_id = item["case_id"]
                    for stale_file in stale:
                        if case_id in str(stale_file):
                            protected.add(stale_file)
    return protected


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
    args = parser.parse_args()

    os.chdir(args.cwd)
    now = datetime.now(timezone.utc)
    total_stale = 0
    total_protected = 0
    total_deleted = 0

    print(f"Eval Artifact Cleanup — {'DRY RUN' if args.dry_run else 'EXECUTE'}")
    print(f"Current time: {now.isoformat()}")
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
            total_stale += len(stale)

    # Protect files referenced by unresolved review items
    protected = check_unresolved_references(all_stale)
    if protected:
        print(f"\n  Protected (unresolved review reference): {len(protected)}")
        total_protected = len(protected)

    to_delete = [p for p in all_stale if p not in protected]

    if not args.dry_run:
        for path in to_delete:
            try:
                path.unlink()
                total_deleted += 1
            except OSError as exc:
                print(f"  WARNING: could not delete {path}: {exc}", file=sys.stderr)
    else:
        total_deleted = len(to_delete)

    print(f"\nSummary: {total_stale} stale, {total_protected} protected, "
          f"{total_deleted} {'would be ' if args.dry_run else ''}deleted")
    return 0


# Need to import os for chdir
import os

if __name__ == "__main__":
    raise SystemExit(main())
