#!/usr/bin/env python3
"""End-to-end dry run for issue #41 — synthetic proposal through real orchestration path.

This script demonstrates the full flow:
1. Collect evidence
2. Validate a synthetic proposal budget
3. Dry-run materializer (#39)
4. Register experiment in tracker
5. Simulate evaluation
6. Check notification logic
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.proposal import StrategyProposal
from trader.proposal_budget import validate_proposal_budget
from trader.shadow_materializer import materialize_shadow
from trader.experiment_tracker import (
    register_experiment,
    update_experiment_status,
    load_experiment,
)
from trader.evolution_notifications import should_notify, build_ready_notification


def main() -> int:
    print("=" * 60)
    print("Issue #41 End-to-End Dry Run")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        receipts_dir = tmp / "receipts"
        tracker_dir = tmp / "tracker"
        tracker_dir.mkdir()

        # 1. Create synthetic proposal
        print("\n1. Creating synthetic proposal...")
        proposal = StrategyProposal(
            proposal_schema_version=1,
            proposal_id="evo-dryrun-001",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.1.1",
            hypothesis=(
                "Lowering minimum_top_probability from 0.42 to 0.38 "
                "captures borderline strong-top markets that historically "
                "show >55% hit rate, increasing coverage without sacrificing accuracy"
            ),
            falsification=(
                "30 paired samples showing hit_rate regression "
                "exceeding 5 percentage points"
            ),
            changes={"minimum_top_probability": "0.38"},
            evidence={
                "resolved_sample_count": 42,
                "references": ["data/evals/eval-v2.json"],
            },
            created_at="2026-08-11T20:00:00Z",
            source="openclaw-evolution-dry-run",
        )
        print(f"   ✓ Proposal: {proposal.proposal_id}")
        print(f"   Hypothesis: {proposal.hypothesis[:60]}...")

        # 2. Validate budget
        print("\n2. Validating mutation budget...")
        budget = validate_proposal_budget(
            proposal,
            live_parameters={
                "max_loss_fraction": "0.20",
                "minimum_top_probability": "0.42",
                "minimum_top_gap": "0.10",
                "strong_top_probability": "0.55",
                "strong_top_gap": "0.15",
                "standard_risk_multiplier": "0.50",
                "strong_risk_multiplier": "1.00",
                "minimum_evidence_sources": "2",
            },
            resolved_sample_count=42,
        )
        print(f"   Valid: {budget.valid}")
        print(f"   Violations: {budget.violations or 'none'}")
        assert budget.valid, "Budget validation failed!"

        # 3. Dry-run materializer
        print("\n3. Dry-running materializer (#39)...")
        config_path = ROOT / "config.toml"
        result = materialize_shadow(
            proposal,
            config_path=config_path,
            dry_run=True,
            receipts_dir=receipts_dir,
        )
        print(f"   Status: {result.status.value}")
        print(f"   Shadow version: {result.shadow_version}")
        print(f"   Message: {result.message}")
        assert result.status.value == "created", f"Materializer failed: {result.message}"

        # 4. Register experiment (using shadow_version from dry-run)
        print("\n4. Registering experiment in tracker...")
        record = register_experiment(
            proposal,
            shadow_version=result.shadow_version or "1.2.0",
            tracker_dir=tracker_dir,
        )
        print(f"   ✓ Experiment ID: {record.experiment_id}")
        print(f"   Status: {record.status}")

        # 5. Simulate evaluation update
        print("\n5. Simulating evaluation update (35 paired samples, READY)...")
        mock_evaluation = {
            "outcome": "READY_FOR_HUMAN_REVIEW",
            "pair_count": 35,
            "confidence_tier": "low_confidence",
            "checks": {
                "paired_sample_size": True,
                "candidate_eval_hard_pass": True,
                "paired_hit_rate_non_regression": True,
            },
            "overall": {
                "delta_hit_rate": 0.04,
                "delta_cumulative_return": 0.8,
                "delta_max_drawdown": -0.1,
            },
            "evidence_gaps": ["baseline_eval_missing"],
        }
        update_experiment_status(
            record.experiment_id,
            paired_samples=35,
            status="ready_for_human_review",
            last_evaluation=mock_evaluation,
            tracker_dir=tracker_dir,
        )
        updated = load_experiment(record.experiment_id, tracker_dir)
        assert updated is not None
        print(f"   Status: {updated.status}")
        print(f"   Samples: {updated.paired_samples} ({updated.sample_tier})")

        # 6. Check notification
        print("\n6. Checking notification logic...")
        decision = should_notify(updated, mock_evaluation, tracker_dir=tracker_dir)
        print(f"   Should send: {decision.should_send}")
        print(f"   Kind: {decision.kind}")
        if decision.payload:
            notif = decision.payload
            print(f"   mutation_performed: {notif['mutation_performed']}")
            print(f"   Choices: {notif['choices']}")

        # 7. Check spam control
        print("\n7. Checking spam control (same evidence)...")
        from trader.experiment_tracker import compute_evidence_hash
        ev_hash = compute_evidence_hash(mock_evaluation)
        update_experiment_status(
            record.experiment_id,
            last_notification="2026-08-11T20:30:00Z",
            last_evidence_hash=ev_hash,
            tracker_dir=tracker_dir,
        )
        updated2 = load_experiment(record.experiment_id, tracker_dir)
        assert updated2 is not None
        decision2 = should_notify(updated2, mock_evaluation, tracker_dir=tracker_dir)
        print(f"   Should send: {decision2.should_send}")
        print(f"   Message: {decision2.message}")
        assert not decision2.should_send, "Spam control failed!"

    print("\n" + "=" * 60)
    print("✓ All dry-run checks passed!")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
