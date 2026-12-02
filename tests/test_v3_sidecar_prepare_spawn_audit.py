"""V3-04V3e1b/e1c/e1d/e1e1/e1e2 occurrence-scoped PREPARE/SPAWN audit tests.

Exercises the frozen contracts of
``docs/architecture/2026-10-23-v3-04v3e1a-occurrence-scoped-prepare-
spawn-audit-plan.md``, its V3-04V3e1b extension
``docs/architecture/2026-10-23-v3-04v3e1b-terminal-inventory-
fingerprint-audit-plan.md``, its V3-04V3e1c extension
``docs/architecture/2026-10-23-v3-04v3e1c-child-registration-binding-
batch-audit-adr.md``, its V3-04V3e1d extension
``docs/architecture/2026-10-24-v3-04v3e1d-child-current-chain-audit-
adr.md``, its V3-04V3e1e1 extension
``docs/architecture/2026-10-24-v3-04v3e1e1-child-input-publication-
audit-adr.md``, and its V3-04V3e1e2 extension
``docs/architecture/2026-10-24-v3-04v3e1e2-full-batch-child-input-
publication-audit-adr.md`` over both surfaces — the read-only durable
prepare/spawn audit scene repository seam
(:mod:`trader.persistence.sidecar_prepare_spawn_audit_read`) and the
read-only application audit composition
(:mod:`trader.application.sidecar_prepare_spawn_audit`) — against real
isolated V3 stores built through the genuine predecessor chain
(register → claim/start → sequence-1 intent → genuine c2b manifest
acceptance → genuine c3b/c3c → genuine c4a → genuine c4b1/c4b2/c4b3b/
c4c1/c4c2), plus out-of-contract rows, hostile connections, hostile
ports, doctored scene values, and one mid-read rival commit.

The closed classification vocabulary is pinned exactly: a valid
registered occurrence with a genuinely absent manifest row is
``MISSING_PLAN`` in both of its shapes — the valid sequence-1 PREPARE
INTENT prefix and, per the Codex scope correction, the valid empty
checkpoint prefix of an occurrence whose PREPARE has not yet emitted
its intent, with expected tasks unknown either way; a validated
manifest deriving tasks
without the validated sequence-4 SPAWN COMPLETED boundary — including
zero observed spawn units — is ``EXPECTED_SPAWN_MISSING``; an exact
valid SPAWN COMPLETED boundary — the frozen c3c/c4a/c4c2 mint tuples
with the c4a spawn descriptor independently re-derived from the read
view's own manifest through the existing pure c4a derivation
contracts, **and** — the e1b extension — with its c4c1
terminal-inventory pair independently rebuilt from the same read
view's own persisted c4b1/c4b2/c4b3a provider rows through the
unchanged c4b3b terminal derivation and the c4c1 canonical
payload/id builders — is classified — the e1c extension — by its
complete occurrence-scoped v14 child binding batch alone: no binding
rows over the verified pair is
``SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_ABSENT_
DOWNSTREAM_UNPROVEN`` (the precise missing-registration-evidence
observation, never a claim that the provider call or registration did
not occur), and only the complete unique batch that exactly equals
the batch freshly re-derived through the public c4d1 projector, d4c1
policy, and d3b encoders over the same read view's validated facts —
every payload byte, every copied fingerprint, the initial scheduled
snapshot, the deterministic binding id, and the one identical
canonical registration timestamp — is refined once more by the e1d
extension: only the complete verified batch whose every referenced
child — read in the same one SQLite snapshot — carries a structurally
valid current projection and a complete bounded event ledger anchored
at its binding's exact initial ``SCHEDULED`` snapshot is
``CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN``,
carrying only bounded per-child observations (current status, attempt
count, lease pair, transition-event count, and the frozen d3c3
event-head fingerprint), never GREEN, complete, successful, or
permission to continue; and — the e1e1 extension — only that same
all-chains-positive view, only when the opt-in pair of one explicit
isolated child-input content-root path and one exact built-in
positive unit ordinal is supplied together, may be refined once more
into ``SELECTED_UNIT_DURABLE_PUBLICATION_CHAIN_VERIFIED_READ_ONLY_
CROSS_STORAGE_NON_ATOMIC``: the selected ordinal resolves against
the same freshly re-derived expected batch — never a persisted
copied binding byte, hash, or ref, never a stored ``COMMITTED``
disposition, never a c4c2 completion object, which the audit never
accepts as arguments at all — every d4b2b2b verifier argument is
derived anew from the same one read scene and independently rebuilt
here through the public d4b1/d3b derivations and the frozen identity
helper, the verifier is invoked exactly once for exactly the
selected unit of a multi-unit batch, a missing/partial/extra/cross-
wired binding row or a failing child chain stops before the
filesystem, a non-positive e1d view keeps its classification without
probing the root, a missing or out-of-range ordinal is the typed
request rejection, platforms without the required descriptor
durability reject with the frozen root-store category before any
filesystem access, a failed verification mutates nothing and leaks
no value, and the one positive classification states exactly one
completed SQLite snapshot fact plus one later independent
filesystem fact — read-only, cross-storage, non-atomic, never one
simultaneous DB/FS state, currentness, schedulability, or GREEN; and
— the e1e2 extension — the same all-chains-positive view may be
refined once more only through the separate explicit full-batch
entry point carrying one explicit root and no ordinal into
``FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_
CROSS_STORAGE_NON_ATOMIC``: the full ordered unit set is derived
exclusively from the same one verified read scene, every d4b2b2b
verifier argument is independently rebuilt here through the public
d4b1/d3b derivations and the frozen identity helper per unit, the
verifier is invoked exactly once per unit in deterministic ascending
ordinal order and the one fixed full-batch classification is
returned only after all N > 0 calls pass, any unit failure —
including one after earlier successes — yields one fixed value-free
rejection with no result, prefix, partial count, or per-unit detail,
a verified absent/empty batch keeps the missing/zero semantics
without probing the root and is never a vacuous pass, a
missing/partial/extra/cross-wired binding row or a failing child
chain stops before the filesystem, platforms without the required
descriptor durability reject with the frozen root-store category
before any filesystem access, DB and filesystem changes after the
one completed scene are separate sequential observations never
claimed atomic, and the one positive classification carries only the
already bounded e1d observations and unit count — never a root path,
publication id, digest, ref, payload, or record; and — the e1e2
review invariants — one validated d4b2b1 root identity is anchored
through the unchanged root verification seam before the first unit
and re-observed around every per-unit verifier call, so a real
mid-batch swap of the explicit spelling to another otherwise-valid
private root is one fixed value-free root rejection with no result
or prefix, and the full-batch entry alone converts neither a
hostile port exception nor an unexpected OS-level failure into an
observation — each raises one fixed typed value-free error of its
stage's own category with cause and context suppressed while the
e1d/e1e1 entries keep their unchanged mappings; a
strictly valid empty work-items plan is
``ZERO_EXPECTED_TASKS``, an observation and never a success;
SQL/transaction uncertainty is ``READ_UNAVAILABLE``;
and every present corruption — a corrupt or duplicated manifest row, a
checkpoint prefix shorter than the sequence-1 boundary, a chain that
advanced past the manifest-acceptance boundary without its manifest
row, SPAWN checkpoint evidence linked to another manifest, a
re-fingerprinted forged sequence-3/sequence-4 evidence tuple or
inventory pair, a spawn
descriptor over a missing task, an extra
or duplicate spawn unit, malformed or cross-wired rows, over-budget
histories, and — the e1b extension — any missing, extra, duplicate,
orphan, wrong-linked, reordered, repeated, unresolved-UNKNOWN,
re-fingerprinted, aliased, or over-limit provider fact — a payload
inside the per-row character count but beyond its UTF-8 byte budget
included, rejected by the byte-measuring scalar preflight before any
payload byte is materialized — whose rebuilt
inventory pair cannot equal the sequence-4-carried pair, and — the
e1c extension — any partial, extra, duplicate, misordered,
repeated-identity, wrong-source, cross-occurrence, cross-unit,
stale-source, re-fingerprinted, forged-binding-id,
initial-snapshot-mismatch, unknown-version, over-limit,
oversized-payload, inconsistent-timestamp, noncanonical-timestamp,
or expired-policy-source binding row — is
``CORRUPT_OR_UNSUPPORTED``, never downgraded to
absence. Expected work comes only from the strictly persisted c3c1
manifest; no caller expected count, LLM, provider, or c4c2 completion
is ever an anchor, the missing-SPAWN case is observed without
requiring a genuine completion to detect its absence, the binding
batch and every referenced child projection and event ledger are read
in the same one snapshot while one child input publication byte is
never read, and a present binding batch with a missing child
projection, cross-wired child scene, unanchored/gapped/reforged/
kernel-false/noncanonical/head-drifted/impostor-bearing chain, or
over-limit history is ``CORRUPT_OR_UNSUPPORTED``, never absence. No id, handle,
ref, digest, payload, SQL, or hostile exception text ever escapes
into an error, repr, or chained context; multi-row reads iterate the
cursor bounded and never call ``fetchall``. Closed guards prove the two
modules import only their allowed dependencies, no production
module imports either module, the repository's public surface is
exactly one read method, the store factory and private capability
fail closed, and no writer, registration, replay, alert, or authority
surface is added. No provider, network, process, credential, V2, or
``data/`` surface is ever touched; every store lives under
``tmp_path``.
"""

import ast
import contextlib
import dataclasses
import hashlib
import importlib.util
import inspect
import json
import os
import sqlite3
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.application.sidecar_prepare_spawn_audit as composition_module
import trader.persistence.sidecar_child_input_content_root_store as root_store_module
import trader.persistence.sidecar_child_input_publication_read as publication_seam
import trader.persistence.sidecar_prepare_spawn_audit_read as read_module
from trader.application import (
    SidecarPrepareSpawnAuditClassification,
    SidecarPrepareSpawnAuditObservation,
    audit_sidecar_prepare_spawn_evidence,
    audit_sidecar_prepare_spawn_evidence_full_batch,
)
from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
    _decode_canonical_object,
    _decode_snapshot_object,
    encode_sidecar_child_binding_envelope,
    encode_sidecar_child_binding_source_payload,
    encode_sidecar_child_input_payload,
    encode_sidecar_child_job_snapshot,
)
from trader.application.sidecar_child_chain_proof import (
    SidecarChildChainObservation,
)
from trader.application.sidecar_child_envelope_policy import (
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    SidecarSpawnTerminalInventoryClassification,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarPrepareManifest,
    DomainJob,
    JobStatus,
    JobTransition,
    JobTransitionKind,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarEvidenceRef,
    SidecarPhase,
    apply_job_transition,
    derive_sidecar_prepare_manifest_id,
    sidecar_prepare_manifest_payload,
)
from trader.persistence import (
    SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET,
    SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET,
    SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS,
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS,
    CandidateStore,
    SidecarPrepareSpawnAuditReadCorruption,
    SidecarPrepareSpawnAuditReadRejection,
    SidecarPrepareSpawnAuditReadUnavailable,
    SidecarPrepareSpawnAuditScene,
)
from trader.persistence.errors import SidecarChildInputPublicationReadRejection
from trader.persistence.job_events import (
    encode_event_payloads,
    job_transition_semantic_fingerprint,
)
from trader.persistence.serialization import canonical_json, format_utc, sha256_hex
from trader.persistence.sidecar_checkpoint import (
    derive_sidecar_checkpoint_id,
    encode_sidecar_evidence,
    sidecar_checkpoint_semantic_fingerprint,
)
from trader.persistence.sidecar_child_input_content_root_store import (
    _DURABILITY_UNSUPPORTED_TEXT,
    _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    _ROOT_NOT_INITIALIZED_TEXT,
    SidecarChildInputContentRootStoreRejection,
)
from trader.persistence.sidecar_child_input_publication_read import (
    _VERIFICATION_CONFLICT_TEXT,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _derive_publication_id,
)
from trader.persistence.sidecar_child_registration_store import (
    _derive_binding_id,
)
from trader.persistence.sidecar_prepare_manifest import (
    sidecar_prepare_manifest_row,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnUnknownReason,
    build_sidecar_spawn_provider_outcome,
    sidecar_spawn_provider_outcome_row,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    build_sidecar_spawn_provider_reconciliation_observation,
    sidecar_spawn_provider_reconciliation_row,
)

# The focused c4c2 suite is the single source of the genuine committed
# SPAWN scene harness (which itself loads the c4c1/c4b3b/c4b2/c4b1
# chain); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying its scaffolding.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_prepare_spawn_audit_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4b1
c4b2 = c4c2.c4b2

# The focused d4c2 registration suite is the single source of the
# frozen-clock genuine completion harness (and, under POSIX, the real
# registration writer) the e1c child-batch tests reuse; loading it
# file-direct keeps this suite synchronized with the genuine chain.
_REGISTRATION_SPEC = importlib.util.spec_from_file_location(
    "focused_registration_prepare_spawn_audit_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_registration.py",
)
registration = importlib.util.module_from_spec(_REGISTRATION_SPEC)
_REGISTRATION_SPEC.loader.exec_module(registration)

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT_TABLE = "daily_review_sidecar_checkpoints"
MANIFEST_TABLE = "daily_review_sidecar_prepare_manifests"
SPAWN_ATTEMPT_TABLE = "daily_review_sidecar_spawn_attempt_requests"
PROVIDER_ATTEMPT_TABLE = "daily_review_sidecar_spawn_provider_attempts"
PROVIDER_OUTCOME_TABLE = "daily_review_sidecar_spawn_provider_outcomes"
PROVIDER_RECONCILIATION_TABLE = (
    "daily_review_sidecar_spawn_provider_reconciliations"
)
CHILD_BINDING_TABLE = "daily_review_sidecar_child_job_bindings"
HOSTILE_TEXT = "HOSTILE-sentinel-VALUE-qqq"
HOSTILE_SQL_TEXT = "HOSTILE-sqlite-SENTINEL-text"
SCENE_REPR = "<durable prepare/spawn audit read scene>"
OBSERVATION_REPR = "<sidecar prepare/spawn evidence audit observation>"
OWNER_A = c4b1.OWNER_A
MID_LEASE = c4b1.MID_LEASE
ACCEPTED_AT = c4b1.ACCEPTED_AT
SHA_A = c4b1.SHA_A

MISSING_PLAN = SidecarPrepareSpawnAuditClassification.MISSING_PLAN
SPAWN_MISSING = SidecarPrepareSpawnAuditClassification.EXPECTED_SPAWN_MISSING
SPAWN_PRESENT = (
    SidecarPrepareSpawnAuditClassification
    .SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_DOWNSTREAM_UNPROVEN
)
CHILD_ABSENT = (
    SidecarPrepareSpawnAuditClassification
    .SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_ABSENT_DOWNSTREAM_UNPROVEN
)
CHILD_VERIFIED = (
    SidecarPrepareSpawnAuditClassification
    .SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_VERIFIED_DOWNSTREAM_UNPROVEN
)
CHILD_CHAINS = (
    SidecarPrepareSpawnAuditClassification
    .CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN
)
SELECTED_UNIT_PUBLICATION = (
    SidecarPrepareSpawnAuditClassification.SELECTED_UNIT_DURABLE_PUBLICATION_CHAIN_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC  # noqa: E501
)
FULL_BATCH_PUBLICATION = (
    SidecarPrepareSpawnAuditClassification.FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC  # noqa: E501
)
ZERO_TASKS = SidecarPrepareSpawnAuditClassification.ZERO_EXPECTED_TASKS
READ_UNAVAILABLE = (
    SidecarPrepareSpawnAuditClassification.READ_UNAVAILABLE
)
CORRUPT = SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED

_THE_CLASSIFICATION_VOCABULARY = frozenset(
    {
        MISSING_PLAN,
        SPAWN_MISSING,
        SPAWN_PRESENT,
        CHILD_ABSENT,
        CHILD_VERIFIED,
        CHILD_CHAINS,
        SELECTED_UNIT_PUBLICATION,
        FULL_BATCH_PUBLICATION,
        ZERO_TASKS,
        READ_UNAVAILABLE,
        CORRUPT,
    }
)


def _clean(excinfo, *extra_sentinels) -> None:
    """Assert neither a cause nor a context carries any value."""

    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    rendered = "".join(
        traceback.format_exception(
            type(excinfo.value), excinfo.value, excinfo.value.__traceback__
        )
    )
    sentinels = (HOSTILE_TEXT, HOSTILE_SQL_TEXT, *extra_sentinels)
    for sentinel in sentinels:
        assert sentinel not in rendered
        assert sentinel not in str(excinfo.value)


def _clean_observation(observation) -> None:
    """Assert the classification vocabulary and the fixed repr."""

    assert observation.classification in _THE_CLASSIFICATION_VOCABULARY
    assert repr(observation) == OBSERVATION_REPR
    rendered = repr(observation) + str(observation.classification)
    assert HOSTILE_TEXT not in rendered
    assert HOSTILE_SQL_TEXT not in rendered


def _reader(store: CandidateStore):
    return store.prepare_spawn_audit_read_repository()


def _audit(reader, occurrence_id: str = "occ-dr-1"):
    return audit_sidecar_prepare_spawn_evidence(reader, occurrence_id)


# -- scene builders -----------------------------------------------------------


class _IntentOnlyScene:
    """Context manager building the pre-completion durable prefix.

    Registers the parent, takes running ownership, and appends the
    exact sequence-1 PREPARE INTENT through the unchanged repository —
    everything before the genuine c2b acceptance. ``manifest=True``
    additionally produces and accepts one genuine single-work-item
    manifest (two tasks) and nothing else.
    """

    def __init__(self, tmp_path, name: str, *, manifest: bool = False) -> None:
        self._tmp_path = tmp_path
        self._name = name
        self._manifest = manifest

    def __enter__(self):
        from trader.application import (
            DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
            DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
            AssembleSidecarPrepareManifestRequest,
            PrepareCapturedSource,
            PrepareSourceInventoryEntry,
            ProduceDailyReviewPrepareFactsRequest,
            assemble_sidecar_prepare_manifest,
            produce_daily_review_prepare_facts,
        )

        self.store = CandidateStore.open(self._tmp_path / self._name)
        try:
            job = c4b1._scheduled_job()
            self.store.job_repository().create(job)
            sidecar = self.store.sidecar_repository()
            sidecar.register(job)
            c4b1._running_owner(self.store)
            sidecar.append_checkpoint(
                SidecarCheckpointCommand(
                    occurrence_id="occ-dr-1",
                    phase=SidecarPhase.PREPARE,
                    kind=SidecarCheckpointKind.INTENT,
                    idempotency_key="fx-k-1",
                    operation_key="fx-op-prepare",
                    expected_attempt_count=1,
                    occurred_at=c4b1.CLAIMED_AT,
                    claim_token=OWNER_A[1],
                    predecessor_checkpoint_id=None,
                    evidence=c4b1.INTENT_EVIDENCE,
                )
            )
            self.manifest_record = None
            if self._manifest:
                occurrence = sidecar.get("occ-dr-1")
                intent = occurrence.checkpoints[0]
                envelope = {
                    "$schema": c4b1.DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
                    "source_id": "source-0",
                    "occurrence_id": "occ-dr-1",
                    "parent_job_fingerprint": occurrence.parent_job_fingerprint,
                    "intent_checkpoint_id": intent.checkpoint_id,
                    "intent_fingerprint": intent.semantic_fingerprint,
                    "candidate": c4b1._ready_candidate("cand-1", 0),
                }
                capture = c4b1._capture_bytes(envelope)
                production = produce_daily_review_prepare_facts(
                    ProduceDailyReviewPrepareFactsRequest(
                        producer_contract_version=(
                            DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                        ),
                        occurrence=occurrence,
                        source_inventory=(
                            PrepareSourceInventoryEntry(
                                source_id="source-0",
                                captured_sha256=hashlib.sha256(
                                    capture
                                ).hexdigest(),
                            ),
                        ),
                        captures=(
                            PrepareCapturedSource(
                                source_id="source-0", content_bytes=capture
                            ),
                        ),
                    )
                )
                assembled = assemble_sidecar_prepare_manifest(
                    AssembleSidecarPrepareManifestRequest(
                        assembler_contract_version=(
                            DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
                        ),
                        occurrence=occurrence,
                        facts=production.fact_set,
                        expected_attempt_count=1,
                        occurred_at=ACCEPTED_AT,
                        claim_token=OWNER_A[1],
                        code_revision=c4b1.CODE_REVISION,
                    )
                )
                self.manifest_record = sidecar.accept_prepare_manifest(
                    assembled.accept_command
                )
            self.repository = sidecar
            return self
        except BaseException:
            self.store.close()
            raise

    def __exit__(self, exc_type, exc, tb) -> None:
        self.store.close()


