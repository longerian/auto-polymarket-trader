"""V3-04V2a central Agent routing/fallback policy (pure contracts only).

This module owns exactly one new authority boundary (the Codex-approved
contract ``docs/architecture/v3-04v2a-central-agent-routing-policy-plan.md``
is authoritative; this docstring maps it to code): a versioned immutable
central registry is the sole authority that may turn an approved
sidecar Agent role/route selection plus business inputs into an
``AgentTask``. The registry — never the call site — owns backend
identity, Agent profile, primary model, native fallback chain, tool
policy, output schema, task type, and prompt/policy binding. The one
public factory :func:`route_agent_task` accepts only an approved
:class:`AgentRouteSelection` and the task's
:class:`AgentTaskBusinessInputs`; it has no parameter, keyword escape
hatch, mutable config, environment lookup, callback, ``**kwargs``, or
alternate constructor through which a caller could provide or replace
a profile, model, fallback, tools, schema, prompt, policy, backend, or
task type. That is the code-level V3 regression for issue #238: the
historical explicit call-site model override is structurally absent,
not merely discouraged in prose.

The approved authority is held in module-private constants only —
``_APPROVED_ROUTE_POLICIES`` and ``_APPROVED_ACTIVE_ROUTE_IDENTITIES``
— and every type check, construction, and fingerprint the factory
path performs runs through frozen private bindings of the contract
classes. There is deliberately no public or package-level registry,
active-identity, or validator name the caller could reassign:
monkeypatching any public module attribute can neither swap the
approved policy nor alter a routed output or its acceptance, and the
only remaining tampering surface is reflection against private
internals, which is out of scope (this is an authority marker, not a
Python security sandbox).

The approved registry version 1 carries one active route per role for
the two daily-review judges (an approved pre-cutover V3 route
snapshot, not a claim about the deployed gateway): Judge A —
dedicated profile ``polymarket-judge-a``, primary ``kimi/k3`` with the
one native fallback ``zai/glm-5.2``; Judge B — dedicated profile
``polymarket-judge-b``, primary ``zai/glm-5.2`` with no fallback; both
routes are ``read_input``-only and share the same dual-judge output
schema identity and the same versioned judge prompt plus project eval
policy digests. The prompt and eval-policy refs are opaque
:class:`~trader.agents.contracts.ArtifactRef` declarations — the
versioned judge prompt template and the project eval policy pinned by
their exact baseline content digests as literal route-policy inputs:
this module performs no filesystem read and grants no path
permission, and changing either artifact requires a new route
version.

Registry construction is validated once at import and by the pure
public validator used by tests: every ``AgentRole`` member must be
covered by at least one policy and exactly one active identity; a
route identity may never repeat (not even byte-equal); a route key
may be reused only across versions of the same role's route family,
never by another role; per role the registered versions are contiguous
positive ``1..N`` with no duplicate version; and the active identity
is the highest registered version. An empty registry, a role subset,
a version gap, a duplicate version, or an active marker below the
latest therefore all reject.

The route fingerprint is the lowercase SHA-256 over canonical UTF-8
JSON (sorted keys, compact separators, ``ensure_ascii=False``,
explicit arrays preserving ordered tuple fields) of a
domain-separated payload covering exactly the route contract version,
role, route key, and route version; the task type; the backend kind
and profile id; the primary model and ordered fallback identities;
the ordered tool capabilities; the output schema name/version/hash;
and the prompt ref/hash and policy ref/hash. It never uses ``repr``,
dataclass serialization, caller mapping order, an ambient clock, file
metadata, environment, config, or runtime discovery.
:class:`AgentRouteSnapshot` carries the complete covered values plus
that recomputed fingerprint — direct construction must prove the
digest matches, so a digest alone is never sufficient provenance — and
:class:`RoutedAgentTask` proves its generated ``AgentTask`` exactly
matches its snapshot: task type, model request, tool policy, and
output schema equal the policy; the expected prompt equals the policy
prompt; only the invocation id and code revision came from business
inputs; every remaining task field equals those inputs. The routed
handoff additionally carries a module-private capability minted only
by the central factory and bound to that exact snapshot/task pair, so
a directly constructed lookalike — even with equal public fields —
rejects and can never become an approved V3-04V2b binding input. That
capability privately retains the pair's mint-time semantic
fingerprints and is immutable under ordinary supported operations,
and the module-private ``_validate_routed_agent_task_for_binding``
handoff lets V3-04V2b re-prove the capability, the mint-time
snapshot/task semantics, the reconstructed route fingerprint, the
still-active current registry resolution, and the task's policy-owned
fields before any backend binding — without exposing the private
registry or adding another public task factory.

Resolution fails closed with fixed secret-safe rejections and never
normalizes: an unknown role/key/version has no approved policy
identity; a known identity that is not the one active version for its
role is stale and is never silently upgraded; duplicate, mis-covered,
or conflicting registry entries reject at registry construction;
a corrupt snapshot fingerprint rejects; business-input defects reject
under the exact existing ``AgentTask`` invariants or this contract's
stricter input rules. The factory never chooses "latest", never
accepts an old route and returns a new one, and never falls back to
the fixed specialist profile. Published
``(role, route_key, route_version)`` policy bytes are immutable: any
policy change requires a new higher contiguous route version and a
new fingerprint, and the pure
:func:`validate_agent_route_policy_upgrade` used by tests enforces
the append-only upgrade discipline while the public factory keeps
resolving only the exact active identity.

This module constructs immutable in-memory values only. It never
invokes ``AgentGateway.run``, never calls an Agent backend, never
binds a real OpenClaw transport/profile, never schedules or allocates
anything, and changes no production or V2 routing. It imports only
the standard library and ``trader.agents.contracts``; no gateway,
backend, persistence, jobs, application, V2 orchestration, config,
prompt, or runtime module is imported, and no file, network, process
spawning, environment lookup, clock, or database access exists here.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from hashlib import sha256
from json import dumps
from typing import NoReturn

from trader.agents.contracts import (
    AGENT_CONTRACT_VERSION,
    IDENTIFIER_MAX_LENGTH,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    ModelIdentity,
    ModelRequest,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
)

#: The one central routing-policy contract version this module defines.
AGENT_ROUTE_POLICY_CONTRACT_VERSION = 1

#: Domain-separating schema tag of the route fingerprint payload.
AGENT_ROUTE_FINGERPRINT_SCHEMA = "v3.agent.route-policy.fingerprint.v1"

_HEX_DIGITS = frozenset("0123456789abcdef")


class AgentRole(StrEnum):
    """Typed sidecar Agent role one approved route serves."""

    DAILY_REVIEW_JUDGE_A = "daily_review.judge_a"
    DAILY_REVIEW_JUDGE_B = "daily_review.judge_b"


class AgentBackendKind(StrEnum):
    """Typed Agent backend kind an approved route is bound to."""

    OPENCLAW = "openclaw"


@dataclass(frozen=True, slots=True)
class AgentRouteIdentity:
    """Immutable identity of one approved route; fail-closed on construction.

    ``role`` must be an actual ``AgentRole`` member (a raw string is
    never coerced), ``route_key`` a bounded canonical identifier, and
    ``route_version`` a positive exact int (``bool`` is rejected).
    """

    role: AgentRole
    route_key: str
    route_version: int

    def __post_init__(self) -> None:
        _require_route_identity("identity", self)


@dataclass(frozen=True, slots=True)
class PromptPolicyBinding:
    """Immutable prompt and eval-policy artifact binding of one route."""

    prompt: ArtifactRef
    policy: ArtifactRef

    def __post_init__(self) -> None:
        _require_prompt_policy_binding("prompt_policy", self)


@dataclass(frozen=True, slots=True)
class AgentRoutePolicy:
    """One approved, complete routing policy; fail-closed on construction.

    Every policy-owned dimension of one Agent invocation: the task
    type, backend kind, Agent profile id, pinned model request with
    its ordered native fallback chain, restricted tool policy, output
    schema identity, and prompt/eval-policy binding. Published policy
    bytes are immutable: changing any field requires a new higher
    ``(role, route_key, route_version)`` entry, never a rewrite.
    """

    contract_version: int
    identity: AgentRouteIdentity
    task_type: str
    backend: AgentBackendKind
    agent_profile_id: str
    model_request: ModelRequest
    tool_policy: ToolPolicy
    output_schema: SchemaIdentity
    prompt_policy: PromptPolicyBinding

    def __post_init__(self) -> None:
        _require_route_policy_shape(
            contract_version=self.contract_version,
            identity=self.identity,
            task_type=self.task_type,
            backend=self.backend,
            agent_profile_id=self.agent_profile_id,
            model_request=self.model_request,
            tool_policy=self.tool_policy,
            output_schema=self.output_schema,
            prompt_policy=self.prompt_policy,
        )


@dataclass(frozen=True, slots=True)
class AgentRouteSelection:
    """The caller's approved role/route selection; nothing else.

    A selection names the exact active route identity exposed by its
    approved role contract. It carries no backend, profile, model,
    fallback, tool, schema, prompt, or task-type field a call site
    could override (issue #238).
    """

    identity: AgentRouteIdentity

    def __post_init__(self) -> None:
        _require_route_identity("identity", self.identity)


@dataclass(frozen=True, slots=True)
class AgentTaskBusinessInputs:
    """The entire caller-controlled input boundary of one routed task.

    Only business evidence may vary per call: task and subject
    identifiers, the nonempty unique input refs, the UTC
    creation/cutoff/deadline window, and the caller-allocated
    invocation id plus code revision. The record deliberately has no
    ``task_type``, backend, profile, ``ModelIdentity``,
    ``ModelRequest``, fallback, capability/model alias,
    ``ToolPolicy``, ``ToolCapability``, ``SchemaIdentity``,
    output-schema, prompt ref, policy ref, or route fingerprint
    field. Timestamps follow the exact existing ``AgentTask`` rule —
    only the real ``datetime`` class with an immutable zero-UTC
    ``datetime.timezone`` — and ``created_at`` must precede
    ``deadline`` while ``decision_cutoff`` cannot be after it.
    """

    task_id: str
    subject_id: str
    input_refs: tuple[ArtifactRef, ...]
    created_at: datetime
    decision_cutoff: datetime
    deadline: datetime
    invocation_id: str
    code_revision: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("task_id", self.task_id)
        _require_canonical_identifier("subject_id", self.subject_id)
        _require_tuple_of_artifact_refs("input_refs", self.input_refs)
        if not self.input_refs:
            _reject("input_refs must not be empty")
        refs = [artifact_ref.ref for artifact_ref in self.input_refs]
        if len(set(refs)) != len(refs):
            _reject("input_refs must not repeat a ref identifier")
        _require_utc("created_at", self.created_at)
        _require_utc("decision_cutoff", self.decision_cutoff)
        _require_utc("deadline", self.deadline)
        _require_canonical_identifier("invocation_id", self.invocation_id)
        if (
            type(self.code_revision) is not str
            or len(self.code_revision) != 40
            or any(
                char not in _HEX_DIGITS for char in self.code_revision
            )
        ):
            _reject("code_revision must be a lowercase Git commit identity")
        if self.created_at >= self.deadline:
            _reject("created_at must precede deadline")
        if self.decision_cutoff > self.deadline:
            _reject("decision_cutoff cannot be after deadline")


@dataclass(frozen=True, slots=True)
class AgentRouteSnapshot:
    """Complete covered policy values plus the proven route fingerprint.

    Direct construction must prove the fingerprint: the digest is
    recomputed from the snapshot's own covered fields and a mismatch
    rejects, so carrying a digest alone is never sufficient
    provenance and a corrupted snapshot fails closed.
    """

    contract_version: int
    identity: AgentRouteIdentity
    task_type: str
    backend: AgentBackendKind
    agent_profile_id: str
    model_request: ModelRequest
    tool_policy: ToolPolicy
    output_schema: SchemaIdentity
    prompt_policy: PromptPolicyBinding
    route_fingerprint: str

    def __post_init__(self) -> None:
        _require_route_policy_shape(
            contract_version=self.contract_version,
            identity=self.identity,
            task_type=self.task_type,
            backend=self.backend,
            agent_profile_id=self.agent_profile_id,
            model_request=self.model_request,
            tool_policy=self.tool_policy,
            output_schema=self.output_schema,
            prompt_policy=self.prompt_policy,
        )
        _require_sha256("route_fingerprint", self.route_fingerprint)
        if (
            self.route_fingerprint
            != _agent_route_fingerprint(
                contract_version=self.contract_version,
                identity=self.identity,
                task_type=self.task_type,
                backend=self.backend,
                agent_profile_id=self.agent_profile_id,
                model_request=self.model_request,
                tool_policy=self.tool_policy,
                output_schema=self.output_schema,
                prompt_policy=self.prompt_policy,
            )
        ):
            _reject("route_fingerprint must match the covered policy fields")


class _CentralFactoryToken:
    """Module-private construction token for the routed-task capability."""

    __slots__ = ()


_CENTRAL_FACTORY_TOKEN = _CentralFactoryToken()


class _CentralFactoryCapability:
    """Module-private capability minted only by the central factory.

    Bound by object identity to the exact :class:`AgentRouteSnapshot`
    and :class:`AgentTask` of that one routing, so a capability
    replayed against a different snapshot/task pair carries no proof.
    It is privately strengthened for V3-04V2b to also retain the
    mint-time semantic fingerprints of that exact pair — the snapshot's
    route fingerprint and the canonical digest of the complete task —
    so a later route-aware binding can re-prove neither value drifted
    after minting, and it is immutable under ordinary supported Python
    operations: attribute assignment and deletion reject with fixed
    text. It has no public constructor, factory, or export: the class
    and its token are reachable only outside the supported Python API,
    and like every authority boundary here this is not a sandbox
    against reflection.
    """

    __slots__ = (
        "_snapshot",
        "_task",
        "_snapshot_fingerprint",
        "_task_digest",
    )

    def __init__(
        self,
        token: _CentralFactoryToken,
        snapshot: AgentRouteSnapshot,
        task: AgentTask,
    ) -> None:
        if token is not _CENTRAL_FACTORY_TOKEN:
            _reject(
                "routed task capability is minted only by the central"
                " factory"
            )
        object.__setattr__(self, "_snapshot", snapshot)
        object.__setattr__(self, "_task", task)
        object.__setattr__(
            self, "_snapshot_fingerprint", snapshot.route_fingerprint
        )
        object.__setattr__(
            self, "_task_digest", _routed_task_binding_digest(task)
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the central factory capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the central factory capability is immutable")


@dataclass(frozen=True, slots=True)
class RoutedAgentTask:
    """The approved handoff of the central routing factory (V3-04V2a).

    Carries the complete route snapshot and the generated
    ``AgentTask`` plus the module-private central-factory capability
    in ``_capability`` — excluded from repr, equality, and hash.
    Construction proves the task exactly matches its snapshot: the
    task identity type is the policy-owned task type; the model
    request, tool policy, and output schema equal the snapshot
    exactly; the expected prompt equals the policy prompt. Only the
    invocation id and code revision came from business inputs; every
    remaining task field equals those inputs (enforced by the factory
    being the sole minting path). Direct construction of a lookalike,
    even with equal public fields, is rejected. Until V3-04V2b exists
    a routed task is inert: it invokes no backend and binds no
    transport.
    """

    snapshot: AgentRouteSnapshot
    task: AgentTask
    _capability: _CentralFactoryCapability | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def __post_init__(self) -> None:
        if type(self.snapshot) is not _ROUTE_SNAPSHOT_TYPE:
            _reject("snapshot must be an AgentRouteSnapshot")
        if type(self.task) is not _AGENT_TASK_TYPE:
            _reject("task must be an AgentTask")
        if type(self._capability) is not _CentralFactoryCapability:
            _reject("routed task requires the central factory capability")
        if (
            self._capability._snapshot is not self.snapshot
            or self._capability._task is not self.task
        ):
            _reject(
                "routed task capability does not match this snapshot"
                " and task"
            )
        if self.task.identity.task_type != self.snapshot.task_type:
            _reject(
                "task identity type must equal the route policy task type"
            )
        if self.task.model_request != self.snapshot.model_request:
            _reject("task model_request must equal the route policy")
        if self.task.tool_policy != self.snapshot.tool_policy:
            _reject("task tool_policy must equal the route policy")
        if self.task.output_schema != self.snapshot.output_schema:
            _reject("task output_schema must equal the route policy")
        if (
            self.task.expected_provenance.prompt
            != self.snapshot.prompt_policy.prompt
        ):
            _reject("task prompt must equal the route policy prompt")


#: Frozen private bindings of every contract type, stdlib type, and
#: constant the approved authority path consults. The public module
#: names above remain the caller-facing API, but reassigning any of
#: them can never alter validation, construction, fingerprinting, or
#: resolution here: only reflection against these private internals
#: could, which is out of scope. This closes the public-name
#: authority bypass of #238.
_ROLE_TYPE = AgentRole
_BACKEND_KIND_TYPE = AgentBackendKind
_ROUTE_IDENTITY_TYPE = AgentRouteIdentity
_PROMPT_POLICY_BINDING_TYPE = PromptPolicyBinding
_ROUTE_POLICY_TYPE = AgentRoutePolicy
_ROUTE_SELECTION_TYPE = AgentRouteSelection
_BUSINESS_INPUTS_TYPE = AgentTaskBusinessInputs
_ROUTE_SNAPSHOT_TYPE = AgentRouteSnapshot
_ROUTED_TASK_TYPE = RoutedAgentTask
_AGENT_TASK_TYPE = AgentTask
_TASK_IDENTITY_TYPE = TaskIdentity
_EXPECTED_PROVENANCE_TYPE = ExpectedProvenance
_MODEL_REQUEST_TYPE = ModelRequest
_TOOL_POLICY_TYPE = ToolPolicy
_SCHEMA_IDENTITY_TYPE = SchemaIdentity
_ARTIFACT_REF_TYPE = ArtifactRef
_DATETIME_TYPE = datetime
_TIMEZONE_TYPE = timezone
_TIMEDELTA_TYPE = timedelta
_IDENTIFIER_MAX_LENGTH = IDENTIFIER_MAX_LENGTH
_ROUTE_POLICY_CONTRACT_VERSION = AGENT_ROUTE_POLICY_CONTRACT_VERSION
_TASK_CONTRACT_VERSION = AGENT_CONTRACT_VERSION
_FINGERPRINT_SCHEMA = AGENT_ROUTE_FINGERPRINT_SCHEMA
_JSON_DUMPS = dumps
_SHA256 = sha256


def derive_agent_route_snapshot(
    policy: AgentRoutePolicy,
) -> AgentRouteSnapshot:
    """Derive the fingerprint-proven snapshot of one route policy.

    Pure and deterministic: the fingerprint is computed from the
    policy's covered fields and the snapshot constructor re-proves it,
    so the returned value always carries self-consistent provenance.
    Deriving a snapshot grants no routing authority — only
    :func:`route_agent_task` mints a routed handoff.
    """

    return _derive_agent_route_snapshot(policy)


def validate_agent_route_registry(
    policies: tuple[AgentRoutePolicy, ...],
    active_identities: tuple[AgentRouteIdentity, ...],
) -> None:
    """Pure registry-construction validator; fixed-text fail-closed.

    Rejects a non-tuple or non-exact entries, a repeated route
    identity (even byte-equal), a route key reused across agent roles
    (the same key across versions of one role's family is the legal
    upgrade shape), an active identity absent from the immutable
    policy set, an ``AgentRole`` member with zero policies or without
    exactly one active identity, non-contiguous or duplicated per-role
    versions, and an active identity that is not the highest
    registered version for its role. The module-owned approved
    registry is validated once at import through the same rules;
    tests call this directly on synthetic tuples to prove every
    registry-construction rejection.
    """

    _validate_agent_route_registry(policies, active_identities)


def validate_agent_route_policy_upgrade(
    previous_policies: tuple[AgentRoutePolicy, ...],
    previous_active_identities: tuple[AgentRouteIdentity, ...],
    upgraded_policies: tuple[AgentRoutePolicy, ...],
    upgraded_active_identities: tuple[AgentRouteIdentity, ...],
) -> None:
    """Pure registry-upgrade validator; fixed-text fail-closed.

    Enforces the append-only version-upgrade discipline: (1) every
    previous policy exists byte-for-byte in the upgraded registry;
    (2) no previous identity or fingerprint changed; (3) the active
    version for an existing role never decreases; (4) changing the
    active policy requires a strictly greater version; (5) a previous
    active identity never stays current after its role moved on — an
    already minted old selection is stale, never upgraded; and (6)
    duplicate, mis-covered, gapped, or conflicting identities reject
    through the registry-construction rules on both sides.
    """

    _validate_agent_route_registry(
        previous_policies, previous_active_identities
    )
    _validate_agent_route_registry(
        upgraded_policies, upgraded_active_identities
    )
    for previous in previous_policies:
        retained = any(
            previous == upgraded for upgraded in upgraded_policies
        )
        if not retained:
            _reject("previous route policies must be retained unchanged")
    for previous in previous_policies:
        previous_fingerprint = (
            _derive_agent_route_snapshot(previous).route_fingerprint
        )
        for upgraded in upgraded_policies:
            if upgraded.identity == previous.identity:
                if (
                    _derive_agent_route_snapshot(
                        upgraded
                    ).route_fingerprint
                    != previous_fingerprint
                ):
                    _reject(
                        "previous route fingerprints must not change"
                    )
    for previous_active in previous_active_identities:
        role = previous_active.role
        upgraded_active = next(
            identity
            for identity in upgraded_active_identities
            if identity.role is role
        )
        if upgraded_active.route_version < previous_active.route_version:
            _reject("active route versions must not decrease")
        if (
            upgraded_active != previous_active
            and upgraded_active.route_version
            <= previous_active.route_version
        ):
            _reject(
                "changing the active route requires a strictly greater"
                " version"
            )
        if (
            previous_active in upgraded_active_identities
            and upgraded_active != previous_active
        ):
            _reject(
                "a previous active route identity cannot stay active"
                " after its role changed route"
            )


def route_agent_task(
    selection: AgentRouteSelection, inputs: AgentTaskBusinessInputs
) -> RoutedAgentTask:
    """The single public central factory (V3-04V2a).

    Resolves the exact approved active identity named by
    ``selection`` against the module-private approved registry —
    accepting no custom registry and deriving nothing from task type,
    subject, profile, model, environment, config, or runtime state —
    then turns the caller's business evidence into the one
    ``AgentTask`` the approved policy owns. Unknown or stale
    identities, corrupt snapshots, and business-input defects fail
    closed with fixed secret-safe text; there is no normalization or
    fallback. The returned handoff is inert until V3-04V2b binds a
    route-aware backend transport.
    """

    if type(selection) is not _ROUTE_SELECTION_TYPE:
        _reject("selection must be an AgentRouteSelection")
    if type(inputs) is not _BUSINESS_INPUTS_TYPE:
        _reject("inputs must be an AgentTaskBusinessInputs")
    policy = _resolve_route_policy(
        selection.identity,
        _APPROVED_ROUTE_POLICIES,
        _APPROVED_ACTIVE_ROUTE_IDENTITIES,
    )
    snapshot = _derive_agent_route_snapshot(policy)
    task = _AGENT_TASK_TYPE(
        contract_version=_TASK_CONTRACT_VERSION,
        identity=_TASK_IDENTITY_TYPE(
            task_id=inputs.task_id,
            task_type=policy.task_type,
            subject_id=inputs.subject_id,
        ),
        model_request=policy.model_request,
        input_refs=inputs.input_refs,
        created_at=inputs.created_at,
        decision_cutoff=inputs.decision_cutoff,
        deadline=inputs.deadline,
        tool_policy=policy.tool_policy,
        output_schema=policy.output_schema,
        expected_provenance=_EXPECTED_PROVENANCE_TYPE(
            invocation_id=inputs.invocation_id,
            prompt=policy.prompt_policy.prompt,
            code_revision=inputs.code_revision,
        ),
    )
    return _ROUTED_TASK_TYPE(
        snapshot=snapshot,
        task=task,
        _capability=_CentralFactoryCapability(
            _CENTRAL_FACTORY_TOKEN, snapshot, task
        ),
    )


def _carries_central_factory_capability(
    routed: RoutedAgentTask,
) -> bool:
    """Whether ``routed`` carries this module's private factory proof.

    The supported-Python-API authority boundary the future V3-04V2b
    backend binding will consume: the answer is true only for an
    exact routed handoff whose module-private capability was minted
    by this module's central factory for that exact snapshot and
    task. A bare constructed lookalike, a mutated marker, or a
    genuine capability replayed against a different pair carries
    none. Never raises and never renders any value.
    """

    if type(routed) is not _ROUTED_TASK_TYPE:
        return False
    capability = routed._capability
    if type(capability) is not _CentralFactoryCapability:
        return False
    return (
        capability._snapshot is routed.snapshot
        and capability._task is routed.task
    )


#: Domain-separating schema tag of the mint-time routed-task digest
#: retained by the private central-factory capability (V3-04V2b).
_ROUTED_TASK_BINDING_SCHEMA = "v3.agent.routed-task-binding.v1"


def _routed_task_binding_digest(task: AgentTask) -> str:
    """Mint-time canonical digest of one complete routed ``AgentTask``.

    Covers every task field — nested identity, complete model request
    with its ordered fallback tuple, ordered input refs/hashes, the
    UTC timing window, ordered tool capabilities, output schema, and
    the complete expected provenance — over deterministic canonical
    JSON, so any post-mint drift in any covered value changes it.
    """

    payload = {
        "$schema": _ROUTED_TASK_BINDING_SCHEMA,
        "contract_version": task.contract_version,
        "identity": {
            "task_id": task.identity.task_id,
            "task_type": task.identity.task_type,
            "subject_id": task.identity.subject_id,
        },
        "model_request": {
            "primary": {
                "provider": task.model_request.primary.provider,
                "model": task.model_request.primary.model,
            },
            "capability": task.model_request.capability,
            "fallbacks": [
                {
                    "provider": fallback.provider,
                    "model": fallback.model,
                }
                for fallback in task.model_request.fallbacks
            ],
        },
        "input_refs": [
            [ref.ref, ref.sha256] for ref in task.input_refs
        ],
        "timing": {
            "created_at": task.created_at.isoformat(),
            "decision_cutoff": task.decision_cutoff.isoformat(),
            "deadline": task.deadline.isoformat(),
        },
        "tool_capabilities": [
            capability.value
            for capability in task.tool_policy.capabilities
        ],
        "output_schema": {
            "name": task.output_schema.name,
            "version": task.output_schema.version,
            "sha256": task.output_schema.sha256,
        },
        "expected_provenance": {
            "invocation_id": (
                task.expected_provenance.invocation_id
            ),
            "prompt": {
                "ref": task.expected_provenance.prompt.ref,
                "sha256": task.expected_provenance.prompt.sha256,
            },
            "code_revision": task.expected_provenance.code_revision,
        },
    }
    return _SHA256(
        _canonical_json(payload).encode("utf-8")
    ).hexdigest()


def _validate_routed_agent_task_for_binding(
    routed: RoutedAgentTask,
) -> None:
    """Module-private V2a validation handoff consumed by V3-04V2b.

    Proves — before any profile-source, profile-verifier, or transport
    call is allowed — that ``routed`` is one genuine, current central-
    factory handoff: (1) it is the exact :class:`RoutedAgentTask`
    class carrying this module's private capability minted for that
    exact snapshot/task pair; (2) the capability's mint-time snapshot
    and complete task semantics still equal the supplied values, so
    nothing drifted after minting; (3) reconstructing the complete
    snapshot succeeds and its route fingerprint recomputes exactly
    from every covered field; (4) the snapshot identity still resolves
    against the module-owned private current registry, the route is
    still the one active version for its role, and the resolved
    snapshot equals the supplied one; and (5) reconstructing the
    complete task succeeds and its policy-owned fields — task type,
    primary and ordered fallbacks, tools, schema, and prompt binding —
    exactly equal the current route snapshot. Every failure is one
    fixed secret-safe rejection; no registry, current-route query,
    alternate constructor, repair, latest-version selection, or silent
    upgrade is exposed.
    """

    if type(routed) is not _ROUTED_TASK_TYPE:
        _reject("routed must be a RoutedAgentTask")
    if not _carries_central_factory_capability(routed):
        _reject("routed task requires the central factory capability")
    capability = routed._capability
    snapshot = routed.snapshot
    task = routed.task

    # (2)/(3) the covered policy shape is still exact, and the route
    # fingerprint still recomputes from the snapshot's own fields and
    # equals the capability's mint-time fingerprint.
    _require_route_policy_shape(
        contract_version=snapshot.contract_version,
        identity=snapshot.identity,
        task_type=snapshot.task_type,
        backend=snapshot.backend,
        agent_profile_id=snapshot.agent_profile_id,
        model_request=snapshot.model_request,
        tool_policy=snapshot.tool_policy,
        output_schema=snapshot.output_schema,
        prompt_policy=snapshot.prompt_policy,
    )
    try:
        rebuilt_snapshot = _ROUTE_SNAPSHOT_TYPE(
            contract_version=snapshot.contract_version,
            identity=snapshot.identity,
            task_type=snapshot.task_type,
            backend=snapshot.backend,
            agent_profile_id=snapshot.agent_profile_id,
            model_request=snapshot.model_request,
            tool_policy=snapshot.tool_policy,
            output_schema=snapshot.output_schema,
            prompt_policy=snapshot.prompt_policy,
            route_fingerprint=snapshot.route_fingerprint,
        )
    except Exception:
        _reject("route snapshot must reconstruct exactly with its fingerprint")
    if rebuilt_snapshot != snapshot:
        _reject("route snapshot must reconstruct exactly with its fingerprint")
    if rebuilt_snapshot.route_fingerprint != capability._snapshot_fingerprint:
        _reject(
            "route snapshot no longer matches its mint-time fingerprint"
        )

    # (4) the identity still resolves against the module-owned private
    # current registry as the active version of its role, and the
    # resolved complete snapshot equals the supplied one.
    policy = _resolve_route_policy(
        snapshot.identity,
        _APPROVED_ROUTE_POLICIES,
        _APPROVED_ACTIVE_ROUTE_IDENTITIES,
    )
    if _derive_agent_route_snapshot(policy) != snapshot:
        _reject("route snapshot must equal the current approved active route")

    # (5) reconstructing the complete task succeeds, its semantics
    # still equal the capability's mint-time digest, and its
    # policy-owned fields exactly equal the current route snapshot.
    try:
        rebuilt_task = _AGENT_TASK_TYPE(
            contract_version=task.contract_version,
            identity=task.identity,
            model_request=task.model_request,
            input_refs=task.input_refs,
            created_at=task.created_at,
            decision_cutoff=task.decision_cutoff,
            deadline=task.deadline,
            tool_policy=task.tool_policy,
            output_schema=task.output_schema,
            expected_provenance=task.expected_provenance,
        )
        digest = _routed_task_binding_digest(rebuilt_task)
    except Exception:
        _reject("routed task must reconstruct exactly with its semantics")
    if rebuilt_task != task:
        _reject("routed task must reconstruct exactly with its semantics")
    if digest != capability._task_digest:
        _reject("routed task no longer matches its mint-time semantics")
    if rebuilt_task.identity.task_type != snapshot.task_type:
        _reject("routed task type must equal the current route snapshot")
    if rebuilt_task.model_request != snapshot.model_request:
        _reject(
            "routed task model request must equal the current route"
            " snapshot"
        )
    if rebuilt_task.tool_policy != snapshot.tool_policy:
        _reject(
            "routed task tool policy must equal the current route"
            " snapshot"
        )
    if rebuilt_task.output_schema != snapshot.output_schema:
        _reject(
            "routed task output schema must equal the current route"
            " snapshot"
        )
    if (
        rebuilt_task.expected_provenance.prompt
        != snapshot.prompt_policy.prompt
    ):
        _reject(
            "routed task prompt must equal the current route snapshot"
            " prompt"
        )


def _resolve_route_policy(
    identity: AgentRouteIdentity,
    policies: tuple[AgentRoutePolicy, ...],
    active_identities: tuple[AgentRouteIdentity, ...],
) -> AgentRoutePolicy:
    """Resolve one exact identity against one registry; fail-closed."""

    for policy in policies:
        if policy.identity == identity:
            if identity in active_identities:
                return policy
            _reject(
                "route identity is not the active version for its"
                " agent role"
            )
    if any(
        policy.identity.role is identity.role for policy in policies
    ):
        _reject(
            "agent route identity has no approved route policy for"
            " its agent role"
        )
    _reject("agent role has no approved route policy")


def _derive_agent_route_snapshot(
    policy: AgentRoutePolicy,
) -> AgentRouteSnapshot:
    """Private derivation used by the factory and the validators."""

    if type(policy) is not _ROUTE_POLICY_TYPE:
        _reject("policy must be an AgentRoutePolicy")
    return _ROUTE_SNAPSHOT_TYPE(
        contract_version=policy.contract_version,
        identity=policy.identity,
        task_type=policy.task_type,
        backend=policy.backend,
        agent_profile_id=policy.agent_profile_id,
        model_request=policy.model_request,
        tool_policy=policy.tool_policy,
        output_schema=policy.output_schema,
        prompt_policy=policy.prompt_policy,
        route_fingerprint=_agent_route_fingerprint(
            contract_version=policy.contract_version,
            identity=policy.identity,
            task_type=policy.task_type,
            backend=policy.backend,
            agent_profile_id=policy.agent_profile_id,
            model_request=policy.model_request,
            tool_policy=policy.tool_policy,
            output_schema=policy.output_schema,
            prompt_policy=policy.prompt_policy,
        ),
    )


def _validate_agent_route_registry(
    policies: tuple[AgentRoutePolicy, ...],
    active_identities: tuple[AgentRouteIdentity, ...],
) -> None:
    """Private registry rules used by the wrapper, upgrade, and import."""

    if type(policies) is not tuple:
        _reject("policies must be a tuple")
    if type(active_identities) is not tuple:
        _reject("active_identities must be a tuple")
    for policy in policies:
        if type(policy) is not _ROUTE_POLICY_TYPE:
            _reject("policies items must be AgentRoutePolicy values")
    for identity in active_identities:
        if type(identity) is not _ROUTE_IDENTITY_TYPE:
            _reject(
                "active_identities items must be AgentRouteIdentity values"
            )
    seen_identities: set[AgentRouteIdentity] = set()
    for policy in policies:
        if policy.identity in seen_identities:
            _reject("route policies must not repeat a route identity")
        seen_identities.add(policy.identity)
    key_roles: dict[str, set[AgentRole]] = {}
    for policy in policies:
        users = key_roles.setdefault(policy.identity.route_key, set())
        users.add(policy.identity.role)
    for users in key_roles.values():
        if len(users) > 1:
            _reject("route keys must not be reused across agent roles")
    for identity in active_identities:
        if identity not in seen_identities:
            _reject(
                "every active route identity must exist in the policy set"
            )
    for role in _ROLE_TYPE:
        role_policies = [
            policy
            for policy in policies
            if policy.identity.role is role
        ]
        if not role_policies:
            _reject(
                "every agent role requires at least one approved route"
                " policy"
            )
        role_actives = [
            identity
            for identity in active_identities
            if identity.role is role
        ]
        if len(role_actives) != 1:
            _reject(
                "every agent role requires exactly one active route"
                " identity"
            )
        versions = sorted(
            policy.identity.route_version for policy in role_policies
        )
        if versions != list(range(1, len(versions) + 1)):
            _reject("route versions must be contiguous per agent role")
        if role_actives[0].route_version != versions[-1]:
            _reject(
                "the active route must be the highest registered version"
            )


def _agent_route_fingerprint(
    contract_version: int,
    identity: AgentRouteIdentity,
    task_type: str,
    backend: AgentBackendKind,
    agent_profile_id: str,
    model_request: ModelRequest,
    tool_policy: ToolPolicy,
    output_schema: SchemaIdentity,
    prompt_policy: PromptPolicyBinding,
) -> str:
    """Lowercase SHA-256 over the canonical covered-policy payload."""

    payload = {
        "$schema": _FINGERPRINT_SCHEMA,
        "route_contract_version": contract_version,
        "role": identity.role.value,
        "route_key": identity.route_key,
        "route_version": identity.route_version,
        "task_type": task_type,
        "backend": backend.value,
        "agent_profile_id": agent_profile_id,
        "primary_model": {
            "provider": model_request.primary.provider,
            "model": model_request.primary.model,
        },
        "fallback_models": [
            {
                "provider": fallback.provider,
                "model": fallback.model,
            }
            for fallback in model_request.fallbacks
        ],
        "tool_capabilities": [
            capability.value for capability in tool_policy.capabilities
        ],
        "output_schema": {
            "name": output_schema.name,
            "version": output_schema.version,
            "sha256": output_schema.sha256,
        },
        "prompt": {
            "ref": prompt_policy.prompt.ref,
            "sha256": prompt_policy.prompt.sha256,
        },
        "policy": {
            "ref": prompt_policy.policy.ref,
            "sha256": prompt_policy.policy.sha256,
        },
    }
    return _SHA256(
        _canonical_json(payload).encode("utf-8")
    ).hexdigest()


def _canonical_json(payload: object) -> str:
    """Deterministic JSON: sorted keys, compact, unicode kept."""

    return _JSON_DUMPS(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection used by every check.

    The message names only the field and the expectation — a rejected
    value is never rendered into it — and ``from None`` suppresses
    exception chaining, so an exception active at the raise site can
    never travel into any later ``str``/``repr``/traceback rendering
    of the rejection.
    """

    raise ValueError(message) from None


def _require_canonical_identifier(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > _IDENTIFIER_MAX_LENGTH
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be a canonical identifier")


def _require_route_contract_version(name: str, value: int) -> None:
    if (
        type(value) is not int
        or value != _ROUTE_POLICY_CONTRACT_VERSION
    ):
        _reject(
            f"{name} must be exactly {_ROUTE_POLICY_CONTRACT_VERSION}"
        )


def _require_positive_int(name: str, value: int) -> None:
    if type(value) is not int or value < 1:
        _reject(f"{name} must be a positive integer")


def _require_sha256(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_utc(name: str, value: datetime) -> None:
    """Require the exact ``datetime`` with an immutable zero-UTC zone."""

    if (
        type(value) is not _DATETIME_TYPE
        or type(value.tzinfo) is not _TIMEZONE_TYPE
        or value.utcoffset() != _TIMEDELTA_TYPE(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_tuple_of_artifact_refs(
    name: str, value: tuple
) -> None:
    if type(value) is not tuple:
        _reject(f"{name} must be a tuple")
    for item in value:
        if type(item) is not _ARTIFACT_REF_TYPE:
            _reject(f"{name} items must be ArtifactRef values")


def _require_route_identity(name: str, identity: AgentRouteIdentity) -> None:
    if type(identity) is not _ROUTE_IDENTITY_TYPE:
        _reject(f"{name} must be an AgentRouteIdentity")
    if type(identity.role) is not _ROLE_TYPE:
        _reject("identity role must be an AgentRole member")
    _require_canonical_identifier(
        "identity route_key", identity.route_key
    )
    _require_positive_int("identity route_version", identity.route_version)


def _require_prompt_policy_binding(
    name: str, binding: PromptPolicyBinding
) -> None:
    if type(binding) is not _PROMPT_POLICY_BINDING_TYPE:
        _reject(f"{name} must be a PromptPolicyBinding")
    if type(binding.prompt) is not _ARTIFACT_REF_TYPE:
        _reject("prompt_policy prompt must be an ArtifactRef")
    if type(binding.policy) is not _ARTIFACT_REF_TYPE:
        _reject("prompt_policy policy must be an ArtifactRef")


def _require_route_policy_shape(
    contract_version: int,
    identity: AgentRouteIdentity,
    task_type: str,
    backend: AgentBackendKind,
    agent_profile_id: str,
    model_request: ModelRequest,
    tool_policy: ToolPolicy,
    output_schema: SchemaIdentity,
    prompt_policy: PromptPolicyBinding,
) -> None:
    """Shared exact-type shape of one complete routing policy."""

    _require_route_contract_version("contract_version", contract_version)
    _require_route_identity("identity", identity)
    _require_canonical_identifier("task_type", task_type)
    if type(backend) is not _BACKEND_KIND_TYPE:
        _reject("backend must be an AgentBackendKind member")
    _require_canonical_identifier(
        "agent_profile_id", agent_profile_id
    )
    if type(model_request) is not _MODEL_REQUEST_TYPE:
        _reject("model_request must be a ModelRequest")
    if type(tool_policy) is not _TOOL_POLICY_TYPE:
        _reject("tool_policy must be a ToolPolicy")
    if type(output_schema) is not _SCHEMA_IDENTITY_TYPE:
        _reject("output_schema must be a SchemaIdentity")
    _require_prompt_policy_binding("prompt_policy", prompt_policy)


#: Canonical deterministic bytes of the documented six-field dual-judge
#: output contract (``case_id``, ``judge_id``, ``label``,
#: ``confidence``, ``material_evidence_ids``, ``rationale``) the judge
#: routes pin. A declaration only: this slice changes no
#: ``dual_judge`` validation semantics and installs no runtime schema
#: source.
DUAL_JUDGE_OUTPUT_SCHEMA_BYTES = _canonical_json(
    {
        "type": "object",
        "required": [
            "case_id",
            "judge_id",
            "label",
            "confidence",
            "material_evidence_ids",
            "rationale",
        ],
        "properties": {
            "case_id": {"type": "string"},
            "judge_id": {"type": "string"},
            "label": {
                "type": "string",
                "enum": ["CLEAR", "WATCH", "VETO"],
            },
            "confidence": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
            },
            "material_evidence_ids": {
                "type": "array",
                "items": {"type": "string"},
            },
            "rationale": {"type": "string", "maxLength": 500},
        },
    }
)

_DUAL_JUDGE_OUTPUT_SCHEMA = SchemaIdentity(
    name="dual_judge_output",
    version=1,
    sha256=sha256(
        DUAL_JUDGE_OUTPUT_SCHEMA_BYTES.encode("utf-8")
    ).hexdigest(),
)

#: Opaque prompt artifact binding of both judge routes: the versioned
#: judge prompt template, pinned by its exact baseline content digest.
_JUDGE_PROMPT = ArtifactRef(
    ref="evals/research/judge-prompt-template.md",
    sha256=(
        "72d43229285eebe4c465ef0f5802257c26dbd2d356713532f464fef1b35c81de"
    ),
)

#: Opaque project eval policy artifact binding of both judge routes:
#: the daily-operator skill's eval policy reference, pinned by its
#: exact baseline digest (an approved route-policy literal; this
#: module never reads the file).
_JUDGE_EVAL_POLICY = ArtifactRef(
    ref=".agents/skills/run-polymarket-daily/references/evals.md",
    sha256=(
        "08a7b5bf26365b5c7b5f674a1cfec58af3015d2e548b7fadc03ab452bd7019fc"
    ),
)

_JUDGE_PROMPT_POLICY = PromptPolicyBinding(
    prompt=_JUDGE_PROMPT, policy=_JUDGE_EVAL_POLICY
)

_JUDGE_TOOL_POLICY = ToolPolicy(
    capabilities=(ToolCapability.READ_INPUT,)
)

#: Approved registry entry: daily-review Judge A (route version 1).
JUDGE_A_ROUTE_POLICY = AgentRoutePolicy(
    contract_version=AGENT_ROUTE_POLICY_CONTRACT_VERSION,
    identity=AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_A,
        route_key="daily-review-judge-a-openclaw",
        route_version=1,
    ),
    task_type="daily_review.dual_judge",
    backend=AgentBackendKind.OPENCLAW,
    agent_profile_id="polymarket-judge-a",
    model_request=ModelRequest(
        primary=ModelIdentity(provider="kimi", model="k3"),
        fallbacks=(
            ModelIdentity(provider="zai", model="glm-5.2"),
        ),
    ),
    tool_policy=_JUDGE_TOOL_POLICY,
    output_schema=_DUAL_JUDGE_OUTPUT_SCHEMA,
    prompt_policy=_JUDGE_PROMPT_POLICY,
)

#: Approved registry entry: daily-review Judge B (route version 1).
JUDGE_B_ROUTE_POLICY = AgentRoutePolicy(
    contract_version=AGENT_ROUTE_POLICY_CONTRACT_VERSION,
    identity=AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_B,
        route_key="daily-review-judge-b-openclaw",
        route_version=1,
    ),
    task_type="daily_review.dual_judge",
    backend=AgentBackendKind.OPENCLAW,
    agent_profile_id="polymarket-judge-b",
    model_request=ModelRequest(
        primary=ModelIdentity(provider="zai", model="glm-5.2"),
        fallbacks=(),
    ),
    tool_policy=_JUDGE_TOOL_POLICY,
    output_schema=_DUAL_JUDGE_OUTPUT_SCHEMA,
    prompt_policy=_JUDGE_PROMPT_POLICY,
)

#: The module-private immutable approved registry the central factory
#: resolves against — never a public or package-level name, so no
#: call site can reassign it (issue #238). Validated once at import;
#: there is no external registration or mutation API.
_APPROVED_ROUTE_POLICIES: tuple[AgentRoutePolicy, ...] = (
    JUDGE_A_ROUTE_POLICY,
    JUDGE_B_ROUTE_POLICY,
)

#: The module-private one-active-identity-per-role view of the
#: approved registry.
_APPROVED_ACTIVE_ROUTE_IDENTITIES: tuple[AgentRouteIdentity, ...] = (
    JUDGE_A_ROUTE_POLICY.identity,
    JUDGE_B_ROUTE_POLICY.identity,
)

# The module-owned approved registry is validated once at import:
# a duplicate, mis-covered, gapped, or conflicting entry fails the
# import rather than ever reaching a call site.
_validate_agent_route_registry(
    _APPROVED_ROUTE_POLICIES, _APPROVED_ACTIVE_ROUTE_IDENTITIES
)
