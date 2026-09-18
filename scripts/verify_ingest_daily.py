#!/usr/bin/env python3
"""Daily fail-closed verification entry point for ingest outcomes (#247).

Wires ``scripts/verify_ingest_outcomes.py`` (#233 / PR #235) into the
daily cycle: the 09:35 ingest cron persists its per-source outcomes
diagnostic JSON to ``runs/ingest-outcomes.json`` (see
``scripts/football_ingest.py --outcomes-json``), and the 09:50 cron
(``i247-verify-ingest-outcomes``) runs THIS script.

Behavior (fail-closed everywhere):

- the outcomes JSON must exist AND be fresh (generation timestamp
  recorded in the artifact's content, falling back to mtime, within
  ``--max-age-hours``, default 6h) — verifying yesterday's run would
  be exactly the evidence-free green of #233;
- first run (no baseline file): verify WITHOUT a baseline; if (and
  only if) that run is GREEN, immediately capture the baseline with
  ``--save-baseline`` so subsequent runs get shrink protection
  (#233 review note: verification SHOULD pass --baseline);
- subsequent runs: verify WITH ``--baseline``; every GREEN run rolls
  the baseline forward (rolling 7-day conservative-max window —
  review P2), NOT GREEN runs never touch it;
- exit codes mirror ``verify_ingest_outcomes.py``: 0 = GREEN,
  1 = NOT GREEN, 2 = usage / I-O error.

The verifier's full evidence report is printed to stdout so the cron
prompt can deliver it verbatim to the #233 follow-up thread.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
VERIFY_SCRIPT = SCRIPTS_DIR / "verify_ingest_outcomes.py"

DEFAULT_OUTCOMES = "runs/ingest-outcomes.json"
DEFAULT_BASELINE = "data/ingest-outcome-baseline.json"


def _fail_closed(reason: str, *, problem: str = "data-bad") -> int:
    # review P3: the 09:50 report must distinguish "ingest did not
    # deliver today's artifact" (cron/deployment issue — check the
    # ingest side first) from "the delivered data is bad" (data
    # quality — dig into the provider outcomes below), with an
    # actionable hint for each.
    hints = {
        "not-delivered": (
            "this is a DELIVERY problem, not (yet) a data problem — "
            "check whether the 09:35 ingest cron ran (its logs) and "
            "whether the deployed code includes the --outcomes-json "
            "persist step (PR #248); do NOT green-light on yesterday's data"
        ),
        "data-bad": (
            "the outcomes artifact was delivered but its content failed "
            "verification — see the per-source evidence below"
        ),
    }
    print("=" * 64)
    print("INGEST OUTCOME VERIFICATION (issue #247 wiring)")
    print("VERDICT: NOT GREEN")
    print("=" * 64)
    print(f"CHECK: input: FAIL")
    print(f"  BASIS: {reason}")
    print(f"  HINT: {hints.get(problem, hints['data-bad'])}")
    return 1


def _ahead_of_upstream(_git) -> bool:
    """True if the current branch has commits its upstream lacks
    (i.e. a previous baseline commit never got pushed). Uses
    rev-list --count, NOT `git status -sb` text — status output is
    localized (e.g. "[领先 1]" on zh locale) and "ahead" would miss it."""
    count = _git("rev-list", "--count", "@{upstream}..HEAD")
    if count.returncode != 0:
        return False
    try:
        return int(count.stdout.strip()) > 0
    except ValueError:
        return False


def _commit_baseline_if_changed(baseline_path: Path) -> None:
    """Commit + push the rolling baseline after a GREEN run (issue
    #247 follow-up): the baseline is now a tracked asset, so every
    GREEN day's roll-forward must land in git to keep the master
    working tree clean. NEVER called on NOT GREEN runs (a bad day's
    on-disk state stays dirty on purpose for forensics). Git
    failures are warnings only — a failed push must not turn a GREEN
    verdict red, and must not be silently swallowed either.
    Skipped when the file is unchanged or the path is not inside a
    git work tree (e.g. pytest sandboxes)."""
    import subprocess as _sp

    repo_root = baseline_path.parent
    def _git(*git_args: str) -> _sp.CompletedProcess:
        return _sp.run(["git", "-C", str(repo_root), *git_args],
                       capture_output=True, text=True)

    inside = _git("rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return
    status = _git("status", "--porcelain", "--", str(baseline_path))
    if status.returncode != 0:
        return
    changed = bool(status.stdout.strip())
    if not changed:
        # nothing new to commit — but a previous run may have committed
        # locally with a FAILED push (review P1: without this retry the
        # unpushed commit would linger forever because the tree is clean)
        ahead = _ahead_of_upstream(_git)
        if not ahead:
            return
        push = _git("push")
        if push.returncode != 0:
            print(f"WARNING: baseline git-push retry failed "
                  f"(local commits still unpushed); {push.stderr.strip()}",
                  file=sys.stderr)
            return
        sha = _git("rev-parse", "--short", "HEAD").stdout.strip()
        print(f"NOTE (issue #247): retried push landed previous "
              f"baseline commit(s) ({sha}).")
        return
    add = _git("add", "--", str(baseline_path))
    if add.returncode != 0:
        print(f"WARNING: baseline git-add failed; {add.stderr.strip()}",
              file=sys.stderr)
        return
    date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # review P1: --only + explicit pathspec so a dirty index from any
    # OTHER staged change can never be swept into the baseline commit
    commit = _git("commit", "--only", "-m", f"chore(#247): "
                  f"roll ingest-outcome baseline ({date} GREEN run)",
                  "--", str(baseline_path))
    if commit.returncode != 0:
        print(f"WARNING: baseline git-commit failed; {commit.stderr.strip()}",
              file=sys.stderr)
        return
    push = _git("push")
    if push.returncode != 0:
        print(f"WARNING: baseline git-push failed (committed locally); "
              f"{push.stderr.strip()}", file=sys.stderr)
        return
    sha = _git("rev-parse", "--short", "HEAD").stdout.strip()
    print(f"NOTE (issue #247): rolling baseline committed & pushed "
          f"({sha}) from this GREEN run.")


def _content_timestamp(path: Path) -> float | None:
    """Generation time recorded INSIDE the outcomes JSON (review P3:
    mtime-only freshness is spoofable/brittle — copies, rsync, checkouts
    can all touch mtime). Returns epoch seconds, or None if the field
    is absent/unparsable (caller falls back to mtime)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    raw = data.get("generated_at")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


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
            f"outcomes JSON not found at {outcomes_path} — today's ingest "
            "did not persist it",
            problem="not-delivered",
        )
    # review P3: prefer the generation timestamp recorded in the
    # artifact's CONTENT; mtime is only the fallback when the field
    # is missing (older artifacts) or unparsable.
    gen_ts = _content_timestamp(outcomes_path)
    if gen_ts is not None:
        age_hours = (time.time() - gen_ts) / 3600.0
        age_basis = "content 'generated_at'"
    else:
        age_hours = (time.time() - outcomes_path.stat().st_mtime) / 3600.0
        age_basis = "file mtime (no parsable 'generated_at' in content)"
    if age_hours > args.max_age_hours:
        return _fail_closed(
            f"outcomes JSON at {outcomes_path} is stale by {age_basis}: "
            f"{age_hours:.1f}h old (max {args.max_age_hours}h) — today's "
            "ingest did not refresh it",
            problem="not-delivered",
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
                _commit_baseline_if_changed(baseline_path)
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
    elif code == 0:
        # review P2: roll the baseline forward on EVERY GREEN run (the
        # --save-baseline path in verify_ingest_outcomes.py folds this
        # run into the rolling 7-day window; it hard-refuses NOT GREEN
        # runs, so a bad day never influences the baseline).
        save = subprocess.run(
            base_cmd + ["--save-baseline", str(baseline_path)],
            capture_output=True,
            text=True,
        )
        if save.returncode == 0:
            print(
                f"NOTE (issue #247): rolling baseline updated "
                f"({baseline_path}) from this GREEN run."
            )
            _commit_baseline_if_changed(baseline_path)
        else:
            print(
                f"WARNING: rolling baseline update failed "
                f"(exit {save.returncode}); {save.stderr.strip()}",
                file=sys.stderr,
            )
    return code


if __name__ == "__main__":
    sys.exit(main())
