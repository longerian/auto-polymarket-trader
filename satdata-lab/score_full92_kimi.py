#!/usr/bin/env python3
"""Score the true-Kimi full-92 cohort (#422): pilot-kimi 20 + full97-20261019T131751Z 72.

The 10/19 run manifest carries 60 records; the remaining 12 records' metadata
(A baseline + market mid + outcome) is identical to the 10/16 manifest (same
72-market cohort), so we merge by market_id. All 92 B predictions are Kimi.
Outputs scores.json + per_match.json into the 10/19 run dir.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs/satdata-lab"
PILOT_MAN = RUNS / "pilot-20261016T074409Z/manifest.json"   # pilot records (A baseline) live here
NEW = RUNS / "full97-20261019T131751Z"
OLD_MAN = RUNS / "full97-kimi-20261016T113800Z/manifest.json"  # same 72-market cohort metadata


def brier(p, o):
    return sum((p[k] - (1.0 if k == o else 0.0)) ** 2 for k in ("home", "draw", "away"))


def ttest_paired(diffs):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from score_full92 import ttest_paired as tp
    return tp(diffs)


def agg(rows, key):
    n = len(rows)
    return {
        "brier": round(sum(r[f"{key}_brier"] for r in rows) / n, 4),
        "logloss": round(sum(r[f"{key}_ll"] for r in rows) / n, 4),
        "hit": round(sum(r[f"{key}_pick"] == r["outcome"] for r in rows) / n, 4),
    }


def calib(rows, key, edges=(0.15, 0.30, 0.45, 0.60, 0.75)):
    sys.path.insert(0, str(Path(__file__).parent))
    from score_full92 import calib as c
    return c(rows, key, edges)


def logloss(p, o):
    return -math.log(min(max(p[o], 1e-9), 1 - 1e-9))


def main():
    pilot_man = json.loads(PILOT_MAN.read_text())
    new_man = json.loads((NEW / "manifest.json").read_text())
    old_man = json.loads(OLD_MAN.read_text())
    old_by_id = {r["market_id"]: r for r in old_man["records"]}
    new_by_id = {r["market_id"]: r for r in new_man["records"]}
    merged = []
    for mid in sorted(new_by_id.keys() | old_by_id.keys()):
        merged.append(new_by_id.get(mid) or old_by_id[mid])
    assert len(merged) == 72, len(merged)
    preds = {p.stem for p in (NEW / "predictions").glob("*.json")}
    missing = [r["market_id"] for r in merged if r["market_id"] not in preds]
    assert not missing, f"missing predictions: {missing}"

    rows = []
    groups = []
    for src, man, pdir, tag in ((PILOT_MAN, pilot_man, RUNS / "pilot-kimi-20261016T112900Z/predictions", "b_kimi_pilot"),
                                 (None, {"records": merged}, NEW / "predictions", "b_kimi_full72")):
        for rec in man["records"]:
            mid = rec["market_id"]
            pred = json.loads((pdir / f"{mid}.json").read_text())
            b = {k: float(v) for k, v in pred["forecast_probabilities"].items()}
            a = {k: float(v) for k, v in rec["a_p_raw"].items()}
            m = {k: float(v) for k, v in rec["market_q_mid"].items()}
            o = rec["outcome"]
            rows.append({
                "market_id": mid, "league": rec["league"], "match": rec["match"],
                "outcome": o, "b_group_model": tag,
                "a": a, "m": m, "b": b,
                "a_brier": brier(a, o), "a_ll": logloss(a, o),
                "m_brier": brier(m, o), "m_ll": logloss(m, o),
                "b_brier": brier(b, o), "b_ll": logloss(b, o),
                "a_pick": max(a, key=a.get), "m_pick": max(m, key=m.get),
                "b_pick": max(b, key=b.get),
            })
            groups.append(tag)
    n = len(rows)
    assert n == 92, n

    d_ba = [r["b_brier"] - r["a_brier"] for r in rows]
    d_bm = [r["b_brier"] - r["m_brier"] for r in rows]
    d_am = [r["a_brier"] - r["m_brier"] for r in rows]
    mean_ba, t_ba, p_ba = ttest_paired(d_ba)
    mean_bm, t_bm, p_bm = ttest_paired(d_bm)
    mean_am, t_am, p_am = ttest_paired(d_am)

    pilot_rows = [r for r in rows if r["b_group_model"] == "b_kimi_pilot"]
    full72_rows = [r for r in rows if r["b_group_model"] == "b_kimi_full72"]

    scores = {
        "run_id": "full97-20261019T131751Z (kimi rerun of 10/16 glm-fallback cohort)",
        "n_total": n,
        "cohort": "ledger-verified A-baseline golden set (92)",
        "b_group_model": "kimi/kimi-for-coding for all 92 (10/16 glm fallback superseded)",
        "a": agg(rows, "a"), "market": agg(rows, "m"), "b_kimi92": agg(rows, "b"),
        "b_kimi_pilot20": agg(pilot_rows, "b"),
        "b_kimi_full72": agg(full72_rows, "b"),
        "a_on_full72": agg(full72_rows, "a"), "market_on_full72": agg(full72_rows, "m"),
        "paired": {
            "b_minus_a": {"mean": round(mean_ba, 4), "t": round(t_ba, 3), "p_two_sided": round(p_ba, 5),
                          "wins_b_better": sum(1 for d in d_ba if d < 0), "ties": sum(1 for d in d_ba if d == 0)},
            "b_minus_market": {"mean": round(mean_bm, 4), "t": round(t_bm, 3), "p_two_sided": round(p_bm, 5)},
            "a_minus_market": {"mean": round(mean_am, 4), "t": round(t_am, 3), "p_two_sided": round(p_am, 5)},
        },
        "calibration": {
            "a_p_outcome": calib(rows, "a"),
            "b_kimi_p_outcome": calib(rows, "b"),
            "market_p_outcome": calib(rows, "m"),
        },
    }
    (NEW / "per_match.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    (NEW / "scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1))
    print(json.dumps(scores, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
