"""V3-09A3 opt-in candidate required-action decision and offline replay.

One narrow additive adapter over the V3-09A1 decision evidence envelope,
the V3-09A2 write-once store, and the unchanged pure projector
``project_candidate_required_action`` (called at exactly two sites:
inside the decision entry and inside replay). The decision entry
consumes exactly one immutable source, ``input_bytes``: it decodes the
bytes once, projects the decoded candidate once, and only afterwards
performs every fallible evidence-metadata and storage operation, so no
parallel caller ``Candidate`` or action can disagree with the consumed
bytes. The optional capture seals the exact consumed bytes
(CONFIGURATION), the code-defined schema descriptor (SCHEMA), and the
computed action (PRODUCER_OUTPUT, observed exactly at the consumption
instant) through 09A1, then submits through a 09A2 store it constructs
itself from the caller's explicit scratch root. Every capture failure —
a drifted policy pin, invalid metadata, cutoff violation, store
construction, storage, or conflict — still returns the already computed
action with an explicitly absent reference and one typed fixed-text
failure; an ordinary ``OSError`` or ``ValueError`` escaping store
construction or submit (a null-byte or unopenable path, an injected
permission failure) maps to the same typed failures with no echoed
path or input. Undecodable business bytes are the one distinct failure,
raising ``ValueError`` with no decision.

Replay reads exactly once through an internally constructed 09A2 reader
on the caller's explicit root against one external expected reference
and derives the grade from that same verified envelope through 09A2's
own classifier (contract version 1 has no FULL, and this profile
physically binds no PROMPT item). Strict decode of the verified content
rejects duplicate JSON keys at any nesting, non-UTF-8 bytes, unpaired
surrogate identities, and ambiguous or submicrosecond instants; a
misbound identity, snapshot/observation/cutoff time violation, an
unsupported revision or profile, or drifted code policy is a fixed safe
``insufficient``, as is an ordinary ``OSError`` or ``ValueError``
escaping the reader or its root; and a recomputation differing from the
recorded action is ``diverged`` only after recomputation. The v1
pre-match policy is frozen, not derived: seven statically enumerated
projector states pinned by one SHA-256 fingerprint over the canonical
current-used table subset, compared against a fixed literal and bound
in the SCHEMA descriptor — a code-defined pin, never a recorded result.
No grade, readiness, or success bit is ever recorded producer-side, no
production module imports this, and L-014 stays incomplete.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import NoReturn

from trader.agents.contracts import ArtifactRef
from trader.decision_evidence import (
    DecisionEvidenceItem,
    DecisionEvidenceRole,
    DecisionIdentity,
    seal_decision_evidence,
)
from trader.decision_evidence_store import (
    DecisionEvidenceReference,
    DecisionEvidenceStore,
    DecisionEvidenceStoreError,
    DecisionEvidenceStoreReader,
    ReplayMode,
    ReplayReadiness,
    ReplayReadinessGrade,
    _classify_replay_readiness,
)
from trader.domain import candidate_actions as _candidate_actions
from trader.domain.candidate import Candidate, CandidateIdentity, CandidateState
from trader.domain.candidate_actions import (
    CandidateRequiredAction,
    project_candidate_required_action,
)


def _reject(message: str) -> NoReturn:
    """The one fixed safe rejection; no value is ever echoed."""

    raise ValueError(message) from None


def _canonical_json(document: dict) -> bytes:
    """One canonical UTF-8 JSON rendering; never a second contract."""

    try:
        return json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    except (UnicodeEncodeError, ValueError):
        _reject("document must be canonical UTF-8 JSON")


#: The candidate-action replay content contract version: the input byte
#: contract, the recorded-action byte contract, the sealed role/artifact
#: profile, and the identity derivation move together under this version.
CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION = 1

#: The strict recorded-result vocabulary: exactly what the unchanged
#: projector produces for the pre-match states.
PRE_MATCH_REQUIRED_ACTIONS: frozenset[CandidateRequiredAction] = frozenset(
    {
        CandidateRequiredAction.RESEARCH_T24,
        CandidateRequiredAction.WAIT_T2,
        CandidateRequiredAction.RESEARCH_T2,
    }
)

#: Pre-match candidate states: exactly the seven states the pinned
#: ``0dd8be7`` projector table maps onto the pre-match actions, frozen
#: as static configuration so no future table entry — even one reusing
#: a pre-match action — can widen the v1 contract. Their complete
#: consumed input fits the closed field set: no terminal reason or
#: strategy/approval evidence, so no settlement or hindsight fact can
#: be represented.
PRE_MATCH_CANDIDATE_STATES: frozenset[CandidateState] = frozenset(
    {
        CandidateState.DISCOVERED,
        CandidateState.T24_RESEARCH_PENDING,
        CandidateState.T24_RESEARCH_VALID,
        CandidateState.T24_FINALIZED,
        CandidateState.T2_SCHEDULED,
        CandidateState.T2_RESEARCH_PENDING,
        CandidateState.T2_FINALIZED,
    }
)

#: Independent pin of the frozen policy: the SHA-256 fingerprint of
#: the canonical rendering of the live projector table's pre-match
#: subset at ``0dd8be7``. Capture and replay proceed only while the
#: recomputed fingerprint still equals this fixed literal; advancing it
#: is a deliberate reviewed act, never derived from a recorded result.
FROZEN_PRE_MATCH_POLICY_FINGERPRINT = (
    "dbc12aaec2cf74744644d4799d49cf703e36365749ec43811d7d2355c4beb07a"
)


def _pre_match_policy_bytes() -> bytes:
    """Canonical rendering of the live table's current-used subset."""

    return _canonical_json(
        {
            "entries": sorted(
                (state.value, action.value)
                for state, action in (
                    _candidate_actions.CANDIDATE_REQUIRED_ACTIONS.items()
                )
                if action in PRE_MATCH_REQUIRED_ACTIONS
            )
        }
    )


