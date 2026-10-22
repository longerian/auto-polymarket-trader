"""V3-04V3d4c5d1 read-only agent dispatch-intent boundary proof.

One isolated small application read module over the frozen contract
``docs/architecture/2026-10-22-v3-04v3d4c5d1-agent-dispatch-intent-
foundation-adr.md`` under that ADR's own blocked-write conditional:
the durable, immutable, unique first-dispatch ``INTENT`` is **not
implemented here**, because the ADR's implementation condition — "a
trusted profile evidence source being independently re-readable and
validated at the intent transaction boundary, without caller
override" — does not hold under the current interfaces. This module
is therefore the ADR's required "smallest read-only proof/contract":
``prove_started_sidecar_child_dispatch_intent_boundary(store, root,
completion, parent_job, policy, child_job_id)`` proves, strictly
read-only, every dispatch-intent binding that IS independently
provable for one exact currently RUNNING registered child and names
the exact one missing trusted binding in every result.

The exact missing trusted binding, as the ADR requires it to be
reported: write-authority item 5 of the frozen ADR — "the runtime
profile id and authenticated current profile evidence
fingerprint/source proof, independently validated against the current
route/profile policy" — has no trusted re-readable source. The only
existing profile-evidence interfaces are the caller-injected V2b
ports ``OpenClawRuntimeProfileEvidenceSource`` and
``OpenClawRuntimeProfileEvidenceVerifier``
(``trader.agents.backends.openclaw_route``), whose frozen contract
states no concrete production source or verifier exists; the
``OpenClawRuntimeProfileEvidence`` value is publicly constructible
with a self-consistent fingerprint over its own fields, so its
authenticity is only ever the injected verifier's boolean verdict;
and no isolated-V3 persistence reads or holds profile evidence.
Accepting either injected port at an intent boundary would accept a
caller-chosen claimed proof — a profile override in exactly the
sense the frozen ADR forbids — and inventing a trusted source or
modifying V2b is equally forbidden. A separately authorized slice
must first add the trusted, durable, independently re-readable
runtime-profile evidence source and authenticator; until then no
intent write capability exists and no partial intent row may ever
be produced by this module or anything composing it.

What this proof establishes, composing only the existing frozen
seams without weakening or duplicating their authority:

1. The exact genuine c4c2 completion and the current d4c1 policy
   result, the d4b2b2b publication of every unit against the
   explicit root, the c5b task-binding evidence lineage, the
   complete d4c2 registration batch, the immutable anchored
   ``SCHEDULED -> CLAIMED -> STARTED`` event chain whose head is
   exactly the current RUNNING projection, and the one active
   current V2a judge route of the source-bound role — all through
   the unchanged c5c projection entry, whose own typed rejection
   families propagate unchanged.
2. The durable lease-fence observation of the selected child in a
   second completed read view of the same isolated store: the
   observed current status must still be exactly ``RUNNING``, the
   anchored transition-event count must agree with the projection's
   proven count, and the child must hold a live lease pair — owner
   and expiry present and the expiry strictly later than the proof's
   own current-time boundary read, where exact equality at the
   expiry instant already fails closed. The boundary instant is read
   by the module itself through the repo's canonical expression,
   ``datetime.now(UTC)``, behind one module-private seam:
   the public entry accepts no clock argument, because a
   caller-provided instant would be the caller override the frozen
   ADR forbids. The claim token is never read, compared, rendered,
   or carried: it stays in the store, and only the future separately
   authorized intent transaction may ever establish the in-memory
   token fence and persist a domain-separated digest.
3. The route/profile observations that are provable from the frozen
   routing authority alone: the current route fingerprint and the
   approved ``agent_profile_id`` of the routed task's snapshot.

The returned value is one fixed, redacted, immutable observation
set — child and batch identity, anchored-chain and attempt counts,
lease presence and expiry instant, the original task-spec digest,
the route fingerprint, the approved profile id, and the one frozen
missing-binding member — plus nothing else: no routed task, no
capability, no claim token, no payload, no event bytes, no profile
evidence value, and no write handle. The operation performs no
write, no SQL mutation, no claim/lease change, no schedule or due
selection, no backend/provider/runtime/Agent/Gateway call, no
result/output/acceptance/publication handling, and no child or
parent lifecycle change. Every c5d1-specific failure is one fixed
value-free typed rejection with suppressed exception chaining; the
predecessor seams keep their own typed families. ``trader.application``
import never loads this module, and no scheduler, runtime, Agent,
Product Control, CLI, UI, V2, or trading module may import it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import NoReturn

from trader.application.sidecar_child_chain_proof import (
    prove_sidecar_child_job_chains,
)
from trader.application.sidecar_child_envelope_policy import (
    SidecarChildEnvelopePolicyResult,
)
from trader.application.sidecar_child_routed_task_projection import (
    project_started_sidecar_child_routed_agent_task,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
)
from trader.jobs import DomainJob, JobStatus
from trader.persistence.store import CandidateStore

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

#: The fixed bound of one observed identifier.
_IDENTIFIER_MAX_LENGTH = 256

#: The frozen blocker report of this slice: the exact missing trusted
#: binding that stops every durable intent write under the current
#: interfaces, named for the separately authorized future slice.
SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT = (
    "no durable first-dispatch intent may be written under the current "
    "interfaces: the authenticated current runtime-profile evidence "
    "binding of the approved route profile cannot be independently "
    "re-read and validated at the intent transaction boundary without "
    "caller override, because the only existing profile-evidence "
    "interfaces are the caller-injected V2b ports "
    "OpenClawRuntimeProfileEvidenceSource and "
    "OpenClawRuntimeProfileEvidenceVerifier with no concrete trusted "
    "production source or authenticator and no durable "
    "profile-evidence persistence in the isolated V3 store; accepting "
    "either injected port would be a claimed proof, never an "
    "independent validation, so the trusted re-readable "
    "profile-evidence source and authenticator must be added by a "
    "separately authorized slice before any intent write capability "
    "exists"
)

_ENTRY_ARGUMENT_TEXT = (
    "the dispatch-intent boundary proof requires one already-open "
    "isolated V3 store, one explicit child input root, one genuine "
    "committed spawn completion, its exact durable parent DomainJob, "
    "the matching child envelope policy result, and one bounded child "
    "job id"
)

_FENCE_MISMATCH_TEXT = (
    "the durable lease-fence observation of the selected RUNNING child "
    "is absent, disagrees with the proven projection on the anchored "
    "event count, or holds no lease pair still live at the "
    "current-time boundary; the dispatch-intent boundary fails closed"
)

_BOUNDARY_CLOCK_TEXT = (
    "the current-time boundary read of the selected child's lease fence "
    "failed or is not one exact UTC instant; no dispatch-intent boundary "
    "proof is returned"
)

_RESULT_SHAPE_TEXT = (
    "the dispatch-intent boundary proof carries only bounded redacted "
    "child, task, route-profile, and fence observations plus the one "
    "named missing trusted binding"
)


class SidecarDispatchIntentMissingBinding(Enum):
    """The one characterized unavailable dispatch-intent binding.

    Exactly one member exists: the authenticated current
    runtime-profile evidence binding of the approved route profile.
    Every boundary proof result carries this member, because under
    the current interfaces no trusted, durable, independently
    re-readable runtime-profile evidence source or authenticator
    exists — the marker is the ADR-required report of the exact
    missing trusted binding, and a future slice that adds the
    trusted seam must re-freeze this contract rather than widening
    this enum in place.
    """

    AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE = (
        "authenticated-runtime-profile-evidence"
    )


class SidecarChildDispatchIntentBoundaryRejection(Exception):
    """One typed fixed-secret-safe fail-closed boundary failure.

    The fixed message text names only the failure category — a
    malformed entry argument or an absent, disagreeing, or leaseless
    durable fence observation. No rejected value, handle, id,
    fingerprint, payload, path, token, or source exception text is
    ever echoed, and ``from None`` at every raise site suppresses
    exception chaining. The predecessor seams keep their own typed
    families: the c5c projection, the d3c3 child-chain proof, the
    c5b lineage reader, and the persistence error taxonomy propagate
    their fixed value-free failures unchanged.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarStartedChildDispatchIntentBoundaryProof:
    """One redacted immutable read-only dispatch-intent boundary proof.

    Carries only the bounded fixed observations that identify the
    selected currently RUNNING child, its proven batch and anchored
    chain, its durable attempt and lease-fence facts, the original
    task-spec digest, the current route fingerprint, the approved
    route profile id, and the one frozen missing-binding member
    naming the exact trusted binding no current interface can
    provide. It grants no dispatch, claim, lease, execution,
    runtime, scheduling, child-success, parent-finish, acceptance,
    or trading authority, carries no routed task or capability, and
    the fixed redacted ``repr`` renders no source value.
    """

    child_job_id: str
    occurrence_id: str
    unit_ordinal: int
    batch_unit_count: int
    transition_event_count: int
    attempt_count: int
    lease_held: bool
    lease_until: datetime | None
    task_spec_sha256: str
    route_fingerprint: str
    agent_profile_id: str
    missing_binding: SidecarDispatchIntentMissingBinding

    _REPR_TEXT = "<started sidecar child dispatch intent boundary proof>"

    def __post_init__(self) -> None:
        for name in ("child_job_id", "occurrence_id"):
            value = getattr(self, name)
            if (
                type(value) is not str
                or not value.strip()
                or len(value) > _IDENTIFIER_MAX_LENGTH
            ):
                raise ValueError(_RESULT_SHAPE_TEXT) from None
        # The approved route profile id is exactly one canonical
        # identifier, never free text.
        if (
            type(self.agent_profile_id) is not str
            or not self.agent_profile_id
            or len(self.agent_profile_id) > _IDENTIFIER_MAX_LENGTH
            or any(
                char.isspace() or not char.isprintable()
                for char in self.agent_profile_id
            )
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        # The task-spec digest and route fingerprint are each exactly
        # one lowercase SHA-256 hex digest, never free text.
        if not _is_hex64(self.task_spec_sha256) or not _is_hex64(
            self.route_fingerprint
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        if type(self.batch_unit_count) is not int or not (
            1 <= self.batch_unit_count <= _MAX_BATCH_UNITS
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        # The selected unit sits inside the complete batch it names.
        if type(self.unit_ordinal) is not int or not (
            1 <= self.unit_ordinal <= self.batch_unit_count
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        if type(self.transition_event_count) is not int or (
            self.transition_event_count < 2
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        if type(self.attempt_count) is not int or self.attempt_count < 1:
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        if type(self.lease_held) is not bool:
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        if self.lease_until is not None and (
            type(self.lease_until) is not datetime
            or type(self.lease_until.tzinfo) is not timezone
            or self.lease_until.utcoffset() != timedelta(0)
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        # The lease-presence flag agrees with the expiry instant: a
        # proven fence is a held lease pair, never a bare flag.
        if self.lease_held != (self.lease_until is not None):
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        # The one frozen missing-binding member is the only member.
        if self.missing_binding is not (
            SidecarDispatchIntentMissingBinding.AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE
        ):
            raise ValueError(_RESULT_SHAPE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the one public boundary-proof entry ---------------------------------------


def prove_started_sidecar_child_dispatch_intent_boundary(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    child_job_id: str,
) -> SidecarStartedChildDispatchIntentBoundaryProof:
    """Prove every available dispatch-intent binding of one child.

    Re-runs the unchanged c5c projection — the genuine-source,
    publication, c5b lineage, registration, anchored-chain, and
    route proofs — then proves the selected child's durable
    lease-fence observation in a second completed read view of the
    same isolated store: still exactly ``RUNNING``, the anchored
    event count agreeing with the projection, and a live lease pair
    held — expiry strictly later than the module's own current-time
    boundary read, exact equality already expired. Returns the fixed
    redacted observation set plus the one frozen missing-binding
    member that, under the current interfaces, forbids every durable
    intent write. Performs zero writes and zero
    backend/provider/runtime/Agent calls; every c5d1-specific
    failure is fixed, typed, and secret-safe, and the predecessor
    seams keep their own typed rejection families.
    """

    if (
        type(store) is not CandidateStore
        or not isinstance(root, (str, Path))
        or type(completion) is not SidecarSpawnCompletionResult
        or type(parent_job) is not DomainJob
        or type(policy) is not SidecarChildEnvelopePolicyResult
        or type(child_job_id) is not str
        or not child_job_id.strip()
        or len(child_job_id) > _IDENTIFIER_MAX_LENGTH
    ):
        _reject(_ENTRY_ARGUMENT_TEXT)
    # 1. Every binding the unchanged c5c projection proves for one
    # exact currently RUNNING registered child: the genuine source
    # and current policy derivation, every unit's publication, the
    # c5b task-binding lineage, the complete registration batch, the
    # immutable anchored event chain, and the one active judge route.
    projection = project_started_sidecar_child_routed_agent_task(
        store, root, completion, parent_job, policy, child_job_id
    )
    # 2. The durable lease-fence observation in a second completed
    # read view: the fence facts the frozen ADR requires the future
    # intent transaction to revalidate — still exactly RUNNING at
    # the same anchored event count, with a lease pair still live at
    # the module's own current-time boundary. The claim token itself
    # is never read or carried.
    fence = prove_sidecar_child_job_chains(
        store.child_job_chain_read_repository(), completion
    )
    observation = None
    if fence is not None:
        for child in fence.children:
            if child.unit_ordinal == projection.unit_ordinal:
                observation = child
    if (
        observation is None
        or observation.current_status is not JobStatus.RUNNING
        or observation.transition_event_count
        != projection.transition_event_count
        or observation.lease_owner is None
        or observation.lease_until is None
    ):
        _reject(_FENCE_MISMATCH_TEXT)
    # The live-lease proof's time authority: one current-time
    # boundary read owned by this module — never a caller argument —
    # and the durable expiry must be strictly later than it, so an
    # expired lease, including exact equality at the expiry instant,
    # is the fixed fence failure with no proof returned.
    boundary_time = _read_boundary_clock()
    if observation.lease_until <= boundary_time:
        _reject(_FENCE_MISMATCH_TEXT)
    # 3. The route/profile observations provable from the frozen
    # routing authority alone, plus the exact named missing binding.
    snapshot = projection.routed_task.snapshot
    return SidecarStartedChildDispatchIntentBoundaryProof(
        child_job_id=projection.child_job_id,
        occurrence_id=projection.occurrence_id,
        unit_ordinal=projection.unit_ordinal,
        batch_unit_count=projection.batch_unit_count,
        transition_event_count=projection.transition_event_count,
        attempt_count=observation.attempt_count,
        lease_held=True,
        lease_until=observation.lease_until,
        task_spec_sha256=projection.task_spec_sha256,
        route_fingerprint=snapshot.route_fingerprint,
        agent_profile_id=snapshot.agent_profile_id,
        missing_binding=(
            SidecarDispatchIntentMissingBinding.AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE
        ),
    )


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe boundary rejection."""

    raise SidecarChildDispatchIntentBoundaryRejection(message) from None


def _current_utc_instant() -> datetime:
    """The repo's canonical wall-clock expression, behind one seam.

    ``datetime.now(UTC)`` is the repo's canonical current UTC read;
    this one module-private function is its only use in this module,
    so focused tests freeze the boundary instant here
    deterministically. It is deliberately not a parameter of the
    public entry: a caller-provided instant would be the caller
    override the frozen ADR forbids, and the reader below treats
    this seam exactly like an untrusted port — a raising or
    wrong-shaped read is the one fixed typed rejection.
    """

    return datetime.now(UTC)


def _read_boundary_clock() -> datetime:
    """Read and prove the one UTC current-time boundary of the fence.

    Reads the canonical seam once inside a handler and proves the
    returned value is exactly one zero-UTC ``datetime`` — the seam is
    module-private but treated as an untrusted source, exactly like
    the frozen V2b/V3-03 clock readers prove their injected ports —
    so a read that raises, or yields anything but one exact UTC
    instant, normalizes to the one fixed typed boundary-clock
    rejection raised only after the handler has finished, with
    neither a cause nor a context able to carry a hostile exception
    object or its text.
    """

    value: object = None
    try:
        candidate = _current_utc_instant()
        if (
            type(candidate) is not datetime
            or type(candidate.tzinfo) is not timezone
            or candidate.utcoffset() != timedelta(0)
        ):
            candidate = None
        value = candidate
    except Exception:
        value = None
    if value is None:
        _reject(_BOUNDARY_CLOCK_TEXT)
    return value


_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_hex64(value: object) -> bool:
    """Whether the value is exactly one lowercase SHA-256 hex digest."""

    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )
