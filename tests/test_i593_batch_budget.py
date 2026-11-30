"""Issue #593 regression: judge batch budget must survive suppression.

Production failure (since 2026-09-20): the nightly cron calls
``prepare_dual_judge.py --max-batch 6``; discovery truncated its PENDING
queue to 6 rows BEFORE the plan's Issue #478 identity layer ran. The six
rows were drifting ``-t24-<hash>`` siblings of already-judged cases, so
the registry correctly suppressed all of them — and the batch budget was
consumed by rows that would never spawn. Result: ``ready=0`` every night
(zero judge dispatch) while genuinely new cases sat undiscovered behind
the truncation point.

Pinned here:

1. **P1 budget semantics**: ``max_batch`` counts only post-suppression
   spawn entries (batch budget == actual spawn count). Suppressed
   siblings never consume budget; real cases behind them still enter the
   plan.
2. **Budget clamp parity**: negative/None/oversized values clamp exactly
   like discovery's own hard cap; ``0`` queues nothing.
3. **Suppression bookkeeping under a full budget**: the loop keeps
   walking after the budget is reached so ``identity_suppressed`` stays
   complete (report accuracy, dry-run parity).
4. **P2 unjudgeable plan-side dedup**: terminal (previously reported)
   discovery-level UNJUDGEABLE entries are excluded from the nightly
   plan's ``unjudgeable`` list; only the delta travels, plus a
   ``unjudgeable_deferred`` counter. A missing report file disables the
   dedup (all entries listed — the pre-#593 behaviour).
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.prepare_dual_judge import (  # noqa: E402
    _canonical_frozen,
    build_judge_task_plan,
    semantic_case_key,
    write_identity_registry,
)

CUTOFF = "2026-09-18T12:06:15.781020+00:00"


# ---------------------------------------------------------------------------
# hermetic fixtures
# ---------------------------------------------------------------------------

def _assessment(claim: str = "Home starter available") -> dict:
    return {
        "cutoff_at": CUTOFF,
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": [
            {
                "claim": claim,
                "source_url": "https://club.example/a",
                "source_name": "Club",
                "published_at": "2026-09-18T08:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": [],
    }


# 4 drifting siblings of daily-20260918 (all registry-judged → suppressed),
# ordered FIRST in created_at so the pre-fix discovery truncation would
# eat any budget with them.
SIBLINGS = [
    ("daily-20260918T000408Z-m007-t24-c729e91898a5", "4273050"),
    ("daily-20260918T000408Z-m009-t24-399737eecd68", "4273069"),
    ("daily-20260918T000408Z-m019-t24-a11223344556", "4273087"),
    ("daily-20260918T000408Z-m021-t24-b99887766554", "4277528"),
]
# 3 genuinely new cases, different markets (nothing judges/suppresses them).
REAL = [
    ("daily-20261001T000000Z-m000-t24-real0", "900000"),
    ("daily-20261001T000000Z-m001-t24-real1", "900001"),
    ("daily-20261001T000000Z-m002-t24-real2", "900002"),
]


def _env(tmp_path: Path, rows: list[tuple[str, str, dict]]) -> tuple[Path, Path]:
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE research_runs ("
        "id TEXT PRIMARY KEY, market_id TEXT NOT NULL, phase TEXT NOT NULL, "
        "created_at TEXT NOT NULL, assessment_json TEXT NOT NULL)"
    )
    for i, (case_id, market_id, assessment) in enumerate(rows):
        conn.execute(
            "INSERT INTO research_runs VALUES (?,?,?,?,?)",
            (
                case_id,
                market_id,
                "t24",
                f"2026-09-18T1{i}:00:00Z",
                json.dumps(assessment, ensure_ascii=False),
            ),
        )
    conn.commit()
    conn.close()
    bench = tmp_path / "bench"
    (bench / "judges").mkdir(parents=True)
    state = tmp_path / "state.json"
    state.write_text("{}", encoding="utf-8")
    return db, bench


def _registry_with_judged_siblings(
    bench: Path, siblings: list[tuple[str, str]]
) -> None:
    """Pre-pin the siblings' semantic identities as judged (the #478
    contract), so the plan's identity layer suppresses them."""
    reg: dict = {}
    for case_id, market_id in siblings:
        entry = _canonical_frozen(
            {
                "cutoff_at": CUTOFF,
                "ranking": ["home", "draw", "away"],
                "confidence": "high",
                "evidence": _assessment()["evidence"],
                "id": case_id,
                "case_id": case_id,
                "market_id": market_id,
                "phase": "t24",
                "created_at": "2026-09-18T10:00:00Z",
                "template_version": "1",
                "status": "PENDING",
            }
        )
        reg[semantic_case_key(case_id, market_id, CUTOFF)] = {
            "case_id": case_id,
            "case_hash": None,
            "market_id": market_id,
            "cutoff_at": CUTOFF,
            "judged": True,
            "case": entry,
        }
    reg["schema_version"] = 1
    write_identity_registry(bench / "case-identity-registry.json", reg)


