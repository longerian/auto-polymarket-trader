#!/usr/bin/env python3
"""Score decision-layer variants by realized returns.

Judge = simulated PnL at decision-time prices, fixed stake.
Baselines: (a) all-favorite (bet market favorite every match, V1-style),
(b) random-expected EV (house-take reality check).
Significance: bootstrap 10k resamples of per-bet returns vs 0 and vs all-fav.

Usage: python score_decisions.py --decisions gen3/d1_all.jsonl
"""
import argparse
import json
import random
from pathlib import Path

LAB = Path("/home/longerian/Documents/wt-gepa-lab/gepa_lab")
OUTCOMES = ("home", "draw", "away")
STAKE = 3.81


def load_rows():
    rows = {}
    for line in (LAB / "priced_train.jsonl").read_text().splitlines():
        d = json.loads(line)
        rows[d["market_id"]] = d
    return rows


def bet_return(price, won):
    return STAKE * (1.0 / price - 1.0) if won else -STAKE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    rows = load_rows()
    dec = {}
    for line in (LAB / args.decisions).read_text().splitlines():
        d = json.loads(line)
        dec[d["market_id"]] = d["bet"]

    n_matches = len(rows)
    bet_rets, fav_rets = [], []
    bets = fav_bets = 0
    wins = fav_wins = 0
    skipped = 0
    for mid, r in rows.items():
        b = dec.get(mid)
        if b is None:
            skipped += 1
            continue
        if b in OUTCOMES:
            bet_rets.append(bet_return(r["prices"][b], r["winning_outcome"] == b))
            bets += 1
            wins += r["winning_outcome"] == b
        # all-favorite baseline on same matches
        fav = max(OUTCOMES, key=lambda o: r["prices"][o])
        fav_rets.append(bet_return(r["prices"][fav], r["winning_outcome"] == fav))
        fav_bets += 1
        fav_wins += r["winning_outcome"] == fav

    pnl = sum(bet_rets)
    fpnl = sum(fav_rets)
    roi = pnl / (STAKE * bets) if bets else None
    froi = fpnl / (STAKE * fav_bets) if fav_bets else None

    rng = random.Random(args.seed)
    def boot_mean_ci(rets, m=10_000):
        if not rets:
            return None
        means = []
        for _ in range(m):
            s = [rets[rng.randrange(len(rets))] for _ in rets]
            means.append(sum(s) / len(s))
        means.sort()
        return round(means[int(0.025 * m)], 3), round(means[int(0.975 * m)], 3)

    # paired diff (variant - all-fav) per match where variant bet
    ci = boot_mean_ci(bet_rets)
    # beat probability vs all-fav on same matches
    diff = [a - f for a, f in zip(bet_rets, fav_rets)] if bets == fav_bets else None
    dci = boot_mean_ci(diff) if diff else None
    p_pos = sum(1 for x in (ci[0], ci[1]) if x > 0) == 2 if ci else None

    print(
        json.dumps(
            {
                "decisions_file": args.decisions,
                "matches": n_matches,
                "skipped_no_decision": skipped,
                "variant": {
                    "bets": bets,
                    "hit_rate": round(wins / bets, 4) if bets else None,
                    "pnl": round(pnl, 2),
                    "roi": round(roi, 4) if roi is not None else None,
                    "per_bet_mean_ci95": ci,
                },
                "all_favorite_baseline": {
                    "bets": fav_bets,
                    "hit_rate": round(fav_wins / fav_bets, 4) if fav_bets else None,
                    "pnl": round(fpnl, 2),
                    "roi": round(froi, 4) if froi is not None else None,
                },
                "paired_diff_mean_ci95": dci,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
