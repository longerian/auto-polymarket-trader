#!/usr/bin/env python3
"""Deterministic Dual-Judge finalize adapter (Issue #142 P1-D, D3).

Batch CLI that owns ALL deterministic mechanics of Step 5b finalization:

- reads judge outputs from the deterministic expected-output paths produced
  by ``scripts/prepare_dual_judge.py`` (never synthesizes model output);
- schema / no-hindsight / evidence-grounding validation via
  ``trader.dual_judge.run_dual_judge_offline`` (no parallel authority);
- dual-judge adjudication + structural gate (same entry point);
- persistence (``persist_judge_results`` with externally-bound provenance,
  ``persist_adjudication``);
- completion marking (``mark_case_completed`` — only ``all_succeeded``);
- normalized delivery bundle via ``trader.dual_judge_delivery.compose_delivery``
  (the delivery boundary; no model output is composed here).

Usage::

    python scripts/finalize_dual_judge.py \
        --provenance-json data/research-bench/judge-provenance.json

``judge-provenance.json`` maps judge_id -> {session_key, run_id, model}
(externally bound by the orchestrator; judges cannot self-report it).

Exit codes:
- 0 — normal outcome (per-case validation/persist errors are recorded as
  sidecar ERROR outcomes with retry preserved; they never fail the run);
- 2 — plan missing/corrupt (fatal usage error, not a business failure).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.dual_judge import (  # noqa: E402
    DualJudgeResult,
    mark_case_completed,
    persist_adjudication,
    persist_judge_results,
    run_dual_judge_offline,
)
from trader.dual_judge_delivery import compose_delivery  # noqa: E402

DEFAULT_PLAN_PATH = Path("data/research-bench/dual-judge-plan.json")
DEFAULT_JUDGES_DIR = Path("data/research-bench/judges")
DEFAULT_STATE_PATH = Path("data/research-bench/adjudication-state.json")
JUDGE_IDS: tuple[str, ...] = ("judge-a", "judge-b")


class PlanError(RuntimeError):
    """dual-judge-plan.json is missing/corrupt."""


def _load_plan(plan_path: Path) -> dict[str, Any]:
    if not plan_path.exists():
        raise PlanError(f"dual-judge plan not found: {plan_path}")
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise PlanError(f"dual-judge plan is corrupt: {exc}") from exc
    if not isinstance(plan, dict) or plan.get("schema") != "dual-judge-plan/1":
        raise PlanError(
            "dual-judge plan has unexpected schema "
            f"{plan.get('schema') if isinstance(plan, dict) else type(plan).__name__!r}"
        )
    return plan


def _error_result(case_id: str, *errors: str) -> DualJudgeResult:
    return DualJudgeResult(
        case_id=case_id, decisions=(), silver=[], review=[], errors=tuple(errors)
    )


def _load_judge_output(path: Path) -> dict[str, Any]:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"judge output file unreadable: {path}: {exc}") from exc
    if not raw_text.strip():
        raise ValueError(f"judge output file is empty: {path}")
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"judge output is not valid JSON: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"judge output is not a JSON object: {path}")
    return payload


def finalize_case(
    entry: dict[str, Any],
    *,
    judges_dir: Path,
    template_version: str,
    provenance: dict[str, dict[str, str]],
    state_path: Path,
    require_provenance: bool = True,
    adjudication_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate → adjudicate → persist → mark one prepared READY case.

    Returns a per-case outcome dict; never raises for business failures.
    """
    case_id = str(entry["case_id"])
    raws: dict[str, dict[str, Any]] = {}
    load_errors: list[str] = []
    for judge_id in JUDGE_IDS:
        path = judges_dir / f"{case_id}_{judge_id}_v{template_version}.json"
        try:
            raws[judge_id] = _load_judge_output(path)
        except ValueError as exc:
            load_errors.append(str(exc))

    if load_errors:
        return {
            "case_id": case_id,
            "status": "ERROR",
            "errors": load_errors,
            "completed": False,
            "result": _error_result(case_id, *load_errors),
        }

    result = run_dual_judge_offline(
        entry,
        raws["judge-a"],
        raws["judge-b"],
        judge_a_id="judge-a",
        judge_b_id="judge-b",
    )

    errors = list(result.errors)
    completed = False
    if result.all_succeeded:
        try:
            persist_judge_results(
                case_id,
                result,
                output_dir=judges_dir,
                template_version=template_version,
                provenance=provenance,
                require_provenance=require_provenance,
            )
            persist_adjudication(
                case_id,
                result,
                output_dir=adjudication_dir or judges_dir.parent,
                template_version=template_version,
            )
            mark_case_completed(
                case_id,
                template_version,
                result,
                case_hash=entry.get("case_hash"),
                state_path=state_path,
            )
            completed = True
        except (ValueError, OSError) as exc:
            errors.append(f"finalize persist failed: {type(exc).__name__}: {exc}")
            # Rewrite the result with the persist error so the delivery
            # bundle counts it as a pipeline error (retry preserved).
            result = DualJudgeResult(
                case_id=case_id,
                decisions=result.decisions,
                silver=[],
                review=[],
                errors=tuple(errors),
            )
    else:
        # Partial/validation-failure path: still persist any adjudication
        # artifacts the offline run produced (normally none on errors), but
        # never mark completed — the case stays retryable.
        try:
            persist_adjudication(
                case_id,
                result,
                output_dir=adjudication_dir or judges_dir.parent,
                template_version=template_version,
            )
        except OSError as exc:
            errors.append(f"adjudication persist failed: {exc}")
            result = DualJudgeResult(
                case_id=case_id,
                decisions=result.decisions,
                silver=[],
                review=[],
                errors=tuple(errors),
            )

    return {
        "case_id": case_id,
        "status": "OK" if not errors else "ERROR",
        "errors": errors,
        "completed": completed,
        "silver_count": len(result.silver),
        "review_count": len(result.review),
        "result": result,
    }


