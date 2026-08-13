"""Tests for R4 P0/P1 fixes — artifact watermark, notification lifecycle,
budget enforcement, strict sync identity, and eval lineage verification."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trader.evidence_watermark import (
    artifact_fingerprint,
    check_artifact_watermark,
    record_artifact_seen,
    check_new_evidence_trigger,
    record_proposal,
)
from trader.evolution_notifications import (
    record_notification_sent,
    should_notify,
    NotificationDecision,
)
from trader.experiment_tracker import (
    ExperimentRecord,
    READY_FOR_HUMAN_REVIEW,
    HOLD,
    REJECTED,
    save_experiment,
    load_experiment,
    update_experiment_status,
    compute_evidence_hash,
)
from trader.proposal_budget import (
    BudgetViolation,
    validate_proposal_budget,
)
from trader.proposal import StrategyProposal


# ── Fixtures ────────────────────────────────────────────────────────────


@pytest.fixture
def tmp_watermark_path(tmp_path: Path) -> Path:
    return tmp_path / "evidence-watermark.json"


@pytest.fixture
def tracker_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tracker"
    d.mkdir()
    return d


@pytest.fixture
def sample_experiment() -> ExperimentRecord:
    return ExperimentRecord(
        experiment_id="exp-r4test001",
        proposal_id="evo-r4-001",
        proposal_fingerprint="r4fingerprint123",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        shadow_version="1.2.0",
        hypothesis="Test R4 hypothesis",
        falsification="Test R4 falsification",
        parameter_changes={"minimum_top_probability": "0.40"},
        created_at="2026-08-12T00:00:00Z",
    )


@pytest.fixture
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
    }


def _make_proposal(
    *,
    hypothesis: str = "improving trend in strong-top markets",
    resolved_sample_count: int = 50,
    changes: dict[str, str] | None = None,
) -> StrategyProposal:
    return StrategyProposal(
        proposal_schema_version=1,
        proposal_id="evo-r4-001",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.1.1",
        hypothesis=hypothesis,
        falsification="30 paired samples with no improvement",
        changes=changes or {"minimum_top_probability": "0.40"},
        evidence={"resolved_sample_count": resolved_sample_count, "references": ()},
        created_at="2026-08-12T00:00:00Z",
        source="test",
    )


# ── P0-2: Artifact watermark tests ─────────────────────────────────────


class TestArtifactWatermark:
    def test_artifact_fingerprint_stable(self) -> None:
        """Same artifact content produces same fingerprint."""
        fp1 = artifact_fingerprint("eval_failure", {"name": "test", "pass_rate": 0.5})
        fp2 = artifact_fingerprint("eval_failure", {"name": "test", "pass_rate": 0.5})
        assert fp1 == fp2

    def test_artifact_fingerprint_different_content(self) -> None:
        """Different content produces different fingerprint."""
        fp1 = artifact_fingerprint("eval_failure", {"name": "test1"})
        fp2 = artifact_fingerprint("eval_failure", {"name": "test2"})
        assert fp1 != fp2

    def test_artifact_fingerprint_different_type(self) -> None:
        """Different artifact type produces different fingerprint."""
        fp1 = artifact_fingerprint("eval_failure", {"name": "test"})
        fp2 = artifact_fingerprint("repeating_pattern", {"name": "test"})
        assert fp1 != fp2

    def test_check_artifact_watermark_new(self, tmp_watermark_path: Path) -> None:
        """Unseen artifact returns True (is new)."""
        fp = artifact_fingerprint("eval_failure", {"name": "test"})
        assert check_artifact_watermark("eval_failure", fp, path=tmp_watermark_path)

    def test_check_artifact_watermark_seen(self, tmp_watermark_path: Path) -> None:
        """Already-seen artifact returns False (spam)."""
        fp = artifact_fingerprint("eval_failure", {"name": "test"})
        record_artifact_seen("eval_failure", fp, path=tmp_watermark_path)
        assert not check_artifact_watermark("eval_failure", fp, path=tmp_watermark_path)

    def test_record_artifact_seen_persists(self, tmp_watermark_path: Path) -> None:
        """Recording artifact persists across restarts."""
        fp = artifact_fingerprint("repeating_pattern", {"pattern": "X"})
        record_artifact_seen("repeating_pattern", fp, path=tmp_watermark_path)
        # Simulate restart: should still be suppressed
        assert not check_artifact_watermark(
            "repeating_pattern", fp, path=tmp_watermark_path
        )

    def test_different_artifacts_independent(self, tmp_watermark_path: Path) -> None:
        """Different artifacts don't interfere."""
        fp1 = artifact_fingerprint("eval_failure", {"name": "A"})
        fp2 = artifact_fingerprint("eval_failure", {"name": "B"})
        record_artifact_seen("eval_failure", fp1, path=tmp_watermark_path)
        # fp2 should still be new
        assert check_artifact_watermark("eval_failure", fp2, path=tmp_watermark_path)