def _committed(scene):
    """One genuine committed spawn completion over a prefix-3 scene."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result


def _extend_chain(repository, through: int) -> None:
    """Append foreign fixture checkpoints past the current head."""

    from trader.jobs import SidecarEvidenceRef

    current = repository.get("occ-dr-1").checkpoints
    head = current[-1]
    predecessor = head.checkpoint_id
    for index in range(len(current) + 1, through + 1):
        phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[index - 1]
        record = repository.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=phase,
                kind=kind,
                idempotency_key=f"fx-k-{index}",
                operation_key=(
                    head.operation_key
                    if kind is SidecarCheckpointKind.COMPLETED
                    else f"fx-op-{phase.value}"
                ),
                expected_attempt_count=1,
                occurred_at=MID_LEASE,
                claim_token=OWNER_A[1],
                predecessor_checkpoint_id=predecessor,
                evidence=(
                    SidecarEvidenceRef(
                        ref=f"evidence://fx-{index}", sha256=SHA_A
                    ),
                ),
            )
        )
        predecessor = record.checkpoint_id
        head = record


def _variant_manifest(genuine, *, zero_tasks: bool):
    """One strictly valid variant manifest of a genuine one.

    Rebuilds the canonical semantic payload with an empty
    ``work_items`` array (``zero_tasks``) or with the first task id
    perturbed, so the reconstructed value satisfies every constructor
    invariant — the recomputed fingerprint and derived identity
    included — while carrying different content than the genuine row.
    """

    payload = sidecar_prepare_manifest_payload(genuine)
    if zero_tasks:
        work_items = ()
        payload["work_items"] = []
    else:
        item = genuine.work_items[0]
        task = item.tasks[0]
        variant_id = task.task_id + "-variant"
        variant_task = dataclasses.replace(task, task_id=variant_id)
        variant_item = dataclasses.replace(
            item, tasks=(variant_task, *item.tasks[1:])
        )
        work_items = (variant_item, *genuine.work_items[1:])
        payload["work_items"][0]["tasks"][0]["task_id"] = variant_id
    fingerprint = sha256_hex(canonical_json(payload))
    return DailyReviewSidecarPrepareManifest(
        manifest_schema_version=genuine.manifest_schema_version,
        producer_contract=genuine.producer_contract,
        producer_contract_version=genuine.producer_contract_version,
        occurrence_id=genuine.occurrence_id,
        parent_job_identity=genuine.parent_job_identity,
        parent_job_fingerprint=genuine.parent_job_fingerprint,
        intent_checkpoint_id=genuine.intent_checkpoint_id,
        intent_fingerprint=genuine.intent_fingerprint,
        intent_operation_key=genuine.intent_operation_key,
        intent_idempotency_key=genuine.intent_idempotency_key,
        intent_evidence=genuine.intent_evidence,
        inputs=genuine.inputs,
        work_plan=genuine.work_plan,
        work_items=work_items,
        manifest_fingerprint=fingerprint,
        manifest_id=derive_sidecar_prepare_manifest_id(
            genuine.intent_checkpoint_id, fingerprint
        ),
    )


def _insert_manifest_row(store, manifest, *, accepted_at: datetime) -> None:
    row = sidecar_prepare_manifest_row(
        manifest,
        authorized_attempt_count=1,
        accepted_at=accepted_at,
        recorded_at=accepted_at + timedelta(minutes=1),
    )
    columns = ",".join(row)
    placeholders = ",".join("?" for _ in row)
    store.conn.execute(
        f"INSERT INTO {MANIFEST_TABLE} ({columns}) VALUES ({placeholders})",
        tuple(row.values()),
    )


#: Relaxed rebuilds of the two audited sidecar relations for
#: out-of-contract row counts: identical columns and primary keys, but
#: none of the CHECK/unique/foreign-key fences the genuine generation
#: enforces. Only the already-constructed repository of the store
#: opened before the rebuild reads them.
_RELAXED_MANIFEST_DDL = f"""
CREATE TABLE {MANIFEST_TABLE} (
  manifest_id TEXT NOT NULL PRIMARY KEY,
  occurrence_id TEXT NOT NULL,
  manifest_schema_version INTEGER NOT NULL,
  producer_contract TEXT NOT NULL,
  producer_contract_version INTEGER NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  intent_operation_key TEXT NOT NULL,
  intent_idempotency_key TEXT NOT NULL,
  manifest_fingerprint TEXT NOT NULL,
  work_plan_id TEXT NOT NULL,
  work_plan_sha256 TEXT NOT NULL,
  input_count INTEGER NOT NULL,
  work_item_count INTEGER NOT NULL,
  task_count INTEGER NOT NULL,
  output_expectation_count INTEGER NOT NULL,
  authorized_attempt_count INTEGER NOT NULL,
  accepted_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""

_RELAXED_SPAWN_ATTEMPT_DDL = f"""
CREATE TABLE {SPAWN_ATTEMPT_TABLE} (
  attempt_id TEXT NOT NULL PRIMARY KEY,
  idempotency_key TEXT NOT NULL,
  receipt_schema_version INTEGER NOT NULL,
  state TEXT NOT NULL,
  occurrence_id TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  intent_operation_key TEXT NOT NULL,
  intent_idempotency_key TEXT NOT NULL,
  descriptor_contract_version INTEGER NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  descriptor_unit_count INTEGER NOT NULL,
  unit_ordinal INTEGER NOT NULL,
  work_item_ordinal INTEGER NOT NULL,
  task_ordinal INTEGER NOT NULL,
  unit_id TEXT NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  work_item_id TEXT NOT NULL,
  work_item_semantic_sha256 TEXT NOT NULL,
  task_id TEXT NOT NULL,
  task_spec_sha256 TEXT NOT NULL,
  route_id TEXT NOT NULL,
  route_fingerprint TEXT NOT NULL,
  blind_packet_id TEXT NOT NULL,
  blind_packet_sha256 TEXT NOT NULL,
  output_count INTEGER NOT NULL,
  authorized_attempt_count INTEGER NOT NULL,
  attempt_ordinal INTEGER NOT NULL,
  requested_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""

#: One relaxed rebuild of the audited v14 binding relation for
#: out-of-contract row shapes and counts: identical columns and the
#: binding-id primary key, but none of the CHECK/foreign-key fences the
#: genuine generation enforces.
_RELAXED_CHILD_BINDING_DDL = f"""
CREATE TABLE {CHILD_BINDING_TABLE} (
  binding_id TEXT NOT NULL PRIMARY KEY,
  binding_schema_version INTEGER NOT NULL,
  occurrence_id TEXT NOT NULL,
  source_checkpoint_id TEXT NOT NULL,
  source_checkpoint_sequence INTEGER NOT NULL,
  source_checkpoint_phase TEXT NOT NULL,
  source_checkpoint_kind TEXT NOT NULL,
  source_checkpoint_fingerprint TEXT NOT NULL,
  child_job_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  descriptor_contract_version INTEGER NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  inventory_contract_version INTEGER NOT NULL,
  inventory_id TEXT NOT NULL,
  inventory_fingerprint TEXT NOT NULL,
  spec_contract_version INTEGER NOT NULL,
  spec_id TEXT NOT NULL,
  spec_fingerprint TEXT NOT NULL,
  unit_id TEXT NOT NULL,
  unit_ordinal INTEGER NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  proof_id TEXT NOT NULL,
  proof_fingerprint TEXT NOT NULL,
  accepted_external_handle TEXT NOT NULL,
  batch_unit_count INTEGER NOT NULL,
  source_payload BLOB NOT NULL,
  source_payload_sha256 TEXT NOT NULL,
  envelope_payload BLOB NOT NULL,
  envelope_fingerprint TEXT NOT NULL,
  child_job_snapshot BLOB NOT NULL,
  child_job_fingerprint TEXT NOT NULL,
  child_created_at TEXT NOT NULL,
  child_scheduled_at TEXT NOT NULL,
  child_deadline_at TEXT NOT NULL,
  child_max_attempts INTEGER NOT NULL,
  child_input_ref TEXT NOT NULL,
  child_input_hash TEXT NOT NULL,
  child_input_payload BLOB NOT NULL,
  child_input_payload_sha256 TEXT NOT NULL,
  registered_at TEXT NOT NULL
)
"""


def _relax_table(store: CandidateStore, table: str, ddl: str) -> None:
    """Rebuild one table relaxed, preserving its current rows."""

    columns = [
        row[1]
        for row in store.conn.execute(f"PRAGMA table_info({table})")
    ]
    rows = [
        dict(row)
        for row in store.conn.execute(f"SELECT * FROM {table}")
    ]
    # Foreign keys are disabled only for the two DDL statements: the
    # genuine generation's relations are parents of later sidecar
    # tables, and the relaxed rebuild must not be blocked by rows the
    # read under test never touches.
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(f"DROP TABLE {table}")
    store.conn.execute(ddl)
    store.conn.execute("PRAGMA foreign_keys = ON")
    for row in rows:
        inserted = ",".join(columns)
        placeholders = ",".join("?" for _ in columns)
        store.conn.execute(
            f"INSERT INTO {table} ({inserted}) VALUES ({placeholders})",
            tuple(row[column] for column in columns),
        )


def _insert_dummy_events(store, count: int, job_id: str) -> None:
    """Genuine-shaped filler event rows past the existing ledger."""

    existing = store.conn.execute(
        "SELECT COUNT(*) FROM job_transition_events WHERE job_id = ?",
        (job_id,),
    ).fetchone()[0]
    rows = [
        (
            None,
            1,
            job_id,
            existing + index + 1,
            f"fx-key-{index}",
            "f" * 64,
            "{}",
            "{}",
            "{}",
            "running",
            "running",
            0,
            0,
            "2026-01-01T00:00:00.000000+00:00",
        )
        for index in range(count)
    ]
    store.conn.executemany(
        "INSERT INTO job_transition_events (id, schema_version, job_id, "
        "sequence, idempotency_key, fingerprint, prior_job_json, "
        "command_json, result_json, prior_status, result_status, "
        "prior_attempt_count, result_attempt_count, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


class _FailingConn:
    """Test-only connection wrapper injecting hostile SQL failures."""

    def __init__(self, conn, fail_prefixes: tuple[str, ...]) -> None:
        self._conn = conn
        self._fail_prefixes = fail_prefixes

    def execute(self, sql, *args):
        for prefix in self._fail_prefixes:
            if sql.strip().upper().startswith(prefix):
                raise sqlite3.OperationalError(HOSTILE_SQL_TEXT)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _TypedRaisingConn:
    """A connection raising typed corruption over hostile SQL text."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql, *args):
        raise SidecarPrepareSpawnAuditReadCorruption(HOSTILE_TEXT)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _RollbackFailingConn:
    """Delegates every read but fails the best-effort rollback."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql, *args):
        if sql.strip().upper().startswith("ROLLBACK"):
            raise sqlite3.OperationalError(HOSTILE_SQL_TEXT)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _MidReadRivalConn:
    """Runs one rival action just before one later scoped read."""

    def __init__(self, conn, action, marker: str) -> None:
        self._conn = conn
        self._action = action
        self._marker = marker
        self._fired = False

    def execute(self, sql, *args):
        if not self._fired and self._marker in sql:
            self._fired = True
            self._action()
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _DoctoredLengthConn:
    """Test-only connection doctoring one bounded length precheck."""

    def __init__(self, conn, rows) -> None:
        self._conn = conn
        self._rows = rows

    def execute(self, sql, *args):
        if "length(payload_json)" in sql and MANIFEST_TABLE in sql:

            class _Cursor:
                def __init__(self, rows) -> None:
                    self._rows = rows

                def __iter__(self):
                    return iter(self._rows)

                def fetchall(self):
                    raise AssertionError("fetchall must never be used")

            return _Cursor(self._rows)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _ServingPort:
    """One port serving a fixed scene value and counting calls."""

    def __init__(self, scene) -> None:
        self._scene = scene
        self.calls = 0

    def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
        self.calls += 1
        return self._scene


class _HostileGetAttrPort:
    """A port whose attribute access raises hostile text."""

    def __getattribute__(self, name):
        raise RuntimeError(HOSTILE_TEXT)


class _CountingCursor:
    """A lazy hostile cursor counting pulls; fetchall is a canary.

    Iterates one row per ``__next__`` call and records every pull and
    any ``fetchall`` call, so the bounded-materialization contract —
    at most ``limit`` rows pulled, ``fetchall`` never used — is
    observable from the outside.
    """

    def __init__(self, rows, state: dict) -> None:
        self._rows = rows
        self._state = state
        self._index = 0

    def __iter__(self):
        return self

    def __next__(self):
        self._state["pulls"] += 1
        if self._index >= len(self._rows):
            raise StopIteration
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self):
        self._state["fetchall"] += 1
        return list(self._rows)

    def fetchone(self):
        self._state["pulls"] += 1
        return self._rows[0] if self._rows else None


class _HostileCursorConn:
    """Serves one oversized lazy cursor for one marked query."""

    def __init__(self, conn, marker: str, row_count: int) -> None:
        self._conn = conn
        self._marker = marker
        self._row_count = row_count
        self.state = {"pulls": 0, "fetchall": 0}

    def execute(self, sql, *args):
        if self._marker in sql:
            rows = [(index,) for index in range(self._row_count)]
            return _CountingCursor(rows, self.state)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _RecordingConn:
    """Delegating connection wrapper recording every executed SQL text.

    Every statement still runs against the real isolated V3 store; the
    recording makes the query ORDER of one read observable from the
    outside, so a test can prove a rejection happened inside a bounded
    scalar preflight and a later full-row payload SELECT was never
    issued. The parallel ``calls`` list additionally records each
    statement's bound parameters, so read-key order is observable too.
    """

    def __init__(self, conn) -> None:
        self._conn = conn
        self.statements: list[str] = []
        self.calls: list[tuple[str, tuple]] = []

    def execute(self, sql, *args):
        self.statements.append(sql)
        self.calls.append((sql, args))
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _forge_checkpoint(
    store: CandidateStore, sequence: int, *, evidence=None, predecessor=None
) -> tuple[str, str]:
    """Rewrite one checkpoint row over forged evidence, re-fingerprinted.

    The row's evidence tuple and optionally its predecessor columns are
    replaced and the semantic fingerprint plus derived checkpoint id
    are recomputed over the row's complete semantics, so the forged
    row decodes and chain-validates exactly like a genuine one — the
    only remaining witness to the forgery is the audit's phase-evidence
    comparison. Returns the new ``(checkpoint_id, fingerprint)``.
    """

    # The row is read and decoded standalone — never through the
    # chain-validating repository read — because a multi-row forgery
    # briefly leaves later lineage columns pointing at old identities.
    from trader.persistence.sidecar_checkpoint import (
        decode_sidecar_checkpoint_row,
    )

    row = store.conn.execute(
        f"SELECT * FROM {CHECKPOINT_TABLE} "
        "WHERE occurrence_id = ? AND sequence = ?",
        ("occ-dr-1", sequence),
    ).fetchone()
    parent_job_id = store.conn.execute(
        "SELECT parent_job_id FROM daily_review_sidecar_occurrences "
        "WHERE occurrence_id = ?",
        ("occ-dr-1",),
    ).fetchone()[0]
    record = decode_sidecar_checkpoint_row(
        row, occurrence_id="occ-dr-1", parent_job_id=parent_job_id
    )
    new_evidence = record.evidence if evidence is None else evidence
    predecessor_id = record.predecessor_checkpoint_id
    predecessor_fingerprint = record.predecessor_fingerprint
    if predecessor is not None:
        predecessor_id, predecessor_fingerprint = predecessor
    fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id=record.occurrence_id,
        parent_job_id=record.parent_job_id,
        sequence=record.sequence,
        phase=record.phase,
        kind=record.kind,
        operation_key=record.operation_key,
        authorized_attempt_count=record.authorized_attempt_count,
        occurred_at=record.occurred_at,
        predecessor_checkpoint_id=predecessor_id,
        predecessor_fingerprint=predecessor_fingerprint,
        evidence=new_evidence,
    )
    checkpoint_id = derive_sidecar_checkpoint_id(
        record.occurrence_id, record.idempotency_key, fingerprint
    )
    # Foreign keys are disabled only for the one UPDATE: the forged
    # checkpoint id deliberately breaks the spawn-attempt and later
    # foreign-key references the genuine chain established.
    store.conn.execute("PRAGMA foreign_keys = OFF")
    store.conn.execute(
        f"UPDATE {CHECKPOINT_TABLE} SET evidence_json = ?, "
        "semantic_fingerprint = ?, checkpoint_id = ?, "
        "predecessor_checkpoint_id = ?, predecessor_fingerprint = ? "
        "WHERE occurrence_id = ? AND sequence = ?",
        (
            encode_sidecar_evidence(new_evidence),
            fingerprint,
            checkpoint_id,
            predecessor_id,
            predecessor_fingerprint,
            "occ-dr-1",
            sequence,
        ),
    )
    store.conn.execute("PRAGMA foreign_keys = ON")
    return (checkpoint_id, fingerprint)


def _forged_sub_manifest_descriptor_pair(value, manifest):
    """One descriptor pair over the manifest minus its last work item.

    Reuses the audit composition's own re-derivation over a read-only
    proxy carrying the truncated work items, so the forged pair is
    exactly the descriptor a missing-task SPAWN intent would carry:
    internally consistent, content-addressed over the sub-manifest,
    and distinguishable only by the audit's comparison against the
    full validated manifest.
    """

    import types

    proxy = types.SimpleNamespace(
        work_items=manifest.work_items[:-1],
        manifest_id=manifest.manifest_id,
        manifest_fingerprint=manifest.manifest_fingerprint,
        work_plan=manifest.work_plan,
    )
    descriptor = composition_module._rederived_descriptor(
        value, proxy, value.checkpoints[1], _proof_pair(value)
    )
    return (descriptor.descriptor_id, descriptor.descriptor_fingerprint)


def _proof_pair(value) -> tuple[str, str]:
    """The carried c3b proof pair of the scene's sequence-2 evidence."""

    item = value.checkpoints[1].evidence[0]
    return (item.ref, item.sha256)


# -- matrix 1: MISSING_PLAN and the corrupt-manifest branch --------------------


def test_a_valid_prepare_intent_with_absent_manifest_is_missing_plan(tmp_path):
    with _IntentOnlyScene(tmp_path, "missing-plan.db") as scene:
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.manifest is None
        assert len(value.checkpoints) == 1
        assert value.spawn_attempts == ()
        assert repr(value) == SCENE_REPR
        observation = _audit(reader)
        assert observation.classification is MISSING_PLAN
        assert observation.checkpoint_head_sequence == 1
        assert observation.expected_task_count is None
        assert observation.expected_task_ids is None
        assert observation.observed_spawn_unit_count == 0
        _clean_observation(observation)


def test_a_present_corrupt_manifest_row_is_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "corrupt-manifest.db", manifest=True) as scene:
        payload = sidecar_prepare_manifest_payload(
            scene.manifest_record.manifest
        )
        damaged = canonical_json(payload)[:-2]
        scene.store.conn.execute(
            f"UPDATE {MANIFEST_TABLE} SET payload_json = ? "
            "WHERE occurrence_id = ?",
            (damaged, "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        assert observation.expected_task_count is None
        _clean_observation(observation)


def test_a_registered_occurrence_with_an_empty_prefix_is_missing_plan(tmp_path):
    # The Codex scope correction: the valid V3-04V1 occurrence value
    # permits the empty checkpoint tuple, and a strictly valid
    # registered occurrence whose PREPARE has not yet emitted
    # sequence-1 INTENT and whose manifest row is absent is the
    # genuine-absence MISSING_PLAN scope — never corruption — with the
    # expected tasks unknown.
    store = CandidateStore.open(tmp_path / "no-intent.db")
    try:
        job = c4b1._scheduled_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        reader = _reader(store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.checkpoints == ()
        assert value.manifest is None
        assert value.spawn_attempts == ()
        observation = _audit(reader)
        assert observation.classification is MISSING_PLAN
        assert observation.checkpoint_head_sequence == 0
        assert observation.expected_task_count is None
        assert observation.expected_task_ids is None
        assert observation.observed_spawn_unit_count == 0
        assert observation.parent_status is c4b1.JobStatus.SCHEDULED
        _clean_observation(observation)
    finally:
        store.close()


def test_an_empty_prefix_with_a_present_manifest_is_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "empty-manifest.db", manifest=True) as scene:
        # Delete the whole checkpoint chain under the accepted manifest
        # row: the c2b acceptance presupposes its sequence-1 intent, so
        # a manifest over an empty chain is inconsistent history, never
        # a readable plan.
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(
            f"DELETE FROM {CHECKPOINT_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_spawn_rows_without_their_sequence_3_chain_are_corruption(tmp_path):
    # One register-only store whose chain is empty, and one genuine
    # prefix-3 scene carrying a recorded spawn-attempt request row; the
    # decodable genuine row copied beside the empty chain is present
    # inconsistent history — the c4b1 write contract binds every
    # request to the chain-ending sequence-3 SPAWN INTENT.
    empty = CandidateStore.open(tmp_path / "empty.db")
    try:
        job = c4b1._scheduled_job()
        empty.job_repository().create(job)
        empty.sidecar_repository().register(job)
        with c4b1._attempt_scene(tmp_path, "unit-source.db", chain=3) as source:
            request = c4b1._request(source.spawn_result, unit_ordinal=1)
            c4b1.SidecarSpawnAttemptRequestService(
                source.repository
            ).request_spawn_attempt(request)
            row = dict(
                source.store.conn.execute(
                    f"SELECT * FROM {SPAWN_ATTEMPT_TABLE} "
                    "WHERE occurrence_id = ? AND unit_ordinal = 1",
                    ("occ-dr-1",),
                ).fetchone()
            )
        columns = ",".join(row)
        placeholders = ",".join("?" for _ in row)
        empty.conn.execute("PRAGMA foreign_keys = OFF")
        empty.conn.execute(
            f"INSERT INTO {SPAWN_ATTEMPT_TABLE} ({columns}) "
            f"VALUES ({placeholders})",
            tuple(row.values()),
        )
        empty.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(empty)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT
    finally:
        empty.close()


def test_a_chain_past_the_acceptance_boundary_without_manifest_is_corruption(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "boundary.db", chain=3) as scene:
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


# -- matrix 2/3: EXPECTED_SPAWN_MISSING across every short prefix --------------


def test_a_manifest_only_prefix_is_expected_spawn_missing(tmp_path):
    with _IntentOnlyScene(tmp_path, "manifest-only.db", manifest=True) as scene:
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 1
        assert observation.expected_task_count == 2
        assert observation.expected_task_ids == tuple(
            task.task_id
            for item in scene.manifest_record.manifest.work_items
            for task in item.tasks
        )
        assert observation.observed_spawn_unit_count == 0
        _clean_observation(observation)


def test_the_genuine_prefix_three_is_expected_spawn_missing(tmp_path):
    with c4b1._attempt_scene(tmp_path, "prefix-3.db", chain=3) as scene:
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 3
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 0
        _clean_observation(observation)


def test_a_prepare_completed_prefix_without_spawn_intent_is_missing(tmp_path):
    with c4b1._attempt_scene(tmp_path, "head2.db", chain=3) as scene:
        # Trim the durable chain back to its sequence-2 prefix: the
        # genuine scene reached three, so deleting the sequence-3 row
        # leaves the valid shorter prefix of a completed PREPARE.
        scene.store.conn.execute(
            f"DELETE FROM {CHECKPOINT_TABLE} "
            "WHERE occurrence_id = ? AND sequence = 3",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        observation = _audit(reader)
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 2
        assert observation.expected_task_count == 4
        _clean_observation(observation)


def test_zero_observed_spawn_units_is_still_missing_evidence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-units.db", chain=3) as scene:
        # The genuine prefix-3 scene records no spawn-attempt request:
        # zero observed SPAWN units beside four expected tasks is
        # missing durable evidence, never success.
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 0


def test_partial_observed_spawn_units_stay_missing_evidence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "partial-units.db", chain=3) as scene:
        request = c4b1._request(scene.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(request)
        observation = _audit(_reader(scene.store))
        assert observation.classification is SPAWN_MISSING
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 1


# -- matrix 4: the exact valid SPAWN COMPLETED boundary -----------------------


def test_an_exact_valid_spawn_completed_boundary_verifies_the_inventory_pair(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "present.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert len(value.checkpoints) == 4
        assert len(value.spawn_attempts) == 4
        assert value.child_bindings == ()
        observation = _audit(reader)
        # The e1c refinement: the verified sequence-4 view with no
        # binding rows reports exactly the missing-registration-evidence
        # observation — never the e1b combined member, never GREEN.
        assert observation.classification is CHILD_ABSENT
        assert observation.checkpoint_head_sequence == 4
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 4
        assert observation.parent_status is c4b1.JobStatus.RUNNING
        _clean_observation(observation)
        # The vocabulary is closed: no GREEN, complete, or success
        # member exists and none is ever returned.
        member_names = {
            member.name for member in SidecarPrepareSpawnAuditClassification
        }
        assert "GREEN" not in member_names
        assert observation.classification.name not in (
            "GREEN",
            "COMPLETE",
            "SUCCESS",
        )


@pytest.mark.parametrize("head", [5, 6, 8])
def test_an_advanced_valid_head_keeps_the_historical_spawn_slot(tmp_path, head):
    with c4b1._attempt_scene(tmp_path, f"head-{head}.db", chain=3) as scene:
        _committed(scene)
        _extend_chain(scene.repository, head)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_ABSENT
        assert observation.checkpoint_head_sequence == head
        _clean_observation(observation)


def test_a_terminal_parent_is_an_observation_never_success(tmp_path):
    with c4b1._attempt_scene(tmp_path, "terminal.db", chain=3) as scene:
        _committed(scene)
        c4b1._complete_parent(scene.store)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_ABSENT
        assert observation.parent_status is c4b1.JobStatus.COMPLETED
        _clean_observation(observation)


# -- matrix 5: zero tasks, wrong-chain evidence, duplicates, reordering --------


def test_zero_expected_tasks_is_an_observation_never_success(tmp_path):
    with _IntentOnlyScene(tmp_path, "zero.db", manifest=True) as scene:
        genuine = scene.manifest_record.manifest
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        variant = _variant_manifest(genuine, zero_tasks=True)
        assert variant.work_items == ()
        _insert_manifest_row(scene.store, variant, accepted_at=ACCEPTED_AT)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.manifest.manifest.work_items == ()
        observation = _audit(reader)
        assert observation.classification is ZERO_TASKS
        assert observation.expected_task_count == 0
        assert observation.expected_task_ids == ()
        assert observation.checkpoint_head_sequence == 1
        _clean_observation(observation)


def test_spawn_evidence_bound_to_another_manifest_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "swap.db", chain=3) as scene:
        genuine = scene.manifest_record.manifest
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        variant = _variant_manifest(genuine, zero_tasks=False)
        assert variant.manifest_id != genuine.manifest_id
        _insert_manifest_row(scene.store, variant, accepted_at=ACCEPTED_AT)
        reader = _reader(scene.store)
        # The swapped row decodes and binds the same intent, so the
        # seam reads it; the durable sequence-2/3 evidence still
        # resolves the genuine manifest identity, so the audit's
        # linkage comparison classifies corruption.
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert value.manifest.manifest.manifest_id == variant.manifest_id
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_refingerprinted_forged_sequence4_descriptor_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-seq4.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        record = value.checkpoints[3]
        # Re-fingerprinted forgery: the durable row's descriptor pair is
        # replaced and the checkpoint's semantic fingerprint and derived
        # id are fully recomputed, so the row decodes and chain-validates
        # exactly like a genuine one — only the audit's re-derived
        # descriptor comparison detects the forgery.
        forged = (
            record.evidence[0],
            SidecarEvidenceRef(ref="drssd_" + "f" * 64, sha256="e" * 64),
            record.evidence[2],
        )
        _forge_checkpoint(scene.store, 4, evidence=forged)
        reforged = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert len(reforged.checkpoints) == 4
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_refingerprinted_truncated_sequence3_evidence_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-seq3.db", chain=3) as scene:
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        record = value.checkpoints[2]
        # A four-entry SPAWN INTENT evidence tuple — the descriptor pair
        # dropped — re-fingerprinted so the row stays internally
        # consistent; the exact frozen c4a five-entry mint tuple is the
        # only witness.
        forged = record.evidence[:4]
        _forge_checkpoint(scene.store, 3, evidence=forged)
        assert _audit(reader).classification is CORRUPT


def test_a_missing_task_spawn_descriptor_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-missing.db", chain=3) as scene:
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        manifest = value.manifest.manifest
        assert len(manifest.work_items) == 2
        assert value.spawn_attempts == ()
        # The forged descriptor is the fully consistent descriptor of
        # the manifest minus its last work item — a SPAWN intent over a
        # missing task — carried by a sequence-3 row re-fingerprinted
        # over its complete semantics: every individual row decodes,
        # the chain validates, the manifest is genuine, and zero spawn
        # units are observed; only the audit's re-derivation over the
        # full validated manifest detects the missing task.
        forged_pair = _forged_sub_manifest_descriptor_pair(value, manifest)
        intent = value.checkpoints[2]
        forged_intent = (
            intent.evidence[0],
            intent.evidence[1],
            intent.evidence[2],
            intent.evidence[3],
            SidecarEvidenceRef(ref=forged_pair[0], sha256=forged_pair[1]),
        )
        assert forged_pair != (intent.evidence[4].ref, intent.evidence[4].sha256)
        _forge_checkpoint(scene.store, 3, evidence=forged_intent)
        reforged = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        assert len(reforged.checkpoints) == 3
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_forged_sequence4_inventory_pair_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "forge-inventory.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        value = reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        record = value.checkpoints[3]
        # The e1b tightening: the c4c1 terminal-inventory pair of the
        # sequence-4 evidence is no longer carried opaque — it is
        # independently rebuilt from this same read view's persisted
        # provider rows, so a re-fingerprinted forged pair (the row
        # stays decodable and chain-valid) now fails the rebuilt-pair
        # comparison and is present corruption, never the positive
        # observation e1a had to settle for.
        forged = (
            SidecarEvidenceRef(
                ref="drssti_" + "9" * 64, sha256="8" * 64
            ),
            record.evidence[1],
            record.evidence[2],
        )
        _forge_checkpoint(scene.store, 4, evidence=forged)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_duplicate_manifest_row_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "dup-manifest.db", manifest=True) as scene:
        _relax_table(
            scene.store, MANIFEST_TABLE, _RELAXED_MANIFEST_DDL
        )
        row = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
                ("occ-dr-1",),
            ).fetchone()
        )
        row["manifest_id"] = row["manifest_id"] + "-dup"
        columns = ",".join(row)
        placeholders = ",".join("?" for _ in row)
        scene.store.conn.execute(
            f"INSERT INTO {MANIFEST_TABLE} ({columns}) "
            f"VALUES ({placeholders})",
            tuple(row.values()),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_a_skipped_checkpoint_sequence_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "skip.db", chain=3) as scene:
        scene.store.conn.execute(
            f"DELETE FROM {CHECKPOINT_TABLE} "
            "WHERE occurrence_id = ? AND sequence = 2",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_a_tampered_checkpoint_semantic_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "foreign.db") as scene:
        # The in-scope checkpoint row's operation key is tampered: the
        # recomputed semantic fingerprint no longer matches the stored
        # one, so the row is present cross-wired corruption. (A row
        # moved wholly to another occurrence id is simply out of the
        # scoped read — the scope then observes the valid empty prefix,
        # per the Codex scope correction.)
        scene.store.conn.execute(
            f"UPDATE {CHECKPOINT_TABLE} SET operation_key = ? "
            "WHERE occurrence_id = ?",
            ("fx-hostile", "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_a_damaged_manifest_length_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "length.db", manifest=True) as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _DoctoredLengthConn(real, [(None,)])
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_an_oversized_manifest_length_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "big-length.db", manifest=True) as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _DoctoredLengthConn(
            real,
            [(SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES + 1,)],
        )
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_a_tampered_spawn_unit_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tampered-unit.db", chain=3) as scene:
        request = c4b1._request(scene.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(request)
        scene.store.conn.execute(
            f"UPDATE {SPAWN_ATTEMPT_TABLE} SET task_id = ? "
            "WHERE occurrence_id = ? AND unit_ordinal = 1",
            ("task-hostile", "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_an_over_budget_spawn_unit_batch_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unit-budget.db", chain=3) as scene:
        request = c4b1._request(scene.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            scene.repository
        ).request_spawn_attempt(request)
        _relax_table(
            scene.store, SPAWN_ATTEMPT_TABLE, _RELAXED_SPAWN_ATTEMPT_DDL
        )
        genuine = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {SPAWN_ATTEMPT_TABLE} "
                "WHERE occurrence_id = ? AND unit_ordinal = 1",
                ("occ-dr-1",),
            ).fetchone()
        )
        for ordinal in range(
            2, SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS + 2
        ):
            row = dict(genuine)
            row["attempt_id"] = f"fx-attempt-{ordinal}"
            row["idempotency_key"] = f"fx-key-{ordinal}"
            row["unit_id"] = f"fx-unit-{ordinal}"
            row["unit_ordinal"] = ordinal
            columns = ",".join(row)
            placeholders = ",".join("?" for _ in row)
            scene.store.conn.execute(
                f"INSERT INTO {SPAWN_ATTEMPT_TABLE} ({columns}) "
                f"VALUES ({placeholders})",
                tuple(row.values()),
            )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_a_missing_parent_projection_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "no-parent.db") as scene:
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(
            "DELETE FROM jobs WHERE job_id = ?", ("job-dr-1",)
        )
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_a_mutated_immutable_parent_field_is_typed_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "drift.db") as scene:
        scene.store.conn.execute(
            "UPDATE jobs SET input_ref = ? WHERE job_id = ?",
            ("runs/run-9/inputs.json", "job-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


def test_an_oversized_parent_event_ledger_is_the_no_proof_outcome(tmp_path):
    with _IntentOnlyScene(tmp_path, "events.db") as scene:
        _insert_dummy_events(
            scene.store,
            SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET,
            "job-dr-1",
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)


# -- matrix 6: one coherent snapshot and every uncertain read ------------------


def test_one_read_view_survives_a_mid_read_rival_commit(tmp_path):
    path = tmp_path / "rival.db"
    with c4b1._attempt_scene(tmp_path, "rival.db", chain=3) as scene:
        reader = _reader(scene.store)
        # WAL mode: a rival writer may commit while this reader's
        # transaction is open, which is the only way to interleave a
        # durable change between the reader's occurrence read and its
        # later scoped reads inside one invocation.
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            == "wal"
        )
        fired: list[bool] = []

        def rival_commit() -> None:
            rival = CandidateStore.open(path)
            try:
                records = rival.sidecar_repository().get("occ-dr-1").checkpoints
                head = records[-1]
                intent = records[2]
                # The rival's completion row carries the exact frozen
                # c4c2 three-entry mint-tuple shape — a carried
                # inventory pair over no persisted provider rows, the
                # SPAWN intent's own descriptor
                # pair, and the intent record pair — so the later read
                # classifies the advanced state through the audit's
                # exact phase-evidence validation plus the e1b
                # rebuilt-pair comparison, which the rival's
                # provider-less forged inventory pair can never
                # satisfy.
                descriptor_pair = intent.evidence[4]
                rival.sidecar_repository().append_checkpoint(
                    SidecarCheckpointCommand(
                        occurrence_id="occ-dr-1",
                        phase=SidecarPhase.SPAWN,
                        kind=SidecarCheckpointKind.COMPLETED,
                        idempotency_key="fx-rival-4",
                        operation_key=head.operation_key,
                        expected_attempt_count=1,
                        occurred_at=MID_LEASE,
                        claim_token=OWNER_A[1],
                        predecessor_checkpoint_id=head.checkpoint_id,
                        evidence=(
                            SidecarEvidenceRef(
                                ref="drssti_" + "9" * 64, sha256="8" * 64
                            ),
                            SidecarEvidenceRef(
                                ref=descriptor_pair.ref,
                                sha256=descriptor_pair.sha256,
                            ),
                            SidecarEvidenceRef(
                                ref=intent.checkpoint_id,
                                sha256=intent.semantic_fingerprint,
                            ),
                        ),
                    )
                )
            finally:
                rival.close()
            fired.append(True)

        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(
            real_conn, rival_commit, "FROM daily_review_sidecar_checkpoints"
        )
        try:
            observation = _audit(reader)
        finally:
            reader._conn = real_conn
        # The rival really committed between the registration read and
        # the checkpoint read, and the reader's one deferred-transaction
        # snapshot still observed the earlier coherent three-checkpoint
        # prefix — manifest, checkpoints, and units together.
        assert fired == [True]
        assert observation.classification is SPAWN_MISSING
        assert observation.checkpoint_head_sequence == 3
        assert observation.expected_task_count == 4
        # The next read — a new transaction and snapshot — sees the
        # rival's committed truth as an advanced-but-forged boundary:
        # no provider rows exist to rebuild any inventory pair from,
        # so the e1b rebuilt-pair comparison classifies corruption.
        after = _audit(_reader(scene.store))
        assert after.classification is CORRUPT
        _clean_observation(after)


@pytest.mark.parametrize(
    "fail_prefixes",
    [
        ("BEGIN",),
        ("SELECT * FROM DAILY_REVIEW_SIDECAR_OCCURRENCES",),
        ("COMMIT",),
    ],
)
def test_sql_origin_failures_stay_read_unavailable(tmp_path, fail_prefixes):
    with _IntentOnlyScene(tmp_path, "sql-fail.db") as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _FailingConn(real, fail_prefixes)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
            observation = _audit(reader)
            assert observation.classification is READ_UNAVAILABLE
            _clean_observation(observation)
        finally:
            reader._conn = real


def test_typed_text_over_a_sql_call_stays_read_unavailable(tmp_path):
    with _IntentOnlyScene(tmp_path, "typed-sql.db") as scene:
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _TypedRaisingConn(real)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_a_failed_rollback_supersedes_a_classified_corruption(tmp_path):
    with _IntentOnlyScene(tmp_path, "rollback.db") as scene:
        # A mid-transaction classified corruption — the immutable
        # parent fingerprint drifted — whose best-effort rollback then
        # fails: the uncertain-read outcome supersedes the classified
        # category. (The empty checkpoint prefix is no longer a
        # corruption trigger, per the Codex scope correction.)
        scene.store.conn.execute(
            "UPDATE jobs SET input_ref = ? WHERE job_id = ?",
            ("runs/run-9/inputs.json", "job-dr-1"),
        )
        reader = _reader(scene.store)
        real = reader._conn
        reader._conn = _RollbackFailingConn(real)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


@pytest.mark.parametrize(
    "marker,limit",
    [
        ("FROM daily_review_sidecar_checkpoints", 9),
        ("FROM daily_review_sidecar_spawn_attempt_requests", 65),
        ("FROM daily_review_sidecar_prepare_manifests", 2),
    ],
)
def test_multi_row_reads_iterate_the_cursor_bounded_never_fetchall(
    tmp_path, marker, limit
):
    with _IntentOnlyScene(tmp_path, "cursor.db") as scene:
        reader = _reader(scene.store)
        real = reader._conn
        hostile = _HostileCursorConn(real, marker, row_count=limit * 20)
        reader._conn = hostile
        try:
            with pytest.raises(SidecarPrepareSpawnAuditReadCorruption):
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        finally:
            reader._conn = real
        # The frozen bounded-materialization contract: exactly the
        # budget plus its overflow probe rows were pulled from the
        # iterator — never farther — and fetchall was never used.
        assert hostile.state["pulls"] == limit
        assert hostile.state["fetchall"] == 0


# -- matrix 7: hostile arguments, ports, scenes, and values --------------------


@pytest.mark.parametrize("argument", [None, "", "   ", 123, object()])
def test_malformed_occurrence_arguments_reject_before_any_sql(tmp_path, argument):
    with _IntentOnlyScene(tmp_path, "args.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene(argument)
        _clean(excinfo)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            _audit(reader, argument)
        _clean(excinfo)


def test_an_unregistered_occurrence_is_the_typed_rejection(tmp_path):
    with _IntentOnlyScene(tmp_path, "absent.db") as scene:
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-none")
        _clean(excinfo)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            _audit(reader, "occ-none")
        _clean(excinfo)


def test_a_hostile_occurrence_id_never_escapes_into_any_error(tmp_path):
    with _IntentOnlyScene(tmp_path, "hostile-id.db") as scene:
        reader = _reader(scene.store)
        hostile = "occ-" + HOSTILE_TEXT
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene(hostile)
        _clean(excinfo)


def test_a_port_without_the_read_method_is_the_typed_rejection():
    # The plan's request-scope failure is the typed fixed-text
    # rejection — never a raw TypeError — and it is raised before any
    # port read with zero port I/O.
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(object(), "occ-dr-1")
    _clean(excinfo)

    # A present but non-callable read attribute is the same typed
    # rejection; nothing of the port runs.
    class _NonCallablePort:
        read_durable_prepare_spawn_audit_scene = 123

    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(_NonCallablePort(), "occ-dr-1")
    _clean(excinfo)

    # A hostile attribute access performs no port I/O and no hostile
    # text survives the rejection.
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(_HostileGetAttrPort(), "occ-dr-1")
    _clean(excinfo)


@pytest.mark.parametrize(
    "raised",
    [
        SidecarPrepareSpawnAuditReadRejection("typed"),
        SidecarPrepareSpawnAuditReadCorruption("typed"),
        ValueError(HOSTILE_TEXT),
        SidecarPrepareSpawnAuditReadCorruption(HOSTILE_TEXT),
    ],
)
def test_port_read_failures_normalize_to_fresh_categories(tmp_path, raised):
    class _RaisingPort:
        def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
            raise raised

    port = _RaisingPort()
    if isinstance(raised, SidecarPrepareSpawnAuditReadRejection):
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            _audit(port)
        _clean(excinfo)
        return
    observation = _audit(port)
    assert observation.classification in (CORRUPT, READ_UNAVAILABLE)
    _clean_observation(observation)


def test_a_non_scene_return_is_the_corrupt_observation(tmp_path):
    class _JunkPort:
        def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
            return "not-a-scene"

    observation = _audit(_JunkPort())
    assert observation.classification is CORRUPT
    _clean_observation(observation)


def test_doctored_scene_values_normalize_to_the_corrupt_observation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "doctor.db", chain=3) as scene:
        _committed(scene)
        value = _reader(scene.store).read_durable_prepare_spawn_audit_scene(
            "occ-dr-1"
        )
        assert len(value.spawn_attempts) == 4
        # The frozen scene fence rejects hostile shapes at construction
        # — a manifest dropped under an advanced head, a repeated spawn
        # unit, a foreign occurrence id, an empty checkpoint tuple
        # beside a present manifest, and a non-hex fingerprint.
        with pytest.raises(ValueError):
            dataclasses.replace(value, manifest=None)
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                spawn_attempts=(value.spawn_attempts[0],) * 2,
            )
        with pytest.raises(ValueError):
            dataclasses.replace(value, occurrence_id="")
        with pytest.raises(ValueError):
            dataclasses.replace(value, checkpoints=())
        with pytest.raises(ValueError):
            dataclasses.replace(value, parent_job_fingerprint="not-hex" * 8)

        # A served scene whose attribute access raises hostile text
        # never leaks it and normalizes to the corrupt observation.
        class _HostileScene:
            def __getattribute__(self, name):
                raise RuntimeError(HOSTILE_TEXT)

        observation = _audit(_ServingPort(_HostileScene()))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def _genuine_attempt_record(tmp_path):
    """One genuine recorded spawn-attempt record from a prefix-3 scene."""

    with c4b1._attempt_scene(tmp_path, "attempt-record.db", chain=3) as source:
        request = c4b1._request(source.spawn_result, unit_ordinal=1)
        c4b1.SidecarSpawnAttemptRequestService(
            source.repository
        ).request_spawn_attempt(request)
        value = _reader(source.store).read_durable_prepare_spawn_audit_scene(
            "occ-dr-1"
        )
        return value.spawn_attempts[0]


