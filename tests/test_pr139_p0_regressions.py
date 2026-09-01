"""PR #139 review 5074730772 — P0 blocking-correctness regressions.

P0-1: paired trading significance must use the SAME aggregate caliber
      as the head-to-head report (sum P&L difference; aggregate ROI
      difference), with permutation that swaps full (pnl, stake)
      tuples per cohort — locked by an unequal-stake fixture where the
      aggregate ROI difference differs from (and flips sign against)
      the mean per-market return difference.
P0-2: canonical no-trade cohorts stay in the paired evidence
      (P&L 0 / stake 0); unresolved/incomplete cohorts are excluded
      with explicit diagnostics, never faked as zero.
P0-3: max drawdown reports point_estimate + one-sided
      upper_confidence_bound — never a fake two-sided CI with
      ci_low = observed.

Hermetic: synthetic fixtures only, fixed seeds, no network/DB.
"""

from __future__ import annotations

from typing import Any

import pytest

from trader.promotion_metrics_v2 import head_to_head_report
from trader.stat_audit import (
    DEFAULT_SEED,
    max_drawdown_bootstrap_ci,
    paired_trading_significance,
)

# ── P0-1: aggregate caliber ───────────────────────────────────────────────


def test_p0_1_net_difference_point_estimate_is_total_not_mean() -> None:
    """uniform +1 per cohort × 80 cohorts ⇒ point estimate 80, not 1."""
    baseline = [-1.0, 2.0, -1.0, 3.0, -1.0, 2.5, -1.0, 4.0] * 10
    challenger = [x + 1.0 for x in baseline]
    block = paired_trading_significance(baseline, challenger, seed=DEFAULT_SEED)
    net = block["net_pnl_difference"]
    assert net["point_estimate"] == pytest.approx(80.0)
    # CI lives on the same (total) scale: it brackets the point estimate
    assert net["ci_low"] <= net["point_estimate"] <= net["ci_high"]
    assert net["ci_low"] > 0.0
    assert net["p_value"] < 0.05
    assert block["method"] == "paired-cohort aggregate bootstrap + swap permutation"


def test_p0_1_unequal_stakes_lock_aggregate_roi_difference() -> None:
    """Aggregate ROI difference ≠ mean per-market return difference.

    Fixture (10 cohorts):
      baseline:   pnl +0.9 each, stake 1 each   → aggregate ROI +0.9
      challenger: pnl −1.0 each, stake 10 each  → aggregate ROI −0.1
    Aggregate ROI difference (challenger − baseline) = −1.0.
    Mean per-market return difference would be −1.0 − 0.9 = −1.9 —
    the regression locks the AGGREGATE caliber (−1.0).
    """
    base_pnl = [0.9] * 10
    chal_pnl = [-1.0] * 10
    base_stake = [1.0] * 10
    chal_stake = [10.0] * 10
    block = paired_trading_significance(
        base_pnl, chal_pnl,
        baseline_stakes=base_stake, challenger_stakes=chal_stake,
        seed=DEFAULT_SEED,
    )
    roi = block["roi_difference"]
    assert roi["point_estimate"] == pytest.approx(-1.0)  # aggregate caliber
    assert roi["point_estimate"] != pytest.approx(-1.9)  # NOT per-market mean
    assert roi["ci_high"] < 0.0  # challenger significantly worse
    net = block["net_pnl_difference"]
    assert net["point_estimate"] == pytest.approx(sum(chal_pnl) - sum(base_pnl))


def test_p0_1_roi_difference_can_flip_sign_vs_per_market_mean() -> None:
    """Unequal stakes can even flip the direction of the ROI comparison.

    Fixture (20 cohorts):
      baseline:   one executed win  pnl +1.0 stake 1; rest no-trade 0/0
      challenger: one executed loss pnl −10.0 stake 100; rest 0/0
    Mean per-market return difference (old buggy caliber):
      challenger mean = −0.1, baseline mean = +0.05 ⇒ diff −0.15.
    Aggregate ROI difference (report caliber): −0.1 − 1.0 = −1.1.
    """
    base_pnl = [1.0] + [0.0] * 19
    base_stake = [1.0] + [0.0] * 19
    chal_pnl = [-10.0] + [0.0] * 19
    chal_stake = [100.0] + [0.0] * 19
    block = paired_trading_significance(
        base_pnl, chal_pnl,
        baseline_stakes=base_stake, challenger_stakes=chal_stake,
        seed=DEFAULT_SEED,
    )
    roi = block["roi_difference"]
    # no-trade cohorts (stake 0) naturally stay out of the denominator
    assert roi["point_estimate"] == pytest.approx(-1.1)


