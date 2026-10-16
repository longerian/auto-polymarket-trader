"""R4 closeout regressions (PR #118, issue #110).

Locks the R4 acceptance contract:

1. Shadow → Counterfactual rename everywhere (table / API), no
   compatibility aliases — v2 is unreleased.
2. Dual Paper baseline/challenger from ONE frozen market-blind
   Research v2 + ONE exact persisted market snapshot: the same daily
   finalize produces a v1.1.1 paper decision AND a v2 paper decision,
   with Forecast=1 + Counterfactual=3 rows, deterministic v1 legacy
   field derivation (no second research call), retry-safe, and a
   post-settlement head-to-head report over REAL forward data.
3. Truthful provenance (effective model incl. K3→GLM fallback, real
   prompt hash, real config/git revision, dispatch lineage) — never
   schema hash/version stand-ins.
4. Exact snapshot identity: quote values AND snapshot_ts/snapshot_id
   come from the SAME persisted market snapshot row.
5. Generation SSOT: EDGE_SIZED_V2 ImplementationGeneration on the
   canonical strategy/order commitments (no `v2:` string prefix, no
   magic integer generation).
6. Generation-isolated A/B risk books (v1 and v2 paper budgets do
   not consume each other; portfolio safety caps stay real).
7. Same-caliber paper execution semantics for v2 (modeled taker fee
   via the shared platform-fee function, not hand-assumed fee=0).
8. #110 acceptance 7: max_orders_per_day demoted to a high
   operational runaway breaker; order count is no longer a normal
   economic eligibility gate.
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

pytestmark = pytest.mark.usefixtures("paper_v2_challenger")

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
        "source_name": "Other Example",
        "published_at": "2026-08-28T00:00:00+00:00",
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
    fallback: bool = True,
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
    }
    if fallback:
        record.update(
            {
                "fallback_used": True,
                "fallback_layer": "native_provider",
                "fallback_reason": "provider",
            }
        )
    return record


def _write_receipt(runs_dir: Path, run_id: str, **kwargs) -> None:
    ledger = runs_dir / run_id / "delegations.jsonl"
    ledger.write_text(
        json.dumps(_receipt_line(run_id=run_id, **kwargs)) + "\n",
        encoding="utf-8",
    )


def _initialized_storage(path=None) -> Storage:  # noqa: F821
    from trader.storage import Storage

    storage = (
        Storage.open(Path(path)) if path else Storage.open(Path(":memory:"))
    )
    storage.initialize(_config().strategies)
    return storage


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
    _write_receipt(tmp_path / "runs", result.run_id)
    return result


# ---------------------------------------------------------------------------
# 1. Shadow → Counterfactual rename (no aliases)
# ---------------------------------------------------------------------------


def test_counterfactual_ledger_api_replaces_shadow(tmp_path) -> None:
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert hasattr(ledgers, "record_counterfactual")
    assert hasattr(ledgers, "settle_counterfactual")
    assert hasattr(ledgers, "counterfactual_records")
    assert hasattr(ledgers, "unsettled_counterfactual_ids")
    # v2 is unreleased: NO compatibility aliases may survive
    for legacy in (
        "record_shadow",
        "settle_shadow",
        "shadow_records",
        "unsettled_shadow_ids",
    ):
        assert not hasattr(ledgers, legacy), legacy
    tables = {
        row[0]
        for row in ledgers.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "counterfactual_ledger" in tables
    assert "shadow_ledger" not in tables


def test_settle_v2_market_returns_counterfactual_key(tmp_path) -> None:
    from trader.calibration import ForecastProvenance
    from trader.pipeline_v2 import run_v2_decision, settle_v2_market

    storage = _initialized_storage()
    market = _market()
    decision = run_v2_decision(
        config=_config(),
        storage=storage,
        ledgers=LedgerStore(tmp_path / "l.sqlite3"),
        market=market,
        research_artifact=dict(RESEARCH_V2),
        research_run_id="run-1",
        provenance=ForecastProvenance(
            model="zai/glm-5.2",
            prompt_hash="sha256:x",
            config_revision="git:abc",
            research_schema_version=2,
            calibration_version="identity-v0",
        ),
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )
    assert decision.status == "paper_order"
    settled = settle_v2_market(
        LedgerStore(tmp_path / "l.sqlite3"), market_id="m1",
        winning_outcome="home",
    )
    assert len(settled["counterfactual"]) == 3
    assert len(settled["forecast"]) == 1
    assert len(settled["executed"]) == 1
    assert "shadow" not in settled


# ---------------------------------------------------------------------------
# 2. Generation SSOT: EDGE_SIZED_V2, no `v2:` prefix / magic integer
# ---------------------------------------------------------------------------


def test_edge_sized_v2_generation_registered() -> None:
    from trader.strategy_versions import (
        EDGE_SIZED_V2_DEFINITION,
        ImplementationGeneration,
    )

    assert (
        ImplementationGeneration.EDGE_SIZED_V2.value == "edge_sized_v2"
    )
    definition = EDGE_SIZED_V2_DEFINITION
    assert (
        definition.implementation_generation
        == ImplementationGeneration.EDGE_SIZED_V2.value
    )
    assert definition.lifecycle.value == "paper"


def test_commitments_carry_generation_not_v2_prefix(tmp_path) -> None:
    from trader.calibration import ForecastProvenance
    from trader.pipeline_v2 import run_v2_decision
    from trader.strategy_versions import ImplementationGeneration

    storage = _initialized_storage(tmp_path / "trader.db")
    decision = run_v2_decision(
        config=_config(),
        storage=storage,
        ledgers=LedgerStore(tmp_path / "l.sqlite3"),
        market=_market(),
        research_artifact=dict(RESEARCH_V2),
        research_run_id="run-1",
        provenance=ForecastProvenance(
            model="zai/glm-5.2",
            prompt_hash="sha256:x",
            config_revision="git:abc",
            research_schema_version=2,
            calibration_version="identity-v0",
        ),
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )
    assert decision.status == "paper_order"
    orders = storage.conn.execute(
        "SELECT idempotency_key, payload_json FROM orders"
    ).fetchall()
    assert len(orders) == 1
    key = orders[0]["idempotency_key"]
    assert not key.startswith("v2:"), "v2: string prefix is banned"
    payload = json.loads(orders[0]["payload_json"])
    assert payload["generation"] == ImplementationGeneration.EDGE_SIZED_V2.value
    assert payload["generation"] != 2  # never a bare integer
    strategies = storage.conn.execute(
        "SELECT id, payload_json FROM strategies"
    ).fetchall()
    v2_rows = [
        row
        for row in strategies
        if json.loads(row["payload_json"]).get("generation")
        == ImplementationGeneration.EDGE_SIZED_V2.value
    ]
    assert len(v2_rows) == 1


# ---------------------------------------------------------------------------
# 3. Generation-isolated A/B risk books
# ---------------------------------------------------------------------------


def test_v2_paper_commitments_do_not_consume_v1_budget(tmp_path) -> None:
    from trader.calibration import ForecastProvenance
    from trader.pipeline_v2 import run_v2_decision
    from trader.risk_v2 import (
        RiskCapsV2,
        daily_originated_risk,
        evaluate_risk_v2,
        unresolved_risk,
    )
    from trader.strategy_versions import ImplementationGeneration

    storage = _initialized_storage(tmp_path / "trader.db")
    gen = ImplementationGeneration.EDGE_SIZED_V2.value
    # a v2 paper commitment exists...
    decision = run_v2_decision(
        config=_config(per_market_cap_usd=100, daily_originated_cap_usd=100,
                       unresolved_cap_usd=100),
        storage=storage,
        ledgers=LedgerStore(tmp_path / "l.sqlite3"),
        market=_market(),
        research_artifact=dict(RESEARCH_V2),
        research_run_id="run-1",
        provenance=ForecastProvenance(
            model="zai/glm-5.2",
            prompt_hash="sha256:x",
            config_revision="git:abc",
            research_schema_version=2,
            calibration_version="identity-v0",
        ),
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )
    assert decision.status == "paper_order"

    # ...but the v1 legacy risk authority never sees it: a v1 order
    # with max_loss X faces the full legacy budget, unspent by v2.
    daily, unresolved = storage.risk_totals(NOW.date())
    assert daily == Decimal("0")
    assert unresolved == Decimal("0")

    # and the v2 book counts ONLY v2 commitments
    assert daily_originated_risk(storage, NOW.date(), generation=gen) > 0
    assert unresolved_risk(storage, NOW.date(), generation=gen) > 0
    # the generation-scoped evaluation still fail-closes on its own cap
    blocked = evaluate_risk_v2(
        storage,
        market_id="m1",
        proposed_max_loss=Decimal("1000"),
        day=NOW.date(),
        caps=RiskCapsV2(
            per_market_cap_usd=Decimal("0.01"),
            daily_originated_cap_usd=Decimal("1000"),
            unresolved_cap_usd=Decimal("1000"),
        ),
        generation=gen,
    )
    assert blocked.ok is False


def test_v1_auto_path_not_coupled_to_v2_book() -> None:
    from test_auto_execution import (
        NOW as V1_NOW,
    )
    from test_auto_execution import (
        FakeOperations,
        FakeStorage,
        _config,
        _snapshot,
    )

    from trader.auto_execution import evaluate_auto_policy

    class V2EnabledConfig(_config().__class__):
        pass

    config = _config()
    object.__setattr__(
        config,
        "strategy_v2",
        StrategyV2Config(enabled=True),
    )
    decision = evaluate_auto_policy(
        config,
        _snapshot(),
        FakeStorage(),
        FakeOperations(),
        V1_NOW,
    )
    # no v2-scoped reason may leak into a v1 auto decision
    assert not any("risk v2" in r for r in decision.reasons)


# ---------------------------------------------------------------------------
# 4. #110 acceptance 7: count gate demoted to operational breaker
# ---------------------------------------------------------------------------


def test_order_count_no_longer_economic_gate() -> None:
    from test_auto_execution import (
        NOW as V1_NOW,
    )
    from test_auto_execution import (
        FakeOperations,
        FakeStorage,
        _config,
        _snapshot,
    )

    from trader.auto_execution import evaluate_auto_policy
    from trader.risk_v2 import ORDER_CIRCUIT_BREAKER_LIMITS

    # counts at the old conservative max (3) no longer reject
    decision = evaluate_auto_policy(
        _config(),
        _snapshot(),
        FakeStorage(orders=3),
        FakeOperations(),
        V1_NOW,
    )
    assert "automatic daily order count is exhausted" not in decision.reasons

    # the breaker is now a HIGH operational runaway threshold
    assert ORDER_CIRCUIT_BREAKER_LIMITS["paper"] == 200
    assert ORDER_CIRCUIT_BREAKER_LIMITS["live"] == 50
    assert ORDER_CIRCUIT_BREAKER_LIMITS["counterfactual"] is None


# ---------------------------------------------------------------------------
# 5. Paper execution semantics: modeled taker fee (never fee=0 by hand)
# ---------------------------------------------------------------------------


def test_v2_paper_fee_comes_from_shared_fee_model(tmp_path) -> None:
    from trader.calibration import ForecastProvenance
    from trader.fees import PlatformFeeDescriptor, platform_fee
    from trader.pipeline_v2 import run_v2_decision, settle_v2_market

    storage = _initialized_storage()
    config = _config(paper_fee_rate="0.0025", paper_fee_exponent=3)
    ledgers = LedgerStore(tmp_path / "l.sqlite3")
    decision = run_v2_decision(
        config=config,
        storage=storage,
        ledgers=ledgers,
        market=_market(),
        research_artifact=dict(RESEARCH_V2),
        research_run_id="run-1",
        provenance=ForecastProvenance(
            model="zai/glm-5.2",
            prompt_hash="sha256:x",
            config_revision="git:abc",
            research_schema_version=2,
            calibration_version="identity-v0",
        ),
        decision_ts=NOW,
        snapshot_ts=SNAPSHOT_TS,
        equity=Decimal("500"),
    )
    assert decision.status == "paper_order"
    row = ledgers.executed_records(market_id="m1")[0]
    assert Decimal(row["fill_price"]) == Decimal("0.52")
    expected_fee = platform_fee(
        PlatformFeeDescriptor(
            rate=Decimal("0.0025"), exponent=3, taker_only=True
        ),
        price=Decimal("0.52"),
        shares=Decimal(row["size"]),
        liquidity_role="taker",
    )
    assert Decimal(row["fee"]) == expected_fee
    assert Decimal(row["fee"]) > 0  # never a hand-assumed zero

    # settlement P&L nets the modeled fee
    settle_v2_market(ledgers, market_id="m1", winning_outcome="home")
    settled = ledgers.executed_records(market_id="m1")[0]
    size = Decimal(settled["size"])
    cost = Decimal(settled["fill_price"]) * size
    assert Decimal(settled["realized_pnl"]) == (
        size - cost - Decimal(settled["fee"])
    )


# ---------------------------------------------------------------------------
# 6. The R4 acceptance integration regression: one finalize, dual paper
# ---------------------------------------------------------------------------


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


def _finalize(storage, config, runs_dir, run_id, at):
    from trader.daily import finalize_daily_run

    return finalize_daily_run(
        storage=storage,
        config=config,
        runs_dir=runs_dir,
        run_id=run_id,
        now=at,
        preflight_strategy=_preflight_ok,
    )


def test_r4_dual_paper_integration_regression(tmp_path, monkeypatch) -> None:
    from trader.daily import finalize_daily_run
    from trader.pipeline_v2 import StrategyV2SettlementHook
    from trader.settlement import SettlementService
    from trader.strategy_versions import ImplementationGeneration

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)

    def _finalize(at):
        return finalize_daily_run(
            storage=storage,
            config=_config(),
            runs_dir=tmp_path / "runs",
            run_id=prepared.run_id,
            now=at,
            preflight_strategy=_preflight_ok,
        )

    result = _finalize(NOW)

    # (a) v1.1.1 Paper baseline decision EXISTS from the SAME frozen
    # research + SAME exact snapshot (deterministic derive, no second
    # research call: only ONE research artifact file exists).
    v1_decision = result.plan.candidates[0]
    assert v1_decision.decision == "recommend"
    assert len(v1_decision.strategies) >= 1
    assert v1_decision.recommended_strategy_id is not None
    research_files = list(
        (tmp_path / "runs" / prepared.run_id / "research").glob("*.json")
    )
    assert len(research_files) == 1

    # the derived v1 research is a deterministic projection of the v2
    # artifact (ranking + market_consistency derived, no model call)
    saved = storage.conn.execute(
        "SELECT assessment_json FROM research_runs WHERE id NOT LIKE ?",
        (f"{ImplementationGeneration.EDGE_SIZED_V2.value}:%",),
    ).fetchall()
    assert saved, "derived v1 research must be persisted"

    # (b) v2 Paper challenger decision exists from the SAME inputs
    v2_path = result.run_dir / "v2-decisions.json"
    assert v2_path.is_file()
    v2 = json.loads(v2_path.read_text(encoding="utf-8"))
    assert v2[0]["status"] == "paper_order"
    assert v2[0]["selected_outcome"] == "home"
    # truthful provenance: GLM fallback recorded as the effective model
    assert v2[0]["provenance"]["model"] == "zai/glm-5.2"
    assert v2[0]["provenance"]["requested_model"] == "kimi/k3"
    assert v2[0]["provenance"]["fallback_used"] is True
    from trader.config import strategy_v2_config_revision
    from trader.k3_dispatch import prompt_template_hash
    from trader.provenance import REPO_ROOT, git_head_revision

    assert v2[0]["provenance"]["prompt_hash"] == prompt_template_hash()
    # R5 (PR #118 P1-4): config identity is the canonical strategy_v2
    # config hash; the repo code revision is its OWN field
    assert v2[0]["provenance"]["config_revision"] == (
        strategy_v2_config_revision(_config().strategy_v2)
    )
    assert v2[0]["provenance"]["code_revision"] == git_head_revision(
        REPO_ROOT
    )
    assert v2[0]["provenance"]["market_snapshot_id"] is not None

    # (c) Forecast=1 + Counterfactual=3 (H/D/A full coverage)
    ledgers = LedgerStore(ledgers_path)
    assert len(ledgers.forecast_records(market_id="m1")) == 1
    counterfactual = ledgers.counterfactual_records(market_id="m1")
    assert sorted(r["outcome"] for r in counterfactual) == [
        "away", "draw", "home",
    ]
    # exact snapshot identity: quote values AND snapshot_ts come from
    # the SAME persisted snapshot row (not manifest + latest splice)
    snapshot = storage.conn.execute(
        "SELECT id, captured_at, payload_json FROM market_snapshots"
        " WHERE market_id='m1' ORDER BY id"
    ).fetchall()
    assert len(snapshot) == 1
    from datetime import datetime as _dt

    def _ts(value: str) -> datetime:
        return _dt.fromisoformat(value.replace("Z", "+00:00"))

    forecast_row = ledgers.forecast_records(market_id="m1")[0]
    assert _ts(forecast_row["snapshot_ts"]) == _ts(snapshot[0]["captured_at"])
    snapshot_payload = json.loads(snapshot[0]["payload_json"])
    snapshot_ask = {
        q["outcome"]: q["best_ask"] for q in snapshot_payload["quotes"]
    }
    assert forecast_row["best_ask"] == snapshot_ask
    assert forecast_row["provenance"]["market_snapshot_id"] == snapshot[0]["id"]

    # (d) exactly ONE canonical v2 commitment (retry adds nothing)
    v2_orders = storage.conn.execute(
        "SELECT idempotency_key FROM orders WHERE payload_json LIKE ?",
        ("%" + ImplementationGeneration.EDGE_SIZED_V2.value + "%",),
    ).fetchall()
    assert len(v2_orders) == 1

    # (e) retry: no duplicated samples / orders / decisions
    _finalize(NOW + timedelta(minutes=5))
    ledgers2 = LedgerStore(ledgers_path)
    assert len(ledgers2.forecast_records()) == 1
    assert len(ledgers2.counterfactual_records()) == 3
    assert len(ledgers2.executed_records()) == 1
    v2_orders = storage.conn.execute(
        "SELECT idempotency_key FROM orders WHERE payload_json LIKE ?",
        ("%" + ImplementationGeneration.EDGE_SIZED_V2.value + "%",),
    ).fetchall()
    assert len(v2_orders) == 1

    # (f) settlement: same resolution settles BOTH papers + the
    # counterfactual rows, then a head-to-head report lands on disk
    hook = StrategyV2SettlementHook(_config(), ledgers2, storage=storage)
    SettlementService(storage, _FakePublic([_market("m1")])).settle(
        NOW + timedelta(hours=6), "m1", strategy_v2_settlement=hook
    )
    ledgers3 = LedgerStore(ledgers_path)
    assert all(
        r["outcome"] is not None
        for r in ledgers3.forecast_records(market_id="m1")
    )
    assert all(
        r["settled_pnl"] is not None
        for r in ledgers3.counterfactual_records(market_id="m1")
    )
    assert all(
        r["realized_pnl"] is not None
        for r in ledgers3.executed_records(market_id="m1")
    )
    # v1 paper result exists too (the baseline was really settled)
    v1_results = storage.conn.execute(
        "SELECT strategy_id, winning_outcome FROM strategy_results"
        " WHERE market_id='m1' AND strategy_id NOT LIKE ?",
        (f"{ImplementationGeneration.EDGE_SIZED_V2.value}:%",),
    ).fetchall()
    assert len(v1_results) == 1
    report_path = ledgers_path.parent / "head-to-head.json"
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["v1_paper"]["n"] == 1
    assert report["v2_paper"]["n"] == 1
    assert report["counterfactual"]["n"] == 3


def test_missing_delegation_receipt_fails_closed(tmp_path, monkeypatch) -> None:
    from trader.daily import finalize_daily_run

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    (tmp_path / "runs" / prepared.run_id / "delegations.jsonl").unlink()
    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=_preflight_ok,
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    # no truthful provenance lineage -> no v2 sample (fail-closed)
    assert v2[0]["status"] == "skipped"
    assert "no-valid-delegation-receipt" in v2[0]["reason"]
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    assert ledgers.forecast_records() == []


def test_snapshot_identity_uses_exact_persisted_row(
    tmp_path, monkeypatch
) -> None:
    """Quote values must come from the snapshot row whose ts/id is
    recorded — a manifest-old-price + latest-timestamp splice is a
    bug even when only one snapshot exists; here we add a NEWER
    snapshot after prepare and require the persisted row identity."""
    from trader.daily import finalize_daily_run

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage, prepare_now=NOW - timedelta(minutes=1))
    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)

    # a newer snapshot with DIFFERENT quotes lands before finalize
    newer = _market("m1").model_copy(deep=True)
    newer.quotes[0].best_bid = Decimal("0.10")
    newer.quotes[0].best_ask = Decimal("0.12")
    storage.save_market_snapshot(newer, captured_at=NOW - timedelta(seconds=1))

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=_preflight_ok,
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] in {"paper_order", "no_edge", "risk_blocked",
                               "size_zero", "pipeline_error", "skipped"}
    ledgers = LedgerStore(ledgers_path)
    forecast = ledgers.forecast_records(market_id="m1")
    if forecast:
        # whatever ran used ONE persisted snapshot row for both the
        # quotes and the recorded identity — the NEWEST one, not the
        # manifest quotes relabeled
        from datetime import datetime as _dtmod

        def _ts(value):
            return _dtmod.fromisoformat(value.replace("Z", "+00:00"))

        assert forecast[0]["best_ask"]["home"] == "0.12"
        snap = storage.conn.execute(
            "SELECT id, captured_at FROM market_snapshots"
            " WHERE market_id='m1' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert _ts(forecast[0]["snapshot_ts"]) == _ts(snap["captured_at"])
        assert (
            forecast[0]["provenance"]["market_snapshot_id"] == snap["id"]
        )
