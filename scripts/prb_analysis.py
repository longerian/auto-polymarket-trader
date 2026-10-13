#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PR-B formal analysis: incremental value of raised thresholds (READ-ONLY).

Sections:
  P0  prerequisite checks (per Gate 0 v3.1 approval):
      a) +100000 snapshot-id mapping verified by market_id + captured_at
      b) V1.2 filtered independent-market count fixed (cluster by market)
      c) quote validation unit-tested in tests/test_prb_quote_validation.py
  A   forward in-window evidence (retained paired delta + filtered foregone)
  B   retrospective full-period counterfactual (clearly labeled hypothetical):
      baseline-accepted vs V1.2/V1.3-retained, per-share net, market-cluster
      bootstrap CIs, fresh<=6h subsample sensitivity

Usage: python scripts/prb_analysis.py --db <trader.db> --out prb-analysis.json
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation

DEFS = {4: "1.1.1", 7: "1.2.0", 14: "1.3.0"}

def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def validate_quotes(quotes):
    """Strict three-outcome two-sided validation.
    Returns (probs|None, violations). Rejects: missing/invalid bid/ask,
    non-finite prices, duplicate outcomes, bid>=ask, bid<=0, ask>=1,
    missing home/draw/away."""
    need = {"home", "draw", "away"}
    seen = {}
    viol = []
    for q in quotes or []:
        o = q.get("outcome")
        if o in seen:
            viol.append(f"{o}:duplicate_outcome")
        try:
            bid, ask = Decimal(str(q.get("best_bid"))), Decimal(str(q.get("best_ask")))
        except (InvalidOperation, TypeError):
            viol.append(f"{o}:unparseable_price")
            continue
        if not bid.is_finite() or not ask.is_finite():
            viol.append(f"{o}:non_finite_price")
            continue
        if bid <= 0:
            viol.append(f"{o}:bid_le_0")
        if ask >= 1:
            viol.append(f"{o}:ask_ge_1")
        if bid >= ask:
            viol.append(f"{o}:bid_ge_ask")
        seen[o] = (bid, ask)
    missing = need - set(seen)
    if missing:
        viol.append("missing_outcomes:" + ",".join(sorted(missing)))
    if viol:
        return None, viol
    mids = {o: (b + a) / 2 for o, (b, a) in seen.items()}
    tot = sum(mids.values(), Decimal(0))
    if tot <= 0:
        return None, ["mid_sum_le_0"]
    return {o: v / tot for o, v in mids.items()}, []

def verdict(probs, min_top, min_gap):
    ordered = sorted(probs, key=lambda k: probs[k], reverse=True)
    top, gap = probs[ordered[0]], probs[ordered[0]] - probs[ordered[1]]
    return (top >= min_top and gap >= min_gap, top, gap)

