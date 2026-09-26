# V3-04V2b route-aware OpenClaw backend/profile binding

Status: **Merged in PR #329; Codex implementation review PASS after R1 corrections; all required CI green**

Merge record (2026-09-26): PR #329 merged to `v3` as
`dca0908d45ef4ad0d21943ae4ebf14f05604776e` after Codex review PASS
with all three required self-hosted checks (`v3-characterization`,
`focused-tests`, and `full-suite`) green.

Implementation record (2026-09-25): delivered as the route-aware
facade module `trader/agents/backends/openclaw_route.py` (the strict
frozen `OpenClawRuntimeProfileEvidence` value with its
domain-separated fingerprint and injectable source/verifier ports,
the capability-gated `OpenClawRouteBoundTransportRequest`, the
invocation-local binding capability/bound backend/route-proof
verifier decorator, and `RouteAwareOpenClawFacade` delegating
acceptance to the unchanged `AgentGateway`), the minimal private
strengthening of `trader/agents/routing.py` (mint-time semantic
fingerprints on the immutable central-factory capability plus the
module-private `_validate_routed_agent_task_for_binding` handoff),
the minimal private shared-dispatch helper extraction in
`trader/agents/backends/openclaw.py` (public fixed-profile behavior
unchanged), additive exports from `trader/agents/backends/__init__.py`
and `trader/agents/__init__.py`, and the focused adversarial suite
`tests/test_v3_openclaw_route_binding.py`. The existing V3-03/V2a
module-set and import-boundary checks were narrowly extended to
recognize the new own-package module. Behavior change: yes (isolated
V3 route-aware backend binding capability only). Production behavior
change: no.

Amendment R1 (2026-09-25, per Codex adversarial review of the first
implementation): (a) `OpenClawRouteBoundTransportRequest`
construction is now capability-gated — the module-private
`_RouteBinding` (token-minted only on the facade proof path) is the
sole construction authority, every field must be exactly the
binding's own proven value (snapshot/evidence/task by identity,
profile/route/evidence digests and source proof by equality with the
binding's own fields, session key/envelope as the deterministic
renderings), so no caller can supply, rebuild, or replace any
profile, route, or profile-proof value; (b) the request now carries
the exact complete `AgentRouteSnapshot` and complete accepted
`OpenClawRuntimeProfileEvidence` of the binding as audit/proof
material derived solely from the binding — no standalone
model/provider/fallback/tool override field exists — so a one-method
transport renders the complete route-binding execution proof from
the request alone, and the hermetic fake transport now derives the
proof solely from the received request with no constructor-supplied
snapshot/evidence; (c) the facade declares and exports the distinct
`OpenClawRouteBoundTransport` port (`run` of the exact route-bound
request) instead of the reviewed V3-03C1 `OpenClawTransport` port —
neither public port is redefined or widened, and the private shared
dispatch helper is typed through a module-private generic one-call
protocol; (d) profile-evidence freshness is re-proven against the
existing backend dispatch clock read immediately before request
construction (the shared helper hands the already-read dispatch time
to the request factory/guard) with equality at `valid_until`
rejecting and zero transport calls — the earlier binding-time check
remains as an early proof but is never the final freshness
authority, and the fixed-profile backend's behavior is unchanged.

Codex independent review (2026-09-25): **PASS**. The R1 tree was
reviewed against every authority and forbidden-surface clause in this
contract, including adversarial construction/replacement of the bound
request, complete request-local proof material, separation of the
route-bound and fixed-profile transport ports, dispatch-time expiry,
execution-proof parsing/hash binding, C2a/C2b reuse, and import/IO
fences. Independent local validation recorded 56 focused V2b tests,
2,099 affected tests (2 skipped), 3,758 all-V3 tests (10 skipped), 15
characterization tests, Ruff, `git diff --check`, and the 5/5
fixture-only smoke as passing. The Windows-compatible full collection
recorded 6,195 passed and 15 skipped; its 17 failures are the known
pre-existing Windows-only path/locale/`fcntl` incompatibilities and
do not touch this diff. This PASS is the implementation review verdict,
not merge authorization: the exact PR head must still pass all three
required Linux self-hosted checks before issue updates or merge.

Date: 2026-09-25

