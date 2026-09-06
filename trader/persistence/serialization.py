"""Canonical serialization and hashing for the isolated V3 store.

Record JSON, semantic fingerprints, and timestamps all flow through this
module so that idempotent replay and conflict detection are decided by
exactly one deterministic serialization.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from trader.domain.candidate import TerminalReason
from trader.domain.candidate_events import (
    CANDIDATE_EVENT_SCHEMA_VERSION,
    CandidateTransition,
    EvidenceRef,
)

TRANSITION_SEMANTIC_SCHEMA = "v3.candidate-transition.semantic.v1"


def canonical_json(payload: Any) -> str:
    """Deterministic JSON: sorted keys, no whitespace, unicode kept."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def format_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError(f"stored timestamp {value!r} is not timezone-aware")
    return parsed.astimezone(UTC)


def parse_exact_utc(name: str, value: str) -> datetime:
    """Decode one stored job timestamp strictly as actual UTC.

    Job-store corruption is never normalized: a stored value carrying a
    non-zero UTC offset — or no offset at all — is rejected instead of
    being folded into an equivalent UTC datetime. The candidate store
    keeps its own normalizing decoder; this strictness is job-only.
    """
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    offset = parsed.utcoffset()
    if offset is None:
        raise ValueError(f"{name} must be timezone-aware")
    if offset != timedelta(0):
        raise ValueError(f"{name} must be actual UTC")
    return parsed


def require_text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def require_hex64(name: str, value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")


def require_utc(name: str, value: datetime) -> None:
    if not isinstance(value, datetime):
        raise ValueError(f"{name} must be a timezone-aware datetime")
    offset = value.utcoffset()
    if offset is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    if offset != timedelta(0):
        raise ValueError(f"{name} must be a UTC-aware datetime")


def terminal_reason_payload(
    reason: TerminalReason | None,
) -> dict[str, str | None] | None:
    if reason is None:
        return None
    return {"code": reason.code, "detail": reason.detail}


def terminal_reason_from_payload(
    payload: dict[str, str | None] | None,
) -> TerminalReason | None:
    if payload is None:
        return None
    return TerminalReason(
        code=payload["code"],
        detail=payload.get("detail"),
    )


def evidence_payload(evidence: Sequence[EvidenceRef]) -> list[dict[str, str]]:
    return [{"ref": item.ref, "sha256": item.sha256} for item in evidence]


def evidence_from_json(raw: str) -> tuple[EvidenceRef, ...]:
    items = json.loads(raw)
    if not isinstance(items, list) or not items:
        raise ValueError("candidate event evidence must be a non-empty list")
    return tuple(
        EvidenceRef(ref=item["ref"], sha256=item["sha256"]) for item in items
    )


def transition_semantic_fingerprint(command: CandidateTransition) -> str:
    """Fingerprint the full semantic content of a transition command.

    Deliberately excludes actor, occurred_at, originating_attempt, and
    expected_version: a retry of the same semantic command may carry
    different operational metadata. ``originating_job_id`` and
    ``occurrence_id`` are lineage semantics, not retry metadata — the
    contract permits only actor/time/attempt/expected_version to differ
    on replay, so the same idempotency key re-issued from a different
    job or occurrence, like a different target state, input, evidence,
    or authority payload, must conflict.
    """
    payload = {
        "$schema": TRANSITION_SEMANTIC_SCHEMA,
        "event_schema_version": CANDIDATE_EVENT_SCHEMA_VERSION,
        "target_state": command.target_state.value,
        "input_fingerprint": command.input_fingerprint,
        "evidence": evidence_payload(command.evidence),
        "terminal_reason": terminal_reason_payload(command.terminal_reason),
        "strategy_id": command.strategy_id,
        "approval_fingerprint": command.approval_fingerprint,
        "originating_job_id": command.originating_job_id,
        "occurrence_id": command.occurrence_id,
    }
    return sha256_hex(canonical_json(payload))
