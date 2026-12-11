"""V3-09A4 per-candidate research-result fixture contract (#650).

A narrow synthetic FIXTURE/CONTRACT absorbing the #650 semantics into
the isolated V3 track: one per-candidate research result is a typed,
exactly attributable record whose producer/source identity, artifact
type, and schema version are part of the contract. A valid output must
not disappear silently when the producer's strategy lifecycle changes,
and consumer compatibility is tested independently of producer
lifecycle. It is architecture-decoupled from L-014 write-once
persistence: this module does not import, extend, or write through
the 09A1/09A2 evidence envelope or store. The V2 read-side fallback
and `scripts/t24_v2_research_backfill.py` stay in V2; nothing is
ported or run here.

The contract covers exactly one candidate's research artifact: the
document is a market-blind forecast distribution (schema version 2
vocabulary mirroring the V2 semantic: home/draw/away probabilities
summing to one; the negative-result fields stay a recorded gap), the artifact type is
pinned, and producer identity is a typed (source, strategy lifecycle)
pair rather than a bare string. Workflow projection agreement is a
read-side check: the candidate-local research-completeness projection
derives from the record alone, never from a workflow stage, so a
record that is valid at consumption stays valid after any producer
lifecycle transition.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

#: The per-candidate research-result contract version: artifact type,
#: schema version, producer/source identity fields, and the
#: attributable-record rule move together under this version.
CANDIDATE_RESEARCH_RESULT_CONTRACT_VERSION = 1

#: The pinned artifact type vocabulary. Exactly one member; settlement
#: and hindsight labels are deliberately absent.
CANDIDATE_RESEARCH_ARTIFACT_TYPES: frozenset[str] = frozenset(
    {"per-candidate-research-forecast"}
)

#: The pinned schema version of the consumed research document (the
#: V2 market-blind forecast vocabulary; the V1 ranking vocabulary is
#: deliberately not consumed here).
CANDIDATE_RESEARCH_SCHEMA_VERSION = 2

_PROBABILITY_TOLERANCE = Decimal("0.000001")
_FORECAST_OUTCOMES: tuple[str, ...] = ("away", "draw", "home")
_NAN = frozenset({"nan", "infinity", "-infinity", "+infinity", "snan"})

_FORECAST_KEYS = frozenset(
    {"schema_version", "market_id", "researched_at", "forecast_probabilities"}
)
_RESEARCHED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")


class ProducerStrategyLifecycle(StrEnum):
    """Typed lifecycle of the producing strategy at artifact creation.

    RETIRED is a first-class member: the #650 failure was a valid v2
    artifact silently disappearing from the consumer path when the
    producer's strategy lifecycle changed. A record's own lifecycle
    binding never changes, so validity is lifecycle-independent.
    """

    ACTIVE = "active"
    SHADOW = "shadow"
    RETIRED = "retired"


class CandidateResearchFailureKind(StrEnum):
    """One typed decode failure; fixed vocabulary, no echoed bytes."""

    BAD_BYTES = "bad_bytes"
    BAD_DOCUMENT = "bad_document"
    WRONG_ARTIFACT_TYPE = "wrong_artifact_type"
    WRONG_SCHEMA_VERSION = "wrong_schema_version"


@dataclass(frozen=True, slots=True)
class ProducerIdentity:
    """Typed producer/source identity of one research artifact."""

    source: str
    strategy_id: str
    lifecycle: ProducerStrategyLifecycle

    def __post_init__(self) -> None:
        if not (isinstance(self.source, str) and self.source):
            raise ValueError("producer source must be a non-empty string")
        if not (isinstance(self.strategy_id, str) and self.strategy_id):
            raise ValueError("producer strategy_id must be a non-empty string")
        if type(self.lifecycle) is not ProducerStrategyLifecycle:
            raise ValueError("lifecycle must be a ProducerStrategyLifecycle member")


@dataclass(frozen=True, slots=True)
class CandidateResearchRecord:
    """One exactly attributable per-candidate research result.

    The record is constructed only from its immutable artifact document
    plus the typed producer identity and the candidate's market_id
    binding. Attributability is exact: a record whose document
    market_id does not equal the consumer's expected market_id fails
    construction, so a valid record can never silently satisfy a
    different candidate.
    """

    document: dict
    producer: ProducerIdentity
    artifact_type: str
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.producer) is not ProducerIdentity:
            raise ValueError("producer must be a ProducerIdentity")
        if self.artifact_type not in CANDIDATE_RESEARCH_ARTIFACT_TYPES:
            raise ValueError("artifact_type must be a pinned research artifact type")
        if type(self.recorded_at) is not datetime or self.recorded_at.tzinfo is not UTC:
            raise ValueError("recorded_at must be an exact UTC datetime")
        if not _is_canonical_forecast_document(self.document):
            raise ValueError("document must satisfy the market-blind forecast contract")

    @property
    def market_id(self) -> str:
        return self.document["market_id"]


@dataclass(frozen=True, slots=True)
class CandidateResearchResult:
    """The consumption outcome: validity and the completeness verdict.

    `complete` is the candidate-local research-completeness
    projection derived from the record alone. A valid record stays
    complete after any producer lifecycle transition: the projection
    reads no workflow stage and no lifecycle state.
    """

    record: CandidateResearchRecord
    complete: bool

    def __post_init__(self) -> None:
        if type(self.record) is not CandidateResearchRecord:
            raise ValueError("record must be a CandidateResearchRecord")
        if type(self.complete) is not bool:
            raise ValueError("complete must be a bool")


@dataclass(frozen=True, slots=True)
class CandidateResearchFailure:
    """One typed fixed-text decode failure; echoes no bytes."""

    kind: CandidateResearchFailureKind
    detail: str


class CandidateResearchDecodeRejection(ValueError):
    """Internal marker: strict decode rejected the payload bytes."""


def _reject(message: str) -> None:
    raise CandidateResearchDecodeRejection(message) from None


def _valid_probability(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if value.strip().lower() in _NAN:
        return False
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return Decimal(0) <= number <= Decimal(1)


def _probabilities_sum_to_one(document: dict) -> bool:
    try:
        total = sum(
            (
                Decimal(document["forecast_probabilities"][outcome])
                for outcome in _FORECAST_OUTCOMES
            ),
            Decimal(0),
        )
    except (InvalidOperation, KeyError, TypeError):
        return False
    return abs(total - Decimal(1)) <= _PROBABILITY_TOLERANCE


def _is_canonical_forecast_document(document: object) -> bool:
    """The market-blind forecast contract, checked structurally.

    Exactly the closed v2 forecast field set; researched_at is one
    canonical UTC instant rendering; probabilities are decimal strings
    in [0,1] summing to one within tolerance; the document's schema
    version equals the pinned schema version.
    """

    if not isinstance(document, dict) or set(document) != _FORECAST_KEYS:
        return False
    if document["schema_version"] != CANDIDATE_RESEARCH_SCHEMA_VERSION:
        return False
    if not isinstance(document["market_id"], str) or not document["market_id"]:
        return False
    if not isinstance(document["researched_at"], str) or not _RESEARCHED_AT.fullmatch(
        document["researched_at"]
    ):
        return False
    probabilities = document["forecast_probabilities"]
    if not isinstance(probabilities, dict) or set(probabilities) != set(
        _FORECAST_OUTCOMES
    ):
        return False
    if not all(_valid_probability(probabilities[o]) for o in _FORECAST_OUTCOMES):
        return False
    return _probabilities_sum_to_one(document)


def decode_candidate_research_document(payload: bytes) -> dict:
    """Strictly decode exactly one market-blind forecast document.

    Duplicate JSON keys at any nesting, non-UTF-8 bytes, surrogates,
    and noncanonical integers are rejected. The returned document is
    the canonical in-memory value; callers never re-render it to
    determine validity.
    """

    if not isinstance(payload, bytes):
        _reject("research document payload must be bytes")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        _reject("research document payload must be UTF-8")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        _reject("research document payload must not contain surrogates")
    try:
        document = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_int=_no_noncanonical_integers,
            parse_float=_reject_floats,
        )
    except ValueError:
        _reject("research document payload must be canonical JSON")
    if not isinstance(document, dict):
        _reject("research document payload must be a JSON object")
    return document


def _no_duplicate_keys(pairs: list) -> dict:
    document: dict = {}
    for key, value in pairs:
        if key in document:
            _reject("research document must not repeat keys")
        document[key] = value
    return document


def _no_noncanonical_integers(text: str) -> int:
    value = int(text)
    if value != int(text.lstrip("0") or "0") and text != "0":
        _reject("research document integers must be canonical")
    return value


def _reject_floats(text: str) -> None:
    _reject("research document must not contain floats")


def consume_candidate_research(
    payload: bytes,
    *,
    producer: ProducerIdentity,
    artifact_type: str,
    recorded_at: datetime,
    expected_market_id: str,
) -> CandidateResearchResult | CandidateResearchFailure:
    """Consume one per-candidate research artifact at one point.

    The artifact document is decoded strictly, validated against the
    pinned artifact type and schema version, bound to the expected
    market, and projected onto the candidate-local completeness
    verdict. Every failure is one typed fixed-text failure. The
    verdict never reads the producer lifecycle, the workflow stage,
    or any sibling candidate, so a valid record cannot disappear when
    the producer's strategy lifecycle changes after the fact.
    """

    if (
        not isinstance(artifact_type, str)
        or artifact_type not in CANDIDATE_RESEARCH_ARTIFACT_TYPES
    ):
        return CandidateResearchFailure(
            CandidateResearchFailureKind.WRONG_ARTIFACT_TYPE,
            "artifact type must be the pinned per-candidate research type",
        )
    try:
        document = decode_candidate_research_document(payload)
    except CandidateResearchDecodeRejection:
        return CandidateResearchFailure(
            CandidateResearchFailureKind.BAD_BYTES,
            "research document bytes failed strict decoding",
        )
    if not _is_canonical_forecast_document(document):
        return CandidateResearchFailure(
            CandidateResearchFailureKind.WRONG_SCHEMA_VERSION,
            "research document failed the pinned schema version contract",
        )
    try:
        record = CandidateResearchRecord(
            document=document,
            producer=producer,
            artifact_type=artifact_type,
            recorded_at=recorded_at,
        )
    except ValueError:
        return CandidateResearchFailure(
            CandidateResearchFailureKind.BAD_DOCUMENT,
            "research record failed exact attribution",
        )
    if record.market_id != expected_market_id:
        return CandidateResearchFailure(
            CandidateResearchFailureKind.BAD_DOCUMENT,
            "research record is bound to a different market",
        )
    return CandidateResearchResult(record=record, complete=True)
