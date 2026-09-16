#!/usr/bin/env python3
"""Issue #236 PR-B: backup / verify / restore-rehearsal / prune CLI.

Every subcommand fails closed: any verification problem, hash
mismatch, quick_check failure or path-policy violation exits 1 and
writes nothing further.

Examples::

    # build a backup set + second copy, then verify it
    python scripts/backup_replay_assets.py backup \
        --backup-root /mnt/replay-backups \
        --second-copy /mnt/replay-backups-2

    # verify an existing backup set
    python scripts/backup_replay_assets.py verify \
        --backup-set /mnt/replay-backups/backup-set-20260916T...Z

    # isolated restore rehearsal into a scratch dir
    python scripts/backup_replay_assets.py restore-rehearsal \
        --backup-set /mnt/replay-backups/backup-set-... --scratch

    # retention: protect a referenced set, then prune (dry-run first)
    python scripts/backup_replay_assets.py register-reference \
        --backup-root /mnt/replay-backups --backup-set-id backup-set-...
    python scripts/backup_replay_assets.py prune --backup-root /mnt/replay-backups

Production safety: source stores are opened read-only; backup roots
must live OUTSIDE the live ``data/`` root; restore targets must live
outside the repo.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

REPO_DEFAULT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(REPO_DEFAULT))

from trader.replay import backup as prb  # noqa: E402


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--repo-root", default=str(REPO_DEFAULT), type=Path)


def _cmd_backup(args: argparse.Namespace) -> int:
    result = prb.build_backup_set(
        args.repo_root,
        args.backup_root,
        second_copy_root=args.second_copy,
        copy_trees=not args.manifest_only,
    )
    # verify BEFORE printing success (R1 P2 fix)
    report = prb.verify_backup_set(result.backup_set_dir)
    print(json.dumps({
        "backup_set_id": result.manifest["backup_set_id"],
        "backup_set_dir": str(result.backup_set_dir),
        "second_copy": (
            str(result.second_copy_dir) if result.second_copy_dir else None
        ),
        "stores": [s.name for s in result.stores],
        "trees": [
            {"name": t.name, "exists": t.exists, "files": t.file_count}
            for t in result.trees
        ],
        "verify": report,
    }, indent=2))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    report = prb.verify_backup_set(args.backup_set)
    print(json.dumps(report, indent=2))
    return 0


def _cmd_restore_rehearsal(args: argparse.Namespace) -> int:
    if args.scratch:
        target = prb.make_scratch_dir()
    else:
        target = args.target
        if target is None:
            print("--target or --scratch is required", file=sys.stderr)
            return 2
    report = prb.restore_rehearsal(
        args.backup_set, target, repo_root=args.repo_root
    )
    print(json.dumps(report, indent=2))
    return 0


def _cmd_register_reference(args: argparse.Namespace) -> int:
    registry = prb.register_reference(args.backup_root, args.backup_set_id)
    print(json.dumps(registry, indent=2))
    return 0


def _cmd_unprotect(args: argparse.Namespace) -> int:
    registry = prb.unprotect_backup_set(args.backup_root, args.backup_set_id)
    print(json.dumps(registry, indent=2))
    return 0


def _cmd_prune(args: argparse.Namespace) -> int:
    result = prb.prune_backup_sets(
        args.backup_root, keep_ids=tuple(args.keep or ()), dry_run=not args.apply
    )
    print(json.dumps(result, indent=2))
    if not args.apply:
        print("dry-run only; re-run with --apply to delete", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("backup", help="build a new immutable backup set")
    _common(p)
    p.add_argument("--backup-root", required=True, type=Path)
    p.add_argument("--second-copy", type=Path, default=None)
    p.add_argument(
        "--manifest-only", action="store_true",
        help="record file-tree hashes in the manifest without copying files",
    )
    p.set_defaults(func=_cmd_backup)

    p = sub.add_parser("verify", help="verify an existing backup set (fail-closed)")
    p.add_argument("--backup-set", required=True, type=Path)
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser(
        "restore-rehearsal",
        help="restore into an isolated scratch dir and verify",
    )
    _common(p)
    p.add_argument("--backup-set", required=True, type=Path)
    target_group = p.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--target", type=Path)
    target_group.add_argument(
        "--scratch", action="store_true",
        help="create an isolated scratch dir under the system temp dir",
    )
    p.set_defaults(func=_cmd_restore_rehearsal)

    p = sub.add_parser("register-reference", help="protect a backup set from pruning")
    p.add_argument("--backup-root", required=True, type=Path)
    p.add_argument("--backup-set-id", required=True)
    p.set_defaults(func=_cmd_register_reference)

    p = sub.add_parser(
        "unprotect",
        help="operator action: mark a backup set deletable (registry-recorded)",
    )
    p.add_argument("--backup-root", required=True, type=Path)
    p.add_argument("--backup-set-id", required=True)
    p.set_defaults(func=_cmd_unprotect)

    p = sub.add_parser(
        "prune", help="delete unreferenced backup sets (dry-run default)"
    )
    p.add_argument("--backup-root", required=True, type=Path)
    p.add_argument("--keep", action="append", default=[])
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=_cmd_prune)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (prb.BackupSetError, OSError, sqlite3.Error) as exc:
        print(f"FAIL-CLOSED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
