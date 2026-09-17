"""#249 R5 review regressions (review 5233361711).

P1 — the journal READ path must be pure: it never creates state
(no O_CREAT lock), never mutates the data tree, and never crashes
on historical runs whose capture dir never existed.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.replay import pipeline_hooks as ph
from trader.replay.pipeline_hooks import CaptureJournalError


def _tree_snapshot(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


class TestJournalReadIsPure:
    def test_unknown_run_returns_empty_zero_writes(self, tmp_path: Path) -> None:
        """R5 minimal regression #1: read on a run whose capture dir
        NEVER existed -> [] and the file tree is byte-identical
        (previously O_CREAT raised FileNotFoundError or created a
        lock under runs/)."""
        runs = tmp_path / "runs"
        runs.mkdir()
        before = _tree_snapshot(tmp_path)
        assert ph.read_capture_failures(runs, "no-such-run") == []
        assert _tree_snapshot(tmp_path) == before

    def test_parent_exists_journal_absent_zero_writes(self, tmp_path: Path) -> None:
        """R5 minimal regression #2: capture dir exists (e.g. a
        historical run with sidecars but no journal/lock) -> [] and
        ZERO writes — a pure read must not create the lock."""
        runs = tmp_path / "runs"
        cap = runs / "capture" / "run-old"
        cap.mkdir(parents=True)
        (cap / "some-sidecar.txt").write_text("x")
        before = _tree_snapshot(tmp_path)
        assert ph.read_capture_failures(runs, "run-old") == []
        assert _tree_snapshot(tmp_path) == before

    def test_journal_without_lock_fail_closed(self, tmp_path: Path) -> None:
        """Journal present but its writer lock file missing is
        anomalous (writer always creates the lock first) — the
        reader refuses instead of silently creating state."""
        runs = tmp_path / "runs"
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-z", bundle_id="b",
            lineage_key="run-z:m", market_id="m",
            reason_code="capture_hook_exception", detail="d",
        )
        journal = runs / "capture" / "run-z" / "failures.jsonl"
        lock = journal.with_name("failures.jsonl.lock")
        assert journal.is_file() and lock.is_file()
        lock.unlink()  # simulate the anomalous state
        with pytest.raises(CaptureJournalError):
            ph.read_capture_failures(runs, "run-z")

    def test_written_journal_round_trips(self, tmp_path: Path) -> None:
        """Happy path after the pure-read change: writer-created lock
        + journal read back fully under LOCK_SH."""
        runs = tmp_path / "runs"
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-ok", bundle_id="b1",
            lineage_key="run-ok:m1", market_id="m1",
            reason_code="capture_hook_exception", detail="boom",
        )
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-ok", bundle_id="b2",
            lineage_key="run-ok:m2", market_id="m2",
            reason_code="dispatch_capture_dir_not_found", detail="",
        )
        recs = ph.read_capture_failures(runs, "run-ok")
        assert {r["bundle_id"] for r in recs} == {"b1", "b2"}
        assert ph.read_capture_failures(
            runs, "run-ok", lineage_key="run-ok:m2"
        ) == [recs[1]]

    def test_lineage_filter_on_unknown_run_empty(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        runs.mkdir()
        before = _tree_snapshot(tmp_path)
        assert ph.read_capture_failures(
            runs, "ghost", lineage_key="ghost:m"
        ) == []
        assert _tree_snapshot(tmp_path) == before
