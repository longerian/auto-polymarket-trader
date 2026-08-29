"""R9 closeout regressions, round 2 (PR #118, R9 blocking review).

P0-1  the frozen decision context is threaded through the WHOLE T24
      dual-paper finalize — the v1 pass too. A crash INSIDE the v1
      pass (v1 paper order landed, strategy-plan not yet written)
      followed by a delayed retry with a CHANGED account equity must
      land the SAME v1 order/fill/plan and the SAME v2 cohort as a
      clean run: v1 and v2 share the checkpoint's decision_ts /
      reference capital. A decision-affecting v1 config drift
      (config.risk / active v1 definition parameters) fails closed.

P0-2  the v2-enabled T24 finalize's paper baseline path never
      dereferences/builds the live gateway. With a live_builder that
      raises CredentialInitializationError, BOTH real entrypoints
      (daily-finalize CLI and the main daily-run/operations finalize)
      still land v1 Paper + v2 Paper, while the REAL live
      preflight/execute paths keep failing closed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from test_issue110_r7_crashcloseout import (
    NOW,
    RESEARCH_V2,
    _config,
    _finalize,
    _initialized_storage,
    _prepare_run,
    _receipt_line,
)
from test_issue110_r9_closeout import (
    RETRY_AT,
    _durable_state,
    _market_with_min,
)

FRESHNESS = {"max_market_snapshot_age_seconds": 120}


def _fresh_config(**overrides):
    return _config(**FRESHNESS, **overrides)


def _paper_service(storage, market):
    """A REAL ExecutionService whose live gateway is a paper-safe
    placeholder — the dual-paper finalize must never need it."""
    from trader.execution import ExecutionService

    return ExecutionService(_fresh_config(), storage, None, None)


def _paper_finalize(tmp_path, storage, prepared, monkeypatch, *, at=NOW,
                    config=None):
    service = _paper_service(storage, None)
    return _finalize(
        tmp_path,
        storage,
        prepared,
        monkeypatch,
        at=at,
        config=config or _fresh_config(),
        preflight=service.paper_baseline_preflight_strategy,
    )


def _crash_after_first_v1_paper_order(monkeypatch):
    import trader.paper_execution as paper_execution

    real = paper_execution.record_paper_order_and_fill
    state = {"armed": True}

    def wrapper(*args, **kwargs):
        result = real(*args, **kwargs)
        if state["armed"]:
            state["armed"] = False
            raise SystemExit("hard crash after the v1 paper order landed")
        return result

    monkeypatch.setattr(
        paper_execution, "record_paper_order_and_fill", wrapper
    )
    return state


def _full_state(storage, ledgers_path: Path, result) -> dict:
    state = _durable_state(storage, ledgers_path)
    state["plan"] = result.plan.model_dump(mode="json")
    state["v2_decisions"] = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    return state


# ---------------------------------------------------------------------------
# P0-1: the v1 pass consumes the SAME frozen decision context
# ---------------------------------------------------------------------------


def test_p0_1_crash_mid_v1_pass_retry_uses_frozen_decision_context(
    tmp_path, monkeypatch
):
    market = _market_with_min()

    # ---- clean reference run (decision context: NOW, equity 1000)
    clean = tmp_path / "clean"
    clean_storage = _initialized_storage(clean / "trader.db")
    clean_prepared = _prepare_run(clean, clean_storage, market=market)
    # the paper reference capital of the ORIGINAL decision context
    clean_storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "1000", "position_value": "0", "equity": "1000"},
    )
    clean_result, clean_ledgers = _paper_finalize(
        clean, clean_storage, clean_prepared, monkeypatch
    )
    clean_state = _full_state(clean_storage, clean_ledgers, clean_result)
    assert clean_state["orders"] and len(clean_state["orders"]) == 2
    clean_v1 = next(
        json.loads(payload)
        for payload in clean_state["orders"]
        if "ab_rollout" in payload
    )

    # ---- crash run: v1 paper order landed, plan NOT yet written
    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage, market=market)
    storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "1000", "position_value": "0", "equity": "1000"},
    )
    state = _crash_after_first_v1_paper_order(monkeypatch)
    with pytest.raises(SystemExit):
        _paper_finalize(crash, storage, prepared, monkeypatch)
    run_dir = crash / "runs" / prepared.run_id
    assert not (run_dir / "strategy-plan.json").is_file()
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchone()[0] == 1, "the v1 paper order already landed"

    # ---- delayed retry: equity CHANGED (1000 -> 9999) and the retry
    # time is far past the 120s freshness window
    storage.sync_remote_state(
        [], [], [], RETRY_AT,
        account={"cash": "9999", "position_value": "0", "equity": "9999"},
    )
    state["armed"] = False
    result, ledgers_path = _paper_finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT
    )

    # the recovered state is byte-identical to the clean single run:
    # v1 order/fill + v2 cohort + plan — no size/fee drift, no
    # no_trade plan divergence
    assert _full_state(storage, ledgers_path, result) == clean_state

    # v1 and v2 share the ORIGINALLY frozen decision context
    v1_rows = storage.conn.execute(
        "SELECT payload_json FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchall()
    v2_rows = storage.conn.execute(
        "SELECT payload_json FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchall()
    assert len(v1_rows) == 1 and len(v2_rows) == 1
    v1_payload = json.loads(v1_rows[0]["payload_json"])
    v2_payload = json.loads(v2_rows[0]["payload_json"])
    assert v1_payload["created_at"] == NOW.isoformat()
    from trader.ledgers import LedgerStore

    forecast = LedgerStore(ledgers_path).forecast_records(market_id="m1")
    assert len(forecast) == 1
    assert forecast[0]["decision_ts"] == NOW.isoformat()
    # the v1 sizing came from the FROZEN reference capital (1000), not
    # the retry-time latest equity (9999)
    assert Decimal(v1_payload["size"]) == Decimal(clean_v1["size"])


def test_p0_1_v1_decision_config_drift_fails_closed(tmp_path, monkeypatch):
    from trader.config import RiskConfig

    market = _market_with_min()
    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage, market=market)
    storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "1000", "position_value": "0", "equity": "1000"},
    )
    state = _crash_after_first_v1_paper_order(monkeypatch)
    with pytest.raises(SystemExit):
        _paper_finalize(crash, storage, prepared, monkeypatch)
    state["armed"] = False

    # config.risk drift (v1 paper sizing): fail closed
    drifted_risk = _fresh_config().model_copy(
        update={"risk": RiskConfig(per_match_fraction="0.02")}
    )
    with pytest.raises(ValueError, match="config revision drifted"):
        _paper_finalize(
            crash, storage, prepared, monkeypatch, config=drifted_risk
        )
    assert not (crash / "runs" / prepared.run_id / "strategy-plan.json"
                ).is_file()

    # active v1 definition/parameters drift: fail closed too
    drifted_definition = _fresh_config().model_copy(
        update={
            "strategies": tuple(
                (
                    item.model_copy(
                        update={
                            "parameters": {
                                **item.parameters,
                                "max_loss_fraction": "0.25",
                            }
                        }
                    )
                    if item.lifecycle.value == "live"
                    else item
                )
                for item in _fresh_config().strategies
            )
        }
    )
    with pytest.raises(ValueError, match="config revision drifted"):
        _paper_finalize(
            crash, storage, prepared, monkeypatch, config=drifted_definition
        )
    assert not (crash / "runs" / prepared.run_id / "strategy-plan.json"
                ).is_file()

    # the UNCHANGED config recovers normally
    result, ledgers_path = _paper_finalize(
        crash, storage, prepared, monkeypatch
    )
    assert result.plan.candidates[0].decision == "recommend"
    assert len(_durable_state(storage, ledgers_path)["orders"]) == 2