def cluster_bootstrap_ci(values_by_cluster, n_boot=2000, seed=42, stat="mean"):
    """Bootstrap over market clusters. values_by_cluster: {cluster: [Decimal]}.
    Returns (point, lo, hi) of the mean-of-cluster-means."""
    rng = random.Random(seed)
    clusters = [k for k in values_by_cluster if values_by_cluster[k]]
    if not clusters:
        return None, None, None
    cmeans = [sum(values_by_cluster[k], Decimal(0)) / len(values_by_cluster[k]) for k in clusters]
    point = sum(cmeans, Decimal(0)) / len(cmeans)
    boots = []
    for _ in range(n_boot):
        samp = [rng.choice(cmeans) for _ in clusters]
        boots.append(sum(samp, Decimal(0)) / len(samp))
    boots.sort()
    return (point, boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots))])

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    params = {}
    for r in conn.execute("SELECT id, parameters_json FROM strategy_definitions WHERE id IN (4,7,14)"):
        p = json.loads(r["parameters_json"])
        params[r["id"]] = {"min_top": Decimal(p["minimum_top_probability"]),
                           "min_gap": Decimal(p["minimum_top_gap"])}

    snaps = {}
    for s in conn.execute("SELECT id, market_id, captured_at, payload_json FROM market_snapshots"):
        try:
            q = json.loads(s["payload_json"]).get("quotes") or []
        except Exception:
            q = []
        snaps[s["id"]] = {"id": s["id"], "market_id": s["market_id"],
                          "captured_at": s["captured_at"], "quotes": q}
    by_market = defaultdict(list)
    for s in snaps.values():
        by_market[s["market_id"]].append(s)

    rows4 = {}
    for r in conn.execute("SELECT * FROM strategies WHERE strategy_definition_id=4"):
        rows4[r["research_id"]] = dict(r)
    obs = {d: {} for d in DEFS}
    for r in conn.execute("SELECT research_id, strategy_definition_id def, created_at FROM strategies WHERE strategy_definition_id IN (4,7,14)"):
        obs[r["def"]][r["research_id"]] = dict(r)
    daily_runs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM research_runs WHERE id LIKE 'daily-%'")}
    res = {r["market_id"]: dict(r) for r in conn.execute(
        "SELECT market_id, resolved_at, winning_outcome FROM market_resolutions")}

    def pit_snap(market_id, cutoff):
        cands = [s for s in by_market.get(market_id, []) if parse_dt(s["captured_at"]) <= cutoff]
        return max(cands, key=lambda s: parse_dt(s["captured_at"])) if cands else None

    def row_snap_mapped(raw_id):
        if raw_id is None:
            return None
        if raw_id < 100000 and (raw_id + 100000) in snaps:
            return snaps[raw_id + 100000]
        return snaps.get(raw_id)

    # ── P0a: mapping verification (market + time consistency) ──
    mv = {"old_space_rows": 0, "mapped_market_match": 0, "mapped_time_ok": 0, "unverified": []}
    for rid, row in rows4.items():
        raw = row["market_snapshot_id"]
        if raw is None or raw >= 100000:
            continue
        mv["old_space_rows"] += 1
        s = row_snap_mapped(raw)
        if s is None or s["market_id"] != row["market_id"]:
            mv["unverified"].append({"research_id": rid, "raw_id": raw})
            continue
        mv["mapped_market_match"] += 1
        # time consistency: snapshot not after the row's creation
        if parse_dt(s["captured_at"]) <= parse_dt(row["created_at"]):
            mv["mapped_time_ok"] += 1
        else:
            mv["unverified"].append({"research_id": rid, "raw_id": raw,
                                     "reason": "captured_after_row"})
    unverified_ids = {u["research_id"] for u in mv["unverified"]}

    # ── replay features (research-cutoff PIT snapshot, consistent with Gate 0 v3) ──
    feats = {}
    for rid, run in daily_runs.items():
        cut = parse_dt(run["created_at"])
        s = pit_snap(run["market_id"], cut)
        if s is None:
            feats[rid] = None
            continue
        probs, _ = validate_quotes(s["quotes"])
        if probs is None:
            feats[rid] = None
            continue
        lag_h = (cut - parse_dt(s["captured_at"])).total_seconds() / 3600
        feats[rid] = {"probs": probs, "lag_h": lag_h, "snapshot_id": s["id"],
                      "cutoff": run["created_at"], "market_id": run["market_id"],
                      "phase": run["phase"]}

    # hypothetical net per share for a baseline row
    def hyp_pnl(row):
        pl = json.loads(row["payload_json"])
        covered = pl.get("covered_outcomes") or []
        lp = Decimal(str(pl.get("limit_price")))
        wo = res.get(row["market_id"], {}).get("winning_outcome")
        if wo is None:
            return None, lp, covered, "unresolved"
        win = wo in covered
        return ((Decimal(1) - lp) if win else -lp), lp, covered, ("win" if win else "loss")

    # ── P0b: filtered cohorts (mapping-verified only), clustered by market ──
    def window(d):
        rs = obs[d]
        return (min(r["created_at"] for r in rs.values()),
                max(r["created_at"] for r in rs.values()))

    filtered = {}
    for d in (7, 14):
        ver = DEFS[d]
        lo, hi = window(d)
        items = []
        for rid, run in daily_runs.items():
            if not (lo <= run["created_at"] <= hi):
                continue
            if rid not in rows4 or rid in obs[d] or rid in unverified_ids:
                continue
            f = feats.get(rid)
            if f is None:
                continue
            j, top, gap = verdict(f["probs"], params[d]["min_top"], params[d]["min_gap"])
            if j:
                continue  # would accept -> not filtered
            b = rows4[rid]
            pnl, lp, covered, outcome = hyp_pnl(b)
            items.append({"research_id": rid, "market": run["market_id"], "phase": run["phase"],
                          "top": str(round(top, 6)), "gap": str(round(gap, 6)),
                          "limit_price": str(lp), "covered": covered,
                          "pnl": str(pnl) if pnl is not None else None,
                          "result": outcome, "lag_h": round(f["lag_h"], 2)})
        resolved = [i for i in items if i["pnl"] is not None]
        markets = defaultdict(list)
        for i in resolved:
            markets[i["market"]].append(Decimal(i["pnl"]))
        filtered[ver] = {
            "count": len(items), "resolved": len(resolved),
            "wins": sum(1 for i in resolved if i["result"] == "win"),
            "losses": sum(1 for i in resolved if i["result"] == "loss"),
            "net_sum": str(sum((Decimal(i["pnl"]) for i in resolved), Decimal(0))),
            "distinct_resolved_markets": len(markets),
            "cluster_detail": {m: [str(v) for v in vs] for m, vs in markets.items()},
            "items": items,
        }

    # ── A: forward in-window ──
    forward = {}
    for d in (7, 14):
        ver = DEFS[d]
        # retained paired delta (Stage-1 normalized caliber, from strategy_results net recompute)
        # recompute here: for paired markets (both baseline+candidate rows), normalized net both sides
        lo, hi = window(d)
        paired_delta = Decimal(0)
        n_paired = 0
        for rid, run in daily_runs.items():
            if not (lo <= run["created_at"] <= hi):
                continue
            if rid in rows4 and rid in obs[d]:
                pb, _, _, _ = hyp_pnl(rows4[rid])
                # candidate row result via its own payload (same market & covered logic)
                crow = conn.execute(
                    "SELECT * FROM strategies WHERE research_id=? AND strategy_definition_id=?",
                    (rid, d)).fetchone()
                if crow is not None:
                    pl = json.loads(crow["payload_json"])
                    clp = Decimal(str(pl.get("limit_price")))
                    ccovered = pl.get("covered_outcomes") or []
                    wo = res.get(crow["market_id"], {}).get("winning_outcome")
                    if pb is None or wo is None:
                        continue
                    cpnl = (Decimal(1) - clp) if wo in ccovered else -clp
                    paired_delta += cpnl - pb
                    n_paired += 1
        fwd_filtered_net = Decimal(filtered[ver]["net_sum"])
        forward[ver] = {
            "retained_paired_n": n_paired,
            "retained_paired_net_delta_sum": str(paired_delta),
            "filtered_foregone_net_sum": str(fwd_filtered_net),
            "in_window_threshold_incremental_effect": str(paired_delta + fwd_filtered_net),
            "interpretation": ("retained set: same decisions same prices -> delta 0 by construction "
                              "(Stage-1 caliber fix); incremental effect of threshold == foregone "
                              "filtered cohort net"),
        }

    # ── B: retrospective full-period counterfactual ──
    retro = {"label": "retrospective_hypothetical_full_period_replay"}
    base_clusters = defaultdict(list)
    retained_clusters = {7: defaultdict(list), 14: defaultdict(list)}
    fresh_base_clusters = defaultdict(list)
    fresh_retained = {7: defaultdict(list), 14: defaultdict(list)}
    base_n = base_resolved = 0
    excl_unverified = 0
    for rid, row in rows4.items():
        if rid in unverified_ids:
            excl_unverified += 1
            continue
        pnl, lp, covered, outcome = hyp_pnl(row)
        f = feats.get(rid)
        if pnl is None or f is None:
            continue
        base_resolved += 1
        m = row["market_id"]
        base_clusters[m].append(pnl)
        base_n += 1
        for d in (7, 14):
            j, _, _ = verdict(f["probs"], params[d]["min_top"], params[d]["min_gap"])
            if j:
                retained_clusters[d][m].append(pnl)
                if f["lag_h"] <= 6:
                    fresh_retained[d][m].append(pnl)
        if f["lag_h"] <= 6:
            fresh_base_clusters[m].append(pnl)
    def summ(clusters):
        pt, lo, hi = cluster_bootstrap_ci(clusters)
        return {"n_decisions": sum(len(v) for v in clusters.values()),
                "n_clusters": len(clusters),
                "cluster_mean": str(pt) if pt is not None else None,
                "ci95": [str(lo), str(hi)] if lo is not None else None}
    retro["baseline_all"] = summ(base_clusters)
    retro["baseline_fresh_le6h"] = summ(fresh_base_clusters)
    for d in (7, 14):
        retro[f"retained_{DEFS[d]}"] = summ(retained_clusters[d])
        retro[f"retained_{DEFS[d]}_fresh_le6h"] = summ(fresh_retained[d])
    retro["excluded_unverified_mapping_rows"] = excl_unverified

    # fresh-only filtered cohort sensitivity
    for ver in filtered:
        fresh_items = [i for i in filtered[ver]["items"] if i["lag_h"] <= 6]
        fr = [Decimal(i["pnl"]) for i in fresh_items if i["pnl"] is not None]
        filtered[ver]["fresh_le6h_subset"] = {
            "count": len(fresh_items),
            "net_sum": str(sum(fr, Decimal(0))) if fr else "0",
        }

    out = {
        "generated": datetime.now().isoformat(),
        "db": args.db,
        "P0a_mapping_verification": {
            **{k: v for k, v in mv.items() if k != "unverified"},
            "unverified_count": len(mv["unverified"]),
            "unverified_sample": mv["unverified"][:10],
        },
        "P0b_filtered_clusters": filtered,
        "A_forward_in_window": forward,
        "B_retrospective": retro,
        "boundaries": [
            "all net figures are hypothetical assumed-limit-price per-share (win=1-lp, loss=-lp)",
            "forward = in-window observed evidence; retrospective = full-period replay (hypothetical)",
            "no verified executable alpha: zero real fills; market-cluster bootstrap CIs",
        ],
    }
    json.dump(out, open(args.out, "w"), indent=1, ensure_ascii=False, default=str)
    print(json.dumps({k: out[k] for k in ("P0a_mapping_verification", "A_forward_in_window")},
                     indent=1, ensure_ascii=False, default=str))
    print(json.dumps(out["P0b_filtered_clusters"]["1.2.0"] | {"items": "..."}, indent=1, default=str))
    print(json.dumps(out["B_retrospective"], indent=1, default=str))
    return 0

if __name__ == "__main__":
    sys.exit(main())
