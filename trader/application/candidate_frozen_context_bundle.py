"""V3-09A7 frozen-context evidence-bundle assessment for candidate research.

A narrow additive FOUNDATION module: one typed
``FrozenContextEvidenceBundle`` (frozen slots) holding the five optional
V3-09A6 fact-family artifacts of the candidate-action research profile --
the prompt binding, the feature snapshot contract, the retrieval evidence
contract, the strategy config plus its compatibility verdict, and the
session delegation chain assessment -- plus one pure aggregation function
``assess_frozen_context_bundle`` returning a typed
``FrozenContextBundleAssessment`` whose grade is PARTIAL or NON_REPLAYABLE
(contract version 1 has no FULL) and whose reasons are exactly the V3-09A2
``FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS`` strings that remain
unsatisfied given which artifact families are present.

Family-to-requirement mapping (fixed, versioned by
``FROZEN_CONTEXT_BUNDLE_CONTRACT_VERSION``):

* prompt binding -> "requested-effective model and fallback path" (the
  bound prompt is where the requested-effective model and its fallback
  path are recorded for the decision)
* session delegation chain assessment -> "session and delegation evidence"
* feature snapshot contract -> "feature snapshot at consumption"
* retrieval evidence contract -> "retrieval and web evidence bytes"
* strategy config plus verdict -> "strategy configuration when the
  research consumes one"
* "proof that bound bytes are the complete producer-visible context" is
  satisfied by no artifact family: it remains on every assessment,
  including a fully populated bundle, which is therefore PARTIAL and
  never FULL.

Fail-closed: a missing artifact family contributes its requirement
string; artifact type errors raise ``ValueError`` before any assessment;
reasons are fixed texts that never echo bytes, digests, ids, or inputs.
Pure in-memory aggregation of caller-supplied typed artifacts: this
module performs no store I/O, no sealing, no verification of provenance,
imports no V2 production path, and writes nothing.

Disposition: FOUNDATION.
"""

from dataclasses import dataclass
from enum import StrEnum

from trader.application.candidate_action_prompt_contract import PromptBinding
from trader.application.candidate_feature_snapshot_contract import (
    FeatureSnapshotContract,
)
from trader.application.candidate_retrieval_evidence_contract import (
    RetrievalEvidenceContract,
)
from trader.application.candidate_session_delegation_contract import (
    SessionDelegationChainAssessment,
)
from trader.application.candidate_strategy_config_contract import (
    StrategyConfig,
    StrategyConfigCompatibilityVerdict,
)

#: The pinned bundle contract version. Advancing it is a deliberate
#: reviewed act; no other version is ever accepted.
FROZEN_CONTEXT_BUNDLE_CONTRACT_VERSION = 1

#: The exact V3-09A2 store vocabulary strings, reproduced verbatim from
#: ``trader.decision_evidence_store.FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS``
#: so this module stays free of any store import. The companion test pins
#: the equality and AST-scans this module's source to keep it that way.
FROZEN_CONTEXT_BUNDLE_MISSING_REQUIREMENTS: tuple[str, ...] = (
    "requested-effective model and fallback path",
    "session and delegation evidence",
    "feature snapshot at consumption",
    "retrieval and web evidence bytes",
    "strategy configuration when the research consumes one",
    "proof that bound bytes are the complete producer-visible context",
)

#: The one requirement no v1 artifact family can satisfy; it is present
#: on every assessment, so a fully populated bundle grades PARTIAL.
REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN = (
    "proof that bound bytes are the complete producer-visible context"
)

#: Requirement satisfied by the prompt binding family.
REASON_REQUESTED_MODEL_AND_FALLBACK = "requested-effective model and fallback path"

#: Requirement satisfied by the session delegation family.
REASON_SESSION_AND_DELEGATION = "session and delegation evidence"

#: Requirement satisfied by the feature snapshot family.
REASON_FEATURE_SNAPSHOT = "feature snapshot at consumption"

#: Requirement satisfied by the retrieval evidence family.
REASON_RETRIEVAL_AND_WEB_BYTES = "retrieval and web evidence bytes"

#: Requirement satisfied by the strategy config family.
REASON_STRATEGY_CONFIGURATION = "strategy configuration when the research consumes one"


def _reject(message: str) -> None:
    raise ValueError(message)


class FrozenContextBundleGrade(StrEnum):
    """The bundle assessment grade vocabulary; v1 has no FULL."""

    PARTIAL = "partial"
    NON_REPLAYABLE = "non_replayable"


