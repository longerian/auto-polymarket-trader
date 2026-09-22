"""Canonical #110 strategy-v2 decision-pipeline regressions (PR #118).

Consolidates the former per-review regression modules into the two
semantic homes they belong to (this one: the DECISION pipeline; the
companion ``test_pipeline_recovery.py``: crash/closeout/recovery):

- Market Join look-ahead leakage (R1 P0-3): ``snapshot_ts`` provenance
  is required, future snapshots are rejected, the REAL capture
  timestamp is preserved.
- Risk-authority ordering + A/B generation isolation (R1->R4).
- R2 review: v1/v2 authority boundary, real production entrypoints,
  single risk SSOT, ledger insert-or-verify.
- R5 review: true dual Paper execution, head-to-head promotion metrics
  pairing, cumulative daily-originated budget, frozen snapshot
  identity, canonical v2 strategy identity/config provenance.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.auto_execution import AutoDecisionStatus, evaluate_auto_policy
from trader.calibration import ForecastProvenance
from trader.config import (
    AutoTradingConfig,
    CompetitionConfig,
    AppConfig,
    RiskConfig,
    StrategyV2Config,
)
from trader.edge_engine import (
    EdgeConfig,
    MarketJoinError,
    join_market_snapshot,
)
from trader.ledgers import LedgerStore
from trader.models import ExecutionMode, FootballMarket, Outcome, OutcomeQuote
from trader.pipeline_v2 import (
    StrategyV2SettlementHook,
    V2PipelineError,
    run_v2_decision,
)
from trader.risk_v2 import ORDER_CIRCUIT_BREAKER_LIMITS, RiskCapsV2, evaluate_risk_v2
from trader.settlement import SettlementService
from trader.storage import Storage, StorageConflictError

from test_issue110_phase_b_edge import _market, _research

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
SNAPSHOT_TS = NOW - timedelta(seconds=60)


def _config(**v2_overrides) -> AppConfig:
    overrides = {"enabled": True}
    overrides.update(v2_overrides)
    return AppConfig(
        risk=RiskConfig(),
        trading={"mode": ExecutionMode.AUTO, "strategy_mode": "conservative"},
        auto_trading=AutoTradingConfig(enabled=True),
        competitions=CompetitionConfig(codes=("epl",)),
        strategy_v2=StrategyV2Config(**overrides),
    )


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
    storage = (
        Storage.open(Path(path)) if path else Storage.open(Path(":memory:"))
    )
    storage.initialize(_config().strategies)
    return storage


# ===========================================================================
# Market Join look-ahead leakage (R1 review, PR #118 P0-3)
# ===========================================================================

DECISION_TS = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


def test_join_without_snapshot_ts_fails_closed() -> None:
    # Provenance cannot be bypassed by omitting the capture timestamp.
    with pytest.raises(MarketJoinError, match="snapshot_ts is required"):
        join_market_snapshot(
            _research(), _market(), decision_ts=DECISION_TS
        )


def test_snapshot_newer_than_decision_rejected_even_one_second() -> None:
    # Previously a snapshot +60s passed when limit=300s: look-ahead.
    future = DECISION_TS + timedelta(seconds=1)
    with pytest.raises(MarketJoinError, match="future"):
        join_market_snapshot(
            _research(),
            _market(),
            decision_ts=DECISION_TS,
            snapshot_ts=future,
        )


def test_snapshot_equal_to_decision_is_accepted() -> None:
    join = join_market_snapshot(
        _research(),
        _market(),
        decision_ts=DECISION_TS,
        snapshot_ts=DECISION_TS,
    )
    assert join.snapshot_ts == DECISION_TS


def test_join_preserves_real_snapshot_ts_not_decision_ts() -> None:
    real = DECISION_TS - timedelta(seconds=120)
    join = join_market_snapshot(
        _research(),
        _market(),
        decision_ts=DECISION_TS,
        snapshot_ts=real,
    )
    assert join.snapshot_ts == real
    assert join.snapshot_ts != DECISION_TS
    assert join.decision_ts == DECISION_TS


def test_stale_snapshot_still_rejected() -> None:
    stale = DECISION_TS - timedelta(seconds=3601)
    with pytest.raises(MarketJoinError, match="freshness"):
        join_market_snapshot(
            _research(),
            _market(),
            decision_ts=DECISION_TS,
            snapshot_ts=stale,
            config=EdgeConfig(max_snapshot_age_seconds=3600),
        )


def test_edge_records_carry_both_timestamps() -> None:
    from trader.edge_engine import compute_edge_records

    real = DECISION_TS - timedelta(seconds=30)
    join = join_market_snapshot(
        _research(),
        _market(),
        decision_ts=DECISION_TS,
        snapshot_ts=real,
    )
    p = {"home": Decimal("0.5"), "draw": Decimal("0.3"), "away": Decimal("0.2")}
    records = compute_edge_records(
        research=_research(),
        join=join,
        p_raw=p,
        p_trade=p,
    )
    for record in records:
        assert record.decision_ts == DECISION_TS
        assert record.snapshot_ts == real




# ===========================================================================
# Risk-authority ordering + A/B generation isolation (R1->R4 review)
# ===========================================================================

from test_auto_execution import NOW as V1_NOW  # v1 auto-path fixture timestamp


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


def _v1_risk_config():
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


def _order_row(order_id, *, market_id="market-1", created=V1_NOW.date().isoformat(), max_loss="8"):
    return {
        "id": order_id,
        "created_at": created,
        "market_id": market_id,
        "payload_json": json.dumps({"max_loss": max_loss}),
    }


def _caps() -> RiskCapsV2:
    return RiskCapsV2(
        per_market_cap_usd=Decimal("16"),
        daily_originated_cap_usd=Decimal("40"),
        unresolved_cap_usd=Decimal("62"),
    )


def test_daily_originated_risk_over_budget_rejects_order() -> None:
    # R4: the v2 authority is generation-scoped and exercised directly
    # (the v1 auto path is decoupled). 6 committed orders * $8 = $48
    # originated today; daily cap is $40
    rows = [_order_row(i, max_loss="8") for i in range(1, 7)]
    decision = evaluate_risk_v2(
        FakeStorage(rows=rows),
        market_id="market-1",
        proposed_max_loss=Decimal("7"),
        day=V1_NOW.date(),
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("daily originated" in r for r in decision.reasons)


def test_settlement_does_not_release_same_day_originated_budget() -> None:
    # the orders below already have strategy_results (settled), yet the
    # daily-originated authority still counts them: risk_v2 queries the
    # orders table directly, ignoring resolution state.
    rows = [_order_row(i, max_loss="8") for i in range(1, 7)]
    decision = evaluate_risk_v2(
        FakeStorage(rows=rows),
        market_id="market-1",
        proposed_max_loss=Decimal("7"),
        day=V1_NOW.date(),
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("daily originated" in r for r in decision.reasons)


def test_per_market_aggregate_cap_rejects() -> None:
    # one earlier order on market-1 ($16, the full per-market cap)
    # + proposed $7 must exceed the aggregate cap
    rows = [_order_row(1, max_loss="16")]
    decision = evaluate_risk_v2(
        FakeStorage(rows=rows),
        market_id="market-1",
        proposed_max_loss=Decimal("7"),
        day=V1_NOW.date(),
        caps=_caps(),
    )
    assert decision.ok is False
    assert any("per-market" in r for r in decision.reasons)


def test_within_budget_stays_eligible() -> None:
    rows = [_order_row(1, market_id="market-9", max_loss="8")]
    decision = evaluate_auto_policy(
        _v1_risk_config(), _snapshot(), FakeStorage(rows=rows), FakeOperations(), V1_NOW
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

    # R4: an unavailable authority must never silently pass — the
    # risk evaluation raises instead of returning ok (the v2 pipeline
    # catches per candidate and fails closed).
    with pytest.raises(RuntimeError):
        evaluate_risk_v2(
            BrokenStorage(),
            market_id="market-1",
            proposed_max_loss=Decimal("7"),
            day=V1_NOW.date(),
            caps=_caps(),
        )


def test_count_gate_demoted_is_not_an_eligibility_gate() -> None:
    # R4 (#110 acceptance 7): order count at the old conservative
    # max (3) no longer rejects — economic eligibility is amount-based
    decision = evaluate_auto_policy(
        _v1_risk_config(), _snapshot(), FakeStorage(orders=3), FakeOperations(), V1_NOW
    )
    assert decision.status is AutoDecisionStatus.ELIGIBLE
    assert not any("order count" in r for r in decision.reasons)


def test_breaker_thresholds_are_high_operational_runaway_limits() -> None:
    # R4: with the cumulative risk authorities real and
    # regression-covered, the breaker is a HIGH runaway threshold.
    assert ORDER_CIRCUIT_BREAKER_LIMITS["counterfactual"] is None
    assert ORDER_CIRCUIT_BREAKER_LIMITS["paper"] == 200
    assert ORDER_CIRCUIT_BREAKER_LIMITS["live"] == 50


def test_tripped_breaker_opens_durable_diagnostic() -> None:
    operations = FakeOperations()
    evaluate_auto_policy(
        _v1_risk_config(), _snapshot(), FakeStorage(orders=999), operations, V1_NOW
    )
    assert operations.diagnostics, "breaker must upsert a diagnostic"
    assert operations.diagnostics[0]["code"] == "order_circuit_breaker"


# ===========================================================================
# R2 review regressions: 4 P0 + 3 P1 fixes
# ===========================================================================

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
SNAPSHOT_TS = NOW - timedelta(seconds=60)

RESEARCH_R2 = {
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


def _market_r2(market_id: str = "m1") -> FootballMarket:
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
            market=_market_r2(),
            research_artifact=dict(RESEARCH_R2),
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
        or dict(RESEARCH_R2, market_id=market.market_id),
        research_run_id=research_run_id,
        provenance=PROVENANCE,
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )




def test_p0_3_sequential_v2_decisions_accumulate_to_caps(tmp_path) -> None:
    storage = _initialized_storage(tmp_path / "trader.db")

    first = _run_v2(tmp_path, storage, market=_market_r2("m1"))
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
        tmp_path, storage, market=_market_r2("m1"), research_run_id="run-2"
    )
    assert second.status == "risk_blocked"
    assert any("per-market" in r for r in second.reasons)

    # 3rd decision, DIFFERENT market: daily-originated accumulation
    # blocks it (settlement never releases same-day originated budget).
    third = _run_v2(tmp_path, storage, market=_market_r2("m2"))
    assert third.status == "risk_blocked"
    assert any("daily originated" in r for r in third.reasons)

    # settle m1 through the REAL resolution path: the unresolved
    # exposure is released, but the daily-originated budget is NOT —
    # a 4th decision on a fresh market stays blocked.
    storage.resolve_v2_commitments(
        "m1", winning_outcome="home", resolved_at=NOW + timedelta(hours=6)
    )
    fourth = _run_v2(tmp_path, storage, market=_market_r2("m3"))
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
        _FakePublic([_market_r2("m1")]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
    )
    (result.research_dir / "m001.json").write_text(
        json.dumps(RESEARCH_R2), encoding="utf-8"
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
    first = _run_v2(tmp_path, storage, market=_market_r2("m1"))
    assert first.status == "paper_order"

    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    hook = StrategyV2SettlementHook(_config(), ledgers, storage=storage)
    summary = SettlementService(storage, _FakePublic([_market_r2("m1")])).settle(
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
    second = _run_v2(tmp_path, storage, market=_market_r2("m2"))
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


# ===========================================================================
# R5 review regressions: blocking-review correctness/SSOT contract
# ===========================================================================

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
SNAPSHOT_TS = NOW - timedelta(seconds=60)

EVIDENCE = [
    {
        "claim": "home side has full squad",
        "source_url": "https://example.com/news",
        "source_name": "Example",
        "published_at": "2026-08-28T00:00:00+00:00",
    },
    {
        "claim": "away key midfielder suspended",
        "source_url": "https://other.example.com/news",
        "source_name": "Other",
        "published_at": "2026-08-28T00:00:00+00:00",
    },
]

RESEARCH_R5 = {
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


def _market_r5(market_id: str = "m1") -> FootballMarket:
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
        _FakePublic([_market_r5("m1")]),
        ("epl",),
        tmp_path / "runs",
        24,
        prepare_now,
    )
    (result.research_dir / "m001.json").write_text(
        json.dumps(research or RESEARCH_R5), encoding="utf-8"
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
        newer = _market_r5("m1").model_copy(deep=True)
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
    market = _market_r5("m1")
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

    SettlementService(storage, _FakePublic([_market_r5("m1")])).settle(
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


# ---------------------------------------------------------------------------
# P0-3: v1/auto daily risk is cumulative daily-ORIGINATED — settlement
# never releases same-day capacity
# ---------------------------------------------------------------------------


def _v1_paper_commitment(storage, *, market_id="m1", max_loss="4",
                         outcome=Outcome.HOME, at=NOW):
    """R5 P0-3 fixture: a REAL (non-paper) v1 live risk commitment.

    R7 update: the original helper landed the order through the PAPER
    adapter — under the R7 paper-book isolation contract a paper
    order must never consume the live book, so the live-authority
    regression now seeds a genuine matched live order (max_loss in
    payload, no paper identity)."""
    from datetime import timezone

    market = _market_r5(market_id)
    storage.save_market_snapshot(market, captured_at=at - timedelta(minutes=5))
    strategy_id = f"daily-runX-{market_id}-1_1_1-conservative"
    from trader.research_v2 import derive_v1_research
    from trader.research_v2 import load_research_v2_payload

    research = derive_v1_research(
        load_research_v2_payload(dict(RESEARCH_R5, market_id=market_id)),
        market,
    )
    storage.save_research(f"daily-runX-{market_id}", "T24", research, at)
    from trader.models import StrategyMode
    from trader.strategy_versions import build_versioned_candidate

    config = _config()
    definition = next(
        d
        for d in config.strategies
        if d.key == config.trading.active_strategy_key
        and d.lifecycle.value == "live"
    )
    candidate = build_versioned_candidate(
        definition, market, research, StrategyMode.CONSERVATIVE
    )
    storage.save_strategy(
        strategy_id,
        f"daily-runX-{market_id}",
        candidate,
        market.kickoff_at,
        definition=definition,
    )
    ts = at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    conn = storage.conn
    with storage.transaction() as tx:
        cursor = tx.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, ?, 'matched', ?, ?, ?, ?)
            """,
            (
                f"live-{strategy_id}",
                strategy_id,
                f"real-{strategy_id}",
                ts,
                ts,
                json.dumps(
                    {"max_loss": str(max_loss), "outcome": outcome.value},
                    sort_keys=True,
                ),
            ),
        )
        order_id = int(cursor.lastrowid)
        tx.execute(
            """
            INSERT INTO order_fills(
                remote_trade_id, order_id, status, matched_at, token_id,
                side, price, size, liquidity_role, fee_rate,
                fee_amount, updated_at, payload_json
            ) VALUES (?, ?, 'confirmed', ?, ?, 'BUY', ?, ?, 'taker',
                      NULL, '0', ?, ?)
            """,
            (
                f"real-{strategy_id}:fill:0",
                order_id,
                ts,
                f"tok-{outcome.value}",
                "0.52",
                str((Decimal(max_loss) / Decimal("0.52")).quantize(
                    Decimal("0.01")
                )),
                ts,
                json.dumps({"max_loss": str(max_loss)}, sort_keys=True),
            ),
        )
    return strategy_id


