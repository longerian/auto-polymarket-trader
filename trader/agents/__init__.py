"""Isolated V3 agent request/result contracts.

``trader.agents`` currently exposes exactly the V3-03A pure cognitive
boundary: the immutable, versioned, in-memory task/result evidence
contracts in ``trader.agents.contracts`` (the ``ToolCapability``,
``FallbackLayer``/``FallbackReason``, ``ResultStatus``,
``ValidationState``, and ``SafeErrorCode`` vocabularies; the frozen/
slots ``SchemaIdentity``, ``ArtifactRef``, ``ModelIdentity``,
``ModelRequest``, ``ToolPolicy``, ``TaskIdentity``,
``ExpectedProvenance``, ``AgentTask``, ``FallbackEvidence``,
``ResultProvenance``, ``OutputArtifact``, and ``Usage`` records; and
the ``AgentTask``/``AgentResult`` envelopes over contract version 1)
plus the one-method ``AgentBackend`` Protocol in
``trader.agents.backend``. Construction is strict, non-coercing, and
fail-closed: every rejection site routes through one central
fixed-message helper raising secret-safe text with suppressed
exception chaining, so an in-flight payload exception can
never travel into a traceback; every field accepts only its exact
declared type — builtin str/int/tuple, the exact datetime with an
immutable ``datetime.timezone`` at zero offset, the exact nested
contract class, the exact enum member — so subclasses cannot smuggle
mutability into a frozen parent; and every value is frozen, slotted,
hashable, and tuple-based. Every ``AgentResult`` carries exactly one
explicit ``FallbackEvidence`` whose layer is always declared — a
``NONE`` layer when no fallback occurred, never an omitted or ``None``
field.

The package is evidence-only: no gateway, backend implementation,
serialization/transport codec, subprocess, session, network, tool
invocation, file IO, staging/promotion, persistence, scheduler,
runtime/Prefect, CLI/API/UI, config, prompt, cron, or database
surface exists here, and no V2 production module imports it. A backend
result proves structural consistency only; the later kernel must
independently validate real output. Production authority remains V2
until the V3-10 cutover.
"""

from trader.agents.backend import AgentBackend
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

__all__ = [
    "AGENT_CONTRACT_VERSION",
    "AgentBackend",
    "AgentResult",
    "AgentTask",
    "ArtifactRef",
    "ExpectedProvenance",
    "FallbackEvidence",
    "FallbackLayer",
    "FallbackReason",
    "IDENTIFIER_MAX_LENGTH",
    "ModelIdentity",
    "ModelRequest",
    "OutputArtifact",
    "ResultProvenance",
    "ResultStatus",
    "SafeErrorCode",
    "SchemaIdentity",
    "TaskIdentity",
    "ToolCapability",
    "ToolPolicy",
    "Usage",
    "ValidationState",
]
