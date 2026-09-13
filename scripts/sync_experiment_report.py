#!/usr/bin/env python3
"""Sync a #40 paired-evaluation report into the experiment tracker (issue #41 fix).

Reads the **actual** ``evaluate_shadow_experiment.py`` output schema and
updates the experiment tracker accordingly.  OpenClaw must NOT manually
input ``--paired-samples`` or ``--status ready_for_human_review``.

Usage::

    python scripts/sync_experiment_report.py \
        --report data/evolution/experiments/exp-abc/paired-eval.json \
        --experiment-id exp-abc \
        [--tracker-dir data/evolution/experiments/tracker]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.experiment_tracker import (  # noqa: E402
    TRACKER_DIR,
    load_experiment,
    sample_tier,  # noqa: E402
    update_experiment_status,
)
from trader.lessons.lineage_runtime import (  # noqa: E402
    record_outcome_from_paired_rejection,
)

# ── Report schema → tracker status mapping ──────────────────────────────

GATE_OUTCOME_TO_STATUS: dict[str, str] = {
    "READY_FOR_HUMAN_REVIEW": "ready_for_human_review",
    "HOLD": "hold",
    "REJECT": "rejected",
}


def _compute_evidence_hash(evaluation: dict[str, Any]) -> str:
    """Compute a stable hash over material evidence fields.

    Includes fields that should trigger a new notification when changed:
    pair_count, confidence_tier, outcome, checks, overall metrics,
    evidence_gaps (as sorted tuple), baseline/candidate eval metrics,
    and full ResearchBench state (counts, pending cases, item fingerprints).

    R8 P0: The RB material fingerprint now includes:
    - silver_count / review_count (aggregate counts)
    - pending_judge_cases (hard-failure/pending state)
    - silver_items content fingerprint (sorted content_hash list)
    This ensures any material RB content change triggers a hash mismatch.
    """
    overall = evaluation.get("overall", {})
    evidence_gaps = evaluation.get("evidence_gaps", [])
    if isinstance(evidence_gaps, list):
        gaps_hashable = tuple(sorted(str(g) for g in evidence_gaps))
    else:
        gaps_hashable = ()

    baseline_eval = evaluation.get("baseline_eval") or {}
    candidate_eval = evaluation.get("candidate_eval") or {}
    rb = evaluation.get("researchbench_metrics") or {}

    # R8 P0: Build deterministic fingerprints for ALL RB item types
    silver_items = rb.get("silver_items") if isinstance(rb, dict) else None
    if isinstance(silver_items, list) and silver_items:
        silver_content_hashes = sorted(
            str(item.get("content_hash", ""))
            for item in silver_items
            if isinstance(item, dict)
        )
        silver_fingerprint = hashlib.sha256(
            "|".join(silver_content_hashes).encode("utf-8")
        ).hexdigest()[:16]
    else:
        silver_fingerprint = None

    review_items = rb.get("review_items") if isinstance(rb, dict) else None
    if isinstance(review_items, list) and review_items:
        review_content_hashes = sorted(
            str(item.get("content_hash", ""))
            for item in review_items
            if isinstance(item, dict)
        )
        review_fingerprint = hashlib.sha256(
            "|".join(review_content_hashes).encode("utf-8")
        ).hexdigest()[:16]
    else:
        review_fingerprint = None

    pending_content_hash = rb.get("pending_content_hash") if isinstance(rb, dict) else None

    material_fields = {
        "pair_count": evaluation.get("pair_count"),
        "confidence_tier": evaluation.get("confidence_tier"),
        "outcome": evaluation.get("outcome"),
        "checks": evaluation.get("checks"),
        "delta_hit_rate": overall.get("delta_hit_rate") if isinstance(overall, dict) else None,
        "delta_cumulative_return": overall.get("delta_cumulative_return") if isinstance(overall, dict) else None,
        "delta_max_drawdown": overall.get("delta_max_drawdown") if isinstance(overall, dict) else None,
        "evidence_gaps": gaps_hashable,
        "baseline_eval_passed": baseline_eval.get("passed") if isinstance(baseline_eval, dict) else None,
        "baseline_eval_pass_rate": baseline_eval.get("pass_rate") if isinstance(baseline_eval, dict) else None,
        "candidate_eval_passed": candidate_eval.get("passed") if isinstance(candidate_eval, dict) else None,
        "candidate_eval_pass_rate": candidate_eval.get("pass_rate") if isinstance(candidate_eval, dict) else None,
        "researchbench_silver": rb.get("silver_count") if isinstance(rb, dict) else None,
        "researchbench_review": rb.get("review_count") if isinstance(rb, dict) else None,
        "researchbench_pending": rb.get("pending_judge_cases") if isinstance(rb, dict) else None,
        "researchbench_silver_fingerprint": silver_fingerprint,
        "researchbench_review_fingerprint": review_fingerprint,
        "researchbench_pending_content_hash": pending_content_hash,
    }
    canonical = json.dumps(material_fields, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _build_tracker_evaluation(
    gate_outcome: str,
    pair_count: int,
    tier: str,
    paired_metrics: dict[str, Any],
    gate: dict[str, Any],
    bundle: dict[str, Any],
) -> dict[str, Any]:
    """Build a complete evaluation payload for the tracker and notifications.

    Preserves ALL evidence from the #40 report so the human-review
    notification includes the full payload: hypothesis-relevant fields,
    paired metrics, Eval/VetoBench evidence, subgroup caveats, and gaps.
    """
    # Extract overall metrics from paired_metrics (could be nested or flat)
    overall = paired_metrics.get("overall", {})
    if not overall and "delta_hit_rate" in paired_metrics:
        # paired_metrics IS the overall in some schemas
        overall = paired_metrics

    # Preserve subgroup data for caveats
    subgroup_t24 = paired_metrics.get("subgroup_t24") or gate.get(
        "paired_evaluation", {}
    ).get("subgroup_t24")
    subgroup_t2 = paired_metrics.get("subgroup_t2") or gate.get(
        "paired_evaluation", {}
    ).get("subgroup_t2")
    subgroup_leagues = paired_metrics.get("subgroup_leagues") or gate.get(
        "paired_evaluation", {}
    ).get("subgroup_leagues")

    # Preserve Eval evidence from bundle and gate
    baseline_eval = bundle.get("baseline_eval") or gate.get("baseline_eval")
    candidate_eval = bundle.get("candidate_eval") or gate.get("candidate_eval")

    # Preserve ResearchBench/VetoBench evidence
    researchbench_metrics = bundle.get("researchbench_metrics")

    return {
        "outcome": gate_outcome,
        "pair_count": pair_count,
        "confidence_tier": paired_metrics.get("confidence_tier", tier),
        "checks": gate.get("checks", {}),
        "reasons": gate.get("reasons", []),
        "overall": overall,
        "evidence_gaps": bundle.get("evidence_gaps", []),
        "baseline_eval": baseline_eval,
        "candidate_eval": candidate_eval,
        "researchbench_metrics": researchbench_metrics,
        "subgroup_t24": subgroup_t24,
        "subgroup_t2": subgroup_t2,
        "subgroup_leagues": subgroup_leagues,
        "mutation_performed": False,
    }


def sync_report_to_tracker(
    report: dict[str, Any],
    experiment_id: str,
    tracker_dir: Path | None = None,
) -> dict[str, Any]:
    """Sync a #40 report into the tracker.

    Expected report schema (from ``evaluate_shadow_experiment.py``):

    .. code-block:: json

        {
          "evidence_bundle": {
            "baseline_strategy_version": "1.1.1",
            "candidate_strategy_version": "1.2.0",
            "pair_count": 35,
            "paired_metrics": { ... },
            "baseline_eval": { ... } | null,
            "candidate_eval": { ... } | null,
            "evidence_gaps": [...],
          },
          "promotion_gate": {
            "outcome": "HOLD" | "REJECT" | "READY_FOR_HUMAN_REVIEW",
            "checks": { ... },
            "reasons": [...],
            "paired_evaluation": { ... },
            "baseline_eval": { ... } | null,
            "candidate_eval": { ... } | null,
          }
        }

    Returns a summary dict with the fields written to the tracker.
    """
    record = load_experiment(experiment_id, tracker_dir)
    if record is None:
        raise ValueError(f"experiment not found: {experiment_id}")

    # Extract from report schema
    gate = report.get("promotion_gate", {})
    bundle = report.get("evidence_bundle", {})
    paired_metrics = bundle.get("paired_metrics", {})

    # ── Validate report identity (#40 report identity fields are mandatory) ──
    # Strict checks: missing identity fields raise ValueError (not tolerated).
    report_base = bundle.get("baseline_strategy_version") or gate.get(
        "paired_evaluation", {}
    ).get("baseline_version")
    report_shadow = bundle.get("candidate_strategy_version") or gate.get(
        "paired_evaluation", {}
    ).get("candidate_version")
    report_strategy = bundle.get("paired_metrics", {}).get("strategy_key") or gate.get(
        "paired_evaluation", {}
    ).get("strategy_key")

    # Mandatory: identity fields must be present (no fail-open on missing)
    if not report_base:
        raise ValueError(
            "report missing baseline_strategy_version: "
            "identity field is mandatory"
        )
    if not report_shadow:
        raise ValueError(
            "report missing candidate_strategy_version: "
            "identity field is mandatory"
        )
    if not report_strategy:
        raise ValueError(
            "report missing strategy_key: "
            "identity field is mandatory"
        )

    # Values must match tracker record
    if record.base_version != report_base:
        raise ValueError(
            f"baseline version mismatch: tracker={record.base_version} "
            f"report={report_base}"
        )
    if record.shadow_version != report_shadow:
        raise ValueError(
            f"shadow version mismatch: tracker={record.shadow_version} "
            f"report={report_shadow}"
        )
    if record.strategy_key != report_strategy:
        raise ValueError(
            f"strategy_key mismatch: tracker={record.strategy_key} "
            f"report={report_strategy}"
        )

    # ── Derive fields from report (not manual input) ───────────────────
    gate_outcome = gate.get("outcome", "HOLD")
    status = GATE_OUTCOME_TO_STATUS.get(gate_outcome, "hold")

    pair_count = int(
        gate.get("paired_evaluation", {}).get("pair_count", 0)
        or bundle.get("pair_count", 0)
    )
    tier = sample_tier(pair_count)

    # Build complete evaluation payload for tracker + notification
    # Preserve all evidence from the report for human-review payload
    eval_for_tracker = _build_tracker_evaluation(
        gate_outcome, pair_count, tier, paired_metrics, gate, bundle
    )
    evidence_hash = _compute_evidence_hash(eval_for_tracker)

    # ── Update tracker ─────────────────────────────────────────────────
    # Use _machine_derived=True: sync is the authoritative source for
    # paired_samples, last_evaluation, status, and last_evaluation_hash.
    # Do NOT touch last_notified_hash — that is only updated after a
    # notification is actually sent (via record_notification_sent).
    updated = update_experiment_status(
        experiment_id,
        paired_samples=pair_count,
        last_evaluation=eval_for_tracker,
        status=status,
        last_evaluation_hash=evidence_hash,
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    if updated is None:
        raise RuntimeError(f"failed to update experiment: {experiment_id}")

    # ── P1-2 (final review): a #40 paired-gate REJECT is terminal
    # statistical evidence — record it in the intervention lineage
    # (evidence from THIS report, never hand-injected; idempotent).
    lineage_warning = None
    if gate_outcome == "REJECT":
        lineage_warning = record_outcome_from_paired_rejection(
            experiment_id=experiment_id, report=report
        )

    result = {
        "experiment_id": experiment_id,
        "status": status,
        "paired_samples": pair_count,
        "sample_tier": tier,
        "gate_outcome": gate_outcome,
        "evidence_hash": evidence_hash,
        "version_check": "passed",
    }
    if lineage_warning:
        result["lineage_warning"] = lineage_warning
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sync a #40 paired-evaluation report into the experiment tracker."
    )
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--tracker-dir", type=Path, default=TRACKER_DIR)
    args = parser.parse_args()

    if not args.report.exists():
        print(f"error: report not found: {args.report}", file=sys.stderr)
        return 1

    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON: {exc}", file=sys.stderr)
        return 1

    try:
        result = sync_report_to_tracker(
            report, args.experiment_id, tracker_dir=args.tracker_dir
        )
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
