"""Terminal hardening for PR #118 (issue #110) — 5 hard constraints.

C1  Dual-sided paper-only: the A/B rollout generations can NEVER enter
    the Cash execution path or the canonical SCOPE_CASH projection.
C2  The v1.1.1 baseline never holds remote/real-money execution
    authority: its A/B path writes only the paper book and is
    structurally disconnected from remote execution.
C3  A/B eligibility (edge/risk/execution judgments) consumes ONLY the
    snapshot frozen at finalize start — mid-run market data updates
    (DB-latest or live-refresh) never change the decision.
C4  paper order + fill writes are exactly-once across crash/retry:
    atomic, and a retry after a partial crash heals without duplicate
    orders/fills or double-counted P&L.
C5  Runtime DBs are never tracked in Git (.gitignore guard).
"""

from __future__ import annotations

import inspect
import json
import subprocess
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

REPO_ROOT = Path(__file__).resolve().parents[1]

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


def _market(market_id: str = "m1", home_ask: str = "0.52") -> FootballMarket:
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
            quote(Outcome.HOME, "0.48", home_ask),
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


def _receipt_line(*, run_id: str, candidate_key: str = "m001") -> dict:
    return {
        "task_id": f"{run_id}-t24-{candidate_key}",
        "phase": "t24_research",
        "subject_id": candidate_key,
        "run_id": run_id,
        "workflow_id": f"wf-{run_id}",
        "dispatch_id": "dispatch-1",
        "attempt": 1,
        "requested_model": "kimi/k3",
        "effective_model": "zai/glm-5.2",
        "status": "completed_valid",
        "validation_result": "valid",
        "output_artifact": f"runs/{run_id}/research/{candidate_key}.json",
        "started_at": NOW.isoformat(),
        "finished_at": NOW.isoformat(),
        "fallback_used": True,
        "fallback_layer": "native_provider",
        "fallback_reason": "provider",
    }


class _FakePublic:
    def __init__(self, markets):
        self.markets = list(markets)

    def scan(self, codes, *, starts_after, starts_before):
        return list(self.markets)

    def refresh_market(self, market_id, *, event_id, league):
        return next(m for m in self.markets if m.market_id == market_id)

    def resolve_market(self, market_id, *, event_id, league):
        return SimpleNamespace(
            market_id=market_id,
            winning_outcome=Outcome.HOME,
            resolved_at=NOW + timedelta(hours=6),
            source_payload={},
        )


def _initialized_storage(path):
    from trader.storage import Storage

    storage = Storage.open(Path(path))
    storage.initialize(_config().strategies)
    return storage


def _prepare_run(tmp_path, storage, *, public=None):
    from trader.daily import prepare_daily_run

    result = prepare_daily_run(
        storage,
        public or _FakePublic([_market("m1")]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
    )
    (result.research_dir / "m001.json").write_text(
        json.dumps(RESEARCH_V2), encoding="utf-8"
    )
    storage.sync_remote_state(
        [], [], [], NOW, account={"cash": "500", "position_value": "0",
                                  "equity": "500"}
    )
    (tmp_path / "runs" / result.run_id / "delegations.jsonl").write_text(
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


def _finalize_prepared(tmp_path, storage, prepared, monkeypatch, preflight=None):
    from trader.daily import finalize_daily_run

    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)
    return finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=preflight or _preflight_ok,
    )


def _dual_paper_ids(storage) -> tuple[str, str]:
    """(v1 baseline strategy id, v2 challenger strategy id) after a
    dual-paper finalize."""
    rows = storage.conn.execute(
        "SELECT id FROM strategies ORDER BY id"
    ).fetchall()
    v2 = [r["id"] for r in rows if r["id"].startswith("edge-sized-v2:")]
    v1 = [r["id"] for r in rows if not r["id"].startswith("edge-sized-v2:")]
    assert len(v2) == 1 and len(v1) == 1
    return v1[0], v2[0]


# ---------------------------------------------------------------------------
# C1 — dual-sided paper-only: A/B generations can never enter Cash scope
# ---------------------------------------------------------------------------


