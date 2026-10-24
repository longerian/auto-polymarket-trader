"""Pure V3-04V3g1 daily-review-sidecar semantic outcome contract.

This module freezes a descriptive vocabulary that keeps three
independent facts separate: (1) the operational task/flow completion
observation of the sidecar run (:class:`SidecarOperationalCompletion`),
(2) the existing ``DomainJob`` status and durable sidecar checkpoint
progress owned by :mod:`trader.jobs.job` and
:mod:`trader.jobs.daily_review_sidecar`, and (3) the claimed semantic
outcome of one daily review together with the opaque evidence
references a future, independently approved verifier would need to
assess that claim (:class:`SidecarSemanticOutcome`,
:class:`SidecarSemanticEvidenceRefs`,
:class:`DailyReviewSidecarSemanticOutcome`). No value of one
vocabulary infers, implies, or authorizes any value of another:
operational completion — process exit, flow success, a
``DomainJob.COMPLETED`` snapshot, or a complete eight-row checkpoint
chain — never creates, implies, or upgrades a semantic ``GREEN``.

``GREEN`` is the vocabulary token for semantic success and nothing
more: it is not verified by construction, enum membership,
operational status, process exit, Prefect state, or checkpoint
completion. A ``GREEN`` record structurally requires all three
evidence references — the expected coverage description, the observed
coverage evidence, and the independent verification evidence — and
remains an unverified claim until that future verifier independently
validates freshness, lineage, complete expected
provider/candidate/source coverage, and consistency. Presence of a
reference is never proof: references are opaque bounded non-empty
strings, never evidence contents, and this module resolves, hashes,
compares, and interprets none of them. Missing, stale, malformed,
contradictory, or unresolvable evidence cannot establish ``GREEN``
here; ``UNKNOWN`` is always representable, no value ever upgrades to
``GREEN``, and until a separately approved verifier contract exists
every claim stays unverified.

The coverage reference is deliberately opaque: this module invents no
coverage key, threshold, cardinality, source/provider/candidate
relationship, or ``NO_OP``/``PARTIAL``/``DEGRADED`` classification
rule. The slice adds no reducer, reconciliation, completeness rule,
evidence verifier, outcome inference, success/GREEN decision, runtime
integration, persistence, or consumer, and it changes no existing
``DomainJob``, checkpoint, sidecar, or Product Control state machine
or error semantic.

Direct construction is strict and non-coercing: the outcome field
requires its exact enum member class (a plain string, a ``bool``, or
a member of any other vocabulary — including the value-identical
operational or ``JobStatus`` members — rejects), the references
require their exact record class, and each present reference is an
exact built-in ``str`` under the sibling sidecar identifier bound.
Rejections are fixed text that names only the expectation and never
echoes the rejected value, so a mistyped secret-bearing payload cannot
leak into logs. The canonical payload and strict decoding pair reuses
the established canonical-JSON convention of the sibling contracts
(sorted keys, no whitespace, one ``$schema`` domain-separation tag)
and adds no new serialization convention and no evidence semantics:
decoding accepts exactly the object the payload builder produces, so
an extra field — in particular any injected verification or success
field — a missing field, a wrong token, or an inexact type all reject
deterministically, and the strict record constructor re-proves the
``GREEN`` reference rule on every decode. The module imports only the
standard library and the one pure identifier bound of its own
``trader.jobs`` package; no filesystem, network, clock, database,
process, runtime, scheduler, Prefect, OpenClaw, Product Control, or
V2 production dependency exists here.
"""

from dataclasses import dataclass
from enum import StrEnum
from json import dumps as _json_dumps
from typing import Any

from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH

#: Domain-separation tag of the canonical semantic-outcome payload.
SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA = (
    "v3.daily-review-sidecar.semantic-outcome.payload.v1"
)


