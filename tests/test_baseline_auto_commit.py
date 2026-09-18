"""Tests for verify_ingest_daily._commit_baseline_if_changed (#247 follow-up).

Contract:
- called only by GREEN paths (first-run init + rolling update);
- commits AND pushes the baseline when git reports it modified;
- no-op when the file is unchanged or not inside a git work tree;
- git failures degrade to warnings, never to a changed exit code.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import verify_ingest_daily as vid  # noqa: E402


def _git_repo_with_baseline(tmp_path: Path, *, push_remote: bool = True) -> Path:
    """Create a real git repo whose 'data/' dir plays the baseline root."""
    import subprocess as sp

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    sp.run(["git", "init", "-q", str(tmp_path)], check=True)
    sp.run(["git", "-C", str(tmp_path), "config", "user.email", "t@e.com"], check=True)
    sp.run(["git", "-C", str(tmp_path), "config", "user.name", "t"], check=True)
    if push_remote:
        (tmp_path / "README.md").write_text("test", encoding="utf-8")
        sp.run(["git", "-C", str(tmp_path), "add", "README.md"], check=True)
        sp.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "init"], check=True)
        bare = tmp_path / "remote.git"
        sp.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        sp.run(["git", "-C", str(tmp_path), "remote", "add", "origin", str(bare)],
               check=True)
        sp.run(["git", "-C", str(tmp_path), "branch", "-M", "main"], check=True)
        sp.run(["git", "-C", str(tmp_path), "push", "-q", "-u", "origin", "main"],
               check=True)
    return data_dir


def test_commit_baseline_commits_and_pushes_on_change(tmp_path, capsys):
    import subprocess as sp

    data_dir = _git_repo_with_baseline(tmp_path)
    repo = tmp_path
    baseline = data_dir / "ingest-outcome-baseline.json"
    baseline.write_text('{"history": []}', encoding="utf-8")

    vid._commit_baseline_if_changed(baseline)

    status = sp.run(
        ["git", "-C", str(repo), "status", "--porcelain", "--", str(baseline)],
        capture_output=True, text=True, check=True,
    ).stdout
    assert status.strip() == ""  # committed
    log = sp.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%s"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "roll ingest-outcome baseline" in log
    # pushed to the bare remote
    remote = sp.run(
        ["git", "-C", str(repo), "log", "origin/main", "-1", "--format=%s"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "roll ingest-outcome baseline" in remote
    assert "committed & pushed" in capsys.readouterr().out


def test_commit_baseline_noop_when_unchanged(tmp_path, capsys):
    import subprocess as sp

    data_dir = _git_repo_with_baseline(tmp_path)
    baseline = data_dir / "ingest-outcome-baseline.json"
    baseline.write_text('{"history": []}', encoding="utf-8")
    sp.run(["git", "-C", str(tmp_path), "add", "--", str(baseline)], check=True)
    sp.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "init baseline"],
               check=True)
    sp.run(["git", "-C", str(tmp_path), "push", "-q"], check=True)
    head_before = sp.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout

    vid._commit_baseline_if_changed(baseline)

    head_after = sp.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert head_before == head_after  # no new commit
    assert capsys.readouterr().out == ""


def test_commit_baseline_noop_outside_git(tmp_path, capsys):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    baseline = data_dir / "ingest-outcome-baseline.json"
    baseline.write_text('{"history": []}', encoding="utf-8")

    vid._commit_baseline_if_changed(baseline)  # must not raise
    assert capsys.readouterr().out == ""