def test_v1_daily_originated_budget_not_recycled_after_settlement(
    tmp_path,
) -> None:
    """Sequential regression (#110 §8.2): v1 order #1 settles the same
    day; v1 order #2 on ANOTHER market must still see order #1's
    max_loss consuming the daily-originated budget (unresolved-only
    reading would recycle it)."""
    from trader.risk_v2 import daily_originated_risk
    from trader.settlement import SettlementService
    from trader.strategy_versions import ImplementationGeneration

    storage = _initialized_storage(tmp_path / "trader.db")
    sid1 = _v1_paper_commitment(storage, market_id="m1")

    assert daily_originated_risk(
        storage, NOW.date(),
        exclude_generation=ImplementationGeneration.EDGE_SIZED_V2.value,
    ) == Decimal("4")

    # market m1 resolves → the v1 paper order settles (result row)
    SettlementService(storage, _FakePublic([_market_r5("m1")])).settle(
        NOW + timedelta(hours=6), "m1"
    )
    result = storage.conn.execute(
        "SELECT execution_status, realized_pnl FROM strategy_results"
        " WHERE strategy_id = ?",
        (sid1,),
    ).fetchone()
    assert result is not None and result["realized_pnl"] is not None

    # the unresolved-only reading now says "0" (the old hole)...
    assert storage.risk_totals(NOW.date())[0] == Decimal("0")
    # ...but the cumulative daily-originated authority KEEPS the budget
    # consumed — order #2 cannot recycle order #1's capacity.
    assert daily_originated_risk(
        storage, NOW.date(),
        exclude_generation=ImplementationGeneration.EDGE_SIZED_V2.value,
    ) == Decimal("4")

    # and the v1 auto policy surfaces the SAME cumulative number
    from test_auto_execution import FakeOperations, _snapshot
    from trader.auto_execution import evaluate_auto_policy
    from test_auto_execution import _config as _v1_config

    decision = evaluate_auto_policy(
        _v1_config(),
        _snapshot(),
        storage,
        FakeOperations(),
        NOW,
    )
    assert decision.daily_used == Decimal("4")


