"""Canonical due-selection codec and eligibility for the V3-02C3c store.

This module owns the deterministic contract half of the cross-row
selection authority introduced by V3-02C3c:

- the strict frozen :class:`JobDueSelectionRequest`: a global selection
  idempotency key, the exact UTC ``occurred_at``, the explicit claim
  ``lease_owner``/``claim_token``/``lease_until`` triple, and an
  explicit :class:`~trader.jobs.ErrorClassification` whose class is
  exactly ``DEADLINE_EXPIRED`` (the scope is caller evidence and is
  never inferred). The request carries no job id, filter, limit, lane,
  priority, capacity, retry, runtime, output, or execution evidence;
- the pure eligibility predicate and the deterministic total order
  ``(deadline_at, scheduled_at, job_id)`` shared by every selection
  decision — decoded Python UTC datetimes, never SQLite text ordering;
- the schema-tagged canonical semantic fingerprint over every request
  field except the key, and the canonical complete request payload the
  ledger stores;
- the immutable typed :class:`JobDueSelectionRecord` read model and the
  strict fail-closed row decoder that refuses anything the encoder
  would not have produced;
- the shared semantic link proof of one recorded non-empty outcome
  against its referenced transition event, the selected job's complete
  validated chain, and the current projection — the one validation
  truth behind both the repository's replay path and the V3-04B
  authoritative reconstruction.

Failures surface as the typed secret-safe
:class:`~trader.persistence.errors.JobDueSelectionCorruption` with
value-bearing exception chaining suppressed — the fixed message never
echoes ids, keys, refs, tokens, hashes, payloads, or SQLite text, and
neither ``__cause__`` nor ``__context__`` can carry a value-bearing
rejection into any traceback or log rendering. The module imports only
the standard library, ``trader.jobs``, and its own
``trader.persistence`` contracts; it performs no I/O and owns no
transaction, connection, or policy.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobStatus,
    JobTransitionKind,
)
from trader.persistence.errors import JobDueSelectionCorruption
from trader.persistence.job_events import (
    JobTransitionEventRecord,
    validate_transition_chain,
)
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
    parse_exact_utc,
    require_hex64,
    require_text,
    require_utc,
    sha256_hex,
)

#: Semantic fingerprint schema tag for due-selection requests.
JOB_DUE_SELECTION_SEMANTIC_SCHEMA = "v3.job-due-selection.semantic.v1"

#: Canonical payload schema tag for the complete stored request.
JOB_DUE_SELECTION_REQUEST_PAYLOAD_SCHEMA = "v3.job-due-selection.request.v1"

_REQUEST_PAYLOAD_KEYS = frozenset(
    {
        "$schema",
        "idempotency_key",
        "occurred_at",
        "lease_owner",
        "claim_token",
        "lease_until",
        "error_classification",
    }
)
_ERROR_KEYS = frozenset({"error_class", "error_scope"})


class JobDueSelectionOutcome:
    """The exact recorded outcome of one cross-row selection.

    ``NONE`` records an exact empty scan (no event reference);
    ``CLAIMED``/``EXPIRED`` record the one transition event the
    selection applied. Kept as simple constants rather than an enum so
    the decoder never coerces a raw string into an outcome.
    """

    NONE = "none"
    CLAIMED = "claimed"
    EXPIRED = "expired"


#: The outcome spellings a persisted row may declare.
JOB_DUE_SELECTION_OUTCOMES = frozenset(
    {JobDueSelectionOutcome.NONE, JobDueSelectionOutcome.CLAIMED,
     JobDueSelectionOutcome.EXPIRED}
)


@dataclass(frozen=True, slots=True)
class JobDueSelectionRequest:
    """One immutable cross-row selection request; fail-closed.

    Carries only the global selection idempotency key, the exact UTC
    occurrence time, the explicit claim lease triple, and the explicit
    deadline classification. The lease must be strictly after the
    occurrence; whether it also fits the selected job's immutable
    deadline is decided by the pure kernel against the selected
    snapshot, and is never clipped, shortened, normalized, or inferred.
    """

    idempotency_key: str
    occurred_at: datetime
    lease_owner: str
    claim_token: str
    lease_until: datetime
    error_classification: ErrorClassification

    def __post_init__(self) -> None:
        require_text("idempotency_key", self.idempotency_key)
        require_utc("occurred_at", self.occurred_at)
        require_text("lease_owner", self.lease_owner)
        require_text("claim_token", self.claim_token)
        require_utc("lease_until", self.lease_until)
        if self.lease_until <= self.occurred_at:
            raise ValueError("lease_until must be after occurred_at")
        if not isinstance(self.error_classification, ErrorClassification):
            raise ValueError(
                "error_classification must be an ErrorClassification"
            )
        if (
            self.error_classification.error_class
            is not ErrorClass.DEADLINE_EXPIRED
        ):
            raise ValueError(
                "the selection classification must be exactly "
                "DEADLINE_EXPIRED"
            )


@dataclass(frozen=True, slots=True)
class JobDueSelectionRecord:
    """One immutable typed read of a persisted selection row.

    Construction validates the row anchors only — the key, the key's
    agreement with the frozen request, the outcome spelling, the
    outcome/reference pairing, and the actual-UTC recording time; the
    strict payload, fingerprint, and request proofs live in the decoder.
    """

    id: int
    idempotency_key: str
    fingerprint: str
    request: JobDueSelectionRequest
    outcome: str
    event_id: int | None
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.id) is not int or self.id < 1:
            raise ValueError("id must be a positive integer")
        require_text("idempotency_key", self.idempotency_key)
        require_hex64("fingerprint", self.fingerprint)
        if not isinstance(self.request, JobDueSelectionRequest):
            raise ValueError("request must be a JobDueSelectionRequest")
        # Identity anchor: the record's key column and the frozen
        # request are the same selection.
        if self.idempotency_key != self.request.idempotency_key:
            raise ValueError(
                "request idempotency_key does not match the selection"
            )
        if self.outcome not in JOB_DUE_SELECTION_OUTCOMES:
            raise ValueError("outcome must be an exact selection outcome")
        if self.outcome == JobDueSelectionOutcome.NONE:
            if self.event_id is not None:
                raise ValueError("a none outcome references no event")
        elif type(self.event_id) is not int or self.event_id < 1:
            raise ValueError("a recorded outcome references exactly one event")
        require_utc("recorded_at", self.recorded_at)


def is_due_selection_eligible(job: DomainJob, occurred_at: datetime) -> bool:
    """Whether ``job`` is eligible inside one exact snapshot scan.

    Eligibility is only: (1) deadline-expired — status is ``scheduled``,
    ``claimed``, or ``running`` and ``deadline_at <= occurred_at``; or
    (2) due-to-claim — status is ``scheduled``,
    ``scheduled_at <= occurred_at < deadline_at``, and
    ``attempt_count < max_attempts``. Pre-deadline ``claimed``/``running``
    jobs are never eligible even with an expired lease (exact-job
    reclaim stays the sole recovery authority), a scheduled row with an
    exhausted attempt budget waits untouched until its deadline, and
    terminal rows are never eligible. Comparisons are decoded Python
    UTC datetimes; no SQL time predicate can hide a row.
    """
    status = job.status
    if status not in (
        JobStatus.SCHEDULED,
        JobStatus.CLAIMED,
        JobStatus.RUNNING,
    ):
        return False
    if job.deadline_at <= occurred_at:
        return True
    return (
        status is JobStatus.SCHEDULED
        and job.scheduled_at <= occurred_at
        and job.attempt_count < job.max_attempts
    )


def due_selection_order_key(job: DomainJob) -> tuple[datetime, datetime, str]:
    """The deterministic total order shared by every selection decision.

    ``(deadline_at, scheduled_at, job_id)``. Because every expired
    deadline is at or before ``occurred_at`` and every claimable
    deadline is after it, hard-deadline terminalization necessarily
    outranks claiming; the tie breakers are structural and
    deterministic only. No job-type priority, lane, fairness, capacity,
    caller-order, or random choice participates.
    """
    return (job.deadline_at, job.scheduled_at, job.identity.job_id)


def job_due_selection_semantic_fingerprint(
    request: JobDueSelectionRequest,
) -> str:
    """Fingerprint the full semantic content of a selection request.

    Every semantic field participates except the idempotency key: the
    UTC occurrence time, the lease owner/token/until triple, and the
    error class/scope pair. The payload is schema-tagged and hashed
    through the one canonical JSON serialization, so the same selection
    key replayed with any semantic difference is a typed conflict.
    """
    if not isinstance(request, JobDueSelectionRequest):
        raise TypeError(
            "job_due_selection_semantic_fingerprint requires a "
            "JobDueSelectionRequest"
        )
    payload = {
        "$schema": JOB_DUE_SELECTION_SEMANTIC_SCHEMA,
        "occurred_at": format_utc(request.occurred_at),
        "lease_owner": request.lease_owner,
        "claim_token": request.claim_token,
        "lease_until": format_utc(request.lease_until),
        "error_classification": _error_payload(request.error_classification),
    }
    return sha256_hex(canonical_json(payload))


def encode_selection_request(request: JobDueSelectionRequest) -> str:
    """Freeze the canonical complete request payload text."""
    if not isinstance(request, JobDueSelectionRequest):
        raise TypeError(
            "encode_selection_request requires a JobDueSelectionRequest"
        )
    return canonical_json(_request_payload(request))


def decode_job_due_selection(row: Any) -> JobDueSelectionRecord:
    """Strictly decode one persisted selection row; fail closed on
    anything the encoder would not have produced.

    Corrupt rows are never normalized or repaired. The fixed
    secret-safe rejection is raised only after the value-bearing
    decoder failure has been fully handled, so neither ``__cause__``
    nor ``__context__`` can chain the decoder text into any traceback
    or log rendering.
    """
    try:
        return _decode_selection_record(row)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        # The decoder's rejections can echo rejected stored values
        # (enum, isoformat, and JSON parsers include them). Handling
        # the failure completely before raising keeps every renderer
        # on the fixed secret-safe text below.
        pass
    raise JobDueSelectionCorruption(
        "a persisted job due selection does not reconstruct as a "
        "canonical record of its frozen request and outcome; corrupt "
        "selections are never normalized or repaired"
    )


# -- semantic link validation ---------------------------------------------------


def validate_due_selection_link(
    record: JobDueSelectionRecord,
    event: JobTransitionEventRecord,
    chain: Sequence[JobTransitionEventRecord],
    current: DomainJob,
) -> None:
    """Prove one recorded non-empty outcome against its exact event link.

    The one shared semantic proof of a persisted selection's recorded
    outcome, reused by the repository's replay path and the V3-04B
    authoritative reconstruction: the referenced event's job must carry
    exactly the supplied complete strict event chain and current
    projection (:func:`validate_transition_chain` proves the chain's
    anchors, adjacency, identity, and head), the referenced event must
    be exactly the chain's sole transition recorded under the selection
    key, and the event's command kind, result status, and evidence must
    match the declared outcome and the frozen request — a ``claimed``
    outcome is one ``claim`` command/result carrying the request's
    exact occurrence time and lease triple, and an ``expired`` outcome
    is one ``expire`` command/result carrying the request's exact
    occurrence time and error classification. A ``none`` outcome
    references no event and needs no historical rescan, so it never
    reaches this proof. Every rejection is the typed fixed secret-safe
    corruption failure.
    """
    validate_transition_chain(event.job_id, chain, current)
    matches = [
        item
        for item in chain
        if item.idempotency_key == record.idempotency_key
    ]
    if len(matches) != 1 or matches[0] != event:
        raise JobDueSelectionCorruption(
            "the persisted selection's referenced event is not the "
            "recorded transition of the selection key"
        )
    command = event.command
    request = record.request
    if record.outcome == JobDueSelectionOutcome.CLAIMED:
        if command.kind is not JobTransitionKind.CLAIM:
            raise JobDueSelectionCorruption(
                "the persisted selection outcome does not match the "
                "kind of its referenced transition event"
            )
        if event.result.result_status is not JobStatus.CLAIMED:
            raise JobDueSelectionCorruption(
                "the persisted selection outcome does not match the "
                "result of its referenced transition event"
            )
        if command.occurred_at != request.occurred_at or (
            command.lease_owner,
            command.claim_token,
            command.lease_until,
        ) != (
            request.lease_owner,
            request.claim_token,
            request.lease_until,
        ):
            raise JobDueSelectionCorruption(
                "the referenced transition event was not built from "
                "the frozen selection request"
            )
    else:
        if command.kind is not JobTransitionKind.EXPIRE:
            raise JobDueSelectionCorruption(
                "the persisted selection outcome does not match the "
                "kind of its referenced transition event"
            )
        if event.result.result_status is not JobStatus.EXPIRED:
            raise JobDueSelectionCorruption(
                "the persisted selection outcome does not match the "
                "result of its referenced transition event"
            )
        if (
            command.occurred_at != request.occurred_at
            or command.error_classification != request.error_classification
        ):
            raise JobDueSelectionCorruption(
                "the referenced transition event was not built from "
                "the frozen selection request"
            )


# -- encode -----------------------------------------------------------------


def _request_payload(request: JobDueSelectionRequest) -> dict[str, Any]:
    return {
        "$schema": JOB_DUE_SELECTION_REQUEST_PAYLOAD_SCHEMA,
        "idempotency_key": request.idempotency_key,
        "occurred_at": format_utc(request.occurred_at),
        "lease_owner": request.lease_owner,
        "claim_token": request.claim_token,
        "lease_until": format_utc(request.lease_until),
        "error_classification": _error_payload(request.error_classification),
    }


def _error_payload(
    classification: ErrorClassification,
) -> dict[str, str]:
    return {
        "error_class": classification.error_class.value,
        "error_scope": classification.error_scope.value,
    }


# -- decode -----------------------------------------------------------------


def _decode_selection_record(row: Any) -> JobDueSelectionRecord:
    row_id = _row_int(row, "id")
    idempotency_key = _row_text(row, "idempotency_key")
    fingerprint = _row_text(row, "fingerprint")
    require_hex64("fingerprint", fingerprint)
    outcome = _row_text(row, "outcome")
    event_id_value = row["event_id"]
    event_id: int | None
    if event_id_value is not None:
        event_id = _typed_int("event_id", event_id_value)
    else:
        event_id = None
    recorded_at = parse_exact_utc("recorded_at", _row_text(row, "recorded_at"))
    request = _decode_request(_load_payload(row, "request_json"))
    # The payload's key and the row's key column are the same selection.
    if request.idempotency_key != idempotency_key:
        raise ValueError("payload key does not match the selection key column")
    # Canonical spelling: the reconstructed request must re-encode to
    # the exact stored text.
    if canonical_json(_request_payload(request)) != _row_text(row, "request_json"):
        raise ValueError("request payload is not canonical")
    # The stored fingerprint must be exactly the recomputed semantics of
    # the frozen request.
    if job_due_selection_semantic_fingerprint(request) != fingerprint:
        raise ValueError("fingerprint does not match the request payload")
    return JobDueSelectionRecord(
        id=row_id,
        idempotency_key=idempotency_key,
        fingerprint=fingerprint,
        request=request,
        outcome=outcome,
        event_id=event_id,
        recorded_at=recorded_at,
    )


def _decode_request(payload: dict[str, Any]) -> JobDueSelectionRequest:
    _require_keys("selection request", payload, _REQUEST_PAYLOAD_KEYS)
    _require_schema(payload, JOB_DUE_SELECTION_REQUEST_PAYLOAD_SCHEMA)
    return JobDueSelectionRequest(
        idempotency_key=_payload_text(payload, "idempotency_key"),
        occurred_at=_payload_utc(payload, "occurred_at"),
        lease_owner=_payload_text(payload, "lease_owner"),
        claim_token=_payload_text(payload, "claim_token"),
        lease_until=_payload_utc(payload, "lease_until"),
        error_classification=_decode_error(payload["error_classification"]),
    )


def _decode_error(payload: Any) -> ErrorClassification:
    if not isinstance(payload, dict):
        raise ValueError("error_classification must be an object")
    if set(payload) != _ERROR_KEYS:
        raise ValueError("error_classification has an unknown field set")
    return ErrorClassification(
        error_class=ErrorClass(payload["error_class"]),
        error_scope=ErrorScope(payload["error_scope"]),
    )


def _load_payload(row: Any, name: str) -> dict[str, Any]:
    payload = json.loads(_row_text(row, name))
    if not isinstance(payload, dict):
        raise ValueError(f"{name} must be a JSON object")
    return payload


def _require_keys(name: str, payload: dict[str, Any], keys: frozenset[str]) -> None:
    if set(payload) != keys:
        raise ValueError(f"{name} payload has an unknown field set")


def _require_schema(payload: dict[str, Any], schema: str) -> None:
    if payload["$schema"] != schema:
        raise ValueError("payload carries an unknown schema tag")


def _payload_text(payload: dict[str, Any], name: str) -> str:
    value = payload[name]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    return value


def _payload_utc(payload: dict[str, Any], name: str) -> datetime:
    return parse_exact_utc(name, _payload_text(payload, name))


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(f"persisted job_due_selections.{name} must be text")
    return value


def _row_int(row: Any, name: str) -> int:
    return _typed_int(name, row[name])


def _typed_int(name: str, value: Any) -> int:
    if type(value) is not int:
        raise ValueError(f"persisted job_due_selections.{name} must be an integer")
    return value
