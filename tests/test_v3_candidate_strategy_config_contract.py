"""V3-09A6: strategy config contract tests.

Synthetic in-memory coverage: canonical round-trip through the strict
byte decode; each strict-decode failure kind (duplicate keys, non-UTF-8
bytes, surrogate identity, drifted schema version, open field set);
the first-class RETIRED incompatibility verdict derived from the config
alone; dataclass invariant rejections; and pinned-vocabulary hygiene.
"""

import json

import pytest

from trader.application.candidate_strategy_config_contract import (
    REASON_RETIRED,
    REASON_SCHEMA_VERSION,
    SELECTABLE_LIFECYCLES,
    STRATEGY_CONFIG_CONTRACT_VERSION,
    StrategyConfig,
    StrategyConfigCompatibility,
    StrategyConfigCompatibilityVerdict,
    StrategyLifecycle,
    assess_strategy_config_compatibility,
    decode_strategy_config,
    render_strategy_config,
)

VALID_DOCUMENT = {
    "contract_version": STRATEGY_CONFIG_CONTRACT_VERSION,
    "strategy_id": "strategy-09a6",
    "lifecycle": "active",
    "parameters": {"max_stake_cents": 100, "min_edge_basis_points": 25},
}


def _config(lifecycle: StrategyLifecycle = StrategyLifecycle.ACTIVE) -> StrategyConfig:
    return StrategyConfig(
        contract_version=STRATEGY_CONFIG_CONTRACT_VERSION,
        strategy_id="strategy-09a6",
        lifecycle=lifecycle,
        parameters={"max_stake_cents": 100, "min_edge_basis_points": 25},
    )


def _payload(document: dict) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def test_canonical_round_trip() -> None:
    payload = render_strategy_config(_config())
    assert payload == render_strategy_config(decode_strategy_config(payload))


def test_strict_decode_rejects_duplicate_keys() -> None:
    payload = (
        b'{"contract_version":1,"contract_version":1,'
        b'"lifecycle":"active","parameters":{"max_stake_cents":1,'
        b'"min_edge_basis_points":1},"strategy_id":"s"}'
    )
    with pytest.raises(ValueError):
        decode_strategy_config(payload)


def test_strict_decode_rejects_non_utf8_bytes() -> None:
    payload = render_strategy_config(_config())[:-1] + b"\xff"
    with pytest.raises(ValueError):
        decode_strategy_config(payload)


def test_strict_decode_rejects_surrogate_identity() -> None:
    payload = (
        b'{"contract_version":1,"lifecycle":"active","parameters":'
        b'{"max_stake_cents":1,"min_edge_basis_points":1},'
        b'"strategy_id":"s\ud800"}'
    )
    with pytest.raises(ValueError):
        decode_strategy_config(payload)


def test_strict_decode_rejects_open_field_set() -> None:
    document = dict(VALID_DOCUMENT)
    document["future_field"] = "injected"
    with pytest.raises(ValueError):
        decode_strategy_config(_payload(document))


def test_strict_decode_rejects_drifted_schema_version() -> None:
    document = dict(VALID_DOCUMENT)
    document["contract_version"] = STRATEGY_CONFIG_CONTRACT_VERSION + 1
    with pytest.raises(ValueError):
        decode_strategy_config(_payload(document))


def test_retired_lifecycle_is_first_class_incompatible() -> None:
    verdict = assess_strategy_config_compatibility(_config(StrategyLifecycle.RETIRED))
    assert verdict.verdict is StrategyConfigCompatibility.INCOMPATIBLE
    assert verdict.reasons == (REASON_RETIRED,)


def test_active_and_shadow_are_compatible() -> None:
    for lifecycle in SELECTABLE_LIFECYCLES:
        verdict = assess_strategy_config_compatibility(_config(lifecycle))
        assert verdict.verdict is StrategyConfigCompatibility.COMPATIBLE
        assert verdict.reasons == ()


def test_config_dataclass_rejects_contradictions() -> None:
    parameters = {"max_stake_cents": 1, "min_edge_basis_points": 1}
    with pytest.raises(ValueError):
        StrategyConfig(
            contract_version=STRATEGY_CONFIG_CONTRACT_VERSION + 1,
            strategy_id="s",
            lifecycle=StrategyLifecycle.ACTIVE,
            parameters=dict(parameters),
        )
    with pytest.raises(ValueError):
        StrategyConfig(
            contract_version=STRATEGY_CONFIG_CONTRACT_VERSION,
            strategy_id="",
            lifecycle=StrategyLifecycle.ACTIVE,
            parameters=dict(parameters),
        )
    with pytest.raises(ValueError):
        StrategyConfig(
            contract_version=STRATEGY_CONFIG_CONTRACT_VERSION,
            strategy_id="s",
            lifecycle="active",  # type: ignore[arg-type]
            parameters=dict(parameters),
        )
    with pytest.raises(ValueError):
        StrategyConfig(
            contract_version=STRATEGY_CONFIG_CONTRACT_VERSION,
            strategy_id="s",
            lifecycle=StrategyLifecycle.ACTIVE,
            parameters={"max_stake_cents": -1, "min_edge_basis_points": 1},
        )


def test_verdict_dataclass_rejects_contradictions() -> None:
    with pytest.raises(ValueError):
        StrategyConfigCompatibilityVerdict(
            verdict=StrategyConfigCompatibility.COMPATIBLE, reasons=("r",)
        )
    with pytest.raises(ValueError):
        StrategyConfigCompatibilityVerdict(
            verdict=StrategyConfigCompatibility.INCOMPATIBLE, reasons=()
        )


def test_pinned_vocabulary_hygiene() -> None:
    assert STRATEGY_CONFIG_CONTRACT_VERSION == 1
    assert {member.value for member in StrategyLifecycle} == {
        "active",
        "shadow",
        "retired",
    }
    assert StrategyLifecycle.RETIRED not in SELECTABLE_LIFECYCLES
    assert SELECTABLE_LIFECYCLES == frozenset(
        {StrategyLifecycle.ACTIVE, StrategyLifecycle.SHADOW}
    )
    assert REASON_SCHEMA_VERSION and REASON_RETIRED
