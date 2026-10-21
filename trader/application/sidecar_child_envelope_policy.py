"""V3-04V3d4c1 source-bound child-envelope policy.

One isolated pure application policy over the frozen contract
``docs/architecture/2026-10-21-v3-04v3d4c1-child-envelope-policy-plan.md``:
``derive_sidecar_child_envelope_policy(completion, parent_job)``
consumes exactly one genuine original or reconciled V3-04V3c4c2
``COMMITTED`` completion — revalidated through the unchanged c4c2
module-private genuine-result handoff invoked via the unchanged c4d1
projector — plus the exact durable daily-review sidecar parent
``DomainJob`` of that completion's occurrence, and derives one
immutable candidate envelope per canonical descriptor unit, in the
descriptor's one-based ordinal order. It returns pure candidate
evidence only: it registers no DomainJob or binding, claims or leases
no work, publishes, reads, or writes no file (including the content
store), executes no phase, calls no Agent, and grants no scheduling,
child-success, parent-finish, GREEN, approval, or execution
authority. The function is pure — zero port calls, zero IO, no clock,
no randomness — and any failure raises the one typed fixed-secret-safe
rejection before anything is returned.

The policy has one fixed version under the key
``daily-review-sidecar-child-envelope.v1``. Callers provide no clock,
unit set, child deadline, attempt count, input ref/hash, route or
profile, version, or policy text: every child value is derived from
the source. The parent job argument is a durable fact, never a
choice — it must satisfy its complete frozen constructor, the exact
daily-review sidecar parent matrix, the descriptor's exact parent
identity, and the immutable parent fingerprint recomputed through the
public pure helper, so no caller can substitute a different parent,
deadline, or any parent fact. The frozen choices:

Creation and schedule — ``created_at`` and ``scheduled_at`` are both
the exact sequence-4 SPAWN completion checkpoint's store-observed
``recorded_at`` normalized to UTC: the time the accepted spawn became
durable source truth, never the provider ``occurred_at`` and never an
ambient policy-run clock. They are equal; no queue delay exists. If
that recorded time is at or after the parent ``DomainJob`` deadline,
the source rejects as outside the parent's remaining lifetime; the
policy has no ambient clock and makes no wall-clock-lateness claim.

Child deadline — the deployed base occurrence's documented twelve-hour
cadence at Beijing 08:00/20:00 is the 00:00/12:00 UTC grid, so each
child runs until the next boundary strictly later than
``recorded_at``; a timestamp exactly on a boundary receives the
following boundary twelve hours later. Date rollover is handled in UTC
and any datetime overflow rejects — never wrap, clamp, or consult
current time. That child-specific boundary is capped at the parent
deadline — ``min(next twelve-hour boundary, parent deadline)`` — so
child work cannot outlive its owning sidecar occurrence; a cap not
strictly later than the schedule rejects the source as expired (the
V3-02 deadline stays exclusive for work transitions).

Attempts — ``attempt_count = 0`` and the fixed ``max_attempts = 3``:
three child work claim opportunities (one initial claim plus two
bounded recovery/retry opportunities). An accepted provider spawn is
not a child work attempt; repeating work is another claim of the same
child identity with the same committed-source-derived immutable
input. This module adds no automatic retry, backoff,
error-to-retry mapping, claim, or execution logic; existing V3-02
transition validation stays authoritative for consuming those
opportunities.

Input reference and publication boundary — each unit's exact d3b
input bytes (their canonical UTF-8 JSON text), canonical d4b1
reference, and SHA-256 are derived inside from the genuine completion
through the unchanged d3b/d4b1 encoders; no caller may substitute any
of them. The result explicitly labels input publication
**unverified**: this pure operation does not infer a durable input
publication from a ref, a hash, a filename, or a caller-supplied
``COMMITTED`` enum. The merged d4b2b2b writer proves source-bound
durable publication when invoked, but its public disposition is a
value-only enum with no source-bound read/replay verifier for a
separate pure caller, so this slice never claims the derived input is
currently committed. A later registration transaction must
independently prove the exact input bytes and durable publication
record for every unit before inserting any child or binding.

Policy proof, fingerprint, replay, and upgrade — one closed exact
canonical JSON payload with the schema
``v3.daily-review-sidecar.child-envelope-policy-proof.v1`` (UTF-8,
sorted keys, compact separators, no non-finite numbers), hashed with
SHA-256 over ``b"v3.daily-review-sidecar.child-envelope-policy-\
proof.v1\\\\0" + payload`` exactly as the frozen ADR spells the
domain separator. The proof binds the exact genuine original or
reconciled completion identity and checkpoint with provenance, the
complete ordered c4d1 unit/spec/proof/accepted-handle set, every
unit's exact d3b input bytes (as their canonical UTF-8 JSON text),
reference, and digest, every exact initial V3-02 ``DomainJob``
snapshot with its encoded fingerprint, every canonical envelope byte
vector/fingerprint, the parent cap provenance, and the fixed policy
key/version with every derived time/attempt field. The public values
are frozen and redacted in ``repr``; malformed values fail with fixed
value-free errors and suppressed exception chaining. Repeating the
policy on the same genuine source under version 1 returns
byte-identical candidate proofs; no version or profile parameter is
exposed to callers. A future policy version must use a new
schema/domain separator and a separately reviewed ADR; candidate
evidence under an older version is stale for new registration and
must be regenerated, while existing persisted snapshots stay
immutable historical facts an upgrade never rewrites, promotes, or
silently reauthorizes.

The module imports only the standard library, the public pure c4d1
projector and c4c2 committed result with its existing private
validation-only handoff, the public pure d3b encoders and canonical
payload value with the d4b1 canonical reference prefix, and the
public pure V3-02 job values plus the public pure parent-fingerprint
helper. It must not be imported by any runtime, scheduler, Product
Control, CLI, UI, V2, or trading module.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import NoReturn

from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA,
    SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
    SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA,
    SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES,
    SidecarChildBindingCanonicalPayload,
    encode_sidecar_child_binding_envelope,
    encode_sidecar_child_input_payload,
    encode_sidecar_child_job_snapshot,
)
from trader.application.sidecar_child_input_content import (
    SIDECAR_CHILD_INPUT_REF_PREFIX,
)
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
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointRecord,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH
from trader.jobs.errors import ErrorClassification
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
)

#: The frozen contract version of this child-envelope policy.
SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION = 1

#: The one fixed policy key; no caller may supply or change it.
SIDECAR_CHILD_ENVELOPE_POLICY_KEY = "daily-review-sidecar-child-envelope.v1"

#: The frozen schema marker inside the canonical policy proof payload.
SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_SCHEMA = (
    "v3.daily-review-sidecar.child-envelope-policy-proof.v1"
)

#: The exact frozen domain separator of the policy proof digest — the
#: ADR's literal expression: the schema text, one backslash, and the
#: digit zero (not a NUL byte), immediately followed by the payload.
SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_DOMAIN_PREFIX = (
    b"v3.daily-review-sidecar.child-envelope-policy-proof.v1\\0"
)

#: The fixed initial attempt count of every derived child snapshot.
SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT = 0

#: The fixed positive attempt bound of every derived child snapshot.
SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS = 3

#: The fixed cadence grid of the child deadline in UTC hours.
SIDECAR_CHILD_ENVELOPE_DEADLINE_GRID_HOURS = 12

#: The fixed maximum cardinality of one descriptor unit batch,
#: restated from the c4-family bound so result values stay fenced.
_MAX_BATCH_UNITS = 64

#: The fixed checkpoint sequence of the bound SPAWN completion.
_SPAWN_COMPLETION_SEQUENCE = 4

_NOT_GENUINE_COMPLETION_TEXT = (
    "the child envelope policy requires one genuine committed spawn "
    "completion result minted by the completion service over proven "
    "durable facts"
)

_NOT_PROJECTABLE_TEXT = (
    "only a nonempty all-accepted inventory carrying its complete "
    "sequence-4 spawn completion checkpoint projects to child envelope "
    "candidates"
)

_PROJECTION_RELATION_TEXT = (
    "the completion's units, accepted proofs, and handles do not bind "
    "one exact ordered per-unit relation; no candidate is derived"
)

_PARENT_ARGUMENT_TEXT = (
    "the child envelope policy requires the exact durable daily-review "
    "sidecar parent DomainJob of the genuine completion's occurrence"
)

_PARENT_LIFETIME_TEXT = (
    "the recorded spawn completion time is at or after the parent "
    "deadline, so the source is outside the parent's remaining lifetime"
)

_EXPIRED_CAP_TEXT = (
    "the capped child deadline is not strictly later than the schedule, "
    "so the source is expired"
)

_BOUNDARY_OVERFLOW_TEXT = (
    "the next twelve-hour UTC boundary must stay inside the datetime "
    "range; overflow rejects"
)

_CANONICAL_ENCODING_TEXT = (
    "the canonical child envelope policy payload must encode as fixed "
    "UTF-8 canonical JSON; no proof value is derived and no value is "
    "rendered"
)

_PROOF_VALUE_TEXT = (
    "the sidecar child envelope policy proof requires the exact "
    "canonical proof payload bytes under the fixed schema with their "
    "domain-separated SHA-256 digest"
)

_CANDIDATE_VALUE_TEXT = (
    "the sidecar child envelope candidate requires the fixed policy "
    "matrix, exact UTC instants, the canonical input reference, and "
    "internally consistent canonical payload values"
)

_RESULT_VALUE_TEXT = (
    "the sidecar child envelope policy result requires the fixed "
    "policy matrix, one complete ordinal-ordered candidate batch with "
    "one shared derived envelope, and the exact canonical policy proof"
)

#: The closed top-level key set of the canonical policy proof payload
#: — the ADR's exact frozen shape, enforced by the result constructor.
_PROOF_PAYLOAD_KEYS: tuple[str, ...] = (
    "$schema",
    "policy_key",
    "policy_version",
    "occurrence_id",
    "parent_job_identity",
    "parent_job_fingerprint",
    "parent_deadline_at",
    "spawn_descriptor",
    "spawn_inventory",
    "spawn_completion_checkpoint",
    "derived_envelope",
    "units",
    "batch_unit_count",
)

#: The closed per-unit key set of one canonical proof payload row.
_PROOF_UNIT_KEYS: tuple[str, ...] = (
    "unit",
    "proof",
    "accepted_external_handle",
    "spec",
    "input_payload",
    "input_ref",
    "input_sha256",
    "snapshot_payload",
    "snapshot_sha256",
    "envelope_payload",
    "envelope_sha256",
)

_HEX_DIGITS = frozenset("0123456789abcdef")


class SidecarChildEnvelopePolicyRejection(Exception):
    """One typed fixed-secret-safe fail-closed policy failure.

    The fixed message text names only the failure category — a source
    that is not the one genuine committed completion, an unprojectable
    inventory, an unprovable per-unit relation, a parent job that is
    not the exact durable parent, a source outside the parent's
    remaining lifetime or expired under the cap, a deadline
    derivation overflow, or a canonical encoding failure. No rejected
    value, handle, id, fingerprint, payload, path, or source exception
    text is ever echoed, and ``from None`` at every raise site
    suppresses exception chaining.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


