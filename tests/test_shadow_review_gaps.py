"""Tests for ChatGPT review feedback fixes (PR #43 / issue #39 review gaps 1-6).

Covers:
- Gap 1: Explicit implementation_generation field and multi-generation inheritance
- Gap 2: Parameter validation before config write
- Gap 3: Crash-safe transaction with prepared receipts
- Gap 4: Concurrency control via file locking
- Gap 5: Safe receipt IDs and blocked/invalid audit records
- Gap 6: CLI bootstrap and subprocess tests
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import write_sanitized_config, PROJECT_ROOT

from trader.config import (
    StrategyDefinitionConfig,
    load_config,
)
from trader.models import StrategyLifecycle
from trader.proposal import StrategyProposal, proposal_fingerprint
from trader.shadow_materializer import (
    MaterializationResult,
    MaterializationStatus,
    _receipt_filename,
    materialize_shadow,
    validate_resolved_parameters,
)
from trader.strategy_versions import (
    DEFAULT_STRATEGY_DEFINITION,
    ImplementationGeneration,
    build_versioned_candidate,
    resolve_implementation_generation,
    strategy_code_revision,
)


# ── Shared fixtures ──────────────────────────────────────────────────────


@pytest.fixture
def temp_config(tmp_path: Path) -> Path:
    dest = tmp_path / "config.toml"
    write_sanitized_config(dest)
    return dest


@pytest.fixture
def temp_receipts_dir(tmp_path: Path) -> Path:
    return tmp_path / "receipts"


@pytest.fixture
def temp_lock_dir(tmp_path: Path) -> Path:
    return tmp_path / "locks"


def _proposal_data(**overrides: object) -> dict:
    data = {
        "proposal_schema_version": 1,
        "proposal_id": "evo-review-001",
        "strategy_key": "football_1x2_bounded_loss",
        "base_version": "1.1.1",
        "hypothesis": "A larger minimum top gap may reduce false positives.",
        "falsification": "Reject if paired decision return regresses.",
        "changes": {"minimum_top_gap": "0.12"},
        "evidence": {
            "resolved_sample_count": 30,
            "references": ["strategy_results:report-1"],
        },
        "created_at": "2026-08-11T00:00:00Z",
        "source": "openclaw-daily-review",
    }
    data.update(overrides)
    return data


# ── Gap 1: Explicit implementation_generation ───────────────────────────


class TestGap1ExplicitImplementationGeneration:
    """Implementation generation is an explicit, registered identity."""

    def test_definitions_carry_explicit_generation(self) -> None:
        from trader.strategy_versions import (
            BOUNDED_LOSS_V1_0_DEFINITION,
            BOUNDED_LOSS_V1_1_0_DEFINITION,
            DEFAULT_STRATEGY_DEFINITION,
            LEGACY_STRATEGY_DEFINITION,
        )

        assert BOUNDED_LOSS_V1_0_DEFINITION.implementation_generation is not None
        assert (
            BOUNDED_LOSS_V1_0_DEFINITION.implementation_generation
            == ImplementationGeneration.BOUNDED_LOSS_V1_0.value
        )
        assert BOUNDED_LOSS_V1_1_0_DEFINITION.implementation_generation is not None
        assert (
            BOUNDED_LOSS_V1_1_0_DEFINITION.implementation_generation
            == ImplementationGeneration.MARKET_CONSENSUS_V1_1.value
        )
        assert DEFAULT_STRATEGY_DEFINITION.implementation_generation is not None
        assert (
            DEFAULT_STRATEGY_DEFINITION.implementation_generation
            == ImplementationGeneration.MARKET_CONSENSUS_V1_1.value
        )
        assert LEGACY_STRATEGY_DEFINITION.implementation_generation is not None
        assert (
            LEGACY_STRATEGY_DEFINITION.implementation_generation
            == ImplementationGeneration.LEGACY_COVERAGE.value
        )

    def test_resolve_uses_explicit_field(self) -> None:
        """resolve_implementation_generation prefers the explicit field."""
        defn = DEFAULT_STRATEGY_DEFINITION.model_copy(
            update={"implementation_generation": "bounded_loss_v1_0"}
        )
        gen = resolve_implementation_generation(defn)
        assert gen is ImplementationGeneration.BOUNDED_LOSS_V1_0

    def test_resolve_falls_back_to_historical_mapping(self) -> None:
        """When explicit field is None, historical mapping is used."""
        defn = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.0.0",
            lifecycle=StrategyLifecycle.RETIRED,
            parameters={"max_loss_fraction": "0.20"},
            implementation_generation=None,
        )
        gen = resolve_implementation_generation(defn)
        assert gen is ImplementationGeneration.BOUNDED_LOSS_V1_0

    def test_shadow_inherits_generation_from_live(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Materializer copies implementation_generation from the live def."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.CREATED

        config = load_config(temp_config)
        shadow = [
            d for d in config.strategies
            if d.lifecycle is StrategyLifecycle.SHADOW
        ][0]
        assert shadow.implementation_generation is not None
        assert (
            shadow.implementation_generation
            == DEFAULT_STRATEGY_DEFINITION.implementation_generation
        )

    def test_end_to_end_two_generations(self) -> None:
        """Simulate 1.1.1 live → 1.2.0 shadow → 1.2.0 live → 1.3.0 shadow,
        where both 1.2 and 1.3 explicitly bind to the same engine."""
        from trader.models import (
            Confidence,
            Evidence,
            FootballMarket,
            MarketConsistency,
            Outcome,
            OutcomeQuote,
            ResearchAssessment,
            StrategyMode,
        )
        from datetime import UTC, datetime

        base_params = dict(DEFAULT_STRATEGY_DEFINITION.parameters)

        # 1.2.0 shadow with explicit generation
        v120_shadow = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.2.0",
            lifecycle=StrategyLifecycle.SHADOW,
            payload_schema_version=2,
            parameters={**base_params, "minimum_top_gap": "0.12"},
            implementation_generation=(
                ImplementationGeneration.MARKET_CONSENSUS_V1_1.value
            ),
        )

        # 1.2.0 promoted to live
        v120_live = v120_shadow.model_copy(
            update={"lifecycle": StrategyLifecycle.LIVE}
        )

        # 1.3.0 shadow derived from 1.2.0 live — also explicit generation
        v130_shadow = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.3.0",
            lifecycle=StrategyLifecycle.SHADOW,
            payload_schema_version=2,
            parameters={**base_params, "minimum_top_gap": "0.14"},
            implementation_generation=(
                ImplementationGeneration.MARKET_CONSENSUS_V1_1.value
            ),
        )

        # All three resolve to the same engine despite different versions
        for defn in (v120_shadow, v120_live, v130_shadow):
            gen = resolve_implementation_generation(defn)
            assert gen is ImplementationGeneration.MARKET_CONSENSUS_V1_1

        # Build candidate — should use the market consensus engine
        def make_market() -> FootballMarket:
            return FootballMarket(
                market_id="m1",
                event_id="e1",
                question="H vs A",
                competition="epl",
                home_team="H",
                away_team="A",
                kickoff_at=datetime(2026, 8, 1, tzinfo=UTC),
                rules="90-min",
                rules_verified=True,
                quotes=(
                    OutcomeQuote(
                        outcome=Outcome.HOME, token_id="h", no_token_id="nh",
                        best_bid=Decimal("0.50"), best_ask=Decimal("0.52"),
                        no_ask=Decimal("0.50"),
                    ),
                    OutcomeQuote(
                        outcome=Outcome.DRAW, token_id="d", no_token_id="nd",
                        best_bid=Decimal("0.28"), best_ask=Decimal("0.30"),
                        no_ask=Decimal("0.72"),
                    ),
                    OutcomeQuote(
                        outcome=Outcome.AWAY, token_id="a", no_token_id="na",
                        best_bid=Decimal("0.18"), best_ask=Decimal("0.20"),
                        no_ask=Decimal("0.82"),
                    ),
                ),
            )

        def make_assessment() -> ResearchAssessment:
            return ResearchAssessment(
                market_id="m1",
                researched_at=datetime(2026, 7, 31, tzinfo=UTC),
                ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
                confidence=Confidence.HIGH,
                market_consistency=MarketConsistency.ALIGNED,
                evidence=(
                    Evidence(
                        claim="Home is strong.",
                        source_url="https://example.com",
                        source_name="Test",
                    ),
                    Evidence(
                        claim="Away is weak.",
                        source_url="https://example.org",
                        source_name="Test2",
                    ),
                ),
                limitations=(),
                contrary_case="Away is a minor threat.",
                summary="Home wins.",
            )

        market = make_market()
        assessment = make_assessment()

        # Both shadow versions build candidates using the same engine
        cand_120 = build_versioned_candidate(
            v120_shadow, market, assessment, StrategyMode.CONSERVATIVE
        )
        cand_130 = build_versioned_candidate(
            v130_shadow, market, assessment, StrategyMode.CONSERVATIVE
        )

        # Both should produce valid candidates
        assert cand_120.covered_outcomes == (Outcome.HOME,)
        assert cand_130.covered_outcomes == (Outcome.HOME,)

        # Code revisions are the same (same engine files)
        rev_120 = strategy_code_revision(v120_shadow)
        rev_130 = strategy_code_revision(v130_shadow)
        assert rev_120 == rev_130


# ── Gap 2: Parameter validation ─────────────────────────────────────────


class TestGap2ParameterValidation:
    """Generation-specific deterministic parameter validation."""

    def test_valid_parameters_pass(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        validate_resolved_parameters(
            "bounded_loss_market_consensus_v1_1", params
        )  # should not raise

    def test_max_loss_fraction_out_of_range(self) -> None:
        params = {
            "max_loss_fraction": "1.5",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="max_loss_fraction"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_max_loss_fraction_zero(self) -> None:
        params = {
            "max_loss_fraction": "0",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="max_loss_fraction"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_probability_out_of_range(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "1.5",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="minimum_top_probability"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_non_numeric_value(self) -> None:
        params = {
            "max_loss_fraction": "abc",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="max_loss_fraction"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_invalid_integer(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "0",
        }
        with pytest.raises(ValueError, match="minimum_evidence_sources"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_non_integer_evidence_sources(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2.5",
        }
        with pytest.raises(ValueError, match="minimum_evidence_sources"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_cross_param_strong_below_minimum_probability(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.55",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.42",  # < minimum
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(
            ValueError, match="strong_top_probability.*minimum_top_probability"
        ):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_cross_param_strong_below_minimum_gap(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.15",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.10",  # < minimum
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="strong_top_gap.*minimum_top_gap"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_cross_param_strong_below_standard_multiplier(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "1.00",
            "strong_risk_multiplier": "0.50",  # < standard
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(
            ValueError, match="strong_risk_multiplier.*standard_risk_multiplier"
        ):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_negative_multiplier(self) -> None:
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "-0.5",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="standard_risk_multiplier"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_materializer_rejects_bad_params_before_write(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Materializer validates resolved params and does not write config."""
        original_text = temp_config.read_text()
        proposal = StrategyProposal.model_validate(
            _proposal_data(changes={"max_loss_fraction": "1.5"})
        )
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.INVALID
        assert "max_loss_fraction" in result.message
        assert temp_config.read_text() == original_text


