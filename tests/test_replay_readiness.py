# Regression tests for the replay readiness SSOT (issue #236 PR-A §四
# + PR #237 review P1-3 binding semantics).

import pytest

from trader.replay.readiness import (
    ASSEMBLED_SIZING_RISK_IDENTITY,
    ASSEMBLED_STRATEGY_IDENTITY,
    EVIDENCE_BINDING_FAILED,
    FEATURE_SNAPSHOT_BUILD_FAILED,
    FEATURE_SNAPSHOT_UNVERIFIABLE,
    HASH_MISMATCH,
    MARKET_SNAPSHOT_MISMATCH,
    MISSING_COUNTERFACTUAL_ROWS,
    MISSING_ENVELOPE,
    MISSING_FEATURE_SNAPSHOT,
    MISSING_MARKET_SNAPSHOT,
    MISSING_MODEL_PROVENANCE,
    MISSING_PROMPT_BYTES,
    MISSING_RETRIEVAL_CONTENT,
    MISSING_SIZING_RISK_IDENTITY,
    MISSING_STRATEGY_IDENTITY,
    MISSING_V2_LEDGER,
    PRE_ISSUE104_LINEAGE_GAP,
    PROMPT_HASH_UNVERIFIABLE,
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
        market_snapshot_valid=True,
        has_strategy_identity=True,
        has_sizing_risk_identity=True,
        has_model_provenance=True,
        prompt_hash_verified=True,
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


def test_missing_counterfactual_rows_downgrades_to_partial_with_code():
    result = classify_lineage(_full_strategy(has_counterfactual_rows=False))
    assert result.level is ReadinessLevel.PARTIAL
    assert MISSING_COUNTERFACTUAL_ROWS in result.reasons


def test_wrong_market_snapshot_is_non_replayable():
    result = classify_lineage(
        _full_strategy(has_prompt_bytes=True, has_envelope=True,
                       has_feature_snapshot=True, has_retrieval_content=True,
                       market_snapshot_valid=False)
    )
    assert result.level is ReadinessLevel.NON_REPLAYABLE
    assert MARKET_SNAPSHOT_MISMATCH in result.reasons


def test_missing_strategy_identity_blocks_full_strategy():
    result = classify_lineage(_full_strategy(has_strategy_identity=False))
    assert result.level is ReadinessLevel.PARTIAL
    assert MISSING_STRATEGY_IDENTITY in result.reasons


def test_missing_sizing_risk_identity_blocks_full_strategy():
    result = classify_lineage(_full_strategy(has_sizing_risk_identity=False))
    assert result.level is ReadinessLevel.PARTIAL
    assert MISSING_SIZING_RISK_IDENTITY in result.reasons


def test_unverifiable_prompt_hash_blocks_research_replay_only():
    result = classify_lineage(_full_strategy(prompt_hash_verified=None))
    assert result.level is ReadinessLevel.FULL_STRATEGY_REPLAY
    assert PROMPT_HASH_UNVERIFIABLE in result.reasons


def test_evidence_binding_failure_is_non_replayable():
    result = classify_lineage(_full_strategy(evidence_binding_ok=False))
    assert result.level is ReadinessLevel.NON_REPLAYABLE
    assert EVIDENCE_BINDING_FAILED in result.reasons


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


def test_reason_code_universe_matches_issue_236_and_review():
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
        # PR #237 review additions
        MISSING_COUNTERFACTUAL_ROWS,
        MARKET_SNAPSHOT_MISMATCH,
        MISSING_STRATEGY_IDENTITY,
        MISSING_SIZING_RISK_IDENTITY,
        PROMPT_HASH_UNVERIFIABLE,
        EVIDENCE_BINDING_FAILED,
        # third-round re-review addition (P1/P2)
        FEATURE_SNAPSHOT_UNVERIFIABLE,
        # #249 R1 P0-2: assembled (hand-built, pre-gate) strategy
        # roles never count as FULL
        ASSEMBLED_STRATEGY_IDENTITY,
        ASSEMBLED_SIZING_RISK_IDENTITY,
    }


def test_classification_rejects_unknown_reason_code():
    from trader.replay.readiness import ReadinessClassification

    with pytest.raises(ValueError, match="unknown reason codes"):
        ReadinessClassification(
            level=ReadinessLevel.PARTIAL, reasons=("made_up_code",)
        )
