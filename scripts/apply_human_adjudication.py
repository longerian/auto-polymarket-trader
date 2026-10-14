#!/usr/bin/env python3
"""Apply a human adjudication with dual-write (issue #407).

Writes the authoritative ledger (``adjudication-state.json``) AND the
mirror ``adjudication`` object into the review file atomically.

Usage::

    python scripts/apply_human_adjudication.py \
        --key daily-20260913T120153Z-m001_v1 \
        --label CLEAR \
        --note "分歧(CLEAR0.78/WATCH0.72);多独立出版方;沿用先例" \
        [--authorized "2026-10-15 Discord #evolve 用户授权代裁"] \
        [--adjudicated-by human-delegate-ai] \
        [--method precedent+judge-verdict] \
        [--bench-root data/research-bench]

    python scripts/apply_human_adjudication.py --check   # consistency only

Exit codes: 0 ok; 2 validation/fail-closed error; 3 consistency drift.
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
    check_adjudication_consistency,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", help="ledger key, e.g. daily-...-m001_v1")
    parser.add_argument("--label", choices=["CLEAR", "WATCH"])
    parser.add_argument("--note", required=False,
                        help="adjudication rationale (required with --key)")
    parser.add_argument("--authorized", default=None)
    parser.add_argument("--adjudicated-by", default="human")
    parser.add_argument("--method", default="precedent+judge-verdict")
    parser.add_argument("--bench-root",
                        default=str(PROJECT_ROOT / "data/research-bench"))
    parser.add_argument("--state-path", default=None)
    parser.add_argument("--check", action="store_true",
                        help="only verify ledger<->review consistency")
    args = parser.parse_args(argv)

    if args.check:
        drifts = check_adjudication_consistency(
            args.bench_root, args.state_path)
        if drifts:
            print(json.dumps(drifts, ensure_ascii=False, indent=2))
            print(f"CONSISTENCY DRIFT: {len(drifts)} record(s)", file=sys.stderr)
            return 3
        print("CONSISTENT: no drift")
        return 0

    if not (args.key and args.label and args.note):
        parser.error("--key, --label and --note are required "
                     "(or use --check)")
    try:
        adj = apply_human_adjudication(
            args.key,
            args.label,
            args.note,
            bench_root=args.bench_root,
            state_path=args.state_path,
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
