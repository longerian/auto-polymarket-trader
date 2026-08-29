"""Issue #110 Phase B: Forecast / Counterfactual / Executed ledgers.

Acceptance (issue #110 §六): every valid research forecast enters the
Forecast ledger (p_raw/p_calibrated/outcome/Brier/LogLoss/q
benchmark); every priceable candidate enters the Counterfactual
ledger with counterfactual sizing and P&L; only really gated trades
enter the Executed ledger (fill/slippage/fee/realized P&L/edge
realization). Ledgers are append-only and settle updates never
delete rows.
"""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trader.ledgers import LedgerStore

TS = datetime(2026, 8, 29, 14, 0, tzinfo=UTC)
TS2 = datetime(2026, 8, 30, 16, 0, tzinfo=UTC)


def _store(tmp_path: Path) -> LedgerStore:
    return LedgerStore(tmp_path / "ledgers.db")


# --- Forecast ledger ---------------------------------------------------------


def test_forecast_ledger_records_every_valid_research(tmp_path: Path) -> None:
    store = _store(tmp_path)
    fid = store.record_forecast(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-1:m-001",
        p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
        p_calibrated={"home": "0.5", "draw": "0.3", "away": "0.2"},
        calibration_version="identity-v0",
        provenance={
            "model": "zai/glm-5.2",
            "prompt_hash": "sha256:aa",
            "config_revision": "fcb3f3b",
            "research_schema_version": 2,
        },
        q_mid={"home": "0.52", "draw": "0.30", "away": "0.18"},
        best_bid={"home": "0.50", "draw": "0.28", "away": "0.16"},
        best_ask={"home": "0.54", "draw": "0.32", "away": "0.20"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
    )
    assert fid > 0
    rows = store.forecast_records()
    assert len(rows) == 1
    row = rows[0]
    assert row["market_id"] == "m-001"
    assert row["p_raw"]["home"] == "0.5"
    assert row["provenance"]["model"] == "zai/glm-5.2"
    assert row["outcome"] is None  # unresolved until settlement


def test_forecast_settlement_computes_brier_logloss_and_q_benchmark(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    # R1 (PR #118 P0-4): q_mid is frozen at join time; settlement
    # takes ONLY the winning outcome.
    fid = store.record_forecast(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-2:m-001",
        p_raw={"home": "0.6", "draw": "0.3", "away": "0.1"},
        p_calibrated={"home": "0.6", "draw": "0.3", "away": "0.1"},
        calibration_version="identity-v0",
        provenance={"model": "m", "prompt_hash": "h", "config_revision": "c",
                    "research_schema_version": 2},
        q_mid={"home": "0.5", "draw": "0.3", "away": "0.2"},
        best_bid={"home": "0.48", "draw": "0.27", "away": "0.16"},
        best_ask={"home": "0.52", "draw": "0.31", "away": "0.20"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
    )
    store.settle_forecast(forecast_id=fid, winning_outcome="home")
    row = store.forecast_records()[0]
    assert row["outcome"] == "home"
    # Brier (multiclass, one-hot vs p): sum over outcomes of (p - y)^2
    expected_brier = (Decimal("0.4") ** 2) + (Decimal("0.3") ** 2) + (Decimal("0.1") ** 2)
    assert Decimal(row["brier_score"]) == pytest.approx(
        expected_brier, abs=Decimal("0.000001")
    )
    # LogLoss = -ln(p_win)
    import math
    assert Decimal(row["log_loss"]) == pytest.approx(
        Decimal(str(-math.log(0.6))), abs=Decimal("0.000001")
    )
    # market benchmark columns
    assert Decimal(row["market_brier_score"]) == pytest.approx(
        (Decimal("0.5") ** 2) + (Decimal("0.3") ** 2) + (Decimal("0.2") ** 2),
        abs=Decimal("0.000001"),
    )
    assert Decimal(row["market_log_loss"]) == pytest.approx(
        Decimal(str(-math.log(0.5))), abs=Decimal("0.000001")
    )


def test_forecast_settlement_is_idempotent_and_fail_closed(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    fid = store.record_forecast(
        market_id="m-001",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-3:m-001",
        p_raw={"home": "0.6", "draw": "0.3", "away": "0.1"},
        p_calibrated={"home": "0.6", "draw": "0.3", "away": "0.1"},
        calibration_version="identity-v0",
        provenance={"model": "m", "prompt_hash": "h", "config_revision": "c",
                    "research_schema_version": 2},
        q_mid={"home": "0.5", "draw": "0.3", "away": "0.2"},
        best_bid={"home": "0.48", "draw": "0.27", "away": "0.16"},
        best_ask={"home": "0.52", "draw": "0.31", "away": "0.20"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
    )
    store.settle_forecast(forecast_id=fid, winning_outcome="home")
    with pytest.raises(ValueError):
        # conflicting double settlement
        store.settle_forecast(forecast_id=fid, winning_outcome="away")
    assert len(store.forecast_records()) == 1
    assert store.forecast_records()[0]["outcome"] == "home"


# --- Counterfactual ledger -----------------------------------------------------------


def test_counterfactual_ledger_records_counterfactual_for_every_outcome(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    ids = []
    for outcome, ask in (("home", "0.52"), ("draw", "0.31"), ("away", "0.20")):
        ids.append(
            store.record_counterfactual(
                market_id="m-001",
                decision_ts=TS,
                snapshot_ts=TS,
                snapshot_id=None,
                lineage_key=f"run-4:m-001:{outcome}",
                outcome=outcome,
                q_mid={"home": "0.5155", "draw": "0.2990", "away": "0.1856"},
                best_bid={"home": "0.48", "draw": "0.27", "away": "0.16"},
                best_ask={"home": "0.52", "draw": "0.31", "away": "0.20"},
                entry_cost=f"{Decimal(ask) * Decimal('1.01'):.4f}",
                p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
                p_trade={"home": "0.5", "draw": "0.3", "away": "0.2"},
                forecast_edge="0.0100",
                net_edge="-0.0052",
                counterfactual_size="0",
                counterfactual_stake="0.00",
            )
        )
    assert all(i > 0 for i in ids)
    rows = store.counterfactual_records(market_id="m-001")
    assert len(rows) == 3
    assert {r["outcome"] for r in rows} == {"home", "draw", "away"}
    assert all(r["settled_pnl"] is None for r in rows)


def test_counterfactual_settlement_computes_counterfactual_pnl(tmp_path: Path) -> None:
    store = _store(tmp_path)
    sid = store.record_counterfactual(
        market_id="m-002",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-5:m-002:home",
        outcome="home",
        q_mid={"home": "0.5", "draw": "0.3", "away": "0.2"},
        best_bid={"home": "0.48", "draw": "0.27", "away": "0.16"},
        best_ask={"home": "0.52", "draw": "0.31", "away": "0.20"},
        entry_cost="0.5252",
        p_raw={"home": "0.6", "draw": "0.3", "away": "0.1"},
        p_trade={"home": "0.6", "draw": "0.3", "away": "0.1"},
        forecast_edge="0.1000",
        net_edge="0.0748",
        counterfactual_size="100",
        counterfactual_stake="52.52",
    )
    store.settle_counterfactual(counterfactual_id=sid, winning_outcome="home")
    row = store.counterfactual_records(market_id="m-002")[0]
    # win: payout 100 - stake 52.52
    assert Decimal(row["settled_pnl"]) == pytest.approx(
        Decimal("47.48"), abs=Decimal("0.000001")
    )
    store.record_counterfactual(  # losing counterfactual
        market_id="m-003",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-6:m-003:away",
        outcome="away",
        q_mid={"home": "0.5", "draw": "0.3", "away": "0.2"},
        best_bid={"home": "0.48", "draw": "0.27", "away": "0.16"},
        best_ask={"home": "0.52", "draw": "0.31", "away": "0.20"},
        entry_cost="0.2020",
        p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
        p_trade={"home": "0.5", "draw": "0.3", "away": "0.2"},
        forecast_edge="0.0000",
        net_edge="-0.0020",
        counterfactual_size="50",
        counterfactual_stake="10.10",
    )
    rows = store.counterfactual_records(market_id="m-003")
    store.settle_counterfactual(counterfactual_id=rows[0]["id"], winning_outcome="home")
    assert Decimal(store.counterfactual_records(market_id="m-003")[0]["settled_pnl"]) == (
        Decimal("-10.10")
    )


# --- Executed ledger ---------------------------------------------------------


def test_executed_ledger_records_fill_slippage_fee_pnl_and_edge_realization(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    eid = store.record_executed(
        market_id="m-004",
        decision_ts=TS,
        snapshot_ts=TS,
        snapshot_id=None,
        lineage_key="run-7:m-004:home",
        outcome="home",
        planned_entry_cost="0.5252",
        net_edge="0.0748",
        size="100",
        fill_price="0.5400",
        fee="0.30",
    )
    store.settle_executed(
        executed_id=eid,
        winning_outcome="home",
        realized_pnl="45.30",
    )
    row = store.executed_records()[0]
    assert Decimal(row["slippage"]) == pytest.approx(
        Decimal("0.54") - Decimal("0.5252"), abs=Decimal("0.000001")
    )
    assert Decimal(row["fee"]) == Decimal("0.30")
    assert Decimal(row["realized_pnl"]) == Decimal("45.30")
    # edge realization: realized pnl per share vs planned net edge
    assert Decimal(row["edge_realized"]) == pytest.approx(
        Decimal("45.30") / Decimal("100"), abs=Decimal("0.000001")
    )
    assert row["settled_at"] is not None


def test_ledgers_are_append_only_no_delete_api(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.record_forecast(
        market_id="m-005",
        decision_ts=TS2,
        snapshot_ts=TS2,
        snapshot_id=None,
        lineage_key="run-8:m-005",
        p_raw={"home": "0.4", "draw": "0.3", "away": "0.3"},
        q_mid={"home": "0.4", "draw": "0.3", "away": "0.3"},
        best_bid={"home": "0.38", "draw": "0.28", "away": "0.28"},
        best_ask={"home": "0.42", "draw": "0.32", "away": "0.32"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
        p_calibrated={"home": "0.4", "draw": "0.3", "away": "0.3"},
        calibration_version="identity-v0",
        provenance={"model": "m", "prompt_hash": "h", "config_revision": "c",
                    "research_schema_version": 2},
    )
    # no delete/update entry points exist on the public surface
    public = [name for name in dir(store) if not name.startswith("_")]
    assert not any("delete" in name or "remove" in name for name in public)
    assert len(store.forecast_records()) == 1
