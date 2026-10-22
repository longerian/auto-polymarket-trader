"""Canonical V3-04V3d4c5b source-bound task-binding evidence codec.

This module owns the deterministic serialization half of the d4c5b
evidence boundary, mirroring the C1 prepare-manifest codec: the
canonical semantic payload text of one evidence batch (the exact
``payload_json`` column and the one fingerprint preimage, built by the
pure value module's payload builder so capture-time content addressing
and persistence-time encoding can never diverge), the strict
fail-closed payload decoder, the redundant-column helpers the write
path computes and the read path recomputes and compares, and the
strict row decoder assembling the public record.

Decoding rejects anything the encoder would not have produced: JSON
that does not parse, duplicate keys at any level, unknown or missing
keys at any level, wrong leaf types, boolean counters, non-list
collections, noncanonical timestamps, values the frozen constructors
reject — the constructor itself re-proves the derived route and
blind-packet identities, the fixed Judge A/B role order, unique ids,
the original task-spec digest recomputed from the exact stored values,
and the batch's content-addressed fingerprint and id — and,
decisively, any spelling whose re-encoded canonical payload is not
the exact stored text. Corrupt rows raise the typed secret-safe
corruption with value-bearing exception chaining suppressed. Nothing
is normalized, inferred, or repaired. The module imports only the
standard library, ``trader.jobs`` contracts, and its own
``trader.persistence`` contracts; it performs no I/O and owns no
transaction, connection, or policy.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from trader.jobs import (
    DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION,
    SIDECAR_PREPARE_JUDGE_A_ROLE,
    SIDECAR_PREPARE_JUDGE_B_ROLE,
    SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA,
    SidecarPrepareTaskBindingEvidence,
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskInputRef,
    derive_sidecar_prepare_task_binding_evidence_id,
    sidecar_prepare_task_binding_evidence_payload_json,
)
from trader.persistence.errors import SidecarPrepareTaskBindingEvidenceCorruption
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
)

#: Frozen per-level key sets of the canonical payload.
_PAYLOAD_KEYS = frozenset(
    {
        "$schema",
        "evidence_schema_version",
        "occurrence_id",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "manifest_id",
        "manifest_fingerprint",
        "work_plan_id",
        "work_plan_sha256",
        "task_count",
        "tasks",
    }
)
_TASK_KEYS = frozenset(
    {
        "ordinal",
        "work_item_ordinal",
        "role",
        "work_item_id",
        "candidate_id",
        "source_sha256",
        "task_id",
        "subject_id",
        "input_refs",
        "created_at",
        "decision_cutoff",
        "deadline",
        "invocation_id",
        "code_revision",
        "route_id",
        "route_fingerprint",
        "blind_packet_id",
        "blind_packet_sha256",
        "task_spec_sha256",
    }
)

#: The redundant columns the write path computes from the validated
#: batch and the read path recomputes and compares, in INSERT order.
SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_COLUMNS: tuple[str, ...] = (
    "evidence_id",
    "occurrence_id",
    "manifest_id",
    "evidence_schema_version",
    "intent_checkpoint_id",
    "intent_fingerprint",
    "work_plan_id",
    "work_plan_sha256",
    "manifest_fingerprint",
    "task_count",
    "evidence_fingerprint",
)


def sidecar_prepare_task_binding_evidence_row(
    batch: SidecarPrepareTaskBindingEvidenceBatch,
    *,
    accepted_at: datetime,
    recorded_at: datetime,
) -> dict[str, Any]:
    """Compute every column of one evidence row from the validated
    value.

    The write-path half of the redundant-column fence: each persisted
    duplicate of payload truth is derived here, never supplied by the
    caller, so the read path can recompute and compare each one
    against domain reconstruction as the final authority.
    """

    return {
        "evidence_id": batch.evidence_id,
        "occurrence_id": batch.occurrence_id,
        "manifest_id": batch.manifest_id,
        "evidence_schema_version": batch.evidence_schema_version,
        "intent_checkpoint_id": batch.intent_checkpoint_id,
        "intent_fingerprint": batch.intent_fingerprint,
        "work_plan_id": batch.work_plan_id,
        "work_plan_sha256": batch.work_plan_sha256,
        "manifest_fingerprint": batch.manifest_fingerprint,
        "task_count": batch.task_count,
        "evidence_fingerprint": batch.evidence_fingerprint,
        "accepted_at": format_utc(accepted_at),
        "recorded_at": format_utc(recorded_at),
        "payload_json": sidecar_prepare_task_binding_evidence_payload_json(batch),
    }


def decode_sidecar_prepare_task_binding_evidence_row(
    row: Any,
) -> tuple[SidecarPrepareTaskBindingEvidenceBatch, datetime, datetime]:
    """Strictly decode one persisted evidence row; fail closed on
    anything the encoder would not have produced.

    The canonical payload is strictly decoded, every redundant column
    is recomputed from the reconstructed value and compared, and the
    acceptance/recording timestamps must be canonical UTC spellings
    with the store-observed ``recorded_at`` never preceding the
    ``accepted_at`` it records. Returns the reconstructed batch and
    the acceptance/recording instants; the repository composes the
    public record over the same transaction's strictly decoded
    manifest row. Corrupt rows are never normalized or repaired; the
    fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled.
    """

    try:
        return _decode_row(row)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    raise SidecarPrepareTaskBindingEvidenceCorruption(
        "a persisted daily-review prepare task-binding evidence row "
        "does not reconstruct as its canonical frozen semantics; "
        "corrupt rows are never normalized or repaired"
    ) from None


# -- decode -----------------------------------------------------------------


def _decode_row(
    row: Any,
) -> tuple[SidecarPrepareTaskBindingEvidenceBatch, datetime, datetime]:
    accepted_at = _decode_canonical_time(row, "accepted_at")
    recorded_at = _decode_canonical_time(row, "recorded_at")
    batch = _decode_payload(_row_text(row, "payload_json"))
    expected = sidecar_prepare_task_binding_evidence_row(
        batch, accepted_at=accepted_at, recorded_at=recorded_at
    )
    for column in SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_COLUMNS:
        expected_value = expected[column]
        stored = row[column]
        if type(expected_value) is int:
            if _row_int(row, column) != expected_value:
                raise ValueError(
                    f"persisted task-binding evidence row .{column} "
                    "disagrees with the payload"
                )
        elif stored != expected_value:
            raise ValueError(
                f"persisted task-binding evidence row .{column} disagrees "
                "with the payload"
            )
    if recorded_at < accepted_at:
        raise ValueError(
            "recorded_at must not precede accepted_at; the store commit "
            "time never predates the acceptance it records"
        )
    return batch, accepted_at, recorded_at


def _decode_payload(raw: str) -> SidecarPrepareTaskBindingEvidenceBatch:
    if type(raw) is not str:
        raise ValueError("payload must be text")
    payload = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
    if type(payload) is not dict or set(payload) != _PAYLOAD_KEYS:
        raise ValueError("payload has an unknown field set")
    if payload["$schema"] != SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA:
        raise ValueError("payload carries an unknown schema tag")
    if _decode_int(payload["evidence_schema_version"]) != (
        DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION
    ):
        raise ValueError("unknown task-binding evidence schema version")
    tasks = tuple(
        _decode_task(item)
        for item in _decode_items(payload["tasks"], "tasks")
    )
    if _decode_int(payload["task_count"]) != len(tasks):
        raise ValueError("task_count must equal the exact task tuple length")
    occurrence_id = _decode_text(payload["occurrence_id"])
    evidence_fingerprint = _sha256_of_text(raw)
    batch = SidecarPrepareTaskBindingEvidenceBatch(
        evidence_schema_version=payload["evidence_schema_version"],
        occurrence_id=occurrence_id,
        intent_checkpoint_id=_decode_text(payload["intent_checkpoint_id"]),
        intent_fingerprint=_decode_text(payload["intent_fingerprint"]),
        manifest_id=_decode_text(payload["manifest_id"]),
        manifest_fingerprint=_decode_text(payload["manifest_fingerprint"]),
        work_plan_id=_decode_text(payload["work_plan_id"]),
        work_plan_sha256=_decode_text(payload["work_plan_sha256"]),
        tasks=tasks,
        evidence_fingerprint=evidence_fingerprint,
        evidence_id=derive_sidecar_prepare_task_binding_evidence_id(
            occurrence_id, evidence_fingerprint
        ),
    )
    # Canonical spelling: the reconstructed batch must re-encode to
    # the exact stored text.
    if sidecar_prepare_task_binding_evidence_payload_json(batch) != raw:
        raise ValueError("task-binding evidence payload is not canonical")
    return batch


def _decode_task(item: Any) -> SidecarPrepareTaskBindingEvidence:
    if type(item) is not dict or set(item) != _TASK_KEYS:
        raise ValueError("task evidence has an unknown field set")
    if item["role"] not in (SIDECAR_PREPARE_JUDGE_A_ROLE, SIDECAR_PREPARE_JUDGE_B_ROLE):
        raise ValueError("task evidence role is not a fixed judge role")
    input_refs_payload = item["input_refs"]
    if type(input_refs_payload) is not list or not input_refs_payload:
        raise ValueError("task input_refs must be a non-empty JSON array")
    input_refs = []
    for entry in input_refs_payload:
        if type(entry) is not list or len(entry) != 2:
            raise ValueError("task input_refs entries must be pairs")
        input_refs.append(
            SidecarPrepareTaskInputRef(
                ref=_decode_text(entry[0]),
                sha256=_decode_text(entry[1]),
            )
        )
    return SidecarPrepareTaskBindingEvidence(
        ordinal=_decode_int(item["ordinal"]),
        work_item_ordinal=_decode_int(item["work_item_ordinal"]),
        role=_decode_text(item["role"]),
        work_item_id=_decode_text(item["work_item_id"]),
        candidate_id=_decode_text(item["candidate_id"]),
        source_sha256=_decode_text(item["source_sha256"]),
        task_id=_decode_text(item["task_id"]),
        subject_id=_decode_text(item["subject_id"]),
        input_refs=tuple(input_refs),
        created_at=_decode_payload_time(item["created_at"]),
        decision_cutoff=_decode_payload_time(item["decision_cutoff"]),
        deadline=_decode_payload_time(item["deadline"]),
        invocation_id=_decode_text(item["invocation_id"]),
        code_revision=_decode_text(item["code_revision"]),
        route_id=_decode_text(item["route_id"]),
        route_fingerprint=_decode_text(item["route_fingerprint"]),
        blind_packet_id=_decode_text(item["blind_packet_id"]),
        blind_packet_sha256=_decode_text(item["blind_packet_sha256"]),
        task_spec_sha256=_decode_text(item["task_spec_sha256"]),
    )


def _decode_items(payload: Any, name: str) -> list:
    if type(payload) is not list:
        raise ValueError(f"{name} must be a JSON array")
    return payload


def _decode_text(value: Any) -> str:
    if type(value) is not str or not value:
        raise ValueError("payload text fields must be non-empty strings")
    return value


def _decode_int(value: Any) -> int:
    if type(value) is not int:
        raise ValueError("payload integer fields must be integers")
    return value


def _decode_payload_time(value: Any) -> datetime:
    """Decode one payload timestamp as exact zero-UTC ISO text.

    The canonical spelling is the exact ``datetime.isoformat()`` text
    of a zero-UTC instant; any other spelling is noncanonical and
    never normalized.
    """

    if type(value) is not str:
        raise ValueError("payload timestamps must be text")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("payload timestamps must be exact zero-UTC")
    if parsed.isoformat() != value:
        raise ValueError("payload timestamps must be canonical ISO text")
    return parsed


def _decode_canonical_time(row: Any, name: str) -> datetime:
    text = _row_text(row, name)
    moment = parse_exact_utc(name, text)
    if format_utc(moment) != text:
        raise ValueError(f"{name} column is not canonical")
    return moment


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("payload objects must not repeat a key")
        result[key] = value
    return result


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(
            "persisted daily_review_sidecar_prepare_task_binding_evidence "
            f"row .{name} must be text"
        )
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(
            "persisted daily_review_sidecar_prepare_task_binding_evidence "
            f"row .{name} must be an integer"
        )
    return value


def _sha256_of_text(text: str) -> str:
    from hashlib import sha256

    return sha256(text.encode("utf-8")).hexdigest()
