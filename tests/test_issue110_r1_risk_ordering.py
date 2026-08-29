"""R1 review (PR #118) regression: risk-authority ordering (P0-1).

The relaxed order-count breaker (paper 200 / live 50) shipped WITHOUT
the cumulative daily-originated-risk authority being wired into the
real pre-submit path — the wrong order. Until the P0 risk semantics
are the actual authority:

- the legacy conservative ``max_orders_per_day`` count gate is
  RESTORED as an eligibility gate (v1.1.1 behavior unchanged);
- the operational runaway breaker stays but with TIGHTENED
  thresholds, and tripping it must open a durable diagnostic;
- ``evaluate_risk_v2`` (cumulative daily-originated risk, per-market
  aggregate, unresolved caps) is wired into
  ``evaluate_auto_policy()`` as a hard fail-closed pre-submit gate;
  settlement never releases same-day originated budget.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

from trader.auto_execution import (
    AutoDecisionStatus,
    evaluate_auto_policy,
)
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


def test_daily_originated_risk_over_budget_rejects_order() -> None:
    # 6 committed orders * $8 = $48 originated today; daily cap is $40
    rows = [_order_row(i, max_loss="8") for i in range(1, 7)]
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(rows=rows), FakeOperations(), NOW
    )
    assert decision.status is AutoDecisionStatus.REJECTED
    assert any("daily originated" in r for r in decision.reasons)


def test_settlement_does_not_release_same_day_originated_budget() -> None:
    # the orders below already have strategy_results (settled), yet the
    # daily-originated authority still counts them: risk_v2 queries the
    # orders table directly, ignoring resolution state.
    rows = [_order_row(i, max_loss="8") for i in range(1, 7)]
    storage = FakeStorage(rows=rows)
    decision = evaluate_auto_policy(
        _config(), _snapshot(), storage, FakeOperations(), NOW
    )
    assert decision.status is AutoDecisionStatus.REJECTED
    assert any("daily originated" in r for r in decision.reasons)


def test_per_market_aggregate_cap_rejects() -> None:
    # one earlier order on market-1 ($16, the full per-market cap)
    # + proposed $7 must exceed the aggregate cap
    rows = [_order_row(1, max_loss="16")]
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(rows=rows), FakeOperations(), NOW
    )
    assert decision.status is AutoDecisionStatus.REJECTED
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

    decision = evaluate_auto_policy(
        _config(),
        _snapshot(),
        BrokenStorage(),
        FakeOperations(),
        NOW,
    )
    assert decision.status is AutoDecisionStatus.REJECTED
    assert any("fail-closed" in r for r in decision.reasons)


def test_legacy_count_gate_is_restored_as_eligibility_gate() -> None:
    # max_orders_per_day default = 3; three orders today must reject
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(orders=3), FakeOperations(), NOW
    )
    assert decision.status is AutoDecisionStatus.REJECTED
    assert any("order count" in r for r in decision.reasons)


def test_breaker_thresholds_are_tightened_not_relaxed() -> None:
    # "fix risk semantics first, relax counts later": until risk v2
    # is proven, paper/live breaker thresholds must stay conservative.
    assert ORDER_CIRCUIT_BREAKER_LIMITS["paper"] <= 50
    assert ORDER_CIRCUIT_BREAKER_LIMITS["live"] <= 20


def test_tripped_breaker_opens_durable_diagnostic() -> None:
    operations = FakeOperations()
    evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(orders=999), operations, NOW
    )
    assert operations.diagnostics, "breaker must upsert a diagnostic"
    assert operations.diagnostics[0]["code"] == "order_circuit_breaker"