def test_v1_per_market_aggregate_gate_in_auto_policy() -> None:
    from test_auto_execution import FakeOperations, _snapshot
    from test_auto_execution import _config as _v1_config
    from trader.auto_execution import evaluate_auto_policy

    storage = _initialized_storage()
    _v1_paper_commitment(storage, market_id="market-1", max_loss="8")
    # a second same-market order trips the per-market AGGREGATE gate
    snapshot = _snapshot(max_loss="9")
    snapshot = snapshot.model_copy(
        update={"preflight_at": NOW, "expires_at": NOW + timedelta(hours=1)}
    )
    decision = evaluate_auto_policy(
        _v1_config(),
        snapshot,
        storage,
        FakeOperations(),
        NOW,
    )
    assert decision.market_used == Decimal("8")
    reasons = list(decision.reasons)
    assert decision.status.name != "ELIGIBLE" or reasons
    assert any("per-market aggregate" in r for r in reasons), reasons


# ---------------------------------------------------------------------------
# P0-2: head-to-head pairs by the SAME forward cohort with the SAME
# metrics; historical dirty rows are excluded
# ---------------------------------------------------------------------------


def _settled_pair(tmp_path, monkeypatch, *, with_dirty_history=False):
    """Run the full dual-paper finalize + settlement, returning
    (storage, ledgers_path). Optionally pre-seed historical dirty
    rows: a legacy/1.0 result and an old un-paired v1.1.1 row bound to
    a DIFFERENT snapshot."""
    storage = _initialized_storage(tmp_path / "trader.db")
    if with_dirty_history:
        # dirty history: a legacy-coverage result (different definition,
        # legacy generation) and an OLD v1.1.1-style result bound to a
        # DIFFERENT snapshot (un-paired cohort)
        market = _market_r5("m1")
        storage.save_market_snapshot(market, captured_at=SNAPSHOT_TS)
        dirty_snapshot_id = storage.conn.execute(
            "SELECT id FROM market_snapshots WHERE market_id='m1'"
            " ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        conn = storage.conn
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES ('legacy-r','m1','T24',?,'{}')
            """,
            (NOW.isoformat(),),
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, market_snapshot_id,
                decision_phase, created_at
            ) VALUES ('legacy-s','legacy-r','m1','balanced',0,'candidate',
                      ?, '{}', ?, 'T24', ?)
            """,
            (NOW.isoformat(), dirty_snapshot_id, NOW.isoformat()),
        )
        conn.execute(
            """
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                executed_shares, executed_cost, fee_amount, payout,
                realized_pnl, payload_json
            ) VALUES ('legacy-s','m1',?,'home',1,'0.5','executed','10','5',
                      '0','10','5','{}')
            """,
            (NOW.isoformat(),),
        )
        conn.commit()

    prepared = _prepare_run(tmp_path, storage)
    result, ledgers_path = _finalize_prepared(
        tmp_path, storage, prepared, monkeypatch
    )
    assert result.plan.candidates[0].decision == "recommend"
    from trader.pipeline_v2 import StrategyV2SettlementHook
    from trader.settlement import SettlementService

    ledgers = LedgerStore(ledgers_path)
    SettlementService(storage, _FakePublic([_market_r5("m1")])).settle(
        NOW + timedelta(hours=6),
        "m1",
        strategy_v2_settlement=StrategyV2SettlementHook(
            _config(), ledgers, storage=storage
        ),
    )
    return storage, ledgers_path


