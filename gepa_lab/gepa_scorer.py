#!/usr/bin/env python3
"""GEPA lab deterministic scorer (step ② baseline).

Scores T-24 research probabilities against decision-time market prices
and settled outcomes, on the snapshot copy ONLY. Zero writes to production.

Usage:
  python gepa_scorer.py --db ~/Documents/gepa-lab-data/trader-snapshot.db \
      [--edge-threshold 0.05] [--stake 3.81] [--json out.json]
"""
import argparse
import json
import math
import sqlite3
from datetime import datetime, timezone

OUTCOMES = ("home", "draw", "away")


def load_samples(db_path: str):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    # settled outcome per market (canonical: any paper_settled row)
    outcome = {}
    for r in con.execute(
        "SELECT market_id, winning_outcome, resolved_at FROM strategy_results "
        "WHERE execution_status='paper_settled' AND winning_outcome IS NOT NULL"
    ):
        outcome[r["market_id"]] = (r["winning_outcome"], r["resolved_at"])
    # T24 research with numeric probabilities (latest per market)
    research = {}
    for r in con.execute(
        "SELECT market_id, created_at, assessment_json FROM research_runs "
        "WHERE phase='T24' AND assessment_json LIKE '%forecast_probabilities%' "
        "ORDER BY created_at"
    ):
        try:
            a = json.loads(r["assessment_json"])
            p = a.get("forecast_probabilities")
            if not p or not all(o in p for o in OUTCOMES):
                continue
            probs = {o: float(p[o]) for o in OUTCOMES}
            if abs(sum(probs.values()) - 1.0) > 0.02:
                continue
            research[r["market_id"]] = {
                "probs": probs,
                "confidence": a.get("confidence"),
                "researched_at": r["created_at"],
            }
        except (ValueError, TypeError):
            continue
    # earliest decision-time-ish snapshot per market: Polymarket quotes
    snaps = {}
    for r in con.execute(
        "SELECT market_id, captured_at, payload_json FROM market_snapshots ORDER BY captured_at"
    ):
        if r["market_id"] in snaps:
            continue
        try:
            d = json.loads(r["payload_json"])
            quotes = d.get("quotes")
            if not quotes:
                continue
            prices = {}
            for q in quotes:
                name = str(q.get("outcome", "")).lower()
                if name not in OUTCOMES:
                    continue
                # buy side: prefer best_ask, fall back to bid/mid
                val = q.get("best_ask") or q.get("price") or q.get("best_bid")
                if val is not None:
                    prices[name] = float(val)
            if len(prices) == 3:
                snaps[r["market_id"]] = prices
        except (ValueError, TypeError):
            continue
    samples = []
    for mid, (win, resolved) in outcome.items():
        if mid in research and mid in snaps:
            samples.append(
                {
                    "market_id": mid,
                    "probs": research[mid]["probs"],
                    "prices": snaps[mid],
                    "winning_outcome": win,
                    "researched_at": research[mid]["researched_at"],
                    "resolved_at": resolved,
                }
            )
    return samples


def brier(probs, win):
    return sum((probs[o] - (1.0 if o == win else 0.0)) ** 2 for o in OUTCOMES)


def log_loss(probs, win):
    p = min(max(probs[win], 1e-6), 1 - 1e-6)
    return -math.log(p)


def market_brier(prices, win):
    s = sum(prices.values())
    imp = {o: prices[o] / s for o in OUTCOMES}
    return brier(imp, win)


def simulate_pnl(sample, edge_threshold, stake):
    """Fixed-stake bet on every outcome whose research edge beats threshold."""
    pnl = 0.0
    bets = []
    for o in OUTCOMES:
        edge = sample["probs"][o] - sample["prices"][o]
        if edge >= edge_threshold:
            won = sample["winning_outcome"] == o
            bet_pnl = stake * (1.0 / sample["prices"][o] - 1.0) if won else -stake
            pnl += bet_pnl
            bets.append({"outcome": o, "edge": round(edge, 4), "won": won, "pnl": round(bet_pnl, 4)})
    return pnl, bets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--edge-threshold", type=float, default=0.05)
    ap.add_argument("--stake", type=float, default=3.81)
    ap.add_argument("--json", help="optional JSON report path")
    args = ap.parse_args()

    samples = load_samples(args.db)
    n = len(samples)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "db": args.db,
        "n_samples": n,
        "edge_threshold": args.edge_threshold,
        "stake": args.stake,
        "brier": None,
        "log_loss": None,
        "market_baseline_brier": None,
        "brier_beats_market": None,
        "simulated": None,
        "per_sample": [],
    }
    if n == 0:
        print(json.dumps(report, indent=2))
        return

    b_sum = sum(brier(s["probs"], s["winning_outcome"]) for s in samples)
    l_sum = sum(log_loss(s["probs"], s["winning_outcome"]) for s in samples)
    mb_sum = sum(market_brier(s["prices"], s["winning_outcome"]) for s in samples)
    report["brier"] = round(b_sum / n, 4)
    report["log_loss"] = round(l_sum / n, 4)
    report["market_baseline_brier"] = round(mb_sum / n, 4)
    report["brier_beats_market"] = bool(report["brier"] < report["market_baseline_brier"])

    total_pnl, total_bets, wins = 0.0, 0, 0
    for s in samples:
        pnl, bets = simulate_pnl(s, args.edge_threshold, args.stake)
        total_pnl += pnl
        total_bets += len(bets)
        wins += sum(1 for b in bets if b["won"])
        report["per_sample"].append(
            {
                "market_id": s["market_id"],
                "probs": s["probs"],
                "prices": s["prices"],
                "winning_outcome": s["winning_outcome"],
                "brier": round(brier(s["probs"], s["winning_outcome"]), 4),
                "market_brier": round(market_brier(s["prices"], s["winning_outcome"]), 4),
                "bets": bets,
            }
        )
    report["simulated"] = {
        "total_pnl": round(total_pnl, 2),
        "total_bets": total_bets,
        "hit_rate": round(wins / total_bets, 4) if total_bets else None,
    }
    print(json.dumps({k: v for k, v in report.items() if k != "per_sample"}, indent=2))
    if args.json:
        with open(args.json, "w") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
