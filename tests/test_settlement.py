import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trader.models import (
    Confidence,
    FootballMarket,
    MarketConsistency,
    MarketResolution,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyMode,
)
from trader.settlement import SettlementService
from trader.storage import Storage

NOW = datetime(2026, 8, 2, 18, tzinfo=UTC)


class ResolutionPublic:
    def __init__(self, resolution):
        self.resolution = resolution
        self.calls = []

    def resolve_market(self, market_id, *, event_id, league):
        self.calls.append((market_id, event_id, league))
        return self.resolution


def _seed_market_and_strategies(db: Storage) -> None:
    market = FootballMarket(
        market_id="market-1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW - timedelta(hours=3),
        rules=(
            "90-minute regulation time including stoppage time; "
            "extra time and penalties do not count."
        ),
        rules_verified=True,
        quotes=(
            OutcomeQuote(outcome=Outcome.HOME, token_id="home"),
            OutcomeQuote(outcome=Outcome.DRAW, token_id="draw"),
            OutcomeQuote(outcome=Outcome.AWAY, token_id="away"),
        ),
    )
    db.save_market_snapshot(market, NOW - timedelta(days=1))
    assessment = ResearchAssessment(
        market_id="market-1",
        researched_at=NOW - timedelta(days=1),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        contrary_case="Away can win.",
        summary="Test assessment.",
    )
    db.save_research("research-1", "T24", assessment, NOW - timedelta(days=1))
    candidates = {
        "executed-hit": StrategyCandidate(
            market_id="market-1",
            mode=StrategyMode.CONSERVATIVE,
            covered_outcomes=(Outcome.HOME, Outcome.AWAY),
            excluded_outcome=Outcome.DRAW,
            instrument_token_id="no-draw",
            side="BUY",
            limit_price=Decimal("0.70"),
            estimated_max_loss=Decimal("1.40"),
            rationale="test",
        ),
        "executed-miss": StrategyCandidate(
            market_id="market-1",
            mode=StrategyMode.AGGRESSIVE,
            covered_outcomes=(Outcome.HOME,),
            instrument_token_id="home",
            side="BUY",
            limit_price=Decimal("0.40"),
            estimated_max_loss=Decimal("2"),
            rationale="test",
        ),
        "fee-incomplete": StrategyCandidate(
            market_id="market-1",
            mode=StrategyMode.CONSERVATIVE,
            covered_outcomes=(Outcome.HOME, Outcome.DRAW),
            excluded_outcome=Outcome.AWAY,
            instrument_token_id="no-away",
            side="BUY",
            limit_price=Decimal("0.80"),
            estimated_max_loss=Decimal("0.80"),
            rationale="test",
        ),
        "not-executed": StrategyCandidate(
            market_id="market-1",
            mode=StrategyMode.AGGRESSIVE,
            covered_outcomes=(Outcome.AWAY,),
            instrument_token_id="away",
            side="BUY",
            limit_price=Decimal("0.20"),
            estimated_max_loss=Decimal("0.20"),
            rationale="test",
        ),
    }
    for strategy_id, candidate in candidates.items():
        db.save_strategy(strategy_id, "research-1", candidate, NOW - timedelta(hours=1))


def _add_fill(
    db: Storage,
    strategy_id: str,
    *,
    price: str,
    size: str,
    fee: str | None,
    side: str = "BUY",
    index: int = 0,
) -> None:
    order_id = db.reserve_submission(
        f"key-{strategy_id}-{index}",
        strategy_id,
        (NOW - timedelta(hours=4)).isoformat(),
    )
    db.update_order(
        order_id,
        status="matched",
        remote_order_id=f"remote-{strategy_id}-{index}",
        payload_json="{}",
        updated_at=NOW - timedelta(hours=2),
    )
    db.upsert_order_fill(
        order_id,
        {
            "remote_trade_id": f"trade-{strategy_id}-{index}",
            "status": "confirmed",
            "matched_at": (NOW - timedelta(hours=2)).isoformat(),
            "token_id": strategy_id,
            "side": side,
            "price": Decimal(price),
            "size": Decimal(size),
            "liquidity_role": "maker" if fee == "0" else "taker",
            "fee_rate": Decimal("30"),
            "fee_amount": None if fee is None else Decimal(fee),
            "raw": {"id": f"trade-{strategy_id}-{index}"},
        },
        NOW - timedelta(hours=2),
    )


