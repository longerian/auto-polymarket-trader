# Regression tests for the replay readiness SSOT (issue #236 PR-A §四).

import pytest

from trader.replay.readiness import (
    FEATURE_SNAPSHOT_BUILD_FAILED,
    HASH_MISMATCH,
    MISSING_ENVELOPE,
    MISSING_FEATURE_SNAPSHOT,
    MISSING_MARKET_SNAPSHOT,
    MISSING_MODEL_PROVENANCE,
    MISSING_PROMPT_BYTES,
    MISSING_RETRIEVAL_CONTENT,
    MISSING_V2_LEDGER,
    PRE_ISSUE104_LINEAGE_GAP,
    REASON_CODES,
    SETTLEMENT_LABEL_LEAKAGE_RISK,
    LineageFacts,
    ReadinessLevel,
    classify_lineage,
)


def _full_strategy(**overrides):
    facts = dict(
        has_forecast_row=True,
        has_counterfactual_rows=True,
        has_market_snapshot=True,
        has_model_provenance=True,
        # research-only inputs absent
        has_prompt_bytes=False,
        has_envelope=False,
        has_feature_snapshot=False,
        has_retrieval_content=False,
    )
    facts.update(overrides)
    return LineageFacts(**facts)


def test_full_research_replay_when_everything_frozen():
    result = classify_lineage(
        _full_strategy(
            has_prompt_bytes=True,
            has_envelope=True,
            has_feature_snapshot=True,
            has_retrieval_content=True,
        )
    )
    assert result.level is ReadinessLevel.FULL_RESEARCH_REPLAY
    assert result.reasons == ()


def test_full_strategy_replay_when_research_inputs_missing():
    result = classify_lineage(_full_strategy())
    assert result.level is ReadinessLevel.FULL_STRATEGY_REPLAY
    assert set(result.reasons) == {
        MISSING_ENVELOPE,
        MISSING_FEATURE_SNAPSHOT,
        MISSING_PROMPT_BYTES,
        MISSING_RETRIEVAL_CONTENT,
    }


def test_missing_counterfactual_downgrades_to_partial():
    result = classify_lineage(_full_strategy(has_counterfactual_rows=False))
    assert result.level is ReadinessLevel.PARTIAL


@pytest.mark.parametrize(
    "override,code",
    [
        ({"has_forecast_row": False}, MISSING_V2_LEDGER),
        ({"has_market_snapshot": False}, MISSING_MARKET_SNAPSHOT),
        ({"hash_mismatch": True}, HASH_MISMATCH),
        ({"pre_issue104_lineage_gap": True}, PRE_ISSUE104_LINEAGE_GAP),
    ],
)
def test_core_gaps_are_non_replayable(override, code):
    result = classify_lineage(
        _full_strategy(
            has_prompt_bytes=True,
            has_envelope=True,
            has_feature_snapshot=True,
            has_retrieval_content=True,
            **override,
        )
    )
    assert result.level is ReadinessLevel.NON_REPLAYABLE
    assert code in result.reasons


def test_settlement_leakage_risk_caps_at_partial():
    result = classify_lineage(
        _full_strategy(
            has_prompt_bytes=True,
            has_envelope=True,
            has_feature_snapshot=True,
            has_retrieval_content=True,
            settlement_label_leakage_risk=True,
        )
    )
    assert result.level is ReadinessLevel.PARTIAL
    assert SETTLEMENT_LABEL_LEAKAGE_RISK in result.reasons


def test_feature_snapshot_build_failed_beats_missing():
    result = classify_lineage(
        _full_strategy(
            has_prompt_bytes=True,
            has_envelope=True,
            has_feature_snapshot=True,
            has_retrieval_content=True,
            feature_snapshot_build_failed=True,
        )
    )
    assert result.level is ReadinessLevel.FULL_STRATEGY_REPLAY
    assert FEATURE_SNAPSHOT_BUILD_FAILED in result.reasons
    assert MISSING_FEATURE_SNAPSHOT not in result.reasons


def test_missing_model_provenance_blocks_research_replay_only():
    result = classify_lineage(
        _full_strategy(
            has_prompt_bytes=True,
            has_envelope=True,
            has_feature_snapshot=True,
            has_retrieval_content=True,
            has_model_provenance=False,
        )
    )
    assert result.level is ReadinessLevel.FULL_STRATEGY_REPLAY
    assert MISSING_MODEL_PROVENANCE in result.reasons


def test_reason_code_universe_matches_issue_236():
    assert REASON_CODES == {
        MISSING_MARKET_SNAPSHOT,
        MISSING_V2_LEDGER,
        MISSING_PROMPT_BYTES,
        MISSING_ENVELOPE,
        MISSING_FEATURE_SNAPSHOT,
        FEATURE_SNAPSHOT_BUILD_FAILED,
        MISSING_RETRIEVAL_CONTENT,
        MISSING_MODEL_PROVENANCE,
        PRE_ISSUE104_LINEAGE_GAP,
        HASH_MISMATCH,
        SETTLEMENT_LABEL_LEAKAGE_RISK,
    }


def test_classification_rejects_unknown_reason_code():
    from trader.replay.readiness import ReadinessClassification

    with pytest.raises(ValueError, match="unknown reason codes"):
        ReadinessClassification(
            level=ReadinessLevel.PARTIAL, reasons=("made_up_code",)
        )