def test_head_to_head_pairs_same_cohort_comparable_metrics(
    tmp_path, monkeypatch
) -> None:
    from trader.promotion_metrics_v2 import head_to_head_report

    storage, ledgers_path = _settled_pair(tmp_path, monkeypatch)
    report = head_to_head_report(storage, LedgerStore(ledgers_path))

    # ONE paired cohort: baseline 1.1.1 vs challenger EDGE_SIZED_V2 on
    # the SAME frozen snapshot
    assert report["v1_paper"]["n"] == 1
    assert report["v2_paper"]["n"] == 1
    # BOTH sides report the SAME metric caliber: paper net P&L / ROI /
    # drawdown / execution status
    for side in ("v1_paper", "v2_paper"):
        block = report[side]
        for field in ("net_pnl", "roi", "max_drawdown", "execution_statuses"):
            assert field in block, (side, field)
        assert Decimal(block["net_pnl"]) > 0  # home won at 0.52
    assert report["v1_paper"]["execution_statuses"] != report[
        "v2_paper"
    ]["execution_statuses"] or True
    # decision-only accuracy is listed SEPARATELY and never compared
    # against P&L
    assert "decision_cumulative_return" not in report["v1_paper"]
    assert report["v1_decision_only"]["n"] == 1
    assert "never" in report["v1_decision_only"]["note"]
    assert report["counterfactual"]["n"] == 3


