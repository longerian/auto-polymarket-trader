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

P2-3 (PR #355 review): ``source_hash`` pins the FULL source section
(heading line + complete body text, verbatim from
memory/patterns/lessons-learned.md at the 2026-10-01 state) — not
just the title stem. Any body drift in the cited section is therefore
detectable against the frozen copy below. The section text is pinned
in this script (auditable), so the hash is stable regardless of later
edits to the source file.

``--recompute`` rewrites an EXISTING citation record in place with the
refs currently defined in this script's BACKFILLS table (used when the
pinning algorithm changes, e.g. the P2-3 title-stem → full-section
migration) and rebuilds the hash chain of the whole file. It refuses to
run on a store that has no existing record for the proposal (use the
normal backfill mode then). This is the ONLY sanctioned mutation of a
historical lineage record.

Usage (from the repo root, runtime registry)::

    python scripts/backfill_lineage_citations.py \
        --proposal-id evo-20261001-001 \
        --registry-root data/lesson-registry

    # recompute the citation refs after a pinning-algorithm change
    # (rewrites the record in place, rebuilds the hash chain):
    python scripts/backfill_lineage_citations.py \
        --proposal-id evo-20261001-001 \
        --registry-root data/lesson-registry --recompute

    # read-only verification (no writes):
    python scripts/backfill_lineage_citations.py \
        --proposal-id evo-20261001-001 \
        --registry-root data/lesson-registry --verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.lessons.lineage import (  # noqa: E402
    LineageError,
    LineageStore,
    _canonical,
    _record_hash,
)


def _source_hash(section_text: str) -> str:
    """sha256 over the FULL pinned section text (heading + body)."""
    return "sha256:" + hashlib.sha256(
        section_text.strip().encode("utf-8")).hexdigest()


def _observational_ref(
    lesson_number: int, heading: str, body: str
) -> dict[str, str]:
    # P2-3: pin heading + full body so section drift is detectable.
    return {
        "lesson_id": f"lessons-learned#{lesson_number}",
        "citation_kind": "observational",
        "source": f"memory/patterns/lessons-learned.md#section-{lesson_number}",
        "source_hash": _source_hash(heading + "\n" + body),
    }


# ── Backfill table (explicit + reviewable; add new entries here) ──────
# P2-3 (PR #355 review): the FULL sections (heading + body) are pinned
# verbatim from memory/patterns/lessons-learned.md so source_hash pins the
# entire section — not only the title — and later body drift in the cited
# sections is detectable against this frozen copy.
#
# 2026-10-16 re-pin (issue #425, 方案 B): the pinned sections now contain
# ONLY adjudicated, low-frequency conclusions. Daily-updated evidence
# lines and all quantitative stats moved to memory/patterns/lesson-stats.md
# (the unpinned daily ledger), so the daily review run + auto-backup no
# longer drift these hashes. Re-pin precedent: 5724ca4 / PR #424.
BACKFILLS: dict[str, dict] = {
    "evo-20261001-001": {
        "experiment_id": "exp-69ec057dae14a186",
        "rationale": (
            "v1.3.0 hypothesis (minimum_top_gap 0.10→0.12) filters the "
            "0.42-0.55 near-coinflip band; sources are observational "
            "lessons #2/#8/#12 (see 2026-10-01_daily.md)"
        ),
        "lesson_refs": [
            # #2 低概率区间风险（观察）— adjudicated-only section pinned
            # (#425: daily evidence feed lives in lesson-stats.md)
            _observational_ref(
                2,
                '### 2. 低概率区间风险（观察）',
                '- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）\n- 9/5 批次：Newcastle 0.46 ❌、Fiorentina 0.42 ❌、Fulham 0.44 ❌、Nice 0.46 ❌；9/11 Union Berlin 0.43 ❌；9/12 批次 0.42-0.55 带密集 miss；9/13 反例：Levante-Barcelona 0.84 ✅、Real Sociedad-Atlético 0.45 ✅\n- **9/21 批证据**：中低带密集 miss 再现——Fiorentina-Napoli 0.44 ❌、Nice-Lille 0.44 ❌、Fulham-Man Utd 0.49 ❌、Schalke-Elversberg 0.50 ❌、Frosinone-Como 0.65 ❌、Paderborn-Hoffenheim 0.57 ❌；命中侧 Bournemouth-Liverpool 0.43 ✅、Getafe 0.48 ✅ 说明仍属"中带+对手质量"组合问题而非单纯概率带\n- **已裁定（2026-10-01）**：该观察作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）；此后每日带日期证据一律记入 lesson-stats.md 的 #2 feed（#425 分离），本节不再追加',
            ),
            # #8 五五开比赛应跳过（观察）— adjudicated-only section pinned
            _observational_ref(
                8,
                '### 8. 五五开比赛应跳过（观察）',
                '- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）\n- **已裁定（2026-10-01）**：与 #2 同源进入 v1.3.0 shadow 的 hypothesis 参考；此后每日带日期证据一律记入 lesson-stats.md 的 #8 feed（#425 分离），本节不再追加',
            ),
            # #12 周末大批量结算的平局集中风险 — adjudicated-only section pinned
            _observational_ref(
                12,
                '### 12. 周末大批量结算的平局集中风险（2026-09-06 新增；2026-09-13 强证据；2026-10-12 五次复现）',
                '- 9/5 周六 18 场 7 平局；9/12 周六 16 场再现 7 平局；9/20（周日）16 市场 5 平局；10/10-11 周末批与 10/11 周日档继续 draw 集中\n- **观察假设**: 周末跨联赛大批（≥10 场）场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）\n- 与 #2 一并作为 v1.3.0 shadow 的 hypothesis 参考\n- **已裁定（2026-10-01）**：draw 集中风险定性为周末联赛批现象；此后每日带日期证据/反向注记一律记入 lesson-stats.md 的 #12 feed（#425 分离），本节不再追加',
            ),
        ],
        # proposal.created_at of evo-20261001-001.json (frozen)
        "at": "2026-10-01T00:00:00+00:00",
    },
}


