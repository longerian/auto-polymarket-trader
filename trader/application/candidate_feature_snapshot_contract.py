"""V3-09A6 typed feature snapshot contract: one synthetic snapshot document.

A narrow additive, purely in-memory FOUNDATION module: a typed
FeatureSnapshotContract pinned to one schema version, one market_id
binding, and one snapshot_fields frozenset vocabulary, plus a
canonical-JSON rendering of exactly one synthetic feature snapshot
document and an exact-attribution check that a snapshot's market_id
equals one expected market. Decoding of incoming snapshot bytes is
strict at the trust boundary: duplicate JSON keys at any nesting,
non-UTF-8 bytes, unpaired surrogate identities, and any float value are
rejected; a mismatched pinned schema version, an unknown field, or an
absent required field is a typed rejection. Every failure is one typed
fixed-text reason that echoes no bytes or inputs; bad input types raise
TypeError/ValueError before any work. This module is a synthetic
fixture/contract: it performs no capture, no store read or write, no
migration, no configuration, no scheduling, imports no V2 production
path, and never grades replayability.

Disposition: FOUNDATION.
"""

import json
from dataclasses import dataclass
from enum import StrEnum

#: The pinned feature snapshot contract schema version. Bumping it is a
#: contract change, not data drift; no other version is ever accepted.
FEATURE_SNAPSHOT_SCHEMA_VERSION = "v3-09a6-feature-snapshot-v1"

#: The pinned vocabulary: every field a synthetic feature snapshot
#: document may carry. Unknown fields are rejected on decode.
FEATURE_SNAPSHOT_FIELD_VOCABULARY: frozenset[str] = frozenset(
    {
        "schema_version",
        "market_id",
        "event_id",
        "captured_at",
        "feature_values",
    }
)

#: The fields that must be present in every accepted document.
FEATURE_SNAPSHOT_REQUIRED_FIELDS: frozenset[str] = frozenset(
    {
        "schema_version",
        "market_id",
        "captured_at",
        "feature_values",
    }
)

#: Fixed-text reason when the pinned schema version does not match.
REASON_SCHEMA_VERSION_MISMATCH = "pinned feature snapshot schema version is required"

#: Fixed-text reason when a vocabulary field is unknown; echoes no field.
REASON_UNKNOWN_FIELD = "only pinned feature snapshot fields are accepted"

#: Fixed-text reason when a required vocabulary field is absent.
REASON_MISSING_FIELD = "all required feature snapshot fields are required"

#: Fixed-text reason when strict decode fails; echoes no bytes.
REASON_UNDECODABLE_SNAPSHOT = "strictly decodable feature snapshot bytes are required"

#: Fixed-text reason when attribution fails; echoes no market ids.
REASON_MARKET_MISMATCH = "snapshot market id must equal the expected market id"

#: Fixed-text reason carried on every accepted decode.
REASON_ACCEPTED = "pinned feature snapshot contract satisfied"

#: Fixed-text reason carried on accepted attribution.
REASON_ATTRIBUTION_CONFIRMED = "exact market attribution confirmed"


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Object-pairs hook that rejects duplicate JSON keys at any nesting."""
    obj: dict[str, object] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate json key")
        obj[key] = value
    return obj


def _reject_float_literal(literal: str) -> object:
    """Parse hook that rejects every float literal in the document."""
    raise ValueError("float literal")


def _contains_surrogate(value: object) -> bool:
    """Whether any string anywhere in the document carries a surrogate."""
    if isinstance(value, str):
        return any(0xD800 <= ord(char) <= 0xDFFF for char in value)
    if isinstance(value, list):
        return any(_contains_surrogate(item) for item in value)
    if isinstance(value, dict):
        return any(
            _contains_surrogate(key) or _contains_surrogate(item)
            for key, item in value.items()
        )
    return False


class SnapshotValidationStatus(StrEnum):
    """One typed accept/reject verdict for a feature snapshot document."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class SnapshotValidation:
    """The outcome of one feature snapshot validation or attribution check.

    field_set is the decoded field-name frozenset on ACCEPTED, None
    otherwise. reasons are fixed texts only, never echoed bytes or
    inputs.
    """

    status: SnapshotValidationStatus
    field_set: frozenset[str] | None
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.status) is not SnapshotValidationStatus:
            raise ValueError("status must be a SnapshotValidationStatus member")
        if (self.status is SnapshotValidationStatus.ACCEPTED) != (
            self.field_set is not None
        ):
            raise ValueError("an accepted verdict carries exactly one field set")
        if type(self.reasons) is not tuple or not self.reasons:
            raise ValueError("reasons must be a non-empty tuple of fixed texts")