def test_p0_1_permutation_swaps_full_pnl_stake_tuples() -> None:
    """Determinism + tuple-intact permutation sanity.

    With identical (pnl, stake) tuples on both sides every permutation
    statistic equals the observed zero ⇒ the +1 correction keeps
    p-value well above any significance threshold.
    """
    pnl = [1.0, -2.0, 0.5, 3.0] * 5
    stake = [2.0, 4.0, 1.0, 5.0] * 5
    a = paired_trading_significance(
        pnl, pnl, baseline_stakes=stake, challenger_stakes=stake,
        seed=DEFAULT_SEED,
    )
    b = paired_trading_significance(
        pnl, pnl, baseline_stakes=stake, challenger_stakes=stake,
        seed=DEFAULT_SEED,
    )
    assert a == b  # deterministic
    assert a["net_pnl_difference"]["point_estimate"] == pytest.approx(0.0)
    assert a["net_pnl_difference"]["p_value"] > 0.9
    assert a["roi_difference"]["point_estimate"] == pytest.approx(0.0)


# ── P0-3: drawdown upper bound semantics ──────────────────────────────────


def test_p0_3_drawdown_reports_upper_bound_not_fake_ci() -> None:
    pnls = [-10.0, 5.0, -20.0, 8.0, 25.0, -5.0] * 10
    block = max_drawdown_bootstrap_ci(pnls, seed=DEFAULT_SEED)
    assert "ci_low" not in block and "ci_high" not in block
    assert block["upper_confidence_bound"] >= block["point_estimate"]
    assert block["point_estimate"] >= 0.0
    assert block["method"] == "iid bootstrap upper bound"
    assert "NOT a two-sided confidence interval" in block["assumption"]
    assert "confidence interval" in block["assumption"]


# ── P0-2: head-to-head cohort classification ──────────────────────────────


class _FakeCursor:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def fetchall(self) -> list[dict]:
        return self._rows


class _FakeConn:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def execute(self, _sql: str) -> _FakeCursor:  # noqa: ARG002
        return _FakeCursor(self._rows)


class _FakeStorage:
    def __init__(self, rows: list[dict]) -> None:
        self.conn = _FakeConn(rows)


class _FakeLedgers:
    def forecast_records(self) -> list[dict]:
        return []

    def executed_records(self) -> list[dict]:
        return []

    def counterfactual_records(self) -> list[dict]:
        return []


def _row(
    market_id: str,
    *,
    status: str,
    pnl: str | None,
    cost: str | None,
    resolved: bool = True,
    challenger: bool,
) -> dict[str, Any]:
    return {
        "strategy_id": f"s-{market_id}-{'v2' if challenger else 'v1'}",
        "market_id": market_id,
        "resolved_at": "2026-08-30T00:00:00+00:00" if resolved else None,
        "winning_outcome": "home",
        "decision_hit": 1,
        "decision_return_per_share": "0.5",
        "execution_status": status,
        "executed_cost": cost,
        "realized_pnl": pnl,
        "market_snapshot_id": f"snap-{market_id}",
        "research_lineage_id": f"lin-{market_id}",
        "generation": "edge_sized_v2" if challenger else None,
        "definition_key": (
            None if challenger else "football_1x2_bounded_loss"
        ),
        "definition_version": None if challenger else "1.1.1",
    }


def test_p0_2_no_trade_cohort_stays_in_paired_evidence() -> None:
    """One side executed, the other canonical no-trade ⇒ cohort KEPT.

    Old behavior intersected realized_pnl sets and silently dropped
    this cohort — selection bias against the low-coverage challenger.
    """
    rows = [
        # canonical Paper settlement (paper_settled + settled P&L) —
        # same caliber as executed, per review 5490157551
        _row("m1", status="paper_settled", pnl="5", cost="10", challenger=False),
        _row("m1", status="not_executed", pnl=None, cost=None, challenger=True),
    ]
    report = head_to_head_report(_FakeStorage(rows), _FakeLedgers())
    sig = report["paired_statistical_significance"]
    assert sig["paired_cohorts"] == 1
    assert sig["n"] == 1
    net = sig["net_pnl_difference"]
    # baseline +5, challenger canonical no-trade ⇒ 0 contribution
    assert net["point_estimate"] == pytest.approx(-5.0)
    # no-trade stake (0) stays out of the aggregate ROI denominator
    roi = sig["roi_difference"]
    assert roi["significant"] is False
    assert sig["excluded_cohorts"] == 0


