from datetime import UTC, datetime
from decimal import Decimal

import pytest

from trader.config import StrategyDefinitionConfig
from trader.models import (
    Confidence,
    FootballMarket,
    MarketConsistency,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyLifecycle,
    StrategyMode,
)
from trader.strategy_versions import (
    DEFAULT_STRATEGY_DEFINITION,
    build_versioned_candidate,
    canonical_parameters,
    decode_strategy_candidate,
    strategy_code_revision,
)


def test_registry_builds_bounded_loss_candidate_contract() -> None:
    candidate = build_versioned_candidate(
        DEFAULT_STRATEGY_DEFINITION,
        _market(),
        _assessment(),
        StrategyMode.CONSERVATIVE,
    )

    assert candidate.covered_outcomes == (Outcome.HOME,)
    assert candidate.excluded_outcome is None
    assert candidate.instrument_token_id == "home"
    assert candidate.max_loss_fraction == Decimal("0.20")


def test_registry_rejects_unknown_strategy_key() -> None:
    definition = StrategyDefinitionConfig(
        key="unknown",
        version="1.0.0",
        lifecycle=StrategyLifecycle.SHADOW,
        parameters={"balanced_single_threshold": "0.60"},
    )

    with pytest.raises(LookupError, match="unknown strategy key"):
        build_versioned_candidate(
            definition,
            _market(),
            _assessment(),
            StrategyMode.BALANCED,
        )


def test_registry_rejects_missing_required_parameter() -> None:
    definition = DEFAULT_STRATEGY_DEFINITION.model_copy(update={"parameters": {}})

    with pytest.raises(ValueError, match="max_loss_fraction"):
        build_versioned_candidate(
            definition,
            _market(),
            _assessment(),
            StrategyMode.BALANCED,
        )


def test_decoder_loads_version_one_candidate() -> None:
    expected = build_versioned_candidate(
        DEFAULT_STRATEGY_DEFINITION,
        _market(),
        _assessment(),
        StrategyMode.AGGRESSIVE,
    )

    actual = decode_strategy_candidate(expected.model_dump_json(), 1)

    assert actual == expected


def test_decoder_rejects_unknown_payload_schema() -> None:
    payload = StrategyCandidate(
        market_id="market-1",
        mode=StrategyMode.AGGRESSIVE,
        covered_outcomes=(Outcome.HOME,),
        instrument_token_id="home",
        side="BUY",
        limit_price=Decimal("0.50"),
        estimated_max_loss=Decimal("0.50"),
        rationale="test",
    ).model_dump_json()

    with pytest.raises(ValueError, match="unsupported strategy payload schema: 99"):
        decode_strategy_candidate(payload, 99)


def test_canonical_parameters_sorts_keys_and_stringifies_decimals() -> None:
    assert canonical_parameters(
        {"z": Decimal("0.10"), "balanced_single_threshold": "0.60"}
    ) == '{"balanced_single_threshold":"0.60","z":"0.10"}'


def test_strategy_code_revision_is_reproducible_and_nonempty() -> None:
    first = strategy_code_revision()
    second = strategy_code_revision()

    assert first == second
    assert first.startswith(("git:", "sha256:"))


def _market() -> FootballMarket:
    return FootballMarket(
        market_id="market-1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=datetime(2026, 8, 1, tzinfo=UTC),
        rules="90-minute result only",
        rules_verified=True,
        quotes=(
            OutcomeQuote(
                outcome=Outcome.HOME,
                token_id="home",
                no_token_id="no-home",
                best_bid=Decimal("0.50"),
                best_ask=Decimal("0.52"),
                no_ask=Decimal("0.50"),
            ),
            OutcomeQuote(
                outcome=Outcome.DRAW,
                token_id="draw",
                no_token_id="no-draw",
                best_bid=Decimal("0.28"),
                best_ask=Decimal("0.30"),
                no_ask=Decimal("0.72"),
            ),
            OutcomeQuote(
                outcome=Outcome.AWAY,
                token_id="away",
                no_token_id="no-away",
                best_bid=Decimal("0.18"),
                best_ask=Decimal("0.20"),
                no_ask=Decimal("0.82"),
            ),
        ),
    )


def _assessment() -> ResearchAssessment:
    return ResearchAssessment(
        market_id="market-1",
        researched_at=datetime(2026, 7, 31, tzinfo=UTC),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        contrary_case="Away transitions remain a threat.",
        summary="Home is ranked first.",
    )
