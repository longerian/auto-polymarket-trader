"""Hermetic tests for the EDGE_SIZED_V2 bump guard (#274).

Each scenario builds a throwaway git repo, commits a base state plus a
head change, and invokes scripts/check_edge_sized_bump.py as a
subprocess — exactly the way CI runs it.

The guard's protected set mirrors the real code_revision hash inputs
(trader/strategy_versions.py::_code_revision_for_generation) plus
defensive config.py coverage; see PR #276 review.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_edge_sized_bump.py"

BASE_VERSIONS = '#: comment\nEDGE_SIZED_V2_VERSION = "2.4.0"\n'
ALL_PROTECTED = (
    "pipeline_v2.py",
    "config.py",
    "edge_engine.py",
    "sizing_v2.py",
    "risk_v2.py",
    "calibration.py",
)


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
    for name in ALL_PROTECTED:
        (repo / "trader" / name).write_text(f"# {name} placeholder\n")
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
    (repo / "trader" / "pipeline_v2.py").write_text(
        "# pipeline_v2.py placeholder\n# new wiring\n"
    )
    _commit_all(repo, "touch pipeline")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout
    assert "strategy_versions.py" in result.stdout


def test_config_change_without_bump_fails(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "config.py").write_text(
        "# config.py placeholder\nNEW_FLAG = True\n"
    )
    _commit_all(repo, "touch config")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout


def test_hash_input_change_without_bump_fails(tmp_path: Path) -> None:
    """edge_engine/sizing_v2/risk_v2/calibration are real hash inputs."""
    repo = _make_repo(tmp_path)
    (repo / "trader" / "edge_engine.py").write_text(
        "# edge_engine.py placeholder\n# decision tweak\n"
    )
    _commit_all(repo, "touch edge engine")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout


def test_pipeline_change_with_version_bump_passes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(
        "# pipeline_v2.py placeholder\n# wiring\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text(
        BASE_VERSIONS.replace("2.4.0", "2.5.0")
    )
    _commit_all(repo, "wiring + bump")
    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "2.4.0" in result.stdout and "2.5.0" in result.stdout


def test_comment_only_version_file_edit_still_fails(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "trader" / "config.py").write_text("# config.py placeholder\nX = 1\n")
    (repo / "trader" / "strategy_versions.py").write_text(
        "#: comment-only edit\n" + BASE_VERSIONS
    )
    _commit_all(repo, "comment only")
    result = _run(repo)
    assert result.returncode == 1
    assert "unchanged" in result.stdout


def test_typed_annotated_constant_without_bump_fails(tmp_path: Path) -> None:
    """Annotation reformat with the SAME value is not a bump."""
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(
        "# pipeline_v2.py placeholder\n# wiring\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text(
        '#: comment\nEDGE_SIZED_V2_VERSION: str = "2.4.0"\n'
    )
    _commit_all(repo, "typed annotation, same value")
    result = _run(repo)
    assert result.returncode == 1
    assert "unchanged" in result.stdout


def test_parenthesized_constant_bump_passes(tmp_path: Path) -> None:
    """Parenthesized multi-line constant with a NEW value is a bump."""
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(
        "# pipeline_v2.py placeholder\n# wiring\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text(
        '#: comment\nEDGE_SIZED_V2_VERSION = (\n    "2.5.0"\n)\n'
    )
    _commit_all(repo, "paren bump")
    result = _run(repo)
    assert result.returncode == 0, result.stderr


def test_missing_constant_fails(tmp_path: Path) -> None:
    """Deleting/unparseable constant must fail closed, never pass."""
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(
        "# pipeline_v2.py placeholder\n# wiring\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text("# constant gone\n")
    _commit_all(repo, "remove constant")
    result = _run(repo)
    assert result.returncode == 1
    assert "could not be parsed" in result.stdout


def test_rename_of_pipeline_fails(tmp_path: Path) -> None:
    """Renaming a hash input changes its relative path (hashed) — catch
    the rename via its old path."""
    repo = _make_repo(tmp_path)
    _git(repo, "mv", "trader/pipeline_v2.py", "trader/pipeline_v3.py")
    _commit_all(repo, "rename pipeline")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout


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