# ── P0-4: Notification lifecycle tests ─────────────────────────────────


class TestNotificationLifecycle:
    def test_record_notification_sent_updates_hash(
        self, tracker_dir: Path, sample_experiment: ExperimentRecord,
        ready_evaluation: dict,
    ) -> None:
        """record_notification_sent updates last_notified_hash + last_notification."""
        save_experiment(sample_experiment, tracker_dir)
        record_notification_sent(
            sample_experiment.experiment_id, ready_evaluation, tracker_dir=tracker_dir
        )
        updated = load_experiment(sample_experiment.experiment_id, tracker_dir)
        assert updated is not None
        assert updated.last_notification is not None
        expected_hash = compute_evidence_hash(ready_evaluation)
        assert updated.last_notified_hash == expected_hash

    def test_record_notification_sent_closes_spam_loop(
        self, tracker_dir: Path, sample_experiment: ExperimentRecord,
        ready_evaluation: dict,
    ) -> None:
        """After record_notification_sent, same evidence is suppressed."""
        save_experiment(sample_experiment, tracker_dir)
        # Notification should fire
        decision = should_notify(sample_experiment, ready_evaluation, tracker_dir=tracker_dir)
        assert decision.should_send
        # Record that we sent it
        record_notification_sent(
            sample_experiment.experiment_id, ready_evaluation, tracker_dir=tracker_dir
        )
        # Same evidence should now be suppressed
        updated = load_experiment(sample_experiment.experiment_id, tracker_dir)
        assert updated is not None
        decision2 = should_notify(updated, ready_evaluation, tracker_dir=tracker_dir)
        assert not decision2.should_send

    def test_ready_to_hold_regression_alerts(
        self, tracker_dir: Path, sample_experiment: ExperimentRecord,
        ready_evaluation: dict,
    ) -> None:
        """READY→HOLD regression sends regression_alert."""
        save_experiment(sample_experiment, tracker_dir)
        # Set experiment to READY with prior notification
        ev_hash = compute_evidence_hash(ready_evaluation)
        update_experiment_status(
            sample_experiment.experiment_id,
            status=READY_FOR_HUMAN_REVIEW,
            last_notification="2026-08-12T00:00:00Z",
            last_notified_hash=ev_hash,
            tracker_dir=tracker_dir,
            _machine_derived=True,
        )
        updated = load_experiment(sample_experiment.experiment_id, tracker_dir)
        assert updated is not None

        # Now evaluate with HOLD outcome — should trigger regression alert
        hold_eval = {
            "outcome": HOLD,
            "pair_count": 50,
            "confidence_tier": "low_confidence",
            "checks": {"paired_hit_rate_non_regression": False},
        }
        decision = should_notify(updated, hold_eval, tracker_dir=tracker_dir)
        assert decision.should_send
        assert decision.kind == "regression_alert"

    def test_hold_from_non_ready_no_alert(
        self, tracker_dir: Path, sample_experiment: ExperimentRecord,
    ) -> None:
        """HOLD from a non-READY state does not send regression alert."""
        # Experiment is in COLLECTING (not READY)
        save_experiment(sample_experiment, tracker_dir)
        hold_eval = {
            "outcome": HOLD,
            "pair_count": 15,
            "checks": {"paired_sample_size": False},
        }
        decision = should_notify(sample_experiment, hold_eval, tracker_dir=tracker_dir)
        assert not decision.should_send

    def test_widened_evidence_hash_includes_metrics(
        self, tracker_dir: Path, sample_experiment: ExperimentRecord,
    ) -> None:
        """Widened hash catches metric changes, not just structural changes."""
        eval1 = {
            "outcome": READY_FOR_HUMAN_REVIEW,
            "pair_count": 35,
            "confidence_tier": "low_confidence",
            "checks": {},
            "overall": {"delta_hit_rate": 0.05, "delta_cumulative_return": 1.0, "delta_max_drawdown": -0.1},
            "evidence_gaps": [],
        }
        eval2 = {
            "outcome": READY_FOR_HUMAN_REVIEW,
            "pair_count": 35,
            "confidence_tier": "low_confidence",
            "checks": {},
            "overall": {"delta_hit_rate": 0.15, "delta_cumulative_return": 1.0, "delta_max_drawdown": -0.1},
            "evidence_gaps": [],
        }
        h1 = compute_evidence_hash(eval1)
        h2 = compute_evidence_hash(eval2)
        assert h1 != h2  # delta_hit_rate changed → different hash

    def test_widened_evidence_hash_includes_gap_count(
        self,
    ) -> None:
        """Evidence hash changes when evidence_gaps count changes."""
        eval1 = {
            "outcome": READY_FOR_HUMAN_REVIEW,
            "pair_count": 35,
            "confidence_tier": "low_confidence",
            "checks": {},
            "overall": {},
            "evidence_gaps": ["gap1"],
        }
        eval2 = {
            "outcome": READY_FOR_HUMAN_REVIEW,
            "pair_count": 35,
            "confidence_tier": "low_confidence",
            "checks": {},
            "overall": {},
            "evidence_gaps": ["gap1", "gap2"],
        }
        assert compute_evidence_hash(eval1) != compute_evidence_hash(eval2)


