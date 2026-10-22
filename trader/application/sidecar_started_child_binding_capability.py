"""V3-04V3d4c6b genuine STARTED-child binding capability mint.

One isolated, read-only application capability mint over the frozen
contract ``docs/architecture/2026-10-22-v3-04v3d4c6b-started-child-
binding-capability-adr.md``: ``mint_started_sidecar_child_binding_
capability(store, root, completion, parent_job, policy,
child_job_id)`` calls the unchanged c5c projection entry exactly once
with its genuine source inputs, receives exactly one inert V2a
``RoutedAgentTask``, and — only after c5c has re-proved the complete
source/batch/publication/c5b/task/route lineage and the anchored
``SCHEDULED -> CLAIMED -> STARTED`` child chain — issues one
module-private child-binding capability. The entry accepts only the
same proof inputs c5c requires and nothing else: no caller-supplied
``AgentTask``, ``RoutedAgentTask``, capability field, receipt mapping,
task or route identity, task content, source/batch digest, event
head, route snapshot, policy, backend, runtime, or caller-selected
proof result. The complete proof and the task construction are
delegated to c5c, which remains the only routing policy and factory:
this module holds no route table, no central-factory call, and no
projection logic of its own, and every predecessor typed rejection
family propagates unchanged.

The capability immutably binds the exact child id; the occurrence,
unit ordinal, and complete batch cardinality; the original task
id/type/subject and task-spec digest; the V2a route role, route id,
route version, and route fingerprint; the c5c-issued source/batch
proof fingerprint; and the mint-time event-head observation (the
transition-event count plus the verified event-head fingerprint
carried out of the same c5c child-chain proof view). The source/batch
proof fingerprint is derived inside the c5c module — over the
verified c5b manifest/evidence lineage identities and fingerprints,
the complete registered batch's canonical source digest and
committed child-input publication bindings, and the selected
registration/task-binding/route identity — and is bound here
verbatim: this module never re-derives it and no caller field can
supply it. It is an opaque audit comparison value only — an audit
binding over c5c's verified observations, never a self-authenticating
proof — and authenticity comes only from this private mint path
after the one successful genuine c5c proof.

The capability records an observation from exactly one completed c5c
read. The child, lease, or event head can change immediately after
minting, and a later valid write invalidates nothing but makes the
recorded observation historical. It is not a current authorization,
dispatch credential, C2a/Gateway call credential, result-acceptance
proof, or receipt/publication association, and no code path may treat
an already-minted value as current authority: any separately
authorized future consumer must independently re-read and re-prove
every required source, child, lease, and event-head fact at its own
boundary or transaction and compare the exact capability binding.
This module deliberately provides no capability consumer, validator,
authorization surface, persistence, schema, external call, or
acceptance path, and it implements no durable INTENT and no
runtime-profile trust source (d5d1 remains blocked exactly as
recorded there).

Like the existing V2a/c5b/c5c capabilities, the binding capability is
a supported-Python-API boundary, not protection against reflection or
``object.__setattr__``: it has no public constructor, factory, or
export, its ``__init__`` requires the module-private mint token,
direct construction rejects with one fixed value-free text, and
supported copying, deep-copying, and serialization (pickling) are
fenced off with fixed rejections, so no supported public construction,
dataclass replacement, copy, or serialization path can create an
equivalent capability — two minted capabilities are never equal
either. The capability and the returned mint use fixed redacted
``repr`` texts, and every failure of this module is one fixed
value-free typed rejection with suppressed exception chaining: no
child id, task id, ref, digest, fingerprint, payload, path, token,
SQL, or hostile exception text is ever rendered.

The operation performs no write, SQL mutation, checkpoint append,
claim/lease change, schedule or due selection, fairness or admission
decision, backend/provider/runtime/Agent/Gateway call, result, output,
acceptance, publication, receipt, retry, child completion, or parent
sequence advancement. Production composition and behavior are
unchanged: no production call site is authorized, importing
``trader.application`` must never load this module, and this module
must not be imported by any scheduler, runtime, Agent, Product
Control, CLI, UI, V2, or trading module.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from trader.agents.routing import AgentRole, RoutedAgentTask
from trader.application.sidecar_child_envelope_policy import (
    SidecarChildEnvelopePolicyResult,
)
from trader.application.sidecar_child_routed_task_projection import (
    project_started_sidecar_child_routed_agent_task,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
)
from trader.jobs import DomainJob
from trader.persistence.store import CandidateStore

#: The frozen maximum cardinality of one descriptor unit batch (d3a).
_MAX_BATCH_UNITS = 64

#: The fixed bound of one bound identifier.
_IDENTIFIER_MAX_LENGTH = 256

_ENTRY_ARGUMENT_TEXT = (
    "the started-child binding capability mint requires one already-open "
    "isolated V3 store, one explicit child input root, one genuine "
    "committed spawn completion, its exact durable parent DomainJob, the "
    "matching child envelope policy result, and one bounded child job id"
)

_CAPABILITY_CONSTRUCTION_TEXT = (
    "the started-child binding capability is minted only by the one "
    "private mint path after the single successful genuine projection "
    "proof; no public construction path exists and copied field values "
    "are never a minted capability"
)

_CAPABILITY_IMMUTABLE_TEXT = (
    "the started-child binding capability is an immutable mint-time "
    "record and cannot be mutated"
)

_CAPABILITY_COPY_TEXT = (
    "the started-child binding capability cannot be copied; a copy is "
    "never a minted capability"
)

_CAPABILITY_SERIALIZATION_TEXT = (
    "the started-child binding capability cannot be serialized; "
    "serialized bytes are never a minted capability"
)

_MINT_SHAPE_TEXT = (
    "the started-child binding mint carries exactly one module-private "
    "binding capability and the one inert projection routed task"
)

_CAPABILITY_REPR_TEXT = "<started sidecar child binding capability>"

_MINT_REPR_TEXT = "<started sidecar child binding mint>"


class SidecarStartedChildBindingCapabilityRejection(Exception):
    """One typed fixed-secret-safe fail-closed mint failure.

    The fixed message text names only the failure category — a
    malformed entry argument, an unsupported capability construction,
    mutation, copy, or serialization attempt, or a malformed mint
    container. No rejected value, handle, id, fingerprint, payload,
    path, token, or source exception text is ever echoed, and
    ``from None`` at every raise site suppresses exception chaining.
    The predecessor seams keep their own typed families: the c5c
    projection, the d3c3 child-chain proof, the c5b lineage reader,
    and the persistence error taxonomy propagate their fixed
    value-free failures unchanged.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


