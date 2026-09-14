"""R2 review (PR #118) regressions: the 4 P0 + 3 P1 fixes, tested at
the level the review demanded.

- P0-1: ``strategy_v2.enabled=False`` (the default) is a REAL authority
  boundary — the v1.1.1 auto-eligibility path neither runs the v2 risk
  authority nor gains any v2 rejection reason.
- P0-2: the v2 chain is reachable from the REAL production entrypoints
  (daily finalize over the frozen T-24 artifact + saved snapshot, and
  the SettlementService resolution path), not only by direct function
  calls.
- P0-3: ONE risk SSOT — consecutive v2 decisions accumulate against
  the canonical commitment rows the v2 risk authority reads; the 2nd
  order is really blocked by the caps, and settlement releases the
  unresolved budget but never the daily-originated budget.
- P0-4: ledger insert-or-VERIFY — same lineage + same content is
  idempotent, same lineage + drifted q/size fails closed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from trader.auto_execution import AutoDecisionStatus, evaluate_auto_policy
from trader.calibration import ForecastProvenance
from trader.config import AppConfig, StrategyV2Config
from trader.ledgers import LedgerStore
from trader.models import FootballMarket, Outcome, OutcomeQuote
from trader.pipeline_v2 import (
    StrategyV2SettlementHook,
    V2PipelineError,
    run_v2_decision,
)
from trader.settlement import SettlementService
from trader.storage import Storage, StorageConflictError

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
SNAPSHOT_TS = NOW - timedelta(seconds=60)

RESEARCH_V2 = {
    "market_id": "m1",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.6", "draw": "0.25", "away": "0.15"},
    "confidence": "medium",
    "evidence": [
        {
            "claim": "home side has full squad",
            "source_url": "https://example.com/news",
            "source_name": "Example",
            "published_at": "2026-08-28T00:00:00+00:00",
        },
        {
            "claim": "away key defender suspended",
            "source_url": "https://other.example.com/news",
            "source_name": "Other Example",
            "published_at": "2026-08-28T00:00:00+00:00",
        },
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}

PROVENANCE = ForecastProvenance(
    model="r2-test",
    prompt_hash="sha256:beef",
    config_revision="r2-test",
    research_schema_version=2,
    calibration_version="identity-v0",
)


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
            quote(Outcome.HOME, "0.38", "0.42"),
            quote(Outcome.DRAW, "0.27", "0.31"),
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


# ---------------------------------------------------------------------------
# P0-1: enabled=False is an exact v1.1.1 boundary
# ---------------------------------------------------------------------------


def test_p0_1_v1_baseline_untouched_when_v2_disabled() -> None:
    """enabled=False: the v2 risk authority is NOT invoked at all and
    no v2 reason can appear in a v1 decision — even when the authority
    would hard-fail (broken storage) if it ran."""
    from test_auto_execution import FakeOperations, NOW as V1_NOW
    from test_auto_execution import FakeStorage as V1FakeStorage

    class V2ScopeWatcher(V1FakeStorage):
        """R5 (PR #118 P0-3): the v1 cumulative authorities now read
        storage.conn by design (daily-originated / per-market books).
        What must NOT happen is a v2-SCOPED read (generation =
        EDGE_SIZED_V2) leaking into a v1 decision — this watcher fails
        the test if a v2-scoped query ever runs."""

        def __init__(self):
            self.daily = Decimal("0")
            self.unresolved = Decimal("0")
            self.orders = 0
            self.audits = []
            self.originated = []
            self.conn = SimpleNamespace(execute=self._execute)

        @staticmethod
        def _execute(sql, params=()):
            sql_l = sql.lower()
            if "json_extract(orders.payload_json, '$.generation') = ?" in sql_l:
                raise RuntimeError("v2 authority must never be reached")
            return SimpleNamespace(
                fetchall=lambda: [], fetchone=lambda: None
            )

        def risk_totals(self, _day):
            return Decimal("0"), Decimal("0")

        def auto_order_count(self, _day):
            return 0

    from test_auto_execution import _config as _v1_config, _snapshot

    config = _v1_config()  # default: strategy_v2.enabled is False
    assert config.strategy_v2.enabled is False
    decision = evaluate_auto_policy(
        config,
        _snapshot(),
        V2ScopeWatcher(),
        FakeOperations(),
        V1_NOW,
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE
    assert not any("risk v2" in r for r in decision.reasons)

    # and the pipeline entry itself fails closed (P0-1 second half)
    with pytest.raises(V2PipelineError, match="disabled"):
        run_v2_decision(
            config=_config(enabled=False),
            storage=_initialized_storage(),
            ledgers=LedgerStore(":memory:"),
            market=_market(),
            research_artifact=dict(RESEARCH_V2),
            research_run_id="run-1",
            provenance=PROVENANCE,
            decision_ts=NOW,
            snapshot_ts=SNAPSHOT_TS,
            equity=Decimal("500"),
        )


# ---------------------------------------------------------------------------
# P0-3: single risk SSOT — sequential v2 decisions accumulate
# ---------------------------------------------------------------------------


def _run_v2(tmp_path, storage, *, market, research=None, config=None,
            research_run_id="run-1"):
    return run_v2_decision(
        config=config or _config(
            per_market_cap_usd=6, daily_originated_cap_usd=6,
            unresolved_cap_usd=6,
        ),
        storage=storage,
        ledgers=LedgerStore(tmp_path / "ledgers.sqlite3"),
        market=market,
        research_artifact=research
        or dict(RESEARCH_V2, market_id=market.market_id),
        research_run_id=research_run_id,
        provenance=PROVENANCE,
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )


def _initialized_storage(path=None) -> Storage:
    from pathlib import Path
    storage = Storage.open(Path(path)) if path else Storage.open(Path(":memory:"))
    storage.initialize(_config().strategies)
    return storage


def test_p0_3_sequential_v2_decisions_accumulate_to_caps(tmp_path) -> None:
    storage = _initialized_storage(tmp_path / "trader.db")

    first = _run_v2(tmp_path, storage, market=_market("m1"))
    assert first.status == "paper_order"
    assert first.max_loss is not None and first.max_loss > 0
    # the canonical commitment the risk authority reads really landed
    rows = storage.conn.execute(
        "SELECT id FROM orders WHERE json_extract("
        "payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchall()
    assert len(rows) == 1

    # 2nd decision, SAME market, DISTINCT lineage (a different research
    # run): the 1st is now visible through the canonical orders JOIN
    # strategies SSOT -> per-market cap blocks. (R10: a same-lineage
    # re-run is an idempotent RECOVERY, never a new risk commitment —
    # covered by test_issue110_r10_recovery.)
    second = _run_v2(
        tmp_path, storage, market=_market("m1"), research_run_id="run-2"
    )
    assert second.status == "risk_blocked"
    assert any("per-market" in r for r in second.reasons)

    # 3rd decision, DIFFERENT market: daily-originated accumulation
    # blocks it (settlement never releases same-day originated budget).
    third = _run_v2(tmp_path, storage, market=_market("m2"))
    assert third.status == "risk_blocked"
    assert any("daily originated" in r for r in third.reasons)

    # settle m1 through the REAL resolution path: the unresolved
    # exposure is released, but the daily-originated budget is NOT —
    # a 4th decision on a fresh market stays blocked.
    storage.resolve_v2_commitments(
        "m1", winning_outcome="home", resolved_at=NOW + timedelta(hours=6)
    )
    fourth = _run_v2(tmp_path, storage, market=_market("m3"))
    assert fourth.status == "risk_blocked"
    assert any("daily originated" in r for r in fourth.reasons)


# ---------------------------------------------------------------------------
# P0-2: real production entrypoints
# ---------------------------------------------------------------------------


def _prepare_v2_run(tmp_path, storage):
    """Build a real prepared daily run (manifest + saved snapshot) whose
    T-24 research artifact carries the v2 market-blind contract."""
    from trader.daily import prepare_daily_run

    result = prepare_daily_run(
        storage,
        _FakePublic([_market("m1")]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
    )
    (result.research_dir / "m001.json").write_text(
        json.dumps(RESEARCH_V2), encoding="utf-8"
    )
    # R4: truthful provenance requires a valid delegation receipt
    (tmp_path / "runs" / result.run_id / "delegations.jsonl").write_text(
        json.dumps(
            {
                "task_id": f"{result.run_id}-t24-m001",
                "phase": "t24_research",
                "subject_id": "m001",
                "run_id": result.run_id,
                "dispatch_id": "dispatch-1",
                "attempt": 1,
                "requested_model": "kimi/k3",
                "effective_model": "kimi/k3",
                "status": "completed_valid",
                "validation_result": "valid",
                "output_artifact": str(result.research_dir / "m001.json"),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    storage.sync_remote_state(
        [], [], [], NOW, account={"cash": "500", "position_value": "0",
                                  "equity": "500"}
    )
    return result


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


def test_p0_2_daily_finalize_runs_real_v2_pipeline(tmp_path, monkeypatch) -> None:
    from trader.daily import finalize_daily_run

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_v2_run(tmp_path, storage)

    # the v2 ledgers land next to the test db, never in repo data/
    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda strategy_id, now: SimpleNamespace(
            ready=True, blockers=()
        ),
    )

    # R4 dual-paper: the SAME frozen research + exact snapshot feed
    # BOTH the v1.1.1 Paper baseline decision and the v2 challenger
    decision = result.plan.candidates[0]
    assert decision.research_status == "accepted"
    assert decision.decision in {"recommend", "no_trade"}
    assert len(decision.strategies) >= 1  # v1 baseline really built

    v2_path = result.run_dir / "v2-decisions.json"
    assert v2_path.is_file()
    v2 = json.loads(v2_path.read_text(encoding="utf-8"))
    assert v2[0]["status"] == "paper_order"
    assert v2[0]["selected_outcome"] == "home"
    # truthful provenance from the receipt lineage
    assert v2[0]["provenance"]["model"] == "kimi/k3"
    assert v2[0]["provenance"]["requested_model"] == "kimi/k3"

    # the canonical v2 commitment landed in the SAME trader.db the
    # generation-scoped risk authority reads (single SSOT, P0-3),
    # identified by the REGISTERED generation (R4)
    rows = storage.conn.execute(
        "SELECT id FROM orders WHERE json_extract("
        "payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchall()
    assert len(rows) == 1

    # idempotent re-finalize must not re-run the v2 pass (decision_ts
    # would drift -> insert-or-verify conflict), and stays byte-stable
    before = v2_path.read_text(encoding="utf-8")
    finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW + timedelta(minutes=5),
        preflight_strategy=lambda strategy_id, now: SimpleNamespace(
            ready=True, blockers=()
        ),
    )
    assert v2_path.read_text(encoding="utf-8") == before


def test_p0_2_disabled_finalize_never_touches_v2(tmp_path, monkeypatch) -> None:
    from trader.daily import finalize_daily_run

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_v2_run(tmp_path, storage)
    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )

    result = finalize_daily_run(
        storage=storage,
        config=_config(enabled=False),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda strategy_id, now: SimpleNamespace(
            ready=True, blockers=()
        ),
    )
    # v1 semantics on a v2 artifact with the generation disabled: the
    # v1 parse fails closed and the v2 pipeline is never invoked (no
    # v2-decisions.json, no commitment)
    assert not (result.run_dir / "v2-decisions.json").is_file()
    rows = storage.conn.execute(
        "SELECT id FROM orders WHERE json_extract("
        "payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchall()
    assert rows == []


def test_p0_2_settlement_service_invokes_v2_hook(tmp_path) -> None:
    storage = _initialized_storage(tmp_path / "trader.db")
    first = _run_v2(tmp_path, storage, market=_market("m1"))
    assert first.status == "paper_order"

    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    hook = StrategyV2SettlementHook(_config(), ledgers, storage=storage)
    summary = SettlementService(storage, _FakePublic([_market("m1")])).settle(
        NOW + timedelta(hours=6), "m1", strategy_v2_settlement=hook
    )
    assert summary.markets_resolved == 1

    # the REAL resolution path released the v2 commitment: a paper
    # strategy_result row exists and the forecast ledger is settled
    results = storage.conn.execute(
        "SELECT winning_outcome FROM strategy_results sr"
        " JOIN strategies ON strategies.id = sr.strategy_id"
        " WHERE json_extract(strategies.payload_json, '$.generation')"
        " = 'edge_sized_v2'"
    ).fetchall()
    assert [r["winning_outcome"] for r in results] == ["home"]
    record = ledgers.forecast_records(market_id="m1")[0]
    assert record["outcome"] == "home"
    assert record["brier_score"] is not None

    # unresolved budget was released (cap 6, m1 max_loss ~5 -> free
    # again) while the daily-originated budget was NOT: a same-day
    # second decision on a fresh market is still blocked
    second = _run_v2(tmp_path, storage, market=_market("m2"))
    assert second.status == "risk_blocked"
    assert any("daily originated" in r for r in second.reasons)


# ---------------------------------------------------------------------------
# P0-4: ledger insert-or-verify
# ---------------------------------------------------------------------------


def _forecast_kwargs(**overrides):
    kwargs = dict(
        market_id="m1",
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        snapshot_id=None,
        lineage_key="line-1",
        p_raw={"home": "0.6", "draw": "0.25", "away": "0.15"},
        p_calibrated={"home": "0.6", "draw": "0.25", "away": "0.15"},
        calibration_version="identity-v0",
        provenance={"model": "t", "prompt_hash": "h",
                    "config_revision": "r", "research_schema_version": 2,
                    "calibration_version": "identity-v0"},
        q_mid={"home": "0.40", "draw": "0.29", "away": "0.18"},
        best_bid={"home": "0.38", "draw": "0.27", "away": "0.16"},
        best_ask={"home": "0.42", "draw": "0.31", "away": "0.20"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
        selected_outcome="home",
    )
    kwargs.update(overrides)
    return kwargs


def test_p0_4_same_lineage_same_content_is_idempotent(tmp_path) -> None:
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    first = ledgers.record_forecast(**_forecast_kwargs())
    second = ledgers.record_forecast(**_forecast_kwargs())
    assert second == first
    assert len(ledgers.forecast_records(market_id="m1")) == 1


def test_p0_4_same_lineage_drifted_q_fails_closed(tmp_path) -> None:
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    ledgers.record_forecast(**_forecast_kwargs())
    with pytest.raises(StorageConflictError, match="q_mid"):
        ledgers.record_forecast(
            **_forecast_kwargs(
                q_mid={"home": "0.45", "draw": "0.29", "away": "0.18"}
            )
        )
    # drift in the market snapshot fields must fail too
    with pytest.raises(StorageConflictError, match="best_ask"):
        ledgers.record_forecast(
            **_forecast_kwargs(
                best_ask={"home": "0.44", "draw": "0.31", "away": "0.20"}
            )
        )
    # no duplicate row was written
    assert len(ledgers.forecast_records(market_id="m1")) == 1


def test_p0_4_executed_drifted_size_fails_closed(tmp_path) -> None:
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    executed = ledgers.record_executed(
        market_id="m1",
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        snapshot_id=None,
        lineage_key="exec-1",
        outcome="home",
        planned_entry_cost=Decimal("0.42"),
        net_edge=Decimal("0.17"),
        size=Decimal("12"),
        fill_price=Decimal("0.42"),
        fee=Decimal("0"),
    )
    same = ledgers.record_executed(
        market_id="m1",
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        snapshot_id=None,
        lineage_key="exec-1",
        outcome="home",
        planned_entry_cost=Decimal("0.42"),
        net_edge=Decimal("0.17"),
        size=Decimal("12"),
        fill_price=Decimal("0.42"),
        fee=Decimal("0"),
    )
    assert same == executed
    with pytest.raises(StorageConflictError, match="size"):
        ledgers.record_executed(
            market_id="m1",
            decision_ts=NOW,
            snapshot_ts=SNAPSHOT_TS,
            snapshot_id=None,
            lineage_key="exec-1",
            outcome="home",
            planned_entry_cost=Decimal("0.42"),
            net_edge=Decimal("0.17"),
            size=Decimal("99"),
            fill_price=Decimal("0.42"),
            fee=Decimal("0"),
        )
    assert len(ledgers.executed_records(market_id="m1")) == 1