def test_the_empty_prefix_scene_shape_is_fenced_to_its_consistent_company(
    tmp_path,
):
    with _IntentOnlyScene(tmp_path, "empty-fence.db") as scene:
        value = _reader(scene.store).read_durable_prepare_spawn_audit_scene(
            "occ-dr-1"
        )
        assert len(value.checkpoints) == 1
        assert value.manifest is None
        # The valid empty-prefix shape constructs — the Codex scope
        # correction's one head-0 scene.
        empty = dataclasses.replace(value, checkpoints=())
        assert empty.checkpoints == ()
        # A spawn-attempt batch over the empty prefix fails the frozen
        # scene contract: the c4b1 write contract binds every request
        # to the chain-ending sequence-3 SPAWN INTENT.
        attempt = _genuine_attempt_record(tmp_path)
        with pytest.raises(ValueError):
            dataclasses.replace(empty, spawn_attempts=(attempt,))
        # A manifest row over the empty prefix fails it too: the c2b
        # acceptance presupposes the sequence-1 intent it binds.
        with _IntentOnlyScene(
            tmp_path, "empty-fence-manifest.db", manifest=True
        ) as manifest_scene:
            manifest_record = _reader(
                manifest_scene.store
            ).read_durable_prepare_spawn_audit_scene("occ-dr-1").manifest
            assert manifest_record is not None
            with pytest.raises(ValueError):
                dataclasses.replace(empty, manifest=manifest_record)


def test_observation_shape_fences_reject_hostile_values():
    with pytest.raises(ValueError):
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="",
            classification=MISSING_PLAN,
            checkpoint_head_sequence=1,
            expected_task_count=None,
            expected_task_ids=None,
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        # A fail-visible classification may carry no observation field.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=CORRUPT,
            checkpoint_head_sequence=1,
            expected_task_count=None,
            expected_task_ids=None,
            observed_spawn_unit_count=None,
            parent_status=None,
            parent_attempt_count=None,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        # A content classification requires the manifest-derived fields.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=2,
            expected_task_count=None,
            expected_task_ids=None,
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=9,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    with pytest.raises(ValueError):
        # Checkpoint head 0 is the one valid empty-prefix shape and is
        # permitted only for MISSING_PLAN, never a derived
        # classification.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=0,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.SCHEDULED,
            parent_attempt_count=0,
            parent_lease_owner=None,
            parent_lease_until=None,
        )
    # The head-0 MISSING_PLAN shape itself constructs: the Codex scope
    # correction's empty-prefix observation with unknown tasks.
    SidecarPrepareSpawnAuditObservation(
        occurrence_id="occ-fx",
        classification=MISSING_PLAN,
        checkpoint_head_sequence=0,
        expected_task_count=None,
        expected_task_ids=None,
        observed_spawn_unit_count=0,
        parent_status=c4b1.JobStatus.SCHEDULED,
        parent_attempt_count=0,
        parent_lease_owner=None,
        parent_lease_until=None,
    )
    # The e1d shape fences: only the child current-chain classification
    # carries child observations — one plain d3c3 observation value per
    # verified binding ordinal in canonical order — and every other
    # classification must carry none.
    _zero_child = SidecarChildChainObservation(
        unit_ordinal=1,
        current_status=JobStatus.SCHEDULED,
        attempt_count=0,
        lease_owner=None,
        lease_until=None,
        transition_event_count=0,
        event_head_fingerprint="a" * 64,
    )
    with pytest.raises(ValueError):
        # The e1d classification requires its child observations.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=CHILD_CHAINS,
            checkpoint_head_sequence=4,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=1,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            child_chains=None,
        )
    with pytest.raises(ValueError):
        # One observation per expected task, in canonical ordinal
        # order — never a mismatched count or a gapped ordinal.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=CHILD_CHAINS,
            checkpoint_head_sequence=4,
            expected_task_count=2,
            expected_task_ids=("task-1", "task-2"),
            observed_spawn_unit_count=2,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            child_chains=(_zero_child,),
        )
    with pytest.raises(ValueError):
        # Every member is exactly the plain d3c3 observation value.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=CHILD_CHAINS,
            checkpoint_head_sequence=4,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=1,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            child_chains=("not-an-observation",),
        )
    with pytest.raises(ValueError):
        # No other classification may carry child observations.
        SidecarPrepareSpawnAuditObservation(
            occurrence_id="occ-fx",
            classification=SPAWN_MISSING,
            checkpoint_head_sequence=2,
            expected_task_count=1,
            expected_task_ids=("task-1",),
            observed_spawn_unit_count=0,
            parent_status=c4b1.JobStatus.RUNNING,
            parent_attempt_count=1,
            parent_lease_owner=None,
            parent_lease_until=None,
            child_chains=(_zero_child,),
        )
    # The well-formed e1d observation itself constructs.
    SidecarPrepareSpawnAuditObservation(
        occurrence_id="occ-fx",
        classification=CHILD_CHAINS,
        checkpoint_head_sequence=4,
        expected_task_count=1,
        expected_task_ids=("task-1",),
        observed_spawn_unit_count=1,
        parent_status=c4b1.JobStatus.RUNNING,
        parent_attempt_count=1,
        parent_lease_owner=None,
        parent_lease_until=None,
        child_chains=(_zero_child,),
    )


# -- matrix 7.5: the e1b independent terminal-inventory rebuild ---------------


def _scene_value(store):
    """One strictly decoded audit scene over a store."""

    return _reader(store).read_durable_prepare_spawn_audit_scene("occ-dr-1")


def _rebuild(value):
    """The e1b rebuild over one decoded scene, descriptor included.

    Reuses the composition's own module-private derivation over the
    scene's own values only — the descriptor re-derived from the
    scene's manifest, sequence-2 record, and carried c3b proof pair,
    then the complete inventory rebuild over the scene's provider
    batches. No genuine c4a/c4b3b/c4c1 object and no carried pair ever
    participates.
    """

    completion = value.checkpoints[1]
    descriptor = composition_module._rederived_descriptor(
        value,
        value.manifest.manifest,
        completion,
        (completion.evidence[0].ref, completion.evidence[0].sha256),
    )
    classification, inventory_id, fingerprint, payload_bytes, proofs = (
        composition_module._rebuild_terminal_inventory(
            value, completion, value.checkpoints[2], descriptor
        )
    )
    return classification, inventory_id, fingerprint, payload_bytes, proofs


def test_independent_rebuild_matches_the_genuine_original_truth_pair(tmp_path):
    # The feasibility characterization over the real genuine chain: the
    # persisted columns read are the occurrence-scoped
    # daily_review_sidecar_spawn_provider_attempts/outcomes rows decoded
    # through the unchanged c4b2 codecs (decode_sidecar_spawn_provider_
    # attempt_row / decode_sidecar_spawn_provider_outcome_row via the
    # seam, with every redundant column recomputed and compared), and
    # the rebuild maps all four descriptor units to their c4b1 request,
    # c4b2 authorization/outcome pair, and terminal-original accepted
    # truth, then recomputes classification, canonical fingerprint
    # bytes, fingerprint, and id through the unchanged c4b3b/c4c1
    # builders. The expected value is the genuine c4c1 inventory minted
    # by the real verifier — never a copied pair the implementation
    # could have echoed.
    with c4b1._attempt_scene(tmp_path, "feasible.db", chain=3) as scene:
        inventory = c4c2._accepted_inventory(scene)
        result = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert result.disposition is c4c2.COMMITTED
        value = _scene_value(scene.store)
        assert len(value.provider_attempts) == 4
        assert len(value.provider_outcomes) == 4
        assert value.provider_reconciliations == ()
        classification, inventory_id, fingerprint, payload_bytes, _proofs = (
            _rebuild(value)
        )
        assert classification is (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        )
        assert (inventory_id, fingerprint) == (
            inventory.inventory_id,
            inventory.inventory_fingerprint,
        )
        assert hashlib.sha256(payload_bytes).hexdigest() == fingerprint
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_ABSENT
        _clean_observation(observation)


def _pin_reconciled_pair_event_times(monkeypatch) -> None:
    """Freeze this pair's provider event times around one fixed base.

    The shared c4b1/c4c2/c4b3b harness mints the original UNKNOWN
    outcome's ``observed_at`` and the closing reconciliation's
    ``provider_observed_at`` at the real wall clock, and the c4b3b
    monotonic helper nudges its sample one microsecond past a
    non-advancing tick — so a coarse or backward-stepping CI clock can
    put an event time after the guarded CandidateStore commit sample
    inside the unchanged repository append, whose frozen future-time
    fence then rejects the genuine row. The original outcomes stay at
    the pinned base after the frozen dispatch time (the constructor
    floor), while the patched c4b3b sample is a closure counter
    returning that base plus one, two, three, then four microseconds
    across its four reconciliation observations — so every provider
    event time is strictly increasing, each reconciliation strictly
    after the original outcome it closes, and all of them long before
    every real store commit sample (the fence ceiling), so the genuine
    builders, appends, and verifications all run unchanged while the
    event-vs-commit ordering can no longer depend on clock luck.
    """

    pinned = c4b2.DISPATCH_AT + timedelta(hours=1)
    genuine_unknown = c4b2._provider_unknown

    def pinned_unknown(request):
        return dataclasses.replace(
            genuine_unknown(request), observed_at=pinned
        )

    observation_count = 0

    def counted_observed_at():
        nonlocal observation_count
        observation_count += 1
        return pinned + timedelta(microseconds=observation_count)

    monkeypatch.setattr(c4b2, "_provider_unknown", pinned_unknown)
    monkeypatch.setattr(c4c2.c4b3b, "_fresh_observed_at", counted_observed_at)


def test_independent_rebuild_matches_the_genuine_reconciled_pair(
    tmp_path, monkeypatch
):
    # The same characterization over terminal-reconciled truth: every
    # unit's original UNKNOWN outcome is closed by one accepted c4b3a
    # observation, so the rebuild exercises the observation rows
    # (decoded through decode_sidecar_spawn_provider_reconciliation_row
    # with the public pair-binding predicates), the c4b3b canonical
    # history validation, and the terminal-reconciled proof identity —
    # and still equals the genuine verifier-minted pair. The original
    # outcome times are pinned to the fixed base while the
    # reconciliation observations follow the strictly increasing
    # base-plus-microsecond sequence (see
    # _pin_reconciled_pair_event_times); every other time in the chain
    # is already frozen scene truth or the store's own commit clock.
    _pin_reconciled_pair_event_times(monkeypatch)
    with c4b1._attempt_scene(tmp_path, "feasible-rec.db", chain=3) as scene:
        inventory = c4c2._reconciled_accepted_inventory(scene)
        result = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert result.disposition is c4c2.COMMITTED
        value = _scene_value(scene.store)
        assert len(value.provider_attempts) == 4
        assert len(value.provider_outcomes) == 4
        assert len(value.provider_reconciliations) == 4
        classification, inventory_id, fingerprint, payload_bytes, _proofs = (
            _rebuild(value)
        )
        assert classification is (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        )
        assert (inventory_id, fingerprint) == (
            inventory.inventory_id,
            inventory.inventory_fingerprint,
        )
        assert hashlib.sha256(payload_bytes).hexdigest() == fingerprint
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_ABSENT
        _clean_observation(observation)


def _rewrite_outcome(store, outcome) -> None:
    """Replace one unit's durable outcome row over a fresh value.

    The replacement is built through the unchanged c4b2 builder over
    the strictly decoded authorization, so the new row is a plausible
    re-fingerprinted fact that decodes and binds exactly like a genuine
    one — only the rebuild's independent derivation distinguishes it.
    """

    row = sidecar_spawn_provider_outcome_row(
        outcome, recorded_at=outcome.observed_at + timedelta(minutes=1)
    )
    store.conn.execute(
        f"DELETE FROM {PROVIDER_OUTCOME_TABLE} "
        "WHERE authorization_id = ?",
        (outcome.authorization_id,),
    )
    _insert_row(store, PROVIDER_OUTCOME_TABLE, row)


def _insert_row(store, table: str, row: dict) -> None:
    columns = ",".join(row)
    placeholders = ",".join("?" for _ in row)
    store.conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
        tuple(row.values()),
    )