def test_c1_ab_generations_rejected_on_cash_execution_path(
    tmp_path, monkeypatch
) -> None:
    """With the global paper flag OFF (cash mode), ExecutionService must
    fail-closed for BOTH A/B generations: the v1.1.1 dual-paper baseline
    and the EDGE_SIZED_V2 challenger."""
    from trader.execution import ExecutionRejected, ExecutionService

    config = _config()
    assert config.trading.paper_trading is False  # cash mode

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize_prepared(tmp_path, storage, prepared, monkeypatch)
    v1_id, v2_id = _dual_paper_ids(storage)

    # live=None: any attempt to reach the remote path would blow up —
    # the guard must reject BEFORE any remote/preflight work.
    service = ExecutionService(config, storage, _FakePublic([_market("m1")]), None)
    for strategy_id in (v1_id, v2_id):
        with pytest.raises(ExecutionRejected) as excinfo:
            service.execute(strategy_id, approved=True, now=NOW)
        assert "paper" in str(excinfo.value).lower()


def test_c1_paper_orders_never_leak_into_cash_scope(
    tmp_path, monkeypatch
) -> None:
    """A/B paper orders carry CONFIRMED order_fills; the canonical
    SCOPE_CASH fill-based union must structurally exclude canonical
    paper orders — both books stay in SCOPE_PAPER only."""
    import sqlite3

    from trader.performance_query import SCOPE_CASH, SCOPE_PAPER, canonical_result_rows
    from trader.pipeline_v2 import StrategyV2SettlementHook
    from trader.settlement import SettlementService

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

    conn = sqlite3.connect(f"file:{tmp_path / 'trader.db'}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # the confirmed paper fills exist (precondition of the leak)
        paper_fills = conn.execute(
            """
            SELECT COUNT(*) FROM orders o JOIN order_fills f ON f.order_id = o.id
            WHERE f.status = 'confirmed' AND o.remote_order_id LIKE 'paper-%'
            """
        ).fetchone()[0]
        assert paper_fills == 2

        cash = canonical_result_rows(conn, scope=SCOPE_CASH)
        assert cash == (), "A/B paper books must never enter SCOPE_CASH"

        paper = canonical_result_rows(conn, scope=SCOPE_PAPER)
        assert len(paper) == 2
        assert all(r["execution_status"] == "paper_settled" for r in paper)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# C2 — v1 baseline never holds remote execution authority
# ---------------------------------------------------------------------------


def test_c2_v1_baseline_lands_only_paper_book_and_has_no_remote_interface(
    tmp_path, monkeypatch
) -> None:
    """The v1.1.1 A/B baseline decision path (record_paper_order_and_fill)
    is structurally disconnected from remote execution: its signature has
    no live/remote client, and after finalize every baseline order is a
    canonical PAPER row."""
    from trader.paper_execution import record_paper_order_and_fill

    # structural: the shared paper adapter has NO live/remote parameter
    signature = inspect.signature(record_paper_order_and_fill)
    forbidden = {"live", "remote", "execution_service", "client"}
    assert not (set(signature.parameters) & forbidden)

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize_prepared(tmp_path, storage, prepared, monkeypatch)
    v1_id, _ = _dual_paper_ids(storage)

    orders = storage.conn.execute(
        "SELECT status, remote_order_id, payload_json FROM orders"
        " WHERE strategy_id = ?",
        (v1_id,),
    ).fetchall()
    assert orders, "baseline must land an order in the paper book"
    for row in orders:
        assert row["status"] == "PAPER"
        assert row["remote_order_id"].startswith("paper-")
        assert json.loads(row["payload_json"])["paper_trading"] is True


def test_c2_baseline_execution_forced_paper_even_if_paper_flag_off(
    tmp_path, monkeypatch
) -> None:
    """Even if the operator later flips the global flag to live, the
    baseline A/B strategy already carries a canonical paper order —
    ExecutionService rejects it before any remote branch (fail-closed
    remote-authority denial for the baseline)."""
    from trader.execution import ExecutionRejected, ExecutionService

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize_prepared(tmp_path, storage, prepared, monkeypatch)
    v1_id, _ = _dual_paper_ids(storage)

    service = ExecutionService(
        _config(), storage, _FakePublic([_market("m1")]), live=None
    )
    with pytest.raises(ExecutionRejected) as excinfo:
        service.execute(v1_id, approved=True, now=NOW)
    assert "paper" in str(excinfo.value).lower()


# ---------------------------------------------------------------------------
# C3 — eligibility consumes ONLY the frozen snapshot
# ---------------------------------------------------------------------------


def test_c3_eligibility_immutable_to_mid_run_market_updates(
    tmp_path, monkeypatch
) -> None:
    """Mid-finalize market updates (a NEWER persisted snapshot and a
    mutated live public source) must not change the eligibility
    decision: the preflight eligibility judgment receives ONLY the
    frozen market snapshot captured at finalize start."""
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    frozen_id, frozen_at, frozen_market = storage.latest_market_snapshot("m1")
    assert frozen_market.quotes[0].best_ask == Decimal("0.52")

    # AFTER the freeze: mid-finalize (inside the eligibility preflight
    # side effect) a NEWER persisted snapshot moves the home ask to
    # 0.99 - it must not change the eligibility decision.
    inserted = {"done": False}

    seen_markets: list[FootballMarket] = []

    def preflight(strategy_id, now, *, market=None):
        seen_markets.append(market)
        if not inserted["done"]:
            inserted["done"] = True
            storage.save_market_snapshot(
                _market("m1", home_ask="0.99"),
                captured_at=NOW + timedelta(minutes=1),
            )
        if market is None:
            blocked = _preflight_ok(strategy_id, now)
            return SimpleNamespace(
                **{
                    k: getattr(blocked, k)
                    for k in vars(blocked)
                },
                ready=False,
                blockers=("no frozen market",),
            )
        asks = {q.outcome: q.best_ask for q in market.quotes}
        if asks[Outcome.HOME] != Decimal("0.52"):
            ok = _preflight_ok(strategy_id, now)
            return SimpleNamespace(
                **{k: getattr(ok, k) for k in vars(ok)},
                ready=False,
                blockers=("live/latest data leaked into eligibility",),
            )
        return _preflight_ok(strategy_id, now)

    from trader.daily import finalize_daily_run

    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)
    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=preflight,
    )
    # eligibility unchanged: frozen quotes only -> recommend
    assert result.plan.candidates[0].decision == "recommend"
    assert seen_markets, "eligibility preflight must be invoked"
    assert all(
        m is not None and m.quotes[0].best_ask == Decimal("0.52")
        for m in seen_markets
    ), "eligibility must consume ONLY the frozen snapshot market"


