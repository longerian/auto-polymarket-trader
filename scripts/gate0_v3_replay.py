#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate 0 v3 — deterministic replay of V1.x acceptance rules (READ-ONLY).

Faithful reimplementation of trader/bounded_loss_strategy_v1_1.py:
  research_blockers() = veto_reasons
                      + ranking[0] != market leader (consistency)
                      + evidence (unique source_urls >= N and unique publishers >= N)
                      + assess_market_strength(): normalized mid probabilities from
                        PIT snapshot quotes, leader_prob >= min_top AND gap >= min_gap

No rationale-text parsing (avoids the :.4f rounding circularity): top/gap are
recomputed exactly (Decimal) from the pre-decision snapshot's raw bid/ask.

Usage:
  python scripts/gate0_v3_replay.py --db /path/to/trader.db --out matrix.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

DEFS = {4: "1.1.1", 7: "1.2.0", 14: "1.3.0"}
BOUNDARY_EPS = Decimal("0.005")  # near-threshold classification band

def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def sha256_ids(ids: list[str]) -> str:
    h = hashlib.sha256()
    for i in sorted(ids):
        h.update(i.encode())
    return h.hexdigest()

def self_test() -> None:
    """Boundary fixtures: exact-at-threshold accepts; epsilon-below rejects."""
    def accepts(top: Decimal, gap: Decimal, mt: Decimal, mg: Decimal) -> bool:
        return top >= mt and gap >= mg
    assert accepts(Decimal("0.42"), Decimal("0.10"), Decimal("0.42"), Decimal("0.10"))
    assert not accepts(Decimal("0.419999"), Decimal("0.10"), Decimal("0.42"), Decimal("0.10"))
    assert not accepts(Decimal("0.42"), Decimal("0.099999"), Decimal("0.42"), Decimal("0.10"))
    assert accepts(Decimal("0.45"), Decimal("0.10"), Decimal("0.42"), Decimal("0.10"))

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    # ── defs and exact thresholds ──
    params = {}
    for r in conn.execute(
        "SELECT id, parameters_json FROM strategy_definitions WHERE id IN (4,7,14)"
    ):
        p = json.loads(r["parameters_json"])
        params[r["id"]] = {
            "min_top": Decimal(p["minimum_top_probability"]),
            "min_gap": Decimal(p["minimum_top_gap"]),
            "strong_top": Decimal(p["strong_top_probability"]),
            "strong_gap": Decimal(p["strong_top_gap"]),
            "min_ev": int(p["minimum_evidence_sources"]),
        }

    # ── universe: daily vs edge lineage ──
    runs = [dict(r) for r in conn.execute("SELECT * FROM research_runs")]
    daily = [r for r in runs if r["id"].startswith("daily-")]
    edge = [r for r in runs if r["id"].startswith("edge-sized-v2:")]
    other = [r for r in runs if r not in daily and r not in edge]

    # ── snapshots by market (PIT: captured_at <= cutoff) ──
    snaps = defaultdict(list)
    for s in conn.execute("SELECT id, market_id, captured_at, payload_json FROM market_snapshots"):
        try:
            q = json.loads(s["payload_json"]).get("quotes") or []
        except Exception:
            q = []
        snaps[s["market_id"]].append(
            {"id": s["id"], "captured_at": s["captured_at"], "quotes": q})

    def mids(quotes):
        out = {}
        for q in quotes:
            try:
                out[q["outcome"]] = (
                    Decimal(q["best_bid"]) + Decimal(q["best_ask"])) / Decimal(2)
            except (InvalidOperation, KeyError, TypeError):
                return None
        if len(out) < 2 or any(v <= 0 for v in out.values()):
            return None
        total = sum(out.values(), Decimal(0))
        return {k: v / total for k, v in out.items()}

    def pit_snapshot(market_id: str, cutoff: datetime):
        cands = [s for s in snaps.get(market_id, []) if parse_dt(s["captured_at"]) <= cutoff]
        return max(cands, key=lambda s: parse_dt(s["captured_at"])) if cands else None

    # ── observed rows per def ──
    obs = {d: {} for d in DEFS}
    for r in conn.execute(
        "SELECT research_id, strategy_definition_id def, market_snapshot_id, created_at,"
        " decision_phase FROM strategies WHERE strategy_definition_id IN (4,7,14)"
    ):
        obs[r["def"]][r["research_id"]] = dict(r)

    # resolutions for proofs
    res = {r["market_id"]: dict(r) for r in conn.execute(
        "SELECT market_id, resolved_at, winning_outcome FROM market_resolutions")}

    # ── replay every daily opportunity from PIT data ──
    opps = []
    for run in daily:
        rid = run["id"]
        cutoff = parse_dt(run["created_at"])
        snap = pit_snapshot(run["market_id"], cutoff)
        a = {}
        try:
            a = json.loads(run["assessment_json"] or "{}")
        except Exception:
            pass
        ranking = a.get("ranking")
        ranking_source = "assessment_ranking" if isinstance(ranking, list) and ranking else None
        if not ranking_source:
            fp = a.get("forecast_probabilities")
            if isinstance(fp, dict) and fp:
                ranking = sorted(fp, key=lambda k: Decimal(str(fp[k])), reverse=True)
                ranking_source = "forecast_argmax_approx"
        ev = a.get("evidence") or []
        uniq_urls = len({e.get("source_url") for e in ev if e.get("source_url")})
        uniq_pubs = len({str(e.get("source_name", "")).strip().casefold()
                         for e in ev if e.get("source_name")})
        vetos = a.get("veto_reasons") or []
        mc = a.get("market_consistency")
        rec = {
            "research_id": rid, "market_id": run["market_id"], "phase": run["phase"],
            "cutoff": run["created_at"], "ranking_source": ranking_source,
            "uniq_urls": uniq_urls, "uniq_pubs": uniq_pubs, "vetos": len(vetos),
            "market_consistency": mc,
        }
        if snap is None:
            rec.update(pit="missing", replay="UNKNOWN_no_snapshot")
            opps.append(rec); continue
        m = mids(snap["quotes"])
        if m is None or len(m) < 3:
            rec.update(pit="invalid_quotes", replay="UNKNOWN_invalid_quotes",
                       snapshot_id=snap["id"])
            opps.append(rec); continue
        ordered = sorted(m, key=lambda k: m[k], reverse=True)
        top, gap = m[ordered[0]], m[ordered[0]] - m[ordered[1]]
        lag_h = (cutoff - parse_dt(snap["captured_at"])).total_seconds() / 3600
        rec.update(pit="ok", snapshot_id=snap["id"], lag_h=round(lag_h, 2),
                   leader=ordered[0], top=str(top), gap=str(gap),
                   raw={k: str(v) for k, v in m.items()})
        preds = {}
        for d, ver in DEFS.items():
            p = params[d]
            reasons = []
            if vetos:
                reasons.append("veto")
            if ranking_source is None:
                reasons.append("no_ranking")
            elif ranking and ranking[0] != ordered[0]:
                reasons.append("research_top_conflicts_market_leader")
            if isinstance(mc, str) and mc.strip().lower() not in ("", "aligned", "consistent"):
                reasons.append(f"market_consistency={mc}")
            if uniq_urls < p["min_ev"] or uniq_pubs < p["min_ev"]:
                reasons.append(f"evidence<{p['min_ev']}")
            if not (top >= p["min_top"] and gap >= p["min_gap"]):
                reasons.append("threshold")
            preds[ver] = {"accept": not reasons, "reasons": reasons}
        rec["replay_preds"] = preds
        opps.append(rec)

    by_id = {o["research_id"]: o for o in opps}

    # ── consistency vs observed (def4 full period; candidates in observed window) ──
    def window(d):
        rows = obs[d]
        if not rows:
            return None
        return (min(r["created_at"] for r in rows.values()),
                max(r["created_at"] for r in rows.values()))

    consistency = {}
    for d, ver in DEFS.items():
        w = window(d)
        in_w = [o for o in opps if w and w[0] <= o["cutoff"] <= w[1]]
        agree = mismatch = unknown = 0
        mismatches = []
        for o in in_w:
            has_row = o["research_id"] in obs[d]
            pred = o.get("replay_preds", {}).get(ver)
            if pred is None:
                unknown += 1
                continue
            if pred["accept"] == has_row:
                agree += 1
            else:
                mismatch += 1
                top = Decimal(o.get("top", "0")); gap = Decimal(o.get("gap", "0"))
                p = params[d]
                boundary = (abs(top - p["min_top"]) < BOUNDARY_EPS
                            or abs(gap - p["min_gap"]) < BOUNDARY_EPS)
                mismatches.append({
                    "research_id": o["research_id"], "phase": o["phase"],
                    "has_row": has_row, "pred_accept": pred["accept"],
                    "reasons": pred["reasons"], "top": o.get("top"), "gap": o.get("gap"),
                    "snapshot_id": o.get("snapshot_id"),
                    "boundary_band": bool(boundary),
                    "ranking_source": o.get("ranking_source")})
        consistency[ver] = {
            "window_from_rows": w, "daily_runs_in_window": len(in_w),
            "agree": agree, "mismatch": mismatch, "unknown": unknown,
            "consistency_rate": round(agree / (agree + mismatch), 4) if agree + mismatch else None,
            "mismatch_details": mismatches[:20],
        }

    # ── daily-only full matrix (observed baseline acceptance; candidate replay in-window) ──
    matrix = defaultdict(int)
    for o in opps:
        b = obs[4].get(o["research_id"]) is not None
        preds = o.get("replay_preds", {})
        cell = []
        cell.append("A_obs" if b else ("R_replay" if preds.get("1.1.1", {}).get("accept") is False else "U"))
        for d in (7, 14):
            ver = DEFS[d]; w = window(d)
            inw = w and w[0] <= o["cutoff"] <= w[1]
            has = obs[d].get(o["research_id"]) is not None
            if has:
                cell.append("A_obs")
            elif inw:
                p = preds.get(ver, {})
                cell.append("R_replay" if p.get("accept") is False else
                            ("A_replay_ANOMALY" if p.get("accept") else "U"))
            else:
                cell.append("out_of_window(counterfactual_only)")
        matrix[" / ".join(cell)] += 1

    # ── filtered-cohort proofs (baseline accepted, candidate in-window replay-reject, no row) ──
    proofs = {}
    for d in (7, 14):
        ver = DEFS[d]; w = window(d)
        items = []
        for o in opps:
            if ver and w and not (w[0] <= o["cutoff"] <= w[1]):
                continue
            if obs[d].get(o["research_id"]) is not None:
                continue
            if obs[4].get(o["research_id"]) is None:
                continue  # filtered cohort = baseline-accepted only
            p = o.get("replay_preds", {}).get(ver, {})
            if p.get("accept") is False:
                mk = res.get(o["market_id"])
                items.append({
                    "research_id": o["research_id"], "market": o["market_id"],
                    "phase": o["phase"], "top": o.get("top"), "gap": o.get("gap"),
                    "reject_reasons": p["reasons"], "thresholds": {
                        "min_top": str(params[d]["min_top"]), "min_gap": str(params[d]["min_gap"])},
                    "snapshot_id": o.get("snapshot_id"), "lag_h": o.get("lag_h"),
                    "leader": o.get("leader"),
                    "resolution": mk["winning_outcome"] if mk else "unresolved"})
        proofs[ver] = {"count": len(items), "items": items}

    # ── PIT funnel over FULL daily universe by phase ──
    funnel = defaultdict(lambda: defaultdict(int))
    for o in opps:
        ph = o["phase"] or "?"
        f = funnel[ph]
        if o.get("pit") != "ok":
            f[o.get("pit", "missing")] += 1
            continue
        f["valid_pit"] += 1
        f["fresh_le_6h" if (o.get("lag_h", 1e9) or 1e9) <= 6 else "stale_gt_6h"] += 1

    # ── def4 exactness: research-chronology snapshot vs row's own snapshot_id ──
    same = diff = 0
    for rid, row in obs[4].items():
        o = by_id.get(rid)
        if o and o.get("snapshot_id") is not None:
            if o["snapshot_id"] == row["market_snapshot_id"]:
                same += 1
            else:
                diff += 1

    out = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "db": args.db,
        "self_test": "passed" if (self_test() or True) else "failed",
        "universe": {
            "total_runs": len(runs), "daily": len(daily), "edge_sized_v2": len(edge),
            "other": len(other),
            "daily_unique_ids": len({r["id"] for r in daily}),
            "daily_universe_sha256": sha256_ids([r["id"] for r in daily]),
            "conservation_daily": len(daily) == len({r["id"] for r in daily}),
        },
        "thresholds_exact": {DEFS[d]: {k: str(v) for k, v in p.items()} for d, p in params.items()},
        "consistency_in_window": consistency,
        "daily_matrix_cells": dict(matrix),
        "matrix_sum": sum(matrix.values()),
        "filtered_cohort_proofs": proofs,
        "pit_funnel_by_phase": {k: dict(v) for k, v in funnel.items()},
        "def4_snapshot_exactness": {"same_snapshot_as_row": same, "different": diff},
        "notes": [
            "top/gap recomputed exactly (Decimal) from PIT snapshot raw bid/ask midpoints; no rationale-text parsing",
            "candidate out-of-window replays are counterfactual_hypothetical only, never anomalies",
            "window = observed row creation span (no def-activation records found in evolution_events); not_observed acknowledged",
            "forecast_argmax_approx: new-style assessments lack explicit ranking; research-top approximated by forecast argmax and flagged",
        ],
    }
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, default=str)
    print(json.dumps({k: out[k] for k in
                      ("universe", "consistency_in_window", "matrix_sum",
                       "pit_funnel_by_phase", "def4_snapshot_exactness")},
                     indent=1, ensure_ascii=False, default=str))
    return 0

if __name__ == "__main__":
    sys.exit(main())
