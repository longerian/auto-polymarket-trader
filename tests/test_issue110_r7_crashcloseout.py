"""R7 crash/retry + paper-book isolation closeout regressions (PR #118).

Item 1  daily finalize is exactly-once recoverable across a hard
        crash at ANY stage (v1 pass / between plan and v2 pass /
        inside the v2 pass): retry always reaches the FULL cohort —
        Forecast=1 + Counterfactual=3 + v1 Paper=1 + v2 Paper=1 —
        reusing the ORIGINALLY frozen snapshot identity (never a
        re-resolved "latest").
Item 2  the v1.1.1 A/B paper baseline owns an ISOLATED paper risk
        book (same shape as the EDGE_SIZED_V2 generation book):
        v1/v2 accumulate to their OWN caps independently and neither
        touches the real (live/cash) portfolio book.
Item 3  the v1 paper order's stake/risk comes from the REAL frozen
        preflight sizing (target_size/max_loss), not a recomputation
        from the strategy candidate.
Item 4  the v2 canonical paper fill is exactly-once at the FILL
        layer: an order-level retry after a crash (new decision_ts)
        reuses the persisted remote order id and lands exactly one
        verified fill — P&L can never be duplicated.
Item 5  both books' canonical records reverse-lookup to the SAME
        research lineage id (frozen research artifact hash) and the
        SAME frozen snapshot id; an explicitly-passed frozen snapshot
        id is immutable lineage (save_strategy conflict-verified).
"""

from __future__ import annotations

import hashlib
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