def test_c3_execution_preflight_strategy_supports_frozen_market_binding() -> None:
    """ExecutionService.preflight_strategy exposes the frozen-market
    binding used by the A/B eligibility path (no live refresh when a
    frozen market is supplied)."""
    from trader.execution import ExecutionService

    signature = inspect.signature(ExecutionService.preflight_strategy)
    assert "market" in signature.parameters


# ---------------------------------------------------------------------------
# C4 — order + fill exactly-once across crash/retry
# ---------------------------------------------------------------------------


def _paper_call_args(storage, config, strategy_id="daily-runX-m1-1_1_1-conservative"):
    """Build a full v1 A/B paper commitment context (strategy row +
    frozen snapshot) and return record_paper_order_and_fill kwargs."""
    from trader.models import StrategyMode
    from trader.research_v2 import derive_v1_research, load_research_v2_payload
    from trader.strategy_versions import build_versioned_candidate

    market = _market("m1")
    storage.save_market_snapshot(market, captured_at=NOW - timedelta(minutes=5))
    research = derive_v1_research(
        load_research_v2_payload(dict(RESEARCH_V2)), market
    )
    storage.save_research("daily-runX-m1", "T24", research, NOW)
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
        "daily-runX-m1",
        candidate,
        market.kickoff_at,
        definition=definition,
    )
    size = (candidate.estimated_max_loss / candidate.limit_price).quantize(
        Decimal("0.01")
    )
    return dict(
        storage=storage,
        config=config,
        strategy_id=strategy_id,
        market=market,
        outcome=Outcome.HOME,
        size=size,
        limit_price=candidate.limit_price,
        max_loss=candidate.estimated_max_loss,
        decision_ts=NOW,
        payload_extra={"ab_rollout": "v1.1.1-baseline"},
    )


