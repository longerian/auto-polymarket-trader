"""Regression: run_production_trajectory NOOP on missing/empty traces dir.

Issue #142: a missing normalized-traces dir is a normal empty state
(nothing normalized yet). The CLI must exit 0 with a deterministic NOOP
summary — mirroring normalize_openclaw_trace.py semantics — instead of
erroring, so the eval sidecar does not escalate a normal state to a
run error.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PROJECT_ROOT / "scripts" / "run_production_trajectory.py"


def _run(traces_dir: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--db",
            "data/trader.db",
            "--traces-dir",
            str(traces_dir),
        ],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )


def test_missing_traces_dir_is_noop_exit_zero(tmp_path):
    result = _run(tmp_path / "does-not-exist")
    assert result.returncode == 0, result.stderr
    assert "NOOP" in result.stdout
    assert "SUMMARY: trace_count=0" in result.stdout


def test_empty_traces_dir_is_noop_exit_zero(tmp_path):
    (tmp_path / "empty").mkdir()
    result = _run(tmp_path / "empty")
    assert result.returncode == 0, result.stderr
    assert "No normalized traces found" in result.stdout
    assert "SUMMARY: trace_count=0 graded=0 (empty traces dir)" in result.stdout


def test_non_directory_traces_path_is_input_error(tmp_path):
    stray = tmp_path / "not-a-dir.json"
    stray.write_text("{}", encoding="utf-8")
    result = _run(stray)
    assert result.returncode == 1
    assert "not a directory" in result.stderr
