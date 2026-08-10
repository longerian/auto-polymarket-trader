#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.continuous_eval import (  # noqa: E402
    candidate_preview,
    load_report,
    mine_failed_eval_candidates,
    persist_candidates,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mine failed eval checks into review-only regression candidates."
    )
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument(
        "--out-dir", default="evals/candidates/generated", type=Path
    )
    parser.add_argument("--observed-at")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    candidates = mine_failed_eval_candidates(
        load_report(args.report), observed_at=args.observed_at
    )
    if args.dry_run:
        payload: object = {
            "dry_run": True,
            "candidates": candidate_preview(candidates),
        }
    else:
        payload = {
            "dry_run": False,
            "candidates_mined": len(candidates),
            **persist_candidates(candidates, args.out_dir),
        }
    print(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
