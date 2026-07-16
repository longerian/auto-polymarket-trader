import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from trader.daily import DailyManifest, DailyStrategyPlan
from trader.models import ExecutionMode, StrategyMode


class BatchExecutionRejected(ValueError):
    pass


@dataclass(frozen=True)
class BatchExecutionSummary:
    run_id: str
    submitted: tuple[str, ...]
    remote_order_ids: tuple[str, ...]
    failed_strategy_id: str | None
    error_type: str | None
    completed_at: str


def execute_t2_plan(
    run_dir: Path,
    *,
    approved: bool,
    execution_mode: ExecutionMode,
    now: datetime,
    execute_strategy: Callable[..., Any],
) -> BatchExecutionSummary:
    run_dir = Path(run_dir)
    if execution_mode is ExecutionMode.MANUAL and not approved:
        raise BatchExecutionRejected("manual batch execution requires approval")
    if now.tzinfo is None or now.utcoffset() is None:
        raise BatchExecutionRejected("now must be timezone-aware")
    result_path = run_dir / "t2-execution-result.json"
    if result_path.exists():
        raise BatchExecutionRejected("T2 execution result already exists")
    plan_path = run_dir / "t2-strategy-plan.json"
    manifest_path = run_dir / "t2-candidates.json"
    if not plan_path.exists() or not manifest_path.exists():
        raise BatchExecutionRejected("finalized T2 plan is missing")
    plan = DailyStrategyPlan.model_validate_json(
        plan_path.read_text(encoding="utf-8")
    )
    manifest = DailyManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    if plan.phase != "T2":
        raise BatchExecutionRejected("only a T2 plan can be executed")
    if plan.run_id != run_dir.name or manifest.run_id != plan.run_id:
        raise BatchExecutionRejected("T2 run identity mismatch")
    if plan.created_at > now:
        raise BatchExecutionRejected("T2 plan timestamp is in the future")

    manifest_by_key = {
        candidate.candidate_key: candidate for candidate in manifest.candidates
    }
    strategy_ids: list[str] = []
    for decision in plan.candidates:
        if decision.decision != "recommend":
            continue
        if decision.blockers or decision.research_status != "accepted":
            raise BatchExecutionRejected("recommended T2 row contains blockers")
        strategy_id = decision.recommended_strategy_id
        if not strategy_id:
            raise BatchExecutionRejected("recommended T2 row has no strategy id")
        matches = [
            row for row in decision.strategies if row.strategy_id == strategy_id
        ]
        if len(matches) != 1:
            raise BatchExecutionRejected("recommended strategy is not unique in plan")
        selected = matches[0]
        if (
            not selected.ready
            or selected.mode is not StrategyMode.CONSERVATIVE
            or selected.blockers
        ):
            raise BatchExecutionRejected("recommended strategy is not executable")
        candidate = manifest_by_key.get(decision.candidate_key)
        if candidate is None:
            raise BatchExecutionRejected("recommended strategy has no T2 candidate")
        if now >= candidate.kickoff_utc - timedelta(seconds=60):
            raise BatchExecutionRejected("T2 strategy plan expired")
        if strategy_id in strategy_ids:
            raise BatchExecutionRejected("duplicate recommended strategy id")
        strategy_ids.append(strategy_id)

    submitted: list[str] = []
    remote_order_ids: list[str] = []
    for strategy_id in strategy_ids:
        try:
            remote = execute_strategy(strategy_id, approved=approved, now=now)
        except Exception as exc:
            summary = BatchExecutionSummary(
                run_id=plan.run_id,
                submitted=tuple(submitted),
                remote_order_ids=tuple(remote_order_ids),
                failed_strategy_id=strategy_id,
                error_type=type(exc).__name__,
                completed_at=now.isoformat(),
            )
            _write_summary(result_path, summary)
            return summary
        submitted.append(strategy_id)
        remote_order_ids.append(str(remote.order_id))
        _write_summary(
            result_path,
            BatchExecutionSummary(
                run_id=plan.run_id,
                submitted=tuple(submitted),
                remote_order_ids=tuple(remote_order_ids),
                failed_strategy_id=None,
                error_type=None,
                completed_at=now.isoformat(),
            ),
        )
    summary = BatchExecutionSummary(
        run_id=plan.run_id,
        submitted=tuple(submitted),
        remote_order_ids=tuple(remote_order_ids),
        failed_strategy_id=None,
        error_type=None,
        completed_at=now.isoformat(),
    )
    _write_summary(result_path, summary)
    return summary


def _write_summary(path: Path, summary: BatchExecutionSummary) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(asdict(summary), indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)