def test_an_unresolved_unknown_outcome_never_upgrades_to_a_pair(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unknown.db", chain=3) as scene:
        _committed(scene)
        value = _scene_value(scene.store)
        attempt = value.provider_attempts[0]
        unresolved = build_sidecar_spawn_provider_outcome(
            authorization=attempt.authorization,
            state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
            observed_at=(
                attempt.authorization.provider_request.dispatch_at
                + timedelta(minutes=5)
            ),
            unknown_reason=SidecarSpawnUnknownReason.PROVIDER_UNKNOWN,
        )
        _rewrite_outcome(scene.store, unresolved)
        # The re-fingerprinted plausible row still decodes and binds;
        # the c4b3b terminal derivation refuses the unresolved UNKNOWN
        # and the audit never returns the positive classification.
        value = _scene_value(scene.store)
        with pytest.raises(ValueError):
            _rebuild(value)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_rejected_unit_rebuild_is_never_a_positive_classification(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rejected.db", chain=3) as scene:
        _committed(scene)
        value = _scene_value(scene.store)
        attempt = value.provider_attempts[1]
        rejected = build_sidecar_spawn_provider_outcome(
            authorization=attempt.authorization,
            state=SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
            observed_at=(
                attempt.authorization.provider_request.dispatch_at
                + timedelta(minutes=5)
            ),
        )
        _rewrite_outcome(scene.store, rejected)
        value = _scene_value(scene.store)
        classification, _id, _fingerprint, _bytes, _proofs = _rebuild(value)
        # The rebuild still succeeds — terminal rejected truth is
        # derivable — but a committed sequence-4 boundary can carry
        # only a nonempty all-accepted inventory (the frozen c4c2
        # policy), so the weaker rebuilt classification is corruption.
        assert classification is (
            SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_repeated_accepted_handles_reject_the_rebuilt_inventory(tmp_path):
    with c4b1._attempt_scene(tmp_path, "alias.db", chain=3) as scene:
        _committed(scene)
        value = _scene_value(scene.store)
        first_handle = value.provider_outcomes[0].outcome.external_handle
        attempt = value.provider_attempts[1]
        aliased = build_sidecar_spawn_provider_outcome(
            authorization=attempt.authorization,
            state="accepted",
            observed_at=(
                attempt.authorization.provider_request.dispatch_at
                + timedelta(minutes=5)
            ),
            external_handle=first_handle,
        )
        # The genuine cross-table unique handle index is dropped so the
        # aliased row can exist durably; the c4c1 aliasing fence inside
        # the rebuild is the remaining witness.
        scene.store.conn.execute(
            "DROP INDEX idx_spawn_provider_outcomes_external_handle"
        )
        _rewrite_outcome(scene.store, aliased)
        with pytest.raises(ValueError):
            _rebuild(_scene_value(scene.store))
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_second_terminal_observation_is_present_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "repeat-terminal.db", chain=3) as scene:
        inventory = c4c2._reconciled_accepted_inventory(scene)
        result = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert result.disposition is c4c2.COMMITTED
        value = _scene_value(scene.store)
        existing = value.provider_reconciliations[0].observation
        second = build_sidecar_spawn_provider_reconciliation_observation(
            request=existing.request,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
            provider_observed_at=(
                existing.provider_observed_at + timedelta(minutes=1)
            ),
        )
        _insert_row(
            scene.store,
            PROVIDER_RECONCILIATION_TABLE,
            sidecar_spawn_provider_reconciliation_row(
                second,
                recorded_at=second.provider_observed_at + timedelta(
                    minutes=1
                ),
            ),
        )
        # Both observation rows decode and bind their exact pair; the
        # repeated terminal decision violates the c4b3a one-terminal
        # contract and the c4b3b derivation inside the rebuild rejects.
        with pytest.raises(ValueError):
            _rebuild(_scene_value(scene.store))
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_missing_provider_batch_at_head_four_is_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-provider.db", chain=3) as scene:
        _committed(scene)
        scene.store.conn.execute(f"DELETE FROM {PROVIDER_OUTCOME_TABLE}")
        scene.store.conn.execute(f"DELETE FROM {PROVIDER_ATTEMPT_TABLE}")
        value = _scene_value(scene.store)
        assert value.provider_attempts == ()
        assert value.provider_outcomes == ()
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


#: Relaxed rebuilds of the three audited provider relations for
#: out-of-contract row shapes: identical columns, but none of the
#: CHECK/unique/foreign-key fences the genuine generation enforces.
_RELAXED_PROVIDER_ATTEMPT_DDL = f"""
CREATE TABLE {PROVIDER_ATTEMPT_TABLE} (
  authorization_id TEXT NOT NULL,
  provider_idempotency_key TEXT NOT NULL,
  spawn_attempt_id TEXT NOT NULL,
  attempt_schema_version INTEGER NOT NULL,
  provider_binding_fingerprint TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  adapter_id TEXT NOT NULL,
  occurrence_id TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  unit_id TEXT NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  unit_ordinal INTEGER NOT NULL,
  work_item_ordinal INTEGER NOT NULL,
  task_ordinal INTEGER NOT NULL,
  work_item_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  route_id TEXT NOT NULL,
  blind_packet_id TEXT NOT NULL,
  provider_request_id TEXT NOT NULL,
  dispatch_at TEXT NOT NULL,
  requested_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""

_RELAXED_PROVIDER_OUTCOME_DDL = f"""
CREATE TABLE {PROVIDER_OUTCOME_TABLE} (
  outcome_id TEXT NOT NULL,
  authorization_id TEXT NOT NULL,
  outcome_schema_version INTEGER NOT NULL,
  state TEXT NOT NULL,
  unknown_reason TEXT,
  external_handle TEXT,
  spawn_attempt_id TEXT NOT NULL,
  spawn_attempt_fingerprint TEXT NOT NULL,
  spawn_attempt_idempotency_key TEXT NOT NULL,
  provider_idempotency_key TEXT NOT NULL,
  provider_binding_fingerprint TEXT NOT NULL,
  occurrence_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  unit_id TEXT NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  provider_request_id TEXT NOT NULL,
  provider_request_fingerprint TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""

_RELAXED_PROVIDER_RECONCILIATION_DDL = f"""
CREATE TABLE {PROVIDER_RECONCILIATION_TABLE} (
  observation_id TEXT NOT NULL,
  authorization_id TEXT NOT NULL,
  original_outcome_id TEXT NOT NULL,
  observation_schema_version INTEGER NOT NULL,
  state TEXT NOT NULL,
  unknown_reason TEXT,
  external_handle TEXT,
  provider_idempotency_key TEXT NOT NULL,
  spawn_attempt_id TEXT NOT NULL,
  reconciliation_binding_fingerprint TEXT NOT NULL,
  lookup_contract TEXT NOT NULL,
  occurrence_id TEXT NOT NULL,
  intent_checkpoint_id TEXT NOT NULL,
  parent_job_id TEXT NOT NULL,
  parent_job_fingerprint TEXT NOT NULL,
  intent_fingerprint TEXT NOT NULL,
  descriptor_id TEXT NOT NULL,
  descriptor_fingerprint TEXT NOT NULL,
  unit_id TEXT NOT NULL,
  unit_fingerprint TEXT NOT NULL,
  provider_request_id TEXT NOT NULL,
  provider_observed_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
)
"""


@pytest.mark.parametrize("table", ["attempt", "outcome"])
def test_duplicate_provider_rows_are_typed_corruption(tmp_path, table):
    with c4b1._attempt_scene(tmp_path, f"dup-{table}.db", chain=3) as scene:
        _committed(scene)
        ddl = {
            "attempt": _RELAXED_PROVIDER_ATTEMPT_DDL,
            "outcome": _RELAXED_PROVIDER_OUTCOME_DDL,
        }[table]
        name = {
            "attempt": PROVIDER_ATTEMPT_TABLE,
            "outcome": PROVIDER_OUTCOME_TABLE,
        }[table]
        _relax_table(scene.store, name, ddl)
        row = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {name} WHERE occurrence_id = ?",
                ("occ-dr-1",),
            ).fetchone()
        )
        _insert_row(scene.store, name, row)
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_a_duplicate_observation_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "dup-obs.db", chain=3) as scene:
        inventory = c4c2._reconciled_accepted_inventory(scene)
        result = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert result.disposition is c4c2.COMMITTED
        _relax_table(
            scene.store,
            PROVIDER_RECONCILIATION_TABLE,
            _RELAXED_PROVIDER_RECONCILIATION_DDL,
        )
        row = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {PROVIDER_RECONCILIATION_TABLE} "
                "WHERE occurrence_id = ?",
                ("occ-dr-1",),
            ).fetchone()
        )
        _insert_row(scene.store, PROVIDER_RECONCILIATION_TABLE, row)
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_an_orphan_provider_row_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "orphan.db", chain=3) as scene:
        _committed(scene)
        # Drop one c4b1 request row under the relaxed rebuild so the
        # provider authorization that consumes it is an orphan; the
        # outcome referencing that authorization stays present, so the
        # outcome orphan follows.
        _relax_table(
            scene.store, SPAWN_ATTEMPT_TABLE, _RELAXED_SPAWN_ATTEMPT_DDL
        )
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(
            f"DELETE FROM {SPAWN_ATTEMPT_TABLE} WHERE unit_ordinal = 1"
        )
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_an_over_limit_provider_batch_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "over-limit.db", chain=3) as scene:
        _committed(scene)
        _relax_table(
            scene.store,
            PROVIDER_ATTEMPT_TABLE,
            _RELAXED_PROVIDER_ATTEMPT_DDL,
        )
        row = dict(
            scene.store.conn.execute(
                f"SELECT * FROM {PROVIDER_ATTEMPT_TABLE} "
                "WHERE occurrence_id = ?",
                ("occ-dr-1",),
            ).fetchone()
        )
        # The batch bound is 64; the 65th row is the overflow probe and
        # the scalar length preflight rejects before any payload byte
        # is materialized.
        for _ in range(
            SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS
            - 4
            + 1
        ):
            _insert_row(scene.store, PROVIDER_ATTEMPT_TABLE, row)
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_an_oversized_provider_payload_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "big-payload.db", chain=3) as scene:
        _committed(scene)
        _relax_table(
            scene.store,
            PROVIDER_OUTCOME_TABLE,
            _RELAXED_PROVIDER_OUTCOME_DDL,
        )
        scene.store.conn.execute(
            f"UPDATE {PROVIDER_OUTCOME_TABLE} SET payload_json = ? "
            "WHERE occurrence_id = ?",
            ("x" * (SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES + 1), "occ-dr-1"),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_a_tampered_provider_redundant_column_is_typed_corruption(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tampered.db", chain=3) as scene:
        _committed(scene)
        # The redundant cross-unit column of one authorization row is
        # swapped toward another unit: the payload and the redundant
        # column disagree, and the strict row decoder rejects the
        # cross-wired fact.
        scene.store.conn.execute(
            f"UPDATE {PROVIDER_ATTEMPT_TABLE} SET unit_ordinal = 2 "
            "WHERE occurrence_id = ? AND unit_ordinal = 1",
            ("occ-dr-1",),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def _commit_original_and_reconciled_inventory(scene):
    """One genuine committed sequence-4 over a mixed terminal inventory.

    Unit 1 closes as terminal-original accepted truth — the accepted
    original outcome with an empty reconciliation history — and units
    2–4 close as terminal-reconciled accepted truth — unknown originals
    each closed by one genuine c4b3a observation — so the committed
    boundary carries an all-accepted c4c1 pair the audit reaches with
    the positive classification, and the store holds all three provider
    row kinds at once. This is the closest strict-decodable substrate
    for a cross-wired reconciliation row: the unchanged c4b3a builders
    refuse to reconcile an accepted original, so a payload-intact
    observation row can only be built over a genuinely unknown original.
    """

    proofs = (
        c4c2.c4c1._terminal_original(
            scene, 1, c4c2.c4c1._accepted("cross-run-1")
        )[0],
        *(
            c4c2.c4c1._terminal_reconciled(
                scene,
                ordinal,
                state=(
                    c4c2.c4b3b
                    .SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
                ),
                handle=f"cross-reconciled-{ordinal}",
            )[0]
            for ordinal in (2, 3, 4)
        ),
    )
    inventory = c4c2.c4c1._verify(
        scene.repository, scene.spawn_result, proofs
    )
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED


def _register_second_occurrence(store) -> str:
    """Register one further strictly valid occurrence; return its id.

    A cross-wired redundant occurrence column can only name an
    occurrence the store's own foreign keys recognize, so the rival
    occurrence is registered through the unchanged genuine path —
    scheduled parent job plus sidecar registration — and nothing else
    of it exists.
    """

    other = c4b1._scheduled_job(
        job_id="job-dr-2", occurrence_id="occ-dr-2"
    )
    store.job_repository().create(other)
    store.sidecar_repository().register(other)
    return "occ-dr-2"


def test_a_cross_wired_reconciliation_row_never_hides_a_terminal_decision(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "cross-obs.db", chain=3) as scene:
        _commit_original_and_reconciled_inventory(scene)
        other = _register_second_occurrence(scene.store)
        reader = _reader(scene.store)
        # The fixture genuinely reaches the positive vocabulary before
        # any corruption: the committed all-accepted pair rebuilds
        # exactly over the persisted terminal truths.
        assert _audit(reader).classification is CHILD_ABSENT
        value = _scene_value(scene.store)
        assert len(value.provider_reconciliations) == 3
        existing = value.provider_reconciliations[0].observation
        # One plausible re-fingerprinted second terminal decision over
        # the same genuine pair — built through the unchanged builder,
        # so it decodes and binds exactly like a genuine row — inserted
        # with only its redundant occurrence column pointed at the other
        # registered occurrence while its durable authorization
        # association stays intact. An occurrence-only batch query
        # silently omits the row, the rebuild never sees the repeated
        # terminal decision, and the audit would still return the
        # positive classification over an incomplete history.
        second = build_sidecar_spawn_provider_reconciliation_observation(
            request=existing.request,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
            provider_observed_at=(
                existing.provider_observed_at + timedelta(minutes=1)
            ),
        )
        row = dict(
            sidecar_spawn_provider_reconciliation_row(
                second,
                recorded_at=(
                    second.provider_observed_at + timedelta(minutes=1)
                ),
            )
        )
        row["occurrence_id"] = other
        _insert_row(scene.store, PROVIDER_RECONCILIATION_TABLE, row)
        with pytest.raises(
            SidecarPrepareSpawnAuditReadCorruption
        ) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo, other)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


@pytest.mark.parametrize(
    "table",
    ["attempt", "outcome", "reconciliation"],
)
def test_a_cross_wired_provider_occurrence_column_is_typed_corruption(
    tmp_path, table
):
    with c4b1._attempt_scene(tmp_path, f"cross-{table}.db", chain=3) as scene:
        _commit_original_and_reconciled_inventory(scene)
        other = _register_second_occurrence(scene.store)
        value = _scene_value(scene.store)
        authorization_id = (
            value.provider_attempts[1].authorization.authorization_id
        )
        # The redundant occurrence column of one reconciled unit's
        # related rows is corrupted toward the other registered
        # occurrence while every durable association key stays intact:
        # the attempt case cross-wires the complete related group —
        # authorization, outcome, and observation rows together — and
        # the outcome case its outcome and observation rows, so the
        # remaining occurrence-scoped view stays self-consistent and
        # nothing but the association keys of the batch reads can
        # expose the hidden rows; the reconciliation case corrupts its
        # observation row alone. Each shape must reject as typed
        # corruption, never a silently partial batch.
        if table == "attempt":
            scene.store.conn.execute(
                f"UPDATE {PROVIDER_ATTEMPT_TABLE} SET occurrence_id = ? "
                "WHERE authorization_id = ?",
                (other, authorization_id),
            )
        if table in ("attempt", "outcome"):
            scene.store.conn.execute(
                f"UPDATE {PROVIDER_OUTCOME_TABLE} SET occurrence_id = ? "
                "WHERE authorization_id = ?",
                (other, authorization_id),
            )
        scene.store.conn.execute(
            f"UPDATE {PROVIDER_RECONCILIATION_TABLE} "
            "SET occurrence_id = ? WHERE authorization_id = ?",
            (other, authorization_id),
        )
        reader = _reader(scene.store)
        with pytest.raises(
            SidecarPrepareSpawnAuditReadCorruption
        ) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo, other)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


#: One two-byte UTF-8 character: a payload built only from these keeps
#: its Unicode character count far inside the frozen per-row bound
#: while its encoded byte length crosses it, so a preflight that counts
#: characters — exactly what SQLite ``length`` over TEXT returns —
#: would admit what the c4b2/c4b3a byte-budget codecs reject.
_TWO_BYTE_CHAR = "é"


def _within_chars_beyond_bytes(byte_bound: int) -> str:
    """One payload inside the per-row character count, beyond its bytes."""

    count = byte_bound // 2 + 1
    payload = _TWO_BYTE_CHAR * count
    assert len(payload) <= byte_bound
    assert len(payload.encode("utf-8")) > byte_bound
    return payload


@pytest.mark.parametrize("table", ["attempt", "outcome", "reconciliation"])
def test_a_multibyte_provider_payload_is_rejected_by_the_byte_preflight(
    tmp_path, table
):
    with c4b1._attempt_scene(tmp_path, f"byte-{table}.db", chain=3) as scene:
        if table == "reconciliation":
            # The reconciliation rows exist only over a genuinely
            # reconciled inventory, so that committed scene is the
            # closest strict substrate for the third table.
            _commit_original_and_reconciled_inventory(scene)
        else:
            _committed(scene)
        name = {
            "attempt": PROVIDER_ATTEMPT_TABLE,
            "outcome": PROVIDER_OUTCOME_TABLE,
            "reconciliation": PROVIDER_RECONCILIATION_TABLE,
        }[table]
        ddl = {
            "attempt": _RELAXED_PROVIDER_ATTEMPT_DDL,
            "outcome": _RELAXED_PROVIDER_OUTCOME_DDL,
            "reconciliation": _RELAXED_PROVIDER_RECONCILIATION_DDL,
        }[table]
        byte_bound = {
            "attempt": SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES,
            "outcome": SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES,
            "reconciliation": (
                SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
            ),
        }[table]
        _relax_table(scene.store, name, ddl)
        # Every row of the multi-row batch carries the same payload, so
        # a character-counting preflight would admit the complete batch
        # and materialize every payload before the first strict decoder
        # rejected any of it. A per-collection aggregate-byte overflow
        # is not constructible alongside this shape: each frozen
        # aggregate bound is exactly the batch bound times the per-row
        # byte bound, so any batch whose rows all pass the per-row byte
        # fence and whose cardinality passes the batch fence already
        # sums to at most the aggregate ceiling — the aggregate Python
        # fence stays the frozen structural backstop it was frozen as.
        payload = _within_chars_beyond_bytes(byte_bound)
        updated = scene.store.conn.execute(
            f"UPDATE {name} SET payload_json = ? WHERE occurrence_id = ?",
            (payload, "occ-dr-1"),
        ).rowcount
        assert updated > 1
        reader = _reader(scene.store)
        real = reader._conn
        recording = _RecordingConn(real)
        reader._conn = recording
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real
        # The typed rejection happened inside the bounded scalar
        # preflight: the only statements that touched the table are its
        # byte-measuring length reads, and the batch's full-row payload
        # SELECT was never issued.
        touched = [
            sql for sql in recording.statements if f"FROM {name}" in sql
        ]
        assert touched
        assert all(
            "length(CAST(payload_json AS BLOB))" in sql for sql in touched
        )
        assert _audit(reader).classification is CORRUPT


def test_provider_batch_reads_iterate_the_cursor_bounded(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cursor.db", chain=3) as scene:
        _committed(scene)
        reader = _reader(scene.store)
        real = reader._conn
        hostile = _HostileCursorConn(
            real,
            "FROM daily_review_sidecar_spawn_provider_attempts",
            10_000,
        )
        reader._conn = hostile
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
            # The lazy hostile cursor ignored the SQL LIMIT, but the
            # bounded manual iteration pulled at most the 65-row budget
            # — whose final row is the overflow probe — and never
            # called fetchall.
            assert hostile.state["pulls"] <= (
                SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS + 1
            )
            assert hostile.state["fetchall"] == 0
        finally:
            reader._conn = real


def test_the_provider_batches_share_the_one_read_view_snapshot(tmp_path):
    path = tmp_path / "rival-provider.db"
    with c4b1._attempt_scene(tmp_path, "rival-provider.db", chain=3) as scene:
        # Two units genuinely dispatched and terminal before the read.
        from types import SimpleNamespace

        for ordinal in (1, 2):
            record = c4b2._record_attempt(scene, unit_ordinal=ordinal)
            c4b2._execute(
                scene.repository, c4b2._FakeProvider(c4c2.c4c1._accepted(
                    f"pre-run-{ordinal}"
                )), record
            )
        reader = _reader(scene.store)
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            == "wal"
        )
        fired: list[bool] = []

        def rival_dispatch() -> None:
            rival = CandidateStore.open(path)
            try:
                repository = rival.sidecar_repository()
                rival_scene = SimpleNamespace(
                    repository=repository, spawn_result=scene.spawn_result
                )
                record = c4b2._record_attempt(rival_scene, unit_ordinal=3)
                c4b2._execute(
                    repository,
                    c4b2._FakeProvider(c4c2.c4c1._accepted("rival-run-3")),
                    record,
                )
            finally:
                rival.close()
            fired.append(True)

        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(
            real_conn,
            rival_dispatch,
            "FROM daily_review_sidecar_spawn_provider_attempts",
        )
        try:
            value = _scene_value(scene.store)
        finally:
            reader._conn = real_conn
        # The rival really committed a third unit's c4b1 request and
        # c4b2 authorization/outcome pair between this reader's earlier
        # scoped reads and its provider batch reads, and the reader's
        # one deferred-transaction snapshot still observed the earlier
        # coherent two-unit view — checkpoints, c4b1 batch, and every
        # provider batch together.
        assert fired == [True]
        assert len(value.spawn_attempts) == 2
        assert len(value.provider_attempts) == 2
        assert len(value.provider_outcomes) == 2
        assert value.provider_reconciliations == ()
        assert _audit(_reader(scene.store)).classification is SPAWN_MISSING
        # The next read — a new transaction and snapshot — sees the
        # rival's committed third unit.
        after = _scene_value(scene.store)
        assert len(after.provider_attempts) == 3
        assert len(after.provider_outcomes) == 3


def test_scene_provider_fences_reject_hostile_values(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fences.db", chain=3) as scene:
        _committed(scene)
        value = _scene_value(scene.store)
        # The frozen scene fence rejects hostile provider shapes at
        # construction — a duplicated authorization, a repeated
        # authorization over one outcome, and a provider batch over the
        # empty checkpoint prefix.
        with pytest.raises(ValueError):
            dataclasses.replace(
                value, provider_attempts=(value.provider_attempts[0],) * 2
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value, provider_outcomes=(value.provider_outcomes[0],) * 2
            )
        with pytest.raises(ValueError):
            dataclasses.replace(value, checkpoints=())
        with pytest.raises(ValueError):
            dataclasses.replace(value, occurrence_id="occ-other")


# -- matrix 8: the e1c child registration and binding batch audit ------------


#: One frozen in-lifetime registration scene: the store clock freezes
#: at the recorded instant, the parent deadline extends far enough that
#: the d4c1 policy's lifetime and cap checks hold, and the registration
#: timestamp is one arbitrary canonical writer spelling.
_E1C_RECORDED_AT = datetime(2026, 10, 21, 3, 0, tzinfo=UTC)
_E1C_PARENT_DEADLINE = datetime(2027, 1, 5, 0, 0, tzinfo=UTC)
_E1C_REGISTERED_AT = format_utc(datetime(2026, 10, 21, 3, 5, tzinfo=UTC))
_E1C_ALT_REGISTERED_AT = format_utc(
    datetime(2026, 11, 2, 7, 9, 8, 123456, tzinfo=UTC)
)


def _derived_batch(
    completion,
    parent,
    *,
    registered_at: str = _E1C_REGISTERED_AT,
) -> list[tuple[DomainJob, dict]]:
    """Derive the complete expected batch through the public chain only.

    The genuine completion and durable parent are reprojected through
    the unchanged public c4d1 projector, d4c1 policy, and d3b encoders —
    never through the audit composition under test — so every derived
    row is exactly the evidence the genuine writer would have
    persisted, down to the deterministic binding id.
    """

    policy = derive_sidecar_child_envelope_policy(completion, parent)
    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    checkpoint = completion.checkpoint
    pairs: list[tuple[DomainJob, dict]] = []
    for spec, candidate in zip(specs, policy.candidates):
        child = DomainJob(
            identity=spec.job_identity,
            status=JobStatus.SCHEDULED,
            scheduled_at=candidate.scheduled_at,
            deadline_at=candidate.deadline_at,
            attempt_count=candidate.attempt_count,
            max_attempts=candidate.max_attempts,
            input_ref=candidate.input_ref,
            input_hash=candidate.input_hash,
            created_at=candidate.created_at,
        )
        snapshot = encode_sidecar_child_job_snapshot(child)
        input_payload = encode_sidecar_child_input_payload(spec)
        envelope = encode_sidecar_child_binding_envelope(
            spec,
            child,
            policy.policy_key,
            policy.policy_version,
            input_payload.sha256,
        )
        # The public derivation is internally consistent: the freshly
        # encoded bytes equal the policy result's carried payloads.
        assert snapshot.payload == candidate.snapshot_payload.payload
        assert envelope.payload == candidate.envelope_payload.payload
        assert input_payload.payload == candidate.input_payload.payload
        row = {
            "binding_id": _derive_binding_id(
                "occ-dr-1",
                checkpoint.checkpoint_id,
                spec.unit.ordinal,
                spec.job_identity.job_id,
            ),
            "binding_schema_version": SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
            "occurrence_id": "occ-dr-1",
            "source_checkpoint_id": checkpoint.checkpoint_id,
            "source_checkpoint_sequence": checkpoint.sequence,
            "source_checkpoint_phase": checkpoint.phase.value,
            "source_checkpoint_kind": checkpoint.kind.value,
            "source_checkpoint_fingerprint": checkpoint.semantic_fingerprint,
            "child_job_id": spec.job_identity.job_id,
            "parent_job_id": spec.parent_job_identity.job_id,
            "parent_job_fingerprint": spec.parent_job_fingerprint,
            "descriptor_contract_version": spec.descriptor_contract_version,
            "descriptor_id": spec.descriptor_id,
            "descriptor_fingerprint": spec.descriptor_fingerprint,
            "inventory_contract_version": spec.inventory_contract_version,
            "inventory_id": spec.inventory_id,
            "inventory_fingerprint": spec.inventory_fingerprint,
            "spec_contract_version": spec.spec_contract_version,
            "spec_id": spec.spec_id,
            "spec_fingerprint": spec.spec_fingerprint,
            "unit_id": spec.unit.unit_id,
            "unit_ordinal": spec.unit.ordinal,
            "unit_fingerprint": spec.unit.unit_fingerprint,
            "proof_id": spec.proof_id,
            "proof_fingerprint": spec.proof_fingerprint,
            "accepted_external_handle": spec.accepted_external_handle,
            "batch_unit_count": len(specs),
            "source_payload": source.payload,
            "source_payload_sha256": source.sha256,
            "envelope_payload": envelope.payload,
            "envelope_fingerprint": envelope.sha256,
            "child_job_snapshot": snapshot.payload,
            "child_job_fingerprint": snapshot.sha256,
            "child_created_at": child.created_at.isoformat(),
            "child_scheduled_at": child.scheduled_at.isoformat(),
            "child_deadline_at": child.deadline_at.isoformat(),
            "child_max_attempts": child.max_attempts,
            "child_input_ref": candidate.input_ref,
            "child_input_hash": candidate.input_hash,
            "child_input_payload": input_payload.payload,
            "child_input_payload_sha256": input_payload.sha256,
            "registered_at": registered_at,
        }
        pairs.append((child, row))
    return pairs


def _insert_binding_row(store: CandidateStore, row: dict) -> None:
    columns = tuple(row)
    store.conn.execute(
        f"INSERT INTO {CHILD_BINDING_TABLE} ({','.join(columns)}) "
        f"VALUES ({','.join('?' for _ in columns)})",
        tuple(row[column] for column in columns),
    )


def _persist_batch(scene, pairs) -> None:
    """Persist one complete derived batch through the genuine surfaces."""

    job_repository = scene.store.job_repository()
    for child, row in pairs:
        job_repository.create(child)
        _insert_binding_row(scene.store, row)


@contextlib.contextmanager
def _registered_scene(
    tmp_path,
    name: str,
    *,
    registered_at: str = _E1C_REGISTERED_AT,
):
    """One genuine completion plus its complete derived binding batch."""

    with registration._genuine(
        tmp_path,
        name,
        recorded_at=_E1C_RECORDED_AT,
        parent_deadline=_E1C_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        _persist_batch(
            scene, _derived_batch(completion, parent, registered_at=registered_at)
        )
        yield completion, parent, scene


def _stored_binding_rows(store: CandidateStore) -> list[dict]:
    return [
        dict(row)
        for row in store.conn.execute(
            f"SELECT * FROM {CHILD_BINDING_TABLE} ORDER BY unit_ordinal"
        )
    ]


def test_a_complete_publicly_derived_batch_is_verified(tmp_path):
    with _registered_scene(tmp_path, "e1c-verified.db") as (
        completion,
        parent,
        scene,
    ):
        reader = _reader(scene.store)
        value = _scene_value(scene.store)
        assert len(value.child_bindings) == 4
        assert len(value.child_scenes) == 4
        observation = _audit(reader)
        # The e1d refinement: the verified complete batch whose every
        # child carries the structurally valid zero-event initial
        # state is emitted through the child current-chain member only
        # — never the bare e1c verified-batch member, never GREEN.
        assert observation.classification is CHILD_CHAINS
        assert observation.checkpoint_head_sequence == 4
        assert observation.expected_task_count == 4
        assert observation.observed_spawn_unit_count == 4
        assert observation.parent_status is JobStatus.RUNNING
        _clean_observation(observation)
        # The verified observation proves registration/binding
        # structure and one-snapshot child-chain structure only: it
        # names no child current, started, claimed,
        # executed, or successful state, and the observation object
        # exposes no registration timestamp or child identity.
        assert not hasattr(observation, "registered_at")
        assert observation.expected_task_ids == tuple(
            task.task_id
            for item in value.manifest.manifest.work_items
            for task in item.tasks
        )
        assert observation.child_chains is not None
        assert [
            item.unit_ordinal for item in observation.child_chains
        ] == [1, 2, 3, 4]
        for row, child, observed in zip(
            value.child_bindings, value.child_scenes, observation.child_chains
        ):
            assert type(observed) is SidecarChildChainObservation
            assert child.child_job_id == row["child_job_id"]
            assert observed.current_status is JobStatus.SCHEDULED
            assert observed.attempt_count == 0
            assert observed.lease_owner is None
            assert observed.lease_until is None
            assert observed.transition_event_count == 0


def test_the_registration_timestamp_is_metadata_not_a_trust_anchor(
    tmp_path,
):
    # Any canonical actual-UTC spelling verifies identically: the one
    # writer-time field with no deterministic source is validated only
    # as one identical canonical batch metadata spelling and never
    # compared against any derived instant.
    with _registered_scene(
        tmp_path, "e1c-stamp.db", registered_at=_E1C_ALT_REGISTERED_AT
    ) as (completion, parent, scene):
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_CHAINS
        _clean_observation(observation)


def test_a_verified_pair_with_no_binding_rows_reports_missing_evidence(
    tmp_path,
):
    with registration._genuine(
        tmp_path,
        "e1c-absent.db",
        recorded_at=_E1C_RECORDED_AT,
        parent_deadline=_E1C_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        value = _scene_value(scene.store)
        assert value.child_bindings == ()
        observation = _audit(_reader(scene.store))
        # The precise missing-registration-evidence observation: it
        # states only that no binding rows exist in this read view —
        # never that the provider call or the registration did not
        # occur — and no expected task count was taken as trust.
        assert observation.classification is CHILD_ABSENT
        assert observation.expected_task_count == 4
        _clean_observation(observation)


def test_binding_rows_over_an_expired_policy_source_are_corruption(tmp_path):
    # The one genuine shape whose d4c1 derivation rejects while every
    # durable chain stays valid: the fixture command times sit inside
    # the parent lifetime so the completion append passes its fence,
    # while the store's real clock records the boundary after the
    # parent deadline. No genuine batch could ever have been derived
    # from this source, so present binding rows are corruption — and
    # genuine absence over the same source stays the absent
    # observation (pinned by the e1b matrix above, whose unfrozen
    # scenes share exactly this shape).
    with c4b1._attempt_scene(tmp_path, "expired.db", chain=3) as scene:
        _committed(scene)
        value = _scene_value(scene.store)
        record = value.checkpoints[3]
        assert record.recorded_at > value.parent_job.deadline_at
        assert _audit(_reader(scene.store)).classification is CHILD_ABSENT
        # Fabricated fence-passing rows re-pointed at this scene's own
        # sequence-4 record, from a derivable policy scene.
        with registration._genuine(
            tmp_path,
            "expired-source.db",
            recorded_at=_E1C_RECORDED_AT,
            parent_deadline=_E1C_PARENT_DEADLINE,
        ) as (other_completion, other_parent, other_scene):
            pairs = _derived_batch(other_completion, other_parent)
        job_repository = scene.store.job_repository()
        for child, row in pairs:
            job_repository.create(child)
            row = dict(row)
            row["source_checkpoint_id"] = record.checkpoint_id
            row["source_checkpoint_sequence"] = record.sequence
            row["source_checkpoint_phase"] = record.phase.value
            row["source_checkpoint_kind"] = record.kind.value
            row["source_checkpoint_fingerprint"] = (
                record.semantic_fingerprint
            )
            _insert_binding_row(scene.store, row)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_partial_batch_is_corruption_never_absence(tmp_path):
    with _registered_scene(tmp_path, "e1c-partial.db") as (_c, _p, scene):
        scene.store.conn.execute(
            f"DELETE FROM {CHILD_BINDING_TABLE} WHERE unit_ordinal = 4"
        )
        assert len(_stored_binding_rows(scene.store)) == 3
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_extra_unit_row_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-extra.db") as (_c, _p, scene):
        _relax_table(
            scene.store, CHILD_BINDING_TABLE, _RELAXED_CHILD_BINDING_DDL
        )
        rows = _stored_binding_rows(scene.store)
        extra = dict(rows[0])
        extra["unit_ordinal"] = len(rows) + 1
        extra["binding_id"] = _derive_binding_id(
            "occ-dr-1",
            extra["source_checkpoint_id"],
            extra["unit_ordinal"],
            extra["child_job_id"],
        )
        _insert_binding_row(scene.store, extra)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_repeated_unit_ordinal_is_typed_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-dup.db") as (_c, _p, scene):
        _relax_table(
            scene.store, CHILD_BINDING_TABLE, _RELAXED_CHILD_BINDING_DDL
        )
        rows = _stored_binding_rows(scene.store)
        duplicate = dict(rows[0])
        duplicate["binding_id"] = "v3cjb_" + "0" * 64
        _insert_binding_row(scene.store, duplicate)
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_repeated_child_identity_is_typed_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-repeat-id.db") as (_c, _p, scene):
        _relax_table(
            scene.store, CHILD_BINDING_TABLE, _RELAXED_CHILD_BINDING_DDL
        )
        rows = _stored_binding_rows(scene.store)
        forged = dict(rows[0])
        forged["unit_ordinal"] = len(rows) + 1
        forged["binding_id"] = "v3cjb_" + "1" * 64
        _insert_binding_row(scene.store, forged)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_ordinal_gap_is_corruption_never_a_prefix(tmp_path):
    with _registered_scene(tmp_path, "e1c-gap.db") as (_c, _p, scene):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET unit_ordinal = 5 "
            "WHERE unit_ordinal = 2"
        )
        value = _scene_value(scene.store)
        assert [row["unit_ordinal"] for row in value.child_bindings] == (
            [1, 3, 4, 5]
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_wrong_source_checkpoint_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-source.db") as (_c, _p, scene):
        _relax_table(
            scene.store, CHILD_BINDING_TABLE, _RELAXED_CHILD_BINDING_DDL
        )
        value = _scene_value(scene.store)
        intent = value.checkpoints[2]
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET source_checkpoint_id = ?, "
            "source_checkpoint_sequence = 3, "
            "source_checkpoint_fingerprint = ? WHERE unit_ordinal = 1",
            (intent.checkpoint_id, intent.semantic_fingerprint),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_cross_occurrence_binding_row_is_typed_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-cross.db") as (_c, _p, scene):
        second = _register_second_occurrence(scene.store)
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET occurrence_id = ? "
            "WHERE unit_ordinal = 1",
            (second,),
        )
        # The occurrence-only scope would silently omit the row; the
        # checkpoint-key arm selects it and the redundant occurrence
        # binding check rejects it before decode.
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_cross_unit_input_payload_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-unit.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        second = rows[1]
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET child_input_payload = ?, "
            "child_input_payload_sha256 = ?, child_input_hash = ?, "
            "child_input_ref = ? WHERE unit_ordinal = 1",
            (
                second["child_input_payload"],
                second["child_input_payload_sha256"],
                second["child_input_hash"],
                second["child_input_ref"],
            ),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_refingerprinted_initial_snapshot_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-snap.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        first, second = rows[0], rows[1]
        # A self-consistent re-fingerprinting: unit 1 carries unit 2's
        # complete snapshot bytes with the matching recomputed
        # fingerprint — every digest agrees with its bytes, and only
        # the audit's freshly derived policy snapshot detects it.
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET child_job_snapshot = ?, "
            "child_job_fingerprint = ?, child_scheduled_at = ?, "
            "child_deadline_at = ?, child_created_at = ? "
            "WHERE unit_ordinal = 1",
            (
                second["child_job_snapshot"],
                second["child_job_fingerprint"],
                second["child_scheduled_at"],
                second["child_deadline_at"],
                second["child_created_at"],
            ),
        )
        del first
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_refingerprinted_source_payload_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-refpd.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        decoded = json.loads(rows[0]["source_payload"].decode("utf-8"))
        decoded["units"][0]["accepted_external_handle"] += "-forged"
        forged = json.dumps(
            decoded,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        digest = hashlib.sha256(forged).hexdigest()
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET source_payload = ?, "
            "source_payload_sha256 = ?",
            (forged, digest),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_forged_binding_id_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-forged.db") as (_c, _p, scene):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET binding_id = ? "
            "WHERE unit_ordinal = 2",
            ("v3cjb_" + "e" * 64,),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_inconsistent_registration_timestamp_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-stamps.db") as (_c, _p, scene):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET registered_at = ? "
            "WHERE unit_ordinal = 3",
            (_E1C_ALT_REGISTERED_AT,),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_noncanonical_registration_timestamp_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-stamp-fmt.db") as (
        _c,
        _p,
        scene,
    ):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET registered_at = ?",
            (_E1C_REGISTERED_AT.replace("Z", "+00:00"),),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_unknown_binding_schema_version_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-version.db") as (_c, _p, scene):
        _relax_table(
            scene.store, CHILD_BINDING_TABLE, _RELAXED_CHILD_BINDING_DDL
        )
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET binding_schema_version = 2"
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_over_limit_binding_batch_is_typed_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-over.db") as (_c, _p, scene):
        _relax_table(
            scene.store, CHILD_BINDING_TABLE, _RELAXED_CHILD_BINDING_DDL
        )
        rows = _stored_binding_rows(scene.store)
        template = rows[0]
        for ordinal in range(
            len(rows) + 1, SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS + 2
        ):
            row = dict(template)
            row["unit_ordinal"] = ordinal
            row["binding_id"] = f"v3cjb_{ordinal:064d}"
            row["child_job_id"] = f"drscjj_{ordinal:064d}"
            row["spec_id"] = f"drscjs_{ordinal:064d}"
            row["unit_id"] = f"drssu_{ordinal:064d}"
            _insert_binding_row(scene.store, row)
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_oversized_binding_payload_is_typed_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-bytes.db") as (_c, _p, scene):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET source_payload = ? "
            "WHERE unit_ordinal = 1",
            (b"x" * (SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES + 1),),
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_doctored_scene_binding_value_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1c-doctor.db") as (_c, _p, scene):
        value = _scene_value(scene.store)
        row = dict(value.child_bindings[0])
        row["child_input_hash"] = "0" * 64
        doctored = dataclasses.replace(
            value, child_bindings=(row, *value.child_bindings[1:])
        )
        port = _ServingPort(doctored)
        observation = audit_sidecar_prepare_spawn_evidence(port, "occ-dr-1")
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_the_absent_batch_reads_no_child_jobs_or_event_chains(
    tmp_path,
):
    with registration._genuine(
        tmp_path,
        "e1d-noquery.db",
        recorded_at=_E1C_RECORDED_AT,
        parent_deadline=_E1C_PARENT_DEADLINE,
    ) as (_completion, _parent, scene):
        reader = _reader(scene.store)
        real = reader._conn
        recording = _RecordingConn(real)
        reader._conn = recording
        try:
            value = _scene_value(scene.store)
        finally:
            reader._conn = real
        assert value.child_bindings == ()
        assert value.child_scenes == ()
        statements = recording.statements
        # The absent batch reads no child jobs row and no child event
        # ledger: exactly the one parent projection read and the one
        # parent event ledger read remain.
        assert len([s for s in statements if "FROM jobs" in s]) == 1
        assert len(
            [s for s in statements if "job_transition_events" in s]
        ) == 1


def test_the_child_chain_reads_run_inside_the_one_transaction_in_order(
    tmp_path,
):
    with _registered_scene(tmp_path, "e1d-ordered.db") as (_c, _p, scene):
        reader = _reader(scene.store)
        real = reader._conn
        recording = _RecordingConn(real)
        reader._conn = recording
        try:
            value = _scene_value(scene.store)
        finally:
            reader._conn = real
        assert len(value.child_bindings) == 4
        statements = recording.statements
        # Exactly one BEGIN and one COMMIT: the parent, checkpoint,
        # manifest, spawn-unit, provider, binding, and every child
        # projection/event read share the one transaction.
        assert statements.count("BEGIN") == 1
        assert statements.count("COMMIT") == 1
        assert statements[0] == "BEGIN"
        assert statements[-1] == "COMMIT"
        # One parent projection read plus exactly one per binding
        # child, and one parent event ledger read plus exactly one per
        # binding child — no unbounded join, no per-child refetch of
        # the batch, no second transaction.
        assert len([s for s in statements if "FROM jobs" in s]) == 5
        assert len(
            [s for s in statements if "job_transition_events" in s]
        ) == 5
        binding_reads = [
            s for s in statements if CHILD_BINDING_TABLE in s
        ]
        assert binding_reads
        for statement in binding_reads:
            assert "FROM jobs" not in statement
            assert "job_transition_events" not in statement
        # The child reads run strictly after the complete binding
        # batch fetch and in deterministic binding-unit-ordinal order:
        # the batch's full-row SELECT precedes every child jobs read,
        # and the child job ids are read in exactly the batch's
        # unit-ordinal order.
        full_batch_index = next(
            index
            for index, sql in enumerate(statements)
            if CHILD_BINDING_TABLE in sql and sql.startswith("SELECT *")
        )
        child_job_reads = [
            index
            for index, sql in enumerate(statements)
            if "FROM jobs" in sql and index > full_batch_index
        ]
        assert len(child_job_reads) == 4
        read_child_ids = [
            (args[0] if args else ())[0]
            for index, (sql, args) in enumerate(recording.calls)
            if "FROM jobs" in sql and index > full_batch_index
        ]
        assert read_child_ids == [
            row["child_job_id"] for row in value.child_bindings
        ]
        # No child input publication byte or content read of any kind:
        # every statement is a SELECT over the known audit relations.
        for statement in statements:
            assert statement.startswith(("BEGIN", "COMMIT", "SELECT"))
            assert "publication" not in statement
            assert "content" not in statement
            assert "runs/" not in statement


def test_the_binding_batch_shares_the_one_read_view_snapshot(tmp_path):
    path = tmp_path / "e1c-rival.db"
    with _registered_scene(tmp_path, "e1c-rival.db") as (_c, _p, scene):
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            == "wal"
        )
        fired: list[bool] = []

        def rival_delete() -> None:
            rival = CandidateStore.open(path)
            try:
                rival.conn.execute(
                    f"DELETE FROM {CHILD_BINDING_TABLE} "
                    "WHERE unit_ordinal = 4"
                )
                rival.conn.commit()
            finally:
                rival.close()
            fired.append(True)

        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(
            real_conn, rival_delete, f"FROM {CHILD_BINDING_TABLE}"
        )
        try:
            value = _scene_value(scene.store)
        finally:
            reader._conn = real_conn
        # The rival really committed a deletion of the fourth binding
        # row between this reader's earlier scoped reads and its
        # binding batch read, and the reader's one deferred-transaction
        # snapshot still observed the earlier coherent complete batch —
        # parent, checkpoints, provider rows, and binding rows together.
        assert fired == [True]
        assert len(value.child_bindings) == 4
        # The audit over that one captured snapshot still verifies the
        # complete batch — parent, checkpoints, provider rows, and
        # binding rows all came from the one read view.
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(value), "occ-dr-1"
        )
        assert observation.classification is CHILD_CHAINS
        _clean_observation(observation)
        # The next read — a new transaction and snapshot — sees the
        # rival's committed partial batch and classifies corruption.
        after = _scene_value(scene.store)
        assert len(after.child_bindings) == 3
        assert _audit(_reader(scene.store)).classification is CORRUPT


