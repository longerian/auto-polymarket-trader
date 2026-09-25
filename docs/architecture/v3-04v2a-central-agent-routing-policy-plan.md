# V3-04V2a central Agent routing/fallback policy

Status: **Merged in PR #328; Codex independent REVIEW PASS; all required CI green**

Merge record (2026-09-25): PR #328 merged to `v3` at
`e580dc0a48d08c2f553850c9d358466f723e078b` from final docs-only head
`6a95adbb6bbaf7d432fae430522ce41d9a2a6179`. The required self-hosted
`v3-characterization`, `focused-tests`, and `full-suite` checks all passed in
run `36099687253`. The implementation head
`0c3ddbabd823ffd559bdaeeafa9d85f4d2f2172e` had already passed the same three
required checks in run `36098435842`.

Implementation record (2026-09-25): delivered as the pure module
`trader/agents/routing.py` (contracts, immutable approved registry
version 1, deterministic route fingerprint, central factory
`route_agent_task`, registry/upgrade validators), additive
`trader/agents/__init__.py` exports, the hermetic #238 fixture
`tests/fixtures/issue238_route_override.json`, and the focused suite
`tests/test_v3_agent_routing.py`. The existing V3-03/V3-04V1
module-set and import-boundary checks were narrowly extended to
recognize the new own-package module. Behavior change: yes (isolated
V3 central routing-policy capability only). Production behavior
change: no.

