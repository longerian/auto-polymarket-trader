"""V3-04V3d4c2 atomic all-unit child registration entry.

One isolated application module over the frozen contract
``docs/architecture/2026-10-21-v3-04v3d4c2-atomic-child-registration-adr.md``
and the frozen d3d2 child-registration contract it consumes:
``register_sidecar_child_jobs(store, root, completion, parent_job,
policy, authorization)`` accepts exactly one genuine original or
reconciled V3-04V3c4c2 ``COMMITTED`` completion, the exact durable
daily-review sidecar parent ``DomainJob`` of that completion's
occurrence, the matching d4c1 policy result derived from those
inputs, an already-open isolated V3 store, and an explicit
initialized d4b2b1 child-input root — and nothing else as authority.
The policy result is re-derived inside through the unchanged d4c1
policy over the same genuine source; a caller-constructed, modified,
stale-version, or foreign candidate never equals the fresh
derivation and rejects before any publication verification or SQL.
The active policy version is fixed by the implementation and is
never a caller argument.

The optional fresh-write authorization tuple — the parent's exact
current ``claim_token``, expected attempt count, and UTC command
``occurred_at`` — is a credential of the existing parent claim, never
a request or authority to claim, renew, reclaim, or otherwise mutate
a lease. It is required only when the transaction selects the
new-write path; a complete exact replay resolves without it after
any parent advancement. The claim token is never persisted,
returned, rendered, or logged.

Before any database write, every unit's source-bound d4b2b2b
publication is independently verified in canonical descriptor order
through the narrow read-only persistence verifier: exact d3b
bytes/ref/digest and publication identity are rederived from the
genuine source — never accepted from the caller — and the exact
canonical intent and commit records, their relation, and the
canonical content leaf's exact bytes/size/digest and regular,
private, single-link identity are proven from the explicit isolated
root. A failed or missing unit publication rejects the entire batch
before any SQL mutation; content bytes alone, a ref, a hash, a prior
publisher disposition, or a caller-supplied ``COMMITTED`` value
never satisfy the proof.

The single ``BEGIN IMMEDIATE`` transaction then lives in the private
writer seam: strict reload of the persisted parent, its event chain,
the occurrence binding, the exact c4c2 source checkpoint and
complete checkpoint chain, and all existing registration rows; a
complete exact persisted batch returns read-only as ``EXACT_REPLAY``
with the originally stored rows, snapshots, and original
``registered_at``; only an occurrence with no binding rows may take
the new-write path under the frozen d3d2 fence (current running
parent, exact current claim token and attempt,
``scheduled_at <= occurred_at < lease_until`` and
``occurred_at < deadline_at``, and the exact sequence-4 completion
as the current checkpoint head) and then inserts every initially
scheduled child ``jobs`` row and every immutable v14 binding row
before one commit. The operation returns only a redacted immutable
registration receipt with a closed disposition — ``REGISTERED`` or
``EXACT_REPLAY`` — and the exact persisted snapshots and bindings of
the complete batch. That receipt proves registration only. It grants
no claim, lease, due-selection, execution, Agent, scheduling,
child-success, parent-finish, aggregate completion, GREEN, Product
Control, approval, or trading authority.

Every failure is a fixed value-free typed outcome with suppressed
exception chaining: no source value, handle, payload, ref, hash,
path, claim token, SQL, or hostile exception text is ever exposed
through a repr, error, or log. This module imports only the standard
library, the public pure predecessor values and codecs (c4d1
projector, d3b encoders and structural validator, d4b1 deriver, d4c1
policy, c4c2 committed result), the public pure V3-02 job values,
and the module-private persistence seams of this slice; it must not
be imported by any scheduler, runtime, Agent, Product Control, CLI,
UI, V2, or trading module, and importing the ``trader.application``
package must never load it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import NoReturn

from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
    SidecarChildBindingEvidenceRejection,
    encode_sidecar_child_binding_source_payload,
    encode_sidecar_child_job_snapshot,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_envelope_policy import (
    SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
    SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
    SidecarChildEnvelopePolicyResult,
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
)
from trader.jobs import DomainJob, JobStatus
from trader.persistence.sidecar_child_input_publication_read import (
    _verify_private_sidecar_child_input_publication,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _derive_publication_id,
)
from trader.persistence.sidecar_child_registration_store import (
    SidecarChildRegistrationBatch,
    SidecarChildRegistrationDisposition,
    SidecarChildRegistrationStoreOutcome,
    SidecarChildRegistrationUnit,
)
from trader.persistence.store import CandidateStore

_ENTRY_ARGUMENT_TEXT = (
    "the all-unit child registration requires one already-open "
    "isolated V3 store, one explicit child input root, one genuine "
    "committed spawn completion, its exact durable parent DomainJob, "
    "and the matching child envelope policy result"
)

_POLICY_MISMATCH_TEXT = (
    "the supplied child envelope policy result is not the exact "
    "candidate batch freshly derived from this genuine source under "
    "the one active policy version; a caller-constructed, modified, "
    "or stale candidate is never registration authority"
)

_DERIVATION_TEXT = (
    "the freshly derived candidate batch of the genuine source is "
    "internally inconsistent with the unchanged predecessor "
    "encoders; no unit is registered"
)

_PERSISTED_INVALID_TEXT = (
    "the persisted child-registration batch of the genuine completion "
    "does not structurally reconstruct against that genuine source; "
    "corrupt rows are never normalized, truncated, or repaired"
)

_AUTHORIZATION_TEXT = (
    "the fresh-write authorization requires bounded non-empty claim "
    "text, a positive exact built-in attempt count, and one exact "
    "UTC-aware occurred_at instant"
)

_IDENTIFIER_MAX_LENGTH = 256


class SidecarChildRegistrationRejection(Exception):
    """One typed fixed-secret-safe fail-closed registration failure.

    The fixed message text names only the failure category — a
    malformed entry argument, a policy result that is not the fresh
    derivation of the genuine source, an internally inconsistent
    derivation, or a persisted batch that fails the strict structural
    decode. No rejected value, handle, id, token, fingerprint,
    payload, path, or source exception text is ever echoed, and
    ``from None`` at every raise site suppresses exception chaining.
    The predecessor seams keep their own typed families: the d4c1
    policy, d3b codec, publication verifier, and writer failures
    propagate unchanged with their fixed value-free texts.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildRegistrationAuthorization:
    """One fresh-write authorization credential of the parent claim.

    Carries the caller's exact current claim token, expected attempt
    count, and UTC command ``occurred_at``. It is a credential the
    registration transaction checks against the persisted running
    parent — never a request or authority to claim, renew, reclaim,
    or otherwise mutate a lease, and never sufficient without every
    other proof. The fixed redacted ``repr`` never renders the claim
    token.
    """

    claim_token: str
    expected_attempt_count: int
    occurred_at: datetime

    _REPR_TEXT = "<sidecar child registration authorization>"

    def __post_init__(self) -> None:
        if (
            type(self.claim_token) is not str
            or not self.claim_token.strip()
            or len(self.claim_token) > _IDENTIFIER_MAX_LENGTH
        ):
            raise ValueError(_AUTHORIZATION_TEXT) from None
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            raise ValueError(_AUTHORIZATION_TEXT) from None
        if type(
            self.occurred_at
        ) is not datetime or self.occurred_at.utcoffset() != timedelta(0):
            raise ValueError(_AUTHORIZATION_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildRegistrationReceipt:
    """One redacted immutable registration receipt of a complete batch.

    Carries the closed disposition, the occurrence, the one original
    ``registered_at`` timestamp of the batch, the exact persisted
    initially scheduled child snapshots in ordinal order, and the
    exact persisted 42-column binding rows in ordinal order as deeply
    immutable read-only mappings — no persisted value is mutable
    through the receipt. It proves registration only: it grants no
    claim, lease, due-selection, execution, Agent, scheduling,
    child-success, parent-finish, aggregate completion, GREEN,
    Product Control, approval, or trading authority, and its fixed
    redacted ``repr`` exposes no source value.
    """

    disposition: SidecarChildRegistrationDisposition
    occurrence_id: str
    registered_at: str
    children: tuple[DomainJob, ...]
    rows: tuple[MappingProxyType, ...]

    _REPR_TEXT = "<sidecar child registration receipt>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildRegistrationDisposition:
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        if (
            type(self.occurrence_id) is not str
            or not self.occurrence_id.strip()
            or type(self.registered_at) is not str
            or not self.registered_at.strip()
        ):
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        if type(self.children) is not tuple or type(self.rows) is not tuple:
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        if len(self.children) != len(self.rows) or not self.children:
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        for child, row in zip(self.children, self.rows):
            if type(child) is not DomainJob or type(row) is not (MappingProxyType):
                raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
            if row.get("child_job_id") != child.identity.job_id:
                raise ValueError(_ENTRY_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the one public registration entry ---------------------------------------


def register_sidecar_child_jobs(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    authorization: SidecarChildRegistrationAuthorization | None = None,
) -> SidecarChildRegistrationReceipt:
    """Register or exactly replay one complete all-unit child batch.

    Re-derives the policy result from the genuine source inside,
    independently verifies every unit's source-bound d4b2b2b
    publication from the explicit isolated root before any SQL, and
    delegates the one ``BEGIN IMMEDIATE`` transaction to the private
    writer seam over the already-open isolated V3 store. Returns the
    redacted receipt of the complete batch — ``REGISTERED`` for a
    fresh commit, ``EXACT_REPLAY`` for the originally stored complete
    set with its original ``registered_at`` and zero writes. Any
    failure raises one fixed value-free typed outcome before or
    within the transaction; an uncertain commit outcome raises the
    one fixed outcome-unknown failure resolved only by a fresh
    strict read or an exact replay call.
    """

    if (
        type(store) is not CandidateStore
        or not isinstance(root, (str, Path))
        or type(completion) is not SidecarSpawnCompletionResult
        or type(parent_job) is not DomainJob
        or type(policy) is not SidecarChildEnvelopePolicyResult
        or not (
            authorization is None
            or type(authorization) is SidecarChildRegistrationAuthorization
        )
    ):
        # A hostile ``Path`` subclass is refused deeper by the
        # verifier seam's own exact concrete-type root fence; the
        # entry accepts only the plain built-in path flavors, and the
        # fresh-write authorization is exactly the frozen value or
        # absent — anything else rejects before one publication byte
        # or SQL statement is ever touched.
        _reject(_ENTRY_ARGUMENT_TEXT)
    # The authorization tuple is fenced and materialized here, before
    # any publication filesystem read: a malformed credential can
    # never reach — nor be observed by — the verifier or the store.
    authorization_tuple = (
        (
            authorization.claim_token,
            authorization.expected_attempt_count,
            authorization.occurred_at,
        )
        if authorization is not None
        else None
    )
    # The one authority gate: the supplied policy result must be the
    # exact batch freshly derived from this genuine source and parent
    # under the one active policy version — equality over the frozen
    # immutable value — before anything is verified or written.
    derived = derive_sidecar_child_envelope_policy(completion, parent_job)
    if policy != derived:
        _reject(_POLICY_MISMATCH_TEXT)
    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    units = tuple(
        _derived_unit(spec, candidate, source, len(specs))
        for spec, candidate in zip(specs, derived.candidates)
    )
    # The pre-write structural proof: the exact batch about to be
    # persisted is the genuine d3b structure of this source.
    if (
        validate_sidecar_child_binding_evidence_rows(
            completion, [unit.row for unit in units]
        )
        is None
    ):
        _reject(_DERIVATION_TEXT)
    for unit in units:
        content = derive_sidecar_child_input_content(
            completion, unit.row["unit_ordinal"]
        )
        _verify_private_sidecar_child_input_publication(
            root,
            content.payload,
            content.sha256,
            _derive_publication_id(
                source.sha256, unit.row["unit_ordinal"], content.sha256
            ),
            source.sha256,
            unit.row["unit_ordinal"],
            content.ref,
        )
    head = specs[0]
    batch = SidecarChildRegistrationBatch(
        occurrence_id=derived.occurrence_id,
        parent_job_id=head.parent_job_identity.job_id,
        parent_job_fingerprint=head.parent_job_fingerprint,
        source_checkpoint=completion.checkpoint,
        units=units,
        authorization=authorization_tuple,
    )
    # The one writer handoff: the store deliberately exposes no public
    # accessor for the registration repository — the frozen d3c-family
    # surface guards hold ``CandidateStore``'s public names free of
    # every child-registration seam token — so this seam consumes the
    # store's private, once-per-open construction directly.
    outcome = (
        store._child_registration_repository.register_sidecar_child_job_batch(
            batch
        )
    )
    # The post-transaction strict decode of the persisted complete
    # batch against the genuine source — required before any receipt,
    # replay included, is ever returned.
    if (
        validate_sidecar_child_binding_evidence_rows(
            completion, [dict(row) for row in outcome.rows]
        )
        is None
    ):
        _reject(_PERSISTED_INVALID_TEXT)
    return _receipt(outcome)


# -- the derived per-unit evidence -------------------------------------------


def _derived_unit(
    spec, candidate, source, batch_unit_count: int
) -> SidecarChildRegistrationUnit:
    """Build one unit's exact expected evidence from the fresh batch.

    The initial ``DomainJob`` snapshot is rebuilt exactly as the
    policy built it — the projected c4d1 identity, the derived UTC
    instants, the fixed attempts, and the canonical input evidence —
    and proven byte-identical to the candidate's canonical snapshot
    bytes through the unchanged d3b encoder before any row value is
    accepted. Every row column is copied from the genuine spec, the
    fresh candidate, or the whole-batch source payload; nothing is
    caller-supplied.
    """

    child = DomainJob(
        identity=spec.job_identity,
        status=JobStatus.SCHEDULED,
        scheduled_at=candidate.scheduled_at,
        deadline_at=candidate.deadline_at,
        attempt_count=SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
        max_attempts=SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
        input_ref=candidate.input_ref,
        input_hash=candidate.input_hash,
        created_at=candidate.created_at,
    )
    try:
        snapshot = encode_sidecar_child_job_snapshot(child)
    except SidecarChildBindingEvidenceRejection:
        _reject(_DERIVATION_TEXT)
    if (
        snapshot.payload != candidate.snapshot_payload.payload
        or snapshot.sha256 != candidate.snapshot_payload.sha256
    ):
        _reject(_DERIVATION_TEXT)
    checkpoint = spec.checkpoint
    row = {
        "binding_schema_version": SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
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
        "batch_unit_count": batch_unit_count,
        "source_payload": source.payload,
        "source_payload_sha256": source.sha256,
        "envelope_payload": candidate.envelope_payload.payload,
        "envelope_fingerprint": candidate.envelope_payload.sha256,
        "child_job_snapshot": snapshot.payload,
        "child_job_fingerprint": snapshot.sha256,
        "child_created_at": child.created_at.isoformat(),
        "child_scheduled_at": child.scheduled_at.isoformat(),
        "child_deadline_at": child.deadline_at.isoformat(),
        "child_max_attempts": child.max_attempts,
        "child_input_ref": candidate.input_ref,
        "child_input_hash": candidate.input_hash,
        "child_input_payload": candidate.input_payload.payload,
        "child_input_payload_sha256": candidate.input_payload.sha256,
    }
    try:
        return SidecarChildRegistrationUnit(child_job=child, row=row)
    except ValueError:
        _reject(_DERIVATION_TEXT)


def _receipt(
    outcome: SidecarChildRegistrationStoreOutcome,
) -> SidecarChildRegistrationReceipt:
    """Assemble the one redacted receipt of a proven outcome."""

    try:
        return SidecarChildRegistrationReceipt(
            disposition=outcome.disposition,
            occurrence_id=outcome.occurrence_id,
            registered_at=outcome.registered_at,
            children=outcome.children,
            rows=outcome.rows,
        )
    except ValueError:
        _reject(_PERSISTED_INVALID_TEXT)


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe registration rejection."""

    raise SidecarChildRegistrationRejection(message) from None
