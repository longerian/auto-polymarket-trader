"""Q3-A3 (#394): same-opportunity-set execution-feasibility report framework.

Compares strategy arms (V1 / V2 / favorite / cash) over ONE shared
opportunity set and frames what could hypothetically be executed, with
explicit evidence classes. Offline + deterministic + synthetic-fixture
driven; no network, no production writes.

Report contract (locked by review 2026-10-14):
- **Same opportunity set**: every market in the input contributes exactly
  four rows in fixed order (V1, V2, favorite, cash). Missing strategy
  arms are explicit ``no_selection`` / unknown rows — never silently
  dropped, never fabricated. Duplicate or illegal arms fail closed
  (ValueError). ``count_per_arm == opportunity_set_size`` is machine-
  checked inside ``build_report``.
- **Fail-closed lineage**: this stage has NO positive attempt-lineage
  verification path (Q3-B gate). An input claiming
  ``attempt_lineage_verified='verified'`` is downgraded to hypothetical
  with a ``lineage_untrusted`` flag — it can never mint a PIT-valid
  sample. Non-cash PIT-valid counts are therefore structurally 0 and the
  report says why.
- **Fail-closed books**: a non-cash arm without ``token_id`` is
  ``no_selection`` (the simulator is never invoked). A2 results of
  ``invalid_book`` / ``empty_book`` / ``invalid_parameters`` force the
  row to ``unknown`` with fill numbers stripped — only budget + reason
  remain. ``raw_book_valid`` comes from raw input, so every row carries
  ``evidence_source='unverified_input'``.
- **cash is a structural baseline**: ``cash_baseline`` class, zero
  spend, excluded from PIT-valid / executable tallies entirely.

Hard boundaries (enforced in code, not just docs): every row carries
``mode=simulated_offline``; ``alpha_claim`` is the constant ``none`` —
real fee schedule + order rules + forward PIT capture are Q3-B gates.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from trader.fill_simulator import DEFAULT_BUDGETS, simulate_fill

MODE = "simulated_offline"
ALPHA_CLAIM = "none"  # constant; no real fee/order evidence exists here
ARMS = ("V1", "V2", "favorite", "cash")
NON_CASH_ARMS = ("V1", "V2", "favorite")
EVIDENCE_SOURCE = "unverified_input"
# A2 statuses that mean "no statement possible" — numbers must be stripped
A2_UNSIMULATABLE = ("invalid_book", "empty_book", "invalid_parameters")


@dataclass(frozen=True)
class ArmSelection:
    arm: str                     # V1 | V2 | favorite | cash
    token_id: str | None = None  # None for cash / no selection
    asks: Sequence[dict] = field(default_factory=list)
    # raw input flags — NOT trusted proof of A1 passage (evidence_source)
    raw_book_valid: bool = False
    attempt_lineage_verified: str = "UNKNOWN"


def _budget_stub(budget, status: str) -> dict:
    return {"budget": str(budget), "status": status}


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
        "mode": MODE,
        "alpha_claim": ALPHA_CLAIM,
        "evidence_source": EVIDENCE_SOURCE,
    }

    if sel.arm == "cash":
        row["evidence_class"] = "cash_baseline"  # structural baseline
        row["budgets"] = [
            _budget_stub(b, "cash_baseline")
            | {"filled_shares": "0", "total_cost": "0"}
            for b in budgets
        ]
        return row

    # ---- non-cash arms ----
    row["token_id"] = sel.token_id

    # lineage trust: this stage has no positive path — a claimed 'verified'
    # is downgraded, never honored (B2)
    if sel.attempt_lineage_verified == "verified":
        row["lineage_untrusted"] = True
    lineage_ok = False  # no upgrade path exists in A3, by construction

    # no token -> no selection, simulator never invoked (B3)
    if not sel.token_id:
        row["evidence_class"] = "unknown"
        row["selection_status"] = "no_selection"
        row["budgets"] = [_budget_stub(b, "no_selection") for b in budgets]
        return row

    # no usable book -> unknown, no numbers
    if not sel.raw_book_valid or not sel.asks:
        row["evidence_class"] = "unknown"
        row["budgets"] = [_budget_stub(b, "unknown_no_valid_book") for b in budgets]
        return row

    fills = [
        simulate_fill(sel.asks, b, fee_bps=fee_bps, min_order_size=min_order_size)
        for b in budgets
    ]
    if any(f.status in A2_UNSIMULATABLE for f in fills):
        # A2 said "no statement possible": strip numbers, force unknown (B3)
        row["evidence_class"] = "unknown"
        row["budgets"] = [
            _budget_stub(b, "unknown_" + f.status) for b, f in zip(budgets, fills)
        ]
        return row

    # book passed internal checks but lineage cannot be positively proven
    # here: hypothetical, numbers shown but excluded from PIT-valid (B2)
    row["evidence_class"] = "hypothetical" if not lineage_ok else "simulated"
    row["budgets"] = [f.as_dict() for f in fills]
    return row


def build_report(
    opportunities: Mapping[str, Sequence[ArmSelection]],
    *,
    fee_bps="0",
    min_order_size=None,
    budgets=DEFAULT_BUDGETS,
) -> dict:
    """Full framework report over one shared opportunity set.

    Every market yields exactly four rows (V1, V2, favorite, cash) in
    fixed order; missing arms become explicit ``no_selection`` rows.
    Duplicate or illegal arms raise ValueError (fail-closed).
    """
    detail = {}
    by_arm: dict[str, dict[str, int]] = {
        arm: {"simulated": 0, "hypothetical": 0, "unknown": 0, "cash_baseline": 0}
        for arm in ARMS
    }
    for market_id, sels in opportunities.items():
        seen: dict[str, ArmSelection | None] = {a: None for a in ARMS}
        for s in sels:
            if s.arm not in seen:
                raise ValueError(
                    f"market {market_id}: illegal arm {s.arm!r} (allowed: {ARMS})"
                )
            if seen[s.arm] is not None:
                raise ValueError(f"market {market_id}: duplicate arm {s.arm!r}")
            seen[s.arm] = s
        rows = []
        for arm in ARMS:  # fixed order, exactly four rows per market (B1)
            sel = seen[arm]
            if sel is None:
                if arm == "cash":
                    sel = ArmSelection(arm="cash")  # cash baseline always exists
                else:
                    sel = ArmSelection(arm=arm)  # -> no_selection / unknown
            rows.append(evaluate_arm(sel, budgets=budgets, fee_bps=fee_bps,
                                     min_order_size=min_order_size))
            by_arm[arm][rows[-1]["evidence_class"]] += 1
        detail[market_id] = rows

    n = len(opportunities)
    # machine check: same opportunity set — every arm's denominator is N (B1)
    for arm, counts in by_arm.items():
        if sum(counts.values()) != n:
            raise AssertionError(f"arm {arm}: counts {counts} != N={n}")
        if arm != "cash":
            assert counts["simulated"] == 0, "no positive lineage path exists in A3"

    return {
        "mode": MODE,
        "alpha_claim": ALPHA_CLAIM,
        "boundaries": {
            "simulated_is_offline_math": True,
            "pit_valid_requires_verified_lineage": True,
            "executable_alpha_requires_real_fee_and_order_evidence": True,
            "input_lineage_claims_downgraded_not_honored": True,
        },
        "opportunity_set_size": n,
        "arm_evidence_counts": by_arm,
        "pit_valid_counts": {arm: 0 for arm in NON_CASH_ARMS},
        "pit_valid_zero_reason": (
            "no positive attempt-lineage verification path exists in A3; "
            "input-claimed 'verified' is downgraded (lineage_untrusted)"
        ),
        "cash_is_structural_baseline": True,
        "evidence_source": EVIDENCE_SOURCE,
        "opportunities": detail,
        "fee_model": "flat_bps_assumption",
        "fee_bps": str(fee_bps),
        "budgets": [str(b) for b in budgets],
        "limitations": [
            "tick-size / order-precision rounding not applied",
            "flat fee is an assumption, not the venue schedule (Q3-B gate)",
            "no verified forward-PIT evidence attached to this offline synthetic report",
            "raw_book_valid flags come from raw input (evidence_source=unverified_input)",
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
