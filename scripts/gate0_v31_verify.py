#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate 0 v3.1 — strict quote validation, snapshot-difference impact,
filtered-cohort direction & hypothetical P&L (READ-ONLY supplement).

Usage: python scripts/gate0_v31_verify.py --db <trader.db> --v3 <gate0-v3-matrix.json> --out supplement.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation

DEFS = {4: "1.1.1", 7: "1.2.0", 14: "1.3.0"}

def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def norm_probs(quotes):
    """Strict validation: every one of home/draw/away must have 0<bid<ask<1
    (strict bid<ask). Returns (probs|None, violations)."""
    need = {"home", "draw", "away"}
    seen = {}
    viol = []
    for q in quotes:
        o = q.get("outcome")
        try:
            bid, ask = Decimal(q["best_bid"]), Decimal(q["best_ask"])
        except (InvalidOperation, KeyError, TypeError):
            viol.append(f"{o}:missing_bid_ask"); continue
        if bid <= 0: viol.append(f"{o}:bid_le_0")
        if ask >= 1: viol.append(f"{o}:ask_ge_1")
        if bid >= ask: viol.append(f"{o}:bid_ge_ask")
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
    return (top >= min_top and gap >= min_gap, ordered[0], top, gap)

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--v3", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    v3 = json.load(open(args.v3))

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

    def row_snapshot_id(raw_id):
        """strategies rows before ~2026-09 reference an old id space that maps
        to market_snapshots via +100000 (verified: 379/379 old-space ids hit).
        Prefer the mapped id for old-space ids: small raw ids can collide with
        unrelated new-space snapshots (6 early rows), and the mapped snapshot
        is the decision-consistent one."""
        if raw_id is None:
            return None
        if raw_id < 100000 and (raw_id + 100000) in snaps:
            return raw_id + 100000
        if raw_id in snaps:
            return raw_id
        return None

    by_market = defaultdict(list)
    for s in snaps.values():
        by_market[s["market_id"]].append(s)

    rows4 = {}
    for r in conn.execute("SELECT * FROM strategies WHERE strategy_definition_id=4"):
        rows4[r["research_id"]] = dict(r)

    # ── A. strict validation over every snapshot used by the v3 PIT replay ──
    strict = {"snapshots_checked": 0, "strict_valid": 0, "violations": defaultdict(int),
              "opps_using_strict_invalid": 0}
    # recompute per-opportunity PIT snapshot (same rule as v3: latest <= research cutoff)
    daily_runs = [dict(r) for r in conn.execute(
        "SELECT * FROM research_runs WHERE id LIKE 'daily-%'")]
    pit_for = {}
    strict_fail_opps = []
    for run in daily_runs:
        cut = parse_dt(run["created_at"])
        cands = [s for s in by_market.get(run["market_id"], []) if parse_dt(s["captured_at"]) <= cut]
        snap = max(cands, key=lambda s: parse_dt(s["captured_at"])) if cands else None
        pit_for[run["id"]] = snap["id"] if snap else None
        if snap is None:
            continue
        strict["snapshots_checked"] += 1
        probs, viol = norm_probs(snap["quotes"])
        if viol:
            strict["strict_valid"] = strict["strict_valid"]
            for v in viol:
                strict["violations"][v] += 1
            strict_fail_opps.append(run["id"])
        else:
            strict["strict_valid"] += 1
    strict["opps_using_strict_invalid"] = len(strict_fail_opps)
    strict["invalid_opps_sample"] = strict_fail_opps[:10]
    strict["violations"] = dict(strict["violations"])

    # ── B. snapshot-difference impact on threshold verdicts ──
    flip4 = 0; same4 = 0; bmissing = 0
    flips = []
    for rid, row in rows4.items():
        run = conn.execute("SELECT created_at FROM research_runs WHERE id=?", (rid,)).fetchone()
        if run is None:
            continue
        sa = snaps.get(pit_for.get(rid) or -1)
        sb_id = row_snapshot_id(row["market_snapshot_id"])
        sb = snaps.get(sb_id) if sb_id is not None else None
        if sb is None:
            bmissing += 1
            continue
        pa, va = norm_probs(sa["quotes"]); pb, vb = norm_probs(sb["quotes"])
        if pa is None or pb is None:
            bmissing += 1
            continue
        ja, _, ta, ga = verdict(pa, params[4]["min_top"], params[4]["min_gap"])
        jb, _, tb, gb = verdict(pb, params[4]["min_top"], params[4]["min_gap"])
        if ja != jb:
            flip4 += 1
            flips.append({"research_id": rid, "snapA": sa["id"], "snapB": sb["id"],
                          "topA": str(ta), "gapA": str(ga), "topB": str(tb), "gapB": str(gb),
                          "verdictA": ja, "verdictB": jb})
        else:
            same4 += 1
    impact = {"def4_rows_compared": len(rows4), "verdict_same": same4,
              "verdict_flipped": flip4, "snapB_missing_or_invalid": bmissing,
              "flip_details": flips[:20]}

    # ── C. filtered cohorts: actual direction + hypothetical P&L from baseline row ──
    res = {r["market_id"]: r["winning_outcome"] for r in conn.execute(
        "SELECT market_id, winning_outcome FROM market_resolutions")}
    proofs = {}
    for ver, d in (("1.2.0", 7), ("1.3.0", 14)):
        items = []
        for it in v3["filtered_cohort_proofs"][ver]["items"]:
            rid = it["research_id"]
            b = rows4.get(rid)
            if b is None:
                items.append({**it, "baseline_row": False})
                continue
            pl = json.loads(b["payload_json"])
            covered = pl.get("covered_outcomes") or []
            side = pl.get("side")
            lp = Decimal(str(pl.get("limit_price")))
            wo = res.get(b["market_id"])
            if wo is None:
                pnl = None; outcome = "unresolved"
            else:
                win = wo in covered
                pnl = (Decimal(1) - lp) if win else -lp
                outcome = "win" if win else "loss"
            # robustness: verdict under baseline row's own snapshot for this def
            sb_id = row_snapshot_id(b["market_snapshot_id"])
            sb = snaps.get(sb_id) if sb_id is not None else None
            robust = None
            if sb is not None:
                pb, vb = norm_probs(sb["quotes"])
                if pb is not None:
                    j, _, _, _ = verdict(pb, params[d]["min_top"], params[d]["min_gap"])
                    robust = {"verdict_under_row_snapshot": "reject" if not j else "accept",
                              "agree_with_pit": (not j) == (it["reject_reasons"] == ["threshold"] or not it.get("reject_reasons"))}
            items.append({**it, "baseline_row": True, "side": side,
                          "covered_outcomes": covered, "limit_price": str(lp),
                          "winning_outcome": wo, "hypothetical_result": outcome,
                          "hypothetical_net_per_share": str(pnl) if pnl is not None else None,
                          "row_snapshot_robustness": robust})
        # cluster + sum
        resolved = [i for i in items if i.get("hypothetical_net_per_share") is not None]
        proofs[ver] = {
            "count": len(items), "items": items,
            "resolved_n": len(resolved),
            "wins": sum(1 for i in resolved if i["hypothetical_result"] == "win"),
            "losses": sum(1 for i in resolved if i["hypothetical_result"] == "loss"),
            "net_per_share_sum": str(sum((Decimal(i["hypothetical_net_per_share"]) for i in resolved), Decimal(0))),
            "distinct_markets": len({i["market"] for i in items}),
        }

    out = {
        "generated": datetime.now().isoformat(),
        "A_strict_quote_validation": strict,
        "B_snapshot_difference_impact": impact,
        "C_filtered_cohort_direction_pnl": proofs,
        "notes": [
            "strict rule: home/draw/away each need 0<bid<ask<1 (strict bid<ask)",
            "hypothetical net per share: win=1-limit_price, loss=-limit_price, from baseline row payload (actual recorded direction/side/covered)",
            "freshness stratification retained from v3 (T24 352 stale >6h)",
        ],
    }
    json.dump(out, open(args.out, "w"), indent=1, ensure_ascii=False, default=str)
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    return 0

if __name__ == "__main__":
    sys.exit(main())
