from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader.performance_query import SCOPE_CASH, SCOPE_PHASE, canonical_result_rows


@dataclass(frozen=True)
class StrategyPerformance:
    strategy_key: str
    version: str
    lifecycle: str
    samples: int
    hit_rate: float
    executed_samples: int
    total_cost: float
    total_pnl: float
    roi: float | None
    max_drawdown: float
    max_drawdown_rate: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_key": self.strategy_key,
            "version": self.version,
            "lifecycle": self.lifecycle,
            "samples": self.samples,
            "hit_rate": round(self.hit_rate, 6),
            "executed_samples": self.executed_samples,
            "total_cost": round(self.total_cost, 6),
            "total_pnl": round(self.total_pnl, 6),
            "roi": None if self.roi is None else round(self.roi, 6),
            "max_drawdown": round(self.max_drawdown, 6),
            "max_drawdown_rate": (
                None
                if self.max_drawdown_rate is None
                else round(self.max_drawdown_rate, 6)
            ),
        }


@dataclass(frozen=True)
class EvalEvidence:
    passed: bool
    pass_rate: float
    veto_precision: float | None = None
    veto_recall: float | None = None
    false_veto_rate: float | None = None
    strategy_key: str | None = None
    version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "pass_rate": self.pass_rate,
            "veto_precision": self.veto_precision,
            "veto_recall": self.veto_recall,
            "false_veto_rate": self.false_veto_rate,
            "strategy_key": self.strategy_key,
            "version": self.version,
        }


@dataclass(frozen=True)
class PromotionGateResult:
    outcome: str
    checks: dict[str, bool]
    reasons: tuple[str, ...]
    baseline: StrategyPerformance
    candidate: StrategyPerformance
    baseline_eval: EvalEvidence | None
    candidate_eval: EvalEvidence | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "checks": self.checks,
            "reasons": list(self.reasons),
            "baseline": self.baseline.to_dict(),
            "candidate": self.candidate.to_dict(),
            "baseline_eval": (
                self.baseline_eval.to_dict() if self.baseline_eval else None
            ),
            "candidate_eval": (
                self.candidate_eval.to_dict() if self.candidate_eval else None
            ),
            "mutation_performed": False,
        }


