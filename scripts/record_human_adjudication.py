#!/usr/bin/env python3
"""Record a human adjudication with dual-write (issue #407).

The single sanctioned entry point for human adjudication.  Writes the
authoritative ledger (``adjudication-state.json``) AND the mirrored
``adjudication`` block into the matching entry of the corresponding review
file, atomically per file (tmp + fsync + rename).  Any failure is loud
(non-zero exit); a half-write (ledger done, review failed) is detected by
``scripts/reconcile_review_adjudication.py`` on the next reconciliation.

Multi-variant families (issue #318, e.g. ``m005`` and
``m005-t24-<hash>``) are separate ledger keys: only the exact
``{case_id}_v<template_version>`` file/entry is written, never siblings.

Schema follows the format already on disk from commit f8c6b2a:
adjudicated_by / adjudicated_at (UTC ISO, tz-aware) / final_label /
method / authorized / note.

Usage::

    python scripts/record_human_adjudication.py \
        --case-id daily-20261015T000000Z-m001_v1 \
        --final-label CLEAR \
        --adjudicated-by human-delegate-ai \
        --authorized "2026-10-15 Discord #evolve 用户授权代裁" \
        --note "分歧(CLEAR0.78/WATCH0.72);多独立出版方;沿用先例" \
        [--method precedent+judge-verdict] \
        [--bench-root data/research-bench]

    # --case-id also accepts a bare case id when it is unambiguous.

Exit codes: 0 ok; 2 fail-closed validation error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.dual_judge import (  # noqa: E402
    apply_human_adjudication,
)

DEFAULT_BENCH = str(PROJECT_ROOT / "data/research-bench")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dual-write a human adjudication (issue #407)")
    parser.add_argument("--case-id", required=True,
                        help="ledger key ({case_id}_v<version>) or an "
                             "unambiguous bare case id")
    parser.add_argument("--final-label", required=True,
                        choices=["CLEAR", "WATCH"])
    parser.add_argument("--adjudicated-by", default="human")
    parser.add_argument("--authorized", default=None,
                        help="authorization trail (recommended for "
                             "delegated adjudications)")
    parser.add_argument("--note", required=True,
                        help="adjudication rationale")
    parser.add_argument("--method", default="precedent+judge-verdict")
    parser.add_argument("--bench-root", default=DEFAULT_BENCH,
                        help="production bench root (default: %(default)s); "
                             "the memory/data-assets mirror is managed by "
                             "the backup flow and is never written here")
    parser.add_argument("--state", dest="state_path", default=None,
                        help="override ledger path "
                             "(default: <bench-root>/adjudication-state.json)")
    parser.add_argument("--review-dir", default=None,
                        help="override review dir "
                             "(default: <bench-root>/review)")
    args = parser.parse_args(argv)

    try:
        adj = apply_human_adjudication(
            args.case_id,
            args.final_label,
            args.note,
            bench_root=args.bench_root,
            state_path=args.state_path,
            review_dir=args.review_dir,
            adjudicated_by=args.adjudicated_by,
            method=args.method,
            authorized=args.authorized,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(adj, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
