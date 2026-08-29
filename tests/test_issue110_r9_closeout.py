"""R9 correctness/closeout regressions (PR #118, R8 blocking review).

P0-1  the finalize checkpoint (frozen-snapshots.json) persists the
      COMPLETE immutable decision context — decision_ts + frozen
      snapshot ids + reference equity + strategy_v2 config revision.
      Recovery of a PARTIALLY-written v2 pass re-runs with the
      ORIGINAL decision_ts/equity (never retry-now / re-latest), so a
      delayed retry is exactly-once even past the freshness window,
      and a config revision drift fails closed instead of silently
      recomputing a different A/B decision.

Failure-injection matrix (all must converge to the clean-run cohort
with byte-identical decision_ts/size/order/fill):
  - crash right AFTER the Forecast ledger row commits
  - crash in the MIDDLE of the 3 Counterfactual rows
  - crash right AFTER the canonical v2 paper order/commitment
  - crash right BEFORE the Executed ledger projection
  - crash right AFTER the Executed ledger projection
"""

from __future__ import annotations

import inspect
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from test_issue110_r7_crashcloseout import (
    NOW,
    _config,
    _finalize,
    _initialized_storage,
    _prepare_run,
)

RETRY_AT = NOW + timedelta(minutes=40)  # far past the 120s freshness window


def _fresh_config(**overrides):
    # tiny freshness window: a retry-now join would be judged stale —
    # only the ORIGINALLY frozen decision_ts keeps the snapshot legal
    return _config(max_market_snapshot_age_seconds=120, **overrides)


def _crash_point(
    monkeypatch,
    *,
    module_cls,
    name,
    when,
    count=1,
):
    """Arm a SystemExit crash at an exact ledger/commitment write."""
    real = getattr(module_cls, name)
    state = {"armed": True, "calls": 0}

    def wrapper(self, *args, **kwargs):
        state["calls"] += 1
        hit = state["calls"] == count and state["armed"]
        if hit and when == "before":
            raise SystemExit(f"hard crash before {name} #{count}")
        result = real(self, *args, **kwargs)
        if hit and when == "after":
            raise SystemExit(f"hard crash after {name} #{count}")
        return result

    wrapper.state = state
    monkeypatch.setattr(module_cls, name, wrapper)
    return state


def _durable_state(storage, ledgers_path: Path) -> dict:
    from trader.ledgers import LedgerStore

    ledgers = LedgerStore(ledgers_path)
    forecasts = [
        {
            "market_id": row["market_id"],
            "decision_ts": row["decision_ts"],
            "snapshot_id": row["snapshot_id"],
            "selected_outcome": row["selected_outcome"],
        }
        for row in ledgers.forecast_records(market_id="m1")
    ]
    counterfactuals = sorted(
        (
            row["decision_ts"],
            row["outcome"],
            str(row["counterfactual_size"]),
            str(row["net_edge"]),
        )
        for row in ledgers.counterfactual_records(market_id="m1")
    )
    executed = sorted(
        (
            row["decision_ts"],
            row["outcome"],
            str(row["size"]),
            str(row["fill_price"]),
            str(row["fee"]),
        )
        for row in ledgers.executed_records(market_id="m1")
    )
    orders = sorted(
        row["payload_json"]
        for row in storage.conn.execute("SELECT payload_json FROM orders")
    )
    fills = sorted(
        (
            str(row["price"]),
            str(row["size"]),
            str(row["fee_amount"] or "0"),
        )
        for row in storage.conn.execute(
            "SELECT price, size, fee_amount FROM order_fills"
        )
    )
    return {
        "forecast": forecasts,
        "counterfactual": counterfactuals,
        "executed": executed,
        "orders": orders,
        "fills": fills,
    }


CRASH_POINTS = {
    "after_forecast": dict(
        module="trader.ledgers.LedgerStore",
        name="record_forecast",
        when="after",
    ),
    "mid_counterfactual": dict(
        module="trader.ledgers.LedgerStore",
        name="record_counterfactual",
        when="after",
        count=2,
    ),
    "after_canonical_order": dict(
        module="trader.storage.Storage",
        name="record_v2_paper_commitment",
        when="after",
    ),
    "before_executed": dict(
        module="trader.ledgers.LedgerStore",
        name="record_executed",
        when="before",
    ),
    "after_executed": dict(
        module="trader.ledgers.LedgerStore",
        name="record_executed",
        when="after",
    ),
}


