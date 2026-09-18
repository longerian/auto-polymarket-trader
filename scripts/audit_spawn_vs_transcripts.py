#!/usr/bin/env python3
"""Deterministic audit cron fallback: spawn count vs judge transcripts (Issue #260).

Follow-up to #255 / PR #257: the spawn-count self-check shipped in #257 lives
in the orchestrator prompt layer and cannot fire when the LLM runtime itself
is entirely unresponsive or compliance-blocked (the original 9/16 incident
shape: judge sessions never spawned, pipeline closed silently with NO_REPLY).

This script is the code-level audit fallback (#255 Option 2):

- Fully deterministic pure Python — **no LLM calls**, immune to LLM outages
  by construction.
- Read-only: never writes to any production data path.

What it does
------------
1. Read the current dual-judge plan (``data/research-bench/judge-plan.json``)
   and count its ``spawn`` entries across READY cases. The plan is expected
   to be consistent: ``counts.ready * len(judge_ids) == total spawn entries``.
2. Scan the collected-transcript directory (``data/research-bench/judges/``)
   for per-(case_id, agent_id) transcript files named
   ``<case_id>_<agent_id>_v1.json`` (same naming contract consumed by
   ``scripts/collect_judge_transcripts.py``).
3. Compare: every expected spawn entry must have a transcript on disk.

Exit codes (fail-visible: no silent skip, no retry, no auto-repair)
-------------------------------------------------------------------
- ``0`` GREEN   — every expected spawn has a transcript (report + ``GREEN`` line)
- ``1`` MISMATCH — at least one expected transcript missing (or plan/spawn
  bookkeeping inconsistent, e.g. ``counts.ready`` disagrees with spawn entries)
- ``2`` INPUT-MISSING — plan file or transcript directory missing/unreadable

Output: a structured JSON report on stdout plus one human-readable summary
line, so the daily audit cron session can relay either verbatim to #evolve.

Usage::

    python scripts/audit_spawn_vs_transcripts.py
    python scripts/audit_spawn_vs_transcripts.py --plan ... --transcripts-dir ...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PLAN = PROJECT_ROOT / "data" / "research-bench" / "judge-plan.json"
DEFAULT_TRANSCRIPTS_DIR = PROJECT_ROOT / "data" / "research-bench" / "judges"

TRANSCRIPT_SUFFIX = "_v1.json"

EXIT_GREEN = 0
EXIT_MISMATCH = 1
EXIT_INPUT_MISSING = 2


def expected_transcript_name(case_id: str, judge_id: str) -> str:
    """Canonical filename contract from prepare_dual_judge:
    ``data/research-bench/judges/{case_id}_{judge_id}_v{version}.json``."""
    return f"{case_id}_{judge_id}{TRANSCRIPT_SUFFIX}"


def transcript_variants(case_id: str, judge_id: str, agent_id: str) -> tuple[str, ...]:
    """Accepted on-disk names: the canonical judge_id form, plus the legacy
    agent_id form (``<case_id>_<agent_id>_v1.json``) seen in early runs."""
    return (
        expected_transcript_name(case_id, judge_id),
        f"{case_id}_{agent_id}{TRANSCRIPT_SUFFIX}",
    )


def load_plan(plan_path: Path) -> dict[str, Any]:
    with plan_path.open("r", encoding="utf-8") as fh:
        plan = json.load(fh)
    if not isinstance(plan, dict):
        raise ValueError(f"plan root is not a JSON object: {type(plan).__name__}")
    return plan


def expected_spawn_entries(plan: dict[str, Any]) -> list[dict[str, str]]:
    """Flatten every case's ``spawn`` list into (case_id, judge_id, agent_id)."""
    entries: list[dict[str, str]] = []
    for case in plan.get("cases", []):
        case_id = case.get("case_id")
        if not case_id:
            continue
        for spawn in case.get("spawn", []):
            agent_id = spawn.get("agent_id")
            judge_id = spawn.get("judge_id")
            if not agent_id and not judge_id:
                continue
            entries.append(
                {
                    "case_id": case_id,
                    "judge_id": judge_id or "",
                    "agent_id": agent_id or f"polymarket-{judge_id}",
                }
            )
    return entries


def check_plan_bookkeeping(
    plan: dict[str, Any], entries: list[dict[str, str]]
) -> list[str]:
    """Consistency checks inside the plan itself (fail-visible, deterministic)."""
    problems: list[str] = []
    ready = (plan.get("counts") or {}).get("ready")
    judge_count = len(plan.get("judge_ids") or [])
    if isinstance(ready, int) and judge_count > 0:
        if ready * judge_count != len(entries):
            problems.append(
                f"PLAN-INCONSISTENT: counts.ready({ready}) x judge_ids({judge_count}) "
                f"= {ready * judge_count} != spawn entries ({len(entries)})"
            )
    else:
        problems.append(
            f"PLAN-INCONSISTENT: counts.ready={ready!r}, judge_ids={judge_count} "
            "(cannot derive 2xREADY expectation from plan)"
        )
    return problems


def scan_transcripts(transcripts_dir: Path) -> set[str]:
    """Set of transcript filenames present on disk (flat directory scan)."""
    return {p.name for p in transcripts_dir.iterdir() if p.is_file()}


def audit(plan_path: Path, transcripts_dir: Path) -> tuple[int, dict[str, Any]]:
    """Run the audit. Returns (exit_code, structured_report)."""
    if not plan_path.is_file():
        report = {
            "status": "INPUT-MISSING",
            "exit_code": EXIT_INPUT_MISSING,
            "plan_path": str(plan_path),
            "transcripts_dir": str(transcripts_dir),
            "problems": [f"PLAN-MISSING: {plan_path}"],
            "expected_spawn_count": None,
            "actual_transcript_count": None,
            "missing_transcripts": None,
        }
        return EXIT_INPUT_MISSING, report

    try:
        plan = load_plan(plan_path)
    except (OSError, ValueError) as exc:
        report = {
            "status": "INPUT-MISSING",
            "exit_code": EXIT_INPUT_MISSING,
            "plan_path": str(plan_path),
            "transcripts_dir": str(transcripts_dir),
            "problems": [f"PLAN-UNREADABLE: {exc}"],
            "expected_spawn_count": None,
            "actual_transcript_count": None,
            "missing_transcripts": None,
        }
        return EXIT_INPUT_MISSING, report

    if not transcripts_dir.is_dir():
        entries = expected_spawn_entries(plan)
        report = {
            "status": "INPUT-MISSING",
            "exit_code": EXIT_INPUT_MISSING,
            "plan_path": str(plan_path),
            "transcripts_dir": str(transcripts_dir),
            "problems": [f"TRANSCRIPT-DIR-MISSING: {transcripts_dir}"],
            "expected_spawn_count": len(entries),
            "actual_transcript_count": None,
            "missing_transcripts": [
                expected_transcript_name(e["case_id"], e["judge_id"]) for e in entries
            ],
        }
        return EXIT_INPUT_MISSING, report

    entries = expected_spawn_entries(plan)
    problems = check_plan_bookkeeping(plan, entries)

    present = scan_transcripts(transcripts_dir)
    missing: list[str] = []
    for e in entries:
        if not any(name in present for name in transcript_variants(
            e["case_id"], e["judge_id"], e["agent_id"]
        )):
            missing.append(expected_transcript_name(e["case_id"], e["judge_id"]))

    if problems or missing:
        if missing:
            problems.append(
                f"SPAWN-COUNT-MISMATCH: expected {len(entries)} transcripts, "
                f"found {len(entries) - len(missing)}, missing {len(missing)}"
            )
        report = {
            "status": "MISMATCH",
            "exit_code": EXIT_MISMATCH,
            "plan_path": str(plan_path),
            "transcripts_dir": str(transcripts_dir),
            "problems": problems,
            "expected_spawn_count": len(entries),
            "actual_transcript_count": len(entries) - len(missing),
            "missing_transcripts": missing,
        }
        return EXIT_MISMATCH, report

    report = {
        "status": "GREEN",
        "exit_code": EXIT_GREEN,
        "plan_path": str(plan_path),
        "transcripts_dir": str(transcripts_dir),
        "problems": [],
        "expected_spawn_count": len(entries),
        "actual_transcript_count": len(entries),
        "missing_transcripts": [],
    }
    return EXIT_GREEN, report


def human_line(report: dict[str, Any]) -> str:
    status = report["status"]
    expected = report["expected_spawn_count"]
    actual = report["actual_transcript_count"]
    if status == "GREEN":
        return (
            f"SPAWN-AUDIT GREEN: {actual}/{expected} judge transcripts "
            "on disk match plan spawn entries"
        )
    if status == "INPUT-MISSING":
        first = report["problems"][0]
        return f"SPAWN-AUDIT {status}: {first} — fail-visible (issue #260)"
    first = report["problems"][-1]
    return f"SPAWN-AUDIT MISMATCH: {first} (issue #260)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--transcripts-dir", type=Path, default=DEFAULT_TRANSCRIPTS_DIR)
    args = parser.parse_args(argv)

    exit_code, report = audit(args.plan, args.transcripts_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(human_line(report))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