def run_finalize(
    plan_path: Path = DEFAULT_PLAN_PATH,
    *,
    judges_dir: Path | None = None,
    state_path: Path = DEFAULT_STATE_PATH,
    provenance_path: Path | None = None,
    case_ids: list[str] | None = None,
    require_provenance: bool = True,
    adjudication_dir: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Execute the deterministic finalize pass. Returns (report, exit_code)."""
    plan = _load_plan(plan_path)
    template_version = str(plan.get("template_version"))
    judges_dir = judges_dir or DEFAULT_JUDGES_DIR
    adjudication_dir = adjudication_dir or judges_dir.parent

    provenance: dict[str, dict[str, str]] = {}
    if provenance_path is not None and provenance_path.exists():
        loaded = json.loads(provenance_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            provenance = {
                str(k): dict(v) if isinstance(v, dict) else {}
                for k, v in loaded.items()
            }

    selected = [
        e for e in plan.get("ready", [])
        if case_ids is None or str(e.get("case_id")) in case_ids
    ]

    outcomes = [
        finalize_case(
            entry,
            judges_dir=judges_dir,
            template_version=template_version,
            provenance=provenance,
            state_path=state_path,
            require_provenance=require_provenance,
            adjudication_dir=adjudication_dir,
        )
        for entry in selected
    ]

    case_meta = {
        str(e.get("case_id")): {
            "match": e.get("match") or e.get("market_id") or "",
            "date": e.get("date") or "",
        }
        for e in selected
        if e.get("case_id")
    }
    bundle = compose_delivery(
        [o["result"] for o in outcomes],
        case_meta=case_meta,
        pending_review=0,
    )

    report = {
        "schema": "dual-judge-finalize/1",
        "plan": str(plan_path),
        "template_version": template_version,
        "outcomes": [
            {k: v for k, v in o.items() if k != "result"} for o in outcomes
        ],
        "delivery": bundle,
        "summary": {
            "cases": len(outcomes),
            "ok": sum(1 for o in outcomes if o["status"] == "OK"),
            "errors": sum(1 for o in outcomes if o["status"] == "ERROR"),
            "completed": sum(1 for o in outcomes if o["completed"]),
        },
    }
    return report, 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministic Dual-Judge finalize: validate, adjudicate, "
            "persist, mark completed, and compose the normalized delivery "
            "bundle from prepared judge outputs."
        )
    )
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN_PATH)
    parser.add_argument("--judges-dir", type=Path, default=DEFAULT_JUDGES_DIR)
    parser.add_argument("--completion-state", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument(
        "--provenance-json", type=Path, default=None,
        help="JSON mapping judge_id -> {session_key, run_id, model} "
             "(externally bound provenance; required for completion)",
    )
    parser.add_argument(
        "--case-id", action="append", default=None,
        help="Finalize only these case ids (repeatable; default: all plan READY)",
    )
    parser.add_argument(
        "--no-require-provenance", action="store_true",
        help="Allow completion without provenance (diagnostics only)",
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    try:
        report, code = run_finalize(
            args.plan,
            judges_dir=args.judges_dir,
            state_path=args.completion_state,
            provenance_path=args.provenance_json,
            case_ids=args.case_id,
            require_provenance=not args.no_require_provenance,
        )
    except PlanError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    for o in report["outcomes"]:
        status = o["status"]
        errs = "; ".join(o["errors"]) if o["errors"] else ""
        print(
            f"{status}: {o['case_id']} completed={o['completed']}"
            + (f" ({errs})" if errs else ""),
            file=sys.stderr,
        )
    s = report["summary"]
    print(
        f"SUMMARY: cases={s['cases']} ok={s['ok']} errors={s['errors']} "
        f"completed={s['completed']}",
        file=sys.stderr,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
