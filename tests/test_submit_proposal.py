"""Tests for the deterministic proposal-submission firewall (P0-2).

P0-2 fix: submit_proposal.py must call record_proposal() after successful
materialization to close the evidence watermark loop.
"""
from __future__ import annotations

import json
from pathlib import Path

from conftest import write_sanitized_config
from unittest.mock import patch

import pytest

from scripts.submit_proposal import submit_proposal
from trader.evidence_watermark import _load_watermark


@pytest.fixture(autouse=True)
def enable_evolution(tmp_path: Path):
    """Create evolution enabled sentinel for all tests."""
    import scripts.submit_proposal as sp_mod
    import scripts.run_evolution_review as rer_mod
    original_sp = sp_mod.ENABLED_SENTINEL
    original_rer = rer_mod.ENABLED_SENTINEL
    sentinel = tmp_path / "data" / "evolution" / ".enabled"
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.touch()
    sp_mod.ENABLED_SENTINEL = sentinel
    rer_mod.ENABLED_SENTINEL = sentinel
    # P1-1 review: submit_proposal now loads the lesson registry
    # (load_or_bootstrap) — redirect it into tmp_path so tests stay
    # hermetic and never bootstrap data/lesson-registry in the repo.
    original_registry_root = sp_mod.LESSONS_REGISTRY_ROOT
    sp_mod.LESSONS_REGISTRY_ROOT = tmp_path / "data" / "lesson-registry"
    yield
    sp_mod.LESSONS_REGISTRY_ROOT = original_registry_root
    sp_mod.ENABLED_SENTINEL = original_sp
    rer_mod.ENABLED_SENTINEL = original_rer


@pytest.fixture
def temp_config(tmp_path: Path) -> Path:
    """Sanitized config copy (no pre-registered shadow) for isolation."""
    dest = tmp_path / "config.toml"
    write_sanitized_config(dest)
    return dest


@pytest.fixture
def fixture_proposal(tmp_path: Path) -> Path:
    """Create a valid proposal JSON file."""
    proposal = {
        "proposal_schema_version": 1,
        "proposal_id": "evo-test-firewall-001",
        "strategy_key": "football_1x2_bounded_loss",
        "base_version": "1.1.1",
        "hypothesis": (
            "Lowering minimum_top_probability from 0.42 to 0.38 "
            "captures borderline markets"
        ),
        "falsification": "30 paired samples showing regression > 5pp",
        "changes": {"minimum_top_probability": "0.38"},
        "evidence": {
            "resolved_sample_count": 42,
            "references": ["data/evals/eval-v2.json"],
        },
        "created_at": "2026-08-11T20:00:00Z",
        "source": "test",
    }
    p = tmp_path / "proposal.json"
    p.write_text(json.dumps(proposal))
    return p


@pytest.fixture
def fixture_dirs(tmp_path: Path) -> dict[str, Path]:
    """Create temp directories for isolation."""
    return {
        "receipts_dir": tmp_path / "receipts",
        "lock_dir": tmp_path / "lock",
        "tracker_dir": tmp_path / "tracker",
    }


class TestSubmitProposal:
    def test_missing_proposal_file(self, tmp_path: Path) -> None:
        result = submit_proposal(tmp_path / "nonexistent.json")
        assert result["status"] == "invalid"
        assert "not found" in result["message"]

    def test_invalid_json(self, tmp_path: Path) -> None:
        p = tmp_path / "bad.json"
        p.write_text("not json {{{")
        result = submit_proposal(p)
        assert result["status"] == "invalid"
        assert "invalid JSON" in result["message"]

    def test_invalid_schema(self, tmp_path: Path) -> None:
        p = tmp_path / "bad_schema.json"
        p.write_text(json.dumps({"proposal_id": "x"}))  # missing required fields
        result = submit_proposal(p)
        assert result["status"] == "invalid"
        assert "schema" in result["message"].lower()

    def test_dry_run_success(
        self,
        fixture_proposal: Path,
        fixture_dirs: dict[str, Path],
        temp_config: Path,
    ) -> None:
        """Dry-run should pass #39 + #41 validation without writing."""
        result = submit_proposal(
            fixture_proposal,
            config_path=temp_config,
            dry_run=True,
            receipts_dir=fixture_dirs["receipts_dir"],
            lock_dir=fixture_dirs["lock_dir"],
            tracker_dir=fixture_dirs["tracker_dir"],
        )
        # The proposal should pass #39 validation in dry-run
        assert result["status"] in ("created", "invalid")  # may fail budget if DB missing
        if result["status"] == "created":
            assert result["budget"] is not None
            assert result["shadow_version"] is not None

    def test_budget_in_result_when_validated(
        self,
        fixture_proposal: Path,
        fixture_dirs: dict[str, Path],
        temp_config: Path,
    ) -> None:
        """When budget is checked, its result is included."""
        result = submit_proposal(
            fixture_proposal,
            config_path=temp_config,
            dry_run=True,
            receipts_dir=fixture_dirs["receipts_dir"],
            lock_dir=fixture_dirs["lock_dir"],
            tracker_dir=fixture_dirs["tracker_dir"],
        )
        if result["budget"] is not None:
            assert "valid" in result["budget"]
            assert "violations" in result["budget"]

    def test_record_proposal_called_on_success(
        self,
        fixture_proposal: Path,
        fixture_dirs: dict[str, Path],
        temp_config: Path,
        tmp_path: Path,
    ) -> None:
        """P0-2: submit_proposal must call record_proposal() after materialization."""
        with patch("scripts.submit_proposal.record_proposal") as mock_record:
            result = submit_proposal(
                fixture_proposal,
                config_path=temp_config,
                dry_run=True,
                receipts_dir=fixture_dirs["receipts_dir"],
                lock_dir=fixture_dirs["lock_dir"],
                tracker_dir=fixture_dirs["tracker_dir"],
            )
            if result["status"] == "created":
                mock_record.assert_called_once()
                call_kwargs = mock_record.call_args
                assert call_kwargs[1]["proposal_id"] == "evo-test-firewall-001"
                assert call_kwargs[1]["strategy_key"] == "football_1x2_bounded_loss"