def test_settlement_writes_strategy_level_cash_and_non_cash_results_idempotently(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market_and_strategies(db)
    _add_fill(db, "executed-hit", price="0.70", size="2", fee="0")
    _add_fill(db, "executed-miss", price="0.40", size="5", fee="0")
    _add_fill(db, "fee-incomplete", price="0.80", size="1", fee=None)
    resolution = MarketResolution(
        market_id="market-1",
        resolved_at=NOW,
        winning_outcome=Outcome.AWAY,
        source_payload={"id": "event-1", "closed": True},
    )
    public = ResolutionPublic(resolution)
    service = SettlementService(db, public)

    first = service.settle(NOW)
    second = service.settle(NOW + timedelta(minutes=1))

    rows = {
        row["strategy_id"]: row
        for row in db.conn.execute("SELECT * FROM strategy_results").fetchall()
    }
    assert first.markets_checked == 1
    assert first.markets_resolved == 1
    assert first.strategy_results == 4
    assert second.markets_checked == 0
    assert len(rows) == 4
    assert rows["executed-hit"]["decision_hit"] == 1
    assert rows["executed-hit"]["decision_return_per_share"] == "0.30"
    assert rows["executed-hit"]["execution_status"] == "executed"
    assert rows["executed-hit"]["realized_pnl"] == "0.60"
    assert rows["executed-miss"]["decision_return_per_share"] == "-0.40"
    assert rows["executed-miss"]["realized_pnl"] == "-2.00"
    assert rows["fee-incomplete"]["execution_status"] == "fee_incomplete"
    assert rows["fee-incomplete"]["realized_pnl"] is None
    assert rows["not-executed"]["execution_status"] == "not_executed"
    assert rows["not-executed"]["realized_pnl"] is None
    assert json.loads(rows["not-executed"]["payload_json"])["not_cash_pnl"] is True


def test_settlement_keeps_market_unresolved_when_public_source_is_not_final(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market_and_strategies(db)

    summary = SettlementService(db, ResolutionPublic(None)).settle(NOW)

    assert summary.markets_checked == 1
    assert summary.markets_resolved == 0
    assert summary.strategy_results == 0
    assert db.scalar("SELECT COUNT(*) FROM market_resolutions") == 0
    assert db.scalar("SELECT COUNT(*) FROM strategy_results") == 0


def test_settlement_skips_unsupported_payload_schema_and_audits_blocker(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market_and_strategies(db)
    db.conn.execute(
        """
        UPDATE strategies SET payload_schema_version = 99
        WHERE id = 'not-executed'
        """
    )
    db.conn.commit()
    resolution = MarketResolution(
        market_id="market-1",
        resolved_at=NOW,
        winning_outcome=Outcome.AWAY,
        source_payload={"id": "event-1", "closed": True},
    )

    summary = SettlementService(db, ResolutionPublic(resolution)).settle(NOW)

    # Issue #82 canonical settlement write-set: only the last lineage of
    # each (phase, definition, mode) group settles (plus fill-attribution
    # exceptions — none here). All four fixture strategies share one
    # research run (T24) and one LEGACY definition, so the groups split
    # only by mode and the deterministic id tie-break picks
    # "fee-incomplete" (conservative) and "not-executed" (aggressive).
    # The schema-99 strategy is exactly the aggressive canonical pick: it
    # is audited as blocked, so that lineage yields no row;
    # "executed-hit"/"executed-miss" are superseded siblings without
    # fills and are no longer materialized.
    assert summary.strategy_results == 1
    assert db.scalar("SELECT COUNT(*) FROM strategy_results") == 1
    assert db.scalar(
        "SELECT COUNT(*) FROM strategy_results WHERE strategy_id = 'fee-incomplete'"
    ) == 1
    assert db.scalar(
        "SELECT COUNT(*) FROM strategy_results WHERE strategy_id = 'not-executed'"
    ) == 0
    audit = db.conn.execute(
        """
        SELECT kind, payload_json FROM audit_events
        ORDER BY id DESC LIMIT 1
        """
    ).fetchone()
    assert audit["kind"] == "strategy_payload_blocked"
    payload = json.loads(audit["payload_json"])
    assert payload["strategy_id"] == "not-executed"
    assert payload["payload_schema_version"] == 99
    assert "unsupported strategy payload schema" in payload["error"]


def test_settlement_realizes_pnl_when_position_fully_sold_before_resolution(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market_and_strategies(db)
    # buy 5 @ 0.70 (fee 0.05), then sell 5 @ 0.90 (fee 0.05) before resolution
    _add_fill(db, "executed-hit", price="0.70", size="5", fee="0.05", index=0)
    _add_fill(
        db, "executed-hit", price="0.90", size="5", fee="0.05", side="SELL", index=1
    )
    resolution = MarketResolution(
        market_id="market-1",
        resolved_at=NOW,
        winning_outcome=Outcome.AWAY,
        source_payload={"id": "event-1", "closed": True},
    )

    SettlementService(db, ResolutionPublic(resolution)).settle(NOW)

    row = db.conn.execute(
        "SELECT * FROM strategy_results WHERE strategy_id = ?",
        ("executed-hit",),
    ).fetchone()
    # sell_proceeds 4.50 + settlement 0 (none left) - buy_cost 3.50 - fees 0.10
    assert row["execution_status"] == "executed"
    assert row["executed_shares"] == "0"
    assert row["executed_cost"] == "3.50"
    assert row["fee_amount"] == "0.10"
    assert row["payout"] == "0"
    assert row["realized_pnl"] == "0.90"
    payload = json.loads(row["payload_json"])
    assert payload["sell_proceeds"] == "4.50"
    assert payload["buy_shares"] == "5"
    assert payload["sell_shares"] == "5"


def test_settlement_blends_partial_sale_with_remaining_settlement_payout(
    tmp_path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market_and_strategies(db)
    # executed-hit covers (HOME, AWAY); buy 5 @ 0.70, sell 2 @ 0.90, AWAY wins
    _add_fill(db, "executed-hit", price="0.70", size="5", fee="0", index=0)
    _add_fill(
        db, "executed-hit", price="0.90", size="2", fee="0", side="SELL", index=1
    )
    resolution = MarketResolution(
        market_id="market-1",
        resolved_at=NOW,
        winning_outcome=Outcome.AWAY,
        source_payload={"id": "event-1", "closed": True},
    )

    SettlementService(db, ResolutionPublic(resolution)).settle(NOW)

    row = db.conn.execute(
        "SELECT realized_pnl, executed_shares, payout FROM strategy_results "
        "WHERE strategy_id = ?",
        ("executed-hit",),
    ).fetchone()
    # sell_proceeds 1.80 + settlement 3.00 (3 remaining hit) - buy_cost 3.50 - 0
    assert row["realized_pnl"] == "1.30"
    assert row["executed_shares"] == "3"
    assert row["payout"] == "3"


def test_settlement_blocks_sell_without_matching_buy(tmp_path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market_and_strategies(db)
    _add_fill(
        db, "executed-hit", price="0.70", size="2", fee="0", side="SELL"
    )
    resolution = MarketResolution(
        market_id="market-1",
        resolved_at=NOW,
        winning_outcome=Outcome.AWAY,
        source_payload={"id": "event-1", "closed": True},
    )

    SettlementService(db, ResolutionPublic(resolution)).settle(NOW)

    row = db.conn.execute(
        "SELECT execution_status, realized_pnl, payload_json "
        "FROM strategy_results WHERE strategy_id = ?",
        ("executed-hit",),
    ).fetchone()
    assert row["execution_status"] == "fee_incomplete"
    assert row["realized_pnl"] is None
    assert json.loads(row["payload_json"])["actual_result_blocker"] == (
        "sell exceeds buy"
    )


def test_issue600_v1s_prediction_only_markets_settle(tmp_path, monkeypatch):
    """Issue #600: v1s prediction-only markets must enter the settle scan.

    The strategies JOIN in unresolved_markets never selects them (the
    shadow arm writes no strategies rows); without the v1s supplement
    their resolutions are NEVER auto-settled (ds cohort sat at 3/20)."""
    import json as _json
    from datetime import datetime, timedelta, timezone
    from trader.models import FootballMarket, Outcome, OutcomeQuote
    from trader.settlement import SettlementService

    db = tmp_path / "trader.db"
    st = Storage.open(db)
    st.initialize()
    market = FootballMarket(
        market_id="m1",
        event_id="e1",
        question="Home vs Away",
        competition="lal",
        home_team="Home",
        away_team="Away",
        kickoff_at=datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc),
        rules="90 minute regulation.",
        rules_verified=True,
        quotes=(
            OutcomeQuote(outcome=Outcome.HOME, token_id="home"),
            OutcomeQuote(outcome=Outcome.DRAW, token_id="draw"),
            OutcomeQuote(outcome=Outcome.AWAY, token_id="away"),
        ),
    )
    st.save_market_snapshot(market, datetime(2026, 11, 1, 0, 0, tzinfo=UTC))
    runs = tmp_path / "runs" / "r1"
    runs.mkdir(parents=True)
    (runs / "v1s-samples.jsonl").write_text(
        _json.dumps({"market_id": "m1", "status": "completed_valid",
                     "effective_model": "deepseek/deepseek-v4-pro"}) + "\n"
    )
    monkeypatch.setattr(st, "runs_root", tmp_path / "runs", raising=False)
    # no strategies row: classic scan misses it, supplement finds it
    classic = st.unresolved_markets()
    assert all(m["market_id"] != "m1" for m in classic)
    v1s = st.unresolved_v1s_markets()
    assert [m["market_id"] for m in v1s] == ["m1"]
    resolved = {}

    class _StubPublic:
        def resolve_market(self, mid, *, event_id=None, league=None):
            from trader.models import MarketResolution, Outcome
            resolved["called"] = mid
            return MarketResolution(
                market_id=mid,
                winning_outcome=Outcome.HOME,
                resolved_at=datetime(2026, 11, 2, 0, 0, tzinfo=UTC),
                source_payload={"stub": True},
            )

    SettlementService(st, _StubPublic()).settle(
        datetime.now(timezone.utc)
    )
    assert resolved.get("called") == "m1"
