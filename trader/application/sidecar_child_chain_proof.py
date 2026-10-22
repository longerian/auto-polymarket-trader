"""V3-04V3d3c3 persisted child-job chain read-only proof composition.

One isolated small application composition over the frozen contract
``docs/architecture/2026-10-14-v3-04v3d3c3-child-job-chain-read-proof-
plan.md``: it wires the two already-frozen seams of this family into
one read-only flow — the existing c4d1/d3b genuine-source validation
handoff and the new narrow read-only durable child-chain scene
repository seam. A caller holding exactly one genuine committed c4c2
``SidecarSpawnCompletionResult`` may request one bounded read-only
proof that, inside one completed SQLite read view, the complete
occurrence-scoped child-binding batch structurally reconstructs
against that genuine source and every referenced child's persisted
``jobs`` projection and complete bounded ``job_transition_events``
ledger agree with the exact initial SCHEDULED ``DomainJob`` snapshot
encoded in its binding. The returned plain immutable proof carries
only bounded per-child observations — the observed current status,
attempt count, lease pair, event count, and (additively,
V3-04V3d4c6b) event-head fingerprint of that one read view: the
domain-separated digest over the verified last event record's
complete exact-record identity — schema version, job id, sequence,
per-event idempotency key, semantic fingerprint, and UTC recording
time — plus the canonical resulting ``DomainJob`` head digest, or
the distinct domain-separated initial-snapshot head form for the
valid empty ledger. A
later valid status is reported only as an observed state: it is never
interpreted as child success, schedulability, output validity, or
policy authorization, and no status is ever transformed into a parent
finish or run GREEN decision. The result is read-only evidence of one
completed read view only: it is not a durable registration verdict, an
exact replay resolver, a current parent-chain proof, a claim/lease
write fence, a policy authorization, or a writer/capability, and it
cannot be handed to a writer as authorization. This module creates no
binding or job row, exposes no write API, performs no provider, Agent,
clock, or network call, and reads no parent chain — it cannot prove
parent/child all-chain agreement in one transaction, and the existing
d3c1 and d3c2 seams keep owning their own separate read transactions:
calling both and joining their outputs must never be represented as
one atomic parent/child snapshot, and this composition composes
neither of them.

The genuine source alone scopes the read: the composition first
revalidates the completion through the unchanged c4d1 projector (which
invokes the existing c4c2 module-private genuine-result handoff)
before the port is touched at all — every forged, copied, subclassed,
zero-write, stripped, or otherwise non-genuine completion normalizes
to the one typed fixed-text rejection with zero port interaction —
then reads exactly one durable child-chain scene strictly by the
occurrence id derived from that projection. No caller-supplied
occurrence, binding subset, job id, initial snapshot, policy,
checkpoint, or copied spec may override that genuine source: the
public function accepts only the port and the completion, the
one-method port protocol carries no write surface, and a hostile port
attribute is normalized to the one fixed typed rejection without any
hostile text surviving a cause or context. The one port read preserves
the repository's exact typed rejection, corruption, and unavailable
**categories**, but the injected port — unlike the repository — can
construct those classes over arbitrary value-bearing text, so no
port-supplied exception object ever propagates: each classified
outcome is re-raised as a fresh fixed value-free error of the same
category outside the handler, and every other port failure —
unexpected persistence subclasses and any callable that raises
anything — is the one fixed typed unavailable/read failure, all with
cause and context suppressed. A ``None`` scene is returned only for a
successfully read registered occurrence with zero present binding
rows; a partial or malformed present batch can never become absence.

The read repository is strict, but the port itself is not the
repository, so before any proof leaves this composition the frozen
scene contract, the per-child **complete exact shape contract** — the
exact scalar/enum/class shape of every returned event record, its
command, and its result (counters, keys, digests, enums, optional
texts, and UTC instants included) plus the existing d3b encoder's own
strict snapshot fence over every nested identity, error, status,
instant, counter, and evidence scalar's exact built-in class, applied
to the current projection **and to both snapshots of every event** —
and the per-record canonical fingerprint and kernel semantics run
again over the returned scene's own values — a structurally
shape-valid but internally false scene, such as a reforged record
digest, a kernel-false recorded result, or an equal-content scalar
impostor (a ``str`` subclass ``subject_id``, ``input_ref``, or
command ``idempotency_key``, a ``datetime`` subclass instant, or an
enum/value impostor) inside a projection or an embedded event,
command, or result value, is typed fixed-text corruption and never a
proof. Over the proven scene the composition then proves the complete
binding batch through the existing unchanged d3b structural
validator — every BLOB independently decoded under the canonical
UTF-8 JSON profile, all four digests recomputed, every redundant
column and the complete 1..64 canonical membership checked against the
genuine completion — and proves, per child, that the ledger is
anchored at the **exact initial SCHEDULED ``DomainJob`` snapshot
encoded in its binding** (decoded through the existing d3b
module-private strict snapshot decoder — the established family
handoff, never a weaker duplicate codec), that sequences are exactly
1..n, that snapshots continue without a gap, and that the head equals
the current strictly decoded projection. An empty event ledger is
valid only when the current projection equals the bound initial
SCHEDULED snapshot. Malformed present data returned by a hostile port
normalizes to the fixed corruption category, and no exception object
raised under an injected scene value ever propagates: a corruption
keeps its distinct fixed message only when its text is exactly one of
the module's closed fixed-text constants. The repository's own typed
failures keep their exact categories — malformed request or
unregistered occurrence rejection, present corruption including the
oversized no-proof unsupported-history outcome, and the
unavailable/uncertain read — neither collapsed nor wrapped.

The module imports only the standard library, the public pure c4d1
projector, the public pure d3b codec entries with their existing
module-private strict decode and exact-snapshot handoffs, the public
``trader.jobs`` status, identity, transition-kernel, and chain
vocabularies, the persistence error taxonomy, the public pure
transition chain validator and canonical fingerprint/kernel helpers,
and the read repository's plain scene value contract. It must not be
imported by any scheduler, Agent, Product Control, CLI, V2, or
trading module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps
from typing import NoReturn, Protocol

from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
    SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION,
    _decode_canonical_object,
    _decode_snapshot_object,
    _snapshot_is_encodable,
    encode_sidecar_child_job_snapshot,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpec,
    project_sidecar_child_job_specs,
)
from trader.jobs import (
    DomainJob,
    ErrorClassification,
    JobStatus,
    JobTransition,
    JobTransitionKind,
    JobTransitionResult,
)
from trader.persistence.errors import (
    SidecarChildChainReadCorruption,
    SidecarChildChainReadRejection,
    SidecarChildChainReadUnavailable,
)
from trader.persistence.job_events import (
    JobTransitionEventRecord,
    apply_job_transition,
    job_transition_semantic_fingerprint,
    validate_transition_chain,
)
from trader.persistence.sidecar_child_chain_read import (
    SidecarChildChainDurableChildScene,
    SidecarChildChainDurableScene,
)

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

#: Module-private domain-separation tag of the non-empty-chain
#: event-head fingerprint (V3-04V3d4c6b): the verified last event
#: record's complete exact-record identity — schema version, job id,
#: sequence, per-event idempotency key, semantic fingerprint, and UTC
#: recording time — plus the canonical digest of the resulting head
#: snapshot.
_EVENT_HEAD_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.child-chain.event-head.v1"
)

#: Module-private domain-separation tag of the explicit empty-chain
#: initial-snapshot head form: the canonical digest of the bound
#: initial SCHEDULED snapshot, kept distinct from every non-empty head
#: by its own schema tag.
_INITIAL_HEAD_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.child-chain.initial-snapshot-head.v1"
)

_PORT_ARGUMENT_TEXT = (
    "prove_sidecar_child_job_chains requires one port carrying the "
    "read-only durable child-chain scene read of the isolated V3 store"
)

_NOT_GENUINE_SOURCE_TEXT = (
    "prove_sidecar_child_job_chains requires one genuine committed "
    "spawn completion result minted by the completion service over "
    "proven durable facts; no durable scene is read"
)

_BATCH_MISMATCH_TEXT = (
    "the persisted child-job binding rows of the genuine completion's "
    "occurrence are present but do not structurally reconstruct against "
    "that genuine source; corrupt rows are never normalized, truncated, "
    "or repaired"
)

_ANCHOR_MISMATCH_TEXT = (
    "a persisted child transition-event ledger of the genuine "
    "completion's occurrence is not anchored at the exact initial "
    "scheduled DomainJob snapshot encoded in its binding, does not "
    "continue as the complete ordered chain whose head equals the "
    "current projection, or carries an empty ledger beside a drifted "
    "projection; mismatch is never adopted or repaired"
)

_SCENE_INTEGRITY_TEXT = (
    "the durable child-chain scene returned for the genuine "
    "completion's occurrence fails its frozen scene contract, exact "
    "nested child identity/error contract, per-record canonical and "
    "kernel semantics, or per-child binding correlation; internally "
    "inconsistent scene data is never proof and is never adopted or "
    "repaired"
)

_PORT_READ_FAILED_TEXT = (
    "the read-only durable child-chain scene read failed through the "
    "injected port; the read outcome is unknown and no proof is "
    "returned"
)

_PORT_REJECTED_TEXT = (
    "the read-only durable child-chain scene read rejected the request "
    "scope through the injected port; no proof is returned"
)

_PORT_CORRUPT_TEXT = (
    "the read-only durable child-chain scene read decoded present "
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
    "the durable child-chain scene returned for the genuine "
    "completion's occurrence is malformed; corrupt or hostile data is "
    "never normalized, truncated, or repaired"
)

_PROOF_SHAPE_TEXT = (
    "the sidecar child-chain source proof requires one bounded exact "
    "occurrence id, one bounded batch cardinality, and one bounded "
    "per-child observation per batch unit in canonical ordinal order"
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
        _BATCH_MISMATCH_TEXT,
        _ANCHOR_MISMATCH_TEXT,
        _SCENE_INTEGRITY_TEXT,
        _MALFORMED_SCENE_TEXT,
    }
)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildChainObservation:
    """One per-child observation of one completed read view.

    Carries the unit ordinal that correlates the observation to the
    validated batch membership, the strictly decoded observed current
    status, attempt count, lease pair, and transition-event count of
    that child inside the one completed read view, plus the additive
    event-head fingerprint (V3-04V3d4c6b): the domain-separated digest
    over the verified last event record's sequence and semantic
    fingerprint and the canonical resulting ``DomainJob`` head snapshot
    — or, for the valid empty ledger, the distinct domain-separated
    initial-snapshot head form over the bound initial SCHEDULED
    snapshot. Every field is an observation only: a later valid status
    is never child success, schedulability, output validity, or policy
    authorization, the event-head fingerprint is a mint-time read-view
    observation that any later write can immediately invalidate, and no
    observation is a capability, a claim token, or write authority.
    Direct construction is a pure shape fence only — a
    self-consistent value proves nothing about any durable store.
    """

    unit_ordinal: int
    current_status: JobStatus
    attempt_count: int
    lease_owner: str | None
    lease_until: datetime | None
    transition_event_count: int
    event_head_fingerprint: str

    _REPR_TEXT = "<sidecar child-chain observation>"

    def __post_init__(self) -> None:
        if type(self.unit_ordinal) is not int or not (
            1 <= self.unit_ordinal <= _MAX_BATCH_UNITS
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if type(self.current_status) is not JobStatus:
            raise ValueError(_PROOF_SHAPE_TEXT)
        if type(self.attempt_count) is not int or self.attempt_count < 0:
            raise ValueError(_PROOF_SHAPE_TEXT)
        if (self.lease_owner is None) != (self.lease_until is None):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if self.lease_owner is not None and (
            type(self.lease_owner) is not str or not self.lease_owner.strip()
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if self.lease_until is not None and (
            type(self.lease_until) is not datetime
            or type(self.lease_until.tzinfo) is not timezone
            or self.lease_until.utcoffset() != timedelta(0)
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        if (
            type(self.transition_event_count) is not int
            or self.transition_event_count < 0
        ):
            raise ValueError(_PROOF_SHAPE_TEXT)
        # The event-head observation is exactly one lowercase SHA-256
        # hex digest, never free text.
        if not _is_hex64(self.event_head_fingerprint):
            raise ValueError(_PROOF_SHAPE_TEXT)

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildChainSourceProof:
    """One plain immutable read-only child-chain structural proof.

    Carries the derived occurrence id, the validated batch
    cardinality, and one bounded per-child observation per batch unit
    in canonical ordinal order, all describing exactly the one
    completed read view. The proof is **UNTRUSTED read-view structural
    evidence only**: it holds no writer or capability, and it is never
    a durable registration verdict, an exact replay resolver, a
    current parent-chain proof, a claim/lease write fence, a policy
    authorization, a schedulability verdict, a child success, a parent
    finish, or a run GREEN claim. Direct construction is a pure shape
    fence only.
    """

    occurrence_id: str
    batch_unit_count: int
    children: tuple[SidecarChildChainObservation, ...]

    _REPR_TEXT = "<sidecar child-chain source proof>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError(_PROOF_SHAPE_TEXT)
        if (
            type(self.batch_unit_count) is not int
            or not 1 <= self.batch_unit_count <= _MAX_BATCH_UNITS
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


class SidecarChildChainProofPort(Protocol):
    """The one-method read-only port over the repository seam.

    Structurally satisfied by the isolated V3 store's read-only
    durable child-chain scene repository factory. The protocol
    deliberately carries no occurrence override, no binding, child, or
    snapshot input, and no write, claim, or dispatch method.
    """

    def read_durable_child_chain_scene(
        self, occurrence_id: str
    ) -> SidecarChildChainDurableScene | None:
        """Return the occurrence's strictly decoded durable scene."""
        ...


