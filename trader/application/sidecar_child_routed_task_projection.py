"""V3-04V3d4c5c read-only STARTED-child RoutedAgentTask projection.

One isolated application read module over the frozen contract
``docs/architecture/2026-10-22-v3-04v3d4c5c-started-child-routed-agent-
task-projection-adr.md``: ``project_started_sidecar_child_routed_agent_
task(store, root, completion, parent_job, policy, child_job_id)``
projects exactly one registered daily-review sidecar child whose
genuine, complete V3-02 event chain currently ends at ``RUNNING``
(the child STARTED state) into one real inert
:class:`~trader.agents.routing.RoutedAgentTask` minted by the existing
V3-04V2a central factory, plus a fixed redacted proof summary — and
nothing else. The request carries only proof inputs and handles: the
already-open isolated V3 store, the explicit initialized private
child-input root, the exact genuine c4c2 completion, its exact durable
parent ``DomainJob``, the exact current d4c1 policy result, and one
exact ``child_job_id``. It accepts no caller-supplied ``AgentTask``,
route identity, business input, route snapshot, backend, model,
profile, fallback, tools, schema, prompt, or provenance value, and it
never synthesizes a cutoff, refs, invocation id, or code revision:
every original business value comes from the verified c5b
task-binding evidence re-proved against genuine sources.

The proof composition, in the ADR's fail-closed order:

1. The exact source values are revalidated before any persistence
   read: the supplied policy result must equal the fresh
   :func:`derive_sidecar_child_envelope_policy` derivation over the
   same genuine completion and parent (a caller-constructed,
   modified, stale, or foreign candidate never equals the fresh
   derivation), the completion revalidates through the unchanged c4d1
   projector invoking the c4c2 module-private genuine-result handoff,
   and the complete canonical d4c2 registration batch and all d3b
   bindings reconstruct through the unchanged d4c2 derivation helper
   and the d3b structural validator.
2. Every unit's source-bound d4b2b2b committed publication is
   verified read-only against the explicit root through the unchanged
   private publication verifier — the registration flow's own
   filesystem proof.
3. The d4c5b original task-binding evidence and its complete
   downstream association are proved through the existing read-only
   lineage verifier over the same store and root: the strict
   manifest/evidence pair, one d4c2 binding row per evidence task
   with exact one-to-one cardinality, each row's committed d3b
   child-input bytes naming the same task id, task-spec digest, route
   identity, blind-packet binding, and work item, and every unit's
   durable publication.
4. The complete persisted child registration and the d3c3
   child-chain proof prove every child's ledger anchored at the exact
   immutable registered SCHEDULED snapshot with gapless kernel-valid
   events whose head equals the current projection. The requested
   child must occur exactly once in the projected batch, and the
   selected child's current status must be exactly ``RUNNING`` with
   at least the complete ``SCHEDULED -> CLAIMED -> STARTED`` event
   chain behind it; a stale START receipt or a status field without
   the full anchor never suffices, an unstarted or terminal child
   rejects, and the selected evidence task of the same ordinal must
   agree with the genuine c4a unit — role, task id, task-spec
   digest, route id and fingerprint, blind-packet identity and
   digest, work item, and unit — or the association is a mismatch,
   never an adoption.
5. The source-bound role, route id, and route fingerprint must match
   exactly one active current V2a judge route of the matching role —
   the frozen Judge A / Judge B selections pinned here exactly as the
   c2a assembler pins them — with a cross-role, stale, unknown, or
   duplicate match failing closed. ``AgentTaskBusinessInputs`` is
   reconstructed exclusively from the verified evidence task and the
   one central :func:`route_agent_task` call mints the result, which
   is then re-proved field-for-field against the same evidence —
   task id, subject, ordered input refs, original cutoff and window,
   invocation id, code revision, task type, factory snapshot, and
   the recomputed original task-spec digest.

The operation performs no write, filesystem publication, checkpoint
append, claim/lease mutation, schedule or due selection, fairness or
admission decision, backend/provider/runtime call, Agent invocation,
result/output/acceptance handling, retry, child completion, parent
sequence advancement, or GREEN decision, and it returns no
``AgentResult``, output bytes, acceptance receipt, publication,
request, runtime handle, or effect claim. Every c5c-specific failure
is one fixed value-free typed rejection with suppressed exception
chaining — no source value, handle, payload, ref, hash, token, path,
or hostile exception text is ever rendered — and the predecessor
seams keep their own typed families. The companion result carries
only bounded redacted observations sufficient to identify the
selected child and the completed proof — including, additively
(V3-04V3d4c6b), the verified event-head fingerprint carried out of
the same child-chain proof view and one source/batch proof
fingerprint derived inside this module only after its complete proofs
succeed, over the verified c5b manifest/evidence lineage identities
and fingerprints, the complete batch's canonical source digest and
committed publication bindings, and the selected registration/task-
binding/route identity (an opaque audit comparison value, never
authentication by itself); its fixed ``repr`` renders no source
value. Production composition and behavior are unchanged: no
production call site is authorized, importing ``trader.application``
must never load this module, and this module must not be imported by
any scheduler, runtime, Agent, Product Control, CLI, UI, V2, or
trading module.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from pathlib import Path
from typing import NoReturn

from trader.agents.contracts import ArtifactRef
from trader.agents.routing import (
    JUDGE_A_ROUTE_POLICY,
    JUDGE_B_ROUTE_POLICY,
    AgentRole,
    AgentRouteSelection,
    AgentRouteSnapshot,
    AgentTaskBusinessInputs,
    RoutedAgentTask,
    derive_agent_route_snapshot,
    route_agent_task,
)
from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_binding_source_payload,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_chain_proof import (
    prove_sidecar_child_job_chains,
)
from trader.application.sidecar_child_envelope_policy import (
    SidecarChildEnvelopePolicyResult,
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpec,
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_child_registration import _derived_unit
from trader.application.sidecar_prepare_evidence_lineage import (
    verify_sidecar_prepare_task_binding_evidence_lineage,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
)
from trader.jobs import (
    SIDECAR_PREPARE_JUDGE_A_ROLE,
    SIDECAR_PREPARE_JUDGE_B_ROLE,
    DomainJob,
    JobStatus,
    SidecarPrepareTaskBindingEvidence,
    sidecar_prepare_task_spec_sha256,
)
from trader.persistence.sidecar_child_input_publication_read import (
    _verify_private_sidecar_child_input_publication,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _derive_publication_id,
)
from trader.persistence.store import CandidateStore

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

#: The fixed bound of one requested child job id.
_IDENTIFIER_MAX_LENGTH = 256

_ENTRY_ARGUMENT_TEXT = (
    "the started-child routed task projection requires one already-open "
    "isolated V3 store, one explicit child input root, one genuine "
    "committed spawn completion, its exact durable parent DomainJob, the "
    "matching child envelope policy result, and one bounded child job id"
)

_POLICY_MISMATCH_TEXT = (
    "the supplied child envelope policy result is not the exact "
    "candidate batch freshly derived from this genuine source under "
    "the one active policy version; a caller-constructed, modified, "
    "or stale candidate is never projection authority"
)

_BATCH_DERIVATION_TEXT = (
    "the freshly derived candidate batch of the genuine source is "
    "internally inconsistent with the unchanged predecessor encoders; "
    "no task is projected"
)

_CHILD_SELECTION_TEXT = (
    "the requested child job id does not identify exactly one unit of "
    "the genuine completion's complete projected batch; no task is "
    "projected"
)

_EVIDENCE_TASK_ABSENT_TEXT = (
    "the verified task-binding evidence batch carries no task of the "
    "selected unit's ordinal; the evidence association is a gap and is "
    "never inferred"
)

_SOURCE_MISMATCH_TEXT = (
    "the verified task-binding evidence task of the selected unit does "
    "not agree with the genuine projected spawn unit on role, task "
    "identity, task-spec digest, route identity, blind-packet binding, "
    "or work item; mismatch is never adopted or repaired"
)

_CHILD_NOT_RUNNING_TEXT = (
    "the selected child's proven current chain head is not exactly the "
    "RUNNING started state over the complete anchored SCHEDULED, "
    "CLAIMED, STARTED event chain; no task is projected"
)

_ROUTE_MISMATCH_TEXT = (
    "the source-bound route fingerprint does not match exactly one "
    "active current judge route of the source-bound role; a stale, "
    "unknown, cross-role, or duplicate match is never projected"
)

_TASK_MISMATCH_TEXT = (
    "the centrally routed task does not reproduce the verified "
    "evidence task's exact business fields and original task-spec "
    "digest; no projection is returned"
)

_RESULT_SHAPE_TEXT = (
    "the started-child routed task projection carries exactly one "
    "genuine routed task plus bounded redacted child and proof "
    "observations"
)

#: Module-private domain-separation tag of the source/batch proof
#: fingerprint (V3-04V3d4c6b): the audit binding over the verified c5b
#: manifest/evidence lineage identities and fingerprints, the complete
#: registered batch's canonical source digest and per-unit committed
#: child-input publication identities/refs/digests, and the selected
#: registration/task-binding/route identity.
_SOURCE_BATCH_PROOF_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.started-child.source-batch-proof.v1"
)


class SidecarChildRoutedTaskProjectionRejection(Exception):
    """One typed fixed-secret-safe fail-closed projection failure.

    The fixed message text names only the failure category — a
    malformed entry argument, a policy result that is not the fresh
    derivation of the genuine source, an inconsistent derived batch, a
    child that is not exactly one RUNNING batch member, an evidence
    association gap or mismatch, a route that is not the one active
    current judge route, or a minted task that does not reproduce the
    evidence. No rejected value, handle, id, fingerprint, payload,
    path, token, or source exception text is ever echoed, and
    ``from None`` at every raise site suppresses exception chaining.
    The predecessor seams keep their own typed families: the c4d1
    projector, d4c1 policy, d3b codec, publication verifier, c5b
    lineage reader, and d3c3 chain proof failures propagate unchanged
    with their fixed value-free texts.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarStartedChildRoutedAgentTaskProjection:
    """One redacted immutable read-only projection result.

    Carries exactly one genuine central-factory
    :class:`RoutedAgentTask` — the inert routed handoff carrying its
    private capability — plus only the bounded fixed observations that
    identify the selected child and the completed
    source/batch/publication/binding/anchored-chain proof: the child
    job id, the occurrence, the unit ordinal inside the complete
    batch cardinality, the proven complete transition-event count of
    the anchored chain, the verified event-head fingerprint of that
    same child-chain proof view (additively, V3-04V3d4c6b), the
    source/batch proof fingerprint derived inside this module only
    after its complete proofs succeed, and the recomputed original
    task-spec digest.
    It grants no claim, lease, execution, runtime, scheduling,
    child-success, parent-finish, acceptance, or trading authority,
    and the fixed redacted ``repr`` renders no source value.
    """

    routed_task: RoutedAgentTask
    child_job_id: str
    occurrence_id: str
    unit_ordinal: int
    batch_unit_count: int
    transition_event_count: int
    event_head_fingerprint: str
    source_batch_fingerprint: str
    task_spec_sha256: str

    _REPR_TEXT = "<started sidecar child routed agent task projection>"

    def __post_init__(self) -> None:
        if type(self.routed_task) is not RoutedAgentTask:
            raise ValueError(_RESULT_SHAPE_TEXT) from None
        for name in ("child_job_id", "occurrence_id"):
            value = getattr(self, name)
            if (
                type(value) is not str
                or not value.strip()
                or len(value) > _IDENTIFIER_MAX_LENGTH
            ):
                raise ValueError(_RESULT_SHAPE_TEXT) from None
        # The recomputed original task-spec digest, the verified
        # event-head fingerprint, and the derived source/batch proof
        # fingerprint are each exactly one lowercase SHA-256 hex
        # digest, never free text.
        if not _is_hex64(self.task_spec_sha256) or not _is_hex64(
            self.event_head_fingerprint
        ) or not _is_hex64(self.source_batch_fingerprint):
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

    def __repr__(self) -> str:
        return self._REPR_TEXT


