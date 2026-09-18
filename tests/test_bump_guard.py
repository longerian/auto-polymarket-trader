"""Hermetic tests for the EDGE_SIZED_V2 bump guard (#274).

Each scenario builds a throwaway git repo, commits a base state plus a
head change, and invokes scripts/check_edge_sized_bump.py as a
subprocess — exactly the way CI runs it.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_edge_sized_bump.py"

BASE_VERSIONS = (
    '#: comment\nEDGE_SIZED_V2_VERSION = "2.4.0"\n'
)
PIPELINE = "# pipeline placeholder\n"
CONFIG = "# config placeholder\n"


def _run(
    repo: Path, base: str = "main", head: str = "HEAD"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            str(repo),
            "--base",
            base,
            "--head",
            head,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ("git", "-C", str(repo), *args),
        check=True,
        capture_output=True,
        text=True,
    )


def _commit_all(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", message)


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "trader").mkdir()
    (repo / "trader" / "pipeline_v2.py").write_text(PIPELINE)
    (repo / "trader" / "config.py").write_text(CONFIG)
    (repo / "trader" / "strategy_versions.py").write_text(BASE_VERSIONS)
    _commit_all(repo, "base")
    # Mirror a PR: changes land on a side branch; base stays on main.
    _git(repo, "checkout", "-b", "feature")
    return repo


def test_unrelated_change_passes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "README.md").write_text("docs\n")
    _commit_all(repo, "docs only")
    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "not applicable" in result.stdout


def test_pipeline_change_without_bump_fails(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(PIPELINE + "# new wiring\n")
    _commit_all(repo, "touch pipeline")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout
    assert "strategy_versions.py" in result.stdout


def test_config_change_without_bump_fails(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "config.py").write_text(CONFIG + "NEW_FLAG = True\n")
    _commit_all(repo, "touch config")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout


def test_pipeline_change_with_version_bump_passes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(PIPELINE + "# wiring\n")
    (repo / "trader" / "strategy_versions.py").write_text(
        BASE_VERSIONS.replace("2.4.0", "2.5.0")
    )
    _commit_all(repo, "wiring + bump")
    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "2.4.0" in result.stdout and "2.5.0" in result.stdout


def test_comment_only_version_file_edit_still_fails(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "config.py").write_text(CONFIG + "X = 1\n")
    (repo / "trader" / "strategy_versions.py").write_text(
        "#: comment-only edit\n" + BASE_VERSIONS
    )
    _commit_all(repo, "comment only")
    result = _run(repo)
    assert result.returncode == 1
    assert "unchanged" in result.stdout


def test_version_revert_without_pipeline_change_passes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "strategy_versions.py").write_text(
        BASE_VERSIONS.replace("2.4.0", "2.3.0")
    )
    _commit_all(repo, "version edit alone")
    result = _run(repo)
    assert result.returncode == 0, result.stderr


def test_missing_base_ref_reports_error(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    result = _run(repo, base="no-such-ref")
    assert result.returncode == 2
    assert "ERROR" in result.stderr