@pytest.mark.parametrize("point", sorted(CRASH_POINTS))
def test_partial_v2_crash_retry_is_exactly_once_and_frozen_in_time(
    tmp_path, monkeypatch, point
):
    spec = CRASH_POINTS[point]
    module_name, _, class_name = spec["module"].rpartition(".")
    import importlib

    cls = getattr(importlib.import_module(module_name), class_name)

    # ---- clean reference run (original decision context: NOW, eq 500)
    clean = tmp_path / "clean"
    clean_storage = _initialized_storage(clean / "trader.db")
    clean_prepared = _prepare_run(clean, clean_storage)
    result_clean, clean_ledgers = _finalize(
        clean, clean_storage, clean_prepared, monkeypatch, config=_fresh_config()
    )
    clean_state = _durable_state(clean_storage, clean_ledgers)
    assert len(clean_state["forecast"]) == 1
    assert len(clean_state["counterfactual"]) == 3
    assert len(clean_state["executed"]) == 1
    assert len(clean_state["orders"]) == 2  # v1 paper + v2 paper
    assert len(clean_state["fills"]) == 2
    v2_clean = json.loads(
        (result_clean.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_clean[0]["status"] == "paper_order"

    # ---- crash run: identical context, hard crash mid-v2-pass
    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage)
    state = _crash_point(
        monkeypatch,
        module_cls=cls,
        name=spec["name"],
        when=spec["when"],
        count=spec.get("count", 1),
    )
    with pytest.raises(SystemExit):
        _finalize(crash, storage, prepared, monkeypatch, config=_fresh_config())
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # the checkpoint carries the COMPLETE immutable decision context
    checkpoint = json.loads(
        (crash / "runs" / prepared.run_id / "frozen-snapshots.json").read_text(
            encoding="utf-8"
        )
    )
    assert checkpoint["decision_ts"] == NOW.isoformat()
    assert Decimal(checkpoint["equity"]) == Decimal("500")
    assert checkpoint["config_revision"], "config revision must be frozen"
    from trader.config import strategy_v2_config_revision

    assert (
        checkpoint["config_revision"]
        == strategy_v2_config_revision(_fresh_config().strategy_v2)
    )

    # ---- delayed retry: account equity CHANGED and the retry time is
    # far past the 120s freshness window. The ORIGINAL frozen decision
    # context (decision_ts + equity) must drive the recovery.
    storage.sync_remote_state(
        [], [], [], RETRY_AT,
        account={"cash": "9999", "position_value": "0", "equity": "9999"},
    )
    state["armed"] = False
    result, ledgers_path = _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT, config=_fresh_config()
    )
    assert (result.run_dir / "v2-decisions.json").is_file()

    # exactly-once: full cohort, byte-identical to the clean run
    assert _durable_state(storage, ledgers_path) == clean_state
    v2_retry = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_retry[0]["status"] == "paper_order"
    assert v2_retry[0]["size"] == v2_clean[0]["size"]

    # a THIRD full retry adds nothing (idempotent completion)
    _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT + timedelta(minutes=1),
        config=_fresh_config(),
    )
    assert _durable_state(storage, ledgers_path) == clean_state


def test_config_revision_drift_fails_closed(tmp_path, monkeypatch):
    from trader.storage import Storage

    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage)
    state = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(crash, storage, prepared, monkeypatch, config=_fresh_config())
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # retry under a DRIFTED strategy_v2 config: fail closed, no silent
    # recomputation of a different A/B decision, artifact not landed
    drifted = _fresh_config(per_market_cap_usd="15")
    state["armed"] = False
    with pytest.raises(ValueError, match="config revision drifted"):
        _finalize(
            crash, storage, prepared, monkeypatch, at=RETRY_AT, config=drifted
        )
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # the SAME config recovers normally
    result, ledgers_path = _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT, config=_fresh_config()
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert len(_durable_state(storage, ledgers_path)["orders"]) == 2
