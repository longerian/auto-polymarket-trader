#!/usr/bin/env python3
"""GEPA lab: deterministic train/holdout split + nearest-to-research-time prices.

Split: sorted market_id, seeded shuffle (seed=42), 90 train / 35 holdout.
Writes:
  split_train.json / split_holdout.json  - market_id lists (LOCKED after creation)
  priced_train.jsonl - train tasks joined with nearest-snapshot prices + baseline probs + outcome (optimizer-internal)
Re-running is idempotent: if split files exist, they are reused.
"""
import hashlib
import json
import random
import sqlite3
from pathlib import Path

DB = "/home/longerian/Documents/gepa-lab-data/trader-snapshot.db"
LAB = Path("/home/longerian/Documents/wt-gepa-lab/gepa_lab")
OUTCOMES = ("home", "draw", "away")


def parse_ts(s):
    from datetime import datetime
    s = s.replace("Z", "+00:00")
    return datetime.fromisoformat(s)


def main():
    tasks = [json.loads(l) for l in (LAB / "backfill/backfill_tasks.jsonl").read_text().splitlines()]
    outcomes = json.loads((LAB / "backfill/backfill_outcomes.json").read_text())
    baseline = {}
    for line in (LAB / "backfill/backfill_all_probs.jsonl").read_text().splitlines():
        d = json.loads(line)
        baseline[d["market_id"]] = d["forecast_probabilities"]

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    # all snapshots per market with time
    snaps = {}
    for r in con.execute("SELECT market_id, captured_at, payload_json FROM market_snapshots"):
        snaps.setdefault(r["market_id"], []).append((r["captured_at"], r["payload_json"]))

    def nearest_prices(mid, at):
        best, best_dt = None, None
        for cap, pj in snaps.get(mid, []):
            try:
                dt = parse_ts(cap)
            except Exception:
                continue
            try:
                d = json.loads(pj)
            except ValueError:
                continue
            prices = {}
            for q in d.get("quotes") or []:
                name = str(q.get("outcome", "")).lower()
                if name in OUTCOMES:
                    v = q.get("best_ask") or q.get("price") or q.get("best_bid")
                    if v is not None:
                        prices[name] = float(v)
            if len(prices) != 3:
                continue
            if best_dt is None or abs((dt - at).total_seconds()) < abs((best_dt - at).total_seconds()):
                best, best_dt = prices, dt
        return best

    train_f, hold_f = LAB / "split_train.json", LAB / "split_holdout.json"
    if train_f.exists() and hold_f.exists():
        train = json.loads(train_f.read_text())
        hold = json.loads(hold_f.read_text())
        print(f"reusing locked split: train={len(train)} holdout={len(hold)}")
    else:
        mids = sorted(t["market_id"] for t in tasks)
        rng = random.Random(42)
        rng.shuffle(mids)
        train, hold = mids[:90], mids[90:]
        train_f.write_text(json.dumps(train))
        hold_f.write_text(json.dumps(hold))
        print(f"created split: train={len(train)} holdout={len(hold)}")

    rows = []
    miss_price = 0
    for t in tasks:
        mid = t["market_id"]
        if mid not in set(train):
            continue
        try:
            at = parse_ts(t["researched_at"])
        except Exception:
            at = parse_ts(t["kickoff_at"])
        px = nearest_prices(mid, at)
        if not px:
            miss_price += 1
            continue
        rows.append(
            {
                "market_id": mid,
                "question": t.get("question"),
                "home_team": t.get("home_team"),
                "away_team": t.get("away_team"),
                "researched_at": t["researched_at"],
                "frozen_evidence": t["frozen_evidence"],
                "contrary_case": t.get("contrary_case"),
                "limitations": t.get("limitations"),
                "ranking": t.get("ranking"),
                "prices": px,
                "baseline_probs": baseline[mid],
                "winning_outcome": outcomes[mid],
            }
        )
    with open(LAB / "priced_train.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"priced_train rows={len(rows)} missing_prices={miss_price}")


if __name__ == "__main__":
    main()
