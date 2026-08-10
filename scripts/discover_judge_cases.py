#!/usr/bin/env python3
"""Deterministic discovery of pending judge cases from the research_runs DB table.

Queries the SQLite ``research_runs`` table for all research artifacts, then
checks ``data/research-bench/judges/`` for existing judge outputs (keyed by
``case_id`` + ``judge_template_version``).  Cases lacking complete judge
coverage are returned as a JSON list.

Usage::

    python scripts/discover_judge_cases.py --db data/trader.db
    python scripts/discover_judge_cases.py --db data/trader.db --template-version 1

Idempotency: judge output filenames follow the pattern
``{case_id}_{judge_id}_v{template_version}.json`` (no timestamp).
Re-running with the same template version overwrites existing outputs rather
than creating duplicates.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def get_judge_template_version() -> str:
    """Extract the template version from the judge prompt template file."""
    template_path = PROJECT_ROOT / "evals/research/judge-prompt-template.md"
    if not template_path.exists():
        return "1"  # fallback
    for line in template_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("- **Template version**:"):
            return line.split(":", 1)[1].strip()
    return "1"


def discover_pending_judge_cases(
    db_path: Path,
    judges_dir: Path,
    template_version: str | None = None,
    required_judge_ids: tuple[str, ...] = ("judge-a", "judge-b"),
) -> list[dict[str, Any]]:
    """Query DB for research artifacts and find those without complete judge coverage.

    Returns a list of dicts with keys:
        case_id, market_id, phase, created_at, assessment_json, template_version
    """
    if template_version is None:
        template_version = get_judge_template_version()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, market_id, phase, created_at, assessment_json FROM research_runs "
            "ORDER BY created_at"
        ).fetchall()
    finally:
        conn.close()

    pending: list[dict[str, Any]] = []
    for row in rows:
        case_id = str(row["id"])
        # Check if all required judges have output for this case + version
        all_present = True
        for judge_id in required_judge_ids:
            expected_filename = f"{case_id}_{judge_id}_v{template_version}.json"
            if not (judges_dir / expected_filename).exists():
                all_present = False
                break

        if not all_present:
            pending.append(
                {
                    "case_id": case_id,
                    "market_id": str(row["market_id"]),
                    "phase": str(row["phase"]),
                    "created_at": str(row["created_at"]),
                    "assessment_json": str(row["assessment_json"]),
                    "template_version": template_version,
                }
            )

    return pending


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Discover pending judge cases from research_runs DB table."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("data/trader.db"),
        help="Path to trader.db (default: data/trader.db)",
    )
    parser.add_argument(
        "--judges-dir",
        type=Path,
        default=Path("data/research-bench/judges"),
        help="Directory of existing judge outputs",
    )
    parser.add_argument(
        "--template-version",
        type=str,
        default=None,
        help="Judge template version (auto-detected from template file if omitted)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output JSON file (default: stdout)",
    )
    args = parser.parse_args()

    if not args.db.exists():
        print(f"ERROR: DB not found: {args.db}", file=sys.stderr)
        return 1

    pending = discover_pending_judge_cases(
        args.db, args.judges_dir, template_version=args.template_version
    )

    output = json.dumps(pending, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
        print(f"Found {len(pending)} pending judge cases → {args.output}")
    else:
        print(output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
