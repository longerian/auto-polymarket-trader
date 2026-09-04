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
Serialization never infers or repairs a missing value; classification
lives in the repository.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from trader.domain.candidate import CandidateState, TerminalReason
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
    require_hex64,
    require_text,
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