class _MintToken:
    """Module-private construction token for the binding capability."""

    __slots__ = ()


_MINT_TOKEN = _MintToken()


class _StartedChildBindingCapability:
    """The one module-private immutable child-binding capability.

    Constructed only by :func:`mint_started_sidecar_child_binding_
    capability` through the module-private mint token, strictly after
    the one successful genuine c5c proof. Binds the exact child id;
    the occurrence, unit ordinal, and complete batch cardinality; the
    original task id/type/subject and task-spec digest; the V2a route
    role, id, version, and fingerprint; the c5c-issued source/batch
    proof fingerprint; and the mint-time event-head
    observation (event count plus the verified event-head
    fingerprint). Read access is by observation properties only — the
    values are observations, never authority — and the fixed redacted
    ``repr`` renders no bound value. There is no public constructor,
    factory, or export; direct construction without the token, and
    supported copying, deep-copying, pickling, attribute mutation,
    and attribute deletion all reject with one fixed value-free text.
    Equality is object identity: no two minted capabilities are ever
    equal, so no constructed lookalike can be an equivalent
    capability. Like every authority boundary in this family this is
    a supported-Python-API fence, not protection against reflection
    or ``object.__setattr__``.
    """

    __slots__ = (
        "_child_job_id",
        "_occurrence_id",
        "_unit_ordinal",
        "_batch_unit_count",
        "_task_id",
        "_task_type",
        "_subject_id",
        "_task_spec_sha256",
        "_route_role",
        "_route_id",
        "_route_version",
        "_route_fingerprint",
        "_source_batch_fingerprint",
        "_event_head_fingerprint",
        "_transition_event_count",
    )

    def __init__(
        self,
        token: _MintToken,
        *,
        child_job_id: str,
        occurrence_id: str,
        unit_ordinal: int,
        batch_unit_count: int,
        task_id: str,
        task_type: str,
        subject_id: str,
        task_spec_sha256: str,
        route_role: AgentRole,
        route_id: str,
        route_version: int,
        route_fingerprint: str,
        source_batch_fingerprint: str,
        event_head_fingerprint: str,
        transition_event_count: int,
    ) -> None:
        if token is not _MINT_TOKEN:
            _reject(_CAPABILITY_CONSTRUCTION_TEXT)
        # The mint path passes only c5c-proven values; this fence is
        # the internal invariant check that every bound observation
        # keeps its frozen exact shape.
        if (
            type(child_job_id) is not str
            or not child_job_id.strip()
            or len(child_job_id) > _IDENTIFIER_MAX_LENGTH
            or type(occurrence_id) is not str
            or not occurrence_id.strip()
            or len(occurrence_id) > _IDENTIFIER_MAX_LENGTH
            or type(task_id) is not str
            or not task_id.strip()
            or len(task_id) > _IDENTIFIER_MAX_LENGTH
            or type(task_type) is not str
            or not task_type.strip()
            or type(subject_id) is not str
            or not subject_id.strip()
            or type(route_id) is not str
            or not route_id.strip()
            or type(route_role) is not AgentRole
            or type(route_version) is not int
            or route_version < 1
            or type(unit_ordinal) is not int
            or not 1 <= unit_ordinal <= _MAX_BATCH_UNITS
            or type(batch_unit_count) is not int
            or not 1 <= batch_unit_count <= _MAX_BATCH_UNITS
            or unit_ordinal > batch_unit_count
            or type(transition_event_count) is not int
            or transition_event_count < 2
        ):
            _reject(_CAPABILITY_CONSTRUCTION_TEXT)
        if (
            not _is_hex64(task_spec_sha256)
            or not _is_hex64(route_fingerprint)
            or not _is_hex64(source_batch_fingerprint)
            or not _is_hex64(event_head_fingerprint)
        ):
            _reject(_CAPABILITY_CONSTRUCTION_TEXT)
        object.__setattr__(self, "_child_job_id", child_job_id)
        object.__setattr__(self, "_occurrence_id", occurrence_id)
        object.__setattr__(self, "_unit_ordinal", unit_ordinal)
        object.__setattr__(self, "_batch_unit_count", batch_unit_count)
        object.__setattr__(self, "_task_id", task_id)
        object.__setattr__(self, "_task_type", task_type)
        object.__setattr__(self, "_subject_id", subject_id)
        object.__setattr__(self, "_task_spec_sha256", task_spec_sha256)
        object.__setattr__(self, "_route_role", route_role)
        object.__setattr__(self, "_route_id", route_id)
        object.__setattr__(self, "_route_version", route_version)
        object.__setattr__(self, "_route_fingerprint", route_fingerprint)
        object.__setattr__(
            self, "_source_batch_fingerprint", source_batch_fingerprint
        )
        object.__setattr__(
            self, "_event_head_fingerprint", event_head_fingerprint
        )
        object.__setattr__(
            self, "_transition_event_count", transition_event_count
        )

    # -- the bound observations (read-only; never authority) -----------------

    @property
    def child_job_id(self) -> str:
        return self._child_job_id

    @property
    def occurrence_id(self) -> str:
        return self._occurrence_id

    @property
    def unit_ordinal(self) -> int:
        return self._unit_ordinal

    @property
    def batch_unit_count(self) -> int:
        return self._batch_unit_count

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def task_type(self) -> str:
        return self._task_type

    @property
    def subject_id(self) -> str:
        return self._subject_id

    @property
    def task_spec_sha256(self) -> str:
        return self._task_spec_sha256

    @property
    def route_role(self) -> AgentRole:
        return self._route_role

    @property
    def route_id(self) -> str:
        return self._route_id

    @property
    def route_version(self) -> int:
        return self._route_version

    @property
    def route_fingerprint(self) -> str:
        return self._route_fingerprint

    @property
    def source_batch_fingerprint(self) -> str:
        """The c5c-issued opaque audit comparison value.

        Derived inside the c5c projection over its verified
        manifest/evidence lineage, batch publications, and selected
        binding, and bound here verbatim. An audit binding, never
        authentication by itself: authenticity is only ever the private
        mint path after the genuine proof.
        """

        return self._source_batch_fingerprint

    @property
    def event_head_fingerprint(self) -> str:
        """The mint-time event-head observation of the verified chain."""

        return self._event_head_fingerprint

    @property
    def transition_event_count(self) -> int:
        return self._transition_event_count

    # -- the fixed fences -------------------------------------------------------

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_CAPABILITY_IMMUTABLE_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_CAPABILITY_IMMUTABLE_TEXT)

    def __copy__(self) -> NoReturn:
        _reject(_CAPABILITY_COPY_TEXT)

    def __deepcopy__(self, memo) -> NoReturn:
        _reject(_CAPABILITY_COPY_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_CAPABILITY_SERIALIZATION_TEXT)

    def __reduce_ex__(self, protocol) -> NoReturn:
        _reject(_CAPABILITY_SERIALIZATION_TEXT)

    def __repr__(self) -> str:
        return _CAPABILITY_REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarStartedChildBindingMint:
    """One redacted immutable mint result.

    Carries exactly the one module-private binding capability and the
    one inert genuine c5c ``RoutedAgentTask`` — nothing else: no
    receipt, publication, output, result, runtime handle, or effect
    claim. It grants no dispatch, claim, lease, execution, runtime,
    scheduling, child-success, parent-finish, acceptance, or trading
    authority, and the fixed redacted ``repr`` renders no bound value.
    """

    capability: _StartedChildBindingCapability
    routed_task: RoutedAgentTask

    _REPR_TEXT = _MINT_REPR_TEXT

    def __post_init__(self) -> None:
        if type(self.capability) is not _StartedChildBindingCapability:
            raise ValueError(_MINT_SHAPE_TEXT) from None
        if type(self.routed_task) is not RoutedAgentTask:
            raise ValueError(_MINT_SHAPE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the one public mint entry ---------------------------------------------------


def mint_started_sidecar_child_binding_capability(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    child_job_id: str,
) -> SidecarStartedChildBindingMint:
    """Mint one child-binding capability over the single c5c proof.

    Validates the entry arguments, then delegates the complete proof
    and task construction to the one unchanged c5c projection call:
    the genuine-source, current-policy, publication, c5b lineage,
    registration, anchored-chain, and route proofs all run inside c5c
    exactly once, and their typed rejections propagate unchanged. Only
    the exact successful c5c result mints the capability, binding its
    verified child/task/route observations, the c5c-issued source/batch
    proof fingerprint, and the event-head observation carried by the
    same child-chain proof view. Performs zero writes and zero
    backend/provider/runtime/Agent calls; every failure of this module
    is fixed, typed, and secret-safe.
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
    # The one genuine c5c proof: source, publication, lineage,
    # registration, anchored chain, and route — exactly once.
    projection = project_started_sidecar_child_routed_agent_task(
        store, root, completion, parent_job, policy, child_job_id
    )
    snapshot = projection.routed_task.snapshot
    task = projection.routed_task.task
    capability = _StartedChildBindingCapability(
        _MINT_TOKEN,
        child_job_id=projection.child_job_id,
        occurrence_id=projection.occurrence_id,
        unit_ordinal=projection.unit_ordinal,
        batch_unit_count=projection.batch_unit_count,
        task_id=task.identity.task_id,
        task_type=task.identity.task_type,
        subject_id=task.identity.subject_id,
        task_spec_sha256=projection.task_spec_sha256,
        route_role=snapshot.identity.role,
        route_id=snapshot.identity.route_key,
        route_version=snapshot.identity.route_version,
        route_fingerprint=snapshot.route_fingerprint,
        # The c5c-issued source/batch proof fingerprint, bound
        # verbatim: derived inside the projection module only after
        # its complete proofs succeeded, over the verified c5b
        # manifest/evidence lineage, the complete batch's committed
        # publications, and the selected registration/task-binding/
        # route identity — never re-derived or caller-suppliable here.
        source_batch_fingerprint=projection.source_batch_fingerprint,
        event_head_fingerprint=projection.event_head_fingerprint,
        transition_event_count=projection.transition_event_count,
    )
    return SidecarStartedChildBindingMint(
        capability=capability,
        routed_task=projection.routed_task,
    )


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe mint rejection."""

    raise SidecarStartedChildBindingCapabilityRejection(message) from None


_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_hex64(value: object) -> bool:
    """Whether the value is exactly one lowercase SHA-256 hex digest."""

    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )
