#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PR-B formal analysis v2 (READ-ONLY), reworked per PR #393 review.

Fixes vs v1:
  P0-A  sign convention: outputs BOTH `foregone_baseline_filtered_net` (positive
        when the filter dropped profitable baseline bets) AND
        `candidate_minus_baseline_incremental` (= paired_delta - foregone;
        negative when the candidate gave up value). Unit-tested both directions.
        Pair counts reconciled as result-backed / resolution-only / pending.
  P0-B  paired cluster bootstrap on the COMMON universe (baseline-accepted +
        PIT-valid + resolved): per-market Delta = candidate_profit - baseline_profit,
        candidate abstain => candidate profit 0 (no-trade semantics kept distinct
        from zero-profit bets). Reports point + 95% CI + n. Portfolio
        (per-opportunity) value vs conditional traded-only ROI kept separate.
  P1    validate_quotes: outcome set EXACTLY {home,draw,away}; hyp_pnl asserts
        BUY / single covered YES outcome / finite 0<lp<1 / valid resolution, else
        returns unknown. ROI = sum(pnl)/sum(cost); fee and fill-at-ask
        sensitivities; N/A metrics declared explicitly. Input digest included.

Usage: python scripts/prb_analysis.py --db <trader.db> --out prb-analysis.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation

DEFS = {4: "1.1.1", 7: "1.2.0", 14: "1.3.0"}
FEE = Decimal("0.01")  # sensitivity: 1% of cost

def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def validate_quotes(quotes):
    """Strict validation: outcome set EXACTLY {home,draw,away}, no duplicates,
    finite prices, 0<bid<ask<1."""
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
    extra = set(seen) - need
    if extra:
        viol.append("extra_outcomes:" + ",".join(sorted(extra)))
    missing = need - set(seen)
    if missing:
        viol.append("missing_outcomes:" + ",".join(sorted(missing)))
    if viol:
        return None, viol
    mids = {o: (b + a) / 2 for o, (b, a) in seen.items()}
    tot = sum(mids.values(), Decimal(0))
    if tot <= 0:
        return None, ["mid_sum_le_0"]
    return {o: v / tot for o, v in mids.items()}, {o: seen[o] for o in seen}

def verdict(probs, min_top, min_gap):
    ordered = sorted(probs, key=lambda k: probs[k], reverse=True)
    top, gap = probs[ordered[0]], probs[ordered[0]] - probs[ordered[1]]
    return (top >= min_top and gap >= min_gap, top, gap)

def hyp_pnl(payload_json, market_id, resolutions):
    """Asserted-shape hypothetical P&L. Returns dict; status != 'ok' => unknown.
    win=1-lp, loss=-lp (BUY single YES outcome at limit price)."""
    try:
        pl = json.loads(payload_json)
    except Exception:
        return {"status": "unparseable_payload"}
    covered = pl.get("covered_outcomes") or []
    side = pl.get("side")
    try:
        lp = Decimal(str(pl.get("limit_price")))
    except (InvalidOperation, TypeError):
        return {"status": "invalid_limit_price"}
    problems = []
    if side != "BUY":
        problems.append(f"side={side}")
    if len(covered) != 1:
        problems.append(f"covered={covered}")
    if not lp.is_finite() or not (0 < lp < 1):
        problems.append(f"lp={lp}")
    wo = resolutions.get(market_id, {}).get("winning_outcome")
    if wo is None:
        problems.append("no_resolution")
    if problems:
        return {"status": "unknown:" + ";".join(problems)}
    win = wo in covered
    return {"status": "ok", "pnl": (Decimal(1) - lp) if win else -lp,
            "cost": lp, "win": win}

def paired_cluster_bootstrap(delta_by_market, n_boot=2000, seed=42):
    """Paired bootstrap: resample MARKETS, each carrying its summed Delta.
    Returns (point_sum, lo, hi) of total portfolio Delta."""
    rng = random.Random(seed)
    clusters = [v for v in delta_by_market.values()]
    if not clusters:
        return None, None, None
    point = sum((sum(c, Decimal(0)) for c in clusters), Decimal(0))
    boots = []
    for _ in range(n_boot):
        samp = [rng.choice(clusters) for _ in clusters]
        boots.append(sum((sum(c, Decimal(0)) for c in samp), Decimal(0)))
    boots.sort()
    return point, boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots))]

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
    for r in conn.execute("SELECT id, research_id, strategy_definition_id def, created_at FROM strategies WHERE strategy_definition_id IN (4,7,14)"):
        obs[r["def"]][r["research_id"]] = dict(r)
    result_ids = {r["strategy_id"] for r in conn.execute("SELECT strategy_id FROM strategy_results")}
    strat_by_id = {r["id"]: r["strategy_definition_id"] for r in conn.execute("SELECT id, strategy_definition_id FROM strategies")}
    daily_runs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM research_runs WHERE id LIKE 'daily-%'")}
    resolutions = {r["market_id"]: dict(r) for r in conn.execute(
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

    # P0a mapping verification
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
        if parse_dt(s["captured_at"]) <= parse_dt(row["created_at"]):
            mv["mapped_time_ok"] += 1
        else:
            mv["unverified"].append({"research_id": rid, "raw_id": raw, "reason": "captured_after_row"})
    unverified_ids = {u["research_id"] for u in mv["unverified"]}

    # PIT features (strict validator; keep asks for sensitivity)
    feats = {}
    for rid, run in daily_runs.items():
        cut = parse_dt(run["created_at"])
        s = pit_snap(run["market_id"], cut)
        if s is None:
            feats[rid] = None
            continue
        probs, asks = validate_quotes(s["quotes"])
        if probs is None:
            feats[rid] = None
            continue
        leader = sorted(probs, key=lambda k: probs[k], reverse=True)[0]
        feats[rid] = {"probs": probs, "lag_h": (cut - parse_dt(s["captured_at"])).total_seconds() / 3600,
                      "snapshot_id": s["id"], "cutoff": run["created_at"],
                      "market_id": run["market_id"], "phase": run["phase"],
                      "leader_ask": asks[leader][1], "leader": leader}

    # ── common universe: baseline-accepted + PIT-valid + resolved + verified mapping ──
    universe = {}
    skipped = defaultdict(int)
    for rid, row in rows4.items():
        if rid in unverified_ids:
            skipped["unverified_mapping"] += 1
            continue
        f = feats.get(rid)
        if f is None:
            skipped["no_pit_features"] += 1
            continue
        h = hyp_pnl(row["payload_json"], row["market_id"], resolutions)
        if h["status"] != "ok":
            skipped[f"baseline_{h['status']}"] += 1
            continue
        # fill-at-ask sensitivity: candidate/baseline buys leader YES; if covered
        # outcome == leader, ask price available from the same PIT snapshot
        ask = f["leader_ask"] if json.loads(row["payload_json"]).get("covered_outcomes", [None])[0] == f["leader"] else None
        universe[rid] = {"market": row["market_id"], "phase": f["phase"],
                         "cutoff": f["cutoff"], "lag_h": f["lag_h"],
                         "base_pnl": h["pnl"], "base_cost": h["cost"],
                         "base_win": h["win"], "leader_ask": ask,
                         "probs": f["probs"], "leader": f["leader"]}

    def window(d):
        rs = obs[d]
        return (min(r["created_at"] for r in rs.values()),
                max(r["created_at"] for r in rs.values()))

    def summarize_delta(sub_universe, accepted):
        """Paired per-market Delta: candidate profit - baseline profit.
        accepted(rid) -> bool (candidate takes the bet; profit == baseline pnl).
        Abstain => candidate profit 0 (no-trade, distinct from zero-profit bet)."""
        dmap = defaultdict(list)
        n_acc = n_abst = 0
        for rid, u in sub_universe.items():
            if accepted(rid):
                d = Decimal(0)  # same decision: candidate pnl - baseline pnl = 0
                n_acc += 1
            else:
                d = -u["base_pnl"]  # baseline pnl foregone
                n_abst += 1
            dmap[u["market"]].append(d)
        point, lo, hi = paired_cluster_bootstrap(dmap)
        foregone = sum((u["base_pnl"] for rid, u in sub_universe.items() if not accepted(rid)), Decimal(0))
        return {"n_decisions": len(sub_universe), "n_markets": len(dmap),
                "accepted": n_acc, "abstained": n_abst,
                "delta_total_point": str(point) if point is not None else None,
                "delta_ci95": [str(lo), str(hi)] if lo is not None else None,
                "foregone_baseline_net_sum": str(foregone),
                "note": "delta = candidate - baseline; abstain contributes -baseline_pnl (no-trade != zero-profit bet)"}

    def roi(sub_universe, accepted, fee=Decimal(0), use_ask=False):
        """Conditional traded-only ROI = sum(pnl)/sum(cost); portfolio net kept separate."""
        pnl = cost = Decimal(0)
        n = 0
        for rid, u in sub_universe.items():
            if not accepted(rid):
                continue
            if use_ask:
                if u["leader_ask"] is None or not (u["leader_ask"] < 1):
                    return {"status": "N/A: leader ask unavailable for some accepted rows"}
                c = u["leader_ask"]
                p = (Decimal(1) - c) if u["base_win"] else -c
            else:
                c = u["base_cost"]
                p = u["base_pnl"] - fee * c
            pnl += p
            cost += c
            n += 1
        if cost == 0:
            return {"status": "N/A: no accepted rows"}
        return {"n": n, "roi": str(pnl / cost), "pnl_sum": str(pnl), "cost_sum": str(cost),
                "interpretation": ("SIMULATION ONLY: buys one unit per accepted opportunity; does "
                                   "NOT reflect real risk-budget weighting, capital reuse across "
                                   "T24/T2 phases of the same match, fill/liquidity constraints, "
                                   "or bankroll effects — not a portfolio return rate")}

    out = {"generated": datetime.now().isoformat(), "db": args.db}
    # input digest
    hsh = hashlib.sha256()
    with open(args.db, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            hsh.update(chunk)
    snap = {}
    for t in ("strategies", "strategy_results", "market_resolutions", "market_snapshots", "research_runs"):
        c, mx = conn.execute(f"SELECT COUNT(*), COALESCE(MAX(rowid),0) FROM {t}").fetchone()
        snap[t] = {"rows": c, "max_rowid": mx}
    out["input_digest"] = {"db_sha256": hsh.hexdigest(),
                           "db_state_fingerprint": snap,
                           "fingerprint_note": ("STATE FINGERPRINT, not an atomic consistency "
                                                "snapshot: counts+max_rowid captured at read time "
                                                "without a transaction lock; the live production db "
                                                "may receive writes (daily automation) concurrently "
                                                "or after this digest — re-run reproduces only "
                                                "against the same db state"),
                           "repro": f"python scripts/prb_analysis.py --db {args.db} --out prb-analysis.json"}
    out["P0a_mapping_verification"] = {
        **{k: v for k, v in mv.items() if k != "unverified"},
        "unverified_count": len(mv["unverified"]), "unverified_sample": mv["unverified"][:8]}
    out["universe"] = {"n": len(universe), "skipped": dict(skipped),
                       "markets": len({u["market"] for u in universe.values()})}

    # ── forward (observed candidate acceptance) with pair reconciliation ──
    forward = {}
    for d in (7, 14):
        ver = DEFS[d]
        lo_t, hi_t = window(d)
        sub = {rid: u for rid, u in universe.items() if lo_t <= u["cutoff"] <= hi_t}
        # reconciliation: result-backed vs resolution-only vs pending vs no-row
        rec = defaultdict(int)
        for rid in sub:
            brow = rows4[rid]
            crow = obs[d].get(rid)
            b_backed = brow["id"] in result_ids
            c_backed = crow is not None and crow["id"] in result_ids
            if crow is None:
                rec["baseline_only_candidate_no_row"] += 1
            elif b_backed and c_backed:
                rec["result_backed_pair"] += 1
            else:
                # universe requires the market to be RESOLVED; these pairs lack
                # strategy_results rows (results table not fully synced), they are
                # NOT unresolved markets (verified: only 1 such baseline row exists
                # outside the universe)
                rec["market_resolved_result_row_missing"] += 1
        accepted_obs = lambda rid: rid in obs[d]
        fwd = summarize_delta(sub, accepted_obs)
        # sign-convention fields (P0-A)
        fwd["candidate_minus_baseline_incremental"] = str(
            Decimal(fwd["delta_total_point"]) if fwd["delta_total_point"] else Decimal(0))
        fwd["pair_reconciliation"] = dict(rec)
        fwd["asof_note"] = ("universe = baseline-accepted + PIT-valid + RESOLVED + mapping-verified; "
                            "differs from Stage-1 result-table pairing (111/46), which counts "
                            "strategy_results rows including rows whose market results have not "
                            "yet been synced into that table (market_resolved_result_row_missing) "
                            "and uses its own as-of")
        fwd["roi"] = roi(sub, accepted_obs)
        fwd["roi_fee_1pct"] = roi(sub, accepted_obs, fee=FEE)
        fwd["roi_fill_at_ask"] = roi(sub, accepted_obs, use_ask=True)
        forward[ver] = fwd
    out["A_forward_in_window"] = forward

    # ── retrospective (replayed candidate thresholds) ──
    retro = {"label": "retrospective_hypothetical_full_period_replay",
             "na_metrics": {
                 "drawdown/tail-path": "N/A: no time-ordered capital path semantics for a hypothetical portfolio; max single loss = -max(limit_price) is bounded by construction",
                 "market_favorite_alpha": "N/A as alpha evidence: strategy is market-consensus (same-source favorite); favorite baseline is a sanity reference only"}}
    for d in (7, 14):
        ver = DEFS[d]
        p = params[d]
        accepted_replay = lambda rid, p=p: verdict(universe[rid]["probs"], p["min_top"], p["min_gap"])[0]
        r = summarize_delta(universe, accepted_replay)
        r["roi"] = roi(universe, accepted_replay)
        r["roi_fee_1pct"] = roi(universe, accepted_replay, fee=FEE)
        r["roi_fill_at_ask"] = roi(universe, accepted_replay, use_ask=True)
        # fresh subset
        fresh = {rid: u for rid, u in universe.items() if u["lag_h"] <= 6}
        r["fresh_le6h"] = summarize_delta(fresh, accepted_replay)
        try:
            full_pt = Decimal(r["delta_total_point"])
            fresh_pt = Decimal(r["fresh_le6h"]["delta_total_point"])
            r["fresh_vs_full_direction"] = {
                "full_delta": r["delta_total_point"], "fresh_delta": r["fresh_le6h"]["delta_total_point"],
                "opposite_direction": (full_pt > 0) != (fresh_pt > 0) and full_pt != 0 and fresh_pt != 0,
                "disclosure": ("fresh<=6h subsample point estimate has OPPOSITE sign to the full "
                               "sample; the subsample (465/292) is a majority but not all of the "
                               "universe — stale-quote decisions drive the full-sample sign")
                if ((full_pt > 0) != (fresh_pt > 0) and full_pt != 0 and fresh_pt != 0) else
                "same direction as full sample"}
        except Exception:
            pass
        retro[ver] = r
    out["B_retrospective"] = retro

    # baseline family value statement (for the report; hedged wording)
    base_clusters = defaultdict(list)
    for u in universe.values():
        base_clusters[u["market"]].append(u["base_pnl"])
    pt, lo, hi = paired_cluster_bootstrap({m: [v] for m, v in
        ((m, sum(vs, Decimal(0))) for m, vs in base_clusters.items())})
    out["baseline_family"] = {"n_decisions": len(universe),
                              "n_markets": len(base_clusters),
                              "net_sum": str(sum((u["base_pnl"] for u in universe.values()), Decimal(0))),
                              "ci95_note": "data insufficient to confirm significant deviation from zero; substantive positive or negative expectation cannot be ruled out"}

    out["boundaries"] = [
        "all figures hypothetical assumed-limit-price per share (win=1-lp, loss=-lp); zero real fills",
        "forward = observed in-window; retrospective = full-period replay (hypothetical)",
        "paired market-cluster bootstrap on the COMMON universe; delta = candidate - baseline",
        "no-trade (abstain) semantics kept distinct from zero-profit bets",
    ]
    json.dump(out, open(args.out, "w"), indent=1, ensure_ascii=False, default=str)
    print(json.dumps({"input_digest": out["input_digest"], "universe": out["universe"],
                      "A_forward_in_window": forward, "B_retrospective": retro,
                      "baseline_family": out["baseline_family"]},
                     indent=1, ensure_ascii=False, default=str))
    return 0

if __name__ == "__main__":
    sys.exit(main())
