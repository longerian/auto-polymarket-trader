"""Pure candidate required-action projection for the isolated V3 domain.

The projection maps one candidate-scoped aggregate state onto the exact V2
``required_action`` vocabulary. It is read-only and candidate-local: the only
input is the ``Candidate`` itself, so workflow/sibling state, clocks, the
filesystem, the database, config, and services cannot influence the result.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from trader.domain.candidate import Candidate, CandidateState


class CandidateRequiredAction(StrEnum):
    """Candidate-local next action, using the exact V2 vocabulary."""

    RESEARCH_T24 = "research_t24"
    WAIT_T2 = "wait_t2"
    RESEARCH_T2 = "research_t2"
    APPROVE_TRADE = "approve_trade"
    INVESTIGATE = "investigate"
    NONE = "none"


# Immutable by construction so runtime code cannot rewrite domain
# next-action truth through the mapping.
CANDIDATE_REQUIRED_ACTIONS: Mapping[CandidateState, CandidateRequiredAction] = (
    MappingProxyType(
        {
            CandidateState.DISCOVERED: CandidateRequiredAction.RESEARCH_T24,
            CandidateState.T24_RESEARCH_PENDING: CandidateRequiredAction.RESEARCH_T24,
            # Compat entry: T24_RESEARCH_VALID re-runs the T24 command so
            # deterministic finalization can continue; it must not imply that more
            # research evidence is fabricated.
            CandidateState.T24_RESEARCH_VALID: CandidateRequiredAction.RESEARCH_T24,
            CandidateState.T24_FINALIZED: CandidateRequiredAction.WAIT_T2,
            CandidateState.T2_SCHEDULED: CandidateRequiredAction.WAIT_T2,
            CandidateState.T2_RESEARCH_PENDING: CandidateRequiredAction.RESEARCH_T2,
            # Compat entry: T2_FINALIZED re-runs the T2 command so deterministic
            # preflight/eligibility can continue; it never approves early.
            CandidateState.T2_FINALIZED: CandidateRequiredAction.RESEARCH_T2,
            CandidateState.NO_TRADE: CandidateRequiredAction.NONE,
            CandidateState.TRADE_ELIGIBLE: CandidateRequiredAction.APPROVE_TRADE,
            CandidateState.EXECUTION_PENDING: CandidateRequiredAction.NONE,
            CandidateState.EXECUTED: CandidateRequiredAction.NONE,
            CandidateState.REJECTED: CandidateRequiredAction.NONE,
            CandidateState.REMOTE_UNKNOWN: CandidateRequiredAction.INVESTIGATE,
            CandidateState.SETTLED: CandidateRequiredAction.NONE,
            CandidateState.REVIEWED: CandidateRequiredAction.NONE,
        }
    )
)


def project_candidate_required_action(
    candidate: Candidate,
) -> CandidateRequiredAction:
    """Project one candidate's current state onto its required action.

    The mapping is the exhaustive state-keyed table above, so only
    ``TRADE_ELIGIBLE`` can project ``approve_trade`` and ``NO_TRADE`` stays
    ``none`` even when an unrelated sibling is trade-eligible. Non-Candidate
    input, including duck-typed V2 workflow rows, fails closed with
    ``TypeError`` instead of being projected.
    """

    if not isinstance(candidate, Candidate):
        raise TypeError(
            "project_candidate_required_action requires a trader.domain "
            f"Candidate, got {type(candidate).__name__}"
        )
    return CANDIDATE_REQUIRED_ACTIONS[candidate.state]


assert set(CANDIDATE_REQUIRED_ACTIONS) == set(CandidateState)
