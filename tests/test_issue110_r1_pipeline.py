"""R1 (PR #118 P0-2): the v2 chain wired into the REAL pipeline.

``trader.pipeline_v2.run_v2_decision`` is the end-to-end caller used
when ``config.strategy_v2.enabled`` is on (default OFF):

    research artifact on disk (fail-closed load)
      -> Market Join (fixed look-ahead-fail-closed join)
      -> forecast ledger freeze (q fields at join time, idempotent)
      -> counterfactual ledger rows for every priceable outcome
      -> calibration + blend + edge engine + fractional Kelly
      -> risk v2 hard gate (daily-originated risk is never released)
      -> PAPER fill in the executed ledger (never live)
      -> settlement backfills outcomes/P&L only (q stays frozen)

These tests walk the real pipeline path (real LedgerStore sqlite
files, real config objects), not isolated module doubles.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from trader.calibration import ForecastProvenance
from trader.config import AppConfig, StrategyV2Config
from trader.ledgers import LedgerStore
from trader.models import FootballMarket, Outcome, OutcomeQuote
from trader.pipeline_v2 import (
    StrategyV2SettlementHook,
    V2PipelineError,
    run_v2_decision,
    settle_v2_market,
)

DECISION_TS = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
SNAPSHOT_TS = DECISION_TS - timedelta(seconds=60)

RESEARCH_PAYLOAD = {
    "market_id": "m-001",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.5", "draw": "0.3", "away": "0.2"},
    "confidence": "medium",
    "evidence": [
        {
            "claim": "home side has full squad",
            "source_url": "https://example.com/news",
            "source_name": "Example",
            "published_at": "2026-08-28T00:00:00+00:00",
        }
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}

PROVENANCE = ForecastProvenance(
    model="test-model",
    prompt_hash="sha256:deadbeef",
    config_revision="r1-test",
    research_schema_version=2,
    calibration_version="identity-v0",
)


class FakeOrdersConn:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, sql, params=()):
        rows = self._rows
        # R10 recovery-first lookup: no existing paper commitment
        if "idempotency_key = ?" in sql:
            rows = []
        if "substr(orders.created_at, 1, 10) = ?" in sql:
            rows = [r for r in rows if r["created_at"][:10] == params[0]]
        if "strategies.market_id = ?" in sql:
            rows = [r for r in rows if r["market_id"] == params[0]]
        return SimpleNamespace(
            fetchall=lambda: rows,
            fetchone=lambda: rows[0] if rows else None,
        )


class FakeStorage:
    """Only the surface ``evaluate_risk_v2`` touches (same double the
    risk-ordering suite uses). R2: plus a no-op canonical-commitment
    sink (the SSOT regression suite uses the real Storage)."""

    def __init__(self, *, rows=()):
        self.conn = FakeOrdersConn(list(rows))
        self.commitments: list[dict] = []

    def risk_totals(self, _day):
        return (Decimal("0"), Decimal("0"))

    def record_v2_paper_commitment(self, **kwargs):
        self.commitments.append(kwargs)


def _market(*, home_bid="0.38", home_ask="0.42", draw_bid="0.27",
            draw_ask="0.31", away_bid="0.16", away_ask="0.20") -> FootballMarket:
    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"tok-{outcome.value}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
        )

    return FootballMarket(
        market_id="m-001",
        event_id="e-001",
        question="Who wins?",
        competition="epl",
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff_at=datetime(2026, 8, 30, 15, 0, tzinfo=UTC),
        rules="90 minutes",
        rules_verified=True,
        quotes=(
            quote(Outcome.HOME, home_bid, home_ask),
            quote(Outcome.DRAW, draw_bid, draw_ask),
            quote(Outcome.AWAY, away_bid, away_ask),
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
        competitions=CompetitionConfig(codes=("mex",)),
        strategy_v2=StrategyV2Config(**overrides),
    )


def _artifact(tmp_path, payload=None) -> object:
    path = tmp_path / "m-001.json"
    path.write_text(
        json.dumps(payload or RESEARCH_PAYLOAD), encoding="utf-8"
    )
    return path


def _run(tmp_path, *, config=None, storage=None, market=None, artifact=None):
    return run_v2_decision(
        config=config or _config(),
        storage=storage or FakeStorage(),
        ledgers=LedgerStore(tmp_path / "ledgers.sqlite3"),
        market=market or _market(),
        research_artifact=artifact or RESEARCH_PAYLOAD,
        research_run_id="run-1",
        provenance=PROVENANCE,
        decision_ts=DECISION_TS,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )


def test_v2_disabled_by_default_keeps_v111_baseline() -> None:
    # Blocker 2 scope guard: v2 is a dual-track pipeline NEXT TO the
    # unchanged v1.1.1 baseline; the flag defaults OFF.
    assert StrategyV2Config().enabled is False
    assert _config().strategy_v2.enabled is True  # pipeline tests opt in


def test_r2_v2_disabled_pipeline_fails_closed(tmp_path) -> None:
    # R2 (PR #118 P0-1): enabled=False must NEVER produce a v2 paper
    # order — the pipeline entry point itself fails closed.
    with pytest.raises(V2PipelineError, match="disabled"):
        _run(tmp_path, config=_config(enabled=False))


def test_full_pipeline_paper_order_from_disk_artifact(tmp_path) -> None:
    storage = FakeStorage()
    decision = _run(tmp_path, artifact=_artifact(tmp_path), storage=storage)
    assert decision.status == "paper_order"
    assert decision.selected_outcome == "home"
    assert decision.net_edge is not None and decision.net_edge > 0
    assert decision.max_loss is not None and decision.max_loss > 0
    # R2 (PR #118 P0-3): the paper execution also lands a canonical
    # v2 risk commitment (single risk SSOT — see the SSOT regression
    # suite which runs this against the REAL Storage).
    assert len(storage.commitments) == 1
    assert storage.commitments[0]["max_loss"] == decision.max_loss

    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    forecast = ledgers.forecast_records(market_id="m-001")
    assert len(forecast) == 1
    # q fields frozen at JOIN time, not decision/settlement time
    assert forecast[0]["snapshot_ts"] == SNAPSHOT_TS.isoformat()
    assert forecast[0]["decision_ts"] == DECISION_TS.isoformat()
    assert forecast[0]["selected_outcome"] == "home"
    assert forecast[0]["calibration_version"] == "identity-v0"

    counterfactual = ledgers.counterfactual_records(market_id="m-001")
    assert sorted(r["outcome"] for r in counterfactual) == [
        "away", "draw", "home",
    ]
    # only the tradeable positive-edge outcome has a counterfactual size
    sized = [r for r in counterfactual if Decimal(r["counterfactual_size"]) > 0]
    assert [r["outcome"] for r in sized] == ["home"]

    executed = ledgers.executed_records(market_id="m-001")
    assert len(executed) == 1
    assert executed[0]["outcome"] == "home"
    assert Decimal(executed[0]["size"]) == decision.size
    assert Decimal(executed[0]["fill_price"]) == Decimal("0.42")  # executable best ask


def test_pipeline_is_lineage_idempotent(tmp_path) -> None:
    first = _run(tmp_path, artifact=_artifact(tmp_path))
    second = _run(tmp_path, artifact=_artifact(tmp_path))
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert second.forecast_id == first.forecast_id
    assert second.executed_id == first.executed_id
    assert len(ledgers.forecast_records()) == 1
    assert len(ledgers.counterfactual_records()) == 3
    assert len(ledgers.executed_records()) == 1


def test_no_edge_keeps_data_but_no_order(tmp_path) -> None:
    # market prices home richly: no positive net edge anywhere
    market = _market(home_bid="0.55", home_ask="0.58",
                     draw_bid="0.27", draw_ask="0.31",
                     away_bid="0.16", away_ask="0.20")
    decision = _run(tmp_path, market=market)
    assert decision.status == "no_edge"
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert len(ledgers.forecast_records()) == 1  # pre-registered anyway
    assert len(ledgers.counterfactual_records()) == 3
    assert ledgers.executed_records() == []


def test_daily_originated_risk_hard_gate_blocks_paper_order(tmp_path) -> None:
    # $38 already originated today (settlement never releases it);
    # the proposed order adds ~$5 -> would exceed $40 daily cap
    rows = [
        {
            "id": i,
            "created_at": DECISION_TS.date().isoformat(),
            "market_id": f"m-other-{i}",
            "payload_json": json.dumps({"max_loss": "19"}),
        }
        for i in range(1, 3)
    ]
    decision = _run(tmp_path, storage=FakeStorage(rows=rows))
    assert decision.status == "risk_blocked"
    assert any("daily originated" in r for r in decision.reasons)
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert ledgers.executed_records() == []  # fail-closed: no fill
    assert len(ledgers.forecast_records()) == 1  # data still frozen


def test_look_ahead_snapshot_fails_closed_through_pipeline(tmp_path) -> None:
    with pytest.raises(V2PipelineError, match="look-ahead|future"):
        run_v2_decision(
            config=_config(),
            storage=FakeStorage(),
            ledgers=LedgerStore(tmp_path / "l.sqlite3"),
            market=_market(),
            research_artifact=RESEARCH_PAYLOAD,
            research_run_id="run-1",
            provenance=PROVENANCE,
            decision_ts=DECISION_TS,
            snapshot_ts=DECISION_TS + timedelta(seconds=1),
            equity=Decimal("500"),
        )
    ledgers = LedgerStore(tmp_path / "l.sqlite3")
    assert ledgers.forecast_records() == []  # nothing frozen on reject


def test_settlement_backfills_outcomes_only_q_stays_frozen(tmp_path) -> None:
    decision = _run(tmp_path)
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    before = ledgers.forecast_records()[0]
    settled = settle_v2_market(
        ledgers, market_id="m-001", winning_outcome="draw"
    )
    assert len(settled["forecast"]) == 1
    assert len(settled["counterfactual"]) == 3
    assert len(settled["executed"]) == 1

    after = ledgers.forecast_records()[0]
    for frozen_field in ("q_mid", "best_bid", "best_ask", "spread",
                         "selected_outcome", "p_raw", "p_calibrated"):
        assert before[frozen_field] == after[frozen_field], frozen_field
    assert after["outcome"] == "draw"
    assert after["brier_score"] is not None
    assert after["market_brier_score"] is not None

    executed = ledgers.executed_records()[0]
    assert executed["realized_pnl"] is not None
    assert Decimal(executed["realized_pnl"]) < 0  # home lost

    # second settlement is a no-op: nothing unsettled remains (the
    # ledger-level double settlement stays fail-closed ValueError)
    second_pass = settle_v2_market(
        ledgers, market_id="m-001", winning_outcome="draw"
    )
    assert second_pass == {"forecast": [], "counterfactual": [],
                           "executed": []}
    with pytest.raises(ValueError):
        ledgers.settle_forecast(forecast_id=settled["forecast"][0], winning_outcome="draw")


def test_settlement_hook_respects_default_off_flag(tmp_path) -> None:
    decision = _run(tmp_path)
    hook = StrategyV2SettlementHook(_config(), LedgerStore(tmp_path / "l.sqlite3"))
    # default: enabled=False -> hook is a no-op even after resolution
    # (use the REAL ledgers db so a bug would be visible)
    hook2 = StrategyV2SettlementHook(
        _config(enabled=False),
        LedgerStore(tmp_path / "ledgers.sqlite3"),
    )
    hook2.on_market_resolved("m-001", "home")
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert ledgers.forecast_records()[0]["outcome"] is None

    enabled_hook = StrategyV2SettlementHook(
        _config(enabled=True), LedgerStore(tmp_path / "ledgers.sqlite3")
    )
    enabled_hook.on_market_resolved("m-001", "home")
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert ledgers.forecast_records()[0]["outcome"] == "home"
    _ = decision, hook
