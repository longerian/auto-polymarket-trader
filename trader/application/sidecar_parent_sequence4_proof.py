"""V3-04V3d3c2 durable parent and sequence-4 read-only chain proof
composition.

One isolated small application composition over the frozen contract
``docs/architecture/2026-10-14-v3-04v3d3c2-parent-sequence4-chain-
proof-plan.md``: it wires the two already-frozen seams of this family
into one read-only flow — the existing c4d1/c4c2 genuine-source
validation handoff and the new narrow read-only durable parent
sequence-4 scene repository seam. A caller holding exactly one
genuine committed c4c2 ``SidecarSpawnCompletionResult`` may request
one bounded read-only proof that the persisted parent occurrence, the
complete parent job transition chain, the complete checkpoint chain,
and the exact persisted sequence-4 SPAWN ``COMPLETED`` source of that
completion agree, inside one completed SQLite read view. The returned
plain immutable proof distinguishes **head exactly sequence 4** from
**historical sequence 4 under a complete valid head 5–8** and may
expose the strictly decoded current parent status/attempt/lease as
observations. It is read-only evidence of one completed read view
only: it must never be labeled — and never serves — as new-write
permission, exact replay, registered children, schedulable, child
success, parent finish, or run GREEN, and a historical sequence-4
slot can never be fed back through it to mint a fresh c4c2 result or
new-write authority. A terminal, reclaimed, renewed, or lease-drifted
parent never retroactively erases the genuine immutable source: the
proof represents that state as the observed current parent facts,
never as current ownership. No policy decision or parent transition
is made here and the existing c4c2 head-4 completion rules are
unchanged. This module creates no binding or job row, exposes no
write API, performs no provider, Agent, clock, or network call, and
cannot be handed to a writer as authorization.

The genuine source alone scopes the read: the composition first
revalidates the completion through the unchanged c4d1 projector (which
invokes the existing c4c2 module-private genuine-result handoff)
before the port is touched at all — every forged, copied, subclassed,
zero-write, stripped, or otherwise non-genuine completion normalizes
to the one typed fixed-text rejection with zero port interaction —
then reads exactly one durable scene strictly by the occurrence id
derived from that projection. No caller-supplied occurrence,
checkpoint, parent, sequence, source bytes, count, or copied spec may
replace the genuine source: the public function accepts only the port
and the completion, the one-method port protocol carries no write
surface, and a hostile port attribute is normalized to the one fixed
typed rejection without any hostile text surviving a cause or
context. The one port read preserves the repository's exact typed
rejection, corruption, and unavailable **categories**, but the
injected port — unlike the repository — can construct those classes
over arbitrary value-bearing text, so no port-supplied exception
object ever propagates: each classified outcome is re-raised as a
fresh fixed value-free error of the same category outside the
handler, and every other port failure — unexpected persistence
subclasses and any callable that raises anything — is the one fixed
typed unavailable/read failure, all with cause and context
suppressed. The read
repository is strict, but the port itself is not the repository, so
before any proof leaves this composition the pure parent-constructor,
exact nested parent identity/error scalar contract, per-event
canonical fingerprint and kernel semantics, per-checkpoint canonical
fingerprint and derived id, transition-chain, checkpoint-chain, and
immutable parent fingerprint revalidations run again over the
returned scene's own values — a structurally shape-valid but
internally false scene, such as an empty event ledger under a RUNNING
parent, a reforged record digest, or an equal-content scalar
impostor, is typed fixed-text corruption and never a proof. Over the
proven scene the
composition independently compares the durable truths to the genuine
source: the immutable parent identity and stored registration
fingerprint must equal the genuine completion's, the complete
sequence-1/2/3 prefix must equal the genuine completion's carried
lineage — the sequence-1 anchored proof fields and the complete
sequence-2 and sequence-3 records **in full record equality including
their store-observed recorded metadata**, exactly as the unchanged
c4c2 writer requires them — and the persisted sequence-4 row must
equal the genuine checkpoint **in complete record equality including
the store-observed recorded metadata**, so a repeated digest or row
shape alone never proves the source. A valid prefix shorter than four
is no proof, and an otherwise valid but different sequence-4 source or
a changed predecessor fails closed; all are the typed fixed-text
corruption/mismatch category, never absence, a shorter prefix, or a
partial value. Malformed present data returned by a hostile port
normalizes to the same fixed category, and no exception object raised
under an injected scene value ever propagates: a corruption keeps its
distinct fixed message only when its text is exactly one of the
module's closed fixed-text constants, so no scene-level argument,
comparison, or attribute error — even one raising the typed classes
over hostile text — ever leaks. The repository's own typed failures
keep
their exact categories — malformed request or unregistered occurrence
rejection, present corruption, and the unavailable/uncertain read —
neither collapsed nor wrapped.

The module imports only the standard library, the public pure c4d1
projector and spec value, the public ``trader.jobs`` status, identity,
transition-kernel, and chain vocabularies, the persistence error
taxonomy, the public pure parent/checkpoint chain validators, the
canonical transition-fingerprint/kernel and checkpoint-identity
helpers, and the read repository's plain scene value contract. It
must not be imported by any scheduler, Agent, Product Control, CLI,
V2, or trading module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpec,
    project_sidecar_child_job_specs,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    ErrorClassification,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionResult,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
)
from trader.persistence.errors import (
    SidecarParentSequence4ReadCorruption,
    SidecarParentSequence4ReadRejection,
    SidecarParentSequence4ReadUnavailable,
)
from trader.persistence.job_events import (
    JobTransitionEventRecord,
    apply_job_transition,
    job_transition_semantic_fingerprint,
    validate_transition_chain,
)
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    derive_sidecar_checkpoint_id,
    sidecar_checkpoint_semantic_fingerprint,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_parent_sequence4_read import (
    SidecarParentSequence4DurableScene,
)

_PORT_ARGUMENT_TEXT = (
    "prove_sidecar_parent_sequence4_source requires one port carrying "
    "the read-only durable parent sequence-4 scene read of the "
    "isolated V3 store"
)

_NOT_GENUINE_SOURCE_TEXT = (
    "prove_sidecar_parent_sequence4_source requires one genuine "
    "committed spawn completion result minted by the completion "
    "service over proven durable facts; no durable scene is read"
)

_PARENT_MISMATCH_TEXT = (
    "the durable parent occurrence of the genuine completion's scene "
    "does not carry the completion's exact immutable parent identity "
    "and registration fingerprint; mismatch is never adopted or "
    "repaired"
)

_SHORT_PREFIX_TEXT = (
    "the persisted sidecar checkpoint ledger of the genuine "
    "completion's occurrence is a valid prefix shorter than the "
    "sequence-4 boundary; a shorter prefix is no proof and never a "
    "partial value"
)

_SOURCE_MISMATCH_TEXT = (
    "the persisted sequence-4 checkpoint row of the genuine "
    "completion's occurrence does not equal the genuine c4c2 "
    "checkpoint in complete record semantics down to recorded "
    "metadata; a different source is never adopted or repaired"
)

_LINEAGE_MISMATCH_TEXT = (
    "the persisted sequence-1/2/3 checkpoint prefix of the genuine "
    "completion's occurrence does not equal the complete carried "
    "lineage of that completion, recorded predecessor metadata "
    "included; a changed predecessor is source mismatch, never a proof"
)

_SCENE_INTEGRITY_TEXT = (
    "the durable parent sequence-4 scene returned for the genuine "
    "completion's occurrence fails its pure parent-constructor, "
    "exact nested parent identity/error contract, per-event canonical "
    "and kernel semantics, per-checkpoint canonical semantics, "
    "transition-chain, checkpoint-chain, or immutable parent "
    "fingerprint revalidation; internally inconsistent scene data is "
    "never proof and is never adopted or repaired"
)

_PORT_READ_FAILED_TEXT = (
    "the read-only durable parent sequence-4 scene read failed "
    "through the injected port; the read outcome is unknown and no "
    "proof is returned"
)

_PORT_REJECTED_TEXT = (
    "the read-only durable parent sequence-4 scene read rejected the "
    "request scope through the injected port; no proof is returned"
)

_PORT_CORRUPT_TEXT = (
    "the read-only durable parent sequence-4 scene read decoded "
    "present corruption through the injected port; no proof is "
    "returned"
)

#: Private sentinels marking the one port read's classified failure
#: outcome. Every fresh fixed-text error is raised only after the
#: handler has finished, so neither ``__cause__`` nor ``__context__``
#: can carry the port-supplied exception object or its text.
_PORT_REJECTED = object()
_PORT_CORRUPT = object()
_PORT_UNAVAILABLE = object()

_MALFORMED_SCENE_TEXT = (
    "the durable parent sequence-4 scene returned for the genuine "
    "completion's occurrence is malformed; corrupt or hostile data is "
    "never normalized, truncated, or repaired"
)

_PROOF_SHAPE_TEXT = (
    "the sidecar parent sequence-4 source proof requires one bounded "
    "exact occurrence id, one proof mode with its matching current "
    "checkpoint head, and exact parent status/attempt/lease "
    "observations"
)

#: The one closed whitelist of this module's own fixed comparison
#: texts. A corruption emerging from the comparison of injected scene
#: values keeps its distinct message only when the caught error's text
#: is exactly one of these value-free constants — a hostile scene can
#: raise the same typed class over arbitrary text, so nothing else is
#: ever propagated, and even a whitelisted message is re-raised as a
#: fresh error object outside the handler.
_KNOWN_COMPARISON_TEXTS = frozenset(
    {
        _PARENT_MISMATCH_TEXT,
        _SHORT_PREFIX_TEXT,
        _SOURCE_MISMATCH_TEXT,
        _LINEAGE_MISMATCH_TEXT,
        _SCENE_INTEGRITY_TEXT,
        _MALFORMED_SCENE_TEXT,
    }
)

#: The fixed checkpoint sequence of the one proven SPAWN COMPLETED
#: boundary, and the last sequence of the fixed chain above it.
_SPAWN_COMPLETION_SEQUENCE = 4
_CHAIN_LAST_SEQUENCE = len(SIDECAR_CHECKPOINT_SEQUENCE)

#: The fixed checkpoint sequence of the one SPAWN INTENT boundary the
#: carried genuine lineage binds.
_SPAWN_INTENT_SEQUENCE = 3


class SidecarParentSequence4SourceMode(StrEnum):
    """The closed classification of the proven sequence-4 slot.

    ``CURRENT_HEAD_SEQUENCE_4`` states that in the one completed read
    view the complete valid checkpoint chain ends exactly at the
    sequence-4 boundary carrying the genuine source.
    ``HISTORICAL_SEQUENCE_4`` states that the genuine sequence-4 row
    sits under a complete valid head 5–8 that later advanced past it.
    Neither member is write permission, exact replay, registered
    children, schedulable, child success, parent finish, or GREEN, and
    neither can be fed back to mint a fresh c4c2 result or new-write
    authority.
    """

    CURRENT_HEAD_SEQUENCE_4 = "current_head_sequence_4"
    HISTORICAL_SEQUENCE_4 = "historical_sequence_4"


@dataclass(frozen=True, slots=True, repr=False)
class SidecarParentSequence4SourceProof:
    """One plain immutable read-only sequence-4 source proof.

    Carries the derived occurrence id, the closed mode distinguishing
    the current head-4 boundary from a historical slot under a
    complete valid head 5–8, the observed current checkpoint head
    sequence, and the strictly decoded current parent
    status/attempt/lease observations of the one completed read view.
    The observations describe exactly that read view: a terminal,
    reclaimed, renewed, or drifted-lease parent is the proven current
    parent state, never current ownership, and a concurrent writer
    may advance before or after the view. The proof holds no
    capability, no checkpoint record, no claim token, and no writer
    method; direct construction is a pure shape fence only and a
    self-consistent value proves nothing about any durable store.
    """

    occurrence_id: str
    mode: SidecarParentSequence4SourceMode
    checkpoint_head_sequence: int
    parent_status: JobStatus
    parent_attempt_count: int
    parent_lease_owner: str | None
    parent_lease_until: datetime | None

    _REPR_TEXT = "<sidecar parent sequence-4 source proof>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError(_PROOF_SHAPE_TEXT)
        if type(self.mode) is not SidecarParentSequence4SourceMode:
            raise ValueError(_PROOF_SHAPE_TEXT)
        if type(self.checkpoint_head_sequence) is not int or not (
            _SPAWN_COMPLETION_SEQUENCE
            <= self.checkpoint_head_sequence
            <= _CHAIN_LAST_SEQUENCE
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if (self.mode is SidecarParentSequence4SourceMode.CURRENT_HEAD_SEQUENCE_4) != (
            self.checkpoint_head_sequence == _SPAWN_COMPLETION_SEQUENCE
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if type(self.parent_status) is not JobStatus:
            raise ValueError(_PROOF_SHAPE_TEXT)
        if type(self.parent_attempt_count) is not int or self.parent_attempt_count < 0:
            raise ValueError(_PROOF_SHAPE_TEXT)
        if (self.parent_lease_owner is None) != (self.parent_lease_until is None):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if self.parent_lease_owner is not None and (
            type(self.parent_lease_owner) is not str
            or not self.parent_lease_owner.strip()
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if self.parent_lease_until is not None and (
            type(self.parent_lease_until) is not datetime
            or type(self.parent_lease_until.tzinfo) is not timezone
            or self.parent_lease_until.utcoffset() != timedelta(0)
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarParentSequence4ProofPort(Protocol):
    """The one-method read-only port over the repository seam.

    Structurally satisfied by the isolated V3 store's read-only
    durable parent sequence-4 scene repository factory. The protocol
    deliberately carries no occurrence override, no checkpoint or
    parent input, and no write, claim, or dispatch method.
    """

    def read_durable_parent_sequence4_scene(
        self, occurrence_id: str
    ) -> SidecarParentSequence4DurableScene:
        """Return the occurrence's strictly decoded durable scene."""
        ...


