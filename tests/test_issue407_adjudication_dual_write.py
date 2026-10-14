"""Issue #407: human adjudication dual-write (ledger + review file).

Covers: apply_human_adjudication happy path, fail-closed guards
(bad label / missing ledger entry / missing review file / bad review shape),
idempotent re-apply, atomicity (no .tmp residue), and the
check_adjudication_consistency drift detector (both directions).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.dual_judge import (
    apply_human_adjudication,
    check_adjudication_consistency,
)


@pytest.fixture()
def bench(tmp_path: Path) -> Path:
    """Minimal bench root: one completed ledger entry + its review file."""
    root = tmp_path / "research-bench"
    (root / "review").mkdir(parents=True)
    key = "daily-20261001T000000Z-m001_v1"
    state = {
        key: {
            "completed": True,
            "all_succeeded": True,
            "review_count": 1,
            "error_count": 0,
            "case_hash": "sha256:abc",
            "template_version": "1",
            "completed_at": "2026-10-01T01:00:00+00:00",
        }
    }
    (root / "adjudication-state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    review = [{
        "case_id": "daily-20261001T000000Z-m001",
        "judges": [
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.78},
            {"judge_id": "judge-b", "label": "WATCH", "confidence": 0.72},
        ],
        "reason": "judge_disagreement",
    }]
    (root / "review" / f"{key}.json").write_text(
        json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


KEY = "daily-20261001T000000Z-m001_v1"


def _ledger(bench: Path) -> dict:
    return json.loads(
        (bench / "adjudication-state.json").read_text(encoding="utf-8"))


def _review(bench: Path) -> list:
    return json.loads(
        (bench / "review" / f"{KEY}.json").read_text(encoding="utf-8"))


class TestApplyHappyPath:
    def test_dual_write_both_sides(self, bench: Path):
        adj = apply_human_adjudication(
            KEY, "WATCH", "分歧;单源从严",
            bench_root=bench,
            authorized="2026-10-15 Discord #evolve 用户授权代裁",
            adjudicated_at="2026-10-15T00:00:00+00:00",
        )
        assert adj["final_label"] == "WATCH"
        entry = _ledger(bench)[KEY]
        assert entry["human_adjudication"] == "WATCH"
        assert entry["human_adjudicated_at"] == "2026-10-15T00:00:00+00:00"
        assert "单源从严" in entry["adjudication_note"]
        assert "用户授权代裁" in entry["adjudication_note"]
        cases = _review(bench)
        assert cases[0]["adjudication"]["final_label"] == "WATCH"
        assert cases[0]["adjudication"]["adjudicated_at"] == adj["adjudicated_at"]

    def test_reapply_is_idempotent(self, bench: Path):
        apply_human_adjudication(KEY, "CLEAR", "first", bench_root=bench,
                                 adjudicated_at="2026-10-15T00:00:00+00:00")
        apply_human_adjudication(KEY, "CLEAR", "second", bench_root=bench,
                                 adjudicated_at="2026-10-15T01:00:00+00:00")
        entry = _ledger(bench)[KEY]
        assert entry["human_adjudication"] == "CLEAR"
        assert entry["human_adjudicated_at"] == "2026-10-15T01:00:00+00:00"
        assert _review(bench)[0]["adjudication"]["note"] == "second"

    def test_no_tmp_residue_after_write(self, bench: Path):
        apply_human_adjudication(KEY, "CLEAR", "note", bench_root=bench)
        files = list(bench.rglob("*.tmp"))
        assert files == []


class TestApplyFailClosed:
    def test_invalid_label_rejected(self, bench: Path):
        with pytest.raises(ValueError, match="invalid final_label"):
            apply_human_adjudication(KEY, "MAYBE", "x", bench_root=bench)

    def test_missing_ledger_entry_rejected(self, bench: Path):
        with pytest.raises(ValueError, match="missing"):
            apply_human_adjudication(
                "daily-20990101T000000Z-m999_v1", "CLEAR", "x",
                bench_root=bench)

    def test_uncompleted_entry_rejected(self, bench: Path):
        state = _ledger(bench)
        state[KEY]["completed"] = False
        (bench / "adjudication-state.json").write_text(
            json.dumps(state), encoding="utf-8")
        with pytest.raises(ValueError, match="not completed"):
            apply_human_adjudication(KEY, "CLEAR", "x", bench_root=bench)

    def test_missing_review_file_rejected(self, bench: Path):
        (bench / "review" / f"{KEY}.json").unlink()
        with pytest.raises(FileNotFoundError, match="review file not found"):
            apply_human_adjudication(KEY, "CLEAR", "x", bench_root=bench)

    def test_bad_review_shape_rejected_and_ledger_untouched(
            self, bench: Path):
        before = _ledger(bench)[KEY]
        (bench / "review" / f"{KEY}.json").write_text(
            json.dumps({"unexpected": "shape"}), encoding="utf-8")
        with pytest.raises(ValueError, match="unexpected shape"):
            apply_human_adjudication(KEY, "CLEAR", "x", bench_root=bench)
        after = _ledger(bench)[KEY]
        assert after == before  # no partial ledger-only write


class TestConsistencyCheck:
    def test_consistent_state_reports_no_drift(self, bench: Path):
        apply_human_adjudication(KEY, "CLEAR", "n", bench_root=bench)
        assert check_adjudication_consistency(bench) == []

    def test_review_missing_is_drift(self, bench: Path):
        apply_human_adjudication(KEY, "CLEAR", "n", bench_root=bench)
        (bench / "review" / f"{KEY}.json").unlink()
        drifts = check_adjudication_consistency(bench)
        assert drifts == [{"key": KEY, "kind": "review_file_missing"}]

    def test_label_mismatch_is_drift(self, bench: Path):
        apply_human_adjudication(KEY, "CLEAR", "n", bench_root=bench)
        cases = _review(bench)
        cases[0]["adjudication"]["final_label"] = "WATCH"
        (bench / "review" / f"{KEY}.json").write_text(
            json.dumps(cases), encoding="utf-8")
        drifts = check_adjudication_consistency(bench)
        assert drifts and drifts[0]["kind"] == "label_mismatch"

    def test_review_without_ledger_is_drift(self, bench: Path):
        apply_human_adjudication(KEY, "CLEAR", "n", bench_root=bench)
        state = _ledger(bench)
        for f in ("human_adjudication", "human_adjudicated_at",
                  "adjudication_note"):
            state[KEY].pop(f, None)
        (bench / "adjudication-state.json").write_text(
            json.dumps(state), encoding="utf-8")
        drifts = check_adjudication_consistency(bench)
        assert drifts == [{"key": KEY, "kind": "ledger_adjudication_missing"}]

    def test_pending_case_without_review_adjudication_is_clean(
            self, bench: Path):
        # judge verdicts exist but nobody adjudicated: not drift, just pending
        assert check_adjudication_consistency(bench) == []
