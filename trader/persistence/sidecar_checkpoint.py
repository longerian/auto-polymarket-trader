"""Canonical V3-04V1 daily-review sidecar checkpoint codec.

This module owns the deterministic serialization half of the sidecar
boundary: the immutable parent-job fingerprint taken at occurrence
registration (the complete ``JobIdentity``, the scheduled/deadline/
created timestamps, ``max_attempts``, and the input ref/hash — never
the lifecycle-owned status, attempts, lease, runtime, output, error,
start, or completion evidence), the checkpoint semantic fingerprint
(SHA-256 over a domain-separated, versioned canonical payload of
occurrence/job identity, sequence, phase/kind, operation key,
authorized attempt, occurrence time, predecessor id/fingerprint, and
the complete ordered evidence tuple — excluding the checkpoint id, the
command idempotency key, and the store-observed ``recorded_at``), the
opaque deterministic checkpoint id (SHA-256 over a separate
domain-separated canonical tuple of occurrence id, command key, and
semantic fingerprint, with an opaque fixed prefix; delimiter
concatenation is forbidden), the canonical evidence JSON, the strict
fail-closed row decoders, and the pure chain validator that proves the
fixed order, the lineage binding, the operation-key rule, and the
authorized-attempt bounds across one occurrence's complete ordered
checkpoint history.

Decoding rejects anything the encoder would not have produced:
noncanonical or unparsable evidence JSON, duplicate or conflicting
refs, wrong types/enums/versions, non-integral or boolean counters,
non-UTC or noncanonical timestamps, digests that are not exactly the
recomputed semantics, ids that are not exactly the derived identity,
predecessor links that do not bind the immediately preceding record by
both id and fingerprint, sequences that are not the exact prefix
``1..n`` of the fixed chain, and authorized attempts that decrease or
exceed the parent job's current attempt count. Corrupt or noncanonical
rows raise the typed secret-safe corruption with value-bearing
exception chaining suppressed — the fixed message never echoes ids,
keys, refs, tokens, hashes, payloads, or SQLite text, and neither
``__cause__`` nor ``__context__`` can carry a value-bearing rejection
into any traceback or log rendering. Nothing is normalized, inferred,
or repaired. The module imports only the standard library and
``trader.jobs``/``trader.persistence`` contracts; it performs no I/O
and owns no transaction, connection, or policy.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, NoReturn

from trader.jobs import (
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarOccurrence,
    DomainJob,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
)
from trader.persistence.errors import (
    SidecarCheckpointCorruption,
    SidecarOccurrenceCorruption,
)
from trader.persistence.serialization import (
    canonical_json,
    format_utc,
    parse_exact_utc,
    require_hex64,
    require_text,
    sha256_hex,
)

#: Domain-separation tag for the immutable parent-job fingerprint.
SIDECAR_PARENT_FINGERPRINT_SCHEMA = "v3.daily-review-sidecar.parent-job.v1"

#: Domain-separation tag for the checkpoint semantic fingerprint.
SIDECAR_CHECKPOINT_SEMANTIC_SCHEMA = "v3.daily-review-sidecar.checkpoint.semantic.v1"

#: Domain-separation tag for the derived checkpoint identity tuple.
SIDECAR_CHECKPOINT_IDENTITY_SCHEMA = "v3.daily-review-sidecar.checkpoint.identity.v1"

#: Opaque fixed prefix of every derived checkpoint id.
SIDECAR_CHECKPOINT_ID_PREFIX = "drscp_"

_HEX_DIGITS = frozenset("0123456789abcdef")

_EVIDENCE_KEYS = frozenset({"ref", "sha256"})


def daily_review_sidecar_parent_fingerprint(job: DomainJob) -> str:
    """Fingerprint every immutable parent-job field of one occurrence.

    SHA-256 over the domain-separated, versioned canonical payload of
    the complete ``JobIdentity`` (job id/type/subject type/subject id/
    idempotency key), the scheduled/deadline/created timestamps,
    ``max_attempts``, and the input ref/hash. Status, current attempt,
    lease, runtime ref, output/error evidence, started time, and
    completed time are intentionally excluded because the job lifecycle
    changes them; a mutated immutable field changes the fingerprint and
    is never a new occurrence truth.
    """

    identity = job.identity
    payload = {
        "$schema": SIDECAR_PARENT_FINGERPRINT_SCHEMA,
        "occurrence_schema_version": SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        "job_id": identity.job_id,
        "job_type": identity.job_type,
        "subject_type": identity.subject_type.value,
        "subject_id": identity.subject_id,
        "idempotency_key": identity.idempotency_key,
        "scheduled_at": format_utc(job.scheduled_at),
        "deadline_at": format_utc(job.deadline_at),
        "created_at": format_utc(job.created_at),
        "max_attempts": job.max_attempts,
        "input_ref": job.input_ref,
        "input_hash": job.input_hash,
    }
    return sha256_hex(canonical_json(payload))


def sidecar_checkpoint_semantic_fingerprint(
    *,
    occurrence_id: str,
    parent_job_id: str,
    sequence: int,
    phase: SidecarPhase,
    kind: SidecarCheckpointKind,
    operation_key: str,
    authorized_attempt_count: int,
    occurred_at: datetime,
    predecessor_checkpoint_id: str | None,
    predecessor_fingerprint: str | None,
    evidence: tuple[SidecarEvidenceRef, ...],
) -> str:
    """Fingerprint the complete semantic content of one checkpoint.

    Every boundary semantic participates: the occurrence/job identity,
    the fixed sequence, the phase/kind, the operation key, the
    authorized attempt count, the occurrence time, the predecessor
    id/fingerprint pair, and the complete ordered evidence tuple. The
    checkpoint id, the command idempotency key, and the store-observed
    ``recorded_at`` are excluded — replay time and derived identity
    never change semantics.
    """

    payload = {
        "$schema": SIDECAR_CHECKPOINT_SEMANTIC_SCHEMA,
        "checkpoint_schema_version": SIDECAR_CHECKPOINT_SCHEMA_VERSION,
        "occurrence_id": occurrence_id,
        "parent_job_id": parent_job_id,
        "sequence": sequence,
        "phase": phase.value,
        "kind": kind.value,
        "operation_key": operation_key,
        "authorized_attempt_count": authorized_attempt_count,
        "occurred_at": format_utc(occurred_at),
        "predecessor_checkpoint_id": predecessor_checkpoint_id,
        "predecessor_fingerprint": predecessor_fingerprint,
        "evidence": _evidence_payload(evidence),
    }
    return sha256_hex(canonical_json(payload))


def sidecar_command_semantic_fingerprint(
    command: SidecarCheckpointCommand,
    *,
    parent_job_id: str,
    sequence: int,
    predecessor_fingerprint: str | None,
) -> str:
    """Fingerprint one command's semantics at its recorded chain position.

    The command's ``occurrence_id`` is the identity/binding of the
    occurrence it targets and participates in the fingerprint exactly
    as stored; the command's ``expected_attempt_count`` is the
    authorized attempt the append would record, and the predecessor
    fingerprint is the stored head's (a command carries only the
    predecessor id); every other semantic field comes from the command
    itself. An exact re-issue of the original command reconstructs the
    stored fingerprint even after the parent job later advanced.
    """

    return sidecar_checkpoint_semantic_fingerprint(
        occurrence_id=command.occurrence_id,
        parent_job_id=parent_job_id,
        sequence=sequence,
        phase=command.phase,
        kind=command.kind,
        operation_key=command.operation_key,
        authorized_attempt_count=command.expected_attempt_count,
        occurred_at=command.occurred_at,
        predecessor_checkpoint_id=command.predecessor_checkpoint_id,
        predecessor_fingerprint=predecessor_fingerprint,
        evidence=command.evidence,
    )


def derive_sidecar_checkpoint_id(
    occurrence_id: str,
    idempotency_key: str,
    semantic_fingerprint: str,
) -> str:
    """Derive the deterministic opaque checkpoint id for one append.

    SHA-256 over a separate domain-separated canonical tuple of the
    occurrence id, the command idempotency key, and the semantic
    fingerprint, carrying an opaque fixed prefix. The tuple is
    canonical JSON, never delimiter concatenation, so identifier and
    digest boundaries can never alias.
    """

    require_text("occurrence_id", occurrence_id)
    require_text("idempotency_key", idempotency_key)
    require_hex64("semantic_fingerprint", semantic_fingerprint)
    payload = {
        "$schema": SIDECAR_CHECKPOINT_IDENTITY_SCHEMA,
        "occurrence_id": occurrence_id,
        "idempotency_key": idempotency_key,
        "semantic_fingerprint": semantic_fingerprint,
    }
    return SIDECAR_CHECKPOINT_ID_PREFIX + sha256_hex(canonical_json(payload))


def require_sidecar_checkpoint_id(name: str, value: str) -> None:
    """Require one exact derived sidecar checkpoint id.

    Only the exact opaque prefix plus 64 lowercase hex digits is a
    checkpoint id; the fixed rejection never echoes the value.
    """

    prefix = SIDECAR_CHECKPOINT_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived sidecar checkpoint id")


def encode_sidecar_evidence(evidence: tuple[SidecarEvidenceRef, ...]) -> str:
    """Freeze the canonical ordered evidence payload text."""

    return canonical_json(_evidence_payload(evidence))


def decode_sidecar_occurrence_row(row: Any) -> tuple[Any, ...]:
    """Strictly decode one persisted registration row.

    Returns the exact registration tuple ``(occurrence_id,
    occurrence_schema_version, parent_job_id, parent_job_fingerprint,
    registered_at)``. Corrupt rows are never normalized or repaired;
    the fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled.
    """

    try:
        return _decode_registration(row)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    raise SidecarOccurrenceCorruption(
        "a persisted daily-review sidecar occurrence row does not "
        "reconstruct as its canonical frozen registration; corrupt rows "
        "are never normalized or repaired"
    ) from None


def decode_sidecar_checkpoint_row(
    row: Any,
    *,
    occurrence_id: str,
    parent_job_id: str,
) -> SidecarCheckpointRecord:
    """Strictly decode one persisted checkpoint row; fail closed on
    anything the encoder would not have produced.

    The canonical evidence payload, the semantic fingerprint, and the
    derived checkpoint id are all recomputed and must match the stored
    row exactly, and every duplicated column must agree with the
    semantics it summarizes. Corrupt rows are never normalized or
    repaired; the fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled.
    """

    try:
        return _decode_checkpoint(row, occurrence_id, parent_job_id)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    raise SidecarCheckpointCorruption(
        "a persisted daily-review sidecar checkpoint row does not "
        "reconstruct as its canonical frozen semantics; corrupt rows are "
        "never normalized or repaired"
    ) from None


def validate_sidecar_checkpoint_chain(
    records: Any,
    *,
    occurrence_id: str,
    parent_job_id: str,
    parent_job: DomainJob,
) -> None:
    """Prove the complete ordered checkpoint chain of one occurrence.

    Anchors and order: sequences are exactly the prefix ``1..n`` of the
    one fixed phase/kind chain. Identity: every record is bound to the
    occurrence and parent job. Lineage: every record after the first
    binds the immediately preceding record by both checkpoint id and
    semantic fingerprint. Operation keys: each ``completed`` row carries
    its phase ``intent`` row's operation key, and distinct phases carry
    distinct operation keys. Attempts: the authorized attempt count
    never decreases across the chain and never exceeds the parent
    job's current attempt count. Every rejection is fixed secret-safe
    text; nothing is repaired.
    """

    if type(records) is not tuple:
        raise SidecarCheckpointCorruption(
            "a persisted daily-review sidecar checkpoint chain is not a "
            "complete ordered sequence"
        )
    intent_operation_keys: list[str] = []
    previous: SidecarCheckpointRecord | None = None
    for position, record in enumerate(records, start=1):
        if record.sequence != position:
            raise SidecarCheckpointCorruption(
                "a persisted daily-review sidecar checkpoint chain is not "
                "the exact sequence prefix 1..n of the fixed boundaries"
            )
        if (
            record.occurrence_id != occurrence_id
            or record.parent_job_id != parent_job_id
        ):
            raise SidecarCheckpointCorruption(
                "a persisted daily-review sidecar checkpoint record is "
                "bound to a different occurrence or parent job"
            )
        if previous is None:
            if record.predecessor_checkpoint_id is not None:
                raise SidecarCheckpointCorruption(
                    "the first persisted sidecar checkpoint carries a "
                    "predecessor link"
                )
        else:
            if record.predecessor_checkpoint_id != previous.checkpoint_id:
                raise SidecarCheckpointCorruption(
                    "a persisted sidecar checkpoint does not bind the "
                    "immediately preceding checkpoint id"
                )
            if record.predecessor_fingerprint != previous.semantic_fingerprint:
                raise SidecarCheckpointCorruption(
                    "a persisted sidecar checkpoint does not bind the "
                    "immediately preceding checkpoint fingerprint"
                )
            if (
                previous.phase is record.phase
                and previous.kind is SidecarCheckpointKind.INTENT
            ):
                if record.operation_key != previous.operation_key:
                    raise SidecarCheckpointCorruption(
                        "a completed sidecar checkpoint does not carry its "
                        "phase intent's operation key"
                    )
        if record.kind is SidecarCheckpointKind.INTENT:
            for earlier in intent_operation_keys:
                if earlier == record.operation_key:
                    raise SidecarCheckpointCorruption(
                        "two sidecar checkpoint phases share one operation "
                        "key"
                    )
            intent_operation_keys.append(record.operation_key)
        if record.authorized_attempt_count > parent_job.attempt_count:
            raise SidecarCheckpointCorruption(
                "a persisted sidecar checkpoint authorizes an attempt "
                "beyond the parent job's current attempt count"
            )
        if (
            previous is not None
            and record.authorized_attempt_count < previous.authorized_attempt_count
        ):
            raise SidecarCheckpointCorruption(
                "a persisted sidecar checkpoint chain decreases the "
                "authorized attempt count"
            )
        previous = record


def build_sidecar_occurrence(
    *,
    occurrence_id: str,
    parent_job: DomainJob,
    parent_job_fingerprint: str,
    registered_at: datetime,
    checkpoints: tuple[SidecarCheckpointRecord, ...],
) -> DailyReviewSidecarOccurrence:
    """Assemble the public read handoff from proven pieces.

    The pieces are assembled only by read paths that have already
    decoded and validated them; the frozen value constructor adds the
    final binding proof.
    """

    return DailyReviewSidecarOccurrence(
        occurrence_id=occurrence_id,
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=parent_job,
        parent_job_fingerprint=parent_job_fingerprint,
        registered_at=registered_at,
        checkpoints=checkpoints,
    )


# -- encode -----------------------------------------------------------------


def _evidence_payload(
    evidence: tuple[SidecarEvidenceRef, ...],
) -> list[dict[str, str]]:
    return [{"ref": item.ref, "sha256": item.sha256} for item in evidence]


# -- decode -----------------------------------------------------------------


def _decode_registration(row: Any) -> tuple[Any, ...]:
    occurrence_id = _row_text(row, "occurrence_id")
    schema_version = _row_int(row, "occurrence_schema_version")
    if schema_version != SIDECAR_OCCURRENCE_SCHEMA_VERSION:
        raise ValueError("unknown sidecar occurrence schema version")
    parent_job_id = _row_text(row, "parent_job_id")
    fingerprint = _row_text(row, "parent_job_fingerprint")
    require_hex64("parent_job_fingerprint", fingerprint)
    registered_at_text = _row_text(row, "registered_at")
    registered_at = parse_exact_utc("registered_at", registered_at_text)
    if format_utc(registered_at) != registered_at_text:
        raise ValueError("registered_at column is not canonical")
    return (occurrence_id, schema_version, parent_job_id, fingerprint, registered_at)


def _decode_checkpoint(
    row: Any, occurrence_id: str, parent_job_id: str
) -> SidecarCheckpointRecord:
    checkpoint_id = _row_text(row, "checkpoint_id")
    schema_version = _row_int(row, "checkpoint_schema_version")
    if schema_version != SIDECAR_CHECKPOINT_SCHEMA_VERSION:
        raise ValueError("unknown sidecar checkpoint schema version")
    row_occurrence_id = _row_text(row, "occurrence_id")
    if row_occurrence_id != occurrence_id:
        raise ValueError("checkpoint row is bound to a different occurrence")
    sequence = _row_int(row, "sequence")
    phase = SidecarPhase(_row_text(row, "phase"))
    kind = SidecarCheckpointKind(_row_text(row, "kind"))
    idempotency_key = _row_text(row, "idempotency_key")
    operation_key = _row_text(row, "operation_key")
    fingerprint = _row_text(row, "semantic_fingerprint")
    require_hex64("semantic_fingerprint", fingerprint)
    authorized_attempt_count = _row_int(row, "authorized_attempt_count")
    if authorized_attempt_count < 1:
        raise ValueError("authorized_attempt_count must be positive")
    occurred_at_text = _row_text(row, "occurred_at")
    occurred_at = parse_exact_utc("occurred_at", occurred_at_text)
    if format_utc(occurred_at) != occurred_at_text:
        raise ValueError("occurred_at column is not canonical")
    recorded_at_text = _row_text(row, "recorded_at")
    recorded_at = parse_exact_utc("recorded_at", recorded_at_text)
    if format_utc(recorded_at) != recorded_at_text:
        raise ValueError("recorded_at column is not canonical")
    predecessor_checkpoint_id = _optional_row_text(
        row, "predecessor_checkpoint_id"
    )
    predecessor_fingerprint = _optional_row_text(row, "predecessor_fingerprint")
    if predecessor_fingerprint is not None:
        require_hex64("predecessor_fingerprint", predecessor_fingerprint)
    evidence = _decode_evidence(_row_text(row, "evidence_json"))

    if (predecessor_checkpoint_id is None) != (predecessor_fingerprint is None):
        raise ValueError("predecessor columns must be paired")
    recomputed = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id=occurrence_id,
        parent_job_id=parent_job_id,
        sequence=sequence,
        phase=phase,
        kind=kind,
        operation_key=operation_key,
        authorized_attempt_count=authorized_attempt_count,
        occurred_at=occurred_at,
        predecessor_checkpoint_id=predecessor_checkpoint_id,
        predecessor_fingerprint=predecessor_fingerprint,
        evidence=evidence,
    )
    if recomputed != fingerprint:
        raise ValueError("fingerprint does not match the checkpoint semantics")
    if (
        derive_sidecar_checkpoint_id(occurrence_id, idempotency_key, fingerprint)
        != checkpoint_id
    ):
        raise ValueError("checkpoint id is not the derived identity")

    return SidecarCheckpointRecord(
        checkpoint_id=checkpoint_id,
        schema_version=schema_version,
        occurrence_id=occurrence_id,
        parent_job_id=parent_job_id,
        sequence=sequence,
        phase=phase,
        kind=kind,
        idempotency_key=idempotency_key,
        operation_key=operation_key,
        semantic_fingerprint=fingerprint,
        authorized_attempt_count=authorized_attempt_count,
        occurred_at=occurred_at,
        recorded_at=recorded_at,
        predecessor_checkpoint_id=predecessor_checkpoint_id,
        predecessor_fingerprint=predecessor_fingerprint,
        evidence=evidence,
    )


def _decode_evidence(raw: str) -> tuple[SidecarEvidenceRef, ...]:
    payload = json.loads(raw)
    if not isinstance(payload, list) or not payload:
        raise ValueError("sidecar evidence must be a non-empty JSON array")
    refs: list[SidecarEvidenceRef] = []
    seen: dict[str, str] = {}
    for item in payload:
        if not isinstance(item, dict) or set(item) != _EVIDENCE_KEYS:
            raise ValueError("sidecar evidence items have an unknown field set")
        ref = SidecarEvidenceRef(
            ref=_evidence_text(item["ref"]),
            sha256=_evidence_text(item["sha256"]),
        )
        previous = seen.setdefault(ref.ref, ref.sha256)
        if previous != ref.sha256:
            raise ValueError("sidecar evidence conflicts on one ref identity")
        refs.append(ref)
    evidence = tuple(refs)
    # Canonical spelling: the reconstructed evidence must re-encode to
    # the exact stored text.
    if encode_sidecar_evidence(evidence) != raw:
        raise ValueError("sidecar evidence payload is not canonical")
    return evidence


def _evidence_text(value: Any) -> str:
    if type(value) is not str or not value:
        raise ValueError("sidecar evidence text fields must be non-empty")
    return value


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(f"persisted daily_review_sidecar row .{name} must be text")
    return value


def _optional_row_text(row: Any, name: str) -> str | None:
    value = row[name]
    return None if value is None else _row_text(row, name)


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(
            f"persisted daily_review_sidecar row .{name} must be an integer"
        )
    return value


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None
