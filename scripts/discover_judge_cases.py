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
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# Status constants for discovered cases
STATUS_PENDING = "PENDING"
STATUS_UNJUDGEABLE = "UNJUDGEABLE"


def _parse_cutoff(assessment: dict[str, Any]) -> str | None:
    """Extract and validate a cutoff timestamp from assessment fields.

    Returns an ISO string if valid, None if missing.
    Raises ValueError if present but invalid.
    """
    raw = assessment.get("cutoff_at") or assessment.get("researched_at")
    if not raw:
        return None
    raw = str(raw).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid cutoff_at/researched_at: {raw!r}") from exc


def _compute_case_hash(case_id: str, market_id: str, phase: str, cutoff_at: str, research_json: str) -> str:
    """Compute a deterministic SHA-256 hash for a judge case.

    Uses canonical (sorted-key) JSON serialization so that the hash is
    invariant to whitespace/key-order differences in the raw stored JSON.
    """
    try:
        parsed = json.loads(research_json)
        canonical = json.dumps(parsed, sort_keys=True, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        canonical = research_json  # fallback to raw if unparseable
    payload = f"{case_id}|{market_id}|{phase}|{cutoff_at}|{canonical}"
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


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
    completion_state_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Query DB for research artifacts and find those without complete judge coverage.

    Returns a list of **structured** judge-ready cases:
        case_id, market_id, phase, cutoff_at, case_hash,
        template_version, research (parsed assessment dict), status

    A case with an invalid or missing cutoff is returned with
    ``status=UNJUDGEABLE`` so the caller can record it without judging.

    Idempotency is enforced via the completion-state file
    (``adjudication-state.json``) if provided, falling back to
    judge-file-existence check otherwise.
    """
    if template_version is None:
        template_version = get_judge_template_version()

    # Load completion state for idempotency.
    # State entries are dicts: {"completed": bool, "all_succeeded": bool, "case_hash": str|None, ...}.
    # A case is suppressed ONLY when completed=True, all_succeeded=True,
    # AND the stored case_hash matches the current case_hash.
    completed_state: dict[str, dict] = {}
    use_completion_state = completion_state_path is not None
    if use_completion_state and completion_state_path and completion_state_path.exists():
        try:
            raw_state = json.loads(completion_state_path.read_text(encoding="utf-8"))
            if isinstance(raw_state, dict):
                for key, val in raw_state.items():
                    if isinstance(val, dict):
                        completed_state[key] = val
        except (json.JSONDecodeError, OSError):
            pass  # corrupt state → don't skip anything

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
        market_id = str(row["market_id"])
        phase = str(row["phase"])
        assessment_raw = str(row["assessment_json"])

        # Parse assessment JSON
        try:
            assessment = json.loads(assessment_raw)
        except json.JSONDecodeError:
            assessment = {}

        # Try to extract/validate cutoff
        try:
            cutoff_at = _parse_cutoff(assessment)
        except ValueError:
            # Invalid cutoff → UNJUDGEABLE
            pending.append({
                "case_id": case_id,
                "market_id": market_id,
                "phase": phase,
                "cutoff_at": None,
                "case_hash": None,
                "template_version": template_version,
                "status": STATUS_UNJUDGEABLE,
                "reason": "invalid_cutoff",
                "research": assessment,
            })
            continue

        if cutoff_at is None:
            # Missing cutoff → UNJUDGEABLE
            pending.append({
                "case_id": case_id,
                "market_id": market_id,
                "phase": phase,
                "cutoff_at": None,
                "case_hash": None,
                "template_version": template_version,
                "status": STATUS_UNJUDGEABLE,
                "reason": "missing_cutoff",
                "research": assessment,
            })
            continue

        case_hash = _compute_case_hash(
            case_id, market_id, phase, cutoff_at, assessment_raw
        )

        # Idempotency check:
        # - When completion_state_path is provided, use ONLY completion state
        #   (crash recovery: files may exist but case is not completed).
        #   A case is skipped ONLY when completed=True, all_succeeded=True,
        #   AND stored case_hash == current case_hash.
        # - When no completion_state_path, fall back to file existence.
        state_key = f"{case_id}_v{template_version}"
        if use_completion_state:
            entry = completed_state.get(state_key)
            if (
                entry
                and entry.get("completed") is True
                and entry.get("all_succeeded") is True
                and entry.get("case_hash") == case_hash
            ):
                continue
        else:
            # Fallback: check judge file existence
            all_present = True
            for judge_id in required_judge_ids:
                expected_filename = f"{case_id}_{judge_id}_v{template_version}.json"
                if not (judges_dir / expected_filename).exists():
                    all_present = False
                    break
            if all_present:
                continue

        pending.append({
            "case_id": case_id,
            "market_id": market_id,
            "phase": phase,
            "created_at": str(row["created_at"]),
            "cutoff_at": cutoff_at,
            "case_hash": case_hash,
            "template_version": template_version,
            "status": STATUS_PENDING,
            "research": assessment,
        })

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
    parser.add_argument(
        "--completion-state",
        type=Path,
        default=None,
        help="Path to adjudication-state.json for completion-based idempotency",
    )
    args = parser.parse_args()

    if not args.db.exists():
        print(f"ERROR: DB not found: {args.db}", file=sys.stderr)
        return 1

    # Default completion state path
    completion_state = args.completion_state or (
        PROJECT_ROOT / "data/research-bench/adjudication-state.json"
    )

    pending = discover_pending_judge_cases(
        args.db, args.judges_dir,
        template_version=args.template_version,
        completion_state_path=completion_state,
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
