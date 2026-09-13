"""Isolated V3 concrete agent backend adapters.

``trader.agents.backends`` carries the concrete, replaceable
implementations of the V3-03A ``AgentBackend`` Protocol. The current
surface is the V3-03C1 OpenClaw transport adapter in
``trader.agents.backends.openclaw``:

- the typed southbound ports ``OpenClawTransport`` and
  ``OpenClawBackendClock``;
- the strict frozen ``OpenClawTransportRequest`` record and the typed
  ``OpenClawTransportError``/``OpenClawTransportErrorCode`` failure
  vocabulary;
- the concrete ``OpenClawBackend`` adapting one immutable
  ``AgentTask`` into one OpenClaw invocation and decoding its
  untrusted receipt into one structurally valid ``AgentResult``;
- the public deterministic helpers ``render_openclaw_envelope`` and
  ``derive_openclaw_session_key`` plus the explicit transport limit
  and schema-name constants.

Every dependency is explicit and injected; there is no discovery or
default implementation. No module here performs production IO — no
process spawning, network, session store, filesystem artifact staging,
promotion, persistence, scheduler, prompt/cron/config surface — and no
V2 production module imports this package. The injected transport is
the only future component allowed to cross into OpenClaw, session,
tool, or staging IO, and every exported helper grants no IO
capability. Production authority remains V2 until the V3-10 cutover.
"""

from trader.agents.backends.openclaw import (
    OPENCLAW_AGENT_PROFILE_ID,
    OPENCLAW_MAX_ENVELOPE_BYTES,
    OPENCLAW_MAX_FALLBACK_MODELS,
    OPENCLAW_MAX_INPUT_REFS,
    OPENCLAW_MAX_RESPONSE_BYTES,
    OPENCLAW_MAX_TOOL_CAPABILITIES,
    OPENCLAW_REQUEST_SCHEMA,
    OPENCLAW_RESPONSE_SCHEMA,
    OPENCLAW_TRANSPORT_CONTRACT_VERSION,
    OpenClawBackend,
    OpenClawBackendClock,
    OpenClawTransport,
    OpenClawTransportError,
    OpenClawTransportErrorCode,
    OpenClawTransportRequest,
    derive_openclaw_session_key,
    render_openclaw_envelope,
)

__all__ = [
    "OPENCLAW_AGENT_PROFILE_ID",
    "OPENCLAW_MAX_ENVELOPE_BYTES",
    "OPENCLAW_MAX_FALLBACK_MODELS",
    "OPENCLAW_MAX_INPUT_REFS",
    "OPENCLAW_MAX_RESPONSE_BYTES",
    "OPENCLAW_MAX_TOOL_CAPABILITIES",
    "OPENCLAW_REQUEST_SCHEMA",
    "OPENCLAW_RESPONSE_SCHEMA",
    "OPENCLAW_TRANSPORT_CONTRACT_VERSION",
    "OpenClawBackend",
    "OpenClawBackendClock",
    "OpenClawTransport",
    "OpenClawTransportError",
    "OpenClawTransportErrorCode",
    "OpenClawTransportRequest",
    "derive_openclaw_session_key",
    "render_openclaw_envelope",
]
