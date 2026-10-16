#!/usr/bin/env python3
"""satdata-lab step 5: score A-group vs B-group vs market-implied on the pilot.

Metrics (forecast-ledger口径): Brier (3-outcome summed, lower better),
LogLoss on winning outcome, top-pick hit rate. A = forecast_ledger p_raw
(当时真实研究产物), Market = q_mid (mid prices, overround NOT renormalized,
same as ledger). B = predictions_b.json.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs/satdata-lab"


def brier(p: dict[str, float], outcome: str) -> float:
    return sum((p.get(k, 0.0) - (1.0 if k == outcome else 0.0)) ** 2 for k in ("home", "draw", "away"))


def logloss(p: dict[str, float], outcome: str) -> float:
    q = min(max(p.get(outcome, 1e-9), 1e-9), 1 - 1e-9)
    return -math.log(q)


def main() -> None:
    run_dir = Path(sys.argv[1])
    manifest = json.loads((run_dir / "manifest.json").read_text())
    preds = json.loads((run_dir / "predictions_b.json").read_text())["predictions"]

    rows = []
    for rec in manifest["records"]:
        mid = rec["market_id"]
        outcome = rec["outcome"]
        a = {k: float(v) for k, v in rec["a_p_raw"].items()}
        m = {k: float(v) for k, v in rec["market_q_mid"].items()}
        b = {k: float(v) for k, v in preds[mid].items()}
        rows.append({
            "market_id": mid, "league": rec["league"], "match": rec["match"],
            "outcome": outcome,
            "a": a, "m": m, "b": b,
            "a_brier": brier(a, outcome), "a_ll": logloss(a, outcome),
            "m_brier": brier(m, outcome), "m_ll": logloss(m, outcome),
            "b_brier": brier(b, outcome), "b_ll": logloss(b, outcome),
            "a_pick": max(a, key=a.get), "m_pick": max(m, key=m.get), "b_pick": max(b, key=b.get),
        })

    n = len(rows)
    agg = {
        "n": n,
        "a": {"brier": sum(r["a_brier"] for r in rows) / n,
               "logloss": sum(r["a_ll"] for r in rows) / n,
               "hit": sum(r["a_pick"] == r["outcome"] for r in rows) / n},
        "market": {"brier": sum(r["m_brier"] for r in rows) / n,
                    "logloss": sum(r["m_ll"] for r in rows) / n,
                    "hit": sum(r["m_pick"] == r["outcome"] for r in rows) / n},
        "b": {"brier": sum(r["b_brier"] for r in rows) / n,
               "logloss": sum(r["b_ll"] for r in rows) / n,
               "hit": sum(r["b_pick"] == r["outcome"] for r in rows) / n},
    }
    for grp in ("a", "market", "b"):
        for k in agg[grp]:
            agg[grp][k] = round(agg[grp][k], 4)
    # paired B-vs-A brier deltas
    agg["b_minus_a_brier_mean"] = round(sum(r["b_brier"] - r["a_brier"] for r in rows) / n, 4)
    agg["b_minus_m_brier_mean"] = round(sum(r["b_brier"] - r["m_brier"] for r in rows) / n, 4)

    (run_dir / "per_match.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    (run_dir / "scores.json").write_text(json.dumps(agg, indent=1))

    print(f"{'match':<46}{'out':<5}{'A_brier':>8}{'M_brier':>8}{'B_brier':>8}  {'B_ll':>7} picks A/M/B")
    for r in rows:
        print(f"{r['match'][:44]:<46}{r['outcome']:<5}{r['a_brier']:>8.3f}{r['m_brier']:>8.3f}"
              f"{r['b_brier']:>8.3f}  {r['b_ll']:>7.3f}  {r['a_pick']}/{r['m_pick']}/{r['b_pick']}")
    print(json.dumps(agg, indent=1))


if __name__ == "__main__":
    main()