# ── Gap 3: Crash-safe transaction ───────────────────────────────────────


class TestGap3CrashSafeTransaction:
    """Config change and audit receipt form a crash-safe transaction."""

    def test_prepared_receipt_finalized_on_success(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """After successful materialization, receipt status is active_shadow."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.CREATED
        assert result.receipt_path is not None

        receipt = json.loads(Path(result.receipt_path).read_text())
        assert receipt["status"] == "active_shadow"

    def test_no_prepared_receipt_left_after_success(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """No 'prepared' receipts remain after successful materialization."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        for path in temp_receipts_dir.glob("*.json"):
            data = json.loads(path.read_text())
            assert data["status"] != "prepared", (
                f"Found leftover prepared receipt: {path.name}"
            )

    def test_recovery_promotes_prepared_when_config_has_shadow(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """If prepared receipt exists and config has the shadow, promote it."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.CREATED

        # Simulate crash: revert receipt to 'prepared'
        receipt_path = Path(result.receipt_path)
        data = json.loads(receipt_path.read_text())
        data["status"] = "prepared"
        receipt_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

        # Run another materialization with a different proposal — this will
        # trigger recovery of the old prepared receipt
        from trader.shadow_materializer import _recover_prepared_receipts
        config = load_config(temp_config)
        _recover_prepared_receipts(
            temp_receipts_dir, config, "football_1x2_bounded_loss"
        )

        # The receipt should be promoted to active_shadow
        recovered = json.loads(receipt_path.read_text())
        assert recovered["status"] == "active_shadow"

    def test_recovery_deletes_prepared_when_config_missing_shadow(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """If prepared receipt exists but config lacks the shadow, delete it."""
        # Write a fake prepared receipt for a version not in config
        fake_receipt = {
            "proposal_id": "evo-fake-crash",
            "fingerprint": "abc123def456",
            "base_strategy": {
                "key": "football_1x2_bounded_loss",
                "version": "1.1.1",
                "lifecycle": "live",
            },
            "shadow_strategy": {
                "key": "football_1x2_bounded_loss",
                "version": "9.9.9",
                "lifecycle": "shadow",
            },
            "status": "prepared",
            "created_at": "2026-01-01T00:00:00Z",
        }
        temp_receipts_dir.mkdir(parents=True, exist_ok=True)
        fake_path = temp_receipts_dir / "abc123def456_2026-01-01T000000Z.json"
        fake_path.write_text(json.dumps(fake_receipt, indent=2, sort_keys=True) + "\n")

        config = load_config(temp_config)
        from trader.shadow_materializer import _recover_prepared_receipts
        _recover_prepared_receipts(
            temp_receipts_dir, config, "football_1x2_bounded_loss"
        )

        assert not fake_path.exists(), "orphaned prepared receipt should be deleted"


# ── Gap 4: Concurrency control ──────────────────────────────────────────


class TestGap4ConcurrencyControl:
    """Inter-process locking prevents concurrent materialization races."""

    def test_two_concurrent_proposals_dont_both_create_shadow(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Two different proposals run concurrently — only one wins."""
        proposal1 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-concurrent-1",
                changes={"minimum_top_gap": "0.12"},
            )
        )
        proposal2 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-concurrent-2",
                changes={"minimum_top_probability": "0.44"},
            )
        )

        results: list[MaterializationResult] = []
        barrier = threading.Barrier(2)
        errors: list[Exception] = []

        def run(p: StrategyProposal) -> None:
            try:
                barrier.wait(timeout=5)
                r = materialize_shadow(
                    p,
                    config_path=temp_config,
                    receipts_dir=temp_receipts_dir,
                    lock_dir=temp_lock_dir,
                )
                results.append(r)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=run, args=(proposal1,))
        t2 = threading.Thread(target=run, args=(proposal2,))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        assert errors == [], f"threads raised: {errors}"
        assert len(results) == 2

        statuses = [r.status for r in results]
        created_count = statuses.count(MaterializationStatus.CREATED)
        blocked_count = statuses.count(MaterializationStatus.BLOCKED)
        assert created_count == 1, f"expected 1 CREATED, got {statuses}"
        assert blocked_count == 1, f"expected 1 BLOCKED, got {statuses}"

        # Verify only one shadow in config
        config = load_config(temp_config)
        shadows = [
            d for d in config.strategies
            if d.key == "football_1x2_bounded_loss"
            and d.lifecycle is StrategyLifecycle.SHADOW
        ]
        assert len(shadows) == 1


