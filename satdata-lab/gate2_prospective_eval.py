#!/usr/bin/env python3
"""Gate2 prospective evaluation: V1S (saturated-PIT shadow arm) vs market-implied.

Inputs (read-only):
- auto-polymarket-trader runs/*/v1s-samples.jsonl  (authoritative sample ledger)
- auto-polymarket-trader data/trader.db            (resolutions + snapshots)

Cohort filter: --model deepseek/deepseek-v4-pro (default) or --model zai/glm-5.2
Output: JSON summary + per-match table under runs/satdata-lab/gate2-<date>/
Exit codes: 0 ok (report written), 3 = too few settled samples (< --min-n).
"""
from __future__ import annotations
import argparse, glob, json, math, sqlite3, statistics, sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import NormalDist

APOL = Path(__file__).resolve().parents[1].parent / "auto-polymarket-trader"

def load_samples(model_filter: str):
    samples = []
    for f in sorted(glob.glob(str(APOL / "runs/*/v1s-samples.jsonl"))):
        run_id = f.split("/")[-3]
        for line in open(f):
            try:
                j = json.loads(line)
            except Exception:
                continue
            if "valid" not in (j.get("status") or ""):
                continue
            if model_filter and j.get("effective_model") != model_filter:
                continue
            p = j.get("p_raw") or {}
            p = {k: float(v) for k, v in p.items() if k in ("home", "draw", "away")}
            if len(p) != 3:
                continue
            samples.append({
                "run_id": run_id, "subject": j.get("candidate_key"),
                "market_id": str(j.get("market_id")), "probs": p,
                "model": j.get("effective_model"),
                "kickoff": j.get("kickoff_utc"),
            })
    return samples

def pair_all(samples):
    con = sqlite3.connect(f"file:{APOL/'data/trader.db'}?mode=ro", uri=True)
    res = {str(r[0]): r[1] for r in con.execute(
        "select market_id, winning_outcome from market_resolutions")}
    def implied(mid):
        row = con.execute(
            "select payload_json from market_snapshots where market_id=? order by captured_at desc limit 1",
            (mid,)).fetchone()
        if not row:
            return None
        try:
            q = json.loads(row[0]).get("quotes") or []
        except Exception:
            return None
        vals = {}
        for item in q:
            o = item.get("outcome")
            bid, ask = float(item.get("best_bid") or 0), float(item.get("best_ask") or 0)
            if bid and ask:
                vals[o] = (bid + ask) / 2
        if all(k in vals for k in ("home", "draw", "away")):
            s = sum(vals.values())
            return {k: v / s for k, v in vals.items()} if s > 0.5 else None
        return None
    paired = []
    for s in samples:
        win, mkt = res.get(s["market_id"]), implied(s["market_id"])
        if win and mkt:
            paired.append({**s, "outcome": win, "market": mkt})
    miss_res = len(samples) - len(paired)
    return paired, miss_res

def brier(probs, outcome):
    return sum((probs[k] - (1.0 if k == outcome else 0.0)) ** 2 for k in ("home", "draw", "away"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="deepseek/deepseek-v4-pro")
    ap.add_argument("--min-n", type=int, default=30)
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args()

    samples = load_samples(args.model)
    settled_total = Counter()
    paired, miss_res = pair_all(samples)
    if len(paired) < args.min_n:
        print(json.dumps({
            "status": "waiting", "model": args.model,
            "paired": len(paired), "min_n": args.min_n,
            "message": f"ds cohort settled={len(paired)} < {args.min_n}; keep sampling",
        }))
        return 3

    n = len(paired)
    vb = [brier(s["probs"], s["outcome"]) for s in paired]
    mb = [brier(s["market"], s["outcome"]) for s in paired]
    diff = [a - b for a, b in zip(vb, mb)]
    m = sum(diff) / n
    t = m / (statistics.stdev(diff) / math.sqrt(n))
    p = 2 * (1 - NormalDist().cdf(abs(t)))
    v_hit = sum(1 for s in paired if max(s["probs"], key=s["probs"].get) == s["outcome"])
    m_hit = sum(1 for s in paired if max(s["market"], key=s["market"].get) == s["outcome"])

    verdict = ("V1S_SIGNIFICANTLY_BEATS_MARKET" if p < 0.05 and m < 0
               else "V1S_NUMERICALLY_BETTER_NS" if m < 0 else "V1S_DOES_NOT_BEAT_MARKET")
    summary = {
        "status": "evaluated", "model": args.model, "n": n,
        "v1s_brier": round(sum(vb) / n, 4), "market_brier": round(sum(mb) / n, 4),
        "v1s_hit": round(v_hit / n, 4), "market_hit": round(m_hit / n, 4),
        "paired_diff": round(m, 4), "t": round(t, 3), "p": round(p, 4),
        "verdict": verdict,
    }
    out = Path(args.out_dir or f"runs/satdata-lab/gate2-{time.strftime('%Y%m%d')}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    (out / "per_match.json").write_text(json.dumps(
        [{"market_id": s["market_id"], "outcome": s["outcome"],
          "v1s": round(b, 4), "mkt": round(mm, 4)} for s, b, mm in zip(paired, vb, mb)], indent=1))
    print(json.dumps(summary))
    return 0

if __name__ == "__main__":
    import time
    sys.exit(main())
