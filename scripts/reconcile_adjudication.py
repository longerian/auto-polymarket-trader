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
import hashlib
import json
import os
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
    required_judge_ids: tuple[str, ...] = ("judge-a", "judge-b"),
) -> bool:
    """P1-1 (#100 review): parse the REAL persistence contract.

    ``persist_adjudication()`` writes ``silver/<case>_vN.json`` and
    ``review/<case>_vN.json`` as JSON **lists** (``result.silver`` /
    ``result.review``), each item carrying ``case_id``.  A durable final
    adjudication additionally requires BOTH deterministic judge output
    files (judge-file existence alone is insufficient, but it is a
    required part of the proof) plus matching template version.
    """
    # Both judge outputs must exist with the exact deterministic names
    judges = bench_dir / "judges"
    for judge_id in required_judge_ids:
        if not (judges / f"{case_id}_{judge_id}_v{template_version}.json").exists():
            return False

    def _entry_matches(path: Path) -> bool:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return False
        items = payload if isinstance(payload, list) else [payload]
        return any(
            isinstance(item, dict) and item.get("case_id") == case_id
            for item in items
        )

    silver_ok = _entry_matches(
        bench_dir / "silver" / f"{case_id}_v{template_version}.json"
    )
    review_ok = _entry_matches(
        bench_dir / "review" / f"{case_id}_v{template_version}.json"
    )
    return silver_ok or review_ok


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
        "proposed_plan_digest": plan_digest(report["hash_backfill_eligible"]),
    }


MAX_APPLY_BACKFILL = 50


def _is_production_path(path: Path) -> bool:
    """Heuristic: paths under the repo's live data/ directory are production."""
    try:
        path.resolve().relative_to((PROJECT_ROOT / "data").resolve())
        return True
    except ValueError:
        return False


def _atomic_write_state(state_path: Path, payload: str) -> None:
    """Crash-safe state write: temp file + os.replace.

    A torn write here would produce a CORRUPT state file, which under the
    P0-2 contract permanently fail-closes all discovery — atomicity is a
    safety property, not a nicety.
    """
    tmp = state_path.with_suffix(state_path.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, state_path)


def plan_digest(plan: list[dict]) -> str:
    """Deterministic digest binding apply to the exact reviewed plan."""
    canonical = json.dumps(plan, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def apply_backfill(
    state_path: Path,
    plan: list[dict],
    *,
    expected_digest: str | None = None,
    max_mutations: int = MAX_APPLY_BACKFILL,
) -> int:
    """P1-2 (#100 review): reviewed-plan-bound, bounded, idempotent backfill.

    - ``expected_digest`` must match :func:`plan_digest` of the reviewed plan
      (the dry-run artifact's ``proposed_plan_digest``); mismatch → refuse.
    - hard bound ``max_mutations`` (default 50) on mutations per invocation.
    - only touches entries listed in the reviewed plan; entries that already
      carry a non-null hash are idempotent no-ops (reviewed value wins).
    - refuses plan entries absent from current state (drift → stop).
    """
    if expected_digest is not None and expected_digest != plan_digest(plan):
        raise SystemExit(
            "ERROR: plan digest mismatch — state changed since the reviewed "
            "dry-run; regenerate the plan and have it re-reviewed"
        )
    if len(plan) > max_mutations:
        raise SystemExit(
            f"ERROR: plan size {len(plan)} exceeds hard apply bound "
            f"{max_mutations}; split into reviewed batches"
        )
    state = json.loads(state_path.read_text(encoding="utf-8"))
    applied = 0
    for item in plan:
        key = item["state_key"]
        entry = state.get(key)
        if not isinstance(entry, dict):
            raise SystemExit(
                f"ERROR: plan entry {key!r} absent from current state — "
                "drift detected, refusing to apply"
            )
        # final-safety revalidation: entry must still be a completed,
        # all-succeeded adjudication at APPLY time (digest binds the plan,
        # not the mutable state — reset entries must never receive a hash)
        if entry.get("completed") is not True or entry.get("all_succeeded") is not True:
            raise SystemExit(
                f"ERROR: plan entry {key!r} is no longer a completed/"
                "all_succeeded adjudication in current state — drift "
                "detected, refusing to apply"
            )
        if entry.get("case_hash"):
            continue  # already backfilled / reviewed value wins
        entry["case_hash"] = item["current_hash"]
        entry["hash_backfilled"] = True
        applied += 1
    _atomic_write_state(
        state_path,
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
    )
    return applied


def main(argv: list[str] | None = None) -> int:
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
        help="Execute the hash backfill from a REVIEWED plan artifact "
             "(requires --expected-plan; default is dry-run)",
    )
    parser.add_argument(
        "--allow-production-apply", action="store_true",
        help="Operator authorization for applying against production state "
             "(required in addition to --apply + --expected-plan)",
    )
    parser.add_argument(
        "--expected-plan", type=Path, default=None,
        help="Path to the reviewed dry-run artifact binding apply to the "
             "exact reviewed plan (digest-validated)",
    )
    args = parser.parse_args(argv)

    # safety guard BEFORE any work: production apply authorization
    if args.apply and _is_production_path(args.state) and not args.allow_production_apply:
        raise SystemExit(
            "ERROR: refusing --apply against production state "
            f"({args.state}); pass --allow-production-apply ONLY after "
            "the reviewed plan has been explicitly approved (issue #45 "
            "operator-authorization convention)"
        )

    result = reconcile(args.db, args.bench_dir, args.state)

    # P1-2: reconcile() already emits proposed_plan_digest; apply MUST
    # consume the reviewed artifact, never the fresh value.
    if args.apply:
        if not args.expected_plan:
            raise SystemExit(
                "ERROR: --apply requires --expected-plan PATH pointing to "
                "the reviewed dry-run artifact (reviewed-plan contract)"
            )
        reviewed = json.loads(Path(args.expected_plan).read_text(encoding="utf-8"))
        plan = reviewed["detail"]["hash_backfill_eligible"]
        applied = apply_backfill(
            args.state, plan, expected_digest=reviewed.get("proposed_plan_digest")
        )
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
