"""tests for scripts/scan_run_summary.py（Issue #385 P2）."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "scan_run_summary.py"


def run_script(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
    )


def make_run(tmp_path: Path, run_id: str = "20261012T000510Z") -> Path:
    run_dir = tmp_path / "runs" / run_id
    (run_dir / "research").mkdir(parents=True)
    return run_dir


def test_happy_path_list_candidates(tmp_path):
    run_dir = make_run(tmp_path)
    (run_dir / "candidates.json").write_text(
        json.dumps(
            [
                {
                    "candidate_key": "m003",
                    "market_id": "5062295",
                    "question": "Crystal Palace vs Nottingham Forest",
                    "home_team": "Crystal Palace",
                    "away_team": "Nottingham Forest",
                    "kickoff_beijing": "2026-10-11 23:30",
                }
            ]
        ),
        encoding="utf-8",
    )
    (run_dir / "research-brief.md").write_text("line1\nline2\n", encoding="utf-8")
    (run_dir / "research" / "m003.json").write_text("{}", encoding="utf-8")

    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "research-brief.md (head 80)" in proc.stdout
    assert '"candidate_key": "m003"' in proc.stdout
    assert "research_files=1 total_candidates=1" in proc.stdout
    assert proc.stderr == ""


def test_happy_path_dict_with_candidates_key(tmp_path):
    run_dir = make_run(tmp_path)
    (run_dir / "candidates.json").write_text(
        json.dumps(
            {
                "candidates": [
                    {"candidate_key": "m001", "market_id": "1"},
                    {"candidate_key": "m002", "market_id": "2"},
                ]
            }
        ),
        encoding="utf-8",
    )
    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "total_candidates=2" in proc.stdout
    assert "research_files=0" in proc.stdout


def test_missing_run_dir_exit_2_with_stderr(tmp_path):
    proc = run_script("--run", "20990101T000000Z", "--repo", str(tmp_path))
    assert proc.returncode == 2
    assert "run 目录不存在" in proc.stderr


def test_missing_candidates_exit_3(tmp_path):
    make_run(tmp_path)
    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path))
    assert proc.returncode == 3
    assert "candidates.json" in proc.stderr


def test_malformed_candidates_exit_3(tmp_path):
    run_dir = make_run(tmp_path)
    (run_dir / "candidates.json").write_text("{not json", encoding="utf-8")
    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path))
    assert proc.returncode == 3
    assert "JSON 解析失败" in proc.stderr


def test_bad_shape_candidates_exit_3(tmp_path):
    run_dir = make_run(tmp_path)
    (run_dir / "candidates.json").write_text('{"nope": 1}', encoding="utf-8")
    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path))
    assert proc.returncode == 3
    assert "结构不符合契约" in proc.stderr


def test_brief_lines_limit(tmp_path):
    run_dir = make_run(tmp_path)
    (run_dir / "candidates.json").write_text("[]", encoding="utf-8")
    (run_dir / "research-brief.md").write_text(
        "\n".join(f"l{i}" for i in range(200)), encoding="utf-8"
    )
    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path), "--brief-lines", "10")
    assert proc.returncode == 0, proc.stderr
    assert "l9\n" in proc.stdout
    assert "l10\n" not in proc.stdout


def test_missing_brief_warns_stderr_but_exit_0(tmp_path):
    run_dir = make_run(tmp_path)
    (run_dir / "candidates.json").write_text("[]", encoding="utf-8")
    proc = run_script("--run", "20261012T000510Z", "--repo", str(tmp_path))
    assert proc.returncode == 0
    assert "research-brief.md 不存在" in proc.stderr