def _rows() -> list[tuple[str, str, dict]]:
    # Siblings FIRST (earliest created_at) — this ordering is the trap the
    # pre-#593 discovery truncation fell into.
    rows = [(cid, mid, _assessment()) for cid, mid in SIBLINGS]
    rows += [(cid, mid, _assessment()) for cid, mid in REAL]
    return rows


# ---------------------------------------------------------------------------
# P1: budget counts post-suppression spawn entries only
# ---------------------------------------------------------------------------

class TestBatchBudgetSurvivesSuppression:
    def test_budget_not_eaten_by_suppressed_siblings(self, tmp_path):
        """The production trap: 4 registry-suppressed siblings ordered
        before 3 real cases. max_batch=2 must yield TWO REAL cases in
        ready — pre-#593 it yielded zero (the budget was consumed by
        rows the plan then suppressed)."""
        db, bench = _env(tmp_path, _rows())
        _registry_with_judged_siblings(bench, SIBLINGS)

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=2,
        )
        assert plan["counts"]["ready"] == 2
        ready_ids = [c["case_id"] for c in plan["cases"]]
        # REAL cases enter the plan; suppressed siblings never do.
        assert ready_ids == [REAL[0][0], REAL[1][0]]
        for cid, _ in SIBLINGS:
            assert cid not in ready_ids
        # Suppression bookkeeping is complete (all 4 siblings recorded).
        assert len(plan["identity_suppressed"]) == 4

    def test_full_budget_keeps_suppression_bookkeeping(self, tmp_path):
        """With the budget exhausted (max_batch smaller than the real
        backlog), the loop must keep walking: remaining siblings still get
        identity_suppressed entries so the nightly report stays truthful
        (and dry-run parity holds)."""
        db, bench = _env(tmp_path, _rows())
        _registry_with_judged_siblings(bench, SIBLINGS)

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=1,
        )
        assert plan["counts"]["ready"] == 1
        assert len(plan["identity_suppressed"]) == 4

    def test_budget_exactly_backlog(self, tmp_path):
        db, bench = _env(tmp_path, _rows())
        _registry_with_judged_siblings(bench, SIBLINGS)

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=3,
        )
        assert plan["counts"]["ready"] == 3
        assert [c["case_id"] for c in plan["cases"]] == [
            cid for cid, _ in REAL
        ]

    def test_budget_none_uses_hard_cap(self, tmp_path):
        """max_batch=None clamps to the discovery hard cap (20), applied
        post-suppression — same semantics, different layer."""
        db, bench = _env(tmp_path, _rows())
        _registry_with_judged_siblings(bench, SIBLINGS)

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
        )
        assert plan["counts"]["ready"] == 3

    @pytest.mark.parametrize("requested", [0, -1, -5])
    def test_zero_or_negative_budget_queues_nothing(self, tmp_path, requested):
        """Parity with discovery clamping: 0/negative never disables the
        cap — it queues nothing (plan stays a deterministic NOOP)."""
        db, bench = _env(tmp_path, _rows())
        _registry_with_judged_siblings(bench, SIBLINGS)

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=requested,
        )
        assert plan["counts"]["ready"] == 0
        # Bookkeeping still complete even with an empty budget.
        assert len(plan["identity_suppressed"]) == 4

    def test_no_suppression_budget_passes_through(self, tmp_path):
        """No registry, no siblings: the plan is a plain materialization
        and max_batch caps the ready list exactly as before."""
        db, bench = _env(tmp_path, [(cid, mid, _assessment()) for cid, mid in REAL])

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=2,
        )
        assert plan["counts"]["ready"] == 2
        assert [c["case_id"] for c in plan["cases"]] == [
            REAL[0][0], REAL[1][0]
        ]


# ---------------------------------------------------------------------------
# P2: unjudgeable plan-side dedup against the discovery report
# ---------------------------------------------------------------------------

_UNJ_ASSESSMENT = {
    # No pre-cutoff evidence → classify_case: UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE
    "cutoff_at": CUTOFF,
    "ranking": ["home", "draw", "away"],
    "confidence": "high",
    "evidence": [
        {
            "claim": "post-cutoff only",
            "source_url": "https://club.example/b",
            "source_name": "Club",
            "published_at": "2026-12-01T00:00:00Z",
        },
    ],
}