def prove_sidecar_child_job_chains(
    port: SidecarChildChainProofPort,
    completion: object,
) -> SidecarChildChainSourceProof | None:
    """Prove one genuine completion's persisted child-job chains.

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
    the exact nested child identity/error contract, and the
    per-record canonical fingerprint and kernel semantics over the
    returned scene's own values. Over the proven scene it proves the
    complete binding batch through the existing unchanged d3b
    structural validator and, per child, that the ledger is anchored
    at the exact initial SCHEDULED ``DomainJob`` snapshot encoded in
    its binding, that sequences are exactly 1..n with gapless snapshot
    continuity, and that the head equals the current strictly decoded
    projection; an empty ledger is valid only when the projection
    equals the bound initial snapshot. Returns ``None`` only for a
    successfully read registered occurrence with zero present binding
    rows, and otherwise the plain immutable proof whose per-child
    values are bounded observations of that one read view only.
    Malformed, internally inconsistent, cross-wired, or hostile scene
    data — and a present batch that fails the d3b validation — all
    fail closed as the typed fixed-text corruption/mismatch error,
    every corruption emerging from the comparison of injected scene
    values being a fresh fixed-text error whose distinct message
    survives only through the closed fixed-text whitelist. Nothing is
    created, written, claimed, scheduled, replayed, or authorized, and
    no capability is returned; this composition reads no parent chain
    and joins no d3c1/d3c2 read transaction into an alleged atomic
    parent/child snapshot.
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
        candidate = getattr(port, "read_durable_child_chain_scene", None)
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
    except SidecarChildChainReadRejection:
        outcome = _PORT_REJECTED
    except SidecarChildChainReadCorruption:
        outcome = _PORT_CORRUPT
    except Exception:
        outcome = _PORT_UNAVAILABLE
    if outcome is _PORT_REJECTED:
        raise SidecarChildChainReadRejection(_PORT_REJECTED_TEXT) from None
    if outcome is _PORT_CORRUPT:
        raise SidecarChildChainReadCorruption(_PORT_CORRUPT_TEXT) from None
    if outcome is _PORT_UNAVAILABLE:
        raise SidecarChildChainReadUnavailable(_PORT_READ_FAILED_TEXT) from None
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
    scene: SidecarChildChainDurableScene,
    spec: SidecarChildJobSpec,
    source: object,
) -> SidecarChildChainSourceProof:
    """Compare the one scene to the genuine source; observe each child."""

    # Rerun the scene's own shape fence — the bounded parallel
    # row/child tuples and every per-child projection/ledger identity
    # agreement included — so hostile port data can never reach the
    # comparisons unproven.
    SidecarChildChainDurableScene.__post_init__(scene)
    # The read repository is strict, but a port — including a duck or
    # hostile port — is not the repository: before any proof leaves
    # this composition, every child's exact nested identity/error
    # scalar contract and every event record's own complete pure
    # semantics run again over the returned scene's own values, so a
    # structurally shape-valid but internally false scene (a reforged
    # record fingerprint the chain validator never recomputes, a
    # kernel-false recorded result, an equal-content scalar impostor)
    # is typed fixed-text corruption and never a proof.
    for child in scene.children:
        _require(
            lambda: _child_scene_self_consistent(child),
            _SCENE_INTEGRITY_TEXT,
        )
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
                # The additive event-head observation (V3-04V3d4c6b):
                # derived only here, strictly after the strict chain
                # validation above has re-proven the complete anchored
                # ledger and the head-equals-projection agreement over
                # this child's own verified values. It is never
                # synthesized from caller fields, and it is an
                # observation of this one completed read view only.
                event_head_fingerprint=(
                    _derive_sidecar_child_event_head_fingerprint(
                        events, projection
                    )
                ),
            )
        )
    return SidecarChildChainSourceProof(
        occurrence_id=spec.occurrence_id,
        batch_unit_count=structure.batch_unit_count,
        children=tuple(observations),
    )


def _derive_sidecar_child_event_head_fingerprint(
    events: tuple, head: DomainJob
) -> str:
    """Derive the frozen event-head fingerprint of one proven child.

    The one frozen rule (V3-04V3d4c6b): for a non-empty ledger, the
    domain-separated canonical JSON of the verified last event
    record's complete exact-record identity — its schema version, job
    id, sequence, per-event idempotency key, semantic fingerprint,
    and UTC recording time — plus the canonical digest of the
    resulting ``DomainJob`` head snapshot; for the valid empty
    ledger, the distinct domain-separated initial-snapshot head form
    over the same canonical head digest (the bound initial SCHEDULED
    snapshot, which the anchor proof has already required to equal
    the projection). The head snapshot digest is the existing d3b
    canonical snapshot encoding's own digest — no duplicate codec
    exists here — and the caller must already have re-proven the
    strict chain validation over exactly these events and this head;
    the helper itself performs no validation and grants no authority.
    """

    head_digest = encode_sidecar_child_job_snapshot(head).sha256
    if events:
        last = events[-1]
        payload = {
            "$schema": _EVENT_HEAD_FINGERPRINT_SCHEMA,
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
            "$schema": _INITIAL_HEAD_FINGERPRINT_SCHEMA,
            "head_snapshot_sha256": head_digest,
        }
    return sha256(
        dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def _bound_initial_snapshot(binding_row: dict) -> DomainJob | None:
    """Decode the binding's exact initial snapshot, or ``None``.

    Reuses the existing d3b module-private strict canonical decode —
    the established family handoff — over the row's
    ``child_job_snapshot`` BLOB: the canonical UTF-8 JSON profile, the
    frozen snapshot schema marker and codec version, and the exact
    ``DomainJob`` reconstruction. No weaker duplicate codec exists
    here, and any drift returns ``None``.
    """

    blob = binding_row["child_job_snapshot"]
    decoded = _decode_canonical_object(blob)
    if decoded is None:
        return None
    if (
        decoded.get("$schema") != SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA
        or decoded.get("codec_contract_version")
        != SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
        or type(decoded.get("codec_contract_version")) is not int
    ):
        return None
    return _decode_snapshot_object(decoded)


def _child_scene_self_consistent(
    child: SidecarChildChainDurableChildScene,
) -> None:
    """Reprove one returned child scene's own complete semantics.

    Reruns the frozen constructors of every event record — the record,
    its command, its result, and both embedded snapshots — then the
    complete exact shape contract over every returned value: the
    record's, the command's, and the result's own exact
    scalar/enum/class shape — counters, keys, digests, enums, optional
    texts, and UTC instants included — plus the complete exact
    snapshot contract over the current projection and both snapshots
    of every event, through the existing d3b encoder's own strict
    fence: every nested identity, error, status, instant, counter,
    and evidence scalar's exact built-in class, with the identity,
    error, and ``DomainJob`` constructors rerun inside. An
    equal-content scalar impostor — a ``str`` subclass
    ``subject_id``, ``input_ref``, command ``idempotency_key``, or
    any other nested scalar, a ``datetime`` subclass instant, or an
    enum/value impostor — survives the constructors, every content
    comparison, the semantic fingerprint (which deliberately excludes
    the command key), the kernel replay, and the pure chain
    validator, so only that complete exact-class fence rejects it
    before any comparison, classification, or proof. Finally each
    command's canonical semantic fingerprint is re-derived and the
    unchanged kernel replayed, requiring the originally recorded
    fingerprint and result exactly: a reforged digest or
    kernel-false result beside an intact chain shape can never prove
    anything.
    """

    projection = child.current_projection
    if not _snapshot_is_encodable(projection):
        raise ValueError(_SCENE_INTEGRITY_TEXT)
    for record in child.transition_events:
        JobTransitionEventRecord.__post_init__(record)
        JobTransition.__post_init__(record.command)
        JobTransitionResult.__post_init__(record.result)
        DomainJob.__post_init__(record.prior_job)
        DomainJob.__post_init__(record.result.job)
        _require_exact_event_record(record)
        # The complete exact snapshot contract holds for **every**
        # embedded snapshot, never only the projection.
        if not _snapshot_is_encodable(record.prior_job) or not _snapshot_is_encodable(
            record.result.job
        ):
            raise ValueError(_SCENE_INTEGRITY_TEXT)
        if job_transition_semantic_fingerprint(record.command) != (record.fingerprint):
            raise ValueError(_SCENE_INTEGRITY_TEXT)
        if apply_job_transition(record.prior_job, record.command) != record.result:
            raise ValueError(_SCENE_INTEGRITY_TEXT)


def _require_exact_event_record(record: JobTransitionEventRecord) -> None:
    """Require the record's, command's, and result's exact scalar shape.

    The strict persisted V3-02 decoder never returns a record whose
    own scalars — the schema version, job id, sequence, command key,
    digest, and UTC recording instant — or whose command and result
    values are anything but exact built-in and exact enum members:
    their constructors are ``isinstance``-based, dataclass equality is
    content-based, and the command's semantic fingerprint
    deliberately excludes its idempotency key, so an equal-content
    ``str`` subclass key, a ``datetime`` subclass instant, or an
    enum/value impostor survives every constructor, comparison,
    kernel replay, and chain check. This boundary requires the exact
    class of every record, command, and result scalar — optional
    texts, UTC instants, counters, and enums included — before any
    fingerprint, kernel, anchor, or chain proof runs.
    """

    if type(record) is not JobTransitionEventRecord or (
        type(record.schema_version) is not int
        or type(record.job_id) is not str
        or type(record.sequence) is not int
        or type(record.idempotency_key) is not str
        or type(record.fingerprint) is not str
        or type(record.recorded_at) is not datetime
    ):
        raise ValueError(_SCENE_INTEGRITY_TEXT)
    command = record.command
    if type(command) is not JobTransition or (
        type(command.kind) is not JobTransitionKind
        or type(command.idempotency_key) is not str
        or type(command.expected_attempt_count) is not int
        or type(command.occurred_at) is not datetime
    ):
        raise ValueError(_SCENE_INTEGRITY_TEXT)
    for name in (
        "lease_owner",
        "claim_token",
        "runtime_ref",
        "output_ref",
        "output_hash",
    ):
        value = getattr(command, name)
        if value is not None and type(value) is not str:
            raise ValueError(_SCENE_INTEGRITY_TEXT)
    if command.lease_until is not None and type(command.lease_until) is not datetime:
        raise ValueError(_SCENE_INTEGRITY_TEXT)
    _require_exact_error_value(command.error_classification)
    result = record.result
    if type(result) is not JobTransitionResult or (
        type(result.kind) is not JobTransitionKind
        or type(result.prior_status) is not JobStatus
        or type(result.result_status) is not JobStatus
        or type(result.prior_attempt_count) is not int
        or type(result.result_attempt_count) is not int
        or type(result.idempotency_key) is not str
        or type(result.occurred_at) is not datetime
    ):
        raise ValueError(_SCENE_INTEGRITY_TEXT)
    for name in ("output_ref", "output_hash", "runtime_ref"):
        value = getattr(result, name)
        if value is not None and type(value) is not str:
            raise ValueError(_SCENE_INTEGRITY_TEXT)
    _require_exact_error_value(result.error_classification)


def _require_exact_error_value(error_classification: object) -> None:
    """Require one optional nested error classification's exact shape."""

    if error_classification is None:
        return
    if type(error_classification) is not ErrorClassification:
        raise ValueError(_SCENE_INTEGRITY_TEXT)
    try:
        ErrorClassification.__post_init__(error_classification)
    except Exception:
        raise ValueError(_SCENE_INTEGRITY_TEXT) from None


# -- shared fixed helpers ------------------------------------------------------------


def _fenced(step, text: str) -> SidecarChildChainSourceProof | None:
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
    except SidecarChildChainReadCorruption as typed:
        rendered: str | None = None
        try:
            rendered = str(typed)
        except Exception:
            rendered = None
        if rendered is not None and rendered in _KNOWN_COMPARISON_TEXTS:
            known_text = rendered
    except Exception:
        known_text = None
    raise SidecarChildChainReadCorruption(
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

    raise SidecarChildChainReadRejection(_NOT_GENUINE_SOURCE_TEXT) from None


def _corrupt(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe corruption/mismatch error."""

    raise SidecarChildChainReadCorruption(message) from None


_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_hex64(value: object) -> bool:
    """Whether the value is exactly one lowercase SHA-256 hex digest."""

    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )
