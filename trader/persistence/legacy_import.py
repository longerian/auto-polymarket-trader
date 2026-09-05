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
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from trader.domain.candidate import (
    CandidateState,
    TerminalReason,
    validate_candidate_snapshot,
)
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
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