def _pre_match_policy_intact() -> bool:
    """The live projector table still carries exactly the frozen policy.

    A changed action under one of the frozen states, or any additional
    state mapped onto a pre-match action, drifts the canonical subset
    digest away from the pinned literal — downgrading capture and
    replay while the projector keeps producing its own output. A table
    that cannot even be canonically rendered is the same drift.
    """

    try:
        policy_bytes = _pre_match_policy_bytes()
    except (AttributeError, TypeError, ValueError):
        return False
    return (
        hashlib.sha256(policy_bytes).hexdigest() == FROZEN_PRE_MATCH_POLICY_FINGERPRINT
    )


#: Pinned base code revisions known to carry the unchanged projector;
#: advancing this set is a deliberate reviewed act, never runtime git
#: introspection.
SUPPORTED_CODE_REVISIONS: frozenset[str] = frozenset(
    {"0dd8be7a456b912714269cd2a7f81588a6055ec4"}
)

#: Exact artifact refs and role set of this content profile.
CANDIDATE_ACTION_INPUT_ARTIFACT_REF = (
    f"candidate-action-input-v{CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION}"
)
CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF = (
    f"candidate-action-input-schema-v{CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION}"
)
CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF = (
    f"candidate-action-required-action-v{CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION}"
)
CANDIDATE_ACTION_EVIDENCE_ROLES: frozenset[DecisionEvidenceRole] = frozenset(
    {
        DecisionEvidenceRole.CONFIGURATION,
        DecisionEvidenceRole.SCHEMA,
        DecisionEvidenceRole.PRODUCER_OUTPUT,
    }
)

#: Exact code-defined descriptor bytes bound verbatim under SCHEMA;
#: pinned evidence, never an executable validator or runtime config.
CANDIDATE_ACTION_INPUT_SCHEMA_BYTES = _canonical_json(
    {
        "contract": "candidate-action-required-action-input",
        "contract_version": CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION,
        "identity_fields": sorted(
            ("candidate_id", "candidate_key", "event_id", "market_id", "workflow_id")
        ),
        "instant_format": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z",
        "policy_fingerprint": FROZEN_PRE_MATCH_POLICY_FINGERPRINT,
        "required_actions": sorted(
            action.value for action in PRE_MATCH_REQUIRED_ACTIONS
        ),
        "snapshot_fields": sorted(("created_at", "state", "updated_at", "version")),
        "states": sorted(state.value for state in PRE_MATCH_CANDIDATE_STATES),
    }
)

