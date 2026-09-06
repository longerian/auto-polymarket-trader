"""Canonical transition-event codec for the V3-02C2 job store.

This module owns the deterministic serialization half of the job
transition ledger: the schema-tagged canonical payloads that freeze one
complete prior ``DomainJob`` snapshot, one complete ``JobTransition``
command, and one complete ``JobTransitionResult`` per event; the
semantic fingerprint that hashes every command field except the
idempotency key; the immutable typed
``JobTransitionEventRecord`` read model; the strict fail-closed decoder
that refuses anything the encoder would not have produced; and the pure
chain validation that proves anchors, identity, adjacency, immutable
fields, and head-projection agreement across one job's full ordered
event history.

Every payload field participates in exactly one canonical
serialization: encode is ``canonical_json`` over a plain tagged dict,
and decode re-encodes the reconstructed domain values and requires the
exact stored text back — so unknown or missing fields, non-integral or
boolean counters, non-UTC or malformed timestamps, malformed hashes,
unknown schema tags or versions, duplicate keys, unsorted keys,
whitespace, escaped unicode, and any other noncanonical spelling fail
closed. The decoder additionally recomputes the command fingerprint and
re-runs the pure B2 kernel (``apply_job_transition``) over the decoded
prior snapshot and command, requiring the originally recorded result
exactly: a stored event can never attest a transition the kernel
rejects.

Failures surface as the typed secret-safe ``JobEventCorruption``
with value-bearing exception chaining suppressed — the fixed message
never echoes ids, keys, refs, tokens, hashes, payloads, or SQLite text,
and neither ``__cause__`` nor ``__context__`` can carry a value-bearing
rejection into any traceback or log rendering. The module imports only
the standard library, ``trader.jobs``, and its own
``trader.persistence`` contracts; it performs no I/O and owns no
transaction, connection, or policy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    JobTransitionResult,
    apply_job_transition,
)
from trader.persistence.errors import JobEventCorruption
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
    parse_exact_utc,
    require_hex64,
    require_text,
    sha256_hex,
)

#: Semantic fingerprint schema tag for B2 transition commands.
JOB_TRANSITION_SEMANTIC_SCHEMA = "v3.job-transition.semantic.v1"

#: Schema version stamped on every persisted job transition event.
JOB_TRANSITION_EVENT_SCHEMA_VERSION = 1

#: Canonical payload schema tags, one per frozen payload kind.
JOB_SNAPSHOT_PAYLOAD_SCHEMA = "v3.domain-job.snapshot.v1"
JOB_TRANSITION_COMMAND_PAYLOAD_SCHEMA = "v3.job-transition.command.v1"
JOB_TRANSITION_RESULT_PAYLOAD_SCHEMA = "v3.job-transition.result.v1"

_SNAPSHOT_KEYS = frozenset(
    {
        "$schema",
        "job_id",
        "job_type",
        "subject_type",
        "subject_id",
        "idempotency_key",
        "status",
        "scheduled_at",
        "deadline_at",
        "created_at",
        "attempt_count",
        "max_attempts",
        "input_ref",
        "input_hash",
        "lease_owner",
        "claim_token",
        "lease_until",
        "output_ref",
        "output_hash",
        "error_classification",
        "runtime_ref",
        "started_at",
        "completed_at",
    }
)
_COMMAND_KEYS = frozenset(
    {
        "$schema",
        "kind",
        "idempotency_key",
        "expected_attempt_count",
        "occurred_at",
        "lease_owner",
        "claim_token",
        "lease_until",
        "runtime_ref",
        "output_ref",
        "output_hash",
        "error_classification",
    }
)
_RESULT_KEYS = frozenset(
    {
        "$schema",
        "job",
        "kind",
        "prior_status",
        "result_status",
        "prior_attempt_count",
        "result_attempt_count",
        "idempotency_key",
        "occurred_at",
        "output_ref",
        "output_hash",
        "error_classification",
        "runtime_ref",
    }
)
_ERROR_KEYS = frozenset({"error_class", "error_scope"})


@dataclass(frozen=True, slots=True)
class JobTransitionEventRecord:
    """One immutable typed read of a persisted transition event.

    Binds the event schema version, job id, per-job sequence, the
    command idempotency key, the semantic fingerprint, the complete
    prior snapshot, the complete command, the complete recorded result,
    and the UTC recording timestamp. Construction validates types and
    the identity anchors only; the strict payload, fingerprint, kernel,
    and chain proofs live in the decoder and the chain validator.
    """

    schema_version: int
    job_id: str
    sequence: int
    idempotency_key: str
    fingerprint: str
    prior_job: DomainJob
    command: JobTransition
    result: JobTransitionResult
    recorded_at: datetime

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version < 1:
            raise ValueError("schema_version must be a positive integer")
        require_text("job_id", self.job_id)
        if type(self.sequence) is not int or self.sequence < 1:
            raise ValueError("sequence must be a positive integer")
        require_text("idempotency_key", self.idempotency_key)
        require_hex64("fingerprint", self.fingerprint)
        if not isinstance(self.prior_job, DomainJob):
            raise ValueError("prior_job must be a DomainJob")
        if not isinstance(self.command, JobTransition):
            raise ValueError("command must be a JobTransition")
        if not isinstance(self.result, JobTransitionResult):
            raise ValueError("result must be a JobTransitionResult")
        if not isinstance(self.recorded_at, datetime):
            raise ValueError("recorded_at must be a datetime")
        if self.recorded_at.utcoffset() != timedelta(0):
            raise ValueError("recorded_at must be an actual UTC datetime")
        # Identity anchors: one event is about exactly one job and one
        # command key across its prior snapshot and recorded result.
        if self.prior_job.identity.job_id != self.job_id:
            raise ValueError("prior_job identity does not match job_id")
        if self.result.job.identity.job_id != self.job_id:
            raise ValueError("result job identity does not match job_id")
        if self.result.idempotency_key != self.idempotency_key:
            raise ValueError("result idempotency_key does not match the event")


def job_transition_semantic_fingerprint(command: JobTransition) -> str:
    """Fingerprint the full semantic content of a B2 transition command.

    Every command field participates except the idempotency key: the
    kind, the exact expected attempt count, the UTC occurrence time,
    the lease owner/token/until triple, the runtime ref, the paired
    output ref/hash, and the error class/scope pair. Unlike the
    candidate transition fingerprint, the occurrence time is semantic
    here — the C2 contract permits a replayed key to differ in nothing
    but the key itself, so any field difference is a conflict. The
    payload is schema-tagged and hashed through the one canonical JSON
    serialization.
    """
    payload = {
        "$schema": JOB_TRANSITION_SEMANTIC_SCHEMA,
        "event_schema_version": JOB_TRANSITION_EVENT_SCHEMA_VERSION,
        "kind": command.kind.value,
        "expected_attempt_count": command.expected_attempt_count,
        "occurred_at": format_utc(command.occurred_at),
        "lease_owner": command.lease_owner,
        "claim_token": command.claim_token,
        "lease_until": _format_optional_utc(command.lease_until),
        "runtime_ref": command.runtime_ref,
        "output_ref": command.output_ref,
        "output_hash": command.output_hash,
        "error_classification": _error_payload(command.error_classification),
    }
    return sha256_hex(canonical_json(payload))


def encode_event_payloads(
    prior_job: DomainJob,
    command: JobTransition,
    result: JobTransitionResult,
) -> tuple[str, str, str]:
    """Freeze the three canonical payload texts for one event."""
    return (
        canonical_json(_snapshot_payload(prior_job)),
        canonical_json(_command_payload(command)),
        canonical_json(_result_payload(result)),
    )


def decode_job_transition_event(row: Any) -> JobTransitionEventRecord:
    """Strictly decode one persisted event row; fail closed on anything
    the encoder would not have produced.

    Corrupt rows are never normalized or repaired. The fixed
    secret-safe rejection is raised only after the value-bearing
    decoder failure has been fully handled, so neither ``__cause__``
    nor ``__context__`` can chain the decoder text into any traceback
    or log rendering.
    """
    try:
        return _decode_event_record(row)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        # The decoder's rejections can echo rejected stored values
        # (enum, isoformat, and JSON parsers include them). Handling
        # the failure completely before raising keeps every renderer
        # on the fixed secret-safe text below.
        pass
    raise JobEventCorruption(
        "a persisted job transition event does not reconstruct as a "
        "canonical record of a kernel-accepted transition; corrupt "
        "events are never normalized or repaired"
    )


def validate_transition_chain(
    job_id: str,
    records: Any,
    current: DomainJob,
) -> None:
    """Prove the full ordered event chain agrees with itself and the
    current projection.

    Anchors: the first event's prior snapshot must be exactly the
    initially reachable scheduled snapshot the create path accepts.
    Adjacency: sequences are exactly 1..n with no gaps. Identity: every
    record belongs to ``job_id``. Continuity: each event's prior
    snapshot equals the previous event's result snapshot, which also
    proves the immutable fields never changed across the chain. Head:
    the current projection equals the last result snapshot — and with
    no events at all, the projection must still be the initial
    snapshot. Every rejection is fixed secret-safe text.
    """
    sequence = 1
    prior_snapshot: DomainJob | None = None
    for record in records:
        if record.job_id != job_id:
            raise JobEventCorruption(
                "a persisted job transition event chain contains an "
                "event bound to a different job id"
            )
        if record.sequence != sequence:
            raise JobEventCorruption(
                "the persisted job transition event chain is not the "
                "exact per-job sequence 1..n without gaps"
            )
        if prior_snapshot is None:
            if not is_initially_reachable_snapshot(record.prior_job):
                raise JobEventCorruption(
                    "the first persisted job transition event is not "
                    "anchored on the initially reachable scheduled "
                    "snapshot the create path accepts"
                )
        elif record.prior_job != prior_snapshot:
            raise JobEventCorruption(
                "a persisted job transition event does not continue "
                "the previous event's result snapshot; the chain is "
                "never silently re-linked"
            )
        prior_snapshot = record.result.job
        sequence += 1
    if prior_snapshot is None:
        if not is_initially_reachable_snapshot(current):
            raise JobEventCorruption(
                "the job projection carries lifecycle evidence with no "
                "persisted transition events"
            )
    elif current != prior_snapshot:
        raise JobEventCorruption(
            "the current job projection does not match the head of its "
            "persisted transition event chain"
        )


def is_initially_reachable_snapshot(job: DomainJob) -> bool:
    """Whether ``job`` is exactly a snapshot ``create`` accepts.

    The B1 constructor already proves a ``scheduled`` snapshot carries
    no lease/start/completion/output/error evidence; the create path
    additionally requires a fresh attempt budget and no operational
    runtime provenance.
    """
    return (
        job.status is JobStatus.SCHEDULED
        and job.attempt_count == 0
        and job.runtime_ref is None
    )


# -- encode -----------------------------------------------------------------


def _snapshot_payload(job: DomainJob) -> dict[str, Any]:
    return {
        "$schema": JOB_SNAPSHOT_PAYLOAD_SCHEMA,
        "job_id": job.identity.job_id,
        "job_type": job.identity.job_type,
        "subject_type": job.identity.subject_type.value,
        "subject_id": job.identity.subject_id,
        "idempotency_key": job.identity.idempotency_key,
        "status": job.status.value,
        "scheduled_at": format_utc(job.scheduled_at),
        "deadline_at": format_utc(job.deadline_at),
        "created_at": format_utc(job.created_at),
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "input_ref": job.input_ref,
        "input_hash": job.input_hash,
        "lease_owner": job.lease_owner,
        "claim_token": job.claim_token,
        "lease_until": _format_optional_utc(job.lease_until),
        "output_ref": job.output_ref,
        "output_hash": job.output_hash,
        "error_classification": _error_payload(job.error_classification),
        "runtime_ref": job.runtime_ref,
        "started_at": _format_optional_utc(job.started_at),
        "completed_at": _format_optional_utc(job.completed_at),
    }


def _command_payload(command: JobTransition) -> dict[str, Any]:
    return {
        "$schema": JOB_TRANSITION_COMMAND_PAYLOAD_SCHEMA,
        "kind": command.kind.value,
        "idempotency_key": command.idempotency_key,
        "expected_attempt_count": command.expected_attempt_count,
        "occurred_at": format_utc(command.occurred_at),
        "lease_owner": command.lease_owner,
        "claim_token": command.claim_token,
        "lease_until": _format_optional_utc(command.lease_until),
        "runtime_ref": command.runtime_ref,
        "output_ref": command.output_ref,
        "output_hash": command.output_hash,
        "error_classification": _error_payload(command.error_classification),
    }


def _result_payload(result: JobTransitionResult) -> dict[str, Any]:
    return {
        "$schema": JOB_TRANSITION_RESULT_PAYLOAD_SCHEMA,
        "job": _snapshot_payload(result.job),
        "kind": result.kind.value,
        "prior_status": result.prior_status.value,
        "result_status": result.result_status.value,
        "prior_attempt_count": result.prior_attempt_count,
        "result_attempt_count": result.result_attempt_count,
        "idempotency_key": result.idempotency_key,
        "occurred_at": format_utc(result.occurred_at),
        "output_ref": result.output_ref,
        "output_hash": result.output_hash,
        "error_classification": _error_payload(result.error_classification),
        "runtime_ref": result.runtime_ref,
    }


def _error_payload(
    classification: ErrorClassification | None,
) -> dict[str, str] | None:
    if classification is None:
        return None
    return {
        "error_class": classification.error_class.value,
        "error_scope": classification.error_scope.value,
    }


def _format_optional_utc(moment: datetime | None) -> str | None:
    return None if moment is None else format_utc(moment)


# -- decode -----------------------------------------------------------------


def _decode_event_record(row: Any) -> JobTransitionEventRecord:
    schema_version = _row_int(row, "schema_version")
    if schema_version != JOB_TRANSITION_EVENT_SCHEMA_VERSION:
        raise ValueError("unknown job transition event schema version")
    job_id = _row_text(row, "job_id")
    sequence = _row_int(row, "sequence")
    if sequence < 1:
        raise ValueError("sequence must be positive")
    idempotency_key = _row_text(row, "idempotency_key")
    fingerprint = _row_text(row, "fingerprint")
    require_hex64("fingerprint", fingerprint)
    prior_job = _decode_snapshot(_load_payload(row, "prior_job_json"))
    command = _decode_command(_load_payload(row, "command_json"))
    result = _decode_result(_load_payload(row, "result_json"))
    recorded_at = parse_exact_utc("recorded_at", _row_text(row, "recorded_at"))
    # The typed columns must agree with the frozen payloads they
    # summarize; a divergence is corruption, not a repair candidate.
    if _row_text(row, "prior_status") != result.prior_status.value:
        raise ValueError("prior_status column does not match the payload")
    if _row_text(row, "result_status") != result.result_status.value:
        raise ValueError("result_status column does not match the payload")
    if _row_int(row, "prior_attempt_count") != result.prior_attempt_count:
        raise ValueError("prior_attempt_count column does not match")
    if _row_int(row, "result_attempt_count") != result.result_attempt_count:
        raise ValueError("result_attempt_count column does not match")
    # Canonical spelling: the reconstructed domain values must
    # re-encode to the exact stored text.
    if canonical_json(_snapshot_payload(prior_job)) != _row_text(row, "prior_job_json"):
        raise ValueError("prior job payload is not canonical")
    if canonical_json(_command_payload(command)) != _row_text(row, "command_json"):
        raise ValueError("command payload is not canonical")
    if canonical_json(_result_payload(result)) != _row_text(row, "result_json"):
        raise ValueError("result payload is not canonical")
    # The stored fingerprint must be exactly the recomputed semantics of
    # the frozen command.
    if job_transition_semantic_fingerprint(command) != fingerprint:
        raise ValueError("fingerprint does not match the command payload")
    # The kernel must accept the frozen prior+command and must have
    # produced exactly the frozen result.
    if apply_job_transition(prior_job, command) != result:
        raise ValueError("the kernel does not reproduce the stored result")
    return JobTransitionEventRecord(
        schema_version=schema_version,
        job_id=job_id,
        sequence=sequence,
        idempotency_key=idempotency_key,
        fingerprint=fingerprint,
        prior_job=prior_job,
        command=command,
        result=result,
        recorded_at=recorded_at,
    )


def _load_payload(row: Any, name: str) -> dict[str, Any]:
    payload = json.loads(_row_text(row, name))
    if not isinstance(payload, dict):
        raise ValueError(f"{name} must be a JSON object")
    return payload


def _decode_snapshot(payload: dict[str, Any]) -> DomainJob:
    _require_keys("snapshot", payload, _SNAPSHOT_KEYS)
    _require_schema(payload, JOB_SNAPSHOT_PAYLOAD_SCHEMA)
    classification = _decode_error(payload["error_classification"])
    return DomainJob(
        identity=JobIdentity(
            job_id=_payload_text(payload, "job_id"),
            job_type=_payload_text(payload, "job_type"),
            subject_type=JobSubjectType(_payload_text(payload, "subject_type")),
            subject_id=_payload_text(payload, "subject_id"),
            idempotency_key=_payload_text(payload, "idempotency_key"),
        ),
        status=JobStatus(_payload_text(payload, "status")),
        scheduled_at=_payload_utc(payload, "scheduled_at"),
        deadline_at=_payload_utc(payload, "deadline_at"),
        created_at=_payload_utc(payload, "created_at"),
        attempt_count=_payload_int(payload, "attempt_count"),
        max_attempts=_payload_int(payload, "max_attempts"),
        input_ref=_payload_text(payload, "input_ref"),
        input_hash=_payload_text(payload, "input_hash"),
        lease_owner=_payload_optional_text(payload, "lease_owner"),
        claim_token=_payload_optional_text(payload, "claim_token"),
        lease_until=_payload_optional_utc(payload, "lease_until"),
        output_ref=_payload_optional_text(payload, "output_ref"),
        output_hash=_payload_optional_text(payload, "output_hash"),
        error_classification=classification,
        runtime_ref=_payload_optional_text(payload, "runtime_ref"),
        started_at=_payload_optional_utc(payload, "started_at"),
        completed_at=_payload_optional_utc(payload, "completed_at"),
    )


def _decode_command(payload: dict[str, Any]) -> JobTransition:
    _require_keys("command", payload, _COMMAND_KEYS)
    _require_schema(payload, JOB_TRANSITION_COMMAND_PAYLOAD_SCHEMA)
    return JobTransition(
        kind=JobTransitionKind(_payload_text(payload, "kind")),
        idempotency_key=_payload_text(payload, "idempotency_key"),
        expected_attempt_count=_payload_int(payload, "expected_attempt_count"),
        occurred_at=_payload_utc(payload, "occurred_at"),
        lease_owner=_payload_optional_text(payload, "lease_owner"),
        claim_token=_payload_optional_text(payload, "claim_token"),
        lease_until=_payload_optional_utc(payload, "lease_until"),
        runtime_ref=_payload_optional_text(payload, "runtime_ref"),
        output_ref=_payload_optional_text(payload, "output_ref"),
        output_hash=_payload_optional_text(payload, "output_hash"),
        error_classification=_decode_error(payload["error_classification"]),
    )


def _decode_result(payload: dict[str, Any]) -> JobTransitionResult:
    _require_keys("result", payload, _RESULT_KEYS)
    _require_schema(payload, JOB_TRANSITION_RESULT_PAYLOAD_SCHEMA)
    return JobTransitionResult(
        job=_decode_snapshot(payload["job"]),
        kind=JobTransitionKind(_payload_text(payload, "kind")),
        prior_status=JobStatus(_payload_text(payload, "prior_status")),
        result_status=JobStatus(_payload_text(payload, "result_status")),
        prior_attempt_count=_payload_int(payload, "prior_attempt_count"),
        result_attempt_count=_payload_int(payload, "result_attempt_count"),
        idempotency_key=_payload_text(payload, "idempotency_key"),
        occurred_at=_payload_utc(payload, "occurred_at"),
        output_ref=_payload_optional_text(payload, "output_ref"),
        output_hash=_payload_optional_text(payload, "output_hash"),
        error_classification=_decode_error(payload["error_classification"]),
        runtime_ref=_payload_optional_text(payload, "runtime_ref"),
    )


def _decode_error(payload: Any) -> ErrorClassification | None:
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise ValueError("error_classification must be an object or null")
    if set(payload) != _ERROR_KEYS:
        raise ValueError("error_classification has an unknown field set")
    return ErrorClassification(
        error_class=ErrorClass(payload["error_class"]),
        error_scope=ErrorScope(payload["error_scope"]),
    )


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


def _payload_optional_text(payload: dict[str, Any], name: str) -> str | None:
    value = payload[name]
    if value is None:
        return None
    return _payload_text(payload, name)


def _payload_int(payload: dict[str, Any], name: str) -> int:
    value = payload[name]
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
    return value


def _payload_utc(payload: dict[str, Any], name: str) -> datetime:
    return parse_exact_utc(name, _payload_text(payload, name))


def _payload_optional_utc(payload: dict[str, Any], name: str) -> datetime | None:
    value = payload[name]
    if value is None:
        return None
    return parse_exact_utc(name, _payload_text(payload, name))


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(f"persisted job_transition_events.{name} must be text")
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(f"persisted job_transition_events.{name} must be an integer")
    return value
