"""V3-04V3d3c4a unified parent, binding, and child structural read
proof composition.

One isolated small application composition over the frozen contract
``docs/architecture/2026-10-15-v3-04v3d3c4a-unified-structural-read-
plan.md``: it wires the two already-frozen seams of this family into
one read-only flow — the existing c4d1/d3b genuine-source validation
handoff and the new narrow read-only durable unified structural scene
repository seam. A caller holding exactly one genuine committed c4c2
``SidecarSpawnCompletionResult`` may request one bounded read-only
proof that, inside one completed SQLite read view, the registered
occurrence, the complete parent job transition chain, the complete
checkpoint chain, the exact persisted sequence-4 SPAWN ``COMPLETED``
source of that completion, the complete occurrence-scoped child-binding
batch, and every bound child's current projection and complete bounded
transition ledger all structurally reconstruct against that genuine
source. The returned plain immutable proof distinguishes **head
exactly sequence 4** from **historical sequence 4 under a complete
valid head 5–8** and carries only bounded parent and per-child
observations of that one completed read view. Later parent/child
status, attempt and lease values are observations only: it is never
child success, schedulability, output validity, or policy
authorization, and no status is ever transformed into a parent finish
or run GREEN decision. The result is read-only evidence of one
completed read view only: it is not a durable registration verdict, an
exact replay resolver, a claim/lease write fence, a policy
authorization, or a writer/capability, it cannot be handed to a writer
as authorization, and a completed read view provides no fence against
a writer committing afterward. This module creates no binding or job
row, exposes no write API, performs no provider, Agent, clock, or
network call, and never calls the d3c1, d3c2, or d3c3 public readers
in sequence or combines their separately committed results: the one
repository seam it composes owns the single ``BEGIN``/``COMMIT`` read
transaction that already covers every parent, checkpoint, binding, and
child query.

The genuine source alone scopes the read: the composition first
revalidates the completion through the unchanged c4d1 projector (which
invokes the existing c4c2 module-private genuine-result handoff)
before the port is touched at all — every forged, copied, subclassed,
zero-write, stripped, or otherwise non-genuine completion normalizes
to the one typed fixed-text rejection with zero port interaction —
then reads exactly one durable unified scene strictly by the
occurrence id derived from that projection. No caller-supplied
occurrence, parent, sequence, checkpoint, binding subset, job id,
initial snapshot, policy, row, identity, or envelope may override that
genuine source: the public function accepts only the port and the
completion, the one-method port protocol carries no write surface,
and a hostile port attribute is normalized to the one fixed typed
rejection without any hostile text surviving a cause or context. The
one port read preserves the repository's exact typed rejection,
corruption, and unavailable **categories**, but the injected port —
unlike the repository — can construct those classes over arbitrary
value-bearing text, so no port-supplied exception object ever
propagates: each classified outcome is re-raised as a fresh fixed
value-free error of the same category outside the handler, and every
other port failure — unexpected persistence subclasses and any
callable that raises anything — is the one fixed typed
unavailable/read failure, all with cause and context suppressed. A
``None`` scene is returned only for a successfully read registered
occurrence with zero present binding rows; a partial or malformed
present batch can never become absence.

The read repository is strict, but the port itself is not the
repository, so before any proof leaves this composition the frozen
scene contract and the complete predecessor semantics run again over
the returned scene's own values, reusing — never duplicating — the
existing c2/c3 pure checks: the pure parent-constructor, exact nested
parent identity/error scalar contract, per-event canonical fingerprint
and kernel semantics, per-checkpoint canonical fingerprint and derived
id, transition-chain, checkpoint-chain, and immutable parent
fingerprint revalidations, and the per-child complete exact shape
contract over every event record, its command, its result, and both
embedded snapshots, projection included — a structurally shape-valid
but internally false scene, such as an empty parent event ledger under
a RUNNING parent, a reforged record digest, a kernel-false recorded
result, or an equal-content scalar impostor inside a projection or an
embedded event, command, or result value, is typed fixed-text
corruption and never a proof. Over the proven scene the composition
then proves the durable truths against the genuine source: the
immutable parent identity and stored registration fingerprint, the
complete carried sequence-1/2/3 lineage with its recorded predecessor
metadata, the persisted sequence-4 row in complete record equality
including recorded metadata, the complete binding batch through the
existing unchanged d3b structural validator — every BLOB independently
decoded under the canonical UTF-8 JSON profile, all four digests
recomputed, every redundant column and the complete 1..64 canonical
membership checked — and, per child, that the ledger is anchored at
the **exact initial SCHEDULED ``DomainJob`` snapshot encoded in its
binding**, that sequences are exactly 1..n, that snapshots continue
without a gap, and that the head equals the current strictly decoded
projection; an empty event ledger is valid only when the current
projection equals the bound initial SCHEDULED snapshot. Malformed
present data returned by a hostile port normalizes to the fixed
corruption category, and no exception object raised under an injected
scene value ever propagates: a corruption keeps its distinct fixed
message only when its text is exactly one of the module's closed
fixed-text constants. The repository's own typed failures keep their
exact categories — malformed request or unregistered occurrence
rejection, present corruption including the oversized no-proof
unsupported-history outcome, and the unavailable/uncertain read —
neither collapsed nor wrapped.

The module imports only the standard library, the public pure c4d1
projector, the public pure d3b canonical complete-batch validator, the
public and module-private pure c2/c3 source/initial-snapshot checks
with their exact-class fences (the established family handoff, never
a weaker duplicate), the public ``trader.jobs`` status and
chain vocabularies, the persistence error taxonomy, the public pure
transition and checkpoint chain validators, and the read repository's
plain scene value contract. It must not be imported by any scheduler,
Agent, Product Control, CLI, V2, or trading module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import NoReturn, Protocol

from trader.application.sidecar_child_binding_evidence import (
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_chain_proof import (
    SidecarChildChainObservation,
    _bound_initial_snapshot,
    _child_scene_self_consistent,
    _derive_sidecar_child_event_head_fingerprint,
)
from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpec,
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_parent_sequence4_proof import (
    SidecarParentSequence4SourceMode,
    _checkpoints_self_consistent,
    _events_self_consistent,
    _expected_prefix_binds,
    _fingerprint_binds,
    _require_exact_parent_error,
    _require_exact_parent_identity,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobStatus,
)
from trader.persistence.errors import (
    SidecarUnifiedReadCorruption,
    SidecarUnifiedReadRejection,
    SidecarUnifiedReadUnavailable,
)
from trader.persistence.job_events import validate_transition_chain
from trader.persistence.sidecar_checkpoint import validate_sidecar_checkpoint_chain
from trader.persistence.sidecar_unified_scene_read import (
    SidecarUnifiedDurableScene,
)

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

_PORT_ARGUMENT_TEXT = (
    "prove_sidecar_unified_structural_view requires one port carrying "
    "the read-only durable unified scene read of the isolated V3 store"
)

_NOT_GENUINE_SOURCE_TEXT = (
    "prove_sidecar_unified_structural_view requires one genuine "
    "committed spawn completion result minted by the completion "
    "service over proven durable facts; no durable scene is read"
)

_PARENT_MISMATCH_TEXT = (
    "the durable parent occurrence of the genuine completion's unified "
    "scene does not carry the completion's exact immutable parent "
    "identity and registration fingerprint; mismatch is never adopted "
    "or repaired"
)

_SHORT_PREFIX_TEXT = (
    "the persisted sidecar checkpoint ledger of the genuine "
    "completion's unified scene is a valid prefix shorter than the "
    "sequence-4 boundary; a shorter prefix is no proof and never a "
    "partial value"
)

_SOURCE_MISMATCH_TEXT = (
    "the persisted sequence-4 checkpoint row of the genuine "
    "completion's unified scene does not equal the genuine c4c2 "
    "checkpoint in complete record semantics down to recorded "
    "metadata; a different source is never adopted or repaired"
)

_LINEAGE_MISMATCH_TEXT = (
    "the persisted sequence-1/2/3 checkpoint prefix of the genuine "
    "completion's unified scene does not equal the complete carried "
    "lineage of that completion, recorded predecessor metadata "
    "included; a changed predecessor is source mismatch, never a proof"
)

_BATCH_MISMATCH_TEXT = (
    "the persisted child-job binding rows of the genuine completion's "
    "unified scene are present but do not structurally reconstruct "
    "against that genuine source; corrupt rows are never normalized, "
    "truncated, or repaired"
)

_ANCHOR_MISMATCH_TEXT = (
    "a persisted child transition-event ledger of the genuine "
    "completion's unified scene is not anchored at the exact initial "
    "scheduled DomainJob snapshot encoded in its binding, does not "
    "continue as the complete ordered chain whose head equals the "
    "current projection, or carries an empty ledger beside a drifted "
    "projection; mismatch is never adopted or repaired"
)

_SCENE_INTEGRITY_TEXT = (
    "the durable unified scene returned for the genuine completion's "
    "occurrence fails its frozen scene contract, exact nested parent "
    "or child identity/error contract, per-record canonical and kernel "
    "semantics, per-checkpoint canonical semantics, transition-chain, "
    "checkpoint-chain, immutable parent fingerprint, or per-child "
    "binding correlation revalidation; internally inconsistent scene "
    "data is never proof and is never adopted or repaired"
)

_PORT_READ_FAILED_TEXT = (
    "the read-only durable unified scene read failed through the "
    "injected port; the read outcome is unknown and no proof is "
    "returned"
)

_PORT_REJECTED_TEXT = (
    "the read-only durable unified scene read rejected the request "
    "scope through the injected port; no proof is returned"
)

_PORT_CORRUPT_TEXT = (
    "the read-only durable unified scene read decoded present "
    "corruption through the injected port; no proof is returned"
)

#: Private sentinels marking the one port read's classified failure
#: outcome. Every fresh fixed-text error is raised only after the
#: handler has finished, so neither ``__cause__`` nor ``__context__``
#: can carry the port-supplied exception object or its text.
_PORT_REJECTED = object()
_PORT_CORRUPT = object()
_PORT_UNAVAILABLE = object()

_MALFORMED_SCENE_TEXT = (
    "the durable unified scene returned for the genuine completion's "
    "occurrence is malformed; corrupt or hostile data is never "
    "normalized, truncated, or repaired"
)

_PROOF_SHAPE_TEXT = (
    "the sidecar unified structural source proof requires one bounded "
    "exact occurrence id, one proof mode with its matching current "
    "checkpoint head, one bounded batch cardinality, exact parent "
    "status/attempt/lease observations, and one bounded per-child "
    "observation per batch unit in canonical ordinal order"
)

#: The one closed whitelist of this module's own fixed comparison
#: texts. A corruption emerging from the comparison of injected scene
#: values keeps its distinct fixed message only when the caught error's
#: text is exactly one of these value-free constants — a hostile scene
#: can raise the same typed class over arbitrary text, so nothing else
#: is ever propagated, and even a whitelisted message is re-raised as a
#: fresh error object outside the handler.
_KNOWN_COMPARISON_TEXTS = frozenset(
    {
        _PARENT_MISMATCH_TEXT,
        _SHORT_PREFIX_TEXT,
        _SOURCE_MISMATCH_TEXT,
        _LINEAGE_MISMATCH_TEXT,
        _BATCH_MISMATCH_TEXT,
        _ANCHOR_MISMATCH_TEXT,
        _SCENE_INTEGRITY_TEXT,
        _MALFORMED_SCENE_TEXT,
    }
)

#: The fixed checkpoint sequence of the one proven SPAWN COMPLETED
#: boundary, and the last sequence of the fixed chain above it.
_SPAWN_COMPLETION_SEQUENCE = 4
_CHAIN_LAST_SEQUENCE = len(SIDECAR_CHECKPOINT_SEQUENCE)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarUnifiedStructuralSourceProof:
    """One plain immutable read-only unified structural proof.

    Carries the derived occurrence id, the closed mode distinguishing
    the current head-4 boundary from a historical slot under a
    complete valid head 5–8, the observed current checkpoint head
    sequence, the validated batch cardinality, the strictly decoded
    current parent status/attempt/lease observations, and one bounded
    per-child observation per batch unit in canonical ordinal order —
    all describing exactly the one completed read view. The proof is
    **UNTRUSTED read-view structural evidence only**: it holds no
    writer or capability, and it is never a durable registration
    verdict, an exact replay resolver, a claim/lease write fence, a
    policy authorization, a schedulability verdict, a child success, a
    parent finish, or a run GREEN claim. A historical sequence-4
    source never mints new-write permission. Direct construction is a
    pure shape fence only and a self-consistent value proves nothing
    about any durable store.
    """

    occurrence_id: str
    mode: SidecarParentSequence4SourceMode
    checkpoint_head_sequence: int
    batch_unit_count: int
    parent_status: JobStatus
    parent_attempt_count: int
    parent_lease_owner: str | None
    parent_lease_until: datetime | None
    children: tuple[SidecarChildChainObservation, ...]

    _REPR_TEXT = "<sidecar unified structural source proof>"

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
        if (
            type(self.batch_unit_count) is not int
            or not 1 <= self.batch_unit_count <= _MAX_BATCH_UNITS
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
        if (
            type(self.children) is not tuple
            or len(self.children) != self.batch_unit_count
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        ordinals: list[int] = []
        for observation in self.children:
            if type(observation) is not SidecarChildChainObservation:
                raise ValueError(_PROOF_SHAPE_TEXT)
            ordinals.append(observation.unit_ordinal)
        if ordinals != list(range(1, self.batch_unit_count + 1)):
            raise ValueError(_PROOF_SHAPE_TEXT)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarUnifiedStructuralProofPort(Protocol):
    """The one-method read-only port over the repository seam.

    Structurally satisfied by the isolated V3 store's read-only
    durable unified scene repository factory. The protocol
    deliberately carries no occurrence override, no parent, binding,
    child, or snapshot input, and no write, claim, or dispatch method.
    """

    def read_durable_unified_scene(
        self, occurrence_id: str
    ) -> SidecarUnifiedDurableScene | None:
        """Return the occurrence's strictly decoded unified scene."""
        ...