Baseline: `e580dc0a48d08c2f553850c9d358466f723e078b` (PR #328)

Branch: `codex/v3-04v2b-route-aware-openclaw-binding`; one PR targeting
**v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Primary incident fixture: #238. Predecessors: V3-03A/B/C1/C2,
V3-04V1, and V3-04V2a. Issue #229 is later fairness/capacity evidence and is
not implemented here.

## 1. Decision and sole authority boundary

V3-04V2b owns exactly one new authority boundary:

> Only a genuine, current V3-04V2a `RoutedAgentTask` may be bound to an
> OpenClaw transport invocation, and the selected OpenClaw profile plus its
> runtime model/fallback/tool configuration must come only from, and be proven
> exactly equal to, that routed task's approved route snapshot before the
> transport is called.

The approved implementation shape is a route-aware facade which creates one
invocation-local bound OpenClaw backend and one invocation-local execution-
evidence verifier decorator, then delegates the actual acceptance decision to
the existing `AgentGateway`. The facade's public invocation method accepts one
exact `RoutedAgentTask` and no bare `AgentTask`, `ModelRequest`, model string,
profile string, fallback list, tool policy, registry, routing keyword, callback,
or `**kwargs`. Its construction accepts only injected ports and contains no
route-selection values. There is no compatibility fallback to the existing
fixed `polymarket-specialist` backend.

Behavior change: **yes (isolated V3 route-aware backend binding capability
only)**. Production behavior change: **no**. The capability is pre-cutover,
uncomposed, and hermetic. It changes no V2 or production runtime, profile,
prompt, cron, config, database, strategy, research regime, risk, approval, or
execution behavior.

## 2. Why the facade is the accepted design

The existing `OpenClawBackend` owns a fixed `polymarket-specialist` request and
accepts a bare `AgentTask`. Changing that public constructor or `run` signature
would weaken its reviewed V3-03C1 contract, while a second standalone backend
that returned a result without route-aware evidence verification would allow
the route decision to disappear before gateway acceptance.

The facade keeps the authorities compositional and single-purpose:

1. V2a remains the only route-policy and routed-task minting authority.
2. V2b revalidates the routed capability and binds one exact approved runtime
   profile before dispatch.
3. The existing OpenClaw response decoder and typed result mapping remain the
   single backend result semantics.
4. The existing `AgentGateway` remains the only acceptance authority.
5. The existing C2a receipt and C2b publication contracts remain unchanged;
   they persist the already authenticated execution artifact ref/hash and bind
   it through the existing receipt/publication semantic fingerprints.

The implementation may make a minimal private/common-helper extraction inside
`trader/agents/backends/openclaw.py` so the fixed-profile backend and the new
invocation-local bound backend share the exact transport exception, timing,
response-decoding, and `AgentResult` construction semantics. The public
`OpenClawBackend`, `OpenClawTransportRequest`, constants, request bytes, and
existing tests must remain behavior-compatible. Duplicating the decoder or
creating a second result/acceptance kernel is forbidden.

## 3. Allowed implementation surface

- one route-aware OpenClaw binding module under `trader/agents/backends/`;
- a minimal private/common-helper extraction in the existing OpenClaw adapter,
  with no change to its public fixed-profile behavior;
- a minimal private strengthening in `trader/agents/routing.py` which lets V2b
  re-prove the factory capability, complete current route snapshot, complete
  task semantics, route fingerprint, and active-route status without exposing
  the private registry or adding another public task factory;
- additive exports for the route-aware facade and the strict profile-evidence
  values/ports needed to inject hermetic sources and verifiers;
- focused fake/injected transport, source, verifier, artifact, schema,
  validation, and clock tests;
- narrow architecture-document status/implementation records, including the
  V2a merge-status correction required by PR #328.

The new binding module may import only the standard library and the isolated
`trader.agents` contracts, routing, gateway, backend, and OpenClaw adapter
modules. It must not import persistence, jobs, application/Product Control,
V2 orchestration/storage, config/prompt loaders, runtime config, strategy,
risk, approval, execution, scheduler, CLI, or Web modules.

## 4. Explicitly forbidden surface

This PR must not:

- perform real OpenClaw, provider, config, filesystem, network, subprocess,
  database, credential, or environment IO;
- read, inspect, repair, install, or mutate a real gateway profile;
- change production prompts, cron, OpenClaw/gateway config, deployed jobs, or
  any shared workspace/runtime setting;
- add a public binding overload for a bare `AgentTask`, profile/model string,
  fallback tuple, `ModelRequest`, routing kwargs, or custom registry;
- translate `ModelRequest.primary`, a fallback, capability, or caller value
  into an explicit OpenClaw spawn/provider/model/fallback override;
- use `polymarket-specialist` as a default, repair, or degradation route;
- add a second result validator, gateway, acceptance receipt, publication
  authority, persistence table/column, schema generation, or migration;
- implement sidecar prepare/spawn/collect/finalize execution, checkpoint
  advancement, completeness reconciliation, delivery authorization,
  coordinator/application wiring, Prefect, Product Control, CLI, Web, HTTP,
  cron, or runtime composition;
- change V2, the isolated V3 store, production `data/`/`trader.db`, dual-judge
  labels/thresholds, the research/eval regime, strategy, calibration, sizing,
  risk, approval, trading, or live-execution semantics;
- implement #229 fairness, batching, admission, capacity, or scheduling policy;
- refactor or optimize adjacent code beyond the minimal shared OpenClaw helper
  and routed-capability strengthening required by this boundary.

## 5. Genuine routed-task revalidation

The route-aware facade first calls one module-private V2a validation handoff.
That handoff accepts only the exact `RoutedAgentTask` class and must prove all of
the following before any profile-source, profile-verifier, or transport call is
allowed:

1. the V2a central-factory capability is the exact capability class minted for
   this exact snapshot/task pair;
2. the capability's mint-time complete snapshot and complete `AgentTask`
   semantics still equal the supplied values field-for-field, including every
   nested identity, tuple order, timestamp, artifact ref/hash, provenance,
   schema, model, fallback, and tool value;
3. reconstructing the complete `AgentRouteSnapshot` succeeds and its route
   fingerprint recomputes exactly from every covered field;
4. resolving the snapshot identity against the module-owned private current
   registry succeeds, the route is still active, and the complete resolved
   snapshot equals the supplied snapshot; and
5. reconstructing the complete `AgentTask` succeeds and its policy-owned fields
   exactly equal the current route snapshot: task type, primary and ordered
   fallbacks, tools, schema, and prompt binding.

The V2a private capability may be strengthened to retain mint-time semantic
fingerprints/copies needed for this comparison, and made immutable under normal
supported Python operations. This is a private proof strengthening only: the
V2a public values, factory signature, registry, route bytes/fingerprints, and
existing outputs remain unchanged.

A bare task, directly constructed lookalike, subclass, replayed capability,
reconstructed snapshot/task pair, unknown identity, inactive/stale version, or
any field corruption rejects with fixed secret-safe text. No caller-visible
registry, current-route query, alternate constructor, repair, latest-version
selection, or silent upgrade is added.

## 6. Runtime profile evidence boundary

V2b freezes one explicit, read-only, injectable and testable profile-evidence
boundary. Final Python names may vary only for repository naming consistency;
the semantics may not.

```text
OpenClawRuntimeProfileEvidence
  profile_id
  primary_model: ModelIdentity
  native_fallbacks: ordered tuple[ModelIdentity]
  tool_policy: ToolPolicy
  observed_at / valid_until: exact UTC datetimes
  source_proof: ArtifactRef
  evidence_fingerprint: lowercase SHA-256

OpenClawRuntimeProfileEvidenceSource
  read(profile_id) -> tuple[OpenClawRuntimeProfileEvidence, ...]

OpenClawRuntimeProfileEvidenceVerifier
  verify(evidence) -> bool
```

The evidence value is frozen/slotted/hashable and strict/non-coercing. It uses
actual exact nested contract classes, exact tuples, exact built-in scalars,
immutable zero-UTC datetimes, canonical identifiers, a nonempty validity
window, and a deterministic domain-separated canonical-JSON fingerprint over
every evidence field except the fingerprint itself. Ordered fallback and tool
tuples are preserved exactly. Direct construction with a bad digest or invalid
shape fails closed.

The source is called exactly once with `snapshot.agent_profile_id`; the facade
accepts only an exact tuple. Zero rows is missing, more than one row is
conflicting even if byte-equal, and a wrong return type or exception is
unprovable. For the sole row, the facade independently requires:

- `profile_id == snapshot.agent_profile_id`;
- `primary_model == snapshot.model_request.primary`;
- `native_fallbacks == snapshot.model_request.fallbacks` in exact order;
- `tool_policy == snapshot.tool_policy` in exact order;
- `observed_at <= binding_time < valid_until` using one exact trusted UTC clock
  read; and
- the injected verifier returns the exact boolean `True` for that exact evidence.

The verifier authenticates the trusted source/profile proof; it does not choose,
normalize, repair, replace, or override any field. The facade itself owns all
snapshot equality and freshness decisions, so a permissive verifier cannot make
a mismatched profile eligible. Missing, stale, future, conflicting, wrong-
profile, wrong-primary, reordered/wrong-fallback, wrong-tool, corrupt-digest,
wrong-type, exception, false, or non-boolean evidence fails closed before the
transport is called. There is no fallback to another profile or route.

No concrete production source/verifier is implemented in this slice. Tests use
only injected fakes; the boundary neither reads nor authorizes runtime config.

## 7. Bound outbound request and #238 closure

After route and profile proof, the facade creates an invocation-local binding
capability and an outbound route-bound request. The request is constructed only
inside the binding module and carries:

- the existing OpenClaw transport contract version;
- the exact approved `snapshot.agent_profile_id`;
- the existing deterministic session key for the exact task;
- the exact immutable task and canonical task envelope;
- the exact route fingerprint; and
- the exact profile-evidence fingerprint/source proof needed for runtime audit.

The request has no caller-settable model, provider, fallback, capability alias,
tool, schema, task type, route, registry, or profile override. The profile field
is the bound output of the snapshot/evidence proof, not a public binding input.
The facade never calls the existing fixed-profile backend and never chooses a
profile from task type or model identity.

The canonical task envelope may retain the V3-03C1 `models` and `tools` values
because they are required audit/echo/validation metadata used by `AgentResult`
and `AgentGateway`. They must not be copied into any explicit OpenClaw spawn
model/provider/fallback/tool override. The southbound transport receives only
the approved dedicated profile as runtime selection. This is the executable
regression for #238.

Judge A and Judge B therefore dispatch only as:

```text
Judge A -> profile polymarket-judge-a
           runtime proof: kimi/k3 -> native zai/glm-5.2, read_input only

Judge B -> profile polymarket-judge-b
           runtime proof: zai/glm-5.2 only, read_input only
```

No cross-profile, specialist-profile, or explicit-model fallback exists.

## 8. Trusted route execution evidence

Pre-dispatch in-memory checks are necessary but not sufficient. Every completed
route-aware result must point its existing
`AgentResult.provenance.execution` `ArtifactRef` at execution evidence whose
authenticated bytes contain one exact route-binding proof section with:

- the complete `AgentRouteSnapshot`, not only its digest;
- the route fingerprint;
- the complete accepted runtime profile evidence, including ordered native
  fallbacks, tool policy, validity interval, source proof, and evidence
  fingerprint; and
- the exact approved profile id used by the outbound request.

The route-aware facade wraps the caller-injected existing
`ExecutionEvidenceVerifier` with one invocation-local deterministic verifier.
The wrapper receives the same digest-checked execution bytes from the existing
`AgentGateway`, parses them with duplicate-key and strict-type rejection,
recomputes and compares the complete route/profile proof to the invocation
binding, then delegates the same complete bytes and fallback bytes to the
existing verifier. The wrapper returns true only when both proofs return the
exact boolean `True`; exceptions, wrong types, missing/extra/ambiguous route
proof, field/order drift, hash mismatch, or a cross-invocation/cross-route proof
fail through the existing `EVIDENCE_ERROR`/`EVIDENCE_REJECTED` gateway
semantics. It never accepts output, decides fallback, or creates a bundle.

The route-binding proof is inside the bytes hashed by the existing execution
`ArtifactRef`. Therefore the unchanged gateway-accepted `AgentResult`, unchanged
C2a receipt payload/semantic fingerprint, and unchanged C2b receipt/publication
binding carry an authenticated content-addressed link to the complete route and
profile proof. Requested/effective/fallback facts already stored in the result
and receipt are thereby bound to the authorized route without adding a schema
column or a second persistence authority. Changing any route/profile proof byte
changes the execution hash and hence the accepted result/receipt semantics.

Failed, timed-out, cancelled, or malformed backend results carry no completed
execution evidence and keep the existing typed backend/gateway behavior. They
do not become route acceptances. The profile proof was still required before
the attempted transport call.

## 9. Existing gateway/backend semantics remain authoritative

For a successfully bound invocation, the facade constructs a normal existing
`AgentGateway` with:

- the invocation-local bound OpenClaw backend;
- the existing injected artifact and schema sources;
- the route-proof decorator around the existing injected execution-evidence
  verifier;
- the existing injected output validator; and
- the existing injected gateway clock.

It calls `AgentGateway.run(routed.task)` exactly once and returns that exact
`GatewayOutcome`. No accepted outcome or private gateway capability is minted by
V2b. Schema reads, artifact hashing, output completeness/validation, result/task
equality, requested/effective/native-fallback checks, timing/deadline checks,
safe failures, and durable receipt eligibility remain the V3-03 authorities.

The bound backend uses the existing OpenClaw timing, one-call transport,
exception mapping, strict response decoder, fallback decoding, and result
construction. Provider/auth/quota failures, typed timeout/cancel, arbitrary
transport exceptions, invalid response bytes, bad receipt fields, and clock
failures must produce exactly the same `AgentResult`/`GatewayReason` behavior as
the fixed-profile backend for the equivalent task; V2b adds no retry.

## 10. Judge isolation and effective fallback

The V2a route facts remain exact and immutable. Existing `AgentResult` and
gateway rules remain the sole per-invocation effective-model authority:

- valid Judge A primary: requested/effective `kimi/k3`, fallback layer `none`;
- valid Judge A native fallback: requested `kimi/k3`, effective
  `zai/glm-5.2`, exact `native_provider` reason/proof;
- valid Judge B primary: requested/effective `zai/glm-5.2`, fallback layer
  `none`; Judge B has no allowed fallback.

The existing cross-judge/dual-judge independence rule remains based on effective
models. A primary K3 A result plus GLM B result may be independent; A falling
back to GLM while B uses GLM produces two individually valid route-bound
results but is not cross-model independent and must continue to divert Silver
to review. V2b adds no independence rule and changes no threshold.

## 11. Immutability, concurrency, and repeat calls

The route-aware facade holds no mutable current route, current profile, last
evidence, last request, session, cache, registry, or fallback state. Every call
revalidates the genuine routed task, reads/proves its profile, and creates fresh
invocation-local bound backend/evidence-verifier values. Route A and B may run
concurrently or repeatedly through one facade without sharing or overwriting
route state. The injected ports own their own concurrency behavior; V2b grants
them no mutation API.

Each physical invocation still requires a fresh V2a business-input
`invocation_id`; V2b does not allocate it, deduplicate it, schedule it, persist
it, or retry it.

## 12. Acceptance and adversarial matrix

1. Exact valid A and B routed tasks bind only to their exact dedicated profile;
   the fake transport observes the exact profile, route fingerprint, profile-
   evidence fingerprint, and exact task once.
2. Bare `AgentTask`, direct lookalike, subclasses at every public level,
   missing/replayed/mismatched factory capability, unknown and stale route,
   corrupt snapshot, corrupt fingerprint, and complete task/snapshot field
   tampering fail before profile or transport use as specified.
3. Every route/snapshot/task/fingerprint field is tampered one at a time;
   route-policy fields and business/provenance/task fields are all re-proven,
   with fixed secret-safe failure and zero transport calls.
4. Profile evidence covers absent, duplicate/conflicting, subclass/wrong type,
   future, boundary-stale and stale, wrong profile, primary, fallback identity,
   fallback order, tool, validity interval, source proof, and fingerprint;
   source/verifier exceptions, false, and non-boolean verdicts all fail closed
   with zero transport calls.
5. The public facade invocation signature accepts only `RoutedAgentTask` and has
   no profile/model/fallback/tool/schema/task-type/registry/routing kwargs or
   `**kwargs`. The outbound request type has no explicit model/provider/fallback
   runtime override field; profile is proven equal to the snapshot.
6. The hermetic #238 fixture demonstrates that the historical explicit
   `model=kimi/k3` call shape is structurally unrepresentable and cannot change
   the outbound request; task-envelope model facts remain metadata only.
7. Execution evidence missing the route proof, carrying an extra/ambiguous
   proof, or changing every snapshot/profile/proof field fails under the
   existing gateway evidence reason. Valid evidence calls the existing base
   verifier exactly once with the unchanged complete bytes.
8. Hash/auth binding tests prove the execution `ArtifactRef.sha256` covers the
   complete route/profile proof, a changed proof changes the hash/receipt
   semantic fingerprint, and a gateway-accepted outcome can be recorded by the
   unchanged C2a repository and bound by unchanged C2b publication values.
9. Existing backend failure, timeout, cancel, arbitrary exception, invalid
   bytes/JSON/receipt, wrong echo, and clock cases retain their exact typed
   result and `AgentGateway` semantics; no artifact/evidence/validator call is
   made on non-completed results.
10. Valid A-primary, A-native-fallback, and B-primary results pass the route
    verifier and existing gateway. Invalid effective/fallback evidence remains
    rejected by existing `AgentResult`/Gateway authority.
11. Existing cross-judge/dual-judge tests prove A-primary K3 plus B-primary GLM
    independent, while A-effective GLM plus B-effective GLM is not independent.
12. Concurrent and repeated A/B calls on one facade have independent request,
    binding, profile proof, and verifier state; no mutable route state leaks.
13. AST/import/API tests prove the new module has no persistence/jobs/
    application/V2/config/prompt/runtime/scheduler/strategy/risk/approval/
    execution/CLI/Web imports and no file/database/network/subprocess/env IO.
14. Existing V3-03 Agent contracts/Gateway/fixed OpenClaw backend/acceptance/
    publication, V3-04V1 sidecar, V3-04V2a routing, Product Control,
    cross-judge/dual-judge, packaging, and characterization contracts remain
    unchanged.
15. Run focused V2b/routing/OpenClaw/gateway tests; all affected Agent,
    acceptance/publication, sidecar, cross-judge/dual-judge, and packaging tests;
    all V3 tests; characterization; full suite; Ruff; `git diff --check`; and the
    fixture-only Agent smoke. Smoke proves harness wiring only and is not
    production trajectory proof.
16. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic. No test reads `data/`, `data/trader.db`, a real profile,
provider, credential, OpenClaw runtime, runtime config, network, subprocess, or
production artifact. Fakes/injected ports only.

## 13. Compatibility and rollback

The existing public `AgentTask`/`AgentResult`, `AgentGateway`, fixed
`OpenClawBackend`, V2a route snapshot/fingerprint bytes, C2a acceptance receipt,
C2b publication, V3-04V1 sidecar, Product Control, and cross-judge contracts
remain byte/behavior compatible. The minimal OpenClaw helper extraction must be
covered by the complete existing backend suite before and after the change.

There is no schema, migration, persisted route column, production composition,
runtime observation, profile/config write, V2 import, or database change.
Rollback is code revert only. No data, prompt, config, cron, provider, or
production action exists to roll back.

## 14. Semantic-port accounting

- **#238 / #181 L-001:** consumed for the isolated V3 backend/profile binding
  boundary: call sites cannot express runtime model/profile/fallback overrides;
  only the current V2a snapshot selects a proven dedicated profile, and the
  proof survives gateway acceptance through execution evidence.
- **V3-04V2a:** consumed as the sole route-policy/minting authority; no second
  registry or factory is added.
- **V3-03B/C2a/C2b:** reused, not replaced: gateway acceptance remains unique,
  and existing content-addressed execution/receipt/publication bindings carry
  route proof without schema change.
- **#142/#226/#255/#260/#322:** continuation, out-of-band completeness,
  delivery gating, and phase/coordinator execution remain later boundaries.
- **#229:** fairness/starvation is not consumed.
- **#181 Research Regime Promotion Gate:** unchanged. This pre-cutover isolated
  capability activates no production model policy or forward cohort.
- **V3-04V1/L-015:** operational/checkpoint and semantic-health truth remain
  unchanged; a route-bound invocation alone proves no spawn completeness,
  phase completion, GREEN outcome, or delivery.

## 15. Implementation and independent review gate

Codex owns this contract, authority boundary, acceptance criteria, and final
review decision. Local Claude Code, using the operator-configured model,
implements the concrete files strictly within this contract and returns only a
concise summary, changed-file list, and test conclusions rather than complete
files or logs.

Codex reviews the exact head adversarially. Every finding goes back to Claude
Code for correction until Codex records explicit **PASS**. The PR body must say:

```text
Behavior change: yes (isolated V3 route-aware backend binding capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted checks
are green may Codex update #143/#181, merge the one PR into `v3`, and clean the
feature branch/worktree.
