"""Issue #110 Phase D: risk v2.

Acceptance (issue #110 §八, §十二-7/8/9):

- P0: a real CUMULATIVE daily-originated-risk authority — risk
  commitments are counted on their origination day forever; settled
  matches must NOT release same-day capacity (fixes the
  ``Storage.risk_totals(day)`` unresolved-only semantics).
- Per-market aggregate max-loss cap (same market multiple
  strategies/orders aggregate).
- Unresolved portfolio risk cap stays fail-closed.
- ``max_orders_per_day`` is no longer a normal eligibility gate; a
  high operational order circuit breaker (shadow: unlimited, paper
  ~200/day, live ~50/day) fail-closes on runaway loops and opens
  diagnostics. Initial live risk budget is NOT enlarged.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from trader.risk_v2 import (
    ORDER_CIRCUIT_BREAKER_LIMITS,
    RiskCapsV2,
    RiskDecisionV2,
    check_order_circuit_breaker,
    daily_originated_risk,
    evaluate_risk_v2,
    per_market_originated_risk,
    unresolved_risk,
)

# --- fake storage -----------------------------------------------------------


class FakeOrdersConn:
    """Minimal conn fake exposing .execute(sql, params) over rows,
    applying the risk_v2 WHERE filters (day prefix / market_id)."""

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
        return FakeCursor(rows)


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


def _storage(rows, *, risk_totals=None):
    from decimal import Decimal as _D

    ns = SimpleNamespace(conn=FakeOrdersConn(rows))
    ns.risk_totals = risk_totals or (lambda _d: (_D("0"), _D("0")))
    return ns


def _order_row(
    *,
    order_id=1,
    market_id="m-001",
    strategy_id="s-1",
    created_at="2026-08-29T10:00:00",
    max_loss="10.00",
    status="matched",
):
    import json

    return {
        "id": order_id,
        "market_id": market_id,
        "strategy_id": strategy_id,
        "created_at": created_at,
        "status": status,
        "payload_json": json.dumps({"max_loss": max_loss}),
    }


DAY = date(2026, 8, 29)


# --- cumulative daily-originated risk ------------------------------------------


def test_daily_originated_risk_counts_settled_commitments() -> None:
    storage = _storage(
        [
            _order_row(order_id=1, created_at="2026-08-29T10:00:00", max_loss="10"),
            _order_row(order_id=2, created_at="2026-08-29T12:00:00", max_loss="5"),
        ]
    )
    assert daily_originated_risk(storage, DAY) == Decimal("15")


def test_daily_originated_risk_excludes_other_days() -> None:
    storage = _storage(
        [
            _order_row(order_id=1, created_at="2026-08-28T10:00:00", max_loss="10"),
            _order_row(order_id=2, created_at="2026-08-29T12:00:00", max_loss="5"),
        ]
    )
    assert daily_originated_risk(storage, DAY) == Decimal("5")


def test_daily_originated_risk_survives_settlement() -> None:
    # the P0 regression: a settled order still consumes its origin-day
    # budget (old risk_totals dropped it as soon as it resolved)
    storage = _storage(
        [
            _order_row(
                order_id=1,
                created_at="2026-08-29T10:00:00",
                max_loss="10",
                status="settled",
            )
        ]
    )
    assert daily_originated_risk(storage, DAY) == Decimal("10")


def test_daily_originated_risk_counts_each_order_once() -> None:
    storage = _storage(
        [
            _order_row(order_id=1, max_loss="10"),
            _order_row(order_id=2, max_loss="10"),
        ]
    )
    assert daily_originated_risk(storage, DAY) == Decimal("20")


# --- per-market aggregate cap ----------------------------------------------------


def test_per_market_originated_risk_aggregates_all_orders() -> None:
    storage = _storage(
        [
            _order_row(order_id=1, market_id="m-001", max_loss="6"),
            _order_row(order_id=2, market_id="m-001", max_loss="4"),
            _order_row(order_id=3, market_id="m-002", max_loss="100"),
        ]
    )
    assert per_market_originated_risk(storage, "m-001") == Decimal("10")
    assert per_market_originated_risk(storage, "m-002") == Decimal("100")


def test_unresolved_risk_delegates_to_risk_totals() -> None:
    storage = SimpleNamespace(
        risk_totals=lambda day: (Decimal("1"), Decimal("7"))
    )
    assert unresolved_risk(storage, DAY) == Decimal("7")


# --- evaluate_risk_v2 ----------------------------------------------------------


def _caps() -> RiskCapsV2:
    return RiskCapsV2(
        per_market_cap_usd=Decimal("8"),
        daily_originated_cap_usd=Decimal("20"),
        unresolved_cap_usd=Decimal("30"),
    )


def test_evaluate_risk_v2_passes_within_all_caps() -> None:
    storage = _storage([_order_row(order_id=1, max_loss="5")])
    decision = evaluate_risk_v2(
        storage,
        market_id="m-009",
        proposed_max_loss=Decimal("3"),
        day=DAY,
        caps=_caps(),
    )
    assert decision.ok is True
    assert decision.reasons == ()


def test_evaluate_risk_v2_blocks_per_market_aggregate() -> None:
    storage = _storage(
        [
            _order_row(order_id=1, market_id="m-001", max_loss="6"),
            _order_row(order_id=2, market_id="m-001", max_loss="2"),
        ]
    )
    decision = evaluate_risk_v2(
        storage,
        market_id="m-001",
        proposed_max_loss=Decimal("1"),
        day=DAY,
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("per-market" in r for r in decision.reasons)


def test_evaluate_risk_v2_blocks_daily_originated_budget() -> None:
    storage = _storage([_order_row(order_id=1, max_loss="18")])
    decision = evaluate_risk_v2(
        storage,
        market_id="m-009",
        proposed_max_loss=Decimal("3"),
        day=DAY,
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("daily" in r for r in decision.reasons)


def test_evaluate_risk_v2_blocks_unresolved_portfolio_budget() -> None:
    storage = SimpleNamespace(
        conn=FakeOrdersConn([]),
        risk_totals=lambda day: (Decimal("1"), Decimal("28")),
    )
    decision = evaluate_risk_v2(
        storage,
        market_id="m-009",
        proposed_max_loss=Decimal("3"),
        day=DAY,
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("unresolved" in r for r in decision.reasons)


def test_risk_decision_is_a_frozen_dataclass() -> None:
    decision = RiskDecisionV2(ok=True, reasons=())
    with pytest.raises(Exception):
        decision.ok = False


def test_caps_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        RiskCapsV2(
            per_market_cap_usd=Decimal("0"),
            daily_originated_cap_usd=Decimal("20"),
            unresolved_cap_usd=Decimal("30"),
        )


# --- operational order circuit breaker -------------------------------------------


def test_circuit_breaker_limits_by_mode() -> None:
    # R1 (PR #118 P0-1): thresholds tightened — counts may only be
    # relaxed again after the daily-originated-risk authority proves
    # itself in production.
    assert ORDER_CIRCUIT_BREAKER_LIMITS["shadow"] is None
    assert ORDER_CIRCUIT_BREAKER_LIMITS["paper"] == 50
    assert ORDER_CIRCUIT_BREAKER_LIMITS["live"] == 20


def test_shadow_mode_has_no_order_count_limit() -> None:
    ok, reason = check_order_circuit_breaker("shadow", orders_today=10_000)
    assert ok is True and reason is None


def test_paper_breaker_only_fires_on_runaway_counts() -> None:
    ok, reason = check_order_circuit_breaker("paper", orders_today=49)
    assert ok is True and reason is None
    ok, reason = check_order_circuit_breaker("paper", orders_today=50)
    assert ok is False and reason is not None
    assert "diagnostic" in reason


def test_live_breaker_fires_above_20_and_opens_diagnostics() -> None:
    ok, reason = check_order_circuit_breaker("live", orders_today=20)
    assert ok is False
    assert "diagnostic" in reason


def test_unknown_mode_fails_closed() -> None:
    ok, reason = check_order_circuit_breaker("yolo", orders_today=1)
    assert ok is False
    assert reason


# --- R1 (PR #118 P0-1): count gate restored until risk authority proves itself


def test_auto_policy_count_gate_restored_pending_risk_authority() -> None:
    from test_auto_execution import (
        NOW,
        FakeOperations,
        FakeStorage,
        _config,
        _snapshot,
    )

    from trader.auto_execution import evaluate_auto_policy

    # R1 (PR #118 P0-1): with the daily-originated-risk authority now
    # wired into the pre-submit path, the conservative count gate is
    # restored; relaxing it again requires explicit evidence.
    decision = evaluate_auto_policy(
        _config(),
        _snapshot(),
        FakeStorage(orders=3),
        FakeOperations(),
        NOW,
    )
    assert decision.status.value == "rejected"
    assert "automatic daily order count is exhausted" in decision.reasons


def test_auto_policy_breaker_opens_durable_diagnostic() -> None:
    from test_auto_execution import (
        NOW,
        FakeOperations,
        FakeStorage,
        _config,
        _snapshot,
    )

    from trader.auto_execution import evaluate_auto_policy

    # R1 (PR #118 P0-1): a tripped breaker must actually open a durable
    # diagnostic (not just return a reason string).
    operations = FakeOperations()
    evaluate_auto_policy(
        _config(),
        _snapshot(),
        FakeStorage(orders=999),
        operations,
        NOW,
    )
    assert operations.diagnostics
    assert operations.diagnostics[0]["code"] == "order_circuit_breaker"