RESEARCH_V2 = {
    "market_id": "m1",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.75", "draw": "0.15", "away": "0.10"},
    "confidence": "medium",
    "evidence": [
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
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}


def _market(market_id: str = "m1", kickoff=None) -> FootballMarket:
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
        kickoff_at=kickoff or NOW + timedelta(hours=5),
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


def _initialized_storage(path=None):
    from trader.storage import Storage

    storage = (
        Storage.open(Path(path)) if path else Storage.open(Path(":memory:"))
    )
    storage.initialize(_config().strategies)
    return storage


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


def _prepare_run(
    tmp_path,
    storage,
    *,
    research=None,
    prepare_now=NOW,
    market=None,
    keys=("m001",),
):
    from trader.daily import prepare_daily_run

    result = prepare_daily_run(
        storage,
        _FakePublic([market or _market()]),
        ("epl",),
        tmp_path / "runs",
        24,
        prepare_now,
    )
    research = research or RESEARCH_V2
    for key in keys:
        (result.research_dir / f"{key}.json").write_text(
            json.dumps(research), encoding="utf-8"
        )
    storage.sync_remote_state(
        [], [], [], prepare_now,
        account={"cash": "500", "position_value": "0", "equity": "500"},
    )
    ledger = tmp_path / "runs" / result.run_id / "delegations.jsonl"
    ledger.write_text(
        "".join(
            json.dumps(_receipt_line(run_id=result.run_id, candidate_key=k))
            + "\n"
            for k in keys
        ),
        encoding="utf-8",
    )
    return result


def _preflight_report(strategy_id, now, *, target_size="9", max_loss="4.68"):
    return SimpleNamespace(
        ready=True,
        blockers=(),
        limit_price=Decimal("0.52"),
        current_ask=Decimal("0.52"),
        min_order_size=Decimal("5"),
        minimum_required_cost=Decimal("2.60"),
        risk_budget=Decimal("5"),
        target_size=Decimal(target_size),
        max_loss=Decimal(max_loss),
        profit_if_hit=Decimal("4.32"),
        max_loss_fraction=Decimal("0.20"),
        reference_capital=Decimal("500"),
        cash_reserve=Decimal("0"),
    )


def _finalize(tmp_path, storage, prepared, monkeypatch, at=NOW, config=None,
              preflight=None):
    from trader.daily import finalize_daily_run

    ledgers_path = tmp_path / "ledgers.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)
    result = finalize_daily_run(
        storage=storage,
        config=config or _config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=at,
        preflight_strategy=preflight or (
            lambda sid, n: _preflight_report(sid, n)
        ),
    )
    return result, ledgers_path


def _counts(storage, ledgers_path):
    ledgers = LedgerStore(ledgers_path)
    conn = storage.conn
    v1_paper = conn.execute(
        """
        SELECT COUNT(*) FROM orders
        WHERE json_extract(payload_json, '$.ab_rollout') IS NOT NULL
        """
    ).fetchone()[0]
    v2_orders = conn.execute(
        """
        SELECT COUNT(*) FROM orders
        WHERE json_extract(payload_json, '$.generation') = 'edge_sized_v2'
        """
    ).fetchone()[0]
    fills = conn.execute("SELECT COUNT(*) FROM order_fills").fetchone()[0]
    forecast = len(ledgers.forecast_records(market_id="m1"))
    counterfactual = len(ledgers.counterfactual_records(market_id="m1"))
    return {
        "v1_paper": v1_paper,
        "v2_orders": v2_orders,
        "fills": fills,
        "forecast": forecast,
        "counterfactual": counterfactual,
    }


# ---------------------------------------------------------------------------
# Item 1: finalize crash recovery (exactly-once across the WHOLE flow)
# ---------------------------------------------------------------------------


def test_finalize_crash_between_plan_and_v2_pass_recovers(tmp_path, monkeypatch):
    """Hard crash after the v1 plan is persisted but before the v2 pass:
    retry must still produce the FULL cohort reusing the ORIGINALLY
    frozen snapshot (a newer snapshot written meanwhile is ignored)."""
    import trader.daily as daily

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    frozen_id, _, _ = storage.latest_market_snapshot("m1")

    real_run = daily._run_v2_decisions
    calls = {"n": 0}

    def crashing_v2(**kwargs):
        calls["n"] += 1
        raise SystemExit("hard crash mid-finalize (v2 pass)")

    monkeypatch.setattr(daily, "_run_v2_decisions", crashing_v2)
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch)
    assert (tmp_path / "runs" / prepared.run_id / "strategy-plan.json").is_file()
    assert not (
        tmp_path / "runs" / prepared.run_id / "v2-decisions.json"
    ).is_file(), "crash happened before the v2 artifact landed"

    # a NEWER snapshot lands between crash and retry — recovery must
    # still use the ORIGINALLY frozen snapshot identity
    newer = _market("m1").model_copy(deep=True)
    newer.quotes[0].best_ask = Decimal("0.11")
    storage.save_market_snapshot(newer, captured_at=NOW + timedelta(hours=1))

    monkeypatch.setattr(daily, "_run_v2_decisions", real_run)
    result, ledgers_path = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=NOW + timedelta(minutes=2)
    )

    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert v2[0]["snapshot_id"] == frozen_id
    counts = _counts(storage, ledgers_path)
    assert counts == {
        "v1_paper": 1,
        "v2_orders": 1,
        "fills": 2,
        "forecast": 1,
        "counterfactual": 3,
    }
    ledgers = LedgerStore(ledgers_path)
    assert ledgers.forecast_records(market_id="m1")[0]["snapshot_id"] == (
        frozen_id
    )

    # a THIRD full retry adds nothing (idempotent completion)
    _finalize(
        tmp_path, storage, prepared, monkeypatch, at=NOW + timedelta(minutes=3)
    )
    assert _counts(storage, ledgers_path) == counts