def prove_sidecar_unified_structural_view(
    port: SidecarUnifiedStructuralProofPort,
    completion: object,
) -> SidecarUnifiedStructuralSourceProof | None:
    """Prove one genuine completion's unified durable structural view.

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
    unavailable/read failure — and reruns the frozen scene contract,
    the exact nested parent and child identity/error contracts, and
    the per-record canonical fingerprint and kernel semantics over the
    returned scene's own values. Over the proven scene it proves the
    immutable parent identity and registration fingerprint, the
    complete carried sequence-1/2/3 lineage with its recorded
    predecessor metadata, the persisted sequence-4 row in complete
    record equality including recorded metadata, the complete binding
    batch through the existing unchanged d3b structural validator,
    and, per child, that the ledger is anchored at the exact initial
    SCHEDULED ``DomainJob`` snapshot encoded in its binding with exact
    1..n sequences, gapless snapshot continuity, and a head equal to
    the current strictly decoded projection; an empty ledger is valid
    only when the projection equals the bound initial snapshot.
    Returns ``None`` only for a successfully read registered occurrence
    with zero present binding rows, and otherwise the plain immutable
    proof distinguishing the current head 4 from a historical slot
    under a complete valid head 5–8, whose parent and per-child values
    are bounded observations of that one read view only. Malformed,
    internally inconsistent, cross-wired, or hostile scene data — and
    a present batch that fails the d3b validation — all fail closed as
    the typed fixed-text corruption/mismatch error, every corruption
    emerging from the comparison of injected scene values being a
    fresh fixed-text error whose distinct message survives only through
    the closed fixed-text whitelist. Nothing is created, written,
    claimed, scheduled, replayed, or authorized, and no capability is
    returned; this composition never calls the d3c1, d3c2, or d3c3
    public readers in sequence and never joins their separately
    committed results into an alleged single snapshot.
    """
    # The genuine source is validated before the port is touched at
    # all: a forged completion rejects with zero port interaction, so a
    # hostile port attribute can never run, observe, or leak for it.
    # The projection both validates the source and derives the
    # occurrence id, and no caller argument can substitute it. The
    # typed rejection is raised only after the handler has finished,
    # so the predecessor's own fixed rejection never survives as a
    # hidden context.
    spec = None
    try:
        spec = project_sidecar_child_job_specs(completion)[0]
    except Exception:
        spec = None
    if spec is None:
        _reject_request()
    reader = None
    try:
        candidate = getattr(port, "read_durable_unified_scene", None)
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
    except SidecarUnifiedReadRejection:
        outcome = _PORT_REJECTED
    except SidecarUnifiedReadCorruption:
        outcome = _PORT_CORRUPT
    except Exception:
        outcome = _PORT_UNAVAILABLE
    if outcome is _PORT_REJECTED:
        raise SidecarUnifiedReadRejection(_PORT_REJECTED_TEXT) from None
    if outcome is _PORT_CORRUPT:
        raise SidecarUnifiedReadCorruption(_PORT_CORRUPT_TEXT) from None
    if outcome is _PORT_UNAVAILABLE:
        raise SidecarUnifiedReadUnavailable(_PORT_READ_FAILED_TEXT) from None
    # Zero present binding rows over the successfully read registered
    # occurrence is the one absence result; every present batch —
    # partial, malformed, or hostile included — flows into the fenced
    # comparison and can never become absence.
    if scene is None:
        return None
    # Every comparison over the returned scene then runs under one
    # fence so no hostile property or comparison error can ever leak
    # as a cause or context.
    return _fenced(
        lambda: _prove_over_scene(scene, spec, completion),
        _MALFORMED_SCENE_TEXT,
    )


