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
context. Over the returned scene the composition independently
compares the durable truths to the genuine source: the immutable
parent identity and stored registration fingerprint must equal the
genuine completion's, and the persisted sequence-4 row must equal the
genuine checkpoint **in complete record equality including the
store-observed recorded metadata** — so a repeated digest or row
shape alone never proves the source — while its carried
predecessor/parent lineage is bound transitively by that equality
plus the repository's already-proven fixed-order chain linkage. A
valid prefix shorter than four is no proof, and an otherwise valid
but different sequence-4 source fails closed; both are the typed
fixed-text corruption/mismatch category, never absence, a shorter
prefix, or a partial value. Malformed present data returned by a
hostile port normalizes to the same fixed category so no scene-level
argument or comparison error ever leaks. The repository's own typed
failures keep their exact categories — malformed request or
unregistered occurrence rejection, present corruption, and the
unavailable/uncertain read — neither collapsed nor wrapped.

The module imports only the standard library, the public pure c4d1
projector and spec value, the public ``trader.jobs`` status and chain
vocabularies, the persistence error taxonomy, and the read
repository's plain scene value contract. It must not be imported by
any scheduler, Agent, Product Control, CLI, V2, or trading module.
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
from trader.jobs import SIDECAR_CHECKPOINT_SEQUENCE, JobStatus
from trader.persistence.errors import (
    SidecarParentSequence4ReadCorruption,
    SidecarParentSequence4ReadRejection,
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

#: The fixed checkpoint sequence of the one proven SPAWN COMPLETED
#: boundary, and the last sequence of the fixed chain above it.
_SPAWN_COMPLETION_SEQUENCE = 4
_CHAIN_LAST_SEQUENCE = len(SIDECAR_CHECKPOINT_SEQUENCE)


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
    read strictly by the occurrence id derived from that projection,
    and independently compares the durable truths to the genuine
    source: the immutable parent identity and registration
    fingerprint, and the persisted sequence-4 row in complete record
    equality with the genuine checkpoint including recorded metadata.
    Returns the plain immutable proof distinguishing the current head
    4 from a historical slot under a complete valid head 5–8, with the
    strictly decoded current parent status/attempt/lease as
    observations of that one read view. A valid prefix shorter than
    four, a different sequence-4 source, parent or registration
    mismatch, and malformed or hostile scene data all fail closed as
    the typed fixed-text corruption/mismatch error; the repository's
    own typed rejection, corruption, and unavailable failures keep
    their exact categories. Nothing is created, written, claimed,
    scheduled, replayed, or authorized, and no capability is returned.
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
    # Exactly one repository read; its own typed categories propagate
    # unchanged. Every comparison over the returned scene then runs
    # under one fence so no hostile property or comparison error can
    # ever leak as a cause or context.
    scene = reader(spec.occurrence_id)
    return _fenced(lambda: _prove_over_scene(scene, spec), _MALFORMED_SCENE_TEXT)


# -- the one comparison over the returned scene -------------------------------------


def _prove_over_scene(
    scene: SidecarParentSequence4DurableScene, spec: SidecarChildJobSpec
) -> SidecarParentSequence4SourceProof:
    """Compare the one scene to the genuine spec; classify the slot."""

    # Rerun the scene's own shape fence so hostile port data can never
    # reach the comparisons unproven.
    SidecarParentSequence4DurableScene.__post_init__(scene)
    parent = scene.parent_job
    if (
        parent.identity != spec.parent_job_identity
        or scene.parent_job_fingerprint != spec.parent_job_fingerprint
    ):
        _corrupt(_PARENT_MISMATCH_TEXT)
    checkpoints = scene.checkpoints
    if len(checkpoints) < _SPAWN_COMPLETION_SEQUENCE:
        _corrupt(_SHORT_PREFIX_TEXT)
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


# -- shared fixed helpers ------------------------------------------------------------


def _fenced(step, text: str) -> SidecarParentSequence4SourceProof:
    """Run the comparison fence; normalize every foreign failure.

    The composition's own typed corruption/mismatch failures re-raise
    unchanged (a bare re-raise mutates neither cause nor context);
    every other failure inside the comparison — a hostile scene
    property, constructor, or equality raising — normalizes to the one
    typed fixed-text corruption raised only after the handler has
    finished, so no hostile text survives a cause or context.
    """

    try:
        return step()
    except SidecarParentSequence4ReadCorruption:
        raise
    except Exception:
        pass
    _corrupt(text)


def _reject_request() -> NoReturn:
    """Raise the typed fixed-secret-safe request rejection."""

    raise SidecarParentSequence4ReadRejection(_NOT_GENUINE_SOURCE_TEXT) from None


def _corrupt(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe corruption/mismatch error."""

    raise SidecarParentSequence4ReadCorruption(message) from None