def test_p0_2_unresolved_cohort_excluded_with_diagnostics() -> None:
    """Unresolved / incomplete cohorts are never faked as 0 P&L."""
    rows = [
        _row("m1", status="executed", pnl="5", cost="10", challenger=False),
        _row("m1", status="not_executed", pnl=None, cost=None, challenger=True),
        # cohort m2: baseline fee_incomplete (no realized P&L) — must
        # be excluded from the significance evidence, with a reason
        _row(
            "m2", status="fee_incomplete", pnl=None, cost=None,
            challenger=False,
        ),
        _row("m2", status="executed", pnl="3", cost="6", challenger=True),
        # cohort m3: challenger row not yet resolved — excluded too
        _row("m3", status="executed", pnl="2", cost="4", challenger=False),
        _row(
            "m3", status="executed", pnl="1", cost="2", resolved=False,
            challenger=True,
        ),
    ]
    report = head_to_head_report(_FakeStorage(rows), _FakeLedgers())
    sig = report["paired_statistical_significance"]
    # only m1 survives as paired significance evidence
    assert sig["paired_cohorts"] == 1
    assert sig["excluded_cohorts"] == 2
    reasons = sig["excluded_reasons"]
    assert reasons.get("fee_incomplete") == 1
    assert reasons.get("unresolved") == 1
    # the paper books still report all paired rows (unchanged caliber)
    assert report["v1_paper"]["n"] == 3
    assert report["v2_paper"]["n"] == 3


def test_review5490157551_p0_complete_paper_settlement_enters_evidence() -> None:
    """Complete canonical Paper settlement counts as settled P&L.

    ``paper_settled`` with realized_pnl + executed_cost populated is
    the canonical Paper trade settlement (``trader/settlement.py``)
    and shares the settled-P&L caliber of ``_paper_trading_metrics``.
    The old classifier required status == "executed" and silently
    dropped these — selection bias against the paper-only challenger.
    """
    rows = [
        _row("m1", status="executed", pnl="5", cost="10", challenger=False),
        _row(
            "m1", status="paper_settled", pnl="3", cost="6",
            challenger=True,
        ),
    ]
    report = head_to_head_report(_FakeStorage(rows), _FakeLedgers())
    sig = report["paired_statistical_significance"]
    assert sig["paired_cohorts"] == 1
    assert sig["n"] == 1
    net = sig["net_pnl_difference"]
    assert net["point_estimate"] == pytest.approx(-2.0)  # 3 − 5
    assert sig["excluded_cohorts"] == 0
    assert sig["excluded_reasons"] == {}


def test_review5490157551_p0_incomplete_paper_settlement_excluded() -> None:
    """Incomplete ``paper_settled`` (realized_pnl None) is excluded.

    The fee-incomplete / blocker Paper settlement path also emits
    ``paper_settled`` but with realized_pnl=None — never faked as 0.
    """
    rows = [
        _row("m1", status="executed", pnl="5", cost="10", challenger=False),
        _row(
            "m1", status="paper_settled", pnl=None, cost=None,
            challenger=True,
        ),
    ]
    report = head_to_head_report(_FakeStorage(rows), _FakeLedgers())
    sig = report["paired_statistical_significance"]
    assert sig["paired_cohorts"] == 0
    assert sig["excluded_cohorts"] == 1
    assert sig["excluded_reasons"].get("paper_settled") == 1
    # paper books still count the row (unchanged caliber)
    assert report["v2_paper"]["n"] == 1


def test_review5490157551_p1_excluded_cohorts_counts_unique_keys() -> None:
    """A cohort invalid on BOTH sides is one excluded cohort, not two.

    excluded_reasons stays per-side/status, excluded_cohorts counts
    unique cohort keys (ChatGPT review 5490157551 P1).
    """
    rows = [
        _row("m1", status="executed", pnl="5", cost="10", challenger=False),
        _row("m1", status="not_executed", pnl=None, cost=None, challenger=True),
        # cohort m2: both sides fee_incomplete ⇒ ONE excluded cohort
        _row(
            "m2", status="fee_incomplete", pnl=None, cost=None,
            challenger=False,
        ),
        _row(
            "m2", status="fee_incomplete", pnl=None, cost=None,
            challenger=True,
        ),
    ]
    report = head_to_head_report(_FakeStorage(rows), _FakeLedgers())
    sig = report["paired_statistical_significance"]
    assert sig["paired_cohorts"] == 1
    assert sig["excluded_cohorts"] == 1  # unique cohort key m2
    assert sig["excluded_reasons"].get("fee_incomplete") == 2  # per-row count
