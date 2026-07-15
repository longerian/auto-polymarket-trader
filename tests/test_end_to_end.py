import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trader.cli import CodexTraderApp, main
from trader.models import FootballMarket, Outcome, OutcomeQuote
from trader.polymarket_live import RemoteOrder

NOW = datetime.now(UTC).replace(microsecond=0)


class FakePublic:
    def __init__(self, market: FootballMarket):
        self.market = market
        self.refresh_identity = None

    def scan(self, leagues, starts_after, starts_before):
        _ = leagues, starts_after, starts_before
        return [self.market]

    def refresh_market(self, market_id, *, event_id=None, league=None):
        assert market_id == self.market.market_id
        assert event_id == self.market.event_id
        assert league == self.market.competition
        self.refresh_identity = (market_id, event_id, league)
        return self.market

    def check_geoblock(self):
        return type("Geo", (), {"blocked": False})()


class FakeLive:
    def __init__(self):
        self.post_count = 0
        self.cancel_count = 0

    def post_gtd(self, draft):
        self.post_count += 1
        return RemoteOrder("order-1", "live", {"id": "order-1"})

    def open_orders(self):
        return [{"id": "order-1"}]

    def trades(self):
        return []

    def positions(self):
        return []

    def account_state(self):
        return {
            "cash": Decimal("100"),
            "position_value": Decimal("0"),
            "equity": Decimal("100"),
            "open_risk": Decimal("0"),
            "collateral_allowance": Decimal("100"),
            "balance_matches_configured_order": True,
            "positions": [],
        }

    def cancel_all(self):
        self.cancel_count += 1
        return {"canceled": ["order-1"], "not_canceled": []}


def test_codex_daily_decision_workflow_is_read_only(tmp_path):
    live = FakeLive()
    runs_dir = tmp_path / "runs"
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        runs_dir=runs_dir,
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )

    assert main(["daily-prepare", "--hours", "48"], app=app) == 0
    run_dir = next(runs_dir.iterdir())
    _write_daily_research(run_dir / "research" / "m001.json")

    assert main(["daily-finalize", "--run", run_dir.name], app=app) == 0

    plan = json.loads((run_dir / "strategy-plan.json").read_text(encoding="utf-8"))
    assert plan["preferred_mode"] == "conservative"
    assert plan["candidates"][0]["decision"] == "recommend"
    assert plan["candidates"][0]["recommended_strategy_id"].endswith(
        "-conservative"
    )
    assert live.post_count == 0
    assert live.cancel_count == 0


def test_daily_finalize_sanitizes_missing_live_gateway_into_no_trade(tmp_path):
    runs_dir = tmp_path / "runs"

    def missing_live():
        raise RuntimeError("PRIVATE-SECRET-SHOULD-NOT-APPEAR")

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        runs_dir=runs_dir,
        public=FakePublic(_market()),
        live_builder=missing_live,
    )
    assert main(["daily-prepare", "--hours", "48"], app=app) == 0
    run_dir = next(runs_dir.iterdir())
    _write_daily_research(run_dir / "research" / "m001.json")

    assert main(["daily-finalize", "--run", run_dir.name], app=app) == 0

    content = (run_dir / "strategy-plan.json").read_text(encoding="utf-8")
    assert "live preflight unavailable: RuntimeError" in content
    assert "PRIVATE-SECRET-SHOULD-NOT-APPEAR" not in content
    assert json.loads(content)["candidates"][0]["decision"] == "no_trade"


def test_quote_refreshes_saved_market_in_a_new_app_process(tmp_path):
    db_path = tmp_path / "trader.db"
    first_public = FakePublic(_market())
    first = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        public=first_public,
    )
    first.storage.save_market_snapshot(_market(), NOW)

    second_public = FakePublic(_market())
    second = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        public=second_public,
    )

    assert second.quote(market_id="m1") == "quoted market: m1"
    assert second_public.refresh_identity == ("m1", "event-1", "epl")


