"""V3-04V3d3b pure child-binding evidence codec and validation.

One isolated pure application module over the frozen contract
``docs/architecture/2026-10-13-v3-04v3d3b-child-binding-evidence-codec-plan.md``:
it defines the canonical bytes and the strict structural validation of
the four BLOB/digest pairs reserved by the d3a schema —
``source_payload``/``source_payload_sha256``,
``child_input_payload``/``child_input_payload_sha256``,
``child_job_snapshot``/``child_job_fingerprint``, and
``envelope_payload``/``envelope_fingerprint`` — and nothing else. It
consumes one genuine committed V3-04V3c4c2
``SidecarSpawnCompletionResult`` through the existing c4c2
module-private genuine-result handoff invoked via the unchanged c4d1
projector, but it creates no child ``DomainJob`` of its own volition,
no binding row, no durable resolver, no repository transaction, no
runtime action, and no write authority: every function is pure and
performs zero port calls and zero IO.

A validated detached value says only that its supplied bytes and fields
are internally consistent with that genuine source at validation time.
It says nothing about current durable parent head, claim, job rows,
authorized policy, admission, or batch commit, and it is never a
registration or replay verdict. No caller-provided override can acquire
authority from this codec: the source entry reprojects the complete
c4d1 specification set from the genuine completion and the detached
row validator compares every supplied byte and field against that
reprojection, so a copied, subset, rehashed, or cross-wired value
returns ``None`` — conflict or corruption, never success. Every
encoder argument is completely constructor-rechecked before any byte
is derived — a re-run of the frozen spec, snapshot, identity, and
error constructors with exact nested classes — and the detached rows
boundary accepts only exact ``list``/``tuple`` containers of exact
``dict`` rows, cardinality-fenced before materialization and
key-bounded before any key-set comparison, so hostile container
protocols, unbounded iteration, and reflectively invalid nested
values all fail closed as fixed value-free suppressed errors or
``None`` without ever traversing one extra row.

Canonical bytes are exact UTF-8 JSON with explicit distinct
domain/version markers, sorted keys, compact separators,
``ensure_ascii=False``, ``allow_nan=False``, no BOM, no duplicate
object keys, no unpaired surrogates, no trailing or insignificant
bytes, and exact byte-for-byte re-encoding after strict decode.
Decoding rejects bool-as-int, float-as-int, unknown or missing keys,
malformed Unicode, NaN or infinities, oversized or unbounded
structure, and invalid exact-class nested values. Every rejection is
fixed value-free text with suppressed exception chaining: no handle,
input content, token, path, digest, or hostile exception text is ever
rendered. Accepted handles are opaque provider correlation values
inside the evidence bytes, never successful execution evidence.

The ``child_input_payload`` carries the accepted external handle as a
named scalar inside its bytes — never only in adjacent row metadata —
plus the complete source correlation and the exact unit with its
ordered output expectations needed for later materialization; its
canonical SHA-256 is the ``child_input_hash`` of this byte-backed
contract. ``child_input_ref`` stays an opaque nonempty candidate
reference whose exact agreement among row, snapshot, and envelope is
checked but whose policy or location is neither invented nor
dereferenced. The ``child_job_snapshot`` payload decodes and
reconstructs one exact valid initial V3-02 ``DomainJob`` — the c4d1
projected child identity, ``SCHEDULED``, ``attempt_count = 0``,
positive ``max_attempts``, exact UTC instants, and no
lease/start/completion/output/error/runtime evidence — as a pure
value; the codec chooses no times and no attempt counts. The
``envelope_payload`` is a canonical decision-record shape carrying an
explicit policy contract marker/version, the full snapshot object, the
chosen scheduling scalars, and the exact correlation; this slice
recognizes no policy marker as authorized, and any caller-chosen
marker or coherent times/attempts are only untrusted bytes that can
never produce a job or policy authority here. ``binding_id``
derivation, ``registered_at`` writer time, and replay meaning stay
deferred: the detached validator checks their basic shape only when
present and never derives authority from them.

The module imports only the standard library, the public pure c4d1
spec value and projector, the public pure c4c2 committed result with
its existing private validation-only handoff, and the public pure
V3-02 job snapshot and error-taxonomy values. It must not be imported
by any persistence, scheduler, Agent, Product Control, CLI, V2, or
trading module.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NoReturn

from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpec,
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
    _validate_genuine_spawn_completion_result,
)
from trader.application.sidecar_spawn_intent import SidecarSpawnUnitDescriptor
from trader.jobs import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointRecord,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH
from trader.jobs.errors import ErrorClass, ErrorClassification, ErrorScope

#: The frozen contract version of this evidence codec and of every
#: canonical payload it defines.
SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION = 1

#: Domain-separation marker of the canonical whole-batch source payload.
SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA = (
    "v3.daily-review-sidecar.child-binding.source-payload.v1"
)

#: Domain-separation marker of the canonical per-unit child input payload.
SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA = (
    "v3.daily-review-sidecar.child-binding.child-input-payload.v1"
)

#: Domain-separation marker of the canonical initial child job snapshot.
SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA = (
    "v3.daily-review-sidecar.child-binding.child-job-snapshot.v1"
)

#: Domain-separation marker of the canonical envelope decision record.
SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA = (
    "v3.daily-review-sidecar.child-binding.envelope-payload.v1"
)

#: The one d3a schema generation this codec structurally recognizes.
SIDECAR_CHILD_BINDING_SCHEMA_VERSION = 1

#: Upper bound of any accepted canonical payload in bytes; a larger
#: supplied BLOB is oversized untrusted structure, never evidence.
SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES = 1_048_576

#: Upper bound of decoded JSON nesting depth in any accepted payload.
SIDECAR_CHILD_BINDING_MAX_JSON_DEPTH = 12

#: Upper bound of decoded JSON value nodes in any accepted payload.
SIDECAR_CHILD_BINDING_MAX_JSON_NODES = 50_000

#: The fixed checkpoint sequence of the bound SPAWN completion.
_SPAWN_COMPLETION_SEQUENCE = 4

#: The fixed maximum cardinality of one descriptor unit batch.
_MAX_BATCH_UNITS = 64

_NOT_GENUINE_COMPLETION_TEXT = (
    "the child binding evidence source entry requires one genuine "
    "committed spawn completion result minted by the completion service "
    "over proven durable facts"
)

_NOT_PROJECTABLE_TEXT = (
    "only a nonempty all-accepted inventory carrying its complete "
    "sequence-4 spawn completion checkpoint projects to child binding "
    "source evidence"
)

_ROWS_ARGUMENT_TEXT = (
    "validate_sidecar_child_binding_evidence_rows requires one exact "
    "list or tuple of exact dict row-like values bounded by the "
    "projected batch cardinality"
)

_CANONICAL_ENCODING_TEXT = (
    "the canonical child binding payload must encode as fixed UTF-8 "
    "canonical JSON; no evidence value is derived and no value is "
    "rendered"
)

_ENVELOPE_ARGUMENT_TEXT = (
    "the canonical envelope decision record requires an exact child "
    "job specification, an exact initial DomainJob snapshot, bounded "
    "non-empty policy contract text, a positive policy contract "
    "version, and the child input payload digest"
)

_SNAPSHOT_ARGUMENT_TEXT = (
    "the canonical child job snapshot requires one exact DomainJob "
    "value whose complete strict shape and exact nested classes hold; "
    "no authority is granted over it"
)

_SPEC_ARGUMENT_TEXT = (
    "the canonical child binding payload requires one exact "
    "SidecarChildJobSpec value whose complete constructor invariants "
    "hold; a copied self-consistent specification stays pure data "
    "proving nothing about the durable source"
)


class SidecarChildBindingEvidenceRejection(Exception):
    """One typed fixed-secret-safe fail-closed codec failure.

    The fixed message text names only the failure category — a source
    that is not the one genuine committed completion, an unprojectable
    inventory, or a malformed codec argument. No rejected value,
    handle, id, fingerprint, payload, policy marker, or source
    exception text is ever echoed, and ``from None`` at every raise
    site suppresses exception chaining.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildBindingCanonicalPayload:
    """One immutable canonical payload value: exact bytes plus digest.

    Pure data with zero authority: construction proves only that the
    digest is the lowercase SHA-256 of exactly these nonempty bounded
    bytes. The four d3a pairs map onto it as
    ``source_payload``/``source_payload_sha256``,
    ``child_input_payload``/``child_input_payload_sha256``,
    ``child_job_snapshot``/``child_job_fingerprint``, and
    ``envelope_payload``/``envelope_fingerprint``. A constructed value
    proves nothing about any durable row or authorized decision.
    """

    payload: bytes
    sha256: str

    _REPR_TEXT = "<canonical sidecar child binding payload>"

    def __post_init__(self) -> None:
        if (
            type(self.payload) is not bytes
            or not self.payload
            or len(self.payload) > SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES
        ):
            raise ValueError("payload must be non-empty bounded exact bytes") from None
        if not _is_hex64(self.sha256):
            raise ValueError("sha256 must be a lowercase SHA-256 hex digest") from None
        if hashlib.sha256(self.payload).hexdigest() != self.sha256:
            raise ValueError(
                "sha256 must be the digest of the exact payload bytes"
            ) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildBindingRowStructure:
    """One per-unit plain structural fact of a validated row.

    Only structural scalars already carried by the supplied untrusted
    evidence: the unit correlation, the agreed opaque input reference
    and input digest, the agreed scheduling scalars, and the untrusted
    policy contract marker/version. No ``DomainJob``, capability,
    lease, claim, or write surface is ever carried, so a validated row
    still produces no job and no policy authority.
    """

    unit_ordinal: int
    unit_id: str
    spec_id: str
    child_job_id: str
    child_input_ref: str
    child_input_hash: str
    child_max_attempts: int
    child_created_at: str
    child_scheduled_at: str
    child_deadline_at: str
    policy_contract: str
    policy_contract_version: int

    _REPR_TEXT = "<validated sidecar child binding row structure>"

    def __post_init__(self) -> None:
        if type(self.unit_ordinal) is not int or not (
            1 <= self.unit_ordinal <= _MAX_BATCH_UNITS
        ):
            raise ValueError("unit_ordinal must be a bounded integer") from None
        for name in ("unit_id", "spec_id", "child_job_id", "child_input_ref"):
            if not _is_bounded_text(getattr(self, name)):
                raise ValueError(f"{name} must be bounded non-empty text") from None
        if not _is_hex64(self.child_input_hash):
            raise ValueError("child_input_hash must be a digest") from None
        if type(self.child_max_attempts) is not int or self.child_max_attempts < 1:
            raise ValueError("child_max_attempts must be positive") from None
        for name in (
            "child_created_at",
            "child_scheduled_at",
            "child_deadline_at",
        ):
            if not _is_bounded_text(getattr(self, name)):
                raise ValueError(f"{name} must be bounded non-empty text") from None
        if not _is_bounded_text(self.policy_contract):
            raise ValueError("policy_contract must be bounded non-empty text") from None
        if (
            type(self.policy_contract_version) is not int
            or self.policy_contract_version < 1
        ):
            raise ValueError(
                "policy_contract_version must be a positive integer"
            ) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildBindingEvidenceStructure:
    """The plain structural result of one validated complete batch.

    States only what the supplied untrusted rows structurally carry
    against the genuine reprojection: the codec contract version, the
    occurrence, the batch cardinality, and one per-unit row structure
    in canonical ordinal order. It is never a registration, replay,
    admission, or authorization verdict; any future writer or read
    resolver must independently reprove the durable chains under its
    own transaction.
    """

    codec_contract_version: int
    occurrence_id: str
    batch_unit_count: int
    rows: tuple[SidecarChildBindingRowStructure, ...]

    _REPR_TEXT = "<validated sidecar child binding evidence structure>"

    def __post_init__(self) -> None:
        if (
            type(self.codec_contract_version) is not int
            or self.codec_contract_version
            != SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
        ):
            raise ValueError(
                "codec_contract_version must be the exact codec version"
            ) from None
        if not _is_bounded_text(self.occurrence_id):
            raise ValueError("occurrence_id must be bounded non-empty text") from None
        if (
            type(self.batch_unit_count) is not int
            or not 1 <= self.batch_unit_count <= _MAX_BATCH_UNITS
        ):
            raise ValueError("batch_unit_count must be a bounded integer") from None
        if type(self.rows) is not tuple or len(self.rows) != self.batch_unit_count:
            raise ValueError(
                "rows must be one structure per batch unit in ordinal order"
            ) from None
        for row in self.rows:
            if type(row) is not SidecarChildBindingRowStructure:
                raise ValueError(
                    "rows must be one structure per batch unit in ordinal order"
                ) from None
        # Every nested row's own frozen invariants are re-run inside one
        # normalizing boundary before any field is read, so an
        # exact-class-but-uninitialized or reflectively invalid nested
        # value rejects as this one fixed value-free error instead of a
        # raw attribute failure.
        try:
            for row in self.rows:
                SidecarChildBindingRowStructure.__post_init__(row)
            ordinals = tuple(row.unit_ordinal for row in self.rows)
        except Exception:
            raise ValueError(
                "rows must be one structure per batch unit in ordinal order"
            ) from None
        if ordinals != tuple(range(1, self.batch_unit_count + 1)):
            raise ValueError(
                "rows must be one structure per batch unit in ordinal order"
            ) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the canonical byte profile -------------------------------------------------------


