"""Regression tests for issue #142: adjudication-state null case_hash repair.

Root cause: the 2026-09-10 manual adjudication drain marked 20 cases
completed with ``case_hash=None``. Discovery idempotency requires the
stored hash to match the recomputed hash, so those cases were
re-discovered as READY on every run.

Covers:
- ``mark_case_completed`` refuses ``case_hash=None`` (fail-closed guard)
- ``scripts/repair_adjudication_hashes.py`` recomputes hashes from the DB
  and patches completed entries, with backup, dry-run default
- discovery stops re-discovering repaired cases
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.dual_judge import (  # noqa: E402
    DualJudgeResult,
    JudgeOutput,
    mark_case_completed,
)
from scripts.repair_adjudication_hashes import repair_state  # noqa: E402
from scripts.discover_judge_cases import (  # noqa: E402
    _compute_case_hash,
    _parse_cutoff,
    discover_pending_judge_cases,
)


def _make_result(all_succeeded: bool = True) -> DualJudgeResult:
    def _judge(judge_id: str) -> JudgeOutput:
        return JudgeOutput(
            case_id="case-1",
            judge_id=judge_id,
            label="CLEAR",
            confidence=0.8,
            material_evidence_ids=("e1",),
            rationale="ok",
            raw_response="{}",
        )

    return DualJudgeResult(
        case_id="case-1",
        decisions=(_judge("judge-a"), _judge("judge-b")),
        silver=[],
        review=[],
        errors=() if all_succeeded else ("boom",),
    )


def test_mark_case_completed_rejects_none_case_hash(tmp_path):
    state_path = tmp_path / "adjudication-state.json"
    state_path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="case_hash"):
        mark_case_completed("case-1", "1", _make_result(), case_hash=None,
                            state_path=state_path)


def test_mark_case_completed_accepts_explicit_hash(tmp_path):
    state_path = tmp_path / "adjudication-state.json"
    state_path.write_text("{}", encoding="utf-8")
    mark_case_completed("case-1", "1", _make_result(), case_hash="sha256:abcd",
                        state_path=state_path)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["case-1_v1"]["case_hash"] == "sha256:abcd"


def _seed_db(db_path: Path) -> None:
    assessment = {
        "researched_at": "2026-08-28T00:25:00Z",
        "ranking": ["home", "draw", "away"],
        "evidence": [
            {
                "claim": "Home strong",
                "source_url": "https://example.com",
                "source_name": "Example",
                "published_at": "2026-08-27T00:00:00Z",
                "supports": "home",
            }
        ],
    }
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE research_runs ("
        "id TEXT PRIMARY KEY, market_id TEXT, phase TEXT, created_at TEXT,"
        "assessment_json TEXT)"
    )
    conn.execute(
        "INSERT INTO research_runs VALUES (?,?,?,?,?)",
        ("daily-x-m002", "3688206", "T24", "2026-08-28T01:00:00+00:00",
         json.dumps(assessment)),
    )
    conn.commit()
    conn.close()


def test_repair_backfills_null_hashes_with_backup(tmp_path):
    db_path = tmp_path / "trader.db"
    _seed_db(db_path)
    state_path = tmp_path / "adjudication-state.json"
    state_path.write_text(json.dumps({
        "daily-x-m002_v1": {
            "completed": True, "all_succeeded": True,
            "silver_count": 0, "review_count": 1, "error_count": 0,
            "case_hash": None, "template_version": "1",
            "completed_at": "2026-09-10T05:59:38+00:00",
        },
        "keep-uncompleted_v1": {
            "completed": False, "all_succeeded": False,
            "case_hash": None, "template_version": "1",
        },
        "keep-hashed_v1": {
            "completed": True, "all_succeeded": True,
            "case_hash": "sha256:deadbeef", "template_version": "1",
        },
    }), encoding="utf-8")

    # Dry-run: no mutation
    assert repair_state(db_path, state_path, apply=False) == 0
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["daily-x-m002_v1"]["case_hash"] is None

    # Apply: only the null-hash completed entry is patched
    assert repair_state(db_path, state_path, apply=True) == 0
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assessment = json.loads(json.dumps({
        "researched_at": "2026-08-28T00:25:00Z",
        "ranking": ["home", "draw", "away"],
        "evidence": [{
            "claim": "Home strong",
            "source_url": "https://example.com",
            "source_name": "Example",
            "published_at": "2026-08-27T00:00:00Z",
            "supports": "home",
        }],
    }))
    raw = json.dumps(assessment)
    cutoff = _parse_cutoff(assessment)
    expected = _compute_case_hash(
        "daily-x-m002", "3688206", "T24", cutoff, raw)
    assert state["daily-x-m002_v1"]["case_hash"] == expected
    assert state["keep-uncompleted_v1"]["case_hash"] is None
    assert state["keep-hashed_v1"]["case_hash"] == "sha256:deadbeef"
    backups = list(tmp_path.glob("adjudication-state.json.bak-*"))
    assert len(backups) == 1


def test_discovery_skips_repaired_case(tmp_path, monkeypatch):
    """End-to-end: after repair, discovery no longer re-discovers the case."""
    db_path = tmp_path / "trader.db"
    _seed_db(db_path)
    state_path = tmp_path / "adjudication-state.json"
    state_path.write_text(json.dumps({
        "daily-x-m002_v1": {
            "completed": True, "all_succeeded": True,
            "case_hash": None, "template_version": "1",
        },
    }), encoding="utf-8")
    judges_dir = tmp_path / "judges"
    judges_dir.mkdir()

    monkeypatch.setattr(
        "trader.dbpaths.guard_live_db", lambda *a, **k: None)
    pending = discover_pending_judge_cases(
        db_path=db_path,
        judges_dir=judges_dir,
        completion_state_path=state_path,
        template_version="1",
    )
    ready_ids = [c["case_id"] for c in pending
                 if c.get("status") == "PENDING"]
    assert "daily-x-m002" in ready_ids, (
        "precondition: null-hash completed entry is wrongly re-discovered")

    assert repair_state(db_path, state_path, apply=True) == 0

    pending = discover_pending_judge_cases(
        db_path=db_path,
        judges_dir=judges_dir,
        completion_state_path=state_path,
        template_version="1",
    )
    ready_ids = [c["case_id"] for c in pending
                 if c.get("status") == "PENDING"]
    assert "daily-x-m002" not in ready_ids, (
        "after repair the completed case must be skipped")
