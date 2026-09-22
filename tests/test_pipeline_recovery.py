"""Canonical #110 strategy-v2 crash/closeout/recovery regressions (PR #118).

Companion to ``test_pipeline_v2.py`` (the decision pipeline); this
module owns the recovery & settlement semantics:

- R7 crash/retry + paper-book isolation: finalize is exactly-once
  recoverable across a hard crash at ANY stage, v1/v2 paper risk books
  are isolated generation books, fill-layer exactly-once, shared
  research lineage + immutable frozen snapshot id.
- R9 closeout: the frozen decision context (decision_ts/equity/config
  revision) drives recovery of a partially-written v2 (and v1) pass;
  delayed retries are exactly-once even past the freshness window;
  config drift fails closed; the paper baseline path never builds the
  live gateway.
- R10 recovery-first idempotent retry: same-lineage retries never
  re-run risk/count gates against themselves; only DISTINCT decisions
  are breaker/cap blocked.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.config import (
    AutoTradingConfig,
    CompetitionConfig,
    AppConfig,
    RiskConfig,
    StrategyV2Config,
)
from trader.ledgers import LedgerStore
from trader.models import ExecutionMode, FootballMarket, Outcome, OutcomeQuote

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


# ===========================================================================
# R9 closeout: frozen decision context + failure-injection matrix
# ===========================================================================

RETRY_AT = NOW + timedelta(minutes=40)  # far past the 120s freshness window


def _fresh_config(**overrides):
    # tiny freshness window: a retry-now join would be judged stale —
    # only the ORIGINALLY frozen decision_ts keeps the snapshot legal
    return _config(max_market_snapshot_age_seconds=120, **overrides)


def _crash_point(
    monkeypatch,
    *,
    module_cls,
    name,
    when,
    count=1,
):
    """Arm a SystemExit crash at an exact ledger/commitment write."""
    real = getattr(module_cls, name)
    state = {"armed": True, "calls": 0}

    def wrapper(self, *args, **kwargs):
        state["calls"] += 1
        hit = state["calls"] == count and state["armed"]
        if hit and when == "before":
            raise SystemExit(f"hard crash before {name} #{count}")
        result = real(self, *args, **kwargs)
        if hit and when == "after":
            raise SystemExit(f"hard crash after {name} #{count}")
        return result

    wrapper.state = state
    monkeypatch.setattr(module_cls, name, wrapper)
    return state


def _durable_state(storage, ledgers_path: Path) -> dict:
    from trader.ledgers import LedgerStore

    ledgers = LedgerStore(ledgers_path)
    forecasts = [
        {
            "market_id": row["market_id"],
            "decision_ts": row["decision_ts"],
            "snapshot_id": row["snapshot_id"],
            "selected_outcome": row["selected_outcome"],
        }
        for row in ledgers.forecast_records(market_id="m1")
    ]
    counterfactuals = sorted(
        (
            row["decision_ts"],
            row["outcome"],
            str(row["counterfactual_size"]),
            str(row["net_edge"]),
        )
        for row in ledgers.counterfactual_records(market_id="m1")
    )
    executed = sorted(
        (
            row["decision_ts"],
            row["outcome"],
            str(row["size"]),
            str(row["fill_price"]),
            str(row["fee"]),
        )
        for row in ledgers.executed_records(market_id="m1")
    )
    orders = sorted(
        row["payload_json"]
        for row in storage.conn.execute("SELECT payload_json FROM orders")
    )
    fills = sorted(
        (
            str(row["price"]),
            str(row["size"]),
            str(row["fee_amount"] or "0"),
        )
        for row in storage.conn.execute(
            "SELECT price, size, fee_amount FROM order_fills"
        )
    )
    return {
        "forecast": forecasts,
        "counterfactual": counterfactuals,
        "executed": executed,
        "orders": orders,
        "fills": fills,
    }


CRASH_POINTS = {
    "after_forecast": dict(
        module="trader.ledgers.LedgerStore",
        name="record_forecast",
        when="after",
    ),
    "mid_counterfactual": dict(
        module="trader.ledgers.LedgerStore",
        name="record_counterfactual",
        when="after",
        count=2,
    ),
    "after_canonical_order": dict(
        module="trader.storage.Storage",
        name="record_v2_paper_commitment",
        when="after",
    ),
    "before_executed": dict(
        module="trader.ledgers.LedgerStore",
        name="record_executed",
        when="before",
    ),
    "after_executed": dict(
        module="trader.ledgers.LedgerStore",
        name="record_executed",
        when="after",
    ),
}


@pytest.mark.parametrize("point", sorted(CRASH_POINTS))
def test_partial_v2_crash_retry_is_exactly_once_and_frozen_in_time(
    tmp_path, monkeypatch, point
):
    spec = CRASH_POINTS[point]
    module_name, _, class_name = spec["module"].rpartition(".")
    import importlib

    cls = getattr(importlib.import_module(module_name), class_name)

    # ---- clean reference run (original decision context: NOW, eq 500)
    clean = tmp_path / "clean"
    clean_storage = _initialized_storage(clean / "trader.db")
    clean_prepared = _prepare_run(clean, clean_storage)
    result_clean, clean_ledgers = _finalize(
        clean, clean_storage, clean_prepared, monkeypatch, config=_fresh_config()
    )
    clean_state = _durable_state(clean_storage, clean_ledgers)
    assert len(clean_state["forecast"]) == 1
    assert len(clean_state["counterfactual"]) == 3
    assert len(clean_state["executed"]) == 1
    assert len(clean_state["orders"]) == 2  # v1 paper + v2 paper
    assert len(clean_state["fills"]) == 2
    v2_clean = json.loads(
        (result_clean.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_clean[0]["status"] == "paper_order"

    # ---- crash run: identical context, hard crash mid-v2-pass
    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage)
    state = _crash_point(
        monkeypatch,
        module_cls=cls,
        name=spec["name"],
        when=spec["when"],
        count=spec.get("count", 1),
    )
    with pytest.raises(SystemExit):
        _finalize(crash, storage, prepared, monkeypatch, config=_fresh_config())
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # the checkpoint carries the COMPLETE immutable decision context
    checkpoint = json.loads(
        (crash / "runs" / prepared.run_id / "frozen-snapshots.json").read_text(
            encoding="utf-8"
        )
    )
    assert checkpoint["decision_ts"] == NOW.isoformat()
    assert Decimal(checkpoint["equity"]) == Decimal("500")
    assert checkpoint["config_revision"], "config revision must be frozen"
    from trader.config import ab_decision_config_revision

    # R9 (PR #118 P0-1): the frozen revision covers ALL decision-
    # affecting config — strategy_v2 AND config.risk AND the active v1
    # definition/parameters
    assert (
        checkpoint["config_revision"]
        == ab_decision_config_revision(_fresh_config())
    )

    # ---- delayed retry: account equity CHANGED and the retry time is
    # far past the 120s freshness window. The ORIGINAL frozen decision
    # context (decision_ts + equity) must drive the recovery.
    storage.sync_remote_state(
        [], [], [], RETRY_AT,
        account={"cash": "9999", "position_value": "0", "equity": "9999"},
    )
    state["armed"] = False
    result, ledgers_path = _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT, config=_fresh_config()
    )
    assert (result.run_dir / "v2-decisions.json").is_file()

    # exactly-once: full cohort, byte-identical to the clean run
    assert _durable_state(storage, ledgers_path) == clean_state
    v2_retry = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_retry[0]["status"] == "paper_order"
    assert v2_retry[0]["size"] == v2_clean[0]["size"]

    # a THIRD full retry adds nothing (idempotent completion)
    _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT + timedelta(minutes=1),
        config=_fresh_config(),
    )
    assert _durable_state(storage, ledgers_path) == clean_state


def test_config_revision_drift_fails_closed(tmp_path, monkeypatch):
    from trader.storage import Storage

    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage)
    state = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(crash, storage, prepared, monkeypatch, config=_fresh_config())
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # retry under a DRIFTED strategy_v2 config: fail closed, no silent
    # recomputation of a different A/B decision, artifact not landed
    drifted = _fresh_config(per_market_cap_usd="15")
    state["armed"] = False
    with pytest.raises(ValueError, match="config revision drifted"):
        _finalize(
            crash, storage, prepared, monkeypatch, at=RETRY_AT, config=drifted
        )
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # the SAME config recovers normally
    result, ledgers_path = _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT, config=_fresh_config()
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert len(_durable_state(storage, ledgers_path)["orders"]) == 2


# ---------------------------------------------------------------------------
# P0-2: paper-only eligibility/sizing context for the v1 A/B baseline
# ---------------------------------------------------------------------------


class _GeoBlockedPublic(_FakePublic):
    def check_geoblock(self):
        return SimpleNamespace(blocked=True, country="XX", region="XX")


class _HostileLiveGateway:
    """A live execution environment that is unavailable on EVERY axis:
    geo blocked, zero cash / collateral allowance, account config
    mismatch, live risk exhausted, live fee endpoint down."""

    def account_state(self):
        return {
            "cash": Decimal("0"),
            "position_value": Decimal("0"),
            "equity": Decimal("500"),
            "open_risk": Decimal("0"),
            "collateral_allowance": Decimal("0"),
            "balance_matches_configured_order": False,
            "positions": [],
        }

    def open_orders(self):
        return []

    def trades(self):
        return []

    def positions(self):
        return []

    def platform_fee_descriptor(self, token_id):
        from trader.polymarket_live import PlatformFeeUnavailable

        raise PlatformFeeUnavailable("live fee endpoint down")


def _market_with_min(market_id: str = "m1"):
    from trader.models import OutcomeQuote

    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"tok-{outcome.value}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
            min_order_size=Decimal("5"),
            tick_size=Decimal("0.01"),
        )

    from trader.models import FootballMarket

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


def test_p0_2_v1_baseline_paper_context_immune_to_live_environment(
    tmp_path, monkeypatch
):
    from trader.execution import ExecutionService

    storage = _initialized_storage(tmp_path / "trader.db")
    market = _market_with_min()
    prepared = _prepare_run(tmp_path, storage, market=market)
    frozen = storage.latest_market_snapshot("m1")
    # paper reference capital: min(1000*1%, 8) = 8 -> budget 8*0.5 = 4
    storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "1000", "position_value": "0", "equity": "1000"},
    )

    service = ExecutionService(
        _config(), storage, _GeoBlockedPublic([market]), _HostileLiveGateway()
    )
    # live risk capacity fully exhausted
    monkeypatch.setattr(
        storage, "daily_remaining", Decimal("0"), raising=False
    )
    monkeypatch.setattr(
        storage, "open_remaining", Decimal("0"), raising=False
    )

    # the production dual-paper wiring: paper-only baseline context
    result, ledgers_path = _finalize(
        tmp_path,
        storage,
        prepared,
        monkeypatch,
        preflight=service.paper_baseline_preflight_strategy,
    )
    decision = result.plan.candidates[0]
    assert decision.decision == "recommend", list(decision.blockers)

    conn = storage.conn
    v1_paper = conn.execute(
        "SELECT payload_json FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchall()
    v2_paper = conn.execute(
        "SELECT payload_json FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchall()
    assert len(v1_paper) == 1 and len(v2_paper) == 1, (
        "the hostile LIVE environment must not stop either paper book"
    )

    # the v1 paper sizing came from the PAPER context: paper reference
    # capital (equity 500) + the shared paper fee model
    v1_payload = json.loads(v1_paper[0]["payload_json"])
    assert Decimal(v1_payload["fee"]) >= 0
    assert Decimal(v1_payload["size"]) > 0

    # the paper-only report itself: ready, paper fee source, paper
    # capital budget (min(1000*1%, 8) = 8 -> budget 8*0.5 = 4)
    paper_report = service.paper_baseline_preflight_strategy(
        decision.recommended_strategy_id,
        NOW,
        market=frozen[2],
        # R9 (PR #118 P0-1): the paper reference capital is the frozen
        # checkpoint equity binding, never a latest_account_snapshot()
        frozen_equity=Decimal("1000"),
    )
    assert paper_report.ready, list(paper_report.blockers)
    assert paper_report.fee_source == "paper_fee_model"
    assert paper_report.risk_budget == Decimal("4")
    assert paper_report.geo_blocked is False

    # counterfactual: the REAL live preflight under the same hostile
    # environment IS blocked (geo / collateral / live risk / live fee)
    # — the environment difference is real but must not leak into the
    # A/B paper judgment (the live sync below overwrites the persisted
    # account with the hostile gateway state, so the paper checks run
    # FIRST)
    live_report = service.preflight_strategy(
        decision.recommended_strategy_id, NOW, market=frozen[2]
    )
    assert not live_report.ready
    blockers = " | ".join(live_report.blockers)
    for fragment in (
        "geographic restriction",
        "collateral",
        "daily risk capacity",
        "platform fee is unavailable",
    ):
        assert fragment in blockers, blockers


# ---------------------------------------------------------------------------
# P1-1: head-to-head pairing key includes research_lineage_id
# ---------------------------------------------------------------------------


def test_p1_1_head_to_head_pairs_only_same_research_lineage(
    tmp_path, monkeypatch
):
    """Same (market_id, market_snapshot_id) but a DIFFERENT frozen
    research artifact hash must NOT be mis-paired; lineage-less dirty
    rows stay unpaired diagnostics only."""
    from test_pipeline_v2 import _settled_pair
    from trader.ledgers import LedgerStore as _LedgerStore
    from trader.promotion_metrics_v2 import head_to_head_report

    storage, ledgers_path = _settled_pair(tmp_path, monkeypatch)
    conn = storage.conn

    # the REAL v1 baseline strategy/order of the settled pair
    real_v1 = conn.execute(
        """
        SELECT s.id AS sid, s.payload_json AS spayload, s.research_id,
               s.market_id, s.mode, s.valid_until,
               s.strategy_definition_id, s.market_snapshot_id,
               s.decision_phase,
               (SELECT payload_json FROM orders
                 WHERE strategy_id = s.id ORDER BY id LIMIT 1)
                   AS opayload
        FROM strategies s
        WHERE json_extract(s.payload_json, '$.generation') IS NULL
          AND EXISTS(SELECT 1 FROM strategy_results sr
                     WHERE sr.strategy_id = s.id)
        """
    ).fetchone()
    assert real_v1 is not None and real_v1["opayload"] is not None

    # an IMPOSTOR v1.1.1 row: SAME market + SAME snapshot id, but a
    # DIFFERENT research lineage (a re-finalize with edited research)
    impostor_order = json.loads(real_v1["opayload"])
    impostor_order["research_lineage_id"] = "deadbeefdeadbeef"
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, strategy_definition_id,
            market_snapshot_id, decision_phase, created_at
        ) VALUES ('impostor-s', ?, 'm1', 'conservative', 0, 'candidate',
                  ?, ?, ?, ?, 'T24', ?)
        """,
        (
            real_v1["research_id"],
            real_v1["valid_until"],
            real_v1["spayload"],
            real_v1["strategy_definition_id"],
            real_v1["market_snapshot_id"],
            NOW.isoformat(),
        ),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES ('impostor-s','m1',?,'home',1,'0.5','executed','10','5',
                  '0','10','5','{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO orders(
            idempotency_key, strategy_id, status, remote_order_id,
            created_at, updated_at, payload_json
        ) VALUES ('paper-impostor', 'impostor-s', 'PAPER',
                  'paper-impostor-r', ?, ?, ?)
        """,
        (
            NOW.isoformat(),
            NOW.isoformat(),
            json.dumps(impostor_order, sort_keys=True, separators=(",", ":")),
        ),
    )
    # a LINEAGE-LESS dirty row (pre-R7 history): same market+snapshot
    dirty_order = dict(impostor_order)
    dirty_order.pop("research_lineage_id")
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, strategy_definition_id,
            market_snapshot_id, decision_phase, created_at
        ) VALUES ('dirty-s', ?, 'm1', 'conservative', 0, 'candidate',
                  ?, ?, ?, ?, 'T24', ?)
        """,
        (
            real_v1["research_id"],
            real_v1["valid_until"],
            real_v1["spayload"],
            real_v1["strategy_definition_id"],
            real_v1["market_snapshot_id"],
            NOW.isoformat(),
        ),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES ('dirty-s','m1',?,'home',1,'0.5','executed','10','5',
                  '0','10','5','{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO orders(
            idempotency_key, strategy_id, status, remote_order_id,
            created_at, updated_at, payload_json
        ) VALUES ('paper-dirty', 'dirty-s', 'PAPER',
                  'paper-dirty-r', ?, ?, ?)
        """,
        (
            NOW.isoformat(),
            NOW.isoformat(),
            json.dumps(dirty_order, sort_keys=True, separators=(",", ":")),
        ),
    )
    conn.commit()

    report = head_to_head_report(storage, _LedgerStore(ledgers_path))
    # exactly ONE paired cohort: the TRUE lineage triple; the impostor
    # (different research hash, same snapshot) and the lineage-less
    # dirty row are unpaired diagnostics, never mis-paired metrics
    assert report["pairing"]["key"] == [
        "market_id",
        "market_snapshot_id",
        "research_lineage_id",
    ]
    assert report["pairing"]["paired_cohorts"] == 1
    assert report["v1_paper"]["n"] == 1
    assert report["v2_paper"]["n"] == 1
    assert report["pairing"]["baseline_unpaired"] == 2


# ---------------------------------------------------------------------------
# P1-2: V1_PAPER_BASELINE paper 200/day operational circuit breaker
# ---------------------------------------------------------------------------


def test_p1_2_v1_paper_baseline_circuit_breaker_fails_closed(
    tmp_path, monkeypatch
):
    """The v1.1.1 paper book has the SAME generation-scoped 200/day\n    operational runaway breaker as the v2 book: at the high-water mark\n    the baseline Paper fails closed (durable diagnostic + no order),\n    while the v2 book (independent count) is unaffected."""
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    # seed the V1_PAPER_BASELINE book at the 200/day high-water mark
    # (issue #296: the seed lives on its OWN market — a (market,
    # phase) seed on the finalize market would now be treated as an
    # already-committed duplicate — idempotency skip — instead of
    # walking the breaker this test exercises)
    conn = storage.conn
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES ('seed-market', 'seed-event', 'epl', 'seed', ?, '',
                  1, 0, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO research_runs(
            id, market_id, phase, created_at, assessment_json
        ) VALUES ('seed-r', 'seed-market', 'T24', ?, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, market_snapshot_id,
            decision_phase, created_at
        ) VALUES ('seed-s', 'seed-r', 'seed-market', 'conservative', 0,
                  'candidate', ?, '{}', NULL, 'T24', ?)
        """,
        (NOW.isoformat(), NOW.isoformat()),
    )
    payload = json.dumps(
        {"paper_trading": True, "generation": "v1_1_1_paper_baseline"},
        sort_keys=True,
        separators=(",", ":"),
    )
    for i in range(200):
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, 'seed-s', 'PAPER', ?, ?, ?, ?)
            """,
            (
                f"seed-{i}",
                f"paper-seed-{i}",
                NOW.date().isoformat() + "T00:00:00+00:00",
                NOW.date().isoformat() + "T00:00:00+00:00",
                payload,
            ),
        )
    conn.commit()

    result, ledgers_path = _finalize(tmp_path, storage, prepared, monkeypatch)
    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert any(
        "circuit breaker" in blocker for blocker in decision.blockers
    ), list(decision.blockers)

    # the blocked baseline landed NO new v1 paper order
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchone()[0] == 0
    # a durable operational diagnostic was recorded
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE kind = 'order_circuit_breaker'"
    ).fetchone()[0] >= 1
    # the v2 challenger book (independent generation count) still runs
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchone()[0] == 1


# ===========================================================================
# R9 round 2: v1-pass frozen context + no-live-gateway paper path
# ===========================================================================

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


# ===========================================================================
# R10 recovery-first idempotent retry of committed lineages
# ===========================================================================

SECOND_AT = NOW + timedelta(minutes=11)


def _seed_generation_orders(storage, *, generation: str, count: int) -> None:
    """Seed *count* canonical-looking paper orders in ONE generation's
    book (joined strategy, PAPER status, paper- remote ids, no
    max_loss so no economic budget is consumed)."""
    conn = storage.conn
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES ('seed-market', 'seed-event', 'epl', 'seed', ?, '',
                  1, 0, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO research_runs(
            id, market_id, phase, created_at, assessment_json
        ) VALUES ('seed-r', 'seed-market', 'T24', ?, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, market_snapshot_id,
            decision_phase, created_at
        ) VALUES ('seed-s', 'seed-r', 'seed-market', 'conservative', 0,
                  'candidate', ?, '{}', NULL, 'T24', ?)
        """,
        (NOW.isoformat(), NOW.isoformat()),
    )
    payload = json.dumps(
        {"paper_trading": True, "generation": generation},
        sort_keys=True,
        separators=(",", ":"),
    )
    day_ts = NOW.date().isoformat() + "T00:00:00+00:00"
    for i in range(count):
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, 'seed-s', 'PAPER', ?, ?, ?, ?)
            """,
            (
                f"seed-{generation}-{i}",
                f"paper-seed-{generation}-{i}",
                day_ts,
                day_ts,
                payload,
            ),
        )
    conn.commit()


def _book_counts(storage) -> tuple[int, int]:
    conn = storage.conn
    v1 = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') ="
        " 'v1_1_1_paper_baseline'"
    ).fetchone()[0]
    v2 = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchone()[0]
    return v1, v2


def _book_risk(storage, generation: str) -> Decimal:
    from trader.risk_v2 import daily_originated_risk

    return daily_originated_risk(
        storage, NOW.date(), generation=generation
    )


def _prepare_second_market_run(tmp_path, storage, *, prepare_now=NOW + timedelta(minutes=10)):
    """A DISTINCT decision lineage: a second run on market m2."""
    research = dict(RESEARCH_V2)
    research["market_id"] = "m2"
    return _prepare_run(
        tmp_path, storage, market=_market("m2"), research=research,
        prepare_now=prepare_now,
    )


# ---------------------------------------------------------------------------
# 1) v1: the 200th paper order lands, crash, retry completes at 200
# ---------------------------------------------------------------------------


def test_v1_200th_order_crash_retry_recovers_and_201st_is_blocked(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    _seed_generation_orders(
        storage,
        generation="v1_1_1_paper_baseline",
        count=199,
    )
    prepared = _prepare_run(tmp_path, storage)

    # the 200th write lands, then a hard crash before the plan
    crash = _crash_after_first_v1_paper_order(monkeypatch)
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch)
    assert _book_counts(storage) == (200, 0)
    assert not (
        tmp_path / "runs" / prepared.run_id / "strategy-plan.json"
    ).is_file()

    # retry: recovery-first — the SAME lineage must NOT re-run the
    # 200/day breaker against itself; the run COMPLETES
    crash["armed"] = False
    result, ledgers_path = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    assert result.plan.candidates[0].decision == "recommend"
    assert (result.run_dir / "strategy-plan.json").is_file()
    v1_orders, v2_orders = _book_counts(storage)
    assert v1_orders == 200, "the retry must not add a 201st order"
    assert v2_orders == 1
    # exactly one fill for the recovered v1 order
    v1_fills = storage.conn.execute(
        """
        SELECT COUNT(*) FROM order_fills WHERE order_id IN (
            SELECT id FROM orders WHERE
            json_extract(payload_json, '$.ab_rollout') IS NOT NULL
        )
        """
    ).fetchone()[0]
    assert v1_fills == 1

    # the 201st DISTINCT decision IS breaker-blocked (fail closed)
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, at=SECOND_AT
    )
    decision2 = result2.plan.candidates[0]
    assert decision2.decision == "no_trade"
    assert any(
        "circuit breaker" in blocker for blocker in decision2.blockers
    ), list(decision2.blockers)
    assert _book_counts(storage) == (200, 2)
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE"
        " kind = 'order_circuit_breaker'"
    ).fetchone()[0] >= 1


# ---------------------------------------------------------------------------
# 2) v2: the 200th canonical commitment lands, crash before the
#    Executed projection, retry completes the projection
# ---------------------------------------------------------------------------


def test_v2_200th_commitment_crash_retry_recovers_and_201st_is_blocked(
    tmp_path, monkeypatch
):
    from trader.storage import Storage

    storage = _initialized_storage(tmp_path / "trader.db")
    _seed_generation_orders(
        storage,
        generation="edge_sized_v2",
        count=199,
    )
    prepared = _prepare_run(tmp_path, storage)

    # the 200th canonical v2 commitment lands, then a hard crash
    # BEFORE the Executed projection
    crash = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch)
    assert _book_counts(storage) == (1, 200)
    assert not (
        tmp_path / "runs" / prepared.run_id / "v2-decisions.json"
    ).is_file()

    # retry: recovery-first — the SAME lineage must NOT re-run the
    # breaker/risk gates against itself; the projection backfills
    crash["armed"] = False
    result, ledgers_path = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order", v2[0]
    v1_orders, v2_orders = _book_counts(storage)
    assert v2_orders == 200, "the retry must not add a 201st commitment"
    assert v1_orders == 1

    from trader.ledgers import LedgerStore

    executed = LedgerStore(ledgers_path).executed_records(market_id="m1")
    assert len(executed) == 1, "the crashed projection is backfilled once"

    # the 201st DISTINCT decision IS breaker-blocked (fail closed)
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, at=SECOND_AT
    )
    v2_second = json.loads(
        (result2.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_second[0]["status"] == "pipeline_error"
    assert "circuit breaker" in v2_second[0]["reason"]
    assert _book_counts(storage) == (2, 200)


# ---------------------------------------------------------------------------
# 3) amount cap: existing + same proposed > cap at retry time
# ---------------------------------------------------------------------------


def test_v1_amount_cap_same_lineage_retry_counts_risk_once(
    tmp_path, monkeypatch
):
    # caps sit exactly at the boundary: the FIRST 4.68 commitment is
    # legal, but after it lands, existing(4.68) + same proposed(4.68)
    # exceeds the cap — a gate re-run on retry would block recovery
    capped = _config(
        per_market_cap_usd="6",
        daily_originated_cap_usd="6",
    )
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    crash = _crash_after_first_v1_paper_order(monkeypatch)
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch, config=capped)
    assert _book_counts(storage) == (1, 0)

    # retry the SAME lineage: succeeds, risk counted ONCE
    crash["armed"] = False
    result, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT, config=capped
    )
    assert result.plan.candidates[0].decision == "recommend"
    assert _book_counts(storage) == (1, 1)
    from trader.strategy_versions import ImplementationGeneration

    assert _book_risk(
        storage, ImplementationGeneration.V1_PAPER_BASELINE.value
    ) == Decimal("4.68")

    # a DISTINCT lineage is what the cap actually blocks
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, config=capped,
        at=SECOND_AT,
    )
    decision2 = result2.plan.candidates[0]
    assert decision2.decision == "no_trade"
    assert any(
        "v1 paper risk book blocked" in blocker
        for blocker in decision2.blockers
    ), list(decision2.blockers)
    # the v1 book is unchanged: one order, risk counted ONCE (the
    # distinct lineage never landed)
    assert _book_counts(storage)[0] == 1
    assert _book_risk(
        storage, ImplementationGeneration.V1_PAPER_BASELINE.value
    ) == Decimal("4.68")


def test_v2_amount_cap_same_lineage_retry_counts_risk_once(
    tmp_path, monkeypatch
):
    from trader.storage import Storage

    storage = _initialized_storage(tmp_path / "trader.db")

    # learn the deterministic v2 max_loss with a probe run
    probe = tmp_path / "probe"
    probe_storage = _initialized_storage(probe / "trader.db")
    probe_prepared = _prepare_run(probe, probe_storage)
    probe_result, _ = _finalize(
        probe, probe_storage, probe_prepared, monkeypatch
    )
    v2_probe = json.loads(
        (probe_result.run_dir / "v2-decisions.json").read_text(
            encoding="utf-8"
        )
    )[0]
    max_loss = Decimal(v2_probe["max_loss"])
    assert max_loss > 0
    cap = max_loss * Decimal("1.5")  # M legal, M + M > cap
    capped = _config(daily_originated_cap_usd=str(cap))

    prepared = _prepare_run(tmp_path, storage)
    crash = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch, config=capped)
    assert _book_counts(storage) == (1, 1)

    # retry the SAME lineage: succeeds, v2 risk counted ONCE
    crash["armed"] = False
    result, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT, config=capped
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order", v2[0]
    assert _book_counts(storage) == (1, 1)
    from trader.strategy_versions import ImplementationGeneration

    assert _book_risk(
        storage, ImplementationGeneration.EDGE_SIZED_V2.value
    ) == max_loss

    # a DISTINCT lineage is what the cap actually blocks
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, config=capped,
        at=SECOND_AT,
    )
    v2_second = json.loads(
        (result2.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_second[0]["status"] == "risk_blocked", v2_second[0]
    assert any(
        "daily originated" in reason for reason in v2_second[0]["reasons"]
    ), v2_second[0]["reasons"]
    assert _book_risk(
        storage, ImplementationGeneration.EDGE_SIZED_V2.value
    ) == max_loss
