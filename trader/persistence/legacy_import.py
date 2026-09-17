"""Typed legacy V2 export records accepted by the isolated V3 store.

The V3 store never opens or reads a V2 database. Legacy import accepts
only :class:`LegacyCandidateExport` — one typed record representing one
content-addressed immutable export row produced by an audited export
step outside the store — and re-derives every fingerprint from the
record itself.

Only the export provenance (source ref/hash) and the canonical audit
material (snapshot hash) are strongly validated at construction: they
content-address the row, so every audit, replay, and quarantine decision
depends on their well-formedness. The candidate identity/state fields
may be incomplete or invalid — such an export must stay representable
so the repository can durably record it as ``legacy_unresolved``.
Serialization never infers or repairs a missing value. The pure
identity/state proof rules also live here —
:func:`legacy_identity_problem` and :func:`legacy_state_problem` — as
the single source of truth shared by the repository import
classification and the compat V2/V3 comparison (V3-01E2b); the state
proof's cross-field rules are the same shared
``validate_candidate_snapshot`` validator the ``Candidate`` constructor
delegates to, evaluated without constructing any aggregate. The import
decision itself (trade authority, snapshot hash, lineage) stays in the
repository.

The strict ``legacy_imports`` row decoder
:func:`decode_legacy_import_row` also lives here: it rebuilds the typed
export from the canonical audit ``record_json`` and proves the row —
canonical spelling, duplicated columns, recomputed semantic
fingerprint, outcome shape, canonical UTC ``imported_at``, and the
pure identity/state/snapshot proof a linked record must still pass —
failing closed with one fixed secret-safe typed corruption. It is the
single decode truth shared with the V3-04B product-control store
adapter; trade-authority classification stays with the repository's
:func:`~trader.persistence.repository.legacy_import_problem`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from trader.domain.candidate import (
    CandidateState,
    TerminalReason,
    validate_candidate_snapshot,
)
from trader.persistence.errors import LegacyImportCorruption
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
    parse_utc,
    require_hex64,
    require_text,
    require_utc,
    sha256_hex,
)

LEGACY_RECORD_SCHEMA = "v3.legacy-import.record.v1"
LEGACY_SNAPSHOT_SCHEMA = "v3.legacy-import.snapshot.v1"

OUTCOME_LINKED = "linked"
OUTCOME_LEGACY_UNRESOLVED = "legacy_unresolved"


@dataclass(frozen=True, slots=True)
class LegacyCandidateExport:
    """One content-addressed immutable export row from the V2 archive.

    ``workflow_id``/``candidate_key``/``market_id``/``state``/``version``
    and the timestamps are the candidate identity/state proof and may be
    ``None`` (or carry an invalid value): an export that cannot prove
    identity/state is still imported, classified, and audited as
    ``legacy_unresolved`` rather than rejected before it can be recorded.
    """

    source_ref: str
    source_hash: str
    workflow_id: str | None
    candidate_key: str | None
    market_id: str | None
    event_id: str | None
    state: CandidateState | None
    version: int | None
    terminal_reason: TerminalReason | None
    strategy_id: str | None
    approval_fingerprint: str | None
    created_at: datetime | None
    updated_at: datetime | None
    snapshot_hash: str

    def __post_init__(self) -> None:
        require_text("legacy source_ref", self.source_ref)
        require_hex64("legacy source_hash", self.source_hash)
        require_hex64("legacy snapshot_hash", self.snapshot_hash)


@dataclass(frozen=True, slots=True)
class LegacyImportOutcome:
    """Result of importing one legacy export row."""

    outcome: str
    reason: str | None
    candidate_id: str | None
    semantic_fingerprint: str

    @property
    def linked(self) -> bool:
        return self.outcome == OUTCOME_LINKED


def legacy_record_json(record: LegacyCandidateExport) -> str:
    """Canonical audit JSON of the full exported record."""
    return canonical_json(
        {
            "$schema": LEGACY_RECORD_SCHEMA,
            "source_ref": record.source_ref,
            "source_hash": record.source_hash,
            "workflow_id": _json_value(record.workflow_id),
            "candidate_key": _json_value(record.candidate_key),
            "market_id": _json_value(record.market_id),
            "event_id": _json_value(record.event_id),
            "state": _state_value(record.state),
            "version": _json_value(record.version),
            "terminal_reason": _reason_payload(record.terminal_reason),
            "strategy_id": _json_value(record.strategy_id),
            "approval_fingerprint": _json_value(record.approval_fingerprint),
            "created_at": _moment_text(record.created_at),
            "updated_at": _moment_text(record.updated_at),
            "snapshot_hash": record.snapshot_hash,
        }
    )


def legacy_semantic_fingerprint(record: LegacyCandidateExport) -> str:
    """Fingerprint of the proven identity/state snapshot.

    Everything that defines the imported snapshot participates; only the
    export provenance (source ref/hash) is excluded, so two different
    exports proving the same snapshot share one fingerprint and link to
    one candidate.
    """
    return sha256_hex(canonical_json(_semantic_payload(record)))


def _semantic_payload(record: LegacyCandidateExport) -> dict:
    return {
        "$schema": LEGACY_SNAPSHOT_SCHEMA,
        "workflow_id": _json_value(record.workflow_id),
        "candidate_key": _json_value(record.candidate_key),
        "market_id": _json_value(record.market_id),
        "event_id": _json_value(record.event_id),
        "state": _state_value(record.state),
        "version": _json_value(record.version),
        "terminal_reason": _reason_payload(record.terminal_reason),
        "strategy_id": _json_value(record.strategy_id),
        "approval_fingerprint": _json_value(record.approval_fingerprint),
        "created_at": _moment_text(record.created_at),
        "updated_at": _moment_text(record.updated_at),
    }


def legacy_identity_problem(record: LegacyCandidateExport) -> str | None:
    """Return the invalid-identity reason, or ``None`` when proven.

    The single source of truth for legacy identity proof, shared by the
    repository import classification and the compat comparison: every
    identity coordinate — ``workflow_id``, ``candidate_key``,
    ``market_id``, and ``event_id`` when present — must be nonblank
    text. Never inferred or repaired.
    """
    for value in (
        record.workflow_id,
        record.candidate_key,
        record.market_id,
    ):
        if not _is_text(value):
            return "invalid_identity"
    if record.event_id is not None and not _is_text(record.event_id):
        return "invalid_identity"
    return None


def legacy_state_problem(record: LegacyCandidateExport) -> str | None:
    """Return the invalid-state reason, or ``None`` when proven.

    The single source of truth for legacy state-snapshot proof, shared
    by the repository import classification and the compat comparison.
    A ``CandidateState`` enum value alone is not state proof: the shape
    checks and the cross-field snapshot rules must both hold — the
    record must form a snapshot a :class:`Candidate` could actually
    carry. The cross-field rules are exactly the shared pure
    ``validate_candidate_snapshot`` validator that
    ``Candidate.__post_init__`` delegates to, reused here without
    constructing a ``Candidate`` or any other aggregate, so a snapshot
    can never be proven here yet rejected by the constructor. Evaluated
    after :func:`legacy_identity_problem` (both shared callers apply
    that fixed order). Never inferred or repaired.
    """
    if not isinstance(record.state, CandidateState):
        return "invalid_state_proof"
    if isinstance(record.version, bool) or not isinstance(
        record.version, int
    ):
        return "invalid_state_proof"
    if record.version < 0:
        return "invalid_state_proof"
    for value in (record.created_at, record.updated_at):
        if not _is_utc_moment(value):
            return "invalid_state_proof"
    if record.updated_at < record.created_at:
        return "invalid_state_proof"
    if record.terminal_reason is not None and not isinstance(
        record.terminal_reason, TerminalReason
    ):
        return "invalid_state_proof"
    if record.strategy_id is not None and not _is_text(record.strategy_id):
        return "invalid_state_proof"
    if record.approval_fingerprint is not None and not _is_hex64(
        record.approval_fingerprint
    ):
        return "invalid_state_proof"
    try:
        validate_candidate_snapshot(
            state=record.state,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            terminal_reason=record.terminal_reason,
            strategy_id=record.strategy_id,
            approval_fingerprint=record.approval_fingerprint,
        )
    except ValueError:
        return "invalid_state_proof"
    return None


#: The exact key set of the canonical audit record JSON.
_RECORD_JSON_KEYS = frozenset(
    {
        "$schema",
        "source_ref",
        "source_hash",
        "workflow_id",
        "candidate_key",
        "market_id",
        "event_id",
        "state",
        "version",
        "terminal_reason",
        "strategy_id",
        "approval_fingerprint",
        "created_at",
        "updated_at",
        "snapshot_hash",
    }
)

#: The one lowercase hex alphabet every stored digest must use exactly.
_HEX64_DIGITS = frozenset("0123456789abcdef")

#: Fixed secret-safe text of every legacy-import row rejection.
_LEGACY_ROW_CORRUPTION_TEXT = (
    "a persisted legacy import row does not reconstruct as its canonical "
    "frozen export record; corrupt rows are never normalized or repaired"
)

#: The ordinary failures one corrupt row can raise while decoding.
_ROW_DECODE_FAILURES = (
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
)


@dataclass(frozen=True, slots=True)
class LegacyImportRow:
    """One strictly decoded ``legacy_imports`` row.

    Binds the exported :class:`LegacyCandidateExport` proven by the
    canonical audit ``record_json`` together with the row's outcome
    columns — ``status``, the linked ``candidate_id``, the unresolved
    ``reason``, the canonical UTC ``imported_at``, the recomputed and
    verified ``semantic_fingerprint``, and the exact integer ``row_id``.
    Construction adds no validation; the strict decoder below is the
    single decode truth shared by the repository audit reads and the
    V3-04B store-adapter reconstruction.
    """

    row_id: int
    record: LegacyCandidateExport
    status: str
    candidate_id: str | None
    reason: str | None
    imported_at: datetime
    semantic_fingerprint: str


def decode_legacy_import_row(row: Any) -> LegacyImportRow:
    """Strictly decode one persisted legacy import audit row.

    Fail closed on anything the repository import path would not have
    written: a mistyped row id, status, candidate reference, or reason;
    a noncanonical or non-UTC ``imported_at``; a malformed digest
    column; a ``record_json`` that is not the exact canonical spelling
    of the record it carries (re-encoding the decoded export must
    return the stored text, so reordered keys, whitespace, escaped
    unicode, or unknown fields fail); duplicated columns that disagree
    with the record; a stored semantic fingerprint that differs from
    the one recomputed from the decoded record; an outcome shape that
    contradicts its status; or a linked row whose record fails the
    shared pure identity/state proof or no longer content-addresses
    its own snapshot hash. Every rejection is the typed fixed
    secret-safe corruption raised only after the value-bearing failure
    has been fully handled.

    Field decoding is deliberately lossless, not repairing: invalid
    identity/state values the exporter actually sent stay exactly as
    recorded (a state text that names a valid state value decodes to
    that member, exactly as the canonical text spells it), because an
    unprovable export must remain representable as
    ``legacy_unresolved`` audit truth.
    """

    try:
        return _decode_import_row(row)
    except _ROW_DECODE_FAILURES:
        pass
    raise LegacyImportCorruption(_LEGACY_ROW_CORRUPTION_TEXT)


def _decode_import_row(row: Any) -> LegacyImportRow:
    status = _row_text(row, "status")
    if status not in (OUTCOME_LINKED, OUTCOME_LEGACY_UNRESOLVED):
        raise ValueError("status must be an exact recorded outcome")
    candidate_id = _row_optional_text(row, "candidate_id")
    reason = _row_optional_text(row, "reason")
    record = _decode_record(_row_text(row, "record_json"))
    _require_matching_column(row, "source_ref", record.source_ref)
    _require_matching_column(row, "source_hash", record.source_hash)
    _require_matching_column(row, "snapshot_hash", record.snapshot_hash)
    fingerprint = _row_hex64(row, "semantic_fingerprint")
    if legacy_semantic_fingerprint(record) != fingerprint:
        raise ValueError(
            "the stored semantic fingerprint must be the recomputed "
            "fingerprint of the decoded record"
        )
    _require_outcome_shape(status, candidate_id, reason)
    if status == OUTCOME_LINKED:
        _require_provable_linked_record(record, fingerprint)
    return LegacyImportRow(
        row_id=_row_int(row, "id"),
        record=record,
        status=status,
        candidate_id=candidate_id,
        reason=reason,
        imported_at=_row_utc(row, "imported_at"),
        semantic_fingerprint=fingerprint,
    )


def _decode_record(raw: str) -> LegacyCandidateExport:
    """Decode the canonical audit text back into its typed export.

    The decoded record must re-encode to the exact stored text, so the
    stored spelling is proven canonical. Fields the constructor leaves
    open — identity, state, version, reason, strategy, approval, and
    timestamps — are decoded verbatim when their canonical spelling is
    ambiguous (raw JSON value, enum member for a state text, typed
    reason payload, or UTC moment), never repaired into validity.
    """

    payload = json.loads(raw)
    if not isinstance(payload, dict) or set(payload) != _RECORD_JSON_KEYS:
        raise ValueError("stored record JSON must carry the exact key set")
    if payload["$schema"] != LEGACY_RECORD_SCHEMA:
        raise ValueError("stored record JSON must name the record schema")
    record = LegacyCandidateExport(
        source_ref=payload["source_ref"],
        source_hash=payload["source_hash"],
        workflow_id=payload["workflow_id"],
        candidate_key=payload["candidate_key"],
        market_id=payload["market_id"],
        event_id=payload["event_id"],
        state=_decoded_state(payload["state"]),
        version=payload["version"],
        terminal_reason=_decoded_reason(payload["terminal_reason"]),
        strategy_id=payload["strategy_id"],
        approval_fingerprint=payload["approval_fingerprint"],
        created_at=_decoded_moment(payload["created_at"]),
        updated_at=_decoded_moment(payload["updated_at"]),
        snapshot_hash=payload["snapshot_hash"],
    )
    if legacy_record_json(record) != raw:
        raise ValueError("stored record JSON must be the canonical spelling")
    return record


def _decoded_state(value: object) -> object:
    """Decode one state field: a valid state value text is its member."""

    if type(value) is str:
        try:
            return CandidateState(value)
        except ValueError:
            return value
    return value


def _decoded_reason(value: object) -> object:
    """Decode one reason field: null or the exact typed payload shape."""

    if value is None:
        return None
    if type(value) is dict and set(value) == {"code", "detail"}:
        code = value["code"]
        detail = value["detail"]
        if type(code) is not str or not code.strip():
            raise ValueError("stored terminal reason code must be text")
        if detail is not None and (type(detail) is not str or not detail.strip()):
            raise ValueError("stored terminal reason detail must be text")
        return TerminalReason(code=code, detail=detail)
    return value


def _decoded_moment(value: object) -> object:
    """Decode one moment: only the exact canonical UTC text is a datetime."""

    if type(value) is str:
        try:
            moment = parse_utc(value)
        except ValueError:
            return value
        if format_utc(moment) == value:
            return moment
        return value
    return value


def _require_matching_column(row: Any, column: str, value: str) -> None:
    if row[column] != value:
        raise ValueError(
            f"the stored {column} must equal the decoded record value"
        )


def _require_outcome_shape(
    status: str, candidate_id: str | None, reason: str | None
) -> None:
    if status == OUTCOME_LINKED:
        if candidate_id is None or reason is not None:
            raise ValueError("a linked row names one candidate and no reason")
    elif candidate_id is not None or reason is None:
        raise ValueError(
            "an unresolved row names no candidate and exactly one reason"
        )


def _require_provable_linked_record(
    record: LegacyCandidateExport, fingerprint: str
) -> None:
    """Prove a linked record still proves the snapshot it anchored.

    The shared pure identity/state proof must pass and the record must
    still content-address its own semantic fingerprint. Trade
    authority is repository classification truth and is enforced by
    the callers that share :func:`legacy_import_problem`.
    """

    if legacy_identity_problem(record) is not None:
        raise ValueError("a linked record must prove its identity")
    if legacy_state_problem(record) is not None:
        raise ValueError("a linked record must prove its state snapshot")
    if record.snapshot_hash != fingerprint:
        raise ValueError("a linked record must content-address its snapshot")


def _row_text(row: Any, column: str) -> str:
    value = row[column]
    if type(value) is not str or not value.strip():
        raise ValueError(f"stored {column} must be non-empty text")
    return value


def _row_optional_text(row: Any, column: str) -> str | None:
    value = row[column]
    if value is None:
        return None
    if type(value) is not str or not value.strip():
        raise ValueError(f"stored {column} must be non-empty text or null")
    return value


def _row_int(row: Any, column: str) -> int:
    value = row[column]
    if type(value) is not int:
        raise ValueError(f"stored {column} must be an exact integer")
    return value


def _row_hex64(row: Any, column: str) -> str:
    value = row[column]
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX64_DIGITS for char in value)
    ):
        raise ValueError(f"stored {column} must be a lowercase hex digest")
    return value


def _row_utc(row: Any, column: str) -> datetime:
    value = row[column]
    if type(value) is not str:
        raise ValueError(f"stored {column} must be a UTC timestamp text")
    moment = parse_utc(value)
    if format_utc(moment) != value:
        raise ValueError(f"stored {column} must be the canonical UTC spelling")
    return moment


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_utc_moment(value: object) -> bool:
    if not isinstance(value, datetime):
        return False
    try:
        require_utc("moment", value)
    except ValueError:
        return False
    return True


def _is_hex64(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        require_hex64("digest", value)
    except ValueError:
        return False
    return True


def _json_value(value: object) -> object:
    """Represent a field value verbatim; never infer or repair it."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _state_value(state: object) -> object:
    if isinstance(state, CandidateState):
        return state.value
    return _json_value(state)


def _reason_payload(reason: object) -> dict[str, str | None] | None:
    if not isinstance(reason, TerminalReason):
        return None
    return {"code": reason.code, "detail": reason.detail}


def _moment_text(value: object) -> object:
    # A timezone-unaware or mistyped timestamp is recorded as text, not
    # silently normalized to an assumed timezone.
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return format_utc(value)
    return _json_value(value)
