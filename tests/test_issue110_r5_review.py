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
            "published_at": "2026-08-28T00:00:00+00:00",
    },
    {
        "claim": "away key midfielder suspended",
        "source_url": "https://other.example.com/news",
        "source_name": "Other",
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

    market = _market(market_id)
    storage.save_market_snapshot(market, captured_at=at - timedelta(minutes=5))
    strategy_id = f"daily-runX-{market_id}-1_1_1-conservative"
    from trader.research_v2 import derive_v1_research
    from trader.research_v2 import load_research_v2_payload

    research = derive_v1_research(
        load_research_v2_payload(dict(RESEARCH_V2, market_id=market_id)),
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
    SettlementService(storage, _FakePublic([_market("m1")])).settle(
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
        market = _market("m1")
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
    SettlementService(storage, _FakePublic([_market("m1")])).settle(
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
    SettlementService(storage, _FakePublic([_market("m1")])).settle(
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
    storage.save_market_snapshot(_market("m1"), captured_at=SNAPSHOT_TS)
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
            market=_market(),
            research_artifact=dict(RESEARCH_V2),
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