#: Fixed replay reasons; none ever echoes bytes, identifiers, or paths.
REASON_VERIFICATION_FAILED = "persisted record failed independent verification"
REASON_UNSUPPORTED_CODE_REVISION = "persisted record binds an unsupported code revision"
REASON_POLICY_DRIFT = "current code no longer carries the pinned pre-match policy"
REASON_UNSUPPORTED_CONTENT_PROFILE = (
    "persisted record is not the supported candidate-action content profile"
)
REASON_INPUT_REJECTED = (
    "persisted input bytes failed the strict pre-match candidate input contract"
)
REASON_ACTION_REJECTED = (
    "persisted recorded action failed the strict pre-match recorded action contract"
)
REASON_IDENTITY_MISBOUND = "persisted input does not bind to the record identity"
REASON_POST_CUTOFF = "persisted input postdates the record information cutoff"
REASON_ITEM_TIMES = "persisted item instants violate the consumption time order"
REASON_DIVERGED = "recomputed required action differs from the recorded one"

_INPUT_KEYS = frozenset({"contract_version", "candidate"})
_CANDIDATE_KEYS = frozenset(
    {"created_at", "identity", "state", "updated_at", "version"}
)
_IDENTITY_KEYS = frozenset(
    {"candidate_id", "workflow_id", "candidate_key", "market_id", "event_id"}
)
_ACTION_KEYS = frozenset({"contract_version", "required_action"})
_INSTANT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")
_SURROGATES = frozenset(range(0xD800, 0xE000))


class CandidateActionCaptureFailureKind(StrEnum):
    """The closed capture-failure vocabulary; each kind is fail-safe."""

    POLICY_DRIFT = "policy_drift"
    INVALID_METADATA = "invalid_metadata"
    POST_CUTOFF = "post_cutoff"
    STORE_OPEN = "store_open"
    STORE_SUBMIT = "store_submit"


class CandidateActionReplayStatus(StrEnum):
    """The one replay verdict vocabulary; never a readiness grade."""

    MATCH = "match"
    DIVERGED = "diverged"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True)
class CandidateActionCaptureRequest:
    """One opt-in capture at the byte decision entry; unvalidated data.

    The metadata is validated only inside the capture block, after the
    action is computed, so invalid metadata is a typed failure carrying
    the action, never a lost decision.
    """

    root: Path
    code_revision: str
    consumed_at: datetime
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class CandidateActionCaptureFailure:
    """One typed fixed-text capture failure; echoes no bytes."""

    kind: CandidateActionCaptureFailureKind
    detail: str


@dataclass(frozen=True, slots=True)
class CandidateActionDecision:
    """The decision: the computed action plus, when requested, the capture.

    A successful capture reports its external reference and whether it
    was already committed; a failed one reports an explicitly absent
    reference and the typed failure. Identity and envelope are available
    through the reference and the 09A2 reader, never duplicated here.
    """

    required_action: CandidateRequiredAction
    capture_reference: DecisionEvidenceReference | None
    already_committed: bool | None
    capture_failure: CandidateActionCaptureFailure | None

    def __post_init__(self) -> None:
        if type(self.required_action) is not CandidateRequiredAction:
            _reject("required_action must be a CandidateRequiredAction member")
        if (self.capture_reference is None) != (self.already_committed is None):
            _reject("already_committed must accompany capture_reference")
        if self.capture_failure is not None and self.capture_reference is not None:
            _reject("a failed capture carries no reference")


@dataclass(frozen=True, slots=True)
class CandidateActionReplayResult:
    """One offline replay outcome over one externally referenced record.

    ``recomputed_action`` and ``recorded_action`` are reported only when
    the full supported profile decoded and recomputation ran.
    ``readiness`` is exactly the independently derived 09A2 assessment
    of the same verified envelope — an insufficient verdict can still
    carry a verified legacy grade — never a stored or producer-supplied
    grade.
    """

    status: CandidateActionReplayStatus
    recomputed_action: CandidateRequiredAction | None
    recorded_action: CandidateRequiredAction | None
    readiness: ReplayReadiness
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.status) is not CandidateActionReplayStatus:
            _reject("status must be a CandidateActionReplayStatus member")
        if type(self.readiness) is not ReplayReadiness:
            _reject("readiness must be a ReplayReadiness")
        match = self.status is CandidateActionReplayStatus.MATCH
        if match and self.reasons or not match and not self.reasons:
            _reject("only a non-match outcome carries reasons")


