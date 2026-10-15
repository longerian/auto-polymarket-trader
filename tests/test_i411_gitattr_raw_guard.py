"""Guard test (issue #411): raw evidence dir must stay byte-exact in git.

PR #410 / issue #409 root cause: the global ``* text=auto eol=lf``
.gitattributes rule EOL-normalized tracked raw provider artifacts on
checkout, breaking the append-only ``name content-hash == on-disk
bytes`` integrity contract (issue #126) and triggering
``RawArtifactConflictError``.

This test fails loudly if anyone later reorders/rewrites
.gitattributes and loses the ``data/football/raw/** -text -eol`` rule
— the corruption would otherwise recur silently until the next ingest
crash.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_PREFIX = "data/football/raw/"


def _git_env() -> dict[str, str]:
    """Env pinning GIT_DIR/GIT_WORK_TREE so cwd of the pytest runner
    can never leak a different repository into the check (review P1)."""
    env = dict(os.environ)
    env["GIT_DIR"] = str(REPO_ROOT / ".git")
    env["GIT_WORK_TREE"] = str(REPO_ROOT)
    env.pop("GIT_INDEX_FILE", None)
    env.pop("GIT_OBJECT_DIRECTORY", None)
    return env


def _tracked_files_under_raw_root() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--", RAW_PREFIX],
            cwd=REPO_ROOT,
            env=_git_env(),
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except FileNotFoundError as exc:  # pragma: no cover - CI without git
        pytest.fail(f"git executable unavailable, guard cannot run: {exc}")
    except subprocess.CalledProcessError as exc:
        pytest.fail(
            f"git ls-files failed (not a repo? layout change?): {exc.stderr}"
        )
    files = [line for line in out.splitlines() if line.strip()]
    assert files, "no tracked raw artifacts found — repo layout changed?"
    return files


def _check_attrs(files: list[str]) -> dict[str, dict[str, str]]:
    """Return {path: {attr: value}} for every tracked raw artifact."""
    out = subprocess.run(
        ["git", "check-attr", "text", "eol", "--", *files],
        cwd=REPO_ROOT,
        env=_git_env(),
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    attrs: dict[str, dict[str, str]] = {}
    for line in out.splitlines():
        path, attr, value = line.split(":", 2)
        attrs.setdefault(path.strip(), {})[attr.strip()] = value.strip()
    return attrs


def test_raw_evidence_files_have_no_text_or_eol_attrs() -> None:
    """Every tracked raw artifact must be byte-exact (-text, no eol)."""
    files = _tracked_files_under_raw_root()
    attrs = _check_attrs(files)
    # 'unset' = explicit '-text' rule matched (byte-exact, what we want).
    # 'unspecified' = no rule matched (relies on absence of '*' rule — fragile
    # against future rule insertions, so we treat it as a violation too).
    # 'set'/'auto' or any concrete eol value = EOL normalization active.
    offending = [
        (path, values)
        for path, values in attrs.items()
        if not path.startswith(RAW_PREFIX)
        or values.get("text") != "unset"
        or values.get("eol") not in ("unset", "unspecified")
    ]
    assert not offending, (
        "gitattributes guard violated: raw evidence files must keep "
        "-text (byte-exact) treatment. Offending files (issue #409 "
        "recurrence risk): "
        f"{offending[:10]}"
    )


def test_gitattributes_keeps_raw_dir_dash_text_rule() -> None:
    """The explicit protective rule must exist, not just happen to work.

    Belt-and-suspenders: even if attr resolution currently yields
    unset, an explicitly listed ``-text -eol`` rule must remain in
    .gitattributes so future rule insertions cannot silently shadow
    it by ordering accidents.
    """
    content = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "data/football/raw/** -text -eol" in content, (
        ".gitattributes lost the 'data/football/raw/** -text -eol' rule "
        "(issue #411 guard)"
    )
