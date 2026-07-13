import json
from decimal import Decimal

from trader.reporting import (
    CSV_FIELDS,
    compute_drawdown,
    compute_selection_uplift,
    sample_label,
    write_report,
)
from trader.storage import Storage


def test_max_drawdown_uses_equity_peak() -> None:
    curve = [Decimal("100"), Decimal("110"), Decimal("99"), Decimal("120")]
    assert compute_drawdown(curve) == Decimal("0.10")


def test_ai_selection_uplift_compares_same_mode_and_risk() -> None:
    selected = [{"pnl": Decimal("3")}, {"pnl": Decimal("-5")}]
    baseline = [{"pnl": Decimal("1")}, {"pnl": Decimal("-5")}, {"pnl": Decimal("-5")}]

    result = compute_selection_uplift(selected, baseline)

    assert result.selected_pnl == Decimal("-2")
    assert result.baseline_pnl == Decimal("-9")
    assert result.pnl_uplift == Decimal("7")


def test_sample_labels_are_conservative_until_observations_accumulate() -> None:
    assert sample_label(29) == "<30 observation only"
    assert sample_label(30) == "30-100 preliminary"
    assert sample_label(101) == ">100 parameter review allowed"


def test_report_files_and_empty_database(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()

    paths = write_report(storage, tmp_path / "reports", days=30, mode=None, league=None)

    assert paths.csv.read_text(encoding="utf-8").splitlines()[0] == ",".join(CSV_FIELDS)
    assert paths.equity_png.stat().st_size > 0
    assert paths.drawdown_png.stat().st_size > 0
    assert paths.metrics.total_pnl == Decimal("0")


def test_unrealized_pnl_uses_latest_midpoint_not_last_trade(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("2026-07-13T00:00:00Z", "95", "6", "101", "5"),
        )
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "m1",
                "event-1",
                "epl",
                "Home vs Away",
                "2026-07-13T20:00:00Z",
                "90-minute rules",
                1,
                1,
                "{}",
            ),
        )
        conn.execute(
            """
            INSERT INTO market_snapshots(market_id, captured_at, payload_json)
            VALUES (?, ?, ?)
            """,
            (
                "m1",
                "2026-07-13T00:00:00Z",
                json.dumps(
                    {
                        "quotes": [
                            {
                                "token_id": "yes-home",
                                "best_bid": "0.58",
                                "best_ask": "0.62",
                            }
                        ]
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO position_snapshots(captured_at, payload_json)
            VALUES (?, ?)
            """,
            (
                "2026-07-13T00:01:00Z",
                json.dumps(
                    {
                        "positions": [
                            {
                                "token_id": "yes-home",
                                "size": "10",
                                "avg_price": "0.40",
                                "last_trade_price": "0.90",
                            }
                        ]
                    }
                ),
            ),
        )

    paths = write_report(storage, tmp_path / "reports", days=30, mode=None, league=None)
    rows = paths.csv.read_text(encoding="utf-8").splitlines()

    assert rows[1].split(",")[5] == "2.00"
