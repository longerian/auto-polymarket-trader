"""Tests for experiment tracker (issue #41)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.experiment_tracker import (
    COLLECTING,
    READY_FOR_HUMAN_REVIEW,
    HOLD,
    RETIRED,
    PROMOTED,
    ExperimentRecord,
    check_ready_notification_spam,
    compute_evidence_hash,
    find_active_by_strategy_key,
    find_by_fingerprint,
    find_by_strategy_key,
    list_experiments,
    load_experiment,
    register_experiment,
    retire_experiment,
    sample_tier,
    save_experiment,
    update_experiment_status,
)
from trader.proposal import StrategyProposal


@pytest.fixture()
def tracker_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tracker"
    d.mkdir()
    return d


@pytest.fixture()
def sample_proposal() -> StrategyProposal:
    return StrategyProposal(
        proposal_schema_version=1,
        proposal_id="evo-test-001",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        hypothesis="Lower minimum_top_probability captures more opportunities",
        falsification="30 paired samples with no hit-rate improvement",
        changes={"minimum_top_probability": "0.40"},
        evidence={"resolved_sample_count": 50, "references": ()},
        created_at="2026-08-11T12:00:00Z",
        source="test",
    )


def test_register_experiment(tracker_dir: Path, sample_proposal: StrategyProposal):
    """Registering a new experiment persists it."""
    record = register_experiment(
        sample_proposal, shadow_version="1.2.0", tracker_dir=tracker_dir
    )
    assert record.experiment_id.startswith("exp-")
    assert record.strategy_key == "football_1x2_bounded_loss"
    assert record.base_version == "1.1.1"
    assert record.shadow_version == "1.2.0"
    assert record.status == COLLECTING
    assert record.paired_samples == 0
    assert record.sample_tier == "insufficient"

    # Persisted on disk
    loaded = load_experiment(record.experiment_id, tracker_dir)
    assert loaded is not None
    assert loaded.experiment_id == record.experiment_id


def test_register_duplicate_fingerprint(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """Registering the same fingerprint twice raises ValueError."""
    register_experiment(sample_proposal, "1.2.0", tracker_dir=tracker_dir)
    with pytest.raises(ValueError, match="already exists"):
        register_experiment(sample_proposal, "1.2.1", tracker_dir=tracker_dir)


def test_update_experiment_status(tracker_dir: Path, sample_proposal: StrategyProposal):
    """Updating status and samples works correctly."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    updated = update_experiment_status(
        record.experiment_id,
        paired_samples=45,
        status=HOLD,
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    assert updated is not None
    assert updated.paired_samples == 45
    assert updated.sample_tier == "low_confidence"
    assert updated.status == HOLD


def test_retire_experiment(tracker_dir: Path, sample_proposal: StrategyProposal):
    """Retiring marks experiment as retired."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    retired = retire_experiment(record.experiment_id, tracker_dir)
    assert retired is not None
    assert retired.status == RETIRED


def test_promote_experiment(tracker_dir: Path, sample_proposal: StrategyProposal):
    """Promoting marks experiment as promoted."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    promoted = update_experiment_status(
        record.experiment_id, status=PROMOTED, tracker_dir=tracker_dir
    )
    assert promoted is not None
    assert promoted.status == PROMOTED


def test_find_by_fingerprint(tracker_dir: Path, sample_proposal: StrategyProposal):
    """Finding by fingerprint returns the correct record."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    found = find_by_fingerprint(record.proposal_fingerprint, tracker_dir)
    assert found is not None
    assert found.experiment_id == record.experiment_id


def test_find_by_strategy_key(tracker_dir: Path, sample_proposal: StrategyProposal):
    """Finding by strategy key returns matching records."""
    register_experiment(sample_proposal, "1.2.0", tracker_dir=tracker_dir)
    results = find_by_strategy_key("football_1x2_bounded_loss", tracker_dir)
    assert len(results) == 1
    assert results[0].strategy_key == "football_1x2_bounded_loss"


def test_find_active_by_strategy_key(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """Active records are found, terminal ones are not."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    active = find_active_by_strategy_key(
        "football_1x2_bounded_loss", tracker_dir
    )
    assert active is not None
    assert active.experiment_id == record.experiment_id

    # Retire it — should no longer be found as active
    retire_experiment(record.experiment_id, tracker_dir)
    active = find_active_by_strategy_key(
        "football_1x2_bounded_loss", tracker_dir
    )
    assert active is None


def test_list_experiments_filtered(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """Listing by status filters correctly."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    update_experiment_status(
        record.experiment_id, status=READY_FOR_HUMAN_REVIEW, tracker_dir=tracker_dir,
        _machine_derived=True,
    )

    ready = list_experiments(tracker_dir, status=READY_FOR_HUMAN_REVIEW)
    assert len(ready) == 1

    collecting = list_experiments(tracker_dir, status=COLLECTING)
    assert len(collecting) == 0


def test_sample_tier():
    """Sample tier classification is correct."""
    assert sample_tier(0) == "insufficient"
    assert sample_tier(29) == "insufficient"
    assert sample_tier(30) == "low_confidence"
    assert sample_tier(99) == "low_confidence"
    assert sample_tier(100) == "stronger_evidence"
    assert sample_tier(500) == "stronger_evidence"


def test_check_ready_notification_spam_no_previous(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """No previous notification means not spam."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    is_spam = check_ready_notification_spam(
        record.experiment_id, "hash123", tracker_dir
    )
    assert is_spam is False


