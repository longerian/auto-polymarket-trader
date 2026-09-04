#!/usr/bin/env python3
"""Deterministic Dual-Judge prepare adapter (Issue #142 P1-D, D1).

Batch CLI that owns ALL deterministic mechanics of Step 5b preparation:

- discovery (reuses ``discover_judge_cases.discover_pending_judge_cases``);
- adjudication-state idempotency (completed cases are suppressed there);
- zero-retained-evidence ``UNJUDGEABLE`` gating (execution-side, after
  blind-packet filtering);
- blind-packet prompt materialization to deterministic paths;
- **non-empty fail-closed read-back verification** — the direct fix for the
  2026-09-04 21:00 incident where the orchestration layer hand-wrote a
  0-byte blind packet (``data/research-bench/tmp-blind0.md``) with a heredoc
  and the judge subagent failed on the empty packet;
- a deterministic judge spawn plan (case_id / judge_id / agent_id / packet
  path / expected output path) that the orchestrator consumes verbatim.

The orchestrator (daily-review Agent) must NOT discover scripts, synthesize
inline Python/heredoc, or materialize blind packets itself.  It only:

1. runs this CLI;
2. spawns judge subagents for each READY spawn task (judge reads the packet
   file, writes JSON to the expected output path);
3. runs ``scripts/finalize_dual_judge.py``.

Usage::

    python scripts/prepare_dual_judge.py --db data/trader.db

Exit codes:
- 0 — normal outcome (including zero READY cases; per-case ERROR entries
  are sidecar status, never a run failure);
- 1 — DB not found;
- 2 — adjudication state missing/corrupt (fail closed, same as discovery).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from discover_judge_cases import (  # noqa: E402
    AdjudicationStateError,
    discover_pending_judge_cases,
)

from trader.dual_judge import (  # noqa: E402
    format_blind_packet_for_prompt,
    get_judge_template_version,
    prepare_blind_packet,
)

# Judge identity binding: judge_id is the canonical persisted identity,
# agent_id is the OpenClaw agent the orchestrator must spawn.
JUDGE_IDS: tuple[str, ...] = ("judge-a", "judge-b")
JUDGE_AGENT_IDS: dict[str, str] = {
    "judge-a": "polymarket-judge-a",
    "judge-b": "polymarket-judge-b",
}

DEFAULT_BLIND_DIR = Path("data/research-bench/blind-tmp")
DEFAULT_JUDGES_DIR = Path("data/research-bench/judges")
DEFAULT_PLAN_PATH = Path("data/research-bench/dual-judge-plan.json")

# Execution-side zero-retained-evidence reason (mirrors judge_materialization)
REASON_NO_PRE_CUTOFF_EVIDENCE = "UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _write_verified(path: Path, content: str) -> None:
    """Write content and fail closed on an empty/whitespace result.

    2026-09-04 incident root cause: a heredoc-written prompt file came out
    0 bytes and the judge subagent failed on the empty packet.  Every
    materialized blind packet is read back and must be non-empty before it
    may enter the spawn plan.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    read_back = path.read_text(encoding="utf-8")
    if not read_back.strip():
        # Truncate the corrupt artifact so no judge can be spawned on it.
        path.unlink(missing_ok=True)
        raise ValueError(f"blind packet file is empty after write: {path}")


