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
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.judge_materialization import (  # noqa: E402
    STATUS_COMPLETED,
    STATUS_READY,
    classify_case,
)

# Hard batch limit for judge-ready cases per discovery run (issue #100 G).
# Deterministic Python enforcement — not just prompt prose.
MAX_BATCH_DEFAULT = 20


class AdjudicationStateError(RuntimeError):
    """adjudication-state.json is missing/corrupt in production mode.

    Fail closed instead of silently re-discovering the full history.
    """


def _normalize_case_hash(value: str | None) -> str | None:
    """Normalize case_hash for comparison: strip an optional 'sha256:' prefix.

    Issue #100 root cause 2: state written by older code stored the bare hex
    while discovery computes the 'sha256:'-prefixed form, so completed cases
    were never suppressed.
    """
    if not value:
        return None
    v = str(value).strip()
    if v.startswith("sha256:"):
        v = v[len("sha256:"):]
    return v.lower() or None


# Status constants for discovered cases
STATUS_PENDING = "PENDING"
STATUS_UNJUDGEABLE = "UNJUDGEABLE"


def _is_terminal_resolution(entry: dict[str, Any] | None) -> bool:
    """True when a state entry records a TERMINAL human adjudication.

    Issue #318: entries carrying ``resolution`` (e.g. "human CLEAR ...") or
    ``human_adjudication`` (e.g. "CLEAR"/"WATCH") are terminally decided by
    a human.  These legacy human entries often lack ``case_hash`` /
    ``template_version``, so the strict hash-match idempotency check never
    suppressed them — the case was re-discovered as READY every night.
    A terminal human decision is final: suppress regardless of hash.

    Note (issue #318 review P3-3): terminality depends ONLY on the human
    resolution being present — the ``completed`` flag is deliberately NOT
    consulted.  A human terminal adjudication is terminal even when the
    entry was never marked completed (legacy entries often predate the
    completion-marking machinery), so ``completed=False`` still suppresses.
    """
    if not isinstance(entry, dict):
        return False
    return bool(entry.get("resolution") or entry.get("human_adjudication"))


_VARIANT_SUFFIX_RE = re.compile(r"-t(?:2|24)-[0-9a-f]{6,}$")


def _variant_base(case_id: str) -> str:
    """Strip a ``-t2-<hex>`` / ``-t24-<hex>`` variant suffix from a case id.

    Issue #318: the same market is researched at several phases (t0, T-2,
    T-24) producing sibling case ids like ``daily-...-m021`` and
    ``daily-...-m021-t24-5e7b95136b14``.  A terminal human resolution on
    ANY sibling closes the market's case family: every variant must be
    suppressed from further judge spawning.  Ids without a variant suffix
    (including the ``edge-sized-v2:*`` namespace) map to themselves.
    """
    return _VARIANT_SUFFIX_RE.sub("", case_id)


