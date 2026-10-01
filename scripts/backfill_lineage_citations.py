#!/usr/bin/env python3
"""Backfill proposal_cited_lessons lineage records (issue #353).

2026-10-01: proposal evo-20261001-001 (minimum_top_gap 0.10→0.12) was
generated with schema v1 and cited its hypothesis sources (observational
lessons #2/#8/#12 in memory/patterns/lessons-learned.md) only as free
text. The shadow v1.3.0 (exp-69ec057dae14a186) was therefore created
with a lineage gap: ``record_experiment`` raised LineError ("proposal
has no cited-lessons record") AFTER materialization, warning-only.

This script replays the missing citation record so the lineage chain
Lesson → Proposal → Experiment is complete and the promotion-time
lineage integrity check will pass for exp-69ec057dae14a186.

The citations are recorded as ``citation_kind: "observational"`` refs:
these lessons were never registered/validated in the #215 lesson
registry (they are observational hypotheses), so no validated
validation_id/hash exists. The refs pin the exact human-reviewed
source section (title text + sha256) so the citation is auditable and
immutable. Observational citations are backfill-only: the submission
firewall (submit_proposal.py #353 gate) still requires validated
typed refs for NEW proposals.

Idempotent/replayable: LineageStore.record_proposal and
record_experiment deduplicate identical replays, so this script can
be re-run any number of times with no effect beyond the first run.

Usage (from the repo root, runtime registry)::

    python scripts/backfill_lineage_citations.py \
        --proposal-id evo-20261001-001 \
        --registry-root data/lesson-registry

    # read-only verification (no writes):
    python scripts/backfill_lineage_citations.py \
        --proposal-id evo-20261001-001 \
        --registry-root data/lesson-registry --verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.lessons.lineage import LineageStore, LineageError  # noqa: E402


def _source_hash(statement: str) -> str:
    return "sha256:" + hashlib.sha256(
        statement.encode("utf-8")).hexdigest()


def _observational_ref(lesson_number: int, title: str) -> dict[str, str]:
    return {
        "lesson_id": f"lessons-learned#{lesson_number}",
        "citation_kind": "observational",
        "source": f"memory/patterns/lessons-learned.md#section-{lesson_number}",
        "source_hash": _source_hash(title),
    }


# ── Backfill table (explicit + reviewable; add new entries here) ──────
# Titles are pinned verbatim from memory/patterns/lessons-learned.md
# (2026-10-01 state) so the source_hash is stable and auditable.
BACKFILLS: dict[str, dict] = {
    "evo-20261001-001": {
        "experiment_id": "exp-69ec057dae14a186",
        "rationale": (
            "v1.3.0 hypothesis (minimum_top_gap 0.10→0.12) filters the "
            "0.42-0.55 near-coinflip band; sources are observational "
            "lessons #2/#8/#12 (see 2026-10-01_daily.md)"
        ),
        "lesson_refs": [
            # #2 低概率区间风险（观察）
            _observational_ref(2, "低概率区间风险（观察）"),
            # #8 五五开比赛应跳过（观察）
            _observational_ref(8, "五五开比赛应跳过（观察）"),
            # #12 周末大批量结算的平局集中风险（观察）
            _observational_ref(12, "周末大批量结算的平局集中风险"),
        ],
        # proposal.created_at of evo-20261001-001.json (frozen)
        "at": "2026-10-01T00:00:00+00:00",
    },
}


def _verify_chain(
    lineage: LineageStore, proposal_id: str, experiment_id: str
) -> list[str]:
    """Read-only integrity report mirroring lineage-experiment checks."""
    records = lineage.all_records()
    citations = [
        r for r in records
        if r["record_type"] == "proposal_cited_lessons"
        and r["proposal_id"] == proposal_id
    ]
    experiments = [
        r for r in records
        if r["record_type"] == "experiment_created"
        and r["experiment_id"] == experiment_id
    ]
    lines = [
        f"cited-lessons records for {proposal_id}: {len(citations)}",
    ]
    for c in citations:
        for ref in c["lesson_refs"]:
            lines.append(
                f"  - {ref['lesson_id']} ({ref.get('citation_kind', 'validated')})"
            )
    if experiments:
        e = experiments[0]
        lines.append(
            f"experiment {experiment_id} descends from "
            f"{e['proposal_id']}: OK"
        )
    else:
        lines.append(f"experiment {experiment_id}: MISSING")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--proposal-id", required=True,
                        choices=sorted(BACKFILLS))
    parser.add_argument("--registry-root", type=Path,
                        default=Path("data/lesson-registry"))
    parser.add_argument("--verify", action="store_true",
                        help="read-only: report chain status, write nothing")
    args = parser.parse_args()

    entry = BACKFILLS[args.proposal_id]
    lineage = LineageStore(args.registry_root)

    if args.verify:
        for line in _verify_chain(
            lineage, args.proposal_id, entry["experiment_id"]
        ):
            print(line)
        records = lineage.all_records()
        ok = any(
            r["record_type"] == "proposal_cited_lessons"
            and r["proposal_id"] == args.proposal_id
            for r in records
        ) and any(
            r["record_type"] == "experiment_created"
            and r["experiment_id"] == entry["experiment_id"]
            for r in records
        )
        print("VERIFY:", "PASS" if ok else "FAIL")
        return 0 if ok else 1

    citation = lineage.record_proposal(
        args.proposal_id,
        lesson_refs=entry["lesson_refs"],
        at=entry["at"],
    )
    print("cited-lessons record:", json.dumps(
        {k: citation[k] for k in
         ("record_type", "proposal_id", "at", "record_hash")},
        ensure_ascii=False,
    ))
    try:
        experiment = lineage.record_experiment(
            args.proposal_id,
            experiment_id=entry["experiment_id"],
            at=entry["at"],
        )
        print("experiment record:", json.dumps(
            {k: experiment[k] for k in
             ("record_type", "proposal_id", "experiment_id", "record_hash")},
            ensure_ascii=False,
        ))
    except LineError as exc:
        # The experiment record may already exist from the original run
        # (registered in the tracker but never in the lineage) — or a
        # genuinely foreign descent, which must surface loudly.
        print(f"record_experiment: {exc}", file=sys.stderr)
        return 1
    for line in _verify_chain(
        lineage, args.proposal_id, entry["experiment_id"]
    ):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