def run_prepare(
    db_path: Path,
    *,
    judges_dir: Path = DEFAULT_JUDGES_DIR,
    blind_dir: Path = DEFAULT_BLIND_DIR,
    plan_path: Path = DEFAULT_PLAN_PATH,
    template_version: str | None = None,
    completion_state: Path | None = None,
    bootstrap_state: bool = False,
    max_batch: int | None = None,
) -> tuple[dict[str, Any], int]:
    """Execute the deterministic prepare pass. Returns (plan, exit_code)."""
    if template_version is None:
        template_version = get_judge_template_version()

    discovered = discover_pending_judge_cases(
        db_path,
        judges_dir,
        template_version=template_version,
        completion_state_path=completion_state,
        fail_closed_on_state_error=not bootstrap_state,
        max_batch=max_batch,
    )

    ready_cases: list[dict[str, Any]] = []
    unjudgeable: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    spawn_tasks: list[dict[str, Any]] = []

    for entry in discovered:
        case_id = str(entry["case_id"])
        if entry.get("status") != "PENDING":
            unjudgeable.append({
                "case_id": case_id,
                "status": "UNJUDGEABLE",
                "reason": entry.get("reason", "UNJUDGEABLE"),
            })
            continue

        cutoff_at = str(entry["cutoff_at"])
        case_hash = entry.get("case_hash")

        # Execution-side zero-retained-evidence gate: discovery already
        # classifies this, but the gate is re-enforced here so a case that
        # reaches materialization with an empty retained-evidence set can
        # never spawn judges on an empty blind packet.
        try:
            blind = prepare_blind_packet(entry, cutoff_at=cutoff_at)
        except ValueError as exc:
            unjudgeable.append({
                "case_id": case_id,
                "status": "UNJUDGEABLE",
                "reason": str(exc) or REASON_NO_PRE_CUTOFF_EVIDENCE,
            })
            continue
        if not blind.get("evidence"):
            unjudgeable.append({
                "case_id": case_id,
                "status": "UNJUDGEABLE",
                "reason": REASON_NO_PRE_CUTOFF_EVIDENCE,
            })
            continue

        packet_paths: dict[str, str] = {}
        materialize_error: str | None = None
        for judge_id in JUDGE_IDS:
            packet_path = (
                blind_dir / f"{case_id}_{judge_id}_v{template_version}.md"
            )
            try:
                # Idempotent: same case+version rerun overwrites in place.
                _write_verified(
                    packet_path,
                    format_blind_packet_for_prompt(entry, cutoff_at, judge_id),
                )
            except (OSError, ValueError) as exc:
                materialize_error = (
                    f"blind packet materialization failed for judge "
                    f"{judge_id}: {type(exc).__name__}: {exc}"
                )
                break
            packet_paths[judge_id] = str(packet_path)

        if materialize_error is not None:
            # Fail closed: the case never enters the spawn plan.
            errors.append({
                "case_id": case_id,
                "status": "ERROR",
                "reason": materialize_error,
            })
            continue

        ready_cases.append(entry)
        for judge_id in JUDGE_IDS:
            spawn_tasks.append({
                "case_id": case_id,
                "market_id": entry.get("market_id"),
                "phase": entry.get("phase"),
                "case_hash": case_hash,
                "template_version": template_version,
                "judge_id": judge_id,
                "agent_id": JUDGE_AGENT_IDS[judge_id],
                "packet_path": packet_paths[judge_id],
                "expected_output_path": str(
                    judges_dir / f"{case_id}_{judge_id}_v{template_version}.json"
                ),
                "cutoff_at": cutoff_at,
            })

    plan: dict[str, Any] = {
        "schema": "dual-judge-plan/1",
        "generated_at": _now_iso(),
        "template_version": template_version,
        "judge_ids": list(JUDGE_IDS),
        "judge_agent_ids": dict(JUDGE_AGENT_IDS),
        "ready": ready_cases,
        "unjudgeable": unjudgeable,
        "errors": errors,
        "spawn_tasks": spawn_tasks,
        "summary": {
            "ready": len(ready_cases),
            "unjudgeable": len(unjudgeable),
            "errors": len(errors),
            "spawn_tasks": len(spawn_tasks),
        },
    }
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return plan, 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministic Dual-Judge prepare: discovery, idempotency, "
            "UNJUDGEABLE gating, blind-packet materialization (fail-closed "
            "on empty files), and judge spawn plan."
        )
    )
    parser.add_argument(
        "--db", type=Path, default=None,
        help="Path to trader.db (default: data/trader.db)",
    )
    parser.add_argument(
        "--judges-dir", type=Path, default=DEFAULT_JUDGES_DIR,
        help="Directory of judge outputs / expected output paths",
    )
    parser.add_argument(
        "--blind-dir", type=Path, default=DEFAULT_BLIND_DIR,
        help="Directory for materialized blind-packet prompt files",
    )
    parser.add_argument(
        "--plan-output", type=Path, default=DEFAULT_PLAN_PATH,
        help="Deterministic plan JSON written for finalize + spawn",
    )
    parser.add_argument("--template-version", type=str, default=None)
    parser.add_argument(
        "--completion-state", type=Path, default=None,
        help="Path to adjudication-state.json (completion idempotency)",
    )
    parser.add_argument(
        "--bootstrap-state", action="store_true",
        help="Allow prepare when adjudication state is missing (fresh install)",
    )
    parser.add_argument("--max-batch", type=int, default=None)
    args = parser.parse_args()

    from trader.dbpaths import resolve_db_path

    db_path = resolve_db_path(args.db)
    if not db_path.exists():
        print(f"ERROR: DB not found: {db_path}", file=sys.stderr)
        return 1

    completion_state = args.completion_state or (
        PROJECT_ROOT / "data/research-bench/adjudication-state.json"
    )

    try:
        plan, code = run_prepare(
            db_path,
            judges_dir=args.judges_dir,
            blind_dir=args.blind_dir,
            plan_path=args.plan_output,
            template_version=args.template_version,
            completion_state=completion_state,
            bootstrap_state=args.bootstrap_state,
            max_batch=args.max_batch,
        )
    except AdjudicationStateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    # Human-readable status lines go to stderr; the deterministic JSON plan
    # is the stdout contract the orchestrator consumes verbatim.
    for item in plan["unjudgeable"]:
        print(f"UNJUDGEABLE: {item['case_id']} ({item['reason']})", file=sys.stderr)
    for item in plan["errors"]:
        print(f"ERROR: {item['case_id']}: {item['reason']}", file=sys.stderr)
    for task in plan["spawn_tasks"]:
        print(
            f"READY: {task['case_id']} {task['judge_id']} -> "
            f"{task['packet_path']}",
            file=sys.stderr,
        )
    s = plan["summary"]
    print(
        f"SUMMARY: ready={s['ready']} unjudgeable={s['unjudgeable']} "
        f"errors={s['errors']} spawn_tasks={s['spawn_tasks']} "
        f"plan={args.plan_output}",
        file=sys.stderr,
    )
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
