#!/usr/bin/env python3
"""CLI entry for the harness-level evolution loop (issue #107).

Runs one propose→evaluate→decide cycle per proposal in the input JSON
file. Default-off: the whole loop no-ops (zero writes) unless the
sentinel ``data/evolution/harness-loop.enabled`` exists.

Usage:
    python scripts/run_harness_evolution.py \
        --db data/trader.db --proposals data/evolution/harness-proposals.json

Proposals file format (list):
    [
      {
        "target": "rubric",                     # prompt | rubric | harness
        "mutation_description": "tighten veto rubric wording",
        "child_variant": {"rubric.md": "..."},   # full variant snapshot
        "proposer_trace_id": "trace-42",
        "fitness_before": 0.41,                  # paired-eval scalars
        "fitness_after": 0.53                    # (comparable via #104
      }                                          #  provenance)
    ]

Semantic boundary: strategy-parameter evolution must NOT be proposed
here — strategy targets are rejected and recorded as negative results.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.dbpaths import resolve_db_path  # noqa: E402
from trader.harness_evolution import (  # noqa: E402
    HarnessEvolutionLoop,
    HarnessProposal,
    is_harness_loop_enabled,
)
from trader.storage import Storage  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Harness-level evolution loop (issue #107, default-off)."
    )
    parser.add_argument("--db", default=None, type=Path)
    parser.add_argument(
        "--proposals",
        type=Path,
        required=True,
        help="JSON file with harness mutation proposals",
    )
    parser.add_argument("--min-improvement", type=float, default=0.0)
    parser.add_argument(
        "--sentinel",
        type=Path,
        default=None,
        help="Override activation sentinel path (default: "
        "data/evolution/harness-loop.enabled)",
    )
    args = parser.parse_args()

    if not is_harness_loop_enabled(args.sentinel):
        print(
            json.dumps(
                {
                    "harness_evolution": {
                        "status": "disabled",
                        "message": "harness evolution loop is default-off; "
                        "create data/evolution/harness-loop.enabled "
                        "to activate",
                    }
                },
                indent=2,
            )
        )
        return 0

    raw = json.loads(args.proposals.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        print("proposals file must contain a JSON list", file=sys.stderr)
        return 2

    storage = Storage.open(resolve_db_path(args.db))
    try:
        storage.initialize()
        # PR #180 review P3-7: no hardcoded enabled=True — pass the
        # sentinel path through and let the loop decide for itself,
        # eliminating the TOCTOU window between the CLI check above
        # (messaging only) and the loop's write gate.
        loop = HarnessEvolutionLoop(
            storage,
            min_improvement=args.min_improvement,
            sentinel=args.sentinel,
        )
        outcomes = []
        for item in raw:
            # PR #180 review P2-2: per-proposal isolation — one broken
            # proposal (missing key, unexpected loop error) must not
            # abort the remaining proposals.
            try:
                proposal = HarnessProposal(
                    target=str(item["target"]),
                    mutation_description=str(item["mutation_description"]),
                    child_variant=item.get("child_variant"),
                    proposer_trace_id=item.get("proposer_trace_id"),
                    fitness_before=item.get("fitness_before"),
                    fitness_after=item.get("fitness_after"),
                )
                outcome = loop.run_proposal(proposal)
                outcomes.append(
                    {
                        "status": outcome.status,
                        "child_revision": outcome.child_revision,
                        "rejection_reason": (
                            outcome.event.rejection_reason
                            if outcome.event
                            else None
                        ),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - isolate one item
                outcomes.append(
                    {
                        "status": "error",
                        "child_revision": None,
                        "rejection_reason": (
                            f"proposal processing error: {exc!r}"
                        ),
                    }
                )
        print(json.dumps({"harness_evolution": {"status": "ran", "outcomes": outcomes}}, indent=2))
        return 0
    finally:
        storage.close()


if __name__ == "__main__":
    sys.exit(main())
