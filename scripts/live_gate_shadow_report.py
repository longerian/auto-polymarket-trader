#!/usr/bin/env python3
"""#662: settle + compare the live-gate shadow ledger against the main
arm's T-2 final decisions (同场对照), accumulating n and incremental
stats into ``reports/``.

Cron entry (daily, after the 09:35 outcomes ingest settles resolutions
in trader.db — the ``test -f`` guard keeps it a no-op until #662
reaches the production checkout):

    5 10 * * * cd <production checkout> && \
        test -f scripts/live_gate_shadow_report.py && \
        /home/longerian/.local/bin/python3.12 scripts/live_gate_shadow_report.py \
        >> data/football/live_gate_report.log 2>&1

What it does (read-only on trader.db — opened in SQLite ``mode=ro``):

1. SETTLE: for every unsettled live-gate ledger row whose market has a
   ``market_resolutions`` row, backfill ``settled_outcome`` via the
   ledger's idempotent-guarded settlement (double settlement fails
   closed inside the store; the script tolerates it).
2. COMPARE: per fixture the FINAL live-gate call (the max-attempt row
   of the window) vs the main arm's T-2 result row for the same market
   (``strategies`` + ``strategy_results``, ``decision_phase='T2'``,
   preferring the exact ``strategy_id`` frozen in the ledger row's
   ``delta.t2_revision``).

Sizing convention (documented, deterministic — the live gate never
places orders, so the shadow position is the T-2 position scaled by
the decision's own confidence_delta):

    shadow stake factor = clamp(1 + confidence_delta, 0, 1)
      confirm            -> 1.0   (confidence_delta 0 by contract)
      downgrade          -> 1 - |confidence_delta|
      abstain            -> excluded from P&L cohorts (system failure)

P&L caliber: PER SHARE of the T-2 selection (USDC/share) — exactly
``strategy_results.decision_return_per_share`` for the main arm; the
shadow return is that same per-share return times the stake factor.
Per-share keeps every row comparable regardless of the arm's stake
sizing; it is NOT cash P&L.

Shadow clock (#662): the n>=30 accumulation starts at
:data:`SHADOW_CLOCK_EPOCH` — the merge of this PR. Rows decided before
the epoch (and rows without a bound ``market_id``, which only this PR
starts recording) are excluded from the headline cohort and reported
separately. ``--epoch`` overrides (e.g. if the actual merge date
drifts).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.football.timeutil import canonical_utc, to_utc  # noqa: E402
from trader.ledgers import LedgerStore  # noqa: E402

#: Shadow clock epoch (#662): counting starts at this PR's merge.
#: Adjust here (or pass ``--epoch``) if the real merge date drifts —
#: the epoch is a labeling boundary, never a data rewrite.
SHADOW_CLOCK_EPOCH = "2026-12-11T00:00:00+00:00"

DEFAULT_LEDGERS_DB = "data/strategy-v2/ledgers.db"
DEFAULT_TRADER_DB = "data/trader.db"
DEFAULT_REPORT_PATH = "reports/live_gate_shadow_report.json"

_ACTIONS = ("confirm", "downgrade", "abstain")


def _open_trader_readonly(path: str | Path) -> sqlite3.Connection:
    uri = f"file:{Path(path).resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _resolution_for(conn: sqlite3.Connection, market_id: str) -> str | None:
    row = conn.execute(
        "SELECT winning_outcome FROM market_resolutions WHERE market_id = ?",
        (market_id,),
    ).fetchone()
    if row is None or row["winning_outcome"] is None:
        return None
    return str(row["winning_outcome"])


def _t2_result_for(
    conn: sqlite3.Connection, market_id: str, preferred_strategy_id: str | None
) -> dict | None:
    """The main arm's T-2 result row for the market (preferring the
    exact strategy the live gate's chain bound)."""
    rows = conn.execute(
        """
        SELECT sr.strategy_id, sr.winning_outcome, sr.decision_hit,
               sr.decision_return_per_share, sr.execution_status,
               sr.realized_pnl, s.created_at,
               s.payload_json AS strategy_payload
        FROM strategy_results sr
        JOIN strategies s ON s.id = sr.strategy_id
        WHERE sr.market_id = ? AND s.decision_phase = 'T2'
        ORDER BY s.created_at DESC
        """,
        (market_id,),
    ).fetchall()
    if not rows:
        return None
    chosen = rows[0]
    if preferred_strategy_id:
        for row in rows:
            if row["strategy_id"] == preferred_strategy_id:
                chosen = row
                break
    covered: str | None = None
    try:
        payload = json.loads(chosen["strategy_payload"] or "{}")
        outcomes = payload.get("covered_outcomes")
        if isinstance(outcomes, list) and outcomes:
            covered = str(outcomes[0])
    except (TypeError, ValueError):
        covered = None
    return {
        "strategy_id": str(chosen["strategy_id"]),
        "winning_outcome": (
            None
            if chosen["winning_outcome"] is None
            else str(chosen["winning_outcome"])
        ),
        "decision_hit": chosen["decision_hit"],
        "decision_return_per_share": (
            None
            if chosen["decision_return_per_share"] is None
            else str(chosen["decision_return_per_share"])
        ),
        "execution_status": (
            None
            if chosen["execution_status"] is None
            else str(chosen["execution_status"])
        ),
        "realized_pnl": (
            None
            if chosen["realized_pnl"] is None
            else str(chosen["realized_pnl"])
        ),
        "covered_outcome": covered,
    }


