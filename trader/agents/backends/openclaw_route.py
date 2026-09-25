"""V3-04V2b route-aware OpenClaw backend/profile binding (facade only).

This module owns exactly one new authority boundary (the Codex-approved
contract
``docs/architecture/v3-04v2b-route-aware-openclaw-backend-binding-plan.md``
is authoritative; this docstring maps it to code): only a genuine,
current V3-04V2a :class:`~trader.agents.routing.RoutedAgentTask` may
be bound to an OpenClaw transport invocation, and the selected
OpenClaw profile plus its runtime model/fallback/tool configuration
must come only from, and be proven exactly equal to, that routed
task's approved route snapshot before the transport is called. The
approved shape is a route-aware facade which creates one
invocation-local bound OpenClaw backend and one invocation-local
execution-evidence verifier decorator, then delegates the actual
acceptance decision to the existing
:class:`~trader.agents.gateway.AgentGateway`. This is the executable
regression for issue #238: the historical explicit call-site
``model=...`` spawn override is structurally unrepresentable here,
and the task envelope's ``models``/``tools`` values stay audit/echo
metadata that are never copied into any explicit OpenClaw spawn
model/provider/fallback/tool override.

``RouteAwareOpenClawFacade`` holds only injected ports — the distinct
southbound :class:`OpenClawRouteBoundTransport` port, the
profile-evidence source/verifier, and the existing gateway
artifact/schema/evidence/validator/clock ports — and no
route-selection value. Its one public invocation method ``run``
accepts exactly one ``RoutedAgentTask`` and no bare
``AgentTask``, ``ModelRequest``, model string, profile string,
fallback list, tool policy, registry, routing keyword, callback, or
``**kwargs``. Construction accepts only those ports. There is no
compatibility fallback to the fixed ``polymarket-specialist``
backend, no profile choice by task type or model identity, and no
retry: the facade never calls the existing fixed-profile
:class:`~trader.agents.backends.openclaw.OpenClawBackend`.

Every invocation re-proves, before any profile-source,
profile-verifier, or transport call, that the routed handoff is
genuine and current through the module-private V2a validation
handoff ``_validate_routed_agent_task_for_binding``: the exact
central-factory capability bound to that exact snapshot/task pair,
the capability's mint-time snapshot/task semantics, the reconstructed
route fingerprint, the still-active private-registry resolution, and
the task's policy-owned fields. A bare task, a constructed lookalike,
a subclass, a replayed or absent capability, an unknown or stale
route, or any covered field corruption rejects with one fixed
secret-safe ``ValueError`` and zero transport calls.

The frozen read-only runtime profile-evidence boundary is
:class:`OpenClawRuntimeProfileEvidence` — profile id, primary
``ModelIdentity``, ordered native fallback identities, ordered
``ToolPolicy``, exact UTC ``observed_at``/``valid_until``, the
source-proof ``ArtifactRef``, and a deterministic
domain-separated lowercase-SHA-256 fingerprint over every evidence
field except the fingerprint itself. Construction is strict and
non-coercing (exact nested contract classes, exact tuples, exact
builtin scalars, immutable zero-UTC datetimes, a nonempty validity
window) and proves the digest, so a corrupt digest or invalid shape
is unrepresentable. The evidence is read exactly once through the
injected :class:`OpenClawRuntimeProfileEvidenceSource` with
``snapshot.agent_profile_id``; zero rows is missing, more than one
row is conflicting even when byte-equal, and a wrong return type or
exception is unprovable. For the sole row the facade independently
requires exact equality with the snapshot's profile id, primary
model, ordered native fallbacks, and ordered tool policy, a validity
window covering the one trusted clock read, and the exact boolean
``True`` from the injected
:class:`OpenClawRuntimeProfileEvidenceVerifier`. The verifier
authenticates the trusted source/profile proof; it cannot choose,
normalize, repair, replace, or override any field, and because the
facade owns every snapshot-equality and freshness decision, a
permissive verifier can never make a mismatched profile eligible.
Missing, stale, future, conflicting, wrong-profile, wrong-primary,
reordered/wrong-fallback, wrong-tool, corrupt-digest, wrong-type,
exception, false, or non-boolean evidence fails closed before the
transport is called, and there is no fallback to another profile or
route. No concrete production source/verifier exists in this slice:
tests inject fakes only, and this boundary neither reads nor
authorizes runtime config.

After both proofs the facade mints one invocation-local binding
capability (module-private, immutable, never exported) and constructs
the outbound :class:`OpenClawRouteBoundTransportRequest` from it
only. The request carries the existing transport contract version,
the exact approved ``snapshot.agent_profile_id``, the existing
deterministic session key, the exact immutable task and its canonical
envelope, the exact route fingerprint, the exact profile-evidence
fingerprint and source proof for runtime audit, and — as complete
audit/proof material, never as overrides — the exact complete
``AgentRouteSnapshot`` and the exact complete accepted
``OpenClawRuntimeProfileEvidence`` of the binding, so the one-method
transport can render the complete route-binding execution proof from
the request alone. Construction is capability-gated: every field must
be exactly the binding's own proven value, and the binding capability
is unreachable through the supported API, so no caller can supply,
rebuild, or replace any profile, route, or profile-proof value. The
request has no standalone model, provider, fallback, capability
alias, tool, schema, task type, route, registry, or profile override
field: the profile is the bound output of the snapshot/evidence
proof, never a public binding input. The southbound port is the
distinct :class:`OpenClawRouteBoundTransport` — separate from the
reviewed V3-03C1 ``OpenClawTransport`` fixed-profile port, neither
public port redefined or widened. The bound backend reuses the exact
existing OpenClaw clock/deadline/one-call/exception/decode/result
semantics through the shared private dispatch helper in
``trader.agents.backends.openclaw`` — no second decoder, no second
result or acceptance kernel — and re-proves the evidence validity
window against that same dispatch clock read immediately before
request construction, so evidence expiring between the binding proof
and the dispatch rejects with fixed text and zero transport calls
(equality at ``valid_until`` rejects); the earlier binding-time check
remains as an early proof but is never the final freshness
authority.

Every completed route-aware result must additionally point its
existing ``AgentResult.provenance.execution`` ``ArtifactRef`` at
execution evidence whose authenticated bytes contain one exact
route-binding proof section. The invocation-local decorator around
the caller-injected existing
:class:`~trader.agents.gateway.ExecutionEvidenceVerifier` parses the
same digest-checked execution bytes with duplicate-key and
strict-type rejection, reconstructs the complete ``AgentRouteSnapshot``
and the complete accepted runtime profile evidence (both of which
re-prove their own fingerprints on construction), and compares them
plus the route fingerprint and approved profile id to this
invocation's binding; only then does it delegate the unchanged
complete bytes and fallback bytes to the existing verifier, returning
true only when both return the exact boolean ``True``. Missing,
extra, ambiguous, tampered, order-drifted, hash-mismatched, or
cross-invocation/cross-route proofs fail through the existing
``EVIDENCE_ERROR``/``EVIDENCE_REJECTED`` gateway reasons. Because the
proof lives inside the bytes hashed by the execution ``ArtifactRef``,
the unchanged gateway acceptance, the unchanged C2a receipt
payload/semantic fingerprint, and the unchanged C2b publication
binding carry an authenticated content-addressed link to the complete
route and profile proof with no schema column and no second
persistence authority; failed, timed-out, cancelled, or malformed
backend results keep the existing typed behavior and never become
route acceptances, while the profile proof was still required before
the attempted transport call.

The facade holds no mutable current route, current profile, last
evidence, last request, session, cache, registry, or fallback state:
every call revalidates the routed task, reads and proves its profile
evidence, and creates fresh invocation-local values, so routes A and
B may run concurrently or repeatedly through one facade without
sharing or overwriting route state. Each physical invocation still
requires a fresh V2a business-input ``invocation_id``; this module
does not allocate, deduplicate, schedule, persist, or retry it. The
module imports only the standard library and the isolated
``trader.agents`` contracts, routing, gateway, and OpenClaw adapter
modules; no persistence, jobs, application/Product Control, V2,
config/prompt loader, runtime config, strategy, risk, approval,
execution, scheduler, CLI, or Web module is imported, and no file,
network, process-spawning, environment, or database IO exists here.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps, loads
from typing import NoReturn, Protocol, runtime_checkable

from trader.agents.backends.openclaw import (
    OPENCLAW_TRANSPORT_CONTRACT_VERSION,
    OpenClawBackendClock,
    _dispatch_openclaw_invocation,
    derive_openclaw_session_key,
    render_openclaw_envelope,
)
from trader.agents.contracts import (
    AgentResult,
    AgentTask,
    ArtifactRef,
    ModelIdentity,
    ModelRequest,
    SchemaIdentity,
    ToolCapability,
    ToolPolicy,
)
from trader.agents.gateway import (
    AgentGateway,
    ArtifactSource,
    ExecutionEvidenceVerifier,
    GatewayClock,
    GatewayOutcome,
    OutputValidator,
    SchemaSource,
)
from trader.agents.routing import (
    AgentBackendKind,
    AgentRole,
    AgentRouteIdentity,
    AgentRouteSnapshot,
    PromptPolicyBinding,
    RoutedAgentTask,
    _validate_routed_agent_task_for_binding,
)

#: Domain-separating schema tag of the profile-evidence fingerprint.
OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA = (
    "v3.agent.openclaw-profile-evidence.v1"
)

#: Domain-separating schema tag of the execution-evidence
#: route-binding proof section.
OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA = "v3.agent.openclaw-route-binding.v1"

#: The one execution-evidence key whose value is the route-binding
#: proof section authenticated inside the execution artifact bytes.
OPENCLAW_ROUTE_BINDING_PROOF_KEY = "route_binding"

_HEX_DIGITS = frozenset("0123456789abcdef")

_ROLE_VALUES: dict[str, AgentRole] = {
    role.value: role for role in AgentRole
}
_BACKEND_KIND_VALUES: dict[str, AgentBackendKind] = {
    kind.value: kind for kind in AgentBackendKind
}
_TOOL_CAPABILITY_VALUES: dict[str, ToolCapability] = {
    capability.value: capability for capability in ToolCapability
}


@dataclass(frozen=True, slots=True)
class OpenClawRuntimeProfileEvidence:
    """One immutable, read-only observed runtime profile configuration.

    The strict frozen evidence value of the V3-04V2b profile boundary:
    the profile id, its pinned primary model, its ordered native
    fallback chain, its ordered tool policy, the exact UTC observation
    window, the trusted source-proof artifact ref, and the
    deterministic domain-separated lowercase-SHA-256 fingerprint over
    every evidence field except the fingerprint itself. Construction
    is fail-closed and non-coercing — exact nested contract classes,
    exact tuples, exact builtin scalars, immutable zero-UTC datetimes,
    a nonempty validity window, unique fallback identities — and
    proves the digest, so a value with a bad digest or invalid shape
    cannot exist. It is read-only evidence about a runtime profile;
    it grants no IO, spawn, config, or write capability.
    """

    profile_id: str
    primary_model: ModelIdentity
    native_fallbacks: tuple[ModelIdentity, ...]
    tool_policy: ToolPolicy
    observed_at: datetime
    valid_until: datetime
    source_proof: ArtifactRef
    evidence_fingerprint: str

    def __post_init__(self) -> None:
        _require_canonical_identifier("profile_id", self.profile_id)
        if type(self.primary_model) is not ModelIdentity:
            _reject("primary_model must be a ModelIdentity")
        if type(self.native_fallbacks) is not tuple:
            _reject("native_fallbacks must be a tuple")
        for fallback in self.native_fallbacks:
            if type(fallback) is not ModelIdentity:
                _reject(
                    "native_fallbacks items must be ModelIdentity values"
                )
        if len(set(self.native_fallbacks)) != len(self.native_fallbacks):
            _reject("native_fallbacks must not repeat a model identity")
        if type(self.tool_policy) is not ToolPolicy:
            _reject("tool_policy must be a ToolPolicy")
        _require_utc("observed_at", self.observed_at)
        _require_utc("valid_until", self.valid_until)
        if self.observed_at >= self.valid_until:
            _reject("observed_at must precede valid_until")
        if type(self.source_proof) is not ArtifactRef:
            _reject("source_proof must be an ArtifactRef")
        _require_sha256("evidence_fingerprint", self.evidence_fingerprint)
        if (
            self.evidence_fingerprint
            != _profile_evidence_fingerprint(
                profile_id=self.profile_id,
                primary_model=self.primary_model,
                native_fallbacks=self.native_fallbacks,
                tool_policy=self.tool_policy,
                observed_at=self.observed_at,
                valid_until=self.valid_until,
                source_proof=self.source_proof,
            )
        ):
            _reject(
                "evidence_fingerprint must match the covered evidence"
                " fields"
            )


@runtime_checkable
class OpenClawRuntimeProfileEvidenceSource(Protocol):
    """Read the observed runtime profile evidence for one profile id.

    A trusted, read-only, injectable port. It returns the exact tuple
    of evidence rows observed for the requested profile id — zero
    rows means missing, more than one row means conflicting even when
    byte-equal — and never chooses, normalizes, repairs, or caches
    anything. No concrete production source exists in this slice.
    """

    def read(
        self, profile_id: str
    ) -> tuple[OpenClawRuntimeProfileEvidence, ...]:
        """Return the observed evidence rows for this exact profile."""

        ...


@runtime_checkable
class OpenClawRuntimeProfileEvidenceVerifier(Protocol):
    """Authenticate one runtime profile evidence value.

    A trusted, deterministic, injectable port. It authenticates the
    trusted source/profile proof — that the evidence genuinely
    describes the profile's runtime configuration at the observation
    time — and returns the exact boolean verdict. It does not choose,
    normalize, repair, replace, or override any field: the facade owns
    every snapshot-equality and freshness decision, so a permissive
    verifier can never make a mismatched profile eligible. No concrete
    production verifier exists in this slice.
    """

    def verify(self, evidence: OpenClawRuntimeProfileEvidence) -> bool:
        """Authenticate this exact evidence value."""

        ...


class _RouteBindingToken:
    """Module-private construction token for the binding capability."""

    __slots__ = ()


_ROUTE_BINDING_TOKEN = _RouteBindingToken()


class _RouteBinding:
    """One invocation-local route/profile binding capability.

    Minted only by this module's facade success path — after the
    genuine-routed-task handoff, the one trusted clock read, and the
    complete profile-evidence proof — and bound by object identity to
    the exact snapshot, task, and accepted evidence of that one
    invocation. The bound backend and the route-proof evidence
    verifier of the same invocation re-derive every outbound value
    from it, so a binding replayed across invocations carries no
    proof (each call mints a fresh one). It is also the sole
    construction authority for
    :class:`OpenClawRouteBoundTransportRequest`: the request proves
    every field against this capability, and the capability is
    unreachable through the supported API, so no caller can supply,
    rebuild, or replace any profile, route, or profile-proof value.
    It has no public constructor, factory, or export, is immutable
    under ordinary supported Python operations, never serializes, and
    never renders its values; like every authority boundary here this
    is not a sandbox against reflection.
    """

    __slots__ = ("_evidence", "_snapshot", "_task")

    def __init__(
        self,
        token: _RouteBindingToken,
        snapshot: AgentRouteSnapshot,
        task: AgentTask,
        evidence: OpenClawRuntimeProfileEvidence,
    ) -> None:
        if token is not _ROUTE_BINDING_TOKEN:
            _reject(
                "the route binding capability is created only by the"
                " route-aware facade proof path"
            )
        object.__setattr__(self, "_snapshot", snapshot)
        object.__setattr__(self, "_task", task)
        object.__setattr__(self, "_evidence", evidence)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the route binding capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the route binding capability is immutable")


@dataclass(frozen=True, slots=True)
class OpenClawRouteBoundTransportRequest:
    """One immutable, versioned route-bound OpenClaw invocation request.

    The outbound request of one proven route binding. It carries the
    existing transport contract version, the exact approved
    ``snapshot.agent_profile_id``, the existing deterministic session
    key for the exact task, the exact immutable task and its canonical
    envelope bytes, the exact route fingerprint, the exact
    profile-evidence fingerprint and source proof for runtime audit,
    and — as complete audit/proof material, never as overrides — the
    exact complete ``AgentRouteSnapshot`` and the exact complete
    accepted ``OpenClawRuntimeProfileEvidence`` of the binding, so a
    one-method transport receiving only this request can render the
    complete route-binding execution proof with no out-of-band state
    and no runtime-config read.

    Construction is capability-gated: the module-private
    ``_binding`` capability (excluded from repr, equality, and hash)
    must be an exact :class:`_RouteBinding` minted by this module's
    facade proof path, and every field must be exactly the binding's
    own proven value — the snapshot, evidence, and task by object
    identity, the profile id, route fingerprint, evidence
    fingerprint, and source proof by equality with the snapshot's and
    evidence's own fields, and the session key and envelope as the
    deterministic renderings of the task. No caller can therefore
    supply, rebuild, or replace any profile, route, or profile-proof
    value: the only constructible shape is the binding's own. There
    is deliberately no standalone model, provider, fallback,
    capability alias, tool, schema, task type, route, registry, or
    profile override field — the envelope's model/tool facts remain
    audit metadata only (issue #238).
    """

    transport_contract_version: int
    agent_profile_id: str
    session_key: str
    task: AgentTask
    envelope: bytes
    route_fingerprint: str
    profile_evidence_fingerprint: str
    profile_evidence_source_proof: ArtifactRef
    snapshot: AgentRouteSnapshot
    profile_evidence: OpenClawRuntimeProfileEvidence
    _binding: _RouteBinding | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def __post_init__(self) -> None:
        if (
            type(self.transport_contract_version) is not int
            or self.transport_contract_version
            != OPENCLAW_TRANSPORT_CONTRACT_VERSION
        ):
            _reject(
                "transport_contract_version must be exactly"
                f" {OPENCLAW_TRANSPORT_CONTRACT_VERSION}"
            )
        if type(self._binding) is not _RouteBinding:
            _reject(
                "the route-bound request is minted only from the"
                " module-private route binding capability"
            )
        binding = self._binding
        if (
            type(self.snapshot) is not AgentRouteSnapshot
            or self.snapshot is not binding._snapshot
        ):
            _reject(
                "route-bound request snapshot must be the binding's"
                " exact snapshot"
            )
        if (
            type(self.profile_evidence)
            is not OpenClawRuntimeProfileEvidence
            or self.profile_evidence is not binding._evidence
        ):
            _reject(
                "route-bound request profile evidence must be the"
                " binding's exact accepted evidence"
            )
        if (
            type(self.task) is not AgentTask
            or self.task is not binding._task
        ):
            _reject(
                "route-bound request task must be the binding's exact"
                " routed task"
            )
        if self.agent_profile_id != self.snapshot.agent_profile_id:
            _reject(
                "route-bound request profile must equal the approved"
                " snapshot profile"
            )
        if self.route_fingerprint != self.snapshot.route_fingerprint:
            _reject(
                "route-bound request route fingerprint must equal the"
                " snapshot fingerprint"
            )
        if (
            self.profile_evidence_fingerprint
            != self.profile_evidence.evidence_fingerprint
        ):
            _reject(
                "route-bound request evidence fingerprint must equal"
                " the accepted evidence fingerprint"
            )
        if self.profile_evidence_source_proof != (
            self.profile_evidence.source_proof
        ):
            _reject(
                "route-bound request source proof must equal the"
                " accepted evidence source proof"
            )
        if (
            self.profile_evidence.profile_id
            != self.snapshot.agent_profile_id
        ):
            _reject(
                "route-bound request evidence must bind the approved"
                " profile"
            )
        if (
            type(self.session_key) is not str
            or self.session_key != derive_openclaw_session_key(self.task)
        ):
            _reject("session_key must be the derived key for the task")
        if (
            type(self.envelope) is not bytes
            or self.envelope != render_openclaw_envelope(self.task)
        ):
            _reject("envelope must be the canonical rendering of the task")
        _require_sha256("route_fingerprint", self.route_fingerprint)
        _require_sha256(
            "profile_evidence_fingerprint",
            self.profile_evidence_fingerprint,
        )
        if type(self.profile_evidence_source_proof) is not ArtifactRef:
            _reject(
                "profile_evidence_source_proof must be an ArtifactRef"
            )


@runtime_checkable
class OpenClawRouteBoundTransport(Protocol):
    """Execute exactly one route-bound OpenClaw invocation request.

    The distinct southbound port of the V3-04V2b route-aware facade:
    one ``run`` method taking the exact capability-gated
    :class:`OpenClawRouteBoundTransportRequest` and returning the
    untrusted receipt bytes. It is deliberately a separate port from
    the reviewed V3-03C1 ``OpenClawTransport`` (which accepts the
    fixed-profile ``OpenClawTransportRequest``): neither public port
    is redefined or widened, and a transport implementation declares
    which request contract it serves by the port it satisfies. The
    injected implementation is the only future component allowed to
    cross into OpenClaw/session/tool/staging IO; it enforces its own
    wire/session timeout against the request deadline and raises
    ``OpenClawTransportError`` with one closed code on operational
    failures.
    """

    def run(self, request: OpenClawRouteBoundTransportRequest) -> bytes:
        """Return the untrusted receipt bytes for this exact request."""

        ...


class _BoundOpenClawBackend:
    """One invocation-local OpenClaw backend bound to one exact route.

    Serves only the exact ``AgentTask`` of its binding: any other task
    — even an equal-valued one — rejects with fixed text before any
    clock read or transport call. It re-proves the accepted evidence's
    validity window against the backend dispatch clock read handed to
    it by the shared dispatch helper — the final freshness authority,
    since the earlier binding-time check cannot rule out expiry
    during the source/verifier calls — and rejects with fixed text
    and zero transport calls when the window no longer covers the
    dispatch (equality at ``valid_until`` rejects). It constructs the
    :class:`OpenClawRouteBoundTransportRequest` solely from the
    binding's proven snapshot/evidence values — the capability-gated
    construction makes any other value unrepresentable — and executes
    the exact existing OpenClaw
    clock/deadline/one-call/exception/decode/result sequence through
    the shared private dispatch helper; it adds no retry, no alternate
    dispatch path, and no behavior of its own.
    """

    __slots__ = ("_binding", "_clock", "_transport")

    def __init__(
        self,
        transport: OpenClawRouteBoundTransport,
        clock: OpenClawBackendClock,
        binding: _RouteBinding,
    ) -> None:
        self._transport = transport
        self._clock = clock
        self._binding = binding

    def run(self, task: AgentTask) -> AgentResult:
        if type(task) is not AgentTask:
            _reject("task must be an AgentTask")
        if task is not self._binding._task:
            _reject("the bound backend serves only its routed task")

        def build_request(
            dispatch_time: datetime,
        ) -> OpenClawRouteBoundTransportRequest:
            binding = self._binding
            evidence = binding._evidence
            if not (
                evidence.observed_at <= dispatch_time < evidence.valid_until
            ):
                _reject(
                    "profile evidence validity window must cover the"
                    " dispatch time"
                )
            return OpenClawRouteBoundTransportRequest(
                transport_contract_version=(
                    OPENCLAW_TRANSPORT_CONTRACT_VERSION
                ),
                agent_profile_id=binding._snapshot.agent_profile_id,
                session_key=derive_openclaw_session_key(task),
                task=task,
                envelope=render_openclaw_envelope(task),
                route_fingerprint=binding._snapshot.route_fingerprint,
                profile_evidence_fingerprint=(
                    evidence.evidence_fingerprint
                ),
                profile_evidence_source_proof=evidence.source_proof,
                snapshot=binding._snapshot,
                profile_evidence=evidence,
                _binding=binding,
            )

        return _dispatch_openclaw_invocation(
            self._transport, self._clock, task, build_request
        )


class _RouteProofExecutionEvidenceVerifier:
    """One invocation-local route-proof verifier decorator.

    Wraps the caller-injected existing execution-evidence verifier.
    It receives the same digest-checked execution bytes from the
    existing ``AgentGateway``, parses them with duplicate-key and
    strict-type rejection, reconstructs the complete route snapshot
    and the complete accepted runtime profile evidence — each of
    which re-proves its own fingerprint on construction — and compares
    them, the route fingerprint, and the approved profile id to this
    invocation's binding. Only when that complete proof matches does
    it delegate the unchanged complete bytes and fallback bytes to the
    existing verifier; the wrapper returns true only when both proofs
    return the exact boolean ``True``, and exceptions or wrong types
    from either side fail through the existing
    ``EVIDENCE_ERROR``/``EVIDENCE_REJECTED`` gateway semantics. It
    never accepts output, decides fallback, or creates a bundle.
    """

    __slots__ = ("_base", "_binding")

    def __init__(
        self,
        binding: _RouteBinding,
        base: ExecutionEvidenceVerifier,
    ) -> None:
        self._binding = binding
        self._base = base

    def verify(
        self,
        task: AgentTask,
        result: object,
        execution: bytes,
        fallback: bytes | None,
    ) -> object:
        if _route_binding_proof_matches(self._binding, execution):
            return self._base.verify(task, result, execution, fallback)
        return False


@dataclass(frozen=True, slots=True)
class RouteAwareOpenClawFacade:
    """The route-aware OpenClaw binding facade (V3-04V2b).

    Construction accepts only the injected ports — the southbound
    OpenClaw transport, the runtime profile-evidence source and
    verifier, and the existing gateway artifact/schema/evidence/
    validator/clock ports — and contains no route-selection value.
    ``run(routed)`` executes one closed sequence per invocation: prove
    the genuine current routed task, read the trusted clock once for
    the binding time, read and prove the exact profile evidence,
    mint one invocation-local binding, construct the invocation-local
    bound backend and route-proof evidence verifier, build one normal
    existing ``AgentGateway`` over them, call
    ``AgentGateway.run(routed.task)`` exactly once, and return that
    exact :class:`~trader.agents.gateway.GatewayOutcome`. The facade
    holds no mutable route, profile, evidence, request, session,
    cache, registry, or fallback state and mints no accepted outcome
    or private gateway capability of its own.
    """

    transport: OpenClawRouteBoundTransport
    profile_evidence: OpenClawRuntimeProfileEvidenceSource
    profile_verifier: OpenClawRuntimeProfileEvidenceVerifier
    artifacts: ArtifactSource
    schemas: SchemaSource
    evidence: ExecutionEvidenceVerifier
    validator: OutputValidator
    clock: GatewayClock

    def __post_init__(self) -> None:
        dependencies = (
            ("transport", self.transport),
            ("profile_evidence", self.profile_evidence),
            ("profile_verifier", self.profile_verifier),
            ("artifacts", self.artifacts),
            ("schemas", self.schemas),
            ("evidence", self.evidence),
            ("validator", self.validator),
            ("clock", self.clock),
        )
        for name, dependency in dependencies:
            if dependency is None:
                _reject(f"{name} must be injected")

    def run(self, routed: RoutedAgentTask) -> GatewayOutcome:
        """Bind one genuine routed task and accept it through the gateway."""

        _validate_routed_agent_task_for_binding(routed)
        snapshot = routed.snapshot
        task = routed.task
        binding_time = self._read_binding_clock()
        evidence = self._prove_profile_evidence(snapshot, binding_time)
        binding = _RouteBinding(
            _ROUTE_BINDING_TOKEN, snapshot, task, evidence
        )
        gateway = AgentGateway(
            backend=_BoundOpenClawBackend(
                self.transport, self.clock, binding
            ),
            artifacts=self.artifacts,
            schemas=self.schemas,
            evidence=_RouteProofExecutionEvidenceVerifier(
                binding, self.evidence
            ),
            validator=self.validator,
            clock=self.clock,
        )
        return gateway.run(task)

    def _read_binding_clock(self) -> datetime:
        """Read the trusted clock once for the binding-time freshness check."""

        try:
            value = self.clock.now()
        except Exception:
            _reject("clock read must not raise")
        if (
            type(value) is not datetime
            or type(value.tzinfo) is not timezone
            or value.utcoffset() != timedelta(0)
        ):
            _reject("clock must return a UTC-aware datetime")
        return value

    def _prove_profile_evidence(
        self, snapshot: AgentRouteSnapshot, binding_time: datetime
    ) -> OpenClawRuntimeProfileEvidence:
        """Read once and prove the exact approved runtime profile evidence.

        Every rejection is one fixed secret-safe ``ValueError`` raised
        before the transport is called; there is no fallback to
        another profile or route.
        """

        profile_id = snapshot.agent_profile_id
        try:
            rows = self.profile_evidence.read(profile_id)
        except Exception:
            _reject("profile evidence source must not raise")
        if type(rows) is not tuple:
            _reject("profile evidence source must return a tuple")
        if not rows:
            _reject("profile evidence is missing for the approved profile")
        if len(rows) > 1:
            _reject(
                "profile evidence is conflicting for the approved profile"
            )
        evidence = rows[0]
        if type(evidence) is not OpenClawRuntimeProfileEvidence:
            _reject(
                "profile evidence rows must be"
                " OpenClawRuntimeProfileEvidence values"
            )
        if evidence.profile_id != profile_id:
            _reject("profile evidence must bind the approved profile")
        if evidence.primary_model != snapshot.model_request.primary:
            _reject(
                "profile evidence primary model must equal the route"
                " snapshot"
            )
        if evidence.native_fallbacks != snapshot.model_request.fallbacks:
            _reject(
                "profile evidence native fallbacks must equal the route"
                " snapshot in order"
            )
        if evidence.tool_policy != snapshot.tool_policy:
            _reject(
                "profile evidence tool policy must equal the route"
                " snapshot in order"
            )
        if not (
            evidence.observed_at
            <= binding_time
            < evidence.valid_until
        ):
            _reject(
                "profile evidence validity window must cover the"
                " binding time"
            )
        try:
            verdict = self.profile_verifier.verify(evidence)
        except Exception:
            _reject("profile evidence verifier must not raise")
        if verdict is not True:
            _reject(
                "profile evidence verifier must return the exact boolean"
                " True for the exact evidence"
            )
        return evidence


def _profile_evidence_fingerprint(
    profile_id: str,
    primary_model: ModelIdentity,
    native_fallbacks: tuple[ModelIdentity, ...],
    tool_policy: ToolPolicy,
    observed_at: datetime,
    valid_until: datetime,
    source_proof: ArtifactRef,
) -> str:
    """Lowercase SHA-256 over the canonical covered-evidence payload."""

    payload = {
        "$schema": OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA,
        "profile_id": profile_id,
        "primary_model": {
            "provider": primary_model.provider,
            "model": primary_model.model,
        },
        "native_fallbacks": [
            {"provider": fallback.provider, "model": fallback.model}
            for fallback in native_fallbacks
        ],
        "tool_capabilities": [
            capability.value for capability in tool_policy.capabilities
        ],
        "observed_at": observed_at.isoformat(),
        "valid_until": valid_until.isoformat(),
        "source_proof": {
            "ref": source_proof.ref,
            "sha256": source_proof.sha256,
        },
    }
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _route_binding_proof_matches(
    binding: _RouteBinding, execution: object
) -> bool:
    """Whether the execution bytes carry this invocation's exact proof.

    Parses the digest-checked execution evidence bytes with
    duplicate-key and strict-type rejection, reconstructs the complete
    route snapshot and runtime profile evidence (their constructors
    re-prove both fingerprints), and compares every proof field to the
    invocation binding. Any defect — wrong type, undecodable bytes,
    a missing, extra, or ambiguous proof section, strict-type drift,
    field or order drift, a hash mismatch, or a proof minted for
    another invocation or route — is a plain ``False`` for the caller,
    never an exception or a rendered value.
    """

    if type(execution) is not bytes:
        return False
    try:
        document = loads(
            execution.decode("utf-8"),
            object_pairs_hook=_unique_keys,
            parse_constant=_reject_constant,
        )
    except Exception:
        return False
    if type(document) is not dict:
        return False
    if OPENCLAW_ROUTE_BINDING_PROOF_KEY not in document:
        return False
    proof = document[OPENCLAW_ROUTE_BINDING_PROOF_KEY]
    if type(proof) is not dict or set(proof) != _PROOF_KEYS:
        return False
    if proof["$schema"] != OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA:
        return False
    try:
        snapshot = _decode_route_snapshot(proof["route_snapshot"])
        evidence = _decode_profile_evidence(proof["profile_evidence"])
    except Exception:
        return False
    if snapshot is None or snapshot != binding._snapshot:
        return False
    if type(proof["route_fingerprint"]) is not str:
        return False
    if proof["route_fingerprint"] != binding._snapshot.route_fingerprint:
        return False
    if evidence is None or evidence != binding._evidence:
        return False
    if type(proof["approved_profile_id"]) is not str:
        return False
    if proof["approved_profile_id"] != binding._snapshot.agent_profile_id:
        return False
    return True


_PROOF_KEYS = frozenset(
    {
        "$schema",
        "route_snapshot",
        "route_fingerprint",
        "profile_evidence",
        "approved_profile_id",
    }
)
_ROUTE_SNAPSHOT_PROOF_KEYS = frozenset(
    {
        "route_contract_version",
        "role",
        "route_key",
        "route_version",
        "task_type",
        "backend",
        "agent_profile_id",
        "primary_model",
        "fallback_models",
        "tool_capabilities",
        "output_schema",
        "prompt",
        "policy",
        "route_fingerprint",
    }
)
_PROFILE_EVIDENCE_PROOF_KEYS = frozenset(
    {
        "profile_id",
        "primary_model",
        "native_fallbacks",
        "tool_capabilities",
        "observed_at",
        "valid_until",
        "source_proof",
        "evidence_fingerprint",
    }
)


def _decode_route_snapshot(value: object) -> AgentRouteSnapshot | None:
    """Strictly decode one complete route-snapshot proof value."""

    document = _exact_mapping(value, _ROUTE_SNAPSHOT_PROOF_KEYS)
    if document is None:
        return None
    role = _decode_enum_member(document["role"], _ROLE_VALUES)
    backend = _decode_enum_member(document["backend"], _BACKEND_KIND_VALUES)
    primary = _decode_model_identity(document["primary_model"])
    fallbacks = _decode_model_identities(document["fallback_models"])
    capabilities = _decode_tool_capabilities(document["tool_capabilities"])
    output_schema = _decode_schema_identity(document["output_schema"])
    prompt = _decode_artifact_ref(document["prompt"])
    policy = _decode_artifact_ref(document["policy"])
    if any(
        decoded is None
        for decoded in (
            role,
            backend,
            primary,
            fallbacks,
            capabilities,
            output_schema,
            prompt,
            policy,
        )
    ):
        return None
    try:
        return AgentRouteSnapshot(
            contract_version=document["route_contract_version"],
            identity=AgentRouteIdentity(
                role=role,
                route_key=document["route_key"],
                route_version=document["route_version"],
            ),
            task_type=document["task_type"],
            backend=backend,
            agent_profile_id=document["agent_profile_id"],
            model_request=ModelRequest(
                primary=primary, fallbacks=fallbacks
            ),
            tool_policy=ToolPolicy(capabilities=capabilities),
            output_schema=output_schema,
            prompt_policy=PromptPolicyBinding(
                prompt=prompt, policy=policy
            ),
            route_fingerprint=document["route_fingerprint"],
        )
    except Exception:
        return None


def _decode_profile_evidence(
    value: object,
) -> OpenClawRuntimeProfileEvidence | None:
    """Strictly decode one complete runtime-profile-evidence value."""

    document = _exact_mapping(value, _PROFILE_EVIDENCE_PROOF_KEYS)
    if document is None:
        return None
    primary = _decode_model_identity(document["primary_model"])
    fallbacks = _decode_model_identities(document["native_fallbacks"])
    capabilities = _decode_tool_capabilities(document["tool_capabilities"])
    observed_at = _decode_canonical_utc(document["observed_at"])
    valid_until = _decode_canonical_utc(document["valid_until"])
    source_proof = _decode_artifact_ref(document["source_proof"])
    if any(
        decoded is None
        for decoded in (
            primary,
            fallbacks,
            capabilities,
            observed_at,
            valid_until,
            source_proof,
        )
    ):
        return None
    try:
        return OpenClawRuntimeProfileEvidence(
            profile_id=document["profile_id"],
            primary_model=primary,
            native_fallbacks=fallbacks,
            tool_policy=ToolPolicy(capabilities=capabilities),
            observed_at=observed_at,
            valid_until=valid_until,
            source_proof=source_proof,
            evidence_fingerprint=document["evidence_fingerprint"],
        )
    except Exception:
        return None


def _exact_mapping(value: object, keys: frozenset[str]) -> dict | None:
    """One exact plain dict carrying exactly the expected key set."""

    if type(value) is not dict or set(value) != keys:
        return None
    return value


def _decode_enum_member(value: object, members: dict):
    """Decode one exact enum member by its exact string wire value."""

    if type(value) is not str:
        return None
    return members.get(value)


def _decode_model_identity(value: object) -> ModelIdentity | None:
    document = _exact_mapping(value, frozenset({"provider", "model"}))
    if document is None:
        return None
    provider = document["provider"]
    model = document["model"]
    if type(provider) is not str or type(model) is not str:
        return None
    try:
        return ModelIdentity(provider=provider, model=model)
    except ValueError:
        return None


def _decode_model_identities(
    value: object,
) -> tuple[ModelIdentity, ...] | None:
    if type(value) is not list:
        return None
    identities: list[ModelIdentity] = []
    for item in value:
        identity = _decode_model_identity(item)
        if identity is None:
            return None
        identities.append(identity)
    return tuple(identities)


def _decode_tool_capabilities(
    value: object,
) -> tuple[ToolCapability, ...] | None:
    if type(value) is not list:
        return None
    capabilities: list[ToolCapability] = []
    for item in value:
        if type(item) is not str:
            return None
        capability = _TOOL_CAPABILITY_VALUES.get(item)
        if capability is None:
            return None
        capabilities.append(capability)
    return tuple(capabilities)


def _decode_schema_identity(value: object) -> SchemaIdentity | None:
    document = _exact_mapping(
        value, frozenset({"name", "version", "sha256"})
    )
    if document is None:
        return None
    name = document["name"]
    sha256_value = document["sha256"]
    if type(name) is not str or type(sha256_value) is not str:
        return None
    if type(document["version"]) is not int:
        return None
    try:
        return SchemaIdentity(
            name=name,
            version=document["version"],
            sha256=sha256_value,
        )
    except ValueError:
        return None


def _decode_artifact_ref(value: object) -> ArtifactRef | None:
    document = _exact_mapping(value, frozenset({"ref", "sha256"}))
    if document is None:
        return None
    ref = document["ref"]
    sha256_value = document["sha256"]
    if type(ref) is not str or type(sha256_value) is not str:
        return None
    try:
        return ArtifactRef(ref=ref, sha256=sha256_value)
    except ValueError:
        return None


def _decode_canonical_utc(value: object) -> datetime | None:
    """Decode one canonical UTC ``datetime.isoformat()`` string."""

    if type(value) is not str:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if (
        parsed.isoformat() != value
        or type(parsed.tzinfo) is not timezone
        or parsed.utcoffset() != timedelta(0)
    ):
        return None
    return parsed


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    """Reject JSON objects carrying duplicate keys at any level."""

    document: dict = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("evidence object carries duplicate keys")
        document[key] = value
    return document


def _reject_constant(name: str) -> object:
    """Reject NaN/Infinity constants in execution evidence bytes."""

    raise ValueError("evidence carries a noncanonical number")


def _canonical_json(payload: object) -> str:
    """Deterministic JSON: sorted keys, compact, unicode kept."""

    return dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None


def _require_canonical_identifier(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > 256
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be a canonical identifier")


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
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")