def test_daily_flow_from_scan_to_report(tmp_path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        """
        [risk]
        per_match_fraction = "0.01"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "manual"
        strategy_mode = "balanced"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    research_file = tmp_path / "research.json"
    research_file.write_text(
        """
        {
          "market_id": "m1",
          "researched_at": "2026-07-13T12:00:00Z",
          "ranking": ["home", "draw", "away"],
          "confidence": "high",
          "market_consistency": "aligned",
          "evidence": [
            {
              "claim": "Home side has the stronger current profile.",
              "source_url": "https://example.com/preview",
              "source_name": "Example Preview",
              "published_at": "2026-07-13T08:00:00Z",
              "supports": "home",
              "reliability_note": "Fixture source for end-to-end dry run."
            }
          ],
          "veto_reasons": [],
          "contrary_case": "Away transitions remain the main threat.",
          "summary": "Home or draw is preferred."
        }
        """,
        encoding="utf-8",
    )
    live = FakeLive()
    app = CodexTraderApp(
        config_path=config_path,
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )

    assert main(["scan", "--hours", "24"], app=app) == 0
    assert main(["calculate", "--research", str(research_file)], app=app) == 0
    strategy_id = app.storage.latest_ready_strategy_id("balanced")
    _seed_account_state(app)
    assert main(["execute", "--strategy", strategy_id, "--approve"], app=app) == 0
    assert main(["sync"], app=app) == 0
    assert main(["report", "--days", "30"], app=app) == 0
    assert (tmp_path / "reports" / "performance.csv").exists()
    assert live.post_count == 1


def _seed_account_state(app: CodexTraderApp) -> None:
    app.storage.allowance = Decimal("100")
    with app.storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (NOW.isoformat().replace("+00:00", "Z"), "100", "0", "100", "0"),
        )


def _market() -> FootballMarket:
    return FootballMarket(
        market_id="m1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(days=1),
        rules="Regulation time including stoppage. Extra time does not count.",
        rules_verified=True,
        quotes=(
            OutcomeQuote(
                outcome=Outcome.HOME,
                token_id="yes-home",
                no_token_id="no-home",
                best_bid=Decimal("0.50"),
                best_ask=Decimal("0.52"),
                no_bid=Decimal("0.47"),
                no_ask=Decimal("0.49"),
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            ),
            OutcomeQuote(
                outcome=Outcome.DRAW,
                token_id="yes-draw",
                no_token_id="no-draw",
                best_bid=Decimal("0.28"),
                best_ask=Decimal("0.30"),
                no_bid=Decimal("0.69"),
                no_ask=Decimal("0.71"),
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            ),
            OutcomeQuote(
                outcome=Outcome.AWAY,
                token_id="yes-away",
                no_token_id="no-away",
                best_bid=Decimal("0.19"),
                best_ask=Decimal("0.21"),
                no_bid=Decimal("0.78"),
                no_ask=Decimal("0.80"),
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            ),
        ),
    )


def _daily_config(tmp_path):
    path = tmp_path / "daily-config.toml"
    path.write_text(
        """
        [risk]
        per_match_fraction = "0.01"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "manual"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    return path


def _write_daily_research(path):
    path.write_text(
        json.dumps(
            {
                "market_id": "m1",
                "researched_at": NOW.isoformat().replace("+00:00", "Z"),
                "ranking": ["home", "draw", "away"],
                "confidence": "high",
                "market_consistency": "aligned",
                "evidence": [
                    {
                        "claim": "Home has the stronger current profile.",
                        "source_url": "https://example.com/team-news",
                        "source_name": "Example Team News",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Independent integration fixture.",
                    }
                ],
                "veto_reasons": [],
                "contrary_case": "Away transitions remain the main threat.",
                "summary": "Home or draw is preferred.",
            }
        ),
        encoding="utf-8",
    )