def test_finalize_crash_mid_v1_pass_is_exactly_once(tmp_path, monkeypatch):
    """Crash in the middle of the v1 pass (before the plan exists): the
    retry lands byte-identical durable state vs a clean single run."""
    import trader.daily as daily

    def _snapshot_state(tmp):
        storage = _initialized_storage(tmp / "trader.db")
        prepared = _prepare_run(tmp, storage)
        result, ledgers_path = _finalize(tmp, storage, prepared, monkeypatch)
        return storage, ledgers_path

    clean_storage, clean_ledgers = _snapshot_state(tmp_path / "clean")

    crash_tmp = tmp_path / "crash"
    storage = _initialized_storage(crash_tmp / "trader.db")
    prepared = _prepare_run(crash_tmp, storage)

    real_write = daily._atomic_write

    def crashing_write(path, content):
        if Path(path).name == "strategy-plan.json":
            raise SystemExit("hard crash mid-v1 (plan not yet written)")
        return real_write(path, content)

    ledgers_path = crash_tmp / "ledgers.sqlite3"
    monkeypatch.setattr(daily, "DEFAULT_LEDGERS_PATH", ledgers_path)
    monkeypatch.setattr(daily, "_atomic_write", crashing_write)
    from trader.daily import finalize_daily_run

    with pytest.raises(SystemExit):
        finalize_daily_run(
            storage=storage,
            config=_config(),
            runs_dir=crash_tmp / "runs",
            run_id=prepared.run_id,
            now=NOW,
            preflight_strategy=lambda sid, n: _preflight_report(sid, n),
        )

    monkeypatch.setattr(daily, "_atomic_write", real_write)
    finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=crash_tmp / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda sid, n: _preflight_report(sid, n),
    )

    # compare the crash-recovered state to the clean single-run state
    def core_state(storage, ledgers_path, run_dir):
        conn = storage.conn
        return {
            "strategies": conn.execute(
                "SELECT COUNT(*) FROM strategies"
            ).fetchone()[0],
            "orders": conn.execute(
                "SELECT COUNT(*) FROM orders"
            ).fetchone()[0],
            "fills": conn.execute(
                "SELECT COUNT(*) FROM order_fills"
            ).fetchone()[0],
            "order_payloads": sorted(
                r["payload_json"]
                for r in conn.execute("SELECT payload_json FROM orders")
            ),
            "strategy_snapshots": sorted(
                str(r["market_snapshot_id"])
                for r in conn.execute(
                    "SELECT market_snapshot_id FROM strategies"
                    " ORDER BY market_snapshot_id"
                )
            ),
            "forecast": len(
                LedgerStore(ledgers_path).forecast_records(market_id="m1")
            ),
            "counterfactual": len(
                LedgerStore(ledgers_path).counterfactual_records(market_id="m1")
            ),
        }

    clean_run_dir = tmp_path / "clean" / "runs"
    crash_run_dir = crash_tmp / "runs"
    assert core_state(
        clean_storage, clean_ledgers, clean_run_dir
    ) == core_state(storage, ledgers_path, crash_run_dir)


# ---------------------------------------------------------------------------
# Item 2: v1 paper risk book isolation
# ---------------------------------------------------------------------------

V1_PAPER_GENERATION = "v1_1_1_paper_baseline"


