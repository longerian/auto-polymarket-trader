#!/usr/bin/env python
"""#658/#662: T-40~T-30 live micro-decision gate window (SHADOW).

Cron entry (rt_window convention, every 10 minutes; #662 promoted the
production cron from dry-run to ``--ledger`` — shadow bookkeeping only,
still no orders, no execution path anywhere in the live gate):

    */10 * * * * cd <production checkout> && \
        /home/longerian/.local/bin/python3.12 scripts/live_gate_window.py \
        --ledger >> data/football/live_gate.log 2>&1

Per tick, for every fixture kicking off in [T-40, T-30] (scope
big-five ∪ {ucl}):

1. bind the main-arm decision chain (#662): locate the T-24
   strategy-plan candidate (confirmation conditions + T-24 decision
   instant as the PIT baseline) and the T-2 revision attempt for the
   fixture under ``runs/``. No recommending chain → a ``no-candidate``
   observation row is logged/appended and NO decision is fabricated.
2. assemble the PIT delta vs the T-24 baseline.
3. run the micro decision: the LLM hook when ``[live_gate]
   llm_enabled`` (config-gated so the merged cron line activates it
   without a crontab edit; per-window call budget as the cost guard,
   over-budget fixtures fall back to the phase-1 rule engine), else
   the rule engine.
4. log the decision bundle as one JSON line; with ``--ledger`` also
   freeze it into the shadow ledger (``live_gate_ledger``).

DRY-RUN REMAINS THE NO-``--ledger`` DEFAULT: nothing is written to any
ledger unless ``--ledger`` is passed explicitly (shadow-mode ledger
rows — still no orders). Promotion out of shadow is a separate
operator ruling (#658 转正另行拍板).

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

#: Default append-only observation ledger for no-candidate fixtures
#: (plain JSONL — the constrained ``live_gate_ledger`` can only hold
#: real three-state decisions, and a no-candidate fixture must never
#: get a fabricated one).
DEFAULT_OBSERVATIONS_PATH = "data/football/live_gate_observations.jsonl"


def _append_observation(path: Path | None, payload: dict) -> None:
    line = json.dumps(payload, sort_keys=True)
    print("live-gate-observation: " + line)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001 — observation write must not kill the window
        pass


def _chain_contexts(chain):
    """(t24_decision, t24_contingent, t2_revision, market_id) for a
    bound chain — the exact shapes live_gate consumes."""
    t24_decision = {"decision_at": chain.t24.decision_at}
    t24_contingent = [dict(c) for c in chain.t24.confirmation_conditions]
    t2 = chain.t2
    if t2.status == "bound":
        revision = {
            "decision": t2.decision,
            "decision_at": t2.decision_at,
            "market_id": t2.market_id,
            "candidate_key": t2.candidate_key,
            "selected_outcome": t2.selected_outcome,
            "selected_best_ask": t2.selected_best_ask,
            "limit_price": t2.limit_price,
            "strategy_id": t2.strategy_id,
            "plan_path": t2.plan_path,
        }
    else:
        revision = None
    return t24_decision, t24_contingent, revision, chain.t24.market_id


def run_window(
    warehouse,
    *,
    now: str,
    ledger_store=None,
    llm_decide=None,
    t24_decisions: dict | None = None,
    runs_dir=None,
    observations_path: str | Path | None = None,
    llm_max_calls: int | None = None,
) -> dict:
    """Run the live-gate window once (never raises).

    ``ledger_store``: an already-open ``LedgerStore`` — passing one
    ENABLES shadow ledger writes (the CLI wires it to ``--ledger``);
    ``None`` keeps the run dry (log only).

    ``runs_dir`` (#662 binding): when given, every target is first
    bound to the main-arm T-24/T-2 chain under that directory. A
    fixture without a recommending chain gets a ``no-candidate``
    observation row (log + JSONL append) and NO decision. When
    omitted, the phase-1 fallback behavior stands (kickoff−24h
    baseline, decide anyway — smoke runs without a runs tree).

    ``llm_decide``: the LLM hook (see ``trader/football/live_gate_llm.py``).
    ``llm_max_calls``: per-window call budget; once exceeded the
    remaining fixtures are decided by the rule engine instead (cost
    guard — the decision is still made, just not by the LLM).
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
        "no_candidate": 0,
        "llm_calls": 0,
        "llm_budget_fallbacks": 0,
        "status": "ok",
    }
    t24_map = t24_decisions or {}
    observations = (
        Path(observations_path) if observations_path is not None else None
    )
    llm_calls_left = None if llm_max_calls is None else int(llm_max_calls)
    for target in targets:
        chain = None
        if runs_dir is not None:
            binding_error: str | None = None
            try:
                from trader.football.live_gate_binding import (
                    NO_T24_CANDIDATE,
                    bind_decision_chain,
                )

                chain = bind_decision_chain(
                    warehouse,
                    runs_dir=runs_dir,
                    fixture_id=target.fixture_id,
                    kickoff_at=target.kickoff_at,
                    now_utc=now_utc,
                )
            except Exception as exc:  # noqa: BLE001 — binding failure is observable
                binding_error = type(exc).__name__
                chain = None
            if binding_error is not None:
                reason = f"binding_failed:{binding_error}"
            elif chain is None:
                reason = NO_T24_CANDIDATE
            else:
                reason = chain.no_candidate_reason()
            if reason is not None:
                summary["no_candidate"] += 1
                _append_observation(
                    observations,
                    {
                        "layer": "live-gate-window",
                        "type": "no_candidate",
                        "reason": reason,
                        "fixture_id": target.fixture_id,
                        "competition_id": target.competition_id,
                        "kickoff_at": canonical_utc(target.kickoff_at),
                        "observed_at": now_utc,
                        "bound_run": (
                            None if chain is None else chain.t24.run_id
                        ),
                    },
                )
                continue

        t24_decision = t24_map.get(target.fixture_id) or None
        t24_contingent = None
        t2_revision = None
        market_id = None
        if chain is not None:
            (
                t24_decision,
                t24_contingent,
                t2_revision,
                market_id,
            ) = _chain_contexts(chain)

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
            hook = llm_decide
            if hook is not None and llm_calls_left is not None:
                if llm_calls_left <= 0:
                    hook = None
                    summary["llm_budget_fallbacks"] += 1
                else:
                    llm_calls_left -= 1
                    summary["llm_calls"] += 1
            decision = live_gate.run_micro_decision(
                delta,
                t24_contingent=t24_contingent,
                t2_revision=t2_revision,
                llm_decide=hook,
            )
        summary[decision.action] = summary.get(decision.action, 0) + 1
        print(
            "live-gate-decision: "
            + json.dumps(decision.to_payload(), sort_keys=True)
        )
        if ledger_store is not None:
            recorded_delta = delta
            if delta is not None and chain is not None:
                # #662: freeze the FULL decision context into the ledger
                # row (the acceptance bundle carries t24_contingent +
                # t2_revision + the binding identity for the shadow
                # comparison joins).
                recorded_delta = dict(delta)
                recorded_delta["t24_binding"] = {
                    "run_id": chain.t24.run_id,
                    "candidate_key": chain.t24.candidate_key,
                    "market_id": chain.t24.market_id,
                    "decision_at": chain.t24.decision_at,
                    "selected_outcome": chain.t24.selected_outcome,
                }
                recorded_delta["t24_contingent"] = [
                    dict(c) for c in t24_contingent or ()
                ]
                if t2_revision is not None:
                    recorded_delta["t2_revision"] = dict(t2_revision)
            try:
                live_gate.record_live_gate_decision(
                    ledger_store,
                    delta=recorded_delta
                    if recorded_delta is not None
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
                    market_id=market_id,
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
        "--runs-dir",
        default="runs",
        help=(
            "runs directory for the #662 T-24/T-2 decision-chain "
            "binding (default: repo runs/)"
        ),
    )
    parser.add_argument(
        "--observations",
        default=DEFAULT_OBSERVATIONS_PATH,
        help=(
            "append-only JSONL for no-candidate observation rows "
            f"(default: {DEFAULT_OBSERVATIONS_PATH})"
        ),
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
    parser.add_argument(
        "--config",
        default="config.toml",
        help="config.toml path for the [live_gate] LLM wiring",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help=(
            "force the phase-1 rule engine even when [live_gate] "
            "llm_enabled is true (rule-engine comparison runs, tests)"
        ),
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

    llm_decide = None
    llm_max_calls = None
    if args.no_llm:
        print("live-gate-window: llm disabled by --no-llm (rule engine)")
    else:
        try:
            from trader.config import load_config
            from trader.football.live_gate_llm import openclaw_llm_decide

            live_gate_config = load_config(args.config).live_gate
            if live_gate_config.llm_enabled:
                llm_decide = openclaw_llm_decide
                llm_max_calls = live_gate_config.llm_max_calls_per_window
        except Exception as exc:  # noqa: BLE001 — config failure → rule engine
            print(
                f"live-gate-window: status=llm-unavailable (rule engine) {exc}"
            )
            llm_decide = None

    summary = run_window(
        warehouse,
        now=now,
        ledger_store=ledger_store,
        llm_decide=llm_decide,
        runs_dir=args.runs_dir,
        observations_path=args.observations,
        llm_max_calls=llm_max_calls,
    )
    print(
        f"{summary['layer']}: status={summary['status']} "
        f"mode={summary['mode']} targets={summary['targets']} "
        f"confirm={summary['confirm']} downgrade={summary['downgrade']} "
        f"abstain={summary['abstain']} recorded={summary['recorded']} "
        f"no_candidate={summary['no_candidate']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