# ── P0-5: Budget enforcement tests ─────────────────────────────────────


class TestBudgetEnforcement:
    def test_single_match_basis_detected(self) -> None:
        """Hypothesis referencing a single match triggers SINGLE_MATCH_BASIS."""
        proposal = _make_proposal(hypothesis="Based on the last match result")
        result = validate_proposal_budget(proposal, resolved_sample_count=50)
        assert BudgetViolation.SINGLE_MATCH_BASIS in result.violations

    def test_single_observation_basis_detected(self) -> None:
        """Hypothesis referencing a single observation triggers SINGLE_MATCH_BASIS."""
        proposal = _make_proposal(hypothesis="One observation shows improvement")
        result = validate_proposal_budget(proposal, resolved_sample_count=50)
        assert BudgetViolation.SINGLE_MATCH_BASIS in result.violations

    def test_short_streak_basis_detected(self) -> None:
        """Hypothesis referencing a 3-match streak triggers SHORT_STREAK_BASIS."""
        proposal = _make_proposal(hypothesis="A 3 match streak suggests improvement")
        result = validate_proposal_budget(proposal, resolved_sample_count=50)
        assert BudgetViolation.SHORT_STREAK_BASIS in result.violations

    def test_long_streak_not_flagged(self) -> None:
        """A 10-match streak does not trigger SHORT_STREAK_BASIS."""
        proposal = _make_proposal(hypothesis="A 10 match streak suggests improvement")
        result = validate_proposal_budget(
            proposal,
            resolved_sample_count=50,
            live_parameters={"minimum_top_probability": "0.42"},
        )
        assert BudgetViolation.SHORT_STREAK_BASIS not in result.violations

    def test_single_sample_evidence_triggers_violation(self) -> None:
        """Evidence with resolved_sample_count=1 triggers SINGLE_MATCH_BASIS."""
        proposal = _make_proposal(resolved_sample_count=1)
        result = validate_proposal_budget(proposal, resolved_sample_count=1)
        assert BudgetViolation.SINGLE_MATCH_BASIS in result.violations

    def test_normal_hypothesis_not_flagged(self) -> None:
        """Normal hypothesis without match/streak references is not flagged."""
        proposal = _make_proposal(
            hypothesis="Strong-top markets consistently show improvement",
            resolved_sample_count=50,
        )
        result = validate_proposal_budget(
            proposal,
            resolved_sample_count=50,
            live_parameters={"minimum_top_probability": "0.42"},
        )
        assert BudgetViolation.SINGLE_MATCH_BASIS not in result.violations
        assert BudgetViolation.SHORT_STREAK_BASIS not in result.violations


# ── P0-3: Strict sync identity tests ────────────────────────────────────


