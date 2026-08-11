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
    ExperimentRecord,
    TRACKER_DIR,
    load_experiment,
    save_experiment,
    update_experiment_status,
)
from trader.experiment_tracker import sample_tier  # noqa: E402


# ── Report schema → tracker status mapping ──────────────────────────────

GATE_OUTCOME_TO_STATUS: dict[str, str] = {
    "READY_FOR_HUMAN_REVIEW": "ready_for_human_review",
    "HOLD": "hold",
    "REJECT": "rejected",
}


def _compute_evidence_hash(evaluation: dict[str, Any]) -> str:
    """Compute a stable hash over material evidence fields."""
    material_fields = {
        "pair_count": evaluation.get("pair_count"),
        "confidence_tier": evaluation.get("confidence_tier"),
        "outcome": evaluation.get("outcome"),
        "checks": evaluation.get("checks"),
    }
    canonical = json.dumps(material_fields, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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

    # ── Validate version consistency ───────────────────────────────────
    report_base = bundle.get("baseline_strategy_version") or gate.get(
        "paired_evaluation", {}
    ).get("baseline_version")
    report_shadow = bundle.get("candidate_strategy_version") or gate.get(
        "paired_evaluation", {}
    ).get("candidate_version")

    if report_base and record.base_version != report_base:
        raise ValueError(
            f"baseline version mismatch: tracker={record.base_version} "
            f"report={report_base}"
        )
    if report_shadow and record.shadow_version != report_shadow:
        raise ValueError(
            f"shadow version mismatch: tracker={record.shadow_version} "
            f"report={report_shadow}"
        )

    # ── Derive fields from report (not manual input) ───────────────────
    gate_outcome = gate.get("outcome", "HOLD")
    status = GATE_OUTCOME_TO_STATUS.get(gate_outcome, "hold")

    pair_count = int(
        gate.get("paired_evaluation", {}).get("pair_count", 0)
        or bundle.get("pair_count", 0)
    )
    tier = sample_tier(pair_count)

    # Compute evidence hash from gate outcome + checks
    eval_for_tracker = {
        "outcome": gate_outcome,
        "pair_count": pair_count,
        "confidence_tier": paired_metrics.get("confidence_tier", tier),
        "checks": gate.get("checks", {}),
        "overall": paired_metrics.get("overall", {}),
        "evidence_gaps": bundle.get("evidence_gaps", []),
    }
    evidence_hash = _compute_evidence_hash(eval_for_tracker)

    # ── Update tracker ─────────────────────────────────────────────────
    updated = update_experiment_status(
        experiment_id,
        paired_samples=pair_count,
        last_evaluation=eval_for_tracker,
        status=status,
        last_evidence_hash=evidence_hash,
        tracker_dir=tracker_dir,
    )
    if updated is None:
        raise RuntimeError(f"failed to update experiment: {experiment_id}")

    return {
        "experiment_id": experiment_id,
        "status": status,
        "paired_samples": pair_count,
        "sample_tier": tier,
        "gate_outcome": gate_outcome,
        "evidence_hash": evidence_hash,
        "version_check": "passed",
    }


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
