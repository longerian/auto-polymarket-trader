from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trader.cli import CodexTraderApp, main
from trader.models import FootballMarket, Outcome, OutcomeQuote
from trader.polymarket_live import RemoteOrder

NOW = datetime.now(UTC).replace(microsecond=0)


class FakePublic:
    def __init__(self, market: FootballMarket):
        self.market = market

    def scan(self, leagues, starts_after, starts_before):
        _ = leagues, starts_after, starts_before
        return [self.market]

    def refresh_market(self, market_id):
        assert market_id == self.market.market_id
        return self.market

    def check_geoblock(self):
        return type("Geo", (), {"blocked": False})()


class FakeLive:
    def __init__(self):
        self.post_count = 0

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
        return {"canceled": ["order-1"], "not_canceled": []}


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
