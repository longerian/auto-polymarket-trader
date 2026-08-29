"""R1 review (PR #118) regression: forecast ledger q freeze timing.

P0-4: ``record_forecast()`` did not save q at all and
``settle_forecast(..., q_mid=...)`` accepted a market benchmark at
SETTLEMENT time — impossible to prove it was the decision-time quote,
so BSS/market-relative alpha could be silently polluted with closing
quotes. Retry also duplicated samples (no lineage/idempotency).

Fixed contract:
- q_mid (and bid/ask/spread + snapshot_ts) MUST be frozen into the
  forecast ledger at Market Join time; settlement accepts ONLY the
  winning outcome and may never modify q fields.
- Every ledger row carries a stable lineage key with a UNIQUE
  constraint; replays are idempotent (no duplicate samples).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from trader.ledgers import LedgerStore

TS = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


@pytest.fixture()
def store(tmp_path):
    return LedgerStore(tmp_path / "ledgers.db")


def _freeze_args(**overrides):
    args = dict(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-42:m-001",
        p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
        p_calibrated={"home": "0.5", "draw": "0.3", "away": "0.2"},
        calibration_version="identity-v0",
        provenance={"research_run_id": "run-42"},
        q_mid={"home": "0.52", "draw": "0.30", "away": "0.18"},
        best_bid={"home": "0.50", "draw": "0.28", "away": "0.16"},
        best_ask={"home": "0.54", "draw": "0.32", "away": "0.20"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
        selected_outcome="away",
    )
    args.update(overrides)
    return args


def test_q_mid_frozen_at_join_time_immediately_readable(store) -> None:
    forecast_id = store.record_forecast(**_freeze_args())
    records = store.forecast_records(id=forecast_id)
    assert len(records) == 1
    record = records[0]
    assert record["q_mid"] == {"home": "0.52", "draw": "0.30", "away": "0.18"}
    assert record["best_ask"]["home"] == "0.54"
    assert record["spread"]["away"] == "0.04"
    # both timestamps persisted separately, real capture ts preserved
    assert record["snapshot_ts"] == TS.isoformat()
    assert record["decision_ts"] == TS.isoformat()
    assert record["selected_outcome"] == "away"


def test_record_forecast_requires_frozen_market_quote(store) -> None:
    # q_mid cannot be deferred to settlement anymore
    args = _freeze_args()
    del args["q_mid"]
    with pytest.raises(TypeError):
        store.record_forecast(**args)


def test_settlement_only_takes_winning_outcome_and_never_touches_q(
    store,
) -> None:
    forecast_id = store.record_forecast(**_freeze_args())
    store.settle_forecast(
        forecast_id=forecast_id, winning_outcome="home"
    )
    record = store.forecast_records(id=forecast_id)[0]
    assert record["outcome"] == "home"
    assert record["q_mid"] == {"home": "0.52", "draw": "0.30", "away": "0.18"}
    assert record["brier_score"] is not None
    assert record["market_brier_score"] is not None


def test_settle_forecast_signature_has_no_q_parameter(store) -> None:
    forecast_id = store.record_forecast(**_freeze_args())
    with pytest.raises(TypeError):
        store.settle_forecast(
            forecast_id=forecast_id,
            winning_outcome="home",
            q_mid={"home": "0.9", "draw": "0.05", "away": "0.05"},
        )


def test_replay_same_join_is_idempotent_no_duplicate_rows(store) -> None:
    first = store.record_forecast(**_freeze_args())
    second = store.record_forecast(**_freeze_args())
    assert first == second
    assert len(store.forecast_records()) == 1


def test_counterfactual_ledger_lineage_idempotency(store) -> None:
    args = dict(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-42:m-001:away",
        outcome="away",
        q_mid={"home": "0.52", "draw": "0.30", "away": "0.18"},
        best_bid={"home": "0.50", "draw": "0.28", "away": "0.16"},
        best_ask={"home": "0.54", "draw": "0.32", "away": "0.20"},
        entry_cost=Decimal("0.2020"),
        p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
        p_trade={"home": "0.5", "draw": "0.3", "away": "0.2"},
        forecast_edge=Decimal("0.02"),
        net_edge=Decimal("-0.002"),
        counterfactual_size=Decimal("10"),
        counterfactual_stake=Decimal("2.02"),
    )
    first = store.record_counterfactual(**args)
    again = store.record_counterfactual(**args)
    assert first == again
    assert len(store.counterfactual_records()) == 1


def test_executed_ledger_lineage_idempotency(store) -> None:
    args = dict(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-42:m-001:away:order-1",
        outcome="away",
        planned_entry_cost=Decimal("0.2020"),
        net_edge=Decimal("0.03"),
        size=Decimal("10"),
        fill_price=Decimal("0.2020"),
        fee=Decimal("0"),
    )
    first = store.record_executed(**args)
    again = store.record_executed(**args)
    assert first == again
    assert len(store.executed_records()) == 1


def test_lineage_key_unique_constraint_is_schema_level(store) -> None:
    store.record_forecast(**_freeze_args())
    sql = store.conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'forecast_ledger'"
    ).fetchone()["sql"]
    assert re.search(r"lineage_key\s+TEXT\s+NOT\s+NULL\s+UNIQUE", sql), sql


def test_settle_counterfactual_does_not_duplicate_or_touch_prices(store) -> None:
    sid = store.record_counterfactual(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-42:m-001:away",
        outcome="away",
        q_mid={"home": "0.52", "draw": "0.30", "away": "0.18"},
        best_bid={"home": "0.50", "draw": "0.28", "away": "0.16"},
        best_ask={"home": "0.54", "draw": "0.32", "away": "0.20"},
        entry_cost=Decimal("0.2020"),
        p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
        p_trade={"home": "0.5", "draw": "0.3", "away": "0.2"},
        forecast_edge=Decimal("0.02"),
        net_edge=Decimal("0.03"),
        counterfactual_size=Decimal("10"),
        counterfactual_stake=Decimal("2.02"),
    )
    store.settle_counterfactual(counterfactual_id=sid, winning_outcome="away")
    record = store.counterfactual_records(id=sid)[0]
    assert record["settled_pnl"] == str(Decimal("10") - Decimal("2.02"))
    assert record["q_mid"] == {"home": "0.52", "draw": "0.30", "away": "0.18"}
