"""R5 review regressions (PR #118, issue #110).

Locks the R5 blocking-review correctness/SSOT contract:

P0-1 True dual Paper execution: v1.1.1 AND EDGE_SIZED_V2 both land a
       canonical paper order + confirmed paper fill (same deterministic
       fill/fee rules via ONE shared adapter); the A/B rollout is
       forced paper-only regardless of the global paper flag.
P0-2 Head-to-head pairs by the SAME forward cohort (market_id +
       exact frozen market_snapshot_id), baseline strictly
       football_1x2_bounded_loss/1.1.1, challenger strictly
       EDGE_SIZED_V2, comparable paper net P&L/ROI/drawdown metrics;
       decision-only accuracy is reported separately, never against
       P&L. Historical dirty rows (legacy / v1.0) are excluded.
P0-3 The v1/auto daily risk authority is CUMULATIVE daily-originated:
       settlement never releases same-day originated budget.
P0-4 Snapshot identity is a structural freeze: ONE finalize resolves
       ONE snapshot per candidate and threads the SAME frozen
       (snapshot_id, captured_at, market) into v1 persist AND the v2
       pipeline; save_strategy / v2 commitment verify the given id and
       never re-resolve "latest".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.config import AppConfig, StrategyV2Config
from trader.ledgers import LedgerStore
from trader.models import FootballMarket, Outcome, OutcomeQuote

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
SNAPSHOT_TS = NOW - timedelta(seconds=60)

EVIDENCE = [
    {
        "claim": "home side has full squad",
        "source_url": "https://example.com/news",
        "source_name": "Example",
    },
    {
        "claim": "away key midfielder suspended",
        "source_url": "https://other.example.com/news",
        "source_name": "Other",
    },
]

RESEARCH_V2 = {
    "market_id": "m1",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.75", "draw": "0.15", "away": "0.10"},
    "confidence": "medium",
    "evidence": EVIDENCE,
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}


def _market(market_id: str = "m1") -> FootballMarket:
    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"tok-{outcome.value}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
        )

    return FootballMarket(
        market_id=market_id,
        event_id=f"event-{market_id}",
        question="Who wins?",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(hours=5),
        rules="90 minutes",
        rules_verified=True,
        quotes=(
            quote(Outcome.HOME, "0.48", "0.52"),
            quote(Outcome.DRAW, "0.26", "0.30"),
            quote(Outcome.AWAY, "0.16", "0.20"),
        ),
    )


def _config(**v2_overrides) -> AppConfig:
    from trader.config import (
        AutoTradingConfig,
        CompetitionConfig,
        RiskConfig,
    )
    from trader.models import ExecutionMode

    overrides = {"enabled": True}
    overrides.update(v2_overrides)
    return AppConfig(
        risk=RiskConfig(),
        trading={"mode": ExecutionMode.AUTO, "strategy_mode": "conservative"},
        auto_trading=AutoTradingConfig(enabled=True),
        competitions=CompetitionConfig(codes=("epl",)),
        strategy_v2=StrategyV2Config(**overrides),
    )


def _receipt_line(
    *,
    run_id: str,
    candidate_key: str = "m001",
    effective_model: str = "zai/glm-5.2",
) -> dict:
    record = {
        "task_id": f"{run_id}-t24-{candidate_key}",
        "phase": "t24_research",
        "subject_id": candidate_key,
        "run_id": run_id,
        "workflow_id": f"wf-{run_id}",
        "dispatch_id": "dispatch-1",
        "attempt": 1,
        "requested_model": "kimi/k3",
        "effective_model": effective_model,
        "status": "completed_valid",
        "validation_result": "valid",
        "output_artifact": f"runs/{run_id}/research/{candidate_key}.json",
        "started_at": NOW.isoformat(),
        "finished_at": NOW.isoformat(),
        "fallback_used": True,
        "fallback_layer": "native_provider",
        "fallback_reason": "provider",
    }
    return record


class _FakePublic:
    def __init__(self, markets):
        self.markets = list(markets)

    def scan(self, codes, *, starts_after, starts_before):
        return list(self.markets)

    def refresh_market(self, market_id, *, event_id, league):
        return next(m for m in self.markets if m.market_id == market_id)

    def resolve_market(self, market_id, *, event_id, league):
        return SimpleNamespace(
            market_id="m1",
            winning_outcome=Outcome.HOME,
            resolved_at=NOW + timedelta(hours=6),
            source_payload={},
        )


def _initialized_storage(path=None):
    from trader.storage import Storage

    storage = (
        Storage.open(Path(path)) if path else Storage.open(Path(":memory:"))
    )
    storage.initialize(_config().strategies)
    return storage


def _prepare_run(tmp_path, storage, *, research=None, prepare_now=NOW):
    from trader.daily import prepare_daily_run

    result = prepare_daily_run(
        storage,
        _FakePublic([_market("m1")]),
        ("epl",),
        tmp_path / "runs",
        24,
        prepare_now,
    )
    (result.research_dir / "m001.json").write_text(
        json.dumps(research or RESEARCH_V2), encoding="utf-8"
    )
    storage.sync_remote_state(
        [], [], [], NOW, account={"cash": "500", "position_value": "0",
                                  "equity": "500"}
    )
    ledger = tmp_path / "runs" / result.run_id / "delegations.jsonl"
    ledger.write_text(
        json.dumps(_receipt_line(run_id=result.run_id)) + "\n",
        encoding="utf-8",
    )
    return result


def _preflight_ok(strategy_id, now):
    return SimpleNamespace(
        ready=True,
        blockers=(),
        limit_price=Decimal("0.52"),
        current_ask=Decimal("0.52"),
        min_order_size=Decimal("5"),
        minimum_required_cost=Decimal("2.60"),
        risk_budget=Decimal("5"),
        target_size=Decimal("9"),
        max_loss=Decimal("4.68"),
        profit_if_hit=Decimal("4.32"),
        max_loss_fraction=Decimal("0.20"),
        reference_capital=Decimal("500"),
        cash_reserve=Decimal("0"),
    )


# ---------------------------------------------------------------------------
# P0-4: one finalize resolves ONE frozen snapshot per candidate
# ---------------------------------------------------------------------------


def test_finalize_freezes_one_snapshot_identity(tmp_path, monkeypatch) -> None:
    """A NEWER snapshot inserted mid-finalize (after the v1 decision,
    before the v2 pass) must NOT be picked up: both books reference the
    SAME frozen (snapshot_id, captured_at, market) resolved once at
    finalize start."""
    from trader.daily import finalize_daily_run

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)

    frozen_id, frozen_at, _frozen_market = storage.latest_market_snapshot("m1")

    # preflight side effect: a NEWER snapshot with DIFFERENT quotes
    # lands between the v1 decision loop and the v2 pass
    calls = {"n": 0}

    def preflight(strategy_id, now):
        calls["n"] += 1
        newer = _market("m1").model_copy(deep=True)
        newer.quotes[0].best_bid = Decimal("0.10")
        newer.quotes[0].best_ask = Decimal("0.12")
        storage.save_market_snapshot(
            newer, captured_at=NOW + timedelta(seconds=30)
        )
        return _preflight_ok(strategy_id, now)

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=preflight,
    )
    assert calls["n"] >= 1
    # a newer snapshot now exists but was NOT used by either book
    newest = storage.conn.execute(
        "SELECT id FROM market_snapshots WHERE market_id='m1'"
        " ORDER BY captured_at DESC, id DESC LIMIT 1"
    ).fetchone()
    assert newest["id"] != frozen_id

    v1_strategy = storage.conn.execute(
        """
        SELECT s.id, s.market_snapshot_id FROM strategies s
        WHERE s.id NOT LIKE 'edge-sized-v2:%'
        """
    ).fetchall()
    assert v1_strategy
    assert all(
        row["market_snapshot_id"] == frozen_id for row in v1_strategy
    ), "v1 strategies must bind the FROZEN snapshot, not re-resolved latest"

    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert v2[0]["snapshot_id"] == frozen_id

    ledgers = LedgerStore(ledgers_path)
    forecast = ledgers.forecast_records(market_id="m1")[0]
    assert forecast["snapshot_id"] == frozen_id
    snapshot_ask = {
        q["outcome"]: q["best_ask"]
        for q in json.loads(_frozen_market.model_dump_json())["quotes"]
    }
    assert forecast["best_ask"] == snapshot_ask
    v2_strategy = storage.conn.execute(
        "SELECT market_snapshot_id FROM strategies"
        " WHERE id LIKE 'edge-sized-v2:%'"
    ).fetchall()
    assert v2_strategy
    assert all(
        row["market_snapshot_id"] == frozen_id for row in v2_strategy
    )


# ---------------------------------------------------------------------------
# P0-1: true dual Paper execution (canonical paper order + fill on BOTH
# sides, forced paper-only in the A/B rollout)
# ---------------------------------------------------------------------------


def _finalize_prepared(tmp_path, storage, prepared, monkeypatch, at=NOW):
    from trader.daily import finalize_daily_run

    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)
    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=at,
        preflight_strategy=_preflight_ok,
    )
    return result, ledgers_path


def test_dual_paper_both_sides_have_canonical_paper_order_and_fill(
    tmp_path, monkeypatch
) -> None:
    from trader.fees import PlatformFeeDescriptor, platform_fee
    from trader.paper_execution import paper_fill_quote
    from trader.strategy_versions import ImplementationGeneration

    config = _config()
    # the A/B rollout must NOT depend on the global paper flag
    assert config.trading.paper_trading is False

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    result, _ = _finalize_prepared(tmp_path, storage, prepared, monkeypatch)
    assert result.plan.candidates[0].decision == "recommend"

    gen = ImplementationGeneration.EDGE_SIZED_V2.value
    orders = storage.conn.execute(
        "SELECT o.id, o.idempotency_key, o.status, o.remote_order_id,"
        " o.payload_json FROM orders o"
    ).fetchall()
    assert orders, "finalize must land paper orders"
    by_key = {}
    for row in orders:
        payload = json.loads(row["payload_json"])
        by_key[row["idempotency_key"]] = (row, payload)

    # BOTH sides carry canonical paper identity: status PAPER,
    # paper- remote id, paper_trading payload flag
    v2_rows = [
        (row, payload)
        for row, payload in by_key.values()
        if payload.get("generation") == gen
    ]
    v1_rows = [
        (row, payload)
        for row, payload in by_key.values()
        if payload.get("generation") != gen
    ]
    assert len(v2_rows) == 1, "v2 challenger must land a paper order"
    assert len(v1_rows) == 1, "v1.1.1 baseline must land a paper order"
    for row, payload in (*v1_rows, *v2_rows):
        assert row["status"] == "PAPER"
        assert row["remote_order_id"].startswith("paper-")
        assert payload["paper_trading"] is True
        assert payload["max_loss"]

    # BOTH sides have a CONFIRMED canonical fill at the frozen best ask
    # with the SHARED platform-fee model
    market = _market("m1")
    descriptor = PlatformFeeDescriptor(
        rate=config.strategy_v2.paper_fee_rate,
        exponent=config.strategy_v2.paper_fee_exponent,
        taker_only=config.strategy_v2.paper_fee_taker_only,
    )
    for row, payload in (*v1_rows, *v2_rows):
        fills = storage.conn.execute(
            "SELECT * FROM order_fills WHERE order_id = ? AND status ="
            " 'confirmed'",
            (row["id"],),
        ).fetchall()
        assert len(fills) == 1
        fill = fills[0]
        assert Decimal(fill["side"] == "BUY" and fill["price"]) == (
            Decimal("0.52")
        )
        assert fill["liquidity_role"] == "taker"
        expected_fee = platform_fee(
            descriptor,
            price=Decimal(fill["price"]),
            shares=Decimal(fill["size"]),
            liquidity_role="taker",
        )
        assert Decimal(fill["fee_amount"]) == expected_fee

    # retry adds nothing (deterministic idempotency)
    _finalize_prepared(tmp_path, storage, prepared, monkeypatch, NOW + timedelta(minutes=5))
    count = storage.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    fill_count = storage.conn.execute(
        "SELECT COUNT(*) FROM order_fills"
    ).fetchone()[0]
    assert count == 2
    assert fill_count == 2


def test_dual_paper_settlement_gives_both_sides_real_net_pnl(
    tmp_path, monkeypatch
) -> None:
    from trader.pipeline_v2 import StrategyV2SettlementHook
    from trader.settlement import SettlementService
    from trader.strategy_versions import ImplementationGeneration

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize_prepared(tmp_path, storage, prepared, monkeypatch)
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")

    SettlementService(storage, _FakePublic([_market("m1")])).settle(
        NOW + timedelta(hours=6),
        "m1",
        strategy_v2_settlement=StrategyV2SettlementHook(
            _config(), ledgers, storage=storage
        ),
    )
    results = storage.conn.execute(
        """
        SELECT sr.strategy_id, sr.execution_status, sr.realized_pnl,
               sr.executed_cost, sr.fee_amount,
               json_extract(s.payload_json, '$.generation') AS generation
        FROM strategy_results sr JOIN strategies s ON s.id = sr.strategy_id
        WHERE sr.market_id = 'm1'
        """
    ).fetchall()
    gen = ImplementationGeneration.EDGE_SIZED_V2.value
    by_gen = {row["generation"]: row for row in results}
    assert set(by_gen) == {None, gen}
    for row in results:
        # both books settled with REAL net paper P&L (fill + fee), not
        # a decision-only not_executed row
        assert row["realized_pnl"] is not None
        assert Decimal(row["fee_amount"]) is not None
        assert Decimal(row["executed_cost"]) > 0
    # home wins: BUY home at 0.52 → positive net P&L on both books
    assert Decimal(by_gen[None]["realized_pnl"]) > 0
    assert Decimal(by_gen[gen]["realized_pnl"]) > 0
