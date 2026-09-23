#!/usr/bin/env python3
"""gen4: deterministic decision rules over tagged signals (g1/g2/g3) vs d1 baseline."""
import json
from pathlib import Path

LAB = Path("/home/longerian/Documents/wt-gepa-lab/gepa_lab")
STAKE = 3.81
O = ("home", "draw", "away")

rows = {}
for line in (LAB / "tag_tasks.jsonl").read_text().splitlines():
    d = json.loads(line)
    rows[d["market_id"]] = d
tags = {}
for suf in ("a", "b", "c"):
    for line in (LAB / f"gen4/tags_{suf}.jsonl").read_text().splitlines():
        d = json.loads(line)
        tags[d["market_id"]] = d
outcomes = {}
for line in (LAB / "priced_train.jsonl").read_text().splitlines():
    d = json.loads(line)
    outcomes[d["market_id"]] = d["winning_outcome"]


def fav_dog(prices):
    ha = sorted(("home", "away"), key=lambda o: prices[o])
    return ha[1], ha[0]  # favorite, underdog by price


def hard_signals(t):
    return {"a": t["sig_a"], "b": t["sig_b_cur"], "c": t["sig_c"], "d": t["sig_d"]}


def decide_g1(prices, t):
    fav, dog = fav_dog(prices)
    sig = hard_signals(t)
    n = sum(sig.values())
    if n >= 2 and 0.13 <= prices[dog] <= 0.30:
        if prices[fav] >= 0.65 and not (sig["c"] or sig["d"]):
            return None if not (t["draw_prone"] and prices["draw"] <= 0.29) else "draw"
        return dog
    if t["draw_prone"] and prices["draw"] <= 0.29:
        return "draw"
    return None


def decide_g2(prices, t):
    base = decide_g1(prices, t)
    if base:
        return base
    fav, dog = fav_dog(prices)
    sig = hard_signals(t)
    only_a = t["sig_a4"] and not (sig["b"] or sig["c"] or sig["d"])
    if only_a and prices[fav] <= 0.55 and 0.20 <= prices[dog] <= 0.30 and not t["weak_slump"]:
        return dog
    return None


def decide_g3(prices, t):
    fav, dog = fav_dog(prices)
    sig = hard_signals(t)
    n = sum(sig.values())
    if n >= 2 and (sig["c"] or sig["d"]) and 0.13 <= prices[dog] <= 0.30 and prices[fav] < 0.75:
        return dog
    if t["draw_prone"] and prices["draw"] <= 0.29:
        return "draw"
    return None


def score(fn, name):
    bets = wins = 0
    pnl = 0.0
    bets_detail = []
    for mid, r in rows.items():
        o = fn(r["prices"], tags[mid])
        if o is None:
            continue
        won = outcomes[mid] == o
        bets += 1
        wins += won
        pnl += STAKE * (1 / r["prices"][o] - 1) if won else -STAKE
        bets_detail.append((mid, o, won))
    roi = pnl / (STAKE * bets) if bets else None
    print(f"{name}: bets={bets} hit={wins}({round(wins/bets,3) if bets else 0}) pnl={round(pnl,2)} roi={round(roi,4) if roi is not None else None}")
    return bets, wins, pnl


if __name__ == "__main__":
    print("== gen4 variants (train 90) ==")
    score(decide_g1, "g1 FP-tighten ")
    score(decide_g2, "g2 single-sig ")
    score(decide_g3, "g3 quality-1st")