Amendment R1 (2026-09-25, per Codex adversarial review of the first
implementation): (a) the approved registry and its active-identity
view are module-private constants (`_APPROVED_ROUTE_POLICIES` /
`_APPROVED_ACTIVE_ROUTE_IDENTITIES`), and every type check,
construction, and fingerprint on the factory path runs through frozen
private bindings — no public or package-level registry/active name
exists to reassign, closing the public-name central-policy bypass
(#238) with a dedicated reassignment regression; (b) the registry
rules now require exact coverage of every `AgentRole` member with
contiguous per-role 1..N versions, no duplicate version, and the
active route being the highest registered version; the same route key
across versions of one role's family is the legal upgrade shape and
the §9 conflict clause was amended from "another role/version" to
"another role"; (c) the route policy binds the project eval policy
`.agents/skills/run-polymarket-daily/references/evals.md` pinned by
its exact baseline digest
`08a7b5bf26365b5c7b5f674a1cfec58af3015d2e548b7fadc03ab452bd7019fc`
(previously mis-bound to the judge rubric); the file is never read at
runtime.

Codex review decision (2026-09-25): **PASS**. Codex independently reviewed
the post-R1/R2 diff and validation evidence at implementation head
`0c3ddbabd823ffd559bdaeeafa9d85f4d2f2172e`. Required self-hosted run
`36098435842` completed green on that exact head: `full-suite`,
`focused-tests`, and `v3-characterization`. Local evidence additionally
included 1,407 focused routing/contract tests; 611 affected
Agent/OpenClaw/sidecar/cross-judge/dual-judge/packaging tests (2 skipped);
3,684 all-V3 tests (10 skipped); Ruff; `git diff --check`; and the
fixture-only Agent smoke at 5/5. The smoke remains hermetic fixture evidence,
not production proof. No unresolved review findings remain.

Date: 2026-09-25

Baseline: `204bddd20941524bd21283e490be6e902c92b30c` (PR #327)

Branch: `codex/v3-04v2a-central-agent-routing-policy`; one PR targeting
**v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Primary incident fixture: #238. Context fixtures: #142, #226, #255, #260,
and #322. Issue #229 is later fairness/capacity evidence only and is not
implemented here.

## 1. Decision and sole authority boundary

V3-04V2a owns exactly one new authority boundary:

> A versioned immutable central registry is the sole authority that may turn an
> approved sidecar Agent role/route selection plus business inputs into an
> `AgentTask`. The registry, not the call site, owns backend identity, Agent
> profile, primary model, native fallback chain, tool policy, output schema,
> task type, and prompt/policy binding.

The public factory accepts only an approved role/route identity and the task's
business evidence. It has no parameter, keyword escape hatch, mutable config,
environment lookup, callback, `**kwargs`, or alternate constructor through
which a caller can provide or replace a profile, model, fallback, tools, schema,
prompt, policy, backend, or task type. This is the code-level V3 regression for
#238: an explicit call-site model/profile override is structurally absent, not
merely discouraged in prose.

Behavior change: **yes (isolated V3 central routing-policy capability only)**.
Production behavior change: **no**. This slice constructs immutable in-memory
values only. It never invokes `AgentGateway.run`, never calls an Agent backend,
never binds a real OpenClaw transport/profile, and never changes production or
V2 routing.

## 2. Why this is a separate slice

V3-04V1 established durable sidecar occurrence/checkpoint facts and explicitly
left routing/fallback unresolved. The current V3 request contract still permits
any call site to construct a `ModelRequest`, while the current
`OpenClawBackend` fixes every transport request to the
`polymarket-specialist` profile. That is safe only because no production
composition exists; it is not a sufficient route authority for judge A/B.

Combining policy ownership with a real backend/profile binding would cross two
authorities at once. V2a therefore freezes, resolves, fingerprints, and hands
off policy only. V3-04V2b will separately bind that accepted handoff to a
route-aware backend transport after it can prove the configured runtime profile
matches the approved snapshot. Until V2b exists, a routed task is inert.

## 3. Source mapping conflict and fail-closed ruling

The repository contains three incompatible historical mappings:

1. `docs/evals/dual-judge-orchestration.md` and the daily-review prompt require
   distinct dedicated `polymarket-judge-a` / `polymarket-judge-b` profiles and
   profile-level no-web/no-shell tool isolation.
2. the default-off V2 cross-judge runbook uses `polymarket-specialist` for both
   judges and explicitly overrides Judge B to `zai/glm-5.2`; #238 proves the
   same explicit-model mechanism can bypass a profile's native fallback chain;
3. the existing isolated V3 `OpenClawBackend` fixes the transport profile to
   `polymarket-specialist`, irrespective of the future sidecar role.

No one of those mappings may silently win. This contract resolves only the new
isolated V3 policy vocabulary, using already documented judge identities and
model intent:

- Judge A: dedicated profile `polymarket-judge-a`, primary `kimi/k3`, native
  fallback `zai/glm-5.2`;
- Judge B: dedicated profile `polymarket-judge-b`, primary
  `zai/glm-5.2`, no fallback;
- both routes: only `read_input`; no web/search/fetch/browser/exec/shell,
  scheduler, write, control, or trading capability;
- both routes: the existing dual-judge output contract and the same versioned
  judge prompt plus project eval policy.

This is an approved **pre-cutover V3 route snapshot**, not a claim about the
deployed gateway. The current fixed-profile backend and the V2 runbook do not
satisfy it and must not be used as an implicit binding. V2b must compare the
real profile binding against the snapshot and fail closed on absence or drift;
it may not repair the mismatch, reuse the specialist profile, or send an
explicit model override. If owner review does not approve the mapping above,
the implementation must stop at the contract stage rather than invent another
model/profile policy.

This isolated registry does not promote a production research regime. Any
future production activation of a changed requested/effective model policy is
separately governed by #181's Research Regime Promotion Gate.

## 4. Allowed implementation surface

- one pure `trader/agents/routing.py` module;
- additive public exports from `trader/agents/__init__.py` for the approved
  selection/input/snapshot/handoff values and the single central factory;
- one hermetic fixture describing the #238 explicit-override incident;
- focused tests for contracts, registry/resolution, factory, fingerprints,
  upgrade discipline, judge separation, and AST/import/API boundaries;
- V3 architecture documents recording the delivered boundary;
- the status correction at the top of the V3-04V1 plan: PR #327 is merged and
  all three required checks were green.

The module may import only the standard library and
`trader.agents.contracts`. It must not import gateway, backends, persistence,
jobs, application, V2 orchestration, config, prompts, or runtime modules.

## 5. Explicitly forbidden surface

This PR must not:

- call `AgentGateway.run`, `AgentBackend.run`, or a real/fake OpenClaw transport;
- modify `AgentTask`, `AgentResult`, `AgentGateway`, `OpenClawBackend`, its fixed
  profile constant, transport envelopes, response decoder, acceptance receipts,
  publication, or any production transport/composition binding;
- execute prepare/spawn/collect/finalize, create sidecar checkpoints, reconcile
  completeness, authorize/publish delivery, or implement a coordinator;
- add persistence or change the isolated V3 schema;
- add Prefect, Product Control, CLI, Web, HTTP, console, cron, prompt, gateway
  config, runtime config, provider/network/subprocess/file IO, or credentials;
- import or change V2 `cross_judge`/`dual_judge` authority, thresholds, labels,
  research/eval regimes, strategy, calibration, sizing, risk, approval,
  execution, settlement, or live-capital behavior;
- implement #229 fairness/deferred rotation or any batch/capacity policy;
- refactor adjacent Agent/Gateway/sidecar code.

No implementation convenience may widen this boundary.

## 6. Exact pure contracts

Final Python names may vary only for ordinary repository naming consistency;
wire values and semantics may not.

```text
AGENT_ROUTE_POLICY_CONTRACT_VERSION = 1

AgentRole
  DAILY_REVIEW_JUDGE_A = "daily_review.judge_a"
  DAILY_REVIEW_JUDGE_B = "daily_review.judge_b"

AgentBackendKind
  OPENCLAW = "openclaw"

AgentRouteIdentity
  role: AgentRole
  route_key: bounded canonical string
  route_version: positive exact int

PromptPolicyBinding
  prompt: ArtifactRef
  policy: ArtifactRef

AgentRoutePolicy
  contract_version
  identity: AgentRouteIdentity
  task_type
  backend: AgentBackendKind
  agent_profile_id
  model_request: ModelRequest
  tool_policy: ToolPolicy
  output_schema: SchemaIdentity
  prompt_policy: PromptPolicyBinding

AgentRouteSelection
  identity: AgentRouteIdentity

AgentTaskBusinessInputs
  task_id / subject_id
  input_refs
  created_at / decision_cutoff / deadline
  invocation_id / code_revision

AgentRouteSnapshot
  complete immutable policy fields
  route_fingerprint

RoutedAgentTask
  snapshot: AgentRouteSnapshot
  task: AgentTask
  private central-factory capability
```

Every public value is frozen/slotted/hashable and strict/non-coercing:

- actual enum members only, never raw-string coercion;
- exact built-in `str`/`int`/`tuple`, with subclasses and `bool` rejected;
- exact nested contract classes, never duck types/subclasses;
- exact immutable UTC datetimes under the existing Agent contract rule;
- lowercase SHA-256 digests and bounded canonical identifiers;
- tuple order preserved and duplicate refs rejected;
- fixed secret-safe `ValueError` messages with exception chaining suppressed;
- no arbitrary text, path, URL, secret, transport parameter, or runtime object.

`AgentTaskBusinessInputs` is intentionally the entire caller-controlled input
boundary. It contains no `task_type`, backend, profile, `ModelIdentity`,
`ModelRequest`, fallbacks, capability/model alias, `ToolPolicy`,
`ToolCapability`, `SchemaIdentity`, output-schema field, prompt ref, policy ref,
or route fingerprint.

## 7. Approved registry version 1

The registry is a module-owned immutable tuple, validated once at import, with
one active route per role and no external registration/mutation API.

### 7.1 Judge A

```text
role                 daily_review.judge_a
route_key            daily-review-judge-a-openclaw
route_version        1
task_type            daily_review.dual_judge
backend              openclaw
agent_profile_id     polymarket-judge-a
primary              kimi / k3
fallbacks            (zai / glm-5.2,)
tools                (read_input,)
output schema        dual_judge_output / v1 / canonical digest
prompt               evals/research/judge-prompt-template.md exact digest
policy               project eval policy exact digest
```

### 7.2 Judge B

```text
role                 daily_review.judge_b
route_key            daily-review-judge-b-openclaw
route_version        1
task_type            daily_review.dual_judge
backend              openclaw
agent_profile_id     polymarket-judge-b
primary              zai / glm-5.2
fallbacks            ()
tools                (read_input,)
output schema        same exact dual_judge_output / v1 / digest
prompt               same exact versioned judge prompt digest
policy               same exact project eval policy digest
```

Prompt and eval-policy refs are opaque `ArtifactRef` values. V2a performs no
filesystem read and grants no path permission. Their exact baseline digests are
literal route-policy inputs; changing either requires a new route version.

The output schema bytes are a deterministic canonical JSON representation of
the already documented six-field judge output contract
(`case_id`, `judge_id`, `label`, `confidence`, `material_evidence_ids`,
`rationale`). This slice does not change `dual_judge` validation or threshold
semantics and does not install a runtime schema source.

## 8. Deterministic fingerprint and provenance handoff

The route fingerprint is lowercase SHA-256 over canonical UTF-8 JSON with a
domain-separating schema tag. It covers exactly:

- route contract version, role, route key, and route version;
- task type;
- backend kind and profile id;
- primary model and ordered fallback identities;
- ordered tool capabilities;
- output schema name/version/hash;
- prompt ref/hash and policy ref/hash.

Canonical JSON uses sorted object keys, compact separators,
`ensure_ascii=False`, and explicit arrays preserving ordered tuple fields. It
never uses `repr`, dataclass serialization, caller mapping order, an ambient
clock, file metadata, environment, config, or runtime discovery.

`AgentRouteSnapshot` carries the complete covered values plus the recomputed
fingerprint. Direct construction must prove that the fingerprint matches; a
digest alone is never sufficient provenance. `RoutedAgentTask` proves the
generated `AgentTask` exactly matches its snapshot:

- task identity type is the policy-owned task type;
- model request, tool policy, and output schema equal the snapshot exactly;
- expected prompt equals the policy prompt exactly;
- only invocation id and code revision came from business inputs;
- all remaining task fields equal the business inputs exactly.

The routed handoff has a module-private capability minted only by the central
factory. Direct construction of a lookalike `RoutedAgentTask`, even with equal
public fields, is rejected and cannot become an approved V2b binding input.
This is an authority marker, not a Python security sandbox.

## 9. Resolution and fail-closed semantics

The only public resolution/factory operation is conceptually:

```text
route_agent_task(selection: AgentRouteSelection,
                 inputs: AgentTaskBusinessInputs) -> RoutedAgentTask
```

It uses the module-owned approved registry. It accepts no custom registry and
has no defaults that derive a route from task type, subject, profile, model,
environment, config, or runtime state.

Resolution distinguishes:

- **unknown role/key/version**: no approved policy identity; fixed rejection;
- **stale route**: the identity is known but is not the one active version for
  that role; fixed rejection, never silently upgraded;
- **duplicate policy**: two entries carry the same role/key/version, even if
  byte-equal; registry construction rejects;
- **conflicting policy**: more than one active identity for a role, a route key
  reused by another role, or an active identity not present in the
  immutable policy set; registry construction rejects;
- **corrupt snapshot/fingerprint**: direct reconstruction disagrees; fixed
  rejection;
- **business-input defect**: the exact existing `AgentTask` invariants or this
  contract's stricter input rules reject; there is no normalization or fallback.

The factory never chooses “latest” for the caller, never accepts an old route
and returns a new one, and never falls back to the current fixed specialist
profile. The caller must name the exact active identity exposed by its approved
role contract.

## 10. Immutability and version-upgrade discipline

Published `(role, route_key, route_version)` policy bytes are immutable. A
change to backend/profile/task type/primary/fallback/tools/schema/prompt/policy
requires a new higher route version and a new fingerprint; it may not rewrite
or delete the old entry.

A pure registry-upgrade validator used by tests enforces:

1. every old policy exists byte-for-byte in the new registry;
2. no old identity or fingerprint changed;
3. the active version for an existing role never decreases;
4. changing active policy requires a strictly greater version;
5. a new version does not make an already minted old task current;
6. duplicate, skipped/invalid, or conflicting identities reject.

The registry may retain old policies for audit, but the public factory resolves
only the exact active identity. There is no mutation method, dynamic reload,
environment overlay, config merge, alias, `replace`, or repair API.

## 11. Judge separation and effective-model evidence

Judge A and Judge B must remain distinct at every policy dimension that creates
isolation:

- different `AgentRole`, route key, and profile id;
- the same prompt/policy/output-schema identities, so the evaluation question
  is comparable;
- identical restricted `read_input`-only tools, so neither route gains web or
  shell access;
- A's requested primary/fallback chain and B's GLM-only request remain
  explicit, ordered route facts;
- each physical invocation still requires a fresh invocation id; V2a allocates
  none and schedules nothing.

The existing `AgentResult` rule remains authoritative for one invocation:
without fallback, effective model equals primary; native fallback requires
explicit fallback evidence and the effective model must be in the task's
allowed fallback tuple. The existing cross-judge independence rule remains
unchanged and is based on **effective** models. Therefore A falling back to GLM
while B uses GLM produces two valid individual route results but does not
constitute independent cross-model evidence and must still divert Silver to
review. V2a adds no second independence rule and changes no judge threshold.

## 12. Future V3-04V2b backend-binding interface

V2b must accept exactly a genuine `RoutedAgentTask`, never a bare `AgentTask`,
`ModelRequest`, profile string, model string, or caller routing kwargs. Its
binding logic must:

1. revalidate the central-factory capability, complete snapshot, task equality,
   and route fingerprint;
2. choose the backend/profile solely from the snapshot;
3. prove the configured/runtime profile corresponds to the snapshot's approved
   primary, ordered native fallback chain, and tool policy;
4. omit per-call model/profile/tool/schema overrides entirely; in particular it
   must never reproduce #238 by translating `ModelRequest.primary` into an
   explicit spawn model argument;
5. fail closed before backend/transport invocation when the profile is missing,
   stale, conflicting, or cannot be proven;
6. preserve the route snapshot/fingerprint in execution evidence so
   `AgentGateway` verification and later persistence can bind the effective
   model/fallback proof to the policy that authorized the attempt.

V2b may need a new route-aware backend adapter because the current
`OpenClawBackend` fixes `polymarket-specialist`; V2a must not preempt that design
by modifying the backend now. No compatibility fallback to the fixed backend is
allowed.

## 13. Acceptance and adversarial matrix

1. Every value has exact-class/non-coercing construction tests, including enum,
   bool/int, datetime subclass/tzinfo, tuple/list, nested subclass, digest, and
   fixed secret-safe rejection behavior.
2. Both approved route identities resolve deterministically and produce stable
   fingerprints across construction/order/process-independent repetitions.
3. Every fingerprint-covered field changes the fingerprint; non-policy
   business inputs do not.
4. Unknown role/key/version, known inactive/stale version, duplicate identities,
   reused route keys, missing/multiple active policies, and conflicting policy
   bytes fail closed.
5. Old policy mutation/deletion, active-version decrease, and same-version
   policy rewrite fail the pure upgrade validator; append-only version bumps
   pass and old selections remain stale rather than upgrading.
6. The factory signature and public surface expose no model/profile/fallback/
   tool/schema/prompt/backend/task-type/custom-registry parameter. Attempts to
   pass any such keyword are structurally impossible or fixed-text rejected.
7. The #238 fixture proves that the historical explicit-model call shape cannot
   be represented through the public V2a API and cannot alter a generated task.
8. A generated task copies policy-owned `ModelRequest`, `ToolPolicy`, schema,
   task type, and prompt exactly; direct construction/forgery of the routed
   capability rejects.
9. Judge A/B have different roles/routes/profiles, the exact intended model
   chains, identical prompt/schema binding, and read-input-only tool isolation.
10. Existing effective-model behavior remains: A primary K3 + B GLM is
    independent; A effective GLM fallback + B GLM is not; fallback evidence that
    disagrees with the generated task fails under the unchanged Agent contracts.
11. AST/import tests prove the new module has no gateway/backend/OpenClaw,
    persistence, jobs, V2, config, prompt-loader, filesystem, database, network,
    subprocess, runtime, scheduler, Product Control, strategy, risk, approval,
    execution, or production import/IO authority.
12. Existing `AgentTask`/`AgentResult`, `AgentGateway`, `OpenClawBackend`, Agent
    acceptance/publication, V3-04V1 sidecar, cross-judge/dual-judge, and Product
    Control contracts remain unchanged.
13. Run focused routing tests; affected existing Agent/OpenClaw/acceptance/
    publication/sidecar/judge tests; all V3 tests; packaging; characterization;
    the fixture-only Agent smoke; and the full suite. Smoke proves harness
    wiring only and is not production trajectory proof.
14. Exact PR-head self-hosted `v3-characterization`, `focused-tests`, and
    `full-suite` checks must all be green before merge.

All tests are hermetic. No test may access `data/`, `data/trader.db`, a real
provider, credential, runtime profile, network, Agent backend, or production
configuration.

## 14. Compatibility and rollback

V3-03 Agent/Gateway/backend/acceptance/publication and V3-04V1 sidecar contracts
remain byte/behavior compatible. There is no schema, migration, persisted route,
production composition, V2 import, or runtime observation. Rollback is code
revert: no data rollback, prompt/config rollback, or production action exists.

An already created `AgentTask` remains structurally valid under V3-03, but only
the new genuine routed handoff is eligible for future V2b route binding. V2a
does not retroactively reinterpret existing tasks or receipts.

## 15. Semantic-port accounting

- **#238 / L-001:** consumed for the pure policy/factory boundary: call sites
  can no longer express model/profile/fallback/tool/schema overrides through the
  approved route factory. Real backend/profile binding remains V2b.
- **#142/#226/#255/#322:** retained as proof that a later deterministic
  coordinator/runtime is required; none is implemented here.
- **#260:** out-of-band completeness remains a later separate authority; V2a
  supplies route identity/fingerprint facts only.
- **#229:** fairness/starvation is evidence for later scheduling/reconciliation
  work and is expressly not consumed.
- **#181 Research Regime Promotion Gate:** unchanged; no production model policy
  is activated by this isolated contract.
- **V3-04V1/L-015:** operational parent/checkpoint facts remain unchanged; a
  routed task does not imply spawn, completion, semantic GREEN, or delivery.

## 16. Implementation and independent review gate

Codex owns this contract, authority boundary, acceptance criteria, and final
review. Local Claude Code, using the operator-configured model, performs the
concrete code/file implementation strictly within this contract and returns
only a concise summary, changed-file list, and test conclusions.

Codex then reviews the exact head adversarially. Findings go back to Claude Code
for correction until Codex records explicit **PASS**. The PR body must say:

```text
Behavior change: yes (isolated V3 central routing-policy capability only)
Production behavior change: no
```

Only after exact-head local validation and all three required self-hosted checks
are green may Codex update #143/#181, merge the one PR to `v3`, and clean the
feature branch/worktree.
