"""Tests for the sync_experiment_report adapter (P0-4)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.sync_experiment_report import sync_report_to_tracker, _compute_evidence_hash
from trader.experiment_tracker import (
    register_experiment,
    load_experiment,
)


@pytest.fixture
def tracker_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tracker"
    d.mkdir()
    return d


@pytest.fixture
def experiment_record(tracker_dir: Path) -> str:
    """Register a fixture experiment and return its ID."""
    from trader.proposal import StrategyProposal

    proposal = StrategyProposal(
        proposal_schema_version=1,
        proposal_id="evo-sync-test-001",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        hypothesis="Test hypothesis for sync",
        falsification="30 samples showing regression",
        changes={"minimum_top_probability": "0.38"},
        evidence={"resolved_sample_count": 35, "references": ()},
        created_at="2026-08-11T20:00:00Z",
        source="test",
    )
    record = register_experiment(
        proposal,
        shadow_version="1.2.0",
        tracker_dir=tracker_dir,
    )
    return record.experiment_id


@pytest.fixture
def real_report() -> dict:
    """A report in the real #40 output schema."""
    return {
        "evidence_bundle": {
            "baseline_strategy_version": "1.1.1",
            "candidate_strategy_version": "1.2.0",
            "pair_count": 35,
            "pair_keys": ["pair_0", "pair_1"],
            "paired_metrics": {
                "strategy_key": "football_1x2_bounded_loss",
                "baseline_version": "1.1.1",
                "candidate_version": "1.2.0",
                "pair_count": 35,
                "confidence_tier": "low_confidence",
                "overall": {
                    "baseline_hit_rate": 0.50,
                    "shadow_hit_rate": 0.60,
                    "delta_hit_rate": 0.10,
                },
            },
            "baseline_eval": {
                "passed": True,
                "pass_rate": 0.92,
                "strategy_key": "football_1x2_bounded_loss",
                "version": "1.1.1",
            },
            "candidate_eval": {
                "passed": True,
                "pass_rate": 0.94,
                "strategy_key": "football_1x2_bounded_loss",
                "version": "1.2.0",
            },
            "evidence_gaps": ["baseline_eval_bound", "candidate_eval_bound"],
        },
        "promotion_gate": {
            "outcome": "READY_FOR_HUMAN_REVIEW",
            "checks": {
                "paired_sample_size": True,
                "confidence_tier": True,
                "paired_hit_rate_non_regression": True,
            },
            "reasons": [],
            "paired_evaluation": {
                "strategy_key": "football_1x2_bounded_loss",
                "baseline_version": "1.1.1",
                "candidate_version": "1.2.0",
                "pair_count": 35,
                "confidence_tier": "low_confidence",
            },
            "baseline_eval": {"passed": True, "strategy_key": "football_1x2_bounded_loss", "version": "1.1.1"},
            "candidate_eval": {"passed": True, "strategy_key": "football_1x2_bounded_loss", "version": "1.2.0"},
        },
    }


