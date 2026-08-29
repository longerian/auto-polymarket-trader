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


# ---------------------------------------------------------------------------
# P0-2: paper baseline path never builds the live gateway
# ---------------------------------------------------------------------------

_V2_TOML = """
[risk]
per_match_fraction = "0.01"
per_match_cap_usd = "8"
daily_fraction = "0.05"
daily_cap_usd = "40"
unresolved_fraction = "0.08"
unresolved_cap_usd = "62"

[trading]
mode = "manual"
strategy_mode = "conservative"
t24_hours = 24
t2_hours = 2

[competitions]
codes = ["epl"]

[strategy_v2]
enabled = true
"""


def _v2_config_path(tmp_path: Path) -> Path:
    path = tmp_path / "v2-config.toml"
    path.write_text(_V2_TOML, encoding="utf-8")
    return path


def _unavailable_live():
    from trader.polymarket_live import CredentialInitializationError

    raise CredentialInitializationError("live credentials missing")


def _wire_run(app, *, prepare: bool):
    """(Optionally prepare and) wire a T24 run's v2 research artifact
    + delegation receipt."""
    if prepare:
        app.daily_prepare(hours=48)
    run_dir = next(
        path for path in sorted((app.runs_dir).iterdir()) if path.is_dir()
    )
    research = dict(RESEARCH_V2)
    (run_dir / "research" / "m001.json").write_text(
        json.dumps(research), encoding="utf-8"
    )
    (run_dir / "delegations.jsonl").write_text(
        json.dumps(_receipt_line(run_id=run_dir.name)) + "\n",
        encoding="utf-8",
    )
    app.storage.sync_remote_state(
        [], [], [], datetime.now(UTC),
        account={"cash": "1000", "position_value": "0", "equity": "1000"},
    )
    return run_dir


def _paper_book_counts(app) -> tuple[int, int]:
    conn = app.storage.conn
    v1 = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchone()[0]
    v2 = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchone()[0]
    return v1, v2


def _near_future_market():
    from trader.models import FootballMarket, Outcome, OutcomeQuote

    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=Outcome(outcome),
            token_id=f"tok-{outcome}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
            min_order_size=Decimal("5"),
            tick_size=Decimal("0.01"),
        )

    return FootballMarket(
        market_id="m1",
        event_id="event-m1",
        question="Who wins?",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=datetime.now(UTC) + timedelta(hours=30),
        rules="90 minutes",
        rules_verified=True,
        quotes=(
            quote(Outcome.HOME.value, "0.48", "0.52"),
            quote(Outcome.DRAW.value, "0.26", "0.30"),
            quote(Outcome.AWAY.value, "0.16", "0.20"),
        ),
    )


def test_p0_2_daily_finalize_cli_lands_both_paper_books_without_live(
    tmp_path, monkeypatch
):
    from test_end_to_end import FakePublic
    from trader.cli import CodexTraderApp, main

    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )
    app = CodexTraderApp(
        config_path=_v2_config_path(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_near_future_market()),
        live_builder=_unavailable_live,
    )
    run_dir = _wire_run(app, prepare=True)

    assert main(["daily-finalize", "--run", run_dir.name], app=app) == 0

    plan = json.loads(
        (run_dir / "strategy-plan.json").read_text(encoding="utf-8")
    )
    assert "live preflight unavailable" not in json.dumps(plan)
    assert plan["candidates"][0]["decision"] == "recommend", plan[
        "candidates"
    ][0].get("blockers")
    v1, v2 = _paper_book_counts(app)
    assert (v1, v2) == (1, 1)
    v2_decisions = json.loads(
        (run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_decisions[0]["status"] == "paper_order"

    # the REAL live preflight keeps failing closed — the unavailable
    # gateway still decides live execution
    from trader.cli import _CodexWorkflowActions
    from trader.polymarket_live import CredentialInitializationError

    actions = _CodexWorkflowActions(app)
    strategy_rows = app.storage.conn.execute(
        "SELECT id FROM strategies ORDER BY id"
    ).fetchall()
    with pytest.raises(CredentialInitializationError):
        actions.preflight(strategy_rows[0]["id"], datetime.now(UTC))


def test_p0_2_daily_run_operations_finalize_lands_both_paper_books(
    tmp_path, monkeypatch
):
    from test_end_to_end import FakePublic
    from trader.cli import CodexTraderApp

    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )
    app = CodexTraderApp(
        config_path=_v2_config_path(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_near_future_market()),
        live_builder=_unavailable_live,
    )
    created = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=True,
    )
    assert created["required_action"] == "research_t24"
    run_dir = _wire_run(app, prepare=False)

    resumed = app.daily_run(
        workflow_id=created["workflow_id"],
        source="automation",
        hours=48,
        remote_writes_allowed=True,
    )

    v1, v2 = _paper_book_counts(app)
    assert (v1, v2) == (1, 1), resumed
    assert (run_dir / "strategy-plan.json").is_file()
    v2_decisions = json.loads(
        (run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_decisions[0]["status"] == "paper_order"
