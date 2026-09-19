#!/usr/bin/env python3
"""#270 Phase A: segmented lesson-treatment retro report CLI.

Scans the durable delegation ledgers (``runs/<RUN_ID>/delegations.jsonl``)
and renders the lesson-on vs lesson-off / canonical-league / scenario
segmented report (``trader.lessons.retro_segments``).

Phase A scaffolding: NO settled-sample join and NO significance
assertions — every segment reports counts, and zero-sample segments
are cleanly marked ``not_evaluated_n0``. The settled-sample join and
the evidence analysis are Phase B (issue #270), once the
``lesson_context_in_research`` flag opens and samples accumulate.

Usage:
    python scripts/run_lesson_retro_segments.py --runs-dir runs
    python scripts/run_lesson_retro_segments.py --runs-dir runs \
        --output data/evolution/lesson-retro-segments-latest.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.delegation import LEDGER_FILE_NAME  # noqa: E402
from trader.lessons.retro_segments import (  # noqa: E402
    build_segmented_retro_report,
)


def load_ledger_records(runs_dir: Path) -> tuple[list[dict], int]:
    """Read every run ledger (fail-soft per file, never crash on one
    malformed line — the skip count is reported in the report)."""
    records: list[dict] = []
    skipped = 0
    if not runs_dir.is_dir():
        return records, skipped
    for ledger_path in sorted(runs_dir.glob(f"*/{LEDGER_FILE_NAME}")):
        try:
            lines = ledger_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            skipped += 1
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                skipped += 1
    return records, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "#270 Phase A: segmented lesson-treatment retro report "
            "(scaffolding — no significance assertions)."
        )
    )
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="also write the JSON report to this path",
    )
    args = parser.parse_args(argv)

    records, skipped = load_ledger_records(args.runs_dir)
    report = build_segmented_retro_report(records)
    report["provenance"]["ledger_files_skipped"] = skipped
    report["provenance"]["runs_dir"] = str(args.runs_dir)

    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