def prove_sidecar_parent_sequence4_source(
    port: SidecarParentSequence4ProofPort,
    completion: object,
) -> SidecarParentSequence4SourceProof:
    """Prove one genuine completion's durable sequence-4 source.

    First revalidates the genuine c4c2 source through the existing
    c4d1/c4c2 handoff — the unchanged projector invoking the c4c2
    module-private genuine-result validation — so a forged, copied, or
    zero-write completion rejects with the typed fixed-secret-safe
    error before any port call. Then performs exactly one repository
    read strictly by the occurrence id derived from that projection —
    the read's typed rejection, corruption, and unavailable categories
    survive as fresh fixed value-free errors of the same classes while
    every other port failure, hostile value-bearing persistence
    exceptions included, normalizes to the fixed typed
    unavailable/read failure —
    reruns the pure parent transition-chain, checkpoint-chain, and
    immutable parent fingerprint revalidations plus the per-record
    canonical/kernel semantics and the exact nested parent contracts
    over the returned scene's own values, and independently compares
    the durable truths to the genuine source: the immutable parent
    identity and registration fingerprint, the complete carried
    sequence-1/2/3 lineage with its recorded predecessor metadata, and
    the persisted sequence-4 row in complete record equality with the
    genuine checkpoint including recorded metadata.
    Returns the plain immutable proof distinguishing the current head
    4 from a historical slot under a complete valid head 5–8, with the
    strictly decoded current parent status/attempt/lease as
    observations of that one read view. A valid prefix shorter than
    four, a different sequence-4 source, a changed carried predecessor,
    an internally inconsistent scene, parent or registration mismatch,
    and malformed or hostile scene data all fail closed as the typed
    fixed-text corruption/mismatch error — every corruption emerging
    from the comparison of injected scene values is a fresh fixed-text
    error whose distinct message survives only through the closed
    fixed-text whitelist; the port read's typed
    rejection, corruption, and unavailable failures keep their exact
    categories as fresh fixed-text errors, and every other port read
    failure is the fixed typed unavailable/read failure. Nothing is
    created, written, claimed, scheduled, replayed, or authorized, and
    no capability is returned.
    """
    # The genuine source is validated before the port is touched at
    # all: a forged completion rejects with zero port interaction, so a
    # hostile port attribute can never run, observe, or leak for it.
    # The projection both validates the source and derives the
    # occurrence id, the immutable parent identity/fingerprint, and
    # the exact sequence-4 checkpoint record, and no caller argument
    # can substitute any of them. The typed rejection is raised only
    # after the handler has finished, so the predecessor's own fixed
    # rejection never survives as a hidden context.
    spec = None
    try:
        spec = project_sidecar_child_job_specs(completion)[0]
    except Exception:
        spec = None
    if spec is None:
        _reject_request()
    reader = None
    try:
        candidate = getattr(port, "read_durable_parent_sequence4_scene", None)
        if callable(candidate):
            reader = candidate
    except Exception:
        reader = None
    if reader is None:
        # Raised after the handler: no hostile property error survives
        # as a hidden cause or context.
        raise TypeError(_PORT_ARGUMENT_TEXT) from None
    # Exactly one repository read. The read's typed rejection,
    # corruption, and unavailable **categories** survive, but the
    # injected port — unlike the repository — can construct those
    # classes over arbitrary value-bearing text, so no port-supplied
    # exception object ever propagates: each classified outcome is
    # re-raised as a fresh fixed value-free error of the same category,
    # and every other port failure — unexpected persistence subclasses
    # and any callable that raises anything — is the one fixed typed
    # unavailable/read failure. Every raise happens only after the
    # handler has finished, so neither a cause nor a context can carry
    # the port-supplied exception or its text.
    outcome: object = None
    try:
        scene = reader(spec.occurrence_id)
    except SidecarParentSequence4ReadRejection:
        outcome = _PORT_REJECTED
    except SidecarParentSequence4ReadCorruption:
        outcome = _PORT_CORRUPT
    except Exception:
        outcome = _PORT_UNAVAILABLE
    if outcome is _PORT_REJECTED:
        raise SidecarParentSequence4ReadRejection(_PORT_REJECTED_TEXT) from None
    if outcome is _PORT_CORRUPT:
        raise SidecarParentSequence4ReadCorruption(_PORT_CORRUPT_TEXT) from None
    if outcome is _PORT_UNAVAILABLE:
        raise SidecarParentSequence4ReadUnavailable(_PORT_READ_FAILED_TEXT) from None
    # Every comparison over the returned scene then runs under one
    # fence so no hostile property or comparison error can ever leak
    # as a cause or context.
    return _fenced(
        lambda: _prove_over_scene(scene, spec, completion),
        _MALFORMED_SCENE_TEXT,
    )