class SidecarChildEnvelopePublicationLabel(StrEnum):
    """The closed value-only input-publication label of the policy.

    ``UNVERIFIED`` is the one fixed label every policy result carries:
    this pure operation derives each unit's exact input bytes,
    canonical reference, and digest from the genuine source, but it
    never reads or writes the content store and therefore never
    infers a durable input publication from a ref, a hash, a
    filename, or a caller-supplied ``COMMITTED`` enum. The closed
    vocabulary holds exactly this one member — no verified, committed,
    or intermediate label exists on this surface, no failure path can
    produce one, and the label is plain data carrying no registration,
    scheduling, or execution authority.
    """

    UNVERIFIED = "unverified"


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildEnvelopePolicyProof:
    """One immutable canonical policy proof value: bytes plus digest.

    Pure data with zero authority: construction proves only internal
    self-consistency — the payload is non-empty bounded exact bytes
    decoding as the fixed canonical JSON profile under the fixed
    schema marker, and the digest is the lowercase SHA-256 of the
    frozen domain separator immediately followed by exactly those
    bytes. A constructed value proves nothing about any genuine
    source, registration, or publication.
    """

    payload: bytes
    sha256: str

    _REPR_TEXT = "<sidecar child envelope policy proof>"

    def __post_init__(self) -> None:
        if (
            type(self.payload) is not bytes
            or not self.payload
            or len(self.payload) > SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES
        ):
            raise ValueError(_PROOF_VALUE_TEXT) from None
        if not _is_hex64(self.sha256):
            raise ValueError(_PROOF_VALUE_TEXT) from None
        decoded = _decoded_canonical_object(self.payload)
        if decoded is None or decoded.get("$schema") != (
            SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_SCHEMA
        ):
            raise ValueError(_PROOF_VALUE_TEXT) from None
        digest = hashlib.sha256(
            SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_DOMAIN_PREFIX + self.payload
        ).hexdigest()
        if digest != self.sha256:
            raise ValueError(_PROOF_VALUE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildEnvelopeCandidate:
    """One immutable per-unit pure candidate envelope evidence value.

    Carries the fixed policy key/version, the exact occurrence and
    c4d1 unit/spec/proof/accepted-handle correlation with the
    prospective child job id, every derived time/attempt field, the
    canonical d4b1 input reference with the d3b input digest, the
    exact d3b canonical input/snapshot/envelope payload values, and
    the explicit unverified publication label. Construction rechecks
    every exact built-in type, reruns the nested frozen payload
    constructors, requires the fixed policy/attempt/time matrices and
    the canonical reference grammar, and proves the decoded
    input/snapshot/envelope agreement with the carried scalars — a
    reflectively drifted field cannot survive beside its carried
    payloads. A fully self-consistent value still constructs and
    copies freely and proves nothing about the durable source or any
    publication: downstream code may use a candidate only after
    independently validating the original genuine c4c2 result, the
    exact parent, and the full policy equality.
    """

    policy_key: str
    policy_version: int
    occurrence_id: str
    unit_ordinal: int
    unit_id: str
    spec_id: str
    spec_fingerprint: str
    proof_id: str
    proof_fingerprint: str
    accepted_external_handle: str
    child_job_id: str
    created_at: datetime
    scheduled_at: datetime
    deadline_at: datetime
    attempt_count: int
    max_attempts: int
    input_publication: SidecarChildEnvelopePublicationLabel
    input_ref: str
    input_hash: str
    input_payload: SidecarChildBindingCanonicalPayload
    snapshot_payload: SidecarChildBindingCanonicalPayload
    envelope_payload: SidecarChildBindingCanonicalPayload

    _REPR_TEXT = "<sidecar child envelope candidate>"

    def __post_init__(self) -> None:
        if (
            type(self.policy_key) is not str
            or self.policy_key != SIDECAR_CHILD_ENVELOPE_POLICY_KEY
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if (
            type(self.policy_version) is not int
            or self.policy_version != SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if not _is_bounded_text(self.occurrence_id):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if (
            type(self.unit_ordinal) is not int
            or not 1 <= self.unit_ordinal <= _MAX_BATCH_UNITS
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        for name in (
            "unit_id",
            "spec_id",
            "proof_id",
            "accepted_external_handle",
            "child_job_id",
        ):
            if not _is_bounded_text(getattr(self, name)):
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        for name in ("spec_fingerprint", "proof_fingerprint", "input_hash"):
            if not _is_hex64(getattr(self, name)):
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        for name in ("created_at", "scheduled_at", "deadline_at"):
            if not _is_exact_utc(getattr(self, name)):
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if self.created_at != self.scheduled_at:
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if self.deadline_at <= self.scheduled_at:
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if (
            type(self.attempt_count) is not int
            or self.attempt_count != SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if (
            type(self.max_attempts) is not int
            or self.max_attempts != SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if type(self.input_publication) is not (
            SidecarChildEnvelopePublicationLabel
        ) or self.input_publication is not (
            SidecarChildEnvelopePublicationLabel.UNVERIFIED
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if type(self.input_ref) is not str or (
            not self.input_ref.startswith(SIDECAR_CHILD_INPUT_REF_PREFIX)
            or len(self.input_ref) != len(SIDECAR_CHILD_INPUT_REF_PREFIX) + 64
            or any(char not in _HEX_DIGITS for char in self.input_ref[-64:])
        ):
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        for name in ("input_payload", "snapshot_payload", "envelope_payload"):
            value = getattr(self, name)
            if type(value) is not SidecarChildBindingCanonicalPayload:
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
            try:
                SidecarChildBindingCanonicalPayload.__post_init__(value)
            except Exception:
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if self.input_payload.sha256 != self.input_hash:
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        if self.input_ref != SIDECAR_CHILD_INPUT_REF_PREFIX + self.input_hash:
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        self._prove_decoded_agreement()

    def _prove_decoded_agreement(self) -> None:
        """Prove the carried payloads agree with the carried scalars.

        Each canonical payload is decoded independently under the
        fixed canonical profile and its d3b schema marker, and the
        decoded policy/status/attempt/input/correlation scalars must
        equal this value's carried fields. Everything runs inside one
        normalizing boundary, so a hostile or non-object nested value
        rejects as the one fixed value-free error, never a raw nested
        attribute or comparison failure. This is internal
        self-consistency only: it proves nothing about any durable
        source, publication, or authorization.
        """

        try:
            input_object = _decoded_schema_object(
                self.input_payload,
                SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA,
            )
            snapshot_object = _decoded_schema_object(
                self.snapshot_payload,
                SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
            )
            envelope_object = _decoded_schema_object(
                self.envelope_payload,
                SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA,
            )
            if (
                input_object.get("accepted_external_handle")
                != self.accepted_external_handle
                or input_object.get("unit", {}).get("unit_id") != self.unit_id
                or input_object.get("unit", {}).get("ordinal") != self.unit_ordinal
            ):
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
            if (
                snapshot_object.get("identity", {}).get("job_id") != self.child_job_id
                or snapshot_object.get("status") != JobStatus.SCHEDULED.value
                or snapshot_object.get("attempt_count")
                != SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT
                or snapshot_object.get("max_attempts")
                != SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS
                or snapshot_object.get("input_ref") != self.input_ref
                or snapshot_object.get("input_hash") != self.input_hash
                or snapshot_object.get("created_at") != self.created_at.isoformat()
                or snapshot_object.get("scheduled_at") != self.scheduled_at.isoformat()
                or snapshot_object.get("deadline_at") != self.deadline_at.isoformat()
            ):
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
            for name in (
                "lease_owner",
                "claim_token",
                "lease_until",
                "output_ref",
                "output_hash",
                "error_classification",
                "runtime_ref",
                "started_at",
                "completed_at",
            ):
                if snapshot_object.get(name) is not None:
                    raise ValueError(_CANDIDATE_VALUE_TEXT) from None
            correlation = envelope_object.get("correlation", {})
            if (
                envelope_object.get("policy_contract") != self.policy_key
                or envelope_object.get("policy_contract_version") != self.policy_version
                or envelope_object.get("child_input_payload_sha256") != self.input_hash
                or envelope_object.get("child_input_ref") != self.input_ref
                or envelope_object.get("child_max_attempts") != self.max_attempts
                or envelope_object.get("child_input_hash") != self.input_hash
                or correlation.get("unit_id") != self.unit_id
                or correlation.get("unit_ordinal") != self.unit_ordinal
                or correlation.get("spec_id") != self.spec_id
                or correlation.get("accepted_external_handle")
                != self.accepted_external_handle
                or correlation.get("child_job_id") != self.child_job_id
            ):
                raise ValueError(_CANDIDATE_VALUE_TEXT) from None
        except ValueError:
            raise
        except Exception:
            raise ValueError(_CANDIDATE_VALUE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildEnvelopePolicyResult:
    """One immutable pure policy result over one genuine source.

    Carries the fixed policy key/version, the occurrence and its exact
    sequence-4 completion checkpoint identity, the store-observed
    recorded time, the parent deadline cap observation, the derived
    child deadline, the complete ordinal-ordered candidate batch, the
    explicit unverified publication label, and the canonical policy
    proof. Construction rechecks every exact built-in type, reruns
    every nested frozen constructor, requires one complete candidate
    batch in exact one-based ordinal order sharing one derived
    envelope and one policy matrix with this result's scalars,
    requires the provenance invariants — the recorded time strictly
    inside the parent's remaining lifetime and the derived deadline
    capped by it — and requires the decoded proof payload, under the
    ADR's closed schema key sets, to bind exactly this batch's policy
    identity, occurrence, full checkpoint, times, cap, cardinality,
    and every unit's exact bytes and correlation, with every root
    parent/descriptor/inventory/checkpoint provenance object and each
    unit/proof/spec object equal in full to the ones embedded inside
    the candidates' exact input bytes — so neither an unrelated
    self-consistent proof of another source nor a digest-recomputed
    forgery of one provenance group can ever occupy this result.
    Source authenticity stays outside this value constructor and
    remains the derivation boundary's responsibility. The value is
    pure candidate evidence with zero registration, scheduling,
    publication, or execution authority.
    """

    policy_key: str
    policy_version: int
    occurrence_id: str
    source_checkpoint_id: str
    recorded_at: datetime
    parent_deadline_at: datetime
    deadline_at: datetime
    batch_unit_count: int
    input_publication: SidecarChildEnvelopePublicationLabel
    candidates: tuple[SidecarChildEnvelopeCandidate, ...]
    proof: SidecarChildEnvelopePolicyProof

    _REPR_TEXT = "<sidecar child envelope policy result>"

    def __post_init__(self) -> None:
        if (
            type(self.policy_key) is not str
            or self.policy_key != SIDECAR_CHILD_ENVELOPE_POLICY_KEY
        ):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if (
            type(self.policy_version) is not int
            or self.policy_version != SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION
        ):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if not _is_bounded_text(self.occurrence_id):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if not _is_bounded_text(self.source_checkpoint_id):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        for name in ("recorded_at", "parent_deadline_at", "deadline_at"):
            if not _is_exact_utc(getattr(self, name)):
                raise ValueError(_RESULT_VALUE_TEXT) from None
        if self.recorded_at >= self.parent_deadline_at:
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if self.deadline_at <= self.recorded_at:
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if self.deadline_at > self.parent_deadline_at:
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if (
            type(self.batch_unit_count) is not int
            or not 1 <= self.batch_unit_count <= _MAX_BATCH_UNITS
        ):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if type(self.input_publication) is not (
            SidecarChildEnvelopePublicationLabel
        ) or self.input_publication is not (
            SidecarChildEnvelopePublicationLabel.UNVERIFIED
        ):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        if type(self.candidates) is not tuple or len(self.candidates) != (
            self.batch_unit_count
        ):
            raise ValueError(_RESULT_VALUE_TEXT) from None
        for candidate in self.candidates:
            if type(candidate) is not SidecarChildEnvelopeCandidate:
                raise ValueError(_RESULT_VALUE_TEXT) from None
            try:
                SidecarChildEnvelopeCandidate.__post_init__(candidate)
            except Exception:
                raise ValueError(_RESULT_VALUE_TEXT) from None
        for index, candidate in enumerate(self.candidates):
            if candidate.unit_ordinal != index + 1:
                raise ValueError(_RESULT_VALUE_TEXT) from None
            if (
                candidate.policy_key != self.policy_key
                or candidate.policy_version != self.policy_version
                or candidate.occurrence_id != self.occurrence_id
                or candidate.created_at != self.recorded_at
                or candidate.scheduled_at != self.recorded_at
                or candidate.deadline_at != self.deadline_at
                or candidate.input_publication is not self.input_publication
            ):
                raise ValueError(_RESULT_VALUE_TEXT) from None
        if type(self.proof) is not SidecarChildEnvelopePolicyProof:
            raise ValueError(_RESULT_VALUE_TEXT) from None
        try:
            SidecarChildEnvelopePolicyProof.__post_init__(self.proof)
        except Exception:
            raise ValueError(_RESULT_VALUE_TEXT) from None
        self._prove_proof_agreement()

    def _prove_proof_agreement(self) -> None:
        """Prove the carried proof payload binds exactly this batch.

        The decoded canonical proof is compared against this result's
        own scalars and every ordered candidate under the ADR's closed
        key sets. The top level must carry exactly the frozen schema
        keys, and the fixed policy identity, the occurrence, the
        parent deadline cap, and the batch cardinality must equal this
        result's scalars. The full completion checkpoint object must
        carry this result's checkpoint identity and recorded time and,
        together with the root parent identity, parent fingerprint,
        descriptor, and inventory objects, must equal the same-named
        complete objects embedded inside every candidate's exact
        decoded input payload — so every source-provenance claim the
        proof makes is the one the candidates' immutable input bytes
        already carry. The derived time/attempt envelope must equal
        the exact frozen shape over this result's instants, and each
        unit row — in ordinal order, under the closed per-unit key set
        — must carry the candidate's exact input, snapshot, and
        envelope objects with their reference, digests, and
        fingerprints, and its unit, proof, spec, and accepted-handle
        objects must equal in full the ones embedded inside that
        candidate's input payload. Everything runs inside one
        normalizing boundary, so a hostile or non-object nested value
        rejects as the one fixed value-free error. Source
        authenticity — that any of these values came from one genuine
        durable source — stays explicitly outside this value
        constructor and remains the derivation boundary's
        responsibility; this proves only that the one carried proof
        binds the one carried batch, so neither an unrelated
        self-consistent proof of another source nor a
        digest-recomputed forgery of one provenance group can ever
        occupy this result.
        """

        try:
            decoded = _decoded_canonical_object(self.proof.payload)
            if decoded is None or decoded.get("$schema") != (
                SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_SCHEMA
            ):
                raise ValueError(_RESULT_VALUE_TEXT) from None
            if not _exact_keys(decoded, _PROOF_PAYLOAD_KEYS):
                raise ValueError(_RESULT_VALUE_TEXT) from None
            if (
                decoded["policy_key"] != self.policy_key
                or decoded["policy_version"] != self.policy_version
                or decoded["occurrence_id"] != self.occurrence_id
                or decoded["parent_deadline_at"] != self.parent_deadline_at.isoformat()
                or decoded["batch_unit_count"] != self.batch_unit_count
            ):
                raise ValueError(_RESULT_VALUE_TEXT) from None
            checkpoint = decoded["spawn_completion_checkpoint"]
            if (
                type(checkpoint) is not dict
                or checkpoint.get("checkpoint_id") != self.source_checkpoint_id
                or checkpoint.get("recorded_at") != self.recorded_at.isoformat()
            ):
                raise ValueError(_RESULT_VALUE_TEXT) from None
            if decoded["derived_envelope"] != {
                "created_at": self.recorded_at.isoformat(),
                "scheduled_at": self.recorded_at.isoformat(),
                "deadline_at": self.deadline_at.isoformat(),
                "attempt_count": SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
                "max_attempts": SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
            }:
                raise ValueError(_RESULT_VALUE_TEXT) from None
            units = decoded["units"]
            if type(units) is not list or len(units) != self.batch_unit_count:
                raise ValueError(_RESULT_VALUE_TEXT) from None
            for candidate, unit in zip(self.candidates, units):
                if type(unit) is not dict or not _exact_keys(unit, _PROOF_UNIT_KEYS):
                    raise ValueError(_RESULT_VALUE_TEXT) from None
                input_object = _decoded_canonical_object(
                    candidate.input_payload.payload
                )
                snapshot_object = _decoded_canonical_object(
                    candidate.snapshot_payload.payload
                )
                envelope_object = _decoded_canonical_object(
                    candidate.envelope_payload.payload
                )
                if (
                    input_object is None
                    or snapshot_object is None
                    or envelope_object is None
                    or decoded["parent_job_identity"]
                    != input_object.get("parent_job_identity")
                    or decoded["parent_job_fingerprint"]
                    != input_object.get("parent_job_fingerprint")
                    or decoded["spawn_descriptor"]
                    != input_object.get("spawn_descriptor")
                    or decoded["spawn_inventory"] != input_object.get("spawn_inventory")
                    or decoded["occurrence_id"] != input_object.get("occurrence_id")
                    or checkpoint != input_object.get("spawn_completion_checkpoint")
                    or unit["input_payload"] != input_object
                    or unit["snapshot_payload"] != snapshot_object
                    or unit["envelope_payload"] != envelope_object
                    or unit["input_ref"] != candidate.input_ref
                    or unit["input_sha256"] != candidate.input_hash
                    or unit["snapshot_sha256"] != candidate.snapshot_payload.sha256
                    or unit["envelope_sha256"] != candidate.envelope_payload.sha256
                    or unit["unit"] != input_object.get("unit")
                    or unit["proof"] != input_object.get("proof")
                    or unit["spec"] != input_object.get("spec")
                    or unit["accepted_external_handle"]
                    != input_object.get("accepted_external_handle")
                    or unit["accepted_external_handle"]
                    != candidate.accepted_external_handle
                ):
                    raise ValueError(_RESULT_VALUE_TEXT) from None
        except ValueError:
            raise
        except Exception:
            raise ValueError(_RESULT_VALUE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the one public pure policy ---------------------------------------------------


def derive_sidecar_child_envelope_policy(
    completion: SidecarSpawnCompletionResult,
    parent_job: object,
) -> SidecarChildEnvelopePolicyResult:
    """Derive the immutable candidate envelope batch from one source.

    Revalidates the one genuine original or reconciled committed c4c2
    completion through the unchanged handoff and projector, validates
    the exact durable parent ``DomainJob`` against the descriptor's
    immutable parent binding, derives every child value from that
    source — times from the checkpoint's store-observed
    ``recorded_at``, the deadline from the next twelve-hour UTC
    boundary capped at the parent deadline, the fixed attempts, and
    each unit's exact d3b input bytes/d4b1 reference/digest through
    the unchanged encoders — and returns the pure candidate result
    with its canonical domain-separated policy proof. Publication is
    labeled unverified and nothing is registered, claimed, published,
    or scheduled. Any failure raises the one typed fixed value-free
    rejection before any value is returned.
    """

    specs = _project_specs(completion)
    parent = _validated_parent(specs, parent_job)
    checkpoint = completion.checkpoint
    # The projector already binds every spec's checkpoint to this exact
    # sequence-4 SPAWN COMPLETED record; the boundary restates the one
    # fixed sequence before any instant is derived from it.
    if checkpoint.sequence != _SPAWN_COMPLETION_SEQUENCE:
        _reject_policy(_NOT_PROJECTABLE_TEXT)
    recorded_at = _recorded_utc(checkpoint)
    if recorded_at >= parent.deadline_at:
        _reject_policy(_PARENT_LIFETIME_TEXT)
    boundary = _next_twelve_hour_boundary(recorded_at)
    deadline_at = min(boundary, parent.deadline_at)
    if deadline_at <= recorded_at:
        _reject_policy(_EXPIRED_CAP_TEXT)
    candidates: list[SidecarChildEnvelopeCandidate] = []
    for spec in specs:
        try:
            input_ev = encode_sidecar_child_input_payload(spec)
            input_ref = SIDECAR_CHILD_INPUT_REF_PREFIX + input_ev.sha256
            snapshot = DomainJob(
                identity=spec.job_identity,
                status=JobStatus.SCHEDULED,
                scheduled_at=recorded_at,
                deadline_at=deadline_at,
                attempt_count=SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
                max_attempts=SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
                input_ref=input_ref,
                input_hash=input_ev.sha256,
                created_at=recorded_at,
            )
            snapshot_ev = encode_sidecar_child_job_snapshot(snapshot)
            envelope_ev = encode_sidecar_child_binding_envelope(
                spec,
                snapshot,
                SIDECAR_CHILD_ENVELOPE_POLICY_KEY,
                SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION,
                input_ev.sha256,
            )
            candidates.append(
                SidecarChildEnvelopeCandidate(
                    policy_key=SIDECAR_CHILD_ENVELOPE_POLICY_KEY,
                    policy_version=SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION,
                    occurrence_id=spec.occurrence_id,
                    unit_ordinal=spec.unit.ordinal,
                    unit_id=spec.unit.unit_id,
                    spec_id=spec.spec_id,
                    spec_fingerprint=spec.spec_fingerprint,
                    proof_id=spec.proof_id,
                    proof_fingerprint=spec.proof_fingerprint,
                    accepted_external_handle=spec.accepted_external_handle,
                    child_job_id=spec.job_identity.job_id,
                    created_at=recorded_at,
                    scheduled_at=recorded_at,
                    deadline_at=deadline_at,
                    attempt_count=SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
                    max_attempts=SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
                    input_publication=(SidecarChildEnvelopePublicationLabel.UNVERIFIED),
                    input_ref=input_ref,
                    input_hash=input_ev.sha256,
                    input_payload=input_ev,
                    snapshot_payload=snapshot_ev,
                    envelope_payload=envelope_ev,
                )
            )
        except Exception:
            # The genuine projector's spec cannot fail the unchanged
            # d3b encoders or the frozen V3-02 snapshot matrix; the
            # boundary still converts any nested failure to the one
            # typed fixed value-free rejection so no raw encoder or
            # constructor error and no partial batch can escape.
            _reject_policy(_CANONICAL_ENCODING_TEXT)
    head = specs[0]
    proof = _mint_proof(
        specs=specs,
        head=head,
        checkpoint=checkpoint,
        parent=parent,
        recorded_at=recorded_at,
        deadline_at=deadline_at,
        candidates=candidates,
    )
    try:
        return SidecarChildEnvelopePolicyResult(
            policy_key=SIDECAR_CHILD_ENVELOPE_POLICY_KEY,
            policy_version=SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION,
            occurrence_id=head.occurrence_id,
            source_checkpoint_id=checkpoint.checkpoint_id,
            recorded_at=recorded_at,
            parent_deadline_at=parent.deadline_at,
            deadline_at=deadline_at,
            batch_unit_count=len(candidates),
            input_publication=SidecarChildEnvelopePublicationLabel.UNVERIFIED,
            candidates=tuple(candidates),
            proof=proof,
        )
    except Exception:
        _reject_policy(_CANONICAL_ENCODING_TEXT)


# -- the genuine source projection -------------------------------------------------


def _project_specs(
    completion: object,
) -> tuple[SidecarChildJobSpec, ...]:
    """Reproject the complete spec set from the one genuine completion.

    Invokes the existing c4c2 module-private genuine-result handoff,
    projects through the unchanged c4d1 projector, requires the
    nonempty all-accepted inventory with its complete sequence-4
    checkpoint, and compares the full projection against the
    descriptor's canonical unit set: exactly one spec per unit, in
    one-based ordinal order, each carrying that exact unit and the
    one shared occurrence/parent/descriptor/inventory/checkpoint
    scene. Any failure raises the one typed fixed value-free
    rejection.
    """

    if type(completion) is not SidecarSpawnCompletionResult:
        _reject_policy(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        _validate_genuine_spawn_completion_result(completion)
    except Exception:
        _reject_policy(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        specs = project_sidecar_child_job_specs(completion)
    except Exception:
        _reject_policy(_NOT_PROJECTABLE_TEXT)
    if not specs:
        _reject_policy(_NOT_PROJECTABLE_TEXT)
    units = completion.inventory.spawn_intent_result.descriptor.spawn_units
    if len(specs) != len(units):
        _reject_policy(_NOT_PROJECTABLE_TEXT)
    for index, (spec, unit) in enumerate(zip(specs, units)):
        if unit.ordinal != index + 1 or spec.unit != unit:
            _reject_policy(_PROJECTION_RELATION_TEXT)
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
            _reject_policy(_PROJECTION_RELATION_TEXT)
    return specs


def _validated_parent(
    specs: tuple[SidecarChildJobSpec, ...], parent_job: object
) -> DomainJob:
    """Validate the exact durable parent of the genuine completion.

    The parent argument is an untrusted durable fact, never a caller
    choice: it must be exactly one ``DomainJob`` whose complete frozen
    constructor and exact nested classes hold, whose identity is the
    descriptor's exact daily-review sidecar occurrence parent, and
    whose immutable parent fingerprint — recomputed through the public
    pure helper over the job's own current fields — equals the
    descriptor's bound fingerprint. A different parent, a reflectively
    mutated immutable field, or a drifted repeated fingerprint string
    rejects with the one fixed value-free typed rejection.
    """

    head = specs[0]
    if type(parent_job) is not DomainJob or not _parent_is_encodable(parent_job):
        _reject_policy(_PARENT_ARGUMENT_TEXT)
    identity = parent_job.identity
    if (
        identity != head.parent_job_identity
        or identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE
        or identity.subject_type is not JobSubjectType.OCCURRENCE
        or identity.subject_id != head.occurrence_id
    ):
        _reject_policy(_PARENT_ARGUMENT_TEXT)
    try:
        fingerprint = daily_review_sidecar_parent_fingerprint(parent_job)
    except Exception:
        _reject_policy(_PARENT_ARGUMENT_TEXT)
    if fingerprint != head.parent_job_fingerprint:
        _reject_policy(_PARENT_ARGUMENT_TEXT)
    return parent_job


def _parent_is_encodable(job: DomainJob) -> bool:
    """Recheck one parent job's complete strict shape.

    Requires the exact nested classes ``DomainJob``'s isinstance-based
    constructor alone cannot distinguish — the exact ``JobIdentity``,
    ``JobStatus``, and ``ErrorClassification`` classes, exact built-in
    scalars (including every optional text field), and exact
    ``datetime`` instants — then re-runs the frozen ``JobIdentity``,
    ``DomainJob``, and (when present) error constructors over the
    supplied value inside one normalizing boundary, so an
    exact-class-but-uninitialized or reflectively invalid parent
    normalizes to a plain ``False``, never a raw nested error.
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


def _recorded_utc(checkpoint: SidecarCheckpointRecord) -> datetime:
    """The checkpoint's store-observed recorded time, normalized to UTC.

    The record's own constructor already requires a UTC-aware
    ``recorded_at``; this boundary rechecks the exact type and zero
    offset and normalizes the instant onto ``timezone.utc`` without
    shifting it, so the derived instants and their canonical ISO text
    are neither backdated to the provider ``occurred_at`` nor shifted
    by any ambient clock.
    """

    try:
        moment = checkpoint.recorded_at
        if type(moment) is not datetime or moment.utcoffset() != timedelta(0):
            _reject_policy(_NOT_PROJECTABLE_TEXT)
    except Exception:
        _reject_policy(_NOT_PROJECTABLE_TEXT)
    if moment.tzinfo is UTC:
        return moment
    try:
        return moment.astimezone(UTC)
    except Exception:
        _reject_policy(_NOT_PROJECTABLE_TEXT)


def _next_twelve_hour_boundary(recorded_at: datetime) -> datetime:
    """The next 00:00/12:00 UTC boundary strictly after one instant.

    The deployed base occurrence's documented twelve-hour cadence at
    Beijing 08:00/20:00 is exactly the 00:00/12:00 UTC grid. The
    result is strictly later than the instant: a timestamp exactly on
    a boundary receives the following boundary twelve hours later,
    and a timestamp before noon receives today's noon while any later
    timestamp receives the next UTC midnight, rolling the calendar
    date forward in pure UTC arithmetic. Any datetime overflow — for
    example a final-day instant whose next midnight leaves the
    representable range — rejects with the one fixed typed rejection;
    the derivation never wraps, clamps, or consults current time.
    """

    try:
        midnight = datetime(
            recorded_at.year,
            recorded_at.month,
            recorded_at.day,
            tzinfo=UTC,
        )
        noon = midnight + timedelta(hours=SIDECAR_CHILD_ENVELOPE_DEADLINE_GRID_HOURS)
        if recorded_at < noon:
            return noon
        return midnight + timedelta(days=1)
    except (OverflowError, ValueError):
        _reject_policy(_BOUNDARY_OVERFLOW_TEXT)


# -- the canonical policy proof ----------------------------------------------------


def _mint_proof(
    *,
    specs: tuple[SidecarChildJobSpec, ...],
    head: SidecarChildJobSpec,
    checkpoint: SidecarCheckpointRecord,
    parent: DomainJob,
    recorded_at: datetime,
    deadline_at: datetime,
    candidates: list[SidecarChildEnvelopeCandidate],
) -> SidecarChildEnvelopePolicyProof:
    """Mint the one closed canonical policy proof of the batch.

    Builds the exact frozen payload — the fixed policy key/version,
    the occurrence and parent cap provenance, the descriptor and
    inventory identities, the complete sequence-4 checkpoint record,
    the derived time/attempt fields, and one complete entry per unit
    carrying the exact c4d1 unit/spec/proof/handle correlation, the
    exact d3b input bytes as their canonical UTF-8 JSON text with
    their reference and digest, the exact initial snapshot and
    envelope objects with their fingerprints — encodes it under the
    fixed canonical profile, and hashes the frozen domain separator
    plus the exact bytes.
    """

    payload = {
        "$schema": SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_SCHEMA,
        "policy_key": SIDECAR_CHILD_ENVELOPE_POLICY_KEY,
        "policy_version": SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION,
        "occurrence_id": head.occurrence_id,
        "parent_job_identity": _identity_payload(parent.identity),
        "parent_job_fingerprint": head.parent_job_fingerprint,
        "parent_deadline_at": parent.deadline_at.isoformat(),
        "spawn_descriptor": _descriptor_summary(head),
        "spawn_inventory": _inventory_summary(head),
        "spawn_completion_checkpoint": _checkpoint_payload(checkpoint),
        "derived_envelope": {
            "created_at": recorded_at.isoformat(),
            "scheduled_at": recorded_at.isoformat(),
            "deadline_at": deadline_at.isoformat(),
            "attempt_count": SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
            "max_attempts": SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
        },
        "units": [
            {
                "unit": _unit_payload(spec.unit),
                "proof": _proof_summary(spec),
                "accepted_external_handle": spec.accepted_external_handle,
                "spec": _spec_summary(spec),
                "input_payload": _decoded_exact(candidate.input_payload),
                "input_ref": candidate.input_ref,
                "input_sha256": candidate.input_hash,
                "snapshot_payload": _decoded_exact(candidate.snapshot_payload),
                "snapshot_sha256": candidate.snapshot_payload.sha256,
                "envelope_payload": _decoded_exact(candidate.envelope_payload),
                "envelope_sha256": candidate.envelope_payload.sha256,
            }
            for spec, candidate in zip(specs, candidates)
        ],
        "batch_unit_count": len(candidates),
    }
    blob = _canonical_bytes(payload)
    return SidecarChildEnvelopePolicyProof(
        payload=blob,
        sha256=hashlib.sha256(
            SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_DOMAIN_PREFIX + blob
        ).hexdigest(),
    )


def _decoded_exact(
    payload: SidecarChildBindingCanonicalPayload,
) -> dict:
    """Decode one freshly minted canonical payload to its exact object.

    The value was minted moments earlier by the unchanged d3b
    encoders, so decoding cannot fail; the boundary still normalizes
    any hostility to the one fixed value-free typed rejection and
    proves the canonical re-encoding equals the exact bytes, so the
    embedded object is the exact canonical UTF-8 JSON text — never a
    re-serialized approximation.
    """

    try:
        decoded = json.loads(payload.payload.decode("utf-8"))
    except Exception:
        _reject_policy(_CANONICAL_ENCODING_TEXT)
    if type(decoded) is not dict or _canonical_bytes(decoded) != (payload.payload):
        _reject_policy(_CANONICAL_ENCODING_TEXT)
    return decoded


def _decoded_schema_object(
    payload: SidecarChildBindingCanonicalPayload, schema: str
) -> dict:
    """Decode one canonical payload object and check its d3b marker."""

    decoded = _decoded_exact(payload)
    if decoded.get("$schema") != schema:
        raise ValueError(_CANDIDATE_VALUE_TEXT) from None
    return decoded


def _decoded_canonical_object(blob: bytes) -> dict | None:
    """Decode one canonical payload, or ``None`` for any drift.

    Strict canonical profile: exact non-empty bounded bytes, strict
    UTF-8, JSON object root, and byte-equal canonical re-encoding.
    Used by the frozen proof value constructor over untrusted direct
    constructions; any noncanonical aspect rejects to ``None``.
    """

    if (
        type(blob) is not bytes
        or not blob
        or len(blob) > SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES
    ):
        return None
    try:
        decoded = json.loads(blob.decode("utf-8"))
    except Exception:
        return None
    if type(decoded) is not dict:
        return None
    try:
        if _canonical_bytes(decoded) != blob:
            return None
    except Exception:
        return None
    return decoded


# -- shared canonical payload builders ---------------------------------------------


def _canonical_bytes(payload: object) -> bytes:
    """The exact fixed UTF-8 bytes of one canonical payload."""

    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except Exception:
        # Malformed text — for example an unpaired Unicode surrogate —
        # has no fixed UTF-8 canonical JSON encoding; the raw encoder
        # failure never travels with its value-bearing message.
        _reject_policy(_CANONICAL_ENCODING_TEXT)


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

    Mirrors the c4d1/d3b coverage: every semantic field — both keys,
    the authorized attempt, the occurrence time, the complete
    evidence tuple, the predecessor pair, the semantic fingerprint
    and derived id — plus the store-observed ``recorded_at`` this
    policy derives every child instant from.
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


# -- shared fixed helpers ----------------------------------------------------------


def _is_hex64(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )


def _exact_keys(value: object, keys: tuple[str, ...]) -> bool:
    """Whether one value is exactly a dict over one closed key set."""

    return type(value) is dict and set(value) == set(keys)


def _is_bounded_text(value: object) -> bool:
    return (
        type(value) is str
        and bool(value.strip())
        and len(value) <= SIDECAR_IDENTIFIER_MAX_LENGTH
    )


def _is_exact_utc(value: object) -> bool:
    """Whether one value is exactly a UTC-aware ``datetime``."""

    if type(value) is not datetime:
        return False
    try:
        return value.utcoffset() == timedelta(0)
    except Exception:
        return False


def _reject_policy(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe policy rejection."""

    raise SidecarChildEnvelopePolicyRejection(message) from None
