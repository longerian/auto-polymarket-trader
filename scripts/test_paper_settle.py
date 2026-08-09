#!/usr/bin/env python3
"""Tests for paper_settle.py

Tests cover:
- BUY + covered outcome wins → correct profit
- BUY + covered outcome loses → correct loss
- draw / home / away all three outcomes
- idempotent settlement (re-settle doesn't duplicate)
- missing resolution → fail closed (no settlement)
- market/strategy/order payload → correct PnL
"""
import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

# Add scripts dir to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from paper_settle import (
    determine_bet_hit,
    calculate_pnl,
    find_unsettled_paper_orders,
    settle_paper_order,
)


def make_test_db() -> sqlite3.Connection:
    """Create an in-memory DB with the minimal schema needed for testing."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            idempotency_key TEXT NOT NULL,
            strategy_id TEXT NOT NULL,
            remote_order_id TEXT,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE strategies (
            id TEXT PRIMARY KEY,
            research_id TEXT,
            market_id TEXT,
            mode TEXT,
            is_baseline INTEGER,
            status TEXT,
            valid_until TEXT,
            payload_json TEXT,
            strategy_definition_id INTEGER,
            market_snapshot_id INTEGER,
            decision_phase TEXT,
            payload_schema_version INTEGER,
            definition_lifecycle TEXT,
            parameters_json TEXT,
            code_revision TEXT,
            created_at TEXT
        );
        CREATE TABLE strategy_results (
            strategy_id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            resolved_at TEXT NOT NULL,
            winning_outcome TEXT NOT NULL,
            decision_hit INTEGER NOT NULL,
            decision_return_per_share TEXT NOT NULL,
            execution_status TEXT NOT NULL,
            executed_shares TEXT,
            executed_cost TEXT,
            fee_amount TEXT,
            payout TEXT,
            realized_pnl TEXT,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE market_resolutions (
            market_id TEXT,
            resolved_at TEXT,
            winning_outcome TEXT,
            source TEXT,
            payload_json TEXT
        );
    """)
    return conn


def insert_test_data(conn, covered_outcome="home", winning_outcome="home",
                     price="0.60", size="8", side="BUY",
                     with_resolution=True):
    """Insert a test strategy + order + optional resolution."""
    market_id = "test-market-1"
    strategy_id = "test-strategy-1"

    conn.execute(
        "INSERT INTO strategies (id, market_id, payload_json) VALUES (?, ?, ?)",
        (strategy_id, market_id, json.dumps({
            "covered_outcomes": [covered_outcome],
            "side": side,
            "limit_price": price,
            "instrument_token_id": "fake-token",
        }))
    )
    conn.execute(
        "INSERT INTO orders (id, idempotency_key, strategy_id, remote_order_id, status, created_at, updated_at, payload_json) "
        "VALUES (1, 'test-key', ?, 'paper-test1', 'PAPER', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', ?)",
        (strategy_id, json.dumps({"side": side, "limit_price": price, "size": size}))
    )
    if with_resolution:
        conn.execute(
            "INSERT INTO market_resolutions (market_id, resolved_at, winning_outcome, source) VALUES (?, ?, ?, 'gamma')",
            (market_id, "2026-01-02T00:00:00Z", winning_outcome)
        )
    conn.commit()
    return strategy_id, market_id


# ============================================================
# Test: determine_bet_hit
# ============================================================

def test_bet_hit_home_win():
    assert determine_bet_hit(["home"], "home") == True

def test_bet_hit_home_lose():
    assert determine_bet_hit(["home"], "away") == False

def test_bet_hit_away_win():
    assert determine_bet_hit(["away"], "away") == True

def test_bet_hit_away_lose():
    assert determine_bet_hit(["away"], "home") == False

def test_bet_hit_draw_win():
    assert determine_bet_hit(["draw"], "draw") == True

def test_bet_hit_draw_lose():
    assert determine_bet_hit(["draw"], "home") == False

def test_bet_hit_case_insensitive():
    assert determine_bet_hit(["Home"], "HOME") == True
    assert determine_bet_hit(["home"], "Away") == False

def test_bet_hit_multiple_covered():
    assert determine_bet_hit(["home", "draw"], "draw") == True
    assert determine_bet_hit(["home", "draw"], "away") == False

def test_bet_hit_no_outcome_raises():
    try:
        determine_bet_hit(["home"], "")
        assert False, "Should have raised"
    except ValueError:
        pass


# ============================================================
# Test: calculate_pnl
# ============================================================

def test_pnl_buy_win():
    # Buy 8 shares at $0.60 → cost $4.80, payout $8.00, pnl $3.20
    result = calculate_pnl("BUY", Decimal("0.60"), Decimal("8"), True)
    assert result["cost"] == Decimal("4.80")
    assert result["payout"] == Decimal("8")
    assert result["pnl"] == Decimal("3.20")

def test_pnl_buy_lose():
    # Buy 8 shares at $0.60 → cost $4.80, payout $0, pnl -$4.80
    result = calculate_pnl("BUY", Decimal("0.60"), Decimal("8"), False)
    assert result["cost"] == Decimal("4.80")
    assert result["payout"] == Decimal("0")
    assert result["pnl"] == Decimal("-4.80")

