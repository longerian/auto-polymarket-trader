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


ABSTAIN_LABELS = {None, "abstain", "ABSTAIN", "弃权", "PASS", "none", ""}
KNOWN_BET_LABELS: set[str] | None = None  # populated in main() from ledger inspection


def _classify(row: dict) -> str:
    """Return 'bet' | 'abstain' | 'unknown'. Unknown labels must NEVER
    default to bet (R1.1 hardening: prevents a repeat of the 0/25 miscoding)."""
    b = row.get("bet")
    if b in ABSTAIN_LABELS:
        return "abstain"
    out = str(row.get("outcome") or "")
    if out.startswith("窗口扫描记录"):
        return "abstain"
    if KNOWN_BET_LABELS is not None and b not in KNOWN_BET_LABELS:
        return "unknown"
    return "bet"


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
            "date_range": None, "abstain_with_null_poly_price": 0,
            "duplicate_rows": 0}
    if GEPA.exists():
        global KNOWN_BET_LABELS
        all_rows = [json.loads(l) for l in GEPA.read_text().splitlines() if l.strip()]
        # known-good bet labels observed and manually verified in this audit:
        # a bet row names the picked side, e.g. "Wales(主胜)". Everything not
        # abstain and not in this whitelist falls to 'unknown' (counted, never
        # treated as a settled bet).
        KNOWN_BET_LABELS = {
            r.get("bet") for r in all_rows
            if r.get("bet") not in ABSTAIN_LABELS
            and not str(r.get("outcome") or "").startswith("窗口扫描记录")
            and isinstance(r.get("stake"), (int, float)) and r.get("stake", 0) > 0
            and r.get("pnl") is not None
        }
        rows = [r for r in all_rows if str(r.get("date")) < AS_OF[:10]]  # strict: excludes AS_OF day itself
        bets = [r for r in rows if _classify(r) == "bet"]
        abst = [r for r in rows if _classify(r) == "abstain"]
        unknown = [r for r in rows if _classify(r) == "unknown"]
        settled = [r for r in bets if r.get("pnl") is not None]
        # NOTE: legacy rows carry pnl=0 on ABSTAIN entries (old semantics);
        # win/loss counts here refer to real bets only.
        seen: set[str] = set()
        dupes = 0
        for r in rows:
            key = (r.get("match"), r.get("date"), str(r.get("bet")))
            if key in seen:
                dupes += 1
            seen.add(key)
        gepa.update(
            rows=len(rows), bets=len(bets), abstains=len(abst),
            unknown_label_rows=len(unknown),
            settled=len(settled), wins=sum(1 for r in settled if r["pnl"] > 0),
            losses=sum(1 for r in settled if r["pnl"] < 0),
            pnl_sum=sum(r["pnl"] for r in settled),
            date_range=[min(r["date"] for r in rows), max(r["date"] for r in rows)],
            abstain_with_null_poly_price=sum(
                1 for r in abst if all(v is None for v in (r.get("poly_price") or {}).values())),
            ledger_sha256=hashlib.sha256(GEPA.read_bytes()).hexdigest(),
            duplicate_rows=dupes,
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
            "V1.2/V1.3 deltas (-1.61/-0.14) are simulated increments vs same-universe baseline (PR #393), not paper total PnL",
            "SQL aggregates are NOT filtered by as_of (live DB keeps growing); trader_db sha256 fingerprints the file at generation time only and does not pin a transactionally-consistent snapshot",
            "GEPA abstain labels are heterogeneous (ABSTAIN/弃权/PASS/none/窗口扫描记录); legacy abstain rows carry pnl=0 — do not count them as settled bets",
            "abstain-with-null-price counts co-occurrence, not causation",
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