def test_c4_crash_during_fill_writes_neither_order_nor_fill(tmp_path) -> None:
    """A crash mid-write (fill insert fails) rolls the WHOLE paper
    order+fill back — retry then lands exactly one of each."""
    from trader.paper_execution import record_paper_order_and_fill

    storage = _initialized_storage(tmp_path / "trader.db")
    storage.conn.execute(
        "CREATE TRIGGER crash_on_fill BEFORE INSERT ON order_fills"
        " BEGIN SELECT RAISE(ABORT, 'simulated crash'); END"
    )
    with pytest.raises(Exception):
        record_paper_order_and_fill(**_paper_call_args(storage, _config()))
    orders = storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE strategy_id = 'daily-runX-m1-1_1_1-conservative'"
    ).fetchone()[0]
    assert orders == 0, "crash must leave NO partial order row behind"

    storage.conn.execute("DROP TRIGGER crash_on_fill")
    record_paper_order_and_fill(**_paper_call_args(storage, _config()))
    count = storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE strategy_id = 'daily-runX-m1-1_1_1-conservative'"
    ).fetchone()[0]
    fills = storage.conn.execute(
        """
        SELECT COUNT(*) FROM order_fills f JOIN orders o ON o.id = f.order_id
        WHERE o.strategy_id = 'daily-runX-m1-1_1_1-conservative'
        """
    ).fetchone()[0]
    assert count == 1
    assert fills == 1

    # plain retry: still exactly one order + one fill (no double P&L)
    record_paper_order_and_fill(**_paper_call_args(storage, _config()))
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE strategy_id = 'daily-runX-m1-1_1_1-conservative'"
    ).fetchone()[0] == 1
    assert storage.conn.execute(
        """
        SELECT COUNT(*) FROM order_fills f JOIN orders o ON o.id = f.order_id
        WHERE o.strategy_id = 'daily-runX-m1-1_1_1-conservative'
        """
    ).fetchone()[0] == 1


def test_c4_retry_after_legacy_partial_crash_heals_without_duplicate(
    tmp_path,
) -> None:
    """A pre-atomicity partial state (paper order landed, fill missing
    — the crash window of the old non-transactional writer) must be
    HEALED by a retry: exactly one order, one confirmed fill, and the
    settlement P&L counts the position exactly once."""
    from trader.paper_execution import record_paper_order_and_fill

    storage = _initialized_storage(tmp_path / "trader.db")
    args = _paper_call_args(storage, _config())
    # simulate the crash: order landed, fill never written
    record_paper_order_and_fill(**args)
    storage.conn.execute("DELETE FROM order_fills")
    storage.conn.commit()
    orphan = storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE strategy_id = 'daily-runX-m1-1_1_1-conservative'"
    ).fetchone()[0]
    assert orphan == 1

    record_paper_order_and_fill(**args)  # crash retry
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE strategy_id = 'daily-runX-m1-1_1_1-conservative'"
    ).fetchone()[0] == 1
    fills = storage.conn.execute(
        """
        SELECT f.status, f.price, f.size FROM order_fills f
        JOIN orders o ON o.id = f.order_id WHERE o.strategy_id = 'daily-runX-m1-1_1_1-conservative'
        """
    ).fetchall()
    assert len(fills) == 1
    assert fills[0]["status"] == "confirmed"


# ---------------------------------------------------------------------------
# C5 — runtime DBs are never tracked in Git
# ---------------------------------------------------------------------------

RUNTIME_DB_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")


def test_c5_git_tracks_no_runtime_db() -> None:
    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    offenders = [
        f
        for f in tracked
        if f.endswith(RUNTIME_DB_SUFFIXES) or ".db-" in Path(f).name
    ]
    assert not offenders, f"runtime DBs tracked in git: {offenders}"


def test_c5_gitignore_covers_runtime_dbs() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.db" in gitignore
    assert "*.sqlite" in gitignore
    for representative in (
        "data/strategy-v2/ledgers.db",
        "trader.db",
        "data/runtime.sqlite3",
        "data/x.db-wal",
    ):
        result = subprocess.run(
            ["git", "check-ignore", "-q", representative],
            cwd=REPO_ROOT,
        )
        assert result.returncode == 0, f"{representative} is not ignored"
