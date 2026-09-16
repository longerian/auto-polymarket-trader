#!/usr/bin/env python3
"""Daily fail-closed verification entry point for ingest outcomes (#247).

Wires ``scripts/verify_ingest_outcomes.py`` (#233 / PR #235) into the
daily cycle: the 09:35 ingest cron persists its per-source outcomes
diagnostic JSON to ``runs/ingest-outcomes.json`` (see
``scripts/football_ingest.py --outcomes-json``), and the 09:50 cron
(``i247-verify-ingest-outcomes``) runs THIS script.

Behavior (fail-closed everywhere):

- the outcomes JSON must exist AND be fresh (mtime within
  ``--max-age-hours``, default 6h) — verifying yesterday's run would
  be exactly the evidence-free green of #233;
- first run (no baseline file): verify WITHOUT a baseline; if (and
  only if) that run is GREEN, immediately capture the baseline with
  ``--save-baseline`` so subsequent runs get shrink protection
  (#233 review note: verification SHOULD pass --baseline);
- subsequent runs: verify WITH ``--baseline``;
- exit codes mirror ``verify_ingest_outcomes.py``: 0 = GREEN,
  1 = NOT GREEN, 2 = usage / I-O error.

The verifier's full evidence report is printed to stdout so the cron
prompt can deliver it verbatim to the #233 follow-up thread.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
VERIFY_SCRIPT = SCRIPTS_DIR / "verify_ingest_outcomes.py"

DEFAULT_OUTCOMES = "runs/ingest-outcomes.json"
DEFAULT_BASELINE = "data/ingest-outcome-baseline.json"


def _fail_closed(reason: str) -> int:
    print("=" * 64)
    print("INGEST OUTCOME VERIFICATION (issue #247 wiring)")
    print("VERDICT: NOT GREEN")
    print("=" * 64)
    print(f"CHECK: input: FAIL")
    print(f"  BASIS: {reason}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--outcomes",
        default=DEFAULT_OUTCOMES,
        help=f"path to the ingest outcomes JSON (default: {DEFAULT_OUTCOMES})",
    )
    parser.add_argument(
        "--baseline",
        default=DEFAULT_BASELINE,
        help=f"baseline snapshot path (default: {DEFAULT_BASELINE})",
    )
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=6.0,
        help="fail-closed if the outcomes JSON mtime is older than this "
        "(default 6h; the 09:35 ingest -> 09:50 verify gap is 15min)",
    )
    args = parser.parse_args(argv)

    outcomes_path = Path(args.outcomes)
    baseline_path = Path(args.baseline)

    if not outcomes_path.is_file():
        return _fail_closed(
            f"outcomes JSON not found at {outcomes_path} — did the "
            "09:35 ingest run / persist it (issue #247)?"
        )
    age_hours = (time.time() - outcomes_path.stat().st_mtime) / 3600.0
    if age_hours > args.max_age_hours:
        return _fail_closed(
            f"outcomes JSON at {outcomes_path} is stale: "
            f"{age_hours:.1f}h old (max {args.max_age_hours}h) — "
            "today's ingest did not refresh it"
        )

    base_cmd = [sys.executable, str(VERIFY_SCRIPT), str(outcomes_path)]
    has_baseline = baseline_path.is_file()
    if has_baseline:
        cmd = base_cmd + ["--baseline", str(baseline_path)]
    else:
        cmd = base_cmd

    run = subprocess.run(cmd, capture_output=True, text=True)
    print(run.stdout, end="")
    if run.stderr:
        print(run.stderr, end="", file=sys.stderr)
    code = run.returncode

    if not has_baseline:
        if code == 0:
            # GREEN without baseline -> capture the baseline now so
            # every later run carries shrink protection (#233 review).
            baseline_path.parent.mkdir(parents=True, exist_ok=True)
            save = subprocess.run(
                base_cmd + ["--save-baseline", str(baseline_path)],
                capture_output=True,
                text=True,
            )
            if save.returncode == 0:
                print(
                    f"NOTE (issue #247 first run): baseline initialized "
                    f"at {baseline_path}; future runs verify against it."
                )
            else:
                print(
                    f"WARNING: baseline capture failed "
                    f"(exit {save.returncode}); {save.stderr.strip()}",
                    file=sys.stderr,
                )
        else:
            print(
                f"NOTE (issue #247 first run): no baseline yet and this "
                "run is NOT GREEN — refusing to save a baseline from a "
                "bad run; fix ingest, then tomorrow's GREEN run "
                "initializes the baseline."
            )
    return code


if __name__ == "__main__":
    sys.exit(main())