@dataclass(frozen=True, slots=True)
class FrozenContextEvidenceBundle:
    """The five optional candidate-research fact artifacts in one bundle.

    Every field is either ``None`` (that fact family is absent) or an
    instance of exactly the pinned contract type; wrong types raise
    ``ValueError`` in ``__post_init__`` before any assessment. The
    strategy family carries the config and its verdict together: both
    present or both absent. Pure in-memory typed holder: nothing here
    seals, stores, reads, or authenticates any artifact.
    """

    prompt_binding: PromptBinding | None
    feature_snapshot: FeatureSnapshotContract | None
    retrieval_evidence: RetrievalEvidenceContract | None
    strategy_config: StrategyConfig | None
    strategy_config_verdict: StrategyConfigCompatibilityVerdict | None
    session_delegation_assessment: SessionDelegationChainAssessment | None

    def __post_init__(self) -> None:
        for name, value, expected in (
            ("prompt_binding", self.prompt_binding, PromptBinding),
            ("feature_snapshot", self.feature_snapshot, FeatureSnapshotContract),
            (
                "retrieval_evidence",
                self.retrieval_evidence,
                RetrievalEvidenceContract,
            ),
            ("strategy_config", self.strategy_config, StrategyConfig),
            (
                "strategy_config_verdict",
                self.strategy_config_verdict,
                StrategyConfigCompatibilityVerdict,
            ),
            (
                "session_delegation_assessment",
                self.session_delegation_assessment,
                SessionDelegationChainAssessment,
            ),
        ):
            if value is not None and type(value) is not expected:
                _reject(f"{name} must be None or an exact {expected.__name__}")
        if (self.strategy_config is None) != (self.strategy_config_verdict is None):
            _reject("strategy config and strategy config verdict are present together")


@dataclass(frozen=True, slots=True)
class FrozenContextBundleAssessment:
    """The typed outcome of aggregating one bundle's fact families.

    ``grade`` is PARTIAL when only the unsatisfiable completeness
    requirement remains, NON_REPLAYABLE when any fact family is
    missing. ``reasons`` are fixed texts only, drawn exactly from the
    store's frozen-context requirement vocabulary; no reason ever
    echoes bytes, digests, ids, or inputs. v1 has no FULL grade.
    """

    grade: FrozenContextBundleGrade
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.grade) is not FrozenContextBundleGrade:
            _reject("grade must be a FrozenContextBundleGrade member")
        if type(self.reasons) is not tuple:
            _reject("reasons must be a tuple of fixed texts")
        for reason in self.reasons:
            if type(reason) is not str or not reason:
                _reject("reasons must be non-empty fixed texts")
        if not self.reasons:
            _reject("an assessment carries at least the completeness reason")
        if self.grade is FrozenContextBundleGrade.NON_REPLAYABLE and (
            self.reasons == (REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,)
        ):
            _reject("only the completeness reason cannot be non-replayable")


def assess_frozen_context_bundle(
    bundle: FrozenContextEvidenceBundle,
) -> FrozenContextBundleAssessment:
    """Aggregate one bundle's fact families into one typed assessment.

    Pure function over caller-supplied typed artifacts: it authenticates
    nothing, performs no store I/O, and never parses artifact bytes. A
    missing family contributes exactly its pinned requirement string;
    the completeness requirement is always present; a bundle missing no
    family is PARTIAL, any missing family is NON_REPLAYABLE. Reasons
    appear in the pinned store vocabulary order and never echo bytes or
    ids. Wrong input types raise ``ValueError`` before any assessment.
    """

    if type(bundle) is not FrozenContextEvidenceBundle:
        _reject("bundle must be a FrozenContextEvidenceBundle")
    present: dict[str, bool] = {
        REASON_REQUESTED_MODEL_AND_FALLBACK: bundle.prompt_binding is not None,
        REASON_SESSION_AND_DELEGATION: (
            bundle.session_delegation_assessment is not None
        ),
        REASON_FEATURE_SNAPSHOT: bundle.feature_snapshot is not None,
        REASON_RETRIEVAL_AND_WEB_BYTES: bundle.retrieval_evidence is not None,
        REASON_STRATEGY_CONFIGURATION: bundle.strategy_config is not None,
        REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN: False,
    }
    reasons = tuple(
        requirement
        for requirement in FROZEN_CONTEXT_BUNDLE_MISSING_REQUIREMENTS
        if not present[requirement]
    )
    grade = (
        FrozenContextBundleGrade.PARTIAL
        if reasons == (REASON_COMPLETE_PRODUCER_CONTEXT_UNPROVEN,)
        else FrozenContextBundleGrade.NON_REPLAYABLE
    )
    return FrozenContextBundleAssessment(grade=grade, reasons=reasons)
