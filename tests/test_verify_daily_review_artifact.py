"""Tests for the deterministic daily-review artifact verifier (Issue #297).

Covers OK (valid file), MISSING (no file), INVALID (empty file and
too-small placeholder stub), INPUT_ERROR (reviews dir missing, bad --date
format), --date override, and --reviews-dir override — all fully
deterministic via tmp_path fixtures, no LLM, no network, and never touching
the real ~/.openclaw/workspace/memory/ tree.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.verify_daily_review_artifact import (
    EXIT_INPUT_ERROR,
    EXIT_INVALID,
    EXIT_MISSING,
    EXIT_OK,
    artifact_path,
    main,
    parse_date,
    verify,
)

VALID_BODY = (
    "# 📊 每日复盘 2026-09-20（📝纸盘模式）\n\n"
    "### 今日结算\n今日结算 3 场，2 中 1 错。\n" * 20
)


def _reviews_dir(tmp_path):
    d = tmp_path / "reviews"
    d.mkdir()
    return d


def test_ok_valid_file(tmp_path):
    d = _reviews_dir(tmp_path)
    (d / "2026-09-20_daily.md").write_text(VALID_BODY, encoding="utf-8")
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_OK
    assert report["status"] == "OK"
    assert report["problem"] is None
    assert report["size_bytes"] > 200


def test_missing_file(tmp_path):
    d = _reviews_dir(tmp_path)
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_MISSING
    assert report["status"] == "MISSING"
    assert "2026-09-20_daily.md" in report["problem"]


def test_invalid_empty_file(tmp_path):
    d = _reviews_dir(tmp_path)
    (d / "2026-09-20_daily.md").write_text("", encoding="utf-8")
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_INVALID
    assert report["status"] == "INVALID"


def test_invalid_placeholder_stub(tmp_path):
    d = _reviews_dir(tmp_path)
    (d / "2026-09-20_daily.md").write_text("# stub", encoding="utf-8")
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_INVALID
    assert report["status"] == "INVALID"
    assert report["size_bytes"] < 200


def test_input_error_missing_dir(tmp_path):
    d = tmp_path / "no-such-reviews"
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_INPUT_ERROR
    assert report["status"] == "INPUT_ERROR"


def test_parse_date_valid_and_invalid():
    assert parse_date("2026-09-20") == "2026-09-20"
    with pytest.raises(ValueError):
        parse_date("2026/09/20")
    with pytest.raises(ValueError):
        parse_date("not-a-date")


def test_main_date_override(tmp_path, capsys):
    d = _reviews_dir(tmp_path)
    (d / "2026-09-19_daily.md").write_text(VALID_BODY, encoding="utf-8")
    # 2026-09-19 exists → 0; 2026-09-20 does not → nonzero.
    assert main(["--date", "2026-09-19", "--reviews-dir", str(d)]) == EXIT_OK
    assert main(["--date", "2026-09-20", "--reviews-dir", str(d)]) == EXIT_MISSING
    out = capsys.readouterr().out
    assert '"status": "MISSING"' in out


def test_main_bad_date(tmp_path, capsys):
    d = _reviews_dir(tmp_path)
    assert main(["--date", "bogus", "--reviews-dir", str(d)]) == EXIT_INPUT_ERROR
    out = capsys.readouterr().out
    assert "invalid --date" in out


def test_artifact_path_contract(tmp_path):
    assert artifact_path(tmp_path, "2026-09-20").name == "2026-09-20_daily.md"


def test_input_error_stat_oserror(monkeypatch, tmp_path):
    # P3-1 regression: OSError/PermissionError from stat() (e.g. race where the
    # file vanishes between exists() and stat(), or EACCES on stat) must go
    # down the INPUT_ERROR path — never an uncaught traceback (exit 1 via
    # pytest/sys-exit artifacts).
    d = _reviews_dir(tmp_path)
    target = d / "2026-09-20_daily.md"
    target.write_text(VALID_BODY, encoding="utf-8")

    def boom(self, **kwargs):
        raise PermissionError(13, "Permission denied")

    # exists()/lexists() already said the path is there; stat() then hits
    # EACCES or a vanish race — the verifier must not crash on it.
    monkeypatch.setattr(Path, "exists", lambda self, **kw: True)
    monkeypatch.setattr(Path, "is_dir", lambda self, **kw: True)
    monkeypatch.setattr(Path, "stat", boom)
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_INPUT_ERROR
    assert report["status"] == "INPUT_ERROR"
    assert "cannot stat" in report["problem"]


def test_min_bytes_cli_override(tmp_path, capsys):
    # P2: --min-bytes must override the 200-byte default in both directions.
    d = _reviews_dir(tmp_path)
    body = "x" * 150  # < default 200, >= custom 100
    (d / "2026-09-20_daily.md").write_text(body, encoding="utf-8")
    # Default 200 → INVALID
    assert main(["--date", "2026-09-20", "--reviews-dir", str(d)]) == EXIT_INVALID
    # Custom 100 → OK
    assert (
        main(
            ["--date", "2026-09-20", "--reviews-dir", str(d), "--min-bytes", "100"]
        )
        == EXIT_OK
    )
    out = capsys.readouterr().out
    assert '"min_valid_bytes": 100' in out
    # Custom stricter 1000 → INVALID (250 < 1000)
    (d / "2026-09-21_daily.md").write_text("x" * 250, encoding="utf-8")
    assert (
        main(
            ["--date", "2026-09-21", "--reviews-dir", str(d), "--min-bytes", "1000"]
        )
        == EXIT_INVALID
    )


def test_dangling_symlink_vs_missing(tmp_path):
    # P3-3: dangling symlink must be distinguished from a plain missing file —
    # INVALID (broken artifact present) vs MISSING (nothing there).
    d = _reviews_dir(tmp_path)
    link = d / "2026-09-20_daily.md"
    link.symlink_to(d / "no-such-target.md")
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_INVALID
    assert report["status"] == "INVALID"
    assert "dangling symlink" in report["problem"]

    # Counter-example: same dir, different date with nothing at all → MISSING.
    code2, report2 = verify(d, "2026-09-21")
    assert code2 == EXIT_MISSING
    assert report2["status"] == "MISSING"


def test_symlink_to_valid_file_is_ok(tmp_path):
    # A symlink that resolves to a real, large-enough file is a valid artifact.
    d = _reviews_dir(tmp_path)
    real = tmp_path / "real.md"
    real.write_text(VALID_BODY, encoding="utf-8")
    (d / "2026-09-20_daily.md").symlink_to(real)
    code, report = verify(d, "2026-09-20")
    assert code == EXIT_OK


def test_input_error_permission_denied(tmp_path):
    # P2 regression: unreadable reviews dir must surface as INPUT_ERROR (exit 3),
    # never masquerade as MISSING (exit 1) via an uncaught traceback.
    if os.geteuid() == 0:
        pytest.skip("permission-based test meaningless as root")
    d = _reviews_dir(tmp_path)
    (d / "2026-09-20_daily.md").write_text("x" * 500, encoding="utf-8")
    os.chmod(d, 0o000)
    try:
        code, report = verify(d, "2026-09-20")
    finally:
        os.chmod(d, 0o755)
    assert code == EXIT_INPUT_ERROR
    assert report["status"] == "INPUT_ERROR"


def test_directory_at_artifact_path_is_invalid(tmp_path):
    """Regression: a directory (or symlink to a directory) at the artifact path
    must be INVALID (not a regular file), never EXIT_OK."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from verify_daily_review_artifact import EXIT_INVALID, verify

    reviews = tmp_path / "reviews"
    reviews.mkdir()
    # a directory whose st_size >= 200 would previously be judged OK
    artifact = reviews / "2026-09-20_daily.md"
    artifact.mkdir()
    (artifact / "filler.txt").write_text("x" * 500)
    code, report = verify(reviews_dir=reviews, date_str="2026-09-20")
    assert code == EXIT_INVALID
    assert "not a regular file" in report["problem"]

    # symlink pointing to a directory: same semantics
    reviews2 = tmp_path / "reviews2"
    reviews2.mkdir()
    dir_target = tmp_path / "some_dir"
    dir_target.mkdir()
    (reviews2 / "2026-09-20_daily.md").symlink_to(dir_target)
    code2, report2 = verify(reviews_dir=reviews2, date_str="2026-09-20")
    assert code2 == EXIT_INVALID
    assert "not a regular file" in report2["problem"]
