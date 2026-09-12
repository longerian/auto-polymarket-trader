"""Issue #110 Phase E: promotion dashboard metrics v2.

Promotion evaluation is upgraded from "30 samples + 60% hit-rate" to
an alpha proof (issue #110 §九):

- Forecast quality: Brier / Log Loss of the AI distribution.
- Market-relative skill: Brier Skill Score and log-loss improvement
  against the decision-time market q on the SAME samples, split into
  aligned / disagreement cohorts, plus realized alpha by forecast-edge
  bucket (do large claimed edges actually pay?).
- Trading quality: net P&L, ROI on staked risk, edge realization
  (realized per-stake return vs planned net edge) and max drawdown.
- 60% hit-rate is demoted to an auxiliary observation; sample
  thresholds gate statistical maturity only.
- History boundary (issue §十一): metrics consume ONLY v2 forecast
  samples that actually carry p_raw/p_calibrated — there is no legacy
  backfill path and historical p̂ is never fabricated.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")
ONE = Decimal("1")
OUTCOMES = ("home", "draw", "away")

#: Forecast-edge bucket boundaries (p_top - q_top of the traded side).
_EDGE_BUCKETS: tuple[tuple[str, Decimal], ...] = (
    ("0.2+", Decimal("0.2")),
    ("0.1-0.2", Decimal("0.1")),
    ("0.05-0.1", Decimal("0.05")),
    ("0-0.05", ZERO),
)


@dataclass(frozen=True)
class ForecastSample:
    """One settled v2 forecast.

    R1 (PR #118 P0-5): ``selected_outcome`` is the DECISION-TIME
    pre-registered selection (frozen in the forecast ledger at Market
    Join, before the result is known). Edge-bucket attribution and
    realized alpha use it — never the ex-post winning outcome.
    """

    market_id: str
    selected_outcome: str
    outcome: str
    p_home: Decimal
    p_draw: Decimal
    p_away: Decimal
    q_home: Decimal
    q_draw: Decimal
    q_away: Decimal

    @property
    def p(self) -> dict[str, Decimal]:
        return {
            "home": self.p_home,
            "draw": self.p_draw,
            "away": self.p_away,
        }

    @property
    def q(self) -> dict[str, Decimal]:
        return {
            "home": self.q_home,
            "draw": self.q_draw,
            "away": self.q_away,
        }


@dataclass(frozen=True)
class TradingRecord:
    """One settled executed-ledger trade."""

    market_id: str
    realized_pnl: Decimal
    planned_net_edge: Decimal
    stake: Decimal


def _brier(probs: dict[str, Decimal], winning: str) -> Decimal:
    return sum(
        (
            (probs[o] - (ONE if o == winning else ZERO)) ** 2
            for o in OUTCOMES
        ),
        ZERO,
    )


def _log_loss(probs: dict[str, Decimal], winning: str) -> Decimal:
    p = max(probs[winning], Decimal("1e-12"))
    return -Decimal(str(math.log(float(p))))


def _dec(value: Decimal, places: str = "0.000001") -> Decimal:
    return value.quantize(Decimal(places))


def _top(probs: dict[str, Decimal]) -> str:
    return max(OUTCOMES, key=lambda o: probs[o])


def _bucket_label(edge: Decimal) -> str:
    return next(
        (name for name, floor in _EDGE_BUCKETS if edge >= floor), "0-0.05"
    )


def brier_skill_report(samples: Sequence[ForecastSample]) -> dict:
    """Forecast quality + market-relative skill + cohorts + buckets."""
    if not samples:
        return {
            "n": 0,
            "brier_ai": None,
            "brier_market": None,
            "brier_skill_score": None,
            "log_loss_ai": None,
            "log_loss_market": None,
            "log_loss_improvement": None,
            "cohorts": {},
            "buckets": {},
        }
    brier_ai = sum((_brier(s.p, s.outcome) for s in samples), ZERO)
    brier_mkt = sum((_brier(s.q, s.outcome) for s in samples), ZERO)
    ll_ai = sum((_log_loss(s.p, s.outcome) for s in samples), ZERO)
    ll_mkt = sum((_log_loss(s.q, s.outcome) for s in samples), ZERO)
    bss = (
        (brier_mkt - brier_ai) / brier_mkt if brier_mkt > ZERO else ZERO
    )
    cohorts: dict[str, dict] = {"aligned": {"n": 0}, "disagreement": {"n": 0}}
    for sample in samples:
        key = "aligned" if _top(sample.p) == _top(sample.q) else "disagreement"
        cohorts[key]["n"] += 1
        for field, value in (
            ("brier_ai", _brier(sample.p, sample.outcome)),
            ("brier_market", _brier(sample.q, sample.outcome)),
        ):
            cohorts[key][field] = cohorts[key].get(field, ZERO) + value
    # R4: head-to-head report is JSON-durable — cohort sums serialize
    for cohort in cohorts.values():
        for field in ("brier_ai", "brier_market"):
            if field in cohort:
                cohort[field] = str(_dec(cohort[field] / cohort["n"]))
    buckets: dict[str, dict] = {}
    for sample in samples:
        # R1 (PR #118 P0-5): pre-registered, decision-time bucket
        # attribution. The claimed edge is p_calibrated[selected] −
        # q_mid[selected] where ``selected`` was frozen BEFORE the
        # result was known — the winning outcome can never influence
        # bucket membership.
        selected = sample.selected_outcome
        edge = sample.p[selected] - sample.q[selected]
        label = _bucket_label(edge)
        bucket = buckets.setdefault(
            label,
            {"n": 0, "realized_alpha": ZERO, "claimed_edge": ZERO,
             "brier_ai": ZERO},
        )
        bucket["n"] += 1
        bucket["claimed_edge"] += edge
        # realized alpha: per-stake realized return of the frozen
        # selection bought at its decision-time price q[selected]
        # (win -> 1 − q, lose -> −q); mean over the samples IN THIS
        # bucket (bucket-local denominator, risk-weighted per stake).
        payoff = ONE if selected == sample.outcome else ZERO
        bucket["realized_alpha"] += payoff - sample.q[selected]
        bucket["brier_ai"] += _brier(sample.p, sample.outcome)
    for bucket in buckets.values():
        bucket_n = bucket["n"]
        bucket["realized_alpha"] = str(_dec(bucket["realized_alpha"] / bucket_n))
        bucket["claimed_edge"] = str(_dec(bucket["claimed_edge"] / bucket_n))
        bucket["brier_ai"] = str(_dec(bucket["brier_ai"] / bucket_n))
    n = len(samples)
    return {
        "n": n,
        "brier_ai": str(_dec(brier_ai / n)),
        "brier_market": str(_dec(brier_mkt / n)),
        "brier_skill_score": str(_dec(bss)),
        "log_loss_ai": str(_dec(ll_ai / n)),
        "log_loss_market": str(_dec(ll_mkt / n)),
        "log_loss_improvement": str(_dec((ll_mkt - ll_ai) / n)),
        "cohorts": cohorts,
        "buckets": buckets,
    }


def trading_quality_report(records: Sequence[TradingRecord]) -> dict:
    """Net P&L / ROI / edge realization / drawdown."""
    if not records:
        return {
            "n": 0,
            "net_pnl": "0",
            "roi": None,
            "edge_realization": None,
            "max_drawdown": "0",
        }
    net = sum((r.realized_pnl for r in records), ZERO)
    stake = sum((r.stake for r in records), ZERO)
    roi = net / stake if stake > ZERO else ZERO
    running = ZERO
    peak = ZERO
    drawdown = ZERO
    for record in records:
        running += record.realized_pnl
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    realized_edge = sum(
        (r.realized_pnl / r.stake - r.planned_net_edge for r in records
         if r.stake > ZERO),
        ZERO,
    ) / len(records)
    return {
        "n": len(records),
        "net_pnl": str(_dec(net, "0.01")),
        "roi": str(_dec(roi)),
        "edge_realization": str(_dec(realized_edge)),
        "max_drawdown": str(_dec(drawdown, "0.01")),
    }


def promotion_report_v2(
    forecast_samples: Sequence[ForecastSample],
    trading_records: Sequence[TradingRecord],
    *,
    min_samples: int = 30,
) -> dict:
    """Promotion dashboard v2 (issue §9.4).

    Sample thresholds gate STATISTICAL MATURITY only — "30 samples"
    is never itself treated as a quality proof, and the 60% hit-rate
    is an auxiliary observation, not a gate.
    """
    skill = brier_skill_report(forecast_samples)
    trading = trading_quality_report(trading_records)
    # Issue #135 Phase 1 (#138 Stage 1): read-only statistical audit
    # block — point estimates + CI/p-value, deterministic fixed seed.
    # Purely additive evidence: it never changes a gate decision by
    # itself, and non-significant results are reported verbatim as
    # ``insufficient evidence`` — never anything readable as GO.
    from trader.stat_audit import promotion_statistical_significance

    significance = promotion_statistical_significance(
        forecast_samples, trading_records
    )
    # R2 (PR #118 P1-1): two clearly-named accuracy rates, never the
    # old ambiguous "is the selected outcome the AI top pick"
    # pseudo-hit-rate.
    n = len(forecast_samples)
    # top-1 FORECAST accuracy: does the model's most likely outcome
    # (deterministic stable tie-break) match the realized outcome?
    top1_hits = sum(1 for s in forecast_samples if _top(s.p) == s.outcome)
    # SELECTED trade hit rate: did the decision-time pre-registered
    # selection (frozen before the result) win?
    selected_hits = sum(
        1 for s in forecast_samples if s.selected_outcome == s.outcome
    )
    top1_rate = _dec(Decimal(top1_hits) / Decimal(n)) if n else None
    selected_rate = (
        _dec(Decimal(selected_hits) / Decimal(n)) if n else None
    )
    return {
        "forecast_quality": {
            "brier": skill["brier_ai"],
            "log_loss": skill["log_loss_ai"],
        },
        "market_relative_skill": {
            "brier_skill_score": skill["brier_skill_score"],
            "log_loss_improvement": skill["log_loss_improvement"],
            "cohorts": skill["cohorts"],
            "edge_buckets": skill["buckets"],
        },
        "statistical_significance": significance,
        "trading_quality": trading,
        "maturity": {
            "samples": len(forecast_samples),
            "sufficient": len(forecast_samples) >= min_samples,
            "min_samples": min_samples,
        },
        # AUXILIARY observations only (issue §9.4: 60% 胜率降为辅助),
        # with the two definitions clearly separated (R2 P1-1)
        "top1_forecast_accuracy": {
            "rate": str(top1_rate) if top1_rate is not None else None,
            "n": n,
            "definition": "_top(p) == outcome",
        },
        "selected_trade_hit_rate": {
            "rate": str(selected_rate) if selected_rate is not None else None,
            "n": n,
            "definition": "selected_outcome == outcome",
        },
    }


_ = Iterable


# ── R4/R5 (PR #118): v1 vs v2 head-to-head over REAL forward data ────────

#: Baseline is EXACTLY the live v1.1.1 bounded-loss definition — older
#: generations/versions (legacy coverage, v1.0.x) are historical dirty
#: data for the A/B promotion question and never enter the report.
HEAD_TO_HEAD_BASELINE = ("football_1x2_bounded_loss", "1.1.1")


def _paper_trading_metrics(rows: Sequence[dict]) -> dict:
    """ONE metric caliber for both paper books.

    Paper net P&L / ROI on staked cost / max drawdown (ordered by
    resolution time) / execution-status distribution. Rows without a
    realized P&L (not executed / fee-incomplete) count toward ``n``
    and the status distribution but never toward P&L — a decision-only
    sample can never masquerade as an executed trade.
    """
    statuses: dict[str, int] = {}
    for row in rows:
        statuses[row["execution_status"]] = (
            statuses.get(row["execution_status"], 0) + 1
        )
    settled = [
        row for row in rows if row.get("realized_pnl") is not None
    ]
    net = sum((Decimal(str(row["realized_pnl"])) for row in settled), ZERO)
    stake = sum(
        (Decimal(str(row["executed_cost"] or "0")) for row in settled),
        ZERO,
    )
    ordered = sorted(
        settled, key=lambda row: str(row["resolved_at"] or "")
    )
    running = ZERO
    peak = ZERO
    drawdown = ZERO
    for row in ordered:
        running += Decimal(str(row["realized_pnl"]))
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    hits = sum(1 for row in rows if row.get("decision_hit"))
    n = len(rows)
    return {
        "n": n,
        "hits": hits,
        "hit_rate": str(_dec(Decimal(hits) / Decimal(n))) if n else None,
        "net_pnl": str(_dec(net, "0.01")),
        "roi": str(_dec(net / stake)) if stake > ZERO else None,
        "max_drawdown": str(_dec(drawdown, "0.01")),
        "execution_statuses": statuses,
    }


def head_to_head_report(
    storage: Any,
    ledgers: Any,
    *,
    now: datetime | None = None,
    min_samples: int = 30,
    regime_boundary: datetime | None = None,
) -> dict:
    """v1.1.1 Paper baseline vs EDGE_SIZED_V2 Paper challenger report.

    R5 (PR #118 P0-2): a promotion-grade head-to-head must compare the
    SAME forward cohort with the SAME metrics.

    - PAIRING: baseline and challenger samples pair by
      ``(market_id, market_snapshot_id, research_lineage_id)`` — the
      R8 (PR #118 P1-1) contract: both books' canonical orders carry
      the SAME frozen research artifact hash, so the triple identifies
      exactly one shared research+snapshot cohort (ONE finalize
      resolves ONE snapshot and threads both into the books). Rows
      whose order payload lacks ``research_lineage_id`` (historical
      dirty rows) NEVER pair — they land in unpaired diagnostics
      only.
    - BASELINE strictly ``football_1x2_bounded_loss`` v1.1.1 (older
      legacy/1.0 rows are dirty history for this question); the
      CHALLENGER is strictly the registered EDGE_SIZED_V2 generation.
    - METRICS: both sides report the same paper caliber — net paper
      P&L / ROI / max drawdown / execution statuses
      (``_paper_trading_metrics``). The v1 decision-only accuracy is
      listed SEPARATELY (``v1_decision_only``) and is never compared
      against v2 P&L.
    - counterfactual layer: coverage + net P&L of the full H/D/A
      opportunity book.
    """
    from datetime import UTC
    from datetime import datetime as _dt

    from trader.strategy_versions import ImplementationGeneration

    generation = ImplementationGeneration.EDGE_SIZED_V2.value
    baseline_key, baseline_version = HEAD_TO_HEAD_BASELINE
    rows = storage.conn.execute(
        """
        SELECT sr.strategy_id, sr.market_id, sr.resolved_at,
               sr.winning_outcome, sr.decision_hit,
               sr.decision_return_per_share, sr.execution_status,
               sr.executed_cost, sr.realized_pnl,
               s.market_snapshot_id AS market_snapshot_id,
               (SELECT json_extract(o.payload_json, '$.research_lineage_id')
                  FROM orders o WHERE o.strategy_id = s.id
                  ORDER BY o.id LIMIT 1) AS research_lineage_id,
               json_extract(s.payload_json, '$.generation') AS generation,
               sd.strategy_key AS definition_key,
               sd.version AS definition_version
        FROM strategy_results sr
        JOIN strategies s ON s.id = sr.strategy_id
        LEFT JOIN strategy_definitions sd
          ON sd.id = s.strategy_definition_id
        """
    ).fetchall()
    row_dicts = [dict(row) for row in rows]
    baseline_rows = [
        row
        for row in row_dicts
        if row["definition_key"] == baseline_key
        and row["definition_version"] == baseline_version
        and row["generation"] is None
    ]
    challenger_rows = [
        row for row in row_dicts if row["generation"] == generation
    ]

    def _cohort(row: dict) -> tuple[str, Any] | None:
        # R8 (P1-1): rows without a persisted research lineage can
        # never pair — dirty history stays in unpaired diagnostics
        if row["research_lineage_id"] is None:
            return None
        return (
            row["market_id"],
            row["market_snapshot_id"],
            row["research_lineage_id"],
        )

    baseline_by_cohort: dict[tuple, list[dict]] = {}
    for row in baseline_rows:
        key = _cohort(row)
        if key is not None:
            baseline_by_cohort.setdefault(key, []).append(row)
    challenger_by_cohort: dict[tuple, list[dict]] = {}
    for row in challenger_rows:
        key = _cohort(row)
        if key is not None:
            challenger_by_cohort.setdefault(key, []).append(row)
    paired = sorted(
        set(baseline_by_cohort) & set(challenger_by_cohort)
    )
    paired_baseline = [
        row for key in paired for row in baseline_by_cohort[key]
    ]
    paired_challenger = [
        row for key in paired for row in challenger_by_cohort[key]
    ]

    settled_forecasts = [
        row
        for row in ledgers.forecast_records()
        if row.get("outcome") is not None
    ]
    # #126 Phase D: additive regime segmentation of the forecast
    # cohorts. Regime A (legacy) data is NEVER deleted or rewritten —
    # it stays archived in its own segment; regime B starts at
    # ``regime_boundary`` (the first T-24 scan after the
    # feature-snapshot wiring flag was flipped by an explicit user
    # ruling) and its cohort counts restart from zero and accumulate
    # anew. ``regime_boundary=None`` (default) keeps every sample in
    # regime A and reports an empty regime B segment — the existing
    # report keys stay computed over ALL samples, unchanged.
    def _regime_of(row: Mapping[str, Any]) -> str:
        if regime_boundary is None:
            return "A"
        try:
            ts = datetime.fromisoformat(str(row.get("decision_ts") or ""))
        except ValueError:
            return "A"
        if ts.tzinfo is None:
            return "A"
        return "B" if ts >= regime_boundary else "A"
    samples = [
        ForecastSample(
            market_id=row["market_id"],
            selected_outcome=row["selected_outcome"],
            outcome=row["outcome"],
            p_home=Decimal(str(row["p_calibrated"]["home"])),
            p_draw=Decimal(str(row["p_calibrated"]["draw"])),
            p_away=Decimal(str(row["p_calibrated"]["away"])),
            q_home=Decimal(str(row["q_mid"]["home"])),
            q_draw=Decimal(str(row["q_mid"]["draw"])),
            q_away=Decimal(str(row["q_mid"]["away"])),
        )
        for row in settled_forecasts
    ]
    trading_records = [
        TradingRecord(
            market_id=row["market_id"],
            realized_pnl=Decimal(str(row["realized_pnl"])),
            planned_net_edge=Decimal(str(row["net_edge"])),
            stake=Decimal(str(row["fill_price"] or row["planned_entry_cost"]))
            * Decimal(str(row["size"])),
        )
        for row in ledgers.executed_records()
        if row.get("realized_pnl") is not None
    ]
    counterfactual_rows = [
        row
        for row in ledgers.counterfactual_records()
        if row.get("settled_pnl") is not None
    ]
    # Issue #135 Phase 1 (#138 Stage 1): paired P&L / ROI significance
    # between the v1.1.1 baseline and EDGE_SIZED_V2 challenger over the
    # SAME forward cohorts. Read-only, deterministic fixed seed;
    # non-significant results surface as ``insufficient evidence``.
    from trader.stat_audit import paired_trading_significance

    # P0-2 (review 5074730772): the paired cohort is the unit — legal
    # no-trade cohorts must NEVER be silently dropped (that would
    # bias the head-to-head toward whichever side trades less, e.g.
    # the edge-gate challenger). Classification per resolved cohort:
    #   - canonical resolved no-trade (``not_executed`` by strategy)
    #     ⇒ P&L 0, stake 0 — kept in the net-P&L comparison; a zero
    #     stake simply never enters the aggregate ROI denominator;
    #   - settled P&L caliber (``executed`` OR complete canonical Paper
    #     settlement: ``paper_settled`` with realized_pnl + cost) ⇒
    #     real realized_pnl / executed_cost;
    #   - unresolved / incomplete / operational failure (fee_incomplete,
    #     incomplete paper_settled with realized_pnl None, missing
    #     cost, …) ⇒ NEVER faked as 0: the cohort is EXCLUDED from the
    #     significance evidence and reported in the diagnostics with
    #     a reason.
    # ChatGPT review 5490157551 P0: classify by data completeness +
    # canonical settlement semantics — the SAME settled-P&L caliber
    # as ``_paper_trading_metrics`` (realized_pnl present ⇒ settled
    # P&L), not a second status authority. Canonical Paper trade
    # settlements carry ``execution_status="paper_settled"`` with
    # realized_pnl / executed_cost / fee_amount all populated and MUST
    # enter the paired evidence like any executed row; incomplete
    # paper_settled rows (realized_pnl None, blocker, missing cost)
    # are excluded with an explicit reason, never faked as zero.
    _CANONICAL_NO_TRADE = {"not_executed"}

    def _cohort_side_stats(
        rows: list[dict],
    ) -> tuple[dict[tuple, list[float]], dict[str, int], set]:
        by_cohort: dict[tuple, list[float]] = {}
        excluded: dict[str, int] = {}
        excluded_keys: set = set()
        for row in rows:
            key = _cohort(row)
            if key is None:
                continue
            status = str(row.get("execution_status") or "")
            resolved = row.get("resolved_at") is not None
            if not resolved:
                excluded["unresolved"] = excluded.get("unresolved", 0) + 1
                excluded_keys.add(key)
                continue
            if status in _CANONICAL_NO_TRADE and row.get("realized_pnl") is None:
                pnl, stake = 0.0, 0.0
            elif (
                row.get("realized_pnl") is not None
                and row.get("executed_cost") is not None
            ):
                # settled P&L caliber: executed OR complete canonical
                # Paper settlement (paper_settled + realized_pnl/cost)
                pnl = float(Decimal(str(row["realized_pnl"])))
                stake = float(Decimal(str(row["executed_cost"])))
            else:
                if status in _CANONICAL_NO_TRADE:
                    reason = "not_executed_missing_settlement"
                elif row.get("realized_pnl") is None:
                    reason = status or "missing_realized_pnl"
                else:
                    reason = f"{status or 'unknown_execution_status'}_missing_cost"
                excluded[reason] = excluded.get(reason, 0) + 1
                excluded_keys.add(key)
                continue
            agg = by_cohort.setdefault(key, [0.0, 0.0])
            agg[0] += pnl
            agg[1] += stake
        return by_cohort, excluded, excluded_keys

    base_side, base_excluded, base_excluded_keys = _cohort_side_stats(
        paired_baseline
    )
    chal_side, chal_excluded, chal_excluded_keys = _cohort_side_stats(
        paired_challenger
    )
    excluded_reasons: dict[str, int] = {}
    for reason in set(base_excluded) | set(chal_excluded):
        excluded_reasons[reason] = (
            base_excluded.get(reason, 0) + chal_excluded.get(reason, 0)
        )
    common = sorted(set(base_side) & set(chal_side))
    base_seq = [base_side[k][0] for k in common]
    chal_seq = [chal_side[k][0] for k in common]
    base_stake_seq = [base_side[k][1] for k in common]
    chal_stake_seq = [chal_side[k][1] for k in common]
    paired_significance = paired_trading_significance(
        base_seq, chal_seq,
        baseline_stakes=base_stake_seq,
        challenger_stakes=chal_stake_seq,
    )
    paired_significance["paired_cohorts"] = len(common)
    # ChatGPT review 5490157551 P1: excluded_reasons counts per
    # side/status row; excluded_cohorts counts UNIQUE cohort keys so a
    # cohort invalid on both sides is reported once, not twice.
    paired_significance["excluded_cohorts"] = len(
        base_excluded_keys | chal_excluded_keys
    )
    paired_significance["excluded_reasons"] = excluded_reasons
    return {
        "generated_at": (
            now or _dt.now(UTC)
        ).isoformat(),
        "pairing": {
            "key": [
                "market_id",
                "market_snapshot_id",
                "research_lineage_id",
            ],
            "paired_cohorts": len(paired),
            "baseline_unpaired": len(baseline_rows) - len(paired_baseline),
            "challenger_unpaired": (
                len(challenger_rows) - len(paired_challenger)
            ),
            "baseline_definition": f"{baseline_key}/{baseline_version}",
            "challenger_generation": generation,
        },
        "v1_paper": _paper_trading_metrics(paired_baseline),
        "v2_paper": _paper_trading_metrics(paired_challenger),
        # decision-only accuracy: listed separately — NEVER compared
        # against the challenger's P&L caliber
        "v1_decision_only": {
            "n": len(paired_baseline),
            "hit_rate": (
                str(
                    _dec(
                        Decimal(
                            sum(
                                1
                                for row in paired_baseline
                                if row.get("decision_hit")
                            )
                        )
                        / Decimal(len(paired_baseline))
                    )
                )
                if paired_baseline
                else None
            ),
            "note": (
                "decision-only accuracy; never compared against v2 "
                "paper P&L (different caliber)"
            ),
        },
        "counterfactual": {
            "n": len(counterfactual_rows),
            "net_pnl": str(
                _dec(
                    sum(
                        (
                            Decimal(str(row["settled_pnl"]))
                            for row in counterfactual_rows
                        ),
                        ZERO,
                    ),
                    "0.01",
                )
            ),
        },
        "v2_promotion_report": promotion_report_v2(
            samples, trading_records, min_samples=min_samples
        ),
        "paired_statistical_significance": paired_significance,
        # #126 Phase D: per-regime forecast cohort segmentation
        # (additive key — see the regime contract above).
        "research_regime_segments": {
            "A": {
                "label": (
                    "regime A (legacy, pre feature-snapshot wiring) — "
                    "archived, never rewritten"
                ),
                "n": sum(1 for row in settled_forecasts if _regime_of(row) == "A"),
                "cohorts": brier_skill_report([
                    sample
                    for sample, row in zip(
                        samples, settled_forecasts, strict=True
                    )
                    if _regime_of(row) == "A"
                ])["cohorts"],
            },
            "B": {
                "label": (
                    "regime B (feature-snapshot wiring, cohort counts "
                    "restart from zero at the boundary)"
                ),
                "boundary": (
                    regime_boundary.isoformat()
                    if regime_boundary is not None
                    else None
                ),
                "n": sum(1 for row in settled_forecasts if _regime_of(row) == "B"),
                "cohorts": brier_skill_report([
                    sample
                    for sample, row in zip(
                        samples, settled_forecasts, strict=True
                    )
                    if _regime_of(row) == "B"
                ])["cohorts"],
            },
        },
    }
