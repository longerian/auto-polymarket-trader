"""Hermetic tests for the market-favorite baseline (reporting-only).

KPI switch 2026-09-14: 70% single win-rate target replaced by three
gates; the "market favorite" control group is computed here and must
never touch strategy decision paths.
"""

import json
import runpy
import sys
from decimal import Decimal
from pathlib import Path

from trader.reporting_baseline import (
    baseline_rows,
    baseline_stats,
    favorite_from_quotes,
    format_control_line,
    our_pick_from_payload,
)
from trader.storage import Storage

REPO = Path(__file__).resolve().parents[1]


def _quotes(outcome_mid: dict[str, tuple[str, str]]) -> str:
    return json.dumps(
        {
            "quotes": [
                {
                    "outcome": outcome,
                    "token_id": f"tok-{outcome}",
                    "best_bid": str(bid),
                    "best_ask": str(ask),
                }
                for outcome, (bid, ask) in outcome_mid.items()
            ]
        }
    )


def _insert_market(conn, market_id: str, *, snapshot: str | None) -> None:
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            market_id,
            f"event-{market_id}",
            "epl",
            f"Home vs Away {market_id}",
            "2026-09-01T18:00:00Z",
            "90-minute rules",
            1,
            1,
            "{}",
        ),
    )
    if snapshot is not None:
        conn.execute(
            "INSERT INTO market_snapshots(market_id, captured_at, payload_json)"
            " VALUES (?, ?, ?)",
            (market_id, "2026-09-01T17:00:00Z", snapshot),
        )
    conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES (?, ?, 'T2', '2026-09-01T12:00:00Z', '{}')
        """,
        (f"run-{market_id}", market_id),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json
        ) VALUES (?, ?, ?, 'conservative', 0, 'active',
                  '2026-09-02T00:00:00Z', ?)
        """,
        (
            f"strat-{market_id}",
            f"run-{market_id}",
            market_id,
            json.dumps({"covered_outcomes": ["home"]}),
        ),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, 'not_executed', '{}')
        """,
        (
            f"strat-{market_id}",
            market_id,
            "2026-09-01T21:00:00Z",
            "home",
            1,
            "0.10",
        ),
    )


def _seed_fixture(tmp_path) -> Storage:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        # m1: favorite=home (mid 0.61) vs draw 0.20 / away 0.19 →
        # our pick home hits, favorite hits.
        _insert_market(conn, "m1", snapshot=_quotes(
            {"home": ("0.60", "0.62"), "draw": ("0.19", "0.21"), "away": ("0.18", "0.20")}
        ))
        # m2: favorite=draw (mid 0.56) → favorite misses (home won),
        # our pick home hits → excess +1.
        _insert_market(conn, "m2", snapshot=_quotes(
            {"home": ("0.40", "0.42"), "draw": ("0.55", "0.57"), "away": ("0.02", "0.04")}
        ))
        # favorite draw, winner home
        conn.execute(
            "UPDATE strategy_results SET winning_outcome='home' WHERE strategy_id='strat-m2'"
        )
        # m3: no market snapshot at all → coverage gap, favorite None.
        _insert_market(conn, "m3", snapshot=None)
    return storage


def test_favorite_from_quotes_picks_highest_midpoint() -> None:
    payload = json.loads(
        _quotes({"home": ("0.30", "0.32"), "draw": ("0.50", "0.52"), "away": ("0.17", "0.19")})
    )
    assert favorite_from_quotes(payload["quotes"]) == "draw"


def test_favorite_tie_breaks_deterministically() -> None:
    payload = json.loads(
        _quotes({"home": ("0.40", "0.60"), "draw": ("0.50", "0.50")})
    )
    assert favorite_from_quotes(payload["quotes"]) == "draw"


def test_our_pick_from_payload_variants() -> None:
    assert our_pick_from_payload(json.dumps({"covered_outcomes": ["away"]})) == "away"
    assert our_pick_from_payload(json.dumps({"outcome": "draw"})) == "draw"
    assert our_pick_from_payload(None) is None
    assert our_pick_from_payload("not-json") is None


def test_baseline_rows_favorite_determination_and_coverage(tmp_path) -> None:
    storage = _seed_fixture(tmp_path)
    rows = baseline_rows(storage.conn)
    by_market = {r.market_id: r for r in rows}

    assert by_market["m1"].favorite_outcome == "home"
    assert by_market["m1"].favorite_hit is True
    assert by_market["m1"].our_hit is True
    assert by_market["m1"].excess_hit == 0

    # m2: favorite draw missed, our home pick hit → +1 excess
    assert by_market["m2"].favorite_outcome == "draw"
    assert by_market["m2"].favorite_hit is False
    assert by_market["m2"].excess_hit == 1

    # m3: no snapshot → favorite None, excess None, coverage gap
    assert by_market["m3"].favorite_outcome is None
    assert by_market["m3"].excess_hit is None


def test_baseline_stats_aggregates_and_excess(tmp_path) -> None:
    storage = _seed_fixture(tmp_path)
    stats = baseline_stats(storage.conn)
    assert stats.sample_count == 3
    assert stats.covered_count == 2
    assert stats.our_hit_count == 3  # every fixture pick (home) hit
    assert stats.favorite_hit_count == 1  # only m1's favorite hit
    assert stats.coverage == Decimal(2) / Decimal(3)
    assert stats.our_hit_rate == Decimal("100")
    assert stats.favorite_hit_rate == Decimal("50")
    assert stats.excess_pp == Decimal("50")


def test_format_control_line_reports_coverage_honestly(tmp_path) -> None:
    storage = _seed_fixture(tmp_path)
    line = format_control_line(baseline_stats(storage.conn))
    assert "本期命中率 100.0% vs 市场热门基准 50.0% vs 超额 50.0pp" in line
    assert "热门=结算时点市场概率最高 outcome" in line
    assert "覆盖率 2/3" in line


def test_empty_db_stats_degrade_gracefully(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    stats = baseline_stats(storage.conn)
    assert stats.sample_count == 0
    assert stats.our_hit_rate is None
    assert stats.excess_pp is None
    line = format_control_line(stats)
    assert "N/A" in line


def test_perf_chart_script_smoke(tmp_path, monkeypatch) -> None:
    """Chart script smoke: real DB fixture, render + CLI parse work.

    Uses the same seed as the baseline tests; assertions are limited to
    exit code + output file (no pixel-level rendering assertions).
    """
    storage = _seed_fixture(tmp_path)
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES ('2026-09-01T00:00:00Z', '900', '100', '1000', '0')
            """
        )
    script = REPO / "scripts" / "perf_chart.py"
    out = tmp_path / "chart.png"
    monkeypatch.setattr(sys, "argv", [str(script), "--db", str(tmp_path / "trader.db"), "--out", str(out)])
    namespace = runpy.run_path(str(script), run_name="__main_not_auto__")
    main = namespace["main"]
    assert main(["--db", str(tmp_path / "trader.db"), "--out", str(out)]) == 0
    assert out.stat().st_size > 0
    parse = namespace["parse_args"]
    args = parse(["--db", "x.db", "--out", "y.png"])
    assert args.db == "x.db" and args.out == "y.png" and args.league is None
