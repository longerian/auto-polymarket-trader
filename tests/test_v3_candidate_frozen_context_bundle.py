"""V3-09A7 tests: frozen-context evidence-bundle assessment.

Covers the full-bundle PARTIAL grade, each single-missing-family reason,
the empty-bundle NON_REPLAYABLE with all six requirement strings, type
errors, dataclass invariant rejections, and pinned-constant hygiene via
an AST source scan (never sys.modules).
"""

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.application.candidate_action_prompt_contract import (
    PromptBinding,
    PromptBindingStatus,
)
from trader.application.candidate_feature_snapshot_contract import (
    FeatureSnapshotContract,
)
from trader.application.candidate_frozen_context_bundle import (
    FROZEN_CONTEXT_BUNDLE_CONTRACT_VERSION,
    FROZEN_CONTEXT_BUNDLE_MISSING_REQUIREMENTS,
    REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,
    FrozenContextBundleAssessment,
    FrozenContextBundleGrade,
    FrozenContextEvidenceBundle,
    assess_frozen_context_bundle,
)
from trader.application.candidate_retrieval_evidence_contract import (
    RetrievalEvidenceContract,
)
from trader.application.candidate_session_delegation_contract import (
    SessionDelegationContract,
    verify_session_delegation_chain,
)
from trader.application.candidate_strategy_config_contract import (
    StrategyConfig,
    StrategyLifecycle,
    assess_strategy_config_compatibility,
)
from trader.decision_evidence_store import (
    FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS,
)

_MODULE = (
    Path(__file__).resolve().parent.parent
    / "trader"
    / "application"
    / "candidate_frozen_context_bundle.py"
)


def _prompt_binding():
    return PromptBinding(status=PromptBindingStatus.BOUND, reasons=())


def _snapshot():
    return FeatureSnapshotContract(
        market_id="mkt-1",
        captured_at="2026-12-12T08:00:00Z",
        fields=frozenset(
            {"schema_version", "market_id", "captured_at", "feature_values"}
        ),
        feature_values={"edge": 12},
    )


def _retrieval():
    contract = RetrievalEvidenceContract()
    contract.collect("document", datetime(2026, 12, 12, 8, 0, tzinfo=UTC), b"doc")
    return contract


def _strategy_family():
    config = StrategyConfig(
        contract_version=1,
        strategy_id="probe-v1",
        lifecycle=StrategyLifecycle.ACTIVE,
        parameters={"max_stake_cents": 100, "min_edge_basis_points": 5},
    )
    return config, assess_strategy_config_compatibility(config)


def _delegation():
    record = SessionDelegationContract(
        session_id="sess-1",
        delegated_at=datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
        model="model-a",
        fallback_chain=("model-b",),
    )
    return verify_session_delegation_chain((record,))


def _full_kwargs():
    config, verdict = _strategy_family()
    return {
        "prompt_binding": _prompt_binding(),
        "feature_snapshot": _snapshot(),
        "retrieval_evidence": _retrieval(),
        "strategy_config": config,
        "strategy_config_verdict": verdict,
        "session_delegation_assessment": _delegation(),
    }


def _bundle(**overrides):
    kwargs = _full_kwargs()
    kwargs.update(overrides)
    return FrozenContextEvidenceBundle(**kwargs)


def _empty_kwargs():
    return {
        "prompt_binding": None,
        "feature_snapshot": None,
        "retrieval_evidence": None,
        "strategy_config": None,
        "strategy_config_verdict": None,
        "session_delegation_assessment": None,
    }


def test_full_bundle_is_partial_with_only_completeness_reason():
    assessment = assess_frozen_context_bundle(_bundle())
    assert assessment.grade is FrozenContextBundleGrade.PARTIAL
    assert assessment.reasons == (REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,)


def test_empty_bundle_is_non_replayable_with_all_six_requirements():
    empty = FrozenContextEvidenceBundle(**_empty_kwargs())
    assessment = assess_frozen_context_bundle(empty)
    assert assessment.grade is FrozenContextBundleGrade.NON_REPLAYABLE
    assert assessment.reasons == FROZEN_CONTEXT_BUNDLE_MISSING_REQUIREMENTS
    assert len(assessment.reasons) == 6


@pytest.mark.parametrize(
    ("missing_field", "expected_reason"),
    [
        ("prompt_binding", "requested-effective model and fallback path"),
        ("session_delegation_assessment", "session and delegation evidence"),
        ("feature_snapshot", "feature snapshot at consumption"),
        ("retrieval_evidence", "retrieval and web evidence bytes"),
    ],
)
def test_each_single_missing_family_yields_its_exact_requirement(
    missing_field, expected_reason
):
    assessment = assess_frozen_context_bundle(_bundle(**{missing_field: None}))
    assert assessment.grade is FrozenContextBundleGrade.NON_REPLAYABLE
    assert assessment.reasons == (
        expected_reason,
        REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,
    )


def test_missing_strategy_family_yields_its_exact_requirement():
    assessment = assess_frozen_context_bundle(
        _bundle(strategy_config=None, strategy_config_verdict=None)
    )
    assert assessment.grade is FrozenContextBundleGrade.NON_REPLAYABLE
    assert assessment.reasons == (
        "strategy configuration when the research consumes one",
        REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,
    )


def test_bundle_rejects_wrong_artifact_types():
    with pytest.raises(ValueError):
        FrozenContextEvidenceBundle(
            **{**_empty_kwargs(), "prompt_binding": "not-a-binding"}
        )
    with pytest.raises(ValueError):
        FrozenContextEvidenceBundle(**{**_empty_kwargs(), "feature_snapshot": object()})


def test_bundle_rejects_half_present_strategy_family():
    config, _verdict = _strategy_family()
    with pytest.raises(ValueError):
        FrozenContextEvidenceBundle(**{**_empty_kwargs(), "strategy_config": config})


def test_assess_rejects_non_bundle_input_and_bad_assessment_shapes():
    with pytest.raises(ValueError):
        assess_frozen_context_bundle("not-a-bundle")
    with pytest.raises(ValueError):
        FrozenContextBundleAssessment(
            grade=object(),  # type: ignore[arg-type]
            reasons=(REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,),
        )
    with pytest.raises(ValueError):
        FrozenContextBundleAssessment(
            grade=FrozenContextBundleGrade.PARTIAL, reasons=()
        )
    with pytest.raises(ValueError):
        FrozenContextBundleAssessment(
            grade=FrozenContextBundleGrade.NON_REPLAYABLE,
            reasons=(REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,),
        )


def test_bundle_is_frozen_and_pinned_version_is_one():
    bundle = _bundle()
    with pytest.raises(AttributeError):
        bundle.prompt_binding = None  # type: ignore[misc]
    with pytest.raises((TypeError, AttributeError)):
        bundle.unexpected = True  # type: ignore[attr-defined]
    assert FROZEN_CONTEXT_BUNDLE_CONTRACT_VERSION == 1


def test_pinned_constant_hygiene_via_ast_source_scan():
    source = _MODULE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "trader.decision_evidence_store"
        if isinstance(node, ast.ImportFrom):
            assert node.module != "trader.decision_evidence_store"
    assert (
        FROZEN_CONTEXT_BUNDLE_MISSING_REQUIREMENTS
        == FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS
    )
