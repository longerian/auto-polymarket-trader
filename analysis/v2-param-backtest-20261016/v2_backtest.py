#!/usr/bin/env python3
"""Read-only historical param backtest for edge-sized V2 (football_1x2_edge_sized)."""
import glob, json, sqlite3
from collections import defaultdict

DB = "file:/home/longerian/Documents/auto-polymarket-trader/data/trader.db?mode=ro"
RUNS = "/home/longerian/Documents/auto-polymarket-trader/runs"
FEE = 0.01  # fee/slippage buffer per EdgeConfig default (and V2 params)

conn = sqlite3.connect(DB, uri=True)
resolutions = dict(conn.execute("SELECT market_id, winning_outcome FROM market_resolutions").fetchall())
# market_id -> list of (captured_at, quotes) sorted
snaps = defaultdict(list)
for mid, cap, payload in conn.execute("SELECT market_id, captured_at, payload_json FROM market_snapshots"):
    try:
        q = json.loads(payload).get("quotes")
        if q: snaps[mid].append((cap, q))
    except Exception:
        pass
leagues = dict(conn.execute("SELECT market_id, league FROM markets").fetchall())
for mid in snaps: snaps[mid].sort()

# v2 research artifacts: market -> latest by researched_at
research = {}
for f in glob.glob(f"{RUNS}/*/research/*.json"):
    try:
        d = json.load(open(f))
    except Exception:
        continue
    fp = d.get("forecast_probabilities")
    if not fp: continue
    mid = str(d["market_id"])
    ts = d.get("researched_at", "")
    if mid not in research or ts > research[mid][0]:
        research[mid] = (ts, fp, d.get("confidence", "unknown"))

def price_at(mid, ts):
    """quotes from snapshot closest to (and not future vs) decision time."""
    lst = snaps.get(mid)
    if not lst: return None
    after = [s for s in lst if s[0] <= ts]
    if after:
        return {q["outcome"]: (float(q["best_ask"]), float(q["best_bid"])) for q in after[-1][1]}
    return {q["outcome"]: (float(q["best_ask"]), float(q["best_bid"])) for q in lst[0][1]}

samples = []
for mid, (ts, fp, conf) in research.items():
    if mid not in resolutions: continue
    px = price_at(mid, ts)
    if not px or len(px) < 3: continue
    win = resolutions[mid]
    best = None
    for o in ("home", "draw", "away"):
        ask = px[o][0]
        if ask <= 0 or ask >= 1: continue
        edge = fp[o] - (ask + FEE)
        if best is None or edge > best[1]:
            best = (o, edge, ask)
    if best is None: continue
    o, edge, ask = best
    # pnl per 1 unit staked at ask
    pnl = (1.0 / ask - 1.0) if o == win else -1.0
    samples.append(dict(mid=mid, ts=ts, conf=conf, outcome=o, edge=edge, ask=ask, pnl=pnl,
                        league=leagues.get(mid, "?")))

samples.sort(key=lambda s: s["ts"])
n = len(samples)
print(f"n={n}")

def run(sub, min_edge, sizing):
    bets = [s for s in sub if s["edge"] >= min_edge]
    if not bets:
        return f"edge>={min_edge:.2f}: 0 bets"
    if sizing == "fixed":
        sizes = [1.0] * len(bets)
    else:  # edge-linear (per 0.01 edge = 0.2 units, floor 0.2)
        sizes = [max(0.2, s["edge"] / 0.05) for s in bets]
    pnl_seq, cum, peak, mdd = [], 0.0, 0.0, 0.0
    hits = 0
    for s, sz in zip(bets, sizes):
        p = s["pnl"] * sz
        cum += p; peak = max(peak, cum); mdd = max(mdd, peak - cum)
        pnl_seq.append(p)
        if s["pnl"] > 0: hits += 1
    stake = sum(sizes); ret = sum(pnl_seq)
    return (f"edge>={min_edge:.2f} {sizing:5s}: bets={len(bets):3d} hit={hits/len(bets):.1%} "
            f"ROI={ret/stake:+.1%} PnL={ret:+.2f}u maxDD={mdd:.2f}u")

print("\n== full sample ==")
for me in (0.0, 0.02, 0.03, 0.05, 0.08, 0.10, 0.15):
    print(run(samples, me, "fixed"))
    print(run(samples, me, "elinear"))

print("\n== by confidence (fixed sizing, edge>=0.02) ==")
for c in ("high", "medium", "low", "unknown"):
    sub = [s for s in samples if s["conf"] == c]
    if sub:
        print(f"conf={c}: {run(sub, 0.02, 'fixed').split(': ',1)[1]}  (n_avail={len(sub)})")
        for me in (0.0, 0.05, 0.08):
            print(f"   {run(sub, me, 'fixed')}")

print("\n== slices ==")
# edge quintile of bets edge>=0.02
b = sorted([s for s in samples if s["edge"] >= 0.02], key=lambda s: s["edge"])
if len(b) >= 5:
    k = len(b) // 5
    for i in range(5):
        grp = b[i*k:(i+1)*k if i < 4 else len(b)]
        hits = sum(1 for s in grp if s["pnl"] > 0)
        r = sum(s["pnl"] for s in grp) / len(grp)
        print(f"edge Q{i+1} [{grp[0]['edge']:.3f}~{grp[-1]['edge']:.3f}] n={len(grp)} hit={hits/len(grp):.0%} avgPnL/bet={r:+.3f}u")
# top league
bylg = defaultdict(list)
for s in samples: bylg[s["league"]].append(s)
top = sorted(bylg.items(), key=lambda kv: -len(kv[1]))[:6]
for lg, sub in top:
    hits = sum(1 for s in sub if s["pnl"] > 0)
    print(f"league={lg}: n={len(sub)} hit={hits/len(sub):.0%} avgPnL/bet={sum(s['pnl'] for s in sub)/len(sub):+.3f}u")
# research calibration: predicted prob of selected outcome vs hit rate
print("\ncalibration of research probs (all 3 outcomes on resolved samples):")
import math
bins = defaultdict(lambda: [0, 0])
for mid, (ts, fp, conf) in research.items():
    if mid not in resolutions: continue
    for o in ("home", "draw", "away"):
        b_ = min(int(fp[o] * 10), 9)
        bins[b_][0] += fp[o]; bins[b_][1] += 1 if resolutions[mid] == o else 0
for b_ in sorted(bins):
    sp, hits = bins[b_]
    cnt = None
    # recompute count
for b_ in sorted(bins):
    pass
cnts = defaultdict(int)
for mid in research:
    if mid not in resolutions: continue
    for o in ("home", "draw", "away"):
        cnts[min(int(research[mid][1][o]*10), 9)] += 1
for b_ in sorted(bins):
    sp, hits = bins[b_]
    print(f"p in [{b_/10:.1f},{(b_+1)/10:.1f}): n={cnts[b_]} avg_p={sp/cnts[b_]:.2f} empirical={hits/cnts[b_]:.0%}")
