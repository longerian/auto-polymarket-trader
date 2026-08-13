"""Tests for the evidence watermark anti-spam guard (P0-3)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.evidence_watermark import (
    DEFAULT_WATERMARK_PATH,
    EvidenceWatermark,
    ProposalRecord,
    check_new_evidence_trigger,
    hypothesis_hash,
    record_proposal,
    _save_watermark,
    _load_watermark,
)


@pytest.fixture
def tmp_watermark_path(tmp_path: Path) -> Path:
    return tmp_path / "evidence-watermark.json"


@pytest.fixture
def populated_watermark(tmp_watermark_path: Path) -> Path:
    """Create a watermark file with a prior proposal for strategy_key."""
    record_proposal(
        "football_1x2_bounded_loss",
        proposal_id="evo-prior-001",
        fingerprint="abc123def456",
        hypothesis="Lowering minimum_top_probability from 0.42 to 0.38",
        resolved_sample_count=50,
        path=tmp_watermark_path,
    )
    return tmp_watermark_path


class TestEvidenceWatermark:
    def test_first_time_no_history_cumulative_check(self, tmp_watermark_path: Path) -> None:
        """First proposal ever — cumulative count must be >= 30."""
        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 25, path=tmp_watermark_path
        )
        assert not result["trigger"]
        assert "insufficient" in result["reason"]

        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 35, path=tmp_watermark_path
        )
        assert result["trigger"]
        assert result["new_samples"] == 35

    def test_new_samples_since_last_proposal(self, populated_watermark: Path) -> None:
        """After a prior proposal at count=50, need 30 NEW samples."""
        # Only 10 new (60 total) → not enough
        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 60, path=populated_watermark
        )
        assert not result["trigger"]
        assert result["new_samples"] == 10

        # 30 new (80 total) → enough
        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 80, path=populated_watermark
        )
        assert result["trigger"]
        assert result["new_samples"] == 30

    def test_different_hypothesis_allows_proposal(self, populated_watermark: Path) -> None:
        """Different hypothesis hash → treat as new pattern."""
        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss",
            55,  # only 5 new samples, but different pattern
            hypothesis="Increasing strong_top_gap from 0.15 to 0.20",
            path=populated_watermark,
        )
        assert result["trigger"]  # different pattern, cumulative 55 >= 30

    def test_same_hypothesis_still_requires_new_samples(self, populated_watermark: Path) -> None:
        """Same hypothesis hash → must have 30 new samples."""
        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss",
            55,  # only 5 new, same pattern
            hypothesis="Lowering minimum_top_probability from 0.42 to 0.38",
            path=populated_watermark,
        )
        assert not result["trigger"]

    def test_idempotency_multiple_reads(self, populated_watermark: Path) -> None:
        """Multiple reads produce same result (no mutation on read)."""
        r1 = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 70, path=populated_watermark
        )
        r2 = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 70, path=populated_watermark
        )
        assert r1 == r2

    def test_restart_preserves_watermark(self, populated_watermark: Path) -> None:
        """Simulate restart: load from disk and check trigger."""
        wm = _load_watermark(populated_watermark)
        assert "football_1x2_bounded_loss" in wm.last_proposals

        result = check_new_evidence_trigger(
            "football_1x2_bounded_loss", 85, path=populated_watermark
        )
        assert result["trigger"]  # 35 new samples
        assert result["new_samples"] == 35

    def test_hypothesis_hash_stable(self) -> None:
        """Same hypothesis text produces same hash."""
        h1 = hypothesis_hash("Lowering X from 0.42 to 0.38")
        h2 = hypothesis_hash("lowering   X  from  0.42  to  0.38")  # whitespace diff
        assert h1 == h2  # normalised

    def test_hypothesis_hash_different(self) -> None:
        """Different hypothesis text produces different hash."""
        h1 = hypothesis_hash("Lowering X from 0.42 to 0.38")
        h2 = hypothesis_hash("Raising Y from 0.10 to 0.15")
        assert h1 != h2

    def test_record_proposal_updates_watermark(self, tmp_watermark_path: Path) -> None:
        """Recording a proposal updates the watermark."""
        record_proposal(
            "football_1x2_bounded_loss",
            proposal_id="evo-test-001",
            fingerprint="fp_test",
            hypothesis="Test hypothesis",
            resolved_sample_count=42,
            path=tmp_watermark_path,
        )

        # Reload and verify
        wm = _load_watermark(tmp_watermark_path)
        assert "football_1x2_bounded_loss" in wm.last_proposals
        assert wm.last_total_resolved["football_1x2_bounded_loss"] == 42

    def test_corrupt_watermark_recovers_gracefully(self, tmp_watermark_path: Path) -> None:
        """Corrupt watermark file → empty watermark (not crash)."""
        tmp_watermark_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_watermark_path.write_text("not valid json {{{")
        wm = _load_watermark(tmp_watermark_path)
        assert len(wm.last_proposals) == 0

    def test_different_strategy_keys_independent(self, populated_watermark: Path) -> None:
        """Different strategy keys have independent watermarks."""
        result = check_new_evidence_trigger(
            "other_strategy", 35, path=populated_watermark
        )
        assert result["trigger"]  # no history for other_strategy
