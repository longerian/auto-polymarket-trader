#!/usr/bin/env python3
"""PR-C0 evidence extraction — read-only audit of trader.db + GEPA ledger.

Produces docs/reviews/prc0-evidence-2026-10-14.json with per-strategy
settled cohorts, paper PnL, and identity metadata. Zero writes to any DB.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]  # worktree root
# trader.db is untracked live data living only in the production worktree
DB = Path.home() / "Documents" / "auto-polymarket-trader" / "data" / "trader.db"
GEPA = Path.home() / "Documents" / "wt-gepa-lab" / "gepa_lab" / "shadow" / "g1_ledger.jsonl"

AS_OF = "2026-10-14T00:00:00Z"  # audit cutoff (all timestamps in UTC)

DEFS_OF_INTEREST = {
    4: "V1.1.1 bounded_loss (live)",
    7: "V1.2.0 bounded_loss (retired)",
    14: "V1.3.0 bounded_loss (shadow)",
    5: "V2.0.0 edge_sized (paper)",
    6: "V2.1.0 edge_sized (paper)",
    8: "V2.2.0 edge_sized (paper)",
    9: "V2.3.0 edge_sized (paper)",
    10: "V2.4.0 edge_sized (paper)",
    11: "V2.5.0 edge_sized (paper)",
    12: "V2.6.0 edge_sized (paper)",
    13: "V2.6.1 edge_sized (paper)",
}


def db_fingerprint() -> dict:
    h = hashlib.sha256()
    with open(DB, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return {
        "path": str(DB),
        "sha256": h.hexdigest(),
        "size_bytes": DB.stat().st_size,
    }


def main() -> int:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    defs = {}
    for row in conn.execute(
        "SELECT id, strategy_key, version, lifecycle, code_revision, created_at "
        "FROM strategy_definitions ORDER BY id"
    ):
        d = dict(row)
        if d["id"] in DEFS_OF_INTEREST:
            defs[str(d["id"])] = d

    perf = {}
    for did, label in DEFS_OF_INTEREST.items():
        row = conn.execute(
            """
            SELECT count(*) AS rows,
                   sum(CASE WHEN sr.resolved_at IS NOT NULL THEN 1 ELSE 0 END) AS settled,
                   sum(CASE WHEN sr.decision_hit=1 THEN 1 ELSE 0 END) AS hits,
                   sum(CASE WHEN sr.decision_hit=0 THEN 1 ELSE 0 END) AS losses,
                   sum(sr.decision_return_per_share) AS sum_ret_per_share,
                   sum(sr.realized_pnl) AS realized_pnl,
                   min(s.created_at) AS first_decision,
                   max(s.created_at) AS last_decision
            FROM strategies s
            LEFT JOIN strategy_results sr ON sr.strategy_id = s.id
            WHERE s.strategy_definition_id = ?
            """,
            (did,),
        ).fetchone()
        perf[str(did)] = {"label": label, **{k: row[k] for k in row.keys()}}

    # GEPA g1 v4 shadow ledger (independent system)
    gepa = {"ledger_path": str(GEPA), "rows": None, "bets": 0, "abstains": 0,
            "settled": 0, "wins": 0, "losses": 0, "pnl_sum": None,
            "date_range": None, "abstain_with_null_poly_price": 0}
    if GEPA.exists():
        rows = [json.loads(l) for l in GEPA.read_text().splitlines() if l.strip()]
        bets = [r for r in rows if r.get("bet") not in (None, "abstain", "ABSTAIN")]
        abst = [r for r in rows if r.get("bet") in ("abstain", "ABSTAIN")]
        settled = [r for r in bets if r.get("pnl") is not None]
        gepa.update(
            rows=len(rows), bets=len(bets), abstains=len(abst),
            settled=len(settled), wins=sum(1 for r in settled if r["pnl"] > 0),
            losses=sum(1 for r in settled if r["pnl"] <= 0),
            pnl_sum=sum(r["pnl"] for r in settled),
            date_range=[min(r["date"] for r in rows), max(r["date"] for r in rows)],
            abstain_with_null_poly_price=sum(
                1 for r in abst if all(v is None for v in (r.get("poly_price") or {}).values())),
            ledger_sha256=hashlib.sha256(GEPA.read_bytes()).hexdigest(),
        )

    ev = {
        "as_of": AS_OF,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "audit": "PR-C0 strategy quality decision (issue #389), read-only",
        "trader_db": db_fingerprint(),
        "repo_head": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip(),
        "strategy_definitions": defs,
        "performance": perf,
        "gepa_g1_v4_shadow": gepa,
        "notes": [
            "decision_return_per_share sums are paper (limit-approval-conditional) metrics, NOT fillable net alpha",
            "V1.2/V1.3 incremental-value verdicts come from merged PR #393 (INCONCLUSIVE, direction negative)",
            "V2 perf columns 8/9/10 have zero strategy rows (defs registered, never deployed)",
        ],
    }

    out = REPO / "docs" / "reviews" / "prc0-evidence-2026-10-14.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ev, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