class TestSyncExperimentReport:
    def test_sync_ready_status(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """READY outcome → status=ready_for_human_review."""
        result = sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        assert result["status"] == "ready_for_human_review"
        assert result["paired_samples"] == 35
        assert result["gate_outcome"] == "READY_FOR_HUMAN_REVIEW"

    def test_sync_hold_status(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """HOLD outcome → status=hold."""
        real_report["promotion_gate"]["outcome"] = "HOLD"
        real_report["promotion_gate"]["checks"]["paired_sample_size"] = False
        result = sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        assert result["status"] == "hold"

    def test_sync_reject_status(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """REJECT outcome → status=rejected."""
        real_report["promotion_gate"]["outcome"] = "REJECT"
        result = sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        assert result["status"] == "rejected"

    def test_version_mismatch_raises(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """Version mismatch between report and tracker raises ValueError."""
        real_report["evidence_bundle"]["baseline_strategy_version"] = "9.9.9"
        with pytest.raises(ValueError, match="baseline version mismatch"):
            sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)

    def test_shadow_version_mismatch_raises(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """Shadow version mismatch raises ValueError."""
        real_report["evidence_bundle"]["candidate_strategy_version"] = "9.9.9"
        with pytest.raises(ValueError, match="shadow version mismatch"):
            sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)

    def test_pair_count_derived_from_report(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """Pair count comes from report, not manual input."""
        result = sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        assert result["paired_samples"] == 35

        # Verify tracker was updated
        rec = load_experiment(experiment_record, tracker_dir)
        assert rec is not None
        assert rec.paired_samples == 35
        assert rec.sample_tier == "low_confidence"

    def test_evidence_hash_derived(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """Evidence hash is computed from report fields."""
        result = sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        assert "evidence_hash" in result
        assert len(result["evidence_hash"]) == 64  # SHA-256 hex

    def test_experiment_not_found_raises(self, tracker_dir: Path, real_report: dict) -> None:
        """Non-existent experiment ID raises ValueError."""
        with pytest.raises(ValueError, match="experiment not found"):
            sync_report_to_tracker(real_report, "exp-nonexistent", tracker_dir=tracker_dir)

    def test_tracker_updated_with_evaluation(self, tracker_dir: Path, experiment_record: str, real_report: dict) -> None:
        """Tracker record gets last_evaluation populated."""
        sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        rec = load_experiment(experiment_record, tracker_dir)
        assert rec is not None
        assert rec.last_evaluation is not None
        assert rec.last_evaluation["outcome"] == "READY_FOR_HUMAN_REVIEW"
        assert rec.last_evaluation_hash is not None
        assert rec.last_notified_hash is None  # not set until notification is sent

    def test_sync_does_not_suppress_changed_ready(
        self, tracker_dir: Path, experiment_record: str, real_report: dict
    ) -> None:
        """P0-3: Sync must not overwrite last_notified_hash.

        Bug scenario: previous sync set READY and notification was sent.
        New sync with changed evidence should NOT be suppressed because
        sync only updates last_evaluation_hash, not last_notified_hash.
        """
        from trader.experiment_tracker import update_experiment_status, compute_evidence_hash

        # First sync: READY
        sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        rec = load_experiment(experiment_record, tracker_dir)
        assert rec is not None
        first_hash = rec.last_evaluation_hash

        # Simulate notification was sent
        update_experiment_status(
            experiment_record,
            last_notification="2026-08-11T12:00:00Z",
            last_notified_hash=first_hash,
            tracker_dir=tracker_dir,
            _machine_derived=True,
        )

        # Second sync with CHANGED evidence (different pair_count)
        real_report["promotion_gate"]["checks"]["new_check"] = True
        real_report["evidence_bundle"]["pair_count"] = 50
        real_report["promotion_gate"]["paired_evaluation"]["pair_count"] = 50

        sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        rec = load_experiment(experiment_record, tracker_dir)
        assert rec is not None
        # last_evaluation_hash should be different now
        assert rec.last_evaluation_hash != first_hash
        # last_notified_hash should still be the old hash
        assert rec.last_notified_hash == first_hash

    def test_strategy_key_mismatch_raises(
        self, tracker_dir: Path, experiment_record: str, real_report: dict
    ) -> None:
        """P0-4: strategy_key mismatch between report and tracker raises ValueError."""
        real_report["evidence_bundle"]["paired_metrics"]["strategy_key"] = "wrong_strategy"
        real_report["promotion_gate"]["paired_evaluation"]["strategy_key"] = "wrong_strategy"
        with pytest.raises(ValueError, match="strategy_key mismatch"):
            sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)

    def test_sync_preserves_eval_evidence_in_tracker(
        self, tracker_dir: Path, experiment_record: str, real_report: dict
    ) -> None:
        """P0-5: Sync must preserve baseline_eval and candidate_eval in last_evaluation."""
        sync_report_to_tracker(real_report, experiment_record, tracker_dir=tracker_dir)
        rec = load_experiment(experiment_record, tracker_dir)
        assert rec is not None
        assert rec.last_evaluation is not None
        # baseline_eval and candidate_eval should be preserved
        assert rec.last_evaluation.get("baseline_eval") is not None
        assert rec.last_evaluation.get("candidate_eval") is not None
        # evidence_gaps should be preserved
        assert isinstance(rec.last_evaluation.get("evidence_gaps"), list)
        assert len(rec.last_evaluation["evidence_gaps"]) > 0
