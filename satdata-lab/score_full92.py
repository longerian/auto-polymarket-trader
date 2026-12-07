#!/usr/bin/env python3
"""Score full-92 (pilot-kimi 20 + full97 run 72): A vs B vs market.

B-group is mixed-model: 20 kimi + 72 glm-5.2 (kimi quota exhausted mid-run;
documented deviation). Also reports the B-kimi-only pilot subset metrics.
Outputs scores.json (aggregates, paired t-test, calibration buckets),
per_match.json (all 92).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs/satdata-lab"
PILOT = RUNS / "pilot-kimi-20261016T112900Z"
FULL = RUNS / "full97-kimi-20261016T113800Z"


def brier(p, o):
    return sum((p[k] - (1.0 if k == o else 0.0)) ** 2 for k in ("home", "draw", "away"))


def logloss(p, o):
    return -math.log(min(max(p[o], 1e-9), 1 - 1e-9))


def ttest_paired(diffs):
    n = len(diffs)
    mean = sum(diffs) / n
    if n < 2:
        return mean, 0.0, float("nan")
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    sd = math.sqrt(var)
    if sd == 0:
        return mean, float("inf"), 0.0 if mean != 0 else 1.0
    t = mean / (sd / math.sqrt(n))
    # two-sided p from t distribution via regularized incomplete beta (df=n-1)
    df = n - 1
    x = df / (df + t * t)
    p = _betainc(df / 2.0, 0.5, x)  # = P(|T|>=|t|) two-sided
    return mean, t, p


def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 200, 3e-12, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def _betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    bt = math.exp(lbeta + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1 - x) / b


def agg(rows, key):
    n = len(rows)
    return {
        "brier": round(sum(r[f"{key}_brier"] for r in rows) / n, 4),
        "logloss": round(sum(r[f"{key}_ll"] for r in rows) / n, 4),
        "hit": round(sum(r[f"{key}_pick"] == r["outcome"] for r in rows) / n, 4),
    }


def calib(rows, key, edges=(0.15, 0.30, 0.45, 0.60, 0.75)):
    # proper multi-class calibration: all (match, class) forecast pairs
    pairs = [(r[key][k], 1.0 if r["outcome"] == k else 0.0) for r in rows for k in ("home", "draw", "away")]
    buckets = []
    lo = 0.0
    for hi in list(edges) + [1.01]:
        sel = [(p, y) for p, y in pairs if lo <= p < hi]
        if sel:
            buckets.append({"range": [round(lo, 2), round(hi, 2)], "n": len(sel),
                            "avg_pred": round(sum(p for p, _ in sel) / len(sel), 4),
                            "emp_freq": round(sum(y for _, y in sel) / len(sel), 4)})
        lo = hi
    return buckets


def main():
    pilot_man = json.loads((RUNS / "pilot-20261016T074409Z" / "manifest.json").read_text())  # records live in baseline run manifest
    full_man = json.loads((FULL / "manifest.json").read_text())
    rows = []
    for src, man, pdir, tag in ((PILOT, pilot_man, PILOT / "predictions", "b_kimi"),
                                 (FULL, full_man, FULL / "predictions", "b_glm")):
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
    n = len(rows)
    pilot_rows = [r for r in rows if r["b_group_model"] == "b_kimi"]
    glm_rows = [r for r in rows if r["b_group_model"] == "b_glm"]

    d_ba = [r["b_brier"] - r["a_brier"] for r in rows]
    d_bm = [r["b_brier"] - r["m_brier"] for r in rows]
    d_am = [r["a_brier"] - r["m_brier"] for r in rows]
    mean_ba, t_ba, p_ba = ttest_paired(d_ba)
    mean_bm, t_bm, p_bm = ttest_paired(d_bm)
    mean_am, t_am, p_am = ttest_paired(d_am)

    scores = {
        "n_total": n,
        "cohort": "ledger-verified A-baseline golden set (92 = #422's '97' minus 5 without settled p_raw baseline)",
        "b_group_models": {"pilot_20": "kimi/kimi-for-coding", "full72": "glm-5.2 session model (quota fallback; documented deviation)"},
        "a": agg(rows, "a"), "market": agg(rows, "m"), "b": agg(rows, "b"),
        "b_kimi_pilot20": agg(pilot_rows, "b"),
        "b_glm_full72": agg(glm_rows, "b"),
        "a_on_glm72": agg(glm_rows, "a"), "market_on_glm72": agg(glm_rows, "m"),
        "paired": {
            "b_minus_a": {"mean": round(mean_ba, 4), "t": round(t_ba, 3), "p_two_sided": round(p_ba, 5),
                          "wins_b_better": sum(1 for d in d_ba if d < 0), "ties": sum(1 for d in d_ba if d == 0)},
            "b_minus_market": {"mean": round(mean_bm, 4), "t": round(t_bm, 3), "p_two_sided": round(p_bm, 5)},
            "a_minus_market": {"mean": round(mean_am, 4), "t": round(t_am, 3), "p_two_sided": round(p_am, 5)},
        },
        "calibration": {
            "a_p_outcome": calib(rows, "a"),
            "b_p_outcome": calib(rows, "b"),
            "market_p_outcome": calib(rows, "m"),
        },
    }
    out = FULL
    (out / "per_match.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    (out / "scores.json").write_text(json.dumps(scores, indent=1))
    print(json.dumps(scores, indent=1))


if __name__ == "__main__":
    main()