@registration.posix_only
def test_the_real_writer_batch_is_verified(tmp_path):
    # The strongest end-to-end anchor: the genuine d4c2 writer itself
    # registers the batch over a real published child-input root, and
    # the audit's independently re-derived expected batch equals the
    # writer's persisted rows exactly. (POSIX protocol only — the
    # publication root's private-directory contract is refused on
    # Windows; the public-derivation matrix above covers the row
    # semantics everywhere.)
    with registration._prepared(
        tmp_path, "e1c-writer.db"
    ) as (completion, parent, scene, root):
        receipt = registration._register(
            scene,
            root,
            completion,
            parent,
            authorization=registration._authorization(),
        )
        assert (
            receipt.disposition
            is registration.SidecarChildRegistrationDisposition.REGISTERED
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_CHAINS
        _clean_observation(observation)
        # The exact-replay disposition returns the same stored rows
        # with zero writes, and the audit's verdict is unchanged.
        replay = registration._register(scene, root, completion, parent)
        assert (
            replay.disposition
            is registration.SidecarChildRegistrationDisposition.EXACT_REPLAY
        )
        assert _audit(_reader(scene.store)).classification is CHILD_CHAINS


def test_scene_child_binding_fences_reject_hostile_values(tmp_path):
    with _registered_scene(tmp_path, "e1c-fences.db") as (_c, _p, scene):
        value = _scene_value(scene.store)
        row = value.child_bindings[0]
        with pytest.raises(ValueError):
            dataclasses.replace(value, child_bindings=list(value.child_bindings))
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=value.child_bindings
                + (value.child_bindings[0],),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=value.child_bindings + ({**row} | {"extra": 1},),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=({k: v for k, v in row.items() if k != "spec_id"},),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=(
                    {**row, "parent_job_fingerprint": "not-a-digest"},
                ),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=({**row, "child_job_snapshot": "text"},),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=({**row, "unit_ordinal": 0},),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=(
                    {**value.child_bindings[1], "unit_ordinal": 1},
                    value.child_bindings[1],
                ),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_bindings=({**row, "occurrence_id": "occ-other"},),
            )
        # A binding batch presupposes the sequence-4 chain its every
        # row binds: the same batch over a valid prefix-3 scene is
        # inconsistent history, never an observation.
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                checkpoints=value.checkpoints[:3],
                child_bindings=value.child_bindings,
            )
        # The e1d child-scene pairing fence: one strictly decoded child
        # scene per binding row, in exact unit-ordinal order — a short,
        # extra, scrambled, cross-wired, duplicated, or mistyped tuple
        # never reaches the application comparisons, and the absent
        # batch pairs with the empty tuple.
        with pytest.raises(ValueError):
            dataclasses.replace(value, child_scenes=())
        with pytest.raises(ValueError):
            dataclasses.replace(value, child_scenes=value.child_scenes[:3])
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_scenes=value.child_scenes + (value.child_scenes[0],),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_scenes=tuple(reversed(value.child_scenes)),
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_scenes=(value.child_scenes[0],) * 4,
            )
        with pytest.raises(ValueError):
            dataclasses.replace(
                value,
                child_scenes=list(value.child_scenes),
            )
        dataclasses.replace(
            value, child_bindings=(), child_scenes=()
        )


def test_binding_batch_reads_iterate_the_cursor_bounded(tmp_path):
    with _registered_scene(tmp_path, "e1c-cursor.db") as (_c, _p, scene):
        reader = _reader(scene.store)
        real = reader._conn
        hostile = _HostileCursorConn(
            real,
            f"FROM {CHILD_BINDING_TABLE}",
            10_000,
        )
        reader._conn = hostile
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
            # The lazy hostile cursor ignored the SQL LIMIT, but the
            # bounded manual iteration pulled at most the 65-row budget
            # — whose final row is the overflow probe — and never
            # called fetchall.
            assert hostile.state["pulls"] <= (
                SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS + 1
            )
            assert hostile.state["fetchall"] == 0
        finally:
            reader._conn = real


# -- matrix 9: the e1d child current-chain audit ---------------------------------


class _StrSub(str):
    """One equal-content ``str`` subclass scalar impostor."""

    __slots__ = ()


def _decoded_initial(row: dict) -> DomainJob:
    """Decode one binding row's exact initial snapshot value."""

    decoded = _decode_canonical_object(row["child_job_snapshot"])
    assert decoded is not None
    job = _decode_snapshot_object(decoded)
    assert job is not None
    return job


def _update_child_projection(store: CandidateStore, job: DomainJob) -> None:
    """Swap one child's projection row to the supplied snapshot."""

    error = job.error_classification
    store.conn.execute(
        """
        UPDATE jobs SET status = ?, scheduled_at = ?, deadline_at = ?,
          attempt_count = ?, max_attempts = ?, lease_owner = ?,
          claim_token = ?, lease_until = ?, input_ref = ?, input_hash = ?,
          output_ref = ?, output_hash = ?, error_class = ?, error_scope = ?,
          runtime_ref = ?, started_at = ?, completed_at = ?, created_at = ?
        WHERE job_id = ?
        """,
        (
            job.status.value,
            format_utc(job.scheduled_at),
            format_utc(job.deadline_at),
            job.attempt_count,
            job.max_attempts,
            job.lease_owner,
            job.claim_token,
            None if job.lease_until is None else format_utc(job.lease_until),
            job.input_ref,
            job.input_hash,
            job.output_ref,
            job.output_hash,
            None if error is None else error.error_class.value,
            None if error is None else error.error_scope.value,
            job.runtime_ref,
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
            format_utc(job.created_at),
            job.identity.job_id,
        ),
    )


def _child_event_values(
    job: DomainJob, command: JobTransition, sequence: int
) -> tuple:
    """One complete hypothetical event row over the pure V3-02 codec."""

    result = apply_job_transition(job, command)
    prior_json, command_json, result_json = encode_event_payloads(
        job, command, result
    )
    return (
        1,
        job.identity.job_id,
        sequence,
        command.idempotency_key,
        job_transition_semantic_fingerprint(command),
        prior_json,
        command_json,
        result_json,
        result.prior_status.value,
        result.result_status.value,
        result.prior_attempt_count,
        result.result_attempt_count,
        format_utc(command.occurred_at),
    )


_CHILD_EVENT_INSERT_SQL = """
    INSERT INTO job_transition_events (
      schema_version, job_id, sequence, idempotency_key, fingerprint,
      prior_job_json, command_json, result_json, prior_status,
      result_status, prior_attempt_count, result_attempt_count, recorded_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """


def _record_child_event(
    store: CandidateStore, job: DomainJob, command: JobTransition, sequence: int
) -> DomainJob:
    """Insert one genuine-shaped event and advance the projection row."""

    store.conn.execute(
        _CHILD_EVENT_INSERT_SQL,
        _child_event_values(job, command, sequence),
    )
    head = apply_job_transition(job, command).job
    _update_child_projection(store, head)
    return head


def _claim_command(job: DomainJob, key: str, occurred_at) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        lease_owner=OWNER_A[0],
        claim_token=f"token-{key}",
        lease_until=occurred_at + timedelta(minutes=30),
    )


def _start_command(job: DomainJob, key: str, occurred_at) -> JobTransition:
    return JobTransition(
        kind=JobTransitionKind.START,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        claim_token=job.claim_token,
        runtime_ref=f"runtime-{key}",
    )


def _renew_command(job: DomainJob, key: str, occurred_at) -> JobTransition:
    """One kernel-valid RUNNING lease renewal (test fixture only).

    Keeps the child exactly RUNNING and changes only the lease, so the
    head observation can change without any terminal transition — no
    newly added test completes or fails a child.
    """

    return JobTransition(
        kind=JobTransitionKind.RENEW,
        idempotency_key=key,
        expected_attempt_count=job.attempt_count,
        occurred_at=occurred_at,
        lease_owner=job.lease_owner,
        claim_token=job.claim_token,
        lease_until=job.lease_until + (job.deadline_at - job.lease_until) / 2,
    )


def _advance_child(
    store: CandidateStore, row: dict, through: str
) -> DomainJob:
    """Advance one child's chain through a named state.

    ``zero`` leaves the exact initial SCHEDULED snapshot; ``claimed``
    and ``running`` append the matching genuine-shaped events over the
    pure kernel and advance the projection row.
    """

    job = _decoded_initial(row)
    occurred = job.scheduled_at + timedelta(minutes=20)
    if through in ("claimed", "running"):
        job = _record_child_event(
            store, job, _claim_command(job, "fx-claim", occurred), 1
        )
    if through == "running":
        job = _record_child_event(
            store,
            job,
            _start_command(job, "fx-start", occurred + timedelta(minutes=1)),
            2,
        )
    return job


def _expected_event_head_fingerprint(events, head) -> str:
    """Independently recompute the frozen d3c3 event-head fingerprint."""

    head_digest = encode_sidecar_child_job_snapshot(head).sha256
    if events:
        last = events[-1]
        payload = {
            "$schema": "v3.daily-review-sidecar.child-chain.event-head.v1",
            "event_schema_version": last.schema_version,
            "job_id": last.job_id,
            "sequence": last.sequence,
            "idempotency_key": last.idempotency_key,
            "semantic_fingerprint": last.fingerprint,
            "recorded_at": last.recorded_at.isoformat(),
            "head_snapshot_sha256": head_digest,
        }
    else:
        payload = {
            "$schema": (
                "v3.daily-review-sidecar.child-chain.initial-snapshot-head.v1"
            ),
            "head_snapshot_sha256": head_digest,
        }
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


class _ArmedAfterBindingConn:
    """A delegating wrapper whose behavior arms after the binding read.

    The binding batch's own SELECT is the arm marker, so the parent
    projection and parent event-ledger reads — which share their SQL
    text with the child reads — are served by the real connection and
    the armed behavior applies to the per-child reads alone.
    """

    def __init__(self, conn) -> None:
        self._conn = conn
        self.armed = False

    def execute(self, sql, *args):
        if CHILD_BINDING_TABLE in sql:
            self.armed = True
        return self._armed_execute(sql, *args)

    def _armed_execute(self, sql, *args):
        raise NotImplementedError

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _ChildSiteFailingConn(_ArmedAfterBindingConn):
    """Fails one SQL text with hostile text at the armed child sites."""

    def __init__(self, conn, fail_marker: str) -> None:
        super().__init__(conn)
        self._fail_marker = fail_marker

    def _armed_execute(self, sql, *args):
        if self.armed and self._fail_marker in sql:
            raise sqlite3.OperationalError(HOSTILE_SQL_TEXT)
        return self._conn.execute(sql, *args)


class _ChildEventsHostileConn(_ArmedAfterBindingConn):
    """Serves one oversized lazy cursor for the armed child event reads."""

    def __init__(self, conn, row_count: int) -> None:
        super().__init__(conn)
        self._row_count = row_count
        self.state = {"pulls": 0, "fetchall": 0}

    def _armed_execute(self, sql, *args):
        if self.armed and "FROM job_transition_events" in sql:
            rows = [(index,) for index in range(self._row_count)]
            return _CountingCursor(rows, self.state)
        return self._conn.execute(sql, *args)


def test_verified_children_with_post_claim_heads_are_observations_only(
    tmp_path,
):
    with _registered_scene(tmp_path, "e1d-states.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        states = ("zero", "claimed", "running", "running")
        heads = {}
        for row, state in zip(rows, states):
            heads[row["unit_ordinal"]] = _advance_child(
                scene.store, row, state
            )
        # The fourth child stays exactly RUNNING — its head changes
        # through one kernel-valid lease renewal only.
        renewed = heads[rows[3]["unit_ordinal"]]
        _record_child_event(
            scene.store,
            renewed,
            _renew_command(
                renewed,
                "fx-head-renew",
                renewed.started_at
                + (renewed.lease_until - renewed.started_at) / 2,
            ),
            3,
        )
        before = {
            table: scene.store.conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in ("jobs", "job_transition_events", CHILD_BINDING_TABLE)
        }
        observation = _audit(_reader(scene.store))
        assert observation.classification is CHILD_CHAINS
        _clean_observation(observation)
        observed = {item.unit_ordinal: item for item in observation.child_chains}
        assert observed[1].current_status is JobStatus.SCHEDULED
        assert observed[1].attempt_count == 0
        assert observed[1].lease_owner is None
        assert observed[1].lease_until is None
        assert observed[1].transition_event_count == 0
        assert observed[2].current_status is JobStatus.CLAIMED
        assert observed[2].attempt_count == 1
        assert observed[2].lease_owner == OWNER_A[0]
        assert observed[2].lease_until is not None
        assert observed[2].transition_event_count == 1
        assert observed[3].current_status is JobStatus.RUNNING
        assert observed[3].attempt_count == 1
        assert observed[3].transition_event_count == 2
        assert observed[4].current_status is JobStatus.RUNNING
        assert observed[4].transition_event_count == 3
        # Every event-head fingerprint equals the frozen d3c3 rule over
        # that child's own verified last event and head snapshot, and
        # the four distinct heads observe four distinct fingerprints.
        value = _scene_value(scene.store)
        for row, child in zip(value.child_bindings, value.child_scenes):
            assert observed[row["unit_ordinal"]].event_head_fingerprint == (
                _expected_event_head_fingerprint(
                    child.transition_events, child.current_projection
                )
            )
        values = {item.event_head_fingerprint for item in observation.child_chains}
        assert len(values) == 4
        # Pure read: no durable table changed, and the observation
        # exposes no success, schedulability, or authorization field.
        after = {
            table: scene.store.conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in ("jobs", "job_transition_events", CHILD_BINDING_TABLE)
        }
        assert after == before
        assert not hasattr(observation, "green")
        assert not hasattr(observation, "schedulable")
        assert not hasattr(observation, "complete")


def test_a_missing_child_projection_is_typed_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-nochild.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        scene.store.conn.execute("PRAGMA foreign_keys = OFF")
        scene.store.conn.execute(
            "DELETE FROM jobs WHERE job_id = ?",
            (rows[2]["child_job_id"],),
        )
        scene.store.conn.execute("PRAGMA foreign_keys = ON")
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        observation = _audit(reader)
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_the_child_scenes_share_the_one_read_view_snapshot(tmp_path):
    path = tmp_path / "e1d-rival.db"
    with _registered_scene(tmp_path, "e1d-rival.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        deleted = rows[3]["child_job_id"]
        assert (
            scene.store.conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            == "wal"
        )
        fired: list[bool] = []

        def rival_delete_child() -> None:
            rival = CandidateStore.open(path)
            try:
                rival.conn.execute("PRAGMA foreign_keys = OFF")
                rival.conn.execute(
                    "DELETE FROM jobs WHERE job_id = ?", (deleted,)
                )
                rival.conn.commit()
            finally:
                rival.close()
            fired.append(True)

        reader = _reader(scene.store)
        real_conn = reader._conn
        reader._conn = _MidReadRivalConn(
            real_conn, rival_delete_child, f"FROM {CHILD_BINDING_TABLE}"
        )
        try:
            value = _scene_value(scene.store)
        finally:
            reader._conn = real_conn
        # The rival really committed a deletion of the fourth child's
        # jobs row between this reader's earlier scoped reads and its
        # child reads, and the reader's one deferred-transaction
        # snapshot still observed the earlier coherent view — the
        # complete binding batch with all four children.
        assert fired == [True]
        assert len(value.child_bindings) == 4
        assert len(value.child_scenes) == 4
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(value), "occ-dr-1"
        )
        assert observation.classification is CHILD_CHAINS
        _clean_observation(observation)
        # The next read — a new transaction and snapshot — sees the
        # rival's committed deletion as the missing child projection.
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(_reader(scene.store)).classification is CORRUPT


@pytest.mark.parametrize("extra", [1, 5])
def test_an_over_budget_child_ledger_is_the_no_proof_outcome(
    tmp_path, extra
):
    with _registered_scene(tmp_path, f"e1d-budget-{extra}.db") as (
        _c,
        _p,
        scene,
    ):
        rows = _stored_binding_rows(scene.store)
        _insert_dummy_events(
            scene.store,
            SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET + extra,
            rows[0]["child_job_id"],
        )
        reader = _reader(scene.store)
        with pytest.raises(SidecarPrepareSpawnAuditReadCorruption) as excinfo:
            reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
        _clean(excinfo)
        assert _audit(reader).classification is CORRUPT


def test_the_total_child_event_ceiling_is_the_frozen_total():
    # The documented read-resource ceilings: the per-child fetch is the
    # budget plus its overflow probe, and the whole batch materializes
    # at most the batch bound times that fetch — 64 * 65 = 4,160 child
    # event rows, probes included.
    assert SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET == 64
    assert (
        SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS
        == SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS * (64 + 1)
        == 64 * 65
        == 4_160
    )


def test_child_event_reads_iterate_the_cursor_bounded(tmp_path):
    with _registered_scene(tmp_path, "e1d-cursor.db") as (_c, _p, scene):
        reader = _reader(scene.store)
        real = reader._conn
        hostile = _ChildEventsHostileConn(real, 10_000)
        reader._conn = hostile
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadCorruption
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
            # The lazy hostile cursor ignored the SQL LIMIT, but the
            # bounded manual iteration of the first child's read pulled
            # at most its 65-row budget — the 65th row itself being the
            # overflow probe — and never called fetchall, so no item
            # beyond the documented per-child cap was consumed.
            assert hostile.armed
            assert hostile.state["pulls"] == (
                SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET + 1
            )
            assert hostile.state["fetchall"] == 0
        finally:
            reader._conn = real


@pytest.mark.parametrize(
    "fail_marker",
    ["FROM jobs", "FROM job_transition_events"],
)
def test_child_site_sql_failures_stay_read_unavailable(tmp_path, fail_marker):
    with _registered_scene(tmp_path, "e1d-sqlfail.db") as (_c, _p, scene):
        reader = _reader(scene.store)
        real = reader._conn
        failing = _ChildSiteFailingConn(real, fail_marker)
        reader._conn = failing
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
            observation = _audit(reader)
            assert observation.classification is READ_UNAVAILABLE
            _clean_observation(observation)
        finally:
            reader._conn = real


def test_child_site_typed_sql_text_stays_read_unavailable(tmp_path):
    with _registered_scene(tmp_path, "e1d-typed.db") as (_c, _p, scene):
        reader = _reader(scene.store)
        real = reader._conn

        class _TypedChildConn(_ArmedAfterBindingConn):
            def _armed_execute(self, sql, *args):
                if self.armed:
                    raise SidecarPrepareSpawnAuditReadCorruption(
                        HOSTILE_TEXT
                    )
                return self._conn.execute(sql, *args)

        reader._conn = _TypedChildConn(real)
        try:
            with pytest.raises(
                SidecarPrepareSpawnAuditReadUnavailable
            ) as excinfo:
                reader.read_durable_prepare_spawn_audit_scene("occ-dr-1")
            _clean(excinfo)
        finally:
            reader._conn = real


def test_a_gapped_child_sequence_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-gap.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        initial = _decoded_initial(rows[0])
        occurred = initial.scheduled_at + timedelta(minutes=20)
        # The first event starts at sequence 2: a skipped sequence
        # never silently relinks.
        scene.store.conn.execute(
            _CHILD_EVENT_INSERT_SQL,
            _child_event_values(
                initial, _claim_command(initial, "fx-gap-claim", occurred), 2
            ),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_reforged_child_event_fingerprint_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-fx.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        scene.store.conn.execute(
            "UPDATE job_transition_events SET fingerprint = ? "
            "WHERE job_id = ? AND sequence = 1",
            ("a" * 64, rows[0]["child_job_id"]),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_child_typed_column_kernel_mismatch_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-column.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        scene.store.conn.execute(
            "UPDATE job_transition_events SET result_status = 'scheduled' "
            "WHERE job_id = ? AND sequence = 1",
            (rows[0]["child_job_id"],),
        )
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_foreign_child_event_identity_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-foreign.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        foreign_initial = _decoded_initial(rows[1])
        occurred = foreign_initial.scheduled_at + timedelta(minutes=20)
        values = _child_event_values(
            foreign_initial,
            _claim_command(foreign_initial, "fx-foreign-claim", occurred),
            1,
        )
        # The event row is stored under the first child's job id while
        # its frozen payloads belong to the second child.
        doctored = (values[0], rows[0]["child_job_id"], *values[2:])
        scene.store.conn.execute(_CHILD_EVENT_INSERT_SQL, doctored)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_child_projection_head_drift_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-head.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        initial = _decoded_initial(rows[0])
        _advance_child(scene.store, rows[0], "claimed")
        # Rewind the projection to the initial snapshot beside the
        # persisted claim: the head no longer equals the projection.
        _update_child_projection(scene.store, initial)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_an_empty_child_ledger_beside_a_drifted_projection_is_corruption(
    tmp_path,
):
    with _registered_scene(tmp_path, "e1d-empty-drift.db") as (
        _c,
        _p,
        scene,
    ):
        rows = _stored_binding_rows(scene.store)
        initial = _decoded_initial(rows[0])
        drifted = dataclasses.replace(
            initial, deadline_at=initial.deadline_at + timedelta(hours=1)
        )
        _update_child_projection(scene.store, drifted)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_child_ledger_anchored_at_a_different_snapshot_is_corruption(
    tmp_path,
):
    with _registered_scene(tmp_path, "e1d-anchor.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        initial = _decoded_initial(rows[0])
        # A different but still initially-reachable anchor: the pure
        # chain validator alone accepts it, only the binding-encoded
        # snapshot comparison rejects it.
        other_anchor = dataclasses.replace(
            initial, deadline_at=initial.deadline_at + timedelta(hours=1)
        )
        occurred = initial.scheduled_at + timedelta(minutes=20)
        scene.store.conn.execute(
            _CHILD_EVENT_INSERT_SQL,
            _child_event_values(
                other_anchor,
                _claim_command(other_anchor, "fx-anchor-claim", occurred),
                1,
            ),
        )
        head = apply_job_transition(
            other_anchor,
            _claim_command(other_anchor, "fx-anchor-claim", occurred),
        ).job
        _update_child_projection(scene.store, head)
        # The repository itself returns the internally valid scene —
        # every generic chain check passes — and only the audit's
        # exact-initial-anchor comparison classifies corruption.
        value = _scene_value(scene.store)
        assert len(value.child_scenes[0].transition_events) == 1
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_one_valid_child_never_excuses_a_corrupt_neighbor(tmp_path):
    with _registered_scene(tmp_path, "e1d-mixed.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        # The second child's ledger is anchored at a different
        # initially-reachable snapshot: no partial observation may
        # report the first child's valid chain.
        initial = _decoded_initial(rows[1])
        other_anchor = dataclasses.replace(
            initial, deadline_at=initial.deadline_at + timedelta(hours=1)
        )
        occurred = initial.scheduled_at + timedelta(minutes=20)
        scene.store.conn.execute(
            _CHILD_EVENT_INSERT_SQL,
            _child_event_values(
                other_anchor,
                _claim_command(other_anchor, "fx-mixed-claim", occurred),
                1,
            ),
        )
        head = apply_job_transition(
            other_anchor,
            _claim_command(other_anchor, "fx-mixed-claim", occurred),
        ).job
        _update_child_projection(scene.store, head)
        observation = _audit(_reader(scene.store))
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def _e1d_valid_scene(scene):
    """One strictly decoded audit scene over a registered store."""

    value = _scene_value(scene.store)
    assert len(value.child_scenes) == len(value.child_bindings) == 4
    return value


def _unfenced_scene(value, child_scenes) -> SidecarPrepareSpawnAuditScene:
    """One scene value assembled without its constructor fence.

    Hostile-port probes need shape-invalid scene values the frozen
    constructor would refuse (the scrambled children tuple breaks the
    pairing fence); the composition's own fence rerun is the boundary
    under test, so the fixture bypasses construction only.
    """

    served = object.__new__(SidecarPrepareSpawnAuditScene)
    for field in dataclasses.fields(value):
        object.__setattr__(
            served, field.name,
            child_scenes if field.name == "child_scenes"
            else getattr(value, field.name),
        )
    return served


def test_a_scrambled_children_tuple_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-scramble.db") as (_c, _p, scene):
        value = _e1d_valid_scene(scene)
        scrambled = _unfenced_scene(
            value, tuple(reversed(value.child_scenes))
        )
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(scrambled), "occ-dr-1"
        )
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_projection_scalar_impostor_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-impostor.db") as (_c, _p, scene):
        value = _e1d_valid_scene(scene)
        child = value.child_scenes[0]
        identity = child.current_projection.identity
        impostor = dataclasses.replace(
            child.current_projection,
            identity=dataclasses.replace(
                identity, subject_id=_StrSub(identity.subject_id)
            ),
        )
        served_child = dataclasses.replace(child, current_projection=impostor)
        served = dataclasses.replace(
            value,
            child_scenes=(served_child, *value.child_scenes[1:]),
        )
        # Content equality alone would let the impostor through; only
        # the reused exact nested scalar contract rejects it.
        assert impostor == child.current_projection
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(served), "occ-dr-1"
        )
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_prior_snapshot_scalar_impostor_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-impostor-prior.db") as (
        _c,
        _p,
        scene,
    ):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        value = _e1d_valid_scene(scene)
        child = value.child_scenes[0]
        record = child.transition_events[0]
        prior = record.prior_job
        impostor_prior = dataclasses.replace(
            prior,
            identity=dataclasses.replace(
                prior.identity, subject_id=_StrSub(prior.identity.subject_id)
            ),
        )
        served_record = dataclasses.replace(record, prior_job=impostor_prior)
        served_child = dataclasses.replace(
            child, transition_events=(served_record,)
        )
        served = dataclasses.replace(
            value,
            child_scenes=(served_child, *value.child_scenes[1:]),
        )
        assert impostor_prior == prior
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(served), "occ-dr-1"
        )
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_result_snapshot_scalar_impostor_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-impostor-result.db") as (
        _c,
        _p,
        scene,
    ):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        value = _e1d_valid_scene(scene)
        child = value.child_scenes[0]
        record = child.transition_events[0]
        result_job = record.result.job
        impostor_result_job = dataclasses.replace(
            result_job,
            identity=dataclasses.replace(
                result_job.identity,
                subject_id=_StrSub(result_job.identity.subject_id),
            ),
        )
        served_record = dataclasses.replace(
            record,
            result=dataclasses.replace(
                record.result, job=impostor_result_job
            ),
        )
        served_child = dataclasses.replace(
            child, transition_events=(served_record,)
        )
        served = dataclasses.replace(
            value,
            child_scenes=(served_child, *value.child_scenes[1:]),
        )
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(served), "occ-dr-1"
        )
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_command_key_impostor_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-impostor-key.db") as (
        _c,
        _p,
        scene,
    ):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        value = _e1d_valid_scene(scene)
        child = value.child_scenes[0]
        record = child.transition_events[0]
        command = record.command
        impostor_command = dataclasses.replace(
            command, idempotency_key=_StrSub(command.idempotency_key)
        )
        served_record = dataclasses.replace(
            record, command=impostor_command
        )
        served_child = dataclasses.replace(
            child, transition_events=(served_record,)
        )
        served = dataclasses.replace(
            value,
            child_scenes=(served_child, *value.child_scenes[1:]),
        )
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(served), "occ-dr-1"
        )
        assert observation.classification is CORRUPT
        _clean_observation(observation)