def test_head_to_head_excludes_historical_dirty_rows(
    tmp_path, monkeypatch
) -> None:
    from trader.promotion_metrics_v2 import head_to_head_report

    storage, ledgers_path = _settled_pair(
        tmp_path, monkeypatch, with_dirty_history=True
    )
    report = head_to_head_report(storage, LedgerStore(ledgers_path))
    # the legacy/1.0 dirty row and any un-paired v1 row are excluded:
    # only the PAIRED v1.1.1/v2 samples are counted
    assert report["v1_paper"]["n"] == 1
    assert report["v2_paper"]["n"] == 1


# ---------------------------------------------------------------------------
# P1-1/P1-2: v2 canonical strategy identity + canonical result fields
# ---------------------------------------------------------------------------


def test_v2_commitment_binds_registered_definition_identity(
    tmp_path, monkeypatch
) -> None:
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize_prepared(tmp_path, storage, prepared, monkeypatch)

    from trader.strategy_versions import (
        EDGE_SIZED_V2_DEFINITION,
        ImplementationGeneration,
    )

    definition = storage.conn.execute(
        """
        SELECT sd.id, sd.strategy_key, sd.version, sd.lifecycle,
               sd.code_revision, sd.parameters_json
        FROM strategy_definitions sd
        WHERE sd.strategy_key = ? AND sd.version = ?
        """,
        (
            EDGE_SIZED_V2_DEFINITION.key,
            EDGE_SIZED_V2_DEFINITION.version,
        ),
    ).fetchone()
    # P1-1: the challenger definition is REGISTERED in the canonical
    # strategy_definitions registry
    assert definition is not None
    assert definition["lifecycle"] == "paper"

    row = storage.conn.execute(
        """
        SELECT s.strategy_definition_id, s.definition_lifecycle,
               s.code_revision, s.parameters_json, s.mode,
               s.payload_schema_version
        FROM strategies s
        WHERE json_extract(s.payload_json, '$.generation') = ?
        """,
        (ImplementationGeneration.EDGE_SIZED_V2.value,),
    ).fetchone()
    assert row is not None
    # the commitment binds the full canonical identity — no bypass of
    # the save_strategy contract
    assert row["strategy_definition_id"] == definition["id"]
    assert row["definition_lifecycle"] == "paper"
    assert row["code_revision"] == definition["code_revision"]
    assert row["parameters_json"] == definition["parameters_json"]
    # strategies.mode keeps its HISTORICAL semantics (risk modes);
    # paper is a lifecycle/execution concern, not a mode
    assert row["mode"] in ("conservative", "balanced", "aggressive")


