#!/usr/bin/env python3
"""Reconcile review-file adjudications against the ledger (issue #407).

Independent of ``reconcile_adjudication.py`` (#100 strict read-only
contract, unchanged): this script checks only the dual-write invariant

    review entry has ``adjudication``  ⟺  ledger entry has
    ``human_adjudication``, with identical ``final_label``

Any drift (either direction, label mismatch, missing file/entry, half
write) prints the full detail and exits non-zero (fail loud).

Usage::

    python scripts/reconcile_review_adjudication.py \
        [--bench-root data/research-bench] [--state PATH] [--review-dir DIR]

Exit codes: 0 consistent; 1 drift detected.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.dual_judge import check_adjudication_consistency  # noqa: E402

DEFAULT_BENCH = str(PROJECT_ROOT / "data/research-bench")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile ledger ⟺ review adjudication (issue #407)")
    parser.add_argument("--bench-root", default=DEFAULT_BENCH)
    parser.add_argument("--state", dest="state_path", default=None)
    parser.add_argument("--review-dir", default=None)
    args = parser.parse_args(argv)

    state_path = (Path(args.state_path) if args.state_path
                  else Path(args.bench_root) / "adjudication-state.json")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    ledger_total = sum(1 for v in state.values() if isinstance(v, dict))
    adjudicated = sum(1 for v in state.values()
                      if isinstance(v, dict) and v.get("human_adjudication"))

    drifts = check_adjudication_consistency(
        args.bench_root, state_path=args.state_path,
        review_dir=args.review_dir)
    if drifts:
        print(json.dumps(drifts, ensure_ascii=False, indent=2))
        print(f"DRIFT: {len(drifts)} record(s) inconsistent "
              f"(ledger entries={ledger_total}, "
              f"human-adjudicated={adjudicated})", file=sys.stderr)
        return 1
    print(f"CONSISTENT: ledger entries={ledger_total}, "
          f"human-adjudicated={adjudicated}, drift=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
