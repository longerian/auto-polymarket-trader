#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.openclaw_trace import load_jsonl, normalize_openclaw_events  # noqa: E402
from trader.provenance import annotate_eval_trace  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize a Polymarket OpenClaw runtime trace."
    )
    parser.add_argument("trace", type=Path)
    parser.add_argument("--case-id")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--skip-if-active",
        action="store_true",
        help="Skip normalization if trace has no run_ended event (still active).",
    )
    args = parser.parse_args()
    result = normalize_openclaw_events(
        load_jsonl(args.trace), case_id=args.case_id, skip_if_active=args.skip_if_active
    )
    if result is None:
        print(f"SKIP: {args.trace} is still active (no run_ended event)", file=sys.stderr)
        return 0
    # Issue #104 R1 (Kimi review): every NEWLY normalized trace gets an
    # evaluator provenance block (evaluator_revision / rubric_version /
    # judge_prompt_hash) at the production write path, so acceptance 2
    # (incremental eval-trace provenance coverage) is wired, not a
    # library-only feature. Fail-closed: capture failures persist as
    # explicit ``unavailable:*`` markers and the run is later excluded
    # from the bench pool instead of silently passing.
    result = annotate_eval_trace(result)
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