# -- the one comparison over the returned scene -------------------------------------


def _prove_over_scene(
    scene: SidecarParentSequence4DurableScene,
    spec: SidecarChildJobSpec,
    source: object,
) -> SidecarParentSequence4SourceProof:
    """Compare the one scene to the genuine source; classify the slot."""

    # Rerun the scene's own shape fence so hostile port data can never
    # reach the comparisons unproven.
    SidecarParentSequence4DurableScene.__post_init__(scene)
    parent = scene.parent_job
    # The read repository is strict, but a port — including a duck or
    # hostile port — is not the repository: before any proof leaves
    # this composition, the pure parent transition-chain and
    # checkpoint-chain validators, the per-record canonical and kernel
    # semantics of every returned event and checkpoint record, the
    # exact nested parent identity/error scalar contract, and the
    # immutable parent fingerprint recompute run again over the
    # returned scene's own values, so a structurally shape-valid but
    # internally false scene (an empty event ledger under a RUNNING
    # parent, a reforged record fingerprint the chain validators never
    # recompute, an equal-content scalar impostor, a drifted
    # fingerprint, a chain that does not bind this parent) is typed
    # fixed-text corruption and never a proof.
    _require(lambda: DomainJob.__post_init__(parent), _SCENE_INTEGRITY_TEXT)
    _require_exact_parent_identity(parent.identity)
    _require_exact_parent_error(parent)
    _require(
        lambda: _events_self_consistent(scene.transition_events),
        _SCENE_INTEGRITY_TEXT,
    )
    _require(
        lambda: validate_transition_chain(
            parent.identity.job_id, scene.transition_events, parent
        ),
        _SCENE_INTEGRITY_TEXT,
    )
    _require(
        lambda: _fingerprint_binds(scene, parent),
        _SCENE_INTEGRITY_TEXT,
    )
    _require(
        lambda: _checkpoints_self_consistent(scene.checkpoints),
        _SCENE_INTEGRITY_TEXT,
    )
    _require(
        lambda: validate_sidecar_checkpoint_chain(
            scene.checkpoints,
            occurrence_id=scene.occurrence_id,
            parent_job_id=parent.identity.job_id,
            parent_job=parent,
        ),
        _SCENE_INTEGRITY_TEXT,
    )
    if (
        parent.identity != spec.parent_job_identity
        or scene.parent_job_fingerprint != spec.parent_job_fingerprint
    ):
        _corrupt(_PARENT_MISMATCH_TEXT)
    checkpoints = scene.checkpoints
    if len(checkpoints) < _SPAWN_COMPLETION_SEQUENCE:
        _corrupt(_SHORT_PREFIX_TEXT)
    # The genuine completion carries its complete predecessor lineage:
    # the sequence-1 anchored proof fields (whose recorded time no
    # carried proof includes) and the complete sequence-2 and
    # sequence-3 records with their recorded metadata — exactly as the
    # unchanged c4c2 writer requires them. The durable prefix must
    # equal that carried lineage before the sequence-4 slot itself is
    # compared.
    if not _expected_prefix_binds(source, checkpoints):
        _corrupt(_LINEAGE_MISMATCH_TEXT)
    persisted = checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1]
    if persisted != spec.checkpoint:
        _corrupt(_SOURCE_MISMATCH_TEXT)
    head = len(checkpoints)
    mode = (
        SidecarParentSequence4SourceMode.CURRENT_HEAD_SEQUENCE_4
        if head == _SPAWN_COMPLETION_SEQUENCE
        else SidecarParentSequence4SourceMode.HISTORICAL_SEQUENCE_4
    )
    return SidecarParentSequence4SourceProof(
        occurrence_id=spec.occurrence_id,
        mode=mode,
        checkpoint_head_sequence=head,
        parent_status=parent.status,
        parent_attempt_count=parent.attempt_count,
        parent_lease_owner=parent.lease_owner,
        parent_lease_until=parent.lease_until,
    )