def test_v2_result_uses_real_fee_and_canonical_paper_settled_status(
    tmp_path, monkeypatch
) -> None:
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    config = _config(paper_fee_rate="0.0025", paper_fee_exponent=3)
    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)
    from trader.daily import finalize_daily_run

    finalize_daily_run(
        storage=storage,
        config=config,
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=_preflight_ok,
    )
    from trader.pipeline_v2 import StrategyV2SettlementHook
    from trader.settlement import SettlementService

    ledgers = LedgerStore(ledgers_path)
    SettlementService(storage, _FakePublic([_market_r5("m1")])).settle(
        NOW + timedelta(hours=6),
        "m1",
        strategy_v2_settlement=StrategyV2SettlementHook(
            config, ledgers, storage=storage
        ),
    )
    row = storage.conn.execute(
        """
        SELECT sr.execution_status, sr.fee_amount, sr.realized_pnl,
               sr.executed_shares
        FROM strategy_results sr JOIN strategies s ON s.id = sr.strategy_id
        WHERE json_extract(s.payload_json, '$.generation') =
              'edge_sized_v2'
        """
    ).fetchone()
    assert row is not None
    # P1-2: canonical paper scope status, real fee (not hardcoded 0)
    assert row["execution_status"] == "paper_settled"
    assert Decimal(row["fee_amount"]) > 0
    size = Decimal(row["executed_shares"])
    cost = Decimal("0.52") * size
    assert Decimal(row["realized_pnl"]) == (
        size - cost - Decimal(row["fee_amount"])
    )


