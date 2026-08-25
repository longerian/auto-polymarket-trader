#!/usr/bin/env python3
"""Paper trading settlement script.

In paper_trading mode, orders are recorded in the DB with status='PAPER'
and remote_order_id='paper-xxx'. Since these never appear on-chain,
the normal `trader.py settle` command won't resolve them.

This script:
1. Finds all PAPER orders (and their parent strategies) without a matching strategy_result
2. Looks up the match result from market_resolutions (or Polymarket API)
3. Compares the strategy's covered_outcome vs the actual winning_outcome
4. Records a strategy_result row with the correct win/loss

Usage:
    python scripts/paper_settle.py [--dry-run] [--db PATH]
    python scripts/paper_settle.py --strategy <id> --market <id> --outcome <Home/Draw/Away>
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
    """Find PAPER orders eligible for paper settlement (issue #92).

    Eligible when either:
    - no strategy_result exists, OR
    - existing strategy_result.execution_status == 'not_executed'
      (historical repair: the sync false-positive path previously stranded
      these rows; restoring order status to PAPER alone would never select
      them because the result row already exists).

    Non-paper `not_executed` results are never selected (order status must
    be 'PAPER').
    """
    rows = conn.execute(
        """
        SELECT
            o.id            AS order_id,
            o.remote_order_id,
            o.strategy_id,
            o.status,
            o.payload_json  AS order_payload,
            o.created_at,
            s.market_id,
            s.payload_json  AS strategy_payload,
            sr.execution_status AS existing_execution_status,
            mr.winning_outcome,
            mr.resolved_at,
            mr.source       AS resolution_source
        FROM orders o
        JOIN strategies s ON s.id = o.strategy_id
        LEFT JOIN strategy_results sr ON sr.strategy_id = o.strategy_id
        LEFT JOIN market_resolutions mr ON mr.market_id = s.market_id
        WHERE o.status = 'PAPER'
          AND (
                sr.strategy_id IS NULL
                OR sr.execution_status = 'not_executed'
              )
        """
    ).fetchall()

    if not rows:
        return []

    results = []
    for row in rows:
        order_payload = json.loads(row["order_payload"]) if row["order_payload"] else {}
        strategy_payload = json.loads(row["strategy_payload"]) if row["strategy_payload"] else {}

        # Extract fields from strategy payload
        covered_outcomes = strategy_payload.get("covered_outcomes", [])
        side = order_payload.get("side", strategy_payload.get("side", "BUY"))
        price = Decimal(str(order_payload.get("limit_price", strategy_payload.get("limit_price", "0"))))
        size = Decimal(str(order_payload.get("size", strategy_payload.get("size", "0"))))

        results.append({
            "order_id": row["order_id"],
            "remote_order_id": row["remote_order_id"],
            "strategy_id": row["strategy_id"],
            "market_id": row["market_id"],
            "covered_outcomes": covered_outcomes,
            "side": side,
            "price": price,
            "size": size,
            "winning_outcome": row["winning_outcome"],
            "resolved_at": row["resolved_at"],
            "resolution_source": row["resolution_source"],
            "created_at": row["created_at"],
        })

    return results


def determine_bet_hit(covered_outcomes: list[str], winning_outcome: str) -> bool:
    """Determine if our bet hit by comparing covered outcomes to the winning outcome.

    For 1X2 markets:
    - If we covered "home" and winning_outcome is "home" → hit
    - If we covered "away" and winning_outcome is "away" → hit
    - If we covered "draw" and winning_outcome is "draw" → hit
    - If winning_outcome doesn't match any covered outcome → miss

    For negRisk multi-outcome events, each sub-market resolves Yes/No.
    The winning_outcome from market_resolutions tells us which outcome won the event.
    """
    if not winning_outcome:
        raise ValueError("winning_outcome is required to determine bet_hit")

    winning = winning_outcome.lower().strip()
    for covered in covered_outcomes:
        if covered.lower().strip() == winning:
            return True
    return False


def calculate_pnl(side: str, price: Decimal, size: Decimal, bet_hit: bool) -> dict:
    """Calculate PnL for a paper order.

    For BUY at price P for outcome O, size S shares:
    - If O wins:  payout = S * 1.0, pnl = payout - cost = S - S*P
    - If O loses: payout = 0, pnl = -cost = -S*P

    Note: cost = size * price (the premium paid for the shares)
    """
    cost = size * price

    if bet_hit:
        payout = size  # $1.00 per share
        pnl = payout - cost
        return_per_share = Decimal("1.0")
    else:
        payout = Decimal("0")
        pnl = -cost
        return_per_share = Decimal("0")

    return {
        "cost": cost,
        "payout": payout,
        "pnl": pnl,
        "return_per_share": return_per_share,
    }


def settle_paper_order(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str,
    winning_outcome: str,
    covered_outcomes: list[str],
    side: str,
    price: Decimal,
    size: Decimal,
    now: datetime,
    resolution_source: str = "gamma",
) -> dict:
    """Record a strategy_result for a paper order.

    Idempotent: when a row already exists for the strategy, the upsert
    below keeps the FIRST durable resolved_at (same-input retries are
    byte-identical; see the comment on the ON CONFLICT clause).

    Returns the result dict.
    """
    bet_hit = determine_bet_hit(covered_outcomes, winning_outcome)
    pnl_calc = calculate_pnl(side, price, size, bet_hit)

    result = {
        "strategy_id": strategy_id,
        "market_id": market_id,
        "resolved_at": now.isoformat(),
        "winning_outcome": winning_outcome,
        "decision_hit": 1 if bet_hit else 0,
        "decision_return_per_share": str(pnl_calc["return_per_share"]),
        "execution_status": "paper_settled",
        "executed_shares": str(size),
        "executed_cost": str(pnl_calc["cost"]),
        "fee_amount": "0",
        "payout": str(pnl_calc["payout"]),
        "realized_pnl": str(pnl_calc["pnl"]),
        "payload_json": json.dumps({
            "paper_trading": True,
            "side": side,
            "price": str(price),
            "size": str(size),
            "covered_outcomes": covered_outcomes,
            "winning_outcome": winning_outcome,
            "bet_hit": bet_hit,
            "resolution_source": resolution_source,
        }, ensure_ascii=False),
    }

    # Idempotency contract (issue #52 / PR #69 review 4970493821 P1-2):
    # on conflict the FIRST durable resolved_at is kept (self-reference to
    # strategy_results, NOT excluded), so a same-input manual --strategy
    # retry is byte-identical. reporting (trader/reporting.py) filters/
    # orders strategy_results by resolved_at and derives first_observed_at /
    # last_observed_at from it — a timestamp refresh would silently move
    # samples across report windows. Result fields still refresh from
    # excluded, so a corrected-outcome retry can fix the row's outcome while
    # the original settlement timestamp stays put.
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(strategy_id) DO UPDATE SET
            resolved_at = strategy_results.resolved_at,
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
    parser.add_argument("--strategy", help="Settle a specific strategy ID")
    parser.add_argument("--market", help="Market ID (used with --strategy)")
    parser.add_argument("--outcome", help="Winning outcome: home/draw/away (used with --strategy)")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    now = datetime.now(timezone.utc)

    # Manual single-order settlement
    if args.strategy:
        if not args.market or not args.outcome:
            print("❌ --strategy requires --market and --outcome")
            sys.exit(1)

        # Fetch strategy to get covered_outcomes, side, price, size
        row = conn.execute(
            "SELECT id, market_id, payload_json FROM strategies WHERE id = ?",
            (args.strategy,)
        ).fetchone()
        if not row:
            print(f"❌ Strategy not found: {args.strategy}")
            sys.exit(1)

        payload = json.loads(row["payload_json"]) if row["payload_json"] else {}
        covered = payload.get("covered_outcomes", [])

        # Also check order payload for price/size
        order_row = conn.execute(
            "SELECT payload_json FROM orders WHERE strategy_id = ? AND status = 'PAPER'",
            (args.strategy,)
        ).fetchone()
        order_payload = json.loads(order_row["payload_json"]) if order_row and order_row["payload_json"] else {}

        side = order_payload.get("side", payload.get("side", "BUY"))
        price = Decimal(str(order_payload.get("limit_price", payload.get("limit_price", "0"))))
        size = Decimal(str(order_payload.get("size", payload.get("size", "0"))))

        outcome = args.outcome.lower().strip()

        if args.dry_run:
            bet_hit = determine_bet_hit(covered, outcome)
            pnl_calc = calculate_pnl(side, price, size, bet_hit)
            print(f"[DRY RUN] Strategy: {args.strategy}")
            print(f"  Market: {args.market}")
            print(f"  Covered: {covered} | Winner: {outcome} → {'✅ HIT' if bet_hit else '❌ MISS'}")
            print(f"  Side={side}, Price={price}, Size={size}")
            print(f"  Cost={pnl_calc['cost']}, Payout={pnl_calc['payout']}, PnL={pnl_calc['pnl']}")
            return

        result = settle_paper_order(
            conn, args.strategy, args.market, outcome, covered,
            side, price, size, now,
        )
        conn.commit()
        bet_hit = result["decision_hit"] == 1
        print(f"✅ Settled: {args.strategy}")
        print(f"  Covered: {covered} | Winner: {outcome} → {'✅ HIT' if bet_hit else '❌ MISS'}")
        print(f"  PnL: {result['realized_pnl']}")
        conn.close()
        return

    # Auto-settle all unsettled paper orders with known resolutions
    orders = find_unsettled_paper_orders(conn)
    if not orders:
        print("✅ No unsettled paper orders found.")
        conn.close()
        return

    ready = [o for o in orders if o["winning_outcome"]]
    pending = [o for o in orders if not o["winning_outcome"]]

    print(f"Found {len(orders)} unsettled paper order(s):")
    print(f"  - {len(ready)} with known resolution (ready to settle)")
    print(f"  - {len(pending)} without resolution (skipped)")

    for o in ready:
        bet_hit = determine_bet_hit(o["covered_outcomes"], o["winning_outcome"])
        pnl_calc = calculate_pnl(o["side"], o["price"], o["size"], bet_hit)
        status = "✅ HIT" if bet_hit else "❌ MISS"
        print(f"  {o['remote_order_id']}: strategy={o['strategy_id']}")
        print(f"    Covered: {o['covered_outcomes']} | Winner: {o['winning_outcome']} → {status}")
        print(f"    Side={o['side']}, Price={o['price']}, Size={o['size']}, PnL={pnl_calc['pnl']}")

    if pending:
        print(f"\n⚠️ {len(pending)} order(s) waiting for market resolution:")
        for o in pending:
            print(f"  - {o['remote_order_id']}: market={o['market_id']} (no resolution yet)")

    if args.dry_run:
        print("\n(dry-run mode, not settling)")
        conn.close()
        return

    if not ready:
        print("\nNo orders ready to settle. Waiting for market resolutions.")
        conn.close()
        return

    print(f"\nSettling {len(ready)} order(s)...")
    settled_count = 0
    for o in ready:
        try:
            settle_paper_order(
                conn,
                strategy_id=o["strategy_id"],
                market_id=o["market_id"],
                winning_outcome=o["winning_outcome"],
                covered_outcomes=o["covered_outcomes"],
                side=o["side"],
                price=o["price"],
                size=o["size"],
                now=now,
                resolution_source=o["resolution_source"] or "gamma",
            )
            settled_count += 1
        except Exception as e:
            print(f"  ❌ Failed to settle {o['strategy_id']}: {e}")

    conn.commit()
    conn.close()
    print(f"\n✅ Settled {settled_count}/{len(ready)} order(s).")


if __name__ == "__main__":
    main()