class SidecarOperationalCompletion(StrEnum):
    """Typed operational task/flow completion observation only.

    This vocabulary carries no ``DomainJob`` or checkpoint authority
    and no semantic authority: no member implies any ``JobStatus``,
    any checkpoint progress, or any ``SidecarSemanticOutcome``, and
    its value collisions with those vocabularies (``running``,
    ``completed``, ``failed``, ``unknown``) are string equality only —
    exact-type checks everywhere keep the classes distinct.
    """

    NOT_STARTED = "not_started"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    UNKNOWN = "unknown"


class SidecarSemanticOutcome(StrEnum):
    """Typed claimed semantic outcome of one daily review.

    ``GREEN`` is the vocabulary token for semantic success; it is an
    unverified claim by construction and stays one until a separately
    approved independent verifier proves it. No member encodes a
    classification rule, coverage decision, or operational fact.
    """

    GREEN = "green"
    DEGRADED = "degraded"
    PARTIAL = "partial"
    NO_OP = "no_op"
    UNKNOWN = "unknown"


#: Exact serialized token set of the semantic outcome vocabulary.
_SEMANTIC_OUTCOME_VALUES = frozenset(
    member.value for member in SidecarSemanticOutcome
)

#: Exact serialized slot names of the evidence references object.
_EVIDENCE_REFS_PAYLOAD_KEYS = (
    "expected_coverage_ref",
    "observed_coverage_ref",
    "independent_verification_ref",
)


@dataclass(frozen=True, slots=True)
class SidecarSemanticEvidenceRefs:
    """Immutable opaque evidence-reference triple of one semantic claim.

    Each slot is either absent (``None``, the default meaning "no
    reference") or one opaque bounded non-empty string: the expected
    coverage description reference, the observed coverage evidence
    reference, and the independent verification evidence reference. A
    reference is a pointer, never evidence content, digest, freshness,
    or truth: this module stores it and asserts nothing about what a
    future verifier will resolve through it, including whether two
    slots name the same or contradictory material.
    """

    expected_coverage_ref: str | None = None
    observed_coverage_ref: str | None = None
    independent_verification_ref: str | None = None

    def __post_init__(self) -> None:
        _require_optional_text(
            "expected_coverage_ref", self.expected_coverage_ref
        )
        _require_optional_text(
            "observed_coverage_ref", self.observed_coverage_ref
        )
        _require_optional_text(
            "independent_verification_ref", self.independent_verification_ref
        )


@dataclass(frozen=True, slots=True)
class DailyReviewSidecarSemanticOutcome:
    """One immutable claimed semantic outcome with its evidence references.

    The record is a claim, never a verification: it carries no
    verification, success, freshness, or coverage field and no
    operational fact, and nothing in this module can turn it into
    one. ``GREEN`` structurally requires all three references; every
    other outcome is representable with any subset of them. Presence
    of the references never asserts that a verifier passed, that
    coverage matched, or that the evidence is fresh, complete, or
    consistent.
    """

    outcome: SidecarSemanticOutcome
    evidence_refs: SidecarSemanticEvidenceRefs

    def __post_init__(self) -> None:
        if type(self.outcome) is not SidecarSemanticOutcome:
            raise ValueError("outcome must be a SidecarSemanticOutcome member")
        if type(self.evidence_refs) is not SidecarSemanticEvidenceRefs:
            raise ValueError(
                "evidence_refs must be a SidecarSemanticEvidenceRefs value"
            )
        if self.outcome is SidecarSemanticOutcome.GREEN and any(
            ref is None
            for ref in (
                self.evidence_refs.expected_coverage_ref,
                self.evidence_refs.observed_coverage_ref,
                self.evidence_refs.independent_verification_ref,
            )
        ):
            raise ValueError(
                "GREEN structurally requires the expected coverage, "
                "observed coverage, and independent verification "
                "references"
            )