#: Module-private frozen approved Judge A route selection (V3-04V2a),
#: pinned exactly as the c2a assembler pins it: the projection never
#: selects "latest", copies registry fields, or degrades to a caller
#: route, so a route-policy change makes this identity stale and the
#: projection fails closed until this contract is explicitly reviewed
#: and re-versioned.
_JUDGE_A_SELECTION = AgentRouteSelection(identity=JUDGE_A_ROUTE_POLICY.identity)

#: Module-private frozen approved Judge B route selection (V3-04V2a).
_JUDGE_B_SELECTION = AgentRouteSelection(identity=JUDGE_B_ROUTE_POLICY.identity)

#: The one closed judge-route table of this module: the c5b evidence
#: role spelling, the V2a agent role, the pinned public approved
#: policy of that role, and the pinned selection. Only exact members
#: of this frozen table can ever be projected; nothing is derived
#: from naming, timestamps, or caller values.
_JUDGE_ROUTES = (
    (
        SIDECAR_PREPARE_JUDGE_A_ROLE,
        AgentRole.DAILY_REVIEW_JUDGE_A,
        JUDGE_A_ROUTE_POLICY,
        _JUDGE_A_SELECTION,
    ),
    (
        SIDECAR_PREPARE_JUDGE_B_ROLE,
        AgentRole.DAILY_REVIEW_JUDGE_B,
        JUDGE_B_ROUTE_POLICY,
        _JUDGE_B_SELECTION,
    ),
)