def _expected_prefix_binds(
    source: object,
    checkpoints,
) -> bool:
    """Whether the durable prefix equals the carried genuine lineage.

    Binds the prefix exactly as the unchanged c4c2 completion service
    does: the sequence-1 PREPARE intent matches the carried proof's
    id/fingerprint/keys/evidence and already-recomputed semantics —
    its store-observed recorded time is not carried by the proof and
    is never claimed as an anchored expectation — while the complete
    sequence-2 and sequence-3 records, recorded times included, equal
    the exact carried predecessor records of the genuine completion.
    """

    intent_result = source.inventory.spawn_intent_result
    prepare_completion = intent_result.prepare_completion
    completion_proof = prepare_completion.proof
    intent = checkpoints[0]
    if (
        intent.phase is not SidecarPhase.PREPARE
        or intent.kind is not SidecarCheckpointKind.INTENT
        or intent.checkpoint_id != completion_proof.intent_checkpoint_id
        or intent.semantic_fingerprint != completion_proof.intent_fingerprint
        or intent.idempotency_key != completion_proof.intent_idempotency_key
        or intent.operation_key != completion_proof.operation_key
        or intent.evidence != completion_proof.evidence
    ):
        return False
    completed = checkpoints[_SPAWN_INTENT_SEQUENCE - 2]
    if (
        completed.sequence != _SPAWN_INTENT_SEQUENCE - 1
        or completed.phase is not SidecarPhase.PREPARE
        or completed.kind is not SidecarCheckpointKind.COMPLETED
        or completed != prepare_completion.checkpoint
    ):
        return False
    spawn_intent = checkpoints[_SPAWN_INTENT_SEQUENCE - 1]
    if (
        spawn_intent.sequence != _SPAWN_INTENT_SEQUENCE
        or spawn_intent.phase is not SidecarPhase.SPAWN
        or spawn_intent.kind is not SidecarCheckpointKind.INTENT
        or spawn_intent != intent_result.checkpoint
    ):
        return False
    return True


def _fingerprint_binds(
    scene: SidecarParentSequence4DurableScene, parent: DomainJob
) -> None:
    """Fail unless the scene's stored fingerprint recomputes from the
    returned parent snapshot."""

    if daily_review_sidecar_parent_fingerprint(parent) != (
        scene.parent_job_fingerprint
    ):
        raise ValueError(_SCENE_INTEGRITY_TEXT)


def _require_exact_parent_identity(identity: object) -> None:
    """Require the exact nested parent-identity value contract.

    ``DomainJob.__post_init__`` only requires an identity *instance*
    and ``JobIdentity``'s own text checks are ``isinstance``-based, so
    an equal-content scalar impostor — for example a ``str`` subclass
    ``subject_id`` — survives every content comparison, the canonical
    parent fingerprint, and the chain validators. This boundary reruns
    the public pure identity constructor and then requires every
    nested scalar's exact built-in class — the c4c2 durable-scene
    idiom — so the impostor rejects as typed fixed-text corruption
    before any comparison, classification, or proof.
    """

    if type(identity) is not JobIdentity:
        _corrupt(_SCENE_INTEGRITY_TEXT)
    constructor_ok = True
    try:
        JobIdentity.__post_init__(identity)
    except Exception:
        constructor_ok = False
    if not constructor_ok or (
        type(identity.job_id) is not str
        or type(identity.job_type) is not str
        or type(identity.subject_type) is not JobSubjectType
        or type(identity.subject_id) is not str
        or type(identity.idempotency_key) is not str
    ):
        _corrupt(_SCENE_INTEGRITY_TEXT)


def _require_exact_parent_error(job: DomainJob) -> None:
    """Require the exact optional nested parent error classification.

    ``DomainJob.__post_init__`` checks the optional
    ``error_classification`` only by object class, so a reflectively
    malformed nested value still passes the parent constructor and
    every content comparison. This boundary requires the exact public
    :class:`ErrorClassification` value whenever one is present and
    reruns its public constructor, normalizing every failure to the
    fixed integrity corruption category. A genuinely terminal parent
    carrying a well-formed classification stays valid scene truth.
    """

    error_classification = job.error_classification
    if error_classification is None:
        return
    if type(error_classification) is not ErrorClassification:
        _corrupt(_SCENE_INTEGRITY_TEXT)
    constructor_ok = True
    try:
        ErrorClassification.__post_init__(error_classification)
    except Exception:
        constructor_ok = False
    if not constructor_ok:
        _corrupt(_SCENE_INTEGRITY_TEXT)


def _events_self_consistent(events) -> None:
    """Reprove every returned event record's own complete semantics.

    The pure chain validator proves anchor, adjacency, identity,
    continuity, and head agreement, but it never recomputes any
    record's own canonical fingerprint nor replays the kernel over its
    frozen prior/command pair. This boundary reruns each record's
    frozen constructors — the record, its command, its result, and
    both embedded snapshots — re-derives the command's canonical
    semantic fingerprint, and replays the unchanged B2 kernel,
    requiring the originally recorded fingerprint and result exactly:
    a reforged digest or kernel-false result beside an intact chain
    can never prove anything.
    """

    for record in events:
        JobTransitionEventRecord.__post_init__(record)
        JobTransition.__post_init__(record.command)
        JobTransitionResult.__post_init__(record.result)
        DomainJob.__post_init__(record.prior_job)
        DomainJob.__post_init__(record.result.job)
        if job_transition_semantic_fingerprint(record.command) != (record.fingerprint):
            raise ValueError(_SCENE_INTEGRITY_TEXT)
        if apply_job_transition(record.prior_job, record.command) != record.result:
            raise ValueError(_SCENE_INTEGRITY_TEXT)


def _checkpoints_self_consistent(checkpoints) -> None:
    """Reprove every returned checkpoint record's own semantics.

    The pure chain validator proves the fixed order, lineage links,
    and attempt bounds, but it never recomputes any record's own
    semantic fingerprint or derived id. This boundary reruns each
    record's and evidence ref's frozen constructors and re-derives
    both canonical identities through the public pure helpers, so a
    reforged digest or id beside an intact chain shape can never prove
    anything.
    """

    for record in checkpoints:
        SidecarCheckpointRecord.__post_init__(record)
        for evidence in record.evidence:
            SidecarEvidenceRef.__post_init__(evidence)
        fingerprint = sidecar_checkpoint_semantic_fingerprint(
            occurrence_id=record.occurrence_id,
            parent_job_id=record.parent_job_id,
            sequence=record.sequence,
            phase=record.phase,
            kind=record.kind,
            operation_key=record.operation_key,
            authorized_attempt_count=record.authorized_attempt_count,
            occurred_at=record.occurred_at,
            predecessor_checkpoint_id=record.predecessor_checkpoint_id,
            predecessor_fingerprint=record.predecessor_fingerprint,
            evidence=record.evidence,
        )
        derived_id = derive_sidecar_checkpoint_id(
            record.occurrence_id, record.idempotency_key, fingerprint
        )
        if (
            fingerprint != record.semantic_fingerprint
            or derived_id != record.checkpoint_id
        ):
            raise ValueError(_SCENE_INTEGRITY_TEXT)


# -- shared fixed helpers ------------------------------------------------------------


def _fenced(step, text: str) -> SidecarParentSequence4SourceProof:
    """Run the comparison fence; normalize every emerging failure.

    No exception object raised under an injected scene value ever
    propagates — a hostile scene can raise the composition's own typed
    corruption class over arbitrary value-bearing text from any
    attribute access, constructor, or comparison. A caught corruption
    keeps its distinct fixed message only when its text is exactly one
    of the closed :data:`_KNOWN_COMPARISON_TEXTS` constants; every
    other failure — whitelisted texts included — is re-raised as a
    fresh fixed-text error of the same category, raised only after the
    handler has finished so neither a cause nor a context can carry
    the caught exception or its text.
    """

    known_text: str | None = None
    try:
        return step()
    except SidecarParentSequence4ReadCorruption as typed:
        rendered: str | None = None
        try:
            rendered = str(typed)
        except Exception:
            rendered = None
        if rendered is not None and rendered in _KNOWN_COMPARISON_TEXTS:
            known_text = rendered
    except Exception:
        known_text = None
    raise SidecarParentSequence4ReadCorruption(
        known_text if known_text is not None else text
    ) from None


def _require(step, text: str) -> None:
    """Run one pure integrity step; normalize every failure.

    The thunk performs no SQL and grants no authority: only present
    scene-data failures reach this fence. The typed fixed-text
    corruption is raised only after the handler has finished, so
    neither ``__cause__`` nor ``__context__`` can carry the underlying
    value-bearing rejection into any traceback or log rendering.
    """

    failed = False
    try:
        step()
    except Exception:
        failed = True
    if failed:
        _corrupt(text)


def _reject_request() -> NoReturn:
    """Raise the typed fixed-secret-safe request rejection."""

    raise SidecarParentSequence4ReadRejection(_NOT_GENUINE_SOURCE_TEXT) from None


def _corrupt(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe corruption/mismatch error."""

    raise SidecarParentSequence4ReadCorruption(message) from None
