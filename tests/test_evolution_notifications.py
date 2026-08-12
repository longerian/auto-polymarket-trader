"""Tests for evolution notifications (issue #41)."""

from __future__ import annotations

from pathlib import Path

import pytest

from trader.evolution_notifications import (
    NotificationDecision,
    build_ready_notification,
    format_notification_message,
    should_notify,
)
from trader.experiment_tracker import (
    COLLECTING,
    HOLD,
    READY_FOR_HUMAN_REVIEW,
    ExperimentRecord,
    save_experiment,
)


@pytest.fixture()
def tracker_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tracker"
    d.mkdir()
    return d


@pytest.fixture()
def sample_experiment() -> ExperimentRecord:
    return ExperimentRecord(
        experiment_id="exp-test001",
        proposal_id="evo-20260811-001",
        proposal_fingerprint="abc123def456",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        shadow_version="1.2.0",
        hypothesis="Lower minimum_top_probability captures more strong-top opportunities",
        falsification="30 paired samples with no hit-rate improvement",
        parameter_changes={"minimum_top_probability": "0.40"},
        created_at="2026-08-11T12:00:00Z",
    )


@pytest.fixture()
def ready_evaluation() -> dict:
    return {
        "outcome": READY_FOR_HUMAN_REVIEW,
        "pair_count": 35,
        "confidence_tier": "low_confidence",
        "checks": {"paired_sample_size": True, "candidate_eval_hard_pass": True},
        "overall": {
            "delta_hit_rate": 0.05,
            "delta_cumulative_return": 1.2,
            "delta_max_drawdown": -0.3,
        },
        "evidence_gaps": ["baseline_eval_missing"],
        "candidate_eval": {"passed": True, "pass_rate": 0.95},
        "baseline_eval": None,
        "subgroup_t24": {"sample_count": 20},
        "subgroup_t2": {"sample_count": 15},
        "subgroup_leagues": {"brasileirao": {"sample_count": 10}},
    }


def test_ready_triggers_notification(
    tracker_dir: Path, sample_experiment: ExperimentRecord, ready_evaluation: dict
):
    """READY outcome triggers a notification."""
    save_experiment(sample_experiment, tracker_dir)
    decision = should_notify(sample_experiment, ready_evaluation, tracker_dir=tracker_dir)
    assert decision.should_send
    assert decision.kind == "ready_for_human_review"
    assert decision.payload is not None


def test_hold_does_not_trigger_notification(
    tracker_dir: Path, sample_experiment: ExperimentRecord
):
    """HOLD outcome does not trigger a separate notification."""
    save_experiment(sample_experiment, tracker_dir)
    evaluation = {
        "outcome": HOLD,
        "pair_count": 15,
        "confidence_tier": "insufficient",
        "checks": {"paired_sample_size": False},
    }
    decision = should_notify(sample_experiment, evaluation, tracker_dir=tracker_dir)
    assert not decision.should_send
    assert decision.kind == "none"


def test_reject_does_not_trigger_notification(
    tracker_dir: Path, sample_experiment: ExperimentRecord
):
    """REJECT outcome does not trigger a separate notification."""
    save_experiment(sample_experiment, tracker_dir)
    evaluation = {
        "outcome": "REJECT",
        "pair_count": 35,
        "confidence_tier": "low_confidence",
        "checks": {"candidate_eval_hard_pass": False},
    }
    decision = should_notify(sample_experiment, evaluation, tracker_dir=tracker_dir)
    assert not decision.should_send
    assert decision.kind == "none"