def candidate_action_decision_id(candidate: Candidate) -> str:
    """Derive the decision id: contract version, identity, and version.

    The state is deliberately not bound: the same candidate identity at
    the same version is one decision address, so a rival state under it
    is conflicting evidence the store poisons, never two decisions.
    """

    _require_candidate(candidate)
    digest = hashlib.sha256(
        _canonical_json(
            {
                "candidate_action_contract": CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION,
                "identity": _identity_document(candidate.identity),
                "version": candidate.version,
            }
        )
    ).hexdigest()
    return (
        f"candidate-action-required-action:v{CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION}"
        f":{digest}"
    )


def render_pre_match_candidate_input(candidate: Candidate) -> bytes:
    """Canonical deterministic rendering of one supported input document.

    A candidate carrying a non-None ``strategy_id``,
    ``approval_fingerprint``, or ``terminal_reason`` is rejected, not
    rendered with that context silently dropped: a nonterminal
    ``strategy_id`` is legal upstream, but it is evidence outside the
    closed pre-match snapshot this contract seals.
    """

    _require_candidate(candidate)
    if candidate.state not in PRE_MATCH_CANDIDATE_STATES:
        _reject("candidate state is not a supported pre-match state")
    if (
        candidate.terminal_reason is not None
        or candidate.strategy_id is not None
        or candidate.approval_fingerprint is not None
    ):
        _reject("candidate carries context beyond the pre-match snapshot")
    payload = _canonical_json(_input_document(candidate))
    decode_pre_match_candidate_input(payload)
    return payload


def decode_pre_match_candidate_input(payload: bytes) -> Candidate:
    """Strictly decode input bytes into the consumed ``Candidate``.

    Trust-boundary decode of the exact consumed bytes: strict UTF-8,
    duplicate JSON keys rejected at every nesting level, exact key sets
    at every level (injected settlement, hindsight, or grade extras are
    rejected), exact types, the state restricted to the pre-match
    allowlist, non-negative integer version, canonical Z-form UTC
    instants with at most six fractional digits, and identity strings
    free of unpaired surrogates — construction flows only through the
    exact public domain constructors. Any byte rendering that decodes
    under this closed document contract is accepted (the bytes are the
    evidence); rejections are fixed ``ValueError`` messages.
    """

    document = _load_document(payload)
    _require_exact_keys("input", document, _INPUT_KEYS)
    if (
        type(document["contract_version"]) is not int
        or document["contract_version"] != CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION
    ):
        _reject("contract_version must be exactly the contract version")
    candidate_document = document["candidate"]
    _require_exact_keys("candidate", candidate_document, _CANDIDATE_KEYS)
    identity_document = candidate_document["identity"]
    _require_exact_keys("identity", identity_document, _IDENTITY_KEYS)
    for name in ("candidate_id", "workflow_id", "candidate_key", "market_id"):
        _require_identifier(name, identity_document[name])
    event_id = identity_document["event_id"]
    if event_id is not None:
        _require_identifier("event_id", event_id)
    state = _decode_state(candidate_document["state"])
    version = candidate_document["version"]
    if type(version) is not int or version < 0:
        _reject("version must be a non-negative integer")
    created_at = _decode_instant("created_at", candidate_document["created_at"])
    updated_at = _decode_instant("updated_at", candidate_document["updated_at"])
    try:
        return Candidate(
            identity=CandidateIdentity(**identity_document),
            state=state,
            version=version,
            created_at=created_at,
            updated_at=updated_at,
        )
    except ValueError:
        _reject("candidate input violates the domain snapshot invariants")


def decide_candidate_required_action(
    input_bytes: bytes,
    *,
    capture: CandidateActionCaptureRequest | None = None,
) -> CandidateActionDecision:
    """Decide the required action from exactly one immutable byte source.

    Decodes ``input_bytes`` once, projects the decoded candidate once
    through the unchanged projector, and only then — never before —
    runs every fallible evidence-metadata and storage operation. Bad
    business bytes raise ``ValueError`` with no decision; every capture
    failure instead returns this same computed action with an explicitly
    absent reference and one typed fixed-text failure.
    """

    if type(input_bytes) is not bytes:
        _reject("input bytes must be exact bytes")
    candidate = decode_pre_match_candidate_input(input_bytes)
    required_action = project_candidate_required_action(candidate)
    if capture is None:
        return CandidateActionDecision(required_action, None, None, None)
    reference, committed, failure = _capture_evidence(
        candidate, input_bytes, required_action, capture
    )
    return CandidateActionDecision(required_action, reference, committed, failure)


