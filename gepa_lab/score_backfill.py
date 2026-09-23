#!/usr/bin/env python3
"""Score backfill probability batches: probs x decision-time-ish prices x outcome.

Usage: python score_backfill.py --probs batch01_probs.jsonl [--edge-threshold 0.05] [--stake 3.81]
"""
import argparse
import json
import sqlite3
from pathlib import Path

DB = "/home/longerian/Documents/gepa-lab-data/trader-snapshot.db"
OUTCOMES = ("home", "draw", "away")
BACKFILL_DIR = Path("/home/longerian/Documents/wt-gepa-lab/gepa_lab/backfill")


def brier(probs, win):
    return sum((probs[o] - (1.0 if o == win else 0.0)) ** 2 for o in OUTCOMES)


def load_prices(con):
    snaps = {}
    for r in con.execute(
        "SELECT market_id, captured_at, payload_json FROM market_snapshots ORDER BY captured_at"
    ):
        if r["market_id"] in snaps:
            continue
        try:
            d = json.loads(r["payload_json"])
            quotes = d.get("quotes") or []
        except ValueError:
            continue
        prices = {}
        for q in quotes:
            name = str(q.get("outcome", "")).lower()
            if name in OUTCOMES:
                val = q.get("best_ask") or q.get("price") or q.get("best_bid")
                if val is not None:
                    prices[name] = float(val)
        if len(prices) == 3:
            snaps[r["market_id"]] = prices
    return snaps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probs", required=True, help="path to batch probs jsonl")
    ap.add_argument("--edge-threshold", type=float, default=0.05)
    ap.add_argument("--stake", type=float, default=3.81)
    args = ap.parse_args()

    outcomes = json.loads((BACKFILL_DIR / "backfill_outcomes.json").read_text())
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    prices = load_prices(con)

    n = b_sum = mb_sum = 0.0
    total_pnl, total_bets, wins = 0.0, 0, 0
    missing = []
    for line in Path(args.probs).read_text().splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        mid = d["market_id"]
        p = d.get("forecast_probabilities", {})
        if mid not in outcomes or not all(o in p for o in OUTCOMES):
            missing.append(mid)
            continue
        probs = {o: float(p[o]) for o in OUTCOMES}
        win = outcomes[mid]
        n += 1
        b = brier(probs, win)
        b_sum += b
        if mid in prices:
            s = sum(prices[mid].values())
            imp = {o: prices[mid][o] / s for o in OUTCOMES}
            mb_sum += brier(imp, win)
        for o in OUTCOMES:
            if mid in prices and probs[o] - prices[mid][o] >= args.edge_threshold:
                total_bets += 1
                won = win == o
                wins += won
                total_pnl += args.stake * (1.0 / prices[mid][o] - 1.0) if won else -args.stake

    print(
        json.dumps(
            {
                "probs_file": args.probs,
                "n_scored": int(n),
                "brier_avg": round(b_sum / n, 4) if n else None,
                "market_brier_avg": round(mb_sum / n, 4) if n and mb_sum else None,
                "sim_total_pnl": round(total_pnl, 2),
                "sim_bets": total_bets,
                "sim_hit_rate": round(wins / total_bets, 4) if total_bets else None,
                "skipped_missing": missing,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
