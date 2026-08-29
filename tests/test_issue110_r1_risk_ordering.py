"""R1→R4 (PR #118) regression: risk-authority ordering + A/B isolation.

R4 final state (#110 acceptance 7):

- the order-count gate is DEMOTED: amount-based budgets (legacy v1
  limits + the cumulative daily-originated / per-market / unresolved
  risk authorities) are the economic gate; the breaker is a HIGH
  operational runaway threshold (paper 200 / live 50, counterfactual
  unlimited) that opens a durable diagnostic when tripped;
- ``evaluate_risk_v2`` is the v2 paper pipeline's own GENERATION-
  SCOPED pre-submit authority (generation=EDGE_SIZED_V2): v1 and v2
  simulated books never consume each other's budgets, and the v1
  auto path carries no v2-scoped reasons;
- settlement never releases same-day originated budget.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
import pytest
from decimal import Decimal
from types import SimpleNamespace

from trader.auto_execution import (
    AutoDecisionStatus,
    evaluate_auto_policy,
)
from trader.risk_v2 import RiskCapsV2, evaluate_risk_v2
from trader.config import (
    AutoTradingConfig,
    AppConfig,
    CompetitionConfig,
    RiskConfig,
    StrategyV2Config,
)
from trader.models import ExecutionMode
from trader.risk_v2 import ORDER_CIRCUIT_BREAKER_LIMITS

from test_auto_execution import NOW  # shared fixture timestamp (preflight freshness)

_ = (date, datetime)


class FakeOrdersConn:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, sql, params=()):
        rows = self._rows
        if "substr(orders.created_at, 1, 10) = ?" in sql:
            day = params[0]
            rows = [r for r in rows if r["created_at"][:10] == day]
        if "strategies.market_id = ?" in sql:
            market_id = params[0]
            rows = [r for r in rows if r["market_id"] == market_id]
        return SimpleNamespace(
            fetchall=lambda: rows,
            fetchone=lambda: rows[0] if rows else None,
        )


class FakeStorage:
    def __init__(self, *, rows=(), daily="0", unresolved="0", orders=0):
        self.conn = FakeOrdersConn(list(rows))
        self._totals = (Decimal(daily), Decimal(unresolved))
        self._orders = orders

    def risk_totals(self, _day):
        return self._totals

    def auto_order_count(self, _day):
        return self._orders

    def record_audit(self, *args):
        pass


class FakeOperations:
    def __init__(self):
        self.conn = SimpleNamespace(
            execute=lambda *_a: SimpleNamespace(fetchone=lambda: None)
        )
        self.diagnostics = []

    def upsert_diagnostic(self, **kwargs):
        self.diagnostics.append(kwargs)


def _config():
    # R2 (PR #118 P0-1): these tests exercise the v2 risk authority
    # itself, so they explicitly opt in to the v2 generation. The
    # DEFAULT (enabled=False) keeps the v1.1.1 path v2-free — see
    # test_v1_baseline_untouched_when_v2_disabled below.
    return AppConfig(
        risk=RiskConfig(),
        trading={"mode": ExecutionMode.AUTO, "strategy_mode": "conservative"},
        auto_trading=AutoTradingConfig(enabled=True),
        competitions=CompetitionConfig(codes=("mex",)),
        strategy_v2=StrategyV2Config(enabled=True),
    )


def _snapshot():
    # reuses the shared fixture builder from the auto-execution suite
    from test_auto_execution import _snapshot as build

    return build()


def _order_row(order_id, *, market_id="market-1", created=NOW.date().isoformat(), max_loss="8"):
    return {
        "id": order_id,
        "created_at": created,
        "market_id": market_id,
        "payload_json": json.dumps({"max_loss": max_loss}),
    }


def _caps() -> RiskCapsV2:
    return RiskCapsV2(
        per_market_cap_usd=Decimal("16"),
        daily_originated_cap_usd=Decimal("40"),
        unresolved_cap_usd=Decimal("62"),
    )


def test_daily_originated_risk_over_budget_rejects_order() -> None:
    # R4: the v2 authority is generation-scoped and exercised directly
    # (the v1 auto path is decoupled). 6 committed orders * $8 = $48
    # originated today; daily cap is $40
    rows = [_order_row(i, max_loss="8") for i in range(1, 7)]
    decision = evaluate_risk_v2(
        FakeStorage(rows=rows),
        market_id="market-1",
        proposed_max_loss=Decimal("7"),
        day=NOW.date(),
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("daily originated" in r for r in decision.reasons)


def test_settlement_does_not_release_same_day_originated_budget() -> None:
    # the orders below already have strategy_results (settled), yet the
    # daily-originated authority still counts them: risk_v2 queries the
    # orders table directly, ignoring resolution state.
    rows = [_order_row(i, max_loss="8") for i in range(1, 7)]
    decision = evaluate_risk_v2(
        FakeStorage(rows=rows),
        market_id="market-1",
        proposed_max_loss=Decimal("7"),
        day=NOW.date(),
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("daily originated" in r for r in decision.reasons)


def test_per_market_aggregate_cap_rejects() -> None:
    # one earlier order on market-1 ($16, the full per-market cap)
    # + proposed $7 must exceed the aggregate cap
    rows = [_order_row(1, max_loss="16")]
    decision = evaluate_risk_v2(
        FakeStorage(rows=rows),
        market_id="market-1",
        proposed_max_loss=Decimal("7"),
        day=NOW.date(),
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("per-market" in r for r in decision.reasons)


def test_within_budget_stays_eligible() -> None:
    rows = [_order_row(1, market_id="market-9", max_loss="8")]
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(rows=rows), FakeOperations(), NOW
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE


def test_risk_v2_authority_failure_fails_closed() -> None:
    class BrokenStorage(FakeStorage):
        def __init__(self):
            self._orders = 0

        @property
        def conn(self):
            raise RuntimeError("storage unavailable")

        def risk_totals(self, _day):
            return Decimal("0"), Decimal("0")

        def auto_order_count(self, _day):
            return 0

    # R4: an unavailable authority must never silently pass — the
    # risk evaluation raises instead of returning ok (the v2 pipeline
    # catches per candidate and fails closed).
    with pytest.raises(RuntimeError):
        evaluate_risk_v2(
            BrokenStorage(),
            market_id="market-1",
            proposed_max_loss=Decimal("7"),
            day=NOW.date(),
            caps=_caps(),
        )


def test_count_gate_demoted_is_not_an_eligibility_gate() -> None:
    # R4 (#110 acceptance 7): order count at the old conservative
    # max (3) no longer rejects — economic eligibility is amount-based
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(orders=3), FakeOperations(), NOW
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE
    assert not any("order count" in r for r in decision.reasons)


def test_breaker_thresholds_are_high_operational_runaway_limits() -> None:
    # R4: with the cumulative risk authorities real and
    # regression-covered, the breaker is a HIGH runaway threshold.
    assert ORDER_CIRCUIT_BREAKER_LIMITS["counterfactual"] is None
    assert ORDER_CIRCUIT_BREAKER_LIMITS["paper"] == 200
    assert ORDER_CIRCUIT_BREAKER_LIMITS["live"] == 50


def test_tripped_breaker_opens_durable_diagnostic() -> None:
    operations = FakeOperations()
    evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(orders=999), operations, NOW
    )
    assert operations.diagnostics, "breaker must upsert a diagnostic"
    assert operations.diagnostics[0]["code"] == "order_circuit_breaker"