@dataclass(frozen=True, slots=True)
class FeatureSnapshotContract:
    """One pinned synthetic feature snapshot contract for one market.

    Invariants: fields stay inside the pinned vocabulary and cover every
    required field; feature_values are int-valued with non-empty str
    names; market_id and captured_at are non-empty strs. The market_id
    binding is exact attribution material, not provenance.
    """

    market_id: str
    captured_at: str
    fields: frozenset[str]
    feature_values: dict[str, int]

    def __post_init__(self) -> None:
        if type(self.market_id) is not str or not self.market_id:
            raise ValueError("market_id must be a non-empty str")
        if type(self.captured_at) is not str or not self.captured_at:
            raise ValueError("captured_at must be a non-empty str")
        if type(self.fields) is not frozenset:
            raise ValueError("fields must be a frozenset")
        if not self.fields <= FEATURE_SNAPSHOT_FIELD_VOCABULARY:
            raise ValueError("fields must stay inside the pinned vocabulary")
        if not FEATURE_SNAPSHOT_REQUIRED_FIELDS <= self.fields:
            raise ValueError("fields must cover every required field")
        if type(self.feature_values) is not dict:
            raise ValueError("feature_values must be a dict")
        for key, value in self.feature_values.items():
            if type(key) is not str or not key:
                raise ValueError("feature names must be non-empty strs")
            if type(value) is not int or isinstance(value, bool):
                raise ValueError("feature values must be ints")


def render_feature_snapshot_document(contract: FeatureSnapshotContract) -> bytes:
    """Render one canonical JSON snapshot document for the contract.

    Canonical form: json.dumps with sort_keys=True, separators
    (",", ":"), and ensure_ascii=True over one flat mapping built from
    the pinned vocabulary. The output contains no floats and is pure
    ASCII, so it round-trips the strict decoder.
    """

    if type(contract) is not FeatureSnapshotContract:
        raise ValueError("contract must be a FeatureSnapshotContract")
    document: dict[str, object] = {
        "schema_version": FEATURE_SNAPSHOT_SCHEMA_VERSION,
        "market_id": contract.market_id,
        "captured_at": contract.captured_at,
        "feature_values": dict(contract.feature_values),
    }
    return json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")


def decode_feature_snapshot_document(payload: bytes) -> SnapshotValidation:
    """Strictly decode and validate one incoming snapshot document.

    Strict at the byte boundary: non-bytes input raises TypeError;
    non-UTF-8, unpaired surrogates, duplicate JSON keys at any nesting,
    any float value, a non-object document, a drifted schema version, an
    unknown field, and a missing required field are each one typed
    REJECTED outcome with a fixed-text reason that echoes no bytes.
    """

    if type(payload) is not bytes:
        raise TypeError("payload must be bytes")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_UNDECODABLE_SNAPSHOT,),
        )
    try:
        document = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_float=_reject_float_literal,
            parse_constant=_reject_float_literal,
        )
    except (ValueError, UnicodeDecodeError):
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_UNDECODABLE_SNAPSHOT,),
        )
    if _contains_surrogate(document):
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_UNDECODABLE_SNAPSHOT,),
        )
    if type(document) is not dict or any(type(key) is not str for key in document):
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_UNDECODABLE_SNAPSHOT,),
        )
    field_set = frozenset(document)
    if not field_set <= FEATURE_SNAPSHOT_FIELD_VOCABULARY:
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_UNKNOWN_FIELD,),
        )
    if not FEATURE_SNAPSHOT_REQUIRED_FIELDS <= field_set:
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_MISSING_FIELD,),
        )
    if document.get("schema_version") != FEATURE_SNAPSHOT_SCHEMA_VERSION:
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_SCHEMA_VERSION_MISMATCH,),
        )
    values = document.get("feature_values")
    if (
        type(values) is not dict
        or any(type(key) is not str or not key for key in values)
        or any(type(value) is not int for value in values.values())
        or type(document.get("market_id")) is not str
        or not document["market_id"]
        or type(document.get("captured_at")) is not str
        or not document["captured_at"]
    ):
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_UNKNOWN_FIELD,),
        )
    return SnapshotValidation(
        status=SnapshotValidationStatus.ACCEPTED,
        field_set=field_set,
        reasons=(REASON_ACCEPTED,),
    )


def check_market_attribution(
    contract: FeatureSnapshotContract,
    expected_market_id: str,
) -> SnapshotValidation:
    """Check exact market attribution: snapshot market_id vs expected.

    The comparison is exact string equality on the already-validated
    contract market_id binding; a mismatch is one typed REJECTED
    outcome with a fixed-text reason that echoes no market ids. Bad
    input types raise before any comparison.
    """

    if type(contract) is not FeatureSnapshotContract:
        raise ValueError("contract must be a FeatureSnapshotContract")
    if type(expected_market_id) is not str or not expected_market_id:
        raise ValueError("expected_market_id must be a non-empty str")
    if contract.market_id != expected_market_id:
        return SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=None,
            reasons=(REASON_MARKET_MISMATCH,),
        )
    return SnapshotValidation(
        status=SnapshotValidationStatus.ACCEPTED,
        field_set=contract.fields,
        reasons=(REASON_ATTRIBUTION_CONFIRMED,),
    )
