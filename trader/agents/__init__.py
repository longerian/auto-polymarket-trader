"""Isolated V3 agent request/result contracts and validation kernel.

``trader.agents`` exposes the V3-03A pure cognitive boundary — the
immutable, versioned, in-memory task/result evidence contracts in
``trader.agents.contracts`` (the ``ToolCapability``,
``FallbackLayer``/``FallbackReason``, ``ResultStatus``,
``ValidationState``, and ``SafeErrorCode`` vocabularies; the frozen/
slots ``SchemaIdentity``, ``ArtifactRef``, ``ModelIdentity``,
``ModelRequest``, ``ToolPolicy``, ``TaskIdentity``,
``ExpectedProvenance``, ``AgentTask``, ``FallbackEvidence``,
``ResultProvenance``, ``OutputArtifact``, and ``Usage`` records; and
the ``AgentTask``/``AgentResult`` envelopes over contract version 1)
plus the one-method ``AgentBackend`` Protocol in
``trader.agents.backend`` — and the V3-03B deterministic acceptance
kernel in ``trader.agents.gateway`` (``AgentGateway`` over the trusted
``ArtifactSource``/``SchemaSource``/``ExecutionEvidenceVerifier``/
``OutputValidator``/``GatewayClock`` ports, the closed
``GatewayReason`` vocabulary, and the strict frozen
``ArtifactContent``/``ValidatedBundle``/``GatewayOutcome`` records)
— plus the V3-03C1 concrete OpenClaw transport adapter surface in
``trader.agents.backends`` (the injected ``OpenClawTransport``/
``OpenClawBackendClock`` ports, the strict frozen
``OpenClawTransportRequest`` record, the typed
``OpenClawTransportError``/``OpenClawTransportErrorCode`` vocabulary,
the concrete ``OpenClawBackend``, the deterministic
``render_openclaw_envelope``/``derive_openclaw_session_key`` helpers,
and the explicit transport limit and schema-name constants) — plus the
V3-04V2a central Agent routing/fallback policy in
``trader.agents.routing`` (the ``AgentRole``/``AgentBackendKind``
vocabularies; the frozen/slots ``AgentRouteIdentity``,
``PromptPolicyBinding``, ``AgentRoutePolicy``,
``AgentRouteSelection``, ``AgentTaskBusinessInputs``,
``AgentRouteSnapshot``, and ``RoutedAgentTask`` records over route
policy contract version 1; and the single public central factory
``route_agent_task``). The immutable module-owned registry is the
sole authority that may turn an approved role/route selection plus
business inputs into an ``AgentTask``: it owns backend identity,
Agent profile, primary model, native fallback chain, tool policy,
output schema, task type, and prompt/policy binding, and the factory
exposes no parameter through which a call site could provide or
replace any of them (issue #238). A routed task is inert handoff
evidence only — it invokes no backend, binds no transport, and
grants no spawn, completion, delivery, or trading authority; the
route-aware backend binding is delivered by the V3-04V2b surface in
``trader.agents.backends.openclaw_route``: the strict frozen read-only
``OpenClawRuntimeProfileEvidence`` value with its injectable
``OpenClawRuntimeProfileEvidenceSource``/``Verifier`` ports, the
distinct ``OpenClawRouteBoundTransport`` southbound port, the
capability-gated ``OpenClawRouteBoundTransportRequest`` carrying the
complete route snapshot and accepted profile evidence of its private
binding as proof material (no explicit model/provider/fallback
override field), and the
``RouteAwareOpenClawFacade`` whose one public invocation accepts only
a genuine current ``RoutedAgentTask``, proves the approved snapshot's
exact dedicated profile from authenticated evidence, reuses the
existing OpenClaw transport semantics through the shared private
dispatch helper, and delegates acceptance to the existing
``AgentGateway`` with a route-proof verifier decorator — so the
execution evidence, unchanged C2a receipts, and unchanged C2b
publication carry an authenticated content-addressed link to the
complete route/profile proof (issue #238).

Construction is strict, non-coercing, and fail-closed: every
rejection site routes through one central fixed-message helper raising
secret-safe text with suppressed exception chaining, so an in-flight
payload exception can never travel into a traceback; every field
accepts only its exact declared type — builtin str/int/tuple, the
exact datetime with an immutable ``datetime.timezone`` at zero
offset, the exact nested contract class, the exact enum member — so
subclasses cannot smuggle mutability into a frozen parent; and every
value is frozen, slotted, hashable, and tuple-based. Every
``AgentResult`` carries exactly one explicit ``FallbackEvidence``
whose layer is always declared — a ``NONE`` layer when no fallback
occurred, never an omitted or ``None`` field.

The package performs no production IO: no serialization/transport
codec binding, subprocess, session, network, tool invocation, file
IO, staging/promotion, persistence, scheduler, runtime/Prefect,
CLI/API/UI, config, prompt, cron, or database surface exists here, and
no V2 production module imports it. The one concrete backend
(``OpenClawBackend``) is an isolated adapter over explicitly injected
typed ports whose only IO crossing is the future real transport
implementation; its request rendering and session-key derivation are
deterministic public helpers that grant no IO capability.
The gateway accepts one invocation's untrusted result into an
in-memory bundle only — an accepted bundle is evidence at a point in
time, never permission to write a path, advance a job or candidate,
or trade; durable promotion is separately contracted later work. One
accepted gateway outcome additionally carries a module-private
identity capability minted only on the gateway's success path
(V3-03C2a): it is excluded from the outcome's repr, equality, and
hash, has no public constructor, factory, or export, and exists so
the isolated acceptance persistence layer can distinguish genuine
gateway evidence from a constructed bundle. A
backend result proves structural consistency only; the kernel
independently validates real output through trusted, explicitly
injected ports. Production authority remains V2 until the V3-10
cutover.
"""

