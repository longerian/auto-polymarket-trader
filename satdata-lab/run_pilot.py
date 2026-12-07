#!/usr/bin/env python3
"""satdata-lab step 4: pilot backtest runner.

1. Build the pilot cohort: settled T24 golden-set matches WITH an A-group
   probability baseline (forecast_ledger p_raw settled) — this reproduces the
   #422 "golden 97" intersection — stratified sample of 20 by league.
2. Render market-blind B-group prompts (inject_template.render_prompt).
3. Prediction stage: if OPENAI-compatible credentials work, call the model
   (same family as the A-group producer); otherwise predictions are produced
   by the operator session model and supplied via --predictions file
   ({market_id: {home,draw,away}}). Nothing is fetched from betting markets.
4. Persist everything under runs/satdata-lab/<RUN_ID>/.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APOL = REPO.parent / "auto-polymarket-trader"
OUT = REPO / "satdata-lab/outputs"
RUNS = REPO / "runs/satdata-lab"

sys.path.insert(0, str(REPO / "satdata-lab"))
from inject_template import render_prompt  # noqa: E402

PILOT_N = 20
SEED = 422


def load_baseline(golden: list[dict]) -> list[dict]:
    led = sqlite3.connect(APOL / "data/strategy-v2/ledgers.db")
    led.row_factory = sqlite3.Row
    by_mid = {r["market_id"]: r for r in led.execute(
        "SELECT market_id, p_raw, q_mid, best_bid, best_ask, outcome, "
        "brier_score, log_loss, market_brier_score, market_log_loss, settled_at "
        "FROM forecast_ledger WHERE settled_at IS NOT NULL")}
    out = []
    for rec in golden:
        b = by_mid.get(rec["market_id"])
        if not b:
            continue
        out.append({
            **rec,
            "a_p_raw": json.loads(b["p_raw"]),
            "market_q_mid": json.loads(b["q_mid"]),
            "a_brier": float(b["brier_score"]), "a_logloss": float(b["log_loss"]),
            "m_brier": float(b["market_brier_score"]), "m_logloss": float(b["market_log_loss"]),
        })
    return out


def stratified(cohort: list[dict], n: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    by_lg: dict[str, list[dict]] = {}
    for c in cohort:
        by_lg.setdefault(c["league"], []).append(c)
    for lg in by_lg:
        rng.shuffle(by_lg[lg])
    picked: list[dict] = []
    leagues = sorted(by_lg)
    while len(picked) < n:
        progressed = False
        for lg in leagues:
            if by_lg[lg] and len(picked) < n:
                picked.append(by_lg[lg].pop())
                progressed = True
        if not progressed:
            break
    return picked


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", type=Path, help="JSON {market_id: {home,draw,away}} (session-model mode)")
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()

    run_id = args.run_id or datetime.now(timezone.utc).strftime("pilot-%Y%m%dT%H%M%SZ")
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    golden = json.loads((OUT / "golden_set.json").read_text())
    cohort = load_baseline(golden)
    pilot = stratified(cohort, PILOT_N, SEED)

    manifest = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cohort_with_a_baseline": len(cohort),
        "pilot_n": len(pilot),
        "seed": SEED,
        "selection": "stratified round-robin by league",
        "b_group_model": "session model (glm-5.2) — Kimi coding quota exhausted; documented deviation",
        "records": [],
    }
    for rec in pilot:
        snap = json.loads((OUT / "pit_snapshots" / f"{rec['market_id']}.json").read_text())
        prompt = render_prompt(snap)
        (run_dir / f"{rec['market_id']}.prompt.txt").write_text(prompt)
        manifest["records"].append({
            "market_id": rec["market_id"], "league": rec["league"],
            "match": f"{rec['home_market_name']} vs {rec['away_market_name']}",
            "kickoff_at": rec["kickoff_at"], "outcome": rec["winning_outcome"],
            "a_p_raw": rec["a_p_raw"], "market_q_mid": rec["market_q_mid"],
        })
    (run_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    print(f"pilot run {run_id}: {len(pilot)} matches, prompts in {run_dir}")
    if not args.predictions:
        print("next: fill predictions via --predictions {market_id:{home,draw,away}}")


if __name__ == "__main__":
    main()
