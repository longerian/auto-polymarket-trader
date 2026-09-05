"""Strict parser for exported legacy V2 candidate observations (V3-01E1).

This is the E1 half of the legacy V2 read path: a pure bytes-in/DTO-out
boundary that turns one content-addressed V2 candidate export into typed
records for the later deterministic comparison (V3-01E2). The parser
touches no path, file, database, environment variable, config, artifact,
or service — its only inputs are the exact payload bytes and the exact
caller-supplied SHA-256 digest. The verified digest is preserved on the
parsed export as immutable ``payload_sha256`` provenance, so the later
deterministic comparison (V3-01E2) can bind its evidence to the exact
export bytes.

Every structured level is exact and fail-closed. The payload must be
real ``bytes`` whose digest matches; the UTF-8 JSON must be well formed
with no duplicate object keys, no ``NaN``/``Infinity`` constants, and no
non-finite numbers — exponent text such as ``1e9999`` that overflows to
``inf`` inside ``json.loads`` fails closed like a constant; the
envelope carries exactly ``$schema`` (the ``V2_CANDIDATE_EXPORT_SCHEMA``
constant), a nonblank ``export_id``, a canonical UTC ``exported_at``,
and a ``records`` list; each record carries exactly ``legacy`` and
``observed_required_action``; and ``legacy`` must carry the exact field
set emitted by ``legacy_record_json``.

Each row is rebuilt as the existing ``LegacyCandidateExport`` and its
``snapshot_hash`` must equal the recomputed
``legacy_semantic_fingerprint`` — an invariant
``V2CandidateObservation`` itself enforces on construction, so a
tampered record cannot become an observation through any path.
Known-valid ``CandidateState``,
``TerminalReason``, and canonical UTC timestamp values become the
existing domain types; nullable or invalid scalar
identity/state/version/time evidence is preserved verbatim — never
inferred or repaired — so the later repository import can classify it as
``legacy_unresolved``. Structural invalidity fails closed. Duplicate
``source_ref`` values and duplicate proven nonblank
``(workflow_id, candidate_key)`` pairs are rejected.
``observed_required_action`` is accepted as a string or null and is not
interpreted in E1.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime

from trader.domain.candidate import CandidateState, TerminalReason
from trader.persistence.legacy_import import (
    LEGACY_RECORD_SCHEMA,
    LegacyCandidateExport,
    legacy_semantic_fingerprint,
)
from trader.persistence.serialization import (
    format_utc,
    require_hex64,
    require_text,
    require_utc,
)

V2_CANDIDATE_EXPORT_SCHEMA = "v3.compat.v2-candidate-export.v1"

_ENVELOPE_KEYS = frozenset({"$schema", "export_id", "exported_at", "records"})
_RECORD_KEYS = frozenset({"legacy", "observed_required_action"})
# The exact field set emitted by legacy_record_json for one export row.
_LEGACY_RECORD_KEYS = frozenset(
    {
        "$schema",
        "approval_fingerprint",
        "candidate_key",
        "created_at",
        "event_id",
        "market_id",
        "snapshot_hash",
        "source_hash",
        "source_ref",
        "state",
        "strategy_id",
        "terminal_reason",
        "updated_at",
        "version",
        "workflow_id",
    }
)
_TERMINAL_REASON_KEYS = frozenset({"code", "detail"})


@dataclass(frozen=True, slots=True)
class V2CandidateObservation:
    """One parsed export row: the legacy record plus the raw observation.

    ``observed_required_action`` is carried exactly as exported and is
    not interpreted in E1; comparing it with V3-projected truth is the
    pending V3-01E2 work. The legacy record's ``snapshot_hash`` must
    equal its recomputed ``legacy_semantic_fingerprint``; construction
    fails closed on any mismatch.
    """

    legacy: LegacyCandidateExport
    observed_required_action: str | None

    def __post_init__(self) -> None:
        if not isinstance(self.legacy, LegacyCandidateExport):
            raise ValueError("legacy must be a LegacyCandidateExport")
        if legacy_semantic_fingerprint(self.legacy) != self.legacy.snapshot_hash:
            raise ValueError(
                "legacy snapshot_hash does not match the legacy semantic fingerprint"
            )
        if self.observed_required_action is not None and not isinstance(
            self.observed_required_action, str
        ):
            raise ValueError("observed_required_action must be a string or null")


@dataclass(frozen=True, slots=True)
class V2CandidateExport:
    """Parsed V2 candidate export envelope: typed, frozen, fail-closed.

    Direct construction validates the same invariants the parser
    enforces, including unique ``source_ref`` values and unique proven
    ``(workflow_id, candidate_key)`` pairs across records.
    ``payload_sha256`` is the exact verified digest of the parsed
    payload bytes — immutable provenance that binds the typed records to
    the exact export bytes for the pending V3-01E2 comparison.
    """

    schema: str
    export_id: str
    exported_at: datetime
    records: tuple[V2CandidateObservation, ...]
    payload_sha256: str

    def __post_init__(self) -> None:
        if self.schema != V2_CANDIDATE_EXPORT_SCHEMA:
            raise ValueError(
                f"$schema must be {V2_CANDIDATE_EXPORT_SCHEMA!r}, "
                f"got {self.schema!r}"
            )
        require_text("export_id", self.export_id)
        require_utc("exported_at", self.exported_at)
        require_hex64("payload_sha256", self.payload_sha256)
        if not isinstance(self.records, tuple) or not all(
            isinstance(record, V2CandidateObservation)
            for record in self.records
        ):
            raise ValueError("records must be a tuple of V2CandidateObservation")
        _require_unique_records(self.records)


def parse_v2_candidate_export(
    payload: bytes, expected_sha256: str
) -> V2CandidateExport:
    """Parse one content-addressed legacy V2 candidate export.

    ``payload`` must be ``bytes`` and ``expected_sha256`` must be the
    exact lowercase SHA-256 hex digest of those bytes; the returned
    export's ``payload_sha256`` is that exact verified digest. Every
    violation — wrong types, digest mismatch, malformed UTF-8/JSON,
    duplicate object keys, unknown/missing keys, wrong ``$schema``
    constants, noncanonical envelope time, invalid provenance,
    snapshot-hash mismatch, or duplicate source/identity — fails closed
    (``TypeError`` for a non-``bytes`` payload, ``ValueError``
    otherwise).
    """

    if not isinstance(payload, bytes):
        raise TypeError(f"payload must be bytes, got {type(payload).__name__}")
    require_hex64("expected_sha256", expected_sha256)
    digest = hashlib.sha256(payload).hexdigest()
    if not hmac.compare_digest(digest, expected_sha256):
        raise ValueError("payload SHA-256 does not match expected_sha256")
    document = json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_json_constant,
    )
    if not isinstance(document, dict):
        raise ValueError("export envelope must be a JSON object")
    _require_exact_keys("export envelope", document, _ENVELOPE_KEYS)
    schema = document["$schema"]
    if schema != V2_CANDIDATE_EXPORT_SCHEMA:
        raise ValueError(
            f"$schema must be {V2_CANDIDATE_EXPORT_SCHEMA!r}, got {schema!r}"
        )
    export_id = document["export_id"]
    require_text("export_id", export_id)
    exported_at = _require_canonical_utc("exported_at", document["exported_at"])
    raw_records = document["records"]
    if not isinstance(raw_records, list):
        raise ValueError("records must be a list")
    records = tuple(
        _parse_record(index, raw) for index, raw in enumerate(raw_records)
    )
    return V2CandidateExport(
        schema=schema,
        export_id=export_id,
        exported_at=exported_at,
        records=records,
        payload_sha256=digest,
    )


def _parse_record(index: int, raw: object) -> V2CandidateObservation:
    if not isinstance(raw, dict):
        raise ValueError(f"record {index} must be a JSON object")
    _require_exact_keys(f"record {index}", raw, _RECORD_KEYS)
    legacy = raw["legacy"]
    if not isinstance(legacy, dict):
        raise ValueError(f"record {index} legacy must be a JSON object")
    _require_exact_keys(f"record {index} legacy", legacy, _LEGACY_RECORD_KEYS)
    observed = raw["observed_required_action"]
    if observed is not None and not isinstance(observed, str):
        raise ValueError(
            f"record {index}: observed_required_action must be a string or null"
        )
    record = _build_legacy_record(index, legacy)
    try:
        return V2CandidateObservation(legacy=record, observed_required_action=observed)
    except ValueError as error:
        raise ValueError(f"record {index}: {error}") from error


def _build_legacy_record(index: int, legacy: dict) -> LegacyCandidateExport:
    if legacy["$schema"] != LEGACY_RECORD_SCHEMA:
        raise ValueError(
            f"record {index} legacy $schema must be {LEGACY_RECORD_SCHEMA!r}, "
            f"got {legacy['$schema']!r}"
        )
    try:
        return LegacyCandidateExport(
            source_ref=legacy["source_ref"],
            source_hash=legacy["source_hash"],
            workflow_id=_scalar("workflow_id", legacy["workflow_id"]),
            candidate_key=_scalar("candidate_key", legacy["candidate_key"]),
            market_id=_scalar("market_id", legacy["market_id"]),
            event_id=_scalar("event_id", legacy["event_id"]),
            state=_state("state", legacy["state"]),
            version=_scalar("version", legacy["version"]),
            terminal_reason=_terminal_reason(
                "terminal_reason", legacy["terminal_reason"]
            ),
            strategy_id=_scalar("strategy_id", legacy["strategy_id"]),
            approval_fingerprint=_scalar(
                "approval_fingerprint", legacy["approval_fingerprint"]
            ),
            created_at=_moment("created_at", legacy["created_at"]),
            updated_at=_moment("updated_at", legacy["updated_at"]),
            snapshot_hash=legacy["snapshot_hash"],
        )
    except ValueError as error:
        raise ValueError(f"record {index}: {error}") from error


def _scalar(name: str, value: object) -> object:
    """Preserve soft identity/state/version/time evidence verbatim.

    Only finite real JSON scalars (or null) are representable — a
    container in one of these positions could never have been emitted by
    ``legacy_record_json`` and fails closed instead of being stringified.
    So does a non-finite float: ``NaN``/``Infinity`` constants are
    rejected at parse time, but exponent text such as ``1e9999`` still
    overflows to ``inf`` inside ``json.loads`` without tripping
    ``parse_constant``, and such a value has no valid JSON rendering to
    preserve — only to forge fingerprints with. Finite floats stay
    verbatim evidence.
    """

    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise ValueError(f"{name} must be a finite JSON scalar or null")


def _state(name: str, value: object) -> object:
    # A known-valid state string becomes the enum; anything else stays
    # verbatim for later legacy_unresolved classification.
    if isinstance(value, str):
        try:
            return CandidateState(value)
        except ValueError:
            return value
    return _scalar(name, value)


def _terminal_reason(name: str, value: object) -> TerminalReason | None:
    # legacy_record_json emits either null or exactly {"code", "detail"}
    # with a nonblank code and a nonblank-or-null detail; anything else
    # could never have been exported and fails closed rather than being
    # repaired to null.
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != _TERMINAL_REASON_KEYS:
        raise ValueError(
            f"{name} must be null or an object with exactly code and detail"
        )
    code = value["code"]
    detail = value["detail"]
    if not isinstance(code, str) or not code.strip():
        raise ValueError(f"{name} code must be non-empty text")
    if detail is not None and (not isinstance(detail, str) or not detail.strip()):
        raise ValueError(f"{name} detail must be non-empty text or null")
    return TerminalReason(code=code, detail=detail)


def _moment(name: str, value: object) -> object:
    # A timestamp becomes a datetime only when format_utc would re-emit
    # the exact same text — the image legacy_record_json produces from an
    # aware datetime; every other value stays the raw evidence.
    if isinstance(value, str):
        parsed = _canonical_utc(value)
        if parsed is not None:
            return parsed
    return _scalar(name, value)


def _require_canonical_utc(name: str, value: object) -> datetime:
    parsed = _canonical_utc(value) if isinstance(value, str) else None
    if parsed is None:
        raise ValueError(f"{name} must be a canonical UTC ISO-8601 timestamp")
    return parsed


def _canonical_utc(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.utcoffset() is None:
        return None
    normalized = parsed.astimezone(UTC)
    if format_utc(normalized) != value:
        return None
    return normalized


def _require_unique_records(
    records: tuple[V2CandidateObservation, ...],
) -> None:
    source_refs: set[str] = set()
    proven_keys: set[tuple[str, str]] = set()
    for observation in records:
        legacy = observation.legacy
        if legacy.source_ref in source_refs:
            raise ValueError(f"duplicate source_ref {legacy.source_ref!r}")
        source_refs.add(legacy.source_ref)
        key = _proven_legacy_key(legacy)
        if key is None:
            continue
        if key in proven_keys:
            raise ValueError(
                "duplicate proven (workflow_id, candidate_key) "
                f"({key[0]!r}, {key[1]!r})"
            )
        proven_keys.add(key)


def _proven_legacy_key(legacy: LegacyCandidateExport) -> tuple[str, str] | None:
    workflow_id = legacy.workflow_id
    candidate_key = legacy.candidate_key
    if not isinstance(workflow_id, str) or not workflow_id.strip():
        return None
    if not isinstance(candidate_key, str) or not candidate_key.strip():
        return None
    return (workflow_id, candidate_key)


def _require_exact_keys(scope: str, raw: dict, expected: frozenset[str]) -> None:
    missing = sorted(expected - raw.keys())
    unknown = sorted(raw.keys() - expected)
    if missing or unknown:
        raise ValueError(
            f"{scope} has unknown keys {unknown} and missing keys {missing}"
        )


def _reject_duplicate_keys(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _reject_json_constant(name: str) -> object:
    raise ValueError(f"{name} is not valid JSON")