def test_a_reforged_served_child_event_fingerprint_is_corruption(tmp_path):
    with _registered_scene(tmp_path, "e1d-served-fx.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        _advance_child(scene.store, rows[0], "claimed")
        value = _e1d_valid_scene(scene)
        child = value.child_scenes[0]
        reforged = dataclasses.replace(
            child.transition_events[0], fingerprint="a" * 64
        )
        served_child = dataclasses.replace(
            child, transition_events=(reforged,)
        )
        served = dataclasses.replace(
            value,
            child_scenes=(served_child, *value.child_scenes[1:]),
        )
        observation = audit_sidecar_prepare_spawn_evidence(
            _ServingPort(served), "occ-dr-1"
        )
        assert observation.classification is CORRUPT
        _clean_observation(observation)
    repository_class = read_module.SidecarPrepareSpawnAuditReadRepository
    public = [
        name for name in vars(repository_class) if not name.startswith("_")
    ]
    assert public == ["read_durable_prepare_spawn_audit_scene"]
    with pytest.raises(TypeError):
        repository_class(sqlite3.connect(":memory:"))
    with _IntentOnlyScene(tmp_path, "factory.db") as scene:
        reader = _reader(scene.store)
        assert _reader(scene.store) is reader


# -- the e1e1 selected-unit child-input publication proof --------------------


class _CountingVerifier:
    """One recording stand-in for the frozen publication verifier.

    Captures every positional argument of each call and always
    reports success, so composition-boundary tests can prove call
    counts, handed-over arguments, and stop-before-filesystem
    behavior without any real filesystem; the genuine verifier's own
    protocol interior stays covered by its focused predecessor
    suites, exactly as the e1e1 ADR prefers.
    """

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __call__(self, *args) -> None:
        self.calls.append(args)


def _armed_verifier(monkeypatch) -> _CountingVerifier:
    """Swap the frozen verifier handoff for the counting stand-in.

    The composition resolves the frozen handoff through the seam
    module object at call time — its seam import is deferred to the
    first selected-unit proof by the frozen no-package-load clauses —
    so the stand-in replaces the seam module's own attribute and the
    composition dispatches to it exactly as it would to the frozen
    verifier.
    """

    verifier = _CountingVerifier()
    monkeypatch.setattr(
        publication_seam,
        "_verify_private_sidecar_child_input_publication",
        verifier,
    )
    return verifier


def _root_tree_state(root: Path) -> dict:
    """One complete before/after mutation snapshot of one root tree."""

    state: dict = {}
    for base, directories, files in os.walk(root):
        for name in sorted(directories):
            path = Path(base) / name
            info = path.stat()
            state[str(path.relative_to(root))] = (
                "d",
                info.st_mode & 0o777,
                info.st_nlink,
            )
        for name in sorted(files):
            path = Path(base) / name
            info = path.stat()
            state[str(path.relative_to(root))] = (
                "f",
                info.st_mode & 0o777,
                info.st_nlink,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return state


@pytest.mark.parametrize(
    "root,ordinal",
    (
        ("an/explicit/selected/root", None),
        (None, 2),
        (5, 2),
        ("   ", 2),
        ("a/root", "2"),
        ("a/root", True),
        ("a/root", 0),
        ("a/root", -1),
    ),
)
def test_the_selector_pair_is_fenced_together_before_any_port_read(root, ordinal):
    # The fence fires before the port is even resolved: a port object
    # without the one read method would otherwise reject with the
    # port-argument text, and the sentinel-free selector text is the
    # only outcome.
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(
            object(),
            "occ-dr-1",
            publication_root=root,
            selected_unit_ordinal=ordinal,
        )
    assert str(excinfo.value) == composition_module._SELECTOR_PAIR_TEXT
    _clean(excinfo)


def test_a_str_subclass_root_spelling_is_refused():
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence(
            object(),
            "occ-dr-1",
            publication_root=_StrSub("an/explicit/selected/root"),
            selected_unit_ordinal=2,
        )
    assert str(excinfo.value) == composition_module._SELECTOR_PAIR_TEXT
    _clean(excinfo)


def test_the_selected_unit_arguments_come_from_the_same_derived_batch(
    tmp_path, monkeypatch
):
    with _registered_scene(tmp_path, "e1e1-derived.db") as (
        completion,
        _parent,
        scene,
    ):
        verifier = _armed_verifier(monkeypatch)
        port = _ServingPort(_scene_value(scene.store))
        observed = audit_sidecar_prepare_spawn_evidence(
            port,
            "occ-dr-1",
            publication_root="an/explicit/selected/root",
            selected_unit_ordinal=2,
        )
        assert observed.classification is SELECTED_UNIT_PUBLICATION
        _clean_observation(observed)
        # The multi-unit batch invokes the filesystem verifier exactly
        # once for exactly the selected unit, over exactly the one
        # served read scene.
        assert len(verifier.calls) == 1
        assert port.calls == 1
        root, payload, digest, publication_id, source, ordinal, ref = verifier.calls[0]
        # The independent public-chain rebuild the arguments must
        # equal: the canonical d3b child-input bytes, digest, and
        # canonical reference through the unchanged d4b1 deriver, the
        # whole-batch source digest through the unchanged d3b encoder,
        # and the deterministic publication identity through the
        # frozen identity helper — never a persisted copied binding
        # byte, hash, or ref as authority.
        content = derive_sidecar_child_input_content(completion, 2)
        rebuilt_source = encode_sidecar_child_binding_source_payload(completion)
        assert root == "an/explicit/selected/root"
        assert payload == content.payload
        assert digest == content.sha256
        assert ref == content.ref
        assert source == rebuilt_source.sha256
        assert publication_id == _derive_publication_id(
            rebuilt_source.sha256, 2, content.sha256
        )
        assert ordinal == 2


@pytest.mark.parametrize(
    "column,value",
    (
        ("child_input_payload", b'{"forged":true}'),
        ("child_input_hash", "0" * 64),
        ("child_input_ref", "v3://child-inputs/sha256:" + "0" * 64),
        ("source_payload_sha256", "0" * 64),
    ),
)
def test_mutated_persisted_binding_copies_stop_before_the_filesystem(
    tmp_path, monkeypatch, column, value
):
    with _registered_scene(tmp_path, f"e1e1-copy-{column}.db") as (
        _completion,
        _parent,
        scene,
    ):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET {column} = ? WHERE unit_ordinal = 2",
            (value,),
        )
        verifier = _armed_verifier(monkeypatch)
        observed = audit_sidecar_prepare_spawn_evidence(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/selected/root",
            selected_unit_ordinal=2,
        )
        assert observed.classification is CORRUPT
        assert verifier.calls == []
        _clean_observation(observed)


def test_an_out_of_range_selected_ordinal_is_the_typed_rejection(tmp_path, monkeypatch):
    with _registered_scene(tmp_path, "e1e1-range.db") as (_c, _p, scene):
        verifier = _armed_verifier(monkeypatch)
        with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence(
                _reader(scene.store),
                "occ-dr-1",
                publication_root="an/explicit/selected/root",
                selected_unit_ordinal=5,
            )
        assert str(excinfo.value) == (composition_module._SELECTED_UNIT_RESOLUTION_TEXT)
        _clean(excinfo)
        assert verifier.calls == []


def test_non_positive_views_keep_their_e1d_classification_without_probing(
    tmp_path, monkeypatch
):
    verifier = _armed_verifier(monkeypatch)
    # A genuine sequence-4 view with no binding rows keeps the e1d
    # absence observation — the root is never probed and the absent
    # batch is never called a file conflict.
    with registration._genuine(
        tmp_path,
        "e1e1-absent.db",
        recorded_at=_E1C_RECORDED_AT,
        parent_deadline=_E1C_PARENT_DEADLINE,
    ) as (_completion, _parent, scene):
        observed = audit_sidecar_prepare_spawn_evidence(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/selected/root",
            selected_unit_ordinal=1,
        )
        assert observed.classification is CHILD_ABSENT
        _clean_observation(observed)
    # A genuine pre-SPAWN manifest prefix keeps EXPECTED_SPAWN_MISSING.
    with _IntentOnlyScene(tmp_path, "e1e1-prefix.db", manifest=True) as scene:
        observed = audit_sidecar_prepare_spawn_evidence(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/selected/root",
            selected_unit_ordinal=1,
        )
        assert observed.classification is SPAWN_MISSING
        _clean_observation(observed)
    assert verifier.calls == []


def test_a_failing_child_chain_stops_the_publication_proof(tmp_path, monkeypatch):
    with _registered_scene(tmp_path, "e1e1-chain.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        initial = _decoded_initial(rows[0])
        drifted = dataclasses.replace(
            initial, deadline_at=initial.deadline_at + timedelta(hours=1)
        )
        _update_child_projection(scene.store, drifted)
        verifier = _armed_verifier(monkeypatch)
        observed = audit_sidecar_prepare_spawn_evidence(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/selected/root",
            selected_unit_ordinal=2,
        )
        assert observed.classification is CORRUPT
        assert verifier.calls == []
        _clean_observation(observed)


def test_an_unreadable_view_with_selectors_stays_read_unavailable(
    tmp_path, monkeypatch
):
    with _registered_scene(tmp_path, "e1e1-unreadable.db") as (_c, _p, _s):
        verifier = _armed_verifier(monkeypatch)

        class _RaisingPort:
            def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
                raise sqlite3.OperationalError(HOSTILE_SQL_TEXT)

        observed = audit_sidecar_prepare_spawn_evidence(
            _RaisingPort(),
            "occ-dr-1",
            publication_root="an/explicit/selected/root",
            selected_unit_ordinal=1,
        )
        assert observed.classification is READ_UNAVAILABLE
        assert verifier.calls == []
        _clean_observation(observed)


def test_the_selected_unit_classification_shape_fence(tmp_path):
    with _registered_scene(tmp_path, "e1e1-shape.db") as (_c, _p, scene):
        base = _audit(_reader(scene.store))
        assert base.classification is CHILD_CHAINS
        # The refinement requires its one additive scalar exactly: a
        # missing, zero, negative, beyond-batch, boolean, or text
        # ordinal never constructs one, and no other classification
        # may carry it.
        with pytest.raises(ValueError):
            dataclasses.replace(base, classification=SELECTED_UNIT_PUBLICATION)
        positive = dataclasses.replace(
            base, classification=SELECTED_UNIT_PUBLICATION, selected_unit_ordinal=2
        )
        assert positive.selected_unit_ordinal == 2
        _clean_observation(positive)
        for bad in (0, 5, True, "2", None):
            with pytest.raises(ValueError):
                dataclasses.replace(
                    base,
                    classification=SELECTED_UNIT_PUBLICATION,
                    selected_unit_ordinal=bad,
                )
        with pytest.raises(ValueError):
            dataclasses.replace(base, selected_unit_ordinal=2)


@registration.posix_only
def test_a_verified_selected_unit_publication_proves_the_durable_chain(tmp_path):
    with _registered_scene(tmp_path, "e1e1-positive.db") as (
        completion,
        _parent,
        scene,
    ):
        root = registration._init_root(tmp_path, "e1e1-root")
        registration._publish_all(root, completion, count=4)
        reader = _reader(scene.store)
        plain = _audit(reader)
        assert plain.classification is CHILD_CHAINS
        assert plain.selected_unit_ordinal is None
        observed = audit_sidecar_prepare_spawn_evidence(
            reader,
            "occ-dr-1",
            publication_root=str(root),
            selected_unit_ordinal=3,
        )
        assert observed.classification is SELECTED_UNIT_PUBLICATION
        # The refinement adds exactly one scalar — the selected unit
        # ordinal — and nothing else: no root path, publication id,
        # digest, ref, payload, or record ever enters the observation.
        assert observed.selected_unit_ordinal == 3
        assert observed.child_chains == plain.child_chains
        assert observed.expected_task_ids == plain.expected_task_ids
        _clean_observation(observed)
        # The classification member name and scope are pinned:
        # selected-unit, durable-publication-chain, read-only,
        # cross-storage and non-atomic — and never a GREEN or success
        # claim. The scope fragments live in the enum member NAME: the
        # StrEnum's plain ``str`` rendering is its lowercase snake_case
        # value, which is required to stay exactly the name's own
        # lowercase spelling.
        rendered = observed.classification.name
        for scope in (
            "SELECTED_UNIT",
            "DURABLE_PUBLICATION_CHAIN",
            "VERIFIED",
            "READ_ONLY",
            "CROSS_STORAGE_NON_ATOMIC",
        ):
            assert scope in rendered
        assert rendered == str(observed.classification).upper()
        assert "GREEN" not in rendered


@registration.posix_only
def test_root_and_publication_adversaries_fail_closed_without_mutation(tmp_path):
    with _registered_scene(tmp_path, "e1e1-adversary.db") as (
        completion,
        _parent,
        scene,
    ):
        reader = _reader(scene.store)
        # A spelling whose root does not exist at all is the frozen
        # not-initialized root rejection, before any publication
        # filesystem read, and nothing is created beneath it.
        never_created = tmp_path / "e1e1-never-created-root"
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence(
                reader,
                "occ-dr-1",
                publication_root=str(never_created),
                selected_unit_ordinal=2,
            )
        assert str(excinfo.value) == _ROOT_NOT_INITIALIZED_TEXT
        _clean(excinfo)
        assert not never_created.exists()
        # An existing plain directory that never initialized is the
        # frozen incomplete-initialization root rejection, and the
        # directory's contents are preserved untouched.
        uninitialized = tmp_path / "e1e1-uninitialized-root"
        uninitialized.mkdir(mode=0o700)
        before = _root_tree_state(uninitialized)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence(
                reader,
                "occ-dr-1",
                publication_root=str(uninitialized),
                selected_unit_ordinal=2,
            )
        assert str(excinfo.value) == _ROOT_INITIALIZATION_INCOMPLETE_TEXT
        _clean(excinfo)
        assert _root_tree_state(uninitialized) == before
        # An initialized root with no publication beneath it — the
        # missing-publication and root-swap shapes coincide at this
        # boundary — is the verifier's fixed conflict, and nothing is
        # created, written, repaired, or cleaned beneath the root.
        empty_root = registration._init_root(tmp_path, "e1e1-empty-root")
        before = _root_tree_state(empty_root)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence(
                reader,
                "occ-dr-1",
                publication_root=str(empty_root),
                selected_unit_ordinal=2,
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert _root_tree_state(empty_root) == before
        # A partially published batch proves exactly its selected
        # unit: the published ordinal 2 verifies, the absent ordinal 3
        # is the same fixed conflict with every file preserved.
        partial_root = registration._init_root(tmp_path, "e1e1-partial-root")
        registration._publish_all(partial_root, completion, count=2)
        before = _root_tree_state(partial_root)
        observed = audit_sidecar_prepare_spawn_evidence(
            reader,
            "occ-dr-1",
            publication_root=str(partial_root),
            selected_unit_ordinal=2,
        )
        assert observed.classification is SELECTED_UNIT_PUBLICATION
        _clean_observation(observed)
        assert _root_tree_state(partial_root) == before
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence(
                reader,
                "occ-dr-1",
                publication_root=str(partial_root),
                selected_unit_ordinal=3,
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert _root_tree_state(partial_root) == before


@registration.posix_only
def test_unrelated_shard_names_neither_break_nor_become_proof(tmp_path):
    with _registered_scene(tmp_path, "e1e1-unrelated.db") as (
        completion,
        _parent,
        scene,
    ):
        root = registration._init_root(tmp_path, "e1e1-unrelated-root")
        registration._publish_all(root, completion, count=4)
        content = derive_sidecar_child_input_content(completion, 2)
        shard = root / "child-inputs" / "sha256" / content.sha256[:2]
        unrelated = shard / "zzz-unrelated-note.txt"
        unrelated.write_text("unrelated", encoding="utf-8")
        # An unrelated name inside the selected unit's own shard
        # directory is neither listed as authority nor proof: the
        # exact deterministic protocol names alone decide, so the
        # verified unit still verifies and the unrelated name is left
        # untouched.
        observed = audit_sidecar_prepare_spawn_evidence(
            _reader(scene.store),
            "occ-dr-1",
            publication_root=str(root),
            selected_unit_ordinal=2,
        )
        assert observed.classification is SELECTED_UNIT_PUBLICATION
        _clean_observation(observed)
        assert unrelated.read_text(encoding="utf-8") == "unrelated"


@registration.windows_only
def test_windows_rejects_before_any_publication_filesystem_access(tmp_path):
    with _registered_scene(tmp_path, "e1e1-windows.db") as (_c, _p, scene):
        root = tmp_path / "e1e1-never-created-root"
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence(
                _reader(scene.store),
                "occ-dr-1",
                publication_root=str(root),
                selected_unit_ordinal=1,
            )
        assert str(excinfo.value) == _DURABILITY_UNSUPPORTED_TEXT
        _clean(excinfo)
        # The platform gate fired before the first filesystem access:
        # nothing exists beneath the refused spelling and no Windows
        # verifier or fallback ever ran.
        assert not root.exists()
        assert list(root.parent.glob("e1e1-never-created-root*")) == []


# -- the e1e2 full-batch child-input publication proof -----------------------


def _armed_root_identity(monkeypatch, log: list | None = None) -> list:
    """Swap the frozen d4b2b1 root verification handoff for a stand-in.

    The composition resolves the frozen root-identity handoff through
    the root-store module object at call time — its seam import is
    deferred to the first full-batch proof — so the stand-in replaces
    the module's own attribute and the composition dispatches to it
    exactly as it would to the frozen d4b2b1 verification. It returns
    one constant validated-identity tuple, records every root argument
    it was handed, and optionally appends ``("root", call_index)`` to
    a shared log so composition-boundary tests can prove the anchored
    identity is re-observed around every per-unit verifier call
    without any real filesystem.
    """

    calls: list = []

    def stand_in(root):
        calls.append(root)
        if log is not None:
            log.append(("root", len(calls)))
        return ("0" * 32, "1", "2", "3")

    monkeypatch.setattr(
        root_store_module,
        "_verify_private_sidecar_child_input_content_root",
        stand_in,
    )
    return calls


class _LoggedVerifier:
    """One always-succeeding stand-in logging into a shared order log."""

    def __init__(self, log: list) -> None:
        self._log = log
        self.ordinals: list[int] = []

    def __call__(self, *args) -> None:
        ordinal = args[5]
        self.ordinals.append(ordinal)
        self._log.append(("verify", ordinal))


class _OrdinalFailingVerifier:
    """One recording stand-in failing every unit from one armed ordinal.

    Reports success for every unit below the armed ordinal and raises
    the supplied error for the armed ordinal and above, recording the
    ordinal of every call, so composition-boundary tests can prove the
    deterministic ascending call order, the exact call count at the
    failure point, and the no-prefix public outcome of a later-unit
    failure — the genuine verifier's own protocol interior stays
    covered by its focused predecessor suites, exactly as the e1e1
    composition-boundary stand-ins do.
    """

    def __init__(self, fail_from: int, error: BaseException) -> None:
        self._fail_from = fail_from
        self._error = error
        self.ordinals: list[int] = []

    def __call__(self, *args) -> None:
        ordinal = args[5]
        self.ordinals.append(ordinal)
        if ordinal >= self._fail_from:
            raise self._error


def _armed_failing_verifier(
    monkeypatch, fail_from: int, error: BaseException
) -> _OrdinalFailingVerifier:
    """Swap the frozen verifier handoff for the ordinal-failing stand-in."""

    verifier = _OrdinalFailingVerifier(fail_from, error)
    monkeypatch.setattr(
        publication_seam,
        "_verify_private_sidecar_child_input_publication",
        verifier,
    )
    return verifier


@contextlib.contextmanager
def _two_unit_registered_scene(tmp_path, name: str):
    """One genuine one-work-item completion plus its two-unit batch.

    The same frozen-clock genuine harness as ``registration._genuine``
    — the store clock freezes at the e1c recorded instant, the
    fixture-chain clocks one second earlier, and the parent deadline
    extends — but over the c4b1 one-work-item scene, so the genuine
    chain mints exactly two units: the smallest complete batch the
    frozen predecessor chain can produce, because the c2a fact
    producer derives exactly two blind packets — hence two tasks —
    per work item and no genuine one-task manifest exists to mint.
    """

    store_clock = registration._FrozenClock(_E1C_RECORDED_AT)
    fixture_clock = registration._FrozenClock(
        _E1C_RECORDED_AT - timedelta(seconds=1)
    )
    fixture_modules = registration._loaded_suite_modules(c4c2)
    originals = [
        (module, module.datetime)
        for module in fixture_modules
        if hasattr(module, "datetime")
    ]
    original_repo_datetime = registration.sidecar_repository_module.datetime
    original_deadline = c4b1.DEADLINE
    c4b1.DEADLINE = _E1C_PARENT_DEADLINE
    registration.sidecar_repository_module.datetime = store_clock
    for module, _ in originals:
        module.datetime = fixture_clock
    try:
        with c4b1._attempt_scene(
            tmp_path, name, two_work_items=False
        ) as scene:
            # The two-unit inventory is minted with the count-aware
            # c4c1 proof builder — the same genuine path the sibling
            # suites use over the one-work-item scene — because the
            # plain c4c2 inventory helper assumes the default
            # four-unit batch.
            inventory = c4c2.c4c1._verify(
                scene.repository,
                scene.spawn_result,
                c4c2.c4c1._accepted_inventory_proofs(scene, count=2),
            )
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.COMMITTED
            parent = scene.repository.get("occ-dr-1").parent_job
            _persist_batch(scene, _derived_batch(result, parent))
            assert len(_stored_binding_rows(scene.store)) == 2
            yield result, parent, scene
    finally:
        c4b1.DEADLINE = original_deadline
        registration.sidecar_repository_module.datetime = original_repo_datetime
        for module, original in originals:
            module.datetime = original


@pytest.mark.parametrize(
    "root",
    (None, "", "   ", 5, True, _StrSub("an/explicit/full-batch/root")),
)
def test_the_full_batch_root_is_fenced_before_any_port_read(root):
    # The fence fires before the port is even resolved: a port object
    # without the one read method would otherwise reject with the
    # port-argument text, and the sentinel-free full-batch root text
    # is the only outcome.
    with pytest.raises(SidecarPrepareSpawnAuditReadRejection) as excinfo:
        audit_sidecar_prepare_spawn_evidence_full_batch(
            object(),
            "occ-dr-1",
            publication_root=root,
        )
    assert str(excinfo.value) == composition_module._FULL_BATCH_ROOT_TEXT
    _clean(excinfo)


def test_the_full_batch_arguments_come_from_the_same_derived_batch(
    tmp_path, monkeypatch
):
    with _registered_scene(tmp_path, "e1e2-derived.db") as (
        completion,
        _parent,
        scene,
    ):
        verifier = _armed_verifier(monkeypatch)
        identity_calls = _armed_root_identity(monkeypatch)
        port = _ServingPort(_scene_value(scene.store))
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            port,
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        _clean_observation(observed)
        # Exactly one SQLite scene acquisition precedes the ordered
        # filesystem calls, and the multi-unit batch invokes the
        # filesystem verifier exactly once per derived unit, strictly
        # ascending 1..4, over exactly the one served read scene.
        assert port.calls == 1
        assert [call[5] for call in verifier.calls] == [1, 2, 3, 4]
        # The independent public-chain rebuild every per-unit argument
        # set must equal: the canonical d3b child-input bytes, digest,
        # and canonical reference through the unchanged d4b1 deriver,
        # the whole-batch source digest through the unchanged d3b
        # encoder, and the deterministic publication identity through
        # the frozen identity helper — never a persisted copied
        # binding byte, hash, or ref as authority.
        rebuilt_source = encode_sidecar_child_binding_source_payload(completion)
        for call, ordinal in zip(verifier.calls, (1, 2, 3, 4)):
            (
                root_value,
                payload,
                digest,
                publication_id,
                source,
                ordinal_value,
                ref,
            ) = call
            content = derive_sidecar_child_input_content(completion, ordinal)
            assert root_value == "an/explicit/full-batch/root"
            assert payload == content.payload
            assert digest == content.sha256
            assert ref == content.ref
            assert source == rebuilt_source.sha256
            assert publication_id == _derive_publication_id(
                rebuilt_source.sha256, ordinal, content.sha256
            )
            assert ordinal_value == ordinal
        # The anchored root identity is verified once before the loop
        # and re-observed around every per-unit call: 1 + 2N checks,
        # each handed exactly the caller's explicit root spelling.
        assert len(identity_calls) == 9
        assert identity_calls == ["an/explicit/full-batch/root"] * 9


def test_the_smallest_genuine_full_batch_verifies_the_same_way(
    tmp_path, monkeypatch
):
    # The one-work-item genuine scene carries exactly two units — the
    # smallest complete batch the frozen chain can mint — and the
    # full-batch proof treats it exactly like the four-unit batch:
    # one scene read, one verifier call per unit in ascending order,
    # and the one positive classification only after both pass.
    with _two_unit_registered_scene(tmp_path, "e1e2-two-unit.db") as (
        _completion,
        _parent,
        scene,
    ):
        verifier = _armed_verifier(monkeypatch)
        identity_calls = _armed_root_identity(monkeypatch)
        port = _ServingPort(_scene_value(scene.store))
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            port,
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        assert observed.expected_task_count == 2
        assert [chain.unit_ordinal for chain in observed.child_chains] == [1, 2]
        _clean_observation(observed)
        assert port.calls == 1
        assert [call[5] for call in verifier.calls] == [1, 2]
        assert len(identity_calls) == 5


def test_the_single_unit_batch_loop_mechanics(tmp_path, monkeypatch):
    # The frozen c2a fact producer derives exactly two blind packets
    # — hence two tasks — per work item, so no genuine one-task
    # manifest and no genuine N=1 scene exists to mint through the
    # predecessor chain; this composition-boundary case therefore
    # exercises the exact production loop over one genuinely derived
    # single-unit slice of a verified batch (the same module-private
    # step the entry point dispatches to), pinning that N=1 performs
    # exactly one ascending verifier call and returns the one
    # positive only after it passes.
    with _registered_scene(tmp_path, "e1e2-single-unit.db") as (
        _completion,
        _parent,
        scene,
    ):
        verifier = _armed_verifier(monkeypatch)
        identity_calls = _armed_root_identity(monkeypatch)
        base = _audit(_reader(scene.store))
        assert base.classification is CHILD_CHAINS
        unit_observation = dataclasses.replace(
            base,
            classification=FULL_BATCH_PUBLICATION,
            expected_task_count=1,
            expected_task_ids=base.expected_task_ids[:1],
            child_chains=base.child_chains[:1],
        )
        value = _scene_value(scene.store)
        completion_record = value.checkpoints[1]
        descriptor = composition_module._rederived_descriptor(
            value,
            value.manifest.manifest,
            completion_record,
            (
                completion_record.evidence[0].ref,
                completion_record.evidence[0].sha256,
            ),
        )
        (
            _classification,
            inventory_id,
            inventory_fingerprint,
            _payload_bytes,
            proofs,
        ) = _rebuild(value)
        batch = composition_module._expected_child_binding_batch(
            value,
            value.checkpoints,
            descriptor,
            inventory_id,
            inventory_fingerprint,
            proofs,
        )
        assert [row["unit_ordinal"] for row in batch] == [1, 2, 3, 4]
        observed = composition_module._verify_full_batch_publications(
            value,
            "occ-dr-1",
            unit_observation,
            batch[:1],
            "an/explicit/full-batch/root",
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        assert observed.expected_task_count == 1
        assert observed.selected_unit_ordinal is None
        _clean_observation(observed)
        assert [call[5] for call in verifier.calls] == [1]
        assert len(identity_calls) == 3


def test_no_partial_positive_after_a_later_unit_failure(tmp_path, monkeypatch):
    with _registered_scene(tmp_path, "e1e2-partial.db") as (
        _completion,
        _parent,
        scene,
    ):
        reader = _reader(scene.store)
        identity_calls = _armed_root_identity(monkeypatch)
        # A typed verifier conflict at the third unit of four: the two
        # earlier calls passed, yet the public outcome is one fixed
        # value-free rejection — no positive classification, no
        # prefix, no partial count, no per-unit detail — and nothing
        # observable beyond the verifier's own closed text.
        verifier = _armed_failing_verifier(
            monkeypatch,
            3,
            SidecarChildInputPublicationReadRejection(
                _VERIFICATION_CONFLICT_TEXT
            ),
        )
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root="an/explicit/full-batch/root",
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert verifier.ordinals == [1, 2, 3]
        # anchor + pre/post around units one and two + the pre-check
        # of the failing third unit, whose post-check never runs.
        assert len(identity_calls) == 6
        # A hostile unexpected OS-level failure at the last unit —
        # after three units already passed — is one fixed typed
        # value-free error of the publication-read category: never an
        # observation, never a prefix, and the hostile text never
        # escapes into any error, repr, or chained context.
        hostile = _armed_failing_verifier(
            monkeypatch, 4, OSError(HOSTILE_TEXT)
        )
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root="an/explicit/full-batch/root",
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert hostile.ordinals == [1, 2, 3, 4]


@pytest.mark.parametrize(
    "raised",
    (RuntimeError(HOSTILE_TEXT), sqlite3.OperationalError(HOSTILE_SQL_TEXT)),
)
def test_a_hostile_port_failure_raises_one_fixed_typed_error(raised):
    # The real repository converts every non-typed failure into its
    # typed unavailability before the port boundary, so anything else
    # escaping a port is hostile by construction — and the full-batch
    # entry alone refuses to mint an observation from it: one fixed
    # typed value-free unavailability error with the hostile text,
    # cause, and context all suppressed.
    class _HostilePort:
        def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
            raise raised

    with pytest.raises(SidecarPrepareSpawnAuditReadUnavailable) as excinfo:
        audit_sidecar_prepare_spawn_evidence_full_batch(
            _HostilePort(),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
    assert str(excinfo.value) == composition_module._FULL_BATCH_HOSTILE_READ_TEXT
    _clean(excinfo)
    # The e1e1 entry point keeps its unchanged mapping over the very
    # same hostile port: the READ_UNAVAILABLE fail-visible
    # observation, never an error.
    observed = audit_sidecar_prepare_spawn_evidence(
        _HostilePort(),
        "occ-dr-1",
    )
    assert observed.classification is READ_UNAVAILABLE
    _clean_observation(observed)


def test_the_anchored_root_identity_is_reobserved_around_each_unit(
    tmp_path, monkeypatch
):
    with _registered_scene(tmp_path, "e1e2-identity-order.db") as (
        _completion,
        _parent,
        scene,
    ):
        log: list = []
        identity_calls = _armed_root_identity(monkeypatch, log)
        verifier = _LoggedVerifier(log)
        monkeypatch.setattr(
            publication_seam,
            "_verify_private_sidecar_child_input_publication",
            verifier,
        )
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _ServingPort(_scene_value(scene.store)),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        _clean_observation(observed)
        # The d4b2b1 root identity is anchored once before the loop
        # and re-observed immediately before and after every per-unit
        # verifier call, in the deterministic ascending unit order.
        assert log == [
            ("root", 1),
            ("root", 2),
            ("verify", 1),
            ("root", 3),
            ("root", 4),
            ("verify", 2),
            ("root", 5),
            ("root", 6),
            ("verify", 3),
            ("root", 7),
            ("root", 8),
            ("verify", 4),
            ("root", 9),
        ]
        assert verifier.ordinals == [1, 2, 3, 4]
        assert len(identity_calls) == 9


@registration.posix_only
def test_a_real_root_swap_between_units_is_a_fixed_root_rejection(
    tmp_path, monkeypatch
):
    with _registered_scene(tmp_path, "e1e2-swap.db") as (
        completion,
        _parent,
        scene,
    ):
        # Two otherwise-valid initialized private roots, each carrying
        # the complete four-unit publication set: swapping the explicit
        # spelling from one to the other between units must never
        # stitch one batch positive across two private-root identities.
        root_a = registration._init_root(tmp_path, "e1e2-swap-a")
        registration._publish_all(root_a, completion, count=4)
        root_b = registration._init_root(tmp_path, "e1e2-swap-b")
        registration._publish_all(root_b, completion, count=4)
        aside = tmp_path / "e1e2-swap-aside"
        original = publication_seam._verify_private_sidecar_child_input_publication
        ordinals: list[int] = []

        def interleaved(root_value, payload, digest, pid, source, ordinal, ref):
            ordinals.append(ordinal)
            original(root_value, payload, digest, pid, source, ordinal, ref)
            if ordinal == 2:
                # The real swap: after the second unit passed beneath
                # the first root, the explicit spelling is re-pointed
                # at the second root by exchanging the directories.
                os.rename(root_a, aside)
                os.rename(root_b, root_a)

        monkeypatch.setattr(
            publication_seam,
            "_verify_private_sidecar_child_input_publication",
            interleaved,
        )
        snapshot_a = _root_tree_state(root_a)
        snapshot_b = _root_tree_state(root_b)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                _reader(scene.store),
                "occ-dr-1",
                publication_root=str(root_a),
            )
        assert str(excinfo.value) == composition_module._FULL_BATCH_ROOT_SWAP_TEXT
        _clean(excinfo)
        # Units one and two genuinely passed beneath the first root
        # before the swap — the continuity check fires on the spot and
        # no positive, prefix, or partial count is ever returned.
        assert ordinals == [1, 2]
        # The audit itself mutated nothing: both trees are exactly as
        # the test's own swap left them.
        assert _root_tree_state(aside) == snapshot_a
        assert _root_tree_state(root_a) == snapshot_b


def test_non_positive_views_keep_their_classification_without_probing(
    tmp_path, monkeypatch
):
    verifier = _armed_verifier(monkeypatch)
    # A genuine sequence-4 view with no binding rows keeps the e1d
    # absence observation — the root is never probed and the absent
    # batch is never a vacuous full-batch pass or a file conflict.
    with registration._genuine(
        tmp_path,
        "e1e2-absent.db",
        recorded_at=_E1C_RECORDED_AT,
        parent_deadline=_E1C_PARENT_DEADLINE,
    ) as (_completion, _parent, scene):
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is CHILD_ABSENT
        _clean_observation(observed)
    # A genuine pre-SPAWN manifest prefix keeps EXPECTED_SPAWN_MISSING.
    with _IntentOnlyScene(tmp_path, "e1e2-prefix.db", manifest=True) as scene:
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is SPAWN_MISSING
        _clean_observation(observed)
    # A strictly valid zero-task manifest keeps the bounded-plan
    # observation — N=0 is never a vacuous full-batch pass.
    with _IntentOnlyScene(tmp_path, "e1e2-zero.db", manifest=True) as scene:
        genuine = scene.manifest_record.manifest
        scene.store.conn.execute(
            f"DELETE FROM {MANIFEST_TABLE} WHERE occurrence_id = ?",
            ("occ-dr-1",),
        )
        variant = _variant_manifest(genuine, zero_tasks=True)
        _insert_manifest_row(scene.store, variant, accepted_at=ACCEPTED_AT)
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is ZERO_TASKS
        assert observed.expected_task_count == 0
        _clean_observation(observed)
    # An ordinarily unavailable view — the repository's own typed
    # unavailability category — stays the READ_UNAVAILABLE observation
    # for the full-batch entry too.
    class _UnavailablePort:
        def read_durable_prepare_spawn_audit_scene(self, occurrence_id: str):
            raise SidecarPrepareSpawnAuditReadUnavailable(
                "transaction outcome uncertain"
            )

    observed = audit_sidecar_prepare_spawn_evidence_full_batch(
        _UnavailablePort(),
        "occ-dr-1",
        publication_root="an/explicit/full-batch/root",
    )
    assert observed.classification is READ_UNAVAILABLE
    _clean_observation(observed)
    assert verifier.calls == []


@pytest.mark.parametrize(
    "column,value",
    (
        ("child_input_payload", b'{"forged":true}'),
        ("child_input_hash", "0" * 64),
        ("child_input_ref", "v3://child-inputs/sha256:" + "0" * 64),
        ("source_payload_sha256", "0" * 64),
    ),
)
def test_mutated_persisted_binding_copies_stop_the_full_batch_before_files(
    tmp_path, monkeypatch, column, value
):
    with _registered_scene(tmp_path, f"e1e2-copy-{column}.db") as (
        _completion,
        _parent,
        scene,
    ):
        scene.store.conn.execute(
            f"UPDATE {CHILD_BINDING_TABLE} SET {column} = ? "
            "WHERE unit_ordinal = 2",
            (value,),
        )
        verifier = _armed_verifier(monkeypatch)
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is CORRUPT
        assert verifier.calls == []
        _clean_observation(observed)


def test_a_failing_child_chain_stops_the_full_batch_proof(tmp_path, monkeypatch):
    with _registered_scene(tmp_path, "e1e2-chain.db") as (_c, _p, scene):
        rows = _stored_binding_rows(scene.store)
        initial = _decoded_initial(rows[0])
        drifted = dataclasses.replace(
            initial, deadline_at=initial.deadline_at + timedelta(hours=1)
        )
        _update_child_projection(scene.store, drifted)
        verifier = _armed_verifier(monkeypatch)
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root="an/explicit/full-batch/root",
        )
        assert observed.classification is CORRUPT
        assert verifier.calls == []
        _clean_observation(observed)


def test_the_full_batch_classification_shape_fence(tmp_path):
    with _registered_scene(tmp_path, "e1e2-shape.db") as (_c, _p, scene):
        base = _audit(_reader(scene.store))
        assert base.classification is CHILD_CHAINS
        # The full-batch refinement adds no scalar at all: it carries
        # exactly the already bounded e1d observations, so a plain
        # reclassification of the e1d positive constructs one, while
        # any selected-unit ordinal — or an empty chains tuple —
        # never constructs one.
        positive = dataclasses.replace(
            base, classification=FULL_BATCH_PUBLICATION
        )
        assert positive.selected_unit_ordinal is None
        assert positive.expected_task_count == len(positive.child_chains)
        _clean_observation(positive)
        with pytest.raises(ValueError):
            dataclasses.replace(
                base,
                classification=FULL_BATCH_PUBLICATION,
                selected_unit_ordinal=2,
            )
        with pytest.raises(ValueError):
            dataclasses.replace(base, classification=CHILD_CHAINS, child_chains=())


@registration.windows_only
def test_windows_rejects_the_full_batch_before_any_filesystem_access(tmp_path):
    with _registered_scene(tmp_path, "e1e2-windows.db") as (_c, _p, scene):
        root = tmp_path / "e1e2-never-created-root"
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                _reader(scene.store),
                "occ-dr-1",
                publication_root=str(root),
            )
        assert str(excinfo.value) == _DURABILITY_UNSUPPORTED_TEXT
        _clean(excinfo)
        # The platform gate fired before the first filesystem access:
        # nothing exists beneath the refused spelling and no Windows
        # verifier or fallback ever ran.
        assert not root.exists()
        assert list(root.parent.glob("e1e2-never-created-root*")) == []


@registration.posix_only
def test_a_verified_full_batch_publication_proves_every_durable_chain(tmp_path):
    with _registered_scene(tmp_path, "e1e2-positive.db") as (
        completion,
        _parent,
        scene,
    ):
        root = registration._init_root(tmp_path, "e1e2-root")
        registration._publish_all(root, completion, count=4)
        reader = _reader(scene.store)
        plain = _audit(reader)
        assert plain.classification is CHILD_CHAINS
        before = _root_tree_state(root)
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            reader,
            "occ-dr-1",
            publication_root=str(root),
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        # The refinement carries exactly the already bounded e1d
        # observations — no selected-unit ordinal, no root path,
        # publication id, digest, ref, payload, or record — and the
        # unit count stays the already bounded expected-task count.
        assert observed.selected_unit_ordinal is None
        assert observed.child_chains == plain.child_chains
        assert observed.expected_task_ids == plain.expected_task_ids
        assert observed.expected_task_count == 4
        _clean_observation(observed)
        assert _root_tree_state(root) == before
        # The classification member name and scope are pinned:
        # full-batch, durable-publication-chains, read-only,
        # cross-storage and non-atomic — and never a GREEN or success
        # claim. The scope fragments live in the enum member NAME: the
        # StrEnum's plain ``str`` rendering is its lowercase snake_case
        # value, which is required to stay exactly the name's own
        # lowercase spelling.
        rendered = observed.classification.name
        for scope in (
            "FULL_BATCH",
            "DURABLE_PUBLICATION_CHAINS",
            "VERIFIED",
            "READ_ONLY",
            "CROSS_STORAGE_NON_ATOMIC",
        ):
            assert scope in rendered
        assert rendered == str(observed.classification).upper()
        assert "GREEN" not in rendered


@registration.posix_only
def test_full_batch_root_and_publication_adversaries_fail_closed(tmp_path):
    with _registered_scene(tmp_path, "e1e2-adversary.db") as (
        completion,
        _parent,
        scene,
    ):
        reader = _reader(scene.store)
        # A spelling whose root does not exist at all is the frozen
        # not-initialized root rejection, before any publication
        # filesystem read, and nothing is created beneath it.
        never_created = tmp_path / "e1e2-never-created-root"
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root=str(never_created),
            )
        assert str(excinfo.value) == _ROOT_NOT_INITIALIZED_TEXT
        _clean(excinfo)
        assert not never_created.exists()
        # An existing plain directory that never initialized is the
        # frozen incomplete-initialization root rejection, and the
        # directory's contents are preserved untouched.
        uninitialized = tmp_path / "e1e2-uninitialized-root"
        uninitialized.mkdir(mode=0o700)
        before = _root_tree_state(uninitialized)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root=str(uninitialized),
            )
        assert str(excinfo.value) == _ROOT_INITIALIZATION_INCOMPLETE_TEXT
        _clean(excinfo)
        assert _root_tree_state(uninitialized) == before
        # An initialized root with no publications beneath it is the
        # verifier's fixed conflict, and nothing is created, written,
        # repaired, or cleaned beneath the root.
        empty_root = registration._init_root(tmp_path, "e1e2-empty-root")
        before = _root_tree_state(empty_root)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root=str(empty_root),
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert _root_tree_state(empty_root) == before
        # A partially published batch is never a partial positive: the
        # missing third unit is the same fixed conflict with every
        # file preserved.
        partial_root = registration._init_root(tmp_path, "e1e2-partial-root")
        registration._publish_all(partial_root, completion, count=2)
        before = _root_tree_state(partial_root)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root=str(partial_root),
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert _root_tree_state(partial_root) == before
        # A tampered later-unit content leaf — the third unit's exact
        # canonical bytes replaced by garbage — is the same fixed
        # conflict and never a positive over the remaining units.
        tampered_root = registration._init_root(tmp_path, "e1e2-tampered-root")
        registration._publish_all(tampered_root, completion, count=4)
        tampered_digest = derive_sidecar_child_input_content(completion, 3).sha256
        target = (
            tampered_root
            / "child-inputs"
            / "sha256"
            / tampered_digest[:2]
            / f"{tampered_digest}.json"
        )
        target.write_bytes(b'{"tampered":true}')
        before = _root_tree_state(tampered_root)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root=str(tampered_root),
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert _root_tree_state(tampered_root) == before
        # A same-byte unfamiliar inode — the first unit's content
        # leaf replaced by a hard-linked foreign file carrying the
        # exact bytes at owner-only permissions, exactly the frozen
        # publication suite's own foreign-inode construction — is a
        # foreign inode and never adopted as committed, with every
        # other file preserved.
        foreign_root = registration._init_root(tmp_path, "e1e2-foreign-root")
        registration._publish_all(foreign_root, completion, count=4)
        foreign_digest = derive_sidecar_child_input_content(completion, 1).sha256
        shard = foreign_root / "child-inputs" / "sha256" / foreign_digest[:2]
        leaf = shard / f"{foreign_digest}.json"
        foreign = shard / f"{foreign_digest[:2]}foreign.tmp"
        foreign.write_bytes(leaf.read_bytes())
        os.chmod(foreign, 0o600)
        leaf.unlink()
        os.link(foreign, leaf)
        foreign.unlink()
        before = _root_tree_state(foreign_root)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                reader,
                "occ-dr-1",
                publication_root=str(foreign_root),
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert _root_tree_state(foreign_root) == before


@registration.posix_only
def test_full_batch_unrelated_shard_names_neither_break_nor_become_proof(
    tmp_path,
):
    with _registered_scene(tmp_path, "e1e2-unrelated.db") as (
        completion,
        _parent,
        scene,
    ):
        root = registration._init_root(tmp_path, "e1e2-unrelated-root")
        registration._publish_all(root, completion, count=4)
        content = derive_sidecar_child_input_content(completion, 2)
        shard = root / "child-inputs" / "sha256" / content.sha256[:2]
        unrelated = shard / "zzz-unrelated-note.txt"
        unrelated.write_text("unrelated", encoding="utf-8")
        # An unrelated name inside a unit's own shard directory is
        # neither listed as authority nor proof: the exact
        # deterministic protocol names alone decide, so the verified
        # batch still verifies and the unrelated name is left
        # untouched.
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root=str(root),
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        _clean_observation(observed)
        assert unrelated.read_text(encoding="utf-8") == "unrelated"


@registration.posix_only
def test_a_db_commit_during_the_batch_is_a_separate_observation(
    tmp_path, monkeypatch
):
    with _registered_scene(tmp_path, "e1e2-db-drift.db") as (
        completion,
        _parent,
        scene,
    ):
        root = registration._init_root(tmp_path, "e1e2-db-drift-root")
        registration._publish_all(root, completion, count=4)
        original = publication_seam._verify_private_sidecar_child_input_publication
        order: list[int] = []

        def interleaved(root_value, payload, digest, pid, source, ordinal, ref):
            order.append(ordinal)
            if ordinal == 2:
                # A rival writer mutates the binding rows after the
                # scene was read: every DB fact of this proof was
                # already derived from the one completed scene, so the
                # later DB change is a separate observation that
                # neither feeds nor falsifies the batch — the very
                # non-atomicity the classification's scope names.
                scene.store.conn.execute(
                    f"UPDATE {CHILD_BINDING_TABLE} SET child_input_hash = ? "
                    "WHERE unit_ordinal = 3",
                    ("0" * 64,),
                )
            original(root_value, payload, digest, pid, source, ordinal, ref)

        monkeypatch.setattr(
            publication_seam,
            "_verify_private_sidecar_child_input_publication",
            interleaved,
        )
        before = _root_tree_state(root)
        observed = audit_sidecar_prepare_spawn_evidence_full_batch(
            _reader(scene.store),
            "occ-dr-1",
            publication_root=str(root),
        )
        assert observed.classification is FULL_BATCH_PUBLICATION
        _clean_observation(observed)
        assert order == [1, 2, 3, 4]
        assert _root_tree_state(root) == before


@registration.posix_only
def test_a_filesystem_change_between_units_breaks_the_batch(tmp_path, monkeypatch):
    with _registered_scene(tmp_path, "e1e2-fs-drift.db") as (
        completion,
        _parent,
        scene,
    ):
        root = registration._init_root(tmp_path, "e1e2-fs-drift-root")
        registration._publish_all(root, completion, count=4)
        original = publication_seam._verify_private_sidecar_child_input_publication
        order: list[int] = []
        drift_digest = derive_sidecar_child_input_content(completion, 4).sha256
        drifted = (
            root
            / "child-inputs"
            / "sha256"
            / drift_digest[:2]
            / f"{drift_digest}.json"
        )

        def interleaved(root_value, payload, digest, pid, source, ordinal, ref):
            order.append(ordinal)
            if ordinal == 1:
                # A filesystem change between units is observed by the
                # affected unit's own later read: deleting the fourth
                # unit's content leaf after the first unit passed
                # makes the fourth verification the one fixed
                # conflict — never a positive over the surviving
                # prefix.
                drifted.unlink()
            original(root_value, payload, digest, pid, source, ordinal, ref)

        monkeypatch.setattr(
            publication_seam,
            "_verify_private_sidecar_child_input_publication",
            interleaved,
        )
        with pytest.raises(SidecarChildInputPublicationReadRejection) as excinfo:
            audit_sidecar_prepare_spawn_evidence_full_batch(
                _reader(scene.store),
                "occ-dr-1",
                publication_root=str(root),
            )
        assert str(excinfo.value) == _VERIFICATION_CONFLICT_TEXT
        _clean(excinfo)
        assert order == [1, 2, 3, 4]


def test_the_full_batch_bounds_stay_frozen():
    # The N <= 64 ceiling is the frozen one, single-sourced by the
    # scene reader's child-binding bound and the verifier's own
    # argument fence, and this slice widens no bound.
    assert SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS == 64
    assert SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS == 64
    assert publication_seam._MAX_BATCH_UNITS == 64
    assert SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES == (
        1_048_576
    )


def test_the_full_batch_entry_point_signature_is_frozen():
    signature = inspect.signature(
        composition_module.audit_sidecar_prepare_spawn_evidence_full_batch
    )
    # The e1e2 extension is one separate clearly named entry point
    # taking exactly the existing occurrence selector plus one
    # required explicit root path — no default, so the opt-in is
    # always explicit — and nothing else: no unit ordinal, no
    # expected count, and no caller byte, digest, ref, publication
    # id, binding row, c4c2 completion, prior ``COMMITTED``
    # disposition, or verifier override is ever an audit argument, so
    # none of them can become verification authority or yield a
    # positive result.
    assert list(signature.parameters) == [
        "port",
        "occurrence_id",
        "publication_root",
    ]
    assert (
        signature.parameters["publication_root"].default
        is inspect.Parameter.empty
    )


def test_the_audit_function_takes_no_expected_count_anchor():
    signature = inspect.signature(
        composition_module.audit_sidecar_prepare_spawn_evidence
    )
    # The e1e1 extension adds exactly the two opt-in selector
    # parameters — one explicit root path and one exact built-in
    # positive integer unit ordinal, both defaulting to the no-selector
    # behavior — and nothing else: no expected count is ever an
    # anchor, and no caller byte, digest, ref, publication id, binding
    # row, c4c2 completion, prior ``COMMITTED`` disposition, or
    # verifier override is ever an audit argument, so none of them can
    # become verification authority or yield a positive result.
    assert list(signature.parameters) == [
        "port",
        "occurrence_id",
        "publication_root",
        "selected_unit_ordinal",
    ]
    assert signature.parameters["publication_root"].default is None
    assert signature.parameters["selected_unit_ordinal"].default is None


def _imported_modules(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_the_new_modules_import_only_allowed_dependencies():
    application_path = (
        REPO_ROOT / "trader" / "application" / "sidecar_prepare_spawn_audit.py"
    )
    assert _imported_modules(application_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "types",
        "typing",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.serialization",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_child_input_content_root_store",
        "trader.persistence.sidecar_child_input_publication_read",
        "trader.persistence.sidecar_child_input_staging_store",
        "trader.persistence.sidecar_child_registration_store",
        "trader.persistence.sidecar_prepare_spawn_audit_read",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_chain_proof",
        "trader.application.sidecar_child_input_content",
        "trader.application.sidecar_child_job_spec",
        "trader.application.sidecar_spawn_intent",
        "trader.application.sidecar_spawn_effect_proof",
        "trader.application.sidecar_spawn_terminal_inventory",
    }
    # The d4c1 policy module keeps its frozen no-package-load clause:
    # its matrix and twelve-hour boundary rule are restated in the
    # composition, never imported, and importing the application
    # package still never loads the policy module.
    composition_source = application_path.read_text(encoding="utf-8")
    assert "sidecar_child_envelope_policy" not in composition_source
    for banned in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "import os",
        "open(",
        "datetime.now",
    ):
        assert banned not in composition_source, banned
    read_path = (
        REPO_ROOT
        / "trader"
        / "persistence"
        / "sidecar_prepare_spawn_audit_read.py"
    )
    assert _imported_modules(read_path) == {
        "__future__",
        "dataclasses",
        "datetime",
        "sqlite3",
        "trader.jobs",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.job_repository",
        "trader.persistence.schema",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_prepare_manifest",
        "trader.persistence.sidecar_repository",
        "trader.persistence.sidecar_spawn_attempt_request",
        "trader.persistence.sidecar_spawn_provider_outcome",
        "trader.persistence.sidecar_spawn_provider_reconciliation",
    }


def test_no_production_module_imports_the_new_modules():
    application_dir = REPO_ROOT / "trader" / "application"
    persistence_dir = REPO_ROOT / "trader" / "persistence"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if path.parent == application_dir:
            continue
        if path.parent == persistence_dir and path.name in (
            # The sanctioned persistence import sites: the store
            # factory, the package read-handoff re-export, and the
            # repository's own extracted-validator home — plus, from
            # V3-06U, the one narrow dedicated read-only opener that
            # constructs exactly this repository over an explicit
            # already-existing store file after its writers exited.
            "store.py",
            "__init__.py",
            "sidecar_repository.py",
            "sidecar_prepare_spawn_audit_read.py",
            "sidecar_prepare_spawn_audit_read_open.py",
        ):
            continue
        assert "sidecar_prepare_spawn_audit" not in source, path
        if path.name != "sidecar_prepare_spawn_audit_read.py":
            assert "sidecar_prepare_spawn_audit_read" not in source, path


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SidecarPrepareSpawnAuditPort",
        "SidecarPrepareSpawnAuditObservation",
        "SidecarPrepareSpawnAuditClassification",
        "audit_sidecar_prepare_spawn_evidence",
        "audit_sidecar_prepare_spawn_evidence_full_batch",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SIDECAR_PREPARE_SPAWN_AUDIT_EVENT_PROOF_BUDGET",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MANIFEST_PAYLOAD_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS",
        "SIDECAR_PREPARE_SPAWN_AUDIT_SPAWN_UNIT_AGGREGATE_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_ATTEMPTS",
        "SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_ATTEMPT_AGGREGATE_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_OUTCOMES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_OUTCOME_AGGREGATE_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_PROVIDER_RECONCILIATIONS",
        "SIDECAR_PREPARE_SPAWN_AUDIT_PROVIDER_RECONCILIATION_AGGREGATE_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_BINDINGS",
        "SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_PAYLOAD_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_BINDING_AGGREGATE_MAX_BYTES",
        "SIDECAR_PREPARE_SPAWN_AUDIT_CHILD_EVENT_PROOF_BUDGET",
        "SIDECAR_PREPARE_SPAWN_AUDIT_MAX_CHILD_EVENT_ROWS",
        "SidecarPrepareSpawnAuditChildScene",
        "SidecarPrepareSpawnAuditScene",
        "SidecarPrepareSpawnAuditReadCorruption",
        "SidecarPrepareSpawnAuditReadRejection",
        "SidecarPrepareSpawnAuditReadUnavailable",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    assert application.audit_sidecar_prepare_spawn_evidence is (
        composition_module.audit_sidecar_prepare_spawn_evidence
    )
    assert application.audit_sidecar_prepare_spawn_evidence_full_batch is (
        composition_module.audit_sidecar_prepare_spawn_evidence_full_batch
    )
    assert persistence.SidecarPrepareSpawnAuditScene is (
        read_module.SidecarPrepareSpawnAuditScene
    )
    # No writer, registration, replay, alert, or authority surface is
    # added.
    for later_surface in (
        "WriteSidecarPrepareSpawnAuditScene",
        "RepairSidecarPrepareSpawnAuditScene",
        "AlertSidecarPrepareSpawnAudit",
        "DispatchSidecarPrepareSpawnAudit",
        "ApproveSidecarPrepareSpawnAudit",
    ):
        assert not hasattr(application, later_surface), later_surface


def test_modules_declare_no_loop_retry_or_clock():
    for module in (read_module, composition_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            assert not isinstance(node, (ast.While, ast.AsyncFor)), node
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "sleep", node.func.id
        assert "datetime.now" not in source
        assert "utcnow" not in source


def test_the_protocol_type_is_exported_and_narrow():
    assert [
        name
        for name in vars(composition_module.SidecarPrepareSpawnAuditPort)
        if not name.startswith("_")
    ] == ["read_durable_prepare_spawn_audit_scene"]


def test_the_store_factory_exposes_the_read_repository_only(tmp_path):
    with _IntentOnlyScene(tmp_path, "surface.db") as scene:
        store = scene.store
        public = [name for name in vars(type(store)) if not name.startswith("_")]
        assert "prepare_spawn_audit_read_repository" in public
        for banned in (
            "prepare_spawn_audit_write_repository",
            "prepare_spawn_audit_repair_repository",
        ):
            assert banned not in public
        # The lookup writes nothing: the durable tables are unchanged.
        assert store.conn.execute(
            f"SELECT COUNT(*) FROM {CHECKPOINT_TABLE}"
        ).fetchone()[0] == 1
