#!/usr/bin/env python3
"""Historical adjudication reconciliation for issue #100.

Read-only by default. Classifies every research_runs row against the
adjudication state and judge artifacts, and proposes a bounded, idempotent
hash-backfill plan for historical completions that predate the case_hash
contract. **Never executes** unless ``--apply`` is passed (apply is
explicitly forbidden in production until reviewed).

Classification per case (key ``{case_id}_v{template_version}``):
- ``already_complete``       state completed + hash matches current  → nothing
- ``hash_backfill_eligible`` state completed + hash missing + BOTH judge
                             outputs exist + durable final adjudication
                             artifact (silver/ or review/ with terminal
                             resolution) + matching template version/identity
- ``rejudge``                current hash differs from stored hash
- ``pending``                no completion state → normal discovery path
- ``unjudgeable_*``          per judge_materialization reason codes
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.discover_judge_cases import (  # noqa: E402
    _compute_case_hash,
    _parse_cutoff,
    _normalize_case_hash,
)
from trader.judge_materialization import classify_case  # noqa: E402


def _durably_adjudicated(
    case_id: str,
    bench_dir: Path,
    template_version: str,
) -> bool:
    """Final adjudication is durably proven by a persisted silver/review file.

    Judge-file existence alone is NOT proof of completion; a terminal
    adjudication artifact (silver label or review entry with a recorded
    resolution in adjudication state) is required.
    """
    for sub in ("silver", "review"):
        d = bench_dir / sub
        if not d.exists():
            continue
        for f in d.glob(f"{case_id}*.json"):
            try:
                payload = json.loads(f.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if not isinstance(payload, dict):
                continue
            if sub == "silver" and payload.get("case_id") == case_id:
                return True
            if sub == "review":
                # review file must carry a terminal resolution marker
                if payload.get("case_id") == case_id and payload.get(
                    "resolution"
                ) in ("human_adjudicated", "silver_promoted", "resolved"):
                    return True
    return False


def reconcile(
    db_path: Path,
    bench_dir: Path,
    state_path: Path,
    template_version: str | None = None,
) -> dict:
    """Read-only reconciliation report + proposed hash-backfill plan."""
    if template_version is None:
        from scripts.discover_judge_cases import get_judge_template_version

        template_version = get_judge_template_version()

    state: dict[str, dict] = {}
    if state_path.exists():
        try:
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                state = {k: v for k, v in raw.items() if isinstance(v, dict)}
        except (json.JSONDecodeError, OSError):
            raise SystemExit(f"ERROR: corrupt state file: {state_path}")

    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, market_id, phase, created_at, assessment_json "
        "FROM research_runs ORDER BY created_at"
    ).fetchall()
    conn.close()

    report: dict[str, list] = {
        "already_complete": [],
        "hash_backfill_eligible": [],
        "rejudge": [],
        "pending": [],
        "unjudgeable": [],
    }
    for row in rows:
        case_id = str(row["id"])
        key = f"{case_id}_v{template_version}"
        assessment = json.loads(row["assessment_json"] or "{}")

        try:
            cutoff = _parse_cutoff(assessment)
        except ValueError:
            report["unjudgeable"].append(
                {"case_id": case_id, "reason": "UNJUDGEABLE_INVALID_CUTOFF"}
            )
            continue
        classification = classify_case(
            {
                "case_id": case_id,
                "market_id": row["market_id"],
                "phase": row["phase"],
                "cutoff_at": cutoff,
                "research": assessment,
            }
        )
        if classification["status"] == "UNJUDGEABLE":
            report["unjudgeable"].append(
                {"case_id": case_id, "reason": classification["reason"]}
            )
            continue

        current_hash = _compute_case_hash(
            case_id, str(row["market_id"]), str(row["phase"]),
            cutoff or "", str(row["assessment_json"]),
        )
        entry = state.get(key)
        if entry and entry.get("completed") is True:
            stored = _normalize_case_hash(entry.get("case_hash"))
            if stored is not None:
                if stored == _normalize_case_hash(current_hash):
                    report["already_complete"].append({"case_id": case_id})
                else:
                    report["rejudge"].append(
                        {"case_id": case_id, "stored_hash": entry.get("case_hash"),
                         "current_hash": current_hash}
                    )
            else:
                # completed + missing hash → backfill only if durably proven
                if (
                    entry.get("all_succeeded") is True
                    and _durably_adjudicated(case_id, bench_dir, template_version)
                ):
                    report["hash_backfill_eligible"].append(
                        {"case_id": case_id, "current_hash": current_hash,
                         "state_key": key}
                    )
                else:
                    report["pending"].append(
                        {"case_id": case_id, "note": "completed missing hash, "
                         "final adjudication not durably proven"}
                    )
        else:
            report["pending"].append({"case_id": case_id})

    return {
        "template_version": template_version,
        "total_rows": len(rows),
        "counts": {k: len(v) for k, v in report.items()},
        "detail": report,
    }


def apply_backfill(state_path: Path, plan: list[dict]) -> int:
    """Idempotent, bounded backfill: write current case_hash into state.

    Only touches entries listed in the reviewed plan; refuses when an entry
    already has a non-null hash (idempotent no-op).
    """
    state = json.loads(state_path.read_text(encoding="utf-8"))
    applied = 0
    for item in plan:
        key = item["state_key"]
        entry = state.get(key)
        if not isinstance(entry, dict):
            continue
        if entry.get("case_hash"):
            continue  # already backfilled / reviewed value wins
        entry["case_hash"] = item["current_hash"]
        entry["hash_backfilled"] = True
        applied += 1
    state_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return applied


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=PROJECT_ROOT / "data/trader.db")
    parser.add_argument(
        "--bench-dir", type=Path,
        default=PROJECT_ROOT / "data/research-bench",
    )
    parser.add_argument(
        "--state", type=Path,
        default=PROJECT_ROOT / "data/research-bench/adjudication-state.json",
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--apply", action="store_true",
        help="Execute the proposed hash backfill (FORBIDDEN in production "
             "before review; default is dry-run)",
    )
    args = parser.parse_args()

    result = reconcile(args.db, args.bench_dir, args.state)

    if args.apply:
        plan = result["detail"]["hash_backfill_eligible"]
        applied = apply_backfill(args.state, plan)
        result["applied"] = applied

    out = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(out + "\n", encoding="utf-8")
        print(f"reconciliation → {args.output}")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
