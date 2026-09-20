"""Tests for the deterministic daily-review artifact verifier (Issue #297).

Covers OK (valid file), MISSING (no file), INVALID (empty file and
too-small placeholder stub), INPUT_ERROR (reviews dir missing, bad --date
format), --date override, and --reviews-dir override — all fully
deterministic via tmp_path fixtures, no LLM, no network, and never touching
the real ~/.openclaw/workspace/memory/ tree.
"""
from __future__ import annotations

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