class TestUnjudgeableDeltaReporting:
    def _rows_with_unjudgeable(self) -> list[tuple[str, str, dict]]:
        rows = [(cid, mid, _assessment()) for cid, mid in REAL]
        # Two discovery-level unjudgeable rows: one already reported (the
        # legacy 46-case situation), one brand new.
        rows.append(("daily-20260828T000518Z-m011", "3621998", _UNJ_ASSESSMENT))
        rows.append(("daily-20260930T000000Z-m999", "7100001", _UNJ_ASSESSMENT))
        return rows

    def test_reported_unjudgeable_excluded_delta_listed(self, tmp_path):
        db, bench = _env(tmp_path, self._rows_with_unjudgeable())
        (bench / "unjudgeable-cases.json").write_text(
            json.dumps(
                [
                    {
                        "case_id": "daily-20260828T000518Z-m011",
                        "reason": "UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE",
                    }
                ]
            ),
            encoding="utf-8",
        )

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=6,
        )
        # Only the NEW unjudgeable case is listed.
        listed_ids = [u["case_id"] for u in plan["unjudgeable"]]
        assert listed_ids == ["daily-20260930T000000Z-m999"]
        assert plan["counts"]["unjudgeable"] == 1
        # The terminal legacy entry is counted as deferred, not dropped
        # silently.
        assert plan["unjudgeable_deferred"] == 1
        # Real cases unaffected.
        assert plan["counts"]["ready"] == 3
        # Non-dry-run: the report is refreshed with the FULL set so the
        # dedup is self-sustaining across nights (the cron path is
        # prepare, not discovery's CLI writer).
        report = json.loads(
            (bench / "unjudgeable-cases.json").read_text(encoding="utf-8")
        )
        report_ids = {e["case_id"] for e in report}
        assert report_ids == {
            "daily-20260828T000518Z-m011",
            "daily-20260930T000000Z-m999",
        }

    def test_dry_run_leaves_report_untouched(self, tmp_path):
        db, bench = _env(tmp_path, self._rows_with_unjudgeable())
        original = "[{\"case_id\": \"legacy\", \"reason\": \"x\"}]"
        (bench / "unjudgeable-cases.json").write_text(original, encoding="utf-8")

        build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=6,
            dry_run=True,
        )
        assert (
            bench / "unjudgeable-cases.json"
        ).read_text(encoding="utf-8") == original

    def test_missing_report_disables_dedup(self, tmp_path):
        """No discovery report on disk (fresh bench / tests): every
        unjudgeable entry is listed — exactly the pre-#593 behaviour.
        The optimization must never fail closed."""
        db, bench = _env(tmp_path, self._rows_with_unjudgeable())

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=6,
        )
        listed_ids = {u["case_id"] for u in plan["unjudgeable"]}
        assert listed_ids == {
            "daily-20260828T000518Z-m011",
            "daily-20260930T000000Z-m999",
        }
        assert plan["unjudgeable_deferred"] == 0

    def test_corrupt_report_disables_dedup(self, tmp_path):
        db, bench = _env(tmp_path, self._rows_with_unjudgeable())
        (bench / "unjudgeable-cases.json").write_text("{not json", encoding="utf-8")

        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=6,
        )
        assert plan["counts"]["unjudgeable"] == 2
        assert plan["unjudgeable_deferred"] == 0

    def test_plan_side_unjudgeable_reasons_never_deduped(self, tmp_path):
        """Fail-safe direction check: unjudgeable classifications minted
        INSIDE the plan loop (packet collapse / integrity) are runtime
        decisions, not terminal history — they must never be deduped away
        (they are not in the discovery report, so they can't be, but pin
        the contract explicitly)."""
        rows = [(cid, mid, _assessment()) for cid, mid in REAL]
        db, bench = _env(tmp_path, rows)
        # A discovery report listing a real case's id must not affect the
        # plan loop's own unjudgeable bookkeeping for it.
        (bench / "unjudgeable-cases.json").write_text(
            json.dumps([{"case_id": REAL[0][0], "reason": "UNJUDGEABLE_X"}]),
            encoding="utf-8",
        )
        plan, _ = build_judge_task_plan(
            db,
            bench,
            bootstrap_state=True,
            completion_state_path=tmp_path / "state.json",
            max_batch=6,
        )
        assert plan["counts"]["ready"] == 3
        assert plan["counts"]["unjudgeable"] == 0