class TestStrictSyncIdentity:
    def test_missing_baseline_version_raises(self, tmp_path: Path) -> None:
        """Missing baseline_strategy_version in report raises ValueError."""
        from scripts.sync_experiment_report import sync_report_to_tracker
        from trader.experiment_tracker import register_experiment

        tracker_dir = tmp_path / "tracker"
        tracker_dir.mkdir()
        proposal = StrategyProposal(
            proposal_schema_version=1,
            proposal_id="test-strict-001",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.1.1",
            hypothesis="test",
            falsification="test",
            changes={"minimum_top_probability": "0.38"},
            evidence={"resolved_sample_count": 30, "references": ()},
            created_at="2026-08-12T00:00:00Z",
            source="test",
        )
        record = register_experiment(proposal, "1.2.0", tracker_dir=tracker_dir)

        # Report without baseline_strategy_version
        bad_report = {
            "evidence_bundle": {
                "candidate_strategy_version": "1.2.0",
                "paired_metrics": {"strategy_key": "football_1x2_bounded_loss"},
                "pair_count": 35,
            },
            "promotion_gate": {
                "outcome": "HOLD",
                "checks": {},
                "paired_evaluation": {},
            },
        }
        with pytest.raises(ValueError, match="missing baseline_strategy_version"):
            sync_report_to_tracker(bad_report, record.experiment_id, tracker_dir=tracker_dir)

    def test_missing_strategy_key_raises(self, tmp_path: Path) -> None:
        """Missing strategy_key in report raises ValueError."""
        from scripts.sync_experiment_report import sync_report_to_tracker
        from trader.experiment_tracker import register_experiment

        tracker_dir = tmp_path / "tracker"
        tracker_dir.mkdir()
        proposal = StrategyProposal(
            proposal_schema_version=1,
            proposal_id="test-strict-002",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.1.1",
            hypothesis="test",
            falsification="test",
            changes={"minimum_top_probability": "0.38"},
            evidence={"resolved_sample_count": 30, "references": ()},
            created_at="2026-08-12T00:00:00Z",
            source="test",
        )
        record = register_experiment(proposal, "1.2.0", tracker_dir=tracker_dir)

        bad_report = {
            "evidence_bundle": {
                "baseline_strategy_version": "1.1.1",
                "candidate_strategy_version": "1.2.0",
                "paired_metrics": {},
                "pair_count": 35,
            },
            "promotion_gate": {
                "outcome": "HOLD",
                "checks": {},
                "paired_evaluation": {},
            },
        }
        with pytest.raises(ValueError, match="missing strategy_key"):
            sync_report_to_tracker(bad_report, record.experiment_id, tracker_dir=tracker_dir)


# ── P0-3: CLI update guard tests ────────────────────────────────────────


class TestCLIUpdateGuards:
    def test_cli_cannot_set_paired_samples(self, tracker_dir: Path) -> None:
        """Non-machine-derived caller cannot set paired_samples."""
        from trader.experiment_tracker import register_experiment

        proposal = StrategyProposal(
            proposal_schema_version=1,
            proposal_id="test-guard-001",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.1.1",
            hypothesis="test",
            falsification="test",
            changes={"minimum_top_probability": "0.38"},
            evidence={"resolved_sample_count": 30, "references": ()},
            created_at="2026-08-12T00:00:00Z",
            source="test",
        )
        record = register_experiment(proposal, "1.2.0", tracker_dir=tracker_dir)

        with pytest.raises(ValueError, match="machine-derived"):
            update_experiment_status(
                record.experiment_id,
                paired_samples=50,
                tracker_dir=tracker_dir,
            )

    def test_cli_cannot_set_gate_status(self, tracker_dir: Path) -> None:
        """Non-machine-derived caller cannot set gate status."""
        from trader.experiment_tracker import register_experiment

        proposal = StrategyProposal(
            proposal_schema_version=1,
            proposal_id="test-guard-002",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.1.1",
            hypothesis="test",
            falsification="test",
            changes={"minimum_top_probability": "0.38"},
            evidence={"resolved_sample_count": 30, "references": ()},
            created_at="2026-08-12T00:00:00Z",
            source="test",
        )
        record = register_experiment(proposal, "1.2.0", tracker_dir=tracker_dir)

        with pytest.raises(ValueError, match="gate-derived"):
            update_experiment_status(
                record.experiment_id,
                status=READY_FOR_HUMAN_REVIEW,
                tracker_dir=tracker_dir,
            )

    def test_cli_can_set_collecting(self, tracker_dir: Path) -> None:
        """Non-machine-derived caller can set collecting status."""
        from trader.experiment_tracker import register_experiment

        proposal = StrategyProposal(
            proposal_schema_version=1,
            proposal_id="test-guard-003",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.1.1",
            hypothesis="test",
            falsification="test",
            changes={"minimum_top_probability": "0.38"},
            evidence={"resolved_sample_count": 30, "references": ()},
            created_at="2026-08-12T00:00:00Z",
            source="test",
        )
        record = register_experiment(proposal, "1.2.0", tracker_dir=tracker_dir)
        result = update_experiment_status(
            record.experiment_id,
            status="collecting",
            tracker_dir=tracker_dir,
        )
        assert result is not None
        assert result.status == "collecting"