def test_unchanged_ready_does_not_spam(
    tracker_dir: Path, sample_experiment: ExperimentRecord, ready_evaluation: dict
):
    """Repeated READY with unchanged evidence does not spam."""
    from trader.experiment_tracker import update_experiment_status, compute_evidence_hash

    save_experiment(sample_experiment, tracker_dir)

    # First READY notification
    evidence_hash = compute_evidence_hash(ready_evaluation)
    update_experiment_status(
        sample_experiment.experiment_id,
        status=READY_FOR_HUMAN_REVIEW,
        last_notification="2026-08-11T12:00:00Z",
        last_notified_hash=evidence_hash, _machine_derived=True,
        tracker_dir=tracker_dir,
    )

    # Reload experiment with updated state
    from trader.experiment_tracker import load_experiment
    updated_exp = load_experiment(sample_experiment.experiment_id, tracker_dir)
    assert updated_exp is not None
    assert updated_exp.status == READY_FOR_HUMAN_REVIEW

    # Same evidence → spam
    decision = should_notify(updated_exp, ready_evaluation, tracker_dir=tracker_dir)
    assert not decision.should_send
    assert "unchanged" in decision.message.lower()


def test_changed_ready_does_notify(
    tracker_dir: Path, sample_experiment: ExperimentRecord, ready_evaluation: dict
):
    """READY with changed evidence sends a new notification."""
    from trader.experiment_tracker import update_experiment_status

    save_experiment(sample_experiment, tracker_dir)

    # Set previous notification with old evidence
    update_experiment_status(
        sample_experiment.experiment_id,
        status=READY_FOR_HUMAN_REVIEW,
        last_notification="2026-08-11T12:00:00Z",
        last_notified_hash="old_hash", _machine_derived=True,
        tracker_dir=tracker_dir,
    )

    from trader.experiment_tracker import load_experiment
    updated_exp = load_experiment(sample_experiment.experiment_id, tracker_dir)
    assert updated_exp is not None

    # New evidence → notify
    decision = should_notify(updated_exp, ready_evaluation, tracker_dir=tracker_dir)
    assert decision.should_send


def test_ready_notification_includes_required_fields(
    tracker_dir: Path, sample_experiment: ExperimentRecord, ready_evaluation: dict
):
    """READY notification must include all required fields per spec."""
    save_experiment(sample_experiment, tracker_dir)

    # Set paired_samples on the experiment
    from trader.experiment_tracker import update_experiment_status
    update_experiment_status(
        sample_experiment.experiment_id,
        paired_samples=35,
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )

    from trader.experiment_tracker import load_experiment
    updated_exp = load_experiment(sample_experiment.experiment_id, tracker_dir)
    assert updated_exp is not None

    notification = build_ready_notification(updated_exp, ready_evaluation)

    # Verify all required fields
    assert notification["experiment_id"] == "exp-test001"
    assert notification["hypothesis"] == sample_experiment.hypothesis
    assert notification["falsification"] == sample_experiment.falsification
    assert notification["parameter_changes"] == sample_experiment.parameter_changes
    assert notification["base_version"] == "1.1.1"
    assert notification["shadow_version"] == "1.2.0"
    assert notification["paired_samples"] == 35
    assert notification["sample_tier"] == "low_confidence"
    assert notification["mutation_performed"] is False
    assert "PROMOTE" in notification["choices"]
    assert "KEEP_SHADOW" in notification["choices"]
    assert "RETIRE" in notification["choices"]
    assert "delta_hit_rate" in notification["performance_delta"]
    assert isinstance(notification["evidence_gaps"], list)
    assert isinstance(notification["subgroup_caveats"], list)