# ── Gap 5: Safe receipt IDs ─────────────────────────────────────────────


class TestGap5SafeReceiptIds:
    """Receipt filenames are safe, immutable, and non-overwritable."""

    def test_proposal_id_with_path_separator_rejected(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Path traversal via proposal_id is blocked at the entry point."""
        proposal = StrategyProposal.model_validate(
            _proposal_data(proposal_id="../../etc/pwned")
        )
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.INVALID
        assert "proposal_id" in result.message

    def test_proposal_id_with_spaces_rejected(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        proposal = StrategyProposal.model_validate(
            _proposal_data(proposal_id="bad id")
        )
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.INVALID

    def test_receipt_filename_uses_fingerprint_not_proposal_id(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Receipt filenames use fingerprint prefix, not arbitrary proposal_id."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.CREATED
        assert result.receipt_path is not None

        receipt_file = Path(result.receipt_path).name
        fp = proposal_fingerprint(proposal)
        assert receipt_file.startswith(fp[:16])
        assert proposal.proposal_id not in receipt_file

    def test_blocked_proposal_writes_receipt(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A blocked proposal (active shadow exists) writes a 'blocked' receipt."""
        # First create a shadow
        p1 = StrategyProposal.model_validate(_proposal_data())
        r1 = materialize_shadow(
            p1, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r1.status is MaterializationStatus.CREATED

        # Second proposal with different changes — should be blocked
        p2 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-blocked-001",
                changes={"minimum_top_probability": "0.44"},
            )
        )
        r2 = materialize_shadow(
            p2, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r2.status is MaterializationStatus.BLOCKED

        # Find the blocked receipt
        receipts = list(temp_receipts_dir.glob("*.json"))
        blocked_receipts = []
        for path in receipts:
            data = json.loads(path.read_text())
            if data.get("status") == "blocked":
                blocked_receipts.append(data)
        assert len(blocked_receipts) == 1
        assert blocked_receipts[0]["proposal_id"] == "evo-blocked-001"

    def test_invalid_proposal_writes_receipt(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """An invalid proposal (bad params) writes an 'invalid' receipt."""
        proposal = StrategyProposal.model_validate(
            _proposal_data(changes={"max_loss_fraction": "1.5"})
        )
        result = materialize_shadow(
            proposal, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.INVALID

        receipts = list(temp_receipts_dir.glob("*.json"))
        invalid_receipts = []
        for path in receipts:
            data = json.loads(path.read_text())
            if data.get("status") == "invalid":
                invalid_receipts.append(data)
        assert len(invalid_receipts) >= 1

    def test_receipt_filename_safe(self) -> None:
        """Receipt filename function produces safe output."""
        name = _receipt_filename(
            "abcdef1234567890abcdef1234567890",
            "2026-08-11T12:00:00+00:00",
        )
        assert "/" not in name
        assert ".." not in name
        assert name.endswith(".json")
        assert name.startswith("abcdef1234567890")


# ── Gap 6: CLI bootstrap ────────────────────────────────────────────────


class TestGap6CliBootstrap:
    """CLI script has proper sys.path bootstrap and works via subprocess."""

    def test_cli_dry_run_succeeds(
        self, tmp_path: Path
    ) -> None:
        """Dry-run via subprocess works end-to-end."""
        # Copy config to temp
        config_dest = tmp_path / "config.toml"
        write_sanitized_config(config_dest)
        receipts_dest = tmp_path / "receipts"
        lock_dest = tmp_path / "locks"

        # Write a proposal file
        proposal = _proposal_data()
        proposal_path = tmp_path / "proposal.json"
        proposal_path.write_text(json.dumps(proposal, indent=2))

        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "create_shadow_strategy.py"),
                "--proposal", str(proposal_path),
                "--config", str(config_dest),
                "--receipts-dir", str(receipts_dest),
                "--lock-dir", str(lock_dest),
                "--dry-run",
                # P2-4 (PR #355): explicit override — these tests check
                # CLI mechanics, not the gate policy
                "--i-know-this-bypasses-gates",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, f"stderr: {result.stderr}"
        assert "Status: created" in result.stdout
        # #526: version derives from the live config's highest released
        # version (next_minor_version) — assert the dry-run echoes A
        # shadow version rather than pinning a frozen literal.
        import re as _re
        m = _re.search(r"Shadow version: (\d+\.\d+\.\d+)", result.stdout)
        assert m, f"no shadow version in stdout: {result.stdout}"

    def test_cli_invalid_proposal_fails(
        self, tmp_path: Path
    ) -> None:
        """CLI returns exit code 1 for invalid proposal."""
        config_dest = tmp_path / "config.toml"
        shutil.copy2(PROJECT_ROOT / "config.toml", config_dest)
        receipts_dest = tmp_path / "receipts"
        lock_dest = tmp_path / "locks"

        bad_proposal = _proposal_data(
            proposal_id="evo-cli-invalid-001",
            strategy_key="nonexistent_strategy",
        )
        proposal_path = tmp_path / "proposal.json"
        proposal_path.write_text(json.dumps(bad_proposal, indent=2))

        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "create_shadow_strategy.py"),
                "--proposal", str(proposal_path),
                "--config", str(config_dest),
                "--receipts-dir", str(receipts_dest),
                "--lock-dir", str(lock_dest),
                "--i-know-this-bypasses-gates",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 1
        assert "invalid" in result.stdout.lower()

    def test_cli_missing_proposal_file(self, tmp_path: Path) -> None:
        """CLI exits with code 1 for missing proposal file."""
        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "create_shadow_strategy.py"),
                "--proposal", str(tmp_path / "nonexistent.json"),
                "--i-know-this-bypasses-gates",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 1
        assert "not found" in result.stderr


