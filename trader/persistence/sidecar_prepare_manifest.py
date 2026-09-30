"""Canonical V3-04V3c1 daily-review PREPARE manifest codec.

This module owns the deterministic serialization half of the
prepare-manifest boundary: the canonical semantic payload text of one
manifest (the exact ``payload_json`` column and the one fingerprint
preimage, built by the pure value module's payload builder so
construction-time content addressing and persistence-time encoding can
never diverge), the strict fail-closed payload decoder, the
redundant-column helpers the write path computes and the read path
recomputes and compares, and the strict row decoder assembling the
public record.

Decoding rejects anything the encoder would not have produced: JSON
that does not parse, duplicate keys at any level, unknown or missing
keys at any level, wrong leaf types, boolean counters, non-list
collections, values the frozen constructors reject, and — decisively
— any spelling whose re-encoded canonical payload is not the exact
stored text. The reconstructed manifest re-derives its own
fingerprint, identity, and every derived ``plan_id``/``route_id``/
``blind_packet_id`` through value construction, and every redundant
column must agree with the semantics it summarizes. Corrupt rows
raise the typed secret-safe corruption with value-bearing exception
chaining suppressed — the fixed message never echoes ids, keys, refs,
tokens, hashes, payloads, or SQLite text, and neither ``__cause__``
nor ``__context__`` can carry a value-bearing rejection into any
traceback or log rendering. Nothing is normalized, inferred, or
repaired. The module imports only the standard library,
``trader.jobs`` contracts, and its own ``trader.persistence``
contracts; it performs no I/O and owns no transaction, connection, or
policy, and it never decides whether prepare work executed.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from trader.jobs import (
    DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT,
    DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION,
    SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA,
    DailyReviewSidecarPrepareManifest,
    JobIdentity,
    JobSubjectType,
    SidecarEvidenceRef,
    SidecarPrepareBlindPacketRef,
    SidecarPrepareInputRef,
    SidecarPrepareManifestRecord,
    SidecarPrepareOutputExpectation,
    SidecarPrepareRouteRef,
    SidecarPrepareTask,
    SidecarPrepareWorkItem,
    SidecarPrepareWorkPlanRef,
    derive_sidecar_prepare_manifest_id,
    sidecar_prepare_manifest_payload_json,
)
from trader.persistence.errors import SidecarPrepareManifestCorruption
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    sha256_hex,
)

#: Frozen per-level key sets of the canonical payload.
_PAYLOAD_KEYS = frozenset(
    {
        "$schema",
        "manifest_schema_version",
        "producer_contract",
        "producer_contract_version",
        "occurrence_id",
        "parent_job_identity",
        "parent_job_fingerprint",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "intent_operation_key",
        "intent_idempotency_key",
        "intent_evidence",
        "inputs",
        "work_plan",
        "work_items",
    }
)
_PARENT_IDENTITY_KEYS = frozenset(
    {"job_id", "job_type", "subject_type", "subject_id", "idempotency_key"}
)
_EVIDENCE_KEYS = frozenset({"ref", "sha256"})
_INPUT_KEYS = frozenset({"input_id", "ref", "sha256"})
_WORK_PLAN_KEYS = frozenset({"plan_id", "ref", "sha256"})
_WORK_ITEM_KEYS = frozenset({"work_item_id", "semantic_sha256", "tasks"})
_TASK_KEYS = frozenset(
    {"task_id", "task_spec_sha256", "route", "blind_packet", "outputs"}
)
_ROUTE_KEYS = frozenset({"route_id", "route_fingerprint"})
_BLIND_PACKET_KEYS = frozenset({"blind_packet_id", "sha256"})
_OUTPUT_KEYS = frozenset({"output_id", "output_contract", "output_schema_sha256"})

#: The redundant columns the write path computes from the validated
#: payload and the read path recomputes and compares, in INSERT order.
SIDECAR_PREPARE_MANIFEST_COLUMNS: tuple[str, ...] = (
    "manifest_id",
    "occurrence_id",
    "manifest_schema_version",
    "producer_contract",
    "producer_contract_version",
    "parent_job_id",
    "parent_job_fingerprint",
    "intent_checkpoint_id",
    "intent_fingerprint",
    "intent_operation_key",
    "intent_idempotency_key",
    "manifest_fingerprint",
    "work_plan_id",
    "work_plan_sha256",
    "input_count",
    "work_item_count",
    "task_count",
    "output_expectation_count",
)


def encode_sidecar_prepare_manifest_payload(
    manifest: DailyReviewSidecarPrepareManifest,
) -> str:
    """Freeze the canonical payload text of one validated manifest.

    The exact stored ``payload_json`` column and the one fingerprint
    preimage; single-sourced in the pure value module so
    construction-time content addressing and the persisted text are
    the same truth.
    """

    return sidecar_prepare_manifest_payload_json(manifest)


def sidecar_prepare_manifest_row(
    manifest: DailyReviewSidecarPrepareManifest,
    *,
    authorized_attempt_count: int,
    accepted_at: datetime,
    recorded_at: datetime,
) -> dict[str, Any]:
    """Compute every column of one manifest row from the validated value.

    The write-path half of the redundant-column fence: each persisted
    duplicate of payload truth is derived here, never supplied by the
    caller, so the read path can recompute and compare each one
    against domain reconstruction as the final authority.
    """

    task_count = sum(len(item.tasks) for item in manifest.work_items)
    output_count = sum(
        len(task.outputs) for item in manifest.work_items for task in item.tasks
    )
    return {
        "manifest_id": manifest.manifest_id,
        "occurrence_id": manifest.occurrence_id,
        "manifest_schema_version": manifest.manifest_schema_version,
        "producer_contract": manifest.producer_contract,
        "producer_contract_version": manifest.producer_contract_version,
        "parent_job_id": manifest.parent_job_identity.job_id,
        "parent_job_fingerprint": manifest.parent_job_fingerprint,
        "intent_checkpoint_id": manifest.intent_checkpoint_id,
        "intent_fingerprint": manifest.intent_fingerprint,
        "intent_operation_key": manifest.intent_operation_key,
        "intent_idempotency_key": manifest.intent_idempotency_key,
        "manifest_fingerprint": manifest.manifest_fingerprint,
        "work_plan_id": manifest.work_plan.plan_id,
        "work_plan_sha256": manifest.work_plan.sha256,
        "input_count": len(manifest.inputs),
        "work_item_count": len(manifest.work_items),
        "task_count": task_count,
        "output_expectation_count": output_count,
        "authorized_attempt_count": authorized_attempt_count,
        "accepted_at": format_utc(accepted_at),
        "recorded_at": format_utc(recorded_at),
        "payload_json": encode_sidecar_prepare_manifest_payload(manifest),
    }


def decode_sidecar_prepare_manifest_payload(
    raw: str,
) -> DailyReviewSidecarPrepareManifest:
    """Strictly decode one canonical payload text; fail closed on
    anything the encoder would not have produced.

    The JSON must parse without duplicate keys, every level must carry
    exactly its frozen key set, every leaf must be the exact built-in
    type, the reconstructed value must satisfy every constructor
    invariant (including the recomputed fingerprint, identity, and
    derived ids), and re-encoding the value must reproduce the exact
    stored text. Corrupt payloads are never normalized or repaired;
    the fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled.
    """

    try:
        return _decode_payload(raw)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    raise SidecarPrepareManifestCorruption(
        "a persisted daily-review prepare-manifest payload does not "
        "reconstruct as its canonical frozen semantics; corrupt rows are "
        "never normalized or repaired"
    ) from None


def decode_sidecar_prepare_manifest_row(
    row: Any,
) -> SidecarPrepareManifestRecord:
    """Strictly decode one persisted manifest row; fail closed on
    anything the encoder would not have produced.

    The canonical payload is strictly decoded, every redundant column
    is recomputed from the reconstructed value and compared, and the
    acceptance/recording timestamps must be canonical UTC spellings
    with the store-observed ``recorded_at`` never preceding the
    ``accepted_at`` it records. Corrupt rows are never normalized or
    repaired; the fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled.
    """

    try:
        return _decode_row(row)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    raise SidecarPrepareManifestCorruption(
        "a persisted daily-review prepare-manifest row does not "
        "reconstruct as its canonical frozen semantics; corrupt rows are "
        "never normalized or repaired"
    ) from None


# -- decode -----------------------------------------------------------------


def _decode_payload(raw: str) -> DailyReviewSidecarPrepareManifest:
    if type(raw) is not str:
        raise ValueError("payload must be text")
    payload = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
    if type(payload) is not dict or set(payload) != _PAYLOAD_KEYS:
        raise ValueError("payload has an unknown field set")
    if payload["$schema"] != SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA:
        raise ValueError("payload carries an unknown schema tag")
    if _decode_int(payload["manifest_schema_version"]) != (
        DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION
    ):
        raise ValueError("unknown prepare-manifest schema version")
    if _decode_text(payload["producer_contract"]) != (
        DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT
    ):
        raise ValueError("unknown prepare producer contract")
    if _decode_int(payload["producer_contract_version"]) != (
        DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION
    ):
        raise ValueError("unknown prepare producer contract version")
    occurrence_id = _decode_text(payload["occurrence_id"])
    identity_payload = payload["parent_job_identity"]
    if type(identity_payload) is not dict or set(identity_payload) != (
        _PARENT_IDENTITY_KEYS
    ):
        raise ValueError("parent job identity has an unknown field set")
    identity = JobIdentity(
        job_id=_decode_text(identity_payload["job_id"]),
        job_type=_decode_text(identity_payload["job_type"]),
        subject_type=JobSubjectType(_decode_text(identity_payload["subject_type"])),
        subject_id=_decode_text(identity_payload["subject_id"]),
        idempotency_key=_decode_text(identity_payload["idempotency_key"]),
    )
    evidence = _decode_evidence(payload["intent_evidence"])
    inputs = tuple(
        SidecarPrepareInputRef(
            input_id=_decode_text(item["input_id"]),
            ref=_decode_text(item["ref"]),
            sha256=_decode_text(item["sha256"]),
        )
        for item in _decode_items(payload["inputs"], "inputs")
    )
    work_plan_payload = payload["work_plan"]
    if type(work_plan_payload) is not dict or set(work_plan_payload) != (
        _WORK_PLAN_KEYS
    ):
        raise ValueError("work plan has an unknown field set")
    work_plan = SidecarPrepareWorkPlanRef(
        plan_id=_decode_text(work_plan_payload["plan_id"]),
        ref=_decode_text(work_plan_payload["ref"]),
        sha256=_decode_text(work_plan_payload["sha256"]),
    )
    work_items = tuple(
        SidecarPrepareWorkItem(
            work_item_id=_decode_text(item["work_item_id"]),
            semantic_sha256=_decode_text(item["semantic_sha256"]),
            tasks=tuple(
                SidecarPrepareTask(
                    task_id=_decode_text(task["task_id"]),
                    task_spec_sha256=_decode_text(task["task_spec_sha256"]),
                    route=_decode_route(task["route"]),
                    blind_packet=_decode_blind_packet(task["blind_packet"]),
                    outputs=tuple(
                        SidecarPrepareOutputExpectation(
                            output_id=_decode_text(output["output_id"]),
                            output_contract=_decode_text(
                                output["output_contract"]
                            ),
                            output_schema_sha256=_decode_text(
                                output["output_schema_sha256"]
                            ),
                        )
                        for output in _decode_items(task["outputs"], "outputs")
                    ),
                )
                for task in _decode_items(item["tasks"], "tasks")
            ),
        )
        for item in _decode_items(payload["work_items"], "work_items")
    )
    intent_checkpoint_id = _decode_text(payload["intent_checkpoint_id"])
    # The fingerprint is the digest of the exact canonical payload
    # text and the identity is derived from the intent binding: both
    # are recomputed here, never read from the payload, so value
    # construction re-proves them against the semantic fields.
    fingerprint = sha256_hex(raw)
    manifest = DailyReviewSidecarPrepareManifest(
        manifest_schema_version=payload["manifest_schema_version"],
        producer_contract=payload["producer_contract"],
        producer_contract_version=payload["producer_contract_version"],
        occurrence_id=occurrence_id,
        parent_job_identity=identity,
        parent_job_fingerprint=_decode_text(payload["parent_job_fingerprint"]),
        intent_checkpoint_id=intent_checkpoint_id,
        intent_fingerprint=_decode_text(payload["intent_fingerprint"]),
        intent_operation_key=_decode_text(payload["intent_operation_key"]),
        intent_idempotency_key=_decode_text(payload["intent_idempotency_key"]),
        intent_evidence=evidence,
        inputs=inputs,
        work_plan=work_plan,
        work_items=work_items,
        manifest_fingerprint=fingerprint,
        manifest_id=derive_sidecar_prepare_manifest_id(
            intent_checkpoint_id, fingerprint
        ),
    )
    # Canonical spelling: the reconstructed manifest must re-encode to
    # the exact stored text.
    if encode_sidecar_prepare_manifest_payload(manifest) != raw:
        raise ValueError("prepare-manifest payload is not canonical")
    return manifest


def _decode_row(row: Any) -> SidecarPrepareManifestRecord:
    authorized_attempt_count = _row_int(row, "authorized_attempt_count")
    accepted_at = _decode_canonical_time(row, "accepted_at")
    recorded_at = _decode_canonical_time(row, "recorded_at")
    manifest = decode_sidecar_prepare_manifest_payload(
        _row_text(row, "payload_json")
    )
    expected = sidecar_prepare_manifest_row(
        manifest,
        authorized_attempt_count=authorized_attempt_count,
        accepted_at=accepted_at,
        recorded_at=recorded_at,
    )
    for column in SIDECAR_PREPARE_MANIFEST_COLUMNS:
        expected_value = expected[column]
        stored = row[column]
        if type(expected_value) is int:
            if _row_int(row, column) != expected_value:
                raise ValueError(
                    f"persisted prepare-manifest row .{column} disagrees "
                    "with the payload"
                )
        elif stored != expected_value:
            raise ValueError(
                f"persisted prepare-manifest row .{column} disagrees with "
                "the payload"
            )
    return SidecarPrepareManifestRecord(
        manifest=manifest,
        authorized_attempt_count=authorized_attempt_count,
        accepted_at=accepted_at,
        recorded_at=recorded_at,
    )


def _decode_evidence(payload: Any) -> tuple[SidecarEvidenceRef, ...]:
    items = _decode_items(payload, "intent_evidence")
    evidence = tuple(
        SidecarEvidenceRef(
            ref=_decode_text(item["ref"]),
            sha256=_decode_text(item["sha256"]),
        )
        for item in items
    )
    if not evidence:
        raise ValueError("intent_evidence must be a non-empty array")
    seen: set[str] = set()
    for item in evidence:
        if item.ref in seen:
            raise ValueError("intent_evidence refs must not repeat")
        seen.add(item.ref)
    return evidence


def _decode_route(payload: Any) -> SidecarPrepareRouteRef:
    if type(payload) is not dict or set(payload) != _ROUTE_KEYS:
        raise ValueError("route has an unknown field set")
    return SidecarPrepareRouteRef(
        route_id=_decode_text(payload["route_id"]),
        route_fingerprint=_decode_text(payload["route_fingerprint"]),
    )


def _decode_blind_packet(payload: Any) -> SidecarPrepareBlindPacketRef:
    if type(payload) is not dict or set(payload) != _BLIND_PACKET_KEYS:
        raise ValueError("blind packet has an unknown field set")
    return SidecarPrepareBlindPacketRef(
        blind_packet_id=_decode_text(payload["blind_packet_id"]),
        sha256=_decode_text(payload["sha256"]),
    )


def _decode_items(payload: Any, name: str) -> list:
    if type(payload) is not list:
        raise ValueError(f"{name} must be a JSON array")
    for item in payload:
        if type(item) is not dict:
            raise ValueError(f"{name} items must be JSON objects")
    return payload


def _decode_text(value: Any) -> str:
    if type(value) is not str or not value:
        raise ValueError("payload text fields must be non-empty strings")
    return value


def _decode_int(value: Any) -> int:
    if type(value) is not int:
        raise ValueError("payload integer fields must be integers")
    return value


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
            f"persisted daily_review_sidecar_prepare_manifests row "
            f".{name} must be text"
        )
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(
            f"persisted daily_review_sidecar_prepare_manifests row "
            f".{name} must be an integer"
        )
    return value
