"""Issue #407: human adjudication dual-write (ledger + review file).

Covers: apply_human_adjudication happy path (incl. bare case-id
resolution and ambiguity rejection), fail-closed guards (bad label /
missing ledger entry / uncompleted entry / missing review file / bad
review shape / no matching entry), idempotent re-apply, multi-variant
isolation, atomicity (no .tmp residue, second-write failure leaves the
error loud), and the check_adjudication_consistency drift detector
(both directions, zero false positives on pending cases).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import trader.dual_judge as dj
from trader.dual_judge import (
    apply_human_adjudication,
    check_adjudication_consistency,
)


def _mk_entry(completed: bool = True) -> dict:
    return {
        "completed": completed,
        "all_succeeded": True,
        "review_count": 1,
        "error_count": 0,
        "case_hash": "sha256:abc",
        "template_version": "1",
        "completed_at": "2026-10-01T01:00:00+00:00",
    }


def _mk_review(case_id: str) -> list[dict]:
    return [{
        "case_id": case_id,
        "judges": [
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.78},
            {"judge_id": "judge-b", "label": "WATCH", "confidence": 0.72},
        ],
        "reason": "judge_disagreement",
    }]


@pytest.fixture()
def bench(tmp_path: Path) -> Path:
    """Bench root with a multi-variant family: m005 and m005-t24-<hash>."""
    root = tmp_path / "research-bench"
    (root / "review").mkdir(parents=True)
    return root


KEY_BASE = "daily-20260912T120522Z-m005"
KEY_VARIANT = "daily-20260912T120522Z-m005-t24-9f07e162b3dd"


class Bench:
    def __init__(self, root: Path):
        self.root = root
        (root / "review").mkdir(parents=True, exist_ok=True)
        self.state = {
            f"{KEY_BASE}_v1": _mk_entry(),
            f"{KEY_VARIANT}_v1": _mk_entry(),
        }
        self.flush_state()
        self.write_review(KEY_BASE)
        self.write_review(KEY_VARIANT)

    def flush_state(self) -> None:
        self._dump(self.root / "adjudication-state.json", self.state)

    def write_review(self, key: str) -> None:
        self._dump(self.root / "review" / f"{key}_v1.json",
                   _mk_review(key))

    @staticmethod
    def _dump(path: Path, payload) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    def ledger(self) -> dict:
        return json.loads(
            (self.root / "adjudication-state.json").read_text("utf-8"))

    def review(self, key: str) -> list:
        return json.loads(
            (self.root / "review" / f"{key}_v1.json").read_text("utf-8"))


@pytest.fixture()
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path / "research-bench")


class TestApplyHappyPath:
    def test_dual_write_both_sides(self, bench: Bench):
        adj = apply_human_adjudication(
            f"{KEY_BASE}_v1", "WATCH", "分歧;单源从严",
            bench_root=bench.root,
            authorized="2026-10-15 Discord #evolve 用户授权代裁",
            adjudicated_at="2026-10-15T00:00:00+00:00",
        )
        assert adj["final_label"] == "WATCH"
        entry = bench.ledger()[f"{KEY_BASE}_v1"]
        assert entry["human_adjudication"] == "WATCH"
        assert entry["human_adjudicated_at"] == "2026-10-15T00:00:00+00:00"
        assert "单源从严" in entry["adjudication_note"]
        assert "用户授权代裁" in entry["adjudication_note"]
        cases = bench.review(KEY_BASE)
        assert cases[0]["adjudication"]["final_label"] == "WATCH"
        assert cases[0]["adjudication"]["adjudicated_at"] == adj["adjudicated_at"]

    def test_bare_case_id_resolved_when_unambiguous(self, bench: Bench):
        bench.state.pop(f"{KEY_VARIANT}_v1")
        bench.flush_state()
        apply_human_adjudication(KEY_BASE, "CLEAR", "n", bench_root=bench.root)
        assert bench.ledger()[f"{KEY_BASE}_v1"]["human_adjudication"] == "CLEAR"

    def test_ambiguous_bare_case_id_rejected(self, bench: Bench):
        # same case id at two template versions (…_v1 and …_v2) → fail loud
        bench.state[f"{KEY_BASE}_v2"] = _mk_entry()
        bench.flush_state()
        with pytest.raises(ValueError, match="ambiguous"):
            apply_human_adjudication(KEY_BASE, "CLEAR", "n",
                                     bench_root=bench.root)
        # nothing written on failure
        assert bench.ledger() == bench.state
        assert bench.review(KEY_BASE)[0].get("adjudication") is None

    def test_reapply_is_idempotent_overwrite(self, bench: Bench):
        k = f"{KEY_BASE}_v1"
        apply_human_adjudication(k, "CLEAR", "first", bench_root=bench.root,
                                 adjudicated_at="2026-10-15T00:00:00+00:00")
        apply_human_adjudication(k, "CLEAR", "second", bench_root=bench.root,
                                 adjudicated_at="2026-10-15T01:00:00+00:00")
        entry = bench.ledger()[k]
        assert entry["human_adjudication"] == "CLEAR"
        assert entry["human_adjudicated_at"] == "2026-10-15T01:00:00+00:00"
        cases = bench.review(KEY_BASE)
        assert len(cases) == 1  # no duplicated adjudication block
        assert cases[0]["adjudication"]["note"] == "second"

    def test_no_tmp_residue_after_write(self, bench: Bench):
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "note",
                                 bench_root=bench.root)
        assert list(bench.root.rglob("*.tmp")) == []


class TestApplyMultiVariant:
    def test_variant_write_does_not_touch_sibling(self, bench: Bench):
        apply_human_adjudication(f"{KEY_VARIANT}_v1", "WATCH", "n",
                                 bench_root=bench.root)
        # variant file written
        assert bench.review(KEY_VARIANT)[0]["adjudication"]["final_label"] \
            == "WATCH"
        # sibling base file untouched
        assert bench.review(KEY_BASE)[0].get("adjudication") is None
        ledger = bench.ledger()
        assert ledger[f"{KEY_VARIANT}_v1"]["human_adjudication"] == "WATCH"
        assert "human_adjudication" not in ledger[f"{KEY_BASE}_v1"]

    def test_only_matching_entry_written(self, bench: Bench):
        # review file containing an extra non-matching entry
        rpath = bench.root / "review" / f"{KEY_BASE}_v1.json"
        cases = _mk_review(KEY_BASE) + _mk_review("daily-other-m999")
        rpath.write_text(json.dumps(cases), encoding="utf-8")
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "n",
                                 bench_root=bench.root)
        out = json.loads(rpath.read_text("utf-8"))
        assert out[0]["adjudication"]["final_label"] == "CLEAR"
        assert out[1].get("adjudication") is None

    def test_no_matching_entry_rejected(self, bench: Bench):
        rpath = bench.root / "review" / f"{KEY_BASE}_v1.json"
        rpath.write_text(json.dumps(_mk_review("daily-other-m999")),
                         encoding="utf-8")
        with pytest.raises(ValueError, match="no entry with case_id"):
            apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "x",
                                     bench_root=bench.root)


class TestApplyFailClosed:
    def test_invalid_label_rejected(self, bench: Bench):
        with pytest.raises(ValueError, match="invalid final_label"):
            apply_human_adjudication(f"{KEY_BASE}_v1", "MAYBE", "x",
                                     bench_root=bench.root)

    def test_missing_ledger_entry_rejected(self, bench: Bench):
        with pytest.raises(ValueError, match="no ledger entry"):
            apply_human_adjudication("daily-20990101T000000Z-m999_v1",
                                     "CLEAR", "x", bench_root=bench.root)

    def test_uncompleted_entry_rejected(self, bench: Bench):
        bench.state[f"{KEY_BASE}_v1"] = _mk_entry(completed=False)
        bench.flush_state()
        with pytest.raises(ValueError, match="not completed"):
            apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "x",
                                     bench_root=bench.root)

    def test_missing_review_file_rejected(self, bench: Bench):
        (bench.root / "review" / f"{KEY_BASE}_v1.json").unlink()
        with pytest.raises(FileNotFoundError, match="review file not found"):
            apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "x",
                                     bench_root=bench.root)

    def test_bad_review_shape_rejected_and_ledger_untouched(
            self, bench: Bench):
        before = bench.ledger()[f"{KEY_BASE}_v1"]
        (bench.root / "review" / f"{KEY_BASE}_v1.json").write_text(
            json.dumps({"unexpected": "shape"}), encoding="utf-8")
        with pytest.raises(ValueError, match="unexpected shape"):
            apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "x",
                                     bench_root=bench.root)
        assert bench.ledger()[f"{KEY_BASE}_v1"] == before

    def test_second_write_failure_fails_loud(self, bench: Bench,
                                             monkeypatch):
        # ledger write succeeds, review write explodes: the error must
        # propagate (fail loud), leaving the half-write detectable by
        # reconcile_review_adjudication.py
        real_atomic = dj._atomic_write_json
        calls = {"n": 0}

        def flaky(path, payload):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("simulated disk failure on review write")
            real_atomic(path, payload)

        monkeypatch.setattr(dj, "_atomic_write_json", flaky)
        with pytest.raises(OSError, match="simulated disk failure"):
            apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "x",
                                     bench_root=bench.root)
        # ledger half written; reconcile must now flag it
        assert bench.ledger()[f"{KEY_BASE}_v1"]["human_adjudication"] == "CLEAR"
        drifts = check_adjudication_consistency(bench.root)
        assert drifts and drifts[0]["kind"] == "review_adjudication_missing"


class TestConsistencyCheck:
    def test_dual_write_then_reconcile_consistent(self, bench: Bench):
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "n",
                                 bench_root=bench.root)
        apply_human_adjudication(f"{KEY_VARIANT}_v1", "WATCH", "n2",
                                 bench_root=bench.root)
        assert check_adjudication_consistency(bench.root) == []

    def test_pending_cases_without_adjudication_no_false_positive(
            self, bench: Bench):
        # judge verdicts exist but nobody adjudicated: not drift, just pending
        assert check_adjudication_consistency(bench.root) == []

    def test_review_missing_is_drift(self, bench: Bench):
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "n",
                                 bench_root=bench.root)
        (bench.root / "review" / f"{KEY_BASE}_v1.json").unlink()
        drifts = check_adjudication_consistency(bench.root)
        assert drifts == [{"key": f"{KEY_BASE}_v1",
                           "kind": "review_file_missing"}]

    def test_label_mismatch_is_drift(self, bench: Bench):
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "n",
                                 bench_root=bench.root)
        cases = bench.review(KEY_BASE)
        cases[0]["adjudication"]["final_label"] = "WATCH"
        Bench._dump(bench.root / "review" / f"{KEY_BASE}_v1.json", cases)
        drifts = check_adjudication_consistency(bench.root)
        assert drifts and drifts[0]["kind"] == "label_mismatch"

    def test_review_without_ledger_is_drift(self, bench: Bench):
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "n",
                                 bench_root=bench.root)
        state = bench.ledger()
        for f in ("human_adjudication", "human_adjudicated_at",
                  "adjudication_note"):
            state[f"{KEY_BASE}_v1"].pop(f, None)
        Bench._dump(bench.root / "adjudication-state.json", state)
        drifts = check_adjudication_consistency(bench.root)
        assert drifts and drifts[0]["kind"] == "ledger_adjudication_missing"


class TestCli:
    def test_record_cli_dual_write(self, bench: Bench, capsys):
        from scripts.record_human_adjudication import main as record_main
        rc = record_main([
            "--case-id", f"{KEY_BASE}_v1",
            "--final-label", "CLEAR",
            "--adjudicated-by", "human-delegate-ai",
            "--authorized", "test authorization",
            "--note", "cli note",
            "--bench-root", str(bench.root),
        ])
        assert rc == 0
        assert bench.ledger()[f"{KEY_BASE}_v1"]["human_adjudication"] == "CLEAR"
        assert bench.review(KEY_BASE)[0]["adjudication"]["note"] == "cli note"

    def test_record_cli_fail_closed_nonzero(self, bench: Bench, capsys):
        from scripts.record_human_adjudication import main as record_main
        rc = record_main([
            "--case-id", "daily-20990101T000000Z-m999_v1",
            "--final-label", "CLEAR", "--note", "x",
            "--bench-root", str(bench.root),
        ])
        assert rc == 2

    def test_reconcile_cli_exit_codes(self, bench: Bench):
        from scripts.reconcile_review_adjudication import main as rec_main
        assert rec_main(["--bench-root", str(bench.root)]) == 0
        apply_human_adjudication(f"{KEY_BASE}_v1", "CLEAR", "n",
                                 bench_root=bench.root)
        assert rec_main(["--bench-root", str(bench.root)]) == 0
        (bench.root / "review" / f"{KEY_BASE}_v1.json").unlink()
        assert rec_main(["--bench-root", str(bench.root)]) == 1