# ── R2 Gap 1: Parameter validation ranges match engine ─────────────────


class TestR2Gap1ParameterValidationRanges:
    """Materializer validation must match the authoritative engine constraints."""

    def test_probability_zero_rejected(self) -> None:
        """minimum_top_probability = 0 must be rejected (engine requires 0 < x <= 1)."""
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="minimum_top_probability"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_gap_zero_rejected(self) -> None:
        """minimum_top_gap = 0 must be rejected (engine requires 0 < x <= 1)."""
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="minimum_top_gap"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_multiplier_above_one_rejected(self) -> None:
        """standard_risk_multiplier > 1 must be rejected (engine requires 0 < x <= 1)."""
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "1.5",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="standard_risk_multiplier"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_strong_multiplier_above_one_rejected(self) -> None:
        """strong_risk_multiplier > 1 must be rejected."""
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "2.0",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="strong_risk_multiplier"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_multiplier_equal_one_accepted(self) -> None:
        """standard_risk_multiplier = 1 is valid (0 < x <= 1)."""
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "1.00",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        validate_resolved_parameters(
            "bounded_loss_market_consensus_v1_1", params
        )  # should not raise

    def test_nan_value_rejected(self) -> None:
        """NaN Decimal values must be rejected (fail-closed)."""
        params = {
            "max_loss_fraction": "NaN",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="max_loss_fraction"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_infinity_value_rejected(self) -> None:
        """Infinity Decimal values must be rejected (fail-closed)."""
        params = {
            "max_loss_fraction": "Infinity",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "0.50",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="max_loss_fraction"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_nan_multiplier_rejected(self) -> None:
        """NaN in multiplier must be rejected."""
        params = {
            "max_loss_fraction": "0.20",
            "minimum_top_probability": "0.42",
            "minimum_top_gap": "0.10",
            "strong_top_probability": "0.55",
            "strong_top_gap": "0.15",
            "standard_risk_multiplier": "NaN",
            "strong_risk_multiplier": "1.00",
            "minimum_evidence_sources": "2",
        }
        with pytest.raises(ValueError, match="standard_risk_multiplier"):
            validate_resolved_parameters(
                "bounded_loss_market_consensus_v1_1", params
            )

    def test_legacy_coverage_threshold_zero_rejected(self) -> None:
        """Legacy coverage threshold = 0 should now be rejected (0 < x <= 1)."""
        params = {"balanced_single_threshold": "0"}
        with pytest.raises(ValueError, match="balanced_single_threshold"):
            validate_resolved_parameters("legacy_coverage", params)

    def test_legacy_coverage_threshold_one_accepted(self) -> None:
        """Legacy coverage threshold = 1 should be accepted (0 < x <= 1)."""
        params = {"balanced_single_threshold": "1"}
        validate_resolved_parameters("legacy_coverage", params)  # should not raise


# ── R2 Gap 2: Atomic receipt writes ─────────────────────────────────────


class TestR2Gap2AtomicReceiptWrites:
    """Receipt state transitions use atomic writes (temp + rename)."""

    def test_receipt_finalization_is_atomic(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Finalized receipt is a complete, valid JSON file."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.CREATED

        # Receipt should be valid JSON with correct status
        receipt_path = Path(result.receipt_path)  # type: ignore[arg-type]
        data = json.loads(receipt_path.read_text())
        assert data["status"] == "active_shadow"

        # No .tmp file left
        tmp_files = list(temp_receipts_dir.glob("*.tmp"))
        assert tmp_files == [], f"Leftover .tmp files: {tmp_files}"

    def test_recovery_from_corrupted_receipt_does_not_crash(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A corrupted receipt file should not crash the materializer."""
        # Write a corrupted receipt
        temp_receipts_dir.mkdir(parents=True, exist_ok=True)
        corrupted_path = temp_receipts_dir / "corrupted_receipt.json"
        corrupted_path.write_text("{broken json content !!!")

        proposal = StrategyProposal.model_validate(_proposal_data())
        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        # Should succeed despite corrupted receipt
        assert result.status is MaterializationStatus.CREATED

    def test_blocked_receipt_write_is_atomic(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Blocked receipts are also written atomically."""
        # Create first shadow
        p1 = StrategyProposal.model_validate(_proposal_data())
        materialize_shadow(
            p1, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )

        # Second proposal should be blocked
        p2 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-blocked-atomic",
                changes={"minimum_top_probability": "0.44"},
            )
        )
        result = materialize_shadow(
            p2, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.BLOCKED

        # Find the blocked receipt and verify it's valid JSON
        for path in temp_receipts_dir.glob("*.json"):
            data = json.loads(path.read_text())  # should not raise
            if data.get("status") == "blocked":
                assert data["proposal_id"] == "evo-blocked-atomic"
                return

        pytest.fail("No blocked receipt found")


# ── R2 Gap 3: Audit claim enforcement ───────────────────────────────────


class TestR2Gap3AuditEnforcement:
    """Enforce claims made in the audit documentation."""

    def test_same_proposal_id_different_fingerprint_rejected(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A proposal_id already finalized with a different fingerprint is rejected."""
        # First proposal succeeds
        p1 = StrategyProposal.model_validate(
            _proposal_data(proposal_id="evo-reuse-001")
        )
        r1 = materialize_shadow(
            p1, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r1.status is MaterializationStatus.CREATED

        # Remove the shadow to allow a new one (simulate lifecycle promotion)
        config_text = temp_config.read_text()
        # Remove the shadow [[strategies]] block
        import re as _re
        # Find and remove the last [[strategies]] block (the shadow)
        blocks = list(_re.finditer(r"\n\[\[strategies\]\]", config_text))
        if blocks:
            last_start = blocks[-1].start()
            config_text = config_text[:last_start].rstrip() + "\n"
            temp_config.write_text(config_text)

        # Second proposal with SAME proposal_id but DIFFERENT changes (different fingerprint)
        p2 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-reuse-001",
                changes={"minimum_top_probability": "0.50"},  # different change
            )
        )
        r2 = materialize_shadow(
            p2, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r2.status is MaterializationStatus.INVALID
        assert "proposal_id" in r2.message
        assert "different fingerprint" in r2.message

    def test_completed_receipt_not_overwritten(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A completed receipt cannot be overwritten by a re-materialization."""
        from trader.shadow_materializer import _ensure_immutable_receipt

        # Create a fake completed receipt
        temp_receipts_dir.mkdir(parents=True, exist_ok=True)
        fp = "abc123def456"
        timestamp = "2026-08-11T12:00:00+00:00"
        filename = _receipt_filename(fp, timestamp)
        receipt_path = temp_receipts_dir / filename
        receipt_data = {
            "proposal_id": "evo-completed",
            "fingerprint": fp,
            "status": "active_shadow",
            "created_at": timestamp,
        }
        receipt_path.write_text(json.dumps(receipt_data))

        error = _ensure_immutable_receipt(temp_receipts_dir, fp, timestamp)
        assert error is not None
        assert "immutable" in error

    def test_prepared_receipt_can_be_overwritten(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A 'prepared' (non-terminal) receipt does NOT block overwriting."""
        from trader.shadow_materializer import _ensure_immutable_receipt

        temp_receipts_dir.mkdir(parents=True, exist_ok=True)
        fp = "xyz789abc012"
        timestamp = "2026-08-11T12:00:00+00:00"
        filename = _receipt_filename(fp, timestamp)
        receipt_path = temp_receipts_dir / filename
        receipt_data = {
            "proposal_id": "evo-prepared",
            "fingerprint": fp,
            "status": "prepared",
            "created_at": timestamp,
        }
        receipt_path.write_text(json.dumps(receipt_data))

        error = _ensure_immutable_receipt(temp_receipts_dir, fp, timestamp)
        assert error is None


# ── R2 Gap 4: Blocked-retry semantics ───────────────────────────────────


class TestR2Gap4BlockedRetrySemantics:
    """Blocked and invalid receipts do NOT count toward dedup."""

    def test_blocked_then_retry_succeeds_after_blocker_clears(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A proposal blocked by an active shadow can retry after the shadow is removed."""
        # Step 1: Create first shadow
        p1 = StrategyProposal.model_validate(_proposal_data())
        r1 = materialize_shadow(
            p1, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r1.status is MaterializationStatus.CREATED

        # Step 2: Try a different proposal — should be BLOCKED
        p2 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-blocked-retry",
                changes={"minimum_top_probability": "0.44"},
            )
        )
        r2 = materialize_shadow(
            p2, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r2.status is MaterializationStatus.BLOCKED

        # Step 3: Remove the shadow from config (simulate promotion/retirement)
        import re as _re
        config_text = temp_config.read_text()
        blocks = list(_re.finditer(r"\n\[\[strategies\]\]", config_text))
        if blocks:
            last_start = blocks[-1].start()
            config_text = config_text[:last_start].rstrip() + "\n"
            temp_config.write_text(config_text)

        # Step 4: Retry p2 — should now succeed (not DUPLICATE)
        r3 = materialize_shadow(
            p2, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r3.status is MaterializationStatus.CREATED
        # #526: the retry re-derives the same next version the original
        # materialization used (config evolves past any frozen pin).
        assert r3.shadow_version == r1.shadow_version

    def test_invalid_receipt_does_not_block_retry(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A proposal that was once invalid doesn't block a valid retry."""
        # Create an invalid receipt (uses a different proposal_id)
        bad_proposal = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-invalid-attempt",
                changes={"max_loss_fraction": "1.5"},
            )
        )
        r1 = materialize_shadow(
            bad_proposal, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r1.status is MaterializationStatus.INVALID

        # Now retry with a different proposal (different proposal_id, valid params)
        good_proposal = StrategyProposal.model_validate(_proposal_data())
        r2 = materialize_shadow(
            good_proposal, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )
        assert r2.status is MaterializationStatus.CREATED

    def test_existing_fingerprints_excludes_blocked_and_invalid(
        self, tmp_path: Path
    ) -> None:
        """_existing_fingerprints only returns active_shadow fingerprints."""
        from trader.shadow_materializer import _existing_fingerprints

        receipts_dir = tmp_path / "receipts"
        receipts_dir.mkdir(parents=True)

        # Write receipts with different statuses
        for status, fp in [
            ("active_shadow", "fp_active_001"),
            ("blocked", "fp_blocked_002"),
            ("invalid", "fp_invalid_003"),
            ("prepared", "fp_prepared_004"),
        ]:
            path = receipts_dir / f"{fp}.json"
            path.write_text(json.dumps({"fingerprint": fp, "status": status}))

        result = _existing_fingerprints(receipts_dir)
        assert "fp_active_001" in result
        assert "fp_blocked_002" not in result
        assert "fp_invalid_003" not in result
        assert "fp_prepared_004" not in result


# ── R2 Gap 5: Inter-process concurrency test ────────────────────────────


def _worker_materialize(
    proposal_file: str, config_file: str,
    receipts: str, locks: str, result_queue: object,
) -> None:
    """Module-level worker for multiprocessing.spawn (must be picklable)."""
    import json as _json
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(PROJECT_ROOT))
    from trader.proposal import StrategyProposal as _SP
    from trader.shadow_materializer import materialize_shadow as _ms

    p = _SP.model_validate(_json.loads(_Path(proposal_file).read_text()))
    r = _ms(
        p, config_path=config_file,
        receipts_dir=_Path(receipts),
        lock_dir=_Path(locks),
    )
    result_queue.put(r.status.value)  # type: ignore[union-attr]


class TestR2Gap5ProcessLevelConcurrency:
    """Concurrency control via fcntl.flock requires multi-process testing."""

    def test_two_processes_dont_both_create_shadow(
        self, tmp_path: Path
    ) -> None:
        """Two independent processes materializing different proposals:
        only one should CREATED, the other should be BLOCKED."""
        import multiprocessing as mp

        # Copy config to shared temp location
        config_path = tmp_path / "config.toml"
        write_sanitized_config(config_path)
        receipts_dir = tmp_path / "receipts"
        lock_dir = tmp_path / "locks"

        # Write proposals to files
        prop1_path = tmp_path / "prop1.json"
        prop2_path = tmp_path / "prop2.json"
        prop1_path.write_text(json.dumps(_proposal_data(
            proposal_id="evo-proc-1",
            changes={"minimum_top_gap": "0.12"},
        )))
        prop2_path.write_text(json.dumps(_proposal_data(
            proposal_id="evo-proc-2",
            changes={"minimum_top_probability": "0.44"},
        )))

        ctx = mp.get_context("spawn")
        queue: mp.Queue = ctx.Queue()

        p1 = ctx.Process(
            target=_worker_materialize,
            args=(str(prop1_path), str(config_path),
                  str(receipts_dir), str(lock_dir), queue),
        )
        p2 = ctx.Process(
            target=_worker_materialize,
            args=(str(prop2_path), str(config_path),
                  str(receipts_dir), str(lock_dir), queue),
        )

        p1.start()
        p2.start()
        p1.join(timeout=30)
        p2.join(timeout=30)

        assert not p1.is_alive(), "process 1 did not finish"
        assert not p2.is_alive(), "process 2 did not finish"

        results = []
        while not queue.empty():
            results.append(queue.get())

        assert len(results) == 2, f"Expected 2 results, got {results}"
        assert "created" in results
        assert "blocked" in results

        # Verify only one shadow in config
        config = load_config(config_path)
        shadows = [
            d for d in config.strategies
            if d.key == "football_1x2_bounded_loss"
            and d.lifecycle is StrategyLifecycle.SHADOW
        ]
        assert len(shadows) == 1


# ── R2 Architecture: strategy_code_revision is generation-derived ────────


class TestR2ArchitectureCodeRevision:
    """strategy_code_revision should derive from implementation generation,
    not semantic version regex."""

    def test_shadow_version_revision_matches_engine_generation(self) -> None:
        """A shadow version's code revision should match its implementation
        generation's engine, not depend on the version string."""
        from trader.strategy_versions import _code_revision_for_generation

        # Build definitions with explicit implementation_generation
        def make_def(version: str) -> StrategyDefinitionConfig:
            return DEFAULT_STRATEGY_DEFINITION.model_copy(
                update={"version": version, "lifecycle": StrategyLifecycle.SHADOW}
            )

        rev_111 = strategy_code_revision(make_def("1.1.1"))
        rev_120 = strategy_code_revision(make_def("1.2.0"))
        rev_130 = strategy_code_revision(make_def("1.3.0"))
        rev_999 = strategy_code_revision(make_def("1.99.0"))

        assert rev_111 == rev_120 == rev_130 == rev_999

        # Should match the generation-based computation
        expected = _code_revision_for_generation(
            ImplementationGeneration.MARKET_CONSENSUS_V1_1
        )
        assert rev_120 == expected

    def test_unknown_version_raises_lookup_error(self) -> None:
        """A definition without implementation_generation and unknown version
        should raise LookupError."""
        defn = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="2.0.0",
            lifecycle=StrategyLifecycle.SHADOW,
            payload_schema_version=2,
            parameters=dict(DEFAULT_STRATEGY_DEFINITION.parameters),
            implementation_generation=None,
        )
        with pytest.raises(LookupError, match="unknown strategy version"):
            strategy_code_revision(defn)

    def test_legacy_key_returns_legacy_revision(self) -> None:
        """Legacy strategy key always returns the legacy revision."""
        from trader.strategy_versions import LEGACY_CODE_REVISION

        rev = strategy_code_revision(
            "football_1x2_coverage", "1.0.0"
        )
        assert rev == LEGACY_CODE_REVISION


# ── R3 Blocker 1: Dry-run strictly no side effects ─────────────────────


class TestR3DryRunNoSideEffects:
    """Dry-run must be strictly side-effect free.

    No receipts written, no config changes, no recovery mutations.
    """

    @staticmethod
    def _snapshot(config_path: Path, receipts_dir: Path) -> dict:
        """Capture byte-level state of config and receipts."""
        snap: dict[str, object] = {
            "config": config_path.read_bytes(),
            "receipts": {},
        }
        if receipts_dir.exists():
            for f in receipts_dir.glob("*.json"):
                snap["receipts"][f.name] = f.read_bytes()  # type: ignore
        return snap

    @staticmethod
    def _assert_unchanged(
        before: dict[str, object],
        config_path: Path,
        receipts_dir: Path,
    ) -> None:
        """Assert that config and receipts match the pre-state exactly."""
        assert config_path.read_bytes() == before["config"]
        current_files = {
            f.name for f in receipts_dir.glob("*.json")
        } if receipts_dir.exists() else set()
        before_files = set(before["receipts"].keys())  # type: ignore
        # No new files
        new_files = current_files - before_files
        assert not new_files, f"dry-run created new receipts: {new_files}"
        # No deleted files
        deleted = before_files - current_files
        assert not deleted, f"dry-run deleted receipts: {deleted}"
        # Existing files unchanged
        for name in before_files:
            assert (receipts_dir / name).read_bytes() == before["receipts"][name]  # type: ignore

    def test_dry_run_valid_no_side_effects(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A valid proposal in dry-run mode leaves config and receipts untouched."""
        proposal = StrategyProposal.model_validate(_proposal_data())
        before = self._snapshot(temp_config, temp_receipts_dir)

        result = materialize_shadow(
            proposal,
            config_path=temp_config,
            dry_run=True,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.CREATED
        assert result.shadow_version is not None

        self._assert_unchanged(before, temp_config, temp_receipts_dir)

    def test_dry_run_blocked_no_side_effects(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """A blocked proposal in dry-run mode writes no receipt."""
        # First create a shadow (real run)
        p1 = StrategyProposal.model_validate(_proposal_data())
        materialize_shadow(
            p1, config_path=temp_config,
            receipts_dir=temp_receipts_dir, lock_dir=temp_lock_dir,
        )

        # Now dry-run a second proposal that would be blocked
        p2 = StrategyProposal.model_validate(
            _proposal_data(
                proposal_id="evo-dry-blocked",
                changes={"minimum_top_probability": "0.44"},
            )
        )
        before = self._snapshot(temp_config, temp_receipts_dir)

        result = materialize_shadow(
            p2, config_path=temp_config,
            dry_run=True,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.BLOCKED

        self._assert_unchanged(before, temp_config, temp_receipts_dir)

    def test_dry_run_invalid_no_side_effects(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """An invalid proposal in dry-run mode writes no receipt."""
        proposal = StrategyProposal.model_validate(
            _proposal_data(changes={"max_loss_fraction": "1.5"})
        )
        before = self._snapshot(temp_config, temp_receipts_dir)

        result = materialize_shadow(
            proposal, config_path=temp_config,
            dry_run=True,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        assert result.status is MaterializationStatus.INVALID

        self._assert_unchanged(before, temp_config, temp_receipts_dir)

    def test_dry_run_with_existing_prepared_no_side_effects(
        self, temp_config: Path, temp_receipts_dir: Path, temp_lock_dir: Path
    ) -> None:
        """Dry-run must not modify or delete existing prepared receipts."""
        # Seed a fake prepared receipt
        temp_receipts_dir.mkdir(parents=True, exist_ok=True)
        fake_receipt = {
            "proposal_id": "evo-prepared-stale",
            "fingerprint": "deadbeef1234",
            "base_strategy": {
                "key": "football_1x2_bounded_loss",
                "version": "1.1.1",
                "lifecycle": "live",
            },
            "shadow_strategy": {
                "key": "football_1x2_bounded_loss",
                "version": "1.2.0",
                "lifecycle": "shadow",
            },
            "status": "prepared",
            "created_at": "2026-01-01T00:00:00Z",
        }
        fake_path = temp_receipts_dir / "deadbeef1234_2026-01-01T000000Z.json"
        fake_path.write_text(
            json.dumps(fake_receipt, indent=2, sort_keys=True) + "\n"
        )

        proposal = StrategyProposal.model_validate(_proposal_data())
        before = self._snapshot(temp_config, temp_receipts_dir)

        result = materialize_shadow(
            proposal, config_path=temp_config,
            dry_run=True,
            receipts_dir=temp_receipts_dir,
            lock_dir=temp_lock_dir,
        )
        # The dry-run should succeed (valid proposal)
        assert result.status is MaterializationStatus.CREATED

        self._assert_unchanged(before, temp_config, temp_receipts_dir)
        # Specifically, the prepared receipt must still be there and unchanged
        assert fake_path.exists()
        assert json.loads(fake_path.read_text())["status"] == "prepared"


# ── R3 Blocker 2: strategy_code_revision uses explicit generation ───────


class TestR3CodeRevisionExplicitGeneration:
    """strategy_code_revision must use explicit implementation_generation
    instead of broad version-regex matching."""

    def test_code_revision_uses_explicit_generation(self) -> None:
        """A definition with explicit implementation_generation uses that field."""
        # Create a definition with a custom generation
        defn = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="99.0.0",
            lifecycle=StrategyLifecycle.SHADOW,
            payload_schema_version=2,
            parameters=dict(DEFAULT_STRATEGY_DEFINITION.parameters),
            implementation_generation="bounded_loss_v1_0",
        )
        rev = strategy_code_revision(defn)
        # Should use BOUNDED_LOSS_V1_0 engine, not fail on version
        from trader.strategy_versions import BOUNDED_LOSS_V1_0_CODE_REVISION
        assert rev == BOUNDED_LOSS_V1_0_CODE_REVISION

    def test_code_revision_historical_fallback_still_works(self) -> None:
        """A historical definition (1.0.0) without explicit field still resolves."""
        defn = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.0.0",
            lifecycle=StrategyLifecycle.RETIRED,
            payload_schema_version=1,
            parameters={"max_loss_fraction": "0.20"},
            implementation_generation=None,
        )
        from trader.strategy_versions import BOUNDED_LOSS_V1_0_CODE_REVISION
        rev = strategy_code_revision(defn)
        assert rev == BOUNDED_LOSS_V1_0_CODE_REVISION

    def test_code_revision_new_version_without_explicit_field_fails_closed(
        self,
    ) -> None:
        """A new version (1.5.0) without explicit field must fail closed."""
        defn = StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.5.0",
            lifecycle=StrategyLifecycle.SHADOW,
            payload_schema_version=2,
            parameters=dict(DEFAULT_STRATEGY_DEFINITION.parameters),
            implementation_generation=None,
        )
        with pytest.raises(LookupError, match="unknown strategy version"):
            strategy_code_revision(defn)