def sidecar_semantic_outcome_payload(
    outcome: DailyReviewSidecarSemanticOutcome,
) -> dict:
    """Build the canonical ``$schema``-tagged claim payload object.

    Carries exactly the claimed outcome token and the three opaque
    reference slots. Verification, freshness, coverage, and every
    operational fact are structurally absent, so the serialized form
    can never represent reference presence as verification success.
    """

    if type(outcome) is not DailyReviewSidecarSemanticOutcome:
        raise ValueError(
            "outcome must be a DailyReviewSidecarSemanticOutcome value"
        )
    refs = outcome.evidence_refs
    return {
        "$schema": SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA,
        "outcome": outcome.outcome.value,
        "evidence_refs": {
            "expected_coverage_ref": refs.expected_coverage_ref,
            "observed_coverage_ref": refs.observed_coverage_ref,
            "independent_verification_ref": (
                refs.independent_verification_ref
            ),
        },
    }


def sidecar_semantic_outcome_payload_json(
    outcome: DailyReviewSidecarSemanticOutcome,
) -> str:
    """Freeze the exact canonical claim payload text of one record.

    Deterministic for equal records: sorted keys, no whitespace,
    unicode kept — the established canonical serialization of the
    sibling contracts, never delimiter concatenation.
    """

    return _canonical_json(sidecar_semantic_outcome_payload(outcome))


def decode_sidecar_semantic_outcome(
    payload: Any,
) -> DailyReviewSidecarSemanticOutcome:
    """Strictly decode one claim payload; fail closed on hostile shapes.

    Accepts exactly the object
    :func:`sidecar_semantic_outcome_payload` produces and nothing
    else: an exact ``dict`` with the exact three keys, the exact
    ``$schema`` tag, an exact semantic outcome token, and an exact
    references object whose three slots are each ``None`` or bounded
    non-empty text. Extra fields — including any injected
    verification or success field — missing fields, wrong tokens, and
    inexact types all reject with fixed secret-safe text; nothing is
    normalized, defaulted, or repaired, and the strict record
    constructor re-proves the ``GREEN`` reference rule on decode.
    """

    if type(payload) is not dict:
        raise ValueError("a semantic outcome payload must be a JSON object")
    if set(payload) != {"$schema", "outcome", "evidence_refs"}:
        raise ValueError(
            "a semantic outcome payload must carry exactly the schema "
            "tag, the outcome token, and the evidence references object"
        )
    schema = payload["$schema"]
    if (
        type(schema) is not str
        or schema != SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA
    ):
        raise ValueError(
            "a semantic outcome payload must carry the exact semantic "
            "outcome schema tag"
        )
    outcome_token = payload["outcome"]
    if (
        type(outcome_token) is not str
        or outcome_token not in _SEMANTIC_OUTCOME_VALUES
    ):
        raise ValueError(
            "a semantic outcome payload must carry an exact semantic "
            "outcome token"
        )
    refs_payload = payload["evidence_refs"]
    if type(refs_payload) is not dict or set(refs_payload) != set(
        _EVIDENCE_REFS_PAYLOAD_KEYS
    ):
        raise ValueError(
            "the evidence references object must carry exactly the "
            "three reference slots"
        )
    refs: dict[str, str | None] = {}
    for name in _EVIDENCE_REFS_PAYLOAD_KEYS:
        value = refs_payload[name]
        if value is not None:
            _require_text(name, value)
        refs[name] = value
    return DailyReviewSidecarSemanticOutcome(
        outcome=SidecarSemanticOutcome(outcome_token),
        evidence_refs=SidecarSemanticEvidenceRefs(**refs),
    )


def _canonical_json(payload) -> str:
    """Deterministic JSON: sorted keys, no whitespace, unicode kept.

    Byte-identical to the canonical serialization helper of the
    sibling contracts; kept local so this pure value module imports
    only the standard library and its own ``trader.jobs`` contracts.
    """

    return _json_dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        raise ValueError(f"{name} must be bounded non-empty text")


def _require_optional_text(name: str, value: str | None) -> None:
    if value is not None:
        _require_text(name, value)