def _stake_factor(action: str, confidence_delta: str | None) -> Decimal:
    if action == "abstain":
        return Decimal("0")
    try:
        delta = Decimal(str(confidence_delta or "0"))
    except Exception:  # noqa: BLE001 — malformed delta counts as full stake
        delta = Decimal("0")
    factor = Decimal("1") + delta
    if factor < Decimal("0"):
        factor = Decimal("0")
    if factor > Decimal("1"):
        factor = Decimal("1")
    return factor


def _preferred_strategy_id(delta: dict) -> str | None:
    revision = delta.get("t2_revision")
    if isinstance(revision, dict):
        strategy_id = revision.get("strategy_id")
        if isinstance(strategy_id, str) and strategy_id:
            return strategy_id
    return None


def settle_ledger(store: LedgerStore, trader_conn: sqlite3.Connection) -> int:
    """Backfill settled_outcome from trader.db resolutions (idempotent)."""
    settled = 0
    for row in store.live_gate_records():
        if row["settled_outcome"] is not None:
            continue
        market_id = row["market_id"]
        if not market_id:
            continue
        winning = _resolution_for(trader_conn, market_id)
        if winning is None:
            continue
        try:
            store.settle_live_gate(live_gate_id=row["id"], winning_outcome=winning)
            settled += 1
        except ValueError:
            continue  # already settled concurrently — idempotent pass
    return settled


