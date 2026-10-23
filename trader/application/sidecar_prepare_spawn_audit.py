"""V3-04V3e1a occurrence-scoped PREPARE/SPAWN evidence audit
composition.

One isolated small read-only application composition over the frozen
contract ``docs/architecture/2026-10-23-v3-04v3e1a-occurrence-scoped-
prepare-spawn-audit-plan.md``: a caller holding one explicit
occurrence id may request one bounded read-only audit of that
occurrence's durable daily-review PREPARE and SPAWN evidence. The
composition wires exactly one port call — the new narrow read-only
durable prepare/spawn audit scene repository seam, whose single
``BEGIN``/``COMMIT`` read transaction already covers the occurrence
registration, the parent projection and complete transition ledger,
the complete checkpoint prefix, the PREPARE manifest row with its
redundant columns, and the complete spawn-attempt request batch — and
then classifies that one completed read view through the plan's closed
vocabulary. It never composes separately committed public readers into
an alleged single snapshot.

The occurrence identifier selects the audit scope only. It supplies no
expected task count, work plan, task identity, SPAWN evidence, or
trust: expected work is derived exclusively from the strictly persisted
V3-04V3c1 manifest's ordered work items and tasks, never from caller
counts, a ``c4c2`` completion object, parent job status, process exit,
or an empty collection. The audit never requires a genuine c4c2
completion to observe its absence: a missing SPAWN COMPLETED boundary
is a first-class observable state classified ``EXPECTED_SPAWN_MISSING``
— an observation about missing durable checkpoint evidence only, never
an assertion that no provider call happened. A sequence-4 boundary that
passes the exact phase-evidence validation below yields
``SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN``
— deliberately weaker than a presence claim, per the Codex exact-diff
review revision: it states exactly that the persisted completion record
is provably bound to the validated manifest through the re-derived c4a
spawn descriptor, while the c4c1 terminal-inventory pair that record
carries stays carried-opaque (re-proving it requires the
provider-outcome tables outside this slice's frozen read view) and
nothing is claimed about child registration, child execution, accepted
outputs, delivery, or run completeness. No member ever returns GREEN,
complete, successful, or permission to continue work. Child
registration and binding are deliberately not audited: the unchanged
d3b structural validator requires a genuine c4c2 completion source this
composition must not demand, so downstream stays unproven. A strictly
valid persisted manifest with an empty work-items tuple is the one
``ZERO_EXPECTED_TASKS`` observation — a bounded-plan fact, never a
success; a present manifest row the frozen contract could not have
produced is corruption, not a zero count.

The one immutable redacted observation carries the closed
classification plus manifest-derived expected task count/identities
only when the manifest is strictly present and valid, and otherwise
only bounded observations of the same read view: the checkpoint head
sequence, the observed spawn-unit count, and the parent status,
attempt, and lease observations. A historical or terminal parent is
reported through those observations and is never rewritten or
interpreted as successful SPAWN. The result is read-only evidence of
one completed read view only: it is not a durable registration
verdict, an exact replay resolver, a claim/lease write fence, a
policy authorization, a completion gate, a schedulability verdict, a
child success, a parent finish, or a run GREEN claim, it cannot be
handed to a writer as authorization, and a completed read view
provides no fence against a writer committing afterward.

A malformed argument — anything but an exact non-empty ``str`` — or a
port without the one read method is a typed fixed-text request
rejection raised before any port read, and the one port read preserves
the repository's typed rejection category — the unregistered
occurrence included — as a fresh fixed value-free error of the same
class with no port-supplied exception object ever propagating. Every
other port failure and every SQL/transaction uncertainty is the one
``READ_UNAVAILABLE`` fail-visible observation, and every present
corruption — malformed, inconsistent, oversized, unknown-version, or
cross-wired durable evidence, a duplicated manifest row, a checkpoint
prefix shorter than the sequence-1 prepare-intent boundary, a chain
that advanced past the manifest-acceptance boundary without its
manifest row, SPAWN checkpoint evidence linked to another manifest, or
an extra or duplicate spawn unit relative to the exact manifest-derived
task set — is the one ``CORRUPT_OR_UNSUPPORTED`` fail-visible
observation. Neither is ever downgraded to absence, and a value is
never echoed: no id, handle, ref, token, digest, payload, SQL, or
hostile exception text ever reaches an observation, error, repr, or
chained context.

The read repository is strict, but the port itself is not the
repository, so before any classification leaves this composition the
frozen scene contract and the pure predecessor validators run again
over the returned scene's own values, reusing — never duplicating —
the existing c2/c3/c4b1 pure checks: the pure parent constructor and
chain validator, the pure checkpoint chain validator, the immutable
parent fingerprint recomputation, the manifest's occurrence, parent,
and sequence-1 intent binding, and every spawn-attempt record's
occurrence binding. Over the proven scene the audit then performs the
exact persisted phase-evidence validation: the sequence-2 PREPARE
COMPLETED row must carry exactly the frozen c3c three-entry mint tuple
with its manifest and work-plan pairs resolving the validated manifest
exactly; the sequence-3 SPAWN INTENT row must carry exactly the frozen
c4a five-entry mint tuple whose descriptor pair equals the descriptor
independently re-derived from the read view's own manifest through the
existing pure c4a derivation contracts — the content-addressed
comparison of the SPAWN intent evidence against the manifest-derived
expected task inventory; and the sequence-4 SPAWN COMPLETED row must
carry exactly the frozen c4c2 three-entry mint tuple whose descriptor
pair equals that same re-derived descriptor and whose sequence-3 pair
resolves the read view's own record, with the c4c1 inventory pair
carried opaque as the documented bounded gap. Every observed spawn
unit must additionally map to exactly one distinct manifest task with
identical task, work-item, route, blind-packet, and output semantics
and identical flattening ordinals. A structurally valid but internally
false scene — a re-fingerprinted forged sequence-3/sequence-4 evidence
tuple included — or any comparison failure over injected scene values
is the ``CORRUPT_OR_UNSUPPORTED`` observation, never a proof and never
a leaked value.

The module imports only the standard library, the public pure
``trader.jobs`` values, the persistence error taxonomy, the public
pure transition and checkpoint chain validators, the read
repository's plain scene value contract, and the existing pure c4a
descriptor derivation contracts (their module-private single-sourced
payload/id builders imported exactly as the d3 family imports its
module-private pure checks). It must not be imported by any
scheduler, Agent, Product Control, CLI, V2, or trading module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum, auto
from typing import NoReturn, Protocol

from trader.application.sidecar_spawn_intent import (
    SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION,
    SidecarSpawnIntentDescriptor,
    SidecarSpawnUnitDescriptor,
    _canonical_dumps,
    _derive_descriptor_id,
    _derive_unit_id,
    _descriptor_fingerprint_payload_values,
    _sha256_hex,
    _unit_fingerprint_payload,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobStatus,
)
from trader.persistence.errors import (
    SidecarPrepareSpawnAuditReadCorruption,
    SidecarPrepareSpawnAuditReadRejection,
)
from trader.persistence.job_events import validate_transition_chain
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_prepare_spawn_audit_read import (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS,
    SidecarPrepareSpawnAuditScene,
)

#: The fixed checkpoint sequence of the one SPAWN COMPLETED boundary:
#: the exact phase-evidence validation of this cell — never anything
#: downstream of it — is the one fact
#: ``SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN``
#: reports, with the c4c1 inventory pair carried opaque as the
#: documented bounded gap.
_SPAWN_COMPLETION_SEQUENCE = 4

_CHAIN_LAST_SEQUENCE = len(SIDECAR_CHECKPOINT_SEQUENCE)

_MALFORMED_OCCURRENCE_TEXT = (
    "the occurrence-scoped prepare/spawn evidence audit requires one "
    "exact non-empty text occurrence id"
)

_PORT_ARGUMENT_TEXT = (
    "audit_sidecar_prepare_spawn_evidence requires one port carrying "
    "the read-only durable prepare/spawn audit scene read of the "
    "isolated V3 store"
)

_PORT_REJECTED_TEXT = (
    "the read-only durable prepare/spawn audit scene read rejected the "
    "request scope through the injected port; no observation is "
    "returned"
)

#: Private sentinels marking the one port read's classified failure
#: outcome. Every fresh fixed-text error or fail-visible observation is
#: produced only after the handler has finished, so neither
#: ``__cause__`` nor ``__context__`` can carry the port-supplied
#: exception object or its text.
_PORT_REJECTED = object()
_PORT_CORRUPT = object()
_PORT_UNAVAILABLE = object()

_SCENE_INTEGRITY_TEXT = (
    "the durable prepare/spawn audit scene returned for the requested "
    "occurrence fails its frozen scene contract, parent projection, "
    "transition-chain, checkpoint-chain, immutable parent fingerprint, "
    "manifest binding, spawn-evidence manifest linkage, or "
    "spawn-unit manifest membership revalidation; internally "
    "inconsistent scene data never becomes an audit observation"
)


class SidecarPrepareSpawnAuditClassification(StrEnum):
    """The closed classification vocabulary of the one audit result.

    Deliberately smaller than the #260 reconciliation vocabulary: no
    claim about expected judge transcripts, artifacts, deliveries,
    completeness across occurrences, alert routing, or any action
    following an anomaly. No member is ever GREEN, complete,
    successful, or permission to continue work. ``MISSING_PLAN`` covers
    the two genuine manifest-absence shapes — the valid sequence-1
    prefix and, per the Codex scope correction, the valid empty
    checkpoint prefix of a registered occurrence whose PREPARE has not
    yet emitted its sequence-1 intent — and reports only that no plan
    was found, with expected tasks unknown either way. The SPAWN-positive
    member is deliberately weaker than a presence claim: it states
    exactly that the persisted sequence-4 boundary record is provably
    bound to the validated manifest through the re-derived c4a spawn
    descriptor, while the c4c1 terminal-inventory binding that
    completion evidence carries stays carried-opaque (the
    provider-outcome tables are outside this slice's frozen read view)
    and downstream work stays unproven.
    """

    MISSING_PLAN = auto()
    EXPECTED_SPAWN_MISSING = auto()
    SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN = (
        auto()
    )
    ZERO_EXPECTED_TASKS = auto()
    READ_UNAVAILABLE = auto()
    CORRUPT_OR_UNSUPPORTED = auto()


@dataclass(frozen=True, slots=True, repr=False)
class SidecarPrepareSpawnAuditObservation:
    """One immutable redacted observation of one completed read view.

    Carries the audited occurrence id, the one closed classification,
    the manifest-derived expected task count and ordered task ids —
    only when the manifest is strictly present and valid — and the
    bounded checkpoint-head, spawn-unit, and parent observations of
    the same read view. The container is immutable with a fixed
    redacted repr. It is **UNTRUSTED read-view evidence only**: never
    a completion gate, a GREEN or success claim, an authorization to
    continue work, a writer or capability, and never a durable
    registration or replay verdict. Constructing one directly is a
    pure shape fence only; a self-consistent value proves nothing
    about any durable store.
    """

    occurrence_id: str
    classification: SidecarPrepareSpawnAuditClassification
    checkpoint_head_sequence: int | None
    expected_task_count: int | None
    expected_task_ids: tuple[str, ...] | None
    observed_spawn_unit_count: int | None
    parent_status: JobStatus | None
    parent_attempt_count: int | None
    parent_lease_owner: str | None
    parent_lease_until: datetime | None

    _REPR_TEXT = "<sidecar prepare/spawn evidence audit observation>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError("malformed audit observation")
        if (
            type(self.classification)
            is not SidecarPrepareSpawnAuditClassification
        ):
            raise ValueError("malformed audit observation")
        fail_visible = self.classification in (
            SidecarPrepareSpawnAuditClassification.READ_UNAVAILABLE,
            SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
        )
        if fail_visible:
            # The two fail-visible classifications carry the scope and
            # the classification only: no observation field of an
            # unproven or unread view may present itself as evidence.
            for value in (
                self.checkpoint_head_sequence,
                self.expected_task_count,
                self.expected_task_ids,
                self.observed_spawn_unit_count,
                self.parent_status,
                self.parent_attempt_count,
                self.parent_lease_owner,
                self.parent_lease_until,
            ):
                if value is not None:
                    raise ValueError("malformed audit observation")
            return
        if (
            type(self.checkpoint_head_sequence) is not int
            or not 0 <= self.checkpoint_head_sequence <= _CHAIN_LAST_SEQUENCE
        ):
            raise ValueError("malformed audit observation")
        if self.checkpoint_head_sequence == 0 and (
            self.classification
            is not SidecarPrepareSpawnAuditClassification.MISSING_PLAN
        ):
            # The checkpoint head 0 is the Codex scope correction's one
            # valid empty-prefix shape and reports only that no plan
            # was found; every derived classification presupposes a
            # reached boundary.
            raise ValueError("malformed audit observation")
        if (self.expected_task_count is None) != (self.expected_task_ids is None):
            raise ValueError("malformed audit observation")
        if self.expected_task_ids is not None:
            if (
                type(self.expected_task_ids) is not tuple
                or type(self.expected_task_count) is not int
                or self.expected_task_count < 0
                or self.expected_task_count != len(self.expected_task_ids)
            ):
                raise ValueError("malformed audit observation")
            for task_id in self.expected_task_ids:
                if type(task_id) is not str or not task_id:
                    raise ValueError("malformed audit observation")
        elif (
            self.classification
            is not SidecarPrepareSpawnAuditClassification.MISSING_PLAN
        ):
            # Every content classification but MISSING_PLAN is derived
            # from a strictly present and valid manifest.
            raise ValueError("malformed audit observation")
        if (
            type(self.observed_spawn_unit_count) is not int
            or not (
                0
                <= self.observed_spawn_unit_count
                <= SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS
            )
        ):
            raise ValueError("malformed audit observation")
        if type(self.parent_status) is not JobStatus:
            raise ValueError("malformed audit observation")
        if (
            type(self.parent_attempt_count) is not int
            or self.parent_attempt_count < 0
        ):
            raise ValueError("malformed audit observation")
        if (self.parent_lease_owner is None) != (self.parent_lease_until is None):
            raise ValueError("malformed audit observation")
        if self.parent_lease_owner is not None and (
            type(self.parent_lease_owner) is not str
            or not self.parent_lease_owner.strip()
        ):
            raise ValueError("malformed audit observation")
        if self.parent_lease_until is not None and (
            type(self.parent_lease_until) is not datetime
            or type(self.parent_lease_until.tzinfo) is not timezone
            or self.parent_lease_until.utcoffset() != timedelta(0)
        ):
            raise ValueError("malformed audit observation")

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarPrepareSpawnAuditPort(Protocol):
    """The one-method read-only port over the repository seam.

    Structurally satisfied by the isolated V3 store's read-only
    durable prepare/spawn audit scene repository factory. The protocol
    deliberately carries no parent, manifest, checkpoint, spawn-unit,
    or expected-count input and no write, claim, or dispatch method:
    the occurrence id scopes the read and nothing else.
    """

    def read_durable_prepare_spawn_audit_scene(
        self, occurrence_id: str
    ) -> SidecarPrepareSpawnAuditScene:
        """Return the occurrence's strictly decoded audit scene."""
        ...


def audit_sidecar_prepare_spawn_evidence(
    port: SidecarPrepareSpawnAuditPort,
    occurrence_id: str,
) -> SidecarPrepareSpawnAuditObservation:
    """Audit one occurrence's durable PREPARE/SPAWN evidence read-only.

    A malformed argument — anything but an exact non-empty ``str`` —
    rejects as the typed fixed-text request rejection before any port
    interaction. The composition then performs exactly one repository
    read strictly by the caller's occurrence id: the read's typed
    rejection category survives as a fresh fixed value-free error of
    the same class, the read's typed corruption becomes the
    ``CORRUPT_OR_UNSUPPORTED`` fail-visible observation, and every
    other port failure — unexpected persistence subclasses and any
    callable that raises anything — is the ``READ_UNAVAILABLE``
    fail-visible observation, all with cause and context suppressed.
    Over a returned scene the frozen scene contract and the pure
    predecessor validators run again over the scene's own values, then
    the audit's own closed comparisons classify the view; every
    comparison failure over injected scene values is the
    ``CORRUPT_OR_UNSUPPORTED`` observation. Expected work is derived
    exclusively from the validated manifest's ordered work items and
    tasks: no caller expected count is accepted or consulted, no
    ``c4c2`` completion, parent status, process exit, or empty
    collection ever supplies expected work, and the empty task set is
    reported as ``ZERO_EXPECTED_TASKS`` — an observation, never a
    success. Nothing is created, written, claimed, scheduled,
    replayed, dispatched, or authorized; no capability is returned.
    """
    if type(occurrence_id) is not str or not occurrence_id.strip():
        raise SidecarPrepareSpawnAuditReadRejection(
            _MALFORMED_OCCURRENCE_TEXT
        ) from None
    reader = None
    try:
        candidate = getattr(port, "read_durable_prepare_spawn_audit_scene", None)
        if callable(candidate):
            reader = candidate
    except Exception:
        reader = None
    if reader is None:
        # Raised after the handler: no hostile property error survives
        # as a hidden cause or context, and the typed fixed-text
        # request rejection carries no value and performs no port I/O.
        raise SidecarPrepareSpawnAuditReadRejection(
            _PORT_ARGUMENT_TEXT
        ) from None
    # Exactly one repository read. The read's typed rejection,
    # corruption, and unavailable **categories** survive, but the
    # injected port — unlike the repository — can construct those
    # classes over arbitrary value-bearing text, so no port-supplied
    # exception object ever propagates and neither a cause nor a
    # context can carry the port-supplied exception or its text.
    outcome: object = None
    try:
        scene = reader(occurrence_id)
    except SidecarPrepareSpawnAuditReadRejection:
        outcome = _PORT_REJECTED
    except SidecarPrepareSpawnAuditReadCorruption:
        outcome = _PORT_CORRUPT
    except Exception:
        outcome = _PORT_UNAVAILABLE
    if outcome is _PORT_REJECTED:
        raise SidecarPrepareSpawnAuditReadRejection(
            _PORT_REJECTED_TEXT
        ) from None
    if outcome is _PORT_CORRUPT:
        return _fail_visible(
            occurrence_id,
            SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
        )
    if outcome is _PORT_UNAVAILABLE:
        return _fail_visible(
            occurrence_id,
            SidecarPrepareSpawnAuditClassification.READ_UNAVAILABLE,
        )
    if type(scene) is not SidecarPrepareSpawnAuditScene:
        return _fail_visible(
            occurrence_id,
            SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
        )
    # Every comparison over the returned scene then runs under one
    # fence so no hostile property or comparison error can ever leak
    # as a cause, context, or value-bearing failure.
    try:
        return _audit(scene)
    except Exception:
        return _fail_visible(
            occurrence_id,
            SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
        )


# -- the one classification over the returned scene -------------------------


def _audit(
    scene: SidecarPrepareSpawnAuditScene,
) -> SidecarPrepareSpawnAuditObservation:
    """Revalidate the scene's own values; classify; observe."""

    # Rerun the scene's own shape fence — the sidecar parent contract,
    # the bounded non-empty checkpoint tuple in fixed sequence order,
    # the manifest presence fence, and every per-record identity
    # agreement included — so hostile port data can never reach the
    # comparisons unproven.
    SidecarPrepareSpawnAuditScene.__post_init__(scene)
    parent = scene.parent_job
    DomainJob.__post_init__(parent)
    validate_transition_chain(
        parent.identity.job_id, scene.parent_transition_events, parent
    )
    validate_sidecar_checkpoint_chain(
        scene.checkpoints,
        occurrence_id=scene.occurrence_id,
        parent_job_id=parent.identity.job_id,
        parent_job=parent,
    )
    if daily_review_sidecar_parent_fingerprint(parent) != (
        scene.parent_job_fingerprint
    ):
        _corrupt()
    checkpoints = scene.checkpoints
    head = len(checkpoints)
    manifest_record = scene.manifest
    if manifest_record is not None:
        # The c2b binding re-proven over the scene's own values: the
        # manifest's occurrence, complete parent identity, immutable
        # parent fingerprint, and every sequence-1 intent field must
        # equal the scene's own strictly revalidated truths.
        manifest = manifest_record.manifest
        intent = checkpoints[0]
        if (
            manifest.occurrence_id != scene.occurrence_id
            or manifest.parent_job_identity != parent.identity
            or manifest.parent_job_fingerprint != scene.parent_job_fingerprint
            or manifest.intent_checkpoint_id != intent.checkpoint_id
            or manifest.intent_fingerprint != intent.semantic_fingerprint
            or manifest.intent_operation_key != intent.operation_key
            or manifest.intent_idempotency_key != intent.idempotency_key
            or manifest.intent_evidence != intent.evidence
        ):
            _corrupt()
    else:
        # The scene fence already proves the prefix is one of the two
        # genuine-absence shapes — the empty prefix or the sequence-1
        # boundary — so a longer prefix beside an absent manifest row
        # can only be a hostile scene value; restate the invariant
        # defensively.
        if head >= 2:
            _corrupt()
    # The exact persisted phase evidence of every boundary this audit
    # can reach, proven against this same read view's own values —
    # never a caller or genuine c4c2 completion as trust anchor:
    #
    # sequence-2 PREPARE COMPLETED carries exactly the frozen c3c
    # three-entry mint tuple (carried proof pair, manifest pair,
    # work-plan pair) with the manifest and work-plan pairs resolving
    # the read view's validated manifest exactly;
    #
    # sequence-3 SPAWN INTENT carries exactly the frozen c4a
    # five-entry mint tuple (sequence-2 record pair, proof pair,
    # manifest pair, work-plan pair, descriptor pair) where the
    # descriptor pair must equal the descriptor independently
    # re-derived from the read view's own manifest through the
    # existing pure c4a derivation contracts — the content-addressed
    # comparison of the SPAWN intent evidence against the
    # manifest-derived expected task inventory;
    #
    # sequence-4 SPAWN COMPLETED carries exactly the frozen c4c2
    # three-entry mint tuple (inventory pair, descriptor pair,
    # sequence-3 record pair) with the descriptor pair equal to the
    # same re-derived descriptor and the sequence-3 pair resolving the
    # read view's own record. The inventory pair stays carried-opaque:
    # re-proving the c4c1 terminal inventory requires the
    # provider-outcome tables outside this slice's frozen read view,
    # so the SPAWN-positive classification never claims inventory or
    # downstream proof.
    manifest_pair = None
    work_plan_pair = None
    proof_pair = None
    descriptor_pair = None
    if head >= 2:
        if manifest_record is None:
            _corrupt()
        manifest = manifest_record.manifest
        completion = checkpoints[1]
        completion_pair = (
            completion.checkpoint_id,
            completion.semantic_fingerprint,
        )
        manifest_pair = (
            manifest.manifest_id,
            manifest.manifest_fingerprint,
        )
        work_plan_pair = (
            manifest.work_plan.plan_id,
            manifest.work_plan.sha256,
        )
        evidence = completion.evidence
        if (
            len(evidence) != 3
            or _pair(evidence[1]) != manifest_pair
            or _pair(evidence[2]) != work_plan_pair
        ):
            _corrupt()
        # The c3b proof identity is carried: its durable proof row is
        # outside this read view, and it is re-anchored transitively
        # by the descriptor comparison below.
        proof_pair = _pair(evidence[0])
    if head >= 3:
        evidence = checkpoints[2].evidence
        descriptor_pair = _rederived_descriptor_pair(
            scene, manifest, checkpoints[1], proof_pair
        )
        if (
            len(evidence) != 5
            or _pair(evidence[0]) != completion_pair
            or _pair(evidence[1]) != proof_pair
            or _pair(evidence[2]) != manifest_pair
            or _pair(evidence[3]) != work_plan_pair
            or _pair(evidence[4]) != descriptor_pair
        ):
            _corrupt()
    if head >= 4:
        evidence = checkpoints[3].evidence
        intent_pair = (
            checkpoints[2].checkpoint_id,
            checkpoints[2].semantic_fingerprint,
        )
        if (
            len(evidence) != 3
            or _pair(evidence[1]) != descriptor_pair
            or _pair(evidence[2]) != intent_pair
        ):
            _corrupt()
    if manifest_record is None:
        # The two genuine-absence shapes of the Codex scope correction:
        # the valid empty prefix of a registered occurrence whose
        # PREPARE has not yet emitted its sequence-1 intent, and the
        # valid sequence-1 lineage with the manifest row genuinely
        # absent in the same read view — either way, no plan was found
        # and the expected tasks stay unknown.
        return _observe(
            scene,
            SidecarPrepareSpawnAuditClassification.MISSING_PLAN,
            expected_task_ids=None,
        )
    manifest = manifest_record.manifest
    tasks: list = []
    task_positions: dict[str, tuple[int, int, int, object, object]] = {}
    unit_ordinal = 0
    for work_item_ordinal, item in enumerate(manifest.work_items, start=1):
        for task_ordinal, task in enumerate(item.tasks, start=1):
            unit_ordinal += 1
            tasks.append(task)
            task_positions[task.task_id] = (
                unit_ordinal,
                work_item_ordinal,
                task_ordinal,
                item,
                task,
            )
    # Every observed spawn unit must reconstruct as exactly one
    # distinct manifest task — the audit's own narrow comparison over
    # already-strictly-decoded values: identical task, work-item,
    # route, blind-packet, and output semantics and identical
    # flattening ordinals, with the descriptor's frozen unit count
    # equal to the manifest's task total. An extra or duplicate unit
    # is corruption, never a truncated observation.
    for record in scene.spawn_attempts:
        request = record.request
        position = task_positions.get(request.task_id)
        if position is None:
            _corrupt()
        unit_ordinal, work_item_ordinal, task_ordinal, item, task = position
        if (
            request.unit_ordinal != unit_ordinal
            or request.work_item_ordinal != work_item_ordinal
            or request.task_ordinal != task_ordinal
            or request.descriptor_unit_count != len(tasks)
            or request.work_item_id != item.work_item_id
            or request.work_item_semantic_sha256 != item.semantic_sha256
            or request.task_spec_sha256 != task.task_spec_sha256
            or request.route_id != task.route.route_id
            or request.route_fingerprint != task.route.route_fingerprint
            or request.blind_packet_id != task.blind_packet.blind_packet_id
            or request.blind_packet_sha256 != task.blind_packet.sha256
            or request.outputs != task.outputs
        ):
            _corrupt()
    expected_task_ids = tuple(task.task_id for task in tasks)
    if not tasks:
        # The manifest contract can strictly represent the empty
        # work-items tuple; report it as the bounded-plan observation
        # and never treat the empty set as success. Any spawn unit
        # observed beside an empty manifest is corruption and already
        # rejected above.
        return _observe(
            scene,
            SidecarPrepareSpawnAuditClassification.ZERO_EXPECTED_TASKS,
            expected_task_ids=expected_task_ids,
        )
    if head < _SPAWN_COMPLETION_SEQUENCE:
        return _observe(
            scene,
            SidecarPrepareSpawnAuditClassification.EXPECTED_SPAWN_MISSING,
            expected_task_ids=expected_task_ids,
        )
    return _observe(
        scene,
        (
            SidecarPrepareSpawnAuditClassification
            .SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN
        ),
        expected_task_ids=expected_task_ids,
    )


def _pair(item) -> tuple[str, str]:
    """Render one evidence ref as its plain identity pair."""

    return (item.ref, item.sha256)


def _rederived_descriptor_pair(
    scene: SidecarPrepareSpawnAuditScene,
    manifest,
    completion,
    proof_pair: tuple[str, str],
) -> tuple[str, str]:
    """Re-derive the c4a spawn descriptor identity from the read view.

    The exact existing pure c4a derivation contracts — the
    single-sourced canonical unit-fingerprint payload, the
    scene-bound unit id, the descriptor-fingerprint payload, and the
    descriptor id, imported from the c4a module exactly as the d3
    family imports its module-private pure checks — run over this
    read view's own strictly revalidated values: the occurrence and
    immutable parent binding, the sequence-2 completion record's
    identity and keys, the carried c3b proof pair, the validated
    manifest and work plan, and the manifest's complete ordered work
    items and tasks flattened in the frozen c4a order. The strict
    unit and descriptor constructors re-prove every derived
    fingerprint and id, so a hostile scene value fails construction
    and never reaches the comparison. Pure derivation only — no SQL,
    no genuine completion object, and no trust anchored outside the
    read view.
    """

    occurrence_id = scene.occurrence_id
    units: list[SidecarSpawnUnitDescriptor] = []
    for work_item_ordinal, item in enumerate(manifest.work_items, start=1):
        for task_ordinal, task in enumerate(item.tasks, start=1):
            unit_fingerprint = _sha256_hex(
                _canonical_dumps(
                    _unit_fingerprint_payload(
                        ordinal=len(units) + 1,
                        work_item_ordinal=work_item_ordinal,
                        task_ordinal=task_ordinal,
                        work_item_id=item.work_item_id,
                        work_item_semantic_sha256=item.semantic_sha256,
                        task_id=task.task_id,
                        task_spec_sha256=task.task_spec_sha256,
                        route_id=task.route.route_id,
                        route_fingerprint=task.route.route_fingerprint,
                        blind_packet_id=task.blind_packet.blind_packet_id,
                        blind_packet_sha256=task.blind_packet.sha256,
                        outputs=task.outputs,
                    )
                )
            )
            units.append(
                SidecarSpawnUnitDescriptor(
                    ordinal=len(units) + 1,
                    work_item_ordinal=work_item_ordinal,
                    task_ordinal=task_ordinal,
                    work_item_id=item.work_item_id,
                    work_item_semantic_sha256=item.semantic_sha256,
                    task_id=task.task_id,
                    task_spec_sha256=task.task_spec_sha256,
                    route_id=task.route.route_id,
                    route_fingerprint=task.route.route_fingerprint,
                    blind_packet_id=task.blind_packet.blind_packet_id,
                    blind_packet_sha256=task.blind_packet.sha256,
                    outputs=task.outputs,
                    unit_fingerprint=unit_fingerprint,
                    unit_id=_derive_unit_id(
                        occurrence_id=occurrence_id,
                        parent_job_fingerprint=scene.parent_job_fingerprint,
                        prepare_completion_checkpoint_id=(
                            completion.checkpoint_id
                        ),
                        unit_fingerprint=unit_fingerprint,
                    ),
                )
            )
    descriptor_values = dict(
        descriptor_contract_version=(
            SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION
        ),
        occurrence_id=occurrence_id,
        parent_job_identity=scene.parent_job.identity,
        parent_job_fingerprint=scene.parent_job_fingerprint,
        prepare_completion_checkpoint_id=completion.checkpoint_id,
        prepare_completion_fingerprint=completion.semantic_fingerprint,
        prepare_completion_operation_key=completion.operation_key,
        prepare_completion_idempotency_key=completion.idempotency_key,
        prepare_proof_id=proof_pair[0],
        prepare_proof_fingerprint=proof_pair[1],
        prepare_manifest_id=manifest.manifest_id,
        prepare_manifest_fingerprint=manifest.manifest_fingerprint,
        prepare_work_plan_id=manifest.work_plan.plan_id,
        prepare_work_plan_ref=manifest.work_plan.ref,
        prepare_work_plan_sha256=manifest.work_plan.sha256,
        spawn_units=tuple(units),
    )
    fingerprint = _sha256_hex(
        _canonical_dumps(
            _descriptor_fingerprint_payload_values(**descriptor_values)
        )
    )
    descriptor = SidecarSpawnIntentDescriptor(
        **descriptor_values,
        descriptor_fingerprint=fingerprint,
        descriptor_id=_derive_descriptor_id(
            occurrence_id=occurrence_id,
            prepare_completion_checkpoint_id=completion.checkpoint_id,
            descriptor_fingerprint=fingerprint,
        ),
    )
    return (descriptor.descriptor_id, descriptor.descriptor_fingerprint)


def _observe(
    scene: SidecarPrepareSpawnAuditScene,
    classification: SidecarPrepareSpawnAuditClassification,
    *,
    expected_task_ids: tuple[str, ...] | None,
) -> SidecarPrepareSpawnAuditObservation:
    """Assemble the one immutable redacted observation."""

    return SidecarPrepareSpawnAuditObservation(
        occurrence_id=scene.occurrence_id,
        classification=classification,
        checkpoint_head_sequence=len(scene.checkpoints),
        expected_task_count=(
            None if expected_task_ids is None else len(expected_task_ids)
        ),
        expected_task_ids=expected_task_ids,
        observed_spawn_unit_count=len(scene.spawn_attempts),
        parent_status=scene.parent_job.status,
        parent_attempt_count=scene.parent_job.attempt_count,
        parent_lease_owner=scene.parent_job.lease_owner,
        parent_lease_until=scene.parent_job.lease_until,
    )


def _fail_visible(
    occurrence_id: str,
    classification: SidecarPrepareSpawnAuditClassification,
) -> SidecarPrepareSpawnAuditObservation:
    """The one fail-visible observation shape: scope and class only."""

    return SidecarPrepareSpawnAuditObservation(
        occurrence_id=occurrence_id,
        classification=classification,
        checkpoint_head_sequence=None,
        expected_task_count=None,
        expected_task_ids=None,
        observed_spawn_unit_count=None,
        parent_status=None,
        parent_attempt_count=None,
        parent_lease_owner=None,
        parent_lease_until=None,
    )


def _corrupt() -> NoReturn:
    """Signal one present corruption found by the audit comparisons."""

    raise SidecarPrepareSpawnAuditReadCorruption(
        _SCENE_INTEGRITY_TEXT
    ) from None