def _canonical_dumps(payload: object) -> str:
    """The one canonical JSON text profile of this codec.

    Sorted keys, compact separators, non-escaped Unicode, and no NaN or
    infinities — the established c4-family profile. Any encoding
    failure — for example an unpaired Unicode surrogate — has no
    canonical text, and the raw encoder error never travels.
    """

    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except Exception:
        _reject(_CANONICAL_ENCODING_TEXT)


def _canonical_bytes(payload: object) -> bytes:
    """The exact fixed UTF-8 bytes of one canonical payload."""

    try:
        return _canonical_dumps(payload).encode("utf-8")
    except Exception:
        _reject(_CANONICAL_ENCODING_TEXT)


def _reject_duplicate_object_keys(pairs: list[tuple[str, object]]) -> dict:
    """``json.loads`` hook refusing duplicate object keys."""

    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object key") from None
        result[key] = value
    return result


def _reject_json_constant(name: str) -> None:
    """``json.loads`` hook refusing NaN and the two infinities."""

    raise ValueError(name) from None


def _within_structure_bounds(value: object, depth: int, counter: list) -> bool:
    """Bound one decoded structure's depth and node count."""

    counter[0] += 1
    if counter[0] > SIDECAR_CHILD_BINDING_MAX_JSON_NODES:
        return False
    if depth > SIDECAR_CHILD_BINDING_MAX_JSON_DEPTH:
        return False
    if type(value) is dict:
        return all(
            _within_structure_bounds(item, depth + 1, counter)
            for item in value.values()
        )
    if type(value) is list:
        return all(_within_structure_bounds(item, depth + 1, counter) for item in value)
    return True


