# V3-06A — Prefect typed sidecar application-port vertical slice

- Date: 2026-11-02
- Base: `v3` at `ba435b63ee131753a8239cc23efdb39cb83dbea1` (PR #508 merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: isolated test-only vertical slice; no production behavior change
- Status: **Codex GO for development-only V3 fixture integration; not production-ready**

## Codex V3-5 POC adjudication

**GO, with a strict development-fixture interpretation.** The evidence in
V3-05F and V3-05G is sufficient to let one bounded, isolated V3 development
fixture connect the Prefect operational runtime to an existing typed Python
application boundary:

- 05F proves isolated scheduled success and controlled failure, fresh-process
  operational history reads, and unchanged DomainJob/checkpoint/semantic
  sentinels.
- 05G adds one bounded Prefect retry, native task-timeout terminal evidence on
  the exact Linux path, and consumption after restart of a scheduled run that
  had not yet been claimed.

This GO authorizes only the V3-06A test fixture specified below. It does not
claim or authorize production scheduling, a production runtime adapter,
recurring cadence, a real sidecar run, recovery of claimed/RUNNING work,
Agent/Gateway execution, business-success inference from Prefect, or production
readiness. Claimed/RUNNING crash recovery, production cadence/deployment, real
sidecar behavior, and end-to-end business/semantic correctness remain
unproven. A Prefect `COMPLETED`/`FAILED` state remains operational evidence
only.

## Acceptance gap and selected boundary

05F/05G exercise a test-owned fake read-only port and intentionally leave the
V3 kernel untouched. #143's visible vertical milestone therefore still has a
concrete gap: no scheduled Prefect task has called a typed V3 application
boundary while proving that authoritative sidecar truth continues to come from
the isolated V3 SQLite store and deterministic Kernel projections.

Select the smallest implemented boundary: **issue the exact next `prepare`
`INTENT` once**, through the existing
`SidecarNextIntentIssuanceService.issue_next_intent` application service and
its strict `DailyReviewSidecarRepository` port. This is an intent-issuance
boundary only. It does not execute PREPARE, inspect or publish a manifest,
spawn an Agent, append a `completed` checkpoint, or continue to another phase.
Keep the `DomainJob` RUNNING under its pre-established isolated test owner.

The Prefect task receives one explicitly injected, typed, test-owned Python
application port. The adapter reconstructs/uses only the exact isolated V3
`CandidateStore` named in the test-owned request and invokes the existing
application service once. It must not accept a V2 store, discover a default
path, access the repository-root `.env.local`, use credentials, construct an
Agent/runtime backend, or reach trading/approval/risk/research/execution code.
The only database is freshly initialized in the test temporary root and must
pass `CandidateStore`'s V3 identity/path guards.

## Required observations

Each case uses its own temporary Prefect root and isolated V3 SQLite store,
bounded scheduled `Runner.start(run_once=True)` execution, exact owned-process
cleanup, and fresh read-only readers. Reuse the 05F/05G platform and network
guards without weakening them. Prefect remains optional; absence of the pinned
POC dependency must fail closed before any production or default path can be
opened.

| Case | Operational result | Authoritative V3 result |
|---|---|---|
| Success | Exactly one scheduled flow/task completes, calling the typed application port once. | Strictly reopened occurrence has the same parent `DomainJob` identity, status `RUNNING`, and attempt/lease; checkpoint prefix advances exactly from 0 to the one sequence-1 `(prepare, intent)` row. Kernel continuation projection is `reconcile_or_prove_current_phase_effect` for `prepare`; semantic outcome remains absent/`UNKNOWN`, never `GREEN`. |
| Controlled application failure | A fixed, non-sensitive, test-owned controlled failure yields terminal Prefect `FAILED`, with no operational retry. | The V3 store reopens with the exact pre-call DomainJob, transition chain, checkpoint prefix, continuation projection, and semantic projection unchanged. No business failure/semantic outcome is inferred. |
| Replay/idempotence | A replay invokes the same typed request again under a second bounded scheduled run; Prefect reports its own second operational completion. | The service/repository idempotency contract returns the exact existing intent; one checkpoint row remains, with the same ID/fingerprint and unchanged DomainJob/checkpoint/semantic truth. No second intent or business attempt appears. |
| Prefect unavailable | A test-controlled missing/unavailable Prefect runtime is reported as a fixed fail-closed operational blocker before application-port invocation. | V3 SQLite and all projections are unchanged; there is no fallback direct invocation and no Prefect state used to synthesize business truth. |

Readers may expose only fixed safe stage labels, operational state types,
synthetic identifiers, V3 typed status/projection values, and content digests
needed for equality. Never expose task parameters, injected object reprs,
claim-token values, arbitrary exception messages, logs, results, credentials,
or V2 paths. Test request values, including any ownership token, remain
synthetic and are excluded from repr and diagnostics.

## Explicitly excluded

- Any V2 `data/` or `data/trader.db` access, migration, copy, or comparison.
- Any V2/production cron, OpenClaw/Gateway/Agent call, real sidecar input,
  production dependency, deployment, cadence, or runtime entrypoint.
- PREPARE effect execution, artifact discovery/publication, later phases,
  child dispatch, checkpoint completion, semantic verification, GREEN,
  report delivery, or Product Control mutation.
- Trade, approval, strategy, risk, research-regime, account, or order paths.
- Schema/dependency changes, full four-phase rewrite, or master↔v3 merge.
- Any V3 production authority switch; V3-10 remains the sole cutover gate.

## Allowed implementation surface

- This ADR, appended only with implementation evidence and Codex review.
- One narrowly scoped test-only typed application-port adapter / Prefect
  fixture as required to run the selected boundary.
- Additive Linux test cases in the current focused Prefect test module, or a
  minimal additive focused-test selection if isolation requires a separate
  module. Preserve every existing test, timeout, process guard, and acceptance
  check.
- CI workflow selection only if needed to include the added test; no timeout
  reduction or selection weakening.

No production source or normal dependency change is authorized by this ADR.
If the existing CandidateStore/application contract cannot be safely opened
inside the owned Prefect flow-run process without broadening the 05F/05G file,
path, process, or secret boundary, stop with exact evidence rather than
weakening isolation.

## Review and delivery gate

Claude Code, using the operator-configured model without a model override,
implements only the allowed surface. Codex owns this plan and performs an
independent adversarial exact-head review; concrete corrections go back to
Claude Code. Record **review PASS** only after the final reviewed head and all
evidence pass. The implementer must not self-approve.

Require relevant local Linux tests and exact-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` checks green. Preserve all selections
and the existing 40-minute full-suite budget. Run targeted Agent eval and
fixture smoke only if implementation changes Agent/orchestration behavior;
this fixture must not call an Agent and is not production trajectory evidence.
Merge only into `v3` after Codex review PASS and green CI.

After merge, record consumed/unconsumed evidence on #143 and the `CONTRACT` +
narrow `REIMPLEMENT` disposition for #181 L-001. Confirm the integrated `v3`
checkout is clean at its merge commit, then archive the managed worktree and
remove the feature branch. Never merge `master` and `v3`.

## Consumed / unconsumed

If merged with all gates passing, consumed evidence is limited to one isolated
Prefect scheduled task calling one existing typed deterministic application
operation (`prepare` intent issuance), with exact V3 DomainJob/checkpoint and
continuation projections, replay equivalence, controlled failure isolation,
and Prefect-unavailable fail-closed behavior. It is not evidence of PREPARE
effect execution, a complete daily-review sidecar, a production runtime,
cadence, claimed/RUNNING crash recovery, Agent/Gateway behavior, semantic
GREEN, cutover, trading, or strategy/risk behavior.

## Implementation record (2026-11-02, implementer — factual only; no PASS
claim, no validation result claimed, awaiting Codex review)

Files changed (additive only; no production source, dependency, schema, CI
selection, or timeout change):

- `tests/fixtures/v3_06a_typed_sidecar_port_fixture.py` (new): the one
  importable test-only deployment entrypoint — one
  `daily-review-sidecar` flow whose sole task receives one explicitly
  injected typed test-owned port object and calls
  `issue_next_prepare_intent` exactly once per flow-run process
  (fail-closed second-invocation guard). The port loads the one
  test-owned typed request file (fixed key set, strict fixed-text
  validation, values never rendered), proves Prefect availability
  BEFORE any store work (the test-controlled missing/unavailable marker
  and a real `prefect.context.get_run_context()`/`TaskRunContext` probe
  both raise the one fixed no-message blocker class with no fallback),
  supports the one fixed no-message controlled-failure mode, and on the
  issue mode reconstructs only the exact isolated V3 `CandidateStore`
  named in the request and invokes the existing
  `SidecarNextIntentIssuanceService.issue_next_intent` exactly once
  through the strict `DailyReviewSidecarRepository` port, returning only
  the V3 typed disposition value. The `trader` package is imported only
  through a `sys.modules` namespace stub pinned to the repository
  `trader/` tree, confined to `trader.jobs`/`trader.persistence`/
  `trader.application`, so the credential-parsing package initializer
  never executes in a flow-run process; a frozen-repr stateless port
  object keeps the persisted task-parameter surface value-free.
- `tests/test_v3_sidecar_prefect_poc.py` (additive section "V3-06A"):
  frozen literals; two AST static boundary tests (fixture-module import
  surface, stub-before-import ordering, guard-before-service ordering,
  exactly one service construction/`issue_next_intent` call, child-stage
  allowlist two-way mirror, child trader-import allowlist, no Prefect
  import in the V3 reader); one executor child program (the frozen 05F
  harness — scrub/pin/cwd protocol, inherited guard, direct-ORM Prefect
  fixture, one-shot E3 Docket scheduler, single test-owned OS-port API
  server, bounded `Runner.start(run_once=True)` — plus the additive
  `v3-store-setup` stage: the isolated V3 store initialized through the
  real V3 job/sidecar repositories at synthetic fixed UTC times, the
  typed request written inside the temporary root, and strict V3
  observations before/between/after the bounded cycles); one fresh V3
  reader child (no Prefect import; three namespace stubs; strict
  occurrence `get` twice plus the pure continuation projection;
  read-only V3 table counts; safe fields only); one shared scenario
  body reusing
  `_spawn_v3_05f_child` (gained only an additive default-preserving
  `result_mark` keyword), `_v3_05f_prepare_scenario_guard`,
  `_V3_05FCleanupProof`, `_remove_two_process_state_root`, the frozen
  05F Prefect reader, and every 05F guard/ownership/secret assertion,
  with the executor-interpreter `repo_opens == []` rule replaced — never
  weakened — by the exact V3 application-source allowlist; and the four
  Linux-only `@requires_prefect_poc` acceptance rows (success, controlled
  failure, replay with two bounded cycles in one owned tree,
  Prefect-unavailable fail-closed), each with its own temporary Prefect
  root and isolated V3 SQLite store, fresh read-only readers, and the
  guarded fresh V3 reader subprocess strictly reopening and verifying
  the isolated V3 state — identity/status/attempt/lease, the exact
  checkpoint prefix, the drsiik_/drsiop key shapes, and the Kernel
  continuation projection — while the parent compares the reader's
  safe serialized fields against fixed synthetic expectations.

Rows implemented exactly as the Required observations table: success
appends exactly the one sequence-1 `(prepare, intent)` row with the
projection `reconcile_or_prove_current_phase_effect` for `prepare` and
no semantic outcome (GREEN/secret/synthetic-claim-token forbidden on
every scenario surface, boolean-first assertions); controlled failure
and Prefect-unavailable leave the whole strictly decoded occurrence
digest-identical to the pre-call truth; replay consumes a second
materialized scheduled run to its own terminal COMPLETED while the V3
truth keeps exactly one checkpoint row with the same
checkpoint id/fingerprint observed between and after the two cycles.

Not done, by design: no CI change (the additive rows live in the module
already inside the frozen focused selection), no `pyproject.toml`
change, no production source change, and no validation run by the
implementer. Intended local Linux validation commands (for Codex):
`pytest -q -rs tests/test_v3_sidecar_prefect_poc.py -k "v3_06a"` for the
new static rows plus the four scenarios, then the unchanged
`focused-tests`, `v3-characterization`, and `full-suite` selections at
the exact head. Known implementer-flagged risks for that run: the
pinned `prefect.context.get_run_context()`/`TaskRunContext` probe names,
the pickle-digest equality between the child and parent strict reads of
the same frozen dataclasses, the replay row's second scheduler
materialization under the pinned MIN_RUNS/MAX_RUNS controls, and the
added wall-clock budget of two extra full scenario executions inside the
unchanged 15-minute focused job — each surfaces, if at all, as a fixed
stage label plus safe error class under the unchanged assertions, and
none may be resolved by weakening an assertion, a guard, or a timeout.

## Codex source-loading review (2026-11-02)

Codex reviewed the source-loading path before allowing a revision to
implementation. `trader/__init__.py` calls `_find_env_local()` and
`_parse_env_local()` during import and may open the repository `.env.local`;
that initializer is forbidden in every fixture child. The safe loading design
must register namespace-package stubs for all three package initializers
`trader`, `trader.application`, and `trader.persistence`, each with `__path__`
pinned to the exact repository source directory, before importing any of their
submodules. `trader.jobs` may use its existing package initializer: its source
contains only the pure job/sidecar contract re-exports.

The application must be imported by its exact module path
`trader.application.sidecar_intent_issuance`; the V3 store must be imported as
`CandidateStore` from the exact module `trader.persistence.store`, never from
the broad `trader.application` or `trader.persistence` facades. This still
executes the real existing application service and V3 store/repository code;
it does not substitute a fake service or repository. Codex source review
confirmed `CandidateStore.open` requires an explicit path, writes only the
caller-supplied V3 file, and checks that supplied path against the canonical
live-V2 path before opening. `live_db_path()` constructs the known path
lexically; that guard does not open or stat `data/trader.db`. The task's
temporary V3 path must be proven outside the checkout before this call.

The current first-pass fixture stubs only `trader`. Python would still execute
`trader.application.__init__` and `trader.persistence.__init__` when importing
their submodules; those facades import substantially broader Product Control,
Agent, and persistence surfaces than this selected boundary. This violates
the frozen narrow import scope even though it does not itself prove a V2 data
read. Codex therefore records a **required implementation correction**:
install all three namespace stubs; import `CandidateStore` from
`trader.persistence.store`; narrow the guarded source-open assertions to allow
only the direct application module, pure `trader.jobs` package, and the
transitive modules required by the explicit V3 store; explicitly reject all
three bypassed package initializer paths, `.env.local`, `data/`, and V2
`Storage`; and add static characterization proving these imports resolve to
the real source modules while no facade or dotenv initializer is imported.
No test or operational command has been run during this Codex source audit.

This path is accepted for a test-only slice because it imports the actual
application service and isolated V3 SQLite implementation while avoiding the
three side-effect/broad-facade initializers. If exact tests cannot prove that
the flow-run process used these stubs before the first such import and opened
only the temporary V3 database, stop; do not revert to a fake port or loosen
the file/process guard.

## Implementation revision record (2026-11-02, implementer — factual only;
no PASS claim, no validation result claimed, awaiting Codex review)

The required correction above is applied in place; no earlier file or edit
was reset. Factual record of the revised loading and its characterization:

- `tests/fixtures/v3_06a_typed_sidecar_port_fixture.py`:
  `_install_v3_06a_namespace_stubs()` now registers the three exact
  namespace-package stubs — `trader`, `trader.application`,
  `trader.persistence`, each `__path__` pinned only to its repository source
  directory, each marked with the `__v3_06a_namespace_stub__` sentinel, and
  each failing closed through the new fixed no-message
  `V3_06AForbiddenParentPackagePresent` blocker when a non-stub module is
  already registered under the name — before the first import of any of
  their submodules. `_invoke_application_service_once` imports the real
  service only from `trader.application.sidecar_intent_issuance`, the real
  `SidecarEvidenceRef` from the real pure `trader.jobs` package (its own
  initializer runs for real), and the real `CandidateStore` only from
  `trader.persistence.store`, after the new
  `_require_store_path_outside_checkout` proof resolves the requested
  temporary V3 path and rejects any path inside the repository checkout
  before the one store open.
- `tests/test_v3_06a_*` executor and V3 reader child programs: the same
  three-stub installer (identical class/spec/sentinel, self-contained per
  plain-string program), installed before each program's first
  `trader`-rooted import (including the executor's
  `_v3_setup_fixture`/`_v3_observe` `trader.jobs` imports), the same
  resolved-outside-checkout proof before every `CandidateStore.open`, and
  the store import switched to the exact `trader.persistence.store` module.
  Every 05F/05G guard, spawn/ownership path, stage allowlist, and V3-06A
  acceptance row is unchanged.
- Static characterization, revised and extended: the fixture test now
  proves the exact trader import set is exactly
  {`trader.jobs`, `trader.application.sidecar_intent_issuance`,
  `trader.persistence.store`} (no bare `trader` import, no facade import,
  textual bans on `from trader import` / `from trader.application import` /
  `from trader.persistence import`), the stub spec tuple names exactly the
  three forbidden initializers with the sentinel and the fail-closed raise,
  the stubs and the checkout proof precede the first trader import inside
  the one service-invocation function, and the single
  `CandidateStore.open` is fed only `request["v3_store_path"]`. The
  child-programs test proves both programs carry the same three-stub
  loader, the same exact import set
  {`trader.jobs`, `trader.persistence.store`}, and the same facade bans.
  A new pure test (`test_v3_06a_repo_open_allowlist_is_exact`)
  characterizes the runtime allowlist exactly.
- Runtime file-open allowlist (`_v3_06a_allowed_repo_open`), narrowed and
  aligned to the real transitive closure of `trader.persistence.store`:
  allowed are the real pure `trader.jobs` package; the `trader.persistence`
  subtree minus its initializer (the store module and its transitive
  repositories/codecs — including `agent_acceptance` → `agent_receipt` /
  `agent_publication` and `repository`/`legacy_import`); the `trader.agents`
  subtree (transitively required by
  `trader.persistence.agent_acceptance` → `trader.agents.gateway`, whose
  real package initializer is a pure contract/gateway facade); the
  `trader.domain` subtree (transitively required by
  `trader.persistence.repository`/`legacy_import` → the pure
  candidate-domain contracts); `trader/application/sidecar_intent_issuance.py`
  exactly; `trader/dbpaths.py`; and the one 06A fixture entrypoint.
  Refused outright: all three stub-bypassed package initializers
  (`trader/__init__.py`, `trader/application/__init__.py`,
  `trader/persistence/__init__.py`), `.env.local` anywhere in the
  repository, the repository `data/` tree, every file directly under
  `trader/` other than `dbpaths.py` (every V2 module, including V2
  `Storage`), every other application facade module and its bytecode, and
  every other repository file.
- Implementer-flagged residual (not a known defect, unresolved without an
  exact-head run): the transitive closure was enumerated by reading the
  import headers of `store.py`, `sidecar_repository.py`,
  `agent_acceptance.py`, `publication_repository.py`, `repository.py`,
  `legacy_import.py`, `job_repository.py`, the `trader.agents` package
  initializer and `backends` initializer, and `trader.dbpaths`; any
  not-yet-read closure module importing an unlisted repository subtree or
  a facade re-export would surface as the scenario's refused-path list or
  a class-only ImportError at the fixed `v3-store-setup` stage — a stop
  for exact correction, never a ground for widening the allowlist or
  weakening a guard.

Intended local Linux validation (unchanged, for Codex):
`pytest -q -rs tests/test_v3_sidecar_prefect_poc.py -k "v3_06a"`, then the
unchanged `focused-tests`, `v3-characterization`, and `full-suite`
selections at the exact head.

## Parent-facade-read correction record (2026-11-02, implementer —
implementation only; no PASS, review, or validation claim)

The remaining blocker is removed: the redundant parent-process
`from trader.persistence import CandidateStore` reopen
(`_v3_06a_parent_strict_occurrence`) is deleted from
`tests/test_v3_sidecar_prefect_poc.py`, together with the parent-side
decoder-assertion helper that consumed its result — that import would have
executed the broad `trader.persistence.__init__.py` facade in the test
process. The authoritative reopened-state evidence now comes solely from
the guarded fresh V3 reader subprocess (own process, three exact namespace
stubs, exact `trader.persistence.store` import, resolved-outside-checkout
proof, two identical strict `get` reads over unchanged read-only table
counts). Its safe payload was extended with the equality-relevant fields
the former parent read checked — the synthetic parent
identity/status/attempt/lease/input facts and, per checkpoint row, the
record semantics (occurrence/parent binding, authorized attempt,
occurrence time, predecessor pair, evidence refs) plus in-child
service-minted key-shape booleans computed against the real
`trader.application.sidecar_intent_issuance` prefix constants (the key
values themselves stay unexposed) — and the executor's own strict
observation reports the identical extended shape so the existing
executor/reader field-equality assertions are unchanged. The parent
compares the reader's serialized fields with the fixed expected synthetic
values (`_V3_06A_EXPECTED_V3_PARENT` and the frozen checkpoint/projection
literals); no V3-06A assertion, guard, process/ownership check, or
acceptance row was weakened, and no parent-process `trader.persistence`
import of any kind remains in the module's V3-06A section.

## Runtime-probe fail-closed correction record (2026-11-02, implementer —
implementation only; no PASS, review, or test-run claim)

Codex review finding applied in `tests/fixtures/
v3_06a_typed_sidecar_port_fixture.py`: `_require_prefect_runtime_available`
now wraps its one real runtime probe in a fail-closed branch —
`get_run_context()` is called inside `try`/`except Exception`, and any
probe error (the pinned runtime raises its own missing-context error,
whatever its exact exception name, when no run context is installed) is
converted to the one fixed no-message `V3_06APrefectRuntimeUnavailable`
blocker raised `from None`, so no Prefect exception or message can
propagate to any later rendering. The genuine `TaskRunContext` type check
on the probe's result is retained unchanged, as is the test-controlled
missing/unavailable marker branch and the `ImportError` branch. A static
characterization was added to
`test_v3_06a_fixture_module_boundary_is_frozen` proving the branch: the
one `get_run_context` call must sit inside a `try` whose handler raises
exactly the fixed blocker with suppressed chaining, and the
`TaskRunContext` `isinstance` check must remain. No existing guard,
assertion, or acceptance row was weakened; no test or operational command
was run.

## Runner-construction substage diagnostics and snapshot validation
evidence (2026-11-02, implementer — implementation-only diagnostics
change; no PASS, review, or validation claim)

Codex local Linux snapshot validation evidence (observed by Codex; not run
by the implementer): the three static V3-06A rows passed, and all four
Linux integration rows failed before any application-port invocation —
the executor child's retained payload stage was `runner-construction`
with exactly the fixed payload error class `RuntimeError` and nothing
else surfaced (no exception message, traceback, log, raw output, secret,
or synthetic claim token was exposed by any child surface, per the frozen
guards). No cause was inferred from that safe evidence.

Applied change (diagnostics only, no behavior change): the executor
child's existing `runner-construction` span — entered identically once
per bounded consumer cycle, before any Prefect runner-cycle work — now
carries three fixed, non-sensitive, mirrored substage labels advanced by
its own fixed code in pinned order:
`runner-construction-poller-instrumentation` (the pinned-module poller
lookup, marker wrapping, and the instrumentable-`run_once` fail-closed
check), `runner-construction-runner-class` (the delegating exit-stack
proxy and `_StageMarkedRunner` class definitions plus the pinned Runner
constructor call), and `runner-construction-temp-dir-containment` (the
boolean-only runner temp-dir-under-state-root assertion). Both stage
allowlists remain exact two-way mirrors — the three labels were added to
the child's `_STAGE_ALLOWLIST` and the parent's
`_V3_06A_PAYLOAD_STAGE_LABELS` in the same positions, so the existing
membership, exact-tuple-equality, retained-marker, and payload-guard
assertions are unchanged and still prove the mirror. The next exact-head
Linux run therefore localizes the failing sub-boundary by retained label
plus safe error class only; no assertion was weakened, no message
surface was added, and no runtime behavior of the executor changed. No
test or operational command was run by the implementer for this change.

## Runner-instance substage split and one-row rerun evidence (2026-11-02,
implementer — diagnostics-only change; no PASS, review, or validation
claim)

Codex one-row Linux rerun evidence after the three-substage split
(observed by Codex; not run by the implementer): the payload now safely
reports the retained stage `runner-construction-runner-class` with
exactly the fixed payload error class `RuntimeError`, and the prior
`runner-construction-poller-instrumentation` substage was passed through
before the failure. No exception message, traceback, log, raw output,
secret, or synthetic claim token was surfaced by any child surface (the
frozen `payload_stage`/`payload_error_class` sanitation and payload
guards held). No cause was inferred from that safe evidence beyond the
observed span: that stage then covered the nested delegating class
definitions, the pinned-module poller wrapping and its fail-closed
instrumentable-`run_once` check, and the `_StageMarkedRunner(...)`
constructor call.

Applied change (diagnostics only, no behavior change): one further
fixed, non-sensitive, mirrored substage label
`runner-construction-runner-instance` was added — entered by the
executor child's own fixed code immediately after the
`_StageMarkedRunner` class definition (and after the poller wrapping and
instrumentable-`run_once` check) and immediately before the
`runner = _StageMarkedRunner(...)` constructor call — while the existing
`runner-construction-runner-class` label still opens the class-definition
span and the `runner-construction-temp-dir-containment` label still
follows the constructor. Both exact stage tuples (the child's
`_STAGE_ALLOWLIST` and the parent's `_V3_06A_PAYLOAD_STAGE_LABELS`)
gained the label in the same position, so the unchanged membership,
exact-tuple-equality (two-way mirror), retained-marker, and payload-guard
assertions keep proving the mirror, and the V3-06A executor status
assertions (already passing their own `_V3_06A_PAYLOAD_STAGE_LABELS`
allowlist to the shared formatter) render the new label by name. The next
exact-head Linux run therefore distinguishes a failure in the
class-definition/instrumentation-check span from one in the pinned Runner
constructor call by retained label plus safe error class only; no
assertion was weakened, no message surface was added, and no runtime
behavior changed. No test or operational command was run by the
implementer for this change.

## Substage-order correction (2026-11-02, implementer — diagnostics-only
correction of the two records above; no PASS, review, or validation
claim)

Codex source review, before any further run, found the substage labels of
the two preceding records misordered in the executor child:
`runner-construction-poller-instrumentation` was entered BEFORE the
delegating class definitions, while the actual `pinned_poller_modules`
import/scan and the `if not poller_boundary_instrumented` fail-closed
RuntimeError check executed AFTER those definitions — inside the span the
retained label `runner-construction-runner-class` covered. Consequence,
stated explicitly: the one-row rerun evidence above (retained stage
`runner-construction-runner-class`, fixed error class `RuntimeError`) did
NOT prove a class-definition failure, and the earlier reading of that
evidence is withdrawn; no failure cause is known until the next safe
rerun. The poller-instrumentation substage likewise did not yet label the
actual scan/check, so "passed through" meant only that the early
lookup/definition statements under it executed.

Applied correction (diagnostics only, no behavior change): in the
executor child's `_consume_once`,
`_enter_stage("runner-construction-runner-class")` remains immediately
before the `_StageMarkedExitStack`/`_StageMarkedRunner` class
definitions; `_enter_stage("runner-construction-poller-instrumentation")`
now sits immediately before `pinned_poller_modules = [...]` so it labels
the actual pinned-module scan and the fail-closed instrumentable-
`run_once` check; `_enter_stage("runner-construction-runner-instance")`
remains immediately before `runner = _StageMarkedRunner(...)`; and the
`runner-construction-temp-dir-containment` label remains immediately
after the constructor. Both exact stage tuples (the child's
`_STAGE_ALLOWLIST` and the parent's `_V3_06A_PAYLOAD_STAGE_LABELS`) were
reordered to this same actual entry order — `runner-construction`,
`runner-construction-runner-class`,
`runner-construction-poller-instrumentation`,
`runner-construction-runner-instance`,
`runner-construction-temp-dir-containment` — and the unchanged
membership, exact-tuple-equality, retained-marker, and payload-guard
assertions keep proving the mirror. No message surface, guard, assertion,
or runtime behavior was weakened or changed; no test or operational
command was run by the implementer for this correction.

## Concise summary of the substage-order correction (2026-11-02,
documentation only)

The one-row rerun output `runner-construction-runner-class` did not prove
that class code failed: the poller import/scan/check
(`pinned_poller_modules` plus the `if not poller_boundary_instrumented`
RuntimeError check) was still inside that labelled span. The
`runner-construction-poller-instrumentation` marker had been placed
before the class definitions and was later overwritten by the
`runner-construction-runner-class` marker, so the retained label named
the last-entered substage, not the failing statement's true substage. The
marker is now moved immediately before the actual `pinned_poller_modules`
scan, and the child and parent stage tuples are reordered as execution
actually occurs: `runner-construction-runner-class`,
`runner-construction-poller-instrumentation`,
`runner-construction-runner-instance`,
`runner-construction-temp-dir-containment`. No underlying failure cause
is known until the next safe rerun; no PASS or validation claim is made
here.

## Poller-check marker split and corrected-marker rerun evidence
(2026-11-02, implementer — diagnostics-only change; no PASS, review, or
validation claim)

After correcting the poller marker order, a one-row Linux rerun (observed
by Codex; not run by the implementer) safely reported the retained stage
`runner-construction-poller-instrumentation` with exactly the fixed
payload error class `RuntimeError`; no exception message, traceback, log,
raw output, secret, or synthetic claim token was surfaced by any child
surface. That span still contained BOTH the poller import/scan
(`pinned_poller_modules` and the wrapping loop) AND the explicit
`if not poller_boundary_instrumented` fail-closed RuntimeError check, so
the failing statement — and therefore the underlying cause — remains
unknown.

Applied change (diagnostics only, no behavior change): one further fixed,
non-sensitive, mirrored stage label `runner-construction-poller-check`
was added, entered by the executor child's own fixed code immediately
before the `if not poller_boundary_instrumented:` check (after the
scan/wrapping loop), so the next safe rerun distinguishes an import/wrap
error inside `runner-construction-poller-instrumentation` from the
no-instrumentable-`run_once` check. The child `_STAGE_ALLOWLIST` and the
parent `_V3_06A_PAYLOAD_STAGE_LABELS` were updated in the exact execution
order of the `runner-construction` span — `runner-construction`,
`runner-construction-runner-class`,
`runner-construction-poller-instrumentation`,
`runner-construction-poller-check`,
`runner-construction-runner-instance`,
`runner-construction-temp-dir-containment` — and the unchanged
membership, exact-tuple-equality (two-way mirror), retained-marker, and
payload-guard assertions keep proving the mirror. No message surface was
added, no guard or assertion was weakened, and no runtime behavior
changed. No test or operational command was run by the implementer for
this change; no PASS or resolution claim is made.

## Shared child-status stage-allowlist correction record (2026-11-02,
implementer — implementation only; no PASS, review, or validation
claim)

Codex local Linux one-row rerun evidence (observed by Codex; not run by
the implementer): after the substage-diagnostics change above, a one-row
V3-06A integration rerun failed with its safe parent-side child status
rendering exactly `payload_stage=unknown` and
`payload_error_class=RuntimeError` — no additive runner-construction
substage label rendered by name, so the safe evidence still did not
localize the failing sub-boundary. Codex identified the cause on the
parent side: the shared `_v3_05f_child_status` failure-status formatter
sanitized the payload stage against only the frozen
`_V3_05F_PAYLOAD_STAGE_LABELS` tuple, so every additive V3-06A stage
label — `v3-store-setup` and the three runner-construction substage
labels included — rendered as the fixed `unknown` token even though the
executor child's own stage allowlist mirrors the exact 06A tuple.

Applied change: the shared formatter now accepts an optional explicit
`allowed_stages` sanitation allowlist whose default remains exactly the
frozen 05F tuple — every 05F/05G caller keeps byte-identical status
lines and the frozen 05F tuple is not extended — while the V3-06A
scenario body's executor-child status calls pass the exact mirrored
`_V3_06A_PAYLOAD_STAGE_LABELS` tuple, so the 06A executor's own fixed
labels (including `runner-construction-poller-instrumentation`) render
by name; any stage outside whichever tuple a call supplies still
renders as the fixed `unknown` token. One pure test
(`test_v3_06a_shared_child_status_stage_allowlist_is_selectable`)
characterizes the three behaviors: a known 05F stage renders by name
under the default, the fixed substage renders by name under
`allowed_stages=_V3_06A_PAYLOAD_STAGE_LABELS`, and an arbitrary stage
string renders as `unknown`.

No PASS, review, or validation result is claimed, the underlying
integration failure is not claimed resolved or further diagnosed beyond
the safe evidence above, and no test or operational command was run by
the implementer for this change.

## Scheduled-row-observation substage split and poller-flag comment
fix (2026-11-02, implementer — diagnostics-only change; no PASS,
review, or validation claim)

Codex isolated run evidence (observed by Codex; not run by the
implementer): 7 passed, 1 failed — the replay row failed with its
retained payload stage `scheduled-row-observation` and the fixed
error class `AssertionError` only. That one coarse label still
covered four distinct assertion-bearing sub-boundaries (the
scheduled-counts collection, its exact expected-mapping check, the
successor-window count equality, and the latest flow_run row read
with its cycle-zero verification), so the safe evidence localized
the replay failure only to `scheduled-row-observation`, not to an
assertion. No cause was inferred from that safe evidence, and no
runtime fix was attempted or guessed.

Poller flag fix (comment-only): the two-line inline comment at the
class-attribute `poller_boundary_instrumented = True` assignment in
the V3-06A executor child was replaced with one short comment; the
flag logic, the fail-closed instrumentable-`run_once` check, and
every guard are unchanged.

Applied change (diagnostics only, no behavior change): the executor
child's `scheduled-row-observation` span — entered once per bounded
cycle immediately after `_materialize_once` — now carries four
fixed, non-sensitive, mirrored substage labels advanced by its own
fixed code in actual entry order:
`scheduled-row-observation-counts` (the `scheduled_counts`
collection), `scheduled-row-observation-expected-mapping` (the
exact expected-mapping assertion and its `counts_after_scheduler`
payload field), `scheduled-row-observation-successor-window` (the
`counts_after_successor_window` equality assertion), and
`scheduled-row-observation-latest-flow-run` (the read-only latest
flow_run row read and its cycle-zero verification). The coarse
`scheduled-row-observation` label remains the span opener, exactly
as `runner-construction` opens its five-substage span. Both exact
stage tuples (the child's `_STAGE_ALLOWLIST` and the parent's
`_V3_06A_PAYLOAD_STAGE_LABELS`) gained the four labels in the same
positions immediately after the coarse label, so the unchanged
membership, exact-tuple-equality (two-way mirror), retained-marker,
and payload-guard assertions keep proving the mirror. One static
characterization (`test_v3_06a_child_program_literals_stay_honest`)
was updated to prove the substage mirror explicitly: the four
substage labels must occupy the four tuple slots immediately after
the coarse label in both mirrored tuples, and the child's one
`_enter_stage` call per substage must appear in that same order.
The next exact-head Linux run therefore localizes the replay row's
AssertionError to one fixed sub-boundary by retained label plus safe
error class only; no assertion was weakened, no message surface was
added, and no runtime behavior changed. No full validation was run,
no test or operational command was run by the implementer, and no
Codex review PASS is claimed.

## Expected-mapping count-key split (2026-11-02, implementer —
diagnostics-only change; no PASS, review, or validation claim)

Codex validation after the scheduled-row substage split (observed by
Codex; not run by the implementer) localized the replay row's sole
failure — 7 passed, 1 failed, fixed error class `AssertionError` —
further, to the `scheduled-row-observation-expected-mapping` substage.
That safe evidence names the failing assertion's span but not a count
key: the substage held one aggregate `scheduled_counts == {...}`
mapping equality, so no cause beyond that assertion is known or
inferred.

Applied change (diagnostics only, no behavior change): inside the
existing `scheduled-row-observation-expected-mapping` substage, the
aggregate mapping assertion is replaced by five explicit per-key
equality checks in the fixed order flow, flow_run, task_run,
deployment, deployment_schedule — the expected mapping itself (same
keys and expected values) is preserved, and no actual or expected
value is serialized or printed by any check (the former aggregate
form's assert message naming the observed mapping is dropped).
Immediately before each check the child enters one new fixed,
non-sensitive, mirrored stage label naming only that key:
`scheduled-row-count-check-flow`,
`scheduled-row-count-check-flow-run`,
`scheduled-row-count-check-task-run`,
`scheduled-row-count-check-deployment`, and
`scheduled-row-count-check-deployment-schedule`. Both exact stage
tuples (the child's `_STAGE_ALLOWLIST` and the parent's
`_V3_06A_PAYLOAD_STAGE_LABELS`) gained the five labels in the same
positions immediately after
`scheduled-row-observation-expected-mapping`, and the existing static
mirror characterization (`test_v3_06a_child_program_literals_stay_honest`)
was updated to assert the now-nine scheduled-row span labels' order —
tuple slots after the coarse label and the child's `_enter_stage`
call order. This refinement only identifies the failing count key; it
diagnoses and fixes nothing. No test or operational command was run
by the implementer for this change, and no Codex review PASS is
claimed.

## Replay-row schedule-cadence fix (2026-11-02, implementer —
implementation only; no PASS, review, or test-run claim)

Codex validation after the count-key split (observed by Codex; not run
by the implementer) repeatedly localized the replay row's sole failing
expected count key to `flow_run`, at the
`scheduled-row-count-check-flow-run` substage: the replay row expects
the second one-shot scheduler materialization to append the
deployment's second flow_run row, and the fixture's one-minute
`CronSchedule` did not do so within the observed bounded run. No other
count key, assertion, or scenario surface failed.

Applied change (test-fixture cadence only; no production change): the
V3-06A executor child's one `DeploymentSchedule` — and only that test
schedule; the 05F fixture's own cron schedule is untouched — now
carries `IntervalSchedule(interval=timedelta(seconds=10),
anchor_date=datetime.now(UTC) + timedelta(seconds=15))`, imported from
the same `prefect.server.schemas.schedules` module using the child's
already-imported `datetime`/`timedelta`/`UTC` names. The anchor is
computed once at the `db-fixture-setup` stage, so the first scheduled
occurrence falls due 15 s after fixture setup and every subsequent
occurrence 10 s later: the second occurrence is already due inside the
replay row's second bounded materialization cycle, while the first
scheduled time still lands strictly between the cycle-zero snapshot
and its unchanged 120 s bound (occurrences are anchor + k·10 s, each
within 10 s of the scheduler pass).

Unchanged, exactly as specified: the expected first scheduled-time
check `snapshot < scheduled <= snapshot + 120 s`; the pinned scheduler
MIN_RUNS/MAX_RUNS of 1 and the PT5M scheduled-time horizon; every
expected row count (per-cycle and after-runner flow/flow_run/task_run/
deployment/deployment_schedule); the two distinct bounded runner
cycles with their distinct queued keys; exactly one typed
application-port call per scheduled run; and every safety guard (stage
allowlists, secret/synthetic-claim-token sanitation, ownership,
network, and process cleanup).

The static literals characterization
(`test_v3_06a_child_program_literals_stay_honest`) was updated to stay
honest with the new cadence: the pinned `_V3_06A_CRON` literal is
replaced by the two parent-side cadence constants pinned as their exact
child-source expressions
(`_V3_06A_SCHEDULE_INTERVAL_SECONDS = 10` → `timedelta(seconds=10)`,
`_V3_06A_SCHEDULE_ANCHOR_OFFSET_SECONDS = 15` →
`timedelta(seconds=15)`); `_V3_06A_TIMEZONE` remains pinned through the
child's UTC-aware anchor arithmetic (`datetime.now(UTC)`). The only
file changed is `tests/test_v3_sidecar_prefect_poc.py`. No test or
operational command was run by the implementer for this change, and no
Codex review PASS is claimed.

## Per-cycle count-label diagnostics (2026-11-02, implementer —
diagnostics-only change; no PASS, review, or test-run claim)

A Codex rerun after the 10-second IntervalSchedule change still failed
at the flow_run count-key stage (`scheduled-row-count-check-flow-run`).
The two additive labels `scheduled-row-count-cycle-zero` and
`scheduled-row-count-cycle-one` — entered once per bounded cycle through
one fixed tuple indexed by `cycle`, immediately before the five per-key
count checks, mirrored in both exact stage tuples — were diagnostic
only and changed no schedule, count, guard, or assertion, but they were
overwritten: the per-key count-check labels entered after them replaced
the retained stage, so the failing flow_run assertion's retained label
carried no cycle identity.

Applied correction (diagnostics only, no behavior change): the
overwritten standalone cycle markers and the standalone
`scheduled-row-count-check-flow-run` per-key label are removed and
replaced by two flow_run-specific labels
`scheduled-row-count-check-flow-run-cycle-zero` and
`scheduled-row-count-check-flow-run-cycle-one`, selected through the
same fixed cycle-indexed tuple immediately before the flow_run count
equality assert, so this fix attaches the cycle identity to the failing
field and the retained label names both the flow_run count key and the
bounded cycle. Both exact stage tuples (the child's `_STAGE_ALLOWLIST`
and the parent's `_V3_06A_PAYLOAD_STAGE_LABELS`) drop
`scheduled-row-count-check-flow-run` and gain the two replacement
labels in that matching position, and the static mirror/
source-fragment characterization
(`test_v3_06a_child_program_literals_stay_honest`) is updated to pin
the reordered ten-label span, the two flow_run cycle labels' tuple
position between the flow and task-run per-key labels, and the exact
new child source fragment. No schedule, count, assertion, guard, or
runtime behavior changed. No implementer test was run and
no Codex review PASS is claimed.

## Cycle-one below/above relation diagnostics (2026-11-02,
implementer — diagnostics-only change; no PASS, review, or test-run
claim)

Codex rerun evidence after the per-cycle label fix (observed by
Codex; not run by the implementer): the replay row's sole failure
retained exactly the fixed stage
`scheduled-row-count-check-flow-run-cycle-one` with the fixed error
class `AssertionError` and nothing else surfaced, so the failing
assertion is specifically the cycle-one flow_run count equality —
cycle one is now the confirmed failing boundary — and no other count
key, substage, scenario row, or safe surface failed. No cause beyond
that equality is known or inferred from that safe evidence, and no
runtime fix was attempted or guessed.

Applied change (diagnostics only, no behavior change): immediately
before that unchanged equality assert, the executor child's fixed
code compares the synthetic flow_run count to its unchanged expected
value only to choose the retained label — a count below the expected
value enters the new fixed label
`scheduled-row-count-cycle-one-below-expected`, a count above it
enters `scheduled-row-count-cycle-one-above-expected`, and an equal
count enters neither label, keeping the existing
`scheduled-row-count-check-flow-run-cycle-one` label as the retained
stage. No number is included or serialized anywhere: the two new
labels carry only the relation, the selection adds no payload field
and no assert message, and the schedule, every expected row count,
every guard, and every assertion are unchanged. Both exact stage
tuples (the child's `_STAGE_ALLOWLIST` and the parent's
`_V3_06A_PAYLOAD_STAGE_LABELS`) gained the two labels in the same
position — between the cycle-one flow_run count-check label and the
task-run per-key label, their actual entry order — and the static
mirror/source-fragment characterization
(`test_v3_06a_child_program_literals_stay_honest`) is updated to pin
the now-twelve-label span order, the two relation labels' tuple
position, and the exact new child source fragment ending in the
unchanged equality assert. The next exact-head Linux run therefore
exposes only the below/above relation of the cycle-one synthetic
flow_run count to its expected value, by retained label plus safe
error class only; no assertion was weakened, no message surface was
added, and no runtime behavior changed. No implementer test or
operational command was run for this change, and no Codex review
PASS is claimed.

## Replay-row cycle-key guard, corrected record (2026-11-03, implementer —
implementation only; no PASS, review, or test-run claim)

This section's earlier text claimed the default Docket key was the root
cause of the replay row's confirmed cycle-one boundary and that explicit
distinct keys resolve it; that claim is corrected here as false, and the
proposed mechanism itself is now disproven: pinned Docket source shows
``Docket.add`` with ``key=None`` mints a fresh uuid7 key for each added
execution, so the V3-06A executor child's two default-key enqueues of
the raw ``schedule_deployments`` function were two genuinely distinct
keys and the already-known-key no-op could never apply to them (the
Codex isolated evidence in the root-cause record below observed both
keys distinct and both dispositions scheduled). The earlier reading
that the below/above relation diagnostics were "thereby explained" by
that known mechanism is withdrawn, and the explicit keys this section
added are removed by the verified root-cause record below. The prior
raw test evidence stands unchanged as observation only: the Codex
isolated runs observed the cycle-one
flow_run count below its expected value (retained stage
``scheduled-row-count-check-flow-run-cycle-one``; no number was ever
surfaced).

Codex reran the exact replay row after the explicit distinct keys and
the 10-second ``IntervalSchedule`` (15 s anchor offset) were both in
place (observed by Codex; not run by the implementer): it still failed,
retaining exactly the fixed payload stage
``scheduled-row-count-cycle-one-below-expected`` with the fixed error
class ``AssertionError`` and nothing else surfaced. The explicit
distinct keys therefore did not resolve the missing cycle-one flow_run;
the root cause remains undiagnosed, and no runtime or schedule fix is
confirmed — neither the default-key no-op nor the cadence is
established as the blocker.

Applied change at the time — now superseded and removed by the
verified root-cause record below (``tests/test_v3_sidecar_prefect_poc.py``
only): in
``_materialize_once(cycle)``, the exact raw ``schedule_deployments``
function remains the only registered task, one enqueue and one
``run_at_most`` Worker still run per cycle, and every count, time
bound, stage guard, and safety assertion is unchanged, but the one
enqueue now calls ``docket.add(schedule_deployments,
key=schedule_cycle_keys[cycle])`` with the fixed two-string tuple
``("v3-06a-schedule-cycle-0", "v3-06a-schedule-cycle-1")`` defined
immediately before the call, so each bounded cycle's invocation is
guaranteed a real distinct enqueue. The 10-second ``IntervalSchedule``
(15 s anchor offset) is preserved unchanged and is likewise unconfirmed
as a fix. The parent scenario adds one fixed assertion for ``cycles >
1`` that the two queued keys differ — no arbitrary key/value output
(the assert carries no values; the two payload key fields now hold only
the two fixed test-owned strings). The static characterization
(``test_v3_06a_child_program_literals_stay_honest``) pins the fixed
cycle-key tuple and the exact ``Docket.add`` call verbatim, plus the
two key literals through the new parent-side
``_V3_06A_SCHEDULE_CYCLE_KEYS`` constant.

No implementer test or operational command was run for this change,
this section's own earlier root-cause and resolution claim is corrected
in place while no earlier record is rewritten, and no Codex review PASS
is claimed.

## Replay-row verified root cause — pinned Runner shutdown pause — and
diagnostics consolidation (2026-11-03, implementer — implementation
only; no PASS, no test-run claim)

Codex isolated-run evidence (observed by Codex in an isolated
temporary SQLite run; not run by the implementer): immediately before
the replay row's cycle-one materialization, the Prefect store held
exactly flow_run=1 and task_run=1, that flow_run's state_type was
COMPLETED, the synthetic deployment's ``paused`` flag was 1 (paused),
and its one schedule was still active; both bounded cycles' Docket
enqueues carried distinct keys with disposition scheduled, and both
one-shot Workers completed. Nothing about the enqueues was wrong.

Verified pinned Prefect 3.8.8 source contract (read by Codex):
``Runner.__init__`` defaults ``pause_on_shutdown=True``;
``Runner.__aexit__`` calls ``_pause_schedules`` when that flag is
true; ``_pause_schedules`` pauses every registered deployment ID; and
the scheduler's ``_get_select_deployments_to_schedule_query`` filters
``deployment.paused.is_not(True)``. Root cause, therefore: the
cycle-zero ``Runner`` shutdown paused the one synthetic deployment
this test intentionally shares across its bounded scheduler cycles,
and the cycle-one scheduler correctly created no flow_run row. Both
earlier hypotheses are thereby false and stand withdrawn: the default
Docket key no-op (pinned Docket mints a fresh uuid7 key per ``add``
when none is supplied, so both default-key enqueues were already
distinct) and the one-minute cron cadence (every next occurrence of
the one-minute cron lies inside the pinned PT5M scheduler horizon,
so the cycle-one pass over an unpaused deployment would have
materialized the next row).

Applied fix and cleanup (``tests/test_v3_sidecar_prefect_poc.py``
only):

- The V3-06A ``_StageMarkedRunner`` construction now passes
  ``pause_on_shutdown=False``, with the intentional single-deployment
  reuse across bounded scheduler cycles documented at the
  construction; the cycle loop adds one minimal read-only child
  assertion immediately before the cycle-one materialization proving
  the synthetic deployment remains unpaused (``select paused from
  deployment``; bare falsy check, no value surfaced).
- The unsuccessful 10 s ``IntervalSchedule`` (15 s anchor offset) is
  reverted to the original deterministic-in-scope
  ``CronSchedule(cron="* * * * *", timezone="UTC", day_or=True)``;
  the interval/anchor constants, the anchor computation, and their
  static pins are removed. The first scheduled time remains bounded
  by the unchanged 120 s materialization check; the max scheduler
  horizon stays PT5M.
- The false default-key no-op claim is removed from the code comments
  and this ADR; the explicit ``schedule_cycle_keys`` overrides and
  the parent key-inequality assertion/constants are removed. The
  plain ``docket.add(schedule_deployments)`` raw-function path and
  the queued-key presence checks are preserved.
- The temporary diagnostics are consolidated: every added
  scheduled-row substage, per-key, cycle, and below/above label and
  its parent/child allowlist/static-pinning machinery is removed; the
  span is again one coarse ``scheduled-row-observation`` stage with a
  single exact expected-count assertion (bare, no observed values).
  The runner-construction substages, the context-entry
  instrumentation, and the ``StageMarkedRunner`` exit-stack/milestone
  machinery are collapsed to the minimal subclass (only the
  conditional ``run_once`` override) needed for bounded execution,
  retaining only the coarse ``runner-construction`` label and the
  ``runner-poller-run-once`` marker proving the pinned poller
  boundary. The now-obsolete parent/child static characterization
  fragments/constants are removed accordingly. The real application
  port, the isolated DB, and every network/process/credential/
  source-loading guard are unchanged.

No implementation test or operational command was run by the
implementer for this change, and no Codex review PASS is claimed. The
four scenario rows — the replay row included — remain unvalidated
until the exact-head Linux run and Codex review.

## Codex review and isolated Linux validation record (2026-11-03)

Codex independently reviewed the exact implementation diff and the
replay-row fix. The failure was caused by Prefect 3.8.8's pinned
``Runner`` default ``pause_on_shutdown=True``: cycle-zero runner
shutdown paused the shared synthetic deployment, and the scheduler
correctly excluded that deployment during cycle one. The isolated
cycle evidence and pinned-source contract are recorded above. The
fixture now opts out of shutdown pausing for its intentionally reused
single deployment, asserts the deployment remains unpaused immediately
before cycle one, and retains the original one-minute UTC cron. The
failed interval/key experiments and temporary fine-grained diagnostics
were removed from the executable test path. Codex found no further
implementation change required in the reviewed local diff.

Codex ran the Linux validation in a disposable ``/tmp`` repository
snapshot, with the fixture-only Prefect packages in an external
temporary environment. The snapshot omitted ``data/`` and
``.env.local``; all pytest database overrides remained test-scoped.
Results:

- Replay row: ``1 passed`` (the cycle-one replay completes).
- All V3-06A rows: ``8 passed``.
- Frozen V3-05G restart regression: ``1 passed``.
- CI ``v3-characterization`` selection: ``55 passed``.
- CI ``focused-tests`` selection: ``543 passed``.
- CI ``full-suite`` selection: ``9210 passed, 50 skipped`` in
  ``34:04``, within its existing 40-minute limit.

The full suite ran from the isolated snapshot root with a temporary
local Git repository (required by existing provenance/ignore tests)
and a temporary Linux Node runtime (required by existing dashboard
asset tests). Neither the managed worktree's Git metadata nor its
runtime data was used or modified. No Agent/orchestration behavior
changed, so no Agent smoke was applicable. This record describes local
Linux execution of the exact three CI selections; the GitHub checks
for a pushed PR head remain required before the final Codex review PASS
and any merge.

## Replay crash exit-code diagnostics (2026-11-03)

The previous pushed head ``1b6c4f2`` (workflow run ``41587028316``)
failed the ``focused-tests`` selection on the replay row
``test_v3_06a_typed_sidecar_port_replay_returns_the_exact_existing_intent``.
The child-safe diagnostic counts were flow=1, flow_run=2, task_run=1,
deployment=1, deployment_schedule=1; flow-run states were COMPLETED and
CRASHED, task-run states COMPLETED. The second flow run therefore
crashed before its task run was created. The non-zero process exit code
was not yet captured, so the crash root cause remains unknown.

The current uncommitted diagnostics-only test change reads only bounded
``flow_run_state.message`` values on the isolated read-only DB
connection, exact-matches the pinned Prefect 3.8.8 non-zero process
exit message format, and emits only a closed-set crash category plus at
most three bounded integer exit codes. No raw state message, logs,
traceback, exception repr, path, argv, or credentials are surfaced. No
production or V3-05F behavior changed.

Codex local validation: the two pure diagnostic/parser tests passed
(``2 passed, 65 deselected``, Windows Python 3.14), and the replay row
passed once (``1 passed, 66 deselected``, 104.80s) under Linux numeric
UID/GID 999/989 with an isolated temporary environment and database.
That run did not reproduce the crash, so no exit code was observed
locally; the single local pass is not evidence that the CI failure is
fixed.

This is diagnostic instrumentation only: the root cause and fix remain
pending, the exact-head GitHub checks remain required, and no review
PASS or merge is claimed.

Follow-up Codex local validation: all V3-06A rows were subsequently run
under Linux numeric UID/GID 999/989 with a temporary ``HOME``,
``TMPDIR``, and ``AUTO_POLYMARKET_DB_PATH``. The selection reported
``10 passed, 57 deselected`` in ``309.96s``, and the replay row passed
within that selection. The run did not reproduce the CI crash; no
non-zero process exit code was observed. This is local validation only:
it does not replace the exact-head GitHub checks and does not resolve
the crash root cause.

## Replay generic-OS errno-class diagnostics (2026-11-16)

Codex review of the fixed evidence pushed at head ``322ef8f`` confirmed
both replay cycles reached every fixture stage marker through
``port_success_return`` and that the second replay engine child's
bootstrap block was ``[python_start, engine_main_enter, engine_error_os, engine_main_exception]``:
the generic OS-error category fired at the engine-error position and
the engine main ended in the exception outcome. The CI full-suite and
v3-characterization selections passed; the focused-tests selection
still fails. The replay crash root cause and fix therefore remain
unconfirmed.

The current uncommitted test-only change splits the generic
``engine_error_os`` category into six closed generic-OS labels at the
same marker position — ``engine_error_os_permission``,
``engine_error_os_missing_path``, ``engine_error_os_network``,
``engine_error_os_resource``, ``engine_error_os_other``, and
``engine_error_os_unavailable`` — with the marker-list bound
unchanged (two child blocks of at most four markers) and the trace
read limit recomputed from the longest fixed label. The isolated
sitecustomize probe is authorized, for this test-only reader alone,
to inspect the ``OSError`` ``errno`` integer — and nothing else about
the exception — solely after only the generic OSError family matched,
solely when the value is a built-in int, and solely to compare it
against the closed errno-class table selecting one of those six fixed
labels. The raw numeric errno and all dynamic exception content —
exception name, message, arguments, traceback, path, request/env
values, and raw child output — remain forbidden, and the existing
replay-only scope, best-effort marker writes, guard-first chain-load,
and raw-output privacy behavior are unchanged. Which closed label the
second child will emit on the next exact-head CI run is not yet
known; this entry records the authorization and the prior CI marker
evidence only. No production or V3-05F behavior changed, and no
review PASS or merge is claimed.

## Replay generic-OS type-only subclass diagnostics (2026-11-16)

The errno-class split recorded in the previous section is superseded
at the same marker position by a narrower type-only classification.
The replay crash root cause and fix remain unresolved and
unconfirmed.

Authorization and exact fixed classification behavior (test-only,
replay-only, diagnostics-only): after the probe's fixed
exception-family table matched the built-in OSError family for the
first qualifying ``prefect.engine`` record — and therefore after the
four dedicated subclass rows (``FileNotFoundError``,
``PermissionError``, ``ConnectionError``, ``TimeoutError``) did not
match the record's exception type — the classifier compares the
exception value solely through ``isinstance`` against one closed
allowlist of built-in OSError subclasses:
``BlockingIOError`` selects the fixed ``engine_error_os_resource``
label and ``NotADirectoryError`` selects the fixed
``engine_error_os_missing_path`` label. Every unlisted subclass,
every bare OSError value, and every value that is not an allowlisted
instance maps to the existing fixed ``engine_error_os_other``
label. All labels remain fixed literals — never constructed
dynamically — and because no new label was added, the closed label
set, both mirrored validator tuples, the marker-list bound, and the
trace read limit are unchanged. The ``engine_error_os_permission``,
``engine_error_os_network``, and ``engine_error_os_unavailable``
labels are retained in the closed vocabulary but are no longer
selected by the type-only classifier: the matching exception
families are classified earlier under their own fixed labels — the
dedicated ``PermissionError`` and ``ConnectionError`` rows that run
before the generic ``OSError`` row emit ``engine_error_permission``
and ``engine_error_connection``, not these generic-OS labels — and
no allowlisted subclass selects the unavailable label, so the
type-only read never selects any of the three here.

Privacy boundary, narrowed: the probe no longer reads the exception
value at any attribute — the ``OSError`` ``errno`` inspection
authorized in the previous section is removed together with the
probe's ``errno`` import, so that authorization is not exercised by
the current probe — and never reads or emits exception text,
arguments, traceback, filename/path, request/env values, class
names, or raw child output. No reader API, production code, or
behavior outside the replay-only process-bootstrap probe changed,
and the replay-only scope, best-effort marker writes, guard-first
chain-load, and raw-output privacy behavior are unchanged.

Which closed label the second engine child will emit on the next
exact-head CI run is not yet known; this entry records the
authorization and the exact fixed behavior only. No implementer test
or operational command was run, and no review PASS or merge is
claimed.

## Replay generic-OS subclass diagnostics widening (2026-11-16)

The type-only allowlist recorded in the previous section is widened
by three built-in OSError subclasses at the same marker position.
The replay crash root cause and fix remain unresolved and
unconfirmed.

Latest safe CI markers: on head ``7f9f99a``, newer than the
``322ef8f`` evidence recorded above, CI run ``43826140433`` had the
full-suite and v3-characterization selections succeed while the
focused-tests selection failed, and the focused-only rerun also
failed. Both failed focused attempts showed the stage markers
``[module_import, flow_entry, task_entry, port_method_entry,
port_success_return]`` twice and the validated replay process marker
list ``[python_start, engine_main_enter, engine_error_none,
engine_main_return, python_start, engine_main_enter,
engine_error_os_other, engine_main_exception]`` — the first child
block ends at ``engine_error_none``/``engine_main_return`` and the
second at ``engine_error_os_other``/``engine_main_exception``. This
shows the new classifier still falls through to the fixed
``engine_error_os_other`` label, but the precise exception type and
root cause are not known, and the current widening has not yet been
run in CI.

Exact fixed mappings (test-only, replay-only, diagnostics-only):
the closed isinstance allowlist now maps ``BlockingIOError`` and
``InterruptedError`` to the fixed ``engine_error_os_resource``
label, ``NotADirectoryError`` to the fixed
``engine_error_os_missing_path`` label, and ``ChildProcessError``
and ``ProcessLookupError`` to the new fixed
``engine_error_os_process`` label; every unlisted subclass, every
bare OSError value, and every value that is not an allowlisted
instance still maps to the fixed ``engine_error_os_other`` label.
The new ``engine_error_os_process`` literal joins both mirrored
validator tuples, raising the closed exception-family category
count from fourteen to fifteen. The marker-list bound is unchanged
(two child blocks of at most four markers), and the trace read
limit remains derived from the longest fixed label, which is
unchanged.

The privacy boundary is unchanged: the probe reads no exception
attribute at all — errno included — and never reads or emits
exception text, arguments, traceback, filename/path, request/env
values, class names, or raw child output. No reader API,
production code, or behavior outside the replay-only
process-bootstrap probe changed, and no implementer test or
operational command was run; no review PASS or merge is claimed.

## Replay generic-OS errno-only fall-through diagnostics (2026-11-16)

The type-only privacy boundary recorded in the previous two
sections — the probe reading no exception attribute at all, errno
included — is superseded by a newly authorized, narrower-in-scope
errno-only read. The closed isinstance allowlist itself and every
earlier fixed exception-family mapping are preserved unchanged; the
errno read extends only their fall-through. The replay crash root
cause and fix remain unresolved and unconfirmed.

Latest safe CI evidence (head ``79d725b``): the focused-only rerun
job ``133307712803`` failed, and both of its sanitized
process-marker lists showed the same two child blocks — the first
child ending at ``engine_error_none``/``engine_main_return`` and
the second child ending at ``engine_error_os_other``/
``engine_main_exception``. The second replay engine child therefore
still falls through the closed isinstance allowlist to the generic
other label; the precise exception type, errno, and root cause are
not known, and no root cause is claimed until a more specific safe
marker or other evidence confirms it.

Exact fixed behavior (test-only, replay-only, diagnostics-only):
after the probe's fixed exception-family matcher selected the
generic OSError handler and the preserved closed isinstance
allowlist did not match, the classifier first requires
``isinstance(exc_info[1], OSError)``. The record gate validates the
``exc_info`` tuple shape alone — three slots with a class in the
type slot — so the type-slot match that selected the OSError family
never proves the value slot holds an OSError; this classifier-side
gate supplies that proof, and a value that fails it returns the
fixed ``engine_error_os_other`` label with no exception attribute
read at all. Only a value that passes has exactly one exception
attribute read — ``exc_info[1].errno``, solely through ``getattr``
— solely when ``type(value) is int``, and compares that integer
solely against a closed table of errno constants, each row a fixed
literal label from the six already-closed generic-OS labels:
``EACCES`` and ``EPERM`` map to ``engine_error_os_permission``;
``ENOENT`` and ``ENOTDIR`` to ``engine_error_os_missing_path``;
``ECONNRESET``, ``ECONNABORTED``, ``ECONNREFUSED``,
``EHOSTUNREACH``, ``ENETUNREACH``, and ``ETIMEDOUT`` to
``engine_error_os_network``; ``EAGAIN``, ``EWOULDBLOCK``,
``EINTR``, ``EMFILE``, ``ENFILE``, ``ENOMEM``, and ``ENOSPC`` to
``engine_error_os_resource``; and ``EIO``, ``EBUSY``, and
``ENODEV`` to ``engine_error_os_unavailable``. A value that is
not an OSError instance, a missing errno, a boolean, any custom
non-int, an unreadable attribute, and every unmapped errno map to
the existing fixed ``engine_error_os_other`` label — the
non-instance case without any attribute read. Optional
platform errno constants are guarded through
``getattr`` so a constant missing on the running platform simply
stays unmapped, and no label is ever constructed dynamically; the
probe regains only the ``errno`` module import needed to build this
table at load.

Privacy boundary: because no new label was added, both mirrored
validator tuples (fifteen closed exception-family categories plus
the fixed none category), the marker-list bound (two child blocks
of at most four markers), and the derived trace read limit are
unchanged. The probe never emits, formats, hashes, or logs the raw
errno integer or any exception class name, exception text,
arguments, traceback, filename/path, request/env value, or raw
child output; the errno integer is read only inside the generic
OSError classifier, only on a value first proven an OSError
instance, and only to select a closed label. The earlier
fixed exception-family handling, replay-only scope, bounded trace,
and mirror validators are preserved.

Validation evidence (observed by Codex; not run by the implementer):
Codex compiled the whole test module and its embedded probe under
WSL Python 3.12, and independently ran a classifier-slice smoke
against all 20 errno table constants — including unmapped, missing,
boolean, and custom-int errno values, an ``errno`` property raising
``BaseException``, a mismatched non-OSError value whose ``errno``
property must not be read, and an allowlisted subclass that must
short-circuit without reading ``errno`` — and all cases passed. The
static marker invariants passed — 20 fixed labels, marker-list
bound 8, derived trace read limit 233, and 20 errno table rows —
and ``git diff --check`` was clean. The exact replay row was not
run locally: isolated dependency installation in the temporary WSL
environment failed before ``pytest`` could start; that setup
failure is not evidence about the replay crash, no root cause is
claimed from it, and its raw log is not reproduced here. No broad
CI was run, and no Codex review PASS or merge is claimed.

No reader API, production
code, or behavior outside the replay-only process-bootstrap probe
changed, and no pytest test or operational command was run by the
implementer; no review PASS or merge is claimed.

## Replay generic-OS unmapped-errno marker diagnostics (2026-11-16)

The unmapped-errno fall-through recorded in the previous section —
every unmapped errno mapping to the fixed ``engine_error_os_other``
label — is refined by exactly one new fixed label. The authorized
errno-only read itself, every gate, and the closed errno table are
preserved unchanged. The replay crash root cause and fix remain
unresolved and unconfirmed.

Latest safe CI evidence (head ``5ed267eefc7714a24b061bfa3e8aae7cbbdd8e2b``,
the errno-table head): CI run ``43886482103`` failed with focused
job ``133366658704``, and both of its sanitized replay
process-marker lists showed the same two child blocks — the first
child ending at ``engine_error_none``/``engine_main_return`` and the
second child ending at ``engine_error_os_other``/
``engine_main_exception``. Because that head already carried the
closed errno table, the second child's ``engine_error_os_other``
means the classifier selected no mapped errno label; that label
alone cannot distinguish an errno integer outside the closed table
from a missing, boolean, custom non-int, or unreadable errno, or a
value that is not an OSError instance at all. Root cause remains
unconfirmed and unclaimed.

Exact fixed behavior (test-only, replay-only, diagnostics-only):
every gate and mapping of the previous section is preserved — the
classifier-side ``isinstance(exc_info[1], OSError)`` gate before
any attribute read, the single ``getattr`` errno read, the exact
built-in ``int`` acceptance, the unchanged 20-row closed
errno-constant table, and each mapped integer's existing fixed
generic-OS label. The sole change is the terminal fall-through of
that table lookup: an errno that is an exact built-in int but keyed
by no closed table row now selects the new fixed
``engine_error_os_errno_unmapped`` label, while a value that is not
an OSError instance (still no attribute read at all), a missing
errno, a boolean, any custom non-int, and an unreadable attribute
still map to the existing fixed ``engine_error_os_other`` label. No
exception type name is inspected and no attribute other than
``errno`` is read.

Marker accounting: the new ``engine_error_os_errno_unmapped``
literal joins both mirrored validator tuples, raising the closed
exception-family category count from fifteen to sixteen (21 fixed
labels with the none category and the four structural markers).
The marker-list bound is unchanged (two child blocks of at most
four markers), and the trace read limit keeps its derived formula —
the new label is the longest at 30 characters, so the derived limit
rises from 233 to 249.

Privacy boundary: the new marker discloses only closed label
membership — whether the already-authorized errno integer is keyed
by the closed table — the same disclosure class as the existing
mapped labels, each of which already narrows the integer to its row
group. The raw errno integer is still never emitted, formatted,
hashed, or logged, and no exception name, message, arguments,
traceback, filename/path, request/env value, or raw child output
reaches the trace. No reader API, production code, or behavior
outside the replay-only process-bootstrap probe changed.

Validation evidence (run by the implementer; narrow and isolated
only): the whole test module compiled under ``py_compile``, and a
standalone smoke executed the exact probe source text — extracted
statically, never importing the module — in an isolated process
with a stub descendant guard and the trace flag off. Static
invariants passed (21 fixed labels, 17 category-position members,
longest label 30, marker bound 8, derived read limit 249, 20 errno
table rows); on the local platform all 20 errno names resolved as
mapped and each selected its fixed label; an unmapped exact int —
both a synthetic value and the real ``EPIPE`` — selected the new
unmapped label; missing, boolean, custom non-int, and
``BaseException``-raising errno values selected the fixed other
label; a non-OSError value and an allowlisted ``ProcessLookupError``
subclass both classified without reading ``errno`` (recorded access
stayed empty); and the patched ``logging.Logger.handle`` recorded
the unmapped label for a ``prefect.engine`` record carrying an
unmapped-errno ``OSError`` while ignoring later records, other
loggers, and records without a valid ``exc_info`` tuple.
``git diff --check`` was clean. No pytest test, focused replay row,
or broad CI run was made, and no root cause, review PASS, or merge
is claimed.

## Replay generic-OS errno-unavailable marker diagnostics (2026-11-16)

The remaining errno fall-through recorded in the previous section —
a missing, boolean, custom non-int, or unreadable errno on a proven
OSError instance all mapping to the fixed ``engine_error_os_other``
label — is refined by exactly one new fixed label. The authorized
errno-only read itself, every gate, and the closed errno table are
preserved unchanged. The replay crash root cause and fix remain
unresolved and unconfirmed.

Latest safe CI evidence (head
``d4c9a2921635e8cd7e08caa5653d40eade52699a``, the unmapped-errno
head): CI run ``43892682572`` failed with focused job
``133388640757``, and both of its sanitized replay process-marker
lists showed the same two child blocks — the first child ending at
``engine_error_none``/``engine_main_return`` and the second child
ending at ``engine_error_os_other``/``engine_main_exception``.
Because that head already carried the unmapped-errno label, the
second child's ``engine_error_os_other`` rules out an errno that is
an exact built-in int keyed by no closed table row — any such
integer would have selected ``engine_error_os_errno_unmapped``. The
two remaining safe possibilities are that the single errno read on
a proven OSError instance raised or yielded a value whose type is
not exactly the built-in int, or that the ``exc_info`` value slot
never held an OSError instance at all (the existing
no-attribute-read guard). Root cause remains unconfirmed and
unclaimed.

Exact fixed behavior (test-only, replay-only, diagnostics-only):
every gate and mapping of the previous section is preserved — the
classifier-side ``isinstance(exc_info[1], OSError)`` gate before
any attribute read, the single ``getattr`` errno read, the exact
built-in ``int`` acceptance, the unchanged 20-row closed
errno-constant table, each mapped integer's existing fixed
generic-OS label, and the unmapped-exact-int fall-through to
``engine_error_os_errno_unmapped``. A value that fails the
OSError-instance gate still returns the fixed
``engine_error_os_other`` label with no exception attribute read at
all. The sole change is the remaining terminal fall-through of the
errno read on a proven OSError instance: when that single
``getattr`` raises or returns anything whose type is not exactly
the built-in int — a missing errno, a boolean, any custom non-int
subclass, or an unreadable attribute — the classifier now selects
the new fixed ``engine_error_os_errno_unavailable`` label. No
exception type name is inspected and no attribute other than
``errno`` is read.

Marker accounting: the new ``engine_error_os_errno_unavailable``
literal joins both mirrored validator tuples, raising the closed
exception-family category count from sixteen to seventeen (22 fixed
labels with the none category and the four structural markers).
The marker-list bound is unchanged (two child blocks of at most
four markers), and the trace read limit keeps its derived formula —
the new label is the longest at 33 characters, so the derived limit
rises from 249 to 273.

Privacy boundary: the new marker discloses only which closed gate
the already-authorized single errno read failed on a proven OSError
instance — the same disclosure class as the existing mapped,
unmapped, and other labels, each of which already narrows the
outcome to a closed label without emitting any underlying value.
The raw errno integer and every raw dynamic value are still never
emitted, formatted, hashed, or logged, and no exception name,
message, arguments, traceback, filename/path, request/env value, or
raw child output reaches the trace. No reader API, production code,
or behavior outside the replay-only process-bootstrap probe changed.

Validation evidence (run by the implementer; narrow and isolated
only): the whole test module compiled under ``py_compile`` (local
Python 3.14), and a standalone smoke parsed the real test module
source with ``ast`` — never importing it — statically extracted the
exact probe source text and the mirrored label tuples, and executed
that probe source in an isolated smoke process under a stub
descendant guard with the trace flag off. Static invariants passed
(22 fixed labels, 18 category-position members, longest label 33,
marker bound 8, derived read limit 273, 20 errno table rows, and
the new literal present exactly once in each mirrored tuple and
exactly twice as the classifier's two fall-through returns, with
the OSError-instance gate still the sole ``engine_error_os_other``
return); all 20 errno names resolved as mapped and each selected
its fixed label; unmapped exact integers — the real ``EPIPE`` and a
synthetic value — selected the unchanged unmapped label; a missing
errno, a boolean, a string, a custom int subclass, and a
``BaseException``-raising errno property all selected the new
unavailable label; a non-OSError value and an allowlisted
``ProcessLookupError`` subclass both classified without reading
``errno`` (recorded access stayed empty); the chain-loaded guard
stub ran before any marker and the off trace flag wrote no trace
file; and the patched ``logging.Logger.handle`` recorded the
unmapped label for the first valid ``prefect.engine`` record while
ignoring later records, other loggers, and records without a valid
``exc_info`` tuple. ``git diff --check`` was clean. No pytest test,
focused replay row, or broad CI run was made, and no root cause,
review PASS, or merge is claimed.

## Replay stage-boundary marker diagnostics (2026-11-17)

The fixed evidence recorded above cannot localize the second replay
engine's failure window: every prior sanitized stage-marker block ends
at ``port_success_return``, which proves only that the typed
application port method returned inside the task — not whether the
engine failure arises before the typed application method returns
(inside the one service call or the store close), while the Prefect
task/flow function bodies finish after that return, or after both
function bodies returned. The replay crash root cause and fix remain
unresolved and unconfirmed, and no new CI evidence exists yet; the
previous section's evidence (run ``43892682572``, head ``d4c9a29``)
remains the latest.

Exact fixed behavior (test-only, replay-only, diagnostics-only): four
new fixed markers join the fixture stage trace, each written only
after one preceding deterministic successful-boundary statement
returned without raising. ``service_call_return`` is written
immediately after the one application service call returns inside
``_invoke_application_service_once``, still inside the ``try`` block
before the ``finally`` cleanup runs; ``store_close_complete`` is
written immediately after ``store.close()`` returns inside that
``finally`` (never when the close raises);
``task_function_return`` is written after the task's port invocation
and its existing ``port_success_return`` success marker, immediately
before the task function returns; ``flow_function_return`` is written
after the sole task call returns in the flow, immediately before the
flow function returns. The trace stays replay-only (gated on
``V3_06A_REPLAY_STAGE_TRACE``) and best-effort (every writer failure
swallowed, flow/task/port behavior identical with or without the
trace), and the next replay cycle's block therefore discriminates the
four windows: stopping at ``port_method_entry`` or between it and
``port_success_return`` means before the typed application method
returned; stopping between ``service_call_return`` and
``store_close_complete`` means while the service/store closed;
stopping between ``store_close_complete`` and
``flow_function_return`` means while the task/flow function bodies
finished; ending at ``flow_function_return`` means after both
function bodies returned.

Marker accounting: the fixture's closed marker allowlist grows from
five to nine fixed names, the validator label tuple grows from five
to nine in the written order above, the stage-marker list bound rises
from ten to eighteen (two replay-cycle blocks of the nine fixed
labels), and the derived stage-trace read limit rises from 201 to 379
(the longest fixed label is now 20 characters). The
process-bootstrap probe, the errno classifier, every closed
exception-family label, every errno gate and table row, the
process-marker bound (two child blocks of at most four markers), and
the process-trace read limit are unchanged.

Privacy boundary: the four new markers disclose only that one
preceding fixed successful boundary was reached — the same
disclosure class as the existing five stage markers, whose payload is
the fixed marker name alone. No exception attribute is read anywhere
in this change: no errno, no exception class name, message,
arguments, traceback, filename/path, request/env value, and no raw
child output ever reaches the trace or any diagnostic surface. No
reader API, production code, or behavior outside the replay-only
fixture stage trace changed.

Validation evidence (run by the implementer; narrow and static only):
both changed Python files compiled under ``py_compile`` (local
Windows Python 3.14), and a standalone ``ast``-based static check —
never importing the test module or the fixture — confirmed the
nine-label written order in both the fixture allowlist and the
validator tuple, the bound 18, the derived read limit 379, and the
exact required placement of each new marker write after its
preceding boundary statement. ``git diff --check`` was clean. The
safe isolated replay could not be run locally (the replay's Prefect
dependencies are unavailable in this session and the local replay row
segfaults before collection), so no marker sequence or replay
pass/fail is claimed; no pytest test, focused replay row, or broad CI
run was made, and no root cause, review PASS, or merge is claimed.

## Replay engine import-boundary marker diagnostics (2026-11-17)

New safe evidence from focused CI, and nothing else: the two validated
fixed sequences — each replay child's stage sequence reaches all nine
fixed labels ending in ``flow_function_return``, and the process
sequence then shows the first child ending
``engine_error_none``/``engine_main_return`` and the second ending
``engine_error_os_errno_unavailable``/``engine_main_exception``. This
establishes that the OSError occurs after both fixture flow bodies
reached their final successful boundary; the window between that
boundary and the process outcome (inside the engine main after the
fixture flow function returned) remains unsplit. No raw log, raw
child output, exception text, argument, traceback, dynamic path, or
any dynamic value was read or recorded to obtain this.

Pinned Prefect 3.8.8 static source facts the new labels are bound to
(``prefect.engine`` is a single module, not a package, so the engine
entrypoint is ``src/prefect/engine.py`` executed as ``__main__`` by
the runpy path the process probe already wraps): its entrypoint block,
inside ``with handle_engine_signals(flow_run_id):``, executes
``from prefect._internal.metrics import RunMetrics`` and
``from prefect.flow_engine import (flow_run_logger, load_flow,
load_flow_run, run_flow)``, then
``with RunMetrics(flow_run, flow): _run_result = run_flow(flow,
flow_run=flow_run, error_logger=run_logger);
_drive_run_flow_result(flow, _run_result)`` — and ``RunMetrics`` is a
``@contextmanager`` function in ``prefect._internal.metrics``. The
whole entrypoint block, including both import statements, executes
inside the ``runpy._run_module_as_main("prefect.engine")`` window the
replay process-bootstrap probe already wraps.

Exact fixed behavior (test-only, replay-only, diagnostics-only; the
user explicitly authorized a small number of fixed event markers at
deterministic Prefect cleanup/exit boundaries): two new fixed labels
join the existing replay stage trace and its fixed label validator —
``engine_run_flow_return`` and
``engine_run_metrics_exit_complete``. Both are written by the
process-bootstrap probe (never the fixture; the fixture's nine-name
writer allowlist is unchanged) into the same fixed stage-trace file
beneath the scenario state root, gated on the same
``V3_06A_REPLAY_STAGE_TRACE`` replay flag through the same closed
best-effort one-line ``O_APPEND`` writer discipline. The wraps are
installed by a narrowly gated ``builtins.__import__`` wrapper in the
probe: the saved original importer is always called first, unchanged,
and its result — or its exception — is exactly what the caller
receives; only while an engine-main window flag is True (set
immediately around the wrapped engine entrypoint execution and turned
off in a ``finally`` on every path, including every BaseException,
without inspecting the exception) is the requested module name
compared against exactly the two fixed literals
``prefect.flow_engine`` and ``prefect._internal.metrics``. A match
installs one transparent attribute wrap on that already-imported
module: ``flow_engine.run_flow`` is replaced by a wrapper that appends
``engine_run_flow_return`` only after the original ``run_flow``
returned normally, and ``metrics.RunMetrics`` is replaced by a
factory returning a context-manager proxy that appends
``engine_run_metrics_exit_complete`` only after the wrapped
``__exit__`` returned normally. Every wrapped input and result passes
through unchanged, no exception is ever caught, inspected,
suppressed, or rewritten by the wraps or the hook (the proxy forwards
the ``__exit__`` exception arguments without reading them), the
wrap-installation marker slots are set before resolution so a second
selection can never stack a second wrapper, wrap installation and
marker writes are best-effort and swallowed, the probe never imports
Prefect itself (no Prefect import in sitecustomize), and only the two
exact module boundaries above are instrumented while the runpy
wrapper is executing exactly module ``prefect.engine``.

Interpretation of the next replay run's combined evidence: a stage
block ending at ``flow_function_return`` (missing
``engine_run_flow_return``) localizes the failure inside
``flow_engine.run_flow`` after the fixture user code returned;
``engine_run_flow_return`` present with
``engine_run_metrics_exit_complete`` missing localizes the failure
after ``run_flow`` returned normally but before or inside the result
drive and the metrics exit — that window contains exactly
``_drive_run_flow_result(flow, _run_result)`` and the
``RunMetrics.__exit__`` call; both present with the process sequence
still ending in ``engine_main_exception`` localizes the failure after
the metrics context exited and before the engine module returned
(outer engine handling — the ``handle_engine_signals`` exit, module
teardown, and interpreter exit); both present with
``engine_main_return`` is the clean-child shape.

Marker accounting: the fixture's closed writer allowlist is unchanged
at nine names, the validator label tuple grows from nine to eleven in
the written order above, the stage-marker list bound rises from
eighteen to twenty-two (two replay-cycle blocks of the eleven fixed
labels), and the derived stage-trace read limit rises from 379 to 727
(the longest fixed label is now 32 characters,
``engine_run_metrics_exit_complete``). The process-bootstrap marker
labels, block positions, process-marker bound, process-trace read
limit, the errno classifier, every closed exception-family label,
every errno gate and table row, and the runner-window PYTHONPATH/flag
scoping are unchanged; no production code, Prefect dependency,
business behavior, or errno classification changed.

Privacy boundary: the two new markers disclose only that one fixed
engine cleanup/exit boundary returned normally — the same disclosure
class as the existing stage markers, whose payload is the fixed
marker name alone. No exception attribute is read anywhere in this
change: no errno, no exception class name, message, arguments,
traceback, filename/path, request/env value, and no raw child output
or raw CI log ever reaches the trace or any diagnostic surface, and
no dynamic value is ever printed.

Validation evidence (run by the implementer; narrow and static only):
both changed Python files compiled under ``py_compile`` (local
Windows Python 3.14), ``ruff check`` was clean on both, a standalone
``ast``-based static check — never importing the test module or the
fixture — confirmed the eleven-label written order in the validator
tuple, the bound 22, the derived read limit 727, and the probe's
structural invariants (original importer called first and its result
returned unchanged, the window flag cleared in a ``finally`` wrapping
every path, the two fixed module-name literals, the closed two-label
stage writer allowlist, and the unchanged errno-classifier region),
the real validator was executed in isolation against synthetic
sequences covering the new windows and rejections, and
``git diff --check`` was clean with the diff confined to the intended
stage-probe regions (the errno classifier and every process-marker
structure byte-for-byte unchanged). The safe isolated replay could
not be run locally (the replay's Prefect dependencies are unavailable
in this session and the local replay row segfaults before collection),
so no marker sequence or replay pass/fail is claimed; no pytest test,
focused replay row, or broad CI run was made, and no root cause,
review PASS, or merge is claimed.

## Replay metrics-exit variant marker diagnostics (2026-11-17)

Motivation, from the safe CI evidence above and nothing else: the
committed ``engine_run_metrics_exit_complete`` stage marker cannot
distinguish whether the proxy ``RunMetrics.__exit__`` received no
exception from whether it returned normally while propagating a body
exception, so the two shapes below the marker were indistinguishable
on the stage trace. The user explicitly authorized this
diagnostics-only refinement: inside the existing test-only,
replay-only RunMetrics context-manager proxy, inspect only the
boolean result of ``exc_type is None`` and map it to two pre-fixed
labels. No production change or behavior fix is part of this slice.

Exact fixed behavior (test-only, replay-only, diagnostics-only): the
proxy ``__exit__`` still calls the wrapped ``RunMetrics.__exit__``
first with the three exception arguments forwarded unchanged; only
after that original call returned normally does it branch solely on
``exc_type is None`` — ``engine_run_metrics_exit_clean`` when true,
``engine_run_metrics_exit_body_exception`` when false — appending
exactly one fixed line through the unchanged closed best-effort
``O_APPEND`` stage writer, then returns the wrapped result unchanged.
If the original ``__exit__`` raises, neither variant (nor anything
else) is appended and the exception propagates untouched. The
None-ness test is the only exception inspection anywhere in the
wraps: no exception class or name, exception object, arguments,
traceback, path, raw child output, CI log, or raw errno is ever read,
inspected, emitted, or logged — the exception-type argument is
consulted only through ``is None`` and otherwise only forwarded.

Validator and allowlist changes, consistently on both sides: the
probe-side stage writer allowlist grows from two to three fixed names
(the run_flow return name plus the two metrics-exit variants); the
parent-side closed label set grows from eleven to twelve names and a
new per-block positions tuple pins the written order — the nine
fixture labels and ``engine_run_flow_return`` as singletons, then the
final position as the alternative accepting exactly one of the two
variants — with the stage validator rewritten onto that positions
form (mirroring the process-marker validator's shape) so each replay
block closes with exactly one variant after
``engine_run_flow_return``. The per-block maximum stays eleven
markers, the stage-marker list bound stays twenty-two (two
replay-cycle blocks), and the derived stage-trace read limit rises
from 727 to 859 (the longest fixed label is now 38 characters,
``engine_run_metrics_exit_body_exception``). The fixture's nine-name
writer allowlist is unchanged. Every process-bootstrap marker
structure — labels, block positions, bound, process-trace read
limit — and the entire errno classifier (family table, isinstance
allowlist, errno-constant table, all gates and fall-throughs) are
byte-for-byte unchanged.

Interpretation of the next replay run's combined evidence: a block
closing in ``engine_run_metrics_exit_body_exception`` proves only
that ``RunMetrics.__exit__`` received a non-None ``exc_type`` — not
its type or any other field. Combined with the subsequent engine
OSError process marker, it localizes a ``run_flow`` /
``_drive_run_flow_result`` body exception propagated through the
``RunMetrics`` context boundary (the pinned 3.8.8 with body is
exactly ``run_flow(flow, flow_run=flow_run, error_logger=run_logger)``
then ``_drive_run_flow_result(flow, _run_result)``). A block closing
in ``engine_run_metrics_exit_clean`` indicates no body exception at
that context boundary, so a process sequence still ending in
``engine_main_exception`` localizes the failure later, into the
context-exit aftermath and the outer engine handling (the
``handle_engine_signals`` exit, module teardown, and interpreter
exit). One boundary-shape note: a body exception raised by
``run_flow`` itself leaves ``engine_run_flow_return`` unwritten, so
its variant line would directly follow ``flow_function_return`` and
the order validator rejects that trace to the sanitized empty-list
fallback — exactly as the pre-refinement trace carrying the single
exit marker at that out-of-order position was already rejected, so no
previously accepted sequence is newly accepted or newly rejected.

Privacy boundary: the refinement discloses only which of two fixed
marker names closed the metrics context — the same fixed-name-only
disclosure class as every existing stage marker. The single new
inspection is the boolean ``exc_type is None`` test inside the
already-authorized proxy; no exception attribute beyond that
None-ness is read anywhere, and no dynamic value ever reaches the
trace or any diagnostic surface.

Validation evidence (run by the implementer; narrow and static only):
the changed test module compiled under ``py_compile`` and
``ruff check`` was clean (local Windows Python 3.14); a standalone
``ast``-based static check — never importing the test module or the
fixture — confirmed the twelve-name closed label set, the
eleven-position block tuple with the final alternative pair, the
flattened positions matching the closed set, the bound 22, the
derived read limit 859, the probe's three-name stage writer
allowlist, and the proxy ``__exit__`` structure (original called
first with the three exception arguments in order, the single
``exc_type is None`` comparison as the only exception-argument use,
the two fixed variant literals in the two branches, the wrapped
result returned, and no ``try``/``except`` anywhere in the proxy so
an original-``__exit__`` raise appends neither variant), plus an AST
walk proving no attribute or subscript access on any exception
argument anywhere in the probe source; the real
validator was executed in isolation against synthetic sequences
covering both variant branches (both-clean, both-body-exception, and
mixed two-block traces), every early-window prefix, and the
rejections (both variants in one block, a variant before
``engine_run_flow_return``, the retired
``engine_run_metrics_exit_complete`` name, unknown labels, a third
block, and oversize lists); the errno-classifier region, every
process-marker structure, and every other probe region outside the
intended stage edits were byte-compared identical to HEAD; and
``git diff --check`` was clean. The safe isolated replay still could
not be run locally (the replay's Prefect dependencies are unavailable
in this session and the local replay row segfaults before
collection), so no marker sequence or replay pass/fail is claimed; no
pytest test, focused replay row, or broad CI run was made, and no
root cause, review PASS, or merge is claimed.

## Replay signals-exit variant marker diagnostics (2026-11-17)

Motivation, from the safe CI evidence above and nothing else: the
focused-tests job's allowlisted marker fields showed two complete
stage blocks each ending in
``engine_run_metrics_exit_clean`` while the second process block
ended in ``engine_error_os_errno_unavailable`` then
``engine_main_exception``. That proves the proxy
``RunMetrics.__exit__`` received ``exc_type is None`` before
returning normally, with a later Prefect-engine OSError classified
into the fixed unavailable-errno category and the engine main
raising — but it does not identify whether the outer
``handle_engine_signals`` context boundary (the pinned 3.8.8 engine
main wraps its whole body, including the ``RunMetrics`` context, in
``with handle_engine_signals(flow_run_id):``) received a body
exception. The user explicitly authorized this diagnostics-only
refinement: one further narrow stage probe recording a fixed pair of
labels selected only by ``exc_type is None`` versus ``exc_type is
not None`` at that boundary's input, before delegating to the
original ``__exit__``. No production change or behavior fix is part
of this slice.

Why the interception sits on ``contextlib.contextmanager`` (the
narrowest safe seam, per the pinned 3.8.8 source): the engine main is
the ``prefect.engine`` module executed as ``__main__`` through
``runpy``, so the ``handle_engine_signals`` it calls is the function
object created in that fresh execution namespace — never an
attribute of the imported ``prefect.engine`` module, so the probe's
established module-attribute wrap cannot reach it, and the canonical
module (imported transitively inside the window, including by
``prefect.flow_engine``) is a different function object. The pinned
module's ``from contextlib import contextmanager`` line precedes its
``@contextmanager``-decorated ``handle_engine_signals`` definition in
that same executed module, and that from-import fires the probe's
``builtins.__import__`` hook — which installs the wrap — before the
from-import reads the module attribute, so the executed module's
decorator application cannot miss the wrap. The wrap is a decorator
passthrough: it always calls the saved original decorator unchanged
first and returns that result unchanged for every decorated function
except the single engine-main selection — the decorated function
whose ``__name__`` and ``__module__``, read only through getattr and
only ever compared against the two fixed literals
``handle_engine_signals`` and ``__main__`` (never emitted), both
match. The runpy-executed engine main is the only code executed
under the engine-main window whose decorated functions carry
``__module__ == "__main__"``, so the canonical module's identically
named decorator application passes through unwrapped.

Restoration is part of the seam contract, not an afterthought
(added in review): the selected application itself restores the
``contextlib.contextmanager`` module attribute to the saved
original immediately — before the passthrough returns the proxy
factory for that one function — and the engine-main wrapper's exit
path (the same ``finally`` that clears the window flag, running on
normal return and on any raise, without inspecting the exception)
runs the restoration best-effort for the case the selection never
ran, so the passthrough cannot remain installed on the module
attribute past the window. The restoration is gated by a one-shot
slot armed only after the installation succeeded and cleared before
the stored restore callable runs, and the restore itself writes the
saved original back only when the attribute still carries exactly
this wrap's passthrough (one getattr identity compare), so a
``contextmanager`` replacement installed by any other code is never
clobbered. After restoration, every later ``@contextmanager``
application in the measured process — including all decorated flow
code executed after the engine main — resolves the pristine stdlib
decorator and never passes through the probe selection hook or its
metadata reads; the only residual path through the passthrough
object is a module that executed ``from contextlib import
contextmanager`` while the wrap was installed and still holds that
bound name, whose default path returns the original decorator's
result object unchanged.

Exact fixed behavior (test-only, replay-only, diagnostics-only): the
selected factory wraps the created context manager in a transparent
proxy whose ``__enter__`` delegates unchanged; the proxy ``__exit__``
appends exactly one fixed stage-marker line at the boundary's input
— BEFORE delegating to the wrapped ``__exit__``, so a pinned handler
that catches the body exception and raises its own SystemExit (the
3.8.8 ``Abort``/``Pause``/``TerminationSignal``/``Exception``/
``BaseException`` handler shapes calling ``exit(0)``/``exit(1)``)
still leaves the fixed input marker — selected solely by whether the
boundary's exception-type argument is None
(``engine_signals_exit_clean`` when it is,
``engine_signals_exit_body_exception`` when it is not), then forwards
all three exception arguments unchanged to the wrapped ``__exit__``
and returns its result unchanged; if the wrapped ``__exit__`` raises,
the marker is already recorded and the exception propagates
untouched. That single None-ness test is the only exception
inspection: no exception class or name, exception object, arguments,
traceback, path, raw child output, CI log, or raw errno is ever
read, inspected, emitted, or logged — the exception-type argument is
consulted only through ``is None`` and otherwise only forwarded. The
selection compare, the wrap installation, and both restoration
paths are best-effort and swallowed; the selected application
restores the module attribute to the saved original before
returning the proxy factory, and the engine-main wrapper's exit
path restores it when the selection never ran, so the passthrough's
tenure on the module attribute is bounded to the window, and its
default path still returns the original decorator's result object
itself, so any ``@contextmanager`` application that does pass
through it — the canonical module's identically named application
during the window, or a module still holding the name from-imported
while the wrap was installed — is byte-identical in behavior.

Validator and allowlist changes, consistently on both sides: the
probe-side stage writer allowlist grows from three to five fixed
names (the run_flow return name, the two metrics-exit variants, and
the two signals-exit variants); the parent-side closed label set
grows from twelve to fourteen names and the per-block positions
tuple grows from eleven to twelve — the final new position is the
alternative pair accepting exactly one of the two signals-exit
variants after the metrics-exit variant. The stage-marker list bound
rises from twenty-two to twenty-four (two replay-cycle blocks of
twelve positions), and the derived stage-trace read limit rises from
859 to 937 (the longest fixed label is unchanged at 38 characters,
``engine_run_metrics_exit_body_exception``). The fixture's nine-name
writer allowlist and its nine stage labels are unchanged. Every
process-bootstrap marker structure — labels, block positions,
bound, process-trace read limit — and the entire errno classifier
(family table, isinstance allowlist, errno-constant table, all gates
and fall-throughs) are byte-for-byte unchanged, and the metrics-exit
proxy and both prefect module wraps are unchanged. The runpy
engine-main wrapper is unchanged through its window-flag clear line
and gains only the swallowed best-effort restoration fallback after
it, and the decorator passthrough gains only the restoration at the
selected application, its one-shot restore gate, and the
arm-on-install slot.

Interpretation of the next replay run's combined evidence, layered
on the metrics-exit reading: a block ending at
``engine_run_metrics_exit_clean`` with no signals marker localizes a
hard process death before the outer boundary was ever reached (the
exit machinery between the two context boundaries died without
entering the outer ``__exit__``). A block closing in
``engine_signals_exit_clean`` proves the outer boundary received no
body exception — so any failure localizes after that boundary, into
the original exit's own no-exception path (a raise while resuming
the generator) or the module/interpreter teardown; combined with a
process sequence ending in ``engine_main_return`` it would instead
certify the whole engine main completed normally. A block closing in
``engine_signals_exit_body_exception`` proves the outer boundary
received a body exception (only that fact — never its type or any
other field) despite the metrics context having exited cleanly,
localizing the exception into the exit machinery between the two
context boundaries; with the observed process sequence
(``engine_error_os_errno_unavailable`` then
``engine_main_exception``) that is exactly the shape the pinned
3.8.8 ``except Exception:`` handler produces — its
``engine_logger.error(..., exc_info=True)`` record supplies the
classified OSError category and its ``exit(1)`` SystemExit surfaces
as the terminal exception marker. The variant discloses nothing
about which handler branch ran, and the clean variant cannot
distinguish the no-exception path from a handler-suppressed exit by
itself — the terminal process marker separates those.

Privacy boundary: the refinement discloses only which of two fixed
marker names closed the signals context — the same fixed-name-only
disclosure class as every existing stage marker. The single new
exception inspection is the boolean ``exc_type is None`` test inside
the new proxy; the only other new reads are the decorated function's
``__name__`` and ``__module__`` through getattr, compared against
two fixed literals and never emitted — the same
fixed-literal-compare discipline as the existing logger-name and
imported-module-name gates. No dynamic value ever reaches the trace
or any diagnostic surface. The restoration adds no disclosure of
its own: its only new read is one getattr of the ``contextlib``
module's own ``contextmanager`` attribute, compared by identity
against the installed passthrough so a third-party replacement is
never clobbered — the same fixed-module-attribute read class as the
installation itself — and it emits nothing.

Validation evidence (run by the implementer; narrow and static only,
plus one stdlib-only mechanism check): the changed test module
compiled under ``py_compile`` and ``ruff check`` was clean, and
``git diff --check`` was clean (local Windows Python 3.14; the file
is not ruff-format formatted by project rule, unchanged from HEAD).
A standalone ``ast``-based static check — never importing the test
module or the fixture — confirmed the fourteen-name closed label
set, the twelve-position block tuple with the final two alternative
pairs, the flattened positions matching the closed set, the bound
24, the derived read limit 937 with the longest label still 38
characters, the probe's five-name stage writer allowlist, the
signals proxy ``__exit__`` structure (the single ``exc_type is
None`` comparison as the only exception-argument use, the two fixed
variant literals in the two branches placed BEFORE the delegated
original ``__exit__`` call, the three exception arguments forwarded
in order, the wrapped result returned, and no ``try``/``except``
anywhere in the proxy), the decorator passthrough structure (the
original decorator called first and returned unchanged on the
default path, the two getattr compares against exactly the fixed
literals as the only function-metadata reads, the gated factory
returning the proxy), the restoration structure (the single-None
one-shot gate cell, the dispatcher's read-gate, clear-gate,
call-stored-restore shape, the restore closure's identity-guarded
setattr back of the saved original as one of exactly two
contextmanager setattrs probe-wide, the selection branch calling
the restoration before returning the proxy factory, the gate armed
only after the installation try, the engine-main ``finally``
clearing the window flag and then calling the swallowed restore
dispatch, and exactly two restore call sites — the selection and
the exit fallback), and an AST walk proving no attribute or
subscript access on any exception argument anywhere in the probe
source. The real stage validator was executed in isolation against
synthetic sequences covering all four two-block variant
combinations, every early-window prefix ending at each new position
(including at the metrics variant with no signals marker), and the
rejections (both signals variants in one block, a signals variant
before the metrics variant, a metrics variant repeated after
itself, unknown labels, a third block, and oversize lists); the
process validator was re-executed against its previously pinned
exact and malformed sequences unchanged. The errno-classifier
region, every process-marker structure, the metrics-exit proxy,
both prefect module wraps, and the runpy engine-main wrapper through
its window-flag clear line were byte-compared identical to HEAD,
no probe diff line touches any protected name, and the fixture file
is untouched in the diff. A separate stdlib-only scratch simulation
(no Prefect, no test-module import, no pytest) verified the
mechanism semantics end to end: a clean body records the clean
marker and the runpy execution returns normally; a body exception
caught by a 3.8.8-shaped handler that calls ``exit(1)`` still
records the body-exception input marker with the SystemExit
propagating; a canonical-module (non-``__main__``) identically
named decoration passes through unwrapped with no marker; the proxy
forwards construction arguments and context values through
unchanged; a read placed immediately after the selected decoration
but still inside the engine-main window already observes the
pristine original on the module attribute, which stays pristine
after the engine main; a fresh ``from contextlib import
contextmanager`` after restoration binds the pristine original; and
a window whose decorated function never matches the selection
literals still binds the passthrough during the window yet is
restored by the exit fallback both on normal return and on a
propagating raise, with the raised exception reaching the caller
unchanged. The
safe isolated replay still could not be run locally (the replay's
Prefect dependencies are unavailable in this session and the local
replay row segfaults before collection), so no marker sequence or
replay pass/fail is claimed; no pytest test, focused replay row, or
broad CI run was made, and no root cause, review PASS, or merge is
claimed.

## Replay stage-trace status diagnostic (2026-11-17)

Motivation, from new safe CI evidence and nothing else: focused job
``133538780943``'s process-marker stream again contained exactly two
repetitions of the fixed bootstrap sequence — each ``python_start``
and ``engine_main_enter``, the first child closing
``engine_error_none``/``engine_main_return`` and the second closing
``engine_error_os_errno_unavailable``/``engine_main_exception`` —
while no stage marker label from the closed stage allowlist appeared
anywhere in the job output (no raw CI log or child output was
inspected to learn that). The parent diagnostic's collapsed
``replay_stage_markers`` list cannot say why it was empty: the fixed
trace path may have failed to open, the trace may be empty, torn at
its final line, undecodable as ASCII, oversized, or its marker
sequence may have failed the strict fixed label/order validation —
every one of those collapses to the same empty list, so the evidence
is silent between them. The user explicitly authorized this
diagnostics-only refinement: a separate fixed status field with a
closed literal set, plus a bounded valid-marker prefix exposed only
for a sequence-rejected trace. No production change or behavior fix
is part of this slice.

Exact fixed behavior (test-only, replay-only, diagnostics-only, and
parent-side only — the probe, the fixture, every writer allowlist,
the process-bootstrap markers, and the crash classifier are
untouched): beside the unchanged collapsed reader, the replay
attachment step performs a second bounded binary read of the same
fixed trace path under the same derived read limit and classifies it
into exactly one of seven fixed status literals — ``unavailable``
(the open or read raised ``OSError``: the trace path never became
readable), ``empty`` (a zero-byte read), ``truncated`` (content
missing the writer's final newline — a torn final write, not a
sequence failure), ``malformed`` (bytes that cannot decode as the
ASCII fixed-label lines the writer produces), ``oversized`` (the
read returned the full limit, so the sentinel byte exists),
``invalid_sequence`` (a decoded sequence the strict full-list fixed
label/order validator rejects), and ``valid`` (one it accepts). The
literal lands in a new diagnostic field ``replay_stage_trace_status``
carrying that one fixed literal only. Solely the ``invalid_sequence``
status additionally attaches ``replay_stage_trace_valid_prefix``: the
longest leading run of decoded trace lines that passes that same
unchanged strict validator — found by binary search over prefix
lengths that re-invokes the validator itself (its per-marker state
machine makes acceptance prefix-monotone, so the longest passing run
ends exactly before the first invalid marker; no order logic is
duplicated) — so every prefix entry is an already-accepted fixed
label in accepted order and the first invalid marker plus everything
after it never enter any surface. Every other status attaches no
prefix at all. The strict full-sequence validator and its
success/failure semantics, the bounded collapsed reader and its
accepted marker list, the process markers, the crash classifier, and
the fixture are unchanged, and the accepted trace set is exactly what
it was — the reads stay bounded (the classification is a second
single bounded read; the collapsed reader keeps its own).

Diagnostic validation, consistently extended: the strict post-run
diagnostic validation accepts the two new fields as the only further
optional keys, requires the status to be exactly one of the seven
fixed literals, requires the prefix — when present — to itself pass
the unchanged strict validator, and enforces the same closed pairing
discipline as the crash category/hash pair: only ``invalid_sequence``
carries the prefix, and ``invalid_sequence`` always does; any
violation keeps the unchanged sanitized base status. The rendered
diagnostic gains the fixed status literal after the marker list and,
only for a rejected sequence, the comma-joined prefix labels after
it.

Interpretation of the next replay run's evidence: ``valid`` says the
rendered ``replay_stage_markers`` list already is the accepted
sequence, so a vanished stage read was not the cause;
``unavailable`` separates a trace that never became readable at the
fixed path (flag off, wrong root, a writer that never opened it) from
``empty`` (the file exists but no marker was ever written) and from
``truncated``/``malformed`` (a torn or foreign write);
``oversized`` separates a runaway trace; ``invalid_sequence`` says
markers were written but violated the fixed order, and its prefix
localizes the divergence exactly like a full block prefix would — a
prefix ending at ``flow_function_return``, at
``engine_run_flow_return``, or at a metrics variant — while the
first offending marker itself is never disclosed. The replay crash
root cause remains unresolved and unconfirmed; this slice only
removes the read ambiguity.

Privacy boundary: the refinement discloses one fixed status literal
and, for a rejected sequence, leading markers the strict validator
already accepted as fixed labels — no new disclosure class. No trace
byte, no first-invalid-marker text, no unknown label, no read error
detail, no raw or numeric errno, no exception data, no raw child
output, and no CI log content is ever read past the existing
classification branches or emitted; the prefix entries are by
construction previously accepted fixed labels.

Validation evidence (run by the implementer; narrow and static only):
the changed test module compiled under ``py_compile`` and ``ruff
check`` was clean (local Windows Python 3.14; the file is not
ruff-format formatted by project rule, unchanged from HEAD), and
``git diff --check`` was clean with the diff confined to the test
module and this ADR (the fixture file is untouched). A standalone
189-check harness — parsing the module with ``ast`` and never
importing the test module, the fixture, pytest, or Prefect — proved
structurally that the collapsed bounded reader, the strict stage
validator, every process-marker structure (labels, block positions,
bound, read limit, validate/read/attach functions), and the stage
constants (labels, positions, bound 24, read limit 937) are
byte-for-byte identical to HEAD (AST dump plus exact source-segment
comparison); that the prefix helper's only non-builtin call is the
unchanged strict validator, its single return is a plain slice of
its decoded-lines parameter, and it embeds no string literals and
reads no attributes (so no data source but a validator-accepted
prefix length can bound the slice); that the status reader performs
exactly one ``open``/one ``read`` bounded by the fixed limit,
returns exactly the seven closed literals paired with an empty list
everywhere except the ``invalid_sequence`` branch, whose second
element is solely the prefix helper call, and whose ``OSError``
handler returns only the ``unavailable`` literal; that the attach
step writes the prefix key in exactly one place, inside the
``invalid_sequence`` branch, deriving both new fields from the
status reader; and that the strict diagnostic validator's optional
key set is exactly the four fixed fields, gated on the closed status
set. The real extracted validator, collapsed reader, prefix helper,
status reader, attach step, and diagnostic validator were then
executed in isolation against synthetic traces: a missing trace
path, a zero-byte trace, a blank-line trace, a valid early-stop
block, all tail-variant pairings, and two full blocks (each
``valid`` with the full accepted list); the malformed orderings — a
signals variant before the metrics variant (prefix ending exactly at
``engine_run_flow_return``), both signals variants in one block, a
metrics variant repeated after itself, a variant before
``engine_run_flow_return``, fixture labels out of order, a mid-block
restart gone out of order, an unknown label at the first and at a
later position, an empty marker line, a third block and a third
block with a full tail (each ``invalid_sequence`` with the
oracle-verified longest passing prefix, every entry an accepted
fixed label that itself passes the strict validator); an oversized
trace, a torn final line, and non-ASCII bytes (``oversized``,
``truncated``, ``malformed``, no prefix); with the collapsed
reader's list coherent with the status on every case (non-empty iff
``valid``). A 2000-sequence adversarial battery against a linear
scan oracle confirmed the binary-search prefix always equals the
longest validator-passing run and never leaks a non-label or a
non-passing sequence. The diagnostic validator was executed against
the well-paired fields (rendered exactly as specified, prefix only
under ``invalid_sequence``) and rejected each malformed shape — an
unknown or non-string status, a prefix under any other status, a
rejected sequence without its prefix, a prefix with an unknown or
out-of-order label, a non-list prefix, an over-bound prefix, and an
unknown extra field — back to the unchanged sanitized base status,
while a diagnostic without the new fields still validates unchanged.
The safe isolated replay still could not be run locally (the
replay's Prefect dependencies are unavailable in this session and
the local replay row segfaults before collection), so no marker
sequence or replay pass/fail is claimed; no pytest test, focused
replay row, or broad CI run was made, and no root cause, review
PASS, or merge is claimed.

## Replay stage-trace invalid-reason diagnostic (2026-11-17)

Motivation, from new safe CI evidence and nothing else: focused job
``133557726728`` rendered the stage-trace status twice as
``invalid_sequence``, each sanitized valid prefix being exactly one
complete twelve-label block ending in ``engine_signals_exit_clean``,
with the collapsed full marker list empty and the process-marker
stream still exactly two repetitions of the fixed bootstrap
sequence (no raw CI log or child output was inspected to learn
that). The prefix says where each sequence diverged — immediately
after one clean closed block — but not what class of line broke
it: a torn blank line, foreign text, a known label written out of
order, or a third interpreter block each look identical from the
prefix alone. The user explicitly authorized this narrow
diagnostics-only refinement: classify only the first rejected
stage line into a closed fixed reason, preserving the current
status and valid-prefix behavior. No production change or behavior
fix is part of this slice.

Exact fixed behavior (test-only, replay-only, diagnostics-only,
and parent-side only — the strict full-sequence validator and its
semantics, the bounded collapsed reader, the prefix helper, every
writer allowlist, the process-bootstrap markers and probe source
with its errno classifier, the crash classifier, and the fixture
are untouched): beside the unchanged status and prefix, the
``invalid_sequence`` branch alone additionally attaches
``replay_stage_trace_invalid_reason``, one of five fixed literals —
``empty_label`` (the first rejected line is exactly the empty
string), ``unknown_label`` (it is not a member of the existing
closed marker label set), ``third_block`` (it is ``module_import``
and the validated prefix already carries the two ``module_import``
block openers the two-cycle bound allows, so this line would open
a third block), ``known_out_of_order`` (every other closed-set
label at that rejected position), and ``unclassified`` (the fixed
fallback when the line cannot be classified under those closed
comparisons — reachable only through misuse, since a rejected full
list always has a line past its longest valid prefix). The reason
logic inspects exactly one line — the single decoded trace line at
the end of the already validated prefix — and only with closed
comparisons: exact empty-string equality, membership in the
existing closed label set, and the third-block test as a
``module_import`` equality plus a count of ``module_import``
openers over the validated prefix (whose every entry is by
construction an already-accepted fixed label). The classifier
returns fixed literals only; it performs no other operation on the
rejected line, so the line's text, length, or any other property
can never enter any result, message, or error. The status reader
grows a third element — ``None`` for every non-``invalid_sequence``
branch, the classifier invocation only in the rejected branch,
sharing that branch's single prefix computation — from the same
unchanged one bounded binary read of the same fixed path; the
accepted trace set and the status/prefix behavior are exactly what
they were.

Diagnostic validation, consistently extended: the strict post-run
diagnostic validation accepts the reason as the one further
optional key (five fixed optional fields in total), requires it to
be exactly one of the five fixed literals, and enforces the same
closed pairing discipline as the prefix: only ``invalid_sequence``
carries the reason, and ``invalid_sequence`` always does; every
other status exposes no reason at all; any violation keeps the
unchanged sanitized base status. The pairing is additionally
anchored on the status key itself and fails closed (a same-day
review revision): the supplementary prefix and the fixed reason
are each meaningful only beside a classified status — the renderer
prints them only under one — so a diagnostic carrying either key
without ``replay_stage_trace_status`` keeps the unchanged
sanitized base status instead of silently dropping the unpaired
field, while the exact prefix-plus-reason pairing above stays
required of ``invalid_sequence`` alone. The rendered diagnostic
gains the fixed reason literal after the valid-marker prefix.

Interpretation of the next replay run's evidence: since each
current prefix is exactly one closed block, a ``module_import``
next line would have been accepted (opening the second block), so
the live reason on the very next line cannot be ``third_block`` —
``known_out_of_order`` there localizes a known stage label written
after its block already closed (for example a duplicated
engine-window tail marker), while ``empty_label`` and
``unknown_label`` localize a torn or foreign write after the clean
block; ``third_block`` would instead indicate a third interpreter
block past the two-cycle contract, and ``unclassified`` is not
expected through the reader and would flag reuse drift. The replay
crash root cause remains unresolved and unconfirmed; this slice
only removes the rejected-line class ambiguity.

Privacy boundary: the refinement discloses one of five fixed
literals selected by closed comparisons over one already-bounded
line — no new disclosure class. No rejected-line text or length,
no other trace text, no read error detail, no raw or numeric
errno, no exception data, no raw child output, and no CI log
content is ever read past the existing classification branches or
emitted.

Validation evidence (run by the implementer; narrow and static
only): the changed test module compiled under ``py_compile`` and
``ruff check`` was clean (local Windows Python 3.14; the file is
not ruff-format formatted by project rule, unchanged from HEAD),
and ``git diff --check`` was clean with the diff confined to the
test module and this ADR (the fixture file is untouched). A
standalone 12,289-check harness — parsing the module with ``ast``
and never importing the test module, the fixture, pytest, or
Prefect — proved structurally that the strict stage validator, the
collapsed bounded reader, the prefix helper, every process-marker
structure (labels, block positions, bound, read limit, probe
dir/file names, the full probe source carrying the errno
classifier, validate/read/write/attach), the diagnostic
constants, the closed status tuple, and the frozen fixture values
are byte-for-byte identical to HEAD (AST dump plus exact
source-segment comparison), with exactly two top-level names
added; that the classifier's only operations on the rejected line
are the three closed comparisons (exact empty-string equality,
NotIn the closed label set, exact ``module_import`` equality) with
only the single exhausted-lines index guard and the
prefix-opener count besides, no call, attribute, string template,
or concatenation anywhere in it, every return one of the five
fixed literals, and the ``rejected_line`` binding confined to the
classifier with no string template anywhere in the module
referencing it; that the status reader still performs exactly one
open and one read bounded by the fixed limit and one prefix-helper
invocation, returns three-element tuples pairing every
non-rejected status with an empty list and ``None``, and calls the
classifier exactly once module-wide inside its
``invalid_sequence`` branch; that the attach step writes the
reason key in exactly one place, inside its ``invalid_sequence``
branch beside the prefix, copying the reader's third element only;
and that the strict diagnostic validator's optional key set is
exactly the five fixed fields, gated on the closed reason tuple
with the pairing anchored on ``invalid_sequence``. The real
extracted validator, prefix helper, classifier, status reader,
collapsed reader, attach step, and diagnostic validator were then
executed in isolation against synthetic traces in a temporary
state root: the isolated reason cases — a blank first rejected
line (mid-trace and tail), an unknown label (first position and
tail), known labels at wrong positions (mid-block, after a closed
block, and a repeated metrics variant after its close), a third
block (after two full blocks, after an early-closed second block,
and past the 24-marker list bound), valid traces (one block, two
blocks, early stop, reopened early block) exposing no reason at
all, the five non-sequence read branches (``unavailable``,
``empty``, ``truncated``, ``malformed``, ``oversized``) each with
no reason and no prefix, and both defensive classifier fallbacks
by direct call (the exhausted-lines guard returning
``unclassified``; a non-third ``module_import`` falling to
``known_out_of_order``); each invalid case with its status/prefix
pair byte-identical to the HEAD-extracted reader and its prefix
equal to a linear-scan oracle. A runtime non-disclosure check
confirmed traces differing only in the rejected line's text or
length yield identical diagnostic triples. A 3,000-sequence
adversarial battery (2,876 ``invalid_sequence``, 8 ``valid``, 116
non-sequence) confirmed HEAD/new status+prefix agreement on every
sequence, the prefix equal to the linear oracle (empty outside
``invalid_sequence``), and the reason equal to its oracle and
inside the closed set on every invalid outcome. The attach step
was probed to attach the reason field exactly beside
``invalid_sequence`` and never otherwise, leaving non-dict
payloads untouched; and the diagnostic validator was executed
against the well-paired fields (all five reason literals accepted
and rendered after the prefix; a legacy diagnostic rendering
byte-identically to HEAD) and rejected each malformed shape —
``invalid_sequence`` without the reason, the reason under
``valid``/``unavailable``/``empty``/``truncated``, a non-string or
unknown reason literal — back to the unchanged sanitized base
status, with the HEAD validator rejecting the new field outright
(the extension proof).
Review revision (same day, from the Codex review of this slice):
the review observed that the prefix and reason fields were
semantically paired only under a present status key — a diagnostic
carrying ``replay_stage_trace_valid_prefix`` or
``replay_stage_trace_invalid_reason`` without
``replay_stage_trace_status`` passed validation, with the renderer
silently dropping the unpaired fields — and required the schema to
fail closed. The validator gained exactly one guard: if either the
prefix or the reason key is present, the status key must be
present too, or the diagnostic keeps the unchanged sanitized base
status; the exact prefix-plus-reason pairing stays required of
``invalid_sequence`` alone. The revision was validated by
re-running the same standalone ast discipline (363 checks; the
test module, the fixture, pytest, and Prefect still never
imported): every module top-level outside the slice's five names
remains byte-for-byte identical to HEAD; the guard is structurally
exactly the (prefix-in OR reason-in) AND status-not-in test over
the three fixed key literals, occurring once, between the reason
closed-set gate and the status branch, with the bare
sanitized-collapse return as its only action, and the
``invalid_sequence`` arm with its two missing-key rejections and
its two every-other-status forbidding arms unchanged; and the
executed validator accepts the well-paired shapes exactly as
before while now rejecting the prefix alone, the reason alone,
and both together without any status key, alongside every
previously rejected shape, with the guard-free variant of the
reviewed slice accepting the two status-absent shapes (the gap
the review identified, made evident) while still rejecting the
prior malformed shapes, and the HEAD validator still rejecting
the reason key outright. ``py_compile`` and ``ruff check`` were
clean again and ``git diff --check`` was clean with the diff
still confined to the test module and this ADR. The safe isolated replay still could not be
run locally (the replay's Prefect dependencies are unavailable in
this session and the local replay row segfaults before
collection), so no marker sequence or replay pass/fail is claimed;
no pytest test, focused replay row, or broad CI run was made, and
no root cause, review PASS, or merge is claimed.

## Replay stage-trace closed stage-family reason refinement (2026-11-17)

Motivation, from new safe CI evidence and nothing else: focused job
``133585554930`` rendered the stage-trace status again as
``invalid_sequence``, now with its first-rejected-line reason
``known_out_of_order``, the sanitized valid prefix still exactly one
complete twelve-label block ending in ``engine_signals_exit_clean``,
the collapsed full marker list still empty, and the process-marker
stream still the fixed sequence with
``engine_error_os_errno_unavailable`` followed by
``engine_main_exception`` (no raw CI log, rejected marker text, child
output, exception content, path, or errno was inspected to learn
that). The broad reason localizes the divergence class — a known
closed-set label written after its block already closed — but not
which family of stage label sat out of order: a fixture stage
marker, the engine run-flow boundary, or a repeated metrics- or
signals-exit variant each carry a different localization of the
pause's aftermath. The user explicitly authorized this one further
minimal diagnostics-only refinement: split ``known_out_of_order``
into closed fixed stage-family reasons by membership in the existing
fixed label groups, never outputting the rejected line itself. No
production change or behavior fix is part of this slice.

Exact fixed behavior (test-only, replay-only, diagnostics-only, and
parent-side only — the strict full-sequence validator and its
semantics, the bounded collapsed reader, the prefix helper, the
status reader's read/decode/branch structure, every writer
allowlist, the process-bootstrap markers and probe source with its
errno classifier, the crash classifier, and the fixture are
untouched): the classifier's former ``known_out_of_order`` arm is
replaced by closed membership of the first rejected line in exactly
one of four new fixed label-group tuples — the nine fixture labels
(``module_import`` through ``flow_function_return``),
``engine_run_flow_return`` alone, the two metrics-exit variants,
and the two signals-exit variants — surfacing
``fixture_stage_marker``, ``run_flow_boundary``,
``metrics_exit_variant``, or ``signals_exit_variant``
respectively, with ``unclassified`` as the fixed fallback when a
closed-set label lies in none of the groups (unreachable while the
groups partition the label set, kept so the reason stays closed
under any future label-set drift). The broad reasons are unchanged
and keep precedence: ``empty_label``, ``unknown_label``, and
``third_block`` (the latter still ahead of the family mapping
because ``module_import`` belongs to the fixture group and only the
third-block comparison distinguishes its rejected case). The status
reader, the attach step, and the status/prefix semantics are
exactly what they were; only the reason literal set grows from five
to eight closed literals. The group name is the only value the
classification ever surfaces: the rejected line is compared for
closed membership only — never stringified, interpolated, logged,
or emitted.

Diagnostic validation, unchanged in code and closed in effect: the
strict post-run diagnostic validator gates the reason on the
rewritten closed tuple, so its allowlist now admits exactly the
eight fixed literals and no longer admits the retired
``known_out_of_order``; the same-day-review fail-closed pairing
(the prefix or the reason without the status key keeps the base
status; the exact prefix-plus-reason pairing stays required of
``invalid_sequence`` alone) and the renderer's literal placement
after the valid-marker prefix are byte-identical to the reviewed
slice — the sanitizer source itself is untouched, its allowlist
moving only through the reason tuple it already gates on.

Interpretation of the next replay run's evidence: with the prefix
still one closed block, a ``module_import`` next line would again
have been accepted, so the live reason cannot be ``third_block``;
``fixture_stage_marker`` localizes a fixture stage marker (the
block opener or one of the eight stage boundaries) written after
its block closed, ``run_flow_boundary`` a second
``engine_run_flow_return`` without its metrics-exit close,
``metrics_exit_variant`` a repeated or misplaced metrics-exit
label, and ``signals_exit_variant`` a signals-exit label out of
place — each a distinct aftermath shape of the pinned Runner
shutdown pause. The replay crash root cause remains unresolved and
unconfirmed; this slice only removes the family ambiguity inside
the former broad reason.

Privacy boundary: the refinement discloses one of four further
fixed literals selected by closed membership over one
already-bounded, already-closed-set line — no new disclosure class.
No rejected-line text or length, no other trace text, no read
error detail, no raw or numeric errno, no exception data, no raw
child output, and no CI log content is ever read past the existing
classification branches or emitted.

Validation evidence (run by the implementer; narrow and static only):
the changed test module compiled under ``py_compile`` and ``ruff
check`` was clean (local Windows Python 3.14; the file is not
ruff-format formatted by project rule, unchanged from HEAD), and
``git diff --check`` was clean with the diff confined to the test
module and this ADR (the fixture file is untouched). A standalone
14,649-check harness — parsing the module with ``ast`` and never
importing the test module, the fixture, pytest, or Prefect — proved
structurally that the only new top-level names are the four group
tuples, no top-level name was removed, and every other top-level
(the strict stage validator, the prefix helper, the collapsed
bounded reader, the status reader, the attach step, the strict
post-run diagnostic sanitizer, the process-marker validator, and
every marker/process constant) is byte-for-byte identical to HEAD
(``f270f4c``; AST dump plus exact source-segment comparison); that
the four groups carry exactly the nine fixture labels,
``engine_run_flow_return``, the two metrics-exit variants, and the
two signals-exit variants, their union equal to the unchanged
closed fourteen-label set and pairwise disjoint; that the reason
tuple is the eight fixed literals in order and differs from HEAD's
by exactly the retired ``known_out_of_order``; and that the
classifier's only operations on the rejected line are comparisons
against the empty string, ``module_import``, the closed label set,
and the four group tuples (no call, attribute, subscript,
interpolation, or concatenation over it anywhere; call shapes
identical to HEAD; the binding confined to the classifier; no
module-wide interpolation referencing it), returning only the eight
fixed literals, with ``third_block`` structurally ahead of the
family mapping so a rejected third ``module_import`` can never
surface the fixture family name. The real extracted validator,
prefix helper, classifier, status reader, collapsed reader, attach
step, and sanitizer were then executed in isolation against
synthetic traces in a temporary state root: a direct battery over
prefix-by-line pools (every closed label at rejected positions,
CI-shape one-closed-block prefixes, empty, foreign, and
200-character foreign lines) returned reasons equal to an
independently hardcoded family oracle with prefixes equal to a
linear-scan oracle and full HEAD agreement — each family literal
exactly where HEAD returned ``known_out_of_order``, every other
reason identical, and every rejected ``module_import``
``third_block``; a reader battery through the real bounded file
reads (all four families in the CI shape and mid-block, a repeated
metrics variant after its close, three third-block shapes including
past the 24-marker list bound, valid one-block/two-block/partial/
early-reopened shapes, and the five non-sequence branches including
``unavailable``) showed status and prefix byte-identical to HEAD,
the reason present only beside ``invalid_sequence`` and oracle-equal
there, the collapsed list empty on every rejection, and the attach
step writing the status/prefix/reason triple exactly inside its
``invalid_sequence`` branch; non-disclosure runs showed traces
differing only in the rejected line's text or length within a class
rendering byte-identical diagnostic triples; the sanitizer battery
accepted and rendered all eight literals after the valid-marker
prefix, rejected the retired ``known_out_of_order``, kept every
pairing violation at the base status (prefix or reason alone or
together without the status key, a missing prefix or reason under
``invalid_sequence``, either field under ``valid``, a non-string or
unknown reason), rendered a trace-field-free diagnostic
byte-identically to HEAD, and showed the HEAD sanitizer accepting
the retired literal while rejecting a family literal — the
allowlist movement made evident; and a seeded 3,000-sequence
adversarial battery over the closed alphabet confirmed HEAD/new
status-and-prefix agreement, oracle-equal reasons inside the closed
set, periodic file-level reader agreement, and family reasons
occurring. The safe isolated replay still could not be run locally
(the replay's Prefect dependencies are unavailable in this session
and the local replay row segfaults before collection), so no marker
sequence or replay pass/fail is claimed; no pytest test, focused
replay row, or broad CI run was made, and no root cause, review
PASS, or merge is claimed.
