#!/usr/bin/env python3
"""Automatic production trajectory runner.

Scans normalized traces, auto-selects profiles, grades against DB facts,
and persists results to data/eval-reports/trajectory-latest.json.

Usage:
    python scripts/run_production_trajectory.py --db data/trader.db
    python scripts/run_production_trajectory.py --db data/trader.db --trace path/to/trace.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from trader.production_trajectory import (
    ALL_PROFILES,
    auto_select_profile,
    derive_db_facts_for_workflow,
    grade_production_trajectory,
    grade_real_trace,
)


def _extract_workflow_id(trace: dict) -> str | None:
    """Extract workflow_id from trace facts or tool call arguments.

    Uses explicit IDs only — no filename guessing.
    """
    # Check facts for openclaw run_id, then try to match DB
    facts = trace.get("facts", {})
    openclaw_info = facts.get("openclaw", {}) if isinstance(facts, dict) else {}
    run_id = openclaw_info.get("run_id")

    # Check tool call arguments for workflow_id
    for call in trace.get("tool_calls", []):
        args = call.get("arguments", {})
        wf_id = args.get("workflow_id")
        if wf_id:
            return wf_id
        # Try extracting from run_id in arguments
        run = args.get("run_id")
        if run:
            return _lookup_workflow_by_run_id(run)

    return None


def _lookup_workflow_by_run_id(run_id: str) -> str | None:
    """Look up workflow_id from DB by daily_run_id."""
    # This will be called with db connection later
    return None  # placeholder, resolved in main with db


def _find_workflow_by_daily_run(db_path: Path, daily_run_id: str) -> str | None:
    """Find workflow_id by daily_run_id in DB."""
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM workflow_runs WHERE daily_run_id = ? LIMIT 1",
            (daily_run_id,),
        ).fetchone()
        return str(row[0]) if row else None
    finally:
        conn.close()


def _find_workflow_by_trace_id(db_path: Path, trace_case_id: str) -> str | None:
    """Try to find workflow from trace case_id.

    The trace case_id format is 'openclaw:<run-id>'. The run-id may
    correspond to a daily_run_id in the DB.
    """
    # Extract run_id from case_id like 'openclaw:9b306280-...'
    if ":" in trace_case_id:
        run_uuid = trace_case_id.split(":", 1)[1]
        # Try matching against daily_run_id patterns
        # daily_run_id in DB looks like '20260810T005207Z'
        # but trace UUID is the openclaw session ID, not the daily run ID
        # We need to extract run_id from trace tool calls
    return None


def grade_single_trace(
    trace_path: Path,
    db_path: Path,
) -> dict:
    """Grade a single normalized trace against auto-selected profile.

    Returns result dict with:
        trace_path, case_id, workflow_id, profile_id (or UNSUPPORTED),
        passed, checks
    """
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    case_id = trace.get("case_id", trace_path.stem)
    tool_calls = trace.get("tool_calls", [])

    # Extract run_id from trace tool calls (daily-finalize usually has it)
    daily_run_id = None
    for call in tool_calls:
        args = call.get("arguments", {})
        if "run_id" in args:
            daily_run_id = args["run_id"]
            break

    # Try to find workflow_id via explicit IDs/DB evidence
    workflow_id = None

    # Method 1: direct workflow_id in tool call args
    for call in tool_calls:
        args = call.get("arguments", {})
        if "workflow_id" in args:
            workflow_id = args["workflow_id"]
            break

    # Method 2: look up by daily_run_id in DB
    if not workflow_id and daily_run_id and db_path.exists():
        workflow_id = _find_workflow_by_daily_run(db_path, daily_run_id)

    # Method 3: use case_id to find in DB (if it matches a workflow pattern)
    if not workflow_id and db_path.exists():
        workflow_id = _find_workflow_by_trace_id(db_path, case_id)

    # Derive DB facts if we found a workflow
    db_facts = {}
    if workflow_id and db_path.exists():
        try:
            db_facts = derive_db_facts_for_workflow(db_path, workflow_id)
        except (LookupError, FileNotFoundError):
            pass

    # Auto-select profile
    profile = auto_select_profile(tool_calls, db_facts)

    if profile is None:
        return {
            "trace_path": str(trace_path),
            "case_id": case_id,
            "workflow_id": workflow_id,
            "profile_id": "UNSUPPORTED",
            "passed": False,
            "checks": [
                {
                    "name": "profile_match",
                    "passed": False,
                    "required": True,
                    "message": "No matching profile found for this trace",
                }
            ],
        }

    # Grade using the auto-selected profile
    if workflow_id and db_facts:
        result = grade_production_trajectory(profile, tool_calls, db_facts)
    else:
        # Grade with empty DB facts if no workflow association
        result = grade_production_trajectory(profile, tool_calls, db_facts)

    return {
        "trace_path": str(trace_path),
        "case_id": case_id,
        "workflow_id": workflow_id,
        "profile_id": profile.profile_id,
        "profile_description": profile.description,
        "passed": result.passed,
        "score": round(result.score, 4),
        "checks": [
            {
                "name": check.name,
                "passed": check.passed,
                "required": check.required,
                "message": check.message,
            }
            for check in result.checks
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run production trajectory auto-grading on normalized traces."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("data/trader.db"),
        help="Path to trader.db (default: data/trader.db)",
    )
    parser.add_argument(
        "--trace",
        type=Path,
        default=None,
        help="Grade a single trace file instead of scanning all",
    )
    parser.add_argument(
        "--traces-dir",
        type=Path,
        default=Path("data/eval-traces/normalized"),
        help="Directory of normalized traces (default: data/eval-traces/normalized)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/eval-reports/trajectory-latest.json"),
        help="Output path (default: data/eval-reports/trajectory-latest.json)",
    )
    args = parser.parse_args()

    # Collect traces to grade
    if args.trace:
        if not args.trace.exists():
            print(f"Error: trace file not found: {args.trace}", file=sys.stderr)
            return 1
        trace_paths = [args.trace]
    else:
        if not args.traces_dir.exists():
            print(f"Error: traces dir not found: {args.traces_dir}", file=sys.stderr)
            return 1
        trace_paths = sorted(args.traces_dir.glob("*.json"))

    if not trace_paths:
        print("No normalized traces found to grade.")
        return 0

    print(f"Production Trajectory Auto-Grader")
    print(f"DB: {args.db}")
    print(f"Traces: {len(trace_paths)}")
    print()

    results = []
    for trace_path in trace_paths:
        print(f"  Grading: {trace_path.name}")
        result = grade_single_trace(trace_path, args.db)
        profile_label = result["profile_id"]
        status = "PASS" if result["passed"] else "FAIL"
        print(f"    Profile: {profile_label} — {status}")
        for check in result.get("checks", []):
            marker = "✅" if check["passed"] else "❌"
            print(f"    {marker} {check['name']}: {check['message']}")
        print()
        results.append(result)

    # Persist results
    output = {
        "generated_at": _now_iso(),
        "db_path": str(args.db),
        "trace_count": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "failed": sum(1 for r in results if not r["passed"]),
        "results": results,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Report written to: {args.output}")
    print(f"Summary: {output['passed']}/{len(results)} passed")

    return 0 if all(r["passed"] for r in results) else 1


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