def _decode_canonical_object(blob: object) -> dict | None:
    """Strictly decode one canonical payload, or ``None``.

    Every noncanonical aspect of untrusted bytes rejects to ``None``:
    wrong or empty or oversized type, BOM, malformed UTF-8, unpaired
    surrogates, duplicate object keys, NaN or infinities, leading or
    trailing or insignificant whitespace, any non-sorted or spaced or
    escaped-differently re-encoding, oversized or unbounded structure,
    and a non-object root. The result — when not ``None`` — is the
    exact decoded object of byte-canonical input.
    """

    if (
        type(blob) is not bytes
        or not blob
        or len(blob) > SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES
    ):
        return None
    if blob.startswith(b"\xef\xbb\xbf"):
        return None
    try:
        text = blob.decode("utf-8")
        decoded = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_object_keys,
            parse_constant=_reject_json_constant,
        )
    except Exception:
        return None
    if type(decoded) is not dict:
        return None
    counter = [0]
    if not _within_structure_bounds(decoded, 1, counter):
        return None
    try:
        if _canonical_bytes(decoded) != blob:
            return None
    except Exception:
        return None
    return decoded


# -- shared canonical payload builders -------------------------------------------------


def _identity_payload(identity: JobIdentity) -> dict:
    """The complete canonical payload of one job identity."""

    return {
        "job_id": identity.job_id,
        "job_type": identity.job_type,
        "subject_type": identity.subject_type.value,
        "subject_id": identity.subject_id,
        "idempotency_key": identity.idempotency_key,
    }


def _checkpoint_payload(record: SidecarCheckpointRecord) -> dict:
    """The complete canonical payload of the bound checkpoint record.

    Mirrors the c4d1 coverage: every semantic field — both keys, the
    authorized attempt, the occurrence time, the complete evidence
    tuple, the predecessor pair, the semantic fingerprint and derived
    id — plus the store-observed ``recorded_at``.
    """

    return {
        "checkpoint_id": record.checkpoint_id,
        "schema_version": record.schema_version,
        "occurrence_id": record.occurrence_id,
        "parent_job_id": record.parent_job_id,
        "sequence": record.sequence,
        "phase": record.phase.value,
        "kind": record.kind.value,
        "idempotency_key": record.idempotency_key,
        "operation_key": record.operation_key,
        "semantic_fingerprint": record.semantic_fingerprint,
        "authorized_attempt_count": record.authorized_attempt_count,
        "occurred_at": record.occurred_at.isoformat(),
        "recorded_at": record.recorded_at.isoformat(),
        "predecessor_checkpoint_id": record.predecessor_checkpoint_id,
        "predecessor_fingerprint": record.predecessor_fingerprint,
        "evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in record.evidence
        ],
    }


def _unit_payload(unit: SidecarSpawnUnitDescriptor) -> dict:
    """The complete canonical payload of one bound c4a unit."""

    return {
        "ordinal": unit.ordinal,
        "work_item_ordinal": unit.work_item_ordinal,
        "task_ordinal": unit.task_ordinal,
        "work_item_id": unit.work_item_id,
        "work_item_semantic_sha256": unit.work_item_semantic_sha256,
        "task_id": unit.task_id,
        "task_spec_sha256": unit.task_spec_sha256,
        "route_id": unit.route_id,
        "route_fingerprint": unit.route_fingerprint,
        "blind_packet_id": unit.blind_packet_id,
        "blind_packet_sha256": unit.blind_packet_sha256,
        "outputs": [
            {
                "output_id": output.output_id,
                "output_contract": output.output_contract,
                "output_schema_sha256": output.output_schema_sha256,
            }
            for output in unit.outputs
        ],
        "unit_fingerprint": unit.unit_fingerprint,
        "unit_id": unit.unit_id,
    }


def _descriptor_summary(spec: SidecarChildJobSpec) -> dict:
    return {
        "descriptor_contract_version": spec.descriptor_contract_version,
        "descriptor_id": spec.descriptor_id,
        "descriptor_fingerprint": spec.descriptor_fingerprint,
    }


def _inventory_summary(spec: SidecarChildJobSpec) -> dict:
    return {
        "inventory_contract_version": spec.inventory_contract_version,
        "inventory_id": spec.inventory_id,
        "inventory_fingerprint": spec.inventory_fingerprint,
    }


def _proof_summary(spec: SidecarChildJobSpec) -> dict:
    return {"proof_id": spec.proof_id, "proof_fingerprint": spec.proof_fingerprint}


def _spec_summary(spec: SidecarChildJobSpec) -> dict:
    """The complete canonical c4d1 spec correlation of one unit."""

    return {
        "spec_contract_version": spec.spec_contract_version,
        "spec_id": spec.spec_id,
        "spec_fingerprint": spec.spec_fingerprint,
        "job_identity": _identity_payload(spec.job_identity),
    }


def _snapshot_object(job: DomainJob) -> dict:
    """The complete canonical initial snapshot object of one ``DomainJob``.

    Every V3-02 field participates — identity, status, the scheduling
    and attempt envelope, the input evidence, and each optional
    lease/output/error/runtime/lifecycle field as an explicit value or
    explicit null — so the bytes are the complete snapshot, never a
    summary.
    """

    error = job.error_classification
    return {
        "$schema": SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
        "codec_contract_version": SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION,
        "identity": _identity_payload(job.identity),
        "status": job.status.value,
        "scheduled_at": job.scheduled_at.isoformat(),
        "deadline_at": job.deadline_at.isoformat(),
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "input_ref": job.input_ref,
        "input_hash": job.input_hash,
        "created_at": job.created_at.isoformat(),
        "lease_owner": job.lease_owner,
        "claim_token": job.claim_token,
        "lease_until": (
            job.lease_until.isoformat() if job.lease_until is not None else None
        ),
        "output_ref": job.output_ref,
        "output_hash": job.output_hash,
        "error_classification": (
            None
            if error is None
            else {
                "error_class": error.error_class.value,
                "error_scope": error.error_scope.value,
            }
        ),
        "runtime_ref": job.runtime_ref,
        "started_at": (
            job.started_at.isoformat() if job.started_at is not None else None
        ),
        "completed_at": (
            job.completed_at.isoformat() if job.completed_at is not None else None
        ),
    }


# -- the genuine source projection -----------------------------------------------------


def _project_specs(
    completion: SidecarSpawnCompletionResult,
) -> tuple[SidecarChildJobSpec, ...]:
    """Reproject the complete spec set from the one genuine completion.

    Invokes the existing c4c2 module-private genuine-result handoff,
    projects through the unchanged c4d1 projector, requires the
    nonempty all-accepted inventory, and compares the full projection
    against the descriptor's canonical unit set: exactly one spec per
    unit, in one-based ordinal order, each carrying that exact unit.
    Any failure raises the one typed fixed-secret-safe rejection.
    """

    if type(completion) is not SidecarSpawnCompletionResult:
        _reject_entry(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        _validate_genuine_spawn_completion_result(completion)
    except Exception:
        _reject_entry(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        specs = project_sidecar_child_job_specs(completion)
    except Exception:
        _reject_entry(_NOT_PROJECTABLE_TEXT)
    if not specs:
        _reject_entry(_NOT_PROJECTABLE_TEXT)
    units = completion.inventory.spawn_intent_result.descriptor.spawn_units
    if len(specs) != len(units):
        _reject_entry(_NOT_PROJECTABLE_TEXT)
    for index, (spec, unit) in enumerate(zip(specs, units)):
        if unit.ordinal != index + 1 or spec.unit != unit:
            _reject_entry(_NOT_PROJECTABLE_TEXT)
    for spec in specs[1:]:
        if (
            spec.occurrence_id != specs[0].occurrence_id
            or spec.parent_job_identity != specs[0].parent_job_identity
            or spec.parent_job_fingerprint != specs[0].parent_job_fingerprint
            or spec.descriptor_id != specs[0].descriptor_id
            or spec.descriptor_fingerprint != specs[0].descriptor_fingerprint
            or spec.inventory_id != specs[0].inventory_id
            or spec.inventory_fingerprint != specs[0].inventory_fingerprint
            or spec.checkpoint != specs[0].checkpoint
        ):
            _reject_entry(_NOT_PROJECTABLE_TEXT)
    return specs


# -- the four public pure encoders -----------------------------------------------------


def encode_sidecar_child_binding_source_payload(
    completion: SidecarSpawnCompletionResult,
) -> SidecarChildBindingCanonicalPayload:
    """Encode the canonical whole-batch source payload of one genuine
    completion.

    Binds the complete batch once — never a per-row subset: the
    occurrence and immutable parent identity/fingerprint, the
    descriptor and inventory contract identities, the complete ordered
    unit/proof/handle membership with the complete c4d1 spec set, and
    the exact sequence-4 checkpoint record including attempt,
    timestamps, evidence, predecessor, and recorded metadata. Returns
    immutable canonical bytes and their SHA-256 — pure data, never a
    capability or persistence command.
    """

    specs = _project_specs(completion)
    head = specs[0]
    payload = {
        "$schema": SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA,
        "codec_contract_version": SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION,
        "occurrence_id": head.occurrence_id,
        "parent_job_identity": _identity_payload(head.parent_job_identity),
        "parent_job_fingerprint": head.parent_job_fingerprint,
        "spawn_descriptor": _descriptor_summary(head),
        "spawn_inventory": _inventory_summary(head),
        "spawn_completion_checkpoint": _checkpoint_payload(head.checkpoint),
        "units": [
            {
                "unit": _unit_payload(spec.unit),
                "proof": _proof_summary(spec),
                "accepted_external_handle": spec.accepted_external_handle,
                "spec": _spec_summary(spec),
            }
            for spec in specs
        ],
        "batch_unit_count": len(specs),
    }
    return _mint_payload(payload)


def encode_sidecar_child_input_payload(
    spec: SidecarChildJobSpec,
) -> SidecarChildBindingCanonicalPayload:
    """Encode the canonical per-unit immutable child input payload.

    Carries the complete source correlation — occurrence, parent,
    descriptor, inventory, sequence-4 checkpoint, spec — the exact unit
    with its ordered output expectations needed for later
    materialization, the c4b3b proof identity, and the accepted
    external handle embedded as a named scalar inside these bytes. Its
    canonical SHA-256 is the ``child_input_hash`` of this byte-backed
    contract. The specification argument is pure data whose complete
    constructor invariants are rechecked before any byte is derived: a
    directly constructed or copied self-consistent spec encodes freely
    and still proves nothing about any durable source, while a
    reflectively inconsistent one fails closed with the one fixed
    value-free typed rejection.
    """

    if type(spec) is not SidecarChildJobSpec or not _spec_is_encodable(spec):
        _reject_entry(_SPEC_ARGUMENT_TEXT)
    try:
        payload = {
            "$schema": SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA,
            "codec_contract_version": (
                SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
            ),
            "occurrence_id": spec.occurrence_id,
            "parent_job_identity": _identity_payload(spec.parent_job_identity),
            "parent_job_fingerprint": spec.parent_job_fingerprint,
            "spawn_descriptor": _descriptor_summary(spec),
            "spawn_inventory": _inventory_summary(spec),
            "spawn_completion_checkpoint": _checkpoint_payload(spec.checkpoint),
            "spec": _spec_summary(spec),
            "unit": _unit_payload(spec.unit),
            "proof": _proof_summary(spec),
            "accepted_external_handle": spec.accepted_external_handle,
        }
        return _mint_payload(payload)
    except Exception:
        _reject_entry(_SPEC_ARGUMENT_TEXT)


def encode_sidecar_child_job_snapshot(
    job: DomainJob,
) -> SidecarChildBindingCanonicalPayload:
    """Encode one complete ``DomainJob`` value as canonical snapshot
    bytes.

    Pure value encoding of all V3-02 fields including explicit nulls;
    the digest is the d3a ``child_job_fingerprint``. The value's
    complete constructor invariants and exact nested classes are
    rechecked before any byte is derived, so a reflectively invalid
    snapshot — a drifted status, identity, instant, counter, or
    evidence field — fails closed with the one fixed value-free typed
    rejection instead of a raw nested error. Encoding grants no
    authority over the value and creates nothing — the detached
    validator is what demands the exact initial scheduled shape.
    """

    if type(job) is not DomainJob or not _snapshot_is_encodable(job):
        _reject_entry(_SNAPSHOT_ARGUMENT_TEXT)
    try:
        return _mint_payload(_snapshot_object(job))
    except Exception:
        _reject_entry(_SNAPSHOT_ARGUMENT_TEXT)


def encode_sidecar_child_binding_envelope(
    spec: SidecarChildJobSpec,
    snapshot: DomainJob,
    policy_contract: str,
    policy_contract_version: int,
    child_input_payload_sha256: str,
) -> SidecarChildBindingCanonicalPayload:
    """Encode the canonical envelope decision record of one unit.

    The policy contract marker and version are caller-supplied plain
    data — this slice recognizes no marker as authorized, and the
    encoded record is untrusted bytes until a future separately
    reviewed policy module decides which values are allowed before any
    write. The record carries the full initial snapshot object, the
    chosen UTC scheduling scalars, the positive attempt bound, the
    input ref/hash pair, the input-payload digest, and the exact
    occurrence/unit/proof/accepted-handle correlation. Both value
    arguments are completely constructor-rechecked before any byte is
    derived, so reflectively inconsistent nested values fail closed
    with the one fixed value-free typed rejection.
    """

    if type(spec) is not SidecarChildJobSpec or not _spec_is_encodable(spec):
        _reject_entry(_ENVELOPE_ARGUMENT_TEXT)
    if type(snapshot) is not DomainJob or not _snapshot_is_encodable(snapshot):
        _reject_entry(_ENVELOPE_ARGUMENT_TEXT)
    if not _is_bounded_text(policy_contract):
        _reject_entry(_ENVELOPE_ARGUMENT_TEXT)
    if type(policy_contract_version) is not int or policy_contract_version < 1:
        _reject_entry(_ENVELOPE_ARGUMENT_TEXT)
    if not _is_hex64(child_input_payload_sha256):
        _reject_entry(_ENVELOPE_ARGUMENT_TEXT)
    try:
        payload = {
            "$schema": SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA,
            "codec_contract_version": (
                SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
            ),
            "policy_contract": policy_contract,
            "policy_contract_version": policy_contract_version,
            "child_job_snapshot": _snapshot_object(snapshot),
            "child_created_at": snapshot.created_at.isoformat(),
            "child_scheduled_at": snapshot.scheduled_at.isoformat(),
            "child_deadline_at": snapshot.deadline_at.isoformat(),
            "child_max_attempts": snapshot.max_attempts,
            "child_input_ref": snapshot.input_ref,
            "child_input_hash": snapshot.input_hash,
            "child_input_payload_sha256": child_input_payload_sha256,
            "correlation": {
                "occurrence_id": spec.occurrence_id,
                "unit_id": spec.unit.unit_id,
                "unit_ordinal": spec.unit.ordinal,
                "spec_id": spec.spec_id,
                "spec_fingerprint": spec.spec_fingerprint,
                "proof_id": spec.proof_id,
                "proof_fingerprint": spec.proof_fingerprint,
                "accepted_external_handle": spec.accepted_external_handle,
                "child_job_id": spec.job_identity.job_id,
            },
        }
        return _mint_payload(payload)
    except Exception:
        _reject_entry(_ENVELOPE_ARGUMENT_TEXT)


def _spec_is_encodable(spec: SidecarChildJobSpec) -> bool:
    """Recheck one spec's complete constructor invariants.

    Re-runs the frozen ``SidecarChildJobSpec`` constructor over the
    supplied value: exact nested classes (identities, checkpoint,
    unit, ordered outputs, evidence), exact built-in scalars, the
    checkpoint semantic reconstruction, the fixed parent/occurrence
    and prospective job matrices, and every canonical identity
    re-derivation. A reflectively drifted field cannot survive beside
    its carried identities, and any nested hostility normalizes to a
    plain ``False`` — never a raw property or encoding error.
    """

    try:
        SidecarChildJobSpec.__post_init__(spec)
    except Exception:
        return False
    return True


def _snapshot_is_encodable(job: DomainJob) -> bool:
    """Recheck one snapshot's complete strict shape before encoding.

    Requires the exact nested classes ``DomainJob``'s own
    isinstance-based constructor alone cannot distinguish — the exact
    ``JobIdentity``, ``JobStatus``, and ``ErrorClassification``
    classes, exact built-in scalars (including every optional text
    field such as ``output_ref``), and exact ``datetime`` instants —
    then re-runs the frozen ``JobIdentity`` and ``DomainJob``
    constructors (and the error pair's own constructor when present)
    over the supplied value. Every field access, exact-class check,
    and constructor rerun sits inside one normalizing boundary, so an
    exact-class-but-uninitialized value as well as a reflectively
    invalid snapshot normalizes to a plain ``False``, never a raw
    nested error.
    """

    try:
        if (
            type(job.identity) is not JobIdentity
            or type(job.status) is not JobStatus
            or type(job.identity.subject_type) is not JobSubjectType
        ):
            return False
        for name in ("job_id", "job_type", "subject_id", "idempotency_key"):
            if type(getattr(job.identity, name)) is not str:
                return False
        for name in ("input_ref", "input_hash"):
            if type(getattr(job, name)) is not str:
                return False
        for name in (
            "lease_owner",
            "claim_token",
            "output_ref",
            "output_hash",
            "runtime_ref",
        ):
            value = getattr(job, name)
            if value is not None and type(value) is not str:
                return False
        for name in ("attempt_count", "max_attempts"):
            if type(getattr(job, name)) is not int:
                return False
        for name in (
            "scheduled_at",
            "deadline_at",
            "created_at",
            "started_at",
            "completed_at",
            "lease_until",
        ):
            value = getattr(job, name)
            if value is not None and type(value) is not datetime:
                return False
        error = job.error_classification
        if error is not None and type(error) is not ErrorClassification:
            return False
        JobIdentity.__post_init__(job.identity)
        if error is not None:
            ErrorClassification.__post_init__(error)
        DomainJob.__post_init__(job)
    except Exception:
        return False
    return True


def _mint_payload(payload: dict) -> SidecarChildBindingCanonicalPayload:
    """Encode one built payload to its exact bytes and digest."""

    blob = _canonical_bytes(payload)
    return SidecarChildBindingCanonicalPayload(
        payload=blob, sha256=hashlib.sha256(blob).hexdigest()
    )


# -- strict decoding of the untrusted payloads -----------------------------------------


def _decoded_schema_object(blob: object, schema: str) -> dict | None:
    """Decode one canonical payload object and check its marker."""

    decoded = _decode_canonical_object(blob)
    if decoded is None:
        return None
    if decoded.get("$schema") != schema:
        return None
    if (
        decoded.get("codec_contract_version")
        != SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
        or type(decoded.get("codec_contract_version")) is not int
    ):
        return None
    return decoded


def _exact_keys(value: object, keys: tuple[str, ...]) -> bool:
    return type(value) is dict and set(value) == set(keys)


def _decode_iso_utc(text: object) -> datetime | None:
    """Decode one canonical UTC ISO instant, or ``None``.

    Requires exact text of a UTC-aware ``datetime.isoformat`` round
    trip: any naive value, non-zero offset, compact form, ``Z``
    suffix, or non-canonical spelling rejects.
    """

    if type(text) is not str or not text.strip() or len(text) > 32:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except Exception:
        return None
    if type(moment) is not datetime or moment.utcoffset() != timedelta(0):
        return None
    if moment.isoformat() != text:
        return None
    return moment


def _decode_snapshot_object(decoded: object) -> DomainJob | None:
    """Reconstruct one exact ``DomainJob`` from a decoded snapshot.

    Proves the complete V3-02 shape — every field present with its
    exact class, UTC instants in canonical form, the typed status and
    identity, and the optional evidence as explicit values or nulls —
    by reconstructing the frozen value whose constructor rechecks
    every invariant. Any drift returns ``None``.
    """

    if not _exact_keys(
        decoded,
        (
            "$schema",
            "codec_contract_version",
            "identity",
            "status",
            "scheduled_at",
            "deadline_at",
            "attempt_count",
            "max_attempts",
            "input_ref",
            "input_hash",
            "created_at",
            "lease_owner",
            "claim_token",
            "lease_until",
            "output_ref",
            "output_hash",
            "error_classification",
            "runtime_ref",
            "started_at",
            "completed_at",
        ),
    ):
        return None
    if decoded["$schema"] != SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA:
        return None
    identity_fields = decoded["identity"]
    if not _exact_keys(
        identity_fields,
        ("job_id", "job_type", "subject_type", "subject_id", "idempotency_key"),
    ):
        return None
    for name in ("job_id", "job_type", "subject_id", "idempotency_key"):
        if not _is_bounded_text(identity_fields[name]):
            return None
    if type(identity_fields["subject_type"]) is not str:
        return None
    scheduled_at = _decode_iso_utc(decoded["scheduled_at"])
    deadline_at = _decode_iso_utc(decoded["deadline_at"])
    created_at = _decode_iso_utc(decoded["created_at"])
    lease_until = (
        None
        if decoded["lease_until"] is None
        else _decode_iso_utc(decoded["lease_until"])
    )
    started_at = (
        None
        if decoded["started_at"] is None
        else _decode_iso_utc(decoded["started_at"])
    )
    completed_at = (
        None
        if decoded["completed_at"] is None
        else _decode_iso_utc(decoded["completed_at"])
    )
    if (
        scheduled_at is None
        or deadline_at is None
        or created_at is None
        or (decoded["lease_until"] is not None and lease_until is None)
        or (decoded["started_at"] is not None and started_at is None)
        or (decoded["completed_at"] is not None and completed_at is None)
    ):
        return None
    for name in ("attempt_count", "max_attempts"):
        if type(decoded[name]) is not int or decoded[name] < 0:
            return None
    if not _is_bounded_text(decoded["input_ref"]):
        return None
    if not _is_hex64(decoded["input_hash"]):
        return None
    for name in ("lease_owner", "claim_token", "output_ref", "runtime_ref"):
        if decoded[name] is not None and not _is_bounded_text(decoded[name]):
            return None
    if decoded["output_hash"] is not None and not _is_hex64(decoded["output_hash"]):
        return None
    error_fields = decoded["error_classification"]
    if error_fields is None:
        error = None
    elif _exact_keys(error_fields, ("error_class", "error_scope")):
        if (
            type(error_fields["error_class"]) is not str
            or type(error_fields["error_scope"]) is not str
        ):
            return None
        try:
            error = ErrorClassification(
                error_class=ErrorClass(error_fields["error_class"]),
                error_scope=ErrorScope(error_fields["error_scope"]),
            )
        except Exception:
            return None
    else:
        return None
    try:
        return DomainJob(
            identity=JobIdentity(
                job_id=identity_fields["job_id"],
                job_type=identity_fields["job_type"],
                subject_type=_subject_type(identity_fields["subject_type"]),
                subject_id=identity_fields["subject_id"],
                idempotency_key=identity_fields["idempotency_key"],
            ),
            status=_job_status(decoded["status"]),
            scheduled_at=scheduled_at,
            deadline_at=deadline_at,
            attempt_count=decoded["attempt_count"],
            max_attempts=decoded["max_attempts"],
            input_ref=decoded["input_ref"],
            input_hash=decoded["input_hash"],
            created_at=created_at,
            lease_owner=decoded["lease_owner"],
            claim_token=decoded["claim_token"],
            lease_until=lease_until,
            output_ref=decoded["output_ref"],
            output_hash=decoded["output_hash"],
            error_classification=error,
            runtime_ref=decoded["runtime_ref"],
            started_at=started_at,
            completed_at=completed_at,
        )
    except Exception:
        return None


def _subject_type(value: object) -> JobSubjectType | None:
    """Decode one ``JobSubjectType`` member, or ``None``."""

    if type(value) is not str:
        return None
    try:
        return JobSubjectType(value)
    except Exception:
        return None


def _job_status(value: object) -> JobStatus | None:
    """Decode one ``JobStatus`` member, or ``None``."""

    if type(value) is not str:
        return None
    try:
        return JobStatus(value)
    except Exception:
        return None


# -- the one detached structural validator ---------------------------------------------

#: The d3a columns a detached row-like value must carry exactly.
_REQUIRED_ROW_KEYS: frozenset[str] = frozenset(
    {
        "binding_schema_version",
        "occurrence_id",
        "source_checkpoint_id",
        "source_checkpoint_sequence",
        "source_checkpoint_phase",
        "source_checkpoint_kind",
        "source_checkpoint_fingerprint",
        "child_job_id",
        "parent_job_id",
        "parent_job_fingerprint",
        "descriptor_contract_version",
        "descriptor_id",
        "descriptor_fingerprint",
        "inventory_contract_version",
        "inventory_id",
        "inventory_fingerprint",
        "spec_contract_version",
        "spec_id",
        "spec_fingerprint",
        "unit_id",
        "unit_ordinal",
        "unit_fingerprint",
        "proof_id",
        "proof_fingerprint",
        "accepted_external_handle",
        "batch_unit_count",
        "source_payload",
        "source_payload_sha256",
        "envelope_payload",
        "envelope_fingerprint",
        "child_job_snapshot",
        "child_job_fingerprint",
        "child_created_at",
        "child_scheduled_at",
        "child_deadline_at",
        "child_max_attempts",
        "child_input_ref",
        "child_input_hash",
        "child_input_payload",
        "child_input_payload_sha256",
    }
)

#: The deferred writer-time columns whose basic shape is checked only
#: when present; no authority is ever derived from either.
_OPTIONAL_ROW_KEYS: frozenset[str] = frozenset({"binding_id", "registered_at"})

#: The bounded key-count window of one row-like dict: every required
#: column plus at most the two deferred writer-time columns. The fence
#: runs before any key-set iteration or comparison, so an oversized or
#: hostile-keyed dict refuses without unbounded work.
_MIN_ROW_KEY_COUNT = len(_REQUIRED_ROW_KEYS)
_MAX_ROW_KEY_COUNT = len(_REQUIRED_ROW_KEYS) + len(_OPTIONAL_ROW_KEYS)

_ROW_TEXT_KEYS: tuple[str, ...] = (
    "occurrence_id",
    "source_checkpoint_id",
    "child_job_id",
    "parent_job_id",
    "descriptor_id",
    "inventory_id",
    "spec_id",
    "unit_id",
    "proof_id",
    "accepted_external_handle",
    "child_input_ref",
)

_ROW_DIGEST_KEYS: tuple[str, ...] = (
    "source_checkpoint_fingerprint",
    "parent_job_fingerprint",
    "descriptor_fingerprint",
    "inventory_fingerprint",
    "spec_fingerprint",
    "unit_fingerprint",
    "proof_fingerprint",
    "source_payload_sha256",
    "envelope_fingerprint",
    "child_job_fingerprint",
    "child_input_hash",
    "child_input_payload_sha256",
)

_ROW_INT_KEYS: tuple[str, ...] = (
    "binding_schema_version",
    "source_checkpoint_sequence",
    "descriptor_contract_version",
    "inventory_contract_version",
    "spec_contract_version",
    "unit_ordinal",
    "batch_unit_count",
    "child_max_attempts",
)

_ROW_TEXT_ENUM_KEYS: tuple[str, ...] = (
    "source_checkpoint_phase",
    "source_checkpoint_kind",
    "child_created_at",
    "child_scheduled_at",
    "child_deadline_at",
)

_ROW_BLOB_KEYS: tuple[str, ...] = (
    "source_payload",
    "envelope_payload",
    "child_job_snapshot",
    "child_input_payload",
)


def validate_sidecar_child_binding_evidence_rows(
    completion: SidecarSpawnCompletionResult,
    rows: object,
) -> SidecarChildBindingEvidenceStructure | None:
    """Structurally validate one complete detached batch against the
    genuine completion.

    ``rows`` is a complete set of row-like values supplied strictly as
    untrusted data: exactly a ``list`` or ``tuple`` whose every element
    is exactly a ``dict``. The exact-container fence plus the
    batch-cardinality check run before any materialization, so no
    hostile ``Sequence``/``Mapping`` protocol, unbounded iteration, or
    raising ``__getitem__``/``__iter__`` can ever be traversed — a
    malformed container rejects as the one fixed value-free typed
    error and a wrong-cardinality batch returns ``None`` with no row
    touched. The validator reprojects the complete spec set from the
    genuine completion, decodes every BLOB independently under the
    strict canonical profile, checks all four digests, every redundant
    column, exact descriptor-order membership with no duplicate,
    missing, extra, or cross-wired unit/ordinal/job/spec/proof/handle
    correlation, the initial snapshot matrix, and the envelope
    agreement with source, input, snapshot, and row columns. It
    performs zero IO and returns the plain structural result — never a
    registration or replay verdict — or ``None`` for any partial,
    divergent, noncanonical, or tampered set. Structurally coherent
    caller-supplied times, attempts, policy markers, and input
    references acquire no authority here: nothing is created, written,
    claimed, or scheduled.
    """

    specs = _project_specs(completion)
    if type(rows) is not list and type(rows) is not tuple:
        _reject_entry(_ROWS_ARGUMENT_TEXT)
    # The cardinality fence bounds every traversal before any
    # materialization: the projected batch is already at most the
    # 64-unit bound, so a larger supplied container is refused by
    # length alone and none of its rows is ever touched.
    if len(rows) != len(specs):
        return None
    materialized = list(rows)
    for row in materialized:
        if type(row) is not dict:
            _reject_entry(_ROWS_ARGUMENT_TEXT)
    expected_source = encode_sidecar_child_binding_source_payload(completion)
    return _validate_rows_against_specs(specs, expected_source, materialized)


def _validate_rows_against_specs(
    specs: tuple[SidecarChildJobSpec, ...],
    expected_source: SidecarChildBindingCanonicalPayload,
    rows: list[dict],
) -> SidecarChildBindingEvidenceStructure | None:
    """The complete untrusted-data structural comparison."""

    batch_unit_count = len(specs)
    if len(rows) != batch_unit_count:
        return None
    specs_by_ordinal = {spec.unit.ordinal: spec for spec in specs}
    seen_ordinals: set[int] = set()
    structures: list[SidecarChildBindingRowStructure] = []
    for row in rows:
        # The row's own key surface is bounded before any set
        # operation: an exact dict can still carry unbounded or
        # hostile non-text keys, and both refuse here without ever
        # invoking a key's hash or equality.
        if not _MIN_ROW_KEY_COUNT <= len(row) <= _MAX_ROW_KEY_COUNT:
            return None
        for key in row:
            if type(key) is not str:
                return None
        keys = frozenset(row)
        if not _REQUIRED_ROW_KEYS <= keys or not keys <= (
            _REQUIRED_ROW_KEYS | _OPTIONAL_ROW_KEYS
        ):
            return None
        for key in _ROW_TEXT_KEYS:
            if not _is_bounded_text(row[key]):
                return None
        for key in _ROW_DIGEST_KEYS:
            if not _is_hex64(row[key]):
                return None
        for key in _ROW_INT_KEYS:
            if type(row[key]) is not int:
                return None
        for key in _ROW_TEXT_ENUM_KEYS:
            if not _is_bounded_text(row[key]):
                return None
        for key in _ROW_BLOB_KEYS:
            if (
                type(row[key]) is not bytes
                or not row[key]
                or len(row[key]) > SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES
            ):
                return None
        for key in _OPTIONAL_ROW_KEYS:
            if key in keys and not _is_bounded_text(row[key]):
                return None
        if row["binding_schema_version"] != SIDECAR_CHILD_BINDING_SCHEMA_VERSION:
            return None
        if row["batch_unit_count"] != batch_unit_count:
            return None
        ordinal = row["unit_ordinal"]
        if ordinal not in specs_by_ordinal or ordinal in seen_ordinals:
            return None
        seen_ordinals.add(ordinal)
        spec = specs_by_ordinal[ordinal]
        # The whole-batch source evidence: every row's BLOB is decoded
        # independently under the strict canonical profile and must be
        # the one byte-identical genuine re-encoding with its digest.
        if _decode_canonical_object(row["source_payload"]) is None:
            return None
        if row["source_payload"] != expected_source.payload:
            return None
        if row["source_payload_sha256"] != expected_source.sha256:
            return None
        if not _columns_agree_with_spec(row, spec):
            return None
        input_digest = _validated_input_payload(row, spec)
        if input_digest is None:
            return None
        snapshot = _validated_snapshot(row, spec, input_digest)
        if snapshot is None:
            return None
        structure = _validated_envelope(row, spec, snapshot, input_digest)
        if structure is None:
            return None
        structures.append(structure)
    if len(seen_ordinals) != batch_unit_count:
        return None
    try:
        return SidecarChildBindingEvidenceStructure(
            codec_contract_version=(
                SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
            ),
            occurrence_id=specs[0].occurrence_id,
            batch_unit_count=batch_unit_count,
            rows=tuple(sorted(structures, key=lambda item: item.unit_ordinal)),
        )
    except Exception:
        return None


def _columns_agree_with_spec(row: dict, spec: SidecarChildJobSpec) -> bool:
    """Prove every redundant d3a column against the reprojected spec."""

    checkpoint = spec.checkpoint
    expected: dict[str, object] = {
        "occurrence_id": spec.occurrence_id,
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
    }
    for key, value in expected.items():
        if row[key] != value:
            return False
    return (
        checkpoint.sequence == _SPAWN_COMPLETION_SEQUENCE
        and spec.unit.ordinal == row["unit_ordinal"]
    )


def _validated_input_payload(row: dict, spec: SidecarChildJobSpec) -> str | None:
    """Decode and prove the per-unit input BLOB and its digest fence."""

    blob = row["child_input_payload"]
    digest = hashlib.sha256(blob).hexdigest()
    if row["child_input_payload_sha256"] != digest:
        return None
    if row["child_input_hash"] != digest:
        return None
    decoded = _decoded_schema_object(
        blob, SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA
    )
    if decoded is None:
        return None
    expected = encode_sidecar_child_input_payload(spec)
    if blob != expected.payload or digest != expected.sha256:
        return None
    # The accepted handle is embedded as a named scalar inside these
    # bytes; byte equality with the genuine re-encoding proves it, and
    # the explicit field check keeps the contract legible.
    if decoded.get("accepted_external_handle") != spec.accepted_external_handle:
        return None
    return digest


def _validated_snapshot(
    row: dict, spec: SidecarChildJobSpec, input_digest: str
) -> DomainJob | None:
    """Decode, reconstruct, and prove the initial snapshot matrix."""

    blob = row["child_job_snapshot"]
    digest = hashlib.sha256(blob).hexdigest()
    if row["child_job_fingerprint"] != digest:
        return None
    decoded = _decoded_schema_object(
        blob, SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA
    )
    if decoded is None:
        return None
    job = _decode_snapshot_object(decoded)
    if job is None:
        return None
    if (
        job.status is not JobStatus.SCHEDULED
        or job.attempt_count != 0
        or job.max_attempts < 1
        or job.identity != spec.job_identity
        or job.input_hash != input_digest
        or job.lease_owner is not None
        or job.claim_token is not None
        or job.lease_until is not None
        or job.started_at is not None
        or job.completed_at is not None
        or job.output_ref is not None
        or job.output_hash is not None
        or job.error_classification is not None
        or job.runtime_ref is not None
    ):
        return None
    if job.input_ref != row["child_input_ref"]:
        return None
    if job.max_attempts != row["child_max_attempts"]:
        return None
    if (
        row["child_created_at"] != job.created_at.isoformat()
        or row["child_scheduled_at"] != job.scheduled_at.isoformat()
        or row["child_deadline_at"] != job.deadline_at.isoformat()
    ):
        return None
    return job


def _validated_envelope(
    row: dict,
    spec: SidecarChildJobSpec,
    snapshot: DomainJob,
    input_digest: str,
) -> SidecarChildBindingRowStructure | None:
    """Decode and prove the envelope decision record agreement."""

    blob = row["envelope_payload"]
    digest = hashlib.sha256(blob).hexdigest()
    if row["envelope_fingerprint"] != digest:
        return None
    decoded = _decoded_schema_object(
        blob, SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA
    )
    if decoded is None:
        return None
    if not _exact_keys(
        decoded,
        (
            "$schema",
            "codec_contract_version",
            "policy_contract",
            "policy_contract_version",
            "child_job_snapshot",
            "child_created_at",
            "child_scheduled_at",
            "child_deadline_at",
            "child_max_attempts",
            "child_input_ref",
            "child_input_hash",
            "child_input_payload_sha256",
            "correlation",
        ),
    ):
        return None
    # The policy marker stays untrusted shape-only text: no marker is
    # recognized, authorized, or dereferenced by this codec.
    if not _is_bounded_text(decoded["policy_contract"]):
        return None
    if (
        type(decoded["policy_contract_version"]) is not int
        or decoded["policy_contract_version"] < 1
    ):
        return None
    if decoded["child_job_snapshot"] != _snapshot_object(snapshot):
        return None
    if (
        decoded["child_created_at"] != snapshot.created_at.isoformat()
        or decoded["child_scheduled_at"] != snapshot.scheduled_at.isoformat()
        or decoded["child_deadline_at"] != snapshot.deadline_at.isoformat()
        or decoded["child_max_attempts"] != snapshot.max_attempts
        or decoded["child_input_ref"] != snapshot.input_ref
        or decoded["child_input_hash"] != snapshot.input_hash
        or decoded["child_input_payload_sha256"] != input_digest
    ):
        return None
    if decoded["child_input_payload_sha256"] != row["child_input_payload_sha256"]:
        return None
    correlation = decoded["correlation"]
    if not _exact_keys(
        correlation,
        (
            "occurrence_id",
            "unit_id",
            "unit_ordinal",
            "spec_id",
            "spec_fingerprint",
            "proof_id",
            "proof_fingerprint",
            "accepted_external_handle",
            "child_job_id",
        ),
    ):
        return None
    if correlation != {
        "occurrence_id": spec.occurrence_id,
        "unit_id": spec.unit.unit_id,
        "unit_ordinal": spec.unit.ordinal,
        "spec_id": spec.spec_id,
        "spec_fingerprint": spec.spec_fingerprint,
        "proof_id": spec.proof_id,
        "proof_fingerprint": spec.proof_fingerprint,
        "accepted_external_handle": spec.accepted_external_handle,
        "child_job_id": spec.job_identity.job_id,
    }:
        return None
    return SidecarChildBindingRowStructure(
        unit_ordinal=spec.unit.ordinal,
        unit_id=spec.unit.unit_id,
        spec_id=spec.spec_id,
        child_job_id=spec.job_identity.job_id,
        child_input_ref=snapshot.input_ref,
        child_input_hash=snapshot.input_hash,
        child_max_attempts=snapshot.max_attempts,
        child_created_at=snapshot.created_at.isoformat(),
        child_scheduled_at=snapshot.scheduled_at.isoformat(),
        child_deadline_at=snapshot.deadline_at.isoformat(),
        policy_contract=decoded["policy_contract"],
        policy_contract_version=decoded["policy_contract_version"],
    )


# -- shared fixed helpers --------------------------------------------------------------


def _is_hex64(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _is_bounded_text(value: object) -> bool:
    return (
        type(value) is str
        and bool(value.strip())
        and len(value) <= SIDECAR_IDENTIFIER_MAX_LENGTH
    )


def _reject_entry(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe codec rejection."""

    raise SidecarChildBindingEvidenceRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None