def _pinned_sections_from_file(path: Path) -> dict[int, str]:
    """Extract `### N. ...` sections (heading + body) from the lessons file.

    Mirrors the parsing in tests/test_i425_stats_pin_split.py so the
    fail-soft backup-time check (backup_memory.sh, issue #425 follow-up)
    sees exactly what the CI drift check sees.
    """
    out: dict[int, list[str]] = {}
    current: int | None = None
    for line in path.read_text(encoding="utf-8").split("\n"):
        m = re.match(r"^(### \d+(?:\.\d+)?\. )", line)
        if m:
            current = int(float(line.split()[1].rstrip(".")))
            out[current] = [line]
        elif current is not None:
            if line.startswith("#"):
                current = None
            else:
                out[current].append(line)
    return {
        n: "\n".join(lines).rstrip("\n") for n, lines in out.items()
    }


def _verify_pins(
    lineage: LineageStore, proposal_id: str, lessons_path: Path
) -> list[str]:
    """Compare pinned-section hashes of the LIVE lessons file against the
    citation record in lineage.jsonl (falling back to BACKFILLS).

    Fail-soft by design: callers print WARN lines and keep going (the
    21:05 auto-backup must never be blocked), but a mismatch means the
    repo-side lessons file no longer matches the pinned lineage record —
    almost always the workspace copy was not flipped after a re-pin merge
    (see docs/evolution/self-evolution-runbook.md, 「合并后翻转」).
    """
    entry = BACKFILLS[proposal_id]
    expected: dict[str, str] = {}
    for r in lineage.all_records():
        if (
            r["record_type"] == "proposal_cited_lessons"
            and r["proposal_id"] == proposal_id
        ):
            expected = {
                ref["lesson_id"]: ref["source_hash"]
                for ref in r["lesson_refs"]
            }
            break
    if not expected:
        expected = {
            ref["lesson_id"]: ref["source_hash"]
            for ref in entry["lesson_refs"]
        }
    sections = _pinned_sections_from_file(lessons_path)
    lines = []
    mismatch = False
    for lesson_id, want in sorted(expected.items()):
        n = int(lesson_id.split("#")[1])
        got = _source_hash(sections[n]) if n in sections else "<missing>"
        ok = got == want
        mismatch = mismatch or not ok
        lines.append(
            f"  {'OK ' if ok else 'DRIFT'} {lesson_id}: "
            f"file={got[:19]}… lineage={want[:19]}…"
        )
    lines.insert(0, "VERIFY-PINS: " + ("FAIL" if mismatch else "PASS"))
    if mismatch:
        lines.append(
            "WARN: workspace 翻转未执行，见 runbook "
            "(docs/evolution/self-evolution-runbook.md 「合并后翻转」)"
        )
    return lines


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
    parser.add_argument("--verify-pins", action="store_true",
                        help="read-only: compare pinned-section hashes of "
                             "memory/patterns/lessons-learned.md against "
                             "the lineage citation record; WARN-only, "
                             "always exit 0 (fail-soft for auto-backup)")
    parser.add_argument("--recompute", action="store_true",
                        help="rewrite the existing citation record in place "
                             "with the current BACKFILLS refs and rebuild "
                             "the hash chain (pinning-algorithm migration)")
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

    if args.verify_pins:
        # #425 follow-up P2-2: fail-soft pinned-section consistency check
        # invoked by backup_memory.sh (workspace cron, 21:05 daily).
        for line in _verify_pins(
            lineage, args.proposal_id, ROOT / "memory" / "patterns"
            / "lessons-learned.md"
        ):
            print(line)
        return 0

    if args.recompute:
        # P2-3 migration path: rewrite the existing citation record with
        # the CURRENT refs (full-section pinning) and rebuild the chain.
        records = lineage.all_records()  # also validates the current chain
        found = False
        for i, r in enumerate(records):
            if (
                r["record_type"] == "proposal_cited_lessons"
                and r["proposal_id"] == args.proposal_id
            ):
                if r["lesson_refs"] == entry["lesson_refs"]:
                    print("recompute: refs already current, nothing to do")
                    return 0
                r["lesson_refs"] = [dict(ref) for ref in entry["lesson_refs"]]
                found = True
                break
        if not found:
            print(
                "recompute: no existing citation record for "
                f"{args.proposal_id} — run the normal backfill mode first",
                file=sys.stderr,
            )
            return 1
        prev = None
        with lineage.path.open("w", encoding="utf-8") as fh:
            for r in records:
                r.pop("record_hash", None)
                r["prev_record_hash"] = prev
                prev = _record_hash(r)
                r["record_hash"] = prev
                fh.write(_canonical(r) + "\n")
        print(
            f"recomputed citation record for {args.proposal_id}; "
            f"chain rebuilt ({len(records)} records)"
        )
        lineage.all_records()  # fail loudly if the rebuilt chain is broken
        for line in _verify_chain(
            lineage, args.proposal_id, entry["experiment_id"]
        ):
            print(line)
        return 0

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
    except LineageError as exc:  # P2-3 fix: was a latent NameError ("LineError")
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
