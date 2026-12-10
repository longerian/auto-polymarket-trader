#!/usr/bin/env python
"""#658: T-40~T-30 live micro-decision gate window (SHADOW, dry-run default).

Cron entry (rt_window convention, every 10 minutes):

    */10 * * * * cd <production checkout> && \
        /home/longerian/.local/bin/python3.12 scripts/live_gate_window.py \
        >> data/football/live_gate.log 2>&1

Per tick, for every fixture kicking off in [T-40, T-30] (scope
big-five ∪ {ucl}):

1. assemble the PIT delta vs the T-24 baseline. Phase-1 baseline: the
   runner does NOT read trader.db — without the bound finalize
   timestamp it uses the documented kickoff−24h fallback window
   (flagged ``baseline_source`` in every bundle). Binding the real
   T-24/T-2 decision artifacts (conditions + revision + market id) is
   the decision-chain wiring PR that follows this one.
2. run the phase-1 rule-engine micro decision (the LLM hook stays
   unwired in phase 1).
3. log the decision bundle as one JSON line.

DRY-RUN IS THE DEFAULT: nothing is written to any ledger unless
``--ledger`` is passed explicitly (shadow-mode ledger rows — still no
orders; no execution path exists anywhere in the live gate). Promotion
out of dry-run is a separate operator ruling (#658 转正另行拍板).

Degradation contract as everywhere: per-fixture failures are isolated
(PIT violations / malformed observations record an abstain bundle —
the decision system's own failure), and the script never exits 1,
never prints a traceback.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football import live_gate  # noqa: E402
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402


def run_window(
    warehouse,
    *,
    now: str,
    ledger_store=None,
    llm_decide=None,
    t24_decisions: dict | None = None,
) -> dict:
    """Run the live-gate window once (never raises).

    ``ledger_store``: an already-open ``LedgerStore`` — passing one
    ENABLES shadow ledger writes (the CLI wires it to ``--ledger``);
    ``None`` keeps the run dry (log only).
    ``t24_decisions``: optional ``{fixture_id: {"decision_at": ...}}``
    map for exact T-24 baselines (decision-chain wiring PR); fixtures
    absent from the map use the kickoff−24h fallback.
    """
    now_utc = canonical_utc(now)
    targets = live_gate.select_targets(warehouse, now_utc=now_utc)
    summary = {
        "layer": "live-gate-window",
        "mode": "shadow-dry-run" if ledger_store is None else "shadow-ledger",
        "targets": len(targets),
        "confirm": 0,
        "downgrade": 0,
        "abstain": 0,
        "recorded": 0,
        "status": "ok",
    }
    t24_map = t24_decisions or {}
    for target in targets:
        t24_decision = t24_map.get(target.fixture_id) or None
        try:
            delta = live_gate.assemble_delta(
                warehouse, target, now_utc=now_utc, t24_decision=t24_decision
            )
        except live_gate.PITViolationError as exc:
            decision = live_gate.system_failure_decision(
                target, now_utc=now_utc, reason=f"PIT violation: {exc}"
            )
            delta = None
        except live_gate.MalformedDeltaError as exc:
            decision = live_gate.system_failure_decision(
                target, now_utc=now_utc, reason=f"malformed delta: {exc}"
            )
            delta = None
        except Exception as exc:  # noqa: BLE001 — per-fixture isolation
            decision = live_gate.system_failure_decision(
                target,
                now_utc=now_utc,
                reason=f"assemble failed: {type(exc).__name__}",
            )
            delta = None
        else:
            decision = live_gate.run_micro_decision(
                delta, llm_decide=llm_decide
            )
        summary[decision.action] = summary.get(decision.action, 0) + 1
        print(
            "live-gate-decision: "
            + json.dumps(decision.to_payload(), sort_keys=True)
        )
        if ledger_store is not None:
            try:
                live_gate.record_live_gate_decision(
                    ledger_store,
                    delta=delta
                    if delta is not None
                    else {
                        # honest fragment: assembly failed, no delta exists
                        "fixture_id": target.fixture_id,
                        "competition_id": target.competition_id,
                        "kickoff_at": canonical_utc(target.kickoff_at),
                        "decision_at": decision.decided_at,
                        "baseline_at": "",
                        "data_gaps": ["assembly_failed"],
                        "assembly_failure": decision.reason,
                    },
                    decision=decision,
                )
                summary["recorded"] += 1
            except Exception:  # noqa: BLE001 — ledger write must not kill the window
                summary["status"] = "degraded:ledger-write-failed"
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="live_gate_window.py", description=__doc__
    )
    parser.add_argument("--db", default=None, help="football.db path")
    parser.add_argument(
        "--now", default=None, help="override now (UTC ISO, tests only)"
    )
    parser.add_argument(
        "--ledger",
        action="store_true",
        help=(
            "ENABLE shadow ledger writes (default OFF = dry-run: log "
            "only, nothing persisted). Still no orders — the live gate "
            "has no execution path."
        ),
    )
    parser.add_argument(
        "--ledgers-db",
        default=None,
        help="ledgers.db path when --ledger is given "
        "(default: data/strategy-v2/ledgers.db)",
    )
    args = parser.parse_args(argv)

    now = (
        canonical_utc(args.now)
        if args.now
        else canonical_utc(datetime.now(tz=None).astimezone().isoformat())
    )
    import os

    db_path = (
        args.db
        or os.environ.get("AUTO_POLYMARKET_FOOTBALL_DB_PATH")
        or "data/football/football.db"
    )
    try:
        warehouse = FootballWarehouse.open(db_path)
    except Exception as exc:  # noqa: BLE001 — clean exit contract
        print(f"live-gate-window: status=warehouse-open-failed {exc}")
        return 0

    ledger_store = None
    if args.ledger:
        try:
            from trader.ledgers import DEFAULT_LEDGERS_PATH, LedgerStore

            ledger_store = LedgerStore(
                args.ledgers_db or os.environ.get(
                    "AUTO_POLYMARKET_LEDGERS_DB_PATH"
                )
                or DEFAULT_LEDGERS_PATH
            )
        except Exception as exc:  # noqa: BLE001 — dry-run fallback, visible
            print(
                "live-gate-window: status=ledger-open-failed "
                f"(continuing dry-run) {exc}"
            )
            ledger_store = None

    summary = run_window(warehouse, now=now, ledger_store=ledger_store)
    print(
        f"{summary['layer']}: status={summary['status']} "
        f"mode={summary['mode']} targets={summary['targets']} "
        f"confirm={summary['confirm']} downgrade={summary['downgrade']} "
        f"abstain={summary['abstain']} recorded={summary['recorded']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
