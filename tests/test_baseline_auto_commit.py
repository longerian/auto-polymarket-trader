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


def test_commit_baseline_retries_push_when_local_ahead(tmp_path, capsys):
    """P1-1: commit succeeded but push failed previously -> next call
    must retry the push even though the working tree is clean."""
    import subprocess as sp

    data_dir = _git_repo_with_baseline(tmp_path)
    baseline = data_dir / "ingest-outcome-baseline.json"
    baseline.write_text('{"history": []}', encoding="utf-8")
    # first call: commit + push (remote reachable)
    vid._commit_baseline_if_changed(baseline)
    capsys.readouterr()
    # simulate a failed push: local-only commit ahead of remote
    baseline.write_text('{"history": [1]}', encoding="utf-8")
    sp.run(["git", "-C", str(tmp_path), "add", "--", str(baseline)], check=True)
    sp.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "local-only"],
           check=True)
    ahead_count = sp.run(
        ["git", "-C", str(tmp_path), "rev-list", "--count",
         "@{upstream}..HEAD"],
        capture_output=True, text=True, check=True).stdout.strip()
    assert ahead_count == "1"  # locale-safe ahead check
    # second call: file unchanged vs HEAD but local ahead -> retry push
    vid._commit_baseline_if_changed(baseline)
    out = capsys.readouterr().out
    assert "retried push landed" in out
    assert "local-only" in sp.run(
        ["git", "-C", str(tmp_path), "log", "origin/main", "-1", "--format=%s"],
        capture_output=True, text=True, check=True).stdout


def test_commit_baseline_does_not_sweep_other_staged_changes(tmp_path, capsys):
    """P1-2: a staged foreign file must NOT be swept into the baseline
    commit (git commit --only with explicit pathspec)."""
    import subprocess as sp

    data_dir = _git_repo_with_baseline(tmp_path)
    baseline = data_dir / "ingest-outcome-baseline.json"
    baseline.write_text('{"history": []}', encoding="utf-8")
    foreign = tmp_path / "README.md"
    foreign.write_text("foreign staged change", encoding="utf-8")
    sp.run(["git", "-C", str(tmp_path), "add", "--", str(foreign)], check=True)

    vid._commit_baseline_if_changed(baseline)

    # baseline committed & pushed
    assert "committed & pushed" in capsys.readouterr().out
    commit_files = sp.run(
        ["git", "-C", str(tmp_path), "show", "--name-only", "--format=", "HEAD"],
        capture_output=True, text=True, check=True).stdout.split()
    assert "data/ingest-outcome-baseline.json" in commit_files
    assert "README.md" not in commit_files
    # foreign change still staged, untouched
    assert "M  README.md" in sp.run(
        ["git", "-C", str(tmp_path), "status", "--porcelain"],
        capture_output=True, text=True, check=True).stdout