# -- the one comparison over the returned scene -------------------------------------


def _prove_over_scene(
    scene: SidecarUnifiedDurableScene,
    spec: SidecarChildJobSpec,
    source: object,
) -> SidecarUnifiedStructuralSourceProof:
    """Compare the one unified scene to the genuine source; observe."""

    # Rerun the scene's own shape fence — the bounded parallel
    # row/child tuples, the sidecar parent contract, and every
    # per-record occurrence/parent/sequence and projection/ledger
    # identity agreement included — so hostile port data can never
    # reach the comparisons unproven.
    SidecarUnifiedDurableScene.__post_init__(scene)
    parent = scene.parent_job
    # The read repository is strict, but a port — including a duck or
    # hostile port — is not the repository: before any proof leaves
    # this composition, the complete c2 parent semantics and the
    # complete c3 child semantics run again over the returned scene's
    # own values, so a structurally shape-valid but internally false
    # scene (an empty parent event ledger under a RUNNING parent, a
    # reforged record fingerprint the chain validators never recompute,
    # a kernel-false result, an equal-content scalar impostor, a
    # drifted fingerprint, a chain that does not bind this parent) is
    # typed fixed-text corruption and never a proof.
    _require(lambda: DomainJob.__post_init__(parent), _SCENE_INTEGRITY_TEXT)
    _require_exact_parent_identity(parent.identity)
    _require_exact_parent_error(parent)
    _require(
        lambda: _events_self_consistent(scene.parent_transition_events),
        _SCENE_INTEGRITY_TEXT,
    )
    _require(
        lambda: validate_transition_chain(
            parent.identity.job_id, scene.parent_transition_events, parent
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
    for child in scene.children:
        _require(
            lambda: _child_scene_self_consistent(child),
            _SCENE_INTEGRITY_TEXT,
        )
    # The parent truths against the genuine source: the immutable
    # parent identity and registration fingerprint, then the complete
    # carried sequence-1/2/3 lineage — the sequence-1 anchored proof
    # fields and the complete sequence-2 and sequence-3 records in
    # full record equality including their store-observed recorded
    # metadata — and the persisted sequence-4 row in complete record
    # equality with the genuine checkpoint including recorded metadata.
    if (
        parent.identity != spec.parent_job_identity
        or scene.parent_job_fingerprint != spec.parent_job_fingerprint
    ):
        _corrupt(_PARENT_MISMATCH_TEXT)
    checkpoints = scene.checkpoints
    if len(checkpoints) < _SPAWN_COMPLETION_SEQUENCE:
        _corrupt(_SHORT_PREFIX_TEXT)
    if not _expected_prefix_binds(source, checkpoints):
        _corrupt(_LINEAGE_MISMATCH_TEXT)
    persisted = checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1]
    if persisted != spec.checkpoint:
        _corrupt(_SOURCE_MISMATCH_TEXT)
    # The complete binding batch against the genuine source, through
    # the existing unchanged d3b structural validator: every BLOB
    # independently decoded, all four digests recomputed, every
    # redundant column and the complete 1..64 canonical membership
    # proven. A present but incomplete, divergent, noncanonical, or
    # tampered batch is corruption, never absence or a prefix.
    structure = None
    try:
        structure = validate_sidecar_child_binding_evidence_rows(
            source, list(scene.binding_rows)
        )
    except Exception:
        structure = None
    if structure is None:
        _corrupt(_BATCH_MISMATCH_TEXT)
    if structure.occurrence_id != spec.occurrence_id:
        _corrupt(_SCENE_INTEGRITY_TEXT)
    observations: list[SidecarChildChainObservation] = []
    for index, row_structure in enumerate(structure.rows):
        binding_row = scene.binding_rows[index]
        child = scene.children[index]
        # The per-child binding correlation: the child scene this
        # composition proves must be exactly the child the validated
        # batch row references, never a scrambled or cross-wired
        # neighbor.
        if child.child_job_id != row_structure.child_job_id:
            _corrupt(_SCENE_INTEGRITY_TEXT)
        initial = _bound_initial_snapshot(binding_row)
        if initial is None:
            _corrupt(_SCENE_INTEGRITY_TEXT)
        if initial.identity.job_id != child.child_job_id:
            _corrupt(_SCENE_INTEGRITY_TEXT)
        events = child.transition_events
        projection = child.current_projection
        if not events:
            # An empty event ledger is valid only when the current
            # projection is exactly the bound initial SCHEDULED
            # snapshot; any drift is corruption, never a partial
            # value.
            if projection != initial:
                _corrupt(_ANCHOR_MISMATCH_TEXT)
        else:
            # The ledger must be anchored at the exact initial
            # SCHEDULED DomainJob snapshot encoded in the binding —
            # strictly stronger than the generic initially-reachable
            # anchor — and the unchanged pure chain validator proves
            # the exact 1..n sequences, the gapless snapshot
            # continuity, and the head-equals-projection agreement.
            if events[0].prior_job != initial:
                _corrupt(_ANCHOR_MISMATCH_TEXT)
            _require(
                lambda: validate_transition_chain(
                    child.child_job_id, events, projection
                ),
                _ANCHOR_MISMATCH_TEXT,
            )
        observations.append(
            SidecarChildChainObservation(
                unit_ordinal=row_structure.unit_ordinal,
                current_status=projection.status,
                attempt_count=projection.attempt_count,
                lease_owner=projection.lease_owner,
                lease_until=projection.lease_until,
                transition_event_count=len(events),
                # The additive event-head observation (V3-04V3d4c6b),
                # derived through the same one frozen chain-proof rule
                # strictly after this view's strict chain validation.
                event_head_fingerprint=(
                    _derive_sidecar_child_event_head_fingerprint(
                        events, projection
                    )
                ),
            )
        )
    head = len(checkpoints)
    mode = (
        SidecarParentSequence4SourceMode.CURRENT_HEAD_SEQUENCE_4
        if head == _SPAWN_COMPLETION_SEQUENCE
        else SidecarParentSequence4SourceMode.HISTORICAL_SEQUENCE_4
    )
    return SidecarUnifiedStructuralSourceProof(
        occurrence_id=spec.occurrence_id,
        mode=mode,
        checkpoint_head_sequence=head,
        batch_unit_count=structure.batch_unit_count,
        parent_status=parent.status,
        parent_attempt_count=parent.attempt_count,
        parent_lease_owner=parent.lease_owner,
        parent_lease_until=parent.lease_until,
        children=tuple(observations),
    )


# -- shared fixed helpers ------------------------------------------------------------


def _fenced(step, text: str) -> SidecarUnifiedStructuralSourceProof | None:
    """Run the comparison fence; normalize every emerging failure.

    No exception object raised under an injected scene value ever
    propagates — a hostile scene can raise the composition's own typed
    corruption class over arbitrary value-bearing text from any
    attribute access, constructor, or comparison, and the reused c2/c3
    pure checks raise their own fixed classes and texts. A caught
    corruption keeps its distinct fixed message only when the caught
    error's text is exactly one of the closed
    :data:`_KNOWN_COMPARISON_TEXTS` constants; every other failure —
    whitelisted texts included — is re-raised as a fresh fixed-text
    error of the same category, raised only after the handler has
    finished so neither a cause nor a context can carry the caught
    exception or its text.
    """

    known_text: str | None = None
    try:
        return step()
    except SidecarUnifiedReadCorruption as typed:
        rendered: str | None = None
        try:
            rendered = str(typed)
        except Exception:
            rendered = None
        if rendered is not None and rendered in _KNOWN_COMPARISON_TEXTS:
            known_text = rendered
    except Exception:
        known_text = None
    raise SidecarUnifiedReadCorruption(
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

    raise SidecarUnifiedReadRejection(_NOT_GENUINE_SOURCE_TEXT) from None


def _corrupt(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe corruption/mismatch error."""

    raise SidecarUnifiedReadCorruption(message) from None