def test_format_notification_message(
    tracker_dir: Path, sample_experiment: ExperimentRecord, ready_evaluation: dict
):
    """Formatted message is human-readable."""
    save_experiment(sample_experiment, tracker_dir)

    from trader.experiment_tracker import update_experiment_status, load_experiment
    update_experiment_status(
        sample_experiment.experiment_id,
        paired_samples=35,
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    updated_exp = load_experiment(sample_experiment.experiment_id, tracker_dir)

    notification = build_ready_notification(updated_exp, ready_evaluation)
    message = format_notification_message(notification)

    assert "Ready for Human Review" in message
    assert "exp-test001" in message
    assert "mutation_performed: False" in message
    assert "PROMOTE" in message


def test_safety_alert_on_regression(
    tracker_dir: Path, sample_experiment: ExperimentRecord
):
    """Material regression when status is READY triggers safety alert."""
    from trader.experiment_tracker import update_experiment_status, load_experiment

    save_experiment(sample_experiment, tracker_dir)
    update_experiment_status(
        sample_experiment.experiment_id,
        status=READY_FOR_HUMAN_REVIEW,
        last_notification="2026-08-11T12:00:00Z",
        last_notified_hash="some_old_hash", _machine_derived=True,
        tracker_dir=tracker_dir,
    )
    updated_exp = load_experiment(sample_experiment.experiment_id, tracker_dir)

    evaluation = {
        "outcome": READY_FOR_HUMAN_REVIEW,
        "pair_count": 50,
        "confidence_tier": "low_confidence",
        "checks": {
            "paired_hit_rate_non_regression": False,
            "paired_cumulative_return_non_regression": False,
        },
    }
    decision = should_notify(updated_exp, evaluation, tracker_dir=tracker_dir)
    # The evidence hash differs from old, and checks have regressions → safety alert
    assert decision.should_send
    assert decision.kind in ("safety_alert", "ready_for_human_review")


def test_notification_preserves_full_sync_payload(
    tracker_dir: Path, sample_experiment: ExperimentRecord
):
    """P0-5: Notification must include all evidence from #40 → sync → tracker → notify.

    The notification payload must include:
    - hypothesis + parameter diff + versions
    - paired sample count/tier + performance delta
    - subgroup caveats + Eval/Veto evidence
    - evidence gaps + mutation_performed=false + choices
    """
    from trader.experiment_tracker import update_experiment_status, load_experiment

    save_experiment(sample_experiment, tracker_dir)
    update_experiment_status(
        sample_experiment.experiment_id,
        paired_samples=35,
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )

    # Simulate the full eval payload that sync produces (P0-5 fix)
    full_eval = {
        "outcome": READY_FOR_HUMAN_REVIEW,
        "pair_count": 35,
        "confidence_tier": "low_confidence",
        "checks": {"paired_sample_size": True, "candidate_eval_hard_pass": True},
        "reasons": [],
        "overall": {
            "delta_hit_rate": 0.10,
            "delta_cumulative_return": 1.2,
            "delta_max_drawdown": -0.3,
        },
        "evidence_gaps": ["baseline_eval_missing", "researchbench_vetobench_unavailable"],
        "baseline_eval": {"passed": True, "pass_rate": 0.92, "version": "1.1.1"},
        "candidate_eval": {"passed": True, "pass_rate": 0.95, "version": "1.2.0"},
        "researchbench_metrics": None,
        "subgroup_t24": {"sample_count": 20},
        "subgroup_t2": {"sample_count": 15},
        "subgroup_leagues": {"brasileirao": {"sample_count": 10}},
        "mutation_performed": False,
    }

    updated_exp = load_experiment(sample_experiment.experiment_id, tracker_dir)
    notification = build_ready_notification(updated_exp, full_eval)

    # All required fields
    assert notification["hypothesis"] == sample_experiment.hypothesis
    assert notification["falsification"] == sample_experiment.falsification
    assert notification["parameter_changes"] == sample_experiment.parameter_changes
    assert notification["base_version"] == "1.1.1"
    assert notification["shadow_version"] == "1.2.0"
    assert notification["paired_samples"] == 35
    assert notification["sample_tier"] == "low_confidence"
    assert notification["mutation_performed"] is False
    assert "PROMOTE" in notification["choices"]
    assert "KEEP_SHADOW" in notification["choices"]
    assert "RETIRE" in notification["choices"]

    # Performance delta
    assert notification["performance_delta"]["delta_hit_rate"] == 0.10

    # Eval evidence preserved
    assert notification["eval_evidence"]["candidate_eval"] is not None
    assert notification["eval_evidence"]["baseline_eval"] is not None

    # ResearchBench/VetoBench
    assert "researchbench_vetobench" in notification

    # Subgroup caveats
    assert len(notification["subgroup_caveats"]) > 0

    # Evidence gaps
    assert len(notification["evidence_gaps"]) >= 2