# ── P0-1: Eval lineage verification tests ──────────────────────────────


class TestEvalLineage:
    def test_verify_eval_lineage_match(self) -> None:
        """Matching lineage passes verification."""
        from scripts.generate_eval_artifacts import verify_eval_lineage
        import hashlib
        params_json = '{"minimum_top_probability": "0.38"}'
        artifact = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "strategy_definition_id": 2,
            "parameters_hash": hashlib.sha256(params_json.encode()).hexdigest()[:16],
            "suite_hash": hashlib.sha256((params_json + "rev2" + "paired_eval_v1").encode()).hexdigest()[:16],
            "eval_run_id": "run_test_12345abcdef",
            "output_hash": "output_a1b2c3d4e5f6",
            "artifact_hash": "artifact_0987654321",
            "case_set_hash": "cases_a1b2c3d4e5f6",
        }
        definition = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "id": 2,
            "parameters_json": params_json,
        }
        assert verify_eval_lineage(artifact, definition)

    def test_verify_eval_lineage_code_revision_mismatch(self) -> None:
        """Code revision mismatch fails verification."""
        from scripts.generate_eval_artifacts import verify_eval_lineage
        import hashlib
        params_json = '{}'
        artifact = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "wrong_rev",
            "strategy_definition_id": 2,
            "parameters_hash": hashlib.sha256(params_json.encode()).hexdigest()[:16],
            "suite_hash": hashlib.sha256((params_json + "rev2" + "paired_eval_v1").encode()).hexdigest()[:16],
            "eval_run_id": "run_test_12345abcdef",
            "output_hash": "output_a1b2c3d4e5f6",
            "artifact_hash": "artifact_0987654321",
            "case_set_hash": "cases_a1b2c3d4e5f6",
        }
        definition = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "id": 2,
            "parameters_json": params_json,
        }
        assert not verify_eval_lineage(artifact, definition)

    def test_verify_eval_lineage_strategy_mismatch(self) -> None:
        """Strategy key mismatch fails verification."""
        from scripts.generate_eval_artifacts import verify_eval_lineage
        artifact = {
            "strategy_key": "wrong_strategy",
            "version": "1.2.0",
        }
        definition = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "id": 2,
            "parameters_json": "{}",
        }
        assert not verify_eval_lineage(artifact, definition)

    def test_verify_eval_lineage_missing_parameters_hash(self) -> None:
        """Missing parameters_hash fails verification (mandatory field)."""
        from scripts.generate_eval_artifacts import verify_eval_lineage
        artifact = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "strategy_definition_id": 2,
            # Missing parameters_hash
        }
        definition = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "id": 2,
            "parameters_json": "{}",
        }
        assert not verify_eval_lineage(artifact, definition)

    def test_verify_eval_lineage_parameters_hash_mismatch(self) -> None:
        """parameters_hash mismatch fails verification."""
        from scripts.generate_eval_artifacts import verify_eval_lineage
        import hashlib
        artifact = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "strategy_definition_id": 2,
            "parameters_hash": "wrong_hash",
        }
        definition = {
            "strategy_key": "football_1x2_bounded_loss",
            "version": "1.2.0",
            "code_revision": "rev2",
            "id": 2,
            "parameters_json": "{}",
        }
        assert not verify_eval_lineage(artifact, definition)

    def test_produce_candidate_eval_no_db(self, tmp_path: Path) -> None:
        """produce_candidate_eval returns None when DB doesn't exist."""
        from scripts.generate_eval_artifacts import produce_candidate_eval
        result = produce_candidate_eval(
            tmp_path / "nonexistent.db",
            "football_1x2_bounded_loss",
            "1.2.0",
        )
        assert result is None

    def test_produce_candidate_eval_no_definition(self, tmp_path: Path) -> None:
        """produce_candidate_eval returns None when strategy definition is missing."""
        from scripts.generate_eval_artifacts import produce_candidate_eval
        db_path = tmp_path / "trader.db"
        conn = sqlite3.connect(db_path)
        conn.executescript(
            "CREATE TABLE strategy_definitions (id INTEGER PRIMARY KEY, "
            "strategy_key TEXT, version TEXT, lifecycle TEXT, "
            "payload_schema_version INTEGER, parameters_json TEXT, "
            "code_revision TEXT, created_at TEXT, UNIQUE(strategy_key, version))"
        )
        conn.commit()
        conn.close()
        result = produce_candidate_eval(db_path, "missing_strategy", "9.9.9")
        assert result is None
