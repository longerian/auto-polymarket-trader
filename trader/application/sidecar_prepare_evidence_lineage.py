"""V3-04V3d5c5b read-only task-binding evidence lineage verification.

This module owns exactly one read-only application verification over
the frozen d4c5b ADR: one call proves that one occurrence's persisted
source-bound task-binding evidence batch is the original one by
following the existing durable lineage wherever a predecessor contract
carries the link, and reports the typed verified evidence value. It
constructs no AgentTask, performs no projection, routing, execution,
claim, lease, mutation, or write, calls no Agent/backend/provider/
runtime, reads no clock, file outside the caller's explicit isolated
root, environment, or network, and grants no scheduling, completion,
or production authority.

The proven associations, in order:

- the exact PREPARE manifest/evidence pair itself, through the
  repository's strict combined read (canonical bytes and digest,
  schema/version, task count, unique ids, fixed Judge A/B role order,
  input-ref order, UTC timestamps, route identity, and the original
  task-spec digest recomputed over the exact stored values);
- the d4c2 child-registration batch through the existing d3c1
  structural read seam: one binding row per evidence task with exact
  one-to-one cardinality, and each row's committed d3b child-input
  bytes — the flattened c4a spawn unit — naming the same task id,
  task-spec digest, route identity, blind-packet binding, and work
  item as the evidence task it backs;
- the d4b2b2b durable publication of every unit through the unchanged
  private verification seam over the caller's required explicit
  initialized private child-input root, exactly the registration
  flow's own filesystem proof. The root is a required argument: a
  verification without the publication proof can never return a
  verified record.

A missing, malformed, ambiguous, partial, reordered, cross-wired, or
mismatched association fails closed with the typed fixed-secret-safe
rejection naming the exact missing association — the proof is never
weakened, and content-hash agreement alone is never sufficient source
authority. Known honest gap: the c4b1 spawn-attempt-request rows
carry a further per-task redundant binding, but no predecessor read
seam lists those rows per occurrence; this verifier does not prove
that association and no predecessor contract is expanded here.
"""

from __future__ import annotations

import json

from trader.jobs import SidecarPrepareTaskBindingEvidenceRecord
from trader.persistence.errors import (
    SidecarPrepareTaskBindingEvidenceCorruption,
    SidecarPrepareTaskBindingEvidenceRejection,
)

_MISSING_MANIFEST_TEXT = (
    "the occurrence carries no committed prepare manifest and "
    "task-binding evidence pair; the source association cannot be "
    "proved and is never weakened"
)

_MISSING_REGISTRATION_TEXT = (
    "the occurrence carries no d4c2 child registration batch; the "
    "downstream unit association cannot be proved and is never "
    "weakened"
)

_LINEAGE_CONFLICT_TEXT = (
    "the persisted child-registration lineage does not carry the exact "
    "one-to-one unit binding of the task-binding evidence; nothing is "
    "adopted, repaired, or claimed"
)


def verify_sidecar_prepare_task_binding_evidence_lineage(
    store,
    occurrence_id: str,
    *,
    root,
) -> SidecarPrepareTaskBindingEvidenceRecord:
    """Prove one occurrence's evidence lineage read-only and return it.

    Requires the exact PREPARE manifest/evidence pair, the complete
    d4c2 registration batch, and the explicit initialized private
    child-input ``root`` (a required argument): verifies every unit's
    d3b child-input bytes against its evidence task and proves every
    unit's d4b2b2b durable publication through the unchanged private
    seam. Every failure is the typed fixed-secret-safe rejection
    naming the exact missing association; no write ever happens
    through this call, and a verification without the publication
    proof never returns a verified record.
    """

    record = store.sidecar_repository().get_prepare_task_binding_evidence(
        occurrence_id
    )
    if record is None:
        raise SidecarPrepareTaskBindingEvidenceRejection(
            _MISSING_MANIFEST_TEXT
        ) from None
    snapshot = store.child_job_binding_read_repository(
    ).read_structural_child_job_binding_rows(occurrence_id)
    if snapshot is None:
        raise SidecarPrepareTaskBindingEvidenceRejection(
            _MISSING_REGISTRATION_TEXT
        ) from None
    _prove_registration_lineage(record, snapshot)
    _prove_publications(record, snapshot.rows, root)
    return record