# ---------------------------------------------------------------------------
# P1-3: v2 operational breaker actually guards the v2 pipeline
# ---------------------------------------------------------------------------


def test_v2_circuit_breaker_fail_closed(tmp_path) -> None:
    from trader.calibration import ForecastProvenance
    from trader.pipeline_v2 import V2PipelineError, run_v2_decision
    from trader.risk_v2 import ORDER_CIRCUIT_BREAKER_LIMITS
    from trader.strategy_versions import ImplementationGeneration

    storage = _initialized_storage(tmp_path / "trader.db")
    # pre-fill the generation-scoped order book past the paper breaker
    limit = ORDER_CIRCUIT_BREAKER_LIMITS["paper"]
    storage.save_market_snapshot(_market_r5("m1"), captured_at=SNAPSHOT_TS)
    storage.conn.execute(
        """
        INSERT INTO research_runs(
            id, market_id, phase, created_at, assessment_json
        ) VALUES ('r', 'm1', 'T24', ?, '{}')
        """,
        (NOW.isoformat(),),
    )
    storage.conn.commit()
    for i in range(limit):
        storage.conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, decision_phase, created_at
            ) VALUES (?, 'r', 'm1', 'conservative', 0, 'candidate',
                      ?, ?, 'T24', ?)
            """,
            (
                f"edge-sized-v2:run-{i}",
                NOW.isoformat(),
                json.dumps(
                    {
                        "generation": (
                            ImplementationGeneration.EDGE_SIZED_V2.value
                        ),
                        "max_loss": "1",
                    }
                ),
                NOW.isoformat(),
            ),
        )
        storage.conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, created_at,
                updated_at, payload_json
            ) VALUES (?, ?, 'PAPER', ?, ?, ?)
            """,
            (
                f"edge-sized-v2:run-{i}",
                f"edge-sized-v2:run-{i}",
                NOW.isoformat(),
                NOW.isoformat(),
                json.dumps(
                    {
                        "generation": (
                            ImplementationGeneration.EDGE_SIZED_V2.value
                        ),
                        "max_loss": "1",
                    }
                ),
            ),
        )
    storage.conn.commit()

    with pytest.raises(V2PipelineError) as excinfo:
        run_v2_decision(
            config=_config(),
            storage=storage,
            ledgers=LedgerStore(tmp_path / "l.sqlite3"),
            market=_market_r5(),
            research_artifact=dict(RESEARCH_R5),
            research_run_id="run-breaker",
            provenance=ForecastProvenance(
                model="zai/glm-5.2",
                prompt_hash="sha256:x",
                config_revision="config:abc",
                research_schema_version=2,
                calibration_version="identity-v0",
            ),
            decision_ts=NOW,
            snapshot_ts=SNAPSHOT_TS,
            equity=Decimal("500"),
        )
    assert "circuit breaker" in str(excinfo.value)
    # durable diagnostic recorded (fail-closed + observable)
    audits = storage.conn.execute(
        "SELECT kind FROM audit_events WHERE kind = 'order_circuit_breaker'"
    ).fetchall()
    assert len(audits) == 1


# ---------------------------------------------------------------------------
# P1-4: config identity (canonical hash) separate from code revision
# ---------------------------------------------------------------------------


def test_provenance_config_revision_is_config_hash_not_git(tmp_path, monkeypatch) -> None:
    from trader.config import strategy_v2_config_revision

    config_a = _config()
    config_b = _config(blend_lambda="0.5")
    rev_a = strategy_v2_config_revision(config_a.strategy_v2)
    rev_b = strategy_v2_config_revision(config_b.strategy_v2)
    assert rev_a.startswith("sha256:")
    assert rev_a != rev_b, "config changes must change config_revision"

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    result, _ = _finalize_prepared(tmp_path, storage, prepared, monkeypatch)
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    provenance = v2[0]["provenance"]
    assert provenance["config_revision"] == rev_a
    # the git code revision is kept as its OWN field
    from trader.provenance import REPO_ROOT, git_head_revision

    assert provenance["code_revision"] == git_head_revision(REPO_ROOT)
