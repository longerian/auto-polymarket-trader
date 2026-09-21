#!/usr/bin/env python3
"""Issue #297 — Deterministic daily-review artifact verifier (fail-closed).

Background (issue #297): 2026-09-16..09-20, five consecutive nights the 21:00
daily-review cron (dec9d961) produced ZERO report output — the LLM in the
isolated session silently under-executed the prompt checklist (step 7
daily-report write/delivery skipped), yet the cron state stayed ``ok``.
Existing checks (gateway ``failureAlert``, #142 delivery verifier) only see
run status / delivery flags, not whether the **artifact itself** landed on
disk. This script closes that gap at the code level, mirroring the #260
``audit_spawn_vs_transcripts.py`` cron-fallback pattern:

- Fully deterministic pure Python — **no LLM calls**, **no network**, immune
  to LLM compliance failures by construction.
- Read-only: never writes to any production data path (in particular never
  touches ``~/.openclaw/workspace/memory/``).

What it does
------------
Checks that the daily-review artifact for a given date (default: **today,
Asia/Shanghai**) exists and is non-trivial at:

    ~/.openclaw/workspace/memory/polymarket/reviews/YYYY-MM-DD_daily.md

(the workspace authoritative copy — the repo ``memory/`` dir is only an
rsync backup destination and is never the check target, per the #52 memory
write contract).

Exit codes (fail-closed: any doubt → nonzero, no silent skip)
--------------------------------------------------------------
- ``0`` OK          — file exists and size > MIN_VALID_BYTES (default 200,
                      guards against empty/placeholder stubs)
- ``1`` MISSING     — file does not exist
- ``2`` INVALID     — file exists but is empty or below the minimum size
- ``3`` INPUT_ERROR — reviews dir missing/unreadable, or bad --date format

Output: a structured JSON report on stdout plus one human-readable summary
line, so the 23:05 watchdog cron session (``daily-review-watchdog.md``) can
relay either verbatim to #polymarket.

Usage::

    python scripts/verify_daily_review_artifact.py
    python scripts/verify_daily_review_artifact.py --date 2026-09-20
    python scripts/verify_daily_review_artifact.py \
        --reviews-dir /tmp/fake-reviews --date 2026-09-20
    python scripts/verify_daily_review_artifact.py --min-bytes 100
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_REVIEWS_DIR = (
    Path.home() / ".openclaw" / "workspace" / "memory" / "polymarket" / "reviews"
)

# Placeholder guard: a real daily report (even a minimal one) is comfortably
# above this; empty files / one-line stubs fail.
MIN_VALID_BYTES = 200  # default; overridable via --min-bytes

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_INVALID = 2
EXIT_INPUT_ERROR = 3

STATUS_OK = "OK"
STATUS_MISSING = "MISSING"
STATUS_INVALID = "INVALID"
STATUS_INPUT_ERROR = "INPUT_ERROR"


def today_beijing() -> str:
    """Current date (YYYY-MM-DD) in Asia/Shanghai, zoneinfo-deterministic."""
    return datetime.now(TZ).strftime("%Y-%m-%d")


def parse_date(raw: str) -> str:
    """Validate a YYYY-MM-DD string; raises ValueError on bad format."""
    return datetime.strptime(raw, "%Y-%m-%d").strftime("%Y-%m-%d")


def artifact_path(reviews_dir: Path, date_str: str) -> Path:
    return reviews_dir / f"{date_str}_daily.md"


def verify(
    reviews_dir: Path,
    date_str: str,
    min_valid_bytes: int = MIN_VALID_BYTES,
) -> tuple[int, dict[str, Any]]:
    """Deterministic check. Returns (exit_code, structured_report)."""
    path = artifact_path(reviews_dir, date_str)

    report: dict[str, Any] = {
        "date": date_str,
        "reviews_dir": str(reviews_dir),
        "artifact_path": str(path),
        "min_valid_bytes": min_valid_bytes,
    }

    try:
        dir_ok = reviews_dir.is_dir()
    except OSError as exc:
        report.update(
            status=STATUS_INPUT_ERROR,
            problem=f"cannot access reviews directory: {exc}",
        )
        return EXIT_INPUT_ERROR, report

    if not dir_ok:
        report.update(
            status=STATUS_INPUT_ERROR,
            problem=f"reviews directory not found/unreadable: {reviews_dir}",
        )
        return EXIT_INPUT_ERROR, report

    # lstat sees the path entry itself; stat follows symlinks. A symlink whose
    # target is gone is a *dangling* symlink — a broken artifact present at
    # the expected path, distinctly worse than a plain missing file.
    try:
        lstat_result = os.lstat(path)
    except FileNotFoundError:
        report.update(
            status=STATUS_MISSING,
            problem=f"daily review artifact missing: {path.name}",
        )
        return EXIT_MISSING, report
    except OSError as exc:
        report.update(
            status=STATUS_INPUT_ERROR,
            problem=f"cannot access artifact path: {exc}",
        )
        return EXIT_INPUT_ERROR, report

    if stat.S_ISLNK(lstat_result.st_mode) and not path.exists():
        report.update(
            status=STATUS_INVALID,
            problem=f"daily review artifact is a dangling symlink: {path.name}",
        )
        return EXIT_INVALID, report

    try:
        artifact_stat = path.stat()
    except OSError as exc:
        report.update(
            status=STATUS_INPUT_ERROR,
            problem=f"cannot stat daily review artifact: {exc}",
        )
        return EXIT_INPUT_ERROR, report
    report["size_bytes"] = artifact_stat.st_size
    if not stat.S_ISREG(artifact_stat.st_mode):
        report.update(
            status=STATUS_INVALID,
            problem=f"daily review artifact is not a regular file: {path.name}",
        )
        return EXIT_INVALID, report
    if artifact_stat.st_size < min_valid_bytes:
        report.update(
            status=STATUS_INVALID,
            problem=(
                f"daily review artifact exists but is empty/too small "
                f"({artifact_stat.st_size} bytes < {min_valid_bytes}): {path.name}"
            ),
        )
        return EXIT_INVALID, report

    report.update(status=STATUS_OK, problem=None)
    return EXIT_OK, report


def human_line(code: int, report: dict[str, Any]) -> str:
    status = report.get("status", "?")
    if code == EXIT_OK:
        return (
            f"OK daily review artifact for {report['date']} "
            f"({report.get('size_bytes', 0)} bytes): {report['artifact_path']}"
        )
    return (
        f"FAIL [{status}] daily review artifact for "
        f"{report['date']}: {report.get('problem')}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministic daily-review artifact verifier (Issue #297). "
            "Exit 0 = artifact exists and is valid; nonzero = missing/invalid "
            "(fail-closed)."
        )
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Review date YYYY-MM-DD (default: today, Asia/Shanghai)",
    )
    parser.add_argument(
        "--min-bytes",
        type=int,
        default=MIN_VALID_BYTES,
        help=(
            "Minimum artifact size in bytes to count as valid "
            f"(default: {MIN_VALID_BYTES})"
        ),
    )
    parser.add_argument(
        "--reviews-dir",
        default=None,
        help=(
            "Override reviews directory (default: "
            f"{DEFAULT_REVIEWS_DIR})"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        date_str = parse_date(args.date) if args.date else today_beijing()
    except ValueError as exc:
        print(
            json.dumps(
                {
                    "status": STATUS_INPUT_ERROR,
                    "problem": f"invalid --date (expected YYYY-MM-DD): {exc}",
                }
            )
        )
        print(f"FAIL [{STATUS_INPUT_ERROR}] invalid --date: {exc}")
        return EXIT_INPUT_ERROR

    reviews_dir = Path(args.reviews_dir) if args.reviews_dir else DEFAULT_REVIEWS_DIR
    code, report = verify(reviews_dir, date_str, min_valid_bytes=args.min_bytes)
    print(json.dumps(report, ensure_ascii=False))
    print(human_line(code, report))
    return code


if __name__ == "__main__":
    sys.exit(main())