def _prove_registration_lineage(record, snapshot) -> None:
    """Prove the d4c2/d3b unit association of every evidence task.

    Exactly one binding row per evidence task with exact cardinality:
    each row's committed d3b child-input payload — whose nested unit
    is the flattened c4a spawn unit — must name the same task id,
    task-spec digest, route identity, blind-packet binding, and work
    item as the evidence task of its ordinal, must carry the unit's
    exact work-item ordinal, the fixed Judge A/B in-work-item task
    ordinal (1 then 2), and the manifest work item's semantic digest,
    and the row's unit identity/ordinal must agree with the payload's
    own unit binding.
    """

    rows = snapshot.rows
    evidence = record.evidence
    manifest = record.manifest
    if len(rows) != evidence.task_count:
        raise SidecarPrepareTaskBindingEvidenceCorruption(
            _LINEAGE_CONFLICT_TEXT
        ) from None
    by_ordinal = {}
    for row in rows:
        ordinal = row["unit_ordinal"]
        if type(ordinal) is not int or ordinal in by_ordinal:
            raise SidecarPrepareTaskBindingEvidenceCorruption(
                _LINEAGE_CONFLICT_TEXT
            ) from None
        by_ordinal[ordinal] = row
    if sorted(by_ordinal) != list(range(1, evidence.task_count + 1)):
        raise SidecarPrepareTaskBindingEvidenceCorruption(
            _LINEAGE_CONFLICT_TEXT
        ) from None
    for task in evidence.tasks:
        row = by_ordinal[task.ordinal]
        if not 1 <= task.work_item_ordinal <= len(manifest.work_items):
            raise SidecarPrepareTaskBindingEvidenceCorruption(
                _LINEAGE_CONFLICT_TEXT
            ) from None
        work_item = manifest.work_items[task.work_item_ordinal - 1]
        try:
            payload = json.loads(bytes(row["child_input_payload"]).decode("utf-8"))
            if type(payload) is not dict:
                raise ValueError("child input payload must be a JSON object")
            unit = payload.get("unit")
            if type(unit) is not dict:
                raise ValueError("unit must be a JSON object")
        except Exception:
            raise SidecarPrepareTaskBindingEvidenceCorruption(
                _LINEAGE_CONFLICT_TEXT
            ) from None
        if (
            unit.get("task_id") != task.task_id
            or unit.get("task_spec_sha256") != task.task_spec_sha256
            or unit.get("route_id") != task.route_id
            or unit.get("route_fingerprint") != task.route_fingerprint
            or unit.get("blind_packet_id") != task.blind_packet_id
            or unit.get("blind_packet_sha256") != task.blind_packet_sha256
            or unit.get("work_item_id") != task.work_item_id
            or unit.get("work_item_id") != work_item.work_item_id
            or unit.get("work_item_semantic_sha256")
            != work_item.semantic_sha256
            or unit.get("unit_id") != row["unit_id"]
            # Exact int first: a JSON boolean never passes the
            # identity comparison even though true == 1 in Python.
            or type(unit.get("ordinal")) is not int
            or unit.get("ordinal") != row["unit_ordinal"]
            or type(unit.get("work_item_ordinal")) is not int
            or unit.get("work_item_ordinal") != task.work_item_ordinal
            or type(unit.get("task_ordinal")) is not int
            or unit.get("task_ordinal")
            != (task.ordinal - (task.work_item_ordinal - 1) * 2)
        ):
            raise SidecarPrepareTaskBindingEvidenceCorruption(
                _LINEAGE_CONFLICT_TEXT
            ) from None


def _prove_publications(record, rows, root) -> None:
    """Prove every unit's d4b2b2b committed publication, read-only.

    The registration flow's own filesystem proof, replayed read-only
    over the caller's explicit revalidated private root: for each
    binding row the durable intent/content/commit record chain of the
    exact child-input bytes, digest, unit ordinal, and canonical ref
    must be committed. The private seam refuses unsupported platforms
    with its own fixed durability text before any filesystem access.
    """

    from trader.persistence.sidecar_child_input_publication_read import (
        _verify_private_sidecar_child_input_publication,
    )
    from trader.persistence.sidecar_child_input_staging_store import (
        _derive_publication_id,
    )

    for row in rows:
        payload = bytes(row["child_input_payload"])
        payload_sha256 = row["child_input_payload_sha256"]
        source_payload_sha256 = row["source_payload_sha256"]
        unit_ordinal = row["unit_ordinal"]
        _verify_private_sidecar_child_input_publication(
            root,
            payload,
            payload_sha256,
            _derive_publication_id(
                source_payload_sha256, unit_ordinal, payload_sha256
            ),
            source_payload_sha256,
            unit_ordinal,
            row["child_input_ref"],
        )