def replay_candidate_action_decision(
    reference: DecisionEvidenceReference,
    root: Path,
) -> CandidateActionReplayResult:
    """Offline replay of one externally referenced candidate-action record.

    Read-only: exactly one read through one internally constructed 09A2
    reader over the caller's explicit root, with the grade derived from
    that same verified envelope through 09A2's own classifier (the
    narrow internal reuse of ``_classify_replay_readiness``; no public
    bypass, no edits in 09A2, no injected reader or double read). Never
    raises on record damage, unsupported content, or a failing root:
    those are fixed safe insufficient outcomes. Performs no store write,
    promotion, research, or model call.
    """

    if type(reference) is not DecisionEvidenceReference:
        _reject("reference must be a DecisionEvidenceReference")
    try:
        envelope = DecisionEvidenceStoreReader(root).read(reference)
    except DecisionEvidenceStoreError as error:
        return _insufficient(
            ReplayReadiness(
                ReplayMode.DETERMINISTIC_STRATEGY,
                ReplayReadinessGrade.NON_REPLAYABLE,
                (),
                (f"verified persisted record is required: {error}",),
            ),
            REASON_VERIFICATION_FAILED,
        )
    except (OSError, ValueError):
        # An ordinary operating-system or path rejection (a null-byte or
        # unopenable root, a permission failure) carries the offending
        # path or input inside its message; the fixed text keeps it out.
        return _insufficient(
            ReplayReadiness(
                ReplayMode.DETERMINISTIC_STRATEGY,
                ReplayReadinessGrade.NON_REPLAYABLE,
                (),
                ("verified persisted record is required",),
            ),
            REASON_VERIFICATION_FAILED,
        )
    readiness = _classify_replay_readiness(envelope, ReplayMode.DETERMINISTIC_STRATEGY)
    if envelope.identity.code_revision not in SUPPORTED_CODE_REVISIONS:
        return _insufficient(readiness, REASON_UNSUPPORTED_CODE_REVISION)
    if not _pre_match_policy_intact():
        return _insufficient(readiness, REASON_POLICY_DRIFT)
    items = {item.role: item for item in envelope.items}
    if not _profile_supported(items):
        return _insufficient(readiness, REASON_UNSUPPORTED_CONTENT_PROFILE)
    configuration = items[DecisionEvidenceRole.CONFIGURATION]
    schema = items[DecisionEvidenceRole.SCHEMA]
    output = items[DecisionEvidenceRole.PRODUCER_OUTPUT]
    try:
        candidate = decode_pre_match_candidate_input(configuration.content)
    except ValueError:
        return _insufficient(readiness, REASON_INPUT_REJECTED)
    try:
        recorded = _decode_required_action(output.content)
    except ValueError:
        return _insufficient(readiness, REASON_ACTION_REJECTED)
    if candidate_action_decision_id(candidate) != envelope.identity.decision_id:
        return _insufficient(readiness, REASON_IDENTITY_MISBOUND)
    cutoff = envelope.identity.consumed_at
    if candidate.updated_at > cutoff:
        return _insufficient(readiness, REASON_POST_CUTOFF)
    if (
        candidate.updated_at > configuration.observed_at
        or schema.observed_at != configuration.observed_at
        or output.observed_at != cutoff
    ):
        return _insufficient(readiness, REASON_ITEM_TIMES)
    recomputed = project_candidate_required_action(candidate)
    if recomputed is recorded:
        return CandidateActionReplayResult(
            CandidateActionReplayStatus.MATCH, recomputed, recorded, readiness, ()
        )
    return CandidateActionReplayResult(
        CandidateActionReplayStatus.DIVERGED,
        recomputed,
        recorded,
        readiness,
        (REASON_DIVERGED,),
    )


#: The outcome shape of the internal capture block: the external
#: reference and idempotency flag on success, the typed failure instead
#: on any capture failure.
_CaptureOutcome = tuple[
    DecisionEvidenceReference | None, bool | None, CandidateActionCaptureFailure | None
]