def test_pnl_zero_price():
    result = calculate_pnl("BUY", Decimal("0"), Decimal("0"), True)
    assert result["cost"] == Decimal("0")
    assert result["pnl"] == Decimal("0")


# ============================================================
# Test: find_unsettled_paper_orders
# ============================================================

def test_find_unsettled_with_resolution():
    conn = make_test_db()
    insert_test_data(conn, winning_outcome="away", with_resolution=True)
    orders = find_unsettled_paper_orders(conn)
    assert len(orders) == 1
    assert orders[0]["winning_outcome"] == "away"
    conn.close()

def test_find_unsettled_without_resolution():
    conn = make_test_db()
    insert_test_data(conn, with_resolution=False)
    orders = find_unsettled_paper_orders(conn)
    assert len(orders) == 1
    assert orders[0]["winning_outcome"] is None  # No resolution yet
    conn.close()

def test_find_already_settled():
    conn = make_test_db()
    insert_test_data(conn, with_resolution=True)
    # Simulate already settled
    conn.execute(
        "INSERT INTO strategy_results (strategy_id, market_id, resolved_at, winning_outcome, "
        "decision_hit, decision_return_per_share, execution_status, payload_json) "
        "VALUES ('test-strategy-1', 'test-market-1', '2026-01-03', 'home', 1, '1.0', 'paper_settled', '{}')"
    )
    conn.commit()
    orders = find_unsettled_paper_orders(conn)
    assert len(orders) == 0  # Already settled
    conn.close()


# ============================================================
# Test: settle_paper_order (integration)
# ============================================================

def test_settle_win():
    conn = make_test_db()
    insert_test_data(conn, covered_outcome="home", winning_outcome="home",
                     price="0.60", size="8", with_resolution=True)
    now = datetime.now(timezone.utc)
    result = settle_paper_order(
        conn, "test-strategy-1", "test-market-1", "home", ["home"],
        "BUY", Decimal("0.60"), Decimal("8"), now
    )
    assert result["decision_hit"] == 1
    assert Decimal(result["realized_pnl"]) == Decimal("3.20")
    # Verify it's in the DB
    row = conn.execute("SELECT * FROM strategy_results WHERE strategy_id='test-strategy-1'").fetchone()
    assert row["decision_hit"] == 1
    conn.close()

def test_settle_loss():
    conn = make_test_db()
    insert_test_data(conn, covered_outcome="home", winning_outcome="away",
                     price="0.60", size="8", with_resolution=True)
    now = datetime.now(timezone.utc)
    result = settle_paper_order(
        conn, "test-strategy-1", "test-market-1", "away", ["home"],
        "BUY", Decimal("0.60"), Decimal("8"), now
    )
    assert result["decision_hit"] == 0
    assert Decimal(result["realized_pnl"]) == Decimal("-4.80")
    conn.close()

def test_settle_draw_win():
    conn = make_test_db()
    insert_test_data(conn, covered_outcome="draw", winning_outcome="draw",
                     price="0.30", size="10", with_resolution=True)
    now = datetime.now(timezone.utc)
    result = settle_paper_order(
        conn, "test-strategy-1", "test-market-1", "draw", ["draw"],
        "BUY", Decimal("0.30"), Decimal("10"), now
    )
    assert result["decision_hit"] == 1
    assert Decimal(result["realized_pnl"]) == Decimal("7.00")
    conn.close()

def test_settle_idempotent():
    """Settling twice should update, not duplicate."""
    conn = make_test_db()
    insert_test_data(conn, covered_outcome="home", winning_outcome="home",
                     price="0.60", size="8", with_resolution=True)
    now = datetime.now(timezone.utc)
    # First settlement
    settle_paper_order(
        conn, "test-strategy-1", "test-market-1", "home", ["home"],
        "BUY", Decimal("0.60"), Decimal("8"), now
    )
    # Second settlement (should update, not insert duplicate)
    settle_paper_order(
        conn, "test-strategy-1", "test-market-1", "home", ["home"],
        "BUY", Decimal("0.60"), Decimal("8"), now
    )
    rows = conn.execute("SELECT * FROM strategy_results WHERE strategy_id='test-strategy-1'").fetchall()
    assert len(rows) == 1  # Only one row
    conn.close()


# ============================================================
# Run all tests
# ============================================================

def run_all():
    tests = [
        test_bet_hit_home_win, test_bet_hit_home_lose,
        test_bet_hit_away_win, test_bet_hit_away_lose,
        test_bet_hit_draw_win, test_bet_hit_draw_lose,
        test_bet_hit_case_insensitive,
        test_bet_hit_multiple_covered,
        test_bet_hit_no_outcome_raises,
        test_pnl_buy_win, test_pnl_buy_lose,
        test_pnl_zero_price,
        test_find_unsettled_with_resolution,
        test_find_unsettled_without_resolution,
        test_find_already_settled,
        test_settle_win, test_settle_loss,
        test_settle_draw_win,
        test_settle_idempotent,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  ✅ {test.__name__}")
            passed += 1
        except Exception as e:
            print(f"  ❌ {test.__name__}: {e}")
            failed += 1

    print(f"\n{'='*40}")
    print(f"Results: {passed} passed, {failed} failed, {passed + failed} total")
    return failed == 0


if __name__ == "__main__":
    success = run_all()
    sys.exit(0 if success else 1)
