#!/usr/bin/env python3
"""CLI for running evolution evidence collection (issue #41).

Designed to be called by OpenClaw cron or manual review.

Usage:
    python scripts/run_evolution_review.py --db data/trader.db --config config.toml
    python scripts/run_evolution_review.py --db data/trader.db --output data/evolution/evidence-latest.json

The recommendation logic uses the evidence watermark to determine whether
≥30 **new** resolved observations have accumulated since the last similar
proposal — not just the cumulative total.

All trigger paths (base evidence, eval failures, repeating patterns) go
through the watermark.  No OR bypass — an old eval failure or repeating
pattern cannot re-trigger proposals after it has been seen.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.dbpaths import resolve_db_path  # noqa: E402
from trader.delegation import persist_evolution_snapshot  # noqa: E402
from trader.evidence_watermark import (  # noqa: E402
    artifact_fingerprint,
    check_artifact_watermark,
    check_new_evidence_trigger,
)
from trader.evolution_evidence import collect_evidence  # noqa: E402
from trader.lessons.datasources import (  # noqa: E402
    default_football_db,
    default_ledgers_db,
)
from trader.lessons.registry import LessonRegistry  # noqa: E402
from trader.lessons.service import scan_drift  # noqa: E402
from trader.lessons.validators import ValidationContext  # noqa: E402
from trader.proposal_budget import MIN_RESOLVED_SAMPLES  # noqa: E402

# ── Activation-safety sentinel (P0-5) ──────────────────────────────
# Evolution is default-OFF. Explicit sentinel file must exist for any
# evolution action (review or submission) to proceed.
ENABLED_SENTINEL = Path("data/evolution/.enabled")


def is_evolution_enabled() -> bool:
    """Check if evolution is explicitly enabled.

    Project contract: merge #41 dormant. The sentinel file
    ``data/evolution/.enabled`` must exist for evolution actions
    to proceed. Absence = disabled (default-off).
    """
    return ENABLED_SENTINEL.exists()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect structured evidence for evolution review."
    )
    parser.add_argument("--db", default=None, type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--watermark",
        type=Path,
        default=None,
        help="Override evidence watermark file path",
    )
    args = parser.parse_args()

    # ── Activation-safety default-off guard (P0-5) ───────────────────
    if not is_evolution_enabled():
        disabled_result = {
            "evolution_review": {
                "recommendation": "disabled",
                "sufficient_evidence": False,
                "message": "evolution is disabled (default-off guard); "
                           "create data/evolution/.enabled to activate",
            }
        }
        rendered = json.dumps(disabled_result, indent=2, sort_keys=True) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0

    # ── P1-2 (final review): drift scan wired into the daily review
    # job (#215 original acceptance). Read-only over historical data +
    # append-only ``lesson_marked_stale`` events on confirmed drift;
    # any failure is a warning field and NEVER breaks the main
    # evidence-collection workflow.
    lesson_drift = run_lesson_drift_scan(Path("data/lesson-registry"))

    evidence = collect_evidence(
        resolve_db_path(args.db),
        args.config,
        # P1-1 (review): validated lessons from the #215 registry must
        # reach real evolution evidence; without this override the
        # collector would never see them in production.
        lessons_registry_dir=Path("data/lesson-registry"),
    )
    evidence["lesson_drift_scan"] = lesson_drift

    # Add evolution review metadata with watermark-based trigger check
    resolved = evidence.get("resolved_sample_count", 0)
    strategy_key = (
        evidence.get("config_summary", {}).get("active_strategy_key", "")
    )
    active_shadow_count = len(evidence.get("active_experiments", []))

    # Check watermark for new-evidence trigger (base trigger)
    trigger_check = check_new_evidence_trigger(
        strategy_key,
        resolved,
        path=args.watermark,
    )

    # Check eval failures through watermark (no OR bypass)
    eval_failures = _check_eval_failures(evidence)
    eval_failure_new = False
    eval_failure_fingerprint = None
    if eval_failures:
        # Compute stable artifact fingerprint for the eval failure(s)
        eval_failure_fingerprint = artifact_fingerprint("eval_failure", eval_failures)
        eval_failure_new = check_artifact_watermark(
            "eval_failure", eval_failure_fingerprint, path=args.watermark
        )

    # Check repeating patterns through watermark
    repeating_patterns = _check_repeating_patterns(evidence)
    repeating_pattern_new = False
    repeating_pattern_fingerprint = None
    if repeating_patterns:
        repeating_pattern_fingerprint = artifact_fingerprint(
            "repeating_pattern", repeating_patterns
        )
        repeating_pattern_new = check_artifact_watermark(
            "repeating_pattern", repeating_pattern_fingerprint, path=args.watermark
        )

    # Check ResearchBench/VetoBench status changes through watermark
    researchbench_new = False
    researchbench_fingerprint = None
    rb_data = evidence.get("research_bench", {})
    if rb_data and rb_data.get("_provenance", {}).get("exists"):
        # Compute fingerprint from RB status AND content signatures
        # (counts alone miss content changes with unchanged counts)
        rb_items = rb_data.get("silver_items", [])
        rb_content_sigs = sorted(
            item.get("content_hash", item.get("id", ""))
            for item in rb_items
            if isinstance(item, dict)
        ) if isinstance(rb_items, list) else []
        # #100 final acceptance P1: trigger material is DURABLE
        # supervision only — silver_count + silver content signatures.
        # pending_judge_cases and unresolved review_count are diagnostic
        # counts (kept in collect_evidence output) and must NOT influence
        # the trigger: normal <=20 backlog drain changes those counts even
        # when the durable Silver supervision set is identical.
        rb_status = {
            "silver_count": rb_data.get("silver_count", 0),
            "content_signatures": rb_content_sigs,
        }
        researchbench_fingerprint = artifact_fingerprint("researchbench", rb_status)
        researchbench_new = check_artifact_watermark(
            "researchbench", researchbench_fingerprint, path=args.watermark
        )

    # Issue #183: hindsight-gap missing-signal patterns through the
    # same watermark anti-spam semantics (same fingerprint → no re-trigger).
    hindsight_new = False
    hindsight_fingerprint = None
    hindsight_patterns = evidence.get("hindsight_patterns", {})
    if hindsight_patterns.get("available") and hindsight_patterns.get("signal_category_breakdown"):
        # Durable trigger material only: per-category counts + distinct
        # market ids. A brand-new missing-signal market or category change
        # mints a new fingerprint; identical content never re-triggers.
        breakdown = hindsight_patterns["signal_category_breakdown"]
        hindsight_status = {
            category: {
                "count": data.get("count", 0),
                "market_ids": data.get("market_ids", []),
            }
            for category, data in sorted(breakdown.items())
            if isinstance(data, dict)
        }
        hindsight_fingerprint = artifact_fingerprint("hindsight_pattern", hindsight_status)
        hindsight_new = check_artifact_watermark(
            "hindsight_pattern", hindsight_fingerprint, path=args.watermark
        )

    # Determine recommendation: ALL triggers must pass watermark
    # No OR bypass — only trigger if watermark says evidence is genuinely new
    if active_shadow_count > 0:
        recommendation = "active_shadow_exists_no_new_proposal"
        trigger = False
        trigger_sources = []
    elif trigger_check["trigger"]:
        # Base evidence trigger passed watermark
        trigger = True
        trigger_sources = ["new_resolved_samples"]
        # Eval failures and repeating patterns are additional context,
        # but they also must pass their own watermark to be reported as "new"
        if eval_failure_new:
            trigger_sources.append("new_eval_failure")
        if repeating_pattern_new:
            trigger_sources.append("new_repeating_pattern")
        if researchbench_new:
            trigger_sources.append("new_researchbench_status")
        if hindsight_new:
            trigger_sources.append("new_hindsight_pattern")
    elif eval_failure_new:
        # New eval failure (not seen before) can trigger on its own
        trigger = True
        trigger_sources = ["new_eval_failure"]
    elif repeating_pattern_new:
        trigger = True
        trigger_sources = ["new_repeating_pattern"]
    elif researchbench_new:
        trigger = True
        trigger_sources = ["new_researchbench_status"]
    elif hindsight_new:
        # Issue #183: a new (watermark-unseen) hindsight missing-signal
        # pattern repetition is legitimate proposal evidence on its own.
        trigger = True
        trigger_sources = ["new_hindsight_pattern"]
    else:
        recommendation = "insufficient_new_evidence_no_proposal"
        trigger = False
        trigger_sources = []

    if trigger:
        recommendation = "evidence_sufficient"

    evidence["evolution_review"] = {
        "sufficient_evidence": trigger,
        "recommendation": recommendation,
        "trigger_reason": trigger_check["reason"],
        "trigger_sources": trigger_sources,
        "new_samples_since_last": trigger_check["new_samples"],
        "last_proposal_timestamp": trigger_check.get("last_proposal_timestamp"),
        "min_new_samples_required": MIN_RESOLVED_SAMPLES,
        "resolved_sample_count": resolved,
        "active_shadow_count": active_shadow_count,
        "repeating_patterns_detected": repeating_patterns,
        "repeating_patterns_is_new": repeating_pattern_new,
        "eval_failures_detected": eval_failures,
        "eval_failures_is_new": eval_failure_new,
        # Expose fingerprints so the caller can record them after proposal
        "eval_failure_fingerprint": eval_failure_fingerprint,
        "repeating_pattern_fingerprint": repeating_pattern_fingerprint,
        "researchbench_fingerprint": researchbench_fingerprint,
        "researchbench_is_new": researchbench_new,
        "hindsight_patterns_is_new": hindsight_new,
        "hindsight_pattern_fingerprint": hindsight_fingerprint,
    }

    rendered = json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n"

    # Deterministic immutable snapshot identity (issue #77 Phase 3):
    # snapshot_id is a pure content hash minted by the shared helper in
    # trader.delegation — same content always yields the same identity;
    # any content change yields a new one. The immutable snapshot is
    # persisted under data/evolution/snapshots/ so later runs overwriting
    # evidence-latest.json cannot destroy the audit trail.
    snapshot_id = None
    snapshot_path = None
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        snapshot_id, snapshot_path = persist_evolution_snapshot(
            rendered, args.output.parent
        )
        # latest stays a plain copy/pointer; snapshots/ is the authority
        args.output.write_text(rendered, encoding="utf-8")

    # Machine-readable identity line for the orchestrator (stderr keeps
    # stdout clean for the evidence JSON itself).
    print(
        json.dumps(
            {
                "snapshot_id": snapshot_id,
                "snapshot_path": str(snapshot_path) if snapshot_path else None,
            }
        ),
        file=sys.stderr,
    )
    print(rendered, end="")

    return 0


def run_lesson_drift_scan(registry_root: Path) -> dict:
    """P1-2 (final review): drift scan sidecar for the daily review job.

    Read-only over historical data + append-only ``lesson_marked_stale``
    events on confirmed drift; ANY failure is captured as a warning
    payload and never breaks the main evidence-collection workflow.
    """
    try:
        registry = LessonRegistry(registry_root)
        if not registry.events_path.exists():
            return {"available": False, "reason": "registry_missing"}
        return {
            "available": True,
            **scan_drift(
                registry,
                ValidationContext(
                    football_db=default_football_db(),
                    ledgers_db=default_ledgers_db(),
                ),
            ),
        }
    except Exception as exc:  # noqa: BLE001 - read-only sidecar
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


def _check_repeating_patterns(evidence: dict) -> list:
    """Check eval results for repeating patterns.

    Returns a list of failing eval result signatures (stable descriptors).
    Empty list if none found.
    """
    failing = []
    eval_results = evidence.get("eval_results", [])
    for er in eval_results:
        if isinstance(er, dict) and not er.get("passed", True):
            # Build a stable signature for this failure
            sig = {
                "name": er.get("name", "unknown"),
                "version": er.get("version", "unknown"),
                "passed": False,
            }
            failing.append(sig)
    return failing


def _check_eval_failures(evidence: dict) -> list:
    """Check for eval failures that could justify a proposal.

    Returns a list of failing eval descriptors. Empty list if none.
    """
    failing = []
    eval_results = evidence.get("eval_results", [])
    for er in eval_results:
        if isinstance(er, dict) and er.get("passed") is False:
            failing.append({
                "name": er.get("name", "unknown"),
                "version": er.get("version", "unknown"),
                "pass_rate": er.get("pass_rate", 0.0),
            })
    # Also check production evals
    prod_evals = evidence.get("production_evals", {})
    if isinstance(prod_evals, dict):
        prod = prod_evals.get("production_latest", {})
        if isinstance(prod, dict) and prod.get("passed") is False:
            failing.append({
                "name": "production_latest",
                "version": prod.get("version", "unknown"),
                "pass_rate": prod.get("pass_rate", 0.0),
            })
    return failing


if __name__ == "__main__":
    raise SystemExit(main())