def build_report(
    store: LedgerStore,
    trader_conn: sqlite3.Connection,
    *,
    epoch: str,
) -> dict:
    rows = store.live_gate_records()
    epoch_at = to_utc(canonical_utc(epoch))

    # final call per fixture = the max-attempt row
    final_rows: dict[tuple[str, str], dict] = {}
    for row in rows:
        key = (str(row["fixture_id"]), str(row["kickoff_at"]))
        current = final_rows.get(key)
        if current is None or int(row["attempt"]) > int(current["attempt"]):
            final_rows[key] = row

    cohort: list[dict] = []
    pre_epoch = 0
    unmatched: list[dict] = []
    for (_fid, _kick), row in sorted(final_rows.items()):
        decided_at = to_utc(canonical_utc(str(row["decided_at"])))
        if decided_at < epoch_at:
            pre_epoch += 1
            continue
        market_id = row["market_id"]
        if not market_id:
            unmatched.append(
                {"fixture_id": row["fixture_id"], "reason": "no_market_id"}
            )
            continue
        t2 = _t2_result_for(
            trader_conn, str(market_id), _preferred_strategy_id(row["delta_json"])
        )
        if t2 is None:
            unmatched.append(
                {
                    "fixture_id": row["fixture_id"],
                    "market_id": market_id,
                    "reason": "no_t2_result_row",
                }
            )
            continue
        settled_outcome = row["settled_outcome"] or t2["winning_outcome"]
        if settled_outcome is None:
            unmatched.append(
                {
                    "fixture_id": row["fixture_id"],
                    "market_id": market_id,
                    "reason": "not_settled",
                }
            )
            continue
        entry = {
            "fixture_id": row["fixture_id"],
            "kickoff_at": row["kickoff_at"],
            "market_id": market_id,
            "decided_at": row["decided_at"],
            "action": row["action"],
            "decision_source": row["decision_source"],
            "confidence_delta": row["confidence_delta"],
            "settled_outcome": settled_outcome,
            "t2_strategy_id": t2["strategy_id"],
            "t2_covered_outcome": t2["covered_outcome"],
            "t2_hit": bool(t2["decision_hit"]),
            "t2_return_per_share": t2["decision_return_per_share"],
        }
        if row["action"] != "abstain" and t2["decision_return_per_share"]:
            t2_return = Decimal(t2["decision_return_per_share"])
            factor = _stake_factor(row["action"], row["confidence_delta"])
            shadow_return = t2_return * factor
            entry["stake_factor"] = str(factor)
            entry["shadow_return_per_share"] = str(shadow_return)
            entry["incremental_per_share"] = str(shadow_return - t2_return)
        cohort.append(entry)

    compared = [e for e in cohort if "incremental_per_share" in e]
    by_action = {action: 0 for action in _ACTIONS}
    by_source: dict[str, int] = {}
    for entry in cohort:
        by_action[entry["action"]] = by_action.get(entry["action"], 0) + 1
        by_source[entry["decision_source"]] = (
            by_source.get(entry["decision_source"], 0) + 1
        )

    def _sum(entries: list[dict], key: str) -> Decimal:
        return sum((Decimal(e[key]) for e in entries), Decimal("0"))

    incremental_sum = _sum(compared, "incremental_per_share")
    on_hit = [e for e in compared if e["t2_hit"]]
    on_miss = [e for e in compared if not e["t2_hit"]]

    return {
        "report": "live_gate_shadow",
        "epoch": canonical_utc(epoch),
        "epoch_note": (
            "shadow clock starts at the #662 merge; rows decided before "
            "the epoch are excluded from the cohort (reported as "
            "pre_epoch) and never deleted"
        ),
        "cohort_n": len(cohort),
        "actions": by_action,
        "decision_sources": by_source,
        "compared_n": len(compared),
        "abstain_n": by_action.get("abstain", 0),
        "pnl_per_share": {
            "unit": "USDC per share of the T-2 selection",
            "t2_sum": str(_sum(compared, "t2_return_per_share")),
            "shadow_sum": str(_sum(compared, "shadow_return_per_share")),
            "incremental_sum": str(incremental_sum),
            "incremental_mean": (
                str(incremental_sum / len(compared)) if compared else "0"
            ),
            "on_t2_hit": {
                "n": len(on_hit),
                "note": "downgrade cost on main-arm hits",
                "incremental_sum": str(_sum(on_hit, "incremental_per_share")),
            },
            "on_t2_miss": {
                "n": len(on_miss),
                "note": "avoided loss on main-arm misses",
                "incremental_sum": str(_sum(on_miss, "incremental_per_share")),
            },
        },
        "pre_epoch_n": pre_epoch,
        "unmatched": unmatched,
        "rows": cohort,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="live_gate_shadow_report.py", description=__doc__
    )
    parser.add_argument("--ledgers-db", default=DEFAULT_LEDGERS_DB)
    parser.add_argument("--trader-db", default=DEFAULT_TRADER_DB)
    parser.add_argument("--out", default=DEFAULT_REPORT_PATH)
    parser.add_argument(
        "--epoch",
        default=SHADOW_CLOCK_EPOCH,
        help="shadow clock epoch (UTC ISO); default: the #662 merge",
    )
    args = parser.parse_args(argv)

    if not Path(args.trader_db).exists():
        print(f"live-gate-shadow-report: trader db missing: {args.trader_db}")
        return 0
    try:
        store = LedgerStore(args.ledgers_db)
    except Exception as exc:  # noqa: BLE001 — clean exit contract
        print(f"live-gate-shadow-report: ledgers open failed {exc}")
        return 0
    trader_conn = _open_trader_readonly(args.trader_db)
    try:
        settled = settle_ledger(store, trader_conn)
        report = build_report(store, trader_conn, epoch=args.epoch)
    finally:
        trader_conn.close()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    pnl = report["pnl_per_share"]
    print(
        f"live-gate-shadow-report: settled_now={settled} "
        f"cohort_n={report['cohort_n']} compared_n={report['compared_n']} "
        f"abstain_n={report['abstain_n']} "
        f"pre_epoch_n={report['pre_epoch_n']} "
        f"unmatched_n={len(report['unmatched'])} "
        f"incremental_sum={pnl['incremental_sum']} "
        f"epoch={report['epoch']} -> {out_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