from trader.agents.backend import AgentBackend
from trader.agents.backends import (
    OPENCLAW_AGENT_PROFILE_ID,
    OPENCLAW_MAX_ENVELOPE_BYTES,
    OPENCLAW_MAX_FALLBACK_MODELS,
    OPENCLAW_MAX_INPUT_REFS,
    OPENCLAW_MAX_RESPONSE_BYTES,
    OPENCLAW_MAX_TOOL_CAPABILITIES,
    OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA,
    OPENCLAW_REQUEST_SCHEMA,
    OPENCLAW_RESPONSE_SCHEMA,
    OPENCLAW_ROUTE_BINDING_PROOF_KEY,
    OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA,
    OPENCLAW_TRANSPORT_CONTRACT_VERSION,
    OpenClawBackend,
    OpenClawBackendClock,
    OpenClawRouteBoundTransport,
    OpenClawRouteBoundTransportRequest,
    OpenClawRuntimeProfileEvidence,
    OpenClawRuntimeProfileEvidenceSource,
    OpenClawRuntimeProfileEvidenceVerifier,
    OpenClawTransport,
    OpenClawTransportError,
    OpenClawTransportErrorCode,
    OpenClawTransportRequest,
    RouteAwareOpenClawFacade,
    derive_openclaw_session_key,
    render_openclaw_envelope,
)
from trader.agents.contracts import (
    AGENT_CONTRACT_VERSION,
    IDENTIFIER_MAX_LENGTH,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    Usage,
    ValidationState,
)
from trader.agents.gateway import (
    AgentGateway,
    ArtifactContent,
    ArtifactSource,
    ExecutionEvidenceVerifier,
    GatewayClock,
    GatewayOutcome,
    GatewayReason,
    OutputValidator,
    SchemaSource,
    ValidatedBundle,
)
from trader.agents.routing import (
    AGENT_ROUTE_POLICY_CONTRACT_VERSION,
    AgentBackendKind,
    AgentRole,
    AgentRouteIdentity,
    AgentRoutePolicy,
    AgentRouteSelection,
    AgentRouteSnapshot,
    AgentTaskBusinessInputs,
    PromptPolicyBinding,
    RoutedAgentTask,
    route_agent_task,
)

__all__ = [
    "AGENT_CONTRACT_VERSION",
    "AGENT_ROUTE_POLICY_CONTRACT_VERSION",
    "AgentBackend",
    "AgentBackendKind",
    "AgentGateway",
    "AgentResult",
    "AgentRole",
    "AgentRouteIdentity",
    "AgentRoutePolicy",
    "AgentRouteSelection",
    "AgentRouteSnapshot",
    "AgentTask",
    "AgentTaskBusinessInputs",
    "ArtifactContent",
    "ArtifactRef",
    "ArtifactSource",
    "ExpectedProvenance",
    "ExecutionEvidenceVerifier",
    "FallbackEvidence",
    "FallbackLayer",
    "FallbackReason",
    "GatewayClock",
    "GatewayOutcome",
    "GatewayReason",
    "IDENTIFIER_MAX_LENGTH",
    "ModelIdentity",
    "ModelRequest",
    "OPENCLAW_AGENT_PROFILE_ID",
    "OPENCLAW_MAX_ENVELOPE_BYTES",
    "OPENCLAW_MAX_FALLBACK_MODELS",
    "OPENCLAW_MAX_INPUT_REFS",
    "OPENCLAW_MAX_RESPONSE_BYTES",
    "OPENCLAW_MAX_TOOL_CAPABILITIES",
    "OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA",
    "OPENCLAW_REQUEST_SCHEMA",
    "OPENCLAW_RESPONSE_SCHEMA",
    "OPENCLAW_ROUTE_BINDING_PROOF_KEY",
    "OPENCLAW_ROUTE_BINDING_PROOF_SCHEMA",
    "OPENCLAW_TRANSPORT_CONTRACT_VERSION",
    "OpenClawBackend",
    "OpenClawBackendClock",
    "OpenClawRouteBoundTransport",
    "OpenClawRouteBoundTransportRequest",
    "OpenClawRuntimeProfileEvidence",
    "OpenClawRuntimeProfileEvidenceSource",
    "OpenClawRuntimeProfileEvidenceVerifier",
    "OpenClawTransport",
    "OpenClawTransportError",
    "OpenClawTransportErrorCode",
    "OpenClawTransportRequest",
    "OutputArtifact",
    "OutputValidator",
    "PromptPolicyBinding",
    "ResultProvenance",
    "ResultStatus",
    "RouteAwareOpenClawFacade",
    "RoutedAgentTask",
    "SafeErrorCode",
    "SchemaIdentity",
    "SchemaSource",
    "TaskIdentity",
    "ToolCapability",
    "ToolPolicy",
    "Usage",
    "ValidatedBundle",
    "ValidationState",
    "derive_openclaw_session_key",
    "render_openclaw_envelope",
    "route_agent_task",
]
