"""Isolated V3 application services (V3-04A).

``trader.application`` exposes the V3-04A Product Control read
boundary: the transport-neutral, read-only, in-process contract in
``trader.application.product_control_read``. It consists of the public
contract version 1 request/response/read models, the typed
continuation cursor, the one explicitly injected
``ProductControlReadPort`` Protocol returning one immutable
cross-resource source snapshot, and the one deterministic
``ProductControlReadFacade`` over candidate, job, and
accepted-agent-activity list/get reads, plus the V3-04C additive
candidate explanation query with its typed timeline evidence.

The boundary is pre-cutover and grants no authority: it mutates
nothing, decides no policy, and is imported by no production module.
The V3-04B store snapshot adapter in
``trader.application.product_control_store`` is the read-only
``ProductControlReadPort`` implementation over one explicitly
supplied isolated V3 ``CandidateStore``; northbound transports (Web
Console, OpenClaw Console) are later phases.

It also exposes the additive V3-04V3b1 one-step daily-review sidecar
next-intent issuance boundary in
``trader.application.sidecar_intent_issuance``: the frozen public
``IssueSidecarNextIntentRequest`` and
``SidecarIntentIssuanceResult``/``SidecarIntentIssuanceDisposition``
values, the narrow ``SidecarIntentIssuancePort`` Protocol over the
existing strict sidecar repository ``get``/``append_checkpoint``
semantics, and the one ``SidecarNextIntentIssuanceService`` that mints
the domain-separated intent operation/idempotency keys and attempts at
most one exact-next ``INTENT`` append per invocation. The boundary is
pre-cutover and grants no phase-effect, completion, or production
authority.
"""

from trader.application.product_control_read import (
    PRODUCT_CONTROL_DEFAULT_PAGE_SIZE,
    PRODUCT_CONTROL_MAX_PAGE_SIZE,
    PRODUCT_CONTROL_QUERY_SCHEMA,
    PRODUCT_CONTROL_QUERY_TEXT_MAX_LENGTH,
    PRODUCT_CONTROL_READ_CONTRACT_VERSION,
    PRODUCT_CONTROL_SNAPSHOT_ID_MAX_LENGTH,
    AcceptedAgentActivityRead,
    AgentPublicationRead,
    CandidateExplanationRead,
    CandidateOrigin,
    CandidateRead,
    CandidateTimeline,
    CandidateTimelineEventRead,
    ExplainCandidateRequest,
    ExplainCandidateResponse,
    GetAgentActivityRequest,
    GetAgentActivityResponse,
    GetCandidateRequest,
    GetCandidateResponse,
    GetJobRequest,
    GetJobResponse,
    JobRead,
    ListAgentActivityRequest,
    ListAgentActivityResponse,
    ListCandidatesRequest,
    ListCandidatesResponse,
    ListJobsRequest,
    ListJobsResponse,
    ProductControlCursor,
    ProductControlFailure,
    ProductControlFailureCode,
    ProductControlReadFacade,
    ProductControlReadPort,
    ProductControlResource,
    ProductControlSnapshot,
    ProductControlSourceCorrupt,
    ProductControlSourceError,
    ProductControlSourceUnavailable,
)
from trader.application.product_control_store import (
    PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA,
    ProductControlStoreSnapshotAdapter,
)
from trader.application.sidecar_intent_issuance import (
    SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_INTENT_OPERATION_KEY_PREFIX,
    SIDECAR_INTENT_OPERATION_KEY_SCHEMA,
    IssueSidecarNextIntentRequest,
    SidecarIntentIssuanceDisposition,
    SidecarIntentIssuancePort,
    SidecarIntentIssuanceResult,
    SidecarNextIntentIssuanceService,
)

__all__ = [
    "PRODUCT_CONTROL_DEFAULT_PAGE_SIZE",
    "PRODUCT_CONTROL_MAX_PAGE_SIZE",
    "PRODUCT_CONTROL_QUERY_SCHEMA",
    "PRODUCT_CONTROL_QUERY_TEXT_MAX_LENGTH",
    "PRODUCT_CONTROL_READ_CONTRACT_VERSION",
    "PRODUCT_CONTROL_SNAPSHOT_ID_MAX_LENGTH",
    "PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA",
    "SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_INTENT_OPERATION_KEY_PREFIX",
    "SIDECAR_INTENT_OPERATION_KEY_SCHEMA",
    "AcceptedAgentActivityRead",
    "AgentPublicationRead",
    "CandidateExplanationRead",
    "CandidateOrigin",
    "CandidateRead",
    "CandidateTimeline",
    "CandidateTimelineEventRead",
    "ExplainCandidateRequest",
    "ExplainCandidateResponse",
    "GetAgentActivityRequest",
    "GetAgentActivityResponse",
    "GetCandidateRequest",
    "GetCandidateResponse",
    "GetJobRequest",
    "GetJobResponse",
    "IssueSidecarNextIntentRequest",
    "JobRead",
    "ListAgentActivityRequest",
    "ListAgentActivityResponse",
    "ListCandidatesRequest",
    "ListCandidatesResponse",
    "ListJobsRequest",
    "ListJobsResponse",
    "ProductControlCursor",
    "ProductControlFailure",
    "ProductControlFailureCode",
    "ProductControlReadFacade",
    "ProductControlReadPort",
    "ProductControlResource",
    "ProductControlSnapshot",
    "ProductControlSourceCorrupt",
    "ProductControlSourceError",
    "ProductControlSourceUnavailable",
    "ProductControlStoreSnapshotAdapter",
    "SidecarIntentIssuanceDisposition",
    "SidecarIntentIssuancePort",
    "SidecarIntentIssuanceResult",
    "SidecarNextIntentIssuanceService",
]
