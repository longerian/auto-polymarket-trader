#!/usr/bin/env python3
"""Extract frozen pre-match evidence from settled T24 research runs.

Produces two files:
  backfill_tasks.jsonl  - one line per market: question/teams/kickoff + frozen
                          evidence (claims + sources). NO outcome info.
  backfill_outcomes.json - market_id -> winning_outcome, used ONLY by the
                          scorer at evaluation time. The probability estimator
                          must never read this file.
"""
import json
import sqlite3
from pathlib import Path

DB = "/home/longerian/Documents/gepa-lab-data/trader-snapshot.db"
OUT_DIR = Path("/home/longerian/Documents/wt-gepa-lab/gepa_lab/backfill")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

    settled = {
        r["market_id"]: r["winning_outcome"]
        for r in con.execute(
            "SELECT market_id, winning_outcome FROM strategy_results "
            "WHERE execution_status='paper_settled' AND winning_outcome IS NOT NULL"
        )
    }

    # latest T24 research per market
    research = {}
    for r in con.execute(
        "SELECT market_id, created_at, assessment_json FROM research_runs "
        "WHERE phase='T24' ORDER BY created_at"
    ):
        research[r["market_id"]] = r

    # market metadata (question/teams) from earliest snapshot
    meta = {}
    for r in con.execute(
        "SELECT market_id, captured_at, payload_json FROM market_snapshots ORDER BY captured_at"
    ):
        if r["market_id"] in meta:
            continue
        try:
            d = json.loads(r["payload_json"])
        except ValueError:
            continue
        meta[r["market_id"]] = {
            "question": d.get("question"),
            "home_team": d.get("home_team"),
            "away_team": d.get("away_team"),
            "competition": d.get("competition"),
            "kickoff_at": d.get("kickoff_at"),
        }

    tasks, outcomes = [], {}
    skipped_no_evidence = 0
    for mid, win in settled.items():
        r = research.get(mid)
        if not r:
            continue
        try:
            a = json.loads(r["assessment_json"])
        except ValueError:
            continue
        if "forecast_probabilities" in a:
            continue  # already has real probs (the 21)
        evidence = a.get("evidence") or []
        if not evidence:
            skipped_no_evidence += 1
            continue
        ev = [
            {
                "claim": e.get("claim"),
                "source_url": e.get("source_url"),
            }
            for e in evidence
            if e.get("claim")
        ]
        if not ev:
            skipped_no_evidence += 1
            continue
        tasks.append(
            {
                "market_id": mid,
                **{k: meta.get(mid, {}).get(k) for k in ("question", "home_team", "away_team", "competition", "kickoff_at")},
                "researched_at": a.get("researched_at") or r["created_at"],
                "confidence": a.get("confidence"),
                "ranking": a.get("ranking"),
                "contrary_case": a.get("contrary_case"),
                "limitations": a.get("limitations"),
                "frozen_evidence": ev,
            }
        )
        outcomes[mid] = win

    with open(OUT_DIR / "backfill_tasks.jsonl", "w") as f:
        for t in tasks:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    with open(OUT_DIR / "backfill_outcomes.json", "w") as f:
        json.dump(outcomes, f, ensure_ascii=False, indent=2)
    print(f"tasks={len(tasks)} outcomes={len(outcomes)} skipped_no_evidence={skipped_no_evidence}")


if __name__ == "__main__":
    main()