def _capture_evidence(
    candidate: Candidate,
    input_bytes: bytes,
    required_action: CandidateRequiredAction,
    capture: CandidateActionCaptureRequest,
) -> _CaptureOutcome:
    """Seal and submit; every failure is typed and keeps the action."""

    invalid = CandidateActionCaptureFailureKind.INVALID_METADATA
    if type(capture) is not CandidateActionCaptureRequest:
        return _failed(invalid, "capture must be a CandidateActionCaptureRequest")
    if not _pre_match_policy_intact():
        return _failed(
            CandidateActionCaptureFailureKind.POLICY_DRIFT,
            "pre-match policy no longer matches the pinned fingerprint",
        )
    if (
        type(capture.code_revision) is not str
        or capture.code_revision not in SUPPORTED_CODE_REVISIONS
    ):
        return _failed(invalid, "code revision must be a supported code revision")
    if not _is_utc(capture.consumed_at) or not _is_utc(capture.observed_at):
        return _failed(invalid, "capture instants must be exact UTC datetimes")
    if capture.observed_at > capture.consumed_at:
        return _failed(invalid, "observed_at cannot be after consumed_at")
    # Snapshot updated <= observed <= consumed: created_at <= updated_at
    # holds by the domain invariant, so one check covers the cutoff.
    if candidate.updated_at > capture.observed_at:
        return _failed(
            CandidateActionCaptureFailureKind.POST_CUTOFF,
            "candidate snapshot postdates the observation instant",
        )
    action_bytes = _canonical_json(
        {
            "contract_version": CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION,
            "required_action": required_action.value,
        }
    )
    try:
        identity = DecisionIdentity(
            decision_id=candidate_action_decision_id(candidate),
            code_revision=capture.code_revision,
            consumed_at=capture.consumed_at,
        )
        envelope = seal_decision_evidence(
            identity,
            (
                _evidence_item(
                    DecisionEvidenceRole.CONFIGURATION,
                    CANDIDATE_ACTION_INPUT_ARTIFACT_REF,
                    input_bytes,
                    capture.observed_at,
                ),
                _evidence_item(
                    DecisionEvidenceRole.SCHEMA,
                    CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF,
                    CANDIDATE_ACTION_INPUT_SCHEMA_BYTES,
                    capture.observed_at,
                ),
                _evidence_item(
                    DecisionEvidenceRole.PRODUCER_OUTPUT,
                    CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
                    action_bytes,
                    capture.consumed_at,
                ),
            ),
        )
    except ValueError:
        return _failed(
            invalid, "candidate input exceeds the evidence identity contract"
        )
    reference = DecisionEvidenceReference(identity=identity, digest=envelope.digest)
    try:
        store = DecisionEvidenceStore(capture.root)
    except (DecisionEvidenceStoreError, OSError, ValueError):
        # An ordinary operating-system or path rejection (a null-byte or
        # unopenable root, a permission failure) carries the offending
        # path or input inside its message; the fixed detail keeps it out.
        return _failed(
            CandidateActionCaptureFailureKind.STORE_OPEN,
            "evidence store could not be opened",
        )
    try:
        submit = store.submit(reference, envelope)
    except (DecisionEvidenceStoreError, OSError, ValueError):
        return _failed(
            CandidateActionCaptureFailureKind.STORE_SUBMIT,
            "evidence store rejected the capture",
        )
    return reference, submit.already_committed, None


def _evidence_item(
    role: DecisionEvidenceRole, ref: str, content: bytes, observed_at: datetime
) -> DecisionEvidenceItem:
    """One sealed item binding exact content bytes at one instant."""

    return DecisionEvidenceItem(
        role=role,
        observed_at=observed_at,
        artifact=ArtifactRef(ref=ref, sha256=hashlib.sha256(content).hexdigest()),
        content=content,
    )


def _profile_supported(items: dict) -> bool:
    """Exact content-profile check: roles, artifact refs, schema bytes."""

    if set(items) != CANDIDATE_ACTION_EVIDENCE_ROLES:
        return False
    expected = (
        (DecisionEvidenceRole.CONFIGURATION, CANDIDATE_ACTION_INPUT_ARTIFACT_REF),
        (DecisionEvidenceRole.SCHEMA, CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF),
        (
            DecisionEvidenceRole.PRODUCER_OUTPUT,
            CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
        ),
    )
    return all(items[role].artifact.ref == ref for role, ref in expected) and (
        items[DecisionEvidenceRole.SCHEMA].content
        == CANDIDATE_ACTION_INPUT_SCHEMA_BYTES
    )


def _insufficient(
    readiness: ReplayReadiness, reason: str
) -> CandidateActionReplayResult:
    """One insufficient outcome keeping the verified legacy grade."""

    return CandidateActionReplayResult(
        CandidateActionReplayStatus.INSUFFICIENT, None, None, readiness, (reason,)
    )


