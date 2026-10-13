"""Paired live-vs-shadow evaluator (issue #40).

Evaluates a shadow strategy against the live baseline on the **same
historical decision opportunities** so promotion evidence is apples-to-apples.

Core principle: paired evaluation.
A comparison pair must share:
- strategy key
- market_id
- decision phase (T24 or T2)
- research/cutoff lineage
- authoritative market snapshot / candidate context
- resolved outcome

This module is **read-only**: it queries the DB, computes metrics, and
returns structured evidence. It performs no writes, no lifecycle mutation,
and no trading critical-path change.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from trader.promotion_gate import EvalEvidence

# Import for shared canonical producer (R7 P0-1)
from scripts.run_candidate_eval import produce_candidate_eval_run  # noqa: E402

# Import PromotionError for canonical producer - local import to avoid circular
def _get_promotion_error() -> type[Exception]:
    """Import PromotionError lazily to avoid circular dependency."""
    from trader.promotion_executor import PromotionError
    return PromotionError

# ── Sample-size confidence tiers ─────────────────────────────────────────

INSUFFICIENT = "insufficient"
LOW_CONFIDENCE = "low_confidence"
STRONGER_EVIDENCE = "stronger_evidence"


def sample_confidence_tier(n: int) -> str:
    """Classify sample size into a confidence tier."""
    if n < 30:
        return INSUFFICIENT
    if n < 100:
        return LOW_CONFIDENCE
    return STRONGER_EVIDENCE


# ── Data structures ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class PairRow:
    """A single paired observation from the DB."""

    pair_key: str
    market_id: str
    decision_phase: str
    research_id: str
    market_snapshot_id: int
    league: str
    baseline_strategy_id: str
    shadow_strategy_id: str
    baseline_decision_hit: int
    shadow_decision_hit: int
    baseline_decision_return: Decimal
    shadow_decision_return: Decimal
    baseline_execution_status: str
    shadow_execution_status: str
    baseline_realized_pnl: Decimal | None
    baseline_executed_cost: Decimal | None
    baseline_risk_budget_multiplier: Decimal
    shadow_risk_budget_multiplier: Decimal
    created_at: str  # Sample window metadata
    resolved_at: str  # Sample window metadata
    # Issue #389 follow-up (PR: paired-return-caliber): decision_return_per_share
    # is written by two producers with different semantics:
    #   paper_settle.py  -> win=1 / loss=0 (payout per share, no cost)
    #   settlement.py    -> win=1-limit_price / loss=-limit_price (net per share)
    # *_writer_semantics records the producer inferred from strategy_results
    # payload provenance; *_decision_return_normalized carries the read-only
    # normalized NET per-share return used for all metric computation.
    # Raw as-recorded values are preserved for audit; no stored row changes.
    baseline_writer_semantics: str = "unknown"
    shadow_writer_semantics: str = "unknown"
    baseline_decision_return_normalized: Decimal | None = None
    shadow_decision_return_normalized: Decimal | None = None


WRITER_PAYOUT_PER_SHARE = "payout_per_share"  # scripts/paper_settle.py writer
WRITER_NET_PER_SHARE = "net_per_share"      # trader/settlement.py writer
WRITER_UNKNOWN = "unknown"
WRITER_CONFLICT = "conflict"                # both provenance flags present


def infer_writer_semantics(result_payload_json: str | None) -> str:
    """Infer the decision_return_per_share writer from result payload provenance.

    execution_status alone CANNOT identify the writer: settlement.py with
    paper_only=True and fills also writes execution_status='paper_settled'
    while keeping net semantics. The authoritative discriminator is the
    strategy_results payload_json: paper_trading -> paper_settle.py (payout
    per share); not_cash_pnl -> settlement.py (net per share).
    """
    if not result_payload_json:
        return WRITER_UNKNOWN
    try:
        payload = json.loads(result_payload_json)
    except (TypeError, ValueError):
        return WRITER_UNKNOWN
    if not isinstance(payload, dict):
        return WRITER_UNKNOWN  # '[]' / 'null' / '"text"' etc.
    has_paper = payload.get("paper_trading") in (1, True)
    has_net = payload.get("not_cash_pnl") in (1, True)
    if has_paper and has_net:
        # Conflicting provenance: refuse to guess a writer (fail closed).
        return WRITER_CONFLICT
    if has_paper:
        return WRITER_PAYOUT_PER_SHARE
    if has_net:
        return WRITER_NET_PER_SHARE
    return WRITER_UNKNOWN


def normalized_net_return(
    *,
    hit: int,
    limit_price: Decimal | None,
    as_recorded: Decimal,
    semantics: str,
) -> Decimal:
    """Read-only normalization to net per share (win=1-lp / loss=-lp).

    Historical raw rows are never rewritten. payout-per-share rows are
    recomputed from the strategy payload limit_price; net rows pass through
    with a finite check on the recorded value (price-quality validation of
    the payout->net conversion applies to limit_price; the net writer's own
    recorded value is only checked for finiteness, mirroring its writer).
    Rows with unknown/conflicting provenance, a missing limit_price, an
    invalid limit_price, or a non-finite recorded net value return None: the as-recorded value may itself be a
    payout figure, and silently mixing it into net statistics would recreate
    the mixed-writer artifact. Callers must treat None pairs as invalid for
    net statistics and surface them as an evidence gap (fail closed).
    """
    if semantics == WRITER_NET_PER_SHARE:
        if not as_recorded.is_finite():
            return None  # non-finite recorded value: fail closed
        return as_recorded
    if semantics == WRITER_PAYOUT_PER_SHARE:
        if limit_price is None:
            return None  # cannot rebuild net without the assumed limit price
        if (
            not limit_price.is_finite()
            or limit_price <= 0
            or limit_price >= 1
        ):
            return None  # invalid/NaN/out-of-range price
        return (Decimal("1") - limit_price) if hit == 1 else (-limit_price)
    # unknown semantics or conflicting provenance: the as-recorded value may
    # be payout (1/0) — mixing it into net statistics would recreate the very
    # artifact this module fixes. Fail closed: exclude from net statistics.
    return None


@dataclass(frozen=True)
class GroupMetrics:
    """Metrics for a group of paired observations."""

    sample_count: int
    baseline_hit_rate: float
    shadow_hit_rate: float
    delta_hit_rate: float
    baseline_cumulative_return: float
    shadow_cumulative_return: float
    delta_cumulative_return: float
    baseline_mean_return: float | None
    shadow_mean_return: float | None
    delta_mean_return: float | None
    baseline_median_return: float | None
    shadow_median_return: float | None
    delta_median_return: float | None
    baseline_max_drawdown: float
    shadow_max_drawdown: float
    delta_max_drawdown: float
    coverage_rate: float | None  # None = unavailable (no authoritative recommendation source)
    no_trade_rate: float | None  # None = unavailable
    # Return-caliber validity (issue #389 fail-closed): net statistics are
    # computed ONLY over pairs whose both sides have a valid normalized net
    # return. Invalid pairs (unknown/conflicting provenance, missing or
    # invalid limit_price) are excluded from every statistic and from the
    # sample denominator, and are surfaced here for evidence gaps.
    caliber_total: int = 0
    caliber_valid: int = 0
    caliber_invalid: int = 0
    caliber_invalid_reasons: tuple[str, ...] = ()  # e.g. ("unknown_semantics:3",)
    caliber_coverage: float | None = None  # valid/total, None when no rows
    # "ok" = statistics computed over caliber_valid pairs;
    # "unavailable" = zero valid pairs — the 0.0 figures are placeholders,
    # NOT real zero returns (issue #389 review: never present unknown
    # returns as zero returns).
    metrics_status: str = "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_count": self.sample_count,
            "baseline_hit_rate": round(self.baseline_hit_rate, 6),
            "shadow_hit_rate": round(self.shadow_hit_rate, 6),
            "delta_hit_rate": round(self.delta_hit_rate, 6),
            "baseline_cumulative_return": round(self.baseline_cumulative_return, 6),
            "shadow_cumulative_return": round(self.shadow_cumulative_return, 6),
            "delta_cumulative_return": round(self.delta_cumulative_return, 6),
            "baseline_mean_return": (
                None if self.baseline_mean_return is None
                else round(self.baseline_mean_return, 6)
            ),
            "shadow_mean_return": (
                None if self.shadow_mean_return is None
                else round(self.shadow_mean_return, 6)
            ),
            "delta_mean_return": (
                None if self.delta_mean_return is None
                else round(self.delta_mean_return, 6)
            ),
            "baseline_median_return": (
                None if self.baseline_median_return is None
                else round(self.baseline_median_return, 6)
            ),
            "shadow_median_return": (
                None if self.shadow_median_return is None
                else round(self.shadow_median_return, 6)
            ),
            "delta_median_return": (
                None if self.delta_median_return is None
                else round(self.delta_median_return, 6)
            ),
            "baseline_max_drawdown": round(self.baseline_max_drawdown, 6),
            "shadow_max_drawdown": round(self.shadow_max_drawdown, 6),
            "delta_max_drawdown": round(self.delta_max_drawdown, 6),
            "coverage_rate": (None if self.coverage_rate is None else round(self.coverage_rate, 6)),
            "no_trade_rate": (None if self.no_trade_rate is None else round(self.no_trade_rate, 6)),
            "caliber_total": self.caliber_total,
            "caliber_valid": self.caliber_valid,
            "caliber_invalid": self.caliber_invalid,
            "caliber_invalid_reasons": list(self.caliber_invalid_reasons),
            "caliber_coverage": (
                None if self.caliber_coverage is None
                else round(self.caliber_coverage, 6)
            ),
            "metrics_status": self.metrics_status,
        }


@dataclass(frozen=True)
class ActualExecutionMetrics:
    """Realized live fills/PnL — kept separate from hypothetical metrics."""

    baseline_executed_samples: int
    baseline_total_cost: float
    baseline_total_pnl: float
    baseline_roi: float | None
    cost_available: bool

    def to_dict(self) -> dict[str, Any]:
        result = {
            "baseline_executed_samples": self.baseline_executed_samples,
            "baseline_total_cost": (
                round(self.baseline_total_cost, 6) if self.cost_available else None
            ),
            "baseline_total_pnl": round(self.baseline_total_pnl, 6),
            "baseline_roi": (
                None if self.baseline_roi is None
                else round(self.baseline_roi, 6)
            ),
            "cost_available": self.cost_available,
            "note": (
                "Shadow realized PnL is never fabricated. "
                "Only baseline (live) execution metrics are reported."
            ),
        }
        if not self.cost_available:
            result["note"] += " Cost unavailable in DB query."
        return result


@dataclass(frozen=True)
class PairedEvaluationResult:
    """Complete result of a paired evaluation."""

    strategy_key: str
    baseline_version: str
    candidate_version: str
    pair_count: int
    unpaired_baseline_count: int
    unpaired_shadow_count: int
    overall: GroupMetrics
    actual_execution: ActualExecutionMetrics
    subgroup_t24: GroupMetrics | None
    subgroup_t2: GroupMetrics | None
    subgroup_strong: GroupMetrics | None
    subgroup_standard: GroupMetrics | None
    subgroup_leagues: dict[str, GroupMetrics]
    confidence_tier: str
    evidence_gaps: list[str]
    sample_window_start: str | None  # Earliest strategy created_at
    sample_window_end: str | None    # Latest resolved_at
    pair_keys: list[str] = field(default_factory=list)  # Sorted deterministic pair identity keys
    lineage_integrity_ok: bool = True  # False if any lineage mismatch or missing research_run

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_key": self.strategy_key,
            "baseline_version": self.baseline_version,
            "candidate_version": self.candidate_version,
            "pair_count": self.pair_count,
            "unpaired_baseline_count": self.unpaired_baseline_count,
            "unpaired_shadow_count": self.unpaired_shadow_count,
            "overall": self.overall.to_dict(),
            "actual_execution": self.actual_execution.to_dict(),
            "subgroup_t24": self.subgroup_t24.to_dict() if self.subgroup_t24 else None,
            "subgroup_t2": self.subgroup_t2.to_dict() if self.subgroup_t2 else None,
            "subgroup_strong": (
                self.subgroup_strong.to_dict() if self.subgroup_strong else None
            ),
            "subgroup_standard": (
                self.subgroup_standard.to_dict() if self.subgroup_standard else None
            ),
            "subgroup_leagues": {
                k: v.to_dict() for k, v in self.subgroup_leagues.items()
            },
            "confidence_tier": self.confidence_tier,
            "evidence_gaps": self.evidence_gaps,
            "sample_window_start": self.sample_window_start,
            "sample_window_end": self.sample_window_end,
            "pair_keys": self.pair_keys,
            "lineage_integrity_ok": self.lineage_integrity_ok,
            "mutation_performed": False,
        }


@dataclass(frozen=True)
class PairedEvidenceBundle:
    """Evidence bundle binding paired metrics with Eval/ResearchBench data."""

    baseline_strategy_version: str
    candidate_strategy_version: str
    pair_count: int
    pair_keys: list[str]
    paired_metrics: PairedEvaluationResult
    baseline_eval: EvalEvidence | None
    candidate_eval: EvalEvidence | None
    researchbench_metrics: dict[str, Any] | None
    evidence_gaps: list[str]
    clv_status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_strategy_version": self.baseline_strategy_version,
            "candidate_strategy_version": self.candidate_strategy_version,
            "pair_count": self.pair_count,
            "pair_keys": self.pair_keys,
            "paired_metrics": self.paired_metrics.to_dict(),
            "baseline_eval": (
                self.baseline_eval.to_dict() if self.baseline_eval else None
            ),
            "candidate_eval": (
                self.candidate_eval.to_dict() if self.candidate_eval else None
            ),
            "researchbench_metrics": self.researchbench_metrics,
            "evidence_gaps": self.evidence_gaps,
            "clv_status": self.clv_status,
            "mutation_performed": False,
        }


# ── Core evaluation ─────────────────────────────────────────────────────


def _detect_duplicate_pairs(paired_rows: list[PairRow]) -> None:
    """Detect duplicate authoritative pair identities.

    If duplicate pair identities are found, raise ``ValueError`` so the
    evaluation fails closed rather than silently inflating pair_count.
    """
    seen: set[str] = set()
    for row in paired_rows:
        if row.pair_key in seen:
            raise ValueError(
                f"Duplicate pair identity detected: {row.pair_key}. "
                "Paired evaluation fails closed on duplicate pair identities."
            )
        seen.add(row.pair_key)


def _validate_research_lineage(
    conn: sqlite3.Connection,
    paired_rows: list[PairRow],
) -> list[str]:
    """Validate research_run market/phase lineage.

    Returns a list of mismatch descriptions. An empty list means all
    lineages are consistent.  Each mismatch string includes ``(pair <key>)``
    so callers can identify which pairs to exclude.
    """
    mismatches: list[str] = []
    for row in paired_rows:
        rr = conn.execute(
            "SELECT market_id, phase FROM research_runs WHERE id = ?",
            (row.research_id,),
        ).fetchone()
        if rr is None:
            mismatches.append(
                f"research_run {row.research_id} not found "
                f"(pair {row.pair_key})"
            )
            continue
        if rr["market_id"] != row.market_id:
            rr_mid = rr["market_id"]
            mismatches.append(
                f"research_run {row.research_id} market_id "
                f"'{rr_mid}' != strategy market_id '{row.market_id}' "
                f"(pair {row.pair_key})"
            )
        rr_phase = rr["phase"]
        if rr_phase != row.decision_phase:
            mismatches.append(
                f"research_run {row.research_id} phase "
                f"'{rr_phase}' != strategy decision_phase '{row.decision_phase}' "
                f"(pair {row.pair_key})"
            )
    return mismatches


def _detect_missing_research_runs(
    conn: sqlite3.Connection,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
) -> list[str]:
    """Detect strategy pairs whose research_id has no research_runs row.

    These pairs are silently dropped by the INNER JOIN in :func:`load_paired_rows`.
    Returns a list of missing research_run descriptions.  An empty list means
    all paired strategies have matching research_runs entries.
    """
    rows = conn.execute(
        """
        SELECT DISTINCT l.research_id, l.market_id, l.decision_phase
        FROM strategies l
        JOIN strategies s
            ON l.market_id = s.market_id
            AND l.decision_phase = s.decision_phase
            AND l.research_id = s.research_id
            AND l.market_snapshot_id = s.market_snapshot_id
        JOIN strategy_definitions sdl ON l.strategy_definition_id = sdl.id
        JOIN strategy_definitions sds ON s.strategy_definition_id = sds.id
        WHERE sdl.strategy_key = ? AND sdl.version = ?
          AND sds.strategy_key = ? AND sds.version = ?
          AND l.decision_phase IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM research_runs r WHERE r.id = l.research_id
          )
        """,
        (strategy_key, baseline_version, strategy_key, candidate_version),
    ).fetchall()
    return [
        f"research_run {row['research_id']} missing "
        f"(pair: market {row['market_id']}, phase {row['decision_phase']})"
        for row in rows
    ]


def _validate_resolved_outcome_consistency(
    conn: sqlite3.Connection,
    paired_rows: list[PairRow],
) -> None:
    """Validate that baseline/shadow/resolution winning outcomes agree.

    For each pair, ``strategy_results.winning_outcome`` for both baseline and
    shadow, plus ``market_resolutions.winning_outcome``, must be identical.
    If any differ, raise ``ValueError`` (fail-closed).
    """
    for row in paired_rows:
        lr = conn.execute(
            "SELECT market_id, winning_outcome FROM strategy_results WHERE strategy_id = ?",
            (row.baseline_strategy_id,),
        ).fetchone()
        sr = conn.execute(
            "SELECT market_id, winning_outcome FROM strategy_results WHERE strategy_id = ?",
            (row.shadow_strategy_id,),
        ).fetchone()
        mr = conn.execute(
            "SELECT winning_outcome FROM market_resolutions WHERE market_id = ?",
            (row.market_id,),
        ).fetchone()

        if lr is None or sr is None or mr is None:
            raise ValueError(
                f"Missing strategy_results or market_resolutions for pair {row.pair_key}"
            )

        lr_mid = lr["market_id"]
        sr_mid = sr["market_id"]
        lr_wo = lr["winning_outcome"]
        sr_wo = sr["winning_outcome"]
        mr_wo = mr["winning_outcome"]

        # Validate market_id consistency between baseline and shadow results
        if lr_mid != row.market_id or sr_mid != row.market_id:
            raise ValueError(
                f"pair market_id mismatch for {row.pair_key}: "
                f"baseline result market_id='{lr_mid}', "
                f"shadow result market_id='{sr_mid}', "
                f"strategy market_id='{row.market_id}'"
            )

        # Validate winning_outcome consistency
        if (
            lr_wo != sr_wo
            or lr_wo != mr_wo
        ):
            raise ValueError(
                f"pair winning_outcome mismatch for {row.pair_key}: "
                f"baseline='{lr_wo}', "
                f"shadow='{sr_wo}', "
                f"resolution='{mr_wo}'"
            )


def load_paired_rows(
    conn: sqlite3.Connection,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
) -> tuple[list[PairRow], int, int]:
    """Load paired rows from the DB.

    Returns (paired_rows, unpaired_baseline_count, unpaired_shadow_count).
    """
    # Find baseline and shadow definition IDs
    baseline_def = conn.execute(
        """
        SELECT id, lifecycle FROM strategy_definitions
        WHERE strategy_key = ? AND version = ?
        """,
        (strategy_key, baseline_version),
    ).fetchone()
    shadow_def = conn.execute(
        """
        SELECT id, lifecycle FROM strategy_definitions
        WHERE strategy_key = ? AND version = ?
        """,
        (strategy_key, candidate_version),
    ).fetchone()

    if baseline_def is None:
        raise LookupError(
            f"baseline strategy definition not found: {strategy_key}/{baseline_version}"
        )
    if shadow_def is None:
        raise LookupError(
            f"shadow strategy definition not found: {strategy_key}/{candidate_version}"
        )

    baseline_def_id = int(baseline_def["id"])
    shadow_def_id = int(shadow_def["id"])

    # Validate lifecycle: baseline must be 'live', candidate must be 'shadow' or 'paper'
    baseline_lifecycle = baseline_def["lifecycle"]
    candidate_lifecycle = shadow_def["lifecycle"]
    if baseline_lifecycle != "live":
        raise ValueError(
            f"Baseline strategy lifecycle must be 'live', got '{baseline_lifecycle}'"
        )
    if candidate_lifecycle not in ("shadow", "paper"):
        raise ValueError(
            f"Candidate strategy lifecycle must be 'shadow' or 'paper', got '{candidate_lifecycle}'"
        )

    # Query for paired rows — same market_id, decision_phase, research_id, market_snapshot_id
    # This ensures research/market/phase consistency across the same authoritative snapshot
    paired_sql = """
        SELECT
            l.id AS baseline_strategy_id,
            s.id AS shadow_strategy_id,
            l.market_id,
            l.decision_phase,
            l.research_id,
            l.market_snapshot_id,
            m.league,
            lr.decision_hit AS baseline_hit,
            sr.decision_hit AS shadow_hit,
            lr.decision_return_per_share AS baseline_return,
            sr.decision_return_per_share AS shadow_return,
            lr.payload_json AS baseline_result_payload,
            sr.payload_json AS shadow_result_payload,
            lr.execution_status AS baseline_exec_status,
            sr.execution_status AS shadow_exec_status,
            lr.realized_pnl AS baseline_realized_pnl,
            lr.executed_cost AS baseline_executed_cost,
            l.payload_json AS baseline_payload,
            s.payload_json AS shadow_payload,
            l.created_at AS baseline_created_at,
            lr.resolved_at AS resolved_at
        FROM strategies l
        JOIN strategies s
            ON l.market_id = s.market_id
            AND l.decision_phase = s.decision_phase
            AND l.research_id = s.research_id
            AND l.market_snapshot_id = s.market_snapshot_id
            AND l.strategy_definition_id = ?
            AND s.strategy_definition_id = ?
        JOIN research_runs r ON l.research_id = r.id
        JOIN markets m ON l.market_id = m.market_id
        JOIN strategy_results lr ON lr.strategy_id = l.id
        JOIN strategy_results sr ON sr.strategy_id = s.id
        JOIN market_resolutions mr ON mr.market_id = l.market_id
        WHERE l.decision_phase IS NOT NULL
        ORDER BY l.created_at, l.market_id
    """

    raw_rows = conn.execute(
        paired_sql, (baseline_def_id, shadow_def_id)
    ).fetchall()

    paired: list[PairRow] = []
    for row in raw_rows:
        # Decode risk_budget_multiplier from payload
        baseline_payload = json.loads(row["baseline_payload"])
        shadow_payload = json.loads(row["shadow_payload"])
        baseline_rbm = Decimal(
            str(baseline_payload.get("risk_budget_multiplier", "1"))
        )
        shadow_rbm = Decimal(
            str(shadow_payload.get("risk_budget_multiplier", "1"))
        )

        pair_key = (
            f"{strategy_key}:{row['market_id']}:"
            f"{row['decision_phase']}:{row['research_id']}:{row['market_snapshot_id']}"
        )

        pnl_value: Decimal | None = None
        if row["baseline_realized_pnl"] is not None:
            pnl_value = Decimal(str(row["baseline_realized_pnl"]))

        cost_value: Decimal | None = None
        if row["baseline_executed_cost"] is not None:
            cost_value = Decimal(str(row["baseline_executed_cost"]))

        baseline_semantics = infer_writer_semantics(
            row["baseline_result_payload"]
        )
        shadow_semantics = infer_writer_semantics(
            row["shadow_result_payload"]
        )
        baseline_limit = baseline_payload.get("limit_price")
        shadow_limit = shadow_payload.get("limit_price")
        baseline_return = Decimal(str(row["baseline_return"]))
        shadow_return = Decimal(str(row["shadow_return"]))
        paired.append(
            PairRow(
                pair_key=pair_key,
                market_id=row["market_id"],
                decision_phase=row["decision_phase"],
                research_id=row["research_id"],
                market_snapshot_id=int(row["market_snapshot_id"]),
                league=row["league"],
                baseline_strategy_id=row["baseline_strategy_id"],
                shadow_strategy_id=row["shadow_strategy_id"],
                baseline_decision_hit=int(row["baseline_hit"]),
                shadow_decision_hit=int(row["shadow_hit"]),
                baseline_decision_return=baseline_return,
                shadow_decision_return=shadow_return,
                baseline_writer_semantics=baseline_semantics,
                shadow_writer_semantics=shadow_semantics,
                baseline_decision_return_normalized=normalized_net_return(
                    hit=int(row["baseline_hit"]),
                    limit_price=(
                        None if baseline_limit is None
                        else Decimal(str(baseline_limit))
                    ),
                    as_recorded=baseline_return,
                    semantics=baseline_semantics,
                ),
                shadow_decision_return_normalized=normalized_net_return(
                    hit=int(row["shadow_hit"]),
                    limit_price=(
                        None if shadow_limit is None
                        else Decimal(str(shadow_limit))
                    ),
                    as_recorded=shadow_return,
                    semantics=shadow_semantics,
                ),
                baseline_execution_status=row["baseline_exec_status"],
                shadow_execution_status=row["shadow_exec_status"],
                baseline_realized_pnl=pnl_value,
                baseline_executed_cost=cost_value,
                baseline_risk_budget_multiplier=baseline_rbm,
                shadow_risk_budget_multiplier=shadow_rbm,
                created_at=row["baseline_created_at"],
                resolved_at=row["resolved_at"],
            )
        )

    # Count unpaired baseline rows
    unpaired_baseline = conn.execute(
        """
        SELECT COUNT(DISTINCT l.id) AS cnt
        FROM strategies l
        JOIN strategy_results lr ON lr.strategy_id = l.id
        JOIN market_resolutions mr ON mr.market_id = l.market_id
        WHERE l.strategy_definition_id = ?
          AND l.decision_phase IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM strategies s
              JOIN strategy_results sr ON sr.strategy_id = s.id
              WHERE s.market_id = l.market_id
                AND s.decision_phase = l.decision_phase
                AND s.research_id = l.research_id
                AND s.market_snapshot_id = l.market_snapshot_id
                AND s.strategy_definition_id = ?
          )
        """,
        (baseline_def_id, shadow_def_id),
    ).fetchone()["cnt"]

    unpaired_shadow = conn.execute(
        """
        SELECT COUNT(DISTINCT s.id) AS cnt
        FROM strategies s
        JOIN strategy_results sr ON sr.strategy_id = s.id
        JOIN market_resolutions mr ON mr.market_id = s.market_id
        WHERE s.strategy_definition_id = ?
          AND s.decision_phase IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM strategies l
              JOIN strategy_results lr ON lr.strategy_id = l.id
              WHERE l.market_id = s.market_id
                AND l.decision_phase = s.decision_phase
                AND l.research_id = s.research_id
                AND l.market_snapshot_id = s.market_snapshot_id
                AND l.strategy_definition_id = ?
          )
        """,
        (shadow_def_id, baseline_def_id),
    ).fetchone()["cnt"]

    return paired, int(unpaired_baseline), int(unpaired_shadow)


def compute_group_metrics(rows: list[PairRow]) -> GroupMetrics | None:
    """Compute metrics for a group of paired rows.

    Coverage semantics:
    - execution_status represents fills/cash execution, not recommendation/block state
    - We do not fabricate coverage rate from execution status
    - Coverage is marked as unavailable (None) since we lack authoritative decision source
    """
    if not rows:
        return None

    # Return-caliber fail-closed split (issue #389): a pair is valid for net
    # statistics only if BOTH sides have a non-None normalized net return.
    # Invalid pairs are excluded from every statistic and the denominator —
    # never silently substituted with their as-recorded (possibly payout)
    # values, which would recreate the mixed-writer artifact.
    valid_rows: list[PairRow] = []
    invalid_reasons: dict[str, int] = {}
    for r in rows:
        if (
            r.baseline_decision_return_normalized is not None
            and r.shadow_decision_return_normalized is not None
        ):
            valid_rows.append(r)
            continue
        if r.baseline_writer_semantics == WRITER_CONFLICT or (
            r.shadow_writer_semantics == WRITER_CONFLICT
        ):
            key = "conflict_provenance"
        elif r.baseline_writer_semantics == WRITER_UNKNOWN or (
            r.shadow_writer_semantics == WRITER_UNKNOWN
        ):
            key = "unknown_semantics"
        else:
            key = "missing_or_invalid_limit_price"
        invalid_reasons[key] = invalid_reasons.get(key, 0) + 1

    caliber_total = len(rows)
    caliber_valid = len(valid_rows)
    if not valid_rows:
        # No comparable pairs at all: report the invalid cohort without
        # fabricating statistics (n=0 denominators would divide by zero).
        return GroupMetrics(
            sample_count=0,
            baseline_hit_rate=0.0,
            shadow_hit_rate=0.0,
            delta_hit_rate=0.0,
            baseline_cumulative_return=0.0,
            shadow_cumulative_return=0.0,
            delta_cumulative_return=0.0,
            baseline_mean_return=0.0,
            shadow_mean_return=0.0,
            delta_mean_return=0.0,
            baseline_median_return=None,
            shadow_median_return=None,
            delta_median_return=None,
            baseline_max_drawdown=0.0,
            shadow_max_drawdown=0.0,
            delta_max_drawdown=0.0,
            caliber_total=caliber_total,
            caliber_valid=0,
            caliber_invalid=caliber_total,
            caliber_invalid_reasons=tuple(
                f"{k}:{v}" for k, v in sorted(invalid_reasons.items())
            ),
            caliber_coverage=0.0,
            coverage_rate=None,
            no_trade_rate=None,
            metrics_status="unavailable",
        )

    rows = valid_rows
    n = len(rows)
    baseline_hits = sum(r.baseline_decision_hit for r in rows)
    shadow_hits = sum(r.shadow_decision_hit for r in rows)
    baseline_hit_rate = baseline_hits / n
    shadow_hit_rate = shadow_hits / n

    baseline_returns = [
        r.baseline_decision_return_normalized for r in rows
    ]
    shadow_returns = [
        r.shadow_decision_return_normalized for r in rows
    ]

    baseline_cum = float(sum(baseline_returns))
    shadow_cum = float(sum(shadow_returns))

    # Mean
    baseline_mean = float(sum(Decimal(str(r)) for r in baseline_returns) / Decimal(n))
    shadow_mean = float(sum(Decimal(str(r)) for r in shadow_returns) / Decimal(n))

    # Median
    baseline_median = _median(baseline_returns)
    shadow_median = _median(shadow_returns)

    baseline_dd = float(_max_drawdown(baseline_returns))
    shadow_dd = float(_max_drawdown(shadow_returns))

    # Coverage/no-trade: execution_status represents fills/cash execution, not
    # recommendation/block state. We do NOT compute coverage from execution_status
    # because there is no authoritative persistent decision/recommendation source.
    # These metrics are marked as unavailable (None).
    coverage_rate: float | None = None
    no_trade_rate: float | None = None

    return GroupMetrics(
        sample_count=n,
        baseline_hit_rate=baseline_hit_rate,
        shadow_hit_rate=shadow_hit_rate,
        delta_hit_rate=shadow_hit_rate - baseline_hit_rate,
        baseline_cumulative_return=baseline_cum,
        shadow_cumulative_return=shadow_cum,
        delta_cumulative_return=shadow_cum - baseline_cum,
        baseline_mean_return=baseline_mean,
        shadow_mean_return=shadow_mean,
        delta_mean_return=shadow_mean - baseline_mean,
        baseline_median_return=(
            None if baseline_median is None else float(baseline_median)
        ),
        shadow_median_return=(
            None if shadow_median is None else float(shadow_median)
        ),
        delta_median_return=(
            None
            if baseline_median is None or shadow_median is None
            else float(shadow_median - baseline_median)
        ),
        baseline_max_drawdown=baseline_dd,
        shadow_max_drawdown=shadow_dd,
        delta_max_drawdown=shadow_dd - baseline_dd,
        caliber_total=caliber_total,
        caliber_valid=caliber_valid,
        caliber_invalid=caliber_total - caliber_valid,
        caliber_invalid_reasons=tuple(
            f"{k}:{v}" for k, v in sorted(invalid_reasons.items())
        ),
        caliber_coverage=(caliber_valid / caliber_total) if caliber_total else None,
        coverage_rate=coverage_rate,
        no_trade_rate=no_trade_rate,
    )


def compute_actual_execution(rows: list[PairRow]) -> ActualExecutionMetrics:
    """Compute realized live execution metrics from paired baseline rows."""
    executed = [
        r for r in rows
        if r.baseline_execution_status == "executed"
        and r.baseline_realized_pnl is not None
    ]
    total_pnl = float(
        sum((r.baseline_realized_pnl or Decimal("0")) for r in executed)
    )
    # Aggregate executed_cost from DB if available
    costs = [r.baseline_executed_cost for r in executed if r.baseline_executed_cost is not None]
    total_cost = float(sum(costs)) if costs else 0.0
    cost_available = len(costs) == len(executed)
    roi = total_pnl / total_cost if cost_available and total_cost > 0 else None
    return ActualExecutionMetrics(
        baseline_executed_samples=len(executed),
        baseline_total_cost=total_cost,
        baseline_total_pnl=total_pnl,
        baseline_roi=roi,
        cost_available=cost_available,
    )


def evaluate_paired(
    db_path: str | Path,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
    *,
    baseline_eval: EvalEvidence | None = None,
    candidate_eval: EvalEvidence | None = None,
    researchbench_metrics: dict[str, Any] | None = None,
) -> PairedEvaluationResult:
    """Run a full paired evaluation.

    This is the main entry point. It queries the DB, computes paired metrics,
    and returns a structured result. It performs no writes.

    All DB reads happen inside a single read-only transaction so the
    report is built from one consistent snapshot.

    Args:
        db_path: Path to the SQLite database.
        strategy_key: Strategy key (e.g. 'football_1x2_bounded_loss').
        baseline_version: Baseline (live) version string (e.g. '1.1.1').
        candidate_version: Candidate (shadow) version string (e.g. '1.2.0').
        baseline_eval: Optional Eval evidence for the baseline.
        candidate_eval: Optional Eval evidence for the candidate.
        researchbench_metrics: Optional ResearchBench/VetoBench metrics.

    Returns:
        PairedEvaluationResult with all metrics and subgroups.
    """
    # Open DB in read-only mode with query_only pragma
    db_path_str = str(Path(db_path).resolve())
    if not Path(db_path_str).exists():
        raise FileNotFoundError(f"Database not found: {db_path_str}")
    conn = sqlite3.connect(f"file:{db_path_str}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        # All reads in one transaction for snapshot consistency
        conn.execute("BEGIN")
        paired_rows, unpaired_b, unpaired_s = load_paired_rows(
            conn, strategy_key, baseline_version, candidate_version
        )

        # Fail-closed: detect duplicate pair identities
        _detect_duplicate_pairs(paired_rows)

        # Validate research_run market/phase lineage and EXCLUDE mismatched
        # pairs from metrics computation.  A pair whose research_run market_id
        # or phase differs from the strategy record is corrupted evidence —
        # it must not participate in sample counts, returns, or drawdown.
        lineage_mismatches = _validate_research_lineage(conn, paired_rows)
        missing_research = _detect_missing_research_runs(
            conn, strategy_key, baseline_version, candidate_version,
        )
        lineage_integrity_ok = not lineage_mismatches and not missing_research
        mismatched_keys: set[str] = set()
        for mismatch in lineage_mismatches:
            # Each mismatch string contains the pair_key in parentheses
            # Extract it to identify which pair to exclude
            if "(pair " in mismatch:
                # pair_key is between "(pair " and ")"
                start = mismatch.index("(pair ") + len("(pair ")
                end = mismatch.index(")", start)
                mismatched_keys.add(mismatch[start:end])

        if mismatched_keys:
            paired_rows = [
                r for r in paired_rows if r.pair_key not in mismatched_keys
            ]

        # Validate resolved-outcome consistency (fail-closed).
        # All of lr.winning_outcome, sr.winning_outcome, mr.winning_outcome
        # must agree for each pair.
        _validate_resolved_outcome_consistency(conn, paired_rows)

        conn.execute("COMMIT")
    finally:
        conn.close()

    overall = compute_group_metrics(paired_rows)
    if overall is None:
        overall = _empty_group_metrics()

    # Subgroups
    t24_rows = [r for r in paired_rows if r.decision_phase == "T24"]
    t2_rows = [r for r in paired_rows if r.decision_phase == "T2"]
    # Strong vs standard: strong has risk_budget_multiplier >= 1.0
    strong_rows = [
        r for r in paired_rows
        if r.shadow_risk_budget_multiplier >= Decimal("1")
    ]
    standard_rows = [
        r for r in paired_rows
        if r.shadow_risk_budget_multiplier < Decimal("1")
    ]

    subgroup_t24 = compute_group_metrics(t24_rows)
    subgroup_t2 = compute_group_metrics(t2_rows)
    subgroup_strong = compute_group_metrics(strong_rows)
    subgroup_standard = compute_group_metrics(standard_rows)

    # League subgroups — only report when sample size is reportable (>=5)
    league_groups: dict[str, list[PairRow]] = {}
    for row in paired_rows:
        league_groups.setdefault(row.league, []).append(row)
    subgroup_leagues: dict[str, GroupMetrics] = {}
    for league, league_rows in sorted(league_groups.items()):
        if len(league_rows) >= 5:
            metrics = compute_group_metrics(league_rows)
            if metrics is not None:
                subgroup_leagues[league] = metrics

    actual_exec = compute_actual_execution(paired_rows)

    confidence_tier = sample_confidence_tier(len(paired_rows))

    # Sample window metadata
    sample_window_start: str | None = None
    sample_window_end: str | None = None
    if paired_rows:
        created_at_values = [r.created_at for r in paired_rows if r.created_at]
        resolved_at_values = [r.resolved_at for r in paired_rows if r.resolved_at]
        if created_at_values:
            sample_window_start = min(created_at_values)
        if resolved_at_values:
            sample_window_end = max(resolved_at_values)

    evidence_gaps: list[str] = []
    if candidate_eval is None:
        evidence_gaps.append("candidate_eval_missing")
    if baseline_eval is None:
        evidence_gaps.append("baseline_eval_missing")
    if researchbench_metrics is None:
        evidence_gaps.append("researchbench_metrics_unavailable")
    evidence_gaps.append("clv_status: unavailable/not_authoritative")
    if confidence_tier == INSUFFICIENT:
        evidence_gaps.append("paired_sample_count_insufficient")
    if not actual_exec.cost_available:
        evidence_gaps.append("execution_cost_unavailable")
    # Coverage metric unavailable: no authoritative recommendation/decision source
    evidence_gaps.append(
        "coverage_metric_unavailable: authoritative recommendation/decision source not persisted"
    )
    # Report any lineage mismatches discovered
    for mismatch in lineage_mismatches:
        evidence_gaps.append(f"research_lineage_mismatch: {mismatch}")
    # Report any missing research_runs (silently dropped by INNER JOIN)
    for missing in missing_research:
        evidence_gaps.append(f"research_lineage_missing: {missing}")
    # Return-caliber completeness (issue #389 fail-closed): any invalid pair
    # must be visible to gate consumers — the caliber check in the paired
    # promotion gate HOLDs on incomplete caliber.
    if overall.caliber_invalid > 0:
        evidence_gaps.append(
            "return_caliber_incomplete: "
            f"{overall.caliber_invalid}/{overall.caliber_total} "
            "pairs excluded from net statistics ("
            + ", ".join(overall.caliber_invalid_reasons)
            + ")"
        )

    return PairedEvaluationResult(
        strategy_key=strategy_key,
        baseline_version=baseline_version,
        candidate_version=candidate_version,
        pair_count=len(paired_rows),
        unpaired_baseline_count=unpaired_b,
        unpaired_shadow_count=unpaired_s,
        overall=overall,
        actual_execution=actual_exec,
        subgroup_t24=subgroup_t24,
        subgroup_t2=subgroup_t2,
        subgroup_strong=subgroup_strong,
        subgroup_standard=subgroup_standard,
        subgroup_leagues=subgroup_leagues,
        confidence_tier=confidence_tier,
        evidence_gaps=evidence_gaps,
        sample_window_start=sample_window_start,
        sample_window_end=sample_window_end,
        pair_keys=sorted([r.pair_key for r in paired_rows]),
        lineage_integrity_ok=lineage_integrity_ok,
    )


def build_evidence_bundle(
    evaluation: PairedEvaluationResult,
    paired_rows: list[PairRow] | None = None,
    *,
    baseline_eval: EvalEvidence | None = None,
    candidate_eval: EvalEvidence | None = None,
    researchbench_metrics: dict[str, Any] | None = None,
) -> PairedEvidenceBundle:
    """Build an evidence bundle binding paired metrics with Eval/ResearchBench.

    Args:
        evaluation: The paired evaluation result (includes pair_keys).
        paired_rows: Optional list of paired rows. If provided, pair_keys are
            derived from them; otherwise, ``evaluation.pair_keys`` is used.
        baseline_eval: Optional Eval evidence for the baseline.
        candidate_eval: Optional Eval evidence for the candidate.
        researchbench_metrics: Optional ResearchBench/VetoBench metrics.

    Returns:
        PairedEvidenceBundle with all evidence bound together.
    """
    evidence_gaps = list(evaluation.evidence_gaps)

    # Validate Eval evidence version/provenance binding
    if candidate_eval is not None:
        if _eval_version_matches(candidate_eval, evaluation.strategy_key, evaluation.candidate_version):
            evidence_gaps.append("candidate_eval_bound")
        else:
            evidence_gaps.append("candidate_eval_provenance_mismatch")
    else:
        evidence_gaps.append("candidate_eval_missing")

    if baseline_eval is not None:
        if _eval_version_matches(baseline_eval, evaluation.strategy_key, evaluation.baseline_version):
            evidence_gaps.append("baseline_eval_bound")
        else:
            evidence_gaps.append("baseline_eval_provenance_mismatch")
    else:
        evidence_gaps.append("baseline_eval_missing")

    if researchbench_metrics is None:
        evidence_gaps.append("researchbench_vetobench_unavailable")
    elif not _researchbench_provenance_ok(researchbench_metrics, evaluation.strategy_key, evaluation.candidate_version):
        evidence_gaps.append("researchbench_provenance_mismatch")
    elif researchbench_metrics.get("_global"):
        evidence_gaps.append("researchbench_global")
    else:
        evidence_gaps.append("researchbench_bound")

    # Deduplicate
    evidence_gaps = list(dict.fromkeys(evidence_gaps))

    # Extract deterministic pair_keys: prefer evaluation.pair_keys (single
    # read snapshot), fall back to paired_rows for backward compatibility.
    if paired_rows is not None:
        pair_keys = sorted([r.pair_key for r in paired_rows])
    else:
        pair_keys = list(evaluation.pair_keys)

    return PairedEvidenceBundle(
        baseline_strategy_version=evaluation.baseline_version,
        candidate_strategy_version=evaluation.candidate_version,
        pair_count=evaluation.pair_count,
        pair_keys=pair_keys,
        paired_metrics=evaluation,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        researchbench_metrics=researchbench_metrics,
        evidence_gaps=evidence_gaps,
        clv_status="unavailable/not_authoritative",
    )


# ── Helpers ──────────────────────────────────────────────────────────────


def _median(values: list[Decimal] | list[float]) -> Decimal | None:
    if not values:
        return None
    sorted_vals = sorted(Decimal(str(v)) for v in values)
    n = len(sorted_vals)
    if n % 2 == 1:
        return sorted_vals[n // 2]
    return (sorted_vals[n // 2 - 1] + sorted_vals[n // 2]) / Decimal("2")


def _max_drawdown(returns: list[Decimal] | list[float]) -> Decimal:
    """Compute maximum drawdown on a cumulative return sequence."""
    equity = Decimal("0")
    peak = Decimal("0")
    maximum = Decimal("0")
    for r in returns:
        equity += Decimal(str(r))
        peak = max(peak, equity)
        maximum = max(maximum, peak - equity)
    return maximum


# ── Shared canonical report producer (R7 P0-1) ────────────────────────────


def produce_canonical_paired_report(
    db_path: str | Path,
    config_path: str | Path,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
) -> dict[str, Any]:
    """Produce the canonical #40 paired-eval report.

    This is the authoritative report producer used by both:
    - The human review pipeline (run_conformance_pipeline.py)
    - The freshness check at promotion time (_run_fresh_canonical_evaluation)

    Produces baseline/candidate conformance Eval artifacts, collects
    ResearchBench/VetoBench metrics, and returns a full report dict with
    evidence_bundle and promotion_gate.

    Args:
        db_path: Path to the SQLite database.
        config_path: Path to config.toml.
        strategy_key: Strategy key.
        baseline_version: Baseline version string.
        candidate_version: Candidate version string.

    Returns:
        Dict with "evidence_bundle" and "promotion_gate" keys.
    """
    import tempfile
    PromotionError = _get_promotion_error()

    db_path = Path(db_path)
    config_path_str = str(config_path)

    # 1. Produce baseline conformance eval artifact
    baseline_artifact = produce_candidate_eval_run(
        db_path, strategy_key, baseline_version,
        config_path=config_path_str,
    )
    if baseline_artifact is None:
        raise PromotionError(
            f"cannot produce baseline conformance eval for "
            f"{strategy_key}/{baseline_version}"
        )

    # 2. Produce candidate conformance eval artifact
    candidate_artifact = produce_candidate_eval_run(
        db_path, strategy_key, candidate_version,
        config_path=config_path_str,
    )
    if candidate_artifact is None:
        raise PromotionError(
            f"cannot produce candidate conformance eval for "
            f"{strategy_key}/{candidate_version}"
        )

    # 3. Write artifacts to temp files and load into EvalEvidence objects
    # Import load_eval_evidence here to avoid circular dependency
    from trader.promotion_gate import load_eval_evidence
    tmp_dir = Path(tempfile.mkdtemp(prefix="canonical-report-"))
    try:
        baseline_eval_path = tmp_dir / "baseline-eval.json"
        candidate_eval_path = tmp_dir / "candidate-eval.json"
        baseline_eval_path.write_text(
            json.dumps(baseline_artifact, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        candidate_eval_path.write_text(
            json.dumps(candidate_artifact, indent=2, sort_keys=True),
            encoding="utf-8",
        )

        baseline_eval = load_eval_evidence(baseline_eval_path)
        candidate_eval = load_eval_evidence(candidate_eval_path)
    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # 4. Collect ResearchBench/VetoBench metrics bound to candidate (R7 P0-2)
    rb_metrics = _collect_research_bench_for_version(
        strategy_key, candidate_version
    )

    # 5. Run paired evaluation with eval evidence + RB metrics
    fresh_eval = evaluate_paired(
        db_path,
        strategy_key,
        baseline_version,
        candidate_version,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        researchbench_metrics=rb_metrics,
    )
    fresh_bundle = build_evidence_bundle(
        fresh_eval,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
        researchbench_metrics=rb_metrics,
    )
    # Import here to avoid circular dependency
    from trader.paired_promotion_gate import evaluate_paired_promotion_gate
    fresh_gate = evaluate_paired_promotion_gate(
        fresh_eval,
        baseline_eval=baseline_eval,
        candidate_eval=candidate_eval,
    )
    return {
        "evidence_bundle": fresh_bundle.to_dict(),
        "promotion_gate": fresh_gate.to_dict(),
    }


# ── ResearchBench version-bound collector (R7 P0-2) ─────────────────────


def _collect_research_bench_for_version(
    strategy_key: str,
    version: str,
) -> dict[str, Any] | None:
    """Collect ResearchBench/VetoBench metrics as global safety evidence.

    R8 P0: ResearchBench artifacts are global research outputs (per-market,
    not per-strategy-version).  They are correctly treated as global safety
    evidence, not candidate-version provenance.

    The metrics are stamped with ``_global: True`` so that
    ``_researchbench_provenance_ok()`` recognises them as global evidence.

    The material RB state — silver_count, review_count, pending_judge_cases,
    and silver_items content fingerprints — is preserved for stale-review
    detection via the normalized evidence hash.

    Args:
        strategy_key: Strategy key (unused for global RB, kept for API compat).
        version: Version string (unused for global RB, kept for API compat).

    Returns:
        Dict with RB metrics including ``_global: True``, or None
        if RESEARCH_BENCH_DIR does not exist.
    """
    from trader.evolution_evidence import _collect_research_bench

    base_metrics = _collect_research_bench()
    if not base_metrics:
        return None

    # R8 P0: Mark as global safety evidence (not fake version binding)
    base_metrics["_global"] = True
    return base_metrics


# ── Helper functions ─────────────────────────────────────────────────────


def _empty_group_metrics() -> GroupMetrics:
    return GroupMetrics(
        sample_count=0,
        baseline_hit_rate=0.0,
        shadow_hit_rate=0.0,
        delta_hit_rate=0.0,
        baseline_cumulative_return=0.0,
        shadow_cumulative_return=0.0,
        delta_cumulative_return=0.0,
        baseline_mean_return=None,
        shadow_mean_return=None,
        delta_mean_return=None,
        baseline_median_return=None,
        shadow_median_return=None,
        delta_median_return=None,
        baseline_max_drawdown=0.0,
        shadow_max_drawdown=0.0,
        delta_max_drawdown=0.0,
        coverage_rate=None,
        no_trade_rate=None,
        caliber_total=0,
        caliber_valid=0,
        caliber_invalid=0,
        caliber_invalid_reasons=(),
        caliber_coverage=None,
        metrics_status="unavailable",
    )


def _eval_version_matches(
    eval_evidence: EvalEvidence,
    expected_strategy_key: str,
    expected_version: str,
) -> bool:
    """Check if Eval evidence is bound to the correct strategy version.

    Eval evidence must include ``strategy_key`` and ``version`` fields that
    match the expected baseline/candidate.  Unbound Eval (no version info)
    returns False so the promotion gate holds.
    """
    if eval_evidence.strategy_key is None or eval_evidence.version is None:
        return False
    return (
        eval_evidence.strategy_key == expected_strategy_key
        and eval_evidence.version == expected_version
    )


def _researchbench_provenance_ok(
    metrics: dict[str, Any],
    expected_strategy_key: str,
    expected_version: str,
) -> bool:
    """Check if ResearchBench/VetoBench metrics are properly attributed.

    RB artifacts are global research evidence (not per-strategy-version).
    If the metrics carry ``_global: True``, they are treated as global
    safety evidence and pass provenance validation.

    If version-specific fields are present (``strategy_key``/``version``),
    they must match the expected values.

    If provenance keys are absent and the metrics are not marked global,
    the metrics are considered unbound → False.
    """
    # Global safety evidence (R8 P0): RB is explicitly global
    if metrics.get("_global"):
        return True
    # Version-bound evidence: must match
    rb_strategy_key = metrics.get("strategy_key")
    rb_version = metrics.get("version")
    if rb_strategy_key is None or rb_version is None:
        return False
    return (
        str(rb_strategy_key) == expected_strategy_key
        and str(rb_version) == expected_version
    )