def test_check_ready_notification_spam_same_hash(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """Same evidence hash as previous notification is spam."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    update_experiment_status(
        record.experiment_id,
        status=READY_FOR_HUMAN_REVIEW,
        last_notification="2026-08-11T12:00:00Z",
        last_notified_hash="hash123",
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    is_spam = check_ready_notification_spam(
        record.experiment_id, "hash123", tracker_dir
    )
    assert is_spam is True


def test_check_ready_notification_spam_different_hash(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """Different evidence hash is not spam."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    update_experiment_status(
        record.experiment_id,
        status=READY_FOR_HUMAN_REVIEW,
        last_notification="2026-08-11T12:00:00Z",
        last_notified_hash="hash123",
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    is_spam = check_ready_notification_spam(
        record.experiment_id, "hash456", tracker_dir
    )
    assert is_spam is False


def test_compute_evidence_hash_stable():
    """Evidence hash is deterministic for the same input."""
    eval1 = {"pair_count": 30, "confidence_tier": "low_confidence", "outcome": "READY_FOR_HUMAN_REVIEW", "checks": {}}
    eval2 = {"pair_count": 30, "confidence_tier": "low_confidence", "outcome": "READY_FOR_HUMAN_REVIEW", "checks": {}}
    assert compute_evidence_hash(eval1) == compute_evidence_hash(eval2)


def test_compute_evidence_hash_changes():
    """Evidence hash changes when material fields change."""
    eval1 = {"pair_count": 30, "confidence_tier": "low_confidence", "outcome": "HOLD", "checks": {}}
    eval2 = {"pair_count": 35, "confidence_tier": "low_confidence", "outcome": "READY_FOR_HUMAN_REVIEW", "checks": {}}
    assert compute_evidence_hash(eval1) != compute_evidence_hash(eval2)


def test_load_nonexistent_returns_none(tracker_dir: Path):
    """Loading a non-existent experiment returns None."""
    assert load_experiment("nonexistent", tracker_dir) is None


def test_check_notification_not_spam_after_sync_changed_hash(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """P0-3: Sync updates last_evaluation_hash but notification spam check uses last_notified_hash.

    Bug scenario: sync runs and updates last_evaluation_hash. Then notification
    checks if evidence changed. It should compare against last_notified_hash
    (what was last notified), NOT last_evaluation_hash (what sync just wrote).
    """
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    # Simulate: notification was sent with hash_A
    update_experiment_status(
        record.experiment_id,
        status=READY_FOR_HUMAN_REVIEW,
        last_notification="2026-08-11T12:00:00Z",
        last_notified_hash="hash_A",
        last_evaluation_hash="hash_B",  # sync updated this to new evidence
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    # Check spam with hash_B (the new evidence from sync)
    # hash_B != hash_A (last notified) → NOT spam
    is_spam = check_ready_notification_spam(
        record.experiment_id, "hash_B", tracker_dir
    )
    assert is_spam is False

    # Now check spam with hash_A (the old evidence)
    # hash_A == hash_A (last notified) → IS spam
    is_spam = check_ready_notification_spam(
        record.experiment_id, "hash_A", tracker_dir
    )
    assert is_spam is True


def test_last_notified_hash_independent_of_evaluation_hash(
    tracker_dir: Path, sample_proposal: StrategyProposal
):
    """P0-3: last_notified_hash is only updated after notification, not by sync."""
    record = register_experiment(
        sample_proposal, "1.2.0", tracker_dir=tracker_dir
    )
    # Sync sets last_evaluation_hash but NOT last_notified_hash
    update_experiment_status(
        record.experiment_id,
        last_evaluation_hash="sync_hash",
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )
    loaded = load_experiment(record.experiment_id, tracker_dir)
    assert loaded is not None
    assert loaded.last_evaluation_hash == "sync_hash"
    assert loaded.last_notified_hash is None  # sync must not touch this


def test_save_and_load_roundtrip(tracker_dir: Path):
    """Save and load produces the same record."""
    record = ExperimentRecord(
        experiment_id="exp-test",
        proposal_id="prop-test",
        proposal_fingerprint="abc123",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        shadow_version="1.2.0",
        hypothesis="test hypothesis",
        falsification="test falsification",
        parameter_changes={"param": "value"},
        created_at="2026-08-11T12:00:00Z",
    )
    save_experiment(record, tracker_dir)

    loaded = load_experiment("exp-test", tracker_dir)
    assert loaded is not None
    assert loaded.experiment_id == "exp-test"
    assert loaded.hypothesis == "test hypothesis"
    assert loaded.parameter_changes == {"param": "value"}
