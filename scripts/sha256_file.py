#!/usr/bin/env python3
"""Read-only SHA-256 fingerprint helper (Issue #602 D4 exemption).

Single purpose: print the SHA-256 (lowercase hex) of one file so the
sidecar Run 1 orchestrator can stamp ``plan_sha256`` into the spawn
receipt without any shell parsing (jq/awk/python -c stay banned by
the D4 defensive-orchestration contract; this CLI is the sole
whitelisted exemption for the receipt hash).

Usage::

    .venv/bin/python scripts/sha256_file.py data/research-bench/judge-plan.json

Exit codes: 0 ok (hash on stdout), 2 file missing/unreadable.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: sha256_file.py <file>", file=sys.stderr)
        return 2
    target = Path(args[0])
    try:
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
    except OSError as exc:
        print(f"sha256_file: cannot read {target}: {exc}", file=sys.stderr)
        return 2
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