def load_strategy_performance(
    db_path: str | Path, strategy_key: str, version: str
) -> StrategyPerformance:
    """Load per-version performance, decision vs cash evidence split.

    Issue #82 P1-2: the sample size / hit-rate inputs to the promotion
    gate reuse the canonical phase projection (last lineage per
    (market, phase, definition, mode, is_baseline)) — fingerprint
    siblings must not inflate ``candidate_sample_size`` past its
    threshold. The paired evaluator (#40) keeps its own lineage-aware
    paired identity and is unaffected.

    Issue #82 R2: executed_count / executed_cost / realized_pnl / ROI /
    drawdown are *cash* evidence — they read the canonical cash
    projection (final decisions plus every strategy with a real fill or
    executed/fee-incomplete settlement) so a superseded sibling's real
    loss/profit is never erased from the gate inputs by phase dedup.
    Cash rows never feed ``samples`` / ``hit_rate``.
    """
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        definition = conn.execute(
            """
            SELECT id, lifecycle
            FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (strategy_key, version),
        ).fetchone()
        if definition is None:
            raise LookupError(
                f"strategy definition not found: {strategy_key}/{version}"
            )
        rows = canonical_result_rows(
            conn,
            scope=SCOPE_PHASE,
            strategy_key=strategy_key,
            strategy_version=version,
        )
        cash_rows = canonical_result_rows(
            conn,
            scope=SCOPE_CASH,
            strategy_key=strategy_key,
            strategy_version=version,
        )
    finally:
        conn.close()

    samples = len(rows)
    hits = sum(int(row["decision_hit"]) == 1 for row in rows)
    executed = [row for row in cash_rows if row["executed_cost"] is not None]
    costs = [_decimal(row["executed_cost"]) for row in executed]
    pnls = [_decimal(row["realized_pnl"]) for row in executed]
    total_cost = sum(costs, Decimal("0"))
    total_pnl = sum(pnls, Decimal("0"))
    max_drawdown = _max_drawdown(pnls)
    roi = total_pnl / total_cost if total_cost > 0 else None
    drawdown_rate = max_drawdown / total_cost if total_cost > 0 else None
    return StrategyPerformance(
        strategy_key=strategy_key,
        version=version,
        lifecycle=str(definition["lifecycle"]),
        samples=samples,
        hit_rate=hits / samples if samples else 0.0,
        executed_samples=len(executed),
        total_cost=float(total_cost),
        total_pnl=float(total_pnl),
        roi=None if roi is None else float(roi),
        max_drawdown=float(max_drawdown),
        max_drawdown_rate=None if drawdown_rate is None else float(drawdown_rate),
    )


def load_eval_evidence(path: str | Path) -> EvalEvidence:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    passed = bool(raw.get("passed", _all_cases_pass(raw.get("cases"))))
    pass_rate = raw.get("pass_rate")
    if pass_rate is None:
        cases = raw.get("cases") if isinstance(raw.get("cases"), list) else []
        pass_rate = (
            sum(
                bool(item.get("passed"))
                for item in cases
                if isinstance(item, dict)
            )
            / len(cases)
            if cases
            else (1.0 if passed else 0.0)
        )
    veto = raw.get("veto_metrics") if isinstance(raw.get("veto_metrics"), dict) else {}
    strategy_key = raw.get("strategy_key")
    version = raw.get("version")
    return EvalEvidence(
        passed=passed,
        pass_rate=float(pass_rate),
        veto_precision=_optional_float(veto.get("veto_precision")),
        veto_recall=_optional_float(veto.get("veto_recall")),
        false_veto_rate=_optional_float(veto.get("false_veto_rate")),
        strategy_key=str(strategy_key) if strategy_key is not None else None,
        version=str(version) if version is not None else None,
    )


def evaluate_promotion_gate(
    baseline: StrategyPerformance,
    candidate: StrategyPerformance,
    *,
    baseline_eval: EvalEvidence | None = None,
    candidate_eval: EvalEvidence | None = None,
    min_candidate_samples: int = 30,
    roi_regression_tolerance: float = 0.0,
    hit_rate_regression_tolerance: float = 0.0,
    drawdown_rate_regression_tolerance: float = 0.0,
    eval_pass_rate_regression_tolerance: float = 0.0,
) -> PromotionGateResult:
    checks: dict[str, bool] = {
        "same_strategy_key": baseline.strategy_key == candidate.strategy_key,
        "baseline_is_live": baseline.lifecycle == "live",
        "candidate_is_shadow_or_paper": candidate.lifecycle in {"shadow", "paper"},
        "candidate_sample_size": candidate.samples >= min_candidate_samples,
        "candidate_eval_present": candidate_eval is not None,
    }
    if candidate_eval is not None:
        checks["candidate_eval_hard_pass"] = candidate_eval.passed
    if baseline_eval is not None and candidate_eval is not None:
        checks["eval_pass_rate_non_regression"] = (
            candidate_eval.pass_rate + eval_pass_rate_regression_tolerance
            >= baseline_eval.pass_rate
        )
        _compare_optional_veto_metrics(checks, baseline_eval, candidate_eval)

    if baseline.roi is not None and candidate.roi is not None:
        checks["roi_non_regression"] = (
            candidate.roi + roi_regression_tolerance >= baseline.roi
        )
    if baseline.samples and candidate.samples:
        checks["hit_rate_non_regression"] = (
            candidate.hit_rate + hit_rate_regression_tolerance >= baseline.hit_rate
        )
    if (
        baseline.max_drawdown_rate is not None
        and candidate.max_drawdown_rate is not None
    ):
        checks["drawdown_non_regression"] = (
            candidate.max_drawdown_rate
            <= baseline.max_drawdown_rate + drawdown_rate_regression_tolerance
        )

    reasons = tuple(name for name, passed in checks.items() if not passed)
    hard_reject = any(
        not checks.get(name, True)
        for name in (
            "same_strategy_key",
            "baseline_is_live",
            "candidate_is_shadow_or_paper",
            "candidate_eval_hard_pass",
        )
    )
    if hard_reject:
        outcome = "REJECT"
    elif reasons:
        outcome = "HOLD"
    else:
        outcome = "READY_FOR_HUMAN_REVIEW"
    return PromotionGateResult(
        outcome=outcome,
        checks=checks,
        reasons=reasons,
        baseline=baseline,
        candidate=candidate,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
    )


def _compare_optional_veto_metrics(
    checks: dict[str, bool], baseline: EvalEvidence, candidate: EvalEvidence
) -> None:
    if baseline.veto_precision is not None and candidate.veto_precision is not None:
        checks["veto_precision_non_regression"] = (
            candidate.veto_precision >= baseline.veto_precision
        )
    if baseline.veto_recall is not None and candidate.veto_recall is not None:
        checks["veto_recall_non_regression"] = (
            candidate.veto_recall >= baseline.veto_recall
        )
    if baseline.false_veto_rate is not None and candidate.false_veto_rate is not None:
        checks["false_veto_rate_non_regression"] = (
            candidate.false_veto_rate <= baseline.false_veto_rate
        )


def _max_drawdown(pnls: list[Decimal]) -> Decimal:
    equity = Decimal("0")
    peak = Decimal("0")
    maximum = Decimal("0")
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        maximum = max(maximum, peak - equity)
    return maximum


def _decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _all_cases_pass(value: Any) -> bool:
    return bool(value) and all(
        bool(item.get("passed")) for item in value if isinstance(item, dict)
    )
