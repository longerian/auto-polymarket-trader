"""V3-09A6 pinned PROMPT evidence-contract vocabulary for the candidate-action profile.

A narrow additive FOUNDATION module for the candidate-action decision
profile: one typed ``PromptArtifact`` descriptor carrying exactly the
PROMPT role, the pinned artifact ref ``candidate-action-prompt-v1``, canonical
UTF-8 prompt bytes validated through one strict decode at the construction
trust boundary (non-UTF-8 bytes, unpaired surrogate identities, duplicate
JSON keys at any nesting, and any non-canonical rendering are all rejected),
and the exact UTC instant the prompt was recorded. One validation function
then binds a single prompt descriptor to one DecisionEvidenceReference-
compatible identity shape -- a ``DecisionIdentity`` (decision_id /
code_revision / consumed_at) -- returning a typed accept/reject outcome whose
reasons are fixed texts that never echo bytes, digests, or inputs.

Disposition: FOUNDATION. Pure in-memory vocabulary and validation only.
This module does not capture prompts at any decision point, does not seal,
submit, read, or verify envelopes or stores, does not import any V2
production path, writes nothing, and adds no capture, replay, or migration
capability; L-014 remains incomplete.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from trader.agents.contracts import ArtifactRef
from trader.decision_evidence import DecisionEvidenceRole, DecisionIdentity

#: The one prompt evidence-contract version this module defines.
PROMPT_CONTRACT_VERSION = 1

#: The pinned artifact ref identifying the candidate-action prompt bytes.
CANDIDATE_ACTION_PROMPT_ARTIFACT_REF = "candidate-action-prompt-v1"

#: The one role a prompt descriptor may carry; a fixed vocabulary of one.
CANDIDATE_ACTION_PROMPT_ROLES: frozenset[DecisionEvidenceRole] = frozenset(
    {DecisionEvidenceRole.PROMPT}
)

#: Fixed-text reason when the artifact ref is not the pinned one.
REASON_ARTIFACT_REF_UNPINNED = (
    "prompt artifact ref is not the pinned candidate-action prompt artifact"
)

#: Fixed-text reason when the prompt was recorded after consumption.
REASON_RECORDED_AFTER_CONSUMPTION = (
    "prompt recorded instant follows the consumption instant"
)


class PromptBindingStatus(StrEnum):
    """One typed binding verdict; never a readiness or replay grade."""

    BOUND = "bound"
    REJECTED = "rejected"


def _reject(message: str) -> None:
    raise ValueError(message)


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _strict_canonical_prompt_bytes(content: bytes) -> None:
    """Validate that content is exactly one canonical UTF-8 JSON object.

    Trust-boundary decode: strict UTF-8 (non-UTF-8 bytes and encoded
    surrogate identities are rejected by the codec itself), a JSON object
    with no duplicate keys at any nesting depth, and a byte-for-byte
    canonical re-rendering (sorted keys, compact separators) so exactly one
    rendering is accepted. No rejected value is ever echoed.
    """

    if type(content) is not bytes:
        _reject("content must be exact bytes")
    try:
        text = content.decode("utf-8", "strict")
    except UnicodeDecodeError:
        _reject("content must decode as strict UTF-8")

    def _pairs(pairs: list[tuple[str, object]]) -> dict:
        seen: dict = {}
        for key, value in pairs:
            if key in seen:
                _reject("content must not repeat a JSON key")
            seen[key] = value
        return seen

    try:
        document = json.loads(text, object_pairs_hook=_pairs)
    except (json.JSONDecodeError, RecursionError):
        _reject("content must be one JSON object")
    if type(document) is not dict or not document:
        _reject("content must be one JSON object")
    try:
        rendered = json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    except UnicodeEncodeError:
        _reject("content must not carry surrogate identities")
    if rendered != content:
        _reject("content must be the canonical rendering")


@dataclass(frozen=True, slots=True)
class PromptArtifact:
    """Immutable typed PROMPT descriptor for the candidate-action profile.

    Binds the PROMPT role, the pinned artifact ref, the canonical prompt
    bytes (validated against the artifact SHA-256 at construction), and the
    exact UTC recorded instant. It is a descriptor, not evidence: nothing
    here seals it into an envelope, stores it, or grants it execution
    authority.
    """

    role: DecisionEvidenceRole
    artifact: ArtifactRef
    content: bytes
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.role) is not DecisionEvidenceRole or (
            self.role not in CANDIDATE_ACTION_PROMPT_ROLES
        ):
            _reject("role must be the pinned PROMPT member")
        if type(self.artifact) is not ArtifactRef:
            _reject("artifact must be an ArtifactRef")
        if self.artifact.ref != CANDIDATE_ACTION_PROMPT_ARTIFACT_REF:
            _reject("artifact ref must be the pinned candidate-action prompt artifact")
        _strict_canonical_prompt_bytes(self.content)
        if hashlib.sha256(self.content).hexdigest() != self.artifact.sha256:
            _reject("content must match the artifact sha256")
        _require_utc("recorded_at", self.recorded_at)


@dataclass(frozen=True, slots=True)
class PromptBinding:
    """The typed outcome of binding one prompt descriptor to one identity.

    A bound verdict carries no reasons; a rejected verdict carries at least
    one fixed-text reason. Reasons never echo bytes or inputs.
    """

    status: PromptBindingStatus
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.status) is not PromptBindingStatus:
            _reject("status must be a PromptBindingStatus member")
        if type(self.reasons) is not tuple:
            _reject("reasons must be a tuple of fixed texts")
        if (self.status is PromptBindingStatus.BOUND) != (not self.reasons):
            _reject(
                "a bound verdict carries no reasons and a rejected one carries reasons"
            )


def make_candidate_action_prompt_artifact(
    content: bytes,
    recorded_at: datetime,
) -> PromptArtifact:
    """Construct one prompt descriptor over exact canonical bytes.

    Convenience constructor only: it hashes the exact bytes and pins the
    artifact ref. Every structural rule is revalidated by the frozen
    constructor; invalid inputs raise ``ValueError`` with fixed text.
    """

    return PromptArtifact(
        role=DecisionEvidenceRole.PROMPT,
        artifact=ArtifactRef(
            ref=CANDIDATE_ACTION_PROMPT_ARTIFACT_REF,
            sha256=hashlib.sha256(content).hexdigest(),
        ),
        content=content,
        recorded_at=recorded_at,
    )


def bind_prompt_to_decision_identity(
    prompt: PromptArtifact,
    identity: DecisionIdentity,
) -> PromptBinding:
    """Bind one prompt descriptor to one identity of the reference shape.

    The identity shape is exactly the 09A1 ``DecisionIdentity``
    (decision_id/code_revision/consumed_at) that a
    ``DecisionEvidenceReference`` carries, validated by its own
    constructor. The binding accepts the prompt only when its recorded
    instant is at or before the identity's consumption instant -- later
    recording is hindsight, not decision evidence -- with every rejection
    a fixed-text reason. Pure in-memory: no store I/O, no envelope, no
    digest recomputation.
    """

    if type(prompt) is not PromptArtifact:
        _reject("prompt must be a PromptArtifact")
    if type(identity) is not DecisionIdentity:
        _reject("identity must be a DecisionIdentity")
    reasons: list[str] = []
    if prompt.recorded_at > identity.consumed_at:
        reasons.append(REASON_RECORDED_AFTER_CONSUMPTION)
    if prompt.artifact.ref != CANDIDATE_ACTION_PROMPT_ARTIFACT_REF:
        reasons.append(REASON_ARTIFACT_REF_UNPINNED)
    if reasons:
        return PromptBinding(
            status=PromptBindingStatus.REJECTED,
            reasons=tuple(reasons),
        )
    return PromptBinding(status=PromptBindingStatus.BOUND, reasons=())
