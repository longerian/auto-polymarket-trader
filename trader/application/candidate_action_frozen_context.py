"""V3-09A5 frozen-context research readiness for candidate-action records.

A narrow additive adapter over the V3-09A2 store: one offline assessment of
whether a verified candidate-action evidence record could support
frozen-context research replay. It performs exactly one verified read
through the 09A2 reader and derives the frozen-context grade from that same
envelope through 09A2's own classifier, plus one candidate-action-specific
fact: whether the record's sealed content profile is the pre-match
candidate-action profile (CONFIGURATION/SCHEMA/PRODUCER_OUTPUT, no PROMPT),
which by 09A2's own classifier can never grade above NON_REPLAYABLE in
frozen-context mode. The adapter never mutates the store, never re-seals,
and never widens a contract; every failure is one typed fixed-text verdict.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from trader.decision_evidence import DecisionEvidenceRole
from trader.decision_evidence_store import (
    DecisionEvidenceReference,
    DecisionEvidenceStoreError,
    DecisionEvidenceStoreReader,
    ReplayMode,
    ReplayReadiness,
    _classify_replay_readiness,
)

#: The candidate-action content profile: exactly the roles the V3-09A3
#: capture seals. A record carrying exactly this profile lacks the PROMPT
#: role that frozen-context research mode requires.
CANDIDATE_ACTION_PROFILE_ROLES: frozenset[DecisionEvidenceRole] = frozenset(
    {
        DecisionEvidenceRole.CONFIGURATION,
        DecisionEvidenceRole.SCHEMA,
        DecisionEvidenceRole.PRODUCER_OUTPUT,
    }
)

#: Fixed-text reason when the record's profile is the candidate-action one.
REASON_PROFILE_LACKS_PROMPT = "candidate-action content profile carries no prompt role"

#: Fixed-text reason when verification fails; echoes no bytes or paths.
REASON_VERIFICATION_FAILED = "verified persisted record is required"


class FrozenContextAssessmentStatus(StrEnum):
    """One typed verdict; never a store grade itself."""

    ASSESSED = "assessed"
    UNVERIFIABLE = "unverifiable"


@dataclass(frozen=True, slots=True)
class FrozenContextAssessment:
    """The outcome of one offline frozen-context readiness assessment.

    `readiness` is exactly the independently derived 09A2 assessment of the
    same verified record in FROZEN_CONTEXT_RESEARCH mode — never a stored or
    producer-supplied grade. `profile_is_candidate_action` is the one
    derived fact this adapter adds: the sealed roles equal the V3-09A3
    candidate-action profile. `reasons` are fixed texts only.
    """

    status: FrozenContextAssessmentStatus
    readiness: ReplayReadiness | None
    profile_is_candidate_action: bool
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.status) is not FrozenContextAssessmentStatus:
            raise ValueError("status must be a FrozenContextAssessmentStatus member")
        if type(self.profile_is_candidate_action) is not bool:
            raise ValueError("profile_is_candidate_action must be a bool")
        if (self.status is FrozenContextAssessmentStatus.ASSESSED) != (
            self.readiness is not None
        ):
            raise ValueError("an assessed verdict carries exactly one readiness")
        if self.status is FrozenContextAssessmentStatus.ASSESSED and not self.reasons:
            raise ValueError("an assessed verdict carries at least one reason")
        if self.status is FrozenContextAssessmentStatus.UNVERIFIABLE and (
            self.readiness is not None or not self.reasons
        ):
            raise ValueError("an unverifiable verdict carries no readiness and reasons")


def assess_candidate_action_frozen_context(
    reference: DecisionEvidenceReference,
    root: Path,
) -> FrozenContextAssessment:
    """Assess one externally referenced record for research replay.

    Read-only: exactly one verified read through one internally
    constructed 09A2 reader over the caller's explicit root, with the
    grade derived from that same verified envelope through 09A2's own
    classifier (the narrow internal reuse of
    ``_classify_replay_readiness``, mirroring V3-09A3; no public bypass,
    no edits in place). A record whose sealed profile is the
    candidate-action profile is reported as such — the PROMPT role is
    the known, recorded gap — without changing the derived verdict. Raw
    ``OSError``/``ValueError`` from the reader or root are equally safe
    typed unverifiable outcomes.
    """

    if type(reference) is not DecisionEvidenceReference:
        raise ValueError("reference must be a DecisionEvidenceReference")
    try:
        envelope = DecisionEvidenceStoreReader(root).read(reference)
    except (DecisionEvidenceStoreError, OSError, ValueError):
        # An ordinary operating-system or path rejection (a null-byte or
        # unopenable root, a permission failure) carries the offending path
        # or input inside its message; the fixed text keeps it out.
        return FrozenContextAssessment(
            status=FrozenContextAssessmentStatus.UNVERIFIABLE,
            readiness=None,
            profile_is_candidate_action=False,
            reasons=(REASON_VERIFICATION_FAILED,),
        )
    readiness = _classify_replay_readiness(envelope, ReplayMode.FROZEN_CONTEXT_RESEARCH)
    # Role uniqueness is enforced by the sealing layer, so the set
    # comparison cannot be widened by duplicate-role records.
    profile_is_candidate_action = (
        frozenset(item.role for item in envelope.items)
        == CANDIDATE_ACTION_PROFILE_ROLES
    )
    reasons: list[str] = list(readiness.missing_requirements)
    if profile_is_candidate_action:
        reasons.append(REASON_PROFILE_LACKS_PROMPT)
    return FrozenContextAssessment(
        status=FrozenContextAssessmentStatus.ASSESSED,
        readiness=readiness,
        profile_is_candidate_action=profile_is_candidate_action,
        reasons=tuple(reasons),
    )
