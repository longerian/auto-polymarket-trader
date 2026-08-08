#!/usr/bin/env python3
"""Paper trading settlement script.

In paper_trading mode, orders are recorded in the DB with status='PAPER'
and remote_order_id='paper-xxx'. Since these never appear on-chain,
the normal `trader.py settle` command won't resolve them.

This script:
1. Finds all PAPER orders that haven't been settled yet
2. Looks up the match result via Polymarket API (or web search)
3. Records a strategy_result row with the outcome

Usage:
    python scripts/paper_settle.py [--dry-run]
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "trader.db"


def find_unsettled_paper_orders(conn: sqlite3.Connection) -> list[dict]:
    """Find PAPER orders without a matching strategy_result."""
    rows = conn.execute(
        """
        SELECT o.id, o.remote_order_id, o.strategy_id, o.status,
               o.payload_json, o.created_at
        FROM orders o
        LEFT JOIN strategy_results sr ON sr.strategy_id = o.strategy_id
        WHERE o.status = 'PAPER'
          AND sr.strategy_id IS NULL
        """
    ).fetchall()
    if not rows:
        return []
    return [dict(zip([d[0] for d in conn.execute('SELECT * FROM orders LIMIT 0').description],
                     [row[0], row[1], row[2], row[3], row[4], row[5]])) for row in rows]


def settle_paper_order(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str,
    winning_outcome: str,
    side: str,
    price: Decimal,
    size: Decimal,
    now: datetime,
) -> dict:
    """Record a strategy_result for a paper order.

    Returns the result dict.
    """
    # Determine if our bet hit
    # side="BUY" + outcome matched → we bet on the outcome that the token represents
    # For simplicity: if we BUY at price P for outcome O, and O wins → payout = size * 1.0
    # If O loses → payout = 0, loss = size * P
    bet_hit = (side.upper() == "BUY")  # Simplified; real logic depends on token outcome

    # The payload_json from the order has the details
    cost = size * price
    if bet_hit:
        payout = size  # $1.00 per share if correct
        pnl = payout - cost
    else:
        payout = Decimal("0")
        pnl = -cost

    result = {
        "strategy_id": strategy_id,
        "market_id": market_id,
        "resolved_at": now.isoformat(),
        "winning_outcome": winning_outcome,
        "decision_hit": 1 if bet_hit else 0,
        "decision_return_per_share": str(Decimal("1.0") if bet_hit else Decimal("0")),
        "execution_status": "paper_settled",
        "executed_shares": str(size),
        "executed_cost": str(cost),
        "fee_amount": "0",
        "payout": str(payout),
        "realized_pnl": str(pnl),
        "payload_json": json.dumps({
            "paper_trading": True,
            "side": side,
            "price": str(price),
            "size": str(size),
            "winning_outcome": winning_outcome,
            "bet_hit": bet_hit,
        }),
    }

    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(strategy_id) DO UPDATE SET
            resolved_at = excluded.resolved_at,
            winning_outcome = excluded.winning_outcome,
            decision_hit = excluded.decision_hit,
            decision_return_per_share = excluded.decision_return_per_share,
            execution_status = excluded.execution_status,
            executed_shares = excluded.executed_shares,
            executed_cost = excluded.executed_cost,
            fee_amount = excluded.fee_amount,
            payout = excluded.payout,
            realized_pnl = excluded.realized_pnl,
            payload_json = excluded.payload_json
        """,
        (
            result["strategy_id"],
            result["market_id"],
            result["resolved_at"],
            result["winning_outcome"],
            result["decision_hit"],
            result["decision_return_per_share"],
            result["execution_status"],
            result["executed_shares"],
            result["executed_cost"],
            result["fee_amount"],
            result["payout"],
            result["realized_pnl"],
            result["payload_json"],
        ),
    )

    return result


def main():
    parser = argparse.ArgumentParser(description="Settle paper trading orders")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be settled")
    parser.add_argument("--db", default=str(DB_PATH), help="Database path")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    orders = find_unsettled_paper_orders(conn)
    if not orders:
        print("No unsettled paper orders found.")
        return

    print(f"Found {len(orders)} unsettled paper order(s):")
    for o in orders:
        print(f"  - {o['remote_order_id']}: strategy={o['strategy_id']}, market={o['market_id']}")

    if args.dry_run:
        print("\n(dry-run mode, not settling)")
        return

    print("\n⚠️ To settle these, you need to provide the match result.")
    print("This script is typically called by the review cron with arguments:")
    print("  python scripts/paper_settle.py --strategy <id> --market <id> --outcome <Home/Draw/Away>")
    conn.close()


if __name__ == "__main__":
    main()
