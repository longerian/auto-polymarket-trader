#!/usr/bin/env python3
"""EDGE_SIZED_V2 bump guard (#274).

Fails the build when a change set touches the v2-engine fingerprint
inputs (``trader/pipeline_v2.py`` / ``trader/config.py``) without
publishing a new ``EDGE_SIZED_V2_VERSION`` in
``trader/strategy_versions.py``.

Background: the strategy-definition immutability gate derives a
``code_revision`` content hash from the v2 pipeline code. Any PR that
touches those files changes the hash and must bump the version
(preserving the historical row) or the production dispatchers crash at
startup (incident family #254 / #273). Humans forgot twice; this check
makes it mechanical.

Usage (hermetic, read-only, stdlib only):

    python scripts/check_edge_sized_bump.py --base origin/master --head HEAD

Exit codes: 0 = guard satisfied (or not applicable), 1 = violation.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

#: Files that feed the v2-engine code_revision content hash
#: (trader/strategy_versions.py::_code_revision_for_generation).
#: The hash reads exactly these five files; config.py is defensive
#: redundancy (historical incidents #254/#273 touched it alongside
#: the pipeline and its flags shape downstream behaviour).
HASH_INPUT_FILES: tuple[str, ...] = (
    "trader/edge_engine.py",
    "trader/sizing_v2.py",
    "trader/risk_v2.py",
    "trader/pipeline_v2.py",
    "trader/calibration.py",
)
#: Guarded superset = hash inputs + defensive config.py.
PROTECTED_FILES: tuple[str, ...] = (*HASH_INPUT_FILES, "trader/config.py")
#: SSOT file carrying the v2 version constant.
VERSION_FILE = "trader/strategy_versions.py"
#: The constant that must change when protected files change.
VERSION_CONST = "EDGE_SIZED_V2_VERSION"

_VERSION_RE = re.compile(
    rf'^{re.escape(VERSION_CONST)}(?:\s*:\s*str)?\s*=\s*\(?\s*["\']([^"\']+)["\']',
    re.MULTILINE,
)


class GuardError(RuntimeError):
    """Raised on git invocation failures (never on violations)."""


def _git(repo: str, *args: str) -> str:
    proc = subprocess.run(
        ("git", "-C", repo, *args),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise GuardError(
            f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}"
        )
    return proc.stdout


def changed_files(repo: str, base: str, head: str) -> set[str]:
    """Paths touched between merge-base(base, head) and head.

    Uses --name-status so deletions and renames surface under their
    OLD path too (a renamed/deleted hash input changes the hash just
    as an edit does; plain --name-only would miss it, see review P2).
    """
    merge_base = _git(repo, "merge-base", base, head).strip()
    out = _git(repo, "diff", "--name-status", merge_base, head)
    touched: set[str] = set()
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            touched.add(parts[1])
        # Rename lines: R100<TAB>old<TAB>new — count both ends.
        if len(parts) >= 3:
            touched.add(parts[2])
    return touched


def version_value(repo: str, ref: str, path: str) -> str | None:
    """Extract the VERSION_CONST literal at ``ref`` (None if absent)."""
    try:
        blob = _git(repo, "show", f"{ref}:{path}")
    except GuardError:
        return None
    match = _VERSION_RE.search(blob)
    return match.group(1) if match else None


def check(repo: str, base: str, head: str) -> tuple[bool, str]:
    """Return (ok, message). Pure function over the git repo state."""
    touched = changed_files(repo, base, head)
    hot = sorted(set(PROTECTED_FILES) & touched)
    if not hot:
        return True, "no v2 fingerprint inputs touched; guard not applicable"
    if VERSION_FILE not in touched:
        return False, (
            f"changed {hot} (v2-engine code_revision inputs) but did NOT touch "
            f"{VERSION_FILE}: publish a new {VERSION_CONST} per the immutability "
            "contract (bump, keep the historical row; see #254 / #273)."
        )
    base_v = version_value(repo, base, VERSION_FILE)
    head_v = version_value(repo, head, VERSION_FILE)
    if head_v is None:
        # Fail closed: the constant is missing/unparseable at head —
        # that is itself a fingerprint-input change, never a pass.
        return False, (
            f"changed {hot} but {VERSION_CONST} could not be parsed at "
            f"{head} ({VERSION_FILE}) — missing or malformed constant is "
            "not a valid bump."
        )
    if base_v is not None and base_v == head_v:
        return False, (
            f"changed {hot} and touched {VERSION_FILE} but {VERSION_CONST} is "
            f"unchanged ({base_v!r} == {head_v!r}): a comment-only edit does not "
            "publish a new version — bump the constant or revert the pipeline "
            "change."
        )
    return True, (
        f"{VERSION_CONST} {base_v!r} -> {head_v!r} accompanies {hot}; guard satisfied"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="git repo path (default cwd)")
    parser.add_argument("--base", required=True, help="base ref, e.g. origin/master")
    parser.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    args = parser.parse_args(argv)
    try:
        ok, message = check(args.repo, args.base, args.head)
    except GuardError as exc:
        print(f"bump-guard: ERROR {exc}", file=sys.stderr)
        return 2
    prefix = "bump-guard: OK -" if ok else "bump-guard: VIOLATION -"
    print(f"{prefix} {message}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