def test_v1_v2_paper_risk_books_are_isolated(tmp_path, monkeypatch):
    """v1/v2 paper books accumulate to their OWN caps independently;
    neither consumes the other book or the real (live/cash) book."""
    from trader.risk_v2 import (
        daily_originated_risk,
        per_market_originated_risk,
    )
    from trader.strategy_versions import ImplementationGeneration

    kickoff = NOW + timedelta(days=3)
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(
        tmp_path, storage, market=_market(kickoff=kickoff)
    )
    # small equity keeps the v2 Kelly stake <= 1% * 100 = 1.00
    storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "300", "position_value": "0", "equity": "300"},
    )
    result, ledgers_path = _finalize(tmp_path, storage, prepared, monkeypatch)
    assert result.plan.candidates[0].decision == "recommend"

    def _book_max_loss(generation):
        rows = storage.conn.execute(
            """
            SELECT orders.payload_json FROM orders
            WHERE json_extract(orders.payload_json, '$.generation') = ?
            """,
            (generation,),
        ).fetchall()
        assert rows, f"no orders in the {generation} paper book"
        return Decimal(
            json.loads(rows[0]["payload_json"])["max_loss"]
        )

    v1_ml = _book_max_loss(V1_PAPER_GENERATION)
    v2_ml = _book_max_loss(
        ImplementationGeneration.EDGE_SIZED_V2.value
    )

    # per-book accumulation from REAL finalize orders only
    assert per_market_originated_risk(
        storage, "m1", generation=V1_PAPER_GENERATION
    ) == v1_ml
    assert per_market_originated_risk(
        storage, "m1", generation=ImplementationGeneration.EDGE_SIZED_V2.value
    ) == v2_ml
    # the LIVE book sees NEITHER paper book
    assert per_market_originated_risk(
        storage, "m1",
        exclude_generation=ImplementationGeneration.EDGE_SIZED_V2.value,
    ) == Decimal("0")
    assert storage.risk_totals(NOW.date())[1] == Decimal("0")

    # ---- run 2 (next day): issue #296 — a same-market T-24 re-commit
    # is now an idempotency SKIP, not a new risk walk, so each run-2
    # scenario uses its OWN market with the OTHER book's prior
    # per-market risk seeded to mirror run 1 exactly (proving the two
    # books accumulate independently of each other).
    def _seed_book_risk(store, *, market_id, generation, max_loss):
        # the prior commitment is seeded with decision_phase='T2': it
        # consumes the per-market cap exactly like a real prior order,
        # but does NOT trip the issue #296 (market, phase='T24')
        # idempotency gate — which would (correctly) skip the whole
        # risk walk this test exercises.
        conn = store.conn
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (?, 'seed-event', 'epl', 'seed', ?, '',
                      1, 0, '{}')
            """,
            (market_id, NOW.isoformat()),
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES (?, ?, 'T2', ?, '{}')
            """,
            (f"seed-r-{market_id}", market_id, NOW.isoformat()),
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, market_snapshot_id,
                decision_phase, created_at
            ) VALUES (?, ?, ?, 'conservative', 0, 'candidate',
                      ?, '{}', NULL, 'T2', ?)
            """,
            (
                f"seed-s-{generation}-{market_id}",
                f"seed-r-{market_id}",
                market_id,
                NOW.isoformat(),
                NOW.isoformat(),
            ),
        )
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?)
            """,
            (
                f"seed-{generation}-{market_id}",
                f"seed-s-{generation}-{market_id}",
                f"paper-seed-{generation}-{market_id}",
                NOW.isoformat(),
                NOW.isoformat(),
                json.dumps(
                    {
                        "paper_trading": True,
                        "generation": generation,
                        "max_loss": str(max_loss),
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            ),
        )
        conn.commit()

    now2 = NOW + timedelta(days=1)

    # (a) cap blocks the v1 book (2*v1_ml exceeds it) while the v2
    #     book still fits twice
    cap_a = v1_ml * 2 - Decimal("0.01")
    assert v2_ml * 2 <= cap_a, "test premise: v2 stake fits twice"
    _seed_book_risk(
        storage,
        market_id="m2",
        generation=V1_PAPER_GENERATION,
        max_loss=v1_ml,
    )
    prepared2 = _prepare_run(
        tmp_path, storage,
        prepare_now=now2,
        market=_market("m2", kickoff=now2 + timedelta(days=2)),
        research={**RESEARCH_V2, "market_id": "m2"},
    )
    config_a = _config(per_market_cap_usd=str(cap_a))
    result_a, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, at=now2, config=config_a
    )
    decision = result_a.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert any(
        "v1 paper risk book" in blocker for blocker in decision.blockers
    )
    v2 = json.loads(
        (result_a.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order", (
        "v2 book must be unaffected by the v1 book cap"
    )
    # the blocked v1 attempt landed NO new order (run 1's order + the
    # seeded prior commitment are the only v1-book rows)
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = ?",
        (V1_PAPER_GENERATION,),
    ).fetchone()[0] == 2

    # (b) fresh environment: cap blocks the v2 book while the v1 book
    #     still fits (tiny preflight max_loss)
    tmp_b = tmp_path / "b"
    storage_b = _initialized_storage(tmp_b / "trader.db")
    kickoff_b = NOW + timedelta(days=3)
    prepared_b = _prepare_run(
        tmp_b, storage_b, market=_market(kickoff=kickoff_b)
    )
    storage_b.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "300", "position_value": "0", "equity": "300"},
    )
    small_preflight = lambda sid, n: _preflight_report(  # noqa: E731
        sid, n, target_size="2", max_loss="0.40"
    )
    result_b, _ = _finalize(
        tmp_b, storage_b, prepared_b, monkeypatch, preflight=small_preflight
    )
    v2_ml_b = _book_max_loss_for(
        storage_b, ImplementationGeneration.EDGE_SIZED_V2.value
    )
    cap_b = v2_ml_b * 2 - Decimal("0.01")
    assert Decimal("0.40") * 2 <= cap_b, "test premise: v1 fits twice"

    now2_b = NOW + timedelta(days=1)
    _seed_book_risk(
        storage_b,
        market_id="m2",
        generation=ImplementationGeneration.EDGE_SIZED_V2.value,
        max_loss=v2_ml_b,
    )
    prepared_b2 = _prepare_run(
        tmp_b, storage_b,  # same runs root
        prepare_now=now2_b,
        market=_market("m2", kickoff=now2_b + timedelta(days=2)),
        research={**RESEARCH_V2, "market_id": "m2"},
    )
    config_b = _config(per_market_cap_usd=str(cap_b))
    result_b2, _ = _finalize(
        tmp_b, storage_b, prepared_b2, monkeypatch, at=now2_b,
        config=config_b, preflight=small_preflight,
    )
    assert result_b2.plan.candidates[0].decision == "recommend", (
        "v1 book must be unaffected by the v2 book cap"
    )
    v2_b = json.loads(
        (result_b2.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_b[0]["status"] == "risk_blocked"


def _book_max_loss_for(storage, generation):
    rows = storage.conn.execute(
        """
        SELECT orders.payload_json FROM orders
        WHERE json_extract(orders.payload_json, '$.generation') = ?
        """,
        (generation,),
    ).fetchall()
    assert rows
    return Decimal(json.loads(rows[0]["payload_json"])["max_loss"])


# ---------------------------------------------------------------------------
# Item 3: v1 paper order uses the REAL preflight sizing
# ---------------------------------------------------------------------------


def test_v1_paper_order_uses_real_preflight_sizing(tmp_path, monkeypatch):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    # preflight sizing deliberately DIVERGES from any recomputation
    # the candidate could produce
    preflight = lambda sid, n: _preflight_report(  # noqa: E731
        sid, n, target_size="7", max_loss="3.50"
    )
    _finalize(tmp_path, storage, prepared, monkeypatch, preflight=preflight)

    row = storage.conn.execute(
        """
        SELECT payload_json FROM orders
        WHERE json_extract(payload_json, '$.ab_rollout') IS NOT NULL
        """
    ).fetchone()
    assert row is not None
    payload = json.loads(row["payload_json"])
    assert Decimal(payload["size"]) == Decimal("7")
    assert Decimal(payload["max_loss"]) == Decimal("3.50")
    fill = storage.conn.execute(
        """
        SELECT f.size FROM order_fills f JOIN orders o ON o.id = f.order_id
        WHERE o.id = (SELECT id FROM orders WHERE payload_json = ?)
        """,
        (row["payload_json"],),
    ).fetchone()
    assert Decimal(fill["size"]) == Decimal("7")


# ---------------------------------------------------------------------------
# Item 4: v2 fill-layer exactly-once on crash/retry
# ---------------------------------------------------------------------------


def test_v2_fill_retry_after_crash_is_exactly_once(tmp_path, monkeypatch):
    """Order landed, crash BEFORE the executed-ledger projection; the
    retry (with a NEW decision_ts) must land EXACTLY one order and one
    fill — reusing the persisted remote order id, never a second fill."""
    storage = _initialized_storage(tmp_path / "trader.db")
    market = _market()
    snapshot_id = storage.save_market_snapshot(market, captured_at=SNAPSHOT_TS)

    kwargs = dict(
        market=market,
        research_payload_json=json.dumps(RESEARCH_V2),
        market_id="m1",
        research_run_id="20260829T1200",
        lineage_key="20260829T1200:m1:home",
        snapshot_ts=SNAPSHOT_TS,
        outcome="home",
        size=Decimal("5"),
        entry_cost=Decimal("2.60"),
        net_edge=Decimal("0.05"),
        max_loss=Decimal("2.60"),
        fill_price=Decimal("0.52"),
        fee=Decimal("0.01"),
        snapshot_id=snapshot_id,
    )
    storage.record_v2_paper_commitment(decision_ts=NOW, **kwargs)
    # crash + retry with a DIFFERENT decision timestamp (recovered run)
    storage.record_v2_paper_commitment(
        decision_ts=NOW + timedelta(minutes=30), **kwargs
    )

    orders = storage.conn.execute(
        """
        SELECT id, remote_order_id FROM orders
        WHERE json_extract(payload_json, '$.generation') = 'edge_sized_v2'
        """
    ).fetchall()
    assert len(orders) == 1
    fills = storage.conn.execute(
        "SELECT * FROM order_fills WHERE order_id = ?", (orders[0]["id"],)
    ).fetchall()
    assert len(fills) == 1, "P&L must never be duplicated on retry"
    assert fills[0]["remote_trade_id"] == f"{orders[0]['remote_order_id']}:fill:0"


# ---------------------------------------------------------------------------
# Item 5: shared research lineage + frozen snapshot reverse-lookup
# ---------------------------------------------------------------------------


def test_reverse_lookup_shared_research_lineage_and_snapshot(tmp_path, monkeypatch):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    frozen_id, _, _ = storage.latest_market_snapshot("m1")
    result, _ = _finalize(tmp_path, storage, prepared, monkeypatch)

    research_bytes = (
        tmp_path / "runs" / prepared.run_id / "research" / "m001.json"
    ).read_bytes()
    expected_lineage = hashlib.sha256(research_bytes).hexdigest()[:16]

    rows = storage.conn.execute(
        """
        SELECT payload_json FROM orders
        WHERE json_extract(payload_json, '$.ab_rollout') IS NOT NULL
           OR json_extract(payload_json, '$.generation') = 'edge_sized_v2'
        """
    ).fetchall()
    assert len(rows) == 2
    lineages, snapshots = set(), set()
    for row in rows:
        payload = json.loads(row["payload_json"])
        lineages.add(payload["research_lineage_id"])
        snapshots.add(payload["market_snapshot_id"])
    assert lineages == {expected_lineage}
    assert snapshots == {frozen_id}
    # the frozen snapshot id is also immutable lineage: a same-id
    # save_strategy retry with a DIFFERENT explicit snapshot id must
    # fail closed
    from trader.storage import StorageConflictError

    newer_id = storage.save_market_snapshot(
        _market(), captured_at=NOW + timedelta(minutes=5)
    )
    strategy_row = storage.conn.execute(
        """
        SELECT id, research_id FROM strategies
        WHERE id NOT LIKE 'edge-sized-v2:%' AND market_snapshot_id = ?
        """,
        (frozen_id,),
    ).fetchone()
    assert strategy_row is not None
    candidate = storage.conn.execute(
        "SELECT payload_json FROM strategies WHERE id = ?",
        (strategy_row["id"],),
    ).fetchone()
    from trader.models import StrategyCandidate

    parsed = StrategyCandidate.model_validate_json(candidate["payload_json"])
    with pytest.raises(StorageConflictError):
        storage.save_strategy(
            strategy_row["id"],
            strategy_row["research_id"],
            parsed,
            NOW + timedelta(hours=4),
            market_snapshot_id=newer_id,
        )
