"""Q3-A3 (#394): same-opportunity-set execution-feasibility report framework.

Compares strategy arms (V1 / V2 / favorite / cash) over ONE shared
opportunity set and frames what could hypothetically be executed, with
explicit evidence classes. Offline + deterministic + synthetic-fixture
driven; no network, no production writes.

Evidence classes (never upgrades silently):
- ``simulated``  — fill simulation ran on a book that passed A1
                   ``raw_book_valid``. STILL offline math
                   (``mode=simulated_offline``), not a real execution.
- ``hypothetical`` — a selection exists but PIT attempt lineage is NOT
                   positively verified (A1 ``attempt_lineage_verified`` is
                   UNKNOWN or the book is only ``preliminary_pit_candidate``).
                   We may show the numbers, but they are explicitly
                   non-PIT evidence and MUST be excluded from any
                   "decision-time tradability" claim.
- ``unknown``    — missing/invalid book or missing selection: no statement.

Hard boundaries (enforced in code, not just docs):
1. Every simulated row carries ``mode=simulated_offline``.
2. Rows without positively-verified lineage are labeled hypothetical and
   are excluded from the PIT-valid subset counters.
3. No code path claims executable Alpha: ``alpha_claim`` is a constant
   ``none`` — real fee schedule + order rules + forward PIT capture are
   Q3-B gates, absent here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from trader.fill_simulator import DEFAULT_BUDGETS, simulate_fill

MODE = "simulated_offline"
ALPHA_CLAIM = "none"  # constant; no real fee/order evidence exists here
ARMS = ("V1", "V2", "favorite", "cash")


@dataclass(frozen=True)
class ArmSelection:
    arm: str                     # V1 | V2 | favorite | cash
    token_id: str | None = None  # None for cash / no selection
    asks: Sequence[dict] = field(default_factory=list)
    # A1 evidence flags for the book backing this selection
    raw_book_valid: bool = False
    attempt_lineage_verified: str = "UNKNOWN"


def _evidence_class(sel: ArmSelection) -> str:
    if sel.arm == "cash":
        return "simulated"  # baseline: no book needed, no execution risk
    if not sel.raw_book_valid or not sel.asks:
        return "unknown"
    if sel.attempt_lineage_verified != "verified":
        return "hypothetical"
    return "simulated"


def evaluate_arm(
    sel: ArmSelection,
    budgets=DEFAULT_BUDGETS,
    *,
    fee_bps="0",
    min_order_size=None,
) -> dict:
    """One arm on one opportunity: evidence class + per-budget fills."""
    row = {
        "arm": sel.arm,
        "evidence_class": _evidence_class(sel),
        "mode": MODE,
        "alpha_claim": ALPHA_CLAIM,
    }
    if sel.arm == "cash":
        # cash baseline: no trade, nothing spent, nothing filled
        row["budgets"] = [
            {
                "budget": str(b), "status": "cash_baseline",
                "filled_shares": "0", "total_cost": "0",
            }
            for b in budgets
        ]
        return row
    if row["evidence_class"] == "unknown":
        row["budgets"] = [
            {"budget": str(b), "status": "unknown_no_valid_book"}
            for b in budgets
        ]
        return row
    row["budgets"] = [
        simulate_fill(
            sel.asks, b, fee_bps=fee_bps, min_order_size=min_order_size
        ).as_dict()
        for b in budgets
    ]
    return row


def build_report(
    opportunities: Mapping[str, Sequence[ArmSelection]],
    *,
    fee_bps="0",
    min_order_size=None,
    budgets=DEFAULT_BUDGETS,
) -> dict:
    """Full framework report over one shared opportunity set.

    ``opportunities``: market_id -> arm selections (arms may differ per
    market; cash is the always-available baseline arm).
    """
    detail = {}
    counts: dict[str, dict[str, int]] = {
        arm: {"simulated": 0, "hypothetical": 0, "unknown": 0} for arm in ARMS
    }
    for market_id, sels in opportunities.items():
        detail[market_id] = [
            evaluate_arm(s, budgets=budgets, fee_bps=fee_bps,
                         min_order_size=min_order_size)
            for s in sels
        ]
        for row in detail[market_id]:
            if row["arm"] in counts:
                counts[row["arm"]][row["evidence_class"]] += 1

    return {
        "mode": MODE,
        "alpha_claim": ALPHA_CLAIM,
        "boundaries": {
            "simulated_is_offline_math": True,
            "pit_valid_requires_verified_lineage": True,
            "executable_alpha_requires_real_fee_and_order_evidence": True,
        },
        "arm_evidence_counts": counts,
        "pit_valid_subset_note": (
            "hypothetical rows are EXCLUDED from any PIT-valid tally; "
            "attempt_lineage_verified has no positive path yet (A1), so "
            "non-cash arms can currently only be hypothetical or unknown"
        ),
        "opportunities": detail,
        "fee_model": "flat_bps_assumption",
        "fee_bps": str(fee_bps),
        "budgets": [str(b) for b in budgets],
        "limitations": [
            "tick-size / order-precision rounding not applied",
            "flat fee is an assumption, not the venue schedule (Q3-B gate)",
            "no forward-looking capture exists yet (Q2a accumulating)",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="feasibility_report")
    p.add_argument("--input", required=True,
                   help="JSON file: market_id -> [arm selection dicts]")
    p.add_argument("--fee-bps", default="0")
    p.add_argument("--min-order-size", default=None)
    a = p.parse_args(argv)
    raw = json.loads(open(a.input).read())
    opps = {
        mid: [ArmSelection(**s) for s in sels] for mid, sels in raw.items()
    }
    print(json.dumps(
        build_report(opps, fee_bps=a.fee_bps, min_order_size=a.min_order_size),
        indent=2, ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