def _state_key_base(state_key: str) -> str:
    """Strip the trailing ``_v<template_version>`` from a state key."""
    return re.sub(r"_v\d+$", "", state_key)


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
    *,
    fail_closed_on_state_error: bool = True,
    max_batch: int | None = MAX_BATCH_DEFAULT,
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
    if use_completion_state and completion_state_path:
        if completion_state_path.exists():
            # P0-2 (#100 review): CORRUPT state ALWAYS fails closed — the
            # bootstrap escape hatch applies to a MISSING fresh-install
            # state only and must never mask a corrupted one.
            try:
                raw_state = json.loads(completion_state_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                raise AdjudicationStateError(
                    f"adjudication-state.json is corrupt: {exc}; "
                    "refusing to overwrite pending-judge-cases.json "
                    "with a mass rediscovery (bootstrap mode does NOT "
                    "apply to corrupt state)"
                ) from exc
            if isinstance(raw_state, dict):
                for key, val in raw_state.items():
                    if isinstance(val, dict):
                        completed_state[key] = val
            else:
                raise AdjudicationStateError(
                    "adjudication-state.json has unexpected top-level "
                    f"type {type(raw_state).__name__}; refusing mass "
                    "rediscovery (bootstrap mode does NOT apply to "
                    "corrupt state)"
                )
        elif fail_closed_on_state_error:
            # Issue #100 E: missing state in production mode → fail closed.
            # Explicit bootstrap is provided via --bootstrap-state CLI flag
            # (MISSING file only; corrupt always raises above).
            raise AdjudicationStateError(
                f"adjudication state not found at {completion_state_path}; "
                "normal production discovery refuses to run without it "
                "(use --bootstrap-state for a fresh install)"
            )

    from trader.dbpaths import guard_live_db

    # Issue #318: family-wide terminal-resolution index.  Any state entry
    # (any template version, any phase variant) carrying a terminal human
    # resolution closes the whole case family: sibling t0/t2/t24 variants
    # of the same market must never be re-listed as READY.  Real-world
    # case: daily-20260904T120149Z-m021_v1 held "resolution: human CLEAR
    # 2026-09-18" while the t24 sibling kept re-entering the nightly plan,
    # inflating expected_spawn_count and firing #260 SPAWN-COUNT-MISMATCH.
    # Also apply _variant_base(): real adjudication-state.json keys can be
    # variant keys WITHOUT the ``_v<version>`` suffix (e.g.
    # ``daily-20260829T000519Z-m001-t2-7e966fcb8985``).  Stripping only the
    # template suffix (P1 fix) would leave the t2/t24 suffix behind, so a
    # terminal resolution on such a sibling failed to close the family and
    # the siblings re-entered the nightly plan.
    terminal_bases: set[str] = {
        _variant_base(_state_key_base(state_key))
        for state_key, val in completed_state.items()
        if _is_terminal_resolution(val)
    }

    guard_live_db(db_path)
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

        # Issue #100 P2: ALL classification routes through the single
        # materialization classifier (stable UNJUDGEABLE_* vocabulary);
        # no ad-hoc early branches with divergent reason codes.
        classification = classify_case({
            "case_id": case_id,
            "market_id": market_id,
            "phase": phase,
            "cutoff_at": assessment.get("cutoff_at") or assessment.get("researched_at"),
            "research": assessment,
        })
        if classification["status"] != STATUS_READY:
            pending.append({
                "case_id": case_id,
                "market_id": market_id,
                "phase": phase,
                "cutoff_at": None,
                "case_hash": None,
                "template_version": template_version,
                "status": STATUS_UNJUDGEABLE,
                "reason": classification["reason"],
                "research": assessment,
            })
            continue
        cutoff_at = classification["cutoff_at"]

        case_hash = _compute_case_hash(
            case_id, market_id, phase, cutoff_at, assessment_raw
        )

        # Idempotency check:
        # - When completion_state_path is provided, use ONLY completion state
        #   (crash recovery: files may exist but case is not completed).
        #   A case is skipped ONLY when completed=True, all_succeeded=True,
        #   AND stored case_hash == current case_hash.
        # - When no completion_state_path, fall back to file existence.
        # Hash comparison is prefix-normalized (issue #100): the legacy
        # writer stored the bare hex; discovery computes 'sha256:<hex>'.
        state_key = f"{case_id}_v{template_version}"
        if use_completion_state:
            entry = completed_state.get(state_key)
            # Issue #318: terminal human resolution dominates — suppress even
            # when the legacy human entry lacks case_hash/template_version
            # (the strict hash-match below could never fire for those, so
            # human-adjudicated cases were re-discovered as READY nightly).
            if _is_terminal_resolution(entry):
                continue
            # Exact-key fallback for variant keys stored WITHOUT the
            # ``_v<version>`` suffix (see terminal_bases note above): a
            # terminal resolution under the bare case_id key also
            # suppresses the case itself (the family check below covers
            # the siblings).
            if entry is None and _is_terminal_resolution(
                completed_state.get(case_id)
            ):
                continue
            if (
                entry
                and entry.get("completed") is True
                and entry.get("all_succeeded") is True
                and _normalize_case_hash(entry.get("case_hash"))
                == _normalize_case_hash(case_hash)
            ):
                continue
            # Issue #318: a terminal resolution on ANY sibling variant
            # (t0/t2/t24) closes this case's family — suppress.
            if _variant_base(case_id) in terminal_bases:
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

        # P0-1 (#100 review): exactly ONE handoff representation — the
        # queue carries the CANONICAL MATERIALIZED case (flattened,
        # top-level evidence) so the existing blind-packet helpers can
        # never see the nested discovery shape again.
        # canonical materialized case fields merged at TOP level so the
        # existing blind-packet helpers read evidence directly off the entry
        entry = dict(classification["case"])  # evidence/ranking/researched_at...
        entry.update({
            "case_id": case_id,
            "market_id": market_id,
            "phase": phase,
            "created_at": str(row["created_at"]),
            "cutoff_at": cutoff_at,
            "case_hash": case_hash,
            "template_version": template_version,
            "status": STATUS_PENDING,
        })
        pending.append(entry)

    # Issue #100 G: deterministic hard batch limit. Rows are already in
    # stable created_at order; only the first max_batch READY cases enter
    # this occurrence's queue (unjudgeable entries are reported, not judged).
    # P1-3 (#100 review): hard per-occurrence cap <=20 — clamp out-of-range
    # values instead of honoring them (negative disables nothing, >20 drains
    # nothing larger). Manual larger drains must be a separate maintenance path.
    if max_batch is None or max_batch > MAX_BATCH_DEFAULT:
        max_batch = MAX_BATCH_DEFAULT
    if max_batch < 0:
        max_batch = 0
    ready = [c for c in pending if c.get("status") == STATUS_PENDING]
    overflow = ready[max_batch:]
    for c in overflow:
        c["status"] = "DEFERRED_BATCH_LIMIT"
    pending = [c for c in pending if c.get("status") != "DEFERRED_BATCH_LIMIT"]
    return pending


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Discover pending judge cases from research_runs DB table."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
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
    parser.add_argument(
        "--bootstrap-state",
        action="store_true",
        help="Allow discovery when adjudication state is missing (fresh install "
             "bootstrap); corrupt state still fails closed",
    )
    parser.add_argument(
        "--max-batch",
        type=int,
        default=MAX_BATCH_DEFAULT,
        help=f"Hard batch limit for judge-ready cases per run (default {MAX_BATCH_DEFAULT})",
    )
    args = parser.parse_args()

    from trader.dbpaths import resolve_db_path

    db_path = resolve_db_path(args.db)
    if not db_path.exists():
        print(f"ERROR: DB not found: {db_path}", file=sys.stderr)
        return 1

    # Default completion state path
    completion_state = args.completion_state or (
        PROJECT_ROOT / "data/research-bench/adjudication-state.json"
    )

    try:
        discovered = discover_pending_judge_cases(
            db_path, args.judges_dir,
            template_version=args.template_version,
            completion_state_path=completion_state,
            fail_closed_on_state_error=not args.bootstrap_state,
            max_batch=args.max_batch,
        )
    except AdjudicationStateError as exc:
        # Issue #100 E: fail closed — do NOT overwrite pending-judge-cases.json.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    # Issue #100 A: pending-judge-cases.json contains READY only;
    # unjudgeable cases are persisted separately with stable reason codes.
    ready = [c for c in discovered if c.get("status") == STATUS_PENDING]
    unjudgeable = [
        {k: v for k, v in c.items() if k != "research"}
        for c in discovered
        if c.get("status") == STATUS_UNJUDGEABLE
    ]

    output = json.dumps(ready, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
        print(f"Found {len(ready)} READY judge cases → {args.output}")
    else:
        print(output)

    # P2 (#100 review): always write the report deterministically, even when
    # empty — otherwise a stale prior report can survive a later clean run.
    report_path = (
        args.output.parent / "unjudgeable-cases.json"
        if args.output
        else PROJECT_ROOT / "data/research-bench/unjudgeable-cases.json"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(unjudgeable, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Recorded {len(unjudgeable)} UNJUDGEABLE cases → {report_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