def _failed(
    kind: CandidateActionCaptureFailureKind, detail: str
) -> tuple[None, None, CandidateActionCaptureFailure]:
    return None, None, CandidateActionCaptureFailure(kind=kind, detail=detail)


def _decode_required_action(payload: bytes) -> CandidateRequiredAction:
    """Strictly decode the recorded action: version plus pre-match vocab."""

    try:
        document = _load_document(payload)
        if (
            type(document) is not dict
            or set(document) != _ACTION_KEYS
            or type(document["contract_version"]) is not int
            or document["contract_version"] != CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION
        ):
            raise ValueError
        action = CandidateRequiredAction(document["required_action"])
        if action not in PRE_MATCH_REQUIRED_ACTIONS:
            raise ValueError
        return action
    except ValueError:
        _reject("recorded action failed the strict recorded action contract")


def _identity_document(identity: CandidateIdentity) -> dict:
    """The identity fields in one fixed order for every identity binding."""

    return {
        name: getattr(identity, name)
        for name in (
            "candidate_id",
            "candidate_key",
            "event_id",
            "market_id",
            "workflow_id",
        )
    }


def _input_document(candidate: Candidate) -> dict:
    """The one closed input document of exactly the consumed fields."""

    return {
        "contract_version": CANDIDATE_ACTION_REPLAY_CONTRACT_VERSION,
        "candidate": {
            "identity": _identity_document(candidate.identity),
            "state": candidate.state.value,
            "version": candidate.version,
            "created_at": _canonical_instant(candidate.created_at),
            "updated_at": _canonical_instant(candidate.updated_at),
        },
    }


def _load_document(payload: bytes) -> object:
    """Strict UTF-8 JSON parse rejecting duplicate keys at any nesting."""

    def _pairs(pairs: list) -> dict:
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            _reject("payload must not repeat a JSON key")
        return dict(pairs)

    def _integer(text: str) -> int:
        try:
            return int(text)
        except ValueError:
            _reject("payload JSON integer exceeds the supported limit")

    if type(payload) is not bytes:
        _reject("payload must be exact bytes")
    try:
        return json.loads(
            payload.decode("utf-8"), object_pairs_hook=_pairs, parse_int=_integer
        )
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        _reject("payload must be strict UTF-8 JSON")


def _canonical_instant(value: datetime) -> str:
    """Canonical instant text: uppercase Z, at most six fractional digits."""

    return value.isoformat().replace("+00:00", "Z")


def _decode_instant(name: str, value: object) -> datetime:
    """Parse exactly the canonical Z-form instant; no truncation."""

    if type(value) is not str or _INSTANT.fullmatch(value) is None:
        _reject(f"{name} must be a canonical UTC Z instant string")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
        if parsed.tzinfo is not UTC:
            raise ValueError
    except ValueError:
        _reject(f"{name} must be a canonical UTC Z instant string")
    return parsed


def _require_exact_keys(name: str, value: object, keys: frozenset[str]) -> None:
    """Exact object with exactly the closed key set, or rejection."""

    if type(value) is not dict or set(value) != keys:
        _reject(f"{name} keys must be exactly the contract set")


def _decode_state(value: object) -> CandidateState:
    """Decode one state string onto the pre-match allowlist, never coerce."""

    if type(value) is not str:
        _reject("state must be a supported pre-match candidate state")
    try:
        state = CandidateState(value)
    except ValueError:
        _reject("state must be a supported pre-match candidate state")
    if state not in PRE_MATCH_CANDIDATE_STATES:
        _reject("state must be a supported pre-match candidate state")
    return state


def _require_identifier(name: str, value: object) -> None:
    """Non-empty string without unpaired surrogate code points."""

    if (
        type(value) is not str
        or not value
        or any(ord(char) in _SURROGATES for char in value)
    ):
        _reject(f"{name} must be a non-empty string without surrogates")


def _require_candidate(candidate: object) -> None:
    if type(candidate) is not Candidate:
        _reject("candidate must be a Candidate")


def _is_utc(value: object) -> bool:
    """Exact ``datetime`` carrying an immutable zero-UTC zone, or not."""

    return (
        type(value) is datetime
        and type(value.tzinfo) is timezone
        and value.utcoffset() == timedelta(0)
    )
