"""Hermetic tests for the EDGE_SIZED_V2 bump guard (#274, #294).

Each scenario builds a throwaway git repo, commits a base state plus a
head change, and invokes scripts/check_edge_sized_bump.py as a
subprocess — exactly the way CI runs it.

Since #294 the guard's protected set is *derived* from
trader/code_revision_manifest.py (the SSOT the content hash itself
consumes) plus defensive config.py coverage; the SSOT tests at the
bottom enforce that derivation cannot silently regress.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_edge_sized_bump.py"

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


def test_violation_suggests_next_patch_version(tmp_path: Path) -> None:
    """RED message must be actionable: suggest the bump target (#294)."""
    repo = _make_repo(tmp_path)
    (repo / "trader" / "pipeline_v2.py").write_text(
        "# pipeline_v2.py placeholder\n# wiring\n"
    )
    _commit_all(repo, "touch pipeline, no bump")
    result = _run(repo)
    assert result.returncode == 1
    assert "2.4.1" in result.stdout


# ── SSOT consistency (#294) ──────────────────────────────────────────


def _load_guard_module():
    spec = importlib.util.spec_from_file_location("check_edge_sized_bump", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_guard_file_list_derives_from_manifest() -> None:
    """The guard imports — not copies — the hash-input manifest."""
    from trader.code_revision_manifest import EDGE_SIZED_V2_HASH_INPUTS

    guard = _load_guard_module()
    assert guard.HASH_INPUT_FILES == EDGE_SIZED_V2_HASH_INPUTS
    assert guard.PROTECTED_FILES == (
        *EDGE_SIZED_V2_HASH_INPUTS,
        "trader/code_revision_manifest.py",
        "trader/config.py",
    )


def test_manifest_feeds_actual_hash_computation() -> None:
    """The live code_revision equals a digest recomputed through the
    manifest — proves _code_revision_for_generation consumes it."""
    from trader.code_revision_manifest import (
        EDGE_SIZED_V2_HASH_INPUTS,
        MARKET_CONSENSUS_V1_1_HASH_INPUTS,
        hash_input_paths,
    )
    from trader.strategy_versions import (
        ImplementationGeneration,
        _code_revision_for_generation,
        _content_revision,
    )

    assert _code_revision_for_generation(
        ImplementationGeneration.EDGE_SIZED_V2
    ) == _content_revision(hash_input_paths(EDGE_SIZED_V2_HASH_INPUTS))
    assert _code_revision_for_generation(
        ImplementationGeneration.MARKET_CONSENSUS_V1_1
    ) == _content_revision(hash_input_paths(MARKET_CONSENSUS_V1_1_HASH_INPUTS))


def test_no_hardcoded_hash_file_lists_outside_manifest() -> None:
    """Anti-drift: neither strategy_versions.py nor the guard script may
    name hashed files inline — the manifest module is the only place."""
    hashed_names = (
        "edge_engine.py",
        "sizing_v2.py",
        "risk_v2.py",
        "pipeline_v2.py",
        "calibration.py",
        "bounded_loss_strategy.py",
        "bounded_loss_strategy_v1_1.py",
    )
    scan_targets = [
        p
        for p in sorted((REPO_ROOT / "trader").glob("*.py"))
        # the manifest module is the SSOT home — it legitimately lists them
        if p.name != "code_revision_manifest.py"
    ]
    scan_targets.extend(
        p for p in sorted((REPO_ROOT / "scripts").glob("*.py"))
    )
    for source in scan_targets:
        text = source.read_text(encoding="utf-8")
        for name in hashed_names:
            assert f'"{name}"' not in text and f"'{name}'" not in text, (
                f"{source.name} hardcodes {name!r}; route it through "
                "trader/code_revision_manifest.py (SSOT, #294)"
            )


def test_manifest_entries_exist_and_unique() -> None:
    from trader.code_revision_manifest import ALL_HASH_INPUTS

    assert len(ALL_HASH_INPUTS) == len(set(ALL_HASH_INPUTS))
    for entry in ALL_HASH_INPUTS:
        assert entry.startswith("trader/")
        assert (REPO_ROOT / entry).is_file(), entry


def test_bootstrap_addition_of_protected_file_passes(tmp_path: Path) -> None:
    """#294 bootstrap: ADDING a protected file absent from the base tree
    (e.g. the PR that introduces trader/code_revision_manifest.py itself)
    cannot drift the base digest — guard must pass even when the version
    constant is only comment-touched and unchanged."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "trader").mkdir()
    for name in ALL_PROTECTED:
        (repo / "trader" / name).write_text(f"# {name} placeholder\n")
    (repo / "trader" / "strategy_versions.py").write_text(BASE_VERSIONS)
    # NOTE: trader/code_revision_manifest.py deliberately ABSENT at base.
    _commit_all(repo, "base without manifest")
    _git(repo, "checkout", "-b", "feature")
    (repo / "trader" / "code_revision_manifest.py").write_text(
        "EDGE_SIZED_V2_HASH_INPUTS = ()  # placeholder\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text(
        "#: refreshed comment\n" + BASE_VERSIONS
    )
    _commit_all(repo, "bootstrap: add manifest SSOT")
    result = _run(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout


def test_post_bootstrap_modification_of_manifest_fails(tmp_path: Path) -> None:
    """After bootstrap, MODIFYING (status M) the manifest without a version
    bump must still be caught — the A-status exemption is bootstrap-only."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "trader").mkdir()
    for name in ALL_PROTECTED:
        (repo / "trader" / name).write_text(f"# {name} placeholder\n")
    (repo / "trader" / "code_revision_manifest.py").write_text(
        "EDGE_SIZED_V2_HASH_INPUTS = ()  # v1\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text(BASE_VERSIONS)
    _commit_all(repo, "base with manifest")
    _git(repo, "checkout", "-b", "feature")
    (repo / "trader" / "code_revision_manifest.py").write_text(
        "EDGE_SIZED_V2_HASH_INPUTS = ()  # v2 edited\n"
    )
    (repo / "trader" / "strategy_versions.py").write_text(
        "#: comment-only edit\n" + BASE_VERSIONS
    )
    _commit_all(repo, "edit manifest, no bump")
    result = _run(repo)
    assert result.returncode == 1
    assert "VIOLATION" in result.stdout
