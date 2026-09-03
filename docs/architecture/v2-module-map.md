# V2 module and dependency map

Status: characterization at baseline `cc5a5cd3a5198a9529f86d7e89cdbc4d22dc01cc`

This map records the current architecture V3 must preserve externally while it
changes internal authority boundaries.

| Area | Current modules | Current responsibility | V3 disposition |
|---|---|---|---|
| Composition/transports | `trader/cli.py`, `trader.py` | Object construction, command parsing, application facade, JSON envelopes | Reduce to transport/composition after application services exist; preserve CLI contracts. |
| Workflow control | `trader/operations.py`, `operations_models.py`, `operations_storage.py` | Shared workflow stage dispatch, stage attempts, candidate-scoped repairs and projections | Candidate commands move to aggregate service; workflow remains occurrence/audit projection and compatibility facade. |
| Candidate artifacts | `trader/daily.py`, `trader/models.py` | Manifests, briefs, immutable T-24/T-2 lineage, validation, finalize and plan artifacts | Remain deterministic services; commands/events reference immutable hashes. |
| Durable scheduling | `trader/automation.py` | T-2 schedule rows, claim leases, capacity, cutoff, reconciliation and auto-tail fencing | Preserve proven semantics behind DomainJob adapters; T-2 migrates last. |
| Recovery | `trader/net_recovery.py`, `trader/recovery_dispatch.py` | Persistent backoff; recovery claims Base while T-2 rows are passive gates | Map to job/error contracts without merging ownership rules. |
| Cognitive dispatch | `trader/k3_dispatch.py`, `trader/delegation.py`, context/ledger/schema modules | Spawn/session, staging, validation, promotion, requested/effective model and provenance | Extract `AgentGateway` and `OpenClawBackend`; retain fail-closed staging and provenance behavior. |
| Trading authority | `trader/execution.py`, `trader/approvals.py`, `trader/auto_execution.py`, `trader/risk.py` | Preflight, exact approval, narrow auto policy, submission, remote ambiguity and halt | Protected boundary; Product Control API delegates without duplicating or generalizing execution semantics. |
| Persistence | `trader/storage.py`, `schema.sql`, `migrations.py`, `dbpaths.py` | SQLite business state, additive schema version 5, immutable strategy metadata, live DB guard | Add repositories/tables through numbered migrations; retain all existing safety invariants. |
| Reconciliation/results | execution sync, settlement, cash reconciliation, reporting/performance modules | Orders/fills, remote and cash evidence, settlement and separate cash/decision ledgers | Remain deterministic domain services and supply shared read models. |
| Diagnostics | `trader/diagnostics.py`, health and production trajectory modules | Durable incidents and fail-closed operational evidence | Consume typed error class/scope while preserving account-trust semantics. |
| Web Console | `dashboard_server.py`, `dashboard_read.py`, `dashboard_models.py`, `dashboard_static/*` | Loopback GET-only server, direct SQLite projections, three read-only product views | Keep product; move reads behind Control API, then add V3 views. Mutations are a later security review. |
| OpenClaw scheduling | `openclaw/cron/cron-manifest.yaml` | Repository mirror of deployed fixed jobs | Remains unchanged until separately proven scheduler migrations. Deployed gateway is current runtime truth. |
| OpenClaw prompts | `openclaw/prompts/*.md` | Currently mix cognition with loops, branches, CLI routing, files and delivery | Shrink only in their later phases after Python owns equivalent deterministic control. |
| Eval/evolution | `scripts/run_*eval*`, `trader/production_trajectory.py`, `evals/*`, `docs/evolution/*` | Post-hoc evaluation, judging, promotion evidence and paused evolution | Never enters T-2 critical path; sidecar is first Prefect POC; Gold governance remains human. |
| Football warehouse | `trader/football/*`, independent `football.db` | Passive PIT-safe feature archive/provider ingestion | Frozen during V3; no new provider or production research regime wiring. |

## Current dependency pressure

`CodexTraderApp` in `trader/cli.py` is both composition root and a broad
application facade. It builds `DailyOperationsService`, which dispatches on a
shared `workflow_runs.stage` while reconstructing candidate-local truth from
stage attempts and immutable artifacts. `automation.py` independently owns
candidate-level T-2 claim/lease truth. `daily.py` owns filesystem lineage and
finalization. These layers are already partially candidate-scoped but are joined
through compatibility fields such as `required_action`, `pending_action`, and
`last_error`.

The V3 extraction order follows this pressure: freeze observable behavior,
introduce candidate truth, introduce job truth, isolate the cognitive backend,
then add the shared product API and runtime adapters. Execution authority is not
an extraction target for generic infrastructure.