# The two role vocabularies must be the same two fixed spellings, or
# this module is misaligned with the frozen contracts and refuses to
# import rather than ever projecting a wrong role.
if tuple(entry[0] for entry in _JUDGE_ROUTES) != (
    AgentRole.DAILY_REVIEW_JUDGE_A.value,
    AgentRole.DAILY_REVIEW_JUDGE_B.value,
):
    raise ValueError(
        "the judge role vocabularies of the prepare evidence and the "
        "central routing registry must be the same two fixed spellings"
    ) from None


# -- the one public projection entry -----------------------------------------


def project_started_sidecar_child_routed_agent_task(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    child_job_id: str,
) -> SidecarStartedChildRoutedAgentTaskProjection:
    """Project one exact STARTED registered child into one routed task.

    Revalidates the exact source values first — the policy result is
    re-derived from the genuine completion and parent inside, the
    completion reprojects through the unchanged c4d1 projector, and
    the complete d4c2 registration batch and d3b bindings
    reconstruct — then composes the existing read-only proofs: every
    unit's d4b2b2b publication against the explicit root, the c5b
    task-binding evidence lineage over the same store and root, and
    the d3c3 child-chain proof anchored at the immutable registered
    snapshot. The requested child must occur exactly once in the
    batch and its proven current status must be exactly ``RUNNING``;
    its verified evidence task must agree with the genuine unit; and
    the source-bound route must match exactly one active current
    judge route of the matching role before the one central factory
    call mints the returned inert routed task. Performs zero writes
    and zero backend/provider/runtime/Agent calls; every failure is
    fixed, typed, and secret-safe.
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
        # A hostile ``Path`` subclass is refused deeper by the
        # verifier seam's own exact concrete-type root fence; the
        # entry accepts only the plain built-in path flavors, and a
        # lookalike completion rejects inside the unchanged projector
        # handoff before any persistence read.
        _reject(_ENTRY_ARGUMENT_TEXT)
    # 1. The exact current d4c1 policy derivation: the supplied
    # result must equal the fresh derivation over the same genuine
    # source — equality over the frozen immutable value — before any
    # persistence read.
    derived = derive_sidecar_child_envelope_policy(completion, parent_job)
    if policy != derived:
        _reject(_POLICY_MISMATCH_TEXT)
    specs = project_sidecar_child_job_specs(completion)
    if not specs or len(specs) != len(derived.candidates):
        _reject(_BATCH_DERIVATION_TEXT)
    source = encode_sidecar_child_binding_source_payload(completion)
    units = tuple(
        _derived_unit(spec, candidate, source, len(specs))
        for spec, candidate in zip(specs, derived.candidates)
    )
    # The complete canonical d4c2 registration batch and all d3b
    # bindings must structurally reconstruct against the genuine
    # source before any store or filesystem read.
    if (
        validate_sidecar_child_binding_evidence_rows(
            completion, [unit.row for unit in units]
        )
        is None
    ):
        _reject(_BATCH_DERIVATION_TEXT)
    # 2. Every unit's source-bound d4b2b2b committed publication
    # against the explicit root: the registration flow's own
    # filesystem proof, replayed read-only. The verified per-unit
    # publication identity/ref/digest of the complete batch is
    # collected here — one input of the source/batch proof
    # fingerprint derived only after every proof has succeeded.
    publications: list[tuple[int, str, str, str]] = []
    for unit in units:
        ordinal = unit.row["unit_ordinal"]
        content = derive_sidecar_child_input_content(completion, ordinal)
        publication_id = _derive_publication_id(
            source.sha256, ordinal, content.sha256
        )
        _verify_private_sidecar_child_input_publication(
            root,
            content.payload,
            content.sha256,
            publication_id,
            source.sha256,
            ordinal,
            content.ref,
        )
        publications.append((ordinal, publication_id, content.ref, content.sha256))
    # 3. The d4c5b evidence and its complete downstream association:
    # the manifest/evidence pair, the registration lineage, and every
    # unit's durable publication over the same store and root.
    occurrence_id = specs[0].occurrence_id
    record = verify_sidecar_prepare_task_binding_evidence_lineage(
        store, occurrence_id, root=root
    )
    # 4. The complete persisted child-chain proof: every binding row
    # reconstructs against the genuine source and every child's
    # ledger is anchored at the exact immutable registered SCHEDULED
    # snapshot with gapless kernel-valid events whose head equals the
    # current projection.
    proof = prove_sidecar_child_job_chains(
        store.child_job_chain_read_repository(), completion
    )
    if proof is None:
        _reject(_CHILD_SELECTION_TEXT)
    selected = _select_batch_unit(specs, child_job_id)
    observation = None
    for child in proof.children:
        if child.unit_ordinal == selected.unit.ordinal:
            observation = child
    if observation is None:
        _reject(_CHILD_SELECTION_TEXT)
    if (
        observation.current_status is not JobStatus.RUNNING
        or observation.transition_event_count < 2
    ):
        _reject(_CHILD_NOT_RUNNING_TEXT)
    evidence_task = _evidence_task_of_ordinal(record.evidence.tasks, selected)
    _prove_source_agreement(evidence_task, selected)
    # 5. The route match and the one central factory mint over the
    # evidence's exact original business values.
    selection, snapshot = _resolve_judge_route(
        evidence_task.role, evidence_task.route_fingerprint
    )
    routed = _mint_routed_task(selection, evidence_task)
    _prove_minted_task_agreement(routed, snapshot, evidence_task)
    # The additive source/batch proof fingerprint (V3-04V3d4c6b),
    # derived only here — after every proof above has succeeded —
    # over this projection's own verified observations: the c5b
    # manifest/evidence lineage identities and fingerprints, the
    # complete batch's canonical source digest and committed
    # publication bindings, and the selected registration/task-
    # binding/route identity.
    source_batch_fingerprint = _derive_source_batch_proof_fingerprint(
        occurrence_id=occurrence_id,
        manifest_id=record.evidence.manifest_id,
        manifest_fingerprint=record.evidence.manifest_fingerprint,
        work_plan_sha256=record.evidence.work_plan_sha256,
        intent_fingerprint=record.evidence.intent_fingerprint,
        evidence_id=record.evidence.evidence_id,
        evidence_fingerprint=record.evidence.evidence_fingerprint,
        source_payload_sha256=source.sha256,
        unit_publications=tuple(publications),
        selected_unit_ordinal=selected.unit.ordinal,
        selected_child_job_id=selected.job_identity.job_id,
        selected_task_id=evidence_task.task_id,
        selected_task_spec_sha256=evidence_task.task_spec_sha256,
        selected_blind_packet_sha256=evidence_task.blind_packet_sha256,
        selected_route_id=evidence_task.route_id,
        selected_route_fingerprint=evidence_task.route_fingerprint,
    )
    return SidecarStartedChildRoutedAgentTaskProjection(
        routed_task=routed,
        child_job_id=selected.job_identity.job_id,
        occurrence_id=occurrence_id,
        unit_ordinal=selected.unit.ordinal,
        batch_unit_count=len(specs),
        transition_event_count=observation.transition_event_count,
        # The additive event-head observation (V3-04V3d4c6b) carried
        # out of the same child-chain proof view that proved this
        # child's anchored chain — never synthesized from caller
        # fields, and an observation of that one completed read only.
        event_head_fingerprint=observation.event_head_fingerprint,
        source_batch_fingerprint=source_batch_fingerprint,
        task_spec_sha256=evidence_task.task_spec_sha256,
    )


# -- the selection, association, and route proofs ------------------------------


def _select_batch_unit(
    specs: tuple[SidecarChildJobSpec, ...], child_job_id: str
) -> SidecarChildJobSpec:
    """Resolve one exact child id to exactly one projected batch unit.

    The projected spec set is the authoritative batch membership — the
    d3b validator proves the persisted rows equal it — so the child id
    must name exactly one spec's prospective job identity. An absent,
    foreign, or ambiguous id is never adopted, inferred, or repaired.
    """

    matches = [spec for spec in specs if spec.job_identity.job_id == child_job_id]
    if len(matches) != 1:
        _reject(_CHILD_SELECTION_TEXT)
    return matches[0]


def _evidence_task_of_ordinal(
    tasks: tuple[SidecarPrepareTaskBindingEvidence, ...],
    spec: SidecarChildJobSpec,
) -> SidecarPrepareTaskBindingEvidence:
    """Return the evidence task of the selected unit's exact ordinal.

    The lineage verifier proves the persisted batch carries one row
    per evidence task in exact ordinal correlation; this direct
    lookup binds the selected unit to its evidence task by that
    ordinal, and an absent task is an association gap, never a value
    inferred from naming or timestamps.
    """

    for task in tasks:
        if task.ordinal == spec.unit.ordinal:
            return task
    _reject(_EVIDENCE_TASK_ABSENT_TEXT)


def _prove_source_agreement(
    task: SidecarPrepareTaskBindingEvidence, spec: SidecarChildJobSpec
) -> None:
    """Prove the evidence task is the binding of the genuine unit.

    The exact one-to-one association the ADR names: the selected
    binding must identify the same source unit, work item, judge role
    (bound explicitly to the unit's fixed in-work-item task ordinal:
    task 1 is Judge A, task 2 is Judge B), task id, route id and
    fingerprint, blind-packet identity and digest, and unchanged
    task-spec digest. Any drift is a mismatch and never an adoption.
    """

    unit = spec.unit
    expected_task_ordinal = task.ordinal - (task.work_item_ordinal - 1) * 2
    # The fixed in-work-item task ordinal is the judge role: task 1 of
    # a work item is Judge A, task 2 is Judge B. Binding the role to
    # the genuine unit's own task ordinal — not only to the evidence
    # batch's internal order — is what makes a cross-role evidence
    # value a mismatch here.
    expected_role = (
        SIDECAR_PREPARE_JUDGE_A_ROLE
        if expected_task_ordinal == 1
        else SIDECAR_PREPARE_JUDGE_B_ROLE
    )
    if (
        unit.ordinal != task.ordinal
        or unit.work_item_ordinal != task.work_item_ordinal
        or unit.task_ordinal != expected_task_ordinal
        or task.role != expected_role
        or unit.task_id != task.task_id
        or unit.task_spec_sha256 != task.task_spec_sha256
        or unit.route_id != task.route_id
        or unit.route_fingerprint != task.route_fingerprint
        or unit.blind_packet_id != task.blind_packet_id
        or unit.blind_packet_sha256 != task.blind_packet_sha256
        or unit.work_item_id != task.work_item_id
    ):
        _reject(_SOURCE_MISMATCH_TEXT)


def _resolve_judge_route(role: str, route_fingerprint: str):
    """Match one source-bound route to exactly one active judge route.

    The closed frozen judge-route table is the only candidate set:
    the fingerprint must match exactly one current snapshot of the
    table's pinned approved policies, and the matching entry's
    evidence role spelling must be the source-bound role — a stale,
    unknown, cross-role, or duplicate match rejects. The returned
    selection is then resolved against the module-private active
    registry by the central factory itself, so a pinned identity that
    is no longer the active version of its role fails closed there.
    """

    matches = []
    for entry_role, _agent_role, policy, selection in _JUDGE_ROUTES:
        snapshot = derive_agent_route_snapshot(policy)
        if snapshot.route_fingerprint == route_fingerprint:
            matches.append((entry_role, selection, snapshot))
    if len(matches) != 1:
        _reject(_ROUTE_MISMATCH_TEXT)
    entry_role, selection, snapshot = matches[0]
    if entry_role != role:
        _reject(_ROUTE_MISMATCH_TEXT)
    return selection, snapshot


def _mint_routed_task(
    selection: AgentRouteSelection, task: SidecarPrepareTaskBindingEvidence
) -> RoutedAgentTask:
    """Mint the one routed task over the evidence's exact values.

    ``AgentTaskBusinessInputs`` is reconstructed exclusively from the
    verified evidence task — the original task and subject
    identities, the ordered input refs with their exact digests, the
    original UTC window, and the original invocation id and code
    revision — and the one central factory call mints the inert
    handoff. No value is synthesized, defaulted, or caller-supplied;
    a factory rejection (a stale pinned identity included) is the one
    fixed route-mismatch failure.
    """

    try:
        inputs = AgentTaskBusinessInputs(
            task_id=task.task_id,
            subject_id=task.subject_id,
            input_refs=tuple(
                ArtifactRef(ref=item.ref, sha256=item.sha256)
                for item in task.input_refs
            ),
            created_at=task.created_at,
            decision_cutoff=task.decision_cutoff,
            deadline=task.deadline,
            invocation_id=task.invocation_id,
            code_revision=task.code_revision,
        )
        return route_agent_task(selection, inputs)
    except Exception:
        _reject(_ROUTE_MISMATCH_TEXT)


def _prove_minted_task_agreement(
    routed: RoutedAgentTask,
    snapshot: AgentRouteSnapshot,
    task: SidecarPrepareTaskBindingEvidence,
) -> None:
    """Re-prove the minted routed task against the same evidence.

    The returned value must carry the exact matched current snapshot
    and reproduce the evidence task's every original business field —
    task id, subject, ordered input refs, original cutoff and window,
    invocation id, code revision, and the policy-owned task type —
    and the one frozen task-spec digest must recompute over the
    minted task's own values and the snapshot's route fingerprint.
    """

    if routed.snapshot != snapshot:
        _reject(_TASK_MISMATCH_TEXT)
    minted = routed.task
    provenance = minted.expected_provenance
    if (
        minted.identity.task_id != task.task_id
        or minted.identity.subject_id != task.subject_id
        or minted.identity.task_type != snapshot.task_type
        or minted.input_refs
        != tuple(
            ArtifactRef(ref=item.ref, sha256=item.sha256) for item in task.input_refs
        )
        or minted.created_at != task.created_at
        or minted.decision_cutoff != task.decision_cutoff
        or minted.deadline != task.deadline
        or provenance.invocation_id != task.invocation_id
        or provenance.code_revision != task.code_revision
    ):
        _reject(_TASK_MISMATCH_TEXT)
    if (
        sidecar_prepare_task_spec_sha256(
            task_id=minted.identity.task_id,
            subject_id=minted.identity.subject_id,
            input_refs=tuple((item.ref, item.sha256) for item in minted.input_refs),
            created_at=minted.created_at,
            decision_cutoff=minted.decision_cutoff,
            deadline=minted.deadline,
            invocation_id=provenance.invocation_id,
            code_revision=provenance.code_revision,
            route_fingerprint=routed.snapshot.route_fingerprint,
        )
        != task.task_spec_sha256
    ):
        _reject(_TASK_MISMATCH_TEXT)


def _derive_source_batch_proof_fingerprint(
    *,
    occurrence_id: str,
    manifest_id: str,
    manifest_fingerprint: str,
    work_plan_sha256: str,
    intent_fingerprint: str,
    evidence_id: str,
    evidence_fingerprint: str,
    source_payload_sha256: str,
    unit_publications: tuple,
    selected_unit_ordinal: int,
    selected_child_job_id: str,
    selected_task_id: str,
    selected_task_spec_sha256: str,
    selected_blind_packet_sha256: str,
    selected_route_id: str,
    selected_route_fingerprint: str,
) -> str:
    """Derive the source/batch proof fingerprint of one proven read.

    SHA-256 over the domain-separated canonical JSON of exactly this
    projection's verified observations: the verified c5b
    manifest/evidence lineage identities and fingerprints
    (``manifest_id``/``manifest_fingerprint``/``work_plan_sha256``/
    ``intent_fingerprint``/``evidence_id``/``evidence_fingerprint``),
    the complete registered batch's canonical source-payload digest
    and every unit's committed child-input publication
    identity/ref/content-digest in canonical ordinal order, and the
    selected registration/task-binding/route identity. The value is an
    opaque audit comparison binding over verified observations —
    content integrity, never authenticity by itself; authenticity is
    only ever the complete proof path that precedes this derivation,
    and no caller field ever enters it. Pure derivation over
    already-proven values: no port, store, or filesystem access
    happens here.
    """

    payload = {
        "$schema": _SOURCE_BATCH_PROOF_FINGERPRINT_SCHEMA,
        "occurrence_id": occurrence_id,
        "manifest_id": manifest_id,
        "manifest_fingerprint": manifest_fingerprint,
        "work_plan_sha256": work_plan_sha256,
        "intent_fingerprint": intent_fingerprint,
        "evidence_id": evidence_id,
        "evidence_fingerprint": evidence_fingerprint,
        "source_payload_sha256": source_payload_sha256,
        "batch_unit_count": len(unit_publications),
        "unit_publications": [
            [ordinal, publication_id, ref, content_sha256]
            for ordinal, publication_id, ref, content_sha256 in (
                unit_publications
            )
        ],
        "selected_unit_ordinal": selected_unit_ordinal,
        "selected_child_job_id": selected_child_job_id,
        "selected_task_id": selected_task_id,
        "selected_task_spec_sha256": selected_task_spec_sha256,
        "selected_blind_packet_sha256": selected_blind_packet_sha256,
        "selected_route_id": selected_route_id,
        "selected_route_fingerprint": selected_route_fingerprint,
    }
    return sha256(
        dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe projection rejection."""

    raise SidecarChildRoutedTaskProjectionRejection(message) from None


_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_hex64(value: object) -> bool:
    """Whether the value is exactly one lowercase SHA-256 hex digest."""

    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )
